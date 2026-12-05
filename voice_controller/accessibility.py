"""Accessibility helpers for the assistant window (no Tk needed here, so everything is unit-tested).

- WCAG 2.2 colour contrast: every text colour of both palettes is checked against its background
  (default palette >= 4.5:1, level AA; high-contrast palette >= 7:1, level AAA).
- Windows "High contrast" setting detection, so the window follows it automatically.
- Text size: one scale factor for every font in the window (Ctrl + / Ctrl - / Ctrl 0).
"""
from __future__ import annotations

import sys

# Every font the window uses, by role: (family, size in points, weight, slant). The window builds one named
# tkinter font per role, so changing the scale resizes all text at once.
FONT_ROLES: dict[str, tuple[str, int, str, str]] = {
    "base": ("Segoe UI", 10, "normal", "roman"),
    "bold": ("Segoe UI Semibold", 10, "normal", "roman"),
    "small": ("Segoe UI", 9, "normal", "roman"),
    "small_bold": ("Segoe UI Semibold", 9, "normal", "roman"),
    "small_italic": ("Segoe UI", 9, "normal", "italic"),
    "tiny": ("Segoe UI", 9, "normal", "roman"),          # was 8 pt: 9 pt is the smallest size we use
    "heading": ("Segoe UI Semibold", 11, "normal", "roman"),
    "title": ("Segoe UI Semibold", 14, "normal", "roman"),
    "entry": ("Segoe UI", 11, "normal", "roman"),
}
MIN_SCALE, MAX_SCALE = 0.8, 2.5

# Default palette (all pairs pass WCAG AA). "muted" was #6b7280 (4.4:1 on the window background) - now #4b5563.
DEFAULT = dict(bg="#f4f6f9", panel="#ffffff", ink="#1d2330", muted="#4b5563", you="#1d4ed8", ai="#0f766e",
               ok="#15803d", bad="#b91c1c", warn="#b45309", run="#1d4ed8", border="#6b7280", accent="#2563eb",
               on_button="#ffffff", banner_bg="#fef3c7", banner_fg="#7c2d12", status_bg="#e5e7eb",
               focus="#1d4ed8")
# High-contrast palette (all pairs pass WCAG AAA): black / white with saturated, dark accents.
HIGH_CONTRAST = dict(bg="#000000", panel="#000000", ink="#ffffff", muted="#e5e5e5", you="#9ecbff", ai="#7ff0d8",
                     ok="#8cf58c", bad="#ff9b9b", warn="#ffd166", run="#9ecbff", border="#ffffff",
                     accent="#ffff00", on_button="#000000", banner_bg="#000000", banner_fg="#ffd166",
                     status_bg="#000000", focus="#ffff00")

# Status banner tones: (background, text). Both sets pass the same contrast levels as their palette.
TONES_DEFAULT = {"idle": ("#e5e7eb", "#1d2330"), "work": ("#dbeafe", "#1e3a8a"), "listen": ("#e0e7ff", "#3730a3"),
                 "ask": ("#fef3c7", "#7c2d12"), "ok": ("#dcfce7", "#14532d"), "bad": ("#fee2e2", "#7f1d1d")}
TONES_HIGH_CONTRAST = {"idle": ("#000000", "#ffffff"), "work": ("#000000", "#9ecbff"), "listen": ("#000000", "#ffff00"),
                       "ask": ("#000000", "#ffd166"), "ok": ("#000000", "#8cf58c"), "bad": ("#000000", "#ff9b9b")}

# (text colour key, background colour key) pairs the window actually draws.
TEXT_PAIRS = [("ink", "bg"), ("ink", "panel"), ("muted", "bg"), ("muted", "panel"), ("you", "panel"), ("ai", "panel"),
              ("ok", "panel"), ("bad", "panel"), ("warn", "panel"), ("run", "panel"), ("banner_fg", "banner_bg"),
              ("ink", "status_bg"), ("on_button", "ok"), ("on_button", "bad"), ("on_button", "accent")]


def _channel(c: float) -> float:
    c /= 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(hex_colour: str) -> float:
    """Relative luminance (WCAG 2.x) of '#rrggbb'."""
    h = hex_colour.lstrip("#")
    if len(h) != 6:
        raise ValueError(f"expected #rrggbb, got {hex_colour!r}")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(fg: str, bg: str) -> float:
    """WCAG contrast ratio, 1.0 .. 21.0."""
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def palette_problems(palette: dict, minimum: float) -> list[str]:
    """Text/background pairs of a palette below the minimum ratio (empty list = all good)."""
    out = []
    for fg, bg in TEXT_PAIRS:
        r = contrast_ratio(palette[fg], palette[bg])
        if r < minimum:
            out.append(f"{fg} on {bg}: {r:.2f}:1 < {minimum}:1")
    return out


def windows_high_contrast() -> bool:
    """True when Windows 'High contrast' / 'Contrast themes' is switched on (False elsewhere or on error)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        import ctypes.wintypes as wt

        class HIGHCONTRAST(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("dwFlags", wt.DWORD), ("lpszDefaultScheme", wt.LPWSTR)]

        hc = HIGHCONTRAST()
        hc.cbSize = ctypes.sizeof(HIGHCONTRAST)
        SPI_GETHIGHCONTRAST, HCF_HIGHCONTRASTON = 0x0042, 0x00000001
        if not ctypes.windll.user32.SystemParametersInfoW(SPI_GETHIGHCONTRAST, hc.cbSize, ctypes.byref(hc), 0):
            return False
        return bool(hc.dwFlags & HCF_HIGHCONTRASTON)
    except Exception:
        return False


def want_high_contrast(setting) -> bool:
    """config gui.high_contrast: true / false / "auto" (follow Windows)."""
    if isinstance(setting, bool):
        return setting
    s = str(setting).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return windows_high_contrast()


def clamp_scale(scale) -> float:
    """Text size factor kept between MIN_SCALE and MAX_SCALE (bad values fall back to 1.0)."""
    try:
        s = float(scale)
    except (TypeError, ValueError):
        return 1.0
    if s != s:  # NaN
        return 1.0
    return round(min(MAX_SCALE, max(MIN_SCALE, s)), 2)


def font_size(role: str, scale: float) -> int:
    """Point size of a font role at a given text scale (never below 8 pt)."""
    base = FONT_ROLES[role][1]
    return max(8, round(base * clamp_scale(scale)))
