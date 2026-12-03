"""Screen vision: capture + local OCR (RapidOCR / ONNX), and fuzzy text lookup."""
from __future__ import annotations

import difflib
from dataclasses import dataclass


@dataclass
class TextBox:
    text: str
    x: int
    y: int
    w: int
    h: int
    score: float

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2


class Screen:
    def __init__(self):
        self._ocr = None

    def capture(self):
        import mss
        from PIL import Image

        with mss.mss() as sct:
            mon = sct.monitors[1]  # primary monitor
            shot = sct.grab(mon)
            img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            return img, mon["left"], mon["top"]

    def _engine(self):
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
        return self._ocr

    def read(self) -> list[TextBox]:
        import numpy as np

        img, ox, oy = self.capture()
        # Screen text is upright, so skip the rotation classifier; stricter thresholds drop
        # faint noise boxes. OCR still costs ~5-10 s per 1080p screen on an i5 laptop, so file
        # tasks use direct file tools and OCR is only used for clicking/reading the screen.
        result, _ = self._engine()(np.array(img), use_cls=False, box_thresh=0.5, text_score=0.5)
        boxes = []
        for pts, text, score in result or []:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            boxes.append(TextBox(str(text), int(min(xs)) + ox, int(min(ys)) + oy,
                                 int(max(xs) - min(xs)), int(max(ys) - min(ys)), float(score)))
        return boxes

    @staticmethod
    def summary(boxes: list[TextBox], max_chars: int = 2500) -> str:
        """Re-assemble OCR boxes into reading-order lines."""
        lines: list[list[TextBox]] = []
        for b in sorted(boxes, key=lambda b: (b.y, b.x)):
            if lines and abs(lines[-1][0].y - b.y) <= max(8, b.h // 2):
                lines[-1].append(b)
            else:
                lines.append([b])
        text = "\n".join("  ".join(b.text for b in sorted(line, key=lambda b: b.x)) for line in lines)
        return text[:max_chars] + ("\n..." if len(text) > max_chars else "")

    @staticmethod
    def find(target: str, boxes: list[TextBox], min_score: float = 0.6) -> TextBox | None:
        t = " ".join(target.lower().split())
        best, best_score = None, 0.0
        for b in boxes:
            s = " ".join(b.text.lower().split())
            if not s:
                continue
            if s == t:
                score = 1.0
            elif t in s:
                score = 0.95 - 0.3 * (len(s) - len(t)) / len(s)
            else:
                score = difflib.SequenceMatcher(None, t, s).ratio()
            if score > best_score:
                best, best_score = b, score
        return best if best_score >= min_score else None

    @staticmethod
    def find_images(img, offset: tuple[int, int] = (0, 0), min_size: int = 80) -> list[tuple[int, int, int, int]]:
        """Find pictures on a screenshot (photos, thumbnails) - things OCR can't see.

        A 4x4-pixel block counts as 'picture' if it is textured, colourful, or far from the page
        background. Solid groups of such blocks at least min_size px each way are pictures; thin text
        lines and small icons are dropped. Returns (x, y, w, h) in screen coordinates, in reading order.
        """
        import cv2
        import numpy as np

        a = np.asarray(img.convert("RGB"), dtype=np.float32)
        b = 4
        gh, gw = a.shape[0] // b, a.shape[1] // b
        a = a[: gh * b, : gw * b]
        gray = a.mean(axis=2)
        blocks = gray.reshape(gh, b, gw, b)
        mean = blocks.mean(axis=(1, 3))
        std = blocks.std(axis=(1, 3))
        sat = (a.max(axis=2) - a.min(axis=2)).reshape(gh, b, gw, b).mean(axis=(1, 3))
        vals, counts = np.unique(np.round(mean / 8), return_counts=True)
        background = vals[counts.argmax()] * 8
        busy = ((std > 6) | (sat > 25) | (np.abs(mean - background) > 24)).astype(np.uint8)
        n, _, stats, _ = cv2.connectedComponentsWithStats(busy, connectivity=4)
        found = []
        for i in range(1, n):
            x, y, w, h, area = stats[i]
            if w * b < min_size or h * b < min_size or area / float(w * h) < 0.6:
                continue
            if w * b > 0.95 * a.shape[1] and h * b > 0.9 * a.shape[0]:
                continue  # the whole page, not a picture
            found.append((int(x * b + offset[0]), int(y * b + offset[1]), int(w * b), int(h * b)))
        # reading order: rows (tops within 40 px), then left to right
        found.sort(key=lambda r: (r[1], r[0]))
        rows: list[list[tuple[int, int, int, int]]] = []
        for r in found:
            if rows and abs(rows[-1][0][1] - r[1]) <= 40:
                rows[-1].append(r)
            else:
                rows.append([r])
        return [r for row in rows for r in sorted(row, key=lambda r: r[0])]

    @staticmethod
    def active_window_title() -> str:
        try:
            import pygetwindow as gw

            w = gw.getActiveWindow()
            return (w.title if w else "") or ""
        except Exception:
            return ""
