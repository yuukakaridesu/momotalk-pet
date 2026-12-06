# -*- coding: utf-8 -*-
"""Dump every field of consecutive rows in one scenario group, nested included.

Purpose: find which field changes when the SPEAKER changes. In a scene with two
characters alternating, the speaker field is the one that flips back and forth
while the text field follows it. That is a much stronger signal than guessing
from field names.

ASCII-only source.
"""

import sqlite3
import struct
import sys

DB = r"D:\dev\ba-jp\TableBundles\ExcelDB.db"


def u32(b, p):
    return struct.unpack_from("<I", b, p)[0]


def i32(b, p):
    return struct.unpack_from("<i", b, p)[0]


def vtable(b, pos):
    vt = pos - i32(b, pos)
    if vt < 0 or vt + 4 > len(b):
        raise ValueError("vt")
    vtsize, objsize = struct.unpack_from("<HH", b, vt)
    if vtsize < 4 or vtsize % 2 or vt + vtsize > len(b):
        raise ValueError("vtsize")
    fields = [struct.unpack_from("<H", b, vt + 4 + i * 2)[0]
              for i in range((vtsize - 4) // 2)]
    return objsize, fields


def as_str(b, tgt):
    if tgt < 0 or tgt + 4 > len(b):
        return None
    n = u32(b, tgt)
    if n <= 0 or n > 5000 or tgt + 4 + n > len(b):
        return None
    if b[tgt + 4 + n:tgt + 4 + n + 1] != b"\x00":
        return None
    try:
        return b[tgt + 4:tgt + 4 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None


def render(b, pos, depth=0, max_depth=3):
    """Render a table cell compactly."""
    try:
        objsize, fs = vtable(b, pos)
    except Exception:
        return None
    parts = []
    for idx, foff in enumerate(fs):
        if foff == 0:
            continue
        addr = pos + foff
        if addr + 4 > len(b):
            continue
        raw = u32(b, addr)
        s = as_str(b, addr + raw)
        if s is not None:
            parts.append("f%d=%r" % (idx, s[:60]))
            continue
        tgt = addr + raw
        if depth < max_depth and 0 <= tgt < len(b):
            sub = render(b, tgt, depth + 1, max_depth)
            if sub is not None:
                parts.append("f%d={%s}" % (idx, sub))
                continue
        parts.append("f%d=%d" % (idx, raw))
    return " ".join(parts) if parts else None


def main():
    gid = int(sys.argv[1]) if len(sys.argv) > 1 else 12010
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 26
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    cur = con.cursor()
    cur.execute("""SELECT rowid, Bytes FROM ScenarioScriptDBSchema
                   WHERE GroupId = ? ORDER BY rowid LIMIT ?""", (gid, limit))
    for rowid, b in cur.fetchall():
        try:
            body = render(b, u32(b, 0))
        except Exception as exc:
            body = "ERR %s" % exc
        print("row %-7d %s" % (rowid, (body or "")[:300]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
