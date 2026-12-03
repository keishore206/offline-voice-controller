"""One-time setup (needs internet ONCE). After this the assistant never goes online.

    python scripts/download_models.py            # whisper base.en + vosk small + kokoro voices
    python scripts/download_models.py --kokoro   # only the Kokoro voices (~350 MB)
    python scripts/download_models.py --vosk     # only vosk (40 MB)
    python scripts/download_models.py --whisper  # only whisper
"""
from __future__ import annotations

import argparse
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
VOSK_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"


def get_vosk() -> None:
    target = MODELS / "vosk-model-small-en-us-0.15"
    if target.exists():
        print(f"vosk: already at {target}")
        return
    MODELS.mkdir(exist_ok=True)
    zpath = MODELS / "vosk.zip"
    print(f"vosk: downloading {VOSK_URL}")
    urllib.request.urlretrieve(VOSK_URL, zpath)
    with zipfile.ZipFile(zpath) as z:
        for member in z.namelist():  # refuse path traversal
            if Path(member).is_absolute() or ".." in Path(member).parts:
                raise RuntimeError(f"unsafe path in archive: {member}")
        z.extractall(MODELS)
    zpath.unlink()
    print(f"vosk: ready at {target}")


KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = {"kokoro-v1.0.onnx": 325_532_387, "voices-v1.0.bin": 28_214_398}


def get_kokoro() -> None:
    """Kokoro natural voices (~350 MB, once). Needs: pip install kokoro-onnx"""
    target = MODELS / "kokoro"
    target.mkdir(parents=True, exist_ok=True)
    for name, size in KOKORO_FILES.items():
        path = target / name
        if path.exists() and path.stat().st_size == size:
            print(f"kokoro: {name} already downloaded")
            continue
        print(f"kokoro: downloading {name} ({size / 1e6:.0f} MB)...")
        tmp = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(KOKORO_BASE + name, tmp)
        if tmp.stat().st_size != size:
            raise RuntimeError(f"{name}: download incomplete, run again")
        tmp.replace(path)
    print(f"kokoro: ready at {target}")


def get_whisper(size: str) -> None:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        print("whisper: faster-whisper not installed (pip install faster-whisper) - skipping")
        return
    print(f"whisper: downloading {size} (one time)")
    WhisperModel(size, device="cpu", compute_type="int8", download_root=str(MODELS / "whisper"))
    print("whisper: ready")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--vosk", action="store_true")
    ap.add_argument("--whisper", action="store_true")
    ap.add_argument("--kokoro", action="store_true", help="natural Kokoro voices (~350 MB)")
    ap.add_argument("--whisper-size", default="base.en")
    a = ap.parse_args()
    both = not (a.vosk or a.whisper or a.kokoro)
    if a.vosk or both:
        get_vosk()
    if a.whisper or both:
        get_whisper(a.whisper_size)
    if a.kokoro or both:
        get_kokoro()
    print("\nLocal LLM: install Ollama from https://ollama.com then run:  ollama pull llama3.2:3b")
    sys.exit(0)
