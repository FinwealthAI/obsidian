"""Ngày quan trọng trong hồ sơ người (01-People): frontmatter `birthday` và `anniversaries`.

Chủ gõ trên iPhone kiểu Việt Nam: `birthday: 12/05/1990` hoặc `12/05` (ngày/tháng); YAML tự đổi `1990-05-12` thành
date nên cũng nhận. `anniversaries`: danh sách "DD/MM: mô tả" hoặc "DD/MM/YYYY: mô tả" (hoặc {date, note}).
Kết quả KHÔNG có năm / tuổi (suy ngược ra năm sinh): chỉ ngày/tháng và số ngày còn lại.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

_DMY = re.compile(r"^\s*(\d{1,2})\s*[/.-]\s*(\d{1,2})(?:\s*[/.-]\s*(\d{4}))?\s*$")
_YMD = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")
# YYYY-MM-DD trước; DD/MM[/YYYY] không cho khoảng trắng quanh "-" để không nuốt gạch nối của phần mô tả
_ANNIV = re.compile(r"^\s*(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{4})?)\s*[:\-–—]?\s*(.*)$")


def month_day(value: Any) -> tuple[int, int] | None:
    """'12/05', '12/05/1990', '1990-05-12', date → (tháng, ngày); sai → None."""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.month, value.day
    s = str(value or "")
    if m := _YMD.match(s):
        mo, d = int(m[2]), int(m[3])
    elif m := _DMY.match(s):
        d, mo = int(m[1]), int(m[2])
    else:
        return None
    try:
        date(2000, mo, d)          # 2000 nhuận: 29/02 hợp lệ
    except ValueError:
        return None
    return mo, d


def days_until(md: tuple[int, int], today: date) -> int:
    mo, d = md
    for year in (today.year, today.year + 1, today.year + 2):
        try:
            nxt = date(year, mo, d)
        except ValueError:          # 29/02 năm không nhuận → tính 28/02
            nxt = date(year, 2, 28)
        if nxt >= today:
            return (nxt - today).days
    return 9999


def anniversaries(value: Any) -> list[tuple[tuple[int, int], str]]:
    items = value if isinstance(value, list) else [value] if value else []
    out = []
    for it in items:
        if isinstance(it, dict) and "date" in it:
            md, note = month_day(it.get("date")), str(it.get("note") or it.get("mô tả") or "")
        elif isinstance(it, dict):
            # "- 20/10: ngày cưới" không ngoặc kép → YAML đọc thành {"20/10": "ngày cưới"} (khoá có thể là date)
            for k, v in it.items():
                md = month_day(k)
                if md:
                    out.append((md, " ".join(str(v or "").split())[:120]))
            continue
        else:
            m = _ANNIV.match(str(it if not isinstance(it, date) else it.isoformat()))
            md, note = (month_day(m[1]), m[2]) if m else (month_day(it), "")
        if md:
            out.append((md, " ".join(note.split())[:120]))
    return out


def upcoming(fm: dict[str, Any], today: date, days: int) -> list[dict[str, Any]]:
    """Các ngày trong `days` ngày tới của một hồ sơ: [{kind, day "DD/MM", in_days, note}]."""
    out = []
    bd = month_day(fm.get("birthday"))
    if bd:
        n = days_until(bd, today)
        if n <= days:
            out.append({"kind": "sinh nhật", "day": f"{bd[1]:02d}/{bd[0]:02d}", "in_days": n, "note": ""})
    for md, note in anniversaries(fm.get("anniversaries")):
        n = days_until(md, today)
        if n <= days:
            out.append({"kind": "kỷ niệm", "day": f"{md[1]:02d}/{md[0]:02d}", "in_days": n, "note": note})
    return out


def birthday_keys(people: Iterable[tuple[str, dict[str, Any]]], today: date) -> dict[str, list[str]]:
    """{"today": mã người có sinh nhật hôm nay, "known": mã người đã ghi ngày sinh}. Sinh 29/02, năm không nhuận: 28/02."""
    got = {key: days_until(day, today) for key, fm in people if key and (day := month_day(fm.get("birthday")))}
    return {"today": sorted(k for k, n in got.items() if n == 0), "known": sorted(got)}
