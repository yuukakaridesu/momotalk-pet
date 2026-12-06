# -*- coding: utf-8 -*-
"""Settle JSD with one large pooled sample plus per-batch spread.

Why this exists: three style runs of the same build gave JSD 0.282, 0.290 and
0.328. A claim like "JSD dropped from 0.341 to 0.286" is not defensible when the
spread is 0.046 wide.

This generates several batches, reports JSD for each batch (so the spread is
visible) and for all batches pooled (a tighter estimate), and prints the ending
distribution next to her real one so the number is never read in isolation.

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
    "\u4f60\u5bf9\u672a\u6765\u6709\u4ec0\u4e48\u8ba1\u5212\uff1f",
    "\u6709\u4ec0\u4e48\u60f3\u5bf9\u6211\u8bf4\u7684\u5417\uff1f",
    "\u4f60\u559c\u6b22\u4ec0\u4e48\u98df\u7269\uff1f",
    "\u4f60\u89c9\u5f97\u6211\u4eca\u5929\u8868\u73b0\u600e\u4e48\u6837\uff1f",
    "\u5468\u672b\u6709\u4ec0\u4e48\u6253\u7b97\uff1f",
]


def dist_of(tokens):
    c = {}
    for t in tokens:
        c[t] = c.get(t, 0) + 1
    n = sum(c.values()) or 1
    return {k: v / n for k, v in c.items()}


def main(batches=3, reps=8, model="8b"):
    from yuuka.engine import Engine

    ref_counts = {}
    with io.open(REF, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                ja = json.loads(line).get("ja", "")
                if ja:
                    b = rerank.ending_bucket(ja)
                    ref_counts[b] = ref_counts.get(b, 0) + 1
    ref_dist = dist_of([b for b, n in ref_counts.items() for _ in range(n)])

    eng = Engine(model_key=model, use_tts=False, max_sentences=2, use_context=True)
    eng.start()
    all_tokens = []
    lens = []
    batch_jsd = []
    try:
        for bi in range(batches):
            toks = []
            for _ in range(reps):
                for q in PROMPTS:
                    eng.clear_history()
                    turn = eng.ask(q, speak=False)
                    for l in turn.lines:
                        toks.append(rerank.ending_bucket(l.ja))
                        lens.append(len(l.ja))
            all_tokens.extend(toks)
            j = rerank.jsd if hasattr(rerank, "jsd") else None
            # local JSD (same definition the evaluator uses)
            g = dist_of(toks)
            import math
            keys = set(g) | set(ref_dist)
            js = 0.0
            for k in keys:
                a = g.get(k, 0.0)
                b2 = ref_dist.get(k, 0.0)
                m = (a + b2) / 2.0
                if a > 0:
                    js += 0.5 * a * math.log(a / m, 2)
                if b2 > 0:
                    js += 0.5 * b2 * math.log(b2 / m, 2)
            batch_jsd.append(round(js, 4))
            print("batch %d: %d lines  JSD=%.4f" % (bi + 1, len(toks), js))
    finally:
        eng.stop()

    import math
    g = dist_of(all_tokens)
    keys = set(g) | set(ref_dist)
    js = 0.0
    for k in keys:
        a = g.get(k, 0.0)
        b2 = ref_dist.get(k, 0.0)
        m = (a + b2) / 2.0
        if a > 0:
            js += 0.5 * a * math.log(a / m, 2)
        if b2 > 0:
            js += 0.5 * b2 * math.log(b2 / m, 2)

    ref_mean = 25.9
    print()
    print("POOLED: %d lines  JSD=%.4f   (per-batch %s)" % (len(all_tokens), js, batch_jsd))
    print("spread across batches: %.4f" % (max(batch_jsd) - min(batch_jsd)))
    print("mean length %.1f vs ref %.1f (ratio %.2f)"
          % (sum(lens) / len(lens), ref_mean, (sum(lens) / len(lens)) / ref_mean))
    print()
    print("%-10s %8s %8s" % ("bucket", "ref%", "gen%"))
    for b in sorted(set(ref_dist) | set(g), key=lambda x: -ref_dist.get(x, 0))[:10]:
        print("%-10s %7.1f%% %7.1f%%" % (b, 100 * ref_dist.get(b, 0), 100 * g.get(b, 0)))
    return 0


if __name__ == "__main__":
    b = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    r = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    m = sys.argv[3] if len(sys.argv) > 3 else "8b"
    sys.exit(main(b, r, m))
