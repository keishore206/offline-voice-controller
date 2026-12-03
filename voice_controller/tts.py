"""Offline text-to-speech.

Engines (config [tts] engine):
  kokoro - natural neural voices (Kokoro-82M, ONNX, runs on the CPU, ~350 MB in models/kokoro)
  sapi   - the built-in Windows voice (instant, robotic)
  auto   - Kokoro if installed and downloaded, else the Windows voice

Speech can be interrupted with stop(): the window calls it when you answer while it is still talking.
"""
from __future__ import annotations

import queue
import re
import sys
import threading
import time

from .config import resolve


_ACCENT = {"a": "US", "b": "UK", "h": "Indian", "e": "Spanish", "f": "French", "i": "Italian", "j": "Japanese",
           "p": "Brazilian", "z": "Chinese"}


def voice_label(code: str) -> str:
    """'af_heart' -> 'Heart - US female'. 'windows-zira' -> 'Windows Zira - female'."""
    if code.startswith("windows"):
        name = code.split("-", 1)[1].title() if "-" in code else "default"
        gender = {"zira": "female", "david": "male"}.get(name.lower(), "")
        return f"Windows {name}" + (f" - {gender}" if gender else "")
    if len(code) > 3 and code[2] == "_":
        gender = {"f": "female", "m": "male"}.get(code[1], "")
        return f"{code[3:].title()} - {_ACCENT.get(code[0], '?')} {gender}"
    return code


def sort_voices(codes: list[str]) -> list[str]:
    """English-accent female voices first (the default), then male, then the rest."""
    def key(c: str):
        english = c[0] in "abh"
        return (not english, c[1] != "f", "abh".find(c[0]) if english else 9, c)
    return sorted(codes, key=key)


def split_sentences(text: str) -> list[str]:
    """Short chunks: the first one is spoken while the next is still being generated."""
    parts = re.split(r"(?<=[.!?;:])\s+", text.strip())
    out: list[str] = []
    for p in parts:
        p = p.strip()
        if not re.search(r"[A-Za-z0-9]", p):
            continue  # "-" or "..." alone: nothing to say (Kokoro raises on these)
        # very long sentences: also break at commas so audio starts sooner
        while len(p) > 220 and "," in p[:200]:
            cut = p[:200].rfind(",") + 1
            out.append(p[:cut].strip())
            p = p[cut:].strip()
        out.append(p)
    return out


class KokoroVoice:
    """Kokoro-82M via kokoro-onnx. Loaded once; ~0.8x real time on a laptop CPU."""

    def __init__(self, cfg: dict):
        from kokoro_onnx import Kokoro
        import sounddevice as sd

        t = cfg["tts"]
        model, voices = resolve(t["kokoro_model"]), resolve(t["kokoro_voices"])
        if not model.exists() or not voices.exists():
            raise FileNotFoundError("Kokoro model not downloaded - run: python scripts/download_models.py --kokoro")
        self.sd = sd
        self.kokoro = Kokoro(str(model), str(voices))
        self.voices = sort_voices(list(self.kokoro.get_voices()))
        self.voice = t["kokoro_voice"] if t["kokoro_voice"] in self.voices else "af_heart"
        self.speed = float(t.get("kokoro_speed", 1.0))
        self.lock = threading.Lock()
        self.kokoro.create("Ready.", voice=self.voice, speed=self.speed, lang=self.lang)  # warm up

    @property
    def lang(self) -> str:
        # The assistant always speaks English; other voices (e.g. Hindi hf_alpha) then give an accent.
        return "en-gb" if self.voice.startswith("b") else "en-us"

    def speak(self, text: str, stop: threading.Event, soft: threading.Event | None = None) -> None:
        """stop: cut off now. soft: finish the sentence being spoken, then skip the rest."""
        soft = soft or threading.Event()
        chunks: queue.Queue = queue.Queue(maxsize=2)

        def produce():
            try:
                for sentence in split_sentences(text):
                    if stop.is_set() or soft.is_set():
                        break
                    with self.lock:
                        audio, rate = self.kokoro.create(sentence, voice=self.voice, speed=self.speed,
                                                         lang=self.lang)
                    chunks.put((audio, rate))
            except Exception as e:
                chunks.put(e)
            chunks.put(None)

        threading.Thread(target=produce, name="kokoro", daemon=True).start()
        while True:
            item = chunks.get()
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            if stop.is_set() or soft.is_set():
                continue  # drain so the producer can finish (the current sentence already ended)
            audio, rate = item
            self.sd.play(audio, rate)
            end = time.time() + len(audio) / rate + 0.3
            while time.time() < end:
                if stop.is_set():
                    self.sd.stop()
                    break
                time.sleep(0.05)
            self.sd.wait()


class Speaker:
    """Speaks in its OWN thread: say() returns at once, so tasks run while the voice is talking.

    * Sentences are queued and spoken in order, never on top of each other.
    * finish_sentence(): you answered while I was asking - finish the current sentence (no cut-off
      mid-word), skip the rest of that question, then go on with what comes next.
    * stop(): Stop / Esc - silence now and forget everything queued.
    * wait_idle(): before opening the microphone, so it doesn't hear me talking.
    """

    def __init__(self, enabled: bool = True, rate: int = 185, on_say=None, cfg: dict | None = None):
        self.enabled = enabled
        self.rate = rate
        self.on_say = on_say  # e.g. the GUI shows every reply as text too
        self.cfg = cfg
        self._stop = threading.Event()
        self._soft = threading.Event()
        self._local = threading.local()
        self._q: queue.Queue = queue.Queue()
        self._pending = 0
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.kokoro: KokoroVoice | None = None
        self.engine = "sapi"
        self._kokoro_tried = False
        self.kokoro_error = ""           # why Kokoro isn't used, shown in the window
        self._kokoro_failures = 0
        self.sapi_voice = str((cfg or {}).get("tts", {}).get("sapi_voice", "zira")).lower()

    def load(self) -> str:
        """Load the configured voice engine now (slow for Kokoro, so call it at startup)."""
        if self._kokoro_tried or not self.cfg:
            return self.engine
        self._kokoro_tried = True
        want = str(self.cfg["tts"].get("engine", "auto")).lower()
        if want in ("auto", "kokoro"):
            try:
                self.kokoro = KokoroVoice(self.cfg)
                self.engine = "kokoro"
                print(f"[tts] Kokoro ready: {voice_label(self.kokoro.voice)}")
            except Exception as e:
                self.kokoro_error = f"{type(e).__name__}: {e}"
                print(f"[tts] Kokoro voices unavailable ({self.kokoro_error}); using the Windows voice")
        return self.engine

    @property
    def voice_code(self) -> str:
        if self.kokoro and self.engine == "kokoro":
            return self.kokoro.voice
        return f"windows-{self.sapi_voice}"

    @property
    def voice_name(self) -> str:
        return ("Kokoro " if self.engine == "kokoro" else "") + voice_label(self.voice_code)

    def voice_choices(self) -> list[str]:
        return (self.kokoro.voices if self.kokoro else []) + ["windows-zira", "windows-david"]

    def set_voice(self, code: str) -> None:
        if code.startswith("windows"):
            self.engine = "sapi"
            self.sapi_voice = code.split("-", 1)[1] if "-" in code else "zira"
            self._sapi_gen = getattr(self, "_sapi_gen", 0) + 1  # every thread re-creates its voice
        elif self.kokoro and code in self.kokoro.voices:
            self.kokoro.voice = code
            self.engine = "kokoro"

    # ---- the speech queue
    @property
    def speaking(self) -> bool:
        """True while talking or while anything is still waiting to be said."""
        return self._pending > 0

    def stop(self) -> None:
        """Silence now and drop everything queued (Stop / Esc). Safe from any thread."""
        with self._lock:
            while True:
                try:
                    self._q.get_nowait()
                    self._pending -= 1
                except queue.Empty:
                    break
        self._stop.set()

    def finish_sentence(self) -> None:
        """Finish the sentence being spoken, skip the rest of this message, keep what's queued after."""
        self._soft.set()

    def wait_idle(self, timeout: float = 60.0) -> None:
        end = time.time() + timeout
        while self.speaking and time.time() < end:
            time.sleep(0.05)

    def say(self, text: str, wait: bool = False, narration: bool = False) -> None:
        """Show + speak. Returns immediately (wait=True blocks until it has been said).
        narration=True: a step announcement - dropped if a newer one arrives before it's spoken,
        so the voice never lags behind the work."""
        print(f"[assistant] {text}")
        if self.on_say and not narration:
            try:
                self.on_say(text)
            except Exception:
                pass
        if not self.enabled:
            return
        with self._lock:
            if narration:  # keep only the newest step announcement
                kept = []
                while True:
                    try:
                        item = self._q.get_nowait()
                    except queue.Empty:
                        break
                    if item[1]:
                        self._pending -= 1
                    else:
                        kept.append(item)
                for item in kept:
                    self._q.put(item)
            self._pending += 1
            self._q.put((text, narration))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="speech", daemon=True)
                self._thread.start()
        if wait:
            self.wait_idle()

    def _run(self) -> None:
        while True:
            text, _ = self._q.get()
            try:
                self._stop.clear()
                self._soft.clear()
                self.load()
                self._speak(text)
            except Exception as e:
                print(f"[tts] {e}")
            finally:
                with self._lock:
                    self._pending = max(0, self._pending - 1)

    def _speak(self, text: str) -> None:
        try:
            if self.engine == "kokoro" and self.kokoro:
                try:
                    self.kokoro.speak(text, self._stop, self._soft)
                    self._kokoro_failures = 0
                    return
                except Exception as e:
                    # One bad sentence must not lose the voice for the whole session: only THIS
                    # sentence uses the Windows voice (female Zira by default).
                    self._kokoro_failures += 1
                    print(f"[tts] Kokoro failed on {text[:60]!r}: {type(e).__name__}: {e}")
                    if self._kokoro_failures >= 5:
                        self.kokoro_error = f"failed 5 times in a row ({e})"
                        self.engine = "sapi"
            if not (sys.platform == "win32" and self._say_sapi(text)):
                self._say_pyttsx3(text)
        except Exception as e:
            print(f"[tts] voice output disabled: {e}")
            self.enabled = False  # no voice available; keep printing

    def _say_sapi(self, text: str) -> bool:
        try:
            import comtypes
            import comtypes.client
        except ImportError:
            return False
        voice = getattr(self._local, "voice", None)
        if voice is None or getattr(self._local, "gen", 0) != getattr(self, "_sapi_gen", 0):
            try:
                comtypes.CoInitialize()  # each thread that uses COM must initialise it
            except OSError:
                pass
            voice = comtypes.client.CreateObject("SAPI.SpVoice")
            try:  # pick the configured Windows voice (Zira = female), not just the system default
                voices = voice.GetVoices()
                for i in range(voices.Count):
                    if self.sapi_voice in voices.Item(i).GetDescription().lower():
                        voice.Voice = voices.Item(i)
                        break
            except Exception:
                pass
            self._local.voice = voice
            self._local.gen = getattr(self, "_sapi_gen", 0)
        voice.Rate = max(-10, min(10, round((self.rate - 180) / 18)))
        for sentence in split_sentences(text) or [text]:  # sentence by sentence, so it can stop gracefully
            if self._stop.is_set() or self._soft.is_set():
                break
            voice.Speak(sentence, 1)  # 1 = SVSFlagsAsync: returns at once, so we can stop it
            while not voice.WaitUntilDone(100):
                if self._stop.is_set():
                    voice.Speak("", 3)  # async + purge: stop talking now
                    break
        return True

    def _say_pyttsx3(self, text: str) -> None:
        import pyttsx3

        # A fresh engine per utterance avoids pyttsx3's known hang on repeated runAndWait().
        engine = pyttsx3.init()
        engine.setProperty("rate", self.rate)
        engine.say(text)
        engine.runAndWait()
        engine.stop()
