# -*- coding: utf-8 -*-
"""Test the M1 output-contract parser against REAL probe output.

Two jobs:
  1. confirm the tolerant parser handles the messy shapes the model actually
     produced (fenced blocks, prose preamble, truncated objects, out-of-enum
     labels)
  2. re-run the contract metrics over all four probe reports so the M1 parser
     is measured on the same data the S3 report used - if the numbers differ,
     the parser has a bug, not the model.

ASCII-only source.
"""

import os
import re
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
sys.path.insert(0, os.path.join(REPO, "core"))
from yuuka import contract  # noqa: E402

BRAIN = os.path.join(REPO, "core", "data", "brain")

# ---------------------------------------------------------------- unit cases
CASES = [
    ("plain object",
     '{"ja": "\u5148\u751F\u3001\u307E\u305F\u7121\u99C4\u9063\u3044\u3067\u3059\u304B\u3002",'
     ' "zh": "\u8001\u5e08\uff0c\u53c8\u4e71\u82b1\u94b1\u4e86\u5417\u3002",'
     ' "emotion": "annoyed", "motion": "cross_arms", "gaze": "at_user"}', 1),

    ("two lines",
     '{"ja": "\u3042\u3002", "zh": "\u554a\u3002", "emotion": "neutral",'
     ' "motion": "idle", "gaze": "at_user"}\n'
     '{"ja": "\u3044\u3002", "zh": "\u54e6\u3002", "emotion": "happy",'
     ' "motion": "nod", "gaze": "at_user"}', 2),

    ("```json fence",
     '```json\n{"ja": "\u306F\u3044\u3002", "zh": "\u597d\u3002",'
     ' "emotion": "neutral", "motion": "idle", "gaze": "at_user"}\n```', 1),

    ("prose preamble then object",
     '\u3055\u3066\u3001\u8fd4\u4e8b\u3057\u307e\u3059\u3002\n'
     '{"ja": "\u306F\u3044\u3002", "zh": "\u597d\u3002", "emotion": "neutral",'
     ' "motion": "idle", "gaze": "at_user"}', 1),

    ("out-of-enum emotion gets mapped",
     '{"ja": "\u3067\u3082\u3001\u767D\u30D1\u30F3\u306F\u6804\u990A\u30D0\u30E9\u30F3\u30B9'
     '\u60AA\u3044\u3067\u3059\u3088\uFF1F", "zh": "\u4e0d\u8fc7\u5168\u9ea6\u9762\u5305'
     '\u8425\u517b\u4e0d\u5747\u8861\u54e6\uff1f", "emotion": "concerned",'
     ' "motion": "point", "gaze": "at_user"}', 1),

    ("truncated final object",
     '{"ja": "\u306F\u3044\u3002", "zh": "\u597d\u3002", "emotion": "neutral",'
     ' "motion": "idle", "gaze": "at_user"}\n'
     '{"ja": "\u305D\u308C\u3067", "zh": "\u90a3\u4e48", "emotion": "neu', 1),

    ("braces inside a string value",
     '{"ja": "\u8A18\u53F7\u306F { } \u3067\u3059\u3002", "zh": "\u7b26\u53f7\u662f'
     ' { } \u3002", "emotion": "neutral", "motion": "idle", "gaze": "at_user"}', 1),

    ("ja with simplified Chinese leak",
     '{"ja": "\u8001\u5e08\u4eec\u597d\u3002", "zh": "\u8001\u5e08\u4eec\u597d\u3002",'
     ' "emotion": "neutral", "motion": "idle", "gaze": "at_user"}', 1),
]


def run_unit():
    print("=" * 72)
    print("UNIT CASES")
    print("=" * 72)
    fails = 0
    for name, text, want in CASES:
        lines, rep = contract.parse_reply(text)
        ok = len(lines) == want
        if not ok:
            fails += 1
        print("%-34s expect %d  got %d  %s" %
              (name, want, len(lines), "OK" if ok else "** FAIL **"))
        for ln in lines:
            print("      %s" % ln.ja)
            if ln.notes:
                print("      notes: %s" % "; ".join(ln.notes))
        if rep["unparseable_json"]:
            print("      unparseable: %s" % rep["unparseable_json"][0][1])
        if rep["rejected"]:
            print("      rejected: %s" % rep["rejected"])
    print("\nunit failures: %d" % fails)
    return fails


# ---------------------------------------------------- re-measure probe reports
def parse_report(path):
    """Recover the ja/zh pairs from a markdown probe report."""
    txt = open(path, encoding="utf-8").read()
    parts = re.split(r"^### turn (\d+)\s*$", txt, flags=re.M)
    turns = []
    for i in range(1, len(parts) - 1, 2):
        blk = parts[i + 1]
        user = ""
        m = re.search(r"\*\*user\*\*: (.*)", blk)
        if m:
            user = m.group(1).strip()
        jas = re.findall(r"^- `(.+?)`\s*$", blk, re.M)
        zhs = re.findall(r"^  - (.+?)  \[", blk, re.M)
        turns.append({"no": int(parts[i]), "user": user, "ja": jas, "zh": zhs})
    return turns


def run_reports():
    print("\n" + "=" * 72)
    print("RE-MEASURE PROBE REPORTS WITH THE M1 PARSER")
    print("=" * 72)
    rows = []
    for fn in sorted(os.listdir(BRAIN)):
        if not fn.endswith(".md"):
            continue
        turns = parse_report(os.path.join(BRAIN, fn))
        n_lines = sum(len(t["ja"]) for t in turns)
        # rebuild a model-shaped reply per turn and push it through the parser
        ok = 0
        noted = 0
        for t in turns:
            objs = []
            for j, z in zip(t["ja"], t["zh"]):
                objs.append('{"ja": %s, "zh": %s, "emotion": "neutral",'
                            ' "motion": "idle", "gaze": "at_user"}'
                            % (_js(j), _js(z)))
            lines, rep = contract.parse_reply("\n".join(objs))
            ok += len(lines)
            noted += len(rep["notes"])
        rows.append((fn, len(turns), n_lines, ok, noted))
    print("%-28s %6s %7s %7s %7s" % ("report", "turns", "lines", "parsed", "notes"))
    for fn, nt, nl, ok, nd in rows:
        flag = "" if ok == nl else "   <-- MISMATCH"
        print("%-28s %6d %7d %7d %7d%s" % (fn.replace("_s3_probe", ""), nt, nl, ok, nd, flag))
    return 0


def _js(s):
    import json
    return json.dumps(s, ensure_ascii=False)


if __name__ == "__main__":
    f = run_unit()
    run_reports()
    sys.exit(1 if f else 0)
