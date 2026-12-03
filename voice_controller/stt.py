"""Offline speech-to-text: faster-whisper (accurate) or Vosk (lightweight)."""
from __future__ import annotations

import json
import queue
import threading
import time

from .config import resolve


class _Cancellable:
    """Lets the GUI stop a recording early (e.g. the user clicked "Yes" instead of speaking)."""

    _cancel: threading.Event

    def cancel(self) -> None:
        self._cancel.set()


class TextListener:
    """Keyboard fallback, also used for tests and --text mode."""

    name = "text"

    def listen(self, prompt: str = "> ") -> str:
        try:
            return input(prompt).strip()
        except EOFError:
            return "exit"


class VoskListener(_Cancellable):
    name = "vosk"
    needs_quiet = True  # wait until the assistant stops talking before recording

    def __init__(self, cfg: dict):
        from vosk import KaldiRecognizer, Model, SetLogLevel
        import sounddevice as sd

        self._cancel = threading.Event()
        SetLogLevel(-1)
        stt = cfg["stt"]
        path = resolve(stt["vosk_model"])
        if not path.exists():
            raise FileNotFoundError(f"Vosk model not found at {path}. Run: python scripts/download_models.py --vosk")
        self.model = Model(str(path))
        self._Recognizer = KaldiRecognizer
        self.sd = sd
        self.rate = int(stt["sample_rate"])
        self.max_seconds = float(stt["max_listen_seconds"])
        self.silence = float(stt["silence_seconds"])

    def listen(self, prompt: str = "") -> str:
        if prompt:
            print(prompt, end="", flush=True)
        self._cancel.clear()
        q: queue.Queue[bytes] = queue.Queue()
        rec = self._Recognizer(self.model, self.rate)
        segments: list[str] = []
        partial = ""

        def callback(indata, frames, t, status):
            q.put(bytes(indata))

        with self.sd.RawInputStream(samplerate=self.rate, blocksize=4000, dtype="int16",
                                    channels=1, callback=callback):
            start = last_voice = time.time()
            while time.time() - start < self.max_seconds:
                if self._cancel.is_set():
                    print()
                    return ""
                try:
                    data = q.get(timeout=0.3)
                except queue.Empty:
                    data = None
                if data is not None:
                    if rec.AcceptWaveform(data):
                        text = json.loads(rec.Result()).get("text", "")
                        if text:
                            segments.append(text)
                            last_voice = time.time()
                        partial = ""
                    else:
                        new_partial = json.loads(rec.PartialResult()).get("partial", "")
                        if new_partial and new_partial != partial:
                            last_voice = time.time()
                            print(f"\r  ... {' '.join(segments + [new_partial])}", end="", flush=True)
                        partial = new_partial
                # A command may span several Vosk utterances; stop after a real pause.
                if segments and not partial and time.time() - last_voice > self.silence:
                    break
            tail = json.loads(rec.FinalResult()).get("text", "")
            if tail:
                segments.append(tail)
        print()
        return " ".join(segments).strip()


class WhisperListener(_Cancellable):
    name = "whisper"
    needs_quiet = True  # wait until the assistant stops talking before recording

    def __init__(self, cfg: dict, hint_words: list[str] | None = None):
        from faster_whisper import WhisperModel
        import numpy as np
        import sounddevice as sd

        self._cancel = threading.Event()
        stt = cfg["stt"]
        self.np, self.sd = np, sd
        self._WhisperModel = WhisperModel
        self.cfg = cfg
        self.language = str(stt.get("language", "en")).lower()
        self._models: dict[str, object] = {}
        self.model = self._load(self._model_name(self.language))
        self.rate = int(stt["sample_rate"])
        self.max_seconds = float(stt["max_listen_seconds"])
        self.silence = float(stt["silence_seconds"])
        # Biases recognition toward names and folders the user actually has.
        self.prompt = ", ".join(hint_words or []) or None

    LANGUAGES = {"en": "English", "ta": "Tamil", "hi": "Hindi", "auto": "Any language"}

    def _model_name(self, lang: str) -> str:
        stt = self.cfg["stt"]
        return stt["whisper_model"] if lang == "en" else stt.get("multilingual_model", "small")

    def _load(self, name: str):
        if name not in self._models:
            self._models[name] = self._WhisperModel(
                name, device="cpu", compute_type="int8",
                download_root=str(resolve("models/whisper")),
                local_files_only=True,  # never download at runtime
            )
        return self._models[name]

    def set_language(self, lang: str) -> str:
        """Switch the spoken language. Tamil/Hindi use the multilingual model and are translated to English."""
        lang = lang.lower()
        if lang not in self.LANGUAGES:
            raise ValueError(f"unsupported language {lang}")
        self.model = self._load(self._model_name(lang))
        self.language = lang
        return self.LANGUAGES[lang]

    def _record(self) -> "np.ndarray":
        np = self.np
        block = int(self.rate * 0.1)
        q: queue.Queue = queue.Queue()

        def callback(indata, frames, t, status):
            q.put(indata.copy())

        chunks, started = [], False
        noise: list[float] = []
        threshold = 400.0
        silent_for = 0.0
        with self.sd.InputStream(samplerate=self.rate, blocksize=block, dtype="int16",
                                 channels=1, callback=callback):
            t0 = time.time()
            while time.time() - t0 < self.max_seconds:
                if self._cancel.is_set():
                    return np.zeros(0, dtype=np.float32)
                try:
                    chunk = q.get(timeout=0.5)
                except queue.Empty:
                    continue
                rms = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
                if len(noise) < 4:  # first ~0.4 s calibrates the noise floor
                    noise.append(rms)
                    threshold = max(400.0, 3.0 * (sum(noise) / len(noise)))
                    continue
                if rms > threshold:
                    if not started:
                        print("  ... listening", flush=True)
                    started, silent_for = True, 0.0
                elif started:
                    silent_for += 0.1
                if started:
                    chunks.append(chunk)
                    if silent_for >= self.silence:
                        break
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks).flatten().astype(np.float32) / 32768.0

    def listen(self, prompt: str = "") -> str:
        if prompt:
            print(prompt, flush=True)
        self._cancel.clear()
        audio = self._record()
        if audio.size < self.rate * 0.3:
            return ""
        return self.transcribe(audio)

    def transcribe(self, audio) -> str:
        if self.language == "en":
            segments, _ = self.model.transcribe(audio, language="en", beam_size=1,
                                                initial_prompt=self.prompt, vad_filter=False)
        else:  # Tamil / Hindi / any: understood and translated to English, all on this PC
            segments, info = self.model.transcribe(audio, language=None if self.language == "auto" else self.language,
                                                   task="translate", beam_size=2, vad_filter=False)
        text = " ".join(s.text.strip() for s in segments).strip()
        print(f"  heard: {text}" + (f"  (translated from {self.LANGUAGES.get(self.language)})"
                                    if self.language != "en" else ""))
        return text


def make_listener(cfg: dict, hint_words: list[str] | None = None, force_text: bool = False):
    engine = "text" if force_text else cfg["stt"]["engine"]
    errors = []
    order = {"auto": ["whisper", "vosk"], "whisper": ["whisper"], "vosk": ["vosk"], "text": []}[engine]
    for name in order:
        try:
            return WhisperListener(cfg, hint_words) if name == "whisper" else VoskListener(cfg)
        except Exception as e:  # missing package, model or microphone
            errors.append(f"{name}: {e}")
    if errors:
        print("[stt] No speech engine available, using typed input.\n      " + "\n      ".join(errors))
    return TextListener()
