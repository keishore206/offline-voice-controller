"""Build the GitHub Pages site in docs/ from the real code, so the live demo can never drift from the repo.

  docs/py/voice_controller/*.py   the planner modules the browser runs with Pyodide (copied verbatim)
  docs/examples.json              workflows for the example tasks, computed by the same planner (used if
                                  WebAssembly can't load, and checked by tests/test_site.py)
  docs/cr/                        the Clash Royale voice-to-action web demo (copy of games/clash-royale/web)

  python scripts/build_site.py
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
sys.path.insert(0, str(ROOT))

from voice_controller import rules, workflow  # noqa: E402

# the modules the planner needs in the browser (tools.py is replaced there by a tiny stub: it drives the real PC)
PY_MODULES = ["__init__.py", "rules.py", "workflow.py", "safety.py", "config.py"]
EXAMPLES = [
    "tell arjun that the lab got moved to 3pm",
    "open my physics folder and find yesterday's lab report",
    "remind me in 10 minutes to drink water",
    "open paint and draw a house",
    "search google for best physics books",
    "play a song",
    "turn the volume up",
    "take a screenshot",
    "open notepad and type hello world",
    "set a timer for 5 minutes",
]


def plan_json(task: str) -> dict:
    steps = rules.plan(task)
    return {"task": task, "steps": [{"tool": n, "args": a} for n, a in steps or []],
            "workflow": workflow.describe(steps) if steps else [], "understood": bool(steps)}


def main() -> None:
    dst = DOCS / "py" / "voice_controller"
    dst.mkdir(parents=True, exist_ok=True)
    for name in PY_MODULES:
        shutil.copyfile(ROOT / "voice_controller" / name, dst / name)
    (DOCS / "examples.json").write_text(json.dumps([plan_json(t) for t in EXAMPLES], indent=1, ensure_ascii=False) + "\n",
                                        encoding="utf-8")
    cr_src, cr_dst = ROOT / "games" / "clash-royale" / "web", DOCS / "cr"
    if cr_dst.exists():
        shutil.rmtree(cr_dst)
    shutil.copytree(cr_src, cr_dst, ignore=shutil.ignore_patterns("build.py", "__pycache__", "make_font_css.py"))
    (DOCS / ".nojekyll").write_text("", encoding="utf-8")       # serve __init__.py (Jekyll would hide it)
    print("docs/ built:", ", ".join(PY_MODULES), "+ examples.json + cr/")


if __name__ == "__main__":
    main()
