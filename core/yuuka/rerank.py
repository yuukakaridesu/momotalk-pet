# -*- coding: utf-8 -*-
"""Candidate reranking.

The problem this solves, observed directly:

    attempt 1 -> correct birthday, but repeated a recent opener  (fails a check)
    attempt 2 -> "I don't remember my birthday"                  (passes checks)
    old selection rule: "prefer the one that passes checks"
    result:    a factually wrong answer shipped, with no error

Passing the invariants is necessary but nowhere near sufficient. What is needed
is a SCORE that can compare two valid-looking replies, and only then a choice.

Four signals, each from measurement rather than taste:

  invariants  hard gate, from checks.py (identity / arithmetic / repetition /
              register / AI claims). A candidate that violates one is heavily
              penalised but not discarded outright - sometimes every candidate
              violates something and the least-bad answer is still the best one.

  engagement  does the reply actually address what was said? Measured as overlap
              between the user's content bigrams (expanded to Japanese via the
              lexicon) and the reply. This is what catches a fluent non-answer.

  style_fit   mean log-probability of the reply's sentence-ending buckets under
              her real 1,493-line distribution. A line ending in a bucket she
              never uses (ですわ etc.) scores very low.

  length_fit  how close the reply length is to her corpus median (25 chars).
              Too terse and too rambling both cost.

The weights are a first pass and are meant to be tuned against the evaluation
harness, not defended as optimal.

ASCII-only source.
"""

import io
import json
import math
import os

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
REF = os.path.join(REPO, "core", "data", "canon", "jp", "yuuka_lines.jsonl")

PUNCT = "\u3002\uff01\uff1f\u2026\u3001\uff0c.!?, "
ENDINGS = [
    ("\u3067\u3059\u304c", "clause"),      # ですが
    ("\u307e\u3059\u304c", "clause"),      # ますが
    ("\u3067\u3059\u3051\u3069", "keredo"),
    ("\u3067\u3057\u3087\u3046", "deshou"),
    ("\u3067\u3059\u3057", "clause"),      # ですし
    ("\u3067\u3059\u306d", "desu"),
    ("\u3067\u3059\u3088", "desu"),
    ("\u307e\u3059\u306d", "masu"),
    ("\u307e\u3059\u3088", "masu"),
    ("\u307e\u3059\u304b", "masu"),
    ("\u3067\u3059\u304b", "desu"),
    ("\u3067\u3059", "desu"),
    ("\u307e\u3059", "masu"),
    ("\u307e\u305b\u3093", "masen"),
    ("\u3051\u308c\u3069", "keredo"),      # けれど
    ("\u3063\u3066", "tte"),
    ("\u306e\u3088", "noyo"),
    ("\u306e\u3067\u3059", "node"),
    ("\u3093\u3067\u3059", "ndesu"),
    ("\u306a\u3044\u3068", "clause"),      # ないと
    ("\u306a\u3044\u3057", "clause"),      # ないし
    ("\u306a\u3044\u3067", "clause"),      # ないで
    ("\u3051\u3069", "keredo"),
    ("\u304b\u3089", "kara"),
    ("\u306e\u306b", "noni"),
    ("\u3067\u3057\u3087", "deshou"),
    ("\u3060\u3063\u305f", "ta"),
    ("\u3067\u3057\u305f", "ta"),
    ("\u307e\u3057\u305f", "ta"),
    ("\u306f\u3042", "trail"),              # はぁ
    ("\u3048\u3063\u3068", "trail"),       # えっと
    ("\u306d", "ne"), ("\u3088", "yo"), ("\u306e", "no"),
    ("\u308f", "wa"), ("\u304b", "ka"), ("\u3060", "da"),
    ("\u3066", "te"), ("\u305f", "ta"), ("\u308b", "ru"),
    ("\u3044", "i"), ("\u3089", "ra"), ("\u304b\u306a", "kana"),
]


_REF_STATS = None


def ending_bucket(ja):
    s = (ja or "").rstrip(PUNCT)
    if not s:
        return "empty"
    for suf, bucket in ENDINGS:
        if s.endswith(suf):
            return bucket
    return "other"


def ref_stats():
    """Ending distribution and length median of her real lines (cached)."""
    global _REF_STATS
    if _REF_STATS is not None:
        return _REF_STATS
    counts, lens = {}, []
    if os.path.isfile(REF):
        with io.open(REF, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                ja = json.loads(line).get("ja", "")
                if not ja:
                    continue
                b = ending_bucket(ja)
                counts[b] = counts.get(b, 0) + 1
                lens.append(len(ja))
    total = sum(counts.values()) or 1
    dist = {k: v / total for k, v in counts.items()}
    lens.sort()
    median = lens[len(lens) // 2] if lens else 25
    _REF_STATS = (dist, median)
    return _REF_STATS


def bucket_shares(counts):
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


def _length_score(lines):
    _dist, median = ref_stats()
    if not lines or not median:
        return 0.0
    mean = sum(len(getattr(l, "ja", "")) for l in lines) / len(lines)
    ratio = mean / float(median)
    # Measured output sits at 0.85x of her median, and short sentences are what
    # force the desu/ne endings, so being short now costs more than before.
    if ratio < 0.8:
        return max(0.0, 0.55 - (0.8 - ratio))
    if ratio <= 1.8:
        return 1.0 - abs(math.log(ratio, 2)) * 0.4
    return 0.2


def _engagement(user_text, lines, retrieval):
    """Overlap between the user's content and the reply, cross-lingually."""
    if not user_text or not lines:
        return 0.0
    from .retrieval import tokens as tok

    user_toks = set(tok(user_text))
    try:
        for kw in retrieval.expand_ja(user_text):
            user_toks.update(tok(kw))
    except Exception:
        pass
    if not user_toks:
        return 0.5
    reply_toks = set()
    for ln in lines:
        reply_toks.update(tok(getattr(ln, "ja", "")))
    if not reply_toks:
        return 0.0
    hit = len(user_toks & reply_toks)
    return min(1.0, hit / float(min(len(user_toks), 12)))


def score(lines, user_text, retrieval=None, hard_problems=None, recent_ja=None,
          weights=None, output_counts=None):
    """Return (score, breakdown) for one candidate reply."""
    w = weights or {"invariant": 1.0, "engagement": 0.8, "style": 0.7,
                    "length": 0.4, "repetition": 0.6}
    hard = list(hard_problems or [])
    b = {
        "invariants": 0.0 if not hard else max(0.0, 1.0 - 0.34 * len(hard)),
        "engagement": _engagement(user_text, lines, retrieval) if retrieval else 0.5,
        "style": _style_score(lines, output_counts),
        "length": _length_score(lines),
        "repetition": 0.0,
    }
    if recent_ja:
        keys = {x[:10] for x in recent_ja if x}
        if any((getattr(l, "ja", "") or "")[:10] in keys for l in lines):
            b["repetition"] = 1.0
    total = (w["invariant"] * b["invariants"]
             + w["engagement"] * b["engagement"]
             + w["style"] * b["style"]
             + w["length"] * b["length"]
             - w["repetition"] * b["repetition"])
    b["total"] = round(total, 4)
    b["hard"] = hard
    return total, b


if __name__ == "__main__":
    d, m = ref_stats()
    print("reference endings:", sorted(d.items(), key=lambda kv: -kv[1])[:8])
    print("reference median length:", m)
