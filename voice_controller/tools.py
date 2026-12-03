"""The actions the assistant can take. Each tool returns a short observation string."""
from __future__ import annotations

import datetime as dt
import difflib
import inspect
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import resolve
from .screen import Screen


class ToolError(Exception):
    pass


@dataclass
class Tool:
    name: str
    func: Callable[..., str]
    description: str
    sensitive: bool = False
    params: dict[str, str] = field(default_factory=dict)

    def signature(self) -> str:
        sig = inspect.signature(self.func)
        parts = []
        for p in sig.parameters.values():
            parts.append(p.name if p.default is inspect.Parameter.empty else f"{p.name}={p.default!r}")
        return f"{self.name}({', '.join(parts)})"


def tool(description: str, sensitive: bool = False):
    def deco(fn):
        fn._tool_meta = (description, sensitive)
        return fn
    return deco


# --------------------------------------------------------------------------- helpers

APP_ALIASES = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "calc": "calc.exe",
    "file explorer": "explorer.exe", "explorer": "explorer.exe", "files": "explorer.exe",
    "paint": "mspaint.exe", "word": "winword", "microsoft word": "winword", "excel": "excel",
    "powerpoint": "powerpnt", "outlook": "outlook", "chrome": "chrome", "google chrome": "chrome",
    "browser": "chrome", "web browser": "chrome", "internet": "chrome", "the internet": "chrome",
    "edge": "msedge", "microsoft edge": "msedge", "firefox": "firefox", "settings": "ms-settings:",
    "mail": "outlookmail:", "email": "outlookmail:", "whatsapp": "whatsapp:", "terminal": "wt",
    "command prompt": "cmd.exe", "task manager": "taskmgr.exe", "vs code": "code", "vscode": "code",
    "visual studio code": "code", "spotify": "spotify:", "camera": "microsoft.windows.camera:",
    "photos": "ms-photos:", "clock": "ms-clock:", "calendar": "outlookcal:",
}

WEBSITES = {
    "youtube": "https://www.youtube.com", "yt": "https://www.youtube.com", "google": "https://www.google.com", "gmail": "https://mail.google.com",
    "wikipedia": "https://www.wikipedia.org", "github": "https://github.com", "facebook": "https://www.facebook.com",
    "instagram": "https://www.instagram.com", "linkedin": "https://www.linkedin.com", "twitter": "https://x.com",
    "amazon": "https://www.amazon.in", "flipkart": "https://www.flipkart.com", "netflix": "https://www.netflix.com",
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com", "google drive": "https://drive.google.com",
    "drive": "https://drive.google.com", "whatsapp web": "https://web.whatsapp.com", "news": "https://news.google.com",
    "google news": "https://news.google.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
}
WEB_SEARCH = {
    "images": "https://www.google.com/search?q={}&udm=2",
    "google": "https://www.google.com/search?q={}", "youtube": "https://www.youtube.com/results?search_query={}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={}", "maps": "https://www.google.com/maps/search/{}",
    "amazon": "https://www.amazon.in/s?k={}", "flipkart": "https://www.flipkart.com/search?q={}",
}

def _file_title(topic: str, default: str) -> str:
    """'a leave letter to my class teacher for 2 days because of fever' -> 'Leave letter to my class teacher'."""
    words = re.sub(r"[^\w\s-]", "", topic).split()
    while words and words[0].lower() in ("a", "an", "the", "my", "me"):
        words = words[1:]
    title = ""
    for w in words:
        if len(title) + len(w) + 1 > 40:
            break
        title = f"{title} {w}".strip()
    return (title[:1].upper() + title[1:]) if title else default


def _cell(v):
    """Excel cells: '90' -> 90, '85.5' -> 85.5, anything else stays text."""
    if isinstance(v, (int, float)):
        return v
    s = str(v).strip()
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s) if re.fullmatch(r"-?\d+\.\d+", s) else s
    except ValueError:
        return s


def parse_when(text: str, now: dt.datetime | None = None) -> dt.datetime | None:
    """'5pm' / '17:30' / 'tomorrow 9am' / 'in 20 minutes' / 'noon' -> the next such moment."""
    now = now or dt.datetime.now()
    t = " ".join(str(text).lower().replace(".", "").split())
    m = re.match(r"^(?:in\s+)?(\d+(?:\.\d+)?|an?|one|half an?)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)$", t)
    if m:
        n = {"a": 1, "an": 1, "one": 1, "half a": 0.5, "half an": 0.5}.get(m.group(1)) or float(m.group(1))
        unit = m.group(2)[0]
        return now + dt.timedelta(seconds=n * {"s": 1, "m": 60, "h": 3600}[unit])
    tomorrow = "tomorrow" in t
    t = re.sub(r"\b(?:tomorrow|today|tonight|at|by|around)\b", " ", t).strip()
    t = {"noon": "12:00 pm", "midday": "12:00 pm", "midnight": "12:00 am"}.get(t, t)
    m = re.match(r"^(\d{1,2})(?:[:\s](\d{2}))?\s*(am|pm|in the morning|in the evening|in the afternoon|at night)?$", t)
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3) or ""
    if h > 23 or mi > 59:
        return None
    if ap in ("pm", "in the evening", "in the afternoon", "at night") and h < 12:
        h += 12
    if ap in ("am", "in the morning") and h == 12:
        h = 0
    when = now.replace(hour=h, minute=mi, second=0, microsecond=0)
    if tomorrow:
        return when + dt.timedelta(days=1)
    if when <= now and not ap and h < 12 and when.replace(hour=h + 12) > now:
        return when.replace(hour=h + 12)  # "remind me at 5" at 2 pm means 5 pm
    return when if when > now else when + dt.timedelta(days=1)


def youtube_video_name(window_title: str) -> str:
    """'(3) Shape of You - YouTube - Personal - Microsoft Edge' -> 'Shape of You'; 'YouTube - ...' -> ''."""
    m = re.match(r"^(?:\(\d+\)\s*)?(?P<name>.+?)\s+-\s+YouTube\b", window_title.replace("​", ""))
    return m["name"].strip() if m else ""


def id_(win) -> int:
    return getattr(win, "_hWnd", id(win))


def bring_to_front(win) -> bool:
    """Make a window the active one. pygetwindow.activate() sometimes raises even when it worked
    ('error code 0'), and Windows only lets the foreground app switch windows, hence the retries."""
    import pyautogui
    import pygetwindow as gw

    try:
        if win.isMinimized:
            win.restore()
    except Exception:
        pass
    for attempt in range(3):
        try:
            pyautogui.press("alt")  # lets Windows hand the foreground to another window
            win.activate()
        except Exception:
            pass
        time.sleep(0.4)
        try:
            active = gw.getActiveWindow()
            if active is not None and active._hWnd == win._hWnd:
                return True
        except Exception:
            pass
        if attempt == 1:
            try:
                win.minimize()
                win.restore()
            except Exception:
                pass
    return False


def press_button(hwnd: int, name: str) -> bool:
    """Press a button inside a window by its accessible name (Windows UI Automation), e.g. 'Pencil'."""
    try:
        import comtypes
        import comtypes.client

        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA

        uia = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)
        root = uia.ElementFromHandle(hwnd)

        def norm(s: str) -> str:  # "Don’t save" == "don't save"
            return " ".join((s or "").replace("’", "'").replace("‘", "'").lower().split())

        want = norm(name)
        el = root.FindFirst(UIA.TreeScope_Descendants, uia.CreatePropertyCondition(UIA.UIA_NamePropertyId, name))
        if not el:
            buttons = root.FindAll(UIA.TreeScope_Descendants,
                                   uia.CreatePropertyCondition(UIA.UIA_ControlTypePropertyId, 50000))
            el = next((buttons.GetElement(i) for i in range(buttons.Length)
                       if norm(buttons.GetElement(i).CurrentName) == want), None)
        if not el:
            return False
        try:
            pat = el.GetCurrentPattern(UIA.UIA_InvokePatternId)
            pat.QueryInterface(UIA.IUIAutomationInvokePattern).Invoke()
        except Exception:
            r = el.CurrentBoundingRectangle
            import pyautogui
            pyautogui.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.3)
        return True
    except Exception as e:
        print(f"  [uia] couldn't press '{name}': {e}")
        return False


class Pen:
    """Draws like a hand: real mouse-input events (SendInput) in small steps.

    Modern apps such as the new Paint ignore plain cursor jumps while the button is held, so each
    line is sent as many short moves with the button down.
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG))]

        class INPUT(ctypes.Structure):  # 40 bytes on 64-bit Windows (MOUSEINPUT is the largest union member)
            _fields_ = [("type", wintypes.DWORD), ("mi", MOUSEINPUT)]

        self.ct, self.INPUT, self.MOUSEINPUT = ctypes, INPUT, MOUSEINPUT
        self.user32 = ctypes.windll.user32
        self.sw = self.user32.GetSystemMetrics(0)
        self.sh = self.user32.GetSystemMetrics(1)
        self.pos: tuple[float, float] | None = None
        self.down = False

    def _send(self, flags: int, x: float | None = None, y: float | None = None) -> None:
        dx = dy = 0
        if x is not None:
            flags |= 0x8000 | 0x0001  # ABSOLUTE | MOVE
            dx = int(round(x * 65535 / (self.sw - 1)))
            dy = int(round(y * 65535 / (self.sh - 1)))
        inp = self.INPUT(0, self.MOUSEINPUT(dx, dy, 0, flags, 0, None))
        if self.user32.SendInput(1, self.ct.byref(inp), self.ct.sizeof(inp)) != 1:
            raise ToolError(f"Windows refused the mouse input (error {self.ct.GetLastError()})")

    def move(self, x: float, y: float, step: float = 4.0) -> None:
        import math

        if self.pos is None or not self.down:
            self._send(0, x, y)
        else:
            x0, y0 = self.pos
            n = max(1, int(math.hypot(x - x0, y - y0) / step))
            for i in range(1, n + 1):
                self._send(0, x0 + (x - x0) * i / n, y0 + (y - y0) * i / n)
                time.sleep(0.002)
        self.pos = (x, y)

    def stroke(self, points: list[tuple[float, float]]) -> None:
        self.move(*points[0])
        time.sleep(0.03)
        self._send(0x0002)  # left button down
        self.down = True
        time.sleep(0.03)
        for p in points[1:]:
            self.move(*p)
        time.sleep(0.03)
        self.up()

    def up(self) -> None:
        if self.down:
            self._send(0x0004)  # left button up
            self.down = False
            time.sleep(0.05)


def _circle(cx: float, cy: float, r: float, n: int = 48, start: float = 0.0, end: float = 1.0):
    import math

    return [(cx + r * math.cos(2 * math.pi * (start + (end - start) * i / n)),
             cy + r * math.sin(2 * math.pi * (start + (end - start) * i / n))) for i in range(n + 1)]


def _box(x0: float, y0: float, x1: float, y1: float):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]


def _star():
    import math

    pts = []
    for i in range(11):
        r = 0.45 if i % 2 == 0 else 0.18
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((0.5 + r * math.cos(a), 0.52 + r * math.sin(a)))
    return pts


def _heart():
    import math

    pts = []
    for i in range(61):
        t = 2 * math.pi * i / 60
        x = 16 * math.sin(t) ** 3
        y = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
        pts.append((0.5 + x / 38, 0.45 - y / 38))
    return pts


# Each shape = pen strokes; each stroke = points on a 0..1 square (x right, y down).
SHAPES: dict[str, list[list[tuple[float, float]]]] = {
    "house": [_box(0.2, 0.45, 0.8, 0.95), [(0.12, 0.47), (0.5, 0.1), (0.88, 0.47)],
              [(0.43, 0.95), (0.43, 0.7), (0.57, 0.7), (0.57, 0.95)],
              _box(0.27, 0.55, 0.37, 0.65), _box(0.63, 0.55, 0.73, 0.65)],
    "square": [_box(0.15, 0.15, 0.85, 0.85)],
    "rectangle": [_box(0.05, 0.25, 0.95, 0.75)],
    "triangle": [[(0.5, 0.1), (0.9, 0.85), (0.1, 0.85), (0.5, 0.1)]],
    "circle": [_circle(0.5, 0.5, 0.4, 72)],
    "star": [_star()],
    "heart": [_heart()],
    "line": [[(0.1, 0.5), (0.9, 0.5)]],
    "smiley": [_circle(0.5, 0.5, 0.4, 72), _circle(0.36, 0.4, 0.05, 16), _circle(0.64, 0.4, 0.05, 16),
               _circle(0.5, 0.52, 0.2, 24, 0.08, 0.42)],
    "sun": [_circle(0.5, 0.5, 0.2, 48)] + [
        [(0.5 + 0.27 * c, 0.5 + 0.27 * s), (0.5 + 0.42 * c, 0.5 + 0.42 * s)]
        for c, s in [(1, 0), (0.707, 0.707), (0, 1), (-0.707, 0.707), (-1, 0), (-0.707, -0.707), (0, -1),
                     (0.707, -0.707)]],
    "tree": [_box(0.44, 0.6, 0.56, 0.95), _circle(0.5, 0.38, 0.27, 56)],
    "car": [[(0.05, 0.65), (0.05, 0.5), (0.25, 0.5), (0.35, 0.32), (0.65, 0.32), (0.75, 0.5), (0.95, 0.5),
             (0.95, 0.65), (0.84, 0.65)], [(0.66, 0.65), (0.34, 0.65)], [(0.16, 0.65), (0.05, 0.65)],
            _circle(0.25, 0.68, 0.09, 32), _circle(0.75, 0.68, 0.09, 32), [(0.5, 0.32), (0.5, 0.5)]],
    "person": [_circle(0.5, 0.18, 0.1, 32), [(0.5, 0.28), (0.5, 0.62)], [(0.28, 0.42), (0.72, 0.42)],
               [(0.32, 0.9), (0.5, 0.62), (0.68, 0.9)]],
}
SHAPE_NAMES = list(SHAPES)
_SHAPE_SYNONYMS = {
    "home": "house", "hut": "house", "box": "square", "ball": "circle", "round": "circle", "oval": "circle",
    "smiley face": "smiley", "smile": "smiley", "happy face": "smiley", "face": "smiley", "smiling face": "smiley",
    "stick figure": "person", "stick man": "person", "man": "person", "boy": "person", "girl": "person",
    "human": "person", "love heart": "heart", "straight line": "line", "rectangel": "rectangle",
}


def shape_key(shape: str) -> str:
    s = re.sub(r"\b(?:a|an|the|big|small|little|simple|nice|picture of|drawing of|shape of|shape|"
               r"in paint|on paint|on the canvas)\b", " ", str(shape).lower())
    s = " ".join(s.split()).rstrip("s") if s.strip().endswith("s") and s.strip()[:-1] in SHAPES else " ".join(s.split())
    return _SHAPE_SYNONYMS.get(s, s)


KNOWN_FOLDERS = {
    "documents": "~/Documents", "my documents": "~/Documents", "downloads": "~/Downloads",
    "desktop": "~/Desktop", "pictures": "~/Pictures", "photos": "~/Pictures",
    "music": "~/Music", "videos": "~/Videos", "home": "~",
}

SKIP_DIRS = {"node_modules", ".git", "appdata", "$recycle.bin", "__pycache__", ".venv", "venv",
             "site-packages", "library", "cache", ".cache"}

QUERY_STOPWORDS = {"the", "my", "a", "an", "file", "document", "doc", "of", "for", "from", "in",
                   "named", "called", "that", "this", "me"}

ORDINALS = {"final": -1, "last": -1, "first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}

DOC_EXTS = {".docx", ".doc", ".pdf", ".xlsx", ".xls", ".csv", ".pptx", ".txt", ".md", ".odt"}


_APP_NOISE = re.compile(
    r"\b(?:(?:in|on|from)\s+(?:my|this|the)\s+(?:pc|computer|laptop|system|machine|device|desktop)|"
    r"for me|please|application|app|program|software)\b")


def clean_app_name(name: str) -> str:
    key = _APP_NOISE.sub(" ", name.lower())
    key = re.sub(r"^(?:the|my|a|an)\s+", "", " ".join(key.split()))
    return key.strip(" .")


def tokens(text: str) -> list[str]:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return re.findall(r"[a-z0-9]+", text.lower())


def match_score(query_tokens: list[str], name: str) -> float:
    """Fraction of query words found in `name`, tolerant to plurals and STT typos."""
    if not query_tokens:
        return 1.0
    name_toks = tokens(name)
    total = 0.0
    for q in query_tokens:
        if q in name_toks:
            total += 1.0
        elif any(len(q) >= 3 and (n.startswith(q) or q.startswith(n) and len(n) >= 3) for n in name_toks):
            total += 0.85
        elif any(difflib.SequenceMatcher(None, q, n).ratio() >= 0.8 for n in name_toks):
            total += 0.7
    return total / len(query_tokens)


def parse_which(which) -> int:
    if isinstance(which, int):
        return which - 1 if which > 0 else which
    w = str(which).strip().lower()
    if w in ORDINALS:
        return ORDINALS[w]
    m = re.match(r"(\d+)", w)
    if m:
        return int(m.group(1)) - 1
    return -1


def format_table(rows: list[list[str]]) -> str:
    rows = [[" ".join(c.split()) for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    rows = [r + [""] * (ncols - len(r)) for r in rows]
    widths = [max(len(r[i]) for r in rows) for i in range(ncols)]
    lines = [" | ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows]
    lines.insert(1, "-+-".join("-" * w for w in widths))
    return "\n".join(lines)


def os_reports_online() -> bool:
    """Ask Windows whether a network connection exists - without opening any socket ourselves."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        flags = ctypes.c_ulong()
        return bool(ctypes.windll.wininet.InternetGetConnectedState(ctypes.byref(flags), 0))
    except Exception:
        return False


WEB_BROWSER = "chrome"  # set from [browser] app; web pages always open in this browser


def open_in_browser(url: str) -> bool:
    """Open a web address in Chrome (your normal Chrome, as a new tab) - not the Windows default browser."""
    from .browser import find_browser

    exe = find_browser(WEB_BROWSER, strict=True)
    if not exe:
        return False
    subprocess.Popen([exe, url])
    return True


def open_with_os(target: str) -> None:
    if re.match(r"^https?://", str(target), re.I) and open_in_browser(str(target)):
        return  # web pages: always the chosen browser (Chrome), never Edge
    if sys.platform == "win32":
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


# --------------------------------------------------------------------------- toolbox

class ToolBox:
    def __init__(self, cfg: dict, screen: Screen | None = None, speaker=None, dry_run: bool = False):
        self.cfg = cfg
        self.screen = screen or Screen()
        self.speaker = speaker
        self.dry_run = dry_run
        self.ctx: dict = {"last_file": None, "last_folder": None, "clipboard": None, "draft": None}
        self._apps: dict[str, str] | None = None
        self._browser = None
        global WEB_BROWSER
        WEB_BROWSER = str(cfg.get("browser", {}).get("app", "chrome")).lower()
        self.reminders = None  # set by the app (Reminders scheduler)
        self.llm = None        # set by the app: used to write documents
        self.log: list[str] = []
        self.tools: dict[str, Tool] = {}
        for attr in dir(self):
            fn = getattr(self, attr)
            meta = getattr(fn, "_tool_meta", None)
            if meta:
                self.tools[attr] = Tool(attr, fn, meta[0], meta[1])

    # ---- infrastructure
    def get(self, name: str) -> Tool | None:
        return self.tools.get(name)

    def describe(self) -> str:
        return "\n".join(
            f"- {t.signature()}: {t.description}" + (" [needs spoken confirmation]" if t.sensitive else "")
            for t in self.tools.values()
        )

    def state(self) -> str:
        lf, fo, d = self.ctx["last_file"], self.ctx["last_folder"], self.ctx["draft"]
        clip = self.ctx["clipboard"]
        return "\n".join([
            f"active window: {self.screen.active_window_title() or 'unknown'}",
            f"last folder: {fo or 'none'}",
            f"last file: {lf or 'none'}",
            f"clipboard: {(clip[:120] + '...') if clip and len(clip) > 120 else clip or 'unknown'}",
            f"draft: {d['to'] + ' / ' + d['subject'] if d else 'none'}",
        ])

    def _effect(self, description: str, fn: Callable[[], object] | None = None):
        self.log.append(description)
        if self.dry_run:
            print(f"    [dry-run] {description}")
            return None
        return fn() if fn else None

    def _gui(self):
        import pyautogui

        pyautogui.FAILSAFE = True  # slam the mouse into a screen corner to abort
        pyautogui.PAUSE = 0.15
        return pyautogui

    def _clip_set(self, text: str) -> None:
        self.ctx["clipboard"] = text

        def _set():
            import pyperclip
            pyperclip.copy(text)
        self._effect(f"clipboard <- {len(text)} chars", _set)

    def _clip_get(self) -> str:
        if self.dry_run:
            return self.ctx["clipboard"] or ""
        try:
            import pyperclip
            return pyperclip.paste()
        except Exception:
            return self.ctx["clipboard"] or ""

    def _roots(self, folder: str | Path | None = None) -> list[Path]:
        if folder:
            return [Path(folder)]
        seen, roots = set(), []
        for r in self.cfg["search"]["roots"]:
            p = resolve(r)
            try:
                key = p.resolve()
            except OSError:
                continue
            if p.exists() and key not in seen:
                seen.add(key)
                roots.append(p)
        return roots

    def _walk(self, roots: list[Path], want_dirs: bool, limit: int = 150_000):
        max_depth = int(self.cfg["search"]["max_depth"])
        seen = 0
        for root in roots:
            stack = [(root, 0)]
            while stack:
                d, depth = stack.pop()
                try:
                    entries = list(os.scandir(d))
                except OSError:
                    continue
                for e in entries:
                    seen += 1
                    if seen > limit:
                        return
                    name = e.name
                    if name.startswith((".", "~$")) or name.lower() in SKIP_DIRS:
                        continue
                    try:
                        is_dir = e.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if want_dirs:
                            yield e
                        if depth < max_depth:
                            stack.append((Path(e.path), depth + 1))
                    elif not want_dirs:
                        yield e

    def _resolve_path(self, path: str | None) -> Path:
        if not path or str(path).lower() in ("last", "it", "that", "this", "last_file"):
            if not self.ctx["last_file"]:
                raise ToolError("no file selected yet - use find_file first")
            return Path(self.ctx["last_file"])
        p = Path(os.path.expanduser(str(path)))
        if not p.exists():
            raise ToolError(f"file not found: {path}")
        return p

    # ---- apps, folders, files
    def _start_apps(self) -> dict[str, str]:
        """Every app in the Start menu (name -> AppID), including Store apps. Read once, locally."""
        if self._apps is None:
            self._apps = {}
            if sys.platform == "win32":
                try:
                    out = subprocess.run(
                        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                         "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
                        capture_output=True, text=True, timeout=20,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
                    data = json.loads(out or "[]")
                    for d in data if isinstance(data, list) else [data]:
                        if d.get("Name") and d.get("AppID"):
                            self._apps[d["Name"].lower()] = d["AppID"]
                except Exception as e:
                    print(f"  [apps] could not list Start-menu apps: {e}")
        return self._apps

    def resolve_app(self, name: str) -> tuple[str, str, bool]:
        """'word in my pc' -> ('word', 'winword', False). Returns (display, target, is_start_app)."""
        key = clean_app_name(name)
        if key in APP_ALIASES:
            return key, APP_ALIASES[key], False
        apps = self._start_apps()
        if key in apps:
            return key, apps[key], True
        # an alias inside a longer phrase: "microsoft word document" -> word
        hits = [a for a in APP_ALIASES if re.search(rf"\b{re.escape(a)}\b", key)]
        if hits:
            a = max(hits, key=len)
            return a, APP_ALIASES[a], False
        # closest Start-menu app ("vlc" -> "VLC media player", "photoshop" -> "Adobe Photoshop 2024")
        best, best_score = None, 0.0
        for app_name in apps:
            score = match_score(tokens(key), app_name)
            if score > best_score or (score == best_score and best and len(app_name) < len(best)):
                best, best_score = app_name, score
        if best and best_score >= 0.85:
            return best, apps[best], True
        close = difflib.get_close_matches(key, list(apps), n=1, cutoff=0.75)
        if close:
            return close[0], apps[close[0]], True
        return key, key, False

    @staticmethod
    def _window_handles() -> dict[int, str]:
        try:
            import pygetwindow as gw

            return {w._hWnd: w.title for w in gw.getAllWindows() if w.title}
        except Exception:
            return {}

    @staticmethod
    def _visible_windows() -> list[tuple[object, str, str]]:
        """(window, title, program file) for every visible top-level window."""
        import ctypes
        from ctypes import wintypes

        try:
            import pygetwindow as gw
        except ImportError:
            return []
        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        out = []
        for w in gw.getAllWindows():
            try:
                if not w.title or not user32.IsWindowVisible(w._hWnd):
                    continue
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(w._hWnd, ctypes.byref(pid))
                exe = ""
                h = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
                if h:
                    buf = ctypes.create_unicode_buffer(520)
                    size = wintypes.DWORD(520)
                    if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                        exe = os.path.basename(buf.value).lower()
                    kernel32.CloseHandle(h)
                out.append((w, w.title, exe))
            except Exception:
                continue
        return out

    @staticmethod
    def _expected_exe(target: str) -> str:
        """'chrome' -> 'chrome.exe'; a Start-menu path ID -> its file name; Store apps -> ''."""
        t = target.replace("/", "\\").rsplit("\\", 1)[-1].lower()
        if ":" in t or "!" in t or "_" in t and "." not in t:
            return ""
        return t if t.endswith(".exe") else t + ".exe"

    @tool("Launch an application by name (e.g. notepad, word, chrome, outlook, whatsapp).")
    def open_app(self, name: str) -> str:
        display, target, start_app = self.resolve_app(name)
        if not start_app and target == display and sys.platform == "win32" and not self.dry_run \
                and not re.match(r"^[\w.-]+(?:\.exe)?$|^[\w-]+:", target):
            raise ToolError(f"I couldn't find an app called '{name}' on this PC")

        def _launch():
            exe = self._expected_exe(target)
            app_words = " ".join(tokens(display))

            def belongs(title: str, wexe: str) -> bool:
                """Is this window the app? By program file (chrome.exe), else by title
                ('New Tab - Google Chrome' ends with 'chrome'; 'Calculator' == 'calculator')."""
                if exe and wexe == exe:
                    return True
                t = " ".join(tokens(title.replace("​", "")))
                return bool(app_words) and (t == app_words or t.endswith(" " + app_words)
                                            or t.endswith(" " + app_words.split()[-1]) and len(app_words) > 3)

            before = {id_(w) for w, _, _ in self._visible_windows()}
            try:
                if start_app:
                    subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"])
                else:
                    open_with_os(target)
            except OSError:
                raise ToolError(f"I couldn't find an app called '{name}' on this PC")
            # Don't report success until the app's window is really there (Word can take ~10 s).
            # If the app was already open, Windows may reuse its window - that counts too.
            deadline = time.time() + max(20.0, float(self.cfg["agent"]["app_launch_wait"]))
            found, started = None, time.time()
            while time.time() < deadline and found is None:
                time.sleep(0.5)
                wins = self._visible_windows()
                new_mine = [w for w, t, e in wins if id_(w) not in before and belongs(t, e)]
                mine = [w for w, t, e in wins if belongs(t, e)]
                new_any = [w for w, t, e in wins if id_(w) not in before]
                if new_mine:
                    found = new_mine[0]
                elif mine and time.time() - started > 2.5:
                    found = mine[0]          # already open: use the existing window
                elif new_any and not exe and time.time() - started > 3:
                    found = new_any[0]       # a Store app whose window title we can't predict
            if found is None:
                raise ToolError(f"I started {display}, but I can't see its window - it may not be installed")
            bring_to_front(found)  # so you can see it, and the next steps act on it
            time.sleep(1.5)  # let it finish drawing before anyone types into it
            title = self.screen.active_window_title().strip()
            if title in ("Word", "Excel", "PowerPoint"):  # Office start screen -> Esc opens a blank file
                self._gui().press("esc")
                for _ in range(20):  # wait for "Document1 - Word": typing earlier loses the first letters
                    time.sleep(0.25)
                    if self.screen.active_window_title().strip() not in ("Word", "Excel", "PowerPoint"):
                        break
                time.sleep(1.5)
            return found.title
        self._effect(f"launch {target}", _launch)
        return f"opened {display.title() if display.islower() else display}"

    @tool("Find a folder by (approximate) name in the user's documents/desktop/downloads and open it.")
    def open_folder(self, name: str) -> str:
        folder = self._locate_folder(name)
        self.ctx["last_folder"] = str(folder)
        self._effect(f"open folder {folder}", lambda: open_with_os(str(folder)))
        return f"opened folder {folder}"

    def _locate_folder(self, name: str) -> Path:
        key = name.strip().lower()
        if key in KNOWN_FOLDERS:
            folder = Path(os.path.expanduser(KNOWN_FOLDERS[key]))
        elif Path(os.path.expanduser(name)).is_dir():
            folder = Path(os.path.expanduser(name))
        else:
            q = [t for t in tokens(name) if t not in QUERY_STOPWORDS] or tokens(name)
            best, best_key = None, (0.0, 0, 0.0)
            for e in self._walk(self._roots(), want_dirs=True):
                score = match_score(q, e.name)
                if score < 0.7:
                    continue
                exact = int(e.name.lower() == key)
                try:
                    mtime = e.stat().st_mtime
                except OSError:
                    mtime = 0.0
                rank = (score, exact, mtime)
                if rank > best_key:
                    best, best_key = Path(e.path), rank
            if not best:
                raise ToolError(f"I couldn't find a folder called {name}")
            folder = best
        return folder

    @tool("Search files by words in their name. modified: yesterday | today | this_week | last_week | latest. "
          "Searches the last opened folder unless folder is given. Remembers the result as 'last file'.")
    def find_file(self, query: str = "", modified: str | None = None, folder: str | None = None,
                  ext: str | None = None) -> str:
        blank = lambda v: v is None or str(v).strip().lower() in ("", "none", "null", "any", "all", "*", "n/a")
        folder, ext, modified = (None if blank(v) else str(v) for v in (folder, ext, modified))
        q = [t for t in tokens(query) if t not in QUERY_STOPWORDS]
        if not q and not modified:
            raise ToolError("tell me part of the file name to look for")
        today = dt.date.today()
        mod = (modified or "").lower().replace(" ", "_") or None

        folder_root = None
        if folder:
            try:
                folder_root = self._locate_folder(folder)
            except ToolError:
                folder_root = None  # a guessed folder that doesn't exist shouldn't sink the search
        last = Path(self.ctx["last_folder"]) if self.ctx["last_folder"] else None

        # Search narrowly first, then relax guesses (extension, folder) until something matches.
        attempts = []
        for root in [r for r in (folder_root, last) if r] + [None]:
            for e in ([ext, None] if ext else [None]):
                if (root, e) not in attempts:
                    attempts.append((root, e))
        candidates, relaxed = [], []
        for root, e in attempts:
            candidates = self._file_candidates(self._roots(root), q, e)
            if candidates:
                if ext and not e:
                    relaxed.append(f"any file type instead of .{ext.lstrip('.')}")
                if (folder_root or last) and root is None:
                    relaxed.append("all your folders")
                break
        if not candidates:
            raise ToolError(f"no file matching '{query}' anywhere in your folders")

        def date_ok(mdate: dt.date) -> bool:
            if mod == "yesterday":
                return mdate == today - dt.timedelta(days=1)
            if mod == "today":
                return mdate == today
            if mod == "this_week":
                return (today - mdate).days < 7
            if mod == "last_week":
                return 7 <= (today - mdate).days < 14
            return True

        dated = [c for c in candidates if date_ok(dt.date.fromtimestamp(c[1]))]
        if mod and mod != "latest" and not dated:
            relaxed.append(f"any date instead of {mod.replace('_', ' ')}")
            dated = candidates
        note = f" (searched {', '.join(relaxed)})" if relaxed else ""
        pool = dated or candidates
        if mod in ("latest", "yesterday", "today", "this_week", "last_week"):
            pool.sort(key=lambda c: (round(c[0], 1), c[1]), reverse=True)
        else:
            pool.sort(key=lambda c: (c[0], c[1]), reverse=True)
        best = pool[0][2]
        self.ctx["last_file"] = str(best)
        if sys.platform == "win32":
            self._effect(f"highlight {best} in Explorer",
                         lambda: subprocess.Popen(f'explorer /select,"{best}"'))
        when = dt.datetime.fromtimestamp(pool[0][1]).strftime("%a %d %b %H:%M")
        return f"found {best.name} (modified {when}){note}"

    def _file_candidates(self, roots: list[Path], q: list[str], ext: str | None):
        # With 2+ words, one solid word match is enough ("pendulum experiment" -> "Simple Pendulum");
        # better matches still rank first.
        threshold = 0.5 if len(q) >= 2 else 0.6
        out = []
        for e in self._walk(roots, want_dirs=False):
            p = Path(e.path)
            if ext and p.suffix.lower() != "." + ext.lower().lstrip("."):
                continue
            score = match_score(q, p.stem)
            if score < threshold:
                continue
            try:
                mtime = e.stat().st_mtime
            except OSError:
                continue
            bonus = 0.05 if p.suffix.lower() in DOC_EXTS else 0.0
            out.append((score + bonus, mtime, p))
        return out

    @tool("Open a file with its default app. path='last' opens the last found file.")
    def open_file(self, path: str = "last") -> str:
        p = self._resolve_path(path)
        self._effect(f"open {p}", lambda: (open_with_os(str(p)),
                                           time.sleep(float(self.cfg["agent"]["app_launch_wait"]))))
        return f"opened {p.name}"

    @tool("Copy a table out of a .docx/.xlsx/.csv file to the clipboard. which: final | first | second | 3 ...")
    def copy_table(self, which: str = "final", path: str = "last") -> str:
        p = self._resolve_path(path)
        idx = parse_which(which)
        suffix = p.suffix.lower()
        if suffix == ".docx":
            from docx import Document

            tables = Document(str(p)).tables
            if not tables:
                raise ToolError(f"{p.name} has no tables")
            try:
                t = tables[idx]
            except IndexError:
                raise ToolError(f"{p.name} only has {len(tables)} table(s)")
            rows = [[c.text.strip() for c in r.cells] for r in t.rows]
            count = len(tables)
        elif suffix in (".xlsx", ".xlsm"):
            from openpyxl import load_workbook

            wb = load_workbook(str(p), read_only=True, data_only=True)
            sheets = wb.worksheets
            try:
                ws = sheets[idx]
            except IndexError:
                raise ToolError(f"{p.name} only has {len(sheets)} sheet(s)")
            rows = [["" if v is None else str(v) for v in r] for r in ws.iter_rows(values_only=True)]
            count = len(sheets)
            wb.close()
        elif suffix in (".csv", ".tsv"):
            import csv

            with open(p, newline="", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f, delimiter="\t" if suffix == ".tsv" else ","))
            count = 1
        else:
            raise ToolError(f"can't read tables from {suffix} files yet - open it and use read_screen instead")
        text = format_table(rows)
        if not text:
            raise ToolError("that table is empty")
        self._clip_set(text)
        n = len(text.splitlines()) - 2
        return f"copied table {idx + 1 if idx >= 0 else count} of {count} from {p.name} ({n} data rows)"

    # ---- messaging
    def _contacts(self) -> dict:
        path = resolve(self.cfg["messaging"]["contacts_file"])
        if not path.exists():
            path = resolve("contacts.example.json")  # a fresh copy of the project: sample contacts
            if not path.exists():
                return {}
        with open(path, encoding="utf-8") as f:
            return json.load(f)

    def resolve_contact(self, name: str) -> tuple[str, dict] | None:
        key = " ".join(name.lower().split())
        best, best_score = None, 0.0
        for display, info in self._contacts().items():
            for alias in [display.lower(), *[a.lower() for a in info.get("aliases", [])]]:
                score = 1.0 if alias == key else difflib.SequenceMatcher(None, key, alias).ratio()
                if score > best_score:
                    best, best_score = (display, info), score
        return best if best_score >= 0.75 else None

    @tool("Create a NEW message/email draft (does not send). body='clipboard' uses what was copied.")
    def compose_message(self, to: str, body: str = "clipboard", subject: str = "") -> str:
        contact = self.resolve_contact(to)
        display = contact[0] if contact else to.strip().title()
        email = contact[1].get("email", "") if contact else ""
        from_clip = body.strip().lower() in ("clipboard", "", "it", "that")
        text = (self.ctx["clipboard"] or self._clip_get()) if from_clip else body
        if from_clip and not text:
            raise ToolError("the clipboard is empty - copy something first")
        if not subject:
            lf = self.ctx["last_file"]
            subject = Path(lf).stem if (from_clip and lf) else f"Message for {display}"
        full_body = f"Hi {display.split()[0]},\n\n{text}\n"

        drafts = resolve(self.cfg["messaging"]["drafts_dir"])
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        draft_file = drafts / f"{stamp}-{re.sub(r'[^A-Za-z0-9]+', '_', display)}.txt"

        def _save():
            drafts.mkdir(parents=True, exist_ok=True)
            draft_file.write_text(f"To: {display} <{email}>\nSubject: {subject}\n\n{full_body}", encoding="utf-8")
        self._effect(f"save draft {draft_file.name}", _save)

        method = self.cfg["messaging"]["method"]
        q = urllib.parse.quote
        mailto = "mailto:{}?subject={}&body={}".format(q(email), q(subject), q(full_body.replace("\n", "\r\n")))
        gmail = "https://mail.google.com/mail/?view=cm&fs=1&to={}&su={}&body={}".format(
            q(email), q(subject), q(full_body))
        extra = ""
        if method == "gmail" and (self.dry_run or os_reports_online()):
            # The browser (not this process) loads Gmail; only the URL is handed to it.
            via = "Gmail"
            if len(gmail) < 2000:
                self._effect(f"open Gmail compose to {email}", lambda: (open_with_os(gmail), time.sleep(4)))
            else:  # too long for a URL: prefill to/subject, put the body on the clipboard
                short = gmail.split("&body=")[0]
                self._clip_set(full_body)
                self._effect(f"open Gmail compose to {email} (body on clipboard)",
                             lambda: (open_with_os(short), time.sleep(4)))
                extra = " - the message is on the clipboard, say 'paste' to put it in"
        elif method == "mailto" and email and len(mailto) < 2000:
            via = "mail app"
            self._effect(f"open mail draft to {email}", lambda: (open_with_os(mailto), time.sleep(2.5)))
        else:
            via = "text editor"
            if method == "gmail":
                self._clip_set(full_body)
                extra = " - you're offline, so I saved it and copied it; paste it into Gmail when you reconnect"
            self._effect(f"open {draft_file}", lambda: open_with_os(str(draft_file)))
        self.ctx["draft"] = {"to": display, "email": email, "subject": subject, "via": via,
                             "file": str(draft_file)}
        warn = "" if contact else f" (no saved contact matched '{to}', fill in the address)"
        return f"drafted a message to {display} in {'' if via == 'Gmail' else 'the '}{via}{warn}{extra}"

    @tool("Send the message draft that is open in the focused mail/chat window.", sensitive=True)
    def send_message(self) -> str:
        draft = self.ctx["draft"]
        if draft and draft["via"] == "text editor":
            raise ToolError(f"the draft is saved at {draft['file']} but no mail app is set up to send it")
        if draft and draft["via"] == "WhatsApp":  # WhatsApp sends with Enter
            def wa():
                import pygetwindow as gw

                wins = [w for w in gw.getAllWindows() if "whatsapp" in (w.title or "").lower()]
                if not wins or not bring_to_front(wins[0]):
                    raise ToolError("I couldn't find the WhatsApp window")
                time.sleep(0.4)
                self._gui().press("enter")
            self._effect("WhatsApp: press enter (send)", wa)
            return f"sent the WhatsApp message to {draft['to']}"
        if not self.dry_run:
            title = self.screen.active_window_title().lower()
            if not any(w in title for w in self.cfg["safety"]["messaging_windows"]):
                # Speaking via the terminal steals focus from the draft: bring the draft back.
                title = self._focus_draft_window(draft)
            if not any(w in title for w in self.cfg["safety"]["messaging_windows"]):
                raise ToolError(f"I couldn't find the message window (focused: '{title or 'unknown'}')")
        self._effect("press ctrl+enter (send)", lambda: self._gui().hotkey("ctrl", "enter"))
        who = draft["to"] if draft else "the recipient"
        if draft and draft["via"] == "Gmail":
            return f"sent the message to {who} via Gmail"
        return f"sent the message to {who} (it leaves the Outbox as soon as you are back online)"

    def _focus_draft_window(self, draft: dict | None) -> str:
        try:
            import pygetwindow as gw
        except ImportError:
            return ""
        keys = self.cfg["safety"]["messaging_windows"]
        avoid = ("powershell", "terminal", "visual studio code", "command prompt", "cmd.exe", "python",
                 "offline voice assistant")
        subject = (draft or {}).get("subject", "").lower()
        best, best_rank = None, 0
        for w in gw.getAllWindows():
            t = (w.title or "").lower()
            if not t or any(a in t for a in avoid):
                continue
            rank = (2 if subject and subject in t else 0) + (1 if any(k in t for k in keys) else 0)
            if rank > best_rank:
                best, best_rank = w, rank
        if not best:
            return ""
        bring_to_front(best)
        time.sleep(0.4)
        return self.screen.active_window_title().lower()

    # ---- direct UI control
    @tool("Read all text currently visible on screen (local OCR) plus the active window title.")
    def read_screen(self) -> str:
        boxes = self.screen.read()
        self.ctx["screen_boxes"] = boxes
        return f"active window: {self.screen.active_window_title()}\nscreen text:\n{Screen.summary(boxes)}"

    @tool("Click on visible text on screen (button, link, file name, menu item).")
    def click_text(self, text: str, double: bool = False, right: bool = False) -> str:
        # In the assistant browser, ask the page itself - far more reliable than reading the screen.
        if not (double or right) and not self.dry_run and self._use_browser() and self._browser is not None:
            try:
                if self.browser.running():
                    bt, at = self.browser.title(), self.screen.active_window_title()
                    if bt and at.startswith(bt[:30]):
                        return self.web_click(text)
            except ToolError:
                raise
            except Exception:
                pass
        boxes = self.screen.read()
        if not Screen.find(text, boxes):  # a page or window may still be loading: look once more
            time.sleep(2.0)
            boxes = self.screen.read()
        hit = Screen.find(text, boxes)
        if not hit:
            visible = ", ".join(b.text for b in boxes[:25])
            raise ToolError(f"'{text}' is not visible on screen. Visible: {visible}")
        x, y = hit.center

        def _click():
            gui = self._gui()
            gui.moveTo(x, y, duration=0.25)
            if right:
                gui.click(button="right")
            else:
                gui.click(clicks=2 if double else 1, interval=0.1)
            time.sleep(0.8)
        self._effect(f"{'double-' if double else 'right-' if right else ''}click '{hit.text}' at {x},{y}", _click)
        return f"clicked '{hit.text}'"

    @tool("Type text into the focused field. enter=true presses Enter afterwards.")
    def type_text(self, text: str, enter: bool = False) -> str:
        def _type():
            gui = self._gui()
            if text.isascii():
                gui.write(text, interval=0.01)
            else:  # pyautogui can't type unicode; paste it and restore the clipboard
                import pyperclip
                old = pyperclip.paste()
                pyperclip.copy(text)
                gui.hotkey("ctrl", "v")
                time.sleep(0.2)
                pyperclip.copy(old)
            if enter:
                gui.press("enter")
        self._effect(f"type {text!r}" + (" + enter" if enter else ""), _type)
        return f"typed {len(text)} characters"

    @tool("Press a key or shortcut, e.g. 'enter', 'ctrl+c', 'ctrl+v', 'alt+tab', 'win+d'.")
    def press_keys(self, keys: str) -> str:
        names = {"control": "ctrl", "windows": "win", "return": "enter", "escape": "esc",
                 "page down": "pagedown", "page up": "pageup", "delete": "delete", "plus": "+"}
        k = keys.lower().strip()
        for spoken, real in names.items():
            k = re.sub(rf"\b{spoken}\b", real, k)
        parts = [p for p in re.split(r"\s*\+\s*|\s+", k) if p]
        if not parts:
            raise ToolError("no keys given")

        def _press():
            gui = self._gui()
            bad = [p for p in parts if p not in gui.KEYBOARD_KEYS]
            if bad:
                raise ToolError(f"unknown key(s): {', '.join(bad)}")
            gui.hotkey(*parts) if len(parts) > 1 else gui.press(parts[0])
            time.sleep(0.3)
        self._effect(f"press {'+'.join(parts)}", _press)
        if parts == ["ctrl", "c"]:
            self.ctx["clipboard"] = None if self.dry_run else self._clip_get()
        return f"pressed {'+'.join(parts)}"

    @tool("Scroll the window under the mouse. direction: up | down.")
    def scroll(self, direction: str = "down", amount: int = 5) -> str:
        clicks = int(amount) * 120 * (1 if direction.lower() == "up" else -1)
        self._effect(f"scroll {direction} {amount}", lambda: self._gui().scroll(clicks))
        return f"scrolled {direction}"

    @tool("Wait a few seconds for an app or page to load (max 10).")
    def wait(self, seconds: float = 2) -> str:
        s = max(0.0, min(float(seconds), 10.0))
        if not self.dry_run:
            time.sleep(s)
        return f"waited {s:g}s"

    # ---- online features (only when the PC has internet; the browser does the networking)
    def internet(self) -> tuple[bool, str]:
        """(usable, reason). network.mode: auto = when connected, offline = never, online = always."""
        mode = str(self.cfg.get("network", {}).get("mode", "auto")).lower()
        if mode == "offline":
            return False, "internet features are turned off (offline mode)"
        if mode == "online" or self.dry_run:
            return True, "online"
        return (True, "online") if os_reports_online() else (False, "this PC is not connected to the internet")

    def _need_internet(self) -> None:
        ok, why = self.internet()
        if not ok:
            raise ToolError(f"I can't do that right now: {why}. Everything else still works offline")

    # ---- the assistant browser (reliable clicking/typing on web pages)
    @property
    def browser(self):
        if self._browser is None:
            from .browser import AssistantBrowser

            self._browser = AssistantBrowser(self.cfg)
        return self._browser

    def _use_browser(self) -> bool:
        return str(self.cfg.get("browser", {}).get("control", "assistant")).lower() == "assistant"

    def _browse(self, url: str) -> str:
        """Open a page: in the assistant browser if possible, else your normal browser."""
        if self._use_browser():
            from .browser import BrowserError

            try:
                title, _ = self.browser.open(url)
                return title
            except (BrowserError, OSError, ImportError) as e:
                print(f"  [browser] assistant browser unavailable ({e}); using your normal browser")
        open_with_os(url)
        time.sleep(2)
        return ""

    def _web(self, what: str, fn):
        """Run a page action in the assistant browser, turning its errors into ToolErrors."""
        from .browser import BrowserError

        def run():
            try:
                return fn()
            except BrowserError as e:
                raise ToolError(str(e))
            except (OSError, ImportError) as e:
                raise ToolError(f"the assistant browser isn't available ({e})")
        return self._effect(what, run)

    @tool("Click a button or link on the web page in the assistant browser by its name, e.g. 'Subscribe', "
          "'Sign in', a video title. nth picks the 2nd/3rd match.")
    def web_click(self, text: str, nth: int = 1) -> str:
        self._need_internet()
        label = self._web(f"web: click '{text}'", lambda: self.browser.click(text, nth)) or text
        if not self.dry_run and "subscribe" in text.lower():
            page = self.browser.read(4000).lower()
            if "sign in to subscribe" in page or "want to subscribe to this channel" in page:
                raise ToolError("YouTube needs you to sign in first: sign in once in the assistant browser "
                                "window (it remembers you), then ask again")
        return f"clicked '{label}' on the page"

    @tool("Type into a text box on the web page in the assistant browser. field: e.g. 'search', 'email' "
          "(empty = the search box). enter=true submits.")
    def web_type(self, text: str, field: str = "", enter: bool = True) -> str:
        self._need_internet()
        where = self._web(f"web: type {text!r} into {field or 'the search box'}",
                          lambda: self.browser.type(text, field, enter)) or "the text box"
        return f"typed '{text}' into {where}" + (" and pressed Enter" if enter else "")

    @tool("Read the text of the web page open in the assistant browser.")
    def web_read(self) -> str:
        text = self._web("web: read the page", lambda: self.browser.read())
        return text or "read the page"

    @tool("Open a YouTube channel by name, e.g. 'mr beast' (needs internet).")
    def youtube_channel(self, name: str) -> str:
        self._need_internet()
        found = self._web(f"web: open the YouTube channel '{name}'", lambda: self.browser.youtube_channel(name))
        return f"opened the YouTube channel {found or name}"

    @tool("Open a website in the browser (needs internet). site: a name like youtube / gmail, or an address.")
    def open_website(self, site: str) -> str:
        self._need_internet()
        key = site.strip().lower().removeprefix("the ").removesuffix(" website").strip()
        url = WEBSITES.get(key)
        if not url:
            if not re.match(r"^(?:https?://)?[\w-]+(?:\.[\w-]+)+(?:/\S*)?$", key):
                raise ToolError(f"I don't know the website '{site}' - say its address, like example.com")
            url = key if key.startswith("http") else "https://" + key
        self._effect(f"open {url} in the browser", lambda: self._browse(url))
        return f"opened {url} in your browser"

    @tool("Search the web in the browser (needs internet). site: google | youtube | wikipedia | maps | amazon.")
    def web_search(self, query: str, site: str = "google") -> str:
        self._need_internet()
        s = site.strip().lower()
        s = {"the web": "google", "web": "google", "internet": "google", "the internet": "google",
             "online": "google", "google maps": "maps", "google images": "images", "image": "images",
             "pictures": "images", "photos": "images"}.get(s, s)
        pattern = WEB_SEARCH.get(s, WEB_SEARCH["google"])
        url = pattern.format(urllib.parse.quote_plus(query.strip()))
        self._effect(f"open {url} in the browser", lambda: self._browse(url))
        self.ctx["web_query"] = query.strip()
        where = "Google Images" if s == "images" else s if s in WEB_SEARCH else "google"
        return f"searched {where} for '{query}' in your browser"

    @tool("Select picture number `which` on Google Images for `query` (opens it if needed), then save it "
          "with right-click > Save image as into the Downloads folder. Needs internet.")
    def download_image(self, query: str, which: int = 1) -> str:
        self._need_internet()
        q = " ".join(str(query).split())
        idx = parse_which(which)
        n = idx + 1 if idx >= 0 else 1
        downloads = Path(os.path.expanduser("~/Downloads"))
        stem = re.sub(r"[^a-z0-9]+", "_", q.lower()).strip("_")[:40] or "image"
        i = 1
        while any(downloads.glob(f"{stem}_{i}*")):
            i += 1
        target = downloads / f"{stem}_{i}"
        url = WEB_SEARCH["images"].format(urllib.parse.quote_plus(q))
        words = tokens(q)[:3]

        def _do():
            gui = self._gui()
            title = self.screen.active_window_title().lower()
            if not ("google" in title and all(w in title for w in words)):
                self._browse(url)  # the assistant's Chrome window (your own Chrome stays untouched)
                for _ in range(40):
                    time.sleep(0.5)
                    t = self.screen.active_window_title().lower()
                    if all(w in t for w in words) and ("google" in t or "search" in t):
                        break
                else:
                    raise ToolError("the Google Images page didn't open in the browser")
            time.sleep(3.0)  # let the pictures load
            img, ox, oy = self.screen.capture()
            tiles = [t for t in Screen.find_images(img, (ox, oy)) if t[1] > oy + int(0.25 * img.height)]
            if len(tiles) < n:
                raise ToolError(f"I could only see {len(tiles)} pictures on the page")
            x, y, w, h = tiles[n - 1]
            gui.moveTo(x + w // 2, y + h // 2, duration=0.3)
            gui.click()  # select it: Google opens a big preview
            time.sleep(3.0)
            img, ox, oy = self.screen.capture()
            big = max(Screen.find_images(img, (ox, oy)), key=lambda r: r[2] * r[3], default=(x, y, w, h))
            if big[2] * big[3] < w * h:
                big = (x, y, w, h)
            bx, by, bw, bh = big
            gui.moveTo(bx + bw // 2, by + bh // 2, duration=0.3)
            gui.click(button="right")
            time.sleep(0.8)
            gui.press("v")  # "Save image as" in Edge, Chrome and Firefox
            for _ in range(24):
                time.sleep(0.25)
                if "save" in self.screen.active_window_title().lower():
                    break
            else:
                gui.press("esc")
                raise ToolError("the browser didn't open 'Save image as' for that picture")
            time.sleep(0.5)
            import pyperclip

            try:
                old_clip = pyperclip.paste()
            except Exception:
                old_clip = None
            pyperclip.copy(str(target))
            gui.hotkey("ctrl", "a")
            gui.hotkey("ctrl", "v")
            time.sleep(0.3)
            gui.press("enter")
            time.sleep(0.5)
            if old_clip is not None:
                pyperclip.copy(old_clip)
            deadline = time.time() + 20
            while time.time() < deadline:  # don't claim success until the file is really there
                time.sleep(0.5)
                done = [p for p in downloads.glob(f"{target.name}*")
                        if p.suffix.lower() not in (".crdownload", ".tmp", ".part") and p.stat().st_size > 0]
                if done:
                    return done[0]
            if "save" in self.screen.active_window_title().lower():
                gui.press("esc")
            raise ToolError("the picture didn't arrive in your Downloads folder")

        result = self._effect(f"Google Images '{q}': select picture {n}, save it as {target}.*", _do)
        path = Path(result) if result else target.with_suffix(".jpg")
        self.ctx["last_file"] = str(path)
        return f"saved picture {n} for '{q}' in your Downloads folder as {path.name}"

    @tool("Play a song or video on YouTube in the browser: search it and click the first video (needs internet).")
    def play_youtube(self, query: str = "popular songs") -> str:
        self._need_internet()
        q = " ".join(str(query).split()) or "popular songs"
        url = WEB_SEARCH["youtube"].format(urllib.parse.quote_plus(q))
        if self._use_browser() and not self.dry_run:
            from .browser import BrowserError

            try:  # reliable: pick the first real video from the page itself, skip ads
                return f"playing '{self.browser.youtube_play(q)}' on YouTube"
            except (BrowserError, OSError, ImportError) as e:
                print(f"  [browser] {e}; falling back to the screen method")

        def _do():
            gui = self._gui()
            open_with_os(url)
            results_title = ""
            for _ in range(40):
                time.sleep(0.5)
                results_title = self.screen.active_window_title()
                if "youtube" in results_title.lower():
                    break
            else:
                raise ToolError("YouTube didn't open in the browser")
            time.sleep(3.0)  # let the results load
            img, ox, oy = self.screen.capture()
            videos = [t for t in Screen.find_images(img, (ox, oy))
                      if t[1] > oy + int(0.18 * img.height) and t[2] >= 200 and t[3] >= 110]
            if not videos:
                raise ToolError("I couldn't see any videos on the YouTube page")
            x, y, w, h = videos[0]
            gui.moveTo(x + w // 2, y + h // 2, duration=0.3)
            gui.click()
            # The video page has its own title "<video name> - YouTube": that's the proof it opened.
            # (Right after the click the tab briefly says just "YouTube" - wait for the real name.)
            seen_change = False
            for _ in range(24):
                time.sleep(0.5)
                t = self.screen.active_window_title()
                if t and t != results_title:
                    seen_change = True
                    name = youtube_video_name(t)
                    if name and name.lower() != q.lower():
                        return name
            if seen_change:
                return ""  # it opened, but the name never showed up in the title
            raise ToolError("I clicked the first video, but it didn't open")

        name = self._effect(f"YouTube '{q}': click the first video", _do)
        return f"playing '{name}' on YouTube" if name else f"playing the first YouTube video for '{q}'"

    # ---- file actions (on the file you just found, or a path)
    def _target(self, path: str = "last") -> Path:
        p = self._resolve_path(path)
        if not p.exists() and not self.dry_run:
            raise ToolError(f"the file {p.name} doesn't exist any more")
        return p

    @staticmethod
    def _free_name(p: Path) -> Path:
        if not p.exists():
            return p
        for i in range(2, 1000):
            q = p.with_name(f"{p.stem} ({i}){p.suffix}")
            if not q.exists():
                return q
        raise ToolError(f"too many files called {p.name}")

    @tool("Rename the last found file (or path). new_name keeps the old extension if you don't give one.")
    def rename_file(self, new_name: str, path: str = "last") -> str:
        p = self._target(path)
        name = re.sub(r'[<>:"/\\|?*]', "", new_name).strip()
        if not name:
            raise ToolError("the new name is empty")
        if not Path(name).suffix:
            name += p.suffix
        new = p.with_name(name)
        if new.exists() and new != p:
            raise ToolError(f"there is already a file called {name} there")
        self._effect(f"rename {p} -> {new.name}", lambda: p.rename(new))
        self.ctx["last_file"] = str(new)
        return f"renamed {p.name} to {new.name}"

    def _move_or_copy(self, folder: str, path: str, copy: bool) -> str:
        import shutil

        p = self._target(path)
        dest_dir = self._locate_folder(folder)
        dest = self._free_name(dest_dir / p.name)
        verb = "copy" if copy else "move"
        self._effect(f"{verb} {p} -> {dest}",
                     lambda: (shutil.copy2 if copy else shutil.move)(str(p), str(dest)))
        if not copy:
            self.ctx["last_file"] = str(dest)
        return f"{'copied' if copy else 'moved'} {p.name} to {dest_dir}"

    @tool("Move the last found file (or path) into a folder, e.g. 'desktop', 'physics', 'downloads'.")
    def move_file(self, folder: str, path: str = "last") -> str:
        return self._move_or_copy(folder, path, copy=False)

    @tool("Copy the last found file (or path) into a folder.")
    def copy_file(self, folder: str, path: str = "last") -> str:
        return self._move_or_copy(folder, path, copy=True)

    @tool("Put the last found file (or folder) into a .zip next to it.")
    def zip_file(self, path: str = "last") -> str:
        import zipfile

        p = Path(self.ctx["last_folder"]) if path == "folder" and self.ctx["last_folder"] else self._target(path)
        dest = self._free_name(p.with_suffix(".zip") if p.is_file() else p.parent / f"{p.name}.zip")

        def run():
            with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
                if p.is_dir():
                    for f in p.rglob("*"):
                        if f.is_file():
                            z.write(f, f.relative_to(p.parent))
                else:
                    z.write(p, p.name)
        self._effect(f"zip {p} -> {dest}", run)
        self.ctx["last_file"] = str(dest)
        return f"made {dest.name}"

    @tool("Move the last found file (or path) to the Recycle Bin (you can restore it). Asks you first.",
          sensitive=True)
    def delete_file(self, path: str = "last") -> str:
        p = self._target(path)

        def run():
            from send2trash import send2trash

            send2trash(str(p))
        self._effect(f"recycle {p}", run)
        self.ctx["last_file"] = None
        return f"moved {p.name} to the Recycle Bin"

    # ---- WhatsApp Desktop
    @tool("Open a WhatsApp chat with a contact and put the message in the box (does not send; say 'send it').")
    def whatsapp_message(self, to: str, text: str) -> str:
        contact = self.resolve_contact(to)
        if not contact:
            raise ToolError(f"'{to}' isn't in contacts.json")
        name, info = contact
        phone = re.sub(r"[^\d]", "", str(info.get("phone", "")))
        if not phone:
            raise ToolError(f"{name} has no phone number - add \"phone\": \"91XXXXXXXXXX\" for {name} in contacts.json")
        url = f"whatsapp://send?phone={phone}&text={urllib.parse.quote(text)}"

        def run():
            open_with_os(url)
            for _ in range(30):
                time.sleep(0.5)
                if "whatsapp" in self.screen.active_window_title().lower():
                    time.sleep(2.0)  # the chat needs a moment to load
                    return
            raise ToolError("WhatsApp didn't open - is WhatsApp Desktop installed and signed in?")
        self._effect(f"WhatsApp chat with {name} (+{phone}): {text!r}", run)
        self.ctx["draft"] = {"to": name, "email": "", "subject": "", "via": "WhatsApp", "file": ""}
        return f"opened WhatsApp with your message to {name} ready - say 'send it' to send"

    # ---- documents written by the local AI
    def _documents_dir(self) -> Path:
        d = Path(os.path.expanduser("~/Documents")) / "Assistant"
        if not self.dry_run:
            d.mkdir(parents=True, exist_ok=True)
        return d

    @tool("Write a document in Word with the local AI, e.g. topic='a leave letter for 2 days because of fever'.")
    def write_document(self, topic: str) -> str:
        if not self.llm or not self.llm.available():
            raise ToolError("writing needs the local AI - start Ollama")
        text = "" if self.dry_run else self.llm.write(topic)
        if not self.dry_run and not text.strip():
            raise ToolError("the local AI didn't write anything - try again")
        path = self._free_name(self._documents_dir() / f"{_file_title(topic, 'Document')}.docx")

        def run():
            from docx import Document

            doc = Document()
            lines = [ln.rstrip() for ln in text.strip().splitlines()]
            for ln in lines:
                if ln.startswith("# "):
                    doc.add_heading(ln[2:].strip(), level=1)
                elif ln.startswith("## "):
                    doc.add_heading(ln[3:].strip(), level=2)
                elif ln.strip().startswith(("- ", "* ")):
                    doc.add_paragraph(ln.strip()[2:], style="List Bullet")
                else:
                    doc.add_paragraph(ln.replace("**", ""))
            doc.save(str(path))
            open_with_os(str(path))
            time.sleep(3)
        self._effect(f"write {path} with the local AI and open it in Word", run)
        self.ctx["last_file"] = str(path)
        return f"wrote '{path.name}' ({len(text.split())} words) and opened it in Word"

    @tool("Make an Excel sheet with the local AI, e.g. topic='my weekly study timetable' or "
          "'marks: maths 90, physics 85, chemistry 78'.")
    def make_spreadsheet(self, topic: str) -> str:
        if not self.llm or not self.llm.available():
            raise ToolError("making tables needs the local AI - start Ollama")
        table = {"columns": ["Item"], "rows": []} if self.dry_run else self.llm.table(topic)
        cols, rows = table.get("columns") or [], table.get("rows") or []
        if not self.dry_run and (not cols or not rows):
            raise ToolError("the local AI didn't make a table - try saying the columns and values")
        path = self._free_name(self._documents_dir() / f"{_file_title(topic, 'Sheet')}.xlsx")

        def run():
            from openpyxl import Workbook
            from openpyxl.styles import Font

            wb = Workbook()
            ws = wb.active
            ws.title = "Sheet1"
            ws.append([str(c) for c in cols])
            for c in ws[1]:
                c.font = Font(bold=True)
            for r in rows:
                ws.append([_cell(v) for v in (r if isinstance(r, list) else [r])])
            for i, c in enumerate(cols, 1):
                width = max([len(str(c))] + [len(str(r[i - 1])) for r in rows if isinstance(r, list) and len(r) >= i])
                ws.column_dimensions[ws.cell(1, i).column_letter].width = min(50, width + 3)
            wb.save(str(path))
            open_with_os(str(path))
            time.sleep(3)
        self._effect(f"make {path} with the local AI and open it in Excel", run)
        self.ctx["last_file"] = str(path)
        return f"made '{path.name}' with {len(rows)} rows and opened it in Excel"

    # ---- timers and reminders (they ring while the assistant is running)
    @tool("Set a timer. minutes can be a fraction (0.5 = 30 seconds).")
    def set_timer(self, minutes: float, label: str = "") -> str:
        if not self.reminders:
            raise ToolError("timers aren't available here")
        mins = float(minutes)
        if mins <= 0:
            raise ToolError("the timer must be longer than zero")
        when = dt.datetime.now() + dt.timedelta(minutes=mins)
        if not self.dry_run:
            self.reminders.add(when, label or "Your timer is done", kind="timer")
        span = f"{mins:g} minute{'s' if mins != 1 else ''}" if mins >= 1 else f"{round(mins * 60)} seconds"
        return f"timer set for {span} (rings at {when:%I:%M %p})".replace(" 0", " ")

    @tool("Remind me at a time. at: like '5pm', '17:30', '7:15 am', 'tomorrow 9am', or 'in 20 minutes'.")
    def set_reminder(self, text: str, at: str) -> str:
        if not self.reminders:
            raise ToolError("reminders aren't available here")
        when = parse_when(at)
        if not when:
            raise ToolError(f"I didn't understand the time '{at}' - say it like '5pm' or 'in 20 minutes'")
        if not self.dry_run:
            self.reminders.add(when, text, kind="reminder")
        day = "today" if when.date() == dt.date.today() else "tomorrow" if when.date() == dt.date.today() + \
            dt.timedelta(days=1) else when.strftime("%A %d %B")
        return f"I'll remind you to {text} {day} at {when:%I:%M %p}".replace(" 0", " ")

    @tool("List the timers and reminders that are waiting.")
    def list_reminders(self) -> str:
        items = self.reminders.pending() if self.reminders else []
        if not items:
            return "you have no timers or reminders"
        return "; ".join(f"{r['text']} at {dt.datetime.fromisoformat(r['when']):%I:%M %p}".replace(" 0", " ")
                         for r in items)

    @tool("Cancel all waiting timers and reminders.")
    def cancel_reminders(self) -> str:
        n = 0 if self.dry_run or not self.reminders else self.reminders.clear()
        return f"cancelled {n} timer{'s' if n != 1 else ''} / reminder{'s' if n != 1 else ''}"

    # ---- media, volume, brightness and the PC itself
    @tool("Control what's playing: action = play | pause | toggle | next | previous | stop.")
    def media(self, action: str = "toggle") -> str:
        a = {"resume": "play", "continue": "play", "unpause": "play", "skip": "next", "back": "previous",
             "prev": "previous", "play/pause": "toggle"}.get(action.lower().strip(), action.lower().strip())
        if a not in ("play", "pause", "toggle", "next", "previous", "stop"):
            raise ToolError(f"unknown media action '{action}'")

        def run():
            if self._use_browser() and self._browser is not None and a in ("play", "pause", "toggle", "next"):
                try:
                    done = self.browser.media(a)  # the YouTube video in the assistant browser
                    if done:
                        return done
                except Exception:
                    pass
            key = {"play": "playpause", "pause": "playpause", "toggle": "playpause", "next": "nexttrack",
                   "previous": "prevtrack", "stop": "stop"}[a]
            self._gui().press(key)  # media keys work for Spotify, YouTube, VLC, Groove...
            return {"next": "next track", "previous": "previous track", "stop": "stopped"}.get(a, "play/pause")
        result = self._effect(f"media: {a}", run)
        return f"media: {result or a}"

    @staticmethod
    def _volume():
        import comtypes

        try:
            comtypes.CoInitialize()
        except OSError:
            pass
        from pycaw.pycaw import AudioUtilities

        return AudioUtilities.GetSpeakers().EndpointVolume

    @staticmethod
    def _ps(command: str, timeout: int = 15) -> str:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                           capture_output=True, text=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if r.returncode != 0:
            raise ToolError((r.stderr or r.stdout or "PowerShell error").strip().splitlines()[-1][:200])
        return r.stdout.strip()

    @tool("PC settings: action = volume_up | volume_down | set_volume | mute | unmute | brightness_up | "
          "brightness_down | set_brightness | screenshot | lock | battery | time | date | cancel_shutdown. "
          "value = a number for set_/up/down (percent).")
    def system(self, action: str, value: str = "") -> str:
        a = action.lower().strip().replace(" ", "_")
        num = int(re.search(r"\d+", str(value)).group()) if re.search(r"\d+", str(value)) else None

        if a in ("time", "date"):
            now = dt.datetime.now()
            return now.strftime("it's %I:%M %p").replace(" 0", " ") if a == "time" else now.strftime(
                "today is %A, %d %B %Y")
        if a == "battery":
            if self.dry_run:
                return "battery: (practice mode)"
            out = self._ps("$b = Get-CimInstance Win32_Battery; if ($b) { \"$($b.EstimatedChargeRemaining)|"
                           "$($b.BatteryStatus)\" } else { 'none' }")
            if out == "none" or "|" not in out:
                return "this PC has no battery"
            pct, status = out.split("|")
            return f"battery is at {pct}%" + (", charging" if status.strip() in ("2", "6", "7", "8", "9") else "")

        if a in ("volume_up", "volume_down", "set_volume", "mute", "unmute"):
            def vol():
                v = self._volume()
                if a == "mute":
                    v.SetMute(1, None)
                    return "muted"
                if a == "unmute":
                    v.SetMute(0, None)
                    return "unmuted"
                now = round(v.GetMasterVolumeLevelScalar() * 100)
                step = num if num is not None else 10
                new = step if a == "set_volume" else now + step if a == "volume_up" else now - step
                new = max(0, min(100, new))
                v.SetMute(0, None)
                v.SetMasterVolumeLevelScalar(new / 100, None)
                return f"volume {new}%"
            return self._effect(f"system: {a} {value}".strip(), vol) or f"{a.replace('_', ' ')} {value}".strip()

        if a in ("brightness_up", "brightness_down", "set_brightness"):
            def bright():
                now = int(self._ps("(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness)"
                                   ".CurrentBrightness") or 50)
                step = num if num is not None else 20
                new = step if a == "set_brightness" else now + step if a == "brightness_up" else now - step
                new = max(0, min(100, new))
                self._ps("(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods)"
                         f".WmiSetBrightness(1,{new})")
                return f"brightness {new}%"
            return self._effect(f"system: {a} {value}".strip(), bright) or f"{a.replace('_', ' ')} {value}".strip()

        if a == "screenshot":
            folder = Path(os.path.expanduser("~/Pictures/Screenshots"))
            path = folder / f"screenshot_{dt.datetime.now():%Y%m%d_%H%M%S}.png"

            def shot():
                folder.mkdir(parents=True, exist_ok=True)
                img, _, _ = self.screen.capture()
                img.save(path)
            self._effect(f"save a screenshot to {path}", shot)
            self.ctx["last_file"] = str(path)
            return f"saved a screenshot as {path.name} in Pictures\\Screenshots"
        if a == "lock":
            import ctypes

            self._effect("lock the PC", lambda: ctypes.windll.user32.LockWorkStation())
            return "locked the PC"
        if a == "cancel_shutdown":
            self._effect("cancel shutdown", lambda: subprocess.run(["shutdown", "/a"], capture_output=True))
            return "cancelled the shutdown"
        raise ToolError(f"unknown setting '{action}'")

    @tool("Turn the PC off: action = shutdown | restart | sleep | sign_out. Always asks you first.",
          sensitive=True)
    def power(self, action: str) -> str:
        a = action.lower().strip().replace(" ", "_")
        cmds = {"shutdown": ["shutdown", "/s", "/t", "30"], "restart": ["shutdown", "/r", "/t", "30"],
                "sign_out": ["shutdown", "/l"], "log_off": ["shutdown", "/l"],
                "sleep": ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"]}
        if a not in cmds:
            raise ToolError(f"unknown power action '{action}'")
        self._effect(f"power: {a}", lambda: subprocess.Popen(cmds[a]))
        extra = " in 30 seconds - say 'cancel shutdown' to stop it" if a in ("shutdown", "restart") else ""
        return f"{a.replace('_', ' ')}{extra}"

    # ---- drawing in Paint
    def _paint_canvas(self) -> tuple[int, int, int, int]:
        """The white drawing area of Paint (largest pure-white region on screen)."""
        import cv2
        import numpy as np

        img, ox, oy = self.screen.capture()
        a = np.asarray(img.convert("RGB"))
        white = (a.min(axis=2) >= 253).astype(np.uint8)
        n, _, stats, _ = cv2.connectedComponentsWithStats(white, connectivity=4)
        if n < 2:
            raise ToolError("I can't find Paint's white canvas on the screen")
        i = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        x, y, w, h = (int(v) for v in stats[i][:4])
        if w < 200 or h < 200:
            raise ToolError("Paint's canvas is too small or hidden")
        return x + ox, y + oy, w, h

    @tool("Draw a simple picture in Paint with the mouse. shape: " + ", ".join(SHAPE_NAMES) + ".")
    def draw(self, shape: str) -> str:
        key = shape_key(shape)
        if key not in SHAPES:
            raise ToolError(f"I can't draw '{shape}' yet. I can draw: {', '.join(SHAPE_NAMES)}")

        def _draw():
            gui = self._gui()
            import pygetwindow as gw

            win = gw.getActiveWindow()
            if not win or "paint" not in (win.title or "").lower():
                wins = [w for w in gw.getAllWindows() if (w.title or "").lower().endswith("- paint")]
                if not wins:
                    raise ToolError("Paint isn't open - say 'open paint' first")
                win = wins[0]
                if not bring_to_front(win):
                    raise ToolError("I couldn't bring Paint to the front")
                time.sleep(0.4)
            # Paint remembers the last tool (e.g. Line, which only joins start and end): use the Pencil
            if not press_button(win._hWnd, "Pencil"):
                print("  [paint] couldn't select the Pencil; drawing with the current tool")
            cx, cy, cw, ch = self._paint_canvas()
            side = int(min(cw, ch) * 0.7)
            bx, by = cx + (cw - side) // 2, cy + (ch - side) // 2
            pen = Pen()
            try:
                for stroke in SHAPES[key]:
                    pen.stroke([(bx + px * side, by + py * side) for px, py in stroke])
            finally:
                pen.up()
        self._effect(f"draw a {key} in Paint", _draw)
        return f"drew a {key} in Paint"

    @tool("Say something to the user out loud.")
    def say(self, text: str) -> str:
        if self.speaker:
            self.speaker.say(text)
        return "said it"

    @tool("Finish the task, with a one-sentence summary for the user.")
    def done(self, summary: str = "") -> str:
        return summary or "done"
