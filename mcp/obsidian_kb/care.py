"""Bản tổng hợp chăm sóc khách mỗi tuần: comm-radar gửi (POST /internal/care-summary), máy ghi `01-People/_Chăm sóc/<tên> (chăm sóc).md`.

Vùng máy quản lý (thư mục bắt đầu bằng "_"): agent / MCP không đọc, chỉ mục không chứa, nên mã khách đang nắm và khẩu vị không
tới LLM trên mây. Đây là bản chép để chủ đọc lại sau khi tin gốc đã bị xoá; nơi gốc là comm-radar › Chăm sóc khách.

- Mỗi khách một file, nhận ra bằng `person_key` trong frontmatter, nên chủ đổi tên file hay đổi tên thường gọi cũng không sinh file thứ hai.
- Mục "Hiện tại" viết lại mỗi lần. Mỗi tuần thêm một mục có khoảng ngày, mới nhất ở trên; gửi lại cùng khoảng ngày thì thay mục đó.
  Mục chủ tự thêm và chữ chủ sửa trong các tuần cũ được giữ nguyên.
- Gửi trùng, mất mạng giữa chừng: chạy lại ra đúng một mục. Log chỉ ghi số đếm.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from typing import Any

from .aliases import AliasTable
from .index import PERSON_KEY_RE, Index
from .vault import Vault, VaultError, join_frontmatter, safe_filename, split_frontmatter

DIR = "01-People/_Chăm sóc"
SUFFIX = " (chăm sóc)"          # tên file khác tên hồ sơ, để [[Tên]] vẫn chỉ về hồ sơ
MAX_WEEKS = 104
MAX_POINTS = 8
MAX_POINT = 240
MAX_SYMBOLS = 60
NOTE = "<!-- Máy tổng hợp từ comm-radar mỗi tuần khi có đủ điều mới. Mã đang nắm và khẩu vị sửa ở comm-radar › Chăm sóc khách, không sửa ở đây. -->"
NOW_HEAD = "## Hiện tại"
_WEEK = re.compile(r"^## (\d{4}-\d{2}-\d{2}) → (\d{4}-\d{2}-\d{2})[ \t]*$")
_SYMBOL = re.compile(r"[A-Z0-9]{3,10}")


class Invalid(ValueError):
    pass


def _line(raw: Any, limit: int) -> str:
    """Một dòng chữ thường: không xuống dòng, không ký tự điều khiển, không cú pháp Obsidian chạy được hay phá cấu trúc file."""
    text = unicodedata.normalize("NFC", str(raw or ""))
    text = " ".join("".join(ch if ch.isprintable() else " " for ch in text).split())
    for bad in ("<!--", "-->", "%%", "[[", "]]", "`", "<%", "%>"):
        text = text.replace(bad, " ")
    return " ".join(text.lstrip("#>|-*+ ").split())[:limit].strip()


def _day(raw: Any) -> str:
    try:
        return date.fromisoformat(str(raw)).isoformat()
    except ValueError:
        raise Invalid("ngày phải dạng YYYY-MM-DD") from None


def _symbols(raw: Any) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_SYMBOLS or not all(isinstance(x, str) and _SYMBOL.fullmatch(x) for x in raw):
        raise Invalid("danh sách mã sai dạng")
    return list(dict.fromkeys(raw))


def _count(raw: Any) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= 100_000:
        raise Invalid("số lượt nhắn sai dạng")
    return raw


def parse(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or not PERSON_KEY_RE.match(str(raw.get("person_key") or "")):
        raise Invalid("person_key sai")
    points = raw.get("points") or []
    if not isinstance(points, list) or len(points) > MAX_POINTS:
        raise Invalid(f"points phải là danh sách ≤ {MAX_POINTS} ý")
    item = {"key": raw["person_key"], "from": _day(raw.get("from")), "to": _day(raw.get("to")),
            "points": [p for p in (_line(x, MAX_POINT) for x in points) if p],
            **{k: _symbols(raw.get(k)) for k in ("holding", "watching", "sold")},
            **{k: _line(raw.get(k), 60) for k in ("risk", "horizon", "satisfaction")},
            **{k: _count(raw.get(k, 0)) for k in ("messages_in", "messages_out")}}
    if item["from"] > item["to"]:
        raise Invalid("khoảng ngày ngược")
    return item


def _blocks(body: str) -> list[tuple[str, str]]:
    """Thân file → [(dòng tiêu đề ##, nội dung cả tiêu đề)]; phần trước tiêu đề ## đầu tiên có tiêu đề rỗng."""
    out: list[list[str]] = [[""]]
    for line in body.replace("\r\n", "\n").split("\n"):
        if line.startswith("## "):
            out.append([line.rstrip()])
        out[-1].append(line)
    return [(b[0], "\n".join(b[1:]).strip()) for b in out]


def render(old: str | None, item: dict[str, Any], label: str, note: str | None) -> str:
    fm, body = split_frontmatter(old or "")
    now = [f"{NOW_HEAD} (đến {item['to']})", ""]
    for head, key in (("Đang nắm", "holding"), ("Quan tâm", "watching"), ("Đã bán", "sold")):
        if item[key]:
            now.append(f"- {head}: {', '.join(item[key])}")
    taste = " · ".join(x for x in (item["risk"], item["horizon"]) if x)
    now += [f"- {head}: {value}" for head, value in (("Khẩu vị", taste), ("Hài lòng", item["satisfaction"])) if value]
    if len(now) == 2:
        now.append("- Chưa có dữ liệu")
    title = f"## {item['from']} → {item['to']}"
    week = "\n".join([title, "", *(f"- {p}" for p in item["points"] or ["Không có điều gì cần nhớ"]),
                      f"- Số lượt nhắn: khách {item['messages_in']}, tôi {item['messages_out']}"])
    weeks, own = {}, []
    for head, text in _blocks(body)[1:]:
        if m := _WEEK.match(head):
            weeks[(m[2], m[1])] = text
        elif not head.startswith(NOW_HEAD):
            own.append(text)
    if old is None or item["points"] or item["messages_in"] or item["messages_out"]:
        weeks[(item["to"], item["from"])] = week
    kept = [weeks[k] for k in sorted(weeks, reverse=True)[:MAX_WEEKS]]
    top = f"# Chăm sóc: {label}\n\n{NOTE}" + (f"\n\nHồ sơ: [[{note}]]" if note else "")
    return join_frontmatter({**fm, "person_key": item["key"]}, "\n\n".join([top, "\n".join(now), *own, *kept]) + "\n")


def _find(vault: Vault, table: AliasTable, key: str, *, strict: bool = False) -> str | None:
    """strict: có file không đọc được thì báo lỗi, đừng kết luận là chưa có."""
    for rel in vault.list_machine(DIR):
        try:
            text, _ = vault.read_machine(rel)
        except VaultError:
            if strict:
                raise
            continue
        mine = str(split_frontmatter(text or "")[0].get("person_key") or "")
        if mine and table.current_key(mine) == key:
            return rel
    return None


def path_for(vault: Vault, table: AliasTable, e: Any) -> str:
    """File đang có của người này, chưa có thì tên sẽ đặt."""
    rel = _find(vault, table, e.key)
    if rel is None:
        stem = safe_filename(e.label, 80)
        rel = f"{DIR}/{stem}{SUFFIX}.md"
        if rel in vault.list_machine(DIR):           # người khác trùng tên thường gọi
            rel = f"{DIR}/{stem} {safe_filename(e.alias, 20)}{SUFFIX}.md"
    return rel


def save(vault: Vault, index: Index, table: AliasTable, raw: Any) -> str:
    """Ghi bản tổng hợp của một người. Trả "saved" | "same"."""
    item = parse(raw)
    e = table.by_key(item["key"])
    if e is None:
        raise Invalid("không có người này trong bảng bí danh")
    item["key"] = e.key
    index.refresh()
    note = index.person_stem(e.key)
    for _ in range(3):                       # chủ vừa sửa trên iPhone giữa lúc đọc và ghi: đọc lại rồi ghép lại
        rel = path_for(vault, table, e)
        old, data = vault.read_machine(rel)
        new = render(old, item, _line(e.label, 80) or e.alias, note)
        if new == old:
            return "same"
        if vault.write_machine(rel, new, message="chăm sóc khách: tổng hợp tuần", expect=data):
            return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")
