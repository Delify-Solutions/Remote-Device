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

    print("\n[Setup: bước nào hỏng thì dừng và báo đúng bước]")
    import pointerfix
    saved_mv, saved_kb, saved_lang, saved_hw = pointerfix.make_visible, S.fix_keyboards, iosdev.set_language, S.fix_hw_typing
    try:
        pointerfix.make_visible = lambda nav, **k: {"ok": False, "msg": "Chưa xong: không thấy Trợ năng", "changed": []}
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(not r["ok"] and r["pointer"] is None and r["msg"].startswith("Con trỏ") and not r["restart"], "con trỏ hỏng → dừng, không lưu cờ con trỏ", r)
        pointerfix.make_visible = lambda nav, **k: {"ok": True, "changed": ["bật Tăng độ tương phản"]}

        def kb_fail(nav, abort=None, log=print):
            raise S.Failed("không thấy dòng «General»")
        S.fix_keyboards = kb_fail
        r = S.setup(object(), "UDID", log=lambda *a: None)
        ok(not r["ok"] and r["pointer"] == "green" and r["msg"].startswith("Bàn phím"), "bàn phím hỏng → báo bước bàn phím; con trỏ ĐÃ xong thì vẫn trả cờ để lưu", r)

        class Nav:
            pass
        S.fix_keyboards = lambda nav, abort=None, log=print: ["xoá bàn phím Vietnamese - Telex"]
        S.fix_hw_typing = lambda nav, abort=None, log=print: ["tắt tự viết hoa (bàn phím phần cứng)"]
        stepcalls = []
        import stepexec
        saved_exec = stepexec.exec_step
        stepexec.exec_step = lambda nav, st, vars, abort=None: (stepcalls.append(st), (True, "", True))[1]
        try:
            iosdev.set_language = lambda udid, lang="en": {"ok": True, "changed": True, "log": "đã đổi"}
            r = S.setup(Nav(), "UDID", log=lambda *a: None)
            ok(r["ok"] and r["restart"] and "KHỞI ĐỘNG LẠI" in r["msg"] and "xoá bàn phím Vietnamese - Telex" in r["changed"]
               and "tắt tự viết hoa (bàn phím phần cứng)" in r["changed"],
               "đủ 3 bước, ngôn ngữ vừa đổi → báo phải khởi động lại iPhone (và Mount lại)", r)
            iosdev.set_language = lambda udid, lang="en": {"ok": True, "changed": False, "log": "đã là English"}
            r = S.setup(Nav(), "UDID", log=lambda *a: None)
            ok(r["ok"] and not r["restart"], "ngôn ngữ đã là English → không bắt khởi động lại", r)
            iosdev.set_language = lambda udid, lang="en": {"ok": False, "changed": False, "log": "Device is not paired."}
            r = S.setup(Nav(), "UDID", log=lambda *a: None)
            ok(not r["ok"] and "ngôn ngữ" in r["msg"], "đổi ngôn ngữ hỏng → báo hỏng (không nói «xong»)", r)
        finally:
            stepexec.exec_step = saved_exec
    finally:
        pointerfix.make_visible, S.fix_keyboards, iosdev.set_language, S.fix_hw_typing = saved_mv, saved_kb, saved_lang, saved_hw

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
        S.seek = lambda nav, alts, abort=None, **k: None
        try:
            S.fix_hw_typing(hw, log=lambda *a: None); err = None
        except S.Failed as e:
            err = str(e)
        ok(err and "Bàn phím phần cứng" in err, "không có dòng «Bàn phím phần cứng» (board chưa nối) → báo lỗi rõ ràng", err)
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

    print()
    if FAILS:
        print("❌ %d lỗi" % len(FAILS))
        sys.exit(1)
    print("✅ TẤT CẢ kiểm tra đều đạt.")


if __name__ == "__main__":
    main()
