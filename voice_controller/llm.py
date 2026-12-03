"""Local LLM planner (Ollama on localhost). Decides one step at a time, ReAct-style."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .privacy import is_local_host

SYSTEM = """You are an offline assistant that controls the user's computer for them.
You complete the user's spoken command by calling ONE tool per reply. After each
tool runs you see its result, then you choose the next tool.

Tools:
{tools}

Rules:
- Reply with JSON only: {{"thought": "<short reasoning>", "tool": "<tool name>", "args": {{...}}}}
- Prefer file tools (open_folder, find_file, open_file, copy_table, compose_message) over
  clicking around; they are faster and more reliable.
- Use read_screen when you need to see what is on screen before clicking or typing.
- Never send, delete, buy or submit anything the user did not ask for. To send, use
  send_message; the user will be asked to confirm out loud.
- Only pass optional arguments the user actually said. Do NOT guess a file type, date or
  folder - leave them out. Use 1-2 distinctive words from the user's command as the query.
- If a step failed, do not repeat it with the same arguments: change something or call done
  and explain the problem.
- Call done with a one-sentence summary as soon as the command is complete.

Example - "mail Priya the second table from my chemistry titration report":
{{"thought": "find the report", "tool": "find_file", "args": {{"query": "titration"}}}}
{{"thought": "copy the table", "tool": "copy_table", "args": {{"which": "second"}}}}
{{"thought": "draft the mail", "tool": "compose_message", "args": {{"to": "priya", "body": "clipboard"}}}}
{{"thought": "drafted, not asked to send", "tool": "done", "args": {{"summary": "Drafted the table for Priya."}}}}"""


REWRITE = """Rewrite the user's request as a short command using ONLY these phrasings,
separated by commas. Keep names and file words from the request. Leave out anything not asked.

  open <app>                       | open <name> folder
  find <words from file name>      | find yesterday's <words> | find the latest <words>
  open it                          | copy the <final|first|second|third> table
  paste it into a new message for <person>
  write a message to <person> saying <text>
  send it                          | click <visible text>   | double click <visible text>
  type <text>                      | type <text> and press enter
  press <keys, e.g. ctrl plus s>   | scroll down | scroll up | what's on my screen | close this window
  save it                          | tell <person> that <text>
  search google for <words>        | search youtube for <words> | open <website, e.g. youtube or example.com>
  download the <first|second|third> <thing> image
  draw a <house|car|tree|sun|star|heart|circle|square|triangle|smiley|person>
  play <song or video name>        | play a song
  pause | resume | next song | previous song
  volume up | volume down | set volume to <n> | mute | unmute
  brightness up | brightness down | set brightness to <n> | take a screenshot | lock my pc
  what time is it | battery level | shut down | restart
  set a timer for <n> minutes      | remind me to <thing> at <time>
  subscribe to <channel>           | open <name> channel | click <text on the web page> | read this page
  whatsapp <person> saying <text>  | write a <letter/essay/notes about ...> in word
  make a table of <thing> in excel | rename it to <name> | move it to <folder> folder | zip it | delete it

Examples:
"I need the results table from my pendulum experiment sent over to Priya as a draft"
-> {{"command": "find pendulum, copy the final table, paste it into a new message for priya"}}
"pull up today's chem notes" -> {{"command": "find today's chem notes, open it"}}
"put the words project deadline friday into notepad" -> {{"command": "open notepad, type project deadline friday"}}
"could you write call the dentist at five in notepad for me" -> {{"command": "open notepad, type call the dentist at five"}}
"get me a picture of a tiger" -> {{"command": "download the first tiger image"}}
"it's way too loud" -> {{"command": "volume down"}}
"i want to hear some calm music" -> {{"command": "play calm music"}}
"could you make my screen a bit darker" -> {{"command": "brightness down"}}
"i'm going to sleep, turn off the computer" -> {{"command": "shut down"}}
"wake me up in 10 minutes" -> {{"command": "set a timer for 10 minutes"}}
"make a drawing of a house in paint" -> {{"command": "draw a house"}}
For type, include ONLY the note itself - never the request words (can you, jot down, in notepad, for me).
NEVER use type for an action (draw, download, select, click, save...): type only writes text.

If the request can't be expressed with these phrasings, reply {{"command": ""}}.
Reply with JSON only."""


REVISE = """The user asked for a computer task, then corrected it. Write the corrected task as ONE
plain request, keeping every detail of the original that the correction does not change.
Reply with JSON only: {"command": "<corrected request>"}

Examples:
Original: write a message to arjun saying lab is at 3pm   Correction: send it to priya instead
-> {"command": "write a message to priya saying lab is at 3pm"}
Original: open notepad and type hello   Correction: use wordpad
-> {"command": "open wordpad and type hello"}
Original: find yesterday's lab report and copy the final table   Correction: the first table
-> {"command": "find yesterday's lab report and copy the first table"}
Original: open my physics folder   Correction: chemistry
-> {"command": "open my chemistry folder"}"""


WRITE = """You write documents for the user: letters, applications, essays, notes, emails.
Write the complete document, ready to print, in simple clear English.
Format: plain text. Use '# ' for the title and '## ' for section headings if useful, '- ' for lists.
For letters use the usual parts (date, To, subject, greeting, body, closing, name) and leave
[Your Name] / [Date] style placeholders for details you don't know. No explanations before or after."""

TABLE = """You make tables for a spreadsheet. Reply with JSON only:
{"columns": ["...", "..."], "rows": [["...", "..."], ...]}
Use the values the user gives. If they give none, make a sensible empty template or a useful
example (e.g. a weekly timetable with days as rows). Numbers as numbers. At most 40 rows."""


PLAN = """You turn a user's request (simple English) into a short WORKFLOW of tool calls that
completes it on their computer. The user will check the workflow before it runs.

Tools:
{tools}

Rules:
- Reply with JSON only: {{"steps": [{{"tool": "<tool name>", "args": {{...}}}}, ...]}}
- Use only the tools listed, with only the argument names they show.
- Prefer file tools (open_folder, find_file, open_file, copy_table, compose_message) over clicking.
- After open_app, add a wait step of 2 seconds before typing or clicking.
- Only pass optional arguments the user actually said. Do not guess dates, types or folders.
- Never send, delete, buy or submit anything the user did not ask for.
- Do not add a "done" step.
- If the request cannot be done with these tools, reply {{"steps": []}}.

Example - "jot down buy milk in notepad and save it":
{{"steps": [{{"tool": "open_app", "args": {{"name": "notepad"}}}},
            {{"tool": "wait", "args": {{"seconds": 2}}}},
            {{"tool": "type_text", "args": {{"text": "buy milk"}}}},
            {{"tool": "press_keys", "args": {{"keys": "ctrl+s"}}}}]}}"""


class LocalLLM:
    def __init__(self, cfg: dict):
        llm = cfg["llm"]
        self.host = llm["host"].rstrip("/")
        self.model = llm["model"]
        self.timeout = float(llm["timeout"])
        hostname = urllib.parse.urlparse(self.host).hostname or ""
        if not is_local_host(hostname):
            raise ValueError(f"LLM host {self.host} is not on this machine; refusing (offline-only).")
        self._available: bool | None = None

    def _post(self, path: str, payload: dict) -> dict:
        # Ollama unloads an idle model after 5 min by default; reloading costs ~10-50 s on a laptop.
        payload.setdefault("keep_alive", "60m")
        req = urllib.request.Request(self.host + path, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read())

    def available(self) -> bool:
        if self._available is None:
            try:
                with urllib.request.urlopen(self.host + "/api/tags", timeout=2) as r:
                    names = [m["name"] for m in json.loads(r.read()).get("models", [])]
                base = self.model.split(":")[0]
                self._available = any(n == self.model or n.split(":")[0] == base for n in names)
                if not self._available:
                    print(f"[llm] Ollama is running but model '{self.model}' is missing: ollama pull {self.model}")
            except (urllib.error.URLError, OSError, ValueError):
                self._available = False
        return self._available

    def rewrite(self, command: str) -> str:
        """Translate free-form speech into the rule planner's phrasing (small models do this well)."""
        resp = self._post("/api/chat", {
            "model": self.model, "stream": False, "format": "json", "options": {"temperature": 0},
            "messages": [{"role": "system", "content": REWRITE.format()},
                         {"role": "user", "content": command}]})
        try:
            data = json.loads(resp.get("message", {}).get("content", ""))
            return str(data.get("command", "")).strip() if isinstance(data, dict) else ""
        except json.JSONDecodeError:
            return ""

    def write(self, topic: str) -> str:
        """Write a document (letter, essay, notes...) as plain text with simple markdown headings."""
        resp = self._post("/api/chat", {
            "model": self.model, "stream": False, "options": {"temperature": 0.4, "num_predict": 900},
            "messages": [{"role": "system", "content": WRITE},
                         {"role": "user", "content": topic}]}, )
        text = resp.get("message", {}).get("content", "").strip()
        return re.sub(r"^```\w*\n?|\n?```$", "", text).strip()

    def table(self, topic: str) -> dict:
        """A table as {"columns": [...], "rows": [[...], ...]} for Excel."""
        resp = self._post("/api/chat", {
            "model": self.model, "stream": False, "format": "json", "options": {"temperature": 0.2},
            "messages": [{"role": "system", "content": TABLE},
                         {"role": "user", "content": topic}]})
        try:
            data = json.loads(resp.get("message", {}).get("content", ""))
        except json.JSONDecodeError:
            return {}
        if not isinstance(data, dict):
            return {}
        cols = [str(c) for c in data.get("columns") or []]
        rows = [r if isinstance(r, list) else [r] for r in data.get("rows") or []]
        return {"columns": cols, "rows": rows}

    def revise(self, command: str, correction: str) -> str:
        """Apply the user's spoken correction to the original request ("send it to priya instead")."""
        resp = self._post("/api/chat", {
            "model": self.model, "stream": False, "format": "json", "options": {"temperature": 0},
            "messages": [{"role": "system", "content": REVISE},
                         {"role": "user", "content": f"Original: {command}   Correction: {correction}"}]})
        try:
            data = json.loads(resp.get("message", {}).get("content", ""))
            return str(data.get("command", "")).strip() if isinstance(data, dict) else ""
        except json.JSONDecodeError:
            return ""

    def plan(self, command: str, tool_text: str) -> list[tuple[str, dict]]:
        """Whole workflow up front, so the user can approve it before anything runs."""
        resp = self._post("/api/chat", {
            "model": self.model, "stream": False, "format": "json", "options": {"temperature": 0},
            "messages": [{"role": "system", "content": PLAN.format(tools=tool_text)},
                         {"role": "user", "content": command}]})
        try:
            data = json.loads(resp.get("message", {}).get("content", ""))
        except json.JSONDecodeError:
            return []
        steps = data.get("steps") if isinstance(data, dict) else None
        out = []
        for s in steps or []:
            if isinstance(s, dict) and isinstance(s.get("tool"), str):
                args = s.get("args") if isinstance(s.get("args"), dict) else {}
                out.append((s["tool"], args))
        return out

    def next_step(self, command: str, tool_text: str, state: str, history: list[dict]) -> dict:
        lines = []
        for i, h in enumerate(history, 1):
            obs = h["observation"]
            if i < len(history) and len(obs) > 400:
                obs = obs[:400] + "..."
            lines.append(f"{i}. {h['tool']}({json.dumps(h['args'])}) -> {'OK' if h['ok'] else 'FAILED'}: {obs}")
        user = (f"Command: {command}\n\nCurrent state:\n{state}\n\n"
                f"Steps so far:\n{chr(10).join(lines) or '(none)'}\n\nNext step as JSON:")
        messages = [{"role": "system", "content": SYSTEM.format(tools=tool_text)},
                    {"role": "user", "content": user}]
        last_err = None
        for _ in range(2):
            resp = self._post("/api/chat", {"model": self.model, "messages": messages, "stream": False,
                                            "format": "json", "options": {"temperature": 0}})
            content = resp.get("message", {}).get("content", "")
            try:
                data = json.loads(content)
                if isinstance(data, dict) and data.get("tool"):
                    data.setdefault("args", {})
                    if not isinstance(data["args"], dict):
                        data["args"] = {}
                    return data
                last_err = f"no tool in reply: {content[:200]}"
            except json.JSONDecodeError as e:
                last_err = f"bad JSON: {e}"
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": "Reply with a single JSON object with keys thought, tool, args."})
        raise RuntimeError(f"local LLM gave an unusable reply ({last_err})")
