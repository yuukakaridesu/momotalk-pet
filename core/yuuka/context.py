# -*- coding: utf-8 -*-
"""Assemble the retrieved context for one turn.

This is the module that turns "she is a language model with a persona prompt"
into "she is Yuuka, who knows things and remembers people". Every block here is
RETRIEVED per turn from real telemetry:

    facts   canon.json      - the setting, so the birthday stops being invented
    people  relations.json  - aliases, gender, how she relates to them
    events  events.json     - bond-story history she can actually reference
    style   her own lines   - phrasing anchors from 1,493 real lines

Design notes:
  * Blocks are only emitted when something matched. An empty block is noise that
    costs tokens and distracts the model.
  * The style block explicitly says "do not copy these sentences". The earlier
    fragment-based prompt produced canned openers; the instruction plus PER-TURN
    DIFFERENT anchors is what breaks that loop.
  * Nothing here invents content - it only renders what retrieval returned.

ASCII-only source.
"""

import os
import re
import sys

from .retrieval import Retrieval

_RETR = None


def get_retrieval():
    """Lazily build the (single) retrieval index."""
    global _RETR
    if _RETR is None:
        _RETR = Retrieval()
    return _RETR


def _facts_block(hits):
    if not hits:
        return ""
    lines = ["\u3010\u4f60\u786e\u5b9a\u77e5\u9053\u7684\u4e8b\u3011"
             "\uff08\u4e0b\u9762\u662f\u4f60\u81ea\u5df1\u7684\u8bbe\u5b9a\u4e0e"
             "\u7ecf\u5386\uff0c\u76f4\u63a5\u5f53\u4f5c\u5df2\u77e5\uff0c"
             "\u4e0d\u8981\u6000\u7591\u3001\u4e0d\u8981\u53cd\u95ee\uff09"]
    seen = set()
    for rec, _s in hits:
        v = rec.get("v") or ""
        if not v or v in seen:
            continue
        seen.add(v)
        lines.append("- %s" % v)
    return "\n".join(lines) if len(lines) > 1 else ""


def _people_block(people):
    if not people:
        return ""
    lines = ["\u3010\u4e0b\u9762\u63d0\u5230\u7684\u4eba\u3011"
             "\uff08\u88ab\u95ee\u300c\u67d0\u4eba\u662f\u8c01\u300d\u65f6\uff0c"
             "\u8bf4\u7684\u662f\u4ed6/\u5979\uff0c\u4e0d\u662f\u4f60\uff1b"
             "\u5148\u70b9\u51fa\u8fd9\u4e2a\u4eba\u7684\u540d\u5b57\uff0c"
             "\u518d\u8bf4\u4f60\u4eec\u7684\u5173\u7cfb\uff09"]
    for p, _alias in people:
        bits = ["%s\uff08%s\uff09" % (p.get("ja", ""), p.get("zh", ""))]
        if p.get("gender"):
            bits.append("\u6027\u522b\uff1a%s" % p["gender"])
        if p.get("role"):
            bits.append(p["role"])
        if p.get("relation"):
            bits.append("\u4e0e\u4f60\uff1a%s" % p["relation"])
        if p.get("note"):
            bits.append(p["note"])
        lines.append("- " + "\uff1b".join(b for b in bits if b))
    return "\n".join(lines)


NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


MULT = {"万": 10000, "亿": 100000000, "千": 1000, "百": 100}
NUM_WITH_UNIT = re.compile(r"(\d[\d,]*)\s*([万亿千百])?")


def _numbers_in(text):
    """Numbers in a fact, via the shared parser (handles \u4e07 units)."""
    try:
        from . import arithmetic as _arith
        return {str(n) for n in _arith.all_numbers(text)}
    except Exception:
        return set()


def _fact_lines(hits, min_score=0.5):
    """Top individual memory facts, with the event they belong to as a heading."""
    hits = [(rec, s) for rec, s in hits if s >= min_score]
    if not hits:
        return ""
    lines = ["\u3010\u4f60\u4eb2\u8eab\u7ecf\u5386\u8fc7\u7684\u4e8b\u3011"
             "\uff08\u76f8\u5173\u7684\u5c31\u76f4\u63a5\u7528\uff1b"
             "\u8bf4\u51fa\u5177\u4f53\u5185\u5bb9\uff1a\u6570\u5b57\u3001"
             "\u4eba\u540d\u3001\u7269\u4ef6\uff09"]
    seen_event = None
    for rec, _s in hits:
        if rec["event"] != seen_event:
            lines.append("- %s" % rec["title"])
            seen_event = rec["event"]
        lines.append("    \u00b7 %s" % rec["fact"])
    return "\n".join(lines)


def _events_block(hits):
    if not hits:
        return ""
    lines = ["\u3010\u76f8\u5173\u7684\u5f80\u4e8b\u3011"
             "\uff08\u4f60\u4eb2\u8eab\u7ecf\u5386\u8fc7\u3002\u5982\u679c\u95ee\u9898"
             "\u6d89\u53ca\u4e0b\u9762\u7684\u4e8b\uff0c\u5c31\u628a\u5177\u4f53\u5185\u5bb9\u8bf4\u51fa\u6765\uff1a\u6570\u5b57\u3001\u4eba\u540d\u3001\u7269\u4ef6\uff0c\u4e0d\u8981\u53ea\u8bf4\u611f\u60f3\uff09"]
    for rec, _s in hits:
        facts = rec.get("facts") or []
        if facts:
            # Six, not four. With four the bond-story entry lost its fifth
            # fact - the "over 5,000 yen needs approval" rule - and she
            # invented "over 10,000" instead. Truncation changed an answer.
            # One fact per line. Joined into a single paragraph, a
            # specific clause (e.g. the kiss-club misunderstanding) was
            # present yet unusable - she answered it wrongly.
            lines.append("- %s" % rec.get("title", ""))
            for f in facts[:6]:
                lines.append("    \u00b7 %s" % f)
        else:
            lines.append("- %s\uff1a%s" % (rec.get("title", ""), rec.get("summary", "")))
    return "\n".join(lines)


def _style_block(hits):
    if not hits:
        return ""
    lines = ["\u3010\u8bed\u6c14\u53c2\u8003\u3011"
             "\u4e0b\u9762\u662f\u4f60\u771f\u6b63\u8bf4\u8fc7\u7684\u53e5\u5b50\u3002"
             "\u53ea\u770b\u8bed\u6c14\u3001\u53e5\u5c3e\u3001\u8282\u594f\uff0c"
             "**\u4e0d\u8981\u7167\u6284\u3001\u4e0d\u8981\u6574\u53e5\u5957\u7528**\u3002"
             "\u4f60\u7684\u53e5\u5b50\u4e00\u822c 25\uff5e45 \u5b57\uff0c"
             "\u5e38\u5e26\u4e00\u4e2a\u4ece\u5c5e\u5c0f\u53e5\uff1a"]
    for rec, _s in hits:
        ja = rec.get("ja") or ""
        if ja:
            lines.append("- %s" % ja)
    return "\n".join(lines) if len(lines) > 1 else ""


def build(user_text, style_k=3, meta_out=None):
    """Return the context block for this turn (possibly empty)."""
    r = get_retrieval()
    people = r.people(user_text)
    facts = r.facts(user_text, 4)
    # Style anchors compete with facts for the model's attention. Measured: with
    # three anchors on every turn, factual accuracy fell 98.1% -> 96.1%. So a
    # question that hits canon gets only two anchors, leaving the fact block
    # dominant; chit-chat keeps three, where phrasing variety is the point.
    # Fewer anchors whenever a fact or a named person is in play: measured
    # anchor-copying was concentrated on entity questions.
    anchors = r.style_anchors(
        user_text, 1 if facts else (2 if people else style_k))
    # Order matters: a small model attends most to what sits nearest the
    # user turn. Measured failure with facts first: asked her hobby, she
    # invented puzzles while the correct fact sat at the top unused.
    # So style (least factual) first, facts last.
    parts = []
    parts.append(_style_block(anchors))
    parts.append(_people_block(people))
    fact_hits = r.event_facts(user_text, 4)
    parts.append(_fact_lines(fact_hits))
    if meta_out is not None:
        # only facts the retriever is confident about are treated as "must cite"
        strong = [rec for rec, s in fact_hits if s >= 5.0]
        nums = set()
        for rec in strong:
            nums |= _numbers_in(rec.get("fact", ""))
        meta_out["numbers"] = nums
        meta_out["facts"] = [rec.get("fact", "") for rec in strong]
    if facts:
        # Per-turn register instruction. The persona says "mostly CASUAL",
        # which is right for chat but measured ~1.5 points worse on factual
        # questions. Flipping the global register would undo the style gain,
        # so only the turn that carries facts asks for precision.
        parts.append("\u3010\u8fd9\u4e00\u8f6e\u8bf7\u7528\u6e05\u695a\u3001\u5b8c\u6574\u7684\u8bf4\u660e\u53e3\u543b\uff0c\u53ef\u4ee5\u7528\u3067\u3059\uff0f\u307e\u3059\u3011\uff08\u4f46\u4e0d\u8981\u6574\u6bb5\u656c\u8bed\uff09")
    parts.append(_facts_block(facts))
    return "\n\n".join(p for p in parts if p)


def describe(user_text):
    """Diagnostics: what each block contributed, for the CLI and tests."""
    r = get_retrieval()
    return {
        "facts": [rec["v"] for rec, s in r.facts(user_text, 4)],
        "people": [p.get("zh") for p, _ in r.people(user_text)],
        "events": [rec["title"] for rec, s in r.events_near(user_text, 2)],
        "style": [rec["ja"] for rec, s in r.style_anchors(user_text, 3)],
    }


if __name__ == "__main__":
    qs = sys.argv[1:] or ["\u4f60\u751f\u65e5\u662f\u51e0\u53f7",
                          "\u53ea\u80fd\u5403\u767d\u9762\u5305\u4e86"]
    for q in qs:
        print("=" * 70)
        print("Q:", q)
        print(build(q) or "(no context)")
    sys.exit(0)
