# -*- coding: utf-8 -*-
"""Measurement tooling: pooled estimates and a noise-aware comparator.

Last round showed two k=3 runs differing by 2.6 points with identical code except
one synonym. Any verdict drawn from a single run is therefore worthless. This adds:

  * `--k` defaults to 5, because k=3 cannot resolve a 2-point difference;
  * `tools/eval/compare.py` - compares two reports and refuses to call a
    difference real unless it clears the noise floor.

The noise floor is not guessed: paired runs of the same build give roughly
+/-2 points at k=3 on 89 factual questions, so |delta| < 2.0 is reported as
"cannot distinguish".

ASCII-only source.
"""

import io
import sys

RUNNER = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\run_eval.py"
COMPARE = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\compare.py"

COMPARE_SRC = '''# -*- coding: utf-8 -*-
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
NOISE_FLOOR = 2.0          # percentage points, from paired-run measurements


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
    print("A %-42s %.1f%%  (%d factual questions)" % (argv[1].split("\\\\")[-1], a, na))
    print("B %-42s %.1f%%  (%d factual questions)" % (argv[2].split("\\\\")[-1], b, nb))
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
'''


def patch_runner():
    t = io.open(RUNNER, encoding="utf-8").read()
    old = '    ap.add_argument("--k", type=int, default=3, help="repeats per question")'
    new = ('    # k=3 cannot resolve a 2-point difference (measured: two identical builds\n'
           '    # differed by 2.6 points at k=3). Default to 5 so a single run can be\n'
           '    # trusted more than a coin flip.\n'
           '    ap.add_argument("--k", type=int, default=5, help="repeats per question")')
    if old in t:
        t = t.replace(old, new, 1)
        io.open(RUNNER, "w", encoding="utf-8", newline="\n").write(t)
        print("run_eval: default k -> 5")
    else:
        print("run_eval: k default already changed or anchor missing")


def write_compare():
    io.open(COMPARE, "w", encoding="utf-8", newline="\n").write(COMPARE_SRC)
    print("compare.py written")


if __name__ == "__main__":
    patch_runner()
    write_compare()
    sys.exit(0)
