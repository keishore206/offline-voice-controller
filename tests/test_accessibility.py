"""Accessibility checks for the assistant window: WCAG contrast, high contrast, text size, keyboard access."""
import re
import types
from pathlib import Path

import pytest

from voice_controller import accessibility as A
from voice_controller.config import DEFAULTS

GUI = (Path(__file__).resolve().parent.parent / "voice_controller" / "gui.py").read_text(encoding="utf-8")


# ---------------------------------------------------------------- colour contrast (WCAG 2.2)
def test_contrast_ratio_known_values():
    assert A.contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert A.contrast_ratio("#ffffff", "#ffffff") == pytest.approx(1.0)
    assert A.contrast_ratio("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)   # classic "just fails AA" grey
    assert A.contrast_ratio("#ffffff", "#000000") == A.contrast_ratio("#000000", "#ffffff")


def test_luminance_rejects_bad_colour():
    with pytest.raises(ValueError):
        A.luminance("#fff")


def test_default_palette_meets_wcag_aa():
    assert A.palette_problems(A.DEFAULT, 4.5) == []


def test_high_contrast_palette_meets_wcag_aaa():
    assert A.palette_problems(A.HIGH_CONTRAST, 7.0) == []


@pytest.mark.parametrize("tones,minimum", [(A.TONES_DEFAULT, 4.5), (A.TONES_HIGH_CONTRAST, 7.0)])
def test_status_banner_tones_are_readable(tones, minimum):
    for name, (bg, fg) in tones.items():
        assert A.contrast_ratio(fg, bg) >= minimum, name


def test_palettes_have_the_same_keys():
    assert set(A.DEFAULT) == set(A.HIGH_CONTRAST)
    assert set(A.TONES_DEFAULT) == set(A.TONES_HIGH_CONTRAST)


def test_borders_and_focus_are_visible():
    # WCAG 1.4.11: user-interface boundaries and the focus indicator need 3:1 against their background
    for pal in (A.DEFAULT, A.HIGH_CONTRAST):
        assert A.contrast_ratio(pal["border"], pal["bg"]) >= 3.0
        assert A.contrast_ratio(pal["focus"], pal["bg"]) >= 3.0


# ---------------------------------------------------------------- high-contrast setting
@pytest.mark.parametrize("value,expected", [(True, True), (False, False), ("on", True), ("yes", True),
                                            ("false", False), ("off", False), ("0", False)])
def test_want_high_contrast_explicit(value, expected):
    assert A.want_high_contrast(value) is expected


def test_want_high_contrast_auto_follows_windows(monkeypatch):
    monkeypatch.setattr(A, "windows_high_contrast", lambda: True)
    assert A.want_high_contrast("auto") is True
    monkeypatch.setattr(A, "windows_high_contrast", lambda: False)
    assert A.want_high_contrast("auto") is False


def test_windows_high_contrast_never_raises():
    assert isinstance(A.windows_high_contrast(), bool)


def test_config_defaults_include_accessibility_settings():
    assert DEFAULTS["gui"]["high_contrast"] == "auto"
    assert DEFAULTS["gui"]["text_scale"] == 1.0


# ---------------------------------------------------------------- text size
@pytest.mark.parametrize("value,expected", [(1, 1.0), (1.5, 1.5), (9, A.MAX_SCALE), (0.1, A.MIN_SCALE),
                                            ("2", 2.0), ("abc", 1.0), (None, 1.0), (float("nan"), 1.0)])
def test_clamp_scale(value, expected):
    assert A.clamp_scale(value) == expected


def test_font_sizes_scale_and_stay_readable():
    for role in A.FONT_ROLES:
        assert A.FONT_ROLES[role][1] >= 9, f"{role} is smaller than 9 pt"
        assert A.font_size(role, 2.0) == round(A.FONT_ROLES[role][1] * 2)
        assert A.font_size(role, 0.1) >= 8


def test_window_uses_only_named_fonts():
    # every font comes from a named role, so Ctrl + / Ctrl - resizes all text
    assert not re.search(r'font=\("', GUI), "hard-coded font tuple in gui.py"
    assert "tkfont.Font(" in GUI and "A.FONT_ROLES" in GUI


def test_zoom_resizes_every_font():
    tk = pytest.importorskip("tkinter")
    from tkinter import font as tkfont
    from voice_controller.gui import App
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    try:
        app = types.SimpleNamespace(cfg={"gui": {"text_scale": 1.0}}, text_scale=1.0, statuses=[],
                                    F={r: tkfont.Font(root=root, family=f, size=s) for r, (f, s, _w, _sl) in A.FONT_ROLES.items()})
        app.set_status = lambda text, tone="idle": app.statuses.append(text)
        App.zoom(app, +0.5)
        assert app.text_scale == 1.5
        assert app.F["base"].cget("size") == A.font_size("base", 1.5)
        assert app.F["title"].cget("size") == A.font_size("title", 1.5)
        assert app.statuses[-1] == "Text size 150%"
        App.zoom(app, None)
        assert app.text_scale == 1.0 and app.F["base"].cget("size") == 10
    finally:
        root.destroy()


# ---------------------------------------------------------------- keyboard access
def test_every_main_button_has_an_alt_shortcut():
    for key in "ynset":
        assert f'"{key}": self.' in GUI
    for btn in ("yes_btn", "no_btn", "mic_btn", "send_btn", "stop_btn"):
        assert re.search(rf"self\.{btn} = ttk\.Button\([^)]*underline=", GUI, re.S), f"{btn} has no underlined key"


def test_text_size_and_answer_keys_are_bound():
    for seq in ("<Control-plus>", "<Control-minus>", "<Control-0>", "<F2>", "<Escape>"):
        assert seq in GUI


def test_focus_ring_is_styled():
    assert "focuscolor=C[\"focus\"]" in GUI


def test_status_is_mirrored_in_the_window_title():
    assert "self.root.title(" in GUI and "def set_status" in GUI
