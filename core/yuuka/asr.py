# -*- coding: utf-8 -*-
"""Local SenseVoice-Small (int8) ASR engine powered by sherpa-onnx.

Zero VRAM usage, ~60-120ms CPU latency, automatic Chinese/Japanese/English
recognition with inverse text normalization (punctuation).
"""

import io
import json
import os
import re
import threading
import time
import wave

import numpy as np

DEFAULT_MODEL_DIR = r"D:\dev\models\asr\sensevoice-small"
_TAG_RE = re.compile(r"<\|[^|]+\|>")

# Unambiguous homophones in a Blue Archive / Yuuka desktop pet context
_DIRECT_HOTWORDS = [
    ("早濑邮箱", "早濑优香"),
    ("早赖邮箱", "早濑优香"),
    ("早赖优香", "早濑优香"),
    ("早濑油箱", "早濑优香"),
    ("早瀬邮箱", "早濑优香"),
    ("油香", "优香"),
    ("幽香", "优香"),
    ("幼香", "优香"),
    ("游香", "优香"),
    ("尤香", "优香"),
    ("犹香", "优香"),
    ("悠香", "优香"),
    ("忧香", "优香"),
    ("有香", "优香"),
    ("又香", "优香"),
    ("右香", "优香"),
    ("优箱", "优香"),
    ("由香", "优香"),
    ("阿洛娜", "阿罗娜"),
    ("基沃托丝", "基沃托斯"),
    ("千年学院", "千禧年学院"),
]

_EMAIL_CTX_RE = re.compile(
    r"(邮件|电子邮箱|QQ邮箱|qq邮箱|网易邮箱|企业邮箱|工作邮箱|垃圾邮件|收件箱|发件箱|"
    r"发到.{0,4}邮箱|发.{0,2}邮箱|查.{0,3}邮箱|看.{0,3}邮箱|收.{0,3}邮箱|"
    r"邮箱地址|邮箱账号|邮箱密码|邮箱验证|绑定邮箱|登录邮箱|注册邮箱)",
    re.IGNORECASE,
)
_FUEL_CTX_RE = re.compile(r"(加油|汽油|柴油|汽车|摩托车|漏油|满油|油箱盖)")


def postprocess_asr_text(text, extra_hotwords=None):
    """Fix high-frequency ASR homophones (e.g. '邮箱' -> '优香') while
    preserving genuine mentions of email or fuel tanks."""
    if not text:
        return ""
    out = text
    for wrong, right in _DIRECT_HOTWORDS:
        if wrong in out:
            out = out.replace(wrong, right)
    if "邮箱" in out and not _EMAIL_CTX_RE.search(out):
        out = out.replace("邮箱", "优香")
    if "油箱" in out and not _FUEL_CTX_RE.search(out):
        out = out.replace("油箱", "优香")
    if extra_hotwords:
        for wrong, right in extra_hotwords.items():
            if wrong and wrong in out:
                out = out.replace(wrong, right)
    return out


class LocalASR(object):
    def __init__(self, model_dir=None, num_threads=4):
        self.model_dir = model_dir or os.environ.get("YUUKA_ASR_DIR") or DEFAULT_MODEL_DIR
        self.num_threads = int(num_threads)
        self._recognizer = None
        self._lock = threading.Lock()
        self._load_error = None
        self._load_sec = None

    def model_ready(self):
        return (
            os.path.isfile(os.path.join(self.model_dir, "model.int8.onnx"))
            and os.path.isfile(os.path.join(self.model_dir, "tokens.txt"))
        )

    def status(self):
        return {
            "available": self.model_ready(),
            "loaded": self._recognizer is not None,
            "model_dir": self.model_dir,
            "load_sec": self._load_sec,
            "error": self._load_error,
        }

    def _ensure_loaded(self):
        if self._recognizer is not None:
            return self._recognizer
        with self._lock:
            if self._recognizer is not None:
                return self._recognizer
            if not self.model_ready():
                self._load_error = "SenseVoice-Small model files not found in " + self.model_dir
                raise FileNotFoundError(self._load_error)
            t0 = time.perf_counter()
            import sherpa_onnx
            self._recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=os.path.join(self.model_dir, "model.int8.onnx"),
                tokens=os.path.join(self.model_dir, "tokens.txt"),
                num_threads=self.num_threads,
                use_itn=True,
                debug=False,
                language="auto",
            )
            self._load_sec = round(time.perf_counter() - t0, 2)
            self._load_error = None
            return self._recognizer

    def transcribe_wav_bytes(self, wav_bytes):
        if not wav_bytes or len(wav_bytes) < 44:
            return {"ok": False, "error": "empty audio", "text": ""}
        t0 = time.perf_counter()
        try:
            rec = self._ensure_loaded()
            with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
                channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                sr = wf.getframerate()
                frames = wf.readframes(wf.getnframes())
            if sampwidth == 2:
                samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
            elif sampwidth == 4:
                samples = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
            else:
                return {"ok": False, "error": "unsupported sample width %d" % sampwidth, "text": ""}
            if channels > 1:
                samples = samples.reshape(-1, channels).mean(axis=1)
            if samples.size < int(sr * 0.15):
                return {"ok": True, "text": "", "elapsed_ms": 0}
            # Silence gate: avoid single-char hallucinations on dead-quiet clips
            rms = float(np.sqrt(np.mean(samples * samples)))
            if rms < 0.004:
                return {"ok": True, "text": "", "elapsed_ms": 0}
            stream = rec.create_stream()
            stream.accept_waveform(sr, samples)
            rec.decode_stream(stream)
            raw = (stream.result.text or "").strip()
            cleaned = _TAG_RE.sub("", raw).strip()
            text = postprocess_asr_text(cleaned, self._load_user_hotwords())
            ms = int((time.perf_counter() - t0) * 1000)
            return {
                "ok": True,
                "text": text,
                "raw_text": cleaned,
                "lang": getattr(stream.result, "lang", "") or "",
                "elapsed_ms": ms,
            }
        except Exception as exc:
            self._load_error = str(exc)
            return {"ok": False, "error": str(exc), "text": ""}

    def _load_user_hotwords(self):
        p = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "memory", "asr_hotwords.json",
        )
        if not os.path.isfile(p):
            return None
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except Exception:
            return None
