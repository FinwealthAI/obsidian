"""Chỉ mục tìm kiếm SQLite FTS5 (trên máy, tệp 600 trong KB_DATA_DIR; không embeddings ngoài).

Lưu kèm bản BỎ DẤU cùng độ dài với bản gốc (mỗi ký tự → đúng một ký tự: 'Đặng' → 'dang'), nên gõ không dấu vẫn khớp có
dấu và vị trí khớp trong bản bỏ dấu dùng thẳng để cắt đoạn trích từ bản gốc. Tự cập nhật theo mtime/kích thước khi đọc
(iPhone sửa qua WebDAV không đi qua MCP), không quá một lần mỗi `min_interval_s`.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

from .vault import Vault, split_frontmatter

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
  path TEXT PRIMARY KEY, mtime REAL, size INTEGER, folder TEXT, title TEXT, fm TEXT, person_key TEXT, body TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(path UNINDEXED, title_norm, body_norm, tokenize='unicode61');
"""
PERSON_KEY_RE = re.compile(r"^ng-[0-9a-f]{12}$")


def fold_char(ch: str) -> str:
    if ch in "đĐ":
        return "d"
    base = "".join(c for c in unicodedata.normalize("NFD", ch) if not unicodedata.combining(c)).lower()
    return base if len(base) == 1 else ch.lower()[:1] or ch


def fold(text: str) -> str:
    """Bỏ dấu, chữ thường; giữ nguyên độ dài (một ký tự NFC → một ký tự)."""
    return "".join(fold_char(c) for c in unicodedata.normalize("NFC", text or ""))


def title_of(rel: str, fm: dict[str, Any], body: str) -> str:
    m = re.search(r"^#\s+(.+)$", body, re.M)
    return (m.group(1).strip() if m else "") or Path(rel).stem


def _fm_json(fm: dict[str, Any]) -> str:
    return json.dumps(fm, ensure_ascii=False, default=lambda v: v.isoformat() if hasattr(v, "isoformat") else str(v))


class Index:
    def __init__(self, vault: Vault, db_path: Path | str, *, min_interval_s: float = 2.0):
        self.vault = vault
        self.min_interval_s = min_interval_s
        self._lock = threading.Lock()
        self._last = 0.0
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            if not Path(db_path).exists():
                os.close(os.open(db_path, os.O_WRONLY | os.O_CREAT, 0o600))
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def refresh(self, *, force: bool = False) -> int:
        """Đồng bộ chỉ mục với đĩa. Trả số file đã (đánh) lại chỉ mục / xoá."""
        with self._lock:
            now = time.monotonic()
            if not force and now - self._last < self.min_interval_s:
                return 0
            self._last = now
            known = {r["path"]: (r["mtime"], r["size"]) for r in self.db.execute("SELECT path, mtime, size FROM notes")}
            seen: set[str] = set()
            changed = 0
            for rel, st in self.vault.iter_notes():
                seen.add(rel)
                if known.get(rel) == (st.st_mtime, st.st_size):
                    continue
                try:
                    text, _ = self.vault.read(rel)
                except (ValueError, OSError):
                    continue
                self._put(rel, st.st_mtime, st.st_size, text)
                changed += 1
            for rel in set(known) - seen:
                self.db.execute("DELETE FROM notes WHERE path = ?", (rel,))
                self.db.execute("DELETE FROM fts WHERE path = ?", (rel,))
                changed += 1
            self.db.commit()
            return changed

    def _put(self, rel: str, mtime: float, size: int, text: str) -> None:
        fm, body = split_frontmatter(text)
        title = title_of(rel, fm, body)
        key = str(fm.get("person_key") or "").strip()
        key = key if PERSON_KEY_RE.match(key) else ""
        self.db.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?,?,?,?,?)",
                        (rel, mtime, size, rel.split("/")[0], title, _fm_json(fm), key, body))
        self.db.execute("DELETE FROM fts WHERE path = ?", (rel,))
        self.db.execute("INSERT INTO fts (path, title_norm, body_norm) VALUES (?,?,?)",
                        (rel, fold(title + " " + Path(rel).stem), fold(body)))

    # ------------------------------------------------------------------ truy vấn
    def note(self, rel: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM notes WHERE path = ?", (rel,)).fetchone()

    def all_paths(self) -> list[str]:
        return [r["path"] for r in self.db.execute("SELECT path FROM notes")]

    def recent(self, folder: str | None, since: float | None, limit: int) -> list[sqlite3.Row]:
        sql, args = "SELECT * FROM notes WHERE 1=1", []
        if folder:
            sql += " AND folder = ?"
            args.append(folder)
        if since is not None:
            sql += " AND mtime >= ?"
            args.append(since)
        sql += " ORDER BY mtime DESC LIMIT ?"
        return list(self.db.execute(sql, (*args, limit)))

    def search(self, groups: list[list[str]], folder: str | None, limit: int) -> list[tuple[sqlite3.Row, str]]:
        """groups: mỗi nhóm là các cụm thay thế nhau (OR), giữa các nhóm là AND. Trả (dòng, đoạn trích gốc)."""
        clauses = []
        for g in groups:
            phrases = ['"' + fold(p).replace('"', " ").strip() + '"' for p in g if fold(p).strip()]
            if phrases:
                clauses.append("(" + " OR ".join(phrases) + ")")
        if not clauses:
            return []
        q = " AND ".join(clauses)
        sql = ("SELECT n.* FROM fts JOIN notes n ON n.path = fts.path WHERE fts MATCH ?"
               + (" AND n.folder = ?" if folder else "") + " ORDER BY bm25(fts, 0, 5.0, 1.0) LIMIT ?")
        args = (q, folder, limit) if folder else (q, limit)
        try:
            rows = list(self.db.execute(sql, args))
        except sqlite3.OperationalError:
            return []
        first = [fold(p) for g in groups for p in g if fold(p).strip()]
        return [(r, self._snippet(r["body"], first)) for r in rows]

    @staticmethod
    def _snippet(body: str, needles: list[str], width: int = 160) -> str:
        folded = fold(body)
        pos = min((i for i in (folded.find(n.strip()) for n in needles) if i >= 0), default=0)
        start = max(0, pos - width // 3)
        text = body[start:start + width]
        return ("…" if start else "") + " ".join(text.split()) + ("…" if start + width < len(body) else "")

    def people_notes(self, key: str) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM notes WHERE folder = '01-People' AND person_key = ? ORDER BY path",
                                    (key,)))

    def person_stem(self, key: str) -> str | None:
        """Tên file (không .md) của hồ sơ người có person_key này — để viết wikilink."""
        rows = self.people_notes(key)
        return Path(rows[0]["path"]).stem if rows else None

    def meetings_with(self, keys: set[str], names: list[str], limit: int = 20) -> list[sqlite3.Row]:
        """Biên bản có người này: attendees chứa mã người, hoặc thân nhắc tên (trong bảng bí danh)."""
        out = []
        folded = [fold(n) for n in names if len(n) >= 2]
        for r in self.db.execute("SELECT * FROM notes WHERE folder = '02-Meetings' ORDER BY path DESC"):
            fm = json.loads(r["fm"] or "{}")
            att = fm.get("attendees") if isinstance(fm.get("attendees"), list) else []
            hit = any(str(a).strip() in keys for a in att) or any(k in (r["body"] or "") for k in keys)
            if not hit and folded:
                fb = fold(r["body"] or "")
                hit = any(re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", fb) for n in folded)
            if hit:
                out.append(r)
                if len(out) >= limit:
                    break
        return out
