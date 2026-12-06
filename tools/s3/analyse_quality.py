# -*- coding: utf-8 -*-
"""Quantify dialogue quality from a saved run.

Answers, with numbers instead of impressions:
  * how often the same opener is reused (the "canned fragment" failure)
  * how many distinct sentences vs total
  * emotion label distribution (are they all the same?)
  * length in characters
  * engagement: does the reply mention anything from the user's message?
  * known lore/gender hazards

ASCII-only source.
"""

import json
import re
import sys
from collections import Counter

PATH = sys.argv[1] if len(sys.argv) > 1 else \
    r"D:\BigFatFishWorkspace\yuuka-pet\core\data\brain\_quality_15.jsonl"


def load(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


# words that indicate the reply actually engages with the user's message
KEYWORDS = {
    "\u6c2a\u91d1": ["\u7121\u99c4\u9063\u3044", "\u4f7f\u3044", "\u4e88\u7b97", "\u91d1"],
    "\u5de5\u8d44": ["\u4e88\u7b97", "\u91d1", "\u4f7f\u3044", "\u8cea"],
    "\u767d\u9762\u5305": ["\u98df", "\u30d1\u30f3", "\u98df\u3079"],
    "\u71ac\u591c": ["\u5bdd", "\u4f11", "\u4f53", "\u5bdd\u308b"],
    "\u7d2f": ["\u4f11", "\u4f53", "\u5bdd"],
    "\u80d6": ["\u4f53\u91cd", "\u30c0\u30a4\u30a8\u30c3\u30c8", "\u75e9"],
    "\u751f\u65e5": ["\u8a95\u751f\u65e5"],
    "\u5b89": ["\u304a\u3084\u3059\u307f", "\u5bdd", "\u4f11"],
}


def main():
    rows = load(PATH)
    n = len(rows)
    lines = [(r["user"], l) for r in rows for l in r["lines"]
             if l.get("notes") is not None or True]
    jas = [l["ja"] for r in rows for l in r["lines"]]
    zhs = [l["zh"] for r in rows for l in r["lines"]]

    print("=" * 66)
    print("DIALOGUE QUALITY (%d turns, %d sentences)" % (n, len(jas)))
    print("=" * 66)

    # ---- openers
    def opener64(s):
        return s[:10]

    op = Counter(opener64(j) for j in jas)
    print("\n[openers] top 6 first-10-chars")
    for s, c in op.most_common(6):
        print("  %2dx  %s" % (c, s))

    # ---- repeated whole sentences
    dup = [(s, c) for s, c in Counter(jas).items() if c > 1]
    print("\n[repetition] whole sentences used more than once: %d" % len(dup))
    for s, c in sorted(dup, key=lambda x: -x[1])[:5]:
        print("  %2dx  %s" % (c, s[:60]))

    # ---- distinctive opener phrases
    for phrase in ["\u305D\u3001\u5148\u751F", "\u305D\u3093\u306A\u3053\u3068",
                   "\u3063\u3066\u8A00\u3063\u3066\u308B\u5834\u5408",
                   "\u3061\u3083\u3093\u3068\u4f11\u3093\u3067"]:
        c = sum(1 for j in jas if phrase in j)
        print("  phrase %-14s in %d/%d sentences" % (phrase, c, len(jas)))

    # ---- emotion distribution
    emo = Counter(l["emotion"] for r in rows for l in r["lines"])
    print("\n[emotion] %s" % dict(emo))

    # ---- length
    lens = [len(j) for j in jas]
    lens.sort()
    print("\n[length] chars  min=%d  median=%d  max=%d  total=%d"
          % (lens[0], lens[len(lens) // 2], lens[-1], sum(lens)))

    # ---- engagement
    print("\n[engagement] does the reply touch the topic?")
    miss = 0
    for user, ln in lines:
        keys = None
        for k, alts in KEYWORDS.items():
            if k in user:
                keys = alts
                break
        if not keys:
            continue
        ja = ln["ja"]
        hit = any(a in ja for a in keys)
        if not hit:
            miss += 1
            print("  MISS  %s" % user[:22])
            print("        -> %s" % ja[:56])
    print("  misses: %d" % miss)

    # ---- hazards
    print("\n[hazards]")
    hazards = {
        "male pronoun for a named female (彼/彼\uff09": 0,
        "denies being Yuuka": 0,
        "calls user Yuuka": 0,
        "claims to be human/AI explicitly": 0,
    }
    for r in rows:
        for l in r["lines"]:
            ja, zh = l["ja"], l["zh"]
            if re.search("\u5F7C\u306F|\u5F7C\u306E", ja):
                hazards["male pronoun for a named female (彼/彼）"] += 1
            if re.search("\u512A\u9999\u3063\u3066\u8AB0", ja):
                hazards["denies being Yuuka"] += 1
            if re.search("\u512A\u9999\u3055\u3093[\u3001\uff1f\uff01]", ja):
                hazards["calls user Yuuka"] += 1
            if "\u79C1\u306F\u4EBA\u9593" in ja or "AI" in ja:
                hazards["claims to be human/AI explicitly"] += 1
    for k, v in hazards.items():
        print("  %-42s %d" % (k, v))

    # ---- lore spot-check
    print("\n[lore] birthday mentioned:")
    for r in rows:
        for l in r["lines"]:
            if "\u8A95\u751F\u65E5" in l["ja"] or "\u751f\u65e5" in r["user"]:
                print("  %s" % l["ja"][:60])
    return 0


if __name__ == "__main__":
    sys.exit(main())
