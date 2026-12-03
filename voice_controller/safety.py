"""Spoken confirmation before anything that is hard to undo (sending, deleting, paying...)."""
from __future__ import annotations

import os
import re

from .tools import Tool


def words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def quiet_before_listening(listener, speaker) -> None:
    """A microphone must not record the assistant's own voice: wait until it has finished talking.
    (The window handles this itself, so typed/clicked answers still count while it talks.)"""
    if getattr(listener, "needs_quiet", False) and hasattr(speaker, "wait_idle"):
        speaker.wait_idle()


def is_affirmative(answer: str, cfg: dict) -> bool:
    ws = words(answer)
    if not ws or any(w in cfg["safety"]["deny_words"] for w in ws):
        return False
    text = " ".join(ws)
    return any(re.search(rf"\b{re.escape(p)}\b", text) for p in cfg["safety"]["confirm_phrases"])


class Guard:
    def __init__(self, cfg: dict, listener, speaker, window_title=lambda: "", on_question=None):
        self.cfg = cfg
        self.listener = listener
        self.speaker = speaker
        self.window_title = window_title
        self.on_question = on_question  # lets a display show Yes/No before the question is spoken

    def _in_messaging_window(self) -> bool:
        title = (self.window_title() or "").lower()
        return any(w in title for w in self.cfg["safety"]["messaging_windows"])

    def check(self, tool: Tool, args: dict, ctx: dict | None = None) -> str | None:
        """Return a human description of the risk if this step needs confirmation."""
        ctx = ctx or {}
        if tool.sensitive:
            if tool.name == "send_message":
                d = ctx.get("draft")
                return f"send the message to {d['to']}" if d else "send this message"
            if tool.name == "power":
                return f"{str(args.get('action', 'shut down')).replace('_', ' ')} the computer"
            if tool.name == "delete_file":
                f = ctx.get("last_file")
                return f"move {os.path.basename(f) if f else 'the file'} to the Recycle Bin"
            return f"run {tool.name}"
        if tool.name == "click_text":
            target = str(args.get("text", ""))
            if any(w in self.cfg["safety"]["risky_click_words"] for w in words(target)):
                return f"click '{target}'"
        if tool.name == "press_keys":
            keys = str(args.get("keys", "")).lower().replace(" ", "")
            if keys in ("shift+delete", "ctrl+enter", "alt+s"):
                return f"press {keys}"
            if keys in ("enter", "return") and self._in_messaging_window():
                return "press Enter in a messaging window, which may send a message"
        if tool.name == "type_text" and args.get("enter") and self._in_messaging_window():
            return "type and press Enter in a messaging window, which may send a message"
        return None

    def confirm(self, reason: str) -> bool:
        if self.on_question:
            self.on_question("risky")
        self.speaker.say(f"I'm about to {reason}. Say 'yes, go ahead' to confirm, or 'no' to cancel.")
        for _ in range(2):
            quiet_before_listening(self.listener, self.speaker)
            answer = self.listener.listen("confirm> ")
            if answer:
                ok = is_affirmative(answer, self.cfg)
                self.speaker.say("Okay, going ahead." if ok else "Cancelled. I did not do it.")
                return ok
        self.speaker.say("I didn't hear a confirmation, so I cancelled.")
        return False
