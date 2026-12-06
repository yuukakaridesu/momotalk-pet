# -*- coding: utf-8 -*-
# Test that the Japanese G2P frontend works and that numpy stayed below 2.0.
# All non-ASCII is built from codepoints so the file stays pure ASCII.
import sys


def u(*codes):
    return "".join(chr(c) for c in codes)


KONNICHIWA = u(0x3053, 0x3093, 0x306B, 0x3061, 0x306F)
SENSEI_LINE = u(
    0x5148, 0x751F, 0x3001, 0x307E, 0x305F, 0x7121, 0x99C4, 0x9063, 0x3044,
    0x3067, 0x3059, 0x304B, 0x3002,
)

print("python:", sys.version.split()[0])

import numpy
print("numpy :", numpy.__version__)
assert not numpy.__version__.startswith("2."), "numpy must stay below 2.0 for numba"

import pyopenjtalk
print("pyopenjtalk:", getattr(pyopenjtalk, "__version__", "?"))
print("g2p(konnichiwa) :", pyopenjtalk.g2p(KONNICHIWA))
print("g2p(sensei line):", pyopenjtalk.g2p(SENSEI_LINE))

try:
    labels = pyopenjtalk.make_label(pyopenjtalk.run_frontend(SENSEI_LINE))
    print("make_label      : %d label(s), first=%r" % (len(labels), labels[0] if labels else None))
except Exception as exc:
    print("make_label FAILED:", type(exc).__name__, exc)

print("RESULT: pyopenjtalk OK")
