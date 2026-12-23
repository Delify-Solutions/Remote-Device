"""
Kiểm phần «Setup» / «Proxy» (iphonesetup.py) và đổi ngôn ngữ qua USB (iosdev.set_language) — ảnh vẽ giả, không cần iPhone:
    ./.venv/bin/python app/tests/test_iphonesetup.py
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import iphonesetup as S  # noqa: E402
import iosdev  # noqa: E402

FAILS = []


def ok(cond, msg, extra=None):
    print(("  ✓ " if cond else "  ✗ ") + msg + ("" if cond or extra is None else "  → %r" % (extra,)))
    if not cond:
        FAILS.append(msg)


class FakeE:
    def __init__(self, lines):
        self.lines = lines

    def text_lines(self, img=None):
        return [{"text": t, "x": x, "y": y} for t, x, y in self.lines]


class FakeNav:
    def __init__(self, lines):
        self.e = FakeE(lines)


def main():
    print("[proxy: đọc chuỗi người dùng nhập]")
    ok(S.parse_proxy("") is None and S.parse_proxy("   ") is None, "để trống → None (= tắt proxy)")
    ok(S.parse_proxy("1.2.3.4:8080") == {"host": "1.2.3.4", "port": 8080, "user": "", "password": ""}, "máy chủ:cổng")
    ok(S.parse_proxy("proxy.example.com:3128:alice:pw") == {"host": "proxy.example.com", "port": 3128, "user": "alice", "password": "pw"},
       "máy chủ:cổng:tên:mật khẩu")
    ok(S.parse_proxy("http://alice:pw@proxy.example.com:3128") == {"host": "proxy.example.com", "port": 3128, "user": "alice", "password": "pw"},
       "http://tên:mật khẩu@máy chủ:cổng")
    p = S.parse_proxy("h.example.com:80:u:p{{x}}")
    ok(p and p["password"] == "p{{x}}", "mật khẩu có «{{…}}» giữ nguyên văn (gõ qua biến, không bị hiểu là biến)", p)
    for bad, why in (("1.2.3.4", "thiếu cổng"), ("1.2.3.4:0", "cổng 0"), ("1.2.3.4:70000", "cổng > 65535"),
                     ("máy.chủ:80", "tên máy chủ có dấu"), ("h:80:u:mậtkhẩu", "mật khẩu có dấu (board không gõ được)"),
                     ("socks5://h.example.com:1080", "SOCKS — iOS không có, không được lưu thành proxy HTTP")):
        try:
            S.parse_proxy(bad)
            raised = False
        except ValueError:
            raised = True
        ok(raised, "sai dạng (%s) → báo lỗi, không đi đặt bừa" % why)
    shown = S.show_proxy(S.parse_proxy("1.2.3.4:8080:alice:topsecret"))
    ok("topsecret" not in shown and "1.2.3.4:8080" in shown and "alice" in shown, "chuỗi hiện cho người xem KHÔNG có mật khẩu", shown)
    ok(S.show_proxy(None) == "tắt", "không proxy → «tắt»")
    p = S.parse_proxy("h.example.com:80:alice:pa:ss")
    ok(p and p["user"] == "alice" and p["password"] == "pa:ss", "mật khẩu có dấu «:» vẫn giữ nguyên (giao diện ghép máy chủ:cổng:tên:mật khẩu)", p)

    print("\n[đọc lại sau khi lưu: so gần đúng]")
    ok(S._near("1.2.3.4", "1.2.3.4") and S._near("proxy.examp1e.com", "proxy.example.com"), "khớp đúng / OCR lệch một ký tự → vẫn khớp")
    ok(not S._near("", "alice") and not S._near("bob", "alice") and not S._near("5.6.7.8", "1.2.3.4"),
       "ô trống (chữ gõ không ăn) / sai hẳn → KHÔNG khớp (báo hỏng, không nói «xong»)")

    print("\n[vạch nhập chữ (ô đang được chọn)]")
    W, H = 750, 1334
    img = np.full((H, W, 3), 255, np.uint8)
    img[555:592, 683:687] = (246, 120, 40)            # vạch nhập xanh (BGR) ở cuối ô Máy chủ
    ok(S._caret(img, 573) is True, "vạch xanh dọc mảnh ở nửa phải dòng → ô đang được chọn")
    ok(S._caret(img, 655) is False, "dòng khác (Cổng) không có vạch → chưa chọn")
    word = np.full((H, W, 3), 255, np.uint8)
    word[560:586, 430:690] = (246, 120, 40)           # chữ xanh rộng (vd giá trị màu xanh) — không phải vạch nhập
    ok(S._caret(word, 573) is False, "mảng xanh RỘNG (chữ xanh) không bị nhận là vạch nhập")
    tick = np.full((H, W, 3), 255, np.uint8)
    tick[318:340, 650:680] = (246, 120, 40)           # dấu ✓ xanh thấp, rộng ở dòng «Thủ công»
    ok(S._caret(tick, 329) is False, "dấu ✓ xanh (thấp hơn chiều cao dòng) không bị nhận là vạch nhập")

    print("\n[nút «−» đỏ ở chế độ Sửa]")
    ed = np.full((H, W, 3), 255, np.uint8)
    ed[402:434, 69:101] = (58, 59, 235)               # chấm đỏ (BGR) tâm x=85 ở dòng y=418
    ok(abs(S._minus_x(ed, 418) - 85) <= 2, "tìm thấy chấm đỏ → bấm đúng tâm của nó", S._minus_x(ed, 418))
    ok(S._minus_x(np.full((H, W, 3), 255, np.uint8), 418) == int(S.MINUS_X * W), "không thấy chấm đỏ → chỗ đo sẵn")

    print("\n[nhận ra TRANG GỐC của Cài đặt]")
    blank = np.zeros((H, W, 3), np.uint8)
    ok(S._is_root(FakeNav([("Settings", 152, 180), ("Wi-Fi", 187, 663)]), blank), "tiêu đề LỚN «Settings» bên trái dưới thanh trên → trang gốc")
    ok(S._is_root(FakeNav([("Settings", 375, 85), ("Game Center", 238, 213)]), blank), "trang gốc đã cuộn: tiêu đề nhỏ giữa thanh trên → trang gốc")
    ok(not S._is_root(FakeNav([("Settings", 120, 84), ("Wi-Fi", 375, 82), ("Wi-Fi", 147, 241)]), blank),
       "trang Wi-Fi (nhãn nút «‹ Settings» ở góc trên-trái) KHÔNG phải trang gốc (trước đây nhận nhầm)")
    ok(S._is_root(FakeNav([("Cài đặt", 150, 180)]), blank), "máy đang tiếng Việt: «Cài đặt» cũng nhận")

    print("\n[đọc dòng chữ: bỏ qua thanh tiêu đề, ưu tiên khớp nguyên vẹn]")
    nav = FakeNav([("Keyboards", 375, 84), ("Hardware Keyboard", 190, 331), ("Keyboards", 132, 243)])
    ok(S._line(nav, blank, S.KEYBOARDS) == (132, 243), "«Keyboards» = dòng nội dung, không phải TIÊU ĐỀ trang trùng chữ", S._line(nav, blank, S.KEYBOARDS))
    nav = FakeNav([("Keyboard", 125, 302), ("Trackpad & Mouse", 184, 388)])
    ok(S._line(nav, blank, S.KEYBOARD) == (125, 302), "«Keyboard» khớp nguyên vẹn")
    nav = FakeNav([("Hardware Keyboard", 190, 331), ("Keyboard", 125, 500)])
    ok(S._line(nav, blank, S.KEYBOARD) == (125, 500), "có dòng khớp NGUYÊN VẸN thì lấy nó trước dòng chỉ CHỨA chữ đó")

    print("\n[danh sách bàn phím]")
    nav = FakeNav([("Keyboards", 375, 84), ("Edit", 688, 83), ("English (US)", 141, 243), (">", 678, 241), ("Emoji", 99, 331),
                   ("Vietnamese - Telex", 189, 418), ("Add New Keyboard...", 197, 488)])
    rows = S._kb_rows(nav, blank)
    ok([t for t, _, _ in rows] == ["English (US)", "Emoji", "Vietnamese - Telex"], "dòng bàn phím = giữa tiêu đề và «Add New Keyboard»", rows)
    ok(S._has(rows, S.VI_KB) == (189, 418) and S._has(rows, S.EN_KB) == (141, 243), "nhận bàn phím Tiếng Việt / English")
    ok(S._has([("Emoji", 99, 331)], S.VI_KB) is None, "Emoji không bị coi là bàn phím Tiếng Việt (giữ nguyên)")
    ok(S._top_button(nav, blank, S.EDIT) == (688, 83), "nút «Edit» góc trên-phải")
    sheet = FakeNav([("Back", 97, 135), ("Vietnamese", 375, 134), ("Done", 675, 135)])
    ok(S._top_button(sheet, blank, S.DONE) == (675, 135), "nút «Done» của TỜ trượt lên (thấp hơn thanh tiêu đề thường) vẫn nhận ra")

    print("\n[đổi ngôn ngữ qua USB]")
    saved = iosdev._run
    calls = []
    try:
        state = {"lang": "vi-VN"}

        def fake(args, timeout=30):
            calls.append(list(args))
            if args[:2] == ["lockdown", "language"]:
                if len(args) > 2 and not args[2].startswith("--"):
                    state["lang"] = args[2]
                    return 0, "", ""
                return 0, '"%s"' % state["lang"], ""
            return 1, "", "lạ"
        iosdev._run = fake
        r = iosdev.set_language("UDID", "en")
        ok(r["ok"] and r["changed"] and r["before"] == "vi-VN" and r["after"] == "en", "tiếng Việt → đặt English, báo «đã đổi» (phải khởi động lại)", r)
        calls.clear()
        r = iosdev.set_language("UDID", "en")
        ok(r["ok"] and not r["changed"] and not any(len(c) > 2 and c[2] == "en" for c in calls), "đã là English → không đặt lại, không bắt khởi động lại", (r, calls))
        state["lang"] = "en-VN"
        r = iosdev.set_language("UDID", "en")
        ok(r["ok"] and not r["changed"], "«en-VN» (English, vùng Việt Nam) cũng là English → không đổi", r)

        def broken(args, timeout=30):
            return 1, "", "Device is not paired."
        iosdev._run = broken
        r = iosdev.set_language("UDID", "en")
        ok(not r["ok"] and not r["changed"] and "tin cậy" in r["log"], "không đọc được ngôn ngữ → báo lỗi rõ, không đổi", r)
        state["lang"] = "vi-VN"

        def stuck(args, timeout=30):
            if len(args) > 2 and args[2] == "en":
                return 0, "", ""                           # công cụ báo xong mà máy vẫn tiếng Việt
            return 0, '"vi-VN"', ""
        iosdev._run = stuck
        r = iosdev.set_language("UDID", "en")
        ok(not r["ok"] and not r["changed"], "đặt xong mà đọc lại vẫn tiếng Việt → báo HỎNG (không tin lời công cụ)", r)
    finally:
        iosdev._run = saved

    print("\n[mã ngôn ngữ gốc, mật mã, có mặt trên USB]")
    ok([iosdev.base_lang(x) for x in ("en-VN", "en", "vi_VN", "zh-Hans-CN", '"ja-JP"', "", None)] == ["en", "en", "vi", "zh", "ja", "", ""],
       "«en-VN» → en, «vi_VN» → vi, «zh-Hans-CN» → zh, trống → trống")
    saved_run = iosdev._run
    try:
        for out, want in (('{"PasswordProtected": false, "ProductType": "iPhone10,1"}', False), ('{"PasswordProtected": true}', True),
                          ('{"ProductType": "iPhone10,1"}', None), ("", None)):
            iosdev._run = lambda args, timeout=30, o=out: (0 if o else 1, o, "")
            ok(iosdev.has_passcode("U") is want, "đọc mục «có mật mã» qua USB: %s" % (want,))
        iosdev._run = lambda args, timeout=30: (0, "", "") if args[:2] == ["diagnostics", "restart"] else (1, "", "lạ")
        ok(iosdev.restart("U")[0] is True, "lệnh khởi động lại qua USB (diagnostics restart)")
    finally:
        iosdev._run = saved_run
    import ios as iosmod
    saved_lc = iosmod.list_connected
    try:
        iosmod.list_connected = lambda: [{"udid": "00008020-ABC", "connection": "USB"}, {"udid": "WIFI1", "connection": "Network"}]
        ok(iosdev.present("00008020abc") and not iosdev.present("WIFI1") and not iosdev.present("KHAC"),
           "có mặt trên USB: so UDID không phân biệt «-» / hoa thường; máy nối qua Wi-Fi không tính")
    finally:
        iosmod.list_connected = saved_lc

    print("\n[đưa iPhone về English qua USB (không đọc màn hình): đặt → ghi dấu «chưa khởi động lại» → tự khởi động lại → kiểm giờ khởi động → qua màn khoá]")
    import stepexec
    saved = {k: getattr(iosdev, k) for k in ("get_language", "set_language", "has_passcode", "restart", "present", "is_trusted", "ddi_mounted",
                                             "mount_ddi", "boot_time")}
    saved_waits = (S.RESTART_GONE, S.RESTART_BACK, S.AFTER_BOOT, S.UNLOCK_WAIT, S.BT_WAIT)
    saved_pend = (S._pending_all, S._pending_put, S._pending_drop)
    real_sleep = stepexec._sleep
    PEND = {}

    class Dev:
        """iPhone giả nối USB. restart(): còn chạy `gone` lần hỏi, rồi tắt `back` lần hỏi, rồi lên lại với GIỜ KHỞI ĐỘNG mới (mất DDI).
        `glitch`: usbmux trục trặc báo «vắng» chừng ấy lần liền ngay sau lệnh khởi động lại (máy chưa tắt thật)."""
        def __init__(self, lang="vi-VN", passcode=False, gone=3, back=3, unlock_fail=0, restart_ok=True, reboots=True, glitch=0, usb=True, boot_lag=0):
            self.boot_lag = boot_lag
            self.lang, self.pending, self.passcode, self.restart_ok, self.reboots, self.usb = lang, None, passcode, restart_ok, reboots, usb
            self.gone, self.back, self.unlock_fail, self.glitch = gone, back, unlock_fail, glitch
            self.calls, self.state, self.ddi, self.n, self.boot = [], "up", True, 0, "2026-12-19T13:00:00+00:00"

        def install(self):
            iosdev.get_language = lambda u: self.lang
            iosdev.set_language = self.set_language
            iosdev.has_passcode = lambda u: self.passcode
            iosdev.restart = self.restart
            iosdev.present = self.present
            iosdev.is_trusted = lambda u: self.state != "down"
            iosdev.ddi_mounted = lambda u: self.ddi
            iosdev.mount_ddi = self.mount
            iosdev.boot_time = self.boot_time

        def boot_time(self, u):
            if self.state == "down":
                return None
            if self.boot_lag and self.boot.startswith("2026-12-19T15"):   # vừa lên lại: dịch vụ developer chưa trả lời vài lần đầu
                self.boot_lag -= 1
                return None
            return self.boot

        def set_language(self, u, lang="en"):
            self.calls.append("set " + lang)
            self.lang = lang                           # lockdown đọc lại ra NGAY giá trị vừa đặt (như máy thật)
            return {"ok": True, "changed": True, "log": "đã đặt"}

        def restart(self, u):
            self.calls.append("restart")
            if self.reboots:
                self.state, self.n = "going", 0
            return (True, "") if self.restart_ok else (False, "hết thời gian chờ")

        def present(self, u):
            if not self.usb:
                return False
            if self.state == "going" and self.glitch:
                self.glitch -= 1
                return False
            self.n += 1
            if self.state == "going" and self.n >= self.gone:
                self.state, self.n = "down", 0
            elif self.state == "down" and self.n >= self.back:
                self.state, self.ddi, self.boot = "up", False, "2026-12-19T15:00:00+00:00"
            return self.state != "down"

        def mount(self, u):
            self.calls.append("mount")
            self.ddi = True
            return {"ok": True, "log": "Đã mount DDI."}

    class DE:
        def __init__(self, dev):
            self.dev = dev

        def relaunch(self, app):
            self.dev.calls.append("open " + app)
            if self.dev.unlock_fail:
                self.dev.unlock_fail -= 1
                raise RuntimeError("SpringBoard chưa sẵn sàng")
            return app

    class DH:
        def __init__(self, dev, up=True):
            self.dev, self.up = dev, up

        def wait_connected(self, timeout=15.0):
            self.dev.calls.append("bt")
            return self.up

    class DNav:
        def __init__(self, dev, bt=True):
            self.e, self.h = DE(dev), DH(dev, bt)

    def run(dev, keep=("en",), bt=True, abort=None):
        dev.install()
        logs = []
        try:
            r = S.ensure_english(DNav(dev, bt), "UDID", abort=abort, log=logs.append, keep=keep); err = None
        except S.Failed as e:
            r, err = None, str(e)
        return r, err, logs
    FULL = ["set en", "restart", "mount", "open " + S.PREFS, "bt"]
    try:
        S._pending_all = lambda: dict(PEND)
        S._pending_put = lambda u, boot, shown="": PEND.__setitem__(str(u), {"boot": boot, "at": 0, "shown": shown})
        S._pending_drop = lambda u: PEND.pop(str(u), None)
        S.RESTART_GONE, S.RESTART_BACK, S.AFTER_BOOT, S.UNLOCK_WAIT, S.BT_WAIT = 0.5, 0.5, 0.5, 0.5, 0.1
        stepexec._sleep = lambda sec, abort=None: (_ for _ in ()).throw(stepexec.Aborted()) if abort and abort() else None
        d = Dev("en-VN")
        r, err, _ = run(d)
        ok(r and r["ok"] and not r["changed"] and d.calls == [], "đã là English («en-VN»), không mang dấu → không đụng gì, không khởi động lại", (r, d.calls))
        d = Dev("vi-VN")
        r, err, _ = run(d, keep=S.READABLE)
        ok(r and r["ok"] and not r["changed"] and d.calls == [], "nút «Con trỏ» (keep = English / Tiếng Việt): máy tiếng Việt → không đổi", (r, d.calls))
        d = Dev("ja-JP")
        r, err, logs = run(d)
        ok(r and r["ok"] and r["changed"] and not r["restart"] and r["before"] == "ja-JP" and d.calls == FULL and PEND == {},
           "máy tiếng Nhật → đặt English, TỰ khởi động lại, chờ lên lại, mount lại DDI, mở Cài đặt qua USB (qua màn khoá), chờ Bluetooth; xoá dấu",
           (r, err, d.calls, PEND))
        ok(any("ja-JP" in t for t in logs), "nhật ký nói rõ máy đang để ngôn ngữ gì", logs)
        for pw, what in ((True, "có mật mã"), (None, "không đọc được có mật mã hay không")):
            PEND.clear()
            d = Dev("vi-VN", passcode=pw)
            r, err, _ = run(d)
            ok(r and not r["ok"] and r["restart"] and r["changed"] and "restart" not in d.calls and what in r["msg"] and "UDID" in PEND,
               "máy %s → chỉ đặt English, KHÔNG tự khởi động lại; ghi dấu «chưa khởi động lại»" % what, (r, d.calls, PEND))
        # (máy có mật mã, đã đặt English lần trước) người CHƯA khởi động lại → lockdown đọc «en» nhưng vẫn phải báo, không coi là xong
        d = Dev("en", passcode=True)
        r, err, _ = run(d)
        ok(r and not r["ok"] and r["restart"] and "set en" not in d.calls and "UDID" in PEND,
           "đã ĐẶT English nhưng chưa khởi động lại (lockdown đọc «en», giờ khởi động chưa đổi) → KHÔNG coi là xong, vẫn báo khởi động lại", (r, d.calls))
        # người đã khởi động lại (giờ khởi động đổi) → dấu tự xoá, không làm gì thêm
        d = Dev("en", passcode=True)
        d.boot = "2026-12-19T16:30:00+00:00"
        r, err, _ = run(d)
        ok(r and r["ok"] and not r["changed"] and d.calls == [] and PEND == {}, "đã khởi động lại sau lúc đặt (giờ khởi động khác) → xoá dấu, không làm gì", (r, d.calls, PEND))
        PEND["UDID"] = {"boot": "2026-12-19T13:00:00+00:00", "at": 0, "shown": "ja-JP"}
        d = Dev("en", passcode=True)
        d.boot = "2026-12-19T13:00:01+00:00"
        r, err, _ = run(d)
        ok(r and not r["ok"] and r["restart"] and r["before"] == "ja-JP" and "UDID" in PEND,
           "giờ khởi động đọc ra lệch 1 giây → KHÔNG coi là đã khởi động lại (giữ dấu); báo máy đang hiện «ja-JP» chứ không phải «en» của lockdown", (r, PEND))
        PEND["UDID"] = {"boot": "2026-12-19T13:00:00+00:00", "at": 0, "shown": "vi-VN"}
        d = Dev("en", passcode=True)
        r, err, _ = run(d, keep=S.READABLE)
        ok(r and r["ok"] and not r["changed"] and d.calls == [] and "UDID" in PEND,
           "nút «Con trỏ»: còn dấu nhưng máy đang HIỆN tiếng Việt (đọc được) → cứ làm con trỏ, không bắt khởi động lại ở đây", (r, d.calls))
        PEND["UDID"] = {"boot": "2026-12-19T13:00:00+00:00", "at": 0, "shown": "ja-JP"}
        d = Dev("en", passcode=True)
        r, err, _ = run(d, keep=S.READABLE)
        ok(r and not r["ok"] and r["restart"], "nút «Con trỏ»: còn dấu và máy đang hiện tiếng Nhật → báo phải khởi động lại", r)
        PEND.clear()
        # dấu còn đó, máy không mật mã (lần trước lệnh khởi động lại hỏng) → lần này tự khởi động lại, không đặt lại ngôn ngữ
        PEND["UDID"] = {"boot": "2026-12-19T13:00:00+00:00", "at": 0}
        d = Dev("en")
        r, err, _ = run(d)
        ok(r and r["ok"] and r["changed"] and d.calls == FULL[1:] and PEND == {}, "dấu «chưa khởi động lại» còn → tự khởi động lại (không đặt lại ngôn ngữ), xoá dấu", (r, d.calls, PEND))
        d = Dev("vi-VN", restart_ok=False, reboots=False)
        r, err, _ = run(d)
        ok(r is None and "không tắt" in err and "hết thời gian" in err and "UDID" in PEND,
           "lệnh khởi động lại hỏng và máy không tắt → báo hỏng rõ ràng, GIỮ dấu (lần sau làm tiếp)", (err, PEND))
        PEND.clear()
        d = Dev("vi-VN", restart_ok=False)
        r, err, _ = run(d)
        ok(r and r["ok"] and d.calls == FULL, "lệnh khởi động lại báo hỏng (hết giờ) mà máy VẪN tắt rồi lên lại → vẫn đi tiếp, xong", (r, err, d.calls))
        d = Dev("vi-VN", glitch=1)
        r, err, _ = run(d)
        ok(r and r["ok"] and d.calls == FULL, "usbmux trục trặc báo «vắng» MỘT lần → chưa tin là đã tắt (phải vắng 2 lần liền)", (r, err, d.calls))
        d = Dev("vi-VN", glitch=2)
        r, err, logs = run(d)
        ok(r and r["ok"] and d.calls == ["set en", "restart", "mount", "open " + S.PREFS, "bt"] and any("chưa thật sự khởi động lại" in t for t in logs),
           "usbmux báo «vắng» 2 lần liền mà máy chưa tắt → giờ khởi động KHÔNG đổi → chờ máy tắt thật thêm một vòng, không báo xong sớm", (r, err, d.calls, logs))
        d = Dev("vi-VN", boot_lag=3)
        r, err, logs = run(d)
        ok(r and r["ok"] and d.boot_lag == 0 and not any("không đọc được giờ khởi động" in t for t in logs),
           "vừa lên lại, đọc giờ khởi động hụt vài lần → đọc lại tới khi được, vẫn KIỂM được máy đã khởi động lại thật", (r, err, logs))
        d = Dev("vi-VN", back=10 ** 9)
        r, err, _ = run(d)
        ok(r is None and "chưa thấy lên lại" in err, "iPhone không lên lại → báo hỏng, nói kiểm tra cáp", err)
        d = Dev("vi-VN", unlock_fail=2)
        r, err, _ = run(d)
        ok(r and r["ok"] and d.calls.count("open " + S.PREFS) == 3, "SpringBoard vừa lên chưa nhận lệnh mở app → thử lại tới khi mở được", (r, err, d.calls))
        d = Dev("vi-VN", unlock_fail=10 ** 9)
        r, err, _ = run(d)
        ok(r is None and "mở khoá" in err, "không mở được app qua USB (máy đang khoá) → báo người mở khoá", err)
        d = Dev("vi-VN", usb=False)
        PEND.clear()
        r, err, _ = run(d)
        ok(r is None and "cáp USB" in err and "restart" not in d.calls, "iPhone không nối qua USB → không ra lệnh khởi động lại, báo rõ", (err, d.calls))
        PEND.clear()
        d = Dev("vi-VN")
        r, err, logs = run(d, bt=False)
        ok(r and r["ok"] and any("Bluetooth" in t for t in logs), "board chưa nối lại Bluetooth → vẫn xong (ngôn ngữ đã đổi) nhưng ghi nhật ký cảnh báo", logs)
        d = Dev("vi-VN")
        try:
            run(d, abort=lambda: True); aborted = False
        except stepexec.Aborted:
            aborted = True
        ok(aborted, "bấm Dừng lúc đang chờ iPhone khởi động lại → dừng ngay (không chờ hết vài phút)")
        PEND.clear()
        iosdev.get_language = lambda u: ""
        try:
            S.ensure_english(DNav(Dev()), "UDID", log=lambda *a: None); err = None
        except S.Failed as e:
            err = str(e)
        ok(err and "không đọc được ngôn ngữ" in err, "không đọc được ngôn ngữ qua USB → báo hỏng (không đi đổi bừa)", err)
        ok(not S._rebooted_since({"boot": None, "at": 2_000_000_000}, "2026-12-19T15:00:00+00:00")
           and S._rebooted_since({"boot": None, "at": 1_700_000_000}, "2026-12-19T15:00:00+00:00")
           and not S._rebooted_since({"boot": "X"}, None),
           "lúc ghi dấu không đọc được giờ khởi động → so giờ khởi động với lúc ghi dấu; không đọc được giờ khởi động → coi như CHƯA khởi động lại")
    finally:
        for k, v in saved.items():
            setattr(iosdev, k, v)
        S.RESTART_GONE, S.RESTART_BACK, S.AFTER_BOOT, S.UNLOCK_WAIT, S.BT_WAIT = saved_waits
        S._pending_all, S._pending_put, S._pending_drop = saved_pend
        stepexec._sleep = real_sleep

    print("\n[Setup: xoá dữ liệu web konami.net của Safari bằng cú vuốt trái]")
    saved_cs = (S.open_root, S.open_row, S._open_website_data, S.seek, S._look, S._line, S._step, S._tap, stepexec._sleep)
    try:
        rows, extra = {}, []
        opened, swipes = [], []

        class CE:
            def text_lines(self, img=None):
                return [{"text": t, "x": x, "y": y} for t, x, y in extra]

        class CNav:
            e = CE()

        def fake_seek(nav, alts, abort=None, **k):
            for a in stepexec.alternatives(alts):
                if a in rows:
                    return (150, rows[a])
            return None

        def fake_step(nav, st, abort, what, vars=None):
            if st["type"] != "swipe":                              # ô Search: chọn hết / gõ / Esc
                keys.append((st["type"], (vars or {}).get("v") or st.get("keys") or st.get("name")))
                if st["type"] == "type" and search[0] == "ok":    # gõ ăn: ô hiện chữ, danh sách chỉ còn dòng khớp (dòng khuất cũng hiện ra)
                    extra[:] = [(t, x, y) for t, x, y in extra if not t.endswith("Search")] + [(vars["v"], 110, 159)]
                    rows.clear()
                    rows.update({k: v for k, v in hidden.items() if vars["v"] in k})
                return
            swipes.append((st["type"], st["x1"], st["y1"], st["x2"], st["y2"]))
            if eff[0] == "half":                                   # vuốt dở: dòng chỉ trượt sang trái, lộ nút «Delete» (lướt trang thì dòng thu về)
                eff[0] = 0
                extra.append(("Delete", 690, rows["konami.net"]))
            elif eff[0] == "lost":                                 # vuốt dở rồi tìm lại không ra dòng
                eff[0] = 0
                extra.append(("Delete", 690, rows["konami.net"]))
                rows.pop("konami.net")
            elif eff[0] > 0:
                eff[0] -= 1
            else:
                for k in ("konami.net", "ami.net"):
                    rows.pop(k, None)
                extra.clear()
        S.open_root = lambda nav, abort=None, log=None: opened.append("root")
        S.open_row = lambda nav, row, marker, abort=None, what="", tries=3, log=None: opened.append(what)
        S._open_website_data = lambda nav, abort=None, log=None: opened.append("Website Data")
        S.seek, S._step = fake_seek, fake_step
        S._line = lambda nav, img, alts, top=S.TOP, exact_first=True: fake_seek(nav, alts)
        S._look = lambda nav, abort=None, settle=0.6: np.zeros((1334, 750, 3), np.uint8)
        S._tap = lambda nav, x, y, what: (opened.append("tap " + what), rows.update({"konami.net": 700}) if "Show All" in what else None)
        stepexec._sleep = lambda sec, abort=None: None
        eff, keys, search, hidden = [0], [], [None], {}
        rows.update({"konami.net": 875, "apple.com": 436})
        got = S.clear_site_data(CNav(), log=lambda *a: None)
        ok(opened == ["root", "Safari", "Advanced", "Website Data", "root"] and swipes == [("swipe", 637, 875, 30, 875)] and "konami.net" not in rows
           and got and "konami.net" in got[0],
           "Cài đặt → Safari → Advanced → Website Data, vuốt HẾT sang trái đúng dòng konami.net → dòng mất; xong về trang gốc Cài đặt", (opened, swipes, got))
        opened.clear(); swipes.clear(); rows.clear(); rows.update({"apple.com": 436, "Show All Sites": 1315})
        got = S.clear_site_data(CNav(), log=lambda *a: None)
        ok("tap «Show All Sites»" in opened and swipes == [("swipe", 637, 700, 30, 700)] and got,
           "dòng konami.net nằm sau «Show All Sites» → mở hết danh sách rồi mới tìm", (opened, swipes))
        opened.clear(); swipes.clear(); rows.clear(); rows.update({"apple.com": 436})
        ok(S.clear_site_data(CNav(), log=lambda *a: None) == [] and swipes == [], "không có dữ liệu web konami.net → không vuốt gì")
        swipes.clear(); rows.update({"konami.net": 875}); eff[0] = "half"
        got = S.clear_site_data(CNav(), log=lambda *a: None)
        ok(len(swipes) == 2 and swipes[1][1] == 412 and got and "konami.net" not in rows,
           "vuốt DỞ (dòng lộ nút «Delete») → KHÔNG tưởng là đã xoá; vuốt lại bắt đầu trên phần chữ (không trên nút Delete)", swipes)
        swipes.clear(); extra.clear(); rows.update({"konami.net": 875}); eff[0] = "lost"
        try:
            S.clear_site_data(CNav(), log=lambda *a: None); err = None
        except S.Failed as e:
            err = str(e)
        ok(err and "không chắc" in err and len(swipes) == 1,
           "vuốt dở rồi tìm lại không thấy dòng → báo hỏng, KHÔNG vuốt lại ở toạ độ cũ (có thể là dòng của trang khác)", (err, swipes))
        extra.clear()
        swipes.clear(); rows.update({"konami.net": 875}); eff[0] = 5
        try:
            S.clear_site_data(CNav(), log=lambda *a: None); err = None
        except S.Failed as e:
            err = str(e)
        ok(err and "vẫn còn" in err and len(swipes) == 2, "vuốt 2 lần mà dòng vẫn còn → báo hỏng (không nói «xong»)", err)
        ok(keys == [], "không thấy ô Search → không gõ gì, tìm theo cách cũ (các ca trên)", keys)

        # ô Search: danh sách dài, dòng konami.net khuất (lướt không tới, không có «Show All Sites») → gõ «konami» thì dòng hiện ra, vuốt xoá
        eff[0] = 0
        opened.clear(); swipes.clear(); keys.clear(); rows.clear(); extra[:] = [("Search", 110, 159)]
        rows.update({"apple.com": 436}); hidden.update({"konami.net": 300, "apple.com": 436}); search[0] = "ok"
        got = S.clear_site_data(CNav(), log=lambda *a: None)
        ok(keys == [("combo", "gui a"), ("type", "konami"), ("key", "esc")] and swipes == [("swipe", 637, 300, 30, 300)] and got
           and "konami.net" not in rows and "tap «Show All Sites»" not in opened and "tap ô «Search»" in opened,
           "bấm ô Search → chọn hết chữ cũ → gõ «konami» → dòng khuất hiện ra → vuốt xoá → Esc thoát ô Search", (keys, swipes, opened))
        # ô Search lọc được mà không có dòng konami.net → «không có», không vuốt; vẫn thoát ô Search
        opened.clear(); swipes.clear(); keys.clear(); rows.clear(); extra[:] = [("Search", 110, 159)]
        rows.update({"apple.com": 436}); hidden.clear(); hidden.update({"apple.com": 436})
        ok(S.clear_site_data(CNav(), log=lambda *a: None) == [] and swipes == [] and keys[-1] == ("key", "esc"),
           "lọc bằng ô Search mà không có dòng konami.net → không vuốt gì, thoát ô Search", (keys, swipes))
        # gõ không vào ô (ô vẫn hiện «Search») → tìm theo cách cũ: lướt thấy dòng thì vẫn xoá được; không Esc (chưa vào ô)
        opened.clear(); swipes.clear(); keys.clear(); rows.clear(); extra[:] = [("Search", 110, 159)]
        rows.update({"konami.net": 875}); search[0] = "dead"
        got = S.clear_site_data(CNav(), log=lambda *a: None)
        ok(swipes == [("swipe", 637, 875, 30, 875)] and got
           and keys == [("combo", "gui a"), ("type", "konami"), ("combo", "gui a"), ("key", "back"), ("key", "esc")],
           "gõ vào ô Search không ăn → XOÁ chữ đã gõ + Esc rồi lui về cách cũ (lướt tìm), vẫn xoá được dòng konami.net", (keys, swipes))
        # đọc lại ô Search: ô trượt lên khi gõ (khác toạ độ cũ) vẫn nhận; dòng «konami.net» của danh sách ở phần trên KHÔNG tính là ô đã có chữ
        img0 = np.zeros((1334, 750, 3), np.uint8)
        extra[:] = [("Q konami", 110, 70)]
        up_ok = S._typed(CNav(), img0, "konami", 1334)
        extra[:] = [("Search", 110, 159), ("konami.net", 99, 300)]
        row_only = S._typed(CNav(), img0, "konami", 1334)
        extra.clear()
        ok(up_ok and not row_only, "đọc lại ô Search: chữ gõ ở ô đã trượt lên vẫn nhận; dòng «konami.net» không bị tưởng là chữ trong ô", (up_ok, row_only))
        # chữ «Search» nằm giữa danh sách (dòng search.… / không phải ô ở đầu trang) → không bấm vào đó
        opened.clear(); swipes.clear(); keys.clear(); rows.clear(); extra[:] = [("Search", 110, 900)]
        rows.update({"konami.net": 875})
        S.clear_site_data(CNav(), log=lambda *a: None)
        ok(keys == [] and "tap ô «Search»" not in opened, "chữ «Search» không nằm ở đầu trang → không coi là ô Search", (keys, opened))
        extra.clear()
        # máy thật (iPhone 8, 2026-12-20): OCR đọc ô Search kèm kính lúp thành «Q Search» → vẫn là ô Search, cả luồng gõ + vuốt chạy như trên
        opened.clear(); swipes.clear(); keys.clear(); rows.clear(); extra[:] = [("Q Search", 110, 159)]
        rows.update({"apple.com": 436}); hidden.clear(); hidden.update({"konami.net": 300, "apple.com": 436}); search[0] = "ok"
        got = S.clear_site_data(CNav(), log=lambda *a: None)
        ok(keys == [("combo", "gui a"), ("type", "konami"), ("key", "esc")] and swipes == [("swipe", 637, 300, 30, 300)] and got
           and "tap ô «Search»" in opened, "ô Search đọc thành «Q Search» (kính lúp) → vẫn bấm ô, gõ «konami», vuốt xoá", (keys, swipes, opened))
        extra.clear()
        img0 = np.zeros((1334, 750, 3), np.uint8)
        def field(t, y=159):
            extra[:] = [(t, 110, y)]
            return S._search_field(CNav(), img0)
        found = [t for t in ("Search", "Q Search", "QSearch", "Q. Search", "Tìm kiếm", "Q Tìm kiếm", "Tìmkiếm") if field(t)]
        missed = [t for t in ("research", "search.com", "Q Search engine", "Searching") if field(t)]
        out = [y for y in (100, 900) if field("Q Search", y)]
        edge = field("Q Search", int(S.SEARCH_TOP * 1334))
        extra.clear()
        ok(len(found) == 7 and not missed and not out and edge,
           "ô Search: nhận «Search» / «Q Search» / «QSearch» / «Q. Search» / «Tìm kiếm» / «Tìmkiếm»; không nhận «research», «search.com»…, "
           "không nhận ngoài phần đầu trang", (found, missed, out, edge))
        typed = [t for t in ("Q konami", "Qkonami", "konami") if (extra.__setitem__(slice(None), [(t, 110, 85)]), S._typed(CNav(), img0, "konami", 1334))[1]]
        not_typed = [t for t in ("Qxkonami", "konamix", "konami.net") if (extra.__setitem__(slice(None), [(t, 110, 85)]), S._typed(CNav(), img0, "konami", 1334))[1]]
        extra.clear()
        ok(len(typed) == 3 and not not_typed, "đọc lại ô Search: nhận «Q konami» / «Qkonami» (kính lúp dính liền); không nhận từ khác", (typed, not_typed))
        ok(S._search_term("konami.net") == "konami", "chữ gõ vào ô Search = phần tên trước dấu chấm", S._search_term("konami.net"))
    finally:
        S.open_root, S.open_row, S._open_website_data, S.seek, S._look, S._line, S._step, S._tap, stepexec._sleep = saved_cs

    # máy thật: lọc «konami» thì danh sách còn dòng «konami.com» (trang khác) — dòng cần xoá là konami.net, không được nhận nhầm
    class KE:
        def text_lines(self, img=None):
            return [{"text": "Q konami", "x": 112, "y": 85}, {"text": "konami.com", "x": 109, "y": 248}, {"text": "66,0 KB", "x": 667, "y": 247}]

    class KNav:
        e = KE()
    ok(S._line(KNav(), np.zeros((1334, 750, 3), np.uint8), "konami.net") is None,
       "danh sách đã lọc chỉ có «konami.com» → không coi là dòng konami.net (không vuốt xoá nhầm trang khác)")

    print("\n[mở trang Website Data: chỉ bấm dòng ĐÚNG BẰNG «Website Data», không bao giờ «Remove All Website Data»]")
    saved_ow = (S._look, S._tap, S._wait_line)
    try:
        taps = []
        pages = {"adv": [("Website Data", 160, 270), ("JavaScript", 140, 360)],
                 "data": [("Search", 110, 159), ("apple.com", 99, 436), ("Remove All Website Data", 375, 1220)]}
        cur = ["adv"]

        class OE:
            def text_lines(self, img=None):
                return [{"text": t, "x": x, "y": y} for t, x, y in pages[cur[0]]]

        class ONav:
            e = OE()
        S._look = lambda nav, abort=None, settle=0.6: np.zeros((1334, 750, 3), np.uint8)
        S._tap = lambda nav, x, y, what: (taps.append((x, y)), cur.__setitem__(0, "data"))
        S._wait_line = lambda nav, alts, abort=None, wait=8.0, top=S.TOP: (None, S._line(nav, None if False else np.zeros((1334, 750, 3), np.uint8), alts))
        S._open_website_data(ONav())
        ok(taps == [(160, 270)], "trang Nâng cao → bấm đúng dòng «Website Data»; thấy ô Search → đã sang trang Website Data", taps)
        taps.clear(); cur[0] = "data"
        S._open_website_data(ONav())
        ok(taps == [], "đang ở trang Website Data sẵn → không bấm gì (không bấm nhầm «Remove All Website Data»)", taps)
        pages["adv2"] = [("Webslte Dota", 160, 270), ("JavaScript", 140, 360)]
        cur[0] = "adv2"
        try:
            S._open_website_data(ONav()); err = None
        except S.Failed as e:
            err = str(e)
        ok(err and taps == [], "trang Nâng cao mà không đọc ra dòng ĐÚNG BẰNG «Website Data» → báo hỏng, KHÔNG bấm bừa", (err, taps))
    finally:
        S._look, S._tap, S._wait_line = saved_ow

    print("\n[Setup bấm MỘT lần: ngôn ngữ làm TRƯỚC; bước nào hỏng vẫn làm tiếp các bước sau; báo đủ bước nào chưa xong]")
    import pointerfix
    saved_fns = (pointerfix.make_visible, S.fix_keyboards, S.ensure_english, S.fix_hw_typing, stepexec.exec_step, iosdev.get_language, S._pending_all, S.clear_site_data)
    order = []

    def ee(result=None, fail=None):
        def f(nav, udid, abort=None, log=print, keep=("en",)):
            order.append("lang")
            if fail:
                raise fail if isinstance(fail, Exception) else S.Failed(fail)
            return result or {"ok": True, "changed": False, "restart": False, "msg": "ngôn ngữ đã là en-VN", "before": "en-VN"}
        return f

    def mv(ok_, changed=()):
        def f(nav, **k):
            order.append("pointer")
            return {"ok": ok_, "changed": list(changed), "msg": "Chưa xong: không thấy Trợ năng" if not ok_ else "Đã …"}
        return f

    def kb(res=None, fail=None, tag="kb"):
        def f(nav, abort=None, log=print):
            order.append(tag)
            if fail:
                raise fail if isinstance(fail, Exception) else S.Failed(fail)
            return list(res or [])
        return f
    try:
        stepexec.exec_step = lambda nav, st, vars, abort=None: (order.append(st.get("type")), (True, "", True))[1]
        iosdev.get_language = lambda u: "vi-VN"
        S._pending_all = lambda: {}
        S.ensure_english = ee({"ok": True, "changed": True, "restart": False, "msg": "đổi ngôn ngữ máy sang English (đã tự khởi động lại iPhone)",
                               "before": "ja-JP"})
        pointerfix.make_visible = mv(True, ["bật Tăng độ tương phản"])
        S.fix_keyboards = kb(["xoá bàn phím Vietnamese - Telex"])
        S.fix_hw_typing = kb(["tắt tự viết hoa (bàn phím phần cứng)"], tag="hw")
        S.clear_site_data = kb(["xoá dữ liệu web konami.net"], tag="web")
        order.clear()
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(order == ["lang", "pointer", "kb", "hw", "web", "home"], "thứ tự: ngôn ngữ (USB) TRƯỚC → con trỏ → bàn phím → bàn phím phần cứng → dữ liệu web KONAMI → màn hình chính", order)
        ok(r["ok"] and not r["restart"] and r["pointer"] == "green" and r["failed"] == []
           and r["changed"][0].startswith("đổi ngôn ngữ") and "xoá bàn phím Vietnamese - Telex" in r["changed"] and "xoá dữ liệu web konami.net" in r["changed"],
           "đủ 5 bước → xong, KHÔNG bắt người vận hành khởi động lại (tool đã tự làm)", r)
        S.ensure_english = ee(fail="iPhone khởi động lại mà 4 phút chưa thấy lên lại")
        pointerfix.make_visible = mv(False, ["bật Tăng độ tương phản"])
        S.fix_keyboards = kb(fail="không thấy dòng «General»")
        order.clear()
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(order == ["lang", "pointer", "kb", "hw", "web", "home"] and not r["ok"] and r["pointer"] is None
           and [f.split(" — ")[0] for f in r["failed"]] == ["Ngôn ngữ", "Con trỏ", "Bàn phím"]
           and "tắt tự viết hoa (bàn phím phần cứng)" in r["changed"] and "CHƯA XONG" in r["msg"],
           "ngôn ngữ / con trỏ / bàn phím hỏng (máy vẫn tiếng Việt — đọc được) → VẪN làm bước sau; báo đủ ba bước chưa xong; không lưu cờ con trỏ", r)
        S.ensure_english = ee(fail=OSError("cổng serial COM5 bị đóng"))
        pointerfix.make_visible = mv(True)
        S.fix_keyboards = kb(fail=RuntimeError("board không trả lời"))
        order.clear()
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(order == ["lang", "pointer", "kb", "hw", "web", "home"] and [f.split(" — ")[0] for f in r["failed"]] == ["Ngôn ngữ", "Bàn phím"]
           and "COM5" in r["msg"] and r["pointer"] == "green",
           "lỗi KHÁC Failed (cổng serial, board…) ở một bước → vẫn làm các bước sau, báo đúng bước (trước đây lọt ra, mất cả danh sách)", r)
        iosdev.get_language = lambda u: "ja-JP"
        S.ensure_english = ee(fail="không đặt được ngôn ngữ English")
        order.clear()
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(order == ["lang", "home"] and not r["ok"] and "ja-JP" in r["msg"] and "bỏ qua" in r["msg"],
           "chưa đổi được ngôn ngữ mà máy đang tiếng Nhật (tool không đọc được) → KHÔNG đi bấm mò trong Cài đặt, nói rõ lý do", (order, r))
        S.ensure_english = ee({"ok": False, "changed": True, "restart": True, "msg": "đã đặt English nhưng iPhone có mật mã nên tool không tự khởi động lại",
                               "before": "vi-VN"})
        S.fix_keyboards = kb([])
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(not r["ok"] and r["restart"] and r["pointer"] == "green" and "mật mã" in r["msg"] and "bấm «Setup» lần nữa" in r["msg"],
           "máy có mật mã → báo phải tự khởi động lại rồi bấm Setup lần nữa (giao diện hiện hộp nhắc); máy tiếng Việt vẫn làm các bước màn hình", r)
        # đổi ngôn ngữ hỏng SAU khi đã đặt English (lockdown đọc «en») mà máy vẫn đang hiện tiếng Nhật (dấu nhớ «ja-JP») → không bấm mò
        iosdev.get_language = lambda u: "en"
        S._pending_all = lambda: {"UDID": {"boot": "2026-12-19T13:00:00+00:00", "at": 0, "shown": "ja-JP"}}
        saved_bt = iosdev.boot_time
        iosdev.boot_time = lambda u: "2026-12-19T13:00:00+00:00"
        try:
            S.ensure_english = ee(fail="đã ra lệnh khởi động lại mà iPhone không tắt")
            order.clear()
            r = S.setup(object(), "UDID", log=lambda *a: None)
        finally:
            iosdev.boot_time = saved_bt
        ok(order == ["lang", "home"] and "ja-JP" in r["msg"] and "bỏ qua" in r["msg"],
           "đổi ngôn ngữ hỏng sau khi đã đặt English (lockdown đọc «en») mà máy còn hiện tiếng Nhật → vẫn KHÔNG bấm mò trong Cài đặt", (order, r))

    finally:
        pointerfix.make_visible, S.fix_keyboards, S.ensure_english, S.fix_hw_typing, stepexec.exec_step, iosdev.get_language, S._pending_all, S.clear_site_data = saved_fns

    print("\n[dấu «chưa khởi động lại» ghi trong khoá của store: hai máy cùng ghi không mất dấu]")
    import store
    saved_st = (store.get_settings, store.update_settings)
    mem = {"ai_screen": True}
    try:
        store.get_settings = lambda: dict(mem, lang_pending=dict(mem.get("lang_pending") or {}))
        store.update_settings = lambda fn: (fn(mem), mem)[1]
        S._pending_put("A", "2026-12-19T13:00:00+00:00", "vi-VN")
        S._pending_put("B", None, "ja-JP")
        ok(set(mem["lang_pending"]) == {"A", "B"} and mem["lang_pending"]["B"]["shown"] == "ja-JP" and mem["ai_screen"] is True,
           "ghi dấu máy B không xoá dấu máy A; các cài đặt khác giữ nguyên", mem)
        S._pending_drop("A")
        ok(set(mem["lang_pending"]) == {"B"}, "xoá dấu máy A chỉ xoá đúng máy A", mem)
    finally:
        store.get_settings, store.update_settings = saved_st

    print("\n== Nút «Xoá» đỏ cuối dòng (nhận theo màu) + tiêu đề trang gốc Cài đặt ==")
    img = np.full((1334, 750, 3), 242, np.uint8)
    img[200:285, 570:718] = (60, 75, 235)                  # nút «Xoá» đỏ (BGR) cuối dòng y≈242 — chữ trắng bộ đọc chữ hay đọc sai («X6a»)
    img[315:345, 70:100] = (60, 75, 235)                   # chấm «−» đỏ đầu dòng y≈330 (nhỏ, bên trái) — dòng này chưa có nút «Xoá»
    pos = S._delete_btn(img, 242)
    ok(pos is not None and 600 < pos[0] < 690 and abs(pos[1] - 242) <= 10, "thấy nút «Xoá» đỏ cuối dòng theo màu", pos)
    ok(S._delete_btn(img, 330) is None and S._delete_btn(img, 600) is None, "dòng không có nút «Xoá» / chỉ có chấm «−» bên trái → không nhận nhầm")
    ok(pointerfix._same("Cài đặt", pointerfix.SETTINGS_TITLE) and pointerfix._same("Settings", pointerfix.SETTINGS_TITLE)
       and not pointerfix._same("Cài đặt chung", pointerfix.SETTINGS_TITLE) and not pointerfix._same("Cai dat chung Bän phim", pointerfix.SETTINGS_TITLE),
       "tiêu đề «Cài đặt chung» KHÔNG bị coi là trang gốc «Cài đặt»")

    print("\n== AI cứu khi không thấy / bấm không ăn dòng của Cài đặt (nút «Setup» / «Con trỏ») ==")
    import aiscreen, pointerfix, stepexec
    saved = (S.seek, S._tap, S._wait_line, stepexec.exec_step, aiscreen.rescue)

    class AINav:
        def __init__(self, answers):
            self.answers, self.asked, self.e = list(answers), [], FakeE([])
            self.step_helper = self._helper

        def _helper(self, st, why, targets):
            self.asked.append((st.get("type"), st.get("text"), list(targets), why))
            return self.answers.pop(0) if self.answers else (None, "hết lượt")
    try:
        taps = []
        S._tap = lambda nav, x, y, what: taps.append((x, y))
        # 1) không thấy dòng, máy KHÔNG có bộ AI → báo hỏng như cũ
        S.seek = lambda nav, alts, abort=None, **k: None
        plain = AINav([]); plain.step_helper = None
        try:
            S.open_row(plain, S.GENERAL, S.M_GENERAL, None, "Cài đặt chung"); raised = None
        except S.Failed as e:
            raised = str(e)
        ok(raised and "không thấy dòng" in raised, "chưa cấu hình AI → «không thấy dòng» như trước", raised)
        # 2) không thấy dòng → hỏi AI MỘT lần với đúng chữ của dòng; AI bấm thay → chờ trang mới → xong
        opened = iter([True])
        S._wait_line = lambda nav, alts, abort=None, wait=8.0, top=None: (None, (1, 1) if next(opened, False) else None)
        n = AINav([("target", "đã bấm «Cài đặt chung» theo AI")])
        S.open_row(n, S.GENERAL, S.M_GENERAL, None, "Cài đặt chung")
        ok(len(n.asked) == 1 and n.asked[0][0] == "tap_text" and "Cài đặt chung" in n.asked[0][2] and "General" in n.asked[0][2] and not taps,
           "không thấy dòng → hỏi AI một lần (AI chỉ được bấm đúng dòng đó); AI bấm được → trang mở → xong", n.asked)
        # 3) AI bấm mà trang không mở, lần sau vẫn không thấy dòng → không hỏi lại, báo hỏng
        S._wait_line = lambda nav, alts, abort=None, wait=8.0, top=None: (None, None)
        n = AINav([("target", "đã bấm"), ("target", "đã bấm")])
        try:
            S.open_row(n, S.GENERAL, S.M_GENERAL, None, "Cài đặt chung"); raised = None
        except S.Failed as e:
            raised = str(e)
        ok(raised and len(n.asked) == 1, "mỗi lần mở dòng chỉ nhờ AI MỘT lượt (mỗi lần hỏi đều tốn tiền)", (raised, n.asked))
        # 4) AI không cứu được → báo hỏng
        n = AINav([(None, "màn hình khác")])
        try:
            S.open_row(n, S.GENERAL, S.M_GENERAL, None, "Cài đặt chung"); raised = None
        except S.Failed as e:
            raised = str(e)
        ok(raised and "không thấy dòng" in raised and len(n.asked) == 1, "AI không cứu được → vẫn báo «không thấy dòng»", raised)
        # 5) thấy dòng, bấm 3 lần mà trang không mở → hỏi AI MỘT lần; AI bấm được → trang mở → xong
        S.seek = lambda nav, alts, abort=None, **k: (100, 200)
        calls = {"n": 0}

        def wl(nav, alts, abort=None, wait=8.0, top=None):
            calls["n"] += 1
            return None, ((1, 1) if calls["n"] > 3 else None)
        S._wait_line = wl
        taps.clear()
        n = AINav([("target", "đã bấm")])
        S.open_row(n, S.GENERAL, S.M_GENERAL, None, "Cài đặt chung")
        ok(len(taps) == 3 and len(n.asked) == 1 and "trang không mở" in n.asked[0][3], "bấm 3 lần mà trang không mở → hỏi AI một lần rồi mới báo hỏng", (taps, n.asked))
        # 6) bước «bấm chữ» của Con trỏ / Setup (qua exec_step) hỏng mà chưa đụng máy → hỏi AI; AI bấm thay → không báo hỏng
        stepexec.exec_step = lambda nav, st, vars, abort=None: (False, "không thấy chữ", False)
        n = AINav([("target", "đã bấm «Trợ năng» theo AI")])
        try:
            pointerfix._step(n, {"type": "tap_text", "text": "Accessibility|Trợ năng"}, None, "mở Trợ năng"); raised = None
        except pointerfix.Failed as e:
            raised = str(e)
        ok(raised is None and len(n.asked) == 1, "«Con trỏ»: bước bấm chữ hỏng → AI bấm thay", (raised, n.asked))
        n = AINav([("target", "x")])
        try:
            S._step(n, {"type": "launch", "app": "com.apple.Preferences"}, None, "mở Cài đặt"); raised = None
        except S.Failed as e:
            raised = str(e)
        ok(raised and not n.asked, "bước không phải bấm / chờ chữ (mở app…) → không hỏi AI", (raised, n.asked))
        # 7) aiscreen.step_helper: chỉ có khi AI đã cấu hình và đang bật; gọi rescue với đúng chữ của dòng
        key = {"ai_provider": "anthropic", "ai_providers": {"anthropic": {"key": "k" * 30}}}
        ok(aiscreen.step_helper(object(), {}) is None and aiscreen.step_helper(object(), dict(key, ai_screen=False)) is None,
           "chưa có key / đang tắt AI → không gắn bộ AI (Setup chạy như cũ)")
        got = []
        aiscreen.rescue = lambda nav, step, why, img, cfg, tap, targets, say=None, cancel=None, **k: (got.append((step["text"], targets, img)) or ("target", "ok"))

        class ShotE(FakeE):
            def screenshot(self):
                return "ANH"
        sn = AINav([]); sn.e = ShotE([])
        saved_park = stepexec.park
        stepexec.park = lambda nav: None
        logs = []
        try:
            h = aiscreen.step_helper(sn, key, log=lambda t, k="": logs.append(t))
            r = h({"type": "tap_text", "text": "General|Cài đặt chung"}, "không thấy", ["General", "Cài đặt chung"])
        finally:
            stepexec.park = saved_park
        live = dict(key)
        h2 = aiscreen.step_helper(sn, lambda: live)
        live["ai_screen"] = False
        ok(h2({"type": "tap_text", "text": "A"}, "x", ["A"]) == (None, "") and len(got) == 1, "tắt AI giữa chừng → lần hỏi sau không gọi AI nữa")
        sn.buying = True
        live["ai_screen"] = True
        ok(h2({"type": "tap_text", "text": "A"}, "x", ["A"]) == (None, "") and len(got) == 1, "đang MUA → không bao giờ hỏi AI")
        ok(r == ("target", "ok") and got == [("General|Cài đặt chung", ["General", "Cài đặt chung"], "ANH")] and any("hỏi AI" in t for t in logs),
           "bộ AI chụp màn hình rồi hỏi AI với đúng chữ của dòng; ghi «hỏi AI» vào nhật ký máy", (r, got, logs))
    finally:
        S.seek, S._tap, S._wait_line, stepexec.exec_step, aiscreen.rescue = saved

    print("[bàn phím phần cứng: tắt tự viết hoa / tự sửa / «.» tắt]")
    import pointerfix as PF
    state = {"Auto-Capitalization": True, "Auto-Correction": False, "\"\" Shortcut": True}
    rows_y = {"Auto-Capitalization": 400, "Auto-Correction": 487, "\"\" Shortcut": 575}
    taps, opened = [], []

    class HwE:
        def text_lines(self, img=None):
            return [{"text": t, "x": 150, "y": y} for t, y in rows_y.items()] + [{"text": "Modifier Keys", "x": 150, "y": 783}]
    hw = FakeNav([]); hw.e = HwE()

    def tap_switch(nav, x, y, what):
        taps.append(y)
        name = next(t for t, yy in rows_y.items() if yy == y)
        if name != "\"\" Shortcut" or len([t for t in taps if t == y]) >= 2:     # «.» tắt: cú bấm đầu KHÔNG ăn (đo được: phải bấm lại)
            state[name] = False
    saved = (S.open_root, S.open_row, S.seek, S._look, S._tap, PF.switch_state)
    real_sleep = S.time.sleep
    try:
        S.open_root = lambda nav, abort=None, log=None: opened.append("root")
        S.open_row = lambda nav, row, marker, abort=None, what="", tries=3, log=None: opened.append(what)
        S.seek = lambda nav, alts, abort=None, **k: (150, 329)
        S._look = lambda nav, abort=None, settle=0.6: np.zeros((1334, 750, 3), np.uint8)
        S._tap = tap_switch
        PF.switch_state = lambda img, y, W=None: state[next(t for t, yy in rows_y.items() if yy == y)]
        S.time.sleep = lambda s: None
        got = S.fix_hw_typing(hw, log=lambda *a: None)
        ok(opened == ["root", "Cài đặt chung", "Bàn phím", "Bàn phím phần cứng"], "đi đúng đường: gốc → Cài đặt chung → Bàn phím → Bàn phím phần cứng", opened)
        ok(not any(state.values()) and taps == [400, 575, 575],
           "chỉ bấm công tắc đang BẬT; bấm không ăn thì bấm lại; cả ba đều tắt", (state, taps))
        ok(got == ["tắt tự viết hoa (bàn phím phần cứng)", "tắt chèn dấu chấm khi gõ hai dấu cách (bàn phím phần cứng)"], "báo đúng việc đã làm", got)
        taps.clear()
        ok(S.fix_hw_typing(hw, log=lambda *a: None) == [] and taps == [], "đã tắt sẵn → không bấm gì")
        asked_hw = []

        def no_hw_row(nav, row, marker, abort=None, what="", tries=3, log=None):
            opened.append(what)
            if row == S.HW_KB:                            # open_row đã lướt tìm + nhờ AI mà vẫn không thấy
                asked_hw.append(what)
                raise S.Failed("không thấy dòng «%s»" % what)
        S.open_row = no_hw_row

        class BT:
            def __init__(self, up):
                self.up = up

            def wait_connected(self, timeout=15.0):
                return self.up
        for up, want in ((False, "Bluetooth"), (True, None)):
            hw.h = BT(up)
            try:
                S.fix_hw_typing(hw, log=lambda *a: None); err = None
            except S.Failed as e:
                err = str(e)
            ok(err and "Bàn phím phần cứng" in err and ((want in err) if want else "Bluetooth" not in err),
               "không có dòng «Bàn phím phần cứng» (mở dòng qua open_row — có nhờ AI) → báo lỗi rõ ràng%s" % (
                   "; board rớt Bluetooth thì nói rõ" if want else "; Bluetooth vẫn nối thì không đổ cho Bluetooth"), err)
        ok(asked_hw == ["Bàn phím phần cứng", "Bàn phím phần cứng"], "dòng «Bàn phím phần cứng» đi qua open_row (chỗ nhờ AI) — trước đây báo hỏng ngay, không hỏi AI", asked_hw)
    finally:
        S.open_root, S.open_row, S.seek, S._look, S._tap, PF.switch_state = saved
        S.time.sleep = real_sleep

    print("[seek: biết đã tới đầu trang bằng ẢNH, không bằng chữ]")
    import eyes as eyesmod

    class ListE:
        """Trang dài 3 «màn», đang ở màn 0 (đầu trang). Chữ đọc ra mỗi lần một khác (giờ trên thanh trạng thái, OCR đọc mỗi lần một kiểu)."""
        changed_fraction = staticmethod(eyesmod.Eyes.changed_fraction)

        def __init__(self, at=0, pages=3):
            self.at, self.pages, self.reads = at, pages, 0

        def shot(self):
            img = np.full((400, 200, 3), 240, np.uint8)
            img[:40] = (self.reads * 7) % 255                 # thanh trạng thái: giờ / pin đổi
            img[60 + 80 * (self.at % 3): 100 + 80 * (self.at % 3), 20:180] = 30   # danh sách: mỗi màn một chỗ khác
            return img

        def text_lines(self, img=None):
            self.reads += 1
            return [{"text": "10:%02d" % self.reads, "x": 20, "y": 10}, {"text": "Dòng %d" % self.at, "x": 60, "y": 120}]

    swipes = []

    def fake_swipe(nav, direction):
        swipes.append(direction)
        e = nav.e
        e.at = max(0, e.at - 1) if direction == "down" else min(e.pages - 1, e.at + 1)
        return True, "", True
    saved = (S._look, S._line, stepexec._card_swipe)
    try:
        nav = FakeNav([]); nav.e = ListE(at=0)
        S._look = lambda nav, abort=None, settle=0.6: nav.e.shot()
        S._line = lambda nav, img, alts, top=S.TOP, exact_first=True: (100, 120) if nav.e.at == 2 else None
        stepexec._card_swipe = fake_swipe
        pos = S.seek(nav, "General")
        ok(pos == (100, 120) and swipes == ["down", "up", "up"],
           "trang vừa mở đã ở đầu: lướt «về đầu» MỘT lần (danh sách không nhúc nhích → dừng), rồi lướt xuống tìm thấy", swipes)
        swipes.clear(); nav.e = ListE(at=2, pages=3)
        S._line = lambda nav, img, alts, top=S.TOP, exact_first=True: (100, 120) if nav.e.at == 0 else None
        pos = S.seek(nav, "Wi-Fi")
        ok(pos == (100, 120) and swipes == ["down", "down"], "trang đang ở cuối: vẫn lướt về đầu cho tới khi thấy dòng", swipes)
        swipes.clear(); nav.e = ListE(at=0)
        S._line = lambda nav, img, alts, top=S.TOP, exact_first=True: None
        ok(S.seek(nav, "Không có") is None and swipes == ["down", "up", "up", "up", "down", "down", "down", "up", "up", "up"],
           "không có dòng: dừng ở mỗi mép ngay khi danh sách thôi đổi (không lướt đủ 10 + 8 lần); tìm thêm đúng một lượt rồi mới chịu", swipes)
        swipes.clear(); nav.e = ListE(at=1)
        S._line = lambda nav, img, alts, top=S.TOP, exact_first=True: (100, 120) if nav.e.at == 0 else None
        missed = [True]

        def miss_first(nav, direction):                   # cú lướt ĐẦU bị hụt: iOS không cuộn, ảnh y nguyên (trông như «đã tới mép»)
            if missed[0]:
                missed[0] = False
                swipes.append(direction + "(hụt)")
                return True, "", True
            return fake_swipe(nav, direction)
        stepexec._card_swipe = miss_first
        pos = S.seek(nav, "Wi-Fi")
        ok(pos == (100, 120) and swipes[0] == "down(hụt)" and "down" in swipes[1:],
           "cú lướt về đầu trang bị HỤT (dòng cần tìm ở phía trên) → lượt tìm thứ hai vẫn thấy, không phải nhờ AI / báo lỗi", swipes)
    finally:
        S._look, S._line, stepexec._card_swipe = saved

    print("\n[kịch bản mặc định: bước chốt «form KONAMI» nằm ngay trước bước bấm ô email, trước mọi bước gõ tài khoản khách]")
    import json as _json
    from pathlib import Path
    import install_defaults
    import jobflow
    app_dir = Path(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    login = _json.loads((app_dir / "defaults" / "groups.json").read_text(encoding="utf-8-sig"))[0]["scripts"][0]["orders"]["steps"]["login"]
    email = next(i for i, st in enumerate(login) if st.get("type") == "tap_text" and "E-mail address" in str(st.get("text")))
    gate = jobflow.credential_gate(login)
    form = login[email - 1]
    ok(form.get("type") == "wait_text" and form.get("text") == "E-mail address" and form.get("with") == "konami.net" and jobflow.guard_step(login, gate) == email - 1
       and all("{{" not in str(st.get("text") or "") for st in login[:email]) and all(st.get("image") for st in login if st.get("text") == "Login"),
       "bước chốt «E-mail address» + konami.net ngay trước bước bấm ô email, trước điểm chặn — không phải form KONAMI thì dừng trước khi gõ; mọi bước bấm "
       "nút «Login» có thêm hình mẫu (trang tiếng Nhật không đọc được chữ nút)",
       (email, gate))
    try:
        install_defaults.validate(app_dir); verr = None
    except Exception as e:
        verr = str(e)
    ok(verr is None, "kịch bản mặc định qua bộ kiểm của bộ cài (số bước khớp)", verr)

    print()
    if FAILS:
        print("❌ %d lỗi" % len(FAILS))
        sys.exit(1)
    print("✅ TẤT CẢ kiểm tra đều đạt.")


if __name__ == "__main__":
    main()
