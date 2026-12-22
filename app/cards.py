#!/usr/bin/env python3
"""
cards.py — nhận diện Ô GÓI trên màn hình danh sách gói (openspec/changes/package-identity-v2).

Một định nghĩa «ô» duy nhất cho mọi việc: chọn ô của gói để bấm mua, kiểm chữ «còn 1 lượt» trong ô, quét hết danh sách đếm ô trùng, «Kiểm tra
danh mục». Trước đây mỗi phép kiểm tự suy «cùng ô» theo khoảng cách từng cặp dòng — cả hai lỗi gói «1 lần» ngày 2026-12-17 đến từ đó.

  • gom dòng chữ thành ô theo DÒNG MỐC có đúng một lần trong mọi ô của pool (eFootball: «Paid: N»), khai ở luật `card_marker` của pool;
  • gói = ô có dòng chữ gói (neo, khớp NGUYÊN dòng như cũ) + dòng giá theo loại tiền của máy ngay dưới trong cùng ô, có đủ các chữ `need`,
    không có chữ `deny` (khớp theo TỪ nguyên vẹn trong một dòng: «Free: 3» không khớp «Free: 323»); chỉ bấm khi đúng MỘT ô;
  • ghép các màn hình lướt liên tiếp theo dấu vân tay ô + hàng xóm trái / phải để đếm ô KHÁC NHAU của cả danh sách (không chứng minh được là
    cùng một ô thì tính là hai — sai về phía từ chối).
Đo trên cửa hàng eFootball thật (iPhone 8 ngang, 1334×750, ¥): 7 ảnh → 15 ô; 15/15 gói ra đúng một ô; xem app/tests/test_cards.py.
"""
from __future__ import annotations
import re

from stepexec import alternatives, norm_text, pick_card

# Dải ô theo chiều dọc quanh dòng mốc (phần chiều cao màn hình) + lề cột. Đo trên cửa hàng thật (750 px): dòng xa nhất của ô ở −119 px
# («+ 1 player» của Starter Set) và +139 px («Remaining: 1»); dòng gần nhất KHÔNG thuộc ô ở −153 px (đầu trang) và +184 px (chân trang) →
# chọn −135 / +165 px: dư ~16–19 px mỗi phía (dòng chữ đọc lệch vài px không làm ô lúc có lúc không có dòng đó).
UP, DOWN, TOL = 0.18, 0.22, 0.03
BAND = (UP, DOWN, TOL)
_THOUSANDS = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")
# đơn vị thời gian của dòng ĐẾM NGƯỢC trong ô («27 day(s) 11 hr(s)»): dòng này đổi theo giờ và hay bị đọc lệch («hr(s» / «hr(s)») → không đưa
# vào dấu vân tay của ô (cùng một ô thấy ở hai lúc phải ra cùng dấu vân tay)
_TIME_UNITS = {"day", "days", "hr", "hrs", "hour", "hours", "min", "mins", "minute", "minutes", "sec", "secs", "second", "seconds", "d", "h", "m"}


def words(s) -> list:
    """Các TỪ của một dòng (chữ thường, bỏ dấu; dấu nghìn trong số được gộp: «1,500» → «1500»). Ranh giới CHỮ ↔ SỐ cũng là ranh giới từ:
    bộ đọc chữ có lúc bỏ mất dấu «:» và khoảng trắng («Paid: 477» → «Paid477», «Free: 323» → «Free323» — đo thật, đơn 69 / 73, ô thứ hai của
    màn cửa hàng $) → vẫn ra «paid» + «477» (dòng mốc «Paid:» nhận được; «free 3» vẫn ≠ «free 323» vì so cả TỪ số)."""
    return re.findall(r"[0-9]+|[a-z]+", _THOUSANDS.sub("", norm_text(s)))


def line_has(text, needle) -> bool:
    """Dòng `text` có chứa `needle` dưới dạng một dãy TỪ nguyên vẹn liền nhau không («free 3» ⊄ «free 323»)."""
    w, n = words(text), words(needle)
    return bool(n) and any(w[i:i + len(n)] == n for i in range(len(w) - len(n) + 1))


def card_has(card: dict, text) -> bool:
    """Ô có một dòng chứa một trong các cách viết (`|`) của `text` không."""
    return any(line_has(ln.get("text"), a) for a in alternatives(str(text or "")) for ln in card["lines"])


def _left(ln) -> float:
    return float(ln["x"]) - float(ln.get("w") or 0) / 2


def _right(ln) -> float:
    return float(ln["x"]) + float(ln.get("w") or 0) / 2


def volatile(text) -> bool:
    """Dòng đếm ngược (một số liền trước một đơn vị thời gian: «27 day(s)», «5 min») — không tính vào dấu vân tay ô."""
    w = words(text)
    return any(w[i].isdigit() and w[i + 1] in _TIME_UNITS for i in range(len(w) - 1))


def fingerprint(lines) -> tuple:
    """Dấu vân tay của ô: các dòng (chuẩn hoá thành từ) trừ dòng đếm ngược."""
    return tuple(" ".join(words(ln.get("text"))) for ln in lines if words(ln.get("text")) and not volatile(ln.get("text")))


def same_fp(a, b) -> bool:
    """Hai dấu vân tay GIỐNG NHAU (có thể là cùng một ô dù OCR đọc lệch): bằng nhau, hoặc cùng số dòng và chỉ MỘT dòng đọc khác chữ (vẫn còn
    ít nhất 3 dòng giống). Dòng THÊM / THIẾU (vd «Remaining: 1» của ô sale so với ô thường) là khác ô. Đo thật 2026-12-18: cùng ô sale 190
    thấy ở hai lần nhìn, một lần đọc «190» thành «0». Giống KHÔNG đủ để coi là cùng một ô — CardBook còn đòi màn ngay trước + hàng xóm."""
    if a is None or b is None:
        return False
    if tuple(a) == tuple(b):
        return True
    # chỉ chịu MỘT dòng đọc SAI (cùng số dòng, một dòng khác chữ) — dòng THÊM / THIẾU (vd «Remaining: 1» của ô sale «1 lần» so với ô thường) là
    # khác ô. So theo multiset: ô 10,000 coin có hai dòng «10000» (số coin + giá) vẫn đếm đủ.
    from collections import Counter
    ca, cb = Counter(a), Counter(b)
    if sum(ca.values()) != sum(cb.values()):
        return False
    common = sum((ca & cb).values())
    return common >= 3 and sum(ca.values()) - common <= 1


def card_at(cards: list, pos):
    """Ô (trong `cards`, kể cả ô bị cắt) có dòng chữ chứa điểm `pos` (x, y) — để biết ô cách chọn cũ trỏ vào; None nếu điểm không thuộc ô nào."""
    if not pos:
        return None
    x, y = float(pos[0]), float(pos[1])
    for c in cards:
        for ln in c["lines"]:
            h = float(ln.get("h") or 0) / 2 + 3
            if _left(ln) - 3 <= x <= _right(ln) + 3 and abs(float(ln["y"]) - y) <= h:
                return c
    return None


def is_marker(text, marker_alts) -> bool:
    """Dòng là dòng mốc: các TỪ của dòng BẮT ĐẦU bằng các từ của một cách viết mốc («Paid:» → «paid 97»)."""
    w = words(text)
    for a in marker_alts or []:
        m = words(a)
        if m and w[:len(m)] == m:
            return True
    return False


def group_cards(lines: list, size, marker_alts, band=BAND) -> list:
    """Gom các dòng chữ của MỘT ảnh thành các ô: [{lines, partial, fp, col, y}]. Cột = các dòng mốc có mép trái gần nhau; ô kéo từ mép trái
    cột tới mép trái cột kế (cột cuối: thêm một bước cột), dọc từ UP trên tới DOWN dưới dòng mốc (`band` = (UP, DOWN, TOL)); mỗi dòng về dòng mốc gần nhất trong cột.
    Ô có dòng chạm mép màn hình / tràn mép phải = ô bị CẮT (partial) — không bao giờ được chọn."""
    W, H = size
    up, down, tol = band
    if not marker_alts or not lines:
        return []
    edge = lambda ln: _left(ln) <= 3 or _right(ln) >= W - 3
    # dòng mốc chạm mép màn hình vẫn tạo ô (bị cắt): để biết «chữ gói + giá» thấy được thuộc một ô bị cắt (chưa thấy đủ, lướt tiếp) chứ không
    # phải «không thuộc ô nào» (không chắc)
    marks = sorted([ln for ln in lines if is_marker(ln.get("text"), marker_alts)], key=_left)
    cols = []
    for m in marks:
        if cols and abs(_left(m) - cols[-1]["left"]) <= 0.06 * W:
            cols[-1]["marks"].append(m)
        else:
            cols.append({"left": _left(m), "marks": [m]})
    pitch = min((b["left"] - a["left"] for a, b in zip(cols, cols[1:])), default=None)
    out, spans = [], []
    for i, c in enumerate(cols):
        x0 = c["left"] - tol * W
        x1 = (cols[i + 1]["left"] - tol * W) if i + 1 < len(cols) else (c["left"] + pitch - tol * W if pitch else W)
        ms = sorted(c["marks"], key=lambda m: float(m["y"]))
        for m in ms:
            mine = []
            for ln in lines:
                if not (x0 <= _left(ln) < x1):
                    continue
                dy = float(ln["y"]) - float(m["y"])
                if dy < -up * H or dy > down * H:
                    continue
                if min(ms, key=lambda q: abs(float(ln["y"]) - float(q["y"]))) is not m:
                    continue
                mine.append(ln)
            mine.sort(key=lambda ln: (float(ln["y"]), float(ln["x"])))
            if i + 1 < len(cols) and mine:
                spans.append(max(_right(ln) for ln in mine) - c["left"])     # bề rộng chữ của một ô ĐỦ (cột có cột kế bên phải)
            # Ô bị cắt: có dòng chạm mép màn hình, hoặc (cột cuối bên phải) khoảng của ô — tới mép trái cột kế theo bước cột — vượt mép phải
            # màn hình (phần khuất có thể mang chữ phụ, vd «+ 1 player» nằm sát mép phải ô). Ô bị cắt không bao giờ được chọn / đếm; thấy gói ở
            # ô bị cắt = «chưa thấy đủ, lướt tiếp» (stepexec._decide).
            out.append({"col": i, "y": float(m["y"]), "lines": mine, "partial": any(edge(ln) for ln in mine) or x1 > W, "fp": fingerprint(mine)})
    # cột cuối mà chữ của một ô đủ (đo ở các cột khác) vượt mép phải cũng là bị cắt (khi chỉ có một cột thì không đo được bước cột)
    if spans and cols:
        last, span = len(cols) - 1, max(spans)
        for c in out:
            if c["col"] == last and cols[last]["left"] + span > W - 3:
                c["partial"] = True
    return out


def matches(card: dict, alts, near_alts, size, direction, need=(), deny=()):
    """Ô `card` (không bị cắt) là ô của gói không: chữ gói + giá cùng ô (cùng luật pick_card, chỉ trong các dòng của ô) + đủ `need` + không
    `deny`. Trả vị trí bấm hoặc None."""
    if card["partial"]:
        return None
    pos = pick_card(card["lines"], alts, near_alts, size, direction)
    if not pos:
        return None
    if any(not card_has(card, x) for x in need or ()):
        return None
    if any(card_has(card, x) for x in deny or ()):
        return None
    return pos


def pick_package_card(lines: list, size, alts, near_alts, direction, ident: dict, grouped=None):
    """Chọn ô của gói trên MỘT ảnh theo nhận diện `ident` {marker, need, deny}: (vị trí, "", ô) khi đúng một ô; (None, "", None) khi không ô
    nào; (None, lý do, None) khi KHÔNG CHẮC (không có mốc / từ hai ô trở lên)."""
    marker = (ident or {}).get("marker") or []
    if not marker:
        return None, "pool chưa khai dòng mốc của ô gói (luật «card_marker»)", None
    hits = []
    for c in (grouped if grouped is not None else group_cards(lines, size, marker)):
        p = matches(c, alts, near_alts, size, direction, (ident or {}).get("need") or (), (ident or {}).get("deny") or ())
        if p:
            hits.append((p, c))
    if len(hits) > 1:
        return None, "có %d ô cùng khớp gói trên màn hình — không đoán" % len(hits), None
    if not hits:
        return None, "", None
    return hits[0][0], "", hits[0][1]


class CardBook:
    """Sổ các ô KHÁC NHAU thấy được khi lướt cả danh sách. Hai lần thấy là CÙNG một ô chỉ khi CHỨNG MINH được: dấu vân tay giống (same_fp —
    cho phép OCR lệch một dòng), không phía nào mâu thuẫn, VÀ có ít nhất một phía (trước / sau trên màn) mà cả hai lần đều biết hàng xóm và
    hàng xóm đó cũng giống. Không có phía nào so được — vd một lần là ô đầu trang (chỉ biết hàng xóm sau), một lần là ô cuối trang (chỉ biết
    hàng xóm trước): danh sách tự trượt theo trang thì không phân biệt được «một ô thấy hai lần» với «hai ô giống nhau ở hai chỗ» → tính là
    HAI ô (sai về phía từ chối: gói báo «TRÙNG», không bao giờ giấu một ô trùng). Hai ô trên CÙNG một màn không bao giờ gộp."""

    def __init__(self):
        self.cards = []                     # [{fp, fps, prevs, nexts, card, seen}] — fps / prevs / nexts: mọi cách đọc đã thấy; seen: mọi lần thấy
        self.last = set()                   # mục trong sổ có mặt ở màn ghi NGAY TRƯỚC (chỉ được nối với các mục này)

    @staticmethod
    def _any(xs, y):
        return any(same_fp(x, y) for x in xs)

    def add_screen(self, cards: list) -> list:
        """Ghi các ô của một màn hình (theo thứ tự trên màn hình); trả chỉ số trong sổ của từng ô không bị cắt (None cho ô bị cắt)."""
        ids, taken = [], set()
        for i, c in enumerate(cards):
            if c["partial"]:
                ids.append(None)
                continue
            prev = cards[i - 1]["fp"] if i > 0 and not cards[i - 1]["partial"] else None
            nxt = cards[i + 1]["fp"] if i + 1 < len(cards) and not cards[i + 1]["partial"] else None
            hit = None
            for k, s in enumerate(self.cards):
                # chỉ nối với ô đã thấy ở MÀN NGAY TRƯỚC (lướt lần lượt thì ô thấy lại nằm ở màn liền trước, hoặc là cùng màn nhìn lại) —
                # một ô «giống» ở chỗ xa trong danh sách không bao giờ được coi là ô đã thấy
                if k in taken or k not in self.last or not self._any(s["fps"], c["fp"]):
                    continue
                # bằng chứng: một phía mà cả hai lần đều biết hàng xóm và hàng xóm giống (cũng chỉ chịu một dòng đọc sai); không phía nào mâu thuẫn
                p_ok = prev is not None and bool(s["prevs"]) and self._any(s["prevs"], prev)
                n_ok = nxt is not None and bool(s["nexts"]) and self._any(s["nexts"], nxt)
                p_bad = prev is not None and bool(s["prevs"]) and not p_ok
                n_bad = nxt is not None and bool(s["nexts"]) and not n_ok
                if (p_ok or n_ok) and not p_bad and not n_bad:
                    hit = k
                    break
            if hit is None:
                self.cards.append({"fp": c["fp"], "fps": [], "prevs": [], "nexts": [], "card": c, "seen": []})
                hit = len(self.cards) - 1
            s = self.cards[hit]
            for lst, v in ((s["fps"], c["fp"]), (s["prevs"], prev), (s["nexts"], nxt)):
                if v is not None and v not in lst:
                    lst.append(v)
            s["seen"].append(c)
            ids.append(hit)
            taken.add(hit)
        if any(i is not None for i in ids):
            self.last = {i for i in ids if i is not None}
        return ids

    def __len__(self):
        return len(self.cards)
