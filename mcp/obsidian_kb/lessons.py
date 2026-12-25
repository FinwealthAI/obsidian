"""Bài học soạn tin: điều máy rút ra khi chủ sửa hay bỏ nháp, để lần sau soạn hợp ý hơn (comm-radar gửi POST /internal/lessons).

- Của một người: mục "## Lưu ý khi soạn" trong `01-People/_Chăm sóc/<tên> (chăm sóc).md`, cùng file với bản tổng hợp tuần (care.py giữ nguyên mục này).
- Của một chủ đề: `04-Me/_Bài học soạn tin/<chủ đề>.md`, chỉ các chủ đề trong SUBJECTS.

Hai nơi đều thuộc vùng máy quản lý: trợ lý / MCP không đọc, chỉ mục không chứa. Obsidian là nơi gốc: chủ sửa, xoá hay tự viết thêm dòng "- …" thì lần soạn
sau theo đúng bản đó. Máy chỉ thêm dòng mới và gỡ đúng dòng chính nó đã ghi, không đụng chữ của chủ. Log chỉ ghi số đếm.
"""

from __future__ import annotations

import re
from typing import Any

from . import care
from .aliases import AliasTable
from .care import Invalid
from .index import PERSON_KEY_RE
from .vault import Vault, VaultError, join_frontmatter, split_frontmatter

HEAD = "## Lưu ý khi soạn"
SUBJECT_DIR = "04-Me/_Bài học soạn tin"
SUBJECTS = ("Thị trường", "Quy trình", "Lịch sử trao đổi", "Trả lời trong chat", "Tin tự soạn", "Nhắc lại", "Sinh nhật", "Chiến dịch", "Chọn chủ đề", "Tin nóng")
NOTE = "<!-- Máy rút ra từ những lần bạn sửa hoặc bỏ nháp, và đọc lại mỗi lần soạn. Sửa, xoá, viết thêm dòng tuỳ ý: máy theo bản ở đây. -->"
MAX_ADD, MAX_REMOVE, MAX_TEXT, MAX_LINES = 5, 12, 200, 40
_DAY = re.compile(r"\s*\((?:học )?\d{1,2}/\d{1,2}/\d{4}\)\s*$")


def _bare(line: str) -> str:
    return _DAY.sub("", line.strip()[2:]).strip()


def _is_line(line: str) -> bool:
    return line.strip().startswith("- ") and len(_bare(line)) >= 3


def parse(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise Invalid("sai dạng")
    key, subject = raw.get("person_key") or "", raw.get("subject") or ""
    if bool(key) == bool(subject) or (key and not PERSON_KEY_RE.match(str(key))) or (subject and subject not in SUBJECTS):
        raise Invalid("cần đúng một trong hai: person_key hoặc subject")
    add, remove = raw.get("add") or [], raw.get("remove") or []
    if not isinstance(add, list) or not isinstance(remove, list) or len(add) > MAX_ADD or len(remove) > MAX_REMOVE:
        raise Invalid("danh sách lưu ý sai dạng")
    day = care._day(raw.get("day"))
    return {"key": key, "subject": subject, "day": f"{day[8:]}/{day[5:7]}/{day[:4]}", "add": [t for t in (care._line(x, MAX_TEXT) for x in add) if len(t) >= 3],
            "remove": {t for t in (care._line(x, MAX_TEXT) for x in remove) if t}}


def _split(body: str) -> tuple[list[str], list[str], list[str]]:
    """(các dòng trước mục, các dòng trong mục, các dòng sau mục). Chưa có mục thì phần giữa trống."""
    lines = body.replace("\r\n", "\n").split("\n")
    start = next((n for n, x in enumerate(lines) if x.strip() == HEAD), None)
    if start is None:
        return lines, [], []
    end = next((n for n in range(start + 1, len(lines)) if re.match(r"#{1,2} ", lines[n])), len(lines))
    return lines[:start], lines[start + 1:end], lines[end:]


def lines_of(text: str | None) -> list[str]:
    """Các lưu ý trong một ghi chú, mới nhất trước, không kèm ngày. Tính cả dòng chủ tự viết."""
    return [t for x in _split(split_frontmatter(text or "")[1])[1] if _is_line(x) and (t := care._line(_bare(x), MAX_TEXT))][:MAX_LINES]


def _edit(body: str, item: dict[str, Any]) -> str:
    before, inside, after = _split(body)
    kept = [x for x in inside if x.strip() != NOTE and not (_is_line(x) and _bare(x) in item["remove"])]
    have = {_bare(x) for x in kept if _is_line(x)}
    new = [f"- {t} ({item['day']})" for t in dict.fromkeys(item["add"]) if t not in have]
    section = [HEAD, "", NOTE, "", *new, *"\n".join(kept).strip("\n").split("\n")]
    if not after:                                    # lần đầu ở ghi chú của khách: đặt trước các tuần cũ cho dễ thấy
        at = next((n for n, x in enumerate(before) if care._WEEK.match(x)), len(before)) if not inside else len(before)
        before, after = before[:at], before[at:]
    parts = ("\n".join(p).strip("\n") for p in (before, section, after))
    return "\n\n".join(p for p in parts if p) + "\n"


def _place(vault: Vault, table: AliasTable, item: dict[str, Any]) -> tuple[str, str]:
    """(đường dẫn, phần đầu nếu phải lập file mới)."""
    if item["subject"]:
        return f"{SUBJECT_DIR}/{item['subject']}.md", f"# Bài học soạn tin: {item['subject']}"
    e = table.by_key(item["key"])
    if e is None:
        raise Invalid("không có người này trong bảng bí danh")
    item["key"] = e.key
    return care.path_for(vault, table, e), f"# Chăm sóc: {care._line(e.label, 80) or e.alias}\n\n{care.NOTE}"


def save(vault: Vault, table: AliasTable, raw: Any) -> str:
    """Thêm và gỡ lưu ý của một người hoặc một chủ đề. Trả "saved" | "same"."""
    item = parse(raw)
    for _ in range(3):                               # chủ vừa sửa giữa lúc đọc và ghi: đọc lại rồi ghép lại
        rel, top = _place(vault, table, item)
        old, data = vault.read_machine(rel)
        if old is None and not item["add"]:
            return "same"
        fm, body = split_frontmatter(old) if old is not None else ({"person_key": item["key"]} if item["key"] else {}, top)
        body = _edit(body, item)
        new = join_frontmatter(fm, body) if fm else body
        if new == old:
            return "same"
        if vault.write_machine(rel, new, message="bài học soạn tin", expect=data):
            return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def read(vault: Vault, table: AliasTable, *, key: str = "", subject: str = "") -> list[str] | None:
    """Lưu ý để soạn nháp; chưa có ghi chú thì rỗng. None = kho đang bận, không đọc được: bên hỏi không được hiểu là chủ đã xoá."""
    try:
        rel = f"{SUBJECT_DIR}/{subject}.md" if subject in SUBJECTS else care._find(vault, table, key, strict=True) if key else None
        return lines_of(vault.read_machine(rel)[0]) if rel else []
    except VaultError:
        return None

