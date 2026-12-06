# -*- coding: utf-8 -*-
"""Compact and normalise the canon corpora, then report the final layout.

Why: the first extraction kept `ja_raw` and a 400-character `script` dump on
every record for debugging. That is 60 MB of redundancy across 150k lines. The
script can always be recovered from the source DB, so the shipped corpus keeps
only what retrieval and style work actually need.

This stage is idempotent: running it twice gives the same output.

ASCII-only source.
"""

import io
import json
import os
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
JP_DIR = os.path.join(REPO, "core", "data", "canon", "jp")

SCENARIO = os.path.join(JP_DIR, "scenario_lines.jsonl")
YUUKA_OLD = os.path.join(JP_DIR, "yuuka_lines_jp.jsonl")
YUUKA_NEW = os.path.join(JP_DIR, "yuuka_lines.jsonl")


def compact_scenario():
    tmp = SCENARIO + ".tmp"
    n_in = n_out = 0
    with io.open(SCENARIO, encoding="utf-8") as src, \
            io.open(tmp, "w", encoding="utf-8") as dst:
        for line in src:
            line = line.strip()
            if not line:
                continue
            n_in += 1
            r = json.loads(line)
            rec = {
                "g": r["group"],
                "r": r["row"],
                "k": r["kind"],
                "s": [s["name"] for s in (r.get("speakers") or [])],
                "ja": r["ja"],
            }
            if r.get("ko"):
                rec["ko"] = r["ko"]
            dst.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n_out += 1
    os.replace(tmp, SCENARIO)
    return n_in, n_out


def rename_yuuka():
    if os.path.isfile(YUUKA_OLD):
        if os.path.isfile(YUUKA_NEW):
            os.remove(YUUKA_NEW)
        os.replace(YUUKA_OLD, YUUKA_NEW)
    # same treatment: drop nothing (already small), but normalise key order
    tmp = YUUKA_NEW + ".tmp"
    rows = 0
    with io.open(YUUKA_NEW, encoding="utf-8") as src, \
            io.open(tmp, "w", encoding="utf-8") as dst:
        for line in src:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            rec = {
                "g": r["group"],
                "r": r["row"],
                "v": r.get("variant") or "",
                "ja": r["ja"],
            }
            if r.get("ko"):
                rec["ko"] = r["ko"]
            dst.write(json.dumps(rec, ensure_ascii=False) + "\n")
            rows += 1
    os.replace(tmp, YUUKA_NEW)
    return rows


def main():
    print("compacting scenario_lines.jsonl ...")
    n_in, n_out = compact_scenario()
    print("  %d -> %d lines" % (n_in, n_out))
    print("normalising yuuka_lines.jsonl ...")
    rows = rename_yuuka()
    print("  %d lines" % rows)
    print()
    total = 0
    for name in sorted(os.listdir(JP_DIR)):
        p = os.path.join(JP_DIR, name)
        if not os.path.isfile(p):
            continue
        kb = os.path.getsize(p) / 1024.0
        total += kb
        print("  %-26s %9.1f KB" % (name, kb))
    print("  %-26s %9.1f KB" % ("TOTAL", total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
