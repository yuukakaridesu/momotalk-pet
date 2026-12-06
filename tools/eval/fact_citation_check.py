# -*- coding: utf-8 -*-
"""Detect "the fact was recalled but the answer never cites it".

Measured failure class (from the last round):
    Q: 老师花多少钱买的变形机器人？
    A: 先生、また無駄遣いですか。今月の予算、もう残ってませんよ。   <- no number
The 10-man-yen fact was retrieved with score 12.7 and simply not used.

Scope: NUMBERS ONLY, deliberately. A number is unambiguous evidence: if the fact
says 10万 and the reply contains neither 10万 nor 十万, the answer did not carry
the fact. Noun-based citation would need semantics we cannot check mechanically,
and a wrong "you didn't cite it" verdict is worse than no check.

Flow:
  1. context.build records the numbers appearing in the top-scored retrieved
     facts (meta_out["numbers"]);
  2. engine hands them to checks.run_all(required_numbers=...);
  3. a reply that contains none of them is flagged, which triggers a retry that
     quotes the fact explicitly.

ASCII-only source.
"""

import io
import re
import sys

CONTEXT = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\context.py"
CHECKS = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\checks.py"
ENGINE = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

NUM_HELPER = '''NUM_RE = re.compile(r"\\d[\\d,]*(?:\\.\\d+)?")


def _numbers_in(text):
    """Digit numbers in a fact, normalised without thousands separators."""
    out = set()
    for m in NUM_RE.finditer(text or ""):
        raw = m.group(0).replace(",", "")
        if raw:
            out.add(raw)
    return out


'''

# context: accept a meta dict and fill it
OLD_BUILD = "def build(user_text, style_k=3):"
NEW_BUILD = "def build(user_text, style_k=3, meta_out=None):"

OLD_BLOCK = "    parts.append(_fact_lines(r.event_facts(user_text, 4)))"
NEW_BLOCK = """    fact_hits = r.event_facts(user_text, 4)
    parts.append(_fact_lines(fact_hits))
    if meta_out is not None:
        # only facts the retriever is confident about are treated as "must cite"
        strong = [rec for rec, s in fact_hits if s >= 5.0]
        nums = set()
        for rec in strong:
            nums |= _numbers_in(rec.get("fact", ""))
        meta_out["numbers"] = nums
        meta_out["facts"] = [rec.get("fact", "") for rec in strong]"""

# checks
CHECK_FN = '''

# ------------------------------------------------ facts recalled but not cited
def _digits_in(text):
    return re.findall(r"\\d[\\d,]*", text or "")


def check_fact_citation(lines, required_numbers=None):
    """Flag a reply that cites none of the numbers from a retrieved fact."""
    if not required_numbers:
        return []
    blob = " ".join((getattr(l, "ja", "") or "") + " " + (getattr(l, "zh", "") or "")
                    for l in lines)
    digits = {d.replace(",", "") for d in _digits_in(blob)}
    if digits & set(required_numbers):
        return []
    # kanji numerals count too ("十万" for 100000)
    try:
        from . import arithmetic as _arith
        kanji = _arith.kanji_numbers(blob)
        for n in required_numbers:
            try:
                if int(n) in kanji:
                    return []
            except (TypeError, ValueError):
                pass
    except Exception:
        pass
    return ["recalled fact not cited: expected one of %s"
            % ", ".join(sorted(required_numbers))]
'''


def patch_context():
    t = io.open(CONTEXT, encoding="utf-8").read()
    if "meta_out" in t:
        print("context: already patched")
        return
    assert OLD_BUILD in t, "build signature not found"
    t = t.replace(OLD_BUILD, NEW_BUILD, 1)
    assert OLD_BLOCK in t, "fact block call not found"
    t = t.replace(OLD_BLOCK, NEW_BLOCK, 1)
    anchor = "def _fact_lines(hits"
    assert anchor in t, "insert point not found"
    t = t.replace(anchor, NUM_HELPER + anchor, 1)
    io.open(CONTEXT, "w", encoding="utf-8", newline="\n").write(t)
    print("context: meta_out with required numbers")


def patch_checks():
    t = io.open(CHECKS, encoding="utf-8").read()
    if "check_fact_citation" in t:
        print("checks: already patched")
        return
    t = t.rstrip() + "\n" + CHECK_FN
    old = ('def run_all(lines, user_text, raw_text="", recent_ja=None,\n'
           "            context_text=None, session_openers=None):")
    new = ('def run_all(lines, user_text, raw_text="", recent_ja=None,\n'
           "            context_text=None, session_openers=None,\n"
           "            required_numbers=None):")
    assert old in t, "run_all signature"
    t = t.replace(old, new, 1)
    anchor = "    # 2b) does she know her own name?"
    add = ('    # 2f) did the answer carry the number from the recalled fact?\n'
           '    for _p in check_fact_citation(lines, required_numbers):\n'
           '        res.hard.append("citation: %s" % _p)\n\n' + anchor)
    assert anchor in t, "run_all anchor"
    t = t.replace(anchor, add, 1)
    io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
    print("checks: fact-citation check wired")


def patch_engine():
    t = io.open(ENGINE, encoding="utf-8").read()
    if "_ctx_numbers" in t:
        print("engine: already patched")
        return
    old = '        self._ctx_text = ""        # this turn context block, for echo check\n'
    new = (old + '        self._ctx_numbers = set()  # numbers from recalled facts\n')
    assert old in t, "state anchor"
    t = t.replace(old, new, 1)

    old2 = ("            block = context.build(user_text)")
    new2 = ("            meta = {}\n"
            "            block = context.build(user_text, meta_out=meta)\n"
            "            self._ctx_numbers = meta.get(\"numbers\") or set()")
    assert old2 in t, "context call"
    t = t.replace(old2, new2, 1)

    old3 = ("                               session_openers=self._session_openers)")
    new3 = ("                               session_openers=self._session_openers,\n"
            "                               required_numbers=self._ctx_numbers)")
    n = t.count(old3)
    assert n >= 1, "run_all call"
    t = t.replace(old3, new3)
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine: required numbers plumbed (%d sites)" % n)


if __name__ == "__main__":
    patch_context()
    patch_checks()
    patch_engine()
    sys.exit(0)
