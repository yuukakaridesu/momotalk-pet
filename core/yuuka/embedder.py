# -*- coding: utf-8 -*-
"""Local Chinese semantic embedder powered by BAAI/bge-small-zh-v1.5 (ONNX).

Zero VRAM usage, ~10ms CPU inference, 512-dim L2-normalized float32 vectors
stored directly in SQLite for permanent semantic RAG memory recall.
"""

import os
import threading
import time

import numpy as np

DEFAULT_EMBED_DIR = r"D:\dev\models\embed\bge-small-zh-v1.5"
BGE_QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："


class LocalEmbedder(object):
    def __init__(self, model_dir=None, num_threads=4):
        self.model_dir = model_dir or os.environ.get("YUUKA_EMBED_DIR") or DEFAULT_EMBED_DIR
        self.num_threads = int(num_threads)
        self._sess = None
        self._tok = None
        self._input_names = set()
        self._lock = threading.Lock()
        self._load_sec = None
        self._error = None

    def model_ready(self):
        return (
            os.path.isfile(os.path.join(self.model_dir, "model.onnx"))
            and os.path.isfile(os.path.join(self.model_dir, "tokenizer.json"))
        )

    def status(self):
        return {
            "available": self.model_ready(),
            "loaded": self._sess is not None,
            "model_dir": self.model_dir,
            "load_sec": self._load_sec,
            "error": self._error,
        }

    def _ensure_loaded(self):
        if self._sess is not None:
            return True
        with self._lock:
            if self._sess is not None:
                return True
            if not self.model_ready():
                self._error = "bge-small-zh-v1.5 ONNX not found in " + self.model_dir
                return False
            try:
                t0 = time.perf_counter()
                import onnxruntime as ort
                from tokenizers import Tokenizer

                tok = Tokenizer.from_file(os.path.join(self.model_dir, "tokenizer.json"))
                tok.enable_truncation(max_length=256)
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = self.num_threads
                opts.inter_op_num_threads = 1
                opts.log_severity_level = 3
                sess = ort.InferenceSession(
                    os.path.join(self.model_dir, "model.onnx"),
                    sess_options=opts,
                    providers=["CPUExecutionProvider"],
                )
                self._tok = tok
                self._sess = sess
                self._input_names = {i.name for i in sess.get_inputs()}
                self._load_sec = round(time.perf_counter() - t0, 2)
                self._error = None
                return True
            except Exception as exc:
                self._error = str(exc)
                return False

    def embed(self, text, is_query=False):
        s = (text or "").strip()
        if not s:
            return None
        if not self._ensure_loaded():
            return None
        if is_query:
            s = BGE_QUERY_PREFIX + s
        try:
            enc = self._tok.encode(s)
            ids = np.array([enc.ids], dtype=np.int64)
            mask = np.array([enc.attention_mask], dtype=np.int64)
            feeds = {"input_ids": ids, "attention_mask": mask}
            if "token_type_ids" in self._input_names:
                feeds["token_type_ids"] = np.zeros_like(ids, dtype=np.int64)
            out = self._sess.run(None, feeds)[0]
            # CLS token pooling (standard for BGE-v1.5)
            vec = out[0, 0].astype(np.float32)
            norm = float(np.linalg.norm(vec))
            if norm > 1e-9:
                vec = vec / norm
            return vec
        except Exception as exc:
            self._error = str(exc)
            return None

    @staticmethod
    def to_blob(vec):
        if vec is None:
            return None
        return np.asarray(vec, dtype=np.float32).tobytes()

    @staticmethod
    def from_blob(blob):
        if not blob:
            return None
        return np.frombuffer(blob, dtype=np.float32)
