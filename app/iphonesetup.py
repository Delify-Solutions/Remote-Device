"""
iphonesetup.py — CHUẨN BỊ iPhone cho farm (nút «Setup» và «Proxy» ở bảng «iPhone cắm USB»).

«Setup» (bấm MỘT lần) làm lần lượt — một bước hỏng không chặn các bước sau, bước nào không thấy / bấm không ăn thì nhờ AI (khi đã cấu hình):
  1. đổi NGÔN NGỮ máy sang English (ensure_english) — HOÀN TOÀN qua cáp USB: đặt ngôn ngữ (lockdown), tự khởi động lại, chờ máy lên lại,
     mount lại DDI, mở app qua USB để qua màn khoá (máy không mật mã). Không đọc màn hình nên iPhone để tiếng gì cũng làm được. KHÔNG bấm
     bảng «Áp dụng cài đặt này sẽ khởi động lại iPhone» của Cài đặt (đo thật trên iPhone 8: bảng đó bỏ qua cú bấm của con trỏ). Làm TRƯỚC
     các bước còn lại: trước đây làm sau cùng, bước bàn phím hỏng là máy ở nguyên tiếng Việt;
  2. làm rõ con trỏ (pointerfix.make_visible — tương phản, không tự ẩn, viền màu);
  3. bàn phím: XOÁ bàn phím Tiếng Việt (Telex tự ghép dấu vào chữ board gõ: «aa» → «â»); chưa có English thì thêm;
  4. bàn phím phần cứng: tắt tự viết hoa / tự sửa / «.» tắt;
  5. xoá dữ liệu web konami.net của Safari (clear_site_data). KHÔNG đưa được trang đăng nhập KONAMI mở từ game về tiếng Anh: đo thật 2026-12-23,
     xoá xong Safari ra trang tiếng Anh sạch mà tấm web trong game vẫn tiếng Nhật + vẫn nhớ tài khoản cũ — ngôn ngữ trang đi theo TÀI KHOẢN vừa
     chuyển dữ liệu gần nhất, game nhớ. Bộ chạy đơn chạy được cả hai thứ tiếng (jobflow.konami_form).
Vì sao English: RapidOCR đọc tiếng Việt có dấu rất kém (mất «Đ» đầu dòng, dấu cuối), tiếng Nhật / Trung / Hàn còn kém hơn — chữ tiếng Anh
đọc đúng; hộp thoại của iOS và chữ của game đi theo ngôn ngữ máy, mà kịch bản nhận đơn viết bằng chữ tiếng Anh.

«Proxy»: Cài đặt → Wi-Fi → (i) của mạng đang nối → Định cấu hình proxy → Thủ công (máy chủ, cổng, xác thực) → Lưu; để trống = Tắt.
iOS chỉ có proxy HTTP theo TỪNG mạng Wi-Fi (không có SOCKS) — đổi mạng Wi-Fi thì phải đặt lại. Sau khi Lưu luôn mở lại trang proxy và
ĐỌC máy chủ / cổng / tên đăng nhập đã lưu (check_saved): sai là báo hỏng. MẬT KHẨU không kiểm được (ảnh chụp qua USB không thấy ô bảo
mật). Đo thật 2026-12-01 (iPhone 8): đặt 1.2.3.4:8080 + tên → đọc lại đúng; tắt → «Tắt».
(Lỗi «gõ vào ô của Cài đặt không ra chữ» trước đó là do bước «mở mới» tắt app khi nó đang giữ bàn phím — đã sửa ở stepexec «launch».)

Đi bằng các bước của kịch bản (stepexec) + đọc chữ; tên mục ghi cả tiếng Việt lẫn tiếng Anh — máy để ngôn ngữ khác thì bước 1 (qua USB)
đưa về English trước; nút «Con trỏ» cũng vậy (gui.pointer_fix → ensure_english với keep=READABLE).
Cài đặt của iPhone luôn DỌC. Nút AssistiveTouch không được nằm đè lên nút cần bấm: để nó ở GIỮA MÉP PHẢI — góc trên-phải che «Lưu»
của Cài đặt, góc dưới-phải che nút menu ≡ của eFootball khi nằm ngang (đo thật: bước 4 tìm ảnh chỉ giống 71%, hỏng 3/3).
"""
from __future__ import annotations
import difflib
import re
import time

import iosdev
import pointerfix
import stepexec
from pointerfix import Failed, SETTINGS_TITLE, _is, _same, _title

ROW_H = pointerfix.ROW_H                # khoảng cách hai dòng Cài đặt theo bề ngang màn hình (iPhone 8: 87,5 / 750)
TOP = 0.1                               # phần trên cùng (thanh trạng thái + thanh tiêu đề) theo chiều cao — dòng nội dung nằm dưới
BAR_H = 0.13                            # đáy thanh tiêu đề của một TỜ trượt lên (nút «Xong» / «Huỷ» của tờ nằm thấp hơn trang thường)

GENERAL = "General|Cài đặt chung"
M_GENERAL = "Software Update|Cập nhật phần mềm|About|Giới thiệu"       # đầu trang Cài đặt chung (chưa cuộn)
KEYBOARD = "Keyboard|Bàn phím"                                         # dòng trên trang Cài đặt chung
M_KEYBOARD = ("Hardware Keyboard|Bàn phím phần cứng|phần cứng|Text Replacement|Thay thế văn bản|Auto-Capitalization|Tự động viết hoa"
              "|Slide to Type|Predictive|Dự đoán|Enable Caps Lock")         # trang Bàn phím (có khi mở ra đã cuộn giữa chừng)
KEYBOARDS = "Keyboards|Bàn phím"                                       # dòng đầu trang Bàn phím
M_KEYBOARDS = "Add New Keyboard|Thêm bàn phím mới|Thêm bàn phím"       # có trên trang danh sách bàn phím
EN_KB = "English|Tiếng Anh"
VI_KB = "Vietnamese|Tiếng Việt|Tieng Viet|Telex|VNI|VIQR"
EN_US = "English (US)|Tiếng Anh (Mỹ)|English (U.S.)"
EDIT = "Edit|Sửa"
DONE = "Done|Xong"
DELETE = "Delete|Xóa|Xoá"

WIFI = "Wi-Fi|WiFi|Wi Fi"
M_WIFI = "NETWORKS|MẠNG|Other...|Khác...|Ask to Join|Hỏi để kết nối"
M_NETWORK = "Forget This Network|Quên mạng này|Private Wi-Fi Address|Địa chỉ Wi-Fi riêng|Low Data Mode|Chế độ dữ liệu thấp"
# (không dùng «Auto-Join»: trang Wi-Fi cũng có dòng «Auto-Join Hotspot» — đo thật, nhận nhầm là đã vào trang của mạng)
PROXY_ROW = "Configure Proxy|Định cấu hình proxy|Cấu hình proxy"
M_PROXY = "Automatic|Tự động"
OFF = "Off|Tắt"
MANUAL = "Manual|Thủ công"
SERVER = "Server|Máy chủ"
PORT = "Port|Cổng"
AUTH = "Authentication|Xác thực"
USERNAME = "Username|Tên người dùng"
PASSWORD = "Password|Mật khẩu"
SAVE = "Save|Lưu"

INFO_X = 0.887          # tâm nút (i) của một mạng Wi-Fi theo bề ngang (iPhone 8: 665 / 750)
FIELD_X = 0.62          # chỗ bấm vào ô nhập của một dòng (máy chủ, cổng…) — nửa phải của dòng
MINUS_X = 0.113         # nút «−» đỏ ở đầu dòng khi danh sách đang ở chế độ Sửa (iPhone 8: 85 / 750) — thường đo theo chấm đỏ


# ---------------------------------------------------------------- đọc màn hình

def _line(nav, img, alts, top=TOP, exact_first=True):
    """Dòng chữ khớp `alts` nằm DƯỚI thanh tiêu đề → (x, y) | None. Ưu tiên dòng khớp NGUYÊN VẸN (vd «Keyboard» chứ không phải
    «Keyboards»), rồi mới tới dòng chứa chữ đó."""
    H = img.shape[0]
    lines = [ln for ln in (nav.e.text_lines(img) or []) if ln["y"] > top * H]
    want = [stepexec.norm_text(a) for a in stepexec.alternatives(alts) if stepexec.norm_text(a)]
    if exact_first:
        for ln in lines:
            if stepexec.norm_text(str(ln.get("text") or "")) in want:
                return int(ln["x"]), int(ln["y"])
    for ln in lines:
        if _is(str(ln.get("text") or ""), alts):
            return int(ln["x"]), int(ln["y"])
    return None


def _top_button(nav, img, alts, right=True):
    """Nút chữ trên thanh tiêu đề («Sửa», «Xong», «Lưu») ở góc phải (`right`) → (x, y) | None. Thanh tiêu đề của một TỜ trượt lên nằm
    thấp hơn trang thường (đo thật iPhone 8: «Done» ở y = 135 / 1334, trang thường y = 84) → xét tới BAR_H."""
    H, W = img.shape[:2]
    for ln in nav.e.text_lines(img) or []:
        if ln["y"] < BAR_H * H and ((ln["x"] > 0.7 * W) if right else (ln["x"] < 0.3 * W)) and _is(str(ln.get("text") or ""), alts):
            return int(ln["x"]), int(ln["y"])
    return None


def _look(nav, abort=None, settle=0.6):
    stepexec.park(nav)                               # con trỏ đừng che chữ
    stepexec._sleep(settle, abort)
    return nav.e.screenshot()


def _wait_line(nav, alts, abort=None, wait=8.0, top=TOP):
    end = time.time() + wait
    while True:
        img = _look(nav, abort)
        pos = _line(nav, img, alts, top)
        if pos or time.time() >= end:
            return img, pos


def _tap(nav, x, y, what):
    ok, why, _ = stepexec._tap(nav, int(x), int(y))
    if not ok:
        raise Failed("bấm %s không được: %s" % (what, why))


def _step(nav, st, abort, what, vars=None):
    ok, why, acted = stepexec.exec_step(nav, st, vars or {}, abort)
    if not ok:                                       # không thấy chữ / bấm không ăn → hỏi AI (khi máy có nav.step_helper — xem aiscreen.step_helper)
        ok, why, _, _ = stepexec.ai_rescue(nav, st, vars or {}, abort, why, acted)
    if not ok:
        raise Failed("%s: %s" % (what, why))


def _type(nav, text, abort, what):
    """Gõ `text` vào ô đang chọn — truyền qua biến để chữ như «{{…}}» trong mật khẩu được gõ NGUYÊN VĂN (không bị hiểu là biến)."""
    _step(nav, {"type": "type", "text": "{{v}}"}, abort, "gõ %s" % what, {"v": text})


# ---------------------------------------------------------------- đi trong Cài đặt

def _is_root(nav, img) -> bool:
    """Trang GỐC của Cài đặt: tiêu đề nhỏ giữa thanh trên là «Cài đặt» (trang đã cuộn), hoặc tiêu đề LỚN «Cài đặt» bên trái DƯỚI thanh
    trên (trang chưa cuộn, y ≈ 0,13 H). Không dùng pointerfix._big_title: nó nhận cả nhãn nút «‹ Cài đặt» ở góc trên-trái của trang CON
    (đo thật: trang Wi-Fi bị nhận là trang gốc)."""
    if _same(_title(nav, img), SETTINGS_TITLE):          # ĐÚNG BẰNG «Cài đặt» — «Cài đặt chung» là trang con (xem pointerfix._same)
        return True
    H, W = img.shape[:2]
    return any(_same(str(ln.get("text") or ""), SETTINGS_TITLE) and TOP * H < ln["y"] < 0.2 * H and ln["x"] < 0.45 * W
               for ln in nav.e.text_lines(img) or [])


def open_root(nav, abort=None, log=print, tries=7):
    """Mở Cài đặt và về TRANG GỐC. iOS mở lại Cài đặt ở trang dở dang lần trước → bấm «‹ Quay lại» ở góc trên-trái tới khi thấy trang gốc."""
    pointerfix.open_settings(nav, abort)
    for _ in range(tries):
        img = _look(nav, abort, 1.0)
        if _is_root(nav, img):
            return
        H, W = img.shape[:2]
        log("Cài đặt đang ở trang «%s» → quay lại" % (_title(nav, img) or "?"))
        ok, why = pointerfix.go_back(nav, img, abort)                # ⌘[ về thẳng trang gốc — nút «‹» trên thanh trên con trỏ không bấm tới được
        if not ok:
            raise Failed("bấm «Quay lại» không được: %s" % why)
    raise Failed("không về được trang gốc của Cài đặt")


def seek(nav, alts, abort=None, ups=8, sheet=False):
    """Tìm dòng `alts` (dưới thanh tiêu đề) trên trang đang mở; chưa thấy thì lướt về ĐẦU trang rồi lướt dần xuống. Trả (x, y) | None.
    `sheet`: trang là một TỜ trượt lên (vd «Thêm bàn phím mới») — kéo xuống là ĐÓNG tờ (đo thật) → chỉ lướt xuôi, không về đầu trang.
    Không dùng bước «bấm chữ» có lướt của kịch bản: nó nhận cả TIÊU ĐỀ trang (trang «Bàn phím» có tiêu đề «Keyboards» trùng chữ dòng
    «Keyboards» cần bấm), và trang vừa mở có khi đã bị cuộn sẵn (đo thật: mở «Keyboard» thấy ngay giữa trang).
    Mỗi hướng dừng ngay khi danh sách thôi nhúc nhích sau một cú lướt (_still) — nhưng cú lướt HỤT (iOS không cuộn) trông y như «đã tới mép»
    → lượt tìm đầu không thấy thì tìm thêm MỘT lượt nữa rồi mới chịu (bên gọi nhờ AI / báo lỗi). Chỉ tốn thêm khi dòng thật sự không có."""
    return _seek_once(nav, alts, abort, ups, sheet) or _seek_once(nav, alts, abort, ups, sheet)


def _seek_once(nav, alts, abort, ups, sheet):
    img = _look(nav, abort)
    pos = _line(nav, img, alts)
    if pos:
        return pos
    # down = kéo ngón xuống = về đầu trang (trang gốc Cài đặt dài ~40 dòng: từ đáy cần ~6 nhịp; tới đầu thì màn hình thôi đổi → dừng sớm)
    for direction, n in (("down", 0 if sheet else 10), ("up", ups)):
        seen, prev = None, img
        for _ in range(n):
            ok, why, _ = stepexec._card_swipe(nav, direction)
            if not ok:
                raise Failed("lướt trang không được: %s" % why)
            img = _look(nav, abort, 1.0)                  # chờ danh sách thôi trôi
            pos = _line(nav, img, alts)
            if pos:
                again = _line(nav, _look(nav, abort, 0.6), alts)
                return again or pos
            if _still(nav, prev, img):
                break                                     # lướt mà danh sách không nhúc nhích = hết trang theo hướng này
            now = " ".join(str(ln.get("text") or "") for ln in nav.e.text_lines(img) or [])
            if now == seen:
                break
            seen, prev = now, img
    return None


STILL_LIST = 0.01       # phần danh sách (dưới thanh trên) đổi ít hơn chừng này sau một cú lướt = trang không cuộn nữa (đã tới mép)


def _still(nav, a, b) -> bool:
    """Hai ảnh chụp (con trỏ đã cất ra góc) có cùng một đoạn danh sách không — so ẢNH phần dưới thanh trên, không so chữ: chữ đọc được gồm
    cả giờ / % pin trên thanh trạng thái và đọc mỗi lần một kiểu, nên «chữ y hệt» gần như không bao giờ xảy ra → trước đây trang vừa mở
    (đã ở đầu trang) vẫn bị lướt «về đầu» 2–3 lần, mỗi lần ~5 s (đo thật 2026-12-16: phần bàn phím của «Setup» 80–100 s)."""
    f = getattr(nav.e, "changed_fraction", None)
    if f is None or a is None or b is None or a.shape != b.shape:
        return False
    y = int(TOP * a.shape[0])
    return f(a[y:], b[y:]) < STILL_LIST


def open_row(nav, row, marker, abort=None, what="", tries=3, log=None):
    """Bấm dòng `row` của trang đang mở (chưa thấy thì lướt tìm) rồi CHỜ thấy chữ `marker` của trang mới. Cú bấm có lúc không ăn → bấm lại."""
    what = what or stepexec.alternatives(row)[0]
    asked = False                                    # mỗi lần mở dòng chỉ nhờ AI MỘT lượt (≤ stepexec.AI_STEP_TRIES lần hỏi — mỗi lần hỏi đều tốn tiền)
    for k in range(tries):
        pos = seek(nav, row, abort)
        if not pos:
            if asked or not _ai_tap(nav, row, "không thấy dòng «%s» (đã lướt cả trang)" % what, abort):
                raise Failed("không thấy dòng «%s»" % what)
            asked = True
        else:
            _tap(nav, pos[0], pos[1], "«%s»" % what)
        img, ok = _wait_line(nav, marker, abort, wait=8.0)
        if ok:
            return
        if log:
            log("bấm «%s» %s (lần %d) mà chưa thấy trang mới — đang thấy: %s" % (
                what, ("ở %s" % (pos,)) if pos else "theo AI", k + 1, " | ".join(str(ln.get("text") or "") for ln in (nav.e.text_lines(img) or [])[:8])))
    if not asked and _ai_tap(nav, row, "bấm «%s» %d lần mà trang không mở" % (what, tries), abort):
        img, ok = _wait_line(nav, marker, abort, wait=8.0)
        if ok:
            return
    raise Failed("bấm «%s» %d lần mà trang không mở" % (what, tries))


# Trang «Bàn phím phần cứng» (Cài đặt → Cài đặt chung → Bàn phím; chỉ có khi đang nối một bàn phím ngoài — board là bàn phím Bluetooth).
# iOS mặc định BẬT cả ba công tắc dưới đây cho bàn phím ngoài, và cả ba làm SAI chữ board gõ vào ô tài khoản / mật khẩu — đo thật 2026-12-16
# (iPhone 8, ô email của my.konami.net): email gõ đúng 19 ký tự nhưng chữ cái đầu bị viết HOA → mật khẩu mở đầu bằng chữ thường cũng hỏng.
HW_KB = "Hardware Keyboard|Bàn phím phần cứng"
M_HW = "Modifier Keys|Phím bổ trợ|Keyboard Type|Loại bàn phím"
HW_OFF = (("Auto-Capitalization|Tự động viết hoa", "tự viết hoa"),
          ("Auto-Correction|Tự động sửa", "tự sửa chính tả"),
          ("Shortcut|Phím tắt", "chèn dấu chấm khi gõ hai dấu cách"))


def fix_hw_typing(nav, abort=None, log=print) -> list:
    """Tắt tự viết hoa / tự sửa / «.» tắt của bàn phím phần cứng (board). Trả danh sách việc đã làm."""
    done = []
    open_root(nav, abort, log)
    open_row(nav, GENERAL, M_GENERAL, abort, "Cài đặt chung", log=log)
    open_row(nav, KEYBOARD, M_KEYBOARD, abort, "Bàn phím", log=log)
    try:
        open_row(nav, HW_KB, M_HW, abort, "Bàn phím phần cứng", log=log)     # không thấy → nhờ AI (open_row) rồi mới chịu
    except Failed as e:
        # dòng này CHỈ có khi iPhone đang nối một bàn phím ngoài (board): Bluetooth rớt thì nói rõ, đừng để người vận hành đi tìm lỗi khác
        h = getattr(nav, "h", None)
        if h is not None and hasattr(h, "wait_connected") and not h.wait_connected(5):
            raise Failed("%s — board chưa nối Bluetooth với iPhone (dòng này chỉ có khi đang nối bàn phím ngoài)" % e)
        raise
    for alts, what in HW_OFF:
        for attempt in range(3):
            img = _look(nav, abort)
            pos = _line(nav, img, alts)
            if not pos:
                raise Failed("không thấy công tắc «%s» trên trang Bàn phím phần cứng" % stepexec.alternatives(alts)[0])
            on = pointerfix.switch_state(img, pos[1])
            if on is None:
                raise Failed("không nhận ra công tắc «%s»" % stepexec.alternatives(alts)[0])
            if not on:
                break
            if attempt == 2:
                raise Failed("bấm công tắc «%s» mà nó không tắt" % stepexec.alternatives(alts)[0])
            _tap(nav, int(pointerfix.SWITCH_X * img.shape[1]), pos[1], "công tắc «%s»" % stepexec.alternatives(alts)[0])
            time.sleep(0.8)
        if attempt:
            done.append("tắt %s (bàn phím phần cứng)" % what)
        else:
            log("bàn phím phần cứng — %s: tắt sẵn" % what)
    return done


# Dữ liệu web KONAMI lưu trong Safari (Cài đặt → Safari → Advanced → Website Data). Xoá nó chỉ làm sạch trang mở bằng Safari. Lần đo 2026-12-20 tưởng
# đây là gốc của khung đăng nhập tiếng Nhật («ログイン») trong game; đo lại 2026-12-23 thì KHÔNG: xoá xong khung trong game vẫn tiếng Nhật, vẫn điền sẵn
# email cũ — ngôn ngữ khung đó đi theo tài khoản vừa chuyển dữ liệu gần nhất (chỉ đổi khi một tài khoản khác đăng nhập xong). Nút xoá / bảng xác
# nhận của Cài đặt KHÔNG bấm được bằng con trỏ (iOS «hút» con trỏ vào nút, bộ dò mất con trỏ) → xoá bằng cú VUỐT HẾT sang trái trên dòng (iOS xoá luôn, không hỏi).
SAFARI = "Safari"
M_SAFARI = ("Clear History and Website Data|Xóa lịch sử và dữ liệu trang web|SETTINGS FOR WEBSITES|CÀI ĐẶT CHO TRANG WEB"
            "|Search Engine|Công cụ tìm kiếm")                                  # trang Safari
ADVANCED = "Advanced|Nâng cao"
M_ADVANCED = "JavaScript|Web Inspector|Bộ kiểm tra web|Experimental Features|Tính năng thử nghiệm"   # trang Nâng cao (không dùng «Website Data»: cũng là chữ của dòng cần bấm)
WEBSITE_DATA = "Website Data|Dữ liệu trang web"
# Dấu hiệu trang Website Data: ô «Search» ở ĐẦU trang (trang Nâng cao không có) — «Remove All…» / «Show All Sites» nằm cuối danh sách, danh
# sách dài thì khuất dưới màn hình.
M_WEBSITE_DATA = "Search|Tìm kiếm|Remove All Website Data|Xóa tất cả dữ liệu trang web|Show All Sites|Hiển thị tất cả trang web"
SHOW_ALL = "Show All Sites|Hiển thị tất cả trang web"
# Ô Search ở đầu trang Website Data (xem _search_field) — gõ tên trang vào đây thì danh sách dài mấy cũng chỉ còn dòng cần xoá.
SEARCH_TOP = 0.35                           # ô Search nằm ở phần trên trang (theo chiều cao) — dòng «search.…» của danh sách thì không tính
DELETE_BTN = "Delete|Xóa|Xoá"
SITE_DATA = ("konami.net",)
SWIPE_FROM, SWIPE_TO = 0.85, 0.04          # cú vuốt xoá dòng: từ phần phải của dòng (tránh nút AssistiveTouch sát mép) tới gần mép trái
SWIPE_AGAIN = 0.55                          # vuốt lại (dòng đã lộ nút «Delete» đỏ ở mép phải — con trỏ không bấm / kéo được trên nút đó): bắt đầu trên chữ


def _exact_line(nav, img, alts, top=TOP):
    """Dòng chữ ĐÚNG BẰNG một trong `alts` (dưới thanh tiêu đề) — không nhận dòng chỉ CHỨA chữ đó (vd «Website Data» ≠ «Remove All Website Data»)."""
    H = img.shape[0]
    want = [stepexec.norm_text(a) for a in stepexec.alternatives(alts) if stepexec.norm_text(a)]
    for ln in nav.e.text_lines(img) or []:
        if ln["y"] > top * H and stepexec.norm_text(str(ln.get("text") or "")) in want:
            return int(ln["x"]), int(ln["y"])
    return None


# Ô Search: chữ «Search» / «Tìm kiếm», cho phép MỘT ký tự đứng trước — OCR đọc cả biểu tượng kính lúp thành chữ (iPhone 8 thật, 2026-12-20:
# «Q Search»; cũng có thể «QSearch», «Q. Search», «Tìmkiếm»). Không nhận «research…» (2 CHỮ trước) hay dòng «search.…» của danh sách (không
# khớp hết dòng).
_SEARCH_FIELD = re.compile(r"^(?:\S[^\w\s]? ?)?(?:search|tim ?kiem)$")


def _search_field(nav, img):
    """Toạ độ ô Search ở ĐẦU trang Website Data (dưới thanh tiêu đề, trên SEARCH_TOP của chiều cao), hoặc None."""
    H = img.shape[0]
    for ln in nav.e.text_lines(img) or []:
        if TOP * H < ln["y"] <= SEARCH_TOP * H and _SEARCH_FIELD.match(stepexec.norm_text(str(ln.get("text") or ""))):
            return int(ln["x"]), int(ln["y"])
    return None


def _open_website_data(nav, abort=None, log=None, tries=2):
    """Trang Nâng cao → bấm dòng «Website Data» (CHỈ dòng đúng bằng chữ đó — bấm lại mà đang ở trang Website Data thì không bao giờ bấm nhầm
    «Remove All Website Data») → chờ dấu hiệu trang Website Data."""
    for _ in range(tries):
        img = _look(nav, abort)
        if _line(nav, img, M_WEBSITE_DATA):
            return
        pos = _exact_line(nav, img, WEBSITE_DATA)
        if not pos:
            raise Failed("không thấy dòng «Website Data» trên trang Nâng cao")
        _tap(nav, pos[0], pos[1], "«Website Data»")
        _, ok = _wait_line(nav, M_WEBSITE_DATA, abort, wait=8.0)
        if ok:
            return
    raise Failed("bấm «Website Data» %d lần mà trang không mở" % tries)


def _gone(nav, site, y, abort=None) -> bool:
    """Dòng `site` đã bị xoá thật chưa: không còn nút «Delete» đỏ ở mép phải dòng `y` (vuốt dở: dòng chỉ trượt sang trái, chữ bị cắt — tìm
    theo chữ sẽ tưởng đã mất) và tìm lại khắp trang không thấy."""
    img = _look(nav, abort)
    W = img.shape[1]
    if _delete_btn(img, y) or any(abs(int(ln["y"]) - y) <= 45 and ln["x"] > 0.6 * W and _is(str(ln.get("text") or ""), DELETE_BTN)
                                  for ln in nav.e.text_lines(img) or []):
        return False
    return not seek(nav, site, abort)


def _search_term(site: str) -> str:
    """Chữ gõ vào ô Search cho trang `site`: phần tên trước dấu chấm («konami.net» → «konami») — chỉ chữ thường a-z, bộ gõ Telex / VNI
    còn sót trên máy cũng không biến đổi được (không có s f r x j w, không có hai nguyên âm liền nhau, không có số)."""
    return site.split(".")[0]


def _search_site(nav, term, abort=None, log=print) -> bool:
    """Lọc danh sách Website Data bằng ô Search: bấm ô Search, chọn hết chữ cũ (lần Setup trước có thể còn để lại), gõ `term`, rồi ĐỌC LẠI
    phần trên màn hình phải thấy đúng chữ vừa gõ. True = danh sách đang được lọc theo `term` (không thấy dòng của trang = trang thật sự không
    có dữ liệu, không còn chuyện dòng nằm khuất cuối danh sách dài). False = không dùng được ô Search (không thấy ô, gõ không vào) → bên gọi
    tìm theo cách cũ (lướt + «Show All Sites»). Đã bấm vào ô mà không dùng được thì XOÁ chữ đã gõ + Esc trước khi trả False: cách cũ không
    được lướt trên một danh sách đang bị lọc dở (báo nhầm «không có»), và ô gõ đang chọn có thể nuốt phím ⌘[ của bước về trang gốc."""
    touched = False
    try:
        img = _look(nav, abort)
        pos = _search_field(nav, img)
        if not pos:
            log("dữ liệu web: không thấy ô «Search» ở đầu trang Website Data → tìm bằng cách lướt danh sách")
            return False
        touched = True
        _tap(nav, pos[0], pos[1], "ô «Search»")
        stepexec._sleep(0.8, abort)
        _step(nav, {"type": "combo", "keys": "gui a"}, abort, "chọn hết chữ cũ trong ô Search")
        _type(nav, term, abort, "«%s» vào ô Search" % term)
        stepexec._sleep(1.5, abort)                  # danh sách lọc lại
        img = _look(nav, abort)
        H = img.shape[0]
        if _typed(nav, img, term, H):
            return True
        log("dữ liệu web: gõ «%s» mà ô Search không hiện chữ đó → tìm bằng cách lướt danh sách" % term)
    except Failed as e:
        log("dữ liệu web: không dùng được ô Search (%s) → tìm bằng cách lướt danh sách" % e)
    if touched:
        _clear_search(nav, abort, log)
    return False


def _typed(nav, img, term, H) -> bool:
    """Ô Search đang chứa `term`: một dòng chữ ở phần trên màn hình (ô Search có thể trượt lên khi đang gõ — không so theo toạ độ cũ của ô)
    có `term` là một TỪ riêng (OCR có thể đọc cả kính lúp thành «Q konami», hoặc dính liền «Qkonami» — từ dài hơn đúng MỘT ký tự đứng trước)
    và KHÔNG có dấu chấm — dòng «konami.net» của danh sách không tính."""
    want = stepexec.norm_text(term)
    for ln in nav.e.text_lines(img) or []:
        t = stepexec.norm_text(str(ln.get("text") or ""))
        if ln["y"] <= SEARCH_TOP * H and "." not in t and any(
                w == want or (len(w) == len(want) + 1 and w.endswith(want)) for w in re.split(r"[^0-9a-z]+", t)):
            return True
    return False


def _clear_search(nav, abort=None, log=print):
    """Bỏ chữ đã gõ trong ô Search (⌘A + xoá lùi) rồi thoát ô (Esc). Không được thì chỉ ghi lại."""
    for st, what in (({"type": "combo", "keys": "gui a"}, "chọn hết chữ trong ô Search"), ({"type": "key", "name": "back"}, "xoá chữ trong ô Search")):
        try:
            _step(nav, st, abort, what)
        except Failed as e:
            log("dữ liệu web: %s không được (%s)" % (what, e))
    _leave_search(nav, abort, log)


def _leave_search(nav, abort=None, log=print):
    """Thoát ô Search (phím Esc) để lần mở Cài đặt sau không kẹt trong ô đang gõ. Không được cũng không sao: bước về trang gốc sau đó tự báo."""
    try:
        _step(nav, {"type": "key", "name": "esc"}, abort, "thoát ô Search")
        stepexec._sleep(0.8, abort)
    except Failed as e:
        log("dữ liệu web: chưa thoát được ô Search (%s)" % e)


def clear_site_data(nav, abort=None, log=print, sites=SITE_DATA) -> list:
    """Xoá dữ liệu web đã lưu của `sites` (Cài đặt → Safari → Advanced → Website Data → gõ tên trang vào ô Search → vuốt hết sang trái
    trên dòng). Ô Search không dùng được thì lướt danh sách + «Show All Sites». Không có dòng nào → không làm gì. Xong thì về trang GỐC Cài đặt (iOS mở lại Cài đặt ở trang dở dang — lần Setup / «Con trỏ» sau bắt đầu từ trang gốc).
    Trả danh sách việc đã làm; vuốt mà dòng không mất → ném Failed."""
    done = []
    open_root(nav, abort, log)
    open_row(nav, SAFARI, M_SAFARI, abort, "Safari", log=log)
    open_row(nav, ADVANCED, M_ADVANCED, abort, "Advanced", log=log)
    _open_website_data(nav, abort, log)
    expanded = searched = False
    try:
        for site in sites:
            # Ô Search trước: danh sách dữ liệu web có thể dài cả trăm trang, dòng cần xoá nằm khuất sau «Show All Sites» / quá tầm lướt —
            # lọc bằng ô Search thì «không thấy» mới thật là «không có». Ô Search không dùng được thì tìm theo cách cũ ngay dưới.
            if searched:
                _leave_search(nav, abort, log)          # ô Search còn chữ của trang trước → thoát để thấy lại ô «Search»
            filtered = _search_site(nav, _search_term(site), abort, log)
            searched = searched or filtered
            pos = seek(nav, site, abort)
            if not pos and not expanded and not filtered:     # đã lọc bằng ô Search mà không thấy = không có (khỏi lướt tìm «Show All Sites»)
                more = seek(nav, SHOW_ALL, abort)          # danh sách chỉ hiện các trang nặng nhất — trang cần xoá có thể nằm sau «Show All Sites»
                if more:
                    _tap(nav, more[0], more[1], "«Show All Sites»")
                    stepexec._sleep(2.0, abort)
                    expanded = True
                    pos = seek(nav, site, abort)
            if not pos:
                log("dữ liệu web %s: không có (không cần xoá)" % site)
                continue
            for attempt in range(2):
                W = _look(nav, abort).shape[1]
                y = int(pos[1])
                x1 = SWIPE_FROM if attempt == 0 else SWIPE_AGAIN
                _step(nav, {"type": "swipe", "x1": int(x1 * W), "y1": y, "x2": int(SWIPE_TO * W), "y2": y}, abort, "vuốt xoá dòng %s" % site)
                stepexec._sleep(1.5, abort)
                if _gone(nav, site, y, abort):
                    break
                pos = seek(nav, site, abort)
                if not pos:
                    # chưa chắc dòng đã mất (vừa thấy nút «Delete»), mà tìm lại không ra dòng → KHÔNG vuốt lại ở toạ độ cũ: danh sách đã cuộn, chỗ
                    # đó giờ có thể là dòng của trang khác
                    raise Failed("vuốt xoá dòng %s rồi mà không chắc đã xoá (tìm lại không thấy dòng) — kiểm tay Cài đặt → Safari → Advanced → "
                                 "Website Data" % site)
            else:
                raise Failed("vuốt xoá dòng %s 2 lần mà dòng vẫn còn" % site)
            done.append("xoá dữ liệu web %s trong Safari (không đổi ngôn ngữ trang đăng nhập KONAMI mở từ game)" % site)
    finally:
        if searched:                                # kể cả khi bước vuốt xoá hỏng giữa chừng
            _leave_search(nav, abort, log)
    try:
        open_root(nav, abort, log)
    except Failed as e:
        log("xong phần dữ liệu web nhưng chưa về được trang gốc Cài đặt: %s" % e)
    return done


def _ai_tap(nav, row, why, abort) -> bool:
    """Tìm / bấm dòng `row` không được → hỏi AI (chỉ khi máy có nav.step_helper — nút «Setup» gắn vào khi AI đã cấu hình): AI bấm thay đúng
    dòng đó, hoặc đóng hộp thông báo đang che rồi bấm lại. True = dòng đã được bấm (bên gọi chờ trang mới như thường)."""
    if getattr(nav, "step_helper", None) is None:
        return False
    ok, _, _, _ = stepexec.ai_rescue(nav, {"type": "tap_text", "text": row}, {}, abort, why, False)
    return ok


# ---------------------------------------------------------------- bàn phím

def _kb_rows(nav, img):
    """Các dòng bàn phím trên trang danh sách: [(chữ, x, y)] nằm giữa thanh tiêu đề và dòng «Thêm bàn phím mới»."""
    H = img.shape[0]
    add = _line(nav, img, M_KEYBOARDS)
    bottom = add[1] - 20 if add else H
    return [(str(ln.get("text") or ""), int(ln["x"]), int(ln["y"])) for ln in nav.e.text_lines(img) or []
            if TOP * H < ln["y"] < bottom and str(ln.get("text") or "").strip() not in (">", "")]


def _has(rows, alts):
    return next(((x, y) for t, x, y in rows if _is(t, alts)), None)


def fix_keyboards(nav, abort=None, log=print) -> list:
    """Xoá bàn phím Tiếng Việt, thêm English nếu chưa có (các bàn phím khác — Emoji… — để nguyên). Trả danh sách việc đã làm."""
    done = []
    open_root(nav, abort, log)
    open_row(nav, GENERAL, M_GENERAL, abort, "Cài đặt chung", log=log)
    open_row(nav, KEYBOARD, M_KEYBOARD, abort, "Bàn phím", log=log)
    open_row(nav, KEYBOARDS, M_KEYBOARDS, abort, "danh sách bàn phím", log=log)
    img = _look(nav, abort)
    rows = _kb_rows(nav, img)
    log("bàn phím đang có: %s" % ", ".join(t for t, _, _ in rows))
    if not _has(rows, EN_KB):
        add_english(nav, abort, log)
        done.append("thêm bàn phím English")
        img = _look(nav, abort)
        rows = _kb_rows(nav, img)
        if not _has(rows, EN_KB):
            raise Failed("đã thêm mà chưa thấy bàn phím English trong danh sách")
    for _ in range(4):                                   # có thể có nhiều bàn phím tiếng Việt (Telex, VNI…)
        vi = [t for t, _, _ in rows if _is(t, VI_KB)]
        if not vi:
            return done
        remove_row(nav, vi[0], abort)
        done.append("xoá bàn phím %s" % vi[0])
        rows = _kb_rows(nav, _look(nav, abort))
    if any(_is(t, VI_KB) for t, _, _ in rows):
        raise Failed("xoá rồi mà vẫn còn bàn phím Tiếng Việt")
    return done


def remove_row(nav, alts, abort=None):
    """Xoá dòng khớp `alts` của danh sách: «Sửa» → «−» đỏ đầu dòng → «Xoá» → «Xong». Danh sách ĐANG ở chế độ Sửa sẵn (lần chạy trước
    dừng giữa chừng: góc phải là «Xong» chứ không phải «Sửa») thì làm tiếp luôn."""
    img = _look(nav, abort)
    edit = _top_button(nav, img, EDIT)
    if edit:
        _tap(nav, edit[0], edit[1], "«Sửa»")
        stepexec._sleep(1.0, abort)
        img = _look(nav, abort)
    elif not _top_button(nav, img, DONE):
        raise Failed("không thấy nút «Sửa» của danh sách bàn phím")
    row = _line(nav, img, alts, exact_first=False)
    if not row:
        raise Failed("không thấy dòng «%s» ở chế độ Sửa" % stepexec.alternatives(alts)[0])
    y = row[1]
    _tap(nav, _minus_x(img, y), y, "dấu «−» đầu dòng")
    # Bấm «−» bằng con trỏ có lúc xoá LUÔN dòng đó, không hiện nút «Xoá» (đo thật: dòng Emoji mất ngay) → dòng đã mất là xong; còn dòng
    # thì chờ nút «Xoá» đỏ hiện ở cuối dòng rồi bấm. Xét nút «Xoá» TRƯỚC: lúc nút hiện, cả dòng trượt sang trái và chữ đầu dòng bị cắt
    # (đo thật 2026-12-08: «Tiếng Việt – Telex» đọc ra «g Việt – Telex») → tìm theo chữ không thấy, tưởng dòng đã mất rồi bấm «Xong» —
    # iOS huỷ việc xoá, bàn phím vẫn còn (fix_keyboards thử 4 lần như vậy rồi báo «xoá rồi mà vẫn còn»).
    end = time.time() + 4.0
    while True:
        img = _look(nav, abort)
        pos = _delete_btn(img, y) or _line(nav, img, DELETE)
        if pos and abs(pos[1] - y) <= 45:
            _tap(nav, pos[0], pos[1], "«Xoá»")
            stepexec._sleep(1.0, abort)
            img = _look(nav, abort)
            break
        if not _line(nav, img, alts, exact_first=False):
            # Chưa tin ngay: ảnh có thể chụp lúc dòng đang trượt (chữ đã cụt, nút đỏ chưa hiện đủ) — bấm «Xong» lúc đó là huỷ việc xoá.
            # Nhìn lại một lần nữa: vẫn không thấy dòng và cũng không có nút «Xoá» thì dòng đã mất thật.
            img = _look(nav, abort)
            again = _delete_btn(img, y)
            if again:
                _tap(nav, again[0], again[1], "«Xoá»")
                stepexec._sleep(1.0, abort)
                img = _look(nav, abort)
                break
            if not _line(nav, img, alts, exact_first=False):
                break
        if time.time() >= end:
            raise Failed("bấm dấu «−» mà dòng không mất và không hiện nút «Xoá»")
    done = _top_button(nav, img, DONE)
    if done:
        _tap(nav, done[0], done[1], "«Xong»")
        stepexec._sleep(1.0, abort)


M_ADD = "SUGGESTED KEYBOARDS|OTHER IPHONE KEYBOARDS|BÀN PHÍM ĐỀ XUẤT|BÀN PHÍM IPHONE KHÁC|BÀN PHÍM KHÁC"   # tờ «Thêm bàn phím mới»


def _delete_btn(img, y):
    """Nút «Xoá» đỏ ở CUỐI dòng `y` (hiện sau khi bấm «−») → tâm (x, y) | None. Nhận theo MÀU: chữ trắng trên nền đỏ bộ đọc chữ hay đọc
    sai (đo thật: «Xóa» → «X6a»). Nút là một khối đỏ đặc cao gần bằng dòng, nằm sát mép phải; chấm «−» đỏ ở đầu dòng thì nhỏ và ở bên trái."""
    H, W = img.shape[:2]
    y0, y1 = max(0, int(y) - 30), min(H, int(y) + 30)
    x0 = int(0.6 * W)
    patch = img[y0:y1, x0:].astype(int)
    if patch.size == 0:
        return None
    b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
    red = (r > 190) & (g < 110) & (b < 110)
    if red.mean() < 0.25:
        return None
    ys, xs = red.nonzero()
    return int(x0 + xs.mean()), int(y0 + ys.mean())


def _minus_x(img, y):
    """Tâm ngang của nút «−» ĐỎ ở đầu dòng `y` (chế độ Sửa); không thấy chấm đỏ thì lấy chỗ đo sẵn MINUS_X."""
    H, W = img.shape[:2]
    patch = img[max(0, int(y) - 22):int(y) + 22, :int(0.25 * W)].astype(int)
    if patch.size:
        b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
        red = (r > 200) & (g < 110) & (b < 110)
        xs = red.nonzero()[1]
        if len(xs) > 30:
            return int(xs.mean())
    return int(MINUS_X * W)


def add_english(nav, abort=None, log=print):
    add_keyboard(nav, "English", EN_US, abort, log)


def add_keyboard(nav, query, pick, abort=None, log=print):
    """Trang danh sách bàn phím → «Thêm bàn phím mới…» → lướt tìm dòng khớp `pick` rồi bấm. Bàn phím có nhiều kiểu (vd Tiếng Việt: Telex /
    VNI) mở thêm trang chọn kiểu → «Xong». (Ô Tìm kiếm của tờ này KHÔNG nhận chữ gõ từ bàn phím của board — đo thật iOS 16 — nên lướt;
    English nằm ngay mục «Bàn phím đề xuất» / đầu vần E.) `query`: tên để báo lỗi."""
    open_row(nav, M_KEYBOARDS, M_ADD, abort, "Thêm bàn phím mới")
    pos = seek(nav, pick, abort, ups=30, sheet=True)
    if not pos:
        raise Failed("không thấy bàn phím «%s» trong danh sách có thể thêm" % query)
    _tap(nav, pos[0], pos[1], "«%s»" % stepexec.alternatives(pick)[0])
    stepexec._sleep(1.5, abort)
    img = _look(nav, abort)
    if not _line(nav, img, M_KEYBOARDS):
        # trang chọn KIỂU bàn phím: «Xong» mờ cho tới khi chọn một kiểu (đo thật: Tiếng Việt → Telex – QWERTY / VNI…) → chọn kiểu ĐẦU
        # TIÊN (dòng đầu dưới tiêu đề mục viết hoa) rồi «Xong»
        H = img.shape[0]
        rows = sorted((ln for ln in nav.e.text_lines(img) or [] if ln["y"] > BAR_H * H), key=lambda ln: ln["y"])
        first = next((ln for ln in rows if not str(ln.get("text") or "").isupper()), None)
        if first:
            _tap(nav, int(first["x"]), int(first["y"]), "kiểu bàn phím «%s»" % first.get("text"))
            stepexec._sleep(0.8, abort)
            img = _look(nav, abort)
        for _ in range(3):                               # «Xong» vừa sáng lên lúc chọn kiểu — cú bấm đầu có lúc không ăn (đo thật) → bấm lại
            done = _top_button(nav, img, DONE)
            if not done:
                break
            _tap(nav, done[0], done[1], "«Xong»")
            img, ok = _wait_line(nav, M_KEYBOARDS, abort, wait=4.0)
            if ok:
                return
    _, ok = _wait_line(nav, M_KEYBOARDS, abort, wait=4.0)
    if not ok:
        raise Failed("chọn bàn phím xong mà không quay về danh sách bàn phím")


# ---------------------------------------------------------------- ngôn ngữ (qua USB)

PREFS = "com.apple.Preferences"       # app Cài đặt theo MÃ app: mở được dù iPhone để ngôn ngữ nào (tên hiển thị đổi theo ngôn ngữ)
READABLE = ("en", "vi")               # ngôn ngữ mà các bước đi trong Cài đặt của tool đọc được (tên mục ghi cả hai thứ tiếng)
RESTART_GONE = 60.0                   # giây: ra lệnh khởi động lại → chờ iPhone biến khỏi USB
RESTART_BACK = 240.0                  # giây: chờ iPhone lên lại (đo thật iPhone 8 iOS 16.7.9: tắt sau 12 s, lên lại sau 30 s)
AFTER_BOOT = 60.0                     # giây: chờ dịch vụ lockdown nhận máy tính sau khi lên lại
UNLOCK_WAIT = 60.0                    # giây: thử mở app qua USB (SpringBoard vừa lên có lúc chưa nhận lệnh)
BT_WAIT = 60.0                        # giây: chờ board nối lại Bluetooth với iPhone vừa khởi động lại
GONE_READS = 2                        # phải thấy iPhone VẮNG khỏi USB chừng này lần liền mới tin là đã tắt (usbmux trục trặc cũng trả «vắng»)


# Dấu «ĐÃ ĐẶT English, CHƯA khởi động lại» theo từng iPhone: {udid: {"boot": giờ khởi động lúc đặt (iosdev.boot_time) | None, "at": giờ máy
# tính}}. Khoá ngôn ngữ của lockdown đọc lại ra ngay giá trị vừa ghi, nên chỉ đọc nó thì máy đặt rồi mà chưa khởi động lại (có mật mã, lệnh
# khởi động lại hỏng, bị dừng giữa chừng) bị coi là đã English. Dấu chỉ xoá khi thấy giờ khởi động ĐÃ ĐỔI.

def _pending_all() -> dict:
    import store
    v = store.get_settings().get("lang_pending")
    return dict(v) if isinstance(v, dict) else {}


def _pending_get(udid):
    v = _pending_all().get(str(udid))
    return v if isinstance(v, dict) else None


def _pending_put(udid, boot, shown=""):
    """Ghi dấu: `boot` = giờ khởi động lúc đặt, `shown` = ngôn ngữ máy ĐANG HIỆN lúc đặt (lockdown từ giờ đọc ra «en», nên chỉ dấu còn nhớ
    máy thật sự đang hiện tiếng gì cho tới khi khởi động lại). Đọc-sửa-ghi trong khoá của store (nhiều máy cùng ghi không mất dấu)."""
    import store

    def put(s):
        d = s.get("lang_pending") if isinstance(s.get("lang_pending"), dict) else {}
        d[str(udid)] = {"boot": boot, "at": round(time.time()), "shown": str(shown or "")}
        s["lang_pending"] = d
    store.update_settings(put)


def _pending_drop(udid):
    import store
    if str(udid) not in _pending_all():
        return

    def drop(s):
        d = s.get("lang_pending") if isinstance(s.get("lang_pending"), dict) else {}
        d.pop(str(udid), None)
        s["lang_pending"] = d
    store.update_settings(drop)


REBOOT_MARGIN = 60.0    # giây: giờ khởi động phải MUỘN hơn mốc cũ chừng này mới tính là đã khởi động lại (đọc lệch vài giây / đồng hồ chỉnh ≠ khởi động lại)


def _iso_ts(v):
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(v)).timestamp()
    except Exception:
        return None


def _later(boot, ref) -> bool:
    """Giờ khởi động `boot` muộn hơn mốc `ref` (chuỗi ISO, hoặc số giây) quá REBOOT_MARGIN. Không đọc được → False (coi như CHƯA khởi động lại)."""
    a = _iso_ts(boot)
    b = ref if isinstance(ref, (int, float)) else _iso_ts(ref)
    return a is not None and b is not None and a > b + REBOOT_MARGIN


def _rebooted_since(mark: dict, boot) -> bool:
    """iPhone đã khởi động lại kể từ lúc ghi dấu `mark` chưa (`boot` = giờ khởi động hiện tại, iosdev.boot_time). So THỜI GIAN có biên, không
    so chuỗi y hệt: lệch một giây không được làm mất dấu (mất dấu là máy còn hiện tiếng cũ mà bị coi là English)."""
    if not boot:
        return False
    if mark.get("boot"):
        return _later(boot, mark["boot"])
    try:                                              # lúc ghi dấu không đọc được giờ khởi động → so với giờ ghi dấu (giờ máy tính)
        return _later(boot, float(mark.get("at") or 0) - REBOOT_MARGIN + 5)
    except Exception:
        return False


def shown_language(udid) -> str:
    """Ngôn ngữ máy ĐANG HIỆN theo hiểu biết của tool: còn dấu «chưa khởi động lại» thì là ngôn ngữ lúc đặt (lockdown đã đọc ra «en»), không
    thì ngôn ngữ đọc qua lockdown."""
    if restart_pending(udid):
        return (_pending_get(udid) or {}).get("shown") or "?"     # không nhớ đang hiện gì → «?» (không coi là tiếng đọc được)
    return iosdev.get_language(udid)


def restart_pending(udid) -> bool:
    """iPhone còn mang dấu «đã đặt English, chưa khởi động lại» (tự xoá dấu khi thấy máy đã khởi động lại)."""
    mark = _pending_get(udid)
    if not mark:
        return False
    if _rebooted_since(mark, _read_boot(udid, None, 2)):        # vừa Mount xong dịch vụ developer có lúc chưa trả lời → đọc lại
        _pending_drop(udid)
        return False
    return True


BOOT_TRIES = 6           # lần đọc giờ khởi động (cách 3 giây) ngay sau khi máy lên lại: dịch vụ developer vừa mount có lúc chưa trả lời
                         # (đo thật 2026-12-19 trên máy phụ: đọc hụt ngay sau mount, vài phút sau đọc 3/3 lần ra cùng một giây)


def _read_boot(udid, abort=None, tries=1):
    """Giờ khởi động (iosdev.boot_time), đọc tối đa `tries` lần cách 3 giây khi đọc hụt; vẫn hụt → None."""
    n = max(1, int(tries))
    for k in range(n):
        b = iosdev.boot_time(udid)
        if b or k == n - 1:
            return b
        stepexec._sleep(3.0, abort)


def _wait_usb(udid, want: bool, wait: float, abort=None, reads=1) -> bool:
    """Chờ tới khi iPhone `udid` có mặt (want=True) / vắng (want=False) trên USB `reads` lần LIỀN, tối đa `wait` giây."""
    end, hits = time.time() + wait, 0
    while True:
        hits = hits + 1 if iosdev.present(udid) == want else 0
        if hits >= reads:
            return True
        if time.time() >= end:
            return False
        stepexec._sleep(2.0, abort)


def _reboot(nav, udid, boot_before, abort=None, log=print):
    """Khởi động lại iPhone qua USB rồi đưa về trạng thái dùng được: chờ tắt (vắng GONE_READS lần liền) → chờ lên lại → đóng kết nối chụp màn
    cũ → chờ lockdown nhận máy tính → mount lại DDI → KIỂM giờ khởi động đã đổi (máy thật sự đã khởi động lại) → mở app Cài đặt qua USB (qua
    màn khoá của máy không mật mã — đo thật 2026-12-19, iPhone 8 iOS 16.7.9: nút Home của AssistiveTouch bấm 2 lần vẫn đứng ở «Press home to
    open», mở app qua USB thì vào thẳng) → chờ board nối lại Bluetooth. Hỏng → ném Failed."""
    log("Khởi động lại iPhone qua USB để áp dụng English (1–2 phút)…")
    ok, why = iosdev.restart(udid)
    boot_after = None
    for cycle in range(2):
        # lệnh báo hỏng (vd hết giờ) mà máy vẫn có thể đang tắt → vẫn chờ một lúc xem máy có biến khỏi USB không
        if not _wait_usb(udid, False, RESTART_GONE if ok else 20.0, abort, reads=GONE_READS):
            raise Failed("đã ra lệnh khởi động lại mà iPhone không tắt%s — khởi động lại tay, mở khoá, bấm «Mount»" % ("" if ok else " (%s)" % why))
        if not _wait_usb(udid, True, RESTART_BACK, abort):
            raise Failed("iPhone khởi động lại mà %d phút chưa thấy lên lại trên USB (kiểm tra cáp)" % max(1, int(RESTART_BACK // 60)))
        try:
            import fastshot
            fastshot.close(udid)                     # kết nối chụp màn cũ đã chết theo máy — lần chụp sau mở lại
        except Exception:
            pass
        end = time.time() + AFTER_BOOT
        while not iosdev.is_trusted(udid):
            if time.time() >= end:
                raise Failed("iPhone đã lên lại nhưng chưa nhận máy tính qua USB — mở khoá iPhone, bấm «Mount»")
            stepexec._sleep(3.0, abort)
        if not iosdev.ddi_mounted(udid):
            m = iosdev.mount_ddi(udid)
            if not m.get("ok"):
                raise Failed("iPhone đã lên lại nhưng mount lại DDI không được: %s" % m.get("log"))
        boot_after = _read_boot(udid, abort, BOOT_TRIES)
        if not (boot_before and boot_after and not _later(boot_after, boot_before)):
            break
        # giờ khởi động KHÔNG đổi: lần «vắng» vừa rồi là usbmux trục trặc chứ máy chưa tắt — chờ máy tắt thật thêm một vòng
        log("iPhone chưa thật sự khởi động lại (giờ khởi động không đổi) — chờ thêm")
    else:
        raise Failed("iPhone chưa thật sự khởi động lại (giờ khởi động không đổi) — khởi động lại tay, mở khoá, bấm «Mount»")
    if not boot_after:
        log("không đọc được giờ khởi động để kiểm lại — dựa vào việc đã thấy iPhone tắt rồi lên lại")
    end, last = time.time() + UNLOCK_WAIT, ""
    while True:                                  # qua màn khoá: mở app Cài đặt qua USB
        try:
            nav.e.relaunch(PREFS)
            break
        except stepexec.Aborted:
            raise
        except Exception as e:
            last = str(e) or e.__class__.__name__
        if time.time() >= end:
            raise Failed("iPhone đã lên lại nhưng chưa mở được app qua USB (%s) — mở khoá iPhone" % last)
        stepexec._sleep(5.0, abort)
    h = getattr(nav, "h", None)
    if h is not None and hasattr(h, "wait_connected") and not h.wait_connected(BT_WAIT):
        log("board chưa nối lại Bluetooth với iPhone sau khi khởi động lại — các bước bấm sau đó có thể hỏng")
    if not iosdev.ddi_mounted(udid):
        # (không đọc được giờ khởi động mà usbmux báo «vắng» nhầm: DDI mount lúc máy chưa tắt thật, máy tắt sau đó làm mất) → mount lại
        m = iosdev.mount_ddi(udid)
        if not m.get("ok"):
            raise Failed("sau khi khởi động lại, mount lại DDI không được: %s" % m.get("log"))


def ensure_english(nav, udid, abort=None, log=print, keep=("en",)) -> dict:
    """Đưa iPhone về ngôn ngữ English khi ngôn ngữ đang đặt không nằm trong `keep`, hoặc khi máy còn mang dấu «đã đặt English, chưa khởi
    động lại» — HOÀN TOÀN qua cáp USB, không đọc màn hình (iPhone để tiếng gì cũng làm được, kể cả tiếng mà bộ đọc chữ không đọc nổi): đặt
    ngôn ngữ (lockdown) → ghi dấu → khởi động lại (_reboot: chờ, mount, kiểm giờ khởi động, qua màn khoá, chờ Bluetooth) → xoá dấu. iOS chỉ
    đổi chữ sau khi khởi động lại.
    Máy có mật mã / không đọc được có mật mã hay không: chỉ ĐẶT English, KHÔNG tự khởi động lại (khởi động lại xong tool không tự mở khoá
    được) → trả ok False, restart True; người khởi động lại xong thì lần sau dấu tự xoá.
    Trả {"ok", "changed", "restart", "msg", "before"}. Lời trong msg / Failed không kèm «bấm nút nào» — bên gọi tự thêm. Hỏng → ném Failed."""
    import store
    before = iosdev.get_language(udid)
    if not before:
        raise Failed("không đọc được ngôn ngữ của iPhone qua USB (máy đã tin cậy máy tính này chưa?)")
    base = iosdev.base_lang(before)
    pending = restart_pending(udid)
    # ngôn ngữ máy ĐANG HIỆN: còn dấu thì là ngôn ngữ lúc đặt (lockdown đã đọc ra «en» từ lúc đặt, dù chưa khởi động lại)
    shown = (_pending_get(udid) or {}).get("shown") or "" if pending else before     # còn dấu mà không nhớ đang hiện gì → "" (KHÔNG coi là «en»)
    if base in keep and not pending:
        return {"ok": True, "changed": False, "restart": False, "msg": "ngôn ngữ đã là %s" % before, "before": before}
    if pending and shown and iosdev.base_lang(shown) in keep:
        # (nút «Con trỏ»: máy đang hiện tiếng tool đọc được — đã đặt English chờ khởi động lại thì cứ để đó, không bắt khởi động lại ở đây)
        return {"ok": True, "changed": False, "restart": False, "msg": "ngôn ngữ đang hiện là %s" % shown, "before": shown}
    boot = _read_boot(udid, abort, 2)
    if base != "en":
        # ghi dấu TRƯỚC khi đặt: đặt xong mà không ghi được dấu (tệp cài đặt bị giữ) thì lần sau lockdown đọc ra «en» và máy bị coi là đã English
        # dù chưa khởi động lại. Dấu có mà đặt hỏng thì vô hại (lần sau vẫn thấy tiếng cũ → đặt lại) — vẫn gỡ cho sạch.
        _pending_put(udid, boot, before)
        r = iosdev.set_language(udid, "en")
        if not r.get("ok"):
            if not pending:
                try:
                    _pending_drop(udid)
                except (OSError, store.DataError):     # (DataCorrupt không phải OSError: không được che mất lời «không đặt được ngôn ngữ»)
                    pass
            raise Failed("không đặt được ngôn ngữ English: %s" % r.get("log"))
        log("iPhone đang để ngôn ngữ «%s» → đã đặt English" % before)
    else:
        log("iPhone đã được ĐẶT English nhưng chưa khởi động lại để áp dụng")
    pw = iosdev.has_passcode(udid)
    if pw is not False:
        msg = "đã đặt English nhưng iPhone %s nên tool không tự khởi động lại — khởi động lại iPhone, mở khoá, bấm «Mount»" % (
            "có mật mã" if pw else "không đọc được có mật mã hay không")
        log(msg)
        return {"ok": False, "changed": True, "restart": True, "msg": msg, "before": shown or "?"}
    if not iosdev.present(udid):
        raise Failed("đã đặt English nhưng iPhone không nối qua cáp USB nên không tự khởi động lại được — khởi động lại tay, mở khoá, bấm «Mount»")
    _reboot(nav, udid, boot, abort, log)
    _pending_drop(udid)
    after = iosdev.get_language(udid)
    if iosdev.base_lang(after) != "en":
        raise Failed("khởi động lại xong mà ngôn ngữ đang đặt là «%s»" % (after or "?"))
    return {"ok": True, "changed": True, "restart": False, "msg": "đổi ngôn ngữ máy sang English (đã tự khởi động lại iPhone)", "before": before}


# ---------------------------------------------------------------- setup

def setup(nav, udid, abort=None, log=print, color="green") -> dict:
    """Cả quy trình «Setup» — BẤM MỘT LẦN: (1) ngôn ngữ English (qua USB, tự khởi động lại nếu cần — làm TRƯỚC để các bước sau đi trong
    Cài đặt tiếng Anh, tiếng mà bộ đọc chữ đọc đúng nhất), (2) con trỏ, (3) bàn phím, (4) bàn phím phần cứng, (5) xoá dữ liệu web konami.net
    của Safari (không đổi được ngôn ngữ trang đăng nhập mở từ game — xem SITE_DATA). Mỗi bước tự nhờ AI khi không
    thấy / bấm không ăn (nút gắn AI khi đã cấu hình); một bước hỏng KHÔNG chặn các bước sau — báo đủ bước nào xong, bước nào chưa.
    Trả {"ok", "msg", "changed", "failed", "restart", "pointer"} — `restart`: NGƯỜI phải tự khởi động lại iPhone (máy có mật mã);
    `pointer`: màu viền con trỏ đã đặt xong (bên gọi lưu cờ của máy), None nếu bước con trỏ chưa xong."""
    changed, failed, pointer, restart, lang_ok, before = [], [], None, False, False, ""
    try:
        lang = ensure_english(nav, udid, abort, log)
        before = lang.get("before") or ""
        lang_ok = bool(lang.get("ok"))
        if lang.get("changed") and lang_ok:
            changed.append(lang["msg"])
        if lang.get("restart"):
            restart = True
            failed.append("Ngôn ngữ — %s rồi bấm «Setup» lần nữa" % lang["msg"])
    except stepexec.Aborted:
        raise
    except Exception as e:                           # Failed, hoặc lỗi cổng serial / USB lọt ra — vẫn làm các bước sau
        failed.append("Ngôn ngữ — %s" % e)
    if not lang_ok:
        try:
            before = before or shown_language(udid)          # còn dấu «chưa khởi động lại» → ngôn ngữ lúc đặt, không phải «en» của lockdown
        except Exception:
            before = before or ""
    if not lang_ok and iosdev.base_lang(before) not in READABLE:
        # máy đang HIỆN một thứ tiếng mà các bước đi trong Cài đặt không đọc được (và chưa đổi được) → không đi bấm mò (mỗi bước còn tốn
        # vài lượt hỏi AI rồi vẫn hỏng): nói rõ để người vận hành sửa ngôn ngữ trước
        failed.append("Con trỏ, bàn phím — bỏ qua: iPhone đang để ngôn ngữ «%s» mà tool chỉ đọc được Cài đặt tiếng Anh / tiếng Việt" % (before or "?"))
    else:
        try:
            r = pointerfix.make_visible(nav, color=color, abort=abort, log=log)
        except stepexec.Aborted:
            raise
        except Exception as e:
            r = {"ok": False, "changed": [], "msg": "lỗi: %s" % e}
        changed += r.get("changed") or []
        if r.get("ok"):
            pointer = color
        else:
            failed.append("Con trỏ — %s" % r.get("msg"))
        for label, fn in (("Bàn phím", fix_keyboards), ("Bàn phím phần cứng", fix_hw_typing), ("Dữ liệu web KONAMI", clear_site_data)):
            try:
                changed += fn(nav, abort, log)
            except stepexec.Aborted:
                raise
            except Exception as e:                   # Failed, hoặc lỗi khác (cổng serial…) — không chặn bước sau
                failed.append("%s — %s" % (label, e))
    try:
        stepexec.exec_step(nav, {"type": "home"}, {}, abort)
    except stepexec.Aborted:
        raise
    except Exception:
        pass
    if failed:
        msg = ("Đã " + ", ".join(changed) + ". " if changed else "") + "CHƯA XONG: " + "; ".join(failed)
    else:
        msg = (("Đã " + ", ".join(changed)) if changed else
               "Máy đã sẵn sàng sẵn (ngôn ngữ English, con trỏ rõ, không có bàn phím Tiếng Việt, có English, bàn phím ngoài không tự viết hoa / tự sửa, "
               "không có dữ liệu web KONAMI cũ)")
    return {"ok": not failed, "msg": msg, "changed": changed, "failed": failed, "restart": restart, "pointer": pointer}


# ---------------------------------------------------------------- proxy

_PROXY = re.compile(r"^(?:https?://)?(?:(?P<u>[^:@/\s]+):(?P<p>[^@/\s]*)@)?(?P<h>[A-Za-z0-9.\-]+):(?P<port>\d{1,5})"
                    r"(?::(?P<u2>[^:\s]+):(?P<p2>\S+))?/?$")


def parse_proxy(text):
    """«máy chủ:cổng», «máy chủ:cổng:tên:mật khẩu», «tên:mật khẩu@máy chủ:cổng» (có hoặc không «http://») → dict; để trống → None
    (= tắt proxy). Sai dạng → ValueError."""
    s = str(text or "").strip()
    if not s:
        return None
    m = _PROXY.match(s)
    if not m:
        raise ValueError("proxy phải có dạng máy chủ:cổng, máy chủ:cổng:tên:mật khẩu hoặc tên:mật khẩu@máy chủ:cổng")
    port = int(m.group("port"))
    if not 1 <= port <= 65535:
        raise ValueError("cổng proxy phải từ 1 tới 65535")
    user = m.group("u") or m.group("u2") or ""
    pw = m.group("p") if m.group("u") else (m.group("p2") or "")
    for v in (m.group("h"), user, pw):
        if any(not (32 <= ord(c) <= 126) for c in v):
            raise ValueError("proxy chỉ được có chữ không dấu, số và ký hiệu thường")
    return {"host": m.group("h"), "port": port, "user": user, "password": pw or ""}


def show_proxy(p) -> str:
    """Proxy để HIỆN cho người xem — không bao giờ hiện mật khẩu."""
    if not p:
        return "tắt"
    return "%s:%d%s" % (p["host"], p["port"], (" (tên %s)" % p["user"]) if p.get("user") else "")


def _connected_row(nav, img):
    """Độ cao dòng mạng Wi-Fi ĐANG NỐI: dòng ngay dưới công tắc «Wi-Fi», có dấu ✓ xanh ở đầu. None = chưa nối mạng nào."""
    H, W = img.shape[:2]
    sw = None
    for ln in nav.e.text_lines(img) or []:
        if ln["y"] > TOP * H and ln["x"] < 0.4 * W and _is(str(ln.get("text") or ""), WIFI):
            sw = ln["y"]
            break
    if sw is None:
        return None
    y = int(sw + ROW_H * W)
    x0, x1 = int(0.06 * W), int(0.14 * W)
    patch = img[max(0, y - 20):y + 20, x0:x1].astype(int)
    b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
    blue = ((b > 180) & (r < 120) & (b - r > 80)).mean() if patch.size else 0
    return y if blue > 0.02 else None


def _caret(img, y):
    """Ô ở dòng `y` đang được chọn: có vạch nhập chữ XANH (dọc, mảnh) ở nửa phải của dòng."""
    H, W = img.shape[:2]
    patch = img[max(0, int(y) - 24):int(y) + 24, int(0.3 * W):int(0.97 * W)].astype(int)
    if patch.size == 0:
        return False
    b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
    blue = (b > 180) & (r < 110) & (b - r > 90)
    cols = blue.sum(axis=0)
    return int((cols >= 18).sum()) in range(1, 9)       # vài cột liền nhau xanh gần hết chiều cao dòng = vạch nhập (không phải chữ xanh)


def _focused(nav, pos, abort=None):
    """Ô ở dòng `pos` đang được chọn (có vạch nhập)? Vạch nhập NHẤP NHÁY (~0,5 s sáng / 0,5 s tắt — đo thật: chụp đúng nhịp tắt thì không
    thấy) → nhìn 4 lần cách nhau ~0,35 s. Chỉ tin vạch nhập: ô còn chữ cũ không có nghĩa là cú bấm vừa rồi chọn được nó (gõ khi ô KHÁC
    đang được chọn = điền nhầm ô)."""
    stepexec.park(nav)
    for _ in range(4):
        stepexec._sleep(0.35, abort)
        if _caret(nav.e.screenshot(), pos[1]):
            return True
    return False


def _fill(nav, row_alts, value, abort, what, img, secure=False):
    """Bấm vào ô nhập của dòng `row_alts` (tới khi THẤY vạch nhập ở dòng đó), xoá chữ cũ (⌘A rồi xoá lùi), gõ `value`.
    Không đọc lại ngay: ô của Cài đặt KHÔNG VẼ LẠI chữ vừa gõ cho tới khi chuyển sang ô khác (đo thật: gõ «abc» vào ô Máy chủ, ảnh chụp
    vẫn trống; bấm sang ô Cổng thì «abc» hiện ra) → set_proxy kiểm giá trị SAU KHI LƯU (mở lại trang proxy, đọc Máy chủ / Cổng)."""
    pos = _line(nav, img, row_alts)
    if not pos:
        raise Failed("không thấy ô «%s»" % what)
    W = img.shape[1]
    for _ in range(3):                                   # cú bấm vào ô có lúc không chọn được ô (đo thật: ô không có vạch nhập → gõ vào hư không)
        _tap(nav, int(FIELD_X * W), pos[1], "ô «%s»" % what)
        stepexec._sleep(0.6, abort)
        # ô MẬT KHẨU (bảo mật): ảnh chụp qua USB không thấy vạch nhập lẫn dấu chấm của nó (đo thật: luôn trắng, kể cả sau khi gõ) → không
        # kiểm được, bấm một lần rồi gõ; set_proxy báo rõ là mật khẩu không kiểm được
        if secure or _focused(nav, pos, abort):
            break
    else:
        raise Failed("bấm vào ô «%s» mà ô không được chọn (không thấy vạch nhập chữ)" % what)
    _step(nav, {"type": "combo", "keys": "gui a"}, abort, "chọn hết chữ cũ")
    _step(nav, {"type": "key", "name": "back"}, abort, "xoá chữ cũ")
    if value:
        _type(nav, value, abort, what)


def set_proxy(nav, proxy, abort=None, log=print) -> dict:
    """Đặt proxy HTTP cho mạng Wi-Fi đang nối (`proxy` = parse_proxy(...); None = tắt). Trả {"ok", "msg"}."""
    try:
        open_root(nav, abort, log)
        open_row(nav, WIFI, M_WIFI, abort, "Wi-Fi", log=log)
        if not seek(nav, WIFI, abort, ups=0):            # trang Wi-Fi có khi mở ra đã cuộn (đo thật) → về đầu trang, thấy công tắc Wi-Fi
            raise Failed("không thấy công tắc Wi-Fi ở đầu trang Wi-Fi")
        img = _look(nav, abort, 1.0)
        y = _connected_row(nav, img)
        if y is None:
            raise Failed("iPhone chưa nối mạng Wi-Fi nào")
        W = img.shape[1]
        for k in range(3):
            _tap(nav, int(INFO_X * W), y, "nút (i) của mạng đang nối")
            img2, ok = _wait_line(nav, M_NETWORK, abort, wait=6.0)
            if ok:
                break
            log("bấm (i) ở y=%d (lần %d) mà chưa vào trang của mạng — đang thấy: %s" % (
                y, k + 1, " | ".join(str(ln.get("text") or "") for ln in (nav.e.text_lines(img2) or [])[3:10])))
        else:
            raise Failed("bấm (i) mà không mở trang của mạng Wi-Fi")
        open_row(nav, PROXY_ROW, M_PROXY, abort, "Định cấu hình proxy", log=log)
        img = _look(nav, abort)
        if proxy is None:
            pos = _line(nav, img, OFF)
            if not pos:
                raise Failed("không thấy dòng «Tắt»")
            _tap(nav, pos[0], pos[1], "«Tắt»")
        else:
            for _ in range(3):                           # cú bấm có lúc không ăn (đo thật: ✓ vẫn ở «Tắt») → bấm lại tới khi hiện ô Máy chủ
                pos = _line(nav, img, MANUAL)
                if not pos:
                    raise Failed("không thấy dòng «Thủ công»")
                _tap(nav, pos[0], pos[1], "«Thủ công»")
                img, ok = _wait_line(nav, SERVER, abort, wait=4.0)
                if ok:
                    break
            else:
                raise Failed("chọn «Thủ công» mà không hiện ô Máy chủ")
            _fill(nav, SERVER, proxy["host"], abort, "Máy chủ", img)
            img = _look(nav, abort)
            _fill(nav, PORT, str(proxy["port"]), abort, "Cổng", img)
            img = _look(nav, abort)
            auth = _line(nav, img, AUTH)
            if not auth:
                raise Failed("không thấy dòng «Xác thực»")
            want = bool(proxy.get("user"))
            st = pointerfix.switch_state(img, auth[1])
            if st is None:
                raise Failed("không nhận ra công tắc «Xác thực»")
            if st != want:
                _tap(nav, int(pointerfix.SWITCH_X * W), auth[1], "công tắc «Xác thực»")
                stepexec._sleep(1.0, abort)
            if want:
                img, ok = _wait_line(nav, USERNAME, abort, wait=4.0)
                if not ok:
                    raise Failed("bật «Xác thực» mà không hiện ô Tên người dùng")
                _fill(nav, USERNAME, proxy["user"], abort, "Tên người dùng", img)
                img = _look(nav, abort)
                _fill(nav, PASSWORD, proxy.get("password") or "", abort, "Mật khẩu", img, secure=True)
        img = _look(nav, abort)
        save = _top_button(nav, img, SAVE)
        if not save:
            raise Failed("không thấy nút «Lưu» (nút AssistiveTouch có đang đè lên góc trên-phải không?)")
        _tap(nav, save[0], save[1], "«Lưu»")
        img, ok = _wait_line(nav, PROXY_ROW, abort, wait=6.0)
        if not ok:
            raise Failed("bấm «Lưu» mà không quay về trang của mạng Wi-Fi (máy chủ / cổng sai?)")
        val = _value_right_of(nav, img, ok)
        expect = OFF if proxy is None else MANUAL
        if not _is(val, expect):
            raise Failed("đã lưu mà dòng «Định cấu hình proxy» đang là «%s»" % (val or "?"))
        if proxy is not None:
            check_saved(nav, proxy, abort, log)
        stepexec.exec_step(nav, {"type": "home"}, {}, abort)
        note = " (mật khẩu KHÔNG kiểm được — ảnh chụp không thấy ô mật khẩu; proxy báo sai mật khẩu thì đặt lại)" if proxy and proxy.get("password") else ""
        return {"ok": True, "msg": "Đã %s proxy cho mạng Wi-Fi đang nối%s%s" % (
            "tắt" if proxy is None else "đặt", "" if proxy is None else ": " + show_proxy(proxy), note)}
    except Failed as e:
        return {"ok": False, "msg": "Chưa xong: %s" % e}


def _squash(s) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def check_saved(nav, proxy, abort=None, log=print):
    """Mở lại «Định cấu hình proxy» (đang ở trang của mạng Wi-Fi), ĐỌC máy chủ + cổng đã lưu, so với `proxy`, rồi quay lại KHÔNG lưu.
    (Lúc gõ không đọc lại được — xem _fill.) OCR có thể đọc lệch một ký tự của tên máy chủ → máy chủ so «gần đúng» (bỏ dấu chấm / gạch,
    khớp ≥ 80% ký tự theo thứ tự), cổng so đúng từng chữ số."""
    open_row(nav, PROXY_ROW, M_PROXY, abort, "Định cấu hình proxy", log=log)
    img, _ = _wait_line(nav, SERVER, abort, wait=4.0)
    srv, prt = _line(nav, img, SERVER), _line(nav, img, PORT)
    host = _squash(_value_right_of(nav, img, srv, x_min=0.3)) if srv else ""
    port = re.sub(r"\D", "", _value_right_of(nav, img, prt, x_min=0.3)) if prt else ""
    usr = _line(nav, img, USERNAME)
    user = _squash(_value_right_of(nav, img, usr, x_min=0.3)) if usr else ""
    back = _line(nav, img, "Back|Quay lại", top=0) or (int(0.08 * img.shape[1]), int(0.063 * img.shape[0]))
    ok, why = pointerfix.go_back(nav, img, abort, back)      # ⌘[ về trang gốc Cài đặt (xem go_back); không bấm «Lưu»: không đổi gì
    if not ok:
        raise Failed("bấm «Quay lại» không được: %s" % why)
    bad = []
    if port != str(proxy["port"]) or not _near(host, proxy["host"]):
        bad.append("máy chủ «%s», cổng «%s» (cần %s:%d)" % (host or "?", port or "?", proxy["host"], proxy["port"]))
    if proxy.get("user") and not _near(user, proxy["user"]):
        bad.append("tên đăng nhập «%s» (cần %s)" % (user or "?", proxy["user"]))
    if bad:
        raise Failed("ĐÃ LƯU nhưng đọc lại sai: %s — proxy sai đang bật trên máy (mạng có thể mất): đặt lại, hoặc để trống ô Máy chủ để tắt"
                     % "; ".join(bad))
    log("đọc lại proxy đã lưu: %s:%s%s" % (host, port, (" tên %s" % user) if user else ""))


def _near(read, want) -> bool:
    """Chữ OCR đọc lại `read` khớp `want` «gần đúng» (OCR hay lệch một ký tự): bỏ dấu chấm / gạch / khoảng trắng, giống ≥ 80%."""
    a, b = re.sub(r"[.\-]", "", _squash(read)), re.sub(r"[.\-]", "", _squash(want))
    return bool(b) and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _value_right_of(nav, img, pos, x_min=0.55):
    """Chữ ở NỬA PHẢI của dòng `pos` (giá trị của dòng / chữ đã gõ trong ô)."""
    W = img.shape[1]
    return " ".join(str(ln.get("text") or "") for ln in nav.e.text_lines(img) or []
                    if abs(ln["y"] - pos[1]) <= 25 and ln["x"] > max(x_min * W, pos[0] + 0.12 * W))
