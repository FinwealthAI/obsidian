"""Quy trình nên ghi: chỉ GỢI Ý tên quy trình cho chủ, không bao giờ tự soạn.

Hai nguồn, chỉ tên chủ đề + ngày + số lần (không câu chữ tin nhắn):
- comm-radar: TÔI hỏi người khác cách làm một thủ tục (LLM trên máy rút tên) → POST /internal/process-questions.
- Trợ lý tìm quy trình trong 03-Policies mà không thấy (search_notes folder=03-Policies, 0 kết quả).
  Một lần / chủ đề / ngày (trợ lý tìm lại trong cùng lượt không tính thêm); câu tìm có bí danh người thì bỏ.
Bản tin chiều gọi get_process_gaps: chủ đề gặp ≥ 2 lần trong N ngày, có lần gần đây (7 ngày — chủ thôi hỏi thì thôi
nhắc), chưa có quy trình khớp → "nên ghi quy trình X". File sqlite chỉ chủ đọc được (0600, cả -wal / -shm).
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
import time
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from .index import fold

MAX_TOPIC = 80
MAX_ITEMS = 20
MAX_ROWS = 2000
KEEP_DAYS = 120
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ALIAS = re.compile(r"\b[A-Z]{2,3}-[A-Z0-9]{3,}\b")
_BAD = ("[[", "]]", "---", "```", "<!--", "-->", "\\")

SCHEMA = """
CREATE TABLE IF NOT EXISTS gaps (
  topic_key TEXT PRIMARY KEY, topic TEXT NOT NULL, asked INTEGER NOT NULL DEFAULT 0,
  missed INTEGER NOT NULL DEFAULT 0, first_day TEXT NOT NULL, last_day TEXT NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS gap_days (
  topic_key TEXT NOT NULL, day TEXT NOT NULL, source TEXT NOT NULL, n INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (topic_key, day, source)
);
CREATE INDEX IF NOT EXISTS ix_gap_days_day ON gap_days (day);
"""


class Invalid(ValueError):
    pass


def clean_topic(value: Any) -> str:
    s = unicodedata.normalize("NFC", str(value or ""))
    s = " ".join("".join(ch if ch.isprintable() else " " for ch in s).split()).strip(" .?!:;,-")
    if not s or len(s) > MAX_TOPIC:
        raise Invalid("tên quy trình trống / quá dài")
    if any(b in s for b in _BAD) or s.startswith(("#", ">", "|", "[")):
        raise Invalid("tên quy trình có ký tự không cho phép")
    return s


def topic_key(topic: str) -> str:
    """Bỏ dấu, chữ thường, bỏ dấu câu: "gia hạn hợp đồng (thuê)" = "gia han hop dong thue"."""
    return " ".join(re.sub(r"[^\w\s]", " ", fold(topic)).split())


class GapStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], float] = time.time):
        self.clock = clock
        self._lock = threading.RLock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            if not Path(path).exists():
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=10.0)
        self.db.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.executescript(SCHEMA)
        if str(path) != ":memory:":
            for p in (Path(path), Path(f"{path}-wal"), Path(f"{path}-shm")):     # WAL tạo theo umask: siết lại
                if p.exists():
                    os.chmod(p, 0o600)

    def _today(self) -> date:
        return date.fromtimestamp(self.clock())

    def add(self, topic: str, day: str, source: str) -> str:
        """source: asked (chủ hỏi người khác) | missed (tìm 03-Policies không thấy). → new | seen | full."""
        topic = clean_topic(topic)
        if not _DAY.match(day or ""):
            raise Invalid("ngày phải YYYY-MM-DD")
        today = self._today()
        if not today - timedelta(days=365) <= date.fromisoformat(day) <= today + timedelta(days=1):
            raise Invalid("ngày ngoài khoảng")
        col = {"asked": "asked", "missed": "missed"}[source]
        key = topic_key(topic)
        if not key:
            raise Invalid("tên quy trình trống")
        with self._lock, self.db:
            if source == "missed" and self.db.execute(
                    "SELECT 1 FROM gap_days WHERE topic_key = ? AND day = ? AND source = 'missed'", (key, day)).fetchone():
                return "seen"                              # trợ lý tìm lại cùng ngày: không đếm thêm
            row = self.db.execute("SELECT topic_key FROM gaps WHERE topic_key = ?", (key,)).fetchone()
            if row is None:
                if self.db.execute("SELECT COUNT(*) FROM gaps").fetchone()[0] >= MAX_ROWS:
                    self._prune(today)
                if self.db.execute("SELECT COUNT(*) FROM gaps").fetchone()[0] >= MAX_ROWS:
                    return "full"
                self.db.execute(f"INSERT INTO gaps (topic_key, topic, {col}, first_day, last_day, updated_at) "
                                "VALUES (?, ?, 1, ?, ?, ?)", (key, topic, day, day, self.clock()))
            else:
                self.db.execute(f"UPDATE gaps SET {col} = {col} + 1, last_day = max(last_day, ?), updated_at = ? "
                                "WHERE topic_key = ?", (day, self.clock(), key))
            self.db.execute("INSERT INTO gap_days (topic_key, day, source) VALUES (?, ?, ?) "
                            "ON CONFLICT (topic_key, day, source) DO UPDATE SET n = n + 1", (key, day, source))
        return "new" if row is None else "seen"

    def _prune(self, today: date) -> None:
        cut = (today - timedelta(days=KEEP_DAYS)).isoformat()
        self.db.execute("DELETE FROM gap_days WHERE day < ?", (cut,))
        self.db.execute("DELETE FROM gaps WHERE topic_key NOT IN (SELECT topic_key FROM gap_days)")

    def add_miss(self, query: str, day: str) -> str | None:
        """search_notes 03-Policies không ra gì. Câu tìm có bí danh người (NG-…) hay quá ngắn: không phải tên quy trình."""
        q = " ".join(str(query or "").split())
        if len(q) < 4 or _ALIAS.search(q):
            return None
        try:
            return self.add(q, day, "missed")
        except Invalid:
            return None

    def recent(self, today: date, days: int, min_count: int = 2, fresh_days: int = 7) -> list[dict[str, Any]]:
        """Chủ đề gặp ≥ min_count lần trong `days` ngày (tính cả hôm nay), có lần trong `fresh_days` ngày gần đây."""
        since = (today - timedelta(days=days - 1)).isoformat()
        fresh = (today - timedelta(days=fresh_days - 1)).isoformat()
        with self._lock:
            rows = list(self.db.execute(
                """SELECT g.topic_key, g.topic,
                          SUM(CASE WHEN d.source = 'asked' THEN d.n ELSE 0 END) AS asked,
                          SUM(CASE WHEN d.source = 'missed' THEN d.n ELSE 0 END) AS missed,
                          MAX(d.day) AS last_day
                   FROM gaps g JOIN gap_days d ON d.topic_key = g.topic_key
                   WHERE d.day >= ? GROUP BY g.topic_key HAVING SUM(d.n) >= ? AND MAX(d.day) >= ?
                   ORDER BY SUM(d.n) DESC, MAX(d.day) DESC LIMIT ?""", (since, min_count, fresh, MAX_ITEMS * 3)))
        return [dict(r) for r in rows]

    def counts(self) -> int:
        with self._lock:
            return self.db.execute("SELECT COUNT(*) FROM gaps").fetchone()[0]


def accept(store: GapStore, items: Any) -> list[str]:
    """POST /internal/process-questions {"items": [{topic, day}]} (≤ 20) → kết quả từng mục."""
    if not isinstance(items, list) or not 0 < len(items) <= MAX_ITEMS:
        raise Invalid("items phải là danh sách 1–20 mục")
    out = []
    for it in items:
        if not isinstance(it, dict):
            out.append("invalid")
            continue
        try:
            out.append(store.add(it.get("topic"), str(it.get("day") or ""), "asked"))
        except (Invalid, ValueError):
            out.append("invalid")
    return out
