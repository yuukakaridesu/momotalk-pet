# -*- coding: utf-8 -*-
"""One-off: record the P0/P1 implementation in the docs."""

import io

CANON_README = r"D:\BigFatFishWorkspace\yuuka-pet\core\data\canon\README.md"
DOC13 = r"D:\BigFatFishWorkspace\yuuka-pet\docs\13-顶层设计v2-知识与记忆.md"

CANON_ADD = '''
---

## 7. 已建成（2026-10-17 · P0/P1）

```
core/data/canon/
├── canon.json        设定事实（26 条，每条带 src 出处）
├── relations.json    关系网（19 人：ko/ja/zh/en + 性别 + 关系 + 语料同场证据）
├── events.json       正典事件（羁绊剧情 1-5 的关键事实）
├── lexicon.py        中文触发词 → 日文关键词（跨语言检索用）
└── jp/               语料（见上）
```

对应代码：

| 文件 | 作用 |
|---|---|
| `core/yuuka/retrieval.py` | BM25（CJK 字符二元组）+ 人物别名匹配 + 跨语言扩展 |
| `core/yuuka/context.py` | 每轮装配【确定知道的事】【提到的人】【相关的往事】【语气参考】 |

> ⚠️ `canon.json` 里的事实是**手工整理**并逐条标了出处的——一条错事实的代价高于缺失。
> `relations.json` 的 `cooccur_groups` 是**从 150,748 行语料算出来的**，不是写的。
'''

DOC13_ADD = '''
---

## 12. 实施进度（2026-10-17 更新）

| 阶段 | 状态 | 产出 |
|---|---|---|
| **P0 语料工程** | ✅ **完成** | `core/data/canon/jp/`（150,748 条 + 1,493 条优香） |
| **P0 结构化** | ✅ **完成** | `canon.json` / `relations.json` / `events.json` / `lexicon.py` |
| **P1 检索服务** | ✅ **完成** | `core/yuuka/retrieval.py`（BM25 + 二元组 + 跨语言词典） |
| **P3 装配器** | 🟡 **初版完成** | `core/yuuka/context.py`（4 个块，已接入 engine 的 ask/ask_stream） |
| **P2 会话记忆** | ⬜ 未开始 | 目前 `_recent_ja` 只用于**反重复检查**，还不是真记忆 |
| **P4 评测** | 🟠 部分 | 有 `analyse_quality.py`；E1/E4 待建 |

### 12.1 已确认修好的问题（确定性，非运气）

| 原问题 | 现在 | 机制 |
|---|---|---|
| 生日答 3 月 12 日 | **3 月 14 日 + 円周率の日** | 正典检索 + 关键词触发 |
| 「小雪是谁？」 | **认识，且知道她在考试** | 关系网别名（小雪/コユキ） |
| 「ノアは彼」「借金」 | **性别错误 0 次** | 硬性规则"所有学生都是女性" |
| 三个话题同一句开场 | 同一 opener 会被机械检出并重生成 | `check_repetition`（对照最近 8 句） |
| 「ですわ」式大小姐腔 | **消失**（真实台词 1,493 条中出现 0 次） | 正典 register 规则 + `check_style_drift` |
| 「我是人类」 | 改为**当失礼问题带过** | `check_ai_claim` + 用她真实台词做范例 |
| 汉字数字答对却报错 | **已修**：能识别「三千二百八十八」 | `arithmetic.kanji_numbers` |

### 12.2 ⚠️ 诚实的局限

1. **8B 的输出方差很大。** 同一套 15 轮，一次质量明显好（生日、10 万円、白面包都到位），另一次明显差（句子短、多处套话）。
   **单轮对比不可作为验收依据** —— 评测必须跑多次取统计。
2. **重生成有时会变差。** 检查只保证"不违规"，不保证"更好"；曾出现重试把正确答案换成"不记得生日"。
   已修掉其中一半（重试丢失检索上下文），但选优策略仍粗糙。
3. **会话记忆（P2）还没做。** 现在她"记得"的只是最近 8 句原文，不是真记忆。
'''

def main():
    t = io.open(CANON_README, encoding="utf-8").read()
    if "已建成（2026-10-17" not in t:
        t = t.rstrip() + "\n" + CANON_ADD
        io.open(CANON_README, "w", encoding="utf-8", newline="\n").write(t)
        print("canon README updated")

    d = io.open(DOC13, encoding="utf-8").read()
    if "## 12. 实施进度" not in d:
        d = d.rstrip() + "\n" + DOC13_ADD
        io.open(DOC13, "w", encoding="utf-8", newline="\n").write(d)
        print("doc 13 updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
