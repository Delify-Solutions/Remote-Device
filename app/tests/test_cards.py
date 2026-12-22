#!/usr/bin/env python3
"""
Kiểm nhận diện Ô GÓI (app/cards.py) trên dòng chữ OCR của 7 ảnh cửa hàng eFootball THẬT (iPhone 8 ngang, cửa hàng ¥, 2026-12-17) —
app/tests/fixtures/efootball-shop-jpy/*.json (chỉ chữ + toạ độ, không có ảnh).

    python app/tests/test_cards.py
"""
from __future__ import annotations
import json, os, types, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import cards, stepexec     # noqa: E402

PASS = FAIL = 0
FIX = os.path.join(HERE, "fixtures", "efootball-shop-jpy")
MARKER = ["Paid:"]
SHOTS = ["00", "01", "02", "03", "04", "05", "06"]
# (mã, chữ gói, giá ¥ như thẻ hiện, «1 lần»?) — đúng danh sách đã đọc từ game
PACKAGES = [("sale_190", "190", "¥120", True), ("sale_800", "800", "¥590", True), ("sale_1500", "1,500|1500", "¥1,160", True),
            ("starter_bambang", "10", "¥90", True), ("starter_suarez", "50", "¥100", True), ("starter_casillas", "100", "¥300", True),
            ("coin_100", "100", "¥120", False), ("coin_300", "300", "¥360", False), ("coin_500", "500", "¥590", False),
            ("coin_1000", "1,000|1000", "¥1,160", False), ("coin_2000", "2,000|2000", "¥2,280", False), ("coin_3000", "3,000|3000", "¥3,300", False),
            ("coin_5000", "5,000|5000", "¥5,300", False), ("coin_10000", "10,000|10000", "¥10,000", False), ("coin_15000", "15,000|15000", "¥14,800", False)]


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → " + json.dumps(ctx, ensure_ascii=False, default=str)[:400]))


def load():
    out = []
    for k in SHOTS:
        d = json.load(open(os.path.join(FIX, "shop-%s.json" % k), encoding="utf-8"))
        out.append((k, d["lines"], tuple(d["size"])))
    return out


def strip_of(shots):
    """Dựng lại CẢ danh sách gói thành một dải ngang liền từ 7 ảnh (ảnh k bắt đầu ở cột FIRST[k], bước cột 590 px) → view(off) = những dòng
    chữ thấy được khi danh sách dừng lệch `off` px (dòng chạm mép bị cắt chữ như OCR thật). Lề cuối danh sách đo trên ảnh cuối thật (chữ ô
    cuối tới 868 px / 1334). Dùng để thử lướt dừng ở MỌI vị trí (không chỉ đúng trang như ảnh chụp)."""
    W, H, PITCH, FIRST = 1334, 750, 590, [0, 2, 4, 6, 8, 9, 9]
    fixed, strip, seen = [], [], set()
    for k, (_name, lines, _size) in enumerate(shots):
        for ln in lines:
            L, R = ln["x"] - ln["w"] / 2, ln["x"] + ln["w"] / 2
            if ln["y"] < 60 or ln["y"] > 640:
                if k == 0:
                    fixed.append(dict(ln))
                continue
            if L <= 3 or R >= W - 3:
                continue
            ax = ln["x"] + FIRST[k] * PITCH
            key = (round(ax / 25), round(ln["y"] / 25), ln["text"])
            if key in seen or any(abs(s["ax"] - ax) < 30 and abs(s["y"] - ln["y"]) < 20 and s["text"] == ln["text"] for s in strip):
                continue
            seen.add(key)
            strip.append(dict(ln, ax=ax))
    maxoff = int(max(s["ax"] + s["w"] / 2 for s in strip) + 466 - W)

    def view(off):
        out = [dict(f) for f in fixed]
        for s in strip:
            x = s["ax"] - off
            L, R = x - s["w"] / 2, x + s["w"] / 2
            if R <= 0 or L >= W:
                continue
            t = s["text"]
            if L < 0 or R > W:
                n = int(len(t) * (min(R, W) - max(L, 0)) / s["w"])
                if n <= 0:
                    continue
                t = t[:n] if R > W else t[-n:]
                L, R = max(L, 0), min(R, W)
            out.append({"text": t, "x": (L + R) / 2, "y": s["y"], "w": R - L, "h": s["h"]})
        return out
    col = lambda off, pos: int((pos[0] + off - 118 + 60) // PITCH)
    return view, maxoff, col


def main():
    shots = load()
    print("== 1. Gom ô + ghép màn hình ==")
    book = cards.CardBook()
    header_leak = []
    for k, lines, size in shots:
        cs = cards.group_cards(lines, size, MARKER)
        book.add_screen(cs)
        header_leak += [k for c in cs for ln in c["lines"] if cards.line_has(ln["text"], "Terms of Use") or cards.line_has(ln["text"], "Product Details")]
    ok(len(book) == 15, "7 ảnh → đúng 15 ô khác nhau (ô thấy ở nhiều ảnh chỉ tính một lần)", [" | ".join(s["fp"]) for s in book.cards])
    ok(not header_leak, "không ô nào dính chữ đầu / chân trang", header_leak)
    ok(all(c["partial"] for k, lines, size in shots for c in cards.group_cards(lines, size, MARKER) if any(float(ln["x"]) + float(ln["w"]) / 2 >= size[0] - 3 for ln in c["lines"])),
       "ô chạm mép phải → bị đánh dấu CẮT")
    ok(cards.group_cards(shots[0][1], shots[0][2], []) == [], "pool không khai dòng mốc → không gom (không đoán)")

    print("== 2. Chọn ô của từng gói (chữ gói + giá cùng ô) ==")
    for code, text, price, once in PACKAGES:
        found, picked = [], []
        for k, lines, size in shots:
            pos, why, c = cards.pick_package_card(lines, size, stepexec.alternatives(text), stepexec.alternatives(price), "below", {"marker": MARKER})
            if why:
                found.append((k, why))
            elif pos:
                old = stepexec.pick_card(lines, stepexec.alternatives(text), stepexec.alternatives(price), size, "below")
                picked.append((k, old == pos, cards.card_has(c, "Remaining: 1")))
        good = picked and all(same for _k, same, _l in picked) and all(left == once for _k, _s, left in picked) and not found
        ok(good, "%-16s → đúng 1 ô / ảnh, trùng ô cách cũ chọn, «Remaining: 1» %s" % (code, "có" if once else "không"), {"picked": picked, "doubt": found})

    print("== 3. Chữ phụ khớp theo TỪ ==")
    l = {"text": "Free: 323"}
    ok(not cards.line_has(l["text"], "Free: 3") and cards.line_has("Free: 3", "Free: 3") and cards.line_has("Starter Set: Luis Suärez", "Suarez")
       and cards.line_has("1,500", "1500") and not cards.line_has("15000", "1500"), "«Free: 3» ≠ «Free: 323»; «Suarez» khớp «Suärez»; «1,500» = «1500» ≠ «15000»")
    k, lines, size = shots[3]                                   # 100 coin (Paid 97 / Free 3) và 500 coin cùng màn
    p1, why1, _ = cards.pick_package_card(lines, size, ["100"], ["¥120"], "below", {"marker": MARKER, "need": ["Free: 3"]})
    p2, why2, _ = cards.pick_package_card(lines, size, ["100"], ["¥120"], "below", {"marker": MARKER, "need": ["Casillas"]})
    p3, why3, _ = cards.pick_package_card(lines, size, ["100"], ["¥120"], "below", {"marker": MARKER, "deny": ["Paid: 97"]})
    ok(p1 and not why1 and p2 is None and not why2 and p3 is None, "need đúng → chọn; need sai / deny trúng → không chọn ô nào", [p1, why1, p2, why2, p3, why3])
    k, lines, size = shots[2]
    pt, whyt, ct = cards.pick_package_card(lines, size, ["Starter Set: Luis Suárez"], ["¥100"], "below", {"marker": MARKER})
    ok(pt and not whyt and cards.card_has(ct, "Paid: 50"), "gói KHÔNG có số coin: neo bằng tiêu đề nguyên dòng + giá → đúng ô", [pt, whyt])
    pt2, _, _ = cards.pick_package_card(lines, size, ["Starter Set"], ["¥100"], "below", {"marker": MARKER, "need": ["Suarez"]})
    ok(pt2 is None, "mẩu tiêu đề làm neo (không nguyên dòng) → không khớp — dùng «need» cho mẩu chữ")

    print("== 4. Trùng ô → không đoán ==")
    k, lines, size = shots[3]
    # dựng màn có HAI ô 100 coin · ¥120 giống hệt: thay ô 500 coin (cột 2, hàng trên) bằng bản sao ô 100 coin (cột 1, hàng trên)
    marks = sorted([ln for ln in lines if cards.is_marker(ln["text"], MARKER) and float(ln["y"]) < 300], key=lambda ln: float(ln["x"]))
    dx = float(marks[1]["x"]) - float(marks[0]["x"])
    top0 = [ln for ln in lines if float(ln["y"]) < 330 and float(ln["x"]) < marks[0]["x"] + dx / 2 and float(ln["y"]) > 100]
    dup = [ln for ln in lines if not (float(ln["y"]) < 330 and float(ln["y"]) > 100 and marks[1]["x"] - dx / 2 < float(ln["x"]) < marks[1]["x"] + dx / 2)]
    dup += [dict(ln, x=float(ln["x"]) + dx) for ln in top0]
    pd, whyd, _ = cards.pick_package_card(dup, size, ["100"], ["¥120"], "below", {"marker": MARKER})
    ok(pd is None and "2 ô" in whyd, "hai ô giống hệt (số coin + giá) trên cùng màn hình → không chọn, báo lý do", [pd, whyd])
    F = lambda *fps: [{"fp": (f,), "partial": False} for f in fps]
    b2 = cards.CardBook()
    b2.add_screen(F("a", "x", "y"))
    b2.add_screen(F("x", "y", "b"))
    ok(len(b2) == 4, "cùng một ô thấy ở hai màn liền nhau, có hàng xóm CHUNG chứng minh (x → y ở cả hai màn) → một ô: a, x, y, b", [s["fp"] for s in b2.cards])
    b2.add_screen(F("c", "x", "d"))
    ok(len(b2) == 7, "ô giống hệt nhưng hàng xóm KHÁC → tính là ô khác (không gộp nhầm hai ô trùng)", [s["fp"] for s in b2.cards])
    b3b = cards.CardBook()
    b3b.add_screen(F("w", "x"))                          # x ở CUỐI trang (chỉ biết hàng xóm trước)
    b3b.add_screen(F("x", "z"))                          # x ở ĐẦU trang sau (chỉ biết hàng xóm sau)
    ok(len(b3b) == 4, "hai lần thấy ở hai mép trang (không phía nào so được) → KHÔNG chứng minh được là một ô → tính là hai (danh sách theo trang: "
       "có thể là hai ô trùng ở hai chỗ)", [s["fp"] for s in b3b.cards])

    # ô TRÙNG thật ở mép trang (dựng từ ảnh thật): không bao giờ được đếm thành một ô
    import catalog

    def count_on(screens, pkg):
        bk = cards.CardBook()
        for L, S0 in screens:
            cs = cards.group_cards(L, S0, MARKER)
            for c in cs:
                c["size"] = S0
            bk.add_screen(cs)
        found = [dict(s["card"], seen=list(s["seen"])) for s in bk.cards]
        return catalog.match(found, [pkg], "JPY")["packages"][pkg["code"]]["count"]
    raw = [(lines, size) for _k, lines, size in shots]
    suarez = {"code": "starter_suarez", "ocr_text": "50", "prices": {"JPY": {"display": "¥100"}}}
    twin_counts = []
    for title in ("Starter Set: Kylian Test", "Starter Set: Luis Suärez"):     # Starter Set KHÁC tên / GIỐNG HỆT, cùng 50 coin · ¥100, thay ô Bambang
        rep = {"Starter Set: Bambang Pamungkas": title, "10": "50", "Paid: 10": "Paid: 50", "90": "100"}
        scr = list(raw)
        scr[1] = ([dict(ln, text=rep.get(ln["text"], ln["text"])) if 600 < ln["x"] < 1000 else dict(ln) for ln in raw[1][0]], raw[1][1])
        twin_counts.append(count_on(scr, suarez))
    ok(twin_counts == [2, 2], "hai ô Starter Set cùng 50 coin · ¥100 ở hai trang (khác tên / giống hệt, ở mép trang) → gói báo 2 ô (TRÙNG), không gộp",
       twin_counts)
    Fx = lambda *t: {"fp": tuple(t), "partial": False}
    A190 = ("190", "paid 97", "free 93", "120", "remaining 1")
    pages = [[Fx(*A190), Fx("800", "paid 477", "free 323", "590", "remaining 1")],
             [Fx("1500", "paid 937", "free 563", "1160", "remaining 1"), Fx("starter set bambang pamungkas", "10", "paid 10", "free 0", "90", "remaining 1")],
             [Fx("100", "paid 97", "free 3", "120"), Fx("300", "paid 291", "free 9", "360"), Fx("500", "paid 477", "free 23", "590"), None]]
    near = []
    for last in (("190", "paid 97", "free 93", "120"), A190):    # ô thường 190 · ¥120 (không «Remaining») / ô y hệt — ở mép đối diện, cách 2 trang
        pages[2][3] = Fx(*last)
        bk = cards.CardBook()
        hits = set()
        for scr in pages:
            for c, k in zip(scr, bk.add_screen(scr)):
                if c["fp"][0] == "190":
                    hits.add(k)
        near.append(len(hits))
    ok(near == [2, 2], "ô 190 · ¥120 có / không «Remaining» (hoặc y hệt) ở mép đối diện của hai trang xa nhau → 2 ô khác nhau", near)
    # «khu soi gương»: trang đầu là ô sale CÙNG gói với lưới coin (100 · ¥120, 300 · ¥360) + «Remaining: 1» → mỗi gói thật sự có 2 ô
    rep = {"190": "100", "Free: 93": "Free: 3", "800": "300", "Paid: 477": "Paid: 291", "Free: 323": "Free: 9", "590": "360"}
    mir = [dict(ln, text=rep.get(ln["text"], ln["text"])) if ln["x"] < 1200 else dict(ln) for ln in raw[0][0]]
    scr_m = [(mir, raw[0][1])] + raw[1:]
    cm = [count_on(scr_m, {"code": c, "ocr_text": x, "prices": {"JPY": {"display": pr}}}) for c, x, pr in (("coin_100", "100", "¥120"), ("coin_300", "300", "¥360"))]
    ok(cm == [2, 2], "khu ô sale «soi gương» lưới coin (cùng chữ gói + giá, thêm «Remaining: 1», ở trang xa) → coin_100 / coin_300 mỗi gói 2 ô (TRÙNG)", cm)
    d0l, d0s = raw[0]
    misread = [dict(ln, text=("0" if ln["text"] == "190" else ln["text"])) for ln in d0l]
    ok(count_on([(misread, d0s), (d0l, d0s)], {"code": "sale_190", "ocr_text": "190", "prices": {"JPY": {"display": "¥120"}}}) == 1,
       "OCR đọc sai chữ gói ở LẦN THẤY ĐẦU («190» → «0»), lần sau đọc đúng → «Danh mục» vẫn nhận ra gói (đối chiếu mọi lần thấy), đúng 1 ô")

    print("== 5. Nối vào bước tìm ô / luồng đơn (màn hình giả lướt qua 7 ảnh thật) ==")
    import jobflow
    import numpy as np

    class Screen:
        """Danh sách gói giả: mỗi lần lướt trái sang ảnh kế, lướt phải về ảnh trước; đứng ở đầu / cuối thì lướt không đổi gì.
        `swallow`: các lần lướt (đếm từ 1) bị NUỐT — báo lướt được nhưng màn hình không đổi (máy chậm / con trỏ hụt); `fail`: các lần lướt
        HỎNG (báo lỗi); `jump`: {ảnh: ảnh mới} — ngay sau lần đọc chữ đầu tiên ở ảnh đó danh sách tự trôi sang ảnh mới (danh sách còn trôi)."""
        def __init__(self, seq, at=0, swallow=(), fail=(), jump=None, first=None):
            self.seq, self.at, self.swipes, self.swallow, self.fail, self.jump = seq, at, 0, set(swallow), set(fail), dict(jump or {})
            self.first = dict(first or {})              # {ảnh: chữ} — lần đọc ĐẦU ở ảnh đó trả chữ này (danh sách còn đang trượt)
        def screenshot(self):
            return np.zeros((self.seq[self.at][1][1], self.seq[self.at][1][0], 3), np.uint8)
        def text_lines(self, img=None):
            if self.at in self.first:
                return [dict(ln) for ln in self.first.pop(self.at)]
            out = [dict(ln) for ln in self.seq[self.at][0]]
            if self.at in self.jump:                     # {ảnh: ảnh mới} hoặc {ảnh: (ảnh mới, sau bao nhiêu lần đọc ở ảnh đó)}
                to, after = self.jump[self.at] if isinstance(self.jump[self.at], tuple) else (self.jump[self.at], 1)
                self.reads = getattr(self, "reads", 0) + 1
                if self.reads >= after:
                    self.jump.pop(self.at)
                    self.at, self.reads = to, 0
            return out

    class H:
        def __init__(self):
            self.sent = []
        def send(self, c):
            self.sent.append(c)

    class Nav:
        def __init__(self, seq, at=0, swallow=(), fail=(), jump=None, first=None):
            self.e, self.h, self.card_ident = Screen(seq, at, swallow, fail, jump, first), H(), None

    real = (stepexec.settle, stepexec.park, stepexec._card_swipe, stepexec._sleep, stepexec._doubt_shot)
    real_still = stepexec.settle_still

    def swipe(nav, direction):
        e = nav.e
        e.swipes += 1
        if e.swipes in e.fail:
            return False, "lướt hỏng giữa chừng", True
        if e.swipes in e.swallow:
            return True, "", True
        e.at = min(len(e.seq) - 1, e.at + 1) if direction == "left" else max(0, e.at - 1)
        return True, "", False
    stepexec.settle = lambda nav, abort=None, cap=None: nav.e.screenshot()
    stepexec.settle_still = lambda nav, abort=None, cap=None: (nav.e.screenshot(), True)     # màn giả: chụp là đã đứng yên
    stepexec.park = lambda nav: None
    stepexec._card_swipe = swipe
    stepexec._sleep = lambda *a, **k: None
    shots_saved = []
    stepexec._doubt_shot = lambda nav, img, why: shots_saved.append(why)
    try:
        seq = [(lines, size) for _k, lines, size in shots]
        step = {"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "scroll": "left", "timeout": 0}

        def find(code, text, price, ident, at=0, s=None):
            nav = Nav(s or seq, at)
            card = stepexec.card_opts(step, {"package.ocr_text": text, "package.price_text": price})
            card["ident"] = ident
            pos, why, acted = stepexec._find_card(nav, stepexec.alternatives(text), card, 0)
            return pos, why, card, nav
        pos, why, card, nav = find("coin_5000", "5,000|5000", "¥5,300", {"marker": MARKER, "need": [], "deny": [], "scan": "first"})
        ok(pos and not why and card.get("matched") and nav.e.at == 4, "tìm ô thường (lướt tới ảnh có ô 5.000): cách mới + cũ cùng chọn", [pos, why, nav.e.at])
        pos, why, card, nav = find("coin_5000", "5,000|5000", "¥5,300", {"marker": MARKER, "need": [], "deny": [], "scan": "all"})
        ok(pos and not why and card["ident"].get("fp") and nav.e.swipes > 6,
           "«quét hết danh sách»: ô 5.000 thấy ở 3 ảnh nhưng là MỘT ô → quét hết, quay lại, bấm được", [pos, why, nav.e.swipes])
        # cuối danh sách có thêm một ô 100 coin · ¥120 Y HỆT nhưng đứng cạnh ô KHÁC (bỏ ô 300 coin khỏi màn) → hai ô thật sự khác nhau
        l3, s3 = seq[3]
        # (ảnh 05 và 06 là cùng một màn — cuối danh sách thật: lướt không đổi) → chèn màn trùng TRƯỚC cuối danh sách
        dup_seq = seq[:5] + [([ln for ln in l3 if not (float(ln["x"]) < 400 and 380 < float(ln["y"]) < 620)], s3)] + seq[5:]
        pos, why, card, nav = find("coin_100", "100", "¥120", {"marker": MARKER, "need": [], "deny": [], "scan": "all"}, s=dup_seq)
        ok(pos is None and card.get("doubt") and "2 ô" in card["doubt"], "«quét hết danh sách» thấy 2 ô khác nhau cùng khớp gói → KHÔNG bấm, báo không chắc", [pos, why])
        pos, why, card, nav = find("coin_100", "100", "¥120", {"marker": [], "need": ["Free: 3"], "deny": [], "scan": "first"})
        ok(pos is None and card.get("doubt") and "card_marker" in card["doubt"], "gói có chữ phụ mà pool chưa khai dòng mốc → không bấm, báo rõ", why)
        pos, why, card, nav = find("coin_100", "100", "¥120", {"marker": [], "need": [], "deny": [], "scan": "first"}, at=3)
        ok(pos and not why and not card.get("doubt"), "gói không khai gì thêm + pool chưa có mốc → như cũ", why)
        # luồng đơn: kiểm «còn 1 lượt» trên ô đã gom
        rules = [{"when": "card_marker", "value": "Paid:"}]
        steps = {"purchase": [step], "login": [], "finish": []}

        def flow(item, at, s=None):
            f = jobflow.JobFlow(Nav(s or seq, at), None, {"id": "J9", "items": [item]}, {"rules": rules, "packages": [{"code": c, "ocr_text": x} for c, x, _p, _o in PACKAGES]}, steps)
            f.nav.card_ident = f._ident(item)
            pv = {"package.ocr_text": item["ocr_text"], "package.price_text": item["price_text"], "package.name": item["code"], "package.code": item["code"]}
            return f, f._once_left(item, pv)
        it = {"code": "sale_800", "ocr_text": "800", "price_text": "¥590", "limit_type": "once"}
        f, r = flow(it, 0)
        ok(r == (True, "") and f.nav.card_ident["marker"] == ["Paid:"], "luồng đơn: gói sale 800 · ¥590 — ô gom được + «Remaining: 1» (hai cách cùng nói còn lượt)", r)
        it2 = {"code": "starter_suarez", "ocr_text": "50", "price_text": "¥100", "limit_type": "once", "need": ["Suarez"]}
        f, r = flow(it2, 0)
        ok(r == (True, ""), "gói có chữ phụ lấy từ đơn (need «Suarez») → tìm đúng ô Starter Set, còn lượt", r)
        it3 = dict(it2, need=["Casillas"])
        f, r = flow(it3, 0)
        ok(r[0] is False and "đã mua" in r[1], "chữ phụ không khớp ô nào (đang ở cửa hàng) → gói không còn trên cửa hàng", r)
        ok(not f.once_proven, "…nhưng KHÔNG «chứng minh» (không bỏ qua + hoàn): pool không khai chữ mốc đầu danh sách («list_start») và gói "
           "thường không có giá để đối chiếu danh mục — «lướt không đổi» thôi chưa đủ", f.once_proven)
        real_has = cards.card_has
        cards.card_has = lambda c, x: False if "Remaining" in str(x) else real_has(c, x)
        try:
            f, r = flow(it, 0)
        finally:
            cards.card_has = real_has
        ok(r[0] is None and "không chắc" in r[1], "hai cách kiểm «còn 1 lượt» cho hai kết quả → lỗi máy (KHÔNG báo khách «đã mua», không mua)", r)
        k, lines, size = shots[0]
        twin = [(lines + [dict(ln, x=float(ln["x"]) + 0) for ln in []], size)]
        marks = sorted([ln for ln in lines if cards.is_marker(ln["text"], MARKER)], key=lambda ln: float(ln["x"]))
        dx = float(marks[1]["x"]) - float(marks[0]["x"])
        col0 = [ln for ln in lines if float(ln["x"]) < marks[0]["x"] + dx / 2 and float(ln["y"]) > 80]
        col1 = [ln for ln in lines if marks[1]["x"] - dx / 2 < float(ln["x"]) < marks[1]["x"] + dx / 2 and float(ln["y"]) > 80]
        twin = [([ln for ln in lines if ln not in col1] + [dict(ln, x=float(ln["x"]) + dx) for ln in col0], size)]
        f, r = flow({"code": "sale_190", "ocr_text": "190", "price_text": "¥120", "limit_type": "once"}, 0, s=twin)
        ok(r[0] is None, "hai ô sale 190 giống hệt trên màn hình → lỗi máy (không đoán, không báo «đã mua»)", r)
        nav = Nav(dup_seq, 0, swallow={5})                   # #1–#2: về đầu; #3–#4: tới ảnh 2; #5 (giữa danh sách) bị nuốt
        card = stepexec.card_opts(step, {"package.ocr_text": "100", "package.price_text": "¥120"})
        card["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": "all"}
        pos, why, _a = stepexec._find_card(nav, stepexec.alternatives("100"), card, 0)
        ok(pos is None and nav.h.sent == [], "«quét hết»: lần lướt bị nuốt giữa chừng vẫn quét tới cuối → thấy ô trùng phía sau, không bấm", [pos, why])
        ok(shots_saved, "lúc nhận diện không chắc: có lưu ảnh để dò lại")

        print("== 5b. Lỗi máy không bao giờ thành «đã mua»; ô trùng khi lướt; nhận diện không bị tắt ngầm ==")
        b3 = cards.CardBook()
        x = {"fp": ("sale", "190"), "partial": False}
        ok(b3.add_screen([x, dict(x)]) == [0, 1] and len(b3) == 2, "hai ô GIỐNG HỆT trên cùng một màn → hai ô (không bao giờ gộp)")
        r = catalog_twin = None
        ok(cards.fingerprint([{"text": "27 day(s) 11 hr(s)"}, {"text": "Paid: 97"}]) == cards.fingerprint([{"text": "27 day(s) 10 hr(s"}, {"text": "Paid: 97"}])
           and cards.fingerprint([{"text": "Free: 3"}]) != cards.fingerprint([{"text": "Free: 323"}]),
           "dòng đếm ngược («27 day(s) 11 hr(s)») không vào dấu vân tay ô — cùng ô thấy ở hai lúc vẫn là một ô")
        # cùng một ô thấy hai lần mà OCR đọc lệch một dòng (đo thật: «190» đọc thành «0») vẫn là MỘT ô; ô khác gói không bị gộp
        sale = ("190", "paid 97", "free 93", "120", "remaining 1")
        ok(cards.same_fp(sale, ("0", "paid 97", "free 93", "120", "remaining 1")) and not cards.same_fp(sale, sale[:4])
           and cards.same_fp(("10000", "paid 8078", "free 1922", "10000"), ("10000", "paid 8078", "free 1928", "10000"))
           and not cards.same_fp(("100", "paid 97", "free 3", "120"), sale)
           and not cards.same_fp(("startor set luis suarez", "50", "paid 50", "free 0", "100", "remaining 1"),
                                 ("1 player", "starter set iker casillas", "100", "paid 100", "free 0", "300", "remaining 1")),
           "OCR đọc SAI một dòng → vẫn giống (kể cả ô 10,000 có hai dòng «10000»); THÊM / THIẾU một dòng (vd «Remaining: 1») hay khác gói → khác ô")
        b4 = cards.CardBook()
        b4.add_screen([{"fp": sale, "partial": False}, {"fp": ("800", "paid 477", "free 323", "590", "remaining 1"), "partial": False}])
        b4.add_screen([{"fp": ("0", "paid 97", "free 93", "120", "remaining 1"), "partial": False}, {"fp": ("800", "paid 477", "free 323", "590", "remaining 1"), "partial": False}])
        ok(len(b4) == 2, "lướt không đổi trang mà OCR đọc «190» thành «0» → sổ vẫn 2 ô (không có ô ảo → không «TRÙNG» oan)", [s["fp"] for s in b4.cards])
        unstable = []
        for k, (L0, S0) in enumerate(seq):                    # chữ đọc lệch ±3 px theo chiều dọc (OCR mỗi lần mỗi khác) → dấu vân tay ô KHÔNG đổi
            base = [c["fp"] for c in cards.group_cards(L0, S0, MARKER)]
            for dy in (-3, 3):
                moved = [ln if cards.is_marker(ln["text"], MARKER) else dict(ln, y=float(ln["y"]) + dy) for ln in L0]
                if [c["fp"] for c in cards.group_cards(moved, S0, MARKER)] != base:
                    unstable.append((k, dy))
        ok(not unstable, "chữ đọc lệch ±3 px theo chiều dọc: mọi ô giữ nguyên dấu vân tay (dòng «+ 1 player» của Starter Set không lúc có lúc không)", unstable)
        L3, S3 = seq[3]
        bad = []
        for sh in (100, 200, 300, 375):                  # danh sách đứng lệch phải đủ kiểu: cột phải không bị coi là «bị cắt» khi chữ còn đủ
            L2 = [dict(ln, x=float(ln["x"]) + sh) for ln in L3 if float(ln["x"]) + sh + float(ln.get("w") or 0) / 2 <= S3[0]]
            for code, txt, price, _o in PACKAGES:
                cd = {"near_alts": stepexec.alternatives(price), "dir": "below", "ident": {"marker": MARKER, "need": [], "deny": [], "scan": "first"}}
                _p, w = stepexec._decide(L2, S3, stepexec.alternatives(txt), cd)
                if w:
                    bad.append((sh, code, w[:60]))
        ok(not bad, "danh sách lệch phải 100–375 px: không gói nào bị «không chắc» oan (ô cắt = chưa thấy, lướt tiếp)", bad[:3])
        # lướt HỎNG khi tìm ô gói «1 lần» → lỗi máy, không phải «đã mua»
        f = jobflow.JobFlow(Nav(seq, 0, fail={1}), None, {"id": "J9", "items": [it]}, {"rules": rules, "packages": [{"code": c, "ocr_text": x} for c, x, _p, _o in PACKAGES]}, steps)
        it_far = {"code": "coin_5000", "ocr_text": "5,000|5000", "price_text": "¥5,300", "limit_type": "once"}
        f.nav.card_ident = f._ident(it_far)
        r = f._once_left(it_far, {"package.ocr_text": "5,000|5000", "package.price_text": "¥5,300", "package.name": "x", "package.code": "coin_5000"})
        ok(r[0] is None and "lướt" in r[1], "lướt danh sách HỎNG khi tìm ô gói «1 lần» → lỗi máy (không báo khách «đã mua»)", r)
        # «quét hết»: lướt ngược về ô đã quét bị hỏng → không chắc
        nav = Nav(seq, 0)                                # ô 100 coin chỉ ở ảnh 3: quét hết (9 lần lướt) rồi phải lướt NGƯỢC về
        cd = stepexec.card_opts(step, {"package.ocr_text": "100", "package.price_text": "¥120"})
        cd["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": "all"}
        real_swipe = stepexec._card_swipe
        calls = {"n": 0}

        def flaky(nav_, d):
            calls["n"] += 1
            if calls["n"] >= 10:                         # các lần lướt NGƯỢC về ô đã quét (sau khi đã quét hết) bị hỏng
                return False, "lướt hỏng", True
            return real_swipe(nav_, d)
        stepexec._card_swipe = flaky
        try:
            pos, why, acted = stepexec._find_card(nav, stepexec.alternatives("100"), cd, 0)
        finally:
            stepexec._card_swipe = real_swipe
        ok(pos is None and cd.get("doubt"), "«quét hết»: lướt ngược về ô đã quét bị hỏng → không chắc (lỗi máy), không bấm", [pos, why, calls["n"]])
        nav = Nav(seq, 3)
        cd = stepexec.card_opts(step, {"package.ocr_text": "9,999", "package.price_text": "¥9,999"})
        cd["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": "all"}
        pos, why, acted = stepexec._find_card(nav, stepexec.alternatives("9,999"), cd, 0)
        ok(pos is None and acted is False and not cd.get("doubt"), "«quét hết» không thấy gói: các cú lướt HOÀN TẤT không tính là đã chạm máy", [why, acted])
        # pool khai SAI chữ mốc (cửa hàng ngôn ngữ khác / OCR đọc sai mốc) + gói có chữ phụ → lỗi máy, không phải «đã mua»
        rules_bad = [{"when": "card_marker", "value": "Bezahlt:"}]
        f = jobflow.JobFlow(Nav(seq, 0), None, {"id": "J9", "items": [it2]}, {"rules": rules_bad, "packages": [{"code": c, "ocr_text": x} for c, x, _p, _o in PACKAGES]}, steps)
        f.nav.card_ident = f._ident(it2)
        r = f._once_left(it2, {"package.ocr_text": "50", "package.price_text": "¥100", "package.name": "x", "package.code": "starter_suarez"})
        ok(r[0] is None and "dòng mốc" in r[1], "dòng mốc không đọc được ở ô chứa «chữ gói + giá» → lỗi máy (không báo «đã mua»)", r)
        # hai ô GIỐNG HỆT ở hai chỗ khác nhau của danh sách, thấy lần lượt khi lướt (lần đầu danh sách còn trôi nên chưa bấm) → không bấm
        nav = Nav(dup_seq, 2, jump={3: 4})               # ở ảnh 3 thấy ô 100 coin (màn đã đứng), lúc nhìn lại để lấy vị trí thì danh sách đã trôi sang ảnh 4
        cd = stepexec.card_opts(step, {"package.ocr_text": "100", "package.price_text": "¥120"})
        cd["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": "first"}
        pos, why, acted = stepexec._find_card(nav, stepexec.alternatives("100"), cd, 0)
        ok(pos is None and cd.get("doubt") and "hai ô khác nhau" in cd["doubt"], "lướt thấy ô 100 coin, danh sách trôi, rồi thấy ô Y HỆT ở chỗ khác → không bấm", [pos, why])
        nav = Nav(seq, 2, jump={3: 3})
        cd = stepexec.card_opts(step, {"package.ocr_text": "100", "package.price_text": "¥120"})
        cd["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": "first"}
        pos, why, acted = stepexec._find_card(nav, stepexec.alternatives("100"), cd, 0)
        ok(pos and not why, "cùng MỘT ô thấy ở nhiều lần nhìn → vẫn bấm được", why)
        # ba kiểu hai cách chọn ô không khớp nhau (khi gói không khai thêm gì) → không bấm
        L3, S3 = seq[3]
        cdn = lambda: {"near_alts": stepexec.alternatives("¥120"), "dir": "below", "ident": {"marker": MARKER, "need": [], "deny": [], "scan": "first"}}
        real_pick = stepexec.pick_card
        try:
            good, _w = stepexec._decide(L3, S3, ["100"], cdn())
            stepexec.pick_card = lambda *a, **k: (good[0] + 300, good[1])
            p1, w1 = stepexec._decide(L3, S3, ["100"], cdn())
            stepexec.pick_card = lambda *a, **k: None
            p2, w2 = stepexec._decide(L3, S3, ["100"], cdn())
        finally:
            stepexec.pick_card = real_pick
        real_ppc = cards.pick_package_card
        try:
            cards.pick_package_card = lambda *a, **k: (None, "", None)
            p3, w3 = stepexec._decide(L3, S3, ["100"], cdn())
        finally:
            cards.pick_package_card = real_ppc
        ok(good and p1 is None and "hai ô khác nhau" in w1 and p2 is None and "cách cũ không thấy" in w2 and p3 is None and "không xác nhận" in w3,
           "cách cũ / mới: chọn hai ô khác nhau · cách cũ không thấy · cách mới không xác nhận → đều KHÔNG bấm", [w1, w2, w3])
        # bước bấm gói viết «{{ package.ocr_text }}» (có khoảng trắng) vẫn áp nhận diện; bước không tìm theo ô + gói có chữ phụ → lỗi cấu hình
        ok(stepexec.uses_var("{{ package.ocr_text }}", "package.ocr_text") and stepexec.uses_var("x {{package.ocr_text}}", "package.ocr_text")
           and not stepexec.uses_var("{{package.price_text}}", "package.ocr_text"), "nhận biến {{ package.ocr_text }} có / không có khoảng trắng")
        nav = Nav(seq, 3)
        nav.card_ident = {"marker": MARKER, "need": ["Free: 3"], "deny": [], "scan": "first"}
        try:
            stepexec.exec_step(nav, {"type": "tap_text", "text": "{{ package.ocr_text }}", "timeout": 0}, {"package.ocr_text": "100"})
            raised = ""
        except stepexec.ConfigError as e:
            raised = str(e)
        except Exception as e:
            raised = "khác: %r" % e
        ok("không tìm theo ô" in raised and nav.h.sent == [], "gói có chữ phụ + bước bấm gói không tìm theo ô → lỗi cấu hình, không bấm gì", raised)
        P = lambda **k: {"rules": [{"when": "card_marker", "value": "Paid:"}] if k.get("marker", True) else []}
        S = lambda **k: {"purchase": [dict({"type": "tap_text", "text": "{{ package.ocr_text }}"}, **k)]}
        ok(jobflow.ident_problem(P(), S(near="{{package.price_text}}")) == "" and "card_marker" in jobflow.ident_problem(P(marker=False), S(near="x"))
           and "không tìm theo ô" in jobflow.ident_problem(P(), S()) and "lướt danh sách" in jobflow.ident_problem(P(), S(near="x"), scan_all=True)
           and jobflow.ident_problem(P(), S(near="x", scroll="left"), scan_all=True) == "",
           "kiểm TRƯỚC khi đăng nhập: thiếu dòng mốc / bước mua không tìm theo ô / «quét hết» mà không lướt → từ chối (lỗi cấu hình)")

        print("== 5c. Lướt dừng ở MỌI vị trí (dải liền dựng từ 7 ảnh): không bấm nhầm ô, không báo nhầm «đã mua» ==")
        view, maxoff, col = strip_of(shots)
        WHERE = {"sale_190": 0, "sale_800": 1, "sale_1500": 2, "starter_bambang": 3, "starter_suarez": 4, "starter_casillas": 5, "coin_100": 6,
                 "coin_300": 6, "coin_500": 7, "coin_1000": 7, "coin_2000": 8, "coin_3000": 8, "coin_5000": 9, "coin_10000": 9, "coin_15000": 10}

        class StripScreen:
            def __init__(self, off, step, snap=False):
                self.off, self.step, self.swipes, self.snap = off, step, 0, snap
            def screenshot(self):
                return np.zeros((750, 1334, 3), np.uint8)
            def text_lines(self, img=None):
                return view(self.off)

        class StripNav:
            def __init__(self, off, step, snap=False):
                self.e, self.h, self.card_ident = StripScreen(off, step, snap), H(), None

        PAGE = 2 * 590                                   # máy thật (đo 2026-12-18): mỗi cú lướt danh sách tự trượt đúng MỘT trang = 2 cột

        def strip_swipe(nav_, direction):
            e = nav_.e
            e.swipes += 1
            d = PAGE if e.snap else e.step
            e.off = min(maxoff, e.off + d) if direction == "left" else max(0, e.off - d)
            return True, "", False
        seq_swipe, stepexec._card_swipe = stepexec._card_swipe, strip_swipe
        wrong, bought, bad, runs = [], [], [], 0
        modes = [(True, 0, s) for s in list(range(0, maxoff, PAGE)) + [maxoff]] + [(False, w, s) for w in (734, 450) for s in list(range(0, maxoff + 1, 422)) + [maxoff]]
        try:
            for snap, stepw, start in modes:                 # theo trang (như máy thật) + lướt tự do 734 / 450 px từ mọi chỗ
                    for code, txt, price, once in PACKAGES:
                        for scan in ("first", "all"):
                            nv = StripNav(start, stepw, snap)
                            cd = stepexec.card_opts(dict(step, scrolls=12), {"package.ocr_text": txt, "package.price_text": price})
                            cd["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": scan}
                            pos, why, _a = stepexec._find_card(nv, stepexec.alternatives(txt), cd, 0)
                            runs += 1
                            if pos and col(nv.e.off, pos) != WHERE[code]:
                                wrong.append((stepw, start, code, scan))
                            elif (not pos or cd.get("doubt")) and snap:
                                bad.append((stepw, start, code, scan, (why or "")[:60]))
                        if once:
                            f = jobflow.JobFlow(StripNav(start, stepw, snap), None, {"id": "J", "items": []}, {"rules": rules, "packages": [{"code": c, "ocr_text": x} for c, x, _p, _o in PACKAGES]},
                                                {"purchase": [dict(step, scrolls=12)]})
                            itx = {"code": code, "ocr_text": txt, "price_text": price, "limit_type": "once"}
                            f.nav.card_ident = f._ident(itx)
                            r = f._once_left(itx, {"package.ocr_text": txt, "package.price_text": price, "package.name": code, "package.code": code})
                            if r[0] is False:
                                bought.append((stepw, start, code, r[1][:60]))
                            elif r != (True, "") and snap:
                                bad.append((stepw, start, code, "once", r[1][:60]))
        finally:
            stepexec._card_swipe = seq_swipe
        ok(not wrong and not bought, "%d lần tìm (theo trang + lướt tự do 734 / 450 px, mọi chỗ bắt đầu, tìm thường + quét hết): KHÔNG bấm nhầm ô, "
           "KHÔNG báo nhầm «đã mua»" % runs, [wrong[:3], bought[:3]])
        ok(not bad, "…danh sách theo trang (như máy thật): lần nào cũng tìm ra đúng ô (lướt tự do được phép «không chắc» — phía an toàn)", bad[:4])
        stepexec._card_swipe = strip_swipe
        try:
            # «quét hết» + pool khai SAI chữ mốc → không ô đủ nào, nhưng thấy «chữ gói + giá» → không chắc (không phải «đã mua»)
            f = jobflow.JobFlow(StripNav(0, 734), None, {"id": "J", "items": []}, {"rules": [{"when": "card_marker", "value": "Bezahlt:"}],
                                "packages": [{"code": c, "ocr_text": x} for c, x, _p, _o in PACKAGES]}, {"purchase": [dict(step, scrolls=12)]})
            itx = {"code": "starter_suarez", "ocr_text": "50", "price_text": "¥100", "limit_type": "once", "scan": "all"}
            f.nav.card_ident = f._ident(itx)
            r = f._once_left(itx, {"package.ocr_text": "50", "package.price_text": "¥100", "package.name": "x", "package.code": "starter_suarez"})
            ok(r[0] is None and "không" in r[1], "«quét hết» + dòng mốc không đọc được ở ô nào → lỗi máy, KHÔNG báo «đã mua»", r)
            # tìm thường: một cú lướt bị nuốt giữa chừng không làm «hết danh sách» sớm
            nv = StripNav(0, 734)
            real_sw = stepexec._card_swipe
            cnt = {"n": 0}

            def swallow2(nav_, d):
                cnt["n"] += 1
                return (True, "", False) if cnt["n"] == 2 else real_sw(nav_, d)
            stepexec._card_swipe = swallow2
            cd = stepexec.card_opts(dict(step, scrolls=12), {"package.ocr_text": "5,000|5000", "package.price_text": "¥5,300"})
            cd["ident"] = {"marker": [], "need": [], "deny": [], "scan": "first"}      # pool KHÔNG có mốc: tìm như cũ
            pos, why, _a = stepexec._find_card(nv, stepexec.alternatives("5,000|5000"), cd, 0)
            ok(pos and col(nv.e.off, pos) == WHERE["coin_5000"], "tìm thường (cả pool không mốc): cú lướt thứ 2 bị nuốt → vẫn lướt tiếp tới ô, không «hết danh sách» sớm", why)
            stepexec._card_swipe = strip_swipe
            # kiểm danh mục trên dải liền: mỗi gói đúng 1 ô, từ nhiều chỗ bắt đầu
            import catalog, store, tempfile, shutil
            tmpd2, real_dd2 = tempfile.mkdtemp(prefix="ipf-catalog-strip-"), store.DATA_DIR
            store.DATA_DIR = tmpd2
            try:
                poolx = {"code": "p", "rules": rules, "packages": [{"code": c, "name": c, "ocr_text": x, "prices": {"JPY": {"amount": 1, "display": pr}}}
                                                                    for c, x, pr, _o in PACKAGES]}
                cnts = []
                for start in (0, 2 * PAGE, maxoff):
                    rr = catalog.check(StripNav(start, 0, True), "M", poolx, "JPY")
                    cnts.append({k: v["count"] for k, v in (rr.get("packages") or {}).items() if v["count"] != 1} if rr.get("ok") else rr.get("error"))
            finally:
                store.DATA_DIR = real_dd2
                shutil.rmtree(tmpd2, ignore_errors=True)
            ok(cnts == [{}, {}, {}], "kiểm danh mục trên dải liền lướt theo trang (như máy thật), bắt đầu đầu / giữa / cuối: 15 gói mỗi gói đúng 1 ô", cnts)
        finally:
            stepexec._card_swipe = seq_swipe

        L3m, S3m = seq[3]
        moving = [dict(ln, x=float(ln["x"]) + 250) for ln in L3m if float(ln["x"]) + 250 + float(ln.get("w") or 0) / 2 <= S3m[0]]

        class Sliding:                                   # lần đọc chữ đầu: danh sách còn trượt (lệch 250 px, cột phải bị cắt); sau đó đứng đúng trang
            def __init__(s):
                s.n = 0
            def screenshot(s):
                return np.zeros((750, 1334, 3), np.uint8)
            def text_lines(s, img=None):
                s.n += 1
                return [dict(ln) for ln in (moving if s.n == 1 else L3m)]
        nvs = types.SimpleNamespace(e=Sliding(), h=H(), card_ident=None)
        lines_s, size_s, _t = stepexec._look_cards(nvs, MARKER)
        cs_s = cards.group_cards(lines_s, size_s, MARKER)
        ok(nvs.e.n == 2 and len(cs_s) == 4 and not any(c["partial"] for c in cs_s),
           "quét danh sách: lần nhìn đầu còn ô bị cắt (danh sách đang trượt về trang) → nhìn lại, lấy màn đã đứng (đủ 4 ô)", [nvs.e.n, len(cs_s)])

        # giai đoạn MUA: settle chỉ ngủ cố định (không biết màn đã đứng) → quét phải thấy CÙNG các ô ở hai lần nhìn liền nhau
        real_settle, real_st = stepexec.settle, stepexec.settle_still
        stepexec.settle = lambda nav_, abort=None, cap=None: None
        stepexec.settle_still = lambda nav_, abort=None, cap=None: (None, False)
        try:
            shifted = [dict(ln, x=float(ln["x"]) - 600) for ln in L3m if float(ln["x"]) - 600 - float(ln.get("w") or 0) / 2 >= 0]
            nvm = Nav([(L3m, S3m)], 0, first={0: shifted})            # lần đọc đầu: danh sách còn trượt (một cột đã ra khỏi màn, không ô nào bị cắt)
            lm, sm, _t = stepexec._look_cards(nvm, MARKER)
            ok(len(cards.group_cards(lm, sm, MARKER)) == 4, "giai đoạn MUA: màn đổi giữa hai lần nhìn → nhìn tới khi các ô đứng yên (đủ 4 ô)")
        finally:
            stepexec.settle, stepexec.settle_still = real_settle, real_st
        # tìm thường: ô gói thấy bị cắt ngay sau cú lướt (danh sách còn trượt) → nhìn lại, KHÔNG lướt qua mất ô
        cut3 = [dict(ln, x=float(ln["x"]) + 250) for ln in seq[3][0] if float(ln["x"]) + 250 + float(ln.get("w") or 0) / 2 <= seq[3][1][0]]
        nvc = Nav(seq, 2, first={3: cut3})
        cdc = stepexec.card_opts(dict(step, scrolls=8), {"package.ocr_text": "500", "package.price_text": "¥590"})
        cdc["ident"] = {"marker": MARKER, "need": [], "deny": [], "scan": "first"}
        posc, whyc, _a = stepexec._find_card(nvc, stepexec.alternatives("500"), cdc, 0)
        ok(posc and not whyc and nvc.e.at == 3 and nvc.e.swipes == 1, "tìm thường: ô gói bị cắt lúc danh sách còn trượt → nhìn lại (không lướt thêm), bấm đúng ô ở trang đó",
           [posc, whyc, nvc.e.at, nvc.e.swipes])

        print("== 6. Kiểm tra danh mục (catalog.py) ==")
        import catalog, store, tempfile, shutil
        pool = {"code": "goi-in-game-ios", "rules": [{"when": "card_marker", "value": "Paid:"}],
                "packages": [{"code": c, "name": c, "ocr_text": x, "prices": {"JPY": {"amount": 1, "display": pr}}} for c, x, pr, _o in PACKAGES]
                            + [{"code": "sale_500", "name": "500 Coin Sale", "ocr_text": "500", "prices": {"JPY": {"amount": 1, "display": "¥999"}}},
                               {"code": "sale_4500", "name": "4.500 Coin Sale", "ocr_text": "4,500", "prices": {"CHF": {"amount": 2100, "display": "CHF 21.00"}}}]}
        tmpd = tempfile.mkdtemp(prefix="ipf-catalog-")
        real_dd = store.DATA_DIR
        store.DATA_DIR = tmpd
        try:
            nav = Nav(seq, 3)                                    # đứng giữa danh sách
            r = catalog.check(nav, "iPhoneFarm-06", pool, "JPY")
            pk = r.get("packages") or {}
            ok(r.get("ok") and r["cards"] == 15 and all(pk[c]["count"] == 1 for c, _x, _p, _o in PACKAGES),
               "quét cả danh sách từ GIỮA (về đầu rồi lướt tới cuối): 15 ô, 15 gói mỗi gói đúng 1 ô", {k: v.get("count") for k, v in pk.items()})
            ok(pk["sale_500"]["count"] == 0 and pk["sale_4500"]["count"] is None and "JPY" in pk["sale_4500"]["why"] and r["unclaimed"] == [],
               "gói khai sai giá → 0 ô; gói chưa có giá JPY → «chưa có giá»; không còn ô nào không gói nhận", [pk["sale_500"], pk["sale_4500"], r["unclaimed"]])
            ok(nav.e.swipes > 0 and nav.h.sent == [], "chỉ lướt: không một lệnh bấm / gõ / di chuột nào tới board", nav.h.sent[:5])
            nav = Nav(seq, 0, swallow={4})                       # #1–#2: về đầu; #3: tới ảnh 1; #4 (giữa danh sách) bị nuốt
            r5 = catalog.check(nav, "iPhoneFarm-06", pool, "JPY")
            ok(r5.get("ok") and r5["cards"] == 15, "một lần lướt bị nuốt giữa danh sách → vẫn quét tới cuối thật (không dừng sớm, không sót ô)", r5.get("cards"))
            rep = catalog.report()
            ok(len(rep) == 1 and rep[0]["device"] == "iPhoneFarm-06" and rep[0]["packages"]["coin_100"] == {"count": 1, "ocr": "100", "price": "¥120", "need": [], "deny": []} and "sale_4500" not in rep[0]["packages"]
               and rep[0]["cards"] == 15, "kết quả chờ gửi web nạp: theo máy + pool + loại tiền, chỉ gói có giá", rep)
            catalog.mark_sent(rep)
            ok(catalog.report() == [], "web nạp nhận rồi → thôi gửi")
            r2 = catalog.check(Nav(dup_seq, 0), "iPhoneFarm-06", pool, "JPY")
            ok(r2["packages"]["coin_100"]["count"] == 2, "danh sách có hai ô 100 coin · ¥120 khác nhau → gói báo 2 ô (TRÙNG)", r2["packages"]["coin_100"])
            r3 = catalog.check(Nav([([{"text": "Settings", "x": 300, "y": 100, "w": 80, "h": 20}], (1334, 750))], 0), "iPhoneFarm-06", pool, "JPY")
            ok(r3["ok"] is False and "danh sách gói" in r3["error"], "màn hình không phải danh sách gói → không quét, báo rõ", r3)
            r6 = catalog.check(Nav(twin, 0), "iPhoneFarm-06", dict(pool, packages=[{"code": "sale_190", "name": "Sale 190", "ocr_text": "190",
                                                                               "prices": {"JPY": {"amount": 1, "display": "¥120"}}}]), "JPY")
            ok(r6.get("ok") and r6["packages"]["sale_190"]["count"] == 2 and len(r6["packages"]["sale_190"]["cards"]) == 2,
               "kiểm danh mục: hai ô sale 190 giống hệt đứng cạnh nhau → gói báo 2 ô (kèm chữ hai ô)", r6.get("packages"))
            r4 = catalog.check(Nav(seq, 0), "iPhoneFarm-06", dict(pool, rules=[]), "JPY")
            ok(r4["ok"] is False and "card_marker" in r4["error"], "pool chưa khai dòng mốc → báo rõ", r4)
        finally:
            store.DATA_DIR = real_dd
            shutil.rmtree(tmpd, ignore_errors=True)
    finally:
        stepexec.settle, stepexec.park, stepexec._card_swipe, stepexec._sleep, stepexec._doubt_shot = real
        stepexec.settle_still = real_still

    money_tests(shots)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


class _ReadNav:
    """Máy giả cho jobflow._once_left: lần đọc màn hình ĐẦU ra `first`, các lần sau ra `later` (bộ đọc chữ lúc đọc được «¥», lúc không)."""
    def __init__(self, first, later):
        import numpy as np
        outer = self

        class E:
            careful = True
            udid = "FAKE"
            def screenshot(self):
                return np.zeros((750, 1334, 3), np.uint8)
            def text_lines(self, img=None):
                outer.reads += 1
                return [dict(x) for x in (first if outer.reads == 1 else later)]
            def read_text(self, img=None, **kw):
                return " ".join(x["text"] for x in later)
        self.reads, self.e, self.h = 0, E(), types.SimpleNamespace(send=lambda *a, **k: "OK")
        self.card_ident = None


def once_read_tests(L, S, yen):
    """W1 (kiểm độc lập 2026-12-21): kiểm «còn 1 lượt» phải bám ĐÚNG lần đọc màn hình đã chọn ô ở bước tìm gói — không đọc lại (lần đọc sau
    ra «120» thay «¥120» → dòng giá của chính ô thành «số coin ô khác» → «hết lượt» sai → với web «unavailable_refund» là HOÀN TIỀN sai)."""
    import jobflow
    first = [L("1,500", 300, 200), L("¥120", 300, 260), L("Remaining: 1", 300, 300, 140), L("3,000", 800, 200), L("¥240", 800, 260)]
    later = [L("1,500", 300, 200), L("120", 300, 260), L("Remaining: 1", 300, 300, 140), L("3,000", 800, 200), L("¥240", 800, 260)]
    steps = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "timeout": 0}], "login": [], "finish": []}
    item = {"code": "sale_1500", "name": "Sale 1500", "ocr_text": "1,500|1500", "price_text": "¥120", "price": 12000, "currency": "JPY", "limit_type": "once"}
    real = (stepexec.park, stepexec.settle, stepexec._sleep)
    stepexec.park, stepexec.settle, stepexec._sleep = (lambda nav: None), (lambda nav, abort=None, cap=None: None), (lambda *a, **k: None)
    try:
        nav = _ReadNav(first, later)
        f = jobflow.JobFlow(nav, None, {"id": "J", "items": [item]}, {"rules": [], "packages": [{"code": "c3000", "ocr_text": "3,000|3000"}]}, steps)
        r = f._once_left(item, f._pkg_vars(item))
        ok(r == (True, "") and nav.reads >= 2, "gói «1 lần» chọn ô ở lần đọc có «¥120»; lần đọc sau ra «120» → vẫn xét «còn 1 lượt» trên ĐÚNG lần "
           "đọc đã chọn ô → CÒN lượt (không «hết lượt» oan)", (r, nav.reads))
    finally:
        stepexec.park, stepexec.settle, stepexec._sleep = real


def sweep_proof_tests():
    """C1 (kiểm độc lập 2026-12-21): «không còn ô gói» phải được CHỨNG MINH — cú lướt bị nuốt / banner che giữa chừng không bao giờ được coi
    là tới đầu danh sách (trước đây: hai cú lướt bị nuốt ở trang 2 → «đã lướt hết» → gói 1 lần bị báo hết → web HOÀN TIỀN dù gói còn)."""
    import numpy as np
    print("== 10. Chứng minh «đã lướt hết danh sách» (gói 1 lần) ==")
    mid_edge = ("e", 1316, 200)                         # mẩu chữ của ô kế bị mép phải cắt (như ảnh thật giữa danh sách)
    mark = ("Đầu danh sách", 667, 120)                  # chữ chỉ có ở màn ĐẦU danh sách (luật pool «list_start»)
    endm = ("Cuối danh sách", 667, 120)                 # chữ chỉ có ở màn CUỐI danh sách (luật pool «list_end»)
    present = [[("1,050", 300, 200), ("249.000", 300, 300), mid_edge, mark], [("3,000", 300, 200), ("990.000", 300, 300), mid_edge],
               [("Sale", 300, 200), ("25.000", 300, 300), ("Remaining: 1", 300, 340), endm]]
    absent = present[:2] + [[("5,000", 300, 200), ("4.000", 300, 300), endm]]
    four = present[:2] + [[("8,000", 300, 200), ("7.000", 300, 300), mid_edge], [("5,000", 300, 200), ("4.000", 300, 300), endm]]

    class E:
        careful = True
        def __init__(s, pages, banner=0):
            s.pages, s.page, s.banner = pages, 0, banner
        def screenshot(s):
            return np.zeros((750, 1334, 3), np.uint8)
        def text_lines(s, img=None):
            out = [{"text": t, "x": x, "y": y, "w": 60, "h": 20} for t, x, y in s.pages[s.page]]
            if s.page == 1 and s.banner > 0:          # banner «Limited Draw» che giữa danh sách vài lần nhìn
                s.banner -= 1
                out.append({"text": "Limited Draw", "x": 667, "y": 400, "w": 200, "h": 30})
            return out

    class Nav:
        def __init__(s, pages, swallow=0, block=False, banner=0):
            s.e, s.swallow, s.block = E(pages, banner), swallow, block
        def swipe(s, x1, y1, x2, y2):
            fwd = x2 < x1
            if fwd and s.e.page == 1 and (s.block or s.swallow > 0):
                s.swallow -= 1                           # cú lướt tới bị nuốt (banner che / lướt không ăn)
                return True
            if fwd and s.e.page == 1 and s.e.banner > 0:
                return True                              # banner đang che: lướt không ăn
            s.e.page = max(0, min(len(s.e.pages) - 1, s.e.page + (1 if fwd else -1)))
            return True
    real = (stepexec.park, stepexec.settle, stepexec.settle_still, stepexec._sleep, stepexec.gesture)
    stepexec.park = lambda nav: None
    stepexec.settle = lambda nav, abort=None, cap=None: None
    stepexec.settle_still = lambda nav, abort=None, cap=None: (None, True)
    stepexec._sleep = lambda *a, **k: None
    stepexec.gesture = lambda nav, what, fn: (bool(fn()), "", True)
    try:
        def find(pages, start_mark=("Đầu danh sách",), end_mark=("Cuối danh sách",), **kw):
            nav = Nav(pages, **kw)
            card = {"near_alts": ["25.000"], "near_label": "25.000", "dir": "below", "scroll": "left", "scrolls": 4, "label": "Sale", "ident": None,
                    "prove": True, "start_mark": list(start_mark), "end_mark": list(end_mark)}
            pos, why, _a = stepexec._find_card(nav, ["Sale"], card, 0.0)
            return pos, bool(card.get("swept")), card.get("doubt")
        res = {k: find(present, **kw) for k, kw in (("thường", {}), ("nuốt 1", {"swallow": 1}), ("nuốt 2 liền", {"swallow": 2}),
                                                    ("nuốt 4 liền", {"swallow": 4}), ("banner", {"banner": 3}))}
        ok(all(p is not None for p, _s, _d in res.values()), "gói CÒN ở trang 3: lướt bị nuốt 1 / 2 / 4 lần liền giữa chừng, banner che giữa chừng "
           "→ vẫn tìm thấy ô (lướt xác nhận đầu danh sách + lượt lướt lại)", res)
        ok(find(present, block=True)[0] is None and not find(present, block=True)[1],
           "trang 2 lướt mãi không qua được (bị chặn) → không thấy ô nhưng KHÔNG chứng minh được đã lướt hết (mép phải còn ô bị cắt)", find(present, block=True))
        ok(find(absent) == (None, True, None) and find(four) == (None, True, None),
           "gói KHÔNG có (3 / 4 trang, lướt bình thường) → chứng minh được đã lướt hết", (find(absent), find(four)))
        bad = {k: find(absent, **kw) for k, kw in (("nuốt 4 liền", {"swallow": 4}), ("chặn", {"block": True}), ("banner", {"banner": 3}))}
        ok(all(not s for _p, s, _d in bad.values()), "gói không có mà lướt bị nuốt / bị chặn / banner che giữa chừng → KHÔNG chứng minh (bên gọi: lỗi "
           "máy — không hoàn, không mua)", bad)
        flat = [[("1,050", 300, 200), ("249.000", 300, 300), mark, endm]]
        ok(find(flat) == (None, False, None), "danh sách một màn (lướt không đổi gì) → không chứng minh (có thể là lướt không ăn)", find(flat))
        ok(find(absent, start_mark=()) == (None, False, None) and find(absent, end_mark=()) == (None, False, None),
           "pool không khai chữ mốc đầu («list_start») HAY cuối («list_end») danh sách → KHÔNG BAO GIỜ chứng minh (thiếu tín hiệu dương)",
           (find(absent, start_mark=()), find(absent, end_mark=())))
        sz = (1334, 750)
        ok(stepexec.has_mark(([{"text": "Cuối danh sách", "x": 667, "y": 120, "w": 200, "h": 20}], sz), ["Cuối danh sách"])
           and not stepexec.has_mark(([{"text": "Ưu đãi Cuối danh sách tuần", "x": 667, "y": 120, "w": 300, "h": 20}], sz), ["Cuối danh sách"])
           and not stepexec.has_mark(([{"text": "Cuối", "x": 600, "y": 120, "w": 60, "h": 20}, {"text": "danh sách", "x": 700, "y": 300, "w": 90, "h": 20}], sz),
                                     ["Cuối danh sách"]),
           "chữ mốc khớp NGUYÊN DÒNG (không khớp chuỗi con trong dòng dài hơn / ghép từ nhiều dòng)")
    finally:
        stepexec.park, stepexec.settle, stepexec.settle_still, stepexec._sleep, stepexec.gesture = real


def once_proof_fuzz():
    """C1' (kiểm độc lập lần 2, t_swept2 / t_swept3): «lướt không đổi» chỉ là tín hiệu ÂM. Chạy jobflow._once_left (đường đi thật của kiểm gói
    «1 lần») trên danh sách 3–5 trang với cú lướt bị nuốt ngẫu nhiên / thành khối ở mọi vị trí / bắt đầu ở CUỐI danh sách / bị chặn ỔN ĐỊNH ở
    một màn không có ô bị mép cắt — gói CÒN thì KHÔNG BAO GIỜ được «chứng minh không có» (không bao giờ bỏ qua + hoàn). Cần tín hiệu dương: chữ
    mốc đầu danh sách (luật «list_start») + mọi gói thường của pool đã thấy nguyên ô."""
    import random
    import numpy as np
    import jobflow
    print("== 11. Gói «1 lần»: chứng minh «không còn» chịu được lướt bị nuốt / bị chặn (đường jobflow._once_left) ==")
    W, H = 1334, 750
    MARK, END = "Đầu danh sách", "Cuối danh sách"

    def page(i, target, n, sale_tail=False):
        rows = [("%d,%03d" % (i + 1, 50 * i), 300, 200), ("%d49.000" % (i + 1), 300, 300), ("%d,500" % (i + 5), 900, 200), ("%d99.000" % (i + 1), 900, 300)]
        if i == target:
            rows = [("Sale", 300, 200), ("25.000", 300, 300), ("Remaining: 1", 300, 340), ("9,000", 900, 200), ("2.000.000", 900, 300)]
        if sale_tail and i == n - 1:                     # (t_swept4) đuôi danh sách TOÀN gói «1 lần» — không gói thường nào để đối chiếu
            rows = [("Sale", 300, 200), ("25.000", 300, 300), ("Remaining: 1", 300, 340)] if i == target else [("Event", 300, 200), ("77.000", 300, 300)]
        if i == 0:
            rows.append((MARK, 667, 120))
        if i == n - 1:
            rows.append((END, 667, 120))
        return rows

    class Sim:
        def __init__(s, n, target, swallow=(), start=0, block_at=None, cut=False, sale_tail=False):
            s.n, s.target, s.swallow, s.p, s.k, s.block_at, s.cut, s.sale_tail = n, target, set(swallow), start, 0, block_at, cut, sale_tail

        def swipe(s, x1, y1, x2, y2):
            s.k += 1
            fwd = x2 < x1
            if s.k in s.swallow or (s.block_at is not None and fwd and s.p == s.block_at):
                return True                              # cú lướt bị nuốt / bị chặn
            s.p = max(0, min(s.n - 1, s.p + (1 if fwd else -1)))
            return True

    class E:
        careful = True
        udid = "FAKE"
        def __init__(s, sim):
            s.sim = sim
        def screenshot(s):
            return np.zeros((H, W, 3), np.uint8)
        def text_lines(s, img=None):
            sim = s.sim
            out = [{"text": t, "x": x, "y": y, "w": 60, "h": 20} for t, x, y in page(sim.p, sim.target, sim.n, sim.sale_tail)]
            if sim.cut and sim.p < sim.n - 1:
                out.append({"text": "7,7", "x": W - 10, "y": 200, "w": 20, "h": 20})
            return out

    class Nav:
        def __init__(s, sim):
            s.sim, s.e, s.h, s.card_ident = sim, E(sim), types.SimpleNamespace(send=lambda *a, **k: "OK"), None
        def swipe(s, *a):
            return s.sim.swipe(*a)

    def pool_of(n, target, start_rule=True, end_rule=True, sale_tail=False):
        pk = [{"code": "once", "ocr_text": "Sale", "price_text": "25.000", "limit_type": "once"}]
        seen = set()
        for i in range(n):
            rows = page(i, target, n, sale_tail)
            for k in range(len(rows) - 1):                 # ô gói thường = dòng chữ gói + dòng giá ngay dưới (cùng cột)
                (t1, x1, _y1), (t2, x2, _y2) = rows[k], rows[k + 1]
                if x1 == x2 and t1 not in ("Sale", "Event", MARK, END) and t2 not in (MARK, END, "Remaining: 1") and t1 not in seen:
                    seen.add(t1)
                    pk.append({"code": "c-" + t1, "ocr_text": t1, "price_text": t2, "limit_type": "multi"})
            if sale_tail and i == n - 1 and i != target:
                pk.append({"code": "event", "ocr_text": "Event", "price_text": "77.000", "limit_type": "once"})
        rules = ([{"when": "list_start", "value": MARK}] if start_rule else []) + ([{"when": "list_end", "value": END}] if end_rule else [])
        return {"rules": rules, "packages": pk}
    item = {"code": "once", "name": "Sale", "ocr_text": "Sale", "price_text": "25.000", "limit_type": "once"}
    steps = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "scroll": "left", "scrolls": 6, "timeout": 0}],
             "login": [], "finish": []}
    real = (stepexec.park, stepexec.settle, stepexec.settle_still, stepexec._sleep, stepexec.gesture, stepexec._doubt_shot)
    stepexec.park = lambda nav: None
    stepexec.settle = lambda nav, abort=None, cap=None: None
    stepexec.settle_still = lambda nav, abort=None, cap=None: (None, True)
    stepexec._sleep = lambda *a, **k: None
    stepexec.gesture = lambda nav, what, fn: (bool(fn()), "", True)
    stepexec._doubt_shot = lambda *a, **k: ""
    try:
        def trial(n, target, start_rule=True, end_rule=True, **kw):
            sim = Sim(n, target, **kw)
            f = jobflow.JobFlow(Nav(sim), None, {"id": "J", "items": [item]},
                                pool_of(n, target, start_rule, end_rule, kw.get("sale_tail", False)), steps)
            left, why = f._once_left(item, f._pkg_vars(item))
            return left, f.once_proven
        # (1) gói VẮNG, lướt bình thường → chứng minh được (bắt đầu ở đầu / giữa / cuối)
        clean = [trial(n, -1, start=s) for n in (3, 4, 5) for s in range(n)]
        ok(all(l is False and p for l, p in clean), "gói «1 lần» vắng, lướt bình thường (3–5 trang, bắt đầu ở mọi trang) → chứng minh được", clean)
        ok(trial(4, -1, start_rule=False) == (False, False) and trial(4, -1, end_rule=False) == (False, False),
           "pool chưa khai chữ mốc đầu HAY cuối danh sách → không chứng minh (không bao giờ «bỏ qua + hoàn»)")
        wrong = []
        # (2) MỘT khối 4 cú bị nuốt ở mọi vị trí, bắt đầu ở CUỐI danh sách (như gói 1 lần thứ hai sau _precheck_once), gói ở mọi trang trước
        for n in (3, 4, 5):
            for target in range(n - 1):
                for a in range(1, 30):
                    l, p = trial(n, target, swallow=range(a, a + 4), start=n - 1)
                    if l is False and p:
                        wrong.append(("khối từ cú %d, bắt đầu ở cuối" % a, n, target))
        # (3) hai khối ≥ 4 ở cùng chỗ (lượt tới và lượt tới lại cùng dừng ở «đầu giả»)
        for n in (3, 4, 5):
            for target in range(1, n):
                for a in range(1, 10):
                    for b in range(a + 4, 34, 3):
                        l, p = trial(n, target, swallow=set(range(a, a + 4)) | set(range(b, b + 4)))
                        if l is False and p:
                            wrong.append(("hai khối %d, %d" % (a, b), n, target))
        # (4) bị chặn lướt tới ỔN ĐỊNH ở một màn (có / không có ô bị mép cắt)
        for n in (3, 4, 5):
            for target in range(1, n):
                for blk in range(0, target):
                    for cut in (False, True):
                        l, p = trial(n, target, block_at=blk, cut=cut)
                        if l is False and p:
                            wrong.append(("chặn ổn định ở trang %d (cắt=%s)" % (blk + 1, cut), n, target))
        # (5) nuốt ngẫu nhiên (xác suất 0,1–0,6 mỗi cú), bắt đầu ở mọi trang
        rnd = random.Random(7)
        for _ in range(1500):
            n = rnd.choice((3, 4, 5))
            target = rnd.randrange(n)
            pr = rnd.choice((0.1, 0.25, 0.4, 0.6))
            sw = {k for k in range(1, 90) if rnd.random() < pr}
            l, p = trial(n, target, swallow=sw, start=rnd.randrange(n))
            if l is False and p:
                wrong.append(("ngẫu nhiên p=%.2f" % pr, n, target))
        # (6) t_swept4: đuôi danh sách TOÀN gói «1 lần» (không gói thường nào để đối chiếu), bị chặn / nuốt / nuốt ngẫu nhiên — với list_start
        #     + list_end: không ca nào sai
        for n in (3, 4, 5):
            for start in range(n):
                for kw in ({"block_at": n - 2}, {"swallow": set(range(3, 40))}, {}):
                    l, p = trial(n, n - 1, start=start, sale_tail=True, **kw)
                    if l is False and p:
                        wrong.append(("đuôi toàn gói 1 lần %s" % kw.keys(), n, n - 1))
        rnd = random.Random(3)
        for _ in range(1500):
            n = rnd.choice((3, 4, 5))
            target = rnd.randrange(n)
            pr = rnd.choice((0.1, 0.2, 0.3, 0.5))
            sw = {k for k in range(1, 90) if rnd.random() < pr}
            blk = rnd.choice([None, None, rnd.randrange(n)])
            l, p = trial(n, target, swallow=sw, block_at=blk, start=rnd.randrange(n), sale_tail=rnd.random() < 0.4)
            if l is False and p:
                wrong.append(("ngẫu nhiên (t_swept4) p=%.2f" % pr, n, target))
        ok(not wrong, "gói CÒN: khối bị nuốt ở mọi vị trí / bắt đầu ở cuối / hai khối cùng chỗ / bị chặn ổn định / nuốt ngẫu nhiên / đuôi danh sách "
           "toàn gói 1 lần → KHÔNG BAO GIỜ «chứng minh không có» (không bao giờ bỏ qua + hoàn)", wrong[:6])
        absent_tail = [trial(n, -1, start=s, sale_tail=True) for n in (3, 5) for s in (0, n - 1)]
        ok(all(l is False and p for l, p in absent_tail), "gói vắng, đuôi danh sách toàn gói 1 lần khác, lướt bình thường → vẫn chứng minh được",
           absent_tail)
    finally:
        stepexec.park, stepexec.settle, stepexec.settle_still, stepexec._sleep, stepexec.gesture, stepexec._doubt_shot = real


def usd_shop_tests():
    """Đơn THẬT 69 / 73 (2026-12-21/22, máy 04, cửa hàng $): bộ đọc chữ đọc ô thứ hai «Paid: 477» thành «Paid477» (mất «:» và khoảng trắng) →
    dòng mốc «Paid:» không nhận → cả màn thành MỘT cột / một ô bị cắt → không chọn được ô 190 (đơn hỏng 2 lần, máy tự dừng). Ảnh cửa hàng thật
    (không thông tin khách) + dòng chữ bộ đọc đọc ra lúc đó: app/tests/fixtures/efootball-shop-usd/."""
    import money, jobflow
    print("== 12. Cửa hàng $ thật: dòng mốc bị đọc dính chữ–số («Paid477») ==")
    d = os.path.join(HERE, "fixtures", "efootball-shop-usd")
    usd = lambda c: money.Price.of(c, "USD")
    ident = {"marker": MARKER, "need": [], "deny": [], "scan": "first"}
    cases = {"shop-sale-190-800": [("190", 89, (197, 405)), ("800", 429, (787, 405)), ("100", 89, None)],
             "shop-sale-190-1500": [("190", 89, (197, 405)), ("1,500|1500", 849, (798, 406)), ("100", 89, None), ("800", 429, None)]}
    fresh = {}
    try:
        import cv2, ocr
        for name in cases:
            img = cv2.imread(os.path.join(d, name + ".jpg"))
            fresh[name] = ([{k: r[k] for k in ("text", "x", "y", "w", "h")} for r in ocr.lines(img)], (img.shape[1], img.shape[0]))
    except Exception as e:                               # máy không có bộ đọc chữ: chỉ thử trên dòng chữ đã lưu
        print("  (không chạy được bộ đọc chữ trên ảnh: %s — chỉ thử dòng chữ đã lưu)" % e)
    for name, want in cases.items():
        fx = json.load(open(os.path.join(d, name + ".json"), encoding="utf-8"))
        reads = [("đã lưu", fx["lines"], tuple(fx["size"]))] + ([("đọc lại", fresh[name][0], fresh[name][1])] if name in fresh else [])
        for how, lines, size in reads:
            cs = cards.group_cards(lines, size, MARKER)
            got = []
            for text, cents, pos in want:
                card = {"near_alts": [usd(cents)], "dir": "below", "ident": dict(ident)}
                p, why = stepexec._decide(lines, size, stepexec.alternatives(text), card)
                okp = (p is None and not why) if pos is None else (p is not None and not why and abs(p[0] - pos[0]) <= 12 and abs(p[1] - pos[1]) <= 12)
                got.append((text, p, why, okp))
            ok(all(g[3] for g in got) and sum(1 for c in cs if not c["partial"]) >= 2,
               "[%s, %s] gom được ≥ 2 ô đủ dù dòng mốc đọc dính «Paid477»; 190 @ $0.89 / %s → đúng ô; «100» @ $0.89 → không ô nào (ô Sale 190 cùng "
               "giá không bị nhận nhầm)" % (name, how, want[1][0]), got)
            m = [c for c in cs if not c["partial"] and cards.card_has(c, "190")]
            ok(stepexec.once_left_in_card([{"text": "190", "x": 300, "y": 200, "w": 60, "h": 20}, {"text": "Remaining1", "x": 300, "y": 300, "w": 120, "h": 20}],
                                          (300, 200), [stepexec._flat("Remaining: 1")], (1334, 750))
               and not stepexec.once_left_in_card([{"text": "190", "x": 300, "y": 200, "w": 60, "h": 20}, {"text": "Remaining 0", "x": 300, "y": 300, "w": 120, "h": 20}],
                                                  (300, 200), [stepexec._flat("Remaining: 1")], (1334, 750)),
               "[%s, %s] «còn 1 lượt» cách cũ: «Remaining1» (mất «:» + khoảng trắng) vẫn khớp «Remaining: 1»; «Remaining 0» không" % (name, how))
            ok(len(m) == 1 and cards.card_has(m[0], "Remaining: 1") and cards.card_has(m[0], "Paid: 97") and not cards.card_has(m[0], "Paid: 9"),
               "[%s, %s] ô 190 có «Remaining:1» (đọc dính) = «Remaining: 1»; «Paid: 97» ≠ «Paid: 9» (so cả từ số)" % (name, how), [c["fp"] for c in m])
    # đường thật của gói «1 lần» (jobflow._once_left) trên dòng chữ đã lưu của đơn 73: ô 190 @ $0.89 còn «Remaining: 1» → CÒN mua được
    fx = json.load(open(os.path.join(d, "shop-sale-190-800.json"), encoding="utf-8"))
    steps = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "scroll": "left", "timeout": 0}],
             "login": [], "finish": []}
    item = {"code": "sale_190", "name": "190 Coin Sale", "ocr_text": "190", "price_text": "$0.89", "price": 89, "currency": "USD", "limit_type": "once"}
    real = (stepexec.park, stepexec.settle, stepexec._sleep)
    stepexec.park, stepexec.settle, stepexec._sleep = (lambda nav: None), (lambda nav, abort=None, cap=None: None), (lambda *a, **k: None)
    try:
        nav = _ReadNav(fx["lines"], fx["lines"])
        f = jobflow.JobFlow(nav, None, {"id": "J73", "items": [item]}, {"rules": [{"when": "card_marker", "value": "Paid:"}], "packages": []}, steps)
        f.nav.card_ident = f._ident(item)
        r = f._once_left(item, f._pkg_vars(item))
        ok(r == (True, ""), "đơn 73 (190 Coin Sale $0.89) trên dòng chữ thật: tìm đúng ô 190, CÒN «Remaining: 1» → mua được", r)
    finally:
        stepexec.park, stepexec.settle, stepexec._sleep = real


def money_tests(shots):
    """Giá gói so theo SỐ TIỀN + LOẠI TIỀN (app/money.py) thay vì so nguyên chữ — sự cố thật 2026-12-21: web khai «0.89US$», game ghi «$0.89»."""
    import money, catalog
    print("== 9. Giá theo số tiền + loại tiền ==")
    P = money.parse
    good = {"$0.89": (89, {"USD"}), "0.89US$": (89, {"USD"}), "US$0.89": (89, {"USD"}), "4,29 US$": (429, {"USD"}), "0,89 US$": (89, {"USD"}),
            "¥1,160": (116000, {"JPY"}), "JP¥1,160": (116000, {"JPY"}), "CHF 21.00": (2100, {"CHF"}), "21.00 CHF": (2100, {"CHF"}),
            "1 234,56 €": (123456, {"EUR"}), "1\u202f234,56\u00a0€": (123456, {"EUR"}), "1'234.50 CHF": (123450, {"CHF"}), "€0,89": (89, {"EUR"}),
            "1.234,56 €": (123456, {"EUR"}), "$1,500": (150000, {"USD"}), "¥120": (12000, {"JPY"}), "0,89 USD": (89, {"USD"})}
    got = {t: P(t) for t in good}
    ok(all(got[t] is not None and got[t][0] == v[0] and set(got[t][1]) == v[1] for t, v in good.items()),
       "đọc đúng (số tiền ×100, loại tiền): «$0.89» «0.89US$» «4,29 US$» «¥1,160» «CHF 21.00» «1 234,56 €» «1'234.50 CHF»…", got)
    bad = ["1,500", "100", "1500", "Paid: 97", "Free: 93", "23 day(s)", "27 day(s) 11 hr(s)", "Remaining: 1", "S0.89", "$0.8", "$ 0. 89",
           "0,89 USS", "¥1,16", "1,234,56 €", "$012.50", "BUY 100", "$0.89 $", "x10 900", "100 $0.89", "0.89", "$0.899", "Shop"]
    ok(all(P(t) is None for t in bad), "KHÔNG phải giá: số coin («1,500», «100»), «Paid: 97», đếm ngược, ký hiệu đọc lệch («S0.89», «USS»), "
       "số viết sai luật, hai ký hiệu, có chữ khác trên dòng", {t: P(t) for t in bad if P(t) is not None})
    usd = money.Price.of(89, "USD", "0.89US$")
    ok(usd.matches("$0.89") and usd.matches("0,89 US$") and usd.matches("0.89US$") and not usd.matches("$8.49") and not usd.matches("€0.89")
       and not usd.matches("¥89") and not usd.matches("0.89") and not usd.matches("89"),
       "«$0.89» = «0,89 US$» = «0.89US$» (0,89 USD); «$8.49» / «€0.89» / «¥89» / số không loại tiền → không khớp")
    ok(money.Price.of(116000, "¥").matches("¥1,160") and money.Price.of(116000, "JPY").matches("1.160 ¥") and money.Price.of(2100, "CHF").matches("CHF 21.00")
       and money.Price.of(89, "kr") is not None and money.Price.of(89, "XYZ") is None and money.Price.of(None, "USD") is None
       and money.Price.of(True, "USD") is None and money.Price.of(150, "JPY") is None and money.Price.of("89", "usd").matches("$0.89"),
       "loại tiền của gói: mã ISO / nhãn ví («¥», «kr») nhận ra; loại tiền lạ / giá sai dạng / ¥ có phần lẻ → không dùng (giữ so chữ cũ)")

    # biến của bước: có price + currency → Price; không có → chữ như cũ; cách viết khác trong cùng ô giữ nguyên
    pv = {"package.price_text": "0.89US$", "package.price": "89", "package.currency": "USD"}
    t1 = stepexec.near_targets("{{package.price_text}}", pv)
    t2 = stepexec.near_targets("{{package.price_text}}", {"package.price_text": "0.89US$"})
    t3 = stepexec.near_targets("{{package.price_text}}|Sale", pv)
    t4 = stepexec.near_targets("{{package.price_text}}", dict(pv, **{"package.currency": "XYZ"}))
    ok(len(t1) == 1 and isinstance(t1[0], money.Price) and t2 == ["0.89US$"] and isinstance(t3[0], money.Price) and t3[1:] == ["Sale"] and t4 == ["0.89US$"],
       "bước «chữ đi kèm» {{package.price_text}}: gói có price + currency → so theo số tiền; không có / loại tiền lạ → so chữ như cũ", [t1, t2, t3, t4])
    co = stepexec.card_opts({"near": "{{package.price_text}}", "scroll": "left"}, pv)
    ok(isinstance(co["near_alts"][0], money.Price) and "0.89 USD" in co["near_label"], "card_opts dùng giá theo số tiền, lời báo ghi rõ", co["near_label"])

    # màn dựng: ô 100 coin · giá  |  ô 500 coin · $8.49 (iPhone ngang 1334×750)
    S = (1334, 750)
    L = lambda t, x, y, w=60: {"text": t, "x": x, "y": y, "w": w, "h": 22}
    for shown in ("$0.89", "0,89 US$", "0.89US$", "US$0.89"):
        scr = [L("100", 300, 300), L(shown, 300, 446, 90), L("500", 890, 300), L("$8.49", 890, 446, 80)]
        ok(stepexec.pick_card(scr, ["100"], [usd], S) == (300, 300) and stepexec.pick_card(scr, ["500"], [usd], S) is None
           and stepexec.pick_card(scr, ["500"], [money.Price.of(849, "USD")], S) == (890, 300),
           "ô «100» có «%s» → chọn đúng ô; ô «500» ($8.49) không khớp giá $0.89" % shown)
    scr = [L("100", 300, 300), L("0.89", 300, 446), L("190", 890, 300), L("1,500", 890, 446)]
    ok(stepexec.pick_card(scr, ["100"], [usd], S) is None and stepexec.pick_card(scr, ["190"], [money.Price.of(150000, "USD")], S) is None,
       "giá đọc mất loại tiền («0.89») / số coin «1,500» → KHÔNG coi là giá (không bấm)")
    scr = [L("100", 300, 300), L("€0.89", 300, 446)]
    ok(stepexec.pick_card(scr, ["100"], [usd], S) is None, "khác loại tiền (€0.89 khi ví USD) → không khớp")
    scr = [L("100", 300, 300), L("1", 262, 446, 14), L("4,29 US$", 312, 446, 80)]
    ok(stepexec.pick_card(scr, ["100"], [money.Price.of(429, "USD")], S) is None,
       "bộ đọc tách «14,29 US$» thành «1» + «4,29 US$» → mảnh giá không được nhận ($4.29)")
    scr = [L("100", 1250, 300), L("0,89 US$", 1290, 446, 90)]
    ok(stepexec.pick_card(scr, ["100"], [usd], S) is None, "dòng giá chạm mép màn hình (có thể bị cắt «10,89 US$» → «0,89 US$») → không nhận")
    scr = [L("100", 300, 300), L("$0.89", 300, 446), L("190", 890, 300), L("$0.89", 890, 446), L("Paid: 97", 890, 200)]
    ok(stepexec.pick_card(scr, ["100"], [usd], S) == (300, 300), "ô khuyến mãi «190» cùng giá $0.89 → chữ gói «100» vẫn chọn đúng ô 100")

    ok(not usd.matches("$1,500") and not money.Price.of(150000, "USD").matches("$1,500") and money.Price.of(150000, "USD").matches("$1,500.00")
       and not money.Price.of(116000, "JPY").matches("¥1,160.00") and not usd.matches("$00.89") and money.Price.of(429, "USD").matches("4,29 US$"),
       "dấu phân cách phải hợp loại tiền: USD phải đúng 2 chữ số lẻ («$1,500» không phải 15,00 hay 1.500,00 USD); JPY không có phần lẻ")
    yen = money.Price.of(12000, "JPY")
    # dòng giá đọc THIẾU «¥» («120» — số thuần) nằm giữa chữ gói và «Remaining: 1»: chỉ khi biết đó là giá CỦA CHÍNH Ô thì «Remaining: 1» mới
    # thuộc ô gói (không biết → dòng «120» bị coi là số coin của ô khác → «hết lượt» sai)
    lt = [L("1,500", 300, 200), L("120", 300, 260), L("Remaining: 1", 300, 300, 140), L("3,000", 800, 200), L("¥240", 800, 260)]
    left1 = [stepexec._flat("Remaining: 1")]
    ok(stepexec.once_left_in_card(lt, (300, 200), left1, S, ["¥120"]) and not stepexec.once_left_in_card(lt, (300, 200), left1, S, None)
       and not stepexec.once_left_in_card(lt, (300, 200), left1, S, [yen]),
       "«còn 1 lượt»: dòng giá đọc mất «¥» chỉ được nhận là giá của ô khi so chữ; giá theo SỐ TIỀN không nhận dòng số trần (vì vậy phải xét trên "
       "ĐÚNG lần đọc đã chọn ô — xem phần dưới)")
    scr = [L("190", 300, 300), L("120", 300, 446), L("Remaining: 1", 300, 470, 140)]
    ok(stepexec.pick_card(scr, ["190"], [yen], S) is None, "dòng giá đọc mất «¥» («120» — đo thật trên cửa hàng ¥) → KHÔNG khớp giá (thiếu loại tiền)")
    card = {"near_alts": [yen], "dir": "below"}
    ok(stepexec.loose_price_card(scr, S, ["190"], card) == "120" and stepexec.loose_price_card([L("190", 300, 300), L("S1.20", 300, 446)], S, ["190"],
       {"near_alts": [money.Price.of(120, "USD")], "dir": "below"}) == "S1.20"
       and stepexec.loose_price_card([L("190", 300, 300), L("¥120", 300, 446)], S, ["190"], card) == "",
       "chữ gói + dòng TRÔNG như giá mà không đọc chắc («120», «S1.20») → báo «thấy mà không rõ» (không kết luận «không có gói»); giá đọc rõ → không")

    once_read_tests(L, S, yen)
    sweep_proof_tests()
    once_proof_fuzz()
    usd_shop_tests()

    # ảnh cửa hàng THẬT (¥, 2026-12-17): bộ đọc chữ bỏ mất «¥» ở MỌI dòng giá («120», «590», «1,160»…) → theo luật chặt, so theo số tiền
    # KHÔNG thấy gói nào (không bấm). Ghi lại để thấy ngay: máy ví JPY mà OCR vẫn bỏ «¥» thì không mua được (xem HANDOFF).
    yen_of = lambda s: money.parse(s)[0]
    raw_hits = []
    for code, text, price, once in PACKAGES:
        pr = money.Price.of(yen_of(price), "JPY", price)
        for k, lines, size in shots:
            b, why_b, _ = cards.pick_package_card(lines, size, stepexec.alternatives(text), [pr], "below", {"marker": MARKER})
            if b:
                raw_hits.append((code, k))
    ok(not raw_hits, "ảnh thật đọc mất «¥» ở dòng giá → so theo số tiền không nhận ô nào (thiếu loại tiền = không khớp)", raw_hits)
    # cùng ảnh, dòng giá có «¥» (bộ đọc đọc được ký hiệu): so theo số tiền chọn ĐÚNG ô như so chữ, ở mọi ảnh
    price_of_line = {}
    for _c, _t, pr, _o in PACKAGES:
        price_of_line[pr.lstrip("¥")] = pr
    def with_yen(lines):
        out = []
        for ln in lines:
            t = str(ln["text"])
            # dòng giá = dòng chỉ có số ở hàng giá của ô (ảnh 750 px: ~281 px hàng trên / ~550–567 px hàng dưới; số coin ở ~136 / ~406–422)
            out.append(dict(ln, text="¥" + t) if t in price_of_line and (260 <= float(ln["y"]) <= 300 or 520 <= float(ln["y"]) <= 580) else dict(ln))
        return out
    shots = [(k, with_yen(lines), size) for k, lines, size in shots]
    diff = []
    for code, text, price, once in PACKAGES:
        pr = money.Price.of(yen_of(price), "JPY", price)
        for k, lines, size in shots:
            a, why_a, _ = cards.pick_package_card(lines, size, stepexec.alternatives(text), stepexec.alternatives(price), "below", {"marker": MARKER})
            b, why_b, _ = cards.pick_package_card(lines, size, stepexec.alternatives(text), [pr], "below", {"marker": MARKER})
            if (a, bool(why_a)) != (b, bool(why_b)):
                diff.append((code, k, a, b, why_a, why_b))
    picked = sum(1 for code, text, price, once in PACKAGES for k, lines, size in shots
                 if cards.pick_package_card(lines, size, stepexec.alternatives(text), [money.Price.of(yen_of(price), "JPY")], "below", {"marker": MARKER})[0])
    ok(not diff and picked >= 15, "ảnh thật có «¥» ở dòng giá (7 ảnh × 15 gói): so theo số tiền chọn đúng như so chữ (%d lần chọn)" % picked, diff)
    book = cards.CardBook()
    found = []
    for k, lines, size in shots:
        cs = cards.group_cards(lines, size, MARKER)
        for c in cs:
            c["size"] = size
        book.add_screen(cs)
    found = [dict(s["card"], seen=list(s["seen"])) for s in book.cards]
    pk = [{"code": c, "name": c, "ocr_text": x, "prices": {"JPY": {"amount": yen_of(pr), "display": "%s JPY" % pr}}} for c, x, pr, _o in PACKAGES]
    m = catalog.match(found, pk, "JPY")["packages"]
    ok(all(m[c]["count"] == 1 for c, _x, _p, _o in PACKAGES), "«Kiểm tra danh mục» với giá có số tiền (chữ hiển thị khác «¥120 JPY»): 15 gói mỗi gói đúng 1 ô",
       {c: v["count"] for c, v in m.items()})


if __name__ == "__main__":
    sys.exit(main())
