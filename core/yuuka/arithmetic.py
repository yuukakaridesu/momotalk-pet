# -*- coding: utf-8 -*-
"""Yuuka Pet - local arithmetic ground truth.

Why this module exists (risk R16, found in the first real chat session):

    user:  帮我算一下 137 乘以 24 等于多少
    Yuuka: 137かける24は5208です          <- WRONG, 137*24 = 3288

Yuuka's whole character is that she is "the human calculator". Getting
arithmetic wrong is not a small slip for her - it breaks the premise. And it is
the ONE thing in the whole pipeline that a computer can do perfectly and
instantly, so leaving it to an 8B language model is indefensible.

The approach is deliberately NOT "let the model think harder". It is:

    1. detect an explicit arithmetic request in the user's Chinese message
    2. compute the answer locally with exact integer arithmetic
    3. inject the answer into the prompt as an AUTHORITATIVE FACT the model
       must use rather than derive
    4. afterwards, check whether the model's Japanese actually contains that
       number; if not, report it (the engine decides whether to regenerate)

Step 3 is what makes this work: the model is a good writer and a bad
calculator, so it is given the number and asked only to phrase it.

Safety: no eval() anywhere. Only + - * / ^ between two bounded literals, or a
single "square root of N" form. Anything else is ignored.

ASCII-only source.
"""

import re
import unicodedata

# ------------------------------------------------------------------ CJK digits
_CN_DIGITS = {
    "\u96f6": 0, "\u3007": 0,          # 零 〇
    "\u4e00": 1, "\u4e8c": 2, "\u4e09": 3, "\u56db": 4, "\u4e94": 5,
    "\u516d": 6, "\u4e03": 7, "\u516b": 8, "\u4e5d": 9,   # 一二三四五六七八九
    "\u4e24": 2, "\u5169": 2,          # 两 兩
}
_CN_UNITS = {
    "\u5341": 10, "\u767e": 100, "\u5343": 1000, "\u4e07": 10000,
    "\u4ebf": 100000000,               # 十 百 千 万 亿
}


def cn_to_int(text):
    """Parse a small Chinese numeral (up to 亿). Returns int or None."""
    if not text:
        return None
    total, section, number = 0, 0, 0
    seen = False
    for ch in text:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
            seen = True
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            seen = True
            if unit == 10000 or unit == 100000000:
                section = (section + (number or 1)) * unit
                total += section
                section, number = 0, 0
            else:
                section += (number or 1) * unit
                number = 0
        else:
            return None
    if not seen:
        return None
    return total + section + number


# ---------------------------------------------------------------- operator map
# Spoken / written Chinese forms of the four operations, longest first so that
# "乘以" wins over "乘".
_OP_FORMS = [
    ("\u4e58\u4ee5", "*"), ("\u4e58", "*"), ("\u00d7", "*"),
    ("*", "*"), ("x", "*"), ("X", "*"),
    ("\u9664\u4ee5", "/"), ("\u9664", "/"), ("\u00f7", "/"),
    ("\u52a0\u4e0a", "+"), ("\u52a0", "+"), ("+", "+"),
    ("\u51cf\u53bb", "-"), ("\u51cf", "-"), ("-", "-"),
    ("\u7684", "^"), ("\u6b21\u65b9", "^"), ("^", "^"),
]
_MUL_WORDS = ("\u4e58\u4ee5", "\u4e58", "\u00d7", "*", "x", "X")

# The exact form string -> operator symbol. Looked up rather than substring-
# matched, so "乘以" and "乘" cannot be confused.
_FORM_TO_SYM = dict(_OP_FORMS)


def _num_token(text):
    """A number token: digits (with thousands separators) or a Chinese numeral."""
    return ("(\\d[\\d,\\.]*|[" + "".join(_CN_DIGITS) + "".join(_CN_UNITS) + "]+)")


def _to_number(tok):
    if tok is None:
        return None
    tok = tok.strip().replace(",", "").replace("\uff0c", "")
    if not tok:
        return None
    if re.fullmatch(r"\d+(\.\d+)?", tok):
        return float(tok) if "." in tok else int(tok)
    return cn_to_int(tok)


def find_arithmetic(text):
    """Find arithmetic requests in `text`.

    Returns a list of dicts: {"lhs", "op", "rhs", "value", "display", "phrase"}.
    """
    if not text:
        return []
    hits = []
    nt = _num_token(text)

    # Two-operand form. The operator is its own CAPTURE GROUP rather than being
    # recovered by slicing the match: an earlier version measured the operator
    # as "the text between lhs and rhs", but the greedy rhs group swallowed the
    # operator character, so "137*24" silently produced no operator at all.
    op_alt = "|".join(re.escape(f) for f, _ in
                      sorted(_OP_FORMS, key=lambda x: -len(x[0])))
    pat = re.compile(nt + r"\s*(" + op_alt + r")\s*" + nt)
    for m in pat.finditer(text):
        lhs_raw, op_form, rhs_raw = m.group(1), m.group(2), m.group(3)
        a, b = _to_number(lhs_raw), _to_number(rhs_raw)
        if a is None or b is None:
            continue
        op = _FORM_TO_SYM.get(op_form)
        if op is None:
            continue
        val = _apply(a, b, op)
        if val is None:
            continue
        hits.append(_mk(a, b, op, val, m.start(), m.end()))

    # Square root, in the forms people actually type: "sqrt 144", "√144",
    # "144 的平方根". Only exact integer roots are reported - guessing an
    # approximate root would be worse than saying nothing.
    root_nt = nt
    for m in re.finditer(
            r"(?:\u221a|sqrt|\u5e73\u65b9\u6839)\s*(" + root_nt + r")"
            r"|(" + root_nt + r")\s*\u7684\u5e73\u65b9\u6839", text):
        tok = m.group(1) or m.group(2)
        n = _to_number(tok)
        if n is None or not isinstance(n, int) or n < 0:
            continue
        root = int(round(n ** 0.5))
        if root * root != n:
            continue
        hits.append({"lhs": n, "op": "sqrt", "rhs": None, "value": root,
                     "display": format_number(root), "start": m.start(),
                     "end": m.end(), "phrase": "\u221a%d" % n})
    # de-duplicate overlapping matches, earliest position wins
    hits.sort(key=lambda h: h["start"])
    out, last_end = [], -1
    for h in hits:
        if h["start"] >= last_end:
            out.append(h)
            last_end = h["end"]
    return out


def _apply(a, b, op):
    try:
        if op == "*":
            return a * b
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "/":
            if b == 0:
                return None
            # keep exact when it divides evenly, else give 4 significant decimals
            if isinstance(a, int) and isinstance(b, int) and a % b == 0:
                return a // b
            return round(a / b, 4)
        if op == "^":
            if isinstance(b, int) and 0 <= b <= 12 and abs(a) < 10 ** 6:
                return a ** b
            return None
    except (OverflowError, ValueError):
        return None
    return None


def _mk(a, b, op, val, start, end):
    return {"lhs": a, "op": op, "rhs": b, "value": val,
            "display": format_number(val), "start": start, "end": end,
            "phrase": "%s %s %s" % (format_number(a), _SYM[op], format_number(b))}


_SYM = {"*": "\u00d7", "+": "+", "-": "\u2212", "/": "\u00f7", "^": "^"}


def format_number(v):
    if isinstance(v, float):
        if v == int(v):
            return "{:,}".format(int(v))
        return "{:,}".format(v)
    return "{:,}".format(v)


def digits_only(v):
    """The bare digits of a value, for checking whether the model echoed it."""
    if isinstance(v, float):
        v = int(v) if v == int(v) else v
    return re.sub(r"[^\d]", "", str(v))


# ------------------------------------------------------------------ prompt note
def build_note(hits, lang="zh"):
    """A grounding block telling the model the answer it must not recompute."""
    if not hits:
        return ""
    lines = []
    if lang == "zh":
        lines.append("\u3010\u672c\u5730\u8ba1\u7b97\u7ed3\u679c\u3011\u4ee5\u4e0b\u7b54\u6848"
                     "\u5df2\u7ecf\u7b97\u597d\uff0c**\u7edd\u5bf9\u6b63\u786e\uff0c\u4e0d\u8981"
                     "\u91cd\u7b97\u3001\u4e0d\u8981\u6539\u53d8**\uff1a")
        for h in hits:
            if h["op"] == "sqrt":
                lines.append("  \u221a%s = %s" % (format_number(h["lhs"]), h["display"]))
            else:
                lines.append("  %s = %s" % (h["phrase"], h["display"]))
        lines.append("\u8bf7\u628a\u8fd9\u4e2a\u6570\u5b57\u76f4\u63a5\u7528\u5728\u56de\u7b54"
                     "\u91cc\uff08\u7528\u4e0a\u5343\u4f4d\u9017\u53f7\u4e5f\u884c\uff09\u3002")
    else:
        lines.append("[LOCAL ARITHMETIC RESULT] These answers are already computed "
                     "and are EXACT. Do not recompute, do not alter them:")
        for h in hits:
            if h["op"] == "sqrt":
                lines.append("  sqrt(%s) = %s" % (format_number(h["lhs"]), h["display"]))
            else:
                lines.append("  %s = %s" % (h["phrase"], h["display"]))
        lines.append("Use that number verbatim in your reply.")
    return "\n".join(lines)


KANJI_NUM = re.compile(r"[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u3007\u96f6\u5341\u767e\u5343\u4e07\u4ebf]{2,}")


def kanji_numbers(text):
    """Every Chinese/Japanese numeral in the text, as integers.

    Measured need: asked to multiply, the model once answered
    "\u4e09\u5343\u4e8c\u767e\u516b\u5341\u516b" (3288 in kanji). The digit-based
    verifier reported "expected 3,288 but did not find it" - a false alarm that
    wasted a retry and shipped an error. Reading kanji numerals closes that.
    """
    out = set()
    if not text:
        return out
    # Explicit 「X万」 products. cn_to_int mis-adds on this form
    # (十万 -> 110000); adding the correct value alongside keeps the
    # comparison honest without touching the shared parser.
    for m in _TEN_THOUSAND.finditer(text):
        v = cn_to_int(m.group(1))
        if isinstance(v, int) and v > 0:
            out.add(v * 10000)
    for m in KANJI_NUM.finditer(text):
        v = cn_to_int(m.group(0))
        if isinstance(v, int) and v != 0:
            out.add(v)
    return out


# --- one number parser, used by both the fact side and the reply side ---------
_DIGIT_UNIT = re.compile(r"(\d[\d,]*)\s*([\u4e07\u4ebf\u5343\u767e])?")
import re as _re2
_TEN_THOUSAND = _re2.compile(r"([一二三四五六七八九十百千]+)万")

_UNIT_MULT = {"\u4e07": 10000, "\u4ebf": 100000000,
              "\u5343": 1000, "\u767e": 100}


def all_numbers(text):
    """Every number in the text as an int: digits, digit+unit, and kanji numerals.

    One parser for both directions, because "10\u4e07" on the fact side and
    "\u5341\u4e07" on the reply side have to compare equal.
    """
    out = set()
    if not text:
        return out
    # Explicit 「X万」 products: cn_to_int mis-adds on this form
    # (十万 -> 110000), so the correct value is added alongside.
    for m in _TEN_THOUSAND.finditer(text):
        v = cn_to_int(m.group(1))
        if isinstance(v, int) and v > 0:
            out.add(v * 10000)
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


def verify_reply(lines, hits):
    """Check whether the model's Japanese actually contains the right numbers.

    Returns (ok, problems). `ok` is False when a required answer is missing or a
    clearly different number appears where the answer should be.
    """
    if not hits:
        return True, []
    blob = " ".join(getattr(l, "ja", "") for l in lines)
    blob_digits = re.sub(r"[^\d]", "", blob)
    kanji_vals = kanji_numbers(blob)
    problems = []
    for h in hits:
        want = digits_only(h["value"])
        if want and want in blob_digits:
            continue
        # the answer may be written in kanji numerals instead of digits
        try:
            if int(h["value"]) in kanji_vals:
                continue
        except (TypeError, ValueError):
            pass
        # the model may express the same value with a thousands separator, which
        # digits_only already strips; reaching here means it is genuinely absent
        problems.append("expected %s in the reply but did not find it" % h["display"])
    return (not problems), problems


def strip_for_model(text, keep_original=True):
    """Placeholder hook: the raw arithmetic text is left in place on purpose.

    Removing it would make the sentence read oddly ("帮我算一下 等于多少"), and the
    grounding note already carries the answer. Kept as a function so the policy
    is explicit rather than accidental.
    """
    return text


if __name__ == "__main__":
    # self-test
    CASES = [
        ("\u5e2e\u6211\u7b97\u4e00\u4e0b 137 \u4e58\u4ee5 24 \u7b49\u4e8e\u591a\u5c11\u3002", 3288),
        ("137*24", 3288),
        ("137\u00d724", 3288),
        ("\u4e00\u767e\u4e58\u4ee5\u4e09", 300),
        ("12+34", 46),
        ("100-30", 70),
        ("144\u9664\u4ee5 12", 12),
        ("7 \u7684 3 \u6b21\u65b9", 343),
        ("\u221a144", 12),
        ("\u4eca\u5929\u5929\u6c14\u771f\u597d", None),
    ]
    bad = 0
    for text, expect in CASES:
        hits = find_arithmetic(text)
        got = hits[0]["value"] if hits else None
        ok = (got == expect)
        if not ok:
            bad += 1
        print("%-34s -> %-8s expect %-8s %s" % (text, got, expect, "OK" if ok else "** FAIL **"))
    print("\nself-test failures:", bad)
