from __future__ import annotations

import copy
import sys
import tomllib
from pathlib import Path

if getattr(sys, "frozen", False):  # PyInstaller build: config/models live next to the .exe
    ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "privacy": {"block_network": True},
    "network": {"mode": "auto"},
    "stt": {
        "engine": "auto",
        "whisper_model": "base.en",
        "vosk_model": "models/vosk-model-small-en-us-0.15",
        "sample_rate": 16000,
        "max_listen_seconds": 15,
        "silence_seconds": 1.3,
        "language": "en",                 # en | ta | hi | auto  (others are translated to English)
        "multilingual_model": "small",    # Whisper model for Tamil/Hindi (downloaded into models/whisper)
    },
    "activation": {"mode": "push_to_talk", "wake_word": "computer"},
    "tts": {"enabled": True, "rate": 185, "engine": "auto", "kokoro_voice": "af_heart", "kokoro_speed": 1.0,
            "sapi_voice": "zira", "narrate_steps": True,
            "kokoro_model": "models/kokoro/kokoro-v1.0.onnx", "kokoro_voices": "models/kokoro/voices-v1.0.bin"},
    "llm": {"enabled": True, "host": "http://127.0.0.1:11434", "model": "llama3.2:3b", "timeout": 90},
    "agent": {"planner": "auto", "max_steps": 15, "app_launch_wait": 2.0, "confirm_workflow": True},
    "gui": {"always_on_top": True, "auto_listen_answers": True, "hotkey": "ctrl+alt+space", "hands_free": False,
            "high_contrast": "auto",      # true / false / "auto" (follow the Windows contrast theme)
            "text_scale": 1.0},           # 0.8 .. 2.5; Ctrl + / Ctrl - / Ctrl 0 change it while running
    "browser": {"control": "assistant", "app": "chrome", "port": 9334, "profile": "chrome-profile"},
    "search": {"roots": ["~/Documents", "~/Desktop", "~/Downloads"], "max_depth": 6},
    "messaging": {"method": "mailto", "contacts_file": "contacts.json", "drafts_dir": "drafts"},
    "safety": {
        "confirm_phrases": ["yes", "yeah", "yep", "go ahead", "confirm", "do it", "proceed", "sure", "okay", "ok"],
        "deny_words": ["no", "nope", "stop", "cancel", "don't", "dont", "wait", "abort", "never"],
        "risky_click_words": ["send", "delete", "remove", "pay", "purchase", "buy", "submit", "post",
                              "transfer", "uninstall", "erase", "publish", "share", "format"],
        "messaging_windows": ["message", "mail", "outlook", "thunderbird", "compose", "write:",
                              "whatsapp", "teams", "telegram", "slack", "discord", "signal"],
    },
}


def _merge(base: dict, override: dict) -> dict:
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load_config(path: str | Path | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    p = Path(path) if path else ROOT / "config.toml"
    if p.exists():
        with open(p, "rb") as f:
            _merge(cfg, tomllib.load(f))
    return cfg


def resolve(path: str | Path) -> Path:
    """Expand ~ and make relative paths relative to the project root."""
    p = Path(str(path)).expanduser()
    return p if p.is_absolute() else ROOT / p
