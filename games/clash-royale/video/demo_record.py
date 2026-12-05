"""
Record the live demo:
  minimize every window -> phone mirror + overlay on screen -> start ffmpeg screen recording
  -> tap OK (Training Camp) -> a coach speaks each move with Kokoro's female voice, the offline
  recognizer hears that audio, and the normal controller deploys the card -> stop when the match ends.
Writes rec/raw.mp4 + rec/events.json (everything timestamped relative to the first recorded frame).
"""
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import cards  # noqa: E402
import demo_lines  # noqa: E402
import kokoro_tts  # noqa: E402
import main  # noqa: E402
import screen  # noqa: E402

OUT = os.path.join(HERE, "rec")
PS = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
EVENTS = []
REC = {"t0": None, "proc": None}
END_SILENCE = 0.18   # what the live recognizer waits after you stop talking


def ev(kind, **kw):
    EVENTS.append(dict(kind=kind, t=time.perf_counter(), **kw))


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def minimize_all():
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "(New-Object -ComObject Shell.Application).MinimizeAll()"], creationflags=0x08000000)
    time.sleep(1.2)


def start_recording():
    os.makedirs(OUT, exist_ok=True)
    raw = os.path.join(OUT, "raw.mp4")
    p = subprocess.Popen(["ffmpeg", "-y", "-hide_banner", "-f", "gdigrab", "-framerate", "30", "-draw_mouse", "0",
                          "-i", "desktop", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
                          "-pix_fmt", "yuv420p", raw],
                         stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000)
    REC["proc"] = p

    def reader():
        buf = b""
        while True:
            ch = p.stderr.read(1)
            if not ch:
                break
            if ch in b"\r\n":
                line = buf.decode(errors="ignore")
                buf = b""
                m = re.search(r"frame=\s*(\d+)", line)
                if m and REC["t0"] is None and int(m.group(1)) > 0:
                    REC["t0"] = time.perf_counter() - int(m.group(1)) / 30.0
                    log("recording started")
            else:
                buf += ch
    threading.Thread(target=reader, daemon=True).start()
    while REC["t0"] is None:
        time.sleep(0.05)


def stop_recording():
    p = REC["proc"]
    try:
        p.stdin.write(b"q")
        p.stdin.flush()
        p.wait(timeout=30)
    except Exception:
        p.kill()


class Coach(threading.Thread):
    def __init__(self, ctl, ov):
        super().__init__(daemon=True)
        self.ctl, self.ov = ctl, ov
        demo_lines.write_grammar(ctl.vis.deck)
        self.rec = subprocess.Popen(PS + [os.path.join(ROOT, "sapi_listener.ps1"), demo_lines.GRAMMAR, "STDIN"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                                    creationflags=0x08000000)
        self.rec.stdout.readline()  # READY
        self.variants = {k: itertools.cycle(v) for k, v in demo_lines.SAY.items()}
        self.last_cmd = 0
        self.n_said = 0

    def speak(self, text):
        p24, p16, dur = kokoro_tts.say(text)
        t_say = time.perf_counter()
        ev("say", text=text, wav=p24, dur=dur)
        self.ctl.emit("partial", f"🔊 “{text}”")
        self.rec.stdin.write(p16 + "\n")
        self.rec.stdin.flush()
        line = self.rec.stdout.readline().strip()
        t_end = t_say + dur + END_SILENCE
        while time.perf_counter() < t_end:   # deploy only after the sentence has been spoken
            time.sleep(0.005)
        parts = line.split("|")
        self.n_said += 1
        if parts[0] != "FINAL":
            log(f"SAID '{text}' -> not recognised")
            ev("heard", said=text, text="", conf=0)
            return
        heard, conf = parts[1], float(parts[2])
        log(f"SAID '{text}' -> HEARD '{heard}' ({conf:.2f})")
        ev("heard", said=text, text=heard, conf=conf)
        n0 = self.finals()
        import parser as P
        expected = max(1, len([a for a in P.parse(heard, self.ctl.vis.deck) if a["kind"] == "play"]))
        self.ctl.handle_text(heard, t_end)
        # wait until every card in this command is resolved (deployed / not in hand / skipped)
        t_wait = time.perf_counter()
        while self.finals() - n0 < expected and time.perf_counter() - t_wait < 8:
            time.sleep(0.03)
        time.sleep(0.4)

    @staticmethod
    def finals():
        return sum(1 for e in EVENTS if e["kind"] == "act" and
                   re.search("DEPLOYED|NOT IN HAND|did not|skipped", e["status"]))

    def busy(self):
        return not self.ctl.actions.empty() or time.perf_counter() - self.last_cmd < 0.5

    def line_for(self, card):
        return next(self.variants[card])

    def decide(self, hand, el):
        known = [h for h in hand if h in demo_lines.SAY]
        if not known:
            return None
        if "giant" in known and el >= 8.5:
            sup = next((s for s in ("musketeer", "archers", "minions") if s in known), None)
            if sup and el >= 5 + cards.cost(sup) - 0.3:
                return next(c for c in demo_lines.COMBOS if sup in c)
            return self.line_for("giant")
        if el < 7:
            return None
        for c in ["mini pekka", "knight", "musketeer", "archers", "minions", "fireball", "arrows"]:
            if c in known and cards.cost(c) <= el:
                return self.line_for(c)
        return None

    def run(self):
        try:
            self._run()
        except Exception as e:
            log("coach error", e)
        finally:
            self.finish()

    def _run(self):
        for t in demo_lines.all_lines():      # pre-render every voice line before recording
            kokoro_tts.say(t)
        log("voice lines ready")
        start_recording()
        ev("rec_start")
        if "--no-ok" not in sys.argv:
            time.sleep(3.0)
            ev("tap_ok")
            log("tapping OK on the phone")
            # click OK through the mirror window (adb taps are unreliable on menus)
            self.ctl.scr.tap(0.6824, 0.5821)
        t_ok = time.perf_counter()
        retried = False
        started, gone_since = False, None
        while time.perf_counter() - t_ok < 330:
            hand, el, _ = self.ctl.snapshot()
            in_battle = el >= 0.5 and any(hand)
            if not started:
                if in_battle:
                    started = True
                    ev("battle_start")
                    log("BATTLE STARTED", hand, el)
                elif not retried and time.perf_counter() - t_ok > 14 and "--no-ok" not in sys.argv:
                    retried = True       # still on the dialog? press OK over USB as a fallback
                    log("retrying OK over USB")
                    dev = screen.device_size() or (1080, 2340)
                    screen.adb("shell", "input", "swipe",
                               *[str(v) for v in (int(0.6824 * dev[0]), int(0.5821 * dev[1]))] * 2, "120")
                elif time.perf_counter() - t_ok > 45:
                    log("battle never started")
                    return
                time.sleep(0.2)
                continue
            if not in_battle:
                if gone_since is None:
                    gone_since = time.perf_counter()
                    ev("battle_gone")
                if time.perf_counter() - gone_since > 14:   # let the result banner finish
                    ev("battle_end")
                    log("BATTLE OVER")
                    return
                time.sleep(0.2)
                continue
            gone_since = None
            if self.busy():
                time.sleep(0.05)
                continue
            text = self.decide(hand, el)
            if text:
                self.last_cmd = time.perf_counter()
                self.speak(text)
            time.sleep(0.1)

    def finish(self):
        if REC["proc"]:
            ev("rec_stop")
            stop_recording()
        t0 = REC["t0"] or 0
        x, y, w, h = self.ctl.scr.rect
        ox, oy = self.ov.root.winfo_rootx(), self.ov.root.winfo_rooty()
        ow, oh = self.ov.root.winfo_width(), self.ov.root.winfo_height()
        data = {
            "phone_rect": [x, y, w, h], "overlay_rect": [ox, oy, ow, oh],
            "lat": self.ctl.lat, "said": self.n_said,
            "events": [dict(e, t=round(e["t"] - t0, 3)) for e in EVENTS],
        }
        with open(os.path.join(OUT, "events.json"), "w") as f:
            json.dump(data, f, indent=1)
        log(f"DONE: {self.n_said} voice commands, {len(self.ctl.lat)} deploys, "
            f"avg {sum(self.ctl.lat) / max(1, len(self.ctl.lat)):.0f} ms")
        self.rec.kill()
        os._exit(0)


def run():
    minimize_all()
    ctl = main.Controller()
    orig_emit = ctl.emit

    def emit(kind, data):
        if kind == "act":
            ev("act", label=data[0], status=data[1])
        elif kind == "heard":
            ev("parsed", text=data[0], acts=[(a.get("card"), a.get("pos")) for a in data[1] if a["kind"] == "play"])
        orig_emit(kind, data)
    ctl.emit = emit
    ov = main.Overlay(ctl)
    ov.root.update()
    ov.root.after(400, lambda: Coach(ctl, ov).start())
    ov.root.mainloop()


if __name__ == "__main__":
    run()
