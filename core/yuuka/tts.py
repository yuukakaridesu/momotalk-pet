# -*- coding: utf-8 -*-
"""Yuuka Pet - GPT-SoVITS v2 synthesis on CPU.

Why a resident subprocess instead of calling run_tts_cpu.py per sentence:
loading the four models (GPT, SoVITS, BERT, CNHuBERT) takes ~1.5 s, and a
desktop pet synthesises a sentence every turn. Paying that on every sentence
would dwarf the actual synthesis time. The worker loads once and then serves
requests until told to stop.

Transport is a polled job file rather than stdin/stdout pipes. That is a
deliberate choice: on Windows a pipe between a Node-parented process and a
Python grandchild is exactly the shape that hits the documented EPERM
boundary, and byte-count framing over a pipe is also the classic way to
deadlock a long-running worker. A file that the worker tails has neither
problem and is trivial to inspect when something goes wrong.

ASCII-only source.
"""

import json
import os
import re
import subprocess
import sys
import time

from . import config

_JA_WORD_MAP = [
    ("momotalk", "モモトーク"),
    ("deepseek", "ディープシーク"),
    ("windows", "ウィンドウズ"),
    ("github", "ギットハブ"),
    ("python", "パイソン"),
    ("docker", "ドッカー"),
    ("linux", "リナックス"),
    ("steam", "スチーム"),
    ("sensei", "先生"),
    ("wi-fi", "ワイファイ"),
    ("wifi", "ワイファイ"),
    ("bug", "バグ"),
    ("app", "アプリ"),
    ("vps", "ブイピーエス"),
    ("vpn", "ブイピーエヌ"),
    ("ssh", "エスエスエイチ"),
    ("api", "エーピーアイ"),
    ("url", "ユーアールエル"),
    ("pdf", "ピーディーエフ"),
    ("cpu", "シーピーユー"),
    ("gpu", "ジーピーユー"),
    ("llm", "エルエルエム"),
    ("rag", "ラグ"),
    ("tts", "ティーティーエス"),
    ("asr", "エーエスアール"),
    ("pc", "ピーシー"),
    ("ai", "エーアイ"),
    ("ok", "オーケー"),
    ("qq", "キューキュー"),
]

_JA_LETTER_MAP = {
    "A": "エー", "B": "ビー", "C": "シー", "D": "ディー", "E": "イー",
    "F": "エフ", "G": "ジー", "H": "エイチ", "I": "アイ", "J": "ジェー",
    "K": "ケー", "L": "エル", "M": "エム", "N": "エヌ", "O": "オー",
    "P": "ピー", "Q": "キュー", "R": "アール", "S": "エス", "T": "ティー",
    "U": "ユー", "V": "ブイ", "W": "ダブリュー", "X": "エックス",
    "Y": "ワイ", "Z": "ゼット",
}

_LATIN_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]*")


def sanitize_ja_for_tts(text):
    """Replace Latin letters/acronyms with Katakana so GPT-SoVITS stays on
    its pure Japanese G2P path and never trips over NLTK English data."""
    if not text:
        return ""

    def _repl(m):
        tok = m.group(0)
        low = tok.lower()
        for k, v in _JA_WORD_MAP:
            if low == k:
                return v
        out = []
        for ch in tok:
            up = ch.upper()
            if up in _JA_LETTER_MAP:
                out.append(_JA_LETTER_MAP[up])
            elif ch.isdigit():
                out.append(ch)
        return "".join(out)

    return _LATIN_TOKEN_RE.sub(_repl, text)

WORKER_SRC = r'''
# -*- coding: utf-8 -*-
"""Resident GPT-SoVITS CPU synthesis worker. Reads a job file, appends results."""
import json, os, sys, time, traceback

GSV = sys.argv[1]
JOBS = sys.argv[2]
RESULTS = sys.argv[3]
POLL = 0.25

os.chdir(GSV)
sys.path.insert(0, GSV)
sys.path.insert(0, os.path.join(GSV, "GPT_SoVITS"))

FFMPEG_SHARED = r"D:\dev\ffmpeg-shared\bin"
if os.path.isdir(FFMPEG_SHARED):
    os.environ["PATH"] = FFMPEG_SHARED + os.pathsep + os.environ.get("PATH", "")
    try:
        os.add_dll_directory(FFMPEG_SHARED)
    except Exception:
        pass
os.environ.setdefault("TQDM_DISABLE", "1")

import numpy as np
import soundfile as sf
from tools.portable_runtime import activate
activate(change_cwd=True)
from GPT_SoVITS.TTS_infer_pack.TTS import TTS, TTS_Config


def emit(rec):
    with open(RESULTS, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        f.flush()
        os.fsync(f.fileno())


def main():
    cfg = TTS_Config("GPT_SoVITS/configs/tts_infer.yaml")
    t0 = time.time()
    tts = TTS(cfg)
    emit({"id": "__ready__", "ok": True, "load_seconds": round(time.time() - t0, 2),
          "config": {k: cfg.configs.get(k) for k in
                     ("version", "device", "is_half", "t2s_weights_path",
                      "vits_weights_path")}})
    seen = set()
    while True:
        if not os.path.exists(JOBS):
            time.sleep(POLL)
            continue
        try:
            with open(JOBS, "r", encoding="utf-8") as f:
                lines = [l for l in f.read().splitlines() if l.strip()]
        except Exception:
            time.sleep(POLL)
            continue
        for line in lines:
            try:
                job = json.loads(line)
            except Exception:
                continue
            jid = job.get("id")
            if not jid or jid in seen:
                continue
            seen.add(jid)
            if job.get("cmd") == "quit":
                emit({"id": jid, "ok": True, "bye": True})
                return
            try:
                inputs = {
                    "text": job["text"],
                    "text_lang": job.get("text_lang", "ja"),
                    "ref_audio_path": job["ref_wav"],
                    "prompt_text": job["ref_text"],
                    "prompt_lang": job.get("prompt_lang", "ja"),
                    "top_k": job.get("top_k", 15), "top_p": job.get("top_p", 1),
                    "temperature": job.get("temperature", 1),
                    "text_split_method": job.get("text_split_method", "cut5"),
                    "batch_size": 1, "split_bucket": False,
                    "speed_factor": job.get("speed", 1.0),
                    "fragment_interval": job.get("fragment_interval", 0.3),
                    "parallel_infer": False,
                    "repetition_penalty": job.get("repetition_penalty", 1.35),
                    "streaming_mode": False, "return_fragment": False,
                }
                t1 = time.time()
                audio = None
                sr = None
                for chunk_sr, chunk in tts.run(inputs):
                    sr = chunk_sr
                    audio = chunk if audio is None else np.concatenate([audio, chunk])
                gen = time.time() - t1
                if audio is None:
                    raise RuntimeError("no audio produced")
                out = job["out"]
                os.makedirs(os.path.dirname(out), exist_ok=True)
                sf.write(out, audio, sr)
                secs = len(audio) / float(sr)
                emit({"id": jid, "ok": True, "out": out, "sr": int(sr),
                      "seconds": round(secs, 3), "gen_seconds": round(gen, 3),
                      "rtf": round(gen / secs, 3) if secs else None})
            except Exception as exc:
                emit({"id": jid, "ok": False, "error": "%s: %s" % (type(exc).__name__, exc),
                      "trace": traceback.format_exc()[-800:]})
        time.sleep(POLL)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        emit({"id": "__fatal__", "ok": False, "trace": traceback.format_exc()[-1200:]})
        raise
'''


class TTSError(RuntimeError):
    pass


class TTSEngine(object):
    """Spawns the resident worker and talks to it through job/result files."""

    def __init__(self, weights=config.DEFAULT_TTS_WEIGHTS,
                 ref_wav=config.TTS_REF_WAV, ref_txt=config.TTS_REF_TXT,
                 out_dir=config.TTS_OUT_DIR, work_dir=None, verbose=False):
        self.weights = weights
        self.ref_wav = ref_wav
        self.ref_txt = ref_txt
        self.out_dir = out_dir
        self.verbose = verbose
        self.work_dir = work_dir or os.path.join(config.BRAIN_DATA, "_tts")
        os.makedirs(self.work_dir, exist_ok=True)
        self.job_file = os.path.join(self.work_dir, "jobs.jsonl")
        self.result_file = os.path.join(self.work_dir, "_results.jsonl")
        self.worker_log = os.path.join(self.work_dir, "_worker.log")
        self.proc = None
        self._log = None
        self._counter = 0
        self._done = {}
        self.load_seconds = None
        self.last_meta = None
        for p in (self.job_file, self.result_file):
            if os.path.exists(p):
                os.remove(p)
        open(self.job_file, "w", encoding="utf-8").close()

    # ------------------------------------------------------------- lifecycle
    def start(self, timeout=300):
        if self.proc and self.proc.poll() is None:
            return self.load_seconds or 0.0
        if not os.path.exists(config.GSV_PYTHON):
            raise TTSError("venv python missing: %s" % config.GSV_PYTHON)
        os.makedirs(self.out_dir, exist_ok=True)
        src = os.path.join(self.work_dir, "tts_worker.py")
        with open(src, "w", encoding="utf-8") as f:
            f.write(WORKER_SRC)
        self._log = open(self.worker_log, "w", encoding="utf-8", errors="replace")
        self.proc = subprocess.Popen(
            [config.GSV_PYTHON, src, config.GSV_ROOT, self.job_file, self.result_file],
            stdout=self._log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        # wait for the __ready__ record
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise TTSError("TTS worker exited early (code %s); see %s"
                               % (self.proc.returncode, self.worker_log))
            for rec in self._read_results():
                if rec.get("id") == "__ready__":
                    self.load_seconds = rec.get("load_seconds") or (time.time() - t0)
                    if self.verbose:
                        print("[tts] ready in %.1fs  %s"
                              % (self.load_seconds, rec.get("config")))
                    return self.load_seconds
                if rec.get("id") == "__fatal__":
                    raise TTSError("TTS worker failed to start: %s" % rec.get("trace"))
            time.sleep(0.4)
        raise TTSError("TTS worker not ready after %ss; see %s" % (timeout, self.worker_log))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self._submit({"cmd": "quit"}, wait=False)
                self.proc.wait(timeout=20)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
        if self._log:
            try:
                self._log.close()
            except Exception:
                pass
            self._log = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False

    # ------------------------------------------------------------------ jobs
    def _read_results(self):
        out = []
        if not os.path.exists(self.result_file):
            return out
        try:
            with open(self.result_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            out.append(json.loads(line))
                        except Exception:
                            pass
        except Exception:
            pass
        return out

    def _submit(self, job, wait=True, timeout=300):
        self._counter += 1
        job["id"] = "j%05d" % self._counter
        with open(self.job_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(job, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        if not wait:
            return job["id"]
        t0 = time.time()
        while time.time() - t0 < timeout:
            for rec in self._read_results():
                if rec.get("id") == job["id"]:
                    if not rec.get("ok"):
                        raise TTSError("job failed: %s\n%s"
                                       % (rec.get("error"), rec.get("trace", "")))
                    return rec
                if rec.get("id") == "__fatal__":
                    raise TTSError("TTS worker died: %s" % rec.get("trace"))
            if self.proc.poll() is not None:
                raise TTSError("TTS worker exited during job; see %s" % self.worker_log)
            time.sleep(0.25)
        raise TTSError("job timed out after %ss" % timeout)

    def synthesize(self, text, out_path, tag=""):
        """Synthesize one Japanese sentence. Returns the result record."""
        if not os.path.exists(self.ref_wav):
            raise TTSError("reference wav missing: %s" % self.ref_wav)
        with open(self.ref_txt, "r", encoding="utf-8-sig") as f:
            ref_text = f.read().strip()
        if not ref_text:
            raise TTSError("reference transcript is empty: %s" % self.ref_txt)
        clean_text = sanitize_ja_for_tts(text)
        rec = self._submit({"text": clean_text, "out": out_path,
                            "ref_wav": self.ref_wav, "ref_text": ref_text})
        self.last_meta = rec
        return rec

    def synthesize_numbered(self, text, index):
        out = os.path.join(self.out_dir, "turn_%03d.wav" % index)
        return self.synthesize(text, out)
