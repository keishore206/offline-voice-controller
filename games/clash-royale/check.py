"""Checks that this laptop can run the controller. Run via setup.bat."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ok = True


def report(good, msg, fix=""):
    global ok
    ok &= good
    print(("  [OK]   " if good else "  [FAIL] ") + msg + ("" if good else f"\n         -> {fix}"))


print("\nChecking this laptop...\n")
report(sys.version_info >= (3, 9), f"Python {sys.version.split()[0]}", "Install Python 3.10+ from python.org (tick 'Add to PATH')")

try:
    import cv2, mss, numpy, rapidfuzz  # noqa
    report(True, "Python packages installed")
except ImportError as e:
    report(False, f"Python packages: {e}", "Run setup.bat again with internet on")

try:
    import tkinter
    tkinter.Tk().destroy()
    report(True, "tkinter (control panel window) works")
except Exception as e:
    report(False, f"tkinter missing: {e}",
           "Re-run the Python installer > Modify > tick 'tcl/tk and IDLE' > Install")

try:
    import webview  # noqa: F401
    report(True, "Neon command-center UI (pywebview) installed")
except ImportError:
    report(False, "pywebview missing (neon UI)", "Run setup.bat again with internet on - or start with: run.bat --classic")

try:
    import denoise
    report(denoise.available(), "AI noise filter (DTLN + Silero VAD models)",
           "Run setup.bat again (needs onnxruntime) - or start with: run.bat --no-denoise")
except Exception as e:
    report(False, f"AI noise filter: {e}", "Run setup.bat again with internet on")

import screen  # noqa: E402
report(os.path.exists(screen.ADB) and os.path.exists(screen.SCRCPY), "adb + scrcpy found in tools folder",
       "Copy the whole cr_voice folder including the tools folder")

try:  # a saved Wi-Fi phone counts too
    import json
    _s = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "device.json")))["serial"]
    screen.adb("connect", _s, timeout=8)
except Exception:
    pass
devs = screen.adb("devices")
if "offline" in devs:
    screen.adb("reconnect", "offline")
    devs = screen.adb("devices")
lines = [l for l in devs.splitlines()[1:] if l.strip()]
if any(l.endswith("device") for l in lines):
    ser = [l.split()[0] for l in lines if l.endswith("device")]
    report(True, "Phone connected: " + ", ".join(f"{s} ({'Wi-Fi' if ':' in s else 'USB'})" for s in ser))
elif any("unauthorized" in l for l in lines):
    report(False, "Phone found but not allowed", "Unlock the phone and tap ALLOW on 'Allow USB debugging?' (tick 'Always allow')")
else:
    report(False, "No phone found", "Plug in USB cable, turn on USB debugging, set USB mode to 'File transfer' "
                                    "- or go wireless: run.bat pair")

r = subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Add-Type -AssemblyName System.Speech; [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() | % { $_.Culture.Name }"],
                   capture_output=True, text=True)
langs = r.stdout.split()
report("en-US" in langs, f"Windows speech recognizer: {', '.join(langs) or 'none'}",
       "Settings > Time & language > Language & region > Add a language > English (United States) "
       "> tick 'Speech recognition'. Then restart. (Typing box still works without it.)")

import vision  # noqa: E402
v = vision.Vision()
report(v.cal is not None, "Calibration found", "Run: run.bat cal")
report(len(v.deck) >= 8, f"Cards learned: {len(v.deck)}/8 ({', '.join(v.deck)})", "Run: run.bat learn")

try:
    import sounddevice as sd
    report(True, "Microphone: " + sd.query_devices(kind="input")["name"])
except Exception as e:
    report(False, f"Microphone: {e}", "Plug in earphones with a mic")

print("\nALL GOOD - double-click run.bat to start.\n" if ok else "\nFix the [FAIL] items above, then run setup.bat again.\n")
