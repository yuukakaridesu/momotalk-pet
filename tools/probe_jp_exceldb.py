# -*- coding: utf-8 -*-
"""Prove that the JP ExcelDB.db yields usable Japanese dialogue.

The scenario tables store FlatBuffers blobs, not plain columns. We do not have
the .fbs schemas here, but the payload embeds UTF-8 string tables, so Japanese
text can be recovered by scanning for valid UTF-8 runs that contain kana. This
is enough to answer the only question that matters right now:

    does a Japanese corpus of Yuuka's dialogue exist and is it extractable?

ASCII-only source.
"""

import re
import sqlite3
import sys

DB = r"D:\dev\ba-jp\TableBundles\ExcelDB.db"
KANA = re.compile("[\u3040-\u309f\u30a0-\u30ff]")
# a UTF-8 string run inside the blob
RUN = re.compile(rb"[\x20-\x7e\xe3\xe4\xe5\xe6\xe7\xe8\xe9\xea\xeb\xec\xed\xee"
                 rb"\xef\x80-\xbf\xc2-\xdf\xd0-\xd9\xf0-\xf4]{4,}")


def jp_strings(blob, min_kana=1):
    out = []
    for m in RUN.finditer(blob):
        try:
            s = m.group(0).decode("utf-8")
        except UnicodeDecodeError:
            continue
        if len(s) < 4:
            continue
        if len(KANA.findall(s)) >= min_kana:
            out.append(s)
    return out


def main():
    con = sqlite3.connect("file:%s?mode=ro" % DB.replace("\\", "/"), uri=True)
    cur = con.cursor()

    # ---- 1. LocalizeDB: the easy one
    cur.execute("SELECT COUNT(*) FROM LocalizeDBSchema")
    n_loc = cur.fetchone()[0]
    cur.execute("SELECT Key, Bytes FROM LocalizeDBSchema LIMIT 400")
    loc = []
    for key, blob in cur.fetchall():
        loc.extend(jp_strings(blob))
    print("=" * 70)
    print("LocalizeDBSchema: %d rows; sampled 400 -> %d JP strings"
          % (n_loc, len(loc)))
    for s in loc[:6]:
        print("   ", s[:80])

    # ---- 2. ScenarioScript: the real dialogue
    cur.execute("SELECT COUNT(*) FROM ScenarioScriptDBSchema")
    n_scr = cur.fetchone()[0]
    cur.execute("SELECT GroupId, Bytes FROM ScenarioScriptDBSchema LIMIT 3000")
    rows = cur.fetchall()
    seen = {}
    total = 0
    for gid, blob in rows:
        ss = jp_strings(blob)
        if ss:
            total += len(ss)
            seen.setdefault(gid, []).extend(ss)
    print()
    print("=" * 70)
    print("ScenarioScriptDBSchema: %d rows; sampled %d -> %d JP strings in %d groups"
          % (n_scr, len(rows), total, len(seen)))
    # show one group's extracted strings: this is what a scene looks like
    for gid, ss in list(seen.items())[:2]:
        print()
        print("--- group %s : %d strings ---" % (gid, len(ss)))
        for s in ss[:14]:
            print("    %s" % s[:90])

    # ---- 3. Yuuka's name present?
    print()
    print("=" * 70)
    hits = 0
    for gid, ss in seen.items():
        for s in ss:
            if "\u512a\u9999" in s or "\u30e6\u30a6\u30ab" in s:
                hits += 1
    print("sampled strings mentioning Yuuka: %d" % hits)

    # ---- 4. CharacterName table: can we identify speakers?
    cur.execute("SELECT CharacterName, Bytes FROM ScenarioCharacterNameDBSchema LIMIT 5")
    print()
    print("ScenarioCharacterNameDBSchema sample (name hash -> payload strings):")
    for cname, blob in cur.fetchall():
        ss = jp_strings(blob, min_kana=0)
        eng = [x for x in ss if "Yuuka" in x or "Character" in x]
        print("   %-12s %s" % (cname, (eng or ss)[:3]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
