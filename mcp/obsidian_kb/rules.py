"""Quy trình trích việc: mỗi luồng của comm-radar (chat riêng, nhóm, email, mail công ty…) một ghi chú `04-Me/_Cách trích việc/<tên luồng>.md`.

comm-radar gửi bản gốc sang một lần (POST /internal/flow-rules/seed), rồi cứ vài phút đọc lại cả thư mục (…/read) để đưa vào câu hỏi cho LLM trên máy.
Obsidian là nơi gốc: chủ sửa, xoá, viết thêm dòng tuỳ ý. Hằng ngày agy rút điều cần viết thêm hay sửa từ cách chủ xử lý việc (…/edit): dòng sửa chỉ được thay
khi còn y nguyên từng chữ, nên dòng chủ đã sửa hay đã xoá thì máy không đụng vào. Mỗi lần máy sửa có một dòng trong `_Nhật ký sửa`.

Vùng máy quản lý (thư mục bắt đầu bằng "_"): không vào chỉ mục, trợ lý / MCP không đọc. Log của dịch vụ chỉ ghi trạng thái.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from . import care
from .care import Invalid
from .vault import Vault, VaultError, split_frontmatter

DIR = "04-Me/_Cách trích việc"
LOG = "_Nhật ký sửa"
LEARNED = "## Rút từ cách TÔI xử lý (trái với dòng ở trên thì theo dòng ở đây)"
NOTE = ("<!-- LLM trên máy đọc ghi chú này mỗi lần trích việc. Sửa, xoá, thêm dòng tuỳ ý, vài phút sau máy theo bản ở đây; mỗi ý một dòng.\n"
        "Chữ như commitment=\"confirmed\" là tên ô máy điền, sửa câu thì giữ nguyên chữ đó. {tên TÔI} là các tên gọi của bạn.\n"
        "Xoá cả ghi chú thì máy viết lại bản gốc. Đừng đổi tên ghi chú. -->")
LOG_NOTE = "<!-- Mỗi lần máy tự sửa một quy trình thì ghi ở đây, mới nhất ở trên. Không ưng thì sửa thẳng trong ghi chú của luồng đó, máy không viết lại. -->"
MAX_LINES, MAX_LINE, MAX_READ, MAX_LOG = 80, 1200, 9000, 300
_TITLE = re.compile(r"[^\W_][\w ,-]{1,58}[^\W_]")
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def _title(raw: Any) -> str:
    title = unicodedata.normalize("NFC", raw["title"]) if isinstance(raw, dict) and isinstance(raw.get("title"), str) else ""
    if not _TITLE.fullmatch(title):
        raise Invalid("tên luồng sai dạng")
    return title


def _path(title: str) -> str:
    return f"{DIR}/{title}.md"


def line_of(raw: Any) -> str:
    """Một dòng, giữ thụt đầu dòng và dấu gạch; bỏ thứ phá được ghi chú. Dòng đề mục (#) chỉ máy đặt nên bị bỏ dấu."""
    text = unicodedata.normalize("NFC", raw if isinstance(raw, str) else "")
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    for bad in ("<!--", "-->", "%%", "[[", "]]", "`", "<%", "%>"):
        text = text.replace(bad, " ")
    body = text.strip().lstrip("#").strip()
    return (" " * min(len(text) - len(text.lstrip(" ")), 4) + body)[:MAX_LINE] if body else ""


def seed(vault: Vault, raw: Any) -> str:
    """Tạo ghi chú khi chưa có. Trả "saved" | "same"."""
    title, lines = _title(raw), raw.get("lines")
    if not isinstance(lines, list) or len(lines) > MAX_LINES or not any(line_of(x) for x in lines):
        raise Invalid(f"lines phải là danh sách tối đa {MAX_LINES} dòng")
    old, _ = vault.read_machine(_path(title))
    if old is not None:
        return "same"
    about = care._line(raw.get("about"), 200)
    text = "\n".join([f"# {title}", "", NOTE, "", *([f"<!-- {about} -->", ""] if about else []), *(line_of(x) for x in lines)]).rstrip() + "\n"
    if vault.write_machine(_path(title), text, message="cách trích việc: bản gốc", expect=None):
        return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def _add_at(rows: list[str], after: str) -> int | None:
    """Chỗ chèn dòng mới: ngay sau dòng `after`, không có `after` thì cuối mục LEARNED (chưa có mục thì None)."""
    if after:
        return next((n + 1 for n, x in enumerate(rows) if x.rstrip() == after), None)
    head = next((n for n, x in enumerate(rows) if x.rstrip() == LEARNED), None)
    if head is None:
        return None
    end = next((n for n in range(head + 1, len(rows)) if re.match(r"#{1,2} ", rows[n])), len(rows))
    while end > head + 1 and not rows[end - 1].strip():
        end -= 1
    return end


def edit(vault: Vault, raw: Any) -> str:
    """{"title", "old", "text", "after", "why", "day"}. old + text = thay dòng; chỉ old = bỏ dòng; chỉ text = thêm dòng (sau `after`, hoặc cuối mục máy học).
    Trả "saved" | "same" | "gone" (không còn đúng dòng cũ hay không còn ghi chú: chủ đã sửa, để yên)."""
    title, day = _title(raw), care._day(raw.get("day"))
    old, text, after, why = line_of(raw.get("old")), line_of(raw.get("text")), line_of(raw.get("after")), care._line(raw.get("why"), MAX_LOG)
    if not old and not text:
        raise Invalid("không có gì để sửa")
    for _ in range(3):                               # chủ vừa sửa giữa lúc đọc và ghi: đọc lại
        now, data = vault.read_machine(_path(title))
        if now is None:
            return "gone"
        rows = now.rstrip("\n").split("\n")
        if text and any(x.rstrip() == text for x in rows):
            return "same"
        if old:
            at = next((n for n, x in enumerate(rows) if x.rstrip() == old), None)
            if at is None:
                return "gone"
            rows[at:at + 1] = [text] if text else []
        else:
            at = _add_at(rows, after)
            if at is None and after:
                return "gone"
            rows[at if at is not None else len(rows):at if at is not None else len(rows)] = [text] if at is not None else ["", LEARNED, "", text]
        if vault.write_machine(_path(title), "\n".join(rows) + "\n", message="cách trích việc: máy sửa", expect=data):
            if why:
                _log(vault, title, day, old, text, why)
            return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def _log(vault: Vault, title: str, day: str, old: str, text: str, why: str) -> None:
    """Nhật ký chỉ để chủ xem: không ghi được thì thôi, quy trình đã sửa xong."""
    entry = [f"## {day[8:]}/{day[5:7]}/{day[:4]}: {title}", "", *([f"- Trước: {old.strip().lstrip('- ')}"] if old else []),
             *([f"- {'Sau' if old else 'Thêm'}: {text.strip().lstrip('- ')}"] if text else ["- Bỏ dòng này"]), f"- Vì sao: {why}"]
    head = f"# Nhật ký sửa\n\n{LOG_NOTE}\n"
    for _ in range(3):
        now, data = vault.read_machine(_path(LOG))
        parts = re.split(r"(?m)^(?=## )", now if now is not None else head, maxsplit=1)
        want = parts[0].rstrip("\n") + "\n\n" + "\n".join(entry) + "\n" + (f"\n{parts[1]}" if len(parts) > 1 else "")
        if vault.write_machine(_path(LOG), want, message="cách trích việc: nhật ký", expect=data):
            return


def read(vault: Vault, raw: Any) -> dict[str, str]:
    """{tên luồng: phần chữ} của mọi ghi chú, đã bỏ chú thích và tên ghi chú. Dài quá thì lấy các dòng đầu cho vừa, không cắt giữa dòng."""
    out = {}
    for rel in vault.list_machine(DIR):
        title = rel.rsplit("/", 1)[1][:-3]
        if title == LOG:
            continue
        text, _ = vault.read_machine(rel)
        body, used = [], 0
        for x in _COMMENT.sub("", split_frontmatter(text or "")[1]).split("\n"):
            if re.match(r"# ", x):
                continue
            used += len(x) + 1
            if used > MAX_READ:
                break
            body.append(x.rstrip())
        out[title] = "\n".join(body).strip("\n")
    return out
