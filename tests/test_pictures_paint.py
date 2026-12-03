"""Google Images download, drawing in Paint, typo-tolerant commands, Kokoro sentence splitting."""
import pytest

from voice_controller import rules, workflow
from voice_controller.agent import Agent
from voice_controller.tools import SHAPES, shape_key
from voice_controller.tts import split_sentences

from test_pipeline import build, setup  # noqa: F401  (fixture)

CAR = [("web_search", {"query": "car", "site": "images"}), ("download_image", {"query": "car", "which": 1})]


@pytest.mark.parametrize("said, expected", [
    # the user's own typed sentence, typos included
    ("open google and go to car images and seclecct the image then dowanloat it and save in my downloade", CAR),
    ("open google and type car images and the download it", CAR),
    ("download a car image", CAR),
    ("search google for tiger images and download the third one",
     [("web_search", {"query": "tiger", "site": "images"}), ("download_image", {"query": "tiger", "which": 3})]),
    ("go to bike pictures, choose the 2nd one and download it",
     [("web_search", {"query": "bike", "site": "images"}), ("download_image", {"query": "bike", "which": 2})]),
    ("download the second picture of a red sports car from google",
     [("web_search", {"query": "red sports car", "site": "images"}),
      ("download_image", {"query": "red sports car", "which": 2})]),
    ("open paint and draw a house", [("open_app", {"name": "paint"}), ("draw", {"shape": "house"})]),
    ("draw a car", [("open_app", {"name": "paint"}), ("draw", {"shape": "car"})]),
    ("open google and type best physics books", [("web_search", {"query": "best physics books", "site": "google"})]),
    ("open notepad and type hello world and press enter",
     [("open_app", {"name": "notepad"}), ("type_text", {"text": "hello world", "enter": True})]),
    # these must stay local
    ("find my vacation photos", [("find_file", {"query": "vacation photos"})]),
    ("open notepad then type car images", [("open_app", {"name": "notepad"}),
                                           ("type_text", {"text": "car images", "enter": False})]),
    ("go to my downloads folder", [("open_folder", {"name": "downloads"})]),
])
def test_plans(said, expected):
    assert rules.plan(said) == expected


def test_typo_fix_leaves_real_words_alone():
    assert rules.fix_typos("seclecct dowanloat downloade") == "select download download"
    assert rules.fix_typos("selected opens images message") == "selected opens images message"


def test_typing_an_action_is_rejected():
    assert Agent._tidy([("open_app", {"name": "paint"}), ("type_text", {"text": "draw a house"})]) is None
    assert Agent._tidy([("type_text", {"text": "hello"})]) == [("type_text", {"text": "hello"})]


def test_shapes():
    assert shape_key("a big house") == "house" and shape_key("smiley face") == "smiley"
    assert shape_key("stick man") == "person"
    for strokes in SHAPES.values():
        for stroke in strokes:
            assert all(-0.01 <= x <= 1.01 and -0.01 <= y <= 1.01 for x, y in stroke)


def test_descriptions():
    assert workflow.describe_step("download_image", {"query": "car", "which": 2}).startswith(
        'Select the second picture of "car" and save it in your Downloads folder')
    assert workflow.describe_step("web_search", {"query": "car", "site": "images"}).startswith(
        'Search Google Images for "car"')
    assert workflow.describe_step("draw", {"shape": "house"}) == "Draw a house in Paint with the mouse"


def test_dry_run_download_and_draw(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, _ = build(cfg, ["yes"])
    history = agent.handle("download the second car image")
    assert [h["ok"] for h in history] == [True, True]
    assert tb.log[-1].startswith("Google Images 'car': select picture 2, save it as")
    agent, tb, listener, _ = build(cfg, ["yes"])
    history = agent.handle("draw a dog")
    assert not history[-1]["ok"] and "I can draw" in history[-1]["observation"]


def test_kokoro_speaks_sentence_by_sentence():
    assert split_sentences("Here is the workflow, 2 steps. First, open Paint. Is this correct?") == \
        ["Here is the workflow, 2 steps.", "First, open Paint.", "Is this correct?"]
