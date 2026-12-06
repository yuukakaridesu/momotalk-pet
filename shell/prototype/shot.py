# -*- coding: utf-8 -*-
"""Screenshot the Yuuka prototype window and crop exactly its rectangle.

Why this exists: the Electron GUI has no console, and eyeballing a full 2560x1440
desktop screenshot is not a reliable way to judge whether a 460x660 transparent
window rendered correctly. This captures the screen and crops to the window's
known geometry, so the result can be inspected directly.

Window geometry mirrors electron/main.js:
    x = workArea.width  - WIN_W - 24
    y = workArea.height - WIN_H - 8
in DIP, multiplied by the display scale factor to reach physical pixels.

ASCII-only source.
"""

import ctypes
import os
import sys
import time

OUT_DIR = r"D:\dev\_dl"
WIN_W, WIN_H = 460, 660


def dip_to_phys():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def screen_metrics():
    """Primary display size and work area, in PHYSICAL pixels."""
    user32 = ctypes.windll.user32
    sw = user32.GetSystemMetrics(0)
    sh = user32.GetSystemMetrics(1)
    # SPI_GETWORKAREA = 0x0030
    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
    r = RECT()
    user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)
    return (sw, sh), (r.left, r.top, r.right - r.left, r.bottom - r.top)


def grab(rect, path):
    from PIL import ImageGrab
    img = ImageGrab.grab(bbox=rect, all_screens=True)
    img.save(path)
    return img


def main():
    dip_to_phys()
    (sw, sh), (wx, wy, ww, wh) = screen_metrics()
    print("screen      : %dx%d" % (sw, sh))
    print("work area   : %dx%d at (%d,%d)" % (ww, wh, wx, wy))

    # main.js places the window bottom-right using DIP values from Electron.
    # GetSystemMetrics already returns physical pixels (process is DPI aware),
    # so scale factor is 1 here; the window itself is sized in DIP, so convert.
    scale = 1.25
    w = int(WIN_W * scale)
    h = int(WIN_H * scale)
    x = wx + ww - w - int(24 * scale)
    y = wy + wh - h - int(8 * scale)
    print("window rect : %dx%d at (%d,%d)  [scale %.2f]" % (w, h, x, y, scale))

    os.makedirs(OUT_DIR, exist_ok=True)
    full = os.path.join(OUT_DIR, "screen.png")
    crop = os.path.join(OUT_DIR, "window.png")
    grab((0, 0, sw, sh), full)
    print("saved", full)
    img = grab((x, y, x + w, y + h), crop)
    print("saved", crop, img.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
