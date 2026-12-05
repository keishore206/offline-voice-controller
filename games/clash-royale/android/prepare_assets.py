"""
Copies what the phone app needs into app/src/main/assets:
  calibration.json   arena / hand / elixir positions (from `run.bat cal`, normalised 0..1, same phone)
  cards/*.png        your 8 learned card templates (from `run.bat learn`)
  cards.json         card names, costs, types, spoken aliases (from cards.py)
  vocab.json         grammar words the offline speech model knows
  model/             Vosk small English model (offline speech, ~40 MB)
Run:  python android/prepare_assets.py      (downloads the model once)
"""
import io
import json
import os
import shutil
import sys
import urllib.request
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ASSETS = os.path.join(HERE, "app", "src", "main", "assets")
MODEL_URL = "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
MODEL_NAME = "vosk-model-small-en-us-0.15"
sys.path.insert(0, ROOT)
import cards  # noqa: E402
import parser as P  # noqa: E402

os.makedirs(os.path.join(ASSETS, "cards"), exist_ok=True)
shutil.copy(os.path.join(ROOT, "calibration.json"), os.path.join(ASSETS, "calibration.json"))
for f in os.listdir(os.path.join(ASSETS, "cards")):
    os.remove(os.path.join(ASSETS, "cards", f))
for f in os.listdir(os.path.join(ROOT, "cards")):
    if f.endswith(".png"):
        shutil.copy(os.path.join(ROOT, "cards", f), os.path.join(ASSETS, "cards", f))

with open(os.path.join(ASSETS, "cards.json"), "w") as f:
    json.dump({"cards": [[n, c, t, al] for n, (c, t, al) in cards.CARDS.items()], "slots": cards.SLOT_PHRASES}, f)

# offline speech model
model_dir = os.path.join(ASSETS, "model")
cache = os.path.join(os.path.dirname(ROOT), "cr_voice_dl", MODEL_NAME)
if not os.path.isdir(model_dir):
    if os.path.isdir(cache):
        shutil.copytree(cache, model_dir)
    else:
        print("downloading", MODEL_URL)
        z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(MODEL_URL).read()))
        tmp = os.path.join(HERE, "_model_tmp")
        z.extractall(tmp)
        shutil.move(os.path.join(tmp, MODEL_NAME), model_dir)
        shutil.rmtree(tmp)
    with open(os.path.join(model_dir, "version"), "w") as f:
        f.write(MODEL_NAME)

# grammar words the model can recognise (unknown words would be dropped with a warning)
words = set()
for p, c in cards.all_phrases():
    words |= set(p.split())
words |= set(" ".join(cards.SLOT_PHRASES).split()) | P.FILLER | P.POS_WORDS | P.SPECIAL_WORDS
words |= {"then", "and", "after", "that", "also", "next", "their", "his"}
# extra place words understood by the phone parser (CommandParser.java): "fireball the enemy centre tower", ...
words |= {"enemies", "theirs", "opponents", "them", "rival", "attack", "towers", "central", "main", "mine", "mid"}
try:
    import vosk
    vosk.SetLogLevel(-1)
    m = vosk.Model(model_dir)
    words = {w for w in words if vosk._c.vosk_model_find_word(m._handle, w.encode()) >= 0}
except ImportError:
    print("(pip install vosk to filter the vocabulary - using all words)")
with open(os.path.join(ASSETS, "vocab.json"), "w") as f:
    json.dump(sorted(words), f)
print("assets ready:", sorted(os.listdir(ASSETS)), f"{len(words)} grammar words")
