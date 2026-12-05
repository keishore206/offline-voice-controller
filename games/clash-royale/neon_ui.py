"""
"AI command center" window (default UI), in the Clash of Commits theme (web/theme.css + web/arena-theme.css),
with the phone mic: scan the QR code and speak into the phone, the command is played like a spoken one.
  left : the phone mirror (scrcpy) docked inside a glowing frame
  right: voice -> action panel (heard text, parsed command, elixir, hand, last result)
  below: animated AI sphere (idle / listening / processing / executing / standby) + voice waveform
The page is ui/neon.html (canvas + CSS) shown with pywebview (Edge WebView2, built into Windows 10/11).
"""
import ctypes
import ctypes.wintypes as wt
import os
import pathlib
import queue
import re
import secrets
import sys
import threading
import time

import webview

import cards
import screen

HERE = os.path.dirname(os.path.abspath(__file__))
TITLE = "CR Voice - AI Command Center"
user32 = ctypes.windll.user32


def own_window():
    """Our UI window. Matched by process id: Explorer creates proxy windows with the same title."""
    found = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(hwnd, buf, 128)
            if buf.value == TITLE:
                found.append(hwnd)
                return False
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def keep_mirror_attached(get_rect):
    """The mirror is a separate window (scrcpy). Make it behave like part of the UI:
    hidden when the UI is minimized, shown again on restore, and always stacked directly above the UI
    (not 'always on top', so other apps can cover both together)."""
    shown = True
    while True:
        time.sleep(0.08)
        ui, mir = own_window(), screen.find_window()
        if not ui or not mir:
            continue
        ui_up = user32.IsWindowVisible(ui) and not user32.IsIconic(ui)
        if not ui_up:
            if shown:
                screen.set_mirror_shown(False)
                shown = False
            continue
        if not shown:
            screen.set_mirror_shown(True)
            shown = True
            r = get_rect()
            if r:
                screen.place_window(*r)
        # z-order: mirror right above the UI. Find the first window above the UI that isn't the mirror.
        above = user32.GetWindow(ui, 3)                         # GW_HWNDPREV
        if above == mir:
            continue
        flags = 0x0001 | 0x0002 | 0x0010                        # NOSIZE | NOMOVE | NOACTIVATE
        is_top = lambda h: bool(user32.GetWindowLongW(h, -20) & 0x8)   # WS_EX_TOPMOST
        if above and (is_top(above) == is_top(ui)):
            after = above                                       # slot in just below 'above' = right above the UI
        else:
            after = -1 if is_top(ui) else -2                    # top of the UI's own band (topmost / normal)
        user32.SetWindowPos(wt.HWND(mir), wt.HWND(after), 0, 0, 0, 0, flags)


def work_area():
    r = wt.RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA (physical px, we are DPI aware)
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def describe(acts):
    def one(a):
        if a["kind"] != "play":
            return a["kind"].upper()
        name = a.get("card") or (f"card {a['slot'] + 1}" if a.get("slot") is not None else "?")
        return f"{name.replace('_', ' ').upper()} @ {a['pos']}"
    return "  →  ".join(one(a) for a in acts) or "(no command understood)"


class Api:
    """Methods callable from the page as pywebview.api.<name>(...). Private attrs are not exposed to JS."""

    def __init__(self, ctl):
        self._ctl = ctl
        self._win = None
        self._placed = None

    def init(self):
        return {"dev": list(self._ctl.scr.dev), "wait": bool(self._ctl.wait_elixir)}

    def poll(self):
        ctl = self._ctl
        ev = []
        try:
            while len(ev) < 200:
                kind, d = ctl.ui.get_nowait()
                if kind == "heard":
                    text, acts, pms = d
                    ev.append({"t": "heard", "text": text, "desc": describe(acts), "pms": round(pms, 1),
                               "ok": bool(acts)})
                elif kind == "act":
                    label, status, _ = d
                    m = re.search(r"slot (\d)", status)
                    ev.append({"t": "act", "label": label, "status": status,
                               "slot": int(m.group(1)) - 1 if m else -1})
                elif kind == "lat":
                    ev.append({"t": "lat", "ms": round(d)})
                elif kind == "partial":
                    ev.append({"t": "partial", "text": str(d)})
                elif kind == "log":
                    ev.append({"t": "log", "text": str(d)})
        except queue.Empty:
            pass
        with ctl.st.lock:
            hand, el, vms, ft = list(ctl.st.hand), ctl.st.elixir, ctl.st.vision_ms, ctl.st.frame_t
        lat = list(ctl.lat)
        return {
            "ev": ev,
            "hand": [{"name": h.replace("_", " ").title(), "cost": cards.cost(h)} if h else None for h in hand],
            "el": round(el, 2),
            "mic": int(ctl.mic_level),
            "vms": round(vms),
            "fresh": time.perf_counter() - ft < 1.0,
            "noise": ctl.noise,
            "lat": {"last": round(lat[-1]), "avg": round(sum(lat) / len(lat)), "best": round(min(lat)),
                    "n": len(lat)} if lat else None,
        }

    def slot(self, x, y, w, h, dpr):
        """The page tells us where the phone frame's screen area is (CSS px) -> dock the mirror there."""
        hwnd = own_window()
        pt = wt.POINT(0, 0)
        if hwnd:
            user32.ClientToScreen(hwnd, ctypes.byref(pt))
        rect = (pt.x + round(x * dpr), pt.y + round(y * dpr), round(w * dpr), round(h * dpr))
        if rect != self._placed and screen.place_window(*rect):
            self._placed = rect
            time.sleep(0.2)
            try:
                self._ctl.scr.update_rect()
            except Exception:
                pass
        return list(rect)

    def send(self, text):
        text = (text or "").strip()
        if text:
            threading.Thread(target=self._ctl.handle_text, args=(text,), daemon=True).start()

    def set_wait(self, on):
        self._ctl.wait_elixir = bool(on)

    def minimize(self):
        self._win.minimize()

    def close(self):
        screen.restore_window()
        threading.Timer(0.3, lambda: os._exit(0)).start()
        self._win.destroy()


def phone_room():
    """Room code for the phone mic. Saved in phone_room.txt so it stays the same every time the app starts: a phone
    page opened from the QR code earlier keeps working (the window itself forgets its storage on every start)."""
    path = os.path.join(HERE, "phone_room.txt")
    try:
        with open(path, encoding="ascii") as f:
            room = f.read().strip().upper()
    except (OSError, UnicodeDecodeError):
        room = ""
    if not re.fullmatch(r"[A-Z0-9]{4,8}", room):
        alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"            # no 0/O, 1/I/L: easy to read and type
        room = "".join(secrets.choice(alphabet) for _ in range(6))
        try:
            with open(path, "w", encoding="ascii") as f:
                f.write(room)
        except OSError:
            pass
    return room


def run(ctl):
    api = Api(ctl)
    # file:// URL on purpose: a plain path makes pywebview serve ui/ over its own http server, and the page then
    # cannot reach the shared theme + phone-mic files in web/ (../web/...)
    # The room code goes to the page through ui/phone_room.js (a "?room=" query would make pywebview look for a
    # file literally named "neon.html?room=..." and show "file moved or deleted").
    try:
        with open(os.path.join(HERE, "ui", "phone_room.js"), "w", encoding="ascii") as f:
            f.write(f'window.CR_ROOM = "{phone_room()}";\n')
    except OSError:
        pass                                                    # the page then makes its own room code
    page = pathlib.Path(HERE, "ui", "neon.html").as_uri()
    win = webview.create_window(TITLE, url=page, js_api=api,
                                frameless=True, easy_drag=False, x=0, y=0,
                                background_color="#f6e2ae", min_size=(960, 600))
    api._win = win

    def to_front():
        # a window started from a console often opens behind the active app: pop it up once
        time.sleep(0.3)
        hwnd = own_window()
        if not hwnd:
            return
        x, y, w, h = work_area()                                                    # fill the screen, keep the taskbar
        user32.SetWindowPos(wt.HWND(hwnd), wt.HWND(-1), x, y, w, h, 0x0040)          # topmost (brings it up)...
        user32.SetWindowPos(wt.HWND(hwnd), wt.HWND(-2), 0, 0, 0, 0, 0x0001 | 0x0002)  # ...then normal again
        user32.SetForegroundWindow(hwnd)
        keep_mirror_attached(lambda: api._placed)                                   # runs for the app's lifetime

    win.events.shown += lambda: threading.Thread(target=to_front, daemon=True).start()
    webview.start(debug="--uidebug" in sys.argv)
    screen.restore_window()
    os._exit(0)
