#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
parse_corpus.py — 优香剧情语料解析器（M1/T1.3 原型）

把 bluearchive.wiki 的剧情 dump 清洗、切分、抽取成结构化数据，供
  · L2 原作记忆（Canon RAG）索引
  · 日语风格参考集构建
使用。规格见 docs/08-数据资产与目录规范.md §2。

设计要点（数据驱动，而非硬编码猜测）：
  1. 实测发现说话人标签格式为「人名 + 社团名」**无空格拼接**，如
        YuukaSeminar / NoaSeminar / MomoiGame Development Department
     → 先剥离已知社团后缀，剩下的就是人名（Pass 1，自我引导）
  2. 用 Pass 1 得到的人名集合，再回头识别「不带社团后缀」的独立人名标签
     （如 Shiroko / Arona / Kei）→ Pass 2
  3. 标签之后的第一条非噪声行 = 台词

只依赖标准库。

用法：
    python tools/parse_corpus.py <输入md> [--outdir DIR] [--samples N]
所有产物以 UTF-8 写入文件，报告同时打印到 stdout。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# ---------------------------------------------------------------------------
# 1. 常量与规则
# ---------------------------------------------------------------------------

# 社团 / 组织后缀（按长度降序剥离，见 docs/08 §2.3）
CLUB_SUFFIXES = [
    "Game Development Department",
    "Super Phenomenon Task Force",
    "Kronos School of Journalism",
    "General Student Council",
    "Foreclosure Task Force",
    "Ninjutsu Research Club",
    "Gourmet Research Society",
    "Engineering Department",
    "Make-Up Work Club",
    "Inner Discipline Club",
    "Problem Solver 68",
    "Justice Task Force",
    "The Shittim Chest",
    "School Lunch Club",
    "Yin-Yang Club",
    "RABBIT Squad",
    "Arius Squad",
    "Prefect Team",
    "The Sisterhood",
    "Average Person",
    "High School Girl",
    "Tea Party",
    "Seminar",
    "Veritas",
    "Gematria",
    "Hostage",
    "C&C",
]
CLUB_SUFFIXES.sort(key=len, reverse=True)

# 噪声行（排版残留）
NOISE_PATTERNS = [
    r"^From Blue Archive Wiki$",
    r"^Jump to navigation Jump to search$",
    r"^Previous: ",
    r"^Next: ",
    r"^Next Episode: ",
    r"^Loading\.\.\.$",
    r"^File:.*\.(jpg|jpeg|png|ogg|mp3|gif|webp)$",
    r"^\[\]\(\)$",
    r"^&lt; ",
    r"^-{3,}$",
    r"^Source: https?://",
    r"^Escape Sequences Available: \d+$",
]

# 舞台指示 / 非台词短行（会被 Pass 1 误判为"人名+社团"之外的标签）
STAGE_DIRECTIONS = {
    "BGM stops", "BGM plays", "Screen shakes", "To be continued", "A battle ensues",
    "White Rabbit", "Loading...", "Sound effect", "Flashback", "Scene changes",
    "BGM Starts", "BGM Plays",
}

# 额外说话人（不带社团后缀，但需要被识别为说话人而非台词）
EXTRA_SPEAKERS = {
    "Sensei": "老师",
    "Reply": "老师",
    "Player": "老师",
}

# 中文译名（仅用于展示；缺失则回退为英文）
ZH_NAMES = {
    "Yuuka": "早濑优香", "Noa": "生盐诺亚", "Rio": "调月莉央", "Koyuki": "黑崎小雪",
    "Momoi": "才羽桃井", "Midori": "才羽绿", "Aris": "天童爱丽丝", "Yuzu": "花冈柚子",
    "Sensei": "老师", "Reply": "老师", "Rin": "七神凛", "Arona": "阿罗娜",
    "Shiroko": "砂狼白子", "Hoshino": "小鸟游星野", "Nonomi": "奥空绫音",
    "Serika": "黑见芹香", "Ayane": "阿罗娜", "Mika": "圣园弥香", "Nagisa": "桐生桔梗",
    "Seia": "百合园圣亚", "Hina": "空崎日奈", "Ako": "银镜伊织", "Iori": "银镜伊织",
    "Hasumi": "羽川莲实", "Himari": "明星日鞠", "Chihiro": "小涂千寻",
    "Maki": "小涂真纪", "Hare": "小涂晴", "Kotama": "小涂小玉",
}

SOURCE_RE = re.compile(r"^#\s*Source:\s*(?P<url>\S+)\s*$")
TITLE_RE = re.compile(r"^#\s+(?P<title>.+?)\s*$")
NOISE_RE = [re.compile(p) for p in NOISE_PATTERNS]

# 编码损坏的标题（实测 L21838 / L37859），见 docs/08 §1.3
MOJIBAKE_FIX = {
    "娲诲姩鍓ф儏": "活动剧情",
    "鍥綋鍓ф儏": "团体剧情",
}


def is_noise(line: str) -> bool:
    s = line.strip()
    if not s:
        return True
    return any(rx.match(s) for rx in NOISE_RE)


def fix_mojibake(s: str) -> str:
    for bad, good in MOJIBAKE_FIX.items():
        s = s.replace(bad, good)
    return s


def strip_club(line: str) -> tuple[str, str] | None:
    """若 line == 人名 + 社团后缀，返回 (人名, 社团)，否则 None。"""
    for club in CLUB_SUFFIXES:
        if line.endswith(club):
            name = line[: -len(club)].strip()
            if name and len(name) <= 25 and name[0].isupper():
                return name, club
    return None


def plausible_name(name: str) -> bool:
    """人名是否是合理的短标识符（排除整句台词）。"""
    if not (0 < len(name) <= 25):
        return False
    if name in STAGE_DIRECTIONS:
        return False
    if name[-1] in ".!?,;:":
        return False
    # 最多 3 个词，且不含句中小写词（"Now that everyone's here" 会被挡掉）
    words = name.split()
    if len(words) > 3:
        return False
    return True


# ---------------------------------------------------------------------------
# 2. 主流程
# ---------------------------------------------------------------------------

def split_scenes(lines: list[str]) -> tuple[list[dict], list[str]]:
    """以 '# Source: <url>' 为界切分场景。返回 (场景列表, 文档头部行)。"""
    scenes: list[dict] = []
    header: list[str] = []
    cur: dict | None = None
    for i, ln in enumerate(lines, 1):
        m = SOURCE_RE.match(ln.strip())
        if m:
            if cur:
                scenes.append(cur)
            cur = {"url": m.group("url"), "start_line": i, "raw": []}
            continue
        if cur is None:
            header.append(ln)
        else:
            cur["raw"].append(ln)
    if cur:
        scenes.append(cur)
    return scenes, header


def parse_scene(scene: dict, name_set: set[str]) -> dict:
    """解析单个场景：识别说话人与台词，抽取元数据。"""
    raw = scene["raw"]
    title = None
    location = None
    synopsis = None
    lines: list[dict] = []

    # 元数据扫描
    for ln in raw:
        s = fix_mojibake(ln.strip())
        if is_noise(s):
            continue
        m = TITLE_RE.match(s)
        if m and title is None and not s.startswith("# Source"):
            title = m.group("title")
            continue
        if synopsis is None and len(s) > 60:
            synopsis = s
        if location is None and len(s) <= 45 and not strip_club(s) and s not in name_set:
            # 台词开始前的独立短行，视为地点
            if len(lines) == 0 and not s.endswith("."):
                location = s

    # 台词抽取：标签行 -> 其后第一条非噪声行
    i = 0
    n = len(raw)
    while i < n:
        s = fix_mojibake(raw[i].strip())
        if is_noise(s):
            i += 1
            continue

        speaker = None
        if s in EXTRA_SPEAKERS:
            speaker = s
        elif s in name_set and s not in STAGE_DIRECTIONS:
            speaker = s
        else:
            hit = strip_club(s)
            if hit and plausible_name(hit[0]):
                speaker = hit[0]

        if speaker is None:
            i += 1
            continue

        # 找下一条台词
        j = i + 1
        while j < n and is_noise(fix_mojibake(raw[j].strip())):
            j += 1
        if j >= n:
            break
        text = fix_mojibake(raw[j].strip())
        # 下一条如果是另一个标签，说明这条标签没有台词
        is_next_label = (
            text in EXTRA_SPEAKERS
            or text in name_set
            or (strip_club(text) is not None and plausible_name(strip_club(text)[0]))
        )
        if not is_next_label and len(text) > 0:
            lines.append({
                "speaker": speaker,
                "text": text,
                "line_no": scene["start_line"] + j,
            })
            i = j + 1
        else:
            i += 1

    return {
        "url": scene["url"],
        "start_line": scene["start_line"],
        "title": title,
        "location": location,
        "synopsis": synopsis,
        "lines": lines,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--outdir", default=None)
    ap.add_argument("--samples", type=int, default=30)
    ai = ap.parse_args()

    path = Path(ai.input)
    if not path.is_file():
        print(f"ERROR: 文件不存在: {path}")
        return 2
    outdir = Path(ai.outdir) if ai.outdir else path.parent / "_parsed"
    outdir.mkdir(parents=True, exist_ok=True)

    lines = fix_mojibake(path.read_text(encoding="utf-8", errors="replace")).splitlines()
    scenes_raw, header = split_scenes(lines)

    # ---- Pass 1：从「人名+社团」标签中自我引导出人物名册 -------------------
    name_counter: Counter[str] = Counter()
    club_counter: Counter[str] = Counter()
    for sc in scenes_raw:
        for ln in sc["raw"]:
            s = fix_mojibake(ln.strip())
            if is_noise(s):
                continue
            hit = strip_club(s)
            if hit and plausible_name(hit[0]):
                name_counter[hit[0]] += 1
                club_counter[hit[1]] += 1

    name_set = {n for n, c in name_counter.items() if c >= 2}
    name_set |= set(EXTRA_SPEAKERS)

    # ---- Pass 2：完整解析 ---------------------------------------------------
    scenes = [parse_scene(sc, name_set) for sc in scenes_raw]

    # ---- 产物 1：scenes.jsonl ----------------------------------------------
    with (outdir / "scenes.jsonl").open("w", encoding="utf-8") as f:
        for idx, sc in enumerate(scenes):
            f.write(json.dumps({
                "scene_id": idx,
                "url": sc["url"],
                "title": sc["title"],
                "location": sc["location"],
                "synopsis": sc["synopsis"],
                "n_lines": len(sc["lines"]),
            }, ensure_ascii=False) + "\n")

    # ---- 产物 2：yuuka_lines.jsonl（含上下文）------------------------------
    yuuka_lines: list[dict] = []
    for idx, sc in enumerate(scenes):
        ls = sc["lines"]
        for k, item in enumerate(ls):
            if item["speaker"] != "Yuuka":
                continue
            ctx_before = [ls[t]["text"] for t in range(max(0, k - 2), k)]
            ctx_after = [ls[t]["text"] for t in range(k + 1, min(len(ls), k + 3))]
            speakers_before = [ls[t]["speaker"] for t in range(max(0, k - 2), k)]
            yuuka_lines.append({
                "id": f"c{idx:03d}-{k:04d}",
                "scene_id": idx,
                "url": sc["url"],
                "scene_title": sc["title"],
                "location": sc["location"],
                "line_no": item["line_no"],
                "text": item["text"],
                "ctx_before": ctx_before,
                "ctx_after": ctx_after,
                "speakers_before": speakers_before,
            })
    with (outdir / "yuuka_lines.jsonl").open("w", encoding="utf-8") as f:
        for row in yuuka_lines:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # ---- 产物 3：解析报告 ---------------------------------------------------
    total_dialogue = sum(len(sc["lines"]) for sc in scenes)
    speaker_counter: Counter[str] = Counter()
    for sc in scenes:
        for item in sc["lines"]:
            speaker_counter[item["speaker"]] += 1

    r: list[str] = []
    r.append("# 语料解析报告（parse_corpus.py 自动生成）")
    r.append("")
    r.append(f"- 输入文件：`{path.name}`")
    r.append(f"- 总行数：{len(lines)}")
    r.append(f"- 识别场景数：{len(scenes)}")
    r.append(f"- 识别台词总数：**{total_dialogue}**")
    r.append(f"- **优香台词数：{len(yuuka_lines)}**")
    r.append(f"- 自我引导得到的人物名数量：{len(name_counter)}（名册门槛 >=2 次）")
    r.append("")
    r.append("## 说话人台词数 TOP 30")
    r.append("")
    r.append("| 说话人 | 中文名 | 台词数 |")
    r.append("|---|---|---|")
    for spk, cnt in speaker_counter.most_common(30):
        r.append(f"| {spk} | {ZH_NAMES.get(spk, '—')} | {cnt} |")
    r.append("")
    r.append("## 场景一览（台词数降序，前 25）")
    r.append("")
    r.append("| # | 场景标题 | 地点 | 台词数 | 来源 |")
    r.append("|---|---|---|---|---|")
    for idx, sc in sorted(enumerate(scenes), key=lambda t: -len(t[1]["lines"]))[:25]:
        url_short = sc["url"].split("/wiki/")[-1]
        r.append(f"| {idx} | {sc['title'] or '—'} | {sc['location'] or '—'} | {len(sc['lines'])} | `{url_short}` |")
    r.append("")
    r.append("## 优香台词抽样（用于人工校验解析质量）")
    r.append("")
    for row in yuuka_lines[: ai.samples]:
        r.append(f"**[{row['id']}]** `{row['scene_title']}` / `{row['location']}`  ")
        if row["ctx_before"]:
            r.append(f"  › 上文：{' ｜ '.join(row['ctx_before'])}")
        r.append(f"  ★ **优香：{row['text']}**")
        if row["ctx_after"]:
            r.append(f"  › 下文：{' ｜ '.join(row['ctx_after'])}")
        r.append("")
    r.append("## 统计：优香台词按场景分布（前 20）")
    r.append("")
    by_scene: Counter[int] = Counter(row["scene_id"] for row in yuuka_lines)
    for sid, cnt in by_scene.most_common(20):
        r.append(f"- {cnt:4d} 条 · {scenes[sid]['title']} (`{scenes[sid]['url'].split('/wiki/')[-1]}`)")
    r.append("")

    report = "\n".join(r)
    (outdir / "_parse_report.md").write_text(report, encoding="utf-8")

    # 控制台只打印 ASCII 摘要，避免 GBK 控制台编码报错
    print("=" * 70)
    print("parse_corpus.py done")
    print(f"  input lines      : {len(lines)}")
    print(f"  scenes           : {len(scenes)}")
    print(f"  dialogue lines   : {total_dialogue}")
    print(f"  YUUKA lines      : {len(yuuka_lines)}")
    print(f"  names discovered : {len(name_counter)}")
    print(f"  top speakers     : {', '.join(f'{k}={v}' for k, v in speaker_counter.most_common(6))}")
    print(f"  outdir           : {outdir}")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
