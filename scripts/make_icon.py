"""Draws assets/assistant.ico (a microphone on a blue tile) for the window, taskbar and shortcuts."""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


def draw(size: int = 256) -> Image.Image:
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, s - 1, s - 1), radius=int(s * 0.22), fill=(37, 99, 235, 255))
    w = max(2, int(s * 0.07))
    white = (255, 255, 255, 255)
    # capsule
    d.rounded_rectangle((s * 0.38, s * 0.16, s * 0.62, s * 0.58), radius=int(s * 0.12), fill=white)
    # cradle arc + stand
    d.arc((s * 0.27, s * 0.30, s * 0.73, s * 0.70), start=0, end=180, fill=white, width=w)
    d.line((s * 0.5, s * 0.70, s * 0.5, s * 0.82), fill=white, width=w)
    d.line((s * 0.36, s * 0.83, s * 0.64, s * 0.83), fill=white, width=w)
    return img


if __name__ == "__main__":
    out = ROOT / "assets" / "assistant.ico"
    out.parent.mkdir(exist_ok=True)
    draw(256).save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    draw(256).save(out.with_suffix(".png"))
    print(f"saved {out}")
