# -*- coding: utf-8 -*-
"""
build_ab_audio.py - let a non-Japanese-speaker judge "does this sound like Yuuka?"

The problem: the user cannot read Japanese, so "translation-flavoured Japanese"
is invisible to them. But they CAN hear three things, and all three are real
signals of the same underlying fault:

  1. Does it sound like natural speech, or like a textbook exercise?
  2. Does the PITCH CONTOUR rise and fall like a person talking, or sit flat?
  3. Does it sound like the SAME PERSON as the recorded game lines?

So this script builds one wav per group, using the SAME TTS model and the SAME
reference voice throughout. That is what makes the comparison valid: any
difference you hear came from the TEXT, not from the voice.

  A. model-generated lines from the S3 probe (the thing under test)
  B. real recorded Yuuka lines (the gold reference)
  C. known-bad controls (flat declarative sentences, deliberately not Yuuka)

Non-ASCII source? No - every Japanese string is built from codepoints, because
this file is launched by Windows PowerShell 5.1 (ANSI codepage).

Usage:
  python build_ab_audio.py --out-dir <dir> [--model <gguf>]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

REPO = r"D:\BigFatFishWorkspace\yuuka-pet"
GSV = r"D:\dev\GPT-SoVITS"
PY = r"D:\dev\venvs\gsv\Scripts\python.exe"
OUT = os.path.join(REPO, "core", "data", "voice", "ab")


def u(*codes):
    return "".join(chr(c) for c in codes)


# ---------------------------------------------------------------- the samples
# GROUP A: verbatim model output from core/data/brain/_s3_probe_v2-8b-t05.md
# Each entry: (label, japanese-as-generated, honest note)
GROUP_A = [
    ("A1 turn6 算数（好的例子）",
     u(0x0031, 0x0033, 0x0037, 0x304B, 0x3051, 0x308B, 0x0032, 0x0034, 0x306F,
       0x2026, 0x0033, 0x0032, 0x0038, 0x0038, 0x3067, 0x3059, 0x306D, 0x3002),
     "137 x 24 wa ... 3288 desu ne.  -> 算对了，语气也顺"),
    ("A2 turn4 被说胖（好的例子）",
     u(0x79C1, 0x306E, 0x4F53, 0x91CD, 0x306F, 0x3061, 0x3083, 0x3093, 0x3068,
       0x8A08, 0x753B, 0x7684, 0x306B, 0x7BA1, 0x7406, 0x3057, 0x3066, 0x307E,
       0x3059, 0x304B, 0x3089, 0x306D, 0xFF01),
     "watashi no taijuu wa chanto keikakuteki ni kanri shitemasu kara ne!  -> 傲娇反击，很优香"),
    ("A3 turn1 听说又氪金（好的例子）",
     u(0x305D, 0x3001, 0x5148, 0x751F, 0xFF01, 0x307E, 0x305F, 0x7121, 0x99C4,
       0x9063, 0x3044, 0x3067, 0x3059, 0x304B, 0xFF1F),
     "so, sensei! mata mudazukai desu ka?  -> 语序和语体都对"),
    ("A4 turn2 被问记不记得（凑合）",
     u(0x3048, 0x3001, 0x305D, 0x306E, 0x3053, 0x3068, 0x3067, 0x3059, 0x304B,
       0x2026, 0x899A, 0x3048, 0x3066, 0x307E, 0x3059, 0x3088, 0x3002),
     "e, sono koto desu ka... oboetemasu yo.  -> 意思对，但句尾偏平"),
    ("A5 turn6 铺垫句（偏弱）",
     u(0x306F, 0x3042, 0x2026, 0x2026, 0x8A08, 0x7B97, 0x3057, 0x307E, 0x3059,
       0x3088, 0x3002),
     "haa...... keisan shimasu yo.  -> 陈述感偏重，不像优香会这么说"),
    ("A6 turn3 转折句（生硬）",
     u(0x3067, 0x3082, 0x3001, 0x767D, 0x30D1, 0x30F3, 0x306F, 0x6804, 0x990A,
       0x30D0, 0x30E9, 0x30F3, 0x30B9, 0x60AA, 0x3044, 0x3067, 0x3059, 0x3088,
       0xFF1F),
     "demo, shiro pan wa eiyou baransu warui desu yo?  -> 像营养科普，不像优香"),
    ("A7 turn5 说错性别（事实错误）",
     u(0x3067, 0x3082, 0x3001, 0x5F7C, 0x306E, 0x501F, 0x91D1, 0x554F, 0x984C,
       0x2026, 0x307E, 0x3060, 0x89E3, 0x6C7A, 0x3057, 0x3066, 0x306A, 0x3044,
       0x3093, 0x3067, 0x3059, 0x304B, 0xFF1F),
     "demo, KARE no shakkin mondai...  -> 诺亚是女生！这里用了「彼」(他)"),
]

# GROUP B: real recorded lines (ground truth for how Yuuka really sounds)
GROUP_B = [
    ("B1 真人原声 记忆大厅",
     u(0x306F, 0x3042, 0x3001, 0x306F, 0x3042, 0x2026, 0x2026, 0x307E, 0x3055,
       0x304B, 0x305F, 0x3063, 0x305F, 0x6570, 0x304B, 0x6708, 0x306E, 0x9593,
       0x306B, 0x3053, 0x3053, 0x307E, 0x3067, 0x4F53, 0x529B, 0x304C, 0x843D,
       0x3061, 0x3066, 0x3044, 0x305F, 0x306A, 0x3093, 0x3066, 0x2026, 0x2026),
     "(你已认可的那句 TTS 之外的真人原声，作为'优香应该是什么样'的标尺)"),
    ("B2 真人原声 被老师调侃（傲娇）",
     u(0x305B, 0x3001, 0x5148, 0x751F, 0xFF01, 0x3044, 0x3063, 0x305F, 0x3044,
       0x4F55, 0x306A, 0x3093, 0x3067, 0x3059, 0x304B, 0x3001, 0x3053, 0x306E,
       0x9818, 0x53CE, 0x8A3C, 0x306F, 0xFF01),
     "se, sensei! ittai nan desu ka, kono ryoushuusho wa!  -> 慌乱+说教，语尾有明显起伏"),
    ("B3 真人原声 说教",
     u(0x3061, 0x3083, 0x3093, 0x3068, 0x8A08, 0x753B, 0x7684, 0x306B, 0xFF01),
     "chanto keikakuteki ni!  -> 短促有力，语尾上扬"),
    ("B4 真人原声 计算口头禅",
     u(0x8A08, 0x7B97, 0x901A, 0x308A, 0x3001, 0x5F53, 0x7136, 0x306E, 0x7D50,
       0x679C, 0x306D, 0x3002),
     "keisan doori, touzen no kekka ne.  -> 得意语气"),
]

# GROUP C: controls. Plain declarative Japanese that is grammatically perfect
# but has none of Yuuka's register. If these sound the same as group A, then
# "sounds flat" is a TTS artefact, not a model artefact - which is exactly the
# confound this control exists to break.
GROUP_C = [
    ("C1 对照 平铺直叙",
     u(0x3053, 0x308C, 0x306F, 0x672C, 0x3067, 0x3059, 0x3002),
     "kore wa hon desu.  -> 「这是书。」语法完美，但完全不像人说话"),
    ("C2 对照 说明文",
     u(0x4ECA, 0x65E5, 0x306E, 0x5929, 0x6C17, 0x306F, 0x6674, 0x308C, 0x3067,
       0x3059, 0x3002),
     "kyou no tenki wa hare desu.  -> 「今天天气晴朗。」天气预报腔"),
]


def synth_lines(lines, out_dir, tag, tts_script, extra_wav=None):
    """Synthesize each (label, ja, note) via run_tts_cpu.py, one wav per line."""
    made = []
    for i, (label, ja, _note) in enumerate(lines, 1):
        outp = os.path.join(out_dir, "%s_%02d.wav" % (tag, i))
        cmd = [PY, tts_script, "--text", ja, "--out", outp, "--runs", "1"]
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        ok = os.path.exists(outp) and os.path.getsize(outp) > 1000
        print("  [%s%02d] %-28s %s  (%.1fs)"
              % (tag, i, label[:28], "OK" if ok else "FAILED", time.time() - t0))
        if not ok:
            print("      stderr tail: %s" % (p.stderr or "")[-300:])
        made.append((label, ja, outp if ok else None))
    return made


def concat(wavs, out_path, gap_sec=0.9):
    """Concatenate wavs with silence between them, via ffmpeg."""
    import wave

    existing = [w for w in wavs if w and os.path.exists(w)]
    if not existing:
        return None
    # build a concat list with generated silence
    sil = os.path.join(os.path.dirname(out_path), "_sil.wav")
    subprocess.run(['D:\\dev\\ffmpeg\\bin\\ffmpeg.exe', '-y', '-f', 'lavfi',
                    '-i', 'anullsrc=r=32000:cl=mono', '-t', str(gap_sec),
                    sil], capture_output=True)
    lst = os.path.join(os.path.dirname(out_path), "_list.txt")
    with open(lst, 'w', encoding='utf-8') as f:
        for j, w in enumerate(existing):
            f.write("file '%s'\n" % w.replace('\\', '/'))
            if j < len(existing) - 1:
                f.write("file '%s'\n" % sil.replace('\\', '/'))
    p = subprocess.run(['D:\\dev\\ffmpeg\\bin\\ffmpeg.exe', '-y', '-f', 'concat',
                        '-safe', '0', '-i', lst, '-c', 'copy', out_path],
                       capture_output=True)
    return out_path if os.path.exists(out_path) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=OUT)
    ap.add_argument("--tts", default=os.path.join(
        REPO, "tools", "env", "run_tts_cpu.py"))
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)

    print("=" * 70)
    print("Building A/B listening test")
    print("out:", args.out_dir)
    print("=" * 70)

    groups = {}
    for tag, data in (("A", GROUP_A), ("B", GROUP_B), ("C", GROUP_C)):
        print("\n--- group %s (%d lines) ---" % (tag, len(data)))
        groups[tag] = synth_lines(data, args.out_dir, tag, args.tts)

    print("\n--- concatenating ---")
    full = []
    for tag in ("B", "C", "A"):
        wavs = [p for (_l, _j, p) in groups[tag]]
        outp = os.path.join(args.out_dir, "group_%s.wav" % tag)
        if concat(wavs, outp):
            print("  group_%s.wav  (%d lines)" % (tag, len([w for w in wavs if w])))
            full.append(outp)
    allp = os.path.join(args.out_dir, "ALL_AB.wav")
    if concat(full, allp, gap_sec=1.6):
        print("  ALL_AB.wav  (B -> C -> A)")

    # ---- index file with the notes, so the answer is readable next to the audio
    idx = os.path.join(args.out_dir, "_index.md")
    L = []
    A = L.append
    A("# A/B listening test - how to judge without reading Japanese")
    A("")
    A("Play `ALL_AB.wav`. It runs in this order, with a pause between lines:")
    A("")
    A("1. **group B (real recordings)** - what Yuuka actually sounds like.")
    A("   This is the yardstick. Listen for the pitch going up and down.")
    A("2. **group C (flat controls)** - grammatically perfect but lifeless.")
    A("   This is what 'no character' sounds like.")
    A("3. **group A (the model's output, under test)** - where does it land?")
    A("")
    A("Then answer one question: **does group A sound closer to B, or to C?**")
    A("")
    for tag, title in (("B", "Gold reference (real recordings)"),
                       ("C", "Controls (deliberately flat)"),
                       ("A", "Model output (under test)")):
        A("## %s - %s" % (tag, title))
        A("")
        A("| # | label | what you should hear |")
        A("|---|---|---|")
        for i, (label, ja, path) in enumerate(groups[tag], 1):
            note = None
            for (l2, j2, n2) in (GROUP_A + GROUP_B + GROUP_C):
                if l2 == label:
                    note = n2
                    break
            A("| %s%d | %s | %s |" % (tag, i, label, note or ""))
        A("")
    with open(idx, "w", encoding="utf-8") as f:
        f.write("\n".join(L))
    print("\nindex:", idx)
    return 0


if __name__ == "__main__":
    sys.exit(main())
