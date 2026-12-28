"""Sổ tay "Cách đọc thư": mỗi nơi gửi (ngân hàng, công ty chứng khoán…) một ghi chú `03-Policies/_Cách đọc thư/<nơi gửi>.md`, mỗi mẫu thư một mục "## …".

comm-radar che thư, nhờ agy viết, gửi sang đây (POST /internal/mail-guides), rồi đọc lại (…/read) mỗi khi LLM trên máy đọc thư của nơi đó. Obsidian là nơi gốc:
chủ sửa, xoá, viết thêm mục tuỳ ý. Máy chỉ thêm mục chưa có, không sửa hay xoá mục nào.

Vùng máy quản lý (thư mục bắt đầu bằng "_"): không vào chỉ mục, nên không lẫn vào kết quả tra quy trình để trả lời khách. Log chỉ ghi số đếm.
"""

from __future__ import annotations

import re
from typing import Any

from . import care
from .care import Invalid
from .vault import Vault, VaultError, split_frontmatter

DIR = "03-Policies/_Cách đọc thư"
NOTE = ("<!-- Máy viết từ thư đã che tên và số, LLM trên máy đọc lại trước mỗi thư của nơi này. Sửa, xoá, thêm mục tuỳ ý: máy theo bản ở đây.\n"
        "Dòng \"Loại\" và \"Ghi vào ví\" quyết định cách ghi. -->")
LABELS = ("Nhận ra", "Đây là", "Loại", "Ghi vào ví", "Lấy số liệu", "Lưu ý")
MAX_ADD, MAX_TITLE, MAX_LINE, MAX_READ = 6, 90, 320, 6000
_ORG = re.compile(r"[a-z0-9][a-z0-9._&-]{1,79}")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _org(raw: Any) -> str:
    if not isinstance(raw, dict) or not isinstance(raw.get("org"), str) or not _ORG.fullmatch(raw["org"]) or ".." in raw["org"]:
        raise Invalid("nơi gửi sai dạng")
    return raw["org"]


def _path(org: str) -> str:
    return f"{DIR}/{org}.md"


def _titles(text: str) -> set[str]:
    return {re.sub(r"\s*\(\d{1,2}/\d{1,2}/\d{4}\)\s*$", "", x[3:]).strip().casefold() for x in text.split("\n") if x.startswith("## ")}


def parse(raw: Any) -> tuple[str, str, list[tuple[str, list[str]]]]:
    org, add = _org(raw), raw.get("add")
    if not isinstance(add, list) or not 1 <= len(add) <= MAX_ADD:
        raise Invalid(f"add phải là danh sách 1 đến {MAX_ADD} mục")
    day, out = care._day(raw.get("day")), []
    for g in add:
        title = care._line(g.get("title"), MAX_TITLE) if isinstance(g, dict) else ""
        lines = [f"- {k}: {v}" for k in LABELS if (v := care._line(g["lines"].get(k), MAX_LINE))] if title and isinstance(g.get("lines"), dict) else []
        if len(title) < 3 or not lines:
            raise Invalid("mục thiếu tên hoặc nội dung")
        out.append((title, lines))
    return org, f"{day[8:]}/{day[5:7]}/{day[:4]}", out


def save(vault: Vault, raw: Any) -> str:
    """Thêm mục chưa có. Trả "saved" | "same"."""
    org, day, add = parse(raw)
    for _ in range(3):                               # chủ vừa sửa giữa lúc đọc và ghi: đọc lại rồi ghép lại
        old, data = vault.read_machine(_path(org))
        text, have = old if old is not None else f"# Cách đọc thư: {org}\n\n{NOTE}\n", _titles(old or "")
        for title, lines in add:
            if title.casefold() not in have:
                have.add(title.casefold())
                text = text.rstrip("\n") + "\n\n" + "\n".join([f"## {title} ({day})", "", *lines]) + "\n"
        if text == old:
            return "same"
        if vault.write_machine(_path(org), text, message="cách đọc thư", expect=data):
            return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def read(vault: Vault, raw: Any) -> str:
    """Phần chữ của ghi chú để đưa cho LLM trên máy, "" khi chưa có. Dài quá thì chỉ lấy các mục đầu cho vừa, không cắt giữa mục."""
    text, _ = vault.read_machine(_path(_org(raw)))
    body = _COMMENT.sub("", split_frontmatter(text or "")[1])
    out = ""
    for part in re.split(r"(?m)^(?=## )", body)[1:]:
        if len(out) + len(part) > MAX_READ:
            break
        out += part.strip() + "\n\n"
    return out.strip()
