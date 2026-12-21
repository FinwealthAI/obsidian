"""Sửa một mục "## …" trong hồ sơ người (dùng chung cho update_person_note và ghi gợi ý đã duyệt)."""

from __future__ import annotations

import re
from collections.abc import Callable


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
