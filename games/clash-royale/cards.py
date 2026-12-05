"""Clash Royale card database: elixir cost, type, and spoken aliases."""

# type: T = troop, B = building, S = spell, A = "anywhere" troop (miner, goblin barrel...)
CARDS = {
    # name: (cost, type, [aliases])
    "knight": (3, "T", []),
    "archers": (3, "T", ["archer"]),
    "goblins": (2, "T", ["goblin"]),
    "giant": (5, "T", []),
    "pekka": (7, "T", ["peka", "pecker", "p e k k a"]),
    "minions": (3, "T", ["minion"]),
    "balloon": (5, "T", ["loon"]),
    "witch": (5, "T", []),
    "barbarians": (5, "T", ["barbs", "barbarian"]),
    "golem": (8, "T", []),
    "skeletons": (1, "T", ["skeleton", "skellies"]),
    "valkyrie": (4, "T", ["valk", "valkyrie", "val", "valerie", "valley"]),
    "skeleton army": (3, "T", ["skarmy", "skelly army"]),
    "bomber": (2, "T", []),
    "musketeer": (4, "T", ["musket", "musketeers"]),
    "baby dragon": (4, "T", ["baby d", "baby"]),
    "prince": (4, "T", []),
    "wizard": (5, "T", ["wiz"]),
    "mini pekka": (4, "T", ["mini peka", "mini"]),
    "spear goblins": (2, "T", ["spear goblin", "spear gobs"]),
    "giant skeleton": (6, "T", []),
    "hog rider": (4, "T", ["hog", "hog writer", "hug"]),
    "minion horde": (5, "T", ["horde"]),
    "ice wizard": (3, "T", ["ice wiz"]),
    "royal giant": (6, "T", ["r g", "royal"]),
    "guards": (3, "T", []),
    "princess": (3, "T", []),
    "dark prince": (4, "T", []),
    "three musketeers": (9, "T", ["three musket"]),
    "lava hound": (7, "T", ["lava", "hound"]),
    "ice spirit": (1, "T", []),
    "fire spirit": (1, "T", ["fire spirits"]),
    "electro spirit": (1, "T", []),
    "heal spirit": (1, "T", []),
    "miner": (3, "A", ["minor"]),
    "sparky": (6, "T", []),
    "bowler": (5, "T", []),
    "lumberjack": (4, "T", ["lumber"]),
    "battle ram": (4, "T", ["ram"]),
    "inferno dragon": (4, "T", ["inferno d"]),
    "ice golem": (2, "T", []),
    "mega minion": (3, "T", []),
    "dart goblin": (3, "T", ["dart"]),
    "goblin gang": (3, "T", ["gang"]),
    "electro wizard": (4, "T", ["e wiz", "electro wiz"]),
    "elite barbarians": (6, "T", ["e barbs", "elite"]),
    "hunter": (4, "T", []),
    "executioner": (5, "T", ["exe"]),
    "bandit": (3, "T", []),
    "royal recruits": (7, "T", ["recruits"]),
    "night witch": (4, "T", []),
    "bats": (2, "T", []),
    "royal ghost": (3, "T", ["ghost"]),
    "ram rider": (5, "T", []),
    "zappies": (4, "T", []),
    "rascals": (5, "T", []),
    "cannon cart": (5, "T", []),
    "mega knight": (7, "T", ["mega"]),
    "skeleton barrel": (3, "T", []),
    "flying machine": (4, "T", []),
    "wall breakers": (2, "T", ["wall breaker"]),
    "royal hogs": (5, "T", []),
    "goblin giant": (6, "T", []),
    "fisherman": (3, "T", []),
    "magic archer": (4, "T", []),
    "electro dragon": (5, "T", []),
    "firecracker": (3, "T", ["fire cracker"]),
    "mighty miner": (4, "T", []),
    "elixir golem": (3, "T", []),
    "battle healer": (4, "T", ["healer"]),
    "skeleton king": (4, "T", []),
    "archer queen": (5, "T", ["queen"]),
    "golden knight": (4, "T", []),
    "monk": (5, "T", []),
    "skeleton dragons": (4, "T", []),
    "mother witch": (4, "T", []),
    "electro giant": (7, "T", []),
    "phoenix": (4, "T", []),
    "little prince": (3, "T", []),
    "goblin demolisher": (4, "T", []),
    "berserker": (2, "T", []),
    # buildings
    "cannon": (3, "B", []),
    "goblin hut": (5, "B", []),
    "mortar": (4, "B", []),
    "inferno tower": (5, "B", ["inferno"]),
    "bomb tower": (4, "B", []),
    "tesla": (4, "B", []),
    "elixir collector": (6, "B", ["collector", "pump"]),
    "x bow": (6, "B", ["crossbow", "xbow"]),
    "tombstone": (3, "B", []),
    "furnace": (4, "B", []),
    "goblin cage": (4, "B", []),
    "goblin drill": (4, "A", ["drill"]),
    # spells
    "arrows": (3, "S", ["arrow"]),
    "zap": (2, "S", []),
    "fireball": (4, "S", ["fire ball"]),
    "rocket": (6, "S", []),
    "lightning": (6, "S", []),
    "freeze": (4, "S", []),
    "poison": (4, "S", []),
    "the log": (2, "S", ["log"]),
    "tornado": (3, "S", []),
    "earthquake": (3, "S", ["quake"]),
    "giant snowball": (2, "S", ["snowball", "snow ball"]),
    "barbarian barrel": (2, "S", ["barb barrel"]),
    "royal delivery": (3, "S", ["delivery"]),
    "graveyard": (5, "S", ["grave yard"]),
    "clone": (3, "S", []),
    "rage": (2, "S", []),
    "goblin barrel": (3, "S", ["barrel", "gob barrel"]),
    "void": (3, "S", []),
}


def cost(name):
    return CARDS.get(name, (0, "T", []))[0]


def ctype(name):
    return CARDS.get(name, (0, "T", []))[1]


def can_go_anywhere(name):
    return ctype(name) in ("S", "A")


def all_phrases():
    """[(spoken phrase, canonical card)] sorted longest first, incl. plural/singular variants."""
    out, owner = [], {}
    for name, (_, _, aliases) in CARDS.items():
        for p in [name] + aliases:
            if p not in owner:
                owner[p] = name
                out.append((p, name))
    for p, name in list(out):  # "giant" <-> "giants", "archers" <-> "archer"
        v = p[:-1] if p.endswith("s") else p + "s"
        if len(v) > 2 and v not in owner:
            owner[v] = name
            out.append((v, name))
    out.sort(key=lambda p: -len(p[0]))
    return out


SLOT_PHRASES = {
    "card one": 0, "card two": 1, "card three": 2, "card four": 3,
    "first card": 0, "second card": 1, "third card": 2, "fourth card": 3,
    "slot one": 0, "slot two": 1, "slot three": 2, "slot four": 3,
}


def spoken_card_phrases(deck=None):
    """Everything the speech grammar should accept in the CARD position."""
    ps = {p for p, c in all_phrases() if not deck or c in deck}
    return sorted(ps | set(SLOT_PHRASES))
