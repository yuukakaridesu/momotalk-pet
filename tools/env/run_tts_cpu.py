# -*- coding: utf-8 -*-
"""
run_tts_cpu.py - synthesize YouXiang (Hayase Yuuka) Japanese speech on CPU.

Usage (run from the GPT-SoVITS repo root, or let this script chdir there):

    D:\\dev\\venvs\\gsv\\Scripts\\python.exe tools\\env\\run_tts_cpu.py
    ... --text "<japanese sentence>" --out out.wav --runs 5
    ... --gpt GPT_weights_v2/YouXiang-e15.ckpt --sovits SoVITS_weights_v2/YouXiang_e16_s384.pth

Why this script exists
----------------------
GPT-SoVITS v2 inference on CPU needs a few non-obvious things (all verified
against the repo source):

* `TTS_Config` does `configs_.get("custom", configs_["v2"])`, so the `custom:`
  block in tts_infer.yaml WINS. Editing `v2:` alone has no effect.
* If a weight path does not exist, `TTS_Config` silently prints
  "fall back to default ..." and loads the BASE v2 model instead of the
  fine-tune. This script fails loudly instead.
* `is_half` must be False on CPU (fp16 is unsupported there).
* The reference audio must be 3-10 seconds, or `_set_prompt_semantic` raises
  OSError (the message is in Chinese: reference audio outside the 3-10s range).
* `TTS.run` is a GENERATOR yielding (sample_rate, int16 ndarray).
* Reference + main text both use `text_lang="ja"`; `all_ja` is not required.
"""

import argparse
import os
import sys
import time

# ---------------------------------------------------------------- defaults
REPO_ROOT = r"D:\dev\GPT-SoVITS"
DEFAULT_CONFIG = os.path.join(REPO_ROOT, "GPT_SoVITS", "configs", "tts_infer.yaml")
DEFAULT_REF_WAV = os.path.join(REPO_ROOT, "reference", "yuuka_ref_01.wav")
DEFAULT_REF_TXT = os.path.join(REPO_ROOT, "reference", "yuuka_ref_01.txt")

# The first line Yuuka should ever say, and its Chinese subtitle.
#
# CRITICAL: this file is launched by Windows PowerShell 5.1, which reads
# BOM-less files as the ANSI codepage (GBK here). Non-ASCII literals in this
# file would therefore arrive mangled. Every non-ASCII string is built from
# \uXXXX escapes instead, so the bytes on disk stay pure ASCII.
def _u(*codes):
    return "".join(chr(c) for c in codes)


# "Sensei, wasting money again? Haah... I suppose there's nothing to be done."
FIRST_LINE_JA = _u(
    0x5148, 0x751F, 0x3001, 0x307E, 0x305F, 0x7121, 0x99C4, 0x9063, 0x3044,
    0x3067, 0x3059, 0x304B, 0x3002, 0x306F, 0x3042, 0x2026, 0x2026, 0x3057,
    0x3087, 0x3046, 0x304C, 0x306A, 0x3044, 0x3067, 0x3059, 0x306D, 0x3002,
)
# "Teacher... spending money carelessly again? Sigh... I really can't help you."
FIRST_LINE_ZH = _u(
    0x8001, 0x5E08, 0x2026, 0x2026, 0x53C8, 0x4E71, 0x82B1, 0x94B1, 0x4E86,
    0x5417, 0x3002, 0x5509, 0x2026, 0x2026, 0x771F, 0x62FF, 0x60A8, 0x6CA1,
    0x529E, 0x6CD5, 0x5462, 0x3002,
)


# The full-shared FFmpeg build. TorchAudio >= 2.9 routes load()/save() through
# TorchCodec, which dlopen()s libtorchcodec_core<N>.dll; that DLL depends on
# avcodec/avformat/... which are NOT on the default Windows DLL search path.
# Registering this directory is what makes it load. Verified: without it,
# torchaudio.load() raises "Could not load libtorchcodec ... full-shared".
FFMPEG_SHARED_BIN = r"D:\dev\ffmpeg-shared\bin"


def _prepare_ffmpeg_dlls():
    """Put the full-shared FFmpeg DLLs where TorchCodec can find them.

    MUST run before torchaudio is imported anywhere in the process.
    """
    if not os.path.isdir(FFMPEG_SHARED_BIN):
        print("[warn] ffmpeg-shared bin not found: %s" % FFMPEG_SHARED_BIN)
        return
    os.environ["PATH"] = FFMPEG_SHARED_BIN + os.pathsep + os.environ.get("PATH", "")
    try:
        os.add_dll_directory(FFMPEG_SHARED_BIN)
        print("[info] ffmpeg-shared DLLs registered: %s" % FFMPEG_SHARED_BIN)
    except Exception as exc:
        print("[warn] add_dll_directory failed (%s); relying on PATH" % exc)


def bootstrap():
    """chdir to the repo root and make `tools` / `GPT_SoVITS` importable."""
    _prepare_ffmpeg_dlls()
    # GPT-SoVITS uses tqdm for its inner progress bars. They write to stderr and
    # produce tens of KB of noise per run, which also makes PowerShell report a
    # spurious NativeCommandError. Disable them unless the caller wants them.
    os.environ.setdefault("TQDM_DISABLE", "1")
    if os.path.isdir(REPO_ROOT):
        os.chdir(REPO_ROOT)
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    gsv = os.path.join(REPO_ROOT, "GPT_SoVITS")
    if gsv not in sys.path:
        sys.path.insert(0, gsv)
    try:
        from tools.portable_runtime import activate as _activate
        _activate(change_cwd=True)
    except Exception as exc:                      # not fatal for a plain checkout
        print("[warn] portable_runtime.activate() failed: %s" % exc)


def _as_posix(p):
    return p.replace("\\", "/") if p else p


def main():
    ap = argparse.ArgumentParser(description="GPT-SoVITS v2 CPU synthesis (YouXiang)")
    ap.add_argument("--text", default=FIRST_LINE_JA, help="Japanese text to synthesize")
    ap.add_argument("--zh", default=FIRST_LINE_ZH, help="Chinese subtitle to print")
    ap.add_argument("--out", default="yuuka_first_cpu.wav", help="output wav path")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--ref-wav", default=DEFAULT_REF_WAV)
    ap.add_argument("--ref-txt", default=DEFAULT_REF_TXT)
    ap.add_argument("--gpt", default="GPT_weights_v2/YouXiang-e10.ckpt")
    ap.add_argument("--sovits", default="SoVITS_weights_v2/YouXiang_e8_s192.pth")
    ap.add_argument("--runs", type=int, default=1,
                    help="synthesize this many times with different seeds (stability check)")
    ap.add_argument("--seed", type=int, default=-1)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--threads", type=int, default=0,
                    help="torch CPU threads; 0 = leave torch default")
    ap.add_argument("--text-split", default="cut5")
    args = ap.parse_args()

    bootstrap()

    import numpy as np
    import soundfile as sf
    import torch

    if args.threads > 0:
        torch.set_num_threads(args.threads)
        print("[info] torch threads = %d" % args.threads)

    from GPT_SoVITS.TTS_infer_pack.TTS import TTS, TTS_Config

    # ---------------------------------------------------------- preflight
    problems = []
    for label, path in (("reference wav", args.ref_wav), ("reference text", args.ref_txt)):
        if not os.path.exists(path):
            problems.append("%s missing: %s" % (label, path))
    for label, path in (("GPT weights", args.gpt), ("SoVITS weights", args.sovits)):
        if not os.path.exists(path):
            problems.append("%s missing: %s" % (label, path))
    if problems:
        print("[FATAL] preflight failed:")
        for p in problems:
            print("        - %s" % p)
        return 2

    ref_text = open(args.ref_txt, "r", encoding="utf-8-sig").read().strip()
    if not ref_text:
        print("[FATAL] reference transcript is empty: %s" % args.ref_txt)
        return 2

    # ------------------------------------------------------ config + model
    cfg = TTS_Config(_as_posix(args.config))
    print("[info] resolved config:")
    for k in ("version", "device", "is_half", "t2s_weights_path",
              "vits_weights_path", "bert_base_path", "cnhuhbert_base_path"):
        print("        %-22s %s" % (k, cfg.configs.get(k)))

    # Guard against the silent fall-back to the base model.
    want_t2s = os.path.basename(args.gpt)
    if want_t2s not in str(cfg.configs.get("t2s_weights_path", "")):
        print("[warn] config t2s_weights_path is %r, expected it to end with %r"
              % (cfg.configs.get("t2s_weights_path"), want_t2s))
        print("[warn] overriding with the requested fine-tune weights")
        cfg.configs["t2s_weights_path"] = _as_posix(args.gpt)
    want_vits = os.path.basename(args.sovits)
    if want_vits not in str(cfg.configs.get("vits_weights_path", "")):
        print("[warn] overriding vits_weights_path -> %s" % args.sovits)
        cfg.configs["vits_weights_path"] = _as_posix(args.sovits)

    # Force CPU / float32 regardless of what the file says.
    cfg.device = torch.device("cpu")
    cfg.is_half = False
    cfg.configs["device"] = "cpu"
    cfg.configs["is_half"] = False

    t0 = time.time()
    print("[info] loading models on CPU (float32) ...")
    tts = TTS(cfg)
    print("[info] models loaded in %.1f s" % (time.time() - t0))

    ref_dur = None
    try:
        info = sf.info(args.ref_wav)
        ref_dur = info.duration
        print("[info] reference audio: %.2f s, %d Hz, %d ch"
              % (ref_dur, info.samplerate, info.channels))
        if not (3.0 <= ref_dur <= 10.0):
            print("[warn] reference audio is outside the 3-10 s window; "
                  "GPT-SoVITS may raise OSError")
    except Exception as exc:
        print("[warn] could not read reference audio info: %s" % exc)

    base_inputs = {
        "text": args.text,
        "text_lang": "ja",
        "ref_audio_path": _as_posix(args.ref_wav),
        "prompt_text": ref_text,
        "prompt_lang": "ja",
        "top_k": 15,
        "top_p": 1,
        "temperature": 1,
        "text_split_method": args.text_split,
        "batch_size": 1,
        "split_bucket": False,
        "speed_factor": args.speed,
        "fragment_interval": 0.3,
        "parallel_infer": False,      # serial VITS is faster on CPU
        "repetition_penalty": 1.35,
        "streaming_mode": False,
        "return_fragment": False,
    }

    print("\n[jp] %s" % args.text)
    print("[zh] %s\n" % args.zh)

    written = []
    for i in range(args.runs):
        seed = args.seed if args.seed >= 0 else -1
        inputs = dict(base_inputs)
        inputs["seed"] = seed
        out = args.out
        if args.runs > 1:
            root, ext = os.path.splitext(args.out)
            out = "%s_run%d%s" % (root, i + 1, ext)

        t1 = time.time()
        audio = None
        sr = None
        for chunk_sr, chunk in tts.run(inputs):
            sr = chunk_sr
            audio = chunk if audio is None else np.concatenate([audio, chunk])
        gen_time = time.time() - t1

        if audio is None:
            print("[FATAL] run %d produced no audio" % (i + 1))
            return 3

        sf.write(out, audio, sr)
        audio_sec = len(audio) / float(sr)
        rtf = gen_time / audio_sec if audio_sec > 0 else float("inf")
        written.append(out)
        print("[run %d] %.2f s audio in %.2f s  ->  RTF %.3f  (%s)"
              % (i + 1, audio_sec, gen_time, rtf, out))

    print("\n[done] wrote:")
    for w in written:
        print("       %s  (%d bytes)" % (w, os.path.getsize(w)))
    print("\nListen, then check: is the timbre Yuuka? Any repeated or dropped words?")
    return 0


if __name__ == "__main__":
    sys.exit(main())
