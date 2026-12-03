"""The voice talks in its own thread, alongside the work."""
import time

from voice_controller.tts import Speaker, split_sentences


def fake_speaker():
    sp = Speaker(enabled=True)  # no cfg: never loads a real voice
    sp.spoken = []

    def speak(text):  # 0.15 s per sentence; honours finish_sentence() / stop() like the real engines
        for s in split_sentences(text):
            if sp._stop.is_set() or sp._soft.is_set():
                break
            time.sleep(0.15)
            sp.spoken.append(s)
    sp._speak = speak
    return sp


def test_say_returns_at_once_and_work_continues():
    sp = fake_speaker()
    t = time.time()
    sp.say("One. Two. Three. Four.")
    assert time.time() - t < 0.05          # the task doesn't wait for the voice
    assert sp.speaking
    sp.wait_idle(5)
    assert sp.spoken == ["One.", "Two.", "Three.", "Four."] and not sp.speaking


def test_answering_early_finishes_the_sentence_then_moves_on():
    sp = fake_speaker()
    sp.say("Here is the workflow. First, open Paint. Is this workflow correct?")
    time.sleep(0.05)                       # mid-way through the first sentence
    sp.finish_sentence()                   # the user clicked Yes
    sp.say("Okay, starting now.")
    sp.wait_idle(5)
    assert sp.spoken == ["Here is the workflow.", "Okay, starting now."]  # no cut-off, rest skipped


def test_only_the_newest_step_announcement_is_spoken():
    sp = fake_speaker()
    sp.say("Okay, starting now.")
    for i in range(1, 5):                  # steps finish faster than they can be announced
        sp.say(f"Step {i}.", narration=True)
    sp.say("Done.")
    sp.wait_idle(5)
    assert sp.spoken == ["Okay, starting now.", "Step 4.", "Done."]


def test_stop_silences_everything():
    sp = fake_speaker()
    sp.say("A. B. C. D. E.")
    sp.say("More.")
    time.sleep(0.2)
    sp.stop()
    sp.wait_idle(5)
    assert "More." not in sp.spoken and len(sp.spoken) <= 2 and not sp.speaking
