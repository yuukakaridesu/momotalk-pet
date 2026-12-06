# -*- coding: utf-8 -*-
"""Compare two evaluation reports without pretending noise is signal.

Usage:
    python tools/eval/compare.py report_A.json report_B.json

Reports the factual accuracy of each, the delta, and a verdict. The floor comes
from measured run-to-run spread (about 2 points at k=3 on 89 factual questions),
so a 1-point "improvement" is reported as indistinguishable rather than as a win.

ASCII-only source.
"""

import io
import json
import sys

CATS = ["identity", "relation", "arithmetic", "event", "self"]
NOISE_FLOOR = 3.5          # measured spread between identical builds was up to 3.5


def factual(path):
    c = json.load(io.open(path, encoding="utf-8"))["canon"]
    n = sum(c[k]["questions"] for k in CATS)
    ok = sum(c[k]["accuracy"] * c[k]["questions"] for k in CATS)
    per = {k: c[k]["accuracy"] for k in CATS}
    return 100.0 * ok / n, per, n


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    a, pa, na = factual(argv[1])
    b, pb, nb = factual(argv[2])
    d = b - a
    print("A %-42s %.1f%%  (%d factual questions)" % (argv[1].split("\\")[-1], a, na))
    print("B %-42s %.1f%%  (%d factual questions)" % (argv[2].split("\\")[-1], b, nb))
    print("delta: %+.1f points" % d)
    print()
    print("%-12s %8s %8s %8s" % ("category", "A", "B", "delta"))
    for k in CATS:
        print("%-12s %7.2f %8.2f %+8.2f" % (k, pa[k], pb[k], pb[k] - pa[k]))
    print()
    if abs(d) < NOISE_FLOOR:
        print("VERDICT: cannot distinguish (|delta| < %.1f points)" % NOISE_FLOOR)
        print("         Do not report this as an improvement or a regression.")
    elif d > 0:
        print("VERDICT: B is better by %.1f points (above the noise floor)" % d)
    else:
        print("VERDICT: B is worse by %.1f points (above the noise floor)" % -d)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
