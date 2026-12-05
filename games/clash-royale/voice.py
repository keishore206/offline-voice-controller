"""Local, offline, low-latency speech recognition with a vocabulary restricted to Clash Royale callouts."""
import json
import os
import queue
import threading
import time

import subprocess

import cards
import parser as cmdparser

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(HERE, "models", "vosk-model-small-en-us-0.15")
RATE = 16000
BLOCK = 1600  # 100 ms chunks

POS_PHRASES = [
    "left bridge", "right bridge", "the bridge", "middle", "center", "left", "right", "left lane",
    "right lane", "left side", "right side", "left tower", "right tower", "my left tower", "my right tower",
    "enemy left tower", "enemy right tower", "their left tower", "their right tower", "enemy tower",
    "enemy king", "their king", "enemy king tower", "king", "king tower", "behind king", "behind the king",
    "behind king tower", "back", "back left", "back right", "behind left tower", "behind right tower",
    "front of king", "in front of king", "in front of the king", "enemy left", "enemy right", "enemy middle",
]


LOG_FILE = os.path.join(HERE, "voice_log.txt")
_log_lock = threading.Lock()
_T0 = time.perf_counter()


def vlog(msg):
    """Every voice event + action result goes to voice_log.txt (for diagnosing 'heard but not played')."""
    with _log_lock:
        try:
            with open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {time.perf_counter() - _T0:8.2f}  {msg}\n")
        except Exception:
            pass


# acceptance thresholds (accented speech + noise often gives low but correct confidences:
# the strict grammar already guarantees the text is a valid command, so we can accept low scores)
MIN_CONF_PLAY = 0.10      # recognised command that contains a card
MIN_CONF_REJECT = 0.20    # engine "rejected" it, but its best guess is a full card+place command
MIN_CONF_SPECIAL = 0.55   # cancel / repeat / cycle: short words that noise can trigger
HYP_STALL = 0.75          # partial result stuck this long (noise keeps the utterance open) -> act on it


def make_listener(deck, on_final, on_partial=None, engine=None, on_level=None, denoise=True, on_stats=None):
    if engine == "vosk":
        return VoiceListener(deck, on_final, on_partial)
    return SapiListener(deck, on_final, on_partial, on_level, denoise=denoise, on_stats=on_stats)


class SapiListener(threading.Thread):
    """Windows built-in offline recognizer driven by a strict command grammar (no download needed).
    With denoise=True the mic goes through the AI noise filter (denoise.py) before the recognizer."""

    def __init__(self, deck, on_final, on_partial=None, on_level=None, denoise=True, on_stats=None):
        super().__init__(daemon=True)
        self.deck = deck
        self.on_final, self.on_partial, self.on_level, self.on_stats = on_final, on_partial, on_level, on_stats
        self.ai = False
        if denoise:
            try:
                import denoise as dn
                self.ai = dn.available()
                if not self.ai:
                    vlog("AI noise filter: models/onnxruntime missing - using the raw mic")
            except Exception as e:
                vlog(f"AI noise filter unavailable: {e}")
        card_phrases = cards.spoken_card_phrases(deck)
        gfile = os.path.join(HERE, "grammar.txt")
        with open(gfile, "w") as f:
            f.write("VERB\t" + "|".join(["drop", "play", "put", "place", "deploy", "send", "use", "throw"]) + "\n")
            f.write("CARD\t" + "|".join(card_phrases) + "\n")
            f.write("PREP\t" + "|".join(["in the", "on the", "at the", "to the", "in", "on", "at", "the", "to"]) + "\n")
            f.write("POS\t" + "|".join(POS_PHRASES) + "\n")
            # no bare "stop"/"again": background noise was being matched to them (cleared the queue)
            f.write("SPECIAL\t" + "|".join(["cancel", "cancel that", "same again", "repeat", "cycle"]) + "\n")
        self.lock = threading.Lock()
        self.hyp = None            # (text, time) of the latest partial in the current utterance
        self.fired = None          # text already executed for the current utterance (from a stalled partial)
        vlog("=== voice listener starting, deck=%s, AI noise filter %s"
             % (sorted(deck) if deck else "ALL", "ON" if self.ai else "off"))
        self.proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             os.path.join(HERE, "sapi_listener.ps1"), gfile] + (["PCM"] if self.ai else []),
            stdin=subprocess.PIPE if self.ai else None, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            bufsize=0, creationflags=0x08000000)
        self.mic = None
        import atexit
        atexit.register(lambda: self.proc.poll() is None and self.proc.kill())

    def _feed(self, pcm):
        try:
            self.proc.stdin.write(pcm)
        except (OSError, ValueError):
            pass

    def _status(self, msg):
        if self.on_partial:
            self.on_partial(msg)

    def _judge(self, text, conf, rejected):
        """-> (accept?, reason)"""
        acts = cmdparser.parse(text, self.deck)
        if not acts:
            return False, "no command in it"
        plays = [a for a in acts if a["kind"] == "play"]
        if not plays:
            return (conf >= MIN_CONF_SPECIAL and not rejected), f"special word needs conf {MIN_CONF_SPECIAL}"
        if rejected:
            has_pos = any(w in text.lower().split() for w in cmdparser.POS_WORDS)
            return (conf >= MIN_CONF_REJECT and has_pos), f"rejected guess needs card+place and conf {MIN_CONF_REJECT}"
        return conf >= MIN_CONF_PLAY, f"conf below {MIN_CONF_PLAY}"

    def _fire(self, text, t_end, why):
        vlog(f"   -> EXECUTE '{text}' ({why})")
        self.on_final(text, t_end)

    def _stall_watch(self):
        """Noise can keep an utterance 'open' so the final result never comes: act on a stable partial."""
        while True:
            time.sleep(0.05)
            with self.lock:
                h, fired = self.hyp, self.fired
            if not h or fired is not None or time.perf_counter() - h[1] < HYP_STALL:
                continue
            text = h[0]
            acts = cmdparser.parse(text, self.deck)
            has_pos = any(w in text.lower().split() for w in cmdparser.POS_WORDS)
            if any(a["kind"] == "play" and a.get("card") for a in acts) and has_pos:
                with self.lock:
                    if self.hyp is not h or self.fired is not None:
                        continue
                    self.fired = text
                self._fire(text, h[1], "partial stalled %.2fs - noise?" % HYP_STALL)
                self._status(f"(acted on partial: {text})")

    def _start_mic(self):
        import denoise as dn
        self.mic = dn.DenoisedMic(self._feed, on_stats=self.on_stats)
        self.mic.start()
        time.sleep(1.0)
        if self.mic.error:
            vlog(f"AI noise filter mic error: {self.mic.error}")
            self._status(f"⚠ mic error: {self.mic.error}")

    def run(self):
        threading.Thread(target=self._stall_watch, daemon=True).start()
        if self.ai:
            threading.Thread(target=self._start_mic, daemon=True).start()
        for raw in self.proc.stdout:
            line = raw.decode("utf-8", "replace")
            parts = line.strip().split("|")
            kind = parts[0]
            if kind == "LEVEL":
                if self.on_level:
                    self.on_level(int(parts[1] or 0))
                continue
            vlog(line.strip())
            if kind == "START":
                with self.lock:
                    self.hyp, self.fired = None, None
            elif kind == "HYP":
                with self.lock:
                    self.hyp = (parts[1], time.perf_counter())
                self._status(parts[1])
            elif kind in ("FINAL", "REJECT"):
                text = parts[1] if len(parts) > 1 else ""
                try:
                    conf = float(parts[2].replace(",", ".")) if len(parts) > 2 and parts[2] else 0.0
                except ValueError:
                    conf = 0.0
                with self.lock:
                    fired, hyp, self.fired, self.hyp = self.fired, self.hyp, None, None
                if kind == "REJECT" and fired is None and hyp:
                    # noise made the engine throw the utterance away: fall back to the last partial
                    # if it already was a full "card + place" command
                    h = hyp[0]
                    if any(a["kind"] == "play" and a.get("card") for a in cmdparser.parse(h, self.deck)) \
                            and any(w in h.lower().split() for w in cmdparser.POS_WORDS) \
                            and (not text or len(h) >= len(text)):
                        self._fire(h, hyp[1], "rejected (noise) - using last partial")
                        continue
                if not text:
                    self._status("(didn't catch that - too noisy? say it again)")
                    continue
                if fired is not None:
                    # already executed from the stalled partial; only run anything new at the end
                    rest = text[len(fired):].strip() if text.lower().startswith(fired.lower()) else ""
                    if rest and any(a["kind"] == "play" and a.get("card") for a in cmdparser.parse(rest, self.deck)):
                        self._fire(rest, time.perf_counter(), "rest of utterance")
                    else:
                        vlog("   (already executed from partial)")
                    continue
                ok, why = self._judge(text, conf, kind == "REJECT")
                if ok:
                    self._fire(text, time.perf_counter(), f"{kind.lower()} conf {conf:.2f}")
                else:
                    vlog(f"   -> IGNORED: {why}")
                    self._status(f"(ignored, unsure {conf:.2f}: {text})")
            elif kind == "PROBLEM":
                self._status({"TooNoisy": "⚠ too noisy - move closer / use earphones mic",
                              "TooSoft": "⚠ voice too soft - speak louder / closer",
                              "TooLoud": "⚠ too loud - move the mic away",
                              "NoSignal": "⚠ no mic signal - check the microphone",
                              "TooFast": "⚠ speaking too fast", "TooSlow": "⚠ speaking too slow"}
                             .get(parts[1], "⚠ audio: " + parts[1]))
            elif kind == "READY":
                self._status("ready - speak a command")
        err = self.proc.stderr.read().decode("utf-8", "replace")
        vlog("speech engine stopped: " + err[:500])
        self._status("speech engine stopped: " + err[:200])


class VoiceListener(threading.Thread):
    """Vosk engine. Calls on_partial(text) while speaking and on_final(text, t_end) when an utterance ends."""

    def __init__(self, deck, on_final, on_partial=None, device=None):
        super().__init__(daemon=True)
        import vosk
        vosk.SetLogLevel(-1)
        self.model = vosk.Model(MODEL_DIR)
        words = cmdparser.grammar_words(deck)
        self.rec = vosk.KaldiRecognizer(self.model, RATE, json.dumps(words + ["[unk]"]))
        try:  # shorter end-of-speech detection where supported -> lower latency
            self.rec.SetEndpointerDelays(5.0, 0.35, 10.0)
        except Exception:
            pass
        self.on_final, self.on_partial = on_final, on_partial
        self.device = device
        self.q = queue.Queue()
        self.running = True
        self.level = 0.0

    def _cb(self, indata, frames, t, status):
        self.q.put(bytes(indata))

    def run(self):
        import sounddevice as sd
        with sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1,
                               callback=self._cb, device=self.device):
            last_partial = ""
            while self.running:
                data = self.q.get()
                if self.rec.AcceptWaveform(data):
                    text = json.loads(self.rec.Result()).get("text", "").replace("[unk]", "").strip()
                    last_partial = ""
                    if text:
                        self.on_final(text, time.perf_counter())
                elif self.on_partial:
                    p = json.loads(self.rec.PartialResult()).get("partial", "")
                    if p and p != last_partial:
                        last_partial = p
                        self.on_partial(p)
