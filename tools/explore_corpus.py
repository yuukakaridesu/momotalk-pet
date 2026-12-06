#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
explore_corpus.py — 侦察脚本：先搞清楚语料里"说话人标签"到底长什么样。

用途：为 parse_corpus.py（正式解析器，见 docs/08 §2）提供**数据驱动**的角色名册，
      而不是凭猜测写规则。

运行：
    python tools/explore_corpus.py "<语料路径>"

只依赖标准库。
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

# ---- 噪声行（见 docs/08 §2.1）--------------------------------------------
NOISE_PATTERNS = [
    r"^From Blue Archive Wiki$",
    r"^Jump to navigation Jump to search$",
    r"^Previous: ",
    r"^Next: ",
    r"^Loading\.\.\.$",
    r"^File:.*\.(jpg|jpeg|png|ogg|mp3|gif)$",
    r"^\[\]\(\)$",
    r"^&lt; ",
    r"^-{3,}$",
    r"^Source: https?://",
]
NOISE_RE = [re.compile(p) for p in NOISE_PATTERNS]

SOURCE_RE = re.compile(r"^#\s*Source:\s*(?P<url>\S+)\s*$")


def is_noise(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    return any(rx.match(s) for rx in NOISE_RE)


def load_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return text.splitlines()


def split_scenes(lines: list[str]) -> list[dict]:
    """以 '# Source: <url>' 为界切分场景。"""
    scenes: list[dict] = []
    cur: dict | None = None
    for ln in lines:
        m = SOURCE_RE.match(ln.strip())
        if m:
            if cur:
                scenes.append(cur)
            cur = {"url": m.group("url"), "raw": []}
            continue
        if cur is not None:
            cur["raw"].append(ln)
    if cur:
        scenes.append(cur)
    return scenes


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    path = Path(sys.argv[1])
    if not path.is_file():
        print(f"文件不存在: {path}")
        return 2

    lines = load_lines(path)
    scenes = split_scenes(lines)

    print("=" * 78)
    print(f"文件       : {path.name}")
    print(f"总行数     : {len(lines)}")
    print(f"识别到的场景: {len(scenes)}")

    # 场景间的"前言"部分（第一个 Source 之前的正文）
    first_src_idx = next((i for i, l in enumerate(lines) if SOURCE_RE.match(l.strip())), None)
    if first_src_idx:
        print(f"第一个 Source 出现在第 {first_src_idx + 1} 行（之前为文档头部）")

    # ---- 候选说话人标签侦察 -------------------------------------------------
    # 观察到的格式：「说话人标签行 + 空行 + 台词行」交替。
    # 因此：一个非噪声行，如果它的下一非空行的再下一行是空行 / 或它本身很短且无句末标点，
    # 就更可能是标签。这里用最宽松的启发式收集候选，再人工筛。
    candidates: Counter[str] = Counter()
    for scene in scenes:
        raw = scene["raw"]
        for i, ln in enumerate(raw):
            s = ln.strip()
            if is_noise(s):
                continue
            # 候选条件：短行 + 无句末标点 + 不以小写字母开头
            if len(s) > 45:
                continue
            if s[-1] in ".!?,;:":
                continue
            if not s[0].isupper():
                continue
            # 不能含小写词（"Now that everyone's here..." 这类会被长度挡住，双保险）
            if len(s.split()) > 4:
                continue
            candidates[s] += 1

    print()
    print("=" * 78)
    print("候选说话人标签 TOP 80（按出现次数）")
    print("=" * 78)
    for label, cnt in candidates.most_common(80):
        print(f"{cnt:6d}  {label}")

    # ---- 分面统计：候选标签的"前缀"分布 -------------------------------------
    # 观察到的真实格式如 "YuukaSeminar"（名字与社团名无空格拼接）。
    # 统计前 6 个字符，看能否分离出人名。
    print()
    print("=" * 78)
    print("候选标签按前 6 字符聚合（用于推导人名）")
    print("=" * 78)
    prefix: Counter[str] = Counter()
    for label, cnt in candidates.items():
        prefix[label[:6]] += 1
    for p, cnt in prefix.most_common(40):
        samples = [l for l in candidates if l.startswith(p)][:4]
        print(f"{cnt:5d}  {p!r:12s} 例: {samples}")

    # ---- 非 ASCII 检查（编码损坏定位）--------------------------------------
    print()
    print("=" * 78)
    print("非 ASCII 字符所在行（编码损坏排查）")
    print("=" * 78)
    bad = 0
    for i, ln in enumerate(lines, 1):
        if any(ord(ch) > 127 for ch in ln):
            bad += 1
            if bad <= 15:
                print(f"  L{i}: {ln.strip()[:100]}")
    print(f"  含非 ASCII 的行数: {bad}")

    # ---- 每个场景的规模 -----------------------------------------------------
    print()
    print("=" * 78)
    print("场景规模（前 15 / 共 %d）" % len(scenes))
    print("=" * 78)
    sized = sorted(((sum(1 for l in s["raw"] if not is_noise(l)), s["url"]) for s in scenes), reverse=True)
    for n, url in sized[:15]:
        print(f"  {n:5d} 行  {url.split('/wiki/')[-1]}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
