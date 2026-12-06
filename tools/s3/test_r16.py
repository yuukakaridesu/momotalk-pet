# -*- coding: utf-8 -*-
"""Regression test for R16: arithmetic ground truth + address assertion.

Every case here comes from a REAL observed failure in the first chat session,
or is a deliberate negative control that must NOT fire.

ASCII-only source.
"""

import os
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, os.path.join(REPO, "core"))

from yuuka import arithmetic                      # noqa: E402
from yuuka import checks                          # noqa: E402
from yuuka.contract import Line                   # noqa: E402


def L(ja, zh="x"):
    return Line(ja, zh, "neutral", "idle", "at_user")


def jp(*codes):
    return "".join(chr(c) for c in codes)


# --------------------------------------------------------------- real failures
# "137かける24は5208です" - the WRONG answer actually produced
WRONG_MATH = jp(0x0031, 0x0033, 0x0037, 0x304B, 0x3051, 0x308B, 0x0032, 0x0034,
                0x306F, 0x0035, 0x0032, 0x0030, 0x0038, 0x3067, 0x3059, 0x3002)
# "137かける24は3288ですね" - correct
RIGHT_MATH = jp(0x0031, 0x0033, 0x0037, 0x304B, 0x3051, 0x308B, 0x0032, 0x0034,
                0x306F, 0x0033, 0x0032, 0x0038, 0x0038, 0x3067, 0x3059, 0x306D,
                0x3002)
# "また無駄遣いですか、優香さん！" - called the USER "Yuuka". The real bug.
CALLS_USER_YUUKA = jp(0x307E, 0x305F, 0x7121, 0x99C4, 0x9063, 0x3044, 0x3067,
                      0x3059, 0x304B, 0x3001, 0x512A, 0x9999, 0x3055, 0x3093,
                      0xFF01)
# "先生、また無駄遣いですか？" - correct address
CORRECT_ADDRESS = jp(0x5148, 0x751F, 0x3001, 0x307E, 0x305F, 0x7121, 0x99C4,
                     0x9063, 0x3044, 0x3067, 0x3059, 0x304B, 0xFF1F)
# "優香はそうは思いません" - third-person self mention (soft, not hard)
SELF_THIRD_PERSON = jp(0x512A, 0x9999, 0x306F, 0x305D, 0x3046, 0x306F, 0x601D,
                       0x3044, 0x307E, 0x305B, 0x3093, 0x3002)
# filler-only line actually produced by the model
FILLER_ONLY = jp(0x305D, 0x3001, 0x5148, 0x751F, 0xFF01, 0x305D, 0x3093, 0x306A,
                 0x3053, 0x3068, 0x2026)
# a stammer followed by real content - must NOT be flagged
STAMMER_THEN_CONTENT = jp(0x305D, 0x3001, 0x5148, 0x751F, 0xFF01, 0x305D, 0x3093,
                          0x306A, 0x3053, 0x3068, 0x3092, 0x3057, 0x3066, 0x306F,
                          0x3044, 0x3051, 0x307E, 0x305B, 0x3093, 0x3088, 0x3002)

USER_MUL = "\u5e2e\u6211\u7b97\u4e00\u4e0b 137 \u4e58\u4ee5 24 \u7b49\u4e8e\u591a\u5c11\u3002"
USER_PLAIN = "\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002"


def main():
    print("=" * 74)
    print("R16 REGRESSION TEST")
    print("=" * 74)
    fails = 0

    def check(label, got, want):
        nonlocal fails
        ok = (got == want)
        if not ok:
            fails += 1
        print("  %-52s got=%-6s want=%-6s %s"
              % (label, got, want, "OK" if ok else "** FAIL **"))

    # ---- 1. arithmetic detection
    print("\n[1] arithmetic detection")
    check("137*24 found", len(arithmetic.find_arithmetic("137*24")), 1)
    check("137 x 24 (kanji) found", len(arithmetic.find_arithmetic(USER_MUL)), 1)
    check("no arithmetic in plain chat",
          len(arithmetic.find_arithmetic(USER_PLAIN)), 0)
    h = arithmetic.find_arithmetic(USER_MUL)[0]
    check("value is 3288", h["value"], 3288)

    # ---- 2. wrong answer must be caught
    print("\n[2] wrong answer is caught (the real bug)")
    r = checks.run_all([L(WRONG_MATH)], USER_MUL)
    check("hard problems > 0", len(r.hard) > 0, True)
    print("      -> %s" % (r.hard[0] if r.hard else "(none)"))

    # ---- 3. correct answer must NOT be flagged  (false-positive guard)
    print("\n[3] correct answer is NOT flagged (false-positive guard)")
    r = checks.run_all([L(RIGHT_MATH)], USER_MUL)
    check("hard problems == 0", len(r.hard), 0)

    # ---- 4. address assertion
    print("\n[4] address assertion")
    r = checks.run_all([L(CALLS_USER_YUUKA)], USER_PLAIN)
    check("calling user Yuuka is caught", len(r.hard) > 0, True)
    print("      -> %s" % (r.hard[0] if r.hard else "(none)"))

    r = checks.run_all([L(CORRECT_ADDRESS)], USER_PLAIN)
    check("correct 先生 address is NOT flagged", len(r.hard), 0)

    r = checks.run_all([L(SELF_THIRD_PERSON)], USER_PLAIN)
    check("third-person self mention is soft, not hard", len(r.hard), 0)

    # ---- 5. filler detection
    print("\n[5] filler-only line detection (soft)")
    r = checks.run_all([L(FILLER_ONLY)], USER_PLAIN)
    check("filler-only flagged soft", len(r.soft) > 0, True)
    r = checks.run_all([L(STAMMER_THEN_CONTENT)], USER_PLAIN)
    check("stammer+content NOT flagged", len(r.soft), 0)

    # ---- 6. correction note is usable
    print("\n[6] correction note carries the right number")
    r = checks.run_all([L(WRONG_MATH)], USER_MUL)
    note = checks.correction_note(r, USER_MUL)
    check("note mentions 3,288", "3,288" in note, True)
    check("note reminds who Sensei is",
          "\u5148\u751F" in note or "Sensei" in note, True)

    print("\n" + "=" * 74)
    print("failures: %d" % fails)
    print("=" * 74)
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
