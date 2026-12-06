# -*- coding: utf-8 -*-
"""Yuuka Pet - 4-Layer Permanent Semantic RAG Memory (SQLite + BGE-small-zh ONNX).

Four-layer human-like memory architecture:
  L1 Working History  : recent turns with readable timestamps (handled in engine.py)
  L2 Recent Episodic  : all observations/events from the last 48h (always visible)
  L3 Permanent Profile: structured key-value facts + pinned + active promises
  L4 Permanent RAG    : ALL historical memories & shared episodes vectorized with
                        local BAAI/bge-small-zh-v1.5 (512-dim ONNX, 0 VRAM, ~10ms),
                        never forgotten after 48h — retrieved semantically forever.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sqlite3
import threading
import time

import numpy as np

from .embedder import LocalEmbedder

_EXTRACT_PROMPT = (
    "你是早濑优香的后台记忆整理器。请从下面这一轮对话中，只抽取关于「先生（用户）」的"
    "长期有效事实、偏好、近期事件/约定、值得珍藏的共同回忆（episode），以及情绪变化。\n"
    "严格只输出一个 JSON 对象，不要任何解释：\n"
    "{\n"
    '  "memories": [{"kind": "preference|fact|event|promise", "content": "简短中文一句", "high_confidence": false}],\n'
    '  "episode": "",\n'
    '  "profile": {"字段名": "值"},\n'
    '  "mood_delta": 0,\n'
    '  "emotions": {},\n'
    '  "mood_reason": ""\n'
    "}\n"
    "说明：\n"
    "- memories 若无值得记住的内容则输出 []；content 限 45 字内，用「先生…」开头。\n"
    "- episode：仅当这轮对话包含值得以后回味的共同经历/有趣互动/重要时刻时，用 1 句简短中文总结（如「和优香聊自制奶茶，优香被反问还嘴硬了一下」）；普通寒暄输出空字符串 \"\"。\n"
    "- high_confidence 仅在先生明确自我介绍/明确约定/明确表达长期偏好时为 true。\n"
    "- 保持统计严谨：单顿外卖、某一天吃的某道菜只是一次性事件（kind=event），"
    "绝不要推断成「先生喜欢吃XX」，也不要据此覆盖已有 profile 的饮食偏好；"
    "只有先生明确表态长期喜欢/讨厌/习惯，或多次反复出现，才更新 profile。\n"
    "- profile 可选键：称呼、所在地、作息、职业/在忙的事、饮食偏好、消费习惯；"
    "参考下方【已有档案】，仅在确需新增或合并补充时输出，无更新则输出 {}。\n"
    "- mood_delta 范围 -8 到 +8；emotions 键仅限：开心、踏实、担心、无奈、害羞、生气、疲惫。"
)


def _bigrams(text):
    clean = re.sub(r"[\s，。！？、,.!?;:：；\"'“”‘’()（）\[\]【】]+", "", (text or "").lower())
    if len(clean) < 2:
        return set(clean)
    return {clean[i:i + 2] for i in range(len(clean) - 1)}


def _similarity(a, b):
    ba, bb = _bigrams(a), _bigrams(b)
    if not ba or not bb:
        return 0.0
    return len(ba & bb) / float(len(ba | bb))


def _extract_json_obj(text):
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def format_time_anchor(ts, now_ts=None):
    """Human-readable relative time label so Yuuka has genuine time awareness."""
    if not ts:
        return ""
    now_dt = datetime.datetime.fromtimestamp(now_ts or time.time())
    dt = datetime.datetime.fromtimestamp(float(ts))
    day_diff = (now_dt.date() - dt.date()).days
    hm = dt.strftime("%H:%M")
    if day_diff == 0:
        return "今天 %s" % hm
    if day_diff == 1:
        return "昨天 %s" % hm
    if day_diff == 2:
        return "前天 %s" % hm
    if day_diff < 7:
        return "%d天前" % day_diff
    return dt.strftime("%Y-%m-%d")


class MemoryStore(object):
    def __init__(self, db_path, embedder=None):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self.embedder = embedder or LocalEmbedder()
        self._init_schema()
        # Non-blocking background vector backfill for existing rows
        threading.Thread(target=self.backfill_embeddings, daemon=True).start()

    def _init_schema(self):
        with self._lock:
            c = self._conn
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    role TEXT NOT NULL,
                    user_text TEXT DEFAULT '',
                    raw_reply TEXT DEFAULT '',
                    lines_json TEXT DEFAULT '[]'
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    kind TEXT NOT NULL DEFAULT 'fact',
                    content TEXT NOT NULL,
                    evidence_count INTEGER NOT NULL DEFAULT 1,
                    status TEXT NOT NULL DEFAULT 'pending',
                    pinned INTEGER NOT NULL DEFAULT 0,
                    tags TEXT DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    last_recalled_at REAL DEFAULT 0,
                    embedding BLOB DEFAULT NULL
                )
            """)
            # Migrate existing DBs that predate the embedding column
            cols = {r["name"] for r in c.execute("PRAGMA table_info(memories)").fetchall()}
            if "embedding" not in cols:
                c.execute("ALTER TABLE memories ADD COLUMN embedding BLOB DEFAULT NULL")

            c.execute("""
                CREATE TABLE IF NOT EXISTS episodes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date_str TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    embedding BLOB DEFAULT NULL
                )
            """)
            c.execute("""
                CREATE TABLE IF NOT EXISTS profile (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at REAL NOT NULL
                )
            """)
            c.commit()

    def backfill_embeddings(self):
        """Compute and persist BGE vectors for any memories/episodes missing them."""
        if not self.embedder or not self.embedder.model_ready():
            return 0
        count = 0
        try:
            with self._lock:
                m_rows = self._conn.execute(
                    "SELECT id, content FROM memories WHERE embedding IS NULL"
                ).fetchall()
                e_rows = self._conn.execute(
                    "SELECT id, summary FROM episodes WHERE embedding IS NULL"
                ).fetchall()
            for r in m_rows:
                vec = self.embedder.embed(r["content"], is_query=False)
                if vec is not None:
                    with self._lock:
                        self._conn.execute(
                            "UPDATE memories SET embedding=? WHERE id=?",
                            (LocalEmbedder.to_blob(vec), r["id"]),
                        )
                        self._conn.commit()
                    count += 1
            for r in e_rows:
                vec = self.embedder.embed(r["summary"], is_query=False)
                if vec is not None:
                    with self._lock:
                        self._conn.execute(
                            "UPDATE episodes SET embedding=? WHERE id=?",
                            (LocalEmbedder.to_blob(vec), r["id"]),
                        )
                        self._conn.commit()
                    count += 1
        except Exception:
            pass
        return count

    def rag_status(self):
        with self._lock:
            m_tot = self._conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
            m_vec = self._conn.execute("SELECT COUNT(*) FROM memories WHERE embedding IS NOT NULL").fetchone()[0]
            e_tot = self._conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
        return {
            "embedder": self.embedder.status() if self.embedder else {"available": False},
            "memories_total": m_tot,
            "memories_vectorized": m_vec,
            "episodes_total": e_tot,
        }

    def close(self):
        with self._lock:
            try:
                self._conn.close()
            except Exception:
                pass

    # ------------------------------------------------------------ messages
    def add_turn(self, user_text, raw_reply, lines):
        now = time.time()
        payload = [
            {
                "ja": getattr(l, "ja", l.get("ja", "") if isinstance(l, dict) else ""),
                "zh": getattr(l, "zh", l.get("zh", "") if isinstance(l, dict) else ""),
                "emotion": getattr(l, "emotion", l.get("emotion", "neutral") if isinstance(l, dict) else "neutral"),
                "motion": getattr(l, "motion", l.get("motion", "idle") if isinstance(l, dict) else "idle"),
                "gaze": getattr(l, "gaze", l.get("gaze", "at_user") if isinstance(l, dict) else "at_user"),
            }
            for l in (lines or [])
        ]
        with self._lock:
            self._conn.execute(
                "INSERT INTO messages (ts, role, user_text, raw_reply, lines_json) VALUES (?, 'turn', ?, ?, ?)",
                (now, user_text, raw_reply or "", json.dumps(payload, ensure_ascii=False)),
            )
            self._conn.commit()

    def recent_turns(self, limit=40):
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, ts, user_text, raw_reply, lines_json FROM messages ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        out = []
        for r in reversed(rows):
            try:
                lines = json.loads(r["lines_json"] or "[]")
            except Exception:
                lines = []
            out.append({
                "id": r["id"],
                "ts": int(r["ts"]),
                "user": r["user_text"],
                "raw": r["raw_reply"],
                "lines": lines,
            })
        return out

    def last_activity_ts(self):
        with self._lock:
            row = self._conn.execute("SELECT MAX(ts) AS m FROM messages").fetchone()
        return float(row["m"]) if row and row["m"] else 0.0

    def clear_messages(self):
        with self._lock:
            self._conn.execute("DELETE FROM messages")
            self._conn.commit()

    # ------------------------------------------------------------ profile
    def get_profile(self):
        with self._lock:
            rows = self._conn.execute("SELECT key, value, updated_at FROM profile ORDER BY key").fetchall()
        return {r["key"]: r["value"] for r in rows}

    def set_profile(self, key, value):
        k = (key or "").strip()[:30]
        v = (value or "").strip()[:120]
        if not k:
            return
        with self._lock:
            if not v:
                self._conn.execute("DELETE FROM profile WHERE key=?", (k,))
            else:
                self._conn.execute(
                    "INSERT INTO profile (key, value, updated_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                    (k, v, time.time()),
                )
            self._conn.commit()

    # ------------------------------------------------------------ episodes
    def add_episode(self, summary, ts=None):
        text = (summary or "").strip()[:160]
        if len(text) < 5:
            return None
        now = float(ts or time.time())
        date_str = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        vec = self.embedder.embed(text, is_query=False) if self.embedder else None
        blob = LocalEmbedder.to_blob(vec)
        with self._lock:
            # Avoid near-duplicate episode on the same day
            rows = self._conn.execute(
                "SELECT id, summary, embedding FROM episodes WHERE date_str=?",
                (date_str,),
            ).fetchall()
            for r in rows:
                lex = _similarity(text, r["summary"])
                sem = 0.0
                if vec is not None and r["embedding"]:
                    sem = float(np.dot(vec, LocalEmbedder.from_blob(r["embedding"])))
                if lex >= 0.45 or sem >= 0.84:
                    kept = text if len(text) > len(r["summary"]) else r["summary"]
                    self._conn.execute(
                        "UPDATE episodes SET summary=?, embedding=? WHERE id=?",
                        (kept, blob if blob is not None else r["embedding"], r["id"]),
                    )
                    self._conn.commit()
                    return r["id"]
            cur = self._conn.execute(
                "INSERT INTO episodes (date_str, summary, created_at, embedding) VALUES (?, ?, ?, ?)",
                (date_str, text, now, blob),
            )
            self._conn.commit()
            return cur.lastrowid

    def list_episodes(self, limit=40):
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, date_str, summary, created_at FROM episodes ORDER BY created_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ memories
    def add_observation(self, content, kind="fact", high_confidence=False, pinned=False, tags=""):
        """Add or reinforce a memory using hybrid semantic + lexical dedup."""
        text = (content or "").strip()[:160]
        if len(text) < 3:
            return None
        kind = kind if kind in ("fact", "preference", "event", "promise") else "fact"
        now = time.time()
        vec = self.embedder.embed(text, is_query=False) if self.embedder else None
        blob = LocalEmbedder.to_blob(vec)

        with self._lock:
            rows = self._conn.execute(
                "SELECT id, content, evidence_count, status, pinned, embedding FROM memories"
            ).fetchall()
            best_row = None
            best_match = 0.0
            for r in rows:
                lex = _similarity(text, r["content"])
                sub = 1.0 if (text in r["content"] or r["content"] in text) else 0.0
                sem = 0.0
                if vec is not None and r["embedding"]:
                    sem = float(np.dot(vec, LocalEmbedder.from_blob(r["embedding"])))
                if lex >= 0.42 or sub >= 1.0 or sem >= 0.80:
                    score = max(lex, sub, sem)
                    if score > best_match:
                        best_match = score
                        best_row = r

            if best_row is not None:
                new_cnt = int(best_row["evidence_count"]) + 1
                new_status = "confirmed" if (
                    best_row["status"] == "confirmed" or new_cnt >= 2 or high_confidence or pinned
                ) else "pending"
                new_pin = 1 if (best_row["pinned"] or pinned) else 0
                kept = text if len(text) > len(best_row["content"]) else best_row["content"]
                kept_blob = blob if (kept == text and blob is not None) else (best_row["embedding"] or blob)
                self._conn.execute(
                    "UPDATE memories SET content=?, evidence_count=?, status=?, pinned=?, updated_at=?, embedding=? WHERE id=?",
                    (kept, new_cnt, new_status, new_pin, now, kept_blob, best_row["id"]),
                )
                self._conn.commit()
                return best_row["id"]

            status = "confirmed" if (high_confidence or pinned) else "pending"
            cur = self._conn.execute(
                "INSERT INTO memories (kind, content, evidence_count, status, pinned, tags, created_at, updated_at, embedding) "
                "VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)",
                (kind, text, status, 1 if pinned else 0, tags or "", now, now, blob),
            )
            self._conn.commit()
            return cur.lastrowid

    def list_memories(self, status=None, limit=100):
        cols = "id, kind, content, evidence_count, status, pinned, tags, created_at, updated_at, last_recalled_at"
        with self._lock:
            if status in ("confirmed", "pending"):
                rows = self._conn.execute(
                    f"SELECT {cols} FROM memories WHERE status=? ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                    (status, int(limit)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    f"SELECT {cols} FROM memories ORDER BY pinned DESC, status ASC, updated_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
        return [dict(r) for r in rows]

    def confirm_memory(self, mem_id):
        with self._lock:
            self._conn.execute(
                "UPDATE memories SET status='confirmed', evidence_count=MAX(evidence_count, 2), updated_at=? WHERE id=?",
                (time.time(), int(mem_id)),
            )
            self._conn.commit()

    def toggle_pin(self, mem_id):
        with self._lock:
            row = self._conn.execute("SELECT pinned FROM memories WHERE id=?", (int(mem_id),)).fetchone()
            if not row:
                return False
            np_val = 0 if row["pinned"] else 1
            self._conn.execute(
                "UPDATE memories SET pinned=?, status=CASE WHEN ?=1 THEN 'confirmed' ELSE status END, updated_at=? WHERE id=?",
                (np_val, np_val, time.time(), int(mem_id)),
            )
            self._conn.commit()
            return bool(np_val)

    def delete_memory(self, mem_id):
        with self._lock:
            self._conn.execute("DELETE FROM memories WHERE id=?", (int(mem_id),))
            self._conn.commit()

    # -------------------------------------------------- semantic RAG recall
    def recall(self, query, limit=10, include_pending_recent=True):
        """Hybrid Semantic Vector (BGE) + Lexical RAG recall across ALL history.

        Memories never expire: even a memory from months ago surfaces when
        semantically relevant to what Sensei is talking about right now.
        """
        q = (query or "").strip()
        q_bg = _bigrams(q)
        q_vec = self.embedder.embed(q, is_query=True) if (self.embedder and q) else None
        now = time.time()
        recent_cutoff = now - 7 * 86400.0

        with self._lock:
            if include_pending_recent:
                rows = self._conn.execute(
                    "SELECT id, kind, content, evidence_count, status, pinned, updated_at, embedding "
                    "FROM memories WHERE status='confirmed' OR pinned=1 OR updated_at >= ?"
                    " ORDER BY pinned DESC, updated_at DESC",
                    (recent_cutoff,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT id, kind, content, evidence_count, status, pinned, updated_at, embedding "
                    "FROM memories WHERE status='confirmed' OR pinned=1 ORDER BY pinned DESC, updated_at DESC"
                ).fetchall()

        scored = []
        for r in rows:
            item = {
                "id": r["id"],
                "kind": r["kind"],
                "content": r["content"],
                "evidence_count": r["evidence_count"],
                "status": r["status"],
                "pinned": r["pinned"],
                "updated_at": r["updated_at"],
            }
            if item["pinned"]:
                score = 100.0
                sem = 1.0
            else:
                sem = 0.0
                if q_vec is not None and r["embedding"]:
                    sem = float(np.dot(q_vec, LocalEmbedder.from_blob(r["embedding"])))
                lex = _similarity(q, item["content"]) if q_bg else 0.0
                age_days = max(0.0, (now - item["updated_at"]) / 86400.0)
                recency = 0.18 / (1.0 + age_days / 14.0)
                ev_bonus = min(0.20, item["evidence_count"] * 0.06)
                kind_bonus = 0.12 if item["kind"] == "promise" else 0.0
                status_penalty = -0.10 if item["status"] != "confirmed" else 0.0
                # Semantic vector dominates so paraphrased/old memories surface reliably
                score = sem * 2.4 + lex * 1.4 + recency + ev_bonus + kind_bonus + status_penalty
            item["score"] = round(score, 3)
            item["sem"] = round(sem, 3)
            scored.append((score, item))

        scored.sort(key=lambda x: -x[0])
        chosen = [item for _, item in scored[:limit]]

        if chosen:
            with self._lock:
                for item in chosen:
                    self._conn.execute(
                        "UPDATE memories SET last_recalled_at=? WHERE id=?",
                        (now, item["id"]),
                    )
                self._conn.commit()
        return chosen

    def recall_episodes(self, query, limit=4):
        """Semantic RAG recall over permanent shared episodes (never expire)."""
        q = (query or "").strip()
        q_bg = _bigrams(q)
        q_vec = self.embedder.embed(q, is_query=True) if (self.embedder and q) else None
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, date_str, summary, created_at, embedding FROM episodes ORDER BY created_at DESC"
            ).fetchall()
        if not rows:
            return []
        scored = []
        for r in rows:
            sem = 0.0
            if q_vec is not None and r["embedding"]:
                sem = float(np.dot(q_vec, LocalEmbedder.from_blob(r["embedding"])))
            lex = _similarity(q, r["summary"]) if q_bg else 0.0
            score = sem * 2.5 + lex * 1.2
            if not q or score >= 0.95:
                scored.append((score, {
                    "id": r["id"],
                    "date_str": r["date_str"],
                    "summary": r["summary"],
                    "score": round(score, 3),
                }))
        scored.sort(key=lambda x: -x[0])
        return [it for _, it in scored[:limit]]

    def recent_episodic_items(self, hours=48, limit=8):
        """L2: Everything observed in the last 48h (both confirmed & pending)."""
        cutoff = time.time() - hours * 3600.0
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, kind, content, status, updated_at FROM memories "
                "WHERE updated_at >= ? ORDER BY updated_at DESC LIMIT ?",
                (cutoff, int(limit)),
            ).fetchall()
        return [dict(r) for r in rows]

    def prompt_block(self, query, limit=8):
        """Assemble L2 (48h episodic) + L3 (permanent profile) + L4 (semantic RAG)."""
        now = time.time()
        profile = self.get_profile()
        recent_48h = self.recent_episodic_items(hours=48, limit=6)
        rag_mems = self.recall(query, limit=limit, include_pending_recent=False)
        episodes = self.recall_episodes(query, limit=3)

        if not profile and not recent_48h and not rag_mems and not episodes:
            return ""

        lines = ["【你记得的关于先生与你们的事】（真实跨会话记忆；相关时自然提起，切勿重复询问已经知道或刚聊过的事）"]
        if profile:
            kv = "；".join("%s：%s" % (k, v) for k, v in profile.items())
            lines.append("- 永久档案：" + kv)

        seen_ids = set()
        if recent_48h:
            lines.append("- 近期发生的事（48小时内）：")
            for m in recent_48h:
                seen_ids.add(m["id"])
                t_lbl = format_time_anchor(m["updated_at"], now)
                lines.append("  · [%s] %s" % (t_lbl, m["content"]))

        long_hits = [m for m in rag_mems if m["id"] not in seen_ids]
        if long_hits:
            lines.append("- 长期记忆库（语义召回）：")
            for m in long_hits[:6]:
                tag = "★" if m.get("pinned") else "·"
                t_lbl = format_time_anchor(m["updated_at"], now)
                lines.append("  %s [%s] %s" % (tag, t_lbl, m["content"]))

        if episodes:
            lines.append("- 共同回忆（日记）：")
            for ep in episodes:
                lines.append("  · [%s] %s" % (ep["date_str"], ep["summary"]))

        return "\n".join(lines)

    # -------------------------------------------------------- async extractor
    def extract_turn_async(self, brain, mood, user_text, reply_zh, line_writes=None):
        """Extract durable facts, shared episodes & mood delta in background."""
        for mw in (line_writes or []):
            if isinstance(mw, str) and len(mw.strip()) >= 4:
                self.add_observation(mw.strip(), kind="fact", high_confidence=False)
            elif isinstance(mw, dict) and mw.get("content"):
                self.add_observation(
                    mw["content"],
                    kind=mw.get("kind", "fact"),
                    high_confidence=bool(mw.get("high_confidence")),
                )

        if not brain or len((user_text or "").strip()) < 5:
            return

        def _worker():
            try:
                cur_prof = self.get_profile()
                prof_str = "；".join("%s：%s" % (k, v) for k, v in cur_prof.items()) if cur_prof else "（暂无）"
                user_msg = "【已有档案】%s\n先生说：%s\n优香答：%s" % (prof_str, user_text, reply_zh)
                raw, _meta = brain.complete(_EXTRACT_PROMPT, [], user_msg, max_tokens=260)
                obj = _extract_json_obj(raw)
                if not isinstance(obj, dict):
                    return
                for item in (obj.get("memories") or [])[:3]:
                    if isinstance(item, dict) and item.get("content"):
                        self.add_observation(
                            item["content"],
                            kind=item.get("kind", "fact"),
                            high_confidence=bool(item.get("high_confidence")),
                        )
                ep = str(obj.get("episode") or "").strip()
                if len(ep) >= 5:
                    self.add_episode(ep)
                prof = obj.get("profile")
                if isinstance(prof, dict):
                    for k, v in list(prof.items())[:4]:
                        if k and v:
                            self.set_profile(str(k), str(v))
                if mood is not None:
                    delta = float(obj.get("mood_delta") or 0.0)
                    emos = obj.get("emotions") or {}
                    reason = str(obj.get("mood_reason") or "").strip()
                    if delta or emos:
                        mood.apply(delta, emos, reason=reason)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()
