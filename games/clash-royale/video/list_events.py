import json
import os
import re

d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "rec", "events.json")))
for e in d["events"]:
    if e["kind"] in ("say", "act", "battle_start", "battle_gone", "battle_end", "tap_ok", "rec_stop"):
        if e["kind"] == "act" and not re.search("DEPLOYED|NOT|did not|skipped", e["status"]):
            continue
        print(f"{e['t']:7.2f} {e['kind']:6} {e.get('text', '')}{e.get('label', '')}  {e.get('status', '')}")
print("lat:", [round(x) for x in d["lat"]])
