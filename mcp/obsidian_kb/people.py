"""Sửa một mục "## …" trong hồ sơ người (dùng chung cho update_person_note và ghi gợi ý đã duyệt)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Any

SECTIONS = ["Thông tin cá nhân", "Phong cách làm việc", "Điểm mạnh / điểm yếu", "Lịch sử hợp tác", "Hoạt động",
            "Chiến lược quan hệ", "Ghi chú"]


def new_dossier(key: str, label: str, names: list[str], today: str) -> tuple[dict[str, Any], str]:
    """Frontmatter + thân hồ sơ mới theo mẫu Người.md (key rỗng → để máy tự gắn mã sau).
    File mang tên `label` nên `aliases` không lặp lại tên đó (lặp → Obsidian gợi ý hai dòng cho một người)."""
    own = unicodedata.normalize("NFC", label).casefold()
    aliases = [n for n in dict.fromkeys(names) if unicodedata.normalize("NFC", n).casefold() != own]
    fm = {"person_key": key or None, "aliases": aliases, "role": "", "birthday": "", "anniversaries": [],
          "updated": today}
    return fm, f"# {label}\n\n" + "".join(f"## {s}\n\n" for s in SECTIONS)


def edit_section(body: str, section: str, fn: Callable[[str], str]) -> str:
    """Thay nội dung mục `## section` (đúng dòng tiêu đề, không "### …" hay "… thêm") bằng fn(nội dung cũ).
    Chưa có mục → thêm cuối thân."""
    head = f"## {section}"
    pat = re.compile(rf"^{re.escape(head)}[ \t]*\r?$", re.M)      # re.M: "$" không khớp trước "\r\n"
    found = pat.search(body)
    if not found:
        body = body.rstrip() + f"\n\n{head}\n\n"
        found = pat.search(body)
    before, after = body[:found.start()], body[found.end():]
    nxt = re.search(r"^## ", after, re.M)
    sect, rest = (after[:nxt.start()], after[nxt.start():]) if nxt else (after, "")
    return before + head + fn(sect) + rest


def append_line(sect: str, line: str) -> str:
    """Thêm "- line" vào cuối nội dung một mục (dòng sau thụt vào)."""
    head = sect.rstrip()                                    # rstrip bỏ cả "\r"
    head = "\n\n" + head.lstrip("\r\n") if head.strip() else "\n"     # luôn một dòng trống sau tiêu đề mục
    return head + "\n- " + line.replace("\n", "\n  ") + "\n\n"


def _norm(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split()).casefold()


def append_once(sect: str, line: str) -> str:
    """Như append_line nhưng bỏ qua khi mục đã có đúng dòng đó (chạy lại / nhập lại không nhân đôi)."""
    want = _norm(line)
    if any(_norm(x.strip()[2:]) == want for x in sect.splitlines() if x.strip().startswith("- ")):
        return sect
    return append_line(sect, line)
