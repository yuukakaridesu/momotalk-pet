# -*- coding: utf-8 -*-
"""Yuuka Secretary Toolkit: Pomodoro/Reminders + Seminar Expense & Budget Ledger.

Persisted in core/data/memory/secretary.db (SQLite WAL).
"""

import datetime
import os
import sqlite3
import threading
import time


class YuukaSecretary(object):
    def __init__(self, db_path):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._init_schema()

    def _init_schema(self):
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    k TEXT PRIMARY KEY,
                    v TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS timers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT NOT NULL,
                    kind TEXT NOT NULL DEFAULT 'reminder',
                    duration_sec INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    fire_at REAL NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active'
                );
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL DEFAULT '日常',
                    note TEXT NOT NULL DEFAULT '',
                    month TEXT NOT NULL,
                    created_at REAL NOT NULL
                );
                """
            )
            self._conn.commit()

    # ------------------------------------------------------------- timers
    def add_timer(self, label, minutes, kind="reminder"):
        mins = max(0.25, min(720.0, float(minutes)))
        dur = int(round(mins * 60))
        now = time.time()
        lbl = (label or ("番茄钟专注" if kind == "pomodoro" else "定时提醒")).strip()[:60]
        kind = "pomodoro" if kind == "pomodoro" else "reminder"
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO timers (label, kind, duration_sec, created_at, fire_at, status) "
                "VALUES (?, ?, ?, ?, ?, 'active')",
                (lbl, kind, dur, now, now + dur),
            )
            self._conn.commit()
            tid = cur.lastrowid
        return {"id": tid, "label": lbl, "kind": kind, "duration_sec": dur, "fire_at": now + dur}

    def cancel_timer(self, tid):
        with self._lock:
            self._conn.execute(
                "UPDATE timers SET status='cancelled' WHERE id=? AND status='active'",
                (int(tid),),
            )
            self._conn.commit()

    def pop_due_timers(self):
        now = time.time()
        due = []
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM timers WHERE status='active' AND fire_at <= ? ORDER BY fire_at ASC",
                (now,),
            ).fetchall()
            for r in rows:
                due.append(dict(r))
                self._conn.execute("UPDATE timers SET status='fired' WHERE id=?", (r["id"],))
            if rows:
                self._conn.commit()
        return due

    def list_timers(self):
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM timers WHERE status IN ('active','fired') "
                "ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, fire_at ASC LIMIT 20"
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["remaining_sec"] = max(0, int(round(d["fire_at"] - now))) if d["status"] == "active" else 0
            out.append(d)
        return out

    # ----------------------------------------------------------- expenses
    def get_budget(self):
        with self._lock:
            row = self._conn.execute("SELECT v FROM meta WHERE k='monthly_budget'").fetchone()
        try:
            return float(row["v"]) if row else 2000.0
        except Exception:
            return 2000.0

    def set_budget(self, monthly_limit):
        val = max(0.0, round(float(monthly_limit), 2))
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta (k, v) VALUES ('monthly_budget', ?) "
                "ON CONFLICT(k) DO UPDATE SET v=excluded.v",
                (str(val),),
            )
            self._conn.commit()
        return val

    def add_expense(self, amount, category="日常", note=""):
        amt = round(float(amount), 2)
        if amt <= 0:
            raise ValueError("amount must be positive")
        cat = (category or "日常").strip()[:20]
        note_s = (note or "").strip()[:80]
        now = time.time()
        month = datetime.datetime.now().strftime("%Y-%m")
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO expenses (amount, category, note, month, created_at) VALUES (?, ?, ?, ?, ?)",
                (amt, cat, note_s, month, now),
            )
            self._conn.commit()
            eid = cur.lastrowid
        return {"id": eid, "amount": amt, "category": cat, "note": note_s, "month": month}

    def delete_expense(self, eid):
        with self._lock:
            self._conn.execute("DELETE FROM expenses WHERE id=?", (int(eid),))
            self._conn.commit()

    def budget_summary(self, month=None):
        m = month or datetime.datetime.now().strftime("%Y-%m")
        budget = self.get_budget()
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM expenses WHERE month=? ORDER BY created_at DESC LIMIT 30",
                (m,),
            ).fetchall()
            tot_row = self._conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt FROM expenses WHERE month=?",
                (m,),
            ).fetchone()
            cat_rows = self._conn.execute(
                "SELECT category, SUM(amount) AS total FROM expenses WHERE month=? GROUP BY category ORDER BY total DESC",
                (m,),
            ).fetchall()
        total = round(float(tot_row["total"] or 0.0), 2)
        pct = round((total / budget * 100.0), 1) if budget > 0 else 0.0
        return {
            "month": m,
            "budget": budget,
            "spent": total,
            "remaining": round(budget - total, 2),
            "percent": pct,
            "over_budget": budget > 0 and total > budget,
            "count": int(tot_row["cnt"] or 0),
            "by_category": [{"category": r["category"], "total": round(float(r["total"]), 2)} for r in cat_rows],
            "items": [dict(r) for r in rows],
        }

    def snapshot(self):
        return {
            "timers": self.list_timers(),
            "budget": self.budget_summary(),
        }

    def prompt_snippet(self):
        parts = []
        b = self.budget_summary()
        if b["count"] > 0:
            over = "（已超支！）" if b["over_budget"] else ""
            parts.append("本月账本已记 %d 笔共 %.1f 元 / 预算 %.0f 元（%.1f%%）%s" % (
                b["count"], b["spent"], b["budget"], b["percent"], over
            ))
        active = [t for t in self.list_timers() if t["status"] == "active"]
        if active:
            t0 = active[0]
            mins = max(1, int(round(t0["remaining_sec"] / 60.0)))
            parts.append("进行中计时：「%s」（剩余约 %d 分钟）" % (t0["label"], mins))
        if not parts:
            return ""
        return "[研讨会小秘书] " + "；".join(parts)
