# -*- coding: utf-8 -*-
"""Diagnose the style gap bucket by bucket.

JSD alone says "her endings differ from her real endings"; it does not say WHERE.
This prints, for each canonical ending bucket:
    reference share | generated share | delta

so the fix can target the buckets that are actually off instead of guessing.

ASCII-only source.
"""

import io
import json
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, REPO + r"\core")

from yuuka import rerank  # noqa: E402

REF = REPO + r"\core\data\canon\jp\yuuka_lines.jsonl"

PROMPTS = [
    "\u4eca\u5929\u8fc7\u5f97\u600e\u4e48\u6837\uff1f",
    "\u4f60\u6700\u8fd1\u5728\u5fd9\u4ec0\u4e48\uff1f",
    "\u4f60\u5bf9\u6211\u7684\u5370\u8c61\u662f\u4ec0\u4e48\uff1f",
    "\u8bf4\u70b9\u4f60\u559c\u6b22\u7684\u4e1c\u897f\u5427\u3002",
    "\u4eca\u5929\u5de5\u4f5c\u7d2f\u5417\uff1f",
    "\u4f60\u89c9\u5f97\u6211\u8fd9\u4e2a\u4eba\u600e\u4e48\u6837\uff1f",
    "\u4f60\u6709\u4ec0\u4e48\u60f3\u5bf9\u6211\u8bf4\u7684\u5417\uff1f",
    "\u4f60\u559c\u6b22\u5403\u4ec0\u4e48\uff1f",
]


def main():
    from yuuka.engine import Engine

    eng = Engine(model_key="8b", use_tts=False, max_sentences=2, use_context=True)
    eng.start()
    gen = []
    try:
        for q in PROMPTS:
            eng.clear_history()
            eng._recent_ja = []
            turn = eng.ask(q, speak=False)
            for l in turn.lines:
                gen.append(l.ja)
    finally:
        eng.stop()

    ref_counts = {}
    with io.open(REF, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            ja = json.loads(line).get("ja", "")
            if ja:
                b = rerank.ending_bucket(ja)
                ref_counts[b] = ref_counts.get(b, 0) + 1
    gen_counts = {}
    for ja in gen:
        b = rerank.ending_bucket(ja)
        gen_counts[b] = gen_counts.get(b, 0) + 1

    rn = sum(ref_counts.values()) or 1
    gn = sum(gen_counts.values()) or 1
    buckets = sorted(set(ref_counts) | set(gen_counts),
                     key=lambda b: -ref_counts.get(b, 0))

    print("generated %d lines, reference %d lines" % (gn, rn))
    print()
    print("%-10s %8s %8s %8s" % ("bucket", "ref%", "gen%", "delta"))
    for b in buckets:
        r = 100.0 * ref_counts.get(b, 0) / rn
        g = 100.0 * gen_counts.get(b, 0) / gn
        flag = ""
        if abs(g - r) >= 8:
            flag = "  <== " + ("too rare" if g < r else "too common")
        print("%-10s %7.1f%% %7.1f%% %+7.1f%s" % (b, r, g, g - r, flag))

    print()
    print("sample generated lines:")
    for ja in gen[:12]:
        print("   [%s] %s" % (rerank.ending_bucket(ja), ja[:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
