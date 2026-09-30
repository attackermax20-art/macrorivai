"""Quick check: is LDPlayer reachable over ADB? Saves a screenshot to debug/."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402

from macroribai import config  # noqa: E402
from macroribai.adb import Adb  # noqa: E402

adb = Adb()
print("adb:", adb.adb_path, "| device:", adb.device)
if not adb.is_connected():
    print("NOT CONNECTED. Buksan ang LDPlayer at i-enable ang ADB debugging (Settings > Other settings).")
    sys.exit(1)
img = adb.screenshot()
h, w = img.shape[:2]
out = os.path.join(config.ROOT, "debug", "adb_check.png")
cv2.imwrite(out, img)
print(f"OK - screen {w}x{h}, saved {out}")
if (w, h) != (config.get("screen_w"), config.get("screen_h")):
    print(f"WARNING: expected {config.get('screen_w')}x{config.get('screen_h')}. I-set ang LDPlayer resolution.")
