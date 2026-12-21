"""Che tên khi ĐỌC ra MCP, đổi ngược khi GHI vào vault.

Đọc (mask), theo thứ tự:
  1. mã người `ng-…` (frontmatter, tên file 01-People) → mã bí danh hiện tại (`NG-…`); không có trong bảng → [mã người].
     central-brain chỉ biết NG-…, không bao giờ thấy ng-….
  2. wikilink `[[đích|nhãn]]` → chữ của nhãn (hoặc đích) đã che.
  3. email, SĐT trong bảng → bí danh; email, SĐT còn lại → [EMAIL] / [SĐT].
  4. tên trong bảng (names, display, tên dài trước) → bí danh. Tên KHÔNG có trong bảng đi nguyên văn (quyết định của chủ,
     cùng quy tắc chung của 4 dự án).
  5. số giấy tờ 12 số, số tài khoản và ngày sinh sau từ khoá → nhãn.
Ghi (unmask): mã hiện tại và bí danh cũ → tên thường gọi; người đã có hồ sơ trong 01-People → `[[tên-file|Tên]]`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from .aliases import AliasTable

KEY_RE = re.compile(r"\bng-[0-9a-f]{12}\b")
LINK_RE = re.compile(r"\[\[([^\]\|\n]+)(?:\|([^\]\n]+))?\]\]")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
# (?<![\d.,]): "12.000.000.000 đồng" không thành SĐT (phần "000.000.000" đứng sau dấu chấm)
PHONE_RE = re.compile(r"(?<![\d.,])(?:\+?84|0)(?:[\s.-]?\d){8,10}(?![\d]|[.,]\d)")
ID12_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
ACCOUNT_RE = re.compile(r"(?i)\b(stk|số\s*tài\s*khoản|so\s*tai\s*khoan|tài\s*khoản\s*số|account\s*(?:no|number)"
                        r"|(?:số\s*|so\s*)?tk(?:\s*số|\s*so)?)"
                        r"(\s*[:：.]?\s*)\d[\d\s.-]{4,24}\d")
DOB_RE = re.compile(r"(?i)\b(ngày\s*sinh|sinh\s*ngày|sinh\s*nhật|năm\s*sinh|date\s*of\s*birth|dob)"
                    r"(\s*[:：]?\s*)(\d{1,2}[/.-]\d{1,2}(?:[/.-]\d{2,4})?|\d{4})")
# số giấy tờ đứng sau từ khoá (kể cả có dấu cách / chấm, CMND 9 số, hộ chiếu chữ + số)
DOC_RE = re.compile(r"(?i)\b(cccd|cmnd|căn\s*cước(?:\s*công\s*dân)?|can\s*cuoc|chứng\s*minh(?:\s*nhân\s*dân|\s*thư)?"
                    r"|hộ\s*chiếu|ho\s*chieu|passport|bhyt|bảo\s*hiểm\s*y\s*tế)(\s*(?:số|so|no\.?|:|：)?\s*)"
                    r"[A-Za-z]{0,2}\d[\d\s.-]{5,16}\d")
_B = r"(?<![\w])"   # ranh giới chữ cho tên tiếng Việt (\b của re chạy đúng với Unicode, nhưng cần cả hai phía)
_E = r"(?![\w])"


# khoá frontmatter nhạy cảm (đã bỏ dấu, chữ thường, _ thay khoảng trắng / gạch) → nhãn thay CẢ giá trị
SENSITIVE_KEYS = [
    ("[SỐ TÀI KHOẢN]", re.compile(r"(^|_)(stk|so_tai_khoan|tai_khoan|account|bank_account|iban)($|_)")),
    ("[NGÀY SINH]", re.compile(r"birth|(^|_)(dob|ngay_sinh|nam_sinh|sinh_nhat|ns)($|_)")),
    ("[SỐ GIẤY TỜ]", re.compile(r"(^|_)(cccd|cmnd|can_cuoc|passport|ho_chieu|giay_to|id_number|bhyt|ma_benh_nhan)($|_)")),
    ("[SĐT]", re.compile(r"(^|_)(sdt|so_dien_thoai|dien_thoai|phone|tel|mobile|zalo)($|_)")),
    ("[EMAIL]", re.compile(r"(^|_)(email|e_mail|mail|gmail)($|_)")),
]


def _fold_key(key: str) -> str:
    k = "".join(c for c in unicodedata.normalize("NFD", str(key).lower()) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "_", k.replace("đ", "d")).strip("_")


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text or "")


def _alternation(items: list[str]) -> re.Pattern | None:
    items = sorted({i for i in items if i}, key=len, reverse=True)
    if not items:
        return None
    return re.compile(_B + "(" + "|".join(re.escape(i) for i in items) + ")" + _E, re.IGNORECASE)


def _strip_marks(s: str) -> str:
    out = "".join(c for c in unicodedata.normalize("NFD", s) if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", out.replace("đ", "d").replace("Đ", "D"))


def _digits(s: str) -> str:
    d = re.sub(r"\D", "", s)
    return "0" + d[2:] if d.startswith("84") and len(d) >= 11 else d


class Masker:
    def __init__(self, table: AliasTable):
        self.table = table
        names: dict[str, str] = {}
        for e in table.entries:
            for n in (*e.names, e.display):
                if n and len(n) >= 2:
                    names.setdefault(n.lower(), e.alias)
                    plain = _strip_marks(n)
                    if plain != n and len(plain.split()) >= 2:      # "Tran Van Hung" gõ không dấu; tên một chữ thì không
                        names.setdefault(plain.lower(), e.alias)
        self._names = names
        self._name_re = _alternation(list(names))
        self._emails = {m.lower(): e.alias for e in table.entries for m in e.emails}
        self._phones = {_digits(p): e.alias for e in table.entries for p in e.phones if len(_digits(p)) >= 9}
        aliases: dict[str, str] = {}
        for e in table.entries:
            for a in (e.alias, *e.previous_aliases):
                aliases.setdefault(a.lower(), e.alias)
        self._aliases = aliases
        self._alias_re = _alternation(list(aliases))

    # ------------------------------------------------------------------ đọc
    def _key(self, key: str) -> str:
        e = self.table.by_key(key)
        return e.alias if e else "[mã người]"

    def mask(self, text: str | None) -> str:
        if not text:
            return text or ""
        t = nfc(text)
        t = KEY_RE.sub(lambda m: self._key(m.group(0)), t)
        t = LINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), t)
        t = EMAIL_RE.sub(lambda m: self._emails.get(m.group(0).lower(), "[EMAIL]"), t)
        # số có từ khoá (STK, CCCD…) TRƯỚC SĐT: không để SĐT nuốt nửa số rồi lọt phần đuôi
        t = ACCOUNT_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[SỐ TÀI KHOẢN]", t)
        t = DOC_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[SỐ GIẤY TỜ]", t)
        t = PHONE_RE.sub(lambda m: self._phones.get(_digits(m.group(0)), "[SĐT]"), t)
        if self._name_re:
            t = self._name_re.sub(lambda m: self._names[m.group(0).lower()], t)
        t = DOB_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[NGÀY SINH]", t)
        t = ID12_RE.sub("[SỐ GIẤY TỜ]", t)
        return t

    def _sensitive_key(self, key: str) -> str | None:
        k = _fold_key(key)
        for label, pat in SENSITIVE_KEYS:
            if pat.search(k):
                return label
        return None

    def mask_value(self, value, key: str = ""):
        """Che đệ quy trong dict / list (frontmatter). Khoá nhạy cảm (stk, ngày sinh, cccd, sđt, email…) → nhãn cho cả
        giá trị (kể cả số / ngày YAML); số nguyên khác vẫn qua bộ che như chữ (SĐT, CCCD viết liền)."""
        label = self._sensitive_key(key) if key else None
        if label and label not in ("[SĐT]", "[EMAIL]") and value not in (None, "", [], {}):
            return label                                   # stk: {ngan_hang: …, so: …} → che hết
        if isinstance(value, dict):
            return {self.mask(str(k)): self.mask_value(v, str(k)) for k, v in value.items()}
        if isinstance(value, list):
            return [self.mask_value(v, key) for v in value]
        if value is None or isinstance(value, bool):
            return value
        if label:
            if label in ("[SĐT]", "[EMAIL]") and isinstance(value, (str, int)):
                masked = self.mask(str(value))          # SĐT / email trong bảng → bí danh người
                return masked if masked != str(value) else label
            return label
        if isinstance(value, str):
            return self.mask(value)
        if isinstance(value, int):
            masked = self.mask(str(value))
            return masked if masked != str(value) else value
        if hasattr(value, "isoformat"):
            return value.isoformat()
        return value

    # ------------------------------------------------------------------ ghi
    def entry_for(self, alias_or_name: str):
        """Bí danh / mã / tên → mục trong bảng (None nếu không có)."""
        e = self.table.by_alias(alias_or_name)
        if e is None:
            a = self._names.get(nfc(alias_or_name).strip().lower())
            e = self.table.by_alias(a) if a else None
        return e

    def unmask(self, text: str | None, link_for: Callable[[str], str | None] | None = None) -> str:
        """Bí danh → tên thường gọi. link_for(person_key) → tên file hồ sơ (không .md) thì viết thành wikilink."""
        if not text or not self._alias_re:
            return nfc(text or "")

        def sub(m: re.Match) -> str:
            e = self.table.by_alias(self._aliases[m.group(0).lower()])
            if e is None:
                return m.group(0)
            stem = link_for(e.key) if (link_for and e.key) else None
            return f"[[{stem}|{e.label}]]" if stem else e.label

        return self._alias_re.sub(sub, nfc(text))
