"""Gợi ý hồ sơ người: comm-radar (LLM cục bộ đọc tin) ĐẨY gợi ý sang, chủ duyệt trong Obsidian, máy ghi vào hồ sơ.

Obsidian là nơi DUY NHẤT lưu thông tin cá nhân người; comm-radar không giữ gợi ý. Luồng:
1. comm-radar `GET /internal/people` (mã người có hồ sơ — không tên) để biết có cần hỏi LLM về người trong chat không,
   rồi `POST /internal/person-suggestions` từng gợi ý (kind, value ≤ 200, date ISO). KHÔNG gửi nguyên tin / trích dẫn.
   Máy chủ chỉ ghi vào SQLite trong KB_DATA_DIR (không giữ khoá vault, không gọi ngược comm-radar), khử trùng theo
   (người, loại, giá trị chuẩn hoá), nhớ cả gợi ý chủ đã bỏ để không hiện lại; tối đa 20 gợi ý chờ / người, 300 tổng.
2. Luồng nền (5 phút) viết `01-People/_Gợi ý hồ sơ.md` (vùng máy quản lý, MCP không đọc): mỗi gợi ý một checkbox.
   Chủ tick `[x]` = nhận, `[-]` = bỏ. XOÁ DÒNG KHÔNG TÍNH LÀ BỎ (Remotely Save có thể đè bản cũ làm mất dòng): dòng sẽ
   hiện lại. Trạng thái nằm trong SQLite: pending → approved (thấy [x]) → applied (đã ghi vào hồ sơ) | rejected.
   Riêng ngày sinh lấy từ hồ sơ Zalo của chính người đó (`auto`) vào thẳng approved, chủ không phải tick (chủ chọn 24/12/2026):
   chỉ điền khi hồ sơ chưa có ngày sinh; chưa có hồ sơ thì điền vào file danh bạ, directory.py chuyển thành hồ sơ thật.
   Người comm-radar đang theo dõi mà chưa có hồ sơ (`followed`, chủ chọn 25/12/2026): gợi ý vẫn hiện để chủ tick; tick rồi thì
   ghi vào file danh bạ của người đó, không có file danh bạ thì máy lập hồ sơ mới.
3. Gợi ý đã duyệt được ghi vào hồ sơ khi hồ sơ đã đứng yên ≥ 30 phút (như gắn mã), kiểm version trước khi ghi.
   File gợi ý chỉ viết lại khi đã đứng yên ≥ 5 phút và không đổi kể từ lúc máy đọc tick.
4. Trang của khách ở comm-radar (chủ chọn 29/12/2026): `POST /internal/person-profile` đọc hồ sơ một người và gợi ý đang chờ,
   `POST /internal/person-profile/save` nhận điều chủ tự nhập (`owner`), gợi ý chủ bấm nhận hay bỏ. Chủ vừa bấm nên ghi ngay, không đợi
   đứng yên; chưa có hồ sơ thì lập luôn. comm-radar chỉ hiện, không lưu.
5. Mục "Chân dung" của khách đang chăm sóc: máy viết thẳng, không chờ duyệt (portraits.py giữ luật dòng nào của ai).
Log chỉ ghi số đếm.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import threading
import time
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from datetime import date
from typing import Any

from . import portraits
from .aliases import AliasTable
from .dates import anniversaries, month_day
from .directory import untouched
from .index import PERSON_KEY_RE, Index, fold
from .people import append_once, edit_section, new_dossier
from .vault import FRONTMATTER_RE, Conflict, Vault, VaultError, join_frontmatter, safe_filename, split_frontmatter

log = logging.getLogger(__name__)

REVIEW = "01-People/_Gợi ý hồ sơ.md"
DIRECTORY = "01-People/_Danh bạ"     # = directory.DIR
KINDS = {"birthday": "Ngày sinh", "anniversary": "Ngày kỷ niệm", "interest": "Sở thích", "family": "Gia đình",
         "work": "Công việc", "preference": "Khẩu vị / kiêng", "note": "Ghi chú", "style": "Phong cách"}
DATE_KINDS = ("birthday", "anniversary")
AUTO_SOURCES = ("zalo",)            # nguồn được ghi ngày sinh không cần chủ tick
OWNER = "owner"                     # chủ tự nhập hay tự bấm nhận ở comm-radar: ghi ngay, được lập hồ sơ, ngày sinh thì thay ngày cũ
FOLLOWED = "followed"               # nguồn của gợi ý về người chưa có hồ sơ: chủ tick thì được lập hồ sơ
STATES = ("pending", "approved", "applied", "rejected")
MAX_VALUE = 200
MAX_ITEMS = 50
MAX_PENDING_PERSON = 20
MAX_PENDING_TOTAL = 300
SHOWN = ("Thông tin cá nhân", "Phong cách làm việc", "Hoạt động", "Ghi chú")      # mục hiện ở trang của khách bên comm-radar
MAX_SHOWN = 60
# chuỗi phá cấu trúc Markdown / YAML / file duyệt: không nhận (gợi ý từ tin người khác — chống chèn)
_BAD = ("[[", "]]", "---", "^g", "```", "<!--", "-->", "- [", "\\")
_ISO = re.compile(r"^(?:(\d{4})-)?(\d{2})-(\d{2})$")
_LINE = re.compile(r"^\s*- \[(.)\] .*\^g(\d+)\s*$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS suggestions (
  id INTEGER PRIMARY KEY AUTOINCREMENT, person_key TEXT NOT NULL, kind TEXT NOT NULL, value TEXT NOT NULL,
  day TEXT NOT NULL DEFAULT '', value_key TEXT NOT NULL, state TEXT NOT NULL, hits INTEGER NOT NULL DEFAULT 1,
  source TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL, updated_at REAL NOT NULL,
  UNIQUE (person_key, kind, value_key)
);
"""


class Invalid(ValueError):
    pass


def clean_value(value: Any) -> str:
    """Một dòng, ≤ 200 ký tự, không ký tự điều khiển / chuỗi phá cấu trúc."""
    s = unicodedata.normalize("NFC", str(value or ""))
    s = "".join(ch if ch.isprintable() else " " for ch in s)
    s = " ".join(s.split()).strip()
    if len(s) > MAX_VALUE:
        raise Invalid("giá trị quá dài")
    if any(b in s for b in _BAD) or s.startswith(("#", ">", "|", "[")):
        raise Invalid("giá trị có ký tự không cho phép")
    return s


def clean_day(raw: Any) -> str:
    """Ngày theo hợp đồng API (ISO): 'YYYY-MM-DD' hoặc 'MM-DD' → hiển thị 'DD/MM/YYYY' | 'DD/MM'."""
    m = _ISO.match(str(raw or "").strip())
    if not m:
        raise Invalid("ngày phải dạng YYYY-MM-DD hoặc MM-DD")
    y, mo, d = m.group(1), int(m.group(2)), int(m.group(3))
    if month_day(f"{d}/{mo}") is None or (y and not 1900 <= int(y) <= 2100):
        raise Invalid("ngày không hợp lệ")
    if y:
        try:
            date(int(y), mo, d)                  # 29/02 năm không nhuận
        except ValueError:
            raise Invalid("ngày không hợp lệ") from None
    return f"{d:02d}/{mo:02d}" + (f"/{y}" if y else "")


def value_key(kind: str, value: str, day: str) -> str:
    if kind == "birthday":
        return day[:5]                                  # cùng ngày/tháng = cùng gợi ý, dù có / không năm
    return " ".join(fold(f"{day[:5]} {value}").split())


class SuggestionStore:
    def __init__(self, path: Path | str, *, clock: Callable[[], float] = time.time):
        self.clock = clock
        self._lock = threading.RLock()
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            if not Path(path).exists():
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600))
        # MCP đang chạy và lệnh nhập (migrate) cùng ghi: chờ khoá thay vì lỗi "database is locked"
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=10.0)
        self.db.row_factory = sqlite3.Row
        if str(path) != ":memory:":
            self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.executescript(SCHEMA)

    def _all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return list(self.db.execute(sql, args))

    def add(self, person_key: str, kind: str, value: str, day: str = "", *, source: str = "comm-radar",
            state: str = "pending") -> str:
        """→ new | seen (đã có, tăng số lần gặp) | rejected (chủ đã bỏ) | full (quá giới hạn chờ)."""
        key = value_key(kind, value, day)
        now = self.clock()
        with self._lock:
            row = self.db.execute("SELECT id, state FROM suggestions WHERE person_key = ? AND kind = ? AND value_key = ?",
                                  (person_key, kind, key)).fetchone()
            if row:
                if row["state"] == "rejected":
                    return "rejected"
                if state == "approved" and row["state"] == "pending":       # đang chờ tick mà Zalo ghi đúng ngày đó
                    self.db.execute("UPDATE suggestions SET state = 'approved' WHERE id = ?", (row["id"],))
                if source == FOLLOWED:                                      # hồ sơ cũ đã bị xoá mà người này vẫn được theo dõi
                    self.db.execute("UPDATE suggestions SET source = ? WHERE id = ? AND state = 'pending'", (source, row["id"]))
                self.db.execute("UPDATE suggestions SET hits = hits + 1, updated_at = ? WHERE id = ?", (now, row["id"]))
                self.db.commit()
                return "seen"
            if state == "pending":
                mine = self.db.execute("SELECT COUNT(*) FROM suggestions WHERE state = 'pending' AND person_key = ?",
                                       (person_key,)).fetchone()[0]
                total = self.db.execute("SELECT COUNT(*) FROM suggestions WHERE state = 'pending'").fetchone()[0]
                if mine >= MAX_PENDING_PERSON or total >= MAX_PENDING_TOTAL:
                    return "full"
            cur = self.db.execute("INSERT OR IGNORE INTO suggestions (person_key, kind, value, day, value_key, state,"
                                  " source, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                                  (person_key, kind, value, day, key, state, source, now, now))
            self.db.commit()
            return "new" if cur.rowcount else "seen"     # tiến trình khác vừa thêm đúng mục này

    def owner_add(self, person_key: str, kind: str, value: str, day: str = "") -> None:
        """Chủ tự nhập: luôn ghi, kể cả ý chủ từng bỏ hay đã ghi rồi mà xoá khỏi hồ sơ."""
        now = self.clock()
        with self._lock:
            self.db.execute("INSERT INTO suggestions (person_key, kind, value, day, value_key, state, source, created_at, updated_at)"
                            " VALUES (?,?,?,?,?,'approved',?,?,?) ON CONFLICT (person_key, kind, value_key) DO UPDATE SET"
                            " value = excluded.value, day = excluded.day, state = 'approved', source = excluded.source, updated_at = excluded.updated_at",
                            (person_key, kind, value, day, value_key(kind, value, day), OWNER, now, now))
            self.db.commit()

    def owner_accept(self, ids: list[int]) -> int:
        """Chủ bấm nhận gợi ý ở comm-radar."""
        if not ids:
            return 0
        with self._lock:
            cur = self.db.execute(f"UPDATE suggestions SET state = 'approved', source = ?, updated_at = ? WHERE id IN ({','.join('?' * len(ids))})"
                                  " AND state = 'pending'", (OWNER, self.clock(), *ids))
            self.db.commit()
            return cur.rowcount

    def mark(self, ids: list[int], state: str, *, only_from: tuple[str, ...]) -> int:
        if not ids:
            return 0
        with self._lock:
            q = ",".join("?" * len(ids))
            f = ",".join("?" * len(only_from))
            cur = self.db.execute(f"UPDATE suggestions SET state = ?, updated_at = ? WHERE id IN ({q}) AND state IN ({f})",
                                  (state, self.clock(), *ids, *only_from))
            self.db.commit()
            return cur.rowcount

    def by_state(self, *states: str) -> list[sqlite3.Row]:
        q = ",".join("?" * len(states))
        return self._all(f"SELECT * FROM suggestions WHERE state IN ({q}) ORDER BY person_key, kind, id", states)

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in STATES}
        for r in self._all("SELECT state, COUNT(*) AS n FROM suggestions GROUP BY state"):
            out[r["state"]] = r["n"]
        return out


def checked_list(raw: Any) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        raise Invalid(f"phải là danh sách ≤ {MAX_ITEMS} mục")
    return raw


def bullets(body: str, section: str) -> list[str]:
    """Các dòng của một mục, bỏ gạch đầu dòng và chú thích ẩn của mẫu."""
    got: list[str] = []
    edit_section(body, section, lambda s: got.append(s) or s)
    text = re.sub(r"<!--.*?-->", "", got[0], flags=re.S) if got else ""
    return [line.strip().removeprefix("- ").strip()[:MAX_VALUE * 2] for line in text.splitlines() if line.strip().strip("-")]


def followed_keys(index: Index, table: AliasTable) -> set[str]:
    """Mã người (hiện tại) có hồ sơ 01-People."""
    return {table.current_key(r["person_key"]) for r in index.people_with_key()}


def accept(store: SuggestionStore, index: Index, table: AliasTable, items: Any) -> list[str]:
    """Nhận một lô gợi ý từ comm-radar. Trả trạng thái từng mục (cùng thứ tự). Không giữ khoá vault."""
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise Invalid(f"items phải là danh sách ≤ {MAX_ITEMS} mục")
    index.refresh()
    followed = followed_keys(index, table)
    fms = {table.current_key(r["person_key"]): r["fm"] for r in index.people_with_key()}
    out = []
    for it in items:
        try:
            if not isinstance(it, dict):
                raise Invalid("mục không đúng dạng")
            pk = str(it.get("person_key") or "")
            kind = str(it.get("kind") or "")
            if not PERSON_KEY_RE.match(pk) or kind not in KINDS:
                raise Invalid("person_key / kind sai")
            pk = table.current_key(pk)
            auto = it.get("auto") is True and kind == "birthday" and it.get("source") in AUTO_SOURCES
            ask = pk not in followed and not auto        # chưa có hồ sơ: chỉ nhận người comm-radar đang theo dõi
            if ask and (it.get("followed") is not True or table.by_key(pk) is None):
                out.append("not_followed")
                continue
            day = clean_day(it.get("date")) if kind in DATE_KINDS else ""
            value = clean_value(it.get("value"))
            if kind != "birthday" and not value:
                raise Invalid("giá trị trống")
            if kind == "birthday":
                if month_day(json.loads(fms.get(pk) or "{}").get("birthday")):
                    out.append("seen")       # hồ sơ đã có ngày sinh chủ ghi: không gợi ý ngày khác
                    continue
            out.append(store.add(pk, kind, value, day, **({"source": it["source"], "state": "approved"} if auto else {"source": FOLLOWED} if ask else {})))
        except Invalid:
            out.append("invalid")
    return out


def _line(r: sqlite3.Row) -> str:
    label = KINDS[r["kind"]]
    if r["kind"] == "birthday":
        return f"{label}: {r['day']}"
    if r["kind"] == "anniversary":
        return f"{label}: {r['day']} — {r['value']}"
    return f"{label}: {r['value']}"


def apply_items(text: str, items: list[sqlite3.Row]) -> str:
    """Ghi các gợi ý đã duyệt vào nội dung hồ sơ. Chỉ viết lại frontmatter khi có ngày (giữ nguyên cách chủ viết)."""
    m = FRONTMATTER_RE.match(text)
    fm, body = split_frontmatter(text)
    if m and len(body) == len(text):            # có khối --- nhưng YAML lỗi: không đụng (tránh nhân đôi frontmatter)
        raise VaultError("frontmatter YAML lỗi: sửa trên Obsidian")
    fm_changed = False
    for r in items:
        if r["kind"] == "birthday":
            cur = month_day(fm.get("birthday"))
            if cur is None or r["source"] == OWNER:
                fm["birthday"] = r["day"]
                fm_changed = True
            elif cur != month_day(r["day"]):
                body = edit_section(body, "Ghi chú", lambda s, r=r: append_once(s, f"Gợi ý ngày sinh khác: {r['day']}"))
        elif r["kind"] == "anniversary":
            lst = fm.get("anniversaries")
            lst = list(lst) if isinstance(lst, list) else ([lst] if lst else [])
            if (month_day(r["day"]), r["value"][:120]) not in anniversaries(lst):
                lst.append(f"{r['day'][:5]}: {r['value']}")
                fm["anniversaries"] = lst
                fm_changed = True
        elif r["kind"] == "style":
            body = edit_section(body, "Phong cách làm việc", lambda s, r=r: append_once(s, r["value"]))
        else:
            body = edit_section(body, "Thông tin cá nhân", lambda s, r=r: append_once(s, _line(r)))
    if fm_changed or not m:
        return join_frontmatter(fm, body) if (fm or fm_changed) else body
    return text[:m.end()] + body


class Reviewer:
    def __init__(self, vault: Vault, index: Index, store: SuggestionStore, table: Callable[[], AliasTable], *,
                 quiet_s: float = 1800.0, file_quiet_s: float = 300.0, clock: Callable[[], float] = time.time):
        self.vault, self.index, self.store, self.table = vault, index, store, table
        self.quiet_s, self.file_quiet_s, self.clock = quiet_s, file_quiet_s, clock
        self._busy = threading.RLock()       # luồng nền và chủ bấm ở comm-radar cùng ghi
        self.portraits = portraits.Portraits(store)

    def _quiet(self, path: Path, wait: float) -> bool:
        try:
            st = path.stat()
        except OSError:
            return True
        return self.clock() - max(st.st_mtime, st.st_ctime) >= wait

    def read_marks(self, text: str) -> tuple[list[int], list[int]]:
        ok, no = [], []
        for line in text.splitlines():
            m = _LINE.match(line)
            if m:
                mark, sid = m.group(1), int(m.group(2))
                if mark in "xX":
                    ok.append(sid)
                elif mark == "-":
                    no.append(sid)
        return ok, no

    def _dossier(self, table: AliasTable, key: str) -> str | None:
        keys = [key, *(old for old in table.moved if table.current_key(old) == key)]
        rows = [r for k in keys for r in self.index.people_notes(k)]
        return rows[0]["path"] if rows else None

    def _stub(self, table: AliasTable, key: str) -> tuple[str, str, bytes] | None:
        """File danh bạ của một người: (đường dẫn, nội dung, bytes)."""
        for rel in self.vault.list_machine(DIRECTORY):
            text, raw = self.vault.read_machine(rel)
            if text is not None and table.current_key(str(split_frontmatter(text)[0].get("person_key") or "")) == key:
                return rel, text, raw
        return None

    def _without_dossier(self, table: AliasTable, key: str, items: list[sqlite3.Row]) -> int:
        """Chưa có hồ sơ: ghi vào file danh bạ của người đó. Không có file (chủ đã xoá, lâu không liên lạc) thì lập hồ sơ mới cho
        gợi ý chủ đã tick; ngày sinh tự ghi từ Zalo thì để chờ. Gợi ý về người TỪNG có hồ sơ (hồ sơ bị xoá, chưa đồng bộ): để chờ.
        Chủ vừa nhập ở comm-radar mà file danh bạ chưa ai viết gì: lập hồ sơ luôn, directory.py tự dọn file danh bạ."""
        items = [r for r in items if r["kind"] == "birthday" or r["source"] in (FOLLOWED, OWNER)]
        stub = self._stub(table, key) if items else None
        if stub and any(r["source"] == OWNER for r in items) and untouched(stub[1]):
            stub = None
        if stub:
            rel, text, raw = stub
            if not self._quiet(self.vault.machine_path(rel), self.quiet_s):
                return 0
            new = apply_items(text, items)               # chủ đã tự ghi đúng ý đó: không có gì để ghi, coi như xong
            if new != text and not self.vault.write_machine(rel, new, message="auto: ghi gợi ý vào danh bạ", expect=raw):
                return 0
        else:
            items = [r for r in items if r["source"] == OWNER] and items or [r for r in items if r["source"] == FOLLOWED]
            rel = self._new_path(table, key) if items else None
            if rel is None:
                return 0
            today = date.fromtimestamp(time.time()).isoformat()
            text = join_frontmatter(*new_dossier(key, table.by_key(key).label, [], today))
            self.vault.edit(rel, lambda _cur: apply_items(text, items), create_only=True, message="auto: lập hồ sơ từ gợi ý đã duyệt")
        return self.store.mark([r["id"] for r in items], "applied", only_from=("approved",))

    def _new_path(self, table: AliasTable, key: str) -> str | None:
        """Chỗ cho hồ sơ mới, tên file không trùng ghi chú nào trong kho. Trùng một hồ sơ chưa gắn mã người → None: có thể chính là
        hồ sơ của người này, đợi autolink gắn mã hoặc chủ xử lý."""
        e = table.by_key(key)
        taken = {Path(p).stem.casefold(): p for p in self.index.all_paths()}
        for cand in (e.label, f"{e.label} {e.alias}") if e else ():
            try:
                stem = safe_filename(cand).lstrip("_ ")
            except VaultError:
                continue
            there = taken.get(stem.casefold())
            if stem and there is None:
                return f"01-People/{stem}.md"
            if there and there.startswith("01-People/") and not self.index.note(there)["person_key"]:
                return None
        return None

    def apply(self, table: AliasTable, only: str | None = None) -> int:
        """Ghi các gợi ý đã duyệt. only: chỉ của một người."""
        done = 0
        groups: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in self.store.by_state("approved"):
            groups[table.current_key(r["person_key"])].append(r)
        for key, items in groups.items():
            if only is not None and key != only:
                continue
            rel = self._dossier(table, key)
            if rel is None:              # hồ sơ bị xoá / chưa đồng bộ: giữ "approved", hiện lại trong file duyệt
                try:
                    done += self._without_dossier(table, key, items)
                except (VaultError, OSError) as exc:
                    log.warning("gợi ý hồ sơ: chưa ghi được cho một người chưa có hồ sơ (%s)", type(exc).__name__)
                continue
            try:
                if not any(r["source"] == OWNER for r in items) and not self._quiet(self.vault.path(rel), self.quiet_s):
                    continue
                _, version = self.vault.read(rel)
                self.vault.edit(rel, lambda cur, items=items: apply_items(cur or "", items), expect_version=version,
                                require_version=True, message="auto: ghi gợi ý hồ sơ đã duyệt")
            except Conflict:
                continue
            except VaultError as exc:
                log.warning("gợi ý hồ sơ: bỏ một hồ sơ (%s)", type(exc).__name__)
                continue
            done += self.store.mark([r["id"] for r in items], "applied", only_from=("approved",))
        if done:
            self.index.refresh(force=True)
        return done

    # ------------------------------------------------------------------ trang của khách ở comm-radar
    def person(self, table: AliasTable, key: str) -> dict[str, Any]:
        """Hồ sơ một người để chủ xem ở comm-radar: các ý đã ghi, gợi ý đang chờ, ý đã nhận mà chưa ghi được."""
        self.index.refresh()
        rel = self._dossier(table, key)
        text = self.vault.read(rel)[0] if rel else (self._stub(table, key) or ("", ""))[1]
        fm, body = split_frontmatter(text)
        born = fm.get("birthday")
        facts = [f"Ngày sinh: {born.strftime('%d/%m/%Y') if isinstance(born, date) else born}"] if month_day(born) else []
        facts += [f"Kỷ niệm: {d[1]:02d}/{d[0]:02d} {what}".strip() for d, what in anniversaries(fm.get("anniversaries"))]
        for section in SHOWN:
            facts += bullets(body, section)
        mine = [r for r in self.store.by_state("pending", "approved") if table.current_key(r["person_key"]) == key]
        return {"note": rel or "", "facts": facts[:MAX_SHOWN], "portrait": {"lines": [portraits.bare(x) for x in portraits.split(body)[1] or []], "day": self.portraits.load(table, key)["day"]},
                "pending": [{"id": r["id"], "text": _line(r)} for r in mine if r["state"] == "pending"],
                "waiting": [_line(r) for r in mine if r["state"] == "approved"]}

    def read_portrait(self, table: AliasTable, key: str) -> dict[str, Any]:
        """Chân dung đang có, tách dòng của máy, dòng của chủ và dòng chủ đã xoá."""
        self.index.refresh()
        rel, known = self._dossier(table, key), self.portraits.load(table, key)
        text = self.vault.read(rel)[0] if rel else (self._stub(table, key) or ("", ""))[1]
        return {**portraits.compare(known, split_frontmatter(text)[1]), "day": known["day"]}

    def save_portrait(self, table: AliasTable, key: str, raw: Any) -> str:
        """Viết lại mục Chân dung. Hồ sơ chủ đang sửa thì ném VaultError, comm-radar gửi lại sau; chưa có hồ sơ thì lập."""
        item = portraits.parse(raw)
        with self._busy:
            self.index.refresh(force=True)
            known, state = self.portraits.load(table, key), {}

            def change(text: str | None) -> str:
                m = FRONTMATTER_RE.match(text or "")
                body = split_frontmatter(text or "")[1]
                if m and len(body) == len(text or ""):
                    raise VaultError("frontmatter YAML lỗi: sửa trên Obsidian")
                state.update(portraits.compare(known, body))
                state["lines"] = [r for r in item["lines"] if portraits.plain(portraits.shown(r)) not in state["dropped"]]
                return (text or "")[:m.end() if m else 0] + portraits.edit(body, known, state["lines"], item["day"])

            def remember() -> None:
                # ghi trước khi sửa tệp: sửa xong mà chưa kịp nhớ thì lần sau máy tưởng dòng của mình là của chủ
                self.portraits.save(key, state["lines"], [*known["written"], *(portraits.bare(portraits.shown(r)) for r in state["lines"])], state["dropped"], item["day"])

            rel, stub = self._dossier(table, key), None
            if rel is None and (stub := self._stub(table, key)) and untouched(stub[1]):
                stub = None                                  # file danh bạ chưa ai viết gì: lập hồ sơ, directory.py tự dọn file đó
            if rel or stub:
                path = self.vault.path(rel) if rel else self.vault.machine_path(stub[0])
                old, version = self.vault.read(rel) if rel else (stub[1], "")
                new = change(old)
                if new == old:
                    return "same"
                if not self._quiet(path, self.quiet_s):
                    raise VaultError("hồ sơ đang được sửa, thử lại sau")
                remember()
                try:
                    if rel:
                        self.vault.edit(rel, lambda _cur: new, expect_version=version, require_version=True, message="auto: chân dung")
                    elif not self.vault.write_machine(stub[0], new, message="auto: chân dung", expect=stub[2]):
                        raise VaultError("file danh bạ vừa đổi, thử lại sau")
                except VaultError:
                    self.portraits.save(key, known["lines"], known["written"], known["dropped"], known["day"])
                    raise
            else:
                rel = self._new_path(table, key)
                if rel is None:
                    raise VaultError("chưa lập được hồ sơ cho người này")
                text = change(join_frontmatter(*new_dossier(key, table.by_key(key).label, [], item["day"])))
                remember()
                self.vault.edit(rel, lambda _cur: text, create_only=True, message="auto: lập hồ sơ, chân dung")
            self.index.refresh(force=True)
        return "saved"

    def save_person(self, table: AliasTable, key: str, add: Any, accept_ids: Any, drop_ids: Any) -> dict[str, Any]:
        """Điều chủ vừa nhập hay vừa bấm ở comm-radar, ghi ngay. Một mục sai thì không ghi mục nào."""
        rows = []
        for it in checked_list(add):
            kind = str(it.get("kind") or "") if isinstance(it, dict) else ""
            if kind not in KINDS:
                raise Invalid("loại thông tin không đúng")
            day, value = clean_day(it.get("date")) if kind in DATE_KINDS else "", clean_value(it.get("value"))
            if kind != "birthday" and not value:
                raise Invalid("giá trị trống")
            rows.append((kind, value, day))
        ok, no = ([i for i in checked_list(raw) if type(i) is int] for raw in (accept_ids, drop_ids))
        with self._busy:
            mine = {r["id"] for r in self.store.by_state("pending") if table.current_key(r["person_key"]) == key}
            for row in rows:
                self.store.owner_add(key, *row)
            self.store.owner_accept([i for i in ok if i in mine])
            self.store.mark([i for i in no if i in mine], "rejected", only_from=("pending",))
            self.index.refresh()
            applied = self.apply(table, key)
            left = sum(table.current_key(r["person_key"]) == key for r in self.store.by_state("approved"))
        return {"applied": applied, "waiting": left}

    def _name(self, table: AliasTable, key: str) -> str | None:
        """Tên để ghi vào file duyệt khi chưa có hồ sơ: liên kết tới file danh bạ nếu có, không thì tên thường gọi."""
        stub, e = self._stub(table, key), table.by_key(key)
        if stub:
            return f"[[{Path(stub[0]).stem}]]"
        try:
            return safe_filename(e.label) if e else None
        except VaultError:
            return e.alias

    def render(self, table: AliasTable) -> str:
        lines = ["# Gợi ý hồ sơ người", "",
                 "> [!info] Gợi ý do LLM trên máy rút từ tin nhắn (chưa chắc đúng). Tick `[x]` để nhận — máy tự ghi vào",
                 "> hồ sơ khi hồ sơ không bị sửa 30 phút; đổi thành `[-]` để bỏ (không gợi ý lại). Xoá dòng KHÔNG tính là",
                 "> bỏ. Máy viết lại file này khi nó đứng yên 5 phút.", ""]
        groups: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in self.store.by_state("pending", "approved"):
            groups[table.current_key(r["person_key"])].append(r)
        shown = 0
        for key in sorted(groups, key=lambda k: (Path(self._dossier(table, k) or "~").stem.lower(), k)):
            rel, items = self._dossier(table, key), groups[key]
            if rel is not None:
                lines += [f"## [[{Path(rel).stem}]]", ""]
            else:
                items = [r for r in items if r["source"] == FOLLOWED]
                name = self._name(table, key) if items else None
                if name is None:
                    continue
                lines += [f"## {name}", "", "Chưa có hồ sơ: tick một dòng là máy lập hồ sơ cho người này.", ""]
            for r in items:
                hits = f" (gặp {r['hits']} lần)" if r["hits"] > 1 else ""
                if r["state"] == "approved":
                    lines.append(f"- [x] {_line(r)} — chờ ghi vào hồ sơ ^g{r['id']}")
                else:
                    lines.append(f"- [ ] {_line(r)}{hits} ^g{r['id']}")
                shown += 1
            lines.append("")
        if not shown:
            lines.append("Không có gợi ý nào.")
        return "\n".join(lines).rstrip() + "\n"

    def run_once(self) -> dict[str, int]:
        with self._busy:
            return self._run_once()

    def _run_once(self) -> dict[str, int]:
        table = self.table()
        self.index.refresh()
        text, raw = self.vault.read_machine(REVIEW)
        ok, no = self.read_marks(text or "")
        approved = self.store.mark(ok, "approved", only_from=("pending",))
        rejected = self.store.mark(no, "rejected", only_from=("pending", "approved"))
        applied = self.apply(table)
        wrote = False
        if raw is None and not self.store.by_state("pending", "approved"):
            pass                                    # chưa có gợi ý nào: không tạo file duyệt rỗng
        elif raw is None or self._quiet(self.vault.machine_path(REVIEW), self.file_quiet_s):
            wrote = self.vault.write_machine(REVIEW, self.render(table), message="auto: gợi ý hồ sơ", expect=raw)
        return {"approved": approved, "rejected": rejected, "applied": applied, "wrote": int(wrote)}

    def tick(self) -> dict[str, int] | None:
        try:
            res = self.run_once()
        except Exception as exc:       # luồng nền không chết; log không ghi tên / nội dung
            log.warning("gợi ý hồ sơ: bỏ lượt (%s)", type(exc).__name__)
            return None
        if res["approved"] or res["rejected"] or res["applied"]:
            log.info("gợi ý hồ sơ: duyệt %d, bỏ %d, đã ghi %d", res["approved"], res["rejected"], res["applied"])
        return res
