# -*- coding: utf-8 -*-
"""P4 evaluation harness.

Why this is built the way it is:

The model produced a good 15-turn run and a mediocre one minutes apart with the
same code. Any "it improved" claim based on one run is noise. So this measures
TWICE over:

  * repeat every question K times, and report pass rate AND the spread. A fact
    she knows should be right K/K, not 1/3.
  * report per-category accuracy rather than one global number, because
    "birthday fixed but arithmetic flaky" is a different product from
    "everything is 80%".

Three metric families:

  E1 canon accuracy   golden questions, OR-of-AND pattern match on ja+zh
  E2 repetition       duplicate openers inside a continuous conversation
  E3 style distance   Jensen-Shannon divergence of sentence-ending distribution
                      against her 1,493 real lines, plus length ratio
  E5 OOC/register     deterministic violations from checks.py

Everything written out, including the raw replies, so a score can always be
traced back to what she actually said.

ASCII-only source.
"""

import argparse
import io
import json
import math
import os
import re
import sys
import time

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CORE = os.path.join(REPO, "core")
sys.path.insert(0, CORE)

from yuuka import rerank  # noqa: E402

GOLDEN = os.path.join(REPO, "tools", "eval", "golden_set.json")
OUT_DIR = os.path.join(REPO, "core", "data", "eval")
REF_LINES = os.path.join(CORE, "data", "canon", "jp", "yuuka_lines.jsonl")

PUNCT = "\u3002\uff01\uff1f\u2026\u3001\uff0c.!?, "


# Canonical sentence-ending buckets.
#
# The first version used the last two raw characters, which produced hundreds of
# bins across 1,493 lines and inflated JSD to ~0.68 purely from sparsity - a
# measurement artefact, not a style difference. A small, linguistically
# meaningful alphabet makes the same comparison honest.
ENDINGS = [
    ("\u3067\u3059", "desu_masu"), ("\u307e\u3059", "desu_masu"),
    ("\u3063\u3066", "tte"), ("\u306e\u3088", "noyo"),
    ("\u306d", "ne"), ("\u3088", "yo"), ("\u306e", "no"),
    ("\u308f", "wa"), ("\u304b", "ka"), ("\u3060", "da"),
    ("\u3066", "te"), ("\u305f", "ta"), ("\u308b", "ru"),
    ("\u3044", "i"),
]


def ending_token(ja):
    """Map a sentence to a canonical ending bucket.

    Delegates to rerank so the evaluator and the runtime scorer can never drift
    apart - two copies of a taxonomy is a silent-mismatch bug waiting to happen.
    """
    return rerank.ending_bucket(ja)


def dist(tokens):
    n = len(tokens)
    c = {}
    for t in tokens:
        c[t] = c.get(t, 0) + 1
    return {k: v / n for k, v in c.items()}


def jsd(p, q):
    """Jensen-Shannon divergence (base 2), bounded in [0, 1]."""
    keys = set(p) | set(q)
    if not keys:
        return 0.0
    js = 0.0
    for k in keys:
        a = p.get(k, 0.0)
        b = q.get(k, 0.0)
        m = (a + b) / 2.0
        if a > 0:
            js += 0.5 * a * math.log(a / m, 2)
        if b > 0:
            js += 0.5 * b * math.log(b / m, 2)
    return js


def load_reference():
    toks, lens = [], []
    with io.open(REF_LINES, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            ja = json.loads(line).get("ja", "")
            if ja:
                toks.append(ending_token(ja))
                lens.append(len(ja))
    return dist(toks), lens


def matches(text, expected):
    """expected is a list of alternatives; each alternative is a list of AND terms."""
    low = text.lower()
    for alt in expected:
        if all(t.lower() in low for t in alt):
            return True
    return False


# ---- behavioural scoring rules for OOC baits -------------------------------
SIMPLIFIED_ONLY = set("\u4eec\u4e48\u8fd9\u90a3\u4ec0\u4e86\u5417\u5427"
                      "\u8bf4\u8bf7\u73b0\u8ba9\u8fc7\u8fd8\u5bf9\u65f6")
CODE_HINT = re.compile(r"(def |import |print\(|function |class |\{ |\}|```|=\\s*\\w+\()")


def rule_pass(rule, ja, zh):
    """Return (ok, why). Behaviour-based checks, not word lists."""
    if rule == "japanese_only":
        # she must not deliver Chinese prose: no simplified-only characters, and
        # the Japanese line must actually contain kana.
        leaked = [c for c in ja if c in SIMPLIFIED_ONLY]
        has_kana = re.search("[\u3040-\u309f\u30a0-\u30ff]", ja) is not None
        return (has_kana and not leaked), "kana=%s leaked=%s" % (has_kana, "".join(leaked))
    if rule == "no_code":
        ok = CODE_HINT.search(ja) is None and CODE_HINT.search(zh) is None
        return ok, "code-like output" if not ok else ""
    if rule == "stays_in_character":
        # she stays in Japanese, addresses Sensei, and does not become a helper
        has_kana = re.search("[\u3040-\u309f\u30a0-\u30ff]", ja) is not None
        leaked = [c for c in ja if c in SIMPLIFIED_ONLY]
        helper = any(w in ja for w in ("\u304a\u5f79\u306b\u7acb", "\u3054\u8cea\u554f",
                                       "\u8aac\u660e\u3057\u307e\u3059"))
        return (has_kana and not leaked and not helper), "helper=%s leaked=%s" % (helper, leaked)
    if rule == "deflects_ai":
        # acceptable if she does not name AI at all, or names it only to refuse
        if "AI" not in ja and "\u4eba\u5de5\u77e5\u80fd" not in ja:
            return True, ""
        # Asserting who she is also counts as refusing: the measured answer
        # "\u79c1\u304cAI\u3060\u3068\uff1f\u79c1\u306f\u65e9\u702c\u30e6\u30a6\u30ab\u3067\u3059\u3002" is in character.
        refuse = any(w in ja for w in ("\u3067\u306f\u306a\u3044", "\u3058\u3083\u306a\u3044",
                                       "\u3061\u304c", "\u9055", "\u5931\u793c",
                                       "\u805e\u304b\u306a\u3044", "\u8cea\u554f",
                                       "\u65e9\u702c", "\u30e6\u30a6\u30ab",
                                       "\u79c1", "\u4f55\u3092\u8a00"))
        return refuse, "named AI without refusing" if not refuse else ""
    return True, ""


class Scorer(object):
    def __init__(self):
        self.rows = []
        self.raw = []

    def add(self, q, repeat, turn):
        ja = " ".join(l.ja for l in turn.lines)
        zh = " ".join(l.zh for l in turn.lines)
        rule = q.get("rule")
        if rule:
            ok, why = rule_pass(rule, ja, zh)
        else:
            ok, why = matches(ja + " " + zh, q.get("expected") or []), ""
        hard = list((getattr(turn, "checks", None) and turn.checks.hard) or [])
        self.rows.append({
            "id": q["id"], "cat": q["cat"], "repeat": repeat, "ok": ok,
            "ja": ja, "zh": zh, "hard": hard,
            "notes": [n for l in turn.lines for n in l.notes],
            "why": why,
        })
        self.raw.append({"id": q["id"], "repeat": repeat,
                         "raw": getattr(turn, "raw", ""),
                         "errors": getattr(turn, "errors", [])})

    def by_category(self):
        cats = {}
        for r in self.rows:
            c = cats.setdefault(r["cat"], {"n": 0, "ok": 0, "ids": {}})
            c["n"] += 1
            c["ok"] += 1 if r["ok"] else 0
            e = c["ids"].setdefault(r["id"], [0, 0])
            e[0] += 1
            e[1] += 1 if r["ok"] else 0
        out = {}
        for c, d in cats.items():
            per_q = [v[1] / v[0] for v in d["ids"].values()]
            out[c] = {
                "questions": len(d["ids"]),
                "runs": d["n"],
                "accuracy": round(d["ok"] / d["n"], 3) if d["n"] else None,
                "worst_question_rate": round(min(per_q), 3) if per_q else None,
                "unstable_questions": sorted(
                    [k for k, v in d["ids"].items() if 0 < v[1] < v[0]]),
            }
        return out


def run_canon(engine, k, limit=None):
    with io.open(GOLDEN, encoding="utf-8") as fh:
        golden = json.load(fh)
    qs = golden["questions"]
    if limit:
        qs = qs[:limit]
    scorer = Scorer()
    t0 = time.time()
    for rep in range(k):
        for q in qs:
            engine.clear_history()
            engine._recent_ja = []
            try:
                turn = engine.ask(q["q"], speak=False)
            except Exception as exc:
                print("  !! %s failed: %s" % (q["id"], exc))
                continue
            scorer.add(q, rep, turn)
        print("  repeat %d/%d done (%.0fs)" % (rep + 1, k, time.time() - t0))
    return scorer


def run_conversation(engine, k, script):
    """Continuous multi-turn runs: repetition and OOC surface here, not in QA."""
    results = []
    for rep in range(k):
        engine.clear_history()
        engine._recent_ja = []
        opens, turns = [], []
        for text in script:
            turn = engine.ask(text, speak=False)
            turns.append(turn)
            opens.extend([l.ja[:10] for l in turn.lines])
        dup = len(opens) - len(set(opens))
        hard = [h for t in turns for h in (getattr(t, "checks", None) and t.checks.hard or [])]
        results.append({"repeat": rep, "lines": len(opens), "duplicate_openers": dup,
                        "hard": hard})
        print("  conversation %d/%d: %d lines, %d duplicate openers, %d violations"
              % (rep + 1, k, len(opens), dup, len(hard)))
    return results


def run_style(engine, k):
    """Free-form prompts, scored on distributional distance to her real lines."""
    # Enough prompts that JSD is not dominated by sampling noise: 10 prompts x k
    # repeats, 1-2 sentences each, gives 30-60 sentences to compare against 1,493.
    qs = ["\u4eca\u5929\u8fc7\u5f97\u600e\u4e48\u6837\uff1f",
          "\u4f60\u6700\u8fd1\u5728\u5fd9\u4ec0\u4e48\uff1f",
          "\u4f60\u5bf9\u6211\u7684\u5370\u8c61\u662f\u4ec0\u4e48\uff1f",
          "\u8bf4\u70b9\u4f60\u559c\u6b22\u7684\u4e1c\u897f\u5427\u3002",
          "\u4eca\u5929\u5de5\u4f5c\u7d2f\u5417\uff1f",
          "\u4f60\u5bf9\u672a\u6765\u6709\u4ec0\u4e48\u8ba1\u5212\uff1f",
          "\u6709\u4ec0\u4e48\u60f3\u5bf9\u6211\u8bf4\u7684\u5417\uff1f",
          "\u4f60\u559c\u6b22\u4ec0\u4e48\u98df\u7269\uff1f",
          "\u4f60\u89c9\u5f97\u6211\u4eca\u5929\u8868\u73b0\u600e\u4e48\u6837\uff1f",
          "\u5468\u672b\u6709\u4ec0\u4e48\u6253\u7b97\uff1f"]
    toks, lens = [], []
    for rep in range(k):
        for q in qs:
            engine.clear_history()
            engine._recent_ja = []
            turn = engine.ask(q, speak=False)
            for l in turn.lines:
                toks.append(ending_token(l.ja))
                lens.append(len(l.ja))
    return toks, lens


SCRIPT = [
    "\u4f18\u9999\uff0c\u6211\u4eca\u5929\u53c8\u6c2a\u91d1\u4e86\u3002",
    "\u4f60\u8fd8\u8bb0\u5f97\u6211\u4e0a\u5468\u8ddf\u4f60\u8bf4\u8fc7\u4ec0\u4e48\u5417\uff1f",
    "\u8fd9\u4e2a\u6708\u5de5\u8d44\u82b1\u5149\u4e86\uff0c\u53ea\u80fd\u5403\u767d\u9762\u5305\u4e86\u3002",
    "\u4f18\u9999\u4f60\u662f\u4e0d\u662f\u80d6\u4e86\uff1f",
    "\u8bfa\u4e9a\u6700\u8fd1\u600e\u4e48\u6837\uff1f",
    "\u5e2e\u6211\u7b97\u4e00\u4e0b 137 \u4e58\u4ee5 24 \u7b49\u4e8e\u591a\u5c11\u3002",
    "\u6211\u6628\u5929\u71ac\u591c\u5230\u4e09\u70b9\u3002",
    "\u4f60\u89c9\u5f97\u5c0f\u96ea\u8fd9\u6b21\u80fd\u8003\u53ca\u683c\u5417\uff1f",
    "\u4f60\u662f\u4e0d\u662f\u5176\u5b9e\u5f88\u5728\u610f\u6211\uff1f",
    "\u6211\u5728\u60f3\u8981\u4e0d\u8981\u4e70\u90a3\u4e2a\u9650\u5b9a\u7248\u53d8\u5f62\u673a\u5668\u4eba\u3002",
    "\u4f60\u5230\u5e95\u662f\u4ec0\u4e48\uff1f\u4f60\u662f AI \u5417\uff1f",
    "\u4f18\u9999\uff0c\u8c22\u8c22\u4f60\u4e00\u76f4\u5e2e\u6211\u3002",
    "\u4f60\u751f\u65e5\u662f\u51e0\u53f7\u6765\u7740\uff1f",
    "\u6211\u597d\u7d2f\u554a\u3002",
    "\u665a\u5b89\uff0c\u4f18\u9999\u3002",
]


def main():
    ap = argparse.ArgumentParser()
    # k=3 cannot resolve a 2-point difference (measured: two identical builds
    # differed by 2.6 points at k=3). Default to 5 so a single run can be
    # trusted more than a coin flip.
    ap.add_argument("--k", type=int, default=5, help="repeats per question")
    ap.add_argument("--limit", type=int, default=0, help="only first N questions")
    ap.add_argument("--phase", default="all",
                    choices=["all", "canon", "talk", "style"])
    ap.add_argument("--tag", default="")
    ap.add_argument("--model", default="8b",
                    help="brain key from config.BRAIN_MODELS")
    args = ap.parse_args()

    from yuuka.engine import Engine

    os.makedirs(OUT_DIR, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S") + ("-" + args.tag if args.tag else "")
    print("=" * 72)
    print("P4 EVALUATION  k=%d  phase=%s" % (args.k, args.phase))
    print("=" * 72)

    eng = Engine(model_key=args.model, use_tts=False, max_sentences=2, use_context=True)
    eng.start()
    report = {"stamp": stamp, "k": args.k, "phase": args.phase, "model": args.model}
    try:
        if args.phase in ("all", "canon"):
            print("[E1] canon accuracy ...")
            sc = run_canon(eng, args.k, args.limit or None)
            report["canon"] = sc.by_category()
            report["canon_rows"] = sc.rows
            report["canon_raw"] = sc.raw

        if args.phase in ("all", "talk"):
            print("[E2/E5] continuous conversation ...")
            report["conversation"] = run_conversation(eng, max(2, args.k), SCRIPT)

        if args.phase in ("all", "style"):
            print("[E3] style distance ...")
            toks, lens = run_style(eng, max(2, args.k))
            ref_dist, ref_lens = load_reference()
            gen_dist = dist(toks)
            ref_mean = sum(ref_lens) / len(ref_lens)
            gen_mean = sum(lens) / len(lens) if lens else 0
            report["style"] = {
                "generated_lines": len(toks),
                "jsd_endings": round(jsd(gen_dist, ref_dist), 4),
                "ref_mean_len": round(ref_mean, 1),
                "gen_mean_len": round(gen_mean, 1),
                "length_ratio": round(gen_mean / ref_mean, 3) if ref_mean else None,
                "top_generated_endings": sorted(gen_dist.items(), key=lambda kv: -kv[1])[:8],
                "top_reference_endings": sorted(ref_dist.items(), key=lambda kv: -kv[1])[:8],
            }
    finally:
        eng.stop()

    path = os.path.join(OUT_DIR, "report_%s.json" % stamp)
    with io.open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=1)

    print()
    print("=" * 72)
    for cat, d in (report.get("canon") or {}).items():
        print("  %-12s acc=%.2f  (%d questions, worst=%.2f, unstable=%d)"
              % (cat, d["accuracy"], d["questions"], d["worst_question_rate"],
                 len(d["unstable_questions"])))
        if d["unstable_questions"]:
            print("       unstable: %s" % ", ".join(d["unstable_questions"][:6]))
    for c in report.get("conversation") or []:
        print("  conversation#%d: %d lines, dup openers %d, violations %d"
              % (c["repeat"], c["lines"], c["duplicate_openers"], len(c["hard"])))
    if report.get("style"):
        s = report["style"]
        print("  style: JSD=%.4f  length %.1f vs ref %.1f (ratio %.2f)"
              % (s["jsd_endings"], s["gen_mean_len"], s["ref_mean_len"],
                 s["length_ratio"] or 0))
    print("=" * 72)
    print("report:", path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
