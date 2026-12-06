# -*- coding: utf-8 -*-
"""Type a message into the running Yuuka Pet window, as a user would.

Why clipboard + SendKeys instead of driving the page directly: the earlier
verification used Electron's executeJavaScript hook, which proves the page works
but NOT that the shipped launcher path works. This acts on the real window:
focus it, paste, press Enter.

The window has no title bar and is always-on-top; it is located by its title
from the main.js BrowserWindow html <title>.

ASCII-only source.
"""

import ctypes
import ctypes.wintypes as wt
import os
import sys
import time

OUT = r"D:\dev\_dl\chat_probe.png"
TITLE = "Yuuka Pet"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# HGLOBAL is a pointer-sized handle. Without explicit prototypes ctypes treats
# the return as a C int and overflows on 64-bit ("int too long to convert").
kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE


def find_window(title):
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


def main():
    text = sys.argv[1] if len(sys.argv) > 1 else "\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002"
    hwnd = find_window(TITLE)
    if not hwnd:
        print("window not found: %r" % TITLE)
        return 2
    print("window handle:", hwnd)

    # put the message on the clipboard
    CF_UNICODETEXT = 13
    GMEM_MOVEABLE = 0x0002
    user32.OpenClipboard(None)
    user32.EmptyClipboard()
    data = ctypes.create_unicode_buffer(text)
    size = ctypes.sizeof(data)
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
    p = kernel32.GlobalLock(h)
    ctypes.memmove(p, data, size)
    kernel32.GlobalUnlock(h)
    user32.SetClipboardData(CF_UNICODETEXT, h)
    user32.CloseClipboard()
    print("clipboard set")

    user32.ShowWindow(hwnd, 9)          # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.8)

    # Click the input box before pasting.
    #
    # Why: SetForegroundWindow is frequently REFUSED by Windows when the caller
    # is not already the foreground process, and a refused call is silent - the
    # paste then goes nowhere and the window looks dead. A real mouse click at
    # the input achieves focus regardless, and it is what a user does anyway.
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    click_x = rect.left + 120
    click_y = rect.bottom - 55
    user32.SetCursorPos(int(click_x), int(click_y))
    time.sleep(0.2)
    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
    user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    time.sleep(0.5)

    # Ctrl+V then Enter
    VK_CONTROL, VK_V, VK_RETURN = 0x11, 0x56, 0x0D
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(VK_V, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(VK_V, 0, 2, 0)
    user32.keybd_event(VK_CONTROL, 0, 2, 0)
    time.sleep(0.6)
    user32.keybd_event(VK_RETURN, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(VK_RETURN, 0, 2, 0)
    print("pasted and pressed Enter")

    # capture TWICE: early (subtitle should already be up, audio still being
    # made) and late (after playback finishes). This is what proves the
    # streaming change actually helped.
    from PIL import ImageGrab
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    rect = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    box = (rect.left, rect.top, rect.right, rect.bottom)
    print("window rect:", box)

    for label, delay in (("early", 4.0), ("late", 12.0)):
        time.sleep(delay)
        img = ImageGrab.grab(bbox=box, all_screens=True)
        path = OUT.replace(".png", "_%s.png" % label)
        img.save(path)
        print("saved", path, img.size)
    return 0


if __name__ == "__main__":
    sys.exit(main())
