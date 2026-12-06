# -*- coding: utf-8 -*-
"""Build a Korean -> Japanese character-name table straight from the game data.

Why this matters: relations.json documents 19 people, chosen because I knew their
names. The corpus mentions 1,272 speakers. Guessing the Japanese spelling of the
rest would poison the canon - a wrong name is worse than a missing one.

ScenarioCharacterNameDBSchema turns out to carry, per row:
    portrait path     UIs/01_Common/01_Character/Student_Portrait_Hihumi
    spine path
    Chinese club name (補習授業部)
    Japanese name     (ヒフミ)
    Korean club name  (보충수업부)
    Korean name       (히후미)

So the mapping is authoritative, not remembered. This extracts it to
core/data/canon/jp/name_table.json as {ko: {ja, club_zh, portrait}}.

ASCII-only source.
"""

import io
import json
import os
import re
import sqlite3
import sys

DB = r"D:\dev\ba-jp\TableBundles\ExcelDB.db"
OUT = r"D:\BigFatFishWorkspace\yuuka-pet\core\data\canon\jp\name_table.json"


def strings_in(blob):
    """Every (length-prefixed UTF-8) string inside a FlatBuffers blob."""
    out = []
    i = 0
    n = len(blob)
    while i + 4 <= n:
        ln = int.from_bytes(blob[i:i + 4], "little")
        if 2 <= ln <= 120 and i + 4 + ln <= n:
            raw = blob[i + 4:i + 4 + ln]
            try:
                text = raw.decode("utf-8")
                if text and all(c.isprintable() for c in text):
                    out.append(text)
                    i += 4 + ln
                    continue
            except UnicodeDecodeError:
                pass
        i += 1
    return out


def main():
    uri = "file:%s?mode=ro" % DB.replace("\\", "/")
    con = sqlite3.connect(uri, uri=True)
    cur = con.cursor()
    cur.execute("SELECT CharacterName, Bytes FROM ScenarioCharacterNameDBSchema")
    rows = cur.fetchall()
    con.close()
    print("rows:", len(rows))

    table = {}
    for _hash, blob in rows:
        strings = strings_in(blob)
        if len(strings) < 4:
            continue
        # last four are: club_zh, name_ja, club_ko, name_ko
        club_zh, name_ja, club_ko, name_ko = strings[-4:]
        if not name_ko or not name_ja:
            continue
        portrait = ""
        for s in strings:
            m = re.search(r"Student_Portrait_([A-Za-z]+)", s)
            if m:
                portrait = m.group(1)
                break
        table[name_ko] = {"ja": name_ja, "club_zh": club_zh, "portrait": portrait}

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with io.open(OUT, "w", encoding="utf-8") as fh:
        json.dump(table, fh, ensure_ascii=False, indent=1, sort_keys=True)

    print("mapped:", len(table))
    for probe in ("\uc720\uc6b0\uce74", "\ub178\uc544", "\ucf54\uc720\ud0a4",
                  "\ud788\ub9c8\ub9ac", "\uc544\uc57c\ub124", "\ub9c8\ud0a4",
                  "\ud788\ube44\ud0a4", "\ud558\ub808", "\uce58\ub098\uce20",
                  "\ubaa8\ubaa8\uc774", "\uc720\uc988"):
        v = table.get(probe)
        print("  %-8s -> %s" % (probe, ("%s | %s | %s" % (v["ja"], v["club_zh"], v["portrait"]))
                                if v else "NOT FOUND"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
