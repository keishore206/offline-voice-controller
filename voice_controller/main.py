"""Entry point: python -m voice_controller [--gui] [--text] [--dry-run] ["one-shot command"]"""
from __future__ import annotations

import argparse
import json
import socket
import sys

from . import __version__
from .agent import Agent
from .config import load_config, resolve
from .llm import LocalLLM
from .privacy import enforce_offline
from .safety import Guard
from .screen import Screen
from .stt import TextListener, make_listener
from .tools import ToolBox
from .tts import Speaker


def _hint_words(cfg: dict) -> list[str]:
    words = ["Open", "folder", "find", "copy", "table", "paste", "message", "draft", "lab report"]
    try:
        with open(resolve(cfg["messaging"]["contacts_file"]), encoding="utf-8") as f:
            words += list(json.load(f).keys())
    except OSError:
        pass
    return words


def doctor(cfg: dict) -> int:
    def check(label, fn):
        try:
            print(f"  [ok]   {label}: {fn() or 'ready'}")
            return True
        except Exception as e:
            print(f"  [miss] {label}: {e}")
            return False

    print(f"Offline Voice-to-Action Controller {__version__} - self check\n")

    def network():
        s = socket.socket()
        s.settimeout(1)
        try:
            s.connect(("1.1.1.1", 53))
            return "internet reachable (not used by the assistant)"
        except Exception as e:
            return "blocked for this process (offline guard active)" if "offline" in str(e) else "offline"
        finally:
            s.close()

    check("network", network)

    def internet():
        from .tools import os_reports_online
        mode = cfg["network"]["mode"]
        state = "connected" if os_reports_online() else "not connected"
        on = mode == "online" or (mode == "auto" and state == "connected")
        return f"PC is {state}; mode '{mode}' -> web features {'ON' if on else 'off'} (opened in your browser)"
    check("online/offline mode", internet)
    check("faster-whisper STT", lambda: (__import__("faster_whisper"),
          "installed; model " + cfg["stt"]["whisper_model"] +
          (" downloaded" if any(resolve("models/whisper").glob("*")) else " NOT downloaded - run scripts/download_models.py"))[1])
    check("vosk STT", lambda: (__import__("vosk"),
          "model found" if resolve(cfg["stt"]["vosk_model"]).exists() else "installed, model missing")[1])
    check("microphone", lambda: __import__("sounddevice").query_devices(kind="input")["name"])
    check("text-to-speech (Windows voice)", lambda: (__import__("pyttsx3").init(), "SAPI/OS voice")[1])

    def kokoro():
        from .tts import KokoroVoice
        v = KokoroVoice(cfg)
        return f"{len(v.voices)} natural voices, using {v.voice}"
    check("text-to-speech (Kokoro voices)", kokoro)
    check("screen capture", lambda: "%dx%d" % Screen().capture()[0].size)
    check("OCR (RapidOCR)", lambda: (__import__("rapidocr_onnxruntime"), "installed")[1])
    check("mouse/keyboard", lambda: "screen %dx%d" % tuple(__import__("pyautogui").size()))
    check("docx/xlsx readers", lambda: (__import__("docx"), __import__("openpyxl"), "installed")[2])
    check("assistant window (Tkinter)", lambda: f"Tk {__import__('tkinter').TkVersion}")

    def browser():
        from .browser import find_browser
        __import__("websocket")
        exe = find_browser(cfg["browser"]["app"])
        if not exe:
            raise RuntimeError("Edge/Chrome not found")
        return f"{exe} (sign in once in the assistant's window for YouTube subscribe etc.)"
    check("web page control (assistant browser)", browser)
    check("volume control", lambda: (__import__("pycaw"), "pycaw installed")[1])
    check("Recycle Bin deletes", lambda: (__import__("send2trash"), "send2trash installed")[1])

    def languages():
        name = cfg["stt"].get("multilingual_model", "small")
        found = any(resolve("models/whisper").glob(f"models--Systran--faster-whisper-{name}"))
        if not found:
            raise RuntimeError(f"not downloaded: python scripts\\download_models.py --whisper --whisper-size {name}")
        return f"Tamil / Hindi via Whisper {name} (translated to English on this PC)"
    check("Tamil / Hindi speech", languages)

    def ollama():
        llm = LocalLLM(cfg)
        if llm.available():
            return f"{cfg['llm']['model']} on {cfg['llm']['host']}"
        raise RuntimeError(f"not running or model missing (install Ollama, then: ollama pull {cfg['llm']['model']})")
    check("local LLM (Ollama)", ollama)
    print("\nThe rule planner works without the LLM; free-form commands need it.")
    return 0


class _Tee:
    """Everything printed also goes to logs/assistant.log, so problems can be looked at later."""

    def __init__(self, *streams):
        self.streams = [s for s in streams if s is not None]

    def write(self, s):
        for st in self.streams:
            try:
                st.write(s)
                st.flush()
            except Exception:
                pass

    def flush(self):
        for st in self.streams:
            try:
                st.flush()
            except Exception:
                pass

    def isatty(self):
        return False


def _start_log() -> None:
    import datetime as dt

    try:
        path = resolve("logs/assistant.log")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > 2_000_000:
            path.replace(path.with_suffix(".old.log"))
        f = open(path, "a", encoding="utf-8", buffering=1)
        f.write(f"\n===== {dt.datetime.now():%Y-%m-%d %H:%M:%S}  {' '.join(sys.argv[1:])} =====\n")
        sys.stdout = _Tee(sys.stdout, f)
        sys.stderr = _Tee(sys.stderr, f)
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    _start_log()
    ap = argparse.ArgumentParser(prog="voice-controller", description=__doc__)
    ap.add_argument("command", nargs="*", help="run one typed command and exit")
    ap.add_argument("--text", action="store_true", help="type commands instead of speaking")
    ap.add_argument("--dry-run", action="store_true", help="plan and log actions without touching the PC")
    ap.add_argument("--no-tts", action="store_true", help="print replies instead of speaking them")
    ap.add_argument("--config", help="path to config.toml")
    ap.add_argument("--doctor", action="store_true", help="check every component and exit")
    ap.add_argument("--gui", action="store_true", help="open the assistant window (talk or type, approve workflows)")
    ap.add_argument("--no-confirm", action="store_true", help="skip the 'is this workflow correct?' question")
    ap.add_argument("--high-contrast", action="store_true", help="window in high-contrast colours (WCAG AAA)")
    ap.add_argument("--text-scale", type=float, metavar="F", help="text size in the window, e.g. 1.5 = 150%%")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    if args.high_contrast:
        cfg["gui"]["high_contrast"] = True
    if args.text_scale:
        cfg["gui"]["text_scale"] = args.text_scale
    if args.no_confirm:
        cfg["agent"]["confirm_workflow"] = False
    if cfg["privacy"]["block_network"]:
        enforce_offline()
    if args.doctor:
        return doctor(cfg)
    if args.gui:
        from .gui import run_gui
        return run_gui(cfg, dry_run=args.dry_run, tts=not args.no_tts)

    one_shot = " ".join(args.command).strip()
    speaker = Speaker(enabled=cfg["tts"]["enabled"] and not args.no_tts, rate=int(cfg["tts"]["rate"]), cfg=cfg)
    if speaker.enabled:
        print(f"[tts] voice: {speaker.load() and speaker.voice_name}")
    listener = TextListener() if (args.text or one_shot) else make_listener(cfg, _hint_words(cfg))
    screen = Screen()
    toolbox = ToolBox(cfg, screen=screen, speaker=speaker, dry_run=args.dry_run)
    guard = Guard(cfg, listener, speaker, window_title=screen.active_window_title)
    try:
        llm = LocalLLM(cfg) if cfg["llm"]["enabled"] else None
    except ValueError as e:
        print(f"[llm] {e}")
        llm = None
    from .memory import Memory
    from .reminders import Reminders, popup

    def ring(item, missed):
        text = f"Reminder: {item['text']}" if item.get("kind") != "timer" else f"Time's up! {item['text']}"
        popup("Offline Voice Assistant", text)
        speaker.say(text)
    toolbox.llm = llm
    toolbox.reminders = Reminders(resolve("reminders.json"), on_fire=ring)
    if not one_shot:
        toolbox.reminders.start()
    agent = Agent(cfg, toolbox, guard, speaker, llm, memory=Memory(resolve("memory.json")))

    if one_shot:
        agent.handle(one_shot)
        speaker.wait_idle()  # the voice runs in parallel: let it finish before exiting
        return 0

    voice = not isinstance(listener, TextListener)
    wake = cfg["activation"]["wake_word"].lower().strip()
    hands_free = voice and cfg["activation"]["mode"] == "wake_word" and wake
    print(f"\nOffline Voice-to-Action Controller {__version__}  (speech: {listener.name}, "
          f"planner: {cfg['agent']['planner']}, LLM: {'on' if llm and llm.available() else 'off'})")
    if hands_free:
        print(f"Hands-free: say '{wake}, <command>'. Say '{wake}, exit' to quit. Ctrl+C also quits.")
    elif voice:
        print("Press Enter and speak - or type a command. 'exit' quits.")
    else:
        print("Type a command. 'exit' quits.")
    speaker.say("Ready.")

    try:
        while True:
            if hands_free:
                speaker.wait_idle()  # don't record my own voice
                heard = listener.listen()
                low = heard.lower().strip()
                if not low.startswith(wake):
                    continue
                command = low[len(wake):].strip(" ,.")
                if not command:
                    speaker.say("Yes?", wait=True)
                    command = listener.listen()
            elif voice:
                typed = input("\n[Enter to talk] > ").strip()
                if not typed:
                    speaker.stop()  # you want to talk: stop talking
                command = typed or listener.listen("  speak now...")
            else:
                command = listener.listen("\n> ")
            if command.lower().strip(" .!") in ("exit", "quit", "goodbye", "stop listening"):
                speaker.say("Goodbye.", wait=True)
                return 0
            if command:
                print(f"\ncommand: {command}")
                agent.handle(command)
    except KeyboardInterrupt:
        print("\nbye")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
