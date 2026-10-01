"""Cut 0-9 digit templates out of snips whose numbers we know, into macroribai/assets/digits/.

Run again with more (image, known numbers) pairs to make the reader even more robust.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2  # noqa: E402

from macroribai import digits, loot  # noqa: E402

T = os.path.join(os.path.dirname(digits.TEMPLATE_DIR), "..", "templates")
# (file, numbers in it top to bottom); 3-row loot areas give 3 numbers, single bars give 1
SAMPLES = [
    ("Attack_Loot_1.png", [989081, 830031, 10443]),
    ("Attack_Loot_2.png", [451573, 666471, 12538]),
    ("Attack_Loot_3.png", [1954097, 1959697, 12111]),
    ("home_gold_1.png", [19784456]),
    ("home_elixir_1.png", [3536427]),
    ("home_dark_elixir_1.png", [66436]),
]

os.makedirs(digits.TEMPLATE_DIR, exist_ok=True)
for f in os.listdir(digits.TEMPLATE_DIR):
    os.remove(os.path.join(digits.TEMPLATE_DIR, f))
count = {}
for fname, numbers in SAMPLES:
    img = cv2.imread(os.path.join(T, fname))
    crops = loot._row_crops(img) if len(numbers) == 3 else [img]
    for crop, number in zip(crops, numbers):
        mask, _ = loot._digit_mask(crop)
        gl = digits.glyphs(mask)
        text = str(number)
        if len(gl) != len(text):
            print(f"skip {fname} {number}: found {len(gl)} glyphs for {len(text)} digits")
            continue
        for (_, _, g), d in zip(gl, text):
            count[d] = count.get(d, 0) + 1
            cv2.imwrite(os.path.join(digits.TEMPLATE_DIR, f"{d}_{count[d]:03d}.png"), g)
print("templates per digit:", dict(sorted(count.items())))
missing = [d for d in "0123456789" if d not in count]
print("missing digits:", missing or "none")
