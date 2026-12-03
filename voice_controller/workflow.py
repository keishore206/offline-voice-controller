"""Turns a plan into a plain-English workflow the user can check, and reads their answer.

    [("open_folder", {"name": "physics"}), ("find_file", {"query": "lab report", "modified": "yesterday"})]
    -> 1. Open your "physics" folder
       2. Find the file named like "lab report" (changed yesterday)

The user then says or types "yes" (run it), "no" (cancel) or a change such as
"change 3pm to 4pm" / "no, open notepad instead".
"""
from __future__ import annotations

import re

from .safety import is_affirmative, words

Step = tuple[str, dict]

_WHEN = {
    "yesterday": "changed yesterday", "today": "changed today", "this_week": "changed this week",
    "last_week": "changed last week", "latest": "the most recent one",
}
_KEY_NAMES = {
    "alt+f4": "Close the current window (Alt+F4)", "ctrl+c": "Copy the selection (Ctrl+C)",
    "ctrl+v": "Paste (Ctrl+V)", "ctrl+s": "Save (Ctrl+S)", "ctrl+z": "Undo (Ctrl+Z)",
    "ctrl+a": "Select everything (Ctrl+A)", "enter": "Press Enter", "alt+tab": "Switch window (Alt+Tab)",
    "win+d": "Show the desktop (Win+D)", "ctrl+enter": "Press Ctrl+Enter (sends in most mail apps)",
}


def _q(text) -> str:
    return f'"{str(text).strip()}"'


def describe_step(name: str, args: dict) -> str:
    a = args or {}
    if name == "open_app":
        return f"Open the {str(a.get('name', '')).strip().title()} app"
    if name == "open_folder":
        return f"Open your {_q(a.get('name', ''))} folder"
    if name == "find_file":
        text = f"Find the file named like {_q(a.get('query', ''))}"
        extras = []
        if a.get("modified"):
            extras.append(_WHEN.get(str(a["modified"]), f"changed {a['modified']}"))
        if a.get("folder"):
            extras.append(f"in the {a['folder']} folder")
        if a.get("ext"):
            extras.append(f"type {a['ext']}")
        return text + (f" ({', '.join(extras)})" if extras else "")
    if name == "open_file":
        p = str(a.get("path", "last"))
        return "Open that file" if p.lower() in ("last", "it", "that", "this", "last_file") else f"Open {_q(p)}"
    if name == "copy_table":
        w = str(a.get("which", "final")).lower()
        w = {"last": "final"}.get(w, w)
        label = f"table number {w}" if w.isdigit() else f"{w} table"
        return f"Copy the {label} from the file"
    if name == "compose_message":
        body = str(a.get("body", "clipboard"))
        what = "with what I copied" if body.strip().lower() in ("clipboard", "", "it", "that") else f"saying {_q(body)}"
        return f"Write a new message draft to {str(a.get('to', '')).strip().title()} {what} (not sent)"
    if name == "send_message":
        return "Send the message"
    if name == "open_website" and str(a.get("site", "")).lower() == "yt":
        return 'Open the website "youtube" in your browser (needs internet)'
    if name == "read_screen":
        return "Read what is on your screen"
    if name == "click_text":
        kind = "Double-click" if a.get("double") else "Right-click" if a.get("right") else "Click"
        return f"{kind} on {_q(a.get('text', ''))}"
    if name == "type_text":
        return f"Type {_q(a.get('text', ''))}" + (" and press Enter" if a.get("enter") else "")
    if name == "press_keys":
        k = str(a.get("keys", "")).lower().replace(" ", "")
        return _KEY_NAMES.get(k, f"Press {'+'.join(p.title() if len(p) > 1 else p.upper() for p in k.split('+'))}")
    if name == "scroll":
        return f"Scroll {a.get('direction', 'down')}"
    if name == "wait":
        return f"Wait {float(a.get('seconds', 2)):g} seconds"
    if name == "open_website":
        return f"Open the website {_q(a.get('site', ''))} in your browser (needs internet)"
    if name == "web_search":
        site = str(a.get("site", "google")).strip().lower()
        site = ("Google" if site in ("the web", "web", "internet", "the internet", "online", "", "google") else
                "Google Images" if site in ("images", "google images", "pictures", "photos") else site.title())
        return f"Search {site} for {_q(a.get('query', ''))} in your browser (needs internet)"
    if name == "download_image":
        n = a.get("which", 1)
        nth = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth"}.get(n if isinstance(n, int) else 0,
                                                                                    f"number {n}")
        return (f"Select the {nth} picture of {_q(a.get('query', ''))} and save it in your Downloads folder "
                f"(right-click > Save image as; needs internet)")
    if name == "web_click":
        n = a.get("nth", 1)
        return f"Click {_q(a.get('text', ''))} on the web page" + (f" (match number {n})" if n not in (1, "1") else "")
    if name == "web_type":
        where = f"the {a['field']} box" if a.get("field") else "the search box"
        return f"Type {_q(a.get('text', ''))} into {where} on the page" + (" and press Enter" if a.get("enter", True) else "")
    if name == "web_read":
        return "Read the web page"
    if name == "youtube_channel":
        return f"Open the YouTube channel {_q(a.get('name', ''))} (needs internet)"
    if name == "media":
        return {"play": "Resume playing", "pause": "Pause what's playing", "toggle": "Play / pause",
                "next": "Skip to the next song or video", "previous": "Go back to the previous song",
                "stop": "Stop playing"}.get(str(a.get("action", "toggle")), f"Media: {a.get('action')}")
    if name == "system":
        act, v = str(a.get("action", "")), a.get("value", "")
        return {"volume_up": f"Turn the volume up by {v or 10}%", "volume_down": f"Turn the volume down by {v or 10}%",
                "set_volume": f"Set the volume to {v}%", "mute": "Mute the sound", "unmute": "Unmute the sound",
                "brightness_up": f"Make the screen brighter by {v or 20}%",
                "brightness_down": f"Make the screen dimmer by {v or 20}%",
                "set_brightness": f"Set the screen brightness to {v}%", "screenshot": "Take a screenshot",
                "lock": "Lock the PC", "battery": "Check the battery", "time": "Tell you the time",
                "date": "Tell you the date", "cancel_shutdown": "Cancel the shutdown"}.get(act, f"PC setting: {act}")
    if name == "power":
        act = str(a.get("action", "")).replace("_", " ")
        return f"{act.capitalize()} the PC" + (" in 30 seconds" if act in ("shutdown", "restart") else "")
    if name == "rename_file":
        return f"Rename that file to {_q(a.get('new_name', ''))}"
    if name in ("move_file", "copy_file"):
        return f"{'Move' if name == 'move_file' else 'Copy'} that file to your {_q(a.get('folder', ''))} folder"
    if name == "zip_file":
        return "Put that " + ("folder" if a.get("path") == "folder" else "file") + " into a .zip"
    if name == "delete_file":
        return "Move that file to the Recycle Bin"
    if name == "whatsapp_message":
        return f"Open WhatsApp and write {_q(a.get('text', ''))} to {str(a.get('to', '')).title()} (not sent)"
    if name == "write_document":
        return f"Write {_q(a.get('topic', ''))} with the local AI and open it in Word"
    if name == "make_spreadsheet":
        return f"Make a sheet for {_q(a.get('topic', ''))} with the local AI and open it in Excel"
    if name == "set_timer":
        m = float(a.get("minutes", 0) or 0)
        span = f"{m:g} minute{'s' if m != 1 else ''}" if m >= 1 else f"{round(m * 60)} seconds"
        return f"Set a timer for {span}" + (f" ({a['label']})" if a.get("label") else "")
    if name == "set_reminder":
        return f"Remind you to {a.get('text', '')} {a.get('at', '')}".strip()
    if name == "list_reminders":
        return "Tell you your timers and reminders"
    if name == "cancel_reminders":
        return "Cancel all timers and reminders"
    if name == "play_youtube":
        return f"Play {_q(a.get('query', 'popular songs'))} on YouTube - open it and click the first video (needs internet)"
    if name == "draw":
        return f"Draw a {str(a.get('shape', '')).strip()} in Paint with the mouse"
    if name == "say":
        return f"Tell you: {_q(a.get('text', ''))}"
    if name == "done":
        return "Finish"
    pretty = ", ".join(f"{k}={v}" for k, v in a.items())
    return f"{name.replace('_', ' ').capitalize()}" + (f" ({pretty})" if pretty else "")


def describe(steps: list[Step]) -> list[str]:
    return [describe_step(n, a) for n, a in steps]


def say_step(line: str) -> str:
    """'Search Google for "x" in your browser (needs internet)' -> 'search Google for x in your browser.'"""
    s = re.sub(r'\s*\([^)]*\)|["]', "", line).strip()
    s = re.sub(r"\s+-\s+", ", ", s)
    s = s[0].lower() + s[1:] if s and not s[:2].isupper() else s
    return s.rstrip(".") + "."


def spoken(lines: list[str]) -> str:
    """'First, open X. Then, find Y. Finally, copy Z.' (or a short count for long plans)."""
    if not lines:
        return ""
    # spoken: drop the bracketed notes ("(needs internet)") and quotes - they're on the screen
    clean = [re.sub(r'\s*\([^)]*\)|["]', "", s).strip() for s in lines]
    clean = [re.sub(r"\s+-\s+", ", ", s) for s in clean]
    clean = [s[0].lower() + s[1:] if s and not s[:2].isupper() else s for s in clean]
    if len(clean) == 1:
        return f"I will {clean[0]}."
    if len(clean) > 6:
        return f"It has {len(clean)} steps, starting with: {clean[0]}. The full list is on the screen."
    parts = [f"First, {clean[0]}."] + [f"Then, {c}." for c in clean[1:-1]] + [f"Finally, {clean[-1]}."]
    return " ".join(parts)


# ---------------------------------------------------------------- reading the user's answer

_LEAD_NO = re.compile(r"^(?:(?:no|nope|nah|not quite|not really|wrong|incorrect|wait|hold on|actually|"
                      r"sorry|instead|i mean|i meant|i said|rather|but)\b[\s,.:;!-]*)+")
_CANCEL = re.compile(r"^(?:cancel|stop|abort|never ?mind|forget it|forget about it|nothing|quit|exit|"
                     r"don'?t|do not|leave it|skip it)?(?:\s+(?:it|that|this|all|everything|please))*$")
_CHANGE_HINT = re.compile(r"\b(?:but|instead|change|replace|except|rather than|not)\b")


def classify_reply(answer: str, cfg: dict) -> tuple[str, str]:
    """Return ("yes"|"no"|"change"|"none", correction_text)."""
    text = " ".join(answer.lower().replace("’", "'").split()).strip(" .!?")
    if not words(text):
        return "none", ""
    if is_affirmative(text, cfg) and not _CHANGE_HINT.search(text):
        return "yes", ""
    # "yes but send it to priya" / "no, open notepad instead" / "change 3pm to 4pm"
    rest = re.sub(r"^(?:yes|yeah|yep|ok|okay|sure)\b[\s,]*(?:but\b[\s,]*)?", "", text)
    rest = _LEAD_NO.sub("", rest).strip(" ,.")
    rest = re.sub(r"\s+instead$", "", rest).strip()
    if _CANCEL.fullmatch(rest):
        return "no", ""
    return "change", rest


def apply_change(command: str, correction: str, steps: list[Step] | None = None) -> str | None:
    """Edit the original command with a simple spoken correction, without any model.

    "change 3pm to 4pm" / "4pm not 3pm" / "priya instead of arjun" / "send it to priya"
    """
    cmd = " ".join(command.lower().split())
    c = correction.lower().strip()

    # "send it to priya" / "to priya" / "make it for priya": swap the recipient of the planned message
    m = re.match(r"^(?:(?:send|write|address|make|give|mail|email)\s+)?(?:it|that|this|the message|the draft|"
                 r"the mail|the email)?\s*(?:to|for)\s+(?P<who>[a-z][\w.-]*(?:\s+[a-z][\w.-]*)?)$", c)
    if m and steps:
        old = next((str(a.get("to", "")).lower().strip() for n, a in steps if n == "compose_message"), "")
        if old and re.search(rf"\b{re.escape(old)}\b", cmd):
            return re.sub(rf"\b{re.escape(old)}\b", m["who"], cmd, count=1)

    pats = [
        r"^(?:change|replace|switch|swap|make)\s+(?:the\s+)?(?P<a>.+?)\s+(?:to|with|into|for)\s+(?P<b>.+)$",
        r"^(?:use\s+|say\s+)?(?P<b>.+?)\s+instead of\s+(?P<a>.+)$",
        r"^(?:use\s+|say\s+)?(?P<b>.+?)\s+(?:not|rather than)\s+(?P<a>.+)$",
        r"^(?:it'?s|it is|it should be)\s+(?P<b>.+?)\s*,?\s+not\s+(?P<a>.+)$",
    ]
    for p in pats:
        m = re.match(p, c)
        if not m:
            continue
        a, b = m["a"].strip(" ,."), m["b"].strip(" ,.")
        a = re.sub(r"^(?:the|a|an)\s+", "", a)
        if a and re.search(rf"\b{re.escape(a)}\b", cmd):
            # "to priya instead of arjun": don't double the preposition already in the command
            if not re.match(r"(?:to|for|with)\b", a):
                b = re.sub(r"^(?:to|for|with)\s+", "", b)
            return re.sub(rf"\b{re.escape(a)}\b", b, cmd, count=1)
    return None
