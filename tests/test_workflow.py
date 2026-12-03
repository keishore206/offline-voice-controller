"""The 'is this workflow correct?' step: description, yes / no / change, and nothing runs early."""
import pytest

from voice_controller import rules, workflow
from voice_controller.config import load_config
from voice_controller.workflow import apply_change, classify_reply

from test_pipeline import build, setup  # noqa: F401  (fixture)


CFG = load_config()


def test_describe_in_plain_english():
    steps = rules.plan("Open my Physics folder, find yesterday's lab report, copy the final table, "
                       "and paste it into a new message draft for Arjun")
    assert workflow.describe(steps) == [
        'Open your "physics" folder',
        'Find the file named like "lab report" (changed yesterday)',
        "Copy the final table from the file",
        "Write a new message draft to Arjun with what I copied (not sent)",
    ]
    said = workflow.spoken(workflow.describe(steps))
    assert said.startswith("First, open your physics folder.") and "Finally, write a new message" in said


@pytest.mark.parametrize("answer, verdict", [
    ("yes", "yes"), ("Yes, go ahead.", "yes"), ("okay do it", "yes"), ("yep", "yes"),
    ("no", "no"), ("No, cancel it", "no"), ("cancel", "no"), ("never mind", "no"), ("stop", "no"),
    ("", "none"), ("   ", "none"),
    ("change 3pm to 4pm", "change"), ("no, open notepad instead", "change"),
    ("yes but send it to priya", "change"),
])
def test_classify_reply(answer, verdict):
    assert classify_reply(answer, CFG)[0] == verdict


def test_change_text_is_extracted():
    assert classify_reply("no, open notepad instead", CFG) == ("change", "open notepad")
    assert classify_reply("Actually, change 3pm to 4pm", CFG) == ("change", "change 3pm to 4pm")


def test_apply_change_without_a_model():
    cmd = "write a message to arjun saying lab is moved to 3pm"
    assert apply_change(cmd, "change 3pm to 4pm") == "write a message to arjun saying lab is moved to 4pm"
    assert apply_change(cmd, "4pm not 3pm") == "write a message to arjun saying lab is moved to 4pm"
    assert apply_change(cmd, "to priya instead of arjun") == "write a message to priya saying lab is moved to 3pm"
    assert apply_change("find the lab report and copy the final table", "make it the second table") is None
    assert apply_change("copy the final table", "change final to second") == "copy the second table"


@pytest.mark.parametrize("said, expected", [
    ("I want to tell arjun that the lab got moved to 3pm",
     [("compose_message", {"to": "arjun", "body": "the lab got moved to 3pm"})]),
    ("tell priya that we should open the lab at 3",
     [("compose_message", {"to": "priya", "body": "we should open the lab at 3"})]),
    ("let arjun know the lab is cancelled",
     [("compose_message", {"to": "arjun", "body": "the lab is cancelled"})]),
    ("text arjun saying running late",
     [("compose_message", {"to": "arjun", "body": "running late"})]),
    ("send arjun a message saying hi", [("compose_message", {"to": "arjun", "body": "hi"}), ("send_message", {})]),
    ("can you please open notepad and tell arjun that hi",
     [("open_app", {"name": "notepad"}), ("compose_message", {"to": "arjun", "body": "hi"})]),
])
def test_simple_english_messages(said, expected):
    assert rules.plan(said) == expected


def test_recipient_change():
    steps = rules.plan("tell arjun that the lab got moved to 3pm")
    assert apply_change("I want to tell Arjun that the lab got moved to 3pm", "send it to priya", steps) == \
        "i want to tell priya that the lab got moved to 3pm"


def test_no_means_nothing_runs(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, speaker = build(cfg, ["no"])
    history = agent.handle("open my physics folder")
    assert listener.prompts == 1
    assert history == [{"tool": "-", "args": {}, "ok": False, "observation": "user declined"}]
    assert tb.log == [] and tb.ctx["last_folder"] is None
    assert any("cancelled" in s.lower() for s in speaker.said)


def test_silence_cancels(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, _ = build(cfg, [])
    agent.handle("open my physics folder")
    assert listener.prompts == 2  # asks once more, then gives up
    assert tb.ctx["last_folder"] is None


def test_spoken_change_replans_then_runs(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, speaker = build(cfg, ["change 3pm to 4pm", "yes"])
    history = agent.handle("write a message to arjun saying lab is moved to 3pm")
    assert listener.prompts == 2
    assert history[-1]["ok"] and history[-1]["tool"] == "compose_message"
    assert sum("Is this workflow correct?" in s for s in speaker.said) == 2  # asked again after the change
    assert history[-1]["args"] == {"to": "arjun", "body": "lab is moved to 4pm"}


def test_restated_task_replaces_plan(setup):  # noqa: F811
    cfg, physics = setup
    agent, tb, listener, _ = build(cfg, ["no, open my physics folder instead", "yes"])
    agent.handle("open notepad")
    assert tb.ctx["last_folder"] == str(physics)
    assert not any("notepad" in line for line in tb.log)


def test_confirmation_can_be_turned_off(setup):  # noqa: F811
    cfg, physics = setup
    cfg["agent"]["confirm_workflow"] = False
    agent, tb, listener, _ = build(cfg, [])
    agent.handle("open my physics folder")
    assert listener.prompts == 0 and tb.ctx["last_folder"] == str(physics)
