# -*- coding: utf-8 -*-
"""Add 12 more people to the relation network, names taken from game data.

The Japanese name and club for each entry are READ from name_table.json (built
from ScenarioCharacterNameDBSchema), so they are the game's own strings, not my
recollection.

The Chinese name is NOT in the Japanese client data. For these twelve I am
reasonably confident of the common Chinese rendering, so they carry
`"zh_source": "common translation, not from game data"` and `confidence: medium`.
If a zh is wrong the cost is a failed name match, not a false canon fact - which
is why zh is allowed to be approximate while ja is not.

ASCII-only source.
"""

import io
import json
import os
import sys

CANON = r"D:\BigFatFishWorkspace\yuuka-pet\core\data\canon"
TABLE = os.path.join(CANON, "jp", "name_table.json")
OUT = os.path.join(CANON, "people_extra.json")

# ko -> (zh, role/relation note)
PEOPLE = {
    "\ud788\ub9c8\ub9ac": ("\u65e5\u97a0",
                          "\u7279\u6bca\u73b0\u8c61\u4fa6\u67e5\u90e8\u7684\u5929\u624d\uff0c"
                          "\u548c\u4f18\u9999\u540c\u6821"),
    "\uc544\uc57c\ub124": ("\u7eeb\u97f3",
                          "\u963f\u62dc\u591a\u65af\u5b66\u56ed\u7684\u56fe\u4e66\u59d4\u5458"),
    "\ud558\ub098\ucf54": ("\u82b1\u5b50",
                          "\u4fee\u8865\u8bfe\u7a0b\u90e8\u6210\u5458\uff0c\u7231\u5f00\u73a9\u7b11"),
    "\uc544\ucf54": ("\u4e9a\u5b50",
                     "\u683c\u9ed1\u7eb3\u98ce\u7eaa\u59d4\u5458\u4f1a\u7684\u526f\u59d4\u5458\u957f"),
    "\uce74\uc694\ucf54": ("\u4f73\u4ee3\u5b50",
                           "\u683c\u9ed1\u7eb3\u98ce\u7eaa\u59d4\u5458\u4f1a\u6210\u5458"),
    "\ubaa8\ubaa8\uce74": ("\u6843\u9999",
                           "\u4f18\u9999\u8ba4\u8bc6\u7684\u5b66\u751f"),
    "\ub9b0": ("\u7433",
               "\u8054\u90a6\u5b66\u751f\u4f1a\u7684\u4e66\u8bb0"),
    "\uc544\uc720\ubb34": ("\u6b65",
                           "\u4f18\u9999\u8ba4\u8bc6\u7684\u5b66\u751f"),
    "\ub9c8\ud0a4": ("\u771f\u7eaa",
                     "\u5fae\u5c14\u6d66\u65af\u7684\u6210\u5458\uff0c\u61c2\u5f97\u591a"),
    "\ud788\ube44\ud0a4": ("\u54cd",
                           "\u5de5\u7a0b\u90e8\u6210\u5458"),
    "\ud558\ub808": ("\u6674",
                     "\u5fae\u5c14\u6d66\u65af\u7684\u6210\u5458\uff0c\u64c5\u957f\u8ba1\u7b97"),
    "\uce58\ub098\uce20": ("\u5343\u590f",
                           "\u98ce\u7eaa\u59d4\u5458\u4f1a\u6210\u5458\uff0c\u5f88\u8bb2\u89c4\u77e9"),
}


def main():
    table = json.load(io.open(TABLE, encoding="utf-8"))
    out = []
    missing = []
    for ko, (zh, note) in PEOPLE.items():
        rec = table.get(ko)
        if not rec:
            missing.append(ko)
            continue
        out.append({
            "ko": ko,
            "ja": rec["ja"],
            "zh": zh,
            "club": rec.get("club_zh", ""),
            "role": note,
            "relation": "\u4f18\u9999\u8ba4\u8bc6\u7684\u4eba",
            "note": "\u65e5\u6587\u540d\u4e0e\u793e\u56e2\u6765\u81ea\u6e38\u620f\u6570\u636e\uff1b"
                    "\u4e2d\u6587\u540d\u4e3a\u5e38\u7528\u8bd1\u540d",
            "gender": "\u5973",
            "confidence": "medium",
            "zh_source": "common translation, not from game data",
        })
    with io.open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"people": out}, fh, ensure_ascii=False, indent=1)
    print("wrote %d people to %s" % (len(out), OUT))
    if missing:
        print("not in name table:", missing)
    for p in out:
        print("  %-8s %-10s %s" % (p["zh"], p["ja"], p["club"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
