#!/usr/bin/env python3
"""
Kiểm phần trả lại dấu «¥» cho dòng giá tiền Yên (yenmark.py, gọi từ ocr._rapid_raw) — chạy bộ đọc chữ THẬT (RapidOCR), không cần iPhone:
  1. mảnh ảnh cửa hàng THẬT (iPhone 8, tài khoản Apple tiền Yên): ¥120 và ¥590 đọc đủ dấu, khớp giá gói; số coin vẫn là số trần; ô bị mép màn
     hình cắt («¥1» của «¥1,160») không bao giờ khớp;
  2. bảng mua App Store — ẢNH DỰNG (chưa có ảnh thật của bảng mua tiền Yên): nền sáng / tối, xoay dọc như ảnh thật đơn 78 / nằm ngang, vài phông;
  3. ca ÂM: ký hiệu khác, chữ Y, một gạch, che / cắt / mờ / gạch bỏ, đồng xu, nhiễu, JPEG xấu → KHÔNG lần nào thành «¥»;
  4. thiếu mô hình / hỏng → giữ số trần, không tải gì từ mạng; màn hình USD y như cũ và không nạp mô hình thứ hai;
  5. cả luồng đơn tiền Yên qua web nạp giả, ảnh → bộ đọc thật: đúng gói mua đúng một lần; sai giá / thiếu ký hiệu → không mua, treo.

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_yenmark.py
Không có RapidOCR (macOS dùng Apple Vision — tự đọc được «¥», hoặc máy chưa cài gói) thì bỏ qua các phần cần nó.
"""
from __future__ import annotations
import json, os, random, socket, subprocess, sys, tempfile, time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path[:0] = [APP, HERE]
os.environ.setdefault("IPF_OCR", "rapid")
import cv2
import numpy as np

import money
import ocr
import stepexec
import yenmark

FIX = os.path.join(HERE, "fixtures", "efootball-shop-jpy")
W, H = 1334, 750                                         # cỡ ảnh chụp iPhone 8 nằm ngang
TILE_Y = 380                                             # các mảnh ảnh thật cắt từ hàng này…
TILE_X = {"o-120": 92, "o-590": 680, "o-cat-mep": 1267}  # …và cột này của ảnh chụp
NEGATIVES = 1000                                         # số ca âm tối thiểu của phần 3
PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


# ====================== dựng ảnh ======================
def fonts() -> list:
    """Phông chữ có sẵn trên máy đang chạy (bộ đọc phải chịu được vài dáng «¥» khác nhau)."""
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    names = [os.path.join(win, f) for f in ("arial.ttf", "arialbd.ttf", "segoeui.ttf", "seguisb.ttf", "segoeuib.ttf", "calibri.ttf", "YuGothB.ttc",
                                            "msyh.ttc", "malgun.ttf")] + \
            ["/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    return [f for f in names if os.path.exists(f)]


def font_has(path, ch) -> bool:
    """Phông có ký tự này không (không có thì PIL vẽ ô vuông thay — ca thử thành vô nghĩa)."""
    from PIL import ImageFont
    f = ImageFont.truetype(path, 40)
    g = lambda c: (f.getlength(c), bytes(f.getmask(c)))
    return g(ch) not in (g("\ue123"), g("\uffff"))


def write(img, text, x, y, size, color, font, anchor="lt"):
    """Viết `text` lên ảnh BGR tại (x, y); trả hộp chữ (x0, y0, x1, y1)."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    d, f = ImageDraw.Draw(im), ImageFont.truetype(font, size)
    d.text((x, y), text, font=f, fill=color, anchor=anchor)
    img[:] = cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR)
    return tuple(int(v) for v in d.textbbox((x, y), text, font=f, anchor=anchor))


def jpeg(img, q):
    return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, int(q)])[1], cv2.IMREAD_COLOR)


def tile(name):
    return cv2.imread(os.path.join(FIX, name + ".png"))


def shop_screen(**tiles):
    """Màn cửa hàng: nền tối + các mảnh ô gói THẬT ở đúng chỗ cũ. `tiles`: tên mảnh (gạch nối → gạch dưới) → ảnh thay (None = mảnh gốc)."""
    img = np.full((H, W, 3), (34, 30, 30), np.uint8)
    for name, x in TILE_X.items():
        key = name.replace("-", "_")
        if tiles and key not in tiles:
            continue
        t = tiles.get(key) if tiles and tiles.get(key) is not None else tile(name)
        img[TILE_Y:TILE_Y + t.shape[0], x:x + t.shape[1]] = t
    return img


def sheet_screen(price, font, dark=False, rotated=True, size=32):
    """Bảng mua App Store DỰNG theo bố cục ảnh thật đơn 78 (iPhone 8: bảng xoay dọc ở nửa phải, nửa trái là trang chi tiết gói của game).
    Đây là ảnh DỰNG: phông của Apple không có trên máy thử, chưa có ảnh thật nào của bảng mua tiền Yên."""
    bg, fg, gray = ((30, 28, 28), (255, 255, 255), (152, 152, 157)) if dark else ((255, 255, 255), (0, 0, 0), (110, 110, 115))
    p = np.full((W - 664, H, 3), bg, np.uint8)            # bảng nhìn THẲNG: rộng 750, cao 670
    write(p, "App Store", 30, 52, 36, fg, font)
    write(p, "190 eFootball Coins", 60, 170, 28, fg, font)
    write(p, "eFootball", 60, 206, 24, gray, font)
    write(p, "In-App Purchase", 60, 240, 24, gray, font)
    write(p, price, 60, 335, size, fg, font)
    write(p, "One-time charge", 60, 378, 24, gray, font)
    write(p, "Account: shop-apple@example.com", 60, 460, 22, gray, font)
    cv2.rectangle(p, (245, 568), (505, 632), (255, 122, 0), -1)
    write(p, "Purchase", 375, 600, 30, (255, 255, 255), font, anchor="mm")
    img = np.full((H, W, 3), (34, 30, 30), np.uint8)
    write(img, "Product Details", 150, 660, 34, (90, 150, 255), font)
    write(img, "Paid 97", 150, 230, 34, (200, 200, 200), font)
    if rotated:
        img[:, 664:] = cv2.rotate(p, cv2.ROTATE_90_COUNTERCLOCKWISE)
    else:
        img[H - p.shape[0]:, (W - H) // 2:(W - H) // 2 + H] = p
    return img


def yen(amount):
    return money.Price(amount * 100, {"JPY"})


def texts(img):
    return [r["text"] for r in ocr.lines(img)]


# ====================== 1–2. ca dương ======================
def real_tests():
    print("== 1. Mảnh ảnh cửa hàng THẬT (¥120, ¥590, ô thứ ba bị cắt ở mép) ==")
    rec = ocr._state["rapid"].text_rec
    ok(not [c for c in "¥￥円" if c in rec.postprocess_op.character],
       "gốc của lỗi: từ điển mô hình Latin không có «¥» / «￥» / «円» (có rồi thì yenmark thành thừa — xem lại)")
    img = shop_screen()
    ls = ocr.lines(img)
    t = [r["text"] for r in ls]
    ok("¥120" in t and "¥590" in t and "120" not in t and "590" not in t, "ảnh thật: đọc ra «¥120» và «¥590» (trước đây «120», «590»)", t)
    ok("190" in t and "800" in t and not [x for x in t if x.startswith("¥") and x[1:] in ("190", "800", "97", "477")],
       "số coin cạnh đồng xu vàng, «Paid: 97» vẫn không có dấu tiền", t)
    size = (W, H)
    mk = ["Paid:"]
    for coins, amount, x in (("190", 120, 199), ("800", 590, 789)):
        card = {"near_alts": [yen(amount)], "dir": "below", "ident": {"marker": mk}}
        pos, why = stepexec._decide(ls, size, [coins], card)
        ok(pos is not None and abs(pos[0] - x) < 15 and not why, "gói %s · ¥%d: chọn đúng ô (cả hai cách nhận diện ô cùng chọn)" % (coins, amount), (pos, why))
        ok(stepexec._decide(ls, size, [coins], dict(card, near_alts=[yen(amount + 10)]))[0] is None, "…giá lệch 10 yên → không chọn ô nào")
        ok(stepexec._decide(ls, size, [coins], dict(card, near_alts=[money.Price(amount * 100, {"CNY"})]))[0] is None,
           "…gói tính bằng nhân dân tệ: «¥» trần không khớp (như trước giờ)")
        ok(stepexec._decide(ls, size, [coins], dict(card, near_alts=[money.Price(amount * 100, {"USD"})]))[0] is None, "…gói tính bằng đô: không khớp")
    ok(not stepexec._line_hits(ls, [yen(1), yen(1160)], size), "ô thứ ba bị mép cắt («¥1…»): không khớp ¥1,160, cũng không khớp ¥1", t)
    # cùng nội dung nén / co giãn / sáng tối khác nhau
    rng, got, n = random.Random(20261227), 0, 0
    miss = []
    for name, num in (("o-120", "120"), ("o-590", "590")):
        for _ in range(15):
            k, q, g = rng.uniform(0.85, 1.6), rng.randint(45, 95), rng.uniform(0.75, 1.1)
            im = cv2.resize(tile(name), None, fx=k, fy=k, interpolation=cv2.INTER_AREA if k < 1 else cv2.INTER_CUBIC)
            im = jpeg(np.clip(im * g, 0, 255).astype(np.uint8), q)
            n += 1
            if "¥" + num in texts(im):
                got += 1
            else:
                miss.append((num, round(k, 2), q, round(g, 2)))
    ok(got >= 0.9 * n, "mảnh thật co giãn 0,85–1,6 lần, JPEG 45–95, sáng 0,75–1,1: nhận %d/%d" % (got, n), miss)


def sheet_tests():
    print("== 2. Bảng mua App Store tiền Yên — ẢNH DỰNG (chưa có ảnh thật) ==")
    o = {"anchor": ["App Store"], "price": yen(120)}
    n = good = 0
    bad = []
    fs = fonts()[:5]
    for k, f in enumerate(fs):
        for dark in (False, True):
            for price, amount in (("¥120", 120), ("¥1,160", 1160)):
                if (k + dark + (amount > 999)) % 2 and k:       # phông đầu thử đủ, các phông sau xen kẽ cho nhanh
                    continue
                size = (32, 27, 38)[n % 3]               # cỡ chữ giá: như ảnh thật đơn 78, nhỏ hơn, to hơn
                st, why, _ = stepexec.sheet_state(ocr.lines(sheet_screen(price, f, dark, size=size)), ["Purchase"], dict(o, price=yen(amount)))
                n += 1
                if st and st["price"] == price:
                    good += 1
                else:
                    bad.append((os.path.basename(f), dark, price, size, why))
    ok(good == n and n, "bảng xoay DỌC, nền sáng / tối, %d phông, 3 cỡ chữ: đọc đúng «¥120» / «¥1,160», bảng đủ để bấm (%d/%d)" % (len(fs), good, n), bad)
    ls = ocr.lines(sheet_screen("¥120", fs[0], rotated=False))
    st, why, _ = stepexec.sheet_state(ls, ["Purchase"], o)
    ok(st and st["price"] == "¥120", "bảng nằm ngang: đọc đúng «¥120»", (why, [r["text"] for r in ls]))
    st, why, definite = stepexec.sheet_state(ls, ["Purchase"], dict(o, price=yen(590)))
    ok(st is None and definite and "khác giá gói" in why, "bảng ghi ¥120 mà gói ¥590 → không bấm", why)
    for wrong in ("120", "$120", "€120", "Y120", "CN¥120", "£120", "120円"):
        ls = ocr.lines(sheet_screen(wrong, next((f for f in fonts() if all(font_has(f, c) for c in wrong)), fs[0])))
        st, why, _ = stepexec.sheet_state(ls, ["Purchase"], o)
        ok(st is None, "bảng ghi «%s» → không bấm" % wrong, [r["text"] for r in ls])


# ====================== 3. ca âm ======================
def negative_tests():
    print("== 3. Ca ÂM: không lần nào con số thiếu bằng chứng thành «¥…» ==")
    rng = random.Random(89)
    fs = fonts()
    has = {}
    schemes = [((255, 255, 255), (30, 30, 34)), ((0, 0, 0), (255, 255, 255)), ((142, 142, 147), (255, 255, 255)), ((255, 255, 255), (0, 122, 255))]
    total, seen, wrong = 0, 0, []

    def check(kind, img, box, num):
        """Giả định bộ đọc chính đọc ĐÚNG con số và bỏ ký hiệu (trường hợp xấu nhất), chỉ xét phần «trả lại dấu»."""
        nonlocal total, seen
        total += 1
        if yenmark.glyph(img, box) is not None:
            seen += 1
        r = yenmark.restore([{"text": num, "raw": num, "conf": 1.0, "box": box, "cboxes": None}], img)[0]
        if r["text"] != num:
            wrong.append(kind)

    def draw(text, f=None, size=None, blur=True):
        f = f or rng.choice([x for x in fs if all(has.setdefault((x, c), font_has(x, c)) for c in text)] or [None])
        if f is None:
            return None
        fg, bg = rng.choice(schemes)
        img = np.full((110, 420, 3), bg[::-1], np.uint8)
        b = write(img, text, 90, 30, size or rng.randint(22, 44), fg, f)
        if blur and rng.random() < 0.4:
            img = cv2.GaussianBlur(img, (0, 0), rng.uniform(0.3, 1.4))
        return jpeg(img, rng.randint(25, 95)), (b[0] - 4, b[1] - 4, b[2] + 4, b[3] + 4), fg, bg
    nums = ("120", "590", "1,160", "2,900", "300")
    # (a) ký hiệu / chữ khác đứng trước con số — nặng nhất ở các dấu có dáng Y (mô hình thứ hai đọc «Ұ» thành «¥» gần như mọi lần)
    for ch, n in [(c, 60) for c in "ҰɎ₮Y"] + [(c, 10) for c in "$€£₩₫₴₹₽₱₭ƒVXWTFy羊半元円千キ辛¤#*+=~•◎4719"] + \
                 [(s, 10) for s in ("R$", "US$", "CN¥", "JP¥", "-¥", "¥¥", "¥-", "¥$", "RM", "kr", "")]:
        for _ in range(n):
            num = rng.choice(nums)
            d = draw(ch + num)
            if d is not None:
                check(ch, d[0], d[1], num)
    # (b) chính dấu «¥» THẬT của cửa hàng, hỏng một phần
    for name, num in (("o-120", "120"), ("o-590", "590")):
        t = tile(name)
        row = next(r for r in ocr.lines(t) if r["text"] == "¥" + num)
        box = (row["x"] - row["w"] // 2, row["y"] - row["h"] // 2, row["x"] + row["w"] // 2, row["y"] + row["h"] // 2)
        x0, y0, x1, y1 = yenmark.glyph(t, box)[0]
        w, h, bg = x1 - x0, y1 - y0, tuple(int(v) for v in np.median(t.reshape(-1, 3), axis=0))
        ink = t[y0:y1, x0:x1].max(axis=2) > 140
        side = ink[:, 1:5].mean(axis=1) + ink[:, -5:-1].mean(axis=1)
        bars = [r for r in range(h // 3, h) if side[r] > 1.0]
        cut = next(k for k in range(1, len(bars)) if bars[k] - bars[k - 1] > 1)      # hàng ảnh của gạch trên / gạch dưới
        foot = np.where(ink[-2:].any(axis=0))[0]

        def erase(im, ya, yb, xa, xb):
            im[max(0, ya):yb, max(0, xa):xb] = bg

        def no_bar(im, rows):
            for xa, xb in ((x0 - 2, x0 + int(foot[0]) - 1), (x0 + int(foot[-1]) + 2, x1 + 1)):
                erase(im, y0 + rows[0] - 1, y0 + rows[-1] + 2, xa, xb)
        cases = {
            "mất gạch trên": lambda im: no_bar(im, bars[:cut]), "mất gạch dưới": lambda im: no_bar(im, bars[cut:]),
            "mất cả hai gạch (thành Y)": lambda im: (no_bar(im, bars[:cut]), no_bar(im, bars[cut:])),
            "mất nửa trái": lambda im: erase(im, y0 - 2, y1 + 2, x0 - 2, x0 + w // 2), "mất nửa phải": lambda im: erase(im, y0 - 2, y1 + 2, x0 + w // 2, x1 + 1),
            "mất phần đỉnh": lambda im: erase(im, y0 - 2, y0 + int(h * 0.45), x0 - 2, x1 + 1), "mất phần chân": lambda im: erase(im, y0 + int(h * 0.55), y1 + 2, x0 - 2, x1 + 1),
            "mất hẳn dấu": lambda im: erase(im, y0 - 2, y1 + 2, x0 - 2, x1 + 1),
            "giá bị gạch bỏ": lambda im: cv2.line(im, (x0 - 6, y0 + h // 2), (box[2], y0 + h // 2), (255, 255, 255), 2),
            "đồng xu thay dấu": lambda im: im.__setitem__((slice(y0 - 2, y0 - 2 + 27), slice(x0 - 7, x0 - 7 + 27)), cv2.resize(tile("o-120")[8:43, 33:68], (27, 27))),
        }
        for kind, fn in cases.items():
            for q in (95, 75, 50, 30):
                im = t.copy()
                fn(im)
                check(kind, jpeg(im, q), box, num)
        for cutx in range(x0 + 1, x1, 2):                 # mép màn hình cắt vào dấu
            check("mép ảnh cắt dấu", t[:, cutx:].copy(), (0, box[1], box[2] - cutx, box[3]), num)
        for s in (3.5, 5.0):
            check("quá mờ", cv2.GaussianBlur(t, (0, 0), s), box, num)
        small = cv2.resize(t, None, fx=0.3, fy=0.3, interpolation=cv2.INTER_AREA)
        check("quá nhỏ", small, tuple(int(v * 0.3) for v in box), num)
        faint = (np.array(bg) + (t.astype(np.float32) - np.array(bg)) * 0.12).clip(0, 255).astype(np.uint8)
        check("quá nhạt", faint, box, num)
    # (b2) «¥» dựng ở MỌI CỠ (chữ số cao ~12–32 px) bị xoá hẳn một trong hai gạch — chỉ nhận ca đã kiểm là còn đúng một gạch
    def bars_of(ink):
        k = max(1, ink.shape[1] // 8)
        side, out = np.minimum(ink[:, k // 2:k // 2 + k + 1].mean(axis=1), ink[:, ink.shape[1] - k - 1 - k // 2:ink.shape[1] - k // 2].mean(axis=1)), []
        for y in range(int(len(ink) * 0.36), len(ink)):
            if side[y] > 0.3:
                if out and y - out[-1][-1] == 1:
                    out[-1].append(y)
                else:
                    out.append([y])
        return out
    one_bar = tries = 0
    while one_bar < 150 and tries < 1500:
        tries += 1
        f, num, (fg, bg) = rng.choice(fs), rng.choice(nums), rng.choice(schemes)
        im = np.full((110, 420, 3), bg[::-1], np.uint8)
        b = write(im, "¥" + num, 90, 30, rng.randint(16, 44), fg, f)
        box = (b[0] - 4, b[1] - 4, b[2] + 4, b[3] + 4)
        q = yenmark.glyph(im, box)
        if q is None:
            continue
        x0, y0, x1, y1 = q[0]
        part = lambda: yenmark._ink(im[y0 - 4:y1 + 4, x0 - 8:x1 + 1])[0][4:-4, 8:-1]
        ink = part()
        two, foot = bars_of(ink), np.where(ink[-2:].max(axis=0) > 0.3)[0]
        if len(two) != 2:
            continue
        g = rng.choice(two)
        im[y0 + g[0] - 1:y0 + g[-1] + 2, x0 - 1:x0 + foot[0]] = bg[::-1]
        im[y0 + g[0] - 1:y0 + g[-1] + 2, x0 + foot[-1] + 1:x1] = bg[::-1]
        if len(bars_of(part())) != 1:
            continue
        one_bar += 1
        check("còn một gạch", jpeg(im, rng.randint(30, 95)), box, num)
    ok(one_bar == 150, "dựng đủ 150 ca «¥» chỉ còn một gạch, chữ số cao ~12–32 px", (one_bar, tries))
    # (c) nhiễu / nét ngẫu nhiên ngay trước con số
    while total < NEGATIVES:
        num = rng.choice(nums)
        im, b, fg, bg = draw(num, blur=False)
        h = b[3] - b[1] - 8
        x1, w = b[0] + 4 - rng.randint(1, 4), int(h * rng.uniform(0.6, 1.0))
        col = tuple(int(v) for v in fg[::-1])
        if rng.random() < 0.5:
            m = np.random.default_rng(rng.randint(0, 1 << 30)).integers(0, 2, (rng.randint(4, 9), rng.randint(3, 7))).astype(np.uint8) * 255
            m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)[..., None] / 255.0
            y = b[1] + 4
            im[y:y + h, x1 - w:x1] = (im[y:y + h, x1 - w:x1] * (1 - m) + np.array(col) * m).astype(np.uint8)
        else:
            pt = lambda: (rng.randint(x1 - w, x1 - 1), rng.randint(b[1] + 4, b[3] - 4))
            for _ in range(rng.randint(3, 6)):
                cv2.line(im, pt(), pt(), col, rng.randint(1, 4))
        check("nhiễu", jpeg(im, rng.randint(30, 95)), (x1 - w - 3, b[1], b[2], b[3]), num)
    ok(not wrong and total >= NEGATIVES, "%d ca âm: 0 lần nhận nhầm (%d ca lọt phép kiểm hình, đều bị mô hình thứ hai chặn)" % (total, seen), wrong)


# ====================== 3b. từng chốt một ======================
def pieces():
    """Dấu «¥» và các chữ số cắt từ hai mảnh ảnh THẬT (phông của game) → {ký tự: mảnh ảnh}, màu nền. Dấu phẩy vẽ thêm (mảnh thật không có)."""
    out = {}
    for name, chars in (("o-120", "¥120"), ("o-590", "¥590")):
        im = tile(name)[154:188, 28:115]
        on = [bool(v) for v in (im.max(axis=2) > 95).any(axis=0)] + [False]
        k, start = 0, None
        for x, v in enumerate(on):
            if v and start is None:
                start = x
            elif not v and start is not None:
                out.setdefault(chars[k], im[:, max(0, start - 1):x + 1].copy())
                k, start = k + 1, None
    bg = np.median(tile("o-120").reshape(-1, 3), axis=0).astype(np.uint8)
    out[","] = np.full((34, 8, 3), bg, np.uint8)
    cv2.line(out[","], (4, 25), (3, 30), (250, 250, 250), 3)
    return out, bg


def compose(text, left=60, right=120):
    """Ghép `text` (dấu cách = trống 24 px) bằng các mảnh thật; trả (ảnh, hộp của từng ký tự, hộp sát dòng chữ như khung dò)."""
    P, bg = pieces()
    img, x, cells = np.full((90, 700, 3), bg, np.uint8), left, []
    for ch in text:
        if ch == " ":
            x += 24
            continue
        p = P[ch]
        img[26:60, x:x + p.shape[1]] = np.maximum(img[26:60, x:x + p.shape[1]], p)
        cells.append((x + 1, 26, x + p.shape[1] - 1, 60))
        x += p.shape[1]
    return img[:, :x + right].copy(), cells, (cells[0][0] - 3, 24, cells[-1][2] + 3, 62)


class Says:
    """Mô hình thứ hai GIẢ luôn nói đúng một câu — để thử riêng từng chốt khác. Nhớ các mảnh ảnh đã được đưa cho xem."""

    def __init__(self, txt, conf=0.99, rest="120"):
        self.r, self.crops = [(txt, conf), (rest, 0.99)], None

    def read(self, crops):
        self.crops = crops
        return self.r


def agree(img, box, num, latin=None, conf=1.0, sure=0.99, cboxes=None):
    """Chạy restore với mô hình thứ hai luôn ĐỒNG Ý là «¥»+`num`: chỉ còn các chốt hình chặn. Trả dòng kết quả."""
    t = num if latin is None else latin
    with mock.patch.object(yenmark, "_reader", Says("¥" + num, sure, num)):
        return yenmark.restore([{"text": t, "raw": t, "conf": conf, "box": tuple(box), "cboxes": cboxes}], img)[0]


def figure(top="V", foot=1, left=(0.52, 0.72), right=(0.52, 0.72)):
    """Vẽ một dấu 48×48 kiểu «¥»: đỉnh «V» / phẳng, `foot` chân, độ cao các gạch bên trái / bên phải → độ có mực 0…1."""
    m = np.zeros((48, 48), np.uint8)
    if top == "V":
        cv2.line(m, (3, 0), (23, 24), 255, 5); cv2.line(m, (44, 0), (24, 24), 255, 5)
    else:
        cv2.line(m, (0, 4), (47, 4), 255, 7); cv2.line(m, (24, 4), (24, 24), 255, 6)
    for x in {1: (24,), 2: (14, 34)}[foot]:
        cv2.line(m, (24, 22), (x, 36), 255, 5); cv2.line(m, (x, 36), (x, 47), 255, 6)
    for x, ys in ((0, left), (27, right)):
        for y in ys:
            m[int(y * 48) - 2:int(y * 48) + 2, x:x + 21] = 255
    return m.astype(np.float32) / 255


def edge_tests():
    print("== 3b. Từng chốt hình một: mô hình thứ hai GIẢ luôn đồng ý, chỉ hình được quyền chặn (chữ số thật của game) ==")
    nums = ("120", "590", "1,120", "12,000", "950", "11,590")
    img, cells, box = compose("¥120")
    ok(all(agree(*(lambda c: (c[0], c[2]))(compose("¥" + n)), n)["text"] == "¥" + n for n in nums), "ghép từ chữ số thật: %s đều được nhận" % ", ".join(nums))

    # ---- bên phải: khung dò hụt chữ số cuối, chữ số cuối mờ dần, thứ khác đứng sát ----
    def short_read(im, cells, box, num):
        """Mô hình Latin đọc thiếu chữ số cuối thành `num`; mô hình thứ hai đồng ý TRỪ KHI mảnh ảnh cho nó xem có trọn chữ số cuối đó. Bị nhận?"""
        class Looks(Says):
            def read(self, crops):
                start = (crops[0].ctypes.data - im.ctypes.data) % im.strides[0] // 3
                full = start + crops[0].shape[1] >= cells[-1][2]
                return [("¥" + num + "0" * full, 0.99), (num + "0" * full, 0.99)]
        with mock.patch.object(yenmark, "_reader", Looks("")):
            return yenmark.restore([{"text": num, "raw": num, "conf": 1.0, "box": tuple(box), "cboxes": None}], im)[0]["text"] != num
    bad = []
    for n in nums + ("22,000", "110", "1100"):
        im, cs, b = compose("¥" + n)
        for q in (95, 60, 35):
            for x1 in range(cs[-1][0] - 4, cs[-1][2]):    # khung dừng ở khe trước chữ số cuối, hoặc cắt ngang chữ số đó
                if short_read(jpeg(im, q), cs, (b[0], b[1], x1, b[3]), n[:-1].rstrip(",")):
                    bad.append((n, q, x1 - cs[-1][0]))
    ok(not bad, "khung dò hụt chữ số cuối («¥12,000» → «12,00»), dừng ở bất cứ cột nào: không bao giờ nhận con số thiếu", bad)
    im, cs, b = compose("¥120")
    cutbox = (b[0], b[1], (cs[-1][0] + cs[-1][2]) // 2, b[3])
    says = Says("¥12", rest="12")
    with mock.patch.object(yenmark, "_reader", says):
        yenmark.restore([{"text": "12", "raw": "12", "conf": 1.0, "box": cutbox, "cboxes": None}], im)
    ok(says.crops is not None and all(c.shape[1] >= cs[-1][2] - x for c, x in zip(says.crops, (cs[0][0], cs[1][0]))) and (says.crops[1][:, -1] == im[0, 0]).all(),
       "khung cắt NGANG chữ số cuối: mô hình thứ hai được xem trọn chữ số đó và quãng trống sau nó", [c.shape for c in says.crops or ()])
    faint, bg = [], im[0, 0].astype(np.float32)
    for n in ("1200", "5901", "12,000", "110"):
        for level in (0.1, 0.15, 0.25, 0.4, 0.7):
            for q in (95, 50):
                im, cs, b = compose("¥" + n)
                im[:, cs[-1][0] - 1:] = (im[:, cs[-1][0] - 1:] * level + bg * (1 - level)).astype(np.uint8)
                for x1 in (cs[-2][2] + 1, cs[-1][2] + 3):      # khung dò bỏ chữ số mờ ra ngoài / vẫn trùm nó mà mô hình Latin bỏ qua
                    if short_read(jpeg(im, q), cs, (b[0], b[1], x1, b[3]), n[:-1]):
                        faint.append((n, level, q, x1))
    ok(not faint, "chữ số cuối mờ còn 10–70% độ đậm: không nhận con số thiếu", faint)
    near = {}
    for gap in (8, 14, 24, 40, 80):                          # chữ số cao 23 px: một chữ số ≈ 17 px
        im, cs, b = compose("¥120")
        im[24:60, b[2] - 3 + gap:b[2] - 3 + gap + 20] = (0, 150, 240)
        near[gap] = agree(im, b, "120")["text"]
    ok(near == {8: "120", 14: "120", 24: "¥120", 40: "¥120", 80: "¥120"}, "biểu tượng khác màu bên phải: sát trong một chữ số thì không nhận, xa hơn thì không cản", near)
    over = []
    for n in ("1200", "5901", "110"):                        # biểu tượng to hơn chữ đè hẳn lên chữ số cuối, liền với chữ số trước nó
        im, cs, b = compose("¥" + n)
        im[27:59, cs[-1][0] - 3:cs[-1][0] + 29] = cv2.resize(tile("o-120")[8:43, 33:68], (32, 32))
        over.append(agree(im, (b[0], b[1], cs[-1][0] + 30, b[3]), n[:-1])["text"])
    ok(over == ["120", "590", "11"], "biểu tượng đè lên chữ số cuối, dính vào chữ số trước: không nhận con số thiếu", over)
    im, cs, b = compose("¥120")
    im = (120 +(im.astype(np.float32) - bg) * 0.6).clip(0, 255).astype(np.uint8)      # chữ sáng trên nền xám vừa, vật TỐI bên phải (ngược hẳn màu chữ)
    dark = im.copy()
    dark[24:60, b[2] + 5:b[2] + 25] = 0
    ok(agree(im, b, "120")["text"] == "¥120" and agree(dark, b, "120")["text"] == "120", "nền xám, vật tối hơn nền đứng sát bên phải: cũng không nhận")
    im, cs, b = compose("¥1,120")
    ok(agree(im[:, :cs[1][2] + 2], (b[0], b[1], cs[1][2] + 2, b[3]), "1")["text"] == "1" and agree(im[:, :cs[-1][2] + 14], b, "1,120")["text"] == "¥1,120",
       "mép ảnh cắt ngay sau chữ số → không nhận; còn thấy quãng trống sau chữ số cuối → nhận")

    # ---- khe trong dòng ----
    im, cs, b = compose("¥12000")
    im[:, cs[1][0] - 1:cs[1][2] + 1] = im[0, 0]
    ok(agree(im, b, "2000")["text"] == "2000", "chữ số 1 bị mất, còn khe rộng sau dấu («¥ 2000»): không nhận")
    im, cs, b = compose("¥110 5")
    ok(agree(im, b, "1105")["text"] == "1105", "hai con số cạnh nhau bị đọc gộp («¥110 5» → «1105»): không nhận")
    im, cs, b = compose("¥11,1")
    ok(agree(im, b, "111")["text"] == "¥111", "…khe thường quanh số 1 và dấu phẩy (rộng nhất của phông này) vẫn nhận")

    # ---- bên trái, dáng dấu ----
    for left, name in ((0, "đồng xu"), (1, "chữ số")):
        im, cs, b = compose("¥120")
        im[26:60, cs[0][0] - 24:cs[0][0] - 3] = cv2.resize(tile("o-120")[8:43, 33:68], (21, 34)) if left == 0 else cv2.resize(pieces()[0]["9"], (21, 34))
        ok(agree(im, b, "120")["text"] == "120", "%s đứng sát bên trái dấu: không nhận" % name)
    got = []
    for gap in (4, 5):                                     # khung dò bắt đầu ĐÚNG ở dấu, ký hiệu khác nằm ngay ngoài khung: chỉ chốt «bên trái trống» thấy nó
        im, cs, b = compose("¥120")
        im[26:60, cs[0][0] - gap - 21:cs[0][0] - gap] = cv2.resize(pieces()[0]["9"], (21, 34))
        got.append(agree(im, (cs[0][0],) + b[1:], "120")["text"])
    ok(got == ["120", "120"], "ký hiệu bên trái nằm ngoài khung dò («CN¥120», «-¥120» mà khung chỉ trùm «¥120»): không nhận", got)
    for ys, bad_side in (((0.40, 0.60), "left"), ((0.52,), "left"), ((0.52,), "right"), ((0.72,), "right"), ((), "right")):
        ok(yenmark._yen_shape(figure()) and not yenmark._yen_shape(figure(**{bad_side: ys})),
           "gạch bên %s ở %s, bên kia đủ hai gạch: không phải «¥»" % ({"left": "trái", "right": "phải"}[bad_side], ys or "không đâu"))
    ok(not yenmark._yen_shape(figure(left=(0.52,), right=(0.52,))) and not yenmark._yen_shape(figure(left=(), right=())), "một gạch / không gạch: không phải «¥»")
    ok(not yenmark._yen_shape(figure(top="phẳng")), "đỉnh phẳng (kiểu ₮): không phải «¥»")
    ok(not yenmark._yen_shape(figure(foot=2)), "hai chân: không phải «¥»")
    P, bg = pieces()
    im, cs, b = compose("¥120")
    im[:, :cs[1][0] - 1] = bg
    small = cv2.resize(P["¥"], None, fx=0.75, fy=0.75, interpolation=cv2.INTER_AREA)
    y1, x1 = 55, cs[1][0] - 1
    im[y1 - small.shape[0] + 3:y1 + 3, x1 - small.shape[1]:x1] = small
    ok(agree(im, (x1 - small.shape[1] - 2,) + b[1:], "120")["text"] == "120", "dấu nhỏ hơn hẳn chữ số: không nhận")
    im, cs, b = compose("¥120")
    ys = [y for y in range(30, 56) if agree(cv2.line(im.copy(), (cs[0][0], y), (b[2], y), (250, 250, 250), 2), b, "120")["text"] != "120"]
    ok(not ys, "giá bị gạch bỏ, đường gạch ở mọi độ cao (kể cả trùng với gạch của dấu): không nhận", ys)

    # ---- nhỏ quá ----
    passed = []
    with mock.patch.object(yenmark, "MIN_H", 0):             # các cỡ mà riêng phần dáng chữ vẫn cho qua — chốt chiều cao phải tự chặn được chúng
        for n in ("120", "590", "1,120"):
            im, cs, b = compose("¥" + n)
            for k in range(26, 47):
                s = cv2.resize(im, None, fx=k / 100, fy=k / 100, interpolation=cv2.INTER_AREA)
                bb = [int(v * k / 100) for v in b[:2]] + [int(v * k / 100) + 1 for v in b[2:]]
                if agree(s, bb, n)["text"] != n:
                    passed.append((s, bb, n))
    ok(len(passed) >= 5 and all(agree(*c)["text"] == c[2] for c in passed), "chữ số cao dưới 11 px: không nhận (%d ca mà phần dáng chữ cho qua)" % len(passed), len(passed))

    # ---- chữ mô hình Latin đọc ra ----
    im, cs, b = compose("¥590")
    ok(agree(im, b, "590", latin="Y590")["text"] == "¥590", "mô hình Latin viết «Y590» và đủ hai bằng chứng: nhận")
    for latin in ("4590", "7590", "1590", "A590", "$590", "-590", "590.", "590円"):
        ok(agree(im, b, "590", latin=latin)["text"] == latin, "mô hình Latin viết «%s»: giữ nguyên (số tiền không rõ)" % latin)
    im, cs, b = compose("¥012")
    for n in ("012", "0", "1,16", "1160,0", "12,0000", "12345678"):
        ok(agree(im, b, n)["text"] == n, "«%s» không phải cách viết giá tiền Yên: giữ nguyên" % n)

    # ---- dòng trả ra: hộp, hộp từng ký tự, độ chắc ----
    im, cs, b = compose("¥120")
    mark = yenmark.glyph(im, b)[0]
    ok(all(abs(p - q) <= 2 for p, q in zip((mark[0], mark[2]), (cs[0][0], cs[0][2]))), "hộp của dấu đúng chỗ", (mark, cs[0]))
    r = agree(im, (cs[0][0] + 3,) + b[1:], "120", sure=0.91, cboxes=cs[1:])
    ok(r["box"] == (mark[0],) + b[1:], "khung dò cắt vào dấu → hộp của dòng nới ra cho trùm dấu", (r["box"], mark))
    ok(r["cboxes"] == [mark] + cs[1:] and len(r["cboxes"]) == len(r["text"]), "mỗi ký tự của dòng mới một hộp, hộp đầu là của dấu", r["cboxes"])
    ok(ocr._rapid_range(r, 0, 1) == mark and ocr._rapid_range(r, 1, 4)[0] == cs[1][0], "hộp của riêng «¥» và của riêng «120» trong dòng mới đều đúng")
    r2 = agree(im, b, "120", latin="Y120", cboxes=cs)
    ok(r2["cboxes"] == [mark] + cs[1:], "mô hình Latin viết «Y120» (đã có hộp cho chữ Y): vẫn đúng một hộp mỗi ký tự", r2["cboxes"])
    ok(r["conf"] == 0.91 and agree(im, b, "120", conf=0.5)["conf"] == 0.5 and r["raw"] == "¥120", "độ chắc của dòng = mức kém hơn của hai mô hình", r["conf"])

    # ---- phép đo không bao giờ ném lỗi (lỗi nào cũng thành một dòng nhật ký «hỏng» cho người vận hành) ----
    rng, screen, boom = random.Random(4), shop_screen(), []
    for _ in range(1500):
        x0, y0 = rng.randint(0, W - 2), rng.randint(0, H - 2)
        bx = (x0, y0, min(W, x0 + rng.randint(1, 260)), min(H, y0 + rng.randint(1, 90)))
        try:
            yenmark.glyph(screen, bx)
        except Exception as e:
            boom.append((bx, repr(e)))
    ok(not boom, "1.500 khung bất kỳ trên màn cửa hàng: phép kiểm hình không ném lỗi", boom[:3])


# ====================== 3c. báo cho người vận hành ======================
def report_tests():
    print("== 3c. Mô hình thứ hai hỏng → người vận hành thấy lý do (một dòng nhật ký giãn cách + trang Hệ thống) ==")
    im, cs, b = compose("¥120")
    row = lambda: [{"text": "120", "raw": "120", "conf": 1.0, "box": b, "cboxes": None}]
    said, clock, tries = [], [1000.0], [0]

    def broken_path():
        tries[0] += 1
        raise MemoryError()
    fresh = lambda: {"why": "", "at": 0.0, "said": None}
    with mock.patch.object(yenmark, "_reader", yenmark.Reader()), mock.patch.object(yenmark, "_model_path", broken_path), \
         mock.patch.object(yenmark, "_fault", fresh()), mock.patch.object(yenmark, "on_error", said.append), \
         mock.patch.object(yenmark.time, "monotonic", lambda: clock[0]):
        out = [yenmark.restore(row(), im)[0]["text"] for _ in range(20)]
        ok(out == ["120"] * 20 and tries[0] == 1, "nạp hỏng: giữ số trần, 20 lần đọc liền nhau chỉ thử nạp MỘT lần", (out[:3], tries))
        ok(len(said) == 1 and "MemoryError" in said[0] and "Yên" in said[0], "…và chỉ ghi MỘT dòng nhật ký, có lý do", said)
        clock[0] += yenmark.RETRY_SECS + 1
        yenmark.restore(row(), im)
        ok(tries[0] == 2 and len(said) == 1, "quá %d giây thì thử nạp lại, chưa ghi thêm dòng nào" % yenmark.RETRY_SECS, (tries, len(said)))
        clock[0] += yenmark.SAY_SECS
        yenmark.restore(row(), im)
        ok(len(said) == 2, "còn hỏng sau %d phút → nhắc lại một dòng" % (yenmark.SAY_SECS // 60), len(said))
    with mock.patch.object(yenmark, "_fault", fresh()), mock.patch.object(yenmark, "_model_path", lambda: "x"), mock.patch.object(yenmark, "on_error", None):
        import sysinfo
        names = {"available": lambda: True, "engine": lambda: "rapid"}
        shown = lambda: sysinfo._ocr_engine()
        with mock.patch.multiple(ocr, **names):
            ok(yenmark.problem() == "" and shown() == "RapidOCR", "chưa thấy gì hỏng: trang Hệ thống chỉ ghi tên bộ đọc", shown())

            class Dies(Says):
                def read(self, crops):
                    raise ValueError("ảnh hỏng")
            with mock.patch.object(yenmark, "_reader", Dies("")):
                t = yenmark.restore(row(), im)[0]["text"]
            ok(t == "120" and "ảnh hỏng" in yenmark.problem() and "RapidOCR" in shown() and "¥" in shown() and "ảnh hỏng" in shown(),
               "lỗi LÚC ĐỌC: giữ «120», trang Hệ thống ghi rõ lý do", (t, shown()))
            said.clear()
            with mock.patch.object(yenmark, "_reader", Dies("")), mock.patch.object(yenmark, "on_error", said.append):
                yenmark.restore(row(), im)
            ok(len(said) == 1 and "ảnh hỏng" in said[0], "…nhật ký cũng có (dù lần hỏng đầu xảy ra lúc chưa có nơi ghi)", said)
            with mock.patch.object(yenmark, "_reader", Dies("")), mock.patch.object(yenmark, "_fault", fresh()), mock.patch.object(yenmark, "on_error", lambda s: 1 / 0):
                ok(yenmark.restore(row(), im)[0]["text"] == "120", "nơi ghi nhật ký hỏng: lần đọc vẫn ra kết quả")
            ok(agree(im, b, "120")["text"] == "¥120" and yenmark.problem() == "" and shown() == "RapidOCR", "đọc lại được → hết báo lỗi", shown())
            with mock.patch.object(ocr, "engine", lambda: "vision"), mock.patch.object(yenmark, "problem", lambda: "hỏng"):
                ok(shown() == "Apple Vision", "máy đọc bằng Apple Vision: không nhắc tới mô hình của RapidOCR", shown())
    with mock.patch.object(yenmark, "MODEL", "khong-co-mo-hinh.onnx"), mock.patch.object(yenmark, "_fault", fresh()):
        ok("khong-co-mo-hinh.onnx" in yenmark.problem(), "thiếu tệp mô hình: trang Hệ thống báo NGAY, không đợi tới lúc gặp giá tiền Yên", yenmark.problem())
    import store
    real_data, store.DATA_DIR = store.DATA_DIR, tempfile.mkdtemp(prefix="yen-gui-")       # nạp gui không được đụng dữ liệu thật
    try:
        import gui
    finally:
        store.DATA_DIR = real_data
    with mock.patch.object(yenmark, "_reader", Dies("")), mock.patch.object(yenmark, "_fault", fresh()):
        for _ in range(3):
            yenmark.restore(row(), im)
    lines = [e for e in gui.RUNNER.logs if e["name"] == "Bộ đọc chữ"]
    ok(len(lines) == 1 and lines[0]["kind"] == "bad" and "ảnh hỏng" in lines[0]["text"], "trong app thật (gui): 3 lần hỏng → đúng một dòng đỏ trong nhật ký", lines)


# ====================== 4. chi phí, hỏng hóc ======================
def cost_tests():
    print("== 4. Chỉ tốn thêm khi cần; thiếu mô hình / hỏng thì giữ số trần, không tải gì ==")
    usd = cv2.imread(os.path.join(HERE, "fixtures", "efootball-shop-usd", "shop-sale-190-1500.jpg"))
    fresh = yenmark.Reader()
    with mock.patch.object(yenmark, "_reader", fresh):
        with_mark = ocr._rapid_raw(usd)
        with mock.patch.object(yenmark, "restore", lambda rows, img: rows):
            plain = ocr._rapid_raw(usd)
    ok([(r["text"], r["box"]) for r in with_mark] == [(r["text"], r["box"]) for r in plain] and fresh._rec is None and not fresh.error,
       "cửa hàng USD thật: kết quả đọc y hệt khi không có phần này, mô hình thứ hai KHÔNG được nạp")
    img = shop_screen()
    rows = [dict(r) for r in ocr._rapid_raw(img)]
    bare = [dict(r, text=r["text"].lstrip("¥"), raw=r["raw"].lstrip("¥"), cboxes=None) for r in rows]
    t0 = time.perf_counter()
    for _ in range(10):
        yenmark.restore([dict(r) for r in bare if r["text"] in ("190", "800", "3,692")], img)
    t_none = (time.perf_counter() - t0) / 10
    t0 = time.perf_counter()
    for _ in range(5):
        yenmark.restore([dict(r) for r in bare], img)
    print("  (thời gian thêm mỗi lần đọc: màn không có «¥» %.1f ms; màn cửa hàng có ba giá ¥ %.0f ms)" % (t_none * 1000, (time.perf_counter() - t0) / 5 * 1000))
    # vị trí từng ký tự vẫn đúng: tìm riêng «120» trong dòng «¥120» phải ra trong khung dòng đó, tìm «¥120» ra tâm dòng
    p, q = ocr.find(img, "120", fast=False), ocr.find(img, "¥120", fast=False)
    ok(p and q and 117 <= p[0] <= 203 and 117 <= q[0] <= 203 and abs(p[1] - 550) < 8, "ocr.find vẫn ra đúng chỗ trong dòng giá", (p, q))

    def refuse(*a, **k):
        raise AssertionError("không được mở kết nối mạng")
    import rapidocr.ch_ppocr_rec
    broken, built = yenmark.Reader(), []
    with mock.patch.object(yenmark, "MODEL", "khong-co-mo-hinh.onnx"), mock.patch.object(yenmark, "_reader", broken), \
         mock.patch.object(rapidocr.ch_ppocr_rec, "TextRecognizer", lambda cfg: built.append(cfg)), \
         mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "create_connection", refuse):
        t = [r["text"] for r in ocr._rapid_raw(img)]
    ok("120" in t and "590" in t and not [x for x in t if "¥" in x] and "thiếu tệp mô hình khong-co-mo-hinh" in broken.error,
       "thiếu tệp mô hình thứ hai → số trần như trước (không mua), lý do nêu rõ, không tải từ mạng", (t, broken.error))
    ok(not built, "…không dựng bộ đọc của rapidocr khi thiếu tệp (dựng là nó tự tải mô hình từ mạng)", built)
    locked = []
    with mock.patch.object(yenmark, "restore", lambda rows, im: locked.append(ocr._rapid_lock.locked())):
        ocr._rapid_raw(img)
    ok(locked == [True], "phần thêm chạy TRONG khoá của RapidOCR (nhiều máy dùng chung một bộ đọc)", locked)
    with mock.patch.object(yenmark, "glyph", side_effect=RuntimeError("hỏng")):
        t = [r["text"] for r in ocr._rapid_raw(img)]
    ok("120" in t and "190" in t, "phần kiểm hình ném lỗi → lần đọc vẫn ra kết quả của bộ đọc chính", t)
    # mô hình thứ hai nói khác bộ đọc chính → không nhận
    for txt, conf in (("¥1120", 0.99), ("¥12", 0.99), ("120", 0.99), ("$120", 0.99), ("CN¥120", 0.99), ("¥120円", 0.99), ("¥120", 0.5), ("", 0.0)):
        with mock.patch.object(yenmark, "_reader", Says(txt, conf)):
            r = yenmark.restore([dict(next(b for b in bare if b["text"] == "120"))], img)[0]
        ok(r["text"] == "120", "hình có «¥» nhưng mô hình thứ hai đọc «%s» (chắc %.2f) → giữ «120»" % (txt, conf), r["text"])
    with mock.patch.object(yenmark, "_reader", Says("¥120", rest="¥120")):
        r = yenmark.restore([dict(next(b for b in bare if b["text"] == "120"))], img)[0]
    ok(r["text"] == "120", "cắt bỏ nét rồi mà mô hình vẫn đọc ra dấu (hai dấu liền nhau) → giữ «120»", r["text"])
    with mock.patch.object(yenmark, "_reader", Says("￥120")):
        r = yenmark.restore([dict(next(b for b in bare if b["text"] == "120"))], img)[0]
    ok(r["text"] == "¥120", "dạng toàn khổ «￥» được ghi thành «¥»", r["text"])
    if os.name == "nt":
        # đường nhanh của Windows (winrt) thường được nạp TRƯỚC lần đầu cần mô hình thứ hai — nạp sai thứ tự onnxruntime ⇄ winrt là hỏng hẳn
        code = ("import sys; sys.path[:0] = [%r, %r]; import ocr, test_yenmark as t; w = ocr._load_win(); "
                "print(w, '¥120' in t.texts(t.shop_screen()))" % (APP, HERE))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=300, env=dict(os.environ, PYTHONUTF8="1"))
        ok(r.stdout.strip().endswith("True"), "nạp đường nhanh của Windows trước, mô hình thứ hai sau: vẫn đọc ra «¥120»", (r.stdout[-200:], r.stderr[-300:]))


# ====================== 5. cả luồng đơn ======================
def flow_tests():
    print("== 5. Đơn tiền Yên qua web nạp giả: ảnh cửa hàng (mảnh thật) + bảng mua (dựng) → bộ đọc THẬT → chốt nhận diện gói → mua ==")
    import fake_shop
    import jobflow
    import store
    import test_api_mode as T
    import wallets
    f0 = fonts()[0]
    real_data, store.DATA_DIR = store.DATA_DIR, tempfile.mkdtemp(prefix="yen-data-")
    jobflow.JobFlow.HOLD_POLL = 0.15
    T.SCREENS["apple_pw"] = "Sign in with Apple ID Enter the password for shop-apple@example.com Cancel Sign In"

    class YenGame(T.FakeGame):
        """Màn cửa hàng và bảng mua là ẢNH (đọc bằng bộ đọc thật); cú bấm tính theo toạ độ ảnh. Các màn khác như FakeGame."""

        def __init__(self, shop_img, sheet_price="¥120", dark=False):
            super().__init__(T.accounts())
            self.img = {"shop": shop_img}
            self.sheet_price, self.dark = sheet_price, dark
            self.cards, self.buys = [], 0

        def picture(self):
            if self.screen == "sheet" and "sheet" not in self.img:
                self.img["sheet"] = sheet_screen(self.sheet_price, f0, self.dark)
            return self.img.get(self.screen)

        def click(self):
            if self.picture() is None:
                return super().click()
            self.clicks += 1
            x, y = self.pointer or (0, 0)
            if self.screen == "shop" and TILE_Y <= y <= TILE_Y + 245:
                code = "c190" if 92 <= x <= 655 else ("c800" if 680 <= x <= 1242 else "cat-mep")
                self.cards.append(code)
                self.pending_pkg, self.screen = code, "sheet"
            elif self.screen == "sheet" and 1232 <= x <= 1296 and 245 <= y <= 505:
                self.buys += 1
                self.screen = "apple_pw"

        def tap(self, label):
            if self.screen == "apple_pw" and label == "signin":
                self.purchases.append((self.user, self.pending_pkg))
                self.screen = "result_ok"
            elif self.screen == "result_ok" and "dong" in label:
                self.screen = "main"
            else:
                super().tap(label)

    class YenEyes(T.FakeEyes):
        def screenshot(self):
            im = self.g.picture()
            if im is not None:
                return im
            im = np.full((H, W, 3), 40, np.uint8)         # màn chữ của máy giả: mỗi màn một ảnh khác nhau, cùng cỡ
            im[:, ::list(T.SCREENS).index(self.g.screen) + 2] = 90
            return im

        def _real(self, img):
            im = self.g.picture()
            return im if im is not None and (img is None or img is im) else None

        def text_lines(self, img=None):
            im = self._real(img)
            return super().text_lines(img) if im is None else [{k: r[k] for k in ("text", "x", "y", "w", "h")} for r in ocr.lines(im)]

        def read_text(self, img=None, **kw):
            im = self._real(img)
            return super().read_text(img) if im is None else ocr.text(im)

        def find_text(self, needle, img=None, **kw):
            im = self._real(img)
            return super().find_text(needle, img) if im is None else ocr.find(im, needle, fast=False)

    buy = [s for s in json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]["purchase"]]
    card, sheet = dict(buy[0], timeout=1), dict(next(s for s in buy if stepexec.is_sheet(s)), sheet_wait=3, confirm_wait=10, settle=0.5)
    card.pop("scroll", None)                             # (máy giả không lướt được danh sách ảnh)
    steps = {"purchase": [card, sheet, {"type": "tap_text", "text": "Sign In", "timeout": 5}]}
    shop = fake_shop.FakeShop()
    shop.features = tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)
    shop.add_game("game-yen", "Game tiền Yên", T.RULES + [{"when": "card_marker", "value": "Paid:"}], T.OTP_CFG, packages=[
        {"code": "c190", "name": "190 Coins", "ocr_text": "190", "price_text": "$0.99", "limit_type": "multi", "max_qty": 5},
        {"code": "c800", "name": "800 Coins", "ocr_text": "800", "price_text": "$4.99", "limit_type": "multi", "max_qty": 5}])
    rigs = []
    n = [0]

    def order(code, prices, game):
        """Một máy có ví JPY nhận một đơn `code`; trả (đơn, máy, treo?) khi đã xong / đã treo."""
        n[0] += 1
        # đọc sẵn các ảnh của ca này (kết quả đọc được nhớ theo nội dung ảnh): máy chạy thử đang bận thì một lần đọc bảng xoay dọc có thể mất cả
        # chục giây — bài này kiểm QUYẾT ĐỊNH mua, không kiểm giờ chờ
        ocr.lines(game.img["shop"])
        game.screen = "sheet"
        ocr.lines(game.picture())
        game.screen = "home"
        for c, (amount, disp) in prices.items():
            shop.set_price("game-yen", c, "JPY", amount * 100, disp)
        name = "yen-%02d" % n[0]
        wallets.save(name, "shop-apple@example.com", "JPY", password="MatKhauApple#9")
        wallets.topup(name, "50.000", "số dư ban đầu")
        r = T.Rig(shop, game, name=name, pool="game-yen", local_steps=steps)
        r.nav.e = YenEyes(game)
        rigs.append(r)
        h = shop.create_order("Y-%02d" % n[0], "a@test.vn", "PassA#1", [{"code": code, "qty": 1}], pool="game-yen")
        r.start()
        held = lambda: shop.job(h).get("id") is not None and shop.job_row(h).get("hold_since") is not None
        T.wait_until(lambda: shop.job(h)["status"] in ("done", "failed", "review") or held(), 240)
        res = shop.job(h), held()
        r.stop(force=True)
        shop.move_all_queued_to_manual()
        return res + (r.text(),)

    yens = {"c190": (120, "¥120"), "c800": (590, "¥590")}
    real = shop_screen()
    no_sign = tile("o-120")                              # chính mảnh thật, xoá hẳn dấu «¥» trước «120»
    x0, y0, x1, y1 = yenmark.glyph(no_sign, (25, 150, 110, 190))[0]
    no_sign[y0 - 2:y1 + 2, x0 - 2:x1 + 1] = np.median(no_sign.reshape(-1, 3), axis=0)
    try:
        with mock.patch.object(ocr, "_CACHE_MAX", 60):   # các ảnh lặp lại y hệt: nhớ kết quả đọc cho bài thử nhanh (kết quả không đổi)
            g = YenGame(real)
            j, held, log = order("c190", yens, g)
            ok(j["status"] == "done" and g.cards == ["c190"] and g.buys == 1 and g.purchases == [("a@test.vn", "c190")],
               "gói 190 · ¥120: chọn đúng ô, bảng mua đúng giá → mua ĐÚNG MỘT LẦN, đơn xong", (j["status"], j["message"], g.cards, g.buys, log[-600:]))
            g = YenGame(real, sheet_price="¥590", dark=True)
            j, held, log = order("c800", yens, g)
            ok(j["status"] == "done" and g.cards == ["c800"] and g.buys == 1 and g.purchases == [("a@test.vn", "c800")],
               "gói 800 · ¥590, bảng nền tối: mua đúng ô 800, đúng một lần", (j["status"], j["message"], g.cards, g.buys, log[-600:]))
            for name, prices, game, cards, why in (
                    ("cửa hàng ghi ¥120 mà web khai ¥160", dict(yens, c190=(160, "¥160")), YenGame(real, sheet_price="¥160"), [], "không thấy ô"),
                    ("ô gói mất ký hiệu tiền («120» trần)", yens, YenGame(shop_screen(o_120=no_sign, o_590=None)), [], "không thấy ô"),
                    ("bảng mua ghi ¥590 cho gói ¥120", yens, YenGame(real, sheet_price="¥590"), ["c190"], "khác giá gói"),
                    ("bảng mua chỉ ghi «120» không ký hiệu", yens, YenGame(real, sheet_price="120"), ["c190"], "chưa có dòng giá"),
                    ("bảng mua ghi «$120»", yens, YenGame(real, sheet_price="$120"), ["c190"], "giá gói")):
                j, held, log = order("c190", prices, game)
                ok(held and j["status"] == "running" and game.buys == 0 and game.purchases == [] and game.cards == cards and why in log,
                   "%s → KHÔNG bấm mua (%s), đơn treo chờ quản trị như cũ" % (name, why), (j["status"], held, j["message"], game.cards, game.buys, log[-1500:]))
    finally:
        for r in rigs:
            r.runner.stop_all(force=True)
        time.sleep(0.3)
        shop.close()
        store.DATA_DIR = real_data


def main():
    if ocr.engine() != "rapid":
        # macOS (Apple Vision đọc thẳng ra «¥») / chưa cài rapidocr: phần này không chạy — chỉ kiểm mô-đun nạp được và phép kiểm hình trên ảnh thật
        print("  (bỏ qua phần đọc chữ: không có RapidOCR — %s)" % (ocr.why_unavailable() or ocr.engine_name()))
        t = tile("o-120")
        ok(yenmark.glyph(t, (25, 150, 110, 190)) is not None and yenmark.glyph(t, (73, 6, 138, 45)) is None,
           "phép kiểm hình (không cần mô hình): thấy «¥» trước «120», không thấy gì trước «190»")
        ok(yenmark.restore([{"text": "120", "raw": "120", "conf": 1.0, "box": (25, 150, 110, 190), "cboxes": None}], t)[0]["text"] == "120",
           "không có mô hình thứ hai → riêng hình KHÔNG đủ, giữ «120»")
        edge_tests()
        report_tests()
    else:
        only = [a for a in sys.argv[1:] if not a.startswith("-")]
        for name, fn in (("real", real_tests), ("sheet", sheet_tests), ("neg", negative_tests), ("edge", edge_tests), ("report", report_tests),
                         ("cost", cost_tests), ("flow", flow_tests)):
            if not only or name in only:
                fn()
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
