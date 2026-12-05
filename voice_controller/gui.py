"""Desktop window: speak or type a task, see the workflow, approve it, watch it run.

    python -m voice_controller --gui

Everything stays on this machine: Tkinter (built into Python) draws the window, the same offline
speech engine, planner and tools as the console version do the work.

Threads:
  UI thread      Tk main loop. Only this thread touches widgets (others go through self.ui()).
  worker thread  loads models, runs agent.handle(), speaks replies, waits for your answers.
  voice thread   one microphone recording at a time (Whisper / Vosk).
"""
from __future__ import annotations

import ctypes
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from . import __version__
from . import accessibility as A
from .agent import Agent, Events
from .llm import LocalLLM
from .safety import Guard
from .screen import Screen
from .stt import TextListener, make_listener
from .tools import ToolBox
from .config import resolve
from .memory import Memory
from .reminders import Reminders, popup
from .tts import Speaker, voice_label

TITLE = "Offline Voice Assistant"
SCREEN_TOOLS = {"read_screen", "click_text", "download_image", "draw", "play_youtube"}  # window hides: OCR/clicks don't hit it
FOCUS_TOOLS = {"type_text", "press_keys", "scroll", "click_text", "send_message", "download_image"}
CONSOLE_TITLES = ("powershell", "command prompt", "cmd.exe", "windows terminal", "python.exe")
EXIT_WORDS = {"exit", "quit", "goodbye", "close the assistant"}
ICONS = {"todo": "○", "running": "▶", "ok": "✔", "failed": "✖", "cancelled": "⊘"}
C = dict(A.DEFAULT)        # colours of the window; replaced by A.HIGH_CONTRAST in high-contrast mode (see App)
EXAMPLES = ["play a song",
            "remind me in 10 minutes to drink water",
            "open paint and draw a house",
            "subscribe to mr beast"]


def _bmp(text: str) -> str:
    """Tk 8.6 can't draw characters outside the Basic Multilingual Plane (most emoji)."""
    return "".join(ch if ord(ch) <= 0xFFFF else "?" for ch in str(text))


class GuiListener:
    """What the agent and the safety gate call to get an answer - the window supplies it."""

    def __init__(self, app: "App"):
        self.app = app
        self.name = "gui"

    def listen(self, prompt: str = "") -> str:
        return self.app.ask(prompt)


class App(Events):
    def __init__(self, cfg: dict, dry_run: bool = False, tts: bool = True):
        self.cfg = cfg
        self.dry_run = dry_run
        gcfg = cfg.get("gui", {})
        self.auto_listen = bool(gcfg.get("auto_listen_answers", True))

        self.ui_q: queue.Queue = queue.Queue()
        self.cmd_q: queue.Queue = queue.Queue()
        self.answer_q: queue.Queue = queue.Queue()
        self.asking = False
        self.ask_gen = 0
        self.busy = False
        self.ready = False
        self.voice = None
        self.voice_busy = False
        self.voice_cancelled = False
        self.last_ext = None
        self.hidden = False
        self._geom = ""
        self.wf_lines: list[str] = []
        self.wf_state: list[str] = []
        self.wf_risky: list[bool] = []
        self.wf_detail: list[str] = []
        self.wf_source = ""
        self.hands_free = bool(gcfg.get("hands_free", False)) or cfg["activation"]["mode"] == "wake_word"
        self.wake = str(cfg["activation"].get("wake_word", "computer")).lower().strip() or "computer"
        self._wake_listening = False
        self._expect_command = False
        # accessibility: high-contrast colours (config / --high-contrast / Windows setting) and text size
        self.high_contrast = A.want_high_contrast(gcfg.get("high_contrast", "auto"))
        C.clear()
        C.update(A.HIGH_CONTRAST if self.high_contrast else A.DEFAULT)
        self.TONES = A.TONES_HIGH_CONTRAST if self.high_contrast else A.TONES_DEFAULT
        self.text_scale = A.clamp_scale(gcfg.get("text_scale", 1.0))
        self.F: dict[str, tkfont.Font] = {}

        if sys.platform == "win32":  # sharp text on scaled displays; matches mss/pyautogui coordinates
            try:  # its own taskbar button + icon, instead of Python's
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("OfflineVoiceAssistant")
            except Exception:
                pass
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass
        self.root = tk.Tk()
        self.scale = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self._build(bool(gcfg.get("always_on_top", True)))

        self.speaker = Speaker(enabled=cfg["tts"]["enabled"] and tts, rate=int(cfg["tts"]["rate"]),
                               on_say=lambda t: self.ui(lambda: self.log("assistant", t)), cfg=cfg)
        self.screen = Screen()
        self.toolbox = ToolBox(cfg, screen=self.screen, speaker=self.speaker, dry_run=dry_run)
        self.guard = Guard(cfg, GuiListener(self), self.speaker, window_title=self.target_window_title,
                           on_question=self.question)
        self.agent: Agent | None = None
        self.stop_requested = False
        self.memory = Memory(resolve("memory.json"))
        self.reminders = Reminders(resolve("reminders.json"), on_fire=self._reminder_fired)
        self.toolbox.reminders = self.reminders

        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(40, self._pump)
        self.root.after(600, self._track_foreground)
        self.root.after(300, self._check_internet)
        self.root.after(1000, self._hands_free_tick)
        threading.Thread(target=self._worker, name="assistant-worker", daemon=True).start()
        threading.Thread(target=self._hotkey_loop, name="hotkey", daemon=True).start()

    # ================================================================== layout
    def _build(self, on_top: bool) -> None:
        r = self.root
        r.title(TITLE)
        r.configure(bg=C["bg"])
        try:
            icon = resolve("assets/assistant.ico")
            if icon.exists():
                r.iconbitmap(default=str(icon))  # the taskbar / title-bar icon
        except tk.TclError:
            pass
        s = self.scale
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        w, h = min(int(500 * s), sw - 40), max(int(560 * s), sh - int(140 * s))
        r.geometry(f"{w}x{h}+{sw - w - int(16 * s)}+{int(24 * s)}")
        r.minsize(int(400 * s), int(520 * s))
        r.attributes("-topmost", on_top)

        # one named font per role: Ctrl + / Ctrl - / Ctrl 0 resize every piece of text at once (see zoom())
        for role, (family, _size, weight, slant) in A.FONT_ROLES.items():
            self.F[role] = tkfont.Font(root=r, family=family, size=A.font_size(role, self.text_scale),
                                       weight=weight, slant=slant)
        base = self.F["base"]
        style = ttk.Style(r)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        # visible keyboard focus on every control (2 px ring in the focus colour)
        for cls in ("TButton", "Yes.TButton", "No.TButton", "Mic.TButton", "Ex.TButton", "TCheckbutton"):
            style.configure(cls, focuscolor=C["focus"], focusthickness=2)
        style.map("TEntry", bordercolor=[("focus", C["focus"])], lightcolor=[("focus", C["focus"])])
        style.map("TCombobox", bordercolor=[("focus", C["focus"])], lightcolor=[("focus", C["focus"])])
        style.configure("TCheckbutton", foreground=C["ink"])
        style.map("TCheckbutton", background=[("active", C["bg"])], foreground=[("active", C["ink"])])
        style.configure("TFrame", background=C["bg"])
        style.configure("Panel.TFrame", background=C["panel"])
        style.configure("TLabel", background=C["bg"], foreground=C["ink"], font=base)
        style.configure("Muted.TLabel", background=C["bg"], foreground=C["muted"], font=self.F["small"])
        style.configure("H.TLabel", background=C["bg"], foreground=C["ink"], font=self.F["heading"])
        style.configure("Title.TLabel", background=C["bg"], foreground=C["ink"], font=self.F["title"])
        style.configure("TButton", font=base, padding=(10, 6))
        style.configure("Yes.TButton", font=self.F["bold"], foreground=C["on_button"], background=C["ok"])
        # hover colours keep the button text readable in both palettes
        hover = (lambda dark: "#ffffff" if self.high_contrast else dark)
        style.map("Yes.TButton", background=[("disabled", "#cbd5d1"), ("active", hover("#166534"))])
        style.configure("No.TButton", font=self.F["bold"], foreground=C["on_button"], background=C["bad"])
        style.map("No.TButton", background=[("disabled", "#e2cfcf"), ("active", hover("#991b1b"))])
        style.configure("Mic.TButton", font=self.F["bold"], foreground=C["on_button"], background=C["accent"])
        style.map("Mic.TButton", background=[("disabled", "#c7d2e6"), ("active", hover("#1e40af"))])
        style.configure("Ex.TButton", font=self.F["tiny"], padding=(6, 2))
        style.configure("TCheckbutton", background=C["bg"], font=self.F["small"])

        outer = ttk.Frame(r, padding=12)
        outer.pack(fill="both", expand=True)

        # --- header
        top = ttk.Frame(outer)
        top.pack(fill="x")
        ttk.Label(top, text=TITLE, style="Title.TLabel").pack(side="left")
        self.net_label = tk.Label(top, text="", bg=C["bg"], fg=C["muted"], font=self.F["small_bold"])
        self.net_label.pack(side="right")
        if self.dry_run:
            tk.Label(outer, text="PRACTICE MODE (--dry-run): I only show what I would do - nothing really "
                                 "happens on your PC. Start without --dry-run to do it for real.",
                     bg=C["banner_bg"], fg=C["banner_fg"], font=self.F["small_bold"], wraplength=w - 40,
                     justify="left", padx=8, pady=6).pack(fill="x", pady=(6, 0))
        # big "what I'm doing right now" banner, so you can follow along while apps open
        self.status = tk.Label(outer, text="Starting...", bg=C["status_bg"], fg=C["ink"], anchor="w",
                               font=self.F["bold"], padx=8, pady=5, wraplength=w - 40, justify="left")
        self.status.pack(fill="x", pady=(6, 0))
        self.engines = ttk.Label(outer, text="", style="Muted.TLabel")
        self.engines.pack(fill="x", pady=(2, 8))

        # --- workflow panel
        ttk.Label(outer, text="Workflow", style="H.TLabel").pack(anchor="w")
        self.wf_hint = ttk.Label(outer, text="Tell me a task. I'll show the steps here before doing anything.",
                                 style="Muted.TLabel", wraplength=w - 40, justify="left")
        self.wf_hint.pack(fill="x")
        wf_box = tk.Frame(outer, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        wf_box.pack(fill="x", pady=(4, 6))
        self.wf_text = tk.Text(wf_box, height=8, wrap="word", bd=0, padx=10, pady=8, bg=C["panel"],
                               fg=C["ink"], font=base, cursor="arrow", state="disabled")
        self.wf_text.pack(fill="both", expand=True)
        for tag, color in (("todo", C["muted"]), ("running", C["run"]), ("ok", C["ok"]),
                           ("failed", C["bad"]), ("cancelled", C["bad"]), ("warn", C["warn"])):
            self.wf_text.tag_configure(tag, foreground=color)
        self.wf_text.tag_configure("line", foreground=C["ink"], lmargin2=34)
        self.wf_text.tag_configure("detail", foreground=C["muted"], font=self.F["tiny"], lmargin1=34, lmargin2=34)
        self.wf_text.tag_configure("bold", font=self.F["bold"])

        # --- question bar (yes / no)
        self.q_frame = ttk.Frame(outer)
        self.q_frame.pack(fill="x", pady=(0, 8))
        self.q_label = ttk.Label(self.q_frame, text="", style="H.TLabel", wraplength=w - 40, justify="left")
        self.q_label.pack(fill="x")
        btns = ttk.Frame(self.q_frame)
        btns.pack(fill="x", pady=(4, 0))
        self.yes_btn = ttk.Button(btns, text="✔  Yes, go ahead", style="Yes.TButton", underline=3,
                                  command=lambda: self.answer("yes, go ahead"), state="disabled")
        self.yes_btn.pack(side="left", expand=True, fill="x", padx=(0, 4))
        self.no_btn = ttk.Button(btns, text="✖  No, cancel", style="No.TButton", underline=3,
                                 command=lambda: self.answer("no"), state="disabled")
        self.no_btn.pack(side="left", expand=True, fill="x", padx=(4, 0))
        self.q_hint = ttk.Label(self.q_frame, text="", style="Muted.TLabel", wraplength=w - 40, justify="left")
        self.q_hint.pack(fill="x", pady=(3, 0))

        # --- conversation
        ttk.Label(outer, text="Conversation", style="H.TLabel").pack(anchor="w")
        chat_box = tk.Frame(outer, bg=C["panel"], highlightbackground=C["border"], highlightthickness=1)
        chat_box.pack(fill="both", expand=True, pady=(4, 8))
        sb = ttk.Scrollbar(chat_box, orient="vertical")
        self.chat = tk.Text(chat_box, height=6, wrap="word", bd=0, padx=10, pady=8, bg=C["panel"], fg=C["ink"],
                            font=base, state="disabled", yscrollcommand=sb.set, cursor="arrow")
        sb.configure(command=self.chat.yview)
        sb.pack(side="right", fill="y")
        self.chat.pack(side="left", fill="both", expand=True)
        self.chat.tag_configure("you_name", foreground=C["you"], font=self.F["small_bold"])
        self.chat.tag_configure("ai_name", foreground=C["ai"], font=self.F["small_bold"])
        self.chat.tag_configure("you", foreground=C["ink"], spacing3=8)
        self.chat.tag_configure("ai", foreground=C["ink"], spacing3=8)
        self.chat.tag_configure("sys", foreground=C["muted"], font=self.F["small_italic"], spacing3=6)

        # --- input
        inp = ttk.Frame(outer)
        inp.pack(fill="x")
        self.entry = ttk.Entry(inp, font=self.F["entry"])
        self.entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.entry.bind("<Return>", lambda e: self.submit())
        self.send_btn = ttk.Button(inp, text="Send", command=self.submit, underline=1)
        self.send_btn.pack(side="left", padx=(6, 0))
        self.mic_btn = ttk.Button(inp, text="●  Speak", style="Mic.TButton", command=self.toggle_mic,
                                  state="disabled", underline=3)
        self.mic_btn.pack(side="left", padx=(6, 0))
        self.stop_btn = ttk.Button(inp, text="■ Stop task", style="No.TButton", command=self.request_stop,
                                   underline=7)
        r.bind("<F2>", lambda e: self.toggle_mic())
        r.bind("<Control-space>", lambda e: self.toggle_mic())
        r.bind("<Escape>", lambda e: self.answer("no") if self.asking else self.request_stop())
        self._bind_keyboard()

        ex = ttk.Frame(outer)
        ex.pack(fill="x", pady=(6, 0))
        ttk.Label(ex, text="Try:", style="Muted.TLabel").pack(side="left")
        for text in EXAMPLES[:3]:
            short = text if len(text) < 26 else text[:24] + "..."
            ttk.Button(ex, text=short, style="Ex.TButton",
                       command=lambda t=text: (self.entry.delete(0, "end"), self.entry.insert(0, t),
                                               self.entry.focus_set())).pack(side="left", padx=(4, 0))

        opts = ttk.Frame(outer)
        opts.pack(fill="x", pady=(6, 0))
        self.top_var = tk.BooleanVar(value=on_top)
        ttk.Checkbutton(opts, text="Keep on top", variable=self.top_var,
                        command=lambda: self.root.attributes("-topmost", self.top_var.get())).pack(side="left")
        self.voice_var = tk.BooleanVar(value=self.cfg["tts"]["enabled"])
        ttk.Checkbutton(opts, text="Speak replies", variable=self.voice_var,
                        command=self._toggle_voice).pack(side="left", padx=(10, 0))
        self.auto_var = tk.BooleanVar(value=self.auto_listen)
        ttk.Checkbutton(opts, text="Listen for my answers", variable=self.auto_var,
                        command=lambda: setattr(self, "auto_listen", self.auto_var.get())).pack(side="left",
                                                                                               padx=(10, 0))
        opts2 = ttk.Frame(outer)
        opts2.pack(fill="x", pady=(2, 0))
        self.web_var = tk.BooleanVar(value=str(self.cfg["network"]["mode"]).lower() != "offline")
        ttk.Checkbutton(opts2, text="Use internet features when connected (web search, websites)",
                        variable=self.web_var, command=self._toggle_web).pack(side="left")
        hk = str(self.cfg["gui"].get("hotkey", "ctrl+alt+space")).title().replace("+", "+")
        ttk.Label(opts2, text=f"F2 or {hk} = speak · Esc = no/stop · Alt+Y / Alt+N = yes / no · Ctrl +/- = text size",
                  style="Muted.TLabel", wraplength=w - 40, justify="right").pack(side="right")
        opts4 = ttk.Frame(outer)
        opts4.pack(fill="x", pady=(2, 0))
        self.hf_var = tk.BooleanVar(value=self.hands_free)
        ttk.Checkbutton(opts4, text=f"Hands-free: always listen for \"{self.wake.title()}, ...\"",
                        variable=self.hf_var, command=self._toggle_hands_free).pack(side="left")
        ttk.Label(opts4, text="I speak:", style="Muted.TLabel").pack(side="left", padx=(12, 0))
        self.lang_names = {"English": "en", "Tamil": "ta", "Hindi": "hi", "Any language": "auto"}
        start_lang = next((k for k, v in self.lang_names.items() if v == self.cfg["stt"].get("language", "en")),
                          "English")
        self.lang_pick = tk.StringVar(value=start_lang)
        self.lang_box = ttk.Combobox(opts4, textvariable=self.lang_pick, state="readonly", width=12,
                                     values=list(self.lang_names))
        self.lang_box.pack(side="left", padx=(4, 0))
        self.lang_box.bind("<<ComboboxSelected>>", lambda e: self._pick_language())
        opts3 = ttk.Frame(outer)
        opts3.pack(fill="x", pady=(4, 0))
        ttk.Label(opts3, text="Voice:", style="Muted.TLabel").pack(side="left")
        self.voice_pick = tk.StringVar(value="loading...")
        self.voice_box = ttk.Combobox(opts3, textvariable=self.voice_pick, state="readonly", width=24,
                                      values=["loading..."], height=20)
        self.voice_box.pack(side="left", padx=(4, 0))
        self.voice_box.bind("<<ComboboxSelected>>", lambda e: self._pick_voice())
        self.voice_note = ttk.Label(opts3, text="", style="Muted.TLabel")
        self.voice_note.pack(side="left", padx=(8, 0))
        self.voice_codes: dict[str, str] = {}

        self._render_workflow()
        self.entry.focus_set()

    # ================================================================== accessibility
    def _bind_keyboard(self) -> None:
        """Alt+letter for every main button (the letter is underlined), Ctrl + / - / 0 for text size."""
        r = self.root
        keys = {"y": self.yes_btn, "n": self.no_btn, "s": self.mic_btn, "e": self.send_btn, "t": self.stop_btn}
        for key, btn in keys.items():
            for k in (key, key.upper()):
                # invoke() does nothing while the button is disabled, exactly like a mouse click
                r.bind(f"<Alt-{k}>", lambda e, b=btn: (b.invoke(), "break")[1])
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            r.bind(seq, lambda e: self.zoom(+0.1))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            r.bind(seq, lambda e: self.zoom(-0.1))
        r.bind("<Control-0>", lambda e: self.zoom(None))

    def zoom(self, step: float | None) -> None:
        """Change the size of all text (None = back to the configured size)."""
        default = A.clamp_scale(self.cfg.get("gui", {}).get("text_scale", 1.0))
        self.text_scale = default if step is None else A.clamp_scale(self.text_scale + step)
        for role, f in self.F.items():
            f.configure(size=A.font_size(role, self.text_scale))
        self.set_status(f"Text size {round(self.text_scale * 100)}%")

    # ================================================================== thread plumbing
    def ui(self, fn) -> None:
        """Run fn on the UI thread (safe to call from any thread)."""
        self.ui_q.put(fn)

    def ui_wait(self, fn, timeout: float = 5.0):
        if threading.current_thread() is threading.main_thread():
            return fn()
        box: dict = {}
        done = threading.Event()

        def run():
            try:
                box["r"] = fn()
            finally:
                done.set()
        self.ui_q.put(run)
        done.wait(timeout)
        return box.get("r")

    def _pump(self) -> None:
        try:
            while True:
                fn = self.ui_q.get_nowait()
                try:
                    fn()
                except Exception as e:  # a UI glitch must never kill the window
                    print(f"[gui] {type(e).__name__}: {e}")
        except queue.Empty:
            pass
        self.root.after(40, self._pump)

    # ================================================================== worker
    def _worker(self) -> None:
        cfg = self.cfg
        self.ui(lambda: self.log("sys", "Loading the offline speech and AI models..."))
        llm = None
        if cfg["llm"]["enabled"]:
            try:
                llm = LocalLLM(cfg)
                llm.available()
            except ValueError as e:
                print(f"[llm] {e}")
                llm = None
        self.agent = Agent(cfg, self.toolbox, self.guard, self.speaker, llm, events=self, memory=self.memory)
        self.toolbox.llm = llm
        self.reminders.start()

        if cfg["stt"]["engine"] != "text":
            from .main import _hint_words
            v = make_listener(cfg, _hint_words(cfg))
            self.voice = None if isinstance(v, TextListener) else v
        self.ui(lambda: self.log("sys", "Loading the voice..."))
        self.speaker.load()  # even with "Speak replies" off, so the voice list is complete
        self.voice_codes = {voice_label(c): c for c in self.speaker.voice_choices()}
        labels = list(self.voice_codes)
        current = voice_label(self.speaker.voice_code)
        note = (f"Voice: {self.speaker.voice_name}" if not self.speaker.kokoro_error else
                f"Voice: Windows (Kokoro unavailable: {self.speaker.kokoro_error[:80]})")
        self.ui(lambda: (self.voice_box.configure(values=labels), self.voice_pick.set(current),
                         self.voice_note.configure(text=note)))
        speech = self.voice.name if self.voice else "none (type instead)"
        ai = f"{cfg['llm']['model']} (on)" if llm and llm.available() else "off - built-in commands only"
        planner = cfg["agent"]["planner"]

        def ready_ui():
            self.engines.configure(text=f"Speech: {speech}   ·   Local AI: {ai}   ·   Planner: {planner}   ·   "
                                        f"Privacy: your voice, screen and files never leave this PC")
            self.mic_btn.configure(state="normal" if self.voice else "disabled")
            self.log("sys", "Tell me a task in simple English - type it below, or press Speak (F2) and say it. "
                            "I'll show you the workflow and ask if it's correct before I do anything.")
        self.ui(ready_ui)
        self.ready = True
        self.set_status("Ready - tell me a task")
        self.speaker.say("Hello! Tell me what to do. I'll show you the plan and ask before I start." +
                         (" Practice mode is on, so I will only show what I would do." if self.dry_run else ""))

        while True:
            cmd = self.cmd_q.get()
            if cmd is None:
                return
            if isinstance(cmd, tuple):  # ("__say__", text): voice preview
                self.speaker.say(cmd[1])
                continue
            self.busy = True
            self.stop_requested = False
            self.ui(self._refresh_controls)
            self.set_status("Thinking: planning the workflow...", "work")
            try:
                self.agent.handle(cmd)
            except Exception as e:
                self.set_status(f"✖ Something went wrong: {e}", "bad")
                self.speaker.say(f"Something went wrong: {e}")
            self.busy = False
            self.ui(self._refresh_controls)

    # ================================================================== asking the user (worker thread)
    def question(self, kind: str) -> None:
        """Called just BEFORE the question is spoken: from now on, typed/clicked answers count."""
        while not self.answer_q.empty():
            try:
                self.answer_q.get_nowait()
            except queue.Empty:
                break
        self.ask_gen += 1
        self.voice_retries = 0
        self.asking = True
        self.ui(lambda: self._show_question(kind))

    def ask(self, prompt: str) -> str:
        if not self.asking:  # a question nobody announced (e.g. asked again after silence)
            self.question("workflow" if "workflow" in prompt.lower() else
                          "retry" if "another way" in prompt.lower() else "risky")
        gen = self.ask_gen
        if self.voice and self.auto_listen:
            # The voice speaks in its own thread. Typed/clicked answers count at once; the microphone
            # opens only when I've finished asking (so it doesn't hear me).
            end = time.time() + 60
            while self.speaker.speaking and self.answer_q.empty() and time.time() < end:
                time.sleep(0.1)
            if self.answer_q.empty() and self.asking and gen == self.ask_gen:
                self.ui(lambda: self._start_voice_when_free(gen, tries=15))
        try:
            answer = self.answer_q.get(timeout=120)
        except queue.Empty:
            answer = ""
        self.asking = False
        if self.voice_busy and self.voice:
            self.voice_cancelled = True
            self.voice.cancel()
        self.ui(self._hide_question)
        return answer

    def _show_question(self, kind) -> None:
        if kind is True or kind is False:  # older callers
            kind = "workflow" if kind else "risky"
        is_workflow = kind == "workflow"
        if kind == "retry":
            self.q_label.configure(text="A step didn't work. Let the local AI try another way?",
                                   foreground=C["warn"])
            self.yes_btn.configure(text="✔  Yes, try another way", state="normal")
            self.no_btn.configure(text="✖  No, stop here", state="normal")
            self.q_hint.configure(text="The AI would choose the next steps itself (it still asks before risky ones).")
            self.set_status("? A step failed - try another way?", "ask")
            self._refresh_controls()
            return
        if is_workflow:
            self.q_label.configure(text="Is this workflow correct?")
            self.yes_btn.configure(text="✔  Yes, run it")
            self.no_btn.configure(text="✖  No, cancel")
            self.q_hint.configure(text="Say or click Yes / No - or say/type a change, e.g. "
                                       "\"change 3pm to 4pm\" or \"no, open notepad instead\".")
            self.set_status("? Waiting for your OK on the workflow - say or click Yes / No", "ask")
        else:
            self.q_label.configure(text="This step is risky - should I go ahead?")
            self.yes_btn.configure(text="✔  Yes, go ahead")
            self.no_btn.configure(text="✖  No, don't")
            self.q_hint.configure(text="Say \"yes, go ahead\" or \"no\".")
            self.set_status("⚠ Waiting for your confirmation before a risky step", "ask")
        self.q_label.configure(foreground=C["warn"] if not is_workflow else C["ink"])
        self.yes_btn.configure(state="normal")
        self.no_btn.configure(state="normal")
        self._refresh_controls()
        self.root.bell() if not is_workflow else None

    def _hide_question(self) -> None:
        self.q_label.configure(text="")
        self.q_hint.configure(text="")
        self.yes_btn.configure(state="disabled")
        self.no_btn.configure(state="disabled")
        self._refresh_controls()

    # ================================================================== input (UI thread)
    def answer(self, text: str) -> None:
        if self.asking:
            self.route(text)

    def submit(self) -> None:
        text = self.entry.get().strip()
        if not text:
            return
        self.entry.delete(0, "end")
        self.route(text)

    def route(self, text: str) -> None:
        self.log("you", text)
        if self.asking:
            self.answer_q.put(text)
            # you answered while I was still asking: finish this sentence (no cut-off), skip the rest
            # of the question - the work starts right away while I talk
            self.speaker.finish_sentence()
            return
        low = text.lower().strip(" .!")
        if low in EXIT_WORDS:
            self.close()
            return
        if self.busy and low in ("stop", "cancel", "stop it", "abort"):
            self.request_stop()
            return
        if not self.ready:
            self.log("sys", "Still loading - your task will start in a moment.")
        elif self.busy:
            self.log("sys", "I'm still working on the last task. Say or type 'stop' (or press Esc) to stop it.")
            return
        self._cancel_wake()
        self.busy = True  # set now (not when the worker picks it up) so hands-free doesn't start listening
        self._refresh_controls()
        self.cmd_q.put(text)

    def request_stop(self) -> None:
        if not self.busy:
            return
        self.stop_requested = True
        self.speaker.stop()
        if self.asking:
            self.answer_q.put("no")
        self.log("sys", "Stopping after the current step...")

    def _refresh_controls(self) -> None:
        idle = not self.busy or self.asking
        self.send_btn.configure(state="normal" if idle else "disabled")
        if self.voice:
            self.mic_btn.configure(state="normal" if (idle or self.voice_busy) else "disabled",
                                   text="■  Stop" if self.voice_busy else "●  Speak")
        running = self.busy and not self.asking
        if running and not self.stop_btn.winfo_ismapped():
            self.stop_btn.pack(side="left", padx=(6, 0))
        elif not running and self.stop_btn.winfo_ismapped():
            self.stop_btn.pack_forget()

    # ================================================================== voice (UI thread)
    def _cancel_wake(self) -> None:
        """Stop a background wake-word recording (it must not hold the microphone)."""
        if self.voice_busy and self._wake_listening and self.voice:
            self.voice_cancelled = True
            self.voice.cancel()

    def toggle_mic(self) -> None:
        if not self.voice:
            return
        if self.voice_busy and self._wake_listening:  # hands-free was waiting: listen for a command now
            self._cancel_wake()
            self._expect_command = True
            if not self.hands_free:
                self.root.after(600, lambda: self._start_voice(None) if not self.voice_busy else None)
            return
        if self.voice_busy:
            self.voice_cancelled = True
            self.voice.cancel()
            return
        if self.busy and not self.asking:
            self.log("sys", "I'm still working on the last task.")
            return
        if self.speaker.speaking:  # you pressed Speak: you want to talk - I stop talking
            self.speaker.stop()
        self._start_voice(self.ask_gen if self.asking else None)

    def _start_voice_when_free(self, gen: int, tries: int) -> None:
        if not self.asking or gen != self.ask_gen:
            return
        if self.voice_busy:  # an earlier recording is still closing the microphone
            if tries > 0:
                self.root.after(200, lambda: self._start_voice_when_free(gen, tries - 1))
            return
        self._start_voice(gen)

    def _start_voice(self, gen: int | None, wake: bool = False) -> None:
        self.voice_busy = True
        self.voice_cancelled = False
        self._wake_listening = wake
        if not wake:
            self._refresh_controls()
            self.set_status("● Listening... speak now" + (" (yes / no / a change)" if gen is not None else ""),
                            "listen")
        else:
            self.set_status(f"Hands-free: say \"{self.wake.title()}, ...\" - or type below")

        def run():
            try:
                text = self.voice.listen()
            except Exception as e:
                text = ""
                self.ui(lambda: self.log("sys", f"Microphone problem: {e}"))
            self.ui(lambda: self._heard(text, gen, wake))
        threading.Thread(target=run, name="voice", daemon=True).start()

    def _heard(self, text: str, gen: int | None, wake: bool = False) -> None:
        self.voice_busy = False
        self._wake_listening = False
        cancelled = self.voice_cancelled
        if wake:  # background listening: only react to "<wake word>, <command>"
            t = (text or "").strip()
            m = re.match(rf"^\W*(?:hey|ok|okay|hi|hello)?\W*{re.escape(self.wake)}\b[\s,.!?:;-]*(?P<rest>.*)$",
                         t, re.I)
            if cancelled or not m or self.busy or self.asking:
                return
            rest = m["rest"].strip(" .!?")
            if rest:
                self.route(rest)
            else:
                self._expect_command = True
                self._expect_after = time.time() + 1.5  # let "Yes?" be said before the mic opens
                self.cmd_q.put(("__say__", "Yes?"))
            return
        self._refresh_controls()
        if not self.busy:
            self.set_status("Ready - tell me a task")
        elif self.asking:
            self.set_status("? Waiting for your answer - say it, type it, or click Yes / No", "ask")
        text = (text or "").strip()
        if not text:
            if cancelled:
                return
            if gen is not None and self.asking and gen == self.ask_gen and self.auto_listen:
                self.voice_retries = getattr(self, "voice_retries", 0) + 1
                if self.voice_retries <= 6:  # keep listening for your answer (~90 s in total)
                    self._start_voice(gen)
                    return
            self.voice_retries = 0
            self.log("sys", "I didn't hear anything. Press Speak (F2) and try again, or type it.")
            return
        self.voice_retries = 0
        if gen is not None and (not self.asking or gen != self.ask_gen):
            self.log("sys", f"(ignored late speech: \"{text}\")")  # never let old speech answer a new question
            return
        if gen is None and self.asking:
            self.log("sys", f"(heard \"{text}\" - please answer the question above)")
            return
        self.route(text)

    # ================================================================== talk from anywhere
    def _hotkey_loop(self) -> None:
        """A Windows-wide shortcut (default Ctrl+Alt+Space): starts listening even when this window
        is hidden behind other apps."""
        if sys.platform != "win32":
            return
        from ctypes import wintypes

        combo = str(self.cfg["gui"].get("hotkey", "ctrl+alt+space")).lower().replace(" ", "")
        mods, vk = 0x4000, None  # MOD_NOREPEAT
        for part in combo.split("+"):
            if part in ("ctrl", "control"):
                mods |= 0x2
            elif part == "alt":
                mods |= 0x1
            elif part == "shift":
                mods |= 0x4
            elif part in ("win", "windows"):
                mods |= 0x8
            elif part == "space":
                vk = 0x20
            elif re.fullmatch(r"f([1-9]|1[0-2])", part):
                vk = 0x6F + int(part[1:])
            elif len(part) == 1 and part.isalnum():
                vk = ord(part.upper())
        user32 = ctypes.windll.user32
        if vk is None or not user32.RegisterHotKey(None, 1, mods, vk):
            print(f"[gui] couldn't register the shortcut {combo} (another app may use it)")
            self.ui(lambda: self.log("sys", f"The shortcut {combo} is taken by another app - "
                                            "change [gui] hotkey in config.toml."))
            return
        print(f"[gui] talk shortcut ready: {combo}")
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == 0x0312:  # WM_HOTKEY
                self.ui(self._hotkey_pressed)

    def _hotkey_pressed(self) -> None:
        if self.hidden:
            return
        try:
            self.root.deiconify()
            self.root.lift()
        except tk.TclError:
            pass
        if self.asking or not self.busy:
            self.toggle_mic()
        else:
            self.log("sys", "I'm still working on the last task.")

    def _toggle_hands_free(self) -> None:
        self.hands_free = bool(self.hf_var.get())
        if not self.hands_free and self.voice_busy and self._wake_listening and self.voice:
            self.voice_cancelled = True
            self.voice.cancel()
        self.log("sys", f"Hands-free is on: say \"{self.wake.title()}, ...\" (for example \"{self.wake.title()}, "
                        f"play a song\")." if self.hands_free else "Hands-free is off. Press Speak or the shortcut.")

    def _hands_free_tick(self) -> None:
        """While hands-free is on and nothing else is happening, keep listening for the wake word."""
        try:
            idle = (self.ready and self.voice and not self.voice_busy and not self.busy and not self.asking
                    and not self.speaker.speaking and not self.hidden)
            if self.hands_free and idle and time.time() >= getattr(self, "_expect_after", 0):
                if self._expect_command:  # "Computer" ... "Yes?" ... now the command itself
                    self._expect_command = False
                    self._start_voice(None)
                else:
                    self._start_voice(None, wake=True)
        finally:
            self.root.after(500, self._hands_free_tick)

    def _pick_language(self) -> None:
        code = self.lang_names.get(self.lang_pick.get(), "en")
        if not self.voice or not hasattr(self.voice, "set_language"):
            self.log("sys", "Other languages need the Whisper speech engine.")
            return
        self.log("sys", f"Switching to {self.lang_pick.get()}...")

        def load():
            try:
                name = self.voice.set_language(code)
                note = "" if code == "en" else " I'll translate what you say to English."
                self.ui(lambda: self.log("sys", f"Now listening for {name}.{note}"))
            except Exception as e:
                self.ui(lambda: (self.log("sys", f"Couldn't switch language: {e}. Download the model with: "
                                                 "python scripts\\download_models.py --whisper --whisper-size small"),
                                 self.lang_pick.set("English")))
        threading.Thread(target=load, daemon=True).start()

    # ================================================================== reminders
    def _reminder_fired(self, item: dict, missed: bool) -> None:
        when = item["when"][11:16]
        text = ("Time's up! " + (item["text"] if item["text"] != "Your timer is done" else "")).strip() \
            if item.get("kind") == "timer" else f"Reminder: {item['text']}"
        if missed:
            text += f" (this was due at {when} while I was closed)"
        self.ui(lambda: self.log("sys", "⏰ " + text))
        popup("Offline Voice Assistant", text)
        self.speaker.say(text)  # queued: it never talks over the assistant

    def _toggle_voice(self) -> None:
        self.speaker.enabled = bool(self.voice_var.get())

    def _pick_voice(self) -> None:
        code = self.voice_codes.get(self.voice_pick.get())
        if not code:
            return
        self.speaker.set_voice(code)
        self.voice_note.configure(text=f"Voice: {self.speaker.voice_name}")
        if not self.busy:  # let the user hear it
            self.cmd_q.put(("__say__", "Hi, this is how I sound."))

    # ================================================================== display helpers
    TONES = A.TONES_DEFAULT  # replaced per instance in high-contrast mode

    def set_status(self, text: str, tone: str = "idle") -> None:
        bg, fg = self.TONES.get(tone, self.TONES["idle"])

        def show():
            self.status.configure(text=_bmp(text), bg=bg, fg=fg)
            # screen readers announce the window title: keep the current status in it
            short = " ".join(str(text).split())
            self.root.title(_bmp(f"{TITLE} - {short[:80]}" if short else TITLE))
        self.ui(show)

    def _check_internet(self) -> None:
        self._update_net()
        self.root.after(8000, self._check_internet)  # notices when Wi-Fi goes on or off

    def _toggle_web(self) -> None:
        self.cfg["network"]["mode"] = "auto" if self.web_var.get() else "offline"
        self._update_net()

    def _update_net(self) -> None:
        from .tools import os_reports_online

        connected = os_reports_online()
        allowed = str(self.cfg["network"]["mode"]).lower() != "offline"
        text, fg = (("● Online · web features on", C["ok"]) if connected and allowed else
                    ("● Online · web features off", C["muted"]) if connected else
                    ("● Offline · everything local", C["warn"]))
        self.net_label.configure(text=text, fg=fg)

    def log(self, who: str, text: str) -> None:
        self.chat.configure(state="normal")
        if who == "you":
            self.chat.insert("end", "You\n", "you_name")
            self.chat.insert("end", _bmp(text) + "\n", "you")
        elif who == "assistant":
            self.chat.insert("end", "Assistant\n", "ai_name")
            self.chat.insert("end", _bmp(text) + "\n", "ai")
        else:
            self.chat.insert("end", _bmp(text) + "\n", "sys")
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _render_workflow(self) -> None:
        t = self.wf_text
        t.configure(state="normal")
        t.delete("1.0", "end")
        if not self.wf_lines:
            t.insert("end", "No workflow yet.", "todo")
        for i, line in enumerate(self.wf_lines):
            state = self.wf_state[i]
            t.insert("end", f" {ICONS.get(state, '?')}  ", state)
            t.insert("end", f"{i + 1}. ", ("line", "bold"))
            t.insert("end", _bmp(line), "line")
            if self.wf_risky[i] and state in ("todo", "running"):
                t.insert("end", "   ⚠ asks you again", "warn")
            t.insert("end", "\n")
            if self.wf_detail[i] and state in ("ok", "failed", "cancelled"):
                t.insert("end", _bmp(self.wf_detail[i][:160]) + "\n", "detail")
        lines = int(t.index("end-1c").split(".")[0])
        t.configure(height=max(3, min(lines, 12)), state="disabled")
        self.wf_hint.configure(text=f"Made by the {self.wf_source}." if self.wf_source else
                               "Tell me a task. I'll show the steps here before doing anything.")

    # ================================================================== agent events (worker thread)
    def plan(self, command, lines, risky, source) -> None:
        self.wf_lines, self.wf_risky = list(lines), list(risky)
        self.wf_state = ["todo"] * len(lines)
        self.wf_detail = [""] * len(lines)
        self.wf_source = source if source != "live" else "local AI (it will decide each step as it goes)"
        self.ui(self._render_workflow)

    def add_step(self, line: str) -> int:
        if self.wf_source.startswith("local AI (it will"):
            if self.wf_lines and self.wf_lines[0].startswith("Let the local AI"):
                self.wf_lines, self.wf_state, self.wf_risky, self.wf_detail = [], [], [], []
        self.wf_lines.append(line)
        self.wf_state.append("todo")
        self.wf_risky.append(False)
        self.wf_detail.append("")
        self.ui(self._render_workflow)
        return len(self.wf_lines) - 1

    def step(self, index: int, state: str, detail: str = "") -> None:
        if 0 <= index < len(self.wf_state):
            self.wf_state[index] = state
            self.wf_detail[index] = detail or ""
            n = len(self.wf_lines)
            practice = " [practice - not really done]" if self.dry_run else ""
            if state == "running":
                self.set_status(f"▶ Now (step {index + 1} of {n}): {self.wf_lines[index]}{practice}", "work")
            elif state == "failed":
                self.set_status(f"✖ Step {index + 1} didn't work: {detail}", "bad")
            elif state == "cancelled":
                self.set_status(f"⊘ Stopped at step {index + 1} - nothing more was done", "bad")
            self.ui(self._render_workflow)

    def should_stop(self) -> bool:
        return self.stop_requested

    def before_action(self, name: str, args: dict) -> None:
        if self.dry_run:
            return
        if name in SCREEN_TOOLS or (name == "system" and args.get("action") == "screenshot"):
            self.ui_wait(self._hide)
            time.sleep(0.35)
        if name in FOCUS_TOOLS:
            self._focus_target()

    def after_action(self, name: str, args: dict) -> None:
        if self.hidden:
            self.ui_wait(self._show)

    def finished(self, ok: bool) -> None:
        if ok:
            done = sum(s == "ok" for s in self.wf_state)
            self.set_status(f"✔ Finished - {done} step{'s' if done != 1 else ''} done" +
                            (" (practice mode: nothing really changed)" if self.dry_run else "") +
                            ". Tell me the next task.", "ok")
        elif not any(s in ("failed", "cancelled") for s in self.wf_state):
            self.set_status("Nothing was done. Tell me a task.", "idle")
        else:
            i = next(i for i, s in enumerate(self.wf_state) if s in ("failed", "cancelled"))
            why = self.wf_detail[i] or self.wf_state[i]
            self.set_status(f"✖ Stopped at step {i + 1}: {why}. Tell me the next task.", "bad")
        self.ui(self._refresh_controls)

    # ================================================================== window/focus handling
    def _hide(self) -> None:
        """Move out of the way (no focus change) so screen reading and clicks don't hit this window."""
        self._geom = self.root.geometry()
        self.root.attributes("-alpha", 0.0)
        self.root.geometry("+-6000+-6000")
        self.root.update_idletasks()
        self.hidden = True

    def _show(self) -> None:
        self.root.geometry(self._geom)
        self.root.attributes("-alpha", 1.0)
        self.hidden = False

    def _track_foreground(self) -> None:
        """Remember the last app you used, so typing/keys go there and not into this window."""
        try:
            import pygetwindow as gw

            w = gw.getActiveWindow()
            title = (w.title if w else "") or ""
            if title and title != TITLE and not any(c in title.lower() for c in CONSOLE_TITLES):
                self.last_ext = w
        except Exception:
            pass
        self.root.after(600, self._track_foreground)

    def target_window_title(self) -> str:
        title = Screen.active_window_title()
        if title == TITLE and self.last_ext is not None:
            try:
                return self.last_ext.title or ""
            except Exception:
                return ""
        return title

    def _focus_target(self) -> None:
        if Screen.active_window_title() != TITLE or self.last_ext is None:
            return
        from .tools import bring_to_front

        if not bring_to_front(self.last_ext):
            print(f"[gui] could not focus '{getattr(self.last_ext, 'title', '?')}'")

    def close(self) -> None:
        if self.voice_busy and self.voice:
            self.voice.cancel()
        self.cmd_q.put(None)
        if self.asking:
            self.answer_q.put("no")
        self.root.destroy()

    def run(self) -> int:
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            pass
        return 0


def run_gui(cfg: dict, dry_run: bool = False, tts: bool = True) -> int:
    print(f"Offline Voice Assistant {__version__} - window mode. Logs appear here; close the window to quit.")
    return App(cfg, dry_run=dry_run, tts=tts).run()
