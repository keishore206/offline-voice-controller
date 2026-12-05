"""Click a sequence of phone points through the scrcpy mirror:  python nav.py 984,285 1.5 645,705 3"""
import io
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import screen  # noqa: E402

s = screen.Screen()
for a in sys.argv[1:]:
    if "," in a:
        x, y = map(float, a.split(","))
        sx, sy = s.to_screen(x / 1080, y / 2340)
        screen.user32.SetCursorPos(sx, sy)
        time.sleep(0.05)
        screen.user32.mouse_event(0x0002, 0, 0, 0, 0)
        time.sleep(0.09)
        screen.user32.mouse_event(0x0004, 0, 0, 0, 0)
    else:
        time.sleep(float(a))
from PIL import Image  # noqa: E402
b = subprocess.run([screen.ADB, "exec-out", "screencap", "-p"], capture_output=True).stdout
Image.open(io.BytesIO(b)).resize((360, 780)).save(os.path.join(os.environ["TEMP"], "claude", "phone_nav.png"))
