# -*- coding: utf-8 -*-
"""Fill the empty bond3 entry from the actual script.

bond3 had a title and zero facts. Searching the corpus for calculation-related
lines pointed at group 1301020, title 「暗算の女王」 - her bond story about mental
arithmetic. 47 lines, all readable, so the facts below are TRANSCRIBED, not
invented. That distinction matters: the whole knowledge layer is only worth
anything if every line is traceable.

What the script actually establishes:
  * her calculator is an SI-LAB model: 3D graphs, virtual simulation,
    spreadsheets, programming; modifiable for photos/videos/games
  * she worries that outsourcing arithmetic atrophies her brain, and compares it
    to a gun that degrades without maintenance (銃器と同じことです)
  * she drags Sensei into mental-arithmetic training
    (「さあ、楽しい算数のお時間ですよ？」)
  * the drills: 13x17, 187-23/37, the inverse of a 3x3 matrix
  * Sensei answers fast and randomly; she catches that every answer is wrong
    (「全部てきとうに答えてたんですね！？」) and promises a brain-training program

ASCII-only source (Chinese/Japanese supplied as escapes).
"""

import io
import json
import sys

CANON_SRC = r"D:\BigFatFishWorkspace\yuuka-pet\tools\jp\build_canon.py"
GOLDEN = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\golden_set.json"

BOND3_FACTS = [
    "\u5979\u7684\u7f94\u7eca\u5267\u60c5\u53eb\u300c\u6697\u7b97\u306e\u5973\u738b\u300d"
    "\uff08\u5fc3\u7b97\u5973\u738b\uff09\uff0c\u5979\u5f88\u5728\u610f\u81ea\u5df1\u7684\u5fc3\u7b97\u80fd\u529b",
    "\u5979\u7684\u8ba1\u7b97\u5668\u662f SI-LAB \u578b\u53f7\uff1a\u80fd\u505a 3D \u56fe\u8868\u3001"
    "\u865a\u62df\u6a21\u62df\u3001\u8868\u683c\u8ba1\u7b97\u3001\u7f16\u7a0b\uff0c"
    "\u6539\u88c5\u540e\u8fd8\u80fd\u770b\u56fe\u770b\u89c6\u9891\u3001\u5f53\u6e38\u620f\u6a21\u62df\u5668",
    "\u5979\u62c5\u5fc3\u628a\u8111\u5b50\u5916\u5305\u7ed9\u8ba1\u7b97\u5668\u4f1a\u9000\u5316\uff0c"
    "\u6bd4\u55bb\u8bf4\u201c\u548c\u67aa\u68b0\u4e00\u6837\uff0c\u4e0d\u597d\u597d\u4fdd\u517b\u5c31\u4f1a"
    "\u4e00\u76f4\u52a3\u5316\u201d",
    "\u5979\u4f1a\u62c9\u7740\u8001\u5e08\u505a\u5fc3\u7b97\u7279\u8bad\uff0c\u8bf4\u300c\u6765\uff0c"
    "\u5feb\u4e50\u7684\u7b97\u672f\u65f6\u95f4\u5230\u54af\uff1f\u300d",
    "\u5979\u51fa\u7684\u9898\u76ee\u5305\u62ec 13\u00d717\u3001187\u221223\u00f737\u3001"
    "\u4ee5\u53ca 3\u00d73 \u77e9\u9635\u7684\u9006\u77e9\u9635",
    "\u8001\u5e08\u4e71\u7b54\u4e00\u6c14\u88c5\u5feb\uff0c\u5979\u53d1\u73b0\u5168\u9519\u540e\u8bf4"
    "\u300c\u5c45\u7136\u5168\u662f\u968f\u4fbf\u7b54\u7684\uff01\uff1f\u300d\uff0c"
    "\u8fd8\u8bf4\u8981\u7ed9\u4ed6\u51c6\u5907\u201c\u5927\u8111\u7279\u8bad\u7a0b\u5e8f\u201d",
]

NEW_Q = [
    ("ev3_calculator", "\u4f60\u7684\u8ba1\u7b97\u5668\u662f\u4ec0\u4e48\u6837\u7684\uff1f",
     [["SI-LAB"], ["SI\u2010LAB"], ["\u8868\u8a08\u7b97"], ["\u30d7\u30ed\u30b0\u30e9\u30df\u30f3\u30b0"],
      ["\u30b7\u30df\u30e5\u30ec\u30fc\u30b7\u30e7\u30f3"], ["\u96fb\u5353"]], "events.bond3"),
    ("ev3_why_train", "\u4f60\u4e3a\u4ec0\u4e48\u8981\u7ec3\u5fc3\u7b97\uff1f",
     [["\u9000\u5316"], ["\u52a3\u5316"], ["\u8166"], ["\u982d"], ["\u68d2"], ["\u4fdd\u990a"],
      ["\u9530\u70bc"], ["\u7ec3\u4e60"]], "events.bond3"),
    ("ev3_gun", "\u4f60\u600e\u4e48\u5f62\u5bb9\u8111\u5b50\u4e0d\u7ec3\u4f1a\u600e\u6837\uff1f",
     [["\u9283"], ["\u67aa"], ["\u52a3\u5316"], ["\u624b\u5165\u308c"], ["\u4fdd\u517b"]], "events.bond3"),
    ("ev3_drill", "\u4f60\u51fa\u8fc7\u4ec0\u4e48\u5fc3\u7b97\u9898\uff1f",
     [["13"], ["187"], ["\u884c\u5217"], ["\u9006\u884c\u5217"], ["\u9006\u77e9\u9635"]], "events.bond3"),
]


def patch_events():
    t = io.open(CANON_SRC, encoding="utf-8").read()
    i = t.find('"id": "bond3"')
    assert i > 0, "bond3 entry not found"
    j = t.find('"facts": [', i)
    k = t.find(']', j)
    if k < j:
        # bond3 currently has no facts key; insert one
        end = t.find('}', i)
        literal = json.dumps(BOND3_FACTS, ensure_ascii=True)
        t = t[:end] + ', "facts": ' + literal + t[end:]
    else:
        literal = json.dumps(BOND3_FACTS, ensure_ascii=True)
        t = t[:j] + '"facts": ' + literal + t[k + 1:]
    io.open(CANON_SRC, "w", encoding="utf-8", newline="\n").write(t)
    print("build_canon: bond3 facts written (%d)" % len(BOND3_FACTS))


def patch_golden():
    g = json.load(io.open(GOLDEN, encoding="utf-8"))
    have = {q["id"] for q in g["questions"]}
    added = 0
    for qid, q, exp, src in NEW_Q:
        if qid in have:
            continue
        g["questions"].append({"id": qid, "cat": "event", "q": q,
                               "expected": exp, "src": src})
        added += 1
    g["version"] = 4
    io.open(GOLDEN, "w", encoding="utf-8").write(
        json.dumps(g, ensure_ascii=False, indent=1))
    print("golden: %d new bond3 questions, total %d" % (added, len(g["questions"])))


if __name__ == "__main__":
    patch_events()
    patch_golden()
    sys.exit(0)
