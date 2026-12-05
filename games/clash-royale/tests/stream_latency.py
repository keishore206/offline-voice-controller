"""
Live-path check: stream noisy commands in real time into the recognizer (PCM mode), with the noise
continuing after the command like in a real room. Measures end-of-speech -> recognized result.
  raw : noisy audio straight to the recognizer      ai : through denoise.CleanVoice first
  python tests/stream_latency.py
"""
import os
import statistics
import subprocess
import sys
import threading
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "video"))
import denoise  # noqa: E402
import demo_lines  # noqa: E402
import kokoro_tts  # noqa: E402
import parser as P  # noqa: E402
from noise_eval import make_noises, read, rms  # noqa: E402

RATE, HOP = 16000, denoise.HOP


def run(mode, clips, texts):
    demo_lines.write_grammar()
    rec = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(ROOT, "sapi_listener.ps1"), demo_lines.GRAMMAR, "PCM"],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0, creationflags=0x08000000)
    finals = []

    def reader():
        for raw in rec.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith(("FINAL", "REJECT")):
                finals.append((time.perf_counter(), line))
    threading.Thread(target=reader, daemon=True).start()
    cv = denoise.CleanVoice() if mode == "ai" else None
    lat, ok = [], 0
    t0 = time.perf_counter()
    k = 0
    for clip, (text, end_s) in zip(clips, texts):
        n0 = len(finals)
        t_clip = None
        for i in range(len(clip) // HOP):
            hop = clip[i * HOP:(i + 1) * HOP]
            pcm = cv.push(hop) if cv else (np.clip(hop, -1, 1) * 32767).astype(np.int16)
            due = t0 + k * HOP / RATE
            k += 1
            d = due - time.perf_counter()
            if d > 0:
                time.sleep(d)
            if t_clip is None:
                t_clip = time.perf_counter()
            rec.stdin.write(pcm.tobytes())
        got = [f for f in finals[n0:] if f[1].startswith("FINAL")]
        heard = got[0][1].split("|")[1] if got else ""
        good = bool(heard) and P.parse(heard, demo_lines.DECK) == P.parse(text, demo_lines.DECK)
        ok += good
        if got:
            lat.append((got[0][0] - (t_clip + end_s)) * 1000)
        print(f"  {mode:3} {'OK ' if good else 'BAD'} {text!r:42} heard {heard!r:42} "
              f"{lat[-1] if got else float('nan'):6.0f} ms")
    rec.kill()
    return ok, lat


def main():
    lines = demo_lines.all_lines()[:10]
    clean = [read(kokoro_tts.say(s)[1]) for s in lines]
    noises = make_noises(RATE * 120)
    for name, snr in (("quiet room", None), ("fan + hum", 5), ("people talking", 10)):
        noise, pos = noises.get(name, noises["fan + hum"]), 0
        clips, texts = [], []
        for s, c in zip(lines, clean):
            speech_idx = np.where(np.abs(c) > 0.02)[0]
            end_s = speech_idx[-1] / RATE
            c = np.concatenate([c, np.zeros(int(RATE * 2.0), np.float32)])   # 2 s more noise, no speech
            ns = noise[pos:pos + len(c)] * (0 if snr is None else rms(c[speech_idx]) / (10 ** (snr / 20)))
            pos += len(c)
            clips.append((c + ns).astype(np.float32))
            texts.append((s, end_s))
        print(f"\n== {name} at {snr} dB ==")
        res = {m: run(m, clips, texts) for m in ("raw", "ai")}
        for m, (ok, lat) in res.items():
            med = statistics.median(lat) if lat else float("nan")
            print(f"  {m:3}: {ok}/{len(clips)} correct, end-of-speech -> result median {med:.0f} ms")


if __name__ == "__main__":
    main()
