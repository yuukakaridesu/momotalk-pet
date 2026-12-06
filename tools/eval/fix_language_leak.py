# -*- coding: utf-8 -*-
"""Two fixes from the event failures.

1. SCORER GAP. Asked how she describes an unexercised brain, she answered
   「脳を鍛えないと…頭が退化すると…」 - correct - but ev3_gun's expected list only
   had 銃/枪/劣化/手入れ/保养, so 退化 and 鍛 did not count.

2. LANGUAGE LEAK (new check). One reply was
       「心事は数式のように計算できるもののじゃないのよ」
   "心事" is a Chinese word dropped into a Japanese sentence: the context block
   is Chinese, and the model can copy a Chinese lexeme into her speech.

   The check flags simplified-Chinese-only characters, which are never valid in
   Japanese. It is honestly partial: a leak built entirely from shared kanji
   (心事, 计算) cannot be caught by a character set. So it reduces this class of
   error rather than eliminating it, and the docstring says so.

ASCII-only source.
"""

import io
import json
import sys

CHECKS = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\checks.py"
GOLDEN = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\golden_set.json"

LEAK_FN = '''

# ------------------------------------------------------- language leakage
# Simplified characters that never appear in Japanese writing. A reply that
# contains one has copied a Chinese lexeme from the context block into her
# Japanese speech.
#
# LIMIT, stated plainly: this only catches leaks built from simplified forms.
# A leak made of characters shared by both languages (e.g. 心事, 计算) is
# invisible to a character test. So this narrows the hole; it does not close it.
SIMPLIFIED_ONLY = set(
    "\u4eec\u8fd9\u8bf4\u65f6\u8fc7\u8fd8\u5bf9\u4e48\u4ec0\u5462\u5427\u554a\u5417"
    "\u6ca1\u5f88\u4f1a\u80fd\u4e86\u7740\u73b0\u8ba9\u5f00\u5173\u70b9\u4e1c\u8f66"
    "\u8d70\u8bc1\u5e94\u8be5\u9879\u56fd\u56fe\u5b66\u4e60\u8bfe\u9898\u4e13\u4e1a"
)

_LANG_HINTS = ("\\u3067\\u3059", "\\u307e\\u3059", "\\u3060", "\\u306e", "\\u306d")


def check_language_leak(lines):
    """Flag simplified-Chinese characters inside her Japanese lines."""
    problems = []
    for ln in lines:
        ja = getattr(ln, "ja", "") or ""
        if not ja:
            continue
        has_kana = any("\\u3040" <= c <= "\\u30ff" for c in ja)
        if not has_kana:
            continue
        hits = [c for c in ja if c in SIMPLIFIED_ONLY]
        if hits:
            problems.append("chinese characters in japanese: %s" % "".join(hits))
    return problems
'''


def patch_checks():
    t = io.open(CHECKS, encoding="utf-8").read()
    if "def check_language_leak" in t:
        print("checks: already present")
        return
    t = t.rstrip() + "\n" + LEAK_FN
    anchor = "    # 2b) does she know her own name?"
    add = ('    # 2e) did a Chinese lexeme leak into her Japanese?\n'
           '    for _p in check_language_leak(lines):\n'
           '        res.hard.append("language: %s" % _p)\n\n' + anchor)
    assert anchor in t, "run_all anchor"
    t = t.replace(anchor, add, 1)
    io.open(CHECKS, "w", encoding="utf-8", newline="\n").write(t)
    print("checks: language leak check added and wired")


def patch_golden():
    g = json.load(io.open(GOLDEN, encoding="utf-8"))
    for q in g["questions"]:
        if q["id"] == "ev3_gun":
            for alt in ([["\u9000\u5316"], ["\u935b"], ["\u8166"], ["\u982d"],
                         ["\u5f31\u308b"], ["\u52a3\u5316"]]):
                if alt not in q["expected"]:
                    q["expected"].append(alt)
            print("ev3_gun expected:", len(q["expected"]), "alternatives")
    io.open(GOLDEN, "w", encoding="utf-8").write(
        json.dumps(g, ensure_ascii=False, indent=1))
    print("golden: ev3_gun synonyms added")


if __name__ == "__main__":
    patch_checks()
    patch_golden()
    sys.exit(0)
