# -*- coding: utf-8 -*-
"""Extract the Japanese scenario corpus from the JP client's ExcelDB.db.

Structure recovered empirically (see fb_introspect.py / dump_group.py history):

    ScenarioScriptDBSchema (GroupId, Bytes)
        Bytes is a FlatBuffers table. Two fields matter:
          f8 = the SCRIPT line, e.g.  "5;하루카;09;용서못해……"
                                     "  [s] 하루카와 눈이 마주쳐버렸다."
          f9 = the JAPANESE text of the same line
        Convention in f8:
          "<cid>;<korean name>;<expression>;<korean text>"
          lines starting with '[s]' / '[ns1]' / '[ns2]' or plain prose are
          NARRATION and have no speaker.
        A single f8 may contain several statements separated by "\n".

So the speaker is recoverable WITHOUT any .fbs schema: it is the leading
"<id>;<name>;" prefix. The Japanese side is simply f9.

The Japanese source is the authoritative text (the Korean is the dev master);
we keep both because the Korean side helps disambiguate speakers and rubies.

Outputs (clean, workspace-local):
    core/data/canon/jp/scenario_lines.jsonl   every line, both languages
    core/data/canon/jp/speakers.json          speaker id -> korean name + count
    core/data/canon/jp/_extract_stats.json    coverage numbers

ASCII-only source.
"""

import json
import os
import re
import sqlite3
import struct
import sys
import collections

DB = r"D:\dev\ba-jp\TableBundles\ExcelDB.db"
REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
OUT_DIR = os.path.join(REPO, "core", "data", "canon", "jp")

# ---------------- flatbuffers minimal reader ----------------
def u32(b, p):
    return struct.unpack_from("<I", b, p)[0]


def i32(b, p):
    return struct.unpack_from("<i", b, p)[0]


def fields_of(b):
    if len(b) < 12:
        return {}
    root = u32(b, 0)
    if root + 4 > len(b):
        return {}
    vt = root - i32(b, root)
    if vt < 0 or vt + 4 > len(b):
        return {}
    vtsize, objsize = struct.unpack_from("<HH", b, vt)
    if vtsize < 4 or vtsize % 2 or vt + vtsize > len(b):
        return {}
    out = {}
    for i in range((vtsize - 4) // 2):
        fo = struct.unpack_from("<H", b, vt + 4 + i * 2)[0]
        if fo == 0:
            continue
        addr = root + fo
        if addr + 4 > len(b):
            continue
        out[i] = (addr, u32(b, addr))
    return out


def as_str(b, tgt):
    if tgt < 0 or tgt + 4 > len(b):
        return None
    n = u32(b, tgt)
    if n <= 0 or n > 8000 or tgt + 4 + n > len(b):
        return None
    if b[tgt + 4 + n:tgt + 4 + n + 1] != b"\x00":
        return None
    try:
        s = b[tgt + 4:tgt + 4 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not s:
        return None
    return s


# ---------------- markup cleaning ----------------
RUBY = re.compile(r"\[ruby=[^\]]*\]")
TAG = re.compile(r"\[(?:[0-9A-Fa-f]{6}|-|/ruby)\]")
SPEAKER_TAG = re.compile(r"^\[(?:s|ns\d?|n)\]", re.I)
# Inline script commands leak into the localised text: "#n" is a line break,
# "#5;m4" a sprite command. They are markup, not speech.
SCRIPT_CMD = re.compile(r"#[A-Za-z]\w*(?:;[^\s#]*)*")


def clean(text):
    """Strip Blue Archive rich-text markup, keeping the readable kanji."""
    if not text:
        return ""
    s = RUBY.sub("", text)
    s = TAG.sub("", s)
    s = SPEAKER_TAG.sub("", s)
    s = SCRIPT_CMD.sub("", s)
    s = s.replace("\u200b", "")
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


# ---------------- f8 parsing ----------------
SPEAK_RE = re.compile(r"^(\d+);([^;]{1,40});([0-9A-Za-z_]{1,8})(?:;(.*))?$", re.S)
KANA = re.compile("[\u3040-\u309f\u30a0-\u30ff]")


def parse_script(script):
    """Return (speakers, is_narration) for one f8 script line."""
    speakers = []
    narration = False
    for piece in (script or "").split("\n"):
        piece = piece.strip()
        if not piece:
            continue
        if piece.startswith("#"):
            continue
        m = SPEAK_RE.match(piece)
        if m:
            cid = int(m.group(1))
            name = m.group(2).strip()
            expr = m.group(3)
            if (cid, name, expr) not in speakers:
                speakers.append((cid, name, expr))
        elif SPEAKER_TAG.match(piece):
            narration = True
        else:
            narration = True
    return speakers, narration


def main():
    if not os.path.isfile(DB):
        print("missing db:", DB)
        return 2
    os.makedirs(OUT_DIR, exist_ok=True)
    out_path = os.path.join(OUT_DIR, "scenario_lines.jsonl")

    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    cur = con.cursor()

    speakers = collections.Counter()
    speaker_expr = collections.Counter()
    total = 0
    kept = 0
    no_ja = 0
    narration = 0

    fh = open(out_path, "w", encoding="utf-8")
    try:
        cur.execute("SELECT rowid, GroupId, Bytes FROM ScenarioScriptDBSchema ORDER BY rowid")
        for rowid, gid, b in cur:
            total += 1
            f = fields_of(b)
            if 8 not in f or 9 not in f:
                continue
            s8 = as_str(b, f[8][0] + f[8][1])
            s9 = as_str(b, f[9][0] + f[9][1])
            if s9 is None:
                no_ja += 1
                continue
            ja = clean(s9)
            if not ja or not KANA.search(ja):
                continue
            spk, is_nar = parse_script(s8 or "")
            ko = ""
            if s8:
                last = s8.split("\n")[-1]
                m = SPEAK_RE.match(last)
                if m:
                    ko = clean(m.group(4) or "")
                else:
                    ko = clean(last)
            if not spk and not is_nar:
                is_nar = True
            if is_nar and not spk:
                narration += 1
            for cid, name, expr in spk:
                speakers[name] += 1
                speaker_expr["%s:%s" % (name, expr)] += 1
            rec = {
                "row": rowid,
                "group": gid,
                "kind": "say" if spk else "narration",
                "speakers": [{"id": c, "name": n, "expr": e} for c, n, e in spk],
                "ja": ja,
                "ko": ko,
                "script": (s8 or "")[:400],
                "ja_raw": s9,
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            kept += 1
    finally:
        fh.close()

    stats = {
        "source_db": DB,
        "rows_total": total,
        "lines_kept": kept,
        "rows_without_ja": no_ja,
        "narration_lines": narration,
        "distinct_speakers": len(speakers),
    }
    with open(os.path.join(OUT_DIR, "_extract_stats.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT_DIR, "speakers.json"), "w", encoding="utf-8") as f:
        json.dump({
            "speakers": speakers.most_common(),
            "top_expressions": speaker_expr.most_common(40),
        }, f, ensure_ascii=False, indent=2)

    print(json.dumps(stats, ensure_ascii=False, indent=2))
    print()
    print("top speakers:")
    for name, n in speakers.most_common(15):
        print("   %-14s %d" % (name, n))
    print()
    print("wrote", out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
