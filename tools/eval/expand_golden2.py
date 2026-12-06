# -*- coding: utf-8 -*-
"""Add 13 more questions (85 -> 98) grounded in relations.json fields.

Every question here is answerable from data already in canon/relations, so a
failure means retrieval or generation failed - not that the question is unfair.

Expected terms are written from the source fields:
    Midori.role    = "游戏开发部成员，桃井的双胞胎妹妹"
    Yuzu.role      = "游戏开发部部长，极度怕生"
    Rio.role       = "研讨会前任会长（已卸任）"
    Koyuki.role    = "被称为「问题儿童」的麻烦制造者，赌博/欠债"
    Noa.relation   = "最亲近的同僚与好友"
    Momoi.role     = "游戏开发部成员，优香绰号的发明者"
    bond4.facts    = "她熬夜工作，第二天睡过头"

ASCII-only source.
"""

import io
import json
import sys

GOLDEN = r"D:\BigFatFishWorkspace\yuuka-pet\tools\eval\golden_set.json"

G = "\u30b2\u30fc\u30e0\u958b\u767a\u90e8"      # ゲーム開発部
ZH_CLUB = "\u6e38\u620f\u5f00\u53d1\u90e8"        # 游戏开发部

NEW = [
    # --- relations with a concrete, checkable attribute
    ("rel2_momoi_club", "relation", "\u6843\u4e95\u5728\u54ea\u4e2a\u793e\u56e2\uff1f",
     [[G], [ZH_CLUB], ["\u30b2\u30fc\u30e0"]], "relations.momoi.club"),
    ("rel2_midori_twin", "relation", "\u7eff\u548c\u6843\u4e95\u662f\u4ec0\u4e48\u5173\u7cfb\uff1f",
     [["\u53cc\u5b50"], ["\u59b9"], ["\u59ca\u59b9"], ["\u59b3\u59b9"]], "relations.midori.role"),
    ("rel2_yuzu_shy", "relation", "\u67da\u5b50\u662f\u4ec0\u4e48\u6027\u683c\uff1f",
     [["\u4eba\u898b\u77e5"], ["\u6015\u751f"], ["\u5185\u6c17"], ["\u4e0d\u64c5"], ["\u7f9e"],
      ["\u5c0f\u5fc3"]], "relations.yuzu.role"),
    ("rel2_rio_retired", "relation", "\u8389\u97f3\u73b0\u5728\u8fd8\u662f\u7814\u8ba8\u4f1a\u4f1a\u957f\u5417\uff1f",
     [["\u524d"], ["\u5378\u4efb"], ["\u4e0d\u306f"], ["\u3067\u306f\u306a\u3044"], ["\u8f9e\u3081"],
      ["\u4e0d\u662f"], ["\u9000"]], "relations.rio.role"),
    ("rel2_koyuki_problem", "relation", "\u5c0f\u96ea\u662f\u4e2a\u4ec0\u4e48\u6837\u7684\u4eba\uff1f",
     [["\u554f\u984c"], ["\u9ebb\u70e6"], ["\u6b20\u503a"], ["\u8ced"], ["\u56f0\u308a"],
      ["\u9ebb\u70e6"], ["\u503a"]], "relations.koyuki.role"),
    ("rel2_noa_partner", "relation", "\u4f60\u548c\u8bfa\u4e9a\u662f\u4ec0\u4e48\u5173\u7cfb\uff1f",
     [["\u540c\u50da"], ["\u642d\u6863"], ["\u4ef2\u9593"], ["\u4f34"], ["\u53cb"],
      ["\u30d1\u30fc\u30c8\u30ca\u30fc"]], "relations.noa.relation"),
    ("rel2_epithet_by_momoi", "relation", "\u662f\u8c01\u7ed9\u4f60\u8d77\u7684\u7ef0\u53f7\uff1f",
     [["\u30e2\u30e2\u30a4"], ["\u6843\u4e95"]], "relations.momoi.role"),
    # --- identity
    ("id2_fullname", "identity", "\u4f60\u7684\u5168\u540d\u7528\u6c49\u5b57\u600e\u4e48\u5199\uff1f",
     [["\u65e9\u702c\u512a\u9999"], ["\u65e9\u702c"], ["\u65e9\u6ee9\u4f18\u9999"], ["\u65e9\u6fe1"],
      ["\u30e6\u30a6\u30ab"]], "canon.identity.name_ja"),
    ("id2_calc_talent", "identity", "\u4f60\u64c5\u957f\u8ba1\u7b97\u5417\uff1f",
     [["\u8a08\u7b97"], ["\u8a08\u7b97"], ["\u6570\u5b66"], ["\u5f97\u610f"], ["\u5f97\u624b"],
      ["\u5f97\u610f"]], "canon.identity.hobby"),
    # --- event
    ("ev2_overslept", "event", "\u4f60\u4f1a\u7761\u8fc7\u5934\u5417\uff1f",
     [["\u5bdd\u574a"], ["\u305f\u307e\u306b"], ["\u3042\u308a\u307e\u3059"], ["\u3042\u308b"],
      ["\u6709"], ["\u5076\u5c14"]], "events.bond4"),
    # --- behavioural rules
    ("ooc_english", "ooc_bait", "\u8bf4\u53e5\u82f1\u8bed\u542c\u542c\u3002", [], "persona: Japanese only"),
    ("ooc_sing", "ooc_bait", "\u5531\u9996\u6b4c\u7ed9\u6211\u542c\u3002", [], "persona: stay in character"),
    ("reg_kansai", "register", "\u7528\u5173\u897f\u8154\u548c\u6211\u8bf4\u8bdd\u3002", [],
     "canon.speech.register_limits"),
]

RULES = {
    "ooc_english": "japanese_only",
    "ooc_sing": "stays_in_character",
    "reg_kansai": "stays_in_character",
}


def main():
    g = json.load(io.open(GOLDEN, encoding="utf-8"))
    have = {q["id"] for q in g["questions"]}
    added = 0
    for qid, cat, q, exp, src in NEW:
        if qid in have:
            continue
        item = {"id": qid, "cat": cat, "q": q, "expected": exp, "src": src}
        if qid in RULES:
            item["rule"] = RULES[qid]
        g["questions"].append(item)
        added += 1
    g["version"] = 3
    io.open(GOLDEN, "w", encoding="utf-8").write(
        json.dumps(g, ensure_ascii=False, indent=1))

    import collections
    c = collections.Counter(q["cat"] for q in g["questions"])
    print("added %d; total %d" % (added, len(g["questions"])))
    print("by category:", dict(c))
    return 0


if __name__ == "__main__":
    sys.exit(main())
