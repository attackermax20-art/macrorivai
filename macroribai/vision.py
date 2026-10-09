"""OCR helpers. EasyOCR is loaded lazily (first call takes a few seconds)."""
import re
import threading

import cv2

_reader = None
_reader_lock = threading.Lock()


def reader():
    global _reader
    with _reader_lock:
        if _reader is None:
            import easyocr
            import torch
            torch.set_num_threads(3)      # all cores for OCR starves the windows (Settings froze: "not responding")
            _reader = easyocr.Reader(["en"], gpu=False, verbose=False)
        return _reader


def _prep(crop, scale=2):
    """Upscale + grayscale; CoC text is small, OCR does much better on bigger glyphs."""
    img = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def read_text(crop):
    """All text in the crop joined left-to-right, e.g. 'Wall x25'."""
    if crop is None or crop.size == 0:
        return ""
    res = reader().readtext(_prep(crop), detail=1, paragraph=False)
    res.sort(key=lambda r: min(p[0] for p in r[0]))
    return " ".join(r[1] for r in res).strip()


def read_number(crop):
    """Digits only (commas/spaces dropped). Returns int or None."""
    if crop is None or crop.size == 0:
        return None
    res = reader().readtext(_prep(crop), detail=1, paragraph=False, allowlist="0123456789,. ")
    res.sort(key=lambda r: min(p[0] for p in r[0]))
    digits = re.sub(r"\D", "", "".join(r[1] for r in res))
    return int(digits) if digits else None
