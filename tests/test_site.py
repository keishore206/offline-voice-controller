"""The GitHub Pages site (docs/) must run exactly this repo's code: the planner modules copied verbatim, the example
workflows produced by the current planner, and the Clash Royale demo in sync with games/clash-royale/web.
Rebuild with `python scripts/build_site.py` after changing any of them."""
import filecmp
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"

import sys  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
import build_site  # noqa: E402


@pytest.mark.parametrize("name", build_site.PY_MODULES)
def test_browser_runs_the_real_planner_modules(name):
    assert (DOCS / "py" / "voice_controller" / name).read_bytes() == (ROOT / "voice_controller" / name).read_bytes(), \
        f"docs/py/voice_controller/{name} is stale - run python scripts/build_site.py"


def test_example_workflows_match_the_current_planner():
    shown = json.loads((DOCS / "examples.json").read_text(encoding="utf-8"))
    assert [e["task"] for e in shown] == build_site.EXAMPLES
    for e in shown:
        assert e == build_site.plan_json(e["task"]), e["task"]
        assert e["understood"] and e["workflow"], f"example not understood: {e['task']}"


def test_clash_royale_demo_is_in_sync():
    src, dst = ROOT / "games" / "clash-royale" / "web", DOCS / "cr"
    for f in src.rglob("*"):
        if f.is_dir() or f.name in ("build.py", "make_font_css.py") or "__pycache__" in f.parts:
            continue
        copy = dst / f.relative_to(src)
        assert copy.exists() and filecmp.cmp(f, copy, shallow=False), f"docs/cr is stale: {f.relative_to(src)}"


def test_jekyll_is_off_so_init_py_is_served():
    assert (DOCS / ".nojekyll").exists()


def test_demo_page_accessibility_basics():
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in html
    assert html.count("<h1") == 1
    assert '<main id="main"' in html and "<header>" in html and "<footer>" in html
    assert 'class="skip" href="#task"' in html                       # skip link
    for field in ("task", "change"):                                   # every input has a label
        assert re.search(rf'<label[^>]*for="{field}"', html), field
    assert html.count('aria-live="polite"') >= 3                       # planner status, workflow, result status
    assert 'aria-pressed="false"' in html                             # mic button exposes its state
    assert "cr/theme.css" in html                                      # shared theme: WCAG AA contrast, focus ring, reduced motion


def test_agent_interface_is_documented():
    llms = (DOCS / "llms.txt").read_text(encoding="utf-8")
    html = (DOCS / "index.html").read_text(encoding="utf-8")
    assert "?task=" in llms and "VoiceController.plan" in llms
    assert "window.VoiceController" in html and 'Q.has("task")' in html
