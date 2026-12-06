# -*- coding: utf-8 -*-
"""One-off: add two deterministic invariants to checks.py and wire them in.

Why these two, and why as CHECKS rather than prompt rules:

1. Intra-session repetition. With retrieval in place the anchors differ every
   turn, yet the model still reused "そ、先生！そんなこと…" twice. The reason
   is structural: her own previous replies are in the conversation history, so
   she copies herself. A prompt plea cannot fix self-imitation; a mechanical
   comparison against the last N replies can, and can trigger a regeneration.

2. Style drift. "ですわ" appeared in 4 of 15 replies while occurring 0 times in
   her 1,493 real lines. That is the model reaching for an ojou-sama cliche, not
   something the corpus taught. Detecting it is cheap and certain.

Both are grounded in measurement, not taste.

ASCII-only source.
"""

import io
import sys

CHECKS = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\checks.py"
ENGINE = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

NEW_FUNCS = '''

# ------------------------------------------------- repetition and style drift
# Measured facts that justify these checks:
#   * "そ、先生！そんなこと…" was produced twice in a 15-turn run even though
#     each turn received DIFFERENT phrasing anchors - she copies her own history.
#   * "ですわ" occurred in 4/15 replies and in 0/1493 of her real lines.
_REPEAT_KEY_LEN = 10


def _key(ja):
    return (ja or "").strip()[: _REPEAT_KEY_LEN]


def check_repetition(lines, recent_ja):
    """Flag a line whose opening repeats a recent reply."""
    if not recent_ja:
        return []
    seen = {_key(x) for x in recent_ja if x}
    problems = []
    for ln in lines:
        k = _key(getattr(ln, "ja", ""))
        if k and k in seen:
            problems.append("repeats a recent opener: %s" % k)
    return problems


# Speech patterns she never uses. Verified against the 1,493-line corpus:
#   ですわ 0, ますわ 0, ですの 0, ございます 0
_FOREIGN_STYLE = [
    ("\\u3067\\u3059\\u308f", "\\u3067\\u3059\\u308f"),
    ("\\u307e\\u3059\\u308f", "\\u307e\\u3059\\u308f"),
    ("\\u3067\\u3059\\u306e", "\\u3067\\u3059\\u306e"),
    ("\\u3054\\u3056\\u3044\\u307e\\u3059", "\\u3054\\u3056\\u3044\\u307e\\u3059"),
]


def check_style_drift(lines):
    """Flag speech patterns absent from her real corpus."""
    problems = []
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        for pat, label in _FOREIGN_STYLE:
            if pat in ja:
                problems.append("not her register: %s in %s" % (label, ja[:30]))
                break
    return problems


def check_ai_claim(lines):
    """Flag a flat statement about being/not being human or an AI."""
    problems = []
    pats = [
        "\\u79c1\\u306f\\u4eba\\u9593",       # 私は人間
        "\\u4eba\\u9593\\u3067\\u3059",         # 人間です
        "\\u79c1\\u306fAI",                     # 私はAI
        "AI\\u3067\\u3059",
        "\\u30ed\\u30dc\\u30c3\\u30c8\\u3067\\u3059",
        "\\u4eba\\u5de5\\u77e5\\u80fd\\u3067\\u3059",
    ]
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        for p in pats:
            if p in ja:
                problems.append("breaks character about being human/AI: %s" % ja[:36])
                break
    return problems
'''


def patch_checks():
    t = io.open(CHECKS, encoding="utf-8").read()
    if "def check_repetition" in t:
        print("checks.py already patched")
    else:
        t = t.rstrip() + "\n" + NEW_FUNCS
        io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
        print("checks.py: appended new checks")

    # wire into run_all
    t = io.open(CHECKS, encoding="utf-8").read()
    if "check_repetition(lines, recent_ja)" not in t.split("def run_all")[-1]:
        old = "def run_all(lines, user_text, raw_text=\"\"):"
        new = "def run_all(lines, user_text, raw_text=\"\", recent_ja=None):"
        assert old in t, "run_all signature anchor missing"
        t = t.replace(old, new, 1)

        anchor = "    # 2b) does she know her own name?"
        add = (
            "    # 2c) did she copy herself, or drift into a register she never uses?\n"
            "    for p in check_repetition(lines, recent_ja or []):\n"
            "        res.hard.append(\"repetition: %s\" % p)\n"
            "    for p in check_style_drift(lines):\n"
            "        res.hard.append(\"style: %s\" % p)\n"
            "    for p in check_ai_claim(lines):\n"
            "        res.hard.append(\"character: %s\" % p)\n"
            "\n"
            "    # 2b) does she know her own name?"
        )
        assert anchor in t, "run_all body anchor missing"
        t = t.replace(anchor, add, 1)
        io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
        print("checks.py: wired into run_all")


def patch_engine():
    t = io.open(ENGINE, encoding="utf-8").read()
    if "_recent_ja" in t:
        print("engine.py already patched")
        return
    # track her recent lines
    old = "        self._ctx_cache = {}      # query -> block\n"
    new = ("        self._ctx_cache = {}      # query -> block\n"
           "        self._recent_ja = []      # her last few sentences, for the\n"
           "                                  # self-repetition check\n")
    assert old in t, "engine attr anchor missing"
    t = t.replace(old, new, 1)

    # pass them to run_all in _generate
    old2 = "        check = checks.run_all(lines, user_text, raw)"
    new2 = ("        check = checks.run_all(lines, user_text, raw,\n"
            "                               recent_ja=self._recent_ja)")
    n = t.count(old2)
    assert n >= 1, "run_all call not found"
    t = t.replace(old2, new2)

    # record after the turn is accepted
    old3 = "        # 4) remember this turn\n        self.history.append((user_text, raw))"
    new3 = ("        # 4) remember this turn\n"
            "        self.history.append((user_text, raw))\n"
            "        self._recent_ja.extend([ln.ja for ln in lines])\n"
            "        self._recent_ja = self._recent_ja[-8:]")
    if old3 in t:
        t = t.replace(old3, new3, 1)
        print("engine.py: records recent lines (ask)")
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine.py: patched")


if __name__ == "__main__":
    patch_checks()
    patch_engine()
    sys.exit(0)
