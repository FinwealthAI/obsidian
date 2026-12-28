"""Sổ tay "Cách đọc thư": mỗi nơi gửi (ngân hàng, công ty chứng khoán…) một ghi chú `04-Me/_Cách đọc thư/<nơi gửi>.md`, mỗi mẫu thư một mục "## …".

comm-radar che thư, nhờ agy viết, gửi sang đây (POST /internal/mail-guides), rồi đọc lại (…/read) mỗi khi LLM trên máy đọc thư của nơi đó. Obsidian là nơi gốc:
chủ sửa, xoá, viết thêm mục tuỳ ý. Máy chỉ thêm mục chưa có, không sửa hay xoá mục nào. Chủ đổi loại nhiều lần trên Ví thì máy nối một dòng "Bạn đã sửa"
vào cuối mục đó (POST …/fix); mục chủ đã xoá hay đổi tên thì thôi.

Vùng máy quản lý (thư mục bắt đầu bằng "_"): không vào chỉ mục, trợ lý / MCP không đọc. 03-Policies chỉ dành cho công việc (chủ quyết 28/12/2026). Log chỉ ghi số đếm.
"""

from __future__ import annotations

import re
from typing import Any

from . import care
from .care import Invalid
from .vault import Vault, VaultError, split_frontmatter

DIR = "04-Me/_Cách đọc thư"
OLD_DIR = "03-Policies/_Cách đọc thư"         # chỗ cũ, dùng vài giờ ngày 28/12/2026: gặp là chuyển sang DIR
NOTE = ("<!-- Máy viết từ thư đã che tên và số, LLM trên máy đọc lại trước mỗi thư của nơi này. Sửa, xoá, thêm mục tuỳ ý: máy theo bản ở đây.\n"
        "Dòng \"Loại\" và \"Ghi vào ví\" quyết định cách ghi. -->")
LABELS = ("Nhận ra", "Đây là", "Loại", "Ghi vào ví", "Lấy số liệu", "Lưu ý")
FIX = "Bạn đã sửa"
MAX_ADD, MAX_TITLE, MAX_LINE, MAX_READ = 6, 90, 320, 6000
_ORG = re.compile(r"[a-z0-9][a-z0-9._&-]{1,79}")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _org(raw: Any) -> str:
    if not isinstance(raw, dict) or not isinstance(raw.get("org"), str) or not _ORG.fullmatch(raw["org"]) or ".." in raw["org"]:
        raise Invalid("nơi gửi sai dạng")
    return raw["org"]


def _path(org: str) -> str:
    return f"{DIR}/{org}.md"


def _title(line: str) -> str:
    """Tên mục từ dòng "## tên (ngày)", để so."""
    return re.sub(r"\s*\(\d{1,2}/\d{1,2}/\d{4}\)\s*$", "", line[3:]).strip().casefold()


def _titles(text: str) -> set[str]:
    return {_title(x) for x in text.split("\n") if x.startswith("## ")}


def _sections(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"(?m)^(?=## )", text)[1:]]


def move_old(vault: Vault) -> None:
    """Chuyển ghi chú ở chỗ cũ sang DIR, giữ nguyên chữ chủ đã sửa. Chỗ mới đã có thì chỉ thêm mục còn thiếu. Ghi chỗ mới xong mới xoá chỗ cũ."""
    for rel in vault.list_machine(OLD_DIR):
        dest = f"{DIR}/{rel.rsplit('/', 1)[1]}"
        (text, data), (new, had) = vault.read_machine(rel), vault.read_machine(dest)
        if text is None:
            continue
        more = [p for p in _sections(text) if not _titles(p) <= _titles(new or "")]
        want = text if new is None else "\n\n".join([new.rstrip("\n"), *more]) + "\n" if more else new
        if want != new and not vault.write_machine(dest, want, message="cách đọc thư: chuyển sang 04-Me", expect=had):
            continue                                 # chủ vừa sửa: lượt sau làm lại
        vault.remove_machine(rel, message="cách đọc thư: chuyển sang 04-Me", expect=data)
    try:
        (vault.root / OLD_DIR).rmdir()
    except OSError:                                  # không có, hoặc còn tệp của chủ
        pass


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
    move_old(vault)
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


def fix(vault: Vault, raw: Any) -> str:
    """Nối dòng "- Bạn đã sửa: …" vào cuối mục `title`. Trả "saved" | "same" | "gone" (chủ đã xoá hay đổi tên mục: không viết lại)."""
    org = _org(raw)
    title, text, day = care._line(raw.get("title"), MAX_TITLE).casefold(), care._line(raw.get("text"), MAX_LINE), care._day(raw.get("day"))
    if len(title) < 3 or len(text) < 3:
        raise Invalid("thiếu tên mục hoặc nội dung")
    move_old(vault)
    line = f"- {FIX}: {text}"
    for _ in range(3):
        old, data = vault.read_machine(_path(org))
        rows = (old or "").split("\n")
        at = next((n for n, x in enumerate(rows) if x.startswith("## ") and _title(x) == title), None)
        if at is None:
            return "gone"
        end = next((n for n in range(at + 1, len(rows)) if re.match(r"#{1,2} ", rows[n])), len(rows))
        if any(x.startswith(line) for x in rows[at:end]):
            return "same"
        while not rows[end - 1].strip():
            end -= 1
        rows[end:end] = [*([""] if end == at + 1 else []), f"{line} ({day[8:]}/{day[5:7]}/{day[:4]})"]
        if vault.write_machine(_path(org), "\n".join(rows), message="cách đọc thư: chủ đã sửa", expect=data):
            return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def read(vault: Vault, raw: Any) -> str:
    """Phần chữ của ghi chú để đưa cho LLM trên máy, "" khi chưa có. Dài quá thì chỉ lấy các mục đầu cho vừa, không cắt giữa mục."""
    org = _org(raw)
    move_old(vault)
    text, _ = vault.read_machine(_path(org))
    body = _COMMENT.sub("", split_frontmatter(text or "")[1])
    out = ""
    for part in _sections(body):
        if len(out) + len(part) > MAX_READ:
            break
        out += part + "\n\n"
    return out.strip()
