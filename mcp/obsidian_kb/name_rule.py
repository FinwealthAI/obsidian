"""Luật che TÊN NGƯỜI, MỘT luật cho mọi AI ngoài máy: Gemini API (qua MCP, OpenClaw) và agy.

Tệp này đứng một mình (chỉ dùng thư viện chuẩn). obsidian-kb giữ một bản chép Y HỆT: mcp/obsidian_kb/name_rule.py. Bản Node cùng luật: central-brain
plugins/alias-guard/aliasing.mjs và Ví WalletUIClone/name-rule.js. Ca kiểm chung: alias_cases.json (bốn dự án giữ tệp giống hệt nhau). Đổi luật thì đổi cả bốn.

Che (30/12/2026, chủ duyệt):
  - tên từ hai chữ trở lên, có dấu hay không dấu. Tên đúng hai chữ viết thường mà sai dấu thì không phải ("công ty bằng" không phải người tên Tý Bằng);
  - tên một chữ đứng sau xưng hô, lời chào ("anh hùng", "Dear thanh"), kể cả khi bảng chỉ ghi "Cô Thanh";
  - tên một chữ viết hoa đúng như bảng ("Hùng"), trừ khi nằm trong họ tên người khác hay cụm từ thường ("Thanh toán").
Không che:
  - chữ trùng từ thường mà bảng chỉ ghi kèm xưng hô ("Bà Nội" → "Nội dung", "Cô Thanh" → "Thanh"): đứng một mình thì không nhận ra ai mà lại hay nhầm nhất;
  - tên một chữ viết thường không có xưng hô ("tài liệu", "ngoài"), kể cả khi bảng ghi thường một chữ như "ngoại"; tên không có trong bảng.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Iterable


def norm(text: str) -> str:
    """Bỏ dấu, chữ thường, gom khoảng trắng."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return re.sub(r"\s+", " ", "".join(ch for ch in text if unicodedata.category(ch) != "Mn").lower()).strip()


# từ xưng hô đứng trước tên: "anh Hùng", "c Lan", "sếp Dũng"
HONORIFICS = ("anh", "chị", "chi", "em", "a", "c", "e", "cô", "co", "chú", "chu", "bác", "bac", "ông", "ong", "bà", "ba",
              "sếp", "sep", "bạn", "ban", "con", "cháu", "chau", "dì", "di", "cậu", "cau", "mợ", "thím", "dượng",
              "mr", "mrs", "ms", "miss")
_HON = "|".join(sorted({re.escape(h) for h in HONORIFICS}, key=len, reverse=True))
# từ đơn dùng làm ranh giới bên trái (không đưa "thân", "kính" vì là tên người Việt thật: "Nguyễn Văn Thân", "Trần Văn Kính")
_SINGLE_GREET_WORDS = frozenset({"dear", "hi", "hello", "hey", "chào", "chao", "gửi", "gui", "alo"})
# lời chào an toàn để khớp không phân biệt hoa/thường trước tên 1 chữ (loại "gửi", "chào", "hi" tránh ăn nhầm "gửi tài liệu")
_SALUTE = "|".join(sorted({r"\s+".join(map(re.escape, g.split()))
                           for g in ("kính gửi", "kinh gui", "thân gửi", "than gui", "kính chào", "kinh chao", "dear")},
                          key=len, reverse=True))


def strip_honorific(name: str) -> str:
    return re.sub(rf"(?i)^(?:(?:{_HON})\s+)+", "", name.strip()).strip() or name.strip()


_VN_CHAR_CLASSES = {
    "a": "[aàáảãạăằắẳẵặâầấẩẫậ]",
    "d": "[dđ]",
    "e": "[eèéẻẽẹêềếểễệ]",
    "i": "[iìíỉĩị]",
    "o": "[oòóỏõọôồốổỗộơờớởỡợ]",
    "u": "[uùúủũụưừứửữự]",
    "y": "[yỳýỷỹỵ]",
}
_VN_SURNAMES = frozenset({
    "nguyen", "tran", "le", "pham", "hoang", "huynh", "phan", "vu", "vo", "dang",
    "bui", "do", "ho", "ngo", "duong", "ly", "doan", "vuong", "trinh", "dinh",
    "lam", "mai", "to", "ha", "ta", "chau", "luu", "thai", "cao", "quach",
    "tang", "luong", "truong", "kieu", "la", "lai", "mac", "thach", "uong", "giang", "khuc", "ninh", "phung",
    "tieu", "khong", "phi", "lieu", "tong", "nghiem", "trieu", "van", "on", "dam", "dao", "bach", "an", "au",
})


def _vn_phrase_pattern(phrase: str) -> str:
    tokens = norm(phrase).split()
    return r"\s+".join("".join(_VN_CHAR_CLASSES.get(ch, re.escape(ch)) for ch in tok) for tok in tokens)


def _is_cap_name(word: str) -> bool:
    return len(word) >= 2 and word[0].isupper() and word[1:].islower()


# từ xưng hô có dấu: không bao giờ là một phần của tên khi đứng TRƯỚC (bên phải thì "Anh" có thể là tên: "Minh Anh")
_HON_LEFT_STOP = frozenset({"anh", "chị", "em", "cô", "chú", "bác", "ông", "bà", "sếp", "bạn", "cháu", "dì", "cậu", "mợ",
                            "thím", "dượng", "con", "mr", "mrs", "ms", "miss", "bé"})
_LEFT_STOP = _HON_LEFT_STOP | _SINGLE_GREET_WORDS
_RIGHT_STOP_EXACT = _HON_LEFT_STOP - {"anh", "bé"}
# chữ hay viết hoa đầu câu / sau tên mà không phải tên (so nguyên dấu: "Lâm", "Tài", "Thư", "Thân", "Kính" vẫn là tên)
_COMMON_CAP = frozenset({
    "gửi", "nhờ", "cho", "gặp", "hỏi", "báo", "chào", "cảm", "ơn", "nhé", "nha", "ạ", "dạ", "vâng", "ok", "oke", "alo",
    "dear", "hi", "hello", "hey", "thanks", "thank", "best", "regards",
    "và", "với", "của", "là", "thì", "mà", "nhưng", "nếu", "khi", "để", "vì", "tại", "ở", "từ", "đến", "sáng", "chiều",
    "tối", "hôm", "nay", "mai", "qua", "thứ", "chủ", "ngày", "tuần", "tháng", "lúc", "giờ", "phút", "rồi", "đang", "sẽ",
    "đã", "cần", "phải", "không", "có", "được", "hết", "xong", "gọi", "nhắn", "mua", "bán", "chuyển", "trả", "làm",
    "đi", "về", "lên", "xuống", "vào", "ra", "đặt", "lấy", "xem", "nói", "biết", "hẹn", "họp", "check", "cũng", "còn",
})


def _followed_by_name_word(text: str, end: int) -> bool:
    """True nếu ngay sau vị trí `end` là một từ viết hoa có dạng tên riêng (không phải xưng hô/từ thường đầu câu)."""
    after = re.match(r"(?: +([^\W\d_]+)|\.([^\W\d_]+)|\.\s+([^\W\d_]+)(?=\s*(?:$|\d|[,;)\]:\-])))", text[end:])
    if not after:
        return False
    word = after.group(1) or after.group(2) or after.group(3)
    return bool(word and _is_cap_name(word) and word.lower() not in _RIGHT_STOP_EXACT and word.lower() not in _COMMON_CAP)


# Cụm từ thường mở đầu bằng một chữ cũng là tên người: "Thanh toán dịch vụ" không nói về người tên Thanh. Bỏ qua ở đây là tên KHÔNG được che, nên chỉ
# nhận cụm mà chữ thứ hai không thể là động từ, trạng từ hay thời gian đi sau tên người (không có "quyết định", "thông báo", "quý này", "chi trả").
# Danh sách và ca kiểm dùng chung với alias-guard của central-brain: tests/alias_cases.json (hai dự án giữ tệp giống hệt nhau).
WORD_PHRASES = frozenset((
    "thanh toán|thanh khoản|thanh lý|thanh tra|thanh niên|thành công|thành viên|thành phố|thành phần|thành phẩm|thành tích|"
    "tài khoản|tài chính|tài sản|tài liệu|tài trợ|tài xế|tài nguyên|tín dụng|tín hiệu|tín chấp|tín phiếu|tín nhiệm|"
    "bảo hiểm|bảo hành|bảo trì|bảo vệ|bảo dưỡng|bảo mật|bảo đảm|bảo hộ|công ty|công việc|công văn|công trình|công nghệ|"
    "công nghiệp|công chứng|công an|công đoàn|công tác|công cụ|công thức|minh bạch|minh hoạ|minh họa|bình quân|an toàn|"
    "an ninh|an sinh|hạnh phúc|phúc lợi|hương vị|hương liệu|hoa hồng|hoá đơn|hóa đơn|hoàn tiền|hoàn thành|hoàn tất|"
    "hoàn toàn|hải sản|hải quan|hậu mãi|hậu cần|hiệu quả|hiệu lực|hiệu suất|kiên trì|kiên nhẫn|kim loại|kim cương|"
    "kim ngạch|lan toả|lan tỏa|lâm sàng|lâm nghiệp|liên hệ|liên quan|liên kết|liên tục|liên lạc|liên doanh|linh hoạt|"
    "linh kiện|linh động|lợi nhuận|lợi ích|lợi tức|lợi thế|lương tháng|lương thực|lương hưu|lương thưởng|mạnh mẽ|mỹ phẩm|"
    "mỹ thuật|ngân hàng|ngân sách|ngân quỹ|nguyên nhân|nguyên liệu|nguyên tắc|nguyên giá|nhân viên|nhân sự|nhân công|"
    "nhân thọ|phong cách|phong trào|phương án|phương pháp|phương thức|phương tiện|phương hướng|quân đội|quân sự|quốc gia|"
    "quốc tế|quốc hội|quý khách|quý vị|quyền lợi|quyền hạn|quyết toán|sinh nhật|sinh hoạt|sinh viên|tâm lý|tâm sự|"
    "tâm trạng|tân gia|thái độ|thảo dược|thi công|thi hành|thiện nguyện|thiện chí|thịnh vượng|thiên nhiên|thiên tai|"
    "thông tin|thông số|thông tư|thông điệp|thu nhập|thu hồi|thu phí|thu ngân|thư ký|thư viện|thuận lợi|thuận tiện|"
    "thuỷ sản|thủy sản|thuỷ điện|thủy điện|thương mại|thương hiệu|thương lượng|tiến độ|tiến trình|tiến hành|tình hình|"
    "tình trạng|toàn bộ|toàn quốc|toàn cầu|toàn phần|trang phục|trang trí|trang trọng|trang web|trí tuệ|trung tâm|"
    "trung bình|trung hạn|trường hợp|văn bản|văn phòng|văn hoá|văn hóa|vĩnh viễn|dung lượng|dung tích|duy nhất|dương lịch|"
    "chính sách|chính thức|chính phủ|chính xác|chi phí|chi tiêu|chi tiết|chi nhánh|khôi phục|kỳ hạn|phát hành|phát sinh|"
    "phát triển|phát hiện|sáng tạo|tường trình|vi phạm|ý kiến|ý tưởng|nội dung|nội bộ|nội trú|nội địa|nội tệ|nội khoa|nội soi|"
    "nội thất|ngoại tệ|ngoại trú|ngoại hối|ngoại khoa|ngoại thương|ngoại ngữ|ngoại hạng|nguyên văn|doanh nghiệp|doanh thu|doanh số|pháp luật|pháp lý|pháp nhân|"
    "bình thường|bình ổn|hằng ngày|hằng tuần|hằng tháng|hằng quý|hằng năm|trường học|tài năng|phương châm|ngoại lệ"
).split("|"))
# SMS, nội dung chuyển khoản viết không dấu; chỉ xét khi cả vế câu không có dấu ("Chi nhanh tay lên" là người tên Chi)
PLAIN_PHRASES = frozenset((
    "thanh toan|thanh khoan|thanh ly|thanh cong|thanh vien|thanh pho|tai khoan|tai chinh|tai san|tin dung|bao hiem|cong ty|"
    "cong viec|hoa don|hoan tien|ngan hang|ngan sach|lien he|loi nhuan|luong thang|nhan vien|phuong thuc|quyet toan|"
    "sinh nhat|thong tin|thu nhap|thu phi|thuong mai|trung tam|van phong|chi phi|chi tiet|phat hanh|phat sinh|noi dung|noi bo|noi tru|ngoai te|ngoai tru|doanh nghiep|doanh thu|doanh so|"
    "truong hop|truong hoc|phuong an|phuong phap|ngoai le|binh thuong|hang ngay|hang thang|hang nam"
).split("|"))
_SEGMENT_END = re.compile(r"[\n:;|.,()]")


def _has_marks(text: str) -> bool:
    return norm(text) != " ".join(text.lower().split())


def starts_word_phrase(text: str, start: int, end: int) -> bool:
    """True nếu chữ ở [start:end] cùng chữ ngay sau thành một cụm từ thường: "Thanh toán", "tài khoản", "THANH TOAN" (không phải "Thanh Toán")."""
    word, after = text[start:end], re.match(r"\s+([^\W\d_]+)(?!\w)", text[end:])
    if not after or not (after.group(1).islower() or word.isupper() and after.group(1).isupper()):
        return False
    pair = f"{word} {after.group(1)}".lower()
    if pair in WORD_PHRASES:
        return True
    if pair not in PLAIN_PHRASES:
        return False
    left = max((m.end() for m in _SEGMENT_END.finditer(text, 0, start)), default=0)
    right = _SEGMENT_END.search(text, end + after.end())
    return not _has_marks(text[left:right.start() if right else len(text)])


def _called_phrase(text: str, start: int, end: int) -> bool:
    """Sau xưng hô: "em thanh toán giúp chị" là cụm từ, "anh Thanh toán rồi" vẫn là gọi người."""
    return (text[start:end].islower() or text[start:end].isupper()) and starts_word_phrase(text, start, end)


def _tones(word: str) -> tuple[str, str]:
    """(chữ bỏ thanh, thanh): "Hoà" và "Hòa" là một, "cô" và "có" thì không."""
    raw = unicodedata.normalize("NFD", word.lower())
    tones = "\u0300\u0301\u0303\u0309\u0323"
    return "".join(ch for ch in raw if ch not in tones), "".join(ch for ch in raw if ch in tones)


def in_other_full_name(text: str, start: int, end: int) -> bool:
    """True nếu tên 1 từ đang nằm trong họ tên đầy đủ hoặc viết tắt có dấu chấm (vd 'Trần Hùng', 'Hùng.Anh', 'N. Phương')."""
    if _followed_by_name_word(text, end):
        return True
    before_dot = re.search(r"([^\W\d_]+)\.\s*$", text[:start])
    if before_dot and len(before_dot.group(1)) == 1 and before_dot.group(1).isupper() and before_dot.group(1) not in "ACE":      # "A. Hùng" là anh Hùng
        return True
    before = re.search(r"([^\W\d_]+) +$", text[:start])
    if before and _is_cap_name(before.group(1)):
        prev_word = before.group(1)
        if prev_word.lower() not in _LEFT_STOP and prev_word.lower() not in _COMMON_CAP:
            if norm(prev_word) in _VN_SURNAMES or re.search(r"[^\W\d_] +$", text[:before.start()]):
                return True
    return False


# Chữ thường ngày. Chỉ dùng để quyết định một việc: bảng ghi "Bà Nội" thì chữ "Nội" đứng một mình có phải người đó không.
COMMON_WORDS = frozenset((
    "an anh ba ban bao biên biến biển bà bán báo bé bên bình bích bón bạc bản bảo bảy bất bật bắc bằng bền bị bỏ bố bộ bớt bởi cao cha chi chia chiến cho "
    "chu chuyển chuyện chào châu chín chính chú chưa chấp chất chậm chỉ chỉnh chị chịu chọn chốt chồng chờ chứng con cuối cá các cách cân câu còn có công "
    "cùng căng cũng cơ cước cường cạnh cả cảng cảnh cấp cần cầu cẩm cổ cụ của cửa cự cực danh diễn do doanh dung dài dân dòng dùng dư dương dưới dược dần "
    "dầu dễ dệt dịch dụng dự dựng em gian giang giao giá giám giúp giải giảm giọng giới giờ giữ gì gũi gần gọn gỗ gộp hai hay hiếu hiền hiểm hiển hiểu hiện "
    "hiệp hiệu hoa hoà hoài hoàn hoàng hoá hoán hoạch hoạt hoặc huệ huỷ hà hàn hàng hành hòa hóa hơn hưng hương hướng hưởng hạn hạng hạnh hải hậu hằng hết "
    "học họp hỏi hồi hồng hỗ hội hợp hủy hữu index khai khi khiến khoa khoán khoản khu khác khách kháng khánh khí khó khôi không khả khẩu khối kim kinh "
    "kiên kiến kiểm kiệm kiện kiệt kèm kém kéo ký kế kết kỳ kỹ la lai lan liên liền liệt liệu long loãng loại luân luôn luật ly là lâm lãi lãnh lên lùi lúc "
    "lý lĩnh lưu lượng lại lần lập lẻ lẽ lệ lệnh lịch lỗ lộc lớn lợi lực mai may minh mua muốn my má máy mã mô măng mười mạnh mất mẫn mật mặt mẹ mẽ mốc mỗi "
    "một mới mở mục mức mỹ na nam nay nga ngang ngay nghiệp nghĩa nghệ nghị ngoài ngoái ngoại nguyên nguyệt nguồn ngành ngày ngân người ngưỡng ngắn ngừng "
    "nhanh nhi nhiên nhiêu nhiều nhuận nhà nhàng nhánh nhân nhóm như nhấn nhất nhận nhập nhật nhắc nhẹ nhỏ những niêm niên nào này nâng nên nêu nói nóng "
    "nông năm năng nước nặng nếu nền nổi nội nộp nợ nữa pha phi phiên phiếu phong pháp phát phân phí phía phú phúc phương phước phải phần phẩm phục phủ qua "
    "quan quang quay quy quyên quyết quyền quá quân quý quả quản quốc quỹ ra riêng ro room ròng rõ rất rằng rồi rộng rủi sa sang sao sau sinh so soát soạn "
    "suất sàn sách sáng sánh sáu sâu sơn sản sẽ số sớm sở sụt sức sự tham than thanh thay theo thi thiên thiện thoa thoái thu thuần thuận thuật thuế thuỷ "
    "thành thái tháng thân thép thêm thích thô thông thư thương thường thảo thấp thật thắng thế thể thị thịnh thọ thống thời thủy thức thực ti tin tiên "
    "tiêu tiến tiếp tiết tiền toàn toán toản trang triều triển triệu trong trung truyền trái trên trình trí trước trường trưởng trả trấn trần trị trọng trợ "
    "tuyên tuyến tuyền tuyển tuần tuỳ ty tài tác tám tâm tân tây tích tín tính tóm tùy tăng tĩnh tư tường tại tạm tạo tải tấn tắt tế tỉ tỉnh tối tốt tồn "
    "tổng tới tức từ từng tự tỷ uỷ vay vinh viết việc việt vn và vài vàng vào vân vì vùng văn vĩnh vũ vượng vượt vẫn vận vật vậy về vọng vốn với vợ vừa "
    "vững xa xem xi xu xuân xuất xuống xây xăng xấu y yên yết yếu á án ân âu ông út ý đang đi điền điều điểm điện đoàn đà đáo đáy đây đã đó đô đông đăng "
    "đơn đưa đường được đại đạo đạt đầu đến đều đỉnh định đốc đối đồng đổi độ động đột đợi đợt đủ đức đứng ưu ảnh ấy ủy ứng "
).split())


_TWINS = {a: b for x in ("òa oà", "óa oá", "ỏa oả", "õa oã", "ọa oạ", "òe oè", "óe oé", "ỏe oẻ", "õe oẽ", "ọe oẹ", "ùy uỳ", "úy uý", "ủy uỷ", "ũy uỹ", "ụy uỵ")
          for a, b in (x.split(), x.split()[::-1])}


def _written(core: str) -> list[str]:
    """Các cách viết của tên một chữ: hai kiểu đặt dấu ("Hoà", "Hòa") và viết hoa toàn bộ. "HOA", "LAN" không dấu thì thôi: trùng mã cổ phiếu, chữ in hoa không dấu."""
    forms = [core, *([core[:-2] + _TWINS[core[-2:]]] if core[-2:] in _TWINS else [])]
    return [*forms, *(f.upper() for f in forms if not f.isascii())]


class NameRule:
    """`entries`: (bí danh, các cách gọi, bí danh cũ). Bí danh cũ cũng được che thành mã hiện tại."""

    def __init__(self, entries: Iterable[tuple[str, Iterable[str], Iterable[str]]]) -> None:
        rows = [(alias, list(names), list(previous)) for alias, names, previous in entries]
        current = {alias for alias, _, _ in rows}      # bí danh cũ trùng mã HIỆN TẠI của một mục: bỏ, không thì mã vừa thay bị thay lần nữa
        self.multi: dict[str, str] = {}
        self._spelled: dict[str, set[tuple[tuple[str, str], ...]]] = {}      # tên hai chữ → các cách viết có trong bảng
        self._called: dict[str, set[tuple[str, str]]] = {}     # "cô thanh" → các cách viết của "Thanh": mục gồm xưng hô + tên một chữ
        self.single: dict[str, str] = {}
        alone: set[str] = set()
        for alias, names, previous in rows:
            for name in (" ".join(unicodedata.normalize("NFC", n).split()) for n in [*names, *(p for p in previous if p not in current)]):
                core = strip_honorific(name)
                if " " in name:
                    self._add(norm(name), name, alias)
                    if " " not in core:
                        self._called.setdefault(norm(name), set()).add(_tones(core))
                if " " in core:
                    self._add(norm(core), core, alias)
                elif core and sum(1 for c in core if c.isalpha()) >= 2:
                    self.single.setdefault(core, alias)
                    common = core.lower() in COMMON_WORDS
                    for form in _written(core[0].upper() + core[1:]):      # bảng ghi thường "cúc" thì che "Cúc", không che "hoa cúc"
                        self.single.setdefault(form, alias)
                        if (not common or " " not in name and core[0].isupper()) and not (common and form.isupper()):
                            alone.add(form)
        self._single_ci: dict[str, str] = {}
        for word, alias in self.single.items():
            self._single_ci.setdefault(word.lower(), alias)
        b0, b1 = r"(?<![\w])", r"(?![\w])"
        multi = "|".join(filter(None, map(_vn_phrase_pattern, sorted(self.multi, key=len, reverse=True))))
        names = "|".join(re.escape(k) for k in sorted(self.single, key=len, reverse=True))
        caps = "|".join(re.escape(k) for k in sorted(alone, key=len, reverse=True))
        self._re_multi = re.compile(f"{b0}({multi}){b1}", re.IGNORECASE) if multi else None
        self._re_hon = re.compile(rf"(?i){b0}((?:{_HON}|{_SALUTE})\s+)({names}){b1}") if names else None
        self._re_alone = re.compile(f"{b0}({caps}){b1}") if caps else None

    def _add(self, key: str, name: str, alias: str) -> None:
        self.multi.setdefault(key, alias)
        if len(words := name.split()) == 2:
            self._spelled.setdefault(key, set()).add(tuple(map(_tones, words)))

    def _means_person(self, text: str, m: re.Match[str]) -> bool:
        """Cụm nhiều chữ khớp không dấu dễ trúng từ thường: "Cô Thanh" với "có thanh khoản", "Thành Công" với "giao dịch thành công", "Tý Bằng" với "công ty bằng"."""
        words, key = m.group(1).split(), norm(m.group(1))
        forms = self._called.get(key)
        if forms is None:
            if len(words) != 2:
                return True
            if not all(w[0].isupper() for w in words) and _has_marks(m.group(1)) and tuple(map(_tones, words)) not in self._spelled.get(key, ()):
                return False
            return not starts_word_phrase(text, m.start(1), m.start(1) + len(words[0]))
        # xưng hô phải viết đúng dấu hoặc không dấu ("cô", "co", không phải "có"); tên cũng vậy ("tiền" không phải "Tiến")
        if any(w.lower() not in HONORIFICS for w in words[:-1]):
            return False
        name = words[-1]
        if _has_marks(name) and not any(f == _tones(name) or f == (norm(name), "") for f in forms):
            return False
        return not _called_phrase(text, m.end(1) - len(name), m.end(1))

    def sub(self, text: str, put: Callable[[str, str], str] | None = None) -> str:
        """Thay tên bằng put(bí danh, chữ gốc); không có put thì bằng bí danh. `text` phải ở dạng NFC."""
        put = put or (lambda alias, _: alias)
        if self._re_multi:
            text = self._re_multi.sub(lambda m: put(self.multi[norm(m.group(1))], m.group(1)) if self._means_person(text, m) else m.group(0), text)
        if self._re_hon:
            text = self._re_hon.sub(lambda m: m.group(0) if _followed_by_name_word(text, m.end()) or _called_phrase(text, m.start(2), m.end())
                                    else m.group(1) + put(self._single_ci[m.group(2).lower()], m.group(2)), text)
        if self._re_alone:
            text = self._re_alone.sub(lambda m: m.group(0) if in_other_full_name(text, m.start(), m.end()) or starts_word_phrase(text, m.start(), m.end())
                                      else put(self.single[m.group(1)], m.group(1)), text)
        return text
