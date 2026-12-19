"""
pointerfix.py — LÀM RÕ CON TRỎ trên iPhone (nút «Con trỏ» ở trang Máy & board): tự vào Cài đặt → Trợ năng → Điều khiển con trỏ rồi
  • bật «Tăng độ tương phản»,
  • TẮT «Tự động ẩn con trỏ» (con trỏ ẩn đi lúc đứng yên → bộ dò mất dấu, cú bấm đầu tiên chỉ «đánh thức» con trỏ),
  • chọn Màu viền nổi (mặc định Lục).

Vì sao: máy đặt NẰM NGANG (để hộp thông báo của iOS nằm ngang theo game — đọc chữ nhanh + đúng hơn) thì iOS vẽ con trỏ thành chấm xám
TỐI, chìm hẳn trên nền đen của game (đo thật, eFootball trên iPhone 8: bộ dò nhìn 34 lần không thấy, 3/3 lần bấm hỏng). Có viền màu
thì con trỏ nổi trên cả nền tối của game lẫn nền trắng của Cài đặt (bộ dò nhận con trỏ có viền — xem Eyes.POINTER_MAX).

Đi bằng chính các bước của kịch bản (stepexec) nên dùng được mọi thứ chúng đã có (chờ chữ, lướt tìm, bấm có kiểm). Tên mục ghi cả tiếng
Việt lẫn tiếng Anh; RapidOCR hay đọc mất chữ «Đ» đầu dòng và dấu cuối («Điều khiển con trỏ» → «iéu khién con tr») nên có thêm cách viết
cụt. Công tắc: đọc màu tại chỗ công tắc (xanh = bật) — chỉ bấm khi trạng thái khác mong muốn, rồi kiểm lại.
"""
from __future__ import annotations
import time

import stepexec

# Mở app Cài đặt (tắt hẳn rồi mở mới, qua USB) theo MÃ app trước: tên hiển thị đổi theo ngôn ngữ máy («設定», «Réglages»…), mã thì không.
SETTINGS_APP = ("com.apple.Preferences", "Cài đặt", "Settings")
ACCESSIBILITY = "Trợ năng|Accessibility"
POINTER_PAGE = "Điều khiển con trỏ|iều khiển con tr|Pointer Control"
CONTRAST = "Tăng độ tương phản|tương phản|Increase Contrast"      # đo thật: RapidOCR đọc «Táng á tuong phán»
AUTO_HIDE = "Tự động ẩn con trỏ|ẩn con tr|Automatically Hide Pointer"
BORDER_ROW = "Trắng|White"                       # có trên trang Màu
SETTINGS_TITLE = "Cài đặt|Cai dat|Settings"
COLOR_ROW = "Màu|Colour|Color"
COLORS = {"green": "Lục|Green", "yellow": "Vàng|Yellow", "red": "Đỏ|Red", "orange": "Cam|Orange", "blue": "Lam|Blue"}     # (không có Trắng: bộ dò nhận con trỏ theo SẮC ĐỘ của viền — Eyes.RING_HUES)
SWITCH_X = 0.847        # tâm công tắc theo bề ngang màn hình Cài đặt (iPhone 8: 635 / 750) — Cài đặt của iPhone luôn dọc
SWITCH_DY = 26          # nửa chiều cao vùng xét màu công tắc (px ảnh ×2)


class Failed(Exception):
    pass


def _step(nav, st, abort, what):
    ok, why, acted = stepexec.exec_step(nav, st, {}, abort)
    if not ok:                                       # không thấy chữ / bấm không ăn → hỏi AI (khi máy có nav.step_helper — xem aiscreen.step_helper)
        ok, why, _, _ = stepexec.ai_rescue(nav, st, {}, abort, why, acted)
    if not ok:
        raise Failed("%s: %s" % (what, why))


def open_settings(nav, abort=None):
    """Tắt hẳn rồi mở mới app Cài đặt (qua USB): theo MÃ app trước; tên hiển thị chỉ thử khi app chưa chọn được theo cách trước (chắc chắn
    chưa đụng máy). Lỗi đường USB (hết giờ, rút cáp…) thì dừng luôn — các tên sau cũng đi đúng đường đó, thử nữa chỉ tốn thêm thời gian."""
    last = None
    for app in SETTINGS_APP:
        ok, why, acted = stepexec.exec_step(nav, {"type": "launch", "app": app, "fresh": True}, {}, abort)
        if ok:
            return
        last = why
        if acted:
            break
    raise Failed("không mở được Cài đặt: %s" % last)


def switch_state(img, y, W=None):
    """Công tắc ở hàng `y` đang BẬT (xanh lá)? True / False / None (không thấy công tắc). Xét vùng quanh tâm công tắc."""
    H, W = img.shape[:2]
    cx = int(SWITCH_X * W)
    x0, x1 = max(0, cx - int(0.07 * W)), min(W, cx + int(0.07 * W))
    y0, y1 = max(0, int(y) - SWITCH_DY), min(H, int(y) + SWITCH_DY)
    patch = img[y0:y1, x0:x1].astype(int)
    if patch.size == 0:
        return None
    b, g, r = patch[..., 0], patch[..., 1], patch[..., 2]
    green = ((g > 150) & (r < 140) & (b < 150) & (g - r > 50)).mean()
    if green > 0.25:
        return True
    gray = ((abs(r - g) < 14) & (abs(g - b) < 14) & (g > 200) & (g < 245)).mean()      # rãnh xám nhạt của công tắc tắt
    return False if gray > 0.08 else None


def _row_y(nav, alts, img):
    for a in stepexec.alternatives(alts):
        p = nav.e.find_text(a, img)
        if p:
            return p
    return None


BACK_KEY = "gui ["         # ⌘[ — trong Cài đặt iOS: về THẲNG TRANG GỐC (đo thật 2026-12-09, iPhone 8 iOS 16: từ Pointer Control và từ trang Colour đều về «Settings», ~1,5 s)
BACK_CHANGED = 0.02        # ảnh màn hình khác nhau quá tỉ lệ này sau khi nhấn phím = đã sang trang khác
SLIDE_MAX = 2.0            # giây: trang Cài đặt trượt vào có lúc ~1,5 s (đo thật) → lần nhìn đầu chờ đứng yên tối đa chừng này
BACK_WAIT = 2.5            # giây: chờ trang đổi sau khi nhấn phím, rồi mới bấm nút «‹»


def go_back(nav, img, abort=None, at=None):
    """Rời trang con của Cài đặt: ⌘[ đưa về THẲNG TRANG GỐC (không phải lùi một trang — đo thật); phím không ăn thì bấm nút «‹» (lùi một
    trang). Nên bên gọi phải NHÌN LẠI xem đang ở trang nào (goto_pointer_page / iphonesetup.open_root đều nhìn lại). Trả (ok, lý do).
    Nhấn ⌘[ TRƯỚC, không bấm nút «‹» ở thanh trên: iOS «hút» con trỏ vào nút trên thanh điều hướng (con trỏ biến mất, chỉ nút sáng lên)
    nên bộ đưa con trỏ không đo được nó — đo thật 2026-12-09: 34 lần nhìn không thấy con trỏ, lần nào cũng «không tới được vị trí cần
    bấm» (~20 s mỗi lần hỏng). Phím không làm màn hình đổi (iOS cũ / bàn phím chưa nối) → bấm nút `at` (mặc định góc trên-trái) như cũ."""
    try:
        sent = stepexec.hid(nav, "combo " + BACK_KEY)[2]     # ĐÚNG MỘT LẦN (h.do gửi lại khi board trả lời chậm → lùi hai trang)
    except Exception:
        sent = False
    end = time.time() + BACK_WAIT
    while sent and time.time() < end:                    # trang trượt về mất ~1,5 s (đo thật) → nhìn lặp tới BACK_WAIT
        stepexec._sleep(0.5, abort)
        try:
            if nav.e.changed_fraction(img, nav.e.screenshot()) > BACK_CHANGED:
                return True, ""
        except Exception:
            break
    H, W = img.shape[:2]
    x, y = at or (int(0.08 * W), int(0.063 * H))
    ok, why, _ = stepexec._tap(nav, int(x), int(y))
    return ok, why


def _open(nav, text, expect, abort, what, tries=3):
    """Bấm dòng `text` (chưa thấy thì lướt tìm) rồi CHỜ thấy dòng `expect` của trang mới. Cú bấm có lúc không ăn (đo thật: báo đã bấm mà
    trang không mở) → còn thấy `text` mà chưa thấy trang mới thì bấm lại, tối đa `tries` lần."""
    for k in range(tries):
        _step(nav, {"type": "tap_text", "text": text, "scroll": "up", "timeout": 3}, abort, "mở %s" % what)
        _, pos = _find_row(nav, expect, abort, wait=8.0)
        if pos:
            return
    raise Failed("bấm «%s» %d lần mà trang không mở" % (what, tries))


def _title(nav, img) -> str:
    """Tiêu đề trang Cài đặt đang mở (dòng chữ ở giữa thanh trên cùng)."""
    H, W = img.shape[:2]
    return " ".join(str(ln.get("text") or "") for ln in nav.e.text_lines(img) or []
                    if 0.03 * H < ln["y"] < 0.09 * H and abs(ln["x"] - W / 2) < 0.22 * W)


def _big_title(nav, img) -> bool:
    """Trang GỐC của Cài đặt chưa cuộn: tiêu đề lớn «Cài đặt» nằm bên trái, DƯỚI thanh trên cùng (y ≈ 0,14 H). Chỉ nhận dòng ĐÚNG BẰNG
    «Cài đặt»: nhãn nút «‹ Cài đặt» ở góc trên-trái của trang con nằm TRONG thanh trên (y ≈ 0,063 H) nên bị loại theo y."""
    H, W = img.shape[:2]
    return any(_same(str(ln.get("text") or ""), SETTINGS_TITLE) and 0.09 * H < ln["y"] < 0.2 * H and ln["x"] < 0.45 * W
               for ln in nav.e.text_lines(img) or [])


def _same(text, alts) -> bool:
    """`text` ĐÚNG BẰNG một trong `alts` (sau khi chuẩn hoá) — để tiêu đề trang gốc «Cài đặt» không khớp nhầm «Cài đặt chung» (đo thật
    2026-12-08: Cài đặt mở lại ở trang Bàn phím, quay lại tới «Cài đặt chung» thì bị coi là trang gốc → lướt tìm «Trợ năng» 6 lần không thấy)."""
    t = stepexec.norm_text(text)
    return bool(t) and any(stepexec.norm_text(a) == t for a in stepexec.alternatives(alts))


def _is(text, alts) -> bool:
    t = stepexec.norm_text(text)
    return bool(t) and any(stepexec.norm_text(a) and stepexec.norm_text(a) in t for a in stepexec.alternatives(alts))


def goto_pointer_page(nav, abort=None, tries=6, log=print):
    """Tới trang «Điều khiển con trỏ» từ trang Cài đặt BẤT KỲ: iOS mở lại Cài đặt ở trang dở dang lần trước (đo thật: tắt hẳn rồi mở lại
    vẫn hiện thẳng trang Điều khiển con trỏ) → nhìn tiêu đề để biết đang ở đâu: trang gốc → bấm Trợ năng; trang Trợ năng → bấm Điều khiển
    con trỏ; trang khác → nút quay lại ở góc trên-trái. Cú bấm không ăn thì vòng sau tự bấm lại."""
    unsure = False                                       # đã nhìn lại một lần vì không đọc ra tiêu đề
    for _ in range(tries):
        # Nhìn MỘT lần (sau khi màn hình đứng yên) rồi đọc tiêu đề ngay; chỉ chờ chữ hiện thêm khi đã ở đúng trang con trỏ. Trước đây lần nào
        # cũng chờ tới 3 giây tìm các dòng của trang con trỏ, kể cả khi đang ở trang gốc / Trợ năng (đo thật 2026-12-09: mất ~3–4 giây mỗi trang).
        img, ys = _find_rows(nav, abort, wait=0.0)
        if ys:
            return
        title = _title(nav, img)
        log("Cài đặt đang ở trang «%s»" % (title or "?"))
        if _is(title, POINTER_PAGE):
            img, ys = _find_rows(nav, abort, wait=3.0)   # đã ở trang con trỏ, chữ chưa hiện xong → nhìn lại
            if ys:
                return
            continue
        # tiêu đề đã cho biết trang đang mở (đã vẽ xong) → dòng cần bấm không có trên màn hình thì lướt tìm ngay, không chờ thêm
        if _is(title, ACCESSIBILITY):
            _step(nav, {"type": "tap_text", "text": POINTER_PAGE, "scroll": "up", "timeout": 0}, abort, "mở Điều khiển con trỏ")
        elif _same(title, SETTINGS_TITLE) or _big_title(nav, img):
            _step(nav, {"type": "tap_text", "text": ACCESSIBILITY, "scroll": "up", "timeout": 0}, abort, "mở Trợ năng")
        elif not title.strip() and not unsure:
            # không đọc ra tiêu đề (ảnh chụp lúc trang còn trượt / chữ chưa vẽ xong) → nhìn lại một lần nữa rồi mới kết luận «trang khác»:
            # ⌘[ về thẳng trang gốc, bấm oan là phí cả một vòng
            unsure = True
            continue
        else:
            # trang con khác (vd Cảm ứng, Màu): «‹ Trợ năng» / «‹ Quay lại» ở góc trên-trái đều đưa về gần trang cần tới
            H, W = img.shape[:2]
            back = _row_y(nav, ACCESSIBILITY, img)
            ok, why = go_back(nav, img, abort, back if back and back[1] < 0.1 * H else None)
            if not ok:
                raise Failed("không quay lại được trang trước: %s" % why)
            stepexec._sleep(1.0, abort)
    raise Failed("không tới được trang Điều khiển con trỏ")


def _find_row(nav, alts, abort=None, wait=10.0):
    """Cất con trỏ ra góc (đừng che chữ) rồi tìm dòng `alts`; trang vừa mở có thể chưa hiện xong → nhìn lại tới `wait` giây.
    Trả (ảnh, (x, y) | None)."""
    end = time.time() + wait
    stepexec.park(nav)
    img = stepexec.settle(nav, abort, cap=SLIDE_MAX)     # lần nhìn đầu: lúc màn hình đã đứng yên (thường < 0,9 s)
    while True:
        if img is None:
            stepexec._sleep(0.6, abort)
            img = nav.e.screenshot()
        pos = _row_y(nav, alts, img)
        if pos or time.time() >= end:
            return img, pos
        img = None


ORDER = (CONTRAST, AUTO_HIDE, COLOR_ROW)        # ba dòng LIỀN NHAU, đúng thứ tự này, ở đầu trang Điều khiển con trỏ
ROW_H = 87.5 / 750      # khoảng cách hai dòng theo bề ngang màn hình (đo thật iPhone 8: y = 271, 358, 446)


def rows(nav, img):
    """Toạ độ y của ba dòng (ORDER) trên trang Điều khiển con trỏ, hoặc None. Bộ đọc chữ đọc mỗi lần một kiểu («Táng á tuong phán», «Táng d
    tung phán»…) → chỉ cần đọc ra MỘT dòng bất kỳ, hai dòng kia suy theo khoảng cách dòng cố định."""
    H, W = img.shape[:2]
    for k, alts in enumerate(ORDER):
        pos = _row_y(nav, alts, img)
        if pos and pos[1] > 0.1 * H:
            return [pos[1] + (j - k) * ROW_H * W for j in range(len(ORDER))]
    return None


def _find_rows(nav, abort=None, wait=10.0):
    end = time.time() + wait
    stepexec.park(nav)
    img = stepexec.settle(nav, abort, cap=SLIDE_MAX)     # lần nhìn đầu: lúc màn hình đã đứng yên (thường < 0,9 s)
    while True:
        if img is None:
            stepexec._sleep(0.6, abort)
            img = nav.e.screenshot()
        ys = rows(nav, img)
        if ys or time.time() >= end:
            return img, ys
        img = None


def ensure_switch(nav, k, want: bool, abort=None, log=print):
    """Công tắc của dòng thứ `k` (trong ORDER) về trạng thái `want`. Trả True nếu đã phải bấm."""
    label = stepexec.alternatives(ORDER[k])[0]
    for attempt in range(3):
        img, ys = _find_rows(nav, abort)
        if not ys:
            raise Failed("không thấy các dòng của trang Điều khiển con trỏ")
        y = int(ys[k])
        st = switch_state(img, y)
        if st is None:
            raise Failed("không nhận ra công tắc ở dòng «%s»" % label)
        if st == want:
            log("«%s»: %s" % (label, "bật" if want else "tắt"))
            return attempt > 0
        if attempt == 2:
            break
        ok, why, _ = stepexec._tap(nav, int(SWITCH_X * img.shape[1]), y)
        if not ok:
            raise Failed("bấm công tắc «%s» không được: %s" % (label, why))
        time.sleep(0.8)
    raise Failed("bấm công tắc «%s» mà nó không đổi" % label)


def _color_now(nav, img, row):
    """Chữ giá trị bên phải dòng «Màu» (vd «Lục», «Không có»)."""
    W = img.shape[1]
    vals = [ln for ln in nav.e.text_lines(img) or [] if abs(ln["y"] - row[1]) <= 25 and ln["x"] > 0.5 * W]
    return " ".join(str(ln.get("text") or "") for ln in vals)


def make_visible(nav, color="green", abort=None, log=print) -> dict:
    """Chạy cả quy trình. Trả {"ok", "msg", "changed"}. Lỗi giữa chừng → ok False kèm lý do (máy để nguyên ở màn hình đang dở)."""
    color = color if color in COLORS else "green"
    want = COLORS[color]
    changed = []
    # Con trỏ có thể ĐÃ có viền (chỉnh tay / lần chạy trước dở dang), hoặc sắp có viền ngay giữa quy trình (bấm «Quay lại» sau khi chọn màu)
    # → bộ dò nhận con trỏ cỡ có viền từ đầu.
    saved = (nav.e.POINTER_MAX, nav.e.RING_HUE)
    nav.e.POINTER_MAX, nav.e.RING_HUE = nav.e.RING_MAX, None      # trong Cài đặt: màu viền có thể đang là màu khác / đang đổi → chỉ nới cỡ
    done = False
    try:
        open_settings(nav, abort)                        # mã app trước, rồi tên app theo ngôn ngữ của iPhone
        goto_pointer_page(nav, abort, log=log)
        if ensure_switch(nav, 0, True, abort, log):
            changed.append("bật Tăng độ tương phản")
        if ensure_switch(nav, 1, False, abort, log):
            changed.append("tắt Tự động ẩn con trỏ")
        img, ys = _find_rows(nav, abort)
        if not ys:
            raise Failed("không thấy dòng «Màu»")
        row = (0, ys[2])
        now = stepexec.norm_text(_color_now(nav, img, row))
        if not any(stepexec.norm_text(a) and stepexec.norm_text(a) in now for a in stepexec.alternatives(want)):
            _open(nav, COLOR_ROW, BORDER_ROW, abort, "Màu")
            _step(nav, {"type": "tap_text", "text": want, "timeout": 6}, abort, "chọn màu")
            changed.append("đổi viền sang màu %s" % stepexec.alternatives(want)[0])
            # KHÔNG quay lại trang Điều khiển con trỏ: iOS lưu màu ngay lúc chọn và bước kế là về màn hình chính. (Trước đây bấm «Quay lại»
            # trên thanh trên: con trỏ không bấm tới được nút trên thanh điều hướng — xem go_back — và bản tiếng Anh nút đó ghi «Pointer
            # Control» chứ không phải «Back» → bước này hỏng / lướt tìm 15 lần.)
            _find_row(nav, want, abort, wait=2.0)                    # chờ trang Màu vẽ xong lựa chọn mới
        else:
            log("Màu viền: đã là %s" % stepexec.alternatives(want)[0])
        stepexec.exec_step(nav, {"type": "home"}, {}, abort)
        nav.e.use_ring(color)                    # từ giờ phiên này chỉ nhận con trỏ mang đúng màu viền
        done = True
        return {"ok": True, "changed": changed,
                "msg": ("Đã " + ", ".join(changed)) if changed else "Con trỏ đã rõ sẵn (tương phản bật, không tự ẩn, có viền màu)"}
    except Failed as e:
        return {"ok": False, "changed": changed, "msg": "Chưa xong: %s" % e}
    finally:
        if not done:
            # hỏng / bị dừng giữa chừng: KHÔNG để phiên này ở chế độ «nới cỡ, không chặn màu» (chế độ đó bấm sai chỗ 1/30 lần ở bài thử vật
            # giả của test_nav) — trả lại đúng như trước khi chạy
            nav.e.POINTER_MAX, nav.e.RING_HUE = saved


def apply_device(nav, flag):
    """Áp cờ «pointer_ring» của máy (store) vào phiên vừa mở — mọi nơi tạo Nav cho một máy đều gọi (app, cầu nối AI chạy riêng, fleet)."""
    if flag:
        try:
            nav.e.use_ring(flag)
        except Exception:
            pass
    return nav
