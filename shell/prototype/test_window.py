# -*- coding: utf-8 -*-
"""Verify the window actually drags and the custom buttons actually work.

Why this is a script and not "looks fine to me": -webkit-app-region: drag and
custom minimize/close buttons are exactly the kind of thing that silently does
nothing. Both are checked by observation:
  * drag    -> move the window by simulating a real mouse drag, then compare
               the window rectangle before and after
  * minimize-> click the button, then ask the OS whether the window is iconic
  * close   -> (optional) click and confirm the process disappears

ASCII-only source.
"""

import ctypes
import ctypes.wintypes as wt
import sys
import time

TITLE = "Yuuka Pet"

user32 = ctypes.WinDLL("user32", use_last_error=True)

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
SW_RESTORE = 9


def find_window(title=TITLE):
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(hwnd, lparam):
        n = user32.GetWindowTextLengthW(hwnd)
        if n:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            if buf.value == title and user32.IsWindowVisible(hwnd):
                found.append(hwnd)
        return True

    user32.EnumWindows(cb, 0)
    return found[0] if found else None


def rect_of(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def click(x, y):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.15)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.06)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def drag(x0, y0, x1, y1, steps=12):
    user32.SetCursorPos(int(x0), int(y0))
    time.sleep(0.2)
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.12)
    for i in range(1, steps + 1):
        x = x0 + (x1 - x0) * i / steps
        y = y0 + (y1 - y0) * i / steps
        user32.SetCursorPos(int(x), int(y))
        time.sleep(0.03)
    time.sleep(0.1)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.4)


def main():
    hwnd = find_window()
    if not hwnd:
        print("FAIL: window not found")
        return 2
    left, top, w, h = rect_of(hwnd)
    print("window rect before :", (left, top, w, h))

    # --- 1. drag by grabbing the middle of the window (where the character is)
    # This is the case the user reported as broken: the old build only had a
    # 26px strip at the very top registered as a drag region.
    cx, cy = left + w // 2, top + int(h * 0.45)
    drag(cx, cy, cx - 120, cy - 90)
    left2, top2, w2, h2 = rect_of(hwnd)
    print("window rect after  :", (left2, top2, w2, h2))
    moved = (left2, top2) != (left, top)
    print("drag from centre   :", "OK  moved by (%+d, %+d)" % (left2 - left, top2 - top)
          if moved else "** FAIL - window did not move **")

    # put it back so the next check uses known coordinates
    drag(left2 + w2 // 2, top2 + int(h2 * 0.45),
         left2 + w2 // 2 + 120, top2 + int(h2 * 0.45) + 90)
    left3, top3, w3, h3 = rect_of(hwnd)
    print("window rect restored:", (left3, top3, w3, h3))

    # --- 2. minimize button
    # #winbtns sits at top:8 right:8; buttons are 26x26 with a 6px gap, in DIP.
    scale = 1.2565   # matches the 578x829 capture for a 460x660 window
    btn_cy = top3 + int(21 * scale)
    btn_min_x = left3 + w3 - int((8 + 26 + 6 + 13) * scale)
    btn_close_x = left3 + w3 - int((8 + 13) * scale)
    print("min button at      :", (btn_min_x, btn_cy))
    click(btn_min_x, btn_cy)
    time.sleep(1.0)
    iconic = bool(user32.IsIconic(hwnd))
    print("minimized          :", "OK" if iconic else "** FAIL - still visible **")

    if iconic:
        user32.ShowWindow(hwnd, SW_RESTORE)
        time.sleep(0.8)
        print("restored           :", rect_of(hwnd))

    # --- 3. close button (only when explicitly asked, since it ends the session)
    if "--close" in sys.argv:
        click(btn_close_x, btn_cy)
        time.sleep(1.5)
        gone = find_window() is None
        print("closed             :", "OK" if gone else "** FAIL - still open **")

    return 0 if moved and iconic else 1


if __name__ == "__main__":
    sys.exit(main())
