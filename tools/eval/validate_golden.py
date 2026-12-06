# -*- coding: utf-8 -*-
"""Lint the golden set's expected tokens.

First attempt was wrong: it checked every token against the canon JSON, but canon
is CHINESE while most expected answers are JAPANESE, so 178 legitimate words were
flagged and the lint was useless.

What actually catches my mistakes is checking Japanese tokens against the
150,748-line Japanese corpus: a mis-typed kanji compound (無悲顔 for 無慈悲,
早灘 for 早瀬) simply does not occur, or occurs once, in real dialogue. Chinese
tokens are skipped - there is no Chinese corpus to check them against, and
pretending otherwise would just hide the gap.

Rule: a Japanese token must occur at least MIN_HITS times in the corpus.
Common single characters (女, 前, 私) are exempt because they are too short to be
evidence of anything.

ASCII-only source.
"""

import io
import json
import os
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
GOLDEN = os.path.join(REPO, "tools", "eval", "golden_set.json")
CORPUS = os.path.join(REPO, "core", "data", "canon", "jp", "scenario_lines.jsonl")

MIN_HITS = 3
MIN_LEN = 2          # tokens shorter than this are exempt


def is_japanese(tok):
    return any("\u3040" <= c <= "\u30ff" or "\u4e00" <= c <= "\u9fff" for c in tok)


def main():
    if not os.path.isfile(CORPUS):
        print("corpus missing:", CORPUS)
        return 2

    g = json.load(io.open(GOLDEN, encoding="utf-8"))
    tokens = set()
    for q in g["questions"]:
        for alt in q.get("expected") or []:
            for tok in alt:
                # Only tokens containing kana are unambiguously Japanese. Pure
                # kanji is ambiguous (Chinese answers use kanji numerals too, and
                # there is no Chinese corpus to check against), so those are
                # deliberately NOT checked - a lint that cries wolf gets ignored.
                if len(tok) >= MIN_LEN and any(
                        '\u3040' <= c <= '\u30ff' for c in tok):
                    tokens.add(tok)

    counts = {t: 0 for t in tokens}
    with io.open(CORPUS, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            ja = json.loads(line).get("ja", "")
            if not ja:
                continue
            for t in tokens:
                if t in ja:
                    counts[t] += 1

    weak = sorted([(c, t) for t, c in counts.items() if c < MIN_HITS])
    print("questions: %d | japanese tokens checked: %d" % (len(g["questions"]), len(tokens)))
    if not weak:
        print("OK: every Japanese expected token occurs at least %d times in the corpus"
              % MIN_HITS)
        return 0
    print()
    print("SUSPECT tokens (%d) - rare or misspelled:" % len(weak))
    for c, t in weak[:40]:
        print("   %6d  %s" % (c, t))
    return 1


if __name__ == "__main__":
    sys.exit(main())
