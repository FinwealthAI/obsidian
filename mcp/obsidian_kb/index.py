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

from .vault import Vault, nfc, split_frontmatter

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes (
  path TEXT PRIMARY KEY, mtime REAL, ctime REAL, size INTEGER, folder TEXT, title TEXT, fm TEXT, person_key TEXT, body TEXT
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


def _term(text: str) -> str:
    """Cụm tìm → chuỗi FTS5 an toàn: bỏ dấu, bỏ dấu câu (\"-\", \"/\", ngoặc kép làm lỗi cú pháp / không khớp)."""
    return " ".join(re.sub(r"[^\w]+", " ", fold(text)).split())


def window(text: str, groups: list[list[str]], width: int) -> str:
    """Cắt `text` (ĐÃ che) còn ≤ width ký tự quanh chỗ khớp đầu tiên, chỉ cắt ở khoảng trắng."""
    if len(text) <= width:
        return text
    folded = fold(text)
    terms = [t for g in groups for t in (_term(p) for p in g) if t]
    pos = min((i for i in (folded.find(t) for t in terms) if i >= 0), default=0)
    start = 0 if pos < width // 3 else text.rfind(" ", 0, pos - width // 3) + 1
    end = start + width - 2
    if end < len(text):
        sp = text.rfind(" ", start, end)
        end = sp if sp > pos else end
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")


def title_of(rel: str, fm: dict[str, Any], body: str) -> str:
    m = re.search(r"^#\s+(.+)$", body, re.M)
    return (m.group(1).strip() if m else "") or Path(rel).stem


def _plain(v: Any) -> Any:
    """YAML có thể cho khoá dict là date / số (vd "- 2020-10-20: ngày cưới"): json.dumps chỉ đổi giá trị, không đổi khoá."""
    if isinstance(v, dict):
        return {(k.isoformat() if hasattr(k, "isoformat") else str(k)): _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _fm_json(fm: dict[str, Any]) -> str:
    return json.dumps(_plain(fm), ensure_ascii=False,
                      default=lambda v: v.isoformat() if hasattr(v, "isoformat") else str(v))


def link_target(value: Any) -> str:
    """'[[Tên]]', '[[01-People/Tên.md|hiện]]', 'Tên' → 'tên' (tên file, casefold) để so với tên file hồ sơ."""
    while isinstance(value, list) and len(value) == 1:          # YAML: - [[Tên]] không ngoặc kép → [['Tên']]
        value = value[0]
    if isinstance(value, list):
        return ""
    s = str(value or "").strip()
    if s.startswith("[[") and s.endswith("]]"):
        s = s[2:-2]
    s = s.split("|", 1)[0].split("#", 1)[0].strip().rsplit("/", 1)[-1]
    if s.lower().endswith(".md"):
        s = s[:-3]
    return nfc(s).casefold()


class Index:
    def __init__(self, vault: Vault, db_path: Path | str, *, min_interval_s: float = 2.0):
        self.vault = vault
        self.min_interval_s = min_interval_s
        self._lock = threading.RLock()   # MỘT kết nối SQLite dùng chung các luồng: mọi truy vấn qua khoá này
        self._last = 0.0
        if str(db_path) != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
            if not Path(db_path).exists():
                os.close(os.open(db_path, os.O_WRONLY | os.O_CREAT, 0o600))
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        cols = {r[1] for r in self.db.execute("PRAGMA table_info(notes)")}
        if cols and "ctime" not in cols:   # chỉ mục bản cũ: dựng lại (chỉ là bản dẫn xuất từ file)
            self.db.executescript("DROP TABLE IF EXISTS notes; DROP TABLE IF EXISTS fts;")
        self.db.executescript(SCHEMA)

    def refresh(self, *, force: bool = False) -> int:
        """Đồng bộ chỉ mục với đĩa. Trả số file đã (đánh) lại chỉ mục / xoá."""
        with self._lock:
            now = time.monotonic()
            if not force and now - self._last < self.min_interval_s:
                return 0
            self._last = now
            # ctime: WebDAV có thể giữ mtime cũ khi sửa cùng độ dài; kernel luôn đổi ctime
            known = {r["path"]: (r["mtime"], r["ctime"], r["size"])
                     for r in self.db.execute("SELECT path, mtime, ctime, size FROM notes")}
            seen: set[str] = set()
            changed = 0
            for rel, st in self.vault.iter_notes():
                seen.add(rel)
                if known.get(rel) == (st.st_mtime, st.st_ctime, st.st_size):
                    continue
                try:
                    text, _ = self.vault.read(rel)
                except (ValueError, OSError):
                    continue
                self._put(rel, st.st_mtime, st.st_ctime, st.st_size, text)
                changed += 1
            for rel in set(known) - seen:
                self.db.execute("DELETE FROM notes WHERE path = ?", (rel,))
                self.db.execute("DELETE FROM fts WHERE path = ?", (rel,))
                changed += 1
            self.db.commit()
            return changed

    def _put(self, rel: str, mtime: float, ctime: float, size: int, text: str) -> None:
        fm, body = split_frontmatter(unicodedata.normalize("NFC", text))
        title = title_of(rel, fm, body)
        key = str(fm.get("person_key") or "").strip()
        key = key if PERSON_KEY_RE.match(key) else ""
        self.db.execute("INSERT OR REPLACE INTO notes VALUES (?,?,?,?,?,?,?,?,?)",
                        (rel, mtime, ctime, size, rel.split("/")[0], title, _fm_json(fm), key, body))
        self.db.execute("DELETE FROM fts WHERE path = ?", (rel,))
        self.db.execute("INSERT INTO fts (path, title_norm, body_norm) VALUES (?,?,?)",
                        (rel, fold(title + " " + Path(rel).stem), fold(body)))

    # ------------------------------------------------------------------ truy vấn
    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.db.execute(sql, args))

    def note(self, rel: str) -> sqlite3.Row | None:
        rows = self._all("SELECT * FROM notes WHERE path = ?", (rel,))
        return rows[0] if rows else None

    def all_paths(self) -> list[str]:
        return [r["path"] for r in self._all("SELECT path FROM notes")]

    def recent(self, folder: str | None, since: float | None, limit: int) -> list[sqlite3.Row]:
        sql, args = "SELECT * FROM notes WHERE 1=1", []
        if folder:
            sql += " AND folder = ?"
            args.append(folder)
        if since is not None:
            sql += " AND mtime >= ?"
            args.append(since)
        sql += " ORDER BY mtime DESC LIMIT ?"
        return self._all(sql, (*args, limit))

    def search(self, groups: list[list[str]], folder: str | None, limit: int) -> list[tuple[sqlite3.Row, str]]:
        """groups: mỗi nhóm là các cụm thay thế nhau (OR), giữa các nhóm là AND. Trả (dòng, ĐOẠN GỐC chứa chỗ khớp —
        cả dòng, CHƯA che: bên gọi che rồi mới cắt, để không cắt giữa tên / số)."""
        clauses = []
        for g in groups:
            terms = [_term(p) for p in g]
            phrases = ['"' + t + '"' for t in terms if t]
            if phrases:
                clauses.append("(" + " OR ".join(phrases) + ")")
        if not clauses:
            return []
        q = " AND ".join(clauses)
        sql = ("SELECT n.* FROM fts JOIN notes n ON n.path = fts.path WHERE fts MATCH ?"
               + (" AND n.folder = ?" if folder else "") + " ORDER BY bm25(fts, 0, 5.0, 1.0) LIMIT ?")
        args = (q, folder, limit) if folder else (q, limit)
        try:
            rows = self._all(sql, args)
        except sqlite3.OperationalError:
            return []
        first = [t for g in groups for t in (_term(p) for p in g) if t]
        return [(r, self._context(r["body"], first)) for r in rows]

    @staticmethod
    def _context(body: str, needles: list[str]) -> str:
        """Cả DÒNG chứa chỗ khớp đầu tiên (body đã NFC nên chỉ số bỏ dấu khớp bản gốc), KHÔNG cắt: cắt trước khi che có
        thể xẻ đôi một tên nhiều chữ ở mép rồi để lọt nửa tên. Bên gọi che cả dòng rồi mới cắt về độ dài hiển thị."""
        folded = fold(body)
        pos = min((i for i in (folded.find(n) for n in needles) if i >= 0), default=0)
        start = body.rfind("\n", 0, pos) + 1
        end = body.find("\n", pos)
        return body[start:] if end == -1 else body[start:end]

    def people_notes(self, key: str) -> list[sqlite3.Row]:
        return self._all("SELECT * FROM notes WHERE folder = '01-People' AND person_key = ? ORDER BY path", (key,))

    def people_with_key(self) -> list[sqlite3.Row]:
        return self._all("SELECT * FROM notes WHERE folder = '01-People' AND person_key != '' ORDER BY path")

    def person_stem(self, key: str) -> str | None:
        """Tên file (không .md) của hồ sơ người có person_key này — để viết wikilink."""
        rows = self.people_notes(key)
        return Path(rows[0]["path"]).stem if rows else None

    def meetings_with(self, keys: set[str], names: list[str], limit: int = 20, stems: set[str] | None = None,
                      attended_only: bool = False) -> list[sqlite3.Row]:
        """Biên bản có người này: attendees chứa mã người hoặc [[liên kết]] tới hồ sơ / danh bạ của người đó (stems:
        tên file), hoặc thân nhắc tên (trong bảng bí danh). attended_only: chỉ biên bản người đó CÓ DỰ (attendees)."""
        out = []
        folded = [fold(n) for n in names if len(n) >= 2]
        targets = {nfc(s).casefold() for s in stems or ()}
        for r in self._all("SELECT * FROM notes WHERE folder = '02-Meetings' ORDER BY path DESC"):
            fm = json.loads(r["fm"] or "{}")
            att = fm.get("attendees") if isinstance(fm.get("attendees"), list) else []
            hit = any(str(a).strip() in keys or link_target(a) in targets for a in att)
            if not hit and attended_only:
                continue
            hit = hit or any(k in (r["body"] or "") for k in keys)
            if not hit and folded:
                fb = fold(r["body"] or "")
                hit = any(re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", fb) for n in folded)
            if hit:
                out.append(r)
                if len(out) >= limit:
                    break
        return out
