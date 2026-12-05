"""
Does the AI noise filter help? Mix the demo voice commands with room noise, run the offline recognizer
on the raw noisy audio and on the cleaned audio, and count commands understood exactly.
  python tests/noise_eval.py
"""
import os
import subprocess
import sys
import time
import wave

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "video"))
import denoise  # noqa: E402
import demo_lines  # noqa: E402
import kokoro_tts  # noqa: E402
import parser as P  # noqa: E402

OUT = os.path.join(ROOT, "tests", "noise_out")
os.makedirs(OUT, exist_ok=True)
RATE = 16000


def read(path):
    with wave.open(path) as w:
        a = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        assert w.getframerate() == RATE
    return a


def write(path, a):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes((np.clip(a, -1, 1) * 32767).astype(np.int16).tobytes())


def rms(a):
    return float(np.sqrt(np.mean(a * a)) + 1e-9)


def make_noises(n):
    rng = np.random.default_rng(7)
    # 1) babble: other people talking (different voices, non-command sentences), overlapped
    talk = ["So what are we having for dinner tonight, I was thinking about pizza.",
            "The traffic this morning was terrible, it took me an hour to get here.",
            "Did you watch the match yesterday, the last five minutes were crazy.",
            "I need to finish the report before the meeting on Friday afternoon.",
            "Can you pass me the charger, my phone battery is almost dead again."]
    voices = ["am_adam", "bf_emma", "am_michael", "af_bella", "bm_george"]
    tracks = []
    for i, (s, v) in enumerate(zip(talk, voices)):
        try:
            p16 = kokoro_tts.say(s, voice=v)[1]
        except Exception:
            p16 = kokoro_tts.say(s)[1]
        a = read(p16)
        a = np.tile(a, n // len(a) + 2)
        off = int(rng.integers(0, len(a) - n))
        tracks.append(a[off:off + n])
    babble = np.sum(tracks, axis=0)
    # 2) fan / AC hum: pink noise + mains hum harmonics
    white = rng.standard_normal(n + RATE).astype(np.float32)
    f = np.fft.rfftfreq(len(white), 1 / RATE)
    pink = np.fft.irfft(np.fft.rfft(white) / np.sqrt(np.maximum(f, 20)), len(white))[:n]
    t = np.arange(n) / RATE
    hum = sum(np.sin(2 * np.pi * 50 * k * t) / k for k in (1, 2, 3, 5))
    fan = pink / rms(pink) + 0.4 * hum / rms(hum)
    return {"people talking": babble / rms(babble), "fan + hum": fan / rms(fan)}


def recognize(paths):
    demo_lines.write_grammar()
    rec = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(ROOT, "sapi_listener.ps1"), demo_lines.GRAMMAR, "STDIN"],
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
    rec.stdout.readline()
    out = []
    for p in paths:
        rec.stdin.write(p + "\n")
        rec.stdin.flush()
        line = rec.stdout.readline().strip()
        out.append(line.split("|")[1] if line.startswith("FINAL") else "")
    rec.kill()
    return out


def main():
    lines = demo_lines.all_lines()
    clean = [read(kokoro_tts.say(s)[1]) for s in lines]
    total = sum(len(c) for c in clean) + RATE
    noises = make_noises(total + RATE)
    jobs = []         # (noise, snr, text, raw_path, clean_path)
    proc_t, audio_t = 0.0, 0.0
    for name, noise in noises.items():
        for snr in ((None, 10, 5, 0) if name == "people talking" else (10, 5, 0)):
            pos = 0
            for i, (s, c) in enumerate(zip(lines, clean)):
                speech = c[np.abs(c) > 0.01]
                ns = noise[pos:pos + len(c)] * (0 if snr is None else rms(speech) / (10 ** (snr / 20)))
                pos += len(c)
                noisy = c + ns
                tag = f"{name.replace(' ', '_').replace('+', '')}_{snr}dB_{i:02d}"
                if snr is None:
                    name_ = "quiet room"
                raw_p, cln_p = os.path.join(OUT, tag + "_raw.wav"), os.path.join(OUT, tag + "_ai.wav")
                write(raw_p, noisy)
                t = time.perf_counter()
                cleaned = denoise.CleanVoice().process_all(noisy)
                proc_t += time.perf_counter() - t
                audio_t += len(noisy) / RATE
                write(cln_p, cleaned)
                jobs.append(("quiet room" if snr is None else name, "-" if snr is None else snr, s, raw_p, cln_p))
    print(f"AI filter speed: {proc_t / audio_t * 1000:.0f} ms of CPU per 1 s of audio "
          f"({audio_t / proc_t:.0f}x faster than real time)\n")
    heard_raw = recognize([j[3] for j in jobs])
    heard_ai = recognize([j[4] for j in jobs])
    res = {}
    for (name, snr, s, _, _), hr, ha in zip(jobs, heard_raw, heard_ai):
        want = P.parse(s, demo_lines.DECK)
        r = res.setdefault((name, snr), [0, 0, 0])
        r[0] += bool(hr) and P.parse(hr, demo_lines.DECK) == want
        r[1] += bool(ha) and P.parse(ha, demo_lines.DECK) == want
        r[2] += 1
    print(f"{'noise':16} {'SNR':>5}  {'raw mic':>9}  {'with AI filter':>15}")
    tr = ta = tn = 0
    for (name, snr), (a, b, n) in res.items():
        print(f"{name:16} {snr:>3}dB  {a:>4}/{n:<4}  {b:>9}/{n}")
        tr, ta, tn = tr + a, ta + b, tn + n
    print(f"{'TOTAL':16} {'':>5}  {tr:>4}/{tn:<4}  {ta:>9}/{tn}   ({tr / tn:.0%} -> {ta / tn:.0%})")


if __name__ == "__main__":
    main()
