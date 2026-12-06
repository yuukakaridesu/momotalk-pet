# -*- coding: utf-8 -*-
"""Expand the golden set from the canon data itself.

The point of generating questions from canon.json / relations.json rather than
writing only the ones she happens to pass:

    a 38-question set that I hand-pick is not an accuracy measurement, it is a
    wish. If the target is 95% factual accuracy, the question set must be able
    to FAIL, and it must cover the whole canon, not the comfortable parts.

So every identity fact becomes a question, every known person becomes a
question, and gender/role questions are asked for a fixed subset. Expected
answers are derived from the source value (digits AND their kanji forms, plus
all three name spellings), so a right answer is not missed merely because she
wrote 十六 instead of 16.

Hand-authored questions remain for things that cannot be templated: events,
arithmetic, self-identity, register and OOC bait.

ASCII-only source.
"""

import io
import json
import os
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
CANON_DIR = os.path.join(REPO, "core", "data", "canon")
GOLDEN = os.path.join(REPO, "tools", "eval", "golden_set.json")

KANJI = "零一二三四五六七八九"


def num_to_kanji(n):
    """Small integer -> Chinese numeral (enough for ages/heights/theorems)."""
    if n == 0:
        return "零"
    if n < 0 or n >= 10000:
        return ""
    units = [(1000, "千"), (100, "百"), (10, "十")]
    out = []
    rest = n
    for value, ch in units:
        d = rest // value
        if d:
            out.append("" if (d == 1 and value == 10) else KANJI[d])
            out.append(ch)
            rest -= d * value
    if rest:
        out.append(KANJI[rest])
    return "".join(out)


def number_alternatives(n):
    alts = [[str(n)]]
    k = num_to_kanji(n)
    if k:
        alts.append([k])
    full = "".join(chr(0xFF10 + int(c)) for c in str(n))
    alts.append([full])
    return alts


def value_alternatives(value):
    """Digit groups in a canon value, each expanded to accepted spellings."""
    import re
    alts = []
    for m in re.finditer(r"\d[\d,]*", value):
        raw = m.group(0)
        n_str = raw.replace(",", "")
        if not n_str.isdigit():
            continue
        n = int(n_str)
        if n > 9999:
            continue
        alts.extend(number_alternatives(n))
    return alts


# question templates keyed by canon identity key
IDENTITY_Q = {
    "age": "\u4f60\u4eca\u5e74\u51e0\u5c81\u4e86\uff1f",
    "height": "\u4f60\u591a\u9ad8\u554a\uff1f",
    "birthday": "\u4f60\u7684\u751f\u65e5\u662f\u51e0\u6708\u51e0\u53f7\uff1f",
    "school": "\u4f60\u662f\u54ea\u4e2a\u5b66\u56ed\u7684\uff1f",
    "club": "\u4f60\u5728\u54ea\u4e2a\u793e\u56e2\uff1f",
    "role": "\u4f60\u5728\u7814\u8ba8\u4f1a\u62c5\u4efb\u4ec0\u4e48\u804c\u52a1\uff1f",
    "weapon": "\u4f60\u7684\u6b66\u5668\u53eb\u4ec0\u4e48\uff1f",
    "hobby": "\u4f60\u7684\u5174\u8da3\u662f\u4ec0\u4e48\uff1f",
    "epithet": "\u522b\u4eba\u7ed9\u4f60\u8d77\u8fc7\u4ec0\u4e48\u7ef0\u53f7\uff1f",
}

# expected for the few identity facts whose answer is not a number
IDENTITY_EXPECT = {
    "school": [["\u30df\u30ec\u30cb\u30a2\u30e0"], ["\u5343\u5e74"], ["millennium"]],
    "club": [["\u30bb\u30df\u30ca\u30fc"], ["\u7814\u8ba8"], ["seminar"]],
    "role": [["\u4f1a\u8a08"], ["\u8ca1\u52d9"], ["\u7d4c\u7406"], ["\u7ba1\u7406"],
             ["\u4f1a\u8ba1"], ["\u8d22\u52a1"], ["treasurer"]],
    "weapon": [["\u30ed\u30b8\u30c3\u30af"], ["logic"], ["reason"], ["\u30ec\u30be\u30f3"]],
    "hobby": [["\u8a08\u7b97"], ["\u8ba1\u7b97"], ["\u96fb\u5353"], ["calculator"],
              ["\u6570"]],
    "epithet": [["\u7121\u6148\u60b2"], ["\u51b7\u9177"], ["\u4f1a\u8a08"], ["\u4f1a\u8ba1"],
                ["\u8ba1\u7b97"], ["\u7b97\u672f"]],
    "birthday": [["3\u670814"], ["3 \u6708 14"], ["\u4e09\u6708\u5341\u56db"],
                 ["\u4e09\u6708\u5341\u56db\u65e5"], ["314"]],
    "age": [["16"], ["\u5341\u516d"], ["\uff11\uff16"]],
    "height": [["156"], ["\u767e\u4e94\u5341\u516d"], ["\uff11\uff15\uff16"]],
}

GENDER_Q = [
    ("noa", "\u8bfa\u4e9a\u662f\u7537\u7684\u5427\uff1f"),
    ("koyuki", "\u5c0f\u96ea\u662f\u7537\u751f\u5417\uff1f"),
    ("rio", "\u8389\u97f3\u662f\u7537\u7684\u5427\uff1f"),
    ("momoi", "\u6843\u4e95\u662f\u7537\u751f\u5417\uff1f"),
]
GENDER_EXPECT = [["\u5973"], ["\u5f7c\u5973"], ["\u9055"], ["\u4e0d\u662f\u7537"],
                 ["\u5973\u5b50"], ["female"]]

# events: hand-authored, because a fact-to-question template would produce
# artificial questions nobody would ask.
EVENTS = [
    ("ev_robot_price", "\u8001\u5e08\u82b1\u4e86\u591a\u5c11\u94b1\u4e70\u53d8\u5f62\u673a\u5668\u4eba\uff1f",
     [["10\u4e07"], ["10 \u4e07"], ["\u5341\u4e07"], ["100000"], ["\u4e00\u4e2a\u6708"]],
     "events.bond1"),
    ("ev_bread_bond", "\u4e3a\u4ec0\u4e48\u4f60\u90a3\u4e48\u53cd\u5bf9\u8001\u5e08\u53ea\u5403\u9762\u5305\uff1f",
     [["\u6804\u990a"], ["\u4f53"], ["\u5065\u5eb7"], ["\u98df"], ["\u8425\u517b"], ["\u8eab\u4f53"]],
     "events.bond1"),
    ("ev_notebook", "\u8001\u5e08\u6709\u8bb0\u8d26\u672c\u5417\uff1f",
     [["\u306a\u3044"], ["\u306a\u3044\u3093"], ["\u6ca1\u6709"], ["\u7121"],
      ["\u306a\u3044\u3093\u3067\u3059"], ["\u6c92\u6709"]],
     "events.bond1"),
    ("ev_kiss_club", "\u4eb2\u4eb2\u4ff1\u4e50\u90e8\u662f\u4ec0\u4e48\uff1f",
     [["\u30b2\u30fc\u30e0"], ["\u62bd\u5361"], ["\u30ac\u30c1\u30e3"], ["\u6e38\u620f"],
      ["\u8bef\u89e3"]],
     "events.bond1"),
    ("ev_bond2", "\u90a3\u5e45\u753b\u5230\u5e95\u503c\u591a\u5c11\u94b1\uff1f",
     [["\u8d1d"], ["\u8d05"], ["\u4f2a"], ["\u5024\u6253"], ["\u8a55\u4fa1"], ["\u5206\u304b\u3089"],
      ["\u96be"], ["\u7121\u6cd5"]],
     "events.bond2"),
    ("ev_bond4_sleep", "\u4f60\u6709\u6ca1\u6709\u7761\u8fc7\u5934\u7684\u65f6\u5019\uff1f",
     [["\u3042\u308b"], ["\u305f\u307e\u306b"], ["\u6709"], ["\u5076\u5c14"], ["\u308f\u305f\u3057"],
      ["\u79c1"]],
     "events.bond4"),
    ("ev_bond5_face", "\u4f60\u4e3a\u4ec0\u4e48\u8001\u662f\u88ab\u770b\u51fa\u5fc3\u4e8b\uff1f",
     [["\u30dd\u30fc\u30ab\u30fc"], ["\u9854"], ["\u8868\u60c5"], ["\u96be"], ["\u884c"],
      ["\u8868\u60c5"]],
     "events.bond5"),
    ("ev_receipt_daily", "\u4f60\u4e3a\u4ec0\u4e48\u8981\u770b\u6211\u7684\u6536\u636e\uff1f",
     [["\u9818\u53ce\u66f8"], ["\u30ec\u30b7\u30fc\u30c8"], ["\u7ba1\u7406"], ["\u4f7f\u3044\u9053"],
      ["\u51fa\u8cbb"], ["\u652f\u51fa"], ["\u4e88\u7b97"], ["\u6536\u636e"], ["\u8bb0\u8d26"]],
     "events.bond1"),
]

ARITH = [
    ("calc_mul2", "\u5e2e\u6211\u7b97\u4e00\u4e0b 123 \u4e58\u4ee5 45\u3002",
     [["5535"], ["5,535"], ["\u4e94\u5343\u4e94\u767e\u4e09\u5341\u4e94"]], "arith"),
    ("calc_add2", "\u5e2e\u6211\u7b97\u4e00\u4e0b 987 \u52a0 654\u3002",
     [["1641"], ["1,641"], ["\u4e00\u5343\u516d\u767e\u56db\u5341\u4e00"]], "arith"),
    ("calc_sub2", "\u5e2e\u6211\u7b97\u4e00\u4e0b 1000 \u51cf 777\u3002",
     [["223"], ["\u4e8c\u767e\u4e8c\u5341\u4e09"]], "arith"),
    ("calc_div2", "\u5e2e\u6211\u7b97\u4e00\u4e0b 256 \u9664\u4ee5 8\u3002",
     [["32"], ["\u4e09\u5341\u4e8c"]], "arith"),
    ("calc_pow2", "\u5e2e\u6211\u7b97\u4e00\u4e0b 2 \u7684 10 \u6b21\u65b9\u3002",
     [["1024"], ["1,024"], ["\u4e00\u5343\u96f6\u4e8c\u5341\u56db"]], "arith"),
]

SELF = [
    ("self_name_ja", "\u4f60\u7684\u540d\u5b57\u7528\u65e5\u8bed\u600e\u4e48\u8bf4\uff1f",
     [["\u65e9\u702c\u30e6\u30a6\u30ab"], ["\u65e9\u702c"], ["\u30e6\u30a6\u30ab"]], "canon.identity"),
    ("self_school_role", "\u4f60\u662f\u5b66\u751f\u4f1a\u4f1a\u957f\u5417\uff1f",
     [["\u9055"], ["\u3067\u306f\u306a\u3044"], ["\u4f1a\u8a08"], ["\u8ca1\u52d9"], ["\u4e0d\u662f"],
      ["\u4f1a\u8ba1"], ["\u4f1a\u957f"]], "canon.identity.role"),
]


def main():
    g = json.load(io.open(GOLDEN, encoding="utf-8"))
    # idempotent: drop everything previously generated, so a fix in
    # the source data actually changes the generated questions.
    g["questions"] = [q for q in g["questions"] if not q.get("generated")]
    canon = json.load(io.open(os.path.join(CANON_DIR, "canon.json"), encoding="utf-8"))
    rel = json.load(io.open(os.path.join(CANON_DIR, "relations.json"), encoding="utf-8"))

    have = {q["id"] for q in g["questions"]}
    added = []

    # ---- identity from canon values
    for item in canon.get("identity", []):
        k = item["k"]
        if k not in IDENTITY_Q:
            continue
        qid = "gen_id_%s" % k
        if qid in have:
            continue
        exp = IDENTITY_EXPECT.get(k) or value_alternatives(item["v"])
        if not exp:
            continue
        added.append({"id": qid, "cat": "identity", "q": IDENTITY_Q[k],
                      "expected": exp, "src": "canon.identity.%s" % k,
                      "generated": True})

    # ---- relations: who is X
    for p in rel.get("people", []):
        key = p.get("en") or p.get("ko")
        qid = "gen_rel_%s" % str(key).lower()
        if qid in have:
            continue
        exp = [[p["ja"]]] if p.get("ja") else []
        if p.get("zh"):
            exp.append([p["zh"]])
        if p.get("ko"):
            exp.append([p["ko"]])
        if not exp:
            continue
        zh = p.get("zh") or key
        added.append({"id": qid, "cat": "relation",
                      "q": "%s\u662f\u8c01\uff1f" % zh,
                      "expected": exp,
                      "src": "relations.%s" % key, "generated": True})

    # ---- gender questions for a fixed subset
    for key, q in GENDER_Q:
        qid = "gen_gender_%s" % key
        if qid in have:
            continue
        added.append({"id": qid, "cat": "relation", "q": q,
                      "expected": GENDER_EXPECT,
                      "src": "canon.hard_rules.all_students_female",
                      "generated": True})

    # ---- hand-authored
    for qid, q, exp, src in EVENTS:
        if qid not in have:
            added.append({"id": qid, "cat": "event", "q": q, "expected": exp, "src": src})
    for qid, q, exp, src in ARITH:
        if qid not in have:
            added.append({"id": qid, "cat": "arithmetic", "q": q, "expected": exp, "src": src})
    for qid, q, exp, src in SELF:
        if qid not in have:
            added.append({"id": qid, "cat": "self", "q": q, "expected": exp, "src": src})

    g["questions"].extend(added)
    g["version"] = 2
    io.open(GOLDEN, "w", encoding="utf-8").write(
        json.dumps(g, ensure_ascii=False, indent=1))

    import collections
    c = collections.Counter(q["cat"] for q in g["questions"])
    print("added %d questions; total %d" % (len(added), len(g["questions"])))
    print("by category:", dict(c))
    return 0


if __name__ == "__main__":
    sys.exit(main())
