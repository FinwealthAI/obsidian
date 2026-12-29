"""Quy trình của comm-radar, mỗi luồng một ghi chú: trích việc (chat riêng, nhóm, email, mail công ty…) ở `04-Me/_Cách trích việc/<tên luồng>.md`,
chăm sóc khách (đọc tin khách, soạn nháp, chọn chủ đề, tin nóng…) ở `04-Me/_Cách chăm sóc khách/<tên luồng>.md` (`"area": "care"` trong lời gọi).

comm-radar gửi bản gốc sang một lần (POST /internal/flow-rules/seed), rồi cứ vài phút đọc lại cả thư mục (…/read) để đưa vào câu hỏi cho LLM trên máy.
Obsidian là nơi gốc: chủ sửa, xoá, viết thêm dòng tuỳ ý. Hằng ngày agy rút điều cần viết thêm hay sửa từ cách chủ xử lý việc (…/edit): dòng sửa chỉ được thay
khi còn y nguyên từng chữ, nên dòng chủ đã sửa hay đã xoá thì máy không đụng vào. Mỗi lần máy sửa có một dòng trong `_Nhật ký sửa`.

Vùng máy quản lý (thư mục bắt đầu bằng "_"): không vào chỉ mục, trợ lý / MCP không đọc. Log của dịch vụ chỉ ghi trạng thái.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from typing import Any

from . import care
from .care import Invalid
from .vault import Vault, VaultError, split_frontmatter

DIR = "04-Me/_Cách trích việc"
DIRS = {"": DIR, "care": "04-Me/_Cách chăm sóc khách"}
WHAT = {"": "cách trích việc", "care": "cách chăm sóc"}      # chữ trong lịch sử sao lưu và log
LOG = "_Nhật ký sửa"
LEARNED = "## Rút từ cách TÔI xử lý (trái với dòng ở trên thì theo dòng ở đây)"
NOTE = ("<!-- LLM trên máy đọc ghi chú này mỗi lần trích việc. Sửa, xoá, thêm dòng tuỳ ý, vài phút sau máy theo bản ở đây; mỗi ý một dòng.\n"
        "Chữ như commitment=\"confirmed\" là tên ô máy điền, sửa câu thì giữ nguyên chữ đó. {tên TÔI} là các tên gọi của bạn.\n"
        "Xoá cả ghi chú thì máy viết lại bản gốc. Đừng đổi tên ghi chú. -->")
CARE_NOTE = ("<!-- Máy đọc ghi chú này mỗi lần làm việc này. Sửa, xoá, thêm dòng tuỳ ý, vài phút sau máy theo bản ở đây; mỗi ý một dòng.\n"
             "Chữ tiếng Anh như wants_decision, holding là tên ô máy điền, sửa câu thì giữ nguyên chữ đó. TÔI là bạn, KHÁCH là khách của bạn.\n"
             "Đừng ghi tên khách: dòng có tên người thì máy không gửi cho AI ngoài. Xoá cả ghi chú thì máy viết lại bản gốc. Đừng đổi tên ghi chú. -->")
LOG_NOTE = "<!-- Mỗi lần máy tự sửa một quy trình thì ghi ở đây, mới nhất ở trên. Không ưng thì sửa thẳng trong ghi chú của luồng đó, máy không viết lại. -->"
MAX_LINES, MAX_LINE, MAX_READ, MAX_LOG, MAX_ENTRIES = 80, 1200, 9000, 300, 300
_TITLE = re.compile(r"[^\W_][\w ,-]{1,58}[^\W_]")
_COMMENT = re.compile(r"<!--.*?-->|%%.*?%%", re.S)       # chú thích HTML và chú thích của Obsidian (Ctrl+/)

log = logging.getLogger("obsidian_kb.rules")


def _title(raw: Any) -> str:
    title = unicodedata.normalize("NFC", raw["title"]) if isinstance(raw, dict) and isinstance(raw.get("title"), str) else ""
    if not _TITLE.fullmatch(title):
        raise Invalid("tên luồng sai dạng")
    return title


def _area(raw: Any) -> str:
    area = raw.get("area", "") if isinstance(raw, dict) else ""
    if not isinstance(area, str) or area not in DIRS:
        raise Invalid("area không có")
    return area


def _path(title: str, area: str = "") -> str:
    return f"{DIRS[area]}/{title}.md"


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
    title, area, lines = _title(raw), _area(raw), raw.get("lines")
    if not isinstance(lines, list) or len(lines) > MAX_LINES or not any(line_of(x) for x in lines):
        raise Invalid(f"lines phải là danh sách tối đa {MAX_LINES} dòng")
    old, _ = vault.read_machine(_path(title, area))
    if old is not None:
        return "same"
    about = care._line(raw.get("about"), 200)
    text = "\n".join([f"# {title}", "", CARE_NOTE if area == "care" else NOTE, "", *([f"<!-- {about} -->", ""] if about else []), *(line_of(x) for x in lines)]).rstrip() + "\n"
    if vault.write_machine(_path(title, area), text, message=f"{WHAT[area]}: bản gốc", expect=None):
        return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def _live(text: str) -> list[str | None]:
    """Từng dòng của ghi chú như máy đọc: đã bỏ chú thích, chuẩn hoá dấu. None = dòng không có tác dụng (phần đầu file, tên ghi chú, dòng nằm trong chú thích)."""
    body = split_frontmatter(text)[1]
    lead = text[:len(text) - len(body)].count("\n") if text.endswith(body) else 0
    blank = _COMMENT.sub(lambda m: "\0" + "\n\0" * m[0].count("\n"), body).split("\n")
    out: list[str | None] = [None] * lead
    titled = False
    for x in blank:
        x, touched = unicodedata.normalize("NFC", x.replace("\0", "")).rstrip(), "\0" in x
        name = not titled and bool(re.match(r"# ", x))
        titled = titled or bool(x.strip())                # chỉ dòng "# …" đầu tiên là tên ghi chú
        out.append(None if name or touched and not x.strip() else x)
    return out


def _add_at(rows: list[str | None], after: str, before: str) -> int | None:
    """Chỗ chèn dòng mới: ngay sau dòng `after`, không còn dòng đó thì ngay trước `before`; không nêu cả hai thì cuối mục LEARNED. None = không có chỗ."""
    if after or before:
        return next((n + 1 for n, x in enumerate(rows) if after and x == after), next((n for n, x in enumerate(rows) if before and x == before), None))
    head = next((n for n, x in enumerate(rows) if x == LEARNED), None)
    if head is None:
        return None
    end = next((n for n in range(head + 1, len(rows)) if re.match(r"#{1,2} ", rows[n] or "")), len(rows))
    while end > head + 1 and not (rows[end - 1] or "").strip():
        end -= 1
    return end


def edit(vault: Vault, raw: Any) -> str:
    """{"title", "old", "text", "after", "before", "why", "day"}. old + text = thay dòng; chỉ old = bỏ dòng; chỉ text = thêm dòng (sau `after`, trước `before`, hoặc cuối
    mục máy học). Trả "saved" | "same" | "gone" (không còn đúng dòng cũ, không còn ghi chú hay ghi chú trống: chủ đã sửa, để yên)."""
    title, area, day = _title(raw), _area(raw), care._day(raw.get("day"))
    old, text, after, before = (line_of(raw.get(k)) for k in ("old", "text", "after", "before"))
    why = care._line(raw.get("why"), MAX_LOG)
    if not old and not text:
        raise Invalid("không có gì để sửa")
    for _ in range(3):                               # chủ vừa sửa giữa lúc đọc và ghi: đọc lại
        now, data = vault.read_machine(_path(title, area))
        if now is None:
            return "gone"
        now = now.rstrip("\n")
        rows, live = now.split("\n"), _live(now)
        if not any((x or "").strip() for x in live):
            return "gone"
        have = bool(text) and text in live
        if old:
            at = next((n for n, x in enumerate(live) if x == old), None)
            if at is None:
                return "same" if have else "gone"
            if old == text:
                return "same"
            rows[at:at + 1] = [text] if text and not have else []      # dòng mới đã có sẵn chỗ khác: chỉ còn việc bỏ dòng cũ
        elif have:
            return "same"
        else:
            at = _add_at(live, after, before)
            if at is None and (after or before):
                return "gone"
            rows[len(rows) if at is None else at:len(rows) if at is None else at] = ["", LEARNED, "", text] if at is None else [text]
        if vault.write_machine(_path(title, area), "\n".join(rows) + "\n", message=f"{WHAT[area]}: máy sửa", expect=data):
            if why:
                _log(vault, area, title, day, old, text, why)
            return "saved"
    raise VaultError("ghi chú đang được sửa, thử lại sau")


def _log(vault: Vault, area: str, title: str, day: str, old: str, text: str, why: str) -> None:
    """Nhật ký chỉ để chủ xem: không ghi được thì thôi, quy trình đã sửa xong."""
    entry = [f"## {day[8:]}/{day[5:7]}/{day[:4]}: {title}", "", *([f"- Trước: {old.strip().lstrip('- ')}"] if old else []),
             *([f"- {'Sau' if old else 'Thêm'}: {text.strip().lstrip('- ')}"] if text else ["- Bỏ dòng này"]), f"- Vì sao: {why}"]
    head = f"# Nhật ký sửa\n\n{LOG_NOTE}\n"
    try:
        for _ in range(3):
            now, data = vault.read_machine(_path(LOG, area))
            parts = re.split(r"(?m)^(?=## )", now if now is not None else head)
            want = "\n\n".join(x.strip("\n") for x in [parts[0], "\n".join(entry), *parts[1:MAX_ENTRIES]]) + "\n"
            if vault.write_machine(_path(LOG, area), want, message=f"{WHAT[area]}: nhật ký", expect=data):
                return
    except VaultError:
        log.warning("%s: không ghi được nhật ký", WHAT[area])


def _head(lines: list[str], room: int) -> list[str]:
    """Các dòng đầu vừa `room` chữ; riêng dòng đầu tiên mà quá dài thì cắt ở khoảng trắng, không bỏ trắng cả ghi chú."""
    out, used = [], 0
    for x in lines:
        used += len(x) + 1
        if used > room:
            return out or [x[:max(room - 1, 0)].rsplit(" ", 1)[0]]
        out.append(x)
    return out


def read(vault: Vault, raw: Any) -> dict[str, str]:
    """{tên luồng: phần chữ} của mọi ghi chú, đã bỏ chú thích và tên ghi chú. Dài quá thì lấy các dòng đầu và mục máy học cho vừa. Ghi chú nào hỏng thì bỏ qua ghi chú đó."""
    out, area = {}, _area(raw)
    for rel in vault.list_machine(DIRS[area]):
        title = rel.rsplit("/", 1)[1][:-3]
        if title == LOG:
            continue
        try:
            text, _ = vault.read_machine(rel)
        except VaultError:
            log.warning("%s: một ghi chú không đọc được", WHAT[area])
            continue
        body = [x for x in _live(text or "") if x is not None]
        at = body.index(LEARNED) if LEARNED in body else len(body)
        tail = _head(body[at:], MAX_READ // 2) if at < len(body) else []
        out[title] = "\n".join([*_head(body[:at], MAX_READ - sum(len(x) + 1 for x in tail)), *tail]).strip("\n")
    return out
