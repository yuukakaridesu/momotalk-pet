# -*- coding: utf-8 -*-
"""Replace the single-retry logic with best-of-N reranking.

Old behaviour (measured to be wrong):

    attempt 1: correct fact, but repeats an opener  -> fails a check
    attempt 2: fact lost                            -> passes checks
    rule: `if check2.ok or len(lines2) >= len(lines)` -> takes attempt 2
    shipped: a confidently wrong answer

New behaviour:

    generate candidate 1; score it
    if it violates an invariant, draw up to N-1 more candidates (with the failure
    quoted back at the model) and keep the highest-scoring one

Scoring lives in rerank.py: invariants, engagement, style fit against her real
corpus, length fit, repetition. Selection is by score, not by "did it pass".

Latency note: extra candidates are only drawn when the first one violates an
invariant, so the common case still costs a single generation.

ASCII-only source.
"""

import io
import sys

P = r"D:\BigFatFishWorkspace\yuuka-pet\core\yuuka\engine.py"

OLD_ASK = '''        # 2b) If a mechanical check failed, give the model ONE chance to fix it
        #     with the failure spelled out, quoting its own bad sentence.
        retried = False
        if not check.ok:
            retried = True
            self.on_event("check_failed", {"hard": list(check.hard)})
            bad = [ln.ja for ln in lines][:2]
            fix = checks.correction_note(check, user_text, bad_lines=bad)
            raw2, meta2, lines2, report2, check2 = self._generate(
                system + "\\n\\n" + fix, user_text, arith_hits,
                user_for_model=user_for_model + "\\n\\n" + fix)
            # keep whichever attempt actually passed the checks
            if check2.ok or len(lines2) >= len(lines):
                raw, meta, lines, report, check = raw2, meta2, lines2, report2, check2
'''

NEW_ASK = '''        # 2b) Best-of-N with reranking. Passing the invariant checks is NOT
        #     the same as being good: a measured failure had attempt 1 correct
        #     but repetitive, and attempt 2 "passing" while forgetting her own
        #     birthday. Choose by score (rerank.py), not by "did it pass".
        retried = False
        best_score = self._score(lines, user_text, check)
        n_extra = 0
        while not check.ok and n_extra < max(0, self.rerank_n - 1):
            n_extra += 1
            retried = True
            self.on_event("check_failed", {"hard": list(check.hard)})
            bad = [ln.ja for ln in lines][:2]
            fix = checks.correction_note(check, user_text, bad_lines=bad)
            r2, m2, l2, rep2, ch2 = self._generate(
                system + "\\n\\n" + fix, user_text, arith_hits,
                user_for_model=user_for_model + "\\n\\n" + fix)
            s2 = self._score(l2, user_text, ch2)
            if s2 > best_score:
                raw, meta, lines, report, check = r2, m2, l2, rep2, ch2
                best_score = s2
'''

OLD_STREAM = '''        if not check.ok:
            bad = [ln.ja for ln in lines][:2]
            fix = checks.correction_note(check, user_text, bad_lines=bad)
            raw2, meta2, lines2, report2, check2 = self._generate(
                system + "\\n\\n" + fix, user_text, arith_hits,
                user_for_model=user_for_model + "\\n\\n" + fix)
            if check2.ok or len(lines2) >= len(lines):
                raw, meta, lines, report, check = raw2, meta2, lines2, report2, check2
'''

NEW_STREAM = '''        # Best-of-N with reranking (see the long note in ask()).
        best_score = self._score(lines, user_text, check)
        n_extra = 0
        while not check.ok and n_extra < max(0, self.rerank_n - 1):
            n_extra += 1
            bad = [ln.ja for ln in lines][:2]
            fix = checks.correction_note(check, user_text, bad_lines=bad)
            r2, m2, l2, rep2, ch2 = self._generate(
                system + "\\n\\n" + fix, user_text, arith_hits,
                user_for_model=user_for_model + "\\n\\n" + fix)
            s2 = self._score(l2, user_text, ch2)
            if s2 > best_score:
                raw, meta, lines, report, check = r2, m2, l2, rep2, ch2
                best_score = s2
'''

HELPER = '''    def _score(self, lines, user_text, check):
        """Rerank score for one candidate (see rerank.py)."""
        try:
            retr = context.get_retrieval()
            total, breakdown = rerank.score(
                lines, user_text, retrieval=retr,
                hard_problems=list(getattr(check, "hard", []) or []),
                recent_ja=self._recent_ja)
        except Exception as exc:
            self.on_event("rerank_error", {"error": str(exc)})
            return 0.0
        self.last_rerank = breakdown
        return total

'''


def main():
    t = io.open(P, encoding="utf-8").read()
    changed = []

    if "import rerank" not in t and "from . import rerank" not in t:
        t = t.replace("from . import context\n", "from . import context\nfrom . import rerank\n", 1)
        changed.append("import")

    if "rerank_n" not in t:
        old = ("                 inject_first_reply=None, use_context=True):")
        new = ("                 inject_first_reply=None, use_context=True,\n"
               "                 rerank_n=3):")
        assert old in t, "signature anchor"
        t = t.replace(old, new, 1)
        t = t.replace("        self.use_context = use_context\n",
                      "        self.use_context = use_context\n"
                      "        # How many candidates to draw when the first violates an\n"
                      "        # invariant. 1 disables reranking.\n"
                      "        self.rerank_n = max(1, int(rerank_n))\n"
                      "        self.last_rerank = None\n", 1)
        changed.append("ctor")

    if "_score(self, lines" not in t:
        anchor = "    def context_block(self, user_text):"
        assert anchor in t, "method anchor"
        t = t.replace(anchor, HELPER + anchor, 1)
        changed.append("helper")

    if OLD_ASK in t:
        t = t.replace(OLD_ASK, NEW_ASK, 1)
        changed.append("ask")
    if OLD_STREAM in t:
        t = t.replace(OLD_STREAM, NEW_STREAM, 1)
        changed.append("ask_stream")

    io.open(P, "w", encoding="utf-8", newline="\n").write(t)
    print("changed:", changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
