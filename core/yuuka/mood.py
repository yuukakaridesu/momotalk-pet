# -*- coding: utf-8 -*-
"""Yuuka Pet - Mood state with exponential half-life decay.

Ported and refined from dafish/mood.py for Yuuka's personality.
Mood sits on 0-100 (baseline 70), decaying back to baseline with a 3h half-life;
individual emotions decay toward 0 with a 90m half-life.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
import time

EMOTIONS = ["开心", "踏实", "担心", "无奈", "害羞", "生气", "疲惫"]

_CONTRACT_TO_MOOD = {
    "happy": (2.5, {"开心": 4.0}),
    "embarrassed": (1.0, {"害羞": 5.0}),
    "worried": (-2.0, {"担心": 4.0}),
    "annoyed": (-3.0, {"无奈": 4.0, "生气": 3.0}),
    "stern": (-1.5, {"无奈": 3.0}),
    "surprised": (0.5, {}),
    "sleepy": (-1.0, {"疲惫": 4.0}),
    "neutral": (0.0, {}),
}


class Mood(object):
    def __init__(self, path, baseline=70.0):
        self.path = path
        self.baseline = float(baseline)
        self._lock = threading.Lock()
        self.state = {
            "mood": self.baseline,
            "emotions": {},
            "updated_at": time.time(),
            "reason": "",
            "reason_at": 0.0,
            "history": [],
        }
        self._load()

    def _load(self):
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.state["mood"] = float(data.get("mood", self.baseline))
            self.state["emotions"] = {
                k: float(v) for k, v in (data.get("emotions") or {}).items()
                if k in EMOTIONS
            }
            self.state["updated_at"] = float(data.get("updated_at") or time.time())
            self.state["reason"] = str(data.get("reason") or "")
            self.state["reason_at"] = float(data.get("reason_at") or 0.0)
            self.state["history"] = list(data.get("history") or [])[-40:]
        except Exception:
            pass

    def _save_locked(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _decay_locked(self):
        now = time.time()
        hours = max(0.0, (now - (self.state["updated_at"] or now)) / 3600.0)
        if hours <= 0:
            return
        factor = 0.5 ** (hours / 3.0)
        self.state["mood"] = self.baseline + (self.state["mood"] - self.baseline) * factor
        efactor = 0.5 ** (hours / 1.5)
        emos = self.state["emotions"]
        for k in list(emos.keys()):
            v = emos[k] * efactor
            if abs(v) < 0.5:
                emos.pop(k, None)
            else:
                emos[k] = round(v, 1)
        self.state["updated_at"] = now

    def apply(self, mood_delta=0.0, emotions=None, reason=""):
        with self._lock:
            self._decay_locked()
            changed = False
            if mood_delta:
                delta = max(-15.0, min(15.0, float(mood_delta)))
                self.state["mood"] = max(0.0, min(100.0, self.state["mood"] + delta))
                changed = True
            clean_emos = {}
            for k, d in (emotions or {}).items():
                if k not in EMOTIONS or not d:
                    continue
                dv = max(-15.0, min(15.0, float(d)))
                nv = round(max(0.0, min(30.0, self.state["emotions"].get(k, 0.0) + dv)), 1)
                if nv <= 0:
                    self.state["emotions"].pop(k, None)
                else:
                    self.state["emotions"][k] = nv
                clean_emos[k] = round(dv, 1)
                changed = True
            if changed:
                now = time.time()
                self.state["reason"] = (reason or "").strip()[:80]
                self.state["reason_at"] = now
                self.state["updated_at"] = now
                self.state["history"].append({
                    "ts": int(now),
                    "mood": round(self.state["mood"], 1),
                    "delta": round(float(mood_delta or 0.0), 1),
                    "emotions": clean_emos,
                    "reason": self.state["reason"],
                })
                self.state["history"] = self.state["history"][-40:]
                self._save_locked()
            return changed

    def nudge_from_lines(self, lines, reason=""):
        if not lines:
            return False
        total_delta = 0.0
        emos = {}
        for ln in lines:
            emo = getattr(ln, "emotion", None) or (ln.get("emotion") if isinstance(ln, dict) else "neutral")
            d, em = _CONTRACT_TO_MOOD.get(emo, (0.0, {}))
            total_delta += d
            for k, v in em.items():
                emos[k] = emos.get(k, 0.0) + v
        if not total_delta and not emos:
            return False
        return self.apply(total_delta / max(1, len(lines)), emos, reason=reason or "对话情绪波动")

    def reset(self):
        with self._lock:
            self.state["mood"] = self.baseline
            self.state["emotions"] = {}
            self.state["reason"] = ""
            self.state["reason_at"] = 0.0
            self.state["updated_at"] = time.time()
            self.state["history"] = []
            self._save_locked()

    def _label_locked(self):
        v = self.state["mood"]
        if v >= 82:
            return "很开心"
        if v >= 62:
            return "平稳不错"
        if v >= 42:
            return "略微严肃"
        if v >= 25:
            return "有点担心/低落"
        return "很不开心"

    def snapshot(self):
        with self._lock:
            self._decay_locked()
            return {
                "mood": round(self.state["mood"], 1),
                "baseline": self.baseline,
                "label": self._label_locked(),
                "emotions": dict(self.state["emotions"]),
                "reason": self.state["reason"],
                "reason_at": self.state["reason_at"],
                "history": list(self.state["history"][-30:]),
                "updated_at": self.state["updated_at"],
            }

    def prompt_block(self):
        with self._lock:
            self._decay_locked()
            self._save_locked()
            now = datetime.datetime.now()
            hour = now.hour
            if 5 <= hour < 11:
                period = "早上"
            elif 11 <= hour < 14:
                period = "中午"
            elif 14 <= hour < 18:
                period = "下午"
            elif 18 <= hour < 23:
                period = "晚上"
            else:
                period = "深夜"
            parts = [
                "【当前状态】现在是 %s（%s），你此刻心情%s（%.0f/100）。"
                % (now.strftime("%Y-%m-%d %H:%M"), period, self._label_locked(), self.state["mood"])
            ]
            if self.state["emotions"]:
                top = sorted(self.state["emotions"].items(), key=lambda kv: -abs(kv[1]))[:3]
                parts.append("情绪倾向：" + "、".join("%s%.0f" % (k, v) for k, v in top) + "。")
            if self.state["reason"] and time.time() - self.state["reason_at"] < 3600:
                parts.append("刚才因为：%s。" % self.state["reason"])
            parts.append("自然体现在语气里即可，不要直接报数字。")
            return "".join(parts)
