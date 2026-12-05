"""Speak every coach phrase with Kokoro and check the offline recognizer understands it."""
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, HERE)
import kokoro_tts  # noqa: E402
import demo_lines  # noqa: E402

PS = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
demo_lines.write_grammar()
rec = subprocess.Popen(PS + [os.path.join(ROOT, "sapi_listener.ps1"), demo_lines.GRAMMAR, "STDIN"],
                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
print(rec.stdout.readline().strip())
ok = 0
lines = demo_lines.all_lines()
for text in lines:
    t = time.perf_counter()
    p24, p16, dur = kokoro_tts.say(text)
    tts_ms = (time.perf_counter() - t) * 1000
    rec.stdin.write(p16 + "\n")
    rec.stdin.flush()
    out = rec.stdout.readline().strip()
    heard = out.split("|")[1] if out.startswith("FINAL") else ""
    import parser as P
    good = bool(heard) and P.parse(heard, demo_lines.DECK) == P.parse(text, demo_lines.DECK)
    ok += good
    print(f"{'OK ' if good else 'BAD'} said {text!r:45} heard {out!r}  ({dur:.2f}s audio, tts {tts_ms:.0f} ms)")
print(f"\n{ok}/{len(lines)} recognised exactly")
rec.kill()
