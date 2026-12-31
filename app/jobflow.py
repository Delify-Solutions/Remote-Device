#!/usr/bin/env python3
"""
jobflow.py — xử lý MỘT đơn nạp (lấy từ web nạp) trên MỘT máy.

    đăng nhập → (game đòi OTP → xin khách nhập → nhập) → vào danh sách gói
      → mua từng gói (chụp bill sau mỗi lần mua được) → báo kết quả

NGUYÊN TẮC TIỀN (khớp với web nạp — đừng nới):
  * `failed`  CHỈ khi chắc chắn CHƯA mua gì (sai mật khẩu, hết lượt OTP, không thấy gói…).
  * Đã chạm vào luồng mua mà không xác nhận được kết quả → `review` (người đối soát), dừng ngay,
    không mua tiếp.
  * Mua được một phần → `review` kèm chi tiết từng gói.
  * Không bao giờ tự mua lại; lệnh bấm/gõ không được gửi lại khi không rõ đã chạy hay chưa.
  * Một lần mua chỉ được tính khi chữ «nạp thành công» XUẤT HIỆN MỚI sau khi bấm mua: trước mỗi lần
    mua màn hình phải sạch chữ đó (hộp thoại lần trước chưa đóng thì dừng, không đếm nhầm).
  * Kịch bản có trường hợp `shot: store` (hộp Apple «You're all set»): lần mua chỉ được tính khi ĐÃ THẤY hộp đó
    của CHÍNH lần mua; game báo thành công mà không thấy hộp → `review` (chủ dự án chốt 2026-12-23) — trừ đúng một
    trường hợp (chốt 2026-12-29): số coin A → B game ghi chứng minh chắc là của lần mua này (JobFlow._coin_instead).
  * Chỉ gõ tài khoản của khách khi THẤY màn hình chưa đăng nhập (luật `logged_out`) — không bao giờ
    nạp vào tài khoản của khách trước còn đăng nhập sót.
  * Mật khẩu / OTP không bao giờ xuất hiện trong nhật ký (chỉ ghi tên biến {{password}}).

«CHỜ KHÁCH» (web nạp báo `features` có «pause» — docs/FARM-TOOL.md §4.1 của web nạp): kẹt ở chỗ CHỈ KHÁCH gỡ được thì tool TẠM DỪNG job
(`POST jobs/{id}/pause`, `untouched: true`) thay vì tự đăng nhập lại / báo thất bại, rồi nhả máy:
  * web báo khách chưa nhập mã kịp hạn (`GET otp` → `expired`)              → `otp_timeout`
  * đã dùng hết số lần xin mã của lượt đăng nhập (`otp.max` / 409 otp_limit) → `otp_limit`
  * game báo sai email / mật khẩu (luật `login_fail`)                        → `bad_login`
  Chỉ tạm dừng khi CHẮC CHẮN chưa tới giai đoạn mua (xem _untouched); không chắc → như cũ. Web từ chối → như cũ (ghi lý do). Khách bấm
  «Đăng nhập lại» / sửa thông tin → job quay về hàng chờ với `run` + 1, máy nào rảnh cũng nhận được. Khách ĐÃ nhập mã mà trang báo hết phiên
  (`otp_expired`) thì vẫn đăng nhập lại ngay như trước. Game từ chối đăng nhập vì lý do khách không tự sửa được (luật `login_refused`, web báo
  tính năng «login_refused») → `failed` + `reason: login_refused` (web huỷ + hoàn tiền). Mọi lời báo mang `run` của job; web trả 409
  `stale_run` (lời báo của lần chạy cũ) → bỏ job ngay, không gọi gì thêm (StaleRun). Web bản cũ (không có `features`) → y như trước.

«KẸT SAU ĐĂNG NHẬP — TREO CHỜ QUẢN TRỊ» (web nạp báo tính năng «login_hold» — FARM-TOOL.md §4.3; chủ dự án chốt 2026-12-22: «đã login thành công
mà bị lỗi thì phải treo đó, không được huỷ»): đã đăng nhập tài khoản khách (đã báo `logged_in`), CHẮC CHƯA chạm tiền (money_touched) mà gặp lỗi
máy ở chặng vào gói / ở chặng mua TRƯỚC mốc tiền → `POST jobs/{id}/hold` (bước hỏng + nhãn các bước tiếp tục được), máy GIỮ tài khoản khách, không nhận
đơn khác, hỏi `GET jobs/{id}` chờ lệnh «tiếp tục từ bước…» (hold.command → hold/ack) hoặc người vận hành bấm trên app (hold/resume) → chạy tiếp
từ bước đó; quản trị kết thúc trên web → đăng xuất rồi nhận đơn mới. Treo MÃI (không tự huỷ). Chưa đăng nhập / đã chạm tiền / web cũ / web từ
chối → như cũ. Xem _after_login (thứ tự ưu tiên với các luật cũ) và _hold_wait.

Chỉ dùng các thao tác cơ bản của máy (để test được bằng máy giả):
  nav.h.send(cmd, wait)  nav.h.wait_connected(t)
  nav.e.screenshot()  nav.e.read_text(img)  nav.e.find_text(chữ, img)
  nav.tap_at(x, y, click=False, verify=hàm_kiểm_ảnh)
"""
from __future__ import annotations
import base64, contextlib
import functools, json, os, re, threading, time
from collections import Counter

import cv2
import numpy as np

import stepexec
import store
from eyes import norm_text, text_has
from gateway import GatewayError, call_retry, run_of
from hands import PORT_ERRORS

PHASES = ["login", "otp", "nav", "purchase", "after", "finish"]


GW_LISTS = {"login": "login_steps", "otp": "otp_steps", "nav": "nav_steps",
            "purchase": "purchase_steps", "after": "after_purchase_steps", "finish": "finish_steps"}


PHASE_LABEL = {"login": "Đăng nhập", "otp": "Nhập OTP", "nav": "Vào danh sách gói",
               "purchase": "Mua 1 gói", "after": "Sau khi mua", "finish": "Kết thúc đơn"}


DEFAULT_OTP_STEPS = [{"type": "type", "text": "{{otp}}"}, {"type": "key", "name": "enter"}]


RESULT_RULES = ("purchase_success", "purchase_fail", "package_unavailable", "payment_problem")

# Chữ của màn Apple báo Apple ID của MÁY không trả được (đo thật 2026-12-18, iOS 16, bảng mua của App Store): «Insufficient Remaining Store
# Credit — Payment information is required to continue purchasing. Please sign in to your Apple Account and click Billing Info…». Có sẵn trong
# tool (không cần khai ở web nạp) vì đây là chữ của Apple, không phải của game. Khác «purchase_fail» ở chỗ lỗi là của MÁY (ví Apple hết tiền /
# thiếu thẻ), không phải của đơn: đơn báo thất bại (chưa trừ tiền, về nhân viên) và MÁY DỪNG — nếu cứ nhận đơn tiếp thì mỗi đơn lại đăng nhập
# tài khoản khách (tốn 1 lượt Data Transfer của họ) rồi lỗi y hệt.
BUILTIN_RULES = {"payment_problem": "Insufficient Remaining Store Credit|Payment information is required to continue purchasing"}


REQUIRED_RULES = {"logged_out": "Màn hình CHƯA đăng nhập", "login_success": "Đăng nhập THÀNH CÔNG",
                  "purchase_success": "Nạp gói THÀNH CÔNG"}


REQUIRED_PHASES = ("login", "purchase", "finish")


class _KeepShot:
    """Mặt `nav` tối thiểu cho stepexec._screen_text: đọc chữ y như máy thật nhưng GIỮ LẠI ảnh vừa chụp (`img`) — ai cần cả chữ lẫn ảnh của CÙNG một
    lần nhìn thì khỏi chụp hai lần (JobFlow._store_look)."""

    def __init__(self, nav):
        self.nav, self.e, self.img = nav, self, None

    def screenshot(self):
        self.img = self.nav.e.screenshot()
        return self.img

    def read_text(self, img):
        return self.nav.e.read_text(img)


class JobGone(Exception):
    """Web nạp không còn coi đơn này là đang chạy (đã đối soát/quá hạn) → dừng, không báo kết quả."""


class StaleRun(JobGone):
    """Web nạp trả 409 `stale_run`: job đã sang lần chạy khác (khách cho chạy lại) — lời báo của lần chạy NÀY không còn giá trị → bỏ job ngay,
    không gọi thêm gì cho job đó (mọi lời báo sau cũng sẽ bị từ chối). `str(e)` = lần chạy hiện tại của web (nếu web cho biết)."""


class LedgerLost(stepexec.Aborted):
    """Sổ đơn không ghi được bằng chứng đã mua (JobFlow._prove) → dừng ngay. Là một loại Aborted để đi XUYÊN qua các chỗ «bỏ qua mọi lỗi» quanh bước / ảnh bằng chứng."""


class JobHolding(Exception):
    """Web trả 409 `holding`: job đang TREO «kẹt sau đăng nhập» — chỉ quản trị kết thúc được. KHÔNG phải «đơn đã đóng»: máy phải quay lại vòng treo,
    không bao giờ chạy bước kết thúc (đăng xuất tài khoản khách)."""


def gone_error(e) -> None:
    """Lỗi web nạp nghĩa là «đơn không còn là của lần chạy / của máy này» → ném StaleRun / JobGone (đang treo → JobHolding); lỗi khác thì không làm gì
    (nơi gọi xử lý). MỘT chỗ quyết định cho mọi lời báo theo job (tiến độ, xin / đọc OTP, ảnh, tạm dừng) — theo GatewayError.kind."""
    if not isinstance(e, GatewayError):
        return
    if e.kind == "stale":
        raise StaleRun(str(e.body.get("run") or ""))
    if e.kind == "holding":
        raise JobHolding(str(e.error))
    if e.kind == "gone":
        raise JobGone(e.body.get("status") or e.error)


# lý do tạm dừng chờ khách (FARM-TOOL.md §4.1) → lời cho người vận hành / web
WAIT_LABEL = {"otp_timeout": "khách chưa nhập mã xác minh kịp hạn",
              "otp_limit": "đã dùng hết số lần xin mã xác minh của lượt đăng nhập này",
              "bad_login": "game báo sai email / mật khẩu"}


# ====================== «kẹt sau đăng nhập — treo chờ quản trị» (FARM-TOOL.md §4.3 của web nạp, tính năng `login_hold`) ======================
LOGIN_HOLD = "login_hold"           # tính năng web nạp báo (features)
HOLD_STEPS_MAX = 40                 # web nhận 1..40 tên bước (FarmJobRepository::HOLD_STEPS_MAX)
HOLD_LABEL_MAX = 120                # tên bước ≤ 120 ký tự
HOLD_PREFIX = {"nav": "Vào gói", "purchase": "Mua"}
HOLD_REOPEN = "Mở lại game (không đăng nhập lại)"        # lối vào đặc biệt trước chặng vào gói (JobFlow._reopen_steps)
HOLD_WAITING = "Kẹt sau đăng nhập — chờ quản trị"       # trạng thái máy (app + `farm status`) trong lúc job treo


def plain_text(s, n: int) -> str:
    """Như PushEvents::plainText của web nạp (web lọc tên bước của API hold bằng hàm này): ký tự điều khiển / định dạng → khoảng trắng, gộp
    khoảng trắng, cắt hai đầu; dài hơn `n` → n − 1 ký tự + «…». Tool tự lọc TRƯỚC khi gửi → tên web lưu / trả lại y hệt tên tool gửi."""
    import unicodedata
    s = "".join(" " if unicodedata.category(c) in ("Cc", "Cf") or c in "\u2028\u2029" else c for c in str(s))
    s = re.sub(r"\s+", " ", s).strip()
    return (s[: n - 1].rstrip() + "…") if len(s) > n else s


def hold_label(phase: str, idx: int, step: dict) -> str:
    """NHÃN của một bước gửi web khi treo (hiện ở trang quản trị + tin Telegram): «<chặng> <số thứ tự>. <mô tả bước>». Mô tả lấy từ CHÍNH bước
    của kịch bản, KHÔNG thế biến nào ({{…}} giữ nguyên tên; bước gõ chữ trực tiếp chỉ nói số ký tự — stepexec.observed_what) → không bao giờ chứa
    chữ đọc từ màn hình, email / tài khoản / User ID / OTP của khách. Số thứ tự đứng đầu → các nhãn không trùng nhau kể cả khi bị cắt."""
    if phase == "reopen":
        return HOLD_REOPEN
    try:
        desc = stepexec.observed_what(step if isinstance(step, dict) else {}, {})
    except Exception:
        desc = str((step or {}).get("type") or "?") if isinstance(step, dict) else "?"
    return plain_text("%s %d. %s" % (HOLD_PREFIX.get(phase, phase), int(idx) + 1, desc), HOLD_LABEL_MAX)


# hỏng ở chặng mua TRƯỚC mốc tiền: loại lỗi trong lời treo (câu CỐ ĐỊNH — không chữ đọc từ màn hình), theo kết luận của JobFlow._buy_one
PREMARK_KIND = {"failed": "game báo lỗi mua khi chưa tới nút mua (chưa trừ tiền)",
                "unavailable": "game báo không mua được gói này khi chưa tới nút mua (chưa trừ tiền)",
                "failed_pay": "Apple ID của máy không trả được (chưa trừ tiền) — nạp tiền cho Apple ID trước khi tiếp tục"}
# bảng mua App Store đang mở lúc treo (JobFlow._sheet_seen) — đứng ĐẦU lời treo để không bị cắt mất (web nhận ≤ HOLD_MSG_MAX ký tự)
SHEET_NOTE = {"open": "BẢNG MUA App Store ĐANG MỞ trên máy: đóng bảng bằng tay (KHÔNG bấm «Purchase») rồi mới tiếp tục.",
              "maybe": "CÓ THỂ bảng mua App Store đang mở trên máy: xem iPhone, đóng bảng bằng tay (KHÔNG bấm «Purchase») rồi mới tiếp tục."}
HOLD_MSG_MAX = 300
# đơn TỪNG treo mà trên màn có hộp có thể là «mua thành công» (JobFlow._held_box): đứng đầu lời treo
BOX_NOTE = ("Màn hình có hộp có thể là «mua thành công» — tool KHÔNG tự đóng vì đơn từng treo (có thể là gói vừa nạp tay). Đã nạp tay → bấm «Đã nạp tay» "
            "trên web; chưa → bấm OK trên máy rồi «Tiếp tục».")
# … cùng lúc bảng mua cũng (có thể) đang mở: hai câu gọn hơn, để lý do chính phía sau còn đọc được trong HOLD_MSG_MAX ký tự
BOX_SHEET_NOTE = ("Có hộp có thể là «mua thành công» — tool KHÔNG tự đóng (đơn từng treo): đã nạp tay → «Đã nạp tay» trên web. %s: đóng bảng bằng "
                  "tay, KHÔNG bấm «Purchase».")
HANDS_RACE = "người vận hành cầm máy đúng lúc máy nhận lệnh, lệnh đó coi như đã dùng; xác nhận lại ở app"


def sheet_signs(img, lines, st) -> tuple:
    """(chữ bảng «App Store» nguyên dòng, nút «Purchase» nguyên dòng, tấm sáng nửa phải màn) của bảng mua `st` {sheet, text} trên một ảnh."""
    return (bool(stepexec.sheet_open(lines, dict(st, text=st.get("sheet")), {})),
            bool(stepexec.sheet_open(lines, dict(st, sheet=st.get("text")), {})), bool(stepexec.sheet_panel(img)))


# màn hình mà app KHÔNG cho thao tác tay (người vận hành không mua qua app): bảng mua App Store / hộp mật khẩu Apple. Kịch bản có bước bảng mua
# khai chữ khác thì chữ đó dùng THÊM (bản ghi treo, `guard`)
MANUAL_GUARD = {"sheet": "App Store", "text": "Purchase", "confirm": "Sign in with Apple ID|Enter the password for"}


MANUAL_CANCEL = "Cancel|Huỷ|Hủy"
# hộp mật khẩu Apple khi bộ đọc hụt dòng tiêu đề: cả ba chữ này cùng có, mỗi chữ nguyên một dòng
MANUAL_PASSWORD = ("Password|Mật khẩu", "Sign In|Đăng nhập", MANUAL_CANCEL)
# màn nền trắng không phải bảng mua (manual_gate): chữ nút đóng được bấm; ít nhất chừng này dòng chữ mới tin là «đọc được màn hình»; thấy một trong các
# chữ này (đã chuẩn hoá) thì vẫn coi là bảng mua / hộp Apple đọc hụt
MANUAL_CLOSE = "Cancel|Close|Đóng|Huỷ|Hủy|Done|Xong|OK"
MANUAL_WORDS = 4
MANUAL_APPLE = tuple(norm_text(s) for s in ("App Store", "Purchase", "In-App", "One-time", "Subscri", "Account:", "Apple ID", "Apple Account", "Sign In",
                                          "Enter the password", "Double Click", "Confirm with", "Touch ID", "Face ID", "Side Button", "Giao dịch mua",
                                          "Tài khoản Apple", "ID Apple"))
MANUAL_LANE = 40             # px: lề quanh DẢI nút «Purchase» — bấm trong dải là từ chối


def _guarded_line(ln, x, y, lane: bool) -> bool:
    """(x, y) có nằm trong vùng cấm / vùng nhận của dòng chữ `ln` không. `lane`: DẢI chạy hết màn hình theo CHIỀU DÀI của dòng, rộng bằng dòng + lề — nút
    thật dài hơn chữ của nó nhiều (ảnh thật đơn 78: chữ dài 123 px, nút 260 px; bảng ngang trên iPhone dọc: nút gần hết bề ngang) nên khung chữ +
    40 px vẫn hở hai đầu nút."""
    w, h = float(ln.get("w") or 0), float(ln.get("h") or 0)
    in_x, in_y = abs(x - float(ln["x"])) <= w / 2 + MANUAL_LANE, abs(y - float(ln["y"])) <= h / 2 + MANUAL_LANE
    return (in_x if h > w else in_y) if lane else (abs(x - float(ln["x"])) <= w / 2 + 20 and abs(y - float(ln["y"])) <= h / 2 + 20)


def manual_gate(nav, step: dict, guard=None, img=None):
    """Thao tác tay `step` có được làm trên màn hình HIỆN TẠI không (người vận hành không mua qua app). Trả (bước được làm | None, lý do từ chối):
      * hộp mật khẩu Apple → chỉ cú BẤM trúng dòng «Cancel» (nguyên dòng, đúng một dòng) — tool bấm vào TÂM dòng chữ, không theo toạ độ người bấm;
      * bảng mua App Store → chỉ cú BẤM ngoài dải nút «Purchase» (_guarded_line) — để bấm ✕ đóng bảng; không đọc ra nút thì không cho bấm gì;
      * chỉ thấy TẤM SÁNG của bảng mua mà không đọc ra chữ nào của nó → không cho (trang nền trắng khác cũng bị chặn — an toàn trước);
      * không đọc được màn hình → không cho; còn lại → làm nguyên bước."""
    import ocr
    try:
        img = nav.e.screenshot() if img is None else img
        lines = nav.e.text_lines(img) or []
    except Exception as e:
        return None, "không đọc được màn hình (%s) — chưa làm gì, thử lại" % e.__class__.__name__
    guards = [g for g in (MANUAL_GUARD, guard) if isinstance(g, dict)]
    tap = step.get("type") == "tap"
    whole = lambda ln, text: any(ocr.whole_line(stepexec._flat(ln.get("text")), stepexec._flat(a)) for a in stepexec.alternatives(str(text or "")))
    txt = norm_text(" ".join(str(ln.get("text") or "") for ln in lines))
    if any(text_has(txt, a) for g in guards for a in stepexec.alternatives(str(g.get("confirm") or ""))) \
            or all(any(whole(ln, t) for ln in lines) for t in MANUAL_PASSWORD):
        how = "màn hình đang có HỘP MẬT KHẨU Apple — app không mua thay bạn: chỉ được bấm đúng chữ «Cancel» để huỷ hộp"
        cancel = [ln for ln in lines if whole(ln, MANUAL_CANCEL)]
        if tap and len(cancel) == 1 and _guarded_line(cancel[0], step["x"], step["y"], False):
            return dict(step, x=int(cancel[0]["x"]), y=int(cancel[0]["y"])), ""
        return None, how + (" (chưa đọc ra đúng một chữ «Cancel» — chụp lại rồi thử, hoặc huỷ trên iPhone)" if len(cancel) != 1 else "")
    for g in guards:
        if sum(sheet_signs(img, lines, g)) < 2:
            continue
        how = "màn hình đang có BẢNG MUA App Store — app không mua thay bạn: chỉ được BẤM ngoài nút «Purchase» (bấm ✕ để đóng bảng)"
        buttons = [ln for ln in lines if whole(ln, g.get("text"))]
        if not buttons:
            return None, how + "; chưa đọc ra nút «Purchase» ở đâu nên chưa cho bấm — chụp lại rồi thử, hoặc đóng bảng trên iPhone"
        if not tap:
            return None, how + "; không gõ / nhấn phím / vuốt / bấm giữ lúc này"
        if any(_guarded_line(ln, step["x"], step["y"], True) for ln in buttons):
            return None, how + "; điểm vừa bấm nằm trên hoặc quá gần nút «Purchase»"
        return step, ""
    if stepexec.sheet_panel(img):
        # nền sáng gần kín mà đọc được NHIỀU chữ, không chữ nào của bảng mua / hộp Apple → là trang khác (web KONAMI, Cài đặt…): cho đúng cách thoát ra —
        # bấm trúng một nút đóng (tool bấm tâm chữ) hoặc «Mở game»
        words = [ln for ln in lines if sum(ch.isalnum() for ch in str(ln.get("text") or "")) >= 2]
        import money
        if len(words) >= MANUAL_WORDS and not any(b in txt for b in MANUAL_APPLE) and not any(money.parse(str(ln.get("text") or "")) for ln in lines):
            if step.get("type") == "launch":
                return step, ""
            hit = [ln for ln in lines if whole(ln, MANUAL_CLOSE) and tap and _guarded_line(ln, step["x"], step["y"], False)]
            if len(hit) == 1:
                return dict(step, x=int(hit[0]["x"]), y=int(hit[0]["y"])), ""
            return None, ("màn hình nền trắng gần kín (không phân biệt chắc với bảng mua App Store) — chỉ bấm được đúng chữ nút đóng (Cancel / Close / Done / "
                          "OK / Đóng / Huỷ / Xong) hoặc «Mở game»; việc khác thì xử lý trên iPhone")
        return None, "có vẻ đang có BẢNG MUA App Store nhưng không đọc được chữ — chưa bấm gì; bấm «Chụp lại» rồi thử, hoặc xử lý trên iPhone"
    return step, ""


# Đầu câu trong lời «đối soát» khi có bằng chứng tiền ĐÃ đi (JobFlow.STORE_SAID / STORE_GAME / NO_STORE) — khác với «đã bấm mua, không rõ kết quả»
APPLE_SAID = "Apple ĐÃ báo mua thành công"
GAME_SAID = "game báo «nạp thành công» nhưng chưa thấy hộp xác nhận của Apple"
# chữ các hộp báo của Apple quanh việc mua (ngoài bảng mua + hộp mật khẩu): thấy một trong các chữ này = hộp của Apple còn mở (apple_box)
# (câu riêng của Apple, không lấy chữ chung như «purchase» / «購入» / «payment method» — cửa hàng của game cũng có, nhận nhầm là đơn nào cũng phải chờ người; không có
# «iTunes» trần: màn hình chính có biểu tượng «iTunes Store»)
#   tên tài khoản / cách xác nhận của Apple ở bất cứ hộp nào (cũng là thứ DUY NHẤT đọc được trên hộp tiếng Nhật ở Windows — bộ đọc chữ Latin không đọc được cả kana lẫn
#   chữ Hán, đo 2026-12-27); kết quả mua; đòi đăng nhập / xác minh / điều khoản; tiếng Việt; chữ Hán (chỉ bộ đọc của macOS đọc được)
APPLE_BOX = "|".join((
    "Apple ID", "ID Apple", "Apple Account", "Tài khoản Apple", "Face ID", "Touch ID", "Double Click to", "Confirm with Side Button", "Apple Media Services", "iTunes Support", "Hỗ trợ iTunes",
    "You're all set", "Your purchase was successful", "purchase could not be completed", "could not complete your purchase", "Unable to Purchase", "Unable to Process Request",
    "Your In-App Purchase", "this In-App Purchase", "Do you want to buy", "already purchased this", "Your payment method", "Payment information is required", "Billing Info", "Insufficient Remaining Store Credit",
    "Require password for", "Always Require", "Require After 15", "Sign-In Required", "Sign In Required", "Verification Required", "Verification Failed", "Cannot Connect to App Store",
    "Terms and Conditions have changed", "Change Store", "Environment: Sandbox",
    "Bạn Đã Hoàn Tất", "Giao dịch mua của bạn", "Giao dịch mua trong ứng dụng", "hoàn tất giao dịch mua", "Mua hàng trong ứng dụng", "Bạn có muốn mua", "Phương thức thanh toán của bạn",
    "thông tin thanh toán", "tín dụng cửa hàng", "Yêu cầu mật khẩu",
    "Luôn yêu cầu", "Yêu cầu đăng nhập", "Bắt buộc đăng nhập", "Cần đăng nhập", "Yêu cầu xác minh", "Không thể kết nối với App Store", "Điều khoản và điều kiện đã thay đổi",
    "App内課金", "App内購入", "購入手続", "購入を完了", "購入の確認", "購入しますか", "支払い情報", "支払い方法", "請求先情報", "残高不足", "残高が不足"))
# hộp hỏi quyền của iOS («Yêu cầu đăng nhập bằng ID Apple», …): có một nút từ chối, NGUYÊN một dòng
APPLE_ASK = "Don't Allow|Dont Allow|Không cho phép|許可しない"
# nút của hộp thoại: trên MÀN HÌNH CHÍNH không có dòng nào chỉ gồm chữ này → còn = một hộp đang đè lên (kể cả hộp mà bộ đọc không đọc ra chữ nào khác)
APPLE_BUTTONS = "OK|0K|Cancel|Huỷ|Hủy|Continue|Tiếp tục|Allow|Cho phép|Not Now|Để sau|Close|Đóng"
APPLE_LOOKS = 2


def apple_box(nav, steps=None, home=False) -> str:
    """Trên máy còn hộp / bảng của Apple / App Store không — CHỈ NHÌN (APPLE_LOOKS lần), không gửi lệnh nào xuống máy. "" = không; hoặc lời (không có chữ đọc từ
    màn hình). Không đọc được màn hình cũng là một lời: không biết thì không coi là sạch. Dùng quanh việc dọn máy sau khi web chốt đơn (Runner._clean_held): bước
    kết thúc của kịch bản bấm «OK» — không được rơi vào hộp của Apple. Màn hình chính có biểu tượng «App Store», nền có thể trắng: một mình không phải bảng mua.
    `home`: máy phải đang ở MÀN HÌNH CHÍNH (vừa về đó) → còn thấy nút của một hộp thoại cũng là chưa sạch, dù không đọc ra hộp của ai.
    Hộp «yêu cầu đăng nhập bằng ID Apple»: chủ dự án chốt 2026-12-24 là được bấm «Không Cho Phép» (lần đó, bằng tay qua `farm tap`; hiện lại thì báo, không tự bấm).
    Việc dọn này đứng TRƯỚC và không bấm: luật luôn bật của kịch bản không chạy lúc dọn (kịch bản nhận đơn: nav.rules = None), nên không có hai luật cùng nhìn một hộp."""
    import money, ocr
    buy = [x for x in (steps or {}).get("purchase") or [] if isinstance(x, dict)]
    guards = [MANUAL_GUARD] + [x for x in buy if stepexec.is_sheet(x)]
    bare = lambda s: re.sub("['’‘`´]", "", str(s or ""))         # iOS viết «You’re», bộ đọc có lúc bỏ mất dấu nháy
    said = [bare(a) for a in stepexec.alternatives(APPLE_BOX) + JobFlow._store_alts(buy)]
    asks = APPLE_ASK + ("|" + APPLE_BUTTONS if home else "")
    whole = lambda ln, text: any(ocr.whole_line(stepexec._flat(ln.get("text")), stepexec._flat(a)) for a in stepexec.alternatives(str(text or "")))
    for k in range(APPLE_LOOKS):
        if k:
            stepexec._sleep(stepexec.LOOK_SETTLE)
        try:
            img = nav.e.screenshot()
            lines = nav.e.text_lines(img) or []
        except Exception as e:
            return "không đọc được màn hình (%s) nên không biết còn hộp nào của Apple không" % e.__class__.__name__
        txt = norm_text(" ".join(str(ln.get("text") or "") for ln in lines))
        if any(text_has(txt, a) for g in guards for a in stepexec.alternatives(str(g.get("confirm") or ""))) or all(any(whole(ln, t) for ln in lines) for t in MANUAL_PASSWORD):
            return "HỘP MẬT KHẨU Apple còn mở trên máy"
        if any(text_has(bare(txt), a) for a in said):
            return "hộp báo của Apple / App Store còn mở trên máy"
        if any(whole(ln, asks) for ln in lines):
            return "hộp hỏi của Apple / iOS còn mở trên máy" if any(whole(ln, APPLE_ASK) for ln in lines) else "một hộp thoại (có thể của Apple) còn mở trên màn hình chính"
        words = [ln for ln in lines if sum(ch.isalnum() for ch in str(ln.get("text") or "")) >= 2]
        for g in guards:
            sheet, button, panel = sheet_signs(img, lines, g)
            if (sheet and button) or (panel and (button or len(words) < MANUAL_WORDS or (sheet and any(money.parse(str(ln.get("text") or "")) for ln in lines)))):
                return "có vẻ BẢNG MUA App Store còn mở trên máy"
    return ""


def fresh_game(steps: dict) -> list:
    """Bước «tắt hẳn rồi mở lại game» khi dọn máy sau khi web chốt đơn: đúng bước mở app `fresh` của kịch bản đổi tài khoản ở bước Đăng nhập (Data Transfer — game không
    có đăng xuất), chờ một lúc cho game lên, về màn hình chính. [] = kịch bản không mở game kiểu đó (kịch bản có đăng xuất: vòng nhận đơn tự mở game kiểm lại)."""
    login = (steps or {}).get("login") or []
    st = next((x for x in open_prefix(login) if x.get("type") == "launch" and stepexec._truthy(x.get("fresh")) and str(x.get("app") or "").strip()), None)
    if st is None or switch_login(login) is None:
        return []
    return [{"type": "launch", "app": st["app"], "fresh": True}, {"type": "wait", "seconds": 8}, {"type": "home"}]


def blind_taps_off(finish) -> list:
    """Bước kết thúc bỏ các bước BẤM «không thấy thì thôi» (vd «Đóng|OK|Close» — còn hộp nào thì đóng): khi ngay sau đó tắt hẳn game (fresh_game) thì chúng không để làm gì,
    mà có thể rơi trúng nút OK của một hộp Apple bộ đọc không đọc ra (hộp tiếng Nhật chỉ còn đọc được «OK»)."""
    return [x for x in finish or [] if not (isinstance(x, dict) and stepexec._truthy(x.get("optional")) and str(x.get("type") or "").startswith("tap"))]


def hold_message(msg: str, sheet, box: bool = False) -> str:
    """Lời treo gửi web: câu «có hộp có thể là mua thành công» (`box`) / «bảng mua đang mở» (nếu có) + lời treo, đã lọc, ≤ HOLD_MSG_MAX ký tự."""
    if box and sheet in SHEET_NOTE:
        notes = [BOX_SHEET_NOTE % ("BẢNG MUA App Store ĐANG MỞ" if sheet == "open" else "CÓ THỂ bảng mua App Store đang mở")]
    else:
        notes = [BOX_NOTE if box else "", SHEET_NOTE.get(sheet or "")]
    return plain_text(" ".join(x for x in notes + [msg] if x), HOLD_MSG_MAX)


class NotAtLogin(Exception):
    """Trước khi gõ tài khoản mà không thấy màn hình «chưa đăng nhập» (luật `logged_out`) → không gõ."""


class WrongForm(Exception):
    """Trang KONAMI ngay trước khi gõ tài khoản / mật khẩu không phải trang của đơn này (form_problem, same_account) → không gõ / không gửi."""


class StaleSession(Exception):
    """Game ĐANG đăng nhập sẵn một tài khoản trước khi tool kịp gõ tài khoản của đơn này
    (đơn trước đăng xuất hỏng) → dừng ngay, nếu làm tiếp sẽ nạp nhầm vào tài khoản khách trước."""


class OtpStuck(Exception):
    """Không thao tác tiếp được trên hàng ô mã: board không trả lời lại (JobFlow._otp_key) hoặc hết giờ dành cho mã đó (JobFlow._otp_time)."""


class _Reuse(Exception):
    """(nội bộ _login) Game ĐANG ở đúng tài khoản game của đơn này (User ID khớp ghi nhớ) → bỏ phần đăng nhập còn lại (xem _try_reuse)."""


class ReuseLost(Exception):
    """Đơn dùng lại phiên mà tới màn tiêu đề (chặng vào gói) User ID KHÔNG còn khớp — dừng TRƯỚC khi mua (lỗi máy)."""


# User ID trên màn tiêu đề («User ID: ABCD-123-456-789») — xem gamesessions.UID_RE (dạng chặt). Nhãn không phân biệt hoa thường; mã thì có.
USER_ID_RE = re.compile(r"(?i:user\s*id)\s*[:：]?\s*([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)")


def mask_uid(uid) -> str:
    """User ID che bớt cho lời báo / nhật ký (không bao giờ gửi User ID trần lên web): «ABCD-123-456-789» → «ABCD-***-***-789»."""
    p = str(uid or "").split("-")
    return "-".join([p[0]] + ["***"] * (len(p) - 2) + [p[-1]]) if len(p) >= 3 else "***"


def reuse_problem(steps: dict) -> str:
    """Kịch bản bật «dùng lại phiên» (reuse_login) mà không làm được an toàn → lý do (lỗi cấu hình); "" nếu được. Cần: đổi tài khoản bằng
    «Data Transfer» (switch_login), «đoạn mở game» kết thúc bằng bước chờ / kiểm chữ MÀN TIÊU ĐỀ (chỗ đọc User ID lần 1), và chặng «Vào danh
    sách gói» có lại đúng bước chờ chữ đó, theo sau bởi một bước nữa (chỗ đọc User ID lần 2 — xem JobFlow._nav_step) — thiếu thì phiên dùng
    lại không được kiểm lần hai trước khi mua."""
    login = (steps or {}).get("login") or []
    if switch_login(login) is None:
        return "«dùng lại phiên» chỉ dùng được với kịch bản đổi tài khoản bằng «Data Transfer»"
    title = ""
    for st in reversed(open_prefix(login)):
        if st.get("type") in ("wait_text", "assert_text") and str(st.get("text") or "").strip():
            title = str(st["text"])
            break
    if not title:
        return "«dùng lại phiên»: đoạn mở game của «Đăng nhập» phải kết thúc bằng bước chờ chữ màn tiêu đề (để đọc User ID)"
    nav = (steps or {}).get("nav") or []
    if not any(isinstance(st, dict) and st.get("type") in ("wait_text", "assert_text") and str(st.get("text") or "") == title
               for st in nav[:-1]):
        return ("«dùng lại phiên»: chặng «Vào danh sách gói» phải có bước chờ chữ «%s» (màn tiêu đề) trước một bước khác — chỗ kiểm User ID lần "
                "hai trước khi mua" % title)
    return ""


def read_user_id(text) -> str:
    """User ID trên một lần đọc màn hình (chữ thô của bộ đọc): đúng MỘT nhãn «User ID» với mã đúng dạng chặt → mã; còn lại → ""."""
    import gamesessions
    found = {m.group(1) for m in USER_ID_RE.finditer(str(text or "").replace("\u2014", "-").replace("\u2013", "-"))}
    if len(found) != 1:
        return ""
    uid = found.pop()
    return uid if gamesessions.valid_uid(uid) else ""


# ====================== bước: chuyển đổi + thế biến ======================
def gw_step_to_engine(s: dict) -> dict:
    """Bước kiểu web nạp {type, value, note, optional} → bước của tool {type, text|x,y|…, optional}."""
    out = _gw_step(s)
    if s.get("optional"):
        out["optional"] = True          # lỗi ở bước này thì BỎ QUA, chạy tiếp bước sau
    if str(s.get("note") or "").strip():
        out["note"] = str(s["note"]).strip()        # ghi chú của người soạn đi theo bước
    return out


def _gw_step(s: dict) -> dict:
    t = s.get("type")
    v = str(s.get("value") or "")
    if t == "tap":
        m = re.match(r"^\s*(-?\d+)\s*[,; ]\s*(-?\d+)\s*$", v)
        if not m:
            raise stepexec.ConfigError(f"bước «Tap toạ độ» cần giá trị dạng x,y (đang là «{v}»)")
        return {"type": "tap", "x": int(m.group(1)), "y": int(m.group(2))}
    if t in ("tap_text", "assert_text"):
        return {"type": t, "text": v}
    if t == "wait_text":        # "Chữ cần chờ @45s" = chờ tối đa 45 giây (dữ liệu đời cũ không ghi thì 20 — đúng như gateway từng hứa)
        m = re.match(r"^(.*?)\s*@\s*(\d{1,3})\s*s\s*$", v)
        return {"type": t, "text": m.group(1), "timeout": int(m.group(2))} if m else {"type": t, "text": v, "timeout": 20}
    if t == "type":
        return {"type": "type", "text": v}
    if t == "key":
        return {"type": "key", "name": v.strip().lower()}
    if t == "combo":
        return {"type": "combo", "keys": v.strip().lower()}
    if t == "launch":
        return {"type": "launch", "app": v.strip()}
    if t == "home":
        return {"type": "home"}
    if t == "swipe":            # "left" | "right" | "up" | "down"   hoặc   "x1,y1 > x2,y2"
        d = v.strip().lower()
        if d in stepexec.SWIPE_DIRS:
            return {"type": "swipe", "dir": d}
        m = re.match(r"^\s*(-?\d+)\s*[,; ]\s*(-?\d+)\s*(?:>|→|->|to)\s*(-?\d+)\s*[,; ]\s*(-?\d+)\s*$", v)
        if not m:
            raise stepexec.ConfigError("bước «Vuốt» cần hướng (left/right/up/down) hoặc dạng x1,y1 > x2,y2 (đang là «%s»)" % v)
        return {"type": "swipe", "x1": int(m.group(1)), "y1": int(m.group(2)), "x2": int(m.group(3)), "y2": int(m.group(4))}
    if t in ("hold", "hold_text"):  # "x,y @1.5s"  /  "Chữ cần giữ @1.5s"  (mặc định giữ 1 giây)
        m = re.match(r"^(.*?)\s*@\s*(\d+(?:[.,]\d+)?)\s*s\s*$", v)
        body, sec = (m.group(1), float(m.group(2).replace(",", "."))) if m else (v, 1.0)
        sec = max(0.2, min(sec, 10.0))
        if t == "hold_text":
            return {"type": "hold_text", "text": body.strip(), "seconds": sec}
        m2 = re.match(r"^\s*(-?\d+)\s*[,; ]\s*(-?\d+)\s*$", body)
        if not m2:
            raise stepexec.ConfigError("bước «Bấm giữ» cần giá trị dạng x,y hoặc x,y @1.5s (đang là «%s»)" % v)
        return {"type": "hold", "x": int(m2.group(1)), "y": int(m2.group(2)), "seconds": sec}
    if t == "wait":
        try:
            sec = float(v.replace(",", ".") or 1)
        except ValueError:
            raise stepexec.ConfigError(f"bước «Chờ» cần số giây (đang là «{v}»)")
        return {"type": "wait", "seconds": max(0.0, min(sec, 600.0))}
    raise stepexec.ConfigError(f"loại bước lạ: {t}")


def order_steps(local: dict | None) -> dict:
    """Bước từng giai đoạn của MỘT đơn = đúng các bước soạn trong kịch bản nhận đơn ở tool (`orders.steps`) — nơi DUY NHẤT soạn bước;
    bộ chạy không bao giờ đọc bước nào từ gateway. Giai đoạn OTP để trống → gõ {{otp}} rồi nhấn Enter."""
    local = local or {}
    out = {ph: [s for s in (local.get(ph) or []) if isinstance(s, dict) and s.get("type")] for ph in PHASES}
    if not out["otp"]:
        out["otp"] = [dict(s) for s in DEFAULT_OTP_STEPS]
    return out


def legacy_gateway_steps(pool: dict) -> tuple:
    """Bước đời cũ còn lưu ở POOL trên web nạp (trước đây bước soạn được ở cả hai nơi), đổi sang dạng của tool.
    Trả ({giai đoạn: [bước]}, {giai đoạn: lời báo}) — vế sau là giai đoạn có bước SAI DẠNG, bỏ cả giai đoạn đó (không chép nửa chừng).
    CHỈ dùng để chép MỘT LẦN vào kịch bản nhận đơn (store.adopt_gateway_steps)."""
    out, bad = {}, {}
    for ph in PHASES:
        try:
            steps = [gw_step_to_engine(s) for s in (pool.get(GW_LISTS[ph]) or []) if isinstance(s, dict)]
        except stepexec.ConfigError as e:
            bad[ph] = str(e)
            continue
        if steps:
            out[ph] = steps
    return out, bad


def legacy_blocked_text(blocked: dict) -> str:
    """Lời báo khi KHÔNG chép được bước đời cũ: kịch bản đang trống đúng giai đoạn mà bước lưu ở web nạp sai dạng."""
    return ("bước đời cũ lưu ở web nạp sai dạng nên chưa chép được về kịch bản (%s) — soạn bước cho giai đoạn đó ngay trong kịch bản rồi chạy lại "
            "(các giai đoạn còn lại sẽ được chép); chỉ xoá bước cũ ở web nạp SAU khi kịch bản đã đủ bước"
            % "; ".join("%s: %s" % (PHASE_LABEL.get(p, p), m) for p, m in blocked.items()))


# ====================== nhận diện trạng thái bằng luật ======================
# Loại luật (`rules[].when` của pool trên web nạp — FarmTool::RULE_WHEN) tool dùng:
#   logged_out / login_success      màn hình CHƯA đăng nhập / đăng nhập THÀNH CÔNG (bắt buộc — REQUIRED_RULES)
#   login_fail                      game báo sai email / mật khẩu → thất bại; web có «chờ khách» → tạm dừng `bad_login`
#   login_refused                   game TỪ CHỐI đăng nhập vì lý do khách không tự sửa được (vd «Data transfer failed», hết lượt chuyển dữ liệu
#                                   trong tháng) → failed + reason «login_refused» (web huỷ + hoàn tiền). Chỉ xét khi web báo tính năng đó;
#                                   xét TRƯỚC login_fail (chữ riêng, cụ thể hơn). Có thể hiện sau khi nhập mã.
#   login_retry                     TRANG LỖI tạm của game sau khi gửi đăng nhập (KONAMI ID «404 — The page you requested was not found.», đơn thật
#                                   2026-12-23) → tự đăng nhập lại 1 lần mỗi lần chạy; vẫn lỗi → thất bại, không tính lỗi máy. Xét SAU mọi loại
#                                   khác, phải hiện ổn định (pool chưa khai thì tool dùng LOGIN_RETRY_DEFAULT). KHÔNG đưa chữ trang lỗi vào
#                                   login_fail (báo khách sai mật khẩu) / login_refused (tự huỷ + hoàn tiền).
#   need_otp / otp_wrong            game đòi mã xác minh / mã sai
#   otp_expired                     trang nhập mã HẾT PHIÊN («session has expired») → đăng nhập lại ngay để game gửi mã mới (pool chưa khai thì
#                                   tool dùng OTP_EXPIRED_DEFAULT)
#   purchase_success / purchase_fail / package_unavailable / payment_problem (+ BUILTIN_RULES)   kết quả một lần mua
#   once_left / card_marker         gói «1 lần» còn mua được / dòng mốc của ô gói (nhận diện gói)
def match_rule(text_norm: str, rules: list, when: str):
    extra = [{"when": when, "value": BUILTIN_RULES[when]}] if when in BUILTIN_RULES else []
    for r in list(rules) + extra:
        if r.get("when") != when:
            continue
        for alt in stepexec.alternatives(str(r.get("value") or "")):
            if text_has(text_norm, alt):
                return r
    return None


# Chữ trên trang «phiên nhập mã đã HẾT HẠN» khi pool chưa khai luật «otp_expired» (web nạp bản cũ không có loại luật này): trang đăng nhập hay
# nói đúng câu này (KONAMI ID, đo thật 2026-12-20: «Your session has expired due to inactivity… start over from the beginning»). Pool khai
# luật riêng thì dùng luật của pool.
OTP_EXPIRED_DEFAULT = "session has expired"


# Trang lỗi của web KONAMI ID sau khi bấm «Login» (luật «login_retry») khi pool chưa khai — web nạp hiện chưa có loại luật này. KHÔNG dùng riêng
# «404»: ba chữ số đó gặp ở nhiều chỗ khác.
LOGIN_RETRY_DEFAULT = "The page you requested was not found"


# Nút «Done» trên thanh phụ bàn phím của iOS (hiện khi một ô nhập trên trang web đang có con trỏ — chữ của iOS, không phải của game; máy
# nhận đơn luôn để tiếng Anh, «Xong» cho máy còn tiếng Việt — như iphonesetup.DONE). Bấm vào = đóng bàn phím.
KB_DONE = "Done|Xong"


def otp_digits(value) -> int:
    """Số chữ số của mã OTP theo cấu hình OTP của pool (`otp.digits`, web nạp bản mới). 0 = không ràng buộc (web cũ không gửi / sai dạng)."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 0
    return n if 0 < n <= 12 else 0


def with_default_rules(rules: list) -> list:
    """Luật của pool + luật mặc định của tool cho loại pool chưa khai («otp_expired», «login_retry»). Không sửa danh sách gốc."""
    rules = list(rules or [])
    for when, value in (("otp_expired", OTP_EXPIRED_DEFAULT), ("login_retry", LOGIN_RETRY_DEFAULT)):
        if not any(isinstance(r, dict) and r.get("when") == when and str(r.get("value") or "").strip() for r in rules):
            rules.append({"when": when, "value": value, "note": "mặc định của tool"})
    return rules


def login_guard(rules: list):
    """Rào chắn cho «luật luôn bật» trong đoạn an toàn của đơn (stepexec.rules_on): chỉ cho bấm khi màn hình KHÔNG khớp luật «đăng nhập
    thành công» của pool. Pool không có luật đó → không phân biệt được đang ở tài khoản nào → không cho bấm."""
    has = any(isinstance(r, dict) and r.get("when") == "login_success" and stepexec.alternatives(str(r.get("value") or "")) for r in rules or [])
    return lambda txt: has and not match_rule(txt, rules, "login_success")


# ====================== trang web KONAMI không phải tiếng Anh ======================
# Đo thật 2026-12-23: tấm web đăng nhập KONAMI mở từ game hiện theo NGÔN NGỮ CỦA TÀI KHOẢN vừa chuyển dữ liệu gần nhất trên máy (game nhớ, không
# phải Safari — xoá dữ liệu web không đổi được). Bộ đọc chữ (mô hình Latin) không đọc được chữ Nhật: «ログイン» ra «gyt>» / không ra gì, «二段階認証»
# không ra gì → ở trang đó mọi luật bằng chữ tiếng Anh (`need_otp`, `otp_wrong`, `login_fail`…) đều im. Tool nhận trang theo CẤU TRÚC: nhãn ô «E-mail
# address» / «Password» (KONAMI để tiếng Anh ở mọi ngôn ngữ), hàng ô mã, viền đỏ của ô khi mã sai. Không cố đoán câu tiếng Nhật.
# Đơn thật 2026-12-29 (5 đơn hỏng liền): trang tiếng INDONESIA — chữ Latin đọc được, nút vẫn ghi «Login», nhưng câu chữ khác hẳn tiếng Anh. Vì thế «Login»
# KHÔNG phải bằng chứng trang tiếng Anh, và không có danh sách ngôn ngữ nào ở đây: chưa CHỨNG MINH được là tiếng Anh thì đi theo cấu trúc (luật bằng chữ của
# pool vẫn luôn được xét trước, nên trang tiếng Anh bị tưởng nhầm cũng không mất luật nào).
WEB_HOST = "konami.net"          # địa chỉ trên thanh của tấm web — có ở mọi trang web KONAMI, không có ở màn của game
_PASS_LABEL = re.compile(r"password(?!s\b)")       # nhãn ô mật khẩu («Passwords» = nút của thanh phụ bàn phím iOS, không phải ô)
_PASS_LINE = re.compile(r"^\W*password(?!s\b)\W*\w{0,2}\W*$")
# mẩu GIỐNG EMAIL: chữ / số dính liền ít nhất một phía của «@» («abc@», «@gmail.com» — bộ đọc hay tách email). «@» đứng lẻ thì không: bộ đọc đọc BIỂU TƯỢNG
# TRÒN (vòng xoay tải, nút AssistiveTouch…) ra «@» (đo thật 2026-12-24); «@2022» cũng không: dấu © của dòng bản quyền đọc ra «@» (đo thật 2026-12-23)
_EMAIL_BIT = re.compile(r"[^\W_]@|@(?!(?:19|20)\d\d\b)[^\W_]")
# bằng chứng CHẮC của trang TIẾNG ANH: cả cụm của dòng liên kết «Log In with Another KONAMI ID» (trang nhớ tài khoản / trang mật khẩu). «Login» một mình có ở nhiều
# ngôn ngữ (tiếng Indonesia cũng ghi «Login»). Form trống không có dòng đó — xem english_or.
_LINK_EN = re.compile(r"\blog\s?in\s?with\s?another\b")
_HTTP_ERR = re.compile(r"(?<![\w.])(400|401|403|404|408|429|500|502|503|504)(?![\w.])")      # mã lỗi đứng riêng trên trang lỗi của web


def _no_account(txt: str) -> str:
    """Bỏ các từ có «@» (email trong ô tài khoản) khỏi chữ màn hình: email có «login» / số không được tính là chữ của trang."""
    return " ".join(t for t in str(txt or "").split() if "@" not in t)


def konami_web(txt) -> bool:
    return WEB_HOST in str(txt or "").replace(" ", "")


def konami_form(txt) -> str:
    """Màn hình (chữ đã chuẩn hoá) có phải FORM đăng nhập KONAMI (ô tài khoản / ô mật khẩu trên tấm web KONAMI) không, và của ngôn ngữ nào — MỘT chỗ quyết
    định cho cả tool: "en" (có bằng chứng CHẮC — _LINK_EN) | "other" (form hiện mà không có bằng chứng đó) | "" (không phải form)."""
    t = _no_account(txt)
    if not konami_web(t) or not ("e-mailaddress" in t.replace(" ", "") or _PASS_LABEL.search(t)):
        return ""
    return "en" if _LINK_EN.search(t) else "other"


def english_or(lines: list) -> bool:
    """Form TRỐNG có dòng phân cách «OR» của trang tiếng Anh không: NGUYÊN một dòng chỉ có «OR» (bộ đọc có khi ra «0R»), thẳng cột và ngay dưới nút «Login» (đo trên
    ảnh thật: cùng x, thấp hơn đúng 113 px). Bằng chứng YẾU (hai chữ cái, một lần đọc) → chỉ dùng tạm tới trang mật khẩu, xem _note_language."""
    word = lambda ln: "".join(ch for ch in _flat_line(ln) if ch.isalnum())
    btns = [ln for ln in lines or [] if word(ln) == "login"]
    return any(word(o) in ("or", "0r") and 90 <= float(o["y"]) - float(b["y"]) <= 140 and abs(float(o["x"]) - float(b["x"])) <= 40 for o in lines or [] for b in btns)


def _flat_line(ln) -> str:
    return norm_text((ln or {}).get("text")).replace(" ", "")


def _left(ln) -> float:
    return float(ln.get("x") or 0) - float(ln.get("w") or 0) / 2


def account_field(lines: list) -> tuple:
    """Ô tài khoản của form KONAMI trên các dòng chữ: (dòng nhãn «… E-mail address» | None, chữ đang nằm TRONG ô — "" nếu ô trống). Chữ trong ô = dòng ngay dưới
    nhãn, thẳng mép trái với nhãn (đo trên ảnh thật: thấp hơn ~40 px, cùng mép trái)."""
    label = next((ln for ln in lines or [] if "e-mailaddress" in _flat_line(ln)), None)
    if label is None:
        return None, ""
    y, left = float(label["y"]), _left(label)
    head = next((ln for ln in lines if 15 < float(ln["y"]) - y < 75 and abs(_left(ln) - left) < 60 and sum(ch.isalnum() for ch in str(ln.get("text"))) >= 3), None)
    if head is None:
        return label, ""
    row = [ln for ln in lines if abs(float(ln["y"]) - float(head["y"])) < 15 and _left(ln) >= _left(head)]      # (bộ đọc tách email thành nhiều mảnh)
    return label, "".join(str(ln["text"]) for ln in sorted(row, key=_left))


def other_id_line(lines: list):
    """Dòng liên kết «đăng nhập bằng KONAMI ID khác» của form còn nhớ tài khoản, nhận theo CẤU TRÚC — tiếng nào cũng có chữ «KONAMI ID» và nằm ngay dưới ô tài
    khoản (đo trên ảnh thật tiếng Anh / Nhật / Indonesia, cả dạng có ô mật khẩu: tâm thấp hơn nhãn ô 117–120 px). Chặt hơn điều kiện CHẶN của form_problem vì
    dòng này sẽ bị BẤM: không lấy chữ trong ô (email có chữ «konami»), tiêu đề phía trên, dòng bản quyền, dòng ở xa; hai dòng cùng khớp → None."""
    label = account_field(lines)[0]
    if label is None:
        return None
    y = float(label["y"])
    hits = [ln for ln in lines if "konamlld" in _flat_line(ln).translate(_LOOKALIKE) and "@" not in str(ln.get("text"))
            and "entertainment" not in _flat_line(ln) and 75 <= float(ln["y"]) - y <= 200]
    return hits[0] if len(hits) == 1 else None


NOT_FORM = "không phải form đăng nhập KONAMI"


def form_problem(txt, lines: list, img=None, find=None, pics=()) -> str:
    """Trang KONAMI có phải form TRỐNG của «KONAMI ID khác» không — điều kiện để được gõ tài khoản của khách. "" nếu đúng, không thì lý do. Trang còn nhớ tài
    khoản trước (nhất là dạng có sẵn ô mật khẩu, ô email bị khoá) mà gõ tiếp là gửi mật khẩu khách mới vào TÀI KHOẢN KHÁCH CŨ.
    `find` / `pics`: hàm tìm ảnh + các hình mẫu của dòng «KONAMI ID khác» khai trong kịch bản."""
    label, value = account_field(lines)
    if not konami_web(_no_account(txt)) or label is None:
        return NOT_FORM + " (không thấy ô «E-mail address» trên trang konami.net)"
    if any(_PASS_LINE.match(norm_text(ln.get("text"))) for ln in lines):
        return "trang còn giữ tài khoản khác (đang có sẵn ô mật khẩu)"
    if value or any(_EMAIL_BIT.search(str(ln.get("text"))) for ln in lines):
        return "ô tài khoản đang điền sẵn một tài khoản khác"
    # dòng liên kết «… KONAMI ID …» dưới ô tài khoản (tiếng nào cũng có chữ «KONAMI ID» — bộ đọc ra «3IKONAMI IDT7Y»…); trừ dòng bản quyền cuối trang
    y = float(label["y"])
    if any("konami" in _flat_line(ln) and "entertainment" not in _flat_line(ln) and float(ln["y"]) > y + 15 for ln in lines) \
            or any(img is not None and find is not None and find(p[0], img, p[1], p[2])[0] for p in pics):
        return "trang còn dòng «đăng nhập bằng KONAMI ID khác» (đang giữ tài khoản khác)"
    return ""


_LOOKALIKE = str.maketrans({"0": "o", "1": "l", "i": "l", "|": "l", "!": "l"})


def same_account(seen, typed) -> bool:
    """Chữ đọc trong ô tài khoản (`seen`) có phải tài khoản vừa gõ (`typed`) không, chịu được sai lệch của bộ đọc: bỏ hoa thường / khoảng trắng / dấu «. - _»,
    coi 0=O và 1=I=l là một (đo trên 48 email dựng thử: mọi sai lệch đều thuộc hai loại này); còn lại cho phép ĐÚNG MỘT ký tự bị đọc nhầm, không phải chữ
    số thành chữ số khác («khach1» ≠ «khach2»), không thừa / thiếu ký tự (thiếu = gõ hụt)."""
    def canon(s):
        return re.sub(r"[\s.\-_]", "", norm_text(s)).translate(_LOOKALIKE)
    a, b = canon(seen), canon(typed)
    if not b or len(a) != len(b):
        return False
    diff = [(x, y) for x, y in zip(a, b) if x != y]
    # (sau khi quy về cùng loại, «l» / «o» có thể là chữ số 1 / 0 → cũng coi là chữ số khi đứng đối diện một chữ số)
    digit = lambda ch: ch.isdigit() or ch in "lo"
    return not diff or (len(diff) == 1 and len(b) >= 8 and not (digit(diff[0][0]) and digit(diff[0][1])))


def typed_marks(img, lines: list) -> int | None:
    """Số dấu chấm / ký tự đang nằm trong Ô MẬT KHẨU (đếm vết mực sẫm ngay dưới nhãn «Password», bỏ con trỏ nhập màu xanh); None = không tìm được ô."""
    import numpy as np
    label = next((ln for ln in lines or [] if _PASS_LINE.match(norm_text(ln.get("text")))), None)
    if label is None or getattr(img, "ndim", 0) != 3:
        return None
    s = img.shape[0] / 750.0
    x0, y0 = max(0, int(_left(label) - 6 * s)), int(float(label["y"]) + 18 * s)
    box = img[y0:y0 + int(42 * s), x0:x0 + int(760 * s)].astype(int)
    if not box.size:
        return None
    ink = ((box.max(axis=2) < 140) & (box.max(axis=2) - box.min(axis=2) < 60)).astype(np.uint8)
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    return sum(1 for x, y, w, h, area in stats[1:] if area >= 12 * s and 3 * s <= w <= 34 * s and 3 * s <= h <= 34 * s)


def same_pass_form(img, base, lines: list, marks: int, bottom=None) -> bool:
    """Trang có còn Y NGUYÊN form mật khẩu như lúc chưa gửi (`base` = ảnh ngay trước khi nhấn Enter, `lines` / `marks` = dòng chữ + số ký tự trong ô của ảnh
    đó) không: ô mật khẩu còn đủ ký tự, thân form không đổi, thanh địa chỉ của Safari không đổi (đang tải: nút ↻ thành ✕ + vạch tiến trình ở mép dưới thanh).
    Chỉ True mới được coi là «form CHƯA đi»; mọi thay đổi → False. `bottom`: chỉ so thân form tới hàng này (nút đổi màu khi con trỏ tới). Không đọc chữ."""
    if getattr(img, "ndim", 0) != 3 or getattr(base, "shape", None) != img.shape:
        return False
    n = typed_marks(img, lines)
    if not n or abs(n - marks) > 1:                      # (±1: ký tự cuối iOS hiện rõ một lúc rồi mới thành dấu chấm)
        return False
    H, W = img.shape[:2]
    diff = cv2.absdiff(img, base).max(axis=2) > 25
    part = lambda y0, y1, x0, x1: float(diff[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)].mean())
    end = min(0.86, max(0.2, float(bottom) / H)) if bottom is not None else 0.86      # (dưới nữa là thanh phụ bàn phím; mép phải là nút trò chuyện)
    return part(0.125, end, 0.16, 0.845) <= 0.02 and part(0.015, 0.1, 0.775, 0.84) <= 0.02 and part(0.098, 0.124, 0.0, 0.5) <= 0.02


def send_button(img, below: float):
    """NÚT GỬI của form KONAMI nhận theo cấu trúc: khối ĐỎ chạy gần hết bề ngang form, gần nhất phía dưới hàng `below` (nhãn ô nhập) → (cx, cy, h) | None. Đo trên
    ảnh thật 1334×750: nút cao 90–92 px, màu (166, 33, 34); nút bị mép màn hình / thanh bàn phím cắt mất một phần → không nhận."""
    if getattr(img, "ndim", 0) != 3:
        return None
    H, W = img.shape[:2]
    a = img[:, int(0.16 * W):int(0.84 * W)].astype(int)
    b, g, r = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    rows = ((r >= 140) & (r <= 200) & (g <= 75) & (b <= 80)).mean(axis=1) > 0.6
    y = max(0, int(below))
    while y < H:
        if not rows[y]:
            y += 1
            continue
        top = y
        while y < H and rows[y]:
            y += 1
        if y - top > 0.03 * H:                           # khối đỏ ĐẦU TIÊN (viền / vạch mỏng không tính): không đúng cỡ nút → không nhận, KHÔNG lấy khối dưới (nút khác)
            return (W // 2, (top + y) // 2, y - top) if 0.09 * H <= y - top <= 0.16 * H else None
    return None


def otp_boxes(img) -> list:
    """Hàng Ô NHẬP MÃ của trang xác minh KONAMI: đúng 6 khung chữ nhật cùng cỡ, thẳng hàng, cách đều → [(cx, cy, w, h)] từ trái sang; không có → [].
    Không phụ thuộc ngôn ngữ, ô trống hay đã có số, trang ở đầu hay đang cuộn. Đo trên ảnh thật 1334×750: thấy ở 7/7 ảnh trang mã (bản tiếng Anh; ô ~104×110),
    không ảnh nào khác (đăng nhập, mật khẩu, trang lỗi, game) bị nhận nhầm."""
    import numpy as np
    if getattr(img, "ndim", 0) != 3:
        return []
    H, W = img.shape[:2]
    edges = cv2.dilate(cv2.Canny(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), 8, 24), np.ones((3, 3), np.uint8))
    found = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)[-2]
    rects = []
    for c in found:
        x, y, w, h = cv2.boundingRect(c)
        if 0.04 * W <= w <= 0.13 * W and 0.5 * w <= h <= 1.6 * w and y > 0.12 * H and cv2.contourArea(c) >= 0.8 * w * h \
                and not any(abs(x - a) < 12 and abs(y - b) < 12 for a, b, _, _ in rects):       # viền trong / ngoài của cùng một ô
            rects.append((x, y, w, h))
    for r in rects:
        row = sorted(q for q in rects if abs(q[1] - r[1]) <= 8 and abs(q[2] - r[2]) <= 10 and abs(q[3] - r[3]) <= 10)
        gaps = [b[0] - a[0] for a, b in zip(row, row[1:])]
        if len(row) == OTP_BOXES and max(gaps) - min(gaps) <= 10 and min(gaps) >= r[2]:
            return [(x + w // 2, y + h // 2, w, h) for x, y, w, h in row]
    return []


OTP_BOXES = 6                    # số ô của trang mã KONAMI


def boxes_red(img, boxes) -> bool:
    """Viền các ô mã đang ĐỎ = trang báo MÃ SAI (đo trên ảnh thật: mã sai 6/6 ô viền đỏ, trang mã bình thường 0/6)."""
    import numpy as np
    x = img.astype(int)
    red = x[:, :, 2] - np.maximum(x[:, :, 0], x[:, :, 1])
    n = 0
    for cx, cy, w, h in boxes:
        l, t, dy, dx = cx - w // 2, cy - h // 2, h // 7, w // 7
        side, top = red[cy - dy:cy + dy, max(0, l - 5):l + 6], red[max(0, t - 5):t + 6, cx - dx:cx + dx]
        n += bool(side.size and top.size and min(np.median(side.max(1)), np.median(top.max(0))) > 50)
    return bool(boxes) and n >= len(boxes) - 1


def boxes_ink(img, boxes) -> list:
    """Từng ô mã có CHỮ SỐ bên trong không → [bool]. Đếm điểm TỐI ở vùng giữa ô (±0,32 bề ngang / cao) — không cần đọc ra số nào. Tối = CẢ BA kênh màu < 90:
    vạch con trỏ nhập (xanh dương) nằm giữa ô trống không bị tính. Đo trên ảnh thật 1334×750: ô có số 0,050–0,053, ô trống (kể cả ô đang có con trỏ) 0,0 («7»); chữ
    Arial / Segoe UI cùng cỡ, dán vào chính ảnh đó: mảnh nhất là số «1», 0,02–0,05."""
    out = []
    for cx, cy, w, h in boxes:
        dx, dy = int(0.32 * w), int(0.32 * h)
        c = img[max(0, cy - dy):cy + dy + 1, max(0, cx - dx):cx + dx + 1]
        out.append(bool(c.size) and float((c.max(axis=2) < 90).mean()) > 0.006)
    return out


def boxes_covered(img, boxes) -> bool:
    """Có ô mã nào đang bị CHE (con trỏ chuột của AssistiveTouch: đĩa xám + vòng xanh lá phủ ~40% vùng giữa ô)? Ô có số + vạch con trỏ nhập chỉ ≤ ~18% điểm không trắng."""
    for cx, cy, w, h in boxes:
        dx, dy = int(0.32 * w), int(0.32 * h)
        c = img[max(0, cy - dy):cy + dy + 1, max(0, cx - dx):cx + dx + 1]
        if c.size and float((c.min(axis=2) < 200).mean()) > 0.25:
            return True
    return False


def error_box(img) -> bool:
    """Trang KONAMI đang hiện HỘP BÁO LỖI: khối nền hồng nhạt chạy gần hết bề ngang khung form, cao ≥ 5% ảnh. Không phụ thuộc ngôn ngữ, chỗ cuộn hay bàn phím
    (khác «trang có đổi»: bàn phím đóng / trang trượt cũng làm trang đổi). Đo trên ảnh thật 1334×750: trang «ログイン出来ません…» (sai mật khẩu, 2026-12-23)
    135 hàng điểm ảnh nền hồng; mọi trang đăng nhập / mật khẩu / mã / trang lỗi khác ≤ 5 hàng (riêng trang hết phiên cũng có hộp này, nhưng không có form)."""
    if getattr(img, "ndim", 0) != 3:
        return False
    H, W = img.shape[:2]
    a = img[int(0.12 * H):int(0.86 * H), int(0.16 * W):int(0.84 * W)].astype(int)
    b, g, r = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    pink = (r >= 225) & (g >= 180) & (r - g >= 12) & (r - g <= 60) & (abs(g - b) <= 14)
    return int((pink.mean(axis=1) > 0.5).sum()) >= 0.05 * H


def wait_rules(nav, rules: list, whens: list, timeout: float, abort=None, interval: float = 1.0, seen: list | None = None):
    """Chụp màn + OCR lặp lại tới khi khớp 1 trong `whens` (xét theo THỨ TỰ ưu tiên đưa vào).
    Trả (when, luật) hoặc (None, None) khi hết giờ. `seen`: danh sách nhận [chữ, ảnh] của lần nhìn cuối (bên gọi khỏi nhìn lại)."""
    end = time.time() + timeout
    while True:
        if abort and abort():
            raise stepexec.Aborted()
        img = None
        try:
            if seen is None:
                txt = stepexec._screen_text(nav)
            else:
                img = nav.e.screenshot()
                txt = norm_text(nav.e.read_text(img))
        except Exception:
            txt = ""                      # chụp/OCR lỗi tạm thời → thử lại tới hết giờ
        if seen is not None:
            seen[:] = [txt, img]
        for w in whens:
            r = match_rule(txt, rules, w)
            if r:
                return w, r
        if time.time() >= end:
            return None, None
        stepexec._sleep(interval, abort)


def shot_jpeg(nav):
    """Ảnh màn hình hiện tại dạng JPEG (nhẹ hơn PNG nhiều lần) hoặc None nếu không chụp được."""
    try:
        ok, buf = cv2.imencode(".jpg", nav.e.screenshot(), [cv2.IMWRITE_JPEG_QUALITY, 85])
        return buf.tobytes() if ok else None
    except Exception:
        return None


# lý do của preflight khi board + Bluetooth tốt mà KHÔNG chụp được màn hình (iPhone có thể đã mất khỏi USB — runner thử gỡ: usbheal)
NO_SHOT = "không chụp được màn hình (kiểm tra cáp USB / Developer Mode / DDI)"


class PortLost(str):
    """Lý do của preflight khi CỔNG SERIAL hỏng (đọc / ghi ném lỗi — hands.PORT_ERRORS), khác với board im mà cổng còn tốt. Là chuỗi như mọi lý do khác;
    `error` = câu lỗi gốc. Runner dựa vào kiểu này để mở lại cổng lúc máy rảnh."""
    error = ""


def preflight(nav):
    """Máy có sẵn sàng nhận đơn không? Trả None nếu ổn, hoặc lý do (chuỗi; cổng serial hỏng → PortLost)."""
    ok, heard = False, False
    for _ in range(3):                    # phản hồi status đầu tiên đôi khi còn là giá trị cũ
        try:
            r = str(nav.h.send("status") or "")
        except Exception as e:            # cổng serial hỏng / board đã rút
            why = "board ESP32 không trả lời — cổng serial lỗi (%s)" % e
            if isinstance(e, PORT_ERRORS):
                why = PortLost(why)
                why.error = str(e)
            return why
        heard = heard or bool(r)
        if "ble=connected" in r:
            ok = True
            break
        time.sleep(0.4)
    if not ok:
        return "Bluetooth chưa nối với iPhone" if heard else "board ESP32 không trả lời (kiểm tra cáp USB / nguồn của board)"
    try:
        nav.e.screenshot()
    except Exception:
        return NO_SHOT
    return None


def validate(pool: dict, steps: dict) -> list:
    """Pool + các bước đã ĐỦ để máy tự chạy đơn chưa? Trả danh sách điều còn thiếu (rỗng = đủ).
    Thiếu thì máy không nhận đơn — thà đứng yên còn hơn chạy mà không phân biệt được «đã nạp» với
    «chưa nạp», hay «đang đăng nhập tài khoản khách này» với «tài khoản khách trước»."""
    out = ["thiếu luật «%s»" % label for label in missing_rules(pool)]
    for ph in REQUIRED_PHASES:
        if not steps.get(ph):
            out.append("chưa có bước «%s»" % PHASE_LABEL[ph])
    return out + money_problems(steps) + store_problems(pool, steps)


def store_anchors(plist) -> list:
    """[(bước, chữ neo)] của mọi chỗ trong `plist` sẽ chụp ảnh loại `store` — ĐÚNG quy tắc của stepexec.evidence: bước «nếu thấy…» có `cases` thì xét từng
    trường hợp, loại ảnh = `shot` của trường hợp, không khai thì THỪA HƯỞNG `shot` của bước; các bước khác: `shot` + chữ của chính bước."""
    kind = lambda d: str(d.get("shot") or "").strip().lower()
    out = []
    for st in plist if isinstance(plist, (list, tuple)) else []:
        if not isinstance(st, dict):
            continue
        cases = st.get("cases") if st.get("type") == "tap_if" and isinstance(st.get("cases"), list) else None
        if cases:
            out += [(st, str(c.get("text") or "")) for c in cases if isinstance(c, dict) and (kind(c) or kind(st)) == "store"]
        elif kind(st) == "store":
            out.append((st, str(st.get("text") or "")))
    return out


def store_problems(pool: dict, steps: dict) -> list:
    """Kịch bản khai ảnh `store` (hộp xác nhận mua của Apple) NGOÀI chặng mua, hoặc ở chặng mua mà KHÔNG nhận ra được hộp đó → máy không nhận đơn. Ảnh này là BẰNG CHỨNG đã trả tiền
    (JobFlow._buy_one chỉ tính «đã mua» khi đã thấy hộp Apple): neo sai thì bộ lọc đó tắt mà không ai biết. Không phân biệt được với chữ «nạp thành
    công» của game = màn chỉ có chữ của game mà khớp chữ neo, hoặc màn chỉ có chữ neo mà khớp luật của game (cùng phép so text_has như lúc chạy)."""
    rules = [r for r in (pool or {}).get("rules") or [] if isinstance(r, dict)]
    if "purchase_success" in BUILTIN_RULES:
        rules = rules + [{"when": "purchase_success", "value": BUILTIN_RULES["purchase_success"]}]
    game = [a for r in rules if r.get("when") == "purchase_success" for a in stepexec.alternatives(str(r.get("value") or ""))]
    fix = "Sửa: ảnh hộp của game dùng loại `bill`; `store` chỉ neo vào chữ hộp xác nhận của Apple (vd «You're all set»)"
    out = []
    for ph, plist in (steps or {}).items():
        if ph == "purchase":
            continue
        for st, text in store_anchors(plist):
            out.append("chặng «%s», bước «%s»: ảnh `store` (neo «%s») khai NGOÀI chặng «%s» — ảnh này là bằng chứng Apple đã trừ tiền, khai ở chặng khác thì "
                       "tool không đòi được hộp xác nhận của Apple lúc mua. Sửa: chuyển ảnh `store` vào bước / trường hợp thấy hộp «You're all set» ở chặng «%s», "
                       "hoặc đổi sang loại ảnh khác (vd `game`; ở «%s» thì `bill`)"
                       % (PHASE_LABEL.get(ph, ph), stepexec.said(st, {}), text, PHASE_LABEL["purchase"], PHASE_LABEL["purchase"], PHASE_LABEL["after"]))
    for st, text in store_anchors((steps or {}).get("purchase")):
        where = "chặng «%s», bước «%s»: ảnh `store` neo vào chữ «%s»" % (PHASE_LABEL["purchase"], stepexec.said(st, {}), text)
        if stepexec.PLACEHOLDER.search(text) or not stepexec.success_anchor(text):
            out.append("%s — không phải chữ cố định của màn mua thành công nên không nhận ra được hộp Apple. %s" % (where, fix))
            continue
        same = next(((a, g) for a in stepexec.alternatives(text) for g in game if text_has(norm_text(g), a) or text_has(norm_text(a), g)), None)
        if same:
            out.append("%s — «%s» không phân biệt được với chữ «nạp thành công» của GAME (luật của pool: «%s»), game báo xong sẽ bị nhận nhầm là Apple đã "
                       "trừ tiền. %s" % (where, same[0], same[1], fix))
    return out


# Trước bước MỐC TIỀN (`money: true`) chỉ được: bước BẤM Ô GÓI (bấm chữ có {{package.ocr_text}} — mở bảng mua, không tự trả tiền) và các
# bước chỉ nhìn / lướt (chờ, chờ chữ, kiểm chữ, vuốt). MỌI cú chạm khác (bấm chữ khác — vd «Purchase» kiểu cũ, bấm vùng ảnh, bấm toạ độ / giữ,
# phím, gõ, «nếu thấy … thì bấm») trước mốc → kịch bản sai, máy không nhận đơn: lỗi trước mốc được báo «thất bại» thường (nhân viên nạp tay)
# — một cú chạm trả tiền đứng trước mốc là nạp hai lần.
MONEY_PRE_TYPES = ("swipe", "wait", "wait_text", "assert_text")


def _card_step(st) -> bool:
    """Bước bấm Ô GÓI của chặng mua: «bấm vào chữ» mà chữ cần bấm ĐÚNG LÀ {{package.ocr_text}} (mọi cách viết «|» đều là biến đó — «…|Buy»
    là thêm một nút trả tiền trước mốc, không phải bước ô gói)."""
    alts = [a.strip() for a in str(st.get("text") or "").split("|")]
    return (st.get("type") == "tap_text" and not stepexec.is_sheet(st)
            and all(re.fullmatch(r"\{\{\s*package\.ocr_text\s*\}\}", a) for a in alts))


def money_problems(steps: dict) -> list:
    """Lỗi khai MỐC TIỀN của kịch bản nhận đơn: chỉ ở chặng mua, tối đa MỘT bước, trước nó chỉ các bước MONEY_PRE_TYPES."""
    out = []
    for ph, lst in (steps or {}).items():
        marks = [i for i, st in enumerate(lst or []) if isinstance(st, dict) and st.get("money") is True]
        if not marks:
            continue
        if ph != "purchase":
            out.append("bước «mốc tiền» chỉ dùng được ở chặng «%s» (đang ở «%s»)" % (PHASE_LABEL["purchase"], PHASE_LABEL.get(ph, ph)))
        elif len(marks) > 1:
            out.append("chặng «%s» có %d bước «mốc tiền» — chỉ được một" % (PHASE_LABEL["purchase"], len(marks)))
        else:
            m = marks[0]
            bad = [st for st in lst[:m] if not isinstance(st, dict) or not (st.get("type") in MONEY_PRE_TYPES or _card_step(st))]
            if bad:
                out.append("trước bước «mốc tiền» chỉ được bước bấm ô gói ({{package.ocr_text}}) và chờ / kiểm chữ / vuốt — đang có bước «%s»"
                           % (stepexec.said(bad[0], {}) if isinstance(bad[0], dict) else "?"))
            if lst[m].get("optional"):
                # bước mốc «bỏ qua nếu lỗi»: hỏng trước mốc mà các bước sau vẫn chạy như CHƯA tới mốc → cú bấm trả tiền phía sau bị coi là «chưa
                # chạm tiền» → lỗi báo «thất bại» thường
                out.append("bước «mốc tiền» không được «bỏ qua nếu lỗi»")
            if any(stepexec.is_sheet(st) for i, st in enumerate(lst) if i != m and isinstance(st, dict)):
                # bước bảng mua (bấm «Purchase» — có thể là cú mua) khác bước mốc: đứng TRƯỚC mốc thì cú bấm không được tính là đã chạm tiền;
                # đứng SAU thì không có lần kiểm «không có bảng» nào trước nó (mua hai lần trong một lượt)
                out.append("kịch bản khai mốc tiền thì bước bấm nút bảng mua (`sheet`) phải là CHÍNH bước «mốc tiền» (một bước duy nhất)")
    return out


def missing_rules(pool: dict) -> list:
    """Tên các luật bắt buộc mà pool chưa có (luật đặt ở pool trên web nạp; bước thì soạn trong kịch bản nhận đơn ở tool)."""
    have = {r.get("when") for r in (pool.get("rules") or []) if str(r.get("value") or "").strip()}
    return [label for when, label in REQUIRED_RULES.items() if when not in have]


def _is_credential(st: dict) -> bool:
    """Bước gõ có dùng {{biến}} (tài khoản, mật khẩu…) — khác với gõ chữ cố định như tên app trong Spotlight."""
    return st.get("type") == "type" and bool(stepexec.PLACEHOLDER.search(str(st.get("text") or "")))


def open_prefix(login: list) -> list:
    """«Đoạn mở game» của danh sách đăng nhập: các bước ĐẦU chỉ mở/chờ, chưa bấm vào đâu và chưa gõ gì của
    khách (mở app, tổ hợp phím, gõ chữ cố định, phím, chờ…). Dừng ở bước bấm đầu tiên hoặc bước gõ {{biến}}.
    Chạy lại đoạn này bao nhiêu lần cũng không làm game đổi trạng thái đăng nhập.
    Ngoại lệ có chủ ý: bước «nếu thấy chữ … thì bấm» (tap_if) VẪN thuộc đoạn mở game — nó dùng để dọn thứ chắn màn hình ngay sau khi
    mở app (hộp thoại Game Center, thông báo…); không dọn thì bước kiểm «game chưa đăng nhập» không nhìn thấy gì và máy không nhận đơn.
    Đừng dùng nó để bấm vào thứ đụng tới tài khoản của khách."""
    out = []
    for st in login or []:
        t = st.get("type")
        if t in ("tap", "tap_text", "tap_image", "hold", "hold_text", "swipe") or _is_credential(st):
            break
        out.append(st)
    return out


def credential_gate(login: list) -> int:
    """Chỉ số bước mà TRƯỚC khi chạy nó phải thấy màn hình chưa đăng nhập: bước gõ {{biến}} đầu tiên.
    Danh sách không gõ tài khoản (đăng nhập bằng cách bấm) thì chặn ngay sau đoạn mở game."""
    for i, st in enumerate(login or []):
        if _is_credential(st):
            return i
    return min(len(open_prefix(login)), max(len(login or []) - 1, 0))


def guard_step(login: list, gate: int) -> int | None:
    """Chỉ số BƯỚC CHỐT của đoạn đăng nhập: bước chờ / kiểm chữ (`wait_text` / `assert_text`) CUỐI CÙNG trước điểm chặn `gate` — vd
    «E-mail address» + konami.net của eFootball (màn hình phải là form đăng nhập KONAMI). None nếu không có. Các bước chờ chữ sớm hơn (vd «E-mail
    address» khi trang đang tải) hỏng thì là lỗi thường (tải chậm), không phải dấu hiệu trang khác kịch bản."""
    for i in range(min(gate, len(login or [])) - 1, -1, -1):
        st = login[i]
        if isinstance(st, dict) and st.get("type") in ("wait_text", "assert_text"):
            return i
    return None


def switch_login(login: list) -> int | None:
    """Kịch bản dùng «Data Transfer» (eFootball đổi tài khoản): chỉ số bước bấm «Data Transfer» trong đoạn đăng nhập (trước lúc gõ
    tài khoản); None nếu không có (kịch bản kiểu cũ: đăng xuất → màn hình đăng nhập hiện sẵn)."""
    for i, st in enumerate(login or []):
        if not isinstance(st, dict):
            continue
        if _is_credential(st):
            return None
        if st.get("type") == "tap_text":
            for a in stepexec.alternatives(str(st.get("text") or "")):
                if stepexec.norm_text(a) in ("data transfer", "transfer data"):
                    return i
    return None


def session_probe(nav, steps: dict, rules: list, timeout: float, abort=None, allow_rules=True) -> str:
    """Game đang ở trạng thái nào: "out" (chắc chắn chưa ai đăng nhập) | "in" (đang đăng nhập) |
    "unknown" (không nhận ra màn hình). Chỉ chạy «đoạn mở game» (xem open_prefix) rồi đọc màn hình —
    không gõ gì của khách. Thứ được bấm: hộp thoại chắn màn hình mà bước «nếu thấy chữ … thì bấm» trong đoạn đó dọn đi, và «luật luôn bật»
    của kịch bản (vd game đòi cập nhật) — luật CHỈ khi `allow_rules` (máy không mang trạng thái chờ kiểm tra) VÀ màn hình không khớp luật
    «đăng nhập thành công» của pool (game có thể còn ở tài khoản của khách — sau đơn, sau lần đăng xuất hỏng). Bước có ảnh mẫu được làm lại
    sau khi luật làm thì kiểm lại ảnh mẫu (có thể tới bộ xử lý màn hình lạ). Bước chờ/kiểm chữ trong đoạn đó hỏng thì bỏ qua (khi game
    đang đăng nhập sẵn thì màn hình chờ của nó khác)."""
    prefix = open_prefix(steps.get("login") or [])
    stepexec.watch_phase(nav, "Kiểm game trước khi nhận đơn", len(prefix))
    guard = login_guard(rules)
    with stepexec.rules_on(nav, guard=guard) if allow_rules else contextlib.nullcontext():
        for st in prefix:
            nav.rules_used = 0
            nav._ai_watch = None
            ok, why, acted = stepexec.exec_step(nav, st, {}, abort)
            if not ok:
                ok, why, acted, _ = stepexec.retry_with_rules(nav, st, {}, abort, ok, why, acted)
            if not ok and st.get("type") not in ("wait_text", "assert_text") and not st.get("optional"):
                return "unknown"
    stepexec.park(nav)
    w, _ = wait_rules(nav, rules, ["login_success", "logged_out"], timeout, abort)
    return {"login_success": "in", "logged_out": "out"}.get(w, "unknown")


# ====================== kết quả 1 đơn ======================
class Outcome:
    def __init__(self, result, message: str = "", items: list | None = None, fault: bool = False, halt: bool = False,
                 session: str = "unknown", setup: bool = False, reason: str = "", paused: str = "", stale: bool = False,
                 unsure: str = "", unlogged: bool = False, held: str = "", ended: str = ""):
        # «kẹt sau đăng nhập» (FARM-TOOL.md §4.3): `held` = job ĐANG TREO trên web (nhãn bước lỗi) mà máy dừng (người vận hành bấm Dừng / tắt app)
        # — không kết quả, không đăng xuất, sổ đơn giữ phase «holding» để lần chạy sau nhận lại job treo; `ended` = quản trị đã kết thúc job đang
        # treo trên web (trạng thái job: done / failed / …) — không kết quả để báo, máy chạy bước kết thúc (đăng xuất) rồi nhận đơn mới
        self.held = held
        self.ended = ended
        # "done" | "failed" | "review" | None (gateway đã đóng đơn / đã tạm dừng chờ khách / lần chạy cũ / sổ đơn không ghi được → không báo)
        self.result = result
        # mã lý do gửi KÈM kết quả cho web nạp (không phải lời cho người): «login_refused» (chỉ với failed) — web huỷ đơn + hoàn tiền
        self.reason = reason
        # job đã được web nạp NHẬN tạm dừng chờ khách — lý do otp_timeout | otp_limit | bad_login; "" = không. Không báo gì thêm cho job đó
        self.paused = paused
        self.stale = stale            # True = web nạp trả «stale_run»: job đã sang lần chạy khác — bỏ, không báo gì thêm
        # đã GỬI tạm dừng chờ khách (lý do otp_timeout | otp_limit | bad_login) mà không biết web đã nhận hay chưa (lỗi tạm mãi, hỏi trạng thái
        # job cũng không được, hoặc người vận hành bấm Dừng giữa lúc gửi lại): không báo gì thêm cho job đó, máy dừng chờ người kiểm
        self.unsure = unsure
        # True = sổ đơn (Journal) KHÔNG ghi được kết quả của đơn (tệp bị khoá / đầy đĩa…) nên kết quả CHƯA gửi web nạp (giữ thứ tự «ghi sổ rồi
        # mới gửi»): đơn có thể đã mua mà web chưa biết — KHÔNG phải «web đã đóng đơn»; máy dừng giữ, người vận hành đối soát đơn đó
        self.unlogged = unlogged
        self.message = message
        self.items = items or []
        self.fault = fault            # True = lỗi phía tool/máy (không phải do tài khoản của khách)
        self.halt = halt              # True = máy phải DỪNG chờ người kiểm tra (không nhận đơn tiếp)
        # True = máy phải DỪNG ngay vì trang hiện ra khác kịch bản ở bước chốt trước khi gõ tài khoản (không phải form đăng nhập KONAMI) — CHƯA gõ gì
        # của khách nên KHÔNG giữ màn hình chờ đối soát (giữ thì khoá luôn nút «Setup»): người vận hành xem máy rồi Chạy lại. (Ngôn ngữ của trang
        # KHÔNG phải lý do nữa: trang đi theo tài khoản vừa chuyển dữ liệu, «Setup» không đổi được — xem konami_form.)
        self.setup = setup
        # phiên đăng nhập trong game SAU đơn này: "none" chắc chắn chưa đăng nhập (vd sai mật khẩu)
        # · "in" đang đăng nhập · "unknown" không chắc → bước đăng xuất phải chạy được, không thì dừng máy
        self.session = session

    def to_dict(self) -> dict:
        d = {"result": self.result, "message": self.message, "items": self.items, "fault": self.fault,
             "halt": self.halt, "session": self.session, "setup": self.setup}
        # trường mới chỉ ghi khi có (sổ đơn / lịch sử của đơn thường giữ y dạng cũ)
        if self.reason:
            d["reason"] = self.reason
        if self.paused:
            d["paused"] = self.paused
        if self.stale:
            d["stale"] = True
        if self.unsure:
            d["pause_unsure"] = self.unsure
        if self.unlogged:
            d["unlogged"] = True
        if self.held:
            d["held"] = self.held
        if self.ended:
            d["hold_ended"] = self.ended
        return d

    @staticmethod
    def from_dict(d: dict) -> "Outcome":
        return Outcome(d.get("result"), d.get("message") or "", d.get("items") or [], bool(d.get("fault")),
                       bool(d.get("halt")), d.get("session") or "unknown", bool(d.get("setup")),
                       str(d.get("reason") or ""), str(d.get("paused") or ""), bool(d.get("stale")), str(d.get("pause_unsure") or ""),
                       bool(d.get("unlogged")), str(d.get("held") or ""), str(d.get("hold_ended") or ""))


CUT_ITEM = "đơn bị ngắt giữa lúc mua — chưa rõ gói này đã mua chưa"


def cut_outcome(why: str, proof=None) -> Outcome:
    """Lời «đối soát» của đơn bị ngắt GIỮA LÚC MUA, dựng từ bằng chứng đã nằm trong sổ (JobFlow._prove; None / sai dạng = không có gì): đã mua mấy gói, gói nào, gói đang mua dở thì
    Apple / game đã nói gì. Hai câu bằng chứng giữ đúng chữ như khi đơn không bị ngắt (web + Runner._paid_proof nhận ra chúng)."""
    p = proof if isinstance(proof, dict) else {}
    items = [dict(x) for x in p.get("items") or [] if isinstance(x, dict)] if isinstance(p.get("items"), list) else []
    for x in items:
        if x.get("status") not in ("done", "unavailable"):
            x.update(status="failed", message=CUT_ITEM)
    got = sum(int(x.get("qty_done") or 0) for x in items)
    if got:
        why += ". Đã mua chắc %d/%d gói (%s)" % (got, int(p.get("total") or got), str(p.get("got") or "")[:120])
    said = {APPLE_SAID: JobFlow.STORE_SAID % "", GAME_SAID: JobFlow.NO_STORE}.get(p.get("said"))
    if said:
        why += ". Gói «%s»: %s" % (str(p.get("name") or "?")[:60], said.strip())
    return Outcome("review", why, items)


def ident_problem(pool: dict, steps: dict, scan_all: bool = False) -> str:
    """Lý do tool KHÔNG áp được nhận diện gói thêm (chữ phụ / quét hết) với pool + kịch bản này; "" = áp được. Cần: luật «card_marker»
    của pool có chữ, và bước bấm gói trong «Mua» tìm theo Ô (bấm chữ {{package.ocr_text}} kèm chữ giá đi kèm hoặc lướt danh sách)."""
    if not any(r.get("when") == "card_marker" and str(r.get("value") or "").strip() for r in (pool or {}).get("rules") or []):
        return "pool chưa khai dòng mốc của ô gói (luật «card_marker»)"
    for st in (steps or {}).get("purchase") or []:
        if st.get("type") == "tap_text" and stepexec.uses_var(st.get("text"), "package.ocr_text"):
            if scan_all and not str(st.get("scroll") or "").strip():
                return "gói bật «quét hết danh sách» mà bước bấm gói trong «Mua» không có «lướt danh sách»"
            if str(st.get("near") or "").strip() or str(st.get("scroll") or "").strip():
                return ""
            return "bước bấm gói trong «Mua» không tìm theo ô (cần «chữ giá» đi kèm hoặc «lướt danh sách»)"
    return "kịch bản không có bước bấm chữ {{package.ocr_text}} trong «Mua»"


def _manual_door(fn):
    """(bọc JobFlow._hold / _hold_rejoin — suốt lúc treo, JobFlow không gửi lệnh nào xuống máy) mở cửa thao tác tay của người vận hành
    (runner.HoldRequests; Runner.manual_begin còn đòi web đã xác nhận treo); ra khỏi lúc treo (chạy tiếp / kết thúc / lỗi) thì đóng cửa và CHỜ
    thao tác đang dở xong. Thao tác tay không đổi trạng thái treo, không gọi web."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        door = lambda what: getattr(self.hold_request, what, lambda: None)()
        door("open")
        try:
            return fn(self, *a, **k)
        finally:
            door("close")
    return run


class JobFlow:
    """Chạy trọn 1 đơn. `run()` luôn trả Outcome, không ném lỗi ra ngoài."""

    # Giá trị mặc định của phần «chờ khách» = web bản cũ (không tính năng, không lần chạy) — __init__ đặt lại theo đơn
    features = frozenset()
    device = None
    run_no = None
    reached_nav = False
    _marked = risky = False
    bought = 0

    def __init__(self, nav, gw, job: dict, pool: dict, steps: dict, opts: dict | None = None,
                 status=None, log=None, abort=None, on_purchase_start=None, apple=None, device: str | None = None, features=None,
                 hold_resume=None, on_hold=None, hold_request=None, hold_stop=None, on_proof=None):
        self.nav, self.gw, self.job, self.pool, self.steps = nav, gw, job, pool, steps
        self.on_proof = on_proof      # (bằng chứng tiền) → None: ghi xuống sổ đơn ngay lúc biết (_prove); ném lỗi = chưa ghi được
        # «kẹt sau đăng nhập» (FARM-TOOL.md §4.3) — xem _after_login / _hold:
        #   hold_resume  bản ghi treo (sổ đơn, hoặc dựng từ `job.hold` của web) khi tool nhận LẠI job đang treo (khởi động lại / Chạy lại): KHÔNG
        #                đăng nhập lại, vào thẳng vòng chờ lệnh;
        #   on_hold      (bản ghi | None) → None: lưu / xoá bản ghi treo (sổ đơn của máy — bền qua lần khởi động lại) + hiện ở app;
        #   hold_request () → nhãn bước người vận hành vừa bấm «Tiếp tục từ bước…» trên app (lấy ra một lần) | None;
        #   hold_stop    () → True khi người vận hành bấm Dừng (dừng êm): rời vòng chờ, job VẪN treo trên web, máy giữ tài khoản khách.
        self.hold_resume = dict(hold_resume) if isinstance(hold_resume, dict) else None
        self.on_hold, self.hold_request, self.hold_stop = on_hold, hold_request, hold_stop
        # lỗi của MÁY (Apple ID không trả được) làm đơn này treo: quản trị kết thúc đơn treo rồi thì máy DỪNG như trước (đơn kế tiếp cũng sẽ kẹt đúng
        # chỗ đó, mỗi đơn tốn một lượt chuyển dữ liệu của khách). Bền trong bản ghi treo (`halt`); mua được một gói thì bỏ
        self._halt_why = ""
        self._login_retries = 0       # số lần đã đăng nhập lại vì trang lỗi của game (luật login_retry) trong LẦN CHẠY này — mọi đường gọi _login
        self._card_tapped = False   # lần mua gần nhất (_buy_one) đã bấm được ô gói chưa
        self._go_at = None            # mốc xét thao tác tay của lần chạy tiếp (_hold_go → _start_gate)
        self._at = None               # (chặng, chỉ số) bước đang chạy của chặng sau đăng nhập — chỗ treo khi lỗi bất ngờ (xem _after_login)
        self._hold_rec = None         # bản ghi treo hiện tại (đã gửi / đang chờ lệnh / đã chạy tiếp)
        # «chờ khách» (FARM-TOOL.md §4.1): tính năng web nạp báo ở phản hồi `claim` đã giao đơn này; tên máy (API pause đòi đúng máy giữ job);
        # lần chạy của job — gửi lại ở MỌI lời báo theo job (None = web bản cũ: không gửi gì thêm). Số thứ tự ảnh đếm lại từ 1 mỗi lần chạy.
        self.features = frozenset(features or ())
        self.device = device
        self.run_no = run_of(job.get("run"))          # thiếu / sai dạng → None (như web bản cũ)
        self.reached_nav = False      # True = đã qua đăng nhập, sắp / đang vào danh sách gói (từ đây KHÔNG BAO GIỜ tạm dừng chờ khách)
        self.apple = dict(apple or {})        # tài khoản / mật khẩu Apple ID của MÁY (ví ở tool) — biến {{apple.account}} / {{apple.password}}
        opts = opts or {}
        self.login_wait = float(opts.get("login_wait", 45))
        self.purchase_wait = float(opts.get("purchase_wait", 60))
        self.otp_wait = int(opts.get("otp_wait", 20))
        self.hold_relaunch = opts.get("hold_relaunch") is True    # lối vào «Mở lại game» khi treo (kịch bản bật; mặc định TẮT — chưa đo có giữ phiên)
        self.reuse_login = bool(opts.get("reuse_login"))      # dùng lại phiên khi đơn sau cùng tài khoản game (kịch bản bật; mặc định TẮT)
        self.reused = False           # đơn này DÙNG LẠI phiên (không Data Transfer / OTP)
        self._reuse_uid = ""          # User ID đã đọc khi quyết dùng lại phiên
        self._fresh_login = False     # đơn này đã qua điểm chặn của đăng nhập (sắp / đã gõ tài khoản) — đăng nhập bình thường
        self._uid_checked = False
        self.status_cb, self.log_cb, self.abort = status, log, abort
        self.on_purchase_start = on_purchase_start
        self.jid = job["id"]
        self.rules = with_default_rules(pool.get("rules") or [])
        self.risky = False            # True = đã chạm luồng mua, CHƯA xác nhận kết quả → không được báo failed
        self.session = "none"         # none | in | unknown (xem Outcome.session)
        self.bought = 0
        self.seq = 0
        self.bills = 0                # số ảnh BILL đã gửi được lên web nạp (xem _finalize)
        self.results = []
        self._marked = False
        self.clear_wait = float(opts.get("clear_wait", 8))      # chờ hộp thoại «nạp thành công» / hộp Apple cũ biến mất
        # số lần đã xin OTP cho đơn này (đơn nhận lại sau khi tool khởi động lại thì đếm tiếp, không đếm lại)
        self.otp_n = int((job.get("otp") or {}).get("seq") or 0)
        self.otp_max = 0                  # số lần xin OTP tối đa của đơn theo WEB NẠP (0 = web bản cũ không cho biết → cứ xin, web tự chặn «otp_limit»)
        # số chữ số của mã theo cấu hình OTP của pool (0 = web chưa gửi → không ràng buộc): mã khách đưa sai độ dài thì KHÔNG gõ vào trang
        otp_cfg = pool.get("otp") if isinstance(pool.get("otp"), dict) else {}
        self.otp_digits = otp_digits(otp_cfg.get("digits"))
        self._foreign = False             # trang web KONAMI của lần đăng nhập này KHÔNG phải tiếng Anh → nhận trang theo cấu trúc (xem _page_language)
        self._on_konami = False           # điểm chặn của lần đăng nhập này đã qua trên form KONAMI (→ kiểm tiếp trước khi gõ mật khẩu)
        self._account_ok = False          # trang mật khẩu đã được thấy hiện ĐÚNG tài khoản vừa gõ (same_account)
        self._pw_full = False             # ô mật khẩu có đủ ký tự ngay trước khi gửi → (trang không phải tiếng Anh) hộp báo lỗi mới được coi là khách sai mật khẩu
        self._lang_sure = False           # đã thấy bằng chứng CHẮC trang KONAMI là tiếng Anh; _lang_miss: số lần nhìn trang mật khẩu mà không thấy (_note_language)
        self._lang_miss = 0
        self._pw_page = None              # (ảnh, dòng chữ, số ký tự trong ô) ngay trước khi gửi mật khẩu — None = không chắc ô đủ ký tự (xem _after_enter)
        self._enter_for = None            # bước bấm nút gửi mật khẩu đã được thay bằng phím Enter, chưa kiểm Enter có ăn không (xem _after_enter)
        self._otp_struct = False          # trang nhập mã hiện tại được nhận bằng HÀNG Ô (không bằng chữ của luật «need_otp»)
        self._otp_red = False             # các ô đã viền đỏ TRƯỚC khi gửi mã (mã trước sai) → viền đỏ sau đó không nói gì về mã này
        self._otp_row = False             # trang nhập mã hiện tại từng thấy HÀNG Ô → từ đó chỉ nhấn Enter khi NHÌN thấy đủ ô (_otp_fill)
        self._otp_stale = False           # lời «mã sai» đã hiện sẵn TRƯỚC khi gửi mã này (của mã trước) → xem _otp_result
        self._otp_sent = None             # mã đang nhập: True = đã gửi (đủ ô + board nhận Enter), False = chắc chắn CHƯA gửi (thiếu ô, không Enter), None = không rõ
        self._otp_held = False            # gõ mã xong không còn nhìn thấy hàng ô → tool KHÔNG nhấn Enter (chỉ trang tự gửi mã mới có câu trả lời)
        self._otp_enter = ""              # phím gửi mã của bước vừa chạy (thường «enter»); "" = kịch bản gửi bằng cách khác → không gửi lại (_otp_resend)
        self._otp_by = float("inf")       # hạn chót của việc dọn + gõ + điền mã đang nhập (OTP_FILL_MAX, đặt ở _enter_otp)
        self._otp_quiet = 0               # số phím của lần nhập này mà board im lặng / từ chối (ghi nhật ký)
        self._otp_mark = None             # MỐC lời trên trang nhập mã ngay sau khi gõ mã (trước Enter) — xem _otp_here, _otp_phase
        self._otp_len = 0                 # mã DÀI nhất đã gõ vào trang nhập mã hiện tại (các ô có thể còn số tới chừng ấy ô) — xem _clear_otp
        self._otp_blank = None            # {cách đọc: chữ số} đọc được trên trang nhập mã hiện tại lúc các ô còn TRỐNG (in sẵn: «180 days»…) — xem _otp_clean
        self._shots = []                  # ảnh bằng chứng (`shot` của bước) ĐÃ CHỤP, chờ gửi ở chỗ an toàn: [(loại, jpeg)] — xem _on_shot / _flush_shots
        self._shot_keys = set()           # (phạm vi, loại) đã chụp — mỗi loại một lần mỗi đơn («store»: mỗi lần mua)
        self._shot_scope = ""             # phạm vi hiện tại: "" (đăng nhập / vào gói) | "<mã gói>#<lần>" (từng lần mua)
        self.transfers_left = None        # số lượt chuyển dữ liệu còn trong tháng đọc từ màn «Data Transferred» (ảnh «login»), None = chưa đọc
        self.once_proven = False          # lần _once_left gần nhất CHỨNG MINH được ô gói không có (xem _once_left)
        self._skip = set()                # id() các gói «1 lần» BỎ QUA vì tài khoản đã mua trước đó (_precheck_once — web «unavailable_refund»)

    # ---------- tiện ích ----------
    def _say(self, text, kind=""):
        if self.log_cb:
            self.log_cb(text, kind)

    def _status(self, text):
        if self.status_cb:
            self.status_cb(text)

    def _note(self, rule) -> str:
        n = (rule or {}).get("note") or ""
        return (": " + n) if n else ""

    def _progress(self, stage, message=None):
        self._status(message or stage)
        try:
            call_retry(lambda: self.gw.progress(self.jid, stage, message, run=self.run_no), tries=3)
        except GatewayError as e:
            gone_error(e)                       # 409 stale_run → StaleRun; 404 / 409 / đơn của bản tool khác → JobGone (dừng, không mua)
            raise

    # ---------- chờ khách (FARM-TOOL.md §4.1) ----------
    def money_touched(self) -> bool:
        """VỊ TỪ DUY NHẤT «đơn đã chạm tiền chưa» (dùng cho mọi quyết định «còn được coi là chưa mua gì không» — tạm dừng chờ khách, hộp
        `before_buy`, treo đơn sau đăng nhập…): đã qua MỐC TIỀN ở lượt mua nào đó (`_marked` — đã báo «purchasing» + ghi sổ «bắt đầu mua»;
        kịch bản khai bước `money: true` thì mốc là ngay trước cú chạm có thể trừ tiền, không khai thì là bước mua đầu tiên), HOẶC đang có lượt
        mua chưa xác nhận kết quả (`risky` — chỉ bật từ mốc trở đi), HOẶC đã mua được gói nào (`bought`).
        False = CHẮC CHẮN Apple chưa thể trừ tiền vì đơn này — KHÔNG có nghĩa màn hình sạch: bảng mua App Store có thể đang mở (_sheet_seen)."""
        return bool(self._marked or self.risky or self.bought)

    def _untouched(self) -> bool:
        """CHẮC CHẮN chưa tới giai đoạn mua: chưa qua đăng nhập (chưa báo «logged_in» / vào danh sách gói), chưa chạm tiền (money_touched),
        chưa xét gói nào. Một điều không chắc → False (không tạm dừng)."""
        return not (self.reached_nav or self.money_touched() or self.results)

    # Gửi lại lời tạm dừng khi web nạp lỗi tạm / mất phản hồi: nghỉ chừng này giây trước mỗi lần gửi lại. Giới hạn theo SỐ LẦN (không theo
    # đồng hồ): 9 lần gửi, ~2,5 phút nghỉ (+ thời gian chờ của từng lần gửi). Hết lượt → hỏi trạng thái job rồi mới quyết.
    PAUSE_BACKOFF = (2, 4, 8, 15, 30, 30, 30, 30)
    JOB_STATES_SENT = ("claimed", "running", "need_otp")     # trạng thái API của job web nạp ĐANG giao cho máy (chưa tạm dừng)

    def _pause(self, reason: str, why: str):
        """Tạm dừng job CHỜ KHÁCH (`reason` ∈ WAIT_LABEL) — FARM-TOOL.md §4.1. Ba lối ra:
          * web nạp ĐÃ NHẬN (200 paused / replayed, hoặc hỏi lại thấy job đang `paused`) → Outcome(result None, paused=reason): từ đó không báo
            gì thêm cho job này;
          * KHÔNG tạm dừng (web không có tính năng / job không có lần chạy / không chắc chưa tới bước mua / web TỪ CHỐI rõ ràng — hoặc hỏi lại
            thấy job vẫn đang giao cho máy) → None: nơi gọi làm như trước. Web từ chối vì job đã tới bước mua (409 purchase_touched / touched)
            → Outcome «review» (đối soát, giữ máy) thay vì «failed»;
          * KHÔNG BIẾT web đã nhận chưa → Outcome(result None, unsure=reason, halt): không báo gì thêm, máy dừng chờ người kiểm.
        Lời gửi đi có thể đã tới web (lỗi tạm / mất phản hồi / phản hồi lạ) thì CHỈ gửi lại ĐÚNG lời đó (web trả «replayed» nếu đã nhận) — không
        làm gì khác với job (không tiến độ / kết quả / ảnh) cho tới khi biết chắc. 409 stale_run → StaleRun. Job đã kết thúc → JobGone."""
        if "pause" not in self.features or self.run_no is None or not self.device:
            return None
        if not self._untouched():
            self._say("Không tạm dừng chờ khách (%s): không chắc đơn chưa tới bước mua — làm như cũ" % WAIT_LABEL[reason], "warn")
            return None
        msg = "Máy dừng chờ khách: " + WAIT_LABEL[reason]
        waits = list(self.PAUSE_BACKOFF)
        stopped = False
        while True:
            try:
                r = self.gw.pause(self.jid, reason, self.run_no, self.device, msg)
            except GatewayError as e:
                if e.error == "stale_run":
                    gone_error(e)               # job đã sang lần chạy khác (vd web đã nhận tạm dừng, mất phản hồi, rồi khách cho chạy lại)
                if not e.retryable:
                    return self._pause_refused(reason, e)          # web TỪ CHỐI rõ ràng: lời này chưa bao giờ được nhận (xem _pause_refused)
                last = e.vi()                   # lỗi tạm / mất phản hồi / phản hồi không đọc được: web CÓ THỂ đã nhận
            else:
                if (r or {}).get("status") == "paused":
                    return self._paused(reason, why, "web nạp nhận lời gửi lại (lần trước mất phản hồi)" if (r or {}).get("replayed") else "")
                last = "web nạp trả lời lạ (%s)" % str((r or {}).get("status") or "không có trạng thái")[:40]
            if not waits:
                break
            if self.abort and self.abort():
                stopped = True
                break
            d = waits.pop(0)
            self._say("Gửi tạm dừng chờ khách (%s) chưa có trả lời rõ: %s — gửi lại ĐÚNG lời đó sau %d giây" % (WAIT_LABEL[reason], last, d), "warn")
            try:
                stepexec._sleep(d, self.abort)
            except stepexec.Aborted:
                stopped = True                  # bấm «Dừng» giữa lúc chờ gửi lại: không gửi nữa, hỏi trạng thái job rồi quyết
                break
        return self._pause_check(reason, why, last, stopped)

    def _paused(self, reason: str, why: str, how: str = "") -> Outcome:
        """Web nạp ĐÃ NHẬN tạm dừng chờ khách → Outcome không có kết quả cuối (máy nhả đơn, không báo gì thêm)."""
        self._say("%s → đã TẠM DỪNG chờ khách (%s)%s; máy nhả đơn" % (why, WAIT_LABEL[reason], (" — " + how) if how else ""), "warn")
        return Outcome(None, "Tạm dừng chờ khách — %s (%s); khách xử lý ở trang đơn rồi đơn quay lại hàng chờ máy nạp"
                       % (WAIT_LABEL[reason], why), paused=reason)

    def _pause_refused(self, reason: str, e: GatewayError):
        """Web nạp TỪ CHỐI tạm dừng (4xx có mã lỗi). Theo thứ tự kiểm của web (FarmJobRepository::pause), lời GỬI LẠI của một lần tạm dừng đã
        được nhận luôn trả 200 «replayed» (hoặc stale_run nếu khách đã cho chạy lại) — nên lời từ chối nghĩa là CHƯA tạm dừng, kể cả khi lần gửi
        trước mất phản hồi:
          * 409 purchase_touched / touched: web ghi job đã tới bước mua → KHÔNG được báo «thất bại» — đối soát + giữ máy;
          * 409 conflict / 403 job_other_install / 404 job_not_found: job không còn do máy này giữ (đã kết thúc / bản tool khác) → JobGone (dừng, không báo gì thêm);
          * còn lại (not_holder, stage_not_pausable, otp_pending, reason_mismatch, 422…): job vẫn đang giao cho máy → None, làm như cũ."""
        label = WAIT_LABEL[reason]
        if e.error in ("purchase_touched", "touched"):
            self._say("Web nạp không cho tạm dừng chờ khách (%s): %s → đơn chuyển ĐỐI SOÁT, máy giữ" % (label, e.vi()), "bad")
            out = self._finalize("Web nạp không cho tạm dừng chờ khách (%s) vì job đã tới bước mua theo web (%s) — cần đối soát" % (label, e.error))
            out.result = "review"
            return out
        if e.kind == "gone":
            self._say("Web nạp không nhận tạm dừng chờ khách (%s): %s — đơn không còn do máy này giữ, dừng" % (label, e.vi()), "warn")
            raise JobGone(e.body.get("status") or e.error)
        self._say("Web nạp không nhận tạm dừng chờ khách (%s): %s — làm như cũ" % (label, e.vi()), "warn")
        return None

    def _pause_check(self, reason: str, why: str, last: str, stopped: bool):
        """Đã gửi tạm dừng mà không có trả lời rõ (hết lượt gửi lại, hoặc người vận hành bấm Dừng): HỎI web trạng thái job (GET jobs/{id}) —
        web chỉ đổi job sang `paused` khi nhận lời tạm dừng, chỉ tăng `run` khi khách cho chạy lại một job đã tạm dừng:
          `paused` ở đúng lần chạy này → đã nhận · `run` lớn hơn → StaleRun · đang giao cho máy (claimed / running / need_otp) ở lần chạy này →
          CHẮC CHƯA tạm dừng: None (làm như cũ) · đã kết thúc → JobGone · không hỏi được / trả lời lạ → KHÔNG BIẾT: Outcome(unsure, halt)."""
        label = WAIT_LABEL[reason]
        try:
            j = call_retry(lambda: self.gw.job(self.jid), tries=1 if stopped else 3, sleep=stepexec._sleep)
        except GatewayError as e:
            gone_error(e)
            j, last = None, "%s; hỏi trạng thái đơn cũng lỗi: %s" % (last, e.vi())
        st = str((j or {}).get("status") or "")
        cur = (run_of((j or {}).get("run")) or 1) if j else None
        if cur is not None and cur > self.run_no:
            raise StaleRun(str(cur))
        if st == "paused" and cur == self.run_no:
            return self._paused(reason, why, "web nạp xác nhận qua trạng thái đơn (các lần gửi đều mất phản hồi)")
        if st in self.JOB_STATES_SENT and cur == self.run_no:
            self._say("Gửi tạm dừng chờ khách (%s) không được (%s); web nạp xác nhận job CHƯA tạm dừng — làm như cũ" % (label, last), "warn")
            return None
        if st in ("done", "failed", "review", "requeued", "skipped"):
            raise JobGone(st)
        self._say("Đã gửi tạm dừng chờ khách (%s) nhưng KHÔNG BIẾT web nạp đã nhận hay chưa (%s) → không báo gì thêm cho đơn, máy dừng chờ "
                  "người kiểm" % (label, last), "bad")
        return Outcome(None, "Đã gửi tạm dừng chờ khách (%s) nhưng không biết web nạp đã nhận hay chưa (%s%s) — KHÔNG báo gì thêm cho đơn; "
                       "kiểm tra đơn ở web nạp rồi bấm Chạy lại" % (label, last, ", người vận hành bấm Dừng" if stopped else ""),
                       halt=True, unsure=reason)

    def _phase(self, phase, vars, on_step=None, start: int = 0):
        """Chạy các bước của giai đoạn `phase`, từ bước thứ `start` (0 = đầu; «tiếp tục từ bước…» của job treo). Chỉ số bước (on_step, chỉ số
        bước lỗi trả về) luôn tính theo CẢ danh sách của giai đoạn."""
        allsteps = self.steps.get(phase) or []
        steps = allsteps[start:]
        stepexec.watch_phase(self.nav, PHASE_LABEL[phase], len(allsteps), start)
        cb = on_step if not (on_step and start) else (lambda i, st: on_step(i + start, st))
        # (luật luôn bật KHÔNG bật ở đây — xem stepexec.rules_on.) Chặng «vào danh sách gói» (đã đăng nhập, CHƯA tới giai đoạn mua): bật «tự
        # đóng banner» — bước hỏng vì banner gói / sự kiện che (lúc có lúc không, chữ mỗi lần một khác) thì bấm nút X góc trên-phải / «Continue»
        # rồi làm lại bước (stepexec.close_banner). Không chặng nào khác được bật — nhất là giai đoạn mua.
        # Cũng chỉ ở chặng này, và chỉ khi đơn chưa chạm tiền + CHƯA từng treo (người vận hành có thể đã mua tay — _held_box): luật `in_nav` của kịch bản (vd dòng «OK» thì bấm — stepexec.stage_on), xét trước mỗi bước.
        nav_on = phase == "nav"
        with stepexec.banners_on(self.nav) if nav_on else contextlib.nullcontext(), \
                stepexec.stage_on(self.nav, not self.money_touched() and not self._was_held) if nav_on else contextlib.nullcontext():
            ok, why, idx, touched = stepexec.run_steps(self.nav, steps, vars, self.abort, on_step=cb)
        if idx is not None:
            idx += start
        if not ok:
            self._say("%s: lỗi ở bước %d — %s" % (PHASE_LABEL[phase], idx + 1, why), "bad")
        return ok, why, idx, touched

    # ---------- dùng lại phiên đăng nhập (đơn sau CÙNG tài khoản game trên CÙNG iPhone) ----------
    def _reuse_on(self) -> bool:
        """Tuỳ chọn của kịch bản (MẶC ĐỊNH TẮT) + kịch bản đổi tài khoản bằng «Data Transfer» + biết tên máy + UDID iPhone + đơn có tên đăng nhập."""
        login = self.steps.get("login") or []
        return bool(self.reuse_login and self.device and self._udid() and switch_login(login) is not None and self._title_text()
                    and str((self.job.get("login") or {}).get("username") or "").strip())

    def _title_text(self) -> str:
        """Chữ nhận ra MÀN TIÊU ĐỀ của game: bước chờ / kiểm chữ CUỐI trong «đoạn mở game» của Đăng nhập (eFootball: «Konami Digital
        Entertainment»). "" nếu không có."""
        for st in reversed(open_prefix(self.steps.get("login") or [])):
            if st.get("type") in ("wait_text", "assert_text") and str(st.get("text") or "").strip():
                return str(st["text"])
        return ""

    def _acct(self) -> str:
        import gamesessions
        return gamesessions.account_key(str(self.pool.get("code") or self.job.get("pool") or ""), (self.job.get("login") or {}).get("username"))

    def _udid(self) -> str:
        """UDID của iPhone đang điều khiển (ghi nhớ phiên gắn với iPhone thật, không chỉ tên board)."""
        try:
            return str(getattr(self.nav.e, "udid", "") or "")
        except Exception:
            return ""

    def _read_uid(self) -> str:
        """User ID trên màn tiêu đề: cất con trỏ (không che chữ), đọc HAI lần cách nhau một nhịp — cả hai phải ra CÙNG một mã đúng dạng."""
        stepexec.park(self.nav)
        reads = []
        for k in range(2):
            if k:
                stepexec._sleep(0.8, self.abort)
            try:
                reads.append(read_user_id(self.nav.e.read_text(self.nav.e.screenshot())))
            except stepexec.Aborted:
                raise
            except Exception:
                reads.append("")
        return reads[0] if reads[0] and reads[0] == reads[1] else ""

    def _try_reuse(self) -> bool:
        """Đang ở màn tiêu đề (trước khi bấm gì của đăng nhập): game có CHẮC đang ở đúng tài khoản game của đơn không — máy này ghi nhớ tài khoản
        của đơn (băm tên đăng nhập) với User ID X sau một lần đăng nhập thành công, và màn hình hiện User ID X ở cả hai lần đọc. Mọi nghi ngờ →
        False (đăng nhập bình thường)."""
        import gamesessions
        try:
            acct = self._acct()
            rec = gamesessions.get(self.device)
            if not rec or rec.get("acct") != acct:
                if rec:
                    self._say("Máy đang ở tài khoản game của đơn khác → đăng nhập bằng Data Transfer như thường")
                return False
            uid = self._read_uid()
            ok, why = gamesessions.check(self.device, acct, uid, self._udid()) if uid else (False, "không đọc chắc User ID trên màn tiêu đề")
        except stepexec.Aborted:
            raise
        except Exception as e:
            ok, why = False, "lỗi khi kiểm (%s)" % e.__class__.__name__
        if not ok:
            self._say("Không dùng lại phiên: %s → đăng nhập bằng Data Transfer như thường" % why)
            return False
        self._reuse_uid = uid
        self._say("Game đang ở ĐÚNG tài khoản của đơn (User ID khớp ghi nhớ, đọc 2 lần) → dùng lại phiên: bỏ qua Data Transfer + mã OTP", "ok")
        return True

    def _nav_step(self, i, st):
        """(on_step của chặng vào gói) Ngay sau bước chờ MÀN TIÊU ĐỀ (chữ _title_text) — trước khi bấm vào game: đọc User ID.
        Đơn vừa đăng nhập BÌNH THƯỜNG thành công → ghi nhớ (máy, tài khoản, User ID). Đơn dùng lại phiên → User ID phải VẪN khớp, không thì dừng
        trước khi mua (ReuseLost)."""
        if self._uid_checked or i == 0 or not self._reuse_on():
            return
        prev = (self.steps.get("nav") or [])[i - 1]
        if not (isinstance(prev, dict) and prev.get("type") in ("wait_text", "assert_text") and str(prev.get("text") or "") == self._title_text()):
            return
        self._uid_checked = True
        import gamesessions
        uid = self._read_uid()
        if self.reused:
            if uid != self._reuse_uid:
                raise ReuseLost(("đọc được %s" % mask_uid(uid)) if uid else "không đọc được")
            return
        if not self._fresh_login:
            return
        if not uid:
            self._say("Không đọc chắc User ID trên màn tiêu đề — không ghi nhớ phiên (đơn sau cùng tài khoản sẽ đăng nhập lại)", "warn")
            return
        try:
            ok, why = gamesessions.remember(self.device, self._acct(), uid, str(self.pool.get("code") or ""), self._udid())
        except Exception as e:
            ok, why = False, "lỗi ghi tệp (%s)" % e.__class__.__name__
        self._say(("Ghi nhớ phiên: máy %s đang ở tài khoản game của đơn này" % self.device) if ok else ("Không ghi nhớ phiên: %s" % why),
                  "" if ok else "warn")

    def _capture(self, kind):
        """Chụp màn hình (JPEG) cho ảnh `kind`; «bill»: chờ hộp thoại «nạp thành công» hiện hẳn rồi mới chụp. Ảnh hoá đơn (và ảnh lỗi khi game báo lỗi mua) có thêm dải số coin
        TRƯỚC khi mua ghép ở trên — người đối soát so được cũ / mới ngay trên một ảnh (_with_before)."""
        if kind == "bill":
            stepexec._sleep(0.6, self.abort)
        data = shot_jpeg(self.nav)
        return self._with_before(data) if kind == "bill" or (kind == "error" and self._rc and self._rc["seen"]) else data

    def _upload(self, kind, tries: int = 3, timeout: float = 45, data=None):
        """Chụp màn hình (hoặc dùng ảnh `data` đã chụp) rồi gửi web nạp làm ảnh của đơn; True khi gửi được. Ảnh «bill» gửi được thì đếm vào
        self.bills (xem _finalize)."""
        if data is None:
            data = self._capture(kind)
        if not data:
            self._say("Không chụp được ảnh %s" % kind, "bad")
            return False
        self.seq += 1                           # số thứ tự ảnh đếm TRONG lần chạy (JobFlow mới mỗi lần chạy → bắt đầu lại từ 1)
        try:
            call_retry(lambda: self.gw.upload_image(self.jid, self.seq, kind, data, timeout=timeout, run=self.run_no), tries=tries)
        except GatewayError as e:
            if e.error == "stale_run":          # job đã sang lần chạy khác: không gửi gì thêm (ném StaleRun — bên gọi bỏ job)
                gone_error(e)
            self._say("Gửi ảnh %s lỗi: %s" % (kind, e.vi()), "bad")
            return False
        if kind == "bill":
            self.bills += 1
        return True

    # ---------- ảnh bằng chứng (`shot` của bước) ----------
    IMAGE_SEQ_MAX = 30          # web nạp nhận số thứ tự ảnh 1..30 mỗi lần chạy (ToolConnector / fake_shop.IMAGE_MAX_SEQ)
    TRANSFERS_RE = re.compile(r"transfer your data (\d{1,3}) more times?")

    def _room(self, extra: int = 1) -> bool:
        """Còn chỗ cho `extra` ảnh bằng chứng nữa mà vẫn giữ đủ số thứ tự cho ảnh BILL của mọi lần mua chưa gửi bill + một ảnh lỗi."""
        total = sum(int(it.get("qty") or 1) for it in self.job.get("items") or [] if id(it) not in self._skip)
        reserve = max(0, total - self.bills) + 1
        return self.seq + len(self._shots) + extra + reserve <= self.IMAGE_SEQ_MAX

    def _on_shot(self, kind, img=None):
        """nav.evidence (stepexec.evidence): bước có `shot` sắp bấm → CHỤP NGAY (ảnh `img` của bước, không có thì chụp màn hình), xếp hàng chờ
        gửi ở chỗ an toàn (_flush_shots — sau giai đoạn / sau khi có kết luận mua). Không gửi trong bước: gửi có thể chặn hàng chục giây (giữa
        «You're all set» và «Purchase Successful» là hụt kết quả mua). Mỗi (phạm vi, loại) một ảnh; hết chỗ (giữ cho bill) thì bỏ. Không bao giờ
        ném lỗi, không thao tác gì tới máy. Ảnh «login» (màn «Data Transferred»): đọc số lượt chuyển dữ liệu còn trong tháng."""
        try:
            kind = str(kind or "").strip().lower()
            if kind == "store":
                self._saw_store()                    # Apple đã báo mua xong (kể cả khi hết chỗ cho ảnh) — bằng chứng mua + lời đối soát (_buy_one)
            key =(self._shot_scope, kind)
            if not kind or key in self._shot_keys:
                return
            if not self._room():
                self._say("Bỏ ảnh «%s»: giữ chỗ cho ảnh hoá đơn (web nạp nhận tối đa %d ảnh mỗi lần chạy)" % (kind, self.IMAGE_SEQ_MAX), "warn")
                return
            if img is None:
                img = self.nav.e.screenshot()
            ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if not ok:
                return
            self._shot_keys.add(key)
            self._shots.append((kind, buf.tobytes()))
            if kind == "login" and not stepexec.money(self.nav):
                self._login_img = img            # đọc số lượt còn lại SAU (lúc gửi ảnh — _flush_shots): không làm chậm cú bấm ngay sau đây
        except LedgerLost:
            raise                                    # (ngoại lệ duy nhất: bằng chứng đã mua không ghi được xuống sổ → không được bấm tiếp)
        except Exception:
            pass

    def _transfers(self, img):
        """Số lượt chuyển dữ liệu còn trong tháng trên màn «Data Transferred» («You can transfer your data N more times»), None nếu không đọc được."""
        try:
            m = self.TRANSFERS_RE.search(stepexec.norm_text(self.nav.e.read_text(img)))
            return int(m.group(1)) if m else None
        except Exception:
            return None

    def _flush_shots(self):
        """Gửi các ảnh bằng chứng đang chờ (mỗi ảnh MỘT lần thử, chờ ngắn). Lỗi gửi (kể cả web báo đơn đã sang lần chạy khác) không làm hỏng
        đơn — lời báo kế tiếp (tiến độ / kết quả) mới là nơi xử lý chuyện đó."""
        img, self._login_img = getattr(self, "_login_img", None), None
        if img is not None and self.transfers_left is None:
            n = self._transfers(img)
            if n is not None:
                self.transfers_left = n
                self._say("Đăng nhập thành công — tài khoản còn %d lượt chuyển dữ liệu trong tháng" % n, "ok")
        q, self._shots = self._shots, []
        for kind, data in q:
            try:
                self._upload(kind, tries=1, timeout=15, data=data)
            except Exception:
                pass

    def _items(self) -> list:
        done = {r["code"]: r for r in self.results}
        out = []
        for it in self.job.get("items") or []:
            qty = int(it.get("qty") or 1)
            r = done.get(it.get("code"))
            if not r:
                out.append({"code": it.get("code"), "qty_done": 0, "status": "skipped", "message": "chưa xử lý tới"})
                continue
            status = "done" if r["qty_done"] >= qty else (r["status"] if r["status"] != "done" else "skipped")
            out.append({"code": r["code"], "qty_done": r["qty_done"], "status": status, "message": r.get("message") or ""})
        return out

    def _finalize(self, reason: str = "", fault: bool = False) -> Outcome:
        try:
            self.nav.card_ident = None                   # nhận diện gói chỉ dùng trong đơn này
        except Exception:
            pass
        self._flush_shots()                              # ảnh bằng chứng còn chờ (vd lần mua không xác nhận được — người đối soát cần)
        items = self._items()
        # gói «1 lần» đã BỎ QUA vì tài khoản đã mua trước đó (_precheck_once — web hoàn gói đó): «đủ» tính trên các gói còn lại
        skipped = [it for it in self.job.get("items") or [] if id(it) in self._skip]
        total = sum(int(it.get("qty") or 1) for it in self.job.get("items") or [] if id(it) not in self._skip)
        done = sum(i["qty_done"] for i in items)
        if self.risky:
            reason = reason or "Không xác nhận được kết quả mua"
            # dừng ngay / rớt cổng / web lỗi… SAU khi Apple đã báo mua xong. Hộp thấy được không phải của lần mua này thì KHÔNG nói vậy
            if self._store_mine and not self._store_old and "Apple ĐÃ báo" not in reason:
                reason = self.STORE_SAID % "" + reason
            elif self._game_said and APPLE_SAID not in reason and GAME_SAID not in reason:
                reason = self.NO_STORE + " " + reason
            elif self._neg_said and not self._game_said and self._neg_why() not in reason:
                reason = self._neg_why() + " " + reason
            return Outcome("review", self._coin_tail(reason), items)
        if skipped and total == 0 and not self.bought:
            # mọi gói của đơn đều là gói «1 lần» tài khoản đã mua (chưa chạm luồng mua): thất bại kèm lý do — web huỷ + hoàn (như login_refused)
            out = Outcome("failed", reason or "Mọi gói của đơn là gói «1 lần» tài khoản đã mua trước đó — chưa mua gì", items)
            out.reason = "unavailable"
            return out
        if total > 0 and done >= total:
            if self.pool.get("require_image") and not self.bills:
                # Pool BẮT BUỘC ảnh bill mà không ảnh bill nào gửi được. Web nạp chỉ kiểm «đơn có ảnh» — ảnh màn hình trang OTP cũng là ảnh —
                # nên tool tự chuyển đối soát, không để một đơn không có bill thành «hoàn tất».
                return Outcome("review", self._coin_tail("Nạp đủ %d gói nhưng không gửi được ảnh bill nào — cần đối soát" % total), items)
            return Outcome("done", self._coin_tail("Nạp đủ %d gói%s" % (total, ("; bỏ %d gói «1 lần» tài khoản đã mua trước đó (web hoàn)" % len(skipped))
                                                                        if skipped else "")), items)
        if done == 0:
            return Outcome("failed", reason or "Chưa nạp được gói nào", items, fault)
        return Outcome("review", self._coin_tail("Nạp được %d/%d gói — %s" % (done, total, reason or "phần còn lại chưa nạp")), items)

    # ---------- luồng chính ----------
    def run(self) -> Outcome:
        try:
            self.nav.evidence = self._on_shot            # bước có `shot` → ảnh bằng chứng của đơn (chỉ trong lúc chạy đơn thật)
        except Exception:
            pass
        try:
            out = self._run()
        finally:
            try:
                self.nav.card_ident = None               # nhận diện gói chỉ dùng trong đơn này (mọi lối ra, kể cả web nạp đóng đơn)
                self.nav.card_blockers = None
                self.nav.purchase_stops = None            # (bước mua — xem _buy_one)
                self.nav.money_mark = None
                self.nav.sheet_ready = False
            except Exception:
                pass
            try:
                self.nav.evidence = None
            except Exception:
                pass
        out.session = self.session
        return out

    def _run(self) -> Outcome:
        try:
            return self._flow()
        except JobGone as e:
            # «stale_run» khi đơn ĐÃ tới giai đoạn mua (đã báo «purchasing» + ghi sổ «bắt đầu mua» — _marked — dù chưa bấm gì): web không bao
            # giờ cho chạy lại job như vậy — gặp thì là chuyện lạ, phải đối soát + giữ máy (khớp HANDOFF: «đã chạm bước mua → review»)
            if self.bought or self.risky or (isinstance(e, StaleRun) and self._marked):
                # gateway đã tự đóng đơn (vd tool im lặng quá lâu) nhưng tool ĐÃ mua / đã chạm mua →
                # vẫn gửi lời báo để người đối soát có số liệu (gateway ghi vào nhật ký đơn, không đổi trạng thái).
                out = self._finalize(("Web nạp báo đơn đã sang lần chạy khác%s khi tool đang mua (lần chạy %s)"
                                      % ((" (lần %s)" % e) if str(e) else "", self.run_no or "?")) if isinstance(e, StaleRun)
                                     else "Web nạp đã đóng đơn (%s) khi tool đang mua" % e)
                out.result = "review"
                return out
            if isinstance(e, StaleRun):
                # khách đã cho chạy lại đơn này (job sang lần chạy %s): lần chạy của máy này bỏ — KHÔNG gọi gì thêm cho job đó
                return Outcome(None, "Web nạp báo đơn đã sang lần chạy khác%s — bỏ lần chạy %s của máy này, không báo gì thêm"
                               % ((" (lần %s)" % e) if str(e) else "", self.run_no or "?"), stale=True)
            return Outcome(None, "Web nạp đã đóng đơn này (%s) — dừng, không báo kết quả" % e)
        except LedgerLost as e:
            return self._finalize("Lỗi tool: %s" % e, fault=True)
        except stepexec.Aborted:
            return self._finalize("Người vận hành dừng máy giữa chừng")
        except StaleSession:
            out = self._finalize("Máy vẫn đang đăng nhập tài khoản của đơn trước — chưa nạp gì cho đơn này", fault=True)
            out.halt = True
            return out
        except stepexec.InputError as e:
            return self._finalize(str(e))
        except stepexec.ConfigError as e:
            return self._finalize("Cấu hình bước sai: %s" % e, fault=True)
        except GatewayError as e:
            return self._finalize("Lỗi web nạp giữa chừng: %s" % e.vi(), fault=True)
        except Exception as e:      # lỗi bất ngờ (rớt cổng serial, mất USB…)
            return self._finalize("Lỗi tool: %s" % store.err_text(e), fault=True)      # (lời này lên web nạp: không kèm đường dẫn máy tính)

    def _flow(self) -> Outcome:
        vars = {str(k): v for k, v in (self.job.get("login") or {}).items() if not str(k).startswith("apple.")}
        # tài khoản Apple của MÁY (gõ vào bảng mua của App Store) — trường đăng nhập của khách KHÔNG BAO GIỜ thay được (bỏ mọi khoá apple.*)
        for k in ("account", "password"):
            if self.apple.get(k):
                vars["apple." + k] = str(self.apple[k])
        if self.hold_resume is not None:
            # tool nhận LẠI job đang TREO «kẹt sau đăng nhập» (khởi động lại / Chạy lại): game vẫn đang ở tài khoản của khách — KHÔNG đăng nhập
            # lại, vào thẳng vòng chờ lệnh của quản trị / người vận hành (cấu hình kiểm lúc vào chặng mua — _buy_stage; thiếu thì treo lại)
            self.session, self.reached_nav = "in", True
            return self._after_login(vars, held=self.hold_resume)
        self._check_config(vars)

        # 1) đăng nhập
        state, rule, out = self._login(vars)
        if out is not None:
            return out

        # 2) OTP
        if state == "need_otp":
            out = self._otp(vars)
            if out is not None:
                return out
        self._flush_shots()

        # 3) tới danh sách gói
        self.session = "in"
        self.reached_nav = True           # từ đây không bao giờ tạm dừng chờ khách (web cũng chỉ nhận tạm dừng ở bước đăng nhập / mã)
        self._progress("logged_in", "Đăng nhập thành công" + (" (dùng lại phiên — cùng tài khoản game với đơn trước trên máy này)" if self.reused else ""))
        return self._after_login(vars)

    def _check_config(self, vars):
        """Cấu hình bước / pool / gói đủ để làm đơn này chưa — thiếu → ConfigError. Gọi TRƯỚC khi đăng nhập tài khoản khách; đơn TREO nhận lại sau
        khi khởi động lại (không qua đăng nhập) thì gọi trước khi vào chặng mua."""
        # bước mua / sau mua dùng {{apple.*}} mà máy chưa lưu (hoặc tool không gõ được) → dừng NGAY, trước khi đăng nhập tài khoản khách
        # (phát hiện ở bảng mua thì đơn đã chạm luồng mua → phải đối soát)
        buy_steps = (self.steps.get("purchase") or []) + (self.steps.get("after") or [])
        need = sorted({k for k in stepexec.PLACEHOLDER.findall(json.dumps(buy_steps, ensure_ascii=False)) if k.startswith("apple.")})
        miss = [k for k in need if not vars.get(k)]
        if miss:
            raise stepexec.ConfigError("bước mua dùng %s nhưng ví của máy chưa lưu (trang «Ví & Apple» của tool)" % ", ".join("{{%s}}" % k for k in miss))
        stepexec.check_typable([st for st in buy_steps if "{{apple." in str(st.get("text") or "").replace(" ", "")], vars)
        for ph in PHASES:                                # `shot` ở chỗ không được (bước gõ / màn Apple ID) → từ chối TRƯỚC khi đăng nhập
            stepexec.check_shots(self.steps.get(ph) or [], ph)
        if self.reuse_login:
            why = reuse_problem(self.steps)
            if why:
                raise stepexec.ConfigError(why)
        missing = validate(self.pool, self.steps)
        if missing:
            raise stepexec.ConfigError("pool chưa đủ cấu hình (%s)" % "; ".join(missing))
        # gói cần nhận diện THÊM (chữ phụ / quét hết): kiểm TRƯỚC khi đăng nhập tài khoản khách (đăng nhập tốn OTP / lượt chuyển dữ liệu của
        # khách) — thiếu dòng mốc hoặc bước mua không tìm theo ô thì tool không thể áp nhận diện đó
        v2 = [it for it in (self.job.get("items") or []) if stepexec.strict_ident(self._ident(it))]
        if v2:
            why = ident_problem(self.pool, self.steps, any(self._ident(it)["scan"] == "all" for it in v2))
            if why:
                raise stepexec.ConfigError("gói %s cần nhận diện thêm (chữ phụ / quét hết danh sách) nhưng %s" % (
                    ", ".join("«%s»" % (it.get("name") or it.get("code")) for it in v2[:3]), why))

    def _nav_stage(self, vars, start: int = 0):
        """Chặng «Vào danh sách gói» từ bước thứ `start` (0 = đầu). None = tới danh sách gói; Outcome = dừng đơn (Outcome.hold_at: chỗ treo
        được — xem _after_login; False = KHÔNG bao giờ treo)."""
        try:
            # (chỉ truyền `start` khi chạy tiếp giữa chặng — lời gọi lần đầu giữ đúng dạng cũ của _phase)
            ok, why, idx, _ = self._phase("nav", vars, on_step=self._nav_at, **({"start": start} if start else {}))
        except ReuseLost as e:
            # phiên dùng lại hoá ra KHÔNG còn chắc là tài khoản của đơn → xoá mọi ghi nhớ của máy + tài khoản này (đơn sau đăng nhập bình thường)
            try:
                import gamesessions
                gamesessions.forget(self.device, self._acct())
            except Exception as e2:
                self._say("Không xoá được ghi nhớ phiên (%s)" % e2.__class__.__name__, "warn")
            out = self._finalize("Dùng lại phiên nhưng User ID trên màn tiêu đề không còn khớp (%s) — dừng trước khi mua, chưa mua gì" % e, fault=True)
            out.hold_at = False          # không chắc game đang ở tài khoản của KHÁCH → không treo (luật cũ: lỗi máy, đơn về nhân viên)
            return out
        if not ok:
            out = self._finalize("Lỗi đường vào danh sách gói: " + why, fault=True)
            out.hold_at = ("nav", idx)
            return out
        self._flush_shots()                              # ảnh «login» / «game» chụp trong chặng vào gói
        if self.transfers_left is not None and not self.reused:
            # số lượt chuyển dữ liệu còn trong tháng (đọc ở màn «Data Transferred») — báo kèm tiến độ; lỗi gửi không làm hỏng đơn
            try:
                self._progress("logged_in", "Đăng nhập thành công — tài khoản còn %d lượt chuyển dữ liệu trong tháng" % self.transfers_left)
            except GatewayError as e:
                gone_error(e)
                self._say("Không báo được số lượt chuyển dữ liệu còn lại: %s" % e.vi(), "warn")
        return None

    def _nav_at(self, i, st):
        """(on_step của chặng vào gói) ghi bước đang chạy (chỗ treo nếu lỗi bất ngờ) rồi kiểm User ID của phiên dùng lại (_nav_step)."""
        self._at = ("nav", i)
        self._nav_step(i, st)

    # ---------- «kẹt sau đăng nhập — treo chờ quản trị» (FARM-TOOL.md §4.3) ----------
    HOLD_POLL = 6.0               # trong lúc treo: hỏi GET jobs/{id} mỗi chừng này giây (hợp đồng: 5–10 s; KHÔNG dùng claim để hỏi)
    HOLD_SEND_TRIES = 3           # gửi lời treo: số lần thử khi lỗi tạm (sau đó vòng chờ tự gửi lại / hỏi trạng thái job)
    JOB_ENDED = ("done", "failed", "review", "skipped", "paused", "requeued")    # job không còn do máy giữ ở lần chạy này

    def _can_hold(self) -> bool:
        """Được TREO thay vì báo lỗi: web có «login_hold», job có lần chạy, ĐÃ đăng nhập tài khoản khách (đã báo logged_in) và CHẮC CHƯA chạm tiền."""
        return (LOGIN_HOLD in self.features and self.run_no is not None and self.reached_nav and self.session == "in"
                and not self.money_touched())

    def _hold_points(self) -> list:
        """Các chỗ «tiếp tục từ bước…» được, theo thứ tự: mọi bước của chặng vào gói + lối vào chặng mua (bước «Mua» đầu tiên = bắt đầu mua
        như sau khi vào xong danh sách gói: kiểm hộp đè / gói «1 lần» rồi mua — mốc tiền vẫn do luồng mua đặt như thường). Không liệt kê các bước
        mua sau đó: vào giữa chặng mua là bỏ qua các chốt trước cú bấm ô gói (không có bảng mua mở sẵn, chữ kết quả cũ…)."""
        pts = [("nav", i) for i in range(len(self.steps.get("nav") or []))]
        if pts and self._reopen_steps():
            pts.insert(0, ("reopen", 0))
        if self.steps.get("purchase"):
            pts.append(("purchase", 0))
        return pts

    def _hold_list(self, at):
        """(các chỗ, các nhãn) gửi web khi treo — tối đa HOLD_STEPS_MAX chỗ (kịch bản dài hơn: một khung quanh chỗ hỏng `at`)."""
        pts = self._hold_points()
        if len(pts) > HOLD_STEPS_MAX:
            k = pts.index(at) if at in pts else 0
            lo = max(0, min(k - HOLD_STEPS_MAX // 2, len(pts) - HOLD_STEPS_MAX))
            pts = pts[lo:lo + HOLD_STEPS_MAX]
        return pts, [hold_label(ph, i, self.steps[ph][i] if ph in self.steps else None) for ph, i in pts]

    def _launch_app(self) -> str:
        """Tên app của bước mở game trong «đoạn mở game» của Đăng nhập ("" nếu không có)."""
        return next((str(st.get("app")).strip() for st in open_prefix(self.steps.get("login") or [])
                     if st.get("type") == "launch" and str(st.get("app") or "").strip()), "")

    def _reopen_steps(self) -> list:
        """Lối vào «Mở lại game (không đăng nhập lại)» cho game văng / máy ra màn chính lúc treo: mở app KHÔNG `fresh` rồi làm nốt các bước chờ / dọn
        hộp thoại của chính «đoạn mở game» tới bước chờ MÀN TIÊU ĐỀ; xong thì chạy chặng vào gói từ đầu. [] khi kịch bản không bật
        (`orders.hold_relaunch` — mặc định TẮT: CHƯA ĐO game mở lại có còn ở tài khoản của khách không) hoặc không đủ dữ liệu (thiếu tên app / bước
        chờ màn tiêu đề / đoạn đó có bước khác loại)."""
        pre, title = open_prefix(self.steps.get("login") or []), self._title_text()
        if not (self.hold_relaunch and self._launch_app() and title):
            return []
        k = next(i for i, st in enumerate(pre) if st.get("type") == "launch" and str(st.get("app") or "").strip())
        end = next((i for i, st in enumerate(pre) if i > k and st.get("type") in ("wait_text", "assert_text") and str(st.get("text") or "") == title), None)
        if end is None or any(st.get("type") not in ("tap_if", "wait", "wait_text", "assert_text") for st in pre[k + 1:end + 1]):
            return []
        return [{"type": "launch", "app": self._launch_app()}] + [dict(st) for st in pre[k + 1:end + 1]]

    def _reopen_stage(self, vars):
        """Chạy _reopen_steps. None = đang ở màn tiêu đề; Outcome = hỏng (treo lại)."""
        steps = self._reopen_steps()
        stepexec.watch_phase(self.nav, HOLD_REOPEN, len(steps))
        ok, why, _, _ = stepexec.run_steps(self.nav, steps, vars, self.abort)
        if ok:
            return None
        out = self._finalize("Không mở lại được game: " + why, fault=True)
        out.hold_at = ("reopen", 0)
        return out

    @staticmethod
    def _first_pt(pts):
        return next((p for p in pts if p[0] != "reopen"), pts[0])

    def _hold_sig(self) -> str:
        """Dấu NỘI DUNG các bước tiếp tục được (chặng vào gói + chặng mua): kịch bản bị sửa trong lúc treo → dấu khác → không chạy bước cũ."""
        import hashlib
        body = json.dumps([self.steps.get("nav") or [], self.steps.get("purchase") or []] + ([self._reopen_steps()] if self._reopen_steps() else []),
                          ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(body.encode("utf-8")).hexdigest()[:16]

    def _hold_save(self, rec):
        """Lưu (rec) / xoá (None) bản ghi treo: sổ đơn của máy (bền qua lần khởi động lại) + hiện ở app. Lưu không được → ném lỗi lên.
        Bản ghi KHÔNG ở trạng thái chờ lệnh (đang gửi lời treo / vừa nhận lại job / đang chạy tiếp…) → app không nhận lời «tiếp tục» nữa; lời nào
        còn đọng (bấm khi máy còn chờ lệnh ở lần treo TRƯỚC) bị bỏ NGAY SAU khi lưu — không bao giờ tự chạy tiếp ở lần treo sau."""
        self._hold_rec = rec
        if rec is not None:
            rec["seq"] = max(int(rec.get("seq") or 0), self.seq)     # ảnh đã gửi của lần chạy này: lần sau (khởi động lại) đếm tiếp, không ghi đè
        if self.on_hold is not None:
            self.on_hold(dict(rec) if rec is not None else None)
        if (rec is None or rec.get("state") != "waiting") and self.hold_request is not None:
            old = self.hold_request()
            if old:
                self._say("Bỏ lời «tiếp tục từ bước «%s»» bấm lúc máy đã thôi chờ lệnh (quản trị vừa xử lý / máy đang chạy tiếp) — bấm lại khi "
                          "máy chờ lệnh nếu cần" % old, "warn")

    def _hold_status(self, rec, extra=""):
        extra = " — ".join(x for x in ({"open": "bảng mua App Store ĐANG MỞ", "maybe": "bảng mua App Store có thể đang mở"}.get(rec.get("sheet")), extra) if x)
        self._status("%s (bước «%s»)%s" % (HOLD_WAITING, rec.get("step") or "?", (" — " + extra) if extra else ""))

    def _stopping(self) -> bool:
        try:
            return bool((self.abort and self.abort()) or (self.hold_stop and self.hold_stop()))
        except Exception:
            return False

    def _hold_nap(self, sec: float) -> bool:
        """Nghỉ trong vòng treo (không đụng máy); True = người vận hành bấm Dừng / có lời «tiếp tục» trên app — thôi nghỉ."""
        end = time.time() + sec
        while time.time() < end:
            if self._stopping():
                return True
            if self.hold_request is not None and getattr(self.hold_request, "pending", lambda: False)():
                return True
            time.sleep(min(0.1, max(0.0, end - time.time())))
        return self._stopping()

    def _reset_buy(self):
        """Trước mỗi lần chạy TIẾP sau khi treo (chắc chưa mua gì — _can_hold): bỏ kết quả xét gói của lần trước (chặng mua chạy lại từ đầu)."""
        assert not self.money_touched()
        self.results, self._skip, self.once_proven, self._shot_scope = [], set(), False, ""

    def _after_login(self, vars, held=None) -> Outcome:
        """Chặng SAU đăng nhập: vào danh sách gói → mua. Lỗi ở chỗ chưa chạm tiền (bước vào gói hỏng, màn hình không như mong đợi, bảng mua không
        hiện / lệch giá, game báo lỗi trước cú bấm «Purchase» — Outcome.premark —, lỗi bất ngờ…) mà _can_hold() → TREO job trên web thay vì báo lỗi, chờ quản trị (web / Telegram) hoặc người vận hành (app) chọn «tiếp tục từ bước…»
        rồi chạy tiếp từ đó — giữ nguyên nhật ký, ảnh đã gửi, bộ đếm ảnh. `held`: tool nhận lại job đang treo (khởi động lại / Chạy lại).
        THỨ TỰ ƯU TIÊN (luật cũ thắng): «Dừng ngay» (Aborted), web đóng đơn / lần chạy khác (JobGone / StaleRun), phiên dùng lại sai User ID,
        gói «1 lần» đã mua (unavailable), đã chạm tiền → như cũ; còn lại (chưa chạm tiền, đã đăng nhập, web có login_hold) → treo. Web từ chối
        treo → như cũ.
        Trước khi chạy TIẾP từ bất cứ bước nào: có vẻ bảng mua App Store đang mở (_sheet_gate) → treo lại, không gửi lệnh nào xuống máy."""
        start, resumed = ("nav", 0), held is not None
        self._was_held = self._was_held or resumed
        if held is not None:
            go = self._hold_rejoin(held)
            if isinstance(go, Outcome):
                return go
            start = go
            self._reset_buy()
        while True:
            self._at = start
            sheet = self._sheet_gate(start) if resumed else ""
            if sheet:
                why = "bảng mua App Store %s mở sẵn — không chạy tiếp, chưa bấm gì" % ("đang" if sheet == "open" else "có thể đang")
                go = self._hold(start, why, "bảng mua mở sẵn, máy chưa bấm gì", sheet)
                if go is None:                           # web không nhận treo lại → như cũ
                    return self._finalize("Kẹt sau đăng nhập: " + why, fault=True)
                if isinstance(go, Outcome):
                    return go
                start = go
                continue
            if resumed and self._start_gate():
                why = "người vận hành vừa thao tác tay / Tạm dừng máy ngay trước khi chạy tiếp — chưa chạy bước nào"
                go = self._hold(start, why, HANDS_RACE)
                if go is None:
                    return self._finalize("Kẹt sau đăng nhập: " + why, fault=True)
                if isinstance(go, Outcome):
                    return go
                start = go
                continue
            err = None
            try:
                out = self._reopen_stage(vars) if start[0] == "reopen" else None
                if out is None and start[0] != "purchase":
                    self._at = ("nav", start[1])
                    out = self._nav_stage(vars, start[1])
                if out is None:
                    self._at = ("purchase", 0)
                    out = self._buy_stage(vars)
            except (stepexec.Aborted, JobGone, ReuseLost, StaleSession):
                raise
            except JobHolding:
                # web nói job ĐANG treo trong khi máy tưởng đang chạy tiếp → quay lại vòng treo (không bao giờ coi là «đơn đã đóng»)
                if self.money_touched():
                    raise
                go = self._hold_rejoin(self._hold_rec or {"at": list(self._at)})
                if isinstance(go, Outcome):
                    return go
                start, resumed = go, True
                self._reset_buy()
                continue
            except Exception as e:                       # lỗi bất ngờ giữa chặng (rớt cổng serial, lỗi cấu hình bước, web nạp lỗi…)
                if not self._can_hold():
                    raise
                err, out = e, None
            if out is not None:
                at = getattr(out, "hold_at", None)
                fault = getattr(out, "premark", False) or (out.fault and not out.halt and not out.reason and not out.setup)
                if at is False or not (out.result == "failed" and fault and self._can_hold()):
                    return out
                at = at or self._at or ("purchase", 0)
                kind = getattr(out, "hold_kind", "") or "bước không làm được / màn hình không như mong đợi (xem ảnh lỗi)"
                why = out.message
            else:
                at = self._at or ("nav", 0)
                kind = "lỗi máy (%s)" % err.__class__.__name__
                why = "%s: %s" % (err.__class__.__name__, err)
            go = self._hold(at, why, kind)
            if go is None:                               # web không nhận treo → như cũ
                if err is not None:
                    raise err
                out.halt = out.halt or bool(self._halt_why)
                return out
            if isinstance(go, Outcome):
                return go
            start, resumed = go, True
            self._reset_buy()

    def _sheet_seen(self, strict: bool = False) -> str:
        """Bảng mua App Store (bước `sheet` của kịch bản) có đang mở trên máy không — CHỈ NHÌN (tối đa SHEET_CLEAR_LOOKS lần), không gửi lệnh nào
        xuống máy (kể cả cất con trỏ). "open" = thấy ít nhất HAI dấu (chữ bảng nguyên dòng, nút nguyên dòng, tấm sáng) · "maybe" = một dấu,
        hoặc không đọc được màn hình · "" = không thấy / kịch bản không có bước bảng mua. `strict` (chặng vào gói — màn chính iPhone có nhãn
        «App Store», trang web nền trắng): chỉ nhận "open"."""
        st = next((x for x in self.steps.get("purchase") or [] if stepexec.is_sheet(x)), None)
        if st is None:
            return ""
        for k in range(self.SHEET_CLEAR_LOOKS):
            if k:
                stepexec._sleep(stepexec.LOOK_SETTLE)
            try:
                img = self.nav.e.screenshot()
                lines = self.nav.e.text_lines(img) or []
                signs = sum(sheet_signs(img, lines, st))
            except Exception:
                if strict:
                    continue
                return "maybe"
            if signs >= 2:
                return "open"
            if signs and not strict:
                return "maybe"
        return ""

    def _sheet_gate(self, start) -> str:
        """Trước khi chạy TIẾP đơn treo từ `start`: bảng mua mở sẵn thì KHÔNG chạy — cú bấm nào (ô gói, toạ độ, đóng banner, AI cứu bước) cũng có
        thể rơi vào nút «Purchase» của bảng khi đơn còn được coi là chưa chạm tiền. Vào chặng mua, hoặc lần treo vừa rồi đã thấy bảng: một dấu
        là đủ; vào một bước «Vào gói» khác: cần hai dấu (xem _sheet_seen)."""
        return self._sheet_seen(strict=start[0] != "purchase" and not (self._hold_rec or {}).get("sheet"))

    @_manual_door
    def _hold(self, at, why: str, kind: str, sheet: str | None = None):
        """Treo job ở chỗ `at` (chặng, chỉ số bước hỏng): ghi sổ, gửi ảnh lỗi, POST hold, rồi chờ lệnh (_hold_wait). Trả None = web KHÔNG nhận
        treo (làm như cũ), Outcome = dừng (quản trị kết thúc / máy dừng / đối soát), (chặng, chỉ số) = chạy tiếp từ đó.
        `sheet`: đã biết bảng mua App Store có mở không (_sheet_seen; None = nhìn ở đây). Đang mở → ghi rõ trong lời treo; KHÔNG tắt game / đóng
        bảng (phải giữ phiên đăng nhập của khách)."""
        box = self._was_held and self._held_box()
        self._was_held = True
        pts, labels = self._hold_list(at)
        if at not in pts:
            at = ("purchase", 0) if ("purchase", 0) in pts and at[0] == "purchase" else self._first_pt(pts) if pts else at
        if not pts:
            return None
        step = labels[pts.index(at)]
        msg = "Kẹt sau đăng nhập ở bước «%s» — %s" % (step, kind)
        self._say("Lỗi sau đăng nhập, CHƯA chạm bước mua (%s) → TREO đơn chờ quản trị xử lý (không huỷ, giữ tài khoản khách)" % why, "warn")
        if self._halt_why:
            self._say("Lỗi của MÁY (%s): quản trị kết thúc đơn này rồi thì máy sẽ DỪNG, không nhận đơn mới" % self._halt_why, "bad")
        self._flush_shots()                              # ảnh bằng chứng còn chờ (vd «login» / «game»)
        if sheet is None:
            sheet = self._sheet_seen(strict=at[0] != "purchase")
        if sheet:
            self._say(SHEET_NOTE[sheet], "bad")
        if box:
            self._say(BOX_NOTE, "bad")
        rec = {"job": str(self.jid), "ref": str(self.job.get("ref") or self.jid), "run": self.run_no, "at": list(at), "step": step,
               "steps": labels, "points": [list(p) for p in pts], "sig": self._hold_sig(), "seq": self.seq, "since": time.time(),
               "message": hold_message(msg, sheet, box), "base": msg, "sheet": sheet, "box": bool(box), "halt": self._halt_why, "app": self._launch_app(), "guard": self._guard(), "manual": False,
               "remote": "", "state": "sending", "ack": None, "resumed": None}
        self._hold_save(rec)                             # sổ đơn TRƯỚC khi gửi (tool tắt giữa chừng → lần sau biết job có thể đang treo)
        r = self._hold_send(rec)
        if r == "refused" or isinstance(r, Outcome):
            self._hold_save(None)
            return None if r == "refused" else r          # (như cũ: bộ chạy gửi ảnh lỗi kèm kết quả)
        # ảnh lỗi cho quản trị (kind «error» — nội bộ, không bao giờ tới khách): web nhận ảnh bình thường trong lúc treo. Treo lại nhiều lần:
        # chỉ gửi khi còn chỗ mà vẫn giữ đủ số thứ tự cho ảnh hoá đơn (web nhận tối đa 30 ảnh mỗi lần chạy — _room)
        if self._room():
            try:
                self._upload("error", tries=1, timeout=15)
            except StaleRun:
                raise
            except Exception:
                pass
        else:
            self._say("Bỏ ảnh lỗi của lần treo này: giữ chỗ cho ảnh hoá đơn (web nạp nhận tối đa %d ảnh mỗi lần chạy)" % self.IMAGE_SEQ_MAX, "warn")
        self._hold_save(rec)
        return self._hold_wait(rec)

    def _guard(self):
        """Chữ của bảng mua / hộp mật khẩu theo kịch bản — app không cho thao tác tay khi màn hình có chúng (manual_gate)."""
        st = next((x for x in self.steps.get("purchase") or [] if stepexec.is_sheet(x)), None)
        return {k: str(st.get(k) or "") for k in ("sheet", "text", "confirm")} if st else None

    def _door(self, what):
        getattr(self.hold_request, what, lambda: None)()

    def _hands(self, rec) -> bool:
        """Người vận hành ĐÃ (có thể) đụng tay vào máy trong lần treo này: thao tác qua app, hoặc máy đang / vừa «Tạm dừng» (cầm iPhone xử lý). Họ có
        thể đã TỰ MUA gói cho khách → chỉ chạy tiếp khi có NGƯỜI ở app xác nhận «chưa mua tay»; lệnh từ xa (web / Telegram) không đủ. Cờ nằm trong
        bản ghi treo (bền qua khởi động lại)."""
        hr = self.hold_request
        if getattr(hr, "hands", False) or getattr(hr, "is_paused", lambda: False)():
            rec["manual"] = True
        return bool(rec.get("manual"))

    def _hold_send(self, rec):
        """POST hold. Trả "holding" (web đã treo) | "unknown" (lỗi tạm / mất phản hồi — vòng chờ hỏi lại trạng thái job rồi gửi lại) |
        "refused" (web từ chối rõ: làm như cũ) | Outcome (đối soát: web nói job đã tới bước mua). stale_run → StaleRun; job không còn của máy →
        JobGone. KHÔNG đi qua gone_error (mọi 409 ở đó là «đơn đã đóng»)."""
        try:
            r = call_retry(lambda: self.gw.hold(self.jid, self.run_no, rec["step"], rec["steps"], rec.get("message")),
                           tries=self.HOLD_SEND_TRIES, sleep=lambda s: stepexec._sleep(s, self.abort))
        except stepexec.Aborted:
            return "unknown"
        except GatewayError as e:
            if e.error == "stale_run":
                raise StaleRun(str(e.body.get("run") or ""))
            if e.kind == "gone":
                raise JobGone(e.body.get("status") or e.error)
            if e.error in ("purchase_touched", "touched"):
                self._say("Web nạp không cho treo: %s → đơn chuyển ĐỐI SOÁT, máy giữ" % e.vi(), "bad")
                out = self._finalize("Web nạp không cho treo «kẹt sau đăng nhập» vì job đã tới bước mua theo web (%s) — cần đối soát" % e.error)
                out.result = "review"
                return out
            if e.error == "already_holding":
                self._say("Web nạp báo job ĐANG treo ở bước khác — giữ treo, chờ lệnh", "warn")
                rec["state"] = "waiting"
                self._hold_status(rec)
                self._hold_save(rec)
                return "holding"
            if e.retryable or e.status == 401 or e.kind == "holding":
                self._say("Gửi treo chưa có trả lời rõ (%s) — giữ treo, hỏi lại web nạp" % e.vi(), "warn")
                return "unknown"
            self._say("Web nạp không nhận treo (%s) — làm như cũ" % e.vi(), "warn")
            return "refused"
        if (r or {}).get("status") != "holding":
            self._say("Web nạp trả lời lạ khi treo (%s) — hỏi lại trạng thái job" % str((r or {}).get("status") or "?")[:40], "warn")
            return "unknown"
        rec["state"] = "waiting"
        self._hold_status(rec)                           # trạng thái máy đổi CÙNG lúc với ô «Tiếp tục từ bước…» của app
        self._hold_save(rec)
        self._say("Đơn đang TREO trên web ở bước «%s» — chờ quản trị: tiếp tục từ một bước / nạp tay / huỷ + hoàn" % rec["step"], "warn")
        return "holding"

    @_manual_door
    def _hold_rejoin(self, held):
        """Tool nhận LẠI job đang treo (khởi động lại / Chạy lại): `held` = bản ghi trong sổ đơn (hoặc dựng từ `job.hold` của web). Ảnh đếm
        tiếp (không ghi đè ảnh đã gửi của lần chạy này). Vào vòng chờ: job còn treo → chờ lệnh; job đã hết treo (vd tool tắt ngay sau khi xác
        nhận lệnh / đang chạy tiếp) → treo LẠI (không tự chạy tiếp sau khi khởi động lại)."""
        self._was_held = True
        rec = dict(held)
        try:
            self.seq = max(self.seq, int(rec.get("seq") or 0), self._seq_on_web())
        except (TypeError, ValueError):
            self.seq = max(self.seq, self._seq_on_web())
        rec.setdefault("job", str(self.jid))
        rec.setdefault("ref", str(self.job.get("ref") or self.jid))
        rec["run"] = self.run_no
        # sau khi khởi động lại KHÔNG tự chạy tiếp: mã lệnh đã gửi dở (tool tắt ngay sau khi xác nhận) bỏ — job hết treo thì treo LẠI, quản trị ra
        # lệnh lại (màn hình có thể đã khác sau lần tắt)
        rec["state"], rec["ack"], rec["remote"] = "rejoin", None, ""
        rec["app"], rec["guard"] = self._launch_app(), self._guard()
        self._halt_why = str(rec.get("halt") or "")
        self._say("Nhận lại đơn đang TREO «kẹt sau đăng nhập» (bước «%s») — không đăng nhập lại, không đăng xuất; chờ quản trị" % (rec.get("step") or "?"), "warn")
        self._hold_save(rec)
        return self._hold_wait(rec)

    def _seq_on_web(self) -> int:
        """Số thứ tự ảnh lớn nhất web đã có cho LẦN CHẠY này (khoá lưu = (run − 1) × 30 + seq) — để ảnh gửi sau không ghi đè ảnh cũ."""
        base = ((self.run_no or 1) - 1) * self.IMAGE_SEQ_MAX
        best = 0
        for im in self.job.get("images") or []:
            try:
                k = int((im or {}).get("seq") or 0) - base
            except (TypeError, ValueError, AttributeError):
                continue
            if 1 <= k <= self.IMAGE_SEQ_MAX:
                best = max(best, k)
        return best

    def _hold_target(self, rec, label: str):
        """Nhãn bước được chọn → (chặng, chỉ số) theo kịch bản HIỆN TẠI; hoặc (None, lý do) khi không được chạy: kịch bản đã đổi kể từ lúc treo
        (dấu nội dung khác / nhãn không còn), bước lạ, hay phiên dùng lại chưa được kiểm User ID lần hai mà bước chọn đã qua màn tiêu đề."""
        pts, labels = self._hold_list(tuple(rec.get("at") or ("nav", 0)))
        if (rec.get("sig") and rec["sig"] != self._hold_sig()) or label not in labels:
            return None, "changed"
        pt = pts[labels.index(label)]
        if self.reused and not self._uid_checked and self._title_idx() is not None and \
                (pt[0] == "purchase" or pt[1] > self._title_idx()):
            return None, ("phiên dùng lại chưa kiểm lại User ID trên màn tiêu đề — chọn bước «%s» hoặc trước đó"
                          % hold_label("nav", self._title_idx(), self.steps["nav"][self._title_idx()]))
        return pt, ""

    def _title_idx(self):
        """Chỉ số bước chờ / kiểm chữ MÀN TIÊU ĐỀ trong chặng vào gói (chỗ đọc User ID lần hai của phiên dùng lại), None nếu không có."""
        title = self._title_text()
        for i, st in enumerate(self.steps.get("nav") or []):
            if isinstance(st, dict) and st.get("type") in ("wait_text", "assert_text") and title and str(st.get("text") or "") == title:
                return i
        return None

    def _hold_wait(self, rec):
        """VÒNG TREO: máy giữ tài khoản khách, không đụng máy, không nhận đơn khác (bộ chạy vẫn gửi nhịp tim — job trong `active`). Hỏi
        GET jobs/{id} mỗi HOLD_POLL giây:
          * `hold.command` mới → hold/ack → chạy tiếp từ bước đó (mã sai / hết hạn → vẫn treo, chờ lệnh mới);
          * người vận hành bấm «Tiếp tục từ bước…» trên app → hold/resume → chạy tiếp;
          * job đã kết thúc trên web (quản trị «đã nạp tay» / «huỷ + hoàn») → Outcome(ended): bộ chạy đăng xuất rồi nhận đơn mới;
          * job còn giao cho máy mà KHÔNG treo (lời treo chưa tới / tool tắt sau khi xác nhận lệnh) → treo lại;
          * mất mạng → vẫn treo, hỏi lại; người vận hành bấm Dừng → Outcome(held): rời vòng, job VẪN treo trên web.
        Lệnh tiếp tục mà kịch bản đã đổi kể từ lúc treo → không chạy bước cũ: treo LẠI với danh sách bước mới + lời báo rõ.
        Trả (chặng, chỉ số) để chạy tiếp, hoặc Outcome."""
        tried = set()                                    # mã lệnh web đã từ chối (không gửi lại)
        lost = 0
        while True:
            if self._stopping():
                return self._hold_held(rec)
            req = self.hold_request() if self.hold_request is not None else None
            if req:
                self._door("close")                      # (chờ thao tác tay đang dở xong; từ đây không nhận thao tác tay mới)
                go = self._hold_operator(rec, req, bool(getattr(self.hold_request, "confirmed", False)))
                if go is not None:
                    return go
                self._door("open")
                continue
            try:
                j = self.gw.job(self.jid)
            except GatewayError as e:
                if e.kind == "gone":
                    return self._hold_ended(rec, "không còn do máy này giữ (%s)" % e.error)
                lost += 1
                self._hold_status(rec, "mất kết nối web nạp (%s) — vẫn treo, thử lại" % e.vi()[:80])
                if lost == 1:
                    self._say("Đang treo mà không hỏi được web nạp (%s) — vẫn giữ tài khoản khách, thử lại" % e.vi(), "warn")
                self._hold_nap(self.HOLD_POLL)
                continue
            if lost:
                self._say("Hỏi lại được web nạp — đơn vẫn do máy giữ")
                lost = 0
            cur = run_of((j or {}).get("run")) or 1
            if self.run_no is not None and cur > self.run_no:
                raise StaleRun(str(cur))
            st = str((j or {}).get("status") or "")
            if st in self.JOB_ENDED:
                return self._hold_ended(rec, st)
            h = (j or {}).get("hold") if isinstance((j or {}).get("hold"), dict) else None
            if h is not None:
                note = ("kịch bản đã đổi kể từ lúc treo: lệnh tiếp tục sẽ được TREO LẠI với danh sách bước mới"
                        if rec.get("sig") and rec["sig"] != self._hold_sig() else "")
                if rec.get("state") != "waiting" or h.get("step") != rec.get("step") or list(h.get("steps") or []) != list(rec.get("steps") or []):
                    # web đang treo (lời treo đã tới dù mất phản hồi / nhận lại job sau khởi động lại / web treo theo danh sách khác) → theo web
                    rec.update(state="waiting", step=str(h.get("step") or rec.get("step") or ""), steps=list(h.get("steps") or rec.get("steps") or []))
                    if rec.get("ack"):
                        rec["ack"] = None
                    self._hold_status(rec, note)             # trạng thái máy đổi CÙNG lúc với ô «Tiếp tục từ bước…» của app
                    self._hold_save(rec)
                self._hold_status(rec, note)
                cmd = h.get("command") if isinstance(h.get("command"), dict) else None
                tok = str((cmd or {}).get("token") or "")
                if cmd and tok and tok not in tried:
                    self._door("close")                  # rồi mới xét «đã có thao tác tay»: không thao tác nào lọt vào giữa lúc xét và lúc chạy tiếp
                    if not self._hands(rec):
                        go = self._hold_ack(rec, tok, str(cmd.get("step") or ""), tried)
                        if go is not None:
                            return go
                        self._door("open")
                        continue
                    self._door("open")
                self._hold_remote(rec, str(cmd.get("step") or "?") if (cmd and tok and tok not in tried) else "")
            else:
                # job còn giao cho máy ở lần chạy này mà KHÔNG treo
                self._door("close")
                if rec.get("ack") and self._hands(rec):
                    rec["ack"] = None                    # đã xác nhận lệnh từ xa nhưng sau đó có thao tác tay → treo lại, người ở app xác nhận
                if rec.get("ack"):
                    go = self._hold_ack(rec, rec["ack"], "", tried)          # xác nhận lại ĐÚNG mã đã gửi (mất phản hồi / tool tắt ngay sau đó)
                    if go is not None:
                        return go
                    self._door("open")
                    continue
                why = {"sending": "", "rejoin": "tool khởi động lại khi đơn đang chạy tiếp sau lần treo trước"}.get(
                    rec.get("state"), "web nạp báo đơn không còn treo")
                again = self._hold_again(rec, why)
                if again is not None:
                    return again
                self._door("open")
                continue
            self._hold_nap(self.HOLD_POLL)

    def _hold_remote(self, rec, step: str):
        """Lệnh «tiếp tục» TỪ XA đang chờ mà máy không nhận (đã có thao tác tay / đang Tạm dừng — _hands): không ack, không chạy; ghi nhật ký MỘT lần
        + hiện ở app. `step` = "" → không (còn) lệnh nào chờ."""
        if rec.get("remote", "") == step:
            return
        rec["remote"] = step
        if step:
            self._say("Có lệnh tiếp tục TỪ XA (bước «%s») đang chờ nhưng máy đã có thao tác tay / đang Tạm dừng → KHÔNG tự chạy: người vận hành xác nhận "
                      "tại app («Tiếp tục từ bước…»); không xác nhận thì lệnh tự hết hạn" % step, "warn")
        self._hold_save(rec)

    def _hold_again(self, rec, why: str = ""):
        """Job còn giao cho máy mà web không treo (lời treo chưa tới / đã xác nhận lệnh rồi tool tắt / kịch bản đổi): gửi lại lời treo theo kịch
        bản HIỆN TẠI (chỗ hỏng cũ). Trả None = đang treo (vòng chờ đi tiếp) | Outcome (web từ chối → lỗi như cũ / đối soát)."""
        at = tuple(rec.get("at") or ("nav", 0))
        pts, labels = self._hold_list(at)
        if not pts:
            return self._finalize("Kẹt sau đăng nhập nhưng kịch bản không còn bước nào để tiếp tục — %s" % (rec.get("message") or ""), fault=True)
        if at not in pts:
            at = self._first_pt(pts)
        changed = bool(rec.get("sig")) and rec["sig"] != self._hold_sig()
        step = labels[pts.index(at)]
        msg = rec.get("base") or rec.get("message") or ("Kẹt sau đăng nhập ở bước «%s»" % step)
        rec.setdefault("base", msg)                      # lời gốc của lần treo (các lần treo lại không chồng tiền tố lên nhau)
        if changed:
            msg = "Kịch bản đã đổi trong lúc treo — không chạy bước cũ; chọn lại bước theo danh sách mới. " + msg
        elif why:
            msg = "Treo lại (%s). %s" % (why, msg)
        rec.update(at=list(at), step=step, steps=labels, points=[list(p) for p in pts], sig=self._hold_sig(), message=hold_message(msg, rec.get("sheet"), bool(rec.get("box"))),
                   state="sending", ack=None, resumed=None, remote="")
        self._hold_save(rec)
        r = self._hold_send(rec)
        if r == "refused":
            self._hold_save(None)
            return self._finalize("Kẹt sau đăng nhập, web nạp không nhận treo lại — %s" % (rec.get("message") or ""), fault=True)
        if isinstance(r, Outcome):
            self._hold_save(None)
            return r
        if r == "unknown":
            self._hold_nap(self.HOLD_POLL)
        return None

    def _hold_ack(self, rec, token: str, step: str, tried: set):
        """Xác nhận lệnh «tiếp tục từ bước…» của quản trị. Trả (chặng, chỉ số) để chạy tiếp | None (vẫn treo — vòng chờ đi tiếp)."""
        rec["ack"] = token
        self._hold_save(rec)                             # mã đã gửi đi: tool tắt / mất phản hồi → lần sau xác nhận lại đúng mã này
        try:
            r = call_retry(lambda: self.gw.hold_ack(self.jid, self.run_no, token), tries=2, sleep=lambda s: stepexec._sleep(s, self.abort))
        except stepexec.Aborted:
            return None
        except GatewayError as e:
            if e.error == "stale_run":
                raise StaleRun(str(e.body.get("run") or ""))
            if e.retryable:
                self._say("Xác nhận lệnh tiếp tục chưa có trả lời (%s) — thử lại" % e.vi(), "warn")
                self._hold_nap(min(self.HOLD_POLL, 3.0))
                return None
            tried.add(token)
            rec["ack"] = None
            self._hold_save(rec)
            self._say("Web nạp không nhận xác nhận lệnh tiếp tục (%s) — KHÔNG chạy, vẫn treo chờ lệnh mới" % (e.error or e.vi()), "warn")
            return None
        label = str((r or {}).get("step") or step)
        self._say("Nhận lệnh của quản trị: tiếp tục từ bước «%s»%s" % (label, " (xác nhận lại — lần trước mất phản hồi)" if (r or {}).get("replayed") else ""), "ok")
        return self._hold_go(rec, label, "lệnh của quản trị")

    def _hold_operator(self, rec, label: str, confirmed: bool = False):
        """Người vận hành bấm «Tiếp tục từ bước…» trên app: báo web (hold/resume) TRƯỚC khi chạy. Trả (chặng, chỉ số) | None (vẫn treo)."""
        if label not in (rec.get("steps") or []):
            self._say("Không tiếp tục: bước «%s» không có trong danh sách đã báo lúc treo" % label, "warn")
            return None
        if rec.get("state") != "waiting":
            self._say("Chưa tiếp tục được: web nạp chưa xác nhận đơn đang treo — chờ một nhịp rồi bấm lại", "warn")
            return None
        if self._hands(rec) and not confirmed:
            self._say("Chưa tiếp tục: máy đã có thao tác tay — phải xác nhận «chưa tự mua gói bằng tay» ở app", "warn")
            return None
        pt, why = self._hold_target(rec, label)
        if pt is None and why != "changed":
            self._say("Không tiếp tục từ bước «%s»: %s" % (label, why), "warn")
            return None
        try:
            call_retry(lambda: self.gw.hold_resume(self.jid, self.run_no, label), tries=2, sleep=lambda s: stepexec._sleep(s, self.abort))
        except stepexec.Aborted:
            return None
        except GatewayError as e:
            if e.error == "stale_run":
                raise StaleRun(str(e.body.get("run") or ""))
            if e.error == "not_holding":
                self._say("Web nạp báo đơn không còn treo (quản trị vừa xử lý / lệnh web vừa được nhận) — đọc lại trạng thái đơn", "warn")
            else:
                self._say("Web nạp không nhận «tiếp tục» (%s) — vẫn treo" % (e.error if not e.retryable else e.vi()), "warn")
            return None
        self._say("Người vận hành bấm tiếp tục từ bước «%s» (web nạp đã ghi nhận)" % label, "ok")
        return self._hold_go(rec, label, "người vận hành", getattr(self.hold_request, "confirmed_at", None) if confirmed else None)

    def _book(self):
        """Khoá chung với chỗ đánh dấu thao tác tay / Tạm dừng (runner.HoldRequests.book)."""
        return getattr(self.hold_request, "book", None) or contextlib.nullcontext()

    def _snap(self):
        return getattr(self.hold_request, "snap", lambda: None)()

    def _touched_since(self, seen) -> bool:
        return seen is not None and getattr(self.hold_request, "touched_since", lambda s: False)(seen)

    def _start_gate(self) -> bool:
        """NGAY TRƯỚC bước đầu tiên của lần chạy tiếp (sau khi nhìn bảng mua — mất cả chục giây): True = người vận hành vừa thao tác tay / Tạm dừng kể từ
        lúc quyết định chạy (_hold_go) → không chạy. Xét dưới khoá chung: thao tác tay hoặc tới trước (thấy ở đây), hoặc tới sau khi đơn đã chạy."""
        with self._book():
            hit = self._touched_since(self._go_at)
            self._go_at = None
            return hit

    def _hold_go(self, rec, label: str, who: str, confirmed_at=None):
        """Web đã hết treo (ack / resume 200): chạy tiếp từ `label` — hoặc, khi không được chạy (kịch bản đổi…), TREO LẠI ngay với danh sách mới."""
        pt, why = self._hold_target(rec, label)
        if pt is None:
            self._say("KHÔNG chạy bước «%s» (%s): %s → treo lại" % (label, who,
                      "kịch bản đã đổi kể từ lúc treo (số bước / nội dung bước khác)" if why == "changed" else why), "bad")
            again = self._hold_again(rec, "" if why == "changed" else "không chạy bước «%s»: %s" % (label, why))
            if again is not None:
                return again
            return None
        with self._book():
            # xét LẠI sau khi web trả lời (chờ phản hồi có thể vài giây tới cả phút), cùng khoá với chỗ đặt cờ: lệnh từ xa → chưa từng có thao tác tay;
            # người ở app đã xác nhận → không có thao tác tay nào SAU lời xác nhận
            hit = self._touched_since(confirmed_at) if confirmed_at is not None else self._hands(rec)
            if not hit:
                rec.update(state="running", ack=None, resumed=label, remote="")
                if self.hold_request is not None and hasattr(self.hold_request, "hands"):
                    self.hold_request.hands = False      # (đã xác nhận, hoặc chưa hề có) — lần treo sau tính lại từ đầu
                self._go_at = self._snap()
        if not hit:
            # (ghi sổ NGOÀI `book`: thao tác tay lọt vào từ đây tới bước đầu tiên thì _start_gate bắt). Sổ đơn vẫn «đang treo»: tool tắt giữa lúc chạy
            # tiếp → lần sau treo lại, không tự chạy
            self._hold_save(rec)
        if hit:
            rec["manual"] = True
            self._say("KHÔNG chạy bước «%s» (%s): người vận hành vừa thao tác tay / Tạm dừng máy đúng lúc nhận lệnh → treo lại; lệnh đó coi như ĐÃ DÙNG — "
                      "xác nhận ở app rồi «Tiếp tục từ bước…»" % (label, who), "bad")
            return self._hold_again(rec, HANDS_RACE)
        self._status("Tiếp tục từ bước «%s» (%s)" % (label, who))
        return tuple(pt)

    def _hold_ended(self, rec, st: str) -> Outcome:
        # (KHÔNG xoá bản ghi treo ở đây: game còn ở tài khoản khách. Bộ chạy bỏ nó sau khi đã dọn sạch máy — app tắt / dọn hỏng giữa chừng thì máy vẫn giữ)
        what = {"done": "«đã nạp tay → hoàn tất»", "failed": "«huỷ + hoàn tiền» / chuyển xử lý tay"}.get(st, "trạng thái «%s»" % st)
        self._say("Quản trị đã kết thúc đơn đang treo trên web (%s) — máy chạy bước kết thúc (đăng xuất tài khoản khách) rồi nhận đơn mới" % what, "warn")
        return Outcome(None, "Đơn treo «kẹt sau đăng nhập» đã được quản trị xử lý trên web (%s) — không báo kết quả%s" % (
            what, ("; máy DỪNG: " + self._halt_why) if self._halt_why else ""), session="in", ended=st or "gone", halt=bool(self._halt_why))

    def _hold_held(self, rec) -> Outcome:
        self._say("Người vận hành dừng máy khi đơn đang TREO — đơn vẫn treo trên web, máy giữ tài khoản khách (Chạy lại để tiếp tục chờ quản trị)", "warn")
        return Outcome(None, "Đơn đang TREO «kẹt sau đăng nhập» ở bước «%s» — máy dừng, giữ tài khoản khách; bấm Chạy lại kịch bản nhận đơn "
                       "để máy tiếp tục chờ quản trị" % (rec.get("step") or "?"), session="in", held=str(rec.get("step") or "?"))

    def _buy_stage(self, vars) -> Outcome:
        """Chặng MUA (từ «3a» tới hết đơn) — đã ở danh sách gói. Mốc chạm tiền (_marked / risky / bought) do chính chặng này đặt."""
        self._at = ("purchase", 0)
        if self.hold_resume is not None:
            self._check_config(vars)                     # đơn treo nhận lại: chưa kiểm lần nào ở lần chạy này (thiếu → treo lại, chưa chạm gì)

        # 3a) hộp đè lên danh sách gói (luật «trước khi mua» — vd «Show Ad Rewards?»): xử lý MỘT lần, TRƯỚC khi tìm / kiểm ô gói nào và trước
        #     lần chạm mua đầu tiên của đơn
        out = self._clear_before_buy()
        if out is not None:
            return out

        # 3b) web nạp có «unavailable_refund»: kiểm MỌI gói «1 lần» TRƯỚC khi chạm luồng mua — gói đã được tài khoản mua trước đó (CHỨNG MINH
        #     được ô gói không có) thì bỏ qua gói đó (web hoàn gói đó), mua các gói còn lại; không chắc → lỗi máy, không mua gì
        out = self._precheck_once(vars)
        if out is not None:
            return out
        buy_items = [it for it in self.job.get("items") or [] if id(it) not in self._skip]

        # 4) mua từng gói
        for item in buy_items:
            qty = int(item.get("qty") or 1)
            res = {"code": item.get("code"), "qty_done": 0, "status": "done", "message": ""}
            self.results.append(res)
            name = item.get("name") or item.get("code")
            pv = dict(vars)                             # biến dùng trong bước mua: thêm thông tin gói
            pv.update(self._pkg_vars(item))
            # nhận diện ô của gói (cards.py): dòng mốc của pool + chữ phụ / quét hết của gói — bước tìm ô gói (kiểm «còn 1 lượt», bấm mua) dùng
            self.nav.card_ident = self._ident(item)
            if str(item.get("limit_type") or "multi") == "once":
                # gói «1 lần»: ô gói phải CÒN trên cửa hàng và trong ô có chữ «Remaining: 1» — mua rồi thì game ẩn ô / hết lượt → báo luôn,
                # không bấm gì (chưa mất tiền)
                with stepexec.careful_ocr(self.nav):    # kiểm ô gói của đơn thật: chỉ bộ đọc chính (như giai đoạn mua)
                    left, why_once = self._once_left(item, pv)
                if left is None:                         # máy không ở cửa hàng → lỗi máy (không phải «đã mua»), chưa chạm luồng mua
                    res["status"], res["message"] = "failed", why_once
                    return self._finalize("%s: %s" % (name, why_once), fault=True)
                if not left:
                    res["status"], res["message"] = "unavailable", why_once
                    self._say("%s: %s" % (name, why_once), "bad")
                    return self._finalize("%s: %s" % (name, why_once))
            # MỐC TIỀN (chủ dự án chốt 2026-12-22): kịch bản khai bước `money: true` (eFootball: nút «Purchase» của bảng App Store) → «purchasing»
            # + ghi sổ «bắt đầu mua» dời tới NGAY TRƯỚC cú chạm có thể làm Apple trừ tiền; lỗi trước đó (bảng mua không hiện, giá bảng lệch…) là
            # «thất bại» thường, không đối soát. Kịch bản không khai → như cũ: ngay trước bước mua đầu tiên (bấm ô gói).
            lazy = stepexec.money_index(self.steps["purchase"]) is not None
            for n in range(qty):
                def mark(name=name, n=n, qty=qty):
                    # gateway còn coi đơn đang chạy thì mới được mua (409 → JobGone, dừng trước khi tốn tiền)
                    self._progress("purchasing", "Đang mua %s (%d/%d)" % (name, n + 1, qty))
                    if not self._marked:
                        self._marked = True
                        if self.on_purchase_start:
                            self.on_purchase_start()    # ghi sổ cục bộ (fsync) TRƯỚC khi chạm vào nút có thể trừ tiền
                if not lazy:
                    mark()
                self._shot_scope = "%s#%d" % (item.get("code"), n + 1)       # ảnh «store» mỗi lần mua một ảnh
                self._card_tapped, self._buying = False, str(name)
                self._buy_turn = turn = self._turn_label(name, n, qty)
                with stepexec.careful_ocr(self.nav):        # giai đoạn MUA: chỉ đọc chữ bằng bộ đọc chính (không dùng đường nhanh)
                    verdict, why = self._buy_one(item, pv, mark if lazy else None)
                if verdict == "ok":
                    res["qty_done"] += 1
                    self.bought += 1
                    self._halt_why = self._buying = self._buy_turn = ""
                    lost = None
                    try:
                        self._prove()                        # «đã mua gói này» nằm trên đĩa trước mọi việc khác
                    except LedgerLost as e:
                        lost = e                             # ảnh hoá đơn (không chạm máy) vẫn lấy nốt ở dưới, rồi mới dừng
                    if self.nav is not None and getattr(self.nav, "card_blockers", None):
                        self.nav.card_blockers = [a for r in self._buy_blockers() for a in r["alts"]]     # (xem _buy_blockers: đã mua được một gói)
                    self._say("Đã mua %s (%d/%d)" % (name, n + 1, qty), "ok")
                    bill = self._capture("bill")             # chụp «Purchase Successful» NGAY, rồi mới gửi ảnh chờ («store») và bill
                    self._flush_shots()
                    self._upload("bill", data=bill)
                    if lost is not None:
                        raise lost
                    won = (self._rc or {}).get("won")
                    if won:                                  # kết luận sau khi gỡ hộp lỗi mua: số coin đã đối chiếu chắc ở đó
                        self._coin_prev = self._coin_due = self._rc["old"] + self._rc["coins"]
                        self._coin_note(turn, self._rc["old"], self._coin_prev)
                    elif self._no_apple:                     # không có hộp Apple, tính theo coin A → B: số cũ + cỡ gói đã đối chiếu chắc ở đó (_coin_instead)
                        self._coin_prev = self._coin_due = self._coin_seen + self._coin_pack
                        self._coin_note(turn, self._coin_seen, self._coin_prev)
                    else:
                        self._coin_after(turn, self._look_img)
                    last = item is buy_items[-1] and n == qty - 1
                    # «Sau khi mua» (đóng hộp «nạp thành công», quay lại danh sách gói — giữa hai lần mua khi qty > 1) vẫn nằm trong luồng TIỀN:
                    # như giai đoạn MUA — chỉ bộ đọc chính, không xét «nút chỉ đổi màu dưới con trỏ» (nav hover_park), không đưa lại con trỏ khi
                    # mất dấu, chờ / vuốt theo cách cũ (stepexec.money).
                    with stepexec.careful_ocr(self.nav):
                        if won == "corner" and not self._rc_late_box():
                            self._say("Không có hộp nào của game để đóng → bỏ qua bước «Sau khi mua»")
                            ok, why2 = True, ""
                        else:
                            ok, why2, _, _ = self._phase("after", pv)
                        # gói vừa rồi phải gỡ lỗi (dù tính nhờ hộp hay nhờ số ở góc): chỉ mua gói sau khi đã THẤY lại danh sách gói không gì che — hộp có thể đã hiện ở trang
                        # Shop / màn chính, hoặc màn hình đã đổi trong lúc chờ hộp trễ
                        if ok and won and not last and not self._rc_return():
                            ok, why2 = False, "màn hình sau khi gỡ lỗi mua không phải danh sách gói"
                    if not ok and not last:
                        return self._finalize("Mua xong nhưng không quay lại được danh sách gói: " + why2, fault=True)
                    self._forget_buy()                       # xong hẳn lượt này: lượt / gói sau dừng ở đâu cũng không dính số coin, ảnh của lượt này
                    continue
                res["status"] = "unavailable" if verdict == "unavailable" else "failed"
                res["message"] = why
                if verdict in ("failed", "unavailable") or (verdict != "failed_pay" and self._card_tapped):
                    self._halt_why = ""                  # đã qua được chỗ Apple ID không trả được: cờ dừng máy theo lỗi MỚI nhất
                if verdict == "uncertain":
                    return self._finalize(why)          # self.risky đang True → review
                if verdict == "failed_pay":
                    # lỗi của MÁY (Apple ID không trả được): đơn báo thất bại (chưa trừ tiền → về nhân viên) và máy DỪNG chờ người xử lý
                    out = self._finalize("%s: %s" % (name, why), fault=True)
                    out.halt = out.result != "review"
                    self._halt_why = "Apple ID của máy không trả được (hết số dư / thiếu phương thức thanh toán)"
                    out.message = "%s: %s" % (name, why)
                else:
                    # không mua được gói này (chắc chắn chưa tốn tiền) → dừng, không mò tiếp từ màn hình lạ
                    out = self._finalize("%s: %s" % (name, why), fault=verdict in ("failed_tool", "stale"))
                if not self.money_touched():
                    # hỏng TRƯỚC mốc tiền, vì bất cứ lý do gì (kể cả game / Apple báo) → treo được (_after_login)
                    # (STORE_LEFT là câu cố định của tool, không có chữ đọc từ màn hình → dùng thẳng làm lời treo)
                    out.premark, out.hold_kind = True, self.STORE_LEFT if why == self.STORE_LEFT else PREMARK_KIND.get(verdict, "")
                return out
        return self._finalize()

    @staticmethod
    def _pkg_vars(item: dict) -> dict:
        """Biến của gói dùng trong bước mua. `package.price` (×100) + `package.currency`: web nạp gửi khi máy có ví — bước tìm gói có «chữ đi
        kèm» {{package.price_text}} khi đó so giá theo SỐ TIỀN + LOẠI TIỀN (stepexec.near_targets), không so nguyên chữ."""
        out = {"package.ocr_text": item.get("ocr_text") or item.get("name") or "",
               "package.price_text": item.get("price_text") or "",
               "package.name": item.get("name") or "", "package.code": item.get("code") or "",
               # chữ tên gói trên BẢNG MUA App Store (web chưa gửi — hỗ trợ sẵn): có thì bảng phải có dòng chứa chữ đó mới bấm «Purchase»
               "package.sheet_text": str(item.get("sheet_text") or "").strip()}
        if item.get("price") is not None and not isinstance(item.get("price"), bool) and str(item.get("currency") or "").strip():
            out["package.price"] = str(item.get("price"))
            out["package.currency"] = str(item.get("currency"))
        return out

    BEFORE_BUY_LOOKS = 3        # luật «trước khi mua»: nhìn tối đa chừng này lần (hộp này đóng có thể hiện hộp khác)
    SHEET_CLEAR_LOOKS = 2       # trước khi bấm ô gói: chừng này lần nhìn liền nhau đều KHÔNG có bảng mua (bước `sheet`) mới được mua

    def _buy_blockers(self) -> list:
        """Luật luôn bật của kịch bản có `before_buy` (store.norm_rules) — hộp hay hiện ĐÈ lên danh sách gói ngay khi vào cửa hàng (chữ mờ phía
        sau vẫn đọc được nên bước chờ cuối chặng vào gói vẫn qua).
        Luật có chữ «nạp thành công» của pool (hộp «Purchase Successful» của lần mua TRƯỚC đơn này) thôi dùng từ khi đơn mua được gói đầu: từ đó chữ ấy
        là kết quả của CHÍNH đơn — hộp đóng chậm thì gói sau CHỜ nó tự tắt (_buy_one, clear_wait), không phải «hộp lạ đang che»."""
        rules = [r for r in (getattr(self.nav, "order_rules", None) or []) if isinstance(r, dict) and r.get("before_buy")]
        return [r for r in rules if not self._bought_rule(r)] if self.bought else rules

    _was_held = False       # đơn này đã từng TREO «kẹt sau đăng nhập» (kể cả nhận lại sau khi khởi động lại): người vận hành có thể đã tự mua gói

    def _bought_text(self, txt: str) -> bool:
        """Chữ (đã chuẩn hoá) có lời «mua thành công»: luật «purchase_success» của pool, hoặc chữ tool đã biết (stepexec.SHOT_BUY_OK)."""
        return bool(match_rule(txt, self.rules, "purchase_success")) or any(text_has(txt, a) for a in stepexec.SHOT_BUY_OK)

    def _held_box(self) -> bool:
        """Đơn từng treo, sắp treo lại: trên màn có hộp có thể là «mua thành công» mà tool cố ý không đóng — chữ mua thành công, hoặc (kịch bản có luật
        `in_nav`) nút của luật đó («OK» nguyên dòng, kể cả khi bộ đọc hụt tiêu đề hộp). Chỉ NHÌN một lần; lỗi đọc → False."""
        try:
            img = self.nav.e.screenshot()
            lines = self.nav.e.text_lines(img) or []
            txt = norm_text(" ".join([str(ln.get("text") or "") for ln in lines] + [str(self.nav.e.read_text(img) or "")]))
        except Exception:
            return False
        taps = [a for r in (getattr(self.nav, "order_rules", None) or []) if isinstance(r, dict) and r.get("in_nav") for a in r["tap_alts"]]
        return self._bought_text(txt) or bool(taps and stepexec._button_at(lines, taps))

    def _bought_rule(self, r: dict) -> bool:
        """Luật `r` nói về hộp «mua thành công» — không đòi chữ của luật và chữ luật pool viết y hệt nhau (dài / ngắn hơn cũng tính)."""
        pool = [norm_text(a) for a in self._rule_alts("purchase_success")]
        return any(self._bought_text(norm_text(a)) or any(text_has(p, a) for p in pool) for a in r["alts"])

    def _clear_before_buy(self):
        """Ngay TRƯỚC lần chạm mua đầu tiên của đơn (chưa báo «purchasing», chưa ghi sổ «bắt đầu mua», chưa bấm ô gói nào): cho các luật
        `before_buy` xử lý hộp đang đè lên danh sách gói (stepexec.apply_rules — bấm nút khớp NGUYÊN DÒNG, vd «Show» chứ không «Don't Show»).
        Không bao giờ chạy khi đơn đã chạm luồng mua (sau đó hộp mà còn thì _buy_one từ chối mua — không tự bấm gì). Xong mà chữ của hộp VẪN
        còn trên màn (nhìn hai lần) → Outcome lỗi máy (chưa mua gì) — không kiểm / tìm ô gói nào dưới hộp. Trả None khi sạch."""
        rules = self._buy_blockers()
        if not rules or self.money_touched():
            return None
        # từ đây tới hết đơn: thấy chữ của hộp thì bước tìm / bấm ô gói không chọn ô nào (stepexec.card_blocked)
        self.nav.card_blockers = [a for r in rules for a in r["alts"]]
        nav = self.nav
        saved = (getattr(nav, "rules", None), getattr(nav, "rules_guard", None))
        # đơn từng TREO: hộp «mua thành công» có thể là gói người vận hành vừa mua tay cho khách — đóng nó rồi mua tiếp là mua HAI lần → KHÔNG tự
        # đóng; hộp còn đó thì dừng ngay dưới đây (treo lại cho người xem)
        tap = [r for r in rules if not self._bought_rule(r)] if self._was_held else rules
        try:
            nav.rules, nav.rules_guard = tap, None
            for _ in range(self.BEFORE_BUY_LOOKS):
                nav.rules_used = 0
                fired, note = stepexec.apply_rules(nav, self.abort)
                if note:
                    self._say("Trước khi mua: " + note)
                if not fired:
                    break
                stepexec._sleep(1.0, self.abort)
        finally:
            nav.rules, nav.rules_guard = saved
        left = self._blocker_on_screen()
        if left and any(left in r["alts"] for r in rules if r not in tap):
            return self._finalize("hộp «%s» đang che danh sách gói — tool chủ ý KHÔNG tự đóng vì đơn từng treo (có thể là gói vừa mua tay); không kiểm / tìm "
                                  "ô gói nào, chưa mua gì" % left, fault=True)
        if left:
            return self._finalize("hộp «%s» vẫn che danh sách gói sau khi xử lý — không kiểm / tìm ô gói nào, chưa mua gì" % left, fault=True)
        return None

    def _blocker_on_screen(self) -> str:
        """Chữ của một hộp `before_buy` còn trên màn (cất con trỏ, nhìn HAI lần; đọc lỗi = coi như còn — không cho mua): trả chữ đó, "" nếu sạch."""
        rules = self._buy_blockers()
        if not rules:
            return ""
        stepexec.park(self.nav)
        for k in range(2):
            stepexec._sleep(stepexec.LOOK_SETTLE if k == 0 else 0.6, self.abort)
            try:
                txt = stepexec._screen_text(self.nav)
            except stepexec.Aborted:
                raise
            except Exception:
                return "(không đọc được màn hình)"
            hit = next((a for r in rules for a in r["alts"] if text_has(txt, a)), "")
            if hit:
                return hit
        return ""

    def _precheck_once(self, vars: dict):
        """Tính năng «unavailable_refund» của web nạp (chủ dự án chốt 2026-12-21: «mua phần còn, hoàn gói Sale»): ngay sau khi tới cửa hàng,
        TRƯỚC khi chạm luồng mua gói nào, kiểm mọi gói «1 lần» theo đúng cách _once_left (chỉ bộ đọc chính). Gói mà ô của nó CHẮC CHẮN không có
        (lướt tới cả hai đầu danh sách không thấy, không màn nào có chữ của gói, đang ở cửa hàng) → kết quả gói `unavailable` và BỎ QUA. Không
        chắc (không ở cửa hàng, nhận diện không chắc, ô còn mà thiếu chữ «còn 1 lượt», chưa lướt hết) → lỗi máy, KHÔNG mua gì. Còn gói → mua như
        thường. Web không có tính năng này → không làm gì (như cũ: kiểm từng gói ngay trước khi mua gói đó, hết thì dừng cả đơn)."""
        self._skip = set()
        if "unavailable_refund" not in self.features:
            return None
        if not self._can_prove():
            # pool chưa khai đủ chữ mốc đầu + cuối danh sách → KHÔNG thể chứng minh gói «1 lần» đã mua → không dùng đường «bỏ qua + hoàn»: chạy
            # y như web cũ (mua lần lượt; tới gói 1 lần không còn thì dừng đơn như trước — không phải lỗi máy)
            if any(str(it.get("limit_type") or "multi") == "once" for it in self.job.get("items") or []):
                self._say("Pool chưa khai chữ mốc đầu / cuối danh sách gói («list_start» / «list_end») — không kiểm trước gói «1 lần», chạy như cũ")
            return None
        for item in self.job.get("items") or []:
            if str(item.get("limit_type") or "multi") != "once":
                continue
            name = item.get("name") or item.get("code")
            pv = dict(vars)
            pv.update(self._pkg_vars(item))
            self.nav.card_ident = self._ident(item)
            with stepexec.careful_ocr(self.nav):        # kiểm ô gói của đơn thật: chỉ bộ đọc chính (như giai đoạn mua)
                left, why = self._once_left(item, pv)
            proven = self.once_proven
            if left:
                continue
            if left is False and proven:
                self._skip.add(id(item))
                self.results.append({"code": item.get("code"), "qty_done": 0, "status": "unavailable", "message": why})
                self._say("%s: %s → BỎ QUA gói này (web nạp hoàn gói), mua các gói còn lại" % (name, why), "warn")
                continue
            res = {"code": item.get("code"), "qty_done": 0, "status": "failed",
                   "message": why if left is None else "không chứng minh được gói đã mua (%s)" % why}
            self.results.append(res)
            return self._finalize("%s: %s — chưa mua gói nào" % (name, res["message"]), fault=True)
        return None

    # ---------- nhận diện ô của gói ----------
    def _ident(self, item: dict) -> dict:
        """{marker, need, deny, scan} cho gói `item` (openspec package-identity-v2): `marker` = các cách viết của luật «card_marker» của pool
        (dòng có đúng một lần trong mọi ô, vd «Paid:»); need / deny / scan do web nạp gửi theo từng gói. Gói không khai gì thêm và pool chưa
        có mốc → nhận diện như cũ."""
        marker = []
        for r in self.rules:
            if r.get("when") == "card_marker" and str(r.get("value") or "").strip():
                marker += stepexec.alternatives(str(r.get("value")))
        lst = lambda v: [str(x).strip()[:120] for x in (v if isinstance(v, list) else []) if str(x).strip()][:3]
        return {"marker": marker, "need": lst(item.get("need")), "deny": lst(item.get("deny")),
                "scan": "all" if item.get("scan") == "all" else "first"}

    # ---------- gói «1 lần»: còn mua được không ----------
    ONCE_LEFT_DEFAULT = "Remaining: 1|Remaining:1|Remaining 1"

    @staticmethod
    def _size(img, lines) -> tuple:
        """(W, H) của ảnh; máy giả không có ảnh thật → ước theo chữ."""
        h, w = img.shape[:2] if hasattr(img, "shape") else (0, 0)
        if not w and lines:
            w = max(int(ln["x"]) + int(ln.get("w") or 0) for ln in lines) or 1
            h = max(int(ln["y"]) + int(ln.get("h") or 0) for ln in lines) or 1
        return (w or 1, h or 1)

    def _other_packages(self, item: dict) -> list:
        """[(các cách viết chữ gói, chữ / giá đi kèm)] của các gói KHÁC trong pool có giá (theo loại tiền của đơn nếu có, không thì chữ giá)."""
        cur = str(item.get("currency") or "").strip()
        out = []
        for k in self.pool.get("packages") or []:
            if not isinstance(k, dict) or str(k.get("code")) == str(item.get("code")):
                continue
            k_alts = stepexec.alternatives(str(k.get("ocr_text") or ""))
            if not k_alts:
                continue
            p = (k.get("prices") or {}).get(cur) if isinstance(k.get("prices"), dict) and cur else None
            kv = {stepexec.PRICE_VAR: str((p or {}).get("display") or k.get("price_text") or "")}
            if p and p.get("amount") is not None:
                kv.update({"package.price": str(p.get("amount")), "package.currency": cur})
            targets = stepexec.near_targets("{{%s}}" % stepexec.PRICE_VAR, kv)
            if targets:
                out.append((k_alts, targets))
        return out

    def _marks(self, when: str) -> list:
        return [a for r in self.rules if r.get("when") == when and str(r.get("value") or "").strip() for a in stepexec.alternatives(str(r.get("value")))]

    def _can_prove(self) -> bool:
        """Pool có đủ dữ liệu để CHỨNG MINH «ô gói không có» (gói «1 lần» đã mua): chữ mốc ĐẦU (`list_start`) VÀ CUỐI (`list_end`) danh sách."""
        return bool(self._marks("list_start")) and bool(self._marks("list_end"))

    def _catalog_seen(self, item: dict, screens) -> bool:
        """Tín hiệu DƯƠNG «đã thấy HẾT danh sách»: MỌI gói THƯỜNG (không phải «1 lần», còn bán) của pool có giá theo loại tiền của đơn (máy không
        ví: theo chữ giá) đều đã thấy NGUYÊN Ô (chữ + giá, không chạm mép) ở một màn của lần tìm. Pool không cho đủ danh mục để kiểm (không gói
        thường nào có giá) → False. Còn gói nào chưa thấy → False (lần lướt đã dừng ở «đầu giả»)."""
        cur = str(item.get("currency") or "").strip()
        need = []
        for k in self.pool.get("packages") or []:
            if not isinstance(k, dict) or str(k.get("code")) == str(item.get("code")):
                continue
            if str(k.get("limit_type") or "multi") == "once" or k.get("sold_out") or k.get("active") is False:
                continue
            k_alts = stepexec.alternatives(str(k.get("ocr_text") or ""))
            p = (k.get("prices") or {}).get(cur) if isinstance(k.get("prices"), dict) and cur else None
            if cur and not p:
                continue                  # gói không bán bằng loại tiền của máy này → không có trên cửa hàng của máy
            kv = {stepexec.PRICE_VAR: str((p or {}).get("display") or ("" if cur else k.get("price_text")) or "")}
            if p and p.get("amount") is not None:
                kv.update({"package.price": str(p.get("amount")), "package.currency": cur})
            targets = stepexec.near_targets("{{%s}}" % stepexec.PRICE_VAR, kv)
            if not k_alts or not targets:
                return False              # thiếu dữ liệu để kiểm gói này
            need.append((k_alts, targets))
        if not need:
            return False
        return all(any(stepexec.pick_card(ls, k_alts, targets, sz, "below") for ls, sz in screens) for k_alts, targets in need)

    def _explainer(self, item: dict, alts: list):
        """Hàm (dòng chữ, cỡ ảnh) → {(x, y)} chỗ của chữ gói thuộc ô của MỘT GÓI KHÁC trong pool (chữ + giá khớp đúng gói đó, giá theo loại tiền
        của đơn) — để «ô cùng chữ gói còn trên màn» (stepexec.text_card_seen) không tính ô đã giải thích được. Gói khác không có giá → không giải
        thích được gì (thà lỗi máy còn hơn kết luận «đã mua» sai)."""
        mine = {stepexec._flat(a) for a in alts}
        known = [(k_alts, targets) for k_alts, targets in self._other_packages(item) if mine & {stepexec._flat(a) for a in k_alts}]

        def explain(lines, size):
            out = set()
            for k_alts, targets in known:
                pos = stepexec.pick_card(lines, k_alts, targets, size, "below")
                if pos:
                    out.add((int(pos[0]), int(pos[1])))
            return out
        return explain

    def _once_left(self, item: dict, pv: dict):
        """(True, "") nếu ô của gói CÒN trên cửa hàng và trong CÙNG ô có chữ «còn 1 lượt» (luật «once_left» của pool; mặc định
        «Remaining: 1»); (False, lý do) = gói đã mua / hết lượt; (None, lý do) = máy không ở cửa hàng / không chắc (lỗi máy, không phải «đã
        mua»). Tìm ô theo đúng cách bước mua tìm (chữ của gói + chữ giá cùng ô, lướt nếu bước có lướt).
        self.once_proven (đặt lại mỗi lần gọi; chỉ có nghĩa với False) = CHẮC CHẮN ô gói không có: lần tìm đã lướt tới CẢ HAI đầu danh sách (hoặc quét hết) mà không thấy, không
        màn nào có chữ của gói, và màn cuối thấy ô của gói khác. Ô còn mà thiếu chữ «còn 1 lượt», hay không lướt được hết danh sách → False
        nhưng KHÔNG chứng minh (bỏ qua + hoàn gói — tính năng «unavailable_refund» — chỉ khi chứng minh được).
        Không bấm gì; lướt danh sách không tính là đã chạm luồng mua."""
        self.once_proven = False
        vals = [str(r.get("value")) for r in self.rules if r.get("when") == "once_left" and str(r.get("value") or "").strip()]
        left_alts = [stepexec._flat(a) for a in stepexec.alternatives("|".join(vals) if vals else self.ONCE_LEFT_DEFAULT) if stepexec._flat(a)]
        tmpl = next((st for st in self.steps.get("purchase") or []
                     if st.get("type") in ("tap_text", "assert_text") and stepexec.uses_var(st.get("text"), "package.ocr_text")), None)
        alts = stepexec.alternatives(stepexec.subst(str(tmpl.get("text")) if tmpl else "{{package.ocr_text}}", pv))
        card = stepexec.card_opts(tmpl, pv) if tmpl else None
        if card is None:
            price = stepexec.near_targets("{{%s}}" % stepexec.PRICE_VAR, pv)     # giá theo số tiền khi gói có, không thì chữ giá như cũ
            card = {"near_alts": price, "near_label": str(pv.get("package.price_text") or ""), "dir": "below", "scroll": None, "scrolls": 0}
        card["label"] = item.get("name") or item.get("code")
        card["ident"] = getattr(self.nav, "card_ident", None)
        card["explain"] = self._explainer(item, alts)
        card["blockers"] = getattr(self.nav, "card_blockers", None)      # hộp che danh sách → không chọn ô (stepexec.card_blocked)
        # pool có đủ mốc đầu + cuối danh sách → không thấy ô thì lần tìm phải CHỨNG MINH được đã lướt hết (stepexec._sweep_proof); không đủ →
        # tìm như cũ (không tốn thêm cú lướt — đằng nào cũng không chứng minh được)
        card["prove"] = self._can_prove()
        card["start_mark"], card["end_mark"] = self._marks("list_start"), self._marks("list_end")
        name = item.get("name") or item.get("code")
        # lỗi của MÁY (board / cổng serial / đọc chữ) không bắt ở đây: lên tới run() thành «Lỗi tool» (lỗi máy, máy tự dừng nếu lặp lại) —
        # không được nói với khách là «đã mua»
        pos, why, _ = stepexec._find_card(self.nav, alts, card, stepexec._text_wait(tmpl or {}, "Bấm vào chữ") if tmpl else 5.0, self.abort)
        if card.get("doubt"):
            # nhận diện ô KHÔNG CHẮC (ô trùng / hai cách chọn khác nhau / thiếu dòng mốc): lỗi máy — không bấm, KHÔNG báo khách «đã mua»
            return None, why
        img = self.nav.e.screenshot()
        lines = self.nav.e.text_lines(img)
        if not pos:
            # Giá so theo SỐ TIỀN (money.Price) chặt hơn so chữ: dòng giá bị đọc thiếu / lạ ký hiệu («120» thay «¥120», «S0.89») làm ô CÒN đó
            # mà không «thấy». Thấy chữ của gói với một dòng ngay dưới TRÔNG như giá của gói (Price.loose) → KHÔNG kết luận «đã mua» (lỗi máy,
            # chưa mua gì) — kết luận sai ở đây là báo khách «đã mua» / hoàn gói còn mua được.
            # (_find_card ghi card["loose_seen"] ở MỌI màn đã nhìn trong lúc tìm / lướt; nhìn thêm màn hiện tại cho chắc)
            seen_loose = card.get("loose_seen") or stepexec.loose_price_card(lines, self._size(img, lines), alts, card)
            if seen_loose:
                return None, ("thấy ô của gói «%s» nhưng dòng giá đọc không rõ («%s») — không kết luận gói đã mua, chưa mua" % (name, seen_loose))
            # Ô CÙNG CHỮ gói còn trên màn mà giá không khớp (đơn thử 69: giá khai lệch «0.89US$» ≠ «$0.89» cũng trông như «không thấy ô») →
            # lệch dữ liệu / đọc sai, KHÔNG phải gói đã mua: lỗi máy, không mua, không hoàn
            seen_text = card.get("text_seen") or stepexec.text_card_seen(lines, self._size(img, lines), alts, card)
            if seen_text:
                return None, ("thấy chữ của gói «%s» («%s») trên cửa hàng nhưng không khớp giá / chữ phụ của gói — lệch dữ liệu gói hoặc đọc sai, "
                              "không kết luận gói đã mua, chưa mua" % (name, seen_text))
            # Không thấy ô của gói: chỉ kết luận «đã mua» khi ĐANG Ở cửa hàng (thấy ô của gói khác trong pool). Không thấy gói nào = máy đang
            # ở màn hình khác → lỗi máy, KHÔNG báo khách «đã mua».
            others = []
            for k in self.pool.get("packages") or []:
                if str(k.get("code")) != str(item.get("code")):
                    others += stepexec.alternatives(str(k.get("ocr_text") or ""))
            # các màn đã nhìn trong LẦN TÌM này (lướt cả danh sách) + màn hiện tại: có ô của gói khác = đang ở cửa hàng
            screens = [(lines, self._size(img, lines))] + list(card.get("looks") or [])
            if others and any(stepexec._line_hits(ls, others, (sz[0], 0)) for ls, sz in screens):
                # CHỨNG MINH «ô không có»: danh sách đã THẬT SỰ trượt tới cả hai đầu (hoặc quét hết) mà không thấy ô (stepexec._sweep_proof),
                # VÀ đang ở danh sách gói thật — trong lúc lướt đã thấy TRỌN một ô gói gom theo dòng mốc của pool (card_marker), hoặc trọn một ô
                # của gói khác (chữ + giá khớp đúng gói đó) — không phải hộp thoại / màn khác có chữ giống
                pk = self._other_packages(item)
                self.once_proven = bool(card.get("swept")) and (bool(card.get("shop_seen")) or any(
                    stepexec.pick_card(ls, k_alts, targets, sz, "below") for ls, sz in screens for k_alts, targets in pk)) \
                    and self._catalog_seen(item, screens)
                return False, "gói «1 lần» «%s» không còn trên cửa hàng — tài khoản này đã mua gói này rồi" % name
            return None, "không thấy cửa hàng / ô gói nào trên màn hình khi kiểm gói «1 lần» «%s» (%s) — máy đang ở màn hình khác, chưa mua" % (name, why)
        # «còn 1 lượt» xét trên ĐÚNG lần đọc màn hình đã chọn ô ở bước tìm (stepexec._find_card → card["found_look"]) — không đọc lại: lần
        # đọc sau có thể ra chữ khác (đo thật: «¥120» lúc này, «120» lúc khác) làm dòng giá của chính ô thành «số coin của ô khác»
        if card.get("found_look"):
            fimg, flines, fsize = card["found_look"]
            if fimg is not None:
                img = fimg
            lines, (w, h) = list(flines), fsize
        else:
            w, h = self._size(img, lines)
        # giá của gói (bước mua tìm ô theo «chữ gói + giá NGAY DƯỚI»): dòng giá CỦA CHÍNH Ô này không bị coi là số coin ô khác (bước mua tìm
        # giá ở BÊN CẠNH chứ không phải ngay dưới thì không truyền: không biết dòng giá nằm đâu trong ô — sai về phía an toàn, không mua nhầm)
        price_alts = card.get("near_alts") if str(card.get("dir") or "below") == "below" else None
        old_left = stepexec.once_left_in_card(lines, pos, left_alts, (w or 1, h or 1), price_alts)
        matched = card.get("matched")
        if matched is not None:
            # ô đã gom theo dòng mốc (cards.py): chữ «còn 1 lượt» phải nằm TRONG ô đó. Giai đoạn chạy song song: hai cách phải cùng kết luận —
            # khác nhau thì là lỗi máy (không mua, không báo khách «đã mua»), ghi lại để dò
            import cards
            new_left = cards.card_has(matched, "|".join(vals) if vals else self.ONCE_LEFT_DEFAULT)
            if new_left != old_left:
                stepexec._doubt_shot(self.nav, img, "once_left")
                return None, "kiểm «còn 1 lượt» của gói «%s» không chắc (hai cách nhận diện ô cho hai kết quả) — chưa mua" % name
        if old_left:
            return True, ""
        # ô gói còn mà không có chữ «còn 1 lượt» (có thể chỉ là đọc hụt dòng đó) — không chứng minh được ô gói không có
        return False, "ô gói «1 lần» «%s» không có chữ «%s» — gói đã mua / hết lượt" % (name, (vals[0] if vals else "Remaining: 1"))

    # ---------- mua 1 gói ----------
    def _buy_one(self, item: dict, pv: dict, mark=None):
        """Mua 1 lần gói `item` (pv = biến đã gồm thông tin gói).
        `mark`: kịch bản khai MỐC TIỀN (bước `money: true`) → hàm báo «purchasing» + ghi sổ, gọi NGAY TRƯỚC cú chạm có thể trừ tiền (bước bảng
        mua gọi ngay trước cú bấm nút của bảng — stepexec.sheet_tap; bước khác — ngay trước bước). Bước TRƯỚC mốc đã bấm (vd ô gói) mà hỏng →
        chưa thể trừ tiền → «lỗi tool» (thất bại thường), trừ khi game đang báo chữ của luật pool (đọc kết quả như thường). None = như cũ (mốc
        trước bước mua đầu tiên — bên gọi đã báo). Các lớp an toàn của giai đoạn mua (chỉ bộ đọc chính, không luật / AI / đóng banner, không đưa
        lại con trỏ, không bấm lại) vẫn áp từ bước mua ĐẦU TIÊN — mốc tiền chỉ đổi điều báo cho web + cách phân loại kết quả.
        Trả (verdict, lý do): ok | unavailable | failed | failed_tool | failed_pay | stale | uncertain."""
        # (1) Màn hình phải SẠCH chữ kết quả trước khi mua. Nếu chữ «nạp thành công» của lần trước còn đó
        #     (hộp thoại chưa đóng) thì sau khi bấm mua không thể biết nó là của lần nào → đếm nhầm
        #     «đã mua» cho lần chưa mua. Chờ một chút cho hộp thoại tự tắt; còn thì DỪNG, không mua.
        #     KHÔNG quyết bằng một lần nhìn (một khung hình đang vẽ dở hay một lần OCR đọc hụt là đủ sai):
        #       • chữ «thành công» phải VẮNG ở PRE_LOOKS lần nhìn LIỀN NHAU mới coi là sạch;
        #       • chữ «thất bại» / «không mua được» thấy ở BẤT KỲ lần nhìn nào đều tính là có SẴN (vd nhãn in
        #         trên ô gói khác) → không dùng nó để kết luận cho lần mua này.
        #       • chữ hộp xác nhận mua của APPLE (_store_alts) cũng phải VẮNG như chữ «thành công»: hộp của lần mua TRƯỚC còn mở mà mua tiếp thì
        #         nó thành «bằng chứng» của lần mua này.
        # (0) hộp «trước khi mua» (luật `before_buy`) còn đè lên danh sách gói → KHÔNG mua (giai đoạn mua không tự bấm hộp nào; tìm ô gói lúc
        #     hộp che có thể chọn ô mờ phía sau). Chưa chạm gì → «lỗi tool», không mất tiền.
        self._forget_buy()               # (số coin + ảnh của lần mua TRƯỚC không được dính sang lần này)
        hit = self._blocker_on_screen()
        if hit:
            return "failed_tool", "hộp «%s» đang che danh sách gói lúc bắt đầu mua — không tự bấm trong giai đoạn mua, chưa chạm gì" % hit
        end = time.time() + self.clear_wait
        stepexec.park(self.nav)          # con trỏ còn nằm trên nút vừa bấm có thể che đúng chữ cần đọc
        stepexec._sleep(stepexec.LOOK_SETTLE, self.abort)
        preset, clean = set(), 0
        store = self._store_alts(self.steps["purchase"])
        while True:
            try:
                txt = stepexec._screen_text(self.nav)
            except Exception as e:                  # chụp/OCR lỗi tạm thời → thử lại; hết giờ vẫn lỗi thì chưa chạm gì
                if time.time() >= end:
                    return "failed_tool", "không đọc được màn hình trước khi mua (%s)" % e
                clean = 0
                stepexec._sleep(1.0, self.abort)
                continue
            seen = [k for k in RESULT_RULES if match_rule(txt, self.rules, k)]
            preset.update(k for k in seen if k != "purchase_success")
            if "purchase_success" in seen:
                clean = 0
                if time.time() >= end:
                    return "stale", ("màn hình vẫn còn chữ «nạp thành công» của lần mua trước — hộp thoại chưa đóng "
                                     "(thêm bước đóng ở «Sau mỗi lần mua») hoặc chữ của luật có sẵn trên màn hình")
            elif any(text_has(txt, a) for a in store):
                clean = 0
                if time.time() >= end:
                    return "stale", self.STORE_LEFT
            else:
                clean += 1
                if clean >= self.PRE_LOOKS:
                    break
            stepexec._sleep(0.6 if clean else 1.0, self.abort)
        pre = [k for k in RESULT_RULES if k in preset]
        # chữ «thất bại» / «không mua được» đã có SẴN (vd nhãn in trên ô gói khác) thì không dùng để kết luận
        # cho lần mua này; chỉ chữ MỚI xuất hiện mới có nghĩa.
        fresh = [k for k in RESULT_RULES if k not in pre]
        if pre:
            self._say("Trước khi mua màn hình đã có sẵn chữ của luật %s — bỏ qua các luật đó cho lần mua này"
                      % ", ".join("«%s»" % k for k in pre))

        # (2) chạy các bước mua
        plist = self.steps["purchase"]
        mi = stepexec.money_index(plist) if mark is not None else None
        state = {"marked": mark is None}                # cách cũ: đã qua mốc (bên gọi báo «purchasing» trước bước mua đầu tiên)

        def at_mark():
            # MỐC TIỀN của lần mua này: báo + ghi sổ (mark ném lỗi — web đóng đơn… — thì KHÔNG bấm gì nữa); từ đây chưa xác nhận → không báo failed
            if not state["marked"]:
                mark()
                state["marked"] = True
            self.risky = True
        sheet_st = next((st for st in plist if stepexec.is_sheet(st)), None)
        self._coin_on, corners = sheet_st is not None, []
        if sheet_st is not None:
            # bảng mua của lần trước còn MỞ (vd lần trước hỏng trước mốc tiền): bấm ô gói lúc này có thể rơi vào bảng cũ (gói khác cùng giá) →
            # KHÔNG mua, chưa chạm gì. Phải HAI lần nhìn liền nhau đều không thấy bảng (chữ «App Store» / nút nguyên dòng, tấm sáng nửa phải màn);
            # qua rồi mới đặt nav.sheet_ready — bước bảng mua chỉ nhận bảng hiện ra SAU đó (sau cú bấm ô gói của chính lần mua này)
            for k in range(self.SHEET_CLEAR_LOOKS):
                if k:
                    stepexec._sleep(stepexec.LOOK_SETTLE, self.abort)
                try:
                    img = self.nav.e.screenshot()
                    lines = self.nav.e.text_lines(img) or []
                    stale = stepexec.sheet_open(lines, sheet_st, pv) or stepexec.sheet_panel(img)
                    corners.append(self._coin_corner(img, lines))        # số coin TRƯỚC khi mua: đọc nhờ ngay hai lần nhìn này (không chụp / đọc thêm)
                    self._before = img
                except stepexec.Aborted:
                    raise
                except Exception as e:
                    return "failed_tool", "không đọc được màn hình trước khi mua (%s)" % e.__class__.__name__
                if stale:
                    return "failed_tool", ("có thể đang có bảng mua «%s» mở sẵn trước khi bấm ô gói (bảng của lần trước?) — không mua, chưa chạm gì"
                                           % stepexec.alternatives(str(sheet_st.get("sheet")))[0])
            self._coin_seen = corners[0] if len(corners) >= 2 and len(set(corners)) == 1 else None       # (không đọc được: mua vẫn như thường — chỉ không so được số coin)
        stepexec.watch_phase(self.nav, PHASE_LABEL["purchase"], len(plist))
        fail_why = ""
        failed = False
        touched = False
        pre_acted = False                               # đã bấm / gõ gì đó TRƯỚC mốc tiền (vd ô gói) — chưa thể trừ tiền
        # Chữ «nạp thành công» có thể là thông báo của lần mua TRƯỚC trên tài khoản đó (đơn thật job #26: hộp «Purchase Successful» hiện lúc vừa vào
        # game), trượt vào bất cứ lúc nào — kể cả SAU cú bấm «Purchase» mà cú bấm không ăn. Nên chỉ tính khi:
        #   • `paid`: đã có cú chạm CÓ THỂ trả tiền của lần mua này; VÀ
        #   • có BẰNG CHỨNG của chính lần mua này thấy sau cú chạm đó (kịch bản có phương tiện — _proof_means): hộp xác nhận của Apple («You're all
        #     set» — _store_ok), hoặc hộp mật khẩu đã hiện (`asked`), các bước sau đó chạy đủ, và chữ «nạp thành công» CHƯA có trên màn trước khi
        #     xác nhận mật khẩu (`early` — có rồi thì chỉ hộp của Apple mới phân biệt được); VÀ
        #   • kịch bản có trường hợp `shot: store` (_store_alts — kịch bản máy thật): ĐÃ THẤY hộp xác nhận của Apple của CHÍNH lần mua này (_store_mine,
        #     xét LÚC KẾT LUẬN, sau khi đọc kết quả xong). Riêng hộp mật khẩu + các bước chạy đủ KHÔNG còn đủ (chủ dự án chốt 2026-12-23: 5/5 lần mua
        #     thật đều có hộp này). Đây là bộ lọc THÊM sau hai điều trên: chỉ hạ «đã mua» xuống «không chắc», không bao giờ nâng kết luận nào.
        #     NGOẠI LỆ DUY NHẤT (chủ dự án chốt 2026-12-29 — đơn thật: hộp Apple mất trước khi tool kịp nhìn): không có hộp Apple nhưng `signed` (hộp mật khẩu của
        #     lần này đã hiện, cú «Sign In» đã chạy, lần nhìn ngay trước nó đọc được và SẠCH) + số coin A → B trên hộp của game đúng số vừa đọc trước khi mua + đúng
        #     gói (_coin_instead) → «đã mua». Thiếu bất kỳ điều nào → vẫn đối soát như trên.
        # Hộp «của chính lần mua này» = thấy sau khi đã có lệnh bấm / phím ra board từ bước trả tiền trở đi (`_pay_sent`, xem _saw_store), và không phải
        # hộp đã có sẵn ngay trước cú xác nhận mật khẩu («Sign In» — lúc đó Apple chưa thể báo xong). `_store_ok` (thấy hộp, bất kể lúc nào) vẫn
        # riêng: nó chặn các luật âm như trước giờ. Lời đối soát chỉ nói «Apple ĐÃ báo…» khi hộp là của chính lần mua này.
        # Mật khẩu Apple của lần mua này ĐÃ được xác nhận (_confirmed) thì chữ lỗi của GAME (GAME_NEG: `purchase_fail` / `package_unavailable`) không còn nói được là «chưa trừ
        # tiền» — đơn thật 2026-12-29: Apple báo mua xong rồi game mới hiện «Unable to Purchase», và hộp Apple hay bị hụt → luôn «không chắc» (_read_result chờ tiếp chữ thành
        # công tới hết giờ, lời đối soát NEG_PAID). Chữ của APPLE (`payment_problem`) vẫn kết luận được. Kịch bản không có `shot: store` hoặc không có bước gõ mật khẩu: như trước giờ.
        # Đã qua mốc mà thiếu bằng chứng → «không chắc» (đối soát); chữ «nạp thành công» đã / đang thấy thì vẫn CHẶN mọi kết luận âm («thất bại» /
        # «không mua được» — có thể đã trừ tiền), chỉ là không đổi thành «đã mua». Máy KHÔNG «Always Require» (không có hộp mật khẩu) mà Apple
        # cũng không hiện «You're all set» → đối soát dù đã mua thật (sai về phía an toàn). CÒN HỞ: (a) kịch bản không có phương tiện nào (không bảng mua có `confirm`, không
        # trường hợp `shot: store`, không bước chờ hộp mật khẩu) → chỉ dựa vào `paid` như trước giờ, hộp cũ hiện sau cú chạm vẫn bị tính nhầm; (b) kịch
        # bản KHÔNG có trường hợp `shot: store` mà có hộp mật khẩu: hộp cũ của game trượt vào SAU cú bấm «Sign In» mà Apple từ chối / chưa báo xong,
        # hoặc chính cú bấm «Sign In» KHÔNG ăn (mật khẩu chưa hề được gửi) → vẫn bị nhận là «đã mua». Kịch bản CÓ `shot: store` thì (b) đã bịt; chỉ còn
        # cảnh CẢ hộp Apple cũ LẪN hộp game cũ cùng trượt vào sau cú bấm trả tiền mà lần nhìn ngay trước «Sign In» không thấy; (c) chỉ là LỜI BÁO (kết
        # luận vẫn đúng là «không chắc»): hộp Apple thật hiện SAU khi tool đã kết luận xong thì lời vẫn là «chưa thấy hộp» — đúng tại lúc kết luận.
        # Tool hạ ngay ở lần đầu thấy chữ của game (+ một lần nhìn cuối), không chờ thêm hộp Apple — lúc đó đơn cũng không có ảnh `store`; (d) hộp Apple cũ
        # có ngay trước «Sign In» mà giữa bước gõ và «Sign In» kịch bản còn một bước CÓ bấm thật → chưa kết luận được hộp là cũ, vẫn nhận làm bằng chứng.
        paid = asked = early = clean = signed = False   # clean: lần nhìn ngay trước «Sign In» đọc được, không có hộp nào; signed: cú «Sign In» đã chạy sau lần nhìn đó
        last = ""                                       # loại bước GẦN NHẤT của lần mua này đã thật sự gửi lệnh ra board (hoặc bước gõ)
        means = self._proof_means(self.steps["purchase"])
        submit = max((k for k, s in enumerate(plist) if s.get("type") in stepexec.INPUT_TYPES and not s.get("optional")), default=-1)
        self._store_ok = self._store_mine = self._store_old = self._game_said = False
        self._pay_sent = self._typed_at = self._neg_said = None
        # bước sớm nhất có thể trả tiền: mốc tiền; kịch bản không khai mốc thì bước bảng mua (ô gói chỉ mở bảng), không có bảng thì bước đầu như `paid`
        pay_at = mi if mi is not None else next((k for k, s in enumerate(plist) if stepexec.is_sheet(s)), 0)
        self.nav.sheet_early = False

        def game_err(img, txt):
            # bước «nếu thấy» còn đang chờ hộp Apple / chữ thành công: Apple ĐÃ báo xong lần mua này mà game đang hiện hộp lỗi mua → chờ thêm vô ích (hộp che màn)
            hit = bool(self._store_mine and not self._store_old and any(text_has(txt, h) for h in self.ERR_HINT)
                       and self._rc_look(img, {"tail": None, "sheet": sheet_st, "pv": pv, "store": store})["kind"] == "error")
            err_seen[0] = err_seen[0] or hit
            return hit
        err_seen = [False]                               # game đã báo lỗi cho lần mua này ngay trong lúc bước «nếu thấy» còn chờ (một lần nhìn cũng tính — xem chốt coin còn nợ ở dưới)
        # chữ kết quả MỚI của luật pool: bước bảng mua thấy thì dừng chờ / không bấm lại (stepexec.sheet_tap); «err»: bước «nếu thấy» thôi chờ (stepexec._buy_error)
        self.nav.purchase_stops = {"ok": self._rule_alts("purchase_success") if "purchase_success" in fresh else [],
                                   "fail": [a for k in fresh if k != "purchase_success" for a in self._rule_alts(k)], "err": game_err}
        self.nav.sheet_info = None
        self.nav.sheet_ready = sheet_st is not None       # (đã kiểm hai lần: không có bảng mua ngay trước bước đầu — bấm ô gói)
        try:
            for i, st in enumerate(plist):
                if i == mi and not stepexec.is_sheet(st):
                    won, boxed = self._success_look(store)
                    if won or boxed:                    # hộp của lần mua TRƯỚC trượt vào sau vòng kiểm «màn sạch» ở trên
                        failed, fail_why = True, "%s — màn hình đã có %s trước khi bấm" % (
                            stepexec.said(st, pv), "chữ «nạp thành công»" if won else "hộp xác nhận mua của Apple («You're all set»)")
                        break                           # (bước bảng mua tự kiểm ở mỗi lần nhìn — stepexec.sheet_tap)
                    at_mark()                        # bước mốc thường: mốc ngay TRƯỚC bước (cả lúc bước còn chờ chữ — như cách cũ)
                    touched = True
                pre = not state["marked"]
                before, last = last, "type" if st.get("type") == "type" else last      # (bước gõ tính ngay cả khi không gửi được gì: vẫn chưa có gì được xác nhận)
                # Kiểm màn hình trước bước mua (bước có ảnh mẫu): khác ảnh mẫu → không làm bước này. Chưa chạm gì → «lỗi tool»;
                # đã chạm (risky) → đi tiếp xuống phần đọc kết quả như mọi lần mua dở (không chắc thì đối soát, không báo «chưa mua»).
                # `buying`: bộ xử lý màn hình lạ không cho AI bấm trong giai đoạn mua. Đếm lệnh xuống board TỪ TRƯỚC bước kiểm: lệnh nào đi ra
                # trong lúc kiểm (cất con trỏ, hay bất cứ cú bấm nào) cũng làm đơn thành «không chắc» — trừ TRƯỚC mốc tiền (chưa thể trừ tiền).
                sent0 = getattr(self.nav, "_hid_sent", 0)
                try:
                    self.nav.buying = True
                except Exception:
                    pass
                try:
                    seen, gwhy = stepexec.screen_gate(self.nav, st, self.abort)
                finally:
                    try:
                        self.nav.buying = False
                    except Exception:
                        pass
                if getattr(self.nav, "_hid_sent", 0) != sent0:     # có lệnh bấm / gõ ra board trong lúc kiểm màn hình → coi như đã chạm
                    if pre:
                        pre_acted = True
                    else:
                        touched = True
                        self.risky = True
                if not seen:
                    if st.get("optional"):
                        continue
                    failed, fail_why = True, "%s — %s" % (stepexec.said(st, pv), gwhy)
                    break
                if i == mi:
                    self.nav.money_mark = at_mark       # bước bảng mua gọi mốc ngay trước cú bấm nút của bảng (stepexec.sheet_tap)
                # ngay trước bước xác nhận cuối (gõ xong mật khẩu → «Sign In»): một lần nhìn. Đã `early` mà kịch bản không có hộp Apple để tìm thì khỏi nhìn
                if asked and i == submit and "purchase_success" in fresh and (store or not early):
                    self._looked = False
                    won, boxed = self._success_look(store)
                    clean = self._looked and not (won or boxed or early or self._store_ok)
                    early = early or won
                    # vừa gõ xong mật khẩu, CHƯA xác nhận: hộp Apple đang có chắc chắn là của lần mua trước → lần mua này không nhận hộp Apple nào làm
                    # bằng chứng nữa (không phân biệt được cũ / mới — đối soát). «Vừa gõ xong» = từ bước gõ tới đây KHÔNG bước nào gửi lệnh ra board (bước
                    # chờ / nhìn, bước có điều kiện không thấy gì để bấm, cất con trỏ đều không tính); có bước khác đã gửi lệnh (có thể chính là cú xác
                    # nhận) thì chưa chắc hộp là cũ → không kết luận.
                    self._store_old = self._store_old or (boxed and before == "type")
                    self._prove()                       # (hộp hoá ra là cũ: rút lại lời «Apple ĐÃ báo» nếu đã ghi)
                if self._pay_sent is None and i >= pay_at:
                    self._pay_sent = getattr(self.nav, "_hid_sent", 0)       # hộp Apple chỉ là bằng chứng khi thấy SAU một lệnh ra board từ đây (_saw_store)
                do = st
                if early and st.get("type") == "tap_if" and st.get("until") and self._store_alts([st]):
                    do = {k: v for k, v in st.items() if k != "until"}          # `until` đã có sẵn từ hộp cũ → không được kết thúc sớm, phải chờ hộp của Apple
                sent1 = getattr(self.nav, "_hid_sent", 0)
                try:
                    ok, why, acted = stepexec.exec_step(self.nav, do, pv, self.abort)
                except Exception:
                    # Bước ném lỗi giữa chừng (rớt cổng serial…): nếu lệnh bấm/gõ ĐÃ được ghi ra cổng thì iPhone có thể đã nhận → «không chắc»,
                    # tuyệt đối không được báo «chưa mua». TRƯỚC mốc tiền thì không: money_problems bảo đảm bước ở đó không thể trả tiền (chỉ bấm
                    # ô gói / chờ / lướt). `_marked`: đã vào mốc (kể cả khi chính việc báo mốc / ghi sổ ném lỗi) → như sau mốc.
                    if (state["marked"] or self._marked) and getattr(self.nav, "_hid_sent", 0) != sent0:
                        self.risky = True
                    raise
                finally:
                    self.nav.money_mark = None
                if getattr(self.nav, "_hid_sent", 0) != sent1:     # bước này có lệnh bấm / phím ra board (lệnh gửi lúc kiểm màn hình trước bước không tính)
                    last = st.get("type")
                early = early or bool(self.nav.sheet_early)
                signed = signed or bool(i == submit and clean and ok and acted)
                if self._typed_at is None and store and state["marked"] and st.get("type") == "type" and (asked or "apple.password" in str(st.get("text") or "")):
                    self._typed_at = getattr(self.nav, "_hid_sent", 0)       # từ đây lệnh kế tiếp ra board là cú xác nhận mật khẩu (_confirmed)
                asked = asked or bool(ok and state["marked"] and self._asks_password(st))
                if i == mi and state["marked"]:
                    touched = True                      # đã qua mốc tiền ở bước này (kể cả khi cú bấm sau mốc không thành)
                if i == mi and not state["marked"]:
                    # bước mốc xong mà CHƯA tới mốc (bảng mua không đủ / không hiện…): KHÔNG chạy tiếp các bước sau như thể chưa chạm tiền
                    # (money_problems không cho bước mốc «bỏ qua nếu lỗi» — đây là chốt thứ hai)
                    failed, fail_why = True, "%s — %s" % (stepexec.said(st, pv), stepexec.observed_why(st, why) if not ok else
                                                          "bước «mốc tiền» xong mà chưa tới mốc")
                    break
                # bước có điều kiện xong theo hai kiểu — đã bấm (acted) hay không thấy nên bỏ qua (chưa đụng gì vào máy): chỉ kiểu đầu là «đã chạm»
                if acted or (ok and st.get("type") in stepexec.INPUT_TYPES and st.get("type") != "tap_if"):
                    if state["marked"]:
                        touched = paid = True
                        self.risky = True               # từ đây: chưa xác nhận thì không được báo failed
                    else:
                        pre_acted = self._card_tapped = True
                elif not ok and stepexec.is_sheet(st):
                    paid = False                        # bảng mua chưa được bấm lần nào (kể cả kịch bản không khai mốc: ô gói đã bấm chỉ mở bảng)
                if store and early and paid and state["marked"]:
                    self._game_said = True              # (từ đây kết luận chỉ còn «đã mua» hoặc «game báo mà thiếu hộp Apple» — không bao giờ «chưa mua»)
                    self._prove()
                if not ok and not st.get("optional"):
                    failed, fail_why = True, "%s — %s" % (stepexec.said(st, pv), stepexec.observed_why(st, why))
                    break
                stepexec._sleep(stepexec.STEP_GAP, self.abort)
        finally:
            self.nav.purchase_stops = None
            self.nav.money_mark = None
            self.nav.sheet_ready = False
            info = getattr(self.nav, "sheet_info", None) or {}
            self.nav.sheet_info = None
            if info.get("name") or info.get("price"):
                self._say("Bảng mua App Store: %s%s" % (("gói «%s»" % info["name"]) if info.get("name") else "",
                                                       (" · giá «%s»" % info["price"]) if info.get("price") else ""))
        stale_ok = False
        proof = self._store_ok or (asked and not failed and not early)
        unproven = "purchase_success" in fresh and not (paid and (proof or not means))
        if unproven:                                    # `early`: đã từng thấy sau cú chạm trả tiền (kể cả khi giờ không còn trên màn)
            stale_ok = early or ((pre_acted or touched) and self._fresh_on_screen(["purchase_success"]) is not None)
            if not touched:                             # trước mốc: chưa cú chạm nào trả tiền được → chữ đó không nói gì về lần mua này
                fresh = [k for k in fresh if k != "purchase_success"]
        if not touched:
            # lỗi TRƯỚC mốc tiền / trước khi chạm vào gì (vd không thấy ô gói). Đã bấm gì đó (ô gói) mà game đang báo chữ của luật pool (lỗi mua /
            # không mua được / Apple chặn) → đọc kết quả như mọi lần mua; không thì «lỗi tool» (chưa thể trừ tiền)
            hit = self._fresh_on_screen(fresh) if pre_acted and not stale_ok else None
            if hit is None:
                return "failed_tool", "không bắt đầu mua được (%s)%s%s" % (fail_why, "; chưa tới nút mua — chưa thể trừ tiền" if pre_acted else "",
                                                                       "; hộp «nạp thành công» trên màn là của lần mua trước" if stale_ok else "")

        # (3) đọc kết quả: chỉ chữ MỚI xuất hiện sau khi bấm (cất con trỏ để nó không che chữ)
        stepexec.park(self.nav)
        # Từ mốc tiền trở đi, chữ «nạp thành công» THIẾU bằng chứng (đã thấy, hoặc thấy ở bất cứ lần nhìn nào lúc đọc kết quả — `fresh` vẫn giữ nó để
        # nó thắng các luật âm) → LUÔN là «không chắc»: không «đã mua», cũng không «thất bại» / «không mua được»; `risky` giữ nguyên bật.
        try:
            self._coin_pack = self._coin_package(info.get("name") or "", item)
            if store and touched and paid and state["marked"] and "purchase_success" in fresh and not (unproven or early or stale_ok or self._game_said):
                # được xét «game báo lỗi mua dù Apple đã báo xong» (_read_result nhận hộp, _rc_run gỡ). `skip`: thiếu điều kiện để chứng minh → không chạm gì, chỉ ghi vào lời đối soát
                old, tail, debt = self._coin_old(), self._rc_tail(), self._coin_debt()
                skip = ("kịch bản không có đoạn cuối «Shop → You can purchase → Terms of Use»" if tail is None else debt if debt else
                        "không đọc chắc số coin trước khi mua" if old is None else "không rõ số coin của gói" if self._coin_pack is None else "")
                self._rc = {"old": self._coin_seen if old is None else old, "coins": self._coin_pack, "tail": tail, "go": not skip, "skip": skip, "debt": debt,
                            "sheet": sheet_st, "pv": pv, "store": store,
                            "seen": False, "kicked": False, "touched": False, "entered": False, "ab": None, "now": None, "won": ""}
        except Exception as e:                               # tiền có thể đã trừ: phần chuẩn bị này hỏng thì đọc kết quả y như trước giờ (không so coin, không gỡ)
            self._rc = self._coin_pack = None
            self._say("Không chuẩn bị được việc so coin / gỡ lỗi mua (%s) — đọc kết quả như thường" % e.__class__.__name__)
        w, rule = self._read_result(fresh) if not (touched and stale_ok) else (None, None)
        rc, res = self._rc, None
        if w is None and rc and rc["seen"] and rc["go"] and self._store_mine and not self._store_old:
            res = self._rc_run()
            if res["kind"] == "clean":                       # chữ thành công hiện ra trước khi chạm gì: xét như mọi lần mua thường
                w, res, self._look_img = "purchase_success", None, res.get("img")
            elif res["kind"] == "ok":
                rc["won"] = "box" if res["box"] else "corner"
                if not res["box"]:
                    self._coin_owed = (rc["old"], rc["old"] + rc["coins"])
                self._say("Gỡ lỗi mua xong (%s): game đã cộng coin cho «%s» — %s" % (res["step"], item.get("name") or item.get("code"), (
                    "hộp «nạp thành công» ghi %s → %s" % tuple(self._coin_fmt(v) for v in rc["ab"])) if rc["ab"] else "số coin ở góc là %s" % self._coin_fmt(rc["now"])), "ok")
                self.risky = False
                return "ok", ""
        # hộp «nạp thành công» của gói TRƯỚC (đã tính nhờ số coin ở góc) còn nợ → chữ thành công này phải đúng số của gói này mới tính
        if w == "purchase_success" and self._coin_owed is not None and not self._coin_own_box(store):
            w, stale_ok = None, True
        # game vừa báo LỖI cho lần mua này mà coin của gói TRƯỚC còn chưa về đủ → chữ thành công hiện sau đó có thể là của gói trước: không tính cho gói này
        if w == "purchase_success" and rc and (rc["seen"] or err_seen[0]) and rc["debt"]:
            w, stale_ok = None, True
        # BỘ LỌC CUỐI (kịch bản có `shot: store`): xét hộp Apple của chính lần mua này SAU khi đọc kết quả xong (_read_result còn có thể thấy hộp)
        no_box = bool(store) and (self._store_old or not self._store_mine)
        if w == "purchase_success" and no_box and signed and not (unproven or failed or early or stale_ok) and self._coin_instead():
            no_box = self._game_said = False             # số coin thay cho hộp Apple: đi tiếp như một lần mua đủ bằng chứng (không để câu «thiếu hộp Apple» sót lại)
        if w == "purchase_success" and (unproven or no_box):
            w, stale_ok = None, True
        if store and stale_ok and paid and touched:
            self._game_said = True                       # ghi sổ trước các việc còn lại (lần nhìn cuối, gửi ảnh — có thể lâu)
            self._prove()
        if w == "purchase_success":   # (chỉ được xét khi đã có cú chạm trả tiền + bằng chứng — xem `paid` ở trên)
            self.risky = False
            return "ok", ""
        if w == "purchase_fail":
            self.risky = False
            return "failed", "game báo nạp thất bại" + self._note(rule)
        if w == "package_unavailable":
            self.risky = False
            return "unavailable", "gói không mua được (đã mua / hết lượt)" + self._note(rule)
        if w == "payment_problem":
            self.risky = False                       # Apple chưa cho mua (hộp thoại chặn trước khi trừ tiền)
            return "failed_pay", ("Apple ID của máy không trả được (hết số dư / thiếu phương thức thanh toán — màn «Insufficient Remaining Store "
                                  "Credit») — nạp tiền / thêm thanh toán cho Apple ID của máy, sửa số dư ví trên web cho khớp rồi bấm Chạy lại")
        if not touched:                                  # trước mốc tiền: game báo chữ của luật nhưng chưa kết luận được — chưa thể trừ tiền
            return "failed_tool", "không bắt đầu mua được (%s); game hiện chữ của luật nhưng không kết luận được — chưa tới nút mua" % fail_why
        self.risky = True
        old_game = " — màn hình có chữ «nạp thành công» nhưng không có bằng chứng là của lần mua này (có thể của lần mua trước), không tính" if stale_ok else ""
        nth = re.search(r" lượt \d+/\d+$", self._buy_turn)       # (đơn mua nhiều lượt: lời phải nói rõ lượt nào)
        me = "«%s»%s" % (item.get("name") or item.get("code"), nth.group(0) if nth else "")
        why = "Không xác nhận được kết quả mua %s%s%s%s" % (
            me, "" if stale_ok else " sau %d giây" % self.purchase_wait, (" (" + fail_why + ")") if failed else "", old_game)
        # Lần nhìn CUỐI: hộp Apple đang còn trên màn → ghi nhận + ảnh `store` của đơn. Chỉ quyết LỜI báo — kết luận ở dưới luôn là «không chắc», không
        # bao giờ nâng thành «đã mua». Người đối soát (và cảnh báo của web) dựa vào câu «Apple ĐÃ báo mua thành công» → chỉ nói khi đúng là của lần này.
        still = self._store_on_screen(plist)
        if not paid:                                     # chưa cú bấm trả tiền nào chạy (vd board từ chối lệnh): không hộp nào là của lần mua này
            self._store_mine = False
            self._prove()
        apple = self._store_mine and not self._store_old
        # (câu chính đứng ĐẦU ở mọi nhánh — WHY_MAX chỉ cắt đuôi)
        pkg = " Gói %s%s" % (me, (" (" + fail_why + ")") if failed else "")
        if apple and stale_ok and rc and rc["seen"] and rc["debt"]:
            why = self._rc_why(None, pkg, game=True)
        elif apple and stale_ok:                         # có hộp Apple; chữ của game cũng có mà không gán được cho lần mua này
            why = self.STORE_GAME % (" — hộp đang còn trên màn, chưa đóng" if still else "") + pkg
        elif apple and rc and rc["seen"]:                # game báo lỗi mua dù Apple đã báo xong, vào lại cửa hàng mà chưa đủ bằng chứng (hoặc không gỡ được)
            why = self._rc_why(res, pkg)
        elif apple:
            # Apple đã báo mua XONG mà game chưa xác nhận: vẫn đối soát (không tự coi là đã mua), nhưng người đối soát phải biết điều đó
            why = self.STORE_SAID % ("hộp không đóng nên " if still else "") + (
                "%s %s%s. " % (self.RC_TODO, self.RC_KICKED[0].upper(), self.RC_KICKED[1:]) if rc and rc["kicked"] else "") + why
        elif store and stale_ok and paid:                # game báo thành công mà không có hộp Apple của lần mua này: nói thẳng
            why = self.NO_STORE + (" " + self.OLD_BOX if self._store_ok or self._store_old else "") + pkg
        elif self._neg_said:                             # game báo lỗi / không mua được mà mật khẩu Apple đã xác nhận: có thể đã trừ tiền
            why = self._neg_why() + (" " + self.OLD_BOX if self._store_ok or self._store_old else "") + pkg
        elif self._store_ok and paid:                    # chỉ thấy hộp Apple CŨ, game không báo gì
            why = self.OLD_BOX + " " + why
        elif self._store_ok:                             # chưa bấm trả tiền: chữ của game / hộp Apple trên màn đều là của lần mua trước (lý do bước hỏng đứng cuối)
            why = "Không xác nhận được kết quả mua%s. %s%s" % (old_game, self.UNPAID_BOX, pkg)
        return "uncertain", why[:self.WHY_MAX]

    WHY_MAX = 400           # lời đối soát của một lần mua (web nhận ≤ 500 ký tự cho lời kết quả — gateway.result)
    # (hai câu của Apple dưới đây bắt đầu bằng APPLE_SAID, câu NO_STORE bằng GAME_SAID: Runner._paid_conflict nhận ra bằng chứng đã mua qua đúng các chữ đó)
    STORE_SAID = "Apple ĐÃ báo mua thành công («You're all set») nhưng %schưa thấy game xác nhận — kiểm coin trong game. "
    NO_STORE = ("game báo «nạp thành công» nhưng chưa thấy hộp xác nhận của Apple («You're all set») của lần mua này — không tự tính là đã nạp; "
                "kiểm coin trong game.")
    STORE_GAME = ("Apple ĐÃ báo mua thành công («You're all set»%s). Có chữ «nạp thành công» của game nhưng không gán được cho lần mua này (có thể của "
                  "lần mua trước) — không tự tính là đã nạp; kiểm coin trong game.")
    OLD_BOX = "Có thấy hộp «You're all set» của Apple nhưng nó đã có từ TRƯỚC cú trả tiền — không phân biệt được với hộp của lần mua này."
    UNPAID_BOX = "Có thấy hộp «You're all set» của Apple nhưng chưa có cú bấm trả tiền nào — không phải của lần mua này."
    STORE_LEFT = ("hộp xác nhận mua của Apple («You're all set») của lần mua trước còn mở trên máy: gói này CHƯA mua, chưa chạm gì. Đóng hộp đó trên máy "
                  "trước khi cho mua tiếp")
    _store_ok = False       # đã thấy hộp xác nhận của Apple từ khi bắt đầu lần mua này (trường hợp `shot: store` khớp / lúc đọc kết quả): chặn luật âm
    _store_mine = False     # … và thấy SAU một lệnh bấm / phím từ bước trả tiền trở đi → bằng chứng của CHÍNH lần mua này
    _store_old = False      # hộp Apple đã có sẵn ngay trước cú «Sign In» → không hộp nào của lần mua này còn làm bằng chứng được
    _pay_sent = None        # nav._hid_sent ngay trước bước trả tiền của lần mua này (None = chưa tới bước đó)
    GAME_NEG = ("purchase_fail", "package_unavailable")      # luật âm đọc chữ của GAME (khác `payment_problem` — chữ của Apple, chặn trước khi trừ tiền)
    NEG_PAID = ("Game báo %s nhưng mật khẩu Apple của lần mua này ĐÃ được xác nhận («Sign In») nên Apple CÓ THỂ ĐÃ TRỪ TIỀN — kiểm coin trong game và lịch sử mua "
                "của Apple ID trước khi nạp tay / hoàn tiền.")
    _typed_at = None        # nav._hid_sent ngay sau khi gõ mật khẩu Apple của lần mua này (None = chưa gõ, hoặc kịch bản không có `shot: store`)
    _neg_said = None        # (luật GAME_NEG, chi tiết luật) đã hiện ổn định SAU khi mật khẩu được xác nhận → chỉ dùng cho lời đối soát

    def _confirmed(self) -> bool:
        """Đã có lệnh bấm / phím ra board SAU khi gõ mật khẩu Apple = cú xác nhận («Sign In») của lần mua này có thể đã chạy → Apple có thể đã trừ tiền. Đếm lệnh chứ không xét bước
        có xong không: board im lặng / bước báo hỏng sau khi gửi thì lệnh vẫn có thể đã tới máy. Cất con trỏ không tính là lệnh."""
        return self._typed_at is not None and getattr(self.nav, "_hid_sent", 0) > self._typed_at

    def _neg_why(self) -> str:
        key, rule = self._neg_said
        text = str((rule or {}).get("value") or "").strip()[:60]
        return self.NEG_PAID % (("không mua được" if key == "package_unavailable" else "nạp thất bại") + (" (chữ «%s»)" % text if text else ""))

    def _saw_store(self):
        """Vừa thấy hộp xác nhận mua của Apple. Tính là của chính lần mua này chỉ khi đã có lệnh bấm / phím RA BOARD kể từ bước trả tiền — so số đếm
        lệnh chứ không chờ bước xong: hộp có thể hiện (và được chụp) ngay GIỮA bước trả tiền, sau cú bấm của nó. Cất con trỏ không tính là lệnh."""
        self._store_ok = True
        if self._pay_sent is not None and getattr(self.nav, "_hid_sent", 0) > self._pay_sent:
            self._store_mine = True
            self._prove()

    _game_said = False      # game đã báo «nạp thành công» mà chưa có hộp Apple của lần mua này (chỉ kịch bản có `shot: store`) → lời NO_STORE
    _buying = ""            # tên gói đang mua (_buy_one), "" = không ở giữa lần mua nào
    _proved = None          # bằng chứng đã ghi xuống sổ gần nhất

    def _prove(self):
        """BẰNG CHỨNG TIỀN xuống sổ NGAY lúc biết, trước lệnh kế tiếp ra máy (on_proof — Runner ghi, fsync): đã mua chắc mấy gói, gói nào; gói đang mua thì Apple / game
        đã nói gì. App chết ngay sau đó thì lời đối soát vẫn nói đủ (cut_outcome). Không có gì mới → không ghi. Ghi không được → LedgerLost: không làm gì thêm
        trên máy, không mua tiếp."""
        if self.on_proof is None or not self._marked:
            return
        said = "" if not self._buying else APPLE_SAID if self._store_mine and not self._store_old else GAME_SAID if self._game_said else ""
        if not (said or self.bought or self._proved):
            return
        names = {it.get("code"): it.get("name") or it.get("code") for it in self.job.get("items") or []}
        rec = {"bought": self.bought, "total": sum(int(it.get("qty") or 1) for it in self.job.get("items") or [] if id(it) not in self._skip),
               "got": ", ".join("%s×%d" % (names.get(r["code"]) or r["code"], r["qty_done"]) for r in self.results if r["qty_done"]),
               "items": self._items(), "said": said, "name": self._buying if said else ""}
        if rec == self._proved:
            return
        try:
            self.on_proof(rec)
        except Exception as e:
            self._say("Không ghi được vào sổ đơn: đã mua %d/%d gói%s — dừng, không mua tiếp" % (rec["bought"], rec["total"], ("; gói «%s»: %s" % (rec["name"], said)) if said else ""), "bad")
            raise LedgerLost("không ghi được sổ đơn sau khi đã mua (%s)" % store.err_text(e)[:120]) from e
        self._proved = rec

    @staticmethod
    def _store_alts(plist) -> list:
        """Chữ hộp xác nhận mua của Apple: của trường hợp / bước sẽ chụp ảnh `store` trong các bước mua (store_anchors — kể cả trường hợp thừa hưởng
        `shot` của bước). Kiểu khai không nhận ra được hộp Apple đã bị từ chối trước khi nhận đơn (store_problems)."""
        return [a for _st, text in store_anchors(plist) if stepexec.success_anchor(text) for a in stepexec.alternatives(text)]

    @staticmethod
    def _asks_password(st: dict) -> bool:
        """Bước `st` xong nghĩa là đã THẤY hộp mật khẩu Apple: bước bảng mua có `confirm`, hoặc bước chờ / kiểm chữ mà mọi cách viết đều là chữ hộp đó."""
        if stepexec.is_sheet(st):
            return bool(stepexec.alternatives(str(st.get("confirm") or "")))
        alts = stepexec.alternatives(str(st.get("text") or "")) if st.get("type") in ("wait_text", "assert_text") else []
        return bool(alts) and all(any(text_has(norm_text(a), w) for w in stepexec.alternatives(MANUAL_GUARD["confirm"])) for a in alts)

    def _proof_means(self, plist) -> bool:
        """Kịch bản có phương tiện cho BẰNG CHỨNG «chính lần mua này đã trả tiền» không (xem _buy_one): trường hợp `shot: store` hoặc bước thấy hộp
        mật khẩu. KHÔNG thu hẹp thành «chỉ hộp Apple»: kịch bản chỉ có bước hộp mật khẩu sẽ rơi vào nhánh «không phương tiện» và được tính «đã
        mua» dễ hơn. Đòi hộp Apple khi kịch bản có `shot: store` là bộ lọc riêng ở cuối _buy_one."""
        return bool(self._store_alts(plist)) or any(self._asks_password(st) for st in plist)

    def _store_look(self, store: list) -> tuple:
        """MỘT lần nhìn SAU các bước mua: (chữ cả màn đã chuẩn hoá — None nếu chụp / đọc lỗi, có hộp xác nhận mua của Apple — chữ `store` — không).
        Thấy hộp thì ghi nhận (_saw_store) và xếp CHÍNH ảnh của lần nhìn này làm ảnh `store` của đơn, qua đường ảnh bằng chứng thường (_on_shot: mỗi
        lần mua một ảnh, giữ chỗ cho bill, lỗi thì bỏ qua) — không chụp thêm, không lệnh nào ra board. Web dựa vào ảnh này (hoặc câu «Apple ĐÃ báo mua
        thành công») để cảnh báo «máy đã trả tiền».
        Xếp ảnh KHÔNG đòi điều kiện «đã có lệnh ra board từ bước trả tiền»: lúc kiểm màn hình trước chính bước đó (screen_gate) máy có thể tạm dừng chờ
        người vận hành, họ tự tay bấm mua thì tiền đã trừ mà tool không gửi lệnh nào. Thừa một cảnh báo nhẹ hơn nhiều so với mất nó khi đã trả tiền."""
        look = _KeepShot(self.nav)
        try:
            txt = stepexec._screen_text(look)
        except stepexec.Aborted:
            raise
        except Exception:
            return None, False
        self._look_img = look.img                        # (ảnh có chữ «nạp thành công» → đọc số coin sau khi mua trên chính ảnh này — _coin_after)
        if not any(text_has(txt, a) for a in store):
            return txt, False
        if look.img is None:                             # (không có ảnh để gắn — đừng để _on_shot chụp thêm lần nữa)
            self._saw_store()
        else:
            self._on_shot("store", look.img)
        return txt, True

    def _store_on_screen(self, plist) -> bool:
        """Lần nhìn CUỐI: màn hình đang còn hộp xác nhận mua của Apple không (_store_look). Kịch bản không khai hộp đó → không nhìn."""
        alts = self._store_alts(plist)
        return bool(alts) and self._store_look(alts)[1]

    def _rule_alts(self, when: str) -> list:
        """Mọi cách viết của luật pool `when` (kể cả luật có sẵn của tool — BUILTIN_RULES)."""
        extra = [{"when": when, "value": BUILTIN_RULES[when]}] if when in BUILTIN_RULES else []
        return [a for r in list(self.rules) + extra if r.get("when") == when for a in stepexec.alternatives(str(r.get("value") or ""))]

    def _fresh_on_screen(self, fresh: list):
        """Luật kết quả MỚI (`fresh`) nào đang có chữ trên màn hình — một lần nhìn; None nếu không có / đọc lỗi."""
        try:
            txt = stepexec._screen_text(self.nav)
        except stepexec.Aborted:
            raise
        except Exception:
            return None
        return next((k for k in fresh if match_rule(txt, self.rules, k)), None)

    def _success_look(self, store: list) -> tuple:
        """MỘT lần nhìn: (thấy chữ «nạp thành công» của game?, thấy hộp xác nhận mua của Apple — chữ `store`?); lỗi đọc → (False, False)."""
        try:
            txt = stepexec._screen_text(self.nav)
        except stepexec.Aborted:
            raise
        except Exception:
            return False, False
        self._looked = True                              # (đọc được thật — phân biệt với «không thấy vì chụp / đọc lỗi»)
        return bool(match_rule(txt, self.rules, "purchase_success")), any(text_has(txt, a) for a in store)

    PRE_LOOKS = 3           # số lần nhìn LIỀN NHAU phải sạch chữ «nạp thành công» + hộp Apple cũ trước khi được mua
    NEG_LOOKS = 2           # chữ «thất bại» / «không mua được» phải thấy ở bấy nhiêu lần nhìn LIỀN NHAU…
    NEG_GRACE = 30.0        # …và đã hiện ít nhất bấy nhiêu giây mà vẫn không thấy «thành công» thì mới kết luận.
                            # Dài có chủ ý: game / mạng chậm có thể hiện «thành công» tới 15–20 s sau khi bấm, trong khi một
                            # nhãn có sẵn («Đã mua gói này») ở ô khác của cửa hàng có thể hiện muộn hơn cả lần kiểm trước khi
                            # mua. Chỉ tốn thời gian ở đường «thất bại» (hiếm) — đổi lại không báo sai «chưa nạp» cho đơn đã trừ tiền.
                            # CỐ ĐỊNH, không co theo purchase_wait: purchase_wait ngắn hơn (~40 s) thì không bao giờ đủ thời gian
                            # để kết luận «thất bại» → đơn chuyển ĐỐI SOÁT (hướng an toàn), không bao giờ báo sai.

    def _read_result(self, fresh: list):
        """Đọc kết quả một lần mua. Trả (luật khớp, chi tiết luật) hoặc (None, None) nếu hết giờ vẫn chưa rõ.

        «Thành công» thắng: thấy chữ nạp thành công (mới xuất hiện) ở bất kỳ lần nhìn nào là xong.
        «Thất bại» / «không mua được» thì KHÔNG kết luận ngay ở lần nhìn đầu tiên: phải thấy ở NEG_LOOKS lần
        nhìn liền nhau và đã hiện được NEG_GRACE giây mà vẫn không có chữ thành công. Lý do: báo «chưa nạp» cho
        một đơn thật ra ĐÃ trừ tiền là sai lầm đắt nhất — một nhãn có sẵn bị đọc hụt lúc kiểm trước khi mua, hay
        một lần OCR đọc nhầm, không được phép quyết định thay cho kết quả thật đang hiện ra chậm.
        Đã thấy hộp «You're all set» của lần mua này (`_store_ok` — bước mua đã bấm nó, hoặc thấy ở bất cứ lần nhìn nào tại đây) = Apple ĐÃ trừ tiền →
        không luật âm nào được kết luận nữa: chỉ còn chờ chữ thành công của game, hết giờ thì (None, None) → đối soát.
        Mật khẩu Apple đã được xác nhận (_confirmed) mà chưa thấy hộp đó: Apple CÓ THỂ đã trừ tiền → chữ lỗi của GAME (GAME_NEG) cũng không được kết luận, chỉ ghi lại cho lời
        đối soát (_neg_said) rồi chờ tiếp như trên; chữ của Apple (`payment_problem`) vẫn kết luận như thường, và được xét trước khi cùng màn.
        Mỗi lần nhìn ghi nhận hộp Apple + xếp ảnh `store` của chính lần nhìn đó (_store_look) TRƯỚC khi xét chữ thành công (cùng một màn có cả hai thì
        hộp vẫn được tính; hộp thoáng hiện rồi đóng trước lần nhìn cuối thì đơn vẫn có ảnh). Trả «purchase_success» CHƯA phải là
        «đã mua»: bên gọi (_buy_one) còn xét bằng chứng, trong đó có hộp Apple khi kịch bản có `shot: store`."""
        store = self._store_alts((self.steps or {}).get("purchase") or [])
        end = time.time() + self.purchase_wait
        grace = self.NEG_GRACE
        neg, neg_rule, neg_count, neg_at = None, None, 0, 0.0
        rc, errs = self._rc, 0                          # (đặt khi lần mua này được xét «hộp lỗi mua» — xem _rc_run)
        mute = self.GAME_NEG if self._confirmed() else ()                 # (không lệnh nào ra board trong lúc đọc kết quả → xét một lần là đủ)
        negs = sorted((k for k in fresh if k != "purchase_success"), key=lambda k: k in mute)
        while True:
            if self.abort and self.abort():
                raise stepexec.Aborted()
            txt, _boxed = self._store_look(store)       # None = chụp/OCR lỗi tạm thời → coi như chưa nhìn được, thử lại
            if txt is not None:
                if "purchase_success" in fresh:
                    r = match_rule(txt, self.rules, "purchase_success")
                    if r:
                        return "purchase_success", r
                if rc and not rc["seen"] and not _boxed and self._store_mine and not self._store_old:
                    rc["kicked"] = rc["kicked"] or text_has(txt, self.NOT_LOGGED)
                    errs = errs + 1 if any(text_has(txt, h) for h in self.ERR_HINT) and self._rc_look(self._look_img)["kind"] == "error" else 0
                    if errs >= 2:                       # Apple đã báo xong mà game báo lỗi mua, hai lần nhìn liền nhau: đứng chờ thêm vô ích (hộp che màn) → bên gọi gỡ
                        rc["seen"] = True
                        if rc["go"]:
                            return None, None           # (không gỡ được — thiếu điều kiện — thì chờ hết giờ như trước giờ)
                hit = None if self._store_ok else next(((k, match_rule(txt, self.rules, k)) for k in negs if match_rule(txt, self.rules, k)), None)
                if hit is None:
                    neg, neg_count = None, 0
                else:
                    if hit[0] != neg:
                        neg, neg_count, neg_at = hit[0], 0, time.time()
                    neg_rule, neg_count = hit[1], neg_count + 1
                    if neg_count >= self.NEG_LOOKS and time.time() - neg_at >= grace:
                        if neg not in mute:
                            return neg, neg_rule
                        self._neg_said = (neg, neg_rule)
            if time.time() >= end:
                # hết giờ: chữ báo lỗi phải đã hiện ỔN ĐỊNH đủ NEG_LOOKS lần nhìn VÀ đủ `grace` giây (như trên) mới nhận;
                # chưa đủ chắc thì «không xác nhận được» (đơn chuyển đối soát — an toàn hơn là báo sai)
                stable = bool(neg) and neg not in mute and neg_count >= self.NEG_LOOKS and time.time() - neg_at >= grace
                return (neg, neg_rule) if stable else (None, None)
            stepexec._sleep(1.0, self.abort)

    # ---------- số coin trước / sau mỗi lần mua ----------
    RC_HEADER = "Terms of Use"                       # chữ ở đầu trang danh sách coin (cũng là bước cuối chặng «vào gói»); số coin của khách nằm cùng hàng, sát mép trái
    COIN_NUM = r"(?!0\d)(\d{1,3}(?:[.,]\d{3})+|\d{1,9})"
    # số ở góc: CẢ dòng chỉ là một con số viết như game viết (từ 1.000 trở lên có dấu ngăn). Có ký hiệu lẻ dính vào («|530», «'530») = có thể chữ số ĐẦU bị đọc hỏng — bỏ ký hiệu
    # rồi nhận «530» thì số cũ sai đúng 1.000, coin chưa cộng cũng ra «khớp gói»; thiếu dấu ngăn («90530») = có vật che dính vào. Cả hai → không đọc chắc
    COIN_LINE = re.compile(r"(?!0\d)(\d{1,3}(?:[.,]\d{3})*)")
    # «30 → 1,530» của hộp «Purchase Successful»: bộ đọc cho mũi tên ra «→», «->», «>» hoặc chỉ còn cái cán «-» (đo ảnh thật 2026-12-28; số coin không bao giờ âm nên «-»
    # không thể là gì khác). Mất hẳn mũi tên thì hai số DÍNH vào nhau («25,002») → KHÔNG tự tách, coi như không đọc được
    COIN_ARROW = re.compile(COIN_NUM + r"\s*(?:-+\s*>|→|>|-)\s*" + COIN_NUM)
    COIN_LEFT = 0.061           # mép trái của số coin ≤ chừng này bề ngang ảnh (đo thật: ngang 0,054–0,058, dọc 0,048–0,051) — con trỏ che mất chữ số ĐẦU («1,530» → «530») thì lệch quá mức này
    COIN_ZOOM = (2, 4)          # dòng «A → B» đọc không ra: cắt riêng dòng đó, phóng to từng này lần rồi đọc lại; MỌI lần phải ra cùng một kết quả (màn DỌC chữ nhỏ: ảnh gốc đọc
                                # «25,002», phóng to đọc đúng «2->5,002»)

    _coin_seen = None           # số coin đọc ở góc danh sách ngay TRƯỚC lần mua này (hai lần nhìn giống nhau), None = không đọc chắc
    _coin_prev = None           # số coin sau gói vừa mua trước đó của CHÍNH đơn này (None = không biết)
    _coin_due = None            # số coin tài khoản PHẢI có khi mọi gói đã tính «đã mua» của đơn đều được cộng đủ (số ban đầu + tổng các gói), None = không biết — xem _coin_debt
    _coin_pack = None           # số coin của gói đang mua (theo tên trên bảng App Store), None = không biết chắc
    _coin_on = False            # lần mua này có chỗ để đọc số coin (kịch bản có bước bảng mua)
    _coin_owed = None           # (cũ, mới) của gói đã tính «đã mua» nhờ số coin ở góc mà hộp «Purchase Successful» của nó CHƯA hiện (có thể trượt sang gói sau)
    _coin_lines = ()            # các dòng «coin trước → sau» của đơn (mỗi dòng ghi rõ gói + lượt), nối vào lời kết quả (_coin_tail)
    _buy_turn = ""              # gói + lượt ĐANG mua («1,000 Coins» lượt 2/2), "" = không đang mua / lượt vừa rồi đã kết luận «đã mua»
    _no_apple = False           # lần mua này được tính «đã mua» nhờ coin A → B, không thấy hộp Apple (_coin_instead)
    _looked = False             # _success_look gần nhất có đọc được màn hình thật không
    _before = None              # ảnh danh sách coin ngay trước khi bấm ô gói
    _look_img = None            # ảnh của lần nhìn gần nhất lúc đọc kết quả (_store_look)
    _rc = None                  # bối cảnh «gỡ hộp lỗi mua» của lần mua này (_buy_one đặt), None = không xét

    @staticmethod
    def _coin_int(s) -> int:
        return int(re.sub(r"\D", "", s))

    @staticmethod
    def _coin_fmt(n) -> str:
        return "?" if n is None else "{:,}".format(n).replace(",", ".")

    def _coin_corner(self, img, lines):
        """Số coin ở góc trên-trái của danh sách coin; None = không chắc. Chỗ của nó suy từ dòng «Terms of Use» (cùng hàng, bên trái) + bề ngang ảnh, nên màn ngang hay dọc đều được."""
        try:
            W, H = self._size(img, lines)
            hd = [ln for ln in lines if text_has(norm_text(ln.get("text")), self.RC_HEADER) and float(ln["y"]) <= 0.12 * H]
            if len(hd) != 1:
                return None
            hd = hd[0]
            row = [ln for ln in lines if ln is not hd and abs(float(ln["y"]) - float(hd["y"])) <= 0.6 * float(hd.get("h") or 0)
                   and float(ln["x"]) < float(hd["x"]) - float(hd.get("w") or 0) / 2]
            if len(row) != 1 or float(row[0]["x"]) - float(row[0].get("w") or 0) / 2 > self.COIN_LEFT * W:
                return None
            m = self.COIN_LINE.fullmatch(str(row[0].get("text") or "").strip())
            return self._coin_int(m.group(1)) if m else None
        except Exception:
            return None

    def _coin_arrow(self, img, lines, zoom=True):
        """(A, B) của dòng «A → B» trong hộp «Purchase Successful»; None = không đọc được. `zoom`: đọc không ra thì cắt riêng dòng đó phóng to đọc lại (tốn thêm hai lần đọc nhỏ)."""
        try:
            W, _H = self._size(img, lines)
            title = next((ln for ln in lines if match_rule(norm_text(ln.get("text")), self.rules, "purchase_success")), None)
            if title is None:
                return None
            mid = [ln for ln in lines if float(ln["y"]) > float(title["y"]) and abs(float(ln["x"]) - float(title["x"])) <= 0.08 * W]

            def read(ls):
                got = [m for m in (self.COIN_ARROW.fullmatch(str(ln.get("text") or "").strip().replace("＞", ">")) for ln in ls) if m]
                return [(self._coin_int(m.group(1)), self._coin_int(m.group(2))) for m in got]
            got = read(mid)
            if got:
                return got[0] if len(got) == 1 else None
            glued = [ln for ln in mid if re.fullmatch(r"[\d.,\s]+", str(ln.get("text") or "")) and float(ln.get("w") or 0) > 0]
            if not zoom or len(glued) != 1 or not hasattr(img, "shape"):
                return None
            x, y, w, h = (float(glued[0][k]) for k in ("x", "y", "w", "h"))
            cut = img[max(0, int(y - 0.8 * h)):int(y + 0.8 * h), max(0, int(x - w / 2 - 2 * h)):int(x + w / 2 + 2 * h)]
            reads = []
            for k in self.COIN_ZOOM:
                big = cv2.copyMakeBorder(cv2.resize(cut, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC), 40, 40, 40, 40, cv2.BORDER_REPLICATE)
                reads.append(read(self.nav.e.text_lines(big) or []))
                if len(reads[-1]) != 1 or reads[-1] != reads[0]:
                    return None
            return reads[0][0]
        except stepexec.Aborted:
            raise
        except Exception:
            return None

    def _coin_old(self):
        """Số coin TRƯỚC lần mua này: số ở góc và số sau gói trước của đơn (có cả hai thì phải bằng nhau — trừ khi số ở góc đúng bằng số cả đơn phải có: coin về trễ đã về nốt sau khi
        đọc số sau gói trước); None = không biết chắc."""
        if self._coin_seen is not None and self._coin_prev is not None and self._coin_seen not in (self._coin_prev, self._coin_due):
            return None
        return self._coin_seen if self._coin_seen is not None else self._coin_prev

    def _coin_debt(self) -> str:
        """Lý do coin của các gói mua TRƯỚC trong đơn chưa chắc đã được cộng đủ lúc bắt đầu lần mua này ("" = chắc đã đủ / đây là gói đầu). Gọi trong _buy_one, trước khi `bought` tăng.
        Còn nợ thì coin về trễ của gói trước nhìn y như coin của gói này → không được dùng số coin để kết luận gói này. Không so với cỡ gói: số ban đầu + TỔNG các gói đã mua mà bằng đúng
        số đang có nghĩa là không gói nào còn thiếu (thiếu gói nào thì tổng nhỏ hơn) → từ đó coin tăng thêm chỉ có thể là của gói đang mua, dù các gói cùng hay khác cỡ."""
        if not self.bought:
            return ""
        if self._coin_due is None:
            return "không đối chiếu được coin của gói mua trước trong đơn"
        if self._coin_due == (self._coin_prev if self._coin_seen is None else self._coin_seen):
            return ""
        return "coin của gói mua trước trong đơn chưa thấy cộng đủ: phải có %s, %s" % (
            self._coin_fmt(self._coin_due), "không đọc được số đang có" if self._coin_seen is None else "danh sách ghi %s" % self._coin_fmt(self._coin_seen))

    @staticmethod
    def _coin_package(name, item):
        """Số coin của gói theo TÊN trên bảng App Store («1000Coins(Paid937+Free63)»); None = không chắc. Tên phải được xác nhận ít nhất một cách — tổng Paid + Free, hoặc chữ gói
        của đơn khi chữ đó chỉ là con số («1,000») — và không cách nào nói khác."""
        t = norm_text(name)
        m = re.match(r"\W*(?:efootball\S{0,3}\s*)?" + JobFlow.COIN_NUM + r"\s*c[o0]ins?", t)
        if not m:
            return None
        n, said = JobFlow._coin_int(m.group(1)), []
        parts = re.search(r"paid\D{0,8}(\d[\d.,]*)\D+free\D{0,8}(\d[\d.,]*)", t)
        if parts:
            said.append(sum(JobFlow._coin_int(p) for p in parts.groups()) == n)
        nums = {JobFlow._coin_int(a) for a in stepexec.alternatives(str((item or {}).get("ocr_text") or "")) if re.fullmatch(JobFlow.COIN_NUM, a.strip())}
        if nums:
            said.append(nums == {n})
        return n if n > 0 and said and all(said) else None

    NO_APPLE = " — không thấy hộp Apple, tính theo coin A → B"       # đuôi dòng coin của lần mua đó trong lời kết quả

    def _forget_buy(self):
        """Xoá số coin + ảnh của MỘT lần mua (những thứ của cả đơn — _coin_prev / _coin_due / _coin_owed / _coin_lines — giữ nguyên)."""
        self._rc = self._before = self._look_img = self._coin_seen = self._coin_pack = None
        self._no_apple, self._neg_said = False, None

    @staticmethod
    def _turn_label(name, n, qty) -> str:
        """Gói + lượt trong lời gửi web: «1,000 Coins» lượt 1/2 (gói chỉ mua một lần thì không ghi lượt). Tên dài thì cắt — lời kết quả có hạn chữ."""
        name = str(name)
        return "«%s»%s" % (name if len(name) <= 28 else name[:27] + "…", " lượt %d/%d" % (n + 1, qty) if qty > 1 else "")

    def _coin_note(self, name, old, new):
        """Ghi «coin trước … → sau …» của một lần mua ĐÃ kết luận «đã mua» (`name`: gói + lượt) vào nhật ký + để dành cho lời kết quả đơn. Chỉ là lời ghi: không đổi kết luận nào."""
        if old is None or new is None:
            self._say("Coin của %s: không đọc được số %s (không ảnh hưởng kết luận mua)" % (
                name, "trước và sau" if old is None and new is None else "trước" if old is None else "sau"))
            return
        diff, pack, due = new - old, self._coin_pack, self._coin_due
        off = diff != pack if pack is not None else diff <= 0
        word = "không rõ số coin của gói" if pack is None else "LỆCH gói %s coin" % self._coin_fmt(pack) if off else "khớp gói"
        if due is not None and pack is not None and off == (new == due):          # số của riêng gói này và số cộng dồn của cả đơn nói khác nhau: coin gói trước về trễ
            off, word = not off, "đủ cả đơn, gồm coin về trễ của gói trước" if off else "nhưng cả đơn phải có %s" % self._coin_fmt(due)
        line = "%s: coin trước %s → sau %s (%s%s, %s)" % (name, self._coin_fmt(old), self._coin_fmt(new), "+" if diff >= 0 else "−", self._coin_fmt(abs(diff)), word)
        line += self.NO_APPLE if self._no_apple else ""
        self._say("%s%s%s" % ("CẢNH BÁO: " if off else "", line, " — kiểm lại coin của khách" if off else ""), "warn" if off else "ok")
        self._coin_lines = tuple(self._coin_lines) + (("CẢNH BÁO: " if off else "") + line,)

    def _coin_after(self, name, img):
        """Sau một lần mua thường đã xong (hoá đơn đã chụp): đọc số coin mới trên CHÍNH ảnh đã thấy «Purchase Successful» (bộ đọc nhớ kết quả của ảnh đó → không chụp, không đọc lại;
        chỉ khi góc màn không cho số khớp mới phóng to dòng «A → B»). Không bao giờ ném lỗi, không đổi kết luận.
        Cũng tính số coin cả đơn PHẢI có (_coin_due): số ban đầu + tổng các gói, KHÔNG theo số vừa đọc — số vừa đọc có thể thiếu coin chưa về. Mất mốc ở gói nào (không đọc được số cũ của gói
        đầu, không rõ cỡ gói, hộp ghi số cũ khác) thì mất luôn cho phần còn lại của đơn."""
        try:
            if not self._coin_on:
                return
            old, new, clash = self._coin_old(), None, False
            due, self._coin_due = self._coin_due, None               # (sau _coin_old — nó cần mốc của các gói trước)
            if img is not None:
                lines = self.nav.e.text_lines(img) or []
                new = self._coin_corner(img, lines)
                if None in (old, new, self._coin_pack) or new - old != self._coin_pack:
                    ab, corner = self._coin_arrow(img, lines), new
                    clash = bool(ab) and old is not None and old != ab[0]
                    if clash and corner in (None,) + ab and self._coin_pack in (None, ab[1] - ab[0]):
                        # hộp tự nó cộng đúng gói mà số đọc ở góc lúc trước khác số cũ trên hộp, số ở góc bây giờ không cãi lại hộp: có thể chỉ là đọc nhầm góc (hai lần nhầm như
                        # nhau), cũng có thể hộp của lần mua khác → không biết bên nào đúng: không nói «LỆCH», cũng không nói «khớp»; mốc coin của đơn coi như mất
                        line = "%s: hộp của game ghi coin %s → %s, số ở góc trước khi mua đọc ra %s — hai số trước không khớp nhau, chưa đối chiếu được" % (
                            (name,) + tuple(self._coin_fmt(v) for v in ab + (old,)))
                        self._say(line)
                        self._coin_lines = tuple(self._coin_lines) + (line,)
                        self._coin_prev = None
                        return
                    if ab:
                        new = ab[1]
                        if clash or corner not in (None,) + ab:
                            self._say("CẢNH BÁO: %s — hộp của game ghi %s → %s nhưng số ở góc: trước %s, sau %s" % (
                                (name,) + tuple(self._coin_fmt(v) for v in ab + (old, corner))), "warn")
                        old = ab[0] if old is None else old
            # (`bought` đã tính cả gói vừa mua) gói đầu: chỉ lấy số ĐỌC Ở GÓC trước khi mua, không lấy số cũ trên hộp — hộp có thể là của một lần mua trước đơn này
            base = self._coin_seen if self.bought == 1 else due
            self._coin_due = base + self._coin_pack if None not in (base, self._coin_pack) and not clash else None
            self._coin_note(name, old, new)
            # số cũ của gói KẾ TIẾP: chỉ nhận khi số vừa đọc (một lần nhìn) khớp đúng phép cộng của gói này — không thì coi như không biết
            self._coin_prev = new if None not in (old, new, self._coin_pack) and new - old == self._coin_pack else None
        except Exception as e:
            self._coin_prev = self._coin_due = None
            self._say("Không so được số coin trước / sau của %s (%s) — không ảnh hưởng kết luận mua" % (name, e.__class__.__name__))

    def _coin_open(self) -> str:
        """Đơn đã mua được ít nhất một lượt mà lượt ĐANG hỏi chưa rõ kết quả: câu nói thẳng là chưa thấy coin của lượt này (các dòng «khớp gói» đi kèm là của lượt TRƯỚC). "" = không cần
        (đơn một lượt; lời đối soát đã tự ghi số coin sau)."""
        rc = self._rc or {}
        if not (self.risky and self.bought and self._buy_turn and self._coin_on) or rc.get("ab") or rc.get("now") is not None:
            return ""
        return "%s: CHƯA %s" % (self._buy_turn, "đối chiếu được coin của lượt này" if self._game_said else "thấy coin của lượt này")

    def _coin_tail(self, msg: str, limit: int = 480) -> str:
        """Nối các dòng «coin trước → sau» của đơn vào CUỐI lời kết quả, còn chỗ tới đâu nối tới đó (câu gốc giữ nguyên; web nhận ≤ 500 ký tự). Dòng cảnh báo được nối trước.
        Câu của lượt chưa rõ kết quả (_coin_open) đứng trước hết và luôn phải có: hết chỗ thì cắt đuôi câu gốc. Chỉ thêm chữ: hỏng gì thì kết quả đơn vẫn ra với câu gốc."""
        try:
            still = self._coin_open()
        except Exception:
            still = ""
        if still:
            msg = msg[:limit - len(still) - 3] + " · " + still
        for ln in sorted(self._coin_lines, key=lambda s: not (s.startswith("CẢNH BÁO") or s.endswith(self.NO_APPLE))):
            if len(msg) + len(ln) + 3 <= limit:
                msg += " · " + ln
        return msg

    def _with_before(self, data):
        """Ảnh JPEG `data` (màn hình bây giờ) + dải trên cùng của ảnh TRƯỚC khi mua (số coin cũ) ghép lên trên, ảnh bây giờ giữ nguyên vẹn. Không ghép được → trả đúng `data`."""
        try:
            top = self._before
            if not data or top is None:
                return data
            after = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            strip = top[:max(24, int(min(top.shape[:2]) * 0.08))]
            if strip.shape[1] != after.shape[1]:         # màn đã xoay chiều giữa hai ảnh
                strip = cv2.resize(strip, (after.shape[1], max(1, int(strip.shape[0] * after.shape[1] / float(strip.shape[1])))))
            bar = np.full((26, after.shape[1], 3), 255, np.uint8)
            cv2.putText(bar, "TREN: truoc khi mua   -   DUOI: sau khi mua", (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
            ok, buf = cv2.imencode(".jpg", np.vstack([strip, bar, after]), [cv2.IMWRITE_JPEG_QUALITY, 90])
            return buf.tobytes() if ok else data
        except Exception:
            return data

    # ---------- game báo LỖI MUA dù Apple đã báo xong: vào lại cửa hàng cho game cộng coin ----------
    # Đơn thật 2026-12-28, gói thứ hai: Apple báo «You're all set» rồi game hiện «An Error Occurred — An error occurred when purchasing eFootball Coins. Check the status of your
    # purchase by going to [Shop] > [eFootball Coins] > [Details].». Chủ dự án: Apple chậm; bấm OK rồi Back → vào lại Shop vài lần là game cộng coin.
    # Gỡ = CHỈ bấm: OK của đúng hộp đó, Back, «Shop», «You can purchase», «Show» (của «Show Ad Rewards?»). KHÔNG có đường nào bấm ô gói / giá / «Purchase» / «Sign In» / «Log in» /
    # «Details», không gõ gì. Không dùng stepexec.exec_step / run_steps (chúng kéo theo luật luôn bật, đóng banner, AI, tìm chữ con): nhìn → nhận MỘT trong vài màn đã biết →
    # bấm dòng NGUYÊN chữ → nhìn lại; lúc con trỏ tới nơi còn nhận màn lần nữa trên ảnh mới. Suốt lúc gỡ `risky` + bằng chứng của Apple (_prove) giữ nguyên: đơn đứt giữa
    # chừng vẫn là đối soát với lời «Apple ĐÃ báo mua thành công».
    # Đủ bằng chứng «đã mua» sau khi gỡ (chủ dự án chốt 2026-12-28) = hộp Apple của chính lần mua này + số coin cũ đọc chắc trước khi mua + một trong hai: (i) hộp «Purchase
    # Successful» ghi A → B với A = số cũ, B − A = coin của gói; (ii) số coin ở góc danh sách, sau khi vào lại, hai lần nhìn đều = số cũ + coin của gói. Khác đi → đối soát.
    # Hộp lỗi mua của GAME, mỗi loại phải thấy CẢ HAI câu trong cùng một lần nhìn. Loại hai (đơn thật 2026-12-29: Apple báo xong rồi game hiện «Unable to Purchase — An unexpected error has
    # occurred. Error code: …») cũng hiện khi khách / tool đóng bảng mua mà CHƯA trả tiền, và khi danh sách coin không mở được → riêng hộp không nói gì về tiền: chỉ có hộp Apple của
    # chính lần mua này mới cho gỡ; không có thì luật pool `purchase_fail` xét như trước giờ khi mật khẩu CHƯA được xác nhận, đã xác nhận thì đối soát (_confirmed)
    ERR_BOXES = (("An error occurred when purchasing", "Check the status of your purchase"), ("Unable to Purchase", "An unexpected error has occurred"))
    ERR_HINT = ("error occurred", "when purchasing", "status of your purchase", "Unable to Purchase", "unexpected error")       # thấy một mẩu này trong chữ cả màn thì mới đáng nhìn kỹ
    NOT_LOGGED = "Currently Not Logged In"
    RC_AD = "Show Ad Rewards"
    RC_BUTTONS = "OK|0K|Cancel|Yes|No|Retry|Try Again|Continue|Tap to Close|Consent|Download|Update"       # nút của hộp thoại: còn dòng nào như vậy = một hộp đang che
    RC_NEVER = "Log in|Login|Sign In|Password|Buy|Purchase|App Store|Always Require|Forgot Password?"      # một dòng NGUYÊN chữ này → dừng chạm ngay
    RC_ROUNDS = 5               # Back → vào lại danh sách coin tối đa chừng này vòng
    RC_TAPS = 3                 # mỗi chỗ bấm: tối đa chừng này cú khi cú trước rớt (màn hình vẫn y nguyên) — _rc_go
    RC_MAX = 480.0              # hạn chót (giây) chung cho cả lần gỡ
    RC_MOVE = 30.0              # chờ màn kế hiện sau mỗi cú bấm
    RC_WAIT = 20.0              # mỗi vòng: ở danh sách coin chờ hộp «Purchase Successful» / số coin đổi
    RC_LOOKS = 3                # mỗi lần chờ nhìn ít nhất chừng này lần (máy đọc chữ chậm)
    RC_SAME = 20                # px: đích ở hai lần nhìn lệch không quá chừng này = đứng yên
    RC_BRIGHT = 0.5             # phần điểm sáng ở giữa màn danh sách coin từ chừng này = có hộp đang che (đo thật: có hộp 0,89–0,93, không hộp ≤ 0,02)
    RC_LATE = 8.0               # đã đủ bằng chứng nhờ số coin mà chưa thấy hộp: chờ thêm chừng này giây cho hộp hiện nốt rồi đóng ở bước «Sau khi mua»
    RC_TODO = "Vào lại Shop → eFootball Coins xem số coin TRƯỚC khi chốt trên web."
    RC_KICKED = "game văng ra màn «Currently Not Logged In» — có thể tài khoản vừa đăng nhập ở máy khác; không bấm «Log in»"

    def _rc_tail(self):
        """Đoạn vào danh sách coin ở CUỐI chặng «vào gói» của kịch bản: bấm «Shop» → bấm «You can purchase» → (nếu có hộp «Show Ad Rewards» bấm «Show») → chờ «Terms of Use».
        Trả {shop, enter, ad} hoặc None khi kịch bản không có đúng đoạn đó (thì không gỡ gì cả)."""
        st = list((self.steps or {}).get("nav") or [])
        if len(st) < 3 or not all(isinstance(s, dict) for s in st[-4:]):
            return None
        alts = lambda s: [norm_text(a) for a in stepexec.alternatives(str(s.get("text") or ""))]
        plain = lambda s: s.get("type") == "tap_text" and not any(s.get(k) for k in ("sheet", "near", "scroll", "money", "image", "else_key", "confirm"))
        last = st.pop()
        if last.get("type") != "wait_text" or alts(last) != [norm_text(self.RC_HEADER)]:
            return None
        ad = st[-1].get("type") == "tap_if"
        if ad:
            try:
                cases = stepexec.if_cases(st.pop(), {})
            except stepexec.ConfigError:
                return None
            c = cases[0] if len(cases) == 1 else None
            if c is None or [norm_text(a) for a in c["alts"]] != [norm_text(self.RC_AD)] or [norm_text(a) for a in c["tap_alts"]] != ["show"] or not c["exact"]:
                return None
        if len(st) < 2 or not (plain(st[-1]) and plain(st[-2])) or alts(st[-2]) != ["shop"] or alts(st[-1]) != ["you can purchase"]:
            return None
        return {"shop": str(st[-2]["text"]).strip(), "enter": str(st[-1]["text"]).strip(), "ad": ad}

    def _rc_look(self, img=None, rc=None) -> dict:
        """MỘT lần nhìn → {kind, pos, bal, ab, why}. kind: «stop» (màn không được chạm) · «success» · «error» (hộp lỗi mua) · «ad» · «list» (danh sách coin, không gì che) · «menu» (trang Shop
        có «You can purchase») · «home» (màn chính có «Shop») · «box» (hộp lạ) · "" (không nhận ra / không đọc được). pos = chỗ được bấm ở màn đó (None = không chắc chỗ nào).
        `rc`: bối cảnh (tail / sheet / pv / store) khi chưa có self._rc."""
        import ocr
        out = {"kind": "", "pos": None, "bal": None, "ab": None, "why": "màn hình không nhận ra được"}
        try:
            img = self.nav.e.screenshot() if img is None else img
            lines = self.nav.e.text_lines(img) or []
        except stepexec.Aborted:
            raise
        except Exception as e:
            return dict(out, why="không đọc được màn hình (%s)" % e.__class__.__name__)
        rc = rc or self._rc
        tail = rc["tail"] or {}
        W, H = self._size(img, lines)
        txt = norm_text(" ".join(str(ln.get("text") or "") for ln in lines))
        bare = lambda s: re.sub("['’‘`´]", "", str(s or ""))
        whole = lambda text: [ln for ln in lines if any(ocr.whole_line(stepexec._flat(ln.get("text")), stepexec._flat(a)) for a in stepexec.alternatives(text))]
        at = lambda ls: (int(ls[0]["x"]), int(ls[0]["y"])) if len(ls) == 1 else None
        # (1) màn không được chạm
        if text_has(txt, self.NOT_LOGGED):
            return dict(out, kind="stop", why=self.RC_KICKED)
        sheet = rc["sheet"]
        asks = stepexec.alternatives(MANUAL_GUARD["confirm"]) + (stepexec.alternatives(str(sheet.get("confirm") or "")) if sheet else [])
        # («Unable to Purchase» có trong APPLE_BOX nhưng cũng là tiêu đề hộp lỗi của game → xét ở (3): đủ câu mới là hộp lỗi, thiếu câu thì vẫn không chạm)
        apple = [a for a in stepexec.alternatives(APPLE_BOX) if a not in [p for box in self.ERR_BOXES for p in box]]
        if any(text_has(txt, a) for a in asks) or any(text_has(bare(txt), bare(a)) for a in apple + rc["store"]):
            return dict(out, kind="stop", why="có hộp của Apple / App Store trên màn")
        if (sheet and stepexec.sheet_open(lines, sheet, rc["pv"])) or whole(self.RC_NEVER) or whole(APPLE_ASK):
            return dict(out, kind="stop", why="có bảng mua / hộp mật khẩu / nút đăng nhập trên màn")
        out["bal"] = self._coin_corner(img, lines)
        # (2) chữ thành công của game thắng mọi màn còn lại — không bao giờ bấm gì ở màn này
        if match_rule(txt, self.rules, "purchase_success"):
            return dict(out, kind="success", ab=self._coin_arrow(img, lines), why="có hộp «nạp thành công»", img=img)
        # (3) hộp lỗi mua: chữ có thể xuống dòng giữa câu và xen chữ mờ phía sau → ghép riêng các dòng nằm giữa màn
        mid = norm_text(" ".join(str(ln.get("text") or "") for ln in sorted(lines, key=lambda ln: float(ln["y"])) if abs(float(ln["x"]) - W / 2) <= 0.06 * W))
        has = [[text_has(txt, p) or text_has(mid, p) for p in box] for box in self.ERR_BOXES]
        buttons = whole(self.RC_BUTTONS)
        if any(all(h) for h in has):
            ok = [ln for ln in whole("OK|0K") if abs(float(ln["x"]) - W / 2) <= 0.15 * W]
            under = [float(ln["y"]) for ln in lines if any(text_has(norm_text(ln.get("text")), h) for h in self.ERR_HINT)]
            good = len(buttons) == 1 and len(ok) == 1 and under and float(ok[0]["y"]) > max(under)
            return dict(out, kind="error", pos=at(ok) if good else None, why="hộp lỗi mua của game còn trên màn")
        if any(any(h) for h in has):
            return dict(out, why="hộp lỗi mua đọc không đủ chữ")
        if text_has(txt, self.RC_AD):
            return dict(out, kind="ad", pos=at(whole("Show")), why="có hộp «Show Ad Rewards»")
        if buttons:
            return dict(out, kind="box", why="có hộp lạ trên màn")
        if stepexec.sheet_panel(img):
            return dict(out, why="có tấm sáng lớn trên màn (bảng mua?)")
        # (4) các màn của game được đi qua
        if text_has(txt, self.RC_HEADER):
            if hasattr(img, "shape"):
                part = img[int(0.44 * H):int(0.56 * H), int(0.35 * W):int(0.65 * W)]
                if part.size and float((cv2.cvtColor(part, cv2.COLOR_BGR2GRAY) > 190).mean()) >= self.RC_BRIGHT:
                    return dict(out, kind="box", why="có hộp che danh sách coin mà không đọc được chữ")
            back = [ln for ln in whole("Back") if float(ln["x"]) <= 0.3 * W and float(ln["y"]) >= 0.85 * H]
            return dict(out, kind="list", pos=at(back), why="đang ở danh sách coin")
        enter = [ln for ln in lines if tail and text_has(norm_text(ln.get("text")), tail["enter"])]
        if enter:
            # (chỗ bấm = tâm đúng phần chữ khớp, như bước của kịch bản đã chạy thật; phải nằm trong dòng duy nhất có chữ đó)
            pos = self.nav.e.find_text(tail["enter"], img) if len(enter) == 1 else None
            inside = pos and all(abs(pos[k] - float(enter[0][a])) <= float(enter[0].get(b) or 0) / 2 + 5 for k, a, b in ((0, "x", "w"), (1, "y", "h")))
            return dict(out, kind="menu", pos=(int(pos[0]), int(pos[1])) if inside else None, why="đang ở trang Shop")
        shop = whole(tail["shop"]) if tail else []
        return dict(out, kind="home", pos=at(shop), why="đang ở màn chính") if shop else out

    def _rc_same(self, a, b) -> bool:
        return bool(a and b and a["kind"] == b["kind"] and a["pos"] and b["pos"] and all(abs(p - q) <= self.RC_SAME for p, q in zip(a["pos"], b["pos"])))

    def _rc_until(self, want, end, wait=None) -> dict:
        """Chỉ NHÌN tới khi một màn trong `want` đứng yên ở HAI lần nhìn liền nhau → trả lần nhìn đó. Gặp «stop» / «success» → trả ngay; hộp lạ hai lần liền → «stop»; hết giờ → «late»."""
        stop_at, prev, n = time.time() + (self.RC_MOVE if wait is None else wait), None, 0
        while True:
            cur, n = self._rc_look(), n + 1
            if cur["kind"] in ("stop", "success") or (cur["kind"] in want and self._rc_same(prev, cur)):
                return cur
            if cur["kind"] == "box" and prev and prev["kind"] == "box":
                return dict(cur, kind="stop")
            if time.time() >= end or (time.time() >= stop_at and n >= self.RC_LOOKS):
                return dict(cur, kind="late", seen=cur["kind"], still=self._rc_same(prev, cur))
            prev = cur
            stepexec._sleep(1.0, self.abort)

    def _rc_go(self, look, what, want, end) -> dict:
        """Bấm nút của màn vừa nhận (`look`) rồi chờ một màn trong `want`. Cú bấm có thể rớt (Bluetooth / game bận): chờ hết RC_MOVE mà hai lần nhìn cuối liền nhau vẫn là ĐÚNG màn đó, đúng nút đó →
        bấm lại nút đó, tối đa RC_TAPS cú, trong hạn chung `end` (chỉ khi board đã báo «OK» cho cú trước). Mỗi cú đều qua _rc_tap (nhận lại màn lúc con trỏ tới nơi), nên không có đường nào thành cú bấm khác. Màn khác đi dù chỉ một
        chút, màn cấm chạm, hộp lạ → không bấm lại."""
        for n in range(1, self.RC_TAPS + 1):
            bad = self._rc_tap(look, what + (" lần %d" % n if n > 1 else ""), end)
            if bad:
                return bad
            cur = self._rc_until(want, end)
            back = dict(cur, kind=cur.get("seen"))
            if cur["kind"] != "late" or not cur["still"] or not self._rc_same(look, back) or time.time() >= end:
                return cur
            if self._rc_unsure:                          # không rõ cú vừa rồi đã chạy chưa: sau mốc tiền thì không bấm lại, để đối soát
                return dict(cur, why="không rõ máy đã nhận cú bấm %s chưa, màn hình không đổi — không bấm lại" % what)
            if n < self.RC_TAPS:
                self._say("Gỡ lỗi mua: bấm %s mà màn hình vẫn y nguyên → bấm lại" % what, "warn")
                look = back
        return dict(cur, why="đã bấm %s %d lần mà màn hình không đổi" % (what, self.RC_TAPS))

    _rc_unsure = False      # cú bấm gần nhất của _rc_tap: không rõ máy đã nhận chưa

    def _rc_tap(self, look, what, end):
        """Bấm ĐÚNG MỘT cú vào chỗ của màn vừa nhận (`look`). Lúc con trỏ tới nơi, nhận lại màn trên ảnh mới: khác đi → không bấm. Trả None = lệnh bấm đã ra máy (hoặc không rõ — cũng coi
        như đã bấm: không bấm bù ở đây, _rc_go cũng chỉ nhìn chứ không bấm lại — _rc_unsure); lần nhìn khác = chắc chắn chưa bấm và không bấm nữa."""
        for _ in range(2):                               # (lần hai chỉ khi CHẮC CHẮN lần đầu chưa có cú bấm nào ra máy)
            if self.abort and self.abort():
                raise stepexec.Aborted()
            if time.time() >= end:
                return dict(look, kind="late", why="hết giờ gỡ, chưa bấm %s" % what)
            here = look
            ok, why, acted = stepexec._tap(self.nav, here["pos"][0], here["pos"][1], verify=lambda im: self._rc_same(here, self._rc_look(im)), abort=self.abort)
            stepexec.park(self.nav)                      # con trỏ không che chữ ở lần nhìn sau
            if ok or acted:
                self._rc["touched"], self._rc_unsure = True, not ok
                self._say("Gỡ lỗi mua: đã bấm %s%s" % (what, "" if ok else " (không rõ máy đã nhận chưa)"))
                return None
            look = self._rc_until((here["kind"],), end, 8.0)
            if look["kind"] != here["kind"]:
                return look
        return dict(look, kind="late", why="không đưa được con trỏ tới %s" % what)

    def _rc_verdict(self, a, b):
        """Hai lần nhìn LIỀN NHAU ở danh sách coin / hộp thành công nói gì về lần mua này: "ok" · "bad" (số lệch) · None (chưa đủ để nói)."""
        rc = self._rc
        old, new = rc["old"], rc["old"] + rc["coins"]
        pairs = [x["ab"] for x in (a, b) if x["ab"]]
        if len(pairs) == 2 and pairs[0] == pairs[1]:     # (i) hộp «A → B»
            rc["ab"] = pairs[0]
            return "ok" if pairs[0] == (old, new) and all(x["bal"] in (None, old, new) for x in (a, b)) else "bad"
        if a["bal"] is None or a["bal"] != b["bal"]:
            return None
        rc["now"] = a["bal"]
        if a["bal"] not in (old, new):
            return "bad"
        # (ii) số coin ở góc — chỉ tính sau khi đã vào lại danh sách; dòng «A → B» đọc được ở một trong hai lần nhìn mà nói khác thì không tính
        return "ok" if a["bal"] == new and rc["entered"] and all(p == (old, new) for p in pairs) else None

    def _rc_proof(self, first, end) -> dict:
        """Đứng ở danh sách coin (hoặc đang có hộp thành công): chỉ NHÌN tới khi đủ bằng chứng. kind: «ok» · «bad» · «error» (hộp lỗi hiện lại) · «ad» · «list» (hết giờ, chưa đổi) · «stop» · «late»."""
        stop_at, prev, cur, n = time.time() + self.RC_WAIT, None, first, 0
        while True:
            cur, n = cur or self._rc_look(), n + 1
            if cur["kind"] == "stop":
                return cur
            v = self._rc_verdict(prev, cur) if prev and all(x["kind"] in ("list", "success") for x in (prev, cur)) else None
            if v:
                return dict(cur, kind=v, box=cur["kind"] == "success", why="đủ bằng chứng" if v == "ok" else "số coin không khớp gói này")
            if cur["kind"] == "box" and prev and prev["kind"] == "box":
                return dict(cur, kind="stop")
            if cur["kind"] in ("error", "ad") and self._rc_same(prev, cur):
                return cur
            if time.time() >= end or (time.time() >= stop_at and n >= self.RC_LOOKS):
                if cur["kind"] == "list" and self._rc_same(prev, cur) and time.time() < end:
                    return cur
                return dict(cur, kind="late", seen=cur["kind"], why="hộp «nạp thành công» không đọc chắc được số coin" if cur["kind"] == "success" else cur["why"])
            prev, cur = cur, None
            stepexec._sleep(1.0, self.abort)

    def _rc_close(self, cur, end) -> dict:
        """Bấm OK của hộp lỗi mua (`cur`) → màn sau đó: list / menu / home / success, hoặc stop / late."""
        cur = self._rc_go(cur, "OK của hộp lỗi mua", ("list", "menu", "home"), end)
        return dict(cur, why="đã bấm OK mà hộp lỗi mua không đóng") if cur["kind"] == "late" and cur.get("seen") == "error" else cur

    def _rc_run(self) -> dict:
        """Cả lần gỡ. Trả {kind: «clean» (chữ thành công hiện trước khi chạm gì — xét như thường) · «ok» · khác = chưa đủ bằng chứng, why, step}."""
        rc, end = self._rc, time.time() + self.RC_MAX
        self._status("Game báo lỗi mua — đang vào lại cửa hàng kiểm tra coin")
        self._say("Apple ĐÃ báo mua xong nhưng game hiện hộp lỗi mua → bấm OK rồi vào lại cửa hàng cho game cộng coin (tối đa %d vòng, KHÔNG mua lại). Coin trước khi mua %s, gói %s"
                  % (self.RC_ROUNDS, self._coin_fmt(rc["old"]), self._coin_fmt(rc["coins"])), "warn")
        cur = self._rc_until(("error",), end)
        if cur["kind"] == "error":
            cur = self._rc_close(cur, end)
        if cur["kind"] == "success" and not rc["touched"]:
            return dict(cur, kind="clean")
        if cur["kind"] in ("stop", "late"):
            return dict(cur, step="bước bấm OK của hộp lỗi")
        for n in range(1, self.RC_ROUNDS + 1):
            where = "vòng %d/%d" % (n, self.RC_ROUNDS)
            # Back → (Shop) → You can purchase → danh sách coin; chỗ đang đứng đi tới đâu rồi thì làm tiếp từ đó
            for kind, what, want in (("list", "Back", ("menu", "home", "error")), ("home", "«Shop»", ("menu", "list", "error")), ("menu", "«You can purchase»", ("list", "ad", "error"))):
                if cur["kind"] != kind:
                    continue
                cur = self._rc_go(cur, "%s (%s)" % (what, where), want, end)
                if cur["kind"] in ("stop", "late"):
                    return dict(cur, step="%s, sau khi bấm %s" % (where, what))
                rc["entered"] = rc["entered"] or kind == "menu"       # (đã bấm «You can purchase» và màn đã đổi — kể cả khi hộp thành công hiện ra ngay)
                if cur["kind"] in ("list", "ad"):
                    break
            got = self._rc_proof(cur, end)
            if got["kind"] == "ad" and rc["tail"]["ad"]:
                cur = self._rc_go(got, "«Show» (%s)" % where, ("list", "error"), end)
                if cur["kind"] in ("stop", "late"):
                    return dict(cur, step="%s, sau khi bấm «Show»" % where)
                got = self._rc_proof(cur, end)
            if got["kind"] == "error":
                self._say("Gỡ lỗi mua, %s: hộp lỗi mua hiện lại → bấm OK lần nữa" % where, "warn")
                cur = self._rc_close(got, end)
                if cur["kind"] in ("stop", "late"):
                    return dict(cur, step="%s, bấm OK của hộp lỗi hiện lại" % where)
                continue
            if got["kind"] != "list":                    # ok / bad / stop / late / hộp «Show Ad Rewards» không xử lý được
                return dict(got, step=where)
            self._say("Gỡ lỗi mua, %s: số coin ở góc %s — chưa thấy cộng" % (where, self._coin_fmt(got["bal"])))
            cur = got
        if cur["kind"] == "success":                     # (hộp thành công hiện ngay sau cú OK của vòng cuối)
            return dict(self._rc_proof(cur, end), step="hết %d vòng" % self.RC_ROUNDS)
        return dict(cur, kind="late", why="coin vẫn chưa cộng", step="hết %d vòng" % self.RC_ROUNDS)

    def _rc_why(self, res, pkg, game=False) -> str:
        """Lời đối soát khi đã thấy hộp lỗi mua mà không đủ bằng chứng (đầu câu giữ APPLE_SAID; việc phải làm đứng ngay sau — WHY_MAX chỉ cắt đuôi). `game`: không gỡ mà game có hiện
        chữ «nạp thành công»."""
        rc = self._rc
        shown = game or rc["ab"] or (res or {}).get("seen") == "success" or (res or {}).get("box")
        head = "Apple ĐÃ báo mua thành công («You're all set»); hộp «nạp thành công» của game không khớp chắc với gói này. " if shown else self.STORE_SAID % ""
        what = ("Game hiện hộp lỗi mua; tool không tự vào lại cửa hàng (%s)." % rc["skip"] if not res else "Game hiện hộp lỗi mua; dừng ở %s: %s." % (
            res.get("step") or "?", str(res.get("why") or "")[:125]))
        coin = " Coin trước %s, gói %s" % (self._coin_fmt(rc["old"]), self._coin_fmt(rc["coins"]))
        coin += (", hộp ghi %s → %s" % tuple(self._coin_fmt(v) for v in rc["ab"])) if rc["ab"] else ""
        coin += (", số ở góc giờ %s" % self._coin_fmt(rc["now"])) if rc["now"] is not None else ""
        return head + self.RC_TODO + " " + what + coin + "." + pkg

    def _rc_late_box(self) -> bool:
        """Đã tính «đã mua» nhờ số coin ở góc mà chưa thấy hộp của game: chờ thêm một chút; thấy hộp → True: bước «Sau khi mua» đóng nó như thường. Không thấy → False: KHÔNG chạy bước đóng
        hộp (không có gì để đóng — tìm chữ «OK» trên danh sách gói có thể bấm nhầm ô gói)."""
        end, n = time.time() + self.RC_LATE, 0
        while True:
            cur, n = self._rc_look(), n + 1
            if cur["kind"] == "success":
                if cur["ab"] == self._coin_owed:          # (đúng hộp còn nợ; đọc không ra số thì vẫn coi là còn nợ — gói sau bị xét chặt hơn, không lỏng hơn)
                    self._coin_owed = None
                return True
            if cur["kind"] == "stop" or (time.time() >= end and n >= 2):
                return False
            stepexec._sleep(1.0, self.abort)

    def _rc_return(self) -> bool:
        """Đã tính «đã mua» sau khi gỡ, còn gói phải mua: đưa màn hình về danh sách coin (hộp thành công có thể đã hiện ở trang Shop / màn chính). Cùng cách nhìn + cùng các cú bấm được phép
        như lúc gỡ (không Back); đang ở sẵn danh sách thì chỉ nhìn. False = không về được → đơn dừng ở số gói đã mua, không mua tiếp."""
        end = time.time() + 3 * self.RC_MOVE
        cur = self._rc_until(("list", "menu", "home"), end)
        for kind, what, want in (("home", "«Shop»", ("menu", "list")), ("menu", "«You can purchase»", ("list", "ad")), ("ad", "«Show»", ("list",))):
            if cur["kind"] == kind and (kind != "ad" or self._rc["tail"]["ad"]):
                cur = self._rc_go(cur, "%s (về danh sách gói)" % what, want, end)
        return cur["kind"] == "list"

    def _coin_instead(self) -> bool:
        """Game báo «nạp thành công» mà KHÔNG thấy hộp Apple nào của lần mua này: số coin có chứng minh được là của chính nó không (chủ dự án chốt 2026-12-29). Bên gọi đã xét: qua mốc
        tiền, hộp mật khẩu của lần này đã hiện, «Sign In» đã chạy, ngay trước đó màn hình đọc được và chưa có hộp nào. Ở đây đòi ĐỦ: số coin cũ đọc chắc ở góc ngay TRƯỚC lần mua này (hai
        lần nhìn như nhau — không dùng số suy ra), rõ cỡ gói, không gói trước nào trong đơn còn thiếu coin / còn hộp chưa hiện, và hộp của game ghi A → B = số cũ → số cũ + gói ở HAI lần nhìn
        liền nhau, không có chữ nào của Apple trên màn, số ở góc là số MỚI hoặc không đọc được. Góc còn ghi số CŨ = coin chưa thấy vào tài khoản: nhìn tiếp (góc có thể cập nhật chậm) và
        từ đó phải THẤY số mới, đọc hụt không đủ nữa. Đọc hụt thì nhìn lại có hạn (chỉ NHÌN); một lần đọc ra số KHÁC là thôi ngay.
        Không chứng minh được → False: đối soát như trước giờ."""
        rc, old, pack = self._rc, self._coin_seen, self._coin_pack
        if not rc or self._store_ok or old is None or pack is None or self._coin_debt() or self._coin_owed is not None:
            return False
        self._game_said = True                           # đứt từ đây tới lúc kết luận → lời đối soát có câu của game, như khi không chứng minh được
        self._prove()
        want, img = (old, old + pack), self._look_img
        end, n, same, lag = time.time() + self.OWN_WAIT, 0, 0, False
        while True:
            cur, n = self._rc_look(img), n + 1
            if cur["kind"] == "stop" or cur["ab"] not in (None, want) or cur["bal"] not in (None,) + want:
                return False
            lag = lag or cur["bal"] == old
            credited = cur["bal"] == want[1] or cur["bal"] is None and not lag
            same = same + 1 if cur["kind"] == "success" and cur["ab"] == want and credited else 0
            if same >= 2:
                break
            if n >= self.OWN_LOOKS and time.time() >= end:
                return False
            stepexec._sleep(1.0, self.abort)
            img = None
        self._look_img, self._no_apple = cur["img"], True
        self._say("KHÔNG thấy hộp Apple của lần mua này — tính theo coin A → B: hộp của game ghi %s → %s hai lần nhìn liền nhau, đúng số trước khi mua + đúng gói %s coin → đã nạp" % (
            self._coin_fmt(want[0]), self._coin_fmt(want[1]), self._coin_fmt(pack)), "warn")
        return True

    OWN_LOOKS = 5               # _coin_own_box / _coin_instead: nhìn ít nhất chừng này lần…
    OWN_WAIT = 12.0             # …và ít nhất chừng này giây trước khi hạ xuống đối soát

    def _coin_own_box(self, store) -> bool:
        """Gói trước của đơn được tính nhờ số coin ở góc, hộp của NÓ chưa hiện (_coin_owed) → chữ «nạp thành công» bây giờ có thể là hộp đó. Chỉ tính là của gói này khi số trên hộp
        (hoặc số ở góc, khi hộp không ghi A → B) đúng là số cũ + coin của gói này. Tiêu đề hộp có thể hiện trước dòng số vài khung hình, dòng số có thể đọc hụt → nhìn lại có hạn (chỉ
        NHÌN, không bấm gì) rồi mới nói không; thấy đúng số ở lần nhìn nào là xong ngay."""
        if self._coin_old() is None or self._coin_pack is None or self._coin_debt():
            return False
        want = (self._coin_old(), self._coin_old() + self._coin_pack)
        end, n = time.time() + self.OWN_WAIT, 0
        while True:
            img, n = self._look_img, n + 1
            try:
                lines = (self.nav.e.text_lines(img) or []) if img is not None else []
            except stepexec.Aborted:
                raise
            except Exception:
                lines = []
            ab = self._coin_arrow(img, lines)
            if ab == want or (ab is None and self._coin_corner(img, lines) == want[1]):
                return True
            if n >= self.OWN_LOOKS and time.time() >= end:
                return False
            stepexec._sleep(1.0, self.abort)
            self._store_look(store)

    def _login(self, vars: dict, stage: str = "login", message: str = "Đang đăng nhập", again: bool = False):
        """Chạy các bước «Đăng nhập» với ĐỦ mọi chốt (điểm chặn trước khi gõ tài khoản, bước chốt «form KONAMI», phiên khách trước còn sót) rồi chờ
        kết quả. Dùng cho lần đăng nhập đầu VÀ lần đăng nhập LẠI để lấy mã OTP mới (_otp_renew, `again`) — cùng một đường, không có bản sao
        nào lỏng hơn. Trả (kết_quả, luật, None) với kết_quả «need_otp» | «login_success», hoặc (None, None, Outcome) khi đơn phải dừng.
        `again`: tài khoản của khách ĐÃ được gõ ở lần đăng nhập đầu → bước chốt hỏng không còn là «chưa gõ gì của khách, dừng máy ngay» mà là
        lỗi bước đăng nhập thường."""
        self._progress(stage, message)
        login = [dict(st) for st in self.steps.get("login") or []]      # (bản sao: before_step có thể đổi bước gửi form của RIÊNG lần đăng nhập này)
        # Điểm chặn: ngay trước bước gõ {{tài khoản}} đầu tiên (không gõ tài khoản thì ngay sau đoạn mở game).
        # Kịch bản KIỂU ĐỔI TÀI KHOẢN bằng «Data Transfer» (eFootball — game không có nút đăng xuất): bước Data Transfer + form KONAMI
        # đưa về đăng nhập tài khoản khách; điểm chặn lùi về ngay trước bước gõ tài khoản. Lúc ĐÓ thấy màn «đăng nhập thành công»
        # vẫn là phiên khách khác → dừng (StaleSession), không gõ.
        gate = credential_gate(login)

        reuse_at = len(open_prefix(login)) if (not again and self._reuse_on()) else None
        self._foreign = self._otp_struct = self._on_konami = self._account_ok = self._pw_full = False
        self._pw_page = self._enter_for = None
        self._lang_sure, self._lang_miss = False, 0
        pw = next((i for i, st in enumerate(login) if i > gate and st.get("type") == "type" and stepexec.uses_var(st.get("text"), "password")), -9)
        who = stepexec.subst(str(login[gate].get("text") or ""), vars) if gate < len(login) and _is_credential(login[gate]) else ""

        def before_step(i, st):
            # Màn tiêu đề (hết «đoạn mở game», chưa bấm gì của đăng nhập): game CHẮC đang ở đúng tài khoản game của đơn → dùng lại phiên
            if reuse_at is not None and i == reuse_at and reuse_at < gate and self._try_reuse():
                raise _Reuse()
            if self._on_konami:                    # (đã qua điểm chặn trên form KONAMI)
                # trước khi gõ MẬT KHẨU: trang phải đang hiện đúng tài khoản vừa gõ — nhìn lúc chưa bấm vào ô mật khẩu (trang chưa cuộn), chưa chắc thì
                # nhìn lại ngay trước khi gõ
                if i in (pw - 1, pw) and not self._account_ok:
                    self._account_ok = self._shows_account(who)
                    if i == pw and not self._account_ok:
                        raise WrongForm("trang mật khẩu không hiện đúng tài khoản vừa gõ của đơn này — chưa gõ mật khẩu")
                sends = st.get("type") == "tap_text" and not any(st.get(k) for k in ("near", "scroll", "sheet", "money"))     # bước bấm nút gửi form
                if i == gate + 1 and sends and self._foreign:
                    self._teach_button(st)
                if i == pw + 1:
                    self._pw_full = self._password_typed(str(vars.get("password") or ""))
                    if sends and self._pw_page:
                        # Gửi mật khẩu bằng phím ENTER (chủ dự án chốt 2026-12-30; đo thật 2026-12-23: Enter gửi được form mật khẩu, KHÔNG gửi được form
                        # email): nhanh hơn đưa con trỏ tới nút, không phụ thuộc chữ trên nút. Chỉ khi vừa đếm thấy ô đủ ký tự (= ô đang có con trỏ).
                        self._enter_for = dict(st)
                        keep = {k: st[k] for k in ("screen", "screen_check", "optional", "shot") if k in st}
                        st.clear()
                        st.update(keep, type="key", name="enter")
                    elif sends:
                        self._press_send(st)
                elif self._enter_for:
                    self._after_enter(vars)
            # CHỈ được gõ tài khoản của khách khi THẤY màn hình chưa đăng nhập. Thấy «đăng nhập thành công»
            # = phiên của khách TRƯỚC còn sót (đăng xuất hỏng) → làm tiếp là nạp nhầm tài khoản người khác.
            if i != gate:
                return
            stepexec.park(self.nav)
            seen = []
            w, _ = wait_rules(self.nav, self.rules, ["login_success", "logged_out"], min(12.0, self.login_wait), self.abort, seen=seen)
            if w == "login_success":
                raise StaleSession()
            if w != "logged_out":
                raise NotAtLogin()
            self._blank_form(seen, login, vars)
            self._page_language(seen[0] if seen else "", seen[2] if len(seen) > 2 else ())
            # Từ ĐÂY tool bắt đầu gõ tài khoản của khách. Nếu bị dừng ngang giữa các bước đăng nhập (Dừng ngay, lỗi…) thì không còn chắc
            # «chưa ai đăng nhập» nữa — game có thể đã vào tài khoản của khách. Đánh dấu ngay bây giờ, không đợi các bước đăng nhập chạy xong.
            self.session = "unknown"
            # đăng nhập BÌNH THƯỜNG: game trên máy sắp đổi tài khoản → ghi nhớ phiên của máy hết hiệu lực NGAY (ghi lại sau khi đăng nhập xong)
            self._fresh_login = True
            if self.device:
                try:
                    import gamesessions
                    gamesessions.forget(self.device)
                except Exception as e:
                    self._say("Không xoá được ghi nhớ phiên của máy (%s) — đơn sau vẫn kiểm User ID trước khi dùng lại" % e.__class__.__name__, "warn")
            self.nav.rules = None                 # «luật luôn bật» tắt từ đây: tool không tự bấm gì trên tài khoản của khách

        stepexec.check_typable(login, vars)        # tài khoản / mật khẩu không gõ được → từ chối ngay, khi phiên còn chắc chắn «chưa đăng nhập»
        stepexec.watch_phase(self.nav, PHASE_LABEL["login"], len(login))
        try:
            # đoạn mở game: «luật luôn bật» được làm — trừ khi màn hình đang ở tài khoản đã đăng nhập; tắt ở before_step, trước khi gõ tài khoản
            with stepexec.rules_on(self.nav, guard=login_guard(self.rules)):
                ok, why, idx, _ = stepexec.run_steps(self.nav, login, vars, self.abort, on_step=before_step)
            if ok and self._enter_for:                   # (bước gửi mật khẩu là bước cuối của kịch bản)
                self._after_enter(vars)
        except StaleSession:
            self.session = "in"
            raise
        except _Reuse:
            self.session, self.reused = "in", True
            return "login_success", None, None
        except WrongForm as e:
            self.session = "unknown"
            self._say("%s: %s" % (PHASE_LABEL["login"], e), "bad")
            return None, None, self._finalize("Lỗi bước đăng nhập: %s" % e, fault=True)
        except NotAtLogin:
            self.session = "unknown"
            return None, None, self._finalize("Không nhận ra màn hình đăng nhập trước khi gõ tài khoản "
                                              "(xem luật «Màn hình CHƯA đăng nhập» của pool)", fault=True)
        self.session = "unknown"      # đã thao tác trên màn đăng nhập: chưa biết vào được hay không
        if not ok:
            self._say("%s: lỗi ở bước %d — %s" % (PHASE_LABEL["login"], idx + 1, why), "bad")
            if idx < gate:            # hỏng TRƯỚC cả lúc gõ tài khoản: có phải vì game đang đăng nhập sẵn người khác?
                try:
                    lines = stepexec._screen_text(self.nav)
                except Exception:
                    lines = None
                try:
                    stale = match_rule(lines, self.rules, "login_success") if lines is not None else None
                except Exception:
                    stale = None
                if stale:
                    self.session = "in"
                    raise StaleSession()
                # BƯỚC CHỐT (bước chờ / kiểm chữ cuối cùng trước điểm chặn — guard_step; eFootball: «E-mail address» trên tấm web konami.net = đúng là
                # form đăng nhập KONAMI, tiếng nào cũng vậy) hỏng trong khi luật «Màn hình CHƯA đăng nhập» khớp: trang hiện ra KHÁC kịch bản. Đơn sau
                # nhiều khả năng hỏng y như vậy → máy dừng NGAY ở đơn đầu (không đợi MAX_FAULTS). Trang chưa tải xong / bị popup che thì luật «chưa
                # đăng nhập» không khớp → vẫn là lỗi thường, tính vào MAX_FAULTS.
                try:
                    at_login = (idx == guard_step(login, gate) and lines is not None
                                and bool(match_rule(lines, self.rules, "logged_out")))
                except Exception:
                    at_login = False
                if at_login and not again:
                    out = self._finalize("Lỗi bước đăng nhập: %s — trang hiện ra khác kịch bản (không phải form đăng nhập mà kịch bản chờ), "
                                         "chưa gõ gì của khách" % why, fault=True)
                    out.setup = True
                    return None, None, out
            else:
                # Hỏng TỪ lúc gõ tài khoản trở đi vì TRANG LỖI của game đã thế chỗ trang đăng nhập (kịch bản thật bấm «Login» hai lần — sau email, sau mật
                # khẩu; trang lỗi hiện sau lần ĐẦU thì bước chờ «Password» hỏng) → đăng nhập lại như khi nó hiện sau lần cuối. Màn hình khớp loại luật
                # khác / không phải trang lỗi → như cũ.
                state, rule = self._login_result(self._login_whens(), min(self.LOGIN_RETRY_LOOK, self.login_wait))
                if state == "login_retry":
                    return self._login_again(vars, stage, rule)
            return None, None, self._finalize("Lỗi bước đăng nhập: " + why, fault=True)
        state, rule = self._login_result(self._login_whens())
        if state == "login_retry":
            return self._login_again(vars, stage, rule)
        if state is None:
            return None, None, self._finalize("Không xác định được kết quả đăng nhập sau %d giây" % self.login_wait + (rule or {}).get("why", ""), fault=True)
        if state == "login_refused":
            return None, None, self._refused(rule)
        if state == "login_fail":
            self.session = "none"       # game từ chối → chắc chắn chưa có ai đăng nhập
            return None, None, self._bad_login(rule, "Đăng nhập thất bại")
        return state, rule, None

    LOGIN_RETRIES = 1           # trang lỗi của game sau khi gửi đăng nhập: đăng nhập lại tối đa chừng này lần mỗi lần chạy của job
    LOGIN_RETRY_GRACE = 8.0     # trang lỗi phải hiện ổn định chừng này giây (và ≥ NEG_LOOKS lần nhìn liền nhau). Ngắn hơn NEG_GRACE (30 s — cho chữ
                                # «thất bại» lúc ĐÃ có thể trừ tiền): ở đây chưa mua gì, nhận nhầm chỉ tốn một lần đăng nhập lại

    FOREIGN_GRACE = 3.0         # hàng ô mã phải thấy ổn định chừng này giây (và ≥ NEG_LOOKS lần nhìn) mới coi là trang nhập mã (_login_result)

    LOGIN_RETRY_LOOK = 3.0     # bước đăng nhập hỏng giữa chừng (sau khi đã gõ tài khoản): nhìn chừng này giây xem có phải vì trang lỗi không

    def _login_whens(self) -> list:
        """Các loại kết quả đăng nhập theo thứ tự ưu tiên. «login_refused» (game từ chối vì lý do khách không tự sửa được — chữ riêng, cụ thể) xét TRƯỚC
        «login_fail»; chỉ khi web nạp có tính năng đó."""
        return (["login_refused"] if "login_refused" in self.features else []) + ["login_fail", "need_otp", "login_success"]

    FORM_LOOKS = 3              # số lần nhìn để chắc trang là form của đơn này (bộ đọc hụt thoáng qua / trang đang chuyển) — hết mà chưa chắc thì DỪNG

    def _look_lines(self):
        """(chữ, dòng, ảnh) của màn hình hiện tại, con trỏ đã cất; không đọc được → (None, [], None)."""
        stepexec.park(self.nav)
        try:
            img = self.nav.e.screenshot()
            return norm_text(self.nav.e.read_text(img)), self.nav.e.text_lines(img) or [], img
        except stepexec.Aborted:
            raise
        except Exception:
            return None, [], None

    OTHER_ID_TAPS = 3           # số lần bấm tối đa vào dòng «KONAMI ID khác» (cú bấm có lúc bị iOS bỏ qua)
    OTHER_ID_WAIT = 6.0         # sau mỗi cú bấm: chờ form trống hiện ra chừng này giây rồi mới bấm lại…
    OTHER_ID_LOAD = 15.0        # …cộng thêm chừng này khi form cũ đã đi mà trang mới chưa hiện (đang tải)

    def _other_id_at(self, lines, img, pics):
        """Chỗ của dòng «KONAMI ID khác»: theo cấu trúc (other_id_line), không ra thì theo hình mẫu khai trong kịch bản; không thấy → None."""
        ln = other_id_line(lines)
        if ln is not None:
            return int(float(ln["x"])), int(float(ln["y"]))
        find = getattr(self.nav.e, "find_image", None)
        if img is None or find is None or account_field(lines)[0] is None:
            return None
        return next((at for at in (find(p[0], img, p[1], p[2])[0] for p in pics) if at), None)

    def _leave_account(self, look, pics) -> bool:
        """Form KONAMI còn nhớ tài khoản khách TRƯỚC → bấm dòng «KONAMI ID khác» (tiếng nào cũng vậy) tới khi form TRỐNG hiện ra: chỉ form_problem rỗng ở hai
        lần nhìn liền nhau mới là xong — «không còn thấy dòng đó» không phải bằng chứng. Không gõ gì. Trả False khi không thấy dòng đó / bấm hết lượt."""
        for n in range(self.OTHER_ID_TAPS):
            why, lines, img = look()
            if not why:
                return True
            at = self._other_id_at(lines, img, pics)
            if at is None:
                return False
            self._say("Trang KONAMI còn nhớ một tài khoản khác → bấm dòng «KONAMI ID khác» ở (%d, %d)%s" % (at + ((" — lần %d" % (n + 1)) if n else "",)))

            def still(im, at=at):
                p = self._other_id_at(self.nav.e.text_lines(im) or [], im, pics)
                return bool(p) and abs(p[0] - at[0]) <= 45 and abs(p[1] - at[1]) <= 25
            ok, miss, acted = stepexec._tap(self.nav, at[0], at[1], verify=still, abort=self.abort)
            if not ok:
                self._say("Dòng «KONAMI ID khác»: %s" % miss, "warn")
                if not acted:
                    continue
            t0, clean = time.time(), 0
            while True:
                stepexec._sleep(1.0, self.abort)
                why, lines, img = look()
                clean = 0 if why else clean + 1
                if clean >= 2:
                    return True
                wait = self.OTHER_ID_WAIT + (self.OTHER_ID_LOAD if why.startswith(NOT_FORM) else 0)
                if not clean and time.time() - t0 >= wait:
                    break
        return False

    def _focus_again(self, login: list, vars: dict) -> None:
        """Form vừa đổi sang form trống thì ô nhập mất con trỏ → chạy lại bước đặt con trỏ của kịch bản: từ bước BẤM gần nhất trước điểm chặn (eFootball: bấm
        vào «E-mail address»). Không làm được → WrongForm (gõ lúc này là gõ vào chỗ không biết)."""
        gate = credential_gate(login)
        k = next((i for i in range(gate - 1, -1, -1) if login[i].get("type") not in ("wait", "wait_text", "assert_text")), None)
        if k is None or login[k].get("type") not in ("tap_text", "tap", "tap_image"):
            return
        for st in login[k:gate]:
            ok, why, _ = stepexec.exec_step(self.nav, st, vars, self.abort)
            if not ok and not st.get("optional"):
                raise WrongForm("đã sang form «KONAMI ID khác» nhưng không đặt được con trỏ vào ô tài khoản (%s) — chưa gõ gì của khách" % why)

    def _blank_form(self, seen: list, login: list, vars: dict) -> None:
        """Ngay trước khi gõ tài khoản, trên trang KONAMI: phải là form TRỐNG (form_problem) — không thì WrongForm. Trang không phải KONAMI (game khác) → không
        xét — TRỪ khi kịch bản tự khai là trang KONAMI (một bước chờ / kiểm chữ trước điểm chặn có `with` chứa konami.net): lúc đó không đọc ra trang KONAMI
        nghĩa là không biết đang ở đâu → nhìn lại, vẫn không ra thì WrongForm, không lặng lẽ bỏ qua hai chốt. `seen`: [chữ, ảnh] của lần nhìn ở điểm chặn (nhìn lại chỉ khi lần đó chưa đạt).
        Form còn nhớ tài khoản khác (bước «nếu thấy» của kịch bản chỉ biết dòng tiếng Anh + hình tiếng Nhật — đơn thật 2026-12-29: trang tiếng Indonesia) → MỘT
        lần tự sang form trống (_leave_account), đặt lại con trỏ, rồi xét lại từ đầu bằng đúng điều kiện này; `seen` được cập nhật theo trang mới."""
        txt, img = (list(seen) + ["", None])[:2]
        flat = str(txt or "").replace(" ", "")
        declared = any(st.get("type") in ("wait_text", "assert_text") and konami_web(norm_text(st.get("with"))) for st in login[:credential_gate(login)])
        if not (declared or konami_web(txt) or ("konami" in flat and "e-mailaddress" in flat)):
            return
        pics = [stepexec.step_image(st) for st in login if st.get("type") == "tap_if" and st.get("image")]
        try:
            lines = self.nav.e.text_lines(img) or []
        except stepexec.Aborted:
            raise
        except Exception:
            lines = []
        judge = lambda txt, lines, img: form_problem(txt, lines, img, getattr(self.nav.e, "find_image", None), pics)

        def look():
            txt, lines, img = self._look_lines()
            return judge(txt, lines, img), lines, img
        for again in (False, True):
            for n in range(self.FORM_LOOKS):
                if n or again:
                    stepexec._sleep(1.0, self.abort)
                    txt, lines, img = self._look_lines()
                why = judge(txt, lines, img)
                if not why:
                    self._on_konami = True
                    seen[:] = [txt, img, lines]
                    return
            if again or why.startswith(NOT_FORM) or not self._leave_account(look, pics):
                break
            self._focus_again(login, vars)
        raise WrongForm(why + " — chưa gõ gì của khách")

    def _shows_account(self, who: str) -> bool:
        """Trang mật khẩu đang hiện đúng tài khoản `who` vừa gõ (same_account)? Nhìn tối đa FORM_LOOKS lần."""
        for n in range(self.FORM_LOOKS):
            if n:
                stepexec._sleep(1.0, self.abort)
            txt, lines, _ = self._look_lines()
            self._note_language(txt, lines)
            if same_account(account_field(lines)[1], who):
                return True
        return False

    def _password_typed(self, password: str) -> bool:
        """Vừa gõ xong mật khẩu, CHƯA gửi: đếm ký tự trong ô. Đủ số ký tự (±1: ký tự cuối iOS còn hiện rõ, có khi hai nét) → True + nhớ trang làm mốc (_pw_page
        — được gửi bằng Enter); không đếm được / lệch → False (gửi bằng cách bấm nút như cũ). Trang không phải tiếng Anh: ô trống → WrongForm (gõ không
        vào ô — không gửi đi để rồi đổ cho khách); trang tiếng Anh thì lời báo của trang đọc được, giữ như cũ."""
        txt, lines, img = self._look_lines()
        self._note_language(txt, lines)
        n = typed_marks(img, lines)
        if n == 0 and self._foreign:
            raise WrongForm("gõ xong mà ô mật khẩu vẫn trống — chưa gửi đi")
        ok = bool(n) and abs(n - len(password)) <= 1
        self._pw_page = (img, lines, n) if ok else None
        if not ok and self._foreign:
            self._say("Không chắc ô mật khẩu có đủ ký tự (%s) — KONAMI báo lỗi thì sẽ không coi là khách sai mật khẩu" % (
                "không đếm được" if n is None else "thấy %d, gõ %d" % (n, len(password))), "warn")
        return ok

    ENTER_STILL = 15.0          # nhấn Enter xong mà trang Y NGUYÊN suốt chừng này giây (≥ ENTER_LOOKS lần nhìn) mới coi là phím không gửi được form
    ENTER_LOOKS = 4

    def _send_spot(self, st: dict, img, lines: list):
        """Chỗ của NÚT GỬI trên form KONAMI → ((x, y), cách nhận) | None: hình mẫu của bước `st`, hoặc CẢ DÒNG đúng bằng chữ của bước, hoặc khối đỏ (send_button) —
        luôn phải nằm dưới nhãn ô nhập cuối cùng. So trọn dòng vì chữ «Login» có cả trong dòng liên kết «Log In with Another KONAMI ID» và trong email của khách:
        nút khuất mà tìm kiểu «có chứa» là bấm nhầm sang đổi tài khoản."""
        label = next((ln for ln in lines if _PASS_LINE.match(norm_text(ln.get("text")))), None) or account_field(lines)[0]
        if img is None or label is None:
            return None
        y = float(label["y"])
        if st.get("image"):
            pic, need, near = stepexec.step_image(st)
            at = self.nav.e.find_image(pic, img, need, near)[0]
            if at and at[1] > y:
                return (int(at[0]), int(at[1])), "image"
        at = stepexec._button_at([ln for ln in lines if float(ln["y"]) > y and "konami" not in _flat_line(ln)], stepexec.alternatives(str(st.get("text") or "")))
        if at:
            return at, "text"
        at = send_button(img, y)
        return (at[:2], "block") if at else None

    @staticmethod
    def _cut_button(img, at) -> dict:
        """Các trường hình mẫu của một bước, cắt từ chính nút đang hiện ở `at` ({} nếu cắt không được: sát mép, mảng một màu…)."""
        cut = dict(x=int(at[0]) - 152, y=int(at[1]) - 22, w=304, h=44)
        if cut["x"] < 0 or cut["y"] < 0:
            return {}
        ok, buf = cv2.imencode(".png", img[cut["y"]:cut["y"] + cut["h"], cut["x"]:cut["x"] + cut["w"]])
        new = dict(cut, image=base64.b64encode(buf.tobytes()).decode(), min=0.8)
        try:
            stepexec.step_image(new)
        except stepexec.ConfigError:
            return {}
        return new

    def _teach_button(self, st: dict) -> None:
        """Form email, trang KONAMI không phải tiếng Anh: bước bấm nút gửi `st` không có chữ / hình mẫu nào của nó trên màn (nút ghi tiếng khác) → nhận nút theo khối
        đỏ, đưa CHÍNH hình nút đang hiện vào bước làm hình mẫu: bước vẫn tự tìm, chờ đứng yên, kiểm trước khi bấm như thường. Không nhận được → để nguyên."""
        try:
            img = self.nav.e.screenshot()
            spot = self._send_spot(st, img, self.nav.e.text_lines(img) or [])
            new = self._cut_button(img, spot[0]) if spot and spot[1] == "block" else {}
        except stepexec.Aborted:
            raise
        except Exception:
            return
        if new:
            st.update(new)
            self._say("Nút gửi của trang KONAMI ghi tiếng khác — nhận theo khối nút đỏ")

    def _press_send(self, st: dict) -> None:
        """Trang mật khẩu, không đếm chắc được ký tự trong ô (nên không gửi bằng Enter rồi kiểm như _after_enter): đổi bước `st` thành bấm ĐÚNG nút gửi vừa nhận được
        (_send_spot) bằng hình của chính nó — không để bước tìm kiểu «có chứa chữ» rồi bấm nhầm dòng «… KONAMI ID …». Không thấy nút → phím thay (`else_key`) của
        bước, như trước; bước không khai phím → WrongForm."""
        spot = img = None
        for n in range(self.FORM_LOOKS):
            if n:
                stepexec._sleep(1.0, self.abort)
            _, lines, img = self._look_lines()
            spot = self._send_spot(st, img, lines)
            if spot:
                break
        new = self._cut_button(img, spot[0]) if spot else {}
        key = str(st.get("else_key") or "").strip().lower()
        if not new and not key:
            raise WrongForm("không thấy nút gửi trên trang mật khẩu — chưa gửi đi")
        keep = {k: st[k] for k in ("screen", "screen_check", "optional", "shot", "timeout") if k in st}
        st.clear()
        st.update(keep, **(dict(new, type="tap_image") if new else {"type": "key", "name": key}))
        if not new:
            self._say("Không thấy nút gửi trên trang mật khẩu → nhấn phím %s" % key)

    def _after_enter(self, vars: dict) -> None:
        """Vừa nhấn Enter MỘT lần để gửi mật khẩu: trang đổi bất kỳ kiểu gì (đã sang trang khác, hộp báo lỗi, đang tải, hộp của iOS…) → coi là ĐÃ GỬI, đi tiếp —
        không bao giờ gửi lần nữa. Chỉ khi trang y nguyên form mật khẩu còn đủ ký tự suốt ENTER_STILL giây (same_pass_form) → coi như phím không ăn: bấm nút gửi
        (_send_spot), đúng một lần, và lúc con trỏ tới nơi trang vẫn phải y nguyên. Không nhìn được đủ lần → không chắc → không gửi lại."""
        st, self._enter_for = self._enter_for, None
        base, lines, marks = self._pw_page
        moved = []

        def same(im, bottom=None):
            ok = same_pass_form(im, base, lines, marks, bottom)
            if not ok:
                moved.append(1)
            return ok
        stepexec.park(self.nav)
        end, looks = time.time() + self.ENTER_STILL, 0
        while True:
            try:
                img = self.nav.e.screenshot()
            except stepexec.Aborted:
                raise
            except Exception:
                img = None                               # chụp hỏng tạm thời: không nói gì về trang
            if img is not None:
                if not same(img):
                    return
                looks += 1
            if time.time() >= end:
                break
            stepexec._sleep(0.5, self.abort)
        if looks < self.ENTER_LOOKS:
            return
        still = "trang không đổi trong %d giây sau khi nhấn Enter" % self.ENTER_STILL      # (chỉ nói điều đã thấy: có thể đã gửi mà trang chưa kịp đổi)
        self._say(still[0].upper() + still[1:] + " → bấm nút gửi", "warn")
        spot = self._send_spot(st, base, lines)          # (trang y nguyên ảnh mốc → chỗ nút lấy từ chính ảnh mốc, khỏi đọc lại)
        if not spot:
            if not same(self.nav.e.screenshot()):
                return
            raise WrongForm(still + ", và không thấy nút gửi để bấm")
        at = spot[0]
        ok, why, acted = stepexec._tap(self.nav, at[0], at[1], verify=lambda im: same(im, at[1] - 60), abort=self.abort)
        if not ok and not acted and not moved:
            raise WrongForm("%s, bấm nút gửi cũng không được (%s)" % (still, why))

    def _close_cookies(self, txt) -> bool:
        """Bảng «Our use of Cookies» của KONAMI (đo thật 2026-12-23) đè lên nửa dưới trang — che hàng ô mã. Đóng bằng «Reject All Cookies»: nút đóng bảng mà
        KHÔNG đồng ý thêm gì thay khách (cookie cần cho đăng nhập vẫn chạy). Trả True nếu đã bấm."""
        if not (konami_web(txt) and text_has(txt, "Our use of Cookies") and text_has(txt, "Reject All Cookies")):
            return False
        ok, why, _ = stepexec.exec_step(self.nav, {"type": "tap_text", "text": "Reject All Cookies", "timeout": 2}, {}, self.abort)
        self._say("Đóng bảng «Our use of Cookies» của trang KONAMI (Reject All Cookies)" + ("" if ok else ": " + why), "" if ok else "warn")
        stepexec.park(self.nav)
        return True

    def _set_foreign(self) -> None:
        self._foreign = True
        self._say("Trang KONAMI không phải tiếng Anh — chạy theo cấu trúc")

    def _note_language(self, txt, lines: list) -> None:
        """Xét lại ngôn ngữ trên TRANG MẬT KHẨU (dùng chính các lần nhìn sẵn có trước khi gửi): dòng «Log In with Another KONAMI ID» luôn hiện ở đó nếu là tiếng Anh →
        thấy = chắc chắn tiếng Anh; NEG_LOOKS lần nhìn đều không thấy = không phải, dù form trống trước đó có vẻ là tiếng Anh (english_or chỉ là bằng chứng yếu)."""
        if self._lang_sure or not any(_PASS_LINE.match(norm_text(ln.get("text"))) for ln in lines or []):
            return
        form = konami_form(txt)
        if form == "en":
            self._lang_sure, self._foreign = True, False
        elif form == "other" and not self._foreign:
            self._lang_miss += 1
            if self._lang_miss >= self.NEG_LOOKS:
                self._set_foreign()

    def _page_language(self, txt: str, lines=()) -> None:
        """Ngay trước khi gõ tài khoản: trang đăng nhập KONAMI có phải tiếng Anh không (konami_form). Chỉ kết luận «không phải» sau HAI lần nhìn liền nhau
        cùng thấy form mà không thấy bằng chứng tiếng Anh (một lần đọc hụt không được bật các suy đoán theo cấu trúc); trang tiếng Anh: không thêm lần
        nhìn nào. Kết luận nào ở đây cũng chỉ là TẠM: trang mật khẩu xét lại bằng bằng chứng chắc (_note_language); luật bằng chữ thì luôn chạy trước."""
        for n in range(self.NEG_LOOKS):
            if n:
                stepexec.settle(self.nav, self.abort, cap=2.0)
                txt, lines, _ = self._look_lines()
            if konami_form(txt) != "other" or english_or(lines):
                return
        self._set_foreign()

    def _web_look(self):
        """Một lần nhìn khi trang KONAMI không phải tiếng Anh → (chữ | None, ảnh | None, loại): «form» (còn ô mật khẩu), «otp» (thấy hàng ô mã), «404», «»
        (trang KONAMI khác), None (không phải trang web KONAMI / không đọc được)."""
        try:
            img = self.nav.e.screenshot()
            txt = norm_text(self.nav.e.read_text(img))
        except stepexec.Aborted:
            raise
        except Exception:
            return None, None, None
        page = _no_account(txt)
        if not konami_web(page):
            return txt, img, None
        if otp_boxes(img):                               # (xét trước mã lỗi / form: một số rác trong chữ Nhật không được che trang mã)
            return txt, img, "" if any(match_rule(txt, self.rules, w) for w in self.OTP_OTHER) else "otp"
        if konami_form(txt) == "en":                     # hoá ra trang tiếng Anh (hai lần nhìn trước đều đọc hụt bằng chứng) → thôi suy đoán
            self._foreign = False
        try:
            # ô mật khẩu = một DÒNG chỉ có nhãn «Password» (+ biểu tượng con mắt đọc thành ký tự lẻ) — không phải hộp iOS «…save this password…?»
            form = any(_PASS_LINE.match(norm_text(ln.get("text"))) for ln in self.nav.e.text_lines(img) or [])
        except stepexec.Aborted:
            raise
        except Exception:
            form = False
        if form or konami_form(txt):
            return txt, img, "form" if form else ""
        code = _HTTP_ERR.search(page)
        return txt, img, "404" if code and code.group(1) == "404" else ""

    def _login_result(self, whens: list, wait: float | None = None):
        """Chờ kết quả đăng nhập — như wait_rules(`whens`) tối đa `wait` (không nêu: login_wait) giây — đồng thời nhận ra TRANG LỖI của game (luật «login_retry»): chỉ
        khi không loại nào trong `whens` khớp, và trang hiện ổn định (NEG_LOOKS lần nhìn liền nhau + LOGIN_RETRY_GRACE giây) → trả «login_retry»
        ngay, không đợi hết giờ. Hết giờ đúng lúc đang thấy trang lỗi mà chưa đủ lâu → nhìn tiếp cho đủ (thường ≤ LOGIN_RETRY_GRACE; trần 2 × LOGIN_RETRY_GRACE khi trang lúc hiện lúc không).
        Trang KONAMI không phải tiếng Anh (`_foreign`): thêm kết luận theo CẤU TRÚC, chỉ khi không luật nào khớp —
          • thấy hàng 6 ô mã, ổn định FOREIGN_GRACE giây → «need_otp». Trang KONAMI lạ đứng yên mà không thấy ô nào: kéo trang MỘT lần tìm (ô có thể nằm dưới
            màn hình); vẫn không có → KHÔNG coi là trang mã (trang lỗi / thông báo — xin mã của khách là vô ích);
          • trang lỗi «404» → «login_retry» (như trang tiếng Anh);
          • form mật khẩu hiện lại KÈM hộp báo lỗi nền hồng (error_box), ổn định FOREIGN_GRACE giây → «login_fail». Hết giờ mà form còn, không có hộp → kéo về đầu
            trang một lần tìm hộp; vẫn không có → form có thể CHƯA được gửi (cú bấm nút / phím không ăn): lỗi máy, không đổ cho khách ((None, {"why"}))."""
        end = time.time() + (self.login_wait if wait is None else wait)
        looks, since = 0, 0.0
        boxed = boxed_since = other_since = forms = refused = refused_since = cookies = 0
        pulled = topped = wait is not None      # (nhìn ngắn sau một bước hỏng: không kéo trang)
        if self._foreign:
            stepexec.park(self.nav)             # con trỏ vừa bấm nút không được che chữ / hộp báo lỗi
        while True:
            if self.abort and self.abort():
                raise stepexec.Aborted()
            img = kind = None
            if self._foreign:
                txt, img, kind = self._web_look()
                kind = kind if self._foreign else None       # (lần nhìn này cho thấy trang thật ra là tiếng Anh)
            else:
                try:
                    txt = stepexec._screen_text(self.nav)
                except stepexec.Aborted:
                    raise
                except Exception:
                    txt = None                  # chụp / đọc chữ lỗi tạm thời → nhìn lại tới hết giờ
            if txt is not None:
                for w in whens:
                    r = match_rule(txt, self.rules, w)
                    if r:
                        return w, r
                bad = match_rule(txt, self.rules, "login_retry") or (
                    {"when": "login_retry", "value": "404", "note": "mặc định của tool"} if kind == "404" else None)
                forms = forms + 1 if kind == "form" else 0
                if kind == "" and cookies < 2 and not match_rule(txt, self.rules, "otp_expired") and self._close_cookies(txt):
                    cookies += 1
                    stepexec.settle(self.nav, self.abort, cap=2.0)
                    continue
                if kind == "form" and text_has(txt, "Fill out this field"):
                    # bong bóng của trình duyệt (tiếng Anh, vài giây rồi tắt — thấy một lần là đủ): ô mật khẩu TRỐNG, form không được gửi đi (đo thật)
                    return None, {"why": " — ô mật khẩu trống («Fill out this field»): tool chưa gõ được vào ô, không phải khách sai mật khẩu"}
                refused_since = refused_since if refused else time.time()
                refused = refused + 1 if kind == "form" and error_box(img) else 0
                if refused >= self.NEG_LOOKS and time.time() - refused_since >= self.FOREIGN_GRACE:
                    if not self._pw_full:
                        # cùng loại hộp có thể báo lỗi ĐỘ DÀI vì tool gõ hụt — không đọc được câu tiếng Nhật nên không phân biệt được
                        return None, {"why": " — trang KONAMI báo lỗi sau khi gửi mật khẩu, nhưng không chắc tool đã gõ đủ mật khẩu nên không kết luận khách sai"}
                    self._say("Trang KONAMI không phải tiếng Anh: form mật khẩu hiện lại kèm hộp báo lỗi (nền hồng) → sai email / mật khẩu")
                    return "login_fail", {"when": "login_fail", "value": "", "note": "trang đăng nhập không nhận email / mật khẩu này"}
                boxed_since = boxed_since if boxed else time.time()
                boxed = boxed + 1 if kind == "otp" else 0
                if boxed >= self.NEG_LOOKS and time.time() - boxed_since >= self.FOREIGN_GRACE:
                    self._otp_struct = True
                    self._say("Nhận ra trang nhập mã theo cấu trúc: thấy hàng %d ô mã (trang KONAMI không phải tiếng Anh, không đọc được chữ)" % OTP_BOXES)
                    return "need_otp", {"when": "need_otp", "value": "", "note": "nhận theo hàng ô mã"}
                other_since = (other_since or time.time()) if kind == "" and self._foreign else 0
                if other_since and not pulled and time.time() - other_since >= self.LOGIN_RETRY_GRACE:
                    pulled = True
                    stepexec.exec_step(self.nav, {"type": "swipe", "dir": "up"}, {}, self.abort)
                    stepexec.settle(self.nav, self.abort, cap=2.0)
                    continue
                if bad:
                    since = since if looks else time.time()
                    looks += 1
                    if looks >= self.NEG_LOOKS and time.time() - since >= self.LOGIN_RETRY_GRACE:
                        return "login_retry", bad
                else:
                    looks = 0
            if time.time() >= end and forms >= self.NEG_LOOKS and not refused and not topped:
                # hết giờ mà form mật khẩu còn, chưa thấy hộp báo lỗi: hộp nằm TRÊN form — trang đang cuộn thì có thể khuất → kéo về đầu MỘT lần nhìn lại
                topped = True
                stepexec.exec_step(self.nav, {"type": "swipe", "dir": "down"}, {}, self.abort)
                stepexec.settle(self.nav, self.abort, cap=2.0)
                end = time.time() + 2.0
                continue
            if time.time() >= end and (not (looks or boxed or refused) or time.time() >= end + 2 * self.LOGIN_RETRY_GRACE):
                if forms < self.NEG_LOOKS:
                    return None, None
                return None, {"why": " — form mật khẩu vẫn còn mà không có hộp báo lỗi nào: form có thể chưa được gửi đi (không kết luận khách sai mật khẩu)"}
            stepexec._sleep(1.0, self.abort)

    def _login_again(self, vars: dict, stage: str, rule):
        """Trang lỗi của game sau khi gửi đăng nhập (chủ dự án chốt 2026-12-23: «đăng nhập lại 1 lần»): chưa dùng hết LOGIN_RETRIES → đăng nhập lại
        bằng ĐÚNG đường _login (mọi chốt: điểm chặn trước khi gõ tài khoản, phiên còn sót…), báo web bằng chính giai đoạn `stage` web đã nhận; hết rồi →
        thất bại, KHÔNG tính lỗi máy. Đăng nhập lại không tốn lượt chuyển dữ liệu của khách (chỉ lần chuyển THÀNH CÔNG mới tốn). Trả như _login."""
        if self._login_retries >= self.LOGIN_RETRIES:
            return None, None, self._finalize("Trang đăng nhập của game báo lỗi%s — đã đăng nhập lại %d lần vẫn lỗi" % (
                self._note(rule) if rule.get("note") != "mặc định của tool" else "", self.LOGIN_RETRIES))
        self._login_retries += 1
        msg = "Trang đăng nhập của game báo lỗi — đang đăng nhập lại (%d/%d)" % (self._login_retries, self.LOGIN_RETRIES)
        self._say(msg, "warn")
        try:
            return self._login(vars, stage, msg, again=True)
        except StaleSession:
            # (như _otp_renew) tới điểm chặn mà game ĐÃ ở trong một tài khoản — nhiều khả năng của chính đơn này, nhưng không phân biệt được → dừng
            out = self._finalize("Đăng nhập lại (trang đăng nhập của game báo lỗi) thì thấy game ĐÃ đăng nhập sẵn một tài khoản — chưa nạp gì cho "
                                 "đơn này, cần người kiểm tra máy", fault=True)
            out.halt = True
            return None, None, out

    def _bad_login(self, rule, said: str) -> Outcome:
        """Game báo sai email / mật khẩu (luật «login_fail»): web có «chờ khách» → tạm dừng `bad_login` (khách sửa thông tin rồi máy đăng nhập
        lại); không được → như cũ: thất bại (chưa nạp), không phải lỗi máy."""
        out = self._pause("bad_login", said + self._note(rule))
        return out if out is not None else self._finalize(said + self._note(rule))

    def _refused(self, rule) -> Outcome:
        """Game TỪ CHỐI đăng nhập vì lý do khách không tự sửa được (luật «login_refused», vd hết lượt Data Transfer của tháng): thất bại kèm
        `reason: login_refused` — web huỷ đơn + hoàn tiền (job chưa từng tới bước mua). Không phải lỗi máy. Phiên trong game KHÔNG coi là
        «chắc chắn chưa đăng nhập» (bước kết thúc đơn vẫn phải chạy được — như mọi kết quả không rõ)."""
        out = self._finalize("Game từ chối đăng nhập" + self._note(rule))
        if out.result == "failed":
            out.reason = "login_refused"
        return out

    # ---------- OTP ----------
    def _otp(self, vars: dict):
        """Xin OTP → chờ khách → nhập. Trả None nếu qua được, hoặc Outcome nếu thất bại."""
        reason = "first"
        note = None                   # lời nhắn kèm lần xin mã kế tiếp (hiện cho khách ở trang đơn) — vd mã vừa đưa sai số chữ số
        net_since = None
        typed = False                 # đã gõ một mã nào vào trang chưa (ô mã có thể còn số cũ)
        unaccepted = 0                # số MÃ đã gõ (kể cả gõ lại) mà trang không nhận, game cũng không báo «mã sai» — lỗi phía tool / trang
        while True:
            if self.otp_max and self.otp_n >= self.otp_max:     # web nạp đã cho biết đơn hết lượt xin: khỏi chụp ảnh + xin để nhận «otp_limit»
                return self._otp_exhausted(unaccepted)
            self.otp_n += 1                     # gửi lại vì mất phản hồi dùng CÙNG số này → không tốn thêm lượt
            attempt = self.otp_n
            # Ảnh màn hình trang nhập mã → web nạp, TRƯỚC khi báo «chờ OTP»: khách mở trang đơn thấy máy đang dừng đúng ở bước nhập mã của
            # tài khoản mình (lần xin lại vì mã sai: thấy cả lời báo sai của game; lần xin lại vì hết hạn: trang nhập mã MỚI sau khi đăng
            # nhập lại). Gửi MỘT lần, hạn ngắn; không được thì thôi — không dừng / không làm chậm đơn vì một tấm ảnh.
            self._upload("screenshot", tries=1, timeout=15)
            try:
                asked = call_retry(lambda: self.gw.otp_request(self.jid, reason, message=note, attempt=attempt, run=self.run_no), tries=3)
                note = None                         # lời nhắn chỉ đi kèm đúng lần xin này
                view = (asked or {}).get("otp") if isinstance((asked or {}).get("otp"), dict) else {}
                try:
                    self.otp_max = int(view.get("max") or 0)
                except (TypeError, ValueError):
                    self.otp_max = 0
                if "digits" in view:                # lần xin mã có nói số chữ số thì theo đó (cấu hình pool có thể vừa đổi)
                    self.otp_digits = otp_digits(view.get("digits"))
            except GatewayError as e:
                if e.error == "otp_limit":
                    return self._otp_exhausted(unaccepted)
                if e.error == "otp_disabled":
                    return self._finalize("Game đòi OTP nhưng pool chưa bật OTP", fault=True)
                gone_error(e)                   # stale_run → StaleRun; 404 / 409 / đơn của bản tool khác → JobGone
                raise
            self._status("Chờ khách nhập OTP")
            self._say("Game đòi OTP → đã báo shop, chờ khách nhập" + (" (mã trước sai/hết hạn)" if reason != "first" else ""))
            otp = None
            while otp is None:
                if self.abort and self.abort():
                    raise stepexec.Aborted()
                try:
                    r = self.gw.otp_read(self.jid, wait=self.otp_wait, run=self.run_no)
                    net_since = None
                except GatewayError as e:
                    gone_error(e)               # stale_run → StaleRun; 404 / 409 / đơn của bản tool khác → JobGone
                    if not e.retryable:
                        raise
                    net_since = net_since or time.time()
                    if time.time() - net_since > 600:       # mất gateway quá 10 phút khi đang chờ OTP
                        raise
                    stepexec._sleep(2.0, self.abort)
                    continue
                st = r.get("state")
                if st == "ready":
                    otp = str(r.get("otp") or "")
                elif st == "expired":
                    break
                elif st == "none":
                    raise JobGone(r.get("status") or "không còn chờ OTP")
            if otp is None:
                # Hết hạn chờ của web mà khách chưa đưa mã. Web có «chờ khách» → tạm dừng `otp_timeout`, nhả máy (khách bấm «Đăng nhập lại» ở
                # trang đơn khi sẵn sàng nhập mã — máy nào rảnh nhận lại, lượt xin mã mới). Không được → như cũ: trang nhập mã của game lúc này
                # cũng đã (hoặc sắp) hết phiên, và game KHÔNG gửi thư mới nếu chỉ ngồi chờ tiếp → đăng nhập lại từ đầu để game gửi mã MỚI rồi mới
                # xin khách lần nữa.
                out = self._pause("otp_timeout", "Khách chưa nhập OTP kịp")
                if out is not None:
                    return out
                state, out = self._otp_renew(vars, "Khách chưa nhập OTP kịp", unaccepted)
                if out is not None:
                    return out
                if state == "login_success":
                    return None                    # lần này game không đòi mã nữa: đã vào
                reason, typed = "expired", False
                continue
            if self.otp_digits:
                code = re.sub(r"\s+", "", otp)
                if not re.fullmatch(r"[0-9]{%d}" % self.otp_digits, code):
                    # Chốt thứ hai (web bản mới đã chặn từ ô nhập của khách): mã sai số chữ số thì trang KHÔNG gửi đi được (ô «mỗi số một ô»
                    # còn trống → bong bóng «Fill out this field») hoặc chắc chắn sai → KHÔNG gõ vào trang (không tốn lượt thử nào của tài
                    # khoản game), xin khách mã mới. Lỗi của mã khách đưa, không phải của máy: không tính vào `unaccepted`, ô mã không bị
                    # động tới (`typed` giữ nguyên). Không ghi chính mã vào nhật ký.
                    self._say("Mã khách đưa có %d ký tự, không phải %d chữ số như pool khai → không gõ vào trang, xin khách mã mới"
                              % (len(code), self.otp_digits), "warn")
                    reason, note = "wrong", self.OTP_LEN_NOTE % (self.otp_digits, self.otp_digits)
                    continue
                otp = code
            vars["otp"] = otp
            self._status("Đang nhập OTP")
            w, rule, bad = self._enter_otp(vars, dirty=typed)
            typed = True
            if bad is not None:
                return bad
            if w == "otp_len":              # pool chưa khai số chữ số mà trang có đúng OTP_BOXES ô: như nhánh trên, mã đó không gõ vào trang
                self._say("Mã khách đưa không phải %d chữ số như hàng ô của trang → không gõ vào trang, xin khách mã mới" % OTP_BOXES, "warn")
                reason, note = "wrong", self.OTP_LEN_NOTE % (OTP_BOXES, OTP_BOXES)
                continue
            if w == "retry":
                unaccepted += 1
                if unaccepted > self.OTP_UNACCEPTED:
                    # Hết mã này tới mã khác đều không được trang nhận mà game không hề báo «mã sai»: lỗi ở cách tool gõ (ô mã mất con trỏ,
                    # bàn phím rớt phím…) — không xin khách thêm mã nào nữa, báo lỗi MÁY (đủ số đơn lỗi liên tiếp thì máy tự dừng).
                    return self._finalize("Không nhập được mã OTP: %d mã liền trang nhập mã đều không nhận (không phải do khách nhập sai) — "
                                          "kiểm tra các bước «Nhập OTP» và bàn phím của máy" % unaccepted, fault=True)
                reason, note = "wrong", "Trang xác minh chưa nhận mã vừa rồi (không hẳn do bạn nhập sai) — vui lòng nhập lại mã mới nhất."
                self._say("Mã chưa được trang nhập mã nhận → xin khách mã mới", "warn")
                continue
            if w == "otp_expired":
                # Khách đưa mã trong hạn của web nhưng phiên nhập mã của GAME đã hết trước đó (trang báo «session has expired»): mã đó bỏ,
                # đăng nhập lại để game gửi mã mới.
                state, out = self._otp_renew(vars, "Trang nhập mã báo phiên đã hết hạn", unaccepted)
                if out is not None:
                    return out
                if state == "login_success":
                    return None
                reason, typed = "expired", False
                continue
            if w == "otp_wrong":
                reason = "wrong"
                self._say("OTP sai → xin khách nhập lại")
                continue
            if w == "login_refused":
                return self._refused(rule)
            if w == "login_fail":
                self.session = "none"
                return self._bad_login(rule, "Đăng nhập thất bại sau khi nhập OTP")
            if w is None:
                return self._finalize("Không xác định được kết quả sau khi nhập OTP (%d giây)" % self.login_wait, fault=True)
            return None

    def _otp_exhausted(self, unaccepted: int):
        """Kết quả «hết số lần xin OTP» — MỘT chỗ quyết định cho mọi đường tới đây (web từ chối «otp_limit», hoặc tool biết trước nhờ số lần
        tối đa web cho): từng có mã tool gõ mà trang không nhận thì là lỗi máy / tool (KHÔNG tạm dừng chờ khách — khách không gỡ được lỗi của
        máy); còn lại là do khách (nhập sai / không kịp) → web có «chờ khách» thì tạm dừng `otp_limit` (khách bấm «Đăng nhập lại» = lượt xin
        mã mới), không được thì thất bại như cũ."""
        if unaccepted:                # hết lượt vì trang không nhận mã tool gõ — KHÔNG phải do khách
            return self._finalize("Hết số lần xin OTP — trang nhập mã không nhận mã tool gõ vào (không phải do khách nhập sai)", fault=True)
        out = self._pause("otp_limit", "Hết số lần xin OTP")
        return out if out is not None else self._finalize("Hết số lần xin OTP (khách nhập sai hoặc không kịp nhập)")

    def _otp_renew(self, vars: dict, why: str, unaccepted: int = 0):
        """Mã / phiên nhập mã đã HẾT HẠN → đăng nhập lại từ đầu (đúng các bước + mọi chốt của lần đầu — _login) để game gửi mã mới.
        Trả («need_otp», None): đã tới lại trang nhập mã — xin khách mã mới; («login_success», None): lần này game không đòi mã;
        (None, Outcome): đơn dừng. Web nạp đã cho biết số lần xin tối đa mà đơn dùng hết rồi → dừng luôn, khỏi đăng nhập lại cho uổng."""
        if self.otp_max and self.otp_n >= self.otp_max:
            self._say("%s — đã xin đủ %d lần, không đăng nhập lại nữa" % (why, self.otp_max), "warn")
            return None, self._otp_exhausted(unaccepted)
        self._say("%s → đăng nhập lại để lấy mã mới" % why, "warn")
        try:
            state, _, out = self._login(vars, "otp_relogin", "Mã xác minh hết hạn — đăng nhập lại để lấy mã mới", again=True)
        except StaleSession:
            # Tới điểm chặn mà game ĐÃ ở trong một tài khoản. Gần như chắc là tài khoản của CHÍNH đơn này (vd mã tới muộn vẫn được nhận sau khi
            # tool đã bỏ đi) — nhưng tool không phân biệt được với tài khoản của người khác → không nạp gì, dừng máy chờ người kiểm (như mọi lần
            # gặp phiên còn sót), chỉ khác lời báo.
            out = self._finalize("Đăng nhập lại để lấy mã OTP mới thì thấy game ĐÃ đăng nhập sẵn một tài khoản — chưa nạp gì cho đơn này, "
                                 "cần người kiểm tra máy", fault=True)
            out.halt = True
            return None, out
        return (None, out) if out is not None else (state, None)

    OTP_LEN_NOTE = "Mã vừa nhập không đúng %d chữ số — vui lòng nhập lại mã xác minh gồm %d chữ số."
    OTP_FILLS = 3           # _otp_fill: số vòng «dọn nếu cần → điền các ô còn trống»
    OTP_PUTS = 3            # …mỗi ô bấm vào + gõ số của nó tối đa chừng này lần mỗi vòng
    OTP_WIPES = 5           # _otp_wipe: số vòng bấm vào ô còn số, chọn hết, xoá
    OTP_FILL_MAX = 240.0    # giây cho CẢ việc dọn + gõ + điền MỘT mã (mọi lượt cộng lại, không tính lúc chờ kết quả). Đo thật ~12 giây mỗi cú bấm: thường 49, trang không tự nhảy ô 157
    OTP_RESEND = 22.0       # đã Enter mà lời / viền đỏ CŨ còn y nguyên chừng này giây → Enter lại đúng MỘT lần (_otp_resend; trang thật trả lời sau 6–11 giây)…
    OTP_RESEND_LEFT = 10.0  # …nếu còn ít nhất chừng này giây để chờ trả lời
    OTP_HELD_WAIT = 20.0    # giây chờ khi tool không nhấn Enter vì không còn thấy hàng ô (xem _enter_otp)
    OTP_RETYPE = 1          # mã gõ HỤT (thiếu số / trang không nhận) được gõ lại CHÍNH mã đó chừng này lần rồi mới xin khách mã mới
    OTP_UNACCEPTED = 1      # số mã được phép «trang không nhận, game không báo sai» trước khi coi là lỗi MÁY (không xin khách mã nữa)
    OTP_CLEAR_KEYS = 8      # số lần nhấn xoá lùi để dọn ô mã trước khi gõ lại (ô «mỗi số một ô» của KONAMI: 6 ô)
    OTP_SAME = 0.8          # màn hình còn ≥ chừng này phần các TỪ của mốc _otp_mark = vẫn là trang nhập mã đó, cùng chỗ cuộn (xem _otp_here)
    OTP_SAME_MIN = 5        # mốc phải có ít nhất chừng này từ mới đủ chắc để nhận ra trang (ít hơn → chỉ tin luật «need_otp»)
    OTP_SCROLLS = 3         # số lần vuốt tối đa để đưa trang nhập mã về ĐẦU (tiêu đề — luật «need_otp» — hiện lại)
    # luật của các KẾT QUẢ khác (không còn là trang nhập mã): thấy một trong các luật này thì không thao tác gì trên trang (xem _otp_here)
    OTP_OTHER = ("login_refused", "otp_expired", "login_fail", "login_success")

    def _otp_gone(self):
        """Luật «otp_expired» đang khớp màn hình (trang báo phiên nhập mã đã hết hạn), hoặc None. Không đọc được màn hình → None."""
        try:
            return match_rule(stepexec._screen_text(self.nav), self.rules, "otp_expired")
        except stepexec.Aborted:
            raise
        except Exception:
            return None

    def _screen(self, park: bool = False):
        """Chữ trên màn hình (đã chuẩn hoá); không đọc được → None. `park`: cất con trỏ ra góc trước (con trỏ vừa bấm / vuốt có thể đè chữ)."""
        try:
            if park:
                stepexec.park(self.nav)
            return stepexec._screen_text(self.nav)
        except stepexec.Aborted:
            raise
        except Exception:
            return None

    def _otp_here(self, txt=None) -> bool:
        """Màn hình còn ở trang nhập mã? CÓ khi luật «need_otp» của pool khớp (thường là TIÊU ĐỀ trang) hoặc luật «otp_wrong» khớp (lời báo
        mã sai — chỉ có trên trang mã), HOẶC khi trang đang CUỘN: màn hình
        còn ≥ OTP_SAME các từ của mốc _otp_mark — lời trên trang nhập mã chụp ngay sau khi gõ mã, trước Enter (cùng chỗ cuộn, cùng bàn phím;
        không chụp được thì mốc lúc ô vừa có con trỏ). Đo thật 2026-12-21 (2 đơn hỏng): gõ mã xong bàn phím iOS còn mở, Safari cuộn trang cho ô mã nằm trên bàn phím → tiêu đề
        «Two-Step Verification» khuất, chỉ luật «need_otp» thì tưởng đã rời trang. Màn hình khớp luật của một KẾT QUẢ khác (OTP_OTHER: đăng
        nhập được / sai tài khoản / bị từ chối / hết phiên) thì không phải. `txt`: chữ vừa đọc (None = đọc màn hình); không đọc được → không."""
        if txt is None:
            txt = self._screen()
        if txt is None or any(match_rule(txt, self.rules, w) for w in self.OTP_OTHER):
            return False
        # lời «mã sai» (otp_wrong) của game chỉ hiện trên trang nhập mã → cũng là bằng chứng chắc (bố cục sau khi báo sai có thể lệch xa mốc)
        if match_rule(txt, self.rules, "need_otp") or match_rule(txt, self.rules, "otp_wrong"):
            return True
        if self._otp_struct:                             # trang không phải tiếng Anh: chữ đọc ra là rác, đổi theo từng lần đọc → chỉ tin hàng ô mã
            return self._web_look()[2] == "otp"
        mark = self._otp_mark
        if not mark or len(mark) < self.OTP_SAME_MIN:
            return False
        now = set(re.sub(r"\d+", " ", txt).split())
        return len(mark & now) >= self.OTP_SAME * len(mark)

    def _keyboard_open(self, txt) -> bool:
        """Thanh phụ bàn phím của iOS (nút «Done») đang hiện — một ô nhập trên trang đang có con trỏ, bàn phím đang mở."""
        return txt is not None and any(text_has(txt, a) for a in stepexec.alternatives(KB_DONE))

    def _otp_restore(self) -> bool:
        """Đưa trang nhập mã về ĐÚNG trạng thái như lần đầu chạy các bước «Nhập OTP»: bàn phím ĐÓNG, trang ở ĐẦU (luật «need_otp» khớp) — các
        bước của kịch bản (chờ tiêu đề, bấm ô mã theo TOẠ ĐỘ…) chỉ đúng ở trạng thái đó: trang còn cuộn thì bước chờ tiêu đề hết giờ, bàn phím
        còn mở thì toạ độ ô mã rơi vào thanh phụ bàn phím (đo thật 2026-12-21). Cách làm chung, không theo chữ của game: bấm nút «Done» của
        bàn phím iOS (KB_DONE) nếu nó đang hiện, rồi vuốt trang về đầu (vuốt ngón tay xuống, tối đa OTP_SCROLLS lần) tới khi luật «need_otp»
        khớp. CHỈ thao tác khi chắc màn hình là trang nhập mã (_otp_here) và chỉ bấm «Done» / vuốt — không xoá, không gõ gì; giữa chừng thấy
        màn hình của một kết quả khác (OTP_OTHER) thì thôi. Trả True khi luật «need_otp» khớp và bàn phím đã đóng.
        Trang nhận theo cấu trúc (`_otp_struct`): đích là HÀNG Ô MÃ đang hiện + bàn phím đóng (bước bấm ô đi theo ô dò được, không theo toạ độ cố định)."""
        txt = self._screen(park=True)
        if self._otp_struct:
            if self._web_look()[2] not in ("otp", ""):
                return False
        elif not self._otp_here(txt):
            return False
        for _ in range(2):                              # bàn phím còn mở → bấm «Done» (cú bấm có lúc không ăn: tối đa 2 lần)
            if not self._keyboard_open(txt):
                break
            ok, why, _ = stepexec.exec_step(self.nav, {"type": "tap_text", "text": KB_DONE, "timeout": 2}, {}, self.abort)
            if not ok:
                self._say("Đóng bàn phím ở trang nhập mã: %s" % why, "warn")
            stepexec.settle(self.nav, self.abort, cap=2.0)
            txt = self._screen(park=True)
        for n in range(self.OTP_SCROLLS + 1):
            if txt is None or any(match_rule(txt, self.rules, w) for w in self.OTP_OTHER):
                return False
            if match_rule(txt, self.rules, "need_otp") or (self._otp_struct and self._web_look()[2] == "otp"):
                return not self._keyboard_open(txt)
            if n == self.OTP_SCROLLS:
                break
            ok, why, _ = stepexec.exec_step(self.nav, {"type": "swipe", "dir": "down"}, {}, self.abort)     # ngón tay kéo xuống = trang về đầu
            if not ok:
                self._say("Cuộn trang nhập mã lên đầu: %s" % why, "warn")
                return False
            stepexec.settle(self.nav, self.abort, cap=2.0)
            txt = self._screen(park=True)
        return False

    def _otp_resend(self, code: str) -> bool:
        """Mã đã Enter (board nhận) mà trang y nguyên lời báo CŨ: phím Enter có thể đã rơi trên Bluetooth → NHÌN lại, chắc vẫn là trang mã đang báo sai và đủ ô mang
        đúng mã thì Enter lại. Gửi trùng một mã sai vô hại: nhập sai mã không khoá, không tốn lượt của tài khoản KONAMI (chủ dự án xác nhận 2026-12-30)."""
        look = self._box_look()
        if not look or len(code) != len(look[1]) or not all(look[2]) or any(got not in (None, ch) for got, ch in zip(look[3], code)):
            return False
        # lời báo cũ còn không: xét trên lần nhìn MỚI NHẤT, ngay trước phím Enter (trang tiếng Anh: chữ; trang khác: viền đỏ — chữ của nó không đọc được)
        if self._otp_struct:
            _, img, kind = self._web_look()
            still = kind == "otp" and boxes_red(img, otp_boxes(img))
        else:
            txt = self._screen()
            still = txt is not None and match_rule(txt, self.rules, "otp_wrong") and not any(match_rule(txt, self.rules, w) for w in self.OTP_OTHER)
        if not still:
            return False
        self._say("Đã Enter mà trang vẫn y nguyên lời báo cũ, các ô còn đủ mã → Enter lại một lần (phím trước có thể đã rơi)", "warn")
        stepexec.hid(self.nav, "key " + self._otp_enter)
        return True

    def _otp_result(self, before, timeout: float, code: str = ""):
        """Chờ kết quả sau khi gõ mã — như wait_rules(«otp_wrong» / «login_fail» / «login_success») — đồng thời nhớ trang có LÚC NÀO hiện
        THÊM LỜI so với trước khi gõ không: từ mới (không tính từ mất đi / số trong ô) thấy ở HAI lần nhìn liền nhau. Lời báo hiện rồi tự tắt
        vẫn bắt được; chữ đọc nhiễu một lần thì không. Có lời mới = game ĐÃ nhận mã và trả lời bằng câu tool không nhận ra. Không đọc được
        màn hình lúc trước khi gõ (`before` None) → coi là CÓ (không gõ lại mã). Trả (kết_quả, luật, có_lời_mới).
        Lời «mã sai» đã hiện sẵn TRƯỚC khi gửi mã này (`_otp_stale` — của mã trước, trang không tự xoá: đơn thật 2026-12-30) không phải câu trả lời: chỉ tính là
        «mã này sai» khi mã CHẮC đã được gửi (`_otp_sent`) và chờ HẾT giờ mà lời đó vẫn còn, không có kết quả nào khác (cùng cách với viền đỏ `_otp_red`).
        Trong lúc chờ đó, lời / viền đỏ cũ còn ở MỌI lần nhìn suốt OTP_RESEND giây, không thêm lời nào → Enter lại `code` một lần (_otp_resend), hạn chờ giữ nguyên."""
        end = time.time() + timeout
        resend_at = end - timeout + self.OTP_RESEND
        resend = bool(code and self._otp_enter and self._otp_row and self._otp_sent and (self._otp_red if self._otp_struct else self._otp_stale))
        same = 0                                         # số lần nhìn LIỀN nhau không thấy lời / viền đỏ cũ (1 lần có thể do đọc hụt)
        answered, last_new, red = before is None, set(), 0
        while True:
            if self.abort and self.abort():
                raise stepexec.Aborted()
            img = kind = None
            if self._otp_struct:
                txt, img, kind = self._web_look()
            else:
                try:
                    img = self.nav.e.screenshot()
                    txt = norm_text(self.nav.e.read_text(img))
                except stepexec.Aborted:
                    raise
                except Exception:
                    txt = None                           # chụp / đọc chữ lỗi tạm thời → nhìn lại tới hết giờ
            last = time.time() >= end
            if txt is not None:
                # «login_refused» (game từ chối vì lý do khách không tự sửa được — vd hết lượt Data Transfer, có thể hiện SAU khi nhận mã) chỉ
                # xét khi web nạp có tính năng đó
                for w in (("login_refused",) if "login_refused" in self.features else ()) + ("otp_expired", "otp_wrong", "login_fail", "login_success"):
                    r = match_rule(txt, self.rules, w)
                    if r and w == "otp_wrong" and self._otp_stale and not (self._otp_sent and last):
                        continue
                    if r:
                        return w, r, True
                # trang không phải tiếng Anh: câu «mã sai» không đọc được, nhưng các ô đổi sang viền ĐỎ (trước khi gửi chưa đỏ) ở hai lần nhìn liền nhau
                # (ô đã đỏ sẵn từ mã trước → viền đỏ chỉ được tính khi chờ HẾT giờ mà vẫn đỏ)
                red = red + 1 if kind == "otp" and boxes_red(img, otp_boxes(img)) else 0
                if red >= self.NEG_LOOKS and (not self._otp_red or (self._otp_sent and last)):
                    self._say("Trang KONAMI không phải tiếng Anh: các ô mã viền đỏ → mã sai")
                    return "otp_wrong", {"when": "otp_wrong", "value": "", "note": "các ô mã viền đỏ"}, True
                if before is not None:
                    new = set(re.sub(r"\d+", " ", txt).split()) - before
                    answered = answered or bool(new & last_new)
                    last_new = new
            if resend:
                gone = txt is None or not (match_rule(txt, self.rules, "otp_wrong") or boxes_red(img, otp_boxes(img)))
                same = same + 1 if gone else 0
                if same >= 2 or answered or time.time() > end - self.OTP_RESEND_LEFT:
                    resend = False                       # trang đã đổi (đang trả lời) / quá sát hạn
                elif not gone and time.time() >= resend_at:
                    resend = False
                    self._otp_resend(code)
            if last:
                return None, None, answered
            stepexec._sleep(1.0, self.abort)

    def _clear_otp(self, walk: int = 0):
        """Dọn ô mã trước khi gõ lại. Ô «mỗi số một ô» (KONAMI: 6 ô, trang tự chuyển ô): xoá lùi ở ô có số thì xoá số đó, ở ô TRỐNG thì lùi về
        ô trước và xoá nó — nên nhấn xoá lùi đủ lần (≥ số ô) TỪ Ô CUỐI CÓ SỐ là sạch cả dãy và con trỏ về ô đầu.
        (1) Xoá lùi đủ lần TẠI CHỖ: con trỏ còn ở ô vừa gõ (ô cuối), hoặc bước của kịch bản vừa đặt con trỏ vào ô TRỐNG đầu tiên (trang tự
            chuyển) → sạch mọi ô từ đó về đầu.
        (2) `walk` > 0 (bên gọi chỉ cho khi bước của kịch bản VỪA đặt con trỏ vào ô mã và trang là kiểu «mỗi số một ô» — xem _otp_phase):
            con trỏ có thể đứng ở ô ĐẦU (trang giữ ô được bấm) mà các ô sau còn số cũ — gõ vào ô còn số thì phím rơi mất (đo thật 2026-12-10:
            gõ lại «không vào ô nào») → Tab `walk` lần tới ô cuối CÓ THỂ còn số rồi xoá lùi đủ lần; con trỏ lại về ô đầu cho bước gõ.
        Board im lặng ở một phím → chờ nó trả lời lại rồi đi tiếp (xoá lùi thừa / thiếu một lần không sao: bên gọi NHÌN LẠI các ô — _otp_wiped).
        Chỉ gọi khi CHẮC màn hình là trang nhập mã. Trả False khi board không trả lời lại / hết hạn của mã (dừng ngay, không gõ mã vào ô dọn dở)."""
        n = max(self.OTP_CLEAR_KEYS, self._otp_len + 2)
        cmds = ["key back"] * n
        if walk > 0:
            cmds += ["key tab"] * walk + ["key back"] * n
        try:
            for cmd in cmds:
                self._otp_key(cmd, 0.15)
        except OtpStuck as e:
            self._say("Xoá các ô mã: %s" % e, "warn")
            return False
        return True

    # ---- hàng ô «mỗi số một ô»: NHÌN từng ô (boxes_ink) rồi mới quyết, không tin phím nào chắc đã vào, không tin trang chắc đã tự nhảy ô ----
    def _otp_time(self):
        """Hết hạn chung của việc dọn + gõ + điền mã đang nhập → OtpStuck (xét trước mỗi phím, mỗi cú bấm)."""
        if time.time() >= self._otp_by:
            raise OtpStuck("hết %d giây dành cho việc nhập mã này" % self.OTP_FILL_MAX)

    def _otp_key(self, cmd: str, rest: float = 0.4):
        """Gửi một phím trên trang nhập mã. Không chắc nó đã chạy (board im lặng, Bluetooth rớt) → KHÔNG gửi lại: chờ board trả lời lại (mọi phím trước đó đã
        chạy xong hoặc mất hẳn — stepexec.board_back) rồi để bên gọi NHÌN ô. Board không trở lại / hết hạn của mã → OtpStuck."""
        self._otp_time()
        ok, why, _ = stepexec.hid(self.nav, cmd, wait=0.8)
        if not ok:
            self._otp_quiet += 1
            down = stepexec.board_back(self.nav, self.abort)
            if down:
                raise OtpStuck("%s — %s" % (why, down))
        stepexec._sleep(rest, self.abort)

    def _box_look(self, read: bool = True):
        """MỘT lần nhìn hàng ô mã (con trỏ chuột cất ra góc, màn hình đứng yên) → (ảnh, ô, [ô có số?], [số đọc được | None]); không thấy hàng ô, hoặc con trỏ
        chuột còn che một ô → cất nó đi, nhìn lại; vẫn không được → None."""
        for n in range(3):
            if n and not self._otp_row:                  # trang này chưa từng thấy hàng ô: không phải kiểu «mỗi số một ô»
                break
            try:
                stepexec.park(self.nav)
                img = stepexec.settle(self.nav, self.abort, cap=2.0)
                img = self.nav.e.screenshot() if img is None else img
                boxes = otp_boxes(img)
                self._otp_row = self._otp_row or bool(boxes)
                if boxes and not boxes_covered(img, boxes):
                    ink = boxes_ink(img, boxes)
                    return img, boxes, ink, self._box_read(img, boxes, ink) if read and any(ink) else [None] * len(boxes)
            except stepexec.Aborted:
                raise
            except Exception:
                pass                                     # chụp lỗi thoáng qua → nhìn lại
        return None

    def _box_read(self, img, boxes, ink) -> list:
        """Số đọc được trong từng ô; ô nào không chắc → None. Bộ đọc hay bỏ sót số, nhất là ở ô đang có vạch con trỏ nhập (đo trên ảnh thật 2026-12-30: 6 ô có số,
        đọc ra 5) — «không đọc ra» KHÔNG phải bằng chứng ô trống, việc đó do boxes_ink."""
        got = [None] * len(boxes)
        try:
            lines = self.nav.e.text_lines(img) or []
        except stepexec.Aborted:
            raise
        except Exception:
            return got
        for ln in lines:
            chars = re.sub(r"[^0-9A-Za-z]+", "", str(ln.get("text") or ""))
            x, y, w = (float(ln.get(k) or 0) for k in ("x", "y", "w"))
            span = [i for i, b in enumerate(boxes) if ink[i] and abs(y - b[1]) <= b[3] / 2 and abs(x - b[0]) <= w / 2 + 0.3 * b[2]]
            if re.fullmatch(r"[0-9]+", chars) and len(chars) == len(span):        # dòng gộp nhiều ô: đủ số của mọi ô nó phủ mới biết số nào ở ô nào
                for i, ch in zip(span, chars):
                    got[i] = ch
        return got

    def _otp_tap(self, look, i: int) -> bool:
        """Đưa con trỏ nhập vào ô thứ `i` của lần nhìn `look`. Trả False khi chắc chắn chưa bấm (con trỏ chuột không tới nơi / hàng ô đã xê dịch)."""
        img, boxes = look[:2]
        x, y, w, h = boxes[i]
        self._otp_time()
        down = stepexec.board_back(self.nav, self.abort)         # Bluetooth đang rớt thì một lượt đưa con trỏ chuột đứng nhiều phút
        if down:
            raise OtpStuck(down)

        def there(im):
            return stepexec._patch_same(img, im, (x, y)) or any(abs(b[0] - x) <= w // 4 and abs(b[1] - y) <= h // 4 for b in otp_boxes(im))
        ok, _, acted = stepexec._tap(self.nav, x, y, verify=there, abort=self.abort)
        if ok or acted:
            stepexec.settle(self.nav, self.abort, cap=1.5)
        return ok or acted

    def _otp_wipe(self, look):
        """Các ô còn số (theo lần nhìn `look`) → dọn tới khi NHÌN thấy trống hết, tối đa OTP_WIPES vòng. Mỗi vòng bấm THẲNG vào ô còn số rồi chọn hết + xoá, không phụ
        thuộc con trỏ nhập đang ở đâu hay xoá lùi có lùi ô không; vòng đầu chỉ bấm ô cuối còn số rồi xoá lùi cả dãy (trang bình thường: một cú bấm là sạch).
        Trả lần nhìn cuối (bên gọi xét còn ô nào có số không), hoặc None khi không còn thấy hàng ô."""
        for n in range(self.OTP_WIPES):
            dirty = [i for i, d in enumerate(look[2]) if d]
            if not dirty:
                break
            for i in dirty[-1:] if n == 0 else dirty[::-1]:
                if self._otp_tap(look, i):
                    if n and n % 2 == 0 and i in dirty and not all(look[2][:i]):
                        # bấm thẳng không ăn thua: có trang bấm ô nào con trỏ nhập cũng về ô TRỐNG đầu tiên → từ đó Tab tới ô còn số
                        for _ in range(i - look[2].index(False)):
                            self._otp_key("key tab", 0.15)
                    self._otp_key("combo cmd a")
                    self._otp_key("key back")
            if n == 0 and not self._clear_otp():
                raise OtpStuck("không xoá được các ô mã")
            look = self._box_look()
            if look is None:
                return None
        return look

    def _otp_wiped(self) -> bool:
        """Sau _clear_otp: các ô ĐÃ SẠCH chưa (đơn thật 2026-12-30: ô 1 còn số cũ «7» sau khi xoá lùi, con trỏ nhập đứng ngay đó nên bộ đọc hụt → tưởng sạch → gõ vào ô đã
        đầy, mọi số rơi) — phải đạt CẢ HAI cách: không ô nào còn nét số (boxes_ink; còn thì dọn thẳng từng ô — _otp_wipe) và bộ đọc chữ không
        thấy số thừa (_otp_clean). Trang từng thấy hàng ô mà giờ không thấy → chưa chắc → False. Trang không có hàng ô: chỉ còn cách đọc chữ, như cũ."""
        look = self._box_look(read=False)
        if look is None:
            return not self._otp_row and self._otp_clean()
        if any(look[2]):
            self._say("Dọn ô mã: còn %d/%d ô có số → bấm vào từng ô để xoá" % (sum(look[2]), len(look[2])), "warn")
            try:
                look = self._otp_wipe(look)
                if look is None or any(look[2]):
                    return False
                self._otp_tap(look, 0)                   # con trỏ nhập đang ở ô vừa xoá → về ô đầu cho bước gõ
            except OtpStuck as e:
                self._say("Dọn ô mã: %s" % e, "warn")
                return False
        return self._otp_clean()

    def _otp_fill(self, code: str, typed_ok: bool, blank: bool):
        """Vừa gõ `code` xong (trước Enter): NHÌN hàng ô, thiếu số thì điền cho đủ (không cần biết phím rơi vì đâu: ô còn số cũ, trang không tự nhảy ô, Bluetooth).
        Trước đây thiếu ô vẫn Enter → chỉ ra bong bóng «Fill out this field», lời báo sai cũ bị đọc thành câu trả lời (đơn thật 2026-12-30).
        `typed_ok`: board đã nhận đủ mọi phím; `blank`: ngay trước khi gõ đã NHÌN thấy cả hàng ô trống.
        Chỉ coi là đủ khi MỌI ô có số và không ô nào đọc ra số KHÁC mã. Ô có số mà không chắc là số nào (rơi một phím giữa dãy thì các số sau dồn lên) → dọn cả
        hàng rồi điền lại TỪNG Ô: bấm vào ô trống, gõ số của ô đó, nhìn lại thấy ĐÚNG ô đó vừa có số mới sang ô kế — nên biết chắc từng ô, dù bộ đọc hụt.
        Trả (True, "") đủ ô, được phép Enter | (False, lý do) chưa vào đủ | (None, lý do) không còn thấy hàng ô."""
        gone = (None, "gõ mã xong không còn thấy hàng ô mã — không nhấn Enter")
        n = len(code)
        sure = [False] * n                               # ô biết chắc mang đúng số của nó nhờ CÁCH gõ (không cần đọc ra)
        added = 0

        def bad(look):
            return any(d and (got != code[i] if got is not None else not sure[i]) for i, (d, got) in enumerate(zip(look[2], look[3])))
        try:
            if not typed_ok:
                self._otp_quiet += 1
                down = stepexec.board_back(self.nav, self.abort)
                if down:
                    raise OtpStuck(down)
            look = self._box_look()
            if look is None:
                return gone
            self._say("Gõ mã: vào được %d/%d ô%s" % (sum(look[2]), n, "" if typed_ok else " (board im lặng / từ chối giữa chừng)"), "" if all(look[2]) else "warn")
            if typed_ok and blank and all(look[2]):      # n phím từ hàng ô trống mà đủ n ô có số → mỗi phím vào một ô, đúng thứ tự
                sure = [True] * n
            for _ in range(self.OTP_FILLS):
                if bad(look):
                    self._say("Ô mã có số không chắc đúng → dọn cả hàng, điền lại từng ô", "warn")
                    look, sure = self._otp_wipe(look), [False] * n
                    if look is None:
                        return gone
                    if any(look[2]):
                        continue                         # còn ô chưa dọn được: vòng sau dọn tiếp, không điền đè
                for i in range(n):
                    if look[2][i]:
                        continue
                    base, hit = list(look[2]), None
                    want = [d or j == i for j, d in enumerate(base)]
                    for again in range(self.OTP_PUTS):
                        if not self._otp_tap(look, i):
                            look = self._box_look()
                            if look is None:
                                return gone
                            if look[2] != base:
                                break
                            continue
                        self._otp_key("type " + code[i])
                        added += 1
                        for _ in range(2):               # (số có thể hiện chậm: hai lần nhìn đều trống mới coi là phím không vào)
                            look = self._box_look()
                            if look is None:
                                return gone
                            if look[2] != base:
                                break
                        if look[2] != base:
                            if again:                    # đã gõ số này hơn một lần: phím trước có thể chỉ tới MUỘN, còn một phím nữa sắp rơi vào ô kế → nhìn thêm lần nữa
                                look = self._box_look()
                                if look is None:
                                    return gone
                            hit = look[2] == want and look[3][i] in (None, code[i])
                            break
                    if not hit:
                        if look[2] != base:              # số vào ô khác / đọc ra số khác → không còn biết chắc ô nào
                            sure = [False] * n
                        break
                    sure[i] = True
                if all(look[2]) and not bad(look):
                    break
            done = all(look[2]) and not bad(look)
            if added or not done or self._otp_quiet:
                self._say("Ô mã: %d/%d ô có số%s · điền thêm %d số · board im lặng %d lần" % (
                    sum(look[2]), n, "" if done else " nhưng CHƯA đúng mã → không nhấn Enter", added, self._otp_quiet), "" if done else "warn")
            return (True, "") if done else (False, "không đưa được đủ %d số vào ô mã (%d/%d ô có số sau %d lần điền thêm)" % (n, sum(look[2]), n, added))
        except OtpStuck as e:
            self._say("Đang điền ô mã: %s" % e, "warn")
            return False, "không điền được ô mã (%s)" % e

    OTP_STATUS_BAR = 0.08   # thanh trạng thái iOS: dòng GIỜ («10:05») có tâm nằm trong chừng này phần trên cùng của ảnh
    OTP_CLEAN_READS = 4     # _otp_clean: nhìn tối đa chừng này lần, cần HAI lần liền nhau đều sạch
    _CLOCK = re.compile(r"^[0-9]{1,2}:[0-9]{2}$")

    _EDGE = re.compile(r"^[|\[\](){}.,;:'\"«»_\-/\\!?]+|[|\[\](){}.,;:'\"«»_\-/\\!?]+$")

    @classmethod
    def _box_tokens(cls, text: str) -> Counter:
        """Các TỪ chỉ gồm chữ số trong `text` — thứ có thể là số trong ô mã («9», hoặc «999999» khi bộ đọc gộp các ô). Trước khi xét, gọt
        các ký tự VIỀN ô bộ đọc hay dính vào số ở hai đầu từ («9.», «|9», «[9]» → «9»). Từ còn ký tự khác ở giữa / không phải viền ô
        («6-digit», giờ «10:05», pin «85%») không tính."""
        out = Counter()
        for t in norm_text(text).split():
            t = cls._EDGE.sub("", t)
            if re.fullmatch(r"[0-9]+", t):
                out[t] += 1
        return out

    def _box_digits(self):
        """MỘT lần đọc các chữ số có thể nằm trong ô mã — hàm DUY NHẤT dựng cả mốc «ô trống» lẫn lần kiểm «ô sạch» (_otp_clean), để hai bên
        luôn cùng cách đọc, cùng bộ lọc. Trả (cách_đọc, Counter) hoặc None khi không đọc được màn hình.
        - «lines» (bộ đọc cho vị trí từng dòng — thường gặp): mọi từ chỉ gồm chữ số, TRỪ các dòng cùng HÀNG với dòng GIỜ của thanh trạng
          thái (dòng dạng «10:05» ở OTP_STATUS_BAR phần trên cùng ảnh — giờ / % pin đổi theo thời gian). Không thấy dòng giờ thì không bỏ
          dòng nào (số trong ô có nằm sát mép trên cũng vẫn được tính).
        - «text» (không có vị trí dòng): mọi từ chỉ gồm chữ số của cả màn hình, kể cả cụm nhiều số — không bỏ gì (an toàn: pin đổi số thì
          bị coi là ô chưa sạch → không gõ).
        Mỗi chữ số đếm theo KHOÁ (số, che_được): che_được = số đó được phép vào mốc «ô trống» để che số trùng lúc kiểm. «lines»: chỉ số nằm
        trên dòng CÓ CHỮ CÁI (chữ in sẵn của trang, vd «… for 180 days») — dòng chỉ có số (đúng dạng dãy ô mã, hoặc giờ đọc lệch «9 41»)
        không bao giờ được che; «text»: chỉ cụm NHIỀU số — số MỘT chữ số (đúng dạng một ô) không bao giờ được che. Nhờ vậy thứ bộ đọc đọc sai
        giống nhau ở mọi lần lúc lấy mốc cũng không che được số còn trong ô (kiểm độc lập lần 4: «654329»)."""
        try:
            stepexec.park(self.nav)
            img = self.nav.e.screenshot()
            try:
                lines = self.nav.e.text_lines(img)
            except stepexec.Aborted:
                raise
            except Exception:
                lines = None
            if not lines:
                txt = self.nav.e.read_text(img)
                if not str(txt or "").strip():
                    return None                         # không đọc ra chữ nào (trang nhập mã luôn có chữ) → không kết luận «sạch»
                return "text", Counter({(t, len(t) > 1): n for t, n in self._box_tokens(txt).items()})
            H = float(img.shape[0]) if hasattr(img, "shape") else 0.0
            if self._otp_struct:
                # trang không phải tiếng Anh: chữ Nhật đọc ra rác, có lúc ra từ toàn số → chỉ xét DẢI hàng ô mã; không thấy hàng ô → không kết luận
                row = otp_boxes(img)
                if not row:
                    return None
                top, bottom = row[0][1] - row[0][3] / 2, row[0][1] + row[0][3] / 2
                lines = [ln for ln in lines if top <= float(ln.get("y") or 0) <= bottom]

            def pos(ln, k):
                try:
                    return float(ln.get(k) or 0)
                except (TypeError, ValueError):
                    return 0.0
            clocks = [ln for ln in lines if H and pos(ln, "y") < self.OTP_STATUS_BAR * H
                      and any(self._CLOCK.match(t) for t in norm_text(ln.get("text")).split())]

            def status_row(ln):
                return any(abs(pos(ln, "y") - pos(c, "y")) <= max(pos(ln, "h"), pos(c, "h"), 1.0) for c in clocks)
            out = Counter()
            for ln in lines:
                if status_row(ln):
                    continue
                lettered = bool(re.search(r"[a-z]", norm_text(ln.get("text"))))
                for t, n in self._box_tokens(str(ln.get("text") or "")).items():
                    out[(t, lettered)] += n
            return "lines", out
        except stepexec.Aborted:
            raise
        except Exception:
            return None

    def _otp_blank_read(self):
        """Mốc «ô trống» (lần gõ đầu trên trang, các ô còn trống): HAI lần đọc bằng _box_digits, lấy GIAO theo từng cách đọc — chỉ chữ số có
        ở CẢ HAI lần mới vào mốc. Chữ số thoáng qua lúc lấy mốc (giờ «9:41» đọc lệch thành «9 41», số ma «9») mà lọt vào mốc thì về sau che
        đúng số đó còn trong ô → KONAMI nhận mã lẫn «654329» (kiểm độc lập lần 4). Cái giá: chữ in sẵn lúc đọc được lúc không thì về sau bị
        tưởng là số còn trong ô → đơn dừng (an toàn). Cách đọc chỉ gặp ở MỘT lần → không có mốc cho cách đọc đó. Không đọc được → None."""
        reads = []
        for i in range(2):
            if i:
                stepexec.settle(self.nav, self.abort, cap=2.0)
            got = self._box_digits()
            if got is not None:
                reads.append(got)
        blank = {}
        for mode in {m for m, _ in reads}:
            seen = [c for m, c in reads if m == mode]
            if len(seen) == 2:
                both = seen[0] & seen[1]
                blank[mode] = Counter({k: n for k, n in both.items() if k[1]})     # chỉ số «che được» (xem _box_digits) vào mốc
        return blank or None

    def _otp_clean(self) -> bool:
        """Sau khi dọn, các ô mã ĐÃ SẠCH chưa — nhìn lại màn hình bằng ĐÚNG cách dựng mốc (_box_digits): không được thừa chữ số nào so với
        mốc «ô trống» cùng cách đọc (_otp_blank); thừa = ô còn số cũ. Ô còn số cũ mà gõ tiếp thì mã gửi đi là số LẪN (vd mã sai «999999»
        rồi mã «12345» thành «123459» — mã khách không hề đưa, mất một lượt thử của tài khoản).
        Ưu tiên KHÔNG gửi mã lạ hơn là tránh đơn dừng: chỉ coi là SẠCH khi HAI lần đọc LIỀN NHAU đều sạch (nhìn tối đa OTP_CLEAN_READS lần)
        — bộ đọc «thấy» thêm một số ma một lần thì lần sau vẫn qua; bộ đọc lúc thấy lúc hụt số còn trong ô thì không bao giờ được hai lần
        sạch liền nhau → chặn. Không có mốc / không đọc được / cách đọc khác mốc → coi là CHƯA sạch (không gõ)."""
        if not self._otp_blank:
            return False
        streak = 0
        for _ in range(self.OTP_CLEAN_READS):
            stepexec.settle(self.nav, self.abort, cap=2.0)
            got = self._box_digits()
            if got is None:
                return False
            mode, seen = got
            clean = mode in self._otp_blank and not (seen - self._otp_blank[mode])
            streak = streak + 1 if clean else 0
            if streak >= 2:
                return True
        return False

    def _enter_otp(self, vars: dict, dirty: bool = False):
        """Gõ mã OTP (các bước «Nhập OTP») rồi chờ kết quả. Mã gõ HỤT — gõ xong mà trang vẫn đứng ở màn nhập mã, không hiện thêm lời nào
        (thiếu một số: trang không nhận), hoặc bước gõ báo lỗi giữa chừng mà game không trả lời gì — thì dọn ô và gõ lại CHÍNH mã đó
        (OTP_RETYPE lần) thay vì bỏ đơn: gõ lại cùng một mã không tốn lượt nào của khách. `dirty`: ô mã có thể còn số của lần trước.
        Trả (kết_quả, luật, None) — kết_quả: «otp_expired» (trang báo phiên nhập mã đã hết hạn → bên gọi đăng nhập lại lấy mã mới) |
        «otp_len» (mã không đủ / thừa số so với hàng ô của trang — chưa gõ gì) | «login_refused» (chỉ khi web nạp có tính năng đó) | «otp_wrong» | «login_fail» | «login_success» | «retry» (trang không nhận mã, hoặc game trả
        lời bằng câu tool không nhận ra → xin khách mã mới) | None (không còn ở màn nhập mã mà cũng không nhận ra màn hình) — hoặc
        (None, None, Outcome) khi phải dừng đơn."""
        why, left = "", self.OTP_FILL_MAX
        for n in range(self.OTP_RETYPE + 1):
            if n and left <= 0:
                break
            if n:
                self._say("Mã OTP chưa được nhận (%s) — dọn ô, gõ lại mã đó" % why, "warn")
            self._otp_by = time.time() + left
            ok, why, before = self._otp_phase(vars, clear=bool(n) or dirty)
            left = self._otp_by - time.time()
            if why == "otp_len":
                return "otp_len", None, None
            if self._otp_sent is False:                  # đã NHÌN thấy ô chưa đủ và chưa Enter: không có gì để chờ game trả lời
                continue
            if not ok and before is None:                # hỏng TRƯỚC khi gõ được mã (không tới được ô mã): chưa có gì được gửi đi
                gone = self._otp_gone() or (self._otp_struct and self._web_look()[2] in ("", "form", "404"))     # (trang KONAMI không còn ô mã)
                if gone:                                 # …vì trang nhập mã đã hết phiên từ trước → đăng nhập lại lấy mã mới (không phải lỗi máy)
                    return "otp_expired", (gone if isinstance(gone, dict) else None), None
                return None, None, self._finalize("Lỗi bước nhập OTP: " + why, fault=True)
            # Bước gõ báo lỗi nhưng mã CÓ THỂ đã được gửi đi (vd board không trả lời đúng lúc nhấn Enter) → vẫn chờ game trả lời như thường
            # TRƯỚC khi nghĩ tới gõ lại: mã game đã báo sai / đã nhận thì gõ lại là vô ích.
            # (hàng ô biến mất, tool không nhấn Enter: chỉ chờ một quãng ngắn phòng khi trang đã TỰ gửi mã ở số cuối)
            w, rule, answered = self._otp_result(before, min(self.OTP_HELD_WAIT, self.login_wait) if self._otp_held else self.login_wait, str(vars.get("otp") or ""))
            if w is not None:
                return w, rule, None
            # Còn ở trang nhập mã? (_otp_here: nhận ra cả khi trang đang cuộn, tiêu đề khuất — vd mã thiếu số, trình duyệt hiện bong bóng
            # «Fill out this field», mã CHƯA được gửi đi: phải đi tiếp nhánh gõ lại / xin mã mới, không phải «không xác định được kết quả».)
            if not self._otp_here() and not (self._otp_struct and self._otp_restore()):
                if self._otp_struct and self._web_look()[2] is not None:
                    # vẫn trên tấm web KONAMI mà không còn ô mã nào (kể cả sau khi kéo về đầu trang): trang hết phiên / trang lỗi bản không phải tiếng
                    # Anh — câu của nó không đọc được. Không nhập mã vào đâu được nữa → đường «phiên nhập mã đã hết» sẵn có (đăng nhập lại lấy mã mới)
                    self._say("Trang KONAMI không phải tiếng Anh: không còn ô nhập mã sau khi gửi mã → coi như phiên nhập mã đã hết", "warn")
                    return "otp_expired", None, None
                if not ok:
                    return None, None, self._finalize("Lỗi bước nhập OTP: " + why, fault=True)
                return None, None, None
            if answered and not self._otp_held:
                # Trang hiện THÊM LỜI gì đó (không chỉ đổi số trong ô): game ĐÃ nhận mã và trả lời bằng câu tool không nhận ra → KHÔNG gõ lại mã
                # đó — xin khách mã mới.
                return "retry", None, None
            why = why if self._otp_held else ("bước gõ lỗi: " + why) if not ok else "gõ xong %d giây trang vẫn ở màn nhập mã, không báo gì" % self.login_wait
        if self._otp_sent is False or self._otp_held:
            # mã khách đưa CHƯA HỀ được gửi: xin mã khác cũng gõ không vào, mà khách thì bị báo oan → lỗi MÁY
            gone = self._otp_gone()
            if gone:
                return "otp_expired", gone, None
            return None, None, self._finalize("Không nhập được mã OTP: %s — mã CHƯA được gửi đi (không phải do khách nhập sai), kiểm tra bàn phím / Bluetooth của máy" % why,
                                              fault=True)
        return "retry", None, None

    def _otp_phase(self, vars: dict, clear: bool):
        """Chạy các bước «Nhập OTP», tách ở bước gõ {{otp}}: các bước đứng trước (chờ trang, bấm vào ô mã) → chụp LỜI trên trang làm MỐC →
        gõ mã + các bước sau. Mốc lấy lúc ô mã đã có con trỏ: thứ hiện ra khi bấm vào ô (thanh gợi ý, nút «Xong» của bàn phím) nằm sẵn trong
        mốc, không bị tính nhầm là «game trả lời» (xem _otp_result); mốc cũng là thứ nhận ra trang nhập mã khi nó đang cuộn (_otp_here).
        `clear` (gõ LẠI / ô có thể còn số cũ của lần gõ trước trên CÙNG trang):
        - kịch bản có bước đứng trước bước gõ (đặt con trỏ vào ô mã — eFootball: chờ tiêu đề, bấm ô theo toạ độ): đưa trang về ĐÚNG như lần
          đầu (_otp_restore: đóng bàn phím, cuộn lên đầu) rồi mới chạy lại các bước đó, xong dọn sạch các ô (_clear_otp, có Tab qua các ô
          khi trang kiểu «mỗi số một ô») ngay trước bước gõ. Không đưa về được → KHÔNG chạy bước, không xoá / gõ gì (chạy lại bước chờ tiêu đề / bấm toạ độ lên trang đang cuộn là bấm
          vào thanh phụ bàn phím — đơn A 2026-12-21);
        - kịch bản chỉ có bước gõ: không có bước nào đặt lại con trỏ → không đóng bàn phím; con trỏ còn ở ô vừa gõ → xoá lùi tại chỗ.
        Dọn xong NHÌN LẠI (_otp_clean): còn cụm chữ số nào ngoài chữ số in sẵn trên trang lúc ô trống → không gõ (không gửi mã lẫn số cũ).
        Mốc «game trả lời» (`before`) cố ý chụp TRƯỚC khi gõ: chữ mới hiện ra lúc gõ (trang cuộn) bị tính nhầm là «game trả lời» thì chỉ dẫn
        tới xin khách mã mới (không gõ lại); chụp SAU khi gõ thì trang tự gửi mã ở số cuối mà trả lời bằng câu lạ sẽ lọt vào mốc → tool gõ
        lại đúng mã game đã nhận — thêm một vòng chờ vô ích cho khách.
        Phím xoá lùi / gõ chỉ được gửi khi CHẮC màn hình là trang nhập mã (_otp_here). Trả (ok, lý do, mốc) — mốc None: chưa tới được bước
        gõ mã (chưa gõ gì), hoặc không đọc được màn hình."""
        steps = self.steps.get("otp") or []
        k = next((i for i, st in enumerate(steps) if st.get("type") == "type" and stepexec.uses_var(st.get("text"), "otp")), 0)

        def stop(why):
            self._say("%s: %s" % (PHASE_LABEL["otp"], why), "bad")
            return False, why, None
        self._otp_sent, self._otp_held, self._otp_quiet, blank = None, False, 0, False
        if not clear:
            self._otp_row = False
            self._otp_len, self._otp_blank = 0, None  # lần gõ đầu trên trang nhập mã này: các ô còn trống (mốc «ô sạch» đọc lại bên dưới)
        elif k:
            if not self._otp_restore():
                return stop("không đưa được trang nhập mã về như lúc đầu (đóng bàn phím, cuộn lên đầu trang cho tới khi thấy chữ của luật "
                            "«need_otp») — không chạy lại các bước, không xoá / gõ gì khi chưa chắc màn hình")
        elif not self._otp_here():
            return stop("màn hình không còn ở trang nhập mã — không xoá / gõ lại mã")
        elif not self._clear_otp():
            return stop("không dọn được ô mã (board không nhận phím xoá lùi, hoặc hết giờ) — không gõ mã mới đè lên số cũ")
        elif not self._otp_wiped():
            return stop("dọn xong mà các ô mã vẫn còn số (hoặc không đọc được màn hình để chắc) — không gõ mã mới đè lên số cũ")
        # bước gõ {{otp}} (k) — gõ TỪNG ký tự (`gap` > 0) là dấu hiệu trang «mỗi số một ô» (stepexec._type_once, SETUP.md): chỉ khi đó mới
        # Tab qua các ô lúc dọn (trang một ô nhập thì Tab đưa con trỏ RA khỏi ô)
        typing = steps[k] if k < len(steps) and steps[k].get("type") == "type" and stepexec.uses_var(steps[k].get("text"), "otp") else None
        try:
            per_char = typing is not None and float(typing.get("gap") or 0) > 0
        except (TypeError, ValueError):
            per_char = False
        stepexec.watch_phase(self.nav, PHASE_LABEL["otp"], len(steps))
        ok, why, idx, before = True, "", None, None
        if k:
            lead = steps[:k]
            if self._otp_struct:
                # Trang nhận theo cấu trúc: các bước chờ / kiểm chữ («Two-Step Verification») không đọc được ở đây → thay bằng «còn thấy hàng ô mã»; bước
                # bấm toạ độ (đo trên bố cục tiếng Anh) → bấm vào Ô ĐẦU dò được. Bước khác giữ nguyên.
                stepexec.park(self.nav)
                txt, img, kind = self._web_look()
                boxes = otp_boxes(img) if kind == "otp" else []
                if not boxes:
                    return stop("không còn thấy hàng ô mã trên trang nhập mã — không bấm / gõ gì")
                lead = [dict(st, x=boxes[0][0], y=boxes[0][1]) if st.get("type") == "tap" else st for st in lead
                        if st.get("type") not in ("wait_text", "assert_text")]
            ok, why, idx, _ = stepexec.run_steps(self.nav, lead, vars, self.abort)
        if ok and clear and k:
            # trang vừa được đưa về như lúc đầu (luật «need_otp» khớp) và các bước đặt con trỏ vào ô mã đã chạy: còn ở trang mã thì dọn SẠCH các ô.
            # Số ô cần dọn do thứ ĐÃ gõ vào trang này quyết định (mã dài nhất đã gõ; pool có khai số chữ số thì không quá số đó = số ô thật),
            # KHÔNG theo mã sắp gõ: mã 1 «999999» sai rồi mã 2 «12345» mà chỉ dọn 5 ô thì ô 6 còn «9» → KONAMI nhận «123459».
            # Web chưa khai số chữ số mà mã trước dài hơn số ô thật → Tab có thể ra khỏi dãy ô: các ô không sạch → bị chặn ở _otp_clean.
            if not self._otp_here():
                return stop("sau các bước bấm vào ô mã, màn hình không còn là trang nhập mã — không xoá / gõ gì")
            boxes = min(self._otp_len, self.otp_digits) if self.otp_digits else self._otp_len
            if not self._clear_otp(max(0, boxes - 1) if per_char else 0):
                return stop("không dọn được ô mã (board không nhận phím, hoặc hết giờ) — không gõ mã mới đè lên số cũ")
            if not self._otp_wiped():
                return stop("dọn xong mà các ô mã vẫn còn số (hoặc không đọc được màn hình để chắc) — không gõ mã mới đè lên số cũ")
        if ok:
            # Bấm vào ô mã → bàn phím trượt lên, Safari cuộn trang: chờ màn hình ĐỨNG YÊN rồi mới lấy mốc (mốc chụp giữa lúc trang đang cuộn
            # thì so sau khi gõ sẽ lệch — vừa tính nhầm «game trả lời», vừa không nhận ra trang mã). Con trỏ cất ra góc trước khi đọc (vừa
            # bấm vào ô mã — đè lên chữ / số).
            stepexec.settle(self.nav, self.abort, cap=2.0)
            txt = self._screen(park=True)
            before = set(re.sub(r"\d+", " ", txt).split()) if txt is not None else None
            if before is not None:
                self._otp_mark = before
            if not clear:
                # lần gõ đầu trên trang này: các ô còn TRỐNG — nhớ chữ số in sẵn trên trang làm mốc «ô sạch» (_otp_clean), đọc bằng CÙNG hàm
                # với lần kiểm (KHÔNG gộp bản đọc cả màn hình `txt` ở trên: nó còn thanh trạng thái / cách lọc khác — vd pin «9» trong `txt`
                # từng che đúng số «9» còn trong ô → KONAMI nhận «654329»)
                self._otp_blank = self._otp_blank_read()
            code = str(vars.get("otp") or "")
            look = self._box_look(read=False) if typing is not None else None
            if look is not None:
                if not re.fullmatch(r"[0-9]{%d}" % len(look[1]), code):
                    return False, "otp_len", before      # mã khách đưa không khớp số ô: gõ vào thì trang không gửi được, hoặc gửi một mã bị cắt
                if any(look[2]) and not self._otp_wiped():
                    return stop("các ô mã có số ngay trước khi gõ mà không dọn được — không gõ mã mới đè lên")
                blank = True
            self._otp_len = max(self._otp_len, len(code))
            if typing is not None:
                self._otp_red = look is None or boxes_red(*look[:2])      # (xét lại ngay trước Enter; hàng ô bị che sau khi gõ thì giá trị này là của ĐÚNG mã đang nhập)
            # lời «mã sai» của mã trước còn trên trang? Ba bằng chứng độc lập (bộ đọc chữ có thể hụt một lần): chữ trước khi gõ, viền ô đỏ, chữ trước khi Enter
            self._otp_stale = clear and txt is None or bool(match_rule(txt or "", self.rules, "otp_wrong")) or look is not None and boxes_red(*look[:2])
            n_type = 1 if typing is not None else len(steps) - k
            ok, why, idx, _ = stepexec.run_steps(self.nav, steps[k:k + n_type], vars, self.abort)
            idx = (idx or 0) + k
            if typing is not None and self._otp_row:
                full, note = self._otp_fill(code, ok, blank)
                ok, why = bool(full), note if ok or full else "%s; %s" % (why, note)
                if full is False:
                    self._otp_sent = False
                self._otp_held = full is None
            if ok and typing is not None:
                # Mốc nhận diện trang (_otp_here) lấy NGAY SAU khi gõ, trước Enter: đúng trạng thái sẽ gặp lại khi trang không gửi mã đi /
                # báo mã sai (bàn phím còn mở, trang cuộn — đo thật 2026-12-21). `before` (trước khi gõ) vẫn là mốc của «game trả lời».
                stepexec.settle(self.nav, self.abort, cap=2.0)
                after = self._screen()
                if after is not None:
                    self._otp_mark = set(re.sub(r"\d+", " ", after).split())
                    self._otp_stale = self._otp_stale or bool(match_rule(after, self.rules, "otp_wrong"))
                if self._otp_struct:
                    _, img, kind = self._web_look()
                    self._otp_red = kind != "otp" or boxes_red(img, otp_boxes(img))      # không nhìn được lúc này → không tin viền đỏ về sau
                rest = steps[k + n_type:]
                ok, why, idx, _ = stepexec.run_steps(self.nav, rest, vars, self.abort)
                # đã gửi = tới đây mọi ô đã đủ (trang không có hàng ô: không nhìn được, chỉ biết đã gõ) và bước nhấn Enter / bấm nút gửi đã xong
                submit = next((i for i, st in enumerate(rest) if st.get("type") in ("key", "tap", "tap_text", "tap_image")), len(rest))
                self._otp_sent = True if ok or (idx or 0) > submit else None
                self._otp_enter = str(rest[submit].get("name") or "") if submit < len(rest) and rest[submit].get("type") == "key" else ""
                idx = (idx or 0) + k + n_type
        if not ok:
            self._say("%s: lỗi ở bước %d — %s" % (PHASE_LABEL["otp"], (idx or 0) + 1, why), "bad")
        return ok, why, before


# ====================== sổ cục bộ (chống mua trùng khi tool khởi động lại) ======================
# CHỦ SỔ: sổ còn ghi «đang mua» mà máy không chạy ở tiến trình NÀY chỉ có nghĩa «app chết giữa lúc mua» khi chắc chắn không tiến trình nào khác đang chạy trên cùng thư mục dữ
# liệu. Chứng cứ = khoá của HỆ ĐIỀU HÀNH trên app/data/orders.lock (như presence.lock): giữ suốt đời tiến trình nhận đơn, tiến trình chết kiểu gì cũng tự nhả — tệp còn
# nằm lại không khoá ai. Khoá tính theo từng lần mở tệp nên một tiến trình giữ MỘT lần cho mỗi thư mục (_OWNED), mọi Journal trong tiến trình dùng chung.
OWNER = "orders.lock"
OWNER_AT = 1 << 20           # Windows: khoá một byte ở XA cuối tệp (tệp luôn rỗng) — khoá byte 0 thì không ai đọc / chép được tệp này, kéo theo việc chép cả app/data lúc app mở hỏng
_OWNED, _TURN, _OWN = {}, {}, threading.RLock()      # thư mục → tệp đang khoá: giữ lâu dài / chỉ trong một lần ghi


class NotOwner(store.DataBusy):
    """Tiến trình khác đang làm chủ sổ đơn → tiến trình này không được ghi (bên gọi xử lý như mọi lần sổ không ghi được)."""


def _grab(path, tries=5):
    """Khoá tệp `path`; None = tiến trình khác đang giữ. Không tạo / mở được tệp → ném OSError."""
    for k in range(tries):
        f = open(path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(OWNER_AT)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            f.close()
        if k + 1 < tries:
            time.sleep(0.02)                         # (có thể chỉ là một lần ghi / một lần hỏi thoáng qua của tiến trình khác)
    return None


def _ungrab(f):
    """Nhả khoá rồi đóng tệp (chỉ đóng thì Windows nhả lúc nào tuỳ nó)."""
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(OWNER_AT)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    f.close()


class Journal:
    """Ghi lại đơn mỗi máy đang giữ + đã tới giai đoạn nào, BỀN qua lần khởi động lại.

    state[máy] = {job, ref, run, phase: claimed|purchasing|finished, outcome, delivered, touched: [job…], at}
    - Tool chết SAU khi đã chạm luồng mua (phase=purchasing) → lần sau gặp lại đơn đó phải báo
      `review`, tuyệt đối không chạy lại từ đầu (tránh mua 2 lần).
    - Đã có kết quả mà chưa gửi được (mất mạng) → lần sau gửi lại đúng kết quả đó (kèm `run` — lần chạy của lời báo).
    - `run` (lần chạy của job, web có «chờ khách»; không có = 1): «đơn này của máy» là CÙNG job VÀ cùng lần chạy — job khách cho chạy lại là
      lần chạy MỚI, được chạy (đơn tạm dừng chờ khách chưa bao giờ chạm bước mua).
    - `touched`: mã các job máy đã từng bắt đầu mua (cờ MỘT CHIỀU, không bị phase ghi đè) — job đã chạm bước mua ở BẤT KỲ lần chạy nào thì
      không bao giờ được chạy lại (xem `touched_job`).
    Kèm file .jsonl ghi lịch sử mọi đơn để người vận hành đối soát.
    """
    TOUCHED_KEEP = 300            # số mã job «đã chạm bước mua» giữ lại cho mỗi máy

    def __init__(self, directory: str):
        self.dir = directory
        self.state_file = os.path.join(directory, "api_state.json")
        self.log_file = os.path.join(directory, "api_journal.jsonl")
        self.lock = threading.Lock()
        self._alerts = []             # (máy, lời) sổ hỏng vừa gặp, chờ báo sau khi nhả khoá
        self.broken = {}              # máy → lời: máy vừa gặp + cất sổ hỏng, vòng nhận đơn của nó phải dừng giữ (take_broken)
        self.unsure_file = os.path.join(directory, self.UNSURE)
        # () → {máy: {udid, port, live, busy}}: các máy bộ chạy đang nhớ — Runner._machines_now (gắn vào; chỉ đọc bộ nhớ, không xin khoá)
        self.memory = None
        self._foreign_at = (0.0, False)
        self.own_error = ""           # lần xin khoá chủ sổ gần nhất không tạo / mở được TỆP khoá: lỗi gì ("" = mở được, dù khoá có đang ở tay tiến trình khác)

    # ---------- chủ sổ ----------
    def _own_key(self):
        return os.path.normcase(os.path.abspath(self.dir))

    def own(self) -> bool:
        """Làm CHỦ sổ tới khi tiến trình tắt (gọi lại được). False = tiến trình khác đang là chủ, hoặc không tạo được tệp khoá (không chứng minh được thì không phải chủ)."""
        key = self._own_key()
        if key in _OWNED:
            self.own_error = ""
            return True
        with _OWN:
            if key in _OWNED:
                self.own_error = ""
                return True
            try:
                os.makedirs(self.dir, exist_ok=True)
                f = _TURN.get(key) or _grab(os.path.join(self.dir, OWNER))
            except OSError as e:
                self.own_error = store.err_text(e)
                return False
            self.own_error = ""
            if f is None:
                return False
            _OWNED[key] = f
            return True

    def disown(self):
        """Thôi làm chủ (bài thử dọn thư mục tạm; app thật thì để hệ điều hành tự nhả lúc tiến trình tắt)."""
        with _OWN:
            f = _OWNED.pop(self._own_key(), None)
            if f is not None:
                _ungrab(f)

    def foreign(self) -> bool:
        """Tiến trình KHÁC đang làm chủ sổ? (chỉ hỏi — nhớ 2 giây vì giao diện hỏi liên tục; không bao giờ đứng chờ luồng khác: bên gọi có thể đang giữ Runner.lock)"""
        if self._own_key() in _OWNED:
            return False
        at, was = self._foreign_at
        if (time.monotonic() - at > 2.0 or not at) and _OWN.acquire(blocking=False):
            try:
                with self._turn():
                    was = False
            except NotOwner:
                was = True
            except OSError:
                was = False                          # (không tạo được tệp khoá: không biết là có ai — nơi GHI vẫn từ chối)
            finally:
                _OWN.release()
            self._foreign_at = (time.monotonic(), was)
        return was

    @contextlib.contextmanager
    def _turn(self):
        """Giữ khoá chủ sổ trong lúc làm một lần đọc-sửa-ghi (đã là chủ thì không phải làm gì; lồng nhau được)."""
        key = self._own_key()
        if key in _OWNED:
            yield
            return
        with _OWN:
            if key in _OWNED or key in _TURN:
                yield
                return
            path = os.path.join(self.dir, OWNER)
            try:
                os.makedirs(self.dir, exist_ok=True)
                f = _grab(path)
            except OSError as e:
                self.own_error = store.err_text(e)
                raise store.DataBusy("không tạo được tệp khoá «%s» (%s)" % (store.shown(path), self.own_error)) from e
            self.own_error = ""
            if f is None:
                raise NotOwner("một cửa sổ / tiến trình khác của app đang làm chủ sổ đơn «%s» — cửa sổ này chỉ xem" % store.shown(self.state_file))
            _TURN[key] = f
            try:
                yield
            finally:
                _TURN.pop(key, None)
                if _OWNED.get(key) is not f:         # (vừa được own() nhận luôn thì giữ tiếp)
                    _ungrab(f)

    def _read(self, patient=False) -> dict:
        """Cả sổ (bên gọi giữ khoá). CHƯA có tệp = chưa từng có đơn ({}). Bị giữ → store.DataBusy; hỏng / sai dạng → store.DataCorrupt — không bao giờ
        «không có gì»: máy còn đơn dở mà tưởng không có là nhận đơn khác đè lên. `patient`: xem store.read_bytes."""
        try:
            d = store.read_json(self.state_file, patient)
        except FileNotFoundError:
            return {}
        if not self._shape_ok(d):
            raise store.corrupt(self.state_file, "sai dạng")
        return d

    def get(self, device: str):
        """Mục của máy; None = sổ không có mục nào cho máy. Không đọc được → ném (xem _read); không cất tệp hỏng (luồng nhận đơn: settle_corrupt)."""
        with self.lock:
            return self._read(patient=True).get(device)

    def peek(self, device: str):
        """Như get() nhưng không chờ lâu khi tệp vừa bị giữ — cho nơi chỉ HỎI (luồng tự báo gateway, giao diện)."""
        with self.lock:
            return self._read().get(device)

    CORRUPT = store.CORRUPT       # sổ hỏng được đổi tên thành api_state.json.corrupt-<thời điểm> (giữ bằng chứng, không xoá)
    # (máy, lời) → None: báo to khi sổ đơn hỏng (Runner gắn vào: nhật ký máy + báo admin). Không gắn = chỉ ghi lịch sử .jsonl.
    on_corrupt = None

    @staticmethod
    def _shape_ok(d) -> bool:
        """Sổ đúng dạng: dict máy → dict; `touched` (nếu có) là danh sách. Sai dạng thì ghi đè lên là mất dữ liệu (vd `touched` là chuỗi «77» →
        mark_purchasing tách thành từng ký tự)."""
        return isinstance(d, dict) and all(isinstance(v, dict) and isinstance(v.get("touched", []), list) for v in d.values())

    def _load_for_write(self, device: str) -> dict:
        """Đọc sổ để GHI (bên gọi đang giữ khoá). Chưa có tệp → {}. Tệp HỎNG / sai dạng → ĐỔI TÊN thành <tệp>.corrupt-<thời điểm> (giữ bằng
        chứng: touched_job vẫn xét các job nhắc tới trong đó), báo to, RỒI mới bắt đầu sổ mới. Không đọc được vì lỗi khác (tệp bị khoá, quyền…)
        hoặc không đổi tên được → NÉM LỖI: tuyệt đối không ghi đè lên sổ cũ (trước đây: ghi đè bằng sổ mới → mất danh sách «đã chạm bước mua»)."""
        try:
            d = store.read_json(self.state_file, patient=True)
        except FileNotFoundError:
            return {}
        except store.DataCorrupt as e:
            why = "không đọc được — %s" % str(e)[:80]
        else:
            if self._shape_ok(d):
                return d
            why = "sai dạng"
        dst = store.aside_name(self.state_file)
        unsure, mine = self._mark_unsure(device, os.path.basename(dst))      # dấu nằm trên đĩa RỒI mới đổi tên sổ; không ghi được → ném, sổ hỏng còn nguyên chỗ cũ
        self._quarantine(dst)
        msg = ("Sổ đơn của tool bị HỎNG (%s) — đã đổi tên thành «%s» (giữ nguyên để đối soát) và bắt đầu sổ mới. Job nào nhắc tới trong tệp "
               "đó bị coi là ĐÃ chạm bước mua (không chạy lại). Kiểm tra đơn dở của các máy ở web nạp; xử lý xong thì chuyển tệp đó ra khỏi thư mục."
               % (why, os.path.basename(dst)))
        if unsure:
            msg += (" CHƯA RÕ có đang giữ đơn của khách không, đã bị chặn: %s — kiểm tra từng máy rồi bấm «Đã kiểm tra xong», hoặc chạy kịch bản nhận đơn trên "
                    "máy đó để tool hỏi web nạp." % unsure)
        self._record({"event": "journal_corrupt", "device": device, "file": os.path.basename(dst), "why": why})
        self._alerts.append((device, msg))       # báo SAU khi nhả khoá (xem _raise_alerts) — bên nhận có thể đọc lại sổ
        self.broken[device] = "sổ đơn của tool bị HỎNG — đã cất thành «%s»; đối soát đơn dở của máy ở web nạp" % "», «".join(mine)
        return {}

    def settle_corrupt(self, device: str):
        """Máy nhận đơn gặp sổ HỎNG lúc đọc: cất tệp hỏng + báo to như lúc ghi (_load_for_write). Trả lời báo để máy đó DỪNG GIỮ, hoặc None nếu sổ
        đọc lại được. Chỉ luồng nhận đơn gọi: lời HỎI của giao diện chỉ ném lỗi — cất đi ở đó thì không máy nào còn biết mà dừng."""
        try:
            with self._turn(), self.lock:
                self._load_for_write(device)
        finally:
            self._raise_alerts()
        return self.broken.get(device)

    def take_broken(self, device: str):
        """GỠ lời «sổ hỏng, đã cất» mà máy này là bên gặp ĐẦU TIÊN (kể cả lúc đang ghi giữa đơn); None = không có. Chỉ gọi khi máy đã thật sự dừng giữ
        (Runner._run_api.halt): gỡ sớm hơn mà rồi không dừng được là máy nhận đơn kế tiếp khi chưa ai đối soát."""
        return self.broken.pop(device, None)

    def _raise_alerts(self):
        """Báo to các lần sổ hỏng vừa gặp (gọi SAU khi nhả khoá)."""
        while True:
            try:
                device, msg = self._alerts.pop(0)        # (nhiều máy dùng chung một sổ: list.pop là nguyên tử)
            except IndexError:
                return
            cb = self.on_corrupt
            if cb is None:
                continue
            try:
                cb(device, msg)
            except Exception:
                pass

    def _quarantine(self, dst=None) -> str:
        """Đổi tên tệp sổ hỏng thành <tệp>.corrupt-<thời điểm>[-n] (không trùng tệp nào đã có). Lỗi → ném ra (bên gọi KHÔNG ghi sổ mới)."""
        return store.set_aside(self.state_file, dst)

    # ---------- máy «CHƯA RÕ» (api_unsure.json) ----------
    # Sổ là MỘT tệp cho mọi máy: một máy cất sổ hỏng đi thì bản ghi của các máy KHÁC mất theo (đơn treo, đơn mua dở, kết quả chưa gửi). Máy nào không tự
    # biết trạng thái của mình lúc đó là «chưa rõ»: bị chặn như đang giữ đơn khách tới khi người vận hành xác nhận / web nạp trả lời (Runner).
    #   {"files": [mọi tệp đã cất từ lúc có dấu, mới nhất cuối], "at": giờ, "all": bool, "clear": [máy đã rõ — chỉ dùng khi all],
    #    "machines": {máy: {"live", "udid", "port", "files": [các tệp có thể còn bản ghi của máy này]}}}
    # `all`: lúc cất không đọc được danh sách máy → MỌI tên đều chưa rõ trừ `clear`. `live`: máy đang chạy vòng nhận đơn lúc cất — nó biết việc của nó; chỉ
    # thành chưa rõ nếu dừng / tắt app mà chưa ghi được mục nào của mình vào sổ mới.
    # Dấu nằm ở TỆP RIÊNG, ghi TRƯỚC khi đổi tên sổ: không có khe «cất rồi mà chưa có dấu», sổ mới hỏng nữa cũng không mất dấu, và sổ đơn không có mục lạ
    # nào để bản tool cũ hiểu nhầm. Tệp hỏng → mọi máy chưa rõ; bị giữ → ném (bên gọi coi như không đọc được sổ).
    UNSURE = "api_unsure.json"

    def read_unsure(self, patient=False):
        """Dấu «chưa rõ» (bên gọi giữ khoá), None = không có. Bị giữ → store.DataBusy; hỏng / sai dạng → dấu «mọi máy»."""
        try:
            m = store.read_json(self.unsure_file, patient)
        except FileNotFoundError:
            return None
        except store.DataCorrupt:
            m = None
        if not (isinstance(m, dict) and isinstance(m.get("all"), bool) and isinstance(m.get("clear"), list) and isinstance(m.get("files"), list)
                and isinstance(m.get("machines"), dict) and all(isinstance(v, dict) for v in m["machines"].values())):
            return {"files": [os.path.basename(p) for p in self._quarantined()], "at": None, "all": True, "clear": [], "machines": {}, "bad": True}
        # giờ chỉ để NÓI trong lời báo: số vô lý (đồng hồ sai, tệp sửa tay) → coi như không ghi, không được làm hỏng cổng chặn / nút gỡ
        at = m.get("at")
        good = isinstance(at, (int, float)) and not isinstance(at, bool) and 0 < at < 4e9
        return dict(m, at=at if good else None, machines={n: dict(v, live=v.get("live") is True) for n, v in m["machines"].items()})

    @staticmethod
    def aside_files(mark, name) -> list:
        """Tên MỌI tệp sổ hỏng đã cất có thể còn bản ghi của máy `name` (cũ trước). Sổ hỏng nhiều lần thì đơn của máy thường nằm ở tệp ĐẦU chứ không phải tệp
        mới nhất. Dấu không ghi riêng cho máy → mọi tệp trong dấu."""
        own = (mark["machines"].get(name) or {}).get("files")
        return [str(x) for x in (own if isinstance(own, list) and own else mark["files"])]

    @staticmethod
    def unsure_in(mark, book, name) -> bool:
        """Máy `name` có chưa rõ không, theo dấu `mark` (read_unsure) + sổ `book`. Không xét máy có đang chạy hay không."""
        if mark is None:
            return False
        t = mark["machines"].get(name)
        if t is None:
            return mark["all"] and name not in mark["clear"]
        return not t.get("live") or name not in book

    def _put_unsure(self, m):
        """Ghi dấu xuống đĩa; không còn máy nào → xoá tệp. Lỗi → ném (dấu cũ còn nguyên)."""
        if m["all"] or m["machines"]:
            return store.write_json(self.unsure_file, {k: m[k] for k in ("files", "at", "all", "clear", "machines")})
        store.remove(self.unsure_file)

    def _mark_unsure(self, device, file) -> tuple:
        """Ghi dấu cho mọi máy đã biết, gộp với dấu còn sót của lần trước. Kể cả `device` (máy gặp sổ hỏng, như máy đang chạy: `live`) — nó dừng giữ trong bộ
        nhớ (take_broken) nhưng mở lại app là hết, mà bản ghi của chính nó cũng nằm trong sổ hỏng. Trả (lời kể các máy KHÁC bị chặn — "" = không máy nào,
        các tệp có thể còn bản ghi của `device`).
        Đang giữ khoá sổ nên chỉ đọc thẳng tệp danh sách máy, không gọi hàm nào có khoá."""
        old = self.read_unsure(patient=True) or {"files": [], "all": False, "clear": [], "machines": {}}
        rows = {n: dict(v) for n, v in (self.memory() if self.memory else {}).items()}
        try:
            devs = store.read_json(os.path.join(self.dir, "devices.json"), patient=True)
            known = isinstance(devs, list) and all(isinstance(d, dict) and d.get("name") for d in devs)
        except FileNotFoundError:
            devs, known = [], True
        except store.DataError:
            known = False
        if known:
            # tên trong bộ nhớ mà không còn trong danh sách máy, không đang chạy / giữ = tên CŨ (máy đã đổi tên / bị xoá): ghi vào dấu là khoá oan máy thật
            # đang dùng iPhone đó. iPhone + cổng của lần chạy đã xong cũng là chuyện cũ → theo danh sách máy
            assigned = {str(d["name"]): d.get("udid") for d in devs}
            rows = {n: v for n, v in rows.items() if v.get("busy")}
            for n, udid in assigned.items():
                v = rows.setdefault(n, {})
                v["udid"] = v.get("udid") or udid
        rows.setdefault(device, {})["live"] = True
        machines = {}
        for n in {**old["machines"], **rows}:
            was, now = old["machines"].get(n), rows.get(n) or {}
            stuck = was is not None and not was.get("live")          # còn chưa rõ từ lần trước → vẫn chưa rõ, dù đang chạy / là máy gặp sổ hỏng lần này
            olds = self.aside_files(old, n) if was is not None or (old["all"] and n not in old["clear"]) else []      # còn chưa rõ từ trước → các tệp trước vẫn là của nó
            was = was or {}
            machines[n] = {"live": bool(now.get("live")) and not stuck, "udid": now.get("udid") or was.get("udid"), "port": now.get("port") or was.get("port"), "files": olds + [file]}
        mark = {"files": [str(x) for x in old["files"]] + [file], "at": time.time(), "all": old["all"] or not known,
                "clear": [], "machines": machines}               # (máy từng được xác nhận «đã rõ» cũng có thể vừa mất bản ghi mới)
        self._put_unsure(mark)
        stuck = sorted(n for n, v in machines.items() if not v["live"])
        return ("mọi máy (không đọc được danh sách máy)" if mark["all"] else ", ".join(stuck)), machines[device]["files"]

    def _marked(self) -> bool:
        """Có dấu «chưa rõ» nào không (không có thì các hàm dưới không ghi gì → không cần là chủ sổ)."""
        with self.lock:
            return self.read_unsure(patient=True) is not None

    def clear_unsure(self, name, known=()):
        """Máy `name` đã rõ → gỡ khỏi dấu, BỀN trên đĩa rồi mới trả về; không đọc / ghi được → ném store.DataError (vẫn chưa rõ). `known`: tên mọi máy đang có —
        dấu «mọi máy» hết khi tên nào cũng đã rõ (rỗng = không biết → còn dấu)."""
        if not self._marked():
            return
        with self._turn(), self.lock:
            m = self.read_unsure(patient=True)
            if m is None:
                return
            m["machines"].pop(name, None)
            done = {name}
            try:                                         # dọn luôn các mục `live` đã rõ (sổ mới có mục của chính máy đó)
                book = self._read(patient=True)
                done |= {n for n in m["machines"] if not self.unsure_in(m, book, n)}
            except store.DataError:
                pass
            m["machines"] = {n: t for n, t in m["machines"].items() if n not in done}
            if m["all"]:
                m["clear"] = sorted({str(x) for x in m["clear"]} | done)
                m["all"] = not (known and set(known) <= set(m["clear"]))
            self._put_unsure(m)

    def keep_unsure(self, name):
        """Máy đang chạy lúc cất sổ (`live`) mà không tự biết trạng thái của mình → chưa rõ như máy khác: mục mới của nó trong sổ không còn tự gỡ dấu."""
        if not self._marked():
            return
        with self._turn(), self.lock:
            m = self.read_unsure(patient=True)
            t = m and m["machines"].get(name)
            if t and t.get("live"):
                t["live"] = False
                self._put_unsure(m)

    def rename_unsure(self, old, new):
        """Máy đổi tên → dấu đi theo sang tên mới (gọi lại được)."""
        if not self._marked():
            return
        with self._turn(), self.lock:
            m = self.read_unsure(patient=True)
            if m is None:
                return
            t = m["machines"].pop(old, None)
            if t is not None:
                if not t.get("live") or old not in self._read(patient=True):       # (mục `live` mà sổ mới đã có mục của máy = đã rõ → chỉ bỏ đi)
                    m["machines"][new] = dict(t, live=False)
            elif m["all"] and old in m["clear"] and new not in m["clear"]:
                m["clear"] = [x for x in m["clear"] if x != old] + [new]
            else:
                return
            self._put_unsure(m)

    def _write(self, d: dict):
        store.write_json(self.state_file, d)      # (fsync: phải nằm trên đĩa TRƯỚC khi bấm mua; bị giữ thì thử lại ~1 giây rồi ném)

    def set(self, device: str, **fields):
        try:
            with self._turn(), self.lock:
                d = self._load_for_write(device)
                cur = dict(d.get(device) or {})
                cur.update(fields)
                cur["at"] = time.time()
                d[device] = cur
                self._write(d)
                return cur
        finally:
            self._raise_alerts()

    def set_same(self, device: str, job, run, was=None, **fields) -> bool:
        """Ghi `fields` CHỈ KHI mục của máy vẫn là đúng `job` + lần chạy `run` (`was`: và còn ở đúng `phase` đó); False = mục đã là của đơn khác (không ghi gì). Cho việc làm từ NGOÀI luồng nhận đơn (bộ theo
        dõi máy đã dừng, «Đã kiểm tra xong»): máy có thể vừa được chạy lại và nhận đơn mới. Không đọc / ghi được → ném store.DataError; không cất sổ hỏng."""
        with self._turn(), self.lock:
            d = self._read(patient=True)
            cur = d.get(device) or {}
            if not cur.get("job") or str(cur.get("job")) != str(job) or (run_of(cur.get("run")) or 1) != (run_of(run) or 1) or (was is not None and cur.get("phase") != was):
                return False
            d[device] = dict(cur, **fields)
            self._write(d)
            return True

    @staticmethod
    def nameless(e) -> bool:
        """Mục sổ THIẾU MÃ ĐƠN (bản tool cũ ghi đúng lúc sổ vừa bị cất vì hỏng) → máy có thể đang giữ đơn khách mà không rõ đơn nào; chỉ người gỡ được (free_nameless).
        Mục nói rõ không còn gì — đã xong, đã gửi, không dấu giữ nào — thì không phải: có mã đơn hay không nó cũng không giữ máy. (ops/may-phu đếm cùng luật này.)"""
        if not isinstance(e, dict) or e.get("job"):
            return False
        out = e.get("outcome") or {}
        return not (e.get("phase") == "finished" and e.get("delivered") is True and not (e.get("web_wait") or e.get("human") or e.get("hold"))
                    and isinstance(out, dict) and out.get("result") != "review")

    def free_nameless(self, device: str) -> bool:
        """Người đã kiểm tra xong máy có mục thiếu mã đơn → mục về «không còn gì», BỀN trên đĩa; `touched` (đơn từng tới bước mua) giữ nguyên, nội dung cũ chép sang lịch sử.
        False = mục không còn như vậy (không ghi gì). Không đọc / ghi được → ném store.DataError; không cất sổ hỏng."""
        with self._turn(), self.lock:
            d = self._read(patient=True)
            cur = d.get(device)
            if not self.nameless(cur):
                return False
            d[device] = {"phase": "finished", "outcome": None, "delivered": True, "at": time.time(), "touched": cur.get("touched") or []}
            self._write(d)
            self._record({"event": "nameless_freed", "device": device, "entry": cur})
            return True

    def mark_purchasing(self, device: str, job=None, **fields):
        """Máy BẮT ĐẦU chạm luồng mua của đơn đang giữ: phase=purchasing + ghi mã job vào `touched` (một chiều) — MỘT lần ghi xuống đĩa
        (fsync) TRƯỚC khi bấm mua. `job`: mã job bên gọi đang làm — ghi vào `touched` kể cả khi sổ vừa hỏng (bản ghi của máy mất `job`).
        `fields`: ghi cùng lần đó — `proof` = bằng chứng đã mua (JobFlow._prove) kèm job + run của đơn (bản tool cũ không biết trường này: bỏ qua, và không xoá nó khi nhận đơn
        khác → chỉ tin khi đúng đơn + lần chạy)."""
        try:
            with self._turn(), self.lock:
                d = self._load_for_write(device)
                cur = dict(d.get(device) or {})
                if job is not None and not cur.get("job"):
                    cur["job"] = job
                jid = str(job if job is not None else (cur.get("job") or ""))
                touched = [str(x) for x in (cur.get("touched") or []) if str(x) != jid]
                if jid:
                    touched.append(jid)
                cur.update(fields, phase="purchasing", touched=touched[-self.TOUCHED_KEEP:], at=time.time())
                d[device] = cur
                self._write(d)
                return cur
        finally:
            self._raise_alerts()

    def _quarantined(self) -> list:
        base = os.path.basename(self.state_file) + self.CORRUPT
        try:
            return sorted(os.path.join(self.dir, n) for n in os.listdir(self.dir) if n.startswith(base))
        except FileNotFoundError:
            return []

    ASIDE_SHOWN = 3

    @classmethod
    def few_files(cls, files) -> str:
        """Tên các tệp sổ đã cất cho lời GỬI ĐI (web cắt 500 chữ, tin Telegram cũng có hạn): mới trước, quá ASIDE_SHOWN tệp thì «và N tệp nữa». `files`: cũ trước. Lời hiện
        trong app thì nêu đủ (Runner._aside)."""
        names = [os.path.basename(str(x)) for x in reversed(list(files))]
        more = len(names) - cls.ASIDE_SHOWN
        return "«%s»" % "», «".join(names[:cls.ASIDE_SHOWN]) + (" và %d tệp nữa" % more if more > 0 else "") if names else ""

    def aside_note(self, job) -> str:
        """Lời dặn người đối soát `job` mở (các) tệp sổ hỏng đã cất: tệp có nhắc mã đơn; không tệp nào nhắc (đuôi tệp có thể đã mất) thì mọi tệp. Lời dặn đứng TRƯỚC danh sách
        tệp (few_files). "" = không có tệp nào."""
        with self.lock:
            olds = self._quarantined()
        hits = []
        for path in olds:
            try:
                if self._mentions(store.read_bytes(path).decode("utf-8", "replace"), str(job)):
                    hits.append(path)
            except OSError:
                pass
        if not olds:
            return ""
        return "đối chiếu sổ đơn hỏng đã cất TRƯỚC KHI chốt là «chưa nạp» — %s: %s" % ("có nhắc tới mã đơn này" if hits else "ghi chép có thể đã mất cùng", self.few_files(hits or olds))

    @staticmethod
    def _mentions(text: str, jid: str) -> bool:
        """Mã job `jid` có xuất hiện như một mục riêng trong văn bản (sổ hỏng) không. Bắt THỪA là chiều an toàn (vd «"run": 9» cũng khớp job 9)."""
        return re.search(r"(?<![0-9A-Za-z_.\-])" + re.escape(jid) + r"(?![0-9A-Za-z_.\-])", text) is not None

    def touched_job(self, job) -> bool:
        """Job này đã từng chạm luồng mua trên tool này (ở bất kỳ máy / lần chạy nào)? Đóng an toàn (fail CLOSED): sổ chưa từng có = chưa
        chạm; sổ CÓ mà không đọc được / hỏng / sai dạng → coi như ĐÃ chạm (không chạy lại job — bên gọi báo đối soát), không bao giờ coi
        «không đọc được» là «chưa chạm» (đọc lỏng như get() sẽ trả {} rồi cho chạy lại một job có thể đã mua).
        Sổ hỏng đã cất (<tệp>.corrupt-*, xem _load_for_write): job được NHẮC TỚI trong đó → đã chạm; tệp không đọc được, hoặc không còn dấu vết
        nào của sổ (không có «"job"» lẫn «"touched"» — vd tệp toàn byte 0) → không biết gì → mọi job coi như đã chạm, tới khi người vận hành
        đối soát xong và chuyển tệp đó đi. Lý do cụ thể (để báo cho đúng): touched_why."""
        return self.touched_why(job) is not None

    def touched_why(self, job):
        """Như touched_job nhưng nói VÌ SAO: None = chưa chạm; (True, lời) = sổ đơn GHI job này đã chạm bước mua; (False, lời) = KHÔNG LOẠI TRỪ
        được (sổ hiện tại không đọc được / sai dạng; sổ hỏng đã cất <tệp>.corrupt-* có nhắc tới mã job — có thể chỉ trùng số — hoặc không đọc
        được / không còn dấu vết nào): bên gọi vẫn KHÔNG chạy lại job, nhưng không được nói «đơn này ĐÃ tới bước mua». Lời nêu đúng tên tệp."""
        jid = str(job)
        cur = os.path.basename(self.state_file)
        with self.lock:
            try:
                d = store.read_json(self.state_file, patient=True)
            except FileNotFoundError:
                d = {}
            except (OSError, ValueError) as e:
                return False, "sổ đơn «%s» không đọc được (%s)" % (cur, str(e)[:60] or type(e).__name__)
            olds = self._quarantined()
        if not isinstance(d, dict):
            return False, "sổ đơn «%s» sai dạng" % cur
        for dev, v in d.items():
            if not isinstance(v, dict):
                continue
            t = v.get("touched")
            if t is None:
                continue
            if not isinstance(t, list):       # `touched` không phải danh sách (sổ bị sửa / hỏng) → không chắc → coi như đã chạm
                return False, "sổ đơn «%s» sai dạng (mục «đã chạm bước mua» của máy %s không phải danh sách)" % (cur, dev)
            if jid in [str(x) for x in t]:
                return True, "sổ đơn «%s» ghi đơn này ĐÃ tới bước mua (máy %s)" % (cur, dev)
        for path in olds:
            name = os.path.basename(path)
            try:
                text = store.read_bytes(path).decode("utf-8", "replace")
            except OSError:
                return False, "sổ đơn hỏng đã cất «%s» không đọc được" % name
            if self._mentions(text, jid):
                return False, "sổ đơn hỏng đã cất «%s» có nhắc tới mã đơn này" % name
            if '"job"' not in text and '"touched"' not in text:
                return False, "sổ đơn hỏng đã cất «%s» không còn dấu vết nào đọc được (không biết đơn nào đã tới bước mua)" % name
        return None

    def record(self, **event):
        with self.lock:
            self._record(event)

    def _record(self, event: dict):
        """Ghi một dòng lịch sử (.jsonl) — bên gọi đang giữ khoá."""
        event["t"] = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            os.makedirs(self.dir, exist_ok=True)
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        except OSError:
            pass
