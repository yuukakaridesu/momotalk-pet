# -*- coding: utf-8 -*-
"""Yuuka Pet - Live Web Search (DeepSeek /v1/tools/search).

Gives Yuuka real-time knowledge (news, anime/game releases, weather, prices,
current events) when Sensei asks about recent or external topics, without
adding latency to normal chit-chat.
"""
from __future__ import annotations

import collections
import json
import re
import time
import urllib.error
import urllib.request

from . import brain as brain_mod

_SEARCH_TRIGGERS = re.compile(
    r"(查一下|搜一下|帮我查|帮我搜|上网查|联网|"
    r"最新|今天|昨天|最近|今年|2025|2026|热搜|新闻|天气|股价|汇率|"
    r"什么时候出|哪天出|发售|公测|上线|更新了什么|新版本|新番|几月播|"
    r"多少钱|价格|评分|评价怎么样|攻略|怎么过|是谁|是什么游戏|什么动漫)",
    re.I,
)

# Skip web search for pure Blue Archive canon / self questions
_SKIP_SELF = re.compile(r"^(优香|你|老师|先生|诺亚|小雪|莉音|爱丽丝|早濑)", re.I)


class WebSearch(object):
    def __init__(self, enabled=True, count=4):
        self.enabled = bool(enabled)
        self.count = max(1, min(6, int(count)))
        self._times = collections.deque()
        self._cache = {}  # query -> (ts, formatted_block)

    def should_search(self, text):
        if not self.enabled:
            return False
        t = (text or "").strip()
        if len(t) < 4:
            return False
        if not _SEARCH_TRIGGERS.search(t):
            return False
        # Avoid searching when the user is just asking Yuuka about herself
        if _SKIP_SELF.search(t) and not re.search(r"查一下|搜一下|帮我查|最新|新闻|天气|发售|公测", t):
            return False
        return True

    def search(self, query):
        q = re.sub(r"^(优香|早濑优香)[，,、\s]*", "", (query or "").strip())
        q = re.sub(r"(帮我查一下|帮我搜一下|查一下|搜一下|上网查一下|请你)", "", q).strip()[:120]
        if not q:
            return ""
        now = time.time()
        cached = self._cache.get(q)
        if cached and (now - cached[0]) < 600:
            return cached[1]

        while self._times and (now - self._times[0]) > 600:
            self._times.popleft()
        if len(self._times) >= 8:
            return ""
        self._times.append(now)

        cfg = brain_mod._load_deepseek_cfg()
        if not cfg.get("api_key"):
            return ""
        url = cfg["api_base"].rstrip("/") + "/v1/tools/search"
        body = json.dumps({"query": q, "count": self.count}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + cfg["api_key"],
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except Exception:
            return ""

        results = data.get("results") or []
        if not results:
            return ""
        lines = ["【联网查到的最新资料】（已为你查好，请结合这些真实信息以优香的口吻自然回答，不要念网址）"]
        for i, item in enumerate(results[: self.count], 1):
            title = (item.get("title") or "").strip()
            summary = (item.get("summary") or item.get("snippet") or "").strip()[:180]
            if title or summary:
                lines.append("%d. %s：%s" % (i, title, summary))
        block = "\n".join(lines) if len(lines) > 1 else ""
        if block:
            if len(self._cache) > 50:
                self._cache.clear()
            self._cache[q] = (now, block)
        return block
