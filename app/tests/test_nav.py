#!/usr/bin/env python3
"""
Test ĐỊNH VỊ CON TRỎ + bấm vòng kín + kiểm bàn phím (không cần iPhone):   ./.venv/bin/python app/tests/test_nav.py

Dựng một màn hình giả (chữ đen, icon màu, chấm xám đứng yên, đồng hồ đổi phút) và một con trỏ
AssistiveTouch giả (đĩa xám bán trong suốt, di chuyển với gia tốc KHÔNG đều như iOS), rồi chạy
code thật: Eyes.pointer_blobs() và Nav.tap_at().

Lỗi từng gặp trên máy thật (và test này giữ cho không tái diễn):
  * con trỏ nằm cạnh icon tròn / đè lên chữ → cách tìm «chấm xám» không thấy → không bao giờ tới đích;
  * tới không được mà vẫn bấm → bấm nhầm chỗ;
  * con trỏ không hiện, đúng lúc đó một nút cỡ con trỏ hiện ra ngay tại đích → tưởng là con trỏ đã tới → bấm
    trong khi con trỏ thật ở chỗ khác;
  * đưa con trỏ tới nơi mất hơn chục giây, màn hình đã đổi mà vẫn bấm vào toạ độ cũ;
  * iPhone bật bộ gõ Telex: «afaf» gõ ra «âf» — vẫn còn chữ f nên cách kiểm cũ («có chữ f là tiếng Anh») lọt lưới.
"""
from __future__ import annotations
import contextlib, math, os, random, sys, tempfile, time

REAL_SLEEP = time.sleep                     # (các quãng nghỉ của code bị tắt bên dưới; cổng giả cần nghỉ thật vài ms)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["IPF_NO_TELEGRAM"] = "1"            # app có thể đã cấu hình Telegram thật: kiểm thử không bao giờ bắn tin

import cv2
import numpy as np

import hands as handsmod
import nav as navmod
import stepexec
from eyes import Eyes
from hands import Hands
from nav import Nav, _unpoint

navmod.time.sleep = lambda s: None          # bỏ các quãng nghỉ dành cho máy thật
stepexec.time.sleep = lambda s: None

PASS = FAIL = 0
def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → %s" % (ctx,)))


W, H, R = 750, 1334, 19


def make_screen(seed=7):
    """Màn hình kiểu «Cài đặt»: nền sáng, tiêu đề đen, các dòng có icon màu bo tròn + chữ."""
    rng = np.random.default_rng(seed)
    img = np.full((H, W, 3), 242, np.uint8)
    cv2.putText(img, "Cai dat", (30, 200), cv2.FONT_HERSHEY_SIMPLEX, 2.2, (0, 0, 0), 6)
    y = 300
    while y < H - 120:
        cv2.rectangle(img, (30, y), (W - 30, y + 84), (255, 255, 255), -1)
        color = tuple(int(c) for c in rng.integers(40, 230, 3))
        cv2.circle(img, (92, y + 42), 27, color, -1)                      # icon tròn màu, r=27 (giống icon dòng)
        cv2.putText(img, "Dong chu %d" % y, (150, y + 54), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (20, 20, 20), 2)
        y += 110
    cv2.circle(img, (600, 250), 20, (150, 150, 150), -1)                 # chấm XÁM đứng yên, cỡ đúng bằng con trỏ
    cv2.rectangle(img, (W - 170, H - 330, 130, 130), (190, 190, 190), -1)   # nút AssistiveTouch
    return img


def draw_pointer(img, x, y):
    """Con trỏ thật: đĩa xám bán trong suốt (trên nền trắng ra ~147, đè lên chữ đen ra rất tối)."""
    out = img.copy()
    # chỉ tính trên ô vuông quanh con trỏ (kết quả y hệt tính cả ảnh — trước đây chiếm ~1/3 thời gian chạy của cả file test)
    x, y = int(x), int(y)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x - R - 1), max(0, y - R - 1), min(w, x + R + 2), min(h, y + R + 2)
    if x0 >= x1 or y0 >= y1:
        return out
    mask = np.zeros((y1 - y0, x1 - x0), np.uint8)
    cv2.circle(mask, (x - x0, y - y0), R, 255, -1)
    roi = out[y0:y1, x0:x1]
    blend = (roi.astype(np.float32) * 0.45 + 70 * 0.55).astype(np.uint8)
    roi[mask > 0] = blend[mask > 0]
    return out


RING_BGR = tuple(int(c) for c in cv2.cvtColor(np.uint8([[[56, 255, 230]]]), cv2.COLOR_HSV2BGR)[0, 0])     # màu viền Lục (H=56 như đo thật)

# Nút «Login» trang e-mail KONAMI (đơn thật 2026-12-20, ảnh lúc hỏng): đỏ sẫm ≈ RGB (170,30,35) chữ trắng; con trỏ rê lên thì CẢ nút thành
# hồng nhạt ≈ RGB (240,225,225), chữ thành xám (đảo chiều sáng tối) — lệch ~150 mức xám. Màu dưới đây là BGR của OpenCV.
WEB_RED, WEB_PALE, WEB_WHITE, WEB_GREY = (35, 30, 170), (225, 225, 240), (255, 255, 255), (110, 110, 110)
WEB_FONT, WEB_SCALE, WEB_THICK = cv2.FONT_HERSHEY_SIMPLEX, 1.2, 3


def web_text_org(text, at):
    """Gốc (trái-dưới) để chữ `text` nằm GIỮA quanh điểm `at`, và khung bao chữ (x0, y0, x1, y1)."""
    (tw, th), base = cv2.getTextSize(text, WEB_FONT, WEB_SCALE, WEB_THICK)
    org = (int(at[0] - tw // 2), int(at[1] + th // 2))
    return org, (org[0] - 4, org[1] - th - 4, org[0] + tw + 4, org[1] + base + 4)


def draw_web_button(img, box, text, hovered, at=None, fill=None):
    """Vẽ nút trang web lên `img`: thường = đỏ sẫm chữ trắng; `hovered` = hồng nhạt chữ xám. Chữ nằm giữa quanh `at` (mặc định LABEL_AT)."""
    x0, y0, x1, y1 = box
    cv2.rectangle(img, (x0, y0), (x1, y1), fill or (WEB_PALE if hovered else WEB_RED), -1)
    if text:
        org, _ = web_text_org(text, at or FakeEyes.LABEL_AT)
        cv2.putText(img, text, org, WEB_FONT, WEB_SCALE, WEB_GREY if hovered else WEB_WHITE, WEB_THICK)
    return img


class World:
    """iPhone giả: vị trí con trỏ + gia tốc không đều + có thể «tàng hình»."""
    def __init__(self, visible=True, clock=True, popup=None, popup_from=2, first_scale=None, label_until=None, button=None, blinker=None, blink=1):
        self.base = make_screen()
        self.x = self.y = 300.0
        self.visible = visible
        self.clock = clock
        self.popup = popup              # (x, y): một nút tròn cỡ con trỏ HIỆN RA tại đây từ ảnh thứ `popup_from`
        self.popup_from = popup_from
        self.first_scale = first_scale  # nhịp di đầu tiên bị iOS «tăng tốc» gấp mấy lần
        self.label_until = label_until  # chữ cần bấm chỉ còn trên màn tới ảnh thứ mấy (None = luôn còn)
        self.button = button            # (x0,y0,x1,y1): nút hộp thoại — con trỏ đi vào thì iOS tô sẫm CẢ nút (chấm tròn vẫn vẽ bên trong)
        self.gestures = []              # cử chỉ đã nhận: ("hold", x, y, giây) / ("swipe", x, y, dx, dy)
        self.swap_from = None           # từ ảnh thứ mấy thì màn hình ĐỔI sang trang khác (hiệu ứng chuyển trang xong muộn)
        self.gain = 1.0                 # máy này đi mấy pixel cho mỗi đơn vị lệnh di (iPhone thật: 1,0–1,4 tuỳ máy)
        self.homes = 0                  # số lần con trỏ bị ghim về góc
        self.shots = 0
        self.clicks = []
        self.moves = 0
        self.seen_by_verify = []
        self.blinker = blinker          # (x, y): vật cỡ con trỏ NHẤP NHÁY tại chỗ, hiện `blink` ảnh rồi ẩn `blink` ảnh — như mũi tên cam cạnh
        self.blink = blink              # «Step 2» của hộp «Sign Players» (đo thật: một ảnh có, một ảnh không — blink=1)
        self.decoy = None               # (x, y, xác suất): vật cỡ con trỏ LOÉ lên ngẫu nhiên tại (x, y) — vd ngay ở đích (kiểm «không bấm sai»)
        self.partial = 0.0              # xác suất một lệnh di chỉ tới được 15–40% (board rớt gói)
        self.blinkers = []              # thêm nhiều vật nhấp nháy (một ảnh có, một ảnh không, nhích 0–3px)
        self.ring = False               # con trỏ có VIỀN MÀU Lục (máy đã bấm nút «Con trỏ»): vệt to ~1,6·D, mang màu viền
        # nút kiểu «Login» trang KONAMI (xem draw_web_button): {"box", "text", "pale" (con trỏ trên nút → nền hồng nhạt, chữ xám), "swap" + "swap_from"
        # (từ ảnh thứ mấy chữ trên nút ĐỔI — một nút KHÁC ở đúng chỗ đó), "at" (tâm chữ, mặc định LABEL_AT), "swap_at" (tâm chữ sau khi đổi),
        # "fill_from" (ảnh thứ mấy, màu BGR): từ ảnh đó nút ở dạng thường mang màu khác (nút KHÁC cùng chữ)}
        self.web_button = None
        self.rnd = random.Random(1)

    def render(self):
        self.shots += 1
        if self.swap_from and self.shots >= self.swap_from:
            self.base, self.swap_from = make_screen(seed=99)[::-1].copy(), None     # trang khác hẳn (lật ngược cho chắc là khác)
        img = self.base.copy()
        if self.clock:              # đồng hồ trên thanh trạng thái đổi theo thời gian (vệt thay đổi KHÔNG phải con trỏ)
            cv2.putText(img, "12:%02d" % (self.shots % 60), (330, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
        if self.label_until is not None and self.shots <= self.label_until:
            # chữ cần bấm có mặt TRÊN ẢNH tới ảnh thứ `label_until` rồi biến mất — như màn hình thật đổi (bộ chạy so vùng ảnh quanh chỗ
            # bấm trước khi đọc chữ lại: chữ chỉ «biến mất» ở bộ đọc chữ mà ảnh y nguyên thì không phải màn hình đã đổi)
            cv2.putText(img, "Wi-Fi", (FakeEyes.LABEL_AT[0] - 45, FakeEyes.LABEL_AT[1] + 12), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
        if self.popup and self.shots >= self.popup_from:
            cv2.circle(img, self.popup, R, (120, 120, 120), -1)
        if self.blinker and (self.shots // self.blink) % 2 == 0:
            cv2.circle(img, (self.blinker[0] + self.shots % 2 * 2, self.blinker[1]), R, (40, 140, 240), -1)
        if self.shots % 2 == 0:
            for bx, by in self.blinkers:
                cv2.circle(img, (bx + self.shots % 4, by), R, (40, 140, 240), -1)
        if self.decoy and self.rnd.random() < self.decoy[2]:
            cv2.circle(img, (self.decoy[0], self.decoy[1]), R, (60, 200, 60), -1)
        b = self.button
        if b:
            cv2.putText(img, "De sau", (b[0] + 70, b[3] - 40), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 122, 0), 3)      # chữ trên nút
            if b[0] <= self.x <= b[2] and b[1] <= self.y <= b[3]:
                # đo trên iPhone 8: cả nút sẫm đi ~19 mức xám, CHỮ giữ nguyên màu, chấm tròn vẫn vẽ đè lên trên
                box = img[b[1]:b[3], b[0]:b[2]]
                keep = (box == (255, 122, 0)).all(axis=2)
                dark = np.clip(box.astype(np.int16) - 19, 0, 255).astype(np.uint8)
                dark[keep] = box[keep]
                img[b[1]:b[3], b[0]:b[2]] = dark
        wb = self.web_button
        if wb:
            x0, y0, x1, y1 = wb["box"]
            on = wb.get("pale", True) and self.visible and x0 <= self.x <= x1 and y0 <= self.y <= y1
            swapped = bool(wb.get("swap_from")) and self.shots >= wb["swap_from"]
            text = wb["swap"] if swapped else wb["text"]
            at = (wb.get("swap_at") or wb.get("at")) if swapped else wb.get("at")
            # fill_from = (từ ảnh thứ mấy, màu thường[, màu lúc con trỏ rê lên]): nút KHÁC MÀU cùng chữ; không nêu màu lúc rê → nhạt như nút cũ
            ff = wb.get("fill_from")
            fill = None
            if ff and self.shots >= ff[0]:
                fill = (ff[2] if len(ff) > 2 else None) if on else ff[1]
            draw_web_button(img, wb["box"], text, on, at=at, fill=fill)
            gl = wb.get("glyph_from")          # (từ ảnh thứ mấy, (x0, y0, x1, y1)): một ký hiệu NHỎ mới hiện ra (vd ngay sát ngoài nút)
            if gl and self.shots >= gl[0]:
                gx0, gy0, gx1, gy1 = gl[1]
                cv2.rectangle(img, (gx0, gy0), (gx1, gy1), (40, 40, 40), -1)
            # "chat" = (từ ảnh thứ mấy, "nhỏ" | "to"): nút trò chuyện của trang KONAMI hiện ra cạnh góc phải nút (đơn thử 2026-12-24) — vòng xám bán
            # kính 97; "nhỏ": tâm lệch xuống, vòng cách GÓC nút ~22 px; "to" (dạng «質問する»): tâm ngang nút, vòng cách mép phải nút 2 px
            ch = wb.get("chat")
            if ch and self.shots >= ch[0]:
                c = (x1 + 99, y1 + 67) if ch[1] == "nhỏ" else (x1 + 100, (y0 + y1) // 2)
                cv2.circle(img, c, 97, (205, 205, 205), -1)
                cv2.circle(img, c, 84, (255, 255, 255), -1)
                cv2.ellipse(img, c, (60, 38), 0, 0, 360, (35, 30, 190), -1)
        if not self.visible:
            return img
        img = draw_pointer(img, self.x, self.y)
        if self.ring:
            cv2.circle(img, (int(self.x), int(self.y)), R + 8, RING_BGR, 6)
        return img


def tap_text(n, needle):
    """Bấm vào chữ bằng ĐÚNG bộ chạy bước của app (stepexec.exec_step): nhìn một lần, đưa con trỏ tới, kiểm chữ còn đó rồi mới bấm."""
    return stepexec.exec_step(n, {"type": "tap_text", "text": needle}, {})[0]


class FakeHands:
    def __init__(self, world):
        self.w = world

    def do(self, cmd, retries=3, wait=0.5):
        if cmd == "home":
            self.w.x = self.w.y = 0.0
            self.w.homes += 1
        return "OK"

    def move(self, dx, dy):
        self.w.moves += 1
        if self.w.partial and self.w.rnd.random() < self.w.partial:      # lệnh di bị rớt một phần
            s = self.w.rnd.uniform(0.15, 0.4)
            dx, dy = int(dx * s), int(dy * s)
        if self.w.moves == 1 and self.w.first_scale:
            self.w.x = min(W - 1.0, self.w.x + dx * self.w.first_scale)
            self.w.y = min(H - 1.0, self.w.y + dy * self.w.first_scale)
            return "OK move"
        k = 0.9 + 0.2 * min(1.0, max(abs(dx), abs(dy)) / 110.0)       # 0.9 … 1.1 tuỳ độ lớn (gia tốc iOS)
        if abs(dx) < 60:
            kx = 1.12
        else:
            kx = k
        self.w.x = min(W - 1.0, max(0.0, self.w.x + dx * kx * self.w.gain))
        self.w.y = min(H - 1.0, max(0.0, self.w.y + dy * k * self.w.gain))
        return "OK move"

    def click(self):
        self.w.clicks.append((round(self.w.x), round(self.w.y)))
        return "OK click"

    def send(self, cmd, wait=0.5):
        """Lệnh thô xuống board (bộ chạy bước gửi «click» qua đường này) → trả đúng câu board trả lời."""
        return self.click() if cmd == "click" else self.do(cmd)

    def hold(self, seconds=1.0):
        self.w.gestures.append(("hold", round(self.w.x), round(self.w.y), seconds))
        return True

    def swipe(self, dx, dy):
        self.w.gestures.append(("swipe", round(self.w.x), round(self.w.y), dx, dy))
        return True


class FakeEyes(Eyes):
    LABEL_AT = (186, 831)           # chỗ «chữ cần bấm» của màn hình giả

    def __init__(self, world):
        self.w = world

    def screenshot(self):
        return self.w.render()

    def find_text(self, needle, img=None, scale=2):
        if needle != "Wi-Fi" or (self.w.label_until is not None and self.w.shots > self.w.label_until):
            return None
        return self.LABEL_AT


# ---------- bàn phím giả: bộ gõ tiếng Việt gộp cặp phím thành chữ có dấu ----------
TELEX = {"dd": "đ", "aa": "â", "ee": "ê", "oo": "ô"}
VNI = {"a6": "â", "e6": "ê", "o6": "ô", "o7": "ơ", "u7": "ư", "a8": "ă", "d9": "đ"}


def telex(text):
    return " ".join(TELEX.get(w, w) for w in text.split(" "))


def vni(text):
    return " ".join(VNI.get(w, w) for w in text.split(" "))


class Keyboard:
    """Vừa là «tay» (nhận phím) vừa là «mắt» (đọc lại ô Spotlight) của một iPhone giả."""
    def __init__(self, mode="en", switchable=True, blind=0):
        self.mode, self.switchable = mode, switchable
        self.field = ""
        self.switches = 0
        self.blind = blind          # số ảnh chụp đầu mà OCR không đọc ra chữ nào
        self.shots = 0

    # --- tay ---
    def do(self, cmd, retries=3, wait=0.5):
        if cmd == "combo cmd a":
            self._sel = True
        elif cmd == "combo ctrl space":
            self.switches += 1
            if self.switchable:
                self.mode = {"telex": "vni", "vni": "en", "en": "telex"}[self.mode]
        return "OK"

    def key(self, name):
        if name == "back" and getattr(self, "_sel", False):
            self.field, self._sel = "", False
        return "OK"

    def type(self, text):
        self.field += {"en": lambda t: t, "telex": telex, "vni": vni}[self.mode](text)
        return "OK type %d" % len(text)

    # --- mắt ---
    def screenshot(self):
        self.shots += 1
        return np.zeros((H, W, 3), np.uint8)

    def read_text(self, img=None, region=None, scale=2, lang=None, psm=None):
        if self.shots <= self.blind:
            return ""
        if region is None:                      # cả màn hình: có thêm chữ khác quanh ô tìm kiếm
            return "Không có SIM 22:27 Gợi ý của Siri " + self.field + " Trang web được Siri gợi ý Lỗi gõ aa, dd, ee, oo thành dđ, aâ, eê, oô"
        return self.field


def rig(**kw):
    w = World(**kw)
    n = Nav.__new__(Nav)
    n.h, n.e = FakeHands(w), FakeEyes(w)
    return n, w


class GlyphEyes(FakeEyes):
    """Bộ đọc chữ giả ĐỌC ẢNH cho nút trang web (World.web_button): chữ chỉ «đọc được» khi vùng chữ trên ảnh Y HỆT nút ở dạng THƯỜNG (đỏ sẫm,
    chữ trắng) ở đúng chỗ. Nút nhạt màu (con trỏ đang rê lên), con trỏ đè lên chữ, chữ khác → đọc hụt. Đây là trường hợp XẤU NHẤT của đơn
    thật 2026-12-20: lần kiểm nào lúc con trỏ còn trên nút cũng hụt. Chữ có thể không nằm giữa quanh điểm bấm (web_button «at»: bấm vào ĐẦU
    một nhãn dài). `swap_after_ok`: ngay sau lần đọc ĐẦU TIÊN thấy chữ, màn hình đổi sang nút khác (web_button «swap») — đổi đúng giữa ảnh lúc
    con trỏ ở ngoài nút (đã kiểm, thấy) và ảnh lúc con trỏ quay lại. `fill_after_ok` = (màu thường, màu lúc rê lên): cùng lúc đó nút đổi sang
    nút KHÁC MÀU cùng chữ; `glyph_after_ok` = (x0, y0, x1, y1): cùng lúc đó một ký hiệu nhỏ hiện ra ở chỗ đó."""
    def __init__(self, world):
        super().__init__(world)
        self.calls = 0
        self.swap_after_ok = False
        self.fill_after_ok = None
        self.glyph_after_ok = None

    def find_text(self, needle, img=None, scale=2):
        self.calls += 1
        img = self.screenshot() if img is None else img
        at = self.w.web_button.get("at") or self.LABEL_AT
        _, (x0, y0, x1, y1) = web_text_org(needle, at)
        want = draw_web_button(np.zeros_like(img), self.w.web_button["box"], needle, False, at=at)
        a, b = img[y0:y1, x0:x1].astype(np.int16), want[y0:y1, x0:x1].astype(np.int16)
        found = a.size and a.shape == b.shape and float(np.abs(a - b).mean()) <= 3
        if found and self.swap_after_ok:
            self.swap_after_ok = False
            self.w.web_button["swap_from"] = self.w.shots + 1
        if found and self.fill_after_ok:
            self.w.web_button["fill_from"] = (self.w.shots + 1,) + tuple(self.fill_after_ok)
            self.fill_after_ok = None
        if found and self.glyph_after_ok:
            self.w.web_button["glyph_from"] = (self.w.shots + 1, self.glyph_after_ok)
            self.glyph_after_ok = None
        return self.LABEL_AT if found else None


def hover_tests():
    """Nút đổi màu DƯỚI con trỏ (hiệu ứng rê chuột): đơn thật 2026-12-20, nút «Login» trang e-mail KONAMI — con trỏ nằm đúng trên nút mà bước
    hỏng «thứ cần bấm không còn ở đó». Chạy Nav THẬT (nav._tap_at → hover_park: _hover_block / _hover_still / _hover_same) trên ảnh dựng từ
    đúng màu đo được. (Ảnh lỗi thật có e-mail của khách — KHÔNG đưa vào repo; chỉ dùng màu đo được.)"""
    print("\n== 3c. Nút đổi màu dưới con trỏ (nút «Login» KONAMI đỏ → hồng nhạt, chữ trắng → xám) ==")
    T, BOX, D = FakeEyes.LABEL_AT, (60, 790, 460, 872), 38
    WIDE = (10, 790, 740, 872)                       # nút dài hết chiều ngang (nhãn dài)
    base = make_screen()
    ref = draw_web_button(base.copy(), BOX, "Login", False)

    def hovered(text="Login", box=BOX, ptr=T, ring=True, **kw):
        """Ảnh lúc con trỏ (`ring`: có VIỀN Lục, bán kính ngoài 30 px ≈ 0,79·D như đo thật) đứng ở `ptr` trên nút đang nhạt màu."""
        im = draw_web_button(base.copy(), box, text, True, **kw)
        im = draw_pointer(im, *ptr)
        if ring:
            cv2.circle(im, ptr, R + 8, RING_BGR, 6)
        return im

    def same(a, b, p=T, pmax=Eyes.RING_MAX):
        return navmod._hover_same(a, b, p, p, D, pmax)
    good, why = same(ref, hovered())
    ok(good and "ô lệch nhiều nhất 0 điểm ảnh" in why,
       "ảnh dựng từ màu thật (đỏ sẫm chữ trắng → hồng nhạt chữ xám, con trỏ viền Lục đè giữa chữ): từng ô ngoài con trỏ chỉ khác MÀU", why)
    soft = lambda im: cv2.GaussianBlur(im, (0, 0), 1.5)                   # ảnh mờ mép (như ảnh lỗi thật: JPEG, mép nút nhòe vài px)

    def jpeg(im, q=60):
        return cv2.imdecode(cv2.imencode(".jpg", im, [cv2.IMWRITE_JPEG_QUALITY, q])[1], cv2.IMREAD_COLOR)
    res = [same(f(ref), f(hovered()))[0] for f in (soft, jpeg)]
    ok(all(res), "…ảnh mờ mép / nén JPEG (như ảnh lỗi thật): dải mép bỏ theo cỡ màn hình, độ đậm nét chữ tính riêng từng ảnh → vẫn nhận", res)
    res = [same(ref, hovered(), (T[0] + dx, T[1] + dy))[0] for dx, dy in ((5, 0), (-5, 0), (0, 5), (0, -5), (4, 4))]
    ok(all(res), "…tâm con trỏ đo lệch tới 5 px: viền không lọt ra ngoài hình tròn bỏ đi (nới HOVER_SLACK·D)", res)
    res = [same(ref, hovered(ring=False), T, Eyes.POINTER_MAX)[0], same(ref, hovered(), T, Eyes.POINTER_MAX)[0]]
    ok(all(res), "…máy KHÔNG viền (cỡ con trỏ thường) và máy có viền mà bên gọi chưa bật use_ring (con trỏ ở đúng tâm) → vẫn nhận", res)

    # MỘT ký tự khác ở xa con trỏ trên nhãn DÀI (lỗi của bản so một tỉ lệ chung: 97–99% nét chữ vẫn trùng → bấm vào nút khác): phép so TỪNG Ô
    # phải trượt — con trỏ thường lẫn con trỏ viền, con trỏ ở đầu / cuối nhãn (ký tự đổi luôn ở xa con trỏ).
    swaps = [("Resend 59s", "Resend 58s"), ("Code 1234", "Code 1284"), ("Buy 10 Packs", "Buy 16 Packs"), ("Level 18 reward", "Level 19 reward"),
             ("Login to account 1", "Login to account 7"), ("Pay 1000 coins", "Pay 1800 coins"), ("Continue as guest", "Continue as guesl"),
             ("1,000 coins", "1.000 coins"), ("Item 3 of 9", "Item 8 of 9")]
    bad = []
    for a, b in swaps:
        _, (tx0, _, tx1, _) = web_text_org(a, T)
        k = next(i for i, (u, v) in enumerate(zip(a, b)) if u != v)        # vị trí ký tự đổi
        x_change = tx0 + 4 + cv2.getTextSize(a[:k], WEB_FONT, WEB_SCALE, WEB_THICK)[0][0]
        for ring, pmax in ((False, Eyes.POINTER_MAX), (True, Eyes.RING_MAX)):
            for px_ in (tx0 + 20, tx1 - 20):
                if abs(px_ - x_change) < 2 * D:                            # ký tự đổi nằm dưới / sát con trỏ: phần đó xét ở ca dưới
                    continue
                p = (px_, T[1])
                got, why = navmod._hover_same(draw_web_button(base.copy(), WIDE, a, False), hovered(b, WIDE, p, ring), p, p, D, pmax)
                if got or "đường nét" not in why:
                    bad.append((a, b, ring, p, why))
    ok(not bad, "MỘT ký tự khác ở xa con trỏ (%d cặp nhãn dài: «59s→58s», «1234→1284», «10→16 Packs», «Level 18→19», «account 1→7», "
       "«1,000→1.000»…; con trỏ thường + có viền) → trượt «đường nét đã khác»" % len(swaps), bad)
    res = []
    for sh in (3, 5, 8):
        for at in ((T[0] + sh, T[1]), (T[0], T[1] + sh), (T[0] - sh, T[1] - sh)):
            res.append(same(ref, hovered(at=at))[0])
    ok(not any(res), "chữ DỜI chỗ 3–8 px (ngang / dọc / chéo) → trượt", res)
    green = draw_pointer(draw_web_button(base.copy(), BOX, "Login", False, fill=(40, 160, 40)), *T)
    still_ok = navmod._hover_still(ref, draw_web_button(base.copy(), BOX, "Login", False), BOX[:2] + (BOX[2] - BOX[0], BOX[3] - BOX[1]), D)
    still_green = navmod._hover_still(ref, draw_web_button(base.copy(), BOX, "Login", False, fill=(40, 160, 40)),
                                      BOX[:2] + (BOX[2] - BOX[0], BOX[3] - BOX[1]), D)
    ok(still_ok[0] and not still_green[0] and same(ref, green)[0],
       "nút KHÁC MÀU cùng chữ: phép so nét chữ KHÔNG phân biệt được (cùng đường nét) — chỉ ảnh lúc con trỏ đã rời nút mới bắt được "
       "(_hover_still: nút phải trở lại y hệt ảnh nền) → hover_park luôn đòi ảnh đó", (still_ok, still_green))
    gradient = base.copy()
    for k in range(BOX[0], BOX[2] + 1):
        cv2.line(gradient, (k, BOX[1]), (k, BOX[3]), (35, 30, 120 + (k - BOX[0]) * 120 // (BOX[2] - BOX[0])), 1)
    cv2.putText(gradient, "Login", web_text_org("Login", T)[0], WEB_FONT, WEB_SCALE, WEB_WHITE, WEB_THICK)
    beside = hovered()
    cv2.rectangle(beside, (BOX[0], BOX[3] + 10), (BOX[2], BOX[3] + 40), (35, 30, 170), -1)          # một thứ mới hiện ra ngay sát dưới nút
    whole = hovered()
    whole[:] = WEB_PALE
    only_pointer = draw_pointer(ref, *T)
    cases = {
        "chữ KHÁC («Cancel») ở đúng chỗ đó": (ref, hovered("Cancel"), "đường nét"),
        "chữ gần giống («Logon») ở đúng chỗ đó": (ref, hovered("Logon"), "đường nét"),
        "chữ dời chỗ 6 px": (ref, hovered(at=(T[0] + 6, T[1])), "đường nét"),
        "nút TRỐNG chữ (không có gì để so)": (draw_web_button(base.copy(), BOX, "", False), hovered(""), "quá ít"),
        "nhãn ngắn nằm GỌN dưới con trỏ («OK»)": (draw_web_button(base.copy(), BOX, "OK", False), hovered("OK"), "quá ít"),
        "nền nút chuyển màu (gradient — không phải nền phẳng)": (gradient, hovered(), "không phẳng"),
        "cả màn hình đổi": (ref, whole, None),
        "nút KHÔNG đổi màu (chỉ có con trỏ)": (ref, only_pointer, "cỡ con trỏ"),
        "có thứ khác đổi ngay sát nút": (ref, beside, None),
    }
    for name, (a, b, word) in cases.items():
        got, why = same(a, b)
        ok(got is False and (word is None or word in why), "…%s → KHÔNG kết luận (không bấm)" % name, why)
    ok(navmod._hover_same(ref, hovered(), T, (T[0], BOX[1] - 30), D, Eyes.RING_MAX)[0] is False,
       "…đích nằm NGOÀI mảng đổi chứa con trỏ → không kết luận")

    # Nút DÀI mà con trỏ đi DỌC theo nó tới đích (như nút «Login» 932 px của KONAMI): các lần nhìn lúc con trỏ còn xa đích đã thấy nút nhạt màu
    # → ảnh kiểm dựng sẵn từ lần nhìn đó (cách cũ — giai đoạn MUA vẫn dùng) là nút nhạt màu vá mẩu ảnh nền đỏ → hàm kiểm hụt ngay lần đầu.
    TALL = (120, 300, 252, 900)

    def run(pale=True, swap=None, buying=False, careful=False, seed=5, step=False, box=BOX, ring=False, label="Login", at=None, swap_at=None,
            swap_after=False, fill_from=None, fill_after=None, glyph_after=None, chat=None):
        """Một lần bấm trên nút «Login» (Nav thật). `step`: qua bộ chạy bước (stepexec.exec_step «bấm chữ»), không thì gọi thẳng tap_at với hàm
        kiểm đọc chữ trên ảnh. `ring`: cỡ con trỏ của máy có VIỀN Lục (Eyes.RING_MAX — vùng bỏ quanh con trỏ khi so nét chữ to hơn). (Không vẽ
        viền lên ảnh giả: con trỏ viền vẽ giả nằm trong nút nhạt màu thì bộ dò con trỏ không bám được — máy thật thì bám được, ảnh lỗi của đơn
        thật cho thấy con trỏ viền đã tới đúng nút; viền thật trên nét chữ được thử ở phép so ảnh màu thật phía trên.) `label` / `at`: chữ trên
        nút và tâm của nó (bấm vào ĐẦU nhãn dài: `at` lệch sang phải); `swap` = (chữ mới, từ ảnh thứ mấy), `swap_at`: tâm chữ mới; `swap_after`:
        màn hình đổi sang `swap[0]` ngay sau lần hàm kiểm đầu tiên THẤY chữ (giữa ảnh lúc con trỏ ở ngoài nút và ảnh lúc quay lại);
        `fill_from` = (ảnh thứ mấy, màu): nút khác màu cùng chữ; `fill_after` / `glyph_after`: GlyphEyes.fill_after_ok / glyph_after_ok
        (đổi ĐÚNG GIỮA ảnh `away` và `back`). Trả (kết quả, world, nav, số lần tap_at được gọi)."""
        Nav.rng, Nav.gain, Nav.gain_sure = random.Random(seed), None, None
        n, w = rig(clock=False)
        w.web_button = {"box": box, "text": label, "pale": pale, "at": at, "swap_at": swap_at, "fill_from": fill_from, "chat": chat}
        if swap:
            w.web_button.update(swap=swap[0], swap_from=None if swap_after else swap[1])
        n.e = GlyphEyes(w)
        n.e.swap_after_ok = bool(swap and swap_after)
        n.e.fill_after_ok, n.e.glyph_after_ok = fill_after, glyph_after
        if ring:
            n.e.POINTER_MAX = Eyes.RING_MAX
        if buying:
            n.buying = True
        tries, real = [], n.tap_at

        def counted(*a, **k):
            tries.append(1)
            return real(*a, **k)
        n.tap_at = counted
        with (stepexec.careful_ocr(n) if careful else contextlib.nullcontext()):
            got = tap_text(n, label) if step else n.tap_at(*T, verify=lambda img: n.e.find_text(label, img) is not None)
        return got, w, n, len(tries)

    def on_target(w):
        return len(w.clicks) == 1 and abs(w.clicks[0][0] - T[0]) <= 14 and abs(w.clicks[0][1] - T[1]) <= 14

    def used_hover(n):
        return any("chỉ đổi màu" in t for t in n.trace)
    saved = (Nav.rng, Nav.gain, Nav.gain_sure)
    try:
        good = []
        for seed in range(6):
            got, w, n, _ = run(seed=seed)
            good.append(bool(got) and on_target(w) and used_hover(n) and n.e.calls == 2)
        ok(all(good), "nút nhạt màu ở MỌI lần đọc khi con trỏ còn trên nút (bộ đọc chữ hụt mọi lần trên ảnh hiện tại) → đưa con trỏ ra khỏi nút, "
           "chính hàm kiểm thấy chữ trên ảnh HIỆN TẠI, quay lại, từng ô chỉ đổi màu → bấm đúng 1 lần, đúng chỗ (6/6 hướng nhích — không nhờ may)", good)
        got, w, n, _ = run(pale=False)
        ok(got is True and on_target(w) and not used_hover(n) and n.e.calls == 1,
           "nút KHÔNG đổi màu (vẫn đỏ) → đường cũ: hàm kiểm thấy ngay, bấm 1 lần, không dùng tới phép so «đổi màu»", (got, w.clicks, n.e.calls))
        got, w, n, _ = run(swap=("Cancel", 4))
        ok(got is False and w.clicks == [] and (n.miss or "").startswith(navmod.VANISHED),
           "nút KHÁC («Cancel») hiện ra đúng chỗ trong lúc đưa con trỏ tới → không bấm", (got, w.clicks, n.miss, n.trace[-3:]))
        good = []
        for seed in range(3):
            got, w, n, _ = run(box=TALL, seed=seed)
            good.append(bool(got) and on_target(w) and used_hover(n))
        ok(all(good), "nút DÀI, con trỏ đi dọc theo nút (lần nhìn lúc còn xa đã thấy nút nhạt màu) → vẫn nhận ra chỉ là đổi màu, bấm đúng 1 lần", good)
        good = []
        for seed, box in ((0, BOX), (1, BOX), (2, TALL), (3, TALL)):
            got, w, n, _ = run(box=box, seed=seed, ring=True)
            good.append(bool(got) and on_target(w) and used_hover(n))
        ok(all(good), "cỡ con trỏ của máy có VIỀN Lục (cấu hình máy thật — vùng bỏ quanh con trỏ to hơn, ít nét chữ để so hơn) → vẫn nhận ra chỉ "
           "là đổi màu, bấm đúng 1 lần", good)
        got, w, n, _ = run(box=TALL, careful=True)
        ok(got is False and w.clicks == [] and n.e.calls == 1 and not used_hover(n) and (n.miss or "").startswith(navmod.VANISHED),
           "giai đoạn MUA qua careful_ocr (bước bấm gói / lướt tìm gói — nav.buying KHÔNG bật), nút nhạt màu: không xét «đổi màu», không bấm "
           "(giữ cách cũ)", (got, n.e.calls, n.miss))
        got, w, n, _ = run(box=TALL, buying=True)
        ok(got is False and w.clicks == [] and n.e.calls == 1 and not used_hover(n),
           "giai đoạn MUA qua nav.buying (bước kiểm màn hình trước khi mua), nút nhạt màu: không xét «đổi màu», không bấm", (got, n.e.calls))
        got, w, n, tries = run(step=True)
        ok(got is True and on_target(w) and tries == 1 and used_hover(n),
           "qua bộ chạy bước («bấm chữ» Login): bấm đúng 1 lần, MỘT lần đưa con trỏ (không đưa lại)", (got, w.clicks, tries))
        got, w, n, tries = run(step=True, careful=True, box=TALL)
        ok(got is False and w.clicks == [] and tries == 1 and not used_hover(n),
           "…trong careful_ocr: không bấm, không đưa lại con trỏ (bộ chạy bước không có lớp «nhìn lại / đưa lại» nào)", (got, tries))
        got, w, n, tries = run(step=True, swap=("Cancel", 6))
        ok(got is False and w.clicks == [] and tries == 1,
           "…nút khác hiện ra đúng chỗ: không bấm, không đưa lại", (got, w.clicks, tries))

        # ---- Lỗ của bản trước (so MỘT tỉ lệ nét chữ trên cả nhãn + kiểm trên vùng nút lấy từ ẢNH NỀN): nút KHÁC chỉ khác một ký tự ở xa con
        # trỏ vẫn được bấm (kiểm độc lập: 12/12 lần bấm sai). Nay, qua tap_at từ đầu tới cuối, con trỏ thường lẫn cỡ con trỏ có viền:
        pairs5 = [("Resend 59s", "Resend 58s"), ("Code 1234", "Code 1284"), ("Buy 10 Packs", "Buy 16 Packs"),
                  ("Level 18 reward", "Level 19 reward"), ("Login to account 1", "Login to account 7")]

        def head(text):
            """Tâm chữ sao cho điểm bấm T nằm trên ký tự ĐẦU của nhãn (ký tự đổi ở xa con trỏ)."""
            tw = cv2.getTextSize(text, WEB_FONT, WEB_SCALE, WEB_THICK)[0][0]
            return (T[0] + tw // 2 - 18, T[1])
        ctrl, early, late = [], [], []
        for k, (a, b) in enumerate(pairs5):
            for ring in (False, True):
                got, w, n, _ = run(box=WIDE, label=a, at=head(a), ring=ring, seed=k)
                ctrl.append(bool(got) and on_target(w) and used_hover(n))
                got, w, n, _ = run(box=WIDE, label=a, at=head(a), ring=ring, seed=k, swap=(b, 4))
                early.append(got is False and w.clicks == [] and (n.miss or "").startswith(navmod.VANISHED))
                got, w, n, _ = run(box=WIDE, label=a, at=head(a), ring=ring, seed=k, swap=(b, None), swap_after=True)
                late.append(got is False and w.clicks == [] and "khác nút lúc con trỏ ở ngoài" in (n.miss or ""))
        ok(all(ctrl), "(đối chứng) nhãn DÀI, bấm vào ký tự đầu, nút chỉ đổi màu → bấm đúng 1 lần (5 nhãn × 2 cỡ con trỏ)", ctrl)
        ok(all(early), "nút KHÁC một ký tự ở xa con trỏ («59s→58s», «1234→1284», «10→16 Packs», «Level 18→19», «account 1→7») hiện ra TRƯỚC khi "
           "con trỏ tới → không bấm (ảnh lúc con trỏ ra khỏi nút: nút không còn như lúc tìm thấy)", early)
        ok(all(late), "…màn hình đổi sang nút đó ĐÚNG GIỮA ảnh lúc con trỏ ở ngoài (đã kiểm, thấy) và ảnh lúc quay lại → không bấm (so từng ô "
           "ngoài con trỏ: «đường nét đã khác»)", late)

        # Ký tự đổi nằm GỌN dưới con trỏ (ảnh lúc con trỏ ở trên nút không thấy được — phép so từng ô một mình KHÔNG bắt được): ảnh lúc con trỏ
        # đã ra khỏi nút thấy cả nhãn → không bấm.
        ra, rb = "Buy 10 Packs", "Buy 16 Packs"
        hid_ref = draw_web_button(base.copy(), WIDE, ra, False)
        hidden = [navmod._hover_same(hid_ref, hovered(rb, WIDE, T, ring), T, T, D, pm)[0]
                  for ring, pm in ((False, Eyes.POINTER_MAX), (True, Eyes.RING_MAX))]
        res = []
        for ring in (False, True):
            got, w, n, _ = run(box=WIDE, label=ra, ring=ring, seed=2)
            res.append(bool(got) and on_target(w))
            got, w, n, _ = run(box=WIDE, label=ra, ring=ring, seed=2, swap=(rb, 4))
            res.append(got is False and w.clicks == [] and (n.miss or "").startswith(navmod.VANISHED))
        ok(all(hidden) and all(res),
           "ký tự đổi («10→16») nằm GỌN dưới con trỏ (so từng ô ở ảnh có con trỏ: không thấy — %s) → ảnh lúc con trỏ ra khỏi nút bắt được, không "
           "bấm (đối chứng không đổi: bấm)" % hidden, (hidden, res))
        res = []
        for ring in (False, True):
            got, w, n, _ = run(fill_from=(4, (40, 160, 40)), ring=ring)
            res.append(got is False and w.clicks == [] and "KHÔNG trở lại" in (n.miss or ""))
        ok(all(res), "nút KHÁC MÀU cùng chữ «Login» (xanh lá thay đỏ) ở đúng chỗ → không bấm (lúc con trỏ ra khỏi nút, nút không trở lại như lúc "
           "tìm thấy) — bản trước bấm (đường nét y hệt)", res)
        res = []
        for sh in (3, 8):
            got, w, n, _ = run(swap=("Login", 4), swap_at=(T[0] + sh, T[1]))
            res.append(got is False and w.clicks == [])
            got, w, n, _ = run(swap=("Login", None), swap_at=(T[0], T[1] + sh), swap_after=True)
            # (dời 3 px: phép so từng ô trượt; dời 8 px: chữ đổi chỗ trong nút nhạt màu → không còn «đổi đều», bộ dò không tách được con trỏ
            # ra khỏi nút nữa → không xác nhận được con trỏ đã quay lại — cũng không bấm)
            res.append(got is False and w.clicks == [] and (n.miss or "").startswith(navmod.VANISHED))
        ok(all(res), "chữ «Login» DỜI chỗ 3–8 px (trước khi con trỏ tới / giữa hai ảnh của phép thử) → không bấm", res)

        # ---- Đổi ĐÚNG GIỮA ảnh `away` (con trỏ ở ngoài, hàm kiểm thấy) và ảnh `back` (con trỏ quay lại) ----
        # (a) một ký tự KHÁC ở xa con trỏ: đã có ở trên («late»: 5 nhãn × 2 cỡ con trỏ → không bấm, «đường nét đã khác»).
        # (b)/(c) dưới đây là RỦI RO CÒN LẠI ĐÃ BIẾT (HANDOFF: W1 / W2) — test GHIM hành vi hiện tại (BẤM), không phải hành vi mong muốn. Đổi
        # thuật toán mà làm các ca này thành «không bấm» thì sửa test + HANDOFF cho khớp.
        def pinned(w, n, got, key):
            """Bấm đúng 1 lần, qua đường «đổi màu dưới con trỏ», và thứ đổi ĐÃ hiện trên ảnh trước lúc bấm (ảnh `back`)."""
            return bool(got) and on_target(w) and used_hover(n) and (w.web_button.get(key) or (10 ** 9,))[0] <= w.shots
        res = []
        for seed in range(3):
            for ring in (False, True):
                for colours in (((40, 160, 40), (200, 235, 200)), ((40, 160, 40),)):
                    got, w, n, _ = run(seed=seed, ring=ring, fill_after=colours)
                    res.append(pinned(w, n, got, "fill_from"))
        ok(all(res), "RỦI RO CÒN LẠI W1 (ghim hành vi hiện tại): nút «Login» KHÁC MÀU (xanh lá; lúc rê lên xanh nhạt / hồng nhạt như nút cũ) thay "
           "vào ĐÚNG GIỮA ảnh `away` và `back` → VẪN BẤM (%d/%d) — ở `back` nút nào cũng đang nhạt màu dưới con trỏ, phép so nét chữ không xét màu; "
           "đường bấm thường (hàm kiểm thấy ngay) cũng không xét màu" % (sum(res), len(res)), res)
        glyph = (T[0] + 60, BOX[3] + 12, T[0] + 68, BOX[3] + 28)        # 9×17 điểm ảnh, sát dưới nút, trong lề D (38)
        res = []
        for seed in range(3):
            for ring in (False, True):
                got, w, n, _ = run(seed=seed, ring=ring, glyph_after=glyph)
                res.append(pinned(w, n, got, "glyph_from"))
        ok(all(res), "RỦI RO CÒN LẠI W2 (ghim hành vi hiện tại): một ký hiệu NHỎ mới (9×17 px) hiện ra sát ngoài nút, trong lề D, ĐÚNG GIỮA ảnh "
           "`away` và `back` → VẪN BẤM (%d/%d) — «quanh nút không gì khác đổi» là tỉ lệ diện tích ≤ HOVER_BAND (3%%); thứ được bấm vẫn là nút"
           % (sum(res), len(res)), res)

        # ---- Thứ KHÔNG LIÊN QUAN hiện ra cạnh nút trong lúc con trỏ đang đi (đơn thử 2026-12-24: nút trò chuyện của trang KONAMI hiện ~5 giây sau ảnh
        # nền → «nút KHÔNG trở lại như lúc tìm thấy» → không bấm, dù nút đỏ y hệt) ----
        box4 = BOX[:2] + (BOX[2] - BOX[0], BOX[3] - BOX[1])

        def scene(size, ptr=None):
            w = World(clock=False, visible=False)
            w.web_button = {"box": BOX, "text": "Login", "pale": True, "chat": (1, size) if size else None}
            if ptr:
                w.visible, w.x, w.y = True, float(ptr[0]), float(ptr[1])
            return w.render()
        res = {}
        for size in ("nhỏ", "to"):
            blk, how = navmod._hover_block(scene(None), scene(size, T), T, T, D, Eyes.RING_MAX, alone=False)
            res[size] = (navmod._hover_still(scene(None), scene(size), box4, D)[0], bool(blk) and all(abs(a - b) <= 2 for a, b in zip(blk[1], box4)), how)
        ok(all(a and b for a, b, _ in res.values()), "nút trò chuyện hiện cạnh nút (vòng cách góc ~22 px / cách mép 2 px): khung nút dò được vẫn đúng là nút, "
           "nút «trở lại y hệt» (so khung nút, không so thứ bên ngoài)", res)
        wrong = {"chữ khác": draw_web_button(scene("nhỏ"), BOX, "Logon", False), "màu khác": draw_web_button(scene("to"), BOX, "Login", False, fill=(40, 160, 40)),
                 "chỉ 3 px trong mép nút đổi": cv2.rectangle(scene("nhỏ"), (BOX[2] - 2, BOX[1] + 20), (BOX[2], BOX[1] + 40), (255, 255, 255), -1)}
        res = {k: navmod._hover_still(scene(None), im, box4, D) for k, im in wrong.items()}
        ok(not any(v[0] for v in res.values()), "…nhưng chính NÚT đổi (chữ / màu / vài điểm ảnh sát mép trong) → vẫn từ chối, dù thứ bên cạnh được bỏ qua", res)
        first, final = [], []
        for size in ("nhỏ", "to"):
            for at in range(2, 14):
                got, w, n, tries = run(step=True, chat=(at, size), seed=at, ring=bool(at % 2))
                first.append(tries)
                final.append((size, at, bool(got) and on_target(w) and tries <= 2, tries))
        ok(all(x[2] for x in final), "nút trò chuyện (hai dạng) hiện ra ở BẤT CỨ lần chụp nào giữa lúc tìm thấy và lúc bấm → bấm đúng nút, đúng MỘT lần (tối đa một lần tìm lại)", final)
        ok(first.count(1) >= len(first) // 2, "…phần lớn không cần tìm lại (phép chứng minh tự bỏ qua thứ ngoài nút)", first)
        res = []
        for size in ("nhỏ", "to"):
            for at in (3, 6, 9):
                for kw in ({"careful": True}, {"buying": True}):
                    got, w, n, tries = run(step=True, box=TALL, chat=(at, size), seed=at, **kw)
                    res.append(got is False and w.clicks == [] and tries == 1 and n.miss == navmod.VANISHED + " (màn hình đã đổi)" and not used_hover(n))
        ok(all(res), "giai đoạn MUA (careful_ocr / nav.buying), cùng tình huống → từ chối y như cũ: không bấm, một lần đưa con trỏ, không tìm lại", res)

        # ---- stepexec: màn hình đổi giữa đường (nav.VANISHED), CHẮC CHẮN chưa bấm → tìm lại từ đầu, thử thêm ĐÚNG MỘT lần ----
        class Moved:
            """tap_at từ chối `bad` lần đầu (đích dời sang chỗ khác), `why` = lý do; `gone`: lần nhìn lại không còn thấy đích."""
            def __init__(self, bad=1, why=navmod.VANISHED + " (giả)", gone=False, money=False, sent=True):
                self.bad, self.why, self.gone, self.buying, self.tries, self.clicks, self.sent = bad, why, gone, money, [], 0, sent
                self.h, self.e, self.miss = self, self, None

            def send(self, cmd, wait=0.5):
                self.clicks += cmd == "click"
                return ("OK " + cmd) if cmd != "click" or self.sent else ""

            def wait_connected(self, t=1):
                return True

            def screenshot(self):
                return np.full((60, 60, 3), 40 * len(self.tries), np.uint8)

            def find_text(self, needle, img=None, **kw):
                return None if self.gone and self.tries else (100 + 200 * min(1, len(self.tries)), 50)

            def read_text(self, img=None, **kw):
                return "" if (self.gone and self.tries) or self.clicks else "Dich Login"

            def find_image(self, tmpl, img=None, need=0.9, near=None):
                p = None if (self.gone and self.tries) or self.clicks else self.find_text("")
                return p, 1.0 if p else 0.0

            def tap_at(self, x, y, click=False, verify=None, **kw):
                self.tries.append((x, y))
                self.miss = self.why if len(self.tries) <= self.bad else None
                return self.miss is None
        import base64
        pic = base64.b64encode(cv2.imencode(".png", make_screen()[150:200, 60:160])[1].tobytes()).decode()
        kinds = {"tap_text": {"type": "tap_text", "text": "Login"}, "tap_image": {"type": "tap_image", "image": pic},
                 "tap_if (chữ)": {"type": "tap_if", "text": "Login", "timeout": 0}, "tap_if (hình)": {"type": "tap_if", "text": "Khong co", "timeout": 0, "image": pic}}
        res = {}
        for name, st in kinds.items():
            a = Moved(); ra = stepexec.exec_step(a, dict(st), {})
            b = Moved(bad=9); rb_ = stepexec.exec_step(b, dict(st), {})
            res[name] = (ra[0] is True and a.clicks == 1 and a.tries == [(100, 50), (300, 50)], rb_[0] is False and b.clicks == 0 and len(b.tries) == 2, ra, rb_, a.tries, b.tries)
        ok(all(v[0] and v[1] for v in res.values()), "màn hình đổi giữa đường → tìm lại, bấm ở CHỖ MỚI đúng một lần; vẫn đổi → dừng sau lần thử thứ hai, không bấm (bốn kiểu bước)", res)
        res = {}
        for name, st in kinds.items():
            m = Moved(money=True); rm = stepexec.exec_step(m, dict(st), {})
            o = Moved(why="lý do khác (giả)"); ro = stepexec.exec_step(o, dict(st), {})
            res[name] = (rm[0] is False and m.clicks == 0 and len(m.tries) == 1, ro[0] is False and o.clicks == 0 and len(o.tries) == 1, rm, ro)
        ok(all(v[0] and v[1] for v in res.values()), "giai đoạn MUA, hoặc hỏng vì lý do khác → đúng một lần đưa con trỏ như cũ, không tìm lại", res)
        g1 = Moved(gone=True); r1 = stepexec.exec_step(g1, dict(kinds["tap_text"]), {})
        g2 = Moved(bad=0, sent=False); r2 = stepexec.exec_step(g2, dict(kinds["tap_text"]), {})
        ok(r1[0] is False and "(giả)" in r1[1] and len(g1.tries) == 1 and g1.clicks == 0 and r2[0] is False and r2[2] is True and g2.clicks == 1 and len(g2.tries) == 1,
           "tìm lại không thấy → giữ lý do gốc; cú bấm CÓ THỂ đã chạy (board im lặng) → không bao giờ thử lại (không bấm đôi)", (r1, r2, g1.tries, g2.clicks))
    finally:
        Nav.rng, Nav.gain, Nav.gain_sure = saved


def motion_tests():
    """Con trỏ trên nền CHUYỂN ĐỘNG (đơn hỏng 29-12: màn Home eFootball, băng quảng cáo đổi 32–41% màn hình ở MỌI ảnh) và đường tắt «chặng ghé»."""
    print("\n== 3c3. Nền chuyển động liên tục, viền con trỏ trên một ảnh, chặng ghé cạnh đích, giai đoạn MUA giữ nguyên ==")
    saved = Nav.rng, Nav.gain, Nav.gain_sure, Nav.tune
    Nav.rng = random.Random(1229)
    BAND = (300, 830)                                  # băng chuyển động: 40% màn hình; các đích «tĩnh» nằm ngoài nó
    BOTH = {"far": (1.1, 9), "near": (1.1, 9)}         # tỉ lệ di đã chắc (FakeHands: ~1,1 px/đơn vị)

    def moving(w, band=BAND):
        """Nền trong `band` khác hẳn nhau ở MỌI ảnh (trôi + đổi sáng), không có hai ảnh liền nhau nào giống nhau."""
        y0, y1 = band
        rng = np.random.default_rng(5)
        tex = np.zeros((y1 - y0, 2 * W, 3), np.uint8)
        for _ in range(70):
            x, y = int(rng.integers(0, 2 * W - 60)), int(rng.integers(0, max(1, y1 - y0 - 60)))
            cv2.rectangle(tex, (x, y), (x + int(rng.integers(60, 260)), y + int(rng.integers(40, 200))), tuple(int(c) for c in rng.integers(20, 255, 3)), -1)
        still = w.render

        def render():
            k = w.shots + 1
            band_now = np.roll(tex, k * 97, axis=1)[:, :W].astype(np.int16) + (60 if k % 2 else -60)
            w.base[y0:y1] = np.clip(band_now, 0, 255).astype(np.uint8)
            return still()
        w.render = render

    def disc(img, x, y, ring):
        cv2.circle(img, (int(x), int(y)), R, (120, 120, 120), -1)
        if ring:
            cv2.circle(img, (int(x), int(y)), R + 8, RING_BGR, 6)

    def start(target, seed=1, ring=True, tuned=True, band=None, buying=False, extra=None, **kw):
        n, w = rig(clock=False, **kw)
        n.rng, w.rnd, w.ring = random.Random(seed), random.Random(seed), ring
        if ring:
            n.e.use_ring("green")
        n.gain, n.gain_sure, n.tune = (1.1, 1.1, dict(BOTH)) if tuned else (None, None, None)
        n.buying = buying
        if band:
            moving(w, band)
        if extra:
            draw, rr = w.render, random.Random(seed * 31)

            def render():
                img = draw()
                extra(img, w.shots, rr)
                return img
            w.render = render
        return n, w

    def off(w, t):
        return [c for c in w.clicks if abs(c[0] - t[0]) > 14 or abs(c[1] - t[1]) > 14]

    try:
        # --- Eyes.ring_points: nhận vòng viền trên MỘT ảnh ---
        n, w = start((0, 0), band=BAND)
        # Mỗi chỗ xem 24 ảnh (nền băng khác nhau): vòng KHÔNG dính mảng nền nào cùng màu viền thì phải thấy; dính (một miếng xanh lục trôi qua dưới viền)
        # thì được phép không thấy — nhưng không bao giờ được chỉ ra chỗ khác.
        spots = [(120, 1200), (400, 560), (200, 700), (640, 330), (92, 382)]
        yy, xx = np.mgrid[0:H, 0:W]
        blind, wrong, seen, merged = [], [], 0, 0
        for w.x, w.y in spots:
            rim = (np.hypot(xx - w.x, yy - w.y) >= R - 1) & (np.hypot(xx - w.x, yy - w.y) <= R + 14)
            for _ in range(24):
                k, w.visible = w.shots, False
                hsv = cv2.cvtColor(w.render(), cv2.COLOR_BGR2HSV)
                w.shots, w.visible = k, True
                same_hue = bool((cv2.inRange(hsv, (44, 80, 80), (68, 255, 255))[rim] > 0).any())
                f = n.e.ring_points(w.render())
                seen, merged = seen + bool(f), merged + same_hue
                if len(f) > 1 or any(_d(q, (w.x, w.y)) > 2 for q in f):
                    wrong.append(((w.x, w.y), k, f))
                if not f and not same_hue:
                    blind.append(((w.x, w.y), k))
        ok(blind == [] and wrong == [] and seen >= 90, "viền con trỏ thấy được trên MỘT ảnh: nền tĩnh, giữa băng chuyển động, đè lên icon — %d/120 ảnh (lệch ≤ 2 px); %d ảnh"
           " có miếng nền cùng màu dính vào viền thì có thể không thấy, không bao giờ chỉ sai chỗ" % (seen, merged), (blind, wrong, seen))
        img = make_screen()
        cv2.circle(img, (200, 600), R + 9, RING_BGR, -1)                                          # nút tròn đặc màu viền
        cv2.rectangle(img, (400, 580), (456, 636), RING_BGR, 6)                                   # khung vuông
        cv2.ellipse(img, (600, 600), (R + 8, R + 8), 0, 0, 300, RING_BGR, 6)                      # vòng hở
        cv2.circle(img, (200, 800), 2 * (R + 8), RING_BGR, 6)                                     # vòng to gấp đôi
        cv2.circle(img, (400, 800), 12, RING_BGR, 4)                                              # vòng nhỏ
        cv2.circle(img, (600, 800), R + 8, (110, 110, 110), 6)                                    # vòng xám
        ok(n.e.ring_points(img) == [], "nút tròn đặc, khung vuông, vòng hở, vòng to / nhỏ hơn, vòng khác màu → không phải con trỏ", n.e.ring_points(img))
        plain = rig()[0]
        ok(plain.e.ring_points(w.render()) == [] and n.e.ring_points(None) == [], "máy chưa bật viền → không dùng cách này")

        # --- băng chuyển động 40% màn hình, đích ở phần TĨNH (đúng cảnh đơn hỏng) ---
        static = [(520, 1150), (186, 180), (650, 1000), (375, 1240), (110, 950), (600, 200)]
        for tuned in (True, False):
            res = []
            for k, t in enumerate(static):
                n, w = start(t, seed=k, tuned=tuned, band=BAND)
                got = n.tap_at(*t)
                res.append((got, off(w, t), w.shots, w.homes))
            ok(all(r[0] and not r[1] for r in res) and max(r[2] for r in res) <= 20,
               "băng chuyển động 40%% màn hình, đích ở phần tĩnh, %s: bấm trúng %d/%d" % ("tỉ lệ di đã chắc" if tuned else "máy chưa học tỉ lệ", sum(bool(r[0]) for r in res), len(res)), res)

        # --- ĐÚNG lỗi 23:41: thêm ảnh chụp chậm hơn lệnh di (ảnh đầu sau mỗi lệnh thấy con trỏ mới đi 77% quãng — đo thật (636, 588) rồi (636, 610)).
        # Bản 6023d30: bước «đứng yên» trượt → làm mới ảnh nền mù trong băng, «0 cặp vệt» lặp tới hết 34 lần nhìn (3/6 đích).
        def lagging(w, part=0.77):
            draw, st = w.render, {"to": (w.x, w.y), "at": (w.x, w.y)}

            def render():
                to = (w.x, w.y)
                a = st["at"]
                st["at"] = to if to == st["to"] else (a[0] + (to[0] - a[0]) * part, a[1] + (to[1] - a[1]) * part)
                st["to"] = to
                w.x, w.y = st["at"]
                try:
                    return draw()
                finally:
                    w.x, w.y = to
            w.render = render
        for band in (BAND, None):
            res = []
            for k, t in enumerate(static):
                n, w = start(t, seed=k, band=band)
                lagging(w)
                got = n.tap_at(*t)
                res.append((got, off(w, t), w.shots, n.miss))
            ok(all(r[0] and not r[1] for r in res) and max(r[2] for r in res) <= 20,
               "ảnh chậm hơn lệnh di%s: chờ con trỏ lướt nốt rồi mới xét «đứng yên», bấm trúng %d/%d, nhiều nhất %d lần chụp"
               % (" + băng chuyển động (đơn hỏng 29-12 23:41)" if band else "", sum(bool(r[0]) for r in res), len(res), max(r[2] for r in res)), res)
        n, w = start(static[0])                             # vật trôi MÃI theo đúng hướng lệnh không được coi là «đang lướt nốt» vô hạn
        draw_, st_ = w.render, [0]

        def creep():
            st_[0] += 1
            x, w.x = w.x, w.x + 9 * st_[0]
            try:
                return draw_()
            finally:
                w.x = x
        w.render = creep
        ok(n.tap_at(*static[0]) is False and w.clicks == [], "con trỏ (hay vật giống nó) trôi mãi không đứng yên → KHÔNG bấm", w.clicks)

        # --- băng chuyển động ở NGAY đích: trúng, hoặc không bấm ---
        inside = [(400, 560), (200, 700), (600, 450), (330, 380)]
        res = []
        for k, t in enumerate(inside):
            n, w = start(t, seed=k, band=BAND)
            res.append((n.tap_at(*t), off(w, t)))
        ok(not any(r[1] for r in res) and all(r[0] for r in res), "nền chuyển động ở cả chỗ đích: con trỏ có viền vẫn tới đúng, không cú bấm nào lệch", res)
        n, w = start(inside[0], band=BAND)
        got = n.tap_at(*inside[0], verify=lambda im: False)
        ok(got is False and w.clicks == [], "…hàm kiểm không thấy thứ cần bấm (đã trôi đi) → KHÔNG bấm", (got, w.clicks))
        res = []
        for k, t in enumerate(static + inside):
            n, w = start(t, seed=k, ring=False, band=BAND)
            res.append((n.tap_at(*t), off(w, t)))
        ok(not any(r[1] for r in res), "máy KHÔNG viền màu trên nền đó: có thể không bấm được (%d/%d), nhưng không cú nào lệch" % (sum(bool(r[0]) for r in res), len(res)), res)
        n, w = start(static[0], band=BAND, visible=False)
        ok(n.tap_at(*static[0]) is False and w.clicks == [], "nền chuyển động mà con trỏ không hiện → KHÔNG bấm", w.clicks)

        # --- vật lạ giống con trỏ, kể cả mang viền, nhắm vào chặng ghé ---
        def late(t, k0):  return lambda img, k, rr, ring: disc(img, *t, ring) if k >= k0 else None

        def hop(t, _):                                            # nhảy qua lại đích <-> chỗ cách đích ~99 px (đúng cỡ chặng ghé), có lúc đứng yên
            at = [t]

            def f(img, k, rr, ring):
                if rr.random() < 0.6:
                    a = rr.uniform(0, 6.28)
                    at[0] = t if at[0] != t else (t[0] + 99 * math.cos(a), t[1] + 99 * math.sin(a))
                disc(img, *at[0], ring)
            return f

        def ease(t, k0):                                          # lao từ phía góc về đích rồi đỗ — cùng hướng với con trỏ
            return lambda img, k, rr, ring: disc(img, 55 + (t[0] - 55) * (1 - 0.4 ** max(0, k - k0)), 55 + (t[1] - 55) * (1 - 0.4 ** max(0, k - k0)), ring)

        def orbit(t, k0):
            return lambda img, k, rr, ring: disc(img, t[0] + 99 * math.cos(k * 1.3) * (k % 3 > 0), t[1] + 99 * math.sin(k * 1.3) * (k % 3 > 0), ring)
        bad, hits, runs = [], 0, 0
        for hidden in (False, True):
            for ring in (True, False):
                for name, make in (("hiện muộn", late), ("nhảy quanh đích", hop), ("lao tới rồi đỗ", ease), ("chạy vòng", orbit)):
                    for k in range(3):
                        t = ((520, 1000), (240, 820), (600, 380))[k]
                        f = make(t, 2 + k)
                        n, w = start(t, seed=k, extra=lambda img, s, rr, f=f, ring=ring: f(img, s, rr, ring), visible=not hidden)
                        got = n.tap_at(*t)
                        runs += 1
                        hits += bool(got)
                        if off(w, t) or (hidden and w.clicks):
                            bad.append((name, hidden, ring, t, w.clicks))
        ok(bad == [], "vật giống con trỏ (có / không viền) hiện muộn, nhảy, lao tới, chạy vòng; con trỏ thật hiện / ẩn: KHÔNG cú bấm nào lệch (%d/%d lượt bấm được)" % (hits, runs), bad)

        # --- vật mang viền TRÔI CÙNG HƯỚNG mọi lệnh di nhưng quãng thất thường, con trỏ thật ẩn: đúng nhịp của máy mới được tính (Nav._paced) ---
        def follower(t, seed, tuned):
            n, w = start(t, seed=seed, tuned=tuned, visible=False)
            rr, at, mv, home, draw_ = random.Random(seed + 77), [0.0, 0.0], n.h.move, n.h.do, w.render

            def move(dx, dy):
                q = at[2] if len(at) > 2 else 1.0                  # các nhịp giữa hai lần chụp trôi cùng một tỉ lệ
                at[0], at[1] = min(W - 40.0, max(40.0, at[0] + dx * q)), min(H - 40.0, max(40.0, at[1] + dy * q))
                return mv(dx, dy)

            def render():
                img = draw_()
                disc(img, at[0], at[1], True)
                at[2:] = [rr.uniform(0.5, 0.8) if w.shots % 2 else rr.uniform(1.42, 1.8)]
                return img
            n.h.move, w.render = move, render
            n.h.do = lambda c, **k: (at.__setitem__(slice(0, 2), [0.0, 0.0]) if c == "home" else None, home(c))[1]
            return n, w
        hits = []
        for k in range(12):
            n, w = follower(static[k % len(static)], k, True)
            n.tap_at(*static[k % len(static)])
            hits += w.clicks
        ok(hits == [], "vật trôi cùng hướng lệnh di, quãng sai nhịp của máy, con trỏ thật ẩn → KHÔNG bấm (12 lượt)", hits)
        n, _ = start((0, 0))
        k3 = (n._paced((1.1, 1.0), (84, 0), 1.2), n._paced((1.1, 1.0), (84, 0), 1.3), n._paced((1.1, 1.0), (30, 0), 1.3), n._paced(None, (84, 0), 1.3))
        n.tune = {"near": (1.32, 5)}
        ok(k3 == (True, False, True, True) and n._paced((1.1, 1.0), (84, 0), 1.3) and not n._paced((1.1, 1.0), (300, 0), 1.5),
           "đúng nhịp = lệch ≤ 25% tỉ lệ đã nhớ; tỉ lệ mới lặp lại 5 lần liền (vừa đổi tốc độ con trỏ) cũng nhận; nhịp quá ngắn / chưa học → không xét", k3)

        # --- phép thử tại đích trượt một lần (lệnh «nhích đi» đầu tiên bị rớt) → phải đạt HAI lần liền mới bấm ---
        res = []
        for k, t in enumerate(static[:3]):
            n, w = start(t, seed=k, tuned=False)
            cut = [0]

            def move(dx, dy, n=n, cut=cut, mv=n.h.move):
                if not cut[0] and n.trace and n.trace[-1].endswith("nhịp)") and max(abs(dx), abs(dy)) >= 60 and _d(eval(n.trace[-1].split("vệt=[")[1].split("]")[0]), t) <= 14:
                    cut[0] = 1
                    return "OK move"                              # board báo xong nhưng con trỏ không nhúc nhích
                return mv(dx, dy)
            n.h.move = move
            got = n.tap_at(*t)
            res.append((got, cut[0], off(w, t), len(w.clicks), sum("phép thử đi–về: nhích" in x for x in n.trace), sum("từng trượt" in x for x in n.trace)))
        ok(all(r[0] and r[1] and not r[2] and r[3] == 1 and r[4] == 3 and r[5] == 1 for r in res),
           "phép thử tại đích từng trượt một lần → làm đủ hai lần đạt nữa rồi mới bấm, đúng một cú", res)

        # --- con trỏ TẮT HẲN đúng lúc vào đích (lệnh cuối bị rớt), một lần nhìn không thấy gì, rồi vật giống nó hiện ra ngay đích ---
        res = []
        for k, t in enumerate(static):
            for tuned in (True, False):
                late_at = [None]
                n, w = start(t, seed=k, tuned=tuned, extra=lambda img, s, rr, t=t, a=late_at: disc(img, *t, True) if a[0] is not None and s >= a[0] else None)

                def move(dx, dy, n=n, w=w, a=late_at, mv=n.h.move):
                    if a[0] is None and n.trace and ("tới chỗ ghé" in n.trace[-1] or "nhích" in n.trace[-2:][0] and "xác nhận" in n.trace[-1]):
                        a[0], w.visible = w.shots + 2, False       # đã đi ra + đứng yên xong: đây là lệnh vào đích
                    return "OK move" if a[0] is not None else mv(dx, dy)
                n.h.move = move
                n.tap_at(*t)
                res.append((late_at[0] is not None, list(w.clicks)))
        ok(all(r[0] and not r[1] for r in res), "con trỏ tắt hẳn trên đường vào đích, vật có viền hiện ra ngay đích → làm lại phép thử, KHÔNG bấm (%d lượt)" % len(res), res)

        # --- lệnh di bị rớt một phần ---
        for ring, band in ((True, None), (True, BAND), (False, None)):
            bad, hits = [], 0
            for k in range(8):
                t = static[k % len(static)]
                n, w = start(t, seed=k, ring=ring, band=band)
                w.partial = 0.15
                hits += bool(n.tap_at(*t))
                bad += off(w, t)
            ok(bad == [] and hits >= 7, "rớt 15%% lệnh di (%s%s): không cú nào lệch, bấm được %d/8" % ("có viền" if ring else "không viền", ", nền chuyển động" if band else "", hits), bad)

        # --- chặng ghé: ít lần nhìn hơn, vẫn đủ «đi theo – đứng yên – vào đích» ---
        t = (520, 1000)
        fast, w1 = start(t); fast.tap_at(*t)
        slow, w2 = start(t); slow.tune = None; slow.tap_at(*t)
        ok(w1.clicks and w2.clicks and not off(w1, t) and w1.shots < w2.shots and any("chỗ ghé" in x for x in fast.trace) and any("về" in x for x in fast.trace),
           "tỉ lệ di đã chắc → ghé chỗ trống cạnh đích rồi vào: %d lần chụp (chưa chắc: %d), vẫn bấm đúng MỘT lần" % (w1.shots, w2.shots), (fast.trace, w1.clicks))
        n, w = start(t); w.gain = 1.5                              # người dùng vừa đổi «tốc độ con trỏ»: tỉ lệ đã nhớ sai
        got = n.tap_at(*t)
        ok(not off(w, t) and got, "tỉ lệ đã nhớ sai (máy đi nhanh gấp rưỡi) → không bấm lệch, tự đo lại rồi tới đích", (got, w.clicks, n.trace[-4:]))
        n.tune = None
        for v in (1.0, 1.05): n._learn_tune((300, 200), v)
        a = n.tune["far"][1]
        n._learn_tune((300, 200), 1.5)
        ok(a == 2 and n.tune["far"] == (1.5, 1) and n._tuned() is None, "tỉ lệ xa / gần chỉ được dùng khi đủ số lần LIỀN đo khớp; lệch → đếm lại từ đầu", n.tune)

        # --- con trỏ vừa được cất về góc (Hands.at_corner) ---
        naps = []

        def homes(corner, buying):
            n, w = start(t, buying=buying)
            n.h.at_corner = lambda rest=0.3: corner
            del naps[:]
            navmod.time.sleep = lambda s: naps.append(s)
            try:
                n.tap_at(*t)
            finally:
                navmod.time.sleep = lambda s: None
            return w.homes, Nav.PRE_SETTLE in naps
        ok(homes(True, False) == (1, False) and homes(False, False) == (2, True) and homes(True, True) == (2, True),
           "con trỏ đã nằm yên ở góc → ghim MỘT lần, không chờ thêm; chưa chắc, hoặc giai đoạn MUA → như cũ")

        # --- giai đoạn MUA: trình tự lệnh / nghỉ / chụp y như trước, bất kể mọi thứ mới ---
        def log(buying, tune=None, corner=False, band=None, spy=None):
            n, w = start(t, seed=3, buying=buying, band=band)
            n.tune = tune
            if corner:
                n.h.at_corner = lambda rest=0.3: True
            out, mv, do, shot = [], n.h.move, n.h.do, n.e.screenshot
            n.h.move = lambda dx, dy: (out.append((dx, dy)), mv(dx, dy))[1]
            n.h.do = lambda c, **k: (out.append(c), do(c))[1]
            n.e.screenshot = lambda: (out.append("chụp"), shot())[1]
            if spy is not None:
                n.e.ring_points = lambda im: (spy.append(1), [])[1]
            navmod.time.sleep = lambda s: out.append(s)
            try:
                n.tap_at(*t)
            finally:
                navmod.time.sleep = lambda s: None
            return out, n.tune
        spy = []
        base, _ = log(True)
        ok(base == PINNED, "giai đoạn MUA: đúng trình tự lệnh + quãng nghỉ + lần chụp đã ghim (bản 6023d30)", base)
        same = [log(True, tune=dict(BOTH), corner=True, spy=spy), log(True, tune=None, corner=True)]
        ok(all(s[0] == base for s in same) and spy == [] and same[0][1] == BOTH and same[1][1] is None,
           "giai đoạn MUA: tỉ lệ xa / gần, chỗ ghé, góc đã cất, nhận viền trên một ảnh đều KHÔNG được dùng (và không học thêm)", spy)
        ok(log(True, tune=dict(BOTH), band=BAND)[0] == log(True, band=BAND)[0], "giai đoạn MUA trên nền chuyển động: cũng y như cũ")
    finally:
        Nav.rng, Nav.gain, Nav.gain_sure, Nav.tune = saved
        navmod.time.sleep = lambda s: None


def _d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


# Trình tự của MỘT cú bấm trong giai đoạn mua, ghi từ bản 6023d30 (trước đợt làm nhanh con trỏ 30-12): lệnh, quãng nghỉ (giây), lần chụp.
PINNED = ["home", 0.1, "home", 0.1, 0.15, 0.25, "chụp", (50, 50), 0.15, "chụp",
          (110, 110), 0.1, (110, 110), 0.1, (31, 110), 0.1, (3, 110), 0.1, (0, 45), 0.1, 0.15, "chụp",
          (110, 110), 0.1, (52, 110), 0.1, (5, 110), 0.1, (0, 49), 0.1, 0.15, "chụp",
          (-60, 60), 0.15, "chụp", 0.15, "chụp", (60, -60), 0.1, 0.15, "chụp"]


def main():
    Nav.MISS_DIR = tempfile.mkdtemp(prefix="ipf-tap-miss-")     # lần bấm hỏng trong test không ghi vào app/data/ thật
    Nav.rng = random.Random(20261125)           # hướng nhích thử chọn ngẫu nhiên: cố định hạt giống để test lặp lại được (bài quét tự đổi nhiều ca)
    DEFAULT_RELOOK = Nav.RELOOK                 # giá trị mặc định của app (các bài decoy tắt tạm, bài «lướt dở» dùng lại đúng giá trị này)
    print("\n== 1. So ảnh nền: thấy con trỏ ở MỌI nền ==")
    e = Eyes.__new__(Eyes)
    base = make_screen()
    ok(Eyes.pointer_size(base) == 38 and Eyes.pointer_size(np.zeros((2436, 1125, 3), np.uint8)) == 57, "cỡ con trỏ theo loại màn hình (×2 → 38px, ×3 → 57px)")
    cases = {"nền trắng trống": (400, 660), "đè lên tiêu đề đen": (150, 178), "đè lên chữ của một dòng": (230, 344),
             "sát icon tròn màu": (140, 342), "ngay trên chấm xám đứng yên": (606, 252), "gần mép phải": (725, 700)}
    for name, (x, y) in cases.items():
        blobs = e.pointer_blobs(base, draw_pointer(base, x, y))
        hit = [b for b in blobs if abs(b[0] - x) <= 4 and abs(b[1] - y) <= 4]
        ok(len(blobs) == 1 and len(hit) == 1, "%s (%d,%d)" % (name, x, y), blobs)
    old = e.find_pointer(draw_pointer(base, 140, 342))
    ok(old is None or abs(old[0] - 140) > 6 or abs(old[1] - 342) > 6, "(cách cũ «tìm chấm xám» KHÔNG thấy con trỏ nằm sát icon — lý do phải so ảnh)", old)
    ok(e.pointer_blobs(base, base) == [], "không có con trỏ → không báo gì")
    clock = base.copy()
    cv2.putText(clock, "12:59", (330, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 0, 0), 2)
    ok(e.pointer_blobs(base, clock) == [], "đồng hồ đổi phút không bị nhận nhầm là con trỏ")
    ok(e.pointer_blobs(base, draw_pointer(clock, 300, 900)) and len(e.pointer_blobs(base, draw_pointer(clock, 300, 900))) == 1, "đồng hồ đổi + con trỏ → vẫn chỉ thấy con trỏ")
    ok(e.pointer_blobs(base, draw_pointer(base, 8, 8), ignore=[(0, 0, 26, 26)]) == [], "phần tư con trỏ ghim ở góc bị bỏ qua")
    ok(e.pointer_blobs(base, np.zeros((100, 100, 3), np.uint8)) == [], "ảnh nền khác cỡ → bỏ, không lỗi")

    print("\n== 1a. Con trỏ trên một DÒNG CHỮ LINK đổi màu khi rê tới (:hover của trang web) ==")
    # Đo thật (my.konami.net, iPhone 8 xoay ngang): con trỏ vào link «Log In with Another KONAMI ID» thì cả dòng chữ đổi xanh → xám,
    # con trỏ vẫn vẽ ở giữa. Trước đây vệt «chữ đổi màu + con trỏ» không tách được (bấm hỏng hết 34 lần nhìn) và mẩu chữ «Log» ở đầu
    # link còn bị nhận nhầm là một con trỏ đứng yên.
    lk = np.full((1334, 750, 3), 255, np.uint8)
    txt = np.full((60, 760, 3), 255, np.uint8)
    cv2.putText(txt, "Log In with Another KONAMI ID", (5, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (243, 150, 66), 1, cv2.LINE_AA)  # xanh (BGR), nét ~2–3px như chữ thật
    lk[300:1060, 230:290] = cv2.rotate(txt, cv2.ROTATE_90_CLOCKWISE)
    hov = lk.copy()
    blue = (np.abs(hov.astype(int) - (243, 150, 66)).sum(axis=2) < 120)
    hov[blue] = (110, 110, 110)                                                                   # chữ đổi sang xám khi :hover
    for (px, py) in ((262, 668), (262, 420), (262, 900)):
        blobs = e.pointer_blobs(lk, draw_pointer(hov, px, py))
        ok(len(blobs) == 1 and abs(blobs[0][0] - px) <= 6 and abs(blobs[0][1] - py) <= 6,
           "link :hover đổi màu cả dòng, con trỏ ở (%d,%d) → tách được đúng MỘT con trỏ (nét chữ bị bỏ)" % (px, py), blobs)
    ok(e.pointer_blobs(lk, hov) == [], "chỉ có chữ đổi màu (không có con trỏ) → không thấy con trỏ nào (mẩu chữ không bị nhận nhầm)",
       e.pointer_blobs(lk, hov))
    bold = np.full((60, 760, 3), 255, np.uint8)
    cv2.putText(bold, "Log In with Another KONAMI ID", (5, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.25, (243, 150, 66), 2, cv2.LINE_AA)
    lb = np.full((1334, 750, 3), 255, np.uint8); lb[300:1060, 230:290] = cv2.rotate(bold, cv2.ROTATE_90_CLOCKWISE)
    hb = lb.copy(); hb[(np.abs(hb.astype(int) - (243, 150, 66)).sum(axis=2) < 120)] = (110, 110, 110)
    got_b = e.pointer_blobs(lb, draw_pointer(hb, 262, 668))
    ok(len(got_b) <= 1 and all(abs(b[0] - 262) <= 6 and abs(b[1] - 668) <= 6 for b in got_b),
       "chữ đậm hơn: không bao giờ báo SAI chỗ (tách được thì đúng chỗ, không chắc thì không báo)", got_b)

    found_bar, wrong_bar = [], []
    for th in (3, 6, 9, 11, 14):                     # con trỏ chạm một THANH đổi màu (nét dày / mảnh)
        bb = np.full((1334, 750, 3), 255, np.uint8)
        cb = bb.copy(); cv2.rectangle(cb, (300, 600), (300 + 55, 600 + th), (200, 120, 40), -1)
        got = e.pointer_blobs(bb, draw_pointer(cb, 330, 600 + th + 14))
        near = [b for b in got if abs(b[0] - 330) <= 6 and abs(b[1] - (600 + th + 14)) <= 6]
        if len(got) == 1 and near: found_bar.append(th)
        if len(got) == 1 and not near: wrong_bar.append((th, got))
    # trước bản sửa: tách được ở 3/6/9px, 11/14px thì không báo (không sai chỗ) — bản mới không được lùi
    ok({3, 6, 9} <= set(found_bar), "con trỏ chạm một thanh đổi màu dày 3/6/9px → vẫn tách được như trước", found_bar)
    ok(not wrong_bar, "thanh đổi màu dày 3–14px: không bao giờ báo con trỏ SAI chỗ", wrong_bar)

    print("\n== 1b. Con trỏ nằm LẪN trong một vệt thay đổi to hơn nó (ảnh chụp từ iPhone thật + dựng lại) ==")
    fx = lambda n: cv2.imread(os.path.join(HERE, "fixtures", n + ".png"))
    aref = fx("alert_ref")                          # hàng nút «Để sau | Cài đặt» của hộp thoại hệ thống, iPhone 8 / iOS 16
    ok(aref is not None and e.pointer_blobs(aref, aref) == [], "ảnh thật: hàng nút hộp thoại, chưa có con trỏ → không báo gì")
    for fn, want, what in (("alert_in", (145, 65), "con trỏ nằm GIỮA nút đang bị iOS tô sẫm"),
                           ("alert_edge", (149, 37), "con trỏ vừa chạm mép trên của nút (nút đã sẫm)")):
        got = e.pointer_blobs(aref, fx(fn))
        ok(len(got) == 1 and abs(got[0][0] - want[0]) <= 5 and abs(got[0][1] - want[1]) <= 5, "ảnh thật: %s → vẫn ĐO được vị trí con trỏ" % what, got)
    # Trang WEB: nút đổi màu khi con trỏ rê tới (:hover). Ảnh thật — nút «Login» 932×92px của trang đăng nhập my.konami.net trên iPhone 8
    # đang xoay NGANG (cắt riêng vùng nút): nút đổi từ đỏ sang trắng, chữ trên nút đổi từ trắng sang xám.
    wref = fx("web_hover_ref")
    ok(wref is not None and Eyes.pointer_size(wref) == 38 and Eyes.pointer_size(np.zeros((750, 1334, 3), np.uint8)) == 38
       and Eyes.pointer_size(np.zeros((1125, 2436, 3), np.uint8)) == 57,
       "cỡ con trỏ không đổi khi ảnh chụp nằm NGANG (iPhone 8: 1334×750 vẫn là máy ×2; máy ×3 nằm ngang vẫn là ×3)")
    for fn, want, what in (("web_hover_in", (403, 55), "con trỏ nằm trong nút vừa đổi từ đỏ sang trắng"),
                           ("web_hover_text", (550, 55), "con trỏ đè lên CHỮ của nút (chữ cũng đổi màu)")):
        got = e.pointer_blobs(wref, fx(fn))
        ok(len(got) == 1 and abs(got[0][0] - want[0]) <= 6 and abs(got[0][1] - want[1]) <= 6, "ảnh thật (web): %s → vẫn ĐO được vị trí con trỏ" % what, got)
    ok(e.pointer_blobs(wref, fx("web_hover_none")) == [], "ảnh thật (web): nút đang đổi màu mà KHÔNG có con trỏ → không báo gì (chữ đổi màu không bị nhận nhầm là con trỏ)",
       e.pointer_blobs(wref, fx("web_hover_none")))
    # Bước «bấm vào chữ» đưa con trỏ tới ĐÚNG GIỮA CHỮ của nút → con trỏ đè lên chữ đang đổi màu vẫn phải đo được ở mọi vị trí
    # (vẽ con trỏ lên ảnh thật của nút đang đổi màu; chữ «Login» nằm quanh x=519, y=59 của ảnh cắt).
    whover = fx("web_hover_none")

    def dot(img, x, y):
        out, mask = img.copy(), np.zeros(img.shape[:2], np.uint8)
        cv2.circle(mask, (x, y), R, 255, -1)
        out[mask > 0] = (img.astype(np.float32) * 0.45 + 70 * 0.55).astype(np.uint8)[mask > 0]
        return out
    missed = []
    for y in (40, 50, 58, 66, 76):
        for x in range(430, 610, 5):
            got = e.pointer_blobs(wref, dot(whover, x, y))
            if not (len(got) == 1 and abs(got[0][0] - x) <= 6 and abs(got[0][1] - y) <= 6):
                missed.append((x, y, got))
    ok(not missed, "ảnh thật (web): con trỏ đè lên chữ «Login» đang đổi màu — đo đúng ở cả 180 vị trí quét quanh chữ", missed[:6])

    def tinted(img, box, by=-19):
        out = img.copy()
        x0, y0, x1, y1 = box
        out[y0:y1, x0:x1] = np.clip(out[y0:y1, x0:x1].astype(np.int16) + by, 0, 255).astype(np.uint8)
        return out
    btn = (380, 720, 660, 840)
    ok(e.pointer_blobs(base, tinted(base, btn)) == [], "nút bị tô sẫm mà KHÔNG có con trỏ bên trong → không báo gì")
    got = e.pointer_blobs(base, draw_pointer(tinted(base, btn), 520, 780))
    ok(len(got) == 1 and abs(got[0][0] - 520) <= 4 and abs(got[0][1] - 780) <= 4, "dựng lại: con trỏ trong nút bị tô sẫm → đo được", got)
    got = e.pointer_blobs(base, draw_pointer(tinted(base, btn, by=22), 430, 800))
    ok(len(got) == 1 and abs(got[0][0] - 430) <= 4 and abs(got[0][1] - 800) <= 4, "nút được tô SÁNG lên (giao diện tối) cũng vậy", got)
    hand = draw_pointer(base, 400, 660)
    cv2.line(hand, (400, 660), (470, 628), (0, 140, 255), 3)                   # kim giây (mảnh) chạy ngang qua con trỏ
    cv2.line(hand, (400, 660), (368, 700), (30, 30, 30), 5)
    plain = e.pointer_blobs(base, hand)
    ok(len(plain) == 1 and abs(plain[0][0] - 400) <= 6 and abs(plain[0][1] - 660) <= 6, "con trỏ dính vào NÉT MẢNH đang chuyển động (kim đồng hồ) → vẫn tách ra được", plain)
    # nút NHỎ bị tô (60×60): riêng con trỏ đã chiếm 1/3 nút — vẫn phải đo được
    small = (300, 600, 360, 660)
    hits = 0
    for (x, y) in ((318, 618), (330, 630), (342, 640), (320, 642), (345, 620)):
        got = e.pointer_blobs(base, draw_pointer(tinted(base, small), x, y))
        hits += int(len(got) == 1 and abs(got[0][0] - x) <= 5 and abs(got[0][1] - y) <= 5)
    ok(hits == 5 and e.pointer_blobs(base, tinted(base, small)) == [], "nút NHỎ (60×60) bị tô sẫm: đo được con trỏ ở 5/5 vị trí; không có con trỏ thì không báo gì", hits)
    frame = base.copy()                             # vùng tô KHÔNG đặc (một cái khung rỗng) + một mảnh tròn sẫm dính vào khung
    ring = np.zeros(base.shape[:2], np.uint8)
    cv2.rectangle(ring, (180, 215), (480, 295), 255, 14)
    frame[ring > 0] = np.clip(frame[ring > 0].astype(np.int16) - 19, 0, 255).astype(np.uint8)
    cv2.circle(frame, (330, 222), 19, (70, 70, 70), -1)
    ok(e.pointer_blobs(base, frame) == [], "vùng đổi đều nhưng RỖNG ruột (không phải một cái nút đặc) → không soi tìm con trỏ trong đó", e.pointer_blobs(base, frame))
    badge = tinted(base, btn)                       # trong nút bị tô có một mảnh đổi KHÁC nhưng không đúng cỡ con trỏ (nhãn dài)
    cv2.rectangle(badge, (430, 760), (560, 800), (60, 60, 200), -1)
    ok(e.pointer_blobs(base, badge) == [], "mảnh đổi khác trong nút mà KHÔNG đúng cỡ con trỏ (một cái nhãn dài) → không nhận", e.pointer_blobs(base, badge))

    # nút LỚN của trang web (dài gần hết màn hình) đổi màu nền VÀ màu chữ khi con trỏ rê tới
    def web_button(img, box, hover, text="Log In with Another KONAMI ID", lines=1):
        out = img.copy()
        x0, y0, x1, y1 = box
        cv2.rectangle(out, (x0, y0), (x1 - 1, y1 - 1), (255, 255, 255) if hover else (40, 30, 170), -1)
        for k in range(lines):
            cv2.putText(out, text, (x0 + 24, y0 + 44 + 34 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (90, 90, 90) if hover else (255, 255, 255), 3)
        return out
    wide = (25, 1000, 725, 1100)                    # 700×100 = 70.000px ≈ 62 lần diện tích con trỏ (trên giới hạn cũ 60 lần)
    wbase = web_button(base, wide, False)
    got = e.pointer_blobs(wbase, draw_pointer(web_button(base, wide, True), 600, 1052))
    ok(len(got) == 1 and abs(got[0][0] - 600) <= 4 and abs(got[0][1] - 1052) <= 4, "nút web LỚN đổi cả màu nền lẫn màu chữ: con trỏ ở chỗ trống của nút → đo được", got)
    got = e.pointer_blobs(wbase, draw_pointer(web_button(base, wide, True), 200, 1040))
    ok(len(got) == 1 and abs(got[0][0] - 200) <= 6 and abs(got[0][1] - 1040) <= 6, "…con trỏ đè lên dòng chữ dài của nút → vẫn đo được (nét chữ mảnh bị bào bỏ)", got)
    ok(e.pointer_blobs(wbase, web_button(base, wide, True)) == [], "…nút đổi màu mà không có con trỏ → không báo gì", e.pointer_blobs(wbase, web_button(base, wide, True)))
    huge = (20, 300, 730, 560)                      # 710×260 ≈ 163 lần diện tích con trỏ: lớn hơn một cái nút → không soi
    hbase = web_button(base, huge, False)
    ok(e.pointer_blobs(hbase, draw_pointer(web_button(base, huge, True), 400, 500)) == [],
       "khối đổi màu LỚN hơn một cái nút (quá %d lần diện tích con trỏ) → không đoán con trỏ trong đó" % Eyes.BLOCK_MAX)
    wordy = (25, 960, 725, 1140)                    # cùng cỡ nút nhưng kín chữ đổi màu (một đoạn văn, không phải nhãn của nút)
    wb2 = web_button(base, wordy, False, text="Noi dung moi hien ra kin ca khoi nay", lines=5)
    ok(e.pointer_blobs(wb2, draw_pointer(web_button(base, wordy, True, text="Noi dung moi hien ra kin ca khoi nay", lines=5), 640, 1120)) == [],
       "khối đổi màu mà phần «đổi khác» quá nhiều (kín chữ) → không coi là nút được phủ sáng, không đoán")

    card = base.copy()                              # một khối NỘI DUNG mới hiện ra (hai mảng màu + một icon tròn cỡ con trỏ), không phải «tô đều»
    cv2.rectangle(card, (150, 215), (370, 295), (215, 215, 215), -1)
    cv2.rectangle(card, (370, 215), (470, 295), (90, 60, 200), -1)
    cv2.circle(card, (230, 255), 19, (60, 60, 60), -1)
    ok(e.pointer_blobs(base, card) == [], "vùng đổi KHÔNG đều (nội dung mới hiện ra, có icon tròn cỡ con trỏ) → không đoán bừa trong đó", e.pointer_blobs(base, card))
    dim = np.clip(base.astype(np.int16) - 40, 0, 255).astype(np.uint8)        # cả màn hình tối đi (hộp thoại bật lên) + một nút tròn mới
    cv2.circle(dim, (500, 900), 19, (40, 40, 200), -1)
    ok(e.pointer_blobs(base, dim) == [], "CẢ màn hình tối đi đều + một nút tròn mới hiện ra → không nhận nút đó là con trỏ", e.pointer_blobs(base, dim))
    other = np.full_like(base, 30)
    cv2.putText(other, "Trang khac", (60, 400), cv2.FONT_HERSHEY_SIMPLEX, 2.0, (255, 255, 255), 5)
    ok(e.pointer_blobs(base, draw_pointer(other, 300, 700)) == [], "CẢ màn hình đổi (chuyển trang) → không đoán con trỏ ở đâu")

    print("\n== 2. Bấm vòng kín: tới đúng đích rồi mới bấm ==")
    targets = {"chữ ở dòng giữa màn": (186, 831), "đè lên tiêu đề đen": (150, 178), "xa: gần đáy màn": (400, 1150),
               "sát mép phải": (700, 600), "ngay cạnh icon": (140, 452), "trên chấm xám đứng yên": (602, 250)}
    for name, (x, y) in targets.items():
        n, w = rig()
        got = n.tap_at(x, y)
        c = w.clicks[0] if w.clicks else None
        ok(got is True and len(w.clicks) == 1 and abs(c[0] - x) <= 14 and abs(c[1] - y) <= 14,
           "%s (%d,%d): bấm đúng 1 lần, lệch ≤14px (đo ±12 + sai số đo), %d ảnh chụp" % (name, x, y, w.shots), {"ok": got, "clicks": w.clicks})
    n, w = rig()
    ok(n.tap_at(186, 831, click=False) is True and w.clicks == [] and abs(w.x - 186) <= 14 and abs(w.y - 831) <= 14,
       "click=False: đưa con trỏ tới nơi nhưng KHÔNG bấm (chế độ API tự bấm sau)", (w.x, w.y, w.clicks))
    n, w = rig()
    n.tap_at(400, 1150)
    ok(w.shots <= 10, "đích xa vẫn chỉ cần ≤ 10 ảnh chụp (di nhiều nhịp, rồi phép thử đi–về trước khi bấm)", w.shots)

    print("\n== 3. Không tới được thì KHÔNG bấm ==")
    n, w = rig(visible=False)
    ok(n.tap_at(186, 831) is False and w.clicks == [], "không thấy con trỏ (AssistiveTouch tắt) → trả False, không bấm lần nào", w.clicks)
    n, w = rig(visible=False)
    ok(tap_text(n, "khong co chu nay") is False and w.clicks == [], "tap_text không thấy chữ → False, không bấm")

    class Blind(FakeEyes):          # chụp được ảnh nền rồi thì hỏng
        def screenshot(self):
            if self.w.shots >= 1:
                raise RuntimeError("Chụp màn thất bại")
            return super().screenshot()
    n, w = rig()
    n.e = Blind(w)
    try:
        r = n.tap_at(186, 831)
    except RuntimeError:
        r = "raise"
    ok(r == "raise" and w.clicks == [], "mất chụp màn giữa chừng → báo lỗi ra ngoài, không bấm mò", (r, w.clicks))

    print("\n== 3b. Không bấm nhầm: vệt lạ không phải con trỏ, màn hình đổi giữa chừng ==")
    n, w = rig(visible=False, popup=(186, 831))
    ok(n.tap_at(186, 831) is False and w.clicks == [],
       "con trỏ không hiện + một nút cỡ con trỏ hiện ra ĐÚNG ĐÍCH → không nhận nhầm là con trỏ, không bấm", {"clicks": w.clicks, "shots": w.shots})
    n, w = rig(popup=(500, 400), popup_from=4)
    got = n.tap_at(186, 831)
    c = w.clicks[0] if w.clicks else None
    ok(got is True and c and abs(c[0] - 186) <= 14 and abs(c[1] - 831) <= 14,
       "có thêm một nút lạ hiện ra giữa chừng → vẫn bám đúng con trỏ thật và bấm đúng đích", {"ok": got, "clicks": w.clicks})
    n, w = rig(first_scale=4.0)
    got = n.tap_at(400, 1150)
    c = w.clicks[0] if w.clicks else None
    ok(got is True and c and abs(c[0] - 400) <= 14 and abs(c[1] - 1150) <= 14,
       "con trỏ văng xa khỏi chỗ dự đoán (iOS tăng tốc) → nhích thử thấy nó ĐI THEO chuột → vẫn tới đích", {"ok": got, "clicks": w.clicks})

    def far_from_target(world, base, target):
        def check(img):
            blobs = Eyes.__new__(Eyes).pointer_blobs(base, img)
            world.seen_by_verify.append([b[:2] for b in blobs])
            return True
        return check
    n, w = rig(clock=False)
    got = n.tap_at(186, 831, verify=far_from_target(w, make_screen(), (186, 831)))
    seen = w.seen_by_verify
    ok(got is True and len(seen) == 1 and all(abs(b[0] - 186) > 28 or abs(b[1] - 831) > 28 for b in seen[0]),
       "hàm kiểm được gọi ĐÚNG MỘT lần, trên ảnh mà con trỏ chưa che thứ cần bấm", seen)
    base = make_screen()
    shot = base.copy()
    cv2.circle(shot, (250, 831), 24, (60, 200, 60), 5)              # con trỏ (cả viền) cách đích 64px, đè lên nhãn chữ
    shot[100:120, 100:140] = (0, 0, 255)                             # chỗ màn hình ĐÃ ĐỔI, xa con trỏ
    fixed = _unpoint(shot, base, (250, 831), 38)
    ok((fixed[831 - 38:831 + 39, 250 - 38:250 + 39] == base[831 - 38:831 + 39, 250 - 38:250 + 39]).all()
       and (fixed[100:120, 100:140] == shot[100:120, 100:140]).all() and (shot[831, 226] != base[831, 226]).any(),
       "vá con trỏ bằng ảnh nền: hết vệt con trỏ, phần màn hình mới đổi ở chỗ khác vẫn giữ nguyên",
       None)
    edge = _unpoint(shot, base, (5, 5), 38)
    ok(_unpoint(shot, None, (250, 831), 38) is shot and _unpoint(shot, base[:-1], (250, 831), 38) is shot
       and (edge[0:44, 0:44] == base[0:44, 0:44]).all() and (edge[100:120, 100:140] == shot[100:120, 100:140]).all(),
       "vá con trỏ: thiếu ảnh nền / khác cỡ → giữ nguyên ảnh; con trỏ sát mép → vá phần trong ảnh, không lỗi", None)
    hov = base.copy()
    hov[800:892, 60:700] = (30, 30, 190)                            # nút đích (to cỡ nút «Login») đổi màu khi con trỏ rê lên
    whole = base.copy(); whole[:] = (30, 30, 30)                     # cả màn hình đổi hẳn (chuyển trang)
    f0, f1, f2 = Eyes.changed_fraction(base, hov), Eyes.changed_fraction(base, hov, hover=[(380, 846)]), Eyes.changed_fraction(base, hov, hover=[(380, 300)])
    f3 = Eyes.changed_fraction(base, whole, hover=[(380, 846)])
    f4 = Eyes.changed_fraction(base, hov, hover=[(380, 846)], pointer=[(600, 830)], margin=38)       # con trỏ trên nút, chưa tới sát đích
    f5 = Eyes.changed_fraction(base, hov, hover=[(380, 846)], pointer=[(380, 300)], margin=38)       # con trỏ ở chỗ khác: mảng đổi không do nó
    f6 = Eyes.changed_fraction(base, hov, hover=[(380, 846)], pointer=[], margin=38)
    ok(f4 < 0.01 and f5 == f0 and f6 == f0,
       "chỉ bỏ qua mảng đổi màu chứa đích khi con trỏ nằm TRÊN mảng đó (kể cả chưa tới sát đích); con trỏ ở chỗ khác / chưa biết ở đâu → vẫn tính (hộp thoại đè lên đích)",
       (f4, f5, f6))
    ok(f0 > 0.04 and f1 < 0.01 and f2 == f0 and f3 > 0.5,
       "nút ĐANG CẦN BẤM đổi màu khi con trỏ rê lên → không tính là «màn hình đã đổi»; đổi ở chỗ khác hay đổi cả màn hình thì vẫn tính", (f0, f1, f2, f3))
    n, w = rig()
    before = set(os.listdir(Nav.MISS_DIR)) if os.path.isdir(Nav.MISS_DIR) else set()
    ok(n.tap_at(186, 831, verify=lambda img: False) is False and w.clicks == [] and abs(w.x - 186) <= 14 and abs(w.y - 831) <= 14,
       "tới nơi nhưng hàm kiểm báo thứ cần bấm không còn → KHÔNG bấm", (round(w.x), round(w.y), w.clicks))
    kept = sorted(set(os.listdir(Nav.MISS_DIR)) - before) if os.path.isdir(Nav.MISS_DIR) else []
    files = sorted(os.listdir(os.path.join(Nav.MISS_DIR, kept[0]))) if len(kept) == 1 else []
    log = open(os.path.join(Nav.MISS_DIR, kept[0], "trace.txt"), encoding="utf-8").read() if "trace.txt" in files else ""
    ok("không còn ở đó" in (n.miss or "") and files == ["img.png", "ref.png", "trace.txt"] and "(186, 831)" in log and "phép thử đi–về" in log,
       "lần KHÔNG bấm: có lý do (nav.miss) + lưu nhật ký từng nhịp, ảnh nền, ảnh chụp cuối để tìm nguyên nhân", (n.miss, kept, files))
    msg = stepexec._tap(n, 186, 831, verify=lambda img: False)
    ok(msg[0] is False and msg[1].endswith("— " + n.miss), "thông báo lỗi của bước nêu lý do cụ thể", msg)
    ok(n.tap_at(186, 831) is True and n.miss is None, "lần bấm sau được → không còn lý do cũ", n.miss)

    hover_tests()
    motion_tests()
    real_keep = Nav.MISS_KEEP
    try:
        Nav.MISS_KEEP = 2
        for _ in range(3):
            n, w = rig()
            n.tap_at(186, 831, verify=lambda img: False)
        ok(len(os.listdir(Nav.MISS_DIR)) == 2, "chỉ giữ MISS_KEEP lần hỏng gần nhất", os.listdir(Nav.MISS_DIR))
        open(os.path.join(Nav.MISS_DIR, ".DS_Store"), "w").close()          # file lạ (Finder / Windows) trong thư mục lưu
        for _ in range(2):
            n, w = rig()
            n.tap_at(186, 831, verify=lambda img: False)
        left = sorted(os.listdir(Nav.MISS_DIR))
        ok(len(left) == 3 and ".DS_Store" in left, "có file lạ trong thư mục lưu → vẫn dọn đúng (chỉ xoá thư mục do tool tạo, không đụng file lạ)", left)
    finally:
        Nav.MISS_KEEP = real_keep
    for blink, how in ((1, "một ảnh có, một ảnh không — không bao giờ hiện hai ảnh liền"), (2, "hiện hai ảnh liền rồi ẩn hai ảnh")):
        hits = 0
        for seed in range(6):
            Nav.rng, Nav.gain, Nav.gain_sure = random.Random(seed), None, None
            n, w = rig(clock=False, blinker=(600, 1000), blink=blink)
            got = n.tap_at(186, 831)
            hits += bool(got and len(w.clicks) == 1 and abs(w.clicks[0][0] - 186) <= 14 and abs(w.clicks[0][1] - 831) <= 14)
        ok(hits == 6, "màn có vật NHẤP NHÁY tại chỗ ở xa đích (%s; hộp «Sign Players» máy 01 hỏng 4/10 lần thật) → vẫn tới đúng nút và bấm" % how, hits)
    # KHÔNG BAO GIỜ BẤM SAI vì gạt vật nhấp nháy (verify): con trỏ thật đi sát vật nhấp nháy + lệnh di rớt một phần + một vật cỡ con trỏ
    # loé lên ngay ở đích. Gạt nhầm chính con trỏ thì vệt «còn lại» là vật ở đích → bấm lệch ~60px (đã xảy ra trước khi có GUARD).
    T = (186, 831)
    ring = [(T[0] + dx, T[1] + dy) for dx, dy in ((61, 61), (61, -61), (-61, 61), (-61, -61), (88, 0), (-88, 0), (0, 88), (0, -88))]
    for name, setup in (("8 vật nhấp nháy quanh đích + vật loé ở đích + lệnh di rớt một phần",
                         lambda w: (w.blinkers.extend(ring), setattr(w, "decoy", (T[0] + 3, T[1], 0.3)), setattr(w, "partial", 0.15))),
                        ("vật nhấp nháy ở xa + lệnh di rớt một phần", lambda w: (setattr(w, "blinker", (600, 1000)), setattr(w, "partial", 0.25)))):
        wrong, good = [], 0
        for seed in range(30):
            Nav.rng, Nav.gain, Nav.gain_sure = random.Random(seed), None, None
            n, w = rig(clock=False)
            w.rnd = random.Random(seed * 13 + 5)
            setup(w)
            n.tap_at(*T)
            for c in w.clicks:
                if abs(c[0] - T[0]) <= 14 and abs(c[1] - T[1]) <= 14:
                    good += 1
                else:
                    wrong.append((seed, c))
        ok(not wrong and good >= 5, "%s → không lần nào bấm sai chỗ (%d/30 bấm đúng, còn lại không bấm)" % (name, good), wrong)
    ok(n._match([(400, 660)], [(462, 660), (470, 700)], [(400, 660)], (62, 0), [(470, 700)]) is None
       and n._match([(400, 660)], [(462, 660), (614, 575)], [(400, 660)], (62, 0), [(614, 575)]) == ((400, 660), (462, 660)),
       "vệt bị gạt (vật nhấp nháy) nằm SÁT chỗ mới / chỗ cũ của con trỏ → không gạt (có thể chính nó là con trỏ); ở xa → gạt được")
    ok(n._match([(186, 624)], [(186, 732), (190, 832)], [(186, 624)], (0, 190), [(186, 744)], 76) is None,
       "vệt bị gạt nằm GIỮA đường con trỏ đi (xa cả hai đầu: lệnh di dài bị rớt giữa chừng, con trỏ thật dừng sát vật nhấp nháy) → không gạt")
    Nav.rng, Nav.gain, Nav.gain_sure = random.Random(20261125), None, None
    n, w = rig()
    ok(tap_text(n, "Wi-Fi") is True and len(w.clicks) == 1, "tap_text: chữ vẫn còn đó tới lúc bấm → bấm", w.clicks)
    n, w = rig(label_until=2)
    ok(tap_text(n, "Wi-Fi") is False and w.clicks == [],
       "tap_text: chữ biến mất trong lúc đưa con trỏ tới (màn hình đổi) → không bấm vào toạ độ cũ", {"clicks": w.clicks, "shots": w.shots})

    n, w = rig(visible=False)
    cv2.circle(w.base, (600, 250), 24, (242, 242, 242), -1)       # (bỏ chấm xám mẫu ở xa để cách «tìm chấm xám» chỉ còn thấy nút dưới đây)
    cv2.circle(w.base, (300, 110), 20, (150, 150, 150), -1)       # một nút tròn xám CÓ SẴN trên màn hình (kiểu nút AssistiveTouch)
    ok(n.tap_at(300, 110) is False and w.clicks == [],
       "mất dấu con trỏ → KHÔNG vớ lấy một nút tròn xám có sẵn gần đó làm con trỏ (gặp thật: nút AssistiveTouch)", {"clicks": w.clicks, "shots": w.shots})
    n, w = rig(visible=False, popup=(100, 100))
    ok(n.tap_at(100, 100) is False and w.clicks == [],
       "con trỏ không hiện + một nút hiện ra ngay GẦN GÓC (chỗ con trỏ hay đứng lúc đầu) → vẫn không nhận nhầm", {"clicks": w.clicks})
    n, w = rig(button=(380, 720, 660, 840))                 # nút hộp thoại: con trỏ đi vào thì iOS tô sẫm CẢ nút
    got = n.tap_at(520, 780)
    c = w.clicks[0] if w.clicks else None
    ok(got is True and c and abs(c[0] - 520) <= 14 and abs(c[1] - 780) <= 14,
       "con trỏ đi vào nút hộp thoại (iOS tô sẫm cả nút) → vẫn ĐO được vị trí con trỏ trong nút, bấm đúng điểm", {"ok": got, "clicks": w.clicks, "shots": w.shots})
    n, w = rig(visible=False, button=(380, 720, 660, 840))
    ok(n.tap_at(520, 780) is False and w.clicks == [], "nút đổi màu nhưng KHÔNG thấy con trỏ trong đó → không bấm", w.clicks)
    n, w = rig(visible=False, popup=(520, 780), popup_from=2)
    ok(n.tap_at(520, 780) is False and w.clicks == [], "vùng đích đổi màu nhưng CHƯA từng thấy con trỏ → không bấm", w.clicks)

    # --- con trỏ ĐANG hiện, đúng lúc đó một thứ cỡ con trỏ hiện ra ngay tại đích (icon tải muộn, số đếm, nút tròn) ---
    off = []
    for target, frm in (((560, 500), 3), ((300, 420), 3), ((186, 831), 4), ((640, 980), 3), ((400, 1150), 4), ((560, 500), 2), ((120, 640), 5), ((660, 300), 3)):
        for clock in (True, False):
            n, w = rig(popup=target, popup_from=frm, clock=clock)
            n.tap_at(*target)
            off += [(target, frm, c) for c in w.clicks if max(abs(c[0] - target[0]), abs(c[1] - target[1])) > 20]
    ok(off == [], "con trỏ đang hiện + một vật cỡ con trỏ hiện ra tại đích → có bấm thì cú bấm nằm TRÊN đích (16 lượt, trước đây lệch tới ~300px)", off)
    wrong = []
    for target in ((420, 640), (560, 500), (300, 110), (200, 900)):
        n, w = rig(clock=False)
        cv2.circle(w.base, (600, 250), 24, (242, 242, 242), -1)
        cv2.circle(w.base, target, 20, (150, 150, 150), -1)   # đích là một nút tròn xám CÓ SẴN trên màn hình
        orig_r = w.render
        def seen_then_lost(w=w, orig_r=orig_r):
            w.visible = (w.shots + 1) < 3                     # thấy con trỏ ở 2 ảnh đầu, sau đó không dò ra nữa
            return orig_r()
        w.render = seen_then_lost
        got = n.tap_at(*target)
        wrong += [(target, got, w.clicks)] if (got or w.clicks) else []
    ok(wrong == [], "đích là nút tròn xám có sẵn, con trỏ thấy lúc đầu rồi mất dấu → KHÔNG nhận cái nút làm con trỏ, không bấm", wrong)
    far = []
    for seed in range(6):                                     # quét: nhiều đích × nhiều thời điểm vật lạ hiện ra, con trỏ luôn hiện
        rng = np.random.default_rng(seed)
        for _ in range(5):
            target = (int(rng.integers(80, 670)), int(rng.integers(140, 1200)))
            other = (int(rng.integers(80, 670)), int(rng.integers(140, 1200)))
            n, w = rig(popup=other, popup_from=int(rng.integers(2, 6)))
            n.tap_at(*target)
            far += [(target, other, c) for c in w.clicks if max(abs(c[0] - target[0]), abs(c[1] - target[1])) > 20]
    ok(far == [], "quét 30 lượt (vật lạ cỡ con trỏ hiện ra ở chỗ bất kỳ, lúc bất kỳ) → không cú bấm nào lệch đích quá 20px", far)

    # --- luật nhận con trỏ: CHỈ bằng chứng chuyển động (Nav._match) ---
    n, w = rig()
    m = (60, 0)
    ok(n._match([(400, 660)], [(462, 660)], [(400, 660)], m) == ((400, 660), (462, 660)), "vệt cũ rời đi + vệt mới hiện đúng chỗ «cũ + quãng di» → là con trỏ (trả cả chỗ cũ lẫn chỗ mới)")
    ok(n._match([(400, 660)], [(400, 660), (462, 660)], [(400, 660)], m) is None, "chỗ cũ VẪN còn vệt (thứ ở đó đứng yên) → không nhận")
    ok(n._match([(400, 660)], [(462, 660)], [(400, 660), (460, 661)], m) is None, "chỗ mới ĐÃ có vệt từ ảnh trước (thứ đứng sẵn) → không nhận")
    ok(n._match([(400, 660)], [(462, 660), (455, 672)], [(400, 660)], m) is None, "hai vệt cùng hợp lý → chưa phân định, không nhận cái nào")
    ok(n._match([(400, 660)], [(462, 660), (120, 1100)], [(400, 660)], m) is None, "có thêm MỘT VỆT MỚI KHÁC ở tận đâu đó → cũng chưa phân định (con trỏ có thể chính là nó)")
    ok(n._match([(400, 650), (400, 672)], [(462, 661)], [(400, 650), (400, 672)], m) is None, "hai vị trí cũ cùng biến mất và cùng hợp với một vệt mới → không nhận")
    ok(n._match([(400, 660)], [(590, 660)], [(400, 660)], m) is None and n._match([(400, 660)], [(462, 700)], [(400, 660)], m) is None,
       "vệt mới ở sai chỗ (quá xa so với quãng đã ra lệnh, hoặc lệch hướng) → không nhận")
    n.gain, n.gain_sure = 1.0, None
    ok(n._match([(400, 660)], [(520, 660)], [(400, 660)], m) is not None,
       "tỉ lệ mới đo MỘT lần (chưa chắc) → KHÔNG dùng để siết phép kiểm (một vật lạ cũng dạy sai được tỉ lệ)")
    n.gain, n.gain_sure = 1.0, 1.0
    ok(n._match([(400, 660)], [(520, 660)], [(400, 660)], m) is None and n._match([(400, 660)], [(462, 660)], [(400, 660)], m) is not None,
       "tỉ lệ ĐÃ CHẮC (hai lần đo khớp nhau) của máy (1,0) → vệt mới ở xa GẤP ĐÔI quãng dự kiến không nhận")
    n.gain = n.gain_sure = None
    ok(n._match([(400, 660), (200, 300)], [(462, 660), (200, 300)], [(400, 660), (200, 300)], m) == ((400, 660), (462, 660)), "nhiều ứng viên cũ: chỉ cái thật sự dời đi mới được ghép")
    ok(n._match([], [(462, 660)], [], m) is None and n._match([(400, 660)], [], [(400, 660)], m) is None, "không có vị trí cũ / không có vệt mới → không nhận")
    st = [(612, 575)]                                   # vật ĐÃ BIẾT là cựa quậy tại chỗ (mũi tên cam nhích qua lại của hộp «Sign Players»)
    ok(n._match([(400, 660)], [(462, 660), (614, 575)], [(400, 660)], m, st) == ((400, 660), (462, 660)),
       "vệt mới thứ hai nằm đúng chỗ một vật ĐÃ BIẾT là cựa quậy tại chỗ → không cản, vẫn nhận con trỏ")
    ok(n._match([(400, 660)], [(462, 660), (120, 1100)], [(400, 660)], m, st) is None,
       "vệt mới thứ hai ở chỗ KHÔNG phải vật đã biết → vẫn chưa phân định (như cũ)")
    ok(n._match([(560, 575)], [(622, 575)], [(560, 575)], m, st) == ((560, 575), (622, 575)),
       "con trỏ đi ngang qua đúng chỗ vật đã biết, không có vệt mới nào khác → vẫn ghép được")
    ok(n._match([(400, 660)], [(462, 660), (614, 575), (130, 1100)], [(400, 660)], m, st + [(120, 1100)]) == ((400, 660), (462, 660))
       and n._match([(560, 575)], [(622, 575), (130, 1100)], [(560, 575)], m, [(612, 575), (120, 1100)]) is None,
       "gạt vật đã biết chỉ khi nhờ đó còn ĐÚNG MỘT vệt mới; mọi vệt mới đều ở chỗ vật đã biết → chưa phân định")
    ok(n._gliding([(400, 660)], [(430, 660), (614, 575)], [(400, 660)], (62, 0), st) is True
       and n._gliding([(400, 660)], [(430, 660), (614, 575)], [(400, 660)], (62, 0)) is False,
       "«đang lướt dở» cũng không bị vật cựa quậy đã biết cản")
    went = Nav._went
    ok(went((100, 100), (160, 100), (60, 0)) and went((100, 100), (184, 100), (60, 0)) and went((100, 100), (145, 104), (60, 0)),
       "«đi theo lệnh di»: đúng hướng, quãng đi 0,6–1,7 lần lệnh (máy thật mỗi máy một tỉ lệ: 1,0 … 1,4 px/đơn vị)")
    ok(not went((100, 100), (160, 140), (60, 0)) and not went((100, 100), (40, 100), (60, 0)) and not went((100, 100), (100, 160), (60, 0)),
       "lệch hướng quá ~25° / đi ngược / đi ngang trong khi lệnh là đi dọc → không phải «đi theo lệnh»")
    ok(not went((100, 100), (125, 100), (110, 0)) and not went((100, 100), (420, 100), (110, 0)) and not went((100, 100), (103, 100), (60, 0)),
       "quãng đi quá ngắn / quá dài so với lệnh, hoặc gần như không nhúc nhích → không nhận")
    ok(went((100, 100), (330, 100), (110, 0)) and not went((100, 100), (330, 100), (110, 0), 1.0) and went((100, 100), (254, 100), (110, 0), 1.4) and not went((100, 100), (170, 100), (110, 0), 1.4),
       "chưa biết tỉ lệ của máy → nhận dải rộng; đã đo được (vd 1,4 px/đơn vị) → chỉ nhận quãng đi sát với dự kiến")
    ok(went((300, 300), (311, 300), (8, 0)) and not went((300, 300), (311, 300), (5, 0)), "nhịp sửa cuối rất ngắn (≥ 8 đơn vị) vẫn kiểm được; ngắn hơn nữa thì không dùng làm bằng chứng")
    # iPhone thật mỗi máy một tốc độ con trỏ: 0,8 … 1,4 … 1,7 pixel cho mỗi đơn vị lệnh
    for gain in (0.6, 0.8, 1.2, 1.4, 1.7, 2.2):
        hits, shots = 0, []
        for target in ((635, 468), (462, 820), (282, 1240), (120, 300), (697, 693)):
            n, w = rig(clock=False); w.gain = gain
            got = n.tap_at(*target)
            # con trỏ được ĐO trong ±12px quanh đích; phép đo lệch tối đa ~2px so với vị trí thật
            good = bool(got) and len(w.clicks) == 1 and abs(w.clicks[0][0] - target[0]) <= 14 and abs(w.clicks[0][1] - target[1]) <= 14
            hits += int(bool(good)); shots.append(w.shots)
        ok(hits == 5 and max(shots) <= 12, "máy đi %.1f px/đơn vị → vẫn bấm đúng cả 5 đích (lệch ≤ 14px), mỗi lần ≤ 12 ảnh chụp" % gain, (hits, shots))
    n, w = rig(clock=False); w.gain = 1.4
    n.tap_at(635, 468); first = w.shots
    w2 = World(clock=False); w2.gain = 1.4; n.h, n.e = FakeHands(w2), FakeEyes(w2)
    n.tap_at(462, 820)
    ok(1.25 <= n.gain <= 1.6 and w2.shots <= first + 1, "tool tự HỌC tỉ lệ của máy (%.2f) → lần bấm sau không tốn thêm ảnh (±1: hướng nhích thử chọn ngẫu nhiên)" % n.gain, (n.gain, first, w2.shots))
    # Tỉ lệ ĐÃ CHẮC → lần nhìn đầu sau khi ghim góc đi luôn cả quãng (FAR_HOPS, chặn không tới mép) thay vì một nhịp → ít ảnh hơn
    shots_far = {}
    for sure in (None, 1.05):
        n, w = rig(clock=False)
        n.gain = n.gain_sure = sure
        got = n.tap_at(462, 1240)
        c = w.clicks[0] if w.clicks else None
        shots_far[sure] = (got, c, w.shots)
    ok(all(v[0] is True and v[1] and abs(v[1][0] - 462) <= 14 and abs(v[1][1] - 1240) <= 14 for v in shots_far.values())
       and shots_far[1.05][2] < shots_far[None][2], "đã chắc tỉ lệ → lần đi đầu đi xa luôn, bấm đúng đích với ít ảnh hơn", shots_far)
    # Nhịp quay về của phép thử «đi – về» = ĐÚNG lệnh «nhích đi» đảo dấu (tính lại theo tỉ lệ thì hay hụt ra ngoài ±tol → thêm một lần nhìn)
    n, w = rig(clock=False)
    seen_moves, real_move = [], n.h.move
    n.h.move = lambda dx, dy: seen_moves.append((dx, dy)) or real_move(dx, dy)
    got = n.tap_at(462, 820)
    ok(got is True and len(seen_moves) >= 2 and seen_moves[-1] == (-seen_moves[-2][0], -seen_moves[-2][1]),
       "nhịp quay về đích = lệnh «nhích đi» đảo dấu", seen_moves[-3:])
    # Tỉ lệ đã học được NHỚ theo iPhone: phiên mới của cùng máy (phiên rảnh bị đóng, lượt sau mở lại) dùng luôn
    import nav as navmod
    n, w = rig(clock=False)
    n.e.udid = "UDID-HOC"
    n.tap_at(462, 820)
    saved_cls = (navmod.Hands, navmod.Eyes)

    class _H:
        def __init__(self, port, reset=False): pass
        def wait_connected(self, t): return True

    class _E:
        def __init__(self, udid): self.udid = udid
    try:
        navmod.Hands, navmod.Eyes = _H, _E
        again, other = Nav(None, "UDID-HOC"), Nav(None, "UDID-KHAC")
    finally:
        navmod.Hands, navmod.Eyes = saved_cls
        Nav._learned.pop("UDID-HOC", None)
    ok(n.gain_sure is not None and (again.gain, again.gain_sure) == (n.gain, n.gain_sure) and other.gain is None and other.gain_sure is None,
       "phiên mới của CÙNG iPhone dùng lại tỉ lệ đã học; iPhone khác thì không", ((again.gain, again.gain_sure), (n.gain, n.gain_sure), other.gain))
    # tỉ lệ đã học KHÔNG còn đúng (người dùng đổi «tốc độ con trỏ» trong Cài đặt, hoặc lần học rơi vào nhịp bị rớt lệnh) → phải tự quên rồi học lại
    for learned, real in ((2.4, 1.0), (0.45, 1.3), (1.0, 2.2)):
        n, w = rig(clock=False); w.gain = real; n.gain = n.gain_sure = learned     # «đã chắc» mà sai (người dùng đổi tốc độ con trỏ)
        got = n.tap_at(462, 820)
        c = w.clicks[0] if w.clicks else None
        ok(got is True and c and abs(c[0] - 462) <= 14 and abs(c[1] - 820) <= 14 and abs(n.gain - real) <= 0.25 * real and w.shots <= 14,
           "đang nhớ tỉ lệ %.2f nhưng máy thật đi %.1f → tự quên, đo lại (%.2f) và vẫn bấm đúng đích" % (learned, real, n.gain or 0), {"ok": got, "clicks": w.clicks, "gain": n.gain, "shots": w.shots})

    # (các bài fuzz decoy dưới đây tắt «nhìn lại khi con trỏ chưa hiện» cho nhanh: tính an toàn không phụ thuộc vào nó)
    saved_relook, Nav.RELOOK = Nav.RELOOK, 0
    # --- verify vòng 6 (N-1): một chấm tròn cỡ con trỏ TỰ CHẠY dọc hàng của đích (hoạt ảnh, băng chuyền) ---
    # Nó «đi đúng hướng, đúng quãng» ngẫu nhiên đúng lúc ta ra lệnh di → qua được phép ghép chuyển động.
    # Chỉ một lần nhìn nữa KHÔNG ra lệnh (con trỏ thật đứng yên, vật tự chạy thì không) mới loại được nó.
    def slide(world, y, step, x0, direction, rng=None):
        orig = world.render
        def render():
            x = x0 + direction * step * world.shots if rng is None else int(rng.integers(40, W - 40))
            x = 40 + (x - 40) % (W - 80)
            world.popup, world.popup_from = (int(x), y), 0
            return orig()
        world.render = render
    off, runs = [], 0
    for vis in (False, True):
        for step in (20, 60, 90):
            for x0 in (60, 300):
                for direction in (1, -1):
                    n, w = rig(visible=vis, clock=False)
                    slide(w, 785, step, x0, direction)
                    n.tap_at(339, 785)
                    runs += 1
                    off += [(vis, step, x0, direction, c) for c in w.clicks if max(abs(c[0] - 339), abs(c[1] - 785)) > 20]
    ok(off == [], "một chấm tròn TỰ CHẠY dọc hàng của đích (%d lượt: con trỏ thật lúc ẩn lúc hiện, 4 tốc độ, 2 chiều) → không cú bấm nào lệch đích" % runs, off[:4])
    off = []
    for seed in range(40):
        n, w = rig(visible=bool(seed % 2), clock=False)
        slide(w, 785, 0, 0, 1, rng=np.random.default_rng(seed))
        n.tap_at(339, 785)
        off += [(seed, c) for c in w.clicks if max(abs(c[0] - 339), abs(c[1] - 785)) > 20]
    ok(off == [], "băng chuyền: một chấm tròn nhảy ngẫu nhiên khắp hàng của đích (40 lượt) → không cú bấm nào lệch đích", off[:4])
    n, w = rig(clock=False)
    got = n.tap_at(339, 785)
    ok(got is True and len(w.clicks) == 1 and abs(w.clicks[0][0] - 339) <= 14 and abs(w.clicks[0][1] - 785) <= 14,
       "(đối chứng) không có vật tự chạy → vẫn bấm đúng đích", w.clicks)

    # --- verify vòng 7 (N-2): vật tự chuyển động nhưng có lúc ĐỨNG YÊN đúng khoảnh khắc ta nhìn thêm ---
    # (dừng-đi, giữ-rồi-nhảy, lướt chậm dần rồi đỗ đúng đích). Cách bắt: xác nhận cần ít nhất một nhịp CHÉO được ghép
    # đúng (vật chạy dọc một hàng không đi theo được lệnh chéo) + lần nhìn không ra lệnh với dung sai chặt.
    def decoy_row(world, kind, y, rng):
        orig = world.render
        wrap = lambda x: 40 + (int(x) - 40) % (W - 80)
        if kind == "dwell":                             # đi s px mỗi khung trong m khung rồi đứng q khung
            s, m, q = int(rng.choice([30, 50, 70, 100])), int(rng.integers(2, 6)), int(rng.integers(1, 4))
            ph, x0, d = int(rng.integers(0, m + q)), int(rng.integers(40, W - 40)), int(rng.choice([-1, 1]))
            def pos(k):
                c, cyc = (k + ph) % (m + q), (k + ph) // (m + q)
                return wrap(x0 + d * s * (cyc * m + min(c, m)))
        elif kind == "hold":                            # đứng yên h khung ở một chỗ ngẫu nhiên rồi nhảy sang chỗ khác
            h, sub, xs = int(rng.integers(1, 4)), np.random.default_rng(int(rng.integers(1 << 30))), {}
            def pos(k):
                if k // h not in xs:
                    xs[k // h] = int(sub.integers(40, W - 40))
                return xs[k // h]
        else:                                           # «ease»: lướt chậm dần rồi ĐỖ ở đích (huy hiệu bay vào nút)
            s0, r_, d = float(rng.choice([60, 100, 120])), float(rng.choice([0.5, 0.7, 0.8])), int(rng.choice([-1, 1]))
            ph, land = int(rng.integers(2, 20)), 339 + int(rng.integers(-5, 6))
            steps, sz = [], s0
            while sz >= 1.0:
                steps.append(sz); sz *= r_
            total = sum(steps)
            def pos(k):
                return int(land - d * (total - sum(steps[:max(0, min(len(steps), k - ph))])))
        def render():
            x = pos(world.shots)
            world.popup, world.popup_from = ((x, y), 0) if 40 <= x <= W - 40 else (None, 0)
            return orig()
        world.render = render
    for kind in ("dwell", "hold", "ease"):
        off, arrived = [], 0
        for seed in range(24):
            rng = np.random.default_rng(1000 + seed)
            n, w = rig(visible=(kind != "ease" and seed % 3 == 0), clock=bool(seed % 2))
            decoy_row(w, kind, 785 + int(rng.integers(-3, 4)), rng)
            arrived += bool(n.tap_at(339, 785))
            off += [(seed, c) for c in w.clicks if max(abs(c[0] - 339), abs(c[1] - 785)) > 20]
        ok(off == [], "vật tròn «%s» chạy dọc hàng của đích, con trỏ thật phần lớn ẩn (24 lượt) → không cú bấm nào lệch đích" % {"dwell": "dừng-đi", "hold": "giữ-rồi-nhảy", "ease": "lướt chậm dần rồi đỗ đúng đích"}[kind], off[:3])
    # --- con trỏ LƯỚT: ảnh chụp ngay sau lệnh di thấy nó mới đi được 40% quãng (hoặc chưa hiện) — đo thật trên iPhone (~0,4 s) ---
    # Phải CHỜ nhìn lại; trước đây coi là «mất dấu» và ra thêm lệnh di thử → con trỏ bị kéo khỏi đích, lặp lại, bấm chậm 10–25 s.
    n, w = rig()
    m_ = (60, 0)
    ok(n._gliding([(400, 660)], [(430, 660)], [(400, 660)], m_) is True
       and n._gliding([(400, 660)], [(462, 660)], [(400, 660)], m_) is False
       and n._gliding([(400, 660)], [(430, 700)], [(400, 660)], m_) is False
       and n._gliding([(400, 660)], [(430, 660), (200, 300)], [(400, 660)], m_) is False
       and n._gliding([(400, 660)], [(400, 660), (430, 660)], [(400, 660)], m_) is False
       and n._gliding([(400, 660)], [], [(400, 660)], m_) is False,
       "nhận biết «đang lướt dở»: đúng hướng nhưng mới đi được nửa quãng → chờ nhìn lại; đã đủ quãng / lệch hướng / có vệt lạ / chỗ cũ chưa trống → không")
    relook_before, Nav.RELOOK = Nav.RELOOK, DEFAULT_RELOOK     # (bài decoy ở phía trên tắt «nhìn lại»; bài này cần đúng giá trị mặc định)
    for mode in ("mid", "gone"):
        shots_l, hits_l, moves_l, off_l = [], 0, [], []
        for i, tgt in enumerate(((635, 468), (462, 820), (282, 1240), (120, 300), (697, 693), (400, 700), (186, 831), (560, 500))):
            n, w = rig(clock=False); w.gain = (0.9, 1.2, 1.4)[i % 3]
            st_ = {"fin": None, "n": 0}
            orig_mv, orig_rd = n.h.move, w.render
            def gmove(dx, dy, w=w, st_=st_, orig_mv=orig_mv, mode=mode):
                x0, y0 = w.x, w.y
                r = orig_mv(dx, dy)
                st_["n"] += 1
                if st_["n"] >= 2 and max(abs(dx), abs(dy)) >= 20 and st_["n"] % 3 == 0:   # thỉnh thoảng (1/3 số nhịp dài) ảnh chụp trúng lúc đang lướt
                    st_["fin"] = (w.x, w.y, mode)
                    if mode == "mid":
                        w.x, w.y = x0 + 0.4 * (w.x - x0), y0 + 0.4 * (w.y - y0)
                return r
            def grender(w=w, st_=st_, orig_rd=orig_rd):
                if st_["fin"] and st_["fin"][2] == "gone":
                    vis, w.visible = w.visible, False
                    img = orig_rd(); w.visible = vis
                else:
                    img = orig_rd()
                if st_["fin"]:
                    w.x, w.y = st_["fin"][0], st_["fin"][1]; st_["fin"] = None
                return img
            n.h.move, w.render = gmove, grender
            got = n.tap_at(*tgt)
            hits_l += int(bool(got) and len(w.clicks) == 1 and abs(w.clicks[0][0] - tgt[0]) <= 14 and abs(w.clicks[0][1] - tgt[1]) <= 14)
            off_l += [(tgt, c) for c in w.clicks if max(abs(c[0] - tgt[0]), abs(c[1] - tgt[1])) > 20]
            shots_l.append(w.shots); moves_l.append(st_["n"])
        ok(hits_l == 8 and off_l == [] and max(shots_l) <= 30,
           "con trỏ %s sau mỗi lệnh di dài → vẫn bấm đúng cả 8 đích, ≤ 30 ảnh/lần (không ra lệnh thừa)" % ("lướt dở (mới đi 40%)" if mode == "mid" else "chưa hiện ở ảnh đầu"),
           (hits_l, shots_l, moves_l, off_l[:2]))
    Nav.RELOOK = relook_before

    # --- verify vòng 8: vật tròn BAY (thẳng hoặc chéo) vào đích rồi ĐỖ ở đó, con trỏ thật ẩn ---
    # Mọi lệnh di của ta đều chỉ về phía đích nên vật đang hội tụ về đích «đi đúng hướng, đúng quãng» miễn phí, rồi đứng yên:
    # qua được phép ghép chuyển động lẫn lần nhìn tĩnh. Chỉ phép thử «đi ra rồi quay về» bắt được: vật đỗ ở đích không làm theo.
    def fly_in(world, target, start, steps_per_frame, appear=0, hold_from=0):
        orig = world.render
        L = math.hypot(target[0] - start[0], target[1] - start[1])
        def render():
            k = world.shots
            if k < appear:
                world.popup, world.popup_from = None, 0
            else:
                t_ = min(L, steps_per_frame * max(0, k - appear - hold_from))
                f = t_ / L if L else 1.0
                world.popup, world.popup_from = ((int(start[0] + (target[0] - start[0]) * f), int(start[1] + (target[1] - start[1]) * f)), 0)
            return orig()
        world.render = render
    tgt = (150, 300)
    bad = []
    for gain in (0.8, 1.0, 1.3):
        for clock in (True, False):
            n, w = rig(visible=False, clock=clock); w.gain = gain
            path = {2: (90, 352), 3: (120, 326)}
            orig_r = w.render
            def r2(w=w, orig_r=orig_r, path=path):
                k = w.shots
                w.popup, w.popup_from = (None, 0) if k < 2 else (path.get(k, tgt), 0)
                return orig_r()
            w.render = r2
            n.tap_at(*tgt)
            bad += [(gain, clock, c) for c in w.clicks if max(abs(c[0] - tgt[0]), abs(c[1] - tgt[1])) > 20]
    ok(bad == [], "(bản gốc của người kiểm) vật tròn bay chéo vào đích trong 3 khung rồi đỗ, con trỏ thật ẩn → không cú bấm nào lệch", bad[:3])
    bad, arrived = [], 0
    for i in range(60):
        rng = np.random.default_rng(777 + i)
        t_ = ((339, 785), (400, 700), (300, 420), (560, 500), (250, 640), (460, 1000), (186, 831))[int(rng.integers(7))]
        ang = float(rng.uniform(0, 2 * math.pi)); d_ = float(rng.choice([80, 120, 200, 300]))
        st = (min(max(t_[0] - d_ * math.cos(ang), 40), W - 40), min(max(t_[1] - d_ * math.sin(ang), 140), H - 40))
        n, w = rig(visible=bool(i % 5 == 0), clock=bool(i % 2)); w.gain = float(rng.choice([0.8, 1.0, 1.3]))
        fly_in(w, t_, st, float(rng.choice([40, 60, 100, 160])), appear=int(rng.integers(0, 4)), hold_from=int(rng.integers(0, 6)))
        arrived += bool(n.tap_at(*t_))
        bad += [(i, t_, c) for c in w.clicks if max(abs(c[0] - t_[0]), abs(c[1] - t_[1])) > 20]
    ok(bad == [], "vật tròn bay vào đích theo mọi hướng / tốc độ rồi đỗ (60 lượt, con trỏ thật thường ẩn) → không cú bấm nào lệch đích", bad[:3])

    # --- độ rộng lần nhìn «đứng yên» (STILL) được GHIM: rung ±1px (hai khung lệch 2px) vẫn qua; rung ±4px (lệch 8px) thì không ---
    def jitter(world, amp):
        orig_j = world.render
        def render():
            x0 = world.x
            world.x = x0 + (amp if world.shots % 2 else -amp)
            out = orig_j()
            world.x = x0
            return out
        world.render = render
    for amp, want in ((1, True), (4, False)):
        hit_j, clicks_j = 0, 0
        for i, tgt in enumerate(((635, 468), (462, 820), (282, 1240), (186, 831), (400, 700), (560, 500))):
            n, w = rig(clock=False); w.gain = (0.9, 1.2, 1.4)[i % 3]
            jitter(w, amp)
            hit_j += bool(n.tap_at(*tgt))
            clicks_j += len(w.clicks)
        ok((hit_j == 6) if want else (hit_j == 0 and clicks_j == 0),
           "con trỏ rung ±%d px giữa các khung (lệch %d px) → %s" % (amp, 2 * amp, "vẫn bấm được cả 6 đích (dung sai STILL=%d)" % Nav.STILL if want else "KHÔNG bấm (đứng yên là bằng chứng; vật trôi/rung mạnh thì không phải con trỏ)"), (hit_j, clicks_j))

    # vật tròn NHẢY ngẫu nhiên 2D quanh đích (huy hiệu nảy gần nút): có thể vô tình khớp cả nhịp chéo → chỉ lần nhìn
    # «không ra lệnh» (vật nhảy thì đã đi chỗ khác) mới loại được. Bỏ lần nhìn đó: 5/300 lượt bấm lệch.
    off, jumps = [], 0
    for i in range(150):
        rng = np.random.default_rng(1 * 9973 + i)
        tgt = ((339, 785), (400, 700), (300, 420), (560, 500), (250, 640), (460, 1000), (186, 831))[int(rng.integers(7))]
        n, w = rig(visible=False, clock=bool(i % 2)); w.gain = float(rng.choice([0.8, 1.0, 1.3]))
        hold_, sub_, cache_ = int(rng.integers(1, 3)), np.random.default_rng(int(rng.integers(1 << 30))), {}
        def jpos(k, hold_=hold_, sub_=sub_, cache_=cache_, tgt=tgt):
            if k // hold_ not in cache_:
                cache_[k // hold_] = (int(np.clip(tgt[0] + sub_.integers(-160, 161), 40, W - 40)), int(np.clip(tgt[1] + sub_.integers(-160, 161), 140, H - 40)))
            return cache_[k // hold_]
        orig_r = w.render
        def jrender(orig_r=orig_r, w=w, jpos=jpos):
            w.popup, w.popup_from = jpos(w.shots), 0
            return orig_r()
        w.render = jrender
        jumps += bool(n.tap_at(*tgt))
        off += [(i, tgt, c) for c in w.clicks if max(abs(c[0] - tgt[0]), abs(c[1] - tgt[1])) > 20]
    # vật «BẮT CHƯỚC»: bám theo mọi lệnh di của con trỏ thật (ẩn) như một cái bóng NHƯNG liên tục trôi lệch 12–48 px mỗi khung
    # (không bao giờ đứng yên) → qua được phép ghép chuyển động và vòng đi–về, chỉ lần nhìn «không ra lệnh» (đứng yên ≤ 3px) loại được nó.
    off, mim = [], 0
    for i in range(40):
        n, w = rig(visible=False, clock=bool(i % 2)); w.gain = (0.9, 1.2, 1.4)[i % 3]
        orig_m = w.render
        def mrender(w=w, orig_m=orig_m, i=i):
            k = w.shots
            w.popup, w.popup_from = (int(min(max(w.x + 12 * (1 + (k * 7 + i) % 4), 40), W - 40)), int(w.y)), 0
            return orig_m()
        w.render = mrender
        tgt = ((339, 785), (400, 700), (300, 420), (560, 500))[i % 4]
        mim += bool(n.tap_at(*tgt))
        off += [(i, tgt, c) for c in w.clicks if max(abs(c[0] - tgt[0]), abs(c[1] - tgt[1])) > 20]
    ok(off == [], "vật «bắt chước» lệnh di nhưng liên tục trôi 12–48 px/khung, con trỏ thật ẩn (40 lượt) → không cú bấm nào lệch đích (lần nhìn «đứng yên» là chốt cuối)", off[:3])
    ok(off == [], "vật tròn NHẢY ngẫu nhiên 2D quanh đích, con trỏ thật ẩn (150 lượt) → không cú bấm nào lệch đích (lần nhìn «không ra lệnh» là lớp chặn cuối)", off[:3])
    Nav.RELOOK = saved_relook

    # --- verify vòng 5: nhịp di ĐẦU bị iOS tăng tốc, đúng lúc đó một vật cỡ con trỏ hiện ra ở chỗ con trỏ «đáng lẽ» đứng ---
    bad = []
    for target, scale, frm in (((60, 60), 4.0, 2), ((54, 54), 2.0, 2), ((70, 50), 3.0, 2), ((60, 60), 4.0, 1), ((60, 60), 4.0, 3)):
        n, w = rig(first_scale=scale, popup=target, popup_from=frm, clock=False)
        n.tap_at(*target)
        bad += [(target, scale, frm, c) for c in w.clicks if max(abs(c[0] - target[0]), abs(c[1] - target[1])) > 20]
    ok(bad == [], "nhịp đầu bị tăng tốc + vật lạ hiện ngay chỗ xuất phát (cũng là đích) → không bấm lệch (trước đây bấm tại (200,200))", bad)

    def late(world, discs, frm, color=(120, 120, 120)):
        """Từ ảnh thứ `frm`, thêm các đĩa cỡ con trỏ ĐỨNG YÊN tại `discs` (icon tải muộn, huy hiệu…)."""
        orig = world.render
        def render():
            img = orig()
            if world.shots >= frm:
                for d in discs:
                    cv2.circle(img, d, R, color, -1)
                if world.visible:
                    img = draw_pointer(img, world.x, world.y)      # con trỏ luôn được vẽ TRÊN mọi thứ
            return img
        world.render = render
        return world

    # hai / ba vật lạ hiện muộn (một cái tại đích, cái kia ngay cạnh) — con trỏ đang hiện bình thường
    off, runs, hit = [], 0, 0
    for target in ((400, 700), (300, 420), (560, 500), (186, 831), (640, 980), (250, 640)):
        for dxo, dyo in ((-60, 0), (60, 0), (-76, 10), (52, -10), (120, 40), (-180, -50)):
            for frm in (2, 3, 4, 5):
                others = [target, (target[0] + dxo, target[1] + dyo)] + ([(target[0] - dxo // 2, target[1] + 90)] if frm % 2 else [])
                n, w = rig(clock=bool(frm % 2))
                late(w, others, frm)
                runs += 1
                hit += int(bool(n.tap_at(*target)))
                off += [(target, (dxo, dyo), frm, c) for c in w.clicks if max(abs(c[0] - target[0]), abs(c[1] - target[1])) > 20]
    ok(off == [] and hit >= runs * 0.6, "2–3 vật lạ hiện muộn quanh đích (%d lượt): KHÔNG cú bấm nào lệch đích; vẫn bấm được ở %d lượt" % (runs, hit), off[:4])
    # verify vòng 5 (kịch bản E): vài lệnh di bị RỚT (con trỏ dừng ở chỗ không ngờ) + vật lạ hiện ra đúng đích
    class DropHands(FakeHands):
        def __init__(self, world, drop):
            super().__init__(world); self.drop, self.k = set(drop), 0
        def move(self, dx, dy):
            self.k += 1
            if self.k in self.drop:
                return "OK move"                           # board báo OK nhưng con trỏ không nhúc nhích
            return super().move(dx, dy)
    off, runs = [], 0
    rng = np.random.default_rng(5)
    for target in ((400, 700), (300, 420), (560, 500), (186, 831), (640, 980), (250, 640)):
        for frm in (2, 3, 4, 5, 6):
            for _ in range(3):
                drop = set(int(v) for v in rng.integers(2, 14, size=int(rng.integers(1, 5))))
                n, w = rig(clock=False)
                n.h = DropHands(w, drop)
                late(w, [target], frm)
                runs += 1
                n.tap_at(*target)
                off += [(target, frm, sorted(drop), c) for c in w.clicks if max(abs(c[0] - target[0]), abs(c[1] - target[1])) > 20]
    ok(off == [], "lệnh di bị rớt + vật lạ hiện đúng đích (%d lượt) → không cú bấm nào lệch (trước đây lệch tới ~400px)" % runs, off[:3])
    # Nhịp di DÀI bị rớt một phần → con trỏ dừng giữa đường và đúng lúc đó KHÔNG dò ra được nữa, đồng thời một vật lạ
    # hiện ra ngay tại đích (chỗ con trỏ «đáng lẽ» phải tới). Vệt mới duy nhất + chỗ cũ đã trống → ghép được, nhưng
    # đó là sau một nhịp dài (kiểm lỏng) → KHÔNG được bấm ngay; nhịp kiểm ngắn kế tiếp sẽ lộ ra nó đứng yên.
    n, w = rig(clock=False)
    n.h = DropHands(w, {3})
    late(w, [(300, 420)], 4)
    orig_v = w.render
    def lost_midway():
        w.visible = (w.shots + 1) < 4
        return orig_v()
    w.render = lost_midway
    got = n.tap_at(300, 420)
    ok(not [c for c in w.clicks if max(abs(c[0] - 300), abs(c[1] - 420)) > 20],
       "tới «đích» bằng một nhịp DÀI thì chưa bấm: phải có thêm một nhịp ngắn xác nhận (con trỏ thật đang ở cách đích ~150px)", {"ok": got, "clicks": w.clicks, "con trỏ thật": (round(w.x), round(w.y))})
    # Cả màn hình tối đi ĐỀU sau khi chụp ảnh nền (không sinh ra vệt cỡ con trỏ nào) → vẫn phải chụp lại ảnh nền
    n, w = rig(clock=False)
    orig_d = w.render
    def dimmed():
        if w.shots + 1 == 3:
            w.base = np.clip(w.base.astype(np.int16) - 40, 0, 255).astype(np.uint8)
        return orig_d()
    w.render = dimmed
    got = n.tap_at(400, 700)
    ok(got is True and abs(w.clicks[0][0] - 400) <= 14 and abs(w.clicks[0][1] - 700) <= 14 and w.homes == 2 and any("TẠI CHỖ" in t for t in n.trace),
       "cả màn hình đổi đều (tối đi) sau khi chụp ảnh nền → làm mới ảnh nền TẠI CHỖ (không ghim góc lại) rồi bấm đúng", {"ok": got, "clicks": w.clicks, "homes": w.homes})

    # con trỏ KHÔNG dò ra + hai vật lạ đứng yên cách nhau đúng một quãng nhích thử
    wrong = []
    for target in ((400, 700), (300, 420), (560, 500), (100, 100), (60, 60)):
        for side in (-60, 60):
            for frm in (1, 2, 3):
                n, w = rig(visible=False, clock=False)
                late(w, [target, (target[0] + side, target[1])], frm)
                got = n.tap_at(*target)
                wrong += [(target, side, frm, got, w.clicks)] if (got or w.clicks) else []
    ok(wrong == [], "con trỏ không dò ra + hai vật đứng yên cách nhau đúng quãng nhích thử → không bấm (30 lượt, trước đây 20/48 lượt bấm sai)", wrong[:3])
    # hai nút tròn xám CÓ SẴN cách nhau 60px, con trỏ không dò ra
    wrong = []
    for target in ((300, 110), (420, 640)):
        n, w = rig(visible=False, clock=False)
        cv2.circle(w.base, (600, 250), 24, (242, 242, 242), -1)
        cv2.circle(w.base, target, 20, (150, 150, 150), -1)
        cv2.circle(w.base, (target[0] + 60, target[1]), 20, (150, 150, 150), -1)
        got = n.tap_at(*target)
        wrong += [(target, got, w.clicks)] if (got or w.clicks) else []
    ok(wrong == [], "hai nút tròn xám có sẵn cách nhau 60px, con trỏ không dò ra → không bấm", wrong)
    # một khối phẳng mới hiện ra (toast) có kèm icon tròn cỡ con trỏ, nằm đúng đích
    n, w = rig(clock=False)
    orig_r = w.render
    def toast():
        img = orig_r()
        if w.shots >= 3:
            cv2.rectangle(img, (150, 600), (450, 690), (60, 60, 60), -1)
            cv2.circle(img, (240, 646), 19, (230, 230, 230), -1)
            if w.visible:
                img = draw_pointer(img, w.x, w.y)
        return img
    w.render = toast
    n.tap_at(240, 646)
    ok(all(max(abs(c[0] - 240), abs(c[1] - 646)) <= 20 for c in w.clicks), "một thông báo nổi có icon tròn hiện ra đúng đích → không nhận icon làm con trỏ (có bấm thì đúng đích)", w.clicks)
    # đích nằm sát chỗ xuất phát: tới nơi ngay ở nhịp xác nhận đầu → phải có thêm một nhịp xác nhận nữa rồi mới bấm
    n, w = rig(clock=False)
    got = n.tap_at(150, 150)
    ok(got is True and abs(w.clicks[0][0] - 150) <= 14 and abs(w.clicks[0][1] - 150) <= 14 and w.shots >= 4,
       "đích sát chỗ xuất phát → vẫn đòi phép thử «đi – đứng yên – về» rồi mới bấm", {"clicks": w.clicks, "shots": w.shots})

    n, w = rig()
    w.swap_from = 2                                        # ảnh nền chụp lúc trang cũ còn đang trượt đi; từ ảnh sau là trang mới
    got = n.tap_at(400, 700)
    c = w.clicks[0] if w.clicks else None
    ok(got is True and c and abs(c[0] - 400) <= 14 and abs(c[1] - 700) <= 14 and w.homes == 2 and any("TẠI CHỖ" in t for t in n.trace),
       "màn hình đổi SAU khi chụp ảnh nền (chuyển trang xong muộn) → làm mới ảnh nền TẠI CHỖ rồi vẫn bấm đúng", {"ok": got, "clicks": w.clicks, "homes": w.homes})
    n, w = rig(button=(380, 720, 660, 840))
    n.tap_at(520, 780)
    ok(w.homes == 2, "một cái nút sáng lên (đổi vài % màn hình) KHÔNG bị coi là «màn hình đã đổi» → không chụp lại ảnh nền thừa", w.homes)
    n, w = rig()
    w.clock = True
    flip = {"k": 0}
    orig_render = w.render
    def flicker():                                         # màn hình đổi liên tục (video nền): mỗi ảnh một kiểu
        flip["k"] += 1
        w.base = make_screen(seed=flip["k"])[::(-1 if flip["k"] % 2 else 1)].copy()
        return orig_render()
    w.render = flicker
    got = n.tap_at(400, 700)
    ok(w.homes <= 2 * Nav.REANCHOR_MAX and (got is False or abs(w.clicks[0][0] - 400) <= 14), "màn hình đổi KHÔNG NGỪNG → chỉ chụp lại ảnh nền vài lần rồi thôi (không lặp vô hạn), không bấm bừa", {"ok": got, "homes": w.homes, "clicks": w.clicks})

    # BANNER TỰ ĐỔI / CHẠY HIỆU ỨNG (đo thật 2026-12-16, màn Home eFootball): một vùng lớn (~28% màn hình) cứ vài ảnh lại đổi hẳn nội dung.
    # Trước đây: mỗi lần như vậy ghim con trỏ về góc (mất quãng đã đi), hết lượt thì so với ảnh nền cũ không thấy con trỏ → hết 34 lần nhìn,
    # không bấm (2/17 lượt trong vòng kiểm 60 phút; giả lập: đích nằm trong banner 0/12). Giờ: màn hình đổi mà vẫn bám được con trỏ → đi
    # tiếp; mất dấu → ghép trên hai ảnh liền nhau / làm mới ảnh nền TẠI CHỖ (không ghim góc).
    def carousel(world, every, y0=380, y1=760):
        slides = []
        for sd in (31, 32, 33):
            rng = np.random.default_rng(sd)
            sl = np.zeros((y1 - y0, W, 3), np.uint8)
            for _ in range(14):
                x, y = int(rng.integers(0, W - 120)), int(rng.integers(0, y1 - y0 - 80))
                cv2.rectangle(sl, (x, y), (x + int(rng.integers(80, 260)), y + int(rng.integers(60, 200))), tuple(int(c) for c in rng.integers(30, 255, 3)), -1)
            cv2.putText(sl, "BANNER %d" % sd, (60, 200), cv2.FONT_HERSHEY_SIMPLEX, 3, (255, 255, 255), 10)
            slides.append(sl)
        orig = world.render

        def render():
            world.base[y0:y1] = slides[(world.shots // every) % len(slides)]
            return orig()
        world.render = render
        return slides, y0

    def carousel_runs(targets, everies, ring=False):
        hit, off, homes = 0, [], []
        for every in everies:
            for tx, ty in targets:
                n, w = rig()
                if ring:
                    w.ring = True
                    n.e.use_ring("green")
                carousel(w, every)
                got = n.tap_at(tx, ty)
                homes.append(w.homes)
                hit += bool(got and w.clicks and abs(w.clicks[0][0] - tx) <= 14 and abs(w.clicks[0][1] - ty) <= 14)
                off += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
        return hit, off, homes
    inside = ((400, 560), (200, 700), (600, 450))
    hit, off, homes = carousel_runs(inside, (3, 4, 5))
    ok(hit == 9 and off == [] and max(homes) <= 2,
       "đích NẰM TRONG banner tự đổi (mỗi 3–5 ảnh): bấm được 9/9, không ghim góc thêm (trước đây 0/9)", {"hit": hit, "off": off, "homes": homes})
    hit, off, homes = carousel_runs(((520, 1150), (186, 300), (600, 1250)), (1, 2, 3, 5))
    ok(hit == 12 and off == [], "đích ngoài banner, banner đổi mỗi 1–5 ảnh (con trỏ đi xuyên qua): bấm được 12/12", {"hit": hit, "off": off})
    hit, off, homes = carousel_runs(inside, (1, 2))
    ok(off == [], "banner đổi ở MỌI ảnh / cách một ảnh (khó nhất): có thể không bấm được, nhưng KHÔNG cú bấm nào lệch đích", {"hit": hit, "off": off})
    # con trỏ CÓ VIỀN MÀU (máy thật đang chạy kiểu này: vệt to ~1,6·D, chỉ nhận vệt mang màu viền)
    hit, off, homes = carousel_runs(inside, (3, 4, 5), ring=True)
    ok(hit == 9 and off == [] and max(homes) <= 2, "con trỏ có viền màu, đích trong banner tự đổi (mỗi 3–5 ảnh): bấm được 9/9", {"hit": hit, "off": off, "homes": homes})
    hit, off, homes = carousel_runs(((520, 1150), (186, 300), (600, 1250)), (1, 2, 3, 5), ring=True)
    ok(hit == 12 and off == [], "con trỏ có viền màu, đích ngoài banner (banner đổi mỗi 1–5 ảnh): bấm được 12/12", {"hit": hit, "off": off})
    hit, off, homes = carousel_runs(inside, (1, 2), ring=True)
    ok(off == [], "con trỏ có viền màu, banner đổi ở mọi ảnh / cách một ảnh: KHÔNG cú bấm nào lệch đích (%d/6 bấm được)" % hit, off)
    # vật GIỐNG CON TRỎ tự chạy trong banner (mỗi ảnh một chỗ, theo đường thẳng / ngẫu nhiên) trong lúc banner đổi slide: không được bị nhận
    # làm con trỏ → KHÔNG cú bấm nào lệch đích (có thể không bấm được)
    off_m, hit_m = [], 0
    for every in (3, 5):
        for kind in ("line", "rand"):
            for tx, ty in inside:
                n, w = rig()
                carousel(w, every)
                orig_m, rr = w.render, random.Random(every * 7 + len(kind))

                def mover(orig_m=orig_m, rr=rr, kind=kind, w=w):
                    k = w.shots
                    if kind == "line":
                        mx, my = 80 + (k * 47) % 600, 420 + (k * 29) % 300
                    else:
                        mx, my = rr.randint(60, 690), rr.randint(400, 740)
                    img = orig_m()
                    cv2.circle(img, (mx, my), R, (110, 110, 110), -1)
                    return img
                w.render = mover
                got = n.tap_at(tx, ty)
                hit_m += bool(got)
                off_m += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
    ok(off_m == [], "vật giống con trỏ tự chạy trong banner đang đổi slide: KHÔNG cú bấm nào lệch đích (%d/12 lượt bấm được)" % hit_m, off_m)
    # verify (bước kiểm «thứ cần bấm còn đó») KHÔNG BAO GIỜ được nhận ảnh mà chỗ đích mang nội dung của slide CŨ (ô vá lấy từ ảnh nền /
    # ảnh trước đã lỗi thời): nó sẽ thấy nút cũ và cho bấm lên slide mới. Ảnh đưa cho verify: quanh đích phải là slide ĐANG hiện, hoặc
    # còn nguyên con trỏ (không vá) — khi đó verify thật đọc hụt chữ và không bấm.
    fed, calls, hit_v, off_v = [], 0, 0, []
    for every in (2, 3, 4, 5):
        for tx, ty in inside:
            n, w = rig()
            slides, sy0 = carousel(w, every)

            def check(raw, w=w, tx=tx, ty=ty, slides=slides, sy0=sy0):
                nonlocal calls
                calls += 1
                got_px = np.asarray(raw)[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)
                same = np.abs(got_px - w.base[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)).max() <= 14
                if not same and any(np.abs(got_px - sl[ty - sy0 - 12:ty - sy0 + 13, tx - 12:tx + 13].astype(int)).max() <= 14 for sl in slides):
                    fed.append((every, tx, ty))        # chỗ đích trên ảnh là nội dung của một slide KHÁC slide đang hiện
                return bool(same)
            got = n.tap_at(tx, ty, verify=check)
            hit_v += bool(got)
            off_v += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
    ok(calls >= 6 and off_v == [] and hit_v >= 6, "đích trong banner + có bước kiểm verify: vẫn bấm được (%d/12), không cú nào lệch đích" % hit_v, {"calls": calls, "off": off_v})
    ok(fed == [], "verify không bao giờ nhận ảnh mà chỗ đích mang nội dung của slide CŨ (%d lần gọi)" % calls, fed)
    # cú nhích làm mới ảnh nền HỎNG (không ghép được đúng một cặp vệt): lệnh nhích cộng dồn vào lệnh đang chờ, lần nhìn sau vẫn bám đúng
    # con trỏ thật — không cú bấm nào lệch đích, và vẫn tới được đích
    # banner sang slide B đúng vài ảnh (lúc đó ảnh «đích chưa bị che» được dựng từ ảnh mới) rồi QUAY VỀ slide của ảnh nền: lần nhìn bấm
    # không còn «ảnh nền cũ» → ảnh dựng lúc slide B phải bị bỏ / dựng lại, verify không được đọc slide B
    fed2, notes2, hit2, off2 = [], 0, 0, []
    for s0 in range(2, 16):
        for span in (1, 2, 3):
            tx, ty = ((400, 764), (300, 376), (600, 762))[(s0 + span) % 3]      # đích SÁT MÉP banner: con trỏ vẫn bám được trên ảnh nền cũ, vành quanh đích chạm banner
            n, w = rig()
            slide_a, orig_b = w.base[380:760].copy(), w.render
            slide_b = np.full_like(slide_a, 60)
            cv2.rectangle(slide_b, (40, 40), (700, 340), (40, 90, 220), -1)

            def render_b(w=w, s0=s0, span=span, slide_a=slide_a, slide_b=slide_b, orig_b=orig_b):
                w.base[380:760] = slide_b if s0 <= w.shots + 1 < s0 + span else slide_a
                return orig_b()
            w.render = render_b

            def check2(raw, w=w, tx=tx, ty=ty, slide_b=slide_b):
                got_px = np.asarray(raw)[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)
                same = np.abs(got_px - w.base[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)).max() <= 14
                # quanh đích (±2·D, phần chạm banner) trên ảnh đưa cho verify phải là slide ĐANG hiện, không phải slide đã qua
                x0, x1 = tx - 70, tx + 70
                band_got = np.asarray(raw)[380:760][max(0, ty - 76 - 380):max(0, ty + 76 - 380), x0:x1].astype(int)
                band_now = w.base[380:760][max(0, ty - 76 - 380):max(0, ty + 76 - 380), x0:x1].astype(int)
                if band_got.size and np.abs(band_got - band_now).max() > 14 and (np.abs(band_got - band_now) > 14).mean() > 0.5:
                    fed2.append((s0, span, tx, ty))
                return bool(same)
            hit2 += bool(n.tap_at(tx, ty, verify=check2))
            notes2 += sum("dựng ở lần nhìn trước, nay quanh đích đã đổi" in t for t in n.trace)
            off2 += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
    ok(fed2 == [] and off2 == [] and notes2 >= 1 and hit2 >= 30,
       "banner sang slide khác rồi quay về: verify không đọc slide đã qua (nhánh kiểm lại chạy %d lần, bấm được %d/42)" % (notes2, hit2), {"fed": fed2[:3], "off": off2})
    # đích ĐỨNG YÊN nằm cạnh (cách ~68 px, ngoài vành kiểm 1,4·D kể cả khi con trỏ đáp lệch ±14 px) một dải tự đổi liên tục — như nút «Shop» trên thanh tab eFootball ngay trên
    # dải chữ chạy (đo thật: vành kiểm rộng ±2·D chạm dải đó → verify nhận ảnh còn con trỏ đè lên chữ → không bấm): phải bấm được, và ảnh
    # đưa cho verify phải thấy rõ đích (không còn con trỏ)
    # Mỗi lượt có trạng thái ngẫu nhiên RIÊNG (hạt giống = số thứ tự lượt, dãy liền 1..24, không bỏ lượt nào) và máy chưa học tỉ lệ di: kết quả không
    # phụ thuộc các ca chạy trước. Trước đây 6 lượt lấy tiếp dãy ngẫu nhiên của các ca trước, mà máy không viền ở cảnh này có lúc hết lượt nhìn nên từ
    # chối bấm → ca đạt hay hỏng tuỳ may rủi. Mốc BASE3 = số lượt bản 56d1acb (trước đợt sửa con trỏ 30-12) bấm được trên ĐÚNG 24 lượt này.
    BASE3, N3 = 21, 24          # đo 30-12: bản 56d1acb bấm được 21/24 (từ chối ở hạt giống 1, 3, 13), 0 cú lệch
    hit3, off3, seen3, missed3 = 0, [], [], []
    saved3 = Nav.rng, Nav.gain, Nav.gain_sure, Nav.tune
    try:
        for seed in range(1, N3 + 1):
            tx, ty = ((400, 312), (300, 828))[seed % 2]
            Nav.rng, Nav.gain, Nav.gain_sure, Nav.tune = random.Random(seed), None, None, None
            n, w = rig()
            orig_n = w.render

            def noisy(w=w, orig_n=orig_n, seed=seed):          # dải y 380–760 đổi nội dung ở MỌI ảnh (chữ chạy / hiệu ứng liên tục)
                band = np.random.default_rng(seed * 1000 + w.shots).integers(0, 255, (10, W // 40, 3)).astype(np.uint8)
                w.base[380:760] = cv2.resize(band, (W, 380), interpolation=cv2.INTER_NEAREST)
                return orig_n()
            w.render = noisy

            def check3(raw, w=w, tx=tx, ty=ty):
                clean = np.abs(np.asarray(raw)[ty - 12:ty + 13, tx - 12:tx + 13].astype(int) - w.base[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)).max() <= 14
                seen3.append(bool(clean))
                return bool(clean)
            got = bool(n.tap_at(tx, ty, verify=check3))
            hit3 += got
            missed3 += [] if got else [seed]
            off3 += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
    finally:
        Nav.rng, Nav.gain, Nav.gain_sure, Nav.tune = saved3
    ok(hit3 >= BASE3 and off3 == [] and len(seen3) >= hit3 and all(seen3),
       "đích đứng yên cạnh dải tự đổi liên tục: verify luôn thấy rõ đích, không cú nào lệch, bấm được %d/%d (bản 56d1acb: %d)" % (hit3, N3, BASE3),
       {"seen": seen3, "off": off3, "từ chối": missed3})
    # banner NHỎ (≤ 20% màn hình: mảng đổi chứa đích + con trỏ bị coi là «hiệu ứng rê chuột», không tính ảnh nền cũ) đổi slide đúng chỗ
    # đích: verify vẫn không được đọc slide đã qua
    fed4, calls4, off4, hit4 = [], 0, [], 0
    for every in (2, 3, 4, 5):
        for tx, ty in ((400, 470), (200, 520), (600, 450)):
            n, w = rig()
            slides4, sy4 = carousel(w, every, y0=380, y1=600)

            def check4(raw, w=w, tx=tx, ty=ty, slides4=slides4, sy4=sy4):
                nonlocal calls4
                calls4 += 1
                got_px = np.asarray(raw)[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)
                same = np.abs(got_px - w.base[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)).max() <= 14
                if not same and any(np.abs(got_px - sl[ty - sy4 - 12:ty - sy4 + 13, tx - 12:tx + 13].astype(int)).max() <= 14 for sl in slides4):
                    fed4.append((every, tx, ty))
                return bool(same)
            hit4 += bool(n.tap_at(tx, ty, verify=check4))
            off4 += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
    ok(fed4 == [] and off4 == [] and hit4 >= 8, "banner nhỏ (16%% màn hình) đổi slide đúng chỗ đích: verify không đọc slide đã qua (%d lần gọi, bấm được %d/12)" % (calls4, hit4), {"fed": fed4[:4], "off": off4})
    # NÚT SÁNG / SẪM ĐI khi con trỏ rê tới (hiệu ứng của iOS: cả nút sẫm ~19 mức xám) KHÔNG phải «quanh đích đã đổi»: bước kiểm trước cú bấm
    # vẫn phải nhận ảnh thấy rõ đích (không còn con trỏ) — kể cả khi đích sát mép nút (nửa vành trong nút, nửa ngoài)
    for tx, ty, where in ((520, 780, "giữa nút"), (402, 780, "sát mép trái nút"), (520, 742, "sát mép trên nút")):
        n, w = rig(button=(380, 720, 660, 840))
        plain = w.base.copy()
        cv2.putText(plain, "De sau", (380 + 70, 840 - 40), cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 122, 0), 3)
        seen5 = []

        def check5(raw, plain=plain, tx=tx, ty=ty, seen5=seen5):
            # sạch = chỗ đích chỉ khác ảnh «nút chưa sẫm» tối đa mức tô sẫm (con trỏ đè lên thì khác ~100 mức)
            d = np.abs(np.asarray(raw)[ty - 12:ty + 13, tx - 12:tx + 13].astype(int) - plain[ty - 12:ty + 13, tx - 12:tx + 13].astype(int)).max()
            seen5.append(int(d))
            return bool(d <= 25)
        got = n.tap_at(tx, ty, verify=check5)
        c = w.clicks[0] if w.clicks else None
        ok(got is True and c and abs(c[0] - tx) <= 14 and abs(c[1] - ty) <= 14 and not any("bước kiểm đọc ảnh hiện tại" in t for t in n.trace),
           "nút sẫm đi khi con trỏ rê tới (%s): verify thấy rõ đích, bấm đúng điểm" % where, {"ok": got, "clicks": w.clicks, "seen": seen5})
    after = []

    def fail_runs(when):
        hit_f, off_f, fails = 0, [], 0
        after.clear()
        for every in (3, 4, 5):
            for tx, ty in inside:
                n, w = rig()
                carousel(w, every)
                orig_went = n._went

                def went(a, b, mv, sure, n=n, orig_went=orig_went):
                    # mọi cặp vệt của cú nhích làm mới đều «không đi theo lệnh» cho tới khi đã hỏng đủ HAI lần làm mới (đếm theo nhật ký)
                    if (max(abs(mv[0]), abs(mv[1])) in (int(Nav.NUDGE * 1.6), int(int(Nav.NUDGE * 1.6) * 1.4)) and when(n.trace)
                            and sum("làm mới ảnh nền tại chỗ không được" in t for t in n.trace) < 2):
                        return False
                    return orig_went(a, b, mv, sure)
                n._went = went
                got = n.tap_at(tx, ty)
                fails += sum("làm mới ảnh nền tại chỗ không được" in t for t in n.trace)
                for k, t in enumerate(n.trace):
                    # ngay sau một cú nhích làm mới hỏng GIỮA phép thử đi–về: lần nhìn kế phải bám lại được con trỏ theo ĐÚNG cú nhích
                    # (lệnh còn chờ = cú nhích; cộng nhầm cả lệnh «đi» đã ghép xong thì không ghép được)
                    if "làm mới ảnh nền tại chỗ không được" in t and k and "đang thử đi–về thì màn hình đổi" in n.trace[k - 1]:
                        nxt = next((u for u in n.trace[k + 1:] if "vệt=" in u or "HAI ẢNH" in u or "vẫn bám" in u or "màn hình đã đổi" in u), "")
                        after.append(("HAI ẢNH" in nxt or "vẫn bám" in nxt or ("vệt=" in nxt and "CHƯA phân định" not in nxt)) or nxt)
                hit_f += bool(got and w.clicks and abs(w.clicks[0][0] - tx) <= 14 and abs(w.clicks[0][1] - ty) <= 14)
                off_f += [c for c in w.clicks if abs(c[0] - tx) > 14 or abs(c[1] - ty) > 14]
        return hit_f, off_f, fails
    hit_f, off_f, fails = fail_runs(lambda tr: True)
    ok(fails >= 9 and off_f == [] and hit_f == 9, "hai cú nhích làm mới ảnh nền đầu tiên đều hỏng (%d lần): không cú bấm nào lệch đích, vẫn bấm được %d/9" % (fails, hit_f), off_f)
    hit_f, off_f, fails = fail_runs(lambda tr: bool(tr) and "đang thử đi–về thì màn hình đổi" in tr[-1])
    ok(after and all(a is True for a in after), "sau cú nhích làm mới hỏng giữa phép thử đi–về: lần nhìn kế bám lại con trỏ theo đúng cú nhích (%d lần)" % len(after), [a for a in after if a is not True][:3])
    ok(fails >= 1 and off_f == [] and hit_f == 9, "cú nhích làm mới hỏng GIỮA phép thử đi–về (%d lần): không cú bấm nào lệch đích, vẫn bấm được %d/9" % (fails, hit_f), off_f)
    n, w = rig()
    carousel(w, 3)
    n.buying = True
    n.tap_at(400, 560)
    ok(not any(k in t for t in n.trace for k in ("TẠI CHỖ", "HAI ẢNH LIỀN NHAU", "so hai ảnh liền nhau", "vẫn bám được con trỏ", "làm mới ảnh nền")), "đang MUA → không dùng cách làm mới ảnh nền tại chỗ / ghép hai ảnh liền nhau (giữ cách cũ)", n.trace[-3:])

    print("\n== 3c. Cử chỉ: bấm giữ, vuốt ==")
    n, w = rig()
    ok(n.hold_at(636, 468, 1.3) is True and w.gestures == [("hold", w.gestures[0][1], w.gestures[0][2], 1.3)] and abs(w.gestures[0][1] - 636) <= 14 and abs(w.gestures[0][2] - 468) <= 14 and w.clicks == [],
       "bấm giữ: đưa con trỏ tới đúng chỗ rồi mới nhấn-giữ, không bấm thêm cú nào", w.gestures)
    n, w = rig(visible=False)
    ok(n.hold_at(636, 468, 1.3) is False and w.gestures == [], "con trỏ không tới nơi → KHÔNG nhấn giữ", w.gestures)
    for d, (sx, sy, sign) in {"left": (0.93 * W, 0.52 * H, (-1, 0)), "right": (0.07 * W, 0.52 * H, (1, 0)),
                              "up": (0.5 * W, 0.75 * H, (0, -1)), "down": (0.5 * W, 0.32 * H, (0, 1))}.items():
        n, w = rig()
        got = n.flick(d)
        g = w.gestures[0] if w.gestures else None
        good = got is True and g and g[0] == "swipe" and abs(g[1] - sx) <= 14 and abs(g[2] - sy) <= 14 \
            and (g[3] * sign[0] > 0 or sign[0] == 0 and g[3] == 0) and (g[4] * sign[1] > 0 or sign[1] == 0 and g[4] == 0)
        ok(good and (abs(g[3]) >= W if sign[0] else abs(g[4]) >= 0.3 * H),
           "vuốt %s: xuất phát đúng mép, kéo đúng hướng%s" % (d, ", dài hơn cả bề ngang (lật trang phải qua nửa màn hình)" if sign[0] else ""), g)
    n, w = rig()
    n.swipe(375, 1000, 375, 400)
    g = w.gestures[0]
    ok(g[3] == 0 and g[4] == round(-600 * Nav.SWIPE_GAIN), "vuốt theo toạ độ: bù phần con trỏ đi hụt khi kéo dài", g)
    n, w = rig(visible=False)
    ok(n.flick("left") is False and w.gestures == [], "không đưa được con trỏ tới điểm đầu → không vuốt", w.gestures)
    n, w = rig(visible=False)
    ok(n.swipe(375, 1000, 375, 400) is False and w.gestures == [], "vuốt theo toạ độ cũng vậy: không tới điểm đầu → không nhấn nút", w.gestures)
    # Điểm đầu cú vuốt: ngoài bước MUA bỏ phép thử «đi – về» (tốn ~1,5–2 s, đo thật); đang MUA thì giữ nguyên như cú bấm
    n, w = rig()
    NUDGED = "tới đích → phép thử đi–về: nhích"          # dòng nhật ký của nhịp «nhích ra» — chỉ có khi phép thử thật sự chạy
    ok(n.swipe(375, 1000, 375, 400) is True and not any(NUDGED in t for t in n.trace) and abs(w.gestures[0][1] - 375) <= 14 and abs(w.gestures[0][2] - 1000) <= 14,
       "vuốt ngoài bước MUA: con trỏ vẫn phải tới đúng điểm đầu (xác nhận bằng chuyển động) nhưng KHÔNG làm phép thử đi–về", n.trace)
    n, w = rig()
    n.buying = True
    ok(n.swipe(375, 1000, 375, 400) is True and any(NUDGED in t for t in n.trace), "vuốt trong bước MUA (buying): vẫn làm phép thử đi–về như cũ", n.trace)
    n, w = rig()
    with stepexec.careful_ocr(n):
        ok(n.swipe(375, 1000, 375, 400) is True and any(NUDGED in t for t in n.trace),
           "vuốt trong giai đoạn MUA (careful_ocr — bước bấm gói / lướt tìm gói): vẫn làm phép thử đi–về", n.trace)
    ok(n.swipe(375, 1000, 375, 400) is True and not any(NUDGED in t for t in n.trace), "ra khỏi giai đoạn MUA → lại bỏ phép thử", n.trace)
    n, w = rig()
    ok(n.tap_at(636, 468) is True and any(NUDGED in t for t in n.trace) and len(w.clicks) == 1, "cú BẤM thì luôn làm phép thử đi–về", n.trace)
    n, w = rig(visible=False)
    ok(n.swipe(375, 1000, 375, 400) is False and w.gestures == [], "bỏ phép thử nhưng con trỏ không thấy → vẫn không vuốt", w.gestures)

    print("\n== 3c2. Chờ màn hình đứng yên (stepexec.settle) thay cho chờ cố định 0,9 s ==")

    class Frames:
        """Ảnh chụp lần lượt theo danh sách (hết danh sách thì lặp ảnh cuối); đếm số lần chụp."""
        def __init__(self, seq):
            self.seq, self.shots = seq, 0

        def screenshot(self):
            self.shots += 1
            return self.seq[min(self.shots, len(self.seq)) - 1]
        changed_fraction = staticmethod(Eyes.changed_fraction)

    class SNav:
        def __init__(self, seq, buying=False):
            self.e, self.buying = Frames(seq), buying
    a = make_screen(); b = make_screen(seed=3); c = make_screen(seed=5)
    real_settle = stepexec.LOOK_SETTLE
    stepexec.LOOK_SETTLE = 0.9
    try:
        sn = SNav([a, a])
        t = time.time(); img = stepexec.settle(sn)
        ok(img is a and sn.e.shots == 2 and time.time() - t < 0.8, "màn hình đã đứng yên → trả ngay sau HAI ảnh giống nhau (ảnh dùng luôn làm lần nhìn)", {"shots": sn.e.shots, "s": time.time() - t})
        sn = SNav([b, c, a, a])
        img = stepexec.settle(sn)
        ok(img is a and sn.e.shots == 4, "đang chuyển cảnh (ảnh khác nhau) → chờ tới khi hai ảnh liền nhau giống nhau", sn.e.shots)
        moving = SNav([make_screen(seed=k) for k in range(200)])
        t = time.time(); img = stepexec.settle(moving)
        ok(img is not None and 0.85 <= time.time() - t < 1.8, "màn hình động KHÔNG ngừng (game) → chờ tối đa LOOK_SETTLE như trước rồi thôi", time.time() - t)
        sn = SNav([a, a], buying=True)
        t = time.time(); img = stepexec.settle(sn)
        ok(img is None and sn.e.shots == 0 and time.time() - t >= 0.85, "đang ở bước MUA → ngủ cố định LOOK_SETTLE như cũ, không chụp thêm", {"shots": sn.e.shots})
        sn = SNav([a, a]); sn.e.careful = False
        with stepexec.careful_ocr(sn):
            img = stepexec.settle(sn)
        ok(img is None and sn.e.shots == 0, "giai đoạn MUA (careful_ocr) → cũng ngủ cố định như cũ", {"shots": sn.e.shots})
        moving = SNav([make_screen(seed=k) for k in range(400)])
        t = time.time(); img = stepexec.settle(moving, cap=1.6)
        ok(img is not None and 1.5 <= time.time() - t < 2.4, "cap: bên gọi cho chờ lâu hơn (trang Cài đặt trượt ~1,5 s) thì chờ đúng chừng đó", time.time() - t)
        # _find_wait: lần nhìn LẠI dùng đúng ảnh của settle (không chụp thêm) và vẫn là HAI ảnh khác nhau
        class TNav:
            buying = False
            def __init__(self):
                self.e = Frames([a, a, a]); self.e.find_text = lambda needle, img=None: (100, 200)
        tn = TNav()
        pos = stepexec._find_wait(tn, ["Wi-Fi"], 0, None)
        ok(pos == (100, 200) and tn.e.shots == 3, "_find_wait: nhìn đầu (1 ảnh) + settle (2 ảnh, ảnh cuối = lần nhìn lại) — không chụp ảnh thứ 4", tn.e.shots)
    finally:
        stepexec.LOOK_SETTLE = real_settle

    print("\n== 3e. Máy xoay NGANG (game): chuột vẫn chạy theo trục dọc của máy, ảnh chụp thì xoay theo giao diện ==")
    # Đo thật trên iPhone 8 đang mở eFootball: «về góc» đưa con trỏ lên góc trên-PHẢI của ảnh ngang; +x của chuột = đi XUỐNG trên ảnh.
    from nav import Frame

    class Landscape(FakeEyes):
        """Mắt của máy đang xoay ngang: thế giới giả vẫn tính trong hệ trục của chuột (dọc); ảnh chụp là ảnh đó QUAY đi."""
        def __init__(self, world, rot):
            super().__init__(world)
            self.fr = Frame(rot, H, W)                      # ảnh chụp ngang: rộng H, cao W
            self.verified = []

        def screenshot(self):
            return self.fr.raw(self.w.render())

        def to_img(self, u, v):                             # điểm trong hệ trục chuột → điểm trên ảnh chụp ngang
            return (H - 1 - v, u) if self.fr.rot == "ccw" else (v, W - 1 - u)

        def find_text(self, needle, img=None, scale=2):
            if img is not None:
                self.verified.append(img.shape[:2])
            if needle != "Wi-Fi" or (self.w.label_until is not None and self.w.shots > self.w.label_until):
                return None
            return self.to_img(*self.LABEL_AT)

    def lrig(rot, **kw):
        n, w = rig(**kw)
        n.e = Landscape(w, rot)
        return n, w
    fr = Frame("ccw", H, W)
    ok(fr.pt(*Landscape(World(), "ccw").to_img(186, 831)) == (186, 831) and Frame("cw", H, W).pt(*Landscape(World(), "cw").to_img(186, 831)) == (186, 831)
       and fr.vec(100, 0) == (0, -100) and fr.vec(0, 100) == (100, 0) and Frame("cw", H, W).vec(100, 0) == (0, 100) and Frame(0, W, H).pt(5, 6) == (5, 6) and Frame(0).vec(3, 4) == (3, 4),
       "đổi điểm / quãng kéo giữa ảnh chụp và hệ trục của chuột (hai chiều xoay ngang + máy dọc)")
    probe = np.arange(H * W * 3, dtype=np.uint32).astype(np.uint8).reshape(W, H, 3)       # một ảnh ngang bất kỳ
    ok(all((Frame(r, H, W).raw(Frame(r, H, W).dev(probe)) == probe).all() for r in ("ccw", "cw", 0)) and Frame("ccw", H, W).dev(probe).shape[:2] == (H, W),
       "quay ảnh về hệ trục chuột rồi quay trả lại → đúng ảnh cũ")
    for rot in ("ccw", "cw"):
        side = "trên-phải" if rot == "ccw" else "dưới-trái"
        for name, (u, v) in {"giữa màn": (186, 831), "gần đáy": (400, 1150), "sát mép": (700, 600)}.items():
            n, w = lrig(rot)
            X, Y = n.e.to_img(u, v)
            got = n.tap_at(X, Y)
            c = w.clicks[0] if w.clicks else None
            ok(got is True and len(w.clicks) == 1 and abs(c[0] - u) <= 14 and abs(c[1] - v) <= 14 and n._fr.rot == rot,
               "máy ngang (góc «về» ở %s của ảnh), điểm %s: tự nhận ra hướng, bấm đúng 1 lần đúng chỗ" % (side, name), {"ok": got, "clicks": w.clicks, "rot": n._fr.rot})
        n, w = lrig(rot)
        got = tap_text(n, "Wi-Fi")
        ok(got is True and len(w.clicks) == 1 and abs(w.clicks[0][0] - 186) <= 14 and abs(w.clicks[0][1] - 831) <= 14 and n.e.verified and all(sz == (W, H) for sz in n.e.verified),
           "máy ngang (%s): bấm vào chữ — toạ độ tìm trên ảnh ngang, hàm kiểm «chữ còn đó không» nhận lại ảnh NGANG như ảnh chụp" % side, (w.clicks, n.e.verified[:2]))
        n, w = lrig(rot, label_until=2)
        ok(tap_text(n, "Wi-Fi") is False and w.clicks == [], "máy ngang (%s): chữ biến mất trước khi con trỏ tới → KHÔNG bấm" % side, w.clicks)
        n, w = lrig(rot)
        X, Y = n.e.to_img(636, 468)
        ok(n.hold_at(X, Y, 1.3) is True and w.gestures and w.gestures[0][0] == "hold" and abs(w.gestures[0][1] - 636) <= 14 and abs(w.gestures[0][2] - 468) <= 14,
           "máy ngang (%s): bấm giữ đúng chỗ" % side, w.gestures)
        # vuốt: hướng nói theo ẢNH (trái / phải / lên / xuống như người nhìn màn hình ngang), chuột phải kéo theo hệ trục của nó
        for d, ui in {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}.items():
            n, w = lrig(rot)
            got = n.flick(d)
            g = w.gestures[0] if w.gestures else None
            want = Frame(rot, H, W).vec(*ui)                # hướng chuột phải kéo
            good = got is True and g and g[0] == "swipe" and (g[3] * want[0] > 0 or (want[0] == 0 and g[3] == 0)) and (g[4] * want[1] > 0 or (want[1] == 0 and g[4] == 0))
            ok(good, "máy ngang (%s): vuốt %s trên màn hình → chuột kéo đúng hướng theo trục của nó %s" % (side, d, want), g)
        n, w = lrig(rot)
        x1, y1 = n.e.to_img(375, 600)
        n.swipe(x1, y1, x1 + 300, y1)                       # kéo 300px sang PHẢI trên ảnh ngang
        g = w.gestures[0] if w.gestures else None
        want = Frame(rot, H, W).vec(300, 0)
        ok(g and g[0] == "swipe" and (g[3], g[4]) == (round(want[0] * Nav.SWIPE_GAIN), round(want[1] * Nav.SWIPE_GAIN)) and abs(g[1] - 375) <= 14 and abs(g[2] - 600) <= 14,
           "máy ngang (%s): vuốt theo toạ độ — điểm đầu đúng chỗ, quãng kéo đổi sang trục của chuột" % side, g)
    n, w = lrig("ccw", visible=False)
    ok(n.tap_at(600, 300) is False and w.clicks == [], "máy ngang mà KHÔNG thấy con trỏ rời góc nào (không biết ảnh xoay chiều nào) → không bấm", w.clicks)
    n, w = lrig("ccw")
    ok(n.tap_at(H + 50, 20) is False and n.tap_at(20, W + 50) is False and w.clicks == [], "điểm cần bấm nằm ngoài màn hình → không bấm")
    n, w = lrig("ccw")
    n.tap_at(*n.e.to_img(186, 831))
    n.e = FakeEyes(w)                                       # app trở lại màn hình dọc
    w.clicks.clear()
    ok(n.tap_at(186, 831) is True and n._fr.rot == 0 and abs(w.clicks[0][0] - 186) <= 14 and abs(w.clicks[0][1] - 831) <= 14, "xoay ngang rồi về lại dọc: mỗi lần bấm tự xác định lại hướng", (n._fr.rot, w.clicks))

    # Ảnh DỌC mà hệ trục chuột vẫn XOAY (đo thật 2026-12-08, iPhone 8 đặt nằm ngang, mở Cài đặt sau eFootball): «về góc» đưa con trỏ lên góc
    # trên-PHẢI của ảnh dọc (749, 0), rời góc (50, 50) thì hiện ở ~(695, 55). Trước đây ảnh dọc luôn bị coi là «cùng chiều» → mọi lệnh di
    # lệch 90°, con trỏ kẹt ở mép trên, nút «Con trỏ» / «Setup» mở Cài đặt xong không bấm được gì.
    class Shots(FakeEyes):
        def __init__(self, world, imgs):
            super().__init__(world)
            self.imgs = list(imgs)

        def screenshot(self):
            return self.imgs.pop(0) if self.imgs else None

    def frame_of(corner, left):
        n, w = rig()
        base = make_screen()
        n.e = Shots(w, [draw_pointer(base, *left)] * 2)     # con trỏ đứng yên sau khi rời góc: hai lần nhìn thấy cùng chỗ
        return n._frame(draw_pointer(base, *corner))
    got = frame_of((W - 1, 0), (W - 1 - 50, 50))
    ok(got is not None and got.rot == "ccw" and got.pt(W - 1 - 50, 50) == (50, 50) and got.vec(0, 100) == (100, 0),
       "ảnh dọc, góc «về» ở trên-PHẢI → nhận ra hệ trục chuột xoay (ccw), lệnh di đổi theo", got and got.rot)
    got = frame_of((0, H - 1), (50, H - 1 - 50))
    ok(got is not None and got.rot == "cw", "ảnh dọc, góc «về» ở dưới-TRÁI → xoay cw", got and got.rot)
    got = frame_of((0, 0), (50, 50))
    ok(got is not None and got.rot == 0, "ảnh dọc bình thường (góc «về» trên-trái) → cùng chiều như trước", got and got.rot)
    n, w = rig()
    base = make_screen()
    n.e = Shots(w, [draw_pointer(base, W - 1 - 50, 50)] + [base] * 4)
    got = n._frame(base)
    ok(got is not None and got.rot == 0, "ảnh dọc: chấm cỡ con trỏ loé lên MỘT lần gần góc trên-phải → không tin hướng xoay, cùng chiều như trước", got and got.rot)
    n, w = rig()
    n.e = Shots(w, [base, draw_pointer(base, 50, 50)])
    got = n._frame(base)
    ok(got is not None and got.rot == 0 and n._frame_shot is not None, "ảnh dọc: con trỏ hiện CHẬM (lần nhìn đầu chưa thấy) → nhìn lại, thấy ở góc trên-trái", got and got.rot)
    n, w = rig()
    n.e = Shots(w, [make_screen()] * 4)
    got = n._frame(make_screen())
    ok(got is not None and got.rot == 0, "ảnh dọc mà không thấy con trỏ rời góc → vẫn cùng chiều như trước (không bỏ bấm)", got and got.rot)
    n, w = rig()
    n.e = Shots(w, [])
    got = n._frame(make_screen())
    ok(got is not None and got.rot == 0, "ảnh dọc, chụp ảnh xem hướng bị lỗi → cùng chiều như trước", got and got.rot)

    class SlowShow(Landscape):
        """Con trỏ hiện ra CHẬM sau khi rời góc (đo thật: lần đầu ở một màn mới) — ảnh xem hướng thứ nhất chưa thấy nó.
        Ghi lại (số ảnh, số lệnh di) ở mỗi lần chụp."""
        def __init__(self, world, rot, hidden):
            super().__init__(world, rot)
            self.hidden, self.log = hidden, []

        def screenshot(self):
            self.w.visible = self.w.shots + 1 not in self.hidden
            self.log.append(self.w.moves)
            return super().screenshot()
    n, w = rig()
    n.e = SlowShow(w, "ccw", {2})                           # ảnh 1 = ảnh nền, ảnh 2 = lần xem hướng đầu (con trỏ chưa hiện)
    got = n.tap_at(*n.e.to_img(186, 831))
    ok(got is True and w.homes == 2 and abs(w.clicks[0][0] - 186) <= 14 and abs(w.clicks[0][1] - 831) <= 14,
       "máy ngang, con trỏ hiện chậm ở lần xem hướng đầu → NHÌN LẠI (không ghim góc lại từ đầu), vẫn bấm đúng chỗ", (got, w.homes, w.clicks))
    n, w = rig()
    n.e = SlowShow(w, "ccw", set())
    n.tap_at(*n.e.to_img(186, 831))
    ok(len(n.e.log) >= 3 and n.e.log[2] > n.e.log[1],
       "máy ngang: ảnh xem hướng (con trỏ đã rời góc) dùng luôn làm lần nhìn đầu — ảnh kế tiếp chụp SAU lệnh di mới, không chụp lại tại chỗ", n.e.log[:4])

    class Both(Landscape):                                  # ảnh gây nhầm: «con trỏ» hiện ở cả hai góc cùng lúc — ở MỌI lần xem hướng (kể cả lần
        def screenshot(self):                               # xem lại): vệt giả nhấp nháy, có ở ảnh sau mà không có ở ảnh nền
            img = super().screenshot().copy()
            if self.w.shots % 2 == 0:
                cv2.circle(img, (60, W - 60), R, (70, 70, 70), -1)
            return img
    n, w = lrig("ccw")
    n.e = Both(w, "ccw")
    ok(n.tap_at(600, 300) is False and w.clicks == [], "không phân định được hướng (dấu hiệu con trỏ ở hai góc) → KHÔNG bấm, không đoán", w.clicks)
    n, w = lrig("ccw")
    n.e = Both(w, "ccw")
    n.tap_at(600, 300)
    ok(any("xem hướng màn hình thêm một lần" in t for t in n.trace), "không phân định được hướng ở lần đầu → ghim góc lại, xem thêm MỘT lần rồi mới bỏ cuộc", n.trace[-3:])

    class Turning(Landscape):                               # ảnh chụp ĐỔI chiều giữa lúc đang đưa con trỏ (ngang → dọc) từ ảnh thứ `at`
        at = 5

        def screenshot(self):
            return super().screenshot() if self.w.shots + 1 < self.at else self.w.render()
    for at in (3, 5, 8):
        n, w = lrig("ccw")
        n.e = Turning(w, "ccw")
        n.e.at = at
        X, Y = n.e.to_img(186, 831)
        ok(n.tap_at(X, Y) is False and w.clicks == [], "ảnh chụp đổi cỡ / chiều GIỮA lúc đưa con trỏ (từ ảnh thứ %d) → toạ độ đích không còn đúng → KHÔNG bấm" % at, w.clicks)

    seen_steady = []

    class Spy(FakeEyes):                                    # trong lúc đưa con trỏ, cách quay ảnh THẲNG của máy phải được giữ nguyên
        def screenshot(self):
            seen_steady.append(Eyes._steady.get(None, 0))
            return super().screenshot()
    n, w = rig()
    n.e = Spy(w)
    got = n.tap_at(400, 700)
    ok(got is True and len(seen_steady) > 2 and seen_steady[0] == 0 and all(s > 0 for s in seen_steady[1:]) and Eyes._steady.get(None, 0) == 0,
       "tap_at: ảnh NỀN đầu tiên chụp ngoài «steady» (được xét lại cách quay — bước bấm toạ độ không có lần nhìn nào trước), mọi ảnh sau giữ "
       "nguyên cách quay; xong thì nhả", (got, seen_steady[:5], Eyes._steady.get(None)))
    seen_steady.clear()
    n, w = rig(visible=False)
    n.e = Spy(w)
    ok(n.tap_at(400, 700) is False and Eyes._steady.get(None, 0) == 0, "không tới nơi (không bấm) → cũng nhả «steady»", Eyes._steady.get(None))

    print("\n== 3d. Lệnh xuống board: gửi liền mạch, bấm giữ luôn nhả, không bấm đôi ==")
    class FakeSerial:
        """Cổng serial giả: trả "OK <lệnh>" cho mỗi dòng nhận được. `feed` = các MẨU dữ liệu board «nhả» dần
        (mỗi lần đọc một mẩu) thay cho câu trả lời tự sinh — để dựng cảnh dòng về nửa chừng, dòng lạ chen vào…"""
        def __init__(self, drop=(), feed=None, early=None):
            self.writes, self.queue, self.timeout, self.drop = [], b"", 2.0, set(drop)
            self.feed, self.reads = (list(feed) if feed is not None else None), 0
            self.early = list(early or [])     # các mẩu tới TRƯỚC khi lệnh kế được ghi (câu trả lời muộn của lệnh trước)
        def reset_input_buffer(self): self.queue = b""
        def flush(self): pass
        def write(self, data):
            if data == b"ping\n":                # lệnh mồi (Hands._prime — test_prime.py): board trả lời ngay; không tính vào chuỗi lệnh đang xét
                self.queue += b"pong\n"; return
            self.writes.append(data.decode())
            if self.feed is not None:
                return
            for line in data.decode().split("\n"):
                if line and line not in self.drop:
                    self.queue += ("OK " + ("ble=connected" if line == "status" else line.split(" ")[0]) + "\n").encode()
        @property
        def in_waiting(self): return len(self.queue)
        def read(self, n=1):
            self.reads += 1
            if self.early and not self.writes:
                self.queue += self.early.pop(0)
            elif self.feed and self.writes:
                self.queue += self.feed.pop(0)
            if not self.queue:
                REAL_SLEEP(0.002)
            out, self.queue = self.queue[:n], self.queue[n:]
            return out
    def board(**kw):
        h = Hands.__new__(Hands); h.ser = FakeSerial(**kw); h._rx, h._sent_at = b"", 0.0; return h
    handsmod.time.sleep = lambda s: None
    h = board()
    r = h.burst(["down", "move -900 0", "up"], wait=0.2)
    ok(h.ser.writes == ["down\nmove -900 0\nup\n"] and r == ["OK down", "OK move", "OK up"], "burst: cả chuỗi lệnh đi trong MỘT lần ghi (nhấn-kéo-nhả không bị ngắt quãng)", h.ser.writes)
    h = board()
    ok(h.click() == "OK click" and h.ser.writes == ["click\nmove 1 0\nmove -1 0\n"], "bấm: KHÔNG nhích trước cú bấm (iOS bỏ qua cú bấm ngay sau khi con trỏ nhúc nhích) → bấm đúng MỘT lần, nhích-về sau khi nhả", h.ser.writes)
    h = board(drop={"click"})
    ok(not h.click().startswith("OK click") and len(h.ser.writes) == 1, "bấm mà mất phản hồi → KHÔNG tự bấm lại (tránh bấm đôi)", h.ser.writes)
    h = board()
    naps = []
    handsmod.time.sleep = lambda s: naps.append(round(s, 2))
    got = h.swipe(-900, 0)
    handsmod.time.sleep = lambda s: None
    again = "up\nmove 1 0\nmove -1 0\n"
    ok(got is True and h.ser.writes[0] == "move 1 0\nmove -1 0\ndown\nmove -900 0\nup\nmove 1 0\nmove -1 0\n", "vuốt: nhấn → kéo → nhả liền một mạch", h.ser.writes)
    ok(h.ser.writes[1:] == [again, again] and [x for x in naps if x in Hands.RELEASE_AGAIN] == list(Hands.RELEASE_AGAIN),
       "sau cú kéo: nghỉ rồi báo «đã nhả» thêm 2 lần (gói nhả đầu hay bị rớt sau loạt gói kéo dồn dập → trang kẹt lưng chừng)", (h.ser.writes[1:], naps))
    h = board(drop={"up"})
    ok(h.swipe(0, -400) is False and len(h.ser.writes) == 3 and all(x.startswith("up\n") for x in h.ser.writes[1:]), "vuốt mà không thấy xác nhận «nhả» → vẫn gửi nhả lại, và báo «không chắc»", h.ser.writes)
    h = board()
    ok(h.hold(1.0) is True and h.ser.writes[0].endswith("down\n") and h.ser.writes[1].startswith("up\n"), "bấm giữ: nhấn … nhả", h.ser.writes)
    h = board()
    def boom(s): raise KeyboardInterrupt()
    handsmod.time.sleep = boom
    try:
        h.hold(1.0); raised = False
    except KeyboardInterrupt:
        raised = True
    handsmod.time.sleep = lambda s: None
    ok(raised and any(w.startswith("up\n") for w in h.ser.writes), "bấm giữ bị ngắt giữa chừng → VẪN gửi lệnh nhả (chuột không kẹt ở trạng thái nhấn)", h.ser.writes)
    class Flaky(FakeSerial):                         # cổng rớt đúng lúc đọc phản hồi của lệnh «nhấn» (lệnh đã ghi ra rồi)
        boom = True
        def read(self, n=1):
            if Flaky.boom and self.writes:
                Flaky.boom = False
                raise OSError("cổng serial rớt")
            return super().read(n)
    for what, fn in (("bấm giữ", lambda hh: hh.hold(0.1)), ("vuốt", lambda hh: hh.swipe(-300, 0))):
        Flaky.boom = True
        h = board(); h.ser = Flaky()
        try:
            fn(h); raised = False
        except OSError:
            raised = True
        ok(raised and any(w.startswith("up\n") for w in h.ser.writes[1:]),
           "%s: lệnh «nhấn» đã ghi ra rồi mà cổng lỗi giữa chừng → VẪN gửi lệnh nhả (trước đây nút có thể kẹt ở trạng thái nhấn)" % what, h.ser.writes)

    # --- đọc phản hồi của board: trả NGAY khi có câu trả lời của chính lệnh đó ---
    h = board()
    t0 = time.time(); r = h.send("move 110 0", wait=3.0); dt = time.time() - t0
    ok(r == "OK move" and dt < 0.3, "có câu trả lời là trả về NGAY (không chờ thêm cho hết giờ)", (r, round(dt, 2)))
    h = board(feed=[b"OK mo", b"", b"ve\nOK cl", b"ick\n"])
    ok(h.send("click") == "OK click", "phản hồi MUỘN của lệnh trước («OK move») không bị nhận nhầm; dòng về nửa chừng được ghép lại cho trọn", h.ser.writes)
    h = board(feed=[b"[D][BLE] notify queued\n"])
    t0 = time.time(); r = h.send("key enter"); dt = time.time() - t0
    ok(r == "[D][BLE] notify queued" and 0.45 <= dt < 1.2, "chỉ có dòng lạ → chờ hết ~0,5s rồi trả dòng lạ (bên gọi coi là «không chắc»)", (r, round(dt, 2)))
    h = board(feed=[])
    t0 = time.time(); r = h.send("click"); dt = time.time() - t0
    ok(r == "" and 0.45 <= dt < 1.2, "board im lặng → trả chuỗi rỗng sau ~0,5s", (r, round(dt, 2)))
    h = board(feed=[b"ERR not-connected\n"])
    t0 = time.time(); r = h.send("click", wait=3.0)
    ok(r == "ERR not-connected" and time.time() - t0 < 0.3, "board từ chối (ERR…) → trả ngay")
    ok(board(feed=[b"pong\n"]).send("ping") == "pong" and board(feed=[b"NAME iPhoneFarm-01\n"]).send("whoami") == "NAME iPhoneFarm-01"
       and board(feed=[b"OK ble=connected\n"]).send("status") == "OK ble=connected", "ping / whoami / status: nhận đúng kiểu câu trả lời riêng của chúng")
    h = board(feed=[b"OK move\nOK mo", b"ve\n", b"OK click\n"])
    ok(h.burst(["move 1 0", "move -1 0", "click"], wait=0.3) == ["OK move", "OK move", "OK click"], "burst cũng ghép dòng về nửa chừng")
    h = board()
    h.send("move 5 0"); h.send("key enter"); h.burst(["move 1 0", "move -1 0"])
    p0 = h.presses
    h.click(); p1 = h.presses
    h.swipe(10, 0); p2 = h.presses
    h.hold(0.3); p3 = h.presses
    ok((p0, p1, p2, p3) == (0, 1, 2, 3), "đếm số lần NHẤN nút: di chuột / phím không tính; bấm, vuốt, giữ mỗi thứ +1 (để biết một cử chỉ hỏng đã kịp chạm vào máy chưa)", (p0, p1, p2, p3))
    class DropBle(FakeSerial):                       # Bluetooth rớt đúng lúc đang giữ: lệnh nhả bị board từ chối
        def write(self, data):
            if data == b"ping\n": return super().write(data)
            self.writes.append(data.decode())
            for line in data.decode().split("\n"):
                if line:
                    self.queue += (("ERR not-connected" if (line == "up" and not self.back) else "OK " + line.split(" ")[0]) + "\n").encode()
    h = board(); h.ser = DropBle(); h.ser.back = False; waited = []
    def reconnect(t):
        waited.append(t); h.ser.back = True; return True
    h.wait_connected = reconnect
    got = h.hold(0.2)
    ok(got is True and waited == [8] and sum(1 for w_ in h.ser.writes if w_.startswith("up\n")) == 2,
       "đang giữ thì Bluetooth rớt (lệnh nhả bị từ chối) → CHỜ nối lại rồi nhả lần nữa, không bỏ mặc nút ở trạng thái nhấn", (got, waited, h.ser.writes))
    h = board(); h.send("move 1 0"); real = []
    handsmod.time.sleep = lambda s: real.append(round(s, 3))
    h.send("move 1 0"); handsmod.time.sleep = lambda s: None
    ok(len(real) == 1 and 0 < real[0] <= Hands.MIN_GAP, "hai lệnh liền nhau được giãn ra một nhịp nhỏ (không dồn sự kiện sát nhau)", real)
    # --- vừa NHẢ nút (bấm) thì chưa cho con trỏ di xa ngay: cú bấm thành cú kéo văng (đo thật: trang Cài đặt trôi tuột, 0/2 lần bấm ăn) ---
    for after, label in (("home", "ghim con trỏ về góc"), ("move 300 0", "di chuột")):
        h = board(); naps = []
        handsmod.time.sleep = lambda s: naps.append(s)
        h.click(); naps.clear(); h.send(after)
        handsmod.time.sleep = lambda s: None
        ok(len(naps) == 1 and Hands.AFTER_RELEASE - 0.1 <= naps[0] <= Hands.AFTER_RELEASE + 0.2,
           "%s NGAY sau cú bấm → chờ ~%.1fs cho iOS nhận xong cú nhả" % (label, Hands.AFTER_RELEASE), naps)
    h = board(); naps = []
    handsmod.time.sleep = lambda s: naps.append(s)
    h.click(); naps.clear(); h.send("key enter")
    handsmod.time.sleep = lambda s: None
    ok(all(s <= Hands.MIN_GAP for s in naps), "phím bấm sau cú bấm chuột: không phải chờ thêm (chỉ nhịp giãn thường)", naps)
    h = board(); naps = []
    handsmod.time.sleep = lambda s: naps.append(s)
    h.send("move 5 0"); naps.clear(); h.send("move 5 0")
    handsmod.time.sleep = lambda s: None
    ok(all(s <= Hands.MIN_GAP for s in naps), "di chuột liên tiếp (không có cú bấm xen giữa) → không chậm đi", naps)
    # --- «con trỏ đã nằm yên ở góc» (Hands.at_corner — nav anchor dựa vào đó để khỏi chờ thêm) ---
    h = board(); fresh = h.at_corner(0)
    h.send("home"); now_, later = h.at_corner(3600), h.at_corner(0)
    h.send("status"); asked = h.at_corner(0)
    gone = []
    for act in (lambda: h.move(3, 0), lambda: h.click(), lambda: h.hold(0.01), lambda: h.swipe(50, 0), lambda: h.press(0.02), lambda: h.key("enter")):
        h = board(); h.send("home"); act(); gone.append(h.at_corner(0))
    h = board(drop={"home"}); h.send("home"); lost_ = h.at_corner(0)
    ok((fresh, now_, later, asked, lost_) == (False, False, True, True, False) and gone == [False] * 6,
       "«đã ở góc» chỉ khi board báo xong lệnh home, đã nghỉ đủ, và từ đó không có lệnh nào khác (di, bấm, giữ, vuốt, gõ phím)", (fresh, now_, later, asked, lost_, gone))
    # --- cú bấm CÓ GIỮ (Hands.press / CLICK_HOLD, chỉ để đo: farm run … --press) ---
    UP = "up\nmove 1 0\nmove -1 0\n"
    class PNav: pass
    def pnav(h, keep):
        n_ = PNav(); n_.h = h; h.CLICK_HOLD = keep; h.wait_connected = lambda t: True
        return n_
    h = board(); r = stepexec.click(pnav(h, 0.0))
    ok(Hands.CLICK_HOLD == 0 and r == (True, "", True) and h.ser.writes == ["click\nmove 1 0\nmove -1 0\n"],
       "mặc định CLICK_HOLD = 0 → vẫn đúng lệnh `click` như trước giờ", (Hands.CLICK_HOLD, h.ser.writes))
    h = board(); naps = []
    def nap(s):                                      # (nghỉ bao lâu, lúc đó đã ghi mấy lượt) — stepexec dùng chung `time`; quãng GIỮ thì nghỉ thật
        naps.append((round(s, 2), len(h.ser.writes)))
        if len(h.ser.writes) == 1: REAL_SLEEP(s)
    handsmod.time.sleep = nap
    n_ = pnav(h, 0.1); r = stepexec.click(n_)
    handsmod.time.sleep = lambda s: None
    held = [s for s, k in naps if k == 1]            # quãng đầu ~0,1 s; sau đó chỉ có thể là các mẩu nghỉ bù khi sleep() dậy sớm
    ok(r == (True, "", True) and h.ser.writes == ["down\n", UP] and h.presses == 1 and n_._hid_sent == 1
       and naps[0] == (Hands.CLICK_DWELL, 0) and held and 0.05 <= held[0] <= 0.1 and all(s <= 0.02 for s in held[1:]),
       "CLICK_HOLD 0,1: đứng yên CLICK_DWELL → nhấn (KHÔNG nhích trước) → giữ ~0,1 s → nhả + nhích-về, đúng MỘT cú nhấn", (r, h.ser.writes, naps))
    naps = []
    handsmod.time.sleep = lambda s: naps.append(s)
    h.send("home")
    handsmod.time.sleep = lambda s: None
    ok(naps and naps[0] >= Hands.AFTER_RELEASE - 0.1, "vừa nhả cú bấm có giữ mà ghim góc → cũng chờ AFTER_RELEASE (không thành cú kéo văng)", naps)
    h = board(drop={"down"}); r = stepexec.click(pnav(h, 0.1))
    ok(r[0] is False and r[2] is True and h.ser.writes == ["down\n", UP], "mất phản hồi của lệnh nhấn → vẫn nhả, KHÔNG nhấn lại, báo «không chắc» (acted)", (r, h.ser.writes))
    h = board(drop={"up"}); r = stepexec.click(pnav(h, 0.1))
    ok(r[0] is False and r[2] is True and h.ser.writes == ["down\n", UP, UP] and h.presses == 1, "không thấy xác nhận nhả → nhả thêm lần nữa, báo «không chắc», không nhấn lại", (r, h.ser.writes))
    h = board(); h.ser = DropBle(); h.ser.back = False; n_ = pnav(h, 0.1); waited = []
    def reconnect2(t): waited.append(t); h.ser.back = True; return True
    h.wait_connected = reconnect2; r = stepexec.click(n_)
    ok(r == (True, "", True) and waited == [8] and h.ser.writes == ["down\n", UP, UP], "Bluetooth rớt đúng lúc đang giữ → chờ nối lại rồi nhả lần nữa", (r, waited, h.ser.writes))
    class Off(FakeSerial):                           # chưa nối Bluetooth: board từ chối cả lệnh nhấn; nối lại sau `ups` lần chờ
        def write(self, data):
            if data == b"ping\n": return super().write(data)
            self.writes.append(data.decode())
            for line in data.decode().split("\n"):
                if line: self.queue += (("OK " + line.split(" ")[0] if self.on else "ERR not-connected") + "\n").encode()
    h = board(); h.ser = Off(); h.ser.on = False; n_ = pnav(h, 0.1); r = stepexec.click(n_)
    ok(r[0] is False and r[2] is False and sum(w_ == "down\n" for w_ in h.ser.writes) == 3, "board từ chối CHÍNH lệnh nhấn (chưa nối) → thử lại như lệnh `click`, báo chắc chắn chưa bấm", (r, h.ser.writes))
    h = board(); h.ser = Off(); h.ser.on = False; n_ = pnav(h, 0.1)
    def turn_on(t): h.ser.on = True; return True
    h.wait_connected = turn_on; r = stepexec.click(n_)
    ok(r == (True, "", True) and h.ser.writes == ["down\n", UP, "down\n", UP], "…nối lại được thì bấm đúng một cú", (r, h.ser.writes))
    for what, exc in (("cổng lỗi", OSError), ("bị ngắt (Ctrl+C)", KeyboardInterrupt)):
        h = board(); n_ = pnav(h, 0.1)
        if exc is OSError:
            Flaky.boom = True; h.ser = Flaky()
        else:
            def cut(s, h=h):                             # ngắt ĐÚNG lúc đang giữ nút (đã ghi lệnh nhấn), không phải lúc đứng yên trước đó
                if len(h.ser.writes) == 1: raise KeyboardInterrupt()
            handsmod.time.sleep = cut
        try:
            stepexec.click(n_); raised = None
        except BaseException as e:
            raised = type(e)
        handsmod.time.sleep = lambda s: None
        ok(raised is exc and h.ser.writes[0] == "down\n" and h.ser.writes[1:] == [UP] and n_._hid_sent == 1,
           "%s ngay sau lệnh nhấn → VẪN gửi lệnh nhả, lỗi nổi lên như cũ, đã đếm là có thể đã chạm" % what, (raised, h.ser.writes))
    # quãng giữ THẬT, đo ở cổng: từ lúc lệnh nhấn ra khỏi cổng (flush xong) tới lúc ghi lệnh nhả. Trước đây mốc nhả tính từ TRƯỚC khi gửi → lệnh nhấn
    # phải chờ câu trả lời còn nợ của lệnh trước (~0,25 s) là hết giờ giữ ngay khi vừa nhấn, dù báo cáo vẫn ghi «giữ 0,1 s».
    class Timed(FakeSerial):
        chatty, slow = False, 0.0                    # chatty: board in log liên tục thay vì trả lời lệnh nhấn; slow: ghi xong mà cổng xả chậm
        t_down = t_up = None
        def write(self, data):
            if data.startswith(b"up") and self.t_up is None: self.t_up = time.perf_counter()
            super().write(data)
        def flush(self):
            if self.writes == ["down\n"]:
                REAL_SLEEP(self.slow); self.t_down = time.perf_counter()
        def read(self, n=1):
            if self.chatty and self.writes == ["down\n"] and time.perf_counter() - self.t_down < 0.5:      # (có hạn: code sai thì ca này hỏng, không treo)
                REAL_SLEEP(0.01); return b"[D][BLE] log\n"
            return super().read(n)
    for what, owed, gap, drop, chatty, slow, seen in (
            ("bình thường", False, False, (), False, 0.0, True),
            ("lệnh trước còn nợ câu trả lời (phải chờ board im rồi mới ghi lệnh nhấn)", True, False, (), False, 0.0, True),
            ("vừa gửi lệnh khác xong (chờ nhịp MIN_GAP)", False, True, (), False, 0.0, True),
            ("cổng xả chậm sau khi ghi", False, False, (), False, 0.06, True),
            ("nợ câu trả lời + board không trả lời lệnh nhấn", True, False, ("down",), False, 0.0, False),
            ("board in log liên tục, không trả lời lệnh nhấn", False, False, ("down",), True, 0.0, False)):
        h = board(); h.ser = Timed(drop=drop); h.ser.chatty, h.ser.slow, h._owed = chatty, slow, owed
        if gap: h._sent_at = time.time()
        handsmod.time.sleep = REAL_SLEEP
        try:
            t0 = time.perf_counter(); r = h.press(0.1); waited = h.ser.t_down - t0
        finally:
            handsmod.time.sleep = lambda s: None
        held = h.ser.t_up - h.ser.t_down
        ok(0.1 <= held < 0.16 and r == ("OK down" if seen else "", True) and h.ser.writes == ["down\n", UP] and h.presses == 1 and (waited > 0.2 or not owed)
           and h._owed is (not seen),
           "giữ 0,1 s — %s → nút được giữ đủ 0,1 s, không dài hơn đáng kể, nhấn đúng một lần" % what, (round(held, 4), round(waited, 3), r, h.ser.writes))
    # --- nhịp WAKE sau cú bấm: ngay / muộn / không gửi (Hands.CLICK_WAKE, chỉ để đo: farm run … --wake) ---
    WK = "move 1 0\nmove -1 0\n"
    WKS = WK + "status\n"                            # nhịp gửi khi lệnh trước còn thiếu câu trả lời: kèm `status` để biết chắc mọi câu trả lời cũ đã tới hết
    def wnav(mode, keep=0.0, ser=None, **kw):
        """Board + dòng sự kiện `ev`: ("nghỉ", giây) và ("gửi", chữ ghi ra cổng) theo đúng thứ tự."""
        h = board(**kw); ev = []
        if ser is not None: h.ser = ser
        n_ = pnav(h, keep)
        if mode is not None: h.CLICK_WAKE = mode
        put = h.ser.write
        h.ser.write = lambda data: (data == b"ping\n" or ev.append(("gửi", data.decode())), put(data))[1]      # (lệnh mồi: không ghi)
        return h, n_, ev
    def play(fn, ev, real=False, cut=None):
        """Chạy `fn`, ghi mọi quãng nghỉ vào `ev`; quãng giữ nút (ngay sau `down`) luôn nghỉ thật. `cut` = quãng nghỉ thứ mấy SAU lệnh nhả thì bị ngắt."""
        def nap(s):
            last = next((x[1] for x in reversed(ev) if x[0] == "gửi"), "")
            ev.append(("nghỉ", round(s, 2)))
            if cut and last in cut: raise KeyboardInterrupt()
            if real or last == "down\n": REAL_SLEEP(s)
        handsmod.time.sleep = nap
        try:
            return fn()
        finally:
            handsmod.time.sleep = lambda s: None
    def flat(ev):                                    # bỏ các mẩu nghỉ của quãng giữ nút (độ dài đã đo ở ca `press`)
        return [x for i, x in enumerate(ev) if not (x[0] == "nghỉ" and next((y[1] for y in reversed(ev[:i]) if y[0] == "gửi"), "") == "down\n")]
    D0 = ("nghỉ", Hands.CLICK_DWELL)
    for mode in (None, "now"):
        got = []
        for keep in (0.0, 0.05):
            h, n_, ev = wnav(mode, keep); r = play(lambda: stepexec.click(n_), ev)
            got.append((r, flat(ev), h.presses, h._wake_due))
        ok(Hands.CLICK_WAKE == "now" and got == [((True, "", True), [D0, ("gửi", "click\n" + WK)], 1, False), ((True, "", True), [D0, ("gửi", "down\n"), ("gửi", UP)], 1, False)],
           "wake %s → đúng chuỗi lệnh và nhịp cũ: WAKE liền mạch với lệnh nhả, không quãng nghỉ nào thêm (click và press)" % ("không đặt" if mode is None else "now"), got)
    for mode, tail in (("late", [("nghỉ", 0.4), ("gửi", WK)]), ("none", [])):
        got = []
        for keep in (0.0, 0.05):
            h, n_, ev = wnav(mode, keep); r = play(lambda: stepexec.click(n_), ev)
            got.append((r, flat(ev), h.presses, n_._hid_sent, h._wake_due))
        due = mode == "none"
        ok(got == [((True, "", True), [D0, ("gửi", "click\n")] + tail, 1, 1, due), ((True, "", True), [D0, ("gửi", "down\n"), ("gửi", "up\n")] + tail, 1, 1, due)],
           "wake %s: lệnh nhả gửi một mình%s — click và press, đúng MỘT cú nhấn" % (mode, ", nghỉ đúng 0,4 s rồi WAKE" if tail else ", không WAKE"), got)
        h, n_, ev = wnav(mode); r = play(h.click, ev)
        ok(r == "OK click" and ev == [D0, ("gửi", "click\n")] + tail, "wake %s: Hands.click() cũng theo cùng kiểu" % mode, (r, ev))
        # mất phản hồi: không bấm lại
        got = []
        for keep, drop, sent in ((0.0, "click", "click\n"), (0.05, "down", "down\n")):
            h, n_, ev = wnav(mode, keep, drop={drop}); h.CLICK_ACK = 0.05; r = play(lambda: stepexec.click(n_), ev)
            got.append((r[0], r[2], [x[1] for x in ev if x[0] == "gửi"].count(sent), h.presses, h._owed))
        ok(got == [(False, True, 1, 1, due)] * 2,     # (late: WAKE gửi sau đã được trả lời → câu trả lời của lệnh nhấn chắc chắn không còn tới nữa)
           "wake %s: mất phản hồi của lệnh nhấn → KHÔNG bấm lại, báo «không chắc», còn nợ câu trả lời tới khi lệnh sau được trả lời" % mode, got)
        # chính lệnh bấm bị từ chối vì chưa nối Bluetooth: chưa nhấn gì → thử lại như thường, không có WAKE chen vào trước cú bấm lại
        off = Off(); off.on = False; h, n_, ev = wnav(mode, ser=off)
        def on_(t): off.on = True; return True
        h.wait_connected = on_; r = play(lambda: stepexec.click(n_), ev)
        ok(r == (True, "", True) and [x[1] for x in ev if x[0] == "gửi"] == ["click\n", "click\n"] + [x[1] for x in tail[1:]],
           "wake %s: board từ chối lệnh bấm (chưa nối) → nối lại rồi bấm đúng một cú" % mode, (r, ev))
    class WakeOff(FakeSerial):                       # lệnh bấm mất phản hồi, còn WAKE gửi sau đó thì bị từ chối
        def write(self, data):
            if data == b"ping\n": return super().write(data)
            self.writes.append(data.decode())
            if data.startswith(b"move"): self.queue += b"ERR not-connected\nERR not-connected\nOK ble=disconnected\n"
    h, n_, ev = wnav("late", ser=WakeOff()); h.CLICK_ACK = 0.05; r = play(lambda: stepexec.click(n_), ev)
    ok(r[0] is False and r[2] is True and h.ser.writes == ["click\n", WKS] and h._wake_due is True, "late: WAKE bị «not-connected» KHÔNG bị đọc thành lệnh bấm bị từ chối → không bấm lần hai", (r, h.ser.writes))
    # Câu trả lời MUỘN của lệnh trước tới sau khi lệnh bấm đã ra cổng (quá hạn chờ board im của _begin). ERR không mang tên lệnh: chưa trả lời hết các
    # lệnh trước thì không được coi là lệnh bấm bị từ chối (đã tái hiện: bấm HAI lần).
    class Stale(FakeSerial):
        """Lệnh `move` đầu tiên không được trả lời; các dòng `stale` của nó chỉ tới ngay trước câu trả lời của lệnh nhấn. `lost`: rơi mất câu trả lời của lệnh nhấn."""
        def __init__(self, stale, lost=False): super().__init__(); self.stale, self.lost = stale, lost
        def write(self, data):
            t = data.decode(); w = t.split("\n")[0]
            if t.startswith("move 50"): self.writes.append(t); return
            if w in ("click", "down") and self.stale:
                self.queue += self.stale; self.stale = b""
                if self.lost: self.writes.append(t); return
            super().write(data)
    for mode in ("late", "none"):
        got = []
        for keep, sent in ((0.0, "click\n"), (0.05, "down\n")):
            for stale in (b"ERR not-connected\n", b"OK move\n"):
                for lost in (False, True):
                    h, n_, ev = wnav(mode, keep, ser=Stale(stale, lost)); h.CLICK_ACK = 0.1; h._sent_at = 0.0; h.send("move 50 60")
                    r = play(lambda: stepexec.click(n_), ev)
                    got.append((h.ser.writes.count(sent) == 1 and h.presses == 1 and r[0] is (not lost) and r[2] is True, keep, stale, lost, r, h.ser.writes))
            h, n_, ev = wnav(mode, ser=Stale(b"ERR not-connected\n")); h.CLICK_ACK = 0.1; h.send("move 50 60"); r = play(h.click, ev)
            got.append((r == "OK click" and h.ser.writes.count("click\n") == 1, "Hands.click", r))
        ok(all(x[0] for x in got), "wake %s: ERR / «OK move» MUỘN của lệnh trước → không bấm lần hai, không làm mất «OK click» tới sau nó; mất hẳn thì báo «không chắc»" % mode,
           [x for x in got if not x[0]])
        # lệnh trước hết nợ theo cách đếm dòng (burst nhận nhầm dòng muộn) — vẫn phải biết ERR chưa chắc là của lệnh bấm
        h, n_, ev = wnav(mode, ser=Stale(b"ERR not-connected\n", True)); h.CLICK_ACK = 0.1; h.send("move 50 60"); h._owed = False
        r = play(lambda: stepexec.click(n_), ev)
        ok(r[0] is False and r[2] is True and h.ser.writes.count("click\n") == 1, "wake %s: `_owed` đã tắt mà câu trả lời cũ còn thiếu → ERR vẫn là «không rõ», không bấm lại" % mode, (r, h.ser.writes))
    class Slow(FakeSerial):                          # «OK click» chỉ tới sau khi hết giờ chờ, lẫn vào lượt đọc của WAKE
        def write(self, data):
            if data == b"click\n": self.writes.append("click\n"); return
            if self.writes == ["click\n"]: self.queue += b"OK click\n"
            super().write(data)
    h, n_, ev = wnav("late", ser=Slow()); h.CLICK_ACK = 0.05; r = play(lambda: stepexec.click(n_), ev)
    ok(r == (True, "", True) and h.ser.writes[0] == "click\n" and h.presses == 1 and h._wake_due is False, "late: «OK click» tới muộn, lẫn vào lượt đọc của WAKE → vẫn nhận là đã bấm", (r, h.ser.writes))
    # nhịp «đã nhả» bị từ chối / không được xác nhận → vẫn còn nợ, không báo thành công
    class WakeBad(FakeSerial):
        """Từ chối (`how` = err) hoặc im lặng (lost) với `times` lượt nhích đầu tiên."""
        def __init__(self, how, times): super().__init__(); self.how, self.times = how, times
        def write(self, data):
            if data.startswith(b"move 1 0") and self.times:
                self.times -= 1; self.writes.append(data.decode())
                if self.how == "err": self.queue += b"ERR not-connected\n" * 2
                if self.how == "half": self.queue += b"OK move\nERR not-connected\n"
                return
            super().write(data)
    got = []
    for mode in ("late", "none"):
        for how in ("err", "half", "lost"):
            for times, want in ((1, True), (99, False)):
                h, n_, ev = wnav(mode, ser=WakeBad(how, times)); h.CLICK_ACK = 0.03; r = play(lambda: stepexec.click(n_), ev); a = h._wake_due
                if mode == "none": h.send("home"); a = a and h._wake_due
                ends = h.wake_end(); n1 = len(h.ser.writes); h.send("home")
                got.append((r[0] is True and a is True and ends is want and h.ser.writes[n1:] == ["home\n"] and h.ser.writes[n1 - 1].startswith(WK), mode, how, times, a, ends, h.ser.writes))
    ok(all(x[0] for x in got), "nhịp «đã nhả» bị từ chối / im lặng → còn nợ, gửi lại lúc hết lần chạy; vẫn không được thì wake_end trả False; lần chạy sau y như thường", [x for x in got if not x[0]])
    class UpBad(FakeSerial):                         # board từ chối `up` hai lần đầu: nút trên BOARD còn nhấn, chỉ nhích thì chưa phải «đã nhả»
        def write(self, data):
            t = data.decode()
            if t.startswith("up\n") and self.writes.count("up\n") < 2 and t == "up\n": self.writes.append(t); self.queue += b"ERR not-connected\n"; return
            super().write(data)
    for mode in ("late", "none"):
        h, n_, ev = wnav(mode, 0.05, ser=UpBad()); r = play(lambda: stepexec.click(n_), ev); ends = h.wake_end()
        ok(r[2] is True and h.presses == 1 and h.ser.writes == ["down\n", "up\n", "up\n", UP] and ends is True and h._up_due is False,
           "press + wake %s: `up` chưa được xác nhận → nhịp báo lại kèm cả `up`" % mode, (r, h.ser.writes))
    for keep, up_ in ((0.0, "click\n"), (0.05, "up\n")):
        h, n_, ev = wnav("late", keep)
        try:
            play(lambda: stepexec.click(n_), ev, cut=(up_,)); raised = False
        except KeyboardInterrupt:
            raised = True
        ok(raised and [x[1] for x in ev if x[0] == "gửi"][-2:] == [up_, WK] and h._wake_due is False, "late (%s): bị ngắt đúng quãng 0,4 s → vẫn gửi WAKE, lỗi nổi lên" % up_.strip(), ev)
    # none: trước thao tác chuột kế tiếp phải báo lại «đã nhả» bằng một gói DI CHUỘT nhỏ (lệnh `up` khi board nghĩ đã nhả thì không phát gói nào)
    for what, fn, first in (("home", lambda h: h.send("home"), "home\n"), ("move", lambda h: h.move(50, 50), "move 50 50\n"),
                            ("hold", lambda h: h.hold(0), WK + "down\n"), ("nhấn", lambda h: h.press(0.02), "down\n")):
        h, n_, ev = wnav("none"); play(lambda: stepexec.click(n_), ev); ev.clear(); play(lambda: fn(h), ev, real=True)
        sent = [x[1] for x in ev if x[0] == "gửi"]
        ok(ev[0][0] == "nghỉ" and Hands.AFTER_RELEASE - 0.1 <= ev[0][1] <= Hands.AFTER_RELEASE + 0.1 and sent[:2] == [WK, first],
           "none rồi %s → chờ AFTER_RELEASE, nhích-về MỘT lần, rồi mới tới lệnh đó" % what, ev)
    h, n_, ev = wnav("none"); play(lambda: stepexec.click(n_), ev); ev.clear()
    play(lambda: (h.send("status"), h.key("enter")), ev); a = [x[1] for x in ev if x[0] == "gửi"]
    h.send("home"); h.send("home"); ends = h.wake_end()
    ok(a == ["status\n", "key enter\n"] and h.ser.writes[3:] == [WK, "home\n", "home\n"] and ends is True,
       "none: hỏi trạng thái / gõ phím không kéo WAKE ra; báo lại một lần là xong, hết lần chạy không gửi thêm", h.ser.writes)
    h, n_, ev = wnav("none"); stepexec.click(n_); del h.CLICK_WAKE; ends = h.wake_end(); h.send("home")
    ok(ends is True and h.ser.writes == ["click\n", WK, "home\n"] and h._wake_due is False, "none là cú bấm cuối: hết lần chạy → báo «đã nhả» ngay, lệnh sau y như thường", h.ser.writes)
    class Dead(FakeSerial):                          # cổng chết sau lệnh bấm
        def write(self, data):
            if self.writes: raise OSError("cổng serial rớt")
            super().write(data)
    h, n_, ev = wnav("none", ser=Dead()); stepexec.click(n_); ends = h.wake_end()
    ok(ends is False and h._wake_due is False, "none: hết lần chạy mà cổng lỗi → trả False (người đo được báo), dấu vẫn được xoá", ends)
    Flaky.boom = True; h, n_, ev = wnav("none", ser=Flaky())
    try:
        stepexec.click(n_); raised = False
    except OSError:
        raised = True
    ok(raised and h._wake_due is True and h.wake_end() is True and h.ser.writes == ["click\n", WKS], "none: cổng lỗi lúc chờ trả lời (lệnh bấm đã ra cổng) → vẫn nhớ phải báo «đã nhả»", h.ser.writes)
    # --- không cho thứ lạ lọt xuống board (verify vòng 5, W-4) ---
    h = board()
    bad = 0
    for cmd in ("key enter\nclick", "type tiếng Việt", "combo gui h\rdown", ""):
        try:
            h.send(cmd)
        except ValueError:
            bad += 1
    try:
        h.burst(["move 1 0", "up\ndown"])
    except ValueError:
        bad += 1
    ok(bad == 5 and h.ser.writes == [], "lệnh có lẫn xuống dòng / chữ có dấu / rỗng → từ chối, KHÔNG ghi gì ra cổng (xuống dòng = một lệnh thứ hai chạy mù)", (bad, h.ser.writes))
    # --- câu trả lời MUỘN của lệnh trước không được tính cho lệnh sau (W-5) ---
    h = board(feed=[])
    ok(h.send("type abcdef") == "" and h._owed is True, "lệnh hết giờ không có câu trả lời → ghi nhớ là còn «nợ» một câu trả lời")
    h.ser = FakeSerial(early=[b"OK type 6\n"], feed=[b"OK click\n"])
    ok(h.send("click") == "OK click" and h._owed is False and h.ser.early == [], "lệnh kế: chờ board im rồi mới gửi → câu trả lời muộn của lệnh trước bị bỏ đi, không lẫn vào", h.ser.writes)
    h = board(feed=[]); h.send("type abcdef")
    h.ser = FakeSerial(feed=[b"ERR not-connected\n"])
    r = h.send("key enter")
    ok(r == "" and h._owed is True, "đang «nợ» mà chỉ thấy một dòng ERR (không biết của lệnh nào) → KHÔNG coi là của lệnh mới (trước đây làm tool gửi lại phím Enter)", r)
    h.ser = FakeSerial(feed=[b"ERR not-connected\n", b"OK key enter\n"])
    ok(h.send("key enter") == "OK key enter" and h._owed is False, "…còn khi câu trả lời ĐÚNG TÊN lệnh tới thì nhận và hết «nợ»")
    h = board(feed=[b"OK move\n"])
    r = h.send("click")
    ok(r == "", "hết giờ mà chỉ thấy «OK» của lệnh KHÁC → không được coi là lệnh này đã chạy (trước đây trả «OK move» → bị hiểu là bấm thành công)", r)
    h = board(feed=[b"[D] log\n", b"OK move\n"])
    ok(h.burst(["move 1 0"], wait=0.3) == ["OK move"], "burst: dòng log của board không bị đếm là một câu trả lời")
    h = board(drop={"up"})
    h.burst(["down", "up"], wait=0.2)
    ok(h._owed is True, "burst thiếu câu trả lời → cũng ghi nhớ là còn «nợ»")

    # --- đường chụp nhanh: hỏng thì quay về cách cũ và NGHỈ dùng nó một lúc; dữ liệu rác không được coi là ảnh ---
    import eyes as eyesmod
    real_grab, real_avail = eyesmod.fastshot.grab, eyesmod.fastshot.AVAILABLE
    ev = Eyes("UDID-GIA")
    tries, slow = [], []
    def boom(udid): tries.append(udid); raise RuntimeError("mất kết nối")
    def old_way(path):
        slow.append(path); cv2.imwrite(path, np.full((40, 30, 3), 77, np.uint8)); return True
    ev._grab_png = old_way
    try:
        eyesmod.fastshot.AVAILABLE, eyesmod.fastshot.grab = True, boom
        Eyes._fast_off.clear()
        a = ev.screenshot(); n1 = len(tries)
        b = ev.screenshot(); n2 = len(tries)
        ok(a.shape == (40, 30, 3) and n1 == 2 and len(slow) == 2 and n2 == 2, "đường nhanh hỏng → thử lại 1 lần, rồi chụp kiểu cũ; các ảnh sau KHÔNG chờ đường nhanh nữa (nghỉ %ds)" % Eyes.FAST_COOLDOWN, (n1, n2, len(slow)))
        Eyes._fast_off["UDID-GIA"] = 0
        ev.screenshot()
        ok(len(tries) == 4, "hết thời gian nghỉ → thử lại đường nhanh")
        Eyes._fast_off.clear(); slow.clear()
        okpng = cv2.imencode(".png", np.full((20, 10, 3), 200, np.uint8))[1].tobytes()
        eyesmod.fastshot.grab = lambda udid: okpng
        c = ev.screenshot()
        ok(c.shape == (20, 10, 3) and slow == [], "đường nhanh chạy được → dùng ảnh của nó, không gọi lệnh kiểu cũ")
        eyesmod.fastshot.grab = lambda udid: b"day khong phai anh"
        d = ev.screenshot()
        ok(d.shape == (40, 30, 3) and len(slow) == 1, "đường nhanh trả dữ liệu KHÔNG phải ảnh → bỏ, chụp kiểu cũ")
        # lệnh chụp kiểu cũ TREO (đo thật: đứng 37 phút ngay sau khi vào Cài đặt) → quá hạn thì giết lệnh, báo chụp hỏng, không đứng mãi
        eyesmod.fastshot.grab = boom
        Eyes._fast_off.clear()
        hang = Eyes("UDID-TREO")
        hang.pmd = sys.executable
        real_run, seen_to = eyesmod.subprocess.run, []
        def slow_run(cmd, **kw):
            seen_to.append(kw.get("timeout"))
            return real_run([sys.executable, "-c", "import time; time.sleep(30)"], **kw)
        eyesmod.subprocess.run, real_to = slow_run, Eyes.PNG_TIMEOUT
        Eyes.PNG_TIMEOUT = 1.0
        t = time.time()
        try:
            hang.screenshot()
            err = None
        except RuntimeError as e:
            err = str(e)
        finally:
            eyesmod.subprocess.run, Eyes.PNG_TIMEOUT = real_run, real_to
        took = time.time() - t
        ok(err is not None and "thất bại" in err and took < 5 and seen_to == [1.0],
           "lệnh chụp kiểu cũ treo → quá PNG_TIMEOUT thì báo «chụp thất bại» (bước báo lỗi), KHÔNG đứng mãi", (err, round(took, 1), seen_to))
    finally:
        eyesmod.fastshot.grab, eyesmod.fastshot.AVAILABLE = real_grab, real_avail
        Eyes._fast_off.clear()

    # --- dò board: cổng đang bị chương trình khác giữ = «bận», không phải «chưa nạp firmware» ---
    import esp as espmod
    real_serial = espmod.QuietSerial
    class Locked:
        def __init__(self): self.exclusive = None
        def open(self): raise espmod.serial.SerialException("Could not exclusively lock port /dev/cu.x: [Errno 35] Resource temporarily unavailable")
    class Dead(Locked):
        def open(self): raise espmod.serial.SerialException("could not open port: No such file or directory")
    try:
        espmod.QuietSerial = Locked
        p1 = espmod.probe("/dev/cu.x")
        espmod.QuietSerial = Dead
        p2 = espmod.probe("/dev/cu.x")
    finally:
        espmod.QuietSerial = real_serial
    ok(p1["busy"] is True and p1["flashed"] is False and p2["busy"] is False, "dò một cổng đang bị giữ độc quyền → báo «bận»; cổng hỏng thật thì không", (p1, p2))

    if os.name == "posix":
        import pty
        master, slave = pty.openpty()
        path = os.ttyname(slave)
        first = Hands(path)
        try:
            Hands(path); second = "mở được (SAI)"
        except RuntimeError as e:
            second = str(e)
        first.close()
        third = Hands(path); third.close()
        os.close(master); os.close(slave)
        ok("đang được chương trình khác điều khiển" in second, "cổng đang có bên điều khiển → bên mở sau bị TỪ CHỐI rõ ràng (không còn cảnh hai bên đọc lẫn phản hồi)", second)
        ok(True, "bên trước đóng cổng → mở lại được")

    class BurstNav:                                  # board trả lời theo kịch bản cho stepexec.click()
        def __init__(self, scripts): self.h = self; self.scripts, self.calls = list(scripts), 0; self.WAKE = Hands.WAKE
        def burst(self, cmds, wait=1.0): self.calls += 1; return self.scripts.pop(0) if self.scripts else []
        def wait_connected(self, t): return True
    full = ["OK click", "OK move", "OK move"]
    b = BurstNav([full]); ok(stepexec.click(b) == (True, "", True) and b.calls == 1, "stepexec.click: bấm được → đúng một lần gửi")
    b = BurstNav([["ERR not-connected"] * 5] * 3)
    r = stepexec.click(b); ok(r[0] is False and r[2] is False and b.calls == 3, "Bluetooth chưa nối (board từ chối CHÍNH lệnh bấm) → thử lại, báo chắc chắn chưa bấm", (r, b.calls))
    b = BurstNav([[], full])
    r = stepexec.click(b); ok(r[0] is False and r[2] is True and b.calls == 1, "mất phản hồi của lệnh bấm → KHÔNG gửi lại (tránh bấm đôi), báo «không chắc»", (r, b.calls))
    b = BurstNav([["ERR busy", "OK move", "OK move"], full])
    r = stepexec.click(b); ok(r[0] is False and r[2] is True and b.calls == 1, "board trả lỗi khác cho lệnh bấm → không gửi lại, báo «không chắc»", (r, b.calls))

    class OneReply:
        def __init__(self, reply): self.h = self; self.reply = reply
        def send(self, cmd, wait=0.5): return self.reply
        def wait_connected(self, t): return True
    ok(stepexec.hid(OneReply("OK key enter"), "key enter") == (True, "", True), "phản hồi OK → đã chạy")
    r = stepexec.hid(OneReply("ERR key?"), "key f13"); ok(r[0] is False and r[2] is False, "board TỪ CHỐI lệnh (ERR…) → chắc chắn chưa chạy", r)
    r = stepexec.hid(OneReply("[D][BLE] notify queued"), "key enter"); ok(r[0] is False and r[2] is True, "board in ra dòng lạ thay cho phản hồi → KHÔNG được coi là chưa chạy", r)
    r = stepexec.hid(OneReply(""), "key enter"); ok(r[0] is False and r[2] is True, "board im lặng → không chắc", r)

    print("\n== 4. Kiểm bàn phím: bộ gõ tiếng Việt (Telex / VNI) phải bị phát hiện ==")
    tx, vn = Nav.KB_PROBES[0][1], Nav.KB_PROBES[1][1]
    ok(Nav.keyboard_ok(tx, "Q " + tx) and Nav.keyboard_ok(vn, ["", "x " + vn + " x"]), "tiếng Anh: đọc lại đúng chuỗi thử (ở ô tìm kiếm hoặc ở dòng gợi ý) → đạt")
    ok(Nav.keyboard_ok(tx, "Q ddaa ee oo dd aa eel") and Nav.keyboard_ok(tx, "goi y cua siri dd aa ee oo dd aa ee trang web"),
       "tiếng Anh, chữ còn đang hiện dần / OCR nhầm chữ cuối → vẫn đạt (2 lần đọc thật trên iPhone)")
    ok(Nav.keyboard_ok(vn, "Q a6 e6 o7 u7 d9 a8 e6 07") and Nav.keyboard_ok(tx, ". dd aa ee 00 ddaaee qd ("), "tiếng Anh nhưng OCR lẫn o/0 → vẫn đạt (lần đọc thật trên iPhone)")
    st = lambda probe, seen: Nav.keyboard_state(probe, next(m for _, p, m in Nav.KB_PROBES if p == probe), seen)
    ok(st(tx, ["", "Q daéodaed x)"]) == "ime" and st(tx, telex(tx)) == "ime" and st(vn, vni(vn)) == "ime",
       "THẤY RÕ chữ đã bị bộ gõ biến đổi («đ â ê ô…») → kết luận «đang Telex/VNI»", st(tx, ["", "Q daéodaed x)"]))
    ok(st(tx, ["", "", "Mes éeeskh ou."]) == "unreadable" and st(tx, []) == "unreadable",
       "OCR đọc hụt / ra chữ rác → «không đọc được», KHÔNG kết luận là Telex", st(tx, ["Mes éeeskh ou."]))
    ok(not Nav.keyboard_ok(tx, telex(tx)) and not Nav.keyboard_ok(tx, [telex(tx), "goi y cua siri " + telex(tx)]), "Telex: «dd aa ee oo…» ra «đ â ê ô…» → KHÔNG đạt", telex(tx))
    ok(not Nav.keyboard_ok(tx, "Q d a e o d a e o"), "Telex mà OCR đọc mất dấu → vẫn KHÔNG đạt")
    ok(not Nav.keyboard_ok(vn, vni(vn)), "VNI: «a6 e6 o7…» ra «â ê ơ…» → KHÔNG đạt", vni(vn))
    ok(not Nav.keyboard_ok(tx, "") and not Nav.keyboard_ok(tx, []) and not Nav.keyboard_ok(tx, "Q"), "không đọc được gì → KHÔNG đạt (nghi ngờ thì dừng)")
    ok(not Nav.keyboard_ok(tx, "Lỗi gõ aa, dd, ee, oo thành dđ, aâ, eê, oô trên Máy tính"), "chữ trong kết quả tìm web («lỗi gõ aa, dd, ee, oo…») không bị nhận nhầm là chuỗi vừa gõ")
    ok(not Nav.keyboard_ok("afaf", "âf"), "ca thật trên máy: «afaf» ra «âf» → KHÔNG đạt (cách cũ cho qua vì còn chữ f)")

    for mode, switchable, want, name in [("en", True, True, "đang tiếng Anh → đạt ngay, không đổi bộ gõ"),
                                         ("telex", True, True, "đang Telex, Ctrl+Space đổi được → tự đổi sang tiếng Anh rồi đạt"),
                                         ("vni", True, True, "đang VNI, Ctrl+Space đổi được → tự đổi rồi đạt"),
                                         ("telex", False, False, "máy CHỈ có bàn phím tiếng Việt → báo không đạt (tool sẽ dừng máy)")]:
        kb = Keyboard(mode, switchable)
        n = Nav.__new__(Nav)
        n.h, n.e = kb, kb
        got, seen = n.ensure_english()
        extra = (kb.mode == "en" and kb.field == "" and (kb.switches == 0 if mode == "en" else kb.switches >= 1)) if want else (kb.field == "" and n.kb_reason == "ime")
        ok(got is want and extra, name, {"ok": got, "mode": kb.mode, "switches": kb.switches, "field": kb.field, "seen": seen, "why": n.kb_reason})
    kb = Keyboard("en", True, blind=99)             # máy đang đúng tiếng Anh nhưng OCR không đọc ra chữ nào
    n = Nav.__new__(Nav)
    n.h, n.e = kb, kb
    got, seen = n.ensure_english()
    ok(got is False and n.kb_reason == "unreadable" and kb.switches == 0 and kb.mode == "en",
       "không đọc được chữ gõ thử → KHÔNG bấm đổi bộ gõ (máy đang đúng vẫn giữ nguyên), báo «không đọc được»", {"ok": got, "why": n.kb_reason, "switches": kb.switches})
    kb = Keyboard("en", True, blind=2)              # hai lần chụp đầu OCR hụt, lần sau đọc được
    n = Nav.__new__(Nav)
    n.h, n.e = kb, kb
    got, seen = n.ensure_english()
    ok(got is True and kb.switches == 0, "OCR hụt vài lần rồi đọc được → đạt, không đổi bộ gõ", {"ok": got, "switches": kb.switches})

    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if FAIL == 0 else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        import shutil
        shutil.rmtree(Nav.MISS_DIR, ignore_errors=True) if "ipf-tap-miss-" in Nav.MISS_DIR else None
