"""Voice-to-action for Clash Royale (games/clash-royale): the spoken-command parser shared by the desktop app,
the Android app (Java port) and the web demo (JavaScript port). Same 21 cases as the web agent self-test."""
import importlib.util
import sys
from pathlib import Path

import pytest

pytest.importorskip("rapidfuzz")
CR = Path(__file__).resolve().parent.parent / "games" / "clash-royale"
sys.path.insert(0, str(CR))
_spec = importlib.util.spec_from_file_location("cr_parser", CR / "parser.py")
P = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(P)

DECK = ["giant", "musketeer", "archers", "knight", "mini pekka", "fireball", "arrows", "minions"]
CASES = [
    ("giant right bridge", ["giant @ right bridge"]),
    ("musketeer behind the king", ["musketeer @ behind king"]),
    ("fireball on the enemy center tower", ["fireball @ enemy king"]),
    ("fireball enemy centre", ["fireball @ enemy king"]),
    ("arrows to enemy middle", ["arrows @ enemy king"]),
    ("fireball their left tower", ["fireball @ enemy left tower"]),
    ("arrows on enemy right", ["arrows @ enemy right tower"]),
    ("arrows the opponent", ["arrows @ enemy king"]),
    ("knight left", ["knight @ left"]),
    ("mini pekka right bridge", ["mini pekka @ right bridge"]),
    ("archers in the middle", ["archers @ middle"]),
    ("drop the mini p.e.k.k.a at the left bridge", ["mini pekka @ left bridge"]),
    ("minions left bridge then fireball the enemy king", ["minions @ left bridge", "fireball @ enemy king"]),
    ("knight left then right bridge", ["knight @ left", "knight @ right bridge"]),
    ("card two behind the king", ["card 2 @ behind king"]),
    ("fireball my centre tower", ["fireball @ front king"]),
    ("giant enemy", ["giant @ enemy middle"]),
    ("musketeer back right", ["musketeer @ back right"]),
    ("cancel", ["cancel"]),
    ("same again", ["repeat"]),
    ("hog rider left bridge", []),
]


def short(acts):
    out = []
    for a in acts:
        if a["kind"] != "play":
            out.append(a["kind"])
        else:
            name = a["card"] if a.get("card") else f"card {a['slot'] + 1}"
            out.append(f"{name} @ {a['pos']}")
    return out


@pytest.mark.parametrize("said,expected", CASES)
def test_spoken_command_becomes_the_right_action(said, expected):
    assert short(P.parse(said, DECK)) == expected


def test_complete_command_needs_a_place():
    assert P.is_complete("giant right bridge", DECK)
    assert not P.is_complete("giant", DECK)
    # strict mode keeps listening after a word that only qualifies a place ("arrows to the enemy ...")
    assert not P.is_complete("arrows to the enemy", DECK, strict=True)
