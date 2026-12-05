"""Hand-card recognition (template matching on YOUR 8 deck cards), elixir reading, arena positions."""
import json
import math
import os

import cv2
import numpy as np

import cards

HERE = os.path.dirname(os.path.abspath(__file__))
CAL_FILE = os.path.join(HERE, "calibration.json")
CARD_DIR = os.path.join(HERE, "cards")

CW, CH = 100, 125            # normalized card crop size
UP = 0.25                    # extra search room above (selected card pops up)
T_Y0, T_Y1, T_X0, T_X1 = 15, 110, 15, 85   # template = inner part of card crop


def load_cal():
    if not os.path.exists(CAL_FILE):
        return None
    with open(CAL_FILE) as f:
        return json.load(f)


def save_cal(cal):
    with open(CAL_FILE, "w") as f:
        json.dump(cal, f, indent=2)


def slot_crop(frame, cal, i, up=0.0):
    h, w = frame.shape[:2]
    s = cal["slots"]
    cx, cy = s[i][0] * w, s[i][1] * h
    d = math.dist((s[0][0] * w, s[0][1] * h), (s[3][0] * w, s[3][1] * h)) / 3.0
    cw = 0.80 * d
    ch = 1.25 * cw
    x0, x1 = int(cx - cw / 2), int(cx + cw / 2)
    y0, y1 = int(cy - ch / 2 - up * ch), int(cy + ch / 2)
    x0, y0 = max(0, x0), max(0, y0)
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return np.zeros((int(CH * (1 + up)), CW, 3), np.uint8)
    return cv2.resize(crop, (CW, int(CH * (1 + up))))


def make_template(card_crop):
    return card_crop[T_Y0:T_Y1, T_X0:T_X1]


class Vision:
    def __init__(self):
        self.cal = load_cal()
        self.templates = {}
        self.last_scores = [{} for _ in range(4)]
        self.reload_templates()

    def reload_templates(self):
        self.templates = {}
        if not os.path.isdir(CARD_DIR):
            return
        for fn in os.listdir(CARD_DIR):
            if fn.endswith(".png"):
                name = fn[:-4].replace("_", " ")
                img = cv2.imread(os.path.join(CARD_DIR, fn))
                if img is not None:
                    self.templates[name] = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    @property
    def deck(self):
        return list(self.templates)

    # ---------- hand ----------
    def read_hand(self, frame):
        if not self.templates:
            return [None] * 4, [0.0] * 4
        names = list(self.templates)
        scores = np.zeros((4, len(names)))
        for i in range(4):
            g = cv2.cvtColor(slot_crop(frame, self.cal, i, UP), cv2.COLOR_BGR2GRAY)
            for j, n in enumerate(names):
                scores[i, j] = cv2.matchTemplate(g, self.templates[n], cv2.TM_CCOEFF_NORMED).max()
        self.last_scores = [{n: float(scores[i, j]) for j, n in enumerate(names)} for i in range(4)]
        hand, conf = [None] * 4, [0.0] * 4
        s = scores.copy()
        for _ in range(4):  # greedy unique assignment
            i, j = np.unravel_index(np.argmax(s), s.shape)
            if s[i, j] < 0.75:   # true matches score ~0.98; unknown cards stay None
                break
            hand[i], conf[i] = names[j], float(s[i, j])
            s[i, :] = -1
            s[:, j] = -1
        return hand, conf

    # ---------- elixir ----------
    def read_elixir(self, frame):
        h, w = frame.shape[:2]
        (x0, y0), (x1, y1) = self.cal["elixir"]
        n = 120
        filled = 0
        for k in range(n):
            t = (k + 0.5) / n
            px = int((x0 + (x1 - x0) * t) * w)
            py = int((y0 + (y1 - y0) * t) * h)
            b, g, r = (int(v) for v in frame[min(py, h - 1), min(px, w - 1)])
            if r > 110 and b > 110 and g < 0.7 * min(r, b):
                filled += 1
        return round(filled / n * 10, 1)

    # ---------- arena ----------
    def point(self, key, card=None):
        c = self.cal
        lb, rb, K = c["left_bridge"], c["right_bridge"], c["king"]
        LT, RT = c["left_tower"], c["right_tower"]
        river = (lb[1] + rb[1]) / 2
        tower = (LT[1] + RT[1]) / 2
        span = tower - river
        cx, lx, rx = K[0], (LT[0] + lb[0]) / 2, (RT[0] + rb[0]) / 2
        mirror = lambda y: 2 * river - y
        spell = card is not None and cards.can_go_anywhere(card)

        P = {
            "left bridge": (lb[0], river if spell else river + 0.27 * span),
            "right bridge": (rb[0], river if spell else river + 0.27 * span),
            "middle": (cx, river + 0.45 * span),
            "left": (lx, river + 0.55 * span),
            "right": (rx, river + 0.55 * span),
            "left tower": (lx, tower - 0.28 * span),
            "right tower": (rx, tower - 0.28 * span),
            "behind left tower": (lx, tower + 0.3 * span),
            "behind right tower": (rx, tower + 0.3 * span),
            "back left": (lx + 0.35 * (cx - lx), K[1]),
            "back right": (rx + 0.35 * (cx - rx), K[1]),
            "behind king": (cx, K[1] + 0.38 * span),
            "front king": (cx, K[1] - 0.35 * span),
            "king": (cx, K[1]),
            "enemy left tower": (lx, mirror(tower)),
            "enemy right tower": (rx, mirror(tower)),
            "enemy king": (cx, mirror(K[1])),
            "enemy left": (lx, mirror(river + 0.4 * span)),
            "enemy right": (rx, mirror(river + 0.4 * span)),
            "enemy middle": (cx, mirror(river + 0.45 * span)),
        }
        x, y = P.get(key, P["middle"])
        if not spell and y < river + 0.25 * span:   # troops can't go on river / enemy side
            x = lb[0] if x < cx else rb[0] if x > cx else cx
            y = river + 0.27 * span
        return x, y

    POSITIONS = [
        "left bridge", "right bridge", "middle", "left", "right", "left tower", "right tower",
        "behind left tower", "behind right tower", "back left", "back right", "behind king",
        "front king", "king", "enemy left tower", "enemy right tower", "enemy king",
        "enemy left", "enemy right", "enemy middle",
    ]
