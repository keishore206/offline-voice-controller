"""Media/system controls, files, WhatsApp, documents, timers, YouTube channels, routines, languages."""
import datetime as dt

import pytest

from voice_controller import rules, workflow
from voice_controller.agent import Agent
from voice_controller.memory import Memory
from voice_controller.tools import _file_title, parse_when

from test_pipeline import FakeListener, FakeScreen, QuietSpeaker, setup  # noqa: F401
from voice_controller.safety import Guard
from voice_controller.tools import ToolBox


@pytest.mark.parametrize("said, expected", [
    ("pause the song", [("media", {"action": "pause"})]),
    ("next song", [("media", {"action": "next"})]),
    ("resume", [("media", {"action": "play"})]),
    ("turn the volume down by 20", [("system", {"action": "volume_down", "value": "20"})]),
    ("set volume to 40", [("system", {"action": "set_volume", "value": "40"})]),
    ("put the volume at half", [("system", {"action": "set_volume", "value": "50"})]),
    ("Volume Kamkaro", [("system", {"action": "volume_down", "value": "10"})]),  # Hindi, untranslated
    ("mute", [("system", {"action": "mute"})]),
    ("dim the screen", [("system", {"action": "brightness_down", "value": "20"})]),
    ("brightness 60", [("system", {"action": "set_brightness", "value": "60"})]),
    ("take a screenshot", [("system", {"action": "screenshot"})]),
    ("lock my pc", [("system", {"action": "lock"})]),
    ("what time is it", [("system", {"action": "time"})]),
    ("shut down my pc", [("power", {"action": "shutdown"})]),
    ("find yesterday's lab report and move it to desktop",
     [("find_file", {"query": "lab report", "modified": "yesterday"}), ("move_file", {"folder": "desktop"})]),
    ("rename it to final report", [("rename_file", {"new_name": "final report"})]),
    ("zip it", [("zip_file", {"path": "last"})]),
    ("delete it", [("delete_file", {})]),
    ("send a whatsapp to priya saying call me",
     [("whatsapp_message", {"to": "priya", "text": "call me"}), ("send_message", {})]),
    ("message arjun on whatsapp saying hi", [("whatsapp_message", {"to": "arjun", "text": "hi"})]),
    ("open word and write a letter to my principal asking to open the lab",
     [("open_app", {"name": "word"}), ("write_document", {"topic": "letter to my principal asking to open the lab"})]),
    ("create a timetable for my exams", [("make_spreadsheet", {"topic": "timetable for my exams"})]),
    ("start a 10 minute timer for tea", [("set_timer", {"minutes": 10.0, "label": "tea"})]),
    ("remind me to call amma at 6pm", [("set_reminder", {"text": "call amma", "at": "at 6pm"})]),
    ("subscribe to mr beast", [("youtube_channel", {"name": "mr beast"}), ("web_click", {"text": "Subscribe"})]),
    ("open youtube and click on shorts", [("open_website", {"site": "youtube"}), ("web_click", {"text": "shorts"})]),
    ("open google and type cats in the search box",
     [("open_website", {"site": "google"}), ("web_type", {"text": "cats", "field": "search", "enter": True})]),
    ("play a song stonkzz", [("play_youtube", {"query": "stonkzz"})]),
    ("Open YouTube and sing a song.", [("play_youtube", {"query": "popular songs"})]),  # translated Hindi
    ("Open the paint and make a house.", [("open_app", {"name": "paint"}), ("draw", {"shape": "house"})]),
    ("find the titration report and mail the second table to priya",
     [("find_file", {"query": "titration report"}), ("copy_table", {"which": "second"}),
      ("compose_message", {"to": "priya", "body": "clipboard"})]),
])
def test_plans(said, expected):
    assert rules.plan(said) == expected


def test_typo_fixer_keeps_new_words():
    assert rules.fix_typos("pause the song") == "pause the song"
    assert rules.fix_typos("hello world tiger") == "hello world tiger"


def test_parse_when():
    now = dt.datetime(2026, 12, 3, 14, 0)
    assert parse_when("at 5pm", now) == dt.datetime(2026, 12, 3, 17, 0)
    assert parse_when("5", now) == dt.datetime(2026, 12, 3, 17, 0)          # 5 at 2 pm = 5 pm
    assert parse_when("9am", now) == dt.datetime(2026, 12, 4, 9, 0)         # already past: tomorrow
    assert parse_when("tomorrow at 7:30 am", now) == dt.datetime(2026, 12, 4, 7, 30)
    assert parse_when("in 20 minutes", now) == now + dt.timedelta(minutes=20)
    assert parse_when("in an hour", now) == now + dt.timedelta(hours=1)
    assert parse_when("noon", now) == dt.datetime(2026, 12, 4, 12, 0)
    assert parse_when("whenever", now) is None


def test_file_titles():
    assert _file_title("a leave letter to my class teacher for 2 days because of fever", "Doc") == \
        "Leave letter to my class teacher for 2"
    assert _file_title("", "Doc") == "Doc"


def test_descriptions_cover_new_tools():
    for name, args in [("media", {"action": "next"}), ("system", {"action": "set_volume", "value": "40"}),
                       ("power", {"action": "shutdown"}), ("move_file", {"folder": "desktop"}),
                       ("whatsapp_message", {"to": "arjun", "text": "hi"}), ("set_timer", {"minutes": 0.5}),
                       ("youtube_channel", {"name": "mr beast"}), ("web_click", {"text": "Subscribe"})]:
        text = workflow.describe_step(name, args)
        assert not text.startswith(name.replace("_", " ").capitalize()), text  # a real sentence, not a fallback
    assert workflow.describe_step("set_timer", {"minutes": 0.5}) == "Set a timer for 30 seconds"
    assert "(" not in workflow.spoken(["Search Google for \"x\" in your browser (needs internet)"])


def test_shutdown_and_delete_need_a_spoken_yes(setup):  # noqa: F811
    cfg, _ = setup
    speaker, listener = QuietSpeaker(), FakeListener(["yes", "no"])
    tb = ToolBox(cfg, screen=FakeScreen(), speaker=speaker, dry_run=True)
    agent = Agent(cfg, tb, Guard(cfg, listener, speaker), speaker)
    history = agent.handle("shut down my pc")
    assert listener.prompts == 2 and history[-1]["observation"] == "user declined"
    assert not any("power" in line for line in tb.log)


def test_routines_and_again(setup, tmp_path):  # noqa: F811
    cfg, _ = setup
    mem = Memory(tmp_path / "memory.json")
    speaker, listener = QuietSpeaker(), FakeListener(["yes", "yes", "yes"])
    tb = ToolBox(cfg, screen=FakeScreen(), speaker=speaker, dry_run=False)  # 'time' touches nothing
    agent = Agent(cfg, tb, Guard(cfg, listener, speaker), speaker, memory=mem)
    agent.handle("what time is it")
    assert mem.last()[1] == [("system", {"action": "time"})]
    agent.handle("save this as time check")
    assert mem.routines() == ["time check"]
    assert agent.plan("time check") == ([("system", {"action": "time"})], "your routine 'time check'")
    assert agent.plan("run time check")[0] == [("system", {"action": "time"})]
    assert agent.plan("do that again")[0] == [("system", {"action": "time"})]
    agent.handle("forget time check")
    assert mem.routines() == []
    mem.remember_plan("make it quieter please", [("system", {"action": "volume_down", "value": "10"})])
    assert agent.plan("Make it quieter, please!")[1].startswith("remembered plan")
