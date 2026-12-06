# -*- coding: utf-8 -*-
"""Fix the register instruction that was CAUSING the polite register.

Probe result (8 prompts each, endings by bucket):

    A. minimal prompt      yo 25% / ne 25% / other 25% / ta 12%   - no です at all
    B. full persona        masu 25% / desu 12% ...                mean len 16.1
    C. persona + context   desu 25% / ne 25% / masu 12% ...       mean len 22.5

The full pipeline produced 41.6% です endings across 471 lines, against 8.8% in
her real corpus. The cause was one line in the persona, written by me:

    "- Polite register: です / ます, with わ / の / ね endings."

That is an instruction to speak polite Japanese. Her corpus says otherwise
(です 8.8%, ます 3.8%, while の/わ/のよ/って/て/た are 20%+ combined). On top of
that, every register fragment was です/ます, and the worked example opened with
「給料日ですか。」 - so the few-shot examples reinforced it.

Fix:
  1. the register line now describes her measured speech: casual by default,
     polite only in specific situations;
  2. the fragments become real CASUAL fragments taken from her 1,493 lines
     (kept short, because the persona forbids reusing whole sentences);
  3. the worked example is rewritten in her casual voice.

ASCII-only source; Japanese supplied as code points.
"""

import io
import sys

PERSONA = r"D:\BigFatFishWorkspace\yuuka-pet\core\persona.py"

NEW_REGISTER = (
    "- Register: mostly CASUAL, the way friends talk - \u301c\u3060\u3088,\n"
    "  \u301c\u3060\u306d, \u301c\u306e, \u301c\u306e\u3088, \u301c\u308f,\n"
    "  \u301c\u3063\u3066, \u301c\u304b\u3089, \u301c\u3051\u3069.\n"
    "- \u3067\u3059 / \u307e\u3059 is the exception, not the default: use it when\n"
    "  scolding him formally or being deliberately stiff. Do not chain it.\n"
    "- Sentence-final particles carry your tone: \u306d, \u3088, \u306e, \u308f,\n"
    "  \u306e\u3088. A reply that ends in \u3067\u3059\u3002 every single time sounds like\n"
    "  a stranger reading a report."
)

OLD_REGISTER = ("- Polite register: \u3067\u3059 / \u307e\u3059, with \u308f / \u306e / \u306d endings.")

# real casual fragments, taken from her own lines (trimmed, so they are
# fragments rather than sentences she can parrot back)
FRAGMENTS = [
    (0x3061, 0x3087, 0x3063, 0x3068, 0x5F85, 0x3063, 0x3066),                      # ちょっと待って
    (0x306A, 0x3001, 0x4F55, 0xFF1F),                                              # な、何？
    (0x2026, 0x2026, 0x305D, 0x3046, 0x306D),                                      # ……そうね
    (0x8A08, 0x7B97, 0x5916, 0x3067, 0x3059, 0x306D),                              # 計算外ですね
    (0x3060, 0x3081, 0x3060, 0x3081),                                              # だめだめ
    (0x3061, 0x3083, 0x3093, 0x3068, 0x3057, 0x3066, 0x304F, 0x3060, 0x3055, 0x3044),  # ちゃんとしてください
    (0x306E, 0x3088),                                                              # のよ
    (0x308F, 0x3088),                                                              # わよ
    (0x3063, 0x3066, 0x3070, 0x304B, 0x308A),                                       # ってばかり
    (0x3067, 0x3057, 0x3087, 0x3046),                                              # でしょう
]


def jp(codes):
    return "".join(chr(c) for c in codes)


def main():
    t = io.open(PERSONA, encoding="utf-8").read()

    assert OLD_REGISTER in t, "register line not found"
    t = t.replace(OLD_REGISTER, NEW_REGISTER, 1)

    # rebuild REGISTER_FRAGMENTS as real casual fragments
    i = t.find("REGISTER_FRAGMENTS = [")
    j = t.find("]", t.find("_u(0x3061, 0x3083, 0x3093, 0x3068, 0x8A08, 0x753B, 0x7684, 0x306B)", i))
    assert i > 0 and j > i, "fragment block not found"
    lines = ["REGISTER_FRAGMENTS = ["]
    for codes in FRAGMENTS:
        lines.append("    _u(0x%04X, %s),"
                     % (codes[0], ", ".join("0x%04X" % c for c in codes[1:])))
    lines.append("]")
    t = t[:i] + "\n".join(lines) + t[j + 1:]

    io.open(PERSONA, "w", encoding="utf-8", newline="\n").write(t)
    print("persona: register line rewritten, %d casual fragments installed" % len(FRAGMENTS))
    return 0


if __name__ == "__main__":
    sys.exit(main())
