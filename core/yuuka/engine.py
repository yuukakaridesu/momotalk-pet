# -*- coding: utf-8 -*-
"""Yuuka Pet - the M1 turn engine.

One turn:
    Chinese input
      -> assemble prompt (L0 persona + history)
      -> local Qwen3 via llama.cpp
      -> parse per-sentence {ja, zh, emotion, motion, gaze} JSONL
      -> synthesise each sentence with GPT-SoVITS on CPU
      -> play it and show the Chinese subtitle

Stage 1 and stage 2 are deliberately separable so the conversation can be
iterated on without paying for synthesis: `--no-tts` runs the whole text path
in about a second.

Playback uses the Windows MCI API through ctypes. That avoids pulling a Python
audio dependency into the toolchain for a feature that only needs "play this
wav, tell me when it ends", and it plays asynchronously so the next sentence
can be synthesised while the current one is still speaking.

ASCII-only source.
"""

import ctypes
import os
import time

from . import arithmetic
from . import brain as brain_mod
from . import checks
from . import context
from . import rerank
from . import config
from . import contract
from . import persona_bridge
from . import tts as tts_mod


# ------------------------------------------------------------------- playback
class MciPlayer(object):
    """Minimal asynchronous wav player on top of winmm's MCI.

    The subtlety that caused a real bug: MCI's `close` does NOT stop playback
    synchronously. Opening the next clip while the previous alias was still
    draining produced two voices at once - the "forbidden duet". Stopping and
    waiting for the old alias to actually report `stopped` before opening the
    new one is what makes playback strictly serial.

    Only ONE alias is ever open, and every error path closes it, so a failed
    clip can never leave a zombie handle behind.
    """

    ALIAS = "yuuka_play"

    def __init__(self, verbose=False):
        self._winmm = ctypes.WinDLL("winmm") if os.name == "nt" else None
        self.verbose = verbose
        self._open = False
        self._path = None
        self._play_errors = 0

    def _send(self, cmd):
        if not self._winmm:
            return 999
        return self._winmm.mciSendStringW(ctypes.c_wchar_p(cmd), None, 0, None)

    def _status(self, what):
        if not self._winmm or not self._open:
            return ""
        buf = ctypes.create_unicode_buffer(128)
        if self._winmm.mciSendStringW(
                ctypes.c_wchar_p("status %s %s" % (self.ALIAS, what)),
                buf, 127, None) != 0:
            return ""
        return buf.value.strip()

    def is_playing(self):
        return self._status("mode").lower() == "playing"

    def close(self):
        """Stop, then release, then WAIT for the alias to be gone."""
        if not self._winmm or not self._open:
            return
        self._send("stop %s" % self.ALIAS)
        # give MCI a moment to actually halt before releasing the device
        for _ in range(40):
            if self._status("mode").lower() != "playing":
                break
            time.sleep(0.025)
        self._send("close %s" % self.ALIAS)
        self._open = False
        self._path = None

    def play(self, path):
        """Play `path`, exclusively. Returns True if playback started."""
        if not self._winmm:
            return False
        # exclusive: never let a previous clip overlap the new one
        self.close()
        # MCI waveaudio needs the file; try typed open first, then plain
        if self._send('open "%s" type waveaudio alias %s' % (path, self.ALIAS)) != 0:
            if self._send('open "%s" alias %s' % (path, self.ALIAS)) != 0:
                self._play_errors += 1
                if self.verbose:
                    print("[audio] MCI could not open %s (error %d)"
                          % (os.path.basename(path), self._play_errors))
                return False
        self._open = True
        self._path = path
        if self._send("play %s from 0" % self.ALIAS) != 0:
            self.close()
            return False
        return True

    def wait(self, timeout=180):
        """Block until the current clip finishes (or the timeout expires)."""
        t0 = time.time()
        # small grace period so the mode has a chance to become 'playing'
        time.sleep(0.03)
        while self.is_playing():
            if time.time() - t0 > timeout:
                break
            time.sleep(0.03)
        # ensure the device is released before the next clip opens
        self.close()


# --------------------------------------------------------------------- timing
class TurnTiming(object):
    def __init__(self):
        self.t = {}
        self.t0 = time.time()

    def mark(self, name):
        self.t[name] = time.time() - self.t0
        return self.t[name]

    def summary(self):
        keys = ["llm_start", "llm_ttft", "llm_done", "parse_done",
                "tts_ready", "play_done"]
        return "  ".join("%s=%.2fs" % (k, self.t[k])
                         for k in keys if k in self.t)


class TurnResult(object):
    def __init__(self, user, lines, raw, report, meta, timings, audio, errors):
        self.user = user
        self.lines = lines
        self.raw = raw
        self.report = report
        self.meta = meta
        self.timings = timings
        self.audio = audio          # list of (line, wav_path)
        self.errors = errors
        self.checks = None          # checks.CheckResult
        self.arithmetic = []        # arithmetic hits detected in the user msg
        self.retried = False

    @property
    def ja(self):
        return " ".join(l.ja for l in self.lines)

    @property
    def zh(self):
        return " ".join(l.zh for l in self.lines)

    def to_dict(self):
        return {
            "user": self.user,
            "raw": self.raw,
            "lines": [l.as_dict() for l in self.lines],
            "report": {k: v for k, v in self.report.items() if k != "unparseable_json"},
            "meta": self.meta,
            "timings": self.timings.t,
            "audio": [os.path.basename(p) for _l, p in self.audio],
            "errors": self.errors,
            "retried": self.retried,
            "arithmetic": [{"phrase": h["phrase"], "value": h["display"]}
                           for h in self.arithmetic],
            "checks": ({"hard": self.checks.hard, "soft": self.checks.soft}
                       if self.checks else None),
        }


# --------------------------------------------------------------------- engine
class Engine(object):
    def __init__(self, model_key=config.DEFAULT_BRAIN, use_tts=True,
                 weights=config.DEFAULT_TTS_WEIGHTS, max_sentences=config.MAX_SENTENCES,
                 verbose=False, on_event=None, on_activity=None,
                 inject_first_reply=None, use_context=True,
                 rerank_n=3, always_sample=False, memory=None, mood=None,
                 web_search=None, desktop_sense=None, secretary=None):
        self.model_key = model_key
        self.use_tts = use_tts
        self.max_sentences = max_sentences
        self.verbose = verbose
        self.memory = memory
        self.mood = mood
        self.web_search = web_search
        self.desktop_sense = desktop_sense
        self.secretary = secretary
        # Fault injection for testing the verification/retry path. When set, the
        # FIRST generation of the FIRST turn returns this text instead of
        # calling the model, so the checks can be exercised against a known-bad
        # reply deterministically. Never set in normal use.
        self.inject_first_reply = inject_first_reply
        # Retrieved canon/memory context (see context.py). Switchable so the
        # same 15-turn script can be run with and without it.
        self.use_context = use_context
        # How many candidates to draw when the first violates an
        # invariant. 1 disables reranking.
        self.rerank_n = max(1, int(rerank_n))
        # Always draw a second candidate so the distribution-matching
        # scorer actually has a choice. Measured: with escalation only,
        # desu/masu stayed at ~31% of endings vs 10% in her real speech.
        # Costs roughly one extra generation (~1s).
        self.always_sample = bool(always_sample) and self.rerank_n > 1
        self.last_rerank = None
        self._ctx_cache = {}      # query -> block
        self._ctx_text = ""        # this turn context block, for echo check
        self._ctx_numbers = set()  # numbers from recalled facts
        # running histogram of sentence endings, so style selection can
        # pull toward her real distribution instead of the modal bucket
        self._bucket_counts = {}
        # every opener produced in this conversation, so a repetition
        # 20 lines back is still caught
        self._session_openers = {}
        self._recent_ja = []      # her last few sentences, for the
                                  # self-repetition check
        self._injected = False
        self.on_event = on_event or (lambda kind, payload: None)
        # on_activity is called with the number of characters of assistant
        # content received so far. The generation takes ~2 s and the TTS adds
        # seconds more, and without this the console shows nothing at all
        # during that window - which reads as "it froze".
        self.on_activity = on_activity or (lambda chars: None)
        self.system = persona_bridge.system_prompt()
        self.history = []            # [(user_with_time, assistant_raw)]
        if self.memory is not None:
            try:
                from .memory import format_time_anchor
                now_ts = time.time()
                for t in self.memory.recent_turns(10):
                    if t.get("user") and t.get("raw"):
                        t_lbl = format_time_anchor(t.get("ts"), now_ts)
                        u_txt = "[%s] %s" % (t_lbl, t["user"]) if t_lbl else t["user"]
                        self.history.append((u_txt, t["raw"]))
            except Exception:
                pass
        self.player = MciPlayer()
        self.brain = brain_mod.Brain(model_key, verbose=verbose)
        self.tts = tts_mod.TTSEngine(weights=weights, verbose=verbose) if use_tts else None
        self._turn_index = 0
        self.load_seconds = {}

    # ------------------------------------------------------------- lifecycle
    def start(self):
        t0 = time.time()
        self.load_seconds["brain"] = self.brain.start()
        self.load_seconds["brain_wall"] = time.time() - t0
        if self.tts:
            t0 = time.time()
            self.load_seconds["tts"] = self.tts.start()
            self.load_seconds["tts_wall"] = time.time() - t0
        return self.load_seconds

    def stop(self):
        try:
            self.player.close()
        except Exception:
            pass
        if self.tts:
            self.tts.stop()
        self.brain.stop()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False

    # ------------------------------------------------------------------ turn
    def ask(self, user_text, speak=True):
        tim = TurnTiming()
        errors = []
        # Defence in depth against a BOM or stray zero-width char riding in
        # from a text file; the model should never see one.
        user_text = user_text.lstrip("\ufeff\u200b").strip()
        self._turn_index += 1
        idx = self._turn_index
        self.on_event("turn_start", {"index": idx, "user": user_text})

        # 0) Local ground truth. Any arithmetic in the message is computed HERE,
        #    exactly, and handed to the model as a fact. A language model is a
        #    good writer and a bad calculator; Yuuka is defined as a calculator,
        #    so this division of labour is not a hack, it is the correct design.
        arith_hits = arithmetic.find_arithmetic(user_text)
        ground = arithmetic.build_note(arith_hits)
        system = self.system
        if ground:
            system = self.system + "\n\n" + ground
            self.on_event("grounding", {"note": ground})

        # 0b) Name quarantine, IN-BAND.
        #     Putting the reminder in the system prompt was not enough: asked
        #     "你觉得优香这个人怎么样？" the model still answered "私、優香って誰
        #     ですか？". A note appended to the USER TURN sits immediately next to
        #     the words being reasoned about, and a small model attends to that
        #     far more strongly than to a rule 5000 characters up.
        #     The original text is what goes into history, so the transcript
        #     stays clean.
        user_for_model = user_text
        name_note = checks.name_reminder(user_text)
        if name_note:
            user_for_model = user_text + "\n\n" + name_note

        # 0c) Retrieved context: her own canon facts, the people mentioned,
        #     past events, and real phrasing anchors. This is the layer that
        #     fixes invented birthdays, wrong genders and canned openers at
        #     the root instead of forbidding them in the prompt.
        ctx = self.context_block(user_text)
        self._ctx_text = ctx
        if ctx:
            system = system + "\n\n" + ctx
            self.on_event("context", {"chars": len(ctx)})
            self.on_event("grounding", {"note": name_note})

        raw, meta, lines, report, check = self._generate(
            system, user_text, arith_hits, user_for_model=user_for_model)

        # 2b) Best-of-N with reranking. Passing the invariant checks is NOT
        #     the same as being good: a measured failure had attempt 1 correct
        #     but repetitive, and attempt 2 "passing" while forgetting her own
        #     birthday. Choose by score (rerank.py), not by "did it pass".
        retried = False
        best_score = self._score(lines, user_text, check)
        n_extra = 0
        # Also escalate on style: if she reached for a bucket she already
        # overuses, one more candidate is drawn and the better-matching
        # one wins. Measured need: ね/ですます were 4x over-represented.
        _over, _ = rerank.overused(lines, self._bucket_counts)
        need_more = self.always_sample or (not check.ok) or _over
        while need_more and n_extra < max(0, self.rerank_n - 1):
            need_more = False
            n_extra += 1
            retried = True
            self.on_event("check_failed", {"hard": list(check.hard)})
            bad = [ln.ja for ln in lines][:2]
            fix = checks.correction_note(check, user_text, bad_lines=bad)
            r2, m2, l2, rep2, ch2 = self._generate(
                system + "\n\n" + fix, user_text, arith_hits,
                user_for_model=user_for_model + "\n\n" + fix)
            s2 = self._score(l2, user_text, ch2)
            # Lexicographic: FEWER invariant violations always wins; the score
            # only decides between equally clean candidates. A weighted sum let
            # a violating candidate win on style/engagement (measured on
            # self_ai), which is precisely the trade we must never make.
            if (len(ch2.hard), -s2) < (len(check.hard), -best_score):
                raw, meta, lines, report, check = r2, m2, l2, rep2, ch2
                best_score = s2

        # 2c) LAST RESORT: a check that can only detect is useless when the model
        #     repeats the mistake. Measured on a real turn: the wrong vocative
        #     came back twice, the retry gave up, and the broken line reached the
        #     user with an error message attached. Repair the text instead - the
        #     vocabulary here is mechanical, so substitution is safe.
        if not check.ok:
            repaired = []
            for ln in lines:
                before = ln.ja
                _new, changed = checks.repair_address(ln)
                if changed:
                    repaired.append("%s -> %s" % (before, ln.ja))
            if repaired:
                # re-run the checks against the repaired text
                check = checks.run_all(lines, user_text, raw,
                               recent_ja=self._recent_ja,
                               context_text=getattr(self, "_ctx_text", None),
                               session_openers=self._session_openers,
                               required_numbers=self._ctx_numbers)
                if check.ok:
                    self.on_event("check_repaired", {"note": "; ".join(repaired)})
                else:
                    errors.append("auto-repair did not satisfy: %s"
                                  % "; ".join(check.hard))

        # a sentence copied from the context says nothing of her own
        _dropped = self._drop_echoed(lines)
        if _dropped is not lines and len(_dropped) != len(lines):
            lines = _dropped
            self.on_event("echo_dropped", {"kept": len(lines)})
        if not check.ok:
            errors.append("checks: %s" % "; ".join(check.hard))
        for s in check.soft:
            self.on_event("check_note", {"note": s})

        tim.mark("parse_done")
        if report["unparseable_json"] or report["rejected"] or not lines:
            errors.append("contract: %d unparseable, %d rejected, %d lines"
                          % (len(report["unparseable_json"]), len(report["rejected"]),
                             len(lines)))
        self.on_event("parsed", {"lines": lines, "report": report})

        # 3) synthesise + play, sentence by sentence
        audio = []
        if self.tts and lines and speak:
            for i, ln in enumerate(lines, 1):
                wav = os.path.join(self.tts.out_dir, "turn%03d_s%d.wav" % (idx, i))
                try:
                    rec = self.tts.synthesize(ln.ja, wav)
                    audio.append((ln, rec["out"]))
                except tts_mod.TTSError as exc:
                    errors.append("tts sentence %d failed: %s" % (i, exc))
            tim.mark("tts_ready")
            if audio:
                # Strictly serial playback. The player's close() waits for the
                # previous clip to actually stop, so sentences cannot overlap.
                for ln, path in audio:
                    self.on_event("speak", {"line": ln, "wav": path})
                    if self.player.play(path):
                        self.player.wait()
                    else:
                        errors.append("playback failed for %s" % os.path.basename(path))
                tim.mark("play_done")

        # 4) remember this turn
        self.history.append((user_text, raw))
        self._recent_ja.extend([ln.ja for ln in lines])
        self._recent_ja = self._recent_ja[-8:]
        for ln in lines:
            b = rerank.ending_bucket(ln.ja)
            self._bucket_counts[b] = self._bucket_counts.get(b, 0) + 1
        for ln in lines:
            k = (ln.ja or "").strip()[:10]
            if k:
                self._session_openers[k] = self._session_openers.get(k, 0) + 1

        res = TurnResult(user_text, lines, raw, report, meta, tim, audio, errors)
        res.checks = check
        res.arithmetic = arith_hits
        res.retried = retried
        self.on_event("turn_end", res)
        return res

    # ---------------------------------------------------------------- streaming
    def ask_stream(self, user_text, is_proactive=False):
        """Same turn as ask(), but yields progress so a UI never looks frozen.

        Why this exists: ask() synthesises EVERY sentence and plays them all
        before returning, so a client that waits for the response shows nothing
        for 10-20 seconds. That is exactly what the first prototype felt like.

        Yields dicts:
            {"type": "lines",  "lines": [{ja,zh,...}, ...], "meta": {...}}
            {"type": "audio",  "index": i, "line": {...}, "url": "/api/audio/x"}
            {"type": "done",   "errors": [...], "timings": {...}}
        """
        tim = TurnTiming()
        errors = []
        user_text = user_text.lstrip("\ufeff\u200b").strip()
        self._turn_index += 1
        idx = self._turn_index
        self.on_event("turn_start", {"index": idx, "user": user_text})

        arith_hits = arithmetic.find_arithmetic(user_text)
        ground = arithmetic.build_note(arith_hits)
        system = self.system
        if self.mood is not None:
            m_block = self.mood.prompt_block()
            if m_block:
                system = system + "\n\n" + m_block
        if self.desktop_sense is not None and not is_proactive:
            d_block = self.desktop_sense.prompt_block()
            if d_block:
                system = system + "\n\n" + d_block
        if self.secretary is not None and not is_proactive:
            s_block = self.secretary.prompt_snippet()
            if s_block:
                system = system + "\n\n" + s_block
        if self.memory is not None:
            mem_block = self.memory.prompt_block(user_text)
            if mem_block:
                system = system + "\n\n" + mem_block
        if self.web_search is not None and not is_proactive and self.web_search.should_search(user_text):
            w_block = self.web_search.search(user_text)
            if w_block:
                system = system + "\n\n" + w_block
                self.on_event("web_search", {"chars": len(w_block)})
        if ground:
            system = system + "\n\n" + ground
        # In-band, for the same reason as ask(): see the comment there.
        user_for_model = user_text
        name_note = checks.name_reminder(user_text)
        if name_note:
            user_for_model = user_text + "\n\n" + name_note

        # 0c) Retrieved context: her own canon facts, the people mentioned,
        #     past events, and real phrasing anchors. This is the layer that
        #     fixes invented birthdays, wrong genders and canned openers at
        #     the root instead of forbidding them in the prompt.
        ctx = self.context_block(user_text)
        self._ctx_text = ctx
        if ctx:
            system = system + "\n\n" + ctx
            self.on_event("context", {"chars": len(ctx)})

        raw, meta, lines, report, check = self._generate(
            system, user_text, arith_hits, user_for_model=user_for_model)
        # Record the generation span here; _generate does not report sub-timings
        # and the client displays ttft, which should never read "n/a".
        tim.t["llm_start"] = 0.0
        tim.t["llm_ttft"] = meta.get("ttft") or 0.0
        tim.t["llm_done"] = (meta.get("ttft") or 0.0) + (meta.get("total") or 0.0)

        # Best-of-N with reranking (see the long note in ask()).
        best_score = self._score(lines, user_text, check)
        n_extra = 0
        # Also escalate on style: if she reached for a bucket she already
        # overuses, one more candidate is drawn and the better-matching
        # one wins. Measured need: ね/ですます were 4x over-represented.
        _over, _ = rerank.overused(lines, self._bucket_counts)
        need_more = self.always_sample or (not check.ok) or _over
        while need_more and n_extra < max(0, self.rerank_n - 1):
            need_more = False
            n_extra += 1
            bad = [ln.ja for ln in lines][:2]
            fix = checks.correction_note(check, user_text, bad_lines=bad)
            r2, m2, l2, rep2, ch2 = self._generate(
                system + "\n\n" + fix, user_text, arith_hits,
                user_for_model=user_for_model + "\n\n" + fix)
            s2 = self._score(l2, user_text, ch2)
            # Lexicographic: FEWER invariant violations always wins; the score
            # only decides between equally clean candidates. A weighted sum let
            # a violating candidate win on style/engagement (measured on
            # self_ai), which is precisely the trade we must never make.
            if (len(ch2.hard), -s2) < (len(check.hard), -best_score):
                raw, meta, lines, report, check = r2, m2, l2, rep2, ch2
                best_score = s2
        if not check.ok:
            for ln in lines:
                before = ln.ja
                _new, changed = checks.repair_address(ln)
                if changed:
                    self.on_event("check_repaired", {"note": "%s -> %s"
                                                     % (before, ln.ja)})
            check = checks.run_all(lines, user_text, raw,
                               recent_ja=self._recent_ja,
                               context_text=getattr(self, "_ctx_text", None),
                               session_openers=self._session_openers,
                               required_numbers=self._ctx_numbers)
        # a sentence copied from the context says nothing of her own
        _dropped = self._drop_echoed(lines)
        if _dropped is not lines and len(_dropped) != len(lines):
            lines = _dropped
            self.on_event("echo_dropped", {"kept": len(lines)})
        if not check.ok:
            errors.append("checks: %s" % "; ".join(check.hard))

        tim.mark("parse_done")
        if not lines:
            errors.append("contract: no lines parsed")

        # Tell the client what she is going to say IMMEDIATELY, before any
        # synthesis. The subtitle appears while the voice is still being made.
        yield {"type": "lines", "meta": meta, "timings": dict(tim.t),
               "lines": [{"ja": ln.ja, "zh": ln.zh, "emotion": ln.emotion,
                          "motion": ln.motion, "gaze": ln.gaze,
                          "notes": ln.notes} for ln in lines],
               "arithmetic": [{"phrase": h["phrase"], "value": h["display"]}
                              for h in arith_hits]}

        # Then synthesise one sentence at a time and hand each to the client.
        #
        # NOTE: no playback here on purpose. The CLIENT plays the audio, and it
        # runs on the same machine - playing on both sides would put two voices
        # on top of each other, which is the exact "forbidden duet" bug fixed in
        # R17. The streaming path is server-synthesise / client-play.
        audio = []
        if self.tts and lines:
            for i, ln in enumerate(lines, 1):
                wav = os.path.join(self.tts.out_dir, "turn%03d_s%d.wav" % (idx, i))
                try:
                    rec = self.tts.synthesize(ln.ja, wav)
                    audio.append((ln, rec["out"]))
                    yield {"type": "audio", "index": i, "ja": ln.ja,
                           "url": "/api/audio/" + os.path.basename(rec["out"]),
                           "seconds": rec.get("seconds")}
                except tts_mod.TTSError as exc:
                    errors.append("tts sentence %d failed: %s" % (i, exc))
            tim.mark("tts_ready")

        now_lbl = time.strftime("今天 %H:%M")
        hist_u = "[%s] %s" % (now_lbl, "（优香主动搭话）" if is_proactive else user_text)
        self.history.append((hist_u, raw))
        self.history = self.history[-14:]
        self._recent_ja.extend([ln.ja for ln in lines])
        self._recent_ja = self._recent_ja[-8:]
        for ln in lines:
            b = rerank.ending_bucket(ln.ja)
            self._bucket_counts[b] = self._bucket_counts.get(b, 0) + 1
        for ln in lines:
            k = (ln.ja or "").strip()[:10]
            if k:
                self._session_openers[k] = self._session_openers.get(k, 0) + 1
        if self.memory is not None and lines:
            label_u = "（主动搭话）" if is_proactive else user_text
            self.memory.add_turn(label_u, raw, lines)
            if not is_proactive:
                writes = [w for ln in lines for w in (getattr(ln, "memory_write", None) or [])]
                reply_zh = " ".join(ln.zh for ln in lines if ln.zh)
                self.memory.extract_turn_async(
                    self.brain, self.mood, user_text, reply_zh, line_writes=writes
                )
        if self.mood is not None and lines:
            self.mood.nudge_from_lines(lines, reason=("主动搭话" if is_proactive else "与先生对话"))
        yield {"type": "done", "errors": errors, "timings": dict(tim.t),
               "retried": True if not check.ok else bool(errors)}

    def _score(self, lines, user_text, check):
        """Rerank score for one candidate (see rerank.py)."""
        try:
            retr = context.get_retrieval()
            total, breakdown = rerank.score(
                lines, user_text, retrieval=retr,
                hard_problems=list(getattr(check, "hard", []) or []),
                recent_ja=self._recent_ja,
                output_counts=self._bucket_counts)
        except Exception as exc:
            self.on_event("rerank_error", {"error": str(exc)})
            return 0.0
        self.last_rerank = breakdown
        return total

    def _drop_echoed(self, lines):
        """Remove sentences copied verbatim from the context block.

        A parroted anchor is worse than a missing sentence: it sounds fluent and
        says nothing. Only applied when at least one other sentence remains.
        """
        if not self._ctx_text or len(lines) <= 1:
            return lines
        kept = [ln for ln in lines if (ln.ja or "").strip() not in self._ctx_text]
        return kept if kept else lines

    def context_block(self, user_text):
        """Retrieved canon + style anchors for this turn (cached per query)."""
        if not self.use_context:
            return ""
        if user_text in self._ctx_cache:
            return self._ctx_cache[user_text]
        try:
            meta = {}
            block = context.build(user_text, meta_out=meta)
            self._ctx_numbers = meta.get("numbers") or set()
        except Exception as exc:          # never break a turn over retrieval
            self.on_event("context_error", {"error": str(exc)})
            block = ""
        if len(self._ctx_cache) > 200:
            self._ctx_cache.clear()
        self._ctx_cache[user_text] = block
        return block

    def _generate(self, system, user_text, arith_hits, user_for_model=None):
        """One generation + parse + mechanical-check pass."""
        if self.inject_first_reply and not self._injected:
            self._injected = True
            raw = self.inject_first_reply
            meta = {"ttft": 0.0, "total": 0.0, "tokens": 0, "tps": 0.0,
                    "model": "injected"}
            self.on_activity(len(raw))
        else:
            prompt = brain_mod.build_prompt(
                system, self.history,
                user_for_model if user_for_model is not None else user_text)
            chunks, meta = [], {}
            nchars = 0
            for piece, m in self.brain.stream(prompt):
                if m is not None:
                    meta = m
                elif piece:
                    chunks.append(piece)
                    nchars += len(piece)
                    self.on_activity(nchars)
            raw = "".join(chunks)
        lines, report = contract.parse_reply(raw)
        if len(lines) > self.max_sentences:
            lines = lines[:self.max_sentences]
            report["notes"].append("trimmed to %d sentence(s)" % self.max_sentences)
        for ln in lines:
            for d in contract.check_drift(ln):
                ln.notes.append("DRIFT: %s" % d)
        check = checks.run_all(lines, user_text, raw,
                               recent_ja=self._recent_ja,
                               context_text=getattr(self, "_ctx_text", None),
                               session_openers=self._session_openers,
                               required_numbers=self._ctx_numbers)
        return raw, meta, lines, report, check

    def clear_history(self):
        self.history = []
        self._session_openers = {}
        self._bucket_counts = {}

