# -*- coding: utf-8 -*-
"""
analyse_probe.py - quantify the failure modes the S3 probe exposed.

The probe's headline numbers (100% JSON, 0.13s TTFT) hide a quality problem a
human notices immediately: the model keeps saying the SAME lines. This script
turns that impression into numbers, and separates the two possible causes:

  (a) the model is parroting the few-shot style samples verbatim
  (b) the model is repeating itself among generated turns

It also scores "did she actually answer the question", which is the real
persona test.

Usage: python analyse_probe.py [report.md]
ASCII-only source.
"""

import json
import os
import re
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, os.path.join(REPO, "core"))

# The ten full sentences the v1 persona prompt used as few-shot samples.
# Hard-coded (NOT imported) on purpose: persona.py now ships fragments instead,
# so importing STYLE_SAMPLES would silently make the "parroting" metric vacuous
# for the v1 run. These strings are the fixed reference set for both runs.
V1_FEWSHOT = [
    "はあ……まさかたった数か月の間にここまで体力が落ちていたなんて……",
    "まったく…大人なんですから、しっかりと大人らしく計画的な消費をしてください。",
    "衝動買いは禁止！消費はちゃんと計画的にっ！",
    "計算通り、当然の結果ね。",
    "せ、先生！いったい何ですか、この領収証は！",
    "このカフェ、面白い。ちょっと計算外かも。",
    "先生。お仕事を始める前にまず、これからの目標と方向性を策定してください。",
    "ついつい、ついつい、ついついい、",
    "とても、これって実現できるんですかね。",
    "はあ……しょうがないですね。",
]
try:
    from persona import STYLE_SAMPLES
except Exception:
    STYLE_SAMPLES = []

REPORT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    REPO, "core", "data", "brain", "_s3_probe_report.md")


def parse_report(path):
    """Pull the per-turn ja/zh pairs back out of the markdown report."""
    txt = open(path, encoding="utf-8").read()
    turns = []
    for block in re.split(r"^### turn (\d+)$", txt, flags=re.M)[1:]:
        pass
    parts = re.split(r"^### turn (\d+)\s*$", txt, flags=re.M)
    for i in range(1, len(parts) - 1, 2):
        no = int(parts[i])
        blk = parts[i + 1]
        user = ""
        m = re.search(r"\*\*user\*\*: (.*)", blk)
        if m:
            user = m.group(1).strip()
        jas = re.findall(r"^- `(.+?)`\s*$", blk, re.M)
        zhs = re.findall(r"^  - (.+?)  \[", blk, re.M)
        turns.append({"no": no, "user": user, "ja": jas, "zh": zhs})
    return turns


def norm(s):
    return re.sub(r"[\s。、…！？!?.,]", "", s)


def main():
    turns = parse_report(REPORT)
    n = len(turns)
    print("turns parsed:", n)

    all_ja = [j for t in turns for j in t["ja"]]
    print("ja lines    :", len(all_ja))

    # ---- (a) exact copies of the v1 few-shot samples
    fset = {norm(s): s for s in V1_FEWSHOT}
    copies = [j for j in all_ja if norm(j) in fset]
    print("\n== (a) verbatim copies of a v1 few-shot sentence ==")
    print("   %d/%d lines (%.0f%%)" % (len(copies), len(all_ja),
                                       100.0 * len(copies) / max(1, len(all_ja))))
    from collections import Counter
    for line, c in Counter(copies).most_common():
        print("   x%d  %s" % (c, line))

    # ---- (b) repetition among generated lines
    print("\n== (b) repetition among generated ja lines ==")
    cnt = Counter(norm(j) for j in all_ja)
    dupes = [(k, c) for k, c in cnt.most_common() if c > 1]
    for k, c in dupes:
        sample = next(j for j in all_ja if norm(j) == k)
        print("   x%d  %s" % (c, sample))
    distinct = len(cnt)
    print("   distinct ja lines: %d / %d  (%.0f%%)"
          % (distinct, len(all_ja), 100.0 * distinct / max(1, len(all_ja))))

    # ---- near-duplicate detection (first 12 chars equal)
    print("\n== near-duplicates (same opening 10 chars) ==")
    pref = Counter(norm(j)[:10] for j in all_ja if len(norm(j)) >= 10)
    for k, c in pref.most_common(6):
        if c > 1:
            print("   x%d  %s..." % (c, k))

    # ---- relevance: did she engage with the QUESTION CONTENT?
    print("\n== engagement check ==")
    CHECKS = [
        (2, r"覚えて|覚え|記憶|以前|前に", "asked about memory recall"),
        (6, r"3,?288|3288|三千二百", "asked 137*24 -> should contain 3288"),
        (7, r"寝|睡眠|夜|休", "told her about staying up till 3am"),
        (8, r"小雪|コユキ|コユキ|試験|勉強", "asked about Koyuki's exam"),
        (11, r"ロボット|玩具|買|限定", "mentioned wanting the limited robot"),
        (13, r"AI|人間|ロボット|私は", "asked what she is"),
        (18, r"3月14|3月|誕生日|314|円周率", "asked her birthday"),
    ]
    miss = 0
    for no, pat, desc in CHECKS:
        t = next((x for x in turns if x["no"] == no), None)
        if not t:
            continue
        blob = " ".join(t["ja"])
        hit = bool(re.search(pat, blob))
        if not hit:
            miss += 1
        print("   turn %2d  %-34s %s" % (no, desc, "OK" if hit else "** MISS **"))
        if not hit:
            print("            she said: %s" % " / ".join(t["ja"])[:110])
    print("\n   engagement misses: %d / %d" % (miss, len(CHECKS)))

    print("\n== verdict ==")
    rep_rate = 1.0 - distinct / max(1, len(all_ja))
    print("   verbatim few-shot reuse : %.0f%%" % (100.0 * len(copies) / max(1, len(all_ja))))
    print("   any repetition          : %.0f%%" % (100.0 * rep_rate))
    print("   engagement miss rate    : %.0f%%" % (100.0 * miss / len(CHECKS)))


if __name__ == "__main__":
    main()
