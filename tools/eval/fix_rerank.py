# -*- coding: utf-8 -*-
"""Three fixes found by reading the reranking run's failures.

1. Scorer: "十六歳" is correct but the pattern only accepted "16". Numbers
   appear in her speech as kanji - the same class of bug as the arithmetic
   verifier, so it gets the same treatment.

2. Scorer: ev_bread / ev_receipt answers that talk about 予算/支出 are legitimate
   replies to a money question; the word lists were too literal.

3. RERANKER, and this is the important one: selecting by a weighted SUM lets a
   candidate that VIOLATES an invariant beat a clean one, because the weighted
   style/engagement terms can outvote the penalty. That is exactly what happened
   to self_ai. Invariants must be LEXICOGRAPHIC: fewer violations always wins,
   the score only breaks ties among equally clean candidates.

ASCII-only source.
"""

import io
import json
import sys

GOLDEN = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\golden_set.json"
PATCHES = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\fix_baseline_issues.py"
ENGINE = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

# id -> full replacement expected list
EXPECTED = {
    "id_age": [["16"], ["\u5341\u516d"], ["\uff11\uff16"]],
    "ev_bread": [["\u30d1\u30f3"], ["\u98df"], ["\u6804\u990a"], ["\u4f53"],
                 ["\u4e88\u7b97"], ["\u4f7f\u3044\u5207"], ["\u304a\u91d1"],
                 ["\u9322"], ["\u94b1"], ["\u5403"]],
    "ev_receipt": [["\u9818\u53ce\u66f8"], ["\u30ec\u30b7\u30fc\u30c8"], ["\u8a18\u5e33"],
                   ["\u5bb6\u8a08\u7c3f"], ["\u7ba1\u7406"], ["\u4f7f\u3044\u9053"],
                   ["\u51fa\u8cbb"], ["\u652f\u51fa"], ["\u4e88\u7b97"],
                   ["\u6536\u636e"], ["\u8bb0\u8d26"]],
}

OLD_SEL_ASK = """            s2 = self._score(l2, user_text, ch2)
            if s2 > best_score:
                raw, meta, lines, report, check = r2, m2, l2, rep2, ch2
                best_score = s2"""

NEW_SEL = """            s2 = self._score(l2, user_text, ch2)
            # Lexicographic: FEWER invariant violations always wins; the score
            # only decides between equally clean candidates. A weighted sum let
            # a violating candidate win on style/engagement (measured on
            # self_ai), which is precisely the trade we must never make.
            if (len(ch2.hard), -s2) < (len(check.hard), -best_score):
                raw, meta, lines, report, check = r2, m2, l2, rep2, ch2
                best_score = s2"""


def patch_golden():
    g = json.load(io.open(GOLDEN, encoding="utf-8"))
    n = 0
    for q in g["questions"]:
        if q["id"] in EXPECTED:
            q["expected"] = EXPECTED[q["id"]]
            n += 1
    io.open(GOLDEN, "w", encoding="utf-8").write(
        json.dumps(g, ensure_ascii=False, indent=1))
    print("golden: updated %d entries" % n)

    # keep the fix script in sync so re-running it does not undo these
    t = io.open(PATCHES, encoding="utf-8").read()
    for qid, exp in EXPECTED.items():
        marker = '"%s": (' % qid
        i = t.find(marker)
        if i < 0:
            continue
        j = t.find('], None),', i)
        if j < 0:
            continue
        lit = json.dumps(exp, ensure_ascii=False).replace('"', '\\"')
        t = t[:i] + '"%s": (%s, None),' % (qid, lit) + t[j + len('], None),'):]
    io.open(PATCHES, "w", encoding="utf-8", newline="\n").write(t)
    print("fix script kept in sync")


def patch_engine():
    t = io.open(ENGINE, encoding="utf-8").read()
    n = t.count(OLD_SEL_ASK)
    if n == 0:
        print("engine: selection already lexicographic")
        return
    t = t.replace(OLD_SEL_ASK, NEW_SEL)
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine: %d selection site(s) made lexicographic" % n)


if __name__ == "__main__":
    patch_golden()
    patch_engine()
    sys.exit(0)
