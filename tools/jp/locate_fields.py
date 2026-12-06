# -*- coding: utf-8 -*-
"""Locate the text field and the speaker field in ScenarioScriptDBSchema.

v1 assumed the text lived in field 8. That was true for one row (a #hidemenu
command) and false in general: these rows are a union of many command shapes, so
which fields are present varies per row.

This script does not guess. It samples rows and reports, per field index:
  * how often the value resolves to a string
  * how often that string contains kana (i.e. is dialogue)
  * how often the value is an integer present in the character-name table

The winner for text is the field carrying kana, and the winner for speaker is the
field whose values live in the name table.

ASCII-only source.
"""

import collections
import re
import sqlite3
import struct
import sys

DB = r"D:\dev\ba-jp\TableBundles\ExcelDB.db"
SAMPLE = int(sys.argv[1]) if len(sys.argv) > 1 else 30000
KANA = re.compile("[\u3040-\u309f\u30a0-\u30ff]")


def u32(b, p):
    return struct.unpack_from("<I", b, p)[0]


def i32(b, p):
    return struct.unpack_from("<i", b, p)[0]


def fields(b):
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
    if n <= 0 or n > 5000 or tgt + 4 + n > len(b):
        return None
    # FlatBuffers strings are [uint32 length][utf-8 bytes][0x00]. The length
    # EXCLUDES the terminator, so the terminator sits at tgt+4+n - an earlier
    # version checked the last byte of the slice instead and rejected EVERY
    # string, which looked exactly like "this table has no text".
    raw = b[tgt + 4:tgt + 4 + n]
    if b[tgt + 4 + n:tgt + 4 + n + 1] != b"\x00":
        return None
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not s or any(ord(c) < 9 or (13 < ord(c) < 32) for c in s):
        return None
    return s


def main():
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    cur = con.cursor()
    cur.execute("SELECT CharacterName FROM ScenarioCharacterNameDBSchema")
    names = set(int(r[0]) for r in cur.fetchall())
    print("character-name hashes:", len(names))

    str_counts = collections.Counter()
    kana_counts = collections.Counter()
    name_counts = collections.Counter()
    samples = collections.defaultdict(list)
    rows = 0

    cur.execute("SELECT GroupId, Bytes FROM ScenarioScriptDBSchema LIMIT %d" % SAMPLE)
    for gid, b in cur:
        rows += 1
        try:
            f = fields(b)
        except Exception:
            continue
        for idx, (addr, raw) in f.items():
            s = as_str(b, addr + raw)
            if s is not None:
                str_counts[idx] += 1
                if KANA.search(s):
                    kana_counts[idx] += 1
                    if len(samples[idx]) < 5:
                        samples[idx].append((gid, s))
            else:
                if raw in names:
                    name_counts[idx] += 1

    print("rows sampled:", rows)
    print()
    print("%-4s %-10s %-10s %-14s" % ("fld", "strings", "with-kana", "in-name-table"))
    for idx in sorted(set(str_counts) | set(name_counts) | set(kana_counts)):
        print("%-4d %-10d %-10d %-14d"
              % (idx, str_counts[idx], kana_counts[idx], name_counts[idx]))

    print()
    for idx in sorted(kana_counts, key=lambda k: -kana_counts[k])[:4]:
        print("--- field %d kana samples (%d) ---" % (idx, kana_counts[idx]))
        for gid, s in samples[idx][:5]:
            print("   gid=%-6s %s" % (gid, s[:80]))
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
