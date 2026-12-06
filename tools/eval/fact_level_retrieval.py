# -*- coding: utf-8 -*-
"""Retrieve individual FACTS, not whole event blobs.

Measured failure (ev_kiss_club, worst 0.00 across repeats): asked what the
"kiss club" is, she answers 「親親クラブって何ですか？」 - she does not know -
even though the fact is in her context.

Why: retrieval returned the whole bond1 entry, six facts at once, and the one
relevant clause sat in the middle of the list. The model had to find it among
five irrelevant siblings.

Fix: index every event fact as its own document, and present the top few
individual facts. The event title is kept as a heading so she still knows where
a memory comes from, but relevance is now decided per fact.

ASCII-only source.
"""

import io
import sys

RETRIEVAL = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\retrieval.py"
CONTEXT = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\context.py"

# 1) build a per-fact index next to the per-event one
OLD_INIT = """        self.event_index = BM25()
        self.event_rows = []"""
NEW_INIT = """        # Per-FACT index. Retrieving a whole event pulled six facts at once and
        # the relevant one got lost among its siblings (measured: she "did not
        # know" something that was in her context).
        self.fact_doc_index = BM25()
        self.fact_doc_rows = []

        self.event_index = BM25()
        self.event_rows = []"""

OLD_ADD = """            self.event_index.add(rec, rec["title"] + " " + " ".join(rec["facts"]))"""
NEW_ADD = """            self.event_index.add(rec, rec["title"] + " " + " ".join(rec["facts"]))
            for f in rec.get("facts") or []:
                doc = {"event": rec["id"], "title": rec["title"], "fact": f}
                self.fact_doc_rows.append(doc)
                self.fact_doc_index.add(doc, f)
        self.fact_doc_index.finalize()"""

# 2) expose it
OLD_STATS = """    def stats(self):"""
NEW_STATS = """    def event_facts(self, query, k=4):
        \"\"\"Individual memory facts, best match first.\"\"\"
        return self.fact_doc_index.search(query, k)

    def stats(self):"""

# 3) use it in the context block
OLD_CTX = """    parts.append(_events_block(r.events_near(user_text, 2)))"""
NEW_CTX = """    parts.append(_fact_lines(r.event_facts(user_text, 4)))"""

FACT_FN = '''def _fact_lines(hits, min_score=0.5):
    """Top individual memory facts, with the event they belong to as a heading."""
    hits = [(rec, s) for rec, s in hits if s >= min_score]
    if not hits:
        return ""
    lines = ["\\u3010\\u4f60\\u4eb2\\u8eab\\u7ecf\\u5386\\u8fc7\\u7684\\u4e8b\\u3011"
             "\\uff08\\u76f8\\u5173\\u7684\\u5c31\\u76f4\\u63a5\\u7528\\uff1b"
             "\\u8bf4\\u51fa\\u5177\\u4f53\\u5185\\u5bb9\\uff1a\\u6570\\u5b57\\u3001"
             "\\u4eba\\u540d\\u3001\\u7269\\u4ef6\\uff09"]
    seen_event = None
    for rec, _s in hits:
        if rec["event"] != seen_event:
            lines.append("- %s" % rec["title"])
            seen_event = rec["event"]
        lines.append("    \\u00b7 %s" % rec["fact"])
    return "\\n".join(lines)


'''


def patch_retrieval():
    t = io.open(RETRIEVAL, encoding="utf-8").read()
    if "fact_doc_index" in t:
        print("retrieval: already patched")
        return
    for old, new in ((OLD_INIT, NEW_INIT), (OLD_ADD, NEW_ADD),
                     (OLD_STATS, NEW_STATS)):
        assert old in t, "anchor missing: %s" % old[:40]
        t = t.replace(old, new, 1)
    io.open(RETRIEVAL, "w", encoding="utf-8", newline="\n").write(t)
    print("retrieval: per-fact index added")


def patch_context():
    t = io.open(CONTEXT, encoding="utf-8").read()
    if "_fact_lines" in t:
        print("context: already patched")
        return
    anchor = "def _events_block(hits):"
    assert anchor in t, "events block not found"
    t = t.replace(anchor, FACT_FN + anchor, 1)
    assert OLD_CTX in t, "context call not found"
    t = t.replace(OLD_CTX, NEW_CTX, 1)
    io.open(CONTEXT, "w", encoding="utf-8", newline="\n").write(t)
    print("context: fact-level memory block wired")


if __name__ == "__main__":
    patch_retrieval()
    patch_context()
    sys.exit(0)
