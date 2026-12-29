"""Chân dung khách: LLM trên máy của comm-radar đọc chat rồi mô tả một người, máy ghi vào mục "## Chân dung" đầu hồ sơ 01-People (chủ yêu cầu 29/12/2026).

- `POST /internal/portrait/read` `{"person_key"}` → `{"result": {machine, owner, dropped, day}}`: comm-radar hỏi trước mỗi lần viết lại, để viết tiếp chứ không viết từ đầu.
- `POST /internal/portrait` `{"person_key", "day", "lines": [{head, text, days}]}` → `saved` | `same`. Chưa có hồ sơ thì lập luôn, chủ không phải duyệt.

Obsidian là nơi gốc, chủ sửa lúc nào cũng được. Máy chỉ thay những dòng còn y nguyên như nó đã viết: dòng chủ sửa hay viết thêm thành dòng của chủ, máy không đụng tới;
dòng chủ xoá thì máy nhớ để không viết lại. Muốn biết dòng nào của ai thì so với các dòng máy từng viết, giữ trong SQLite ở KB_DATA_DIR. Log chỉ ghi số đếm.
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from .aliases import AliasTable
from .care import Invalid, _day, _line
from .index import PERSON_KEY_RE

SECTION = "Chân dung"
HEAD = f"## {SECTION}"
NOTE = "<!-- Máy đọc chat với người này rồi viết, vài ngày cập nhật một lần, và đọc lại mỗi khi soạn nháp. Sửa, xoá, viết thêm dòng tuỳ ý: máy giữ dòng của bạn và không viết lại dòng bạn đã xoá. -->"
ENOUGH_DAYS = 3                      # thấy trong ít ngày hơn thì ghi rõ là chưa chắc
MAX_LINES, MAX_TEXT, MAX_HEAD, MAX_DROPPED, MAX_WRITTEN = 16, 220, 40, 30, 300
_AT = re.compile(r"^\*Máy cập nhật \d{2}/\d{2}/\d{4}\*$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS portraits (
  person_key TEXT PRIMARY KEY, lines TEXT NOT NULL DEFAULT '[]', written TEXT NOT NULL DEFAULT '[]', dropped TEXT NOT NULL DEFAULT '[]', day TEXT NOT NULL DEFAULT ''
);
"""


def parse(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not PERSON_KEY_RE.match(str(raw.get("person_key") or "")):
        raise Invalid("person_key sai")
    rows = raw.get("lines")
    if not isinstance(rows, list) or len(rows) > MAX_LINES or not all(isinstance(r, dict) for r in rows):
        raise Invalid(f"lines phải là danh sách ≤ {MAX_LINES} dòng")
    out = []
    for r in rows:
        head, text, days = _line(r.get("head"), MAX_HEAD).replace("*", ""), _line(r.get("text"), MAX_TEXT).replace("*", ""), r.get("days")
        if not head or len(text) < 3 or isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 100_000:
            raise Invalid("dòng chân dung sai dạng")
        out.append({"head": head, "text": text, "days": days})
    return {"day": _day(raw.get("day")), "lines": out}


def is_stamp(line: str) -> bool:
    return bool(_AT.match(line.strip()))


def shown(r: dict[str, Any]) -> str:
    """Một dòng như trong ghi chú, không kèm dấu đầu dòng. days = 0: số do máy đếm, không phải suy đoán."""
    return f"**{r['head']}**: {r['text']}" + (f" (chưa chắc, mới thấy {r['days']} ngày)" if 0 < r["days"] < ENOUGH_DAYS else "")


def split(body: str) -> tuple[str, list[str] | None, str]:
    """(phần trước, các dòng của mục, phần sau). None = chưa có mục."""
    body = body.replace("\r\n", "\n")
    m = re.search(rf"^{re.escape(HEAD)}[ \t]*$", body, re.M)
    if m is None:
        return body, None, ""
    nxt = re.search(r"^#{1,2} ", body[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(body)
    text = re.sub(r"<!--.*?-->", "", body[m.end():end], flags=re.S)
    return body[:m.start()], [x.rstrip() for x in text.split("\n") if x.strip() and not is_stamp(x)], body[end:]


def bare(line: str) -> str:
    return " ".join(unicodedata.normalize("NFC", line).strip().removeprefix("- ").split())


def plain(line: str) -> str:
    """Bỏ phần "(chưa chắc…)": số ngày đổi thì vẫn là dòng đó."""
    return re.sub(r"\s*\(chưa chắc, mới thấy \d+ ngày\)$", "", bare(line))


class Portraits:
    """Dòng nào máy đã viết, dòng nào chủ đã xoá. Dùng chung tệp SQLite và khoá với hàng gợi ý hồ sơ (suggest.py)."""

    def __init__(self, store: Any):
        self.store = store
        store.db.executescript(SCHEMA)

    def load(self, table: AliasTable, key: str) -> dict[str, Any]:
        """Gộp cả bản ghi theo mã cũ của người đã gộp; bản mới nhất là bản đang dùng."""
        out: dict[str, Any] = {"lines": [], "written": [], "dropped": [], "day": ""}
        for r in sorted((r for r in self.store._all("SELECT * FROM portraits") if table.current_key(r["person_key"]) == key), key=lambda r: r["day"]):
            out["lines"], out["day"] = json.loads(r["lines"]), r["day"]
            for k in ("written", "dropped"):
                out[k] = list(dict.fromkeys([*out[k], *json.loads(r[k])]))
        return out

    def save(self, key: str, lines: list[dict[str, Any]], written: list[str], dropped: list[str], day: str) -> None:
        cells = (json.dumps(x, ensure_ascii=False) for x in (lines, written[-MAX_WRITTEN:], dropped[-MAX_DROPPED:]))
        with self.store._lock:
            self.store.db.execute("INSERT OR REPLACE INTO portraits (person_key, lines, written, dropped, day) VALUES (?,?,?,?,?)", (key, *cells, day))
            self.store.db.commit()


def compare(known: dict[str, Any], body: str) -> dict[str, Any]:
    """{machine: dòng máy viết còn nguyên, owner: dòng của chủ, dropped: dòng chủ đã xoá}. Mất cả mục (hồ sơ mới, bản đồng bộ cũ đè lên) thì không coi là chủ xoá."""
    lines = split(body)[1]
    if lines is None:
        return {"machine": [], "owner": [], "dropped": known["dropped"]}
    here, last = [bare(x) for x in lines], {bare(shown(r)): r for r in known["lines"]}
    owner, old = [t for t in here if t not in known["written"]], [t for t in here if t in known["written"] and t not in last]
    gone = [] if old else [t for t in last if t not in here]       # còn dòng của lần viết trước nữa: tệp bị bản cũ đè, không phải chủ xoá
    return {"machine": [r for t, r in last.items() if t in here], "owner": owner, "dropped": list(dict.fromkeys([*known["dropped"], *map(plain, gone)]))}


def edit(body: str, known: dict[str, Any], lines: list[dict[str, Any]], day: str) -> str:
    """Thay các dòng máy đã viết bằng `lines`, giữ nguyên chữ của chủ. Lần đầu thì đặt mục trước mọi mục khác."""
    before, inside, after = split(body)
    if inside is None:
        m = re.search(r"^## ", before, re.M)
        before, after = (before[:m.start()], before[m.start():]) if m else (before, "")
    own = [x for x in inside or [] if bare(x) not in known["written"]]
    have = {plain(x) for x in own}
    new = [f"- {t}" for r in lines if plain(t := shown(r)) not in have]
    section = "\n".join([HEAD, "", NOTE, "", *own, *new, "", f"*Máy cập nhật {day[8:]}/{day[5:7]}/{day[:4]}*"])
    return "\n\n".join(p for p in (before.rstrip(), section, after.lstrip("\n")) if p).rstrip("\n") + "\n"
