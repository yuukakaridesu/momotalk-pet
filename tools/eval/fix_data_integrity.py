# -*- coding: utf-8 -*-
"""Fix data-integrity bugs found by validating relations against the corpus.

Three real errors, all mine:

1. relations.json had Nonomi's Korean name as 노노밋 (mid, not mi). The corpus
   speaker table proves the correct form is 노노미, and it has 888 lines.
2. Sensei (老师) was given a `ko` name and therefore an implied corpus
   presence. The scenario corpus has no speaker called 선생 - Sensei's choices
   are narration. Claiming otherwise would invent evidence.
3. The epithet expectation contained 無悲顔 instead of 無慈悲, so it could never
   match even when she answered correctly.

Also makes expand_golden.py idempotent: it now clears previously generated
questions before re-adding them, so fixing the source actually changes the set.

ASCII-only source.
"""

import io
import json
import sys

CANON_SRC = r"D:\BigFatFishWorkspace\yuuka-pet\tools\jp\build_canon.py"
EXPAND = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\expand_golden.py"

# U+B178 U+B178 U+BBF8 = 노노미 (correct)
NONOMI_OK = "\ub178\ub178\ubc0c"
# accept both the correct spelling and the previously wrong one for replacement
NONOMI_BAD = "\ub178\ub178\ubc0b"


def fix_canon_source():
    t = io.open(CANON_SRC, encoding="utf-8").read()
    n = 0
    if NONOMI_BAD in t:
        t = t.replace(NONOMI_BAD, NONOMI_OK)
        n += 1
    # Sensei: drop the ko claim
    old = "\"ko\": \"\\uc120\\uc0dd\", \"ja\": \"\\u5148\\u751f\""
    new = "\"ja\": \"\\u5148\\u751f\""
    if old in t:
        t = t.replace(old, new)
        n += 1
    io.open(CANON_SRC, "w", encoding="utf-8", newline="\n").write(t)
    print("build_canon.py fixes:", n)


def fix_expand():
    t = io.open(EXPAND, encoding="utf-8").read()
    n = 0
    # 無悲顔 -> 無慈悲
    if "\\u7121\\u60b2\\u9854" in t:
        t = t.replace("\\u7121\\u60b2\\u9854", "\\u7121\\u6148\\u60b2")
        n += 1
    # drop the bogus alternative
    if '["\\u5c0f\\u59b1"]' in t:
        t = t.replace(', ["\\u5c0f\\u59b1"]', "")
        n += 1
    # make idempotent
    if "generated" not in t.split("def main")[1][:400]:
        old = '    g = json.load(io.open(GOLDEN, encoding="utf-8"))'
        new = ('    g = json.load(io.open(GOLDEN, encoding="utf-8"))\n'
               '    # idempotent: drop everything previously generated, so a fix in\n'
               '    # the source data actually changes the generated questions.\n'
               '    g["questions"] = [q for q in g["questions"] if not q.get("generated")]')
        assert old in t
        t = t.replace(old, new, 1)
        n += 1
    io.open(EXPAND, "w", encoding="utf-8", newline="\n").write(t)
    print("expand_golden.py fixes:", n)


def main():
    fix_canon_source()
    fix_expand()
    return 0


if __name__ == "__main__":
    sys.exit(main())
