#!/usr/bin/env python3
"""
Test đầu-cuối CHẾ ĐỘ API của tool:   ./.venv/bin/python app/tests/test_api_mode.py   (Windows: .venv\Scripts\python.exe)
  Thêm `--old-shop` (hoặc FARM_TEST_OLD_SHOP=1): cả bộ chạy với web nạp CHƯA có «chờ khách» (features = ()), bỏ phần 41.

  tool (code nạp THẬT: runner.py + jobflow.py + stepexec.py + gateway.py)
     │  điều khiển một iPHONE GIẢ (mô phỏng game: đăng nhập, OTP, cửa hàng, xác nhận mua…)
     ▼
  WEB NẠP GIẢ (fake_shop.py: máy chủ HTTP trong tiến trình, đúng hợp đồng /api/tool/farm/* của trang shop)
     ▲
     │  bài test đóng vai KHÁCH (đặt đơn, nhập OTP) và ADMIN (chuyển đơn sang xử lý tay, đối soát)

Kiểm các nguyên tắc tiền: không mua trùng, không gõ đôi mật khẩu, không chắc thì `review`,
tool tắt giữa chừng không chạy lại đơn đã chạm bước mua, không nạp nhầm tài khoản khách trước…
Không đụng iPhone thật, không đụng dữ liệu thật, không cần PHP.
"""
from __future__ import annotations
import json, os, re, shutil, sys, tempfile, threading, time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
sys.path.insert(0, HERE)

import cv2
import numpy as np

import jobflow, stepexec
from jobflow import Journal
from eyes import norm_text
from gateway import Gateway, GatewayError
from nav import VANISHED
from runner import Runner
import fake_shop
from fake_shop import FakeShop

# ---- chạy nhanh: bỏ các quãng nghỉ dành cho máy thật (vẫn giữ kiểm «Dừng ngay») ----
def _fast_sleep(sec, abort=None):
    if abort and abort():
        raise stepexec.Aborted()
    time.sleep(min(max(sec, 0), 0.02))
stepexec._sleep = _fast_sleep
stepexec.STEP_GAP = 0
PROD_NEG_GRACE = jobflow.JobFlow.NEG_GRACE        # hằng số THẬT — có một bài thử riêng chạy với nó (đồng hồ giả)
jobflow.JobFlow.NEG_GRACE = 0.25         # (thật: 30 giây) thời gian chữ báo lỗi phải hiện ổn định trước khi được tin
jobflow.JobFlow.LOGIN_RETRY_GRACE = 0.25  # (thật: 8 giây) … của trang lỗi sau khi bấm «Login»

# ---- chạy CẢ BỘ với web nạp CHƯA có «chờ khách» (features = ()): `--old-shop` hoặc biến môi trường FARM_TEST_OLD_SHOP=1 ----
#   PYTHONUTF8=1 .venv/Scripts/python.exe app/tests/test_api_mode.py --old-shop
# Mọi phần chạy với web bản cũ (không `features`, job không có `run`, không API pause / login_refused / bằng chứng mua), trừ phần 41 (chỉ có
# nghĩa với web bản mới — bỏ qua). Kiểm lời hứa «tool gặp web bản cũ thì làm ĐÚNG như trước».
OLD_SHOP = "--old-shop" in sys.argv[1:] or os.environ.get("FARM_TEST_OLD_SHOP", "").strip() == "1"
BASE_FEATURES = () if OLD_SHOP else fake_shop.FEATURES

PASS = FAIL = 0
def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → " + (ctx if isinstance(ctx, str) else json.dumps(ctx, ensure_ascii=False, default=str))))

def wait_until(cond, timeout=20.0, step=0.05):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(step)
    return bool(cond())


# ====================== iPhone giả ======================
SCREENS = {
    "home": "Màn hình chính Cài đặt Safari App Store",
    "spotlight": "Tìm kiếm",
    "login": "eFootball Đăng nhập Konami ID Email Mật khẩu",
    "login_error": "eFootball Konami ID. Email hoặc mật khẩu không chính xác. Đăng nhập",
    "otp": "Xác minh 2 bước. Nhập mã xác minh đã gửi tới email của bạn",
    "otp_error": "Mã không hợp lệ. Nhập mã xác minh",
    "main": "Trang chủ Cửa hàng Trận đấu Đội hình Đăng xuất",
    "shop": "Cửa hàng eFootball Coins 1,050 Coins 249.000đ Gói Khởi đầu 25.000đ Đăng xuất",
    "shop2": "Cửa hàng trang 2 Gói Huyền thoại 99.000đ Đăng xuất",
    "confirm": "Xác nhận mua. Mua ngay Huỷ",
    "result_ok": "Mua thành công! Đóng",
    "result_fail": "Thanh toán thất bại. Đóng",
    "owned": "Đã mua gói này rồi. Đóng",
    "frozen": "Đang xử lý",
    "pay_problem": "Insufficient Remaining Store Credit Payment information is required to continue purchasing. Please sign in to "
                   "your Apple Account and click Billing Info to supply your payment information. Cancel Continue",
    # (thêm ở CUỐI: ảnh giả của mỗi màn tính theo thứ tự trong bảng này)
    "otp_busy": "Xác minh 2 bước. Nhập mã xác minh đã gửi tới email của bạn. Hệ thống đang bận, vui lòng thử lại",   # behavior otp_odd
    "title": "eFootball Nhấn để bắt đầu Data Transfer",       # behavior transfer: màn tiêu đề của game KHÔNG có đăng xuất (kiểu eFootball)
    # behavior otp_ttl: trang nhập mã hết phiên (KONAMI ID, đo thật 2026-12-20) — phải đăng nhập lại từ đầu, game gửi mã MỚI
    "otp_gone": "Your session has expired due to inactivity. Please use the link below to return to the service and start over from the beginning. Top",
    "launch_broken": "Đang tải dữ liệu cập nhật…",            # behavior launch_break_after_otp: đã từng tới trang nhập mã thì lần mở game sau kẹt ở màn tải
    # behavior refuse="login" | "otp": game TỪ CHỐI đăng nhập vì lý do khách không tự sửa được (hết lượt Data Transfer của tháng)
    "refused": "Data transfer failed. You have reached your data transfer limit for this month. OK",
    # behavior transferred: đăng nhập xong hiện hộp «Data Transferred» (như eFootball) — «To Title Screen» về màn tiêu đề (có User ID)
    "transferred": "Data Transferred You can transfer your data 3 more times. This number is reset monthly. To Title Screen",
    # behavior store_alert: App Store báo mua xong («You're all set») TRƯỚC thông báo của game
    "store_ok": "You're all set. Your purchase was successful. OK",
    # behavior kpage=n: n lần bấm «Login» đầu, trang web KONAMI ID hiện trang lỗi thay cho kết quả đăng nhập (đo thật 2026-12-23, job #25)
    "kpage": "Cancel my.konami.net KONAMI KONAMI ID 404 The page you requested was not found.",
}


class FakeGame:
    """Một iPhone đang chạy game. Màn hình = chuỗi chữ (thứ OCR sẽ đọc); thao tác làm đổi màn hình."""

    def __init__(self, accounts, **behavior):
        self.accounts = accounts        # {email: {"password", "otp": mã|None, "owned": set()}}
        self.behavior = behavior        # freeze_on_buy / fail_payment / no_logout / pointer_fail / sticky_result / otp_drop=N / otp_need6 /
                                        # explode_click=N (cổng serial lỗi NGAY SAU lần bấm thứ N) / shot_fail_on=<màn> /
                                        # one_tap_buy (bấm vào gói là mua luôn, không hỏi lại) /
                                        # hide_under_pointer (con trỏ để yên trên màn thì che mất chữ kết quả) /
                                        # unavail_label (chữ «Đã mua gói này» in SẴN trên một ô gói khác) /
                                        # burst (board có lệnh gửi liền mạch như board thật) / shot_fail_once=<màn> /
                                        # change_before_click (màn hình đổi trong lúc con trỏ đang được đưa tới)
        self.gestures = []              # cử chỉ đã nhận: ("flick", hướng) / ("swipe", x1, y1, x2, y2) / ("hold", x, y, giây)
        self.on_purchase = None         # gọi ngay khi game ghi nhận một lần mua (để test chen việc vào đúng lúc đó)
        self.positions = {}             # nhãn -> toạ độ cố định
        self.screen = "home"
        self.focus = None
        self.typed = {"user": "", "pass": "", "otp": "", "spot": ""}
        self.user = None                # tài khoản đang đăng nhập trong game
        self.pending_user = None
        self.pending_pkg = None
        self.purchases = []             # [(email, mã gói)] — tiền thật đã tiêu
        self.keylog = []                # mọi chuỗi đã gõ
        self.clicks = 0
        self.pointer = None
        self.targets = {}               # (x,y) -> nhãn đã dò thấy
        self.ble = True
        self.can_shot = True
        self.lock = threading.Lock()
        self.launches = 0               # số lần game được mở (qua Spotlight)
        self.otp_shown = 0              # số lần trang nhập mã hiện ra (mỗi lần đăng nhập đúng mật khẩu của tài khoản có OTP)
        self.otp_at = 0.0               # lúc trang nhập mã hiện ra lần gần nhất
        # behavior konami="tapped" | "first_empty": trang «Two-Step Verification» kiểu KONAMI ID thật (2 đơn hỏng 2026-12-21): 6 ô mỗi ô MỘT số;
        # bấm vào ô (toạ độ KBOX) → bàn phím mở, Safari CUỘN trang (tiêu đề khuất, toạ độ đó lúc này rơi vào thanh phụ bàn phím có «Done»).
        # "tapped": con trỏ vào đúng ô được bấm (ô đầu); "first_empty": trang tự chuyển con trỏ tới ô TRỐNG đầu tiên.
        self.k_boxes = [""] * 6         # chữ số trong từng ô
        self.k_idx = None               # ô đang có con trỏ (None = không ô nào)
        self.k_scrolled = False         # trang đang cuộn xuống (tiêu đề khuất)
        self.k_bubble = False           # bong bóng «Fill out this field» (Enter khi còn ô trống — mã chưa được gửi)
        self.k_submits = []             # các mã trang ĐÃ gửi tới KONAMI (mỗi lần = một lượt thử của tài khoản)

    def _otp_dead(self):
        """behavior otp_ttl=<giây>: phiên trang nhập mã đã hết (quá chừng đó giây từ lúc trang hiện ra)."""
        ttl = self.behavior.get("otp_ttl")
        return bool(ttl) and time.time() - self.otp_at > float(ttl)

    def text(self):
        self.reads = getattr(self, "reads", 0) + 1
        if self.screen == "frozen" and getattr(self, "_slow", 0) > 0:     # game đang xử lý lần mua: vài lần đọc sau mới hiện kết quả
            self._slow -= 1
            if self._slow == 0:
                self.screen = "result_ok"
        if self.screen in ("otp", "otp_error", "otp_busy") and self.behavior.get("otp_ttl_auto") and self._otp_dead():
            self.screen, self.focus = "otp_gone", None       # trang tự báo hết phiên, chưa cần gửi mã (khác KONAMI: chỉ báo sau khi gửi)
        if self.behavior.get("konami") and self.screen in ("otp", "otp_error"):
            return (self._status_bar() + " " + self._konami_text()).strip()
        t = SCREENS[self.screen]
        if self.screen == "shop" and self.behavior.get("sar"):   # behavior sar: hộp «Show Ad Rewards?» ĐÈ lên danh sách gói (chữ phía sau vẫn đọc được)
            t += " Show Ad Rewards? Get rewards just by watching advertising videos. Don't Show Show"
        if self.screen == "shop" and self.behavior.get("old_box"):     # behavior old_box: hộp «mua thành công» của lần mua TRƯỚC đè lên danh sách gói
            t += " Mua thành công! 1,234 Coins Đóng"
        if self.screen == "kpage":
            t += self.behavior.get("kpage_extra", "")    # behavior kpage_extra: chữ khác hiện CÙNG LÚC với trang lỗi
            if self.behavior.get("kpage_blink"):         # behavior kpage_blink: trang lỗi chỉ lóe lên MỘT lần đọc rồi vào game
                self.user, self.screen = self.pending_user, "main"
        if self.screen == "result_ok" and getattr(self, "_closing", 0) > 0:      # behavior slow_close=n: bấm «Đóng» xong n lần đọc sau hộp mới đóng
            self._closing -= 1
            if self._closing == 0:
                self.screen = "shop"
        uids = self.behavior.get("uids")                 # behavior uids={email: User ID}: màn tiêu đề hiện User ID của tài khoản game đang có
        if self.screen == "title" and uids and self.user and uids.get(self.user):
            t += " User ID: " + uids[self.user]
        if self.screen == "result_ok" and self.behavior.get("sticky_result"):
            # hộp thoại kẹt nằm ĐÈ lên cửa hàng: chữ của cửa hàng và nút mua phía sau vẫn đọc được, vẫn «bấm» được
            t = SCREENS["result_ok"] + " " + SCREENS["shop"] + " Mua ngay"
        if self.behavior.get("unavail_label") and self.screen in ("shop", "confirm", "result_ok", "frozen"):
            t += " Ưu đãi tuần: Đã mua gói này rồi"          # nhãn in SẴN trên ô của một gói khác
        miss = self.behavior.get("ocr_miss")       # (màn hình, chữ bị đọc hụt, số lần hụt, [bỏ qua mấy lần đọc đầu])
        if miss and miss[0] == self.screen and miss[1] in t:
            skip = miss[3] if len(miss) > 3 else 0
            if skip > 0:
                self.behavior["ocr_miss"] = (miss[0], miss[1], miss[2], skip - 1)
            elif miss[2] > 0:
                self.behavior["ocr_miss"] = (miss[0], miss[1], miss[2] - 1, 0)
                t = t.replace(miss[1], "")
        if getattr(self, "otp_bar", False) and self.screen in ("otp", "otp_error", "otp_busy"):
            t += " Xong Dán mã từ tin nhắn"                  # thanh của bàn phím hiện ra khi ô mã có con trỏ (không phải lời của game)
        if self.behavior.get("hide_under_pointer") and self.pointer is not None:
            t = t.replace("Mua thành công!", "")              # con trỏ đang nằm đè lên đúng dòng chữ kết quả
        hd = self._hovered()
        if hd and hd[2] > 0 and hd[1] in t:
            self.behavior["hover_drop"] = (hd[0], hd[1], hd[2] - 1)
            t = t.replace(hd[1], "")
        return t

    def _hovered(self):
        """behavior hover_drop=(màn hình, chữ, số lần): con trỏ đang đứng trên màn đó thì nút đổi màu (hiệu ứng rê chuột của iOS — ảnh khác ảnh
        lúc không có con trỏ) và bộ đọc chữ đọc HỤT chữ đó chừng ấy lần (đo thật: nút «Login» đỏ sẫm chữ trắng thành hồng nhạt chữ xám)."""
        hd = self.behavior.get("hover_drop")
        return hd if hd and self.pointer is not None and hd[0] == self.screen else None

    # ---- trang nhập mã kiểu KONAMI (behavior konami) ----
    def _status_bar(self):
        """behavior status_bar: thanh trạng thái iOS — giờ + % pin (bộ đọc chữ đọc THIẾU dấu %) đổi theo mỗi lần đọc."""
        if not self.behavior.get("status_bar"):
            return ""
        if self.behavior.get("battery") is not None:      # pin CỐ ĐỊNH (vd «9» — trùng đúng chữ số còn trong ô)
            return "10:05 %s" % self.behavior["battery"]
        if self.behavior.get("clock_misread"):
            # giờ «9:41» bị đọc LỆCH thành «9 41» đúng MỘT lần: lần đọc thứ 2 sau khi bấm vào ô mã ở lần gõ đầu = lần đọc mốc «ô trống» thứ nhất
            # (lần 1 = mốc lời trước khi gõ, lần 2–3 = hai lần đọc mốc «ô trống»)
            pre = not self.k_submits and self.screen == "otp" and self.otp_bar
            self._cm = getattr(self, "_cm", 0) + (1 if pre else 0)
            if self.behavior["clock_misread"] == "all":      # đọc lệch ở MỌI lần trước khi gửi mã nào (lấy mốc trọn trong lúc đó)
                return "9 41" if not self.k_submits else "9:41"
            return "9 41" if pre and self._cm == 2 else "9:41"
        self._sb = getattr(self, "_sb", 0) + 1
        return "10:%02d %d" % (self._sb % 60, 90 - self._sb % 30)

    def _konami_text(self):
        """Chữ đọc được trên trang nhập mã: tiêu đề chỉ thấy khi trang ở ĐẦU; lời báo sai mã nằm sát các ô (thấy cả khi cuộn); thanh phụ
        bàn phím («Done») khi bàn phím mở."""
        parts = [] if self.k_scrolled else ["My KONAMI Account Settings Security Help", "Two-Step Verification"]   # đầu trang: khuất khi cuộn
        if self.screen == "otp_error":
            parts.append("Your verification code is incorrect.")
            if self.behavior.get("konami_shift") and self.k_scrolled:
                # trang báo sai rồi bố cục LỆCH hẳn (phần lớn lời của mốc khuất / đổi) — chỉ còn lời báo sai, các ô, thanh phụ bàn phím
                box = "" if getattr(self, "_lines_split", False) else self._box_text()
                return " ".join(p for p in parts + [box, "Passwords Done" if self.otp_bar else ""] if p)
        parts.append("Please enter the 6-digit verification code contained in the email.")
        if not getattr(self, "_lines_split", False):   # đọc theo dòng: số trong ô là dòng riêng (FakeEyes.text_lines)
            parts.append(self._box_text())
        if self.k_bubble:
            parts.append("Fill out this field")
        parts.append("Skip two-factor authentication on this device for 180 days Submit")
        if self.otp_bar:
            parts.append("Passwords Done")
        if self.behavior.get("baseline_ghost") and not self.k_submits and self.screen == "otp" and self.otp_bar and not any(self.k_boxes):
            # số ma «9» (trùng số sẽ còn sót trong ô) hiện đúng MỘT lần — lần đọc thứ 2 sau khi bấm vào ô mã ở lần gõ đầu = lần đọc mốc «ô trống»
            # thứ nhất (lần 1 = mốc lời trước khi gõ)
            self._bg = getattr(self, "_bg", 0) + 1
            if self._bg == 2 or self.behavior["baseline_ghost"] == "all":
                parts.append("9")
        if self.behavior.get("ocr_ghost") and self.screen == "otp_error" and not any(self.k_boxes):
            # bộ đọc chữ chập chờn: trên trang báo sai, các ô TRỐNG, lần đọc ĐẦU «thấy» thêm một chữ số không có thật (một lần)
            self._gh = getattr(self, "_gh", 0) + 1
            if self._gh == 1:
                parts.append("7")
        return " ".join(p for p in parts if p)

    def _box_text(self):
        """Chữ số trong các ô như bộ đọc chữ thấy: tách từng ô («9 9»), gộp (behavior ocr_merge: «99»), hoặc HỤT (behavior ocr_drop_box:
        "alt" = cứ một lần đọc thì hụt, "once" = hụt đúng lần đọc đầu có số)."""
        ds = [d for d in self.k_boxes if d]
        if not ds:
            return ""
        drop = self.behavior.get("ocr_drop_box")
        if drop and getattr(self, "_tabbed", False):     # chỉ tính từ lúc tool dọn ô (đã nhấn Tab) — tức đúng các lần kiểm «ô sạch»
            self._db = getattr(self, "_db", 0) + 1
            if (drop == "alt" and self._db % 2 == 1) or (drop == "once" and self._db == 1):
                return ""
        if self.behavior.get("ocr_box_fmt"):              # bộ đọc dính viền ô vào số: «9.», «|9», «[9]»
            return " ".join(self.behavior["ocr_box_fmt"] % d for d in ds)
        return "".join(ds) if self.behavior.get("ocr_merge") else " ".join(ds)

    def _konami_box(self):
        """Bấm vào toạ độ ô mã: bàn phím đang mở thì toạ độ đó là thanh phụ bàn phím (cú bấm không vào ô nào); không thì con trỏ vào ô
        (ô đầu — hoặc ô trống đầu tiên với konami="first_empty"), bàn phím mở, trang cuộn xuống."""
        if self.otp_bar:
            return
        if self.behavior.get("konami") == "first_empty":
            self.k_idx = next((i for i, d in enumerate(self.k_boxes) if not d), 0)      # không ô nào trống → ô được bấm (ô đầu)
        else:
            self.k_idx = 0
        # konami_late: Safari chỉ cuộn khi số ĐẦU được gõ (mốc chụp ngay sau cú bấm vẫn thấy tiêu đề)
        self.focus, self.otp_bar, self.k_scrolled = "otp", True, self.k_scrolled or not self.behavior.get("konami_late")

    def _konami_type(self, s):
        for ch in s:
            if self.k_idx is None:
                return
            self.k_bubble, self.k_scrolled = False, True
            if self.k_boxes[self.k_idx]:
                continue                                 # ô đã có số (mỗi ô MỘT ký tự): phím rơi mất
            self.k_boxes[self.k_idx] = ch
            self.k_idx = min(self.k_idx + 1, len(self.k_boxes) - 1)     # trang tự chuyển sang ô kế

    def _konami_key(self, name):
        if self.k_idx is None:
            return
        if name == "back":                               # ô có số → xoá số đó; ô trống → lùi về ô trước và xoá nó
            sticky = self.behavior.get("konami_sticky")
            if sticky is not None and self.k_idx >= sticky and self.k_boxes[self.k_idx]:
                self.k_idx -= 1                          # konami_sticky=k: ô từ thứ k trở đi có số thì xoá lùi chỉ LÙI con trỏ, KHÔNG xoá số
                return
            if self.k_boxes[self.k_idx]:
                self.k_boxes[self.k_idx] = ""
            elif self.k_idx > 0 and not self.behavior.get("konami_noback"):     # konami_noback: ô trống thì xoá lùi không làm gì
                self.k_idx -= 1
                self.k_boxes[self.k_idx] = ""
        elif name == "tab":                              # sang ô kế; quá ô cuối thì ra khỏi dãy ô (tới công tắc «Skip …»)
            self._tabbed = True
            if self.k_idx < len(self.k_boxes) - 1:
                self.k_idx += 1
            else:
                self.k_idx, self.focus = None, "skip"
        elif name in ("enter", "return"):
            if not all(self.k_boxes):
                self.k_bubble = True                     # trình duyệt chặn: mã CHƯA được gửi tới KONAMI
                return
            code = "".join(self.k_boxes)
            self.k_submits.append(code)
            acc = self.accounts[self.pending_user]
            if code == acc["otp"]:
                self.user, self.screen, self.focus, self.k_idx, self.otp_bar = self.pending_user, "main", None, None, False
            else:
                self.screen = "otp_error"                # trang báo sai, vẫn cuộn, bàn phím vẫn mở, các ô giữ nguyên số cũ (trường hợp khó nhất)

    def swipe(self, direction):
        if self.behavior.get("konami") and self.screen in ("otp", "otp_error") and direction == "down":
            self.k_scrolled = False                      # vuốt ngón tay xuống = cuộn trang lên đầu
            return
        if self.screen == "shop" and direction == "left":
            self.screen = "shop2"
        elif self.screen == "shop2" and direction == "right":
            self.screen = "shop"

    # ---- bàn phím ----
    def type(self, s):
        self.keylog.append(s)
        if self.behavior.get("konami") and self.screen in ("otp", "otp_error"):
            self._konami_type(s)
            return
        if self.focus:
            if self.focus == "otp" and s and self.behavior.get("otp_drop", 0) > 0:
                self.behavior["otp_drop"] -= 1           # bàn phím rớt một phím: ô mã thiếu một số
                s = s[:-1]
            self.typed[self.focus] += s

    def key(self, name):
        self.keys = getattr(self, "keys", []) + [name]   # mọi phím đã nhấn (theo thứ tự)
        if self.behavior.get("konami") and self.screen in ("otp", "otp_error"):
            self._konami_key(name)
            return
        if name == "back":
            if self.focus:
                self.typed[self.focus] = ""
        elif name == "tab":
            if self.screen in ("login", "login_error") and self.focus == "user":
                self.focus = "pass"
            elif self.screen in ("otp", "otp_error", "otp_busy") and self.focus == "otp":
                self.focus = None                        # ô mã MỘT ô nhập: Tab đưa con trỏ ra khỏi ô (gõ sau đó không vào đâu)
        elif name in ("enter", "return"):
            self._enter()

    def combo(self, keys):
        if keys == "gui h":
            self.screen, self.focus = "home", None
        elif keys == "gui space":
            self.screen, self.focus = "spotlight", "spot"
            self.typed["spot"] = ""

    def _enter(self):
        if self.screen == "spotlight":
            if self.typed["spot"].strip().lower() == "efootball":
                # game mở lại đúng trạng thái cũ: còn phiên → vào thẳng trang chủ
                self.screen, self.focus = ("main", None) if self.user else ("login", None)
                self.launches += 1
                if self.behavior.get("launch_kpage"):        # behavior launch_kpage: trang lỗi hiện TRƯỚC khi gõ tài khoản
                    self.screen, self.focus = "kpage", None
                    return
                if self.behavior.get("launch_break_after_otp") and self.otp_shown >= 1:
                    self.screen, self.focus = "launch_broken", None
                if self.behavior.get("transfer"):
                    # game kiểu eFootball: mở lên LUÔN ở màn tiêu đề, dữ liệu vẫn là của tài khoản đăng nhập gần nhất (không có đăng xuất);
                    # bấm «Data Transfer» ở đó thì ra form đăng nhập, đăng nhập xong tài khoản mới THAY tài khoản cũ
                    self.screen, self.focus = "title", None
                self.typed.update(user="", **{"pass": ""})
        elif self.screen == "login" and self.behavior.get("two_login") and self.focus == "user":
            # behavior two_login: trang đăng nhập hai chặng như KONAMI thật («Login» sau email, rồi mới tới mật khẩu). kfirst=n: n lần «Login» ĐẦU ra trang
            # lỗi; kfirst_odd: ra một màn lạ khác
            if self.behavior.get("kfirst", 0) > 0:
                self.behavior["kfirst"] -= 1
                self.screen, self.focus = "kpage", None
            elif self.behavior.get("kfirst_odd"):
                self.screen, self.focus = "launch_broken", None
            else:
                self.focus = "pass"
        elif self.screen in ("login", "login_error"):
            u, p = self.typed["user"], self.typed["pass"]
            acc = self.accounts.get(u)
            self.typed.update(user="", **{"pass": ""})
            if self.behavior.get("kpage", 0) > 0:
                self.behavior["kpage"] -= 1
                self.screen, self.focus, self.pending_user = "kpage", None, u
                if self.behavior.get("kpage_in"):        # trang lỗi hiện nhưng game ĐÃ vào tài khoản
                    self.user = u
            elif not acc or acc["password"] != p:
                self.screen, self.focus = "login_error", None
            elif self.behavior.get("refuse") == "login":
                self.screen, self.focus = "refused", None
            elif acc.get("otp") and not (self.behavior.get("otp_once") and self.otp_shown >= 1):
                self.pending_user = u
                self.screen, self.focus = "otp", "otp"
                self.typed["otp"] = ""
                if self.behavior.get("konami"):          # trang mới: ô trống, chưa ô nào có con trỏ, bàn phím đóng, trang ở đầu
                    self.focus, self.otp_bar = None, False
                    self.k_boxes, self.k_idx, self.k_scrolled, self.k_bubble = [""] * 6, None, False, False
                self.otp_shown += 1
                self.otp_at = time.time()
                codes = acc.get("otp_codes")             # game gửi mã MỚI mỗi lần đăng nhập: mã của lần trước hết dùng được
                if codes:
                    acc["otp"] = codes[min(self.otp_shown, len(codes)) - 1]
            else:
                self.user, self.screen, self.focus = u, ("transferred" if self.behavior.get("transferred") else "main"), None
        elif self.screen in ("otp", "otp_error", "otp_busy"):
            if self.behavior.get("otp_need6") and len(self.typed["otp"]) < 6:
                return                                   # mã chưa đủ 6 số: trang KHÔNG nhận, cũng không báo gì (như ô «mỗi số một ô»)
            if self._otp_dead():                         # gửi mã khi phiên đã hết: trang báo hết phiên, mã đó bỏ
                self.screen, self.focus, self.typed["otp"] = "otp_gone", None, ""
                return
            if self.behavior.get("otp_odd", 0) > 0:      # game NHẬN mã rồi trả lời bằng một câu lạ (không phải câu «mã sai» đã khai), vẫn ở trang nhập mã
                self.behavior["otp_odd"] -= 1
                self.screen, self.focus, self.typed["otp"] = "otp_busy", "otp", ""
                return
            acc = self.accounts[self.pending_user]
            if self.typed["otp"] == acc["otp"] and self.behavior.get("refuse") == "otp":
                self.screen, self.focus = "refused", None   # mã đúng nhưng game từ chối chuyển dữ liệu
            elif self.typed["otp"] == acc["otp"] and self.behavior.get("fail_after_otp"):
                self.screen, self.focus = "login_error", None   # mã đúng rồi game mới báo sai email / mật khẩu
            elif self.typed["otp"] == acc["otp"]:
                self.user, self.screen, self.focus = self.pending_user, "main", None
            else:
                self.screen, self.focus = "otp_error", "otp"
            self.typed["otp"] = ""

    # ---- chuột ----
    def click(self):
        self.clicks += 1
        label = self.targets.get(self.pointer)
        if label:
            self.tap(label)

    def tap(self, label):
        s = self.screen
        self.tapped = getattr(self, "tapped", []) + [label]
        if s == "shop" and self.behavior.get("sar"):            # hộp «Show Ad Rewards?» đang che: chỉ hai nút của hộp ăn cú bấm
            if label in ("show", "dontshow") and not self.behavior.get("sar_stuck"):
                self.behavior["sar"] = False
                self.sar_answer = label
                self.sar_at = len(self.purchases)
            return
        if s == "shop" and self.behavior.get("old_box"):        # hộp «mua thành công» cũ đang che: chỉ nút «Đóng» ăn
            if label == "dong":
                self.behavior["old_box"], self.old_closed_at = False, len(self.purchases)
            return
        if s == "result_ok" and "dong" in label and self.behavior.get("slow_close"):
            if not getattr(self, "_closing", 0):
                self._closing = int(self.behavior["slow_close"])
            return
        if s in ("login", "login_error") and "dangnhap" in label:
            self.screen, self.focus = "login", "user"
        elif s == "store_ok" and label == "ok":
            self.screen = "result_ok"
        elif s == "transferred" and "totitlescreen" in label:
            self.screen = "title"
        elif s == "title" and "nhandebatdau" in label and self.user:
            self.screen = "main"                             # vào game bằng tài khoản game đang có trên máy
        elif s == "title" and "datatransfer" in label:
            self.screen, self.focus = "login", None
        elif self.behavior.get("konami") and s in ("otp", "otp_error") and label == "obox":
            self._konami_box()
        elif s in ("otp", "otp_error", "otp_busy") and label in ("done", "xong") and getattr(self, "otp_bar", False):
            self.focus, self.otp_bar, self.k_idx = None, False, None      # nút «Done» của thanh phụ bàn phím: đóng bàn phím (trang giữ chỗ cuộn)
        elif s in ("otp", "otp_error", "otp_busy") and "nhapma" in label:
            self.focus, self.otp_bar = "otp", True           # bấm vào ô mã: ô có con trỏ, thanh của bàn phím hiện ra
        elif s == "main" and "cuahang" in label:
            self.shop_taps = getattr(self, "shop_taps", 0) + 1
            if not self.behavior.get("shop_locked"):      # behavior shop_locked: cửa hàng «bảo trì» — bấm không vào (kẹt sau đăng nhập)
                self.screen = "shop"
        elif s in ("main", "shop", "shop2") and "dangxuat" in label:
            if not self.behavior.get("no_logout"):
                self.user, self.screen, self.focus = None, "login", None
        elif s == "shop" and ("1050" in label or "1,050" in label):
            if self.behavior.get("card_stuck") is not None and len(self.purchases) >= self.behavior["card_stuck"]:
                self.screen = "frozen"                  # behavior card_stuck=n: từ lượt mua thứ n+1, bấm ô gói xong game treo (chưa tới «Mua ngay»)
            elif self.behavior.get("one_tap_buy"):
                self.purchases.append((self.user, "coin_1050"))
                self.screen = "result_ok"
            else:
                self.pending_pkg, self.screen = "coin_1050", "confirm"
        elif s == "shop2" and "huyenthoai" in label:
            self.pending_pkg, self.screen = "legend", "confirm"
        elif s == "shop" and "khoidau" in label:
            if "starter" in self.accounts[self.user]["owned"]:
                self.screen = "owned"
            else:
                self.pending_pkg, self.screen = "starter", "confirm"
        elif s == "confirm" and "muangay" in label:
            if self.behavior.get("freeze_on_buy"):
                self.screen = "frozen"              # treo: không biết đã trừ tiền hay chưa
            elif self.behavior.get("fail_payment"):
                self.screen = "result_fail"
            elif self.behavior.get("apple_credit"):
                self.screen = "pay_problem"            # Apple ID của máy hết số dư: hộp thoại chặn, chưa trừ tiền
            else:
                self.purchases.append((self.user, self.pending_pkg))
                if self.pending_pkg == "starter":
                    self.accounts[self.user]["owned"].add("starter")
                self.screen = "result_ok"
                if self.behavior.get("slow_result"):                  # kết quả hiện ra CHẬM (game còn «Đang xử lý»)
                    self.screen, self._slow = "frozen", int(self.behavior["slow_result"])
                elif self.behavior.get("store_alert"):
                    self.screen = "store_ok"
                if self.on_purchase:
                    self.on_purchase()
        elif s in ("result_ok", "result_fail", "owned") and "dong" in label:
            if not (s == "result_ok" and self.behavior.get("sticky_result")):    # hộp thoại «mua thành công» kẹt, không đóng được
                self.screen = "shop"
                if self.behavior.get("sar_after_buy"):          # hộp «Show Ad Rewards?» hiện SAU khi đã mua (đóng hộp kết quả)
                    self.behavior["sar"], self.behavior["sar_after_buy"] = True, False


class FakeHands:
    """Nhận đúng các lệnh của firmware ESP32 (type/key/combo/click/status)."""

    def __init__(self, game):
        self.g = game

    def send(self, cmd, wait=0.5):
        g = self.g
        with g.lock:
            if cmd == "status":
                return "OK ble=connected" if g.ble else "OK ble=disconnected"
            if not g.ble:
                return "ERR not-connected"
            if cmd == "home":                                   # ghim con trỏ về góc → không còn che gì
                g.pointer = None
                return "OK home"
            if cmd.startswith("move "):
                return "OK move"
            if cmd.startswith("type "):
                g.type(cmd[5:])
                return "OK type %d" % len(cmd[5:])
            if cmd.startswith("key "):
                g.key(cmd[4:])
                return "OK key " + cmd[4:]
            if cmd.startswith("combo "):
                g.combo(cmd[6:])
                return "OK combo"
            if cmd == "click":
                g.click()
                if g.behavior.get("explode_click") == g.clicks:      # lệnh ĐÃ tới iPhone rồi cổng serial mới lỗi
                    raise OSError("device reports readiness to read but returned no data (giả lập)")
                return "OK click"
            return "ERR cmd?"

    def wait_connected(self, timeout=15.0):
        return self.g.ble


class BurstHands(FakeHands):
    """Board có lệnh gửi liền mạch (như board thật) → code đi nhánh `burst` của stepexec.click()."""
    WAKE = ("move 1 0", "move -1 0")

    def burst(self, cmds, wait=1.0):
        return [self.send(c) for c in cmds]


class FakeEyes:
    def __init__(self, game):
        self.g = game

    def screenshot(self):
        if not self.g.can_shot or self.g.behavior.get("shot_fail_on") == self.g.screen:
            raise RuntimeError("Chụp màn thất bại (máy giả)")
        if self.g.behavior.get("shot_fail_once") == self.g.screen:   # trục trặc thoáng qua: hỏng đúng một lần
            self.g.behavior["shot_fail_once"] = None
            raise RuntimeError("Chụp màn thất bại (máy giả, một lần)")
        # mỗi màn hình một ảnh CỐ ĐỊNH và khác hẳn nhau (sọc chéo, bề rộng sọc theo thứ tự màn hình): so vùng ảnh (stepexec._patch_same)
        # luôn thấy «màn hình đã đổi». (Trước đây tô màu theo hash(tên màn) — hash chuỗi của Python đổi theo mỗi lần chạy, có lần hai màn
        # khác nhau ra gần cùng màu → bài thử lúc đạt lúc không.)
        k = list(SCREENS).index(self.g.screen) + 1
        img = np.zeros((80, 45, 3), dtype=np.uint8)
        img[(np.add.outer(np.arange(80), np.arange(45)) // k) % 2 == 1] = 255
        if self.g._hovered():                                   # nút dưới con trỏ đổi màu → ảnh khác ảnh lúc chưa có con trỏ
            img = 255 - img
        return img

    def read_text(self, img=None, **kw):
        return self.g.text()

    def text_lines(self, img=None):
        """Chữ theo DÒNG (có toạ độ) — chỉ màn cửa hàng có bố cục ô gói (ảnh giả 45×80): ô «1,050 / 249.000» và ô gói «1 lần»
        «Khởi đầu / 25.000» kèm «Remaining: 1». Tài khoản đã mua gói khởi đầu thì game ẨN ô đó (như game thật)."""
        g = self.g
        if g.screen == "shop":
            box = lambda t, x, y: {"text": t, "x": x, "y": y, "w": 8, "h": 4}
            if getattr(g, "shop_page", 0) == 1:            # behavior scroll_shop: trang 2 của danh sách (một ô gói KHÔNG có trong pool)
                out = [box("3,000", 33, 20), box("990.000", 33, 40), box("Cuối danh sách", 22, 70)]   # chữ chỉ có ở màn CUỐI («list_end»)
                for ln in out:
                    g.targets[(int(ln["x"]), int(ln["y"]))] = norm_text(ln["text"]).replace(" ", "")
                return out
            out = [box("1,050", 33, 20), box("249.000", 33, 40)]
            if g.behavior.get("scroll_shop"):
                out.append(box("Đầu danh sách", 22, 70))        # chữ chỉ có ở màn ĐẦU danh sách (luật pool «list_start»)
            if g.behavior.get("sar"):                          # hộp «Show Ad Rewards?» đè lên danh sách: tiêu đề + hai nút, mỗi nút MỘT dòng
                out += [box("Show Ad Rewards?", 22, 8), box("Don't Show", 14, 60), box("Show", 30, 60)]
            if g.behavior.get("old_box"):
                out += [box("Mua thành công!", 22, 8), box("Đóng", 22, 60)]
            if not (g.user and "starter" in (g.accounts.get(g.user) or {}).get("owned", set())):
                # behavior starter_price: ô gói khởi đầu ghi giá KHÁC giá web khai (lệch dữ liệu — đơn thử 69)
                out += [box("Khởi đầu", 12, 20), box(g.behavior.get("starter_price", "25.000"), 12, 40), box("Remaining: 1", 12, 12)]
            # bấm vào chỗ của một dòng (bước tìm theo ô bấm vào toạ độ của dòng chữ) → game nhận ra nhãn đó (như find_text)
            for ln in out:
                g.targets[(int(ln["x"]), int(ln["y"]))] = norm_text(ln["text"]).replace(" ", "")
            return out
        if g.behavior.get("ocr_no_lines") and g.screen in ("otp", "otp_error"):
            raise RuntimeError("bộ đọc chữ không cho vị trí dòng (máy giả)")
        if g.behavior.get("konami") and g.screen in ("otp", "otp_error"):     # trang mã KONAMI: thanh trạng thái (nếu có) là dòng RIÊNG ở mép trên
            # dãy ô mã là DÒNG riêng (chỉ có số), các chữ khác của trang là một dòng
            sb = g._status_bar()
            g._lines_split = True
            try:
                main, boxes = g._konami_text(), g._box_text()
            finally:
                g._lines_split = False
            return ([{"text": sb, "x": 22, "y": 1, "w": 10, "h": 2}] if sb else []) + [{"text": main, "x": 22, "y": 40, "w": 10, "h": 4}] + \
                ([{"text": boxes, "x": 22, "y": 50, "w": 10, "h": 4}] if boxes else [])
        return [{"text": g.text(), "x": 22, "y": 40, "w": 10, "h": 4}]

    def find_text(self, needle, img=None, **kw):
        n = norm_text(needle).replace(" ", "")
        if not n or n not in norm_text(self.g.text()).replace(" ", ""):
            return None
        pos = self.g.positions.setdefault(n, (11 + 60 * len(self.g.positions), 40 + len(n)))    # mỗi nhãn một chỗ cố định
        self.g.targets[pos] = n
        return pos


class FakeNav:
    def __init__(self, game):
        self.g = game
        self.h = (BurstHands if game.behavior.get("burst") else FakeHands)(game)
        self.e = FakeEyes(game)

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.miss = None
        if self.g.behavior.get("pointer_fail"):
            return False
        self.g.pointer = (x, y)
        if self.g.behavior.get("change_before_click"):          # trong lúc đưa con trỏ tới, màn hình đã đổi
            self.g.screen = "frozen"
        if verify is not None and not verify(self.e.screenshot()) and not self._hover_only(verify):
            self.miss = VANISHED + " (màn hình đã đổi)"            # thứ cần bấm không còn ở đó → không bấm (lý do y như Nav thật)
            return False
        if click:
            self.h.send("click")
        return True

    def _hover_only(self, verify) -> bool:
        """Theo HỢP ĐỒNG của Nav thật (nav._tap_at → hover_park — kiểm bằng ảnh dựng ở test_nav, phần 3c): hàm kiểm không thấy thứ cần bấm,
        mà khác biệt so với ảnh nền CHỈ là nút đổi màu dưới con trỏ (FakeGame `hover_drop` — sự thật của máy giả) và KHÔNG ở giai đoạn MUA
        (stepexec.money: nav.buying hoặc careful_ocr) → Nav đưa con trỏ ra khỏi nút và kiểm lại bằng chính hàm kiểm trên ảnh HIỆN TẠI lúc con
        trỏ không còn trên nút (ở đây: ảnh của máy giả khi không có con trỏ)."""
        if stepexec.money(self) or not self.g._hovered():
            return False
        keep, self.g.pointer = self.g.pointer, None
        try:
            return bool(verify(self.e.screenshot()))
        finally:
            self.g.pointer = keep

    def flick(self, direction, at=None):
        if self.g.behavior.get("pointer_fail"):
            return False
        self.g.gestures.append(("flick", direction))
        self.g.swipe(direction)
        return True

    def swipe(self, x1, y1, x2, y2):
        if self.g.behavior.get("pointer_fail"):
            return False
        self.g.gestures.append(("swipe", x1, y1, x2, y2))
        if self.g.behavior.get("scroll_shop") and self.g.screen == "shop":     # danh sách gói 2 trang: kéo sang trái = trang sau
            self.g.shop_page = max(0, min(1, getattr(self.g, "shop_page", 0) + (1 if x2 < x1 else -1)))
        return True

    def hold_at(self, x, y, seconds=1.0, verify=None):
        if self.g.behavior.get("pointer_fail"):
            return False
        if self.g.behavior.get("change_before_click"):
            self.g.screen = "frozen"
        if verify is not None and not verify(self.e.screenshot()):
            return False
        self.g.gestures.append(("hold", x, y, seconds))
        return True

    def ensure_english(self, **kw):
        self.kb_calls = getattr(self, "kb_calls", 0) + 1
        if self.g.behavior.get("kb_raise", 0) >= self.kb_calls:
            raise RuntimeError("Chụp màn thất bại (máy giả)")
        return (not self.g.behavior.get("kb_telex")), "afaf"


# ====================== web nạp giả ======================
RULES = [
    {"when": "logged_out", "value": "Konami ID"},
    {"when": "login_success", "value": "Trang chủ"}, {"when": "login_fail", "value": "không chính xác", "note": "sai tài khoản hoặc mật khẩu"},
    {"when": "need_otp", "value": "mã xác minh"}, {"when": "otp_wrong", "value": "Mã không hợp lệ"},
    {"when": "purchase_success", "value": "Mua thành công"}, {"when": "purchase_fail", "value": "Thanh toán thất bại"},
    {"when": "package_unavailable", "value": "Đã mua gói này"},
]
OTP_CFG = {"enabled": True, "timeout": 60, "max_requests": 2, "hint": ""}
COIN = {"code": "coin_1050", "name": "1050 Coins", "ocr_text": "1050|1,050", "price_text": "249.000", "limit_type": "multi", "max_qty": 5}


def make_shop():
    """Web nạp giả với các game (pool) của bài thử. Bước của đơn soạn ở TOOL (BASE_STEPS bên dưới) — pool trên web nạp chỉ có luật + gói."""
    shop = FakeShop()
    shop.features = BASE_FEATURES                  # `--old-shop`: web chưa có «chờ khách»
    shop.add_game("game-test", "Game test", RULES, OTP_CFG, packages=[
        COIN,
        {"code": "starter", "name": "Gói Khởi đầu", "ocr_text": "Khởi đầu", "price_text": "25.000", "limit_type": "once"},
        {"code": "ghost", "name": "Gói không có trên màn", "ocr_text": "Kim cương vô cực", "limit_type": "multi"}])
    # pool cấu hình DỞ: không có luật nào → tool phải từ chối chạy
    shop.add_game("game-bare", "Game thiếu luật", [{"when": "login_fail", "value": "không chính xác"}], OTP_CFG,
                  packages=[dict(COIN, price_text="")])
    # pool có gói nằm ở TRANG 2 của cửa hàng: phải vuốt mới thấy (bước vuốt + bấm giữ nằm trong kịch bản của tool — SWIPE_NAV)
    shop.add_game("game-swipe", "Game vuốt trang", RULES, OTP_CFG,
                  packages=[{"code": "legend", "name": "Gói Huyền thoại", "ocr_text": "Huyền thoại", "limit_type": "multi", "max_qty": 5}])
    return shop


# pool ĐỜI CŨ của Topup Gateway: còn lưu các danh sách bước soạn ở gateway (dạng {type, value}). Web nạp mới không bao giờ trả các danh sách này;
# tool vẫn giữ hàm đổi chúng sang dạng của mình (jobflow.legacy_gateway_steps) → chỉ thử hàm đó trên dữ liệu tại chỗ.
LEGACY_POOL = {
    "login_steps": [{"type": "launch", "value": "efootball"}, {"type": "wait_text", "value": "Konami ID @3s"},
                    {"type": "tap_text", "value": "Đăng nhập"}, {"type": "type", "value": "{{username}}"},
                    {"type": "key", "value": "tab"}, {"type": "type", "value": "{{password}}"}, {"type": "key", "value": "enter"}],
    "nav_steps": [{"type": "tap_text", "value": "Cửa hàng"}],
    "purchase_steps": [{"type": "tap_text", "value": "{{package.ocr_text}}"}, {"type": "tap_text", "value": "Mua ngay"}],
    "after_purchase_steps": [{"type": "tap_text", "value": "Đóng"}],
    "finish_steps": [{"type": "tap_text", "value": "Đóng", "optional": True}, {"type": "tap_text", "value": "Đăng xuất"},
                     {"type": "wait_text", "value": "Konami ID @3s"}, {"type": "home", "value": ""}],
}


def customer(shop, h, codes):
    """Đóng vai KHÁCH: mỗi lần đơn đòi OTP thì nhập mã kế tiếp trong `codes` (ở trang đơn của web nạp)."""
    def run():
        answered = 0
        end = time.time() + 60
        while time.time() < end:
            j = shop.job(h)
            if j["status"] in ("done", "failed", "review", "manual"):
                return
            if j["status"] == "need_otp" and j["otp"]["state"] == "waiting" and j["otp"]["seq"] > answered and answered < len(codes):
                shop.submit_otp(h, codes[answered])
                answered = j["otp"]["seq"]
            time.sleep(0.15)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


# Bước của MỘT đơn, soạn trong kịch bản nhận đơn ở tool (nơi duy nhất soạn bước). OTP để trống = gõ mã rồi Enter.
# «Đóng» ở giai đoạn kết thúc là bước TUỲ CHỌN: có hộp thoại thì đóng, không có thì bỏ qua → dùng được từ mọi màn hình.
BASE_STEPS = {
    "login": [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3}, {"type": "tap_text", "text": "Đăng nhập"},
              {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
    "otp": [],
    "nav": [{"type": "tap_text", "text": "Cửa hàng"}],
    "purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "tap_text", "text": "Mua ngay"}],
    "after": [{"type": "tap_text", "text": "Đóng"}],
    "finish": [{"type": "tap_text", "text": "Đóng", "optional": True}, {"type": "tap_text", "text": "Đăng xuất"},
               {"type": "wait_text", "text": "Konami ID", "timeout": 3}, {"type": "home"}],
}
# pool «game-swipe»: gói nằm ở TRANG 2 của cửa hàng → vuốt mới thấy; thêm một bước bấm giữ (tuỳ chọn)
SWIPE_NAV = [{"type": "tap_text", "text": "Cửa hàng"}, {"type": "swipe", "dir": "left"}, {"type": "hold_text", "text": "trang 2", "seconds": 0.5, "optional": True}]


def order_script(pool="game-test", local_steps=None, check_keyboard=False):
    """Kịch bản NHẬN ĐƠN cho phép thử: BASE_STEPS, `local_steps` thay nguyên giai đoạn được nêu (đã đánh dấu «đã chép bước đời cũ»)."""
    steps = json.loads(json.dumps(BASE_STEPS))
    steps.update(json.loads(json.dumps(local_steps or {})))
    return {"id": "nd-test", "name": "Nạp theo đơn", "mode": "orders", "steps": [], "loops": 1,
            "orders": {"pool": pool, "steps": steps, "login_wait": 5, "purchase_wait": 5, "check_keyboard": check_keyboard, "gw_steps_copied": True}}


class Rig:
    """Một máy giả + bộ chạy thật, nối với web nạp giả."""
    N = 0

    def __init__(self, shop, game, name=None, gateway_cls=Gateway, local_steps=None, journal_dir=None, pool="game-test", check_keyboard=False):
        Rig.N += 1
        self.shop, self.game = shop, game
        self.name = name or "fake-%02d" % Rig.N
        self.logs = []
        self.jdir = journal_dir or tempfile.mkdtemp(prefix="tool-journal-")
        self.journal = Journal(self.jdir)
        self.nav = FakeNav(game)
        self.client = gateway_cls(shop.url, shop.key)
        self.runner = Runner(lambda n: self.nav, gateway_factory=lambda: self.client, journal=self.journal,
                             on_log=lambda e: self.logs.append(e))
        r = self.runner
        r.POLL_IDLE, r.NOT_READY_WAIT, r.HEARTBEAT_EVERY, r.RESULT_BASE, r.RESULT_TRIES, r.OTP_WAIT = 0.2, 0.3, 0.4, 0.05, 2, 1
        r.CLEAR_WAIT = 0.3
        self.group = {"id": "g-test", "name": "Nhóm thử", "devices": [self.name]}
        self.script = order_script(pool, local_steps, check_keyboard)

    def start(self):
        return self.runner.start_machine(self.name, self.group, self.script)

    def status(self):
        return self.runner.status().get(self.name, {})

    def running(self):
        return self.runner.is_running(self.name)

    def stop(self, force=False, wait=10):
        self.runner.stop_machine(self.name, force)
        wait_until(lambda: not self.running(), wait)

    def text(self):
        return " | ".join(e["text"] for e in self.logs)


def accounts():
    return {
        "a@test.vn": {"password": "PassA#1", "otp": None, "owned": set()},
        "otp@test.vn": {"password": "PassB#2", "otp": "654321", "owned": set()},
        "owned@test.vn": {"password": "PassC#3", "otp": None, "owned": {"starter"}},
    }


class RuleGame:
    """iPhone giả cho «luật luôn bật»: game đòi cập nhật → App Store (Có gì mới · Cập nhật) → đang tải → «Mở» → màn hình bắt đầu.
    Mỗi nút là MỘT dòng chữ riêng (như máy thật). `dl_reads`: số lần nhìn màn «đang tải» trước khi tải xong (None = không bao giờ xong)."""

    SCREENS = {"update": ["Update Available", "A new version is available. Download and update the game now.", "Update"],
               "store": ["eFootball", "Có gì mới", "Phiên bản 5.2", "Cập nhật"],
               "dl": ["eFootball", "Có gì mới", "Phiên bản 5.2"],
               "done": ["eFootball", "Có gì mới", "Phiên bản 5.2", "Mở"],
               "title": ["Konami Digital Entertainment", "Tap to Start"],
               "menu_update": ["Update Available", "A new version is available.", "Update", "Shop", "eFootball Points"],
               "done_shop": ["eFootball", "Có gì mới", "Mở", "Shop"],
               "stuck": ["Upgrade", "Bạn có muốn nâng cấp?"]}
    FLOW = {("update", "update"): "store", ("store", "capnhat"): "dl", ("done", "mo"): "title"}

    def __init__(self, screen="update", dl_reads=2, done="done"):
        self.screen, self.dl_reads, self.taps, self.lock, self.done = screen, dl_reads, [], threading.Lock(), done
        self.pointer, self.ble = None, True

    def lines(self):
        if self.screen == "dl" and self.dl_reads is not None:
            self.dl_reads -= 1
            if self.dl_reads < 0:
                self.screen = self.done
        return self.SCREENS[self.screen]


class RuleNav:
    def __init__(self, game, rules=None, extra_read=""):
        g = self.g = game
        self.rules = stepexec.compile_rules(rules) if rules else None
        self.notes = []
        self.rule_log = self.notes.append

        class H:
            def send(_s, cmd, wait=0.5):
                if cmd == "click" and g.pointer:
                    lab = norm_text(g.pointer[2]).replace(" ", "")
                    g.taps.append(lab)
                    g.screen = g.FLOW.get((g.screen, lab), g.screen)
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            def screenshot(_s):
                return np.zeros((80, 45, 3), dtype=np.uint8)

            def text_lines(_s, img=None):
                return [{"text": t, "x": 20, "y": 10 + 10 * i, "w": 20, "h": 6} for i, t in enumerate(g.lines())]

            def read_text(_s, img=None, **kw):              # (extra_read: chữ chỉ bộ đọc đầy đủ thấy — vd tesseract, không có trong dòng của Vision)
                return " ".join(g.lines()) + ((" " + extra_read) if extra_read else "")

            def find_text(_s, needle, img=None, **kw):       # như máy thật: dòng trọn chữ trước, không có thì dòng «có chứa»
                n = norm_text(needle).replace(" ", "")
                ls = _s.text_lines()
                hit = next((l for l in ls if norm_text(l["text"]).replace(" ", "") == n), None) or \
                    next((l for l in ls if n and n in norm_text(l["text"]).replace(" ", "")), None)
                return (hit["x"], hit["y"]) if hit else None
        self.h, self.e = H(), E()

    def tap_at(self, x, y, click=True, verify=None, **kw):
        line = next((l for l in self.e.text_lines() if (l["x"], l["y"]) == (x, y)), None)
        self.g.pointer = (x, y, line["text"] if line else "")
        if click:
            self.h.send("click")
        return True


EF_RULES = [{"text": "Update Available", "tap": "Update"},
            {"text": "Có gì mới", "tap": "Cập nhật", "then": "Mở", "then_max": 30},
            {"text": "Upgrade"}, {"text": "Download"}]
TITLE = [{"type": "wait_text", "text": "Tap to Start", "timeout": 0.3}]


def rules_tests():
    print("== Luật luôn bật của kịch bản (thấy Update / Upgrade / Download thì bấm) ==")
    import engine, screencheck, store
    real_settle = stepexec.LOOK_SETTLE
    stepexec.LOOK_SETTLE = 0
    try:
        # (1) cả chuỗi cập nhật: game → App Store → tải xong → «Mở» → kịch bản chạy tiếp
        g = RuleGame()
        nav = RuleNav(g, store.norm_rules(EF_RULES))
        okk, why, idx, touched = stepexec.run_steps(nav, TITLE, {})
        ok(okk is True and g.screen == "title" and g.taps == ["update", "capnhat", "mo"] and touched is True
           and len(nav.notes) == 3 and "Update Available" in nav.notes[0] and nav.notes[0].endswith("làm lại bước")
           and "đang chờ nút cuối (tối đa 30s)" in nav.notes[1] and "chờ «Mở» rồi bấm" in nav.notes[2] and nav.notes[2].endswith("làm lại bước"),
           "luật luôn bật: bước không làm được (chờ màn hình bắt đầu) → «Update Available» bấm «Update» → App Store bấm «Cập nhật», chờ tải xong "
           "rồi bấm «Mở» (KHÔNG bấm nhầm dòng «Có gì mới» lúc chờ — so trọn dòng) → làm lại bước, qua; nhật ký ghi mỗi lần làm + lúc bắt đầu chờ lâu",
           (okk, why, g.taps, nav.notes))
        # (2) không có luật → bước hỏng như cũ, không bấm gì
        g2 = RuleGame()
        okk2, why2, _, t2 = stepexec.run_steps(RuleNav(g2), TITLE, {})
        ok(okk2 is False and g2.taps == [] and t2 is False and "Tap to Start" in why2, "không có luật → bước hỏng như cũ, không tự bấm gì", (okk2, g2.taps))
        # (3) tối đa RULE_MAX lần mỗi bước (luật bấm mà màn hình không đổi → thôi, báo hỏng)
        g3 = RuleGame(screen="stuck")
        okk3, why3, _, _ = stepexec.run_steps(RuleNav(g3, store.norm_rules(EF_RULES)), TITLE, {})
        ok(okk3 is False and g3.taps == ["upgrade"] * stepexec.RULE_MAX and stepexec.RULE_MAX == 4,
           "luật bấm mà màn hình không đổi → tối đa 4 lần mỗi bước rồi báo hỏng (không bấm mãi)", g3.taps)
        # (4) tải mãi không xong → chờ tối đa then_max rồi thôi; bước báo hỏng; không bấm «Có gì mới»
        g4 = RuleGame(screen="store", dl_reads=None)
        nav4 = RuleNav(g4, [{"text": "Có gì mới", "tap": "Cập nhật", "then": "Mở", "then_max": 1}])
        t0 = time.time()
        okk4, _, _, _ = stepexec.run_steps(nav4, TITLE, {})
        ok(okk4 is False and g4.taps == ["capnhat"] and "chưa thấy nút cuối" in " ".join(nav4.notes) and time.time() - t0 < 20,
           "luật có «rồi chờ»: nút cuối không hiện trong then_max giây → thôi chờ, ghi rõ; không bấm nhầm chữ khác", (g4.taps, nav4.notes))
        # (5) đang ở bước MUA (nav.buying) → luật không làm gì
        g5 = RuleGame()
        nav5 = RuleNav(g5, store.norm_rules(EF_RULES))
        nav5.buying = True
        ok(stepexec.apply_rules(nav5) == (False, "") and g5.taps == [], "đang ở bước MUA (tiền thật) → luật luôn bật không bấm gì", g5.taps)
        # (6) màn hình khác ảnh mẫu → luật thử TRƯỚC khi hỏi AI / tạm dừng
        real_sc = (screencheck.wants_check, screencheck.score, screencheck.describe)
        g6 = RuleGame()
        nav6 = RuleNav(g6, store.norm_rules(EF_RULES))
        helped = []
        nav6.screen_helper = lambda st, why, img: (helped.append(why), (False, why))[1]
        real_wait = stepexec.SCREEN_WAIT
        try:
            screencheck.wants_check = lambda st: True
            cur = [g6]                                       # game đang được kiểm (so ảnh mẫu giả: «khớp» = đang ở màn hình bắt đầu)
            screencheck.score = lambda ref, shot, lines: {"ok": cur[0].screen == "title"}
            screencheck.describe = lambda sc: "khác ảnh mẫu"
            stepexec.SCREEN_WAIT = 0
            seen6, why6 = stepexec.screen_gate(nav6, {"type": "tap_text", "text": "Tap to Start", "screen": {"x": 1}})
            helped_first = len(helped)
            g6b = RuleGame(screen="stuck")
            cur[0] = g6b
            nav6b = RuleNav(g6b, [{"text": "Bạn có muốn", "tap": "Không có nút này"}])
            nav6b.screen_helper = nav6.screen_helper
            seen6b, _ = stepexec.screen_gate(nav6b, {"type": "tap_text", "text": "Tap to Start", "screen": {"x": 1}})
        finally:
            screencheck.wants_check, screencheck.score, screencheck.describe = real_sc
            stepexec.SCREEN_WAIT = real_wait
        ok(seen6 is True and g6.taps == ["update", "capnhat", "mo"] and helped_first == 0 and seen6b is False and len(helped) == 1 and g6b.taps == [],
           "màn hình khác ảnh mẫu: luật luôn bật thử TRƯỚC (cứu được thì không hỏi AI / không tạm dừng máy); không luật nào khớp (thấy chữ "
           "mà không thấy nút) → mới giao cho bộ xử lý màn hình lạ như cũ", (g6.taps, helped))
        # (7a) kịch bản thường: ngân sách 4 lần là cho CẢ bước (kiểm màn hình + làm lại), đặt lại ở mỗi bước — bước trước dùng hết không ảnh hưởng
        g7a = RuleGame(screen="stuck")
        nav7a = RuleNav(g7a, store.norm_rules(EF_RULES))
        nav7a.rules_used = stepexec.RULE_MAX                 # «bước trước» đã dùng hết
        ref_step = {"type": "wait_text", "text": "Tap to Start", "timeout": 0.2, "screen": {"x": 1}, "optional": True}   # (bỏ qua nếu lỗi → bước sau vẫn chạy)
        real_sc7 = (screencheck.wants_check, screencheck.score, screencheck.describe)
        real_wait7 = stepexec.SCREEN_WAIT
        try:
            screencheck.wants_check = lambda st: bool(st.get("screen"))
            screencheck.score = lambda ref, shot, lines: {"ok": False}
            screencheck.describe = lambda sc: "khác ảnh mẫu"
            stepexec.SCREEN_WAIT = 0
            engine.run_flow(nav7a, [ref_step, ref_step], log=lambda m: None, stop_on_fail=False)
        finally:
            screencheck.wants_check, screencheck.score, screencheck.describe = real_sc7
            stepexec.SCREEN_WAIT = real_wait7
        ok(g7a.taps == ["upgrade"] * (2 * stepexec.RULE_MAX),
           "kịch bản thường: mỗi bước tối đa 4 lần luật cho CẢ bước (kiểm ảnh mẫu + làm lại), ngân sách đặt lại TRƯỚC khi kiểm màn hình của mỗi "
           "bước (bước trước dùng hết không làm bước sau mất luật)", g7a.taps)
        # (7) kịch bản thường (engine.run_flow) cũng áp luật, ghi nhật ký
        g7, logs = RuleGame(), []
        nav7 = RuleNav(g7, store.norm_rules(EF_RULES))
        res7 = engine.run_flow(nav7, TITLE, log=logs.append)
        ok(res7 and res7[-1]["ok"] is True and g7.taps == ["update", "capnhat", "mo"] and sum("↺ luật" in l for l in logs) == 2
           and sum(n.endswith("làm lại bước") for n in nav7.notes) == 2,
           "kịch bản thường (1 lần / lặp) cũng áp luật luôn bật: làm luật rồi làm lại bước; nhật ký CỦA MÁY ghi «luật …» (không chỉ in ra màn hình)",
           (res7, logs, nav7.notes))
        # (8) kịch bản NHẬN ĐƠN: luật không bật sẵn (nav.order_rules) — mọi giai đoạn của đơn không tự bấm gì
        g8 = RuleGame()
        nav8 = RuleNav(g8)
        nav8.order_rules = stepexec.compile_rules(store.norm_rules(EF_RULES))
        jf = jobflow.JobFlow.__new__(jobflow.JobFlow)
        jf.nav, jf.abort, jf.steps = nav8, None, {"after": TITLE, "nav": TITLE, "otp": TITLE, "finish": TITLE}
        jf._say = lambda *a, **k: None
        phases = [jf._phase(p, {})[0] for p in ("nav", "otp", "after", "finish")]
        ok(phases == [False] * 4 and g8.taps == [] and nav8.rules is None,
           "kịch bản nhận đơn: các giai đoạn trên tài khoản của khách (vào gói, OTP, sau khi mua, đăng xuất) KHÔNG áp luật — tool chỉ làm đúng bước "
           "đã soạn", (phases, g8.taps))
        # (9) kiểm game trước khi nhận đơn: áp luật (lần mở game đầu mỗi vòng — nơi hộp cập nhật hay hiện); xong thì tắt lại
        g9 = RuleGame()
        nav9 = RuleNav(g9)
        nav9.order_rules = nav8.order_rules
        pool_rules = [{"when": "login_success", "value": "Shop"}, {"when": "logged_out", "value": "Tap to Start"}]
        st9 = jobflow.session_probe(nav9, {"login": TITLE}, pool_rules, 0.2)
        ok(g9.taps == ["update", "capnhat", "mo"] and g9.screen == "title" and nav9.rules is None and st9 == "out",
           "kiểm game trước khi nhận đơn: game đòi cập nhật → luật làm trọn chuỗi cập nhật (chưa có đơn, chưa đụng tài khoản của ai); xong thì tắt "
           "luật lại", (g9.taps, nav9.rules))
        # (10) đoạn mở game của «Đăng nhập»: luật bật (stepexec.rules_on), TẮT ngay ở bước gõ tài khoản (JobFlow tắt trong before_step)
        g10 = RuleGame()
        nav10 = RuleNav(g10)
        nav10.order_rules = nav8.order_rules
        two = TITLE + [{"type": "wait_text", "text": "Update Available", "timeout": 0.2}]

        def gate10(i, st):
            if i == 1:
                nav10.rules = None                       # như JobFlow: tới bước gõ tài khoản → tắt luật
                g10.screen = "update"                     # hộp cập nhật hiện lại đúng lúc này
        with stepexec.rules_on(nav10):
            on_rules = nav10.rules is nav10.order_rules
            ok10, _, idx10, _ = stepexec.run_steps(nav10, two + [{"type": "wait_text", "text": "Tap to Start", "timeout": 0.2}], {}, on_step=gate10)
        jsrc = open(os.path.join(APP, "jobflow.py"), encoding="utf-8").read()
        ok(on_rules and g10.taps == ["update", "capnhat", "mo"] and ok10 is False and idx10 == 2 and nav10.rules is None
           and "with stepexec.rules_on(self.nav, guard=" in jsrc and "with stepexec.rules_on(nav, guard=guard) if allow_rules" in jsrc,
           "«Đăng nhập» của đơn: đoạn mở game áp luật; từ bước gõ tài khoản trở đi tắt (hộp cập nhật hiện lại lúc đó → không bấm, bước hỏng như cũ); "
           "ra khỏi giai đoạn thì trả về «không luật»", (g10.taps, ok10, idx10))
        # (9b) kiểm game mà màn hình đang ở tài khoản ĐÃ đăng nhập (luật «đăng nhập thành công» của pool khớp) → luật không bấm gì;
        #      máy mang trạng thái chờ kiểm tra → luật tắt hẳn
        g9b = RuleGame(screen="menu_update")
        nav9b = RuleNav(g9b)
        nav9b.order_rules = nav8.order_rules
        st9b = jobflow.session_probe(nav9b, {"login": TITLE}, pool_rules, 0.2)
        g9c = RuleGame()
        nav9c = RuleNav(g9c)
        nav9c.order_rules = nav8.order_rules
        st9c = jobflow.session_probe(nav9c, {"login": TITLE}, pool_rules, 0.2, allow_rules=False)
        g9d = RuleGame()
        nav9d = RuleNav(g9d)
        nav9d.order_rules = nav8.order_rules
        st9d = jobflow.session_probe(nav9d, {"login": TITLE}, pool_rules, 0.2)
        ok(g9b.taps == [] and st9b == "in" and g9c.taps == [] and st9c == "unknown" and g9d.taps == ["update", "capnhat", "mo"] and st9d == "out"
           and getattr(nav9b, "rules_guard", None) is None and nav9b.rules is None,
           "kiểm game trước khi nhận đơn: màn hình đang ở tài khoản ĐÃ đăng nhập (sau đơn / đăng xuất hỏng) → luật KHÔNG bấm gì dù có hộp cập nhật; "
           "máy mang trạng thái chờ kiểm tra → luật tắt hẳn; màn hình chưa đăng nhập → luật làm trọn chuỗi cập nhật rồi nhận ra «chưa đăng nhập»",
           (g9b.taps, st9b, g9c.taps, st9c, g9d.taps, st9d))
        # (9e) rào chắn ở MỌI cú bấm: trong lúc chờ nút cuối, game vào một tài khoản → thôi chờ, KHÔNG bấm tiếp; rào chắn đọc đủ chữ (read_text);
        #      pool không có luật «đăng nhập thành công» → không cho bấm
        guard = jobflow.login_guard(pool_rules)
        g9f = RuleGame(screen="store", done="done_shop")
        nav9f = RuleNav(g9f)
        nav9f.order_rules = stepexec.compile_rules([{"text": "Có gì mới", "tap": "Cập nhật", "then": "Mở", "then_max": 30}])
        with stepexec.rules_on(nav9f, guard=guard):
            f9 = stepexec.apply_rules(nav9f)
        g9g = RuleGame()
        nav9g = RuleNav(g9g, extra_read="Shop")
        nav9g.order_rules = nav8.order_rules
        with stepexec.rules_on(nav9g, guard=guard):
            f9g = stepexec.apply_rules(nav9g)
        g9h = RuleGame()
        nav9h = RuleNav(g9h)
        nav9h.order_rules = nav8.order_rules
        st9h = jobflow.session_probe(nav9h, {"login": TITLE}, [{"when": "logged_out", "value": "Tap to Start"}, {"when": "login_success", "value": "|"}], 0.2)
        ok(f9[0] is True and "thôi chờ: màn hình đã vào một tài khoản" in f9[1] and g9f.taps == ["capnhat"]
           and f9g == (False, "") and g9g.taps == [] and g9h.taps == [] and st9h == "unknown",
           "rào chắn kiểm ở MỌI cú bấm: đang chờ nút cuối mà game vào một tài khoản → thôi, không bấm tiếp; rào chắn đọc đủ chữ như bộ nhận diện "
           "«đăng nhập thành công» (chữ chỉ tesseract thấy cũng chặn); pool không có luật đó → luật không bấm", (f9, g9f.taps, f9g, g9h.taps))
        # (9f) _ensure_logged_out chuyển «không luật» xuống CẢ HAI lần kiểm game
        seen_allow = []
        real_probe = jobflow.session_probe
        try:
            jobflow.session_probe = lambda nav, steps, rules, wait, abort=None, allow_rules=True: (seen_allow.append(allow_rules), "unknown")[1]
            Runner(lambda n: None)._ensure_logged_out(RuleNav(RuleGame()), {"login": [], "finish": []}, {"rules": []}, 0.1,
                                                      lambda *a, **k: None, allow_rules=False)
        finally:
            jobflow.session_probe = real_probe
        rsrc = open(os.path.join(APP, "runner.py"), encoding="utf-8").read()
        ok(seen_allow == [False, False] and 'jst.get("phase") in ("claimed", "purchasing")' in rsrc and "allow_rules=not unsure" in rsrc,
           "kiểm game: máy đang giữ HOẶC sổ đơn còn dở (tool bị tắt giữa lúc đăng nhập / mua) → cả hai lần kiểm game đều không bật luật", seen_allow)
        # (9c) rules_on trả lại như cũ kể cả khi có lỗi giữa chừng (vd StaleSession / NotAtLogin từ before_step)
        nav9e = RuleNav(RuleGame())
        nav9e.order_rules, nav9e.rules_guard = nav8.order_rules, None
        try:
            with stepexec.rules_on(nav9e, guard=lambda txt: True):
                inside = (nav9e.rules is nav9e.order_rules, nav9e.rules_guard is not None)
                raise jobflow.StaleSession()
        except jobflow.StaleSession:
            pass
        jsrc9 = open(os.path.join(APP, "jobflow.py"), encoding="utf-8").read()
        bs = jsrc9[jsrc9.index("        def before_step(i, st):"):]
        ok(inside == (True, True) and nav9e.rules is None and nav9e.rules_guard is None
           and bs.index("raise NotAtLogin()") < bs.index("self.nav.rules = None") < bs.index("with stepexec.rules_on(self.nav, guard=")
           and "allow_rules=not unsure" in open(os.path.join(APP, "runner.py"), encoding="utf-8").read(),
           "đoạn an toàn: ra khỏi (kể cả vì lỗi) thì luật + rào chắn trả như cũ; «Đăng nhập» của đơn tắt luật NGAY SAU khi xác nhận màn hình chưa "
           "đăng nhập, TRƯỚC bước gõ tài khoản; «Chạy lại» máy đang giữ không bật luật", inside)
        # (11) bước có thể đã chạy (bấm / gõ dở) → KHÔNG làm lại dù luật khớp
        g11 = RuleGame()
        nav11 = RuleNav(g11, store.norm_rules(EF_RULES))
        r11 = stepexec.retry_with_rules(nav11, TITLE[0], {}, None, False, "board không phản hồi", True)
        ok(r11 == (False, "board không phản hồi", True, False) and g11.taps == [],
           "bước có thể đã chạy (bấm / gõ dở) → không làm luật, không làm lại (tránh bấm đôi / gõ đôi mật khẩu)", (r11, g11.taps))
    finally:
        stepexec.LOOK_SETTLE = real_settle


def find_wait_tests():
    print("== Bước «bấm chữ»: chỉ lấy vị trí khi chữ đã ĐỨNG YÊN (màn hình đang trượt vào) ==")
    real_settle, real_sleep = stepexec.LOOK_SETTLE, stepexec._sleep
    stepexec.LOOK_SETTLE, stepexec._sleep = 0, (lambda sec, abort=None: None)

    class Seq:
        """Mỗi lần chụp trả vị trí kế tiếp của chữ (None = chưa thấy); hết danh sách thì giữ vị trí cuối."""
        def __init__(self, seq):
            self.seq, self.n = list(seq), 0
            self.e = self

        def screenshot(self):
            self.n += 1
            return self.seq[min(self.n, len(self.seq)) - 1]

        def find_text(self, needle, img):
            return img
    try:
        s = Seq([(480, 353), (443, 431), (385, 432), (385, 432)])          # đo thật (Windows): màn «Data Transfer» đang trượt vào
        ok(stepexec._find_wait(s, ["KONAMI ID"], 8) == (385, 432) and s.n == 4,
           "chữ còn trượt ở lần nhìn đầu → nhìn lại tới khi hai lần liền nhau cùng chỗ (không lấy vị trí giữa chừng)", (s.n,))
        s2 = Seq([(385, 432)])
        ok(stepexec._find_wait(s2, ["KONAMI ID"], 0) == (385, 432) and s2.n == 2,
           "không ghi thời gian chờ: vẫn nhìn 2 lần để chắc chữ đứng yên, rồi bấm", s2.n)
        s3 = Seq([None])
        ok(stepexec._find_wait(s3, ["KONAMI ID"], 0) is None and s3.n == 1, "không thấy chữ, không chờ → trả None ngay (như trước)", s3.n)
        s4 = Seq([(100 + 50 * i, 300) for i in range(200)])
        t0 = time.time()
        ok(stepexec._find_wait(s4, ["x"], 0) == stepexec.MOVING and s4.n == 1 + stepexec.FIND_EXTRA and time.time() - t0 < 5,
           "chữ trôi mãi không đứng yên → thôi sau FIND_EXTRA lần nhìn thêm, báo «chưa đứng yên» (không bấm vào chữ đang chạy)", s4.n)
        ok("chưa đứng yên" in stepexec._not_still("Shop") and "không thấy" not in stepexec._not_still("Shop"),
           "lý do báo ra phân biệt «chưa đứng yên» với «không thấy chữ»")

        # Nhanh: lần nhìn lại / lần kiểm lúc con trỏ tới nơi chỉ so vùng ảnh quanh chữ — y hệt thì KHÔNG đọc chữ lại
        class Img:
            def __init__(self, frames):
                self.frames, self.n, self.reads = frames, 0, 0
                self.e = self

            def screenshot(self):
                self.n += 1
                return self.frames[min(self.n, len(self.frames)) - 1]

            def find_text(self, needle, img):
                self.reads += 1
                return (100, 100) if img[100, 100, 0] > 0 else None
        a = np.zeros((300, 300, 3), np.uint8); a[80:120, 60:140] = 255
        im = Img([a, a.copy()])
        pos = stepexec._find_wait(im, ["Shop"], 0)
        chk = stepexec._still_there(im, ["Shop"], pos)
        r0 = im.reads
        ok(pos == (100, 100) and r0 == 1 and chk(a.copy()) and im.reads == r0,
           "màn hình đứng yên: đọc chữ MỘT lần; lần nhìn lại và lần kiểm trước khi bấm chỉ so vùng ảnh (nhanh)", (pos, r0, im.reads))
        b = a.copy(); b[80:120, 60:140] = 0
        ok(not chk(b) and im.reads > r0, "vùng quanh chữ đã đổi → đọc chữ lại để kiểm (chữ mất thì không bấm)", im.reads)

        # Bước «nếu thấy chữ … thì bấm»: nút cũng phải đứng yên mới bấm; bấm rồi mà hộp thoại không đóng → lưu bằng chứng của ĐÚNG cú bấm đó
        class Dlg:
            def __init__(self, btns, closes=True):
                self.btns, self.closes, self.n, self.open = list(btns), closes, 0, True
                self.taps, self.kept, self.trace, self._seen = [], [], [], {}
                self.e, self.h = self, self

            def screenshot(self):
                self.n += 1
                return {"open": self.open, "btn": self.btns[min(self.n, len(self.btns)) - 1]}

            def read_text(self, img=None, **kw):
                return '"konami.net" để đăng nhập Tiếp tục' if img["open"] else "Data Transfer"

            def find_text(self, needle, img=None, **kw):
                return img["btn"] if img["open"] and "tiep" in norm_text(needle) else None

            def tap_at(self, x, y, click=True, verify=None, **kw):
                self.trace = ["tap %d" % (len(self.taps) + 1)]
                self._seen = {"img": len(self.taps) + 1}
                self.taps.append((x, y))
                return True

            def send(self, cmd, wait=0.5):
                if cmd == "click" and self.closes:
                    self.open = False
                return "OK click"

            def _keep_miss(self, x, y):
                self.kept.append((x, y, self.miss, list(self.trace), dict(self._seen)))
        step = {"type": "tap_if", "text": '"konami.net" để đăng nhập', "tap": "Tiếp tục", "timeout": 5}
        d = Dlg([(500, 353), (385, 432)])
        okk, why, acted = stepexec._exec_step(d, step, {})
        ok(okk and d.taps == [(385, 432)], "hộp thoại còn trượt vào ở lần nhìn đầu → chỉ bấm khi nút đã đứng yên, đúng chỗ cuối", (okk, why, d.taps))
        d2 = Dlg([(791, 238)], closes=False)
        okk2, why2, _ = stepexec._exec_step(d2, step, {})
        ok(not okk2 and "không đóng" in why2 and len(d2.taps) == stepexec.IF_REPEAT and len(d2.kept) == stepexec.IF_REPEAT
           and d2.kept[0][:2] == (791, 238) and d2.kept[0][3] == ["tap 1"] and d2.kept[1][3] == ["tap 2"] and d2.kept[0][4].get("img") == 1 and "after-screen" in d2.kept[0][4]
           and "board báo đã bấm" in d2.kept[0][2] and d2.trace == ["tap %d" % len(d2.taps)],
           "bấm rồi mà hộp thoại không đóng → mỗi cú bấm không ăn được lưu nhật ký + ảnh của CHÍNH nó (kèm ảnh lúc thấy lại); xong trả nav về như cũ",
           (why2, d2.taps, [(k[0], k[1], k[3], sorted(k[4])) for k in d2.kept], d2.trace))

        class Stubborn(Dlg):                                # iOS bỏ qua 3 cú bấm đầu (đo thật: hộp «konami.net»), cú thứ 4 mới ăn
            def send(self, cmd, wait=0.5):
                if cmd == "click" and len(self.taps) >= 4:
                    self.open = False
                return "OK click"
        d3 = Stubborn([(791, 238)])
        okk3, why3, _ = stepexec._exec_step(d3, dict(step, repeat=8), {})
        ok(okk3 and len(d3.taps) == 4, "bước có `repeat`: bấm lại liên tục tới khi hộp thoại đóng (ở đây cú thứ 4)", (okk3, why3, len(d3.taps)))
        d4 = Dlg([(791, 238)], closes=False)
        okk4, why4, _ = stepexec._exec_step(d4, dict(step, repeat=99), {})
        ok(not okk4 and len(d4.taps) == stepexec.IF_REPEAT_MAX, "`repeat` có trần (IF_REPEAT_MAX) — không bấm mãi", len(d4.taps))
        d5 = Dlg([(791, 238)], closes=False)
        d5.buying = True
        okk5, _, _ = stepexec._exec_step(d5, dict(step, repeat=8), {})
        ok(not okk5 and len(d5.taps) == stepexec.IF_REPEAT, "đang MUA: `repeat` không có hiệu lực — bấm tối đa như cũ (tránh mua hai lần)", len(d5.taps))

        import cv2
        def price(t):
            im = np.full((200, 300, 3), 255, np.uint8)
            cv2.putText(im, t, (60, 110), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
            return im
        ok(stepexec._patch_same(price("1.000"), price("1.000"), (120, 100)) and not stepexec._patch_same(price("1.000"), price("1.300"), (120, 100))
           and not stepexec._patch_same(price("Mua 100"), price("Mua 900"), (120, 100)),
           "so vùng ảnh bắt được việc đổi MỘT chữ số («1.000» → «1.300», «100» → «900») — không coi là «y như cũ»")
        im2 = Img([a, a.copy()])
        im2.buying = True
        pos2 = stepexec._find_wait(im2, ["Shop"], 0)
        ok(pos2 == (100, 100) and im2.reads == 2 and not stepexec._still_there(im2, ["Shop"], pos2)(b),
           "đang MUA: không dùng đường tắt so ảnh — luôn đọc chữ lại", im2.reads)
    finally:
        stepexec.LOOK_SETTLE, stepexec._sleep = real_settle, real_sleep


class GameCenterGame(RuleGame):
    """Game mở lên ở màn đang tải; hộp «Chào mừng đến Game Center» hiện sau `show_at` giây (lúc sớm lúc muộn, có khi không hiện) và CHE màn
    tiêu đề cho tới khi bấm «Hủy». Mỗi dòng chữ là một dòng riêng như máy thật (đo thật 2026-12-19, iPhone 8 giao diện tiếng Việt)."""
    SCREENS = dict(RuleGame.SCREENS, loading=["eFootball"],
                   gc=["Hủy", "Chào mừng đến", "Game Center", "Game Center cho phép bạn chơi với bạn bè, theo dõi thành tích", "ID Apple", "Email hoặc điện thoại"])
    FLOW = {**RuleGame.FLOW, ("gc", "huy"): "title"}

    def __init__(self, show_at=None, title_at=0.0):
        super().__init__("loading")
        self.t0, self.show_at, self.title_at, self.shown = time.time(), show_at, title_at, False

    def lines(self):
        t = time.time() - self.t0
        if self.show_at is not None and not self.shown and t >= self.show_at:
            self.shown, self.screen = True, "gc"
        elif self.screen == "loading" and t >= self.title_at and (self.show_at is None or self.shown):
            self.screen = "title"
        return self.SCREENS[self.screen]


def gamecenter_tests():
    print("\n== 36. Hộp Game Center hiện NGẪU NHIÊN lúc mở game — kịch bản mặc định đi kèm bản cài (app/defaults/groups.json) ==")
    with open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8") as f:
        sc = json.load(f)[0]["scripts"][0]
    login, rules = sc["orders"]["steps"]["login"], sc["rules"]
    i = next(k for k, st in enumerate(login) if st.get("type") == "tap_if")
    clear, title = login[i], dict(login[i + 1], timeout=3)
    ok(clear.get("until") == title.get("text") == "Konami Digital Entertainment" and title.get("type") == "wait_text"
       and float(clear.get("timeout") or 0) >= 30 and any("Welcome to" in c["text"] and "Cancel" in c["tap"] for c in clear["cases"]),
       "bước dọn hộp thoại sau khi mở game chờ TỚI KHI thấy màn tiêu đề (không phải vài giây cố định — trước đây 5 giây: hộp hiện muộn là hỏng đơn)", clear)
    ok(any(r["text"] == "Game Center" and "Cancel" in r["tap"] for r in rules), "có luật luôn bật: thấy «Game Center» → bấm «Hủy|Cancel»", rules)
    for show_at, label in ((2.0, "hộp hiện MUỘN (2 giây sau khi mở game)"), (0.0, "hộp hiện ngay"), (None, "KHÔNG có hộp")):
        g = GameCenterGame(show_at, title_at=1.0)
        res = stepexec.run_steps(RuleNav(g), [clear, title], {}, None)
        ok(res[0] and g.screen == "title" and g.taps == (["huy"] if show_at is not None else []),
           "%s → tới màn tiêu đề%s" % (label, ", đã bấm «Hủy» đúng một lần" if show_at is not None else ", không bấm gì"), (res[:3], g.screen, g.taps))
    # hộp hiện SAU khi bước dọn đã xong (màn tiêu đề đã hiện ổn định) → bước kế tiếp không thấy chữ của nó → luật luôn bật đóng hộp rồi làm lại bước
    g = GameCenterGame(None)
    nav = RuleNav(g, rules=rules)
    first = stepexec.run_steps(nav, [clear], {}, None)
    g.screen = "gc"
    res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Tap to Start", "timeout": 1}], {}, None)
    ok(first[0] and res[0] and g.taps == ["huy"] and any("Game Center" in n for n in nav.notes),
       "hộp hiện sau khi bước dọn đã xong → luật luôn bật bấm «Hủy», bước đang chờ làm lại được", (first[:3], res[:3], g.taps, nav.notes))
    nav2 = RuleNav(GameCenterGame(None), rules=rules)
    nav2.g.screen = "title"
    res = stepexec.run_steps(nav2, [{"type": "wait_text", "text": "Chữ không có", "timeout": 0.5}], {}, None)
    ok(not res[0] and nav2.g.taps == [], "màn hình không có hộp Game Center → luật không bấm gì", (res[:3], nav2.g.taps))

    print("\n== 36b. «Hỏi AI sớm» (ai_after): mở game gặp thứ LẠ che màn hình → nhờ AI ngay trong lúc chờ, không đợi bước hết giờ ==")
    ok(float(clear.get("ai_after") or 0) > 0 and "hỏi AI" in stepexec.describe(clear),
       "kịch bản mặc định: bước dọn hộp thoại sau khi mở game có «chờ quá … giây thì hỏi AI»", (clear.get("ai_after"), stepexec.describe(clear)))

    class StrangeGame(RuleGame):
        SCREENS = dict(RuleGame.SCREENS, strange=["Sự kiện đặc biệt", "Nhận thưởng ngay", "X"])

    def with_ai(game, answer):
        nav, asked = RuleNav(game), []

        def helper(step, why, targets):
            asked.append((time.time(), why, list(targets)))
            return answer(game)
        nav.step_helper = helper
        return nav, asked

    def closes(game):
        game.screen = "title"
        return "cleared", "đã bấm «X» theo AI"
    watch = dict(clear, timeout=8, ai_after=1)
    g, t0 = StrangeGame("strange"), time.time()
    nav, asked = with_ai(g, closes)
    res = stepexec.run_steps(nav, [watch], {}, None)
    ok(res[0] and g.screen == "title" and len(asked) == 1 and asked[0][0] - t0 >= 1.0 and asked[0][2] == [] and res[3] is True,
       "hộp thoại lạ che màn tiêu đề → chờ quá ai_after thì hỏi AI MỘT lần (AI không được bấm thay nút nào của bước), AI đóng hộp → bước xong",
       (res, len(asked), [round(a[0] - t0, 1) for a in asked]))
    nav, asked = with_ai(StrangeGame("title"), closes)
    res = stepexec.run_steps(nav, [dict(clear, timeout=8, ai_after=30)], {}, None)
    ok(res[0] and asked == [], "màn tiêu đề hiện trước hạn ai_after → không hỏi AI (không tốn tiền)", (res[:3], len(asked)))
    g = GameCenterGame(0.0, title_at=0.5)
    nav, asked = with_ai(g, closes)
    res = stepexec.run_steps(nav, [dict(clear, timeout=8, ai_after=30)], {}, None)
    ok(res[0] and asked == [] and g.taps == ["huy"], "hộp thoại ĐÃ KHAI trong bước (Game Center) → bước tự bấm, không hỏi AI", (res[:3], len(asked), g.taps))
    nav = RuleNav(StrangeGame("strange"))
    res = stepexec.run_steps(nav, [dict(clear, timeout=2, ai_after=0.5)], {}, None)
    ok(res[0] and nav.g.taps == [], "máy chưa cấu hình AI (không có step_helper) → bước chạy như cũ", res[:3])
    nav, asked = with_ai(StrangeGame("strange"), closes)
    nav.buying = True
    res = stepexec.run_steps(nav, [dict(clear, timeout=2, ai_after=0.5)], {}, None)
    ok(asked == [], "đang ở giai đoạn MUA → không bao giờ hỏi AI", len(asked))
    nav, asked = with_ai(StrangeGame("strange"), lambda game: (None, "không nhận ra màn hình"))
    real_gap = stepexec.AI_WATCH_GAP
    try:
        stepexec.AI_WATCH_GAP = 0.3
        res = stepexec.run_steps(nav, [dict(clear, timeout=3, ai_after=0.5)], {}, None)
    finally:
        stepexec.AI_WATCH_GAP = real_gap
    ok(len(asked) == stepexec.AI_WATCH_MAX == 2, "AI không xử lý được → hỏi tối đa AI_WATCH_MAX lần rồi thôi (không hỏi mãi)", len(asked))
    nav, asked = with_ai(StrangeGame("strange"), lambda game: ("unsure", "cú bấm không rõ đã tới máy chưa"))
    res = stepexec.run_steps(nav, [dict(clear, timeout=5, ai_after=0.5)], {}, None)
    ok(not res[0] and res[3] is True and len(asked) == 1, "cú bấm theo AI không rõ đã tới máy chưa → bước DỪNG, tính là đã đụng vào máy (không chờ / bấm tiếp)", (res, len(asked)))
    g = StrangeGame("strange")
    nav, asked = with_ai(g, closes)
    res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Tap to Start", "timeout": 6, "ai_after": 1}], {}, None)
    ok(res[0] and len(asked) == 1 and "hỏi AI" in stepexec.describe({"type": "wait_text", "text": "x", "ai_after": 20}),
       "bước «chờ thấy chữ» cũng có «hỏi AI sớm»", (res[:3], len(asked)))
    try:
        stepexec.exec_step(RuleNav(StrangeGame("title")), {"type": "wait_text", "text": "Tap to Start", "ai_after": "abc"}, {}, None)
        ok(False, "ai_after sai dạng phải bị từ chối")
    except stepexec.ConfigError as e:
        ok("số giây" in str(e), "ai_after không phải số → báo lỗi cấu hình rõ ràng", str(e))
    # hộp thoại ĐÃ BIẾT (có luật luôn bật) hiện lúc bước đang chờ: luật bấm TRƯỚC, không hỏi AI (không tốn tiền)
    g = GameCenterGame(0.0, title_at=0.0)
    nav = RuleNav(g, rules=rules)
    asked = []
    nav.step_helper = lambda step, why, targets: (asked.append(why), closes(g))[1]
    res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Tap to Start", "timeout": 6, "ai_after": 1}], {}, None)
    ok(res[0] and asked == [] and g.taps == ["huy"] and any("Game Center" in n for n in nav.notes),
       "tới hạn «hỏi AI sớm» mà màn hình là hộp thoại ĐÃ CÓ LUẬT → luật bấm, AI không bị hỏi", (res[:3], len(asked), g.taps, nav.notes))
    # máy CHƯA cấu hình AI: tới hạn thì luật luôn bật VẪN chạy ngay trong lúc chờ (không đợi bước hết giờ)
    g = GameCenterGame(0.0, title_at=0.0)
    nav, t0 = RuleNav(g, rules=rules), time.time()
    res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Tap to Start", "timeout": 30, "ai_after": 1}], {}, None)
    ok(res[0] and g.taps == ["huy"] and time.time() - t0 < 12,
       "máy không có AI: hộp thoại có luật vẫn được luật đóng ngay khi tới hạn «ai_after» (trước bản sửa: đợi hết 30 giây của bước)",
       (res[:3], g.taps, round(time.time() - t0, 1)))
    # ngân sách hỏi AI của MỘT bước tính chung «hỏi sớm» + «cứu bước hỏng»: không quá AI_STEP_TRIES lần
    real_gap, real_grace = stepexec.AI_WATCH_GAP, stepexec.AI_WATCH_GRACE
    try:
        stepexec.AI_WATCH_GAP, stepexec.AI_WATCH_GRACE = 0.3, 0.5
        nav, asked = with_ai(StrangeGame("strange"), lambda game: (None, "không nhận ra màn hình"))
        res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Chữ không có", "timeout": 2, "ai_after": 0.5}], {}, None)
        ok(not res[0] and len(asked) == stepexec.AI_STEP_TRIES == 2,
           "bước hỏi AI sớm đủ số lần rồi mới hỏng → bộ cứu bước hỏng KHÔNG hỏi thêm (cả bước tối đa AI_STEP_TRIES lần hỏi)", len(asked))
        nav, asked = with_ai(StrangeGame("strange"), lambda game: ("cleared", "AI: màn hình đang tải — đã chờ thêm"))
        res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Chữ không có", "timeout": 1.5, "ai_after": 0.5}], {}, None)
        ok(not res[0] and len(asked) == 2, "AI bảo «đang tải» mãi mà chữ không hiện → vẫn chỉ hỏi tối đa 2 lần cho cả bước (kể cả lần bước được làm lại)", len(asked))
    finally:
        stepexec.AI_WATCH_GAP, stepexec.AI_WATCH_GRACE = real_gap, real_grace
    nav, asked = with_ai(StrangeGame("strange"), lambda game: (None, "không nhận ra màn hình"))
    res = stepexec.run_steps(nav, [{"type": "wait_text", "text": "Chữ không có", "timeout": 1.5, "ai_after": 0.5}], {}, None)
    ok(not res[0] and len(asked) == 2, "hỏi sớm 1 lần (chưa tới lượt hỏi kế) rồi bước hỏng → bộ cứu bước hỏi thêm đúng 1 lần nữa", len(asked))
    # bộ cứu bước hỏng cho làm lại bước; trong lần làm lại «hỏi AI sớm» ra cú bấm KHÔNG RÕ đã tới máy chưa → dừng hẳn: không hỏi / bấm thêm
    answers = [("cleared", "đã bấm «X» theo AI"), ("unsure", "cú bấm không rõ đã tới máy chưa"), ("cleared", "KHÔNG được gọi tới đây")]
    calls = []
    nav = RuleNav(StrangeGame("strange"))
    nav.step_helper = lambda step, why, targets: (calls.append(why), answers[len(calls) - 1])[1]
    st36 = {"type": "wait_text", "text": "Chữ không có", "timeout": 1.5, "ai_after": 0.2}
    res = stepexec.ai_rescue(nav, st36, {}, None, "chờ không thấy chữ", False)
    ok(len(calls) == 2 and res[0] is False and res[2] is True,
       "AI đóng hộp → bước làm lại → lần hỏi sớm kế ra cú bấm không rõ → DỪNG (trước bản sửa: bộ cứu bước hỏi AI lần ba, có thể bấm tiếp)", (len(calls), res))
    ok(getattr(nav, "_ai_watch", 1) is None, "xong một bước thì sổ «đã hỏi AI mấy lần» được xoá (nơi gọi không tự xoá — Setup / Con trỏ — cũng không mang sang bước sau)",
       getattr(nav, "_ai_watch", 1))


def wait_tests(shop, rig):
    """41. «CHỜ KHÁCH» (web nạp bản mới — FARM-TOOL.md §4.1): tạm dừng thay cho tự đăng nhập lại / báo thất bại, lần chạy (`run`), stale_run,
    login_refused. `rig(game, **kw)` tạo một máy giả + bộ chạy thật (như run_all)."""
    print("\n== 41. «Chờ khách»: tạm dừng (otp_timeout / otp_limit / bad_login), khách cho chạy lại (run + 1), stale_run, login_refused ==")
    shop.features = fake_shop.FEATURES
    OTPW = {"enabled": True, "timeout": 30, "max_requests": 3, "hint": ""}
    REFUSED = {"when": "login_refused", "value": "data transfer limit|Data transfer failed", "note": "hết lượt chuyển dữ liệu"}
    shop.add_game("game-wait", "Game chờ khách", RULES + [REFUSED], OTPW, packages=[COIN])
    # kịch bản kiểu eFootball (đổi tài khoản bằng Data Transfer): «Kết thúc đơn» chạy được từ mọi màn hình → máy nhả đơn rồi nhận đơn khác
    swap = {"login": [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Data Transfer", "timeout": 3},
                      {"type": "tap_text", "text": "Data Transfer"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3}] + BASE_STEPS["login"][2:],
            "finish": [{"type": "tap_text", "text": "Đóng", "optional": True}, {"type": "home"}]}
    one = [{"code": "coin_1050", "qty": 1}]
    ends = ("done", "failed", "review")
    CODES = ("414141", "424242", "434343")
    secrets41 = ["PassW#4", "SaiMatKhau41", "MoiMatKhau#41", "000001", "000002", "000003"] + list(CODES)

    def acc41():
        a = accounts()
        a["otp@test.vn"].update(otp=CODES[0], otp_codes=list(CODES))         # game gửi mã MỚI mỗi lần đăng nhập
        a["w@test.vn"] = {"password": "PassW#4", "otp": None, "owned": set()}
        return a

    def wrig(game, **kw):
        r = rig(game, pool="game-wait", local_steps=swap, **kw)
        r.runner.MAX_FAULTS = 1                       # nếu tool coi tình huống nào ở đây là lỗi máy thì máy dừng ngay
        return r

    def customer41(h, plan):
        """Khách theo kịch bản: plan[(lần chạy, lần xin)] = mã sẽ nhập | None (không nhập → dời đồng hồ web nạp qua hạn 30 giây) | "moved" (job
        bỗng sang lần chạy khác giữa lúc máy chờ mã — như web đã nhận tạm dừng mà tool mất phản hồi rồi khách bấm «Đăng nhập lại»)."""
        def run():
            seen, end = set(), time.time() + 120
            while time.time() < end:
                j = shop.job(h)
                if j["status"] in ("done", "failed", "review", "manual", "paused"):
                    return
                key = (j.get("run") or 1, j["otp"]["seq"])
                if j["status"] == "need_otp" and j["otp"]["state"] == "waiting" and key not in seen and key in plan:
                    seen.add(key)
                    if plan[key] is None:
                        shop.shift += 31
                    elif plan[key] == "moved":
                        shop.simulate_run_moved(h)
                    else:
                        shop.submit_otp(h, plan[key])
                time.sleep(0.1)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def journal_rows(r):
        try:
            return [json.loads(x) for x in open(os.path.join(r.jdir, "api_journal.jsonl"), encoding="utf-8") if x.strip()]
        except OSError:
            return []

    def calls(h, **match):
        jid = shop.job_id(h)
        return [c for c in list(shop.job_calls) if c["job"] == jid and all(c.get(k) == v for k, v in match.items())]

    def free(r, t=10):
        return wait_until(lambda: r.status().get("status") == "Chờ đơn" and r.running(), t)

    # (a) khách KHÔNG nhập mã kịp hạn của web → tạm dừng «otp_timeout» (KHÔNG tự đăng nhập lại), máy nhả đơn → khách bấm «Đăng nhập lại» →
    #     MỘT MÁY KHÁC nhận lại job (lần chạy 2) → khách nhập mã MỚI → hoàn tất
    ga = FakeGame(acc41(), transfer=True)
    ra = wrig(ga)
    ha = shop.create_order("T-041a", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(ha, {(1, 1): None})
    ra.start()
    job = shop.wait_job(ha, ends + ("paused",), 60)
    row = shop.job_row(ha)
    ok(job["status"] == "paused" and row["wait_reason"] == "otp_timeout" and row["run"] == 1 and ga.keylog.count("otp@test.vn") == 1
       and ga.purchases == [] and "đăng nhập lại để lấy mã mới" not in ra.text(),
       "khách không kịp nhập mã → TẠM DỪNG chờ khách «otp_timeout» (không tự đăng nhập lại, không mua gì)",
       (job["status"], row.get("wait_reason"), ga.keylog.count("otp@test.vn"), ra.text()[-300:]))
    ok(free(ra) and (shop.device(ra.name) or {}).get("state") == "free" and ra.status()["counts"] == {"done": 0, "failed": 0, "review": 0},
       "máy làm bước kết thúc đơn rồi về «Chờ đơn» (nhả đơn); bộ đếm kết quả không đổi (tạm dừng không phải kết quả)", (ra.status(), shop.device(ra.name)))
    pr = [x for x in journal_rows(ra) if x.get("ref") == "T-041a"]
    ok(pr and pr[-1].get("paused") == "otp_timeout" and pr[-1].get("fault") is False and pr[-1].get("result") is None,
       "sổ đơn ghi «tạm dừng chờ khách» (không phải lỗi máy, không có kết quả cuối)", pr[-1:] if pr else pr)
    ok(not calls(ha, what="result") and [c["code"] for c in calls(ha, what="pause")] == [200]
       and all(str(c["run"]) == "1" for c in calls(ha)),
       "sau khi web nhận tạm dừng: không gửi kết quả nào; mọi lời báo của lần chạy 1 mang run=1", [(c["what"], c["run"], c["code"]) for c in calls(ha)])
    ok("run" in (shop.last_caps or []) and "ident2" in (shop.last_caps or []), "lời xin đơn báo năng lực «run» (+ «ident2»)", shop.last_caps)
    ra.stop()
    ok(shop.resume_by_customer(ha) is None and shop.job_row(ha)["status"] == "requeued" and shop.job_row(ha)["run"] == 2,
       "(khách bấm «Đăng nhập lại» → job xếp hàng lại, lần chạy 2)", shop.job_row(ha))
    ga2 = FakeGame(acc41(), transfer=True)
    ga2.otp_shown = 1                                # tài khoản khách đã nhận mã lần 1 ở máy trước: lần đăng nhập này game gửi mã 2
    ra2 = wrig(ga2)
    customer41(ha, {(2, 1): CODES[1]})
    ra2.start()
    job = shop.wait_job(ha, ends, 60)
    row = shop.job_row(ha)
    keys = sorted(int(k) for k in row["images"])
    ok(job["status"] == "done" and row["run"] == 2 and job["otp"]["seq"] == 1 and ga2.purchases == [("otp@test.vn", "coin_1050")] and ga.purchases == []
       and "lần 2" in ra2.text(),
       "MÁY KHÁC nhận lại job (lần chạy 2), vòng xin mã đếm lại từ 1, khách nhập mã mới → hoàn tất, mua đúng 1 gói",
       (job["status"], job["message"], row["run"], job["otp"]["seq"], ga2.purchases))
    ok(keys == [1, 31, 32] and [row["images"][str(k)]["kind"] for k in keys] == ["screenshot", "screenshot", "bill"],
       "số thứ tự ảnh đếm lại từ 1 ở lần chạy 2 (web lưu ở khoá 31, 32 — ảnh trang nhập mã của lần 1 vẫn giữ)", (keys, row["images"]))
    ok(all(str(c["run"]) == "2" for c in calls(ha) if c["t"] > max(x["t"] for x in calls(ha, what="pause"))),
       "mọi lời báo của lần chạy 2 mang run=2", [(c["what"], c["run"]) for c in calls(ha)][-8:])
    ok(free(ra2), "(máy thứ hai chờ đơn tiếp)", ra2.status())
    ra2.stop()

    # (b) hết số lần xin mã (3 mã đều sai) → tạm dừng «otp_limit»; lời tạm dừng đầu gặp lỗi tạm của web → gửi lại ĐÚNG lời đó.
    #     Khách «Đăng nhập lại»; phản hồi giao lại job bị MẤT (máy vẫn giữ job lần 2) → tool mở lại nhận đúng job đó, chạy lần 2 (sổ đơn của
    #     lần 1 là «tạm dừng» — không phải ghi chép của lần 2) → hoàn tất
    gb = FakeGame(acc41(), transfer=True)
    rb = wrig(gb)
    hb = shop.create_order("T-041b", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hb, {(1, 1): "000001", (1, 2): "000002", (1, 3): "000003"})
    shop.pause_flaky = 1
    rb.start()
    job = shop.wait_job(hb, ends + ("paused",), 90)
    row = shop.job_row(hb)
    ok(job["status"] == "paused" and row["wait_reason"] == "otp_limit" and row["otp_seq"] == 3 and gb.keylog.count("otp@test.vn") == 1 and gb.purchases == [],
       "3 mã đều sai (hết 3/3 lần xin) → TẠM DỪNG «otp_limit», không đăng nhập lại, không mua gì", (job["status"], row.get("wait_reason"), row.get("otp_seq")))
    ok([c["code"] for c in calls(hb, what="pause")] == [503, 200], "lỗi tạm của web khi tạm dừng → gửi lại đúng lời tạm dừng đó (call_retry)",
       [(c["code"], c["error"]) for c in calls(hb, what="pause")])
    ok(free(rb), "máy nhả đơn, về «Chờ đơn» (không phải lỗi máy)", rb.status())
    rb.stop()
    ok(shop.resume_by_customer(hb) is None, "(khách bấm «Đăng nhập lại»)")
    lost = rb.client.claim(rb.name, "game-wait")         # web đã giao lại job cho máy này nhưng phản hồi không tới bộ chạy
    ok((lost.get("job") or {}).get("run") == 2 and "pause" in (lost.get("features") or []), "(web giao lại job lần chạy 2 — phản hồi «mất»)", lost)
    customer41(hb, {(2, 1): CODES[1]})
    rb.start()
    job = shop.wait_job(hb, ends, 60)
    ok(job["status"] == "done" and shop.job_row(hb)["run"] == 2 and gb.purchases == [("otp@test.vn", "coin_1050")]
       and "lần giao trước chưa tới tool" in rb.text() and "không có ghi chép" not in rb.text(),
       "tool mở lại: máy đang giữ job lần 2 mà sổ đơn chỉ có lần 1 (tạm dừng) → chạy lần 2 từ đầu (KHÔNG chuyển đối soát) → hoàn tất",
       (job["status"], job["message"], gb.purchases, rb.text()[-300:]))
    rb.stop()

    # (c) sai mật khẩu → tạm dừng «bad_login» → khách SỬA mật khẩu → lần chạy 2 đăng nhập bằng mật khẩu MỚI (mật khẩu cũ không gõ lại) → hoàn tất
    gc = FakeGame(acc41(), transfer=True)
    gc.accounts["w@test.vn"]["password"] = "MoiMatKhau#41"
    rc = wrig(gc)
    hc = shop.create_order("T-041c", "w@test.vn", "SaiMatKhau41", one, pool="game-wait")
    rc.start()
    job = shop.wait_job(hc, ends + ("paused",), 30)
    row = shop.job_row(hc)
    ok(job["status"] == "paused" and row["wait_reason"] == "bad_login" and gc.keylog.count("SaiMatKhau41") == 1 and gc.purchases == [],
       "game báo sai email / mật khẩu → TẠM DỪNG «bad_login» (không báo thất bại)", (job["status"], row.get("wait_reason"), job["message"]))
    ok(free(rc), "máy nhả đơn, về «Chờ đơn»", rc.status())
    ok(shop.resume_by_customer(hc) is not None and shop.update_account_and_resume(hc, {"username": "w@test.vn", "password": ""}) is not None,
       "(web: «Đăng nhập lại» không dùng được cho sai mật khẩu; sửa mà không đổi gì → từ chối)")
    mark = len(gc.keylog)
    ok(shop.update_account_and_resume(hc, {"username": "w@test.vn", "password": "MoiMatKhau#41"}) is None, "(khách sửa mật khẩu → xếp hàng lại)")
    job = shop.wait_job(hc, ends, 30)
    after = gc.keylog[mark:]
    ok(job["status"] == "done" and shop.job_row(hc)["run"] == 2 and gc.purchases == [("w@test.vn", "coin_1050")]
       and after.count("MoiMatKhau#41") == 1 and "SaiMatKhau41" not in after,
       "lần chạy 2: đăng nhập bằng mật khẩu MỚI (gõ đúng 1 lần), mật khẩu cũ không được gõ lại → hoàn tất", (job["status"], job["message"], gc.purchases))
    ok(free(rc), "(máy chờ đơn tiếp)", rc.status())

    # (d) game TỪ CHỐI đăng nhập vì lý do khách không tự sửa được → failed + reason «login_refused» → web huỷ + hoàn tiền; KHÔNG phải lỗi máy
    gc.behavior["refuse"] = "login"
    hd = shop.create_order("T-041d", "w@test.vn", "MoiMatKhau#41", one, pool="game-wait")
    job = shop.wait_job(hd, ends, 30)
    time.sleep(0.6)
    row = shop.job_row(hd)
    dr = [x for x in journal_rows(rc) if x.get("ref") == "T-041d"]
    ok(job["status"] == "failed" and row["end_reason"] == "login_refused" and shop.order_status(hd) == "cancelled" and shop.refunded(hd) == 1
       and dr and dr[-1].get("reason") == "login_refused" and dr[-1].get("fault") is False and gc.purchases == [("w@test.vn", "coin_1050")],
       "game báo hết lượt Data Transfer → báo failed + reason «login_refused» → web huỷ đơn + hoàn tiền đúng 1 lần, không lỗi máy",
       (job["status"], row.get("end_reason"), shop.order_status(hd), shop.refunded(hd), dr[-1:] if dr else dr))
    ok(free(rc) and not rc.runner.hold_reason(rc.name), "máy KHÔNG dừng (MAX_FAULTS = 1 mà vẫn chạy)", rc.status())
    # …sau khi nhập mã (game nhận mã rồi mới từ chối chuyển dữ liệu)
    gc.behavior["refuse"] = "otp"
    hd2 = shop.create_order("T-041d2", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hd2, {(1, 1): CODES[0]})
    job = shop.wait_job(hd2, ends, 40)
    ok(job["status"] == "failed" and shop.job_row(hd2)["end_reason"] == "login_refused" and shop.refunded(hd2) == 1 and free(rc),
       "từ chối hiện SAU khi nhập mã → cũng là «login_refused» (trước đây: «không xác định được kết quả», lỗi máy)", (job["status"], job["message"]))
    rc.stop()
    # …web CHƯA có «chờ khách»: luật «login_refused» không được xét — y như trước (không nhận ra màn hình → lỗi máy, đơn về nhân viên)
    shop.features = ()
    try:
        gd = FakeGame(acc41(), transfer=True, refuse="login")
        rd = wrig(gd)
        rd.runner.MAX_FAULTS = 2
        hd3 = shop.create_order("T-041d3", "w@test.vn", "PassW#4", one, pool="game-wait")
        rd.start()
        job = shop.wait_job(hd3, ends, 30)
        time.sleep(0.6)
        d3 = [x for x in journal_rows(rd) if x.get("ref") == "T-041d3"]
        ok(job["status"] == "failed" and "Không xác định được kết quả đăng nhập" in (job["message"] or "") and shop.order_status(hd3) == "pending"
           and shop.refunded(hd3) == 0 and d3 and d3[-1].get("fault") is True and "reason" not in d3[-1],
           "web bản cũ: không xét «login_refused», không gửi reason → như trước (lỗi máy, đơn về nhân viên, không hoàn tiền)",
           (job["status"], job["message"], shop.order_status(hd3), d3[-1:] if d3 else d3))
        ok(calls(hd3) and all(c["run"] is None for c in calls(hd3)) and "run" not in job,
           "web bản cũ: job không có `run`, tool không gửi `run` ở lời báo nào (đúng lời gọi của bản trước)", [(c["what"], c["run"]) for c in calls(hd3)])
        rd.stop()
    finally:
        shop.features = fake_shop.FEATURES

    # (e) job bỗng sang lần chạy khác giữa lúc máy chờ mã (409 «stale_run») → bỏ lần chạy đó NGAY, không gọi gì thêm với run cũ, không lỗi máy;
    #     máy nhận lại job ở lần chạy mới và làm xong
    ge = FakeGame(acc41(), transfer=True)
    re_ = wrig(ge)
    he = shop.create_order("T-041e", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(he, {(1, 1): "moved", (2, 1): CODES[1]})
    re_.start()
    job = shop.wait_job(he, ends, 60)
    ce = calls(he)
    first = next((i for i, c in enumerate(ce) if c["error"] == "stale_run"), None)
    ok(first is not None and all(str(c["run"]) == "2" for c in ce[first + 1:]),
       "sau lần đầu web trả «stale_run»: KHÔNG lời báo nào nữa với run cũ (không kết quả, không ảnh lỗi)", [(c["what"], c["run"], c["code"]) for c in ce])
    er = [x for x in journal_rows(re_) if x.get("ref") == "T-041e"]
    ok(job["status"] == "done" and shop.job_row(he)["run"] == 2 and ge.purchases == [("otp@test.vn", "coin_1050")]
       and any(x.get("stale") is True and x.get("fault") is False for x in er) and free(re_),
       "lần chạy cũ bỏ (sổ đơn: «stale», không lỗi máy), máy nhận lại job lần 2 → hoàn tất", (job["status"], job["message"], er))
    re_.stop()

    # (f) web TỪ CHỐI tạm dừng → làm như trước: khách không kịp → đăng nhập lại lấy mã mới; sai mật khẩu → thất bại (chưa nạp)
    shop.pause_refuse = (409, "stage_not_pausable")
    try:
        gf = FakeGame(acc41(), transfer=True)
        rf = wrig(gf)
        hf = shop.create_order("T-041f", "otp@test.vn", "PassB#2", one, pool="game-wait")
        customer41(hf, {(1, 1): None, (1, 2): CODES[1]})
        rf.start()
        job = shop.wait_job(hf, ends + ("paused",), 60)
        ok(job["status"] == "done" and gf.keylog.count("otp@test.vn") == 2 and "không nhận tạm dừng chờ khách" in rf.text()
           and "đăng nhập lại để lấy mã mới" in rf.text(),
           "web từ chối tạm dừng «otp_timeout» → ghi lý do, đăng nhập lại lấy mã mới như trước → hoàn tất", (job["status"], job["message"], rf.text()[-300:]))
        hf2 = shop.create_order("T-041f2", "w@test.vn", "SaiMatKhau41", one, pool="game-wait")
        job = shop.wait_job(hf2, ends + ("paused",), 30)
        ok(job["status"] == "failed" and "Đăng nhập thất bại" in (job["message"] or "") and free(rf),
           "web từ chối tạm dừng «bad_login» → thất bại (chưa nạp) như trước, máy chạy tiếp", (job["status"], job["message"]))
        rf.stop()
    finally:
        shop.pause_refuse = None

    # (g) KHÔNG BAO GIỜ tạm dừng khi không chắc chưa tới bước mua (chốt của tool, trước cả khi hỏi web)
    class SpyGw:
        def __init__(self):
            self.paused = []

        def pause(self, *a, **k):
            self.paused.append(a)
            return {"ok": True, "status": "paused"}
    spy = SpyGw()

    def flow(job=None, features=fake_shop.FEATURES):
        return jobflow.JobFlow(None, spy, job or {"id": "9", "run": 1}, {"rules": RULES}, BASE_STEPS, device="may-thu", features=features)
    got = []
    for setup in ("reached_nav", "_marked", "risky", "bought", "results"):
        f = flow()
        setattr(f, setup, [1] if setup == "results" else True)
        got.append(f._pause("bad_login", "thử"))
    ok(got == [None] * 5 and spy.paused == [],
       "đã qua đăng nhập / đã ghi sổ «bắt đầu mua» / đã chạm bước mua / đã mua / đã xét gói → KHÔNG tạm dừng, không gọi web", (got, spy.paused))
    no = [flow(features=())._pause("bad_login", "x"), flow(job={"id": "9"})._pause("bad_login", "x")]
    ok(no == [None, None] and spy.paused == [], "web không có tính năng «pause» / job không có lần chạy → không tạm dừng", no)
    yes = flow()._pause("otp_timeout", "thử")
    ok(yes is not None and yes.paused == "otp_timeout" and yes.result is None and spy.paused == [("9", "otp_timeout", 1, "may-thu", "Máy dừng chờ khách: "
                                                                                                    + jobflow.WAIT_LABEL["otp_timeout"])],
       "chưa chạm gì → gửi tạm dừng (đúng job, lý do, lần chạy, máy)", (yes.to_dict() if yes else None, spy.paused))

    # (h) job ĐÃ TỪNG chạm bước mua (sổ đơn của tool) mà web giao lại ở lần chạy mới → KHÔNG chạy lại, đối soát, không chạm vào máy
    gh = FakeGame(acc41(), transfer=True)
    rh = wrig(gh)
    hh = shop.create_order("T-041h", "w@test.vn", "PassW#4", one, pool="game-wait")
    held = rh.client.claim(rh.name, "game-wait")["job"]
    rh.journal.set(rh.name, job=held["id"], ref="T-041h", run=1, phase="claimed", outcome=None, delivered=False)
    rh.journal.mark_purchasing(rh.name)
    rh.journal.set(rh.name, phase="finished", outcome=jobflow.Outcome("review", "x").to_dict(), delivered=True)
    ok(rh.journal.touched_job(held["id"]) and rh.journal.get(rh.name)["phase"] == "finished", "(sổ đơn: «đã chạm bước mua» không bị phase ghi đè)")
    shop.simulate_run_moved(hh)
    rh.start()
    job = shop.wait_job(hh, ends, 20)
    ok(job["status"] == "review" and gh.keylog == [] and gh.purchases == [] and wait_until(lambda: not rh.running(), 8),
       "web giao lại (lần 2) job mà tool ghi đã chạm bước mua → đối soát, không gõ / không mua gì, máy dừng chờ người kiểm",
       (job["status"], job["message"], gh.keylog))

    def retire(h):
        """Bài thử để lại job ở hàng chờ máy (requeued) → đưa về nhân viên ngay, kẻo máy của phần sau nhận nhầm."""
        with shop.lock:
            j = shop._job_of(int(h))
            if j is not None and j["status"] in ("requeued", "sent", "paused"):
                j.update(status="failed", stage="failed", end_reason="admin_staff", requeued_at=None, wait_until=None)

    def alerts_of(r):
        got = []
        r.runner.alert = lambda ev, name, lines, photo=None: got.append((ev, name, " ".join(lines)))
        return got

    # (h2) sổ đơn HỎNG đã cất (<tệp>.corrupt-*) không còn dấu vết gì → vẫn KHÔNG chạy lại, nhưng không được nói «đơn này ĐÃ tới bước mua»:
    #      nói «không loại trừ được», nêu tên tệp; lời đó thành lý do đối soát → máy dừng giữ + báo admin (mỗi lần từ chối, không chỉ lúc sổ hỏng)
    gh2 = FakeGame(acc41(), transfer=True)
    rh2 = wrig(gh2)
    al_h2 = alerts_of(rh2)
    bad_name = "api_state.json.corrupt-20000101-000000-000"
    with open(os.path.join(rh2.jdir, bad_name), "wb") as f:
        f.write(b"\x00" * 64)
    hh2 = shop.create_order("T-041h2", "w@test.vn", "PassW#4", one, pool="game-wait")
    rh2.client.claim(rh2.name, "game-wait")
    shop.simulate_run_moved(hh2)
    rh2.start()
    job = shop.wait_job(hh2, ends, 20)
    # web nhận «đối soát» TRƯỚC, máy dừng giữ + báo admin SAU đó trong cùng luồng (_deliver → review_halt → halt → _alert) → chờ lời báo rồi mới đọc
    wait_until(lambda: any(a[0] == "review" for a in al_h2) and not rh2.running(), 8)
    said_h2 = [a[2] for a in al_h2 if a[0] == "review"]
    ok(job["status"] == "review" and gh2.keylog == [] and gh2.purchases == [] and not rh2.running()
       and any(bad_name in t and "Không loại trừ được" in t for t in said_h2)
       and not any("ĐÃ tới bước mua" in t or "ĐÃ từng" in t for t in said_h2 + [job["message"] or ""]),
       "sổ đơn hỏng đã cất không còn dấu vết gì, web giao lại job (lần 2) → đối soát, không chạy; lời báo admin nói «không loại trừ được» + tên "
       "tệp .corrupt-*, KHÔNG nói «đơn này ĐÃ tới bước mua»", (job["status"], job["message"], said_h2))

    def after_pause(h):
        """Các lời báo theo job SAU lời tạm dừng đầu tiên (không được có gì ngoài gửi lại đúng lời tạm dừng / hỏi trạng thái job)."""
        cs = calls(h)
        first = next((i for i, c in enumerate(cs) if c["what"] == "pause"), None)
        return [] if first is None else [(c["what"], c["code"]) for c in cs[first:] if c["what"] not in ("pause", "job")]

    # (i) job sang lần chạy CÁCH XA (khách cho chạy lại 2 lần — web không còn nhận bằng chứng mua của lần này: stale_run) đúng lúc máy vừa MUA →
    #     không bỏ im lặng: đơn «đối soát», máy GIỮ chờ người kiểm, kết quả không gửi được thì BÁO ADMIN (bằng chứng mất tiền)
    gi = FakeGame(acc41(), transfer=True)
    ri = wrig(gi)
    al_i = alerts_of(ri)
    hi = shop.create_order("T-041i", "w@test.vn", "PassW#4", one, pool="game-wait")
    gi.on_purchase = lambda: (shop.simulate_run_moved(hi), shop.simulate_run_moved(hi))
    ri.start()
    ok(wait_until(lambda: not ri.running(), 30) and bool(ri.runner.hold_reason(ri.name)) and gi.purchases == [("w@test.vn", "coin_1050")],
       "mua xong thì web báo «stale_run» (job đã sang lần chạy 3) → máy DỪNG + GIỮ chờ người kiểm (không nhận đơn khác)",
       (ri.running(), ri.runner.hold_reason(ri.name), ri.text()[-300:]))
    ji = [x for x in journal_rows(ri) if x.get("ref") == "T-041i"]
    ok(ji and ji[-1].get("result") == "review" and not ji[-1].get("stale"),
       "sổ đơn: «đối soát» (đã mua — KHÔNG phải «bỏ lần chạy»)", ji[-1:])
    ok([(c["what"], c["error"]) for c in calls(hi, what="result")] == [("result", "stale_run")]
       and any(ev == "review" and "lần chạy cũ" in txt and "đối soát" in txt for ev, _, txt in al_i),
       "kết quả «đối soát» web không nhận (stale_run) → BÁO ADMIN đối soát tay (không im lặng bỏ)", (al_i, calls(hi, what="result")))
    retire(hi)

    # (i2) BẰNG CHỨNG MUA của lần chạy NGAY TRƯỚC (job vừa sang lần 2 đúng lúc máy mua xong — web §4.1 «bằng chứng mua sau khi máy đã nhả job»):
    #      ảnh hoá đơn được LƯU (theo lần chạy của ảnh) + 200 kèm status review, kết quả «done» → 200 review; job → đối soát «wait_touched»,
    #      cờ đã chạm bước mua bật, không máy nào được giao lại
    gi2 = FakeGame(acc41(), transfer=True)
    ri2 = wrig(gi2)
    hi2 = shop.create_order("T-041i2", "w@test.vn", "PassW#4", one, pool="game-wait")
    gi2.on_purchase = lambda: shop.simulate_run_moved(hi2)
    ri2.start()
    ok(wait_until(lambda: any(x.get("ref") == "T-041i2" for x in journal_rows(ri2)) and calls(hi2, what="result"), 30), "(mua xong, báo kết quả)",
       ri2.text()[-300:])
    row = shop.job_row(hi2)
    bill = [c for c in calls(hi2, what="images") if c["code"] == 200]
    ok(row["status"] == "review" and row["review_reason"] == "wait_touched" and row["purchase_touched"] is True and row["run"] == 2
       and [(k, v["kind"], v["run"]) for k, v in row["images"].items()] == [("1", "bill", 1)] and bill and str(bill[0]["run"]) == "1",
       "web: ảnh hoá đơn của lần chạy 1 (job đã sang lần 2) được LƯU ở khoá của lần 1, job → đối soát «wait_touched», cờ đã chạm bước mua bật",
       {k: row.get(k) for k in ("status", "review_reason", "purchase_touched", "run", "images")})
    ok([(c["code"], c["error"]) for c in calls(hi2, what="result")] == [(200, None)] and "Tool báo muộn: done" in (row.get("late_report") or "")
       and shop.job(hi2)["status"] == "review",
       "web: kết quả «done» của lần chạy trước → 200 «review» (lời báo lưu làm bằng chứng), không «stale_run»", (calls(hi2, what="result"), row.get("late_report")))
    ok(Gateway(shop.url, shop.key).claim("may-khac-41", "game-wait").get("job") is None and shop.job_row(hi2)["status"] == "review",
       "web: job đối soát vì bằng chứng mua KHÔNG được giao lại cho máy nào", shop.job_row(hi2)["status"])
    ri2.stop()

    # (j) runner đổi «thất bại» thành «bỏ lần chạy»: job vừa sang lần chạy khác đúng lúc gửi ảnh lỗi → không gửi kết quả, không lỗi máy
    class MoveOnErrorShot(Gateway):
        def upload_image(self, job_id, seq, kind, data, *a, **k):
            if kind == "error" and not getattr(self, "moved", False):
                self.moved = True
                h = shop.jobs[int(job_id)]["order_id"]
                shop.simulate_run_moved(h)             # khách vừa cho chạy lại đúng lúc này
                try:
                    return Gateway.upload_image(self, job_id, seq, kind, data, *a, **k)
                finally:
                    retire(h)                           # (bài thử) lần chạy 2 không để máy nào nhận
            return Gateway.upload_image(self, job_id, seq, kind, data, *a, **k)
    shop.pause_refuse = (409, "stage_not_pausable")             # web không cho tạm dừng → sai mật khẩu = «thất bại» như trước
    try:
        gj = FakeGame(acc41(), transfer=True)
        rj = wrig(gj, gateway_cls=MoveOnErrorShot)
        hj = shop.create_order("T-041j", "w@test.vn", "SaiMatKhau41", one, pool="game-wait")
        rj.start()
        ok(wait_until(lambda: any(x.get("ref") == "T-041j" for x in journal_rows(rj)) and free(rj, 1), 30),
           "(sai mật khẩu → thất bại; job sang lần 2 lúc gửi ảnh lỗi)", (shop.job_row(hj).get("status"), rj.status()))
    finally:
        shop.pause_refuse = None
    jj = [x for x in journal_rows(rj) if x.get("ref") == "T-041j"]
    ok(jj and jj[-1].get("stale") is True and jj[-1].get("result") is None and jj[-1].get("fault") is False
       and not calls(hj, what="result") and rj.status()["counts"] == {"done": 0, "failed": 0, "review": 0},
       "«thất bại» của lần chạy cũ → «bỏ lần chạy» (sổ đơn stale, không lỗi máy), KHÔNG gửi kết quả, bộ đếm kết quả không đổi",
       (jj[-1:], [(c["what"], c["code"]) for c in calls(hj)]))
    ok("sang lần chạy khác" in (rj.status().get("last_msg") or ""), "kết quả gần nhất của máy ghi «BỎ — đơn đã sang lần chạy khác»", rj.status())
    rj.stop()
    retire(hj)

    # (k) gửi tạm dừng mà web LỖI TẠM MÃI (chưa nhận lần nào): gửi lại ĐÚNG lời đó, nghỉ dài dần (đủ lượt), KHÔNG làm gì khác với job trong lúc
    #     đó; rồi HỎI trạng thái job: web xác nhận job CHƯA tạm dừng → làm như cũ (đăng nhập lại lấy mã mới) → hoàn tất
    gk = FakeGame(acc41(), transfer=True)
    rk = wrig(gk)
    hk = shop.create_order("T-041k", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hk, {(1, 1): None, (1, 2): CODES[1]})
    shop.pause_flaky = 99
    try:
        rk.start()
        job = shop.wait_job(hk, ends + ("paused",), 90)
    finally:
        shop.pause_flaky = 0
    ck = calls(hk)
    pk = [c for c in ck if c["what"] == "pause"]
    gi_ = next((i for i, c in enumerate(ck) if c["what"] == "job"), None)
    first_p = next((i for i, c in enumerate(ck) if c["what"] == "pause"), None)
    ok(len(pk) == len(jobflow.JobFlow.PAUSE_BACKOFF) + 1 and all(c["code"] == 503 and str(c["run"]) == "1" for c in pk),
       "web lỗi tạm mãi → gửi lại ĐÚNG lời tạm dừng đủ %d lần (nghỉ dài dần), không bỏ cuộc sau 3 lần" % (len(jobflow.JobFlow.PAUSE_BACKOFF) + 1),
       [(c["code"], c["run"]) for c in pk])
    ok(gi_ is not None and first_p is not None and all(c["what"] == "pause" for c in ck[first_p:gi_]),
       "trong lúc gửi lại: KHÔNG lời báo nào khác cho job (không tiến độ / ảnh / kết quả); hết lượt thì HỎI trạng thái job",
       [(c["what"], c["code"]) for c in ck[first_p or 0:(gi_ or 0) + 2]])
    ok(job["status"] == "done" and gk.keylog.count("otp@test.vn") == 2 and "CHƯA tạm dừng" in rk.text()
       and any(c["what"] == "progress" for c in ck[(gi_ or 0) + 1:]),
       "web xác nhận job CHƯA tạm dừng → làm như cũ: đăng nhập lại lấy mã mới → hoàn tất", (job["status"], job["message"], rk.text()[-300:]))
    rk.stop()

    # (l) web ĐÃ NHẬN tạm dừng nhưng phản hồi bị mất (một lần) → gửi lại đúng lời đó → web trả «replayed» → tạm dừng (không làm gì khác)
    gl = FakeGame(acc41(), transfer=True)
    rl = wrig(gl)
    hl = shop.create_order("T-041l", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hl, {(1, 1): None})
    shop.pause_lost = 1
    try:
        rl.start()
        job = shop.wait_job(hl, ends + ("paused",), 60)
        ok(free(rl), "(máy nhả đơn, về «Chờ đơn»)", rl.status())
    finally:
        shop.pause_lost = 0
    ok(job["status"] == "paused" and [c["code"] for c in calls(hl, what="pause")] == [503, 200] and "nhận lời gửi lại" in rl.text()
       and after_pause(hl) == [] and not calls(hl, what="job"),
       "phản hồi tạm dừng bị mất → gửi lại → web trả «replayed» → tạm dừng; không lời báo nào khác sau đó",
       ([c["code"] for c in calls(hl, what="pause")], after_pause(hl), rl.text()[-200:]))
    rl.stop()

    # (m) web nhận tạm dừng nhưng MỌI phản hồi đều mất → hỏi trạng thái job: «paused» → tạm dừng (không đăng nhập lại, không báo gì thêm)
    gm = FakeGame(acc41(), transfer=True)
    rm = wrig(gm)
    hm = shop.create_order("T-041m", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hm, {(1, 1): None})
    shop.pause_lost = 99
    try:
        rm.start()
        job = shop.wait_job(hm, ends + ("paused",), 60)
        ok(wait_until(lambda: calls(hm, what="job") and free(rm, 1), 30), "(máy hỏi trạng thái job rồi nhả đơn)", rm.status())
    finally:
        shop.pause_lost = 0
    ok(job["status"] == "paused" and gm.keylog.count("otp@test.vn") == 1 and after_pause(hm) == [] and "xác nhận qua trạng thái đơn" in rm.text()
       and [x.get("paused") for x in journal_rows(rm) if x.get("ref") == "T-041m"][-1:] == ["otp_timeout"],
       "mọi phản hồi tạm dừng đều mất → hỏi job: web ĐÃ tạm dừng → coi là tạm dừng; không đăng nhập lại, không báo gì thêm",
       (job["status"], after_pause(hm), rm.text()[-300:]))
    rm.stop()

    # (n) …và hỏi trạng thái job cũng không được → KHÔNG BIẾT web đã nhận hay chưa → không báo gì thêm, máy DỪNG + GIỮ chờ người kiểm
    gn = FakeGame(acc41(), transfer=True)
    rn = wrig(gn)
    hn = shop.create_order("T-041n", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hn, {(1, 1): None})
    shop.pause_lost, shop.job_flaky = 99, 99
    try:
        rn.start()
        held_n = wait_until(lambda: not rn.running(), 60)
    finally:
        shop.pause_lost, shop.job_flaky = 0, 0
    jn = [x for x in journal_rows(rn) if x.get("ref") == "T-041n"]
    ok(held_n and bool(rn.runner.hold_reason(rn.name)) and "không biết web nạp đã nhận" in (rn.runner.hold_reason(rn.name) or "")
       and after_pause(hn) == [] and jn and jn[-1].get("pause_unsure") == "otp_timeout" and jn[-1].get("result") is None,
       "không biết web đã nhận tạm dừng → không lời báo nào nữa (không kết quả / ảnh), máy dừng GIỮ chờ người kiểm, sổ đơn ghi «không chắc»",
       (rn.runner.hold_reason(rn.name), after_pause(hn), jn[-1:]))

    # (n2) gửi tạm dừng mà web LỖI TẠM MÃI (web CHƯA nhận) + hỏi job cũng lỗi → không chắc, máy GIỮ. Web ổn lại, người vận hành bấm «Chạy lại»:
    #      web vẫn giao job cho máy (resumed, cùng lần chạy) → tool HỎI job: còn giao cho máy, sổ đơn ghi chưa chạm bước mua → làm lại từ đầu
    #      như đơn «claimed» (trước đây: «tool không còn dữ liệu» → ĐỐI SOÁT một job chưa hề chạm bước mua) → khách nhập mã mới → hoàn tất
    gu = FakeGame(acc41(), transfer=True)
    ru = wrig(gu)
    hu = shop.create_order("T-041u", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hu, {(1, 1): None, (1, 2): CODES[1]})
    shop.pause_flaky, shop.job_flaky = 99, 99
    try:
        ru.start()
        held_u = wait_until(lambda: not ru.running(), 90)
    finally:
        shop.pause_flaky, shop.job_flaky = 0, 0
    ju = [x for x in journal_rows(ru) if x.get("ref") == "T-041u"]
    ok(held_u and bool(ru.runner.hold_reason(ru.name)) and ju and ju[-1].get("pause_unsure") == "otp_timeout"
       and shop.job_row(hu)["status"] not in ("paused", "review", "done", "failed"),
       "(không chắc web đã nhận tạm dừng → máy GIỮ; web thật ra CHƯA tạm dừng — job vẫn giao cho máy)",
       (held_u, ru.runner.hold_reason(ru.name), ju[-1:], shop.job_row(hu)["status"]))
    ru.start()                                       # người vận hành bấm «Chạy lại»
    job = shop.wait_job(hu, ends, 90)
    ok(job["status"] == "done" and gu.purchases == [("otp@test.vn", "coin_1050")] and "CHƯA tạm dừng, vẫn giao cho máy" in ru.text()
       and [c["what"] for c in calls(hu, what="result")] == ["result"] and any(c["what"] == "job" and c["code"] == 200 for c in calls(hu)),
       "«Chạy lại»: web vẫn giao job ở lần chạy này, sổ đơn ghi chưa chạm bước mua → hỏi job, làm lại từ đầu (KHÔNG đối soát) → khách nhập "
       "mã mới → hoàn tất", (job["status"], job["message"], ru.text()[-400:]))
    ru.stop()

    # (o) kịch bản KIỂU CŨ (đăng xuất ở «Kết thúc đơn» — không có Data Transfer): sau khi tạm dừng ở trang nhập mã, bước kết thúc đơn chạy ở chế
    #     độ chặt (game có thể đang ở tài khoản của khách) — không có nút «Đăng xuất» ở trang nhập mã → máy dừng GIỮ, không báo gì thêm cho job
    go = FakeGame(acc41())
    ro = rig(go, pool="game-wait")
    ro.runner.MAX_FAULTS = 1
    ho = shop.create_order("T-041o", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(ho, {(1, 1): None})
    ro.start()
    job = shop.wait_job(ho, ends + ("paused",), 60)
    ok(job["status"] == "paused" and wait_until(lambda: not ro.running(), 20) and "kết thúc đơn" in (ro.runner.hold_reason(ro.name) or "")
       and after_pause(ho) == [],
       "kịch bản đăng xuất kiểu cũ: tạm dừng ở trang nhập mã → bước kết thúc đơn (chặt) không chạy được → máy dừng GIỮ chờ người kiểm; "
       "không lời báo nào nữa cho job đã tạm dừng", (job["status"], ro.runner.hold_reason(ro.name), after_pause(ho)))

    # (p) game báo sai email / mật khẩu SAU khi nhập mã đúng → tạm dừng «bad_login» (khách sửa thông tin)
    gp = FakeGame(acc41(), transfer=True, fail_after_otp=True)
    rp = wrig(gp)
    hp = shop.create_order("T-041p", "otp@test.vn", "PassB#2", one, pool="game-wait")
    customer41(hp, {(1, 1): CODES[0]})
    rp.start()
    job = shop.wait_job(hp, ends + ("paused",), 60)
    ok(job["status"] == "paused" and shop.job_row(hp)["wait_reason"] == "bad_login" and gp.purchases == [] and free(rp),
       "sai email / mật khẩu báo SAU khi nhập mã → TẠM DỪNG «bad_login», máy nhả đơn", (job["status"], shop.job_row(hp).get("wait_reason"), job["message"]))
    rp.stop()

    # (q) hết lượt xin mã mà web KHÔNG cho biết số lần tối đa (web cũ hơn: không `max`) → lần xin thứ 4 bị từ chối 409 «otp_limit» → tạm dừng
    shop.legacy_otp = True
    try:
        gq = FakeGame(acc41(), transfer=True)
        rq = wrig(gq)
        hq = shop.create_order("T-041q", "otp@test.vn", "PassB#2", one, pool="game-wait")
        customer41(hq, {(1, 1): "000001", (1, 2): "000002", (1, 3): "000003"})
        rq.start()
        job = shop.wait_job(hq, ends + ("paused",), 90)
    finally:
        shop.legacy_otp = False
    ok(job["status"] == "paused" and shop.job_row(hq)["wait_reason"] == "otp_limit"
       and [(c["code"], c["error"]) for c in calls(hq, what="otp/request")][-1] == (409, "otp_limit") and free(rq),
       "lần xin mã thứ 4 bị web từ chối 409 «otp_limit» → TẠM DỪNG «otp_limit» (không thất bại)",
       (job["status"], [(c["code"], c["error"]) for c in calls(hq, what="otp/request")]))
    rq.stop()

    # (r) web từ chối tạm dừng vì job ĐÃ tới bước mua theo web (409 purchase_touched) → KHÔNG «thất bại»: đối soát + máy giữ
    shop.pause_refuse = (409, "purchase_touched")
    try:
        gr = FakeGame(acc41(), transfer=True)
        rr_ = wrig(gr)
        hr = shop.create_order("T-041r", "w@test.vn", "SaiMatKhau41", one, pool="game-wait")
        rr_.start()
        job = shop.wait_job(hr, ends + ("paused",), 30)
        ok(job["status"] == "review" and wait_until(lambda: not rr_.running(), 15) and bool(rr_.runner.hold_reason(rr_.name)),
           "web từ chối tạm dừng «purchase_touched» → đơn ĐỐI SOÁT (không báo thất bại), máy dừng giữ", (job["status"], job["message"]))
    finally:
        shop.pause_refuse = None

    # (s) tạm dừng / bỏ lần chạy KHÔNG xoá bộ đếm đơn lỗi máy liên tiếp: lỗi máy → tạm dừng → lỗi máy = 2 lỗi liên tiếp → máy dừng
    shop.add_game("game-wait-nr", "Game chờ khách (không khai luật từ chối)", RULES, OTPW, packages=[COIN])
    gs = FakeGame(acc41(), transfer=True, refuse="login")
    rs = rig(gs, pool="game-wait-nr", local_steps=swap)
    rs.runner.MAX_FAULTS = 2
    rs.start()
    hs1 = shop.create_order("T-041s1", "w@test.vn", "PassW#4", one, pool="game-wait-nr")
    job = shop.wait_job(hs1, ends, 30)
    ok(job["status"] == "failed" and "Không xác định được kết quả đăng nhập" in (job["message"] or "") and free(rs), "(đơn 1: lỗi máy)", job["message"])
    gs.behavior["refuse"] = None
    hs2 = shop.create_order("T-041s2", "w@test.vn", "SaiMatKhau41", one, pool="game-wait-nr")
    job = shop.wait_job(hs2, ends + ("paused",), 30)
    ok(job["status"] == "paused" and free(rs), "(đơn 2: tạm dừng chờ khách)", job["status"])
    gs.behavior["refuse"] = "login"
    hs3 = shop.create_order("T-041s3", "w@test.vn", "PassW#4", one, pool="game-wait-nr")
    job = shop.wait_job(hs3, ends, 30)
    ok(job["status"] == "failed" and wait_until(lambda: not rs.running(), 15) and "liên tiếp" in (rs.runner.hold_reason(rs.name) or ""),
       "lỗi máy → tạm dừng chờ khách → lỗi máy: vẫn là 2 lỗi máy LIÊN TIẾP → máy dừng (tạm dừng không xoá bộ đếm)",
       (job["status"], rs.runner.hold_reason(rs.name)))

    # (t) chốt trong code (không cần máy): lần chạy sai dạng, sổ đơn hỏng, «stale_run» sau khi đã ghi sổ «bắt đầu mua», gửi tạm dừng khi bấm Dừng
    from gateway import run_of, _with_run
    ok([run_of(v) for v in (1, "2", 3.0, " 4 ", None, "", "abc", -1, 0, True, 2.5, "1e3", [1])] == [1, 2, 3, 4] + [None] * 9
       and _with_run({}, "abc") == {} and _with_run({}, "3") == {"run": 3} and _with_run({}, None) == {},
       "lần chạy (`run`) sai dạng → coi như KHÔNG có (không gửi, không ném lỗi); số / chuỗi số → số", [run_of(v) for v in (1, "2", "abc", True)])
    ok(jobflow.JobFlow(None, spy, {"id": "9", "run": "abc"}, {"rules": RULES}, BASE_STEPS).run_no is None,
       "JobFlow: `run` sai dạng → không có lần chạy (không ném lỗi)")
    jd = tempfile.mkdtemp(prefix="journal-bad-")
    try:
        jr = Journal(jd)
        miss_ok = jr.touched_job("77") is False
        jr.set("may", job="77", ref="R", run=1, phase="claimed")
        jr.mark_purchasing("may")
        good = jr.touched_job("77") is True and jr.touched_job("78") is False
        with open(jr.state_file, "w", encoding="utf-8") as f:
            f.write("{hỏng")
        broken = jr.touched_job("78")
        with open(jr.state_file, "w", encoding="utf-8") as f:
            json.dump({"may": {"touched": "77"}}, f)
        odd = jr.touched_job("78")
        with open(jr.state_file, "w", encoding="utf-8") as f:
            json.dump([1, 2], f)
        notdict = jr.touched_job("78")
    finally:
        shutil.rmtree(jd, ignore_errors=True)
    ok(miss_ok and good and broken is True and odd is True and notdict is True,
       "sổ đơn: chưa có tệp = chưa chạm; tệp HỎNG / sai dạng → coi như ĐÃ chạm bước mua (đóng an toàn — không chạy lại job)",
       (miss_ok, good, broken, odd, notdict))
    bad_runs = ["\xb2", "1\xb2", "\u0661", "\uff11", "\u2460"]       # «²», «1²», chữ số Ả Rập «١», «１» toàn khổ, «①»: str.isdigit() nhận hết
    try:
        got_runs = [run_of(v) for v in bad_runs]
    except Exception as e:                                          # (trước đây: int("²") → ValueError giữa lúc làm đơn)
        got_runs = e
    ok(got_runs == [None] * len(bad_runs), "lần chạy là chuỗi chữ số KHÔNG phải ASCII («²», «١», «１»…) → coi như không có, không ném lỗi", got_runs)

    class ShopStub:                                                 # đọc `run` của web nạp giả (không cần mở máy chủ HTTP)
        features = fake_shop.FEATURES
        _has = fake_shop.FakeShop._has
    stub, fake_runs = ShopStub(), []
    for v in bad_runs:
        try:
            fake_shop.FakeShop._stale(stub, {"run": 1}, v)
            stale_got = "ok"
        except fake_shop.ApiError as e:
            stale_got = e.body["error"]
        except Exception as e:                                      # (trước đây: int("²") → ValueError — web nạp giả trả 500)
            stale_got = type(e).__name__
        try:
            cls_got = fake_shop.FakeShop._run_class(stub, {"run": 2}, v)
        except Exception as e:
            cls_got = type(e).__name__
        fake_runs.append((stale_got, cls_got))
    ok(fake_runs == [("stale_run", ("stale", -1))] * len(bad_runs),
       "web nạp giả đọc `run` như gateway.run_of: chuỗi chữ số không phải ASCII → lời báo của lần chạy khác (409 stale_run), không ném lỗi",
       fake_runs)

    # Sổ đơn HỎNG khi đang ghi: không ghi đè (mất danh sách «đã chạm bước mua») — cất sang <tệp>.corrupt-<thời điểm>, báo to, rồi mới sổ mới
    jd = tempfile.mkdtemp(prefix="journal-corrupt-")
    try:
        jr = Journal(jd)
        heard = []
        jr.on_corrupt = lambda dev, text: heard.append((dev, text))
        cut = '{"may": {"job": 77, "run": 1, "phase": "finished", "touched": ["76", "77"'        # sổ bị cắt cụt giữa danh sách
        with open(jr.state_file, "w", encoding="utf-8") as f:
            f.write(cut)
        jr.set("may-2", job="90", ref="R90", run=1, phase="claimed")
        olds = [n for n in os.listdir(jd) if n.startswith("api_state.json.corrupt-")]
        kept = open(os.path.join(jd, olds[0]), encoding="utf-8").read() if len(olds) == 1 else None
        fresh = json.load(open(jr.state_file, encoding="utf-8"))
        logged = [json.loads(x) for x in open(jr.log_file, encoding="utf-8") if x.strip()]
        ok(kept == cut and list(fresh) == ["may-2"] and len(heard) == 1 and heard[0][0] == "may-2" and olds[0] in heard[0][1]
           and any(e.get("event") == "journal_corrupt" and e.get("file") == olds[0] for e in logged),
           "sổ hỏng lúc ghi → đổi tên thành .corrupt-<thời điểm> (giữ NGUYÊN nội dung), ghi vào lịch sử, báo to (nhật ký + admin), rồi mới sổ mới",
           (olds, kept == cut, list(fresh), heard))
        ok(jr.touched_job("77") and jr.touched_job("76") and not jr.touched_job("78") and not jr.touched_job("7"),
           "…job nhắc tới trong sổ hỏng đã cất → coi như ĐÃ chạm bước mua; job khác (kể cả mã là một phần của số khác) → không",
           [jr.touched_job(x) for x in ("77", "76", "78", "7")])
        jr.set("may-2", phase="finished")
        ok(len([n for n in os.listdir(jd) if n.startswith("api_state.json.corrupt-")]) == 1 and jr.get("may-2")["phase"] == "finished",
           "…sổ mới đọc được → ghi tiếp bình thường, không cất thêm tệp nào")
        # tệp sổ toàn byte 0 (mất điện) → không còn dấu vết gì → mọi job coi như đã chạm, tới khi người vận hành xử lý
        with open(jr.state_file, "wb") as f:
            f.write(b"\x00" * 64)
        jr.mark_purchasing("may-3", job="91")
        zero_all = jr.touched_job("12345")
        ok(zero_all and jr.touched_job("91") and len([n for n in os.listdir(jd) if n.startswith("api_state.json.corrupt-")]) == 2,
           "sổ toàn byte 0 → cất đi; không đọc được gì trong đó → MỌI job coi như đã chạm; job đang mua vẫn được ghi vào sổ mới (mark_purchasing "
           "nhận mã job từ bên gọi)", (zero_all, jr.get("may-3")))
    finally:
        shutil.rmtree(jd, ignore_errors=True)
    jd = tempfile.mkdtemp(prefix="journal-corrupt-")
    try:
        jr = Journal(jd)
        with open(jr.state_file, "w", encoding="utf-8") as f:
            json.dump({"may": {"job": "77", "touched": "77"}}, f)       # sai dạng: «touched» là chuỗi (ghi tiếp sẽ tách thành từng ký tự)
        jr.mark_purchasing("may", job="80")
        ok(jr.touched_job("77") and jr.touched_job("80") and jr.get("may").get("touched") == ["80"],
           "sổ sai dạng («touched» không phải danh sách) → cất đi thay vì ghi đè; job cũ vẫn coi như đã chạm", jr.get("may"))
        os.mkdir(os.path.join(jd, "api_state.json.corrupt-20000101-000000-000"))           # một tệp sổ cũ đã cất mà KHÔNG đọc được
        ok(jr.touched_job("12345"), "…tệp sổ đã cất không đọc được → mọi job coi như đã chạm (đóng an toàn)")
    finally:
        shutil.rmtree(jd, ignore_errors=True)
    jd = tempfile.mkdtemp(prefix="journal-corrupt-")
    try:
        jr = Journal(jd)
        rr = Runner(lambda n: None, journal=jr)                     # bộ chạy thật gắn lời báo «sổ hỏng» vào sổ của nó
        got_alert = []
        rr.alert = lambda ev, name, lines, photo=None: got_alert.append((ev, name, " ".join(lines)))
        with open(jr.state_file, "w", encoding="utf-8") as f:
            f.write("{hỏng")
        jr.set("may", phase="claimed")
        ok(len(got_alert) == 1 and got_alert[0][:2] == ("review", "may") and ".corrupt-" in got_alert[0][2]
           and any("HỎNG" in e["text"] and e["kind"] == "bad" for e in rr.logs),
           "bộ chạy: sổ đơn hỏng → nhật ký máy (đỏ) + báo admin «đối soát» kèm tên tệp đã cất", (got_alert, list(rr.logs)[-1:]))
    finally:
        shutil.rmtree(jd, ignore_errors=True)
    jd = tempfile.mkdtemp(prefix="journal-corrupt-")
    real_rename = jobflow.os.rename
    try:
        jr = Journal(jd)
        with open(jr.state_file, "w", encoding="utf-8") as f:
            f.write('{"may": {"touched": ["77"]')

        def locked(*a, **k):
            raise PermissionError(13, "tệp đang bị khoá (giả)")
        jobflow.os.rename = locked
        try:
            jr.set("may", phase="claimed")
            raised = None
        except OSError as e:
            raised = e
        jobflow.os.rename = real_rename
        ok(raised is not None and open(jr.state_file, encoding="utf-8").read() == '{"may": {"touched": ["77"]' and jr.touched_job("77")
           and not [n for n in os.listdir(jd) if "corrupt" in n],
           "sổ hỏng mà KHÔNG đổi tên được (tệp bị khoá) → ném lỗi, KHÔNG ghi sổ mới đè lên (bằng chứng còn nguyên)", raised)
    finally:
        jobflow.os.rename = real_rename
        shutil.rmtree(jd, ignore_errors=True)

    # Máy dừng vì «không chắc web đã nhận tạm dừng chờ khách» (sổ đơn: pause_unsure) → «Chạy lại», web giao lại đúng job + lần chạy:
    # KHÔNG biến thành «đối soát» (job chưa hề chạm bước mua) — hỏi web như lúc gửi lại tạm dừng (phần tích hợp: (n2) ở trên)
    class AskGw:
        def __init__(self, reply):
            self.reply, self.asked, self.results = reply, 0, []

        def job(self, jid):
            self.asked += 1
            if isinstance(self.reply, GatewayError):
                raise self.reply
            return dict(self.reply, id=jid)

        def result(self, *a, **k):
            self.results.append(a[1])
            return {"ok": True, "status": a[1]}

    def resume_unsure(reply, touched=False):
        jd = tempfile.mkdtemp(prefix="journal-unsure-")
        try:
            jr = Journal(jd)
            jr.set("may", job="55", ref="R55", run=1, phase="finished", delivered=True,
                   outcome=jobflow.Outcome(None, "không biết", halt=True, unsure="otp_timeout").to_dict())
            if touched:
                d = json.load(open(jr.state_file, encoding="utf-8"))
                d["may"]["touched"] = ["55"]
                with open(jr.state_file, "w", encoding="utf-8") as f:
                    json.dump(d, f)
            gw = AskGw(reply)
            said = []
            rr = Runner(lambda n: None, journal=jr)
            rr.RESULT_BASE = 0.01
            out = rr._do_job("may", {}, gw, None, {"id": "55", "ref": "R55", "run": 1, "status": "need_otp"}, True, {}, {}, {},
                             threading.Event(), lambda t, k="": said.append(t), lambda t: None)
            return out, gw, jr.get("may")
        finally:
            shutil.rmtree(jd, ignore_errors=True)
    u_err, g_err, s_err = resume_unsure(GatewayError(503, "server_error", "lỗi (giả)"))
    ok(u_err.result is None and u_err.unsure == "otp_timeout" and u_err.halt and g_err.results == [] and g_err.asked >= 1
       and (s_err.get("outcome") or {}).get("pause_unsure") == "otp_timeout",
       "«Chạy lại» máy giữ vì không chắc tạm dừng: hỏi job vẫn lỗi → vẫn KHÔNG BIẾT → máy giữ lần nữa, không báo gì (KHÔNG «đối soát»)",
       (u_err.to_dict(), g_err.results))
    u_p, g_p, _ = resume_unsure({"status": "paused", "run": 1})
    u_s, g_s, _ = resume_unsure({"status": "need_otp", "run": 2})
    u_d, g_d, _ = resume_unsure({"status": "failed", "run": 1})
    u_g, g_g, _ = resume_unsure(GatewayError(404, "job_not_found", "không có (giả)"))
    ok(u_p.paused == "otp_timeout" and u_p.result is None and not u_p.halt and u_s.stale and u_s.result is None
       and u_d.result is None and not u_d.halt and u_g.result is None and not u_g.halt
       and g_p.results == g_s.results == g_d.results == g_g.results == [],
       "…web nói job đã tạm dừng → nhả đơn; job sang lần chạy khác → bỏ lần chạy; job đã kết thúc / không còn của máy → thôi; không gửi kết quả nào",
       [o.to_dict() for o in (u_p, u_s, u_d, u_g)])
    for bad in (GatewayError(404, "http_error", "HTTP 404"), GatewayError(403, "http_error", "HTTP 403"), GatewayError(409, "http_error", "HTTP 409"),
                GatewayError(404, "not_found", "JSON lạ")):
        u_h, g_h, s_h = resume_unsure(bad)
        ok(u_h.unsure == "otp_timeout" and u_h.halt and g_h.results == [] and (s_h.get("outcome") or {}).get("pause_unsure") == "otp_timeout",
           "…hỏi job ra %d «%s» (không phải trả lời của API) → vẫn KHÔNG BIẾT, máy giữ; không coi là «đơn không còn»" % (bad.status, bad.error), u_h.to_dict())
    u_t, g_t, _ = resume_unsure({"status": "need_otp", "run": 1}, touched=True)
    ok(u_t.result == "review" and g_t.asked == 0 and g_t.results == ["review"],
       "…sổ đơn ghi job ĐÃ tới bước mua → đối soát như cũ (không hỏi, không chạy lại)", (u_t.to_dict(), g_t.results))

    # Lời từ chối chạy lại phải nói ĐÚNG điều sổ đơn biết (Journal.touched_why), và lặp lại ở MỖI lần từ chối
    def refuse(jd, job):
        rr = Runner(lambda n: None, journal=Journal(jd))
        rr.RESULT_BASE = 0.01
        said, gw = [], AskGw({"status": "sent", "run": job["run"]})
        out = rr._do_job("may", {}, gw, None, job, False, {}, {}, {}, threading.Event(), lambda t, k="": said.append(t), lambda t: None)
        return out, gw, " ".join(said)
    jd = tempfile.mkdtemp(prefix="journal-refuse-")
    try:
        bad_name = "api_state.json.corrupt-20000101-000000-000"
        with open(os.path.join(jd, bad_name), "wb") as f:
            f.write(b"\x00" * 64)
        twice = [refuse(jd, {"id": "55", "ref": "R55", "run": 2, "status": "sent"}) for _ in range(2)]
        why = Journal(jd).touched_why("55")
    finally:
        shutil.rmtree(jd, ignore_errors=True)
    ok(why == (False, "sổ đơn hỏng đã cất «%s» không còn dấu vết nào đọc được (không biết đơn nào đã tới bước mua)" % bad_name)
       and all(o.result == "review" and bad_name in o.message and "Không loại trừ được" in o.message and "ĐÃ" not in o.message
               and bad_name in s and "ĐÃ tới bước mua" not in s and g.results == ["review"] for o, g, s in twice),
       "sổ đơn hỏng đã cất KHÔNG còn dấu vết của job → từ chối chạy lại (lần 2) nhưng nói «không loại trừ được» + tên tệp .corrupt-*, không nói "
       "«ĐÃ tới bước mua»; lần từ chối thứ hai nói y như lần đầu (lời này là lý do đối soát → máy dừng + báo admin mỗi lần)",
       (why, [(o.message, s) for o, g, s in twice]))
    jd = tempfile.mkdtemp(prefix="journal-refuse-")
    try:
        Journal(jd).mark_purchasing("may", job="55")
        o_sure, _, s_sure = refuse(jd, {"id": "55", "ref": "R55", "run": 2, "status": "sent"})
        with open(os.path.join(jd, "api_state.json"), "w", encoding="utf-8") as f:
            f.write("{hỏng")
        o_bad, _, s_bad = refuse(jd, {"id": "55", "ref": "R55", "run": 2, "status": "sent"})
    finally:
        shutil.rmtree(jd, ignore_errors=True)
    ok(o_sure.result == "review" and "api_state.json» ghi đơn này ĐÃ tới bước mua" in o_sure.message and "loại trừ" not in o_sure.message
       and o_bad.result == "review" and "Không loại trừ được" in o_bad.message and "không đọc được" in o_bad.message and "ĐÃ" not in o_bad.message,
       "…sổ GHI job đã chạm bước mua → nói «ĐÃ tới bước mua»; sổ hiện tại không đọc được → «không loại trừ được» (không nói «ĐÃ»)",
       (o_sure.message, o_bad.message))

    # Sổ đơn không ghi được kết quả SAU khi mua → lời báo riêng (không phải câu chung «lỗi không mong đợi»), KHÔNG gửi kết quả, máy dừng giữ
    class NoWriteJournal(Journal):
        def set(self, device, **fields):
            if fields.get("phase") == "finished":
                raise PermissionError(13, "tệp sổ đang bị khoá (giả)")
            return Journal.set(self, device, **fields)
    real_run = jobflow.JobFlow.run

    def bought_run(self):
        self.bought, self._marked = 1, True
        return jobflow.Outcome("done", "Nạp đủ 1 gói", [{"code": "coin_1050", "qty_done": 1, "status": "done", "message": ""}])
    import history
    jd, hist_dir = tempfile.mkdtemp(prefix="journal-nowrite-"), tempfile.mkdtemp(prefix="history-nowrite-")
    jobflow.JobFlow.run = bought_run
    try:
        rr = Runner(lambda n: None, journal=NoWriteJournal(jd))
        rr.history = history.History(hist_dir)
        gw_w, said_w = AskGw({"status": "sent", "run": 1}), []
        # qua _handle_job (lớp ghi lịch sử của đơn) — như vòng nhận đơn gọi
        o_w = rr._handle_job("may", {}, gw_w, None, {"id": "56", "ref": "R56", "run": 1, "status": "sent", "items": [{"code": "coin_1050", "qty": 1}]},
                             False, {"rules": RULES}, BASE_STEPS, {}, threading.Event(), lambda t, k="": said_w.append(t), lambda t: None)
        rows_w = rr.history.orders()
        state_w = "app/data/api_state.json"                  # (tên tệp, không đường dẫn đầy đủ: lời này lên Telegram / farm status)
    finally:
        jobflow.JobFlow.run = real_run
        shutil.rmtree(jd, ignore_errors=True)
        shutil.rmtree(hist_dir, ignore_errors=True)
    ok(o_w.result is None and o_w.halt and o_w.unlogged and o_w.message.startswith("không ghi được sổ đơn sau khi mua 1 gói — kiểm tra tệp sổ «%s»" % state_w)
       and "R56" in o_w.message and "CHƯA gửi" in o_w.message and gw_w.results == [] and "không mong đợi" not in " ".join(said_w),
       "sổ đơn không ghi được kết quả sau khi mua → «không ghi được sổ đơn sau khi mua 1 gói — kiểm tra tệp sổ «app/data/…»», không gửi kết quả (giữ "
       "thứ tự ghi sổ rồi mới gửi), máy dừng giữ", (o_w.to_dict(), gw_w.results, said_w))
    ok(len(rows_w) == 1 and rows_w[0].get("result") == "unlogged" and "CHƯA gửi" in (rows_w[0].get("msg") or ""),
       "…lịch sử của đơn ghi kết quả «unlogged» (KHÔNG phải None = «web nạp đã đóng đơn»)", rows_w)

    # Nhãn của trang Theo dõi cho kết quả đó: chạy ĐÚNG hàm monResult của monitor.js (node) — hai bên không lệch nhau
    import shutil as _sh
    node = _sh.which("node")
    if node:
        import nodejs
        from test_ui_controls import function_source, ui_source
        js = function_source(ui_source(), "monResult") + "\nconsole.log(JSON.stringify([\"unlogged\", null, \"pause_unsure\"].map(monResult)));"
        node_run = nodejs.run([node, "-e", js], capture_output=True, text=True, timeout=30)
        labels = json.loads(node_run.stdout) if node_run.returncode == 0 and node_run.stdout else None
        ok(labels and labels[0] == ["Không ghi được sổ đơn — chưa gửi kết quả, cần đối soát", "bad"] and labels[1] == ["Web nạp đã đóng đơn", "mut"],
           "…trang Theo dõi: «Không ghi được sổ đơn — chưa gửi kết quả, cần đối soát» (đỏ), không phải «Web nạp đã đóng đơn»",
           labels or node_run.stderr[-400:])
    else:
        print("  (bỏ qua phần nhãn trang Theo dõi: không có lệnh `node`)")

    # Sổ đơn bị KHOÁ (không đọc được → touched_why «không loại trừ được»; ghi cũng không được) khi từ chối chạy lại → không phải «lỗi không mong
    # đợi»: lời nêu ĐÚNG tệp sổ + lý do đối soát, không gửi gì, máy dừng giữ (đóng an toàn — đơn KHÔNG chạy)
    class LockedJournal(Journal):
        def set(self, device, **fields):
            raise PermissionError(13, "tệp sổ đang bị khoá (giả)")
    jd = tempfile.mkdtemp(prefix="journal-locked-")
    ran = []
    jobflow.JobFlow.run = lambda self: ran.append(1) or jobflow.Outcome("done", "")
    try:
        bad_name = "api_state.json.corrupt-20000101-000000-000"
        with open(os.path.join(jd, bad_name), "wb") as f:
            f.write(b"\x00" * 64)
        r_lock = Runner(lambda n: None, journal=LockedJournal(jd))
        r_lock.RESULT_BASE = 0.01
        gw_l, said_l = AskGw({"status": "sent", "run": 2}), []
        o_l = r_lock._do_job("may", {}, gw_l, None, {"id": "57", "ref": "R57", "run": 2, "status": "sent"}, False, {}, {}, {}, threading.Event(),
                             lambda t, k="": said_l.append(t), lambda t: None)
        gw_c, said_c = AskGw({"status": "sent", "run": 1}), []
        o_c = r_lock._do_job("may", {}, gw_c, None, {"id": "58", "ref": "R58", "run": 1, "status": "sent"}, False, {}, {}, {}, threading.Event(),
                             lambda t, k="": said_c.append(t), lambda t: None)
        state_l = "app/data/api_state.json"
    finally:
        jobflow.JobFlow.run = real_run
        shutil.rmtree(jd, ignore_errors=True)
    ok(o_l.result is None and o_l.halt and o_l.unlogged and gw_l.results == [] and not ran
       and o_l.message.startswith("không ghi được sổ đơn khi chuyển đơn sang đối soát (đơn KHÔNG chạy) — kiểm tra tệp sổ «%s»" % state_l)
       and "tệp sổ đang bị khoá" in o_l.message and bad_name in o_l.message and "R57" in o_l.message
       and "không mong đợi" not in " ".join(said_l + [o_l.message]),
       "sổ đơn bị khoá lúc từ chối chạy lại (đối soát) → lời nêu đúng tệp sổ (đường dẫn) + lý do khoá + lý do đối soát; không gửi gì, máy dừng "
       "giữ, đơn không chạy — trước đây: «lỗi không mong đợi»", (o_l.to_dict(), gw_l.results, said_l))
    ok(o_c.result is None and o_c.halt and o_c.unlogged and gw_c.results == [] and not ran
       and o_c.message.startswith("không ghi được sổ đơn lúc nhận đơn (chưa chạy bước nào) — kiểm tra tệp sổ «%s»" % state_l),
       "…sổ đơn bị khoá lúc NHẬN đơn mới → không chạy đơn (lúc bắt đầu mua cũng không ghi sổ được), cùng lời nêu tệp sổ, máy dừng giữ",
       (o_c.to_dict(), gw_c.results))

    # «Chạy lại» sau khi máy dừng vì sổ không ghi được: sổ vẫn ở `purchasing` và VẪN KHOÁ → vòng nhận đơn chuyển đơn dở sang đối soát mà ghi
    # sổ lỗi → lời nêu tệp sổ, máy dừng giữ + báo admin, không gửi gì, không chạm máy (trước đây: «lỗi không mong đợi»)
    g_lk = FakeGame(acc41(), transfer=True)
    r_lk = wrig(g_lk)
    al_lk = alerts_of(r_lk)
    r_lk.journal.set(r_lk.name, job="99041", ref="T-041lk", run=1, phase="claimed", outcome=None, delivered=False)
    r_lk.journal.mark_purchasing(r_lk.name, job="99041")

    def locked_set(device, **fields):
        raise PermissionError(13, "tệp sổ đang bị khoá (giả)")
    r_lk.journal.set = locked_set
    r_lk.start()
    stopped_lk = wait_until(lambda: not r_lk.running(), 15)
    hold_lk = r_lk.runner.hold_reason(r_lk.name) or ""
    ok(stopped_lk and hold_lk.startswith("không ghi được sổ đơn khi chuyển đơn dở giữa lúc mua sang đối soát — kiểm tra tệp sổ «%s»"
                                         % "app/data/api_state.json")
       and "T-041lk" in hold_lk and "không mong đợi" not in r_lk.text() and g_lk.keylog == [] and g_lk.purchases == []
       and r_lk.journal.get(r_lk.name).get("phase") == "purchasing"
       and any(ev == "review" and "kiểm tra tệp sổ" in txt for ev, _, txt in al_lk),
       "«Chạy lại» khi sổ vẫn ở «đang mua» và vẫn bị khoá → máy dừng giữ với lời nêu tệp sổ, báo admin, sổ giữ nguyên «đang mua», không chạm máy "
       "— không phải «lỗi không mong đợi»", (hold_lk, al_lk, r_lk.text()[-400:]))

    def stale_flow(marked):
        f = jobflow.JobFlow(None, spy, {"id": "9", "run": 1, "items": [{"code": "c", "name": "C", "qty": 1}]}, {"rules": RULES}, BASE_STEPS,
                            device="may-thu", features=fake_shop.FEATURES)
        f._marked = marked

        def boom():
            raise jobflow.StaleRun("2")
        f._flow = boom
        return f.run()
    s_marked, s_clean = stale_flow(True), stale_flow(False)
    ok(s_marked.result == "review" and not s_marked.stale and s_clean.result is None and s_clean.stale is True,
       "«stale_run» sau khi đã ghi sổ «bắt đầu mua» (dù chưa bấm) → đối soát; chưa tới bước mua → bỏ lần chạy", (s_marked.to_dict(), s_clean.to_dict()))

    class FlakyGw:
        """web lỗi tạm mãi khi tạm dừng; `state` = trạng thái job web trả khi được hỏi (None = hỏi cũng lỗi)."""
        def __init__(self, state, stop_after=None):
            self.state, self.sent, self.asked, self.stop_after = state, 0, 0, stop_after

        def pause(self, *a, **k):
            self.sent += 1
            raise GatewayError(0, "network", "mất mạng (giả)")

        def job(self, jid):
            self.asked += 1
            if self.state is None:
                raise GatewayError(503, "server_error", "lỗi (giả)")
            return {"id": jid, "status": self.state, "run": 1}

    def pause_with(gw, abort=None):
        f = jobflow.JobFlow(None, gw, {"id": "9", "run": 1}, {"rules": RULES}, BASE_STEPS, device="may-thu", features=fake_shop.FEATURES, abort=abort)
        try:
            return f._pause("otp_timeout", "thử")
        except jobflow.JobGone as e:
            return e
    g_run, g_paused, g_none, g_done = FlakyGw("need_otp"), FlakyGw("paused"), FlakyGw(None), FlakyGw("failed")
    o_run, o_paused, o_none, o_done = pause_with(g_run), pause_with(g_paused), pause_with(g_none), pause_with(g_done)
    n_send = len(jobflow.JobFlow.PAUSE_BACKOFF) + 1
    ok(o_run is None and g_run.sent == n_send and g_run.asked == 1, "mất mạng mãi, hỏi job: «đang chờ mã» (chưa tạm dừng) → làm như cũ", (o_run, g_run.sent))
    ok(o_paused is not None and o_paused.paused == "otp_timeout" and o_paused.result is None, "…hỏi job: «paused» → đã tạm dừng",
       o_paused.to_dict() if o_paused is not None else None)
    ok(o_none is not None and not isinstance(o_none, Exception) and o_none.unsure == "otp_timeout" and o_none.halt and o_none.result is None,
       "…hỏi job cũng lỗi → KHÔNG BIẾT: không kết quả, máy dừng giữ", o_none.to_dict() if hasattr(o_none, "to_dict") else o_none)
    ok(isinstance(o_done, jobflow.JobGone) and not isinstance(o_done, jobflow.StaleRun), "…job đã kết thúc → dừng, không báo gì thêm (JobGone)", repr(o_done))
    stop_flag = [False]
    g_stop = FlakyGw("need_otp")
    real_pause = g_stop.pause

    def pause_then_stop(*a, **k):
        stop_flag[0] = True                    # người vận hành bấm «Dừng» trong lúc gửi lần đầu
        return real_pause(*a, **k)
    g_stop.pause = pause_then_stop
    o_stop = pause_with(g_stop, abort=lambda: stop_flag[0])
    ok(o_stop is None and g_stop.sent == 1 and g_stop.asked == 1,
       "bấm Dừng giữa lúc gửi lại → thôi gửi, hỏi job ĐÚNG một lần (không thử lại); web nói chưa tạm dừng → làm như cũ (rồi dừng)", (g_stop.sent, g_stop.asked))
    g_stop2 = FlakyGw(None)
    real_pause2 = g_stop2.pause

    def pause_then_stop2(*a, **k):
        stop_flag[0] = True
        return real_pause2(*a, **k)
    g_stop2.pause = pause_then_stop2
    o_stop2 = pause_with(g_stop2, abort=lambda: True)
    ok(o_stop2 is not None and o_stop2.unsure == "otp_timeout" and "bấm Dừng" in o_stop2.message,
       "…bấm Dừng mà hỏi job không được → không biết web đã nhận → không báo gì thêm, máy giữ", o_stop2.to_dict() if o_stop2 is not None else None)

    all41 = (ra, ra2, rb, rc, rd, re_, rf, rh, ri, ri2, rj, rk, rl, rm, rn, ru, ro, rp, rq, rr_, rs)
    everything = " ".join(r.text() for r in all41)
    jl = " ".join(open(os.path.join(r.jdir, f), encoding="utf-8").read() for r in all41
                  for f in ("api_journal.jsonl", "api_state.json") if os.path.exists(os.path.join(r.jdir, f)))
    msgs = " ".join(str(shop.job_row(h).get("message") or "") for h in (ha, hb, hc, hd, hd2, hd3, he, hf, hf2, hh, hi, hi2, hj, hk, hl, hm, hn, hu, ho, hp, hq, hr,
                                                                          hs1, hs2, hs3))
    leaked = [s for s in secrets41 if s in everything or s in jl or s in msgs]
    ok(not leaked, "mật khẩu (cũ + mới) / mã OTP không lọt vào nhật ký, sổ đơn, lời báo gửi web (kể cả lời tạm dừng)", leaked)


class BannerGame:
    """iPhone giả cho «tự đóng banner» (stepexec.close_banner): ảnh THẬT cỡ 1334×750 (closebtn nhận nút X bằng hình). `kind`:
    "x" = banner có nút X tròn góc trên-phải · "continue" = banner chỉ có nút chữ «Continue» · "none" = màn lạ không có gì để đóng ·
    "sticky" = bấm X mà banner vẫn còn · "moving" = nút X đổi chỗ mỗi lần chụp (banner đang trượt) · "dark_x" = nút sáng, X tối.
    Bấm đúng nút → về màn hình chính có chữ «Shop»."""
    W, H, XY, R = 1334, 750, (1278, 55), 34

    @staticmethod
    def near(taps, want, tol=4):
        """Các cú bấm `taps` khớp lần lượt các điểm `want` (lệch ≤ tol px — tâm nút X tính từ ảnh, lệch làm tròn 1–2 px)."""
        return len(taps) == len(want) and all(abs(a[0] - b[0]) <= tol and abs(a[1] - b[1]) <= tol for a, b in zip(taps, want))

    def __init__(self, kind="x"):
        self.kind, self.screen, self.taps, self.shots = kind, "banner", [], 0
        self.pointer, self.ble = None, True
        if kind == "swallow":           # banner trượt vào ĐÚNG lúc bấm «Shop»: cú bấm rơi vào banner, màn chính vẫn ở dưới
            self.screen = "menu"
            self.swallowed = False

    def _x_at(self):
        if self.kind == "moving":
            return (1200 + 40 * (self.shots % 2), 60)
        return self.XY

    def image(self):
        self.shots += 1
        img = np.full((self.H, self.W, 3), 60, np.uint8)
        if self.screen == "banner":
            cv2.rectangle(img, (40, 40), (1180, 720), (200, 120, 40), -1)         # «hình banner» phủ gần hết màn hình (như banner thật)
        else:
            cv2.rectangle(img, (100, 160), (600, 500), (90, 160, 90), -1)          # màn chính / cửa hàng: nội dung khác hẳn
        if self.screen == "banner" and self.kind in ("x", "sticky", "moving", "dark_x", "swallow", "selfclose"):
            cx, cy = self._x_at()
            fill, ink = ((235, 235, 235), (200, 90, 30)) if self.kind == "dark_x" else ((70, 70, 70), (250, 250, 250))
            cv2.circle(img, (cx, cy), self.R, fill, -1, cv2.LINE_AA)
            a = 15
            cv2.line(img, (cx - a, cy - a), (cx + a, cy + a), ink, 4, cv2.LINE_AA)
            cv2.line(img, (cx + a, cy - a), (cx - a, cy + a), ink, 4, cv2.LINE_AA)
        return img

    def lines(self):
        if self.screen == "shop":
            return [{"text": "Terms of Use", "x": 434, "y": 30, "w": 188, "h": 28}, {"text": "You can purchase", "x": 220, "y": 600, "w": 120, "h": 14}]
        if self.screen == "menu":
            return [{"text": "Home", "x": 206, "y": 106, "w": 40, "h": 14}, {"text": "Shop", "x": 513, "y": 106, "w": 40, "h": 14}]
        out = [{"text": "Limited Draw: 150/150", "x": 1092, "y": 55, "w": 200, "h": 16}, {"text": "See All", "x": 897, "y": 390, "w": 60, "h": 14}]
        if self.kind == "continue":
            out.append({"text": "Continue", "x": 240, "y": 700, "w": 80, "h": 16})
        return out

    def click(self):
        p = self.pointer
        self.taps.append(p)
        if self.kind == "swallow" and self.screen == "menu" and p == (513, 106):
            if not self.swallowed:                  # lần bấm «Shop» đầu: banner trượt vào, cú bấm rơi vào banner
                self.swallowed, self.screen = True, "banner"
            else:
                self.screen = "shop"
            return
        if self.screen != "banner" or not p:
            return
        if self.kind in ("x", "dark_x", "swallow") and abs(p[0] - self.XY[0]) <= 10 and abs(p[1] - self.XY[1]) <= 10:
            self.screen = "menu"
        elif self.kind == "continue" and (p[0], p[1]) == (240, 700):
            self.screen = "menu"


class BannerNav:
    def __init__(self, game):
        g = self.g = game
        self.notes = []
        self.rule_log = self.notes.append

        class H:
            def send(_s, cmd, wait=0.5):
                if cmd == "click":
                    g.click()
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            def screenshot(_s):
                return g.image()

            def text_lines(_s, img=None):
                return g.lines()

            def read_text(_s, img=None, **kw):
                return " ".join(l["text"] for l in g.lines())

            def find_text(_s, needle, img=None, **kw):
                n = norm_text(needle).replace(" ", "")
                hit = next((l for l in g.lines() if norm_text(l["text"]).replace(" ", "") == n), None)
                return (hit["x"], hit["y"]) if hit else None
        self.h, self.e = H(), E()

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.miss = None
        self.g.pointer = (x, y)
        if self.g.kind == "selfclose" and self.g.screen == "banner":      # banner tự đóng trong lúc con trỏ đang được đưa tới
            self.g.screen = "menu"
        if verify is not None:
            im = self.e.screenshot()
            if getattr(self, "pointer_over", False):  # Nav không vá được chỗ con trỏ: ảnh đưa cho hàm kiểm còn con trỏ đè lên đích
                cv2.circle(im, (int(x), int(y)), 19, (160, 160, 160), -1, cv2.LINE_AA)
                cv2.circle(im, (int(x), int(y)), 19, (40, 200, 40), 3, cv2.LINE_AA)
            if not verify(im):
                self.miss = VANISHED + " (màn hình đã đổi)"
                return False
        if click:
            self.h.send("click")
        return True


def banner_tests():
    print("== Tự đóng banner (nút X góc trên-phải / «Continue») trong chặng vào danh sách gói ==")
    import closebtn, screencheck
    real_settle, real_recheck = stepexec.LOOK_SETTLE, stepexec.BANNER_RECHECK
    stepexec.LOOK_SETTLE, stepexec.BANNER_RECHECK = 0, 0.01
    SHOP = [{"type": "tap_text", "text": "Shop", "timeout": 0.3}]
    try:
        # (0) bộ nhận nút X: ảnh dựng của máy giả — đúng chỗ, cả hai kiểu màu; màn không có nút → không thấy gì
        ok(closebtn.find(BannerGame("x").image()) is not None and abs(closebtn.find(BannerGame("x").image())[0] - 1278) <= 3
           and closebtn.find(BannerGame("dark_x").image()) is not None and closebtn.find(BannerGame("none").image()) is None
           and closebtn.find(np.zeros((80, 45, 3), np.uint8)) is None and closebtn.find(None) is None,
           "closebtn: nhận nút X tròn góc trên-phải (X sáng / X tối), không thấy gì ở màn không có nút; ảnh lỗi / quá nhỏ → None",
           [closebtn.find_all(BannerGame(k).image()) for k in ("x", "dark_x", "none")])
        # vật khác ở góc trên-phải KHÔNG phải nút X: chữ «x» giữa một dòng chữ, mũi tên chéo, X trần (không có nền trơn bao quanh)
        neg = np.full((750, 1334, 3), 40, np.uint8)
        cv2.putText(neg, "Limited Draw x10 Box", (840, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2, cv2.LINE_AA)
        cv2.arrowedLine(neg, (1180, 140), (1210, 110), (255, 255, 255), 3, cv2.LINE_AA)
        rng = np.random.default_rng(7)
        noisy = cv2.GaussianBlur((rng.random((750, 1334, 3)) * 255).astype(np.uint8), (0, 0), 1)     # nền có hoa văn (ảnh banner), không trơn
        cv2.line(noisy, (1260, 40), (1290, 70), (255, 255, 255), 4, cv2.LINE_AA)
        cv2.line(noisy, (1290, 40), (1260, 70), (255, 255, 255), 4, cv2.LINE_AA)
        ok(closebtn.find(neg) is None and closebtn.find(noisy) is None,
           "closebtn: chữ «x» trong dòng chữ / mũi tên chéo / X trần trên nền có hoa văn → KHÔNG coi là nút đóng (thà bỏ sót hơn bấm nhầm)",
           (closebtn.find_all(neg), closebtn.find_all(noisy)))

        # (1) chưa bật (mặc định — mọi chặng khác của đơn, kịch bản thường) → bước hỏng như cũ, không bấm gì
        g1 = BannerGame("x")
        okk1, why1, _, t1 = stepexec.run_steps(BannerNav(g1), SHOP, {})
        ok(okk1 is False and g1.taps == [] and t1 is False and "Shop" in why1, "chưa bật «tự đóng banner» → bước hỏng như cũ, không tự bấm gì", (okk1, g1.taps))
        # (2) bật → thấy nút X đứng yên → bấm X → làm lại bước → bấm «Shop»
        for kind in ("x", "dark_x"):
            g2 = BannerGame(kind)
            nav2 = BannerNav(g2)
            with stepexec.banners_on(nav2):
                okk2, why2, _, t2 = stepexec.run_steps(nav2, SHOP, {})
            ok(okk2 is True and BannerGame.near(g2.taps, [BannerGame.XY, (513, 106)]) and t2 is True and getattr(nav2, "close_banners", None) is False
               and any("đóng banner: đã bấm nút X (" in n and n.endswith("làm lại bước") for n in nav2.notes),
               "bật (chặng vào danh sách gói): banner che «Shop» → bấm nút X góc trên-phải (%s) → làm lại bước → bấm «Shop»; ra khỏi đoạn thì "
               "tắt lại; nhật ký ghi chỗ bấm" % kind, (okk2, why2, g2.taps, nav2.notes))
        # (3) banner không có X, chỉ có nút chữ «Continue» (trọn dòng) → bấm «Continue»
        g3 = BannerGame("continue")
        nav3 = BannerNav(g3)
        with stepexec.banners_on(nav3):
            okk3, _, _, _ = stepexec.run_steps(nav3, SHOP, {})
        ok(okk3 is True and g3.taps == [(240, 700), (513, 106)] and any("«Continue»" in n for n in nav3.notes),
           "banner chỉ có nút «Continue» → bấm «Continue» rồi làm lại bước", (g3.taps, nav3.notes))
        # (4) màn lạ không có X / «Continue» → không bấm gì, bước hỏng như cũ
        g4 = BannerGame("none")
        nav4 = BannerNav(g4)
        with stepexec.banners_on(nav4):
            okk4, _, _, t4 = stepexec.run_steps(nav4, SHOP, {})
        ok(okk4 is False and g4.taps == [] and t4 is False, "không thấy nút đóng chắc chắn → không bấm gì, bước hỏng như cũ", g4.taps)
        # (5) bấm X mà banner không đi (màn hình y nguyên) → tối đa BANNER_STUCK lần rồi báo hỏng, nói rõ lý do
        g5 = BannerGame("sticky")
        nav5 = BannerNav(g5)
        with stepexec.banners_on(nav5):
            okk5, why5, _, t5 = stepexec.run_steps(nav5, SHOP, {})
        ok(okk5 is False and BannerGame.near(g5.taps, [BannerGame.XY] * stepexec.BANNER_STUCK) and stepexec.BANNER_STUCK == 3 and t5 is True
           and "không thấy chữ «Shop»" in why5 and "3 lần mà màn hình không đổi" in why5 and nav5.banner_taps == 3 and nav5.banners_closed == 0,
           "bấm X mà banner vẫn y nguyên → 3 lần rồi báo hỏng (không bấm mãi), lời báo nói rõ; các cú bấm đó không tính là «đã đóng»",
           (g5.taps, why5, nav5.banner_taps, nav5.banners_closed))
        # (6) nút X chưa đứng yên (banner đang trượt vào — hai ảnh liền nhau khác chỗ) → không bấm
        g6 = BannerGame("moving")
        nav6 = BannerNav(g6)
        with stepexec.banners_on(nav6):
            okk6, _, _, _ = stepexec.run_steps(nav6, SHOP, {})
        ok(okk6 is False and g6.taps == [] and any("chưa đứng yên" in n for n in nav6.notes),
           "nút X chưa đứng yên (khác chỗ trên hai ảnh liền nhau) → chưa bấm", (g6.taps, nav6.notes))
        # (7) giai đoạn MUA (nav.buying) — kể cả lỡ bật → không bao giờ tự bấm
        g7 = BannerGame("x")
        nav7 = BannerNav(g7)
        nav7.buying = True
        with stepexec.banners_on(nav7):
            r7 = stepexec.close_banner(nav7)
        ok(r7 == (False, "") and g7.taps == [], "đang ở giai đoạn MUA → không tự đóng banner (không bấm gì)", (r7, g7.taps))
        # (7b) cả giai đoạn mua dùng careful_ocr (e.careful) — cũng không tự bấm
        g7b = BannerGame("x")
        nav7b = BannerNav(g7b)
        nav7b.e.careful = True
        with stepexec.banners_on(nav7b):
            r7b = stepexec.close_banner(nav7b)
        ok(r7b == (False, "") and g7b.taps == [], "đang trong careful_ocr (giai đoạn mua, bấm gói) → không tự đóng banner", (r7b, g7b.taps))
        # (7c) «Continue» chỉ khi là TRỌN một dòng — «Continue to Shop» không phải nút đóng banner
        g7c = BannerGame("continue")
        real_lines = g7c.lines
        g7c.lines = lambda: [dict(l, text="Continue to Shop") if l["text"] == "Continue" else l for l in real_lines()]
        nav7c = BannerNav(g7c)
        with stepexec.banners_on(nav7c):
            r7c = stepexec.close_banner(nav7c)
        ok(r7c == (False, "") and g7c.taps == [], "dòng «Continue to Shop» (không trọn chữ «Continue») → không bấm", (r7c, g7c.taps))
        # (7d) luật luôn bật của kịch bản (khi có) được thử TRƯỚC — luật làm được thì không đụng tới banner
        g7d = BannerGame("x")
        nav7d = BannerNav(g7d)
        calls = []
        real_apply = stepexec.apply_rules
        stepexec.apply_rules = lambda nav, abort=None: (calls.append("rule"), (True, "luật giả"))[1]
        try:
            with stepexec.banners_on(nav7d):
                r7d = stepexec._rescue(nav7d)
        finally:
            stepexec.apply_rules = real_apply
        ok(r7d == (True, "luật giả") and calls == ["rule"] and g7d.taps == [], "luật luôn bật thử trước; luật làm được → không tự đóng banner", (r7d, g7d.taps))
        # (7e) lỗi giữa đoạn → cờ vẫn được trả như cũ (không kẹt «bật» sang chặng khác)
        nav7e = BannerNav(BannerGame("x"))
        try:
            with stepexec.banners_on(nav7e):
                raise RuntimeError("lỗi giữa chừng")
        except RuntimeError:
            pass
        ok(getattr(nav7e, "close_banners", None) is False, "lỗi giữa đoạn banners_on → cờ trả về tắt", getattr(nav7e, "close_banners", None))
        # (7f) con trỏ ĐÈ lên chính nút X ở ảnh của hàm kiểm (Nav không vá được) → nhận lại bằng vành quanh nút → vẫn bấm
        g7f = BannerGame("x")
        nav7f = BannerNav(g7f)
        nav7f.pointer_over = True
        with stepexec.banners_on(nav7f):
            okk7f, _, _, _ = stepexec.run_steps(nav7f, SHOP, {})
        ok(okk7f is True and BannerGame.near(g7f.taps, [BannerGame.XY, (513, 106)]),
           "con trỏ đè lên nút X lúc kiểm (không nhận lại được nút) → so vành quanh nút: banner vẫn y như cũ → bấm", g7f.taps)
        # … nhưng màn hình đã đổi (banner đi rồi) mà con trỏ đè → vành khác → KHÔNG bấm
        g7g = BannerGame("x")
        nav7g = BannerNav(g7g)
        nav7g.pointer_over = True
        real_tap_at = nav7g.tap_at
        def gone_then_tap(x, y, click=True, verify=None, **kw):
            g7g.screen = "menu"                          # banner đóng trong lúc con trỏ đang tới, màn chính hiện ra
            return real_tap_at(x, y, click=click, verify=verify, **kw)
        nav7g.tap_at = gone_then_tap
        with stepexec.banners_on(nav7g):
            r7g = stepexec.close_banner(nav7g)
        ok(g7g.taps == [] and r7g[0] is True and "tự biến mất" in r7g[1],
           "con trỏ đè + màn hình đã đổi (banner tự đóng) → không bấm; banner không còn → báo «tự biến mất» để làm lại bước", (r7g, g7g.taps))
        # (7h) banner trượt vào ĐÚNG lúc bấm «Shop» (cú bấm rơi vào banner) → bước sau hỏng → đóng banner → bấm LẠI «Shop» → bước sau qua
        g7h = BannerGame("swallow")
        nav7h = BannerNav(g7h)
        STEPS7H = [{"type": "tap_text", "text": "Shop", "timeout": 0.3}, {"type": "tap_text", "text": "You can purchase", "timeout": 0.3}]
        with stepexec.banners_on(nav7h):
            okk7h, why7h, _, _ = stepexec.run_steps(nav7h, STEPS7H, {})
        ok(okk7h is True and BannerGame.near(g7h.taps, [(513, 106), BannerGame.XY, (513, 106), (220, 600)])
           and any("làm lại bước 1" in n for n in nav7h.notes),
           "cú bấm «Shop» rơi vào banner → bước 2 hỏng → đóng banner → bấm lại «Shop» (MỘT lần) → bước 2 qua", (okk7h, why7h, g7h.taps, nav7h.notes))
        # … không bật «tự đóng banner» thì không bấm lại gì (như cũ)
        g7i = BannerGame("swallow")
        okk7i, _, _, _ = stepexec.run_steps(BannerNav(g7i), STEPS7H, {})
        ok(okk7i is False and g7i.taps == [(513, 106)], "chưa bật → không đóng banner, không bấm lại bước trước", g7i.taps)
        # … bước trước có {{biến}} / ô gói → không bao giờ bấm lại
        ok(stepexec._rewind_ok({"type": "tap_text", "text": "Shop"}, {}) is True
           and stepexec._rewind_ok({"type": "tap_text", "text": "{{username}}"}, {}) is False
           and stepexec._rewind_ok({"type": "tap_text", "text": "1,050", "near": "249.000"}, {}) is False
           and stepexec._rewind_ok({"type": "type", "text": "abc"}, {}) is False
           and stepexec._rewind_ok({"type": "tap_text", "text": "Shop", "optional": True}, {}) is False,
           "chỉ bước «bấm vào chữ» thường mới được bấm lại (không biến, không ô gói, không gõ, không bước bỏ qua)")
        # … bước hiện tại ĐÃ đụng máy (acted) → không bấm lại bước trước (có thể gõ đôi / bấm đôi)
        g7k = BannerGame("swallow")
        nav7k = BannerNav(g7k)
        real_exec = stepexec.exec_step
        def exec7k(nav, st, vars, abort=None):
            if st.get("text") == "You can purchase":
                return False, "gõ dở", True               # giả: bước 2 đã đụng máy rồi mới hỏng
            return real_exec(nav, st, vars, abort)
        stepexec.exec_step = exec7k
        try:
            with stepexec.banners_on(nav7k):
                okk7k, _, _, _ = stepexec.run_steps(nav7k, STEPS7H, {})
        finally:
            stepexec.exec_step = real_exec
        ok(okk7k is False and g7k.taps == [(513, 106)] and not any("làm lại bước 1" in n for n in nav7k.notes),
           "bước hiện tại đã đụng máy rồi mới hỏng → không đóng banner, không bấm lại bước trước", (g7k.taps, nav7k.notes))
        # … màn hình không còn khớp ảnh mẫu của bước trước → không bấm lại (không hỏi AI, không tạm dừng)
        g7l = BannerGame("swallow")
        nav7l = BannerNav(g7l)
        helped7l = []
        nav7l.screen_helper = lambda st, why, img: (helped7l.append(why), (False, why))[1]
        real_sc2 = (screencheck.wants_check, screencheck.score)
        S7L = [{"type": "tap_text", "text": "Shop", "timeout": 0.3, "screen": {"x": 1}}, {"type": "tap_text", "text": "You can purchase", "timeout": 0.3}]
        try:
            screencheck.wants_check = lambda st: bool(st.get("screen"))
            screencheck.score = lambda ref, img, lines: {"ok": g7l.screen == "menu" and len(g7l.taps) == 0}   # chỉ khớp lúc đầu
            with stepexec.banners_on(nav7l):
                okk7l, _, _, _ = stepexec.run_steps(nav7l, S7L, {})
        finally:
            screencheck.wants_check, screencheck.score = real_sc2
        ok(okk7l is False and BannerGame.near(g7l.taps, [(513, 106), BannerGame.XY]) and helped7l == [],
           "bấm lại bước trước phải qua kiểm màn hình (ảnh mẫu) — không khớp thì thôi, không hỏi AI / không tạm dừng", (g7l.taps, helped7l))
        # … hàm kiểm từ chối (chưa bấm gì, banner còn) → không tính là «đã đóng» → không bấm lại bước trước
        g7m = BannerGame("swallow")
        nav7m = BannerNav(g7m)
        real_tap7m = nav7m.tap_at
        def tap7m(x, y, click=True, verify=None, **kw):
            if abs(x - BannerGame.XY[0]) <= 10 and abs(y - BannerGame.XY[1]) <= 10:   # đưa tới nút X: hàm kiểm từ chối, không bấm
                nav7m.miss = VANISHED
                return False
            return real_tap7m(x, y, click=click, verify=verify, **kw)
        nav7m.tap_at = tap7m
        with stepexec.banners_on(nav7m):
            okk7m, _, _, t7m = stepexec.run_steps(nav7m, STEPS7H, {})
        ok(okk7m is False and g7m.taps == [(513, 106)] and not any("làm lại bước 1" in n for n in nav7m.notes),
           "chưa bấm đóng được banner (hàm kiểm từ chối) → không bấm lại bước trước", (g7m.taps, nav7m.notes))
        # (7n) «Continue» đổi chỗ giữa hai lần nhìn → chưa bấm
        g7n = BannerGame("continue")
        flip = [0]
        base_lines = g7n.lines
        def moving_lines():
            flip[0] += 1
            return [dict(l, y=700 - 40 * (flip[0] % 2)) if l["text"] == "Continue" else l for l in base_lines()]
        g7n.lines = moving_lines
        nav7n = BannerNav(g7n)
        with stepexec.banners_on(nav7n):
            r7n = stepexec.close_banner(nav7n)
        ok(r7n[0] is False and g7n.taps == [] and "chưa đứng yên" in r7n[1], "nút «Continue» đổi chỗ giữa hai lần nhìn → chưa bấm", (r7n, g7n.taps))
        # (7o) con trỏ đè nút X + có thứ đổi SÁT cạnh nút (vành quanh nút khác) → không bấm dù cả màn hình gần như y nguyên
        g7o = BannerGame("x")
        nav7o = BannerNav(g7o)
        nav7o.pointer_over = True
        real_img = g7o.image
        def img7o():
            im = real_img()
            if g7o.pointer is not None:                  # sau khi con trỏ bắt đầu đi: một mảng sát nút X đổi màu
                cv2.rectangle(im, (1200, 100), (1334, 160), (0, 0, 0), -1)
            return im
        g7o.image = img7o
        with stepexec.banners_on(nav7o):
            r7o = stepexec.close_banner(nav7o)
        ok(g7o.taps == [] and r7o[0] is False, "con trỏ đè nút X mà vành sát quanh nút đã đổi → không bấm", (r7o, g7o.taps))
        # (7j) bộ nhận: mũi tên chéo có đầu / logo «X» nét dày nét mảnh → không phải nút đóng; nút X sát mép phải vẫn nhận
        arrows = np.full((750, 1334, 3), 40, np.uint8)
        cv2.circle(arrows, (1250, 60), 32, (70, 70, 70), -1, cv2.LINE_AA)
        cv2.arrowedLine(arrows, (1235, 75), (1265, 45), (250, 250, 250), 3, tipLength=0.3)
        cv2.arrowedLine(arrows, (1235, 45), (1265, 75), (250, 250, 250), 3, tipLength=0.3)
        logo = np.full((750, 1334, 3), 40, np.uint8)
        cv2.circle(logo, (1250, 60), 32, (230, 230, 230), -1, cv2.LINE_AA)
        cv2.line(logo, (1236, 46), (1264, 74), (20, 20, 20), 7, cv2.LINE_AA)
        cv2.line(logo, (1264, 46), (1236, 74), (20, 20, 20), 2, cv2.LINE_AA)
        edge = np.full((750, 1334, 3), 40, np.uint8)
        cv2.circle(edge, (1316, 40), 30, (70, 70, 70), -1, cv2.LINE_AA)
        cv2.line(edge, (1302, 26), (1330, 54), (250, 250, 250), 4, cv2.LINE_AA)
        cv2.line(edge, (1330, 26), (1302, 54), (250, 250, 250), 4, cv2.LINE_AA)
        fe = closebtn.find(edge)
        ok(closebtn.find(arrows) is None and closebtn.find(logo) is None and fe is not None and abs(fe[0] - 1316) <= 4,
           "closebtn: mũi tên chéo có đầu / logo «X» nét dày nét mảnh → không nhận; nút X sát mép phải → vẫn nhận",
           (closebtn.find_all(arrows), closebtn.find_all(logo), closebtn.find_all(edge)))
        # (8) màn hình khác ảnh mẫu của bước (screen_gate) → đóng banner rồi nhìn lại
        import screencheck
        real_sc = (screencheck.wants_check, screencheck.score, screencheck.describe)
        real_wait = stepexec.SCREEN_WAIT
        g8 = BannerGame("x")
        nav8 = BannerNav(g8)
        try:
            screencheck.wants_check = lambda st: True
            screencheck.score = lambda ref, img, lines: {"ok": g8.screen == "menu"}
            screencheck.describe = lambda sc: "màn hình khác ảnh mẫu"
            stepexec.SCREEN_WAIT = 0.05
            with stepexec.banners_on(nav8):
                seen8, why8 = stepexec.screen_gate(nav8, {"type": "tap_text", "text": "Shop", "screen": {"x": 1}})
        finally:
            screencheck.wants_check, screencheck.score, screencheck.describe = real_sc
            stepexec.SCREEN_WAIT = real_wait
        ok(seen8 is True and BannerGame.near(g8.taps, [BannerGame.XY]), "màn hình khác ảnh mẫu vì banner che → đóng banner rồi nhìn lại → khớp", (seen8, why8, g8.taps))
    finally:
        stepexec.LOOK_SETTLE, stepexec.BANNER_RECHECK = real_settle, real_recheck


DRAW_CASE = {"text": "Limited Draw", "at": [1278, 55]}


def nav_with_draw(navs, note="banner gói"):
    """Chặng «Vào danh sách gói» TRƯỚC mục 11 của bộ vá (ops/may-phu/ipf_patch_data.py): còn khai riêng banner «Limited Draw» ở bước chờ «Shop» và một
    bước 12 giây chỉ canh nó — dữ liệu đang cài trên máy phụ. draw_patch_tests kiểm: vá xong ra đúng kịch bản mặc định (hàm này không trôi khỏi thật)."""
    out = json.loads(json.dumps(navs))
    at = next(i for i, st in enumerate(out) if st.get("until") == "Shop")
    out[at]["cases"].insert(-1, dict(DRAW_CASE, note=note))
    out.insert(at + 1, {"type": "tap_if", "timeout": 12, "cases": [dict(DRAW_CASE, note=note)], "note": note})
    return out


class ChainGame:
    """Máy giả ĐỒNG HỒ GIẢ cho banner hiện NỐI NHAU (đơn thật đêm 29-12: 3 banner sự kiện che «Shop»). `banners` = các banner đang chồng trên màn nền
    `base`, cái đầu che hết; mỗi cái {"kind": "x" | "continue" | "box" (hộp có nút chữ `btn` giữa màn, không X), "say": chữ của nó, "eat": số cú bấm bị bỏ qua (-1 = không bao giờ đóng), "until": tự đóng lúc mấy giây}.
    Mỗi banner một hình khác nhau, nút X cùng một chỗ (như thật). `later`: màn nền → các banner bật lên khi màn đó hiện ra lần đầu. `ready`: trước lúc
    đó màn nền còn đang tải (không chữ, không nút)."""
    TEXTS = {"menu": [("Home", 206, 106), ("Shop", 513, 106)], "shop": [("eFootball Points", 300, 60), ("You can purchase", 220, 600)],
             "list": [("Terms of Use", 434, 30), ("1,050 Coins", 300, 400)]}
    GO = {("menu", (513, 106)): "shop", ("shop", (220, 600)): "list"}
    kind, screen = "chain", None           # (BannerNav hỏi hai trường này)

    def __init__(self, clock, banners=(), later=None, ready=0.0, swallow=False, endless=False):
        self.clock, self.later, self.ready, self.swallow, self.endless = clock, dict(later or {}), ready, swallow, endless
        self.n, self.base, self.taps, self.pointer, self.on_shot = 0, "menu", [], None, None
        self.banners = [] if swallow else self.make(banners)
        self.held = list(banners) if swallow else []

    def make(self, specs):
        out = []
        for b in specs:
            self.n += 1
            out.append(dict({"kind": "x", "eat": 0, "until": None, "say": "Epic %d" % self.n, "btn": "OK"}, id=self.n, **(b if isinstance(b, dict) else {"kind": b})))
        return out

    def top(self):
        while self.banners and self.banners[0]["until"] is not None and self.clock.t >= self.banners[0]["until"]:
            self.banners.pop(0)
        return self.banners[0] if self.banners else None

    def image(self):
        self.clock.t += 0.4
        if self.on_shot:
            self.on_shot(self)
        img, b = np.full((750, 1334, 3), 60, np.uint8), self.top()
        if b is None:
            if self.clock.t < self.ready:                                      # đang tải: vòng xoay giữa màn, không nút, không chữ
                a = int(self.clock.t * 200) % 360
                cv2.ellipse(img, (667, 375), (40, 40), 0, a, a + 270, (220, 220, 220), 6, cv2.LINE_AA)
            else:
                cv2.rectangle(img, (100, 160), (600, 500), (90, 160, 90), -1)
            return img
        c = (40 + 67 * b["id"] % 200, 40 + 131 * b["id"] % 200, 40 + 29 * b["id"] % 200)
        cv2.rectangle(img, (40, 40), (1180, 720), c, -1)
        if b["kind"] == "x":
            cv2.circle(img, BannerGame.XY, BannerGame.R, (70, 70, 70), -1, cv2.LINE_AA)
            for dx in (-15, 15):
                cv2.line(img, (1278 - dx, 40), (1278 + dx, 70), (250, 250, 250), 4, cv2.LINE_AA)
        return img

    def lines(self):
        b = self.top()
        if b is not None:
            ts = [(b["say"], 130, 55), ("See All", 897, 390)] + ([("Continue", 240, 700)] if b["kind"] == "continue" else []) + ([(b["btn"], 667, 560)] if b["kind"] == "box" else [])
        else:
            ts = [] if self.clock.t < self.ready else self.TEXTS[self.base]
        return [{"text": t, "x": x, "y": y, "w": 10 * len(t), "h": 16} for t, x, y in ts]

    def click(self):
        p, b = tuple(self.pointer), self.top()
        self.taps.append(p)
        if b is not None:
            hit = BannerGame.near([p], [BannerGame.XY]) if b["kind"] == "x" else p == ((240, 700) if b["kind"] == "continue" else (667, 560))
            if hit and b["eat"]:
                b["eat"] -= 1
            elif hit:
                self.banners.pop(0)
                if self.endless:
                    self.banners += self.make(["x"])
            return
        to = self.GO.get((self.base, p))
        if to and self.swallow:                            # banner bật lên ĐÚNG lúc bấm: cú bấm bị nuốt, màn nền không đổi
            self.swallow, self.banners = False, self.make(self.held)
        elif to:
            self.base = to
            self.banners += self.make(self.later.pop(to, []))


class ChainNav(BannerNav):
    def tap_at(self, x, y, **kw):
        self.g.clock.t += 6.0                              # đưa con trỏ tới nơi mất vài giây
        return super().tap_at(x, y, **kw)


def banner_chain_tests():
    print("== Banner hiện NỐI NHAU: đóng tới khi thấy chữ bước cần (chủ dự án chốt 2026-12-30) ==")
    import closebtn, contextlib, screencheck, types
    navs = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]["nav"]
    by = {st.get("text"): st for st in navs if st.get("type") in ("tap_text", "wait_text")}
    SHOP, REST = [by["Shop"]], [by["Shop"], by["You can purchase"], by["Terms of Use"]]      # đúng các bước của kịch bản mặc định
    until = next(i for i, st in enumerate(navs) if st.get("until") == "Shop")
    olds = nav_with_draw(navs)
    X, S, Y, C = BannerGame.XY, (513, 106), (220, 600), (240, 700)

    class Clock:
        t = 0.0

    def fake_sleep(sec, abort=None):
        if abort and abort():
            raise stepexec.Aborted()
        Clock.t += max(0.0, sec)
        if abort and abort():
            raise stepexec.Aborted()
    real = (stepexec.time, stepexec._sleep, closebtn.find_all)
    stepexec.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: fake_sleep(s))
    stepexec._sleep = fake_sleep
    found = {}                                             # bộ nhận nút X THẬT, nhớ theo nội dung ảnh (máy giả chụp lại cùng một hình rất nhiều lần)

    def find_all(img):
        key = hash(img.tobytes())
        if key not in found:
            found[key] = real[2](img)
        return found[key]
    closebtn.find_all = find_all

    def run(steps, on=True, abort=None, prep=None, **kw):
        """Trả (game, nav, kết quả run_steps hoặc «Aborted», số giây)."""
        Clock.t = 0.0
        g = ChainGame(Clock, **kw)
        nv = ChainNav(g)
        if prep:
            prep(nv, g)
        with stepexec.banners_on(nv) if on else contextlib.nullcontext():
            try:
                r = stepexec.run_steps(nv, steps, {}, abort=(lambda: abort(g)) if abort else None)
            except stepexec.Aborted:
                r = "Aborted"
        return g, nv, r, Clock.t
    near = BannerGame.near
    try:
        # (1) 1 / 3 / 6 banner nối nhau rồi tới «Shop»
        for n in (1, 3, 6):
            g, nv, r, sec = run(SHOP, banners=["x"] * n)
            ok(r[0] is True and near(g.taps, [X] * n + [S]) and r[3] is True and nv.banners_closed == n and nv.banner_taps == n
               and sum("đã bấm nút X" in m for m in nv.notes) == n,
               "%d banner nối nhau (nút X cùng một chỗ) → đóng từng cái rồi bấm «Shop»" % n, (r, g.taps, nv.notes))
            # mỗi banner: ~3 s nhận ra + nhìn hai lần + 6 s đưa con trỏ — không chờ hết 10 giây của bước rồi mới xét
            ok(sec / (n + 1) < 13, "… không chờ hết 10 giây mỗi banner (%d banner: %.0f giây máy giả)" % (n, sec), sec)
        g, nv, r, _ = run(SHOP, banners=["x", "continue", "x", "continue"])
        ok(r[0] is True and near(g.taps, [X, C, X, C, S]), "banner có nút X xen banner chỉ có «Continue» → đóng hết rồi bấm «Shop»", (r, g.taps, nv.notes))
        # (2) các bước SAU «Shop» dùng chung: banner bật lên trong cửa hàng / ở trang danh sách coin
        g, nv, r, _ = run(REST, banners=["x"] * 3, later={"shop": ["x"] * 3, "list": ["x", "continue", "x"]})
        ok(r[0] is True and near(g.taps, [X] * 3 + [S] + [X] * 3 + [Y] + [X, C, X]) and g.base == "list",
           "banner bật lên trước «You can purchase» và trước «Terms of Use» → đóng tới khi thấy chữ của bước đó", (r, g.taps, nv.notes))
        # (3) cú bấm «Shop» rơi vào banner, sau nó còn 2 banner nữa; bấm lại «Shop» thì cửa hàng cũng có banner
        g, nv, r, _ = run(REST, banners=["x"] * 3, swallow=True, later={"shop": ["x"] * 3})
        ok(r[0] is True and near(g.taps, [S] + [X] * 3 + [S] + [X] * 3 + [Y]) and sum("làm lại bước 1 " in m for m in nv.notes) == 1,
           "cú bấm «Shop» rơi vào banner → đóng 3 banner → bấm lại «Shop» MỘT lần → đóng tiếp banner của cửa hàng → đi tiếp", (r, g.taps, nv.notes))
        # (4) bấm X không ăn: 2 lần đầu bị bỏ qua thì bấm tiếp; không bao giờ đóng → 3 lần rồi dừng, không bấm lại bước trước
        g, nv, r, _ = run(SHOP, banners=[{"eat": 2}, "x", {"eat": 1}])
        ok(r[0] is True and near(g.taps, [X] * 6 + [S]), "vài cú bấm X không ăn → bấm lại CHÍNH banner đó, đếm riêng từng banner", (r, g.taps, nv.notes))
        im1 = ChainGame(Clock, banners=["x"]).image()
        im2 = im1.copy()
        cv2.putText(im2, "Piemonte BN", (110, 135), cv2.FONT_HERSHEY_SIMPLEX, 1.9, (255, 255, 255), 6, cv2.LINE_AA)       # cùng khuôn, chỉ khác TÊN
        same = lambda a, b: closebtn.same_except(a, b, X, 50, closebtn.STUCK_DIFF, closebtn.STUCK_SAME)
        ok(same(im1, im1.copy()) and not same(im1, im2), "hai banner cùng khuôn chỉ khác tên → là HAI banner (không tính là «bấm không đóng»)")
        for k in (0, 2):
            g, nv, r, sec = run(REST, later={"shop": ["x"] * k + [{"eat": -1}]})
            ok(r[0] is False and r[2] == 1 and near(g.taps, [S] + [X] * (k + stepexec.BANNER_STUCK)) and "3 lần mà màn hình không đổi" in r[1]
               and "chờ 8s không thấy chữ «You can purchase»" in r[1] and nv.banners_closed == k and sec < stepexec.BANNER_TIME,
               "banner thứ %d bấm X không đóng → 3 lần rồi dừng, lời báo nói rõ" % (k + 1), (r, g.taps, nv.notes, sec))
        # (5) banner TỰ biến mất
        g, nv, r, _ = run(SHOP, banners=[{"until": 2.0}], ready=5.0)
        ok(r[0] is True and g.taps == [S], "thấy nút X vài lần nhìn rồi banner tự đi, «Shop» hiện ở giây thứ 5 → không bấm X lần nào", (r, g.taps, nv.notes))
        g, nv, r, _ = run(SHOP, banners=[{"until": 5.0}], ready=11.0)
        ok(r[0] is True and g.taps == [S], "đã thôi chờ sớm vì banner mà lúc định đóng thì nó tự đi → bước được chờ lại ĐỦ giờ, không hỏng sớm", (r, g.taps, nv.notes))
        g, nv, r, sec = run(SHOP, banners=[{"until": 5.0}], ready=9999)
        ok(r[0] is False and g.taps == [] and r[3] is False and "chờ 10s không thấy chữ «Shop»" in r[1] and 14 <= sec <= 25,
           "… và «Shop» không bao giờ hiện → hỏng như thường sau đủ 10 giây, không bấm gì", (r, g.taps, sec))
        g, nv, r, _ = run(SHOP, banners=[{"until": 9.0}, "x"])
        ok(r[0] is True and near(g.taps, [X, S]), "banner tự đi đúng lúc con trỏ đang tới, banner kế thay chỗ → nhận đúng nút X rồi mới bấm", (r, g.taps, nv.notes))
        # (6) màn đang tải (không X, không «Continue») không bao giờ bị coi là banner
        g, nv, r, sec = run(SHOP, ready=9.0)
        ok(r[0] is True and g.taps == [S] and nv.banner_t0 is None and nv.notes == [], "màn đang tải 9 giây → chờ như thường rồi bấm «Shop», không đụng gì", (r, g.taps, nv.notes))
        base = run(SHOP, on=False, ready=9999)
        g, nv, r, sec = run(SHOP, ready=9999)
        ok(r[0] is False and r[1] == base[2][1] and g.taps == [] and r[3] is False and sec - base[3] < 3,
           "tải mãi không xong → hỏng y như lúc chưa bật tự đóng banner (cùng lời báo, không bấm gì)", (r, base[2], sec, base[3]))
        # (7) banner bật ra KHÔNG DỨT → dừng theo tổng thời gian của bước
        g, nv, r, sec = run(SHOP, banners=["x"], endless=True)
        ok(r[0] is False and "quá 180 giây" in r[1] and "không thấy chữ «Shop»" in r[1] and near(g.taps, [X] * len(g.taps)) and 6 < len(g.taps) < 30
           and stepexec.BANNER_TIME <= sec <= stepexec.BANNER_TIME + 40, "banner bật ra không dứt → thôi sau 180 giây, báo rõ (không lặp vô hạn)", (r, len(g.taps), sec))
        g, nv, r, _ = run([dict(by["Shop"], text="Epic 30", timeout=60, optional=True), by["Shop"]], banners=["x"] * 17)
        ok(nv.banner_taps < 17 and r[0] is True and g.taps[-1] == S, "bước mới thì tính giờ lại từ đầu (sổ banner là của TỪNG bước)", (r, len(g.taps), nv.banner_taps))
        # (8) giai đoạn MUA: không bấm, không thôi chờ sớm — y như chưa có lớp này
        for name, prep in (("nav.buying", lambda nv, g: setattr(nv, "buying", True)), ("careful_ocr", lambda nv, g: setattr(nv.e, "careful", True))):
            off = run(SHOP, on=False, prep=prep, banners=["x"] * 3)
            g, nv, r, sec = run(SHOP, prep=prep, banners=["x"] * 3)
            ok(r == off[2] and r[0] is False and g.taps == [] and sec == off[3] and nv.banner_taps == 0 and nv.banner_t0 is None,
               "giai đoạn mua (%s): không bấm banner nào, thời gian chờ + lời báo y nguyên" % name, (r, off[2], g.taps, sec, off[3]))
        # … bước «chờ chữ» / «bấm chữ» ở chặng không bật, và ở giai đoạn mua dù lỡ bật: số lần CHỤP y như chạy thẳng exec_step (không có lớp canh)
        for st in (by["Shop"], by["Terms of Use"]):
            shots = []
            for how in ("exec_step", "tắt", "buying", "careful"):
                cnt = [0]

                def prep(nv, g, how=how, cnt=cnt):
                    g.on_shot = lambda g: cnt.__setitem__(0, cnt[0] + 1)
                    nv.buying, nv.e.careful = how == "buying", how == "careful"
                if how == "exec_step":
                    Clock.t = 0.0
                    g = ChainGame(Clock, banners=["x"] * 3)
                    nv = ChainNav(g)
                    prep(nv, g)
                    stepexec.exec_step(nv, st, {})
                else:
                    g, nv, r, _ = run([st], on=how != "tắt", prep=prep, banners=["x"] * 3)
                shots.append((cnt[0], len(g.taps)))
            ok(shots == [shots[0]] * 4 and shots[0][0] > 3 and shots[0][1] == 0,
               "ngoài chặng vào gói / ở giai đoạn mua: bước %s không chụp thêm ảnh nào, không bấm gì" % st["type"], shots)
        g, nv, r, _ = run(SHOP, on=False, banners=["x"] * 3)
        ok(r[0] is False and g.taps == [] and nv._banner_cut is False, "chặng không bật tự đóng banner → không bấm, không thôi chờ sớm", (r, g.taps))
        # (9) bấm Dừng giữa chừng
        g, nv, r, _ = run(SHOP, banners=["x"] * 6, abort=lambda g: len(g.taps) >= 2)
        ok(r == "Aborted" and near(g.taps, [X] * 2), "bấm Dừng sau banner thứ 2 → dừng ngay, không bấm thêm", (r, g.taps))
        stops = []
        for shot in range(1, 9):                           # Dừng đúng lúc chụp ảnh thứ `shot`: 1–4 đang chờ chữ, 5–6 đang nhận nút, 7 con trỏ đang tới nút
            seen = [0]
            g, nv, r, _ = run(SHOP, banners=["x"] * 2, abort=lambda g: seen[0] >= shot,
                              prep=lambda nv, g: setattr(g, "on_shot", lambda g: seen.__setitem__(0, seen[0] + 1)))
            stops.append((r, len(g.taps)))
        ok(all(r == "Aborted" for r, _ in stops) and [n for _, n in stops[:6]] == [0] * 6 and all(n <= 1 for _, n in stops),
           "bấm Dừng ở bất cứ lần nhìn nào → dừng; trước khi con trỏ đi thì không có cú bấm nào", stops)
        # (10) bước có `else_key`: «không thấy chữ» là lúc nhấn phím → không thôi chờ sớm
        t = dict(by["Shop"], else_key="esc")
        g, nv, r, sec = run([t], banners=["x"])
        ok(r[0] is True and g.taps == [] and sec >= 10, "bước có phím thay thế → vẫn chờ đủ giờ rồi mới nhấn phím như cũ", (r, g.taps, sec))
        # (11) kiểm màn hình theo ảnh mẫu (screen_gate): 6 banner cũng đóng hết (không dính trần 4 lần của luật)
        real_sc = (screencheck.wants_check, screencheck.score, screencheck.describe)
        try:
            screencheck.wants_check = lambda st: bool(st.get("screen"))
            screencheck.score = lambda ref, img, lines: {"ok": any(l["text"] == "Shop" for l in lines)}
            screencheck.describe = lambda sc: "màn hình khác ảnh mẫu"
            g, nv, r, _ = run([dict(by["Shop"], screen={"x": 1})], banners=["x"] * 6)
        finally:
            screencheck.wants_check, screencheck.score, screencheck.describe = real_sc
        ok(r[0] is True and near(g.taps, [X] * 6 + [S]), "bước có ảnh mẫu bị 6 banner che → đóng hết rồi mới làm bước", (r, g.taps, nv.notes))
        # (12) bước «nếu thấy…» chờ «Shop» tới hết chặng — dữ liệu ĐANG CÀI (còn khai riêng «Limited Draw») và dữ liệu mới, thời gian chờ cũ và 180 giây
        LD, B, O = {"say": "Limited Draw: 150/150"}, (667, 560), {"kind": "box"}
        for name, data, wait in (("cũ", olds, 60), ("mới", navs, 60), ("cũ", olds, 180), ("mới", navs, 180)):
            tag = "[dữ liệu %s, chờ %d giây] " % (name, wait)
            steps = [dict(st) for st in data[until:]]
            steps[0]["timeout"] = wait
            for n in (1, 3, 5):
                g, nv, r, sec = run(steps, banners=[LD] * n, ready=6)
                ok(r[0] is True and near(g.taps, [X] * n + [S, Y]) and g.base == "list" and r[3] is True and sec < 60 + 14 * n,
                   tag + "%d «Limited Draw» nối nhau → đóng hết, vào tới danh sách coin" % n, (r, g.taps, nv.notes, sec))
            # banner trượt vào muộn, lúc bước chờ «Shop» đã xong
            late = {"done": False}

            def slide(g, late=late):
                if not late["done"] and g.base == "menu" and g.clock.t > 9:
                    late["done"], g.banners = True, g.make([LD] * 3)
            late["done"] = False
            g, nv, r, sec = run(steps, prep=lambda nv, g: setattr(g, "on_shot", slide))
            ok(r[0] is True and near(g.taps, [X] * 3 + [S, Y]), tag + "3 «Limited Draw» trượt vào SAU khi đã thấy «Shop» → đóng hết rồi bấm «Shop»", (r, g.taps, nv.notes))
            g, nv, r, sec = run(steps, banners=["x", LD, "x", LD, LD, LD, "continue"])
            ok(r[0] is True and near(g.taps, [X] * 6 + [C, S, Y]) and sec < 180, tag + "banner lạ xen «Limited Draw» che ngay từ đầu → đóng hết", (r, g.taps, nv.notes, sec))
            g, nv, r, sec = run(steps[:1], banners=["x"])
            ok(r[0] is True and near(g.taps, [X]) and sec < 30 and nv.banners_closed == 1 and r[3] is True and any("đã bấm nút X" in m and "canh tiếp" in m for m in nv.notes),
               tag + "banner lạ che «Shop» từ đầu → đóng ngay trong lúc chờ, không ngồi hết %d giây" % wait, (r, g.taps, nv.notes, sec))
            g, nv, r, sec = run(steps, banners=[{"say": "Winter Campaign 2027"}, "x", {"say": "Winter Campaign 2027"}])
            ok(r[0] is True and near(g.taps, [X] * 3 + [S, Y]) and sec < 90, tag + "banner có chữ «Campaign» mà không có nút «Continue» → đóng bằng X, không bị chắn tới hết giờ", (r, g.taps, nv.notes, sec))
            # trường hợp khai trong kịch bản vẫn được xét trước: bấm đúng nút của nó, không qua lớp tự đóng banner
            g, nv, r, sec = run(steps, banners=[{"kind": "continue", "say": "Login Bonus"}, {"kind": "continue", "say": "Campaign"}, dict(O, say="Previous Match Abandoned"),
                                                dict(O, say="Show Ad Rewards?", btn="Show")])
            ok(r[0] is True and near(g.taps, [C, C, B, B, S, Y]) and nv.notes == [], tag + "«Login Bonus» / «Campaign» / hộp đã khai → vẫn do trường hợp của kịch bản bấm", (r, g.taps, nv.notes))
            g, nv, r, sec = run(steps, banners=[{"kind": "continue", "say": "Campaign"}] * 4)
            ok(r[0] is True and near(g.taps, [C] * 4 + [S, Y]), tag + "4 «Campaign» nối nhau («Continue» là nút đóng banner) → qua hết", (r, g.taps, nv.notes))
            # trần của trường hợp KHÔNG phải banner giữ nguyên: 2 lần bấm rồi hỏng — kể cả khi hiện nối nhau
            for say, btn in (("Previous Match Abandoned", "OK"), ("Download Latest Data", "Download")):
                g, nv, r, sec = run(steps, banners=[dict(O, say=say, btn=btn, eat=-1)])
                ok(r[0] is False and near(g.taps, [B] * 2) and "2 lần mà vẫn còn thấy «%s»" % say in r[1] and nv.banner_taps == 0,
                   tag + "«%s» → «%s» không đóng → vẫn dừng sau 2 lần như cũ" % (say, btn), (r, g.taps, nv.notes))
            # … kể cả khi trên màn CÓ nút X: trường hợp «Sign Players» bấm toạ độ (667, 571), không phải nút X → không giao cho lớp đóng banner
            g, nv, r, sec = run(steps, banners=[{"say": "Sign Players", "eat": -1}])
            ok(r[0] is False and near(g.taps, [(667, 571)] * 2) and "2 lần mà vẫn còn thấy «Sign Players»" in r[1] and nv.banner_taps == 0,
               tag + "«Sign Players» không đóng, màn có nút X → vẫn dừng sau 2 lần như cũ", (r, g.taps, nv.notes))
            # banner không đóng được: có chốt dừng, không bấm mãi
            g, nv, r, sec = run(steps, banners=[dict(LD, eat=-1)])
            ok(r[0] is False and near(g.taps, [X] * len(g.taps)) and len(g.taps) <= 2 + 2 * stepexec.BANNER_STUCK and sec < 2 * wait + 60,
               tag + "«Limited Draw» bấm X mãi không đóng → dừng sau vài lần bấm", (r, g.taps, nv.notes, sec))
            g, nv, r, sec = run(steps, banners=[LD], endless=True)
            ok(r[0] is False and near(g.taps, [X] * len(g.taps)) and len(g.taps) < 60, tag + "banner bật ra không dứt → dừng theo tổng thời gian", (r, len(g.taps), sec))
            # màn đang tải lâu: không X, không «Continue» → không bấm gì
            load = min(wait, getattr(stepexec, "IF_TIMEOUT_MAX", 120)) - 10
            g, nv, r, sec = run(steps, ready=load)
            ok(r[0] is True and near(g.taps, [S, Y]) and nv.notes == [] and nv.banner_t0 is None, tag + "màn tải %d giây → chờ, không bấm gì" % load, (r, g.taps, nv.notes))
            g, nv, r, sec = run(steps[:1], ready=9999)
            off = run(steps[:1], on=False, ready=9999)
            ok(r[:2] == off[2][:2] and g.taps == [] and sec == off[3], tag + "tải mãi không xong → hết giờ y như lúc không bật tự đóng banner", (r, off[2], sec, off[3]))
            # giai đoạn mua / chặng không bật: y như cũ, cùng thời gian, không thêm cú bấm hay lần chụp nào
            for how in ("tắt", "buying", "careful"):
                res = []
                for on in (False, how != "tắt"):
                    cnt = [0]

                    def prep(nv, g, cnt=cnt):
                        g.on_shot = lambda g: cnt.__setitem__(0, cnt[0] + 1)
                        nv.buying, nv.e.careful = how == "buying", how == "careful"
                    for bs in ([LD] * 4, ["x"]):
                        g, nv, r, sec = run(steps[:1], on=on, prep=prep, banners=bs)
                        res.append((r, len(g.taps), cnt[0], sec, nv.banner_taps, nv.notes))
                ok(res[:2] == res[2:] and res[1][1] == 0 and res[0][4] == 0 and res[0][1] <= (2 if name == "cũ" else 0), tag + "chặng không bật / giai đoạn mua (%s) → y như cũ" % how, res)
            # bấm Dừng giữa chuỗi banner
            g, nv, r, _ = run(steps, banners=[LD] * 5, abort=lambda g: len(g.taps) >= 3)
            ok(r == "Aborted" and near(g.taps, [X] * 3), tag + "bấm Dừng sau banner thứ 3 → dừng ngay", (r, g.taps))
    finally:
        stepexec.time, stepexec._sleep, closebtn.find_all = real


class AlertGame:
    """Hộp iOS «Require password for additional purchases» KHÔNG nhận cú bấm của con trỏ (đo thật 2026-12-21), chỉ đóng bằng phím Enter.
    `enter_ok` False: phím cũng không ăn. `close_before_key`: hộp tự đóng ngay trước lần nhấn phím."""
    LINES = {"alert": ["Require password for additional purchases on this device?", "Always Require", "Require After 15 Minutes"],
             "done": ["Purchase Successful", "OK"]}

    def __init__(self, enter_ok=True, close_before_key=False, close_on_shot=None):
        self.screen, self.taps, self.keys, self.enter_ok, self.close_before_key = "alert", [], [], enter_ok, close_before_key
        self.close_on_shot, self.shots_after_tap = close_on_shot, 0     # hộp tự đóng ĐÚNG ở lần chụp thứ N sau cú bấm đầu
        self.pointer, self.ble, self.lock = None, True, threading.Lock()


class AlertNav:
    def __init__(self, g):
        self.g = g
        self.notes = []
        self.rule_log = self.notes.append

        class H:
            def send(_s, cmd, wait=0.5):
                if cmd == "click":
                    g.taps.append(g.pointer)               # cú bấm tới máy nhưng hộp thoại không nhận
                elif cmd.startswith("key "):
                    g.keys.append(cmd[4:])
                    if g.enter_ok and cmd == "key enter" and g.screen == "alert":
                        g.screen = "done"
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            def screenshot(_s):
                if g.taps and g.close_on_shot:
                    g.shots_after_tap += 1
                    if g.shots_after_tap == g.close_on_shot and g.screen == "alert":
                        g.screen = "done"
                if g.close_before_key and g.taps and g.screen == "alert" and len(g.taps) >= 1:
                    g.screen = "done"                      # hộp tự đóng sau lần bấm đầu (trước khi kịp nhấn phím)
                return np.zeros((80, 45, 3), dtype=np.uint8)

            def text_lines(_s, img=None):
                return [{"text": t, "x": 20, "y": 10 + 10 * i, "w": 20, "h": 6} for i, t in enumerate(AlertGame.LINES[g.screen])]

            def read_text(_s, img=None, **kw):
                return " ".join(AlertGame.LINES[g.screen])

            def find_text(_s, needle, img=None, **kw):
                n = norm_text(needle).replace(" ", "")
                for l in _s.text_lines():
                    if norm_text(l["text"]).replace(" ", "") == n:
                        return (l["x"], l["y"])
                return None
        self.h, self.e = H(), E()

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.miss = None
        self.g.pointer = (x, y)
        if verify is not None and not verify(self.e.screenshot()):
            self.miss = VANISHED
            return False
        if click:
            self.h.send("click")
        return True


def then_key_tests():
    print("== «Bấm không ăn thì nhấn phím» (then_key) — hộp iOS «Require password for…» không nhận cú bấm ==")
    real = (stepexec.LOOK_SETTLE, stepexec.IF_RECHECK, stepexec.IF_AFTER_TAP)
    stepexec.LOOK_SETTLE, stepexec.IF_RECHECK, stepexec.IF_AFTER_TAP = 0, 0.01, 0.01
    STEP = {"type": "tap_if", "timeout": 2, "until": "Purchase Successful",
            "cases": [{"text": "Require password for", "tap": "Always Require", "then_key": "enter"}]}
    try:
        g1 = AlertGame()
        nav1 = AlertNav(g1)
        nav1.buying = True                                 # giai đoạn mua: bấm lặp tối đa IF_REPEAT lần (lần 2 = phím)
        ok1, why1, acted1 = stepexec.exec_step(nav1, STEP, {})
        ok(ok1 is True and len(g1.taps) == 1 and g1.keys == ["enter"] and g1.screen == "done" and acted1 is True and "nhấn phím enter (bấm không ăn)" in why1,
           "hộp không nhận cú bấm: bấm «Always Require» một lần, vẫn còn → nhấn Enter (không bấm lần hai) → hộp đóng, bước xong", (ok1, why1, g1.taps, g1.keys))
        g2 = AlertGame()
        ok2, why2, _ = stepexec.exec_step(AlertNav(g2), dict(STEP, cases=[{"text": "Require password for", "tap": "Always Require"}]), {})
        ok(ok2 is False and g2.keys == [] and len(g2.taps) == 2 and "không đóng" in why2,
           "không khai then_key → như cũ: bấm 2 lần, báo «hộp thoại không đóng», không nhấn phím nào", (ok2, why2, g2.taps, g2.keys))
        g3 = AlertGame(enter_ok=False)
        nav3 = AlertNav(g3)
        nav3.buying = True
        ok3, why3, _ = stepexec.exec_step(nav3, STEP, {})
        ok(ok3 is False and g3.keys == ["enter"] and len(g3.taps) == 1 and "không đóng" in why3 and "1 lần rồi nhấn phím enter 1 lần" in why3,
           "phím cũng không ăn → báo hỏng (không nhấn / bấm thêm) — giai đoạn mua: tối đa 2 lần", (ok3, why3, g3.taps, g3.keys))
        g4 = AlertGame(close_before_key=True)
        ok4, why4, _ = stepexec.exec_step(AlertNav(g4), STEP, {})
        ok(ok4 is True and g4.keys == [], "hộp tự đóng trước lần làm lại → KHÔNG nhấn phím (phím rơi vào màn hình khác là thao tác lạ)", (ok4, why4, g4.keys))
        # hộp tự đóng ĐÚNG lúc lần «nhìn lại ngay trước khi nhấn phím» (sau mọi lần kiểm cũ) → không nhấn phím. Tìm lần chụp đó: chạy với N
        # tăng dần, lần đầu tiên mà hộp đóng sau lần kiểm cũ (bước vẫn tới nhánh phím) thì đúng là lần nhìn mới chặn lại.
        probe = []
        for n in range(1, 9):
            gn = AlertGame(close_on_shot=n)
            navn = AlertNav(gn)
            navn.buying = True
            okn, whyn, _ = stepexec.exec_step(navn, STEP, {})
            probe.append((n, okn, list(gn.keys)))
        fresh = [p for p in probe if p[1] is True and p[2] == []]
        late = [p for p in probe if p[2] == ["enter"]]
        ok(fresh and late and max(p[0] for p in fresh) + 1 == min(p[0] for p in late),
           "hộp đóng ở bất kỳ lần nhìn nào TRƯỚC khi nhấn (kể cả lần nhìn lại ngay trước phím) → không nhấn; đóng sau đó mới nhấn", probe)
        for bad in ({"text": "A", "key": "esc", "then_key": "enter"}, {"text": "A", "tap": "B", "then_key": "f5"}):
            try:
                stepexec.if_cases({"type": "tap_if", "cases": [bad]}, {})
                ok(False, "then_key sai phải bị từ chối", bad)
            except stepexec.ConfigError:
                ok(True, "then_key sai (đi với «nhấn phím» / phím lạ) → lỗi cấu hình: %s" % bad)
        ok(stepexec.if_cases({"type": "tap_if", "text": "A", "tap": "B", "then_key": "enter"}, {})[0]["then_key"] == "enter"
           and "bấm không ăn thì nhấn phím enter" in stepexec.describe({"type": "tap_if", "text": "A", "tap": "B", "then_key": "enter"}),
           "bước một trường hợp cũng nhận then_key; câu mô tả ghi rõ")
    finally:
        stepexec.LOOK_SETTLE, stepexec.IF_RECHECK, stepexec.IF_AFTER_TAP = real


class AbandonGame(RuleGame):
    """Màn tiêu đề eFootball bị che bởi hộp «Previous Match Abandoned» (đơn thật 74: khách đang đá dở trận trên máy của họ) — nút «OK»."""
    SCREENS = {"abandon": ["Previous Match Abandoned", "Unable to return to match. You have been handed a loss.", "OK",
                           "©2026 Konami Digital Entertainment"],
               "title": ["©2026 Konami Digital Entertainment", "Tap to Start"],
               "other_ok": ["Konami Digital Entertainment", "Some Notice", "OK"]}
    FLOW = {("abandon", "ok"): "title"}


def abandon_tests():
    """Đơn thật 74 (2026-12-22): sau khi đăng nhập, vào game hiện «Previous Match Abandoned» → máy không đi tiếp, hỏng 2 đơn, tự dừng."""
    print("== Hộp «Previous Match Abandoned» (đơn thật 74) ==")
    real_settle = stepexec.LOOK_SETTLE
    stepexec.LOOK_SETTLE = 0
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    nav_steps = d["orders"]["steps"]["nav"]
    try:
        g = AbandonGame("abandon")
        nv = RuleNav(g)
        ok_, why, acted = stepexec.exec_step(nv, nav_steps[1], {})            # bước «nếu thấy chữ…» chờ màn tiêu đề của kịch bản mặc định
        ok(ok_ and g.taps == ["ok"] and g.screen == "title", "chặng vào gói (kịch bản mặc định): thấy «Previous Match Abandoned» → bấm «OK» → về màn "
           "tiêu đề", (ok_, why, g.taps, g.screen))
        g2 = AbandonGame("abandon")
        ok_, why, acted = stepexec.exec_step(RuleNav(g2), dict(nav_steps[4], timeout=2), {})
        ok(g2.taps == ["ok"], "…cả ở bước chờ «Shop» sau khi bấm vào game", (ok_, why, g2.taps))
        # luật luôn bật (đoạn mở game / kiểm game trước khi nhận đơn): chỉ bấm «OK» khi CÓ chữ «Previous Match Abandoned»
        rules = d["rules"]
        g3 = AbandonGame("abandon")
        n3 = RuleNav(g3, rules)
        fired, note = stepexec.apply_rules(n3)
        g4 = AbandonGame("other_ok")
        fired4, _ = stepexec.apply_rules(RuleNav(g4, rules))
        g5 = AbandonGame("abandon")
        n5 = RuleNav(g5, rules)
        n5.buying = True
        fired5, _ = stepexec.apply_rules(n5)
        ok(fired and g3.taps == ["ok"] and not fired4 and g4.taps == [] and not fired5 and g5.taps == [],
           "luật luôn bật của kịch bản mặc định: thấy «Previous Match Abandoned» → bấm «OK»; chỉ có nút «OK» (hộp khác) → không bấm; giai đoạn MUA "
           "→ không bấm", (fired, note, g3.taps, fired4, g4.taps, fired5, g5.taps))
        ok(len(stepexec.compile_rules(rules)) == len(rules) <= 12, "luật mặc định hợp lệ (đủ chỗ: tối đa 12 luật)", len(rules))
    finally:
        stepexec.LOOK_SETTLE = real_settle


class PurposeNav:
    """Hộp «Purpose of Data Processing for Digital Advertising» dựng theo ĐÚNG hình học ảnh thật (chủ dự án chụp, đưa về 1334×750): hộp trắng
    x 145–1190 · y 80–612, tiêu đề CỐ ĐỊNH ở đầu hộp (y 110); nội dung dài — phải lướt lên `need` lần trong hộp mới tới cuối: ô tích (khung
    vuông viền xám ~40 px ở x 335–375 · y 257–295, nền trắng) + chữ «I consent to the display of personalized» VẼ thật từ x ≈ 392 (chữ hoa
    ~26 px), nút «Refusal» / «Consent» (XÁM — chỉ ăn khi đã tích). Bộ đọc chữ giả đọc dòng ô tích như RapidOCR trên ảnh thật: GỘP ô vào dòng
    → «O I consent…», mép trái dòng x ≈ 327, cao 51 (`prefix=False`: dòng không có «O», bắt đầu ở chữ; `lh`: chiều cao dòng khác — bộ đọc
    khung sát; `stuck`: bộ đọc dính chữ «displayof»).
    `eats`: ô ăn ở lần bấm thứ mấy (None = không bao giờ); `late`: dấu tích hiện chậm (ảnh chỉ đổi sau chừng này lần chụp); `consent_dead`:
    bấm «Consent» không ăn; `nobox`: không có ô tích; `ring`: thay ô bằng một vòng bầu dục cỡ ô (chữ «O» to / nút tròn); `twobox`: thêm ô thứ
    hai bên trái; `midbox`: (không có ô đầu dòng) một khung vuông nằm SAU chữ «I»; `prechecked`: ô đã tích sẵn lúc vào; `box_follows` /
    `button_follows` = False: lúc đã tích, ruột ô / nút «Consent» KHÔNG đổi trên ảnh (chỉ cái còn lại đổi). Lướt ra ngoài hộp → không cuộn."""
    BOX = (145, 145, 1190, 612)                  # vùng nội dung của hộp (dưới thanh tiêu đề)
    CHECK = (335, 257, 375, 295)                 # ô tích (x0, y0, x1, y1)

    def __init__(self, need=3, eats=1, late=0, consent_dead=False, prefix=True, nobox=False, ring=False, twobox=False, midbox=False,
                 prechecked=False, box_follows=True, button_follows=True, lh=None, stuck=False, thin=False, smallsq=False):
        self.need, self.eats, self.scrolled, self.closed, self.checked = need, eats, 0, False, prechecked
        self.late, self.pending, self.shown, self.consent_dead = late, 0, prechecked, consent_dead
        self.prefix, self.nobox, self.ring, self.twobox, self.midbox = prefix, nobox or ring or midbox, ring, twobox, midbox
        self.box_follows, self.button_follows, self.lh, self.stuck, self.thin, self.smallsq = box_follows, button_follows, lh, stuck, thin, smallsq
        self.taps, self.swipes, self.outside, self.box_taps = [], [], [], 0
        self.pointer, self.buying = None, False
        nv = self

        class H:
            def send(_s, cmd, wait=0.5):
                if cmd == "click" and nv.pointer is not None:
                    nv.click(*nv.pointer)
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            careful = False

            def screenshot(_s):
                import cv2
                img = np.full((750, 1334, 3), 60, dtype=np.uint8)            # nền game tối
                if nv.pending > 0:                          # dấu tích hiện chậm: ảnh còn trạng thái cũ thêm vài lần chụp
                    nv.pending -= 1
                else:
                    nv.shown = nv.checked
                if nv.closed:
                    return img
                img[80:612, 145:1190] = 250                                     # hộp trắng
                if nv.scrolled >= nv.need:
                    x0, y0, x1, y1 = nv.CHECK
                    gray, blue = (170, 170, 170), (230, 120, 20)
                    if not nv.nobox:
                        # khung ô tích viền xám BO GÓC như ô thật (diện tích trong đường viền / khung ≈ 0,87 — ảnh thật 0,867)
                        rr = 15
                        for (ex, ey, a0) in ((x0 + rr, y0 + rr, 180), (x1 - rr, y0 + rr, 270), (x1 - rr, y1 - rr, 0), (x0 + rr, y1 - rr, 90)):
                            cv2.ellipse(img, (ex, ey), (rr, rr), 0, a0, a0 + 90, gray, 3, cv2.LINE_AA)
                        for (a_, b_) in (((x0 + rr, y0), (x1 - rr, y0)), ((x0 + rr, y1), (x1 - rr, y1)), ((x0, y0 + rr), (x0, y1 - rr)),
                                         ((x1, y0 + rr), (x1, y1 - rr))):
                            cv2.line(img, a_, b_, gray, 3, cv2.LINE_AA)
                        if nv.shown and nv.box_follows:
                            if nv.thin:                                                  # đã tích: dấu tích MẢNH 2 px
                                cv2.polylines(img, [np.array([[x0 + 10, y0 + 20], [x0 + 17, y0 + 28], [x0 + 30, y0 + 11]])], False, (40, 40, 40), 2)
                            else:
                                cv2.rectangle(img, (x0 + 4, y0 + 4), (x1 - 4, y1 - 4), blue, -1)    # đã tích: ruột xanh
                    if nv.ring:
                        cv2.ellipse(img, ((x0 + x1) // 2, (y0 + y1) // 2), (17, 20), 0, 0, 360, gray, 3)
                    if nv.twobox:
                        cv2.rectangle(img, (x0 - 55, y0), (x1 - 55, y1), gray, 3)
                    if nv.midbox:
                        cv2.rectangle(img, (410, y0), (450, y1), gray, 3)
                    if nv.smallsq:                                                   # hình vuông NHỎ cỡ chữ (18 px) ở chỗ ô — không phải ô tích
                        cv2.rectangle(img, (345, 267), (363, 285), gray, 2)
                    cv2.putText(img, "I consent to the display of personalized" if not nv.midbox else "I        consent to the display",
                                (392, 289), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (70, 70, 70), 2)
                    img[515:553, 700:830] = blue if (nv.shown and nv.button_follows) else 210    # «Consent»: xám tới khi đã tích
                return img

            def text_lines(_s, img=None):
                return [{"text": t, "x": x, "y": y, "w": w, "h": h} for t, x, y, w, h in nv.lines()]

            def read_text(_s, img=None, **kw):
                return " ".join(t for t, *_r in nv.lines())

            def find_text(_s, needle, img=None, **kw):
                n = norm_text(needle).replace(" ", "")
                for t, x, y, *_r in nv.lines():
                    if n and n in norm_text(t).replace(" ", ""):
                        return (x, y)
                return None
        self.h, self.e = H(), E()

    def lines(self):
        bg = [("©2026 Konami Digital Entertainment", 980, 685, 340, 30)]
        if self.closed:
            return bg + [("Tap to Start", 667, 600, 160, 30)]
        body = [("Purpose of Data Processing for Digital Advertising", 666, 110, 804, 44)]
        if self.scrolled < self.need:
            body.append(("We process certain personal data to deliver (part %d)" % self.scrolled, 661, 384, 734, 43))
        else:
            words = "I consent to the displayof personalized" if self.stuck else "I consent to the display of personalized"
            if self.prefix:
                body.append(("O " + words, 674, 276, 693, self.lh or 51))
            else:
                body.append((words, 702, 276, 630, self.lh or 46))
            body += [("ads.", 421, 330, 70, 40), ("If you do not consent, no ads will be", 677, 384, 585, 41),
                     ("Refusal", 571, 533, 123, 42), ("Consent", 765, 534, 131, 42)]
        return bg + body

    def click(self, x, y, label):
        x0, y0, x1, y1 = self.CHECK
        if not self.nobox and self.scrolled >= self.need and x0 <= x <= x1 and y0 <= y <= y1:
            self.box_taps += 1
            self.taps.append("box")
            if self.eats is not None and self.box_taps >= self.eats:
                self.checked = not self.checked              # ô tích thật: bấm lần nữa là GỠ tích
                self.pending = self.late
            return
        lab = norm_text(label).replace(" ", "")
        self.taps.append(lab or "(%d,%d)" % (x, y))
        if lab == "consent" and self.checked and not self.consent_dead:
            self.closed = True
        elif lab == "refusal":
            self.closed = True

    def swipe(self, x1, y1, x2, y2):
        self.swipes.append((x1, y1, x2, y2))
        bx0, by0, bx1, by1 = self.BOX
        inside = all(bx0 <= x <= bx1 for x in (x1, x2)) and all(by0 <= y <= by1 for y in (y1, y2))
        if not inside:
            self.outside.append((x1, y1, x2, y2))
        elif not self.closed and y2 < y1:
            self.scrolled += 1
        return True

    def tap_at(self, x, y, click=True, verify=None, **kw):
        if verify is not None and not verify(self.e.screenshot()):
            self.miss = VANISHED
            return False
        line = next((l for l in self.e.text_lines() if (int(l["x"]), int(l["y"])) == (x, y)), None)
        self.pointer = (x, y, line["text"] if line else "")
        if click:
            self.h.send("click")
        return True


def purpose_tests():
    """Hộp «Purpose of Data Processing for Digital Advertising» (chủ dự án chốt 2026-12-22): lướt TRONG hộp tới cuối, TÍCH ô bên trái «I
    consent to the display of personalized…» (nhìn lại — chỉ đi tiếp khi màn hình đổi; không ăn thì bấm lại tối đa `tap_retry` lần), rồi bấm
    «Consent»; KHÔNG bấm «Refusal»; không bao giờ ở giai đoạn mua."""
    print("== Hộp «Purpose of Data Processing…»: lướt, tích ô «I consent…», bấm «Consent» ==")
    import store
    real_settle = stepexec.LOOK_SETTLE
    stepexec.LOOK_SETTLE = 0
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    nav_steps = d["orders"]["steps"]["nav"]
    try:
        nv = PurposeNav(3)
        ok_, why, acted = stepexec.exec_step(nv, nav_steps[1], {})          # bước «nếu thấy chữ…» chờ màn tiêu đề của kịch bản mặc định
        ok(ok_ and nv.closed and nv.taps == ["box", "consent"] and len(nv.swipes) == 3 and not nv.outside,
           "chặng vào gói (kịch bản mặc định): hộp cần 3 lần lướt → lướt 3 lần TRONG hộp, tích ô «I consent…», bấm «Consent»; không bấm «Refusal», "
           "không lướt ra nền game", (ok_, why, nv.taps, nv.swipes, nv.outside))
        n4 = PurposeNav(2, eats=4)
        ok_, why, _ = stepexec.exec_step(n4, dict(nav_steps[4], timeout=2), {})
        ok(n4.closed and n4.taps == ["box"] * 4 + ["consent"], "ô tích ăn ở lần bấm thứ 4 (bấm lại 3 lần, mỗi lần nhìn lại) → rồi mới bấm «Consent» "
           "(cả ở bước chờ «Shop»)", (ok_, why, n4.taps))
        nn = PurposeNav(3, eats=None)
        ok_, why, _ = stepexec.exec_step(nn, nav_steps[1], {})
        ok(not ok_ and nn.taps == ["box"] * 4 and not nn.closed and "4 lần" in why and "Refusal" not in why,
           "ô tích KHÔNG BAO GIỜ ăn → bấm 4 lần rồi thôi: không bấm «Consent» (đang xám), không bấm «Refusal», bước hỏng có lý do rõ", (why, nn.taps))
        nl = PurposeNav(3, late=1)
        ok_, why, _ = stepexec.exec_step(nl, nav_steps[1], {})
        ok(ok_ and nl.taps == ["box", "consent"] and nl.closed,
           "dấu tích hiện CHẬM (lần nhìn đầu chưa thấy) → nhìn thêm rồi mới quyết, KHÔNG bấm lại (bấm lại là gỡ tích) → bấm «Consent»", (why, nl.taps))
        nl2 = PurposeNav(3, late=2)
        ok_, why, _ = stepexec.exec_step(nl2, nav_steps[1], {})
        ok(not ok_ and not nl2.closed and "vẫn còn" in why and "refusal" not in nl2.taps,
           "dấu tích hiện chậm hơn cả lần nhìn thêm (bấm lại thành GỠ tích, «Consent» còn xám) → hộp không đóng → bước HỎNG, không báo «xong»",
           (why, nl2.taps))
        nd = PurposeNav(3, consent_dead=True)
        ok_, why, _ = stepexec.exec_step(nd, nav_steps[1], {})
        ok(not ok_ and nd.taps == ["box", "consent"] and not nd.closed and "vẫn còn" in why,
           "bấm «Consent» mà hộp không đóng → bước HỎNG, lý do rõ (không báo «xong» khi hộp còn)", (ok_, why, nd.taps))
        # ô tích tìm BẰNG HÌNH (ảnh dựng theo hình học ảnh thật, có chữ thật bên phải ô): bộ đọc gộp ô vào dòng «O I consent…» (mép trái dòng
        # TRƯỚC ô) / dòng không có «O» / dòng khung sát (cao 34) → điểm bấm vẫn nằm TRONG ô; các hình không phải ô → không trả chỗ bấm
        def find(**kw):
            sn = PurposeNav(0, **kw)
            line = next(l for l in sn.e.text_lines() if "consent to the display" in l["text"])
            return stepexec.find_checkbox(sn.e.screenshot(), line)
        x0, y0, x1, y1 = PurposeNav.CHECK
        pts = [(kw, find(**kw)) for kw in ({}, {"prefix": False}, {"lh": 34}, {"prefix": False, "lh": 34})]
        ok(all(r[0] and x0 <= r[0][0] <= x1 and y0 <= r[0][1] <= y1 for _kw, r in pts),
           "ô tích tìm bằng hình: dòng «O I consent…» (bộ đọc gộp ô — mép trái dòng x≈327, ô thật x 335–375), dòng không có «O», dòng khung sát "
           "→ bấm TRONG ô", pts)
        neg = {k: find(**kw) for k, kw in (("không có ô", {"nobox": True}), ("vòng bầu dục cỡ ô (chữ «O» to / nút tròn)", {"ring": True}),
                                           ("hình vuông nhỏ cỡ chữ ở chỗ ô", {"nobox": True, "smallsq": True}),
                                           ("hai ô", {"twobox": True}), ("khung vuông sau chữ «I»", {"prefix": False, "midbox": True}),
                                           ("ô đã tích sẵn", {"prechecked": True}))}
        ok(all(r[0] is None for r in neg.values()) and "2 ô" in neg["hai ô"][1] and "đầu dòng" in neg["khung vuông sau chữ «I»"][1]
           and "tích sẵn" in neg["ô đã tích sẵn"][1],
           "không có ô / chỉ có vòng tròn cỡ ô / hai ô / khung vuông không đứng đầu dòng / ô đã tích sẵn → KHÔNG trả chỗ bấm, lý do riêng", neg)
        for kw, what in (({"nobox": True}, "không có ô"), ({"ring": True}, "chỉ có vòng tròn cỡ ô")):
            nx = PurposeNav(3, **kw)
            ok_, why, _ = stepexec.exec_step(nx, nav_steps[1], {})
            ok(not ok_ and nx.taps == [] and "không tìm thấy chắc chắn ô tích" in why,
               "%s → bước HỎNG, không bấm đoán, không bấm «Consent» / «Refusal»" % what, (why, nx.taps))
        for kw, what in (({"prefix": False}, "dòng ô tích đọc KHÔNG có «O»"), ({"stuck": True}, "bộ đọc dính chữ («displayof»)"),
                         ({"button_follows": False}, "đã tích mà nút «Consent» trên ảnh không đổi (chỉ ruột ô đổi)"),
                         ({"box_follows": False}, "đã tích mà ruột ô trên ảnh không đổi (chỉ nút đổi)"),
                         ({"button_follows": False, "thin": True}, "đã tích = dấu tích MẢNH 2 px, nút không đổi")):
            nq = PurposeNav(3, **kw)
            ok_, why, _ = stepexec.exec_step(nq, nav_steps[1], {})
            ok(ok_ and nq.taps == ["box", "consent"] and nq.closed, "%s → tích đúng ô MỘT lần rồi bấm «Consent»" % what, (why, nq.taps))
        # ô ĐÃ tích sẵn (lần trước tích xong mà bấm «Consent» không thành): KHÔNG bấm ô (bấm là gỡ tích) — bấm thẳng «Consent», hộp phải đóng
        np_ = PurposeNav(3, prechecked=True)
        ok_, why, _ = stepexec.exec_step(np_, nav_steps[1], {})
        st_ = stepexec.checkbox_state(PurposeNav(0, prechecked=True).e.screenshot(),
                                      next(l for l in PurposeNav(0).e.text_lines() if "consent to the display" in l["text"]))
        ok(ok_ and np_.taps == ["consent"] and np_.closed and "đã tích sẵn" in why and st_[0] == "ticked",
           "ô «I consent…» ĐÃ tích sẵn → không bấm ô, bấm thẳng «Consent» → hộp đóng", (why, np_.taps, st_[0]))
        nd2 = PurposeNav(3, prechecked=True, consent_dead=True)
        ok_, why, _ = stepexec.exec_step(nd2, nav_steps[1], {})
        ok(not ok_ and nd2.taps == ["consent"] and not nd2.closed and "vẫn còn" in why,
           "ô đã tích sẵn mà bấm «Consent» hộp vẫn còn → bước HỎNG, không bấm ô (không gỡ tích), lý do rõ", (why, nd2.taps))
        st = json.loads(json.dumps(nav_steps[1]))                    # người soạn chép nguyên chữ bộ đọc ra («O I consent…») vào `check`
        for c in st["cases"]:
            if c.get("check"):
                c["check"] = "O " + c["check"]
        no = PurposeNav(3, prefix=False)
        ok_, why, _ = stepexec.exec_step(no, st, {})
        ok(ok_ and no.taps == ["box", "consent"], "chữ `check` ghi kèm ký tự lẻ «O» ở đầu, dòng đọc ra không có «O» → vẫn khớp, tích ô, bấm «Consent»",
           (why, no.taps))
        rules = store.norm_rules(d["rules"])
        nr = PurposeNav(3)
        nr.rules = stepexec.compile_rules(rules)
        fired, note = stepexec.apply_rules(nr)
        ok(fired and nr.taps == ["box", "consent"] and len(nr.swipes) == 3 and not nr.outside and "tích ô" in note,
           "luật luôn bật mặc định: thấy hộp → lướt, tích ô, bấm «Consent»", (fired, note, nr.taps, nr.swipes))
        nb = PurposeNav(3)
        nb.rules, nb.buying = stepexec.compile_rules(rules), True
        fired_b, _ = stepexec.apply_rules(nb)
        nc = PurposeNav(3)
        with stepexec.careful_ocr(nc):
            sok, swhy, sacted = stepexec.scroll_tap(nc, ["Purpose of Data Processing"], ["Consent"], "up", 8, check_alts=["I consent"])
        ok(not fired_b and not nb.swipes and not nb.taps and not sok and not sacted and not nc.swipes,
           "giai đoạn MUA → không lướt, không bấm gì", (fired_b, nb.swipes, swhy))
        nf = PurposeNav(5)
        nf.rules = stepexec.compile_rules([dict(rules[[r.get("check") for r in rules].index("I consent to the display of personalized")], scroll_max=2)])
        fired_f, note_f = stepexec.apply_rules(nf)
        ok(not nf.taps and len(nf.swipes) == 2 and "không thấy dòng «I consent" in note_f,
           "lướt đủ số lần tối đa mà chưa thấy ô tích + nút → không bấm gì, báo rõ lý do", (fired_f, note_f, nf.taps))
        pr = [r for r in rules if r.get("check")]
        ok(pr == [{"text": "Purpose of Data Processing for Digital Advertising", "tap": "Consent", "scroll": "up", "scroll_max": 8,
                   "check": "I consent to the display of personalized", "tap_retry": 3}]
           and store.norm_rules([{"text": "A", "tap": "B", "scroll": "cheo", "scroll_max": 3}]) == [{"text": "A", "tap": "B"}]
           and store.norm_rules([{"text": "A", "scroll": "down", "scroll_max": 99, "check": "x", "tap_retry": 9}])[0] == {
               "text": "A", "tap": "", "scroll": "down", "scroll_max": 20, "check": "x", "tap_retry": 5},
           "luật lưu giữ `scroll` / `scroll_max` / `check` / `tap_retry` (hướng lạ bị bỏ, tối đa 20 lần lướt, 5 lần bấm lại)", pr)
    finally:
        stepexec.LOOK_SETTLE = real_settle


class SheetNav:
    """Chặng mua với BẢNG MUA App Store dựng theo ĐÚNG ảnh thật đơn 78 (1334×750, bảng xoay DỌC ở nửa phải; chữ đọc ra như RapidOCR: dòng dọc
    w nhỏ / h lớn): «App Store», tên gói, «In-App Purchase», giá, «One-time charge», «Account: …», nút «Purchase» (xanh, x 1232–1296 · y 245–505);
    nửa trái là trang chi tiết gói của game («Starter Set: Luis Suá», «Content», «Purchase Details» đọc ra rác, «Product Details»).
    Đồng hồ GIẢ (Clock): mỗi lần chụp tốn `look` giây (máy phụ đọc chữ bảng dọc ~5 s / lần).
      appear: số lần chụp sau khi bấm ô gói tới khi bảng hiện (trước đó: trang chi tiết của game); eats: cú bấm nút thứ mấy thì ăn (None = không
      bao giờ); price / price2: giá trên bảng (+ dòng giá thứ hai); no_pw: máy KHÔNG «Always Require» — cú bấm ăn = mua luôn, bảng đóng, game
      báo «Purchase Successful»; pw_at_retap: hộp mật khẩu hiện ĐÚNG lúc con trỏ tới nút ở cú bấm lại (cú bấm trước ăn chậm); detail_button:
      trang chi tiết của game có NÚT «Purchase» nằm ngang và bảng không bao giờ tự hiện; button: chữ nút đọc ra; game_error: game hiện
      «Unable to Purchase» thay cho bảng; stale: bảng đã mở sẵn trước khi bấm ô gói; ok_after: hộp mật khẩu hiện rồi chừng này lần chụp thì
      game báo «Purchase Successful» (giả lập các bước gõ mật khẩu)."""
    BUTTON = (1232, 245, 1296, 505)
    CARD = (300, 400)

    def __init__(self, clock, appear=1, eats=1, price="$0.99", price2=None, no_pw=False, pw_at_retap=False, detail_button=False,
                 button="Purchase", game_error=False, stale=False, ok_after=2, look=5.0, reopen=0, stale_miss=0, stale_blind=False):
        self.clock, self.look = clock, look
        self.appear, self.eats, self.price, self.price2, self.no_pw, self.pw_at_retap = appear, eats, price, price2, no_pw, pw_at_retap
        self.detail_button, self.button, self.game_error, self.ok_after, self.reopen = detail_button, button, game_error, ok_after, reopen
        # stale_miss: bảng cũ đang mở nhưng chừng này lần đọc dòng chữ ĐẦU TIÊN đọc hụt cả bảng (ảnh cũng chưa vẽ tấm sáng); stale_blind: bảng
        # cũ đang mở, bộ đọc KHÔNG BAO GIỜ đọc ra chữ của bảng (chỉ còn kiểm bằng hình)
        self.stale_miss, self.stale_blind = stale_miss, stale_blind
        self.state = "sheet" if stale else "list"
        self.countdown, self.button_taps, self.taps, self.verifies, self.pw_shots = 0, 0, [], 0, 0
        self.pointer, self.buying, self.miss = None, False, None
        nv = self

        class H:
            def send(_s, cmd, wait=0.5):
                if cmd == "click" and nv.pointer is not None:
                    nv.click(*nv.pointer)
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            careful = True

            def screenshot(_s):
                nv.clock.t += nv.look
                nv.tick()
                return nv.image()

            def text_lines(_s, img=None):
                ls = nv.lines()
                if nv.state == "sheet" and (nv.stale_blind or nv.stale_miss > 0):
                    nv.stale_miss = max(0, nv.stale_miss - 1)
                    ls = [l for l in ls if l[1] < 664]               # đọc hụt cả bảng (chỉ còn chữ nửa trái — trang của game)
                return [{"text": t, "x": x, "y": y, "w": w, "h": h} for t, x, y, w, h in ls]

            def read_text(_s, img=None, **kw):
                return " ".join(t for t, *_r in nv.lines())

            def find_text(_s, needle, img=None, **kw):
                n = norm_text(needle).replace(" ", "")
                for t, x, y, *_r in nv.lines():
                    if n and n in norm_text(t).replace(" ", ""):
                        return (x, y)
                return None
        self.h, self.e = H(), E()

    def tick(self):
        if self.state == "gone":                                 # bảng đóng một lúc rồi hiện lại Y HỆT (game mở yêu cầu thanh toán mới)
            self.countdown -= 1
            if self.countdown <= 0:
                self.state = "sheet"
        elif self.state == "opening":
            self.countdown -= 1
            if self.countdown <= 0:
                self.state = "error" if self.game_error else ("detail" if self.detail_button else "sheet")
        elif self.state == "pw":
            self.pw_shots += 1
            if self.ok_after is not None and self.pw_shots > self.ok_after:
                self.state = "done"

    def image(self):
        img = np.full((750, 1334, 3), 40, dtype=np.uint8)
        if self.state in ("sheet", "pw") and not (self.state == "sheet" and self.stale_miss > 0):
            img[:, 664:] = 235
            x0, y0, x1, y1 = self.BUTTON
            img[y0:y1, x0:x1] = (246, 120, 52)
            if self.state == "pw":
                img[:] = (img * 0.45).astype(np.uint8)              # nền mờ đi + hộp mật khẩu giữa màn
                img[250:470, 470:870] = 245
        elif self.state == "done":
            img[250:470, 470:870] = 200
        return img

    def lines(self):
        game = [("Starter Set: Luis Suá", 407, 70, 520, 57), ("Content", 210, 172, 124, 38), ("Paid", 308, 249, 72, 37),
                ("50 eFootballTM Coins", 416, 295, 289, 39), ("Durchaen natnile", 365, 614, 428, 37), ("Product Details", 258, 677, 221, 35)]
        sheet = [("App Store", 734, 631, 48, 188), ("Starter Set: Luis Suärez", 850, 406, 31, 293), ("eFootballTM", 882, 484, 33, 143),
                 ("In-App Purchase", 917, 455, 34, 201), (self.price, 1016, 646, 39, 94), ("One-time charge", 1053, 590, 31, 199),
                 ("Account: shop-apple@example.com", 1135, 486, 30, 408)]
        if self.price2:
            sheet.append((self.price2, 1016, 520, 39, 94))
        if self.button:
            sheet.append((self.button, 1263, 375, 38, 123))
        s = self.state
        if s == "list":
            return [("eFootball Coins", 300, 60, 260, 40), ("Starter Set: Luis Suárez", 300, 400, 360, 36), ("$0.99", 300, 450, 90, 34)]
        if s in ("opening", "gone"):
            return game
        if s == "detail":
            return game + ([("Purchase", 1150, 690, 160, 40)] if self.detail_button else [])
        if s == "error":
            return game + [("Unable to Purchase", 667, 300, 320, 40), ("OK", 667, 420, 60, 40)]
        if s == "sheet":
            return game + sheet
        if s == "pw":
            return game + sheet + [("Sign in with Apple ID", 667, 290, 330, 34), ("Enter the password for shop-apple@example.com", 667, 330, 520, 30),
                                   ("Cancel", 580, 440, 100, 34), ("Sign In", 760, 440, 100, 34)]
        return game + [("Purchase Successful", 667, 300, 330, 40), ("eFootball Coins were added to your balance.", 667, 350, 600, 30), ("OK", 667, 430, 60, 34)]

    def click(self, x, y, label):
        x0, y0, x1, y1 = self.BUTTON
        if self.state == "list" and abs(x - self.CARD[0]) <= 200 and abs(y - self.CARD[1]) <= 30:
            self.taps.append("card")
            self.state, self.countdown = "opening", self.appear
        elif self.state == "sheet" and x0 <= x <= x1 and y0 <= y <= y1:
            self.taps.append("purchase")
            self.button_taps += 1
            if self.eats is not None and self.button_taps >= self.eats:
                self.state = "done" if self.no_pw else "pw"
            elif self.reopen:
                self.state, self.countdown = "gone", self.reopen + 1           # `reopen` lần chụp kế tiếp thấy bảng vắng
        else:
            self.taps.append("other(%d,%d)" % (x, y))

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.clock.t += 3.0                                     # đưa con trỏ tới nơi mất vài giây
        if self.pw_at_retap and self.state == "sheet" and self.button_taps >= 1:
            self.state = "pw"                                   # cú bấm trước ăn CHẬM: hộp mật khẩu hiện đúng lúc con trỏ tới nút
        self.verifies += 1
        if verify is not None and not verify(self.e.screenshot()):
            self.miss = VANISHED
            return False
        self.pointer = (x, y, "")
        if click:
            self.h.send("click")
        return True


SHEET_RULES = [{"when": "purchase_success", "value": "Purchase Successful"}, {"when": "purchase_fail", "value": "Unable to Purchase"}]


def sheet_tests():
    """Bước bấm «Purchase» của BẢNG MUA App Store (đơn thật 78, 2026-12-22) + MỐC TIỀN dời tới ngay trước cú bấm đó (kịch bản khai `money`)."""
    print("== Bảng mua App Store: chờ bảng đủ + đứng yên + đúng giá → mốc tiền → bấm «Purchase» → chờ hộp mật khẩu, bấm lại khi bảng y nguyên ==")
    import types
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    buy = d["orders"]["steps"]["purchase"]
    sheet_step = next(st for st in buy if stepexec.is_sheet(st))
    ok(sheet_step.get("money") is True and stepexec.money_index(buy) == buy.index(sheet_step) == 1 and jobflow.money_problems(d["orders"]["steps"]) == [],
       "kịch bản mặc định: bước «Purchase» là bước bảng mua + MỐC TIỀN (bước 2 chặng mua); kịch bản hợp lệ", sheet_step)

    class Clock:
        t = 0.0
    real = (stepexec.time, jobflow.time, stepexec._sleep, jobflow.JobFlow.NEG_GRACE)
    stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + s), strftime=time.strftime,
                                                         monotonic=lambda: Clock.t)
    stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))
    pv = {"package.ocr_text": "Starter Set: Luis Suárez", "package.price_text": "$0.99", "package.price": "99", "package.currency": "USD",
          "package.name": "Starter Set", "package.code": "starter_suarez"}
    card = {"type": "tap_text", "text": "{{package.ocr_text}}"}            # bước bấm Ô GÓI (money_problems: trước mốc chỉ được bước này)
    steps3 = [card, sheet_step, buy[2]]                                   # bấm ô gói → bảng mua → chờ hộp mật khẩu (mặc định)

    def buy_one(nv, plist=steps3, lazy=True, vars=pv, mark_fn=None):
        Clock.t = 0.0
        marks = []
        flow = jobflow.JobFlow(nv, None, {"id": "J", "items": [{"code": "starter_suarez", "qty": 1}]}, {"rules": SHEET_RULES},
                               {"login": [], "otp": [], "nav": [], "purchase": plist, "after": [], "finish": []},
                               opts={"purchase_wait": 40, "clear_wait": 8}, log=lambda *a, **k: None)
        mark = (mark_fn or (lambda: marks.append(list(nv.taps)))) if lazy else None
        verdict, why = flow._buy_one({"code": "starter_suarez", "name": "Starter Set", "qty": 1}, dict(vars), mark)
        return verdict, why, marks, flow

    try:
        # (a) bảng hiện CHẬM (6 lần chụp ~30 s — máy phản hồi lâu) → đợi tới khi bảng đủ + đứng yên → mốc tiền → bấm MỘT lần → hộp mật khẩu
        nv = SheetNav(Clock, appear=6)
        v, why, marks, fl = buy_one(nv)
        ok(v == "ok" and nv.taps == ["card", "purchase"] and marks == [["card"]] and fl.risky is False,
           "bảng mua hiện chậm (~30 s sau khi bấm ô gói) → chờ, bảng đủ + đứng yên + đúng giá → mốc tiền một lần, TRƯỚC cú bấm «Purchase» → bấm "
           "một lần → mua xong", (v, why, nv.taps, marks))
        # (a2) mốc tiền ném lỗi (web đóng đơn — JobGone khi báo «purchasing») → KHÔNG bấm «Purchase», lỗi đi lên, không «không chắc»
        nv = SheetNav(Clock)

        def gone():
            raise jobflow.JobGone("web đóng đơn")
        try:
            buy_one(nv, mark_fn=gone)
            raised = False
        except jobflow.JobGone:
            raised = True
        ok(raised and nv.taps == ["card"], "báo mốc tiền lỗi (web đóng đơn) → KHÔNG bấm «Purchase», lỗi đi lên bộ chạy", (raised, nv.taps))
        # (a3) sau cú bấm đầu chữ nút đọc hụt (chỉ còn «In-App Purchase»), không có hộp mật khẩu → không bấm lại (bảng coi như đã đổi) → đối soát
        nv = SheetNav(Clock, eats=None)
        orig_click = nv.click

        def click_then_misread(x, y, label, nv=nv, orig=orig_click):
            orig(x, y, label)
            if nv.button_taps:                                  # sau cú bấm NÚT (không phải ô gói): chữ nút đọc hụt từ đó
                nv.button = ""
        nv.click = click_then_misread
        v, why, marks, fl = buy_one(nv)
        ok(v == "uncertain" and nv.taps == ["card", "purchase"] and "1 lần" in why,
           "sau cú bấm đầu chỉ còn chữ «In-App Purchase» (nút đọc hụt), không hộp mật khẩu → KHÔNG bấm lại → đối soát", (v, why, nv.taps))
        # (b) cú bấm đầu không ăn → bấm lại; ăn ở lần 2 / lần 3 (mỗi lần nhìn tốn 5 s)
        for eats in (2, 3):
            nv = SheetNav(Clock, eats=eats)
            v, why, marks, fl = buy_one(nv)
            ok(v == "ok" and nv.taps == ["card"] + ["purchase"] * eats and len(marks) == 1,
               "cú bấm «Purchase» ăn ở lần %d (bảng y nguyên → bấm lại, mỗi lần nhìn 5 s) → hộp mật khẩu → mua xong; mốc tiền MỘT lần" % eats,
               (v, why, nv.taps, marks))
        # (c) không bao giờ ăn → 3 cú bấm rồi thôi → bước hỏng SAU mốc tiền → đối soát; thời gian từ mốc tới lúc thôi (mỗi lần nhìn 5 s, đưa con
        #     trỏ 3 s) ghi lại để so với HANDOFF
        nv = SheetNav(Clock, eats=None)
        v, why, marks, fl = buy_one(nv)
        m = re.search(r"chờ (\d+) giây", why)
        ok(v == "uncertain" and nv.taps == ["card"] + ["purchase"] * 3 and len(marks) == 1 and fl.risky is True and "3 lần" in why
           and m and int(m.group(1)) <= 75 and "Starter Set: Luis Suärez" in why and "@" not in why and "account" not in why.lower(),
           "cú bấm «Purchase» không bao giờ ăn → tối đa 3 cú bấm (2 lần bấm lại) trong ≤ 75 s → không thấy hộp mật khẩu → ĐỐI SOÁT (đã qua mốc "
           "tiền); lời đối soát có tên gói + giá đọc trên bảng, KHÔNG có dòng «Account: <Apple ID>»", (v, why, nv.taps))
        # (c2) cú bấm không ăn, bảng ĐÓNG một lúc rồi hiện lại y hệt (có thể là yêu cầu thanh toán MỚI) → KHÔNG bấm lại
        for k in (1, 2):
            nv = SheetNav(Clock, eats=None, reopen=k)
            v, why, marks, fl = buy_one(nv)
            ok(nv.taps == ["card", "purchase"] and v == "uncertain",
               "bảng đóng %d lần nhìn rồi hiện lại Y HỆT sau cú bấm → không bấm lại (một lần thấy bảng đổi là thôi hẳn) → đối soát" % k, (v, why, nv.taps))
        # (d) giá trên bảng KHÁC giá gói → không bấm, chưa tới mốc tiền → lỗi máy thường (chưa thể trừ tiền)
        nv = SheetNav(Clock, price="$0.89")
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [] and fl.risky is False and "khác giá gói" in why and "chưa thể trừ tiền" in why,
           "bảng App Store ghi giá «$0.89» khác giá gói $0.99 → KHÔNG bấm «Purchase», chưa tới mốc tiền → «lỗi máy» thường, không đối soát", (v, why, nv.taps))
        # (e) hai dòng giá → không bấm
        nv = SheetNav(Clock, price2="$1.99")
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [] and "2 dòng giá" in why,
           "bảng có HAI dòng giá → không biết giá nào là của gói → không bấm, chưa tới mốc tiền", (v, why, nv.taps))
        # (f) trang chi tiết của game có NÚT «Purchase» nằm ngang, bảng App Store không hiện → không bấm nút của game, hết giờ → lỗi máy thường
        nv = SheetNav(Clock, detail_button=True)
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [] and "không hiện" in why and "chưa thể trừ tiền" in why and Clock.t >= 90,
           "chỉ có trang chi tiết của game (nút «Purchase» NGANG của game, không có «App Store») → không bấm gì, chờ đủ 90 s rồi báo «bảng mua không "
           "hiện — chưa bấm Purchase», chưa tới mốc tiền", (v, why, nv.taps, Clock.t))
        # (g) chữ «Purchase» chỉ có ở chỗ khác («In-App Purchase» của bảng; nút đọc hụt) → không bao giờ bấm
        nv = SheetNav(Clock, button="")
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [],
           "nút đọc hụt — chỉ còn «In-App Purchase» / «Purchase Details» chứa chữ «Purchase» → KHÔNG bấm (nút phải là một dòng đúng bằng chữ)", (v, why, nv.taps))
        # (h) hộp mật khẩu hiện ĐÚNG lúc con trỏ tới nút ở cú bấm lại → không bấm (nhìn mới trước cú bấm)
        nv = SheetNav(Clock, eats=None, pw_at_retap=True, ok_after=5)     # (hộp còn đó tới lúc bước chờ hộp mật khẩu nhìn — máy thật: tới khi gõ xong)
        v, why, marks, fl = buy_one(nv)
        ok(v == "ok" and nv.taps == ["card", "purchase"] and nv.verifies >= 3,
           "hộp mật khẩu hiện ngay lúc con trỏ tới nút để bấm lại (cú bấm trước ăn chậm) → KHÔNG bấm lần nữa, đi tiếp như thường", (v, why, nv.taps))
        # (i) máy KHÔNG «Always Require»: cú bấm ăn = mua luôn, bảng đóng, game báo «Purchase Successful» → không bấm lại, tính là đã mua
        nv = SheetNav(Clock, no_pw=True)
        v, why, marks, fl = buy_one(nv)
        ok(v == "uncertain" and nv.taps == ["card", "purchase"] and len(marks) == 1 and "không có bằng chứng" in why,
           "mua xong KHÔNG hỏi mật khẩu (máy không «Always Require») → không bấm lại; không có bằng chứng nào (hộp mật khẩu / hộp Apple) là của lần mua "
           "này → đối soát", (v, why, nv.taps))
        # (j) game báo lỗi («Unable to Purchase» — luật pool) thay cho bảng → dừng ngay, kết quả theo luật (thất bại thường), không tới mốc tiền
        nv = SheetNav(Clock, game_error=True)
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed" and nv.taps == ["card"] and marks == [] and Clock.t < 90,
           "game hiện «Unable to Purchase» (luật pool) trong lúc chờ bảng → dừng ngay (không chờ hết 90 s), kết quả «thất bại» theo luật, chưa tới "
           "mốc tiền", (v, why, nv.taps, Clock.t))
        # (k) bảng mua của lần trước còn mở TRƯỚC khi bấm ô gói → không mua, không chạm gì
        nv = SheetNav(Clock, stale=True)
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == [] and marks == [] and "mở sẵn" in why,
           "bảng mua đã mở sẵn trước khi bấm ô gói (của lần trước) → không bấm gì, không mua", (v, why, nv.taps))
        nv = SheetNav(Clock, stale=True, stale_miss=1)
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == [] and "mở sẵn" in why,
           "bảng cũ mà lần nhìn ĐẦU đọc hụt cả bảng (ảnh chưa có tấm sáng) → lần nhìn thứ hai thấy → không bấm gì", (v, why, nv.taps))
        nv = SheetNav(Clock, stale=True, stale_blind=True)
        v, why, marks, fl = buy_one(nv)
        ok(v == "failed_tool" and nv.taps == [] and "mở sẵn" in why,
           "bảng cũ mà bộ đọc không đọc ra chữ nào của bảng → kiểm bằng HÌNH (tấm sáng nửa phải màn) vẫn chặn → không bấm gì", (v, why, nv.taps))
        shop_img = cv2.imread(os.path.join(HERE, "fixtures", "efootball-shop-usd", "shop-sale-190-800.jpg"))
        ok(stepexec.sheet_panel(SheetNav(Clock, stale=True).image()) and not stepexec.sheet_panel(shop_img) and not stepexec.sheet_panel(SheetNav(Clock).image()),
           "kiểm bằng hình: bảng mua (nửa phải sáng) → có; ảnh THẬT cửa hàng eFootball / danh sách gói → không")
        # (k2) tên gói trên bảng do web gửi (`sheet_text`): khớp → bấm; không có trên bảng → không bấm (bảng của gói khác)
        nv = SheetNav(Clock)
        v, why, marks, fl = buy_one(nv, vars=dict(pv, **{"package.sheet_text": "Luis Suárez"}))
        nv2 = SheetNav(Clock)
        v2, why2, marks2, fl2 = buy_one(nv2, vars=dict(pv, **{"package.sheet_text": "Bambang Pamungkas"}))
        ok(v == "ok" and nv.taps == ["card", "purchase"] and v2 == "failed_tool" and nv2.taps == ["card"] and marks2 == [] and "Bambang" in why2,
           "web gửi chữ tên gói trên bảng: bảng có dòng chứa chữ đó → bấm; không có (bảng của gói khác cùng giá) → KHÔNG bấm, chưa tới mốc tiền",
           (v, nv.taps, v2, why2, nv2.taps))
        # (l) kịch bản KHÔNG khai mốc tiền (cách cũ): giá lệch → không bấm nút, nhưng ô gói đã bấm = đã chạm bước mua → đối soát như trước
        old = [card, {k: v_ for k, v_ in sheet_step.items() if k != "money"}, buy[2]]
        nv = SheetNav(Clock, price="$0.89")
        v, why, marks, fl = buy_one(nv, plist=old, lazy=False)
        ok(v == "uncertain" and nv.taps == ["card"] and fl.risky is True,
           "kịch bản không khai `money` (cách cũ): mốc ở bước mua đầu → giá bảng lệch sau khi đã bấm ô gói vẫn là đối soát (không đổi hành vi cũ)",
           (v, why, nv.taps))
        # (m) không có giá theo số tiền (máy không ví / web cũ): không kiểm giá — như cách cũ
        nv = SheetNav(Clock, price="$0.89")
        novars = {k: v_ for k, v_ in pv.items() if k not in ("package.price", "package.currency")}
        v, why, marks, fl = buy_one(nv, vars=novars)
        ok(v == "ok" and nv.taps == ["card", "purchase"], "gói không có giá theo số tiền → không kiểm giá trên bảng (như cách cũ), vẫn đòi «App Store» + nút "
           "nguyên dòng", (v, why, nv.taps))
        # (n) tên gói trên bảng ghi vào lời của bước; dòng «Account: <Apple ID>» KHÔNG BAO GIỜ
        nv = SheetNav(Clock)
        Clock.t = 0.0
        nv.state = "sheet"
        okk0, why0, acted0 = stepexec.exec_step(nv, sheet_step, pv)
        ok(not okk0 and not acted0 and nv.taps == [] and "chưa xác nhận" in why0,
           "bước bảng mua chạy NGOÀI đơn thật (chưa có dấu «không có bảng trước khi bấm ô gói» của lần mua này) → không bấm", why0)
        nv.sheet_ready = True
        okk, why2, acted = stepexec.exec_step(nv, sheet_step, pv)
        ok(okk and "Starter Set: Luis Suärez" in why2 and "$0.99" in why2 and "@" not in why2 and "account" not in why2.lower(),
           "lời của bước ghi tên gói + giá đọc trên bảng; KHÔNG lộ dòng «Account: <Apple ID của máy>»", why2)
        # (o) dữ liệu: `retry` > 2 bị chặn ở 2; `retry_after` < 5 s nâng lên 5 s; không có `confirm` thì không bấm lại
        o1 = stepexec.sheet_opts(dict(sheet_step, retry=9, retry_after=1), pv)
        o2 = stepexec.sheet_opts({k: v_ for k, v_ in sheet_step.items() if k != "confirm"}, pv)
        ok(o1["retry"] == 2 and o1["after"] == 5.0 and o2["retry"] == 0 and str(o1["price"]) == "0.99 USD",
           "giới hạn cứng: bấm lại tối đa 2 lần, không sớm hơn 5 s; bước không có chữ xác nhận thì không bấm lại", (o1, o2))
    finally:
        stepexec.time, jobflow.time, stepexec._sleep, jobflow.JobFlow.NEG_GRACE = real
    # (q) bước mốc «bỏ qua nếu lỗi» (kịch bản sửa tay — money_problems chặn, đây là chốt thứ hai): hỏng trước mốc → KHÔNG chạy tiếp bước sau
    try:
        stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s_: setattr(Clock, "t", Clock.t + s_),
                                                             strftime=time.strftime, monotonic=lambda: Clock.t)
        stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))
        nv = SheetNav(Clock, detail_button=True)
        v, why, marks, fl = buy_one(nv, plist=[card, dict(sheet_step, optional=True), {"type": "tap_text", "text": "Purchase"}])
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [],
           "bước mốc «bỏ qua nếu lỗi» hỏng trước mốc → dừng, KHÔNG chạy bước bấm «Purchase» phía sau (nút ngang của game) như thể chưa chạm tiền",
           (v, why, nv.taps))
    finally:
        stepexec.time, jobflow.time, stepexec._sleep, jobflow.JobFlow.NEG_GRACE = real
    # (p) kiểm kịch bản: mốc tiền chỉ một, chỉ ở chặng mua, trước nó không có bước gõ / phím / nếu-thấy-thì-bấm / bấm toạ độ
    base = {"login": [], "nav": [], "purchase": [], "after": [], "finish": []}
    bad = [dict(base, purchase=[card, dict(card, money=True), dict(card, money=True)]),
           dict(base, nav=[dict(card, money=True)]),
           dict(base, purchase=[{"type": "type", "text": "{{apple.password}}"}, dict(card, money=True)]),
           dict(base, purchase=[{"type": "tap_if", "text": "Buy", "tap": "Buy"}, dict(card, money=True)]),
           dict(base, purchase=[{"type": "tap", "x": 1, "y": 2}, dict(card, money=True)]),
           dict(base, purchase=[card, dict(card, money=True, optional=True)]),
           dict(base, purchase=[card, {"type": "tap_text", "text": "Purchase"}, {"type": "wait_text", "text": "Sign in", "money": True}]),
           dict(base, purchase=[card, {"type": "tap_image", "image": "x"}, dict(sheet_step)]),
           dict(base, purchase=[{"type": "key", "name": "enter"}, dict(sheet_step)]),
           dict(base, purchase=[{"type": "tap_text", "text": "{{package.ocr_text}}|Buy"}, dict(sheet_step)]),
           dict(base, purchase=[card, dict(sheet_step), {"type": "wait_text", "text": "x"}, card, {k: v_ for k, v_ in sheet_step.items() if k != "money"}]),
           dict(base, purchase=[card, {k: v_ for k, v_ in sheet_step.items() if k != "money"}, dict(card, money=True)])]
    probs = [jobflow.money_problems(s) for s in bad]
    ok(all(probs) and jobflow.money_problems(dict(base, purchase=[card, {"type": "wait_text", "text": "x"}, {"type": "swipe", "dir": "up"},
                                                                    dict(sheet_step), {"type": "type", "text": "x"}])) == [],
       "kịch bản khai mốc tiền sai (hai mốc / ngoài chặng mua / trước mốc có bước gõ, «nếu thấy thì bấm», bấm toạ độ, bấm chữ «Purchase» kiểu "
       "cũ, bấm vùng ảnh, phím, ô gói «…|Buy» / mốc «bỏ qua nếu lỗi» / bước bảng mua khác bước mốc) → máy không nhận đơn; trước mốc chỉ bấm ô gói "
       "+ chờ / vuốt",
       probs)


class HoldGw:
    """Web nạp giả trong bộ nhớ cho _after_login: có «login_hold». `script`: mỗi lần máy HỎI job đang treo thì lấy một việc — hàm (làm gì đó với
    máy, vd người vận hành đóng bảng) hoặc chuỗi = lệnh «tiếp tục từ bước…» của quản trị (tiền tố nhãn); hết việc → quản trị «huỷ + hoàn»."""

    def __init__(self, script=(), refuse=None):
        self.script, self.refuse, self.holds, self.stages, self.cur, self.cmd = list(script), refuse, [], [], None, None

    def progress(self, jid, stage, message=None, run=None):
        self.stages.append(stage)
        return {"ok": True}

    def upload_image(self, *a, **k):
        return {"ok": True}

    def hold(self, jid, run, step, steps, message=None):
        if self.refuse:
            raise GatewayError(409, self.refuse)
        self.holds.append({"step": step, "steps": steps, "message": message})
        self.cur = {"step": step, "steps": steps, "message": message}
        return {"ok": True, "status": "holding", "hold": self.cur}

    def job(self, jid):
        if self.cur is None:
            return {"id": jid, "status": "running", "run": 1}
        while self.script and callable(self.script[0]):
            self.script.pop(0)()
        if not self.script:
            return {"id": jid, "status": "failed", "run": 1}
        pre = self.script.pop(0)
        self.cmd = next(x for x in self.cur["steps"] if x.startswith(pre))
        return {"id": jid, "status": "running", "run": 1, "hold": dict(self.cur, command={"step": self.cmd, "token": "t%d" % len(self.script)})}

    def hold_ack(self, jid, run, token):
        self.cur = None
        return {"ok": True, "status": "running", "step": self.cmd}


def sheet_hold_tests():
    """Treo đơn ở chặng mua TRƯỚC mốc tiền với bảng mua App Store (kịch bản mặc định): bảng đang mở → ghi rõ trong lời treo, không bao giờ chạy
    tiếp (từ bất cứ bước nào) khi bảng còn mở; từ mốc trở đi → đối soát."""
    print("== Bảng mua App Store × «kẹt sau đăng nhập»: trước mốc tiền → treo; bảng còn mở → treo lại, không gửi lệnh nào xuống máy ==")
    import types
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    buy = d["orders"]["steps"]["purchase"]
    plist = [{"type": "tap_text", "text": "{{package.ocr_text}}"}, buy[1], buy[2]]
    navs = [{"type": "tap", "x": 1263, "y": 375}]                   # bước toạ độ rơi ĐÚNG nút «Purchase» nếu bảng còn mở
    item = {"code": "starter_suarez", "name": "Starter Set", "ocr_text": "Starter Set: Luis Suárez", "price_text": "$0.99", "price": 99,
            "currency": "USD", "qty": 1}

    class Clock:
        t = 0.0
    real = (stepexec.time, jobflow.time, stepexec._sleep)
    stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + max(0.01, s)),
                                                         strftime=time.strftime, monotonic=lambda: Clock.t)
    stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))

    def run(nv, gw, features=("login_hold",)):
        """(kết quả, flow, số lệnh gửi xuống máy) — bắt đầu ngay sau khi đăng nhập xong."""
        sent, real_send = [], nv.h.send
        nv.h.send = lambda cmd, wait=0.5: (sent.append(cmd), real_send(cmd, wait))[1]
        nv.cmds = sent
        fl = jobflow.JobFlow(nv, gw, {"id": "J", "run": 1, "items": [dict(item)]}, {"rules": SHEET_RULES},
                             {"login": [], "otp": [], "nav": navs, "purchase": plist, "after": [], "finish": []},
                             opts={"purchase_wait": 40, "clear_wait": 8}, log=lambda *a, **k: None, features=frozenset(features))
        fl.session, fl.reached_nav = "in", True
        fl._flow = lambda: fl._after_login({})
        return fl._run(), fl

    try:
        # (a) giá bảng lệch → treo, lời treo nói rõ bảng đang mở; tiếp tục khi bảng CÒN mở (từ «Mua 1» lẫn từ «Vào gói 1») → treo lại, không
        #     lệnh nào; người vận hành đóng bảng → tiếp tục → mua xong
        nv, seen = SheetNav(Clock, price="$0.89"), {}

        def note(k):
            return lambda: seen.__setitem__(k, (len(nv.cmds), list(nv.taps)))

        def close():
            nv.state, nv.price = "list", "$0.99"
        gw = HoldGw([note("h1"), "Mua 1", note("h2"), "Vào gói 1", note("h3"), close, "Mua 1"])
        out, fl = run(nv, gw)
        msgs = [h["message"] for h in gw.holds]
        ok(len(gw.holds) == 3 and gw.holds[0]["step"].startswith("Mua 1") and all("App Store ĐANG MỞ" in m and len(m) <= 300 for m in msgs),
           "giá bảng lệch (trước mốc tiền) → TREO ở «Mua 1», lời treo ghi rõ BẢNG MUA ĐANG MỞ", msgs)
        ok(not [m for m in msgs if "0.89" in m or "0.99" in m or "Suá" in m or "Suä" in m or "@" in m], "lời treo là câu cố định — không chữ đọc từ màn hình", msgs)
        ok(seen["h1"] == seen["h2"] == seen["h3"] and gw.holds[1]["step"].startswith("Mua 1") and gw.holds[2]["step"].startswith("Vào gói 1")
           and "mở sẵn" in msgs[1] and "mở sẵn" in msgs[2],
           "tiếp tục khi bảng còn mở — từ «Mua 1», từ «Vào gói 1» (bước toạ độ trúng nút «Purchase») → TREO LẠI, KHÔNG lệnh nào xuống máy", (seen, nv.taps))
        ok(out.result == "done" and nv.taps == seen["h1"][1] + ["card", "purchase"] and gw.stages == ["purchasing"],
           "người vận hành đóng bảng rồi tiếp tục «Mua 1» → mua xong đúng một lần", (out.result, out.message, nv.taps, gw.stages))
        # (b) bảng không hiện sau 90 giây / game báo lỗi trước mốc / rớt cổng serial giữa cú bấm ô gói → treo (không đối soát, không thất bại)
        nv = SheetNav(Clock, detail_button=True)
        gw = HoldGw()
        out, fl = run(nv, gw)
        ok(len(gw.holds) == 1 and out.ended == "failed" and out.result is None and gw.stages == [] and not fl.money_touched(),
           "bảng mua không hiện sau 90 giây → TREO; quản trị «huỷ + hoàn» → kết thúc, không báo kết quả", (gw.holds, out.result, out.message))
        nv = SheetNav(Clock, game_error=True)
        gw = HoldGw()
        out, fl = run(nv, gw)
        ok(len(gw.holds) == 1 and jobflow.PREMARK_KIND["failed"] in gw.holds[0]["message"] and gw.stages == [],
           "game báo lỗi mua («Unable to Purchase») TRƯỚC mốc → TREO với loại lỗi cố định, không «thất bại»", gw.holds)
        nv = SheetNav(Clock)
        real_tap = nv.tap_at

        def drop(x, y, **kw):
            if nv.state == "list" and y == nv.CARD[1]:
                nv._hid_sent = getattr(nv, "_hid_sent", 0) + 1
                raise OSError("rớt cổng serial")
            return real_tap(x, y, **kw)
        nv.tap_at = drop
        gw = HoldGw()
        out, fl = run(nv, gw)
        ok(len(gw.holds) == 1 and fl.risky is False and "OSError" in gw.holds[0]["message"] and "serial" not in gw.holds[0]["message"],
           "bước ô gói ném lỗi khi lệnh ĐÃ ra cổng (trước mốc) → TREO, không vì `risky` mà thành đối soát", (gw.holds, out.result, out.message))
        # (c) từ mốc tiền trở đi: không bao giờ treo
        nv = SheetNav(Clock, eats=None)
        gw = HoldGw()
        out, fl = run(nv, gw)
        ok(out.result == "review" and gw.holds == [] and gw.stages == ["purchasing"], "đã bấm «Purchase», không thấy hộp mật khẩu → ĐỐI SOÁT, không treo",
           (out.result, gw.holds))
        nv = SheetNav(Clock)
        real_tap2 = nv.tap_at

        def drop2(x, y, **kw):
            if nv.state == "sheet":
                nv._hid_sent = getattr(nv, "_hid_sent", 0) + 1
                raise OSError("rớt cổng serial")
            return real_tap2(x, y, **kw)
        nv.tap_at = drop2
        gw = HoldGw()
        out, fl = run(nv, gw)
        ok(out.result == "review" and gw.holds == [] and fl.risky is True, "rớt cổng serial lúc bấm «Purchase» (sau mốc) → ĐỐI SOÁT, không treo", (out.result, gw.holds))
        nv = SheetNav(Clock)

        def lost(jid, stage, message=None, run=None):
            gw.stages.append(stage)
        gw = HoldGw()
        gw.progress = lost
        look = nv.e.text_lines

        def moved(img=None):                              # (cất con trỏ trong lúc chờ bảng = lệnh đã ra cổng trong bước mốc)
            nv._hid_sent = getattr(nv, "_hid_sent", 0) + 1
            return look(img)
        nv.e.text_lines = moved
        fl0 = jobflow.JobFlow.__init__

        def init(self, *a, **k):
            fl0(self, *a, **k)
            self.on_purchase_start = lambda: (_ for _ in ()).throw(OSError("đĩa đầy"))
        jobflow.JobFlow.__init__ = init
        try:
            out, fl = run(nv, gw)
        finally:
            jobflow.JobFlow.__init__ = fl0
        ok(out.result == "review" and "purchase" not in nv.taps and gw.holds == [] and fl.money_touched(), "báo «purchasing» xong mà không ghi được sổ «bắt đầu mua» → KHÔNG bấm "
           "«Purchase», không treo, ĐỐI SOÁT như trước (web đã coi là chạm bước mua)", (out.result, nv.taps, gw.holds))
        # (d) web không có «login_hold» / từ chối treo → như cũ: thất bại thường (lỗi máy), không đối soát
        for feats, refuse, label in (((), None, "web cũ"), (("login_hold",), "hold_unavailable", "web từ chối treo")):
            nv = SheetNav(Clock, price="$0.89")
            gw = HoldGw(refuse=refuse)
            out, fl = run(nv, gw, feats)
            ok(out.result == "failed" and out.fault and gw.holds == [] and "chưa thể trừ tiền" in out.message, label + ": lỗi trước mốc → «thất bại» thường như cũ",
               (out.result, out.message))
        # (e) nhìn bảng mua: màn chính iPhone (nhãn «App Store») / trang nền trắng không chặn việc chạy tiếp một bước «Vào gói»; vào chặng mua thì có
        nv = SheetNav(Clock)
        fl = jobflow.JobFlow(nv, HoldGw(), {"id": "J", "run": 1, "items": [dict(item)]}, {"rules": SHEET_RULES}, {"nav": navs, "purchase": plist})
        nv.lines = lambda: [("App Store", 200, 300, 90, 20), ("Photos", 400, 300, 90, 20)]
        home = (fl._sheet_seen(strict=True), fl._sheet_seen())
        nv.lines = lambda: []
        nv.image = lambda: np.full((750, 1334, 3), 250, dtype=np.uint8)
        white = (fl._sheet_seen(strict=True), fl._sheet_seen())
        ok(home == white == ("", "maybe"), "một dấu (nhãn «App Store» của màn chính, trang trắng): bước «Vào gói» vẫn chạy được, chặng mua thì chặn", (home, white))
    finally:
        stepexec.time, jobflow.time, stepexec._sleep = real


class OldBoxNav(SheetNav):
    """SheetNav + hộp «Purchase Successful» CŨ (thông báo của lần mua TRƯỚC trên tài khoản đó) hiện ở lúc `old_at`: "list" = có sẵn trước cú bấm ô
    gói · "opening" = trượt vào ngay sau cú bấm ô gói (bảng mua chưa hiện) · "arrive" = hiện đúng lúc con trỏ tới nút «Purchase» của bảng ·
    "detail" = hiện trên trang chi tiết của game (kịch bản có mốc tiền kiểu cũ, không có bảng mua)."""

    def __init__(self, clock, old_at, **kw):
        super().__init__(clock, **kw)
        self.old_at, self.old = old_at, old_at == "list"

    def lines(self):
        ls = super().lines()
        if self.old or (self.old_at == self.state and self.old_at in ("opening", "detail")):
            self.old = True
            ls = ls + [("Purchase Successful", 400, 300, 330, 40), ("1,234 eFootball Coins", 400, 350, 330, 30), ("OK", 400, 430, 60, 34)]
        return ls

    def tap_at(self, x, y, click=True, verify=None, **kw):
        if self.old_at == "arrive" and self.state == "sheet":
            self.old = True
        return super().tap_at(x, y, click=click, verify=verify, **kw)


LATE_BOX = [("Purchase Successful", 400, 300, 330, 40), ("1,234 eFootball Coins", 400, 350, 330, 30), ("OK", 400, 470, 60, 34)]


class LateBoxNav(SheetNav):
    """Hộp «Purchase Successful» CŨ trượt vào ngay SAU cú bấm «Purchase» của bảng mua. eats=None: cú bấm không ăn (bảng còn nguyên); `slow`: cú bấm
    ăn nhưng hộp mật khẩu chỉ hiện sau chừng này lần chụp."""
    old, slow = False, 0

    def __init__(self, clock, slow=0, **kw):
        super().__init__(clock, **kw)
        self.slow = slow

    def tick(self):
        if self.state == "waiting":
            self.countdown -= 1
            if self.countdown <= 0:
                self.state = "pw"
            return
        super().tick()

    def lines(self):
        ls = SheetNav.lines(self) if self.state != "waiting" else [("Starter Set: Luis Suá", 407, 70, 520, 57)]
        return ls + (LATE_BOX if self.old else [])

    def click(self, x, y, label):
        super().click(x, y, label)
        if self.taps[-1] == "purchase":
            self.old = True
            if self.slow and self.state == "pw":
                self.state, self.countdown = "waiting", self.slow


class PaidNav(SheetNav):
    """Mua THẬT (Apple đã trừ tiền, không hiện «You're all set») rồi trên màn có thêm nhãn «Already purchased» (khớp một luật ÂM). `slow`: hộp «Purchase
    Successful» cũ trượt vào sau cú bấm «Purchase», hộp mật khẩu hiện sau chừng ấy lần chụp; `vanish`: mua xong không còn chữ thành công nào;
    `lost`: board không trả lời cú bấm «Sign In» (cú bấm vẫn tới máy); `declined`: Apple từ chối — chỉ có nhãn, chưa bao giờ có chữ thành công."""

    def __init__(self, clock, slow=0, vanish=False, lost=False, declined=False, **kw):
        super().__init__(clock, ok_after=None, look=1.0, **kw)
        self.slow, self.vanish, self.lost, self.declined, self.old, self.paid = slow, vanish, lost, declined, False, False
        loose = self.e.find_text                          # như bộ đọc thật: dòng TRỌN chữ trước («Sign In» ≠ «Sign in with Apple ID»)
        self.e.find_text = lambda needle, img=None, **k: next(((x, y) for t, x, y, *_r in self.lines() if norm_text(t) == norm_text(needle)), None) or loose(needle, img)
        send = self.h.send
        self.h.send = lambda cmd, wait=0.5: (send(cmd, wait), "" if lost and cmd == "click" and self.taps[-1:] == ["signin"] else "OK " + cmd.split()[0])[1]

    def tick(self):
        if self.state == "waiting":
            self.countdown -= 1
            if self.countdown <= 0:
                self.state = "pw"
        elif self.state != "end":
            super().tick()

    def lines(self):
        ls = [("Starter Set: Luis Suá", 407, 70, 520, 57)] if self.state in ("waiting", "end") else super().lines()
        if self.old or (self.state == "end" and not (self.declined or self.vanish)):
            ls = ls + LATE_BOX
        return ls + ([("Already purchased", 200, 650, 200, 30)] if self.state in ("end", "done") else [])

    def click(self, x, y, label):
        if self.state == "pw":
            if (x, y) == (760, 440):
                self.taps.append("signin")
                self.state, self.old, self.paid = "end", False, not self.declined
            return
        super().click(x, y, label)
        if self.taps[-1] == "purchase":
            self.paid = self.state == "done"
            if self.slow:
                self.old, self.state, self.countdown = True, "waiting", self.slow


class DetailBoxNav(SheetNav):
    """Trang chi tiết của game có nút «Purchase» ngang (không bảng mua); hộp «Purchase Successful» cũ hiện từ lần đọc màn thứ `after`."""

    def __init__(self, clock, after):
        super().__init__(clock, detail_button=True)
        self.after, self.n = after, 0

    def lines(self):
        ls = super().lines()
        if self.state == "detail":
            self.n += 1
            ls = ls + (LATE_BOX if self.n > self.after else [])
        return ls


def old_success_tests():
    """Hộp «Purchase Successful» của lần mua TRƯỚC ĐÓ (đơn thật 2026-12-23, job #26) không bao giờ được tính là kết quả mua của ĐƠN NÀY: chỉ chữ
    hiện SAU một cú bấm có thể trả tiền mới có nghĩa."""
    print("== Hộp «Purchase Successful» CŨ hiện trước cú bấm mua → không bao giờ tính là đã mua ==")
    import types
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    buy = d["orders"]["steps"]["purchase"]
    card = {"type": "tap_text", "text": "{{package.ocr_text}}"}
    pv = {"package.ocr_text": "Starter Set: Luis Suárez", "package.price_text": "$0.99", "package.price": "99", "package.currency": "USD",
          "package.name": "Starter Set", "package.code": "starter_suarez"}

    class Clock:
        t = 0.0
    real = (stepexec.time, jobflow.time, stepexec._sleep)
    stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + s), strftime=time.strftime,
                                                         monotonic=lambda: Clock.t)
    stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))

    def buy_one(nv, plist, lazy=True, bought=0, rules=None):
        Clock.t, marks = 0.0, []
        fl = jobflow.JobFlow(nv, None, {"id": "J", "items": [{"code": "starter_suarez", "qty": 1}]}, {"rules": rules or SHEET_RULES},
                             {"login": [], "otp": [], "nav": [], "purchase": plist, "after": [], "finish": []},
                             opts={"purchase_wait": 40, "clear_wait": 8}, log=lambda *a, **k: None)
        fl.bought = bought
        v, why = fl._buy_one({"code": "starter_suarez", "name": "Starter Set", "qty": 1}, dict(pv), (lambda: marks.append(list(nv.taps))) if lazy else None)
        return v, why, marks, fl
    steps3 = [card, buy[1], buy[2]]
    try:
        nv = OldBoxNav(Clock, "list")
        v, why, marks, fl = buy_one(nv, steps3)
        ok(v == "stale" and nv.taps == [] and marks == [] and not fl.money_touched(), "hộp cũ có SẴN trước khi bấm ô gói → không mua, không bấm gì", (v, why, nv.taps))
        nv = OldBoxNav(Clock, "opening", appear=3)
        v, why, marks, fl = buy_one(nv, steps3)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [] and not fl.money_touched() and "lần mua trước" in why,
           "hộp cũ trượt vào SAU cú bấm ô gói, chưa bấm «Purchase» lần nào → KHÔNG tính là đã mua; chưa tới mốc tiền (→ treo được)", (v, why, nv.taps, marks))
        nv = OldBoxNav(Clock, "arrive")
        v, why, marks, fl = buy_one(nv, steps3)
        ok(v == "uncertain" and nv.taps == ["card"] and len(marks) == 1 and fl.risky is True,
           "hộp cũ hiện ĐÚNG lúc con trỏ tới nút «Purchase» (đã báo mốc tiền, CHƯA bấm) → không tính là đã mua → đối soát", (v, why, nv.taps, marks))
        nv = OldBoxNav(Clock, "detail", detail_button=True)
        v, why, marks, fl = buy_one(nv, [card, {"type": "wait_text", "text": "Product Details", "timeout": 10}, {"type": "tap_text", "text": "Purchase", "money": True}])
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [] and not fl.money_touched(),
           "mốc tiền ở bước «bấm chữ» thường: hộp cũ đã có trên màn ngay trước bước mốc → không bấm, không tính là đã mua", (v, why, nv.taps, marks))
        nv = OldBoxNav(Clock, "opening", appear=3)
        v, why, marks, fl = buy_one(nv, [card, {k: x for k, x in buy[1].items() if k != "money"}, buy[2]], lazy=False)
        ok(v == "uncertain" and nv.taps == ["card"], "kịch bản không khai mốc tiền mà có bước bảng mua: chưa bấm nút của bảng → cũng không tính là đã mua (đối soát)",
           (v, why, nv.taps))
        nv = OldBoxNav(Clock, "never")
        v, why, marks, fl = buy_one(nv, steps3)
        ok(v == "ok" and nv.taps == ["card", "purchase"], "(đối chứng) không có hộp cũ → mua xong như thường", (v, why, nv.taps))
        # hộp cũ trượt vào SAU cú bấm «Purchase» (kiểm độc lập 2026-12-23): cú bấm không ăn / ăn mà hộp mật khẩu không bao giờ hiện
        nv = LateBoxNav(Clock, eats=None)
        v, why, marks, fl = buy_one(nv, steps3)
        ok(v == "uncertain" and nv.taps == ["card", "purchase"] and fl.risky and len(marks) == 1 and "không có bằng chứng" in why,
           "bấm «Purchase» KHÔNG ăn rồi hộp cũ trượt vào → không tính là đã mua, không bấm «Purchase» thêm → ĐỐI SOÁT", (v, why, nv.taps))
        nv = LateBoxNav(Clock, slow=3, ok_after=None)
        v, why, marks, fl = buy_one(nv, steps3)
        ok(v == "uncertain" and nv.taps == ["card", "purchase"], "hộp cũ trượt vào, hộp mật khẩu hiện chậm, chưa bao giờ trả tiền → hộp mật khẩu CHƯA đủ (chữ thành công có trước) → đối soát",
           (v, why, nv.taps))
        # mua THẬT nhưng thiếu bằng chứng, trên màn có nhãn khớp luật ÂM (đứng yên quá NEG_GRACE thật): chữ «nạp thành công» vẫn phải CHẶN mọi kết luận
        # âm → đối soát, không bao giờ «không mua được» / «thất bại» (đơn đã trừ tiền mà nhân viên nạp tay = mua đôi)
        grace, jobflow.JobFlow.NEG_GRACE = jobflow.JobFlow.NEG_GRACE, PROD_NEG_GRACE
        try:
            signin = {"type": "tap_text", "text": "Sign In", "timeout": 5}
            for neg in ("package_unavailable", "purchase_fail", "payment_problem"):
                rules = SHEET_RULES + [{"when": neg, "value": "Already purchased"}]
                for nv, plist, label in ((PaidNav(Clock, no_pw=True), steps3, "máy không hỏi mật khẩu"),
                                         (PaidNav(Clock, slow=2), steps3 + [signin], "hộp cũ hiện trước hộp mật khẩu, không có hộp Apple"),
                                         (PaidNav(Clock, slow=2, vanish=True), steps3 + [signin], "chữ thành công đã thấy rồi biến mất, chỉ còn nhãn âm"),
                                         (PaidNav(Clock, lost=True), steps3 + [signin], "bấm «Sign In» mà board không trả lời")):
                    v, why, marks, fl = buy_one(nv, plist, rules=rules)
                    ok(v == "uncertain" and fl.risky is True and nv.taps.count("purchase") == 1 and nv.paid,
                       "mua thật, thiếu bằng chứng, nhãn «%s» trên màn (%s) → ĐỐI SOÁT, không kết luận âm" % (neg, label), (v, why, nv.taps, fl.risky))
            nv = PaidNav(Clock, declined=True)
            v, why, marks, fl = buy_one(nv, steps3 + [signin], rules=SHEET_RULES + [{"when": "package_unavailable", "value": "Already purchased"}])
            ok(v == "unavailable" and fl.risky is False, "(đối chứng) KHÔNG hề thấy chữ thành công sau cú chạm → kết luận âm như trước giờ", (v, why, nv.taps))
            nv = PaidNav(Clock)
            v, why, marks, fl = buy_one(nv, steps3 + [signin], rules=SHEET_RULES + [{"when": "package_unavailable", "value": "Already purchased"}])
            ok(v == "ok" and nv.taps == ["card", "purchase", "signin"], "(đối chứng) có bằng chứng (hộp mật khẩu, đủ bước) + nhãn âm → chữ thành công thắng: đã mua", (v, why, nv.taps))
        finally:
            jobflow.JobFlow.NEG_GRACE = grace
        m = "Kẹt sau đăng nhập ở bước «Mua 1. Tap chữ «{{package.ocr_text}}»» — bước không làm được / màn hình không như mong đợi (xem ảnh lỗi)"
        both = [jobflow.hold_message(m, s, True) for s in ("open", "maybe")]
        ok(all(len(x) <= 300 and "mua thành công" in x and "đơn từng treo" in x and "KHÔNG bấm «Purchase»" in x and "Mua 1. Tap chữ" in x for x in both),
           "lời treo vừa có hộp «mua thành công» vừa có bảng mua: ≤ 300 ký tự, vẫn đọc được bước hỏng", both)
        # biến thể: mốc tiền là bước «bấm chữ» thường (chỉ nhìn một lần) / kịch bản không khai mốc, không bảng mua — kịch bản có bước chờ hộp mật khẩu
        ask = {"type": "wait_text", "text": "Sign in with Apple ID|Enter the password for", "timeout": 3}
        plain = [card, {"type": "wait_text", "text": "Product Details", "timeout": 10}, {"type": "tap_text", "text": "Purchase", "money": True, "timeout": 3}]
        for k in (2, 3, 4, 6):
            nv = DetailBoxNav(Clock, k)
            v, why, marks, fl = buy_one(nv, plain + [ask])
            ok(v != "ok" and (v == "uncertain") == (len(marks) == 1), "mốc tiền ở bước «bấm chữ» thường, hộp cũ hiện sau lần nhìn thứ %d → không tính là đã mua" % k, (v, why, nv.taps))
        nv = OldBoxNav(Clock, "opening", appear=3)
        v, why, marks, fl = buy_one(nv, [card, {"type": "tap_text", "text": "Purchase", "timeout": 3}, ask], lazy=False)
        ok(v == "uncertain", "kịch bản không khai mốc + không bảng mua, hộp cũ hiện sau cú bấm ô gói → đối soát", (v, why, nv.taps))
        nv = OldBoxNav(Clock, "opening", appear=3)
        v, why, marks, fl = buy_one(nv, [card, {"type": "tap_text", "text": "Purchase", "timeout": 3}], lazy=False)
        ok(v == "ok" and not fl._proof_means([card, {"type": "tap_text", "text": "Purchase"}]) and fl._proof_means(steps3),
           "(CÒN HỞ, ghi lại) kịch bản đời cũ không có phương tiện bằng chứng nào → vẫn chỉ dựa vào cú chạm như trước giờ", (v, why))
        nv = OldBoxNav(Clock, "opening", appear=3)
        v, why, marks, fl = buy_one(nv, steps3, bought=1)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [], "gói thứ 2: hộp thành công hiện lại sau cú bấm ô gói → không tính, không bấm «Purchase»", (v, why, nv.taps))
    finally:
        stepexec.time, jobflow.time, stepexec._sleep = real


class AppleBoxNav(SheetNav):
    """SheetNav + hộp iOS «You're all set» sau khi gõ mật khẩu (đơn thật 2026-12-23, job #27). `ignore`: hộp phớt lờ chừng này cú bấm «OK» đầu
    (None = không bao giờ đóng); `self_close`: hộp TỰ đóng ở lần chụp thứ N kể từ lúc hiện. Đóng rồi thì game hiện «Purchase Successful» với nút
    «OK» ở ĐÚNG chỗ nút của hộp Apple (cú bấm thừa sẽ trúng nó)."""
    OK_AT = (667, 430)

    def __init__(self, clock, ignore=0, self_close=None, **kw):
        super().__init__(clock, **kw)
        self.ignore, self.self_close, self.apple_shots, self.apple_at = ignore, self_close, 0, []

    def tick(self):
        super().tick()
        if self.state == "done" and not self.apple_shots:
            self.state, self.box_taps = "apple", 0
        if self.state == "apple":
            self.apple_shots += 1
            if self.self_close and self.apple_shots > self.self_close:
                self.state = "done"

    def lines(self):
        if self.state != "apple":
            return super().lines()
        self.state = "opening"
        try:
            game = super().lines()
        finally:
            self.state = "apple"
        return game + [("You're all set.", 667, 300, 200, 34), ("Your purchase was successful.", 667, 350, 380, 30), ("OK", 667, 430, 60, 34)]

    def click(self, x, y, label):
        near = abs(x - self.OK_AT[0]) <= 30 and abs(y - self.OK_AT[1]) <= 20
        if self.state == "apple" and near:
            self.taps.append("apple_ok")
            self.apple_at.append(self.clock.t)
            self.box_taps += 1
            if self.ignore is not None and self.box_taps > self.ignore:
                self.state = "done"
        elif self.state == "done" and near:
            self.taps.append("game_ok")
            self.state, self.pw_shots, self.apple_shots = "list", 0, 0
        else:
            super().click(x, y, label)


class LateAppleNav(AppleBoxNav):
    """AppleBoxNav + hộp «Purchase Successful» cũ trượt vào ngay sau cú bấm «Purchase», hộp mật khẩu chỉ hiện sau `slow` lần chụp."""
    old = False

    def __init__(self, clock, slow, **kw):
        super().__init__(clock, **kw)
        self.slow = slow

    def tick(self):
        if self.state == "waiting":
            self.countdown -= 1
            if self.countdown <= 0:
                self.state = "pw"
            return
        super().tick()

    def lines(self):
        ls = super().lines() if self.state != "waiting" else [("Starter Set: Luis Suá", 407, 70, 520, 57)]
        return ls + (LATE_BOX if self.old else [])

    def click(self, x, y, label):
        super().click(x, y, label)
        if self.taps[-1] == "purchase":
            self.old, self.state, self.countdown = True, "waiting", self.slow
        elif self.taps[-1] == "game_ok":
            self.old = False


class AppleLabelNav(AppleBoxNav):
    """AppleBoxNav, trên màn có nhãn «Already purchased» (khớp một luật ÂM) từ lúc mua xong. `game_ok`=False: hộp Apple đóng rồi mà game KHÔNG hiện «Purchase
    Successful»; `declined`: Apple từ chối — không có hộp «You're all set» nào, chỉ có nhãn."""

    def __init__(self, clock, game_ok=True, declined=False, **kw):
        super().__init__(clock, **kw)
        self.game_ok, self.declined = game_ok, declined

    def tick(self):
        if self.state in ("done", "end") and (self.apple_shots or self.declined):
            self.state = "end" if self.declined or not self.game_ok else self.state
            return
        super().tick()
        if self.declined and self.state == "apple":
            self.state = "end"

    def lines(self):
        ls = [("Starter Set: Luis Suá", 407, 70, 520, 57)] if self.state == "end" or (self.state == "done" and not self.game_ok) else super().lines()
        return ls + ([("Already purchased", 200, 650, 200, 30)] if self.state in ("apple", "done", "end") else [])


def before_1223(script):
    """Kịch bản như TRƯỚC đợt 2026-12-23 (chưa có hai luật «OK» / «Purchase Successful» và `repeat` của hộp Apple) — dữ liệu máy thật lúc chưa vá."""
    s = json.loads(json.dumps(script))
    s["rules"] = [r for r in s["rules"] if r.get("text") not in ("OK|0K", "Purchase Successful")]
    for st in s["orders"]["steps"]["purchase"]:
        for c in st.get("cases") or []:
            c.pop("repeat", None)
            c.pop("repeat_gap", None)
    return s


def patched_defaults():
    """(kịch bản TRƯỚC đợt 2026-12-23 sau khi chạy ops/may-phu/ipf_patch_data.py, (…, lời lần chạy 1, lời lần chạy 2, lời khi chạy trên tệp mặc định)) — chạy bộ
    vá thật trên bản sao tạm."""
    import subprocess
    tmp = tempfile.mkdtemp(prefix="patch-")
    try:
        p = os.path.join(tmp, "groups.json")
        shutil.copy2(os.path.join(APP, "defaults", "groups.json"), p)
        run = lambda *a: subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(APP), "ops", "may-phu", "ipf_patch_data.py"), p, *a],
                                        capture_output=True, encoding="utf-8", timeout=60)
        shipped = run()                                  # tệp mặc định đi kèm bản cài đã có đủ → 0 chỗ sửa
        d = json.load(open(p, encoding="utf-8"))
        d[0]["scripts"][0] = before_1223(d[0]["scripts"][0])
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        before = open(p, encoding="utf-8").read()
        dry = run("--dry")
        same = open(p, encoding="utf-8").read() == before
        first, second = run(), run()
        return json.load(open(p, encoding="utf-8"))[0]["scripts"][0], (same and dry.returncode == 0, first.stdout[-600:] + first.stderr[-400:], second.stdout, shipped.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def apple_box_tests():
    """Hộp iOS «You're all set» có lúc không nhận cú bấm (job #27: 2 cú bấm rồi thôi → đối soát oan): bấm lại đủ lâu, chỉ khi hộp CÒN đó."""
    print("== Hộp Apple «You're all set» không đóng: bấm lại «OK» có giới hạn, chỉ khi còn thấy hộp; không đóng → đối soát nói rõ Apple đã báo xong ==")
    import types
    shipped = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    old_steps = before_1223(shipped)["orders"]["steps"]["purchase"]
    d2, (dry_ok, out1, out2, out0) = patched_defaults()
    ok("so cho sua: 0" in out0 and d2["rules"] == shipped["rules"] and d2["orders"]["steps"] == shipped["orders"]["steps"]
       and "so cho sua: 3" in out1 and len(shipped["rules"]) <= 12,
       "kịch bản mặc định đi kèm bản cài = kịch bản cũ + bộ vá (3 chỗ); bộ vá chạy trên tệp mặc định → 0 chỗ sửa; đủ chỗ trong 12 luật", (out0[-80:], len(shipped["rules"])))
    new_steps = d2["orders"]["steps"]["purchase"]
    is_apple = lambda st: st.get("type") == "tap_if" and any(str(c.get("text")).startswith("You're all set") for c in st.get("cases") or [])
    old_step, new_step = next(s for s in old_steps if is_apple(s)), next(s for s in new_steps if is_apple(s))
    ok(dry_ok and "so cho sua: 0" in out2 and "so cho sua: 0" not in out1 and [r for r in d2["rules"] if r.get("in_nav")] == [OK_RULE]
       and {"text": "Purchase Successful", "tap": "OK|0K", "before_buy": True} in d2["rules"],
       "bộ vá: --dry không ghi; chạy lần 2 = 0 chỗ sửa; có luật «OK» của chặng vào gói + luật hộp mua cũ trước khi mua", (out1, out2[-200:]))

    class Clock:
        t = 0.0
    real = (stepexec.time, jobflow.time, stepexec._sleep)
    stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + max(0.01, s)),
                                                         strftime=time.strftime, monotonic=lambda: Clock.t)
    stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))

    def run(nv, apple_step, qty=2, rules=None):
        gw = HoldGw()
        fl = jobflow.JobFlow(nv, gw, {"id": "J", "run": 1, "items": [{"code": "s", "name": "Starter Set", "ocr_text": "Starter Set: Luis Suárez", "price_text": "$0.99",
                                                                    "price": 99, "currency": "USD", "qty": qty}]}, {"rules": rules or SHEET_RULES},
                             {"login": [], "otp": [], "nav": [], "purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}, old_steps[1], old_steps[2], apple_step],
                              "after": [{"type": "tap_text", "text": "OK|0K", "optional": True}], "finish": []},
                             opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda *a, **k: None)
        fl.session, fl.reached_nav = "in", True
        fl._flow = lambda: fl._after_login({})
        return fl.run(), fl
    try:
        # (a) hộp phớt lờ 3 cú bấm đầu, cú thứ 4 đóng → gói tính là đã mua, mua tiếp gói sau. Dữ liệu cũ: 2 cú bấm rồi thôi (đối chứng — job #27)
        nv = AppleBoxNav(Clock, ignore=3, look=1.0)
        out, fl = run(nv, old_step)
        ok(out.result == "review" and nv.taps.count("purchase") == 1 and nv.taps.count("apple_ok") == 2, "(đối chứng) dữ liệu bước CŨ: 2 cú bấm rồi thôi → đối soát, gói sau chưa mua",
           (out.result, nv.taps))
        nv = AppleBoxNav(Clock, ignore=3, look=1.0)
        out, fl = run(nv, new_step)
        ok(out.result == "done" and fl.bought == 2 and nv.taps == ["card", "purchase"] + ["apple_ok"] * 4 + ["game_ok"] + ["card", "purchase"] + ["apple_ok"] * 4 + ["game_ok"],
           "dữ liệu ĐÃ VÁ: hộp phớt lờ 3 cú bấm, cú thứ 4 đóng → «Purchase Successful» → tính là đã mua, mua tiếp gói sau", (out.result, out.message, nv.taps))
        nv = AppleBoxNav(Clock, ignore=0, look=1.0)
        out, fl = run(nv, new_step, qty=1)
        ok(out.result == "done" and nv.taps == ["card", "purchase", "apple_ok", "game_ok"], "hộp đóng ngay ở cú bấm đầu → một cú bấm, như trước", (out.result, nv.taps))
        # hộp «Purchase Successful» CŨ trượt vào lúc chờ hộp mật khẩu (hiện chậm), rồi mua THẬT xong: hộp của Apple là bằng chứng → vẫn tính đã mua
        nv = LateAppleNav(Clock, slow=4, look=5.0)
        out, fl = run(nv, new_step)
        ok(out.result == "done" and fl.bought == 2 and nv.taps == ["card", "purchase", "apple_ok", "game_ok"] * 2,
           "hộp cũ trượt vào + hộp mật khẩu hiện chậm + mua thật thành công («You're all set») → ĐÃ MUA, mua tiếp gói sau", (out.result, out.message, nv.taps))
        nv = LateAppleNav(Clock, slow=4, look=5.0, ok_after=None)
        out, fl = run(nv, new_step)
        ok(out.result == "review" and nv.taps == ["card", "purchase"] and fl.bought == 0, "…cùng cảnh mà Apple không bao giờ báo xong → đối soát, không mua gói sau",
           (out.result, out.message, nv.taps))
        # (R2) đã thấy hộp «You're all set» = Apple ĐÃ trừ tiền: nhãn khớp luật ÂM đứng yên trên màn không bao giờ được kết luận «chưa mua»
        for neg in ("package_unavailable", "purchase_fail", "payment_problem"):
            rules = SHEET_RULES + [{"when": neg, "value": "Already purchased"}]
            for nv, label in ((AppleLabelNav(Clock, look=1.0, game_ok=False), "hộp Apple đã đóng, game không hiện thông báo"),
                              (AppleLabelNav(Clock, look=1.0, ignore=None), "hộp Apple không bao giờ đóng (kiểu job #27)")):
                out, fl = run(nv, new_step, rules=rules)
                ok(out.result == "review" and fl.risky is True and nv.taps.count("purchase") == 1 and out.message.startswith("Apple ĐÃ báo mua thành công"),
                   "đã thấy hộp Apple + nhãn «%s» (%s) → ĐỐI SOÁT, lời báo nói Apple đã báo xong; không mua gói sau" % (neg, label), (out.result, out.message, nv.taps))
            # hộp Apple chỉ lộ ra MỘT lần nhìn trong lúc đang đọc kết quả (bước mua không bắt được) → cũng chặn mọi kết luận âm
            seen, real_text = [], stepexec._screen_text
            fl = jobflow.JobFlow(None, None, {"id": "J", "items": []}, {"rules": rules}, {"purchase": [new_step]}, opts={"purchase_wait": 60})
            stepexec._screen_text = lambda _n: (seen.append(1), setattr(Clock, "t", Clock.t + 1), "already purchased" + (" you're all set" if len(seen) == 1 else ""))[2]
            try:
                r = fl._read_result(["purchase_success", neg])
            finally:
                stepexec._screen_text = real_text
            ok(r == (None, None) and fl._store_ok is True, "hộp Apple thấy một lần lúc đọc kết quả, rồi nhãn «%s» đứng yên tới hết giờ → không kết luận âm" % neg, (r, len(seen)))
            nv = AppleLabelNav(Clock, look=1.0, declined=True)
            out, fl = run(nv, new_step, rules=rules)
            ok(out.result == "failed" and fl.risky is False and "Apple ĐÃ" not in out.message, "(đối chứng) KHÔNG có hộp Apple + nhãn «%s» ổn định → vẫn kết luận âm" % neg,
               (out.result, out.message, nv.taps))
            nv = AppleLabelNav(Clock, look=1.0)
            out, fl = run(nv, new_step, qty=1, rules=rules)
            ok(out.result == "done", "(đối chứng) hộp Apple + chữ thành công của game + nhãn «%s» → đã mua" % neg, (out.result, out.message))
        # (b) không bao giờ đóng → ≥ 5 cú bấm trải ≥ 120 giây (kể cả máy đọc màn hình nhanh) → đối soát, lời báo nói rõ Apple đã báo thành công
        for look in (0.2, 1.0, 5.0):
            nv = AppleBoxNav(Clock, ignore=None, look=look)
            out, fl = run(nv, new_step)
            n, span = len(nv.apple_at), (nv.apple_at[-1] - nv.apple_at[0]) if nv.apple_at else 0
            ok(out.result == "review" and nv.taps.count("purchase") == 1 and 5 <= n <= 10 and span >= 120 and out.message.startswith("Apple ĐÃ báo mua thành công («You're all set»)")
               and "kiểm coin trong game" in out.message and "hộp không đóng" in out.message and len(out.message) <= 500 and fl.risky is True,
               "hộp không bao giờ đóng (mỗi lần nhìn %g s) → %d cú bấm trải %d s → ĐỐI SOÁT với lời báo rõ, không mua gói sau" % (look, n, span), (out.result, out.message, n, span))
        nv = SheetNav(Clock, eats=None)
        out, fl = run(nv, new_step)
        ok(out.result == "review" and "Apple ĐÃ báo" not in out.message, "(đối chứng) chưa từng thấy hộp xác nhận của Apple → lời đối soát như cũ", out.message)
        # (c) hộp TỰ đóng ở bất kỳ lần nhìn nào (kể cả đúng lúc con trỏ tới nút; nút «OK» của game nằm ĐÚNG chỗ đó) → không cú bấm nào rơi xuống
        bad = []
        for k in range(1, 45):
            nv = AppleBoxNav(Clock, ignore=None, self_close=k, look=1.0)
            out, fl = run(nv, new_step, qty=1)
            extra = [t for t in nv.taps if t not in ("card", "purchase", "apple_ok")]
            if out.result != "done" or extra not in ([], ["game_ok"]) or (extra and nv.taps[-1] != "game_ok") or getattr(fl, "bills", 0) != 1:
                bad.append((k, out.result, nv.taps))
        ok(not bad, "hộp tự đóng ở lần nhìn thứ 1…44 → không có cú bấm thừa nào (nút «OK» của game chỉ được bấm ở bước «Sau khi mua»)", bad[:4])
        # số lần bấm lại RIÊNG của một trường hợp không lan sang trường hợp khác — nhất là «Confirmation» → «Buy» (bấm lặp = có thể mua hai lần)
        for extra, label in (({}, "dữ liệu đã vá"), ({"repeat": 9}, "bước khai `repeat: 9`"), ({"cases": [{"text": "Confirmation", "tap": "Buy", "repeat": 9}]}, "trường hợp «Buy» khai `repeat: 9`")):
            nv = AppleBoxNav(Clock, look=0.5)
            nv.state = "list"
            nv.lines = lambda: [("Confirmation", 667, 300, 200, 30), ("Buy", 760, 430, 60, 30)]
            with stepexec.careful_ocr(nv):
                r = stepexec.exec_step(nv, dict(new_step, **extra), {})
            ok(r[0] is False and len(nv.taps) == 2, "giai đoạn mua: hộp «Confirmation» → «Buy» không đóng → tối đa 2 cú bấm như cũ (%s)" % label, (r, nv.taps))
    finally:
        stepexec.time, jobflow.time, stepexec._sleep = real


class ProofNav(SheetNav):
    """SheetNav chạy ĐỦ các bước mua của kịch bản mặc định (bảng mua → hộp mật khẩu → gõ → «Sign In»), máy trả lời được cả việc gõ. Các mốc hộp Apple:
      apple: hộp Apple của CHÍNH lần mua — "box" = hiện sau «Sign In», bấm OK thì đóng, game báo xong · None = không bao giờ hiện, game báo xong luôn ·
             "read" = chỉ lộ ở lần nhìn ĐẦU lúc đọc kết quả · "both" = lúc đọc kết quả hiện cùng màn với chữ của game;
      game_ok=False: game không bao giờ báo xong; label: nhãn khớp luật ÂM có trên màn sau khi mua;
             "last" = chữ của game có trước, hộp Apple chỉ hiện từ lần nhìn THỨ HAI lúc đọc kết quả (= lần nhìn cuối);
      old: hộp Apple CŨ hiện ở trạng thái đó ("list" / "opening" / "detail" / "pw"); old_looks: hộp cũ ở "list" tự đóng sau chừng này lần chụp;
      old_after: hộp cũ chỉ hiện sau chừng này lần chụp; old_game: hộp «Purchase Successful» CŨ của game hiện ngay sau cú bấm «Purchase», hộp mật khẩu
      tới sau chừng này lần chụp; reject: board TỪ CHỐI lệnh bấm nút của bảng mua, đúng lúc đó cả hai hộp cũ hiện ra."""
    PW = {"Password": (667, 380), "Sign In": (760, 440)}
    BOX = [("You're all set.", 667, 300, 200, 34), ("Your purchase was successful.", 667, 350, 380, 30), ("OK", 667, 430, 60, 34)]

    def __init__(self, clock, apple="box", game_ok=True, label=False, old=None, old_looks=None, old_after=0, old_game=0, reject=False, **kw):
        super().__init__(clock, ok_after=None, look=1.0, **kw)
        self.apple, self.game_ok, self.label, self.old, self.old_looks = apple, game_ok, label, old, old_looks
        self.old_after, self.old_game, self.reject, self.shots = old_after, old_game, reject, 0
        self.reading, self.reads, self.cmds = False, 0, []
        self.e.find_text = lambda needle, img=None, **k: next(((x, y) for t, x, y, *_r in self.lines() if norm_text(t) == norm_text(needle)), None) or next(
            ((x, y) for t, x, y, *_r in self.lines() if norm_text(needle) in norm_text(t)), None)
        send = self.h.send

        def sent(cmd, wait=0.5):
            self.cmds.append(cmd)
            if self.reject and cmd == "click" and self.state == "sheet":
                self.state = "refused"
                return "ERR busy"
            return send(cmd, wait)
        self.h.send = sent

    def read_started(self):
        self.reading = True

    def tick(self):
        super().tick()
        self.shots += 1
        if self.state == "pwwait":
            self.countdown -= 1
            if self.countdown <= 0:
                self.state = "pw"
        if self.reading:
            self.reads += 1
        if self.old == "list" and self.old_looks is not None and self.state == "list":
            self.old_looks -= 1
            if self.old_looks < 0:
                self.old = None

    def lines(self):
        if self.state in ("pwwait", "refused"):
            return [("Starter Set: Luis Suá", 407, 70, 520, 57), ("Purchase Successful", 400, 200, 330, 40)] + (self.BOX if self.state == "refused" else [])
        if self.state in ("apple", "end"):
            ls = [("Starter Set: Luis Suá", 407, 70, 520, 57)]
            game = [("Purchase Successful", 400, 200, 330, 40)] if self.game_ok else []
            if self.state == "apple":
                ls += self.BOX
            elif self.apple == "read":
                ls += [] if not self.reading else self.BOX if self.reads <= 1 else game
            elif self.apple == "both":
                ls += (game + self.BOX) if self.reading else []
            elif self.apple == "last":
                ls += game + (self.BOX if self.reads >= 2 else [])
            else:
                ls += game
            return ls + ([("Already purchased", 200, 650, 200, 30)] if self.label else [])
        ls = super().lines()
        if self.state == "pw":
            ls = ls + [("Password", 667, 380, 120, 30)]
        return ls + (self.BOX if self.old == self.state and self.shots >= self.old_after else [])

    def click(self, x, y, label):
        if self.state == "sheet" and self.old_game:
            super().click(x, y, label)
            if self.state == "pw":
                self.state, self.countdown = "pwwait", self.old_game
        elif self.state == "pw":
            hit = next((n for n, at in self.PW.items() if at == (x, y)), "other")
            self.taps.append(hit)
            if hit == "Sign In":
                self.state = "apple" if self.apple == "box" else "end"
        elif self.state == "apple" and (x, y) == (667, 430):
            self.taps.append("apple_ok")
            self.state = "end"
        elif self.state == "detail" and (x, y) == (1150, 690):
            self.taps.append("purchase")
            self.state = "apple" if self.apple == "box" else "end"
        else:
            super().click(x, y, label)


def store_proof_tests():
    """«BỊT HẲN» (chủ dự án chốt 2026-12-23): kịch bản có trường hợp `shot: store` → chỉ tính «đã nạp» khi ĐÃ THẤY hộp Apple «You're all set» của chính
    lần mua; không thấy → đối soát. Kịch bản không có trường hợp đó → như trước giờ."""
    print("== Bằng chứng mua: chỉ «đã nạp» khi đã thấy hộp Apple «You're all set» của chính lần mua (kịch bản có `shot: store`) ==")
    import types
    full = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]["purchase"]
    full = [{"type": "tap_text", "text": "{{package.ocr_text}}"}] + full[1:]              # (máy giả không có ô gói ghép giá)
    noshot = json.loads(json.dumps(full))
    for st in noshot:
        for c in st.get("cases") or []:
            c.pop("shot", None)
    pv = {"package.ocr_text": "Starter Set: Luis Suárez", "package.price_text": "$0.99", "package.price": "99", "package.currency": "USD",
          "package.name": "Starter Set", "package.code": "s", "apple.password": "pw-test"}
    said = "game báo «nạp thành công» nhưng chưa thấy hộp xác nhận của Apple («You're all set») của lần mua này"

    class Clock:
        t = 0.0
    real = (stepexec.time, jobflow.time, stepexec._sleep)
    stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + max(0.01, s)),
                                                         strftime=time.strftime, monotonic=lambda: Clock.t)
    stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))

    def buy(nv, plist=full, rules=SHEET_RULES, name="Starter Set", lazy=True, tweak=None):
        Clock.t, marks = 0.0, []
        fl = jobflow.JobFlow(nv, None, {"id": "J", "items": [{"code": "s", "qty": 1}]}, {"rules": rules},
                             {"login": [], "otp": [], "nav": [], "purchase": plist, "after": [], "finish": []},
                             opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda *a, **k: None)
        nv.evidence = fl._on_shot                         # như JobFlow.run
        read = fl._read_result
        fl._read_result = lambda fresh: (nv.read_started(), read(fresh))[1]
        fl.success_looks, look = 0, fl._success_look

        def counted(store):
            fl.success_looks += 1
            return look(store)
        fl._success_look = counted
        if tweak:
            tweak(fl)
        with stepexec.careful_ocr(nv):
            v, why = fl._buy_one({"code": "s", "name": name, "qty": 1}, dict(pv), (lambda: marks.append(1)) if lazy else None)
        return v, why, marks, fl
    whole = ["card", "purchase", "Password", "Sign In"]
    try:
        # (i) hộp Apple + chữ thành công → đã mua
        nv = ProofNav(Clock)
        v, why, marks, fl = buy(nv)
        ok(v == "ok" and nv.taps == whole + ["apple_ok"] and fl.risky is False and len(marks) == 1, "đã thấy hộp Apple + game báo thành công → ĐÃ MUA", (v, why, nv.taps))
        # (ii) hộp mật khẩu đã hiện, các bước chạy đủ, game báo thành công, KHÔNG có hộp Apple → đối soát với lời mới
        nv = ProofNav(Clock, apple=None)
        v, why, marks, fl = buy(nv)
        out = fl._finalize(why)
        ok(v == "uncertain" and nv.taps == whole and fl.risky is True and why.startswith(said) and "kiểm coin trong game" in why and len(why) <= fl.WHY_MAX
           and out.result == "review" and out.message == why,
           "hộp mật khẩu đã hiện, đủ bước, game báo thành công nhưng KHÔNG thấy hộp Apple → ĐỐI SOÁT, lời nói thẳng điều đó", (v, why, nv.taps))
        v, why, marks, fl = buy(ProofNav(Clock, apple=None), name="Gói dài " * 80)
        ok(v == "uncertain" and len(why) == fl.WHY_MAX and why.startswith(said), "tên gói rất dài → lời ≤ WHY_MAX, câu chính còn nguyên", why)
        for neg in ("package_unavailable", "purchase_fail", "payment_problem"):
            v, why, marks, fl = buy(ProofNav(Clock, apple=None, label=True), rules=SHEET_RULES + [{"when": neg, "value": "Already purchased"}])
            ok(v == "uncertain" and fl.risky is True and why.startswith(said), "…thêm nhãn «%s» trên màn → vẫn ĐỐI SOÁT, không kết luận âm" % neg, (v, why))
        # (iii) cùng cảnh, kịch bản KHÔNG có trường hợp `shot: store` → như trước giờ (hộp mật khẩu + đủ bước là đủ)
        for apple in (None, "box"):
            nv = ProofNav(Clock, apple=apple)
            v, why, marks, fl = buy(nv, plist=noshot)
            ok(v == "ok" and fl.risky is False and fl._store_alts(noshot) == [] and fl._proof_means(noshot),
               "kịch bản không có `shot: store` (hộp Apple %s) → như trước giờ: đã mua" % ("có hiện" if apple else "không hiện"), (v, why, nv.taps))
        # (iv) hộp Apple chỉ thấy lúc đọc kết quả
        for apple, label in (("read", "một lần nhìn TRƯỚC chữ của game"), ("both", "CÙNG lần nhìn với chữ của game")):
            nv = ProofNav(Clock, apple=apple)
            v, why, marks, fl = buy(nv)
            ok(v == "ok" and nv.taps == whole and fl.risky is False, "hộp Apple chỉ thấy lúc đọc kết quả, %s → ĐÃ MUA" % label, (v, why, nv.taps))
        # (v) hộp Apple của lần mua TRƯỚC còn mở lúc bắt đầu mua → không mua; tự đóng kịp thì mua như thường
        nv = ProofNav(Clock, old="list")
        v, why, marks, fl = buy(nv)
        ok(v == "stale" and nv.taps == [] and set(nv.cmds) <= {"home"} and marks == [] and not fl.money_touched() and "của Apple" in why and "lần mua trước" in why,
           "hộp Apple cũ còn mở tới hết giờ chờ → KHÔNG mua, chưa một lệnh bấm / gõ nào xuống board (chỉ cất con trỏ), chưa báo mốc tiền", (v, why, nv.cmds))
        # …trên đường chạy thật (web có «login_hold»): đơn TREO, lời treo nói đúng là hộp của Apple
        nv, gw = ProofNav(Clock, old="list"), HoldGw()
        fl = jobflow.JobFlow(nv, gw, {"id": "J", "run": 1, "items": [{"code": "s", "name": "Starter Set", "ocr_text": pv["package.ocr_text"], "qty": 1}]},
                             {"rules": SHEET_RULES}, {"login": [], "otp": [], "nav": [], "purchase": full[:3] + full[-1:], "after": [], "finish": []},
                             opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda *a, **k: None, features=frozenset(("login_hold",)))
        fl.session, fl.reached_nav = "in", True
        fl._flow = lambda: fl._after_login({})
        out = fl.run()
        ok(len(gw.holds) == 1 and "hộp xác nhận mua của Apple" in gw.holds[0]["message"] and gw.stages == [] and nv.taps == [] and not fl.money_touched(),
           "hộp Apple cũ còn mở, web có «login_hold» → TREO, lời treo nói rõ hộp xác nhận mua của Apple còn mở; chưa bấm gì", (gw.holds, out.result, nv.taps))
        nv = ProofNav(Clock, old="list", old_looks=2)
        v, why, marks, fl = buy(nv)
        ok(v == "ok" and nv.taps == whole + ["apple_ok"], "hộp Apple cũ tự đóng trong lúc chờ → mua như thường", (v, why, nv.taps))
        v, why, marks, fl = buy(ProofNav(Clock, old="list"), plist=noshot)
        ok(v == "ok", "(đối chứng) kịch bản không có `shot: store` → không biết hộp Apple, như trước giờ", (v, why))
        # hộp Apple cũ trượt vào SAU vòng kiểm màn sạch: thấy trước cú trả tiền thì không bao giờ là bằng chứng của lần mua này
        nv = ProofNav(Clock, old="pw")
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and fl.risky is True and why.startswith(said) and "TRƯỚC cú trả tiền" in why and len(why) <= fl.WHY_MAX and fl._finalize(why).message == why,
           "hộp Apple đã có ngay TRƯỚC cú «Sign In» → không nhận hộp Apple nào làm bằng chứng → ĐỐI SOÁT", (v, why, nv.taps))
        peek = [full[0], {"type": "wait_text", "text": "You're all set", "timeout": 3, "shot": "store", "optional": True}] + full[1:]
        nv = ProofNav(Clock, apple=None, old="opening", appear=4)
        v, why, marks, fl = buy(nv, plist=peek)
        ok(v == "uncertain" and fl._store_ok is True and fl._store_mine is False and why.startswith(said) and fl._finalize(why).message == why,
           "bước chụp `store` TRƯỚC mốc tiền thấy hộp cũ, mua xong không có hộp mới → ĐỐI SOÁT", (v, why, nv.taps))
        nv = ProofNav(Clock, apple=None, game_ok=False, label=True, old="opening", appear=4)
        v, why, marks, fl = buy(nv, plist=peek, rules=SHEET_RULES + [{"when": "purchase_fail", "value": "Already purchased"}])
        ok(v == "uncertain", "…và hộp cũ đó vẫn chặn kết luận âm như trước giờ (không thành «thất bại»)", (v, why))
        plain = [full[0], {"type": "wait_text", "text": "Product Details", "timeout": 10}, {"type": "tap_text", "text": "Purchase", "money": True, "timeout": 3}, full[-1]]
        nv = ProofNav(Clock, old="detail", detail_button=True)
        v, why, marks, fl = buy(nv, plist=plain)
        ok(v == "failed_tool" and nv.taps == ["card"] and marks == [] and not fl.money_touched() and "của Apple" in why,
           "mốc tiền ở bước «bấm chữ» thường: hộp Apple cũ có trên màn ngay trước bước mốc → không bấm", (v, why, nv.taps))
        # hộp hiện GIỮA chính bước trả tiền (bước «nếu thấy» vừa bấm mua vừa đóng hộp) vẫn là của lần mua này
        both = [full[0], {"type": "tap_if", "money": True, "timeout": 10, "cases": [{"text": "Buy now?", "tap": "Purchase"}] + full[-1]["cases"][-1:]}]
        nv = ProofNav(Clock, detail_button=True)
        base = nv.lines
        nv.lines = lambda: [("Buy now?", 667, 300, 200, 30), ("Purchase", 1150, 690, 160, 40)] if nv.state == "detail" else base()
        v, why, marks, fl = buy(nv, plist=both)
        ok(v == "ok" and nv.taps == ["card", "purchase", "apple_ok"], "hộp Apple hiện ngay trong bước trả tiền, SAU cú bấm của nó → tính là của lần mua này", (v, why, nv.taps))
        # (vi) đã thấy hộp Apple mà game không xác nhận → như trước giờ
        nv = ProofNav(Clock, game_ok=False)
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and fl.risky is True and why.startswith("Apple ĐÃ báo mua thành công") and said not in why,
           "đã thấy hộp Apple mà game không xác nhận → vẫn ĐỐI SOÁT với lời «Apple ĐÃ báo…»", (v, why, nv.taps))
        # không có bước thấy hộp mật khẩu + hộp Apple chỉ lộ lúc đọc kết quả: trước giờ đối soát → GIỮ đối soát (không ca nào được nâng thành «đã mua»)
        nopw = [st for st in full if st.get("type") != "wait_text"]
        nopw[1] = {k: x for k, x in nopw[1].items() if k not in ("confirm", "confirm_wait", "retry")}
        nv = ProofNav(Clock, apple="both")
        v, why, marks, fl = buy(nv, plist=nopw)
        ok(v == "uncertain" and fl.risky is True, "không có bước thấy hộp mật khẩu, hộp Apple chỉ lộ lúc đọc kết quả → vẫn ĐỐI SOÁT như trước giờ", (v, why, nv.taps))
        # --- lời báo + ảnh của lần nhìn CUỐI: chữ của game có trước, hộp Apple THẬT hiện đúng lúc đó
        told, red = lambda fl, why: fl._finalize(why).message, "Apple ĐÃ báo mua thành công"       # (`red`: chuỗi web shop dựa vào để hiện cảnh báo)
        ref = ProofNav(Clock, apple=None)
        buy(ref)
        nv = ProofNav(Clock, apple="last")
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and fl.risky is True and why.startswith(red) and "còn trên màn" in why and "không tự tính là đã nạp" in why and "kiểm coin trong game" in why
           and said not in why and "chưa thấy game xác nhận" not in why and len(why) <= fl.WHY_MAX,
           "hộp Apple hiện ở lần nhìn cuối → vẫn ĐỐI SOÁT, lời mở đầu «Apple ĐÃ báo mua thành công», hộp còn trên màn, không câu nào mâu thuẫn", (v, why))
        ok([k for k, _d in fl._shots] == ["store"] and nv.cmds == ref.cmds and nv.shots == ref.shots,
           "…ảnh `store` gắn vào đơn từ CHÍNH lần chụp đó: không chụp thêm, không lệnh nào ra board", (fl._shots and fl._shots[0][0], nv.shots, ref.shots))
        ok(told(fl, why) == why, "…lời kết quả của đơn giữ nguyên, không ghép thêm câu nào", why)
        v, why, marks, fl = buy(ProofNav(Clock, apple="last"), tweak=lambda f: setattr(f, "_room", lambda extra=1: False))
        ok(v == "uncertain" and why.startswith(red) and fl._shots == [], "…hết chỗ cho ảnh → bỏ ảnh, lời báo vẫn đúng", (v, why))
        nv = ProofNav(Clock, apple="last")
        real_shot = nv.e.screenshot
        nv.e.screenshot = lambda: real_shot() if nv.reads < 1 else (nv.tick(), (_ for _ in ()).throw(RuntimeError("chụp lỗi")))[1]
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and why.startswith(said) and fl._shots == [], "…lần nhìn cuối chụp lỗi → như không thấy hộp, không lỗi gì thêm", (v, why))
        nv = ProofNav(Clock, apple="last", old="pw")
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and why.startswith(said) and "TRƯỚC cú trả tiền" in why and red not in told(fl, why), "hộp Apple đã có trước «Sign In» rồi còn ở lần nhìn cuối → KHÔNG nói «Apple ĐÃ báo»", why)
        nv = ProofNav(Clock, game_ok=False, old="pw")
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and why.startswith("Có thấy hộp «You're all set» của Apple nhưng nó đã có từ TRƯỚC") and red not in told(fl, why) and said not in why,
           "…và game không báo gì → nói đúng là chỉ có hộp cũ, không nói game đã báo thành công", why)
        # chưa cú bấm trả tiền nào chạy: giữ câu cũ «có thể của lần mua trước»
        nv = ProofNav(Clock, reject=True)
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and nv.taps == ["card"] and "có thể của lần mua trước" in why and "chưa có cú bấm trả tiền nào" in why and said not in why and red not in told(fl, why),
           "board từ chối cú bấm «Purchase», hai hộp cũ hiện ra → ĐỐI SOÁT, lời giữ ý «có thể của lần mua trước», không nói Apple đã báo", (v, why, nv.taps))
        # --- bằng chứng ghi xuống sổ (on_proof): câu của Apple ghi lúc thấy hộp, RÚT LẠI khi biết hộp là cũ / chưa có cú bấm trả tiền nào
        def proving(recs):
            def tweak(f):                                 # (như lúc run() đang mua gói đó, đã qua mốc tiền)
                f._marked, f._buying, f.on_proof = True, "Starter Set", lambda rec: recs.append(rec["said"])
            return tweak
        at = next(i for i, st in enumerate(full) if st.get("text") == "Sign In")
        early_shot = full[:at] + [{"type": "wait_text", "text": "You're all set", "timeout": 3, "shot": "store", "optional": True}] + full[at:]
        for kw, plist, label in ((dict(game_ok=False, old="pw"), early_shot, "đã chụp hộp Apple rồi mới biết nó có từ trước «Sign In»"), (dict(reject=True), full, "board từ chối cú bấm trả tiền")):
            recs, nv, at_sign = [], ProofNav(Clock, **kw), []
            click = nv.click
            nv.click = lambda x, y, lb, click=click, recs=recs, at_sign=at_sign: (at_sign.extend(recs[-1:] if (x, y) == ProofNav.PW["Sign In"] else []), click(x, y, lb))[1]
            v, why, marks, fl = buy(nv, plist=plist, tweak=proving(recs))
            ok(v == "uncertain" and jobflow.APPLE_SAID in recs and recs[-1] == "" and at_sign == ([""] if "Sign In" in nv.taps else []),
               "%s → sổ đã ghi lời của Apple thì ghi lại, bỏ lời đó (trước khi bấm tiếp)" % label, (v, recs, at_sign, nv.taps))
        recs = []
        v, why, marks, fl = buy(ProofNav(Clock), tweak=proving(recs))
        ok(v == "ok" and recs[-1:] == [jobflow.APPLE_SAID], "(đối chứng) hộp của chính lần mua → lời của Apple còn trong sổ", recs)
        # --- game đã báo thành công (thiếu hộp Apple) rồi đơn bị cắt ngang trước khi kết luận: lời đối soát vẫn nói điều game đã báo
        recs, got = [], []

        def cut(f):
            proving(recs)(f)
            got.append(f)
            f._store_on_screen = lambda plist: (_ for _ in ()).throw(ConnectionError("rớt cổng (giả)"))
        try:
            buy(ProofNav(Clock, apple=None), tweak=cut)
            cutted = False
        except ConnectionError:
            cutted = True
        out = got[0]._finalize("Bấm Dừng ngay")
        ok(cutted and recs[-1:] == [jobflow.GAME_SAID] and out.result == "review" and out.message.count(jobflow.GAME_SAID) == 1 and out.message.endswith("Bấm Dừng ngay"),
           "game báo nạp thành công rồi đơn bị cắt ngang → lời đối soát mở đầu bằng câu của game", (cutted, recs, out.message))
        # --- lần nhìn trước «Sign In»: chữ của game đã thấy từ trước → kịch bản không có hộp Apple để tìm thì KHÔNG nhìn thêm (như trước giờ)
        for plist, n, label in ((noshot, 0, "không có `shot: store` → không nhìn thêm"), (full, 1, "có `shot: store` → vẫn nhìn để tìm hộp Apple cũ")):
            nv = ProofNav(Clock, apple=None, old_game=3)
            v, why, marks, fl = buy(nv, plist=plist)
            ok(v == "uncertain" and nv.taps == whole and fl.success_looks == n, "chữ của game có trước hộp mật khẩu, kịch bản " + label, (v, why, fl.success_looks))
        v, why, marks, fl = buy(ProofNav(Clock), plist=noshot)
        ok(v == "ok" and fl.success_looks == 1, "(đối chứng) chưa thấy chữ của game → kịch bản nào cũng nhìn một lần trước «Sign In»", (v, fl.success_looks))
        # --- bước chỉ CHỜ / NHÌN chen giữa gõ mật khẩu và «Sign In» không làm lọt hộp Apple cũ
        at = next(i for i, st in enumerate(full) if st.get("text") == "Sign In")
        for gap in ([{"type": "wait", "seconds": 1}], [{"type": "wait", "seconds": 1}, {"type": "assert_text", "text": "Sign In"}, {"type": "wait_text", "text": "Cancel", "timeout": 3}]):
            nv = ProofNav(Clock, old="pw")
            v, why, marks, fl = buy(nv, plist=full[:at] + gap + full[at:])
            ok(v == "uncertain" and fl._store_old is True and why.startswith(said), "gõ mật khẩu → %d bước chờ / kiểm chữ → hộp Apple cũ có trước «Sign In» → ĐỐI SOÁT" % len(gap), (v, why, nv.taps))
        hard = full[:-1] + [{k: x for k, x in full[-1].items() if k != "optional"}]
        v, why, marks, fl = buy(ProofNav(Clock), plist=hard)
        ok(v == "ok" and fl._store_old is False, "bước có thao tác gần nhất là cú «Sign In» (không phải bước gõ) → hộp Apple thấy lúc đó là hộp THẬT: đã mua", (v, why))
        # --- hộp thấy ở đúng bước có thể trả tiền nhưng TRƯỚC lệnh đầu tiên ra board → không phải của lần mua này
        first = [{"type": "wait_text", "text": "You're all set", "timeout": 6, "shot": "store", "optional": True}, full[0], {"type": "tap_text", "text": "Purchase", "timeout": 5}]
        nv = ProofNav(Clock, apple=None, detail_button=True, old="list", old_after=5)
        v, why, marks, fl = buy(nv, plist=first, lazy=False)
        ok(v == "uncertain" and nv.taps == ["card", "purchase"] and fl._store_ok is True and fl._store_mine is False and why.startswith(said) and red not in told(fl, why),
           "hộp Apple thấy ở bước đầu, chưa lệnh nào ra board; bấm mua xong không có hộp mới → ĐỐI SOÁT", (v, why, nv.taps))
        # --- `shot: store` ở CẤP BƯỚC của «nếu thấy…» nhiều trường hợp: trường hợp thừa hưởng (đúng như stepexec.evidence)
        cases = [{"text": "You're all set|Bạn Đã Hoàn Tất", "tap": "OK"}, {"text": "Your purchase was successful", "tap": "OK"}]
        level = full[:-1] + [{"type": "tap_if", "timeout": 40, "optional": True, "until": "Purchase Successful", "shot": "store", "cases": cases}]
        alts = jobflow.JobFlow._store_alts
        ok(alts(level) == ["You're all set", "Bạn Đã Hoàn Tất", "Your purchase was successful"] and stepexec.shot_problem(level[-1], "purchase") == ""
           and alts([dict(level[-1], cases=[cases[0], dict(cases[1], shot="bill")])]) == ["You're all set", "Bạn Đã Hoàn Tất"]
           and alts([dict(full[-1], cases=[])]) == [] and alts([{"type": "wait_text", "text": "You're all set", "shot": "store"}]) == ["You're all set"],
           "chữ hộp Apple: trường hợp không khai `shot` thừa hưởng của bước, khai loại khác thì theo nó; bước không có trường hợp như cũ", alts(level))
        for apple, want in ((None, "uncertain"), ("box", "ok")):
            v, why, marks, fl = buy(ProofNav(Clock, apple=apple), plist=level)
            ok(v == want and (want == "ok" or why.startswith(said)), "`shot: store` ở cấp bước, hộp Apple %s → %s" % ("có" if apple else "không hiện", want), (v, why))
        # --- `shot: store` neo vào chữ của GAME: từ chối trước khi nhận đơn / trước khi đăng nhập
        pool = {"code": "p", "rules": SHEET_RULES + [{"when": "logged_out", "value": "Log in"}, {"when": "login_success", "value": "Home"}]}
        steps = lambda buy_steps: {"login": [{"type": "wait", "seconds": 1}], "nav": [], "purchase": buy_steps, "after": [], "finish": [{"type": "wait", "seconds": 1}]}
        shot = lambda text, kind="store": full[:-1] + [{"type": "wait_text", "text": text, "timeout": 5, "shot": kind, "optional": True}]
        good = {"kịch bản mặc định": full, "không có `shot: store`": noshot, "cấp bước": level, "ảnh `bill` neo chữ của game": shot("Purchase Successful", "bill")}
        ok(all(jobflow.validate(pool, steps(p)) == [] for p in good.values()), "kịch bản đúng → máy vẫn nhận đơn", {k: jobflow.validate(pool, steps(p)) for k, p in good.items()})
        bad = [shot("Purchase Successful"), shot("PURCHASE  successful"), shot("Purchase Successful eFootball Coins"), shot("You're all set|Purchase Successful"),
               full[:-1] + [dict(level[-1], cases=cases + [{"text": "Purchase Successful", "tap": "OK"}])],
               full[:-1] + [dict(full[-1], cases=full[-1]["cases"] + [{"text": "Purchase Successful", "tap": "OK", "shot": "store"}])]]
        said_bad = [jobflow.validate(pool, steps(p)) for p in bad]
        ok(all(len(m) == 1 and "GAME" in m[0] and "Purchase Successful".lower() in " ".join(m[0].lower().split()) and "`bill`" in m[0] and "You're all set" in m[0] for m in said_bad),
           "ảnh `store` neo vào chữ «nạp thành công» của game (cả viết dài hơn, một trong các cách viết, thừa hưởng từ bước) → KHÔNG nhận đơn, lời nói rõ cách sửa", said_bad)
        longer = dict(pool, rules=[{"when": "purchase_success", "value": "Your purchase was successful, coins added"}] + pool["rules"][1:])
        ok(len(jobflow.validate(longer, steps(shot("Your purchase was successful")))) == 1 and len(jobflow.validate(pool, steps(shot("You're all set {{package.name}}")))) == 1,
           "luật của game DÀI hơn mà chứa chữ neo → từ chối; chữ neo có {{biến}} (không so được trên màn) → từ chối")
        fl = jobflow.JobFlow(ProofNav(Clock), None, {"id": "J", "items": []}, pool, steps(bad[0]), opts={}, log=lambda *a, **k: None)
        try:
            fl._check_config({"apple.password": "pw-test"})
            err = ""
        except stepexec.ConfigError as e:
            err = str(e)
        ok("neo vào chữ «Purchase Successful»" in err and fl.nav.cmds == [], "bộ chạy đơn cũng từ chối, TRƯỚC khi đăng nhập tài khoản khách, chưa lệnh nào ra board", err)
        # lời của gói bị chặn vì hộp Apple cũ: không bảo «chạy lại»
        left = jobflow.JobFlow.STORE_LEFT
        ok("chạy lại" not in left and "gói này CHƯA mua" in left and "trước khi cho mua tiếp" in left and len(left) <= jobflow.HOLD_MSG_MAX, "lời «hộp Apple cũ còn mở» nói rõ gói này chưa mua, không bảo chạy lại", left)

        # --- CẢ ĐƠN trên đường chạy thật (JobFlow.run): bằng chứng của lần mua này không lan sang lần khác, dừng tay không làm mất lời báo
        class SeqNav(ProofNav):
            """ProofNav mua NHIỀU lần: `seq` = hộp Apple của từng lần mua; bước «Sau khi mua» bấm vào thông báo của game → về danh sách gói."""
            def __init__(self, clock, seq, **kw):
                super().__init__(clock, apple=seq[0], **kw)
                self.rest = list(seq[1:])

            def click(self, x, y, label):
                if self.state == "end" and (x, y) == (400, 200):
                    self.taps.append("game_ok")
                    self.state, self.reading, self.reads, self.pw_shots, self.button_taps = "list", False, 0, 0, 0
                    self.apple = self.rest.pop(0) if self.rest else self.apple
                else:
                    super().click(x, y, label)

        def order(nv, qtys=(1,), abort=None):
            Clock.t = 0.0
            items = [{"code": "s%d" % k, "name": "Starter Set %d" % (k + 1), "ocr_text": pv["package.ocr_text"], "price_text": "$0.99", "price": 99, "currency": "USD",
                      "qty": q} for k, q in enumerate(qtys)]
            fl = jobflow.JobFlow(nv, HoldGw(), {"id": "J", "run": 1, "items": items}, {"rules": SHEET_RULES},
                                 {"login": [], "otp": [], "nav": [], "purchase": full, "after": [{"type": "tap_text", "text": "Purchase Successful", "timeout": 5}], "finish": []},
                                 opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda *a, **k: None, abort=abort)
            read = fl._read_result
            fl._read_result = lambda fresh: (nv.read_started(), read(fresh))[1]
            fl.session, fl.reached_nav = "in", True
            fl._flow = lambda: fl._after_login({"apple.password": "pw-test"})
            return fl.run(), fl
        for qtys, label in (((2,), "một gói số lượng 2"), ((1, 1), "hai gói")):
            nv = SeqNav(Clock, ("box", "box"))
            out, fl = order(nv, qtys)
            ok(out.result == "done" and fl.bought == 2 and nv.taps == (whole + ["apple_ok", "game_ok"]) * 2, "(đối chứng) đơn %s, lần nào cũng có hộp Apple → nạp đủ" % label,
               (out.result, out.message, nv.taps))
            nv = SeqNav(Clock, ("box", None))
            out, fl = order(nv, qtys)
            ok(out.result == "review" and fl.bought == 1 and fl.risky is True and nv.taps == whole + ["apple_ok", "game_ok"] + whole and out.message.startswith(said) and red not in out.message
               and sum(i["qty_done"] for i in out.items) == 1,
               "đơn %s: lần 1 có hộp Apple, lần 2 KHÔNG có hộp nào → ĐỐI SOÁT, chỉ tính 1 lần, hộp của lần 1 không làm bằng chứng cho lần 2" % label,
               (out.result, out.message, out.items, nv.taps))
        # dừng tay SAU khi đã thấy hộp Apple của chính lần mua này (game chưa kịp báo) → lời báo vẫn có câu web dựa vào để cảnh báo «đã trừ tiền»
        nv = ProofNav(Clock, game_ok=False)
        out, fl = order(nv, abort=lambda: "apple_ok" in nv.taps)
        ok(out.result == "review" and fl.risky is True and nv.taps == whole + ["apple_ok"] and out.message.startswith(red) and "dừng máy" in out.message,
           "đã trả tiền + đã thấy hộp Apple, người vận hành dừng máy → ĐỐI SOÁT, lời mở đầu «Apple ĐÃ báo mua thành công» và nêu lý do dừng", (out.result, out.message, nv.taps))
        nv = ProofNav(Clock, apple=None, game_ok=False)
        out, fl = order(nv, abort=lambda: "Sign In" in nv.taps)
        ok(out.result == "review" and red not in out.message and "dừng máy" in out.message, "(đối chứng) dừng máy khi chưa thấy hộp Apple nào → ĐỐI SOÁT, không nói Apple đã báo",
           (out.result, out.message))
        nv = ProofNav(Clock, game_ok=False, old="pw")
        out, fl = order(nv, abort=lambda: "apple_ok" in nv.taps)
        ok(out.result == "review" and red not in out.message and "dừng máy" in out.message, "(đối chứng) dừng máy khi hộp Apple đã có từ trước «Sign In» → không nói Apple đã báo",
           (out.result, out.message))
        # --- kịch bản có bảng mua mà KHÔNG khai mốc tiền: «từ bước trả tiền» tính từ bước BẢNG MUA, không phải từ ô gói (ô gói chỉ mở bảng)
        nomark = [full[0], peek[1]] + [{k: x for k, x in st.items() if k != "money"} for st in full[1:]]
        nv = ProofNav(Clock, apple=None, old="opening", appear=4)
        v, why, marks, fl = buy(nv, plist=nomark, lazy=False)
        ok(stepexec.money_index(nomark) is None and v == "uncertain" and nv.taps == whole and fl._store_ok is True and fl._store_mine is False and why.startswith(said)
           and red not in told(fl, why), "không khai mốc: hộp Apple thấy SAU cú bấm ô gói nhưng TRƯỚC bước bảng mua, mua xong không có hộp mới → ĐỐI SOÁT", (v, why, nv.taps))
        nv = ProofNav(Clock)
        v, why, marks, fl = buy(nv, plist=nomark, lazy=False)
        ok(v == "ok" and nv.taps == whole + ["apple_ok"] and fl._store_mine is True, "không khai mốc: hộp Apple hiện SAU bước bảng mua → là của lần mua này: đã mua", (v, why, nv.taps))
        # --- `store` neo vào chữ không phải màn mua thành công: validate tự từ chối (không trông vào check_shots chạy trước đó)
        odd = jobflow.validate(pool, steps(shot("Confirmation")))
        ok(len(odd) == 1 and "«Confirmation»" in odd[0] and "không phải chữ cố định của màn mua thành công" in odd[0] and "`bill`" in odd[0],
           "ảnh `store` neo vào chữ không phải màn mua thành công → KHÔNG nhận đơn, lời nói rõ", odd)

        # --- ảnh `store` của hộp Apple thấy LÚC ĐỌC KẾT QUẢ (web dựa vào ảnh này / câu «Apple ĐÃ báo…» để cảnh báo «máy đã trả tiền»)
        def sent(fl, why):
            """Kết thúc đơn với web giả: [(số thứ tự, loại)] của các ảnh đã gửi."""
            got = []
            fl.gw = types.SimpleNamespace(upload_image=lambda jid, seq, kind, data, **k: got.append((seq, kind)) or {"ok": True})
            fl._finalize(why)
            return got
        ref = ProofNav(Clock, apple=None, game_ok=False)
        buy(ref)
        t_ref = Clock.t
        nv = ProofNav(Clock, apple="read", game_ok=False)
        v, why, marks, fl = buy(nv)
        same = (nv.cmds, nv.shots, Clock.t) == (ref.cmds, ref.shots, t_ref)
        got = sent(fl, why)
        ok(v == "uncertain" and why.startswith(red) and got == [(1, "store")] and same,
           "hộp Apple chỉ thoáng hiện lúc đọc kết quả, lần nhìn cuối không còn → đúng MỘT ảnh `store`; không thêm lần chụp, lệnh, thời gian nào", (v, why, got, same))
        nv = ProofNav(Clock, apple="read", game_ok=False, old="pw")
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and red not in why and sent(fl, why) == [(1, "store")],
           "…hộp Apple cũ có trước «Sign In» (lời không nói «Apple ĐÃ báo») → vẫn có ảnh `store`, web không mất cảnh báo", (v, why))
        nv = ProofNav(Clock, apple="both", game_ok=False)
        v, why, marks, fl = buy(nv)
        room, got = fl._room(), sent(fl, why)
        bill = fl._upload("bill", data=b"x")
        ok(v == "uncertain" and nv.reads > 5 and got == [(1, "store"), (2, "bill")] and room and bill, "đọc kết quả nhìn thấy cùng một hộp nhiều lần → vẫn một ảnh, ảnh bill lấy số kế tiếp",
           (nv.reads, got, room))
        nv = ProofNav(Clock, game_ok=False)
        stuck = nv.click
        nv.click = lambda x, y, label: nv.taps.append("apple_ok") if nv.state == "apple" else stuck(x, y, label)
        v, why, marks, fl = buy(nv)
        got = sent(fl, why)
        ok(v == "uncertain" and "apple_ok" in nv.taps and nv.state == "apple" and got == [(1, "store")], "bước mua đã chụp hộp Apple, hộp không đóng nên lúc đọc kết quả còn thấy → không thêm ảnh thứ hai",
           (v, got, nv.taps))
        enc = jobflow.cv2.imencode
        jobflow.cv2.imencode = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("mã hoá lỗi"))
        try:
            v, why2, marks, fl = buy(ProofNav(Clock, apple="read", game_ok=False))
            v3, why3, marks, fl3 = buy(ProofNav(Clock, apple="read"))
        finally:
            jobflow.cv2.imencode = enc
        ok(v == "uncertain" and why2.startswith(red) and v3 == "ok" and fl._shots == fl3._shots == [], "mã hoá ảnh lỗi lúc đọc kết quả → không ném lỗi, kết luận + lời như thường", (v, why2, v3))
        nv = ProofNav(Clock, apple="read", game_ok=False)
        snap = nv.e.screenshot
        nv.e.screenshot = lambda: (_ for _ in ()).throw(RuntimeError("chụp lỗi")) if nv.reading and nv.reads == 0 and not nv.cmds.append("lỗi") and nv.cmds.count("lỗi") < 3 else snap()
        v, why, marks, fl = buy(nv)
        ok(v == "uncertain" and nv.cmds.count("lỗi") == 3 and why.startswith(red) and [k for k, _d in fl._shots] == ["store"], "chụp lỗi vài lần lúc đọc kết quả → nhìn lại, vẫn nhận ra hộp + có ảnh", (v, why))
        nv = ProofNav(Clock, apple="read", game_ok=False)
        snap2 = nv.e.screenshot
        nv.e.screenshot = lambda: (_ for _ in ()).throw(stepexec.Aborted()) if nv.reading else snap2()
        try:
            buy(nv)
            stopped = False
        except stepexec.Aborted:
            stopped = True
        ok(stopped, "«Dừng ngay» giữa lúc đọc kết quả → Aborted đi thẳng lên, không bị coi là chụp lỗi")
        # máy tạm dừng chờ người vận hành ngay trước bước trả tiền, họ TỰ TAY bấm mua: tiền đã trừ mà tool chưa gửi lệnh nào → vẫn phải có ảnh
        nv = ProofNav(Clock, apple="read", game_ok=False, detail_button=True)
        gate = stepexec.screen_gate

        def by_hand(nav, st, abort=None, *a):
            if st.get("money"):
                nv.state = "end"
                return False, "màn hình khác ảnh mẫu"
            return gate(nav, st, abort, *a)
        stepexec.screen_gate = by_hand
        try:
            v, why, marks, fl = buy(nv, plist=plain)
        finally:
            stepexec.screen_gate = gate
        ok(v == "uncertain" and nv.taps == ["card"] and fl._store_mine is False and red not in why and sent(fl, why) == [(1, "store")],
           "người vận hành tự tay bấm mua lúc máy tạm dừng (tool chưa gửi lệnh trả tiền nào) + hộp Apple hiện → ĐỐI SOÁT, có ảnh `store`", (v, why, nv.taps))

        # --- «vừa gõ xong mật khẩu» xét bước THẬT SỰ gửi lệnh ra board: bước có điều kiện chen giữa mà không bấm gì không làm lọt hộp Apple cũ
        none_if = {"type": "tap_if", "text": "Save Password?", "tap": "Not Now", "timeout": 2}
        none_tap = {"type": "tap_text", "text": "Done", "timeout": 2, "optional": True}
        for gap, label in (([none_if], "«nếu thấy…» không thấy chữ nào"), ([none_tap], "«bấm chữ» tuỳ chọn không thấy chữ"),
                           ([none_if, {"type": "wait", "seconds": 1}, none_tap], "cả hai + một bước chờ")):
            nv = ProofNav(Clock, old="pw")
            v, why, marks, fl = buy(nv, plist=full[:at] + gap + full[at:])
            ok(v == "uncertain" and fl._store_old is True and nv.taps == whole + ["apple_ok"] and why.startswith(said),
               "gõ mật khẩu → %s → hộp Apple cũ có trước «Sign In» → ĐỐI SOÁT" % label, (v, why, nv.taps))
        nv = ProofNav(Clock, old="pw")
        v, why, marks, fl = buy(nv, plist=full[:at] + [{"type": "tap_if", "text": "Content", "tap": "Content", "timeout": 2, "optional": True}] + full[at:])
        ok(v == "ok" and fl._store_old is False and "other" in nv.taps, "(đối chứng) bước chen giữa CÓ bấm thật → không kết luận hộp là cũ, như trước giờ", (v, why, nv.taps))
        nv = ProofNav(Clock, old="pw")
        stepexec.screen_gate = lambda nav, st, abort=None, *a: (False, "khác ảnh mẫu") if st.get("type") == "type" else gate(nav, st, abort, *a)
        try:
            v, why, marks, fl = buy(nv, plist=full[:at - 1] + [dict(full[at - 1], optional=True)] + full[at:])
        finally:
            stepexec.screen_gate = gate
        ok(v == "uncertain" and fl._store_old is True and not [c for c in nv.cmds if c.startswith("type")], "bước gõ bị bỏ qua (không gõ gì) → hộp Apple có lúc đó vẫn là hộp cũ", (v, why, nv.cmds))

        # --- ảnh `store` khai NGOÀI chặng mua: bộ lọc «chỉ tính khi thấy hộp Apple» không bật được → từ chối trước khi nhận đơn
        apple_shot = {"type": "wait_text", "text": "You're all set", "timeout": 5, "shot": "store", "optional": True}
        wait = [{"type": "wait", "seconds": 1}]
        for ph, extra, label in (("after", [apple_shot], "bước ở «Sau khi mua»"), ("finish", wait + [apple_shot], "bước ở «Kết thúc đơn»"),
                                 ("nav", [{"type": "tap_if", "shot": "store", "cases": [{"text": "Shop", "tap": "Shop"}]}], "trường hợp thừa hưởng ở «Vào danh sách gói»")):
            for base_buy in (noshot, full):
                msg = jobflow.validate(pool, dict(steps(base_buy), **{ph: extra}))
                ok(len(msg) == 1 and "NGOÀI chặng «Mua 1 gói»" in msg[0] and jobflow.PHASE_LABEL[ph] in msg[0] and "Sửa:" in msg[0],
                   "ảnh `store` khai %s, chặng mua %s `shot: store` → đúng một lỗi, nêu chặng + cách sửa" % (label, "có" if base_buy is full else "không có"), msg)
        shipped = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
        ok(jobflow.store_problems(pool, shipped) == [] and jobflow.store_problems(pool, dict(steps(full), after=[dict(apple_shot, text="Purchase Successful", shot="bill")])) == [],
           "kịch bản mặc định (ảnh `login`, `game` ở chặng khác) + ảnh `bill` ở «Sau khi mua» → không lỗi")
        odd_steps = [None, {}, {"after": None}, {"after": 5}, {"after": "store"}, {"after": {"shot": "store"}}, {"after": [None, 7, "x", []]}, {"purchase": 3, "nav": [{"shot": 1}, {"shot": None}]},
                     {"nav": [{"type": "tap_if", "cases": [None, 3, {"text": None}]}, {"type": "tap_if", "cases": "x"}]}]
        ok([jobflow.store_problems(pool, s) for s in odd_steps] == [[]] * len(odd_steps) and jobflow.store_problems(None, {"after": [{"shot": "store"}]}) != [],
           "dữ liệu méo (chặng không phải danh sách, bước / trường hợp không phải dict) → không văng lỗi")

        # --- «hộp Apple đã có từ trước» của lần mua này không lan sang lần sau: lần 2 có hộp thật thì vẫn là đã mua
        nv = SeqNav(Clock, ("box", "box"), old="pw", game_ok=True)
        real_click = nv.click

        def clean_second(x, y, label):
            real_click(x, y, label)
            if nv.taps[-1] == "game_ok":
                nv.old = None                             # hộp cũ chỉ có ở lần mua đầu
        nv.click = clean_second
        fl = jobflow.JobFlow(nv, None, {"id": "J", "items": [{"code": "s", "qty": 2}]}, {"rules": SHEET_RULES},
                             {"login": [], "otp": [], "nav": [], "purchase": full, "after": [], "finish": []}, opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda *a, **k: None)
        nv.evidence, Clock.t = fl._on_shot, 0.0
        one = lambda: fl._buy_one({"code": "s", "name": "Starter Set", "qty": 2}, dict(pv), lambda: None)
        with stepexec.careful_ocr(nv):
            v1, why1 = one()
            seen_old = fl._store_old
            nv.click(400, 200, "")                        # đóng thông báo của game → về danh sách gói
            v2, why2 = one()
        ok(v1 == "uncertain" and seen_old is True and v2 == "ok" and fl._store_old is False, "lần mua trước có hộp Apple cũ, lần sau sạch + có hộp thật → lần sau: đã mua",
           (v1, why1, v2, why2, nv.taps))
        # --- luật «nạp thành công» CÓ SẴN của tool (BUILTIN_RULES — nay chưa có) cũng phải phân biệt được với chữ neo, vì lúc chạy match_rule dùng nó
        ok(jobflow.store_problems(pool, steps(shot("Your purchase was successful"))) == [], "(đối chứng) chữ neo của Apple, chưa có luật có sẵn nào trùng → nhận đơn")
        jobflow.BUILTIN_RULES["purchase_success"] = "purchase was successful"
        try:
            msg = jobflow.store_problems(pool, steps(shot("Your purchase was successful")))
        finally:
            del jobflow.BUILTIN_RULES["purchase_success"]
        ok(len(msg) == 1 and "GAME" in msg[0] and "«purchase was successful»" in msg[0], "chữ neo trùng luật «nạp thành công» có sẵn của tool → KHÔNG nhận đơn", msg)
    finally:
        stepexec.time, jobflow.time, stepexec._sleep = real


OK_RULE = {"text": "OK|0K", "tap": "OK|0K", "in_nav": True}
OLD_BOX = ["Purchase Successful", "1,234 eFootball Coins", "01/02/2030 03:04 (UTC)", "Information regarding purchases can be found under",
           "[Shop] > [eFootball Coins] > [Details]."]


class OkNav:
    """Chặng «Vào gói» của kịch bản mặc định trên máy giả 1334×750 (đồng hồ GIẢ): màn tiêu đề → màn chính («Shop») → cửa hàng («You can purchase») →
    danh sách coin («Terms of Use»). `box` = hộp thoại đang che (các dòng chữ + dòng nút): cú bấm ngoài nút OK bị nuốt; `hide`: hộp che hết chữ
    phía sau. `tick(nv)` gọi mỗi lần chụp, `tapping(nv, x, y)` ngay trước khi cú bấm tới máy (để hộp hiện đúng lúc cần)."""
    SPOTS = {"title": [("Konami Digital Entertainment", 667, 700)], "banner": [("Limited Draw", 1092, 55)],
             "menu": [("Home", 206, 106), ("Shop", 513, 106), ("Extras", 1100, 106)],
             "shop": [("eFootball Points", 300, 60), ("You can purchase", 220, 600)],
             "list": [("Terms of Use", 434, 30), ("1,050 Coins", 300, 400)]}

    def __init__(self, clock, tick=None, tapping=None, start="title", after_title="menu"):
        self.clock, self.tick, self.tapping, self.screen, self.after_title = clock, tick, tapping, start, after_title
        self.box, self.button, self.hide, self.stuck, self.taps, self.notes, self.extra = None, "OK", False, False, [], [], []
        self.pointer, self.miss, self.buying, self.rules, self.fl, self.helped = None, None, False, None, None, 0
        self.rule_log = self.notes.append
        nv = self

        class H:
            def send(_s, cmd, wait=0.5):
                if cmd == "click" and nv.pointer:
                    nv.click(*nv.pointer)
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            def screenshot(_s):
                nv.clock.t += 0.5
                if nv.tick:
                    nv.tick(nv)
                return np.zeros((750, 1334, 3), np.uint8)

            def text_lines(_s, img=None):
                return [{"text": t, "x": x, "y": y, "w": 12 * len(t), "h": 26} for t, x, y in nv.lines()]

            def read_text(_s, img=None, **kw):
                return " ".join(t for t, *_r in nv.lines())

            def find_text(_s, needle, img=None, **kw):
                n = norm_text(needle).replace(" ", "")
                ls = [(norm_text(t).replace(" ", ""), x, y) for t, x, y in nv.lines()]
                hit = next((l for l in ls if l[0] == n), None) or next((l for l in ls if n and n in l[0]), None)
                return (hit[1], hit[2]) if hit else None
        self.h, self.e = H(), E()

    def lines(self):
        ls = list(self.SPOTS[self.screen]) + list(self.extra)
        if self.box:
            ls = ([] if self.hide else ls) + [(t, 667, 230 + 45 * i) for i, t in enumerate(self.box)] + ([(self.button, 667, 560)] if self.button else [])
        return ls

    def click(self, x, y):
        if self.tapping:
            self.tapping(self, x, y)
        what = next((t for t, lx, ly in self.lines() if (lx, ly) == (x, y)), "%d,%d" % (x, y))
        self.taps.append(what)
        if self.box:
            if self.button and (x, y) == (667, 560) and not self.stuck:
                self.box = None
            return                                       # hộp đang che: cú bấm chỗ khác không có tác dụng
        go = {("title", "665,645"): self.after_title, ("banner", "1278,55"): "menu", ("menu", "Shop"): "shop", ("shop", "You can purchase"): "list"}
        self.screen = go.get((self.screen, what), self.screen)

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.clock.t += 3.0
        self.miss = None
        if verify is not None and not verify(self.e.screenshot()):
            self.miss = VANISHED
            return False
        self.pointer = (x, y)
        if click:
            self.h.send("click")
        return True


def ok_box_tests():
    navs = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]["nav"]
    for old in (False, True):
        ok_box_cases(nav_with_draw(navs) if old else navs, old)


def ok_box_cases(navs, old):
    """«Vào game thấy nút OK thì bấm» (chủ dự án chốt 2026-12-23; đo thật job #26): chặng «Vào gói», trước mỗi bước + khi một bước hỏng.
    `old`: dữ liệu trước mục 11 của bộ vá (còn khai riêng «Limited Draw») — máy chưa vá chạy code mới."""
    print("== Chặng «Vào gói»: thấy dòng «OK» thì bấm (hộp «Purchase Successful» của lần mua trước che màn chính)%s ==" % (" — dữ liệu chưa vá" if old else ""))
    import store, types
    UNTIL = next(i for i, st in enumerate(navs) if st.get("until") == "Shop")
    TITLE = next(i for i, st in enumerate(navs) if st.get("type") == "tap")
    SHOP, YOU = (next(i for i, st in enumerate(navs) if st.get("type") == "tap_text" and st.get("text") == t) for t in ("Shop", "You can purchase"))
    LAST = len(navs) - 1

    class Clock:
        t = 0.0
    real = (stepexec.time, jobflow.time, stepexec._sleep)
    stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + max(0.01, s)),
                                                         strftime=time.strftime, monotonic=lambda: Clock.t)
    stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + max(0.0, sec))

    def run(nv, rules=(OK_RULE,)):
        nv.order_rules = stepexec.compile_rules(store.norm_rules([dict(r) for r in rules]))
        nv.step_helper = lambda *a: (setattr(nv, "helped", nv.helped + (nv.rules is not None)), (None, ""))[1]   # (như runner: AI chỉ khi nav.rules bật)
        gw = HoldGw()
        fl = nv.fl = jobflow.JobFlow(nv, gw, {"id": "J", "run": 1, "items": [{"code": "c", "qty": 1}]}, {"rules": SHEET_RULES},
                                     {"login": [], "otp": [], "nav": navs, "purchase": [{"type": "tap_text", "text": "x"}], "after": [], "finish": []},
                                     log=lambda *a, **k: None, features=frozenset(("login_hold",)))
        fl.session, fl.reached_nav = "in", True
        fl._buy_stage = lambda vars: jobflow.Outcome("done", "tới danh sách gói: " + nv.screen)
        fl._flow = lambda: fl._after_login({})
        return fl._run(), gw

    def at_step(i, box=OLD_BOX, **kw):
        """Hộp hiện MỘT lần, đúng lúc bước thứ `i` (từ 0) bắt đầu."""
        def tick(nv):
            if nv.fl._at == ("nav", i) and not getattr(nv, "shown", False):
                nv.shown, nv.box = True, list(box)
                for k, v in kw.items():
                    setattr(nv, k, v)
        return tick
    reached = lambda out, gw, nv: out.result == "done" and gw.holds == [] and nv.screen == "list"
    try:
        # (1) ĐÚNG chuỗi đo thật: hộp hiện ngay sau khi bước «nếu thấy … until Shop» kết thúc, «Shop» vẫn đọc được, cú bấm «Shop» bị hộp nuốt
        nv = OkNav(Clock, tick=at_step(UNTIL + 1))
        out, gw = run(nv)
        ok(reached(out, gw, nv) and nv.taps == ["665,645", "OK", "Shop", "You can purchase"],
           "hộp «Purchase Successful» hiện ngay sau bước «until Shop» → bấm OK TRƯỚC khi bấm «Shop» → vào cửa hàng, KHÔNG treo", (out.result, nv.taps, gw.holds))
        ok(any("đã bấm «OK» (hộp «Purchase Successful»)" in n for n in nv.notes) and nv.helped == 0 and nv.rules is None,
           "nhật ký ghi «đã bấm «OK» (hộp «Purchase Successful»)»; chặng này KHÔNG bật luật khác / AI (nav.rules vẫn tắt)", (nv.notes, nv.helped))
        nv = OkNav(Clock, tick=at_step(UNTIL + 1))
        out, gw = run(nv, rules=())
        ok(out.result is None and len(gw.holds) == 1 and "OK" not in nv.taps and gw.holds[0]["step"].startswith("Vào gói %d" % (YOU + 1)),
           "(đối chứng) kịch bản không có luật «OK» → treo ở «You can purchase» y như job #26", (out.result, nv.taps, gw.holds))
        # (2) hộp hiện ở màn cửa hàng, trước «You can purchase»; ở bước đầu / màn tiêu đề; nút đọc ra «0K»; hộp nói gì cũng bấm
        for i, kw, label in ((YOU, {}, "màn cửa hàng, trước «You can purchase»"), (0, {}, "ngay bước đầu chặng"), (TITLE, {"button": "0K"}, "màn tiêu đề, nút đọc ra «0K»"),
                             (SHOP, {"box": ["Notice", "Something new"], "button": "ok"}, "hộp lạ, chữ «ok» thường"), (LAST, {}, "trước bước chờ cuối")):
            nv = OkNav(Clock, tick=at_step(i, **kw))
            out, gw = run(nv)
            ok(reached(out, gw, nv) and len([t for t in nv.taps if t.lower() in ("ok", "0k")]) == 1, "hộp hiện muộn / sớm (%s) → bấm OK một lần, đi tiếp" % label,
               (out.result, nv.taps, gw.holds))
        # (3) hộp trượt vào ĐÚNG lúc bấm «Shop» / «You can purchase» (cú bấm bị nuốt, bước vẫn báo xong) → đóng hộp rồi làm lại đúng bước đó
        for want in ("Shop", "You can purchase"):
            def tapping(nv, x, y, want=want):
                hit = next((t for t, lx, ly in nv.lines() if (lx, ly) == (x, y)), "")
                if hit == want and not getattr(nv, "shown", False):
                    nv.shown, nv.box = True, list(OLD_BOX)
            nv = OkNav(Clock, tapping=tapping)
            out, gw = run(nv)
            k = nv.taps.index(want) if want in nv.taps else -1
            ok(reached(out, gw, nv) and nv.taps[k:k + 3] == [want, "OK", want] and nv.taps.count(want) == 2,
               "hộp trượt vào đúng lúc bấm «%s» → bấm OK rồi bấm lại «%s» MỘT lần → đi tiếp" % (want, want), (out.result, nv.taps, gw.holds))
        # (4) hộp hiện ngay sau khi đóng banner và che hết chữ (bước «until Shop» đã đụng máy rồi mới hết giờ) → vẫn cứu; hộp hiện TRƯỚC banner cũng được
        def after_banner(nv):
            if nv.screen == "menu" and not getattr(nv, "shown", False):
                nv.shown, nv.box, nv.hide = True, ["Notice", "Something new"], True
        if old:                                          # (máy giả này không vẽ nút X: banner chỉ đóng được bằng chỗ khai tay của dữ liệu cũ)
            nv = OkNav(Clock, tick=after_banner, after_title="banner")
            out, gw = run(nv)
            ok(reached(out, gw, nv) and nv.taps == ["665,645", "1278,55", "OK", "Shop", "You can purchase"],
               "hộp hiện ngay SAU khi đóng banner, che hết chữ phía sau → bấm OK, làm lại bước → đi tiếp", (out.result, nv.taps, gw.holds))
            nv = OkNav(Clock, tick=at_step(UNTIL), after_title="banner")
            out, gw = run(nv)
            ok(reached(out, gw, nv) and nv.taps[:3] == ["665,645", "OK", "1278,55"], "hộp hiện TRƯỚC banner → OK rồi mới tới banner", (out.result, nv.taps))
        # (5) âm tính: «OK» nằm trong dòng dài hơn / trong chữ khác → không bấm
        for t in ("OK to proceed", "Tokens", "Book", "Not OK", "OKAY", "10K", "Look"):
            nv = OkNav(Clock)
            nv.extra = [(t, 900, 400)]
            out, gw = run(nv)
            ok(reached(out, gw, nv) and t not in nv.taps, "dòng «%s» (không phải nguyên dòng «OK») → không bấm" % t, (out.result, nv.taps))
        # (6) hộp không đóng được → số lần bấm có giới hạn, rồi treo như thường
        nv = OkNav(Clock, tick=at_step(UNTIL + 1, stuck=True))
        out, gw = run(nv)
        ok(len(gw.holds) == 1 and 1 <= nv.taps.count("OK") <= 12, "bấm OK mà hộp không đóng → bấm có giới hạn rồi TREO (không lặp mãi)", (nv.taps.count("OK"), len(gw.holds)))
        ok("Purchase Successful" not in json.dumps(gw.holds, ensure_ascii=False), "chữ của hộp chỉ ở nhật ký máy, không lên web", gw.holds)
        # (7) ngoài chặng «Vào gói»: đoạn luật luôn bật (kiểm game / đăng nhập), giai đoạn MUA, chặng khác → không bấm OK chung
        nv = OkNav(Clock, start="menu")
        nv.box = list(OLD_BOX)
        nv.order_rules = stepexec.compile_rules(store.norm_rules([dict(OK_RULE)]))
        with stepexec.rules_on(nv):
            r1 = stepexec.apply_rules(nv)
        r2 = stepexec.run_steps(nv, [{"type": "wait_text", "text": "Không có", "timeout": 1}], {})
        fl = jobflow.JobFlow(nv, HoldGw(), {"id": "J", "run": 1, "items": []}, {"rules": SHEET_RULES}, {ph: [{"type": "wait_text", "text": "Không có", "timeout": 1}] for ph in jobflow.PHASES})
        for ph in ("login", "otp", "purchase", "after", "finish"):
            fl._phase(ph, {})
        ok(r1 == (False, "") and r2[0] is False and nv.taps == [], "đăng nhập / OTP / mua / sau mua / kết thúc: KHÔNG bao giờ tự bấm OK chung", (r1, nv.taps))
        for name, on in (("careful", lambda: setattr(nv.e, "careful", True)), ("buying", lambda: setattr(nv, "buying", True)), ("risky", lambda: setattr(fl, "risky", True))):
            nv.e.careful, nv.buying, fl.risky = False, False, False
            on()
            fl._phase("nav", {})
            ok(nv.taps == [], "giai đoạn mua / đã chạm tiền (%s) → không bấm OK chung kể cả khi chạy bước của chặng vào gói" % name, nv.taps)
        nv.e.careful, nv.buying, fl.risky = False, False, False
        fl._phase("nav", {})
        ok(nv.taps == ["OK"], "(đối chứng) cùng máy đó, chưa chạm tiền → bấm OK", nv.taps)
        # (9) đơn từng TREO rồi chạy tiếp mà có hộp «Purchase Successful»: có thể là gói người vận hành vừa mua TAY → không tự đóng, treo lại;
        #     luật «OK» chung TẮT hẳn (không dựa vào việc đọc được tiêu đề). Tiếp tục thẳng vào chặng mua: luật `before_buy` cũng không đóng hộp đó
        def held(box, resume, rules, blind=False):
            nv = OkNav(Clock, tick=at_step(UNTIL + 1, stuck=True))
            if blind:                                    # bộ đọc hụt mọi dòng của hộp trừ dòng «OK»
                real_lines = nv.lines
                nv.lines = lambda: [l for l in real_lines() if l[0] not in OLD_BOX]
            said = nv.said = []
            nv.order_rules = stepexec.compile_rules(store.norm_rules([dict(r) for r in rules]))

            def by_hand():
                nv.stuck, nv.box, nv.taps = False, list(box), []
            gw = HoldGw([by_hand, resume])
            fl = nv.fl = jobflow.JobFlow(nv, gw, {"id": "J", "run": 1, "items": [{"code": "c", "name": "G", "ocr_text": "1,050 Coins", "qty": 1}]}, {"rules": SHEET_RULES},
                                         {"login": [], "otp": [], "nav": navs, "purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}], "after": [], "finish": []},
                                         log=lambda t, k="": said.append(t), features=frozenset(("login_hold",)), opts={"clear_wait": 2, "purchase_wait": 2})
            fl.session, fl.reached_nav = "in", True
            fl._flow = lambda: fl._after_login({})
            return nv, gw, fl._run()
        both = [OK_RULE, {"text": "Purchase Successful", "tap": "OK|0K", "before_buy": True}]
        for resume in ("Vào gói %d" % (SHOP + 1), "Mua 1"):
            nv, gw, out = held(OLD_BOX, resume, both)
            ok(len(gw.holds) == 2 and "OK" not in nv.taps and "1,050 Coins" not in nv.taps and "purchasing" not in gw.stages,
               "đơn từng treo, chạy tiếp từ «%s» mà có hộp «Purchase Successful» (có thể mua tay) → KHÔNG tự đóng, không mua → treo lại" % resume, (nv.taps, gw.stages, len(gw.holds)))
            first, again = gw.holds[0]["message"], gw.holds[1]["message"]
            ok(again.startswith("Màn hình có hộp có thể là «mua thành công» — tool KHÔNG tự đóng vì đơn từng treo") and "bấm «Đã nạp tay»" in again and "«Tiếp tục»" in again
               and len(again) <= 300 and "Kẹt sau đăng nhập" in again and first.startswith("Kẹt sau đăng nhập")
               and not any("sau khi xử lý" in t for t in nv.said) and (resume != "Mua 1" or any("chủ ý KHÔNG tự đóng" in t for t in nv.said)),
               "…lời treo lại nói rõ lý do thật (đứng đầu, ≤ 300 ký tự); nhật ký không ghi «vẫn che sau khi xử lý»; lần treo ĐẦU giữ lời cũ", (first, again, nv.said[-6:]))
        for box, blind, label in ((OLD_BOX, True, "bộ đọc chỉ đọc được dòng «OK»"), (["Notice", "Something new"], False, "hộp OK khác")):
            nv, gw, out = held(box, "Vào gói %d" % (SHOP + 1), both, blind)
            ok(len(gw.holds) == 2 and "OK" not in nv.taps and "purchasing" not in gw.stages and gw.holds[1]["message"].startswith("Màn hình có hộp có thể là"),
               "đơn từng treo, %s → KHÔNG cú bấm «OK» nào, treo lại kèm lý do" % label, (nv.taps, gw.stages, [h["message"] for h in gw.holds]))
        # (8) dữ liệu: cờ giữ khi lưu; không đi cùng `before_buy` (chữ «OK» làm chữ chặn thì khớp cả «Tokens»)
        ok(store.norm_rules([dict(OK_RULE, before_buy=True), {"text": "A", "in_nav": "x"}]) == [OK_RULE, {"text": "A", "tap": ""}],
           "lưu kịch bản: giữ `in_nav`, bỏ `before_buy` đi kèm, giá trị lạ bị bỏ", store.norm_rules([dict(OK_RULE, before_buy=True)]))
    finally:
        stepexec.time, jobflow.time, stepexec._sleep = real


def sar_tests():
    """Hộp «Show Ad Rewards?» (2026-12-22): nút «Don't Show» / «Show» — chủ dự án chốt bấm «Show»; «Show» là chuỗi con của «Don't Show» và của
    tiêu đề → phải khớp NGUYÊN DÒNG. Hộp hiện ĐÈ lên danh sách gói."""
    print("== Hộp «Show Ad Rewards?»: bấm «Show» (nguyên dòng) ==")
    import store
    real_settle = stepexec.LOOK_SETTLE
    stepexec.LOOK_SETTLE = 0

    class SarGame(RuleGame):
        SCREENS = {"sar": ["Terms of Use", "Paid: 0", "Free: 5", "Watch Ad", "Sold Out", "Remaining: 1", "Show Ad Rewards?",
                           "Get rewards just by watching advertising videos. Change how Ad Rewards are shown at any time.", "Don't Show", "Show"],
                   "shop": ["Terms of Use", "Paid: 0", "Free: 5", "Watch Ad", "Sold Out", "Remaining: 1"]}
        FLOW = {("sar", "show"): "shop", ("sar", "dontshow"): "shop"}
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]
    nav_steps = d["orders"]["steps"]["nav"]
    sar = next(st for st in nav_steps if st.get("type") == "tap_if" and st.get("text") == "Show Ad Rewards")
    menu = next(st for st in nav_steps if st.get("until") == "Shop")
    try:
        g = SarGame("sar")
        ok_, why, _ = stepexec.exec_step(RuleNav(g), sar, {})
        g2 = SarGame("sar")
        ok2, why2, _ = stepexec.exec_step(RuleNav(g2), dict(menu, timeout=2), {})
        ok(ok_ and g.taps == ["show"] and g.screen == "shop" and g2.taps == ["show"],
           "chặng vào gói (kịch bản mặc định): hộp «Show Ad Rewards?» → bấm đúng nút «Show» (KHÔNG «Don't Show», không bấm vào tiêu đề)",
           (why, g.taps, why2, g2.taps))
        g3 = SarGame("sar")
        fired, note = stepexec.apply_rules(RuleNav(g3, store.norm_rules(d["rules"])))
        ok(fired and g3.taps == ["show"], "luật luôn bật mặc định «Show Ad Rewards» → bấm «Show» (nút khớp nguyên dòng)", (note, g3.taps))
        # bộ đọc không đọc ra dòng «Show» (chỉ có tiêu đề + «Don't Show»): trường hợp `exact` KHÔNG bấm gì; bỏ `exact` thì bấm nhầm (đối chứng)
        class NoShow(SarGame):
            SCREENS = dict(SarGame.SCREENS, sar=[x for x in SarGame.SCREENS["sar"] if x != "Show"])
        g5 = NoShow("sar")
        ok5, why5, _ = stepexec.exec_step(RuleNav(g5), dict(sar, timeout=1), {})
        g6 = NoShow("sar")
        stepexec.exec_step(RuleNav(g6), dict({k: v for k, v in sar.items() if k != "exact"}, timeout=1), {})
        ok(g5.taps == [] and not ok5 and g6.taps and g6.taps != ["show"],
           "dòng «Show» không đọc được: `exact` → KHÔNG bấm gì (bước hỏng); đối chứng bỏ `exact` → bấm nhầm «%s»" % (g6.taps[:1] or ["?"])[0], (why5, g6.taps))
        ok([r for r in store.norm_rules(d["rules"]) if r.get("before_buy")] == [{"text": "Show Ad Rewards", "tap": "Show", "before_buy": True},
                                                                            {"text": "Purchase Successful", "tap": "OK|0K", "before_buy": True}]
           and stepexec.ai_targets(sar, {}) == [], "luật «trước khi mua» lưu được; trường hợp `exact` không giao cho AI bấm thay")
    finally:
        stepexec.LOOK_SETTLE = real_settle


def main():
    find_wait_tests()
    rules_tests()
    abandon_tests()
    purpose_tests()
    sheet_tests()
    sheet_hold_tests()
    old_success_tests()
    ok_box_tests()
    apple_box_tests()
    store_proof_tests()
    sar_tests()
    gamecenter_tests()
    banner_tests()
    banner_chain_tests()
    then_key_tests()
    open_wait_tests()
    sign_in_tests()
    sign_in_patch_tests()
    import store
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-data-")        # bộ chạy đọc ví / nhóm của tool: dùng thư mục tạm, không đụng dữ liệu thật
    shop = make_shop()
    rigs = []
    try:
        run_all(shop, rigs)
    finally:
        for r in rigs:
            r.runner.stop_all(force=True)
        time.sleep(0.3)
        shop.close()
        for r in rigs:
            shutil.rmtree(r.jdir, ignore_errors=True)
    mode = " (web nạp CHƯA có «chờ khách» — --old-shop, bỏ phần 41)" if OLD_SHOP else ""
    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt%s." % (PASS, mode) if FAIL == 0 else "❌ %d lỗi / %d kiểm tra%s." % (FAIL, PASS + FAIL, mode)))
    return 0 if FAIL == 0 else 1


def run_all(shop, rigs):
    def rig(game, **kw):
        r = Rig(shop, game, **kw)
        rigs.append(r)
        return r

    print("\n== 0. Kết nối + cấu hình pool ==")
    c = Gateway(shop.url, shop.key)
    ok(c.ping().get("ok") is True, "tool ping web nạp bằng khoá Tool")
    try:
        Gateway(shop.url, "gwt_sai").ping()
        ok(False, "sai khoá phải bị từ chối")
    except GatewayError as e:
        ok(e.status == 401 and "khoá" in e.vi(), "sai khoá → 401, có câu báo tiếng Việt", e.vi())
    pools = c.pools()
    ok(any(p.get("code") == "game-test" for p in pools), "tool lấy được danh sách pool để chọn", pools)
    pool = c.pool("game-test")
    steps = jobflow.order_steps(BASE_STEPS)
    ok([len(steps[p]) for p in jobflow.PHASES] == [7, 2, 1, 2, 1, 4], "bước 6 giai đoạn lấy từ KỊCH BẢN của tool (OTP để trống → mặc định: gõ mã + Enter)",
       {p: len(steps[p]) for p in jobflow.PHASES})
    only = jobflow.order_steps({"purchase": [{"type": "tap", "x": 1, "y": 2}, "rác", {"khong": "co-type"}]})
    ok(only["purchase"] == [{"type": "tap", "x": 1, "y": 2}] and only["login"] == [] and only["finish"] == [] and len(only["otp"]) == 2,
       "giai đoạn kịch bản không soạn thì TRỐNG — bộ chạy không lấy bước nào từ web nạp; phần tử rác bị bỏ", only)
    ok(jobflow.legacy_gateway_steps(pool) == ({}, {}) and not any(k.endswith("_steps") for k in pool), "pool của web nạp không giữ (và không trả) bước nào", [k for k in pool if k.endswith("_steps")])
    legacy, bad = jobflow.legacy_gateway_steps(LEGACY_POOL)
    ok(bad == {} and legacy == {p: BASE_STEPS[p] for p in jobflow.PHASES if BASE_STEPS[p]},
       "pool ĐỜI CŨ (Topup Gateway): bước còn lưu ở pool đổi đúng sang dạng của tool (giữ cờ «bỏ qua nếu lỗi», «chờ chữ @3s» → chờ 3 giây)", legacy)
    old_pool = {"login_steps": [{"type": "home", "value": "", "note": " về home "}], "nav_steps": [{"type": "tap_text", "value": "Shop"}, {"type": "tap", "value": "sai"}], "finish_steps": "rác"}
    lg2, bad2 = jobflow.legacy_gateway_steps(old_pool)
    ok(lg2 == {"login": [{"type": "home", "note": "về home"}]} and list(bad2) == ["nav"] and "x,y" in bad2["nav"],
       "giai đoạn đời cũ có bước sai dạng → bỏ CẢ giai đoạn đó kèm lời báo theo giai đoạn; giai đoạn khác vẫn đổi (ghi chú của bước đi theo)", (lg2, bad2))
    # bộ chạy (lưới an toàn khi kịch bản chưa chép): giai đoạn kịch bản đang trống mà bước đời cũ sai dạng → KHÔNG chạy; có bước rồi thì không vướng
    import store as _store
    said = []
    ap1 = _store.api_defaults({"pool": "x", "steps": {"login": [{"type": "home"}]}})
    stuck = Runner(lambda n: None)._adopt_gateway_steps({"group_id": None, "script_id": None}, ap1, dict(old_pool, finish_steps=[{"type": "home", "value": ""}]), lambda t, k="": said.append(t))
    ok(bool(stuck) and "sai dạng" in stuck and "Vào danh sách gói" in stuck and ap1["gw_steps_copied"] is False and ap1["steps"]["finish"] == [] and said == [],
       "bộ chạy: bước đời cũ sai dạng ở giai đoạn kịch bản đang TRỐNG → trả lời báo để dừng máy, không chép gì, không đánh dấu", stuck)
    ap2 = _store.api_defaults({"pool": "x", "steps": {"login": [{"type": "home"}], "nav": [{"type": "tap_text", "text": "Shop"}]}})
    free = Runner(lambda n: None)._adopt_gateway_steps({"group_id": None, "script_id": None}, ap2, dict(old_pool, finish_steps=[{"type": "home", "value": ""}]), lambda t, k="": said.append(t))
    ok(free is None and ap2["gw_steps_copied"] is True and ap2["steps"]["finish"] == [{"type": "home"}] and ap2["steps"]["nav"] == [{"type": "tap_text", "text": "Shop"}]
       and ap2["steps"]["login"] == [{"type": "home"}] and len(said) == 1 and "Đã chép 1 bước cũ" in said[0],
       "…giai đoạn sai dạng mà kịch bản đã tự có bước → không vướng: chép các giai đoạn trống còn lại, giữ nguyên bước của kịch bản", (free, said))
    transfer_login = [{"type": "tap_text", "text": "Data Transfer"}, {"type": "type", "text": "{{username}}"}]
    legacy_login = [{"type": "type", "text": "{{username}}"}]
    ok(jobflow.switch_login(transfer_login) == 0 and jobflow.switch_login(legacy_login) is None,
       "nhận kịch bản ĐỔI TÀI KHOẢN bằng «Data Transfer» (eFootball — không cần đăng xuất) và kịch bản cũ vẫn phân biệt", (jobflow.switch_login(transfer_login), jobflow.switch_login(legacy_login)))
    ok(jobflow.credential_gate(transfer_login) == 1 and jobflow.credential_gate(legacy_login) == 0,
       "với Data Transfer, điểm chặn màn-đăng-nhập nằm ngay trước bước gõ tài khoản (sau nút Data Transfer)")
    probed, real_probe0 = [], jobflow.session_probe
    try:
        jobflow.session_probe = lambda *a, **k: (probed.append(k.get("allow_rules")), "unknown")[1]
        # nav=None: chạm vào máy (dò game / chạy «Kết thúc đơn») là hỏng ngay
        elo = [Runner(lambda n: None)._ensure_logged_out(None, {"login": transfer_login, "finish": [{"type": "home"}]}, {"rules": []}, 0.1,
                                                         lambda *a, **k: None, allow_rules=ar) for ar in (True, False)]
    finally:
        jobflow.session_probe = real_probe0
    ok(elo == ["out", "out"] and probed == [],
       "kịch bản đổi tài khoản bằng Data Transfer: trước khi nhận đơn KHÔNG dò game, không chạy «Kết thúc đơn» — kể cả máy mang trạng thái "
       "chờ kiểm tra / sổ đơn còn dở (trước đây: «unknown» → máy giữ mãi)", (elo, probed))
    ok(jobflow.validate(pool, steps) == [], "pool đủ luật + kịch bản đủ bước → tool chịu chạy", jobflow.validate(pool, steps))
    bare = c.pool("game-bare")
    miss = jobflow.validate(bare, steps)
    ok(len(miss) == 3 and all("thiếu luật" in m for m in miss), "pool thiếu 3 luật bắt buộc (chưa đăng nhập / đăng nhập thành công / nạp thành công) → bị từ chối", miss)
    ok(any("chưa có bước" in m for m in jobflow.validate(pool, dict(steps, finish=[]))), "thiếu bước kết thúc đơn (đăng xuất) → bị từ chối")

    print("\n== 1. Đơn thường: đăng nhập → mua 2 gói → bill → đăng xuất ==")
    g = FakeGame(accounts())
    r = rig(g)
    j1 = shop.create_order("T-001", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 2}])
    phase_money, real_phase = [], jobflow.JobFlow._phase

    cur_phase, banner_runs, real_run_steps = [None], [], stepexec.run_steps

    def spy_phase(self, phase, vars, on_step=None, **kw):
        # mỗi giai đoạn chạy khi máy có đang ở chế độ «luồng tiền» (stepexec.money: nav.buying hoặc careful_ocr) không
        phase_money.append((phase, stepexec.money(self.nav)))
        cur_phase[0] = phase
        try:
            return real_phase(self, phase, vars, on_step, **kw)
        finally:
            cur_phase[0] = None

    def spy_run_steps(nav, steps, vars, abort=None, on_step=None):
        # mỗi lần chạy một chuỗi bước: đang ở giai đoạn nào (None = ngoài _phase: đăng nhập / OTP / bấm gói / mua) và «tự đóng banner» có bật không
        banner_runs.append((cur_phase[0], bool(getattr(nav, "close_banners", False)), stepexec.money(nav)))
        return real_run_steps(nav, steps, vars, abort, on_step)
    jobflow.JobFlow._phase = spy_phase
    stepexec.run_steps = spy_run_steps
    try:
        r.start()
        job = shop.wait_job(j1, ("done", "failed", "review"))
    finally:
        jobflow.JobFlow._phase = real_phase
        stepexec.run_steps = real_run_steps
    ok(job["status"] == "done", "đơn hoàn tất", job)
    ok([b for ph, b, _ in banner_runs if ph == "nav"] == [True] and not any(b for ph, b, _ in banner_runs if ph != "nav")
       and not any(b for _, b, m in banner_runs if m) and len(banner_runs) >= 4,
       "«tự đóng banner» (stepexec.close_banner) CHỈ bật trong chặng «vào danh sách gói»; tắt ở đăng nhập / OTP / bấm gói / MUA / sau khi "
       "mua / kết thúc đơn", banner_runs)
    after_money = [m for ph, m in phase_money if ph == "after"]
    ok(len(after_money) == 2 and all(after_money) and [m for ph, m in phase_money if ph == "nav"] == [False],
       "giai đoạn «Sau khi mua» (cả lần giữa hai lần mua) chạy trong careful_ocr như giai đoạn MUA — Nav không xét «nút chỉ đổi màu», không đưa "
       "lại con trỏ; giai đoạn vào danh sách gói thì không", phase_money)
    ok(g.purchases == [("a@test.vn", "coin_1050")] * 2, "game ghi nhận đúng 2 lần mua cho đúng tài khoản", g.purchases)
    ok(len([i for i in job["images"] if i["kind"] == "bill"]) == 2, "gửi 2 ảnh bill (mỗi lần mua một ảnh)", job["images"])
    ok(job["result"] == [{"code": "coin_1050", "qty_done": 2, "status": "done", "message": ""}], "kết quả từng gói đúng", job["result"])
    ok(g.keylog.count("a@test.vn") == 1 and g.keylog.count("PassA#1") == 1, "tài khoản và mật khẩu chỉ được gõ ĐÚNG MỘT LẦN", g.keylog)
    ok(wait_until(lambda: g.user is None and g.screen in ("home", "login"), 5), "xong đơn: đã đăng xuất (game về màn hình chưa đăng nhập)", (g.user, g.screen))
    ok(wait_until(lambda: r.status().get("status") == "Chờ đơn", 5) and r.running(), "máy quay lại chờ đơn tiếp", r.status())
    ok(r.status()["counts"] == {"done": 1, "failed": 0, "review": 0}, "bộ đếm của máy đúng", r.status())
    dev = shop.device(r.name) or {}
    ok((dev.get("state"), dev.get("pool_code")) == ("free", "game-test"), "web nạp thấy máy đang TRỐNG (nhịp tim/claim)", dev)

    print("\n== 1b. Tạm dừng / Tiếp tục (người xử lý tay): lúc tạm dừng KHÔNG nhận đơn mới ==")
    ok(r.runner.pause_machine(r.name) is True and wait_until(lambda: r.status().get("paused") is True, 5), "bấm Tạm dừng lúc đang chờ đơn → máy tạm dừng", r.status())
    ok(r.status()["status"].startswith("TẠM DỪNG") and r.running(), "trạng thái ghi rõ TẠM DỪNG, máy vẫn giữ chỗ (không ai chạy chồng lên được)", r.status())
    buys0, keys0 = len(g.purchases), len(g.keylog)
    purchases_before, keylog_before = list(g.purchases), list(g.keylog)     # các phần sau đếm chính xác số lần mua / gõ của game giả này
    jp = shop.create_order("T-PAUSE", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    time.sleep(2.0)
    held_status = shop.job(jp)["status"]
    ok(held_status not in ("done", "failed", "review", "running") and len(g.purchases) == buys0 and len(g.keylog) == keys0,
       "có đơn mới nhưng máy đang tạm dừng → KHÔNG nhận đơn, không gõ / không mua gì", (held_status, len(g.purchases) - buys0, len(g.keylog) - keys0))
    # Tiếp tục → máy phải KIỂM LẠI «game đã đăng xuất chưa» (sau khi xử lý tay game có thể đã khác). Và nếu người vận hành bấm Tạm dừng
    # đúng lúc máy đang kiểm tra đó thì máy KHÔNG được xin thêm đơn nào nữa.
    checks = {"n": 0, "pause_once": True}
    real_elo = r.runner._ensure_logged_out

    def elo_spy(*a, **k):
        checks["n"] += 1
        out = real_elo(*a, **k)
        if checks["pause_once"]:
            checks["pause_once"] = False
            r.runner.pause_machine(r.name)              # bấm «Tạm dừng» ngay trong lúc đang kiểm tra trước khi xin đơn
        return out
    r.runner._ensure_logged_out = elo_spy
    ok(r.runner.resume_machine(r.name) is True, "bấm Tiếp tục")
    ok(wait_until(lambda: checks["n"] >= 1, 5), "tiếp tục → kiểm lại «game đã đăng xuất chưa» trước khi nhận đơn", checks)
    ok(wait_until(lambda: r.status().get("paused") is True, 5), "bấm Tạm dừng giữa lúc đang kiểm tra → máy tạm dừng lại", r.status())
    time.sleep(1.5)
    mid_status = shop.job(jp)["status"]
    ok(mid_status == held_status and len(g.purchases) == buys0 and g.user is None,
       "…và KHÔNG xin thêm đơn nào sau khi đã bấm Tạm dừng (đơn vẫn nằm chờ, không đăng nhập tài khoản nào)", (mid_status, len(g.purchases) - buys0, g.user))
    r.runner._ensure_logged_out = real_elo
    ok(r.runner.resume_machine(r.name) is True, "bấm Tiếp tục lần nữa")
    jobp = shop.wait_job(jp, ("done", "failed", "review"))
    ok(jobp["status"] == "done" and len(g.purchases) == buys0 + 1 and r.status().get("paused") is False, "tiếp tục → máy nhận và làm xong đơn đang chờ", (jobp["status"], r.status()))
    ok(wait_until(lambda: r.status().get("status") == "Chờ đơn", 8) and r.running(), "rồi quay lại chờ đơn như thường", r.status())
    ok(r.status()["counts"] == {"done": 2, "failed": 0, "review": 0}, "bộ đếm của máy đúng (2 đơn xong)", r.status())
    g.purchases[:] = purchases_before; g.keylog[:] = keylog_before          # trả game giả về như trước phần 1b
    ok(shop.secrets_cleared(j1), "web nạp đã xoá mật khẩu + OTP của đơn đã xong")

    print("\n== 2. OTP: khách nhập SAI lần đầu, đúng lần hai ==")
    j2 = shop.create_order("T-002", "otp@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    customer(shop, j2, ["111111", "654321"])
    job = shop.wait_job(j2, ("done", "failed", "review"))
    ok(job["status"] == "done" and job["otp"]["seq"] == 2, "sai OTP → xin lại → đúng → hoàn tất (2 lần xin)", job)
    ok(g.purchases[-1] == ("otp@test.vn", "coin_1050") and len(g.purchases) == 3, "mua đúng 1 gói cho tài khoản có OTP", g.purchases)
    ok("654321" in g.keylog and "111111" in g.keylog, "tool đã gõ cả hai mã khách gửi")

    print("\n== 3. Sai mật khẩu → thất bại (chưa nạp), máy vẫn chạy tiếp (web nạp CHƯA có «chờ khách» — web bản mới: xem 41c) ==")
    shop.features = ()
    try:
        j3 = shop.create_order("T-003", "a@test.vn", "SaiMatKhau", [{"code": "coin_1050", "qty": 1}])
        job = shop.wait_job(j3, ("done", "failed", "review"))
        ok(job["status"] == "failed" and "Đăng nhập thất bại" in (job["message"] or ""), "báo failed kèm lý do", job["message"])
        ok(len(g.purchases) == 3, "không mua gì")
        ok([i["kind"] for i in job["images"]] == ["error"], "có ảnh màn hình lúc lỗi để người đối soát xem", job["images"])
        ok(wait_until(lambda: r.status().get("status") == "Chờ đơn", 8) and r.running(), "lỗi do khách → máy KHÔNG tự dừng", r.status())
    finally:
        shop.features = BASE_FEATURES

    print("\n== 4. Gói 1-lần đã mua từ trước → thất bại (chưa nạp) ==")
    j4 = shop.create_order("T-004", "owned@test.vn", "PassC#3", [{"code": "starter", "qty": 1}])
    job = shop.wait_job(j4, ("done", "failed", "review"))
    ok(job["status"] == "failed" and job["result"][0]["status"] == "unavailable", "gói không mua được → failed, gói đánh dấu unavailable", job)
    ok(len(g.purchases) == 3, "không mua gì")

    print("\n== 5. Mua được 1 phần (1 gói mua được, 1 gói đã mua) → chờ đối soát + máy tự dừng ==")
    j5 = shop.create_order("T-005", "owned@test.vn", "PassC#3", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}])
    job = shop.wait_job(j5, ("done", "failed", "review"))
    ok(job["status"] == "review" and "1/2" in (job["message"] or ""), "nạp 1/2 → review", job["message"])
    ok([(x["code"], x["qty_done"], x["status"]) for x in job["result"]] == [("coin_1050", 1, "done"), ("starter", 0, "unavailable")], "chi tiết từng gói đúng", job["result"])
    ok(len(g.purchases) == 4, "đúng 1 lần mua mới")
    ok(wait_until(lambda: not r.running(), 8) and r.status()["status"].startswith("DỪNG"), "có đơn cần đối soát → máy TỰ DỪNG chờ người", r.status())

    print("\n== 6. Bấm mua xong màn hình treo (không rõ đã trừ tiền chưa) → review, không mua tiếp ==")
    g6 = FakeGame(accounts(), freeze_on_buy=True)
    r6 = rig(g6)
    j6 = shop.create_order("T-006", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 3}])
    r6.start()
    job = shop.wait_job(j6, ("done", "failed", "review"))
    ok(job["status"] == "review" and "Không xác nhận được" in (job["message"] or ""), "không chắc → review (KHÔNG báo failed)", job["message"])
    ok(g6.clicks == 4, "dừng ngay sau lần bấm mua đầu tiên, không bấm mua lần 2-3", g6.clicks)
    ok(wait_until(lambda: not r6.running(), 8), "máy tự dừng")

    print("\n== 7. Game báo rõ «thanh toán thất bại» → failed (chắc chắn chưa trừ tiền) ==")
    g7 = FakeGame(accounts(), fail_payment=True)
    r7 = rig(g7)
    j7 = shop.create_order("T-007", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r7.start()
    job = shop.wait_job(j7, ("done", "failed", "review"))
    ok(job["status"] == "failed" and "nạp thất bại" in (job["message"] or ""), "báo failed kèm lý do", job["message"])
    ok(wait_until(lambda: r7.status().get("status") == "Chờ đơn", 8) and r7.running(), "máy chạy tiếp", r7.status())

    print("\n== 8. Không tìm thấy gói trên màn hình (lỗi cấu hình/máy) 2 đơn liền → máy tự dừng ==")
    j8a = shop.create_order("T-008a", "a@test.vn", "PassA#1", [{"code": "ghost", "qty": 1}])
    job = shop.wait_job(j8a, ("done", "failed", "review"))
    ok(job["status"] == "failed" and "không bắt đầu mua được" in (job["message"] or ""), "không thấy gói → failed (chưa chạm gì)", job["message"])
    ok(r7.running(), "lỗi máy lần 1 → vẫn chạy")
    j8b = shop.create_order("T-008b", "a@test.vn", "PassA#1", [{"code": "ghost", "qty": 1}])
    shop.wait_job(j8b, ("done", "failed", "review"))
    ok(wait_until(lambda: not r7.running(), 8) and "liên tiếp" in r7.status()["status"], "lỗi máy 2 đơn liên tiếp → TỰ DỪNG", r7.status())
    ok(g7.purchases == [], "không mua gì")

    print("\n== 8b. Apple ID của máy hết số dư («Insufficient Remaining Store Credit») → đơn thất bại + máy DỪNG ==")
    g8b = FakeGame(accounts(), apple_credit=True)
    r8b = rig(g8b)
    j8bb = shop.create_order("T-008c", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r8b.start()
    job = shop.wait_job(j8bb, ("done", "failed", "review"))
    ok(job["status"] == "failed" and "Apple ID của máy không trả được" in (job["message"] or ""),
       "báo failed (chưa trừ tiền) kèm lý do cụ thể về Apple ID", job["message"])
    ok(g8b.purchases == [], "không mua được gì")
    ok(wait_until(lambda: not r8b.running(), 8) and "Apple ID" in (r8b.status().get("status") or ""),
       "máy DỪNG chờ người xử lý (không nhận đơn tiếp)", r8b.status())

    print("\n== 9. Dừng thường khi đang làm dở: làm nốt đơn, KHÔNG nhận đơn mới ==")
    g9 = FakeGame(accounts())
    r9 = rig(g9)
    j9 = shop.create_order("T-009", "otp@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    r9.start()
    shop.wait_job(j9, ("need_otp",))
    j9b = shop.create_order("T-009b", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r9.runner.stop_machine(r9.name)            # dừng thường
    ok(r9.running() and r9.status().get("stopping") is True, "đang chờ OTP mà bấm Dừng → máy ở trạng thái «đang dừng…», chưa bỏ đơn", r9.status())
    customer(shop, j9, ["654321"])
    job = shop.wait_job(j9, ("done", "failed", "review"))
    ok(job["status"] == "done", "đơn đang dở vẫn được làm XONG", job)
    ok(wait_until(lambda: not r9.running(), 8), "xong đơn thì máy dừng hẳn")
    ok(shop.job(j9b)["status"] == "queued", "đơn mới KHÔNG bị máy đang dừng nhận", shop.job(j9b)["status"])

    print("\n== 10. Dừng NGAY khi chưa tới bước mua → failed (chưa nạp) ==")
    shop.move_to_manual(j9b)                    # admin kéo đơn chưa giao về xử lý tay (= huỷ khỏi hàng đợi của tool)
    g10 = FakeGame(accounts())
    r10 = rig(g10)
    j10 = shop.create_order("T-010", "otp@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    r10.start()
    shop.wait_job(j10, ("need_otp",))
    r10.stop(force=True)
    job = shop.wait_job(j10, ("done", "failed", "review"), 10)
    ok(job["status"] == "failed" and "dừng" in (job["message"] or "").lower(), "dừng ngay trước bước mua → failed", job["message"])
    ok(g10.purchases == [] and not r10.running(), "không mua gì, máy đã dừng")
    hold10 = r10.runner.hold_reason(r10.name)
    ok(bool(hold10) and "còn đăng nhập" in hold10 and r10.runner.customers()[0]["name"] == r10.name,
       "dừng ngay GIỮA đơn (đã bắt đầu đăng nhập, không chạy bước đăng xuất) → máy được GIỮ chờ người kiểm tra: game có thể còn đăng nhập tài khoản khách", hold10)
    r10.runner.stop_machine(r10.name); r10.runner.stop_all(force=True)
    ok(r10.runner.hold_reason(r10.name) == hold10, "…bấm Dừng / Dừng tất cả sau đó KHÔNG gỡ giữ")
    ok(r10.runner.start_machine(r10.name, {"id": "khac", "name": "Nhóm khác", "mode": "once", "devices": [r10.name]},
                                {"id": "s", "name": "S", "steps": [{"type": "home"}], "mode": "once", "loops": 1}) is False,
       "…và kịch bản của nhóm khác không chạy đè lên được")
    ok(r10.runner.ack_hold(r10.name) is True and r10.runner.hold_reason(r10.name) is None, "người vận hành xác nhận «Đã kiểm tra xong» → hết giữ")

    print("\n== 10b. Dừng NGAY đúng lúc đang gõ tài khoản (giữa các bước đăng nhập) → máy phải được GIỮ ==")
    g10b = FakeGame(accounts())
    r10b = rig(g10b)
    real_type = g10b.type

    def type_then_stop(s):
        real_type(s)
        if s == "a@test.vn":                       # vừa gõ xong tài khoản của khách → người vận hành bấm «Dừng ngay»
            r10b.runner.stop_machine(r10b.name, True)
    g10b.type = type_then_stop
    r10b.nav.e.udid, r10b.nav.h.port = "ab-12-cd", "/dev/cu.gia-10b"        # iPhone + cổng của PHIÊN đang dùng thật
    j10b = shop.create_order("T-010b", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r10b.start()
    job = shop.wait_job(j10b, ("done", "failed", "review"), 15)
    ok(wait_until(lambda: not r10b.running(), 8) and job["status"] == "failed" and g10b.purchases == [], "dừng ngay lúc đang gõ tài khoản → đơn failed (chưa nạp), máy dừng", (job["status"], job["message"]))
    hold10b = r10b.runner.hold_reason(r10b.name)
    ok(bool(hold10b) and [c["name"] for c in r10b.runner.customers()] == [r10b.name],
       "…và máy được GIỮ chờ người kiểm tra: tài khoản của khách đã được gõ vào game, không còn chắc «chưa đăng nhập» (trước đây máy KHÔNG được giữ)", hold10b)
    ok(r10b.runner.start_machine(r10b.name, {"id": "khac", "name": "Nhóm khác", "mode": "once", "devices": [r10b.name]},
                                 {"id": "s", "name": "S", "steps": [{"type": "home"}], "mode": "once", "loops": 1}) is False,
       "…nên kịch bản của nhóm khác không chạy đè lên được")
    c10b = r10b.runner.customers()[0]
    ok(c10b["udid"] == "AB12CD" and c10b["port"] == "/dev/cu.gia-10b" and r10b.runner.conflict("ten-khac", "AB-12-cd", None) == r10b.name,
       "máy của khách được ghi theo iPhone + cổng của phiên đang dùng thật (bộ chạy thật), UDID ở dạng chuẩn", c10b)
    # «Chạy lại» của CHÍNH nhóm đó: tự kiểm game đã đăng xuất; kiểm xong (sạch) thì mới hết giữ
    g10b.type = real_type
    r10b.start()
    ok(wait_until(lambda: r10b.status().get("status") == "Chờ đơn", 10) and r10b.running(), "«Chạy lại» của chính nhóm nhận đơn: máy tự đưa game về chưa đăng nhập rồi chờ đơn", r10b.status())
    r10b.stop()
    ok(r10b.runner.hold_reason(r10b.name) is None and r10b.runner.customers() == [],
       "lần chạy lại ĐÃ kiểm xong game sạch → trạng thái giữ cũ hết hiệu lực (dừng sau đó không giữ lại)", r10b.runner.hold_reason(r10b.name))

    print("\n== 10c. Tài khoản / mật khẩu tool KHÔNG gõ được → từ chối ngay, không đụng game, máy KHÔNG bị giữ ==")
    g10c = FakeGame(accounts())
    r10c = rig(g10c)
    r10c.start()
    ok(wait_until(lambda: r10c.status().get("status") == "Chờ đơn", 8), "máy đang chờ đơn")
    keys_c = len(g10c.keylog)
    j10c = shop.create_order("T-010c", "khách có dấu@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    job = shop.wait_job(j10c, ("done", "failed", "review"), 15)
    ok(job["status"] == "failed" and "không gõ được" in (job["message"] or "") and g10c.purchases == [] and "PassA#1" not in g10c.keylog[keys_c:],
       "tài khoản có ký tự tool không gõ được → đơn failed với lý do rõ ràng, KHÔNG gõ gì của khách vào game", (job["status"], job["message"], g10c.keylog[keys_c:]))
    j10c2 = shop.create_order("T-010c2", "a@test.vn", "mật khẩu có dấu", [{"code": "coin_1050", "qty": 1}])
    job2 = shop.wait_job(j10c2, ("done", "failed", "review"), 15)
    ok(job2["status"] == "failed" and "a@test.vn" not in g10c.keylog[keys_c:],
       "MẬT KHẨU không gõ được cũng bị phát hiện TRƯỚC khi gõ tài khoản (không gõ dở nửa chừng rồi bỏ)", (job2["status"], g10c.keylog[keys_c:]))
    ok(wait_until(lambda: r10c.status().get("status") == "Chờ đơn", 10) and r10c.running() and r10c.runner.hold_reason(r10c.name) is None and r10c.runner.customers()[0]["hold"] is None,
       "lỗi do dữ liệu của khách → máy KHÔNG bị dừng / giữ, chờ đơn tiếp như thường", r10c.status())
    r10c.stop()

    print("\n== 11. Tool tắt giữa chừng ==")
    # 11a: tắt TRƯỚC khi chạm bước mua → lần sau làm lại từ đầu
    g11 = FakeGame(accounts())
    r11 = rig(g11)
    j11 = shop.create_order("T-011", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    held = r11.client.claim(r11.name, "game-test")["job"]
    r11.journal.set(r11.name, job=held["id"], ref="T-011", phase="claimed", outcome=None, delivered=False)
    r11.start()
    job = shop.wait_job(j11, ("done", "failed", "review"))
    ok(job["status"] == "done" and g11.purchases == [("a@test.vn", "coin_1050")], "tắt trước khi mua → mở lại làm lại từ đầu, mua đúng 1 lần", (job["status"], g11.purchases))
    r11.stop()
    # 11b: tắt SAU khi đã chạm bước mua → tuyệt đối không chạy lại, báo review
    g12 = FakeGame(accounts())
    r12 = rig(g12)
    j12 = shop.create_order("T-012", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    held = r12.client.claim(r12.name, "game-test")["job"]
    r12.journal.set(r12.name, job=held["id"], ref="T-012", phase="purchasing", outcome=None, delivered=False)
    r12.start()
    job = shop.wait_job(j12, ("done", "failed", "review"))
    ok(job["status"] == "review" and "giữa lúc mua" in (job["message"] or ""), "tắt giữa lúc mua → review", job["message"])
    ok(g12.purchases == [] and g12.keylog == [], "KHÔNG đăng nhập/mua lại (không chạm vào máy)", (g12.purchases, g12.keylog))
    ok(wait_until(lambda: not r12.running(), 8), "máy dừng chờ người kiểm tra")
    # 11c: web nạp nói máy đang giữ đơn, tool không có ghi chép, và đơn ĐÃ có tiến độ (ai đó đã bắt đầu làm) → review
    g13 = FakeGame(accounts())
    r13 = rig(g13)
    j13 = shop.create_order("T-013", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r13.client.claim(r13.name, "game-test")
    r13.client.progress(shop.job_id(j13), "login", "Đang đăng nhập")
    r13.start()
    job = shop.wait_job(j13, ("done", "failed", "review"))
    ok(job["status"] == "review" and g13.purchases == [] and "PassA#1" not in g13.keylog, "đơn đang chạy dở mà tool mất ghi chép → review, không đăng nhập, không mua", (job["message"], g13.keylog))
    ok(wait_until(lambda: not r13.running(), 8), "máy dừng chờ người kiểm tra")
    # 11d: phản hồi «nhận đơn» không tới tool (mất mạng đúng lúc đó) → đơn CHƯA ai đụng tới → lần sau làm bình thường
    class LostClaim(Gateway):
        lost = 1
        def claim(self, *a, **k):
            r = super().claim(*a, **k)
            if r.get("job") and LostClaim.lost > 0:
                LostClaim.lost -= 1
                raise GatewayError(0, "network", "mất phản hồi (giả lập)")
            return r
    g13d = FakeGame(accounts())
    r13d = rig(g13d, gateway_cls=LostClaim)
    j13d = shop.create_order("T-013d", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r13d.start()
    job = shop.wait_job(j13d, ("done", "failed", "review"))
    ok(job["status"] == "done" and g13d.purchases == [("a@test.vn", "coin_1050")] and LostClaim.lost == 0,
       "mất phản hồi «nhận đơn» → đơn KHÔNG bị đẩy sang đối soát oan, vẫn nạp đúng 1 lần", (job["status"], job["message"], g13d.purchases))
    ok("lần giao trước chưa tới tool" in r13d.text(), "nhật ký ghi rõ là nhận lại đơn chưa bắt đầu")
    r13d.stop()

    print("\n== 12. Máy chưa sẵn sàng thì KHÔNG nhận đơn ==")
    g14 = FakeGame(accounts())
    g14.ble = False
    r14 = rig(g14)
    j14 = shop.create_order("T-014", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r14.start()
    time.sleep(1.5)
    ok(shop.job(j14)["status"] == "queued" and "Bluetooth" in r14.status().get("status", ""), "Bluetooth rớt → không xin việc, đơn vẫn nằm chờ", r14.status())
    g14.ble = True
    g14.can_shot = False
    time.sleep(1.2)
    ok(shop.job(j14)["status"] == "queued" and "chụp" in r14.status().get("status", ""), "không chụp được màn → cũng không xin việc", r14.status())
    g14.can_shot = True
    job = shop.wait_job(j14, ("done", "failed", "review"))
    ok(job["status"] == "done", "máy sẵn sàng lại → tự nhận và làm xong đơn", job["status"])
    r14.stop()

    print("\n== 13. Còn phiên của khách trước (đăng xuất hỏng) → KHÔNG nạp nhầm, KHÔNG tiêu tốn đơn của khách sau ==")
    # nhóm dùng bước đăng nhập riêng KHÔNG có bước chờ màn hình đăng nhập (cấu hình ẩu) + bước kết thúc không đăng xuất
    loose = {"login": [{"type": "launch", "app": "efootball"}, {"type": "type", "text": "{{username}}"},
                       {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
             "finish": [{"type": "home"}]}
    g15 = FakeGame(accounts())
    g15.user = "a@test.vn"                       # phiên cũ còn nguyên trong game
    r15 = rig(g15, local_steps=loose)
    j15 = shop.create_order("T-015", "otp@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    r15.start()
    ok(wait_until(lambda: not r15.running(), 10) and "đang đăng nhập" in r15.status()["status"], "máy thấy game còn đăng nhập tài khoản cũ → TỰ DỪNG trước khi nhận đơn", r15.status())
    ok(shop.job(j15)["status"] == "queued", "đơn của khách sau KHÔNG bị nhận (vẫn nằm chờ máy khác)", shop.job(j15)["status"])
    ok(g15.purchases == [] and "PassB#2" not in g15.keylog and "otp@test.vn" not in g15.keylog, "không gõ gì của khách sau vào phiên người khác, không mua gì", g15.keylog)
    shop.move_to_manual(j15)
    # lớp chặn thứ hai (ngay trong lúc làm đơn): game đang đăng nhập sẵn → không gõ tài khoản, báo failed + dừng máy
    pool_cfg = Gateway(shop.url, shop.key).pool("game-test")
    def direct(game, login_steps=None):
        st = jobflow.order_steps(dict(BASE_STEPS, login=login_steps) if login_steps else BASE_STEPS)
        class NoGw:                                # không gọi mạng: chỉ xét quyết định của luồng xử lý đơn
            def progress(self, *a, **k): return {"ok": True}
            def upload_image(self, *a, **k): return {"ok": True}
        job = {"id": "JDIRECT", "login": {"username": "otp@test.vn", "password": "PassB#2"}, "items": [{"code": "coin_1050", "name": "1050 Coins", "qty": 1, "ocr_text": "1050|1,050"}]}
        return jobflow.JobFlow(FakeNav(game), NoGw(), job, pool_cfg, st, opts={"login_wait": 2, "purchase_wait": 2, "clear_wait": 0.2}).run()
    gs = FakeGame(accounts()); gs.user = "a@test.vn"
    out = direct(gs)
    ok(out.result == "failed" and out.halt and out.session == "in" and "PassB#2" not in gs.keylog and gs.purchases == [],
       "đang đăng nhập sẵn tài khoản khác → KHÔNG gõ tài khoản của khách, failed + yêu cầu dừng máy", (out.result, out.halt, out.message, gs.keylog))
    gn = FakeGame(accounts())
    out = direct(gn, [{"type": "launch", "app": "khong-co-app-nay"}, {"type": "type", "text": "{{username}}"}, {"type": "type", "text": "{{password}}"}])
    ok(out.result == "failed" and out.fault and "màn hình đăng nhập" in out.message and "PassB#2" not in gn.keylog and "otp@test.vn" not in gn.keylog,
       "không THẤY màn hình chưa-đăng-nhập thì không gõ tài khoản (dù cũng không thấy chữ «đã đăng nhập»)", (out.message, gn.keylog))
    # bước kết thúc (đăng xuất) lỗi → máy dừng ngay sau đơn đó
    g16 = FakeGame(accounts(), no_logout=True)
    r16 = rig(g16)
    j16 = shop.create_order("T-016", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r16.start()
    job = shop.wait_job(j16, ("done", "failed", "review"))
    ok(job["status"] == "done", "đơn vẫn hoàn tất bình thường")
    ok(wait_until(lambda: not r16.running(), 10) and "đăng xuất" in r16.status()["status"], "không đăng xuất được → máy TỰ DỪNG, không nhận đơn sau", r16.status())

    print("\n== 14. Web nạp đóng đơn giữa chừng (lượt quét quá hạn chuyển sang đối soát) → tool dừng, không mua ==")
    g17 = FakeGame(accounts())
    r17 = rig(g17)
    j17 = shop.create_order("T-017", "otp@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    r17.start()
    shop.wait_job(j17, ("need_otp",))
    ok(shop.force_timeout(j17), "(web nạp chuyển đơn sang đối soát — như lượt quét «im lặng quá 30 phút»)")
    ok(wait_until(lambda: "đã đóng đơn" in r17.text(), 10), "tool nhận ra đơn đã bị đóng", r17.text()[-200:])
    ok(g17.purchases == [] and shop.job(j17)["status"] == "review" and shop.job(j17)["review_reason"] == "timeout",
       "không mua gì cho đơn đã đóng; tool không ghi đè trạng thái đối soát của web nạp", (g17.purchases, shop.job(j17)["status"]))
    r17.stop()

    print("\n== 15. Mất mạng lúc gửi kết quả → tự gửi lại, không làm lại đơn ==")
    class Flaky(Gateway):
        fails = 3
        def result(self, *a, **k):
            if Flaky.fails > 0:
                Flaky.fails -= 1
                raise GatewayError(0, "network", "mất mạng (giả lập)")
            return super().result(*a, **k)
    g18 = FakeGame(accounts())
    r18 = rig(g18, gateway_cls=Flaky)
    j18 = shop.create_order("T-018", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r18.start()
    job = shop.wait_job(j18, ("done", "failed", "review"), 30)
    ok(job["status"] == "done" and g18.purchases == [("a@test.vn", "coin_1050")], "kết quả tới được web nạp sau khi gửi lại; chỉ mua 1 lần", (job["status"], g18.purchases))
    ok("CHƯA gửi được kết quả" in r18.text(), "nhật ký có ghi lần gửi hỏng")
    wait_until(lambda: (r18.journal.get(r18.name) or {}).get("delivered") is True, 8)      # tool ghi sổ SAU khi web nạp nhận kết quả
    st = r18.journal.get(r18.name)
    ok(st["phase"] == "finished" and st["delivered"] is True, "sổ cục bộ đánh dấu đã gửi xong", st)
    r18.stop()

    print("\n== 17. Hộp thoại «mua thành công» của lần trước không đóng được → KHÔNG đếm nhầm thành lần mua mới ==")
    g19 = FakeGame(accounts(), sticky_result=True)
    r19 = rig(g19)
    j19 = shop.create_order("T-019", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 3}])
    r19.start()
    job = shop.wait_job(j19, ("done", "failed", "review"))
    ok(g19.purchases == [("a@test.vn", "coin_1050")], "game chỉ ghi nhận đúng 1 lần mua", g19.purchases)
    ok(job["status"] == "review" and "1/3" in (job["message"] or "") and job["result"][0]["qty_done"] == 1,
       "tool báo ĐÚNG 1/3 và chuyển đối soát (trước đây báo «nạp đủ 3 gói»)", (job["status"], job["message"], job["result"]))
    ok("còn chữ «nạp thành công»" in (job["message"] or ""), "lý do nói rõ: màn hình còn chữ của lần mua trước", job["message"])
    ok(len([i for i in job["images"] if i["kind"] == "bill"]) == 1, "chỉ 1 ảnh bill cho 1 lần mua thật", [i["kind"] for i in job["images"]])
    ok(wait_until(lambda: not r19.running(), 8), "máy dừng chờ người kiểm tra")

    print("\n== 18. Cổng serial lỗi đúng lúc bấm mua → «không chắc» (review), tuyệt đối không báo «chưa nạp» ==")
    g20 = FakeGame(accounts(), explode_click=4)          # lần bấm thứ 4 = «Mua ngay»: iPhone đã nhận, rồi cổng mới lỗi
    r20 = rig(g20)
    j20 = shop.create_order("T-020", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r20.start()
    job = shop.wait_job(j20, ("done", "failed", "review"))
    ok(g20.purchases == [("a@test.vn", "coin_1050")], "(game ĐÃ ghi nhận lần mua trước khi cổng lỗi)", g20.purchases)
    ok(job["status"] == "review", "tool báo review — shop không hoàn tiền nhầm cho đơn đã nạp (trước đây báo failed)", (job["status"], job["message"]))
    ok(wait_until(lambda: not r20.running(), 8), "máy dừng chờ người kiểm tra")
    g21 = FakeGame(accounts(), shot_fail_on="shop")      # hỏng TRƯỚC khi chạm vào gì ở bước mua
    r21 = rig(g21)
    j21 = shop.create_order("T-021", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r21.start()
    job = shop.wait_job(j21, ("done", "failed", "review"))
    ok(job["status"] == "failed" and g21.purchases == [] and g21.clicks == 2, "lỗi trước khi bấm bất cứ gì ở bước mua → failed (đúng là chưa nạp)", (job["status"], job["message"], g21.clicks))
    r21.stop(force=True)

    # danh sách mua chỉ có MỘT bước, và cổng lỗi ngay ở bước đó: chưa có bước mua nào «chạy xong» để đánh dấu rủi ro
    g20b = FakeGame(accounts(), one_tap_buy=True, explode_click=3)     # lần bấm thứ 3 = bấm vào gói = mua luôn
    r20b = rig(g20b, local_steps={"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}]})
    j20b = shop.create_order("T-020b", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r20b.start()
    job = shop.wait_job(j20b, ("done", "failed", "review"))
    ok(g20b.purchases == [("a@test.vn", "coin_1050")] and job["status"] == "review",
       "bước mua DUY NHẤT ném lỗi sau khi lệnh bấm đã ra cổng → vẫn là «không chắc» (review), không phải «chưa nạp»", (job["status"], job["message"], g20b.purchases))
    r20b.stop(force=True)

    # board thật gửi lệnh bấm trong một mạch «burst»: lỗi cổng ngay sau cú bấm mua cũng phải ra «không chắc»
    g20c = FakeGame(accounts(), one_tap_buy=True, explode_click=3, burst=True)
    r20c = rig(g20c, local_steps={"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}]})
    j20c = shop.create_order("T-020c", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r20c.start()
    job = shop.wait_job(j20c, ("done", "failed", "review"))
    ok(g20c.purchases == [("a@test.vn", "coin_1050")] and job["status"] == "review",
       "board kiểu thật (lệnh bấm đi trong mạch burst) + cổng chết ngay sau cú bấm mua → review, không phải «chưa nạp»", (job["status"], job["message"]))
    r20c.stop(force=True)
    g20d = FakeGame(accounts(), burst=True)
    r20d = rig(g20d)
    j20d = shop.create_order("T-020d", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 2}])
    r20d.start()
    job = shop.wait_job(j20d, ("done", "failed", "review"))
    ok(job["status"] == "done" and len(g20d.purchases) == 2, "board kiểu thật: đơn thường vẫn chạy trọn (đăng nhập → mua 2 → đăng xuất)", (job["status"], job["message"]))
    r20d.stop()

    print("\n== 18b. Các chốt an toàn quanh việc ĐỌC màn hình lúc mua ==")
    # con trỏ vừa bấm «Đóng» còn nằm trên màn, che đúng dòng «Mua thành công» của hộp thoại bị kẹt
    gh = FakeGame(accounts(), sticky_result=True, hide_under_pointer=True)
    rh = rig(gh)
    jh = shop.create_order("T-0H1", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 3}])
    rh.start()
    job = shop.wait_job(jh, ("done", "failed", "review"))
    ok(gh.purchases == [("a@test.vn", "coin_1050")] and job["status"] == "review" and "1/3" in (job["message"] or ""),
       "con trỏ che chữ kết quả của lần mua trước → tool CẤT con trỏ rồi mới đọc, nên vẫn thấy hộp thoại kẹt (không đếm khống 3/3)", (job["status"], job["message"], gh.purchases))
    wait_until(lambda: not rh.running(), 8)
    # chữ «Đã mua gói này» in sẵn trên một ô gói KHÁC: không được dùng để kết luận cho lần mua này
    gu = FakeGame(accounts(), unavail_label=True, slow_result=3)     # kết quả hiện chậm: lúc đầu trên màn chỉ có nhãn in sẵn
    ru = rig(gu)
    ju = shop.create_order("T-0U1", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    ru.start()
    job = shop.wait_job(ju, ("done", "failed", "review"))
    ok(job["status"] == "done" and gu.purchases == [("a@test.vn", "coin_1050")] and "có sẵn chữ của luật" in ru.text(),
       "chữ «không mua được» CÓ SẴN trên màn hình → bỏ qua luật đó, lần mua thật vẫn được tính là đã nạp (không báo «thất bại» oan cho đơn đã trừ tiền)", (job["status"], job["message"]))
    ru.stop()
    # verify vòng 5 (C-2): một lần OCR đọc HỤT không được quyết định thay
    # (a) nhãn «Đã mua gói này» có sẵn nhưng bị đọc hụt đúng lần nhìn đầu trước khi mua; kết quả thật hiện chậm
    gm1 = FakeGame(accounts(), unavail_label=True, slow_result=3, ocr_miss=("shop", "Đã mua gói này rồi", 1))
    rm1 = rig(gm1)
    jm1 = shop.create_order("T-0M1", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    rm1.start()
    job = shop.wait_job(jm1, ("done", "failed", "review"))
    ok(job["status"] == "done" and gm1.purchases == [("a@test.vn", "coin_1050")],
       "nhãn «không mua được» có sẵn bị đọc HỤT một lần lúc kiểm trước khi mua → vẫn không báo «thất bại» cho đơn đã trừ tiền", (job["status"], job["message"], gm1.purchases))
    rm1.stop()
    # (a2) nhãn có sẵn + game TREO sau khi bấm mua (không biết đã trừ tiền chưa): nhãn có sẵn không được biến «không rõ» thành «chưa nạp»
    for tag, miss, why in (("d", None, "nhãn «không mua được» có sẵn"),
                           ("e", ("shop", "Đã mua gói này rồi", 1), "…và bị đọc hụt ở lần nhìn ĐẦU trước khi mua"),
                           ("f", ("shop", "Đã mua gói này rồi", 1, 2), "…và bị đọc hụt ở lần nhìn CUỐI trước khi mua")):
        gfz = FakeGame(accounts(), unavail_label=True, freeze_on_buy=True, **({"ocr_miss": miss} if miss else {}))
        rfz = rig(gfz)
        jfz = shop.create_order("T-0F" + tag, "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        rfz.start()
        job = shop.wait_job(jfz, ("done", "failed", "review"))
        ok(job["status"] == "review", "%s + game treo sau khi bấm mua → «không rõ» (đối soát), KHÔNG phải «chưa nạp»" % why, (job["status"], job["message"]))
        wait_until(lambda: not rfz.running(), 8)
    # (b) hộp thoại «Mua thành công» của lần trước còn kẹt, nhưng bị đọc hụt đúng một lần → KHÔNG được coi là màn hình đã sạch
    gm2 = FakeGame(accounts(), sticky_result=True)
    rm2 = rig(gm2)
    jm2 = shop.create_order("T-0M2", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 3}])
    def miss_once():                                       # ngay sau lần mua thật: lần đọc kế tiếp của hộp thoại kẹt bị hụt chữ
        gm2.behavior["ocr_miss"] = ("result_ok", "Mua thành công!", 2)
    gm2.on_purchase = miss_once
    rm2.start()
    job = shop.wait_job(jm2, ("done", "failed", "review"))
    ok(gm2.purchases == [("a@test.vn", "coin_1050")] and job["status"] == "review" and job["result"][0]["qty_done"] == 1,
       "chữ «thành công» của lần trước bị đọc hụt vài lần → vẫn nhận ra hộp thoại kẹt (đếm đúng 1/3, không đếm khống)", (job["status"], job["message"], job["result"]))
    wait_until(lambda: not rm2.running(), 8)
    # (c) đọc kết quả: chữ báo lỗi chỉ được tin khi hiện ỔN ĐỊNH; «thành công» xuất hiện trong lúc chờ thì thắng
    class Seq:                                             # màn hình giả: mỗi lần đọc trả một dòng chữ kế tiếp
        def __init__(self, texts): self.texts, self.i, self.e, self.h = list(texts), 0, self, self
        def screenshot(self): return None
        def read_text(self, img=None, **kw):
            t = self.texts[min(self.i, len(self.texts) - 1)]; self.i += 1; return t
        def send(self, cmd, wait=0.5): return "OK home"
    def reader(texts, wait=3.0):
        class NoGw: pass
        jf = jobflow.JobFlow(Seq(texts), NoGw(), {"id": "J", "login": {}, "items": []}, pool_cfg, jobflow.order_steps(BASE_STEPS),
                             opts={"login_wait": 1, "purchase_wait": wait, "clear_wait": 0.2})
        return jf._read_result(list(jobflow.RESULT_RULES))[0]
    ok(reader(["Đang xử lý", "Thanh toán thất bại", "Mua thành công! Đóng"]) == "purchase_success", "thoáng thấy chữ «thất bại» rồi «thành công» hiện ra → tính là ĐÃ NẠP")
    ok(reader(["Đang xử lý", "Thanh toán thất bại. Đóng"]) == "purchase_fail", "chữ «thất bại» hiện ổn định (nhiều lần nhìn liền, đủ lâu) → mới kết luận thất bại")
    ok(reader(["Thanh toán thất bại", "Đang xử lý", "Đang xử lý", "Mua thành công!"]) == "purchase_success", "chữ báo lỗi chỉ lóe lên một lần (OCR nhầm) → không kết luận, chờ tiếp tới khi có kết quả thật")
    ok(reader(["Đang xử lý"], wait=0.6) is None, "hết giờ mà không có chữ kết quả nào → «không xác nhận được» (đơn sẽ chuyển đối soát)")
    ok(reader(["Đã mua gói này rồi"], wait=1.0) == "package_unavailable", "«không mua được» hiện ổn định → kết luận đúng loại")
    apple_dlg = ("Insufficient Remaining\nStore Credit\nPayment information is required to\ncontinue purchasing. Please sign in to\n"
                 "your Apple Account and click Billing Info Cancel Continue")
    ok(reader(["Đang xử lý", apple_dlg, apple_dlg, apple_dlg], wait=2.0) == "payment_problem",
       "màn Apple «Insufficient Remaining Store Credit» (chữ ngắt dòng như OCR thật) hiện ổn định → «payment_problem»")
    ok(reader(["Đang xử lý", apple_dlg, "Mua thành công! Đóng"], wait=2.0) == "purchase_success",
       "thoáng thấy màn Apple rồi «thành công» → vẫn thành công (không kết luận ở lần nhìn đầu)")

    # --- hằng số THẬT (NEG_GRACE mặc định) trên đồng hồ giả: game chậm không được làm báo sai «không mua được» sau khi đã mua (verify vòng 6, W-5) ---
    import types
    class Clock:
        t = 0.0
    real_time_mod, real_sleep_fn, real_grace = stepexec.time, stepexec._sleep, jobflow.JobFlow.NEG_GRACE      # (stepexec.time và jobflow.time là cùng một mô-đun time)
    prod_rules = [{"when": "logged_out", "value": "Konami ID"}, {"when": "login_success", "value": "Trang chủ"},
                  {"when": "purchase_success", "value": "Mua thành công"}, {"when": "purchase_fail", "value": "Thanh toán thất bại"},
                  {"when": "package_unavailable", "value": "Đã mua gói này"}]
    class LagNav:
        def __init__(self, t_label, t_ok_after, t_fail_after=None):
            self.t_label, self.t_ok_after, self.t_fail_after, self.pressed_at = t_label, t_ok_after, t_fail_after, None
            self.e = self; self.h = self
        def screenshot(self): Clock.t += 0.5; return None
        def read_text(self, img=None, **kw):
            Clock.t += 0.5
            txt = "Cửa hàng 1050 Coins Mua ngay"
            if Clock.t >= self.t_label: txt += " Ưu đãi tuần: Đã mua gói này rồi"          # nhãn in sẵn ở Ô KHÁC, hiện muộn
            if self.pressed_at is not None and self.t_ok_after is not None and Clock.t >= self.pressed_at + self.t_ok_after: txt += " Mua thành công!"
            if self.pressed_at is not None and self.t_fail_after is not None and Clock.t >= self.pressed_at + self.t_fail_after: txt += " Thanh toán thất bại"
            return txt
        def send(self, cmd, wait=0.5):
            if cmd.startswith("key"): self.pressed_at = Clock.t
            Clock.t += 0.2; return "OK " + cmd.split(" ")[0]
    def lag_run(t_label, t_ok_after, t_fail_after=None):
        Clock.t = 0.0
        nav = LagNav(t_label, t_ok_after, t_fail_after)
        steps = {"login": [], "finish": [], "otp": [], "nav": [], "after": [], "purchase": [{"type": "key", "name": "enter"}]}
        flow = jobflow.JobFlow(nav, None, {"id": "J", "items": [{"code": "c", "name": "1050 Coins", "qty": 1}]}, {"rules": prod_rules}, steps,
                               opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda *a, **k: None)
        return flow._buy_one({"code": "c", "name": "1050 Coins", "qty": 1}, {})[0]
    try:
        stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + s), strftime=time.strftime)
        stepexec._sleep = lambda sec, abort=None: setattr(Clock, "t", Clock.t + sec)
        jobflow.JobFlow.NEG_GRACE = PROD_NEG_GRACE
        wrong = [(tl, oa, lag_run(tl, oa)) for tl in (0.0, 6.0, 9.0, 20.0) for oa in (1.0, 5.0, 15.0, 25.0) if lag_run(tl, oa) != "ok"]
        ok(wrong == [], "hằng số THẬT: nhãn «Đã mua gói này» ở ô khác hiện muộn + hộp thoại «thành công» hiện chậm tới 25 s sau khi bấm → vẫn tính ĐÃ NẠP (trước đây báo «không mua được» dù đã trừ tiền)", wrong)
        ok(lag_run(0.0, None, 2.0) == "failed" and lag_run(0.0, None, None) in ("unavailable", "uncertain"),
           "hằng số THẬT: lỗi thật («Thanh toán thất bại» hiện sau 2 s, không bao giờ có «thành công») vẫn được kết luận «thất bại»; chỉ có nhãn cũ thì không bao giờ ra «thành công»")
        def lag_run_wait(t_label, t_ok_after, wait):
            Clock.t = 0.0
            nav = LagNav(t_label, t_ok_after)
            steps = {"login": [], "finish": [], "otp": [], "nav": [], "after": [], "purchase": [{"type": "key", "name": "enter"}]}
            flow = jobflow.JobFlow(nav, None, {"id": "J", "items": [{"code": "c", "name": "1050 Coins", "qty": 1}]}, {"rules": prod_rules}, steps,
                                   opts={"purchase_wait": wait, "clear_wait": 8}, log=lambda *a, **k: None)
            return flow._buy_one({"code": "c", "name": "1050 Coins", "qty": 1}, {})[0]
        wrong = [(w_, tl, oa, lag_run_wait(tl, oa, w_)) for w_ in (10, 20, 30, 45, 60, 120) for tl in (0.0, 6.0, 9.0) for oa in (1.0, 5.0, 9.0, 15.0, 20.0, 25.0, 30.0)
                 if oa + 6 < w_ and lag_run_wait(tl, oa, w_) != "ok"]
        ok(wrong == [], "hằng số THẬT: purchase_wait NGẮN (10–45 s) + nhãn cũ hiện muộn + «thành công» hiện chậm trong khoảng chờ → vẫn tính ĐÃ NẠP (trước đây ngưỡng co theo purchase_wait → báo «không mua được» dù đã mua)", wrong[:4])
        ok(lag_run_wait(0.0, None, 20) in ("uncertain", "unavailable") and lag_run_wait(0.0, None, 20) != "failed",
           "purchase_wait ngắn mà chỉ có nhãn cũ, không có «thành công» → không bao giờ ra «đã nạp»")
        class AdNav:                               # cửa hàng; có hộp quảng cáo thì chữ «Quảng cáo» + nút «Đóng» hiện ở lần nhìn đầu
            def __init__(self, ad):
                self.ad, self.sent, self.taps = ad, [], []
                self.e = self; self.h = self
            def screenshot(self): Clock.t += 0.5; return None
            def read_text(self, img=None, **kw):
                Clock.t += 0.5
                return "Cửa hàng 1050 Coins" + (" Quảng cáo Đóng" if self.ad else "")
            def find_text(self, needle, img=None, **kw):
                return (600, 300) if (self.ad and "dong" in stepexec.norm_text(needle)) else None
            def tap_at(self, x, y, click=True, verify=None):
                self.taps.append((x, y)); self.ad = False; return True
            def send(self, cmd, wait=0.5):
                self.sent.append(cmd); Clock.t += 0.2; return "OK " + cmd.split(" ")[0]
        def ad_run(ad):
            Clock.t = 0.0
            nav = AdNav(ad)
            steps = {"login": [], "finish": [], "otp": [], "nav": [], "after": [],
                     "purchase": [{"type": "tap_if", "text": "Quảng cáo", "tap": "Đóng", "timeout": 0}, {"type": "tap_text", "text": "Gói không có trên màn hình"}]}
            flow = jobflow.JobFlow(nav, None, {"id": "J", "items": [{"code": "c", "name": "1050 Coins", "qty": 1}]}, {"rules": prod_rules}, steps,
                                   opts={"purchase_wait": 20, "clear_wait": 8}, log=lambda *a, **k: None)
            return flow._buy_one({"code": "c", "name": "1050 Coins", "qty": 1}, {})[0], flow.risky, nav.taps, nav.sent
        clean_, dirty_ = ad_run(False), ad_run(True)
        ok(clean_[0] == "failed_tool" and clean_[1] is False and clean_[2] == [] and not any(c.startswith(("click", "key", "type")) for c in clean_[3]),
           "giai đoạn mua: bước «nếu thấy thì bấm» KHÔNG thấy gì (bỏ qua, chưa đụng vào máy) rồi bước kế không thấy gói → «chưa mua» (lỗi tool), KHÔNG thành «không chắc» / đối soát giả", clean_)
        ok(dirty_[0] == "uncertain" and dirty_[1] is True and dirty_[2] == [(600, 300)],
           "…còn nếu bước đó ĐÃ BẤM đóng một hộp thoại thì từ đó là «đã chạm luồng mua» → trục trặc sau nó vẫn là «không chắc» (đối soát)", dirty_)
        ok(lag_run(0.0, None, 55.0) == "uncertain" and lag_run(0.0, None, 40.0) == "uncertain" and lag_run(0.0, None, 15.0) == "failed",
           "hằng số THẬT: chữ báo lỗi chỉ mới hiện vài giây trước khi hết giờ (chưa ổn định đủ lâu, success có thể còn đang tới) → «không xác nhận được» (đối soát), KHÔNG kết luận thất bại")
    finally:
        stepexec.time, stepexec._sleep, jobflow.JobFlow.NEG_GRACE = real_time_mod, real_sleep_fn, real_grace
        jobflow.time = real_time_mod
    ok(PROD_NEG_GRACE >= 20, "hằng số NEG_GRACE thật đủ dài cho game chậm (≥ 20 s)", PROD_NEG_GRACE)

    # chụp màn hình trục trặc đúng MỘT lần ngay trước khi mua → thử lại, không bỏ đơn
    gs1 = FakeGame(accounts(), shot_fail_once="shop")
    rs1 = rig(gs1)
    js1 = shop.create_order("T-0S1", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    rs1.start()
    job = shop.wait_job(js1, ("done", "failed", "review"))
    ok(job["status"] == "done" and len(gs1.purchases) == 1, "chụp màn hình hỏng thoáng qua trước khi mua → đọc lại rồi mua bình thường", (job["status"], job["message"]))
    rs1.stop()
    # màn hình đổi trong lúc con trỏ đang được đưa tới → KHÔNG bấm (kiểm lại chữ cần bấm ngay trước khi bấm)
    gc = FakeGame(accounts(), change_before_click=True); gc.screen = "main"
    r = stepexec.exec_step(FakeNav(gc), {"type": "tap_text", "text": "Cửa hàng"}, {})
    ok(r[0] is False and r[2] is False and gc.clicks == 0, "bấm chữ: màn hình đổi trước khi kịp bấm → không bấm, và chắc chắn chưa chạm", r)
    gc2 = FakeGame(accounts(), change_before_click=True); gc2.screen = "main"
    r = stepexec.exec_step(FakeNav(gc2), {"type": "hold_text", "text": "Cửa hàng", "seconds": 1}, {})
    ok(r[0] is False and gc2.gestures == [], "giữ chữ: màn hình đổi trước khi kịp nhấn → không nhấn", (r, gc2.gestures))

    # Nút «Login» (trang e-mail KONAMI, đơn thật 2026-12-20): con trỏ đứng trên nút thì CẢ nút đổi màu (hiệu ứng rê chuột) → bộ đọc chữ hụt chữ
    # ở MỌI lần đọc lúc con trỏ còn trên nút, màn hình KHÔNG đổi. Trước đây: bước hỏng «thứ cần bấm không còn ở đó». Cách sửa nằm trong Nav
    # (nav._tap_at → hover_park — kiểm bằng ảnh dựng ở test_nav phần 3c); ở đây FakeNav làm theo đúng hợp đồng đó (FakeNav._hover_only) để kiểm phần
    # bộ chạy bước / đơn: bấm đúng MỘT lần, MỘT lần đưa con trỏ (không còn lớp «nhìn lại / đưa lại»), giai đoạn MUA giữ nguyên cách cũ.
    class CountNav(FakeNav):
        tries = 0

        def tap_at(self, x, y, click=True, verify=None, **kw):
            self.tries += 1
            return FakeNav.tap_at(self, x, y, click, verify, **kw)
    gv3 = FakeGame(accounts(), hover_drop=("login", "Đăng nhập", 99)); gv3.screen = "login"
    nv3 = CountNav(gv3)
    rv3 = stepexec.exec_step(nv3, {"type": "tap_text", "text": "Đăng nhập"}, {})
    ok(rv3[0] is True and gv3.clicks == 1 and gv3.focus == "user" and nv3.tries == 1,
       "bấm chữ: lần nào con trỏ đứng trên nút cũng đọc hụt (nút đổi màu dưới con trỏ, màn hình không đổi) → Nav kiểm trên ảnh lúc con "
       "trỏ đã ra khỏi nút → bấm đúng MỘT lần, một lần đưa con trỏ", (rv3, gv3.clicks, gv3.focus, nv3.tries))
    gv2 = FakeGame(accounts(), hover_drop=("login", "Đăng nhập", 99)); gv2.screen = "login"
    nv2 = CountNav(gv2); nv2.buying = True
    rv2 = stepexec.exec_step(nv2, {"type": "tap_text", "text": "Đăng nhập"}, {})
    ok(rv2[0] is False and rv2[2] is False and gv2.clicks == 0 and nv2.tries == 1 and VANISHED in rv2[1],
       "…giai đoạn MUA (nav.buying): giữ cách cũ — không xét «đổi màu», không đưa lại, không bấm (báo hỏng ngay)", (rv2, nv2.tries))
    gv2c = FakeGame(accounts(), hover_drop=("login", "Đăng nhập", 99)); gv2c.screen = "login"
    nv2c = CountNav(gv2c)
    with stepexec.careful_ocr(nv2c):
        rv2c = stepexec.exec_step(nv2c, {"type": "tap_text", "text": "Đăng nhập"}, {})
    ok(rv2c[0] is False and rv2c[2] is False and gv2c.clicks == 0 and nv2c.tries == 1 and VANISHED in rv2c[1],
       "…giai đoạn MUA qua careful_ocr (bước bấm gói — nav.buying KHÔNG bật): cũng giữ cách cũ, không bấm, không đưa lại", (rv2c, nv2c.tries))
    gv4 = FakeGame(accounts(), change_before_click=True); gv4.screen = "main"
    nv4 = CountNav(gv4)
    rv4 = stepexec.exec_step(nv4, {"type": "tap_text", "text": "Cửa hàng"}, {})
    ok(rv4[0] is False and gv4.clicks == 0 and nv4.tries == 1,
       "…màn hình đổi THẬT → không đưa lại, không bấm, báo hỏng như cũ", (rv4, nv4.tries))
    seen = iter([False, True])                     # hàm kiểm: lần con trỏ tới nơi không thấy (không phải nút đổi màu); lần sau (nếu có) thấy
    gv5 = FakeGame(accounts()); gv5.screen = "main"; nv5 = CountNav(gv5)
    rv5 = stepexec._tap(nv5, 300, 40, verify=lambda img: next(seen, True))
    ok(rv5[0] is False and nv5.tries == 1 and gv5.clicks == 0,
       "bấm toạ độ có hàm kiểm (ô gói / ảnh / chữ): «không còn ở đó» → không đưa lại con trỏ lần hai (không có lớp «nhìn lại» chồng lên Nav)",
       (rv5, nv5.tries))
    # cả một đơn: nút «Đăng nhập» nhạt màu dưới con trỏ ở MỌI lần đọc → đơn vẫn hoàn tất, không lỗi máy
    gv6 = FakeGame(accounts(), hover_drop=("login", "Đăng nhập", 99))
    rv6 = rig(gv6)
    jv6 = shop.create_order("T-0V6", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    rv6.start()
    job = shop.wait_job(jv6, ("done", "failed", "review"))
    ok(job["status"] == "done" and gv6.purchases == [("a@test.vn", "coin_1050")] and gv6.behavior["hover_drop"][2] < 99,
       "đơn thật: nút đăng nhập đọc hụt MỌI lần khi con trỏ đứng trên nó → bấm được, đơn hoàn tất", (job["status"], job["message"], gv6.behavior))
    rv6.stop()
    # cử chỉ hỏng: đã nhấn nút hay chưa?
    class Press:                                           # board có đếm số lần nhấn nút (như Hands thật)
        presses = 0
    gg = FakeGame(accounts()); ng = FakeNav(gg); ng.h = Press(); ng._hid_sent = 7
    r = stepexec.gesture(ng, "vuốt", lambda: False)
    ok(r[0] is False and r[2] is False and ng._hid_sent == 7 and "chưa chạm" in r[1], "cử chỉ hỏng mà nút CHƯA hề được nhấn (con trỏ không tới điểm đầu) → chắc chắn chưa chạm vào app", r)
    def half():
        ng.h.presses += 1; return False
    r = stepexec.gesture(ng, "vuốt", half)
    ok(r[0] is False and r[2] is True and ng._hid_sent == 8, "cử chỉ hỏng SAU khi đã nhấn nút → «không chắc» (ở bước mua sẽ thành review)", r)
    def boom():
        ng.h.presses += 1; raise OSError("cổng chết")
    try:
        stepexec.gesture(ng, "vuốt", boom); raised = False
    except OSError:
        raised = True
    ok(raised and ng._hid_sent == 9, "cử chỉ NÉM LỖI giữa chừng → bộ đếm lệnh đã tăng từ trước (bên gọi biết có thể đã chạm)")

    print("\n== 19. Sau đơn phải đối soát, bấm Chạy lại → máy tự đăng xuất khách cũ rồi mới nhận đơn của khách mới ==")
    ok(g6.user == "a@test.vn" and not r6.running(), "(máy ở kịch bản 6 đang dừng, game còn đăng nhập khách cũ)", (g6.user, g6.screen))
    g6.behavior["freeze_on_buy"] = False
    before = len(g6.purchases)
    j22 = shop.create_order("T-022", "owned@test.vn", "PassC#3", [{"code": "coin_1050", "qty": 1}])
    r6.start()
    job = shop.wait_job(j22, ("done", "failed", "review"))
    ok(job["status"] == "done", "đơn của khách mới hoàn tất (trước đây: failed vì game còn phiên cũ)", (job["status"], job["message"]))
    ok(g6.purchases[before:] == [("owned@test.vn", "coin_1050")], "tiền nạp vào ĐÚNG tài khoản của khách mới", g6.purchases)
    ok("kết thúc đơn (đăng xuất)" in r6.text(), "nhật ký ghi: thấy game còn đăng nhập → chạy bước đăng xuất trước")
    r6.stop()

    print("\n== 20. Pool thiếu luật bắt buộc → máy KHÔNG nhận đơn ==")
    g23 = FakeGame(accounts())
    r23 = rig(g23, pool="game-bare")
    j23 = shop.create_order("T-023", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}], pool="game-bare")
    r23.start()
    ok(wait_until(lambda: not r23.running(), 8) and "chưa đủ cấu hình" in r23.status()["status"] and "thiếu luật" in r23.status()["status"],
       "máy dừng ngay, nói rõ pool thiếu luật gì", r23.status())
    ok(shop.job(j23)["status"] == "queued" and g23.keylog == [] and g23.clicks == 0, "không nhận đơn, không đụng vào máy", (shop.job(j23)["status"], g23.keylog))
    shop.move_to_manual(j23)

    print("\n== 21. Kiểm bàn phím: không kiểm được thì KHÔNG coi là đạt ==")
    g24 = FakeGame(accounts(), kb_raise=1)               # lần kiểm đầu hỏng (chụp màn lỗi), lần sau được
    r24 = rig(g24, check_keyboard=True)
    j24 = shop.create_order("T-024", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r24.start()
    job = shop.wait_job(j24, ("done", "failed", "review"))
    ok(job["status"] == "done" and r24.nav.kb_calls == 2, "kiểm hỏng 1 lần → kiểm lại rồi mới nhận đơn", (job["status"], r24.nav.kb_calls))
    r24.stop()
    g25 = FakeGame(accounts(), kb_raise=99)
    r25 = rig(g25, check_keyboard=True)
    j25 = shop.create_order("T-025", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r25.start()
    ok(wait_until(lambda: not r25.running(), 10) and "không kiểm tra được bàn phím" in r25.status()["status"], "kiểm hỏng 3 lần liền → máy dừng (trước đây: coi như đạt)", r25.status())
    ok(shop.job(j25)["status"] == "queued", "không nhận đơn khi chưa kiểm được bàn phím")
    g26 = FakeGame(accounts(), kb_telex=True)
    r26 = rig(g26, check_keyboard=True)
    r26.start()
    ok(wait_until(lambda: not r26.running(), 10) and "Telex" in r26.status()["status"] and shop.job(j25)["status"] == "queued", "máy đang bật Telex → dừng, không nhận đơn", r26.status())
    shop.move_to_manual(j25)

    print("\n== 22. Mất phản hồi lúc xin OTP → gửi lại KHÔNG tốn thêm lượt xin của khách ==")
    class LostOtp(Gateway):
        lost = 1
        def otp_request(self, *a, **k):
            r = super().otp_request(*a, **k)
            if LostOtp.lost > 0:
                LostOtp.lost -= 1
                raise GatewayError(0, "network", "mất phản hồi (giả lập)")
            return r
    g27 = FakeGame(accounts())
    r27 = rig(g27, gateway_cls=LostOtp)
    j27 = shop.create_order("T-027", "otp@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    customer(shop, j27, ["654321"])
    r27.start()
    job = shop.wait_job(j27, ("done", "failed", "review"))
    ok(job["status"] == "done" and job["otp"]["seq"] == 1 and LostOtp.lost == 0, "gửi lại yêu cầu OTP → vẫn chỉ tính 1 lượt, đơn hoàn tất", (job["status"], job["otp"]))
    r27.stop()

    print("\n== 23. Web nạp tự đóng đơn (quá hạn → đối soát) khi tool ĐÃ mua được một phần → tool vẫn báo số đã mua cho người đối soát ==")
    g28 = FakeGame(accounts())
    r28 = rig(g28)
    j28 = shop.create_order("T-028", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 2}])
    g28.on_purchase = lambda: shop.force_timeout(j28)        # ngay lúc game ghi nhận lần mua đầu: lượt quét quá hạn chuyển đơn sang đối soát
    r28.start()
    ok(wait_until(lambda: not r28.running(), 15), "máy dừng sau khi biết đơn đã bị đóng", r28.status())
    wait_until(lambda: shop.late_reports(j28), 5)
    ev = shop.late_reports(j28)
    ok(g28.purchases == [("a@test.vn", "coin_1050")] and shop.job(j28)["status"] == "review", "mua được 1/2 thì đơn bị đóng → không mua tiếp, đơn vẫn chờ đối soát", (g28.purchases, shop.job(j28)["status"]))
    ok(len(ev) == 1 and "coin_1050" in ev[0] and " 1]" in ev[0], "nhật ký đơn trên web nạp có lời báo muộn kèm số đã mua của từng gói", ev)

    print("\n== 24. Vuốt + bấm giữ trong kịch bản → tool chạy đúng (gói nằm ở trang 2 của cửa hàng) ==")
    g30 = FakeGame(accounts())
    r30 = rig(g30, pool="game-swipe", local_steps={"nav": SWIPE_NAV})
    j30 = shop.create_order("T-030", "a@test.vn", "PassA#1", [{"code": "legend", "qty": 1}], pool="game-swipe")
    r30.start()
    job = shop.wait_job(j30, ("done", "failed", "review"))
    ok(job["status"] == "done" and g30.purchases == [("a@test.vn", "legend")], "đơn hoàn tất, mua đúng gói ở trang 2", (job["status"], job["message"], g30.purchases))
    ok(g30.gestures[:1] == [("flick", "left")] and len(g30.gestures) == 2 and g30.gestures[1][0] == "hold" and g30.gestures[1][3] == 0.5,
       "máy nhận đúng: vuốt sang trái rồi bấm giữ 0,5 giây vào chữ", g30.gestures)
    r30.stop()

    print("\n== 25. Vuốt / bấm giữ: đổi cấu hình thành bước, mô tả, chạy, báo lỗi ==")
    conv = jobflow.gw_step_to_engine
    ok(conv({"type": "swipe", "value": " LEFT "}) == {"type": "swipe", "dir": "left"}, "vuốt theo hướng")
    ok(conv({"type": "swipe", "value": "375,1000 > 375,400"}) == {"type": "swipe", "x1": 375, "y1": 1000, "x2": 375, "y2": 400}
       and conv({"type": "swipe", "value": "10 20 -> 30 40"})["x2"] == 30, "vuốt theo toạ độ «x1,y1 > x2,y2»")
    ok(conv({"type": "hold", "value": "636,468 @1.5s"}) == {"type": "hold", "x": 636, "y": 468, "seconds": 1.5}
       and conv({"type": "hold", "value": "636,468"})["seconds"] == 1.0 and conv({"type": "hold", "value": "1,2 @99s"})["seconds"] == 10.0,
       "bấm giữ toạ độ: «x,y @1.5s», mặc định 1 giây, tối đa 10 giây")
    ok(conv({"type": "hold_text", "value": "Sách @2s", "optional": True}) == {"type": "hold_text", "text": "Sách", "seconds": 2.0, "optional": True}, "bấm giữ vào chữ, giữ cờ «bỏ qua nếu lỗi»")
    bad = 0
    for v in ({"type": "swipe", "value": "cheo"}, {"type": "swipe", "value": "1,2"}, {"type": "hold", "value": "giua man hinh"}):
        try: conv(v)
        except stepexec.ConfigError: bad += 1
    ok(bad == 3, "giá trị sai dạng → báo lỗi cấu hình rõ ràng (không chạy bừa)", bad)
    ok(stepexec.describe({"type": "swipe", "dir": "left"}) and "trái" in stepexec.describe({"type": "swipe", "dir": "left"})
       and "giữ" in stepexec.describe({"type": "hold", "x": 1, "y": 2, "seconds": 1.5}).lower(), "có mô tả tiếng Việt cho nhật ký")
    gq = FakeGame(accounts()); nq = FakeNav(gq)
    ok(stepexec.exec_step(nq, {"type": "swipe", "x1": 375, "y1": 1000, "x2": 375, "y2": 400}, {}) == (True, "", True) and gq.gestures == [("swipe", 375, 1000, 375, 400)], "chạy bước vuốt theo toạ độ", gq.gestures)
    ok(stepexec.exec_step(nq, {"type": "hold", "x": 636, "y": 468, "seconds": 1.3}, {})[0] is True and gq.gestures[-1] == ("hold", 636, 468, 1.3), "chạy bước bấm giữ", gq.gestures)
    r = stepexec.exec_step(nq, {"type": "hold_text", "text": "Chữ không có trên màn", "seconds": 1}, {})
    ok(r[0] is False and r[2] is False and len(gq.gestures) == 2, "bấm giữ vào chữ KHÔNG có trên màn hình → lỗi, chắc chắn chưa chạm gì", r)
    gf = FakeGame(accounts(), pointer_fail=True); nf = FakeNav(gf)
    r = stepexec.exec_step(nf, {"type": "swipe", "dir": "up"}, {})
    ok(r[0] is False and r[2] is True and gf.gestures == [], "cử chỉ hỏng giữa chừng → coi là «không chắc đã chạm» (ở bước mua sẽ thành review, không phải failed)", r)
    try:
        stepexec.exec_step(nq, {"type": "swipe", "dir": "cheo"}, {}); raised = False
    except stepexec.ConfigError:
        raised = True
    ok(raised and set(("swipe", "hold", "hold_text")) <= set(stepexec.INPUT_TYPES), "hướng lạ → lỗi cấu hình; vuốt/bấm giữ được tính là «thao tác vào máy»")

    print("\n== 26. Đoạn «mở game» + điểm chặn trước khi gõ tài khoản ==")
    L = lambda *steps: [dict(s) for s in steps]
    std = L({"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3}, {"type": "tap_text", "text": "Đăng nhập"},
            {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"})
    ok([s["type"] for s in jobflow.open_prefix(std)] == ["launch", "wait_text"] and jobflow.credential_gate(std) == 3,
       "danh sách thường: đoạn mở game dừng TRƯỚC cú bấm đầu tiên; chặn ngay trước bước gõ {{username}}")
    fixed = L({"type": "launch", "app": "efootball"}, {"type": "type", "text": "vn"}, {"type": "key", "name": "enter"}, {"type": "type", "text": "{{username}}"})
    ok(len(jobflow.open_prefix(fixed)) == 3 and jobflow.credential_gate(fixed) == 3, "gõ chữ CỐ ĐỊNH (không phải của khách) vẫn thuộc đoạn mở game")
    tapin = L({"type": "launch", "app": "efootball"}, {"type": "tap_text", "text": "Vào bằng Game Center"})
    ok(jobflow.credential_gate(tapin) == 1 and jobflow.credential_gate([]) == 0 and jobflow.open_prefix(None) == [],
       "đăng nhập bằng cách BẤM (không gõ tài khoản): chặn ngay sau đoạn mở game, trước cú bấm")
    for odd in ("hold", "hold_text", "swipe", "tap"):
        ok(jobflow.open_prefix(L({"type": "launch", "app": "x"}, {"type": odd}, {"type": "wait", "seconds": 1})) == [{"type": "launch", "app": "x"}],
           "bước «%s» (có chạm vào app) không bao giờ nằm trong đoạn mở game" % odd)
    gp = FakeGame(accounts()); gp.user = "a@test.vn"                    # game còn phiên của khách trước
    rules = pool_cfg.get("rules") or []
    state = jobflow.session_probe(FakeNav(gp), {"login": std}, rules, 2)
    ok(state == "in" and gp.clicks == 0 and gp.keylog == ["efootball"], "dò phiên: chỉ mở game rồi ĐỌC màn hình — không bấm, không gõ gì của khách", (state, gp.clicks, gp.keylog))
    ok(jobflow.session_probe(FakeNav(FakeGame(accounts())), {"login": std}, rules, 2) == "out", "game chưa ai đăng nhập → «out»")
    gu = FakeGame(accounts())
    ok(jobflow.session_probe(FakeNav(gu), {"login": L({"type": "launch", "app": "app-khong-co"})}, rules, 1) == "unknown", "không nhận ra màn hình → «unknown» (máy sẽ không nhận đơn)")

    print("\n== 27. Máy đang giữ đơn của pool KHÁC với pool của nhóm → đối soát, không chạy bằng cấu hình sai ==")
    g29 = FakeGame(accounts())
    r29 = rig(g29, pool="game-swipe", local_steps={"nav": SWIPE_NAV})
    j29 = shop.create_order("T-029", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r29.client.claim(r29.name, "game-test")              # máy này đang giữ một đơn của pool game-test; nhóm vừa bị đổi sang game-swipe
    r29.start()
    job = shop.wait_job(j29, ("done", "failed", "review"))
    ok(job["status"] == "review" and "pool" in (job["message"] or "") and g29.purchases == [] and "PassA#1" not in g29.keylog,
       "đơn chuyển đối soát kèm lý do; không đăng nhập, không mua bằng các bước của pool khác", (job["status"], job["message"], g29.keylog))
    ok(wait_until(lambda: not r29.running(), 8), "máy dừng chờ người kiểm tra", r29.status())

    print("\n== 28. Board ESP32: tự kiểm / tự phục hồi LÚC RẢNH (trước khi nhận đơn) ==")
    import test_board as TB

    class BoardHands(FakeHands):
        """Bàn tay giả có «board» giả: ping / status / reset do FakeBoard trả lời (RAM, lý do reset…), còn lại như FakeHands."""
        def __init__(self, game, board):
            super().__init__(game)
            self.board, self.ser, self._rx = board, board.ser, b""

        def send(self, cmd, wait=0.5):
            if cmd in ("ping", "status", "reset"):
                return self.board.send(cmd, wait)
            return super().send(cmd, wait)

    gbd = FakeGame(accounts()); rbd = rig(gbd)
    brd = TB.FakeBoard([TB.line(heap=18000, min=9000), TB.GOOD])
    rbd.nav.h = BoardHands(gbd, brd)
    rbd.start()
    wait_until(lambda: brd.soft >= 1, 10)
    rbd.stop()
    ok(brd.soft == 1 and brd.hard == 0 and "reset mềm" in rbd.text() and "Board ESP32" in rbd.text(),
       "board sắp cạn RAM → bộ chạy tự khởi động lại board SỚM (lúc rảnh), ghi rõ vào nhật ký", (brd.soft, brd.hard, rbd.text()[-300:]))
    gok = FakeGame(accounts()); rok_ = rig(gok)
    bok = TB.FakeBoard([TB.GOOD])
    rok_.nav.h = BoardHands(gok, bok)
    rok_.start()
    time.sleep(1.5)
    rok_.stop()
    ok(bok.soft == 0 and bok.hard == 0 and "reset" not in rok_.text(), "board khoẻ → không reset gì", (bok.soft, bok.hard))
    gbr = FakeGame(accounts()); rbr = rig(gbr)
    bbr = TB.FakeBoard([TB.line(up=60, rst="brownout")])
    rbr.nav.h = BoardHands(gbr, bbr)
    rbr.start()
    wait_until(lambda: not rbr.running(), 12)
    sbr = rbr.status()
    ok(not rbr.running() and "board ESP32 không dùng được" in (sbr.get("status") or "") and not sbr.get("hold") and gbr.purchases == [] and bbr.soft == 0 and bbr.hard == 0,
       "board SỐNG nhưng nặng và reset không cứu được (vừa sụt nguồn) → 3 lần liền thì máy DỪNG báo rõ (không giữ chờ kiểm tra, không nhận đơn, không reset vô ích)", (sbr, bbr.soft, bbr.hard))
    gdd = FakeGame(accounts()); rdd = rig(gdd)
    bdd = TB.FakeBoard([TB.GOOD], silent_first=10 ** 12, dead=True)
    rdd.nav.h = BoardHands(gdd, bdd)
    rdd.start()
    wait_until(lambda: bdd.hard >= 1, 10)
    st_ = rdd.status()
    rdd.stop()
    ok(bdd.hard == 1 and "Chưa sẵn sàng" in (st_.get("status") or "") and gdd.purchases == [],
       "board ĐƠ (không trả lời) → thử reset cứng MỘT lần, máy báo «chưa sẵn sàng», không nhận đơn", (bdd.hard, st_.get("status")))

    print("\n== 30. Bước có điều kiện «nếu thấy chữ … thì bấm» (hộp thoại lúc có lúc không) ==")

    class Popup:                                   # màn hình giả: danh sách (các dòng chữ, {chữ: toạ độ}) theo từng lần chụp
        def __init__(self, shots):
            self.shots, self.n, self.taps, self.cur, self.sent = list(shots), 0, [], None, []
            self.e, self.h = self, self

        def screenshot(self):
            # Lần NHÌN LẠI ngay sau khi thấy nút (bước chờ nút đứng yên: _sleep(LOOK_SETTLE) rồi chụp lại — xem stepexec) chụp CÙNG màn hình
            # như trên máy thật (không có gì xảy ra giữa hai lần chụp sát nhau) → không tính là một «lần nhìn» mới của kịch bản giả.
            if SETTLE_HOLD[0] and self.cur is not None:
                SETTLE_HOLD[0] = False
                return self.cur
            SETTLE_HOLD[0] = False
            self.cur = self.shots[min(self.n, len(self.shots) - 1)]; self.n += 1
            return self.cur

        def read_text(self, img=None, **kw):
            return "\n".join((img or self.cur)[0])

        def find_text(self, needle, img=None, **kw):
            want = stepexec.norm_text(needle).replace(" ", "")
            for k, pos in (img or self.cur)[1].items():
                if want in stepexec.norm_text(k).replace(" ", ""):
                    return pos
            return None

        def tap_at(self, x, y, click=True, verify=None):
            if verify is not None and not verify(self.cur):
                return False
            self.taps.append((x, y))
            if len(self.taps) > 40:                # bước bấm mãi không dừng → bài thử HỎNG NGAY (không treo)
                raise AssertionError("bước bấm quá 40 lần — không có chốt dừng")
            return True

        def send(self, cmd, wait=0.5):
            self.sent.append(cmd)
            return "OK"
    gc = (["Hủy", "Chào mừng đến", "Game Center", "ID Apple"], {"Hủy": (73, 33), "Game Center": (668, 308)})
    title = (["FOOTBALL", "2027", "Konami Digital Entertainment"], {"FOOTBALL": (666, 435)})
    real_settle, real_sleep = stepexec.LOOK_SETTLE, stepexec._sleep
    stepexec.LOOK_SETTLE = 1e-9                   # ~0 giây, nhưng nhận ra được: _sleep(LOOK_SETTLE) = sắp NHÌN LẠI chỗ vừa thấy (xem Popup.screenshot)
    SETTLE_HOLD, HOLD_ON = [False], [True]         # HOLD_ON tắt ở mục 31: bài ở đó ghi SẴN ảnh của lần nhìn lại (màn hình đang trượt giữa hai lần)

    def _settle_sleep(sec, abort=None):
        SETTLE_HOLD[0] = HOLD_ON[0] and sec == stepexec.LOOK_SETTLE
    stepexec._sleep = _settle_sleep
    try:
        ti = {"type": "tap_if", "text": "Game Center", "tap": "Hủy", "timeout": 8}
        n1 = Popup([gc, title])
        r1 = stepexec.exec_step(n1, ti, {})
        ok(r1[0] is True and r1[2] is True and n1.taps == [(73, 33)] and n1.sent == ["home", "click", "home"] and "đã bấm «Hủy»" in r1[1],
           "thấy hộp thoại → bấm đúng chữ cần bấm (một lần), cất con trỏ rồi mới nhìn lại, báo «đã bấm»", (r1, n1.taps, n1.sent))
        n2 = Popup([title])
        r2 = stepexec.exec_step(n2, dict(ti, timeout=0), {})
        ok(r2 == (True, "không thấy «Game Center» — bỏ qua", False) and n2.taps == [] and n2.sent == ["home"] and n2.n == 1,
           "không có hộp thoại (timeout 0: chỉ xem một lần) → bước XONG, không bấm gì (chỉ cất con trỏ trước khi nhìn)", (r2, n2.n))

        class Covered(Popup):
            """Con trỏ che chữ: dòng / nút nằm dưới con trỏ thì bộ đọc không ra. `at` = chỗ con trỏ của bước TRƯỚC; «home» cất nó về góc."""
            def __init__(self, shots, at):
                super().__init__(shots)
                self.at = at

            def _hid(self, k, img):
                p = (img or self.cur)[1].get(k)
                return bool(p and self.at and abs(p[0] - self.at[0]) <= 60 and abs(p[1] - self.at[1]) <= 30)

            def read_text(self, img=None, **kw):
                return "\n".join(k for k in (img or self.cur)[0] if not self._hid(k, img))

            def find_text(self, needle, img=None, **kw):
                want = stepexec.norm_text(needle).replace(" ", "")
                return next((p for k, p in (img or self.cur)[1].items() if want in stepexec.norm_text(k).replace(" ", "") and not self._hid(k, img)), None)

            def send(self, cmd, wait=0.5):
                self.at = None if cmd == "home" else self.taps[-1] if cmd == "click" else self.at
                return super().send(cmd, wait)
        link = (["my.konami.net", "Log In with Another KONAMI ID"], {"Log In with Another KONAMI ID": (666, 480)})
        blank = (["my.konami.net", "E-mail address"], {"E-mail address": (398, 353)})
        tl = {"type": "tap_if", "text": "Log In with Another KONAMI ID", "timeout": 0}
        c1 = Covered([link, blank], (667, 470))
        s1 = stepexec.exec_step(c1, dict(tl), {})
        ok(s1[0] is True and s1[2] is True and c1.taps == [(666, 480)] and c1.sent == ["home", "click", "home"],
           "con trỏ của bước TRƯỚC che đúng dòng chữ cần nhận → cất con trỏ trước lần nhìn đầu, thấy, bấm đúng một lần (không «không thấy — bỏ qua»)", (s1, c1.taps, c1.sent))
        res = []
        for how in ("buying", "careful"):
            c2 = Covered([link, blank], (667, 470))
            c3 = Covered([link, blank], None)
            for c in (c2, c3):
                setattr(c, how, True)
            s2, s3 = stepexec.exec_step(c2, dict(tl), {}), stepexec.exec_step(c3, dict(tl), {})
            res.append((s2[0] is True and s2[2] is False and c2.taps == [] and c2.sent == [], s3[0] is True and c3.taps == [(666, 480)] and c3.sent == ["click"], s2, c2.sent, s3, c3.sent))
        ok(all(a and b for a, b, *_ in res), "giai đoạn MUA (nav.buying / careful): y như cũ — không thêm lệnh cất con trỏ nào, trước lần nhìn đầu cũng như sau cú bấm", res)
        n3 = Popup([title, title, gc, title])
        r3 = stepexec.exec_step(n3, ti, {})
        ok(r3[0] is True and n3.taps == [(73, 33)] and n3.n == 5, "hộp thoại hiện CHẬM (lần chụp thứ 3) → vẫn bắt được trong thời gian chờ rồi bấm (sau cú bấm nhìn hai lần)", (r3, n3.n))
        n4 = Popup([(["Game Center", "ID Apple"], {"Game Center": (668, 308)})])
        r4 = stepexec.exec_step(n4, dict(ti, timeout=0), {})
        ok(r4[0] is False and r4[2] is False and n4.taps == [] and "không thấy chữ «Hủy» để bấm" in r4[1],
           "hết thời gian chờ mà vẫn thấy hộp thoại nhưng KHÔNG thấy chữ cần bấm → bước hỏng (màn hình đang bị chắn — không đi tiếp bấm nhầm)", r4)
        slide = (["Game Center"], {})                  # hộp thoại đang trượt vào: tiêu đề đã hiện, nút «Hủy» chưa
        n4b = Popup([slide, slide, gc, title])
        r4b = stepexec.exec_step(n4b, ti, {})
        ok(r4b[0] is True and n4b.taps == [(73, 33)] and n4b.n == 5, "nút cần bấm hiện CHẬM hơn chữ (hộp thoại đang trượt vào) → nhìn lại rồi bấm, không báo hỏng vội", (r4b, n4b.n))
        # đo thật trên iPhone 8: trước trang «Chào mừng đến Game Center» (có «Hủy») còn trang «Tính năng mới trong Game Center» (chỉ có «Tiếp tục»)
        news = (["Tính năng mới trong", "Game Center", "Tiếp tục"], {"Tiếp tục": (668, 694), "Game Center": (324, 405)})
        real = {"type": "tap_if", "timeout": 0, "cases": [{"text": "Game Center", "tap": "Hủy"}, {"text": "Tính năng mới", "tap": "Tiếp tục"}]}
        n4c = Popup([news, gc, title])
        r4c = stepexec.exec_step(n4c, real, {})
        ok(r4c[0] is True and n4c.taps == [(668, 694), (73, 33)],
           "hai màn hình cùng có chữ «Game Center»: màn nào không có nút của trường hợp thứ nhất thì xét trường hợp kế (bấm «Tiếp tục»), màn sau mới bấm «Hủy»", (r4c, n4c.taps))
        n5 = Popup([gc, title])
        r5 = stepexec.exec_step(n5, {"type": "tap_if", "text": "Game Center|Trung tâm trò chơi"}, {})
        ok(r5[0] is True and n5.taps == [(668, 308)], "không ghi «bấm vào đâu» → bấm chính chữ vừa thấy; nhiều cách viết ngăn bằng «|»", (r5, n5.taps))

        # NHIỀU trường hợp trong một bước: hỏi mật khẩu → Hủy; Game Center → Hủy; không thấy gì → bỏ qua
        pw = (["Đăng nhập bằng ID Apple", "Nhập mật khẩu cho tài khoản", "Hủy", "OK"], {"Hủy": (300, 500), "OK": (520, 500)})
        multi = {"type": "tap_if", "timeout": 0, "cases": [{"text": "mật khẩu", "tap": "Hủy"}, {"text": "Game Center", "tap": "Hủy"}]}
        m1 = Popup([pw, gc, title])
        q1 = stepexec.exec_step(m1, multi, {})
        ok(q1[0] is True and q1[2] is True and m1.taps == [(300, 500), (73, 33)] and m1.sent == ["home"] + ["click", "home"] * 2 and "thấy «mật khẩu»" in q1[1] and "thấy «Game Center»" in q1[1],
           "hai hộp thoại nối nhau (hỏi mật khẩu rồi Game Center) → bấm «Hủy» của TỪNG cái, đúng chỗ, rồi xong", (q1, m1.taps))
        m2 = Popup([gc, pw, title])
        q2 = stepexec.exec_step(m2, multi, {})
        ok(q2[0] is True and m2.taps == [(73, 33), (300, 500)], "hộp thoại hiện theo thứ tự NGƯỢC lại → vẫn xử lý đủ (không phụ thuộc thứ tự ghi trong bước)", (q2, m2.taps))
        m3 = Popup([title])
        q3 = stepexec.exec_step(m3, multi, {})
        ok(q3 == (True, "không thấy «mật khẩu» / «Game Center» — bỏ qua", False) and m3.taps == [], "không có hộp thoại nào → bỏ qua, không bấm gì", q3)
        m4 = Popup([gc, title])
        q4 = stepexec.exec_step(m4, multi, {})
        ok(q4[0] is True and m4.taps == [(73, 33)], "chỉ một trong các trường hợp xảy ra → chỉ bấm cái đó")
        m5 = Popup([gc])                               # bấm «Hủy» rồi mà hộp thoại vẫn còn mãi
        q5 = stepexec.exec_step(m5, multi, {})
        ok(q5[0] is False and q5[2] is True and len(m5.taps) == stepexec.IF_REPEAT and "hộp thoại không đóng" in q5[1],
           "bấm rồi mà hộp thoại KHÔNG đóng → dừng sau %d lần, báo hỏng (không bấm mãi)" % stepexec.IF_REPEAT, (q5, m5.taps))
        m6 = Popup([(["Nhập mật khẩu"], {})])
        q6 = stepexec.exec_step(m6, multi, {})
        ok(q6[0] is False and m6.taps == [] and "không thấy chữ «Hủy» để bấm" in q6[1], "thấy hộp thoại nhưng không thấy nút cần bấm → hỏng, không bấm bừa", q6)
        for bad in ({"type": "tap_if", "cases": ["rác"]}, {"type": "tap_if", "cases": [{"text": "a"}, {"text": ""}]}):
            try:
                stepexec.exec_step(Popup([gc]), bad, {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "danh sách trường hợp sai dạng → báo lỗi cấu hình")
        ok(stepexec.describe(multi) == "Nếu thấy chữ «mật khẩu» thì bấm «Hủy»; Nếu thấy chữ «Game Center» thì bấm «Hủy»", "mô tả bước nhiều trường hợp", stepexec.describe(multi))

        class Moved(Popup):                          # chữ cần bấm biến mất trước khi con trỏ tới nơi
            def tap_at(self, x, y, click=True, verify=None):
                self.cur = title
                return super().tap_at(x, y, click, verify)
        n6 = Moved([gc])
        r6 = stepexec.exec_step(n6, ti, {})
        ok(r6[0] is False and n6.taps == [] and not [c for c in n6.sent if "click" in c],
           "hộp thoại tự biến mất trước khi kịp bấm → KHÔNG bấm vào chỗ cũ (chỉ cất con trỏ về góc để nhìn lại)", (r6, n6.sent))
        for bad in ({"type": "tap_if", "text": ""}, {"type": "tap_if", "text": "x", "timeout": "abc"}):
            try:
                stepexec.exec_step(Popup([gc]), bad, {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "bước có điều kiện cấu hình sai (%s) → báo lỗi cấu hình, không chạy bừa" % ("thiếu chữ cần thấy" if not bad["text"] else "thời gian chờ không phải số"))
        ok(stepexec.describe(ti) == "Nếu thấy chữ «Game Center» thì bấm «Hủy»" and stepexec.describe({"type": "tap_if", "text": "{{otp}}", "optional": True}, {"otp": "123"}) == "Nếu thấy chữ «{{otp}}» thì bấm «{{otp}}» (bỏ qua nếu lỗi)",
           "mô tả bước có điều kiện; biến bí mật vẫn chỉ hiện TÊN biến", stepexec.describe(ti))
        ok("tap_if" in stepexec.INPUT_TYPES, "bước có điều kiện được tính là bước CÓ THỂ chạm vào máy (trong giai đoạn mua: trục trặc sau nó là «không chắc», không phải «chưa nạp»)")
        login = [{"type": "launch", "app": "efootball"}, ti, {"type": "wait_text", "text": "Konami ID"}, {"type": "tap_text", "text": "Đăng nhập"}, {"type": "type", "text": "{{username}}"}]
        ok([x["type"] for x in jobflow.open_prefix(login)] == ["launch", "tap_if", "wait_text"] and jobflow.credential_gate(login) == 4,
           "trong các bước đăng nhập, bước dọn hộp thoại thuộc «đoạn mở game» (chạy cả khi kiểm «game chưa đăng nhập» trước lúc nhận đơn); chốt chặn vẫn ở bước gõ tài khoản")
        # bộ chạy kịch bản thường dùng CÙNG cách làm
        import engine
        n7 = Popup([gc, title])
        ok7, msg7 = engine.run_step(n7, ti)
        n8 = Popup([title])
        ok8, msg8 = engine.run_step(n8, dict(ti, timeout=0))
        ok(ok7 is True and n7.taps == [(73, 33)] and "đã bấm" in msg7 and ok8 is True and n8.taps == [] and "bỏ qua" in msg8 and "tap_if" in stepexec.STEP_TYPES,
           "kịch bản thường / thử một bước: cùng kết quả (bấm khi thấy, bỏ qua khi không thấy) và nói rõ đã làm gì", (msg7, msg8))

        class Slow(Popup):                           # đưa con trỏ tới nơi tốn thời gian THẬT (trên máy thật: vài giây tới hơn chục giây)
            def tap_at(self, x, y, click=True, verify=None):
                time.sleep(0.25)
                return super().tap_at(x, y, click, verify)
        loading = (["đang tải"], {})
        m7 = Slow([pw, loading, gc, title])
        q7 = stepexec.exec_step(m7, dict(multi, timeout=0.2), {})
        ok(q7[0] is True and m7.taps == [(300, 500), (73, 33)],
           "bấm xong một hộp thoại thì thời gian chờ được tính LẠI từ lúc đó (đưa con trỏ tới nơi đã ngốn hết thời gian chờ ban đầu) → hộp thoại kế hiện sau một nhịp vẫn được xử lý",
           (q7, m7.taps))

        # «thì NHẤN PHÍM»: hộp «lưu mật khẩu» của iOS không nhận cú bấm của con trỏ, chỉ đóng được bằng phím esc (đo trên trang đăng nhập KONAMI)
        sp = (["Bạn có muốn lưu mật khẩu này để sử dụng với các", "ứng dụng và trang web không?", "Lưu mật khẩu", "Không lưu cho trang này", "Để sau"],
              {"Lưu mật khẩu": (667, 433), "Không lưu cho trang này": (663, 550), "Để sau": (667, 675)})
        # Cú bấm lên hộp thoại hệ thống có lúc KHÔNG «ăn» (đo trên iPhone 8: bước báo đã bấm mà hộp thoại vẫn còn) → bước một trường hợp
        # cũng phải nhìn lại: còn thì bấm lần nữa, hết mới báo xong; bấm đủ số lần vẫn còn thì HỎNG (không báo ✓ để các bước sau trượt khó hiểu).
        k1 = Popup([gc, gc, gc, title])
        j1 = stepexec.exec_step(k1, ti, {})
        ok(j1[0] is True and k1.taps == [(73, 33), (73, 33)] and "đã bấm «Hủy» (2 lần)" in j1[1], "bấm lần đầu không ăn (nhìn lại rồi kiểm thêm lần nữa vẫn còn hộp thoại) → bấm lần nữa, báo rõ đã bấm 2 lần", (j1, k1.taps))
        k1b = Popup([gc, gc, title])
        j1b = stepexec.exec_step(k1b, ti, {})
        ok(j1b[0] is True and k1b.taps == [(73, 33)] and "2 lần" not in j1b[1], "hộp thoại ĐÓNG CHẬM (lần nhìn lại còn, kiểm thêm thì đã hết) → KHÔNG bấm lần hai, bước xong", (j1b, k1b.taps))

        class LateClose(Popup):                      # hộp thoại tự đóng đúng lúc con trỏ đang đi tới để bấm lần hai
            def tap_at(self, x, y, click=True, verify=None):
                if self.taps:
                    self.cur = title
                    self.shots = [title]
                    return False
                return super().tap_at(x, y, click, verify)
        k1c = LateClose([gc, gc, gc, gc])
        j1c = stepexec.exec_step(k1c, ti, {})
        ok(j1c[0] is True and k1c.taps == [(73, 33)], "lần bấm lặp bị chặn vì hộp thoại vừa đóng trong lúc con trỏ đang đi → nhìn lại thấy đã hết → bước XONG (không báo «con trỏ không tới nơi»)", (j1c, k1c.taps))
        flick = [gc, gc] + [title, gc] * 40          # sau lần bấm đầu: lần nhìn thấy hộp thoại, lần kiểm lại thì không, cứ thế mãi
        k1e = Popup(flick)
        j1e = stepexec.exec_step(k1e, ti, {})
        ok(j1e[0] is False and j1e[2] is True and k1e.taps == [(73, 33)] and "lúc thấy lúc không" in j1e[1] and k1e.n <= 4 + 2 * (stepexec.IF_FLIPS_MAX + 2),
           "hộp thoại lúc thấy lúc không (chữ nhấp nháy / đọc lúc được lúc không) → bước DỪNG sau %d lần nhìn lại, không nhìn mãi và không bấm thêm" % stepexec.IF_FLIPS_MAX, (j1e, k1e.n))
        k1f = Popup([sp, sp] + [title, sp] * 40)
        j1f = stepexec.exec_step(k1f, {"type": "tap_if", "text": "lưu mật khẩu này", "key": "esc", "timeout": 0}, {})
        ok(j1f[0] is False and k1f.sent == ["home", "key esc"] and "lúc thấy lúc không" in j1f[1], "…trường hợp «nhấn phím» cũng có chốt dừng đó (và không nhấn phím thêm)", (j1f, k1f.sent))
        # «xong khi thấy chữ» (until): chờ lâu được (hộp thoại hiện muộn sau khi game tải) mà màn hình đã sạch thì xong ngay
        home = (["Home", "Shop", "Academy", "Extras", "Match"], {"Shop": (514, 110)})
        bonus = (["Login Bonus", "Continue", "10,000"], {"Continue": (668, 587)})
        loading = (["KONAMI"], {})
        pops = {"type": "tap_if", "timeout": 60, "until": "Shop", "cases": [{"text": "Login Bonus", "tap": "Continue"}, {"text": "Sign Players", "tap": "OK"}]}
        real_stable = stepexec.UNTIL_STABLE
        stepexec.UNTIL_STABLE = 0.3                     # (bài thử: «sạch liên tục» rút còn 0,3 giây cho nhanh)
        u1 = Popup([loading, loading, loading, bonus, home])
        t0 = time.time()
        v1 = stepexec.exec_step(u1, pops, {})
        ok(v1[0] is True and u1.taps == [(668, 587)] and time.time() - t0 < 5 and "Continue" in v1[1],
           "hộp thoại hiện MUỘN (sau 3 lần nhìn) → vẫn bắt được; xử lý xong, thấy «Shop» là xong NGAY (không chờ hết 60 giây)", (v1, u1.taps))
        u2 = Popup([home])
        v2 = stepexec.exec_step(u2, pops, {})
        ok(v2 == (True, "thấy «Shop» — không có gì phải xử lý", False) and u2.taps == [] and u2.n >= 2,
           "màn hình đã sạch ngay từ đầu → xong ngay khi «sạch» đủ lâu (không chờ hết 60 giây), không bấm gì", (v2, u2.n))
        covered = (["Home", "Shop", "Sign Players", "OK"], {"OK": (667, 571)})     # chữ «until» lộ ra nhưng hộp thoại vẫn đang che
        u3 = Popup([covered, home])
        v3 = stepexec.exec_step(u3, pops, {})
        ok(v3[0] is True and u3.taps == [(667, 571)], "chữ «until» có trên màn hình nhưng vẫn còn hộp thoại → xử lý hộp thoại trước (trường hợp được xét trước «until»)", (v3, u3.taps))
        slid = (["Home", "Shop", "Sign Players"], {})                         # thấy chữ hộp thoại mà chưa thấy nút → không được coi là sạch
        u4 = Popup([slid, covered, home])
        v4 = stepexec.exec_step(u4, pops, {})
        ok(v4[0] is True and u4.taps == [(667, 571)], "hộp thoại đang trượt vào (chưa thấy nút) mà «until» đã lộ → KHÔNG kết thúc sớm, chờ nút rồi bấm", (v4, u4.taps))

        class Slow(Popup):                           # mỗi lần chụp mất 0,1 giây thật: hộp thoại «trượt vào» kéo dài LÂU HƠN thời gian «sạch liên tục»
            def screenshot(self):
                time.sleep(0.1)
                return super().screenshot()
        u4b = Slow([slid] * 6 + [covered, home])
        v4b = stepexec.exec_step(u4b, pops, {})
        ok(v4b[0] is True and u4b.taps == [(667, 571)], "…kể cả khi chữ của hộp thoại (chưa có nút) cùng «until» kéo dài quá thời gian «sạch» → vẫn chờ nút, không kết thúc sớm / không báo hỏng sớm", (v4b, u4b.taps))
        ok(stepexec.describe(pops).endswith(" (xong khi thấy «Shop»)"), "mô tả bước nói rõ điều kiện xong sớm", stepexec.describe(pops))
        u5 = Popup([home, bonus, home])                # đo thật: tab «Shop» hiện THOÁNG QUA trước khi «Login Bonus» trượt vào
        v5 = stepexec.exec_step(u5, pops, {})
        ok(v5[0] is True and u5.taps == [(668, 587)], "«Shop» chỉ thoáng qua (chưa đủ thời gian «sạch liên tục») → KHÔNG kết thúc sớm; hộp thoại hiện sau đó vẫn được xử lý", (v5, u5.taps))
        # nút không đọc được chữ (đo thật: chữ «OK» xanh nhạt của hộp «Sign Players» không có trong kết quả đọc chữ) → «bấm tại toạ độ»
        sign = (["Home", "Extras", "Sign Players", "Sign players to create your ideal team."], {})
        atc = {"type": "tap_if", "timeout": 60, "until": "Shop", "cases": [{"text": "Sign Players", "at": [667, 571]}]}
        u6 = Popup([sign, home])
        v6 = stepexec.exec_step(u6, atc, {})
        ok(v6[0] is True and u6.taps == [(667, 571)] and "bấm tại (667, 571)" in v6[1], "trường hợp «bấm tại toạ độ»: thấy chữ của hộp thoại → bấm đúng toạ độ đó, kiểm hộp thoại đã đóng", (v6, u6.taps))

        class GoneAt(Popup):                         # hộp thoại tự đóng trong lúc con trỏ đang đi tới toạ độ
            def tap_at(self, x, y, click=True, verify=None):
                self.cur = home
                return super().tap_at(x, y, click, verify)
        u7 = GoneAt([sign, home])
        v7 = stepexec.exec_step(u7, dict(atc, until=""), {})
        ok(u7.taps == [] and not [c for c in u7.sent if "click" in c], "hộp thoại đã đóng ngay trước cú bấm → KHÔNG bấm vào toạ độ đó (không bấm mù)", (v7, u7.taps, u7.sent))
        ok("home" in u7.sent, "…trước khi nhìn lại thì cất con trỏ về góc (con trỏ đứng cạnh nút đè lên chữ → đọc hụt, tưởng hộp thoại đã đóng)", u7.sent)
        ok(v7[0] is True, "…và bước XONG (hộp thoại tự đóng ngay ở lần bấm ĐẦU — đo thật: «To Title Screen» sau Data Transfer), không báo hỏng", v7)

        class Stuck(Popup):                          # con trỏ không tới được nút, hộp thoại VẪN còn
            tries = 0

            def tap_at(self, x, y, click=True, verify=None):
                self.tries += 1
                self.miss = stepexec.LOST + " sau 34 lần nhìn (con trỏ cuối=None, đã chụp ảnh nền 4 lần)"
                return False
        u7b = Stuck([sign])
        v7b = stepexec.exec_step(u7b, dict(atc, until="", timeout=0), {})
        ok(v7b[0] is False and u7b.taps == [], "con trỏ không tới nơi mà hộp thoại vẫn còn → vẫn báo hỏng như cũ", v7b)
        ok(u7b.tries == 2, "…sau khi đã đưa con trỏ lại thêm ĐÚNG MỘT lần (mất dấu trên nền chuyển động — chưa có cú bấm nào)", u7b.tries)

        class LostOnce(Stuck):                       # lần đầu mất dấu, lần đưa lại tới nơi
            def tap_at(self, x, y, click=True, verify=None):
                if self.tries == 0:
                    return Stuck.tap_at(self, x, y, click, verify)
                self.tries += 1
                return Popup.tap_at(self, x, y, click, verify)
        u7c = LostOnce([home])
        r7c = stepexec._tap(u7c, 337, 110)
        ok(u7c.tries == 2 and u7c.taps == [(337, 110)] and "home" in u7c.sent, "mất dấu lần đầu → cất con trỏ, đưa lại lần nữa → bấm được", (r7c, u7c.tries, u7c.sent))
        u7d = Stuck([home]); u7d.buying = True
        r7d = stepexec._tap(u7d, 337, 110)
        ok(r7d[0] is False and u7d.tries == 1, "đang MUA → mất dấu thì KHÔNG đưa lại (giữ cách cũ)", (r7d, u7d.tries))

        class Both(Stuck):                           # ngoài màn hình 3 lần (đang xoay), rồi mất dấu: vẫn được đưa lại thêm một lần
            def tap_at(self, x, y, click=True, verify=None):
                self.tries += 1
                self.miss = (stepexec.OFFSCREEN if self.tries <= stepexec.OFFSCREEN_TRIES else stepexec.LOST + " sau 34 lần nhìn")
                return False
        real_wait = stepexec.OFFSCREEN_WAIT
        stepexec.OFFSCREEN_WAIT = 0.01
        try:
            u7e = Both([home]); r7e = stepexec._tap(u7e, 337, 110)
        finally:
            stepexec.OFFSCREEN_WAIT = real_wait
        ok(r7e[0] is False and u7e.tries == stepexec.OFFSCREEN_TRIES + 2, "ngoài màn hình %d lần rồi mất dấu → vẫn đưa lại đúng một lần, rồi dừng (không lặp mãi)" % stepexec.OFFSCREEN_TRIES, u7e.tries)
        u7f = Stuck([home]); stop = [False]

        def stop_now():
            return stop[0]
        orig = u7f.tap_at

        def tap_then_stop(x, y, click=True, verify=None):
            stop[0] = True                           # người dùng bấm «Dừng» trong lúc con trỏ đang đi
            return orig(x, y, click, verify)
        u7f.tap_at = tap_then_stop
        try:
            stepexec._tap(u7f, 337, 110, abort=stop_now); stopped = False
        except stepexec.Aborted:
            stopped = True
        ok(stopped and u7f.tries == 1, "bấm «Dừng» trong lúc đưa con trỏ → dừng, không đưa lại", (stopped, u7f.tries))

        class Turning(Popup):                        # màn hình đang xoay dở: 2 lần đầu điểm bấm «ngoài màn hình», rồi xoay xong
            tries = 0

            def tap_at(self, x, y, click=True, verify=None):
                self.tries += 1
                if self.tries <= 2:
                    self.miss = stepexec.OFFSCREEN
                    return False
                return super().tap_at(x, y, click, verify)
        real_wait = stepexec.OFFSCREEN_WAIT
        stepexec.OFFSCREEN_WAIT = 0.01
        try:
            u9 = Turning([home])
            r9 = stepexec._tap(u9, 1257, 682)
            ok(u9.tries == 3 and u9.taps == [(1257, 682)], "điểm bấm «ngoài màn hình» (màn hình đang xoay dở sau khi mở game) → chờ rồi thử lại, bấm được", (r9, u9.tries))
            u10 = Turning([home]); u10.tries = -10
            r10 = stepexec._tap(u10, 1257, 682)
            ok(r10[0] is False and u10.tries == -10 + stepexec.OFFSCREEN_TRIES + 1 and "ngoài màn hình" in r10[1],
               "…mãi «ngoài màn hình» → thử tối đa %d lần rồi báo hỏng (không chờ mãi)" % (stepexec.OFFSCREEN_TRIES + 1), (r10, u10.tries))
            u11 = Turning([home]); u11.buying = True
            r11 = stepexec._tap(u11, 1257, 682)
            ok(r11[0] is False and u11.tries == 1, "đang MUA → không thử lại", (r11, u11.tries))
        finally:
            stepexec.OFFSCREEN_WAIT = real_wait
        u8 = Popup([home])
        v8 = stepexec.exec_step(u8, dict(atc, timeout=0, until=""), {})
        ok(v8[0] is True and u8.taps == [], "không thấy chữ của hộp thoại → không bấm toạ độ", v8)
        for bad in ([667], ["x", 1], [-1, 5], "667,571"):
            try:
                stepexec.exec_step(Popup([sign]), dict(atc, cases=[{"text": "Sign Players", "at": bad}]), {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "toạ độ sai dạng (%r) → báo lỗi cấu hình" % (bad,))
        ok(stepexec.describe(atc) == "Nếu thấy chữ «Sign Players» thì bấm tại (667, 571) (xong khi thấy «Shop»)", "mô tả trường hợp «bấm tại»", stepexec.describe(atc))
        stepexec.UNTIL_STABLE = real_stable
        # đã bấm xong, hộp thoại đóng, nhưng CHỮ của nó vẫn còn ở chỗ khác (đo thật: «konami.net» trên thanh địa chỉ của trang vừa mở)
        knet = (["\"eFootball\" muốn sử dụng", "\"konami.net\" để đăng nhập", "Hủy", "Tiếp tục"], {"Tiếp tục": (802, 500), "Hủy": (533, 501)})
        page = (["Hủy", "my.konami.net", "KONAMI ID", "Login"], {"Hủy": (71, 47), "Login": (669, 529)})
        k1g = Popup([knet, page])
        j1g = stepexec.exec_step(k1g, {"type": "tap_if", "text": "konami.net", "tap": "Tiếp tục", "timeout": 10}, {})
        ok(j1g[0] is True and k1g.taps == [(802, 500)], "đã bấm rồi, nút biến mất, chữ còn ở chỗ khác (thanh địa chỉ) → hộp thoại ĐÃ ĐÓNG, bước xong (không báo «bị chắn»)", (j1g, k1g.taps))
        k1h = Popup([page])
        j1h = stepexec.exec_step(k1h, {"type": "tap_if", "text": "konami.net", "tap": "Tiếp tục", "timeout": 0}, {})
        ok(j1h[0] is False and "không thấy chữ «Tiếp tục» để bấm" in j1h[1] and k1h.taps == [],
           "…còn CHƯA bấm lần nào mà thấy chữ không có nút → vẫn là «bị chắn» như trước (không bấm bừa)", j1h)
        real_reappear = stepexec.IF_REAPPEAR_WAIT
        stepexec.IF_REAPPEAR_WAIT = 0.2
        try:
            knetP = (knet[0], dict(knet[1], **{"\"konami.net\" để đăng nhập": (640, 300)}))
            pageP = (page[0], dict(page[1], **{"my.konami.net": (300, 20)}))
            k1i = Popup([knetP, pageP])
            j1i = stepexec.exec_step(k1i, {"type": "tap_if", "text": "konami.net", "tap": "Tiếp tục", "timeout": 10}, {})
            ok(j1i[0] is True and k1i.taps == [(802, 500)], "đo được chỗ chữ: lúc bấm ở giữa màn hình, sau đó ở thanh địa chỉ (CHỖ KHÁC) → hộp thoại đã đóng", (j1i, k1i.taps))
            nobtn = (gc[0], {"Game Center": (668, 308)})            # hộp thoại HIỆN LẠI (chữ ở đúng chỗ cũ) mà nút «Hủy» chưa thấy
            k1j = Popup([gc, nobtn])
            j1j = stepexec.exec_step(k1j, {"type": "tap_if", "text": "Game Center", "tap": "Hủy", "timeout": 0}, {})
            ok(j1j[0] is False and "không thấy chữ «Hủy» để bấm" in j1j[1] and k1j.taps == [(73, 33)],
               "đã bấm, hộp thoại hiện lại ĐÚNG CHỖ cũ mà không có nút (chờ thêm vẫn không có) → «bị chắn», KHÔNG báo ✓", (j1j, k1j.taps))
            k1k = Popup([gc, nobtn, gc, gc, title])
            j1k = stepexec.exec_step(k1k, {"type": "tap_if", "text": "Game Center", "tap": "Hủy", "timeout": 0}, {})
            ok(j1k[0] is True and k1k.taps == [(73, 33), (73, 33)], "…nút hiện muộn trong lúc chờ thêm → bấm lại, hộp thoại đóng → xong", (j1k, k1k.taps))
            k1l = Popup([gc, title, nobtn])
            j1l = stepexec.exec_step(k1l, {"type": "tap_if", "text": "Game Center", "tap": "Hủy", "timeout": 0, "until": "FOOTBALL"}, {})
            gcU = (gc[0], {"Hủy": (73, 33)})                        # không đo được chỗ chữ → «đã mất rồi hiện lại» = hiện lại
            k1m = Popup([gcU, title, (gc[0], {}), (gc[0], {})])
            j1m = stepexec.exec_step(k1m, {"type": "tap_if", "timeout": 1, "cases": [{"text": "Game Center", "tap": "Hủy"}, {"text": "Login Bonus", "tap": "Continue"}]}, {})
            ok(j1m[0] is False and "không thấy chữ «Hủy» để bấm" in j1m[1], "không đo được chỗ chữ: chữ đã MẤT rồi HIỆN LẠI không có nút → «bị chắn»", (j1m, k1m.taps))
            ok(j1l[0] is True, "hộp thoại đã đóng (màn hình sạch) thì bước xong như trước", j1l)
            k1n = Popup([knet, ([], {}), page, page])               # đóng hộp → trang trắng → trang mới có «konami.net» trên thanh địa chỉ, không đo được chỗ
            j1n = stepexec.exec_step(k1n, {"type": "tap_if", "text": "konami.net", "tap": "Tiếp tục", "timeout": 10}, {})
            ok(j1n[0] is True and k1n.taps == [(802, 500)], "đã thấy hộp đóng, lần nhìn thêm chỉ thấy CHỮ (thanh địa chỉ) không có nút → vẫn là đã đóng, không báo «bị chắn»", (j1n, k1n.taps))
        finally:
            stepexec.IF_REAPPEAR_WAIT = real_reappear
        k1d = Popup([sp, sp, title])
        j1d = stepexec.exec_step(k1d, {"type": "tap_if", "text": "lưu mật khẩu này", "key": "esc", "timeout": 0}, {})
        ok(j1d[0] is True and k1d.sent == ["home", "key esc"],"trường hợp «nhấn phím» mà hộp thoại đóng chậm → chỉ nhấn phím MỘT lần (phím esc thứ hai sẽ rơi vào màn hình bên dưới)", (j1d, k1d.sent))
        k2 = Popup([gc])
        j2 = stepexec.exec_step(k2, ti, {})
        ok(j2[0] is False and j2[2] is True and len(k2.taps) == stepexec.IF_REPEAT and "đã bấm «Hủy» %d lần mà vẫn còn thấy «Game Center»" % stepexec.IF_REPEAT in j2[1],
           "bước MỘT trường hợp: bấm %d lần mà hộp thoại vẫn còn → HỎNG (trước đây báo ✓ ngay sau lần bấm đầu)" % stepexec.IF_REPEAT, (j2, k2.taps))
        ke = {"type": "tap_if", "text": "lưu mật khẩu này", "key": "esc", "timeout": 0}
        k3 = Popup([sp, title])
        j3 = stepexec.exec_step(k3, ke, {})
        ok(j3 == (True, "thấy «lưu mật khẩu này» → đã nhấn phím esc", True) and k3.sent == ["home", "key esc"] and k3.taps == [], "trường hợp «nhấn phím»: thấy chữ → nhấn đúng phím đó (không bấm vào đâu), kiểm lại đã đóng", (j3, k3.sent))
        k4 = Popup([title])
        j4 = stepexec.exec_step(k4, ke, {})
        ok(j4 == (True, "không thấy «lưu mật khẩu này» — bỏ qua", False) and k4.sent == ["home"],"…không thấy hộp thoại → KHÔNG nhấn phím nào (phím esc lúc không có hộp thoại có thể đóng nhầm thứ khác)", (j4, k4.sent))
        k5 = Popup([sp])
        j5 = stepexec.exec_step(k5, ke, {})
        ok(j5[0] is False and k5.sent == ["home"] + ["key esc"] * stepexec.IF_REPEAT and "đã nhấn phím esc %d lần mà vẫn còn thấy" % stepexec.IF_REPEAT in j5[1], "…nhấn đủ số lần mà hộp thoại vẫn còn → hỏng", (j5, k5.sent))
        mixed = {"type": "tap_if", "timeout": 0, "cases": [{"text": "lưu mật khẩu này", "key": "esc"}, {"text": "Game Center", "tap": "Hủy"}]}
        k6 = Popup([sp, gc, title])
        j6 = stepexec.exec_step(k6, mixed, {})
        ok(j6[0] is True and k6.sent == ["home", "key esc", "click", "home"] and k6.taps == [(73, 33)] and "nhấn phím esc (thấy «lưu mật khẩu này»)" in j6[1] and "bấm «Hủy» (thấy «Game Center»)" in j6[1],
           "một bước lẫn cả hai kiểu: hộp thoại nào nhấn phím thì nhấn phím, hộp thoại nào bấm chữ thì bấm chữ", (j6, k6.sent, k6.taps))
        for badk in ("f13", "ctrl a", "esc\nclick"):
            try:
                stepexec.exec_step(Popup([sp]), dict(ke, key=badk), {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "phím lạ ở trường hợp «nhấn phím» (%r) → báo lỗi cấu hình, không gửi gì xuống board" % badk)
        ok(stepexec.describe(ke) == "Nếu thấy chữ «lưu mật khẩu này» thì nhấn phím esc" and stepexec.describe(mixed) == "Nếu thấy chữ «lưu mật khẩu này» thì nhấn phím esc; Nếu thấy chữ «Game Center» thì bấm «Hủy»",
           "mô tả bước có trường hợp «nhấn phím»", stepexec.describe(mixed))
        # một bước xử lý tối đa IF_MAX_TAPS hộp thoại: quá số đó thì dừng với đúng lý do (không phải «bấm rồi vẫn còn»)
        chain = [([("Hop thoai %d" % i), "Dong %d" % i], {"Dong %d" % i: (100 + i, 200)}) for i in range(stepexec.IF_MAX_TAPS + 1)]
        many = {"type": "tap_if", "timeout": 0, "cases": [{"text": "Hop thoai %d" % i, "tap": "Dong %d" % i} for i in range(stepexec.IF_MAX_TAPS + 1)]}
        k7 = Popup(chain + [title])
        j7 = stepexec.exec_step(k7, many, {})
        ok(j7[0] is False and len(k7.taps) == stepexec.IF_MAX_TAPS and "đã xử lý %d hộp thoại liên tiếp" % stepexec.IF_MAX_TAPS in j7[1] and "Hop thoai %d" % stepexec.IF_MAX_TAPS in j7[1],
           "hộp thoại hiện nối nhau quá %d cái trong một bước → dừng, nói đúng lý do" % stepexec.IF_MAX_TAPS, (j7, len(k7.taps)))

        print("\n== 30b. «Gõ chữ» từng ký tự; «Mở app» tắt hẳn rồi mở mới ==")
        t1, t2, t3 = Popup([title]), Popup([title]), Popup([title])
        g1_ = stepexec.exec_step(t1, {"type": "type", "text": "{{otp}}", "gap": 0.4}, {"otp": "135790"})
        g2_ = stepexec.exec_step(t2, {"type": "type", "text": "{{otp}}"}, {"otp": "135790"})
        g3_ = stepexec.exec_step(t3, {"type": "type", "text": "a b", "gap": 5}, {})
        ok(g1_ == (True, "", True) and t1.sent == ["type 1", "type 3", "type 5", "type 7", "type 9", "type 0"] and t2.sent == ["type 135790"] and t3.sent == ["type a", "key space", "type b"],
           "có ghi quãng nghỉ → gõ TỪNG ký tự (ô mã mỗi số một ô không bị rơi phím); không ghi → gõ liền một mạch như trước; dấu cách đi bằng phím space", (t1.sent, t2.sent, t3.sent))
        for badg in ("nhanh", [1]):
            try:
                stepexec.exec_step(Popup([title]), {"type": "type", "text": "x", "gap": badg}, {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "quãng nghỉ giữa các ký tự không phải số (%r) → báo lỗi cấu hình" % (badg,))

        class Stop(Popup):                           # board ngừng trả lời giữa chừng lúc đang gõ từng ký tự
            def send(self, cmd, wait=0.5):
                self.sent.append(cmd)
                return "OK" if len(self.sent) < 3 else ""
        t4 = Stop([title])
        g4_ = stepexec.exec_step(t4, {"type": "type", "text": "123456", "gap": 0.4}, {})
        ok(g4_[0] is False and g4_[2] is True and len(t4.sent) == 3, "đang gõ từng ký tự mà board không trả lời → DỪNG ngay (không gõ tiếp các ký tự sau), báo là đã có gõ dở", (g4_, t4.sent))
        c1, c2, c3 = Popup([title]), Popup([title]), Popup([title])
        h1 = stepexec.exec_step(c1, {"type": "type", "text": "{{username}}", "clear": True}, {"username": "a@example.com"})
        h2 = stepexec.exec_step(c2, {"type": "type", "text": "12", "gap": 0.4, "clear": "1"}, {})
        h3 = stepexec.exec_step(c3, {"type": "type", "text": "ab", "clear": False}, {})
        ok(h1 == (True, "", True) and c1.sent == ["combo cmd a", "key back", "type a@example.com"] and c2.sent == ["combo cmd a", "key back", "type 1", "type 2"]
           and c3.sent == ["type ab"],
           "«Gõ chữ» có `clear` → chọn hết + xoá chữ cũ trong ô RỒI mới gõ (ô email nhớ tài khoản cũ); không bật → gõ thẳng như trước", (c1.sent, c2.sent, c3.sent))
        keep_back, stepexec.BOARD_BACK = stepexec.BOARD_BACK, 0.2      # (đồng hồ thật: khỏi chờ đủ 25 giây)

        class StopEarly(Popup):                      # board ngừng trả lời ngay ở phím Xoá (lệnh thứ 2)
            def send(self, cmd, wait=0.5):
                self.sent.append(cmd)
                return "OK" if len(self.sent) < 2 else ""
        t5 = StopEarly([title])
        h5 = stepexec.exec_step(t5, {"type": "type", "text": "abc", "clear": True}, {})
        stepexec.BOARD_BACK = keep_back
        ok(h5[0] is False and h5[2] is True and t5.sent[:2] == ["combo cmd a", "key back"] and set(t5.sent[2:]) == {"status"} and "không trả lời cả lệnh `status`" in h5[1],
           "board ngừng trả lời lúc đang xoá ô → KHÔNG gõ chữ vào ô chưa xoá xong; chỉ hỏi `status` chờ board trở lại, vẫn im → dừng", (h5, t5.sent))

        class DropOnce(Popup):                       # board làm xong nhưng MẤT câu trả lời của lệnh gõ đúng một lần (đo thật: 1/25 vòng)
            def __init__(self, shots):
                super().__init__(shots); self.dropped = False

            def send(self, cmd, wait=0.5):
                self.sent.append(cmd)
                if cmd.startswith("type ") and not self.dropped:
                    self.dropped = True
                    return ""
                return "OK ble=connected" if cmd == "status" else "OK"
        t8, t9 = DropOnce([title]), DropOnce([title])
        h8 = stepexec.exec_step(t8, {"type": "type", "text": "{{username}}", "clear": True}, {"username": "a@example.com"})
        h9 = stepexec.exec_step(t9, {"type": "type", "text": "{{username}}"}, {"username": "a@example.com"})
        lap = ["combo cmd a", "key back", "type a@example.com"]
        ok(h8 == (True, "", True) and t8.sent == lap + ["status"] + lap
           and h9[0] is False and t9.sent == ["type a@example.com"],
           "mất câu trả lời của lệnh gõ: ô có xoá trước → làm lại «xoá + gõ» (an toàn, không gõ đôi) rồi đạt; ô không xoá → không gõ lại, dừng như trước",
           (h8, t8.sent, h9, t9.sent))
        c6, c7 = Popup([title]), Popup([title])
        h6 = stepexec.exec_step(c6, {"type": "type", "text": "{{username}}", "clear": True}, {"username": ""})
        h7 = stepexec.exec_step(c7, {"type": "type", "text": "ab", "clear": "false"}, {})
        ok(h6 == (True, "", True) and c6.sent == ["combo cmd a", "key back"] and c7.sent == ["type ab"]
           and stepexec.describe({"type": "type", "text": "{{username}}", "clear": True}, {}).startswith("Xoá ô rồi gõ"),
           "xoá ô + giá trị rỗng → ô vẫn được xoá (không để sót tài khoản cũ); clear: \"false\" là tắt; nhật ký ghi rõ «Xoá ô rồi gõ»", (h6, c6.sent, c7.sent))

        import iosapp

        class Usb(Popup):
            def __init__(self, shots, fail=None):
                super().__init__(shots); self.opened, self.fail = [], fail

            def relaunch(self, name):
                if self.fail:
                    raise self.fail if isinstance(self.fail, Exception) else RuntimeError(self.fail)
                self.opened.append(name); return "jp.vi.du"
        fr = {"type": "launch", "app": "efootball", "fresh": True}
        u1, u2, u3 = Usb([title]), Usb([title], fail=iosapp.AppNotFound("máy không có app nào tên «efootball»")), Usb([title])
        f1_ = stepexec.exec_step(u1, fr, {})
        f2_ = stepexec.exec_step(u2, fr, {})
        f3_ = stepexec.exec_step(u3, {"type": "launch", "app": "efootball"}, {})
        ok(f1_ == (True, "đã tắt hẳn rồi mở mới", True) and u1.opened == ["efootball"] and u1.sent == ["combo gui h"],
           "«tắt hẳn rồi mở mới»: VỀ MÀN HÌNH CHÍNH trước (app nhả bàn phím — tắt app đang giữ bàn phím thì chữ gõ sau đó mất hết) rồi đi qua USB, KHÔNG gõ chữ",
           (f1_, u1.opened, u1.sent))
        ok(f2_[0] is False and f2_[2] is False and "không tắt hẳn / mở mới được app «efootball»: máy không có app nào tên" in f2_[1] and u2.sent == ["combo gui h"],
           "…không làm được → bước HỎNG kèm lý do, KHÔNG lặng lẽ quay về cách mở cũ (app sẽ ở màn hình dở dang)", f2_)
        ok(f3_[0] is True and u3.opened == [] and any(c.startswith("type efootball") for c in u3.sent) and "combo gui space" in u3.sent, "không chọn «mở mới» → vẫn mở bằng ô tìm kiếm như trước", u3.sent)
        u5, u6, u7 = Usb([title], fail="hết giờ"), Usb([title]), Usb([title])
        f5_ = stepexec.exec_step(u5, fr, {})
        f6_ = stepexec.exec_step(u6, {"type": "launch", "app": "Cài đặt", "fresh": True}, {})
        f7_ = stepexec.exec_step(u7, {"type": "launch", "app": "efootball", "fresh": "false"}, {})
        ok(f5_[0] is False and f5_[2] is True and "hết giờ" in f5_[1], "mở mới hỏng GIỮA CHỪNG (hết giờ, rút cáp…) → app có thể đã bị tắt → báo là «đã đụng vào máy»; chỉ «không chọn được app» mới chắc chắn chưa đụng", f5_)
        ok(f6_[0] is True and u6.opened == ["Cài đặt"] and u6.sent == ["combo gui h"], "mở mới không gõ tên app nên tên app CÓ DẤU vẫn dùng được", (f6_, u6.opened))
        ok(f7_[0] is True and u7.opened == [] and "combo gui space" in u7.sent, "cờ «mở mới» ghi sai kiểu (chuỗi \"false\") không bị hiểu thành bật", u7.sent)
        ok(stepexec.describe(fr) == "Mở app efootball (tắt hẳn rồi mở mới)" and [x["type"] for x in jobflow.open_prefix([fr, ti, {"type": "tap_text", "text": "x"}])] == ["launch", "tap_if"],
           "mô tả nói rõ kiểu mở; bước mở mới vẫn thuộc «đoạn mở game»")
        u4, t5 = Usb([title]), Popup([title])
        ok16, msg16 = engine.run_step(u4, fr)
        ok17, msg17 = engine.run_step(t5, {"type": "type", "text": "12", "gap": 0.3})
        ok(ok16 is True and u4.opened == ["efootball"] and "tắt hẳn rồi mở mới" in msg16 and ok17 is True and t5.sent == ["type 1", "type 2"], "kịch bản thường / «thử một bước» dùng chung cách làm cho hai kiểu mới", (msg16, msg17))

        import iosapp
        apps = {"jp.konami.pesactionmobile": {"CFBundleDisplayName": "eFootball™", "CFBundleName": "PESmobile"},
                "com.apple.Preferences": {"CFBundleDisplayName": "Cài đặt", "CFBundleName": "Settings"},
                "com.vidu.hub": {"CFBundleDisplayName": "eFootball Hub"}, "com.vidu.fm": {"CFBundleName": "Football Manager"}, "com.vidu.rong": None,
                # app ẨN của hệ thống trùng tên với app thường (đo trên iPhone 8: ba app cùng tên «Cài đặt», hai cái ẩn)
                "com.apple.MBHelperApp": {"CFBundleDisplayName": "Cài đặt", "SBAppTags": ["hidden"]}, "com.apple.CarPlaySettings": {"CFBundleDisplayName": "Cài đặt", "SBAppTags": ["hidden"]}}

        def pick(name):
            try:
                return iosapp.pick_bundle(apps, name)
            except LookupError as e:
                return "LỖI: %s" % e
        ok(pick("efootball") == "jp.konami.pesactionmobile" and pick("eFootball™") == "jp.konami.pesactionmobile" and pick("PESmobile") == "jp.konami.pesactionmobile"
           and pick("jp.konami.pesactionmobile") == "jp.konami.pesactionmobile",
           "mở mới theo tên: tên hiển thị ĐÚNG BẰNG tên gõ thắng app chỉ «có chứa» («eFootball™» chứ không phải «eFootball Hub»); nhận cả tên gói và bundle id")
        ok(pick("Settings") == "com.apple.Preferences" and pick("cai dat") == "com.apple.Preferences" and pick("hub") == "com.vidu.hub", "không phân biệt dấu / hoa thường / khoảng trắng; một app duy nhất «có chứa» thì nhận")
        ok(pick("football").startswith("LỖI: có 3 app cùng khớp") and "eFootball Hub" in pick("football") and pick("khong co app nay").startswith("LỖI: máy không có app nào tên")
           and pick("").startswith("LỖI: chưa ghi tên app") and pick("™").startswith("LỖI: chưa ghi tên app"),
           "nhiều app cùng khớp / không có app nào / tên rỗng → báo rõ, KHÔNG đoán (tắt nhầm app còn tệ hơn không tắt)", (pick("football"), pick("khong co app nay")))
        ok(pick("Cai dat") == "com.apple.Preferences" and pick("com.apple.CarPlaySettings") == "com.apple.CarPlaySettings" and pick("CarPlaySettings").startswith("LỖI: máy không có app nào"),
           "app ẨN của hệ thống trùng tên («Cài đặt» có ba cái) không làm tên bị «nhiều app cùng khớp»; app ẩn chỉ chọn được bằng đúng bundle id")
        ok(iosapp.norm("eFootball™ 2027") == "efootball2027" and iosapp.norm("Cài đặt") == "caidat" and iosapp.norm(None) == "", "chuẩn hoá tên app: bỏ dấu, ký hiệu, khoảng trắng")

        print("\n== 31. «Bấm / giữ vào chữ» chờ chữ hiện ra (màn hình game chuyển cảnh chậm) ==")
        HOLD_ON[0] = False                         # mỗi ảnh trong danh sách là MỘT lần chụp, kể cả lần nhìn lại chờ chữ đứng yên
        # đo thật trên eFootball: bấm biểu tượng menu ở màn tiêu đề → danh sách có «Data Transfer»; bấm nó → màn «Data Transfer» với hai dòng «Transfer data linked to …»
        menu = (["Legal and Privacy", "General Contact", "Data Transfer", "Graphics"], {"Data Transfer": (951, 378)})
        tt = {"type": "tap_text", "text": "Data Transfer"}
        w1 = Popup([title, title, menu])
        s1 = stepexec.exec_step(w1, tt, {})
        ok(s1 == (False, "không thấy chữ «Data Transfer» trên màn hình", False) and w1.n == 1 and w1.taps == [],
           "không ghi thời gian chờ → nhìn đúng MỘT lần như trước giờ (bước đã có không tự đổi hành vi)", (s1, w1.n))
        w2 = Popup([title, title, menu])
        s2 = stepexec.exec_step(w2, dict(tt, timeout=5), {})
        ok(s2[0] is True and s2[2] is True and w2.taps == [(951, 378)] and w2.sent == ["click"], "có ghi thời gian chờ: chữ hiện CHẬM (lần nhìn thứ 3) → vẫn thấy rồi bấm, đúng một lần", (s2, w2.taps, w2.n))
        sliding = (["Data Transfer"], {"Data Transfer": (951, 640)})          # danh sách đang trượt vào: chữ đã đọc được nhưng chưa nằm đúng chỗ
        w3 = Popup([title, sliding, menu])
        s3 = stepexec.exec_step(w3, dict(tt, timeout=5), {})
        ok(s3[0] is True and w3.taps == [(951, 378)], "thấy chữ ở lần nhìn LẠI (màn hình có thể còn đang trượt) → chờ đứng yên rồi lấy lại vị trí, bấm vào chỗ đã đứng yên", (s3, w3.taps))
        w4 = Popup([menu])
        s4 = stepexec.exec_step(w4, dict(tt, timeout=5), {})
        ok(s4[0] is True and w4.taps == [(951, 378)] and w4.n == 2,
           "chữ có sẵn ngay lần nhìn đầu → nhìn lại ĐÚNG MỘT lần (chữ đứng yên cùng chỗ — bf05e89) rồi bấm, không chờ thêm", (s4, w4.n))
        w5 = Popup([title])
        t0 = time.time()
        s5 = stepexec.exec_step(w5, dict(tt, timeout=0.3), {})
        ok(s5 == (False, "chờ 0.3s không thấy chữ «Data Transfer» trên màn hình", False) and w5.taps == [] and w5.sent == [] and w5.n > 1 and 0.25 <= time.time() - t0 < 3,
           "hết thời gian chờ vẫn không thấy → báo hỏng kèm số giây đã chờ, không bấm gì", (s5, w5.n))
        w6 = Popup([title, menu, title])               # chữ loé lên rồi mất (màn hình lướt qua) → không bấm vào chỗ đã mất
        s6 = stepexec.exec_step(w6, dict(tt, timeout=0.2), {})
        ok(s6[0] is False and w6.taps == [] and w6.sent == [], "chữ vừa thấy đã mất khi màn hình đứng yên → không bấm", (s6, w6.taps))
        for bad in ("abc", [5]):
            try:
                stepexec.exec_step(Popup([menu]), dict(tt, timeout=bad), {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "thời gian chờ chữ không phải số (%r) → báo lỗi cấu hình, không bấm" % (bad,))
        w7 = Popup([menu])
        stepexec.exec_step(w7, dict(tt, timeout=10 ** 6), {})
        ok(stepexec._text_wait({"timeout": 10 ** 6}, "x") == stepexec.TEXT_WAIT_MAX and stepexec._text_wait({}, "x") == 0 and stepexec._text_wait({"timeout": -4}, "x") == 0 and w7.taps == [(951, 378)],
           "thời gian chờ bị chặn trong khoảng 0 … %d giây" % stepexec.TEXT_WAIT_MAX)

        class Holder(Popup):
            def __init__(self, shots):
                super().__init__(shots); self.holds = []

            def hold_at(self, x, y, sec, verify=None):
                if verify is not None and not verify(self.cur):
                    return False
                self.holds.append((x, y, sec)); return True
        ht = {"type": "hold_text", "text": "Data Transfer", "seconds": 1.2}
        h1 = Holder([title, sliding, menu])
        g1 = stepexec.exec_step(h1, dict(ht, timeout=5), {})
        h2 = Holder([title, menu])
        g2 = stepexec.exec_step(h2, ht, {})
        ok(g1[0] is True and h1.holds == [(951, 378, 1.2)] and g2 == (False, "không thấy chữ «Data Transfer» trên màn hình", False) and h2.holds == [] and h2.n == 1,
           "«bấm giữ vào chữ» cũng vậy: có ghi thời gian chờ thì chờ chữ hiện ra (giữ ở chỗ đã đứng yên); không ghi thì nhìn một lần", (g1, h1.holds, g2))

        # kịch bản thường / «thử một bước»: cùng MỘT bộ chạy với lúc nhận đơn — có ghi thời gian chờ thì chờ, không ghi thì nhìn một lần
        e1 = Popup([title, menu])
        ok9, msg9 = engine.run_step(e1, dict(tt, timeout=5))
        e2 = Popup([title])
        ok10, msg10 = engine.run_step(e2, dict(tt, timeout=0.2))

        class Old(Popup):
            def tap_text(self, needle, verbose=False):
                self.old = needle; return True
        e3 = Old([menu])
        ok11, msg11 = engine.run_step(e3, tt)
        e3b = Old([title, menu])
        ok11b, msg11b = engine.run_step(e3b, tt)
        e4 = Holder([title, menu])
        ok12, msg12 = engine.run_step(e4, dict(ht, timeout=5))
        ok(ok9 is True and e1.taps == [(951, 378)] and msg9 == "Tap chữ «Data Transfer»" and ok10 is False and "chờ 0.2s không thấy chữ «Data Transfer»" in msg10 and e2.taps == []
           and ok11 is True and e3.taps == [(951, 378)] and msg11 == "Tap chữ «Data Transfer»" and not hasattr(e3, "old")
           and ok11b is False and e3b.taps == [] and e3b.n == 1 and "không thấy chữ «Data Transfer»" in msg11b and not hasattr(e3b, "old")
           and ok12 is True and e4.holds == [(951, 378, 1.2)],
           "bộ chạy kịch bản thường = bộ chạy lúc nhận đơn: có ghi thời gian chờ thì chờ rồi bấm / giữ (báo rõ đã chờ bao lâu); không ghi thì nhìn MỘT lần rồi bấm có kiểm lại — không còn đường riêng nav.tap_text",
           (ok9, msg9, ok10, msg10, ok11, msg11, ok11b, msg11b, ok12, msg12))

        print("\n== 32. «Bấm vào vùng ảnh» (nút không có chữ: tìm đúng HÌNH rồi bấm, thay cho toạ độ cố định) ==")
        import base64
        import cv2
        import eyes as eyes_mod
        MENU = (1257, 682)                             # chỗ nút menu ở màn tiêu đề eFootball (iPhone 8 xoay ngang, ảnh 1334×750)

        def scene(btn=MENU, extra=None, dim=1.0, gray=False, blur=0):
            rng = np.random.RandomState(7)             # nền nhiều mảng màu, giống nhau ở mọi lần dựng
            im = np.full((750, 1334, 3), (90, 40, 120), np.uint8)
            for _ in range(70):
                cv2.circle(im, (int(rng.randint(0, 1334)), int(rng.randint(0, 750))), int(rng.randint(15, 70)), tuple(int(v) for v in rng.randint(30, 255, 3)), -1)
            for at in (btn, extra):
                if at:                                 # nút tròn có ba gạch
                    cv2.circle(im, at, 34, (250, 250, 250), 4)
                    for k in (-12, 0, 12):
                        cv2.line(im, (at[0] - 14, at[1] + k), (at[0] + 16, at[1] + k), (250, 250, 250), 4)
            if blur:
                im = cv2.GaussianBlur(im, (blur, blur), 0)
            if dim != 1.0:
                im = cv2.convertScaleAbs(im, alpha=dim, beta=0)
            if gray:
                im = cv2.cvtColor(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
            return im

        def b64png(im):
            return base64.b64encode(cv2.imencode(".png", im)[1].tobytes()).decode()

        class Pic:                                     # máy giả cho bước tìm hình: ảnh chụp theo từng lần nhìn, tìm hình bằng CHÍNH hàm của app
            def __init__(self, shots):
                self.shots, self.n, self.taps, self.cur, self.sent = list(shots), 0, [], None, []
                self.e, self.h = self, self

            def screenshot(self):
                self.cur = self.shots[min(self.n, len(self.shots) - 1)]; self.n += 1
                return self.cur

            def find_image(self, tmpl, img=None, min_score=0.9, near=None):
                return eyes_mod.locate_image(self.cur if img is None else img, tmpl, min_score, near)

            def tap_at(self, x, y, click=True, verify=None):
                if verify is not None and not verify(self.cur):
                    return False
                self.taps.append((x, y))
                return True

            def send(self, cmd, wait=0.5):
                self.sent.append(cmd)
                return "OK"
        title_scr = scene()
        crop = title_scr[MENU[1] - 45:MENU[1] + 45, MENU[0] - 45:MENU[0] + 45]
        ti_ = {"type": "tap_image", "image": b64png(crop), "x": MENU[0] - 45, "y": MENU[1] - 45, "w": 90, "h": 90}
        p1 = Pic([title_scr])
        i1 = stepexec.exec_step(p1, ti_, {})
        ok(i1 == (True, "", True) and p1.taps == [MENU] and p1.sent == ["home", "click"] and p1.n == 1,
           "thấy đúng hình → bấm vào GIỮA hình, đúng một lần (trước khi tìm, con trỏ được cất về góc để không che hình)", (i1, p1.taps, p1.sent))
        p2 = Pic([scene(btn=(1000, 300))])
        i2 = stepexec.exec_step(p2, ti_, {})
        ok(i2[0] is True and p2.taps == [(1000, 300)], "nút nằm ở chỗ KHÁC với lúc cắt hình → vẫn tìm ra và bấm đúng chỗ mới (không bấm theo toạ độ cũ)", (i2, p2.taps))
        p3 = Pic([scene(btn=None)])
        i3 = stepexec.exec_step(p3, ti_, {})
        ok(i3[0] is False and i3[2] is False and p3.taps == [] and p3.sent == ["home"] and p3.n == 1 and i3[1].startswith("không thấy vùng ảnh cần bấm trên màn hình (chỗ giống nhất ") and "cần 90%" in i3[1],
           "màn hình KHÔNG có hình đó → không bấm gì, báo rõ chỗ giống nhất được bao nhiêu %", i3)
        p4 = Pic([scene(btn=None), scene(btn=None), title_scr])
        i4 = stepexec.exec_step(p4, dict(ti_, timeout=5), {})
        ok(i4[0] is True and p4.taps == [MENU] and p4.n == 4, "hình hiện CHẬM (game đang tải) + có ghi thời gian chờ → nhìn lại tới khi thấy, chờ đứng yên rồi bấm", (i4, p4.n))
        p5 = Pic([scene(btn=None)])
        i5 = stepexec.exec_step(p5, dict(ti_, timeout=0.3), {})
        ok(i5[0] is False and i5[1].startswith("chờ 0.3s không thấy vùng ảnh") and p5.taps == [] and p5.n > 1, "hết thời gian chờ vẫn không có → hỏng, kèm số giây đã chờ", i5)
        for label, shot in (("màn hình bị PHỦ MỜ (hộp thoại che lên)", scene(dim=0.6)), ("hình cùng dạng nhưng MẤT MÀU (nút xám «chưa bấm được»)", scene(gray=True)),
                            ("màn hình khác cỡ, nhỏ hơn cả hình mẫu", title_scr[:60, :60])):
            pz = Pic([shot])
            iz = stepexec.exec_step(pz, ti_, {})
            ok(iz[0] is False and pz.taps == [] and "click" not in pz.sent, "%s → không coi là «giống», không bấm" % label, iz)
        two = title_scr.copy()                         # HAI chỗ giống hệt nhau: chép nguyên vùng nút sang một chỗ khác
        two[200 - 45:200 + 45, 300 - 45:300 + 45] = crop
        p6 = Pic([two]); stepexec.exec_step(p6, ti_, {})
        p7 = Pic([two]); stepexec.exec_step(p7, dict(ti_, x=300 - 45, y=200 - 45), {})
        ok(p6.taps == [MENU] and p7.taps == [(300, 200)], "hai chỗ giống hệt nhau → bấm chỗ GẦN nơi hình được cắt ra nhất", (p6.taps, p7.taps))
        soft = scene(blur=7)                           # hình hơi nhoè (nền sau nút đổi nhẹ)
        s_soft = eyes_mod.locate_image(soft, crop, 0.5)[1]
        p8, p9, p10 = Pic([soft]), Pic([soft]), Pic([soft])
        i8 = stepexec.exec_step(p8, dict(ti_, min=0.99), {})
        i9 = stepexec.exec_step(p9, dict(ti_, min=round(s_soft - 0.03, 3)), {})
        i10 = stepexec.exec_step(p10, dict(ti_, min=int(round((s_soft - 0.03) * 100))), {})
        ok(0.6 < s_soft < 0.97 and i8[0] is False and p8.taps == [] and i9[0] is True and p9.taps == [MENU] and i10[0] is True,
           "«độ giống tối thiểu»: đòi 99%% thì hình hơi nhoè (%.0f%%) không đạt; hạ ngưỡng thì bấm; ghi theo phần trăm (vd 90) cũng nhận" % (s_soft * 100), (s_soft, i8, i9, i10))

        class Gone(Pic):                               # hình biến mất trong lúc con trỏ đang đi tới
            def tap_at(self, x, y, click=True, verify=None):
                self.cur = scene(btn=None)
                return super().tap_at(x, y, click, verify)
        p11 = Gone([title_scr])
        i11 = stepexec.exec_step(p11, ti_, {})
        ok(i11[0] is False and p11.taps == [] and "click" not in p11.sent, "hình biến mất trước khi con trỏ tới nơi → KHÔNG bấm vào chỗ cũ", i11)
        # NHIỀU chỗ giống hệt nhau (dãy nút mua không chữ): phải xét HẾT rồi mới chọn chỗ gần nơi cắt hình — trước đây chỉ xét 4 chỗ đầu
        row = title_scr.copy()
        spots = [(120 + 160 * i, 150) for i in range(7)]
        for cx, cy in spots:
            row[cy - 45:cy + 45, cx - 45:cx + 45] = crop
        hit_ = []
        for cx, cy in spots:
            pr = Pic([row]); stepexec.exec_step(pr, dict(ti_, x=cx - 45, y=cy - 45), {})
            hit_.append(pr.taps)
        ok(hit_ == [[s_] for s_ in spots], "7 nút giống hệt nhau xếp hàng (+ nút gốc): khoanh nút nào thì bấm ĐÚNG nút đó, kể cả nút thứ 5, 6, 7", hit_)
        hit2_ = []
        for cx, cy in spots:                           # nút đã xê dịch chút ít so với lúc cắt (chỗ cắt không còn trùng khít bản sao nào)
            pr = Pic([row]); stepexec.exec_step(pr, dict(ti_, x=cx - 45 + 30, y=cy - 45 + 20), {})
            hit2_.append(pr.taps)
        ok(hit2_ == [[s_] for s_ in spots], "…nút xê dịch chút ít so với lúc cắt → vẫn chọn đúng bản sao GẦN nhất trong cả 8 chỗ giống nhau", hit2_)
        # ảnh mẫu TRÙM nhiều chu kỳ của một nội dung lặp (khoanh trùm 2,4 hàng giống hệt nhau): hình còn đúng chỗ cũ thì phải ra đúng chỗ đó
        stripes = np.full((750, 1334, 3), (60, 60, 60), np.uint8)
        for r_ in range(10):
            y_ = 100 + 50 * r_
            cv2.rectangle(stripes, (200, y_ + 6), (900, y_ + 40), (200, 120, 40), -1)
            cv2.circle(stripes, (260, y_ + 23), 12, (250, 250, 250), -1)
            cv2.putText(stripes, "Mua", (300, y_ + 32), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        wrong = []
        for r_ in (1, 3, 6):
            y_ = 100 + 50 * r_
            tm = stripes[y_:y_ + 120, 220:420].copy()
            got = eyes_mod.locate_image(stripes, tm, 0.9, (320, y_ + 60))[0]
            if got != (320, y_ + 60):
                wrong.append((r_, got))
        ok(wrong == [], "ảnh mẫu trùm 2,4 hàng giống hệt nhau: hình còn nằm ĐÚNG chỗ được cắt → trả đúng chỗ đó (trước đây lệch một hàng ở 2/3 vị trí)", wrong)
        small = crop[30:60, 30:60]
        wall = np.full((750, 1334, 3), (90, 40, 120), np.uint8)
        for gy in range(8):
            for gx in range(9):
                wall[40 + gy * 80:70 + gy * 80, 40 + gx * 120:70 + gx * 120] = small
        pw_, pw2_ = Pic([wall]), Pic([wall])
        iw_ = stepexec.exec_step(pw_, {"type": "tap_image", "image": b64png(small), "x": 445, "y": 395, "w": 30, "h": 30}, {})      # chỗ cắt nằm GIỮA các bản sao
        iw2_ = stepexec.exec_step(pw2_, {"type": "tap_image", "image": b64png(small), "x": 400, "y": 360, "w": 30, "h": 30}, {})    # chỗ cắt vẫn còn đúng hình đó
        ok(iw_[0] is False and pw_.taps == [] and "quá nhiều chỗ giống hệt" in iw_[1] and eyes_mod.locate_image(wall, small, 0.9, (460, 410)) == (None, eyes_mod.IMAGE_TOO_MANY)
           and eyes_mod.locate_image(wall, small, 0.9)[0] is None,
           "hình lặp lại quá nhiều chỗ (72 chỗ, quá %d) mà chỗ cắt không còn hình đó → không phân xử được → KHÔNG bấm, báo đúng lý do" % eyes_mod.IMAGE_PEAKS_MAX, iw_)
        ok(iw2_[0] is True and pw2_.taps == [(415, 375)], "…còn nếu hình vẫn nằm ĐÚNG chỗ được cắt thì bấm chỗ đó (không cần phân xử)", (iw2_, pw2_.taps))
        flat = np.full((40, 40, 3), 77, np.uint8)
        red = np.zeros((40, 40, 3), np.uint8); red[:, :, 2] = 255
        bads = {"ảnh một màu ĐẬM (đỏ thuần)": dict(ti_, image=b64png(red)), "thiếu ảnh": {"type": "tap_image"}, "ảnh không phải base64": dict(ti_, image="không phải ảnh"), "base64 nhưng không phải ảnh": dict(ti_, image=base64.b64encode(b"abc").decode()),
                "ảnh một màu": dict(ti_, image=b64png(flat)), "ảnh quá nhỏ": dict(ti_, image=b64png(crop[:5, :5])), "ảnh quá lớn": dict(ti_, image=b64png(title_scr[:700, :700])),
                "độ giống không phải số": dict(ti_, min="cao"), "thời gian chờ không phải số": dict(ti_, timeout="lâu")}
        for why, bad in bads.items():
            pb = Pic([title_scr])
            try:
                stepexec.exec_step(pb, bad, {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised and pb.taps == [], "bước cấu hình sai (%s) → báo lỗi cấu hình, không bấm" % why)
        pic_, need_, near_ = stepexec.step_image(dict(ti_, image="data:image/png;base64," + ti_["image"], min=5))
        ok(pic_.shape == (90, 90, 3) and need_ == 0.5 and near_ == MENU and stepexec.step_image({"image": ti_["image"]})[1:] == (stepexec.IMAGE_MIN, None)
           and stepexec.step_image(dict(ti_, min=100))[1] == 0.99 and stepexec.step_image(dict(ti_, min=-3))[1] == stepexec.IMAGE_MIN
           and stepexec.step_image(dict(ti_, min=float("nan")))[1] == stepexec.IMAGE_MIN and stepexec.describe(dict(ti_, w="<b>", h=None)) == "Bấm vào vùng ảnh"
           and stepexec.describe(dict(ti_, w=float("inf"))) == "Bấm vào vùng ảnh" and stepexec.step_image(dict(ti_, x=float("inf")))[2] is None,
           "đọc bước: nhận cả ảnh có tiền tố «data:»; độ giống bị chặn trong 50…99%; không ghi chỗ cắt thì không ưu tiên chỗ nào")
        login2 = [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Konami"}, ti_, {"type": "type", "text": "{{username}}"}]
        ok("tap_image" in stepexec.INPUT_TYPES and [x["type"] for x in jobflow.open_prefix(login2)] == ["launch", "wait_text"] and stepexec.describe(ti_) == "Bấm vào vùng ảnh 90×90"
           and stepexec.describe({"type": "tap_image"}) == "Bấm vào vùng ảnh",
           "bước bấm vào vùng ảnh là bước CHẠM vào máy: đoạn mở game dừng trước nó; mô tả không chứa dữ liệu ảnh")
        p12, p13 = Pic([title_scr]), Pic([scene(btn=None)])
        ok14, msg14 = engine.run_step(p12, ti_)
        ok15, msg15 = engine.run_step(p13, ti_)
        ok(ok14 is True and p12.taps == [MENU] and msg14 == "Bấm vào vùng ảnh 90×90" and ok15 is False and p13.taps == [] and "không thấy vùng ảnh" in msg15 and "tap_image" in stepexec.STEP_TYPES,
           "kịch bản thường / «thử một bước» dùng chung cách làm", (msg14, msg15))
        ok(eyes_mod.locate_image(None, crop) == (None, 0.0) and eyes_mod.locate_image(title_scr, None) == (None, 0.0) and eyes_mod.locate_image(title_scr[:, :, 0], crop) == (None, 0.0)
           and eyes_mod.locate_image(np.dstack([title_scr, title_scr[:, :, :1]]), crop) == (None, 0.0) and eyes_mod.locate_image(title_scr.astype(np.float32), crop) == (None, 0.0),
           "thiếu ảnh / ảnh không đủ ba kênh màu / 4 kênh / không phải 8 bit → «không thấy», không ném lỗi")

        # Chữ + toạ độ đọc bằng Vision trên danh sách gói eFootball THẬT (iPhone 8 xoay ngang, 1334×750, tài khoản Apple vùng CHF), lật từ trái sang phải
        L = lambda *rows: [{"text": t, "x": x, "y": y, "w": w, "h": h} for t, x, y, w, h in rows]
        HEAD = [("Terms of Use", 434, 30, 188, 28), ("Product Details", 774, 30, 216, 28), ("Back", 123, 705, 78, 26), ("Details", 668, 705, 100, 26)]
        SHOP = [
            L(*HEAD, ("6 day(s) 0 hr(s)", 394, 116, 192, 28), ("500", 201, 407, 62, 26), ("1,500", 800, 411, 88, 34), ("Paid: 291", 180, 453, 112, 26),
              ("Paid: 937", 771, 454, 114, 30), ("Pa", 1316, 453, 32, 26), ("Free: 209", 182, 493, 116, 28), ("Free: 563", 769, 492, 114, 24),
              ("CHF 2.30", 191, 553, 134, 30), ("CHF 7.50", 780, 553, 136, 32), ("CH", 1316, 552, 32, 28), ("Remaining: 1", 201, 592, 154, 32)),
            L(*HEAD, ("4,500", 216, 412, 92, 36), ("Starter Set: Bambang Pamungkas", 881, 364, 350, 28), ("10", 776, 407, 40, 26), ("Paid: 2,666", 195, 456, 142, 32),
              ("Paid: 10", 762, 453, 96, 28), ("Free: 1,834", 192, 493, 136, 32), ("Free: 0", 754, 492, 84, 24), ("CHF 21.00", 200, 553, 152, 32),
              ("CHF 0.60", 782, 553, 140, 30), ("CH", 1316, 552, 32, 28)),
            L(*HEAD, ("Starter Set: Luis Suárez", 243, 363, 238, 22), ("Starter Set: Iker Casillas", 833, 365, 242, 22), ("50", 191, 406, 42, 28),
              ("100", 786, 407, 60, 26), ("Paid: 50", 175, 453, 102, 26), ("Paid: 100", 769, 453, 114, 26), ("Free: 0", 166, 492, 84, 24),
              ("Free: 0", 754, 492, 84, 24), ("CHF 0.60", 194, 553, 140, 32), ("CHF 1.80", 778, 553, 132, 30), ("CH", 1316, 568, 32, 28)),
            L(*HEAD, ("100", 198, 137, 60, 26), ("500", 789, 137, 62, 26), ("Paid: 97", 175, 183, 102, 28), ("Paid: 477", 771, 183, 114, 26),
              ("Free: 3", 165, 224, 82, 24), ("Free: 23", 762, 224, 96, 24), ("CHF 0.80", 194, 284, 140, 32), ("CHF 3.80", 780, 284, 136, 32),
              ("300", 201, 422, 62, 28), ("1,000", 802, 426, 92, 36), ("Paid: 291", 180, 468, 112, 30), ("Paid: 937", 770, 468, 116, 28),
              ("Free: 9", 166, 508, 84, 24), ("Free: 63", 761, 508, 98, 26), ("CHF 2.30", 191, 569, 134, 30), ("CHF 7.50", 780, 569, 136, 30)),
            L(*HEAD, ("2,000", 217, 142, 94, 36), ("5,000", 805, 141, 94, 36), ("CHF 15.00", 200, 284, 152, 32), ("CHF 34.00", 790, 284, 156, 32),
              ("3,000", 216, 426, 92, 36), ("10,000", 812, 427, 112, 38), ("CHF 21.00", 200, 569, 152, 32), ("CHF 63.00", 791, 569, 158, 30)),
            L(*HEAD, ("5,000", 217, 141, 94, 38), ("15,000", 812, 142, 108, 36), ("CHF 34.00", 202, 284, 156, 32), ("CHF 93.00", 791, 284, 158, 32),
              ("10,000", 224, 427, 112, 38), ("CHF 63.00", 203, 569, 158, 30)),
        ]

        print("\n== 33. «Bấm vào ô có chữ … và …» (danh sách gói: khớp số coin + giá trong CÙNG MỘT ô) ==")
        WH = (1334, 750)
        pc = lambda k, coin, price: stepexec.pick_card(SHOP[k], stepexec.alternatives(coin), stepexec.alternatives(price), WH)
        ok(pc(0, "500", "CHF 2.30") == (201, 407) and pc(3, "500", "CHF 3.80") == (789, 137) and pc(3, "500", "CHF 2.30") is None and pc(0, "500", "CHF 3.80") is None,
           "hai gói cùng 500 coin: chọn đúng gói theo GIÁ cùng ô (gói sale 2.30 ≠ gói thường 3.80); giá không nằm cùng ô thì không chọn")
        ok(pc(3, "300", "CHF 2.30") == (201, 422) and pc(0, "300", "CHF 2.30") is None,
           "cùng giá 2.30 có hai gói (sale 500 và thường 300): số coin quyết định; màn hình không có ô «300» thì không thấy")
        ok(pc(3, "100", "CHF 0.80") == (198, 137) and pc(2, "100", "CHF 1.80") == (786, 407) and pc(2, "100", "CHF 0.80") is None and pc(3, "100", "CHF 1.80") is None,
           "«100» không khớp vào «Paid: 100» / «1,000»; ô Starter 100 coin (1.80) ≠ ô thường 100 coin (0.80)")
        ok(pc(3, "300", "CHF 0.80") is None and pc(3, "100", "CHF 2.30") is None,
           "giá của ô HÀNG KHÁC (ngay trên / hàng dưới cùng cột) không được tính là cùng ô")
        ok(pc(0, "1,500|1500", "CHF 7.50") == (800, 411) and pc(3, "1,000|1000", "CHF 7.50") == (802, 426) and pc(3, "1,500|1500", "CHF 7.50") is None
           and pc(0, "1,000|1000", "CHF 7.50") is None,
           "cùng giá 7.50: gói 1,500 (sale) và 1,000 (thường) không lẫn; viết «1000» hay «1,000» đều khớp")
        ok(pc(1, "4,500|4500", "CHF 21.00") == (216, 412) and pc(4, "3,000|3000", "CHF 21.00") == (216, 426) and pc(4, "10,000|10000", "CHF 63.00") == (812, 427)
           and pc(5, "15,000|15000", "CHF 93.00") == (812, 142) and pc(4, "15,000", "CHF 93.00") is None,
           "các gói lớn: đúng ô, kể cả khi hai trang lật chồng lên nhau (5,000 / 10,000 nằm ở cả hai trang nhưng ở chỗ khác)")
        ok(pc(1, "10", "CHF 0.60") == (776, 407) and pc(2, "50", "CHF 0.60") == (191, 406) and pc(1, "50", "CHF 0.60") is None,
           "Starter Set 10 coin và 50 coin cùng giá 0.60: số coin quyết định; «10» không khớp vào «Paid: 10» khi có ô ghi đúng «10»")
        ok(stepexec.pick_card(SHOP[3], ["100"], [], WH) == (198, 137) and stepexec.pick_card([], ["100"], ["CHF 0.80"], WH) is None,
           "không ghi chữ đi kèm → chỉ chọn khi có ĐÚNG MỘT dòng khớp nguyên dòng; màn hình trống → không thấy")
        side = [{"text": "Mua", "x": 900, "y": 300, "w": 60, "h": 30}, {"text": "1050 Coins", "x": 600, "y": 300, "w": 160, "h": 30},
                {"text": "Mua", "x": 900, "y": 450, "w": 60, "h": 30}, {"text": "2150 Coins", "x": 600, "y": 452, "w": 160, "h": 30}]
        ok(stepexec.pick_card(side, ["Mua"], ["2150 Coins"], WH, "left") == (900, 450) and stepexec.pick_card(side, ["2150 Coins"], ["Mua"], WH, "right") == (600, 452)
           and stepexec.pick_card(side, ["Mua"], ["2150 Coins"], WH, "below") is None and stepexec.pick_card(side, ["Mua"], ["2150"], WH, "left") is None,
           "chữ đi kèm nằm BÊN TRÁI / PHẢI (danh sách dạng hàng ngang: «1050 Coins … Mua»): chọn đúng nút «Mua» của hàng có gói cần mua")

        class Shop(Popup):                         # danh sách gói lật được: mỗi lần lướt sang trái là sang trang kế (hết danh sách thì đứng yên)
            def __init__(self, start=0):
                super().__init__([title]); self.page, self.swipes = start, []

            def screenshot(self):
                self.n += 1
                self.cur = SHOP[self.page]
                return np.zeros((750, 1334, 3), np.uint8)

            def text_lines(self, img=None):
                return SHOP[self.page]

            def read_text(self, img=None, **kw):
                return "\n".join(r["text"] for r in SHOP[self.page])

            def swipe(self, x1, y1, x2, y2):
                self.swipes.append("left" if x2 < x1 else "right")
                self.page = max(0, min(len(SHOP) - 1, self.page + (1 if x2 < x1 else -1)))
                return True

            def tap_at(self, x, y, click=True, verify=None):
                if verify is not None and not verify(np.zeros((750, 1334, 3), np.uint8)):
                    return False
                self.taps.append((x, y, self.page))
                return True
        tc = {"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "scroll": "left"}
        pv = {"package.ocr_text": "10,000|10000", "package.price_text": "CHF 63.00"}
        s1 = Shop(0)
        q1 = stepexec.exec_step(s1, tc, pv)
        ok(q1[0] is True and q1[2] is True and s1.taps == [(812, 427, 4)] and s1.swipes == ["left"] * 4 and s1.sent[-1] == "click",
           "gói chưa có trên màn hình → lướt sang trái tới trang có gói đó rồi bấm đúng ô (10,000 — CHF 63.00)", (q1, s1.taps, s1.swipes))
        s2 = Shop(5)
        q2 = stepexec.exec_step(s2, dict(tc), {"package.ocr_text": "500", "package.price_text": "CHF 2.30"})
        ok(q2[0] is True and s2.taps == [(201, 407, 0)] and s2.swipes[:1] == ["left"] and s2.swipes.count("right") == 5,
           "máy đang đứng CUỐI danh sách: lướt sang trái không đổi gì (hết danh sách) → tự lướt ngược lại tìm, bấm đúng gói sale 500", (s2.taps, s2.swipes))
        s3 = Shop(2)
        q3 = stepexec.exec_step(s3, dict(tc, scrolls=2), {"package.ocr_text": "7,777", "package.price_text": "CHF 1.00"})
        ok(q3[0] is False and q3[2] is False and s3.taps == [] and "chưa thấy ô «7,777» có «CHF 1.00» ngay dưới" in q3[1] and "chưa tới cả hai đầu" in q3[1]
           and len(s3.swipes) <= 3 + 5,
           "gói không có + hết số lần lướt cho phép mà CHƯA tới cả hai đầu danh sách → báo «chưa tìm hết» (không kết luận «không có gói»), KHÔNG bấm gì; "
           "lướt xong xuôi không tính là «đã chạm» (không thành đối soát)", (q3, s3.swipes))
        s3c = Shop(2)
        q3c = stepexec.exec_step(s3c, dict(tc, scrolls=8), {"package.ocr_text": "7,777", "package.price_text": "CHF 1.00"})
        ok(q3c[0] is False and q3c[2] is False and s3c.taps == [] and "không thấy ô «7,777» có «CHF 1.00» ngay dưới" in q3c[1]
           and s3c.swipes.count("left") >= 2 and s3c.swipes[-2:] == ["right", "right"],
           "gói không có, đủ lượt lướt: tới HẾT cả hai đầu (mỗi đầu: hai lần lướt liên tiếp không đổi) rồi mới báo «không thấy»", (q3c[1], s3c.swipes))
        s3b = Shop(2)
        q3b = stepexec.exec_step(s3b, {"type": "tap_text", "text": "{{otp}}", "near": "{{password}}", "scroll": "left", "scrolls": 1}, {"otp": "135790", "password": "MatKhau-Bi-Mat"})
        ok(q3b[0] is False and "135790" not in q3b[1] and "MatKhau-Bi-Mat" not in q3b[1] and "{{otp}}" in q3b[1] and "{{password}}" in q3b[1],
           "lời báo của bước tìm ô chỉ ghi TÊN biến bí mật, không ghi giá trị", q3b)
        # ghép nhầm giữa các ô / nhập nhằng / ô bị cắt ở mép → không chọn
        grid = [{"text": "300", "x": 200, "y": 140, "w": 60, "h": 26}, {"text": "CHF 2.30", "x": 195, "y": 285, "w": 134, "h": 30},
                {"text": "500", "x": 200, "y": 425, "w": 60, "h": 26}, {"text": "CHF 3.80", "x": 195, "y": 570, "w": 134, "h": 30}]
        ok(stepexec.pick_card(grid, ["500"], ["CHF 2.30"], WH) is None and stepexec.pick_card(grid, ["300"], ["CHF 2.30"], WH) == (200, 140)
           and stepexec.pick_card(grid, ["500"], ["CHF 3.80"], WH) == (200, 425) and stepexec.pick_card(grid, ["300"], ["CHF 3.80"], WH) is None,
           "giá của ô KHÁC (hàng trên / hàng dưới) không ghép được vào số coin của ô này")
        try:
            stepexec.exec_step(Shop(0), {"type": "tap_text", "text": "500", "near": "CHF 2.30", "near_dir": "above"}, {}); raised = False
        except stepexec.ConfigError:
            raised = True
        ok(raised, "chế độ «ngay trên» đã bỏ (giá của ô hàng trên nằm gần số coin hơn giá của chính ô đó) → báo lỗi cấu hình")
        tight = [{"text": "300", "x": 200, "y": 100, "w": 60, "h": 26}, {"text": "Paid: 291", "x": 190, "y": 130, "w": 110, "h": 26},
                 {"text": "CHF 2.30", "x": 195, "y": 160, "w": 134, "h": 30}, {"text": "500", "x": 200, "y": 220, "w": 60, "h": 26},
                 {"text": "Paid: 477", "x": 190, "y": 250, "w": 110, "h": 26}, {"text": "CHF 3.80", "x": 195, "y": 280, "w": 134, "h": 30}]
        ok(stepexec.pick_card(tight, ["300"], ["CHF 3.80"], WH) is None and stepexec.pick_card(tight, ["300"], ["CHF 2.30"], WH) == (200, 100)
           and stepexec.pick_card(tight, ["500"], ["CHF 3.80"], WH) == (200, 220),
           "hàng ô SÁT nhau (giá của ô hàng dưới lọt vào tầm): giữa số coin và giá có một số coin khác = đã sang ô khác → không ghép; dòng «Paid: …» thì không chặn")
        twins = grid + [{"text": "500", "x": 800, "y": 425, "w": 60, "h": 26}, {"text": "CHF 3.80", "x": 795, "y": 570, "w": 134, "h": 30}]
        ok(stepexec.pick_card(twins, ["500"], ["CHF 3.80"], WH) is None, "HAI ô cùng đủ điều kiện → không chọn (nhập nhằng: không đoán ô nào)")
        edge = [{"text": "500", "x": 1310, "y": 425, "w": 60, "h": 26}, {"text": "CHF 2.30", "x": 1300, "y": 570, "w": 80, "h": 30}]
        ok(stepexec.pick_card(edge, ["500"], ["CHF 2.30"], WH) is None, "ô bị CẮT ở mép màn hình (chữ chạm mép: «1,500» cắt còn «500») → không chọn")
        vnd = [{"text": "130", "x": 200, "y": 140, "w": 60, "h": 26}, {"text": "126.000đ", "x": 195, "y": 285, "w": 134, "h": 30}]
        ok(stepexec.pick_card(vnd, ["130"], ["26.000đ"], WH) is None and stepexec.pick_card(vnd, ["130"], ["126.000đ"], WH) == (200, 140),
           "giá phải khớp NGUYÊN DÒNG: «26.000đ» không khớp vào «126.000đ»")
        far = [{"text": "Mua", "x": 900, "y": 300, "w": 60, "h": 30}, {"text": "2150", "x": 310, "y": 300, "w": 80, "h": 30}]
        ok(stepexec.pick_card(far, ["Mua"], ["2150"], WH, "left") is None, "«bên trái / phải»: chữ ở ô bên cạnh (cách ~590 px) không tính là cùng ô")
        PW = (750, 1334)                            # màn DỌC, ô sát nhau, số coin có chữ đi kèm («500 Coins»)
        coins = [{"text": "500 Coins", "x": 200, "y": 100, "w": 160, "h": 30}, {"text": "1,500 Coins", "x": 200, "y": 220, "w": 180, "h": 30},
                 {"text": "CHF 7.50", "x": 200, "y": 280, "w": 134, "h": 30}]
        ok(stepexec.pick_card(coins, ["500 Coins"], ["CHF 7.50"], PW) is None and stepexec.pick_card(coins, ["1,500 Coins"], ["CHF 7.50"], PW) == (200, 220),
           "«500 Coins» và «1,500 Coins» là CÙNG LOẠI (mọi cụm số coi như nhau) → giá của ô 1,500 không ghép nhầm vào ô 500")
        split = [{"text": "1,", "x": 180, "y": 425, "w": 24, "h": 26}, {"text": "500", "x": 215, "y": 425, "w": 46, "h": 26},
                 {"text": "CHF 7.50", "x": 200, "y": 570, "w": 134, "h": 30},
                 {"text": "500", "x": 800, "y": 425, "w": 60, "h": 26}, {"text": "CHF 3.80", "x": 800, "y": 570, "w": 134, "h": 30}]
        ok(stepexec.pick_card(split, ["500"], ["CHF 3.80"], WH) == (800, 425) and stepexec.pick_card(split, ["500"], ["CHF 7.50"], WH) is None
           and stepexec.pick_card(split, ["500"], [], WH) == (800, 425),
           "đọc chữ TÁCH «1,500» thành «1,» + «500»: mảnh «500» dính sát một mảnh số khác cùng hàng = một phần của số lớn hơn → không khớp")
        try:
            stepexec.exec_step(Shop(0), {"type": "tap_text", "text": "500", "near": "x", "near_dir": "any"}, {}); raised = False
        except stepexec.ConfigError:
            raised = True
        ok(raised, "chế độ «ở gần» (không rõ hướng) đã bỏ — dễ ghép nhầm sang ô khác → báo lỗi cấu hình")
        s4 = Shop(3)
        q4 = stepexec.exec_step(s4, {"type": "assert_text", "text": "500", "near": "CHF 3.80"}, {})
        s5 = Shop(0)
        q5 = stepexec.exec_step(s5, {"type": "assert_text", "text": "500", "near": "CHF 3.80"}, {})
        ok(q4 == (True, "", False) and s4.taps == [] and s4.sent == ["home"] and q5[0] is False and s5.swipes == [] and s5.taps == [],
           "«Kiểm có chữ» + chữ đi kèm: chỉ KIỂM (không bấm gì) — dùng để chạy thử việc tìm gói mà không mua; không ghi hướng lướt thì không lướt", (q4, q5))

        class Shift(Shop):                         # ô bị trôi khỏi chỗ cũ trong lúc con trỏ đang đi tới
            def tap_at(self, x, y, click=True, verify=None):
                self.page = 5
                return super().tap_at(x, y, click, verify)
        s6 = Shift(4)
        q6 = stepexec.exec_step(s6, dict(tc), {"package.ocr_text": "3,000", "package.price_text": "CHF 21.00"})
        ok(q6[0] is False and s6.taps == [], "danh sách trôi đi trước khi con trỏ tới nơi (ô không còn ở chỗ cũ) → KHÔNG bấm", q6)
        for bad in ({"near": "x", "near_dir": "cheo"}, {"scroll": "cheo"}, {"near": "x", "scrolls": "nhieu"}, {"near": "  |  "}):
            try:
                stepexec.exec_step(Shop(0), dict({"type": "tap_text", "text": "500"}, **bad), {}); raised = False
            except stepexec.ConfigError:
                raised = True
            ok(raised, "tuỳ chọn «trong cùng ô» sai (%s) → báo lỗi cấu hình, không bấm" % bad)
        ok(stepexec.describe(tc, pv) == "Tap chữ «10,000|10000» có «CHF 63.00» ngay dưới (chưa thấy thì lướt trái)"
           and stepexec.describe({"type": "assert_text", "text": "Mua", "near": "{{password}}", "near_dir": "left"}, {"password": "bi-mat"}) == "Kiểm chữ «Mua» có «{{password}}» bên trái",
           "mô tả bước: hiện giá trị của gói, giữ TÊN biến bí mật", stepexec.describe(tc, pv))
        e7 = Shop(4)
        ok7, msg7 = engine.run_step(e7, dict(tc), )
        ok(ok7 is False and "package.ocr_text" in msg7, "kịch bản thường (không có dữ liệu đơn) dùng chung cách làm: thiếu {{biến}} → báo rõ", msg7)
        e8 = Shop(4)
        ok8, _ = engine.run_step(e8, {"type": "tap_text", "text": "3,000", "near": "CHF 21.00"})
        ok(ok8 is True and e8.taps == [(216, 426, 4)], "kịch bản thường: bước có chữ đi kèm đi qua cùng bộ chạy, bấm đúng ô", e8.taps)

    finally:
        stepexec.LOOK_SETTLE, stepexec._sleep = real_settle, real_sleep

    print("\n== 29. KỊCH BẢN NHẬN ĐƠN: một đơn đi qua kịch bản có cách chạy «nhận đơn» (cùng bộ máy, cùng các chốt) ==")
    for x in rigs:                                   # không rig nào khác còn hỏi đơn của pool này
        if x.running():
            x.stop(force=True, wait=5)
    gk = FakeGame(accounts())
    rk = rig(gk)
    # Kịch bản soạn đủ các giai đoạn (đăng nhập riêng: thêm một lần «về home» ở đầu để nhận ra). Pool trên web nạp KHÔNG có bước đời cũ
    # → tool không chép gì vào kịch bản (lưới an toàn chép bước đời cũ của Topup Gateway không bao giờ chạy với web nạp).
    import store as store_mod
    real_store = (store_mod.DATA_DIR, store_mod.GROUPS_FILE, store_mod.DEVICES_FILE)
    tmp_store = tempfile.mkdtemp(prefix="tool-store-")
    store_mod.DATA_DIR, store_mod.GROUPS_FILE, store_mod.DEVICES_FILE = tmp_store, os.path.join(tmp_store, "groups.json"), os.path.join(tmp_store, "devices.json")
    kb_login = [{"type": "home"}, {"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3}, {"type": "tap_text", "text": "Đăng nhập"},
                {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}]
    script = {"id": "nd", "name": "Nạp theo đơn", "mode": "orders", "steps": [], "loops": 1,
              "orders": {"pool": "game-test", "steps": dict(json.loads(json.dumps(BASE_STEPS)), login=kb_login), "login_wait": 5, "purchase_wait": 5,
                         "check_keyboard": False}}
    grp_kb = {"id": "g-kb", "name": "Nhóm kịch bản", "devices": [rk.name], "scripts": [script]}
    store_mod.save_group(json.loads(json.dumps(grp_kb)))
    stored = lambda: next(s for s in store_mod.get_group("g-kb")["scripts"] if s["id"] == "nd")
    jk = shop.create_order("T-KB1", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    ok(rk.runner.start_machine(rk.name, grp_kb, script) is True, "kịch bản nhận đơn khởi động (app cửa sổ)")
    jobk = shop.wait_job(jk, ("done", "failed", "review"))
    ok(jobk["status"] == "done" and gk.purchases == [("a@test.vn", "coin_1050")] and jobk["device"] == rk.name, "đơn hoàn tất qua kịch bản nhận đơn: đúng tài khoản, đúng gói, đúng máy", (jobk["status"], gk.purchases))
    ok(gk.keylog.count("a@test.vn") == 1 and gk.keylog.count("PassA#1") == 1, "tài khoản và mật khẩu chỉ gõ đúng một lần (bước đăng nhập của KỊCH BẢN được dùng)", gk.keylog)
    stk = rk.status()
    ok(stk.get("mode") == "api" and stk.get("group_id") == "g-kb" and stk.get("script_id") == "nd" and stk.get("script_name") == "Nạp theo đơn",
       "máy hiện đang chạy «nhóm · kịch bản» ở chế độ nhận đơn", stk)
    ok([c["name"] for c in rk.runner.customers()] == [rk.name], "…và được tính là MÁY CỦA KHÁCH (mọi luật riêng tư / không chạy đè của chế độ nhận đơn áp dụng)")
    ok(wait_until(lambda: gk.user is None, 5), "xong đơn: đã đăng xuất (bước kết thúc của kịch bản)", gk.user)
    so = stored()["orders"]
    ok("Đã chép" not in rk.text() and so["steps"]["login"] == kb_login and {p: so["steps"][p] for p in jobflow.PHASES if p != "login"}
       == {p: BASE_STEPS[p] for p in jobflow.PHASES if p != "login"},
       "pool của web nạp không có bước đời cũ → tool KHÔNG chép / sửa gì trong kịch bản đã lưu", {p: len(so["steps"][p]) for p in jobflow.PHASES})
    wait_until(lambda: rk.status().get("status") == "Chờ đơn", 8)       # máy báo «trống» cho web nạp SAU khi đăng xuất xong → chờ nó về «Chờ đơn» rồi mới đọc
    wait_until(lambda: (shop.device(rk.name) or {}).get("state") == "free", 5)
    devk = shop.device(rk.name) or {}
    ok((devk.get("state"), devk.get("pool_code")) == ("free", "game-test"), "web nạp thấy máy đang trống ở đúng pool của kịch bản", devk)
    rk.stop()
    gone = stored()
    gone["orders"]["steps"]["after"] = []                          # người dùng xoá hết bước «sau mỗi lần mua» rồi lưu
    store_mod.save_group(dict(store_mod.get_group("g-kb"), scripts=[gone]))
    ok(rk.runner.start_machine(rk.name, store_mod.get_group("g-kb"), stored()) is True and rk.running(), "dừng rồi chạy lại kịch bản nhận đơn được")
    wait_until(lambda: rk.status().get("status") == "Chờ đơn", 8)
    ok("Đã chép" not in rk.text() and stored()["orders"]["steps"]["after"] == [], "chạy lại: giai đoạn người dùng xoá trống vẫn trống (không lấy bước nào từ web nạp)", stored()["orders"]["steps"]["after"])
    rk.stop()
    store_mod.DATA_DIR, store_mod.GROUPS_FILE, store_mod.DEVICES_FILE = real_store
    shutil.rmtree(tmp_store, ignore_errors=True)
    rk.runner.allow_api = False
    ok(rk.runner.start_machine(rk.name, grp_kb, script) is False and not rk.running(), "tiến trình không được nhận đơn (bản web) → kịch bản nhận đơn không khởi động")
    rk.runner.allow_api = True

    print("\n== 34. VÍ của máy do TOOL quản lý (web nạp giả): giá theo loại tiền, tiền của đơn về tool qua đồng bộ, ví không đủ → không nhận đơn ==")
    for x in rigs:
        if x.running():
            x.stop(force=True, wait=5)
    shop.move_all_queued_to_manual()             # đơn cũ còn trong hàng đợi của các phần trước → admin kéo về xử lý tay
    import notify, wallets, presence, store
    real_data = store.DATA_DIR
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-wallets-")                     # ví của tool trong thư mục tạm (không đụng dữ liệu thật)
    try:
        shop.set_price("game-test", "coin_1050", "JPY", 160000, "¥1,600")
        wallets.save("wallet-01", "acb@example.com", "JPY", password="MatKhauApple#9")
        wallets.topup("wallet-01", "4.000", "số dư ban đầu")                      # 4.000 ¥
        claims = []

        class ClaimSpy(Gateway):
            def claim(self, device, pool, wallet=None):
                r = super().claim(device, pool, wallet)
                claims.append((wallet, r))
                return r
        sync = lambda: presence.Reporter(lambda: Gateway(shop.url, shop.key), lambda: ([], []), wallets=wallets).once()
        gwal = FakeGame(accounts())
        rw = rig(gwal, name="wallet-01", gateway_cls=ClaimSpy)
        alerts = []
        rw.runner.alert = lambda ev, name, lines, photo=None: alerts.append((ev, name, lines))
        jw = shop.create_order("T-WAL1", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 2}])
        rw.start()
        jobw = shop.wait_job(jw, ("done", "failed", "review"))
        sent, got = next(((w_, c["job"]) for w_, c in claims if c.get("job")), (None, {}))
        it = (got.get("items") or [{}])[0]
        ok(jobw["status"] == "done" and sent == {"currency": "JPY", "available": 400000, "applied": []} and it.get("price_text") == "¥1,600" and it.get("price") == 160000
           and it.get("currency") == "JPY" and got.get("wallet") == {"source": "tool", "currency": "JPY", "cost": 320000},
           "máy có ví JPY ở tool: xin đơn gửi kèm «JPY, còn 4.000» → đơn giao kèm chữ giá ĐÚNG loại tiền của máy (¥1,600) + giá + chi phí", (jobw["status"], sent, it, got.get("wallet")))
        ev = [(e["kind"], e["d_balance"], e["package_code"], e["qty"]) for e in shop.wallet_events(jw)]
        ok(ev == [("purchase", -320000, "coin_1050", 2)] and wallets.get("wallet-01")["balance"] == 400000,
           "nạp được 2 gói → web nạp ghi sự kiện «mua» −2 × 1.600 ¥ cho tool (tool chưa đồng bộ thì sổ chưa đổi)", (ev, wallets.get("wallet-01")["balance"]))
        sync()
        led = wallets.ledger("wallet-01")
        ok(wallets.get("wallet-01")["balance"] == 80000 and led[0]["kind"] == "purchase" and led[0]["job"] == shop.job_id(jw) and led[0]["actor"] == "gateway",
           "đồng bộ → tool áp tiền của đơn vào sổ: còn 800 ¥, dòng sổ ghi đơn nào trả", led[:1])
        sync()
        mirror = shop.wallet_mirror("wallet-01") or {}
        ok(shop.wallet_events(jw, unacked=True) == [] and (mirror.get("balance"), mirror.get("apple_account")) == (80000, "a***@example.com"),
           "lần đồng bộ sau: tool báo «đã áp», web nạp giữ bản sao ví mới (800 ¥, tài khoản Apple đã che)", mirror)
        ok("acb@" not in rw.text() and "MatKhauApple" not in rw.text(), "nhật ký tool không có tài khoản Apple trần / mật khẩu Apple ID", rw.text()[-200:])
        ok(any("tài khoản Apple" in e["text"] and "JPY" in e["text"] and "a***@example.com" in e["text"] for e in rw.logs),
           "nhật ký máy ghi tài khoản Apple (đã che) nào thanh toán đơn", rw.text()[-300:])
        jw2 = shop.create_order("T-WAL2", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])         # cần 1.600 ¥, ví còn 800 ¥
        ok(wait_until(lambda: any(a[0] == "wallet" for a in alerts), 15), "ví không đủ → báo Telegram «Ví không đủ tiền»", alerts)
        time.sleep(1.5)
        wal = [a for a in alerts if a[0] == "wallet"]
        ok(shop.job(jw2)["status"] == "queued" and len(wal) == 1 and "800 JPY" in wal[0][2][-1] and "1.600 JPY" in wal[0][2][-1] and "a***@example.com" in wal[0][2][-1]
           and len(gwal.purchases) == 2, "…KHÔNG nhận đơn (đơn vẫn chờ máy khác), báo đúng một lần với số dư 800 JPY / cần 1.600 JPY, không mua gì thêm",
           (shop.job(jw2)["status"], [a[2][-1] for a in wal]))
        ok("ví" in (rw.status().get("status") or "").lower(), "trạng thái máy nói rõ ví không đủ", rw.status().get("status"))
        wallets.topup("wallet-01", "10000", "thẻ quà tặng")                       # nạp thêm 10.000 ¥ ở TOOL
        jobw2 = shop.wait_job(jw2, ("done", "failed", "review"))
        sync()
        ok(jobw2["status"] == "done" and wallets.get("wallet-01")["balance"] == 80000 + 1000000 - 160000,
           "nạp thêm tiền vào ví ở tool → máy tự nhận lại đơn; đồng bộ xong sổ trừ đúng", (jobw2["status"], wallets.get("wallet-01")["balance"]))
        rw.stop()
    finally:
        store.DATA_DIR = real_data
        shop.clear_price("game-test", "coin_1050", "JPY")

    print("\n== 35. Kịch bản ĐỔI TÀI KHOẢN ở bước Đăng nhập (eFootball: Data Transfer, không có đăng xuất) → chỉ cần máy rảnh là nhận đơn ==")
    # Game giả kiểu eFootball (behavior transfer): mở lên luôn ở màn tiêu đề, tài khoản đăng nhập gần nhất VẪN còn trong game; bấm «Data
    # Transfer» ra form đăng nhập, đăng nhập xong tài khoản mới thay tài khoản cũ. «Kết thúc đơn» chỉ đóng hộp thoại + về màn hình chính.
    swap = {"login": [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Data Transfer", "timeout": 3},
                      {"type": "tap_text", "text": "Data Transfer"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3}] + BASE_STEPS["login"][2:],
            "finish": [{"type": "tap_text", "text": "Đóng", "optional": True}, {"type": "home"}]}
    one = [{"code": "coin_1050", "qty": 1}]
    ends = ("done", "failed", "review")
    ok(jobflow.switch_login(swap["login"]) == 2 and jobflow.credential_gate(swap["login"]) == 5,
       "(kịch bản thử được nhận là kiểu đổi tài khoản bằng Data Transfer; điểm chặn ngay trước bước gõ tài khoản)",
       (jobflow.switch_login(swap["login"]), jobflow.credential_gate(swap["login"])))
    # (a) đơn thường: xong đơn KHÔNG đăng xuất; đơn sau vào đúng tài khoản của khách mới
    g35 = FakeGame(accounts(), transfer=True)
    r35 = rig(g35, local_steps=swap)
    j35 = shop.create_order("T-035", "a@test.vn", "PassA#1", one)
    r35.start()
    job = shop.wait_job(j35, ends, 20)
    ok(job["status"] == "done" and g35.purchases == [("a@test.vn", "coin_1050")], "đơn thứ nhất hoàn tất", (job["status"], job["message"], g35.purchases))
    ok(wait_until(lambda: r35.status().get("status") == "Chờ đơn", 8) and r35.running() and g35.user == "a@test.vn" and g35.screen == "home",
       "xong đơn: KHÔNG đăng xuất (tài khoản của khách vừa nạp vẫn còn trong game), máy về màn hình chính rồi chờ đơn", (r35.status(), g35.user, g35.screen))
    keys35, clicks35 = len(g35.keylog), g35.clicks
    time.sleep(1.0)
    ok(len(g35.keylog) == keys35 and g35.clicks == clicks35 and g35.screen == "home",
       "lúc chờ đơn không chạm vào máy (không mở game để dò «đã đăng xuất chưa», không chạy lại «Kết thúc đơn»)", (len(g35.keylog) - keys35, g35.clicks - clicks35, g35.screen))
    j35b = shop.create_order("T-035b", "owned@test.vn", "PassC#3", one)
    job = shop.wait_job(j35b, ends, 20)
    ok(job["status"] == "done" and g35.purchases == [("a@test.vn", "coin_1050"), ("owned@test.vn", "coin_1050")] and g35.user == "owned@test.vn",
       "đơn kế tiếp: game còn tài khoản của khách TRƯỚC → Data Transfer + đăng nhập khách MỚI → tiền vào đúng tài khoản khách mới",
       (job["status"], job["message"], g35.purchases, g35.user))
    # (b) đơn phải đối soát → máy giữ → «Chạy lại»
    ok(wait_until(lambda: r35.status().get("status") == "Chờ đơn", 8), "(máy chờ đơn tiếp)", r35.status())
    g35.behavior["freeze_on_buy"] = True
    j35c = shop.create_order("T-035c", "a@test.vn", "PassA#1", one)
    job = shop.wait_job(j35c, ends, 20)
    hold35 = wait_until(lambda: not r35.running(), 8) and r35.runner.hold_reason(r35.name)
    ok(job["status"] == "review" and bool(hold35) and "đơn sau tự đổi tài khoản ở bước Đăng nhập" in str(hold35) and "đăng xuất" not in str(hold35)
       and g35.user == "a@test.vn",
       "đơn không chắc → đối soát, máy GIỮ chờ người kiểm tra (game còn ở tài khoản của khách đó); lời báo không nhắc đăng xuất", (job["status"], hold35, g35.user))
    g35.behavior["freeze_on_buy"] = False
    keys35, clicks35 = len(g35.keylog), g35.clicks
    r35.start()
    ok(wait_until(lambda: r35.status().get("status") == "Chờ đơn", 10) and r35.running(),
       "«Chạy lại» máy đang giữ → nhận đơn lại ngay (trước đây: «không nhận ra màn hình game», bấm Chạy lại bao nhiêu lần máy vẫn giữ)", r35.status())
    ok(len(g35.keylog) == keys35 and g35.clicks == clicks35, "…và không chạm vào máy trước khi có đơn", (len(g35.keylog) - keys35, g35.clicks - clicks35))
    j35d = shop.create_order("T-035d", "owned@test.vn", "PassC#3", one)
    job = shop.wait_job(j35d, ends, 20)
    ok(job["status"] == "done" and len(g35.purchases) == 3 and g35.purchases[-1] == ("owned@test.vn", "coin_1050"),
       "đơn sau lần đối soát: tiền vào tài khoản của khách MỚI, không vào tài khoản của đơn đang đối soát", (job["status"], job["message"], g35.purchases))
    ok(wait_until(lambda: r35.status().get("status") == "Chờ đơn", 8), "(máy chờ đơn tiếp)", r35.status())
    r35.stop()
    ok(r35.runner.hold_reason(r35.name) is None and r35.runner.customers() == [],
       "«Chạy lại» đã gỡ trạng thái giữ cũ (dừng sau đó không giữ lại)", r35.runner.hold_reason(r35.name))
    # (c) «Dừng ngay» giữa đơn → máy giữ → «Chạy lại»
    real_type35 = g35.type

    def type_then_stop35(s):
        real_type35(s)
        if s == "a@test.vn":                       # vừa gõ xong tài khoản của khách → người vận hành bấm «Dừng ngay»
            r35.runner.stop_machine(r35.name, True)
    g35.type = type_then_stop35
    j35e = shop.create_order("T-035e", "a@test.vn", "PassA#1", one)
    r35.start()
    job = shop.wait_job(j35e, ends, 15)
    hold35 = wait_until(lambda: not r35.running(), 8) and r35.runner.hold_reason(r35.name)
    ok(job["status"] == "failed" and bool(hold35) and "đơn sau tự đổi tài khoản ở bước Đăng nhập" in str(hold35) and "đăng xuất" not in str(hold35),
       "«Dừng ngay» giữa đơn → máy vẫn được GIỮ chờ người kiểm tra; lời báo không bảo đăng xuất (game không có nút đó)", (job["status"], hold35))
    g35.type = real_type35
    r35.start()
    ok(wait_until(lambda: r35.status().get("status") == "Chờ đơn", 10) and r35.running() and len(g35.purchases) == 3,
       "«Chạy lại» sau «Dừng ngay» → nhận đơn lại, không mua gì thêm", (r35.status(), g35.purchases))
    r35.stop()
    # (d) tool bị tắt giữa lúc MUA (sổ đơn «purchasing») → mở lại: đối soát + giữ như mọi kịch bản; «Chạy lại» → nhận đơn lại, KHÔNG làm lại đơn đó
    g35p = FakeGame(accounts(), transfer=True)
    r35p = rig(g35p, local_steps=swap)
    j35p = shop.create_order("T-035p", "a@test.vn", "PassA#1", one)
    held = r35p.client.claim(r35p.name, "game-test")["job"]
    r35p.journal.set(r35p.name, job=held["id"], ref="T-035p", phase="purchasing", outcome=None, delivered=False)
    r35p.start()
    job = shop.wait_job(j35p, ends, 15)
    ok(job["status"] == "review" and wait_until(lambda: not r35p.running(), 8) and bool(r35p.runner.hold_reason(r35p.name)) and g35p.keylog == [],
       "tool tắt giữa lúc mua → đối soát, máy giữ, không chạm vào máy", (job["status"], r35p.runner.hold_reason(r35p.name), g35p.keylog))
    r35p.start()
    ok(wait_until(lambda: r35p.status().get("status") == "Chờ đơn", 10) and r35p.running() and g35p.purchases == [] and shop.job(j35p)["status"] == "review",
       "«Chạy lại» → nhận đơn lại; đơn đang đối soát KHÔNG bị làm lại / mua lại", (r35p.status(), g35p.purchases, shop.job(j35p)["status"]))
    r35p.stop()
    # (e) tool bị tắt giữa lúc ĐĂNG NHẬP (sổ đơn «claimed»), trong game còn tài khoản của khách trước → mở lại làm lại CHÍNH đơn đó từ đầu
    g35r = FakeGame(accounts(), transfer=True)
    g35r.user = "owned@test.vn"
    r35r = rig(g35r, local_steps=swap)
    j35r = shop.create_order("T-035r", "a@test.vn", "PassA#1", one)
    held = r35r.client.claim(r35r.name, "game-test")["job"]
    r35r.journal.set(r35r.name, job=held["id"], ref="T-035r", phase="claimed", outcome=None, delivered=False)
    r35r.start()
    job = shop.wait_job(j35r, ends, 20)
    ok(job["status"] == "done" and g35r.purchases == [("a@test.vn", "coin_1050")] and "làm lại từ đầu" in r35r.text(),
       "tool bị tắt giữa lúc đăng nhập → mở lại nhận lại chính đơn đó, tiền vào đúng tài khoản của đơn (trước đây: kẹt hẳn, «Đã kiểm tra xong» cũng không gỡ được)",
       (job["status"], job["message"], g35r.purchases))
    r35r.stop()
    # (f) sổ đơn còn «claimed» của một đơn web nạp không còn giữ → vẫn nhận đơn mới
    g35x = FakeGame(accounts(), transfer=True)
    r35x = rig(g35x, local_steps=swap)
    r35x.journal.set(r35x.name, job="don-da-mat", ref="T-da-mat", phase="claimed", outcome=None, delivered=False)
    j35x = shop.create_order("T-035x", "a@test.vn", "PassA#1", one)
    r35x.start()
    job = shop.wait_job(j35x, ends, 20)
    ok(job["status"] == "done" and g35x.purchases == [("a@test.vn", "coin_1050")],
       "sổ đơn còn «claimed» của một đơn web nạp không còn giữ → vẫn nhận đơn mới", (job["status"], job["message"], r35x.status()))
    r35x.stop()

    print("\n== 37. Bước OTP: ảnh màn hình trang nhập mã gửi web nạp; mã gõ HỤT thì dọn ô gõ lại, không bỏ đơn ==")
    one37 = [{"code": "coin_1050", "qty": 1}]
    # (a) bàn phím rớt một số: ô mã thiếu số, trang không nhận cũng không báo gì → tool gõ lại CHÍNH mã đó, không xin khách mã mới
    g37 = FakeGame(accounts(), otp_drop=1, otp_need6=True)
    r37 = rig(g37)
    j37 = shop.create_order("T-037", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37, ["654321", "654321"])
    r37.start()
    job = shop.wait_job(j37, ("done", "failed", "review"), 40)
    ok(job["status"] == "done" and g37.purchases == [("otp@test.vn", "coin_1050")],
       "gõ mã thiếu một số (trang không nhận, không báo gì) → đơn KHÔNG chết: hoàn tất (trước đây: «không xác định được kết quả sau khi nhập OTP» → thất bại)",
       (job["status"], job["message"], g37.purchases))
    ok(g37.keylog.count("654321") == 2 and job["otp"]["seq"] == 1 and "gõ lại mã đó" in r37.text(),
       "tool dọn ô rồi gõ lại CHÍNH mã đó (2 lần gõ), chỉ xin khách MỘT lần", (g37.keylog.count("654321"), job["otp"]["seq"]))
    kinds37 = [i["kind"] for i in job["images"]]
    ok(kinds37 == ["screenshot", "bill"], "ảnh màn hình trang nhập mã được gửi web nạp TRƯỚC khi xin mã (khách thấy máy đang ở bước OTP), rồi tới ảnh bill", kinds37)
    r37.stop()
    # (b) gõ lại vẫn hụt → xin khách mã MỚI (không bỏ đơn); mỗi lần xin đều kèm ảnh màn hình
    g37b = FakeGame(accounts(), otp_drop=2, otp_need6=True)
    r37b = rig(g37b)
    j37b = shop.create_order("T-037b", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37b, ["654321", "654321"])
    r37b.start()
    job = shop.wait_job(j37b, ("done", "failed", "review"), 60)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g37b.keylog.count("654321") == 3 and g37b.purchases == [("otp@test.vn", "coin_1050")],
       "gõ lại vẫn chưa được nhận → xin khách mã mới (lần xin thứ 2) → hoàn tất", (job["status"], job["message"], job["otp"]["seq"], g37b.keylog.count("654321")))
    ok([i["kind"] for i in job["images"]] == ["screenshot", "screenshot", "bill"], "mỗi lần xin mã đều gửi ảnh màn hình", [i["kind"] for i in job["images"]])
    r37b.stop()
    # (c) khách nhập SAI rồi đúng (game báo «mã không hợp lệ»): như trước — xin lại; lần xin lại có ảnh màn hình báo sai
    g37c = FakeGame(accounts())
    r37c = rig(g37c)
    j37c = shop.create_order("T-037c", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37c, ["111111", "654321"])
    r37c.start()
    job = shop.wait_job(j37c, ("done", "failed", "review"), 40)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g37c.keylog.count("111111") == 1 and g37c.keylog.count("654321") == 1,
       "khách nhập sai → game báo sai → xin lại, mỗi mã chỉ gõ một lần (không gõ lại mã mà game đã báo sai)", (job["status"], job["otp"]["seq"], g37c.keylog))
    r37c.stop()
    # (d) game ĐÃ nhận mã và trả lời bằng một câu lạ (tool không nhận ra), vẫn ở trang nhập mã → KHÔNG gõ lại mã đó, xin khách mã mới
    g37d = FakeGame(accounts(), otp_odd=1)
    r37d = rig(g37d)
    j37d = shop.create_order("T-037d", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37d, ["654321", "654321"])
    r37d.start()
    job = shop.wait_job(j37d, ("done", "failed", "review"), 40)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g37d.keylog.count("654321") == 2,
       "trang hiện thêm lời lạ sau khi gõ (game đã nhận mã) → không gõ lại mã đó (không tốn thêm lần thử của tài khoản khách), xin khách mã mới",
       (job["status"], job["message"], job["otp"]["seq"], g37d.keylog.count("654321")))
    r37d.stop()
    # (e) bước «Nhập OTP» báo LỖI sau khi mã đã được gửi đi (ở đây: bước chờ chữ cuối không bao giờ thấy) mà game đã báo «mã sai» → KHÔNG gõ
    #     lại mã game đã từ chối: nhận «mã sai» rồi xin khách mã mới; mã đúng mà bước cuối vẫn lỗi → nhận «đăng nhập thành công»
    g37e = FakeGame(accounts())
    r37e = rig(g37e, local_steps={"otp": [{"type": "type", "text": "{{otp}}"}, {"type": "key", "name": "enter"},
                                          {"type": "wait_text", "text": "Chữ không bao giờ có", "timeout": 1}]})
    j37e = shop.create_order("T-037e", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37e, ["111111", "654321"])
    r37e.start()
    job = shop.wait_job(j37e, ("done", "failed", "review"), 60)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g37e.keylog.count("111111") == 1 and g37e.keylog.count("654321") == 1,
       "bước gõ báo lỗi nhưng game ĐÃ trả lời (mã sai / đăng nhập được) → theo câu trả lời của game, không gõ lại mã đã gửi "
       "(trước bản sửa: gõ lại mã game vừa từ chối)", (job["status"], job["message"], job["otp"]["seq"], g37e.keylog))
    r37e.stop()
    # (f) kịch bản có bước ĐỨNG TRƯỚC bước gõ mã (như eFootball: chờ trang nhập mã, bấm vào ô) — gõ hụt → dọn ô, gõ lại, vẫn đi đủ các bước
    g37f = FakeGame(accounts(), otp_drop=1, otp_need6=True)
    r37f = rig(g37f, local_steps={"otp": [{"type": "wait_text", "text": "mã xác minh", "timeout": 3}, {"type": "type", "text": "{{otp}}"},
                                          {"type": "key", "name": "enter"}]})
    j37f = shop.create_order("T-037f", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37f, ["654321", "654321"])
    r37f.start()
    job = shop.wait_job(j37f, ("done", "failed", "review"), 40)
    ok(job["status"] == "done" and job["otp"]["seq"] == 1 and g37f.keylog.count("654321") == 2,
       "bước «Nhập OTP» có bước đứng trước bước gõ mã → gõ hụt vẫn được dọn ô + gõ lại đúng mã đó", (job["status"], job["message"], g37f.keylog.count("654321")))
    r37f.stop()
    # (i) bấm vào ô mã thì thanh của bàn phím hiện ra (chữ mới, KHÔNG phải lời của game): mốc so sánh lấy sau khi ô có con trỏ → gõ hụt vẫn
    #     được gõ lại, không bị coi nhầm là «game đã trả lời»
    g37i = FakeGame(accounts(), otp_drop=1, otp_need6=True)
    r37i = rig(g37i, local_steps={"otp": [{"type": "tap_text", "text": "Nhập mã"}, {"type": "type", "text": "{{otp}}"}, {"type": "key", "name": "enter"}]})
    j37i = shop.create_order("T-037i", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37i, ["654321", "654321"])
    r37i.start()
    job = shop.wait_job(j37i, ("done", "failed", "review"), 40)
    ok(job["status"] == "done" and job["otp"]["seq"] == 1 and g37i.keylog.count("654321") == 2 and getattr(g37i, "otp_bar", False),
       "thanh của bàn phím hiện khi bấm vào ô mã không bị tính là «game trả lời» → vẫn gõ lại đúng mã, không phải xin khách mã mới",
       (job["status"], job["message"], job["otp"]["seq"], g37i.keylog.count("654321")))
    r37i.stop()
    # (g) trang nhập mã KHÔNG BAO GIỜ nhận mã tool gõ (ô mã mất con trỏ, bàn phím rớt phím có hệ thống) mà game không hề báo «mã sai»:
    #     lỗi của MÁY — không xin khách hết mã này tới mã khác rồi đổ cho khách
    g37g = FakeGame(accounts(), otp_drop=99, otp_need6=True)
    r37g = rig(g37g)
    j37g = shop.create_order("T-037g", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37g, ["654321", "654321", "654321"])
    r37g.start()
    job = shop.wait_job(j37g, ("done", "failed", "review"), 90)
    with open(r37g.journal.log_file, encoding="utf-8") as f:
        rec37g = [json.loads(x) for x in f if x.strip()][-1]
    ok(job["status"] == "failed" and "không nhận" in (job["message"] or "") and "khách nhập sai" in (job["message"] or "") and job["otp"]["seq"] == 2
       and g37g.keylog.count("654321") == 4 and g37g.purchases == [] and rec37g.get("fault") is True,
       "trang không nhận mã tool gõ, game không báo sai → sau 2 mã (mỗi mã gõ 2 lần) dừng đơn, ghi là lỗi MÁY (tính vào chuỗi đơn lỗi liên tiếp), "
       "lời báo nói rõ không phải do khách", (job["status"], job["message"], job["otp"]["seq"], g37g.keylog.count("654321"), rec37g.get("fault")))
    r37g.stop()
    # (h) đơn có OTP (đã có ảnh màn hình trang nhập mã) mà ảnh BILL không gửi được → đối soát, KHÔNG «hoàn tất» nhờ tấm ảnh OTP

    class NoBillGW(Gateway):
        def upload_image(self, job_id, seq, kind, data, *a, **k):
            if kind == "bill":
                raise GatewayError(500, "server_error", "không lưu được ảnh (giả lập)")
            return super().upload_image(job_id, seq, kind, data, *a, **k)
    g37h = FakeGame(accounts())
    r37h = rig(g37h, gateway_cls=NoBillGW)
    j37h = shop.create_order("T-037h", "otp@test.vn", "PassB#2", one37)
    customer(shop, j37h, ["654321"])
    r37h.start()
    job = shop.wait_job(j37h, ("done", "failed", "review"), 60)
    ok(job["status"] == "review" and "không gửi được ảnh bill" in (job["message"] or "") and g37h.purchases == [("otp@test.vn", "coin_1050")]
       and "bill" not in [i["kind"] for i in job["images"]] and "screenshot" in [i["kind"] for i in job["images"]],
       "đã nạp nhưng ảnh bill không gửi được (đơn chỉ có ảnh trang OTP) → đối soát, không «hoàn tất»", (job["status"], job["message"], [i["kind"] for i in job["images"]]))
    r37h.stop()

    print("\n== 38. Trước khi nhận đơn: iPhone phải ĐANG HIỆN tiếng Anh (hộp thoại iOS + chữ của game đi theo ngôn ngữ máy) ==")
    import iphonesetup
    saved_ee, saved_rp = iphonesetup.ensure_english, iphonesetup.restart_pending
    calls38 = []
    try:
        iphonesetup.restart_pending = lambda udid: False
        # (a) máy để tiếng Việt → tự đổi sang English qua USB (MỘT lần mỗi lượt chạy) rồi mới nhận đơn. Hàm giả KHÔNG đổi chữ đọc được
        # (máy vẫn báo «vi-VN») → nếu bộ chạy kiểm lại sau mỗi vòng thì sẽ gọi nhiều lần
        def fixed(nav, udid, abort=None, log=print, keep=("en",)):
            calls38.append(("fix", udid, keep, shop.job(j38a)["status"]))
            return {"ok": True, "changed": True, "restart": False, "msg": "đổi ngôn ngữ máy sang English (đã tự khởi động lại iPhone)"}
        iphonesetup.ensure_english = fixed
        g38a = FakeGame(accounts())
        r38a = rig(g38a)
        r38a.nav.e.udid = "ab-38"
        r38a.nav.e.language = lambda: "vi-VN"
        j38a = shop.create_order("T-038a", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        r38a.start()
        job = shop.wait_job(j38a, ("done", "failed", "review"), 60)
        ok(job["status"] == "done" and calls38 == [("fix", "ab-38", ("en",), "queued")] and "ngôn ngữ «vi-VN»" in r38a.text(),
           "máy để tiếng Việt → đổi sang English (qua USB) TRƯỚC khi xin đơn, rồi nhận đơn bình thường; chỉ đổi MỘT lần mỗi lượt chạy", (job["status"], calls38))
        r38a.stop()
        # (b) không đổi được → máy dừng, KHÔNG nhận đơn
        def broken(nav, udid, abort=None, log=print, keep=("en",)):
            calls38.append(("broken", udid))
            raise iphonesetup.Failed("iPhone khởi động lại mà 4 phút chưa thấy lên lại trên USB (kiểm tra cáp)")
        iphonesetup.ensure_english = broken
        g38b = FakeGame(accounts())
        r38b = rig(g38b)
        r38b.nav.e.udid = "ab-38b"
        r38b.nav.e.language = lambda: "ja-JP"
        j38b = shop.create_order("T-038b", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        r38b.start()
        ok(wait_until(lambda: not r38b.running(), 10) and "ja-JP" in r38b.status()["status"] and "Chạy lại" in r38b.status()["status"]
           and shop.job(j38b)["status"] == "queued" and g38b.purchases == [],
           "không đổi được ngôn ngữ → máy dừng (lời báo nói lý do + bấm Chạy lại), KHÔNG nhận đơn", (r38b.status(), shop.job(j38b)["status"]))
        # (c) máy có mật mã: tool chỉ đặt English, người phải tự khởi động lại → máy dừng, không nhận đơn; lời báo nói «Chạy lại», ngôn ngữ không lặp
        iphonesetup.ensure_english = lambda nav, udid, abort=None, log=print, keep=("en",): {
            "ok": False, "changed": True, "restart": True,
            "msg": "đã đặt English nhưng iPhone có mật mã nên tool không tự khởi động lại — khởi động lại iPhone, mở khoá, bấm «Mount»"}
        g38c = FakeGame(accounts())
        r38c = rig(g38c)
        r38c.nav.e.udid = "ab-38c"
        r38c.nav.e.language = lambda: "zh-Hans-CN"
        r38c.start()
        st38c = r38c.status().get("status", "") if wait_until(lambda: not r38c.running(), 10) else ""
        ok("mật mã" in st38c and "Chạy lại" in st38c and st38c.count("zh-Hans-CN") == 1 and "nút này" not in st38c and shop.job(j38b)["status"] == "queued",
           "máy có mật mã (không tự khởi động lại được) → dừng, không nhận đơn; lời báo bảo «Chạy lại», không lặp ngôn ngữ", st38c)
        # (e) lockdown đọc «en» nhưng máy còn mang dấu «đã đặt English, CHƯA khởi động lại» → vẫn phải đưa về English (khởi động lại), không nhận đơn
        iphonesetup.restart_pending = lambda udid: True
        iphonesetup.ensure_english = broken
        calls38.clear()
        g38e = FakeGame(accounts())
        r38e = rig(g38e)
        r38e.nav.e.udid = "ab-38e"
        r38e.nav.e.language = lambda: "en"
        r38e.start()
        st38e = r38e.status().get("status", "") if wait_until(lambda: not r38e.running(), 10) else ""
        ok(calls38 == [("broken", "ab-38e")] and "chưa khởi động lại" in st38e and shop.job(j38b)["status"] == "queued",
           "đã ĐẶT English mà chưa khởi động lại (lockdown đọc «en») → KHÔNG coi là xong: đưa về English trước, hỏng thì dừng", (calls38, st38e))
        iphonesetup.restart_pending = lambda udid: False
        # (f) bấm «Dừng» (không phải «Dừng ngay») lúc đang chờ iPhone khởi động lại → dừng được ngay
        waiting38 = []

        def slow(nav, udid, abort=None, log=print, keep=("en",)):
            waiting38.append(True)
            end = time.time() + 30
            while time.time() < end:
                if abort and abort():
                    raise stepexec.Aborted()
                time.sleep(0.05)
            return {"ok": True, "changed": True, "restart": False, "msg": "x"}
        iphonesetup.ensure_english = slow
        g38f = FakeGame(accounts())
        r38f = rig(g38f)
        r38f.nav.e.udid = "ab-38f"
        r38f.nav.e.language = lambda: "vi-VN"
        r38f.start()
        wait_until(lambda: waiting38, 10)
        t38 = time.time()
        r38f.runner.stop_machine(r38f.name, False)
        ok(wait_until(lambda: not r38f.running(), 8) and time.time() - t38 < 8 and shop.job(j38b)["status"] == "queued",
           "bấm «Dừng» lúc đang chờ iPhone khởi động lại → máy dừng ngay (trước đây chỉ «Dừng ngay» mới ngắt được), không nhận đơn", time.time() - t38)
        shop.move_to_manual(j38b)
        # (d) đã English («en-VN») → nhận đơn như cũ; không đọc được ngôn ngữ → thử lại, hụt 3 lần liền thì dừng (KHÔNG cho qua cả lượt chạy)
        calls38.clear()
        iphonesetup.ensure_english = broken
        g38d = FakeGame(accounts())
        r38d = rig(g38d)
        r38d.nav.e.udid = "ab-38d"
        r38d.nav.e.language = lambda: "en-VN"
        j38d = shop.create_order("T-038d", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        r38d.start()
        job = shop.wait_job(j38d, ("done", "failed", "review"), 60)
        ok(job["status"] == "done" and calls38 == [], "ngôn ngữ «en-VN», không mang dấu → không đổi gì, nhận đơn bình thường", (job["status"], calls38))
        r38d.stop()
        reads38 = []
        g38u = FakeGame(accounts())
        r38u = rig(g38u)
        r38u.nav.e.udid = "ab-38u"
        r38u.nav.e.language = lambda: (reads38.append(1), "")[1]
        j38u = shop.create_order("T-038u", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        r38u.start()
        st38u = r38u.status().get("status", "") if wait_until(lambda: not r38u.running(), 15) else ""
        ok(len(reads38) == 3 and "không đọc được ngôn ngữ" in st38u and shop.job(j38u)["status"] == "queued" and calls38 == [],
           "không đọc được ngôn ngữ → thử lại; hụt 3 lần liền thì dừng, KHÔNG nhận đơn (trước đây một lần hụt là cho qua cả lượt chạy)", (len(reads38), st38u))
        shop.move_to_manual(j38u)
    finally:
        iphonesetup.ensure_english, iphonesetup.restart_pending = saved_ee, saved_rp

    print("\n== 39. Bước CHỐT trước khi gõ email của khách: trang đăng nhập khác kịch bản → dừng máy ngay, chưa gõ gì ==")
    guard_login = [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3},
                   {"type": "wait_text", "text": "Login", "timeout": 1}, {"type": "tap_text", "text": "Đăng nhập"},
                   {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"},
                   {"type": "key", "name": "enter"}]
    g39 = FakeGame(accounts())
    r39 = rig(g39, local_steps={"login": guard_login})
    j39 = shop.create_order("T-039", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r39.start()
    job = shop.wait_job(j39, ("done", "failed", "review"), 60)
    ok(job["status"] == "failed" and "Login" in (job["message"] or "") and not any("a@test.vn" in k for k in g39.keylog) and g39.purchases == [],
       "màn đăng nhập không có chữ «Login» (trang tiếng khác) → đơn dừng ở bước chốt, CHƯA gõ email / mật khẩu của khách, không mua",
       (job["status"], job["message"], g39.keylog))
    # máy DỪNG NGAY ở đơn đầu (không đợi MAX_FAULTS = 2), không giữ chờ đối soát (chưa gõ gì của khách), lời dừng bảo xem máy — không nhắc «Setup»
    j39b = shop.create_order("T-039b", "b@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    st39 = r39.status().get("status", "") if wait_until(lambda: not r39.running(), 15) else ""
    time.sleep(1.0)
    ok(not r39.running() and "khác kịch bản" in st39 and "xem ảnh lỗi / màn hình máy rồi bấm Chạy lại" in st39 and "Setup" not in st39 and "DỪNG" in st39 and not r39.runner.hold_reason(r39.name)
       and shop.job(j39b)["status"] == "queued" and not any("b@test.vn" in k for k in g39.keylog),
       "bước chốt hỏng khi ĐÚNG là trang đăng nhập → máy dừng ngay ở đơn đầu, lời bảo xem ảnh lỗi / màn hình máy (không nhắc «Setup»), KHÔNG giữ máy, đơn sau không bị nhận",
       (r39.running(), st39, r39.runner.hold_reason(r39.name), shop.job(j39b)["status"]))
    r39.stop()
    shop.move_to_manual(j39b)
    # đối chứng: bước chờ chữ hỏng khi màn hình KHÔNG phải trang đăng nhập (trang chưa tải / popup che) → lỗi thường, máy chạy tiếp tới MAX_FAULTS
    off_login = [{"type": "home"}, {"type": "wait_text", "text": "Chưa-hiện", "timeout": 1}, {"type": "launch", "app": "efootball"},
                 {"type": "wait_text", "text": "Konami ID", "timeout": 3}, {"type": "tap_text", "text": "Đăng nhập"},
                 {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"},
                 {"type": "key", "name": "enter"}]
    g39c = FakeGame(accounts())
    r39c = rig(g39c, local_steps={"login": off_login})
    j39c = shop.create_order("T-039c", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    j39d = shop.create_order("T-039d", "b@test.vn", "PassB#2", [{"code": "coin_1050", "qty": 1}])
    r39c.start()
    shop.wait_job(j39c, ("done", "failed", "review"), 60)
    wait_until(lambda: not r39c.running(), 15)
    st39c = r39c.status().get("status", "")
    m39c = shop.job(j39c)["message"] or ""
    ok(shop.job(j39c)["status"] == "failed" and "Chưa-hiện" in m39c and "khác kịch bản" not in m39c and "xem ảnh lỗi" not in st39c,
       "bước chờ chữ hỏng NGOÀI trang đăng nhập → lỗi thường (đơn failed, máy KHÔNG dừng ngay kiểu bước chốt; tính vào MAX_FAULTS như cũ)",
       (shop.job(j39c)["status"], m39c, st39c))
    r39c.stop()
    if shop.job(j39d)["status"] == "queued":
        shop.move_to_manual(j39d)
    # bước chờ chữ SỚM hơn bước chốt (vd «E-mail address» khi trang tải chậm) hỏng NGAY TRÊN trang đăng nhập → lỗi thường, không dừng ngay kiểu bước chốt
    early = [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3},
             {"type": "wait_text", "text": "Tải-chậm", "timeout": 1}, {"type": "wait_text", "text": "Konami ID", "timeout": 1},
             {"type": "tap_text", "text": "Đăng nhập"}, {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"},
             {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}]
    ok(jobflow.guard_step(early, jobflow.credential_gate(early)) == 3 and jobflow.guard_step(guard_login, jobflow.credential_gate(guard_login)) == 2
       and jobflow.guard_step([{"type": "type", "text": "{{username}}"}], 0) is None,
       "bước chốt = bước chờ / kiểm chữ CUỐI CÙNG trước bước gõ tài khoản (không có thì None)")
    g39e = FakeGame(accounts())
    r39e = rig(g39e, local_steps={"login": early})
    j39e = shop.create_order("T-039e", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r39e.start()
    shop.wait_job(j39e, ("done", "failed", "review"), 60)
    time.sleep(1.0)
    st39e = r39e.status().get("status", "")
    m39e = shop.job(j39e)["message"] or ""
    ok(shop.job(j39e)["status"] == "failed" and "Tải-chậm" in m39e and "khác kịch bản" not in m39e and "xem ảnh lỗi" not in st39e
       and not any("a@test.vn" in k for k in g39e.keylog),
       "bước chờ chữ SỚM (không phải bước chốt) hỏng trên trang đăng nhập → lỗi thường, KHÔNG dừng ngay kiểu bước chốt, chưa gõ gì của khách",
       (shop.job(j39e)["status"], m39e, st39e))
    r39e.stop()
    o39 = jobflow.Outcome("failed", "x", setup=True)
    ok(jobflow.Outcome.from_dict(o39.to_dict()).setup is True and jobflow.Outcome.from_dict({"result": "failed"}).setup is False,
       "cờ «cần Setup» đi qua sổ đơn (to_dict / from_dict); sổ đời cũ không có cờ → False")

    print("\n== 40. OTP hết hạn → đăng nhập LẠI lấy mã mới; số lần xin tối đa theo web nạp (máy phụ 2026-12-20: «session has expired») ==")
    # Cả phần này chạy với web nạp CHƯA có «chờ khách» (không `features`): tool phải làm ĐÚNG như trước. Web bản mới (tạm dừng chờ khách
    # thay cho tự đăng nhập lại khi khách không kịp nhập mã / hết lượt xin mã): phần 41.
    shop.features = ()
    OTP3 = {"enabled": True, "timeout": 30, "max_requests": 3, "hint": ""}
    shop.add_game("game-otp3", "Game OTP ba lần", RULES, OTP3, packages=[COIN])
    shop.add_game("game-otp3r", "Game OTP ba lần (khai luật hết phiên)", RULES + [{"when": "otp_expired", "value": "start over from the beginning"}],
                  OTP3, packages=[COIN])
    one40 = [{"code": "coin_1050", "qty": 1}]
    CODES40 = ("111222", "333444", "555666")

    def acc40():
        a = accounts()
        a["otp@test.vn"].update(otp=CODES40[0], otp_codes=list(CODES40))     # game gửi mã MỚI mỗi lần đăng nhập
        return a

    def customer40(h, plan, late=0.0):
        """Khách theo kịch bản: plan[lần xin] = mã sẽ nhập, hoặc None = không nhập → dời đồng hồ web nạp qua hạn 30 giây của lần xin đó."""
        def run():
            done, end = 0, time.time() + 120
            while time.time() < end:
                j = shop.job(h)
                if j["status"] in ("done", "failed", "review", "manual"):
                    return
                seq = j["otp"]["seq"]
                if j["status"] == "need_otp" and j["otp"]["state"] == "waiting" and seq > done:
                    if late:
                        time.sleep(late)
                    if plan.get(seq) is None:
                        shop.shift += 31
                    else:
                        shop.submit_otp(h, plan[seq])
                    done = seq
                time.sleep(0.1)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def logins(g):
        return g.keylog.count("otp@test.vn")

    def fault_of(r, ref):
        """Cờ «lỗi máy» của kết quả đơn `ref` trong sổ đơn của máy (None = chưa ghi)."""
        try:
            rows = [json.loads(x) for x in open(os.path.join(r.jdir, "api_journal.jsonl"), encoding="utf-8") if x.strip()]
        except OSError:
            return None
        hit = [x for x in rows if x.get("ref") == ref and "fault" in x]
        return hit[-1]["fault"] if hit else None

    # (a) khách KHÔNG kịp nhập trong hạn của web → tool đăng nhập lại (game gửi mã mới) → xin lần 2 → khách nhập mã MỚI → hoàn tất
    g40a = FakeGame(acc40())
    r40a = rig(g40a, pool="game-otp3")
    j40a = shop.create_order("T-040a", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
    customer40(j40a, {1: None, 2: CODES40[1]})
    r40a.start()
    job = shop.wait_job(j40a, ("done", "failed", "review"), 90)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and logins(g40a) == 2 and g40a.purchases == [("otp@test.vn", "coin_1050")]
       and "đăng nhập lại để lấy mã mới" in r40a.text(),
       "khách không kịp nhập mã trong hạn của web → tool đăng nhập LẠI (2 lần đăng nhập), xin mã lần 2, khách nhập mã mới → hoàn tất, mua đúng 1 gói",
       (job["status"], job["message"], job["otp"]["seq"], logins(g40a), g40a.purchases))
    k40a = [i["kind"] for i in job["images"]]
    ok(k40a == ["screenshot", "screenshot", "bill"] and CODES40[0] not in g40a.keylog,
       "mỗi lần xin mã có một ảnh trang nhập mã (trang mới sau khi đăng nhập lại); mã của lần hết hạn không hề được gõ", (k40a, g40a.keylog[-6:]))
    log40a = " ".join(m for _, m in shop.order_log(j40a))
    ok("otp_relogin" in log40a,
       "web nạp ghi nhận giai đoạn «otp_relogin» trong lúc tool đăng nhập lại (đang chờ mã quá hạn vẫn nhận được tiến độ này)", log40a[-300:])
    r40a.stop()

    # (b) khách nhập mã TRONG hạn của web nhưng phiên trang nhập mã của GAME đã hết → trang báo «session has expired» → KHÔNG tính lỗi máy:
    #     đăng nhập lại, xin mã mới (luật mặc định của tool — pool không khai «otp_expired»)
    g40b = FakeGame(acc40(), otp_ttl=0.5)
    r40b = rig(g40b, pool="game-otp3")
    r40b.runner.MAX_FAULTS = 1                       # nếu tool coi đây là lỗi máy thì máy dừng ngay
    j40b = shop.create_order("T-040b", "otp@test.vn", "PassB#2", one40, pool="game-otp3")

    def fast_second():                               # lần đăng nhập thứ hai: phiên không hết nữa (khách nhập kịp)
        wait_until(lambda: g40b.otp_shown >= 2, 60)
        g40b.behavior["otp_ttl"] = 0
    threading.Thread(target=fast_second, daemon=True).start()
    customer40(j40b, {1: CODES40[0], 2: CODES40[1]}, late=1.2)
    r40b.start()
    job = shop.wait_job(j40b, ("done", "failed", "review"), 90)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and logins(g40b) == 2 and g40b.purchases == [("otp@test.vn", "coin_1050")]
       and g40b.keylog.count(CODES40[0]) == 1 and "phiên đã hết hạn" in r40b.text() and r40b.running(),
       "mã tới khi phiên nhập mã của game đã hết → trang «session has expired» → đăng nhập lại + xin mã mới → hoàn tất (trước đây: «không xác định "
       "được kết quả sau khi nhập OTP», tính lỗi máy)", (job["status"], job["message"], job["otp"]["seq"], logins(g40b), r40b.running()))
    r40b.stop()

    # (b2) pool KHAI luật «otp_expired» riêng → dùng luật của pool
    g40r = FakeGame(acc40(), otp_ttl=0.5)
    r40r = rig(g40r, pool="game-otp3r")
    j40r = shop.create_order("T-040r", "otp@test.vn", "PassB#2", one40, pool="game-otp3r")

    def fast_second_r():
        wait_until(lambda: g40r.otp_shown >= 2, 60)
        g40r.behavior["otp_ttl"] = 0
    threading.Thread(target=fast_second_r, daemon=True).start()
    customer40(j40r, {1: CODES40[0], 2: CODES40[1]}, late=1.2)
    r40r.start()
    job = shop.wait_job(j40r, ("done", "failed", "review"), 90)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2, "pool khai luật «otp_expired» riêng → vẫn nhận ra trang hết phiên", (job["status"], job["message"]))
    r40r.stop()
    expired = lambda rules: [x["value"] for x in jobflow.with_default_rules(rules) if x["when"] == "otp_expired"]
    ok(expired([{"when": "otp_expired", "value": "x"}]) == ["x"] and expired([]) == expired(None) == [jobflow.OTP_EXPIRED_DEFAULT],
       "luật «otp_expired»: pool đã khai thì giữ nguyên, chưa khai thì tool thêm luật mặc định")

    # (c) ba lần xin đều hết hạn → dừng với «hết số lần xin OTP», KHÔNG phải lỗi máy; không đăng nhập lại lần thứ ba cho uổng (web đã cho biết tối đa 3)
    g40c = FakeGame(acc40())
    r40c = rig(g40c, pool="game-otp3")
    r40c.runner.MAX_FAULTS = 1
    j40c = shop.create_order("T-040c", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
    customer40(j40c, {})
    r40c.start()
    job = shop.wait_job(j40c, ("done", "failed", "review"), 120)
    time.sleep(1.0)
    ok(job["status"] == "failed" and "Hết số lần xin OTP" in (job["message"] or "") and job["otp"]["seq"] == 3 and logins(g40c) == 3
       and g40c.purchases == [] and fault_of(r40c, "T-040c") is False,
       "3 lần xin đều hết hạn → đơn thất bại «Hết số lần xin OTP» (không mua gì), đăng nhập đúng 3 lần (không đăng nhập lại lần thứ tư), "
       "KHÔNG tính lỗi máy", (job["status"], job["message"], job["otp"]["seq"], logins(g40c), fault_of(r40c, "T-040c")))
    r40c.stop()

    # (c2) web nạp bản CŨ (không cho biết số lần tối đa, không ghi «otp_relogin»): vẫn đúng — web tự chặn bằng «otp_limit»
    shop.legacy_otp = True
    try:
        g40o = FakeGame(acc40())
        r40o = rig(g40o, pool="game-otp3")
        r40o.runner.MAX_FAULTS = 1
        j40o = shop.create_order("T-040o", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
        customer40(j40o, {1: None, 2: None, 3: None})
        r40o.start()
        job = shop.wait_job(j40o, ("done", "failed", "review"), 150)
        time.sleep(0.6)
        ok(job["status"] == "failed" and "Hết số lần xin OTP" in (job["message"] or "") and job["otp"]["seq"] == 3 and g40o.purchases == []
           and fault_of(r40o, "T-040o") is False and logins(g40o) == 4,
           "web nạp bản cũ (không cho biết số lần tối đa): tool đăng nhập lại thêm một lần rồi web chặn «otp_limit» → «Hết số lần xin OTP», "
           "không lỗi máy, không mua gì", (job["status"], job["message"], job["otp"]["seq"], logins(g40o), fault_of(r40o, "T-040o")))
        r40o.stop()
    finally:
        shop.legacy_otp = False

    # (d) đăng nhập lại mà lần này game KHÔNG đòi mã nữa → vào thẳng, nạp bình thường
    g40d = FakeGame(acc40(), otp_once=True)
    r40d = rig(g40d, pool="game-otp3")
    j40d = shop.create_order("T-040d", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
    customer40(j40d, {1: None})
    r40d.start()
    job = shop.wait_job(j40d, ("done", "failed", "review"), 90)
    ok(job["status"] == "done" and job["otp"]["seq"] == 1 and logins(g40d) == 2 and g40d.purchases == [("otp@test.vn", "coin_1050")],
       "đăng nhập lại mà game không đòi mã nữa → vào thẳng và nạp (chỉ 1 lần xin mã)", (job["status"], job["message"], job["otp"]["seq"], logins(g40d)))
    r40d.stop()

    # (e) đăng nhập lại HỎNG ở bước mở game (đúng các chốt của lần đầu) → đơn dừng với lỗi bước đăng nhập (lỗi máy), không mua gì
    g40e = FakeGame(acc40(), launch_break_after_otp=True)
    r40e = rig(g40e, pool="game-otp3")
    j40e = shop.create_order("T-040e", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
    customer40(j40e, {1: None})
    r40e.start()
    job = shop.wait_job(j40e, ("done", "failed", "review"), 90)
    time.sleep(0.6)
    ok(job["status"] == "failed" and "Lỗi bước đăng nhập" in (job["message"] or "") and logins(g40e) == 1 and g40e.purchases == []
       and fault_of(r40e, "T-040e") is True,
       "đăng nhập lại hỏng trước khi gõ tài khoản → «Lỗi bước đăng nhập» (lỗi máy), tài khoản khách chỉ được gõ 1 lần, không mua gì",
       (job["status"], job["message"], logins(g40e), fault_of(r40e, "T-040e")))
    r40e.stop()

    # (f) trang nhập mã đã báo hết phiên TRƯỚC khi mã tới (bước «Nhập OTP» đầu tiên chờ trang nhập mã → hỏng) → vẫn là «hết hạn», không phải lỗi máy
    otp_steps = [{"type": "wait_text", "text": "mã xác minh", "timeout": 1}, {"type": "type", "text": "{{otp}}"}, {"type": "key", "name": "enter"}]
    g40f = FakeGame(acc40(), otp_ttl=0.5, otp_ttl_auto=True)
    r40f = rig(g40f, pool="game-otp3", local_steps={"otp": otp_steps})
    r40f.runner.MAX_FAULTS = 1
    j40f = shop.create_order("T-040f", "otp@test.vn", "PassB#2", one40, pool="game-otp3")

    def fast_second_f():
        wait_until(lambda: g40f.otp_shown >= 2, 60)
        g40f.behavior["otp_ttl"] = 0
    threading.Thread(target=fast_second_f, daemon=True).start()
    customer40(j40f, {1: CODES40[0], 2: CODES40[1]}, late=1.5)
    r40f.start()
    job = shop.wait_job(j40f, ("done", "failed", "review"), 90)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and CODES40[0] not in g40f.keylog and r40f.running(),
       "trang đã báo hết phiên trước khi mã tới → không gõ mã cũ, đăng nhập lại + xin mã mới → hoàn tất (không tính lỗi máy)",
       (job["status"], job["message"], job["otp"]["seq"], r40f.running()))
    r40f.stop()

    # (g) mã tới MUỘN đúng ở lần xin cuối (lần 3/3): trang báo hết phiên → hết lượt → «Hết số lần xin OTP», không đăng nhập lại lần thứ tư, không lỗi máy
    g40g = FakeGame(acc40(), otp_ttl=0.5)
    r40g = rig(g40g, pool="game-otp3")
    j40g = shop.create_order("T-040g", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
    customer40(j40g, {1: None, 2: None, 3: CODES40[2]}, late=1.2)
    r40g.start()
    job = shop.wait_job(j40g, ("done", "failed", "review"), 150)
    time.sleep(1.0)
    ok(job["status"] == "failed" and "Hết số lần xin OTP" in (job["message"] or "") and job["otp"]["seq"] == 3 and logins(g40g) == 3
       and g40g.purchases == [] and fault_of(r40g, "T-040g") is False,
       "mã tới muộn ở lần xin cuối (trang báo hết phiên) → «Hết số lần xin OTP», không đăng nhập lại nữa, không tính lỗi máy",
       (job["status"], job["message"], job["otp"]["seq"], logins(g40g), fault_of(r40g, "T-040g")))
    r40g.stop()

    # (h) mã SAI (lần 1) → xin lại; lần 2 khách không kịp → đăng nhập lại; lần 3 khách nhập mã MỚI → hoàn tất
    g40h = FakeGame(acc40())
    r40h = rig(g40h, pool="game-otp3")
    j40h = shop.create_order("T-040h", "otp@test.vn", "PassB#2", one40, pool="game-otp3")
    customer40(j40h, {1: "000999", 2: None, 3: CODES40[1]})
    r40h.start()
    job = shop.wait_job(j40h, ("done", "failed", "review"), 120)
    ok(job["status"] == "done" and job["otp"]["seq"] == 3 and logins(g40h) == 2 and g40h.purchases == [("otp@test.vn", "coin_1050")],
       "mã sai → xin lại → hết hạn → đăng nhập lại → mã mới đúng → hoàn tất (3 lần xin, 2 lần đăng nhập)",
       (job["status"], job["message"], job["otp"]["seq"], logins(g40h)))
    r40h.stop()
    shop.features = BASE_FEATURES

    otp_page_tests(shop, rig)
    once_refund_tests(shop, rig)
    evidence_tests(shop, rig)
    before_buy_tests(shop, rig)
    old_box_buy_tests(shop, rig)
    login_retry_tests(shop, rig)
    two_language_tests(shop, rig)
    money_mark_tests(shop, rig)
    reuse_tests(shop, rig)
    usb_heal_tests(shop, rig)

    if OLD_SHOP:
        print("\n== 41. «Chờ khách» — BỎ QUA (chạy với web nạp chưa có «chờ khách», --old-shop) ==")
        print("\n== 48. «Kẹt sau đăng nhập» — BỎ QUA phần treo (web nạp chưa có «login_hold», --old-shop) ==")
        ok(not shop.hold_calls and not [c for c in shop.job_calls if str(c.get("what") or "").startswith("hold")],
           "web nạp bản cũ: tool KHÔNG BAO GIỜ gọi API treo (mọi lỗi sau đăng nhập báo như cũ)", shop.hold_calls[:3])
    else:
        wait_tests(shop, rig)
        login_hold_tests(shop, rig)

    # phần 50: tệp dữ liệu (ví / sổ đơn / nhóm) đọc / ghi hỏng trong luồng nhận đơn. SAU phần 48: có ca dựng sẵn đơn TREO trong sổ, nên web bản cũ
    # cũng nhận lời «hold» — không được lẫn vào phép kiểm «web bản cũ không bao giờ bị gọi API treo» ở trên
    import order_faults
    for x in rigs:
        if x.running():
            x.stop(force=True, wait=5)
    shop.move_all_queued_to_manual()
    order_faults.run(globals(), shop, rig)
    import order_loop_faults
    for x in rigs:
        if x.running():
            x.stop(force=True, wait=5)
    shop.move_all_queued_to_manual()
    order_loop_faults.run(globals(), shop, rig, rigs)
    import order_unsure_faults
    for x in rigs:
        if x.running():
            x.stop(force=True, wait=5)
    shop.move_all_queued_to_manual()
    order_unsure_faults.run(globals(), shop, rig, rigs)
    import order_unhold_faults
    for x in rigs:
        if x.running():
            x.stop(force=True, wait=5)
    shop.move_all_queued_to_manual()
    order_unhold_faults.run(globals(), shop, rig, rigs)
    import order_merge_faults
    for x in rigs:
        if x.running():
            x.stop(force=True, wait=5)
    shop.move_all_queued_to_manual()
    order_merge_faults.run(globals(), shop, rig, rigs)

    print("\n== 16. Bí mật không lọt vào nhật ký ==")
    everything = " ".join(x.text() for x in rigs)
    leaked = [s for s in ("PassA#1", "PassB#2", "PassC#3", "SaiMatKhau", "654321", "111111", "111222", "333444", "555666", "000999",
                          "PassW#4", "MoiMatKhau#41", "414141", "424242", "434343") if s in everything]
    ok(not leaked, "mật khẩu / OTP không xuất hiện trong nhật ký tool", leaked)
    shown = stepexec.describe({"type": "type", "text": "{{password}}"}, {"password": "PassA#1"})
    ok(shown == "Gõ «{{password}}»" and stepexec.describe({"type": "tap_text", "text": "{{package.ocr_text}}"}, {"package.ocr_text": "1050"}) == "Tap chữ «1050»",
       "mô tả bước chỉ ghi TÊN biến bí mật, riêng thông tin gói thì hiện giá trị", shown)
    jl = open(os.path.join(rigs[0].jdir, "api_journal.jsonl"), encoding="utf-8").read()
    ok("T-001" in jl and "PassA#1" not in jl, "sổ lịch sử đơn có ghi đơn, không chứa mật khẩu")


def once_refund_tests(shop, rig):
    """Web nạp có «unavailable_refund» (chủ dự án chốt 2026-12-21: «mua phần còn, hoàn gói Sale»): gói «1 lần» tài khoản đã mua trước đó được
    BỎ QUA (kết quả gói unavailable — web hoàn gói đó), các gói còn lại mua như thường; chỉ khi CHỨNG MINH được ô gói không có."""
    print("\n== 43. Gói «1 lần» đã mua + web «unavailable_refund»: bỏ qua gói đó, mua phần còn; không chắc → lỗi máy, không mua gì ==")
    marks = [{"when": "list_start", "value": "Đầu danh sách"}, {"when": "list_end", "value": "Cuối danh sách"}]
    shop.add_game("game-once", "Game gói 1 lần", RULES + marks, OTP_CFG, packages=[
        COIN, {"code": "starter", "name": "Gói Khởi đầu", "ocr_text": "Khởi đầu", "price_text": "25.000", "limit_type": "once"}])
    # bước bấm gói TÌM THEO Ô + LƯỚT danh sách (như kịch bản eFootball): lướt tới cả hai đầu mà không thấy = chứng minh ô gói không có
    scroll_buy = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "scroll": "left", "scrolls": 2},
                               {"type": "tap_text", "text": "Mua ngay"}]}
    new_web = tuple(BASE_FEATURES) + (fake_shop.UNAVAILABLE_REFUND,)

    def run(ref, items, features, steps=scroll_buy, owned=True, pool="game-once", **beh):
        # mỗi ca một tài khoản game riêng (web nạp giả nhớ gói «1 lần» đã đặt theo tài khoản — ca sau không được dùng lại tài khoản ca trước)
        shop.features = features
        try:
            user = ref.lower() + "@test.vn"
            accs = accounts()
            accs[user] = {"password": "PassX#1", "otp": None, "owned": {"starter"} if owned else set()}
            g = FakeGame(accs, **beh)
            g.case_user = user
            r = rig(g, local_steps=steps, pool=pool)
            h = shop.create_order(ref, user, "PassX#1", items, pool=pool)
            r.start()
            job = shop.wait_job(h, ("done", "failed", "review"), 60)
            r.stop()
            return g, r, job, h
        finally:
            shop.features = BASE_FEATURES
    res = lambda job: [(x["code"], x["qty_done"], x["status"]) for x in (job.get("result") or [])]
    # (a) gói 1 lần đã mua đứng TRƯỚC gói thường
    g, r, job, h = run("T-043a", [{"code": "starter", "qty": 1}, {"code": "coin_1050", "qty": 2}], new_web, scroll_shop=True)
    ok(job["status"] == "done" and g.purchases == [(g.case_user, "coin_1050")] * 2 and res(job) == [("starter", 0, "unavailable"), ("coin_1050", 2, "done")],
       "gói «1 lần» đã mua đứng TRƯỚC gói thường → bỏ qua gói đó, mua đủ gói thường → done (gói 1 lần: unavailable)", (job["status"], job["message"], res(job), g.purchases))
    ok("bỏ 1 gói" in (job["message"] or "") and "BỎ QUA" in r.text(), "lời kết quả + nhật ký máy ghi rõ gói bị bỏ qua", (job["message"], r.text()[-300:]))
    # (b) đứng SAU gói thường
    g, r, job, h = run("T-043b", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web, scroll_shop=True)
    ok(job["status"] == "done" and g.purchases == [(g.case_user, "coin_1050")] and res(job) == [("coin_1050", 1, "done"), ("starter", 0, "unavailable")],
       "gói «1 lần» đã mua đứng SAU gói thường → kiểm TRƯỚC khi mua gì, bỏ qua nó, mua gói thường → done", (job["status"], job["message"], res(job)))
    # (c) mọi gói đều là gói 1 lần đã mua → thất bại kèm lý do «unavailable» → web huỷ + hoàn; không mua gì
    g, r, job, h = run("T-043c", [{"code": "starter", "qty": 1}], new_web, scroll_shop=True)
    row = shop.job_row(h)
    ok(job["status"] == "failed" and row["end_reason"] == "unavailable" and shop.order_status(h) == "cancelled" and shop.refunded(h) == 1 and g.purchases == [],
       "mọi gói đều đã mua → failed + lý do unavailable → web huỷ + hoàn ĐÚNG một lần; không mua gì", (job["status"], row.get("end_reason"), job["message"]))
    # (c2) lướt mà màn hình KHÔNG đổi (cú lướt không ăn / hộp thoại che — danh sách tĩnh) → không chứng minh được đã lướt hết → lỗi máy
    g, r, job, h = run("T-043c2", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web)
    ok(job["status"] == "failed" and g.purchases == [] and "không chứng minh" in (job["message"] or "") and not shop.job_row(h)["end_reason"]
       and shop.refunded(h) == 0 and any(x[0] == "swipe" for x in g.gestures),
       "lướt mà danh sách không trượt (màn hình không đổi) → KHÔNG coi là đã lướt hết: lỗi máy, không mua gì, không hoàn", (job["status"], job["message"]))
    # (c3) pool CHƯA khai đủ chữ mốc đầu + cuối danh sách (eFootball hiện tại) → KHÔNG thể chứng minh → web có tính năng mà vẫn chạy Y NHƯ WEB CŨ
    #      (không kiểm trước, mua gói thường, tới gói 1 lần hết thì dừng như trước) — không lỗi máy, máy không tự dừng vì đếm lỗi máy
    def fault_of(r, ref):
        try:
            rows = [json.loads(x) for x in open(os.path.join(r.jdir, "api_journal.jsonl"), encoding="utf-8") if x.strip()]
        except OSError:
            return None
        hit = [x for x in rows if x.get("ref") == ref and "fault" in x]
        return hit[-1]["fault"] if hit else None
    shop.add_game("game-once-nomark", "Game gói 1 lần (chưa khai mốc)", RULES, OTP_CFG, packages=[
        COIN, {"code": "starter", "name": "Gói Khởi đầu", "ocr_text": "Khởi đầu", "price_text": "25.000", "limit_type": "once"}])
    shop.add_game("game-once-start", "Game gói 1 lần (chỉ khai mốc đầu)", RULES + marks[:1], OTP_CFG, packages=[
        COIN, {"code": "starter", "name": "Gói Khởi đầu", "ocr_text": "Khởi đầu", "price_text": "25.000", "limit_type": "once"}])
    for ref, pool in (("T-043c3", "game-once-nomark"), ("T-043c5", "game-once-start")):
        g, r, job, h = run(ref, [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web, pool=pool, scroll_shop=True)
        ok(job["status"] == "review" and "1/2" in (job["message"] or "") and g.purchases == [(g.case_user, "coin_1050")]
           and res(job) == [("coin_1050", 1, "done"), ("starter", 0, "unavailable")] and shop.refunded(h) == 0 and fault_of(r, ref) is False,
           "[%s] web có «unavailable_refund» nhưng pool chưa khai đủ mốc đầu + cuối danh sách → Y NHƯ web cũ (mua gói thường, gói 1 lần hết → "
           "1/2 đối soát), KHÔNG lỗi máy, không hoàn" % pool, (job["status"], job["message"], res(job), fault_of(r, ref)))
    g, r, job, h = run("T-043c6", [{"code": "starter", "qty": 1}], new_web, pool="game-once-nomark", scroll_shop=True)
    ok(job["status"] == "failed" and res(job) == [("starter", 0, "unavailable")] and fault_of(r, "T-043c6") is False and shop.refunded(h) == 0
       and not shop.job_row(h)["end_reason"],
       "…đơn chỉ có gói 1 lần đã mua (pool chưa khai mốc) → như web cũ: failed «gói đã mua», không lỗi máy, không hoàn tự động",
       (job["status"], job["message"], fault_of(r, "T-043c6")))
    # (c4) danh mục: pool có một gói THƯỜNG mà lần lướt không hề thấy (lướt dừng sớm / danh mục lệch) → không chứng minh
    shop.add_game("game-once-gap", "Game gói 1 lần (danh mục có gói chưa thấy)", RULES + marks, OTP_CFG,
                  packages=[COIN, {"code": "starter", "name": "Gói Khởi đầu", "ocr_text": "Khởi đầu", "price_text": "25.000", "limit_type": "once"},
                            {"code": "c5000", "name": "5000 Coins", "ocr_text": "5,000|5000", "price_text": "1.190.000", "limit_type": "multi"}])
    g, r, job, h = run("T-043c4", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web, pool="game-once-gap", scroll_shop=True)
    ok(job["status"] == "failed" and g.purchases == [] and "không chứng minh" in (job["message"] or "") and shop.refunded(h) == 0,
       "pool có gói thường «5,000» chưa từng thấy nguyên ô trong lần lướt → không chứng minh: lỗi máy, không mua gì, không hoàn",
       (job["status"], job["message"]))
    # (d) gói 1 lần CÒN mua được (tài khoản chưa mua) + gói thường → mua cả hai như thường
    g, r, job, h = run("T-043d", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web, owned=False)
    ok(job["status"] == "done" and g.purchases == [(g.case_user, "coin_1050"), (g.case_user, "starter")] and res(job) == [("coin_1050", 1, "done"), ("starter", 1, "done")],
       "gói 1 lần còn «Remaining: 1» → mua đủ cả hai gói", (job["status"], job["message"], res(job)))
    # (e) web CŨ (không có tính năng) → hành vi cũ: mua gói thường, tới gói 1 lần thì dừng cả đơn → nạp 1/2 → đối soát
    g, r, job, h = run("T-043e", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], BASE_FEATURES)
    ok(job["status"] == "review" and "1/2" in (job["message"] or "") and g.purchases == [(g.case_user, "coin_1050")]
       and res(job) == [("coin_1050", 1, "done"), ("starter", 0, "unavailable")],
       "web chưa có «unavailable_refund» → như cũ: mua gói thường, gặp gói 1 lần hết thì dừng (1/2 → đối soát)", (job["status"], job["message"], res(job)))
    # (f) bước bấm gói KHÔNG lướt danh sách → không chứng minh được ô gói không có → lỗi máy, không mua gì (kể cả gói thường)
    g, r, job, h = run("T-043f", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web, steps=None)
    ok(job["status"] == "failed" and g.purchases == [] and "không chứng minh" in (job["message"] or "") and not shop.job_row(h)["end_reason"]
       and shop.refunded(h) == 0,
       "không lướt được hết danh sách → KHÔNG kết luận gói đã mua: lỗi máy, không mua gì, không hoàn", (job["status"], job["message"]))
    # (g) đơn thử 69: ô CÙNG CHỮ gói còn trên màn mà giá khác giá web khai → lệch dữ liệu, không phải «đã mua» → lỗi máy, không mua, không hoàn
    g, r, job, h = run("T-043g", [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}], new_web, owned=False,
                       starter_price="26.000")
    ok(job["status"] == "failed" and g.purchases == [] and "lệch dữ liệu" in (job["message"] or "") and not shop.job_row(h)["end_reason"]
       and shop.refunded(h) == 0,
       "ô «Khởi đầu» còn trên màn mà giá khác web khai → không coi là đã mua: lỗi máy, không mua gì, không hoàn", (job["status"], job["message"]))
    g, r, job, h = run("T-043h", [{"code": "starter", "qty": 1}], BASE_FEATURES, owned=False, starter_price="26.000")
    ok(job["status"] == "failed" and g.purchases == [] and "lệch dữ liệu" in (job["message"] or ""),
       "…cả với web cũ: ô cùng chữ gói còn trên màn → KHÔNG báo «gói đã mua»", (job["status"], job["message"], res(job)))


def evidence_tests(shop, rig):
    """Ảnh bằng chứng của đơn (trường `shot` của bước): chụp NGAY trước khi bước bấm, GỬI sau (sau chặng / sau khi có kết luận mua); lỗi gửi
    không làm hỏng đơn; không cho chụp ở bước gõ / màn Apple ID; không vượt số ảnh tối đa của web."""
    print("\n== 44. Ảnh bằng chứng của đơn (`shot`): đăng nhập / vào game / App Store xác nhận / hoá đơn ==")
    shot_steps = {
        "nav": [{"type": "tap_if", "text": "Trang chủ", "tap": "Cửa hàng", "timeout": 2, "shot": "login"},
                {"type": "wait_text", "text": "eFootball Coins", "timeout": 3, "shot": "game"}],
        "purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "tap_text", "text": "Mua ngay"},
                     {"type": "tap_if", "cases": [{"text": "You're all set", "tap": "OK", "shot": "store"}], "timeout": 3}]}
    events = []

    def recorder(game, fail_kinds=()):
        class RecGW(Gateway):
            def upload_image(self, job_id, seq, kind, data, **kw):
                events.append((kind, len(game.purchases), seq))
                if kind in fail_kinds:
                    raise GatewayError(503, "busy", "web nạp bận (giả lập)")
                return super().upload_image(job_id, seq, kind, data, **kw)
        return RecGW
    g = FakeGame(accounts(), store_alert=True)
    r = rig(g, local_steps=shot_steps, gateway_cls=recorder(g))
    h = shop.create_order("T-044a", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 2}])
    r.start()
    job = shop.wait_job(h, ("done", "failed", "review"))
    r.stop()
    kinds = [im["kind"] for im in job["images"]]
    ev = (lambda k: "error" if OLD_SHOP else k)          # web bản cũ chưa biết loại ảnh mới → «error» (vô hại)
    ok(job["status"] == "done" and kinds == [ev("login"), ev("game"), ev("store"), "bill", ev("store"), "bill"] and len(g.purchases) == 2,
       "đơn 2 lần mua: ảnh đăng nhập → vào game → (xác nhận App Store → hoá đơn) × 2, đúng thứ tự", (job["status"], kinds))
    st = [(k, p) for k, p, _s in events if k == "store"]
    ok(st == [("store", 1), ("store", 2)], "ảnh «store» chụp TRƯỚC khi bấm nhưng chỉ GỬI sau khi lần mua đó đã có kết luận (không gửi giữa bước mua)", events)
    ok("Bỏ ảnh" not in r.text(), "không bỏ ảnh nào khi còn chỗ")
    # lỗi gửi ảnh bằng chứng → đơn vẫn xong, bill vẫn gửi
    del events[:]
    g2 = FakeGame(accounts(), store_alert=True)
    r2 = rig(g2, local_steps=shot_steps, gateway_cls=recorder(g2, fail_kinds=("login", "game", "store")))
    h2 = shop.create_order("T-044b", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r2.start()
    job = shop.wait_job(h2, ("done", "failed", "review"))
    r2.stop()
    ok(job["status"] == "done" and [im["kind"] for im in job["images"]] == ["bill"] and len(g2.purchases) == 1,
       "web nạp lỗi khi nhận ảnh bằng chứng → đơn vẫn hoàn tất, hoá đơn vẫn gửi (mỗi ảnh bằng chứng thử MỘT lần)", (job["status"], job["images"], events))
    # `shot` ở chỗ không được → từ chối cấu hình TRƯỚC khi đăng nhập (không gõ gì của khách)
    bad = [({"type": "type", "text": "{{password}}", "shot": "login"}, "Gõ chữ"),
           ({"type": "tap_text", "text": "Sign In", "shot": "store"}, "sign in"),
           ({"type": "wait_text", "text": "Sign in with Apple ID|Enter the password for", "shot": "store"}, "apple id"),
           ({"type": "tap_text", "text": "Password", "shot": "x"}, "password"),
           ({"type": "tap_if", "cases": [{"text": "Require password for", "tap": "Always Require", "shot": "store"}]}, "password"),
           ({"type": "tap", "x": 1, "y": 2, "shot": "Bill!"}, "không hợp lệ"),
           ({"type": "tap", "x": 1, "y": 2, "shot": "store", "_phase": "purchase"}, "giai đoạn mua"),
           ({"type": "key", "name": "enter", "shot": "store", "_phase": "after"}, "giai đoạn mua"),
           ({"type": "tap_if", "cases": [{"text": "Apple Account", "tap": "Hủy", "shot": "store"}], "_phase": "purchase"}, "thành công"),
           ({"type": "tap_if", "cases": [{"text": "Touch ID", "tap": "Hủy", "shot": "store"}], "_phase": "purchase"}, "thành công"),
           ({"type": "tap_if", "cases": [{"text": "Đăng nhập", "tap": "Hủy", "shot": "store"}], "_phase": "purchase"}, "thành công"),
           ({"type": "tap_if", "cases": [{"text": "Touch ID", "tap": "Hủy", "shot": "x"}], "_phase": "nav"}, "touch id"),
           ({"type": "wait_text", "text": "Confirm", "shot": "store", "_phase": "purchase"}, "thành công"),
           ({"type": "tap_text", "text": "Buy|Mua", "shot": "store", "_phase": "purchase"}, "thành công"),
           ({"type": "tap_if", "cases": [{"text": "Double Click to Pay", "tap": "x", "shot": "store"}], "_phase": "purchase"}, "thành công"),
           ({"type": "tap_if", "cases": [{"text": "You're all set|Xác nhận", "tap": "OK", "shot": "store"}], "_phase": "purchase"}, "thành công"),
           ({"type": "wait_text", "text": "Purchase Successful", "shot": "game", "_phase": "purchase"}, "store / bill"),
           ({"type": "tap_if", "text": "Đăng nhập bằng ID Apple", "shot": "login", "_phase": "nav"}, "id apple"),
           ({"type": "wait_text", "text": "TÀI KHOẢN APPLE", "shot": "game", "_phase": "nav"}, "apple"),
           ({"type": "tap_text", "text": "{{apple.account}}", "shot": "store", "_phase": "purchase"}, "thành công")]
    errs = []
    for st_, want in bad:
        try:
            stepexec.check_shots([st_], st_.get("_phase", ""))
            errs.append(("không từ chối", st_))
        except stepexec.ConfigError as e:
            if want.lower() not in str(e).lower():
                errs.append((str(e), want))
    good = [{"type": "tap", "x": 665, "y": 645, "shot": "game"}, {"type": "tap_if", "text": "To Title Screen", "shot": "login"},
            {"type": "tap_if", "cases": [{"text": "Require password for", "tap": "Always Require"},
                                         {"text": "You're all set|Bạn Đã Hoàn Tất", "tap": "OK", "shot": "store"}], "until": "Purchase Successful"}]
    try:
        stepexec.check_shots(good)
        stepexec.check_shots([good[2]], "purchase")
        stepexec.check_shots([{"type": "wait_text", "text": "Purchase Successful", "shot": "bill"}], "after")
        # (sau khi gõ) chỉ hết «còn hiện chữ vừa gõ» khi có bước neo CHỮ không thuộc chữ cấm; ảnh neo vào màn mua THÀNH CÔNG luôn được
        stepexec.check_shots([{"type": "type", "text": "abc"}, {"type": "wait_text", "text": "Welcome"}, {"type": "tap", "x": 1, "y": 2, "shot": "game"}], "nav")
        stepexec.check_shots([{"type": "type", "text": "{{apple.password}}"}, {"type": "tap_text", "text": "Sign In"}, good[2]], "purchase")
    except stepexec.ConfigError as e:
        errs.append(("từ chối nhầm", str(e)))
    # ngay sau bước GÕ CHỮ (ở MỌI chặng): bấm / nhấn phím sau khi gõ — màn hình còn hiện email / mã vừa gõ
    for ph, seq_ in (("otp", [{"type": "type", "text": "{{otp}}"}, {"type": "key", "name": "enter", "shot": "otp"}]),
                     ("login", [{"type": "type", "text": "{{username}}"}, {"type": "tap_text", "text": "Next", "shot": "login"}]),
                     ("nav", [{"type": "type", "text": "abc"}, {"type": "tap_if", "cases": [{"text": "OK", "shot": "game"}]}]),
                     ("nav", [{"type": "type", "text": "abc"}, {"type": "tap", "x": 1, "y": 1}, {"type": "key", "name": "enter"},
                              {"type": "tap", "x": 5, "y": 5, "shot": "game"}]),
                     ("login", [{"type": "type", "text": "{{password}}"}, {"type": "wait_text", "text": "Password"},
                                {"type": "tap_text", "text": "Next", "shot": "login"}])):
        try:
            stepexec.check_shots(seq_, ph)
            errs.append(("không từ chối (ngay sau bước gõ)", ph))
        except stepexec.ConfigError as e:
            if "Gõ chữ" not in str(e):
                errs.append((str(e), ph))
    ok(not errs, "`shot` trên bước gõ / màn Apple ID / mật khẩu / loại ảnh lạ → lỗi cấu hình; ca hợp lệ (kịch bản eFootball mặc định) → nhận", errs)
    g3 = FakeGame(accounts())
    r3 = rig(g3, local_steps={"login": BASE_STEPS["login"][:5] + [{"type": "type", "text": "{{password}}", "shot": "login"}] + BASE_STEPS["login"][6:]})
    h3 = shop.create_order("T-044c", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r3.start()
    stopped = wait_until(lambda: not r3.running(), 10)
    ok(stopped and r3.status().get("status", "").startswith("DỪNG") and "Gõ chữ" in r3.status().get("status", "") and shop.job(h3)["status"] == "queued"
       and not any(k in ("a@test.vn", "PassA#1") for k in g3.keylog),
       "kịch bản có `shot` ở bước gõ mật khẩu → máy dừng TRƯỚC khi xin đơn (không đốt đơn của khách), chưa gõ gì", (r3.status(), shop.job(h3)["status"]))
    shop.move_to_manual(h3)
    fl3 = jobflow.JobFlow(None, None, {"id": "J3", "login": {}, "items": []}, {"rules": RULES}, {"login": BASE_STEPS["login"], "purchase": [
        {"type": "tap_text", "text": "x"}], "finish": [{"type": "tap", "x": 1, "y": 1, "shot": "game"}], "nav": [], "otp": [], "after": []})
    fl3.steps["login"] = BASE_STEPS["login"][:5] + [{"type": "type", "text": "{{password}}", "shot": "login"}] + BASE_STEPS["login"][6:]
    raised = None
    try:
        fl3._flow()
    except stepexec.ConfigError as e:
        raised = str(e)
    ok(raised and "Gõ chữ" in raised, "…và JobFlow tự kiểm lại trước khi đăng nhập (đơn đã nhận vẫn không gõ gì)", raised)
    # giữ chỗ cho ảnh hoá đơn: web nhận tối đa 30 ảnh / lần chạy
    fl = jobflow.JobFlow(None, None, {"id": "J", "items": [{"code": "c", "qty": 14}]}, {}, {})
    fl.seq = 2
    fits = 0
    while fl._room() and fits < 50:
        fl._shots.append(("store", b""))
        fits += 1
    ok(fits == 30 - 2 - 14 - 1, "đơn 14 lần mua: ảnh bằng chứng chỉ chiếm phần còn lại sau khi giữ 14 chỗ hoá đơn + 1 ảnh lỗi (%d ảnh)" % fits, fits)

    import types

    reads = []

    class TNav:
        buying = False
        def __init__(self, text):
            self.e = types.SimpleNamespace(careful=False, read_text=lambda img=None: reads.append(1) or text,
                                           screenshot=lambda: np.zeros((8, 8, 3), np.uint8))
    fl2 = jobflow.JobFlow(TNav("Data Transferred You can transfer your data 7 more times. This number is reset monthly. To Title Screen"), None,
                          {"id": "J2", "items": [{"code": "c", "qty": 1}]}, {}, {})
    fl2._on_shot("login", np.zeros((8, 8, 3), np.uint8))
    fl2._on_shot("login", np.zeros((8, 8, 3), np.uint8))
    ok(fl2.transfers_left is None and not reads and len(fl2._shots) == 1,
       "ảnh «login»: trong bước chỉ CHỤP (không đọc chữ — không làm chậm cú bấm «To Title Screen»); mỗi loại ảnh một lần mỗi đơn", (reads, len(fl2._shots)))
    fl2._flush_shots()
    ok(fl2.transfers_left == 7, "…đọc «còn 7 lượt chuyển dữ liệu» lúc gửi ảnh (sau bước)", fl2.transfers_left)


def before_buy_tests(shop, rig):
    """Hộp «Show Ad Rewards?» ĐÈ lên danh sách gói (chữ mờ phía sau vẫn đọc được → bước chờ cuối chặng vào gói vẫn qua): luật `before_buy` được
    chạy MỘT lần ngay TRƯỚC lần chạm mua đầu tiên của đơn; sau khi đã chạm bước mua thì KHÔNG BAO GIỜ — hộp mà còn thì không mua."""
    print("\n== 47. Hộp đè lên danh sách gói («Show Ad Rewards?»): chỉ xử lý TRƯỚC lần chạm mua đầu tiên ==")
    sar_rule = [{"text": "Show Ad Rewards", "tap": "Show", "before_buy": True}]
    g = FakeGame(accounts(), sar=True)
    r = rig(g)
    r.script["rules"] = sar_rule
    h = shop.create_order("T-047a", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r.start()
    job = shop.wait_job(h, ("done", "failed", "review"))
    r.stop()
    ok(job["status"] == "done" and getattr(g, "sar_answer", None) == "show" and g.sar_at == 0 and g.purchases == [("a@test.vn", "coin_1050")]
       and "dontshow" not in getattr(g, "tapped", []),
       "hộp đè lên danh sách khi vừa vào cửa hàng → bấm «Show» (không «Don't Show») TRƯỚC khi mua gì → mua bình thường",
       (job["status"], job["message"], getattr(g, "tapped", [])))
    g2 = FakeGame(accounts(), sar_after_buy=True)
    r2 = rig(g2)
    r2.script["rules"] = sar_rule
    h2 = shop.create_order("T-047b", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 2}])
    r2.start()
    job = shop.wait_job(h2, ("done", "failed", "review"))
    r2.stop()
    ok(job["status"] == "review" and len(g2.purchases) == 1 and not getattr(g2, "sar_answer", None) and "show" not in getattr(g2, "tapped", [])
       and "đang che danh sách gói" in (job["message"] or "") + r2.text(),
       "hộp hiện SAU khi đã mua lần 1 → KHÔNG tự bấm (đã chạm luồng mua), không mua lần 2 (đơn 1/2 → đối soát)",
       (job["status"], job["message"], getattr(g2, "tapped", [])))
    g4 = FakeGame(accounts(), sar=True, sar_stuck=True)
    r4 = rig(g4)
    r4.script["rules"] = sar_rule
    h4 = shop.create_order("T-047d", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r4.start()
    job = shop.wait_job(h4, ("done", "failed", "review"))
    r4.stop()
    ok(job["status"] == "failed" and g4.purchases == [] and "vẫn che danh sách gói" in (job["message"] or "")
       and not any("1050" in t for t in getattr(g4, "tapped", [])),
       "bấm «Show» mà hộp không đóng → dừng đơn TRƯỚC khi kiểm / tìm ô gói (lỗi máy), không bấm ô gói nào", (job["status"], job["message"], g4.tapped))
    # tìm ô gói khi hộp đang che: không chọn ô nào (chữ mờ phía sau vẫn đọc được)
    lines = [{"text": "1,050", "x": 33, "y": 20, "w": 8, "h": 4}, {"text": "249.000", "x": 33, "y": 40, "w": 8, "h": 4},
             {"text": "Show Ad Rewards?", "x": 22, "y": 8, "w": 8, "h": 4}]
    p_, why_ = stepexec._decide(lines, (45, 80), ["1,050"], {"near_alts": ["249.000"], "dir": "below", "blockers": ["Show Ad Rewards"]})
    p2_, why2_ = stepexec._decide(lines[:2], (45, 80), ["1,050"], {"near_alts": ["249.000"], "dir": "below", "blockers": ["Show Ad Rewards"]})
    ok(p_ is None and "đang che" in why_ and p2_ is not None and not why2_, "tìm ô gói: chữ của hộp «trước khi mua» trên màn → không chọn ô nào; "
       "hộp đã đóng → chọn như thường", (why_, p2_))
    g3 = FakeGame(accounts(), sar=True)
    r3 = rig(g3)                                         # kịch bản KHÔNG có luật «trước khi mua»: hộp che → không mua, không bấm bừa
    h3 = shop.create_order("T-047c", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
    r3.start()
    job = shop.wait_job(h3, ("done", "failed", "review"))
    r3.stop()
    ok(job["status"] in ("failed", "review") and g3.purchases == [] and not getattr(g3, "sar_answer", None),
       "kịch bản không khai luật «trước khi mua»: hộp che danh sách → không mua gì, không bấm vào hộp", (job["status"], job["message"]))


def old_box_buy_tests(shop, rig):
    """Hộp «nạp thành công» của lần mua TRƯỚC đè lên danh sách gói lúc sắp mua: luật `before_buy` cùng chữ với luật pool «purchase_success» đóng nó
    trước lần chạm mua đầu tiên; từ khi CHÍNH đơn này mua được gói đầu, chữ đó là kết quả của đơn → luật không còn dùng (chờ như trước giờ)."""
    print("\n== 47b. Hộp «nạp thành công» CŨ đè lên danh sách gói: đóng trước lần mua đầu; đơn nhiều lượt không đổi ==")
    rule = [{"text": "Mua thành công", "tap": "Đóng", "before_buy": True}]

    def go(ref, qty, rules, clear=0.3, **beh):
        g = FakeGame(accounts(), **beh)
        r = rig(g)
        r.runner.CLEAR_WAIT = clear
        r.script["rules"] = rules
        h = shop.create_order(ref, "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": qty}])
        r.start()
        job = shop.wait_job(h, ("done", "failed", "review"), 60)
        r.stop()
        return g, job
    g, job = go("T-047e", 1, rule, old_box=True)
    ok(job["status"] == "done" and getattr(g, "old_closed_at", None) == 0 and g.purchases == [("a@test.vn", "coin_1050")],
       "hộp cũ đè lên danh sách gói → đóng TRƯỚC khi mua → mua đúng 1 lần", (job["status"], job["message"], getattr(g, "tapped", [])))
    g, job = go("T-047f", 1, [], old_box=True)
    ok(job["status"] == "failed" and g.purchases == [], "(đối chứng) không có luật → không mua, không tính là đã mua", (job["status"], job["message"]))
    longer = [dict(rule[0], text="Mua thành công! Đóng")]            # chữ của luật tool DÀI hơn chữ luật pool («Mua thành công»)
    shorter = [dict(rule[0], text="thành công")]                    # … và NGẮN hơn
    for n, (rules, label) in enumerate(((rule, "có luật"), (longer, "chữ luật dài hơn chữ pool"), (shorter, "chữ luật ngắn hơn chữ pool"), ([], "không có luật"))):
        g, job = go("T-047g%d" % n, 3, rules, clear=5.0, slow_close=6)
        ok(job["status"] == "done" and len(g.purchases) == 3, "đơn 3 lượt, hộp kết quả của CHÍNH đơn đóng chậm (%s) → vẫn chờ hộp đóng rồi mua tiếp, đủ 3 lượt" % label,
           (job["status"], job["message"], len(g.purchases)))


def login_retry_tests(shop, rig):
    """Trang lỗi của KONAMI sau khi bấm «Login» (đơn thật 2026-12-23, job #25) → tự đăng nhập lại MỘT lần mỗi lần chạy; vẫn lỗi → thất bại, không
    tính lỗi máy. Web chưa biết loại luật `login_retry` → tool dùng chữ mặc định."""
    print("\n== 50. Trang lỗi của game sau khi bấm «Login» → đăng nhập lại 1 lần; vẫn lỗi mới bỏ đơn, không tính lỗi máy ==")
    OTP5 = {"enabled": True, "timeout": 30, "max_requests": 3, "hint": ""}
    shop.add_game("game-kpage", "Game trang lỗi", RULES, OTP5, packages=[COIN])
    swap = {"login": [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Data Transfer", "timeout": 3},
                      {"type": "tap_text", "text": "Data Transfer"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3}] + BASE_STEPS["login"][2:],
            "finish": [{"type": "tap_text", "text": "Đóng", "optional": True}, {"type": "home"}]}
    ends, SAID = ("done", "failed", "review", "paused"), "đã đăng nhập lại 1 lần vẫn lỗi"

    def machine(steps=swap, faults=1, **beh):
        acc = accounts()
        acc["otp@test.vn"].update(otp="111222", otp_codes=["111222", "333444"])
        g = FakeGame(acc, **dict({"transfer": True}, **beh))
        r = rig(g, pool="game-kpage", local_steps=steps)
        r.runner.MAX_FAULTS = faults                  # 1: coi tình huống nào là lỗi máy thì máy dừng ngay
        return g, r

    def order(ref, user="a@test.vn", pw="PassA#1"):
        return shop.create_order(ref, user, pw, [{"code": "coin_1050", "qty": 1}], pool="game-kpage")

    def fault(r, ref):
        rows = [json.loads(x) for x in open(os.path.join(r.jdir, "api_journal.jsonl"), encoding="utf-8") if x.strip()]
        return next((x.get("fault") for x in reversed(rows) if x.get("ref") == ref), None)
    logins = lambda g, u="a@test.vn": g.keylog.count(u)
    free = lambda r: wait_until(lambda: r.status().get("status") == "Chờ đơn" and r.running(), 10)

    # (a) + (e) trang lỗi một lần → đăng nhập lại → xong; đơn sau trên cùng máy lại được 1 lần của riêng nó
    g, r = machine(kpage=1)
    h = order("T-050a")
    r.start()
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "done" and logins(g) == 2 and g.purchases == [("a@test.vn", "coin_1050")] and fault(r, "T-050a") is False and free(r),
       "trang lỗi rồi đăng nhập lại được → đơn xong, đúng 2 lượt đăng nhập, không lỗi máy", (job["status"], job["message"], logins(g)))
    stages = [m.split(": ", 1)[1].split(" ")[0] for e, m in shop.order_log(h) if e == "tool_progress" and ": " in m]
    ok("Trang đăng nhập của game báo lỗi — đang đăng nhập lại (1/1)" in r.text() and set(stages) <= {"login", "logged_in", "purchasing"},
       "nhật ký có «đang đăng nhập lại (1/1)»; web chỉ nhận các giai đoạn đã biết (không «chạm bước mua» oan)", (stages, r.text()[-400:]))
    g.behavior["kpage"] = 1
    h = order("T-050e")
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "done" and logins(g) == 4, "đơn SAU trên cùng máy gặp trang lỗi → vẫn được 1 lần đăng nhập lại (bộ đếm không rò)", (job["status"], job["message"], logins(g)))
    # (b) trang lỗi hai lần → thất bại, không lỗi máy (máy MAX_FAULTS = 1 vẫn chạy)
    g.behavior["kpage"] = 5
    h = order("T-050b")
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "failed" and SAID in (job["message"] or "") and logins(g) == 6 and fault(r, "T-050b") is False and free(r)
       and shop.order_status(h) == "pending" and shop.refunded(h) == 0 and not r.runner.hold_reason(r.name),
       "trang lỗi HAI lần → «thất bại» (chờ xử lý tay, không hoàn tiền), đúng 2 lượt đăng nhập, không cộng lỗi máy, máy nhận đơn tiếp",
       (job["status"], job["message"], logins(g) - 4, shop.order_status(h), r.status().get("status")))
    r.stop()
    # (c) không có trang lỗi + không xác định được → y như cũ (lỗi máy, không đăng nhập lại)
    g, r = machine(refuse="login")
    h = order("T-050c")
    r.start()
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "failed" and "Không xác định được kết quả đăng nhập" in (job["message"] or "") and fault(r, "T-050c") is True and logins(g) == 1,
       "màn hình lạ KHÁC trang lỗi → như cũ: lỗi máy, không đăng nhập lại", (job["status"], job["message"], logins(g)))
    r.stop()
    # (d2) trang lỗi chỉ lóe lên một lần đọc rồi vào game → không đăng nhập lại
    g, r = machine(kpage=1, kpage_blink=True)
    h = order("T-050d")
    r.start()
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "done" and logins(g) == 1, "trang lỗi lóe lên một lần nhìn rồi vào game → KHÔNG đăng nhập lại", (job["status"], job["message"], logins(g)))
    r.stop()
    # (f) chữ của loại khác hiện cùng lúc với trang lỗi → loại đó thắng
    g, r = machine(kpage=1, kpage_extra=" Email hoặc mật khẩu không chính xác")
    h = order("T-050f")
    r.start()
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] in ("failed", "paused") and logins(g) == 1 and SAID not in (job["message"] or "") and "Không xác định" not in (job["message"] or ""),
       "«sai mật khẩu» hiện cùng lúc với chữ trang lỗi → «sai mật khẩu» thắng", (job["status"], job["message"], logins(g)))
    r.stop()
    g = FakeGame(accounts())
    fl = jobflow.JobFlow(FakeNav(g), None, {"id": "J", "items": []}, {"rules": RULES}, {}, opts={"login_wait": 3})
    g.screen = "kpage"
    whens = ["login_fail", "need_otp", "login_success"]
    got = {}
    for k, extra in (("need_otp", " Nhập mã xác minh"), ("login_success", " Trang chủ"), ("login_retry", "")):
        g.behavior["kpage_extra"] = extra
        got[k] = fl._login_result(whens)[0] if hasattr(fl, "_login_result") else None
    ok(all(k == v for k, v in got.items()), "chữ «mã xác minh» / «trang chủ» cùng lúc với trang lỗi → loại đó thắng; chỉ trang lỗi → `login_retry`", got)
    # trang lỗi hiện SÁT hạn chờ (đang nhìn thấy mà chưa đủ thời gian ân hạn lúc hết giờ) → vẫn kết luận được, không thành lỗi máy
    fl.login_wait, g.behavior["kpage_extra"] = 0.0, ""
    late = fl._login_result(whens)[0] if hasattr(fl, "_login_result") else None
    g.screen = "launch_broken"
    none = fl._login_result(whens)[0] if hasattr(fl, "_login_result") else "?"
    ok(late == "login_retry" and none is None, "trang lỗi hiện sát hạn chờ → chờ thêm cho đủ ân hạn rồi kết luận; màn lạ → None như cũ", (late, none))
    # (g) trang lỗi ở lần đăng nhập lại để LẤY MÃ MỚI (_otp_renew) → dùng chung bộ đếm, cùng đường
    feats, shop.features = shop.features, ()
    try:
        g, r = machine()
        h = order("T-050g", "otp@test.vn", "PassB#2")

        def answer():
            end, seen = time.time() + 60, 0
            while time.time() < end:
                j = shop.job(h)
                if j["status"] in ends:
                    return
                if j["status"] == "need_otp" and j["otp"]["state"] == "waiting" and j["otp"]["seq"] > seen:
                    seen = j["otp"]["seq"]
                    if seen == 1:
                        g.behavior["kpage"] = 1
                        shop.shift += 31                 # khách không kịp nhập → tool đăng nhập lại; lần đó gặp trang lỗi
                    else:
                        shop.submit_otp(h, "333444")
                time.sleep(0.1)
        threading.Thread(target=answer, daemon=True).start()
        r.start()
        job = shop.wait_job(h, ends, 60)
        ok(job["status"] == "done" and logins(g, "otp@test.vn") == 3 and fault(r, "T-050g") is False,
           "trang lỗi ở lần đăng nhập lại lấy mã mới → đăng nhập lại thêm 1 lần → xin mã → xong (web CHƯA có «chờ khách»)",
           (job["status"], job["message"], logins(g, "otp@test.vn")))
        r.stop()
    finally:
        shop.features = feats
    # (h) trang lỗi nhưng game thật ra ĐÃ vào một tài khoản: lần đăng nhập lại bị ĐIỂM CHẶN giữ — không gõ gì thêm, không nạp, máy dừng giữ
    g, r = machine(steps=None, transfer=False, kpage=1, kpage_in=True)
    h = order("T-050h")
    r.start()
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "failed" and logins(g) == 1 and g.purchases == [] and "ĐÃ đăng nhập sẵn" in (job["message"] or "")
       and wait_until(lambda: not r.running(), 10) and bool(r.runner.hold_reason(r.name)),
       "đăng nhập lại mà game đã ở trong một tài khoản → điểm chặn giữ: không gõ, không nạp, máy dừng chờ người kiểm", (job["status"], job["message"], logins(g)))
    r.stop()
    # (i) trang đăng nhập HAI chặng (như thật): trang lỗi hiện sau cú «Login» ĐẦU (mới gõ email) → bước chờ ô mật khẩu hỏng → cũng đăng nhập lại 1 lần
    two = dict(swap, login=swap["login"][:-3] + [{"type": "key", "name": "enter"}, {"type": "wait_text", "text": "Mật khẩu", "timeout": 1}] + swap["login"][-2:])
    ok([s.get("text") or s.get("name") for s in two["login"][-5:]] == ["{{username}}", "enter", "Mật khẩu", "{{password}}", "enter"], "(kịch bản hai chặng)", two["login"][-5:])
    for ref, n, u, pw in (("T-050i1", 1, "a@test.vn", "PassA#1"), ("T-050i2", 2, "a@test.vn", "PassA#1")):
        g, r = machine(steps=two, two_login=True, kfirst=n)
        h = order(ref, u, pw)
        r.start()
        job = shop.wait_job(h, ends, 40)
        good = (job["status"] == "done" and g.purchases == [(u, "coin_1050")]) if n == 1 else (job["status"] == "failed" and SAID in (job["message"] or "") and g.purchases == []
                                                                                           and shop.order_status(h) == "pending")
        ok(good and logins(g) == 2 and g.keylog.count(pw) == (1 if n == 1 else 0) and fault(r, ref) is False and free(r),
           "trang lỗi sau «Login» ĐẦU %d lần → %s, không lỗi máy" % (n, "đăng nhập lại → xong" if n == 1 else "đăng nhập lại 1 lần vẫn lỗi → thất bại"),
           (job["status"], job["message"], logins(g), fault(r, ref)))
        r.stop()
    g, r = machine(steps=two, two_login=True, kfirst=1, kpage=1)
    h = order("T-050i3")
    r.start()
    job = shop.wait_job(h, ends, 40)
    ok(job["status"] == "failed" and SAID in (job["message"] or "") and logins(g) == 2 and fault(r, "T-050i3") is False,
       "trang lỗi sau «Login» đầu, lần lại thì lỗi sau «Login» cuối → chung MỘT bộ đếm: thất bại, không lỗi máy", (job["status"], job["message"], logins(g)))
    r.stop()
    for ref, beh, label, n in (("T-050i4", {"kfirst_odd": True}, "hỏng SAU điểm chặn, màn lạ không phải trang lỗi", 1),
                               ("T-050i5", {"launch_kpage": True}, "trang lỗi hiện TRƯỚC điểm chặn (chưa gõ gì)", 0)):
        g, r = machine(steps=two, two_login=True, **beh)
        h = order(ref)
        r.start()
        job = shop.wait_job(h, ends, 40)
        ok(job["status"] == "failed" and (job["message"] or "").startswith("Lỗi bước đăng nhập") and logins(g) == n and fault(r, ref) is True,
           "%s → y như cũ: lỗi bước đăng nhập, lỗi máy, không đăng nhập lại" % label, (job["status"], job["message"], logins(g), fault(r, ref)))
        r.stop()
    # luật: pool chưa khai → chữ mặc định; pool khai → dùng của pool; không dùng riêng «404»
    dflt = [x for x in jobflow.with_default_rules([]) if x["when"] == "login_retry"]
    own = [x["value"] for x in jobflow.with_default_rules([{"when": "login_retry", "value": "Service Unavailable"}]) if x["when"] == "login_retry"]
    ok(len(dflt) == 1 and dflt[0]["value"] == "The page you requested was not found" and own == ["Service Unavailable"]
       and jobflow.match_rule(norm_text("Order 404 KONAMI ID"), jobflow.with_default_rules([]), "login_retry") is None,
       "luật `login_retry`: mặc định «The page you requested was not found», pool khai thì dùng của pool, riêng chữ «404» không khớp", (dflt, own))


class WebGame(FakeGame):
    """Game kiểu eFootball + TẤM WEB KONAMI ID như máy thật (iPhone 8 ngang, 1334×750): màn tiêu đề → menu «Data Transfer» → trang nhớ tài khoản / «KONAMI ID khác»
    → mật khẩu → (mã 6 ô) → vào game. `lang`: "en" | "jp" — bản "jp" cho ra đúng thứ bộ đọc chữ của tool đọc được trên ảnh thật 2026-12-23 (nhãn ô tiếng Anh;
    dòng liên kết ra rác, nút đỏ không ra dòng nào). Chữ theo DÒNG có toạ độ, ảnh vẽ thật (hình mẫu của dòng liên kết, khung ô mã, viền đỏ khi mã sai).
    Phím Enter KHÔNG gửi được form email, gửi được form mật khẩu (đo thật 2026-12-23).
    behavior: remember (trang nhớ sẵn tài khoản trước) · dead_btn=«user»|«pass» (bấm nút mà form không đi) · no_btn=«user»|«pass» (nút nằm dưới màn hình) ·
    gone_en (trang hết phiên hiện tiếng Anh dù trang đăng nhập tiếng Nhật) · web404=«user»|«pass» (trang lỗi, một lần) ·
    odd_page (trang lạ thay cho form) · stale_web (game đang ở một tài khoản) · below (hàng ô mã nằm dưới màn hình) · otp_dead (gửi mã → trang hết phiên) ·
    no_red (mã sai mà ô không đỏ) · notice (sau mật khẩu hiện trang thông báo, không có ô mã) · open_pass (trang nhớ tài khoản cũ mở thẳng dạng CÓ SẴN Ô MẬT
    KHẨU) · link_dead=n (n cú bấm đầu vào dòng «KONAMI ID khác» bị iOS bỏ qua) · pw_keys=n (chỉ n ký tự mật khẩu vào được ô) · cookies (bảng cookie đè lên
    hàng ô mã) · wrong_user (ô tài khoản rớt ký tự cuối) · no_link (trang nhớ tài khoản mà không thấy dòng «KONAMI ID khác») · dead_enter (Enter không gửi được
    form mật khẩu) · slow=(giây, có_dấu_đang_tải) (gửi form mật khẩu rồi trang đứng y nguyên chừng ấy giây mới đi) · or_junk (mẩu «or» / «0R» rác trên trang) ·
    or_misread (dòng ngăn của trang tiếng khác bị đọc thành đúng «0R») · no_link_pass (trang mật khẩu không đọc ra dòng liên kết). Con trỏ vừa bấm đứng đè lên chỗ bấm (vẽ
    thật, có viền) tới khi được cất đi. `lang` còn có "id" (tiếng Indonesia: nút vẫn ghi «Login» — đơn thật 2026-12-29) và "es" (nút ghi chữ khác hẳn)."""

    LINK = {"jp": "3IJDKONAMI IDT7'1Y", "en": "Log In with Another KONAMI ID", "id": "Login dengan KONAMI ID Lain", "es": "Iniciar sesion con otra KONAMI ID"}
    BTN = {"jp": "gyty", "en": "Login", "id": "Login", "es": "Iniciar sesion"}
    SAYS = {"id": {"or": "ATAU", "bad": "Tidak dapat masuk. Periksa kembali data Anda.", "title": "Verifikasi Dua Langkah", "ask": "Masukkan kode verifikasi 6 digit dari email.",
                   "wrong": "Kode verifikasi salah.", "404": "Halaman tidak ditemukan."},
            "es": {"or": "O BIEN", "bad": "No se puede iniciar sesion.", "title": "Verificacion en dos pasos", "ask": "Introduce el codigo de 6 digitos del correo.",
                   "wrong": "El codigo es incorrecto.", "404": "No se encuentra la pagina."}}
    GARBAGE = {"otp": ["2Fx E", "X-lE#&nTL36MoE=-FJ LT<7L."], "gone": ["#*#BRb`tJ]n# L7c", "Z 0tHKTlt E7+y", "iX1E"], "bad": ["KONAMIID#7cltz7-F`EL<&i) #t%"],
               "notice": ["5I]E=-F T<7L", "Z 0tHKTlt E7+y 7g3", "iX1E"]}
    BOX_Y = {"jp": 600, "en": 691}                    # (toạ độ bấm của kịch bản là 366,690: trúng ô ở bản tiếng Anh, TRƯỢT ở bản tiếng Nhật giả này)

    def __init__(self, accounts, lang="jp", **behavior):
        super().__init__(accounts, **dict({"transfer": True, "konami": "tapped"}, **behavior))
        self.lang, self.web, self.submits, self.bad = lang, None, [], False
        self.low = bool(behavior.get("below"))
        self.old_user = behavior["remember"] if isinstance(behavior.get("remember"), str) else "truoc@example.com" if behavior.get("remember") else ""
        self.due = None                               # (behavior slow) lúc trang mật khẩu đã gửi mới thật sự đi

    # ---- chữ + ảnh ----
    def page(self):
        if self.due is not None and time.time() >= self.due:
            self.due = None
            self._send()
        if self.screen in ("otp", "otp_error"):
            return "otp"
        return self.web

    def _boxed(self):
        """behavior save_box: hộp iOS «save this password» hiện MUỘN (sau bước chờ hộp của kịch bản) và nằm đè lên hàng ô mã."""
        if not self.behavior.get("save_box") or self.page() != "otp":
            return False
        self._late = getattr(self, "_late", 0) + 1
        return self._late > 6

    def boxes(self):
        y = 375 if self.k_scrolled else self.BOX_Y.get(self.lang, 600)
        return [] if self.low or self.behavior.get("save_box") or self.behavior.get("cookies") else [(367 + 120 * i, y) for i in range(6)]

    def has_btn(self):
        return self.behavior.get("no_btn") != ("pass" if self.web == "pass" else "user")

    def lines(self):
        p, jp = self.page(), self.lang == "jp"
        if p is None:
            return None
        tr = self.SAYS.get(self.lang)
        L = lambda t, x, y, w=0: {"text": t, "x": x, "y": y, "w": w or 11 * len(t), "h": 34}
        if p == "menu":
            return [L("Transfer data linked to KONAMI ID account", 667, 400)]
        if self.behavior.get("drift") and self.focus == "user":  # behavior drift: vừa bấm vào ô email thì trang khác thế chỗ (không đọc ra konami.net)
            return [L("Cancel", 86, 43), L("Konami Digital Entertainment", 668, 678)]
        out = [L("Cancel", 86, 43), L("example.org" if self.behavior.get("other_host") else "my.konami.net", 680, 44)]
        if p in ("remember", "other", "pass"):
            user = {"remember": self.old_user, "other": "", "pass": self.pending_user or ""}[p]
            if self.focus == "user" or self.typed["user"]:
                user = self.typed["user"]
            out += [L("KONAMI ID", 666, 160), L("KONAMI ID/ E-mail address", 398, 262)] + ([L(user, 260 + 5.5 * len(user), 302)] if user else [])      # (cùng mép trái với nhãn, như thật)
            on_link = self.pointer and self.pointer == getattr(self, "clicked_at", None) and abs(self.pointer[1] - 381) <= 20      # (cú bấm menu ngay trước đó ở y = 400 cũng che)
            if p != "other" and not on_link and not self.behavior.get("no_link") and not (p == "pass" and self.behavior.get("no_link_pass")):      # con trỏ vừa bấm đứng đè lên dòng này → bộ đọc chữ không ra dòng đó
                out.append(L(self.LINK[self.lang], 666, 381))
            if p == "pass":
                out.append(L("Password", 297, 509))
            if self.bad:
                out.append(L(self.GARBAGE["bad"][0] if jp else tr["bad"] if tr else "Unable to log in.", 666, 450))
            if self.has_btn():
                out.append(L(self.BTN[self.lang], 667, 590))
                if p == "other" and not jp:                  # dòng ngăn dưới nút (ảnh thật tiếng Anh: «OR», thấp hơn nút 113 px)
                    out.append(L("0R" if self.behavior.get("or_misread") else tr["or"] if tr else "OR", 667, 703))
            if self.behavior.get("or_junk"):
                out += [L("or", 1200, 131), L("0R", 300, 703), L("Selamat or datang", 667, 703)]
            elif self.lang == "en":
                out.append(L("Login", 667, 590) if p != "pass" and self.focus is None else L("OR", 667, 640))
            if self.behavior.get("stale_web"):
                out.append(L("Trang chủ", 100, 700))
        elif p == "otp":
            if not self.k_scrolled:
                out.append(L(self.GARBAGE["otp"][0] if jp else tr["title"] if tr else "Two-Step Verification", 666, 378))
            out.append(L(self.GARBAGE["otp"][1] if jp else tr["ask"] if tr else "Please enter the 6-digit verification code contained in the email.", 666, 217 if self.k_scrolled else 520))
            out += [L(d, x, y, 24) for (x, y), d in zip(self.boxes(), self.k_boxes) if d]
            if self.behavior.get("cookies"):
                out += [L("Our use of Cookies", 200, 412), L("Accept All Cookies", 829, 670), L("Reject All Cookies", 1137, 670)]
            if self.behavior.get("jitter"):
                self._jit = getattr(self, "_jit", 0) + 1
                out.append(L(["E=-F LT<7", "404", "7", "2Fx 7 E"][self._jit % 4], 666, 130))
            if self.screen == "otp_error" and not jp:
                out.append(L(tr["wrong"] if tr else "Your verification code is incorrect.", 666, 463))
        elif p == "404":
            out += [L("KONAMI ID", 664, 211), L("404", 666, 374), L("-bnphl)#th" if jp else tr["404"] if tr else "The page you requested was not found.", 666, 530)]
        elif p == "odd":
            out += [L("Konami Digital Entertainment", 668, 678), L("Privacy Notice", 668, 300)]
        elif p == "gone" and self.behavior.get("gone_en"):
            out += [L("KONAMI ID", 664, 137), L("Our use of Cookies", 200, 412), L("Your session has expired due to inactivity.", 668, 441), L("Top", 667, 674)]
        else:                                            # gone / notice: trang KONAMI không có form, không có ô mã
            out += [L("KONAMI ID", 664, 137)] + [L(t, 666, 300 + 60 * i) for i, t in enumerate(self.GARBAGE[p])]
        if self._boxed():
            out.append(L("Would you like to save this password in your iCloud Keychain?", 667, 380))
        if self.focus in ("user", "pass") or (p == "otp" and self.otp_bar):
            out.append(L("Passwords", 667, 707))                 # thanh phụ bàn phím iOS: KHÔNG phải nhãn ô «Password»
            out.append(L("Done", 1256, 707))
        return out

    def text(self):
        ls = self.lines()
        return super().text() if ls is None else " ".join(ln["text"] for ln in ls)

    def image(self):
        img = np.full((750, 1334, 3), 255, np.uint8)
        for ln in self.lines():
            if self.lang == "jp" and ln["text"] == self.LINK["jp"]:
                t = stepexec.decode_image(konami_pic("Another"))
                img[ln["y"] - 19:ln["y"] - 19 + t.shape[0], 696:696 + t.shape[1]] = t
            elif ln["text"] == "gyty":                   # nút đỏ «ログイン»
                t = stepexec.decode_image(konami_pic("Login"))
                img[ln["y"] - 45:ln["y"] + 45, 201:1133] = (34, 33, 166)
                img[ln["y"] - 22:ln["y"] - 22 + t.shape[0], 515:515 + t.shape[1]] = t
            elif self.lang in self.SAYS and ln["text"] == self.BTN[self.lang]:       # nút đỏ, chữ trắng
                img[ln["y"] - 45:ln["y"] + 45, 201:1133] = (34, 33, 166)
                cv2.putText(img, ln["text"], (600, int(ln["y"] + 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
            else:
                cv2.putText(img, ln["text"].encode("ascii", "replace").decode(), (int(ln["x"] - ln["w"] / 2), int(ln["y"] + 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (60, 60, 60), 2)
        if self.bad and self.lang != "en" and self.page() == "pass" and not (self.behavior.get("bad_hidden") and not getattr(self, "topped", False)):
            # hộp báo lỗi nền hồng phía trên form (đo thật 2026-12-23); bad_hidden: trang đang cuộn, hộp khuất tới khi kéo về đầu
            img[95:225, 201:1133] = (224, 223, 239)
        if self.page() == "otp":
            red = self.screen == "otp_error" and not self.behavior.get("no_red")
            for x, y in self.boxes():
                cv2.rectangle(img, (x - 52, y - 54), (x + 52, y + 54), (70, 60, 190) if red else (221, 221, 221), 2)
        if self.due is not None and self.behavior["slow"][1]:    # đang tải: vạch tiến trình ở mép dưới thanh địa chỉ của Safari
            cv2.line(img, (0, 87), (200, 87), (255, 122, 0), 3)
        if self.web == "pass":
            for i in range(len(self.typed["pass"])):         # dấu chấm trong ô mật khẩu
                cv2.circle(img, (270 + 18 * i, 549), 6, (30, 30, 30), -1)
        if self.pointer is None:
            self.clicked_at = None                           # con trỏ đã được cất
        elif self.pointer == getattr(self, "clicked_at", None) and self.pointer[0] > 40:
            at = (int(self.pointer[0]), int(self.pointer[1]))
            cv2.circle(img, at, 24, (150, 150, 150), -1)
            cv2.circle(img, at, 24, (48, 140, 64), 9)
        return img

    def type(self, s):
        if self.web == "pass" and self.focus == "pass" and self.behavior.get("pw_keys") is not None and len(self.typed["pass"]) >= self.behavior["pw_keys"]:
            self.keylog.append(s)
            return
        super().type(s)

    # ---- thao tác ----
    def click(self):
        p = self.page()
        if p is None:
            label = self.targets.get(self.pointer) or ""
            if self.screen == "title" and "datatransfer" in label:
                self.clicks += 1
                self.web, self.screen = "menu", "launch_broken"       # (màn nền của FakeGame không dùng tới khi tấm web mở)
                return
            return super().click()
        self.clicks += 1
        self.tapped = getattr(self, "tapped", []) + ["%s:%d,%d" % ((p,) + tuple(self.pointer or (0, 0)))]
        x, y = self.pointer or (0, 0)
        self.clicked_at = self.pointer
        near = lambda cx, cy, rx, ry: abs(x - cx) <= rx and abs(y - cy) <= ry
        if p == "otp" and self.behavior.get("cookies"):
            if near(1137, 670, 110, 25):
                self.behavior["cookies"] = False
        elif p == "menu" and near(667, 400, 300, 30) and self.behavior.get("open_pass"):
            self.web, self.pending_user = "pass", self.old_user
        elif p == "menu" and near(667, 400, 300, 30):
            self.web = "odd" if self.behavior.get("odd_page") else "remember" if self.old_user else "other"
        elif p in ("remember", "other", "pass"):
            if near(1256, 707, 60, 25):
                self.focus = None
            elif near(667, 280, 460, 55) and p != "pass":
                self.focus = "user"
                self.typed["user"] = self.typed["user"] or (self.old_user if p == "remember" else "")
            elif p != "other" and near(666, 381, 190, 20):
                self.link_taps = getattr(self, "link_taps", 0) + 1
                if self.link_taps <= self.behavior.get("link_dead", 0):
                    return
                self.web, self.focus, self.typed["user"] = "other", None, ""
            elif p == "pass" and near(667, 509, 460, 55):
                self.focus = "pass"
            elif near(667, 590, 460, 40) and self.has_btn():
                self.btn_taps = getattr(self, "btn_taps", 0) + 1
                if self.behavior.get("dead_btn") != ("pass" if p == "pass" else "user"):
                    self._send()
        elif p == "otp":
            if self.otp_bar and near(1256, 707, 60, 25):
                self.focus, self.otp_bar, self.k_idx = None, False, None
            elif self.boxes() and near(self.boxes()[0][0], self.boxes()[0][1], 52, 54):
                self._konami_box()

    def key(self, name):
        if self.page() in ("remember", "other", "pass"):
            self.web_enters = getattr(self, "web_enters", 0) + (name in ("enter", "return"))
            if name == "back" and self.focus:
                self.typed[self.focus] = ""
            elif name in ("enter", "return") and self.focus == "pass" and not self.behavior.get("dead_enter"):
                if self.behavior.get("slow") and self.due is None:
                    self.due = time.time() + self.behavior["slow"][0]
                else:
                    self._send()
            return
        dead = self.page() == "otp" and name == "enter" and self.behavior.get("otp_dead", 0) > 0 and all(self.k_boxes)
        if dead:                                         # phiên trang mã đã hết: trang nhận mã rồi hiện trang thông báo (không còn ô nào)
            self.behavior["otp_dead"] -= 1
            self.k_submits.append("".join(self.k_boxes))
            self.screen, self.web, self.focus, self.otp_bar = "launch_broken", "gone", None, False
            return
        super().key(name)
        if self.user and self.screen == "main":
            self.web = None

    def _send(self):
        stage = "pass" if self.web == "pass" else "user"
        self.submits.append((stage, self.typed[stage]))
        if self.behavior.get("web404") == stage:
            self.behavior["web404"], self.web, self.focus = None, "404", None
        elif stage == "user":
            self.pending_user, self.web, self.focus, self.typed["user"] = self.typed["user"], "pass", None, ""
            if self.behavior.get("wrong_user"):
                self.pending_user = self.pending_user[:-1]
        else:
            pw, acc = self.typed["pass"], self.accounts.get(self.pending_user)
            self.typed["pass"], self.focus = "", None
            if not acc or acc["password"] != pw:
                self.bad = True
            elif self.behavior.get("notice"):
                self.web = "notice"
            elif acc.get("otp"):
                self.web, self.screen, self.otp_bar = None, "otp", False
                self.k_boxes, self.k_idx, self.k_scrolled, self.k_bubble = [""] * 6, None, False, False
                self.otp_shown += 1
                codes = acc.get("otp_codes")
                if codes:
                    acc["otp"] = codes[min(self.otp_shown, len(codes)) - 1]
            else:
                self.user, self.web, self.screen = self.pending_user, None, "main"

    def combo(self, keys):
        if self.page() is not None and keys != "gui h":
            return
        self.web, self.bad = None, False                 # về màn hình chính: tấm web đóng, form lần sau là form mới
        super().combo(keys)

    def swipe(self, direction):
        if direction == "down":
            self.topped = True
        if self.page() == "otp" and direction == "up":
            self.low = False
            return
        super().swipe(direction)


class WebEyes(FakeEyes):
    def screenshot(self):
        return self.g.image() if self.g.page() is not None else super().screenshot()

    def text_lines(self, img=None):
        return self.g.lines() if self.g.page() is not None else super().text_lines(img)

    def find_text(self, needle, img=None, **kw):
        if self.g.page() is None:
            return super().find_text(needle, img, **kw)
        n = norm_text(needle).replace(" ", "")
        flat = [(norm_text(ln["text"]).replace(" ", ""), ln) for ln in self.g.lines()]
        hit = next((ln for t, ln in flat if t == n), None) or next((ln for t, ln in flat if n and n in t), None)
        return (hit["x"], hit["y"]) if hit else None

    def find_image(self, tmpl, img=None, min_score=0.9, near=None):
        from eyes import locate_image
        return locate_image(self.screenshot() if img is None else img, tmpl, min_score, near)


class WebNav(FakeNav):
    def __init__(self, game):
        super().__init__(game)
        self.e = WebEyes(game)


def konami_steps():
    """Chặng đăng nhập + nhập mã của kịch bản ĐI KÈM BẢN CÀI (app/defaults/groups.json — bộ vá đưa dữ liệu máy thật về y hệt), chỉ đổi: đoạn mở game (máy
    giả mở bằng Spotlight) và thời gian chờ (cho bài thử chạy nhanh)."""
    s = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
    k = next(i for i, st in enumerate(s["login"]) if st.get("text") == "Data Transfer")
    login = [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Nhấn để bắt đầu", "timeout": 3}] + s["login"][k:]
    fast = lambda st: dict(st, timeout=0 if st["type"] == "tap_if" and not st.get("image") and "Another" not in str(st.get("text")) else 1) if "timeout" in st else dict(st)
    return {"login": [fast(st) for st in login], "otp": [fast(st) for st in s["otp"]],
            "finish": [{"type": "tap_text", "text": "Đóng", "optional": True}, {"type": "home"}]}


def konami_pic(word):
    """Hình mẫu của bước có chữ `word` trong kịch bản mặc định (code cũ chưa có → ảnh đặc trưng bất kỳ)."""
    import base64
    blank = base64.b64encode(cv2.imencode(".png", np.indices((20, 60)).sum(0).astype(np.uint8)[..., None].repeat(3, 2) * 3)[1].tobytes()).decode()
    return next((st["image"] for st in konami_steps()["login"] if st.get("image") and word in str(st.get("text"))), blank)


def two_language_tests(shop, rig):
    """Trang web KONAMI đi theo ngôn ngữ của tài khoản vừa chuyển dữ liệu (đơn thật 2026-12-23, job #28: tiếng Nhật) → chạy được cả hai thứ tiếng."""
    print("\n== 51. Trang đăng nhập KONAMI tiếng Anh VÀ tiếng Nhật (nhận trang theo cấu trúc) ==")
    keep_grace, jobflow.JobFlow.FOREIGN_GRACE = getattr(jobflow.JobFlow, "FOREIGN_GRACE", None), 0.1
    fast = {"ENTER_STILL": 2.5, "ENTER_LOOKS": 2, "OTHER_ID_WAIT": 1.0, "OTHER_ID_LOAD": 2.0}
    fast = {k: (getattr(jobflow.JobFlow, k), setattr(jobflow.JobFlow, k, v))[0] for k, v in fast.items()}
    otp6 = {"enabled": True, "timeout": 30, "max_requests": 4, "hint": "", "digits": 6}
    real = [{"when": "logged_out", "value": "KONAMI ID / E-mail address|Konami Digital Entertainment|Nhấn để bắt đầu"}, {"when": "login_success", "value": "Trang chủ"},
            {"when": "login_fail", "value": "Unable to log in"}, {"when": "need_otp", "value": "Two-Step Verification"},
            {"when": "otp_wrong", "value": "verification code is incorrect"}] + [r for r in RULES if r["when"].startswith(("purchase", "package"))]
    shop.add_game("game-web", "Game web KONAMI", real, otp6, packages=[COIN])
    ends = ("done", "failed", "review", "paused")
    said = "Trang KONAMI không phải tiếng Anh — chạy theo cấu trúc"
    A, O, PA, PO = "a@example.com", "otp@example.com", "PassA#1", "PassB#2"
    n = [0]

    def play(lang, user=A, pw=PA, codes=(), faults=2, acc=None, steps=None, **beh):
        n[0] += 1
        ref = "T-051-%d" % n[0]
        acc = acc or {A: {"password": PA, "otp": None, "owned": set()}, O: {"password": PO, "otp": "111222", "owned": set()}}
        g = WebGame(acc, lang=lang, **beh)
        r = rig(g, pool="game-web", local_steps=steps or konami_steps())
        r.nav = WebNav(g)
        r.script["orders"]["login_wait"] = 2
        r.runner.MAX_FAULTS = faults
        h = shop.create_order(ref, user, pw, [{"code": "coin_1050", "qty": 1}], pool="game-web")
        if codes:
            customer(shop, h, list(codes))
        r.start()
        job = shop.wait_job(h, ends, 60)
        time.sleep(0.3)
        rows = [json.loads(x) for x in open(os.path.join(r.jdir, "api_journal.jsonl"), encoding="utf-8") if x.strip()] if os.path.exists(os.path.join(r.jdir, "api_journal.jsonl")) else []
        fault = next((x.get("fault") for x in reversed(rows) if x.get("ref") == ref), None)
        ctx = (job["status"], job["message"], job["otp"]["seq"], g.submits, g.k_submits, r.status().get("status"), r.text()[-500:])
        return g, r, job, fault, ctx
    paid = lambda g, u: g.purchases == [(u, "coin_1050")]
    # form email gửi bằng NÚT (một cú bấm), form mật khẩu bằng ENTER (một lần); `once2`: Enter không ăn → bấm nút thay
    once = lambda g, u, p, btn=1: g.submits == [("user", u), ("pass", p)] and getattr(g, "btn_taps", 0) == btn and getattr(g, "web_enters", 0) == 1 and "".join(g.keylog).count(u) == 1 and "".join(g.keylog).count(p) == 1
    try:
        # (a) tiếng Nhật, trang nhớ tài khoản trước → dòng «KONAMI ID khác» (nhận bằng hình) → email → mật khẩu → mã → mua
        g, r, job, fault, ctx = play("jp", O, PO, ["111222"], remember=True)
        ok(job["status"] == "done" and paid(g, O) and once(g, O, PO) and getattr(g, "link_taps", 0) == 1 and g.k_submits == ["111222"] and job["otp"]["seq"] == 1
           and r.text().count(said) == 1 and "hàng 6 ô mã" in r.text(),
           "tiếng Nhật + trang nhớ tài khoản: bấm «KONAMI ID khác» bằng hình → đăng nhập → nhận ra trang mã bằng hàng ô → gõ đúng ô → mua xong; gõ / gửi đúng MỘT lần", ctx)
        r.stop()
        # (b) tiếng Nhật, không nhớ tài khoản nào, không đòi mã
        g, r, job, fault, ctx = play("jp")
        ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and not getattr(g, "link_taps", 0) and job["otp"]["seq"] == 0 and r.text().count(said) == 1,
           "tiếng Nhật không nhớ tài khoản: không bấm dòng liên kết nào, đăng nhập một lần → mua xong, không xin mã", ctx)
        r.stop()
        # (c) tiếng Anh: đúng như cũ, không suy đoán theo cấu trúc
        g, r, job, fault, ctx = play("en", O, PO, ["999999", "111222"], remember=True)
        ok(job["status"] == "done" and paid(g, O) and once(g, O, PO) and g.k_submits == ["999999", "111222"] and job["otp"]["seq"] == 2 and said not in r.text()
           and "cấu trúc" not in r.text() and "OTP sai" in r.text(),
           "tiếng Anh: đăng nhập → mã sai → mã đúng → mua xong bằng chữ của luật như cũ, không dòng nhật ký «cấu trúc» nào", ctx)
        r.stop()
        g, r, job, fault, ctx = play("en", pw="Sai#1")
        ok(job["status"] == ("failed" if OLD_SHOP else "paused") and g.purchases == [] and fault in (None, False) and len(g.submits) == 2 and "cấu trúc" not in r.text(),
           "tiếng Anh sai mật khẩu → luật «Unable to log in» như cũ", ctx)
        r.stop()
        # (d) tiếng Nhật sai mật khẩu: form mật khẩu hiện lại + hộp báo lỗi nền hồng → đường «sai tài khoản» (web mới: tạm dừng chờ khách), không lỗi máy
        for hid in (False, True):
            g, r, job, fault, ctx = play("jp", pw="Sai#1", faults=1, bad_hidden=hid)
            ok(job["status"] == ("failed" if OLD_SHOP else "paused") and g.purchases == [] and fault in (None, False) and len(g.submits) == 2 and job["otp"]["seq"] == 0
               and "Không xác định" not in (job["message"] or "") and r.running(),
               "tiếng Nhật sai mật khẩu%s → coi là sai tài khoản (%s), không lỗi máy, không xin mã" % (
                   " (hộp báo lỗi khuất do trang cuộn → kéo về đầu)" if hid else "", "thất bại" if OLD_SHOP else "tạm dừng chờ khách sửa"), ctx)
            r.stop()
        # (e) tiếng Nhật, mã sai: ô viền đỏ → xin mã mới (không phải «thành công», không lỗi máy); ba mã sai liền vẫn là lỗi của mã
        g, r, job, fault, ctx = play("jp", O, PO, ["999999", "888888", "111222"], faults=1)
        ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["999999", "888888", "111222"] and job["otp"]["seq"] == 3 and len(g.submits) == 2,
           "tiếng Nhật mã sai hai lần → mỗi lần xin khách mã mới, dọn sạch ô, KHÔNG gửi mã lẫn → mã đúng → mua xong", ctx)
        r.stop()
        g, r, job, fault, ctx = play("jp", O, PO, ["999999", "111222"], no_red=True)
        ok(job["status"] == "done" and paid(g, O) and set(g.k_submits) == {"999999", "111222"} and job["otp"]["seq"] == 2 and "mã mới" in r.text(),
           "tiếng Nhật mã sai mà ô KHÔNG viền đỏ → đường «trang chưa nhận mã → xin mã mới» sẵn có, không tính thành công", ctx)
        r.stop()
        # hết phiên bản tiếng Nhật: gửi mã xong không còn ô nào → đăng nhập lại lấy mã mới
        acc = {O: {"password": PO, "otp": "111222", "otp_codes": ["111222", "333444"], "owned": set()}}
        g, r, job, fault, ctx = play("jp", O, PO, ["111222", "333444"], acc=acc, otp_dead=1)
        ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["111222", "333444"] and len(g.submits) == 4 and job["otp"]["seq"] == 2,
           "tiếng Nhật trang mã hết phiên (không còn ô mã) → đăng nhập lại, xin mã mới → mua xong", ctx)
        r.stop()
        # hàng ô mã nằm dưới màn hình → kéo trang một lần là thấy
        g, r, job, fault, ctx = play("jp", O, PO, ["111222"], below=True)
        ok(job["status"] == "done" and paid(g, O) and [x for x in g.gestures if x[0] == "flick"][:1] == [("flick", "up")], "hàng ô mã nằm dưới màn hình → kéo trang một lần, thấy ô → chạy tiếp", ctx)
        r.stop()
        # chữ Nhật đọc ra rác ĐỔI theo từng lần đọc, có lúc ra từ toàn số («404», «7») → không che trang mã, không bị tưởng là số còn trong ô
        g, r, job, fault, ctx = play("jp", O, PO, ["999999", "111222"], jitter=True, faults=1)
        ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["999999", "111222"] and job["otp"]["seq"] == 2,
           "rác của bộ đọc đổi mỗi lần, có số lẻ → vẫn nhận trang mã, dọn ô, gõ mã thứ hai", ctx)
        r.stop()
        # hộp iOS «save this password» hiện muộn, đè lên trang mã: chữ «password» của hộp không phải ô mật khẩu → không đổ cho khách sai mật khẩu
        g, r, job, fault, ctx = play("jp", O, PO, save_box=True)
        ok(job["status"] == "failed" and fault is True and g.purchases == [] and "không nhận email" not in job["message"],
           "hộp «save this password» che trang mã tiếng Nhật → không bao giờ thành «sai mật khẩu»", ctx)
        r.stop()
        # trang còn nhớ tài khoản khách TRƯỚC (cả dạng có sẵn ô mật khẩu): cú bấm «KONAMI ID khác» bị iOS bỏ qua — một lần → bấm lại; mãi → DỪNG. Không bao
        # giờ gõ gì của khách mới vào trang của khách cũ. (Con trỏ vẽ đè lên dòng đó sau cú bấm: hình mẫu / chữ bị che không được coi là «đã đi»)
        for lang in ("jp", "en"):
            for form in ({}, {"open_pass": True}):
                g, r, job, fault, ctx = play(lang, remember=True, link_dead=1, **form)
                ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and g.link_taps == 2, "%s%s: một cú bấm bị bỏ qua → cất con trỏ, thấy còn dòng đó → bấm lại → đúng tài khoản" % (
                    lang, ", trang có sẵn ô mật khẩu" if form else ""), ctx)
                r.stop()
                g, r, job, fault, ctx = play(lang, remember=True, link_dead=99, **form)
                ok(job["status"] == "failed" and fault is True and g.submits == [] and "@" not in "".join(g.keylog) and PA not in "".join(g.keylog) and g.purchases == []
                   and job["message"].startswith("Lỗi bước đăng nhập"), "%s%s: bấm mãi không ăn → lỗi bước, KHÔNG gõ gì của khách, không báo khách sai mật khẩu" % (
                    lang, ", trang có sẵn ô mật khẩu" if form else ""), ctx)
                r.stop()
                # kịch bản người dùng tự sửa (bước đó bị bỏ / «bỏ qua nếu lỗi»): chốt trong CODE vẫn chặn
                for cut in ("bỏ bước", "optional"):
                    own = konami_steps()
                    k = next(i for i, st in enumerate(own["login"]) if "Another" in str(st.get("text")))
                    own["login"][k:k + 1] = [] if cut == "bỏ bước" else [dict(own["login"][k], optional=True)]
                    g, r, job, fault, ctx = play(lang, remember=True, link_dead=99, steps=own, **form)
                    ok(job["status"] == "failed" and fault is True and g.submits == [] and "@" not in "".join(g.keylog) and PA not in "".join(g.keylog)
                       and "chưa gõ gì của khách" in job["message"], "%s%s, kịch bản %s → chốt trước khi gõ tài khoản chặn" % (lang, ", có sẵn ô mật khẩu" if form else "", cut), ctx)
                    r.stop()
        # kịch bản khai trang KONAMI (`with`) mà ở điểm chặn không đọc ra trang KONAMI → không lặng lẽ bỏ hai chốt; kịch bản không khai → như trước
        for lang in ("jp", "en"):
            g, r, job, fault, ctx = play(lang, drift=True)
            ok(job["status"] == "failed" and fault is True and "@" not in "".join(g.keylog) and g.submits == [] and "chưa gõ gì của khách" in job["message"],
               "%s: bước chốt khai konami.net mà điểm chặn không thấy trang KONAMI → dừng, chưa gõ gì" % lang, ctx)
            r.stop()
        own = konami_steps()
        for st in own["login"]:
            st.pop("with", None)
        g, r, job, fault, ctx = play("en", drift=True, steps=own)
        ok("".join(g.keylog).count(A) == 1 and "chưa gõ gì của khách" not in (job["message"] or ""), "kịch bản KHÔNG khai konami.net → chốt này không xét (như trước)", ctx)
        r.stop()
        # trang mật khẩu hiện tài khoản KHÁC thứ vừa gõ (gõ hụt ký tự) → không gõ mật khẩu
        for lang in ("jp", "en"):
            g, r, job, fault, ctx = play(lang, wrong_user=True)
            ok(job["status"] == "failed" and fault is True and g.submits == [("user", A)] and PA not in "".join(g.keylog) and "chưa gõ mật khẩu" in job["message"],
               "%s: trang mật khẩu không hiện đúng tài khoản vừa gõ → dừng, chưa gõ mật khẩu" % lang, ctx)
            r.stop()
        # mật khẩu gõ hụt: không vào ký tự nào → không gửi; vào một phần → KONAMI báo lỗi cũng không đổ cho khách
        g, r, job, fault, ctx = play("jp", pw_keys=0)
        ok(job["status"] == "failed" and fault is True and g.submits == [("user", A)] and "ô mật khẩu vẫn trống" in job["message"], "tiếng Nhật, ô mật khẩu trống sau khi gõ → chưa gửi, lỗi máy", ctx)
        r.stop()
        g, r, job, fault, ctx = play("jp", pw_keys=3)
        ok(job["status"] == "failed" and fault is True and g.submits == [("user", A), ("pass", PA[:3])] and "không kết luận khách sai" in job["message"],
           "tiếng Nhật, gõ hụt mật khẩu rồi KONAMI báo lỗi → lỗi máy, không báo khách sai mật khẩu", ctx)
        r.stop()
        # bảng cookie đè lên hàng ô mã → «Reject All Cookies» rồi nhận ra trang mã
        g, r, job, fault, ctx = play("jp", O, PO, ["111222"], cookies=True)
        ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["111222"] and "Reject All Cookies" in r.text(), "bảng cookie che hàng ô mã → đóng bằng «Reject All Cookies» → chạy tiếp", ctx)
        r.stop()
        # trang thông báo lạ (không form, không ô mã) → KHÔNG xin mã của khách
        g, r, job, fault, ctx = play("jp", notice=True)
        ok(job["status"] == "failed" and job["otp"]["seq"] == 0 and fault is True and "Không xác định được kết quả đăng nhập" in job["message"] and g.purchases == [],
           "tiếng Nhật ra trang lạ không có ô mã → không xin mã khách, «không xác định được kết quả» như cũ", ctx)
        r.stop()
        # (f) trang lạ không phải form đăng nhập → không gõ gì, máy dừng ngay ở đơn đầu; lời của đơn không đổ cho tiếng Anh / Setup
        for lang in ("jp", "en"):
            g, r, job, fault, ctx = play(lang, odd_page=True)
            ok(job["status"] == "failed" and fault is True and g.submits == [] and "@" not in "".join(g.keylog) and "Setup" not in ctx[-2] + job["message"]
               and "tiếng Anh" not in job["message"], "trang lạ không phải form đăng nhập (%s) → KHÔNG gõ gì của khách, lỗi bước đăng nhập như cũ" % lang, ctx)
            r.stop()
        # … nhãn «E-mail address» có mà không phải tấm web konami.net → bước CHỐT chặn: không gõ gì, máy dừng ngay ở đơn đầu, lời không đổ cho tiếng Anh
        g, r, job, fault, ctx = play("jp", other_host=True)
        ok(job["status"] == "failed" and g.submits == [] and "@" not in "".join(g.keylog) and "không phải form đăng nhập" in job["message"] and "chưa gõ gì của khách" in job["message"]
           and "tiếng Anh" not in job["message"] and wait_until(lambda: not r.running(), 10) and not r.runner.hold_reason(r.name),
           "form lạ ngoài konami.net → bước chốt chặn: không gõ gì của khách, máy dừng ngay, không giữ máy", ctx)
        r.stop()
        # (g) game đang ở một tài khoản → không gõ
        g, r, job, fault, ctx = play("jp", stale_web=True)
        ok(g.submits == [] and not any(A in k for k in g.keylog) and g.purchases == [] and job["status"] != "done" and wait_until(lambda: not r.running(), 10),
           "tiếng Nhật mà game đang ở một tài khoản → điểm chặn giữ: không gõ gì, máy dừng", ctx)
        r.stop()
        # (h) trang lỗi 404 ở cả hai thứ tiếng, sau email / sau mật khẩu → đăng nhập lại một lần
        for lang in ("en", "jp"):
            for stage, sends in (("user", 3), ("pass", 4)):
                g, r, job, fault, ctx = play(lang, web404=stage)
                ok(job["status"] == "done" and paid(g, A) and len(g.submits) == sends and "đang đăng nhập lại (1/1)" in r.text(),
                   "trang lỗi 404 (%s) sau khi gửi %s → đăng nhập lại 1 lần → mua xong" % (lang, "email" if stage == "user" else "mật khẩu"), ctx)
                r.stop()
        # (i) bấm nút mà form không đi: không gõ / gửi lại, không Enter thêm (không gửi đôi), lỗi MÁY — không đổ cho khách sai mật khẩu
        for lang in ("jp", "en"):
            for stage in ("user", "pass"):
                g, r, job, fault, ctx = play(lang, dead_btn=stage, dead_enter=True)
                typed = "".join(g.keylog)
                ok(job["status"] == "failed" and fault is True and g.submits == ([] if stage == "user" else [("user", A)]) and typed.count(A) == 1
                   and typed.count(PA) == (0 if stage == "user" else 1) and getattr(g, "web_enters", 0) == (0 if stage == "user" else 1) and g.btn_taps == (1 if stage == "user" else 2)
                   and g.purchases == [] and (stage == "user" or lang == "en" or "chưa được gửi đi" in job["message"]),
                   "bấm nút không ăn%s (%s, form %s) → lỗi máy, không gõ / bấm / Enter thêm, không báo khách sai mật khẩu" % (
                       "" if stage == "user" else ", Enter cũng không ăn", lang, "email" if stage == "user" else "mật khẩu"), ctx)
                r.stop()
        # nút không thấy (dưới màn hình): form mật khẩu → vẫn Enter, đúng một lần; form email → lỗi bước, KHÔNG Enter (đo thật: Enter không gửi được)
        g, r, job, fault, ctx = play("jp", no_btn="pass")
        ok(job["status"] == "done" and paid(g, A) and g.submits == [("user", A), ("pass", PA)] and g.web_enters == 1 and g.btn_taps == 1,
           "form mật khẩu không thấy nút (cả chữ lẫn hình) → Enter gửi đúng một lần → mua xong", ctx)
        r.stop()
        third_language_tests(play, paid, once, said)
        enter_tests(play, paid, once)
        g, r, job, fault, ctx = play("jp", no_btn="user")
        ok(job["status"] == "failed" and fault is True and g.submits == [] and not getattr(g, "web_enters", 0) and "Login" in job["message"] and "hình mẫu" in job["message"],
           "form email không thấy nút (cả chữ lẫn hình) → lỗi bước, không nhấn Enter", ctx)
        r.stop()
        # email có chữ «login»: bấm đúng NÚT (hình), không bấm vào dòng email
        ml = "mylogin@example.com"
        g, r, job, fault, ctx = play("jp", ml, PA, acc={ml: {"password": PA, "otp": None, "owned": set()}})
        ok(job["status"] == "done" and paid(g, ml) and once(g, ml, PA), "tiếng Nhật, email có chữ «login» → vẫn bấm đúng nút đỏ, gửi một lần", ctx)
        r.stop()
        # trang hết phiên hiện TIẾNG ANH dù trang đăng nhập tiếng Nhật (đo thật): luật chữ «session has expired» thắng ngay, không chờ hết giờ
        acc = {O: {"password": PO, "otp": "111222", "otp_codes": ["111222", "333444"], "owned": set()}}
        g, r, job, fault, ctx = play("jp", O, PO, ["111222", "333444"], acc=acc, otp_dead=1, gone_en=True)
        ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["111222", "333444"] and job["otp"]["seq"] == 2 and "Trang nhập mã báo phiên đã hết hạn" in r.text()
           and "không còn ô nhập mã" not in r.text(), "phiên tiếng Nhật, trang hết phiên tiếng Anh → nhận bằng chữ của luật → đăng nhập lại, mã mới", ctx)
        r.stop()
    finally:
        jobflow.JobFlow.FOREIGN_GRACE = keep_grace
        for k, v in fast.items():
            setattr(jobflow.JobFlow, k, v)
    # hai bước gửi form ở trang tiếng Anh: vẫn là «Tap chữ «Login»» như bản đang chạy thật (lời nhật ký, vị trí); hình mẫu không khớp nút passkey
    lg = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]["login"]
    ok(len(lg) == 20 and [stepexec.describe(lg[i]) for i in (14, 18)] == ["Tap chữ «Login»"] * 2 and [lg[i]["timeout"] for i in (14, 18)] == [5, 5]
       and "else_key" not in lg[14], "20 bước đăng nhập, bước 15 / 19 vẫn là «Tap chữ «Login»» chờ 5 giây; bước 15 không có đường Enter", lg[14:19])
    if hasattr(jobflow, "form_problem"):
        def blank(*extra):
            ls = [("Cancel", 86, 43), ("my.konami.net", 680, 44), ("KONAMI ID", 666, 160), ("KONAMI ID/ E-mail address", 398, 262)] + list(extra)
            return jobflow.form_problem(norm_text(" ".join(x[0] for x in ls)), [{"text": t, "x": x, "y": y, "w": 11 * len(t), "h": 34} for t, x, y in ls])
        free = [blank(), blank(("@", 657, 600)), blank(("@", 64, 353), ("O", 64, 420)), blank(("( @ ).", 1070, 44)), blank(("@2022 Konami Digital Entertainment", 668, 678))]
        held = [blank((t, 900, 620)) for t in ("@gmail.com", "abc@", "truoc@example.com", "abc @example.com", "a_b@")] + [blank(("truoc", 300, 302))]
        ok(not any(free) and all("điền sẵn" in x for x in held), "biểu tượng tròn / dấu © đọc ra «@» lẻ → form trống vẫn được gõ; mẩu giống email («@gmail.com», «abc@», email đủ), "
           "chữ nằm trong ô → vẫn chặn", (free, held))
    if hasattr(jobflow, "same_account"):
        same = jobflow.same_account
        ok(same("thull11809@example.com", "thuIl11809@example.com") and same("thu0072011@example.com", "thu0O72011@example.com") and same("KHACHLl@example.com", "khachli@example.com")
           and same("kbach.moi@example.com", "khach.moi@example.com") and not same("khach1@example.com", "khach2@example.com") and not same("khac@example.com", "khach@example.com")
           and not same("truoc@example.com", "a@example.com") and not same("", "a@example.com"),
           "so tài khoản trên trang với tài khoản vừa gõ: chịu O/0, I/l/1 và một ký tự đọc nhầm; khác chữ số / thừa thiếu ký tự / trống → không khớp")
    # nhận trang từ chữ đọc được thật
    if hasattr(jobflow, "konami_form"):
        F = lambda t: jobflow.konami_form(norm_text(t))
        ok(F("Cancel my.konami.net KONAMIID KONAMIID/E-mailaddress 5KONAMI IDT7> gyt>") == "other" and F("Cancel my.konami.net KONAMI ID/ E-mail address Log In with Another KONAMI ID Login") == "en"
           and F("my.konami.net KONAMI ID/ E-mail address mylogin@example.com gyt>") == "other" and F("KONAMI ID/ E-mail address Login") == ""
           and F("my.konami.net KONAMI ID Passwords Done") == "" and F("my.konami.net Password gyt>") == "other",
           "nhận form KONAMI + ngôn ngữ: chữ «login» trong email không tính, ngoài trang konami.net / chỉ có nút «Passwords» của bàn phím thì không phải form")
        host = "Cancel my.konami.net KONAMI ID KONAMI ID/ E-mail address "
        ok(all(F(host + t) == "other" for t in ("Login dengan KONAMI ID Lain Login", "Login", "Login ATAU", "Login dengan KONAMI ID Lain Password Login", "Iniciar sesion O BIEN",
                                                "Connexion OU", "Dang nhap HOAC", "Entrar OU"))
           and all(F(host + t) == "other" for t in ("Login or", "Login OR Done", "Login 0R Done"))
           and all(F(host + t) == "en" for t in ("Log In with Another KONAMI ID Login", "Log In with Another KONAMI ID Password")),
           "bằng chứng chắc của tiếng Anh chỉ là cụm «Log In with Another…»; «Login» (trang Indonesia cũng ghi vậy), mẩu «or» / «0r» trong chữ thì không")
    form_shape_tests()
    # một lần đọc hụt «Login» ở trang tiếng Anh không bật suy đoán theo cấu trúc
    if hasattr(jobflow.JobFlow, "_page_language"):
        g = WebGame({}, lang="en")
        g.web = "other"
        fl = jobflow.JobFlow(WebNav(g), None, {"id": "J", "items": []}, {"rules": real}, {}, opts={"login_wait": 1})
        fl._page_language(norm_text("Cancel my.konami.net KONAMI ID / E-mail address"))
        ok(fl._foreign is False, "đọc hụt «Login» MỘT lần ở trang tiếng Anh → nhìn lại thấy → vẫn là trang tiếng Anh")
    konami_patch_tests()
    draw_patch_tests()


def third_language_tests(play, paid, once, said):
    """Đơn thật 2026-12-29 (5 đơn hỏng liền trên một máy): tấm web nhớ tài khoản khách trước, hiện tiếng INDONESIA — chữ của bước «KONAMI ID khác» và hình mẫu tiếng
    Nhật đều không khớp. Mọi ngôn ngữ chữ Latin phải đi hết đơn bằng cấu trúc, với kịch bản đang cài, không khai thêm gì."""
    A, O, PA, PO = "a@example.com", "otp@example.com", "PassA#1", "PassB#2"
    clean = lambda g: g.submits == [] and "@" not in "".join(g.keylog) and PA not in "".join(g.keylog) and g.purchases == []
    for lang in ("id", "es"):
        g, r, job, fault, ctx = play(lang, O, PO, ["111222"], remember=True)
        ok(job["status"] == "done" and paid(g, O) and once(g, O, PO) and g.link_taps == 1 and g.k_submits == ["111222"] and job["otp"]["seq"] == 1
           and r.text().count(said) == 1 and "hàng 6 ô mã" in r.text() and "truoc@" not in r.text(),
           "%s, trang nhớ tài khoản: bấm «KONAMI ID khác» theo cấu trúc → form trống → đăng nhập → nhận trang mã bằng hàng ô → mua xong; gõ / gửi một lần" % lang, ctx)
        r.stop()
        g, r, job, fault, ctx = play(lang)
        ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and not getattr(g, "link_taps", 0) and r.text().count(said) == 1,
           "%s, form trống sẵn: không bấm dòng liên kết nào → mua xong" % lang, ctx)
        r.stop()
        g, r, job, fault, ctx = play(lang, pw="Sai#1", faults=1)
        ok(job["status"] == ("failed" if OLD_SHOP else "paused") and g.purchases == [] and fault in (None, False) and len(g.submits) == 2 and job["otp"]["seq"] == 0,
           "%s sai mật khẩu → hộp báo lỗi nền hồng → đường «sai tài khoản», không lỗi máy" % lang, ctx)
        r.stop()
        g, r, job, fault, ctx = play(lang, O, PO, ["999999", "111222"], faults=1)
        ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["999999", "111222"] and job["otp"]["seq"] == 2 and "mã sai" in r.text(),
           "%s mã sai → ô viền đỏ → xin mã mới → mua xong" % lang, ctx)
        r.stop()
    g, r, job, fault, ctx = play("id", web404="pass")
    ok(job["status"] == "done" and paid(g, A) and len(g.submits) == 4, "id, trang lỗi 404 → đăng nhập lại một lần", ctx)
    r.stop()
    acc = {O: {"password": PO, "otp": "111222", "otp_codes": ["111222", "333444"], "owned": set()}}
    g, r, job, fault, ctx = play("id", O, PO, ["111222", "333444"], acc=acc, otp_dead=1)
    ok(job["status"] == "done" and paid(g, O) and g.k_submits == ["111222", "333444"] and job["otp"]["seq"] == 2, "id, trang mã hết phiên → đăng nhập lại, mã mới", ctx)
    r.stop()
    # cú bấm vào liên kết hụt: bấm lại có giới hạn; hết lượt / không thấy liên kết → dừng, chưa gõ gì. Cả dạng có sẵn ô mật khẩu
    for form in ({}, {"open_pass": True}):
        name = ", có sẵn ô mật khẩu" if form else ""
        for dead in (1, 2):
            g, r, job, fault, ctx = play("id", remember=True, link_dead=dead, **form)
            ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and g.link_taps == dead + 1, "id%s: %d cú bấm liên kết bị bỏ qua → bấm lại → đúng tài khoản" % (name, dead), ctx)
            r.stop()
        g, r, job, fault, ctx = play("id", remember=True, link_dead=99, **form)
        ok(job["status"] == "failed" and fault is True and clean(g) and g.link_taps == 3 and "chưa gõ gì của khách" in job["message"], "id%s: bấm mãi không ăn → 3 lần rồi dừng, KHÔNG gõ gì" % name, ctx)
        r.stop()
        g, r, job, fault, ctx = play("id", remember=True, no_link=True, **form)
        ok(job["status"] == "failed" and fault is True and clean(g) and not getattr(g, "link_taps", 0) and "chưa gõ gì của khách" in job["message"], "id%s: không thấy liên kết → dừng, KHÔNG gõ gì" % name, ctx)
        r.stop()
    # email cũ có chữ «konami»: bấm đúng liên kết, không bấm vào ô
    g, r, job, fault, ctx = play("id", remember="konami.id@example.com")
    ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and g.link_taps == 1, "id, tài khoản cũ có chữ «konami id» → vẫn bấm đúng dòng liên kết", ctx)
    r.stop()
    # mẩu «or» / «0R» rác không biến trang Indonesia thành tiếng Anh; dòng ngăn bị đọc đúng thành «0R» thì trang mật khẩu sửa lại — trước khi cần tới (mã / sai mật khẩu)
    for beh, name in (({"or_junk": True}, "có mẩu «or» rác"), ({"or_misread": True}, "dòng ngăn đọc nhầm thành «0R»")):
        g, r, job, fault, ctx = play("id", O, PO, ["111222"], remember=True, **beh)
        ok(job["status"] == "done" and paid(g, O) and once(g, O, PO) and g.k_submits == ["111222"] and r.text().count(said) == 1 and "hàng 6 ô mã" in r.text(),
           "id, %s → vẫn chạy theo cấu trúc, nhận được trang mã → mua xong" % name, ctx)
        r.stop()
        g, r, job, fault, ctx = play("id", pw="Sai#1", faults=1, **beh)
        ok(job["status"] == ("failed" if OLD_SHOP else "paused") and fault in (None, False) and len(g.submits) == 2, "id, %s, sai mật khẩu → vẫn ra «sai tài khoản»" % name, ctx)
        r.stop()
    g, r, job, fault, ctx = play("en", O, PO, ["111222"], or_junk=True)
    ok(job["status"] == "done" and paid(g, O) and once(g, O, PO) and "cấu trúc" not in r.text(), "tiếng Anh không đổi: không bị coi là tiếng khác", ctx)
    r.stop()
    g, r, job, fault, ctx = play("en", O, PO, ["999999", "111222"], no_link_pass=True)
    ok(job["status"] == "done" and paid(g, O) and once(g, O, PO) and g.k_submits == ["999999", "111222"], "tiếng Anh mà trang mật khẩu không đọc ra dòng liên kết → luật bằng chữ vẫn chạy → mua xong", ctx)
    r.stop()
    # kịch bản không có bước «KONAMI ID khác»: tiếng Anh / Nhật cũng tự sang form trống
    for lang in ("en", "jp"):
        own = konami_steps()
        own["login"] = [st for st in own["login"] if "Another" not in str(st.get("text"))]
        g, r, job, fault, ctx = play(lang, remember=True, steps=own)
        ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and g.link_taps == 1 and (lang == "jp" or "cấu trúc" not in r.text()), "%s, kịch bản thiếu bước đó → vẫn sang form trống" % lang, ctx)
        r.stop()


def enter_tests(play, paid, once):
    """Gửi mật khẩu bằng phím Enter (chủ dự án chốt 2026-12-30): Enter một lần; chỉ khi trang chắc chắn y nguyên mới bấm nút, một lần. Không bao giờ gửi hai lần."""
    A, PA = "a@example.com", "PassA#1"
    for lang in ("en", "jp", "id", "es"):
        g, r, job, fault, ctx = play(lang, dead_enter=True)
        ok(job["status"] == "done" and paid(g, A) and once(g, A, PA, 2) and "Trang không đổi trong" in r.text() and "chưa được gửi" not in r.text(), "%s: Enter không ăn → bấm nút đúng một lần → mua xong" % lang, ctx)
        r.stop()
        for shown in (True, False):
            wait = 4.0 if shown else 0.7
            g, r, job, fault, ctx = play(lang, slow=(wait, shown))
            ok(job["status"] == "done" and paid(g, A) and once(g, A, PA) and "Trang không đổi trong" not in r.text(),
               "%s: Enter ăn mà trang đi chậm (%s) → không gửi lần nữa" % (lang, "đang tải lâu, có vạch tiến trình" if shown else "chưa có dấu gì"), ctx)
            r.stop()
    g, r, job, fault, ctx = play("id", dead_enter=True, no_btn="pass")
    ok(job["status"] == "failed" and fault is True and g.submits == [("user", A)] and g.web_enters == 1 and "không thấy nút gửi" in job["message"] and not getattr(g, "link_taps", 0),
       "Enter không ăn, nút khuất → lỗi máy; không Enter lần hai, không bấm nhầm dòng «Login dengan KONAMI ID Lain»", ctx)
    r.stop()
    # không đếm chắc được ký tự → bấm nút như cũ; nút khuất → phím thay. Không bao giờ bấm nhầm dòng «… KONAMI ID …» (có chữ «Log in») ở phía trên
    for lang in ("en", "id", "es", "jp"):
        for hidden in (False, True):
            g, r, job, fault, ctx = play(lang, pw_keys=3, faults=1, **({"no_btn": "pass"} if hidden else {}))
            ok(not getattr(g, "link_taps", 0) and [s[0] for s in g.submits] == ["user", "pass"] and g.btn_taps == (1 if hidden else 2) and getattr(g, "web_enters", 0) == (1 if hidden else 0)
               and g.purchases == [], "%s, ô thiếu ký tự, nút %s → %s, đúng một lần; không bấm dòng liên kết" % (lang, "khuất" if hidden else "đang hiện", "phím Enter" if hidden else "bấm nút"), ctx)
            r.stop()
    # trang đi ĐÚNG lúc con trỏ đang tới nút (Enter ăn rất chậm, không dấu hiệu gì) → lúc tới nơi trang đã khác → không bấm
    g = WebGame({A: {"password": PA, "otp": None, "owned": set()}}, lang="en")
    g.web, g.pending_user, g.typed["pass"], g.focus = "pass", A, PA, "pass"
    nav = WebNav(g)
    fl = jobflow.JobFlow(nav, None, {"id": "J", "items": []}, {"rules": []}, {}, opts={"login_wait": 1})
    fl._password_typed(PA)
    fl._enter_for = {"type": "tap_text", "text": "Login", "timeout": 0}
    real = fl._send_spot

    def late(*a, **k):
        at = real(*a, **k)
        g._send()
        return at
    fl._send_spot = late
    fl._after_enter({})
    ok(g.submits == [("pass", PA)] and not getattr(g, "btn_taps", 0) and g.clicks == 0, "trang đi đúng lúc sắp bấm nút → không bấm, không gửi lần hai", (g.submits, g.clicks))


def form_shape_tests():
    """Các hàm nhận trang theo cấu trúc: dòng liên kết, khối nút đỏ, «form còn y nguyên»."""
    L = lambda t, x, y: {"text": t, "x": x, "y": y, "w": 13 * len(t), "h": 36}
    form = [L("KONAMI", 135, 116), L("KONAMI ID", 665, 250), L("KONAMI ID/ E-mail address", 398, 353), L("konami.id cu@example.com", 433, 392)]
    link = L("Login dengan KONAMI ID Lain", 667, 471)
    f = jobflow.other_id_line
    ok(f(form + [link]) is link and f(form) is None and f(form + [L("(C) Konami Digital Entertainment KONAMI ID", 667, 480)]) is None and f(form + [link, L("Buat KONAMI ID", 667, 520)]) is None
       and f(form + [L("Buat KONAMI ID", 667, 640)]) is None and f([L("KONAMI ID", 665, 250), link]) is None,
       "dòng «KONAMI ID khác»: ngay dưới ô; không lấy tiêu đề, chữ trong ô, dòng bản quyền, dòng ở xa; hai dòng → không chọn bừa")
    E = jobflow.english_or
    btn = L("Login", 667, 528)
    ok(E(form + [btn, L("OR", 667, 641)]) and E([btn, L("0R", 668, 640)])
       and not any(E(ls) for ls in ([btn], [L("OR", 667, 641)], [btn, L("OR", 667, 415)], [btn, L("or", 1200, 131)], [btn, L("0R", 300, 641)], [btn, L("OR", 667, 560)],
                                    [btn, L("Masuk or", 667, 641)], [btn, L("ATAU", 667, 641)], [link, L("OR", 667, 584)], [L("Iniciar sesion", 667, 528), L("OR", 667, 641)], [], None)),
       "dòng ngăn «OR»: nguyên một dòng, thẳng cột, ngay dưới nút «Login»; mẩu «or» ở chỗ khác / trong câu / không có nút → không tính")
    # nút gửi ở trang mật khẩu: không bao giờ là dòng có «KONAMI ID», không phải email có chữ «login»
    blank = np.full((750, 1334, 3), 255, np.uint8)
    fl = jobflow.JobFlow(WebNav(WebGame({}, lang="en")), None, {"id": "J", "items": []}, {"rules": []}, {}, opts={"login_wait": 1})
    pw = [L("KONAMI ID/ E-mail address", 398, 293), L("login@example.com", 380, 332), L("Log In with Another KONAMI ID", 667, 410), L("Password", 296, 539)]
    st = {"type": "tap_text", "text": "Login|Log In", "else_key": "enter"}
    ok(fl._send_spot(st, blank, pw) is None and fl._send_spot(st, blank, pw + [L("Log In with Another KONAMI ID", 667, 640)]) is None
       and fl._send_spot(st, blank, pw + [L("Login", 667, 640)]) == ((667, 640), "text") and fl._send_spot(st, blank, []) is None,
       "nút «Login» ở trang mật khẩu: chỉ nhận dòng riêng của nút; nút khuất → không lấy «Log In with Another KONAMI ID» / email có chữ «login»")
    img = np.full((750, 1334, 3), 255, np.uint8)
    img[482:574, 201:1133] = (34, 33, 166)
    img[700:750, 201:1133] = (34, 33, 166)               # nút thứ hai bị mép màn hình cắt
    cv2.putText(img, "Connexion", (590, 536), cv2.FONT_HERSHEY_SIMPLEX, 1, (255, 255, 255), 2)
    ok(jobflow.send_button(img, 384)[:2] == (667, 528) and jobflow.send_button(img, 600) is None and jobflow.send_button(np.full((750, 1334, 3), 255, np.uint8), 0) is None,
       "nút gửi theo khối đỏ: đúng giữa nút dưới ô nhập; nút bị cắt / không có → không nhận", jobflow.send_button(img, 384))
    img[640:750], img[482:530] = 255, 255                # nút gửi bị che mất nửa trên, dưới nó là một nút đỏ khác đủ cỡ
    img[640:732, 201:1133] = (34, 33, 166)
    half = jobflow.send_button(img, 384)
    img[482:574, 201:1133] = (34, 33, 166)
    img[415:418, 201:1133] = (34, 33, 166)               # viền đỏ mỏng của ô nhập phía trên nút
    ok(half is None and jobflow.send_button(img, 384)[1] == 528, "nút gửi bị che một phần → không nhận, KHÔNG lấy nút đỏ khác bên dưới; viền đỏ mỏng của ô không tính", half)


def open_wait_tests():
    """Chờ game mở ×3 (đơn thật 2026-12-29: game đứng ở logo hơn 2 phút, tool bỏ sau ~120 giây)."""
    print("\n== Chờ game mở 180 giây: không bị trần nào cắt, thấy chữ là đi ngay, Dừng ăn ngay; bộ vá nâng đúng 5 bước ==")
    import subprocess, types
    T, sent = [0.0], []
    sees = lambda at: types.SimpleNamespace(screenshot=lambda: np.zeros((8, 8, 3), np.uint8), read_text=lambda img=None, **k: "Konami Digital Entertainment" if T[0] >= at else "logo",
                                            text_lines=lambda img=None: [], find_text=lambda *a, **k: None)
    navs = lambda at, **k: types.SimpleNamespace(e=sees(at), h=types.SimpleNamespace(send=lambda *a, **kk: sent.append(a) or "OK"), **k)
    steps = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
    five = [steps["login"][2], steps["login"][3], steps["nav"][1], steps["nav"][2], steps["nav"][4]]
    ok([st["timeout"] for st in five] == [180] * 5 and [st.get("until") or st.get("text") for st in five] == ["Konami Digital Entertainment"] * 4 + ["Shop"]
       and max([st.get("timeout") or 0 for p in ("purchase", "after", "otp", "finish") for st in steps.get(p) or []]) <= 40, "kịch bản mặc định: đúng 5 bước chờ game mở = 180 giây, chặng mua không đổi")
    real, real_sleep = stepexec.time, stepexec._sleep

    def nap(sec, abort=None):
        if abort and abort():
            raise stepexec.Aborted()
        T[0] += max(0.01, sec)
    stepexec.time = types.SimpleNamespace(time=lambda: T[0], sleep=lambda s: nap(s), monotonic=lambda: T[0], strftime=time.strftime)
    stepexec._sleep = nap
    try:
        def go(st, at, abort=None, **k):
            T[0] = 0.0
            res = stepexec.exec_step(navs(at, **k), dict(st, ai_after=0), {}, abort)
            return res[0], T[0], res[1]
        a, b, c, d = go(five[0], 150), go(five[1], 150), go(five[0], 999), go(five[1], 999)
        ok(a[0] and 150 <= a[1] < 160 and "không có gì phải xử lý" in a[2] and b[0] and 150 <= b[1] < 153 and 180 <= c[1] < 184 and "bỏ qua" in c[2] and not d[0] and 180 <= d[1] < 183,
           "màn tiêu đề hiện ở giây 150 → hai bước đi tiếp ngay; không hiện → chờ đủ 180 giây rồi mới thôi", (a, b, c, d))
        m = go(dict(five[0], timeout=180), 999, buying=True)
        ok(120 <= m[1] < 124, "giai đoạn MUA giữ trần cũ 120 giây", m)
        stops = []
        for st in five[:2]:
            T[0] = 0.0
            try:
                stepexec.exec_step(navs(999), dict(st, ai_after=0), {}, lambda: T[0] > 5)
            except stepexec.Aborted:
                stops.append(T[0])
        ok(len(stops) == 2 and max(stops) < 7, "bấm Dừng giữa lúc chờ → dừng ngay", stops)
    finally:
        stepexec.time, stepexec._sleep = real, real_sleep
    tmp = tempfile.mkdtemp(prefix="patch10-")
    try:
        p = os.path.join(tmp, "groups.json")
        d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))
        want, s = json.loads(json.dumps(d)), d[0]["scripts"][0]["orders"]["steps"]
        for st in (s["login"][2], s["login"][3], s["nav"][1], s["nav"][2], s["nav"][4]):
            st["timeout"] = 60
            if "note" in st:
                st["note"] = st["note"].replace("tối đa 180 giây", "tối đa 60 giây")
        run = lambda *a: subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(APP), "ops", "may-phu", "ipf_patch_data.py"), p, *a], capture_output=True, encoding="utf-8", timeout=60).stdout
        put = lambda: json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        put()
        dry, first, second = run("--dry"), run(), run()
        ok("so cho sua: 5" in dry and "so cho sua: 5" in first and "so cho sua: 0" in second and json.load(open(p, encoding="utf-8")) == want
           and len([x for x in os.listdir(tmp) if ".bak-data-" in x]) == 1, "bộ vá mục 10: 5 bước 60 → 180, chạy lại 0, ra đúng kịch bản mặc định, sao lưu một lần", (dry[-200:], second[-100:]))
        s["login"][2]["timeout"], s["login"][3]["timeout"] = 240, 180
        s["nav"][2].pop("timeout")
        put()
        out, got = run(), json.load(open(p, encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
        ok("so cho sua: 2" in out and got["login"][2]["timeout"] == 240 and "timeout" not in got["nav"][2] and "CANH BAO" in out, "bước đang chờ lâu hơn → giữ nguyên; bước không ghi số giây → cảnh báo, không đụng", out[-300:])
        # thiếu bước / `until` ghi khác dạng → nêu đúng bước đó, không im lặng, không đoán
        d = json.loads(json.dumps(want))
        s = d[0]["scripts"][0]["orders"]["steps"]
        warns = lambda text: [x for x in text.splitlines() if x.startswith("CANH BAO") and "THIEU" in x]
        put()
        clean = warns(run())
        s["login"][2].update(until="Konami Digital Entertainment|(C) Konami", timeout=60)
        s["nav"][4].update(until="shop", timeout=60)
        s["nav"].pop(2)
        put()
        out, got = run(), json.load(open(p, encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
        w = warns(out)
        ok(clean == [] and len(w) == 3 and "so cho sua: 0" in out and got["login"][2]["timeout"] == 60
           and any("dang nhap" in x and "nếu thấy" in x and "buoc 3 ghi «Konami Digital Entertainment|(C) Konami»" in x for x in w)
           and any("| nav THIEU" in x and "«Shop»" in x and "«shop»" in x for x in w) and any("| nav THIEU" in x and "chờ chữ «Konami Digital Entertainment»" in x for x in w),
           "không tìm đủ 5 bước (`until` khác dạng, bước bị xoá) → CANH BAO nêu từng bước thiếu + chữ đang ghi; đủ 5 bước → không cảnh báo", (clean, w))
        d.append({"id": "khac", "name": "Game khác", "scripts": [{"name": "x", "orders": {"steps": {"login": [{"type": "tap_text", "text": "Login"}], "nav": []}}}]})
        put()
        ok(len(warns(run())) == 3, "kịch bản game khác (không phải KONAMI) → không cảnh báo thừa")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class DialogNav:
    """Máy giả có hộp thoại phớt lờ cú bấm. `dialogs` = [(chữ, nút)] hiện nối nhau; hộp đang hiện chỉ nhận cú bấm thứ `eats` của nó (None = không bao giờ), đóng
    chậm `lag` giây; `at` = giây hộp đầu hiện ra; `leave` = tự đóng lúc con trỏ đang đi bấm lần thứ mấy. Trang phía sau (`behind`) có nút CÙNG CHỮ, CÙNG CHỖ:
    cú bấm nào rơi xuống đó vào `stray`. Đưa con trỏ tới nơi mất `travel` giây rồi mới gọi hàm kiểm, như Nav thật. `misses` = các lượt đưa con trỏ KHÔNG tới
    đích (chưa gửi lệnh bấm nào); `mute` = các lệnh bấm mà board im lặng (không rõ đã bấm hay chưa). `off` = (lượt, trạng thái): từ lượt đó con trỏ hụt hết và
    lệnh `status` nhận câu trả lời đó ("" = board im, None = cổng lỗi); `blank` = các lần chụp (đếm từ lượt con trỏ hụt đầu tiên) mà bộ đọc không ra chữ nào;
    `dim` = như `blank` nhưng chỉ đọc hụt chữ NÚT; `why` = lời ghi vào nav.miss của lượt hụt; `haze` = như `blank` nhưng đếm từ cú bấm đầu tiên."""

    off, blank, dim, shots, asked, why, haze, since = None, (), (), 0, 0, "con trỏ dừng lệch đích", (), 0

    def __init__(self, clock, dialogs, eats=1, lag=0.0, at=0.0, leave=None, travel=15.0, behind="my.konami.net E-mail address Continue Buy OK", misses=(), mute=()):
        self.T, self.dialogs, self.eats, self.lag, self.at, self.leave, self.travel, self.behind = clock, list(dialogs), eats, lag, at, leave, travel, behind
        self.e, self.h, self.clicks, self.stray, self.on_box, self.trips, self.shut = self, self, 0, 0, 0, 0, None
        self.misses, self.mute, self.trace, self.kept = misses, mute, [], []
        clock[0] = 0.0

    def _keep_miss(self, x, y):
        self.kept.append(list(self.trace))

    def now(self):
        if self.shut is not None and self.T[0] >= self.shut:                 # hộp vừa nhận cú bấm nay đã đóng hẳn → hộp kế (nếu có)
            self.dialogs, self.shut, self.on_box = self.dialogs[1:], None, 0
        return " ".join(self.dialogs[0]) if self.dialogs and self.T[0] >= self.at else self.behind if not self.dialogs else "Data Transfer"

    def screenshot(self):
        self.T[0] += 0.3
        if any(t <= self.trips for t in self.misses):
            self.shots += 1
        self.since += bool(self.clicks)
        return {"txt": "" if self.shots in self.blank or self.since in self.haze else self.now(), "dim": self.shots in self.dim}

    def read_text(self, img=None, **kw):
        return img["txt"]

    def text_lines(self, img=None, **kw):
        return []

    def find_text(self, needle, img=None, **kw):
        return ((760, 430) if len(needle) < 12 else (667, 300)) if norm_text(needle) in norm_text(img["txt"]) and not (img.get("dim") and len(needle) < 12) else None

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.trips += 1
        self.T[0] += self.travel
        if self.leave == self.trips:
            self.dialogs = self.dialogs[1:]
        self.trace = ["lượt %d" % self.trips]
        if self.trips in self.misses or self.off and self.trips >= self.off[0]:
            self.miss = self.why
            return False
        if verify is not None and not verify(self.screenshot()):
            self.miss = stepexec.VANISHED
            return False
        return True

    def send(self, cmd, wait=0.5):
        if cmd == "status":
            self.asked += 1
            if self.off and self.trips >= self.off[0]:
                if self.off[1] is None:
                    raise OSError("cổng COM lỗi")
                return self.off[1]
            return "OK ble=connected"
        if cmd == "click":
            self.clicks += 1
            if self.clicks in self.mute:
                return ""
            if not self.dialogs:
                self.stray += 1
            else:
                self.on_box += 1
                if self.on_box == self.eats:
                    self.shut = self.T[0] + self.lag
        return "OK " + cmd


def sign_in_step(steps):
    return next(st for st in steps["login"] if st.get("type") == "tap_if" and "konami.net" in str(st.get("text")))


def sign_in_tests():
    """Hộp «"konami.net" to Sign In» chỉ nhận khoảng 1/4 số cú bấm (đo thật 2026-12-30): bấm lại tối đa 20 lần, hộp đóng là dừng; giai đoạn MUA không đổi."""
    print("\n== Hộp «konami.net» phớt lờ cú bấm: bấm lại tối đa 20 lần, đóng ở lần nào dừng ở lần đó; giai đoạn mua giữ số lần cũ ==")
    import contextlib, types
    step = sign_in_step(json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"])
    ok(step["repeat"] == 20 == stepexec.IF_REPEAT_MAX and stepexec.IF_REPEAT == 2 and stepexec.IF_REPEAT_BUY == 10 and step["timeout"] == 40, "kịch bản mặc định khai 20 lần = trần của bộ chạy",
       (step["repeat"], stepexec.IF_REPEAT_MAX))
    BOX = [('"eFootball" Wants to Use "konami.net" to Sign In', "Cancel Continue")]
    T, real = [0.0], (stepexec.time, stepexec._sleep)

    def nap(sec, abort=None):
        if abort and abort():
            raise stepexec.Aborted()
        T[0] += max(0.01, sec)
    stepexec.time = types.SimpleNamespace(time=lambda: T[0], sleep=nap, monotonic=lambda: T[0], strftime=time.strftime)
    stepexec._sleep = nap
    try:
        bad = []
        for k in range(1, 21):
            for lag in (0.0, 1.5, 3.0):                      # đóng ngay / còn thấy ở lần nhìn đầu sau cú bấm / còn thấy cả ở lần nhìn lại
                n = DialogNav(T, BOX, eats=k, lag=lag, at=39.0)
                r = stepexec.exec_step(n, step, {})
                if not r[0] or n.clicks != k or n.stray:
                    bad.append((k, lag, r, n.clicks, n.stray))
        ok(not bad, "hộp hiện ở giây 39 (chờ tối đa 40), nhận cú bấm thứ 1…20, đóng ngay hay đóng chậm → bấm đúng chừng ấy lần, không cú nào rơi xuống trang phía sau", bad[:4])
        bad = []
        # hộp tự đi đúng lúc con trỏ đang đi bấm lần k → lần đó không bấm. Trang phía sau ở đây là form KONAMI (không có nút «Continue»): ngoài giai đoạn mua, lúc con
        # trỏ tới nơi chỉ kiểm CHỮ NÚT còn đúng chỗ — trang sau có nút cùng chữ, cùng chỗ thì lớp kiểm này không phân biệt được
        for k in range(1, 21):
            n = DialogNav(T, BOX, eats=None, leave=k, behind="Cancel my.konami.net KONAMI ID E-mail address Login")
            r = stepexec.exec_step(n, step, {})
            if not r[0] or n.clicks != k - 1 or n.stray:
                bad.append((k, r, n.clicks, n.stray))
        ok(not bad, "hộp tự đóng lúc con trỏ đang đi bấm lần 1…20 → cú đó không được bấm, bước xong", bad[:4])
        n = DialogNav(T, BOX, eats=None, at=39.0)
        r = stepexec.exec_step(n, step, {})
        ok(not r[0] and n.clicks == 20 and "20 lần" in r[1] and "không đóng" in r[1] and T[0] <= 40 + 20 * (n.travel + 6), "hộp không bao giờ đóng → dừng sau đúng 20 cú, bước hỏng (%d giây khi mỗi lần đưa con trỏ %g giây)"
           % (T[0], n.travel), (r, n.clicks, T[0]))
        n = DialogNav(T, BOX, eats=None)
        try:
            stepexec.exec_step(n, step, {}, lambda: n.clicks >= 5)
            stopped = False
        except stepexec.Aborted:
            stopped = True
        ok(stopped and n.clicks == 5, "bấm Dừng giữa lúc bấm lại → dừng ngay, không bấm thêm", n.clicks)

        # Con trỏ KHÔNG tới đích (chưa gửi lệnh bấm): tính một lượt rồi thử tiếp, `repeat` khai ở bước (dạng gọn / `cases`) hay ở trường hợp đều như nhau
        one = {"text": step["text"], "tap": step["tap"]}
        forms = [step, {"type": "tap_if", "timeout": 40, "repeat": 20, "cases": [one]}, {"type": "tap_if", "timeout": 40, "cases": [dict(one, repeat=20)]}]
        many_miss = [(), (1,), (2,), (10,), (20,), (1, 2), (1, 2, 3), (4, 5), (4, 5, 6), (1, 5, 9, 13), tuple(range(1, 21, 2)), (1, 2, 4, 5, 7, 8, 10, 11), (19, 20), tuple(range(1, 99))]

        def expect(misses, eats):
            """(xong?, số cú bấm, số lượt đưa con trỏ): 20 lượt, lượt hụt cũng tính; 3 lượt hụt LIỀN nhau thì thôi, một cú bấm đã gửi thì đếm lại từ 0."""
            clicks = run = 0
            for t in range(1, 21):
                run = run + 1 if t in misses else 0
                clicks += t not in misses
                if run == 3 or clicks == eats and not run:
                    return run != 3, clicks, t
            return False, clicks, 20
        bad = []
        for misses in many_miss:
            for eats in (1, 4, None):
                got = []
                for st in forms:
                    n = DialogNav(T, BOX, eats=eats, misses=misses)
                    got.append((stepexec.exec_step(n, st, {}), n.clicks, n.trips, n.stray, n.kept, round(T[0], 2)))
                (res, clicks, trips, stray, kept, _), miss = got[0], len([t for t in misses if t <= got[0][2]])
                if got[0] != got[1] or got[0] != got[2] or (res[0], clicks, trips) != expect(misses, eats) or stray \
                        or miss and ("%d lượt con trỏ không tới đích" % miss not in res[1] or clicks > 1 and "%d lần" % clicks not in res[1]) or not miss and "con trỏ" in res[1] \
                        or len(set(map(str, got[0][4]))) != len(got[0][4]):
                    bad.append((misses, eats, got))
        ok(not bad, "con trỏ hụt ở lượt 1 / giữa / cuối / 2 lượt liền / xen kẽ → thử tiếp trong trần 20 lượt; 3 lượt liền → thôi; ba cách khai y hệt nhau; lời báo tách số cú bấm thật và số lượt "
           "con trỏ hụt; mỗi cú bấm chỉ lưu bằng chứng một lần", bad[:2])
        import notify
        bad = []
        for off, word in (("OK ble=disconnected", "Bluetooth chưa nối"), ("", "board ESP32 không trả lời"), ("ERR gì đó", "Bluetooth chưa nối"), (None, "cổng serial lỗi")):
            for at in (1, 4):
                for st in forms:
                    n = DialogNav(T, BOX, eats=None)
                    n.off = (at, off)
                    r = stepexec.exec_step(n, st, {})
                    if r[0] or (n.trips, n.clicks) != (at, at - 1) or not r[1].startswith(word if off is not None else "board ESP32") or word not in r[1] or not notify.link_trouble(r[1]) \
                            or "đã bấm thật %d lần, 1 lượt con trỏ không tới đích" % (at - 1) not in r[1]:
                        bad.append((off, at, r, n.trips, n.clicks))
        ok(not bad, "Bluetooth rớt / board im / board trả lời lạ / cổng lỗi lúc con trỏ hụt → hỏng ngay ở lượt đó, nêu đúng nguyên nhân kết nối, không đưa con trỏ đi nữa", bad[:3])
        n = DialogNav(T, BOX, eats=None)
        n.off, n.why, n.blank, n.misses = (1, "OK ble=disconnected"), stepexec.LOST, (1,), (1,)
        r = stepexec.exec_step(n, step, {})
        ok(not r[0] and (n.trips, n.clicks) == (1, 0) and r[1].startswith("Bluetooth"),
           "mất dấu con trỏ vì Bluetooth rớt → không đưa lại lần nào (kể cả lượt đưa lại bên trong cú bấm), khung hình đầu đọc hụt cũng vậy", (r, n.trips))
        for why in (stepexec.LOST, stepexec.OFFSCREEN):      # giai đoạn mua / bước không khai `repeat`: không hỏi board, số lượt đưa con trỏ như cũ
            n = DialogNav(T, BOX, eats=None, misses=range(1, 99))
            n.why = why
            r = stepexec.exec_step(n, {k: v for k, v in step.items() if k != "repeat"}, {})
            m = DialogNav(T, BOX, eats=None, misses=range(1, 99))
            m.why, m.buying = why, True
            q = stepexec.exec_step(m, step, {})
            ok(not r[0] and not q[0] and (n.trips, n.asked, m.trips, m.asked) == (2 if why == stepexec.LOST else 1 + stepexec.OFFSCREEN_TRIES, 0, 1, 0),
               "«%s»: bước không khai `repeat` và giai đoạn mua giữ nguyên số lượt đưa con trỏ, không hỏi thêm board" % why[:30], (r, n.trips, n.asked, q, m.trips, m.asked))
        n = DialogNav(T, BOX, eats=None, misses=range(1, 99))
        r = stepexec.exec_step(n, step, {})
        ok(not r[0] and n.trips == stepexec.IF_MISS_MAX == 3 and not notify.link_trouble(r[1]) and "3 lượt liền" in r[1] and T[0] < 3 * (n.travel + 6),
           "không bao giờ thấy con trỏ mà board vẫn tốt → thôi sau 3 lượt (%d giây khi mỗi lượt %g giây), không đổ cho kết nối" % (T[0], n.travel), (r, n.trips, T[0]))
        bad = []
        for st in forms:
            for why, looks in (("con trỏ dừng lệch đích", 5), (stepexec.VANISHED, 4)):
                for part in ("blank", "dim"):                # đọc hụt cả khung / chỉ chữ nút
                    for j in range(1, looks + 1):            # MỘT khung hình đọc hụt ở bất cứ lần nhìn nào từ lúc con trỏ hụt tới cú bấm kế
                        n = DialogNav(T, BOX, eats=2, misses=(1,))
                        n.why = why
                        setattr(n, part, (j,))
                        r = stepexec.exec_step(n, st, {})
                        if not r[0] or n.clicks != 2 or n.dialogs or "%d lượt con trỏ không tới đích" % (n.trips - n.clicks) not in r[1]:
                            bad.append((part, why[:20], j, r, n.clicks, n.trips))
        ok(not bad, "sau lượt con trỏ hụt, một khung hình đọc hụt chữ → không kết luận «hộp đã đóng», vẫn bấm tiếp tới khi đóng thật", bad[:3])
        bad, spent = [], []
        for st in forms + [{k: v for k, v in step.items() if k != "repeat"}]:
            for j in range(1, 5):                            # cú bấm đầu bị phớt lờ, rồi MỘT khung hình đọc trống ở một trong các lần nhìn kế
                n = DialogNav(T, BOX, eats=2)
                n.haze = (j,)
                r = stepexec.exec_step(n, st, {})
                if not r[0] or n.clicks != 2 or n.dialogs or n.stray:
                    bad.append((j, r, n.clicks, n.stray))
            n = DialogNav(T, BOX, eats=1)
            r = stepexec.exec_step(n, st, {})
            spent.append((r[0], n.clicks, round(T[0], 1)))
        ok(not bad and all(x[:2] == (True, 1) and x[2] < 21 for x in spent), "sau một cú bấm THẬT, một khung hình đọc trống → nhìn lần nữa, còn hộp thì bấm tiếp; bấm ăn ngay thì chỉ thêm ~1,3 giây", (bad[:3], spent))
        two = {"type": "tap_if", "timeout": 40, "cases": [{"text": "Hop thoai so 01", "tap": "Dong", "repeat": 9}, {"text": "Hop thoai so 02", "tap": "Thoat", "repeat": 9}]}
        got = []
        for misses in ((1, 2, 3), (1, 2, 3, 4), (1, 2, 3, 4, 5)):      # hộp 1 tự đóng ở lượt hụt thứ 2, hộp 2 hiện ra; các lượt sau hụt ở hộp 2
            n = DialogNav(T, [("Hop thoai so 01", "Dong"), ("Hop thoai so 02", "Thoat")], eats=1, leave=2, misses=misses)
            r = stepexec.exec_step(n, two, {})
            got.append((r[0], n.trips, n.clicks, "3 lượt con trỏ không tới đích, 3 lượt liền" in r[1]))
        ok(got == [(True, 4, 1, False), (True, 5, 1, False), (False, 5, 0, True)], "sang hộp KHÁC thì đếm lại số lượt hụt liền: hộp 2 vẫn được đủ 3 lượt, lời báo không mâu thuẫn", got)
        got = []
        for careful in (False, True):                        # giai đoạn MUA: vẫn kết luận ở lần nhìn đầu, như cũ
            n = DialogNav(T, [("You're all set", "OK")], eats=2, travel=1.0)
            n.haze, n.buying = (1,), not careful
            with stepexec.careful_ocr(n) if careful else contextlib.nullcontext():
                r = stepexec.exec_step(n, {"type": "tap_if", "timeout": 5, "text": "You're all set", "tap": "OK", "repeat": 7}, {})
            got.append((r[0], n.clicks, n.since))
        ok(got == [(True, 1, 1)] * 2, "…giai đoạn MUA không thêm lần nhìn nào", got)
        late = []
        for x in range(150, 260):                            # hộp tự đóng ở giây x/10, quanh lượt con trỏ hụt
            n = DialogNav(T, BOX, eats=None, misses=(1, 2), behind="Data Transfer")
            n.at, now = 0.0, n.now
            n.now = lambda n=n, now=now, x=x: (setattr(n, "dialogs", []) if T[0] >= x / 10.0 else None, now())[1]
            r = stepexec.exec_step(n, step, {})
            late.append((round(T[0] - x / 10.0, 1), x, r, n.clicks))
        ok(all(r[0] and not c and "đã đóng trước khi bấm được cú nào" in r[1] for _, _, r, c in late if "lượt con trỏ" in r[1]) and all(r[0] and not c for _, _, r, c in late)
           and max(late)[0] < 15 + 6, "hộp tự đóng quanh lượt con trỏ hụt → bước xong ngay sau lượt đang đi, không chờ thừa 40 giây (lâu nhất %g giây, gồm lượt đang đi 15 giây)" % max(late)[0],
           max(late))
        n = DialogNav(T, BOX, eats=None, misses=(1,))
        r = stepexec.exec_step(n, {k: v for k, v in step.items() if k != "repeat"}, {})
        ok(not r[0] and (n.trips, n.clicks, n.asked) == (1, 0, 0) and "lượt con trỏ" not in r[1], "bước KHÔNG khai `repeat`: con trỏ hụt là bước hỏng ngay, như cũ", (r, n.trips, n.clicks))
        bad = []
        for k in (1, 2, 7):
            for misses in ((), (1,), (k,)):                  # lệnh bấm thứ k: board im lặng, rồi trả lời `status` bình thường (đơn thật 2027-01-01)
                n = DialogNav(T, BOX, eats=None, mute=(k,), misses=misses)
                r = stepexec.exec_step(n, step, {})
                if r[0] or r[2] is not True or n.clicks + len(misses) != 20 or n.stray or n.asked != 1 + len(misses):
                    bad.append((k, misses, r, n.clicks, n.asked))
                n = DialogNav(T, BOX, eats=k, mute=(k,), misses=misses)      # …cú không rõ đó không ăn, cú kế ăn → xong, không cú nào rơi xuống trang phía sau
                r = stepexec.exec_step(n, step, {})
                if not r[0] or n.clicks != k + 1 or n.stray:
                    bad.append((k, misses, r, n.clicks, n.stray))
        ok(not bad, "không rõ lệnh bấm đã gửi hay chưa, `repeat` khai ở bước → nhìn lại, hỏi board, hộp CÒN đó mới bấm lần nữa; vẫn không quá 20 cú", bad[:3])
        bad = []
        for k in (1, 2):                                     # giai đoạn MUA (bước này: tối đa 2 cú), hoặc bước không khai `repeat`: có thể đã bấm → không bấm lại, không hỏi thêm board
            for buying, st in ((True, step), (False, {x: v for x, v in step.items() if x != "repeat"}))[:2 if k == 1 else 1]:
                n = DialogNav(T, BOX, eats=None, mute=(k,))
                n.buying = buying
                r = stepexec.exec_step(n, st, {})
                if r[0] or r[2] is not True or (n.clicks, n.asked) != (k, 0) or "không rõ" not in r[1]:
                    bad.append((k, buying, r, n.clicks, n.asked))
        ok(not bad, "…giai đoạn MUA / bước không khai `repeat`: bước hỏng ngay, KHÔNG bấm lại, như cũ", bad[:3])
        bad = []
        for k in range(1, 4):                                # hộp tự đóng đúng ở lượt con trỏ hụt thứ k (các lượt trước cũng hụt)
            n = DialogNav(T, BOX, eats=None, leave=k, misses=range(1, k + 1))
            r = stepexec.exec_step(n, step, {})
            if not r[0] or (n.trips, n.clicks, n.stray) != (k, 0, 0):
                bad.append((k, r, n.trips, n.clicks, n.stray))
        ok(not bad, "hộp đóng trong lúc đang thử lại → dừng, không đưa con trỏ đi nữa, không bấm lên trang phía sau", bad[:3])
        n = DialogNav(T, BOX, eats=None, misses=range(1, 99))
        try:
            stepexec.exec_step(n, step, {}, lambda: n.trips >= 2)
            stopped = False
        except stepexec.Aborted:
            stopped = True
        ok(stopped and (n.trips, n.clicks) == (2, 0), "bấm Dừng giữa lúc con trỏ hụt liên tiếp → dừng ngay", (n.trips, n.clicks))
        bad = []
        for buying in (True, False):                         # giai đoạn MUA: `repeat` của bước không cho thử lại lượt con trỏ hụt
            for st in ({"type": "tap_if", "timeout": 5, "text": "Confirmation of order", "tap": "Buy", "repeat": 9},
                       {"type": "tap_if", "timeout": 5, "text": "You're all set", "tap": "OK", "repeat": 9},
                       {"type": "tap_if", "timeout": 5, "repeat": 9, "cases": [{"text": "You're all set", "tap": "OK"}]}):
                c = (st.get("cases") or [st])[0]
                n = DialogNav(T, [(c["text"], c["tap"])], eats=None, travel=1.0, misses=(2,))
                n.buying = buying
                with stepexec.careful_ocr(n) if not buying else contextlib.nullcontext():
                    r = stepexec.exec_step(n, st, {})
                if r[0] or (n.trips, n.clicks, n.asked) != (2, 1, 0) or "lượt con trỏ" in r[1]:
                    bad.append((st, buying, r, n.trips, n.clicks))
        ok(not bad, "giai đoạn MUA: con trỏ hụt là bước dừng ngay như cũ, dù bước khai `repeat`", bad[:3])

        # Giai đoạn MUA: số lần bấm với MỌI số đã khai phải đúng như khi trần còn là 10 (`buying` lẫn careful_ocr — xem stepexec.money)
        old = lambda own, whole, success: (lambda c: c if success else min(c, 2))(max(0, min(own or 0, 10)) or max(1, min(whole or 2, 10)))
        bad = []
        for text, btn, success in (("You're all set", "OK", True), ("Confirmation of order", "Buy", False)):
            for own in (None, 1, 7, 10, 11, 20, 99):
                for whole in (None, 7, 11, 20, 99):
                    st = {"type": "tap_if", "timeout": 5, "cases": [{"text": text, "tap": btn}]}
                    st.update({"repeat": whole} if whole else {})
                    st["cases"][0].update({"repeat": own} if own else {})
                    for buying in (True, False):
                        n = DialogNav(T, [(text, btn)], eats=None, travel=1.0)
                        n.buying = buying
                        with stepexec.careful_ocr(n) if not buying else contextlib.nullcontext():
                            r = stepexec.exec_step(n, st, {})
                        if r[0] or n.clicks != old(own, whole, success):
                            bad.append((text, own, whole, buying, n.clicks, old(own, whole, success)))
        ok(not bad and old(7, None, True) == 7, "giai đoạn MUA: «Buy» tối đa 2 cú, hộp «You're all set» đúng số đã khai với trần cũ 10 — 140 cách khai, không cách nào đổi", bad[:6])
        chain = [("Hop thoai so %02d" % i, "Dong") for i in range(12)]
        many = {"type": "tap_if", "timeout": 5, "repeat": 99, "cases": [{"text": a, "tap": b} for a, b in chain]}
        got = []
        for careful in (True, False):
            n = DialogNav(T, chain, travel=1.0)
            with stepexec.careful_ocr(n) if careful else contextlib.nullcontext():
                got.append((stepexec.exec_step(n, many, {})[0], n.clicks))
        ok(got == [(False, 10), (True, 12)], "tổng số cú bấm của một bước ở giai đoạn MUA cũng giữ trần cũ (10); ngoài giai đoạn mua: tới 20", got)
    finally:
        stepexec.time, stepexec._sleep = real


def sign_in_patch_tests():
    """Bộ vá mục 12: đúng một chỗ, chạy lại 0; số người dùng đặt cao hơn thì giữ; không thấy bước thì cảnh báo."""
    import subprocess
    print("== Bộ vá mục 12: hộp «konami.net» bấm lại 8 → 20 lần ==")
    want = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))
    tmp = tempfile.mkdtemp(prefix="patch12-")
    p = os.path.join(tmp, "groups.json")
    run = lambda *a: subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(APP), "ops", "may-phu", "ipf_patch_data.py"), p, *a], capture_output=True, encoding="utf-8", timeout=60).stdout

    def patch(change):
        """(dữ liệu trước, sau, số chỗ sửa ở lần chạy thử / thật / chạy lại, cảnh báo) — `change(bước, các bước đăng nhập)` dựng dữ liệu của máy đang cài."""
        d = json.loads(json.dumps(want))
        login = d[0]["scripts"][0]["orders"]["steps"]["login"]
        st = sign_in_step({"login": login})
        st.update(repeat=8, note=st["note"].replace("tối đa 20 lần", "tối đa 8 lần"))
        change(st, login)
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        before = open(p, encoding="utf-8").read()
        dry = run("--dry")
        kept = open(p, encoding="utf-8").read() == before
        first, second = run(), run()
        count = lambda text: next((int(x.rsplit(":", 1)[1]) for x in text.splitlines() if x.startswith("so cho sua:")), None)
        return d, json.load(open(p, encoding="utf-8")), (kept, count(dry), count(first), count(second)), [x for x in first.splitlines() if x.startswith("CANH BAO")]
    login_of = lambda d: d[0]["scripts"][0]["orders"]["steps"]["login"]
    try:
        d, got, n, warn = patch(lambda st, login: None)
        ok(got == want and n == (True, 1, 1, 0) and warn == [] and len([x for x in os.listdir(tmp) if ".bak-data-" in x]) == 1,
           "dữ liệu đang cài (8 lần) → --dry báo 1 chỗ mà không ghi, chạy thật ra đúng kịch bản mặc định, chạy lại 0, sao lưu một lần", (n, warn))
        for label, change in (("đặt 30", lambda st, login: st.update(repeat=30)), ("đặt đúng 20", lambda st, login: st.update(repeat=20))):
            d, got, n, warn = patch(change)
            ok(got == d and n == (True, 0, 0, 0) and warn == [], "người dùng đã %s lần → giữ nguyên" % label, (n, warn))
        d, got, n, warn = patch(lambda st, login: st.pop("repeat"))
        ok(sign_in_step({"login": login_of(got)})["repeat"] == 20 and n == (True, 1, 1, 0), "bước không ghi `repeat` (= 2 lần) → 20", (n, warn))

        def split(st, login):                                # trình sửa của app: thêm một trường hợp thì `repeat` chuyển sang trường hợp cũ
            case = {"text": st.pop("text"), "tap": st.pop("tap"), "repeat": st.pop("repeat")}
            st["cases"] = [case, {"text": "Save Password", "tap": "Not Now"}]
        d, got, n, warn = patch(split)
        st = next(x for x in login_of(got) if x.get("cases") and "konami.net" in json.dumps(x["cases"]))
        ok(st["cases"][0]["repeat"] == 20 and "repeat" not in st and "repeat" not in st["cases"][1] and n == (True, 1, 1, 0) and warn == [], "bước nhiều trường hợp: chỉ nâng đúng trường hợp «konami.net»", (st, n))
        for label, change, word in (("số lần không phải số", lambda st, login: st.update(repeat="nhiều"), "«nhiều»"), ("nút khác", lambda st, login: st.update(tap="Cancel"), "«Cancel»"),
                                    ("bước đã bị xoá", lambda st, login: login.remove(st), "khong thay buoc")):
            d, got, n, warn = patch(change)
            ok(got == d and n == (True, 0, 0, 0) and len(warn) == 1 and "konami.net" in warn[0] and word in warn[0], "%s → CANH BAO, không đụng" % label, (n, warn))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def konami_patch_tests():
    """Bộ vá dữ liệu máy thật, mục 9: đúng 5 chỗ, chạy lại 0, kết quả = kịch bản mặc định; bước người dùng đã tự sửa thì cảnh báo, không đụng."""
    import subprocess
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))
    want = json.loads(json.dumps(d[0]["scripts"][0]["orders"]["steps"]))
    login = d[0]["scripts"][0]["orders"]["steps"]["login"]
    old = {"image": {"type": "tap_if", "text": "Log In with Another KONAMI ID", "timeout": 3}, "with": {"type": "wait_text", "text": "Login", "timeout": 10, "note": "Chốt"},
           "word": {"type": "wait_text", "text": "Password", "timeout": 25}}
    for i, st in enumerate(login):
        k = next((k for k in old if st.get(k)), None)
        if k:
            login[i] = dict(old[k]) if st.get("text") != "Login" else {"type": "tap_text", "text": "Login", "timeout": 5}
    tmp = tempfile.mkdtemp(prefix="patch9-")
    try:
        p = os.path.join(tmp, "groups.json")
        run = lambda *a: subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(APP), "ops", "may-phu", "ipf_patch_data.py"), p, *a], capture_output=True, encoding="utf-8", timeout=60).stdout
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        dry, first, second = run("--dry"), run(), run()
        got = json.load(open(p, encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
        ok("so cho sua: 5" in dry and "so cho sua: 5" in first and "so cho sua: 0" in second and got == want,
           "bộ vá mục 9 (đăng nhập hai thứ tiếng): 5 chỗ, chạy lại 0, ra đúng kịch bản mặc định", (dry[-300:], second[-200:]))
        login[next(i for i, st in enumerate(login) if st.get("text") == "Login" and st["type"] == "tap_text")] = {"type": "tap", "x": 1, "y": 2}
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        out = run("--dry")
        ok("so cho sua: 4" in out and "CANH BAO" in out, "bước gửi form người dùng đã tự đổi → bộ vá cảnh báo, không đụng bước đó", out[-400:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def draw_patch_tests():
    """Bộ vá mục 11: bỏ các chỗ khai riêng «Limited Draw» — đúng 2 chỗ, không kể ghi chú, chạy lại 0; bước đã bị sửa khác đi thì cảnh báo, không đụng."""
    import subprocess
    print("== Bộ vá mục 11: bỏ chỗ khai riêng banner «Limited Draw» ==")
    d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))
    steps = d[0]["scripts"][0]["orders"]["steps"]
    want = json.loads(json.dumps(steps["nav"]))
    old = nav_with_draw(want, note="ghi chú người vận hành tự viết")
    tmp = tempfile.mkdtemp(prefix="patch11-")

    def patch(nav, *a):
        steps["nav"] = nav
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        run = lambda *a: subprocess.run([sys.executable, "-I", os.path.join(os.path.dirname(APP), "ops", "may-phu", "ipf_patch_data.py"), p, *a], capture_output=True, encoding="utf-8", timeout=60).stdout
        dry, first, second = run("--dry"), run(), run()
        return json.load(open(p, encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]["nav"], dry, first, second
    try:
        p = os.path.join(tmp, "groups.json")
        got, dry, first, second = patch(json.loads(json.dumps(old)))
        ok(got == want and len(old) == len(want) + 1 and "so cho sua: 2" in dry and "so cho sua: 2" in first and "so cho sua: 0" in second and "CANH BAO" not in first,
           "dữ liệu cũ → đúng kịch bản mặc định, 2 chỗ, chạy lại 0", (dry[-200:], first[-300:], second[-200:]))
        until = next(i for i, st in enumerate(old) if st.get("until") == "Shop")
        # đúng dạng app ghi ra máy: qua store.save_group, và bước một trường hợp mà trình sửa đã ghi gọn (không `cases`)
        import store
        keep, store.DATA_DIR = store.DATA_DIR, tempfile.mkdtemp(prefix="data-", dir=tmp)
        try:
            for flat in (False, True):
                nav = json.loads(json.dumps(old))
                if flat:
                    nav[until + 1] = {"type": "tap_if", "timeout": 12, "text": "Limited Draw", "at": [1278, 55]}
                g = json.loads(json.dumps(d[0]))
                g["scripts"][0]["orders"]["steps"]["nav"] = nav
                store.save_group(g)
                nav = next(x for x in store.get_groups() if x["id"] == g["id"])["scripts"][0]["orders"]["steps"]["nav"]
                got, dry, first, second = patch(nav)
                ok(got == want and "so cho sua: 2" in first and "so cho sua: 0" in second, "dữ liệu cũ đã qua app lưu lại%s → vá đủ 2 chỗ" % (" + ghi gọn một trường hợp" if flat else ""), first[-300:])
        finally:
            store.DATA_DIR = keep
        for label, change in (("toạ độ khác", lambda n: (n[until]["cases"][-2].update(at=[1200, 40]), n[until + 1]["cases"][0].update(at=[1200, 40]))),
                              ("thêm trường / thời gian khác", lambda n: (n[until]["cases"][-2].update(repeat=5), n[until + 1].update(timeout=30)))):
            nav = json.loads(json.dumps(old))
            change(nav)
            got, dry, first, second = patch(json.loads(json.dumps(nav)))
            ok(got == nav and "so cho sua: 0" in first and first.count("CANH BAO") == 2, "bước đã bị sửa (%s) → cảnh báo, không đụng" % label, first[-400:])
        nav = [st for st in json.loads(json.dumps(old)) if st.get("text") != "Shop"]        # sau bước canh không phải bước bấm «Shop» → không có gì thay nó
        got, dry, first, second = patch(nav)
        ok(len(got) == len(nav) and "so cho sua: 1" in first and "CANH BAO" in first, "bước canh 12 giây không đứng ngay trước bước bấm «Shop» → giữ nguyên, cảnh báo", first[-400:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def money_mark_tests(shop, rig):
    """MỐC TIỀN là dữ liệu của bước (`money: true`): lỗi TRƯỚC mốc (đã bấm ô gói nhưng chưa tới nút có thể trừ tiền) → «thất bại» thường, web
    không nhận «purchasing» (purchase_touched = 0); từ mốc trở đi → như cũ (đối soát). Kịch bản không khai → mốc ở bước mua đầu như cũ."""
    print("\n== 49. Mốc tiền (`money: true`): lỗi trước mốc → thất bại thường, web không bị đánh dấu «đã chạm bước mua»; từ mốc → đối soát ==")
    lazy_buy = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "wait_text", "text": "Xác nhận mua", "timeout": 3},
                             {"type": "tap_text", "text": "Mua ngay", "money": True}]}
    old_buy = {"purchase": [dict(s) for s in lazy_buy["purchase"][:2]] + [{"type": "tap_text", "text": "Mua ngay"}]}

    def go(ref, steps, items, **beh):
        g = FakeGame(accounts(), **beh)
        r = rig(g, local_steps=steps)
        h = shop.create_order(ref, "a@test.vn", "PassA#1", items)
        r.start()
        job = shop.wait_job(h, ("done", "failed", "review"), 60)
        r.stop()
        return g, r, job, shop.job_row(h)
    # (a) bấm ô gói xong game treo (không hiện «Xác nhận mua») → lỗi TRƯỚC mốc tiền → thất bại thường, không «purchasing», không đối soát
    g, r, job, row = go("T-049a", lazy_buy, [{"code": "coin_1050", "qty": 1}], card_stuck=0)
    ok(job["status"] == "failed" and row["purchase_touched"] is False and g.purchases == [] and not any("muangay" in t for t in getattr(g, "tapped", []))
       and "chưa thể trừ tiền" in (job["message"] or ""),
       "lỗi sau khi bấm ô gói nhưng TRƯỚC mốc tiền → đơn «thất bại» thường (về nhân viên), web KHÔNG bị đánh dấu đã chạm bước mua",
       (job["status"], row["purchase_touched"], job["message"]))
    # (b) cùng tình huống, kịch bản KHÔNG khai mốc tiền → như cũ: bấm ô gói = đã chạm bước mua → đối soát
    g, r, job, row = go("T-049b", old_buy, [{"code": "coin_1050", "qty": 1}], card_stuck=0)
    ok(job["status"] == "review" and row["purchase_touched"] is True and g.purchases == [],
       "kịch bản không khai `money` → hành vi cũ: lỗi sau khi bấm ô gói = đối soát, web đã nhận «purchasing»", (job["status"], row["purchase_touched"]))
    # (c) đơn 2 lượt: lượt 1 mua xong, lượt 2 hỏng TRƯỚC mốc → đơn đối soát (đã mua 1/2) — không bao giờ «thất bại»
    g, r, job, row = go("T-049c", lazy_buy, [{"code": "coin_1050", "qty": 2}], card_stuck=1)
    ok(job["status"] == "review" and g.purchases == [("a@test.vn", "coin_1050")] and row["purchase_touched"] is True,
       "đơn 2 lượt: lượt 2 hỏng trước mốc tiền sau khi lượt 1 đã mua → ĐỐI SOÁT (1/2), không «thất bại»", (job["status"], job["message"]))
    # (d) bình thường: tới mốc → báo «purchasing» rồi mới bấm «Mua ngay» → mua xong
    g, r, job, row = go("T-049d", lazy_buy, [{"code": "coin_1050", "qty": 1}])
    ok(job["status"] == "done" and row["purchase_touched"] is True and g.purchases == [("a@test.vn", "coin_1050")],
       "có mốc tiền: tới bước «Mua ngay» mới báo «purchasing» + ghi sổ, rồi bấm → mua xong", (job["status"], job["message"]))
    # (e) lỗi SAU mốc (bấm «Mua ngay» xong game treo) → đối soát như cũ
    g, r, job, row = go("T-049e", lazy_buy, [{"code": "coin_1050", "qty": 1}], freeze_on_buy=True)
    ok(job["status"] == "review" and row["purchase_touched"] is True, "lỗi SAU mốc tiền (bấm «Mua ngay» rồi game treo) → đối soát như cũ",
       (job["status"], job["message"]))


TRANSFER_RULES = [r for r in RULES if r["when"] != "login_success"] + [{"when": "login_success", "value": "Trang chủ|Data Transferred"}]
UID_A, UID_B = "QWER-111-222-333", "ZXCV-444-555-666"          # User ID GIẢ (đúng dạng chặt)


def reuse_tests(shop, rig):
    """Dùng lại phiên đăng nhập khi đơn sau CÙNG tài khoản game trên CÙNG iPhone (không tốn lượt Data Transfer) — chỉ khi CHẮC (User ID trên
    màn tiêu đề khớp ghi nhớ, đọc hai lần); mọi nghi ngờ → đăng nhập bình thường. Tuỳ chọn của kịch bản, MẶC ĐỊNH TẮT."""
    import gamesessions, store
    print("\n== 45. Dùng lại phiên đăng nhập (cùng tài khoản game, cùng iPhone) — User ID trên màn tiêu đề ==")
    ok(jobflow.read_user_id("eFootball User ID: %s Ver. 5" % UID_A) == UID_A and jobflow.read_user_id("user id:%s" % UID_A) == UID_A
       and jobflow.read_user_id("User ID: qwer-111-222-333") == "" and jobflow.read_user_id("User ID: QWER-11-222-333") == ""
       and jobflow.read_user_id("User ID: QWER-111-222-3334") == "" and jobflow.read_user_id("User ID: Q0ER-111-222-333") == ""
       and jobflow.read_user_id("User ID: %s User ID: %s" % (UID_A, UID_B)) == "" and jobflow.read_user_id(UID_A) == "",
       "User ID: chỉ nhận dạng CHẶT «4 chữ hoa-3 số-3 số-3 số» đi sau nhãn «User ID», đúng MỘT mã")
    real = store.DATA_DIR
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-sessions-")
    try:
        ka, kb = gamesessions.account_key("p", "A@Test.vn "), gamesessions.account_key("p", "b@test.vn")
        ok(ka == gamesessions.account_key("p", "a@test.vn") and ka != kb and "a@test" not in open(gamesessions._path(), encoding="utf-8").read(),
           "băm tên đăng nhập có muối (chuẩn hoá hoa thường / khoảng trắng), tệp ghi nhớ không chứa tên đăng nhập trần")
        U = "FAKE-UDID-1"
        ok(not gamesessions.remember("dev0", ka, UID_A)[0] and gamesessions.get("dev0") is None, "không biết UDID iPhone → không ghi nhớ")
        okA, _ = gamesessions.remember("dev1", ka, UID_A, udid=U)
        okB, whyB = gamesessions.remember("dev2", kb, UID_A, udid=U)
        ok(okA and not okB and gamesessions.get("dev1") is None and gamesessions.get("dev2") is None and "KHÁC" in whyB,
           "một User ID dưới HAI băm tên đăng nhập → xoá cả hai ghi nhớ, không ghi", whyB)
        gamesessions.remember("dev1", ka, UID_A, udid=U)
        gamesessions.remember("dev2", ka, UID_A, udid=U)
        ok(gamesessions.get("dev1") is None and gamesessions.get("dev2")["uid"] == UID_A, "tài khoản đăng nhập ở máy khác → ghi nhớ ở máy cũ hết hiệu lực")
        ok(gamesessions.check("dev2", ka, UID_A, U)[0] and not gamesessions.check("dev2", ka, UID_B, U)[0] and not gamesessions.check("dev2", kb, UID_A, U)[0]
           and not gamesessions.check("dev2", ka, "", U)[0] and not gamesessions.check("dev2", ka, UID_A, "")[0],
           "kiểm: đúng máy + đúng iPhone + đúng băm + đúng User ID mới «chắc»; khác / thiếu bất kỳ điều nào → không")
        gamesessions.remember("dev3", ka, UID_B, udid="UDID-1")
        ok(gamesessions.check("dev3", ka, UID_B, "UDID-1")[0] and not gamesessions.check("dev3", ka, UID_B, "UDID-2")[0],
           "ghi nhớ gắn với iPhone THẬT (UDID, băm): board gán lại sang iPhone khác → không «chắc»")
        # MỘT iPhone: A ghi nhớ User ID X → B đăng nhập (xoá ghi nhớ của máy) mà màn tiêu đề VẪN hiện X → X đang gắn với A ≠ B → xoá hết, không ghi
        gamesessions.remember("dev4", ka, UID_A, udid=U)
        gamesessions.forget("dev4")
        okB2, whyB2 = gamesessions.remember("dev4", kb, UID_A, udid=U)
        ok(not okB2 and gamesessions.get("dev4") is None and not gamesessions.check("dev4", ka, UID_A, U)[0] and not gamesessions.check("dev4", kb, UID_A, U)[0],
           "cùng MỘT iPhone: User ID của A hiện ra sau khi B đăng nhập → không ghi cho B, không còn ghi nhớ nào dùng lại được", whyB2)
        open(gamesessions._path(), "w", encoding="utf-8").write("{hỏng")
        ok(gamesessions.get("dev2") is None and not gamesessions.check("dev2", ka, UID_A, U)[0], "tệp ghi nhớ hỏng → coi như không nhớ gì")
    finally:
        shutil.rmtree(store.DATA_DIR, ignore_errors=True)
        store.DATA_DIR = real

    shop.add_game("game-transfer", "Game đổi tài khoản bằng Data Transfer", TRANSFER_RULES, OTP_CFG, packages=[COIN])
    steps = {"login": [{"type": "launch", "app": "efootball"}, {"type": "wait_text", "text": "Nhấn để bắt đầu", "timeout": 3},
                       {"type": "tap_text", "text": "Data Transfer"}, {"type": "wait_text", "text": "Konami ID", "timeout": 3},
                       {"type": "tap_text", "text": "Đăng nhập"}, {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"},
                       {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
             "nav": [{"type": "tap_if", "text": "To Title Screen", "timeout": 1, "shot": "login"},
                     {"type": "wait_text", "text": "Nhấn để bắt đầu", "timeout": 3},
                     {"type": "tap_text", "text": "Nhấn để bắt đầu", "shot": "game"}, {"type": "tap_text", "text": "Cửa hàng"}],
             "finish": [{"type": "tap_text", "text": "Đóng", "optional": True}, {"type": "home"}]}
    accs = accounts()
    accs["b@test.vn"] = {"password": "PassB#9", "otp": None, "owned": set()}
    g = FakeGame(accs, transfer=True, transferred=True, uids={"a@test.vn": UID_A, "otp@test.vn": UID_B, "b@test.vn": UID_B})
    r = rig(g, local_steps=steps, pool="game-transfer")
    r.nav.e.udid = "FAKE-UDID-45"
    r.script["orders"]["reuse_login"] = True
    real = store.DATA_DIR
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-sessions-")
    try:
        r.start()

        def order(ref, user, pw):
            n0 = sum(1 for k in g.keylog if k == user)
            h = shop.create_order(ref, user, pw, [{"code": "coin_1050", "qty": 1}], pool="game-transfer")
            job = shop.wait_job(h, ("done", "failed", "review"), 60)
            return job, sum(1 for k in g.keylog if k == user) - n0
        job, typed = order("T-045a", "a@test.vn", "PassA#1")
        rec = gamesessions.get(r.name)
        ok(job["status"] == "done" and typed == 1 and rec and rec["uid"] == UID_A and rec["acct"] == gamesessions.account_key("game-transfer", "a@test.vn"),
           "đơn 1 (tài khoản A, đăng nhập bằng Data Transfer) → ghi nhớ: máy đang ở tài khoản A, User ID đọc trên màn tiêu đề", (job["status"], typed, rec))
        ok([im["kind"] for im in job["images"]][:2] == (["error", "error"] if OLD_SHOP else ["login", "game"]), "ảnh «đăng nhập» (Data Transferred) + «vào game» (màn tiêu đề có User ID)", job["images"])
        job, typed = order("T-045b", "a@test.vn", "PassA#1")
        ok(job["status"] == "done" and typed == 0 and g.purchases[-1] == ("a@test.vn", "coin_1050") and "dùng lại phiên" in r.text(),
           "đơn 2 CÙNG tài khoản A → dùng lại phiên: KHÔNG Data Transfer, không gõ tài khoản, vẫn mua đúng tài khoản A", (job["status"], typed, r.text()[-300:]))
        job, typed = order("T-045c", "b@test.vn", "PassB#9")
        rec = gamesessions.get(r.name)
        ok(job["status"] == "done" and typed == 1 and g.purchases[-1] == ("b@test.vn", "coin_1050") and rec["uid"] == UID_B,
           "đơn 3 tài khoản KHÁC (B) → đăng nhập bình thường, ghi nhớ đổi sang B", (job["status"], typed, rec))
        job, typed = order("T-045d", "a@test.vn", "PassA#1")
        ok(job["status"] == "done" and typed == 1 and g.purchases[-1] == ("a@test.vn", "coin_1050"),
           "đơn 4 lại tài khoản A (máy đang ở B) → không dùng lại phiên, đăng nhập bình thường", (job["status"], typed))
        g.behavior["uids"]["a@test.vn"] = "QWER-111-222-33"          # màn tiêu đề đọc ra mã sai dạng (bộ đọc hụt một số)
        job, typed = order("T-045e", "a@test.vn", "PassA#1")
        ok(job["status"] == "done" and typed == 1 and gamesessions.get(r.name) is None and "không đọc chắc User ID" in r.text(),
           "User ID đọc không chắc → đăng nhập bình thường, KHÔNG ghi nhớ", (job["status"], typed, gamesessions.get(r.name)))
        g.behavior["uids"]["a@test.vn"] = UID_A
        job, typed = order("T-045f", "a@test.vn", "PassA#1")                       # ghi nhớ lại A
        gamesessions.remember(r.name, gamesessions.account_key("game-transfer", "a@test.vn"), "TYUI-777-888-999", udid="FAKE-UDID-45")   # ghi nhớ lệch User ID
        job, typed = order("T-045g", "a@test.vn", "PassA#1")
        ok(job["status"] == "done" and typed == 1 and "KHÁC User ID" in r.text(),
           "ghi nhớ A nhưng màn tiêu đề hiện User ID KHÁC → đăng nhập bình thường", (job["status"], typed))
        # B đăng nhập mà màn tiêu đề vẫn hiện User ID của A (dữ liệu game không đổi?) → không ghi cho B; đơn sau của B / A đăng nhập bình thường
        job, typed = order("T-045i", "a@test.vn", "PassA#1")                       # ghi nhớ A (User ID A)
        g.behavior["uids"]["b@test.vn"] = UID_A
        job, typed = order("T-045j", "b@test.vn", "PassB#9")
        ok(job["status"] == "done" and typed == 1 and gamesessions.get(r.name) is None, "B đăng nhập mà màn tiêu đề hiện User ID đã gắn với A → KHÔNG ghi nhớ",
           (job["status"], gamesessions.get(r.name)))
        job, typed = order("T-045k", "b@test.vn", "PassB#9")
        ok(job["status"] == "done" and typed == 1, "…đơn sau của B → đăng nhập bình thường (không dùng lại phiên mơ hồ)", (job["status"], typed))
        # dùng lại phiên (User ID khớp ở màn tiêu đề lúc đăng nhập) mà tới màn tiêu đề ở chặng vào gói User ID ĐỔI → dừng TRƯỚC khi mua (ReuseLost),
        # xoá ghi nhớ của máy + tài khoản; lời báo / nhật ký chỉ có User ID ĐÃ CHE
        g.behavior["uids"]["b@test.vn"] = UID_B
        job, typed = order("T-045l", "a@test.vn", "PassA#1")       # User ID A đang gắn với B (ca trên) → xoá, không ghi
        job, typed = order("T-045l2", "a@test.vn", "PassA#1")      # ghi nhớ A
        ok(gamesessions.get(r.name) and gamesessions.get(r.name)["uid"] == UID_A, "(chuẩn bị) máy ghi nhớ lại tài khoản A", gamesessions.get(r.name))
        real_try = jobflow.JobFlow._try_reuse

        def flip(self):
            r_ = real_try(self)
            if r_:
                g.behavior["uids"]["a@test.vn"] = "MNBV-111-222-987"          # tài khoản game trên máy đổi giữa hai lần kiểm
            return r_
        jobflow.JobFlow._try_reuse = flip
        try:
            n_buy = len(g.purchases)
            job, typed = order("T-045m", "a@test.vn", "PassA#1")
        finally:
            jobflow.JobFlow._try_reuse = real_try
            g.behavior["uids"]["a@test.vn"] = UID_A
        ok(job["status"] == "failed" and typed == 0 and len(g.purchases) == n_buy and "không còn khớp" in (job["message"] or "")
           and gamesessions.get(r.name) is None,
           "dùng lại phiên mà User ID ở màn tiêu đề (chặng vào gói) không còn khớp → dừng trước khi mua, không mua gì, xoá ghi nhớ", (job["status"], job["message"]))
        ok("MNBV-111-222-987" not in (job["message"] or "") + r.text() and "MNBV-***-***-987" in (job["message"] or "") and UID_A not in r.text(),
           "User ID trong lời báo / nhật ký đã che («MNBV-***-***-987»), không lộ mã trần", job["message"])
    finally:
        r.stop()
        shutil.rmtree(store.DATA_DIR, ignore_errors=True)
        store.DATA_DIR = real
    # tuỳ chọn MẶC ĐỊNH TẮT: có ghi nhớ đúng mà kịch bản không bật → luôn Data Transfer
    g2 = FakeGame(accs, transfer=True, transferred=True, uids={"a@test.vn": UID_A})
    r2 = rig(g2, local_steps=steps, pool="game-transfer")
    r2.nav.e.udid = "FAKE-UDID-46"
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-sessions-")
    try:
        gamesessions.remember(r2.name, gamesessions.account_key("game-transfer", "a@test.vn"), UID_A, udid="FAKE-UDID-46")
        g2.user = "a@test.vn"
        r2.start()
        h = shop.create_order("T-045h", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}], pool="game-transfer")
        job = shop.wait_job(h, ("done", "failed", "review"), 60)
        ok(job["status"] == "done" and "a@test.vn" in g2.keylog and gamesessions.get(r2.name) is None,
           "kịch bản KHÔNG bật «dùng lại phiên» (mặc định) → đăng nhập bằng Data Transfer như cũ, ghi nhớ cũ bị xoá", (job["status"], g2.keylog))
    finally:
        r2.stop()
        shutil.rmtree(store.DATA_DIR, ignore_errors=True)
        store.DATA_DIR = real
    # bật «dùng lại phiên» mà chặng vào gói không có bước chờ màn tiêu đề (chỗ kiểm User ID lần 2) → lỗi cấu hình, máy dừng TRƯỚC khi xin đơn
    no_title = dict(steps, nav=[st for st in steps["nav"] if st.get("type") != "wait_text"])
    ok(jobflow.reuse_problem(steps) == "" and "màn tiêu đề" in jobflow.reuse_problem(no_title) and "Data Transfer" in jobflow.reuse_problem(BASE_STEPS),
       "kiểm cấu hình «dùng lại phiên»: cần Data Transfer + chờ màn tiêu đề ở cả Đăng nhập lẫn Vào danh sách gói", jobflow.reuse_problem(no_title))
    g3 = FakeGame(accs, transfer=True, transferred=True, uids={"a@test.vn": UID_A})
    r3 = rig(g3, local_steps=no_title, pool="game-transfer")
    r3.nav.e.udid = "FAKE-UDID-47"
    r3.script["orders"]["reuse_login"] = True
    h3 = shop.create_order("T-045o", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}], pool="game-transfer")
    r3.start()
    ok(wait_until(lambda: not r3.running(), 10) and "màn tiêu đề" in r3.status().get("status", "") and shop.job(h3)["status"] == "queued",
       "…kịch bản bật «dùng lại phiên» mà thiếu bước đó → máy dừng trước khi xin đơn (không im lặng bỏ qua kiểm lần 2)", (r3.status(), shop.job(h3)["status"]))
    shop.move_to_manual(h3)
    ok(store.api_defaults({}).get("reuse_login") is None and store.api_defaults({"reuse_login": True})["reuse_login"] is True
       and "reuse_login" not in store.api_defaults({"reuse_login": "yes"}), "tuỳ chọn kịch bản: chỉ true / false, thiếu = tắt")


def usb_heal_tests(shop, rig):
    """Windows: board còn nối mà iPhone mất khỏi USB («Apple Devices» mất iPhone) → khởi động lại ĐÚNG tiến trình nhận iPhone của Apple (tối đa
    một lần mỗi 10 phút, chỉ khi không máy nào khác đang làm đơn), vẫn mất thì báo bước quản trị. Mọi lệnh hệ thống đều giả."""
    import usbheal, runner as runner_mod
    print("\n== 46. Tự gỡ «Apple Devices mất iPhone» (Windows) ==")
    real_win = usbheal.windows
    usbheal.windows = lambda: True
    try:
        calls, seen = [], {"n": 0}

        class P:                                         # subprocess.run giả
            def __init__(self, rc):
                self.returncode, self.stdout, self.stderr = rc, "", ""

        def run(cmd, **kw):
            calls.append(cmd)
            return P(0)
        clock = [1000.0]
        tick = lambda: clock[0]
        sleep = lambda s: clock.__setitem__(0, clock[0] + s)
        present_after = lambda n: (lambda u: calls and len(calls) >= n)
        logs = []
        usbheal._last[0] = 0.0
        res = usbheal.heal("U1", logs.append, present=present_after(1), run=run, port_up=lambda: True, installed=lambda: "store", clock=tick, sleep=sleep)
        ok(res[0] == "healed" and calls == [["taskkill", "/F", "/IM", "AppleMobileDeviceProcess.exe"]],
           "iPhone mất (hai lần nhìn) → dừng ĐÚNG «AppleMobileDeviceProcess.exe» (taskkill /IM, không tiến trình nào khác) → iPhone hiện lại", (res, calls))
        res = usbheal.heal("U1", logs.append, present=lambda u: False, run=run, port_up=lambda: True, installed=lambda: "store", clock=tick, sleep=sleep)
        ok(res[0] == "skipped" and len(calls) == 1 and "vừa thử" in res[1], "lần thứ hai trong 10 phút → không làm gì", res)
        clock[0] += usbheal.HEAL_EVERY + 1
        res = usbheal.heal("U1", logs.append, present=lambda u: False, run=run, port_up=lambda: True, installed=lambda: "store", clock=tick, sleep=sleep)
        ok(res[0] == "failed" and "pnputil /restart-device" in res[1] and "QUẢN TRỊ" in res[1] and len(calls) == 2,
           "đã khởi động lại mà iPhone vẫn mất → báo bước quản trị (pnputil — KHÔNG tự chạy)", res)
        clock[0] += usbheal.HEAL_EVERY + 1
        res = usbheal.heal("U1", logs.append, busy=lambda: True, present=lambda u: False, run=run, port_up=lambda: True, installed=lambda: "store",
                           clock=tick, sleep=sleep)
        ok(res[0] == "skipped" and len(calls) == 2 and "máy khác" in res[1], "máy khác đang làm đơn → không dừng phần nhận iPhone dùng chung", res)
        res = usbheal.heal("U1", logs.append, present=lambda u: True, run=run, port_up=lambda: True, installed=lambda: "store", clock=tick, sleep=sleep)
        ok(res[0] == "skipped" and len(calls) == 2, "iPhone vẫn thấy qua USB → không làm gì", res)
        res = usbheal.heal("U1", logs.append, present=lambda u: False, run=run, port_up=lambda: True, installed=lambda: "service", clock=tick, sleep=sleep)
        ok(res[0] == "skipped" and len(calls) == 2 and "pnputil" in res[1], "bản iTunes (dịch vụ Windows, cần quyền quản trị) → không tự làm, chỉ báo", res)
        started = []
        res = usbheal.heal("U1", logs.append, present=present_after(3), run=run, port_up=lambda: False, installed=lambda: "store",
                           start=lambda: started.append(1) or {"ok": True, "log": "đã bật"}, clock=tick, sleep=sleep)
        ok(res[0] == "healed" and started == [1], "phần nhận iPhone không tự chạy lại → tool gọi lại nó (như nút «Cài» ở trang Hệ thống)", (res, started))
        usbheal.windows = lambda: False
        n = len(calls)
        res = usbheal.heal("U1", logs.append, present=lambda u: False, run=run, port_up=lambda: True, installed=lambda: "store", clock=tick, sleep=sleep)
        ok(res[0] == "skipped" and len(calls) == n, "không phải Windows → không làm gì", res)
    finally:
        usbheal.windows = real_win
    # bộ chạy: máy RẢNH không chụp được màn hình (board + Bluetooth tốt) → thử gỡ; máy khác đang làm đơn → «bận»; trong lúc gỡ không ai xin đơn
    real_heal, real_win = usbheal.heal, usbheal.windows
    got = []

    def fake_heal(udid, log, busy=lambda: False, **kw):
        b = busy()
        got.append((udid, b))
        return ("skipped", "máy khác đang làm đơn") if b else ("failed", "Vẫn mất iPhone. " + usbheal.ADMIN_HINT)
    usbheal.heal, usbheal.windows = fake_heal, (lambda: True)
    try:
        g = FakeGame(accounts())
        g.can_shot = False
        r = rig(g)
        r.nav.e.udid = "FAKE-UDID-0001"
        alerts = []
        r.runner.alert = lambda ev, name, lines, photo=None: alerts.append((ev, name, lines))
        r.start()
        ok(wait_until(lambda: len(got) >= 2, 10) and got[0] == ("FAKE-UDID-0001", False),
           "máy rảnh, board tốt mà không chụp được màn hình → bộ chạy thử gỡ «mất iPhone» (không máy nào khác bận)", got)
        ok(sum(1 for e in r.logs if "pnputil" in e["text"]) == 1 and sum(1 for a in alerts if "pnputil" in str(a[2])) == 1,
           "vẫn mất → báo người vận hành bước quản trị MỘT lần (không lặp mỗi vòng)", [e["text"] for e in r.logs if "pnputil" in e["text"]])
        ok(not r.runner.usb_healing, "xong lần thử thì thôi chặn xin đơn")
        with r.runner.lock:
            other = {"thread": threading.current_thread(), "mode": "api", "in_order": True, "job_id": None}
            r.runner.workers["other-machine"] = other
        n = len(got)
        ok(wait_until(lambda: len(got) > n, 10) and got[-1][1] is True, "máy khác đang vào đơn → «bận»: không khởi động lại phần nhận iPhone dùng chung", got[-3:])
        with r.runner.lock:
            r.runner.workers.pop("other-machine", None)
        # một máy KHÁC đang RẢNH chờ đơn (xin đơn liên tục, không có đơn) → KHÔNG tính là bận
        shop.add_game("game-idle", "Game không có đơn", RULES, OTP_CFG, packages=[COIN])
        g_idle = FakeGame(accounts())
        navs = {r.name: r.nav, "idle-02": FakeNav(g_idle)}
        r.runner._session = lambda n: navs[n]
        idle_script = order_script("game-idle")
        r.runner.start_machine("idle-02", {"id": "g-idle", "name": "Nhóm rảnh", "devices": ["idle-02"]}, idle_script)
        ok(wait_until(lambda: r.runner.status().get("idle-02", {}).get("status") == "Chờ đơn", 10), "máy thứ hai đang «Chờ đơn»",
           r.runner.status().get("idle-02"))
        n = len(got)
        ok(wait_until(lambda: any(b is False for _u, b in got[n:]), 10),
           "máy khác chỉ đang RẢNH chờ đơn → không bận: vẫn được thử gỡ (dấu «đang vào đơn» bỏ ngay khi không có đơn)", got[n:][-5:])
        r.runner.stop_machine("idle-02", True)
        wait_until(lambda: not r.runner.is_running("idle-02"), 10)
        r.stop()
        g2 = FakeGame(accounts())
        r2 = rig(g2)
        r2.runner.usb_healing = True
        r2.start()
        h = shop.create_order("T-046", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        time.sleep(1.0)
        ok(shop.job(h)["status"] == "queued" and "phần nhận iPhone" in r2.status().get("status", ""),
           "đang khởi động lại phần nhận iPhone (dùng chung) → máy KHÔNG xin đơn mới", (shop.job(h)["status"], r2.status().get("status")))
        r2.runner.usb_healing = False
        job = shop.wait_job(h, ("done", "failed", "review"))
        ok(job["status"] == "done", "gỡ xong → nhận đơn bình thường", job["status"])
        r2.stop()
    finally:
        usbheal.heal, usbheal.windows = real_heal, real_win


# Luật pool eFootball trên web thật: «cần mã» chỉ khớp TIÊU ĐỀ trang (khuất khi trang cuộn), «mã sai» khớp lời báo sát các ô.
KONAMI_RULES = [r for r in RULES if r["when"] not in ("need_otp", "otp_wrong")] + [
    {"when": "need_otp", "value": "Two-Step Verification"}, {"when": "otp_wrong", "value": "verification code is incorrect"}]
# Bước «Nhập OTP» của kịch bản eFootball (máy phụ giữ đúng các bước này): chờ tiêu đề → bấm ô mã theo toạ độ → gõ từng số → Enter
KONAMI_OTP_STEPS = [{"type": "wait_text", "text": "Two-Step Verification", "timeout": 2}, {"type": "tap", "x": 366, "y": 690},
                    {"type": "type", "text": "{{otp}}", "gap": 0.4}, {"type": "key", "name": "enter"}]
KBOX = (366, 690)


def otp_page_tests(shop, rig):
    print("\n== 42. Trang nhập mã kiểu KONAMI (6 ô, bàn phím mở làm trang CUỘN — tiêu đề khuất): mã sai / mã thiếu số / số chữ số của pool ==")
    otp_cfg = {"enabled": True, "timeout": 60, "max_requests": 3, "hint": ""}
    shop.add_game("game-konami", "Game KONAMI (web chưa gửi số chữ số)", KONAMI_RULES, otp_cfg, packages=[COIN])
    shop.add_game("game-konami6", "Game KONAMI (pool khai mã 6 số)", KONAMI_RULES, dict(otp_cfg, digits=6), packages=[COIN])
    one = [{"code": "coin_1050", "qty": 1}]

    def fault_of(r, ref):
        try:
            rows = [json.loads(x) for x in open(os.path.join(r.jdir, "api_journal.jsonl"), encoding="utf-8") if x.strip()]
        except OSError:
            return None
        hit = [x for x in rows if x.get("ref") == ref and "fault" in x]
        return hit[-1]["fault"] if hit else None

    asked = []                                           # (mã đơn, lần xin, lý do, lời nhắn) của mọi lần tool xin mã

    def run(ref, widget, codes, pool="game-konami", on_ask=None, late=False, **beh):
        g = FakeGame(accounts(), konami=widget, konami_late=late, **beh)
        g.targets[KBOX] = "obox"                         # toạ độ của bước «bấm ô mã» = ô đầu (lúc trang ở đầu, bàn phím đóng)

        class RecGW(Gateway):
            def otp_request(self, job_id, reason="first", message=None, attempt=None, run=None):
                asked.append((ref, attempt, reason, message))
                if on_ask:
                    on_ask(g, attempt)
                return super().otp_request(job_id, reason, message=message, attempt=attempt, run=run)
        r = rig(g, local_steps={"otp": KONAMI_OTP_STEPS}, pool=pool, gateway_cls=RecGW)
        h = shop.create_order(ref, "otp@test.vn", "PassB#2", one, pool=pool)
        customer(shop, h, codes)
        r.start()
        job = shop.wait_job(h, ("done", "failed", "review", "paused"), 60)
        r.stop()
        return g, r, job

    # (a) ĐƠN A (job 12 thật): mã lần 1 sai → game báo sai, trang vẫn cuộn (tiêu đề khuất), bàn phím mở, 6 ô còn số cũ → khách đưa mã lần 2:
    #     trước bản sửa: «không ở trang mã» → không dọn ô, bước chờ tiêu đề hết giờ → đơn hỏng, mã lần 2 không hề được gõ
    # ("tapped+late": Safari chỉ cuộn khi số đầu được gõ — mốc lấy ngay sau cú bấm còn thấy tiêu đề; trang mã vẫn phải nhận ra được khi cuộn)
    WIDGETS = (("tapped", False), ("first_empty", False), ("tapped", True))
    for widget, late in WIDGETS:
        widget_name = widget + ("+late" if late else "")
        g, r, job = run("T-042a-" + widget_name, widget, ["111111", "654321"], late=late)
        widget = widget_name
        ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g.k_submits == ["111111", "654321"] and g.purchases == [("otp@test.vn", "coin_1050")],
           "[%s] mã lần 1 sai (trang cuộn, tiêu đề khuất, ô còn số cũ) → đóng bàn phím, cuộn lên đầu, dọn SẠCH 6 ô rồi gõ mã lần 2 → hoàn tất; "
           "KONAMI nhận đúng 2 mã, mã sau không lẫn số cũ" % widget, (job["status"], job["message"], job["otp"]["seq"], g.k_submits))
        ok(("flick", "down") in g.gestures, "[%s] …trang được vuốt về đầu (tiêu đề hiện lại) trước khi chạy lại các bước «Nhập OTP»" % widget, g.gestures)
    # (b) ĐƠN B (job 13 thật): khách gửi mã 5 số, web chưa gửi số chữ số → tool gõ 5 số + Enter → bong bóng «Fill out this field» (mã CHƯA
    #     tới KONAMI). Trước bản sửa: «Không xác định được kết quả sau khi nhập OTP» → lỗi máy. Giờ: trang vẫn là trang mã → xin khách mã mới
    for widget, late in WIDGETS:
        widget_name = widget + ("+late" if late else "")
        g, r, job = run("T-042b-" + widget_name, widget, ["65432", "654321"], late=late)
        widget = widget_name
        ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g.k_submits == ["654321"] and g.purchases == [("otp@test.vn", "coin_1050")],
           "[%s] mã 5 số (trang không gửi đi, trang cuộn) → nhận ra vẫn ở trang mã, xin khách mã mới, dọn ô, gõ mã mới → hoàn tất" % widget,
           (job["status"], job["message"], job["otp"]["seq"], g.k_submits))
    # (b2) web chưa gửi số chữ số (production lúc sửa): mã 1 «999999» sai → mã 2 NGẮN hơn «12345». Số ô phải dọn do mã ĐÃ gõ quyết định
    #      (6 ô), không theo mã sắp gõ — trước bản sửa (dọn 5 ô) ô 6 còn «9» → KONAMI nhận «123459»: mã khách không hề đưa, mất một lượt thử
    for widget in ("tapped", "first_empty"):
        g, r, job = run("T-042b2-" + widget, widget, ["999999", "12345", "654321"])
        ok(job["status"] == "done" and job["otp"]["seq"] == 3 and g.k_submits == ["999999", "654321"] and g.purchases == [("otp@test.vn", "coin_1050")],
           "[%s] mã 6 số sai rồi mã 5 số: dọn SẠCH cả 6 ô (mã 5 số không lẫn số cũ, trang không gửi đi) → xin mã mới → hoàn tất; KONAMI chỉ "
           "nhận đúng các mã khách đưa" % widget, (job["status"], job["message"], job["otp"]["seq"], g.k_submits))
    # (b3) dọn mà các ô KHÔNG sạch (trang không lùi ô khi xoá lùi ở ô trống — kiểu ô mã lạ): nhìn lại thấy còn số cũ → KHÔNG gõ mã mới đè lên
    g, r, job = run("T-042b3", "tapped", ["999999", "654321"], konami_noback=True)
    ok(job["status"] == "failed" and "vẫn còn số" in (job["message"] or "") and g.k_submits == ["999999"]
       and "".join(k for k in g.keylog if k.isdigit()) == "999999",
       "dọn xong nhìn lại vẫn còn số cũ → không gõ mã mới (không gửi mã lẫn số), đơn dừng là lỗi máy",
       (job["status"], job["message"], g.k_submits))
    # (b4) sau khi KONAMI báo sai, bố cục trang LỆCH hẳn (hụt ngưỡng từ của mốc) — lời «mã sai» (luật otp_wrong) vẫn là bằng chứng đang ở trang mã
    g, r, job = run("T-042b4", "tapped", ["111111", "654321"], konami_shift=True)
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g.k_submits == ["111111", "654321"],
       "trang báo sai rồi bố cục lệch xa mốc → vẫn nhận ra trang mã nhờ luật «mã sai» → đóng bàn phím, cuộn, dọn, gõ mã 2 → hoàn tất",
       (job["status"], job["message"], job["otp"]["seq"], g.k_submits))
    # (b5) kiểm «ô đã sạch» không bị chặn nhầm bởi chữ số KHÔNG nằm trong ô: giờ / % pin trên thanh trạng thái đổi theo mỗi lần đọc (pin đọc
    #      thiếu dấu %), bộ đọc chữ chập chờn «thấy» một chữ số có MỘT lần — vẫn dọn, gõ mã 2, hoàn tất; ô còn số thật thì vẫn chặn (b3)
    for i, (name, beh) in enumerate((("giờ + pin đổi số", {"status_bar": True}), ("đọc chập chờn", {"ocr_ghost": True}),
                                     ("cả hai", {"status_bar": True, "ocr_ghost": True}))):
        g, r, job = run("T-042b5-%d" % i, "tapped", ["111111", "654321"], **beh)
        ok(job["status"] == "done" and job["otp"]["seq"] == 2 and g.k_submits == ["111111", "654321"],
           "[%s] chữ số ngoài ô mã đổi / hiện thoáng qua → KHÔNG bị tưởng là ô còn số: dọn, gõ mã 2 → hoàn tất" % name,
           (job["status"], job["message"], job["otp"]["seq"], g.k_submits))
    g, r, job = run("T-042b6", "tapped", ["999999", "654321"], konami_noback=True, status_bar=True, ocr_ghost=True)
    ok(job["status"] == "failed" and "vẫn còn số" in (job["message"] or "") and g.k_submits == ["999999"]
       and "".join(k for k in g.keylog if k.isdigit()) == "999999",
       "có giờ / pin đổi số + đọc chập chờn mà ô còn số cũ THẬT → vẫn chặn, không gõ mã mới", (job["status"], job["message"], g.k_submits))
    # (b7…) ô DÍNH (xoá lùi không xoá được số ở ô cuối / hai ô cuối) kèm các kiểu đọc chữ dễ che số còn sót — tất cả phải KHÔNG gõ mã mới:
    #       pin «9» trên thanh trạng thái lúc lấy mốc (từng che đúng số «9» trong ô → KONAMI nhận «654329»), bộ đọc hụt số trong ô một lần /
    #       lúc thấy lúc hụt, bộ đọc GỘP các ô («99») có / không có vị trí dòng chữ
    for name, beh in (("pin «9» lúc lấy mốc", dict(konami_sticky=5, status_bar=True, battery="9")),
                      ("đọc hụt số trong ô một lần", dict(konami_sticky=5, ocr_drop_box="once")),
                      ("lúc thấy lúc hụt số trong ô", dict(konami_sticky=5, ocr_drop_box="alt")),
                      ("gộp các ô, có vị trí dòng", dict(konami_sticky=4, ocr_merge=True)),
                      ("gộp các ô, KHÔNG có vị trí dòng", dict(konami_sticky=4, ocr_merge=True, ocr_no_lines=True)),
                      ("một ô dính, KHÔNG có vị trí dòng", dict(konami_sticky=5, ocr_no_lines=True)),
                      # mốc «ô trống» lấy GIAO hai lần đọc: thứ thoáng qua lúc lấy mốc không được che số còn trong ô (kiểm độc lập lần 4: «654329»)
                      ("giờ «9:41» đọc lệch «9 41» một lần lúc lấy mốc", dict(konami_sticky=5, status_bar=True, clock_misread=True)),
                      ("số ma «9» một lần lúc lấy mốc", dict(konami_sticky=5, baseline_ghost=True)),
                      ("số ma «9» một lần lúc lấy mốc, KHÔNG có vị trí dòng", dict(konami_sticky=5, baseline_ghost=True, ocr_no_lines=True)),
                      # …và đọc sai GIỐNG NHAU ở MỌI lần lúc lấy mốc (GIAO hai lần đọc không lọc được)
                      ("giờ đọc lệch «9 41» MỌI lần lúc lấy mốc", dict(konami_sticky=5, status_bar=True, clock_misread="all")),
                      ("số ma «9» MỌI lần lúc lấy mốc", dict(konami_sticky=5, baseline_ghost="all")),
                      ("số ma «9» MỌI lần lúc lấy mốc, KHÔNG có vị trí dòng", dict(konami_sticky=5, baseline_ghost="all", ocr_no_lines=True)),
                      # số dính viền ô («9.», «|9») vẫn là số trong ô
                      ("số dính viền ô «9.»", dict(konami_sticky=5, ocr_box_fmt="%s.")),
                      ("số dính viền ô «|9», KHÔNG có vị trí dòng", dict(konami_sticky=5, ocr_box_fmt="|%s", ocr_no_lines=True))):
        g, r, job = run("T-042b7-%d" % len(asked), "tapped", ["999999", "654321"], **beh)
        ok(job["status"] == "failed" and "vẫn còn số" in (job["message"] or "") and g.k_submits == ["999999"]
           and "".join(k for k in g.keylog if k.isdigit()) == "999999",
           "[ô dính + %s] còn số cũ trong ô → KHÔNG gõ mã mới (không gửi mã lẫn số), đơn dừng" % name,
           (job["status"], job["message"], g.k_submits, g.k_boxes))
    g, r, job = run("T-042b8", "tapped", ["111111", "654321"], ocr_no_lines=True)
    ok(job["status"] == "done" and g.k_submits == ["111111", "654321"],
       "bộ đọc không cho vị trí dòng mà các ô đã sạch thật → vẫn gõ mã 2, hoàn tất (mốc và lần kiểm cùng cách đọc)",
       (job["status"], job["message"], g.k_submits))
    g, r, job = run("T-042b9", "tapped", ["111111", "654321"], ocr_box_fmt="[%s]")
    ok(job["status"] == "done" and g.k_submits == ["111111", "654321"],
       "bộ đọc dính viền ô vào số («[1]») mà các ô đã sạch thật → vẫn gõ mã 2, hoàn tất", (job["status"], job["message"], g.k_submits))
    # (c) pool khai mã 6 số (`otp.digits`): mã 5 số KHÔNG được gõ vào trang (không tốn lượt thử của tài khoản), xin khách mã mới, không tính lỗi máy
    g, r, job = run("T-042c", "tapped", ["65432", "654321"], pool="game-konami6")
    typed = "".join(k for k in g.keylog if k.isdigit())
    ok(job["status"] == "done" and job["otp"]["seq"] == 2 and typed == "654321" and g.k_submits == ["654321"] and fault_of(r, "T-042c") is False
       and "6 chữ số" in r.text() and "không gõ" in r.text(),
       "pool khai 6 số: mã 5 số không gõ vào trang (chỉ gõ mã đúng 6 số), nhật ký nói rõ, xin khách mã mới, đơn hoàn tất, không phải lỗi máy",
       (job["status"], job["message"], job["otp"]["seq"], typed, g.k_submits, fault_of(r, "T-042c")))
    c42 = [a for a in asked if a[0] == "T-042c"]
    ok(len(c42) == 2 and c42[0][2:] == ("first", None) and c42[1][2] == "wrong" and "6 chữ số" in (c42[1][3] or ""),
       "lần xin mã thứ 2 có lý do «wrong» + lời nhắn cho khách «… 6 chữ số» (lần đầu không có lời nhắn)", c42)
    # (f) chốt an toàn: lúc chạy lại các bước «Nhập OTP», màn hình KHÔNG còn là trang nhập mã (ở đây: màn lạ «Đang xử lý») → không bấm «Done»,
    #     không vuốt, không xoá / gõ gì; lỗi bước nhập OTP (lỗi máy)
    def lost(g, attempt):
        if attempt == 2:
            g.screen = "frozen"
            g.at_lost = (len(g.keys), len(g.keylog), g.clicks, len(g.gestures))
    g, r, job = run("T-042f", "tapped", ["111111", "654321"], on_ask=lost)
    after = (len(g.keys), len(g.keylog), g.clicks, len(g.gestures))
    ok(job["status"] == "failed" and "không đưa được trang nhập mã" in (job["message"] or "") and g.k_submits == ["111111"]
       and getattr(g, "at_lost", None) == after and fault_of(r, "T-042f") is True,
       "màn hình không còn là trang nhập mã khi phải gõ lại → không nhấn phím / gõ / bấm / vuốt gì thêm, đơn hỏng là lỗi máy (không gõ mã lên màn lạ)",
       (job["status"], job["message"], g.k_submits, getattr(g, "at_lost", None), after, fault_of(r, "T-042f")))
    # (d) pool khai 6 số mà khách đưa mã có khoảng trắng («654 321») → bỏ khoảng trắng, gõ đúng 6 số
    g, r, job = run("T-042d", "tapped", ["654 321"], pool="game-konami6")
    ok(job["status"] == "done" and job["otp"]["seq"] == 1 and g.k_submits == ["654321"],
       "mã có khoảng trắng → bỏ khoảng trắng rồi mới kiểm số chữ số / gõ", (job["status"], job["message"], g.k_submits))
    # (e) khách đưa mã sai độ dài mãi → hết lượt xin của pool: do KHÁCH (không phải lỗi máy), không mã nào tới KONAMI
    g, r, job = run("T-042e", "tapped", ["12345", "1234567", "12 34"], pool="game-konami6")
    ok(job["status"] in ("failed", "paused") and job["otp"]["seq"] == 3 and g.k_submits == [] and not [k for k in g.keylog if k.isdigit()]
       and fault_of(r, "T-042e") is not True and g.purchases == [],
       "mã sai độ dài cả 3 lần → không gõ gì vào trang, hết lượt xin mã (web mới: tạm dừng chờ khách; web cũ: thất bại) — do khách, không phải lỗi máy",
       (job["status"], job["message"], job["otp"]["seq"], g.k_submits, fault_of(r, "T-042e")))


def manual_hold_tests(shop, hrig, one, pool, holding, waiting, calls, first):
    """Thao tác TAY của người vận hành (app cửa sổ — gui.Api.machine_manual) lên máy đang TREO sau đăng nhập; AI / MCP / dòng lệnh (control.AppHost)
    và máy ON HOLD đối soát vẫn bị chặn. Gắn bộ chạy của bài thử vào gui thay cho bộ chạy thật."""
    import control, gui
    real = (gui.RUNNER, gui.CLAIMS, gui.MGR, gui.WEBDEV)
    navs = {}
    import types
    import gateway as gateway_mod
    types_ns = types.SimpleNamespace

    def types_clock():
        return types_ns(t=0.0)

    class Mgr:
        board_map, sessions = {}, navs

        def _udid(self, name): return None
        def session(self, name): return navs[name]

    def attach(rg):
        navs.clear()
        navs[rg.name] = rg.nav
        gui.RUNNER, gui.MGR, gui.WEBDEV = rg.runner, Mgr(), None
        gui.CLAIMS = control.Claims(running=rg.runner.is_running)
        return gui.Api(), control.AppHost(gui.MGR, rg.runner, None, gui.CLAIMS)
    tap = {"type": "tap", "x": 7, "y": 9}
    try:
        g = FakeGame(accounts(), shop_locked=True)
        r = hrig(g)
        r.nav.e.udid, r.nav.h.port = "FAKE-UDID-48", "COM-48"
        r.runner.MAX_FAULTS = 99
        r.start()
        api, ai = attach(r)
        ok(api.machine_manual(r.name, tap)["ok"] is False and gui.CLAIMS.names() == [], "máy đang nhận đơn mà KHÔNG treo → app không được thao tác tay")
        h = shop.create_order("T-048k0", "a@test.vn", "PassA#1", one, pool=pool)
        ok(holding(h) and waiting(r), "(đơn kẹt → treo)")
        wait_until(lambda: shop.job(h)["images"], 10)            # (ảnh lỗi của lần treo gửi xong rồi mới đếm lời gọi web)
        n0, web0, seen = g.clicks, len([c for c in calls(h) if c["what"] != "job"]), []
        real_tap = r.nav.tap_at

        def spy(x, y, *a, **kw):
            seen.append((x, y, getattr(r.nav, "observer", None), getattr(r.nav, "step_helper", None), getattr(r.nav, "evidence", None)))
            return real_tap(x, y, *a, **kw)
        r.nav.tap_at = spy
        res = api.machine_manual(r.name, tap)
        typed = api.machine_manual(r.name, {"type": "type", "text": "khach-bi-mat"})
        key = api.machine_manual(r.name, {"type": "key", "name": "enter"})
        r.nav.tap_at = real_tap
        ok(res["ok"] and typed["ok"] and key["ok"] and g.clicks == n0 + 1 and seen == [(7, 9, None, None, None)],
           "app cửa sổ: máy TREO sau đăng nhập → bấm / gõ / phím được; lúc đó không AI, không lịch sử bước, không ảnh bằng chứng", (res, typed, key, seen))
        txt = r.text()
        ok("Thao tác tay (đơn đang treo): bấm |" in txt and "gõ chữ" in txt and "nhấn phím" in txt and "khach-bi-mat" not in txt and "(7, 9)" not in txt,
           "mỗi thao tác một dòng nhật ký máy — chỉ LOẠI thao tác, không chữ đã gõ, không toạ độ",
           txt[-300:])
        ok(waiting(r) and shop.job_row(h).get("hold_since") and len([c for c in calls(h) if c["what"] != "job"]) == web0 and gui.CLAIMS.names() == [],
           "thao tác tay không đổi trạng thái treo, không gọi web (ngoài nhịp hỏi job), làm xong thì nhả máy")
        bad = [api.machine_manual(r.name, a) for a in ({"type": "home"}, {"type": "launch", "app": "x"}, {"type": "combo", "keys": "gui h"}, {"type": "tap_text", "text": "x"},
                                                       {"type": "key", "name": "home"}, {"type": "type", "text": "{{password}}"}, {"type": "tap", "x": -1, "y": 2}, None)]
        ok(not any(b["ok"] for b in bad) and g.clicks == n0 + 1, "về màn chính / mở app / tổ hợp phím / loại bước khác / {{biến}} → từ chối", bad)
        blocked = [api.run_step(r.name, tap), api.test_flow(r.name, [tap]), api.test_api_steps(r.name, [tap]), api.iphone_setup(r.name), api.pointer_fix(r.name)]
        ok(not any(b["ok"] for b in blocked) and g.clicks == n0 + 1, "thử bước / thử kịch bản / Setup / Con trỏ trên máy đang treo → vẫn bị chặn", blocked)

        def ai_sees(name):
            ai.mgr._udid = lambda n: "U"
            try:
                ai.eyes(name)
                return True
            except control.ToolError:
                return False
        ok(bool(ai.acquire(r.name)) and not ai_sees(r.name), "AI / MCP / dòng lệnh: máy đang treo vẫn bị chặn cả điều khiển lẫn xem màn hình")
        gui.WEBDEV = object()
        ok(api.machine_manual(r.name, tap)["ok"] is False and gui._web_gate("machine_manual"), "chế độ web (có thể do AI điều khiển) → từ chối")
        gui.WEBDEV = None
        # đang thao tác dở mà có lệnh tiếp tục → đơn CHỜ thao tác xong mới chạy tiếp; trong lúc đó AI không chen được
        g.behavior["shop_locked"] = False
        with gui._ManualHold(r.name) as why:
            taps0 = g.shop_taps
            ok(why is None and bool(ai.acquire(r.name)) and api.machine_manual(r.name, tap)["ok"] is False, "một thao tác tay một lúc; AI không chen được", why)
            res = r.runner.hold_resume(r.name, first)
            ok(res[0] is False and "CHƯA tự mua" in res[1] and "Đã nạp tay" in res[1], "đã có thao tác tay: «Tiếp tục» mà chưa xác nhận «chưa tự mua» → từ chối", res)
            ok(r.runner.hold_resume(r.name, first, not_bought=True)[0] is True, "(xác nhận «chưa tự mua» + «Tiếp tục từ bước 1» khi thao tác tay chưa xong)")
            time.sleep(0.6)
            ok(g.shop_taps == taps0 and not calls(h, what="hold/resume"), "đơn KHÔNG chạy tiếp, chưa báo web khi thao tác tay còn dở", g.shop_taps)
        job = shop.wait_job(h, ("done", "failed", "review"), 30)
        ok(job["status"] == "done" and len(g.purchases) == 1, "thao tác xong → đơn chạy tiếp → HOÀN TẤT (một lần mua)", (job["status"], job["message"]))
        first_label = first

        def stuck(ref):
            g.behavior["shop_locked"] = True
            hh = shop.create_order(ref, "a@test.vn", "PassA#1", one, pool=pool)
            ok(holding(hh) and waiting(r), "(đơn kẹt → treo)")
            wait_until(lambda: shop.job(hh)["images"], 10)
            return hh

        def acks(hh):
            return calls(hh, what="hold/ack")
        lh = lambda: r.status().get("login_hold") or {}
        # TIỀN (a): người vận hành tự mua tay / có thao tác tay → lệnh TỪ XA không được chạy; chỉ người ở app xác nhận
        h = stuck("T-048k3")
        ok(api.machine_manual(r.name, tap)["ok"] and lh().get("manual") is True, "thao tác tay → bản ghi treo có cờ «đã có thao tác tay» (hiện trong app)", lh())
        ok(((r.journal.get(r.name) or {}).get("hold") or {}).get("manual") is True, "cờ ghi bền vào sổ đơn")
        g.behavior["shop_locked"] = False
        g.purchases.append(("a@test.vn", "MUA TAY"))
        ok(shop.admin_hold_resume(h, first_label) is None, "(quản trị ra lệnh tiếp tục từ xa)")
        ok(wait_until(lambda: lh().get("remote") == first_label, 5), "app hiện «có lệnh tiếp tục từ xa đang chờ»", lh())
        time.sleep(0.8)
        ok(not acks(h) and shop.job_row(h).get("hold_since") and g.purchases.count(("a@test.vn", "coin_1050")) == 1 and r.text().count("Có lệnh tiếp tục TỪ XA") == 1,
           "đã có thao tác tay: lệnh từ xa KHÔNG được xác nhận, không chạy, không mua — vẫn treo; nhật ký một lần", (acks(h), g.purchases))
        ok(api.machine_hold_resume(r.name, first_label)["ok"] is False and api.machine_hold_resume(r.name, first_label, "yes")["ok"] is False and not calls(h, what="hold/resume"),
           "app: chưa tích «chưa tự mua» → không tiếp tục")
        ok(shop.admin_hold_done(h) is None and wait_until(lambda: g.user is None and r.status().get("status") == "Chờ đơn", 15)
           and g.purchases.count(("a@test.vn", "coin_1050")) == 1, "quản trị «Đã nạp tay → hoàn tất» → kết thúc, máy KHÔNG mua lần nữa", g.purchases)
        # TIỀN (b): máy đang «Tạm dừng» (người cầm iPhone) + lệnh từ xa → không chạy; bỏ tạm dừng rồi vẫn phải xác nhận ở app
        h = stuck("T-048k4")
        r.runner.pause_machine(r.name)
        g.behavior["shop_locked"] = False
        ok(shop.admin_hold_resume(h, first_label) is None and wait_until(lambda: lh().get("remote") == first_label, 5), "(máy đang Tạm dừng, quản trị ra lệnh từ xa)")
        time.sleep(0.6)
        ok(not acks(h) and shop.job_row(h).get("hold_since"), "máy đang Tạm dừng → lệnh từ xa KHÔNG được xác nhận / chạy")
        r.runner.resume_machine(r.name)
        time.sleep(0.6)
        ok(not acks(h) and lh().get("manual") is True, "bỏ Tạm dừng rồi vẫn cần người ở app xác nhận (máy đã qua tay người)")
        ok(r.runner.hold_resume(r.name, first_label, not_bought=True)[0] is True and shop.wait_job(h, ("done", "failed", "review"), 30)["status"] == "done"
           and g.purchases.count(("a@test.vn", "coin_1050")) == 2, "người ở app xác nhận → chạy tiếp → hoàn tất, một lần mua", g.purchases)
        # cờ thao tác tay gắn với ĐƠN: đơn A có thao tác tay, quản trị huỷ → đơn B treo mà chưa ai đụng → lệnh từ xa chạy bình thường
        h = stuck("T-048kA")
        ok(api.machine_manual(r.name, tap)["ok"] and lh().get("manual") is True, "(đơn A: có thao tác tay)")
        shop.admin_hold_cancel(h)
        ok(wait_until(lambda: g.user is None and r.status().get("status") == "Chờ đơn", 15), "(quản trị huỷ đơn A)")
        n_buy = g.purchases.count(("a@test.vn", "coin_1050"))
        h = stuck("T-048kB")
        ok(lh().get("manual") is False and r.runner.workers[r.name]["hold_req"].hands is False, "đơn B treo, chưa ai đụng: KHÔNG mang cờ thao tác tay của đơn A", lh())
        g.behavior["shop_locked"] = False
        ok(shop.admin_hold_resume(h, first_label) is None and shop.wait_job(h, ("done", "failed", "review"), 30)["status"] == "done"
           and g.purchases.count(("a@test.vn", "coin_1050")) == n_buy + 1, "…lệnh từ xa cho đơn B chạy như thường")
        # «Tạm dừng» rơi đúng lúc chờ phản hồi hold/ack (từ xa) / hold/resume (app đã xác nhận) → không chạy, không mua, treo lại
        for what in ("hold_ack", "hold_resume"):
            h = stuck("T-048k-%s" % what)
            g.behavior["shop_locked"] = False
            taps0, n_buy, n_hold = g.shop_taps, len(g.purchases), len([c for c in calls(h, what="hold")])
            real_call = getattr(r.client, what)

            def slow(*a, real_call=real_call, **k):
                out_ = real_call(*a, **k)                      # web ĐÃ nhận, phản hồi đang trên đường về
                r.runner.pause_machine(r.name)
                r.runner.resume_machine(r.name)                # (kể cả khi bấm Tiếp tục lại ngay)
                return out_
            setattr(r.client, what, slow)
            try:
                if what == "hold_ack":
                    shop.admin_hold_resume(h, first_label)
                else:
                    r.runner.hold_resume(r.name, first_label, not_bought=True)
                ok(wait_until(lambda: len(calls(h, what="hold")) > n_hold, 10) and waiting(r) and g.shop_taps == taps0 and len(g.purchases) == n_buy
                   and lh().get("manual") is True and "coi như ĐÃ DÙNG" in r.text(), "Tạm dừng giữa lúc chờ phản hồi %s → KHÔNG chạy, treo lại, báo rõ" % what,
                   (g.shop_taps, taps0, lh()))
            finally:
                setattr(r.client, what, real_call)
            ok(r.runner.hold_resume(r.name, first_label, not_bought=True)[0] and shop.wait_job(h, ("done", "failed", "review"), 30)["status"] == "done"
               and len(g.purchases) == n_buy + 1, "…người ở app xác nhận → chạy tiếp, mua một lần")
        # …hoặc rơi vào khe giữa lúc quyết định chạy và bước đầu tiên (đang nhìn xem có bảng mua không)
        h = stuck("T-048k-khe")
        g.behavior["shop_locked"] = False
        taps0, once_, real_gate = g.shop_taps, [1], jobflow.JobFlow._sheet_gate

        def gate(self, start):
            if once_:
                once_.pop()
                r.runner.pause_machine(r.name)
            return real_gate(self, start)
        jobflow.JobFlow._sheet_gate = gate
        try:
            shop.admin_hold_resume(h, first_label)
            ok(wait_until(lambda: len(calls(h, what="hold")) >= 2, 10) and waiting(r) and g.shop_taps == taps0 and lh().get("manual") is True,
               "Tạm dừng ngay trước bước đầu tiên → không chạy bước nào, treo lại", (g.shop_taps, taps0))
        finally:
            jobflow.JobFlow._sheet_gate = real_gate
        ok(r.runner.hold_resume(r.name, first_label, not_bought=True)[0] and shop.wait_job(h, ("done", "failed", "review"), 30)["status"] == "done",
           "máy vẫn đang Tạm dừng, người ở app xác nhận → đơn đang treo chạy tiếp (không treo lại vòng vòng)")
        r.runner.resume_machine(r.name)
        # không mua qua app: bảng mua App Store / hộp mật khẩu Apple đang mở → từ chối mọi thao tác tay
        h = stuck("T-048k5")
        real_lines, line = r.nav.e.text_lines, lambda t, y: {"text": t, "x": 20, "y": y, "w": 20, "h": 6}
        for ls, what in (([line("App Store", 10), line("$0.99", 20), line("Purchase", 9)], "BẢNG MUA"), ([line("Sign in with Apple ID", 10), line("Password", 20)], "mật khẩu Apple")):
            r.nav.e.text_lines = lambda img=None, ls=ls: ls
            n1, k1 = g.clicks, len(g.keylog)
            res = [api.machine_manual(r.name, a) for a in (tap, {"type": "key", "name": "enter"}, {"type": "type", "text": "x"}, {"type": "hold", "x": 1, "y": 1},
                                                          {"type": "swipe", "x1": 1, "y1": 1, "x2": 9, "y2": 9}, {"type": "open_game"})]
            ok(not any(x["ok"] for x in res) and all(what.lower() in x["error"].lower() for x in res) and g.clicks == n1 and len(g.keylog) == k1,
               "màn hình có %s mà không đọc ra chỗ được bấm / thao tác khác cú bấm → app từ chối" % what, res)
        n1, r.nav.e.text_lines = g.clicks, lambda img=None: [line("Purchase", 30), line("Purchase history", 50)]
        ok(api.machine_manual(r.name, tap)["ok"] is True and g.clicks == n1 + 1, "chỉ có chữ «Purchase» (không phải bảng mua) → vẫn bấm được")
        # có kiểm soát: bảng mua → bấm được NGOÀI dải nút «Purchase» (✕); hộp mật khẩu → chỉ «Cancel», bấm đúng tâm chữ
        nv = SheetNav(types_clock(), stale=True)
        at = lambda x, y, t="tap": jobflow.manual_gate(nv, {"type": t, "x": x, "y": y})
        x0, y0, x1, y1 = nv.BUTTON
        inside = [at(x, y) for x in (x0, (x0 + x1) // 2, x1) for y in (y0, (y0 + y1) // 2, y1)] + [at(1263 - 55, 375), at(1263 + 55, 375), at(1263, y0 - 40), at(1263, y1 + 40)]
        ok(not any(a for a, _ in inside) and all("Purchase" in w for _, w in inside), "ảnh thật đơn 78: MỌI điểm trên nút «Purchase» (nút dài hơn chữ) + lề 40 px → từ chối, lời rõ", inside[0][1])
        ok(at(734, 80)[0] == {"type": "tap", "x": 734, "y": 80} and at(300, 400)[0], "bấm ✕ / ngoài nút khi có bảng mua → được, đúng điểm đã bấm")
        ok(not any(at(734, 80, t)[0] for t in ("hold", "swipe", "key", "type", "launch")), "có bảng mua: bấm giữ / vuốt / phím / gõ / mở app → từ chối")
        nv.button = ""
        ok(at(734, 80)[0] is None and "chưa đọc ra nút" in at(734, 80)[1], "có bảng mua mà không đọc ra nút «Purchase» → không cho bấm đâu cả")
        nv.lines = lambda: []
        ok(at(734, 80)[0] is None and "Chụp lại" in at(734, 80)[1], "đọc hụt cả «App Store» lẫn «Purchase» mà ảnh có tấm sáng của bảng mua → không cho bấm đâu cả", at(734, 80)[1])
        # nền trắng gần kín mà ĐỌC ĐƯỢC nhiều chữ, không dấu nào của bảng mua / hộp Apple → chỉ nút đóng (tâm chữ) + «Mở game»
        page = [("Cancel", 86, 43, 110, 30), ("my.konami.net", 667, 43, 200, 30), ("KONAMI ID", 667, 200, 200, 40), ("E-mail address", 667, 300, 260, 30), ("Login", 667, 420, 120, 40),
                ("Done", 1256, 708, 80, 30)]
        nv.lines = lambda: page
        ok(at(100, 50)[0] == {"type": "tap", "x": 86, "y": 43} and at(1250, 700)[0] == {"type": "tap", "x": 1256, "y": 708} and at(0, 0, "launch")[0], "trang web nền trắng: bấm «Cancel» / «Done» (đúng tâm chữ) và «Mở game» → được")
        ok(at(667, 420)[0] is None and at(400, 600)[0] is None and not any(at(86, 43, t)[0] for t in ("key", "type", "hold", "swipe")) and "Mở game" in at(667, 420)[1], "…mọi thao tác khác vẫn từ chối, lời rõ",
           at(667, 420)[1])
        for extra in (("One-time charge", 1053, 590, 31, 199), ("Apple ID", 667, 100, 200, 30), ("$0.99", 1016, 646, 39, 94)):
            nv.lines = lambda extra=extra: page + [extra]
            ok(at(100, 50)[0] is None and at(0, 0, "launch")[0] is None, "…có một dấu của bảng mua / hộp Apple («%s») → khoá hoàn toàn" % extra[0])
        nv.lines = lambda: page[:3]
        ok(at(100, 50)[0] is None, "…đọc được quá ít chữ → vẫn khoá")
        nv.lines = lambda: [("Password", 667, 330, 160, 30), ("Cancel", 580, 440, 100, 34), ("Sign In", 760, 440, 100, 34)]
        ok(at(590, 432)[0] == {"type": "tap", "x": 580, "y": 440} and at(760, 440)[0] is None and at(667, 330)[0] is None, "hộp mật khẩu đọc hụt tiêu đề (chỉ còn Password + Sign In + Cancel) → vẫn chỉ cho «Cancel»")
        nv.lines, nv.image = (lambda: [("Password", 667, 330, 160, 30), ("Login", 667, 440, 100, 34)]), (lambda: np.zeros((750, 1334, 3), dtype=np.uint8))
        ok(at(667, 330)[0] is not None, "trang đăng nhập khác (Password + Login) không bị coi là hộp mật khẩu Apple")
        del nv.lines, nv.image
        nv.button, nv.state, nv.ok_after = "Purchase", "pw", None
        ok(at(590, 432)[0] == {"type": "tap", "x": 580, "y": 440} and at(760, 440)[0] is None and at(734, 80)[0] is None and "Cancel" in at(760, 440)[1]
           and not any(at(580, 440, t)[0] for t in ("key", "type", "hold", "swipe")), "có hộp mật khẩu: chỉ bấm trúng «Cancel» (tool bấm đúng tâm chữ); «Sign In», ✕, gõ, phím → từ chối")
        r.nav.e.text_lines = lambda img=None: [dict(line("App Store", 10), x=300), dict(line("Purchase", 300), x=300)]
        n1 = g.clicks
        ok(api.machine_manual(r.name, tap)["ok"] is True and g.clicks == n1 + 1 and g.pointer[:2] == (7, 9), "app: bảng mua đang mở, bấm ✕ → máy bấm đúng chỗ")
        r.nav.e.text_lines = lambda img=None: [line("Sign in with Apple ID", 100), dict(line("Cancel", 12), x=12)]
        n1 = g.clicks
        ok(api.machine_manual(r.name, tap)["ok"] is True and g.clicks == n1 + 1 and g.pointer[:2] == (12, 12)
           and api.machine_manual(r.name, {"type": "type", "text": "x"})["ok"] is False and api.machine_manual(r.name, {"type": "tap", "x": 40, "y": 70})["ok"] is False
           and g.clicks == n1 + 1, "app: hộp mật khẩu → «Cancel» bấm được (tâm chữ), gõ / bấm chỗ khác bị từ chối", g.pointer)
        seq = [[], [line("App Store", 10), line("Purchase", 9)]]                   # bảng mua hiện ra lúc con trỏ đang được đưa tới
        r.nav.e.text_lines = lambda img=None: seq.pop(0) if len(seq) > 1 else seq[0]
        n1 = g.clicks
        ok(api.machine_manual(r.name, tap)["ok"] is False and g.clicks == n1, "bảng mua hiện ra trong lúc đưa con trỏ → không bấm")
        r.nav.e.text_lines = real_lines
        # mở app game (game văng ra màn chính): không `fresh`, không đăng nhập lại
        g.screen, k1 = "home", g.keylog.count("a@test.vn")
        ok(api.machine_manual(r.name, {"type": "open_game"})["ok"] is True and g.screen == "main" and g.user == "a@test.vn" and g.keylog.count("a@test.vn") == k1,
           "«Mở game»: game văng → mở lại app, vẫn ở tài khoản khách", (g.screen, g.user))
        # W2: trang lỗi HTML của nginx / WAF khi hỏi job → vẫn treo; chỉ mã đúng của web mới là «đã kết thúc»
        real_job = r.client.job
        for code in (403, 404, 502):
            r.client.job = lambda jid_, code=code: (_ for _ in ()).throw(GatewayError(code, "http_error", "<html>"))
            ok(wait_until(lambda: "mất kết nối" in (r.status().get("status") or ""), 5) and r.running() and g.user == "a@test.vn", "GET job → %d HTML: vẫn TREO, không đăng xuất" % code)
            r.client.job = real_job
            ok(wait_until(lambda: "mất kết nối" not in (r.status().get("status") or ""), 5), "(hỏi lại được)")
        E = GatewayError
        ok([x.kind == "gone" for x in (E(404, "job_not_found"), E(403, "job_other_install"), E(404, "http_error"), E(403, "http_error"), E(404, "not_found"), E(500, "job_not_found"),
                                          E(0, "network"))] == [True, True, False, False, False, False, False], "chỉ mã đúng của web nghĩa là job không còn của máy")
        # …kể cả lúc «Chạy lại» máy đang giữ đơn treo
        r.stop()
        r.client.job = lambda jid_: (_ for _ in ()).throw(GatewayError(403, "http_error", "<html>"))
        r.start()
        time.sleep(1.0)
        ok(r.running() and g.user == "a@test.vn" and (r.journal.get(r.name) or {}).get("phase") == "holding", "Chạy lại mà hỏi job ra 403 HTML → chờ, không đăng xuất, sổ vẫn «holding»")
        r.client.job = real_job
        ok(waiting(r, 15) and lh().get("manual") is True, "hỏi được → nhận lại job treo; cờ thao tác tay còn sau khi chạy lại", lh())
        # W4: đổi tên máy khi đơn còn treo — nhận ra theo iPhone / cổng board
        r.stop()
        ok(shop.job_row(h).get("hold_since") is not None, "(máy dừng, đơn còn treo)")
        hold = (r.journal.get(r.name) or {}).get("hold") or {}
        ok(hold.get("udid") == "FAKEUDID48" and hold.get("port") == "COM-48", "bản ghi treo có iPhone + cổng board", hold)
        import runner as runner_mod
        fresh = runner_mod.Runner(lambda n: r.nav, gateway_factory=lambda: r.client, journal=Journal(r.jdir))           # app mở lại
        ids = {"ten-moi": ("FAKE-UDID-48", "COM-9"), "ten-moi-2": (None, "COM-48"), "khac": ("U-KHAC", "COM-1")}
        fresh.ident = lambda n: ids.get(n, (None, None))
        gui.RUNNER = fresh
        gui.CLAIMS = control.Claims(running=fresh.is_running)

        class Mgr2(Mgr):
            board_map, sessions = {n: v[1] for n, v in ids.items()}, {}

            def _udid(self, name): return ids.get(name, (None, None))[0]
        gui.MGR = Mgr2()
        ai2 = control.AppHost(gui.MGR, fresh, None, gui.CLAIMS)
        real_eyes, control.Eyes = control.Eyes, lambda u: "MAT"
        try:
            for n in ("ten-moi", "ten-moi-2"):
                try:
                    seen_ = ai2.eyes(n) if ids[n][0] else None
                except control.ToolError:
                    seen_ = None
                ok(fresh.conflict(n, *ids[n]) == r.name and bool(ai2.acquire(n)) and seen_ is None and fresh.start_machine(n, r.group, r.script) is False
                   and gui.Api().iphone_setup(n)["ok"] is False and gui.Api().machine_manual(n, tap)["ok"] is False,
                   "app mở lại, «%s» trỏ cùng %s với máy đang treo → AI, xin đơn, Setup đều bị chặn" % (n, "iPhone" if ids[n][0] else "board"))
            ok(bool(gui.Api()._port_guard("COM-48")) and gui.Api()._port_guard("COM-1") is None, "nạp / đổi tên board của máy đang treo → chặn; board khác thì không")
            # board của máy đang giữ cắm sang cổng KHÁC: vẫn nhận ra theo TÊN board (đã quét / phải hỏi thẳng board); không đặt tên trùng cho board khác
            real_probe, flashed_ = gui.esp.probe, []
            real_flash_, gui.esp.flash = gui.esp.flash, lambda port, name: flashed_.append(name) or {"ok": True}
            try:
                gui.esp.probe = lambda port, *a: {"name": r.name if port == "COM-77" else None}
                asked = bool(gui.Api()._port_guard("COM-77")) and gui.Api()._port_guard("COM-78") is None
                gui.MGR.board_map = dict(gui.MGR.board_map, **{r.name: "COM-88"})
                ok(asked and bool(gui.Api()._port_guard("COM-88")) and gui.Api().esp_flash("COM-88", "x-1")["ok"] is False and gui.Api().esp_flash("COM-1", r.name)["ok"] is False
                   and flashed_ == [], "nạp / đổi tên board: chặn theo TÊN board của máy đang giữ dù board đã sang cổng khác")
            finally:
                gui.esp.probe, gui.esp.flash = real_probe, real_flash_
            # «Apple Devices mất iPhone»: máy khác đã dừng mà còn giữ đơn treo → coi là bận, không khởi động lại phần nhận iPhone dùng chung
            import usbheal
            real_usb, busy_ = (usbheal.windows, usbheal.heal), []
            usbheal.windows, usbheal.heal = (lambda: True), (lambda udid, log, busy=None, **k: (busy_.append(busy()), ("skipped", ""))[1])
            try:
                nav_ = types_ns(e=types_ns(udid="U-KHAC"))
                fresh._usb_heal("khac", nav_, lambda *a: None, {})
                empty = runner_mod.Runner(lambda n: None, journal=None)
                empty._usb_heal("khac", nav_, lambda *a: None, {})
            finally:
                usbheal.windows, usbheal.heal = real_usb
            ok(busy_ == [True, False], "usbheal: có máy đã dừng còn giữ đơn treo → bận; không có → không bận", busy_)
            ok(ai2.acquire("khac") is None and ai2.eyes("khac") == "MAT", "máy khác không bị chặn oan")
        finally:
            control.Eyes = real_eyes
        api, ai = attach(r)
        shop.admin_hold_cancel(h)
        r.start()
        ok(wait_until(lambda: g.user is None and r.status().get("status") == "Chờ đơn", 15), "(quản trị kết thúc → đăng xuất)")
        # W3: sổ đơn KHÔNG ghi được sau khi web nhận treo → vẫn giữ treo trong bộ nhớ, báo người vận hành; không «thất bại», không đăng xuất
        real_set = r.journal.set

        def locked(name, **kw):
            if kw.get("phase") == "holding":
                raise PermissionError("tệp đang bị khoá")
            return real_set(name, **kw)
        r.journal.set = locked
        r.runner.HOLD_SAVE_TRIES = 2
        h = stuck("T-048k6")
        time.sleep(0.5)
        ok(not calls(h, what="result") and g.user == "a@test.vn" and r.text().count("KHÔNG ghi được sổ đơn") == 1 and r.running(),
           "không ghi được sổ đơn → vẫn TREO (bộ nhớ), báo một lần, không gửi «thất bại», không đăng xuất", r.text()[-200:])
        r.stop()
        ok(bool(r.runner.hold_reason(r.name)) and api.machine_manual(r.name, tap)["ok"] is False, "máy dừng vẫn bị giữ; không ghi bền được cờ thao tác tay → không cho thao tác")
        r.start()
        ok(waiting(r, 15) and g.keylog.count("a@test.vn") == k1 + 1, "Chạy lại khi sổ vẫn khoá → nhận lại job treo từ bộ nhớ, KHÔNG đăng nhập lại")
        r.journal.set = real_set
        g.behavior["shop_locked"] = False
        ok(shop.admin_hold_resume(h, first_label) is None and shop.wait_job(h, ("done", "failed", "review"), 30)["status"] == "done", "sổ ghi lại được, lệnh từ xa (không có thao tác tay) → hoàn tất")
        # W3: lỗi bất ngờ ngay sau khi web nhận treo → tool gửi «thất bại», web trả 409 `holding` → KHÔNG chạy bước kết thúc, quay lại vòng treo
        real_wait, once = jobflow.JobFlow._hold_wait, [1]

        def boom(self, rec):
            if once:
                once.pop()
                raise PermissionError("lỗi bất ngờ")
            return real_wait(self, rec)
        jobflow.JobFlow._hold_wait = boom
        try:
            h = stuck("T-048k7")
            wait_until(lambda: calls(h, what="result"), 10)
            ok(waiting(r, 15), "(máy báo lại «chờ quản trị»)")
            ok(not once and [c["error"] for c in calls(h, what="result")] == ["holding"] and g.user == "a@test.vn" and shop.job_row(h).get("hold_since"),
               "kết quả bị từ chối 409 `holding` → không đăng xuất, máy quay lại vòng treo", ([(c["what"], c["error"]) for c in calls(h)][-4:], g.user))
        finally:
            jobflow.JobFlow._hold_wait = real_wait
        g.behavior["shop_locked"] = False
        ok(shop.admin_hold_resume(h, first_label) is None and shop.wait_job(h, ("done", "failed", "review"), 30)["status"] == "done", "…rồi tiếp tục được như thường")
        # trang lỗi HTML ở mọi luồng ≠ «đơn đã đóng / web đã chốt»
        for code in (403, 404, 409):
            html = GatewayError(code, "http_error", "HTTP %d" % code)
            jobflow.gone_error(html)                     # (không ném gì)
            out = jobflow.Outcome("review", "x")
            rr = runner_mod.Runner(lambda n: None, journal=None)
            rr.RESULT_BASE, rr.RESULT_TRIES = 0.01, 2
            gw_ = types_ns(result=lambda *a, **k: (_ for _ in ()).throw(html))
            ok(html.kind == "network" and html.retryable and rr._deliver(gw_, "m", "1", "R", out, lambda *a, **k: None) is False,
               "gửi kết quả ra %d HTML → CHƯA gửi được, gửi lại sau (không coi là web đã chốt)" % code)
            known = GatewayError(code, {403: "job_other_install", 404: "job_not_found", 409: "conflict"}[code])
            gw_ = types_ns(result=lambda *a, **k: (_ for _ in ()).throw(known))
            ok(known.kind == "gone" and rr._deliver(gw_, "m", "1", "R", out, lambda *a, **k: None) is True, "…mã JSON đúng «%s» → thôi gửi như cũ" % known.error)
            tries_ = []
            fl = jobflow.JobFlow(r.nav, types_ns(upload_image=lambda *a, **k: (tries_.append(1), (_ for _ in ()).throw(html))[1],
                                                 pause=lambda *a, **k: (_ for _ in ()).throw(html), job=lambda j: (_ for _ in ()).throw(html)),
                                 {"id": "1", "run": 1, "items": []}, {"rules": []}, {}, device="m", features=frozenset(["pause"]), log=lambda *a, **k: None)
            fl.PAUSE_BACKOFF = (0, 0)
            gateway_mod.call_retry.__defaults__, dflt = (3, 0.0, lambda s: None), gateway_mod.call_retry.__defaults__
            try:
                sent_ = fl._upload("store", data=b"x")
                p_ = fl._pause("otp_timeout", "thử")
            finally:
                gateway_mod.call_retry.__defaults__ = dflt
            ok(sent_ is False and len(tries_) == 3, "gửi ảnh ra %d HTML → thử lại rồi báo chưa gửi được, đơn vẫn chạy" % code)
            ok(p_ is not None and p_.unsure == "otp_timeout" and p_.halt and p_.result is None, "tạm dừng chờ khách ra %d HTML → KHÔNG BIẾT, máy giữ (không bỏ đơn, không «làm như cũ»)" % code, p_ and p_.to_dict())
        try:
            jobflow.gone_error(GatewayError(409, "holding"))
            kind = None
        except Exception as e:
            kind = type(e)
        ok(kind is jobflow.JobHolding and not issubclass(kind, jobflow.JobGone), "409 `holding` ở mọi lời gọi khác ≠ «đơn đã đóng»", kind)
        # lỗi của MÁY (Apple ID không trả được) trước mốc tiền: đơn treo; quản trị kết thúc → đăng xuất rồi máy DỪNG; làm tiếp thành công → bỏ cờ
        real_buy, pay = jobflow.JobFlow._buy_one, [None]
        holding_calls = lambda hh: [c for c in calls(hh, what="hold") if c["code"] == 200]

        def buy(self, item, pv, mark=None):
            return ("failed_pay" if pay[0] == "pay" else "failed", "giả") if pay[0] else real_buy(self, item, pv, mark)
        lazy = [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "tap_text", "text": "Mua ngay", "money": True}]
        r.stop()
        jobflow.JobFlow._buy_one = buy
        try:
            def fresh_rig(kind):
                pay[0] = kind
                gg = FakeGame(accounts())
                rr = hrig(gg, local_steps={"nav": [{"type": "tap_text", "text": "Cửa hàng"}], "purchase": lazy})
                rr.start()
                hh = shop.create_order("T-048h-%d" % len(shop.hold_calls), "a@test.vn", "PassA#1", one, pool=pool)
                ok(holding(hh) and waiting(rr), "(%s trước mốc → treo)" % kind)
                return gg, rr, hh
            gg, rr, hh = fresh_rig("pay")
            nxt = shop.create_order("T-048h-sau", "a@test.vn", "PassA#1", one, pool=pool)
            shop.admin_hold_cancel(hh)
            ok(wait_until(lambda: not rr.running(), 15) and gg.user is None and "Apple ID" in (rr.runner.hold_reason(rr.name) or "") and shop.job(nxt)["status"] == "queued",
               "Apple ID không trả được → quản trị kết thúc đơn treo → máy đăng xuất rồi DỪNG, không nhận đơn kế tiếp", (rr.status(), shop.job(nxt)["status"]))
            shop.move_to_manual(nxt)
            gg, rr, hh = fresh_rig("pay")                # …kể cả khi app tắt lúc quản trị kết thúc
            rr.stop()
            shop.admin_hold_cancel(hh)
            rr.start()
            ok(wait_until(lambda: not rr.running(), 15) and gg.user is None and "Apple ID" in (rr.runner.hold_reason(rr.name) or ""), "…mở lại app sau khi quản trị kết thúc → cũng đăng xuất rồi dừng",
               rr.status())
            gg, rr, hh = fresh_rig("pay")
            pay[0] = None
            gg.screen = "shop"
            ok(shop.admin_hold_resume(hh, "Mua 1. Tap chữ «{{package.ocr_text}}»") is None and shop.wait_job(hh, ends := ("done", "failed", "review"), 30)["status"] == "done"
               and wait_until(lambda: rr.status().get("status") == "Chờ đơn", 10), "nạp tiền Apple ID rồi tiếp tục thành công → bỏ cờ, máy nhận đơn tiếp", rr.status())
            rr.stop()
            gg, rr, hh = fresh_rig("pay")                # Apple ID không trả được → tiếp tục, hỏng vì lỗi KHÁC (đã qua chỗ đó) → cờ theo lỗi mới nhất
            pay[0], gg.screen = "game", "shop"
            shop.admin_hold_resume(hh, "Mua 1. Tap chữ «{{package.ocr_text}}»")
            ok(wait_until(lambda: len(holding_calls(hh)) >= 2, 10) and waiting(rr), "(tiếp tục, game báo lỗi khác → treo lại)")
            shop.admin_hold_cancel(hh)
            ok(wait_until(lambda: gg.user is None and rr.status().get("status") == "Chờ đơn", 15) and rr.running(), "treo vì Apple ID rồi treo lại vì lỗi khác → quản trị kết thúc, máy KHÔNG dừng vì lỗi cũ",
               rr.status())
            rr.stop()
            # báo «purchasing» mà web trả 409 `conflict` (đơn vừa bị đóng) — cả luồng: không bấm nút mua, không treo, không kết quả, chạy bước kết thúc
            # (máy giả này đang kẹt ở hộp «Xác nhận mua» nên không đăng xuất được → máy dừng GIỮ, không nhận đơn khác khi còn ở tài khoản khách)
            pay[0] = None
            gg = FakeGame(accounts())
            rr = hrig(gg, local_steps={"nav": [{"type": "tap_text", "text": "Cửa hàng"}], "purchase": lazy})
            real_prog, hit_ = rr.client.progress, []

            def prog(jid_, stage, *a, **k):
                if stage == "purchasing" and not hit_:
                    hit_.append(1)
                    with shop.lock:                      # web đóng job ngay trước lời báo → chính web giả trả 409 `conflict`
                        shop._job_of(int(hc)).update(status="failed", stage="failed")
                return real_prog(jid_, stage, *a, **k)
            rr.client.progress = prog
            hc = shop.create_order("T-048h-conflict", "a@test.vn", "PassA#1", one, pool=pool)
            rr.start()
            ok(wait_until(lambda: hit_ and not rr.running(), 20) and "kết thúc đơn" in (rr.runner.hold_reason(rr.name) or "") and gg.purchases == [] and not any("muangay" in t for t in gg.tapped)
               and not calls(hc, what="hold") and not calls(hc, what="result"), "«purchasing» gặp 409 conflict → KHÔNG bấm nút mua, không treo, không báo kết quả; chưa đăng xuất được thì máy dừng giữ",
               (gg.purchases, [(c["what"], c["error"]) for c in calls(hc)]))
            ok([c["error"] for c in calls(hc, what="progress")][-1:] == ["conflict"], "(web giả trả đúng 409 conflict)", calls(hc, what="progress"))
            rr.stop()
            gg, rr, hh = fresh_rig("game")
            shop.admin_hold_cancel(hh)
            ok(wait_until(lambda: gg.user is None and rr.status().get("status") == "Chờ đơn", 15) and rr.running(), "lỗi do GAME báo → quản trị kết thúc xong máy nhận đơn mới bình thường", rr.status())
            rr.stop()
        finally:
            jobflow.JobFlow._buy_one = real_buy
        r.start()
        # W5: lối vào «Mở lại game» — mặc định TẮT; bật thì mở app KHÔNG fresh tới màn tiêu đề rồi chạy chặng vào gói từ đầu
        d = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
        mk = lambda st, **o: jobflow.JobFlow(r.nav, None, {"id": "J", "run": 1, "items": []}, {"rules": []}, st, opts=o)
        on = mk(d, hold_relaunch=True)
        pts, labels = on._hold_list(("nav", 0))
        rs_ = on._reopen_steps()
        ok(mk(d)._reopen_steps() == [] and mk(d)._hold_list(("nav", 0))[0][0] == ("nav", 0) and pts[0] == ("reopen", 0) and labels[0] == jobflow.HOLD_REOPEN
           and rs_[0] == {"type": "launch", "app": "efootball"} and rs_[-1]["type"] == "wait_text" and all(x["type"] in ("launch", "tap_if", "wait_text") for x in rs_),
           "«Mở lại game»: tắt theo mặc định; bật → đứng đầu danh sách, mở app thường (không `fresh`), chờ màn tiêu đề", rs_)
        ok(mk(dict(d, login=[x for x in d["login"] if x["type"] != "launch"]), hold_relaunch=True)._reopen_steps() == [], "kịch bản không có tên app → không có lối này")
        import store
        ok(store.api_defaults({"hold_relaunch": True})["hold_relaunch"] is True and "hold_relaunch" not in store.api_defaults({"hold_relaunch": "x"}) and "hold_relaunch" not in store.api_defaults({}),
           "cờ `hold_relaunch` của kịch bản: chỉ true / false, thiếu = tắt")
        ran, real_run = [], stepexec.run_steps
        on.session, on.reached_nav, on.features, on._hold_wait = "in", True, frozenset(["login_hold"]), None
        on._hold_rejoin = lambda held: ("reopen", 0)
        on._sheet_gate = lambda start: ""
        on._nav_stage = lambda v, start=0: ran.append(("nav", start))
        on._buy_stage = lambda v: ran.append("buy") or jobflow.Outcome("done")
        stepexec.run_steps = lambda nav, steps, *a, **k: (ran.append([x["type"] for x in steps]), (True, "", None, True))[1]
        try:
            on._after_login({}, held={"at": ["nav", 0]})
        finally:
            stepexec.run_steps = real_run
        ok(ran == [[x["type"] for x in rs_], ("nav", 0), "buy"], "tiếp tục từ «Mở lại game» → mở app → chặng vào gói từ bước 1 → mua", ran)
        # bấm Dừng khi đơn còn treo → vẫn thao tác tay được, AI vẫn bị chặn
        g.behavior["shop_locked"] = True
        hs = shop.create_order("T-048k1", "a@test.vn", "PassA#1", one, pool=pool)
        ok(holding(hs) and waiting(r), "(đơn kẹt → treo)")
        r.stop()
        res = api.machine_manual(r.name, tap)
        ok(not r.running() and res["ok"] and bool(ai.acquire(r.name)) and api.run_step(r.name, tap)["ok"] is False and (r.journal.get(r.name) or {}).get("phase") == "holding",
           "máy đã dừng mà đơn còn treo → app thao tác tay được; AI / thử bước vẫn bị chặn", res)
        # ON HOLD vì đã chạm tiền → mọi nguồn bị chặn
        gb = FakeGame(accounts(), freeze_on_buy=True)
        rb = hrig(gb)
        hb = shop.create_order("T-048k2", "a@test.vn", "PassA#1", one, pool=pool)
        rb.start()
        jb = shop.wait_job(hb, ("done", "failed", "review"), 40)
        ok(jb["status"] == "review" and wait_until(lambda: not rb.running(), 10) and rb.runner.hold_reason(rb.name), "(đơn chạm tiền → đối soát, máy ON HOLD)", jb["status"])
        api, ai = attach(rb)
        nb = gb.clicks
        ok(api.machine_manual(rb.name, tap)["ok"] is False and api.run_step(rb.name, tap)["ok"] is False and bool(ai.acquire(rb.name)) and not ai_sees(rb.name) and gb.clicks == nb
           and gui.CLAIMS.names() == [], "máy ON HOLD đối soát (đã chạm tiền): app lẫn AI / dòng lệnh đều bị chặn (AI cả xem màn hình)")
    finally:
        gui.RUNNER, gui.CLAIMS, gui.MGR, gui.WEBDEV = real


class RecLock:
    """Khoá thật + ghi lại CẶP «đang giữ A thì xin B» (theo tên) của mọi luồng — hai chiều cùng có mặt = có thể kẹt cứng, dù lần chạy này không kẹt."""
    edges, held = set(), threading.local()

    def __init__(self, name, inner):
        self.name, self.inner = name, inner

    def acquire(self, *a, **k):
        st = self.held.__dict__.setdefault("st", [])
        for h in st:
            if h != self.name:
                self.edges.add((h, self.name))
        got = self.inner.acquire(*a, **k)
        if got:
            st.append(self.name)
        return got

    def release(self):
        st = self.held.__dict__.setdefault("st", [])
        if self.name in st:
            del st[len(st) - 1 - st[::-1].index(self.name)]
        self.inner.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()


def lock_order_tests(shop, hrig, one, pool, holding, waiting, calls, first):
    """Khoá: người vận hành bấm «Tiếp tục» ở app đúng lúc máy nhận lệnh từ xa và đang ghi sổ → không được chờ nhau mãi (đã kẹt ở bản e95629d: put() giữ
    `_lock` xin `book`, _hold_go giữ `book` xin `_lock`, kéo theo khoá chung của bộ chạy → status() / nút Dừng kẹt)."""
    import control, runner as runner_mod, types, usbheal

    def spawn(fn):
        t = threading.Thread(target=fn, daemon=True)
        t.start()
        return t
    ends = ("done", "failed", "review")
    # (1) ép đúng thứ tự xen kẽ đó
    g = FakeGame(accounts(), shop_locked=True)
    r = hrig(g)
    r.start()
    h = shop.create_order("T-048L1", "a@test.vn", "PassA#1", one, pool=pool)
    ok(holding(h) and waiting(r), "(đơn kẹt → treo)")
    g.behavior["shop_locked"] = False
    req = r.runner.workers[r.name]["hold_req"]
    in_put, saving, ui = threading.Event(), threading.Event(), []
    real_snap, real_set = req.snap, r.journal.set

    def snap():
        if ui and threading.current_thread() is ui[0]:
            in_put.set()                                     # luồng app: đang ở giữa put()
            saving.wait(8)
        return real_snap()

    def slow_set(name, **kw):
        if (kw.get("hold") or {}).get("state") == "running":
            saving.set()                                     # luồng máy: đã quyết định chạy tiếp, đang ghi sổ
            time.sleep(0.4)
        return real_set(name, **kw)
    req.snap, r.journal.set = snap, slow_set
    # luồng máy phải QUA chỗ lấy lời «tiếp tục» ở đầu vòng chờ rồi mới cho app bấm: app bấm trong lúc máy chờ web trả lời hold/ack
    gate, real_ack = threading.Event(), r.client.hold_ack

    def slow_ack(*a, **k):
        out = real_ack(*a, **k)
        gate.set()
        in_put.wait(5)
        return out
    r.client.hold_ack = slow_ack
    ui.append(None)
    ui[0] = threading.Thread(target=lambda: (gate.wait(10), r.runner.hold_resume(r.name, first)), daemon=True)
    ui[0].start()
    ok(shop.admin_hold_resume(h, first) is None and in_put.wait(10), "(máy đang nhận lệnh từ xa, đúng lúc đó app gửi lời «Tiếp tục»)")
    ok(saving.wait(8), "(máy quyết định chạy tiếp, đang ghi sổ)")
    st_ = []
    t_st = spawn(lambda: st_.append(r.runner.status()))
    ui[0].join(6)
    t_st.join(6)
    stuck = ui[0].is_alive() or t_st.is_alive()
    ok(not stuck and st_, "«Tiếp tục» ở app × máy đang nhận lệnh từ xa: không kẹt khoá; trạng thái / nút Dừng vẫn trả lời", (ui[0].is_alive(), t_st.is_alive()))
    if stuck:                                                # (bản lỗi: thay khoá để bài thử kết thúc được)
        r.runner.lock, req._lock = threading.Lock(), threading.Lock()
        return
    ok(shop.wait_job(h, ends, 30)["status"] == "done" and g.purchases == [("a@test.vn", "coin_1050")], "…đơn chạy xong, một lần mua", g.purchases)
    req.snap, r.journal.set, r.client.hold_ack = real_snap, real_set, real_ack
    r.stop()

    # (2) nhiều luồng cùng lúc ~4 giây + ghi lại thứ tự lấy khoá
    RecLock.edges = set()
    real_init = runner_mod.HoldRequests.__init__

    def init(self):
        real_init(self)
        self._lock, self.book = RecLock("lá:_lock", self._lock), RecLock("book", self.book)
        self._door = threading.Condition(RecLock("lá:_door", threading.Lock()))
    runner_mod.HoldRequests.__init__ = init
    real_usb = usbheal.windows, usbheal.heal
    threads = []
    try:
        g = FakeGame(accounts(), shop_locked=True)
        r = hrig(g)
        claims = control.Claims(running=r.runner.is_running)
        r.runner.lock, r.journal.lock, claims.lock = RecLock("runner", threading.Lock()), RecLock("lá:journal", threading.Lock()), RecLock("claims", threading.RLock())
        r.runner.usb_busy = lambda: bool(claims.names())
        usbheal.windows, usbheal.heal = (lambda: True), (lambda udid, log, busy=None, **k: (busy(), ("skipped", ""))[1])
        r.start()
        h = shop.create_order("T-048L2", "a@test.vn", "PassA#1", one, pool=pool)
        ok(holding(h) and waiting(r), "(đơn kẹt → treo)")
        end, turns, errs = time.time() + 4.0, Counter(), []
        nav_ = types.SimpleNamespace(e=types.SimpleNamespace(udid="U-KHAC"))
        r.runner.parked.add("zz")
        idle = runner_mod.Runner(lambda n: None, journal=None)          # (bộ chạy không có máy nào bận: _usb_heal đi tới chỗ hỏi `usb_busy`)
        idle.lock, idle.usb_busy = RecLock("runner", threading.Lock()), r.runner.usb_busy

        def manual():
            done, _ = r.runner.manual_begin(r.name)
            if done:
                done()
        jobs = {"tiếp tục ở app": lambda: r.runner.hold_resume(r.name, first, not_bought=True), "lệnh từ xa": lambda: shop.admin_hold_resume(h, first),
                "status": r.runner.status, "tạm dừng": lambda: (r.runner.pause_machine(r.name), r.runner.resume_machine(r.name)), "thao tác tay": manual,
                "usbheal": lambda: idle._usb_heal("khac", nav_, lambda *a: None, {}), "chạy máy khác": lambda: claims.start(["zz"], lambda: r.runner.start_machine("zz", r.group, r.script)),
                "đã kiểm tra": lambda: r.runner.ack_hold(r.name)}

        def loop(name, fn):
            while time.time() < end:
                try:
                    fn()
                except Exception as e:
                    errs.append((name, repr(e)))
                turns[name] += 1
                time.sleep(0.01)
        threads = [spawn(lambda n=n, f=f: loop(n, f)) for n, f in jobs.items()]
        for t in threads:
            t.join(max(0.1, end + 8 - time.time()))
        alive = [n for n, t in zip(jobs, threads) if t.is_alive()]
        ok(not alive and not errs and all(turns[n] > 3 for n in jobs), "8 luồng (tiếp tục ở app × lệnh từ xa × status × tạm dừng × thao tác tay × usbheal × chạy máy khác) ~4 giây: không luồng nào kẹt",
           (alive, errs[:2], dict(turns)))
        if alive:
            r.runner.lock = threading.Lock()
            return
        E = set(RecLock.edges)
        both = sorted((a, b) for a, b in E if (b, a) in E)
        ok(idle.usb_healing is False, "usbheal hỏi «bận không» ngoài khoá chung, không để sót dấu «đang gỡ»")
        ok(not both and ("claims", "runner") in E and ("book", "lá:journal") in E, "thứ tự khoá: không cặp khoá nào bị lấy theo hai chiều", (both, sorted(E)))
        ok(not [e for e in E if e[0].startswith("lá:")] and not {("runner", "book"), ("book", "runner")} & E, "thứ tự khoá: đang giữ khoá lá không xin khoá khác; `book` và khoá chung không giữ cùng lúc", sorted(E))
        ok(g.purchases == [], "(cửa hàng vẫn khoá: chưa mua gì trong lúc đó)")
        shop.admin_hold_cancel(h)
        r.stop(force=True)
    finally:
        runner_mod.HoldRequests.__init__ = real_init
        usbheal.windows, usbheal.heal = real_usb


def login_hold_tests(shop, rig):
    """48. «KẸT SAU ĐĂNG NHẬP — TREO CHỜ QUẢN TRỊ» (web nạp có «login_hold» — FARM-TOOL.md §4.3, chủ dự án chốt 2026-12-22): đã đăng nhập tài
    khoản khách, chưa chạm tiền mà lỗi → treo (không huỷ), chờ quản trị / người vận hành «tiếp tục từ bước…». `rig(game, **kw)` như run_all."""
    print("\n== 48. Kẹt sau đăng nhập → TREO đơn chờ quản trị (web «login_hold»): tiếp tục từ bước…, quản trị kết thúc, khởi động lại, kịch bản đổi ==")
    HOLD = tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)
    shop.features = HOLD
    real_poll = jobflow.JobFlow.HOLD_POLL
    jobflow.JobFlow.HOLD_POLL = 0.15
    # pool riêng của phần này (máy của các phần khác không nhận nhầm đơn); gói «ghost» không có trên màn hình
    POOL = "game-hold"
    if POOL not in shop.games:
        shop.add_game(POOL, "Game treo", RULES, OTP_CFG, packages=[COIN, {"code": "ghost", "name": "Gói không có trên màn", "ocr_text": "Kim cương vô cực",
                                                                         "limit_type": "multi"}])
    # chặng vào gói: bấm «Cửa hàng» rồi chờ chữ của danh sách gói — behavior shop_locked: bấm không vào (cửa hàng «bảo trì») → bước 2 hỏng
    NAV = [{"type": "tap_text", "text": "Cửa hàng"}, {"type": "wait_text", "text": "eFootball Coins", "timeout": 1}]
    L1, L2, LBUY = "Vào gói 1. Tap chữ «Cửa hàng»", "Vào gói 2. Chờ chữ «eFootball Coins»", "Mua 1. Tap chữ «{{package.ocr_text}}»"
    one = [{"code": "coin_1050", "qty": 1}]
    ends = ("done", "failed", "review")
    SECRETS = ("@test.vn", "@example.com", "PassA#1", "User ID", "654321")

    def hrig(game, **kw):
        kw.setdefault("local_steps", {"nav": NAV})
        kw.setdefault("pool", POOL)
        r = rig(game, **kw)
        r.runner.MAX_FAULTS = 1                  # treo / đơn treo quản trị đã xử lý mà bị tính là «lỗi máy» thì máy dừng ngay
        return r

    def jid(h):
        return int(shop.job_id(h))

    def holding(h, t=20):
        return wait_until(lambda: shop.job_row(h).get("hold_since") is not None, t)

    def holds(h):
        return [c for c in list(shop.hold_calls) if c["job"] == jid(h)]

    def calls(h, **m):
        j = shop.job_id(h)
        return [c for c in list(shop.job_calls) if c["job"] == j and all(c.get(k) == v for k, v in m.items())]

    def waiting(r, t=10):
        return wait_until(lambda: r.running() and ((r.status().get("login_hold") or {}).get("can_resume") is True), t)

    try:
        # (a) cửa hàng không mở được SAU khi đăng nhập → TREO: bước lỗi + danh sách bước (nhãn của kịch bản), ảnh lỗi, không kết quả
        g = FakeGame(accounts(), shop_locked=True)
        r = hrig(g)
        ha = shop.create_order("T-048a", "a@test.vn", "PassA#1", one, pool=POOL)
        r.start()
        ok(holding(ha), "đăng nhập xong, cửa hàng không mở (bước «Chờ chữ» hỏng) → web TREO job thay vì báo thất bại", shop.job_row(ha))
        hc = holds(ha)
        ok(hc and hc[-1]["step"] == L2 and hc[-1]["steps"] == [L1, L2, LBUY],
           "lời treo: bước lỗi + các bước tiếp tục được theo thứ tự = NHÃN BƯỚC của kịch bản (chặng vào gói + lối vào chặng mua)", hc[-1:] if hc else hc)
        flat = json.dumps(list(shop.hold_calls), ensure_ascii=False)
        ok(not [s for s in SECRETS if s in flat] and all(len(x) <= 120 for c in hc for x in c["steps"]),
           "nhãn bước / lời treo KHÔNG chứa chữ đọc từ màn hình, email / mật khẩu / OTP của khách (≤ 120 ký tự)", flat[:300])
        ok(waiting(r) and jobflow.HOLD_WAITING in (r.status().get("status") or ""),
           "máy hiện «Kẹt sau đăng nhập — chờ quản trị» (trạng thái app / farm status) + ô «Tiếp tục từ bước…» (login_hold.can_resume)", r.status())
        lh = r.status().get("login_hold") or {}
        ok(lh.get("step") == L2 and lh.get("steps") == [L1, L2, LBUY] and lh.get("ref") == "T-048a", "app thấy đơn treo: mã đơn, bước lỗi, danh sách bước", lh)
        ok(not calls(ha, what="result") and g.purchases == [] and g.user == "a@test.vn" and shop.job(ha)["status"] == "running",
           "không báo kết quả, không mua gì, KHÔNG đăng xuất (game vẫn ở tài khoản khách), job vẫn đang giao cho máy", (g.user, shop.job(ha)["status"]))
        # (ảnh gửi NGAY SAU khi web nhận treo — máy đã báo «chờ quản trị» trước đó một nhịp)
        ok(wait_until(lambda: [i["kind"] for i in shop.job(ha)["images"]] == ["error"], 10), "ảnh lỗi (kind error) vẫn gửi để quản trị xem", shop.job(ha)["images"])
        t_hold = time.time()
        hb = shop.create_order("T-048a2", "a@test.vn", "PassA#1", one, pool=POOL)          # đơn khác tới trong lúc máy treo
        time.sleep(1.2)
        dev = shop.device(r.name) or {}
        ok(shop.job(hb)["status"] == "queued" and dev.get("state") == "busy" and str(dev.get("job_id")) == str(jid(ha)),
           "đang treo: máy KHÔNG nhận đơn khác, vẫn báo bận với job treo (nhịp tim)", (shop.job(hb)["status"], dev))
        ok(not [c for c in calls(ha) if c["t"] > t_hold and c["what"] in ("progress", "otp/request", "pause", "result")]
           and calls(ha, what="job"), "đang treo: chỉ HỎI job (GET jobs/{id}) — không tiến độ / xin mã / tạm dừng / kết quả", [c["what"] for c in calls(ha)][-6:])
        # mất mạng một lúc → vẫn treo, thử lại
        shop.job_down = True
        ok(wait_until(lambda: "mất kết nối" in (r.status().get("status") or ""), 5), "mất kết nối web nạp lúc treo → vẫn treo, báo rõ, thử lại", r.status().get("status"))
        shop.job_down = False
        ok(waiting(r) and r.running() and shop.job_row(ha).get("hold_since"), "có mạng lại → vẫn treo chờ lệnh (không làm gì với máy)")

        # (b) lệnh tiếp tục mà web từ chối mã (sai / hết hạn) → KHÔNG chạy, vẫn treo; mã bị từ chối không gửi lại
        taps0 = g.shop_taps
        shop.ack_refuse = (409, "bad_token")
        ok(shop.admin_hold_resume(ha, L1) is None, "(quản trị ra lệnh «tiếp tục từ bước 1»)")
        ok(wait_until(lambda: [a for a in shop.ack_calls if a["job"] == jid(ha)], 5), "máy thấy hold.command → gửi hold/ack {run, token}")
        time.sleep(0.8)
        ok(len([a for a in shop.ack_calls if a["job"] == jid(ha)]) == 1 and g.shop_taps == taps0 and shop.job_row(ha).get("hold_since"),
           "mã SAI (409 bad_token) → không chạy bước nào, vẫn treo, không gửi lại mã đó", (shop.ack_calls[-2:], g.shop_taps))
        shop.expire_hold_command(ha)                                 # lệnh cũ hết hạn (web không còn đưa lệnh đó)
        shop.ack_refuse = (410, "command_expired")
        ok(shop.admin_hold_resume(ha, L1) is None, "(quản trị ra lệnh lần nữa)")
        ok(wait_until(lambda: len([a for a in shop.ack_calls if a["job"] == jid(ha)]) == 2, 5), "lệnh mới → máy xác nhận")
        time.sleep(0.8)
        ok(g.shop_taps == taps0 and shop.job_row(ha).get("hold_since") and waiting(r),
           "lệnh HẾT HẠN (410 command_expired) → không chạy, vẫn treo chờ lệnh mới", g.shop_taps)
        shop.ack_refuse = None
        shop.expire_hold_command(ha)

        # (c) quản trị «tiếp tục từ bước 1» (sau khi xử lý tay trên máy) → máy chạy tiếp từ đó: KHÔNG đăng nhập lại, mua, ảnh đếm tiếp
        g.behavior["shop_locked"] = False
        ok(shop.admin_hold_resume(ha, L1) is None, "(quản trị gỡ được cửa hàng, ra lệnh «tiếp tục từ bước 1»)")
        job = shop.wait_job(ha, ends, 30)
        imgs = shop.job(ha)["images"]
        ok(job["status"] == "done" and g.purchases == [("a@test.vn", "coin_1050")] and g.keylog.count("a@test.vn") == 1,
           "xác nhận lệnh → chạy tiếp từ bước «Tap Cửa hàng» → mua → HOÀN TẤT; tài khoản khách chỉ gõ MỘT lần (không đăng nhập lại)",
           (job["status"], job["message"], g.purchases))
        ok([i["kind"] for i in imgs] == ["error", "bill"] and [i["seq"] for i in imgs] == [1, 2],
           "ảnh đã gửi giữ nguyên: ảnh lỗi (số 1) + hoá đơn (số 2) — không ghi đè", imgs)
        ok([c["code"] for c in calls(ha, what="hold/ack")][-1:] == [200] and shop.job_row(ha).get("hold_since") is None, "web nhận xác nhận (200), job hết treo")
        jb = shop.wait_job(hb, ends, 90)
        # (web nhận kết quả TRƯỚC, bộ chạy ghi sổ + cộng số đếm sau đó một nhịp → chờ tới khi đã cộng đủ, không chụp ngay)
        wait_until(lambda: sum(r.status()["counts"].values()) >= 2 or not r.running(), 60)
        ok(jb["status"] == "done" and r.running() and r.status()["counts"] == {"done": 2, "failed": 0, "review": 0} and not r.status().get("login_hold"),
           "đơn xong → đăng xuất → nhận đơn khác đang chờ như thường; treo không tính là lỗi máy", (jb["status"], r.status()))

        # (d) người vận hành bấm «Tiếp tục từ bước…» trên app: bước lại hỏng → TREO LẠI (không hỏng đơn); quản trị «đã nạp tay» → đăng xuất,
        #     nhận đơn mới
        g.behavior["shop_locked"] = True
        r.runner.workers[r.name]["hold_req"].put(L1)          # lời «tiếp tục» CŨ còn kẹt từ trước (bấm đúng lúc đơn trước kết thúc)
        hd = shop.create_order("T-048d", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hd) and waiting(r), "đơn mới lại kẹt sau đăng nhập → treo")
        time.sleep(0.6)
        ok(not [c for c in shop.resume_calls if c["job"] == jid(hd)] and shop.job_row(hd).get("hold_since") and waiting(r),
           "lời «tiếp tục» bấm TRƯỚC lần treo này bị bỏ — máy vẫn chờ lệnh (không tự chạy tiếp)", shop.resume_calls[-1:])
        ok(r.runner.hold_resume(r.name, "Bước lạ")[0] is False, "app: bước không có trong danh sách → từ chối ngay")
        ok(r.runner.hold_resume(r.name, L2)[0] is True, "app: «Tiếp tục từ bước 2» (cửa hàng vẫn chưa mở)")
        ok(wait_until(lambda: [c for c in shop.resume_calls if c["job"] == jid(hd)] and len(holds(hd)) >= 2 and shop.job_row(hd).get("hold_since"), 15),
           "máy báo web (hold/resume) TRƯỚC khi chạy; bước lại hỏng → TREO LẠI (lời treo mới), không báo thất bại",
           ([c for c in shop.resume_calls if c["job"] == jid(hd)], holds(hd)))
        ok([c["step"] for c in shop.resume_calls if c["job"] == jid(hd)] == [L2] and not calls(hd, what="result") and g.purchases == [("a@test.vn", "coin_1050")] * 2,
           "đúng bước người vận hành chọn; không kết quả, không mua thêm", shop.resume_calls[-1:])
        ok(waiting(r), "treo lại → chờ lệnh tiếp")
        ok(shop.admin_hold_done(hd) is None, "(quản trị «đã nạp tay → hoàn tất» trên web)")
        ok(wait_until(lambda: g.user is None and r.status().get("status") == "Chờ đơn" and r.running(), 15),
           "job `done` do quản trị chốt → máy chạy bước kết thúc (ĐĂNG XUẤT tài khoản khách) rồi về «Chờ đơn»", (g.user, r.status()))
        ok(not calls(hd, what="result") and shop.job(hd)["status"] == "done", "không gửi kết quả cho job quản trị đã chốt", [c["what"] for c in calls(hd)][-4:])

        # (e) quản trị «huỷ + hoàn tiền» → đăng xuất rồi nhận đơn mới; người vận hành bấm tiếp tục trên app → chạy xong
        he = shop.create_order("T-048e", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(he) and waiting(r), "(đơn kẹt → treo)")
        ok(shop.admin_hold_cancel(he) is None and shop.refunded(he) == 1, "(quản trị «huỷ + hoàn tiền»)")
        ok(wait_until(lambda: g.user is None and r.status().get("status") == "Chờ đơn", 15) and not calls(he, what="result"),
           "job `failed` (huỷ + hoàn) → đăng xuất, không gửi kết quả, máy chờ đơn mới", (g.user, r.status()))
        hf = shop.create_order("T-048f", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hf) and waiting(r), "(đơn kẹt → treo)")
        g.behavior["shop_locked"] = False
        ok(r.runner.hold_resume(r.name, L1)[0] is True, "app: người vận hành «Tiếp tục từ bước 1» sau khi gỡ màn hình")
        jf = shop.wait_job(hf, ends, 30)
        ok(jf["status"] == "done" and [c["code"] for c in calls(hf, what="hold/resume")] == [200] and g.keylog.count("a@test.vn") == 5,
           "web ghi nhận (hold/resume 200) → chạy tiếp → HOÀN TẤT (không đăng nhập lại cho đơn này)", (jf["status"], jf["message"], g.keylog.count("a@test.vn")))

        # (f) KHỞI ĐỘNG LẠI app giữa lúc treo: dừng êm vẫn giữ treo; mở lại → nhận lại job treo, TIẾP TỤC TREO (không đăng nhập lại, không
        #     đăng xuất, không tự chạy), rồi lệnh của quản trị → chạy xong
        g.behavior["shop_locked"] = True
        hg = shop.create_order("T-048g", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hg) and waiting(r), "(đơn kẹt → treo)")
        r.stop()
        ok(not r.running() and g.user == "a@test.vn" and shop.job_row(hg).get("hold_since") and (r.journal.get(r.name) or {}).get("phase") == "holding",
           "bấm Dừng lúc treo → máy dừng, KHÔNG đăng xuất, job vẫn treo trên web, sổ đơn ghi «holding»", (g.user, r.journal.get(r.name)))
        hr = r.runner.hold_reason(r.name) or ""
        ok("TREO" in hr and r.runner.ack_hold(r.name) is False and r.runner.conflict(r.name) == r.name,
           "máy GIỮ (AI / dòng lệnh không điều khiển được); «Đã kiểm tra xong» không gỡ được", hr)
        ok(r.runner.start_machine(r.name, r.group, {"id": "k-1", "name": "Một lần", "mode": "once", "steps": [{"type": "home"}]}) is False,
           "kịch bản khác không chạy đè lên máy đang treo")
        keys0, launch0, taps0 = g.keylog.count("a@test.vn"), g.launches, g.shop_taps
        r2 = hrig(g, name=r.name, journal_dir=r.jdir)                 # app mở lại: bộ chạy mới, cùng sổ đơn
        ok(r2.runner.hold_reason(r2.name) and r2.runner.conflict(r2.name) == r2.name,
           "app vừa mở lại (chưa chạy gì): sổ đơn ghi treo → máy vẫn bị giữ", r2.runner.hold_reason(r2.name))
        s2 = r2.runner.status().get(r2.name) or {}
        ok(s2.get("hold") and s2.get("running") is False and (s2.get("group_id"), s2.get("script_id")) == (r.group["id"], r.script["id"])
           and (s2.get("login_hold") or {}).get("ref") == "T-048g" and (s2.get("login_hold") or {}).get("can_resume") is False,
           "trạng thái chạy (app vừa mở lại) có máy treo + nhóm / kịch bản nhận đơn đã giữ nó → app cho «Chạy lại» đúng kịch bản đó", s2)
        r2.start()
        ok(waiting(r2, 15) and (r2.status().get("login_hold") or {}).get("ref") == "T-048g",
           "Chạy lại → nhận LẠI job treo (claim resumed) → vòng chờ lệnh", r2.status())
        time.sleep(0.6)
        ok(g.keylog.count("a@test.vn") == keys0 and g.launches == launch0 and g.shop_taps == taps0 and g.user == "a@test.vn"
           and shop.job_row(hg).get("hold_since"),
           "sau khởi động lại: không đăng nhập lại, không mở lại game, không đăng xuất, không tự chạy bước nào — vẫn treo", (g.keylog.count("a@test.vn"), g.launches))
        ok("hold" in (shop.last_caps or []), "lời xin việc báo năng lực «hold»", shop.last_caps)
        g.behavior["shop_locked"] = False
        ok(shop.admin_hold_resume(hg, L1) is None, "(quản trị ra lệnh tiếp tục)")
        jg = shop.wait_job(hg, ends, 30)
        imgs = shop.job(hg)["images"]
        ok(jg["status"] == "done" and [i["seq"] for i in imgs] == [1, 2] and [i["kind"] for i in imgs] == ["error", "bill"],
           "→ HOÀN TẤT; ảnh đếm tiếp sau khởi động lại (không ghi đè ảnh lỗi số 1)", (jg["status"], jg["message"], imgs))

        # (g) kịch bản bị SỬA trong lúc treo (thêm một bước) → lệnh cho bước cũ: KHÔNG chạy, treo lại với danh sách mới + lời báo rõ
        g.behavior["shop_locked"] = True
        hh = shop.create_order("T-048h", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hh) and waiting(r2), "(đơn kẹt → treo)")
        r2.stop()
        NAV2 = NAV + [{"type": "wait_text", "text": "1,050", "timeout": 1}]
        L3 = "Vào gói 3. Chờ chữ «1,050»"
        r3 = hrig(g, name=r.name, journal_dir=r.jdir, local_steps={"nav": NAV2})
        r3.start()
        ok(waiting(r3, 15) and "kịch bản đã đổi" in (r3.status().get("status") or ""), "nhận lại job treo; app báo kịch bản đã đổi kể từ lúc treo", r3.status().get("status"))
        g.behavior["shop_locked"] = False
        taps0 = g.shop_taps
        ok(shop.admin_hold_resume(hh, L1) is None, "(quản trị ra lệnh theo danh sách CŨ)")
        ok(wait_until(lambda: len(holds(hh)) >= 2 and shop.job_row(hh).get("hold_since"), 15),
           "lệnh theo danh sách cũ → máy xác nhận rồi TREO LẠI ngay", holds(hh))
        last = holds(hh)[-1]
        ok(last["steps"] == [L1, L2, L3, LBUY] and "Kịch bản đã đổi" in last["message"] and g.shop_taps == taps0 and g.purchases.count(("a@test.vn", "coin_1050")) == 4,
           "treo lại với danh sách bước MỚI + lời báo «kịch bản đã đổi»; không chạy bước nào", last)
        ok(waiting(r3), "chờ lệnh theo danh sách mới")
        ok(shop.admin_hold_resume(hh, L1) is None, "(quản trị ra lệnh theo danh sách mới)")
        jh = shop.wait_job(hh, ends, 30)
        ok(jh["status"] == "done", "lệnh theo danh sách mới → chạy tiếp → HOÀN TẤT", (jh["status"], jh["message"]))

        # (j) mất phản hồi lời treo / lời xác nhận → gửi lại ĐÚNG lời đó (web trả «replayed») — không treo đôi, không chạy đôi
        g.behavior["shop_locked"] = True
        shop.hold_lost = 1
        hl = shop.create_order("T-048l", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hl) and waiting(r3), "(đơn kẹt → treo)")
        ok([c["code"] for c in calls(hl, what="hold")] == [503, 200] and len(holds(hl)) == 2,
           "mất phản hồi lời treo (web đã nhận) → gửi lại đúng lời đó → web trả «replayed» → treo, chờ lệnh", [(c["code"], c["error"]) for c in calls(hl, what="hold")])
        g.behavior["shop_locked"] = False
        shop.ack_lost = 1
        ok(shop.admin_hold_resume(hl, L1) is None, "(quản trị ra lệnh tiếp tục)")
        jl = shop.wait_job(hl, ends, 30)
        ok(jl["status"] == "done" and [c["code"] for c in calls(hl, what="hold/ack")] == [503, 200] and g.purchases.count(("a@test.vn", "coin_1050")) == 6,
           "mất phản hồi lời xác nhận → xác nhận lại đúng mã (replayed) → chạy tiếp MỘT lần → hoàn tất", [(c["code"], c["error"]) for c in calls(hl, what="hold/ack")])
        shop.hold_lost = shop.ack_lost = 0

        # (k) quản trị kết thúc đơn treo trong lúc app TẮT → mở lại: hỏi web TRƯỚC, ĐĂNG XUẤT rồi mới xin việc (không nhận đơn mới khi game còn ở
        #     tài khoản của khách cũ)
        g.behavior["shop_locked"] = True
        hk = shop.create_order("T-048k", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hk) and waiting(r3), "(đơn kẹt → treo)")
        r3.stop()
        ok(shop.admin_hold_cancel(hk) is None and g.user == "a@test.vn", "(app tắt; quản trị «huỷ + hoàn» đơn treo)")
        g.behavior["shop_locked"] = False
        hq = shop.create_order("T-048q", "a@test.vn", "PassA#1", one, pool=POOL)       # đơn mới đang chờ máy
        r4 = hrig(g, name=r.name, journal_dir=r.jdir, local_steps={"nav": NAV2})
        users_at_claim, real_claim = [], r4.client.claim
        r4.client.claim = lambda *a, **k: (users_at_claim.append(g.user), real_claim(*a, **k))[1]
        r4.start()
        jq = shop.wait_job(hq, ends, 30)
        ok(jq["status"] == "done" and users_at_claim and users_at_claim[0] is None and not calls(hk, what="result"),
           "mở lại app: job treo đã kết thúc → chạy bước kết thúc (đăng xuất) TRƯỚC lần xin việc đầu tiên → đơn mới làm như thường",
           (jq["status"], users_at_claim[:2]))
        ok((r4.journal.get(r4.name) or {}).get("phase") != "holding" and not r4.runner.hold_reason(r4.name), "sổ đơn hết «holding», máy không còn bị giữ")
        r4.stop()
        manual_hold_tests(shop, hrig, one, POOL, holding, waiting, calls, L1)
        lock_order_tests(shop, hrig, one, POOL, holding, waiting, calls, L1)

        # (h) KHÔNG treo: chưa đăng nhập (sai mật khẩu → như cũ) · web không có «login_hold» · web từ chối treo · đã chạm tiền (vị từ JobFlow)
        gn = FakeGame(accounts(), shop_locked=True)
        rn = rig(gn, local_steps={"nav": NAV}, pool=POOL)
        rn.runner.MAX_FAULTS = 99
        rn.start()
        hw = shop.create_order("T-048w", "a@test.vn", "SaiMatKhau48", one, pool=POOL)
        jw = shop.wait_job(hw, ends + ("paused",), 30)
        ok(jw["status"] in ("paused", "failed") and not holds(hw), "lỗi TRƯỚC đăng nhập (sai mật khẩu) → như cũ, không treo", (jw["status"], holds(hw)))
        for feats, refuse, label in ((tuple(fake_shop.FEATURES), None, "web chưa có «login_hold»"), ((), None, "web bản cũ (không features)"),
                                     (HOLD, (409, "hold_unavailable"), "web từ chối treo (409 hold_unavailable)"),
                                     (HOLD, (409, "not_logged_in"), "web từ chối treo (409 not_logged_in)")):
            shop.features, shop.hold_refuse = feats, refuse
            hx = shop.create_order("T-048x-%s" % (refuse[1] if refuse else (feats and "f" or "o")), "a@test.vn", "PassA#1", one, pool=POOL)
            jx = shop.wait_job(hx, ends, 30)
            hcalls = [(c["code"], c["error"]) for c in calls(hx, what="hold")]
            ok(jx["status"] == "failed" and "Lỗi đường vào danh sách gói" in (jx["message"] or "") and shop.job_row(hx).get("hold_since") is None
               and hcalls == ([(refuse[0], refuse[1])] if refuse else []),
               "%s → lỗi sau đăng nhập báo như CŨ (thất bại, lỗi máy)%s" % (label, "" if refuse else "; không gọi API treo"),
               (jx["status"], jx["message"], hcalls))
        shop.features, shop.hold_refuse = HOLD, None
        real_touched = jobflow.JobFlow.money_touched
        jobflow.JobFlow.money_touched = lambda self: self.reached_nav       # (giả: vị từ «đã chạm tiền» bật ngay sau đăng nhập)
        try:
            hy = shop.create_order("T-048y", "a@test.vn", "PassA#1", one, pool=POOL)
            jy = shop.wait_job(hy, ends, 30)
        finally:
            jobflow.JobFlow.money_touched = real_touched
        ok(jy["status"] == "failed" and not holds(hy), "vị từ «đã chạm tiền» của JobFlow bật → KHÔNG treo (luật cũ) — treo chỉ dựa vào MỘT vị từ đó",
           (jy["status"], holds(hy)))
        gn.behavior["shop_locked"] = False
        hz = shop.create_order("T-048z", "a@test.vn", "PassA#1", [{"code": "ghost", "qty": 1}], pool=POOL)
        jz = shop.wait_job(hz, ends, 30)
        ok(jz["status"] == "failed" and not holds(hz), "kịch bản KHÔNG khai mốc tiền: lỗi ở chặng mua = đã báo «purchasing» → như cũ, không treo",
           (jz["status"], jz["message"], holds(hz)))

        rn.stop()

        # (i) kịch bản khai MỐC TIỀN (`money: true` ở «Mua ngay»): lỗi ở chặng mua TRƯỚC mốc (đã bấm ô gói) → treo ở lối vào chặng mua, web
        #     không bị đánh dấu đã chạm bước mua; tiếp tục từ «Mua 1» → mua đúng một lần
        lazy = [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "wait_text", "text": "Xác nhận mua", "timeout": 3},
                {"type": "tap_text", "text": "Mua ngay", "money": True}]
        gm = FakeGame(accounts(), card_stuck=0)
        rm = hrig(gm, local_steps={"nav": NAV, "purchase": lazy})
        rm.start()
        hm = shop.create_order("T-048m", "a@test.vn", "PassA#1", one, pool=POOL)
        ok(holding(hm) and waiting(rm) and shop.job_row(hm)["purchase_touched"] is False and not calls(hm, what="result") and gm.user == "a@test.vn",
           "bấm ô gói rồi game đứng (TRƯỚC mốc tiền) → TREO: không đối soát, không thất bại, web chưa bị đánh dấu đã chạm bước mua", shop.job_row(hm))
        ok(holds(hm) and holds(hm)[-1]["step"] == LBUY and holds(hm)[-1]["steps"] == [L1, L2, LBUY], "bước lỗi = lối vào chặng mua «Mua 1»", holds(hm)[-1:])
        gm.behavior.pop("card_stuck")
        gm.screen = "shop"                               # (quản trị đưa màn hình về danh sách gói)
        ok(rm.runner.hold_resume(rm.name, LBUY)[0] is True, "app: tiếp tục từ «Mua 1»")
        jm = shop.wait_job(hm, ends, 30)
        ok(jm["status"] == "done" and gm.purchases == [("a@test.vn", "coin_1050")] and shop.job_row(hm)["purchase_touched"] is True
           and gm.keylog.count("a@test.vn") == 1, "→ mua từ đầu chặng mua → HOÀN TẤT (đúng một lần mua, không đăng nhập lại)", (jm["status"], jm["message"], gm.purchases))
        # web nói job đã tới bước mua (409 purchase_touched) mà tool tưởng chưa → KHÔNG báo «thất bại»: đối soát, máy giữ
        gm.behavior["card_stuck"] = 0
        shop.hold_refuse = (409, "purchase_touched")
        hp = shop.create_order("T-048p", "a@test.vn", "PassA#1", one, pool=POOL)
        jp = shop.wait_job(hp, ends, 30)
        shop.hold_refuse = None
        ok(jp["status"] == "review" and [c["error"] for c in calls(hp, what="hold")] == ["purchase_touched"] and shop.job_row(hp).get("hold_since") is None,
           "web từ chối treo vì đã tới bước mua (409 purchase_touched) → ĐỐI SOÁT (không báo thất bại)", (jp["status"], calls(hp, what="hold")))
        ok(wait_until(lambda: not rm.running(), 10) and rm.runner.hold_reason(rm.name), "…máy dừng giữ chờ người kiểm tra (như mọi đơn đối soát)")
        # SAU mốc tiền: không bao giờ treo
        for ref, qty, beh, label in (("T-048r", 1, {"freeze_on_buy": True}, "lỗi SAU mốc tiền (bấm «Mua ngay» rồi game treo)"),
                                     ("T-048s", 2, {"card_stuck": 1}, "đơn 2 lượt: lượt 1 đã mua, lượt 2 hỏng trước mốc của nó")):
            gr = FakeGame(accounts(), **beh)
            rr = hrig(gr, local_steps={"nav": NAV, "purchase": lazy})
            hr2 = shop.create_order(ref, "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": qty}], pool=POOL)
            rr.start()
            jr = shop.wait_job(hr2, ends, 60)
            rr.stop()
            ok(jr["status"] == "review" and not calls(hr2, what="hold"), label + " → ĐỐI SOÁT, không gọi API treo", (jr["status"], jr["message"]))
        # web từ chối treo ở chặng mua (trước mốc) → như cũ: thất bại, máy chạy bước kết thúc (đăng xuất)
        gu = FakeGame(accounts(), card_stuck=0)
        ru = hrig(gu, local_steps={"nav": NAV, "purchase": lazy})
        ru.runner.MAX_FAULTS = 99
        shop.hold_refuse = (409, "hold_unavailable")
        hu = shop.create_order("T-048u", "a@test.vn", "PassA#1", one, pool=POOL)
        ru.start()
        ju = shop.wait_job(hu, ends, 60)
        shop.hold_refuse = None
        ru.stop()
        ok(ju["status"] == "failed" and shop.job_row(hu)["purchase_touched"] is False and "chưa thể trừ tiền" in (ju["message"] or ""),
           "web không nhận treo ở chặng mua trước mốc → «thất bại» thường như cũ (không đối soát)", (ju["status"], ju["message"]))
    finally:
        shop.features, shop.hold_refuse, shop.ack_refuse, shop.job_down = BASE_FEATURES, None, None, False
        jobflow.JobFlow.HOLD_POLL = real_poll


if __name__ == "__main__":
    sys.exit(main())
