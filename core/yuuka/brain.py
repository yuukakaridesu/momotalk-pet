# -*- coding: utf-8 -*-
"""Yuuka Pet - local brain: llama.cpp llama-server + Qwen3.

Two things here are load-bearing and were both established by measurement in
docs/spike/S3-本地大脑实测报告.md:

1. RAW ChatML over /completion, not /v1/chat/completions with --jinja.
   The Qwen3 GGUF we use ships no `tokenizer.chat_template`, so a
   template-driven path has nothing to work with. Writing ChatML by hand is
   explicit and portable.

2. The empty think block. Qwen3 is a hybrid reasoning model; left alone it emits
   hundreds of reasoning tokens before answering, which destroys first-token
   latency. Pre-filling `<think>\\n\\n</think>\\n\\n` into the assistant prefix
   made the probe measure 0 reasoning characters on every turn.

ASCII-only source.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

from . import config

IM_START = "<|im_start|>"
IM_END = "<|im_end|>"
_CHATML_RE = re.compile(
    r"<\|im_start\|>(system|user|assistant)\n(.*?)<\|im_end\|>", re.S
)


class BrainError(RuntimeError):
    pass


def _load_dotenv():
    """Load key=value pairs from <REPO>/.env without overriding real env vars."""
    env_path = os.path.join(config.REPO, ".env")
    if not os.path.isfile(env_path):
        return
    try:
        with open(env_path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip('"').strip("'")
                if k and k not in os.environ:
                    os.environ[k] = v
    except Exception:
        pass


def _load_deepseek_cfg():
    """Resolve DeepSeek API settings from env vars, .env, or optional TOML."""
    _load_dotenv()
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    api_base = os.environ.get("DEEPSEEK_API_BASE", "").strip()
    model = os.environ.get("DEEPSEEK_MODEL", "").strip()
    thinking = os.environ.get("DEEPSEEK_THINKING", "").strip()

    toml_path = os.environ.get("YUUKA_CONFIG_TOML", "") or getattr(config, "DEEPSEEK_FALLBACK_TOML", "")
    if (not api_key or not api_base or not model) and toml_path and os.path.isfile(toml_path):
        try:
            import tomllib
            with open(toml_path, "rb") as f:
                data = tomllib.load(f)
            llm = data.get("llm") or {}
            api_key = api_key or str(llm.get("api_key") or "").strip()
            api_base = api_base or str(llm.get("api_base") or "").strip()
            model = model or str(llm.get("model") or "").strip()
            thinking = thinking or str(llm.get("thinking") or "").strip()
        except Exception:
            pass

    return {
        "api_key": api_key,
        "api_base": (api_base or "https://api.deepseek.com").rstrip("/"),
        "model": model or "deepseek-flash",
        "thinking": thinking or "disabled",
    }


def parse_chatml(prompt):
    """Convert raw ChatML prompt back into OpenAI-style messages list."""
    msgs = []
    for role, content in _CHATML_RE.findall(prompt):
        msgs.append({"role": role, "content": content})
    return msgs


def build_prompt(system, history, user, think=False):
    """Raw ChatML. `history` is a list of (user, assistant_text) pairs."""
    parts = ["<|im_start|>system\n%s%s\n" % (system, IM_END)]
    for u, a in history:
        parts.append("<|im_start|>user\n%s%s\n" % (u, IM_END))
        parts.append("<|im_start|>assistant\n%s%s\n" % (a, IM_END))
    parts.append("<|im_start|>user\n%s%s\n" % (user, IM_END))
    parts.append("<|im_start|>assistant\n")
    if not think:
        parts.append("<think>\n\n</think>\n\n")
    return "".join(parts)


class Brain(object):
    """Unified brain: cloud DeepSeek API or local llama-server (GGUF)."""

    def __init__(self, model_key=config.DEFAULT_BRAIN, log_path=None,
                 port=None, verbose=False):
        if model_key not in config.BRAIN_MODELS:
            raise BrainError("unknown brain model %r (have %s)"
                             % (model_key, list(config.BRAIN_MODELS)))
        self.model_key = model_key
        self.model_path = config.BRAIN_MODELS[model_key]
        self.is_cloud = str(self.model_path).startswith("cloud:")
        self.sampling = dict(config.BRAIN_SAMPLING[model_key])
        self.port = port or config.LLAMA_ARGS["port"]
        self.log_path = log_path or os.path.join(config.BRAIN_DATA, "_llama_server.log")
        self.verbose = verbose
        self.proc = None
        self._log = None
        self.load_seconds = None
        self._cloud = None

        if self.is_cloud:
            self._cloud = _load_deepseek_cfg()
            if not self._cloud["api_key"]:
                raise BrainError(
                    "DEEPSEEK_API_KEY not found in env or %s"
                    % getattr(config, "DEEPSEEK_FALLBACK_TOML", "config.toml")
                )
        else:
            if not os.path.exists(self.model_path):
                raise BrainError("model file missing: %s" % self.model_path)
            if not os.path.exists(config.LLAMA_SERVER):
                raise BrainError("llama-server missing: %s" % config.LLAMA_SERVER)

    # ------------------------------------------------------------- lifecycle
    def start(self, timeout=420):
        if self.is_cloud:
            self.load_seconds = 0.01
            return self.load_seconds
        if self.proc and self.proc.poll() is None:
            return self.load_seconds or 0.0
        os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
        env = dict(os.environ)
        env["PATH"] = config.LLAMA_DIR + os.pathsep + env.get("PATH", "")
        a = config.LLAMA_ARGS
        args = [config.LLAMA_SERVER, "-m", self.model_path,
                "--port", str(self.port), "--host", "127.0.0.1",
                "-c", str(a["ctx"]), "-ngl", str(a["ngl"]),
                "-b", str(a["batch"]), "-ub", str(a["ubatch"])]
        if a.get("flash_attn"):
            args += ["-fa", "on"]
        if a.get("device"):
            # Never let the loader fall back to the iGPU: measured 13x slower.
            args += ["--device", str(a["device"])]
        self._log = open(self.log_path, "w", encoding="utf-8", errors="replace")
        t0 = time.time()
        self.proc = subprocess.Popen(
            args, stdout=self._log, stderr=subprocess.STDOUT, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        url = "http://127.0.0.1:%d/health" % self.port
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise BrainError("llama-server exited early (code %s); see %s"
                                 % (self.proc.returncode, self.log_path))
            try:
                with urllib.request.urlopen(url, timeout=3) as r:
                    if r.status == 200:
                        self.load_seconds = time.time() - t0
                        return self.load_seconds
            except Exception:
                pass
            time.sleep(0.7)
        raise BrainError("llama-server not ready after %ss; see %s"
                         % (timeout, self.log_path))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=15)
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

    # -------------------------------------------------------------- generate
    def _stream_cloud(self, prompt, max_tokens=config.MAX_TOKENS):
        cfg = self._cloud
        messages = parse_chatml(prompt)
        if not messages:
            messages = [{"role": "user", "content": prompt}]
        payload = {
            "model": cfg["model"],
            "messages": messages,
            "max_tokens": max(max_tokens, 320),
            "temperature": self.sampling["temperature"],
            "top_p": self.sampling["top_p"],
            "stream": True,
        }
        if cfg.get("thinking") == "disabled":
            payload["thinking"] = {"type": "disabled"}

        url = cfg["api_base"] + "/chat/completions"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + cfg["api_key"],
                "Accept": "text/event-stream",
            },
        )
        t0 = time.time()
        ttft = None
        ntok = 0
        try:
            resp = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            # Fallback if endpoint rejects thinking field
            if "thinking" in detail and "thinking" in payload:
                payload.pop("thinking", None)
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": "Bearer " + cfg["api_key"],
                        "Accept": "text/event-stream",
                    },
                )
                try:
                    resp = urllib.request.urlopen(req, timeout=60)
                except Exception as exc2:
                    raise BrainError("DeepSeek API failed: %s" % exc2)
            else:
                raise BrainError("DeepSeek HTTP %s: %s" % (exc.code, detail))
        except urllib.error.URLError as exc:
            raise BrainError("DeepSeek network error: %s" % exc.reason)

        with resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                choices = obj.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content")
                if piece:
                    if ttft is None:
                        ttft = time.time() - t0
                    ntok += 1
                    yield piece, None
                if choices[0].get("finish_reason"):
                    break
        total = time.time() - t0
        yield None, {"ttft": ttft, "total": total, "tokens": ntok,
                     "tps": (ntok / total) if total > 0 else 0.0,
                     "model": cfg["model"]}

    def stream(self, prompt, max_tokens=config.MAX_TOKENS):
        """Yield (piece, meta). `meta` is None for text and a dict at the end.

        meta carries ttft / total / token count / tokens-per-second so the
        caller can log latency without re-timing the request.
        """
        if self.is_cloud:
            yield from self._stream_cloud(prompt, max_tokens=max_tokens)
            return
        payload = {
            "prompt": prompt,
            "max_tokens": max_tokens,
            "temperature": self.sampling["temperature"],
            "top_p": self.sampling["top_p"],
            "top_k": self.sampling["top_k"],
            "repeat_penalty": self.sampling["repeat_penalty"],
            "stream": True,
            "cache_prompt": True,
            "stop": [IM_END],
        }
        req = urllib.request.Request(
            "http://127.0.0.1:%d/completion" % self.port,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"})
        t0 = time.time()
        ttft = None
        ntok = 0
        try:
            resp = urllib.request.urlopen(req, timeout=900)
        except urllib.error.URLError as exc:
            raise BrainError("request to llama-server failed: %s" % exc)
        with resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except Exception:
                    continue
                piece = obj.get("content")
                if piece:
                    if ttft is None:
                        ttft = time.time() - t0
                    ntok += 1
                    yield piece, None
                if obj.get("stop"):
                    break
        total = time.time() - t0
        yield None, {"ttft": ttft, "total": total, "tokens": ntok,
                     "tps": (ntok / total) if total > 0 else 0.0,
                     "model": self.model_key}

    def complete(self, system, history, user, max_tokens=config.MAX_TOKENS,
                 think=False):
        """Non-streaming convenience wrapper. Returns (text, meta)."""
        prompt = build_prompt(system, history, user, think=think)
        chunks, meta = [], None
        for piece, m in self.stream(prompt, max_tokens=max_tokens):
            if m is not None:
                meta = m
            elif piece:
                chunks.append(piece)
        return "".join(chunks), (meta or {})
