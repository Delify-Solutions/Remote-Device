#!/usr/bin/env python3
"""
Kiểm bộ đọc chữ (ocr.py — Apple Vision, ghép với tesseract ở eyes.py / control.py) — không cần iPhone:
  • đọc được chữ tiếng Việt trên NỀN MÀU (kiểu màn hình game) kèm toạ độ đúng; tìm ĐÚNG PHẦN chữ khớp trong một dòng dài;
  • không «sửa chính tả»: chuỗi vô nghĩa (phép thử bàn phím) được đọc nguyên văn;
  • eyes.read_text: GHÉP Vision + tesseract (đọc được thêm, không mất cái cũ); kiểu đọc «một dòng» (psm) giữ nguyên tesseract;
  • eyes.find_text / control.ocr_lines / công cụ find_text: Vision trước, không thấy thì hỏi tesseract;
  • không có Vision (IPF_OCR=tesseract, hoặc không phải macOS) thì mọi thứ chạy như trước bằng tesseract;
  • gọi từ nhiều luồng cùng lúc (mỗi máy một luồng) vẫn đúng.

    ./.venv/bin/python app/tests/test_ocr.py
"""
from __future__ import annotations
import os, subprocess, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
import cv2
import numpy as np

import ocr
import eyes

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def draw(rows, size=(900, 520), bg=(120, 20, 40)):
    """Ảnh BGR nền màu với các dòng chữ [(x, y, chữ, màu RGB)] — kiểu chữ trắng / vàng trên nền game."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", size, bg[::-1])
    d = ImageDraw.Draw(im)
    font = None
    # phông PHẢI có chữ tiếng Việt có dấu (phông mặc định của PIL không có → ảnh mẫu thiếu dấu, bộ đọc chữ bị chê oan)
    windir = os.environ.get("WINDIR", r"C:\Windows")
    for path in ("/System/Library/Fonts/Supplemental/Arial.ttf", "/System/Library/Fonts/Helvetica.ttc", "/Library/Fonts/Arial.ttf",
                 os.path.join(windir, "Fonts", "arial.ttf"), os.path.join(windir, "Fonts", "segoeui.ttf"),
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(path):
            font = ImageFont.truetype(path, 38)
            break
    font = font or ImageFont.load_default()
    boxes = []
    for x, y, t, color in rows:
        d.text((x, y), t, font=font, fill=color)
        boxes.append(d.textbbox((x, y), t, font=font))
    return cv2.cvtColor(np.array(im), cv2.COLOR_RGB2BGR), boxes


def inside(pt, box, pad=6):
    return pt is not None and box[0] - pad <= pt[0] <= box[2] + pad and box[1] - pad <= pt[1] <= box[3] + pad


def main():
    print("== 0. Có bộ đọc chữ của macOS không ==")
    if not ocr.available():
        print("  (bỏ qua: máy này không nạp được Apple Vision — %s. App sẽ dùng tesseract như trước.)" % ocr.why_unavailable())
        ok(ocr.lines(np.zeros((50, 50, 3), np.uint8)) == [] and ocr.find(np.zeros((50, 50, 3), np.uint8), "x") is None and ocr.text(None) == "",
           "không có Vision → mọi hàm trả rỗng, không ném lỗi")
        print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
        return 1 if FAIL else 0
    ok(True, "Apple Vision nạp được (không cần cài thêm gói)")

    print("== 1. Đọc chữ trên nền màu + toạ độ ==")
    img, boxes = draw([(60, 40, "Đăng nhập Konami ID", (255, 255, 255)), (60, 140, "afaf qwsx asdf", (255, 220, 0)),
                       (60, 240, "Mua thành công 1.050 Coins", (0, 255, 200)), (60, 340, "Cửa hàng", (255, 255, 255)), (520, 340, "Trang chủ", (255, 255, 255))])
    rows = ocr.lines(img)
    texts = [r["text"] for r in rows]
    # Apple Vision đọc đúng cả DẤU tiếng Việt. RapidOCR (Windows / Linux) đọc đúng chữ nhưng hay sai dấu («Däng nhap») — app tìm chữ theo
    # dạng bỏ dấu (eyes.norm_text / ocr._norm) nên vẫn khớp: ở bộ đó so theo dạng bỏ dấu, để các kiểm tra phía sau vẫn chạy được.
    exact = ocr.engine_name() == "Apple Vision"
    key = (lambda s: s) if exact else ocr._norm
    seen = [key(t) for t in texts]
    at = lambda s: seen.index(key(s)) if key(s) in seen else -1
    ok(at("Đăng nhập Konami ID") >= 0 and at("Mua thành công 1.050 Coins") >= 0,
       "đọc đúng chữ tiếng Việt có dấu trên nền màu" if exact else "đọc đúng chữ tiếng Việt trên nền màu (bộ này có thể sai dấu — so theo dạng bỏ dấu như app)", texts)
    ok("afaf qwsx asdf" in texts, "chuỗi vô nghĩa được đọc NGUYÊN VĂN (không bị «sửa chính tả» thành chữ khác)", texts)
    ok(0 <= at("Đăng nhập Konami ID") < at("afaf qwsx asdf") < at("Mua thành công 1.050 Coins")
       and 0 <= at("Cửa hàng") < at("Trang chủ"), "thứ tự đọc: trên → dưới, cùng hàng thì trái → phải", texts)
    r0 = rows[max(at("Đăng nhập Konami ID"), 0)] if rows else {}
    ok(bool(r0) and inside((r0["x"], r0["y"]), boxes[0]) and abs(r0["w"] - (boxes[0][2] - boxes[0][0])) < 40 and set(r0) == {"text", "x", "y", "w", "h", "conf"},
       "mỗi dòng có tâm (x, y) nằm đúng trên dòng chữ, kèm bề rộng / cao / độ tin", (r0, boxes[0]))
    ok(key(ocr.text(img).split("\n")[0]) == key("Đăng nhập Konami ID"), "text(): mỗi dòng một hàng theo thứ tự đọc")

    print("== 2. Tìm đúng PHẦN chữ khớp ==")
    whole = ocr.find(img, "Đăng nhập Konami ID")
    left, right = ocr.find(img, "đăng nhập"), ocr.find(img, "KONAMI ID")
    ok(inside(whole, boxes[0]) and inside(left, boxes[0]) and inside(right, boxes[0]), "tìm thấy cả câu lẫn từng phần của nó", (whole, left, right))
    ok(left[0] < whole[0] < right[0] and right[0] - left[0] > 120, "tâm trả về là của ĐÚNG phần khớp (phần đầu nằm bên trái, phần cuối nằm bên phải) — bấm trúng chữ cần bấm", (left, whole, right))
    ok(inside(ocr.find(img, "dang nhap"), boxes[0]) and inside(ocr.find(img, "MUATHANHCONG"), boxes[2]), "không phân biệt dấu, hoa thường, khoảng trắng")
    ok(inside(ocr.find(img, "trang chu"), boxes[4]) and inside(ocr.find(img, "cửa hàng"), boxes[3]) and ocr.find(img, "trang chu")[0] > ocr.find(img, "cửa hàng")[0] + 300,
       "hai nhãn trên cùng một hàng: tìm đúng từng nhãn")
    ok(ocr.find(img, "không có chữ này") is None and ocr.find(img, "") is None and ocr.find(img, "   ") is None, "không có / chuỗi rỗng → None")
    # Trang đăng nhập KONAMI (đo thật): dòng «Log In with Another KONAMI ID» nằm TRÊN nút «Login» — tìm «Login» phải ra NÚT, không ra dòng trên
    web, wb = draw([(60, 40, "Log In with Another KONAMI ID", (0, 120, 220)), (60, 140, "Password", (90, 90, 90)), (300, 240, "Login", (255, 255, 255)),
                    (60, 340, "< Back", (255, 255, 255)), (60, 430, "Login now or later", (255, 255, 255))], bg=(40, 30, 170))
    ok(inside(ocr.find(web, "Login"), wb[2]) and inside(ocr.find(web, "login"), wb[2]),
       "nhiều dòng cùng khớp: dòng mà CẢ DÒNG đúng bằng chữ cần tìm được chọn trước dòng chỉ «có chứa» nó (dù dòng kia đứng trước)", (ocr.find(web, "Login"), wb[2]))
    ok(inside(ocr.find(web, "Log In with"), wb[0]) and inside(ocr.find(web, "another konami"), wb[0]) and inside(ocr.find(web, "login now"), wb[4]),
       "…chữ dài hơn thì vẫn tìm đúng dòng chứa nó; không dòng nào khớp nguyên dòng → lấy dòng đầu theo thứ tự đọc")
    ok(inside(ocr.find(web, "Back"), wb[3]), "dấu câu / ký hiệu quanh chữ («< Back») không cản việc khớp nguyên dòng", ocr.find(web, "Back"))
    ok(ocr.whole_line("login", "login") and ocr.whole_line("<back", "back") and ocr.whole_line("login»", "log in".replace(" ", ""))
       and not ocr.whole_line("loginwithanotherkonamiid", "login") and not ocr.whole_line("abc", "") and not ocr.whole_line("...", "..."),
       "whole_line: bằng nhau sau khi bỏ ký hiệu; chuỗi chỉ toàn ký hiệu / rỗng thì không tính")
    ok(ocr.lines(np.zeros((3, 3, 3), np.uint8)) == [] and ocr.lines(None) == [] and ocr.find(None, "x") is None, "ảnh rỗng / quá nhỏ → rỗng, không ném lỗi")
    blank = np.full((200, 300, 3), 90, np.uint8)
    ok(ocr.lines(blank) == [] and ocr.text(blank) == "", "ảnh không có chữ → không bịa ra chữ")

    print("== 3. Nhiều luồng cùng lúc (mỗi máy một luồng) ==")
    got, errs = [], []

    def work():
        try:
            got.append((len(ocr.lines(img)), ocr.find(img, "cửa hàng")))
        except Exception as e:
            errs.append(e)
    ths = [threading.Thread(target=work) for _ in range(6)]
    [t.start() for t in ths]; [t.join(60) for t in ths]
    ok(not errs and len(got) == 6 and len(set(got)) == 1, "6 luồng đọc cùng một ảnh → cùng một kết quả, không lỗi", (got, errs))

    print("== 3b. Ảnh chụp bị XOAY (chữ nằm dọc) → đọc trên bản xoay thẳng, toạ độ trả về theo ảnh GỐC ==")
    # đo thật: trang đăng nhập web mở từ game đang ngang trả về khung DỌC với nội dung nằm nghiêng → Vision đọc sót «Tiếp tục»
    flat, fb = draw([(60, 40, "eFootball muốn sử dụng konami.net", (255, 255, 255)), (60, 140, "Tiếp tục", (255, 255, 255)), (420, 140, "Hủy", (255, 255, 255)),
                     (60, 240, "KONAMI ID / E-mail address", (255, 255, 255))], size=(900, 360))
    for code, name in ((cv2.ROTATE_90_CLOCKWISE, "thuận"), (cv2.ROTATE_90_COUNTERCLOCKWISE, "ngược")):
        side = cv2.rotate(flat, code)
        H0, W0 = flat.shape[:2]

        def rot_pt(x, y):                       # điểm trên ảnh phẳng → điểm trên ảnh xoay
            return (H0 - 1 - y, x) if code == cv2.ROTATE_90_CLOCKWISE else (y, W0 - 1 - x)

        def rot_box(b):
            p1, p2 = rot_pt(b[0], b[1]), rot_pt(b[2], b[3])
            return (min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1]))
        hit = ocr.find(side, "Tiếp tục")
        side_texts = [r["text"] for r in ocr.lines(side)]
        side_keys = [key(t) for t in side_texts]          # RapidOCR sai dấu («Tiép tuc») → so theo dạng bỏ dấu như app (xem mục 1)
        ok(inside(hit, rot_box(fb[1]), pad=10) and key("Tiếp tục") in side_keys and key("KONAMI ID / E-mail address") in side_keys and inside(ocr.find(side, "Hủy"), rot_box(fb[2]), pad=10),
           "ảnh xoay %s 90°: đọc được đủ chữ, và vị trí «Tiếp tục» / «Hủy» là vị trí TRÊN ẢNH XOAY (chỗ con trỏ sẽ bấm)" % name, (hit, rot_box(fb[1]), side_texts))
        order = [next((i for i, t in enumerate(side_keys) if key(want) in t), -1) for want in ("eFootball", "Tiếp tục", "KONAMI ID")]
        ok(-1 not in order and order == sorted(order),
           "ảnh xoay %s 90°: các dòng giữ THỨ TỰ ĐỌC của giao diện (trên → dưới), không bị xếp lại theo cột của ảnh gốc" % name, (order, side_texts))
    ok(not ocr._sideways([{"text": "abc", "box": (0, 0, 10, 40)}]) and ocr._sideways([{"text": "abcd", "box": (0, 0, 10, 40)}, {"text": "efgh", "box": (20, 0, 30, 50)}, {"text": "ij", "box": (0, 0, 50, 5)}])
       and not ocr._sideways([{"text": "abcd", "box": (0, 0, 100, 20)}, {"text": "efgh", "box": (0, 0, 10, 40)}]),
       "chỉ coi là «chữ nằm dọc» khi PHẦN LỚN các dòng đủ dài có hộp cao hơn rộng (một dòng dọc lẻ — chữ trang trí — không làm xoay cả ảnh)")
    ok(ocr._unrotate_box((10, 20, 30, 60), "cw", 100, 200) == (20, 169, 61, 190) and ocr._unrotate_box((10, 20, 30, 60), "ccw", 100, 200) == (39, 10, 80, 31),
       "đổi hộp từ ảnh xoay về ảnh gốc (cả hai chiều)")

    ok(eyes.norm_text("ОK") == "ok" and eyes.norm_text("Еріс") == "epic" and ocr._norm("ВАСК") == "back" and eyes.text_has(eyes.norm_text("Nút ОK"), "OK")
       and eyes.norm_text("Đăng nhập") == "dang nhap" and eyes.norm_text("Эра") == "эpa",
       "chữ Kirin / Hy Lạp trông y hệt chữ Latin được đổi về Latin khi so (Vision từng đọc «OK» thành «ОK»); chữ Kirin không giống Latin giữ nguyên")

    print("== 3c. Ảnh THẲNG: Eyes.screenshot() luôn trả ảnh cùng chiều với giao diện ==")
    # đo thật (máy 01): sau khi mở trang đăng nhập web từ game ngang, ảnh chụp ra khung DỌC với nội dung nằm nghiêng
    ui, _ = draw([(60, 40, "eFootball muốn sử dụng konami.net", (255, 255, 255)), (60, 140, "Tiếp tục", (255, 255, 255)),
                  (420, 140, "Hủy", (255, 255, 255)), (60, 240, "KONAMI ID / E-mail address", (255, 255, 255))], size=(900, 360))
    blank = np.full_like(ui, 200)
    portrait_ui, _ = draw([(40, 60, "Cài đặt chung", (255, 255, 255)), (40, 160, "Giới thiệu máy", (255, 255, 255)),
                           (40, 260, "Cập nhật phần mềm", (255, 255, 255))], size=(360, 900))
    calls = []
    real_turn = ocr.upright_turn

    flags = []                                        # tham số portrait_ui mà Eyes.upright truyền cho mỗi lần đoán bằng chữ

    def counted(img, **kw):
        calls.append(img.shape)
        flags.append(kw.get("portrait_ui", False))
        return real_turn(img, **kw)

    class Cam(eyes.Eyes):                             # «máy» trả ảnh chụp theo danh sách đặt sẵn
        def __init__(self, udid):
            super().__init__(udid)
            self.feed = []

        def grab(self):
            return self.feed.pop(0) if len(self.feed) > 1 else self.feed[0]

        orient = None                                 # hướng giao diện máy báo; None = không hỏi được (như máy / thư viện cũ)
        asked = 0

        def device_orientation(self):
            self.asked += 1
            if self.orient is None:
                raise RuntimeError("không hỏi được")
            return self.orient
    real_gap = eyes.Eyes.TURN_GAP
    ocr.upright_turn = counted
    try:
        for k, name in ((1, "thuận"), (3, "ngược")):
            eyes.Eyes._turns.clear()
            cam = Cam("may-xoay-%d" % k)
            cam.feed = [eyes.Eyes.rotate(ui, k)]          # khung dọc, nội dung xoay `k` lần 90° theo chiều kim đồng hồ
            got = cam.screenshot()
            ok(got.shape == ui.shape and np.array_equal(got, ui) and cam.turn() == (4 - k) % 4,
               "ảnh chụp xoay %s 90° → trả đúng ảnh THẲNG như giao diện (toạ độ / vùng ảnh / hướng lướt ghi trên ảnh thẳng dùng được)" % name, (got.shape, cam.turn()))
        calls.clear()
        for _ in range(4):
            cam.screenshot()
        ok(calls == [] and cam.turn() == 1, "đã biết cách quay, màn hình không đổi → KHÔNG đọc chữ lại (mỗi ảnh chỉ tốn một lần quay ảnh)", calls)
        eyes.Eyes.TURN_GAP = 0
        cam.feed = [eyes.Eyes.rotate(blank, 3)]
        g2 = cam.screenshot()
        ok(cam.turn() == 1 and g2.shape == ui.shape and eyes.Eyes._turns[cam.udid]["sure"] is False,
           "màn hình đổi sang trang KHÔNG có chữ (đang tải) → giữ cách quay cũ, đánh dấu «chưa chắc» để xét lại sau", (cam.turn(), g2.shape))
        cam.feed = [portrait_ui]                          # cùng cỡ khung dọc, nhưng giờ là giao diện DỌC thật (về màn hình chính)
        with cam.steady():
            g3 = cam.screenshot()
        ok(g3.shape[:2] == (360, 900) and cam.turn() == 1,
           "đang đưa con trỏ (steady) → KHÔNG xét lại cách quay giữa chừng, dù màn hình đã đổi", g3.shape)
        g4 = cam.screenshot()
        ok(cam.turn() == 0 and np.array_equal(g4, portrait_ui), "hết steady → xét lại: giao diện dọc thật → không quay nữa", (cam.turn(), g4.shape))
        cam.feed = [ui]                                   # cỡ ảnh chụp đổi (khung ngang bình thường trở lại)
        g5 = cam.screenshot()
        ok(cam.turn() == 0 and np.array_equal(g5, ui), "cỡ ảnh chụp đổi → xét lại ngay; ảnh ngang đã thẳng → không quay", cam.turn())
        eyes.Eyes._turns.clear()
        cam.feed = [eyes.Eyes.rotate(ui, 2)]
        ok(np.array_equal(cam.screenshot(), ui) and cam.turn() == 2, "ảnh lộn ngược (chữ đọc được nhưng ký tự đầu nằm bên phải ký tự cuối) → quay 180°", cam.turn())
        eyes.Eyes._turns.clear()
        cam.feed = [eyes.Eyes.rotate(blank, 1)]
        ok(cam.screenshot().shape == blank.shape[:2][::-1] + (3,) and cam.turn() == 0, "máy mới, màn hình chưa có chữ → không quay (chưa biết thì không đoán)", cam.turn())
        words, _ = draw([(80, 60, "Cancel", (255, 255, 255)), (520, 60, "Open", (255, 255, 255)), (80, 220, "Settings", (255, 255, 255)),
                         (520, 220, "Download", (255, 255, 255))], size=(900, 360))
        for k in (1, 3):
            t = real_turn(eyes.Eyes.rotate(words, k))
            eyes.Eyes._turns.clear()
            cam.feed = [eyes.Eyes.rotate(words, k)]
            gw = cam.screenshot()
            ok(t in (None, (4 - k) % 4) and (cam.turn() in (0, (4 - k) % 4)) and not (cam.turn() == (6 - k) % 4),
               "màn hình chỉ có chữ MỘT từ, xoay %d lần: không đo được chiều → không đoán (không bao giờ ra ảnh lộn ngược 180°)" % k, (t, cam.turn()))
        ok(eyes.Eyes._turns[cam.udid]["sure"] is (real_turn(eyes.Eyes.rotate(words, 3)) is not None),
           "…và «chưa chắc» khi không đo được → lần sau xét lại")
        eyes.Eyes._turns.clear()
        cam.feed = [eyes.Eyes.rotate(ui, 1)]
        cam.screenshot()
        calls.clear()
        other, _ = draw([(60, 60, "Purchase Successful today", (255, 255, 255)), (60, 200, "eFootball Coins were added", (255, 255, 255))], size=(900, 360), bg=(30, 110, 60))
        cam.feed = [eyes.Eyes.rotate(other, 1)]
        cam.screenshot()
        ok(len(calls) == 1 and cam.turn() == 3, "đã chắc mà màn hình ĐỔI nhiều → xét lại (một lần)", (calls, cam.turn()))
        calls.clear()
        cam.screenshot()
        ok(calls == [], "màn hình đứng yên → không xét lại", calls)
        eyes.Eyes._turns[cam.udid]["t"] -= eyes.Eyes.TURN_AGE + 1
        cam.screenshot()
        ok(len(calls) == 1, "đứng yên nhưng đã quá %ds → xét lại cho chắc" % eyes.Eyes.TURN_AGE, calls)

        def racing(img, **kw):                              # luồng KHÁC của cùng máy bắt đầu đưa con trỏ ngay trong lúc ta đang xét
            eyes.Eyes._steady[cam.udid] = eyes.Eyes._steady.get(cam.udid, 0) + 1
            return 2
        ocr.upright_turn = racing
        eyes.Eyes._turns[cam.udid]["t"] -= eyes.Eyes.TURN_AGE + 1
        try:
            gr = cam.screenshot()
        finally:
            eyes.Eyes._steady[cam.udid] -= 1
            ocr.upright_turn = counted
        ok(cam.turn() == 3 and np.array_equal(gr, other), "kết quả xét lại tới SAU khi luồng khác đã bắt đầu đưa con trỏ → không đổi cách quay giữa chừng của nó", cam.turn())
        # --- hỏi hướng xoay của iPhone: cặp (khung ảnh, hướng giao diện) đã đoán CHẮC thì khỏi đọc chữ lại ---
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear(); eyes.Eyes._orient_off.clear()
        cam = Cam("may-hoi-huong"); cam.orient = 3
        cam.feed = [eyes.Eyes.rotate(ui, 1)]
        calls.clear(); g = cam.screenshot()
        ok(len(calls) == 1 and cam.turn() == 3 and np.array_equal(g, ui), "cặp mới (khung dọc + máy báo ngang) → đoán bằng chữ một lần như trước", (calls, cam.turn()))
        calls.clear()
        cam.feed = [eyes.Eyes.rotate(other, 1)]           # màn hình đổi hẳn, cùng khung, máy vẫn báo cùng hướng
        g = cam.screenshot()
        ok(calls == [] and cam.turn() == 3 and np.array_equal(g, other), "màn hình đổi nhiều nhưng máy vẫn cùng hướng, cùng khung → KHÔNG đọc chữ, dùng cách quay đã biết", calls)
        eyes.Eyes._turns[cam.udid]["t"] -= eyes.Eyes.TURN_AGE + 1
        cam.screenshot()
        ok(calls == [], "…kể cả lúc tới hạn xét lại định kỳ", calls)
        cam.orient = 1; cam.feed = [portrait_ui]
        g = cam.screenshot()
        ok(len(calls) == 1 and cam.turn() == 0 and np.array_equal(g, portrait_ui), "máy báo đổi hướng (về dọc) → đọc chữ xét lại, ra đúng ảnh thẳng", (calls, cam.turn()))
        calls.clear(); cam.orient = 3; cam.feed = [eyes.Eyes.rotate(blank, 1)]
        g = cam.screenshot()
        ok(calls == [] and cam.turn() == 3, "quay lại cặp đã biết, màn hình chưa có chữ (đang tải) → vẫn quay đúng ngay, không phải đoán", (calls, cam.turn()))
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear()
        cam.feed = [eyes.Eyes.rotate(blank, 1)]
        cam.screenshot()
        ok(eyes.Eyes._pairs.get(cam.udid, {}) == {}, "đoán bằng chữ CHƯA chắc (màn hình trống) → không ghi nhớ cặp", eyes.Eyes._pairs)
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear(); eyes.Eyes._orient_off.clear()
        cam.orient = None; cam.asked = 0; calls.clear(); flags.clear()
        cam.feed = [eyes.Eyes.rotate(ui, 1)]
        cam.screenshot()
        cam.feed = [eyes.Eyes.rotate(other, 1)]
        cam.screenshot()
        ok(cam.turn() == 3 and len(calls) == 2 and cam.asked == 2,
           "không hỏi được hướng xoay (thử lại ngay một lần) → đoán bằng chữ y như trước; không hỏi lại máy liên tục (chờ %ds)" % eyes.Eyes.ORIENT_RETRY, (calls, cam.asked))
        ok(flags == [False, False], "không hỏi được hướng xoay → KHÔNG dùng đường tắt «máy báo dọc» (đoán đủ như cũ)", flags)
        # máy BÁO đổi hướng ngay sau lần xét trước (chưa hết TURN_GAP), CÙNG cỡ khung → xét lại NGAY (đo thật: mở game ngang từ màn hình
        # chính, khung dọc nội dung nghiêng bị dùng cách quay cũ ~2 s → bấm toạ độ ngang «ngoài màn hình»)
        tall, _ = draw([(40, 60, "Cài đặt chung", (255, 255, 255)), (40, 160, "Giới thiệu máy", (255, 255, 255)),
                        (40, 260, "Cập nhật phần mềm", (255, 255, 255))], size=(ui.shape[0], ui.shape[1]))
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear(); eyes.Eyes._orient_off.clear()
        eyes.Eyes.TURN_GAP = 30.0                         # (đoạn trên đặt 0) — ở đây phải CHƯA hết TURN_GAP
        cam.orient = 1; calls.clear()
        cam.feed = [tall]; cam.screenshot()
        k_home = cam.turn()
        cam.orient = 3; cam.feed = [eyes.Eyes.rotate(ui, 1)]
        g = cam.screenshot()
        ok(k_home == 0 and cam.turn() == 3 and np.array_equal(g, ui) and len(calls) == 2,
           "máy báo đổi hướng (dọc → ngang) ngay sau lần xét, cùng cỡ khung → xét lại NGAY, ra ảnh thẳng (không chờ %ss)" % eyes.Eyes.TURN_GAP, (k_home, cam.turn(), calls))
        calls.clear(); cam.feed = [eyes.Eyes.rotate(other, 1)]; cam.screenshot()
        ok(calls == [], "máy vẫn báo cùng hướng, chưa hết TURN_GAP → không xét lại (không tốn thêm lần đọc chữ)", calls)
        eyes.Eyes.TURN_GAP = 0
        # màn DỌC: không nhớ theo cặp (màn hình chính và «khung dọc nội dung nghiêng» có thể cùng cặp mà cần cách quay khác)
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear(); eyes.Eyes._orient_off.clear()
        cam.orient = 1; calls.clear(); flags.clear()
        cam.feed = [portrait_ui]; cam.screenshot()
        eyes.Eyes._turns[cam.udid]["t"] -= eyes.Eyes.TURN_AGE + 1           # tới hạn xét lại
        cam.feed = [eyes.Eyes.rotate(ui, 1)]; cam.screenshot()
        ok(len(calls) == 2 and cam.turn() == 3 and eyes.Eyes._pairs.get(cam.udid, {}) == {},
           "máy báo DỌC → không dùng / không ghi nhớ cặp, đọc chữ như trước (nội dung nghiêng vẫn được quay đúng)", (calls, cam.turn()))
        ok(flags == [True, True], "máy báo dọc-thẳng + khung dọc + chưa quay → bật đường tắt; nội dung nghiêng vẫn ra đúng cách quay (3)", flags)
        flags.clear(); calls.clear()
        eyes.Eyes._turns[cam.udid]["t"] -= eyes.Eyes.TURN_AGE + 1           # đang quay 3 (k0 ≠ 0) → không đường tắt
        cam.feed = [eyes.Eyes.rotate(ui, 1)]; cam.screenshot()
        ok(flags == [False], "đang dùng một cách quay (k0 ≠ 0) → KHÔNG dùng đường tắt", flags)
        # máy báo NGANG + khung ảnh NGANG → ảnh đã xoay theo giao diện = thẳng: KHÔNG đọc chữ (đọc chữ trên màn game ngang đã sai thật:
        # màn tiêu đề eFootball ra quay 1 lần, màn chọn ngôn ngữ ra lộn ngược)
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear()
        cam.orient = 3; calls.clear(); flags.clear()
        cam.feed = [ui]; g = cam.screenshot()
        ok(calls == [] and cam.turn() == 0 and np.array_equal(g, ui), "máy báo ngang + khung ngang → thẳng luôn, không đọc chữ", (calls, cam.turn()))

        def wrong(img, **kw):                             # bộ đọc chữ đoán SAI (như màn tiêu đề eFootball «2027»: ra 1)
            calls.append(img.shape)
            return 1
        ocr.upright_turn = wrong
        try:
            eyes.Eyes._turns.clear(); calls.clear()
            cam.orient = 4; cam.feed = [eyes.Eyes.rotate(other, 0)]; g = cam.screenshot()
        finally:
            ocr.upright_turn = counted
        ok(calls == [] and cam.turn() == 0 and g.shape == other.shape, "…kể cả khi bộ đọc chữ sẽ đoán sai (không hỏi nó) — hướng 4 cũng vậy", (calls, cam.turn()))
        eyes.Eyes._turns.clear(); calls.clear()
        cam.careful = True                                # giai đoạn MUA (stepexec.careful_ocr)
        try:
            cam.orient = 3; cam.feed = [ui]; g = cam.screenshot()
        finally:
            cam.careful = False
        ok(len(calls) == 1 and cam.turn() == 0 and np.array_equal(g, ui), "…nhưng đang MUA → vẫn đoán bằng chữ như cũ (còn lớp kiểm nếu giả định sai)", (calls, cam.turn()))
        # kiểm lại định kỳ: đoán chắc mà khác điều đã nhớ → bỏ cặp, luôn đọc chữ (cặp «khung dọc + máy báo ngang» — vẫn phải đoán bằng chữ)
        side = eyes.Eyes.rotate(ui, 1)
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear()
        cam.orient = 3; calls.clear(); flags.clear()
        cam.feed = [side]; cam.screenshot()
        ok(eyes.Eyes._pairs[cam.udid][(side.shape, 3)]["k"] == 3, "đoán chắc → nhớ cặp", eyes.Eyes._pairs)
        ok(flags == [False], "máy báo NGANG → không dùng đường tắt «máy báo dọc»", flags)
        eyes.Eyes._pairs[cam.udid][(side.shape, 3)]["k"] = 1                  # giả sử lần ghi trước sai
        eyes.Eyes._pairs[cam.udid][(side.shape, 3)]["t"] -= eyes.Eyes.PAIR_RECHECK + 1
        eyes.Eyes._turns[cam.udid]["t"] -= eyes.Eyes.TURN_AGE + 1
        calls.clear(); g = cam.screenshot()
        ok(len(calls) == 1 and cam.turn() == 3 and np.array_equal(g, ui) and eyes.Eyes._pairs[cam.udid][(side.shape, 3)] == eyes.Eyes.AMBIGUOUS,
           "tới hạn kiểm lại cặp đã nhớ: đọc chữ ra khác → dùng kết quả đọc chữ, đánh dấu cặp không đáng tin", (calls, cam.turn()))
        cam.feed = [eyes.Eyes.rotate(other, 1)]; calls.clear(); cam.screenshot()
        ok(len(calls) == 1, "…cặp không đáng tin → từ đó luôn đọc chữ như trước", calls)
        # hướng máy đổi ngay trong lúc đọc chữ → không ghi
        eyes.Eyes._turns.clear(); eyes.Eyes._pairs.clear()
        flip = iter([3, 4])

        class Flip(Cam):
            def device_orientation(self):
                return next(flip, 4)
        fc = Flip("may-dang-xoay"); fc.feed = [side]; fc.screenshot()
        ok(eyes.Eyes._pairs.get(fc.udid, {}) == {}, "máy báo hướng khác nhau trước / sau lần đọc chữ (đang xoay) → không ghi nhớ", eyes.Eyes._pairs)
        eyes.Eyes._pairs.clear(); eyes.Eyes._orient_off.clear()
        eyes.Eyes.UPRIGHT = False
        eyes.Eyes._turns.clear()
        cam.feed = [eyes.Eyes.rotate(ui, 1)]
        ok(cam.screenshot().shape[:2] == (900, 360), "tắt UPRIGHT → trả nguyên ảnh chụp")
    finally:
        eyes.Eyes.UPRIGHT = True
        eyes.Eyes.TURN_GAP = real_gap
        ocr.upright_turn = real_turn
        eyes.Eyes._turns.clear()

    print("== 4. eyes.read_text / find_text: ghép với tesseract ==")
    e = eyes.Eyes("khong-dung-toi")
    real_tess = eyes.pytesseract

    class Tess:                                   # tesseract giả: ghi lại lần gọi, trả chữ cố định
        class Output:
            DICT = "dict"

        def __init__(self): self.calls = []

        def image_to_string(self, gray, lang=None, config=""):
            self.calls.append(("string", config))
            return "CHU CUA TESSERACT"

        def image_to_data(self, gray, lang=None, output_type=None):
            self.calls.append(("data", ""))
            return {"text": ["Chỉ", "tesseract", "thấy"], "block_num": [1, 1, 1], "par_num": [1, 1, 1], "line_num": [1, 1, 1],
                    "left": [100, 200, 420], "top": [600, 600, 600], "width": [80, 200, 100], "height": [40, 40, 40], "conf": [90, 90, 90]}
    try:
        fake = Tess()
        eyes.pytesseract = fake
        t = e.read_text(img)
        ok(key("Mua thành công 1.050 Coins") in key(t) and "CHU CUA TESSERACT" in t and fake.calls == [("string", "")],
           "đọc cả màn hình: có chữ của Vision VÀ của tesseract (cái gì trước đây đọc được thì vẫn đọc được)", t)
        fake.calls.clear()
        real_text = ocr.text
        ocr.text = lambda im: (_ for _ in ()).throw(AssertionError("không được gọi Vision cho kiểu đọc một dòng"))
        try:
            one = e.read_text(img, region=(40, 130, 600, 200), scale=3, lang="eng", psm=7)
        finally:
            ocr.text = real_text
        ok(one == "CHU CUA TESSERACT" and fake.calls == [("string", "--psm 7")], "kiểu đọc MỘT DÒNG (psm — phép thử bàn phím) vẫn chỉ dùng tesseract như trước", (one, fake.calls))
        fake.calls.clear()
        hit = e.find_text("cửa hàng", img)
        ok(inside(hit, boxes[3]) and fake.calls == [], "tìm chữ: Vision thấy thì dùng luôn (không cần tesseract)", (hit, fake.calls))
        hit2 = e.find_text("tesseract thấy", img)
        ok(hit2 == (int((200 + 520) / 2 / 2), int((600 + 640) / 2 / 2)) and fake.calls == [("data", "")], "Vision không thấy → hỏi tesseract (toạ độ như trước)", (hit2, fake.calls))
        ok(e.find_text("hoàn toàn không có", img) is None, "cả hai không thấy → None")

        class Tess2(Tess):                        # tesseract thấy hai dòng: «Chi tesseract thay them» (trên) và «tesseract thay» (dưới)
            def image_to_data(self, gray, lang=None, output_type=None):
                return {"text": ["Chi", "tesseract", "thay", "them", "tesseract", "thay"], "block_num": [1] * 6, "par_num": [1] * 6, "line_num": [1, 1, 1, 1, 2, 2],
                        "left": [100, 200, 420, 540, 300, 520], "top": [600] * 4 + [800] * 2, "width": [80, 200, 100, 100, 200, 100], "height": [40] * 6, "conf": [90] * 6}
        eyes.pytesseract = Tess2()
        ok(e.find_text("tesseract thay", img) == (int((300 + 620) / 2 / 2), int((800 + 840) / 2 / 2)) and e.find_text("thay them", img) == (int((420 + 640) / 2 / 2), int((600 + 640) / 2 / 2)),
           "đường tesseract cũng vậy: dòng khớp NGUYÊN DÒNG được chọn trước dòng chỉ chứa chữ đó", e.find_text("tesseract thay", img))
        eyes.pytesseract = fake
        real_find, real_txt = ocr.find, ocr.text
        ocr.find = ocr.text = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Vision hỏng giữa chừng"))
        try:
            ok(e.read_text(img) == "CHU CUA TESSERACT" and e.find_text("tesseract thấy", img) is not None, "Vision ném lỗi giữa chừng → vẫn đọc / tìm bằng tesseract, không ném lỗi ra ngoài")
        finally:
            ocr.find, ocr.text = real_find, real_txt
        eyes.pytesseract = None
        real_txt2 = ocr.text
        ocr.text = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Vision hỏng"))
        try:
            e.read_text(img); raised_v = False
        except RuntimeError as err:
            raised_v = "Vision" in str(err) and "tesseract" in str(err)
        finally:
            ocr.text = real_txt2
        ok(raised_v, "Vision báo lỗi giữa chừng mà máy không cài tesseract → BÁO LỖI (không lặng lẽ trả «màn hình trống» — trống thì mọi luật nhận diện đều sai)")
        real_find2 = ocr.find
        ocr.find = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("Vision hỏng"))
        try:
            e.find_text("cửa hàng", img); raised_f = False
        except RuntimeError as err:
            raised_f = "Vision" in str(err)
        finally:
            ocr.find = real_find2
        ok(raised_f, "…tìm chữ cũng vậy: BÁO LỖI chứ không trả «không thấy chữ» (sai lý do)")
        ok(key("Cửa hàng") in key(e.read_text(img)) and inside(e.find_text("trang chủ", img), boxes[4]) and e.find_text("không có", img) is None,
           "máy không cài tesseract nhưng có Vision → vẫn đọc và tìm được (không báo «thiếu pytesseract»)")
        try:
            e.read_text(img, psm=7); raised = False
        except RuntimeError:
            raised = True
        ok(raised, "…riêng kiểu đọc một dòng (psm) thì vẫn cần tesseract → báo rõ khi thiếu")
    finally:
        eyes.pytesseract = real_tess

    print("== 5. control.ocr_lines + công cụ find_text ==")
    import control
    real_ct = control.pytesseract
    try:
        fake = Tess()
        control.pytesseract = fake
        rows_a = control.ocr_lines(img)
        ok([r["text"] for r in rows_a] == texts and set(rows_a[0]) == {"text", "x", "y", "w", "h"} and fake.calls == [], "ocr_lines (tự chọn): dùng Vision, cùng dạng dữ liệu như trước", rows_a[:2])
        rows_t = control.ocr_lines(img, engine="tesseract")
        ok([r["text"] for r in rows_t] == ["Chỉ tesseract thấy"] and fake.calls == [("data", "")], "ocr_lines(engine=tesseract): chỉ tesseract", rows_t)
        fake.calls.clear()
        ok([r["text"] for r in control.ocr_lines(blank)] == ["Chỉ tesseract thấy"] and fake.calls == [("data", "")], "Vision không đọc ra dòng nào → tự hỏi tesseract")

        class Host:
            pass
        c = control.Control(Host())
        c._eyes = lambda device=None: ("May-1", type("E", (), {"screenshot": staticmethod(lambda: img)})())
        r1 = c.find_text("Trang chủ")
        ok(r1.data["matches"] and inside((r1.data["matches"][0]["x"], r1.data["matches"][0]["y"]), boxes[4]), "công cụ find_text: thấy chữ trên nền màu", r1.data)
        r2 = c.find_text("tesseract thấy")
        ok([m["text"] for m in r2.data["matches"]] == ["Chỉ tesseract thấy"], "công cụ find_text: Vision không thấy → tìm thêm bằng tesseract", r2.data)
        ok(c.find_text("khong co dau").data["matches"] == [], "công cụ find_text: không thấy → danh sách rỗng")
        control.pytesseract = None
        ok([r["text"] for r in control.ocr_lines(img)] == texts and control.ocr_lines(blank) == [], "không cài tesseract nhưng có Vision → ocr_lines vẫn chạy (ảnh không chữ thì rỗng, không báo lỗi)")
    finally:
        control.pytesseract = real_ct

    print("== 7. RapidOCR — bộ đọc chữ trên Windows / Linux (chạy được cả trên Mac để đo) ==")
    try:
        import rapidocr  # noqa: F401
        have_rapid = True
    except Exception:
        have_rapid = False
    if not have_rapid:
        print("  (BỎ QUA: máy này chưa cài rapidocr)")
    else:
        saved, env0 = dict(ocr._state), os.environ.get("IPF_OCR")
        os.environ["IPF_OCR"] = "rapid"
        ocr._state.update(tried=False, ok=False, engine="", error="")
        try:
            ok(ocr.available() and ocr.engine() == "rapid" and ocr.engine_name() == "RapidOCR", "IPF_OCR=rapid → dùng RapidOCR", ocr.why_unavailable())
            pg, pb = draw([(60, 60, "Log In with Another KONAMI ID", (90, 160, 255)), (60, 200, "KONAMI ID / E-mail address", (255, 255, 255)),
                           (60, 330, "Login", (255, 255, 255)), (500, 330, "Tiếp tục", (255, 255, 255)), (760, 330, "Hủy", (255, 255, 255))], size=(900, 420))
            ok(inside(ocr.find(pg, "Login"), pb[2]) and inside(ocr.find(pg, "Tiếp tục"), pb[3]) and inside(ocr.find(pg, "Hủy"), pb[4], pad=12),
               "tìm chữ: «Login» chọn dòng khớp NGUYÊN DÒNG (không nhầm sang «Log In with Another…»); chữ tiếng Việt khớp dù đọc ra không dấu",
               (ocr.find(pg, "Login"), ocr.find(pg, "Tiếp tục"), ocr.find(pg, "Hủy"), [r["text"] for r in ocr.lines(pg)]))
            part = ocr.find(pg, "KONAMI ID / E-mail")
            ok(part is not None and pb[1][0] - 6 <= part[0] < (pb[1][0] + pb[1][2]) / 2 + 40, "hộp của RIÊNG phần chữ khớp trong một dòng dài (từ hộp từng ký tự)", (part, pb[1]))
            rows = ocr._raw_cached(pg)
            ok(any(r.get("cboxes") for r in rows) and all(r.get("cand") is None for r in rows), "mỗi dòng có hộp từng ký tự; không lẫn kiểu dòng của Vision")
            for code, name in ((cv2.ROTATE_90_CLOCKWISE, "thuận"), (cv2.ROTATE_90_COUNTERCLOCKWISE, "ngược")):
                side = cv2.rotate(pg, code)
                H0, W0 = pg.shape[:2]
                rp = (lambda x, y: (H0 - 1 - y, x)) if code == cv2.ROTATE_90_CLOCKWISE else (lambda x, y: (y, W0 - 1 - x))
                b = pb[3]
                p1, p2 = rp(b[0], b[1]), rp(b[2], b[3])
                rb = (min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1]))
                ok(inside(ocr.find(side, "Tiếp tục"), rb, pad=12), "ảnh xoay %s 90°: vẫn tìm được «Tiếp tục», toạ độ theo ảnh xoay" % name, (ocr.find(side, "Tiếp tục"), rb))
            # Ảnh NGANG có MỘT VÙNG chữ dọc (đo thật trên Windows: game ngang, hộp hệ thống «… "konami.net" để đăng nhập / Tiếp tục / Hủy» hiện
            # xoay dọc trong ảnh chụp) → vẫn tìm được chữ trong hộp, toạ độ theo ảnh chụp; chữ ngang của nền vẫn còn.
            bg, bgb = draw([(40, 60, "Data Transfer", (255, 255, 255)), (40, 160, "Transfer data linked to KONAMI ID", (255, 255, 255)),
                            (40, 640, "Back", (255, 255, 255))], size=(1334, 750))
            dlg, db = draw([(30, 40, '"konami.net" để đăng nhập', (20, 20, 20)), (30, 200, "Hủy", (40, 90, 230)), (330, 200, "Tiếp tục", (40, 90, 230))],
                           size=(520, 280), bg=(225, 225, 225))
            for code, name in ((cv2.ROTATE_90_COUNTERCLOCKWISE, "ngược"), (cv2.ROTATE_90_CLOCKWISE, "thuận")):
                mixed = bg.copy()
                side = cv2.rotate(dlg, code)
                X0, Y0 = 700, 100
                mixed[Y0:Y0 + side.shape[0], X0:X0 + side.shape[1]] = side
                h0, w0 = dlg.shape[:2]
                rp = (lambda x, y: (h0 - 1 - y, x)) if code == cv2.ROTATE_90_CLOCKWISE else (lambda x, y: (y, w0 - 1 - x))
                b = db[2]
                p1, p2 = rp(b[0], b[1]), rp(b[2], b[3])
                rb = (X0 + min(p1[0], p2[0]), Y0 + min(p1[1], p2[1]), X0 + max(p1[0], p2[0]), Y0 + max(p1[1], p2[1]))
                txt = ocr._norm(" ".join(r["text"] for r in ocr.lines(mixed)))
                ok(inside(ocr.find(mixed, "Tiếp tục"), rb, pad=12) and "dang nhap" in txt and "data transfer" in txt and "back" in txt,
                   "ảnh ngang có hộp thoại xoay %s 90°: đọc được chữ trong hộp, «Tiếp tục» đúng chỗ trên ảnh chụp, chữ ngang của nền vẫn còn" % name,
                   (ocr.find(mixed, "Tiếp tục"), rb, txt))
            ok(ocr._observe_once(pg) is ocr._raw_cached(pg), "ảnh không có chữ dọc → không đọc thêm bản xoay nào (giữ nguyên lần đọc thẳng)")
            # Ghép dòng của bản xoay (bộ đọc giả, không phụ thuộc RapidOCR đọc tốt hay dở): dòng dọc NGOÀI vùng đọc lại (chữ số lẻ «1») vẫn giữ;
            # dòng không có hộp từng ký tự thì hộp của phần chữ vẫn nằm trong ảnh, trong hộp của dòng (không đổi toạ độ hai lần).
            H0, W0 = 750, 1334
            fake = np.zeros((H0, W0, 3), np.uint8)
            dlg_box, one_box = (760, 160, 820, 320), (1200, 600, 1215, 640)
            rb = (H0 - 1 - dlg_box[3], dlg_box[0], H0 - 1 - dlg_box[1], dlg_box[2])        # hộp trên ảnh xoay thuận (gốc (x, y) → (H-1-y, x))
            straight = [{"text": "Data Transfer", "raw": "Data Transfer", "conf": 0.98, "box": (60, 80, 400, 140)},
                        {"text": "Tn dele", "raw": "Tn dele", "conf": 0.6, "box": dlg_box},
                        {"text": "1", "raw": "1", "conf": 0.9, "box": one_box}]
            turned = {1: [{"text": "Tiép tuc", "raw": "Tiép tuc", "conf": 0.98, "box": rb}], 3: []}
            raw0, rot0 = ocr._raw_cached, ocr._rotate
            ocr._rotate = lambda im, k: ("xoay", k) if k else im
            ocr._raw_cached = lambda im, correct=False: turned[im[1]] if isinstance(im, tuple) else straight
            try:
                got = ocr._mixed(fake, straight)
            finally:
                ocr._raw_cached, ocr._rotate = raw0, rot0
            texts = [r["text"] for r in got]
            tt = next((r for r in got if r["text"] == "Tiép tuc"), None)
            part = ocr._range_box(tt, 0, 4) if tt else None
            ok(texts == ["Data Transfer", "1", "Tiép tuc"] and all(abs(a - b) <= 1 for a, b in zip(tt["box"], dlg_box)),
               "ghép bản xoay: thay dòng dọc rác trong vùng hộp thoại, GIỮ chữ số lẻ ở chỗ khác", (texts, tt and tt["box"]))
            ok(part is not None and dlg_box[0] - 1 <= part[0] <= part[2] <= dlg_box[2] + 1 and dlg_box[1] - 1 <= part[1] <= part[3] <= dlg_box[3] + 1,
               "dòng của bản xoay không có hộp từng ký tự: hộp của phần chữ vẫn nằm trong hộp của dòng trên ảnh chụp", (part, dlg_box))
            got = [ocr.upright_turn(eyes.Eyes.rotate(ui, k)) for k in range(4)]
            ok(got == [0, 3, 2, 1], "nhận chiều ảnh đủ 4 hướng (lộn ngược: RapidOCR đọc ra rác — so với bản xoay 180° mới biết)", got)
            turns, rot1 = [], ocr._rotate
            ocr._rotate = lambda im, k: (turns.append(k), rot1(im, k))[1]
            try:
                g1 = ocr.upright_turn(portrait_ui.copy(), portrait_ui=True)
                t1 = list(turns); turns.clear()
                g2 = ocr.upright_turn(eyes.Eyes.rotate(ui, 1), portrait_ui=True)
            finally:
                ocr._rotate = rot1
            ok(g1 == 0 and 2 not in t1, "máy báo dọc-thẳng + chữ ngang đọc xuôi → thẳng, KHÔNG đọc thêm bản xoay 180°", (g1, t1))
            ok(g2 == 3, "máy báo dọc-thẳng nhưng nội dung NGHIÊNG trong khung dọc → vẫn đọc các hướng, ra đúng cách quay", (g2, turns))
            eyes.Eyes._turns.clear()
            camr = Cam("may-rapid")
            camr.feed = [eyes.Eyes.rotate(ui, 1)]
            ok(np.array_equal(camr.screenshot(), ui), "Eyes.screenshot() quay thẳng ảnh bằng RapidOCR như với Vision")
            ok(ocr.upright_turn(blank) is None, "màn hình không có chữ → chưa biết (chỉ dò khung chữ, không đọc cả 4 hướng)")
            ocr._det_boxes(cv2.rotate(pg, cv2.ROTATE_180))            # một lần «chỉ dò khung» (use_rec=False)…
            ok(len(ocr._observe_raw(pg)) >= 4, "…lần đọc SAU vẫn đọc ra chữ (RapidOCR 3.x nhớ thiết lập của lần gọi trước — đo thật: mọi ảnh sau đó ra rỗng)")
        finally:
            eyes.Eyes._turns.clear()
            ocr._state.clear(); ocr._state.update(saved)
            if env0 is None:
                os.environ.pop("IPF_OCR", None)
            else:
                os.environ["IPF_OCR"] = env0

    print("== 8. RapidOCR đọc «ó / ơ» tiếng Việt thành chữ số → vẫn tìm được; không vớ nhầm số / chữ khác ==")
    from unittest import mock
    L = lambda t, y: {"raw": t, "text": t, "box": (0, y, 10 * len(t), y + 20), "conf": 0.9}
    fake = [L("Ko c6 dich vu", 0), L("L8i nhác", 100), L("1,500", 200), L("© 2026 KONAMI", 300), L("price 100 kyats", 400)]
    with mock.patch.object(ocr, "engine", lambda: "rapid"):
        with mock.patch.object(ocr, "_observe", lambda img: fake):
            ok(ocr.find(None, "có") == (40, 10) and ocr.find(None, "Lời") == (15, 110) and ocr.find(None, "có dịch vụ") == (80, 10),
               "«có» khớp «c6», «Lời» khớp «L8i» — đúng PHẦN chữ khớp", (ocr.find(None, "có"), ocr.find(None, "Lời"), ocr.find(None, "có dịch vụ")))
            ok(ocr.find(None, "OK") is None, "«OK» KHÔNG khớp «2026 KONAMI» / «100 kyats» (chỉ khớp trọn từ, không nối qua khoảng trắng)", ocr.find(None, "OK"))
            ok(ocr.find(None, "1,600") is None and ocr.find(None, "Mở") is None,
               "chữ cần tìm là số / không có «o» kèm chữ cái khác thì không nới (giá «1,600» không khớp «1,500»)")
        with mock.patch.object(ocr, "_observe", lambda img: fake[:2] + [L("Lời nhắc", 500)]):
            ok(ocr.find(None, "Lời nhắc") == (40, 510), "có dòng đọc ĐÚNG thì lấy dòng đó, không lấy dòng đọc ra số ở phía trên", ocr.find(None, "Lời nhắc"))
        n = eyes.norm_text
        ok(eyes.text_has(n("Ko c6 dich vu"), "có dịch vụ") and eyes.text_has("l8i nhac", "Lời nhắc") and eyes.text_has(n("C6 gì m8i"), "Có gì mới")
           and not eyes.text_has(n("Ko c6 dich vu"), "có dịch vụ 5"),
           "eyes.text_has (bước «nếu thấy chữ…») cũng chấp nhận «6 / 8 / 0» ở chỗ chữ «o»")
        ok(not eyes.text_has(n("© 2026 Konami Digital Entertainment"), "OK") and not eyes.text_has(n("price 100 kyats"), "OK")
           and not eyes.text_has(n("1060 k"), "OK"),
           "eyes.text_has: «OK» không khớp số dính chữ «k» («2026 Konami», «100 kyats») — luật / trạng thái đơn không bị vớ nhầm")
    with mock.patch.object(ocr, "engine", lambda: "vision"), mock.patch.object(ocr, "_observe", lambda img: fake):
        ok(ocr.find(None, "có") is None and not eyes.text_has(eyes.norm_text("Ko c6 dich vu"), "có dịch vụ"),
           "Apple Vision (đọc được tiếng Việt) → không nới, so khớp đúng như trước")

    print("== 6. Tắt Vision (IPF_OCR=tesseract) → như trước ==")
    code = ("import sys; sys.path.insert(0, %r); import ocr, numpy as np; im = np.zeros((80, 80, 3), np.uint8); "
            "print(ocr.available(), ocr.lines(im), ocr.find(im, 'x'), repr(ocr.text(im)), ocr.why_unavailable())" % APP)
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=dict(os.environ, IPF_OCR="tesseract"), timeout=120)
    ok(r.stdout.strip().startswith("False [] None ''") and "IPF_OCR" in r.stdout, "IPF_OCR=tesseract → không dùng Vision; mọi hàm trả rỗng để nơi gọi dùng tesseract", (r.stdout, r.stderr[-200:]))

    print("== 9. Đường nhanh trên Windows (quick_find): chỉ nhận khi CHẮC, còn lại về bộ đọc chính ==")
    from unittest import mock
    import stepexec
    img = np.zeros((1334, 750, 3), np.uint8)
    W = lambda t, x0, y0, x1, y1: {"text": t, "raw": t, "conf": 1.0, "box": (x0, y0, x1, y1), "w": 750, "h": 1334}
    rows = [W("Settings", 400, 890, 520, 930), W("< Back", 10, 60, 120, 100), W("General", 40, 300, 200, 340),
            W("Done", 100, 500, 180, 530), W("Done", 600, 500, 680, 530), W("Yes", 300, 600, 360, 630), W("Pointer Control settings", 40, 700, 400, 740)]
    with mock.patch.object(ocr, "_load_win", lambda: True), mock.patch.object(ocr, "_win_raw", lambda im, c=False: rows), \
         mock.patch.object(ocr, "_cached", lambda tag, im, c, fn, store=None: fn(im, c)):
        ok(ocr.quick_find(img, ["Settings"]) == (460, 910), "đúng MỘT dòng đúng bằng chữ cần tìm → tâm dòng", ocr.quick_find(img, ["Settings"]))
        ok(ocr.quick_find(img, ["Back"]) == (65, 80), "bỏ qua dấu / ký hiệu bao quanh («< Back»)", ocr.quick_find(img, ["Back"]))
        ok(ocr.quick_find(img, ["Done"]) is None, "HAI dòng cùng khớp → None (không đoán — để bộ đọc chính chọn)")
        ok(ocr.quick_find(img, ["Yes"]) is None, "chữ ngắn (< FAST_MIN ký tự, như «OK» / «Yes») không dùng đường nhanh")
        ok(ocr.quick_find(img, ["Pointer Control"]) is None, "chỉ «có chứa» (dòng dài hơn) → None")
        ok(ocr.quick_find(img, ["Cài đặt"]) is None and ocr.quick_find(img, ["Cài đặt", "general"]) == (120, 320),
           "chữ có dấu tiếng Việt không dùng đường nhanh; cách viết ASCII trong cùng danh sách thì dùng", ocr.quick_find(img, ["Cài đặt", "general"]))
        ok(ocr.quick_find(None, ["Settings"]) is None and ocr.quick_find(img, []) is None, "không có ảnh / không có chữ cần tìm → None")
        seen = []
        with mock.patch.object(ocr, "_observe", lambda im: seen.append(1) or []):
            ok(ocr.find(img, "Settings") == (460, 910) and not seen, "ocr.find: đường nhanh thấy → không gọi bộ đọc chính (nhanh)")
            ok(ocr.find(img, "Settings", fast=False) is None and seen, "ocr.find(fast=False) → chỉ bộ đọc chính")
            seen.clear()
            ok(ocr.find(img, "Done") is None and seen, "đường nhanh không chắc → đọc lại bằng bộ đọc chính")
        e = eyes.Eyes("x")
        calls = []
        with mock.patch.object(ocr, "find", lambda im, nd, fast=True: calls.append(fast) or (1, 2)):
            e.find_text("Settings", img=img)
            e.careful = True
            e.find_text("Settings", img=img)
        ok(calls == [True, False], "eyes.find_text: đang MUA (careful) → tắt đường nhanh", calls)

        class Nav:
            pass
        nav = Nav(); nav.e = eyes.Eyes("x")
        nav.e.screenshot = lambda: img
        nav.e.text_lines = lambda im=None: [{"text": "Settings", "x": 1, "y": 2, "w": 10, "h": 10}]
        card = {"near_alts": [], "dir": "below"}
        slow = mock.patch.object(stepexec, "pick_card", lambda *a, **k: (1, 2))      # bộ đọc chính (giả) luôn thấy ở (1, 2)
        slow.start()
        ok(stepexec._card_look(nav, ["Settings"], card)[0] == (460, 910), "bấm chữ (chưa thấy thì lướt): dùng đường nhanh")
        with stepexec.careful_ocr(nav):
            inside_careful = stepexec._card_look(nav, ["Settings"], card)[0]
        ok(inside_careful == (1, 2) and nav.e.careful is False, "careful_ocr: trong khối chỉ dùng bộ đọc chính, ra khỏi khối trả lại như cũ",
           (inside_careful, nav.e.careful))
        nav.buying = True
        ok(stepexec._card_look(nav, ["Settings"], card)[0] == (1, 2), "nav.buying → không dùng đường nhanh")
        nav.buying = False
        ok(stepexec._card_look(nav, ["Settings"], {"near_alts": ["x"], "dir": "below"})[0] == (1, 2),
           "ô có chữ đi kèm (gói / giá) → không dùng đường nhanh (vẫn chọn ô bằng bộ đọc chính)")
        slow.stop()
    if os.name == "nt" and ocr._load_win():
        big, _ = draw([(60, 60, "Accessibility", (255, 255, 255)), (60, 200, "Pointer Control", (255, 255, 255))], bg=(30, 30, 30))
        p = ocr.quick_find(big, ["Accessibility"])
        ok(p is not None and 40 <= p[1] <= 140, "Windows thật: bộ đọc của Windows tìm được «Accessibility» trên ảnh vẽ sẵn", p)
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import ocr; print(ocr._load_win(), ocr.available())" % APP],
                           capture_output=True, text=True, timeout=180)
        ok(r.stdout.strip() == "True True", "nạp đường nhanh xong bộ đọc chính VẪN dùng được (thứ tự nạp onnxruntime → winrt)", (r.stdout, r.stderr[-300:]))
    else:
        print("  (bỏ qua phần chạy thật: không phải Windows / không có bộ đọc của Windows)")
    for env, why in (({"IPF_OCR_FAST": "0"}, "IPF_OCR_FAST=0"), ({"IPF_OCR": "tesseract"}, "IPF_OCR=tesseract (tắt bộ đọc)")):
        r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import ocr; print(ocr._load_win())" % APP],
                           capture_output=True, text=True, env=dict(os.environ, **env), timeout=120)
        ok(r.stdout.strip() == "False", "%s → không dùng đường nhanh" % why, (r.stdout, r.stderr[-200:]))
    with mock.patch.object(ocr, "_load_win", lambda: True), mock.patch.object(ocr, "_win", dict(ocr._win, eng=object(), mods=(None, None, None))), \
         mock.patch.object(ocr, "_win_raw", lambda im, c=False: (_ for _ in ()).throw(TimeoutError("treo"))):
        ok(ocr.quick_find(img, ["Settings"]) is None, "bộ đọc của Windows treo / lỗi → None (bên gọi dùng bộ đọc chính)")
    import re as _re
    src = open(os.path.join(APP, "jobflow.py"), encoding="utf-8").read()
    for call in ("self._buy_one(item, pv", "self._once_left(item, pv)"):        # (_buy_one nay thêm đối số mốc tiền)
        m = _re.search(r"with stepexec\.careful_ocr\(self\.nav\):[^\n]*\n\s+[^\n]*" + _re.escape(call), src)
        ok(m is not None, "jobflow: «%s» chạy trong careful_ocr (đơn thật: chỉ bộ đọc chính)" % call.split("(")[0])

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
