"""Kokoro (ONNX) female voice -> WAV.  24 kHz copy for the video, 16 kHz copy for the speech recognizer."""
import hashlib
import os

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(HERE, "models", "kokoro-v1.0.onnx")
VOICES = os.path.join(HERE, "models", "voices-v1.0.bin")
CACHE = os.path.join(HERE, "voice_cache")
VOICE = "af_sarah"   # Kokoro US-English female voice (19/19 recognised by the offline engine in tests)

_k = None


def engine():
    global _k
    if _k is None:
        from kokoro_onnx import Kokoro
        _k = Kokoro(MODEL, VOICES)
    return _k


def _resample(x, sr, to):
    n = int(len(x) * to / sr)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def say(text, speed=1.05, voice=VOICE):
    """-> (wav24_path, wav16_path, seconds). Cached by text."""
    os.makedirs(CACHE, exist_ok=True)
    key = hashlib.md5(f"{voice}|{speed}|{text}".encode()).hexdigest()[:10]
    stem = "".join(c if c.isalnum() else "_" for c in text.lower())[:40] + "_" + key
    p24, p16 = os.path.join(CACHE, stem + "_24k.wav"), os.path.join(CACHE, stem + "_16k.wav")
    if not os.path.exists(p24):
        samples, sr = engine().create(text, voice=voice, speed=speed, lang="en-us")
        samples = np.asarray(samples, dtype=np.float32)
        # trim leading/trailing silence, keep 60 ms padding
        nz = np.where(np.abs(samples) > 0.01)[0]
        if len(nz):
            a, b = max(0, nz[0] - int(0.06 * sr)), min(len(samples), nz[-1] + int(0.06 * sr))
            samples = samples[a:b]
        peak = float(np.max(np.abs(samples)) or 1.0)
        samples = samples / peak * 0.9
        sf.write(p24, samples, sr, subtype="PCM_16")
        # recognizer copy = what a microphone would deliver: normal speech loudness (RMS 0.05),
        # a faint room-noise floor and silence around it, resampled to 16 kHz by ffmpeg
        y = samples / (np.sqrt((samples ** 2).mean()) or 1.0) * 0.05
        pad = np.zeros(int(0.35 * sr), dtype=np.float32)
        y = np.concatenate([pad, y, pad, pad])
        y = np.clip(y + np.random.default_rng(len(text)).normal(0, 0.002, len(y)), -1, 1)
        tmp = p16 + ".tmp.wav"
        sf.write(tmp, y, sr, subtype="PCM_16")
        import subprocess
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-ar", "16000", "-ac", "1",
                        "-c:a", "pcm_s16le", p16], creationflags=0x08000000)
        os.remove(tmp)
    info = sf.info(p24)
    return p24, p16, info.frames / info.samplerate


if __name__ == "__main__":
    import sys
    print(say(" ".join(sys.argv[1:]) or "giant right bridge"))
