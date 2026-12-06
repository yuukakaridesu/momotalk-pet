# -*- coding: utf-8 -*-
"""Build the clean, workspace-local canon corpora from the extracted scenario.

Input : core/data/canon/jp/scenario_lines.jsonl   (all 150k JP lines)
Output: core/data/canon/jp/yuuka_lines_jp.jsonl   (Yuuka only, with costume tag)
        core/data/canon/jp/scenes.json            (group -> title/chapter)
        core/data/canon/jp/yuuka_style_stats.json (measured style profile)

Why a separate stage: extraction is expensive (280k rows through a FlatBuffers
reader) and is tied to one DB version. Everything downstream must be able to run
off the extracted JSONL without touching the game database again.

Speaker naming convention in the source: the Korean dev names are used, and
costume variants are separate speakers, e.g.

    유우카            base
    유우카 체육복ND    gym uniform
    유우카 파자마      pajama
    통신유우카         "communication" variant
    유우카 승무원      crew costume

All of them are Yuuka, so they are merged with a `variant` tag rather than
discarded.

ASCII-only source.
"""

import collections
import io
import json
import os
import re
import sys

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
JP_DIR = os.path.join(REPO, "core", "data", "canon", "jp")
SRC = os.path.join(JP_DIR, "scenario_lines.jsonl")

YUUKA_BASE = "\uc720\uc6b0\uce74"          # 유우카
KANA = re.compile("[\u3040-\u309f\u30a0-\u30ff]")


def variant_of(name):
    """'유우카 체육복ND' -> '체육복ND' ; '유우카' -> '' """
    if name == YUUKA_BASE:
        return ""
    if name.startswith(YUUKA_BASE):
        return name[len(YUUKA_BASE):].strip()
    if name.endswith(YUUKA_BASE):
        return name[:-len(YUUKA_BASE)].strip()
    return ""


def is_yuuka(name):
    return YUUKA_BASE in name


def main():
    if not os.path.isfile(SRC):
        print("missing", SRC)
        return 2

    lines = []
    scenes = {}
    endings = collections.Counter()
    lens = []
    by_variant = collections.Counter()

    with io.open(SRC, encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if not raw:
                continue
            r = json.loads(raw)
            script = r.get("script") or ""
            # episode title rows
            if script.startswith("#title"):
                parts = (r.get("ja") or "").split(";")
                if len(parts) >= 2:
                    scenes.setdefault(str(r["group"]), {
                        "group": r["group"],
                        "title": parts[0],
                        "subtitle": ";".join(parts[1:]),
                    })
                continue
            spk = [s["name"] for s in r.get("speakers") or []]
            mine = [n for n in spk if is_yuuka(n)]
            if not mine:
                continue
            ja = r.get("ja") or ""
            if not ja or not KANA.search(ja):
                continue
            variants = sorted({variant_of(n) for n in mine if variant_of(n)})
            if not variants and any(n == YUUKA_BASE for n in mine):
                variants = [""]
            rec = {
                "row": r["row"],
                "group": r["group"],
                "variant": "/".join(variants),
                "ja": ja,
                "ko": r.get("ko") or "",
                "concurrent_others": [n for n in spk if not is_yuuka(n)],
            }
            lines.append(rec)
            by_variant[rec["variant"] or "(base)"] += 1

            # style measurements
            lens.append(len(ja))
            tail = ja.rstrip("\u3002\uff01\uff1f\u2026\uff61!? ")
            m = re.search("(\u308f|\u306e|\u306d|\u3088|\u3060|\u3067\u3059|\u307e\u3059|"
                          "\u3060\u308d|\u3058\u3083|\u306e\u3088|\u3063\u3066|\u3082\u3093)$",
                          ja.rstrip("\u3002\uff01\uff1f\u2026!"))
            endings[m.group(1) if m else "(other)"] += 1
            del tail

    # ---- write Yuuka corpus
    out_path = os.path.join(JP_DIR, "yuuka_lines_jp.jsonl")
    with io.open(out_path, "w", encoding="utf-8") as fh:
        for rec in lines:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    # ---- scenes
    with io.open(os.path.join(JP_DIR, "scenes.json"), "w", encoding="utf-8") as fh:
        json.dump(scenes, fh, ensure_ascii=False, indent=1)

    # ---- style profile
    lens.sort()
    stats = {
        "lines": len(lines),
        "groups": len({r["group"] for r in lines}),
        "by_variant": by_variant.most_common(),
        "length": {
            "min": lens[0] if lens else 0,
            "median": lens[len(lens) // 2] if lens else 0,
            "p90": lens[int(len(lens) * 0.9)] if lens else 0,
            "max": lens[-1] if lens else 0,
            "mean": round(sum(lens) / len(lens), 1) if lens else 0,
        },
        "top_endings": endings.most_common(15),
        "scenes_with_title": len(scenes),
    }
    with io.open(os.path.join(JP_DIR, "yuuka_style_stats.json"), "w", encoding="utf-8") as fh:
        json.dump(stats, fh, ensure_ascii=False, indent=2)

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print()
    print("wrote", out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
