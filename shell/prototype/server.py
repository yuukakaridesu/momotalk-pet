# -*- coding: utf-8 -*-
"""Yuuka Pet - minimal prototype server.

This is the M2-first slice the user asked for: get something that RUNS.

    start -> Yuuka is visible -> you type -> she speaks -> Chinese subtitle
    appears in a speech bubble over her head.

Deliberately NOT in this prototype (deferred on purpose, per the user):
  * animation / lip-sync / blinking   (the model just stands there)
  * memory, RAG, persona injection beyond L0
  * click-through, dragging polish, console
  * ASR (typing only)

Architecture, and why it is split this way:

    Python server  - owns the brain (llama-server), TTS worker, contract and
                     checks. Serves the renderer over http://127.0.0.1 so the
                     page and the API share an origin (no CORS, no file://
                     quirks) and so the same page can be opened in an ordinary
                     browser for debugging before Electron is involved.
    Electron shell - a transparent, frameless, always-on-top window that just
                     loads that URL. No application logic lives in the shell,
                     which is what makes the renderer testable on its own.

Every user-facing string is built from codepoints so this file survives being
launched by Windows PowerShell 5.1 (ANSI codepage).

ASCII-only source.
"""

import argparse
import io
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_HERE = os.path.dirname(os.path.abspath(__file__))
# shell/prototype -> shell -> repo root. Two dirname calls give `shell`, so the
# core package (which lives at <repo>/core) needs a third.
_REPO = os.path.dirname(os.path.dirname(_HERE))
_CORE = os.path.join(_REPO, "core")
if _CORE not in sys.path:
    sys.path.insert(0, _CORE)

from yuuka import config              # noqa: E402
from yuuka.asr import LocalASR        # noqa: E402
from yuuka.desktop_sense import DesktopSense  # noqa: E402
from yuuka.engine import Engine       # noqa: E402
from yuuka.memory import MemoryStore  # noqa: E402
from yuuka.mood import Mood           # noqa: E402
from yuuka.proactive import ProactiveScheduler  # noqa: E402
from yuuka.secretary import YuukaSecretary  # noqa: E402
from yuuka.websearch import WebSearch  # noqa: E402

WEB_ROOT = os.path.join(_HERE, "web")

# ------------------------------------------------------------------ the engine
_engine = None
_engine_lock = threading.Lock()
_turn_queue = queue.Queue()
_memory = MemoryStore(config.MEMORY_DB)
_mood = Mood(config.MOOD_JSON)
_proactive = ProactiveScheduler(config.PROACTIVE_JSON)
_web_search = WebSearch(enabled=True, count=4)
_desktop_sense = DesktopSense(os.path.join(config.MEMORY_DIR, "sense.json"))
_asr = LocalASR()
_secretary = YuukaSecretary(os.path.join(config.MEMORY_DIR, "secretary.db"))
_PREFS_PATH = os.path.join(config.MEMORY_DIR, "ui_prefs.json")

def _load_saved_outfit():
    try:
        with open(_PREFS_PATH, "r", encoding="utf-8") as f:
            k = str(json.load(f).get("outfit") or "original").strip().lower()
            if k in ("original", "pajama", "sportswear"):
                return k
    except Exception:
        pass
    return "original"

def _save_outfit(key):
    try:
        os.makedirs(os.path.dirname(_PREFS_PATH), exist_ok=True)
        with open(_PREFS_PATH, "w", encoding="utf-8") as f:
            json.dump({"outfit": key}, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


_AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
_AUTOSTART_NAME = "YuukaPet"
_LAUNCHER_EXE = os.path.join(config.REPO, "YuukaPet.exe")


def _get_autostart():
    if os.name != "nt":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_REG_PATH, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, _AUTOSTART_NAME)
            return bool(val and os.path.normcase(_LAUNCHER_EXE) in os.path.normcase(str(val)))
    except Exception:
        return False


def _set_autostart(enabled):
    if os.name != "nt":
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _AUTOSTART_REG_PATH, 0, winreg.KEY_SET_VALUE) as k:
        if enabled:
            winreg.SetValueEx(k, _AUTOSTART_NAME, 0, winreg.REG_SZ, '"%s"' % _LAUNCHER_EXE)
        else:
            try:
                winreg.DeleteValue(k, _AUTOSTART_NAME)
            except FileNotFoundError:
                pass
    return _get_autostart()

_state = {
    "ready": False,
    "tts_ready": False,
    "tts_loading": False,
    "busy": False,
    "load": {},
    "last_error": None,
    "turns": 0,
    "model": config.DEFAULT_BRAIN,
    "use_tts": True,
    "weights": config.DEFAULT_TTS_WEIGHTS,
    "outfit": _load_saved_outfit(),
    "history": [],
}

OUTFITS = {
    "original": os.path.join(config.DATA_DIR, "avatar", "Yuuka.glb"),
    "pajama": os.path.join(config.DATA_DIR, "avatar", "Yuuka__Pajama_.glb"),
    "sportswear": os.path.join(config.DATA_DIR, "avatar", "Yuuka__Sportswear_.glb"),
}


def boot(model_key, use_tts, weights):
    """Bring the brain up IMMEDIATELY (~0.01s for cloud), then warm up TTS in
    the background so the user can chat within 1 second instead of waiting 27s.
    """
    global _engine
    with _engine_lock:
        _state["ready"] = False
        _state["tts_ready"] = False
        _state["tts_loading"] = False
        _state["last_error"] = None
        _state["model"] = model_key
        _state["use_tts"] = bool(use_tts)
        _state["weights"] = weights
        old = _engine
        _engine = None
        if old is not None:
            try:
                old.stop()
            except Exception:
                pass
        try:
            # Start brain ONLY first (fast!)
            eng = Engine(model_key=model_key, use_tts=False, weights=weights,
                         max_sentences=config.MAX_SENTENCES,
                         memory=_memory, mood=_mood,
                         web_search=_web_search, desktop_sense=_desktop_sense,
                         secretary=_secretary)
            loads = eng.start()
            _engine = eng
            _state["load"] = dict(loads)
            _state["ready"] = True
            print("[server] brain ready (%s): %s" % (model_key, loads), flush=True)
            if _asr.model_ready() and not _asr.status()["loaded"]:
                threading.Thread(target=_asr._ensure_loaded, daemon=True).start()
        except Exception as exc:
            _state["last_error"] = "%s: %s" % (type(exc).__name__, exc)
            print("[server] BOOT FAILED: %s" % _state["last_error"], flush=True)
            traceback.print_exc()
            return

    if use_tts:
        _state["tts_loading"] = True
        def _warm_tts():
            try:
                from yuuka import tts as tts_mod
                t0 = time.time()
                tts_inst = tts_mod.TTSEngine(weights=weights)
                tts_sec = tts_inst.start()
                tts_wall = time.time() - t0
                # Attach only if this engine is still the active one
                if _engine is eng and _state["use_tts"] and _state["weights"] == weights:
                    eng.tts = tts_inst
                    eng.use_tts = True
                    _state["load"]["tts"] = tts_sec
                    _state["load"]["tts_wall"] = round(tts_wall, 2)
                    _state["tts_ready"] = True
                    print("[server] TTS ready (%s): load=%.2fs wall=%.2fs"
                          % (weights, tts_sec, tts_wall), flush=True)
                else:
                    tts_inst.stop()
            except Exception as exc:
                print("[server] TTS warm-up failed: %s" % exc, flush=True)
                _state["load"]["tts_error"] = str(exc)
            finally:
                _state["tts_loading"] = False
        threading.Thread(target=_warm_tts, daemon=True).start()


def _run_proactive_once():
    """Generate one proactive greeting + TTS and enqueue it for the pet UI."""
    if not _state["ready"] or _state["busy"] or _engine is None:
        return False
    _state["busy"] = True
    try:
        ctx_hint = _desktop_sense.proactive_context()
        last_ts = _memory.last_activity_ts()
        idle_min = int((time.time() - last_ts) / 60.0) if last_ts > 0 else None
        prompt = ProactiveScheduler.build_prompt_trigger(
            idle_minutes=idle_min,
            desktop_hint=ctx_hint or "",
        )
        lines, audios = [], {}
        for ev in _engine.ask_stream(prompt, is_proactive=True):
            if ev.get("type") == "lines":
                lines = ev.get("lines") or []
            elif ev.get("type") == "audio":
                audios[int(ev.get("index") or 1)] = ev.get("url")
        if lines:
            items = []
            for i, ln in enumerate(lines, 1):
                items.append({**ln, "audio": audios.get(i)})
            _proactive.enqueue({"ts": int(time.time()), "lines": items})
            return True
    except Exception as exc:
        print("[proactive] error: %s" % exc, flush=True)
    finally:
        _state["busy"] = False
    return False


def _run_timer_reminder(timer):
    """Fire a spoken Yuuka reminder when a Pomodoro or timed reminder expires."""
    if not _state["ready"] or _engine is None:
        return False
    # Wait briefly if busy so we don't drop a user-requested reminder
    for _ in range(30):
        if not _state["busy"]:
            break
        time.sleep(0.5)
    if _state["busy"]:
        return False
    _state["busy"] = True
    try:
        mins = max(1, int(round(timer.get("duration_sec", 60) / 60.0)))
        if timer.get("kind") == "pomodoro":
            prompt = (
                "（系统提示：先生设定的 %d 分钟番茄钟「%s」刚刚结束了！"
                "请立刻以优香的口吻温柔又带点督促地提醒先生起身休息、喝水放松，不要提「系统提示」，保持 1 句简短自然的日语+中文。）"
                % (mins, timer.get("label") or "番茄钟")
            )
        else:
            prompt = (
                "（系统提示：先生设定的定时提醒「%s」（%d 分钟）到时间了！"
                "请立刻以优香作为研讨会秘书的口吻清晰提醒先生这件事，不要提「系统提示」，保持 1 句简短自然的日语+中文。）"
                % (timer.get("label") or "定时提醒", mins)
            )
        lines, audios = [], {}
        for ev in _engine.ask_stream(prompt, is_proactive=True):
            if ev.get("type") == "lines":
                lines = ev.get("lines") or []
            elif ev.get("type") == "audio":
                audios[int(ev.get("index") or 1)] = ev.get("url")
        if lines:
            items = [{**ln, "audio": audios.get(i)} for i, ln in enumerate(lines, 1)]
            _proactive.enqueue({"ts": int(time.time()), "lines": items})
            return True
    except Exception as exc:
        print("[secretary] timer reminder error: %s" % exc, flush=True)
    finally:
        _state["busy"] = False
    return False


def proactive_loop():
    ticks = 0
    while True:
        time.sleep(5)
        ticks += 1
        try:
            # Check due Pomodoro / timed reminders every 5s
            for t in _secretary.pop_due_timers():
                threading.Thread(target=_run_timer_reminder, args=(t,), daemon=True).start()
            if ticks % 2 == 0:
                _desktop_sense.poll()
            if ticks % 12 == 0 and _state["ready"] and not _state["busy"] and _engine is not None:
                if _proactive.should_trigger(_memory.last_activity_ts()):
                    _run_proactive_once()
        except Exception:
            pass


def _available_models():
    out = []
    for k, path in config.BRAIN_MODELS.items():
        is_cloud = str(path).startswith("cloud:")
        out.append({
            "key": k,
            "kind": "cloud" if is_cloud else "local",
            "available": True if is_cloud else os.path.isfile(path),
        })
    return out


def worker():
    """Serialise turns. One at a time keeps latency predictable and the TTS
    worker is single-threaded anyway."""
    while True:
        item = _turn_queue.get()
        if item is None:
            return
        text, box = item
        try:
            res = _engine.ask(text, speak=True)
            box["result"] = res
        except Exception as exc:
            box["error"] = "%s: %s" % (type(exc).__name__, exc)
            box["trace"] = traceback.format_exc()[-800:]
        finally:
            box["done"] = True
            _state["busy"] = False
            _state["turns"] += 1


# ------------------------------------------------------------------- handlers
class Handler(BaseHTTPRequestHandler):
    server_version = "YuukaPet/0.1"

    def log_message(self, fmt, *a):
        # keep the console readable; we log our own events
        if os.environ.get("YUUKA_HTTP_LOG"):
            BaseHTTPRequestHandler.log_message(self, fmt, *a)

    # ---------------------------------------------------------------- helpers
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError):
            pass

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        raw = self.rfile.read(n)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def _serve_file(self, relpath, ctype):
        # stay inside WEB_ROOT
        target = os.path.abspath(os.path.join(WEB_ROOT, relpath.lstrip("/\\")))
        if not target.startswith(WEB_ROOT) or not os.path.isfile(target):
            self._json({"error": "not found", "path": relpath}, 404)
            return
        with open(target, "rb") as f:
            data = f.read()
        self._send(200, data, ctype)

    # ------------------------------------------------------------------- GET
    def do_GET(self):
        path = self.path.split("?", 1)[0]

        if path in ("/", "/index.html"):
            self._serve_file("index.html", "text/html; charset=utf-8")
            return

        if path in ("/console", "/console/"):
            self._serve_file("console.html", "text/html; charset=utf-8")
            return

        if path == "/api/state":
            self._json({
                "service": "yuuka-pet",
                "ready": _state["ready"],
                "tts_ready": _state["tts_ready"],
                "tts_loading": _state["tts_loading"],
                "busy": _state["busy"],
                "turns": _state["turns"],
                "load": _state["load"],
                "error": _state["last_error"],
                "model": _state["model"],
                "available_models": _available_models(),
                "use_tts": _state["use_tts"],
                "weights": _state["weights"],
                "available_weights": sorted(config.TTS_WEIGHTS.keys()),
                "outfit": _state["outfit"],
                "available_outfits": [k for k, p in OUTFITS.items() if os.path.isfile(p)],
                "history": _memory.recent_turns(40),
                "mood": _mood.snapshot(),
                "proactive": _proactive.snapshot(),
                "profile": _memory.get_profile(),
                "memories": _memory.list_memories(limit=80),
                "web_search_enabled": _web_search.enabled,
                "desktop_sense": _desktop_sense.snapshot(),
                "autostart": _get_autostart(),
                "asr": _asr.status(),
                "secretary": _secretary.snapshot(),
            })
            return

        if path == "/api/proactive/poll":
            self._json({"item": _proactive.pop_pending()})
            return

        if path == "/api/health":
            self._json({
                "service": "yuuka-pet",
                "ready": _state["ready"],
                "tts_ready": _state["tts_ready"],
                "tts_loading": _state["tts_loading"],
                "busy": _state["busy"],
                "turns": _state["turns"],
                "load": _state["load"],
                "error": _state["last_error"],
                "queued": _turn_queue.qsize(),
                "outfit": _state["outfit"],
            })
            return

        if path.startswith("/api/model/"):
            key = path[len("/api/model/"):].replace(".glb", "").strip().lower()
            target = OUTFITS.get(key)
            if not target or not os.path.isfile(target):
                self._json({"error": "unknown outfit", "outfit": key}, 404)
                return
            with open(target, "rb") as f:
                data = f.read()
            self._send(200, data, "model/gltf-binary")
            return

        # audio files produced by the TTS worker; served straight from disk
        m = re.match(r"^/api/audio/([\w\-.]+\.wav)$", path)
        if m:
            name = m.group(1)
            target = os.path.join(config.TTS_OUT_DIR, name)
            if not os.path.isfile(target):
                self._json({"error": "no such audio", "name": name}, 404)
                return
            with open(target, "rb") as f:
                data = f.read()
            self._send(200, data, "audio/wav")
            return

        # static assets: /app/... -> web/...
        if path.startswith("/app/"):
            rel = path[len("/app/"):]
            ctype = "application/octet-stream"
            if rel.endswith(".js"):
                ctype = "text/javascript; charset=utf-8"
            elif rel.endswith(".css"):
                ctype = "text/css; charset=utf-8"
            elif rel.endswith(".glb"):
                ctype = "model/gltf-binary"
            elif rel.endswith(".png"):
                ctype = "image/png"
            elif rel.endswith(".json"):
                ctype = "application/json; charset=utf-8"
            self._serve_file(rel, ctype)
            return

        self._json({"error": "unknown route", "path": path}, 404)

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/chat/stream":
            self._chat_stream()
            return
        if path == "/api/switch":
            body = self._read_json()
            model = body.get("model", _state["model"])
            use_tts = bool(body.get("use_tts", _state["use_tts"]))
            weights = body.get("weights", _state["weights"])
            if model not in config.BRAIN_MODELS:
                self._json({"error": "unknown model: %s" % model}, 400)
                return
            if weights not in config.TTS_WEIGHTS:
                self._json({"error": "unknown weights: %s" % weights}, 400)
                return
            if _state["busy"]:
                self._json({"error": "engine busy"}, 409)
                return
            threading.Thread(target=boot, args=(model, use_tts, weights), daemon=True).start()
            self._json({"ok": True, "model": model, "use_tts": use_tts, "weights": weights})
            return
        if path == "/api/clear":
            body = self._read_json()
            if _engine is not None:
                _engine.clear_history()
            _state["history"].clear()
            if body.get("all"):
                _memory.clear_messages()
            self._json({"ok": True})
            return
        if path == "/api/memory/add":
            body = self._read_json()
            mid = _memory.add_observation(
                body.get("content", ""),
                kind=body.get("kind", "fact"),
                high_confidence=True,
                pinned=bool(body.get("pinned", False)),
            )
            self._json({"ok": bool(mid), "id": mid})
            return
        if path == "/api/memory/confirm":
            body = self._read_json()
            if body.get("id"):
                _memory.confirm_memory(body["id"])
            self._json({"ok": True})
            return
        if path == "/api/memory/pin":
            body = self._read_json()
            pinned = _memory.toggle_pin(body["id"]) if body.get("id") else False
            self._json({"ok": True, "pinned": pinned})
            return
        if path == "/api/memory/delete":
            body = self._read_json()
            if body.get("id"):
                _memory.delete_memory(body["id"])
            self._json({"ok": True})
            return
        if path == "/api/memory/recall":
            body = self._read_json()
            hits = _memory.recall(body.get("query", ""), limit=6)
            self._json({"hits": hits})
            return
        if path == "/api/profile/set":
            body = self._read_json()
            _memory.set_profile(body.get("key", ""), body.get("value", ""))
            self._json({"ok": True, "profile": _memory.get_profile()})
            return
        if path == "/api/mood/reset":
            _mood.reset()
            self._json({"ok": True, "mood": _mood.snapshot()})
            return
        if path == "/api/proactive/config":
            body = self._read_json()
            cfg = _proactive.update_config(body or {})
            self._json({"ok": True, "cfg": cfg})
            return
        if path == "/api/proactive/trigger":
            if not _state["ready"] or _state["busy"]:
                self._json({"ok": False, "error": "engine not ready or busy"}, 409)
                return
            threading.Thread(target=_run_proactive_once, daemon=True).start()
            self._json({"ok": True})
            return
        if path == "/api/outfit":
            body = self._read_json()
            key = str(body.get("outfit") or "original").strip().lower()
            if key not in OUTFITS or not os.path.isfile(OUTFITS[key]):
                self._json({"ok": False, "error": "unknown outfit"}, 400)
                return
            _state["outfit"] = key
            _save_outfit(key)
            self._json({"ok": True, "outfit": key})
            return
        if path == "/api/features":
            body = self._read_json()
            if "web_search" in body:
                _web_search.enabled = bool(body["web_search"])
            if "desktop_sense" in body:
                _desktop_sense.set_enabled(bool(body["desktop_sense"]))
            if "autostart" in body:
                try:
                    _set_autostart(bool(body["autostart"]))
                except Exception as exc:
                    self._json({"ok": False, "error": str(exc)}, 500)
                    return
            self._json({
                "ok": True,
                "web_search_enabled": _web_search.enabled,
                "desktop_sense": _desktop_sense.snapshot(),
                "autostart": _get_autostart(),
                "asr": _asr.status(),
                "secretary": _secretary.snapshot(),
            })
            return
        if path == "/api/asr":
            try:
                length = int(self.headers.get("Content-Length") or "0")
                if length <= 0 or length > 12 * 1024 * 1024:
                    self._json({"ok": False, "error": "invalid audio size"}, 400)
                    return
                wav_bytes = self.rfile.read(length)
                res = _asr.transcribe_wav_bytes(wav_bytes)
                self._json(res, 200 if res.get("ok") else 500)
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, 500)
            return
        if path == "/api/secretary/timer/add":
            body = self._read_json()
            try:
                t = _secretary.add_timer(
                    body.get("label", ""),
                    body.get("minutes", 25),
                    body.get("kind", "reminder"),
                )
                self._json({"ok": True, "timer": t, "secretary": _secretary.snapshot()})
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        if path == "/api/secretary/timer/cancel":
            body = self._read_json()
            if "id" in body:
                _secretary.cancel_timer(body["id"])
            self._json({"ok": True, "secretary": _secretary.snapshot()})
            return
        if path == "/api/secretary/budget":
            body = self._read_json()
            try:
                val = _secretary.set_budget(body.get("monthly_limit", 2000))
                self._json({"ok": True, "budget": val, "secretary": _secretary.snapshot()})
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        if path == "/api/secretary/expense/add":
            body = self._read_json()
            try:
                item = _secretary.add_expense(
                    body.get("amount"),
                    body.get("category", "日常"),
                    body.get("note", ""),
                )
                self._json({"ok": True, "item": item, "secretary": _secretary.snapshot()})
            except Exception as exc:
                self._json({"ok": False, "error": str(exc)}, 400)
            return
        if path == "/api/secretary/expense/delete":
            body = self._read_json()
            if "id" in body:
                _secretary.delete_expense(body["id"])
            self._json({"ok": True, "secretary": _secretary.snapshot()})
            return
        if path != "/api/chat":
            self._json({"error": "unknown route", "path": path}, 404)
            return

        body = self._read_json()
        text = (body.get("text") or "").strip()
        if not text:
            self._json({"error": "empty text"}, 400)
            return
        if not _state["ready"]:
            self._json({"error": "engine not ready",
                        "detail": _state["last_error"]}, 503)
            return

        if _state["busy"]:
            self._json({"error": "engine busy, please wait"}, 409)
            return

        _state["busy"] = True
        lines, audios, errors, meta, arith, retried = [], {}, [], {}, [], False
        try:
            for ev in _engine.ask_stream(text, is_proactive=False):
                et = ev.get("type")
                if et == "lines":
                    lines = ev.get("lines") or []
                    meta = ev.get("meta") or {}
                    arith = ev.get("arithmetic") or []
                elif et == "audio":
                    audios[int(ev.get("index") or 1)] = ev.get("url")
                elif et == "done":
                    errors = ev.get("errors") or []
                    retried = bool(ev.get("retried"))
            _state["turns"] += 1
        except Exception as exc:
            self._json({"error": "%s: %s" % (type(exc).__name__, exc)}, 500)
            return
        finally:
            _state["busy"] = False

        items = [
            {
                "ja": ln.get("ja", ""),
                "zh": ln.get("zh", ""),
                "emotion": ln.get("emotion", "neutral"),
                "motion": ln.get("motion", "idle"),
                "gaze": ln.get("gaze", "at_user"),
                "audio": audios.get(i),
                "notes": ln.get("notes") or [],
            }
            for i, ln in enumerate(lines, 1)
        ]
        # Forward to desktop 3D pet so Yuuka speaks + lip-syncs + shows bubble in sync!
        if items:
            _proactive.enqueue_display({"ts": int(time.time()), "lines": items})

        self._json({
            "user": text,
            "lines": items,
            "errors": errors,
            "retried": retried,
            "arithmetic": arith,
            "meta": meta,
        })

    # ------------------------------------------------------- streaming chat
    def _chat_stream(self):
        """NDJSON stream: one JSON object per line, flushed as it is produced.

        This is what makes the pet feel alive. The non-streaming endpoint has to
        synthesise and play EVERY sentence before it answers, so the window sat
        on "thinking" for 10-20 seconds. Here the subtitle goes out first, then
        each sentence's audio as soon as it has been rendered.
        """
        body = self._read_json()
        text = (body.get("text") or "").strip()
        if not text:
            self._json({"error": "empty text"}, 400)
            return
        if not _state["ready"]:
            self._json({"error": "engine not ready",
                        "detail": _state["last_error"]}, 503)
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        _state["busy"] = True

        def emit(obj):
            self.wfile.write((json.dumps(obj, ensure_ascii=False) + "\n")
                             .encode("utf-8"))
            self.wfile.flush()

        try:
            emit({"type": "start", "user": text})
            rec_lines = []
            for ev in _engine.ask_stream(text):
                if ev.get("type") == "lines":
                    rec_lines = ev.get("lines") or []
                emit(ev)
            if rec_lines:
                _state["history"].append({
                    "ts": int(time.time()),
                    "user": text,
                    "lines": rec_lines,
                })
                _state["history"] = _state["history"][-60:]
        except (BrokenPipeError, ConnectionAbortedError):
            pass
        except Exception as exc:
            try:
                emit({"type": "error",
                      "error": "%s: %s" % (type(exc).__name__, exc),
                      "trace": traceback.format_exc()[-600:]})
            except Exception:
                pass
        finally:
            _state["busy"] = False
            _state["turns"] += 1

    # ---------------------------------------------------------------- OPTIONS
    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Allow", "GET, POST, OPTIONS")
        self.end_headers()


def main():
    ap = argparse.ArgumentParser(prog="yuuka-server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18765)
    ap.add_argument("--model", default=config.DEFAULT_BRAIN,
                    choices=sorted(config.BRAIN_MODELS))
    ap.add_argument("--no-tts", action="store_true")
    ap.add_argument("--weights", default=config.DEFAULT_TTS_WEIGHTS,
                    choices=sorted(config.TTS_WEIGHTS))
    ap.add_argument("--preload", action="store_true",
                    help="load models BEFORE serving (blocks the port until ready). "
                         "Default is to serve immediately so the page can show "
                         "progress; a blocking start means connection-refused "
                         "for the whole warm-up, which reads as 'broken'.")
    ap.add_argument("--boot-timeout", type=int, default=300)
    args = ap.parse_args()

    print("=" * 68)
    print("Yuuka Pet prototype server")
    print("  web root : %s" % WEB_ROOT)
    print("  model    : %s" % args.model)
    print("  tts      : %s" % ("off" if args.no_tts else args.weights))
    print("  url      : http://%s:%d/" % (args.host, args.port))
    print("=" * 68, flush=True)

    boot_args = (args.model, not args.no_tts, args.weights)
    if args.preload:
        boot(*boot_args)
    else:
        # Listen FIRST, load in the background. The page polls /api/health and
        # shows warm-up progress instead of failing to connect.
        threading.Thread(target=boot, args=boot_args, daemon=True).start()

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=proactive_loop, daemon=True).start()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] shutting down", flush=True)
    finally:
        httpd.server_close()
        if _engine:
            _engine.stop()
        _turn_queue.put(None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
