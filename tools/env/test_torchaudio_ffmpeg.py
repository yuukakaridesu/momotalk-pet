# -*- coding: utf-8 -*-
# Test whether pointing the DLL search at our full-shared FFmpeg build makes
# torchaudio (>=2.9, which routes load()/save() through TorchCodec) work.
# ASCII-only.
import os
import sys

FFMPEG_BIN = r"D:\dev\ffmpeg-shared\bin"

print("ffmpeg-shared bin exists:", os.path.isdir(FFMPEG_BIN))
if os.path.isdir(FFMPEG_BIN):
    dlls = sorted(f for f in os.listdir(FFMPEG_BIN) if f.lower().endswith(".dll"))
    print("dlls (%d): %s" % (len(dlls), ", ".join(dlls)))

# Strategy 1: PATH (Windows resolves non-safely-searched dependencies from PATH)
os.environ["PATH"] = FFMPEG_BIN + os.pathsep + os.environ.get("PATH", "")
# Strategy 2: explicit DLL directory
try:
    handle = os.add_dll_directory(FFMPEG_BIN)
    print("add_dll_directory OK")
except Exception as exc:
    handle = None
    print("add_dll_directory failed:", exc)

import torch
print("torch:", torch.__version__)

import torchaudio
print("torchaudio:", torchaudio.__version__)

REF = r"D:\dev\GPT-SoVITS\reference\yuuka_ref_01.wav"
try:
    wav, sr = torchaudio.load(REF)
    print("torchaudio.load OK: shape=%s sr=%d dtype=%s" % (tuple(wav.shape), sr, wav.dtype))
except Exception as exc:
    print("torchaudio.load FAILED: %s: %s" % (type(exc).__name__, str(exc)[:400]))
    sys.exit(1)

# also confirm writing works, since TTS.run returns int16 arrays written by soundfile
out = r"D:\dev\_tmp\ta_roundtrip.wav"
try:
    torchaudio.save(out, wav, sr)
    print("torchaudio.save OK: %d bytes" % os.path.getsize(out))
except Exception as exc:
    print("torchaudio.save FAILED: %s: %s" % (type(exc).__name__, str(exc)[:400]))

print("RESULT: torchaudio usable with ffmpeg-shared on PATH")
