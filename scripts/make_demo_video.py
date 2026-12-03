"""Makes a demo video of the assistant doing its tasks for real - narrated with Kokoro female voices,
with subtitles, title cards and transitions.

    python scripts\\make_demo_video.py                 record everything, then render
    python scripts\\make_demo_video.py --only 3,4      record only these segments (1-based)
    python scripts\\make_demo_video.py --render-only   re-render from the last recording

Voices (all Kokoro, female):  you = bf_emma (UK) · assistant = af_heart (US) · narrator = af_bella (US)
Output: demo_video/Offline_Voice_Assistant_demo.mp4 (+ .srt). Work files: demo_video/work/

While recording, the script uses the real mouse and keyboard - don't touch the PC.
Everything the demo creates (documents, downloads, screenshots) is removed afterwards, and the
volume and brightness are put back.
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402

import imageio_ffmpeg  # noqa: E402

FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
OUT = ROOT / "demo_video"
WORK = OUT / "work"
FINAL = OUT / "Offline_Voice_Assistant_demo.mp4"
W, H = 1920, 1080  # full HD, so the assistant window's text stays readable
FPS_REC, FPS = 15, 30
SR = 24000
XFADE = 0.7
VOICE = {"user": "bf_emma", "assistant": "af_heart", "narrator": "af_bella"}
TRANSITIONS = ["fade", "slideleft", "circleopen", "wipeleft", "smoothleft", "dissolve", "radial", "slideup",
               "fadeblack", "circlecrop", "smoothup", "wiperight"]
FONT = {"regular": r"C:\Windows\Fonts\segoeui.ttf", "semi": r"C:\Windows\Fonts\seguisb.ttf",
        "bold": r"C:\Windows\Fonts\segoeuib.ttf"}

INTRO = dict(title="Offline Voice Assistant",
             narration="Meet your offline voice assistant. Talk or type a task in simple English. It plans a "
                       "workflow, shows it to you, asks if it's correct, and only then does it, right here on your PC.")
OUTRO = dict(title="And there's more",
             narration="There's more. Say computer to talk hands-free, or press control, alt, space from any app. "
                       "Speak Tamil or Hindi. Pick from fifty-four natural voices. And it all runs on your own PC.",
             bullets=["Hands-free: \u201cComputer, play a song\u201d", "Ctrl + Alt + Space from any app",
                      "Speak Tamil or Hindi \u2014 translated on your PC", "54 natural Kokoro voices",
                      "WhatsApp, reminders, routines, files and more", "Your voice, screen and files stay on your PC"])

SEGMENTS = [
    dict(title="Plan, check, then act",
         narration="Tell it a task in plain English. It turns it into a workflow, shows each step, and asks if "
                   "it's correct before it does anything.",
         steps=[("open word in my pc and type hello from my offline assistant", ["yes"])], cleanup="word_nosave"),
    dict(title="Change the plan by talking",
         narration="Not quite right? Just say what to change. Here a one minute timer becomes ten seconds, and "
                   "it rings with a voice and a pop-up.",
         steps=[("set a timer for 1 minute", ["change 1 minute to 10 seconds", "yes"])],
         wait_for="Time's up", close_popup=True),
    dict(title="Draw in Paint",
         narration="It can use the mouse like a person. Open Paint, and draw a house.",
         steps=[("open paint and draw a house", ["yes"])], cleanup="paint_nosave"),
    dict(title="Music and video",
         narration="Play a song on YouTube, and pause it again.",
         steps=[("play a song", ["yes"]), ("pause the song", ["yes"])]),
    dict(title="Control web pages",
         narration="It clicks and types on web pages by name, in its own Chrome window. Open a YouTube "
                   "channel, or search Google.",
         steps=[("open mr beast channel", ["yes"]), ("search google for best physics books", ["yes"])]),
    dict(title="Save pictures from Google",
         narration="Ask for a picture. It picks one on Google Images, and saves it in your Downloads folder.",
         steps=[("download the second car image", ["yes"])], cleanup="downloads"),
    dict(title="Volume, brightness and your PC",
         narration="Change the volume or the screen brightness, or ask for the time and the battery level.",
         steps=[("set volume to 30", ["yes"]), ("dim the screen", ["yes"]), ("what time is it", ["yes"]),
                ("battery level", ["yes"])], cleanup="levels"),
    dict(title="Files, with safety checks",
         narration="Take a screenshot, rename it, zip it, and delete it. Anything that can't be undone gets a "
                   "second question first.",
         steps=[("take a screenshot", ["yes"]), ("rename it to demo shot", ["yes"]), ("zip it", ["yes"]),
                ("delete it", ["yes", "yes"])], cleanup="screenshots"),
    dict(title="Writing with the local AI",
         narration="The local AI writes for you. Here it writes a leave letter in Word, without the internet.",
         steps=[("write a leave letter for 2 days because of fever", ["yes"])], cleanup="documents"),
    dict(title="Tables in Excel",
         narration="Or it makes a table in Excel from what you say.",
         steps=[("make a table of marks maths 90 physics 85 chemistry 78 in excel", ["yes"])], cleanup="documents"),
    dict(title="Routines",
         narration="Save any task as a routine, then run it again with a single word.",
         steps=[("what time is it", ["yes"]), ("save this as time check", []), ("time check", ["yes"]),
                ("forget time check", [])]),
    dict(title="Free-form requests",
         narration="It also understands requests that aren't fixed commands. The local AI works out what you mean.",
         steps=[("it's way too loud", ["yes"])], cleanup="levels"),
]


# ============================================================================ audio
def clean_for_speech(text: str) -> str:
    text = re.sub(r"[\U00010000-\U0010FFFF\u2600-\u27BF]", "", text)  # emoji
    text = re.sub(r"[A-Za-z]:\\[^\s;,]+", "a file", text)               # long Windows paths
    return " ".join(text.split())


def synth(kv, text: str, kind: str) -> tuple[np.ndarray, list[tuple[float, float, str]]]:
    """Kokoro audio for a text, sentence by sentence; cues = (offset, duration, sentence)."""
    from voice_controller.tts import split_sentences

    voice = VOICE[kind]
    lang = "en-gb" if voice.startswith("b") else "en-us"
    parts, cues, pos = [], [], 0.0
    for s in split_sentences(clean_for_speech(text)) or [clean_for_speech(text)]:
        if not re.search(r"[A-Za-z0-9]", s):
            continue
        with kv.lock:
            a, sr = kv.kokoro.create(s, voice=voice, speed=1.0, lang=lang)
        a = np.asarray(a, dtype=np.float32)
        cues.append((pos, len(a) / SR, s))
        gap = np.zeros(int(0.12 * SR), dtype=np.float32)
        parts += [a, gap]
        pos += len(a) / SR + 0.12
    return (np.concatenate(parts) if parts else np.zeros(1, np.float32)), cues


def write_wav(path: Path, samples: np.ndarray) -> None:
    pcm = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32767


# ============================================================================ recording
class Recorder:
    """Screen -> 1280x720 H.264 at 15 fps, with the mouse pointer drawn in. Keeps real time by
    repeating frames if the PC is busy."""

    def __init__(self, path: Path):
        self.path = path
        self.proc = subprocess.Popen(
            [FFMPEG, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
             "-r", str(FPS_REC), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
             "-pix_fmt", "yuv420p", str(path)], stdin=subprocess.PIPE)
        self.stop_flag = threading.Event()
        self.frames = 0
        self.t0 = time.time()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    @staticmethod
    def _cursor(draw: ImageDraw.ImageDraw, x: float, y: float) -> None:
        s = 1.25 * W / 1280
        pts = [(0, 0), (0, 17), (4.5, 13), (8, 20), (10.5, 19), (7, 12), (12.5, 12)]
        poly = [(x + px * s, y + py * s) for px, py in pts]
        draw.polygon(poly, fill=(255, 255, 255), outline=(0, 0, 0))

    def _loop(self) -> None:
        import mss
        import pyautogui

        with mss.mss() as sct:
            mon = sct.monitors[1]
            sx, sy = W / mon["width"], H / mon["height"]
            last = None
            while not self.stop_flag.is_set():
                try:
                    shot = sct.grab(mon)
                    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
                    if img.size != (W, H):
                        img = img.resize((W, H), Image.BILINEAR)
                    mx, my = pyautogui.position()
                    self._cursor(ImageDraw.Draw(img), (mx - mon["left"]) * sx, (my - mon["top"]) * sy)
                    last = img.tobytes()
                except Exception:
                    pass
                due = int((time.time() - self.t0) * FPS_REC) + 1
                while last and self.frames < due:
                    self.proc.stdin.write(last)
                    self.frames += 1
                time.sleep(max(0.0, self.t0 + self.frames / FPS_REC - time.time()))

    def stop(self) -> float:
        self.stop_flag.set()
        self.thread.join()
        self.proc.stdin.close()
        self.proc.wait()
        return self.frames / FPS_REC


class Timeline:
    """Voice clips of one recording, never overlapping, in the order they were said."""

    def __init__(self, k: int):
        self.k = k
        self.end = 0.0
        self.items: list[dict] = []
        self.lock = threading.Lock()

    def place(self, t_rel: float, audio: np.ndarray, cues, kind: str) -> float:
        with self.lock:
            start = max(t_rel, self.end)
            self.end = start + len(audio) / SR + 0.25
            path = WORK / f"clip{self.k:02d}_{len(self.items):03d}_{kind}.wav"
            write_wav(path, audio)
            self.items.append({"start": start, "dur": len(audio) / SR, "wav": path.name, "kind": kind,
                               "cues": [[o, d, s] for o, d, s in cues]})
            return start


# ============================================================================ the demo run
class Demo:
    def __init__(self, app, kv, segments, numbers):
        self.app, self.kv = app, kv
        self.segments, self.numbers = segments, numbers
        self.q: queue.Queue = queue.Queue()
        self.busy_synth = False
        self.timeline: Timeline | None = None
        self.t0 = 0.0
        self.heard: list[str] = []
        self.levels = None
        threading.Thread(target=self._narrator, daemon=True).start()

    # ---- the assistant's own words become Kokoro audio on the timeline
    def on_say(self, text: str) -> None:
        if self.timeline is not None:
            self.heard.append(text)
            self.q.put((time.time(), text, self.timeline))

    def _narrator(self) -> None:
        while True:
            t, text, tl = self.q.get()
            self.busy_synth = True
            try:
                audio, cues = synth(self.kv, text, "assistant")
                tl.place(t - self.t0, audio, cues, "assistant")
            except Exception as e:
                print("  narration failed:", e)
            finally:
                self.busy_synth = self.q.qsize() > 0

    def rel(self) -> float:
        return time.time() - self.t0

    def voice_idle(self) -> bool:
        return self.q.empty() and not self.busy_synth

    def wait(self, cond, timeout: float = 240) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.1)
        print("  (timeout waiting)")
        return False

    def wait_voice(self, extra: float = 0.0) -> None:
        self.wait(self.voice_idle, 120)
        self.wait(lambda: self.rel() >= self.timeline.end + extra, 120)

    # ---- typing like a person, with the user's voice
    def say_and_type(self, text: str) -> None:
        audio, cues = synth(self.kv, text, "user")
        self.wait_voice(-0.2)
        start = self.timeline.place(self.rel(), audio, cues, "user")
        self.wait(lambda: self.rel() >= start, 30)
        dur = len(audio) / SR
        self.app.ui(lambda: self.app.entry.delete(0, "end"))
        per = min(0.06, max(0.015, dur * 0.8 / max(1, len(text))))
        for ch in text:
            self.app.ui(lambda c=ch: self.app.entry.insert("end", c))
            time.sleep(per)
        self.wait(lambda: self.rel() >= start + dur, 30)
        time.sleep(0.3)
        self.app.ui(self.app.submit)

    def command(self, cmd: str, answers: list[str]) -> None:
        print(f"  > {cmd}")
        self.say_and_type(cmd)
        time.sleep(0.6)
        while True:
            self.wait(lambda: self.app.asking or not self.app.busy, 300)
            if self.app.asking:
                ans = answers.pop(0) if answers else "yes"
                self.wait_voice(-0.3)
                print(f"    answer: {ans}")
                self.say_and_type(ans)
                self.wait(lambda: not self.app.asking, 30)
                time.sleep(0.4)
                continue
            if not self.app.busy:
                break
        self.wait_voice(0.6)

    # ---- one segment = one recording
    def run_segment(self, n: int, seg: dict) -> None:
        print(f"\n[{n}] {seg['title']}")
        clear_desktop()
        self.heard = []
        rec = Recorder(WORK / f"rec_{n:02d}.mp4")
        self.t0 = rec.t0
        self.timeline = Timeline(n)
        time.sleep(1.2)
        for cmd, answers in seg["steps"]:
            self.command(cmd, list(answers))
        if seg.get("wait_for"):
            self.wait(lambda: any(seg["wait_for"] in h for h in self.heard), 60)
            self.wait_voice(1.0)
        if seg.get("close_popup"):
            time.sleep(1.0)
            close_popup()
        self.wait_voice(1.2)
        tl, self.timeline = self.timeline, None
        duration = rec.stop()
        (WORK / f"clip{n:02d}.json").write_text(json.dumps({"duration": duration, "items": tl.items}, indent=1))
        print(f"  recorded {duration:.1f}s, {len(tl.items)} voice clips")
        cleanup(seg.get("cleanup"), self)

    def run(self) -> None:
        try:
            for n in self.numbers:
                self.run_segment(n, self.segments[n - 1])
        except Exception as e:
            import traceback

            traceback.print_exc()
            print("demo stopped:", e)
        finally:
            restore_levels(self)
            self.app.ui(self.app.close)


# ============================================================================ tidy up after each part
def clear_desktop() -> None:
    """Minimise every window except the assistant, so each part starts on a clean desktop
    (web parts bring the assistant's Chrome window back by themselves)."""
    try:
        import ctypes

        import pygetwindow as gw

        user32 = ctypes.windll.user32
        for w in gw.getAllWindows():
            if not w.title or w.title == "Offline Voice Assistant" or not user32.IsWindowVisible(w._hWnd):
                continue
            if w.title in ("Program Manager", "Windows Input Experience") or w.isMinimized:
                continue
            try:
                w.minimize()
            except Exception:
                pass
        time.sleep(0.8)
    except Exception as e:
        print("  clear desktop:", e)


def close_popup() -> None:
    try:
        import win32con
        import win32gui

        h = win32gui.FindWindow("#32770", "Offline Voice Assistant")
        if h:
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
    except Exception as e:
        print("  popup:", e)


def _windows(match) -> list:
    import pygetwindow as gw

    return [w for w in gw.getAllWindows() if w.title and match(w.title)]


def _close_without_saving(match) -> None:
    from voice_controller.tools import bring_to_front, press_button

    for w in _windows(match):
        try:
            bring_to_front(w)
            w.close()
        except Exception:
            pass
        time.sleep(2.0)
        for d in _windows(lambda t: match(t) or t in ("Microsoft Word", "Microsoft Excel")):
            for label in ("Don't Save", "Don't save"):
                if press_button(d._hWnd, label):
                    time.sleep(1.0)
                    break


def cleanup(kind: str | None, demo: Demo) -> None:
    try:
        if kind == "word_nosave":
            _close_without_saving(lambda t: t.endswith("- Word") or t == "Word")
            if _windows(lambda t: t == "Microsoft Word" or t.endswith("- Word")):
                try:  # the save prompt didn't take the button press: read the screen and click it
                    demo.app.toolbox.click_text("Don't Save")
                except Exception as e:
                    print("  word close:", e)
        elif kind == "paint_nosave":
            _close_without_saving(lambda t: t.endswith("- Paint"))
        elif kind == "downloads":
            for f in Path(os.path.expanduser("~/Downloads")).glob("car_*"):
                if f.stat().st_mtime > demo.started:
                    f.unlink()
        elif kind == "screenshots":
            for f in Path(os.path.expanduser("~/Pictures/Screenshots")).glob("*"):
                if f.stat().st_mtime > demo.started and f.suffix.lower() in (".png", ".zip"):
                    f.unlink()
        elif kind == "documents":
            _close_without_saving(lambda t: t.endswith(("- Word", "- Excel")))
            time.sleep(1.5)
            for f in (Path(os.path.expanduser("~/Documents")) / "Assistant").glob("*"):
                if f.stat().st_mtime > demo.started:
                    try:
                        f.unlink()
                    except OSError:
                        pass
        elif kind == "levels":
            restore_levels(demo)
    except Exception as e:
        print(f"  cleanup {kind}: {e}")


def save_levels(demo: Demo) -> None:
    tb = demo.app.toolbox
    v = tb._volume()
    demo.levels = (round(v.GetMasterVolumeLevelScalar() * 100), v.GetMute(),
                   int(tb._ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness")))


def restore_levels(demo: Demo) -> None:
    if not demo.levels:
        return
    tb = demo.app.toolbox
    vol, mute, bright = demo.levels
    try:
        v = tb._volume()
        v.SetMasterVolumeLevelScalar(vol / 100, None)
        v.SetMute(mute, None)
        tb._ps(f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{bright})")
    except Exception as e:
        print("  restore:", e)


# ============================================================================ title cards
def font(kind: str, size: int):
    try:
        return ImageFont.truetype(FONT[kind], size)
    except OSError:
        return ImageFont.load_default()


def wrap(draw, text: str, f, width: int) -> list[str]:
    lines, cur = [], ""
    for w in text.split():
        t = f"{cur} {w}".strip()
        if draw.textlength(t, font=f) <= width:
            cur = t
        else:
            lines.append(cur)
            cur = w
    return lines + ([cur] if cur else [])


def card_image(path: Path, number: str, title: str, text: str, commands=(), bullets=(), intro=False) -> None:
    s = 1.25 * W / 1280  # layout is designed at 1280 px; drawn 25% larger so the slow zoom stays sharp
    cw, ch = int(W * s), int(H * s)
    y = np.linspace(0, 1, ch)[:, None]
    x = np.linspace(0, 1, cw)[None, :]
    top, bottom = np.array([15, 23, 42]), np.array([30, 58, 138])
    mix = np.clip(0.65 * y + 0.35 * x, 0, 1)[..., None]
    img = Image.fromarray((top * (1 - mix) + bottom * mix).astype(np.uint8))
    glow = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(glow).ellipse((cw * 0.55, -ch * 0.3, cw * 1.25, ch * 0.7), fill=90)
    img = Image.composite(Image.new("RGB", (cw, ch), (59, 130, 246)), img, glow.filter(ImageFilter.GaussianBlur(120)))
    d = ImageDraw.Draw(img)
    pad = int(90 * s)
    icon = ROOT / "assets" / "assistant.png"
    if icon.exists():
        ic = Image.open(icon).convert("RGBA").resize((int(84 * s), int(84 * s)))
        img.paste(ic, (pad, int(70 * s)), ic)
    d.text((pad + int(104 * s), int(84 * s)), "Offline Voice Assistant", font=font("semi", int(26 * s)),
           fill=(191, 219, 254))
    if number:
        d.text((cw - pad, int(84 * s)), number, font=font("semi", int(26 * s)), fill=(147, 197, 253), anchor="ra")
    yy = int((250 if intro else 210) * s)
    d.text((pad, yy), title, font=font("bold", int((68 if intro else 58) * s)), fill=(255, 255, 255))
    yy += int((100 if intro else 86) * s)
    d.rectangle((pad, yy, pad + int(90 * s), yy + int(6 * s)), fill=(96, 165, 250))
    yy += int(30 * s)
    f = font("regular", int(26 * s))
    for line in wrap(d, text, f, cw - 2 * pad)[:4]:
        d.text((pad, yy), line, font=f, fill=(226, 232, 240))
        yy += int(38 * s)
    if commands:
        yy += int(22 * s)
        d.text((pad, yy), "Try saying", font=font("semi", int(20 * s)), fill=(147, 197, 253))
        yy += int(36 * s)
        fx = pad
        fc = font("semi", int(22 * s))
        for c in commands:
            label = f"\u201c{c}\u201d"
            tw = d.textlength(label, font=fc) + int(36 * s)
            if fx + tw > cw - pad:
                fx = pad
                yy += int(56 * s)
            d.rounded_rectangle((fx, yy, fx + tw, yy + int(44 * s)), radius=int(22 * s), fill=(255, 255, 255))
            d.text((fx + int(18 * s), yy + int(8 * s)), label, font=fc, fill=(30, 58, 138))
            fx += tw + int(14 * s)
    if bullets:
        yy += int(16 * s)
        fb = font("semi", int(25 * s))
        for b in bullets:
            d.ellipse((pad, yy + int(14 * s), pad + int(12 * s), yy + int(26 * s)), fill=(96, 165, 250))
            d.text((pad + int(28 * s), yy), b, font=fb, fill=(255, 255, 255))
            yy += int(44 * s)
    img.save(path)


# ============================================================================ rendering
def run_ff(args: list[str], cwd: Path = WORK) -> None:
    r = subprocess.run([FFMPEG, "-y", "-hide_banner", "-loglevel", "error"] + args, cwd=str(cwd),
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-3000:])


def make_card(kv, idx: int, number: str, title: str, narration: str, commands=(), bullets=(), intro=False):
    png = WORK / f"card_{idx:02d}.png"
    card_image(png, number, title, narration, commands, bullets, intro)
    audio, cues = synth(kv, narration, "narrator")
    lead = 0.6
    dur = round((lead + len(audio) / SR + 1.2) * FPS) / FPS
    frames = int(round(dur * FPS))
    track = np.zeros(int(dur * SR) + 1, np.float32)
    s0 = int(lead * SR)
    track[s0:s0 + len(audio)] = audio[: len(track) - s0]
    write_wav(WORK / f"card_{idx:02d}.wav", track)
    run_ff(["-loop", "1", "-framerate", str(FPS), "-i", png.name, "-vf",
            f"zoompan=z='min(zoom+0.0007,1.08)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{H}:fps={FPS},"
            "format=yuv420p", "-frames:v", str(frames), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            f"card_{idx:02d}.mp4"])
    subs = [(lead + o, d, s, "narrator") for o, d, s in cues]
    return {"video": f"card_{idx:02d}.mp4", "audio": f"card_{idx:02d}.wav", "dur": frames / FPS, "subs": subs}


def make_clip(n: int):
    meta = json.loads((WORK / f"clip{n:02d}.json").read_text())
    total = meta["duration"]
    items = meta["items"]
    # fast-forward long silent waits (e.g. while the local AI writes): keep 1.5 s each side, middle x6
    busy = sorted((it["start"], it["start"] + it["dur"]) for it in items)
    gaps, cursor = [], 0.0
    for a, b in busy + [(total, total)]:
        if a - cursor > 8.0:
            gaps.append((cursor + 1.5, a - 1.5))
        cursor = max(cursor, b)
    segs, pos = [], 0.0
    for a, b in gaps:
        segs.append((pos, a, 1.0))
        segs.append((a, b, 6.0))
        pos = b
    segs.append((pos, total, 1.0))
    segs = [s for s in segs if s[1] - s[0] > 0.05]

    def remap(t: float) -> float:
        out = 0.0
        for a, b, sp in segs:
            if t <= a:
                break
            out += (min(t, b) - a) / sp
        return out

    new_total = remap(total)
    frames = int(round(new_total * FPS))
    new_total = frames / FPS
    parts, labels = [], []
    for i, (a, b, sp) in enumerate(segs):
        parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=(PTS-STARTPTS)/{sp}[s{i}]")
        if sp > 1:
            labels.append(f"between(t,{remap(a):.2f},{remap(b):.2f})")
    chain = ";".join(parts) + ";" + "".join(f"[s{i}]" for i in range(len(segs))) + \
        f"concat=n={len(segs)}:v=1:a=0,fps={FPS},tpad=stop_mode=clone:stop_duration=2"
    if labels:
        chain += (f",drawtext=fontfile=ff.ttf:text='>>  fast-forward x6':fontsize={int(30 * W / 1280)}:"
                  f"fontcolor=white:box=1:boxcolor=0x1d4ed8@0.85:boxborderw={int(14 * W / 1280)}:"
                  f"x={int(40 * W / 1280)}:y={int(40 * W / 1280)}:enable='" + "+".join(labels) + "'")
    chain += ",format=yuv420p[v]"
    run_ff(["-i", f"rec_{n:02d}.mp4", "-filter_complex", chain, "-map", "[v]", "-frames:v", str(frames),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", f"clip_{n:02d}.mp4"])
    track = np.zeros(int(new_total * SR) + 1, np.float32)
    subs = []
    for it in items:
        st = remap(it["start"])
        a = read_wav(WORK / it["wav"])
        i0 = int(st * SR)
        if i0 >= len(track):
            continue
        track[i0:i0 + len(a)] += a[: len(track) - i0]
        for o, d, s in it["cues"]:
            subs.append((st + o, d, s, it["kind"]))
    write_wav(WORK / f"clip_{n:02d}.wav", np.clip(track, -1, 1))
    return {"video": f"clip_{n:02d}.mp4", "audio": f"clip_{n:02d}.wav", "dur": new_total, "subs": subs}


def srt_time(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(int(t * 1000), 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def render(kv, numbers: list[int]) -> None:
    import shutil

    shutil.copy(FONT["semi"], WORK / "ff.ttf")
    total_n = len(SEGMENTS)
    pieces = [make_card(kv, 0, "", INTRO["title"], INTRO["narration"], intro=True)]
    for n in numbers:
        if not (WORK / f"clip{n:02d}.json").exists():
            continue
        seg = SEGMENTS[n - 1]
        print(f"  rendering part {n}: {seg['title']}")
        pieces.append(make_card(kv, n, f"{n:02d} / {total_n:02d}", seg["title"], seg["narration"],
                                commands=[c for c, _ in seg["steps"]][:4]))
        pieces.append(make_clip(n))
    pieces.append(make_card(kv, 99, "", OUTRO["title"], OUTRO["narration"], bullets=OUTRO["bullets"]))

    # subtitles on the final timeline (each transition overlaps two pieces by XFADE seconds)
    cues, start = [], 0.0
    for i, p in enumerate(pieces):
        for t, d, text, kind in p["subs"]:
            cues.append((start + t, start + t + max(d, 0.9), text, kind))
        start += p["dur"] - XFADE
    cues.sort()
    color = {"user": "#93c5fd", "assistant": "#86efac"}
    who = {"user": "You", "assistant": "Assistant"}
    with open(WORK / "subs.srt", "w", encoding="utf-8") as f, open(OUT / (FINAL.stem + ".srt"), "w", encoding="utf-8") as g:
        for i, (a, b, text, kind) in enumerate(cues, 1):
            nxt = cues[i][0] if i < len(cues) else b
            b = min(b, nxt - 0.02) if nxt > a + 0.5 else b
            styled = f'<font color="{color[kind]}">{who[kind]}:</font> {text}' if kind in who else f"<i>{text}</i>"
            f.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{styled}\n\n")
            g.write(f"{i}\n{srt_time(a)} --> {srt_time(b)}\n{(who[kind] + ': ') if kind in who else ''}{text}\n\n")

    # one pass: transitions + crossfaded audio + burned-in subtitles + a subtitle track
    args, graph = [], []
    for p in pieces:
        args += ["-i", p["video"], "-i", p["audio"]]
    for i, p in enumerate(pieces):
        graph.append(f"[{2 * i}:v]fps={FPS},settb=AVTB,setsar=1,format=yuv420p[v{i}]")
        graph.append(f"[{2 * i + 1}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                     f"apad=whole_dur={p['dur']:.3f},atrim=0:{p['dur']:.3f}[a{i}]")
    vlast, alast, length = "v0", "a0", pieces[0]["dur"]
    for i in range(1, len(pieces)):
        tr = TRANSITIONS[(i - 1) % len(TRANSITIONS)]
        graph.append(f"[{vlast}][v{i}]xfade=transition={tr}:duration={XFADE}:offset={length - XFADE:.3f}[vx{i}]")
        graph.append(f"[{alast}][a{i}]acrossfade=d={XFADE}[ax{i}]")
        vlast, alast = f"vx{i}", f"ax{i}"
        length += pieces[i]["dur"] - XFADE
    style = ("FontName=Segoe UI,FontSize=17,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,"
             "BackColour=&H96000000,BorderStyle=4,Outline=1,Shadow=0,MarginV=24,MarginL=60,MarginR=60")
    graph.append(f"[{vlast}]subtitles=subs.srt:force_style='{style}',format=yuv420p[vout]")
    sub_idx = len(pieces) * 2
    out_tmp = "final.mp4"
    print(f"  final render: {len(pieces)} pieces, {length / 60:.1f} min ...")
    run_ff(args + ["-i", "subs.srt", "-filter_complex", ";".join(graph), "-map", "[vout]", "-map", f"[{alast}]",
                   "-map", f"{sub_idx}:s", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                   "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.1",  # plays everywhere
                   "-c:a", "aac", "-b:a", "160k", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng",
                   "-movflags", "+faststart", out_tmp])
    if FINAL.exists():
        FINAL.unlink()
    shutil.move(str(WORK / out_tmp), str(FINAL))
    print(f"\nDONE: {FINAL}  ({FINAL.stat().st_size / 1e6:.1f} MB, {length / 60:.1f} min)")


# ============================================================================ main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated segment numbers (1-based)")
    ap.add_argument("--render-only", action="store_true")
    a = ap.parse_args()
    numbers = [int(x) for x in a.only.split(",")] if a.only else list(range(1, len(SEGMENTS) + 1))
    WORK.mkdir(parents=True, exist_ok=True)

    from voice_controller.config import load_config
    from voice_controller.privacy import enforce_offline

    cfg = load_config()
    enforce_offline()
    if a.render_only:
        from voice_controller.tts import KokoroVoice

        render(KokoroVoice(cfg), numbers)
        return

    import pyautogui

    from voice_controller.gui import App

    pyautogui.hotkey("win", "d")  # a clean desktop: only what the demo opens is on screen
    time.sleep(1.5)
    pyautogui.moveTo(900, 520)
    cfg["stt"]["engine"] = "text"
    cfg["gui"]["auto_listen_answers"] = False
    cfg["gui"]["hands_free"] = False
    app = App(cfg, dry_run=False, tts=False)  # the video gets its voices from Kokoro afterwards
    holder: dict = {}

    def begin():
        if not app.ready:
            app.root.after(300, begin)
            return
        kv = app.speaker.kokoro
        if kv is None:
            from voice_controller.tts import KokoroVoice
            kv = KokoroVoice(cfg)
        demo = Demo(app, kv, SEGMENTS, numbers)
        demo.started = time.time()
        save_levels(demo)
        orig = app.speaker.say

        def say(text, wait=False, narration=False):
            demo.on_say(text)
            return orig(text, wait=wait, narration=narration)
        app.speaker.say = say
        holder["kv"] = kv
        threading.Thread(target=demo.run, daemon=True).start()

    app.root.after(500, begin)
    app.run()
    print("\nrecording finished - rendering the video")
    render(holder["kv"], numbers)


if __name__ == "__main__":
    main()
