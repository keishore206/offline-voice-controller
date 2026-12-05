"""
Edit rec/raw.mp4 + rec/events.json into the final demo MP4 (< 3 min):
  intro card (Kokoro narration) -> gameplay (phone + live panel, big captions, Kokoro voice commands)
  -> outro card with the measured stats.
  python make_video.py [--result "VICTORY 1-0"]
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kokoro_tts  # noqa: E402

REC = os.path.join(HERE, "rec")
OUTFILE = os.path.join(HERE, "CR_Voice_Controller_Demo.mp4")
MAX_LEN = 178.0
W, H = 1920, 1080

data = json.load(open(os.path.join(REC, "events.json")))
E = data["events"]
RESULT = sys.argv[sys.argv.index("--result") + 1] if "--result" in sys.argv else ""


def first(kind, default=None):
    return next((e["t"] for e in E if e["kind"] == kind), default)


says = [e for e in E if e["kind"] == "say"]
heards = [e for e in E if e["kind"] == "heard"]
acts = [e for e in E if e["kind"] == "act"]
deploys = [e for e in acts if e["status"].startswith("DEPLOYED")]
lat = data["lat"]
avg = sum(lat) / max(1, len(lat))

t_ok = first("tap_ok", 3.0)
t_start = first("battle_start", t_ok + 8)
t_gone = max([e["t"] for e in E if e["kind"] == "battle_gone"] or [first("rec_stop", 999) - 9])
t_end = min(first("battle_end", t_gone + 9), t_gone + 9.0, first("rec_stop", 9999))
med = sorted(lat)[len(lat) // 2] if lat else 0
fastest = min(lat) if lat else 0

# ------------------------------------------------------------------ narration (Kokoro)
N1 = ("This is CR Voice Controller. I play Clash Royale using only my voice, fully offline. "
      "Watch the panel on the right: it shows what it heard, my hand, my elixir, and the reaction time.")
N2 = "unused"
N3 = (f"{len(says)} voice commands, {len(lat)} cards deployed, zero screen touches. "
      f"Median reaction, {med:.0f} milliseconds. Everything ran offline.")
n1, n3 = (kokoro_tts.say(t, speed=1.0) for t in (N1, N3))
n2 = ("", "", 0.0)
INTRO = n1[2] + 1.6
OUTRO = n3[2] + 2.2

# ------------------------------------------------------------------ choose what to keep (trim idle time)
S0 = max(0.0, t_ok - 1.2)
win = [(S0, t_start + 3.0)]
for s in says:
    win.append((s["t"] - 1.0, s["t"] + s["dur"] + 2.8))
win.append((t_gone - 4.0, t_end))
win.sort()
merged = []
for a, b in win:
    a, b = max(a, S0), min(b, t_end)
    if b <= a:
        continue
    if merged and a <= merged[-1][1]:
        merged[-1] = (merged[-1][0], max(merged[-1][1], b))
    else:
        merged.append((a, b))


def keep_for(G):
    out = []
    for i, (a, b) in enumerate(merged):
        out.append((a, b))
        if i + 1 < len(merged):
            gap_end = merged[i + 1][0]
            if gap_end - b > 0:
                out.append((b, min(gap_end, b + G)))
    # merge touching
    res = []
    for a, b in out:
        if res and a <= res[-1][1] + 1e-6:
            res[-1] = (res[-1][0], max(res[-1][1], b))
        else:
            res.append((a, b))
    return res


budget = MAX_LEN - INTRO - OUTRO
lo, hi = 0.0, 400.0
for _ in range(40):
    mid = (lo + hi) / 2
    if sum(b - a for a, b in keep_for(mid)) <= budget:
        lo = mid
    else:
        hi = mid
KEEP = keep_for(lo)
GLEN = sum(b - a for a, b in KEEP)
SPEED = max(1.0, GLEN / budget)   # last resort if even no idle time is left
GOUT = GLEN / SPEED
TOTAL = INTRO + GOUT + OUTRO
print(f"gameplay raw {t_end - S0:.1f}s -> kept {GLEN:.1f}s in {len(KEEP)} pieces (max idle gap {lo:.1f}s, "
      f"speed {SPEED:.2f}) -> total {TOTAL:.1f}s")


def out_t(t):
    """raw recording time -> final video time (None if cut)."""
    acc = 0.0
    for a, b in KEEP:
        if a <= t <= b:
            return INTRO + (acc + t - a) / SPEED
        acc += b - a
    return None


# ------------------------------------------------------------------ subtitles (ASS)
def ts(t):
    t = max(0.0, t)
    return f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"


YEL, WHT, GRN, GRY, RED = "&H0033CCFF", "&H00FFFFFF", "&H0083D445", "&H00C8C4BE", "&H005C5CFF"
ass = [
    "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 2", "",
    "[V4+ Styles]",
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
    "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
    "MarginL, MarginR, MarginV, Encoding",
    f"Style: Title,Bebas Neue,170,{YEL},{YEL},&H00000000,&H00000000,0,0,0,0,100,100,4,0,1,0,6,5,0,0,0,1",
    f"Style: Head,Bebas Neue,92,{YEL},{YEL},&H00000000,&H00000000,0,0,0,0,100,100,3,0,1,0,4,7,0,0,0,1",
    f"Style: Tag,Poppins ExtraBold,30,{GRY},{GRY},&H00000000,&H00000000,0,0,0,0,100,100,2,0,1,0,0,7,0,0,0,1",
    f"Style: Label,Poppins ExtraBold,26,{YEL},{YEL},&H00000000,&H00000000,0,0,0,0,100,100,5,0,1,0,0,7,0,0,0,1",
    f"Style: Cmd,Poppins Black,74,{YEL},{WHT},&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,5,3,7,0,0,0,1",
    f"Style: Res,Poppins ExtraBold,46,{GRN},{GRN},&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,4,0,7,0,0,0,1",
    f"Style: Small,Poppins ExtraBold,28,{GRY},{GRY},&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,0,0,7,0,0,0,1",
    f"Style: Narr,Poppins Black,50,{YEL},{WHT},&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,5,3,2,0,0,0,1",
    f"Style: Big,Poppins Black,60,{WHT},{WHT},&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,4,5,0,0,0,1",
    "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
]


def add(start, end, style, text, layer=0):
    ass.append(f"Dialogue: {layer},{ts(start)},{ts(end)},{style},,0,0,0,,{text}")


def karaoke(text, dur, per_line=3, upper=True):
    words = text.split()
    total = sum(len(w) + 1 for w in words)
    out, cs_used = [], 0
    for i, w in enumerate(words):
        cs = int(round(dur * 100 * (len(w) + 1) / total))
        out.append(f"{{\\kf{cs}}}{w.upper() if upper else w}")
        if (i + 1) % per_line == 0 and i + 1 < len(words):
            out.append("\\N")
        else:
            out.append(" ")
    return "".join(out).strip()


POP = "{\\fad(120,150)\\t(0,120,\\fscx104\\fscy104)\\t(120,220,\\fscx100\\fscy100)}"
LX = 70

# intro card
add(0.15, INTRO, "Title", "{\\fad(250,250)\\pos(960,380)}CR VOICE CONTROLLER")
add(0.5, INTRO, "Big", "{\\fad(300,250)\\pos(960,520)\\fs46\\c" + WHT + "}Play Clash Royale with your voice")
add(0.8, INTRO, "Tag", "{\\an5\\fad(300,250)\\pos(960,600)}100% OFFLINE  ·  WINDOWS SPEECH  ·  OPENCV  ·  SCRCPY")
half = len(N1.split(". ")[0] + N1.split(". ")[1]) / len(N1)   # two caption blocks for the long intro line
s1 = ". ".join(N1.split(". ")[:2]) + "."
s2 = ". ".join(N1.split(". ")[2:])
d1 = n1[2] * len(s1) / len(N1)
add(0.3, 0.3 + d1, "Narr", "{\\pos(960,930)}" + karaoke(s1, d1, per_line=8, upper=False))
add(0.3 + d1, INTRO - 0.3, "Narr", "{\\pos(960,930)}" + karaoke(s2, n1[2] - d1, per_line=8, upper=False))

# gameplay: persistent header + labels
g0, g1 = INTRO, INTRO + GOUT
add(g0, g1, "Head", f"{{\\pos({LX},52)}}CR VOICE CONTROLLER")
add(g0, g1, "Tag", f"{{\\pos({LX},150)}}LIVE DEMO  ·  TRAINING CAMP  ·  100% OFFLINE")
add(g0, g1, "Label", f"{{\\pos({LX},300)}}VOICE COMMAND  ·  KOKORO FEMALE VOICE")

# loading narration (between OK tap and the first command)
nt = out_t(t_ok + 1.2)
first_say = min([out_t(s["t"]) for s in says if out_t(s["t"]) is not None] or [g1])
if nt is not None:
    add(nt - 1.4, min(nt + 3.5, first_say - 0.1), "Res",
        f"{{\\fad(100,200)\\pos({LX},560)}}{{\\c{WHT}}}OK CLICKED  ·  TRAINING CAMP STARTING")

# per command
n_cmd = 0
dep_ms = []
for i, s in enumerate(says):
    t = out_t(s["t"])
    if t is None:
        continue
    n_cmd += 1
    nxt = out_t(says[i + 1]["t"]) if i + 1 < len(says) else None
    end = (nxt - 0.05) if nxt else min(t + s["dur"] + 6.0, g1)
    add(t, end, "Cmd", f"{{\\pos({LX},350)}}{POP}" + karaoke(s["text"], s["dur"], per_line=3))
    h = next((x for x in heards if x["said"] == s["text"] and x["t"] >= s["t"] - 0.01), None)
    if h:
        ht = out_t(h["t"])
        if ht is not None:
            txt = f'heard: “{h["text"]}”   ·   confidence {h["conf"]:.2f}' if h["text"] else "not recognised"
            add(ht, end, "Small", f"{{\\fad(100,150)\\pos({LX},690)}}{txt}")
    # deploys belonging to this command
    lines = []
    for d in deploys:
        if s["t"] <= d["t"] < (says[i + 1]["t"] if i + 1 < len(says) else 1e9):
            dt = out_t(d["t"])
            m = re.search(r"(\d+) ms", d["status"])
            card = d["label"].split(" -> ")[0].upper()
            if dt is not None and m:
                dep_ms.append(int(m.group(1)))
                how = "  (mouse missed · USB retry)" if "(usb)" in d["status"] else ""
                lines.append((dt, f"{card} DEPLOYED  ·  {m.group(1)} ms{{\\fs30}}{how}"))
    for k, (dt, txt) in enumerate(lines):
        add(dt, end, "Res", f"{{\\fad(80,150)\\pos({LX},{760 + 62 * k})}}{POP}{txt}")
    for d in acts:
        if s["t"] <= d["t"] < (says[i + 1]["t"] if i + 1 < len(says) else 1e9) and \
                ("NOT IN HAND" in d["status"] or "did not" in d["status"]):
            dt = out_t(d["t"])
            if dt is not None:
                add(dt, end, "Res", f"{{\\pos({LX},760)\\c{RED}}}{d['status'][:40]}")
    # running stats
    stat_end = nxt if nxt else g1
    if dep_ms:
        add(t, stat_end, "Small",
            f"{{\\pos({LX},980)\\c{WHT}}}VOICE COMMANDS {n_cmd}   ·   CARDS DEPLOYED {len(dep_ms)}   ·   SCREEN TOUCHES 0")

# outro card
o0 = g1
add(o0 + 0.1, TOTAL, "Title", "{\\fad(250,300)\\pos(960,250)\\fs120}" + f"{len(lat)} / {len(says)} DEPLOYED")
stats = [(f"{len(says)}", "VOICE COMMANDS"), (f"{med:.0f} ms", "MEDIAN REACTION"),
         (f"{fastest:.0f} ms", "FASTEST"), ("0", "SCREEN TOUCHES")]
if RESULT:
    add(o0 + 0.6, TOTAL, "Tag", "{\\an5\\fad(300,300)\\pos(960,740)}" + RESULT)
for k, (big, small) in enumerate(stats):
    x = 300 + k * 440
    add(o0 + 0.4 + 0.15 * k, TOTAL, "Big", f"{{\\fad(200,300)\\pos({x},500)\\fs96\\c{YEL}}}{big}")
    add(o0 + 0.4 + 0.15 * k, TOTAL, "Tag", f"{{\\an5\\fad(200,300)\\pos({x},590)}}{small}")
add(o0 + 0.3, TOTAL - 0.2, "Narr", "{\\pos(960,930)}" + karaoke(N3, n3[2], per_line=8, upper=False))
add(o0 + 0.8, TOTAL, "Tag", "{\\an5\\fad(300,300)\\pos(960,680)}CR VOICE CONTROLLER  ·  PS-AI-01  ·  CLASH OF COMMITS")

with open(os.path.join(HERE, "subs.ass"), "w", encoding="utf-8") as f:
    f.write("\n".join(ass) + "\n")

# ------------------------------------------------------------------ video + audio with ffmpeg
px, py, pw, ph = data["phone_rect"]
ox, oy, ow, oh = data["overlay_rect"]
SC = 1000 / ph                           # phone fills 1000 px of height
PW2 = int(pw * SC) // 2 * 2
OW2, OH2 = int(ow * SC) // 2 * 2, int(oh * SC) // 2 * 2
GAPX = 26
BX = W - 50 - (PW2 + GAPX + OW2)         # gameplay block sits on the right
PXo, OXo = BX, BX + PW2 + GAPX

parts = []
for k, (a, b) in enumerate(KEEP):
    parts.append(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[s{k}]")
cat = "".join(f"[s{k}]" for k in range(len(KEEP))) + f"concat=n={len(KEEP)}:v=1:a=0,setpts=(PTS-STARTPTS)/{SPEED:.4f},fps=30[g]"
vf = ";".join(parts + [cat]) + ";"
vf += "[g]split[ga][gb];"
vf += f"[ga]crop={pw}:{ph}:{px}:{py},scale={PW2}:1000,setpts=PTS+{INTRO:.3f}/TB[ph];"
vf += f"[gb]crop={ow}:{oh}:{ox}:{oy},scale={OW2}:{OH2},setpts=PTS+{INTRO:.3f}/TB[ov];"
vf += f"color=c=0x101218:s={W}x{H}:r=30:d={TOTAL:.3f}[bg];"
vf += f"[bg]drawbox=x={PXo - 8}:y=32:w={PW2 + 16}:h=1016:color=0x2a2d38:t=fill:enable='between(t,{INTRO:.2f},{INTRO + GOUT:.2f})'[bg2];"
vf += f"[bg2][ph]overlay=x={PXo}:y=40:eof_action=pass[b1];"
vf += f"[b1][ov]overlay=x={OXo}:y=40:eof_action=pass[b2];"
vf += "[b2]subtitles=subs.ass:fontsdir=fonts[v]"

# audio: Kokoro clips at their final times
clips = [(n1[0], 0.3), (n3[0], o0 + 0.3)]
for s in says:
    t = out_t(s["t"])
    if t is not None:
        clips.append((s["wav"], t))
inputs = ["-i", os.path.join(REC, "raw.mp4")]
af = []
for k, (wav, t) in enumerate(clips):
    inputs += ["-i", wav]
    af.append(f"[{k + 1}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={int(t * 1000)}:all=1[a{k}]")
af.append("".join(f"[a{k}]" for k in range(len(clips))) +
          f"amix=inputs={len(clips)}:normalize=0:dropout_transition=0,apad,atrim=0:{TOTAL:.3f}[a]")
fc = vf + ";" + ";".join(af)
with open(os.path.join(HERE, "filter.txt"), "w", encoding="utf-8") as f:
    f.write(fc)
cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-stats", *inputs,
       "-/filter_complex", "filter.txt", "-map", "[v]", "-map", "[a]",
       "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-t", f"{TOTAL:.3f}", "-movflags", "+faststart", OUTFILE]
print("rendering", len(clips), "voice clips ...")
subprocess.run(cmd, cwd=HERE, check=True)
print("saved", OUTFILE, f"({TOTAL:.1f} s)")
