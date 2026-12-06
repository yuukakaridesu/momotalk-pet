# -*- coding: utf-8 -*-
"""One number parser for both sides of the citation check.

Three bugs found while wiring it:
  1. arithmetic.KANJI_NUM lacked 万 and 亿, so 十万 parsed as nothing.
  2. regex text is stored as literal \\uXXXX escapes in the source, so editing the
     characters directly never matched.
  3. the reply side only looked at bare digits, so 「5万円」 (50000) was treated
     as citing "5" and rejected.

Fix: a single `all_numbers(text)` in arithmetic that handles digits, digit+unit
(万/亿/千/百) and kanji numerals, used by BOTH the fact extractor and the reply
checker. Two parsers were always going to drift.

ASCII-only source; edits match the escape text as it appears in the files.
"""

import io
import sys

ARITH = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\arithmetic.py"
CONTEXT = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\context.py"
CHECKS = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\checks.py"

OLD_RE = r'\u5341\u767e\u5343]{2,}'
NEW_RE = r'\u5341\u767e\u5343\u4e07\u4ebf]{2,}'

ALL_NUMBERS = '''
# --- one number parser, used by both the fact side and the reply side ---------
_DIGIT_UNIT = re.compile(r"(\\d[\\d,]*)\\s*([\\u4e07\\u4ebf\\u5343\\u767e])?")
_UNIT_MULT = {"\\u4e07": 10000, "\\u4ebf": 100000000,
              "\\u5343": 1000, "\\u767e": 100}


def all_numbers(text):
    """Every number in the text as an int: digits, digit+unit, and kanji numerals.

    One parser for both directions, because "10\\u4e07" on the fact side and
    "\\u5341\\u4e07" on the reply side have to compare equal.
    """
    out = set()
    if not text:
        return out
    for m in _DIGIT_UNIT.finditer(text):
        raw = m.group(1).replace(",", "")
        try:
            value = int(float(raw))
        except ValueError:
            continue
        unit = m.group(2)
        if unit:
            value *= _UNIT_MULT[unit]
        out.add(value)
    for m in KANJI_NUM.finditer(text):
        v = cn_to_int(m.group(0))
        if isinstance(v, int) and v != 0:
            out.add(v)
    return out
'''

NEW_NUMBERS_IN = '''def _numbers_in(text):
    """Numbers in a fact, via the shared parser (handles \\u4e07 units)."""
    try:
        from . import arithmetic as _arith
        return {str(n) for n in _arith.all_numbers(text)}
    except Exception:
        return set()
'''


def main():
    t = io.open(ARITH, encoding="utf-8").read()
    if OLD_RE in t:
        t = t.replace(OLD_RE, NEW_RE, 1)
        print("arithmetic: KANJI_NUM gains 万/亿")
    else:
        print("arithmetic: regex pattern not found")
    if "def all_numbers" not in t:
        anchor = "def verify_reply("
        i = t.find(anchor)
        assert i > 0, "verify_reply anchor"
        t = t[:i] + ALL_NUMBERS.lstrip("\n") + "\n\n" + t[i:]
        print("arithmetic: all_numbers added")
    io.open(ARITH, "w", encoding="utf-8", newline="\n").write(t)

    c = io.open(CONTEXT, encoding="utf-8").read()
    i = c.find("def _numbers_in(text):")
    if i > 0:
        j = c.find("def _fact_lines", i)
        assert j > i
        c = c[:i] + NEW_NUMBERS_IN + "\n\n" + c[j:]
        io.open(CONTEXT, "w", encoding="utf-8", newline="\n").write(c)
        print("context: _numbers_in delegates to all_numbers")
    else:
        print("context: _numbers_in not found")

    k = io.open(CHECKS, encoding="utf-8").read()
    i = k.find("def check_fact_citation(")
    if i > 0:
        j = k.find("\n\n", k.find('return ["recalled fact not cited', i))
        body = (
            "def check_fact_citation(lines, required_numbers=None):\n"
            '    """Flag a reply that cites none of the numbers from a retrieved fact."""\n'
            "    if not required_numbers:\n"
            "        return []\n"
            '    blob = " ".join((getattr(l, "ja", "") or "") + " "\n'
            '                    + (getattr(l, "zh", "") or "") for l in lines)\n'
            "    try:\n"
            "        from . import arithmetic as _arith\n"
            "        got = _arith.all_numbers(blob)\n"
            "    except Exception:\n"
            "        return []\n"
            "    want = set()\n"
            "    for n in required_numbers:\n"
            "        try:\n"
            "            want.add(int(n))\n"
            "        except (TypeError, ValueError):\n"
            "            pass\n"
            "    if got & want:\n"
            "        return []\n"
            '    return ["recalled fact not cited: expected one of %s"\n'
            '            % ", ".join(str(w) for w in sorted(want))]')
        k = k[:i] + body + k[j:]
        io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(k)
        print("checks: citation check uses all_numbers")
    else:
        print("checks: check_fact_citation not found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
