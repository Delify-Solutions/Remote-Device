#!/usr/bin/env python3
"""
money.py — đọc GIÁ trên một dòng chữ của màn hình thành (số tiền ×100, loại tiền) để so giá gói theo SỐ TIỀN + LOẠI TIỀN thay vì so nguyên chữ.

Sự cố thật (2026-12-21): web khai giá «0.89US$», game trên iPhone tiếng Anh ghi «$0.89» → so chữ không khớp → lướt hết danh sách rồi dừng.
Cùng một giá có thể hiện: «$0.89» (Anh), «0,89 US$» / «4,29 US$» (máy để vùng Việt Nam: phẩy thập phân, «US$» đứng sau), «¥1,160» (Nhật),
«CHF 21.00» (Thuỵ Sĩ), «1 234,56 €», «1'234.50 CHF»…

Nguyên tắc: CHÍNH XÁC hơn nhạy. Dòng chỉ được coi là giá khi CẢ DÒNG đúng là MỘT giá: một ký hiệu / mã tiền nhận ra được (trước hoặc sau) + một số
viết đúng luật. Dòng có số mà không có loại tiền («1,500», «100», «Paid: 97», «23 day(s)») KHÔNG BAO GIỜ là giá. Đọc lệch / lạ («S0.89»,
«$0.8», «0,89 USS», «$ 0. 89») → không phải giá (không đoán): gói không tìm thấy thì không mua — an toàn hơn bấm nhầm ô.

Luật số: dấu phân cách cuối cùng («.» hoặc «,») kèm ĐÚNG 2 chữ số sau = phần lẻ; kèm ĐÚNG 3 chữ số = dấu nghìn; khác (1 chữ số, ≥ 4 chữ số) =
không đọc. Dấu nghìn («,» «.» «'» khoảng trắng) phải giống nhau trong cả số, mọi nhóm sau nhóm đầu đúng 3 chữ số, nhóm đầu 1–3 chữ số. Tiền
không có phần lẻ (JPY, KRW…) mà có phần lẻ → không đọc. Số tiền ×100 cho MỌI loại tiền (như web nạp: ¥1,160 → 116000).
"""
from __future__ import annotations
import re
import unicodedata

# tiền không có phần lẻ (giống wallets.ZERO_DECIMAL / FarmMoney của web nạp)
ZERO_DECIMAL = ("JPY", "KRW", "VND", "IDR", "CLP", "TWD", "HUF", "ISK")

# Mã ISO được nhận khi đứng trần trước / sau số («CHF 21.00», «0,89 USD»). Danh sách TRẮNG: chữ in hoa bất kỳ («BUY 100») không phải loại tiền.
ISO = ("USD", "JPY", "EUR", "GBP", "CHF", "CAD", "AUD", "NZD", "HKD", "SGD", "TWD", "CNY", "KRW", "VND", "THB", "IDR", "MYR", "PHP", "INR",
       "SEK", "NOK", "DKK", "ISK", "PLN", "CZK", "HUF", "RON", "BGN", "TRY", "RUB", "UAH", "BRL", "MXN", "CLP", "COP", "PEN", "ARS", "ZAR",
       "ILS", "AED", "SAR", "QAR", "EGP", "NGN", "KZT", "PKR")
NORDIC = frozenset(("SEK", "NOK", "DKK", "ISK"))       # «kr» dùng chung cho các loại này

# Ký hiệu / tiền tố tiền trên màn hình (viết hoa, không khoảng trắng) → các mã ISO nó có thể là. «$» trần = USD (KHÔNG coi là CAD / AUD…:
# máy có ví CAD mà game ghi «$» thì không khớp — không mua, an toàn). «¥» trần = JPY (như ví của tool: wallets.ALIASES).
TOKENS = {
    "$": {"USD"}, "US$": {"USD"}, "U$S": {"USD"},
    "¥": {"JPY"}, "￥": {"JPY"}, "JP¥": {"JPY"}, "円": {"JPY"}, "CN¥": {"CNY"}, "RMB": {"CNY"}, "元": {"CNY"},
    "€": {"EUR"}, "£": {"GBP"}, "₩": {"KRW"}, "₫": {"VND"}, "Đ": {"VND"},
    "HK$": {"HKD"}, "S$": {"SGD"}, "SG$": {"SGD"}, "NT$": {"TWD"}, "A$": {"AUD"}, "AU$": {"AUD"}, "C$": {"CAD"}, "CA$": {"CAD"},
    "NZ$": {"NZD"}, "MX$": {"MXN"}, "R$": {"BRL"}, "₹": {"INR"}, "₺": {"TRY"}, "฿": {"THB"}, "₱": {"PHP"}, "RP": {"IDR"}, "RM": {"MYR"},
    "ZŁ": {"PLN"}, "KČ": {"CZK"}, "₽": {"RUB"}, "₴": {"UAH"}, "₪": {"ILS"}, "KR": set(NORDIC),
}
TOKENS.update({c: {c} for c in ISO})

# khoảng trắng hẹp / không ngắt dòng mà iOS dùng làm dấu nghìn hay chèn giữa số và ký hiệu
_SPACES = {"\u00a0": " ", "\u202f": " ", "\u2009": " ", "\u2007": " ", "\u3000": " "}
_LINE = re.compile(r"^\s*(?P<pre>[^\d\s][^\d]*?)?\s*(?P<num>\d(?:[\d.,' ]*\d)?)\s*(?P<post>[^\d\s][^\d]*?)?\s*$")


def _clean(text) -> str:
    s = unicodedata.normalize("NFC", str(text or ""))
    for k, v in _SPACES.items():
        s = s.replace(k, v)
    return s.replace("’", "'").replace("ʼ", "'")


def token_currencies(tok) -> frozenset:
    """Các mã ISO mà ký hiệu / mã tiền `tok` (đứng riêng, đã bỏ khoảng trắng hai đầu) có thể là; rỗng = không nhận ra."""
    t = str(tok or "").strip()
    if not t or " " in t:
        return frozenset()
    return frozenset(TOKENS.get(t.upper(), ()))


def item_currencies(cur) -> frozenset:
    """Loại tiền web nạp gửi theo gói (vd «USD», «JPY», hoặc nhãn ví «¥», «kr») → các mã ISO. Rỗng = không nhận ra (bên gọi giữ cách so chữ cũ)."""
    c = str(cur or "").strip().upper().replace(".", "")
    if not c:
        return frozenset()
    if c in ISO:
        return frozenset((c,))
    return token_currencies(c)


def parse_number(num: str, zero_decimal: bool):
    """Phần SỐ của một giá → số tiền ×100, hoặc None khi không đọc chắc được (xem luật ở đầu tệp)."""
    s = str(num or "")
    if not re.fullmatch(r"\d(?:[\d.,' ]*\d)?", s):
        return None
    parts = re.split(r"([.,' ])", s)
    groups, seps = parts[0::2], parts[1::2]
    if any(not g.isdigit() for g in groups):            # hai dấu liền nhau («1,,5», «1. 5»)
        return None
    frac = ""
    if seps and seps[-1] in ".,":
        last = groups[-1]
        if len(last) == 2:                              # «0.89», «4,29» — phần lẻ
            frac = last
            groups, seps_int, dec = groups[:-1], seps[:-1], seps[-1]
            if dec in seps_int:                         # «1,234,56»: dấu lẻ trùng dấu nghìn
                return None
        elif len(last) == 3:                            # «1,160» — dấu nghìn
            seps_int = seps
        else:
            return None
    else:
        seps_int = seps
        if seps and len(groups[-1]) != 3:
            return None
    if seps_int:
        if len(set(seps_int)) != 1:                     # dấu nghìn phải giống nhau trong cả số
            return None
        if not 1 <= len(groups[0]) <= 3 or any(len(g) != 3 for g in groups[1:]):
            return None
    whole = "".join(groups)
    if len(whole) > 1 and whole[0] == "0" and seps_int:  # «0,500» không phải cách viết giá
        return None
    if len(whole) > 1 and whole[0] == "0" and not seps_int and len(groups[0]) > 1:
        return None                                     # «012.50»
    if len(whole) > 13:
        return None
    if frac and zero_decimal:
        return None
    return int(whole) * 100 + (int(frac) if frac else 0)


def parse(text):
    """Cả dòng `text` là MỘT giá → (số tiền ×100, frozenset mã ISO); không phải → None. Không có loại tiền nhận ra được → None (số coin)."""
    m = _LINE.match(_clean(text))
    if not m:
        return None
    pre, post = (m.group("pre") or "").strip(), (m.group("post") or "").strip()
    if bool(pre) == bool(post):                         # phải có ĐÚNG một bên mang ký hiệu / mã tiền
        return None
    curs = token_currencies(pre or post)
    if not curs:
        return None
    zero = all(c in ZERO_DECIMAL for c in curs)
    amount = parse_number(m.group("num"), zero)
    if amount is None:
        return None
    return amount, curs


def fmt(amount: int, curs) -> str:
    """116000, {JPY} → «1160 JPY»; 89, {USD} → «0.89 USD» (chỉ để ghi nhật ký)."""
    c = "/".join(sorted(curs)) if curs else "?"
    zero = bool(curs) and all(x in ZERO_DECIMAL for x in curs)
    return ("%d" % (amount // 100) if zero and amount % 100 == 0 else "%d.%02d" % divmod(amount, 100)) + " " + c


class Price:
    """GIÁ của gói cần tìm trên màn hình (số tiền ×100 + loại tiền của ví máy, do web nạp gửi theo gói). Dùng thay cho chữ giá trong «chữ đi
    kèm trong cùng ô» của bước tìm gói (stepexec._line_hits): một dòng khớp khi CẢ DÒNG là một giá (parse) có cùng số tiền và loại tiền giao
    với loại tiền của gói."""

    def __init__(self, amount: int, currencies, label: str = ""):
        self.amount = int(amount)
        self.currencies = frozenset(currencies)
        self.label = str(label or "")

    @classmethod
    def of(cls, price, currency, label: str = ""):
        """Price từ `price` (số nguyên ×100, > 0) + `currency` của gói; None khi thiếu / sai dạng / loại tiền lạ (giữ cách so chữ cũ)."""
        if isinstance(price, bool):
            return None
        try:
            if isinstance(price, str):
                if not re.fullmatch(r"\s*\d{1,15}\s*", price):
                    return None
                price = int(price)
            elif isinstance(price, float):
                if price != int(price):
                    return None
                price = int(price)
            elif not isinstance(price, int):
                return None
        except (TypeError, ValueError, OverflowError):
            return None
        curs = item_currencies(currency)
        if price <= 0 or not curs:
            return None
        if price % 100 and all(c in ZERO_DECIMAL for c in curs):
            return None                                 # ¥ có phần lẻ: dữ liệu sai — không đoán
        return cls(price, curs, label)

    @property
    def zero_decimal(self) -> bool:
        return all(c in ZERO_DECIMAL for c in self.currencies)

    def expected_digits(self) -> str:
        """Chữ số của giá MONG ĐỢI như màn hình viết (bỏ dấu phân cách): 89 USD → «089» («0.89»); 116000 JPY → «1160» («¥1,160»)."""
        whole, frac = divmod(self.amount, 100)
        return str(whole) if self.zero_decimal else "%d%02d" % (whole, frac)

    def matches(self, text) -> bool:
        """Dòng `text` là GIÁ của gói — kiểm theo giá MONG ĐỢI (chủ dự án chốt 2026-12-21), thiếu MỘT điều là không khớp:
          • cả dòng là MỘT giá: một ký hiệu / mã tiền (trước hoặc sau) + một số (parse) — loại tiền đó giao với loại tiền của gói;
          • dấu phân cách hợp số chữ số lẻ của loại tiền: tiền có phần lẻ (USD…) phải có ĐÚNG 2 chữ số lẻ («0.89», «4,29» — «1,500» KHÔNG phải
            15,00 USD); tiền không phần lẻ (JPY…) không có phần lẻ («¥1,160»);
          • chữ số của dòng (bỏ dấu phân cách) đúng bằng chữ số mong đợi, và số tiền đọc ra đúng bằng giá của gói.
        Dòng chỉ có số («120» — bộ đọc bỏ mất «¥»; số coin «1,500») KHÔNG BAO GIỜ khớp."""
        m = _LINE.match(_clean(text))
        if not m:
            return False
        pre, post = (m.group("pre") or "").strip(), (m.group("post") or "").strip()
        if bool(pre) == bool(post) or not (token_currencies(pre or post) & self.currencies):
            return False
        num = m.group("num")
        frac = bool(re.search(r"[.,]\d{2}$", num))
        if frac == self.zero_decimal:                   # tiền có phần lẻ mà không có 2 chữ số lẻ / tiền không phần lẻ mà có
            return False
        if re.sub(r"\D", "", num) != self.expected_digits():
            return False
        return parse_number(num, self.zero_decimal) == self.amount

    def loose(self, text) -> bool:
        """Dòng TRÔNG như giá của gói nhưng không khớp chắc: MỘT số có chữ số đúng bằng chữ số mong đợi, đứng trần («120» — bộ đọc bỏ mất «¥»;
        «0.89») hoặc kèm một ký hiệu ngắn không nhận ra («S0.89», «0,89 USS»). Không tính dòng có chữ khác («Paid: 120»). Chỉ dùng để KHÔNG
        kết luận «không có gói» (jobflow._once_left), không bao giờ để bấm."""
        s = _clean(text).strip()
        nums = re.findall(r"\d(?:[\d.,' ]*\d)?", s)
        if len(nums) != 1 or self.matches(s):
            return False
        rest = s.replace(nums[0], " ").strip()
        if len(rest.replace(" ", "")) > 3 or ":" in rest or re.search(r"[A-Za-z]{4,}", rest):
            return False
        return re.sub(r"\D", "", nums[0]) == self.expected_digits()

    def __str__(self):
        return fmt(self.amount, self.currencies)

    __repr__ = __str__
