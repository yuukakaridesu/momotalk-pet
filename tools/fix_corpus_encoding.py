#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fix_corpus_encoding.py — 修复语料中的"双重编码"损坏（M1/T1.3 数据清洗）

## 问题
`早濑优香 — 主线活动团体剧情合集.md` 的部分内容发生过一次
「UTF-8 字节被当作 GBK 解读、再存为 UTF-8」的双重编码事故，症状例如：

    You must've been exhausted. ... while waiting鈥攍et alone ...
                                             ^^^^^ 应为 "—" (em dash)
    Moving on鈥�                              应为 "—"
    I鈥檒l produce                            应为 "I'll"
    娲诲姩鍓ф儏 (Event Story)                 应为 "活动剧情"

## 修复原理
双重编码是可逆的：把字符串按 GBK 编码回字节，再按 UTF-8 解码，即可还原。

## 安全性
**必须逐行判定**，因为文件是"混合来源"的：
  · 被污染的行  → GBK→UTF-8 往返**成功**
  · 本来正常的行（含合法中文）→ 往返**失败**（UnicodeDecodeError）→ 保持原样
这样不会破坏原本正确的文本。本脚本的统计输出会证明这一点。

## 局限（重要）
若某处已经出现 U+FFFD (`�`)，说明原始字节**已被永久破坏**，无法还原，
只能标记出来人工处理。脚本会统计并列出这些位置。

用法：
    python tools/fix_corpus_encoding.py <输入md> [--out 输出md]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# 双重编码的典型标记字符（出现其一即视为"疑似被污染"）
MOJIBAKE_MARKERS = ("鈥", "锛", "銆", "鈥", "鏂", "鐨", "涓", "浣", "鍦", "寰", "婀", "鍓", "儏", "鍥", "綋")
REPLACEMENT = "\ufffd"


def try_repair(line: str) -> tuple[str, str]:
    """
    返回 (结果, 状态)，状态 ∈ {"clean", "repaired", "data_lost", "unrepairable"}
      clean        : 无需修复
      repaired     : 修复成功
      data_lost    : 行内有 U+FFFD，原始字节已丢失，无法完整还原
      unrepairable : 含疑似标记，但往返失败
    """
    has_marker = any(m in line for m in MOJIBAKE_MARKERS)
    has_fffd = REPLACEMENT in line

    if not has_marker and not has_fffd:
        return line, "clean"

    if has_fffd:
        # U+FFFD 无法编码回 GBK；只能保留并标记
        return line, "data_lost"

    try:
        fixed = line.encode("gbk").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return line, "unrepairable"

    # 修复后不应再含标记字符
    if any(m in fixed for m in MOJIBAKE_MARKERS):
        return line, "unrepairable"
    return fixed, "repaired"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--out", default=None)
    ap.add_argument("--report", default=None)
    ai = ap.parse_args()

    src = Path(ai.input)
    if not src.is_file():
        print(f"ERROR: not found: {src}")
        return 2
    dst = Path(ai.out) if ai.out else src.with_name(src.stem + "_fixed.md")
    rep = Path(ai.report) if ai.report else src.parent / "_encoding_report.md"

    raw_lines = src.read_text(encoding="utf-8", errors="replace").splitlines(keepends=False)

    stats = {"clean": 0, "repaired": 0, "data_lost": 0, "unrepairable": 0}
    examples: list[dict] = []
    out_lines: list[str] = []

    for n, line in enumerate(raw_lines, 1):
        fixed, status = try_repair(line)
        stats[status] += 1
        out_lines.append(fixed)
        if status in ("repaired", "data_lost", "unrepairable") and len(examples) < 400:
            examples.append({"line": n, "status": status, "before": line, "after": fixed})

    dst.write_text("\n".join(out_lines), encoding="utf-8")

    # ---- 报告 ---------------------------------------------------------------
    r: list[str] = []
    r.append("# 语料编码修复报告（fix_corpus_encoding.py 自动生成）")
    r.append("")
    r.append(f"- 输入：`{src.name}`（{len(raw_lines)} 行）")
    r.append(f"- 输出：`{dst.name}`")
    r.append("")
    r.append("## 统计")
    r.append("")
    r.append("| 状态 | 行数 | 含义 |")
    r.append("|---|---|---|")
    r.append(f"| clean | {stats['clean']} | 无需修复（含所有正常行与合法中文行）|")
    r.append(f"| **repaired** | **{stats['repaired']}** | ✅ 成功还原双重编码 |")
    r.append(f"| data_lost | {stats['data_lost']} | ⚠️ 含 `U+FFFD`，原始字节已丢失，**不可还原** |")
    r.append(f"| unrepairable | {stats['unrepairable']} | ⚠️ 含疑似标记但往返失败，需人工看 |")
    r.append("")
    r.append("## 修复样例（前 40 条）")
    r.append("")
    for e in examples[:40]:
        r.append(f"- L{e['line']} `{e['status']}`")
        r.append(f"  - 前：`{e['before'][:160]}`")
        r.append(f"  - 后：`{e['after'][:160]}`")
    r.append("")
    if stats["data_lost"]:
        r.append("## ⚠️ 数据已丢失的位置（U+FFFD）")
        r.append("")
        r.append("这些行里的 `�` 表示原始字节在污染过程中被替换掉了，**信息不可恢复**。")
        r.append("处理建议：这些位置多为破折号/引号/省略号，**不影响语义**，可直接用 `-`/`'`/`...` 兜底替换，或忽略。")
        r.append("")
        for e in [x for x in examples if x["status"] == "data_lost"][:40]:
            r.append(f"- L{e['line']}: `{e['before'][:160]}`")
        r.append("")
    rep.write_text("\n".join(r), encoding="utf-8")

    # ---- 控制台（纯 ASCII，避免 GBK 控制台报错）-----------------------------
    print("=" * 70)
    print("fix_corpus_encoding.py done")
    for k, v in stats.items():
        print(f"  {k:14s}: {v}")
    print(f"  output        : {dst}")
    print(f"  report        : {rep}")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
