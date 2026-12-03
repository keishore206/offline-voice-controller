"""What the assistant remembers between runs (memory.json, on this PC only):

* routines - workflows you saved by name: "save this as study mode" ... later just "study mode"
* last     - the last workflow that ran, for "do that again"
* plans    - workflows the local AI made that you approved and that worked, so the same request
             next time is planned instantly instead of waiting for the AI
"""
from __future__ import annotations

import json
import re
import threading
from pathlib import Path

Step = tuple[str, dict]


def key(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def _steps_in(raw) -> list[Step]:
    return [(str(n), dict(a)) for n, a in raw or []]


class Memory:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.Lock()
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        self.data.setdefault("routines", {})
        self.data.setdefault("plans", {})
        self.data.setdefault("last", None)

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.data, indent=1), encoding="utf-8")
        except OSError as e:
            print(f"[memory] couldn't save: {e}")

    # ---- last workflow
    def remember_last(self, command: str, steps: list[Step]) -> None:
        with self.lock:
            self.data["last"] = {"command": command, "steps": [list(s) for s in steps]}
            self._save()

    def last(self) -> tuple[str, list[Step]] | None:
        d = self.data.get("last")
        return (d["command"], _steps_in(d["steps"])) if d else None

    # ---- routines
    def save_routine(self, name: str, command: str, steps: list[Step]) -> str:
        n = key(name)
        with self.lock:
            self.data["routines"][n] = {"command": command, "steps": [list(s) for s in steps]}
            self._save()
        return n

    def routine(self, name: str) -> tuple[str, list[Step]] | None:
        r = self.data["routines"].get(key(name))
        return (r["command"], _steps_in(r["steps"])) if r else None

    def routines(self) -> list[str]:
        return sorted(self.data["routines"])

    def delete_routine(self, name: str) -> bool:
        with self.lock:
            found = self.data["routines"].pop(key(name), None) is not None
            if found:
                self._save()
        return found

    # ---- approved AI plans
    def remember_plan(self, command: str, steps: list[Step]) -> None:
        with self.lock:
            self.data["plans"][key(command)] = [list(s) for s in steps]
            if len(self.data["plans"]) > 300:  # keep it small: drop the oldest
                for k in list(self.data["plans"])[:50]:
                    del self.data["plans"][k]
            self._save()

    def plan(self, command: str) -> list[Step] | None:
        p = self.data["plans"].get(key(command))
        return _steps_in(p) if p else None

    def forget_plan(self, command: str) -> None:
        with self.lock:
            if self.data["plans"].pop(key(command), None) is not None:
                self._save()
