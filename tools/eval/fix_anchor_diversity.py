# -*- coding: utf-8 -*-
"""Bucket-balanced style anchors.

Measured gap: her generated endings are dominated by desu / ne / yo / ka while a
dozen ending buckets she genuinely uses - te, keredo, wa, ta, kara, tte, masen,
deshou, noyo, noni, ru - never appear at all.

The prompt was the reason. Anchors were chosen purely by topical BM25 relevance,
so every turn showed her the same polite-register lines, and the model mirrored
that narrow slice. What she needs to SEE is the range of her own endings.

Implementation: index her 1,493 lines by ending bucket once. Each turn takes at
most two topical anchors, then fills the remaining slots from the buckets that
are most under-represented relative to her real distribution (and in what she
has produced so far this session). Different turn, different bucket, so the
prompt finally shows her whole voice instead of its most polite corner.

ASCII-only source.
"""

import io
import sys

RETRIEVAL = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\retrieval.py"

OLD_INIT = """        self._style_cursor = 0
"""
NEW_INIT = """        self._style_cursor = 0
        # Index her real lines by ending bucket so anchors can be chosen to
        # cover the range of her endings, not just the topical best match.
        self._bucket_pool = {}
        try:
            from . import rerank as _rr
            for _row in self.style_rows:
                _b = _rr.ending_bucket(_row.get("ja", ""))
                self._bucket_pool.setdefault(_b, []).append(_row)
            self._ref_endings, _ = _rr.ref_stats()
        except Exception:
            self._bucket_pool = {}
            self._ref_endings = {}
"""

OLD_STYLE = '''    def style_anchors(self, query, k=3):
        """Real Yuuka lines as phrasing anchors.

        Cross-lingual: the query is Chinese, the corpus Japanese, so the
        lexicon expands the query into Japanese keywords first. If the result is
        still thin, top up with rotating real lines - for style work a varied
        anchor is more useful than a topical one, and this is what stops the
        model from reusing the same opener every turn.
        """
        ja_extra = self.expand_ja(query)
        # A person mentioned by name should pull HER OWN Japanese name only.
        # Expanding a whole club's name list (the old "relation" lexicon entry)
        # made "Noa" and "Koyuki" return the same anchors, which is exactly the
        # sameness this layer exists to avoid.
        for p, _alias in self.people(query):
            if p.get("ja"):
                ja_extra.append(p["ja"])
        expanded = query + " " + " ".join(ja_extra)
        hits = self.style_index.search(expanded, k * 3)
        # Anchors must carry register, not information. A numeric anchor
        # ("値段は……1万円！？") got copied as if it were a canon fact, so
        # lines containing digits/currency are excluded from this block.
        def _safe(rec):
            ja = rec.get("ja", "") or ""
            if any(ch.isdigit() for ch in ja):
                return False
            return len(ja) >= 8

        strong = [h for h in hits if h[1] > 0 and _safe(h[0])]
        weak = [h for h in hits if h[1] > 0
                and len(h[0].get("ja", "")) < 8
                and not any(c.isdigit() for c in h[0].get("ja", ""))]
        out = (strong + weak)[:k]
        if len(out) < k and self.style_rows:
            n = len(self.style_rows)
            seen = {id(rec) for rec, _ in out}
            for i in range(k - len(out)):
                rec = self.style_rows[(self._style_cursor * 37 + i * 101) % n]
                if id(rec) in seen:
                    continue
                seen.add(id(rec))
                out.append((rec, 0.0))
            self._style_cursor += 1
        return out
'''

NEW_STYLE = '''    def _safe_anchor(self, rec):
        """Anchors must carry register, not information."""
        ja = rec.get("ja", "") or ""
        if len(ja) < 8:
            return False
        if any(ch.isdigit() for ch in ja):
            # a numeric anchor was copied as a canon fact (a price quote)
            return False
        return True

    def style_anchors(self, query, k=3, output_counts=None):
        """Real Yuuka lines as phrasing anchors.

        Two jobs, and they conflict: be topically relevant, and show enough of
        her RANGE that the model does not collapse into one polite register.
        Measured on 15 generated lines, desu/ne/yo/ka made up 80% of endings
        while a dozen buckets she uses never appeared.

        So: at most two topical anchors, then fill the rest from the ending
        buckets that are most under-represented, both against her real corpus
        and against what she has produced this session.
        """
        ja_extra = self.expand_ja(query)
        # A person mentioned by name should pull HER OWN Japanese name only.
        for p, _alias in self.people(query):
            if p.get("ja"):
                ja_extra.append(p["ja"])
        expanded = query + " " + " ".join(ja_extra)

        hits = self.style_index.search(expanded, k * 3)
        out, seen = [], set()

        # 1) topical, capped at two
        for rec, score in hits:
            if score <= 0 or not self._safe_anchor(rec):
                continue
            if id(rec) in seen:
                continue
            out.append((rec, score))
            seen.add(id(rec))
            if len(out) >= min(2, k):
                break

        # 2) bucket coverage for the rest
        if len(out) < k and self._bucket_pool:
            from . import rerank as _rr
            out_counts = output_counts or {}
            out_total = sum(out_counts.values()) or 1
            deficits = []
            for bucket, pool in self._bucket_pool.items():
                ref = self._ref_endings.get(bucket, 0.0)
                if ref <= 0:
                    continue
                produced = out_counts.get(bucket, 0) / float(out_total)
                deficits.append((ref - produced, bucket, pool))
            deficits.sort(reverse=True, key=lambda x: x[0])
            for _gap, bucket, pool in deficits:
                if len(out) >= k:
                    break
                picked = None
                for off in range(len(pool)):
                    cand = pool[(self._style_cursor * 7 + off) % len(pool)]
                    if id(cand) not in seen and self._safe_anchor(cand):
                        picked = cand
                        break
                if picked is not None:
                    out.append((picked, 0.0))
                    seen.add(id(picked))
        self._style_cursor += 1

        # 3) last resort: any safe line
        if len(out) < k and self.style_rows:
            n = len(self.style_rows)
            for i in range(k - len(out)):
                rec = self.style_rows[(self._style_cursor * 37 + i * 101) % n]
                if id(rec) in seen or not self._safe_anchor(rec):
                    continue
                out.append((rec, 0.0))
                seen.add(id(rec))
        return out
'''


def main():
    t = io.open(RETRIEVAL, encoding="utf-8").read()
    if "_bucket_pool" in t:
        print("retrieval: already patched")
        return
    assert OLD_INIT in t, "init anchor missing"
    t = t.replace(OLD_INIT, NEW_INIT, 1)
    assert OLD_STYLE in t, "style_anchors anchor missing"
    t = t.replace(OLD_STYLE, NEW_STYLE, 1)
    io.open(RETRIEVAL, "w", encoding="utf-8", newline="\n").write(t)
    print("retrieval: bucket-balanced anchors installed")


if __name__ == "__main__":
    sys.exit(main())
