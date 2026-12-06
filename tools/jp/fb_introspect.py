# -*- coding: utf-8 -*-
"""Generic FlatBuffers introspector for Blue Archive JP table blobs (v2).

v1 only tried "inline int" and "offset -> string", so nested tables and vectors
showed up as meaningless small integers. This version resolves all four shapes
FlatBuffers actually uses:

    inline scalar | offset -> string | offset -> table (recurse) | offset -> vector

FlatBuffers nodes are self-describing enough to walk with these four rules, which
is what lets us recover a schema without the original .fbs.

ASCII-only source.
"""

import struct
import sys

MAX_DEPTH = 4


def u32(buf, pos):
    if pos < 0 or pos + 4 > len(buf):
        raise ValueError("u32 oob @%d" % pos)
    return struct.unpack_from("<I", buf, pos)[0]


def i32(buf, pos):
    return struct.unpack_from("<i", buf, pos)[0]


def vtable_of(buf, table_pos):
    soff = i32(buf, table_pos)
    vt = table_pos - soff
    if vt < 0 or vt + 4 > len(buf):
        raise ValueError("bad vtable")
    vt_size = struct.unpack_from("<H", buf, vt)[0]
    obj_size = struct.unpack_from("<H", buf, vt + 2)[0]
    if vt_size < 4 or vt_size % 2 or vt + vt_size > len(buf):
        raise ValueError("bad vtable size")
    if obj_size < 4 or obj_size > 4096:
        raise ValueError("bad obj size")
    fields = [struct.unpack_from("<H", buf, vt + i * 2)[0]
              for i in range(2, vt_size // 2)]
    return vt, obj_size, fields


def as_string(buf, pos):
    if pos < 0 or pos + 4 > len(buf):
        return None
    n = u32(buf, pos)
    if n <= 0 or n > 20000 or pos + 4 + n > len(buf):
        return None
    raw = buf[pos + 4:pos + 4 + n]
    if raw[-1:] != b"\x00":
        return None
    try:
        s = raw[:-1].decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not s:
        return None
    if any(ord(ch) < 9 or (13 < ord(ch) < 32) for ch in s):
        return None
    return s


def as_vector(buf, pos, depth):
    """Return ('vector', n, preview) if pos looks like a vector."""
    if pos < 0 or pos + 4 > len(buf):
        return None
    n = u32(buf, pos)
    if n == 0 or n > 100000:
        return None
    start = pos + 4
    if start + n * 4 > len(buf):
        return None
    # heuristic: elements are either scalars or offsets
    elems = []
    ok_off = 0
    for i in range(n):
        elems.append(u32(buf, start + i * 4))
    for e in elems:
        tgt = start + e
        if 0 <= tgt < len(buf) and (as_string(buf, tgt) is not None or
                                    _is_table(buf, tgt)):
            ok_off += 1
    if ok_off == n and depth < MAX_DEPTH:
        return ("vector-of-offsets", n, elems, start)
    return ("vector-of-scalars", n, elems, start)


def _is_table(buf, pos):
    try:
        vt, obj, fields = vtable_of(buf, pos)
    except Exception:
        return False
    return True


def walk(buf, pos, depth, out, label):
    try:
        vt, obj_size, fields = vtable_of(buf, pos)
    except Exception:
        out.append("%s: not a table" % label)
        return
    out.append("%s table @%d vtable@%d obj=%d nfields=%d"
               % ("  " * depth, pos, vt, obj_size, len(fields)))
    for idx, foff in enumerate(fields):
        if foff == 0:
            continue
        addr = pos + foff
        if addr + 4 > len(buf):
            out.append("%sf%-2d oob" % ("  " * (depth + 1), idx))
            continue
        raw = u32(buf, addr)
        s = as_string(buf, addr + raw)
        if s is not None:
            out.append("%sf%-2d string %r" % ("  " * (depth + 1), idx, s[:100]))
            continue
        if depth < MAX_DEPTH:
            tpos = addr + raw
            if _is_table(buf, tpos):
                out.append("%sf%-2d -> nested" % ("  " * (depth + 1), idx))
                walk(buf, tpos, depth + 1, out, "f%d" % idx)
                continue
            vec = as_vector(buf, tpos, depth)
            if vec:
                kind, n, elems, start = vec
                out.append("%sf%-2d -> %s n=%d" % ("  " * (depth + 1), idx, kind, n))
                if kind == "vector-of-offsets":
                    for j, e in enumerate(elems[:6]):
                        t2 = start + e
                        if _is_table(buf, t2):
                            walk(buf, t2, depth + 2, out, "f%d[%d]" % (idx, j))
                        else:
                            s2 = as_string(buf, t2)
                            if s2 is not None:
                                out.append("%s    [%d] %r" % ("  " * (depth + 1), j, s2[:90]))
                continue
        # fall through: scalar
        val = i32(buf, addr)
        out.append("%sf%-2d scalar %d (0x%08x)"
                   % ("  " * (depth + 1), idx, val, val & 0xFFFFFFFF))


def main():
    import sqlite3
    db = sys.argv[1] if len(sys.argv) > 1 else r"D:\dev\ba-jp\TableBundles\ExcelDB.db"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
    cur = con.cursor()
    cur.execute("SELECT GroupId, Bytes FROM ScenarioScriptDBSchema LIMIT %d" % n)
    for gid, blob in cur.fetchall():
        print("=" * 78)
        print("GroupId=%s blob=%d bytes" % (gid, len(blob)))
        out = []
        try:
            walk(blob, u32(blob, 0), 0, out, "root")
        except Exception as exc:
            out.append("ERROR: %s" % exc)
        print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
