# -*- coding: utf-8 -*-
"""Yuuka Pet - configuration.

All paths are absolute on purpose: the toolchain lives in D:\\dev (pure ASCII)
while the repository lives in the workspace. Mixing relative paths across those
two trees is how "works on my machine" bugs start.

ASCII-only source.
"""

import os

# ----------------------------------------------------------------- toolchain
DEV = os.environ.get("YUUKA_DEV_DIR", r"D:\dev")
LLAMA_DIR = os.path.join(DEV, "llama.cpp")
LLAMA_SERVER = os.path.join(LLAMA_DIR, "llama-server.exe")
FFMPEG_BIN = os.path.join(DEV, "ffmpeg-shared", "bin")   # TorchCodec needs DLLs
FFMPEG_EXE = os.path.join(DEV, "ffmpeg", "bin", "ffmpeg.exe")

# ----------------------------------------------------------------- models
GSV_ROOT = os.path.join(DEV, "GPT-SoVITS")
GSV_PYTHON = os.path.join(DEV, "venvs", "gsv", "Scripts", "python.exe")

BRAIN_MODELS = {
    "deepseek": "cloud:deepseek",
    "8b": os.path.join(DEV, "models", "llm", "Qwen3-8B-Q4_K_M.gguf"),
    "14b": os.path.join(DEV, "models", "llm", "Qwen3-14B-Q4_K_M.gguf"),
}

# Cloud DeepSeek is the default (fast, high quality, 0 VRAM); local Qwen3-8B/14B
# GGUF remain selectable via --model 8b / --model 14b for offline use.
DEFAULT_BRAIN = os.environ.get("YUUKA_BRAIN", "deepseek")

# Optional TOML fallback path (configure via .env / YUUKA_CONFIG_TOML if desired)
DEEPSEEK_FALLBACK_TOML = os.environ.get("YUUKA_CONFIG_TOML", "")

BRAIN_SAMPLING = {
    "deepseek": {"temperature": float(os.environ.get("YUUKA_TEMP", "0.7")),
                 "top_p": 0.9, "top_k": 0, "repeat_penalty": 1.0},
    # Temperature is the one knob that changes generation diversity directly;
    # YUUKA_TEMP lets the evaluator sweep it without editing this file.
    "8b": {"temperature": float(os.environ.get("YUUKA_TEMP", "0.5")),
           "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.15},
    "14b": {"temperature": 0.6, "top_p": 0.8, "top_k": 20, "repeat_penalty": 1.15},
}

LLAMA_ARGS = {
    "ctx": 8192,
    "ngl": 99,        # all layers on the RX 7900 XT
    "batch": 512,
    "ubatch": 512,
    "flash_attn": True,
    "port": 8080,
    # This machine exposes TWO Vulkan devices and the iGPU advertises MORE free
    # memory (15371 MiB vs 19653 MiB free on a bigger total). Measured in
    # tools/s3/probe_vulkan_device.py:
    #   default pick  -> 59-61 tok/s   (it currently picks the dGPU)
    #   --device Vulkan0 -> 59-61 tok/s (RX 7900 XT)
    #   --device Vulkan1 ->  4.5 tok/s  (iGPU)  <- 13x slower
    # Pinning the device makes that a guarantee instead of luck.
    "device": "Vulkan0",
}

# ----------------------------------------------------------------- TTS
TTS_WEIGHTS = {
    # GPT ckpt + SoVITS pth pairs available from the YouXiang fine-tune.
    "e10_e8": ("GPT_weights_v2/YouXiang-e10.ckpt",
               "SoVITS_weights_v2/YouXiang_e8_s192.pth"),
    "e15_e16": ("GPT_weights_v2/YouXiang-e15.ckpt",
                "SoVITS_weights_v2/YouXiang_e16_s384.pth"),
    "e15_e24": ("GPT_weights_v2/YouXiang-e15.ckpt",
                "SoVITS_weights_v2/YouXiang_e24_s576.pth"),
}
DEFAULT_TTS_WEIGHTS = "e10_e8"
TTS_REF_WAV = os.path.join(GSV_ROOT, "reference", "yuuka_ref_01.wav")
TTS_REF_TXT = os.path.join(GSV_ROOT, "reference", "yuuka_ref_01.txt")
TTS_OUT_DIR = os.path.join(GSV_ROOT, "out")

# ----------------------------------------------------------------- repo paths
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(REPO, "core", "data")
BRAIN_DATA = os.path.join(DATA_DIR, "brain")
SESSION_DIR = os.path.join(DATA_DIR, "sessions")
MEMORY_DIR = os.path.join(DATA_DIR, "memory")
MEMORY_DB = os.path.join(MEMORY_DIR, "yuuka_memory.db")
MOOD_JSON = os.path.join(MEMORY_DIR, "mood.json")
PROACTIVE_JSON = os.path.join(MEMORY_DIR, "proactive.json")

# ----------------------------------------------------------------- behaviour
# The pet speaks 1-2 sentences per turn; more than that feels like a monologue
# and multiplies TTS latency (CPU TTS is ~0.5x real time).
MAX_SENTENCES = 2
MAX_TOKENS = 260

# TTS on CPU costs 3-5 s per sentence. Keep it switchable so the chat loop can
# be iterated on without paying for synthesis every turn.
TTS_ENABLED_BY_DEFAULT = True
