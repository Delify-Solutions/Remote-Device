"""
Kiểm «làm rõ con trỏ» (pointerfix.py) và bộ dò con trỏ có VIỀN MÀU (Eyes.POINTER_MAX) — ảnh vẽ giả, không cần iPhone:
    ./.venv/bin/python app/tests/test_pointerfix.py
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import numpy as np
import cv2
import pointerfix
from eyes import Eyes

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def settings_page():
    """Trang Cài đặt giả 750×1334 (nền xám nhạt, các hàng trắng) với hai công tắc: hàng y=271 BẬT (xanh lá), hàng y=358 TẮT."""
    img = np.full((1334, 750, 3), (247, 242, 242), np.uint8)
    cv2.rectangle(img, (32, 228), (718, 490), (255, 255, 255), -1)
    cv2.rectangle(img, (585, 241), (686, 301), (89, 199, 52), -1)          # BGR của xanh lá iOS
    cv2.circle(img, (655, 271), 27, (255, 255, 255), -1)
    cv2.rectangle(img, (585, 328), (686, 388), (234, 233, 233), -1)        # rãnh xám nhạt
    cv2.circle(img, (615, 358), 27, (255, 255, 255), -1)
    return img


def main():
    print("[công tắc của Cài đặt]")
    img = settings_page()
    ok(pointerfix.switch_state(img, 271) is True, "công tắc xanh lá → BẬT")
    ok(pointerfix.switch_state(img, 358) is False, "công tắc xám → TẮT")
    ok(pointerfix.switch_state(img, 447) is None, "hàng không có công tắc (dòng «Màu») → không đoán")
    big = cv2.resize(img, (1125, 2001))
    ok(pointerfix.switch_state(big, int(271 * 1.5)) is True and pointerfix.switch_state(big, int(358 * 1.5)) is False,
       "máy ×3 (vị trí công tắc theo tỉ lệ bề ngang)")

    print("\n[bộ dò nhận con trỏ có viền màu]")
    ref = np.full((750, 1334, 3), 10, np.uint8)                            # nền game tối
    e = Eyes.__new__(Eyes)
    D = Eyes.pointer_size(ref)

    def with_pointer(diam, ring=True):
        im = ref.copy()
        r = diam // 2
        if ring:
            cv2.circle(im, (600, 400), r, (60, 160, 60), -1)               # viền Lục
            cv2.circle(im, (600, 400), r - 10, (110, 110, 110), -1)        # lõi xám
        else:
            cv2.circle(im, (600, 400), r, (110, 110, 110), -1)
        return im
    found = e.pointer_blobs(ref, with_pointer(D, ring=False))
    ok(len(found) == 1 and abs(found[0][0] - 600) <= 2, "con trỏ thường (38px)", found)
    ring = Eyes.__new__(Eyes)
    ring.use_ring("green")                                                  # như gui.Manager.session với máy có cờ «pointer_ring»
    found = ring.pointer_blobs(ref, with_pointer(62))
    ok(len(found) == 1 and abs(found[0][0] - 600) <= 2, "máy ĐÃ bật viền màu: con trỏ ~62px (đo thật: viền Lục mặc định) → nhận", found)
    ok(ring.pointer_blobs(ref, with_pointer(62, ring=False)) == [] and ring.pointer_blobs(ref, with_pointer(D, ring=False)) == [],
       "máy có viền: vệt tròn XÁM (vật giả / icon / vật nhấp nháy — không mang màu viền) → không phải con trỏ, dù đúng cỡ")
    yellow = Eyes.__new__(Eyes); yellow.use_ring("yellow")
    ok(yellow.pointer_blobs(ref, with_pointer(62)) == [], "máy đặt viền Vàng mà vệt mang viền Lục → không nhận (đúng màu mới nhận)")
    loose = Eyes.__new__(Eyes); loose.POINTER_MAX, loose.RING_HUE = Eyes.RING_MAX, None
    ok(len(loose.pointer_blobs(ref, with_pointer(62))) == 1 and len(loose.pointer_blobs(ref, with_pointer(D, ring=False))) == 1,
       "trong lúc chỉnh Cài đặt (màu viền đang đổi): chỉ nới cỡ, không chặn màu")
    ok(ring.pointer_blobs(ref, with_pointer(int(D * 2.1))) == [], "vệt tròn to gấp ~2 lần con trỏ → không phải con trỏ")

    # Nút của hộp thoại iOS được PHỦ SÁNG khi con trỏ đi vào (đo thật: nút «Tiếp tục» của hộp «konami.net» 270×89px, cả nút đổi đều một
    # độ lệch màu) — con trỏ viền Lục nằm bên trong phải tách ra được (trước khi sửa: bị loại, bộ dò mất con trỏ 34 lần nhìn, bấm hỏng 3/3).
    dlg = np.full((750, 1334, 3), 40, np.uint8)
    cv2.rectangle(dlg, (667, 453), (937, 542), (205, 205, 205), -1)        # nút của hộp thoại
    lit = dlg.copy()
    cv2.rectangle(lit, (667, 453), (937, 542), (186, 186, 186), -1)        # nút sáng lên (lệch đều −19)
    cv2.circle(lit, (800, 498), 30, (60, 160, 60), -1)
    cv2.circle(lit, (800, 498), 20, (110, 110, 110), -1)
    found = ring.pointer_blobs(dlg, lit)
    ok(len(found) == 1 and abs(found[0][0] - 800) <= 3 and abs(found[0][1] - 498) <= 3,
       "máy có viền: con trỏ nằm TRONG nút hộp thoại đang được phủ sáng → vẫn tách ra được", found)

    # Nền sẵn MÀU VIỀN (sân cỏ, công tắc xanh): một vật giả XÁM nhấp nháy trên đó không được tính là mang màu viền
    pitch = ref.copy()
    cv2.rectangle(pitch, (540, 340), (660, 460), (60, 160, 60), -1)
    decoy = pitch.copy()
    cv2.circle(decoy, (600, 400), 31, (110, 110, 110), -1)
    ok(ring.pointer_blobs(pitch, decoy) == [], "máy có viền: vật giả xám trên nền XANH SẴN CÓ → không nhận (chỉ tính điểm ảnh đã đổi)")

    # Lõi con trỏ là xám TRONG: đè lên dải nền xám (dòng «Transfer data linked to…» của eFootball) thì lõi KHÔNG đổi so với ảnh nền,
    # chỉ còn cái vòng — đo thật: con trỏ hiện rõ mà bộ dò không thấy 3 lần nhìn liền (trước khi lấp lỗ)
    panel = np.full((750, 1334, 3), 10, np.uint8)
    cv2.rectangle(panel, (0, 317), (1334, 474), (32, 30, 30), -1)
    hollow = panel.copy()
    cv2.circle(hollow, (416, 382), 27, (60, 160, 60), 7)                  # ~61px như đo thật; chỉ có viền, lõi = đúng màu nền
    found = ring.pointer_blobs(panel, hollow)
    ok(len(found) == 1 and abs(found[0][0] - 416) <= 2 and abs(found[0][1] - 382) <= 2, "máy có viền: con trỏ RỖNG lõi (lõi trùng màu nền) → vẫn nhận", found)
    ring_decoy = panel.copy()
    cv2.circle(ring_decoy, (416, 382), 27, (110, 110, 110), 7)            # vòng XÁM rỗng (icon, vật nhấp nháy) — không mang màu viền
    ok(ring.pointer_blobs(panel, ring_decoy) == [], "vòng rỗng màu XÁM → vẫn không nhận (lấp lỗ không nới phép chặn màu)")
    big_ring = panel.copy()
    cv2.rectangle(big_ring, (300, 330), (700, 460), (60, 160, 60), 6)    # khung màu viền bao một vùng to (nút sáng viền) → không lấp thành khối
    ok(ring.pointer_blobs(panel, big_ring) == [], "khung màu viền bao vùng to hơn con trỏ → không lấp, không nhận")

    print("\n[nút «Con trỏ» hỏng giữa chừng → trả bộ dò về như cũ]")
    import stepexec

    class FakeNav:
        def __init__(self):
            self.e = Eyes.__new__(Eyes)
    saved_exec = stepexec.exec_step
    try:
        stepexec.exec_step = lambda nav, st, vars, abort=None: (False, "giả: không mở được", False)
        n = FakeNav()
        r = pointerfix.make_visible(n, color="green", log=lambda *a: None)
        ok(not r["ok"] and n.e.POINTER_MAX == Eyes.POINTER_MAX and n.e.RING_HUE is None, "máy thường: hỏng → vẫn 1,5·D, không chặn màu", r)
        n = FakeNav(); n.e.use_ring("green")
        pointerfix.make_visible(n, color="green", log=lambda *a: None)
        ok(n.e.POINTER_MAX == Eyes.RING_MAX and n.e.RING_HUE == Eyes.RING_HUES["green"],
           "máy đã có viền: hỏng → vẫn CHẶN MÀU như trước (không kẹt ở chế độ «nới cỡ, không chặn màu»)")
    finally:
        stepexec.exec_step = saved_exec
    print("\n[«nếu thấy … thì bấm»: con trỏ đè lên chữ nút → cất con trỏ rồi nhìn lại]")

    class CoverNav:
        """Hộp «konami.net» đang mở; chữ «Tiếp tục» chỉ đọc được SAU KHI con trỏ được cất ra góc (lệnh «home»). Bấm xong thì hộp đóng."""
        def __init__(self):
            self.parked, self.closed, self.taps, self.buying = False, False, [], False
            nav = self

            class H:
                def send(self, cmd, wait=0.5):
                    if cmd == "home":
                        nav.parked = True
                    return "OK " + cmd

            class E:
                def screenshot(self):
                    return np.zeros((750, 1334, 3), np.uint8)

                def read_text(self, img=None, **kw):
                    return "" if nav.closed else '"konami.net" để đăng nhập Hủy'

                def find_text(self, a, img=None):
                    if nav.closed:
                        return None
                    if "konami" in a:
                        return (666, 316)
                    return (803, 498) if nav.parked and stepexec.norm_text(a) == "tiep tuc" else None

                def text_lines(self, img=None):
                    return []
            self.h, self.e = H(), E()
    saved_tap, saved_sleep = stepexec._tap, stepexec._sleep
    try:
        def fake_tap(nav, x, y, verify=None, abort=None, **kw):
            nav.taps.append((x, y)); nav.closed = True
            return True, "", True
        stepexec._tap, stepexec._sleep = fake_tap, (lambda sec, abort=None: None)
        n = CoverNav()
        r = stepexec.exec_step(n, {"type": "tap_if", "text": '"konami.net" để đăng nhập', "tap": "Tiếp tục", "timeout": 2, "repeat": 1}, {})
        ok(r[0] and n.parked and n.taps == [(803, 498)], "thấy hộp, chưa đọc ra nút → cất con trỏ → đọc ra «Tiếp tục» → bấm đúng chỗ", (r, n.taps))

        def ignored_once(nav, x, y, verify=None, abort=None, **kw):
            # cú bấm đầu KHÔNG ăn (hộp còn), con trỏ đứng lại trên chữ nút (che nó); cú bấm sau mới đóng hộp
            nav.taps.append((x, y)); nav.parked = False
            nav.closed = len(nav.taps) >= 2
            return True, "", True
        stepexec._tap = ignored_once
        n = CoverNav()
        r = stepexec.exec_step(n, {"type": "tap_if", "text": '"konami.net" để đăng nhập', "tap": "Tiếp tục", "timeout": 2, "repeat": 3}, {})
        ok(r[0] and n.taps == [(803, 498), (803, 498)],
           "bấm không ăn, con trỏ che chữ nút → cất con trỏ LẦN NỮA → đọc ra nút → bấm lại → hộp đóng", (r, n.taps))

        def never(nav, x, y, verify=None, abort=None, **kw):
            nav.taps.append((x, y)); nav.parked = False
            return True, "", True
        stepexec._tap = never
        n = CoverNav()
        r = stepexec.exec_step(n, {"type": "tap_if", "text": '"konami.net" để đăng nhập', "tap": "Tiếp tục", "timeout": 2, "repeat": 3}, {})
        ok(r[0] is False and len(n.taps) == 3 and "hộp thoại không đóng" in r[1],
           "bấm mãi không ăn → dừng sau đúng `repeat` lần, báo «hộp thoại không đóng» (không phải «không thấy nút»)", (r, n.taps))
    finally:
        stepexec._tap, stepexec._sleep = saved_tap, saved_sleep

    n = FakeNav()
    ok(pointerfix.apply_device(n, None) is n and n.e.RING_HUE is None, "máy không có cờ → giữ mặc định")
    pointerfix.apply_device(n, "green")
    ok(n.e.POINTER_MAX == Eyes.RING_MAX and n.e.RING_HUE == Eyes.RING_HUES["green"], "máy có cờ → nhận con trỏ viền, chặn theo màu")

    print("\n[cờ «con trỏ có viền» theo máy]")
    import store, tempfile, shutil
    saved = store.DEVICES_FILE
    tmp = tempfile.mkdtemp()
    try:
        store.DEVICES_FILE = os.path.join(tmp, "devices.json")
        store.save_devices([{"name": "iPhoneFarm-01", "udid": "u1", "label": "A"}])
        ok(store.device_flag("iPhoneFarm-01", "pointer_ring") is None and store.device_flag("khong-co", "pointer_ring") is None, "mặc định: chưa có cờ")
        store.set_device_flag("iPhoneFarm-01", "pointer_ring", "green")
        ok(store.device_flag("iPhoneFarm-01", "pointer_ring") == "green", "đặt cờ sau khi «Con trỏ» chạy xong")
        store.upsert_device("iPhoneFarm-01", "u1", "B")
        store.rename_device("iPhoneFarm-01", "iPhoneFarm-09")
        ok(store.device_flag("iPhoneFarm-09", "pointer_ring") == "green", "đổi nhãn / đổi tên board (cùng iPhone) vẫn giữ cờ")
        store.upsert_device("iPhoneFarm-09", "u2", "B")
        ok(store.device_flag("iPhoneFarm-09", "pointer_ring") is None, "gán iPhone KHÁC cho board → bỏ cờ (viền là cài đặt trên iPhone cũ)")
    finally:
        store.DEVICES_FILE = saved
        shutil.rmtree(tmp, ignore_errors=True)
    ok(e.pointer_blobs(ref, with_pointer(int(D * 0.4), ring=False)) == [], "chấm nhỏ hơn nhiều → không phải con trỏ")

    print("== go_back: ⌘[ trước, màn hình không đổi mới bấm nút «‹» ==")
    from unittest import mock
    import numpy as _np
    import eyes as _eyes

    class GB:
        def __init__(self, changes, do_fails=False):
            self.sent, self.taps, self.changes, self.do_fails = [], [], changes, do_fails
            self.page = _np.zeros((1334, 750, 3), _np.uint8)
            nav = self

            class H:
                def send(self, cmd, wait=0.5):
                    if nav.do_fails:
                        raise IOError("board rớt")
                    nav.sent.append(cmd)
                    if nav.changes:
                        nav.page = nav.page.copy(); nav.page[200:900, :] = 255      # sang trang khác
                    return "OK"
            self.h = H()

            class E:
                def screenshot(self):
                    return nav.page
                changed_fraction = staticmethod(_eyes.Eyes.changed_fraction)
            self.e = E()
    with mock.patch.object(pointerfix.stepexec, "_sleep", lambda *a, **k: None), \
         mock.patch.object(pointerfix.stepexec, "_tap", lambda nav, x, y, verify=None: (nav.taps.append((x, y)) or (True, "", True))):
        g = GB(changes=True)
        r = pointerfix.go_back(g, g.page)
        ok(r == (True, "") and g.sent == ["combo gui ["] and g.taps == [], "⌘[ làm trang đổi → xong, KHÔNG đưa con trỏ lên thanh trên", (r, g.sent, g.taps))
        g = GB(changes=False)
        r = pointerfix.go_back(g, g.page, at=(150, 84))
        ok(r[0] and g.sent == ["combo gui ["] and g.taps == [(150, 84)], "⌘[ không làm gì → bấm nút «‹» ở chỗ đã đọc được", (r, g.sent, g.taps))
        g = GB(changes=False)
        pointerfix.go_back(g, g.page)
        ok(g.taps == [(60, 84)], "không có chỗ đọc được → bấm góc trên-trái như cũ", g.taps)
        g = GB(changes=True, do_fails=True)
        r = pointerfix.go_back(g, g.page)
        ok(r[0] and g.taps == [(60, 84)], "gửi phím lỗi → vẫn bấm nút như cũ", (r, g.taps))
        g = GB(changes=False)
        pointerfix.go_back(g, g.page)
        ok(g.sent == ["combo gui ["], "⌘[ gửi ĐÚNG MỘT LẦN (không gửi lại khi trang chưa đổi — tránh lùi hai trang)", g.sent)
        g = GB(changes=False)
        late = {"n": 0}
        real_shot = g.e.screenshot

        def slow_shot():                                   # trang chỉ đổi ở lần nhìn thứ 3 (~1,5 s — như đo thật)
            late["n"] += 1
            if late["n"] == 3:
                g.page = g.page.copy(); g.page[200:900, :] = 255
            return real_shot()
        g.e.screenshot = slow_shot
        r = pointerfix.go_back(g, g.page)
        ok(r == (True, "") and g.taps == [], "trang đổi CHẬM (lần nhìn thứ 3) → vẫn nhận là đã quay lại, không bấm thêm nút", (r, g.taps, late))

    print("== goto_pointer_page: nhìn một lần rồi đọc tiêu đề; không đọc ra tiêu đề thì nhìn lại trước khi quay lại ==")

    def walk(titles, rows_at=None):
        """Chạy goto_pointer_page với chuỗi tiêu đề `titles` (mỗi lần nhìn một tiêu đề); thấy các dòng con trỏ ở lần nhìn thứ `rows_at`."""
        seen = {"look": 0, "waits": [], "steps": [], "backs": 0}
        img = _np.zeros((1334, 750, 3), _np.uint8)

        def rows(nav, abort=None, wait=10.0):
            seen["look"] += 1; seen["waits"].append(wait)
            return img, ([300, 388, 476] if rows_at and seen["look"] >= rows_at else None)

        def title(nav, im):
            return titles[min(seen["look"], len(titles)) - 1]
        with mock.patch.object(pointerfix, "_find_rows", rows), mock.patch.object(pointerfix, "_title", title), \
             mock.patch.object(pointerfix, "_big_title", lambda nav, im: False), mock.patch.object(pointerfix, "_row_y", lambda *a: None), \
             mock.patch.object(pointerfix, "_step", lambda nav, st, abort, what: seen["steps"].append(st["text"])), \
             mock.patch.object(pointerfix, "go_back", lambda nav, im, abort=None, at=None: (seen.__setitem__("backs", seen["backs"] + 1) or (True, ""))), \
             mock.patch.object(pointerfix.stepexec, "_sleep", lambda *a, **k: None):
            try:
                pointerfix.goto_pointer_page(object(), log=lambda *a: None)
                seen["ok"] = True
            except pointerfix.Failed:
                seen["ok"] = False
        return seen
    s = walk(["", "Accessibility"], rows_at=3)
    ok(s["ok"] and s["backs"] == 0 and s["steps"] == [pointerfix.POINTER_PAGE] and s["waits"][0] == 0.0,
       "lần đầu không đọc ra tiêu đề (trang còn trượt) → nhìn lại, KHÔNG ⌘[ về trang gốc; lần sau thấy «Accessibility» → bấm tiếp", s)
    s = walk(["", "", "Accessibility"], rows_at=4)
    ok(s["ok"] and s["backs"] == 1, "hai lần liền không đọc ra tiêu đề → mới coi là trang khác, quay lại (chỉ nhìn lại MỘT lần)", s)
    s = walk(["Xyz"] * 10)
    ok(s["ok"] is False and s["look"] == 6 and s["backs"] == 6, "trang lạ mãi → vẫn dừng sau `tries` vòng (không lặp vô hạn)", s)

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
