# -*- coding: utf-8 -*-
"""Local retrieval over the canon corpora.

Scope decision: this indexes what a reply actually needs, not the whole 150k-line
corpus.

    style index   1,493 Yuuka lines      -> how she says things (kills canned openers)
    scene index   698 episode titles     -> where a topic came from
    canon/relation/event  ~40 entries    -> facts, people, past events

Indexing all 150,748 scenario lines would cost hundreds of MB of postings for
content this pet does not yet use. Wide lore search can be added later without
changing this interface.

No tokenizer dependency on purpose: Japanese and Chinese have no word
delimiter, so the index uses character bigrams, which is the standard robust
choice when you cannot run MeCab/jieba at query time. Latin runs are indexed as
lowercased words.

ASCII-only source.
"""

import importlib.util
import io
import json
import math
import os
import re
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CANON_DIR = os.path.join(REPO, "core", "data", "canon")
JP_DIR = os.path.join(CANON_DIR, "jp")

# characters that carry no meaning for matching
STOP = set(" \t\r\n\u3000\u3001\u3002\uff01\uff1f\u300c\u300d\u300e\u300f"
           "\u3008\u3009\uff08\uff09\u3010\u3011\u2026\u2015\u30fb\uff0c\uff0e"
           ".,!?~-|/\\()[]{}<>\"'`*_=+;:%$#@&^")
CJK = re.compile("[\u3040-\u30ff\u4e00-\u9fff]")
LATIN = re.compile(r"[A-Za-z0-9]+")


def tokens(text):
    """Character bigrams for CJK, lowercase words for latin."""
    if not text:
        return []
    out = []
    for run in LATIN.findall(text):
        if len(run) >= 2:
            out.append(run.lower())
    chars = [c for c in text if CJK.match(c) and c not in STOP]
    for i in range(len(chars) - 1):
        out.append(chars[i] + chars[i + 1])
    if len(chars) == 1:
        out.append(chars[0])
    return out


class BM25(object):
    """Minimal BM25 over a list of documents."""

    def __init__(self, k1=1.4, b=0.72):
        self.k1 = k1
        self.b = b
        self.docs = []          # list of (payload, token list, len)
        self.df = {}
        self.postings = {}
        self.avgdl = 0.0

    def add(self, payload, text):
        toks = tokens(text)
        if not toks:
            return
        idx = len(self.docs)
        self.docs.append((payload, toks, len(toks)))
        for t in set(toks):
            self.df[t] = self.df.get(t, 0) + 1
            self.postings.setdefault(t, []).append(idx)

    def finalize(self):
        n = len(self.docs)
        self.avgdl = (sum(d[2] for d in self.docs) / n) if n else 0.0
        self._idf = {}
        for t, df in self.df.items():
            self._idf[t] = math.log(1.0 + (n - df + 0.5) / (df + 0.5))

    def search(self, query, k=5):
        q = tokens(query)
        if not q or not self.docs:
            return []
        scores = {}
        for t in q:
            idf = self._idf.get(t)
            if idf is None:
                continue
            for idx in self.postings.get(t, ()):
                payload, toks, dl = self.docs[idx]
                tf = toks.count(t)
                denom = tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl)
                scores[idx] = scores.get(idx, 0.0) + idf * (tf * (self.k1 + 1)) / denom
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:k]
        return [(self.docs[i][0], round(s, 3)) for i, s in ranked]

    def __len__(self):
        return len(self.docs)


def _load_jsonl(path):
    out = []
    if not os.path.isfile(path):
        return out
    with io.open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))
    return out


class Retrieval(object):
    """Facade the prompt assembler talks to."""

    def __init__(self, canon_dir=CANON_DIR):
        self.dir = canon_dir
        self.jp = os.path.join(canon_dir, "jp")

        # ---- style: her own lines
        self.style_index = BM25()
        self.style_rows = []
        for r in _load_jsonl(os.path.join(self.jp, "yuuka_lines.jsonl")):
            self.style_rows.append(r)
            self.style_index.add(r, r.get("ja", ""))
        self.style_index.finalize()

        # ---- scenes: titles
        self.scene_index = BM25()
        self.scenes = []
        scenes = {}
        p = os.path.join(self.jp, "scenes.json")
        if os.path.isfile(p):
            with io.open(p, encoding="utf-8") as fh:
                scenes = json.load(fh)
        for gid, s in scenes.items():
            rec = {"group": gid, "title": s.get("title", ""),
                   "subtitle": s.get("subtitle", "")}
            self.scenes.append(rec)
            self.scene_index.add(rec, rec["title"] + " " + rec["subtitle"])
        self.scene_index.finalize()

        # ---- canon / relations / events
        self.canon = self._read("canon.json", {})
        self.relations = self._read("relations.json", {})
        self.events = self._read("events.json", {})

        self.fact_index = BM25()
        self.fact_rows = []
        for group, items in (self.canon or {}).items():
            if not isinstance(items, list):
                continue
            for it in items:
                rec = {"group": group, "k": it.get("k", ""), "v": it.get("v", ""),
                       "src": it.get("src", "")}
                self.fact_rows.append(rec)
                self.fact_index.add(rec, "%s %s" % (rec["k"], rec["v"]))
        self.fact_index.finalize()

        # Per-FACT index. Retrieving a whole event pulled six facts at once and
        # the relevant one got lost among its siblings (measured: she "did not
        # know" something that was in her context).
        self.fact_doc_index = BM25()
        self.fact_doc_rows = []

        self.event_index = BM25()
        self.event_rows = []
        for ev in (self.events or {}).get("events", []):
            rec = {"id": ev.get("id"), "title": ev.get("title", ""),
                   "summary": ev.get("summary", ""), "facts": ev.get("facts", [])}
            self.event_rows.append(rec)
            self.event_index.add(rec, rec["title"] + " " + " ".join(rec["facts"]))
            for f in rec.get("facts") or []:
                doc = {"event": rec["id"], "title": rec["title"], "fact": f}
                self.fact_doc_rows.append(doc)
                self.fact_doc_index.add(doc, f)
        self.fact_doc_index.finalize()
        self.event_index.finalize()

        # alias table for people matching
        self.aliases = []
        for p in (self.relations or {}).get("people", []):
            keys = {p.get("ko"), p.get("ja"), p.get("zh"), p.get("en")}
            keys = {k for k in keys if k}
            self.aliases.append((p, keys))

        # bilingual triggers (see lexicon.py for why this exists)
        self.lexicon = []
        self.fact_keywords = {}
        lx = os.path.join(self.dir, "lexicon.py")
        if os.path.isfile(lx):
            spec = importlib.util.spec_from_file_location("canon_lexicon", lx)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            self.lexicon = getattr(mod, "LEXICON", [])
            self.fact_keywords = getattr(mod, "FACT_KEYWORDS", {})
        self._style_cursor = 0
        # her lines indexed by ending bucket, so anchors can cover her range
        self._bucket_pool = {}
        self._ref_endings = {}
        try:
            from . import rerank as _rr
            for _row in self.style_rows:
                _b = _rr.ending_bucket(_row.get("ja", ""))
                self._bucket_pool.setdefault(_b, []).append(_row)
            self._ref_endings, _ = _rr.ref_stats()
        except Exception:
            pass

    # ------------------------------------------------------- cross-lingual aid
    def expand_ja(self, text):
        """Chinese triggers -> Japanese keywords that appear in her lines."""
        extra = []
        for entry in self.lexicon:
            if any(z and z in text for z in entry.get("zh", [])):
                extra.extend(entry.get("ja", []))
        return extra

    def _read(self, name, default):
        p = os.path.join(self.dir, name)
        if not os.path.isfile(p):
            return default
        with io.open(p, encoding="utf-8") as fh:
            return json.load(fh)

    # ------------------------------------------------------------- queries
    ANCHOR_MIN = 14      # shorter lines are interjections, not phrasing models
    ANCHOR_MAX = 70      # longer lines are multi-clause monsters

    def _safe_anchor(self, rec):
        """Anchors must carry register, not information, and be a usable length."""
        ja = rec.get("ja", "") or ""
        if not (self.ANCHOR_MIN <= len(ja) <= self.ANCHOR_MAX):
            return False
        if any(ch.isdigit() for ch in ja):
            return False
        return True

    def style_anchors(self, query, k=3, output_counts=None):
        """Real Yuuka lines as phrasing anchors, chosen for RANGE as well as fit.

        Measured: desu/ne/yo/ka made up 80% of her generated endings while a dozen
        buckets she genuinely uses never appeared at all. Anchors were chosen by
        topical relevance only, so every turn showed the same polite register.
        Now: at most two topical anchors, the rest from the most under-represented
        ending buckets (against her corpus AND this session's output).
        """
        ja_extra = self.expand_ja(query)
        for p, _alias in self.people(query):
            if p.get("ja"):
                ja_extra.append(p["ja"])
        expanded = query + " " + " ".join(ja_extra)

        hits = self.style_index.search(expanded, k * 3)
        out, seen = [], set()

        for rec, score in hits:
            if score <= 0 or not self._safe_anchor(rec) or id(rec) in seen:
                continue
            out.append((rec, score))
            seen.add(id(rec))
            if len(out) >= min(2, k):
                break

        if len(out) < k and self._bucket_pool:
            out_counts = output_counts or {}
            total = sum(out_counts.values()) or 1
            deficits = []
            for bucket, pool in self._bucket_pool.items():
                ref = self._ref_endings.get(bucket, 0.0)
                if ref <= 0:
                    continue
                deficits.append((ref - out_counts.get(bucket, 0) / float(total),
                                 bucket, pool))
            deficits.sort(key=lambda x: -x[0])
            for _gap, _bucket, pool in deficits:
                if len(out) >= k:
                    break
                # among usable lines in this bucket, take the one closest to her
                # median sentence length - short interjections teach nothing
                cands = [c for c in pool
                         if id(c) not in seen and self._safe_anchor(c)]
                if cands:
                    cands.sort(key=lambda c: abs(len(c.get("ja", "")) - 27))
                    cand = cands[self._style_cursor % min(3, len(cands))]
                    out.append((cand, 0.0))
                    seen.add(id(cand))
        self._style_cursor += 1

        if len(out) < k and self.style_rows:
            n = len(self.style_rows)
            for i2 in range(k - len(out)):
                rec = self.style_rows[(self._style_cursor * 37 + i2 * 101) % n]
                if id(rec) in seen or not self._safe_anchor(rec):
                    continue
                out.append((rec, 0.0))
                seen.add(id(rec))
        return out

    def facts(self, query, k=4):
        """Canon facts: direct match plus keyword-triggered hits.

        A fact like "3 月 14 日" contains no bigram of "生日", so keyword
        triggers are what make questions about it actually resolve.
        """
        scored = {}
        for rec, s in self.fact_index.search(query, k * 2):
            scored[json.dumps(rec, ensure_ascii=False, sort_keys=True)] = (rec, s)
        for rec in self.fact_rows:
            trig = self.fact_keywords.get(rec["k"])
            if not trig:
                continue
            if any(t and t.lower() in query.lower() for t in trig):
                key = json.dumps(rec, ensure_ascii=False, sort_keys=True)
                prev = scored.get(key)
                boosted = 10.0 + (prev[1] if prev else 0.0)
                scored[key] = (rec, boosted)
        ranked = sorted(scored.values(), key=lambda kv: -kv[1])[:k]
        return ranked

    def events_near(self, query, k=2):
        return self.event_index.search(query, k)

    def scenes_near(self, query, k=2):
        return self.scene_index.search(query, k)

    def people(self, text):
        """Everyone mentioned by alias. Longest alias wins to avoid 'ノア' vs 'ノ'. """
        found = []
        for p, keys in self.aliases:
            best = None
            for k in keys:
                if k and k in text:
                    if best is None or len(k) > len(best):
                        best = k
            if best:
                found.append((p, best))
        return found

    def event_facts(self, query, k=4):
        """Individual memory facts, best match first."""
        return self.fact_doc_index.search(query, k)

    def stats(self):
        return {
            "style_docs": len(self.style_index),
            "scene_docs": len(self.scene_index),
            "fact_docs": len(self.fact_index),
            "event_docs": len(self.event_index),
            "people": len(self.aliases),
        }


# ------------------------------------------------------------------ self test
QUERIES = [
    "\u4f60\u751f\u65e5\u662f\u51e0\u53f7",                # birthday?
    "\u5c0f\u96ea\u8fd9\u6b21\u80fd\u8003\u53ca\u683c\u5417",  # Koyuki exam
    "\u8bfa\u4e9a\u6700\u8fd1\u600e\u4e48\u6837",            # Noa lately
    "\u53ea\u80fd\u5403\u767d\u9762\u5305\u4e86",            # white bread
    "\u6211\u597d\u7d2f\u554a",                              # tired
    "\u4f60\u662f\u4e0d\u662f AI",                            # are you an AI
]


def _selftest():
    r = Retrieval()
    print("index stats:", json.dumps(r.stats(), ensure_ascii=False))
    for q in QUERIES:
        print()
        print("=" * 70)
        print("Q:", q)
        ppl = r.people(q)
        if ppl:
            print("  people:", [(p["zh"], p["ja"], p["evidence"]) for p, _k in ppl])
        for rec, s in r.facts(q, 3):
            print("  fact  %.2f  [%s] %s" % (s, rec["group"], rec["v"][:60]))
        for rec, s in r.events_near(q, 2):
            print("  event %.2f  %s" % (s, rec["title"]))
        for rec, s in r.style_anchors(q, 3):
            print("  style %.2f  %s" % (s, rec["ja"][:60]))
    return 0


if __name__ == "__main__":
    sys.exit(_selftest())
