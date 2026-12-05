"""Find the recognizer-friendly preparation of Kokoro speech: loudness + faint noise floor."""
import os
import subprocess
import sys

import numpy as np
import soundfile as sf

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import kokoro_tts  # noqa: E402
import demo_lines  # noqa: E402

PS = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
rec = subprocess.Popen(PS + [os.path.join(ROOT, "sapi_listener.ps1"), demo_lines.GRAMMAR, "STDIN"],
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
rec.stdout.readline()
tmp = os.path.join(HERE, "probe")
os.makedirs(tmp, exist_ok=True)
rng = np.random.default_rng(0)


def asr(path):
    rec.stdin.write(path + "\n")
    rec.stdin.flush()
    return rec.stdout.readline().strip()


def prep(p24, rms, noise, out):
    x, sr = sf.read(p24)
    y = x / np.sqrt((x ** 2).mean()) * rms
    pad = np.zeros(int(0.35 * sr))
    y = np.concatenate([pad, y, pad, pad])
    y = y + rng.normal(0, noise, len(y))
    sf.write(out + "_24.wav", np.clip(y, -1, 1), sr, subtype="PCM_16")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", out + "_24.wav", "-ar", "16000", "-ac", "1",
                    "-c:a", "pcm_s16le", out + ".wav"])
    return out + ".wav"


lines = demo_lines.all_lines()
for voice in ["af_heart", "af_sarah"]:
    for rms, noise in [(0.02, 0.0), (0.02, 0.001), (0.05, 0.002)]:
        ok = 0
        bad = []
        for i, text in enumerate(lines):
            p24, _, _ = kokoro_tts.say(text, voice=voice)
            r = asr(prep(p24, rms, noise, os.path.join(tmp, f"{voice}_{i}")))
            heard = r.split("|")[1] if r.startswith("FINAL") else ""
            parse_ok = heard.replace("the ", "").replace("to ", "").split() == text.replace("the ", "").replace("to ", "").split()
            ok += parse_ok
            if not parse_ok:
                bad.append(f"{text!r}->{heard!r}")
        print(f"{voice} rms {rms} noise {noise}: {ok}/{len(lines)}   misses: {bad[:6]}", flush=True)
rec.kill()
