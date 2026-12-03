"""YouTube play, 'yt' / typo handling, app-window matching, Kokoro voice names and fallbacks."""
import pytest

from voice_controller import rules, workflow
from voice_controller.config import load_config
from voice_controller.tools import ToolBox, youtube_video_name
from voice_controller.tts import Speaker, sort_voices, split_sentences, voice_label

from test_pipeline import build, setup  # noqa: F401  (fixture)


@pytest.mark.parametrize("said, expected", [
    ("openn yt and play a song", [("play_youtube", {"query": "popular songs"})]),
    ("open youtube and play shape of you", [("play_youtube", {"query": "shape of you"})]),
    ("play a song by arijit singh", [("play_youtube", {"query": "arijit singh songs"})]),
    ("plaay some music", [("play_youtube", {"query": "popular songs"})]),
    ("watch cat videos", [("play_youtube", {"query": "cat videos"})]),
    ("open youtube and search lofi music", [("web_search", {"query": "lofi music", "site": "youtube"})]),
    ("open google and search best physics books", [("web_search", {"query": "best physics books",
                                                                   "site": "google"})]),
    ("open chrome", [("open_app", {"name": "chrome"})]),
])
def test_plans(said, expected):
    assert rules.plan(said) == expected


def test_video_name_from_title():
    assert youtube_video_name("(3) Shape of You - YouTube - Personal - Microsoft​ Edge") == "Shape of You"
    assert youtube_video_name("YouTube - Personal - Microsoft​ Edge") == ""
    assert youtube_video_name("New Tab - Google Chrome") == ""


def test_expected_program_file():
    assert ToolBox._expected_exe("chrome") == "chrome.exe"
    assert ToolBox._expected_exe("winword") == "winword.exe"
    assert ToolBox._expected_exe("{6D809377}\\VideoLAN\\VLC\\vlc.exe") == "vlc.exe"
    assert ToolBox._expected_exe("ms-settings:") == ""
    assert ToolBox._expected_exe("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App") == ""


def test_voice_names_female_first():
    assert voice_label("af_heart") == "Heart - US female"
    assert voice_label("bm_george") == "George - UK male"
    assert voice_label("hf_alpha") == "Alpha - Indian female"
    assert voice_label("windows-zira") == "Windows Zira - female"
    ordered = sort_voices(["am_adam", "zf_xiaobei", "bf_emma", "af_heart", "hf_alpha"])
    assert ordered[:3] == ["af_heart", "bf_emma", "hf_alpha"] and ordered[-1] == "zf_xiaobei"


def test_kokoro_never_gets_a_piece_without_words():
    assert split_sentences("Done. - ... ? Okay.") == ["Done.", "Okay."]


def test_one_bad_sentence_does_not_lose_the_kokoro_voice():
    sp = Speaker(enabled=True, cfg=load_config())
    sp._kokoro_tried = True

    class Broken:
        voice = "af_heart"
        voices = ["af_heart"]

        def speak(self, text, stop):
            raise ValueError("Nothing to synthesize")
    sp.kokoro, sp.engine = Broken(), "kokoro"
    sp._say_sapi = lambda text: True  # don't actually talk in tests
    sp.say("-")
    sp.wait_idle(5)  # the voice runs in its own thread
    assert sp.engine == "kokoro" and sp.enabled  # still Kokoro for the next sentence
    assert sp.sapi_voice == "zira"               # the one-off fallback is the female Windows voice


def test_failed_step_asks_before_improvising(setup):  # noqa: F811
    cfg, _ = setup
    agent, tb, listener, speaker = build(cfg, ["yes", "no"])

    class FakeLLM:
        def available(self):
            return True

        def next_step(self, *a):
            raise AssertionError("must not improvise without permission")
    cfg["llm"]["enabled"] = True
    agent.llm = FakeLLM()
    history = agent.handle("draw a dog")  # 'dog' can't be drawn -> step fails
    assert listener.prompts == 2
    assert any("try another way" in s for s in speaker.said)
    assert not history[-1]["ok"]
    assert workflow.describe_step("play_youtube", {"query": "shape of you"}).startswith('Play "shape of you"')
