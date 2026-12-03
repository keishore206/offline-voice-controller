"""Create the demo scenario: a Physics folder with yesterday's lab report.

    python scripts/make_demo_data.py                 # into ./demo_data/Documents/Physics
    python scripts/make_demo_data.py --root ~/Documents
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
from pathlib import Path

from docx import Document

ROOT = Path(__file__).resolve().parent.parent


def set_mtime(path: Path, days_ago: int) -> None:
    t = (dt.datetime.now() - dt.timedelta(days=days_ago)).replace(hour=17, minute=30).timestamp()
    os.utime(path, (t, t))


def lab_report(path: Path, title: str, tables: list[list[list[str]]]) -> None:
    doc = Document()
    doc.add_heading(title, 1)
    doc.add_paragraph("Aim: determine g using a simple pendulum by timing 10 oscillations per length.")
    for i, rows in enumerate(tables, 1):
        doc.add_heading(f"Table {i}", 2)
        t = doc.add_table(rows=len(rows), cols=len(rows[0]))
        t.style = "Table Grid"
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                t.cell(r, c).text = val
    doc.add_paragraph("Conclusion: measured g agrees with 9.81 m/s^2 within experimental error.")
    doc.save(str(path))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(ROOT / "demo_data" / "Documents"))
    root = Path(os.path.expanduser(ap.parse_args().root))
    physics = root / "Physics"
    physics.mkdir(parents=True, exist_ok=True)
    (root / "Chemistry").mkdir(exist_ok=True)

    raw = [["Length (m)", "Time for 10 oscillations (s)"],
           ["0.20", "8.98"], ["0.40", "12.69"], ["0.60", "15.55"], ["0.80", "17.95"], ["1.00", "20.07"]]
    final = [["Length L (m)", "Period T (s)", "T^2 (s^2)", "g (m/s^2)"],
             ["0.20", "0.898", "0.806", "9.79"], ["0.40", "1.269", "1.610", "9.81"],
             ["0.60", "1.555", "2.418", "9.80"], ["0.80", "1.795", "3.222", "9.80"],
             ["1.00", "2.007", "4.028", "9.80"], ["Mean", "", "", "9.80"]]

    files = [
        (physics / "Lab Report - Simple Pendulum.docx", 1, "Lab Report: Simple Pendulum", [raw, final]),
        (physics / "Lab Report - Ohms Law.docx", 6, "Lab Report: Ohm's Law",
         [[["V (V)", "I (A)"], ["1.0", "0.10"], ["2.0", "0.20"]]]),
        (root / "Chemistry" / "Lab Report - Titration.docx", 1, "Lab Report: Titration",
         [[["Trial", "Volume (ml)"], ["1", "24.1"], ["2", "24.3"]]]),
    ]
    for path, age, title, tables in files:
        lab_report(path, title, tables)
        set_mtime(path, age)
        print(f"  {path}  (modified {age} day(s) ago)")
    notes = physics / "Revision notes.txt"
    notes.write_text("Pendulum: T = 2*pi*sqrt(L/g)\n", encoding="utf-8")
    set_mtime(notes, 1)
    print(f"\nDemo data ready in {root}. It is already in the search roots in config.toml.")


if __name__ == "__main__":
    main()
