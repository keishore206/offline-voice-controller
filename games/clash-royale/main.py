"""
Voice-to-Action Clash Royale Controller
  python main.py            -> voice + overlay
  python main.py --adb      -> tap via adb instead of the scrcpy window (slower fallback)
  python main.py --wifi     -> connect to the phone over Wi-Fi first
  python main.py --classic  -> old compact tkinter panel instead of the neon command center
  python main.py --no-denoise -> raw mic straight to the recognizer (AI noise filter off)
"""
import os
import queue
import sys
import threading
import time
import tkinter as tk

import cards
import parser as cmdparser
import screen
import vision
from voice import make_listener, vlog

BG, FG, ACC, DIM, OK, BAD, PURPLE = "#14161c", "#e8e8ec", "#ffcc33", "#7a7f8c", "#45d483", "#ff5c5c", "#c13cd6"


class State:
    def __init__(self):
        self.hand = [None] * 4
        self.conf = [0.0] * 4
        self.elixir = 0.0
        self.scores = [{} for _ in range(4)]
        self.el_hist = []  # (time, elixir) for the last few seconds
        self.frame_t = 0.0
        self.vision_ms = 0.0
        self.lock = threading.Lock()


class Controller:
    def __init__(self, use_adb=False):
        screen.start_scrcpy()
        self.scr = screen.Screen()
        self.use_adb = use_adb
        self.adb = screen.AdbShell()     # direct touch injection over USB (fallback / --adb)
        self.adb._ensure()
        self.vis = vision.Vision()
        if not self.vis.cal:
            sys.exit("No calibration found. Run: python calibrate.py points")
        self.st = State()
        self.actions = queue.Queue()
        self.ui = queue.Queue()
        self.last_plays = []
        self.last_deploy = 0.0
        self.wait_elixir = True
        self.lat = []
        self.gen = 0          # command generation: a newer command replaces older ones still waiting
        self.mic_level = 0
        self.noise = None     # AI noise filter stats (denoise.py): noise cut in dB, voice detected, cpu ms
        threading.Thread(target=self.vision_loop, daemon=True).start()
        threading.Thread(target=self.exec_loop, daemon=True).start()

    # ---------------- vision ----------------
    def vision_loop(self):
        last_rect = 0
        self.mirror_ok = True
        while True:
            t = time.perf_counter()
            if t - last_rect > 1.0:
                try:
                    self.scr.update_rect()
                except Exception:
                    pass
                last_rect = t
            ok = self.scr.visible()
            if ok != self.mirror_ok:
                self.mirror_ok = ok
                self.emit("log", "phone mirror back - resumed" if ok else
                          "phone mirror hidden or covered - paused (bring the window back to play)")
            if not ok:          # what's on screen there is not the phone: don't read it
                time.sleep(0.1)
                continue
            try:
                f = self.scr.grab()
                hand, conf = self.vis.read_hand(f)
                el = self.vis.read_elixir(f)
            except Exception as e:
                self.emit("log", f"vision error: {e}")
                time.sleep(0.5)
                continue
            with self.st.lock:
                self.st.hand, self.st.conf, self.st.elixir = hand, conf, el
                self.st.scores = self.vis.last_scores
                now = time.perf_counter()
                self.st.el_hist = [(tt, e) for tt, e in self.st.el_hist if now - tt < 3.0] + [(now, el)]
                self.st.frame_t = now
                self.st.vision_ms = (self.st.frame_t - t) * 1000
            self.emit("state", None)
            time.sleep(max(0, 0.04 - (time.perf_counter() - t)))  # ~25 fps

    # ---------------- commands ----------------
    def emit(self, kind, data):
        self.ui.put((kind, data))
        if kind == "act":
            vlog(f"      [{data[0]}] {data[1]}")
        elif kind == "log":
            vlog(f"      log: {data}")

    def handle_text(self, text, t_end=None):
        t_end = t_end or time.perf_counter()
        t0 = time.perf_counter()
        deck = self.vis.deck
        acts = cmdparser.parse(text, deck if len(deck) >= 8 else None)
        parse_ms = (time.perf_counter() - t0) * 1000
        hand, el, _ = self.snapshot()
        vlog(f"   command '{text}' -> {acts}   hand={hand} elixir={el:.1f}")
        self.emit("heard", (text, acts, parse_ms))
        if any(a["kind"] in ("play", "cycle", "repeat") for a in acts):
            self.gen += 1
        for a in acts:
            if a["kind"] == "cancel":
                while not self.actions.empty():
                    self.actions.get_nowait()
                self.gen += 1  # also stops the one currently waiting
                self.emit("log", "queue cleared")
            elif a["kind"] == "repeat":
                for p in self.last_plays:
                    self.actions.put((dict(p, gen=self.gen), t_end))
            else:
                self.actions.put((dict(a, gen=self.gen), t_end))
        plays = [a for a in acts if a["kind"] == "play"]
        if plays:
            self.last_plays = plays

    def exec_loop(self):
        while True:
            a, t_end = self.actions.get()
            try:
                if a["kind"] == "cycle":
                    a = self.pick_cycle()
                    if not a:
                        continue
                self.play(a, t_end)
            except Exception as e:
                self.emit("log", f"error: {e}")

    def pick_cycle(self):
        with self.st.lock:
            hand = [h for h in self.st.hand if h]
        troops = [h for h in hand if cards.ctype(h) != "S"] or hand
        if not troops:
            self.emit("log", "cycle: hand unknown")
            return None
        c = min(troops, key=cards.cost)
        return {"kind": "play", "card": c, "pos": "back left"}

    def snapshot(self):
        with self.st.lock:
            return list(self.st.hand), self.st.elixir, self.st.frame_t

    def find_slot(self, card):
        """Strict match first, then the best-scoring slot for that card (relaxed)."""
        with self.st.lock:
            hand, scores = list(self.st.hand), list(self.st.scores)
        if card in hand:
            return hand.index(card)
        best, bs = -1, 0.55
        for i, sc in enumerate(scores):
            s = sc.get(card, 0)
            if s > bs and (hand[i] is None or hand[i] == card):
                best, bs = i, s
        return best

    def elixir_stuck(self):
        """True if the elixir reading has not moved for ~2.5 s (unreliable reading -> don't block)."""
        with self.st.lock:
            h = list(self.st.el_hist)
        if len(h) < 5 or h[-1][0] - h[0][0] < 2.5:
            return False
        vals = [e for _, e in h]
        return max(vals) - min(vals) < 0.05

    def deployed_check(self, slot, card, el_before, t_after):
        """Did the card leave the slot (or elixir drop)? Waits for frames after t_after."""
        deadline = time.perf_counter() + 0.9
        while time.perf_counter() < deadline:
            hand, el, ft = self.snapshot()
            if ft > t_after + 0.25:
                gone = (hand[slot] != card) if card else False
                spent = el < el_before - 0.8
                if gone or spent:
                    return time.perf_counter()  # when the deploy was seen on screen
            time.sleep(0.03)
        return None

    def play(self, a, t_end):
        card, pos, fixed_slot = a.get("card"), a["pos"], a.get("slot")
        label = f"{card or 'card %d' % (fixed_slot + 1)} -> {pos}"
        self.emit("act", (label, "waiting", DIM))
        # wait for a fresh frame after the previous deploy so the hand is up to date
        t_wait = time.perf_counter()
        while self.snapshot()[2] < self.last_deploy + 0.3 and time.perf_counter() - t_wait < 3.0:
            time.sleep(0.01)
        t_start = time.perf_counter()
        shown = None

        def show(status, color):
            nonlocal shown
            if status != shown:
                shown = status
                self.emit("act", (label, status, color))

        while True:
            hand, el, _ = self.snapshot()
            in_battle = any(hand)               # no card visible = menu / loading screen: never tap blind there
            if fixed_slot is not None:
                slot = fixed_slot if in_battle else -1
                card = hand[fixed_slot] or card
            else:
                slot = self.find_slot(card)
            need = cards.cost(card) if card else 0
            waited = time.perf_counter() - t_start
            if not in_battle:
                if waited > 4.0:
                    self.emit("act", (label, "not played - no battle on screen", BAD))
                    return
                show("no battle on screen - waiting", DIM)
            elif slot < 0:
                if waited > 4.0:
                    self.emit("act", (label, "NOT IN HAND (or say 'card 1-4')", BAD))
                    return
                show("not in hand - waiting for cycle", DIM)
            elif self.wait_elixir and el + 0.15 < need and waited < 15 and not self.elixir_stuck():
                show(f"waiting elixir {int(el)}/{need}", ACC)
            else:
                break
            if a.get("gen", self.gen) < self.gen:
                self.emit("act", (label, "skipped - newer command given", DIM))
                return
            time.sleep(0.02)

        sx, sy = self.vis.cal["slots"][slot]
        x, y = self.vis.point(pos, card)
        el_before = self.snapshot()[1]
        method = "adb"
        if not self.use_adb:
            # mouse taps land on whatever is on screen: only tap when the phone mirror is really visible
            t_hide = time.perf_counter()
            while not self.scr.visible():
                if time.perf_counter() - t_hide > 3.0 or a.get("gen", self.gen) < self.gen:
                    self.emit("act", (label, "not played - phone mirror is hidden (bring the window back)", BAD))
                    return
                show("phone mirror hidden - waiting", ACC)
                time.sleep(0.05)
            # 1) fast path: tap card, tap arena through the mirror window
            self.scr.tap(sx, sy)
            time.sleep(0.08)  # let the game register the card selection before the arena tap
            self.scr.tap(x, y)
            t_tap = time.perf_counter()
            method = "mouse"
            if not self.deployed_check(slot, card, el_before, t_tap):
                # 2) fallback: drag the card straight on the phone over USB
                show("mouse tap missed - retrying over USB", ACC)
                self.adb.drag((sx, sy), (x, y))
                method = "usb"
                seen = self.deployed_check(slot, card, el_before, time.perf_counter() + 0.3)
                ok, t_tap = seen is not None, (seen or time.perf_counter()) - 0.25
            else:
                ok = True
        else:
            self.adb.drag((sx, sy), (x, y))
            seen = self.deployed_check(slot, card, el_before, time.perf_counter() + 0.3)
            ok, t_tap = seen is not None, (seen or time.perf_counter()) - 0.25  # minus frame delay
        self.last_deploy = time.perf_counter()
        ms = (t_tap - t_end) * 1000
        if ok:
            self.lat.append(ms)
            self.emit("act", (label, f"DEPLOYED  slot {slot+1}  {ms:.0f} ms ({method})", OK))
            self.emit("lat", ms)
        else:
            self.emit("act", (label, "game did not accept it (not enough elixir / not in battle?)", BAD))


class Overlay:
    def __init__(self, ctl):
        self.ctl = ctl
        r = tk.Tk()
        self.root = r
        r.title("CR Voice Controller")
        r.configure(bg=BG)
        r.attributes("-topmost", True)
        # place the panel next to the phone window, always fully on screen
        x, y, w, h = ctl.scr.rect
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        pw, ph = 420, min(max(h, 640), sh - 80)
        if x + w + 12 + pw <= sw:
            px = x + w + 12                     # right of the phone
        elif x - pw - 12 >= 0:
            px = x - pw - 12                    # left of the phone
        else:
            px = 0                              # no room: left edge, move the phone window right
            try:
                hwnd = screen.find_window()
                screen.user32.SetWindowPos(screen.wt.HWND(hwnd), screen.wt.HWND(-1), pw + 10, 0, 0, 0, 0x0001 | 0x0010)
                ctl.scr.update_rect()
            except Exception:
                pass
        r.geometry(f"{pw}x{ph}+{px}+{max(0, min(y - 30, sh - ph - 60))}")
        r.after(500, lambda: (r.deiconify(), r.lift(), r.attributes("-topmost", True)))

        def L(text="", size=11, color=FG, bold=False, **kw):
            lb = tk.Label(r, text=text, bg=BG, fg=color, font=("Segoe UI", size, "bold" if bold else "normal"),
                          anchor="w", justify="left", **kw)
            lb.pack(fill="x", padx=14)
            return lb

        L("VOICE → ACTION", 10, ACC, True).pack(pady=(12, 0))
        self.mic = L("🎙 listening…", 10, DIM)
        L("HEARD", 9, DIM).pack(pady=(10, 0))
        self.heard = L("—", 17, FG, True, wraplength=390)
        self.parsed = L("", 10, ACC, wraplength=390)

        L("ELIXIR", 9, DIM).pack(pady=(12, 0))
        self.ecan = tk.Canvas(r, height=28, bg=BG, highlightthickness=0)
        self.ecan.pack(fill="x", padx=14)

        L("HAND", 9, DIM).pack(pady=(12, 0))
        hf = tk.Frame(r, bg=BG)
        hf.pack(fill="x", padx=14)
        self.slots = []
        for i in range(4):
            lb = tk.Label(hf, text="?", bg="#232733", fg=FG, font=("Segoe UI", 10, "bold"),
                          width=10, height=3, wraplength=90)
            lb.grid(row=0, column=i, padx=2)
            self.slots.append(lb)

        L("REACTION (end of speech → tap)", 9, DIM).pack(pady=(12, 0))
        self.latl = L("—", 22, OK, True)
        self.latavg = L("", 9, DIM)

        L("ACTIONS", 9, DIM).pack(pady=(12, 0))
        self.acts = tk.Listbox(r, bg="#1b1e26", fg=FG, font=("Consolas", 10), height=8,
                               highlightthickness=0, borderwidth=0)
        self.acts.pack(fill="both", expand=True, padx=14)
        self.act_rows = {}

        bf = tk.Frame(r, bg=BG)
        bf.pack(fill="x", padx=14, pady=6)
        self.ev = tk.BooleanVar(value=True)
        tk.Checkbutton(bf, text="Wait for elixir", variable=self.ev, bg=BG, fg=FG, selectcolor=BG,
                       activebackground=BG, command=lambda: setattr(ctl, "wait_elixir", self.ev.get())).pack(side="left")
        self.vms = tk.Label(bf, text="", bg=BG, fg=DIM, font=("Segoe UI", 9))
        self.vms.pack(side="right")

        self.entry = tk.Entry(r, bg="#232733", fg=FG, insertbackground=FG, font=("Segoe UI", 11), relief="flat")
        self.entry.pack(fill="x", padx=14, pady=(0, 12), ipady=6)
        self.entry.insert(0, "type a command + Enter (backup)")
        self.entry.bind("<FocusIn>", lambda e: self.entry.delete(0, "end"))
        self.entry.bind("<Return>", self.typed)
        r.after(30, self.poll)

    def typed(self, _):
        t = self.entry.get().strip()
        self.entry.delete(0, "end")
        if t:
            threading.Thread(target=self.ctl.handle_text, args=(t,), daemon=True).start()

    def draw_elixir(self, el):
        c = self.ecan
        c.delete("all")
        w = c.winfo_width() or 390
        seg = (w - 50) / 10
        for i in range(10):
            fill = max(0.0, min(1.0, el - i))
            x0 = i * seg
            c.create_rectangle(x0 + 1, 4, x0 + seg - 1, 24, fill="#2a2d38", outline="")
            if fill > 0:
                c.create_rectangle(x0 + 1, 4, x0 + 1 + (seg - 2) * fill, 24, fill=PURPLE, outline="")
        c.create_text(w - 22, 14, text=f"{el:.1f}", fill=FG, font=("Segoe UI", 13, "bold"))

    def poll(self):
        st = self.ctl.st
        n = 0
        try:
            while n < 200:
                kind, d = self.ctl.ui.get_nowait()
                n += 1
                if kind == "state":
                    pass
                elif kind == "partial":
                    self.mic.config(text=f"🎙 {d}…")
                elif kind == "heard":
                    text, acts, pms = d
                    self.heard.config(text=f"“{text}”")
                    desc = "  →  ".join(
                        f"{a['card'].upper()} @ {a['pos']}" if a["kind"] == "play" else a["kind"].upper()
                        for a in acts) or "(no command understood)"
                    self.parsed.config(text=f"{desc}   [parse {pms:.1f} ms]")
                    self.mic.config(text="🎙 listening…")
                elif kind == "act":
                    label, status, color = d
                    line = f"{label:28} {status}"
                    if label in self.act_rows and self.act_rows[label] < self.acts.size() \
                            and "DEPLOYED" not in self.acts.get(self.act_rows[label]):
                        i = self.act_rows[label]
                        self.acts.delete(i)
                        self.acts.insert(i, line)
                    else:
                        self.acts.insert(0, line)
                        self.act_rows = {k: v + 1 for k, v in self.act_rows.items()}
                        self.act_rows[label] = 0
                        i = 0
                    self.acts.itemconfig(i, fg=color)
                    while self.acts.size() > 30:
                        self.acts.delete("end")
                elif kind == "lat":
                    self.latl.config(text=f"{d:.0f} ms")
                    lat = self.ctl.lat
                    self.latavg.config(text=f"avg {sum(lat)/len(lat):.0f} ms  ·  best {min(lat):.0f} ms  ·  {len(lat)} deploys")
                elif kind == "log":
                    self.acts.insert(0, f"· {d}")
                    self.act_rows = {k: v + 1 for k, v in self.act_rows.items()}
        except queue.Empty:
            pass
        with st.lock:
            hand, conf, el, vms = list(st.hand), list(st.conf), st.elixir, st.vision_ms
        self.draw_elixir(el)
        for i, lb in enumerate(self.slots):
            h = hand[i]
            if h:
                ok = el + 0.15 >= cards.cost(h)
                lb.config(text=f"{h.title()}\n{cards.cost(h)}💧", fg=FG if ok else DIM,
                          bg="#2e3550" if ok else "#232733")
            else:
                lb.config(text="?", fg=DIM, bg="#232733")
        lv = self.ctl.mic_level
        bars = "▮" * min(10, (lv + 9) // 10) + "▯" * (10 - min(10, (lv + 9) // 10))
        nz = self.ctl.noise
        ai = f"   AI filter -{nz['cut_db']:.0f} dB" if nz else ""
        self.vms.config(text=f"mic {bars}   vision {vms:.0f} ms{ai}")
        self.root.after(30, self.poll)


def main():
    if "--wifi" in sys.argv:
        import wireless
        print("Connecting to the phone over Wi-Fi ...")
        if not wireless.ensure():
            sys.exit("Wireless connection failed - see the steps above (same Wi-Fi + Wireless debugging on).")
    ctl = Controller(use_adb="--adb" in sys.argv)
    neon = None
    if "--classic" not in sys.argv:
        try:
            import neon_ui
            neon = neon_ui
        except Exception as e:  # pywebview missing -> old panel still works
            print(f"Neon UI unavailable ({e}) - using the classic panel. Fix: pip install pywebview")
    ov = None if neon else Overlay(ctl)
    deck = ctl.vis.deck
    if len(deck) < 8:
        ctl.emit("log", f"only {len(deck)}/8 cards learned - run calibrate.py learn")
        deck = None  # recognise every card name until the full deck is learned
    try:
        vl = make_listener(deck, on_final=lambda t, te: ctl.handle_text(t, te),
                           on_partial=lambda p: ctl.emit("partial", p),
                           on_level=lambda lv: setattr(ctl, "mic_level", lv),
                           engine="vosk" if "--vosk" in sys.argv else "sapi",
                           denoise="--no-denoise" not in sys.argv,          # AI noise filter (denoise.py)
                           on_stats=lambda s: setattr(ctl, "noise", s))
        vl.start()
    except Exception as e:
        ctl.emit("log", f"mic error: {e} (typing still works)")
    if neon:
        neon.run(ctl)
    else:
        ov.root.mainloop()


if __name__ == "__main__":
    try:
        main()
    except BaseException as e:
        if isinstance(e, KeyboardInterrupt):
            raise
        import traceback
        msg = traceback.format_exc()
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "crash_log.txt"), "w") as f:
            f.write(msg)
        print("\n" + "=" * 60 + "\nCR Voice Controller crashed:\n" + msg + "=" * 60)
        print("(also saved to crash_log.txt - send this file for help)")
        try:
            from tkinter import messagebox
            messagebox.showerror("CR Voice Controller crashed", str(e) + "\n\nDetails saved in crash_log.txt")
        except Exception:
            pass
        sys.exit(1)
