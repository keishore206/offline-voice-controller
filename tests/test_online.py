"""Online + offline: web features only when allowed; app names spoken naturally."""
import pytest

from voice_controller import rules, workflow
from voice_controller.config import load_config
from voice_controller.tools import ToolBox, ToolError, clean_app_name

from test_pipeline import build, setup  # noqa: F401  (fixture)


@pytest.mark.parametrize("said, expected", [
    ("search google for best physics books", [("web_search", {"query": "best physics books", "site": "google"})]),
    ("play lofi music on youtube", [("play_youtube", {"query": "lofi music"})]),
    ("look up ohms law on wikipedia", [("web_search", {"query": "ohms law", "site": "wikipedia"})]),
    ("google weather in chennai", [("web_search", {"query": "weather in chennai", "site": "google"})]),
    ("open youtube", [("open_website", {"site": "youtube"})]),
    ("go to example.com", [("open_website", {"site": "example.com"})]),
    # still local, not web:
    ("open google chrome", [("open_app", {"name": "google chrome"})]),
    ("search for lab report", [("find_file", {"query": "lab report"})]),
    ("open word in my pc and then type hello", [("open_app", {"name": "word"}),
                                                ("type_text", {"text": "hello", "enter": False})]),
])
def test_rules(said, expected):
    assert rules.plan(said) == expected


def test_app_names_spoken_naturally():
    assert clean_app_name("word in my pc") == "word"
    assert clean_app_name("the calculator app on this computer") == "calculator"
    tb = ToolBox(load_config(), dry_run=True)
    tb._apps = {"vlc media player": "VLC.ID", "word": "Microsoft.Office.WINWORD.EXE.15"}
    assert tb.resolve_app("word in my pc")[1] == "winword"
    assert tb.resolve_app("microsoft word")[1] == "winword"
    assert tb.resolve_app("vlc") == ("vlc media player", "VLC.ID", True)


def test_offline_mode_refuses_web_but_says_why():
    cfg = load_config()
    cfg["network"]["mode"] = "offline"
    tb = ToolBox(cfg, dry_run=False)
    with pytest.raises(ToolError, match="offline mode"):
        tb.web_search("cats")
    with pytest.raises(ToolError, match="offline mode"):
        tb.open_website("youtube")


def test_online_web_search_opens_browser_url(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, speaker = build(cfg, ["yes"])
    history = agent.handle("search youtube for pendulum experiment")
    assert history[-1]["ok"]
    assert tb.log == ["open https://www.youtube.com/results?search_query=pendulum+experiment in the browser"]
    assert "needs internet" in workflow.describe_step("web_search", {"query": "x"})


def test_dry_run_is_announced(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, speaker = build(cfg, ["yes"])
    agent.handle("open my physics folder")
    assert any("Practice mode is on" in s for s in speaker.said)
    assert "nothing really happened" in speaker.said[-1]
