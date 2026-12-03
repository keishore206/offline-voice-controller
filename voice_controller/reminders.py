"""Timers and reminders. They ring (spoken + a pop-up) while the assistant is running, and are saved
in reminders.json so they survive a restart; ones that came due while it was closed ring at start."""
from __future__ import annotations

import datetime as dt
import json
import threading
import time
import uuid
from pathlib import Path


class Reminders:
    def __init__(self, path: Path, on_fire):
        self.path = Path(path)
        self.on_fire = on_fire  # on_fire(item, missed: bool)
        self.lock = threading.Lock()
        self.items: list[dict] = []
        try:
            self.items = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.items = []
        self._thread: threading.Thread | None = None

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.items, indent=1), encoding="utf-8")
        except OSError:
            pass

    def add(self, when: dt.datetime, text: str, kind: str = "reminder") -> dict:
        item = {"id": uuid.uuid4().hex[:8], "when": when.isoformat(timespec="seconds"), "text": text, "kind": kind}
        with self.lock:
            self.items.append(item)
            self.items.sort(key=lambda r: r["when"])
            self._save()
        return item

    def pending(self) -> list[dict]:
        with self.lock:
            return list(self.items)

    def clear(self) -> int:
        with self.lock:
            n = len(self.items)
            self.items = []
            self._save()
        return n

    def due(self, now: dt.datetime | None = None) -> list[dict]:
        now = now or dt.datetime.now()
        with self.lock:
            ready = [r for r in self.items if dt.datetime.fromisoformat(r["when"]) <= now]
            if ready:
                self.items = [r for r in self.items if r not in ready]
                self._save()
        return ready

    def start(self) -> None:
        if self._thread:
            return

        def loop():
            first = True
            while True:
                now = dt.datetime.now()
                for r in self.due(now):
                    missed = first and now - dt.datetime.fromisoformat(r["when"]) > dt.timedelta(minutes=1)
                    try:
                        self.on_fire(r, missed)
                    except Exception as e:
                        print(f"[reminders] {e}")
                first = False
                time.sleep(1.0)

        self._thread = threading.Thread(target=loop, name="reminders", daemon=True)
        self._thread.start()


def popup(title: str, text: str) -> None:
    """A Windows message box on top of everything, without blocking the assistant."""
    def show():
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, text, title, 0x40 | 0x40000 | 0x1000)  # info|topmost|system
        except Exception:
            pass
    threading.Thread(target=show, daemon=True).start()
