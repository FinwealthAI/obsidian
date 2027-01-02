"""Che tên khi ĐỌC ra MCP, đổi ngược khi GHI vào vault.

Đọc (mask), theo thứ tự:
  1. mã người `ng-…` (frontmatter, tên file 01-People) → mã bí danh hiện tại (`NG-…`); không có trong bảng → [mã người].
     central-brain chỉ biết NG-…, không bao giờ thấy ng-….
  2. wikilink `[[đích|nhãn]]` → chữ của nhãn (hoặc đích) đã che.
  3. email, SĐT trong bảng → bí danh; email, SĐT còn lại → [EMAIL] / [SĐT].
  4. tên trong bảng (names, display) → bí danh, theo MỘT luật chung ở name_rule.py (bản chép y hệt của comm-radar): chữ thường
     "tài liệu", "ngoài" không bị coi là tên. Tên KHÔNG có trong bảng đi nguyên văn (quyết định của chủ).
  5. số giấy tờ, số tài khoản (kể cả đứng trống không, mã tài khoản chứng khoán), số thẻ, ngày sinh → nhãn.
  6. địa chỉ nhà → nhãn, trừ quy trình ở 03-Policies (mask(…, address=False)): địa chỉ ở đó là nơi làm thủ tục.
Ghi (unmask): mã hiện tại và bí danh cũ (đúng hoa thường, trừ mã NG-…) → tên thường gọi; người đã có hồ sơ trong 01-People → `[[tên-file|Tên]]`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from .aliases import AliasTable
from .name_rule import NameRule, in_other_full_name, starts_word_phrase

KEY_RE = re.compile(r"\bng-[0-9a-f]{12}\b")
LINK_RE = re.compile(r"\[\[([^\]\|\n]+)(?:\|([^\]\n]+))?\]\]")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
# (?<![\d.,]): "12.000.000.000 đồng" không thành SĐT (phần "000.000.000" đứng sau dấu chấm)
# mã vùng trong ngoặc: "(+84) 912…", "(028) 3812…", "(028)-3812…", cùng các dạng với comm-radar (pseudonym.py) và paperless
PHONE_RE = re.compile(r"(?<![\d.,])(?:\((?=\+?\d{1,4}\)))?(?:\+?84|0)(?:(?:[\s.\-]|\)[ \t]?(?:[.\-][ \t]?)?)?\d){8,10}(?![\d]|[.,]\d)")
ID12_RE = re.compile(r"(?<!\d)\d{12}(?!\d)")
ACCOUNT_RE = re.compile(r"(?i)\b(stk|số\s*tài\s*khoản|so\s*tai\s*khoan|tài\s*khoản\s*số|account\s*(?:no|number)"
                        r"|(?:số\s*|so\s*)?tk(?:\s*số|\s*so)?)"
                        r"(\s*[:：.]?\s*)\d[\d\s.-]{4,24}\d")
_DAY = (r"(?:ngày\s*)?(?:\d{1,2}\s*[/.-]\s*\d{1,2}(?:\s*[/.-]\s*\d{2,4})?|\d{4}-\d{1,2}-\d{1,2}"
        r"|\d{1,2}\s*(?:tháng|thang|thg)\s*\d{1,2}(?:\s*,?\s*(?:năm|nam)?\s*\d{4})?|\d{4})")
DOB_RE = re.compile(rf"(?i)\b(ngày\s*sinh|ngay\s*sinh|sinh\s*ngày|sinh\s*ngay|sinh\s*nhật|sinh\s*nhat|năm\s*sinh|nam\s*sinh|sinh\s*năm|sinh\s*nam|date\s*of\s*birth|dob)"
                    rf"(\s*(?:[:：]|là|vào|của\s+[^\n\d:]{{1,30}}?(?:là|:))?\s*)({_DAY})(?!\d)")
# "sinh 12/5/1990", "sinh 12 tháng 5 năm 1990": chỉ khi đủ ngày tháng năm ("phát sinh", "học sinh" thì không)
BORN_RE = re.compile(r"(?i)(?<!phát )(?<!phat )(?<!học )(?<!tái )\b(sinh\s+)((?:ngày\s*)?\d{1,2}\s*(?:[/.-]|tháng|thang)\s*\d{1,2}\s*(?:[/.-]|,?\s*(?:năm|nam))\s*(?:19|20)\d{2})(?!\d)")
# số giấy tờ đứng sau từ khoá (kể cả có dấu cách / chấm, CMND 9 số, hộ chiếu chữ + số)
DOC_RE = re.compile(r"(?i)\b(cccd|cmnd|căn\s*cước(?:\s*công\s*dân)?|can\s*cuoc|chứng\s*minh(?:\s*nhân\s*dân|\s*thư)?"
                    r"|hộ\s*chiếu|ho\s*chieu|passport|bhyt|bảo\s*hiểm\s*y\s*tế)(\s*(?:số|so|no\.?|:|：)?\s*)"
                    r"[A-Za-z]{0,2}\d[\d\s.-]{5,16}\d")
CARD_RE = re.compile(r"(?<!\d)\d{4}(?:[ -]\d{4}){2,4}(?:[ -]\d{1,3})?(?!\d)")
_YEARS = re.compile(r"(?:(?:19|20)\d{2}[ -]?)+")
# dãy liền từ 9 chữ số, không có từ khoá đứng trước: số tài khoản hay ghi trống không. Trừ số tiền: có đơn vị đi kèm, hoặc tròn nghìn
LONG_RE = re.compile(r"(?<![\w.,-])(?!\d*000(?!\d))\d{9,}(?!\s*(?:₫|(?:đ|vnd|vnđ|đồng)(?!\w)))(?![\d\w-])", re.IGNORECASE)
# ---- địa chỉ nhà: sau từ khoá ("Địa chỉ: …", "thường trú tại …") thì che tới hết dòng; không có từ khoá thì phải có số nhà kèm
# tên đường và phường / xã / quận… Viết trống không kiểu "12 Lê Lợi" thì không nhận ra được.
_UP = "A-Z" + "".join(c for c in map(chr, range(0xC0, 0x1EFA)) if c.isupper())
_CAPS = rf"[{_UP}\d][\w.]*(?:\s+[{_UP}\d][\w.]*){{0,4}}"
_UNIT = (r"(?i:phường|xã|thị\s*trấn|quận|huyện|thị\s*xã|thành\s*phố|tỉnh|tp\.?|p\.|q\.|phuong|quan|huyen|thanh\s*pho|tinh)")
_STREET = r"(?i:đường|phố|ngõ|ngách|hẻm|kiệt|duong|pho|ngo|hem)"
_HOUSE = r"\d{1,4}[A-Za-z]?(?:/\d{1,4}[A-Za-z]?)*"
_TAIL = rf"(?:\s*[,\-–]\s*(?:{_UNIT}\s*)?{_CAPS})*"
ADDRESS_RE = re.compile(
    r"(?i)\b((?:địa\s*chỉ|dia\s*chi|đ/c|nơi\s*(?:ở|cư\s*trú)|chỗ\s*ở|(?:hộ\s*khẩu\s*)?(?:thường|tạm)\s*trú|hộ\s*khẩu|nhà\s*riêng)"
    r"(?!\s*(?:email|mail|e-mail|ip|web|url|ví))"
    r"(?:\s+(?:nhà|liên\s*hệ|liên\s*lạc|giao\s*hàng|nhận\s*hàng|thường\s*trú|tạm\s*trú|hiện\s*tại|hiện\s*nay))?)"
    r"(\s*(?:[:：]|là|tại|ở)\s*|\s+(?=(?:số\s*(?:nhà\s*)?)?\d))(?!\[|đâu|nào|gì)[^\s;|][^\n;|]{3,200}")
HOUSE_RE = re.compile(
    rf"(?<![\w/.,])(?:(?i:số\s*nhà|nhà\s*số|số)\s*)?{_HOUSE},?\s+(?:{_STREET}\s+)?{_CAPS}(?:\s*[,\-–]\s*{_CAPS})?\s*[,\-–]\s*{_UNIT}\s*{_CAPS}{_TAIL}"
    rf"|(?<![\w/.,])(?i:số\s*nhà|nhà\s*số)\s*{_HOUSE},?\s+(?:{_STREET}\s+)?{_CAPS}{_TAIL}"
    rf"|(?<![\w/.,])(?:(?i:số)\s*)?{_HOUSE},?\s+{_STREET}\s+{_CAPS}{_TAIL}"
    rf"|\b(?i:ngõ|ngách|hẻm|kiệt)\s+{_HOUSE},?\s+(?:{_STREET}\s+)?{_CAPS}{_TAIL}")
# mã tài khoản chứng khoán: 3 số của công ty chứng khoán + chữ + 6 số ("068C123456")
STOCK_ACCOUNT_RE = re.compile(r"(?<!\w)\d{3}[\s.-]?[A-Z][\s.-]?\d{6}(?!\w)")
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


def _code(alias: str) -> bool:
    """Mã máy sinh (NG-7K2QD): gõ thường vẫn là mã. Bí danh cũ do chủ đặt ("Thanh") thì phải đúng hoa thường."""
    return "-" in alias


def _usable(alias: str) -> bool:
    """Bí danh cũ một ký tự hay toàn chữ thường không đủ để biết là đang nói về ai (cùng điều kiện với alias-guard của central-brain)."""
    return len(alias) >= 2 and not alias.islower()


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
        self._names = names
        self._rule = NameRule((e.alias, [n for n in (*e.names, e.display) if n], e.previous_aliases) for e in table.entries)
        self._emails = {m.lower(): e.alias for e in table.entries for m in e.emails}
        self._phones = {_digits(p): e.alias for e in table.entries for p in e.phones if len(_digits(p)) >= 9}
        aliases: dict[str, str] = {e.alias.lower() if _code(e.alias) else e.alias: e.alias for e in table.entries if _code(e.alias) or _usable(e.alias)}
        for e in table.entries:
            for a in filter(_usable, e.previous_aliases):
                aliases.setdefault(a.lower() if _code(a) else a, e.alias)
        self._aliases = aliases
        alts = [(f"(?i:{re.escape(a)})" if _code(a) else re.escape(a)) for a in sorted(aliases, key=len, reverse=True)]
        self._alias_re = re.compile(f"{_B}({'|'.join(alts)}){_E}") if alts else None

    # ------------------------------------------------------------------ đọc
    def _key(self, key: str) -> str:
        e = self.table.by_key(key)
        return e.alias if e else "[mã người]"

    def _link(self, m: re.Match) -> str:
        """[[đích|nhãn]] → nhãn. Đích là hồ sơ một người thì là mã người đó: nhãn "Thanh" đứng một mình không đủ để luật tên nhận ra."""
        who = self._rule.sub(m.group(1).strip().split("/")[-1].removesuffix(".md"))
        return who if m.group(2) and who.lower() in self._aliases else (m.group(2) or m.group(1)).strip()

    def mask(self, text: str | None, *, address: bool = True) -> str:
        if not text:
            return text or ""
        t = nfc(text)
        t = KEY_RE.sub(lambda m: self._key(m.group(0)), t)
        t = LINK_RE.sub(self._link, t)
        t = EMAIL_RE.sub(lambda m: self._emails.get(m.group(0).lower(), "[EMAIL]"), t)
        # số có từ khoá (STK, CCCD…) TRƯỚC SĐT: không để SĐT nuốt nửa số rồi lọt phần đuôi
        t = ACCOUNT_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[SỐ TÀI KHOẢN]", t)
        t = DOC_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[SỐ GIẤY TỜ]", t)
        t = STOCK_ACCOUNT_RE.sub("[SỐ TÀI KHOẢN]", t)
        t = CARD_RE.sub(lambda m: m.group(0) if _YEARS.fullmatch(m.group(0)) else "[SỐ THẺ]", t)
        t = PHONE_RE.sub(lambda m: self._phones.get(_digits(m.group(0)), "[SĐT]"), t)
        t = self._rule.sub(t)
        t = DOB_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[NGÀY SINH]", t)
        t = BORN_RE.sub(lambda m: f"{m.group(1)}[NGÀY SINH]", t)
        t = ID12_RE.sub("[SỐ GIẤY TỜ]", t)
        t = LONG_RE.sub("[DÃY SỐ]", t)
        if address:
            t = ADDRESS_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}[ĐỊA CHỈ]", t)
            t = HOUSE_RE.sub("[ĐỊA CHỈ]", t)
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

        text = nfc(text)

        def sub(m: re.Match) -> str:
            code = self._aliases.get(m.group(0)) or self._aliases.get(m.group(0).lower())
            e = self.table.by_alias(code) if code else None
            # bí danh cũ "Thanh" trong "Thanh toán", "Nguyễn Thanh Hải" không phải người đó
            if e is None or m.group(0).isalpha() and (starts_word_phrase(text, m.start(), m.end()) or in_other_full_name(text, m.start(), m.end())):
                return m.group(0)
            stem = link_for(e.key) if (link_for and e.key) else None
            return f"[[{stem}|{e.label}]]" if stem else e.label

        return self._alias_re.sub(sub, text)
