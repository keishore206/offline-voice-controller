"""
Self-play voice demo: a simple 'coach' decides what to say, Windows TTS speaks it into a WAV,
the same offline speech engine recognises it, and the normal controller pipeline deploys it.
  python voice_bot.py
"""
import os
import subprocess
import threading
import time

import cards
import main

HERE = os.path.dirname(os.path.abspath(__file__))
WAV_DIR = os.path.join(HERE, "voice_cache")
PS = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]

# lane plan: everything goes right lane, spells on the enemy right tower
SAY = {
    "giant": "giant right bridge",
    "mini pekka": "mini pekka right bridge",
    "knight": "knight right bridge",
    "musketeer": "musketeer right",
    "archers": "archers right",
    "minions": "minions right bridge",
    "fireball": "fireball enemy right tower",
    "arrows": "arrows enemy right tower",
}
PREFER = ["mini pekka", "knight", "musketeer", "archers", "minions", "fireball", "arrows", "giant"]
SUPPORT = ["musketeer", "archers", "minions"]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class VoiceBot(threading.Thread):
    def __init__(self, ctl):
        super().__init__(daemon=True)
        self.ctl = ctl
        os.makedirs(WAV_DIR, exist_ok=True)
        self.last_cmd = 0
        self._write_grammar()
        self.rec = subprocess.Popen(PS + [os.path.join(HERE, "sapi_listener.ps1"),
                                          os.path.join(HERE, "grammar.txt"), "STDIN"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                                    creationflags=0x08000000)
        self.rec.stdout.readline()  # READY
        self.results = []

    def _write_grammar(self):
        import voice
        deck = self.ctl.vis.deck
        phrases = cards.spoken_card_phrases(deck)
        with open(os.path.join(HERE, "grammar.txt"), "w") as f:
            f.write("VERB\tdrop|play|put|place|deploy|send|use|throw\n")
            f.write("CARD\t" + "|".join(phrases) + "\n")
            f.write("PREP\tin the|on the|at the|to the|in|on|at|the|to\n")
            f.write("POS\t" + "|".join(voice.POS_PHRASES) + "\n")
            f.write("SPECIAL\tcancel|stop|same again|again|repeat|cycle\n")

    def wav_for(self, text):
        path = os.path.join(WAV_DIR, text.replace(" ", "_") + ".wav")
        if not os.path.exists(path):
            subprocess.run(PS + [os.path.join(HERE, "tts.ps1"), text, path], creationflags=0x08000000)
        return path

    def speak(self, text):
        """TTS -> WAV -> offline speech engine -> controller (exactly what happens with a real voice)."""
        wav = self.wav_for(text)
        self.ctl.emit("partial", f"🔊 coach says: “{text}”")
        self.rec.stdin.write(wav + "\n")
        self.rec.stdin.flush()
        line = self.rec.stdout.readline().strip()
        parts = line.split("|")
        if parts[0] != "FINAL":
            log(f"SAID '{text}'  -> not recognised")
            return
        heard, conf, ms = parts[1], parts[2], parts[3]
        log(f"SAID '{text}'  -> HEARD '{heard}' (conf {conf}, {ms})")
        self.results.append((text, heard))
        self.ctl.handle_text(heard, time.perf_counter())

    def busy(self):
        return not self.ctl.actions.empty() or time.perf_counter() - self.last_cmd < 1.2

    def run(self):
        for t in set(SAY.values()):          # pre-render the voice lines
            self.wav_for(t)
        for s in SUPPORT:
            self.wav_for(f"giant right bridge then {SAY[s]}")
        log("voice lines ready - waiting for battle")
        self.last_cmd = 0
        started, gone_since = False, None
        while True:
            hand, el, _ = self.ctl.snapshot()
            in_battle = el >= 0.5 and any(hand)
            if not started:
                if in_battle:
                    started = True
                    log("BATTLE STARTED", hand, el)
                    self.ctl.emit("log", "battle detected - coach is playing")
                time.sleep(0.3)
                continue
            if not in_battle:
                gone_since = gone_since or time.time()
                if time.time() - gone_since > 8:
                    log("BATTLE OVER")
                    self.ctl.emit("log", "battle over")
                    break
                time.sleep(0.3)
                continue
            gone_since = None
            if self.busy():
                time.sleep(0.1)
                continue
            text = self.decide(hand, el)
            if text:
                self.last_cmd = time.perf_counter()
                self.speak(text)
            time.sleep(0.15)
        ok = len(self.ctl.lat)
        log(f"SUMMARY: {len(self.results)} voice commands, {ok} deploys, "
            f"avg reaction {sum(self.ctl.lat)/max(ok,1):.0f} ms")

    def decide(self, hand, el):
        known = [h for h in hand if h in SAY]
        if not known:
            return None
        # big push: giant + support when we can afford both
        if "giant" in known and el >= 8.5:
            sup = next((s for s in SUPPORT if s in known), None)
            if sup and el >= 5 + cards.cost(sup) - 0.3:
                return f"giant right bridge then {SAY[sup]}"
            return SAY["giant"]
        if el < 7:            # keep elixir for a push / don't spam
            return None
        for c in PREFER:
            if c in known and c != "giant" and cards.cost(c) <= el:
                return SAY[c]
        return None


def run():
    ctl = main.Controller()
    ov = main.Overlay(ctl)
    bot = VoiceBot(ctl)
    bot.start()
    ov.root.mainloop()


if __name__ == "__main__":
    run()
