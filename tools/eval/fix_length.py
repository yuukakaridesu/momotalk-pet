# -*- coding: utf-8 -*-
"""Attack the ending distribution through sentence LENGTH.

Why this angle: her generated endings are desu+ne = 60% against 16% in her real
lines, and no amount of reranking moved it, because a reranker can only choose
among candidates the model already produced - and the model produced short
polite sentences. The two facts are connected: a 12-character sentence almost has
to stop at です/ね, while her real 25-27 character lines end in から / けど /
のに / のよ precisely BECAUSE they carry a subordinate clause.

Measured: her corpus median is 25 characters; generated output sits at 0.85x of
that. So the fix is to raise length, and let the endings follow.

Three changes:
  1. anchors must be a realistic length (14-70 chars), so half of them are not
     four-word interjections;
  2. when filling buckets, prefer candidates near the corpus median length;
  3. the length term in the reranker now actually bites below 0.8x.

ASCII-only source.
"""

import io
import sys

RETRIEVAL = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\retrieval.py"
RERANK = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\rerank.py"
CONTEXT = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\context.py"


def patch_retrieval():
    t = io.open(RETRIEVAL, encoding="utf-8").read()
    if "ANCHOR_MIN" in t:
        print("retrieval: already patched")
        return
    old = '''    def _safe_anchor(self, rec):
        """Anchors must carry register, not information."""
        ja = rec.get("ja", "") or ""
        if len(ja) < 8:
            return False
        if any(ch.isdigit() for ch in ja):
            return False
        return True'''
    new = '''    ANCHOR_MIN = 14      # shorter lines are interjections, not phrasing models
    ANCHOR_MAX = 70      # longer lines are multi-clause monsters

    def _safe_anchor(self, rec):
        """Anchors must carry register, not information, and be a usable length."""
        ja = rec.get("ja", "") or ""
        if not (self.ANCHOR_MIN <= len(ja) <= self.ANCHOR_MAX):
            return False
        if any(ch.isdigit() for ch in ja):
            return False
        return True'''
    assert old in t, "safe_anchor anchor"
    t = t.replace(old, new, 1)

    # bucket fill: prefer lines near the corpus median length
    old2 = '''                for off in range(len(pool)):
                    cand = pool[(self._style_cursor * 7 + off) % len(pool)]
                    if id(cand) not in seen and self._safe_anchor(cand):
                        out.append((cand, 0.0))
                        seen.add(id(cand))
                        break'''
    new2 = '''                # among usable lines in this bucket, take the one closest to her
                # median sentence length - short interjections teach nothing
                cands = [c for c in pool
                         if id(c) not in seen and self._safe_anchor(c)]
                if cands:
                    cands.sort(key=lambda c: abs(len(c.get("ja", "")) - 27))
                    cand = cands[self._style_cursor % min(3, len(cands))]
                    out.append((cand, 0.0))
                    seen.add(id(cand))'''
    assert old2 in t, "bucket fill anchor"
    t = t.replace(old2, new2, 1)
    io.open(RETRIEVAL, "w", encoding="utf-8", newline="\n").write(t)
    print("retrieval: length-aware anchors")


def patch_rerank():
    t = io.open(RERANK, encoding="utf-8").read()
    old = '''    ratio = mean / float(median)
    # 1.0 at parity, falling off outside 0.5x .. 1.8x
    if 0.5 <= ratio <= 1.8:
        return 1.0 - abs(math.log(ratio, 2)) * 0.5
    return 0.15'''
    new = '''    ratio = mean / float(median)
    # Measured output sits at 0.85x of her median, and short sentences are what
    # force the desu/ne endings, so being short now costs more than before.
    if ratio < 0.8:
        return max(0.0, 0.55 - (0.8 - ratio))
    if ratio <= 1.8:
        return 1.0 - abs(math.log(ratio, 2)) * 0.4
    return 0.2'''
    if old in t:
        t = t.replace(old, new, 1)
        io.open(RERANK, "w", encoding="utf-8", newline="\n").write(t)
        print("rerank: length term bites below 0.8x")
    else:
        print("rerank: length block not found (skipped)")


def patch_context():
    t = io.open(CONTEXT, encoding="utf-8").read()
    old = '"**\\u4e0d\\u8981\\u7167\\u6284\\u3001\\u4e0d\\u8981\\u6574\\u53e5\\u5957\\u7528**\\uff1a"'
    new = ('"**\\u4e0d\\u8981\\u7167\\u6284\\u3001\\u4e0d\\u8981\\u6574\\u53e5\\u5957\\u7528**\\u3002"\n'
           '             "\\u4f60\\u7684\\u53e5\\u5b50\\u4e00\\u822c 20\\uff5e40 \\u5b57\\uff0c"\n'
           '             "\\u5e38\\u5e26\\u4e00\\u4e2a\\u4ece\\u5c5e\\u5c0f\\u53e5\\uff1a"')
    if old in t:
        t = t.replace(old, new, 1)
        io.open(CONTEXT, "w", encoding="utf-8", newline="\n").write(t)
        print("context: length guidance added")
    else:
        print("context: style header anchor not found (skipped)")


if __name__ == "__main__":
    patch_retrieval()
    patch_rerank()
    patch_context()
    sys.exit(0)
