"""
One-time setup.
  python calibrate.py points   -> click 9 reference points on a live battle screenshot
  python calibrate.py learn    -> teach the 4 cards currently in hand (repeat until all 8 learned)
  python calibrate.py test     -> live print of detected hand + elixir
"""
import os
import sys
import time

import cv2
from rapidfuzz import process

import cards
import screen
import vision

STEPS = [
    ("slot1", "Click CENTER of hand card 1 (leftmost of the 4 big cards)"),
    ("slot2", "Click CENTER of hand card 2"),
    ("slot3", "Click CENTER of hand card 3"),
    ("slot4", "Click CENTER of hand card 4 (rightmost)"),
    ("elix0", "Click LEFT end of the elixir bar (just right of the purple drop icon)"),
    ("elix1", "Click RIGHT end of the elixir bar"),
    ("left_bridge", "Click the LEFT bridge"),
    ("right_bridge", "Click the RIGHT bridge"),
    ("king", "Click the center of YOUR king tower"),
    ("left_tower", "Click the center of YOUR left princess tower"),
    ("right_tower", "Click the center of YOUR right princess tower"),
]


def get_frame():
    screen.start_scrcpy()
    s = screen.Screen()
    return s, s.grab()


def do_points():
    s, frame = get_frame()
    h, w = frame.shape[:2]
    scale = 900 / h
    disp_base = cv2.resize(frame, (int(w * scale), 900))
    pts = []

    def on_click(ev, x, y, *_):
        if ev == cv2.EVENT_LBUTTONDOWN and len(pts) < len(STEPS):
            pts.append((x / disp_base.shape[1], y / disp_base.shape[0]))

    cv2.namedWindow("calibrate")
    cv2.setMouseCallback("calibrate", on_click)
    while len(pts) < len(STEPS):
        d = disp_base.copy()
        for p in pts:
            cv2.circle(d, (int(p[0] * d.shape[1]), int(p[1] * d.shape[0])), 6, (0, 255, 0), -1)
        msg = f"{len(pts)+1}/{len(STEPS)}: {STEPS[len(pts)][1]}"
        cv2.rectangle(d, (0, 0), (d.shape[1], 40), (0, 0, 0), -1)
        cv2.putText(d, msg, (6, 26), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)
        cv2.imshow("calibrate", d)
        k = cv2.waitKey(30)
        if k == 27:
            return
        if k in (8, ord("u")) and pts:  # backspace / u = undo
            pts.pop()

    P = dict(zip([k for k, _ in STEPS], pts))
    cal = {
        "slots": [P["slot1"], P["slot2"], P["slot3"], P["slot4"]],
        "elixir": [P["elix0"], P["elix1"]],
        "left_bridge": P["left_bridge"], "right_bridge": P["right_bridge"],
        "king": P["king"], "left_tower": P["left_tower"], "right_tower": P["right_tower"],
    }
    vision.save_cal(cal)
    v = vision.Vision()
    # preview all named positions
    d = disp_base.copy()
    for key in v.POSITIONS:
        x, y = v.point(key, "fireball")
        px, py = int(x * d.shape[1]), int(y * d.shape[0])
        cv2.circle(d, (px, py), 5, (0, 255, 255), -1)
        cv2.putText(d, key, (px + 4, py - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.33, (0, 255, 255), 1)
    cv2.putText(d, f"elixir read: {v.read_elixir(frame)}  - press any key", (6, 26),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
    cv2.imshow("calibrate", d)
    cv2.waitKey(0)
    print("Saved calibration.json")


def do_learn():
    v = vision.Vision()
    if not v.cal:
        print("Run: python calibrate.py points  first")
        return
    s, frame = get_frame()
    os.makedirs(vision.CARD_DIR, exist_ok=True)
    crops = [vision.slot_crop(frame, v.cal, i) for i in range(4)]
    strip = cv2.hconcat([cv2.resize(c, (200, 250)) for c in crops])
    for i in range(4):
        cv2.putText(strip, str(i + 1), (i * 200 + 8, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
    cv2.imshow("hand", strip)
    cv2.waitKey(300)
    names = list(cards.CARDS)
    for i, c in enumerate(crops):
        raw = input(f"Card in slot {i+1} (Enter = skip): ").strip().lower()
        if not raw:
            continue
        match, score, _ = process.extractOne(raw, names)
        if score < 70:
            print(f"  unknown card '{raw}', skipped")
            continue
        path = os.path.join(vision.CARD_DIR, match.replace(" ", "_") + ".png")
        cv2.imwrite(path, vision.make_template(c))
        print(f"  saved {match}")
    cv2.destroyAllWindows()
    v.reload_templates()
    print("Deck learned so far:", ", ".join(v.deck), f"({len(v.deck)}/8)")


def do_name():
    """python calibrate.py name "knight,archers,,minions"  (empty = skip slot)"""
    v = vision.Vision()
    s, frame = get_frame()
    os.makedirs(vision.CARD_DIR, exist_ok=True)
    names = [n.strip().lower() for n in sys.argv[2].split(",")]
    for i, n in enumerate(names[:4]):
        if not n:
            continue
        match, score, _ = process.extractOne(n, list(cards.CARDS))
        if score < 70:
            print(f"unknown card '{n}'")
            continue
        cv2.imwrite(os.path.join(vision.CARD_DIR, match.replace(" ", "_") + ".png"),
                    vision.make_template(vision.slot_crop(frame, v.cal, i)))
        print(f"slot {i+1}: saved {match}")
    v.reload_templates()
    print("Deck learned so far:", ", ".join(v.deck), f"({len(v.deck)}/8)")


def do_test():
    v = vision.Vision()
    screen.start_scrcpy()
    s = screen.Screen()
    while True:
        t = time.perf_counter()
        f = s.grab()
        hand, conf = v.read_hand(f)
        el = v.read_elixir(f)
        ms = (time.perf_counter() - t) * 1000
        print(f"\r{ms:5.1f}ms  elixir {el:4.1f}  hand: " +
              " | ".join(f"{h or '?'}({c:.2f})" for h, c in zip(hand, conf)) + "      ", end="")
        time.sleep(0.1)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "points"
    {"points": do_points, "learn": do_learn, "test": do_test, "name": do_name}[mode]()
