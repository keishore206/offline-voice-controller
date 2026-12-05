"""What the coach says (natural callouts) + the recognizer grammar used for the demo."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import cards  # noqa: E402
import voice  # noqa: E402

GRAMMAR = os.path.join(HERE, "grammar_demo.txt")
DECK = ["archers", "arrows", "fireball", "giant", "knight", "mini pekka", "minions", "musketeer"]

# several natural ways to say each move (the bot rotates through them)
SAY = {
    "giant": ["giant right bridge", "drop the giant on the right bridge"],
    "mini pekka": ["mini pekka right bridge", "mini pekka to the right bridge"],
    "knight": ["knight right bridge", "knight in the middle"],
    "musketeer": ["musketeer behind the king", "musketeer right"],
    "archers": ["archers right", "archers in the center"],
    "minions": ["minions right bridge", "minions to the right bridge"],
    "fireball": ["fireball enemy right tower", "fireball the enemy right tower"],
    "arrows": ["arrows enemy right tower", "arrows enemy king"],
}
COMBOS = ["giant right bridge then musketeer right", "giant right bridge then archers right",
          "giant right bridge then minions right bridge"]


def all_lines():
    out = [l for v in SAY.values() for l in v] + COMBOS
    return list(dict.fromkeys(out))


def write_grammar(deck=None):
    phrases = cards.spoken_card_phrases(deck or DECK)
    with open(GRAMMAR, "w") as f:
        f.write("VERB\tdrop|play|put|place|deploy|send|use|throw\n")
        f.write("CARD\t" + "|".join(phrases) + "\n")
        f.write("PREP\tin the|on the|at the|to the|in|on|at|the|to\n")
        f.write("POS\t" + "|".join(voice.POS_PHRASES) + "\n")
        f.write("SPECIAL\tcancel|cancel that|same again|repeat|cycle\n")
    return GRAMMAR
