"""Natural callout -> list of actions.  'Drop Valkyrie in the middle, then Fireball the right bridge'"""
import re

from rapidfuzz import fuzz, process

import cards

SPLIT = re.compile(r"\b(?:then|and then|and|after that|also|next)\b|[,;.]")
FILLER = {"drop", "play", "put", "place", "deploy", "send", "use", "cast", "throw", "in", "the",
          "on", "at", "to", "a", "of", "it", "please", "now", "go", "my", "our"}
ENEMY_WORDS = {"enemy", "enemies", "enemys", "their", "theirs", "opponent", "opponents", "opposite", "his",
               "them", "rival", "attack"}                # "on their side / attack them"
OWN_WORDS = {"my", "our", "own", "mine"}
CENTRE_WORDS = {"middle", "center", "centre", "mid", "central", "main"}
MODIFIER_WORDS = ENEMY_WORDS | OWN_WORDS                   # only qualify a place: "arrows to the enemy ..." is not finished
POS_WORDS = {"left", "right", "bridge", "middle", "center", "centre", "mid", "central", "main", "king", "tower",
             "towers", "behind", "back", "front", "lane", "enemy", "enemies", "enemys", "their", "theirs", "opponent",
             "opponents", "opposite", "them", "rival", "attack", "own", "mine"}
SPECIAL_WORDS = {"cancel", "stop", "clear", "again", "same", "repeat", "cycle"}


def normalize(text):
    text = text.lower().replace("-", " ").replace("p.e.k.k.a", "pekka")
    return re.sub(r"[^a-z ,;.]", " ", text)


def find_card(seg, deck):
    allowed = set(deck) if deck else None
    phrases = [(p, c) for p, c in cards.all_phrases() if allowed is None or c in allowed]
    for p, c in phrases:                         # exact phrase, longest first
        if re.search(rf"\b{re.escape(p)}\b", seg):
            return c, p
    words = [w for w in seg.split() if w not in FILLER and w not in POS_WORDS]
    if not words:
        return None, None
    cand = {p: c for p, c in phrases if len(p) >= 4}
    best = process.extractOne(" ".join(words), list(cand), scorer=fuzz.partial_ratio)
    if best and best[1] >= 80:
        return cand[best[0]], best[0]
    return None, None


def find_position(seg, card):
    """Where to play. "enemy / their / opponent / attack" means their side of the arena:
    spell + enemy (+ centre / middle) -> enemy king tower ("fireball enemy centre", "arrows to the enemy");
    spell + enemy + left / right -> that enemy princess tower; "centre tower" / "main tower" -> the king tower;
    troop + enemy -> as far forward as a troop may go (the bridge)."""
    w = set(seg.split())
    spell = card is not None and cards.can_go_anywhere(card)
    own = bool(w & OWN_WORDS)
    enemy = not own and bool(w & ENEMY_WORDS)
    centre = bool(w & CENTRE_WORDS)
    tower = bool(w & {"tower", "towers"})
    side = "left" if "left" in w else "right" if "right" in w else None
    attack = enemy or (spell and not own)

    if "bridge" in w:
        return f"{side or 'left'} bridge"
    if w & {"behind", "back"}:
        if "king" in w:
            return "behind king"
        if tower and side:
            return f"behind {side} tower"
        return f"back {side}" if side else "behind king"
    if "king" in w or (tower and side is None and centre):     # the centre tower is the king tower
        return "enemy king" if attack else "front king"
    if tower:
        side = side or "left"
        return f"enemy {side} tower" if attack else f"{side} tower"
    if side:
        if not enemy:
            return side
        return f"enemy {side} tower" if spell else f"enemy {side}"
    if enemy:
        return "enemy king" if spell else "enemy middle"
    return "middle"


def is_complete(text, deck=None, strict=False):
    """A full command: a play with a place word (or cancel / repeat / cycle). strict: also not ending on a word that
    only qualifies a place ("arrows to the enemy" -> keep listening for "middle")."""
    acts = parse(text, deck)
    if not acts:
        return False
    if acts[-1]["kind"] != "play":
        return True
    ws = re.split(r"[\s,;.]+", normalize(text).strip())
    if strict and ws and (ws[-1] in MODIFIER_WORDS or ws[-1] in FILLER):
        return False
    return any(x in POS_WORDS for x in ws)


def parse(text, deck=None):
    """Returns list of dicts: {'kind':'play','card':..,'pos':..} | {'kind':'cancel'|'repeat'|'cycle'}"""
    text = normalize(text)
    actions = []
    for seg in SPLIT.split(text):
        seg = " ".join(seg.split())
        if not seg:
            continue
        w = set(seg.split())
        if w & {"cancel", "stop", "clear"}:
            actions.append({"kind": "cancel"})
            continue
        if w & {"again", "repeat"} or seg == "same":
            actions.append({"kind": "repeat"})
            continue
        if "cycle" in w:
            actions.append({"kind": "cycle"})
            continue
        slot_hit = next(((p, i) for p, i in cards.SLOT_PHRASES.items() if re.search(rf"\b{p}\b", seg)), None)
        if slot_hit:  # "card two left bridge" -> play whatever is in slot 2
            rest = seg.replace(slot_hit[0], " ")
            actions.append({"kind": "play", "card": None, "slot": slot_hit[1], "pos": find_position(rest, None)})
            continue
        card, phrase = find_card(seg, deck)
        if card is None:
            # "... and right bridge" -> position-only segment applies to previous card
            if actions and actions[-1]["kind"] == "play" and w & POS_WORDS:
                actions.append({"kind": "play", "card": actions[-1]["card"],
                                "pos": find_position(seg, actions[-1]["card"])})
            continue
        rest = re.sub(rf"\b{re.escape(phrase)}\b", " ", seg)
        actions.append({"kind": "play", "card": card, "pos": find_position(rest, card)})
    return actions


def grammar_words(deck=None):
    """Vocabulary for the constrained speech recognizer."""
    words = set(FILLER) | POS_WORDS | SPECIAL_WORDS | {"then", "and", "after", "that", "also", "next", "their"}
    for p, c in cards.all_phrases():
        if not deck or c in deck:
            words |= set(p.split())
    return sorted(words)


if __name__ == "__main__":
    tests = [
        "Drop Valkyrie in the middle, then Fireball the right bridge",
        "hog left bridge",
        "log their left tower",
        "skeletons behind king and musketeer back right",
        "zap enemy king",
        "cancel",
        "same again",
        "knight left",
    ]
    for t in tests:
        print(f"{t!r:60} -> {parse(t)}")
