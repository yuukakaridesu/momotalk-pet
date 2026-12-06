# -*- coding: utf-8 -*-
"""Fix the style scorer: likelihood rewards the mode, not the distribution.

Measured symptom (16 generated lines vs 1,493 real ones):

    ending      real    generated
    other       47.7%   18.8%
    ne           9.4%   37.5%   <- +28 points
    desu_masu    5.8%   25.0%   <- +19 points
    no/te/wa/ta/tte/noyo/i/ru  1-5% each   0%

Root cause is in MY scorer, not the model: `_style_score` averaged
log p(bucket) under the reference distribution. That is maximised by the MODAL
bucket, so whenever reranking engaged it actively pushed her toward ね and
です/ます and away from the varied endings she actually uses.

The replacement scores DISTRIBUTION MATCH: a candidate is rewarded when its
ending buckets are under-represented in what she has produced so far this
session relative to their share in her real corpus. Overused buckets get
penalised. That turns the scorer from "be as ordinary as possible" into
"spread out like she actually talks", and it is measurable with JSD.

A second, cheaper lever: if the first candidate lands on a badly overused
bucket, draw another candidate and pick the better-matching one.

ASCII-only source.
"""

import io
import sys

RERANK = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\rerank.py"
ENGINE = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

NEW_STYLE = '''def bucket_shares(counts):
    total = sum(counts.values()) or 1
    return {k: v / float(total) for k, v in counts.items()}


def _style_score(lines, output_counts=None, weight=4.0):
    """Reward ending buckets that are UNDERSERVED relative to her real speech.

    Likelihood (the previous implementation) is maximised by the modal bucket and
    therefore drove her toward ね/ですます - the opposite of her actual variety.
    This scores the gap between the reference share and the share she has been
    producing, so the function pulls the running output distribution toward the
    reference instead of collapsing onto its peak.
    """
    dist, _median = ref_stats()
    if not lines:
        return 0.0
    out = bucket_shares(output_counts or {})
    total = 0.0
    for ln in lines:
        b = ending_bucket(getattr(ln, "ja", ""))
        ref = dist.get(b, 0.0)
        seen = out.get(b, 0.0)
        # positive when this bucket is rarer in her recent speech than in the
        # corpus; negative when she is overusing it
        total += (ref - seen) * weight
    return max(-1.0, min(1.0, total / len(lines)))


def overused(lines, output_counts=None, factor=1.5):
    """True when a candidate leans on a bucket she overuses already."""
    dist, _ = ref_stats()
    out = bucket_shares(output_counts or {})
    for ln in lines:
        b = ending_bucket(getattr(ln, "ja", ""))
        ref = dist.get(b, 0.0)
        if ref <= 0:
            continue
        if out.get(b, 0.0) > ref * factor:
            return True, b
    return False, None
'''

OLD_STYLE_START = "def _style_score(lines):"
OLD_STYLE_END = "def _length_score(lines):"


def patch_rerank():
    t = io.open(RERANK, encoding="utf-8").read()
    if "def bucket_shares" in t:
        print("rerank: already patched")
        return
    i = t.find(OLD_STYLE_START)
    j = t.find(OLD_STYLE_END)
    assert i > 0 and j > i, "style score block not found"
    t = t[:i] + NEW_STYLE + "\n\n" + t[j:]

    # score() must accept and forward the running histogram
    old = ('def score(lines, user_text, retrieval=None, hard_problems=None, recent_ja=None,\n'
           '          weights=None):')
    new = ('def score(lines, user_text, retrieval=None, hard_problems=None, recent_ja=None,\n'
           '          weights=None, output_counts=None):')
    assert old in t, "score signature"
    t = t.replace(old, new, 1)
    old2 = '        "style": _style_score(lines),'
    new2 = '        "style": _style_score(lines, output_counts),'
    assert old2 in t, "style call"
    t = t.replace(old2, new2, 1)
    io.open(RERANK, "w", encoding="utf-8", newline="\n").write(t)
    print("rerank: distribution-matching style score installed")


def patch_engine():
    t = io.open(ENGINE, encoding="utf-8").read()
    if "_bucket_counts" in t:
        print("engine: already patched")
        return
    # state
    old = '        self._ctx_text = ""        # this turn context block, for echo check\n'
    new = (old +
           '        # running histogram of sentence endings, so style selection can\n'
           '        # pull toward her real distribution instead of the modal bucket\n'
           '        self._bucket_counts = {}\n')
    assert old in t, "state anchor"
    t = t.replace(old, new, 1)

    # pass histogram into scoring
    old2 = ('            total, breakdown = rerank.score(\n'
            '                lines, user_text, retrieval=retr,\n'
            '                hard_problems=list(getattr(check, "hard", []) or []),\n'
            '                recent_ja=self._recent_ja)')
    new2 = ('            total, breakdown = rerank.score(\n'
            '                lines, user_text, retrieval=retr,\n'
            '                hard_problems=list(getattr(check, "hard", []) or []),\n'
            '                recent_ja=self._recent_ja,\n'
            '                output_counts=self._bucket_counts)')
    assert old2 in t, "score call"
    t = t.replace(old2, new2, 1)

    # trigger extra candidates when the first leans on an overused bucket
    old3 = ('        best_score = self._score(lines, user_text, check)\n'
            '        n_extra = 0\n'
            '        while not check.ok and n_extra < max(0, self.rerank_n - 1):')
    new3 = ('        best_score = self._score(lines, user_text, check)\n'
            '        n_extra = 0\n'
            '        # Also escalate on style: if she reached for a bucket she already\n'
            '        # overuses, one more candidate is drawn and the better-matching\n'
            '        # one wins. Measured need: ね/ですます were 4x over-represented.\n'
            '        _over, _ = rerank.overused(lines, self._bucket_counts)\n'
            '        need_more = (not check.ok) or _over\n'
            '        while need_more and n_extra < max(0, self.rerank_n - 1):\n'
            '            need_more = False')
    n3 = t.count(old3)
    assert n3 >= 1, "selection loop anchor"
    t = t.replace(old3, new3)
    io.open(ENGINE, "w", encoding="utf-8", newline="\n").write(t)
    print("engine: histogram plumbed (%d selection sites)" % n3)


def main():
    patch_rerank()
    patch_engine()
    return 0


if __name__ == "__main__":
    sys.exit(main())
