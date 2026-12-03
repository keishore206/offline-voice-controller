from voice_controller import rules

SCENARIO = [
    ("open_folder", {"name": "physics"}),
    ("find_file", {"query": "lab report", "modified": "yesterday"}),
    ("copy_table", {"which": "final"}),
    ("compose_message", {"to": "arjun", "body": "clipboard"}),
]


def test_scenario_with_punctuation():
    cmd = ("Open my Physics folder, find yesterday's lab report, copy the final table, "
           "and paste it into a new message draft for Arjun.")
    assert rules.plan(cmd) == SCENARIO


def test_scenario_raw_speech_without_punctuation():
    cmd = ("open my physics folder find yesterdays lab report copy the final table "
           "and paste it into a new message draft for arjun")
    assert rules.plan(cmd) == SCENARIO


def test_send_message_with_body_keeps_payload_intact():
    assert rules.plan("send an email to priya saying I will open the lab and find the keys") == [
        ("compose_message", {"to": "priya", "body": "i will open the lab and find the keys"}),
        ("send_message", {}),
    ]


def test_ui_commands():
    assert rules.plan("open notepad then type hello world and press enter") == [
        ("open_app", {"name": "notepad"}),
        ("type_text", {"text": "hello world", "enter": True}),
    ]
    assert rules.plan("press control plus s") == [("press_keys", {"keys": "control+s"})]
    assert rules.plan("double click on the Reports folder") is not None
    assert rules.plan("what's on my screen") == [("read_screen", {})]
    assert rules.plan("scroll down 3") == [("scroll", {"direction": "down", "amount": 3})]


def test_find_in_folder_and_latest():
    assert rules.plan("find the latest invoice in my downloads folder") == [
        ("find_file", {"query": "invoice", "modified": "latest", "folder": "downloads"})]


def test_open_a_document_is_a_file_not_an_app():
    assert rules.plan("open ohms law report, open it") == [
        ("find_file", {"query": "ohms law report"}), ("open_file", {"path": "last"}),
        ("open_file", {"path": "last"})]
    assert rules.plan("pull up yesterday's chem notes") == [
        ("find_file", {"query": "chem notes", "modified": "yesterday"}), ("open_file", {"path": "last"})]
    assert rules.plan("open notepad") == [("open_app", {"name": "notepad"})]


def test_unknown_goes_to_llm():
    assert rules.plan("summarise the article I was reading and remind me tomorrow") is None
    assert rules.plan("open chrome and book the cheapest flight") is None
