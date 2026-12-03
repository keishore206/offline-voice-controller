"""End-to-end (dry-run): plan -> safety gate -> tools, on a real temp folder and .docx."""
import datetime as dt
import os
import socket

import pytest
from docx import Document

from voice_controller.agent import Agent
from voice_controller.config import load_config
from voice_controller.privacy import OfflineViolation, enforce_offline, is_local_host
from voice_controller.safety import Guard, is_affirmative
from voice_controller.tools import ToolBox


class FakeListener:
    name = "fake"

    def __init__(self, answers):
        self.answers = list(answers)
        self.prompts = 0

    def listen(self, prompt=""):
        self.prompts += 1
        return self.answers.pop(0) if self.answers else ""


class QuietSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


class FakeScreen:
    def active_window_title(self):
        return "Lab Report - Message (HTML)"


def make_docx(path, tables):
    doc = Document()
    for rows in tables:
        t = doc.add_table(rows=len(rows), cols=len(rows[0]))
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                t.cell(r, c).text = v
    doc.save(str(path))


def age(path, days):
    t = (dt.datetime.now() - dt.timedelta(days=days)).timestamp()
    os.utime(path, (t, t))


@pytest.fixture
def setup(tmp_path):
    docs = tmp_path / "Documents"
    physics = docs / "Physics"
    physics.mkdir(parents=True)
    make_docx(physics / "Lab Report Pendulum.docx", [[["L", "t"], ["1", "2"]], [["L", "g"], ["1.00", "9.80"]]])
    make_docx(physics / "Lab Report Optics.docx", [[["x"], ["old"]]])
    age(physics / "Lab Report Pendulum.docx", 1)
    age(physics / "Lab Report Optics.docx", 5)
    contacts = tmp_path / "contacts.json"
    contacts.write_text('{"Arjun": {"email": "arjun@example.com", "aliases": ["are june"]}}')
    cfg = load_config(tmp_path / "missing.toml")
    cfg["search"]["roots"] = [str(docs)]
    cfg["messaging"]["contacts_file"] = str(contacts)
    cfg["messaging"]["drafts_dir"] = str(tmp_path / "drafts")
    cfg["llm"]["enabled"] = False
    return cfg, physics


def build(cfg, answers):
    speaker, listener = QuietSpeaker(), FakeListener(answers)
    tb = ToolBox(cfg, screen=FakeScreen(), speaker=speaker, dry_run=True)
    guard = Guard(cfg, listener, speaker, window_title=FakeScreen().active_window_title)
    return Agent(cfg, tb, guard, speaker), tb, listener, speaker


def test_student_scenario(setup):
    cfg, physics = setup
    agent, tb, listener, speaker = build(cfg, ["yes"])
    history = agent.handle("Open my Physics folder, find yesterday's lab report, "
                           "copy the final table, and paste it into a new message draft for Are June")
    assert [h["ok"] for h in history] == [True, True, True, True], history
    assert tb.ctx["last_folder"] == str(physics)
    assert tb.ctx["last_file"].endswith("Lab Report Pendulum.docx")
    assert "9.80" in tb.ctx["clipboard"] and "old" not in tb.ctx["clipboard"]
    assert tb.ctx["draft"]["email"] == "arjun@example.com"
    assert listener.prompts == 1  # only "is this workflow correct?" - drafting is not sensitive
    assert any("Is this workflow correct?" in s for s in speaker.said)


def test_send_requires_spoken_yes(setup):
    cfg, _ = setup
    agent, tb, listener, speaker = build(cfg, ["yes", "no, wait"])
    history = agent.handle("write a message to arjun saying lab is moved to 3pm then send it")
    assert listener.prompts == 2  # workflow OK, then the separate send confirmation
    assert history[-1]["observation"] == "user declined"
    assert not any("press ctrl+enter" in line for line in tb.log)

    agent, tb, listener, _ = build(cfg, ["yes", "yes, go ahead"])
    history = agent.handle("write a message to arjun saying lab is moved to 3pm then send it")
    assert history[-1]["tool"] == "send_message" and history[-1]["ok"]
    assert any("press ctrl+enter" in line for line in tb.log)


def test_risky_click_and_enter_in_chat_are_gated(setup):
    cfg, _ = setup
    agent, tb, listener, _ = build(cfg, ["yes", "cancel"])
    agent.handle("click the delete button")
    assert listener.prompts == 2
    agent, tb, listener, _ = build(cfg, ["yes", "no"])
    agent.handle("type see you soon and press enter")
    assert listener.prompts == 2  # active window is a message window


def test_affirmative_parsing():
    cfg = load_config()
    assert is_affirmative("Yes, go ahead", cfg)
    assert is_affirmative("okay do it", cfg)
    assert not is_affirmative("no", cfg)
    assert not is_affirmative("yes... no wait", cfg)
    assert not is_affirmative("now what", cfg)  # 'now' is not 'no', but not a yes either
    assert not is_affirmative("", cfg)


def test_offline_guard_blocks_external_but_allows_loopback():
    enforce_offline()
    assert is_local_host("127.0.0.1") and is_local_host("localhost") and is_local_host("::1")
    s = socket.socket()
    with pytest.raises(OfflineViolation):
        s.connect(("8.8.8.8", 53))
    s.close()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    c = socket.socket()
    c.connect(srv.getsockname())  # loopback still works (Ollama)
    c.close()
    srv.close()
