# -*- coding: utf-8 -*-
"""Yuuka Pet - Local Desktop Activity Awareness (Windows ctypes, 100% local).

Reads only the active foreground window title & process name locally via
user32/kernel32 so Yuuka knows what Sensei is working on (coding, browsing
Steam, watching Bilibili, gaming, writing notes) and can care naturally.
Nothing is uploaded unless Sensei talks or a proactive turn fires.
"""
from __future__ import annotations

import ctypes
import datetime
import json
import os
import re
import threading
import time

_IGNORE_TITLES = re.compile(
    r"^(|Yuuka Pet|早濑优香.*|Program Manager|Task Switching|Windows Default Lock Screen|Search)$",
    re.I,
)

_RULES = [
    ("shopping_game", "逛商城/买游戏", re.compile(r"Steam|Epic Games|淘宝|京东|拼多多|小黑盒|DLsite|购|商城", re.I)),
    ("coding", "写代码/开发", re.compile(r"Visual Studio Code|Cursor|PyCharm|IntelliJ|Antigravity|PowerShell|Windows Terminal|GitHub|cmd\.exe", re.I)),
    ("video", "看视频/追番", re.compile(r"哔哩哔哩|bilibili|YouTube|动画疯|巴哈姆特|爱奇艺|腾讯视频|番剧", re.I)),
    ("gaming", "玩游戏", re.compile(r"Blue Archive|蔚蓝档案|原神|绝区零|Zenless|鸣潮|蓝色星原|崩坏|星穹铁道|League of Legends|Valorant|WeGame", re.I)),
    ("writing", "写笔记/文档", re.compile(r"Obsidian|Notion|Word|Typora|WPS", re.I)),
    ("browsing", "上网冲浪", re.compile(r"Edge|Chrome|Firefox|浏览器", re.I)),
]


def _get_foreground_title():
    if os.name != "nt":
        return ""
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


class DesktopSense(object):
    def __init__(self, cfg_path=None):
        self.cfg_path = cfg_path
        self._lock = threading.Lock()
        self.enabled = True
        self.last_title = ""
        self.last_category = ""
        self.last_label = ""
        self.last_seen_ts = 0.0
        self._load()

    def _load(self):
        if not self.cfg_path or not os.path.isfile(self.cfg_path):
            return
        try:
            with open(self.cfg_path, "r", encoding="utf-8") as f:
                d = json.load(f)
            if "enabled" in d:
                self.enabled = bool(d["enabled"])
        except Exception:
            pass

    def _save_locked(self):
        if not self.cfg_path:
            return
        os.makedirs(os.path.dirname(self.cfg_path), exist_ok=True)
        try:
            with open(self.cfg_path, "w", encoding="utf-8") as f:
                json.dump({"enabled": self.enabled}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def set_enabled(self, flag):
        with self._lock:
            self.enabled = bool(flag)
            self._save_locked()
            return self.enabled

    def poll(self):
        """Sample foreground window title (ignores Yuuka's own windows)."""
        if not self.enabled:
            return None
        title = _get_foreground_title()
        if not title or _IGNORE_TITLES.match(title):
            return None
        cat, label = "other", "使用电脑"
        for c, lb, pat in _RULES:
            if pat.search(title):
                cat, label = c, lb
                break
        with self._lock:
            self.last_title = title[:80]
            self.last_category = cat
            self.last_label = label
            self.last_seen_ts = time.time()
        return {"title": self.last_title, "category": cat, "label": label}

    def snapshot(self):
        self.poll()
        with self._lock:
            return {
                "enabled": self.enabled,
                "title": self.last_title,
                "category": self.last_category,
                "label": self.last_label,
                "seen_at": int(self.last_seen_ts) if self.last_seen_ts else 0,
            }

    def prompt_block(self):
        if not self.enabled:
            return ""
        self.poll()
        with self._lock:
            if not self.last_title or (time.time() - self.last_seen_ts) > 600:
                return ""
            return (
                "【桌面感知】先生刚才正在「%s」（窗口：%s）。"
                "仅当话题自然相关时才轻轻带一句，不要像监控一样刻意汇报窗口名。"
                % (self.last_label, self.last_title[:45])
            )

    def proactive_context(self):
        """Return a tailored activity hint for proactive greetings."""
        if not self.enabled:
            return ""
        self.poll()
        with self._lock:
            if not self.last_title or (time.time() - self.last_seen_ts) > 600:
                return ""
            hour = datetime.datetime.now().hour
            if self.last_category == "shopping_game":
                return "先生正在逛商城/Steam（%s），用会计的直觉温和吐槽一下别冲动消费、注意预算" % self.last_title[:30]
            if self.last_category == "coding" and (hour >= 23 or hour < 5):
                return "都这么晚了先生还在写代码（%s），关心他早点休息别熬坏身体" % self.last_title[:30]
            if self.last_category == "coding":
                return "先生一直在认真写代码（%s），提醒他喝口水稍微活动一下眼睛" % self.last_title[:30]
            if self.last_category == "video":
                return "先生正在看视频/追番（%s），好奇问一句在看什么有趣的内容" % self.last_title[:30]
            if self.last_category == "gaming":
                return "先生正在玩游戏（%s），顺口叮嘱玩归玩别忘了工作和休息，更别乱氪金" % self.last_title[:30]
            return ""
