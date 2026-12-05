"""
AI voice front-end for the speech recognizer (offline, CPU, ~60 ms added delay):

  mic 16 kHz â”€â–º DTLN neural noise suppression â”€â–º Silero VAD voice gate â”€â–º auto gain â”€â–º recognizer
               (2 small LSTM nets, 8 ms hops)     (speech / no speech)    (steady level)

* DTLN (Westhausen & Meyer, Interspeech 2020, MIT licence) removes fans, traffic, music, hum, crowd noise.
* Silero VAD (MIT licence) detects real speech; between commands the recognizer gets clean near-silence,
  so it notices the end of a command right away instead of waiting for the noise to stop.
* Auto gain keeps a soft or far voice at the level the recognizer likes.
"""
import collections
import os
import queue
import threading
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "models")
FILES = ("dtln_model_1.onnx", "dtln_model_2.onnx", "silero_vad.onnx")
RATE = 16000
HOP = 128            # 8 ms
BLOCK = 512          # DTLN analysis window / Silero chunk (32 ms)
LOOKAHEAD = 4        # hops (32 ms): the voice gate opens before the first syllable arrives
HANG = 0.15          # s the gate stays open after speech (keeps word endings, ends commands fast)
FLOOR_GAIN = 0.06    # gate closed: noise is pushed down ~25 dB more
COMFORT = 0.002      # tiny noise floor - the Windows recognizer dislikes pure digital silence
TARGET_RMS = 0.07    # speech level the recognizer handles best


def available():
    try:
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return all(os.path.exists(os.path.join(MODELS, f)) for f in FILES)


def _session(name):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = 1
    o.inter_op_num_threads = 1
    o.log_severity_level = 3
    return ort.InferenceSession(os.path.join(MODELS, name), o, providers=["CPUExecutionProvider"])


class DTLN:
    """Dual-signal Transformation LSTM Network, real-time (stateful) form: 128 samples in -> 128 out."""

    def __init__(self):
        self.m1, self.m2 = _session(FILES[0]), _session(FILES[1])
        self.n1 = [i.name for i in self.m1.get_inputs()]
        self.n2 = [i.name for i in self.m2.get_inputs()]
        self.s1 = np.zeros((1, 2, 128, 2), np.float32)
        self.s2 = np.zeros((1, 2, 128, 2), np.float32)
        self.inb = np.zeros(BLOCK, np.float32)
        self.outb = np.zeros(BLOCK, np.float32)

    def process(self, x):
        self.inb[:-HOP] = self.inb[HOP:]
        self.inb[-HOP:] = x
        spec = np.fft.rfft(self.inb)
        mag, phase = np.abs(spec), np.angle(spec)
        mask, self.s1 = self.m1.run(None, {self.n1[0]: mag.reshape(1, 1, -1).astype(np.float32), self.n1[1]: self.s1})
        est = np.fft.irfft(mag * mask.reshape(-1) * np.exp(1j * phase)).astype(np.float32)
        out, self.s2 = self.m2.run(None, {self.n2[0]: est.reshape(1, 1, -1), self.n2[1]: self.s2})
        self.outb[:-HOP] = self.outb[HOP:]
        self.outb[-HOP:] = 0.0
        self.outb += out.reshape(-1)
        return self.outb[:HOP].copy()


class SileroVAD:
    """Speech probability for each 512-sample chunk (v5 model: 64-sample context + recurrent state)."""

    def __init__(self):
        self.s = _session(FILES[2])
        self.state = np.zeros((2, 1, 128), np.float32)
        self.ctx = np.zeros(64, np.float32)
        self.sr = np.array(RATE, dtype=np.int64)

    def prob(self, chunk):
        x = np.concatenate([self.ctx, chunk]).reshape(1, -1).astype(np.float32)
        out, self.state = self.s.run(None, {"input": x, "state": self.state, "sr": self.sr})
        self.ctx = chunk[-64:]
        return float(out[0, 0])


class CleanVoice:
    """Streaming processor: push(128 float samples) -> 128 int16 samples for the recognizer."""

    def __init__(self, denoise=True, gate=True, agc=True):
        self.dtln = DTLN() if denoise else None
        self.vad = SileroVAD() if gate else None
        self.agc_on = agc
        self.vbuf = []
        self.delay = collections.deque()
        self.t = 0.0
        self.open_until = -1.0
        self.gain = FLOOR_GAIN if gate else 1.0
        self.agc = 3.0
        self.speech_rms = TARGET_RMS / 3.0
        self.p = 0.0
        self.rng = np.random.default_rng(1)
        # stats for the UI
        self.in_noise = 1e-4     # input level while nobody speaks
        self.out_noise = 1e-5    # output level while nobody speaks
        self.speaking = False
        self.cpu_ms = 0.0

    def push(self, x):
        t0 = time.perf_counter()
        x = np.asarray(x, np.float32)
        y = self.dtln.process(x) if self.dtln else x
        if self.vad:
            self.vbuf.append(y)
            if len(self.vbuf) == BLOCK // HOP:
                self.p = self.vad.prob(np.concatenate(self.vbuf))
                self.vbuf = []
                if self.p > 0.5:
                    self.open_until = self.t + HANG
            speaking = self.p > 0.5 or self.t < self.open_until
        else:
            speaking = True
        self.speaking = speaking
        self.delay.append(y)
        out = self.delay.popleft() if len(self.delay) > LOOKAHEAD else np.zeros(HOP, np.float32)
        # voice gate: fast attack (~8 ms), smooth release (~60 ms)
        target = 1.0 if speaking else (FLOOR_GAIN if self.vad else 1.0)
        self.gain += (target - self.gain) * (0.7 if target > self.gain else 0.12)
        # auto gain from the level of real speech
        if speaking and self.vad:
            r = float(np.sqrt(np.mean(y * y)) + 1e-7)
            if r > 0.004:
                self.speech_rms += (r - self.speech_rms) * 0.02
        if self.agc_on:
            want = float(np.clip(TARGET_RMS / max(self.speech_rms, 1e-4), 0.7, 12.0))
            self.agc += (want - self.agc) * 0.01
        o = out * self.gain * (self.agc if self.agc_on else 1.0)
        o = o + self.rng.standard_normal(HOP).astype(np.float32) * COMFORT
        if not speaking:
            self.in_noise += (float(np.sqrt(np.mean(x * x))) - self.in_noise) * 0.02
            self.out_noise += (float(np.sqrt(np.mean(o * o))) - self.out_noise) * 0.02
        self.t += HOP / RATE
        self.cpu_ms += ((time.perf_counter() - t0) * 1000 - self.cpu_ms) * 0.05
        return (np.clip(o, -1, 1) * 32767).astype(np.int16)

    def process_all(self, audio):
        """Offline helper: whole float array -> cleaned float array (same length, delay removed)."""
        n = len(audio) // HOP
        out = [self.push(audio[i * HOP:(i + 1) * HOP]) for i in range(n)]
        for _ in range(LOOKAHEAD + BLOCK // HOP):     # flush the delays
            out.append(self.push(np.zeros(HOP, np.float32)))
        y = np.concatenate(out).astype(np.float32) / 32767
        lag = LOOKAHEAD * HOP + (BLOCK - HOP if self.dtln else 0)
        return y[lag:lag + len(audio)]

    def noise_cut_db(self):
        return 20 * np.log10(max(self.in_noise, 1e-6) / max(self.out_noise, 1e-6))


class DenoisedMic(threading.Thread):
    """Microphone -> CleanVoice -> sink(bytes of 16-bit PCM). on_stats(dict) ~5x per second."""

    def __init__(self, sink, on_stats=None, device=None):
        super().__init__(daemon=True)
        self.sink, self.on_stats, self.device = sink, on_stats, device
        self.cv = CleanVoice()
        self.q = queue.Queue()
        self.running = True
        self.error = None

    def _cb(self, indata, frames, t, status):
        self.q.put(indata[:, 0].copy())

    def run(self):
        import sounddevice as sd
        pending = np.zeros(0, np.float32)
        last_stats = 0.0
        try:
            with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=HOP * 2,
                                latency="low", callback=self._cb, device=self.device):
                while self.running:
                    pending = np.concatenate([pending, self.q.get()])
                    while len(pending) >= HOP:
                        hop, pending = pending[:HOP], pending[HOP:]
                        self.sink(self.cv.push(hop).tobytes())
                    now = time.perf_counter()
                    if self.on_stats and now - last_stats > 0.2:
                        last_stats = now
                        self.on_stats({"cut_db": round(self.cv.noise_cut_db(), 1), "speech": self.cv.speaking,
                                       "vad": round(self.cv.p, 2), "cpu_ms": round(self.cv.cpu_ms, 2),
                                       "backlog": self.q.qsize()})
        except Exception as e:
            self.error = e
            raise
