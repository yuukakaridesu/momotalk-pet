# -*- coding: utf-8 -*-
"""Yuuka Pet - Proactive companion scheduler.

Adapted from dafish's opportunity-based proactive loop:
checks idle time, quiet hours, daily quota, and random chance; also supports
manual one-click trigger from the management console.
"""
from __future__ import annotations

import datetime
import json
import os
import random
import threading
import time

DEFAULT_CFG = {
    "enabled": True,
    "min_idle_minutes": 45,
    "check_seconds": 120,
    "chance": 0.35,
    "max_per_day": 4,
    "quiet_start": "23:30",
    "quiet_end": "08:30",
}


def _parse_hhmm(s):
    try:
        h, m = str(s).strip().split(":")
        return int(h) * 60 + int(m)
    except Exception:
        return 0


class ProactiveScheduler(object):
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self.cfg = dict(DEFAULT_CFG)
        self.state = {
            "today": "",
            "sent_today": 0,
            "last_sent_ts": 0.0,
            "miss_streak": 0,
            "pending": [],      # queued proactive payloads waiting for frontend poll
        }
        self._load()

    def _load(self):
        if not os.path.isfile(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data.get("cfg"), dict):
                self.cfg.update(data["cfg"])
            if isinstance(data.get("state"), dict):
                for k in ("today", "sent_today", "last_sent_ts", "miss_streak"):
                    if k in data["state"]:
                        self.state[k] = data["state"][k]
        except Exception:
            pass

    def _save_locked(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        try:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump({
                    "cfg": self.cfg,
                    "state": {k: self.state[k] for k in ("today", "sent_today", "last_sent_ts", "miss_streak")},
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _reset_day_if_needed_locked(self):
        today = datetime.date.today().isoformat()
        if self.state["today"] != today:
            self.state["today"] = today
            self.state["sent_today"] = 0
            self.state["miss_streak"] = 0

    def in_quiet_hours(self):
        now = datetime.datetime.now()
        cur = now.hour * 60 + now.minute
        start = _parse_hhmm(self.cfg.get("quiet_start", "23:30"))
        end = _parse_hhmm(self.cfg.get("quiet_end", "08:30"))
        if start <= end:
            return start <= cur < end
        return cur >= start or cur < end

    def update_config(self, patch):
        with self._lock:
            if "enabled" in patch:
                self.cfg["enabled"] = bool(patch["enabled"])
            if "min_idle_minutes" in patch:
                self.cfg["min_idle_minutes"] = max(5, min(360, int(patch["min_idle_minutes"])))
            if "max_per_day" in patch:
                self.cfg["max_per_day"] = max(0, min(20, int(patch["max_per_day"])))
            if "chance" in patch:
                self.cfg["chance"] = max(0.05, min(1.0, float(patch["chance"])))
            if "quiet_start" in patch:
                self.cfg["quiet_start"] = str(patch["quiet_start"])[:5]
            if "quiet_end" in patch:
                self.cfg["quiet_end"] = str(patch["quiet_end"])[:5]
            self._save_locked()
            return dict(self.cfg)

    def should_trigger(self, last_activity_ts):
        with self._lock:
            self._reset_day_if_needed_locked()
            if not self.cfg.get("enabled"):
                return False
            if self.in_quiet_hours():
                return False
            if self.state["sent_today"] >= int(self.cfg.get("max_per_day", 4)):
                return False
            now = time.time()
            min_idle = int(self.cfg.get("min_idle_minutes", 45)) * 60
            last_any = max(float(last_activity_ts or 0.0), float(self.state["last_sent_ts"] or 0.0))
            if last_any <= 0 or (now - last_any) < min_idle:
                return False
            prob = min(0.85, float(self.cfg.get("chance", 0.35)) + self.state["miss_streak"] * 0.10)
            if random.random() <= prob:
                self.state["miss_streak"] = 0
                return True
            self.state["miss_streak"] += 1
            self._save_locked()
            return False

    def enqueue(self, payload):
        with self._lock:
            self._reset_day_if_needed_locked()
            self.state["sent_today"] += 1
            self.state["last_sent_ts"] = time.time()
            self.state["pending"].append(payload)
            self.state["pending"] = self.state["pending"][-3:]
            self._save_locked()

    def enqueue_display(self, payload):
        """Queue a reply (e.g. from MomoTalk console) for desktop pet playback
        without counting against the daily proactive quota."""
        with self._lock:
            self.state["pending"].append(payload)
            self.state["pending"] = self.state["pending"][-3:]

    def pop_pending(self):
        with self._lock:
            if not self.state["pending"]:
                return None
            return self.state["pending"].pop(0)

    def snapshot(self):
        with self._lock:
            self._reset_day_if_needed_locked()
            return {
                "cfg": dict(self.cfg),
                "sent_today": self.state["sent_today"],
                "last_sent_ts": self.state["last_sent_ts"],
                "in_quiet_hours": self.in_quiet_hours(),
                "pending_count": len(self.state["pending"]),
            }

    @staticmethod
    def build_prompt_trigger(idle_minutes=None, desktop_hint=""):
        """Objective state-driven trigger (never forces a stale hardcoded topic)."""
        now = datetime.datetime.now()
        hhmm = now.strftime("%H:%M")
        hour = now.hour
        if 5 <= hour < 11:
            period = "上午"
        elif 11 <= hour < 14:
            period = "中午"
        elif 14 <= hour < 18:
            period = "下午"
        elif 18 <= hour < 23:
            period = "晚上"
        else:
            period = "深夜"

        idle_str = ("约 %d 分钟" % max(1, int(idle_minutes))) if idle_minutes else "一阵子"
        ctx_parts = ["现在是 %s（%s），先生已经 %s 没说话了" % (hhmm, period, idle_str)]
        if desktop_hint:
            ctx_parts.append(desktop_hint)

        return (
            "（系统状态：%s。"
            "请你先回顾上方【带时间戳的对话历史】和【你记得的关于先生与你们的事】，"
            "以早濑优香的身份自然地主动跟先生说 1 句简短的话。"
            "硬性要求：绝对不要重复你刚才已经问过、或先生已经回答过的话题"
            "（例如今天已经聊过吃什么/午饭，就不要再问吃饭；如果先生刚说了某件事，可以顺着关心后续、或自然聊点别的小事）。"
            "不要提及「系统状态」，保持 1 句自然日语+中文。）"
            % "；".join(ctx_parts)
        )
