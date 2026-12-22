#!/usr/bin/env python3
"""
Kiểm VÍ của từng máy do TOOL quản lý (app/wallets.py) + đồng bộ ví với gateway (presence.Reporter):
khai ví, mã hoá mật khẩu Apple ID, nạp / chỉnh số dư, áp tiền của đơn do gateway gửi (mỗi sự kiện MỘT lần), báo «đã áp», bản sao gửi gateway,
gói «1 lần» còn mua được (chữ «Remaining: 1» trong đúng ô gói).

    ./.venv/bin/python app/tests/test_wallets.py
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import store, wallets, presence, jobflow, stepexec

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def main():
    tmp = tempfile.mkdtemp(prefix="ipf-wallets-")
    real = store.DATA_DIR
    store.DATA_DIR = tmp                                  # KHÔNG đụng dữ liệu thật
    try:
        print("== 1. Tiền: đọc chữ người nhập (đúng luật gateway) ==")
        P = wallets.parse_money
        ok(P("1.500", "JPY") == 150000 and P("1500", "JPY") == 150000 and P("1,500", "JPY") == 150000 and P("63.5", "CHF") == 6350
           and P("63,50", "CHF") == 6350 and P("1.234,56", "CHF") == 123456 and P("1,234.56", "CHF") == 123456 and P("0", "JPY") == 0,
           "dấu nghìn / phần lẻ kiểu Việt lẫn kiểu Anh → ×100")
        ok(P("1500.50", "JPY") is None and P("-5", "JPY") is None and P("+5", "JPY") is None and P("-1.000", "JPY", True) == -100000
           and P("abc", "JPY") is None and P("1.5.0", "CHF") is None and P("", "JPY") is None and P("12.", "CHF") is None,
           "JPY không có phần lẻ; âm / «+» chỉ khi chỉnh số dư; chữ sai → None")
        ok(wallets.fmt(150000, "JPY") == "1.500 JPY" and wallets.fmt(6350, "CHF") == "63,50 CHF" and wallets.fmt(-100000, "JPY") == "-1.000 JPY",
           "hiện số tiền như gateway (1.500 JPY · 63,50 CHF)")
        ok(wallets.currency("¥") == "JPY" and wallets.currency("jp") == "JPY" and wallets.currency("円") == "JPY" and wallets.currency("kr") == "KR" and wallets.currency("1kr") is None and wallets.currency("kr.") == "KR" and wallets.currency("Rs.") == "RS" and wallets.currency("лв.") == "ЛВ"
       and wallets.currency("Fr.") == "FR" and wallets.currency("u.s.") == "USD" and wallets.currency(".") is None and wallets.currency("₹") == "₹" and wallets.currency("R$") == "R$"
       and wallets.currency("toolong") is None
           and wallets.label("JPY") == "JPY ¥", "loại tiền là nhãn: «¥» / «JP» → JPY (giống gateway); «kr» giữ nhãn riêng; nhãn «JPY ¥»")
        ok(wallets.mask("apple01@example.com") == "a***@example.com" and wallets.mask("0912345678") == "09***78", "che tài khoản Apple khi ghi nhật ký")

        print("== 2. Khai ví + mật khẩu Apple ID mã hoá ==")
        for bad, why in ((lambda: wallets.save("", "a@example.com", "JPY"), "thiếu máy"), (lambda: wallets.save("M1", "", "JPY"), "thiếu tài khoản"),
                         (lambda: wallets.save("M1", "a@example.com", "1J"), "loại tiền sai")):
            try:
                bad(); ok(False, "khai ví %s → báo lỗi" % why)
            except wallets.WalletError:
                ok(True, "khai ví %s → báo lỗi" % why)
        w = wallets.save("M1", "apple01@example.com", "jpy", "vùng Nhật", password="Mk-Apple#1")
        raw = open(os.path.join(tmp, "wallets.json"), encoding="utf-8").read()
        ok(w["currency"] == "JPY" and w["has_password"] and w["balance"] == 0 and "password" not in w and "pw" not in w,
           "khai ví: loại tiền viết hoa, có mật khẩu (giao diện chỉ thấy «đã lưu», không thấy mật khẩu)", w)
        ok("Mk-Apple" not in raw and json.loads(raw)["wallets"]["M1"]["pw"] and os.path.exists(os.path.join(tmp, "secret.key")),
           "mật khẩu lưu MÃ HOÁ trong tệp (không có chữ thật), khoá riêng ở secret.key")
        ok(wallets.apple("M1") == {"account": "apple01@example.com", "password": "Mk-Apple#1"}, "bộ chạy đơn lấy được tài khoản + mật khẩu để gõ vào bảng mua")
        wallets.save("M1", "apple01@example.com", "JPY", "vùng Nhật", password="")
        ok(wallets.apple("M1").get("password") == "Mk-Apple#1", "sửa ví để trống ô mật khẩu → giữ mật khẩu cũ")
        wallets.save("M1", "apple01@example.com", "JPY", "vùng Nhật", clear_password=True)
        ok("password" not in wallets.apple("M1") and not wallets.get("M1")["has_password"], "xoá mật khẩu đã lưu")
        wallets.save("M1", "apple01@example.com", "JPY", "vùng Nhật", password="Mk-Apple#1")
        r = wallets.report()
        ok(r == [{"device": "M1", "apple_account": "apple01@example.com", "currency": "JPY", "balance": 0, "held": 0, "active": True, "note": "vùng Nhật", "web_rev": 0, "web_balance_rev": 0}]
           and "Mk-Apple" not in json.dumps(r), "bản sao gửi gateway: tài khoản, loại tiền, số dư — KHÔNG có mật khẩu", r)

        print("== 3. Nạp / chỉnh số dư ==")
        wallets.topup("M1", "20.000", "số dư ban đầu")
        wallets.topup("M1", "5000", "thẻ quà tặng …1234")
        for f, why in ((lambda: wallets.topup("M1", "-5"), "nạp số âm"), (lambda: wallets.topup("M1", "12.5"), "JPY có phần lẻ"),
                       (lambda: wallets.adjust("M1", "-1.000", ""), "chỉnh không ghi lý do"), (lambda: wallets.adjust("M1", "0", "x"), "chỉnh 0"),
                       (lambda: wallets.topup("M-chua-co", "100"), "máy chưa có ví")):
            try:
                f(); ok(False, why + " → từ chối")
            except wallets.WalletError:
                ok(True, why + " → từ chối")
        wallets.adjust("M1", "-1.000", "đối chiếu số dư trên máy")
        w = wallets.get("M1")
        led = wallets.ledger("M1")
        ok(w["balance"] == 2400000 and w["available"] == 2400000 and [e["kind"] for e in led] == ["adjust", "topup", "topup"]
           and led[0]["note"] == "đối chiếu số dư trên máy", "nạp 20.000 + 5.000, chỉnh −1.000 → 24.000 JPY; sổ mới nhất trước", (w, [e["kind"] for e in led]))
        ok(wallets.claim_info("M1") == {"currency": "JPY", "available": 2400000, "applied": []} and wallets.claim_info("M-khac") is None,
           "xin đơn gửi kèm «loại tiền + còn dùng được»; máy chưa có ví → không gửi (không kiểm tiền)")
        try:
            wallets.save("M1", "apple01@example.com", "CHF"); ok(False, "đổi loại tiền khi ví còn tiền → từ chối")
        except wallets.WalletError as e:
            ok("về 0" in str(e), "đổi loại tiền khi ví còn tiền → từ chối (chỉnh số dư về 0 trước)", str(e))

        print("== 4. Tiền của đơn từ gateway: áp mỗi sự kiện MỘT lần ==")
        ev = [{"id": 11, "device": "M1", "job": "JAAA", "kind": "purchase", "currency": "JPY", "d_balance": -300000, "d_held": 0, "package_code": "gem_s", "qty": 2, "note": "Mua Gói nhỏ"},
              {"id": 12, "device": "M1", "job": "JBBB", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": 400000, "note": "Tạm giữ"},
              {"id": 13, "device": "M1", "job": "JCCC", "kind": "la", "currency": "JPY", "d_balance": -5, "d_held": 0},       # loại lạ: không áp
              {"id": "x", "device": "M1", "kind": "purchase", "currency": "JPY", "d_balance": -1, "d_held": 0}]                   # id sai: bỏ qua
        n = wallets.apply_events(ev)
        w = wallets.get("M1")
        ok(n == 2 and w["balance"] == 2100000 and w["held"] == 400000 and w["available"] == 1700000 and wallets.pending_acks() == [11, 12, 13],
           "áp «mua» −3.000 và «tạm giữ» 4.000 → số dư 21.000, còn dùng được 17.000; sự kiện lạ không áp nhưng vẫn báo đã nhận", (n, w, wallets.pending_acks()))
        n2 = wallets.apply_events(ev[:2])
        ok(n2 == 0 and wallets.get("M1")["balance"] == 2100000, "gateway gửi lại cùng sự kiện (chưa kịp nhận lời «đã áp») → KHÔNG trừ lần hai")
        wallets.acked([11, 12, 13])
        ok(wallets.pending_acks() == [], "gateway xác nhận đã nhận lời «đã áp» → thôi gửi")
        wallets.apply_events([{"id": 14, "device": "M1", "job": "JBBB", "kind": "charge", "currency": "JPY", "d_balance": -250000, "d_held": -400000, "note": "Admin chốt"}])
        w = wallets.get("M1")
        ok(w["balance"] == 1850000 and w["held"] == 0 and w["available"] == 1850000, "admin chốt «đã nạp» 2.500 → trừ số dư, đóng tạm giữ", w)
        e14 = wallets.ledger("M1")[0]
        ok(e14["kind"] == "charge" and e14["actor"] == "gateway" and e14["job"] == "JBBB" and e14["event"] == 14, "sổ ghi rõ dòng nào là tiền của đơn nào (gateway gửi)", e14)
        try:
            wallets.apply_events([{"id": 15, "device": "M1", "job": "JD", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": 100}])
            wallets.remove("M1"); ok(False, "bỏ ví đang tạm giữ → từ chối")
        except wallets.WalletError:
            ok(True, "bỏ ví đang tạm giữ tiền cho đơn chờ đối soát → từ chối")
        wallets.apply_events([{"id": 16, "device": "M1", "job": "JD", "kind": "release", "currency": "JPY", "d_balance": 0, "d_held": -100}])
        ok(wallets.remove("M1") and wallets.get("M1") is None and len(wallets.ledger("M1")) >= 6, "bỏ ví (sổ vẫn giữ để tra)")

        print("== 5. Đồng bộ với gateway: gửi bản sao + lời «đã áp», nhận sự kiện ==")
        wallets.save("M2", "apple02@example.com", "CHF")
        wallets.topup("M2", "100", "đầu")

        class GW:
            def __init__(self): self.bodies = []; self.events = [{"id": 21, "device": "M2", "job": "JX", "kind": "purchase", "currency": "CHF", "d_balance": -900, "d_held": 0}]
            def sync(self, body, timeout=12):
                self.bodies.append(body)
                ev, self.events = self.events, []
                return {"ok": True, "scripts_rev": body.get("scripts_rev"), "need_scripts": False, "wallet_events": ev}
        gw = GW()
        clock = [1000.0]
        rep = presence.Reporter(lambda: gw, lambda: ([], []), clock=lambda: clock[0], wallets=wallets)
        rep.once()
        b1 = gw.bodies[-1]
        ok(any(x["device"] == "M2" and x["balance"] == 10000 for x in b1.get("wallets") or []) and 21 not in (b1.get("wallet_acks") or [])
           and wallets.get("M2")["balance"] == 9100, "lần đồng bộ đầu: gửi bản sao ví; nhận sự kiện «mua» → áp ngay (100 − 9 = 91 CHF)", (b1.get("wallets"), wallets.get("M2"), rep.state()))
        clock[0] += 5
        rep.once()
        b2 = gw.bodies[-1]
        ok(len(gw.bodies) == 2 and b2.get("wallet_acks") == [21] and any(x["device"] == "M2" and x["balance"] == 9100 for x in b2["wallets"]) and wallets.pending_acks() == [],
           "vừa áp sự kiện → nhịp sau gửi ngay lời «đã áp» + bản sao số dư mới; gateway nhận xong thì thôi gửi", b2.get("wallet_acks"))

        print("== 6. Gói «1 lần»: chữ «Remaining: 1» phải nằm trong ĐÚNG ô gói ==")
        L = lambda t, x, y, w=60, h=20: {"text": t, "x": x, "y": y, "w": w, "h": h}
        # hai ô cạnh nhau: ô sale 500 (có Remaining: 1) và ô thường 500 (không có) — bố cục ngang như danh sách eFootball
        lines = [L("500", 200, 300), L("Remaining: 1", 200, 260, 120), L("CHF 2.30", 200, 420), L("500", 800, 300), L("CHF 3.80", 800, 420)]
        left = [stepexec._flat("Remaining: 1")]
        ok(stepexec.once_left_in_card(lines, (200, 300), left, (1334, 750)), "ô sale 500 có «Remaining: 1» trong ô → còn mua được")
        ok(not stepexec.once_left_in_card(lines, (800, 300), left, (1334, 750)), "ô thường 500 bên cạnh: «Remaining: 1» thuộc ô kia → KHÔNG tính")
        ok(not stepexec.once_left_in_card([L("500", 200, 300), L("CHF 2.30", 200, 420)], (200, 300), left, (1334, 750)), "ô không có chữ → gói đã mua / hết lượt")
        ok(not stepexec.once_left_in_card([L("500", 200, 300), L("Remaining: 1", 200, 700, 120)], (200, 300), left, (1334, 750)), "chữ ở quá xa ô gói → không tính")
        print("== 7. Bộ chạy đơn: gói «1 lần» — kiểm ô gói trước khi mua (không bấm gì) ==")
        import numpy as np
        stepexec._sleep = lambda *a, **k: None                          # bài thử: không chờ thật

        class E:
            def __init__(self, lines): self.lines = lines
            def screenshot(self): return np.zeros((750, 1334, 3), np.uint8)
            def text_lines(self, img=None): return list(self.lines)

        class H:
            def __init__(self): self.sent = []
            def send(self, c): self.sent.append(c)

        class Nv:
            def __init__(self, lines): self.e, self.h = E(lines), H()
        sale = [L("500", 200, 300), L("Remaining: 1", 200, 260, 120), L("CHF 2.30", 200, 420), L("500", 800, 300), L("CHF 3.80", 800, 420)]
        steps = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}", "near": "{{package.price_text}}", "timeout": 0}]}
        pv = {"package.ocr_text": "500", "package.price_text": "CHF 2.30", "package.name": "Coin Sale 500", "package.code": "sale_500"}
        item = {"code": "sale_500", "name": "Coin Sale 500", "limit_type": "once"}
        pkgs = [{"code": "coin_500", "ocr_text": "500", "price_text": "CHF 3.80"}, {"code": "sale_500", "ocr_text": "500"}]
        mk = lambda lines, rules=None: jobflow.JobFlow(Nv(lines), None, {"id": "J1", "items": [item]}, {"rules": rules or [], "packages": pkgs}, steps)
        f1 = mk(sale)
        ok(f1._once_left(item, pv) == (True, "") and not [c for c in f1.nav.h.sent if c != "home"],
           "ô sale 500 (500 · CHF 2.30) có «Remaining: 1» → còn mua được; không bấm gì", f1._once_left(item, pv))
        f2 = mk([L("500", 800, 300), L("CHF 3.80", 800, 420)])
        r2 = f2._once_left(item, pv)
        ok(r2[0] is False and "đã mua" in r2[1], "ô sale 500 không còn trên cửa hàng (chỉ còn ô thường 500 · CHF 3.80) → «đã mua rồi», không mua nhầm gói thường", r2)
        f2b = jobflow.JobFlow(Nv([L("500", 800, 300), L("CHF 3.80", 800, 420)]), None, {"id": "J1", "items": [item]},
                              {"rules": [], "packages": [{"code": "coin_500", "ocr_text": "500"}, {"code": "sale_500", "ocr_text": "500"}]}, steps)
        r2b = f2b._once_left(item, pv)
        ok(r2b[0] is None and "lệch dữ liệu" in r2b[1], "…nhưng gói thường 500 không có giá trong pool (không giải thích được ô «500» còn trên màn) → KHÔNG "
           "kết luận «đã mua» (lỗi máy, không mua)", r2b)
        f3 = mk([L("500", 200, 300), L("CHF 2.30", 200, 420)])
        r3 = f3._once_left(item, pv)
        ok(r3[0] is False and "Remaining: 1" in r3[1], "ô gói còn nhưng không có «Remaining: 1» → coi như đã mua / hết lượt, không bấm", r3)
        f4 = mk([L("500", 200, 300), L("Còn lại: 1", 200, 260, 120), L("CHF 2.30", 200, 420)], rules=[{"when": "once_left", "value": "Còn lại: 1"}])
        ok(f4._once_left(item, pv) == (True, ""), "chữ «còn 1 lượt» lấy theo luật once_left của pool (game tiếng khác)")
        f5 = jobflow.JobFlow(None, None, {"id": "J1"}, {}, {}, apple={"account": "apple01@example.com", "password": "Mk-Apple#1"})
        ok(f5.apple == {"account": "apple01@example.com", "password": "Mk-Apple#1"}
           and stepexec.describe({"type": "type", "text": "{{apple.password}}"}, {"apple.password": "Mk-Apple#1"}) == "Gõ «{{apple.password}}»",
           "bộ chạy đơn nhận tài khoản / mật khẩu Apple của máy; nhật ký chỉ ghi TÊN biến {{apple.password}}, không ghi mật khẩu")
        print("== 8. Chống áp trùng / tính trùng tiền của đơn ==")
        wallets.save("M3", "apple03@example.com", "JPY")
        wallets.topup("M3", "10.000", "đầu")
        real_save = wallets._save
        boom = {"n": 1}

        def flaky(d):
            if boom["n"]:
                boom["n"] -= 1
                raise OSError("tệp đang bị khoá (giả lập Windows)")
            real_save(d)
        wallets._save = flaky
        evr = [{"id": 31, "device": "M3", "job": "JR", "kind": "refund", "currency": "JPY", "d_balance": 200000, "d_held": 0}]
        try:
            wallets.apply_events(evr)
        except OSError:
            pass
        wallets._save = real_save
        wallets.apply_events(evr)                                      # gateway gửi lại (chưa nhận lời «đã áp»)
        ok(wallets.get("M3")["balance"] == 1200000 and [e["event"] for e in wallets.ledger("M3") if e.get("event")] == [31],
           "lưu danh sách «đã áp» hỏng giữa chừng rồi gateway gửi lại → KHÔNG hoàn hai lần (sổ là bằng chứng đã áp)", wallets.get("M3")["balance"])
        ok(wallets.claim_info("M3") == {"currency": "JPY", "available": 1200000, "applied": [31]},
           "xin đơn: tính ĐỦ mọi dòng sổ + gửi kèm id các khoản đã áp (gateway chỉ cộng khoản tool CHƯA áp) → không cộng hai lần / không bỏ sót", wallets.claim_info("M3"))
        wallets.acked([31])
        wallets.save("M4", "apple04@example.com", "JPY")
        wallets.apply_events([{"id": 41, "device": "M4", "job": "JM", "kind": "purchase", "currency": "JPY", "d_balance": -100, "d_held": 0}])
        try:
            wallets.save("M4", "apple04@example.com", "CHF"); ok(False, "đổi loại tiền khi khoản vừa áp chưa được gateway xác nhận → từ chối")
        except wallets.WalletError as e:
            ok("chưa xác nhận" in str(e), "đổi loại tiền khi khoản vừa áp chưa được gateway xác nhận → từ chối", str(e))
        ok(wallets.rename("M3", "M3-moi") and wallets.get("M3") is None and wallets.get("M3-moi")["balance"] == 1200000
           and wallets.apple("M3-moi")["account"] == "apple03@example.com", "máy đổi tên → ví + sổ đi theo sang tên mới")
        with open(os.path.join(tmp, "wallets.json"), "w", encoding="utf-8") as f:
            f.write('{"wallets": {"M3-moi": ')                       # tệp dở (mất điện)
        try:
            wallets.save("M9", "x@example.com", "JPY"); ok(False, "tệp ví hỏng → từ chối ghi")
        except wallets.WalletError as e:
            ok("khôi phục" in str(e) and open(os.path.join(tmp, "wallets.json"), encoding="utf-8").read().startswith('{"wallets": {"M3-moi"'),
               "tệp ví hỏng → báo lỗi, KHÔNG ghi đè (không xoá sạch ví + mật khẩu đã lưu)", str(e))

        print("== 9. Gói «1 lần»: giá yên, máy ở sai màn hình, thiếu mật khẩu Apple ID ==")
        yen = [L("500", 200, 300), L("¥160", 200, 420), L("Remaining: 1", 200, 460, 120), L("500", 800, 300), L("¥320", 800, 420)]
        ok(stepexec.once_left_in_card(yen, (200, 300), left, (1334, 750)), "giá «¥160» không bị coi là số coin của ô khác → «Remaining: 1» vẫn thuộc đúng ô")
        # Danh sách gói eFootball THẬT (iPhone 8 ngang, cửa hàng ¥, 2026-12-17): bộ đọc chữ bỏ mất «¥» → dòng giá «120» là số thuần, nằm sát
        # «Remaining: 1» hơn dòng số coin «190». Hai ô sale cạnh nhau (190 · ¥120 và 800 · ¥590), đều còn 1 lượt.
        real = [L("27 day(s) 11 hr(s)", 393, 113, 200), L("190", 197, 406), L("Paid: 97", 173, 451, 90), L("Free: 93", 173, 490, 90), L("120", 160, 550),
                L("Remaining: 1", 198, 590, 150), L("27 day(s) 11 hr(s)", 980, 113, 200), L("800", 789, 406), L("Paid: 477", 769, 452, 100),
                L("Free: 323", 768, 489, 100), L("590", 752, 550), L("Remaining: 1", 788, 591, 150)]
        ok(stepexec.once_left_in_card(real, (197, 406), left, (1334, 750), ["120"]) and stepexec.once_left_in_card(real, (789, 406), left, (1334, 750), ["590"]),
           "giá bị đọc mất ký hiệu tiền («120», «590») + biết giá của gói → «Remaining: 1» vẫn thuộc đúng ô (cả hai ô sale)")
        ok(not stepexec.once_left_in_card(real, (197, 406), left, (1334, 750)),
           "(ghi lại) không cho biết giá thì dòng giá số thuần vẫn bị coi là số coin ô khác — vì vậy bộ chạy đơn luôn truyền giá của gói")
        gone = [ln for ln in real if not (ln["text"] == "Remaining: 1" and ln["x"] < 500)]
        ok(not stepexec.once_left_in_card(gone, (197, 406), left, (1334, 750), ["120"]) and stepexec.once_left_in_card(gone, (789, 406), left, (1334, 750), ["590"]),
           "ô 190 đã hết lượt (mất «Remaining: 1»), ô 800 bên cạnh còn → chữ của ô bên cạnh KHÔNG được tính cho ô 190")
        # giá của ô này trùng SỐ COIN của ô bên cạnh (Starter Set 50 coin giá ¥100 cạnh Starter Set 100 coin giá ¥300): số coin ô kia không bị bỏ nhầm
        sets = [L("50", 189, 406), L("100", 161, 550), L("Remaining: 1", 198, 590, 150), L("100", 786, 406), L("300", 751, 550)]
        ok(stepexec.once_left_in_card(sets, (189, 406), left, (1334, 750), ["100"]) and not stepexec.once_left_in_card(sets, (786, 406), left, (1334, 750), ["300"]),
           "giá ô này («100») trùng số coin ô bên cạnh: ô 50 coin còn lượt; ô 100 coin (không có chữ) KHÔNG được hưởng «Remaining: 1» của ô kia")
        # Danh sách 2 HÀNG, cùng cột: ô trên 300 coin · giá 100 · «Remaining: 1»; ô dưới 50 coin · giá 100, ĐÃ MUA (không có chữ). Chữ của ô
        # trên nằm sát số coin ô dưới (100 px) hơn số coin của chính nó (185 px).
        for tag, pr in (("giá đọc mất ký hiệu tiền", "100"), ("giá còn ký hiệu tiền", "¥100")):
            grid = [L("300", 200, 136), L(pr, 170, 281), L("Remaining: 1", 200, 321, 150), L("50", 200, 421), L(pr, 170, 566)]
            ok(stepexec.once_left_in_card(grid, (200, 136), left, (1334, 750), ["100"]), "2 hàng cùng cột (%s): ô TRÊN có «Remaining: 1» → còn mua được" % tag)
            ok(not stepexec.once_left_in_card(grid, (200, 421), left, (1334, 750), ["100"]),
               "2 hàng cùng cột (%s): ô DƯỚI đã mua KHÔNG được hưởng «Remaining: 1» của ô trên (không mua lại gói đã mua)" % tag)
            ok(not stepexec.once_left_in_card(grid, (200, 421), left, (1334, 750)), "2 hàng cùng cột (%s), không cho biết giá: ô dưới vẫn KHÔNG được tính" % tag)
        # giá của gói (100) cũng xuất hiện ở ô KHÁC cùng cột, không nằm ngay dưới chữ của gói → dòng đó không bị bỏ khỏi phép so
        far = [L("300", 200, 136), L("360", 170, 281), L("Remaining: 1", 200, 321, 150), L("50", 200, 421), L("100", 170, 566)]
        ok(not stepexec.once_left_in_card(far, (200, 421), left, (1334, 750), ["360"]),
           "giá khai cho gói trùng dòng giá của ô TRÊN (không nằm dưới chữ của gói) → không bị bỏ nhầm, ô dưới vẫn không được tính")
        pv9 = {"package.ocr_text": "190", "package.price_text": "120", "package.name": "Coin Sale 190", "package.code": "sale_190"}
        it9 = {"code": "sale_190", "name": "Coin Sale 190", "limit_type": "once"}
        f9 = mk(real); f9.pool = {"rules": [], "packages": [{"code": "sale_190", "ocr_text": "190"}, {"code": "sale_800", "ocr_text": "800"}]}
        ok(f9._once_left(it9, pv9) == (True, ""), "bộ chạy đơn, màn thật: gói «1 lần» 190 · ¥120 (giá đọc thành «120») → CÒN mua được", f9._once_left(it9, pv9))
        f9b = mk(gone); f9b.pool = f9.pool
        r9b = f9b._once_left(it9, pv9)
        ok(r9b[0] is False and "hết lượt" in r9b[1], "bộ chạy đơn, màn thật: ô 190 không còn «Remaining: 1» → «đã mua / hết lượt», không mua", r9b)
        f6 = mk([L("Trang chủ", 600, 100), L("Sự kiện", 600, 200)])
        f6.pool = {"rules": [], "packages": [{"code": "coin_500", "ocr_text": "500"}, {"code": "sale_500", "ocr_text": "500"}]}
        r6 = f6._once_left(item, pv)
        ok(r6[0] is None and "màn hình khác" in r6[1], "không thấy cửa hàng (máy ở màn hình khác) → lỗi máy, KHÔNG báo khách «đã mua»", r6)
        f7 = mk([L("500", 800, 300), L("CHF 3.80", 800, 420)])
        f7.pool = {"rules": [], "packages": [{"code": "coin_500", "ocr_text": "500", "price_text": "CHF 3.80"}, {"code": "sale_500", "ocr_text": "500"}]}
        ok(f7._once_left(item, pv)[0] is False, "đang ở cửa hàng (thấy ô gói khác) mà không có ô sale 500 → «đã mua rồi»")
        st8 = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "type", "text": "{{apple.password}}"}], "login": [], "finish": []}
        f8 = jobflow.JobFlow(Nv([]), None, {"id": "J8", "items": [item], "login": {"username": "k@example.com", "apple.password": "cua-khach"}}, {"rules": []}, st8)
        jobflow.validate, real_validate = (lambda pool, st: []), jobflow.validate
        try:
            try:
                f8._flow(); ok(False, "thiếu mật khẩu Apple ID → dừng trước khi đăng nhập")
            except stepexec.ConfigError as e:
                ok("apple.password" in str(e), "bước mua cần {{apple.password}} mà máy chưa lưu → dừng NGAY trước khi đăng nhập (trường «apple.password» của khách không thay được)", str(e))
        finally:
            jobflow.validate = real_validate

        print("== 10. Ví khai trên web nạp → đồng bộ về tool ==")
        for fn in ("wallets.json", "wallet-ledger.jsonl"):          # các mục trên để lại tệp ví hỏng (bài thử «tệp hỏng») → bắt đầu sạch
            if os.path.exists(os.path.join(tmp, fn)):
                os.remove(os.path.join(tmp, fn))
        C = lambda **kw: dict({"device": "W1", "apple_account": "vi.w1@example.com", "currency": "¥", "active": True, "note": "máy w1", "rev": 1,
                               "balance": 500000, "balance_rev": 1}, **kw)
        rep = lambda m="W1": next((w for w in wallets.report() if w["device"] == m), None)
        ok(wallets.apply_config(None) == {"applied": 0, "errors": []} and wallets.apply_config([None, {"device": "W0"}, C(rev=0), C(currency="12"), C(apple_account=""), C(rev=True)])["applied"] == 0
           and wallets.get("W1") is None, "dòng lạ / thiếu tài khoản / loại tiền sai / rev sai → không khai gì")
        r = wallets.apply_config([C()])
        w = wallets.get("W1")
        ok(r == {"applied": 1, "errors": []} and w["apple_account"] == "vi.w1@example.com" and w["currency"] == "JPY" and w["balance"] == 500000 and w["active"] and w["note"] == "máy w1",
           "khai ví từ web: tài khoản + loại tiền (¥ → JPY) + số dư đặt đúng bằng số admin nhập", w)
        ok(rep()["web_rev"] == 1 and rep()["web_balance_rev"] == 1, "bản sao ví báo lại hai số rev đã áp (web mới giao đơn cho máy)")
        n0 = len(wallets.ledger("W1"))
        ok(wallets.apply_config([C()])["applied"] == 0 and len(wallets.ledger("W1")) == n0, "web gửi lại đúng cấu hình cũ (mỗi nhịp đồng bộ) → không ghi thêm gì vào sổ")
        wallets.apply_events([{"id": 9001, "device": "W1", "kind": "purchase", "currency": "JPY", "d_balance": -120000, "d_held": 0, "job": "77"}])
        ok(wallets.get("W1")["balance"] == 380000 and wallets.apply_config([C()])["applied"] == 0 and wallets.get("W1")["balance"] == 380000,
           "tiền của đơn trừ vào ví; web gửi lại lần đặt số dư CŨ → KHÔNG đặt lại (số dư không bật về con số đã nhập)")
        wallets.save("W1", "vi.w1@example.com", "JPY", note="máy w1", password="mat-khau-w1")
        ok(wallets.apply_config([C(rev=2, note="đổi ghi chú", active=False)])["applied"] == 1 and wallets.get("W1")["note"] == "đổi ghi chú" and not wallets.get("W1")["active"]
           and wallets.get("W1")["balance"] == 380000 and wallets.get("W1")["has_password"] and wallets.claim_info("W1") is None,
           "sửa thông tin (rev mới, balance_rev cũ): đổi ghi chú / tắt ví, số dư + mật khẩu Apple ID giữ nguyên; ví tắt → không kiểm tiền")
        ok(wallets.apply_config([C(rev=3, balance=900000, balance_rev=2)], defer_balance=True)["applied"] == 1 and wallets.get("W1")["balance"] == 380000
           and rep()["web_rev"] == 3 and rep()["web_balance_rev"] == 1, "web còn tiền của đơn chưa gửi hết → áp thông tin nhưng CHƯA đặt số dư (và chưa báo đã đặt)")
        ok(wallets.apply_config([C(rev=3, balance=900000, balance_rev=2)])["applied"] == 1 and wallets.get("W1")["balance"] == 900000 and rep()["web_balance_rev"] == 2
           and wallets.ledger("W1")[0]["kind"] == "adjust" and wallets.ledger("W1")[0]["d_balance"] == 520000 and wallets.ledger("W1")[0]["actor"] == "web",
           "nhịp sau: đặt số dư = số mới (một dòng «chỉnh số dư» +5.200 ¥ do web)", wallets.ledger("W1")[:1])
        ok(wallets.apply_config([C(rev=4, apple_account="VI.W1@example.com", balance=900000, balance_rev=2)])["applied"] == 1 and wallets.get("W1")["has_password"],
           "tài khoản chỉ khác HOA/thường → vẫn là tài khoản đó, giữ mật khẩu")
        ok(wallets.apply_config([C(rev=5, apple_account="khac@example.com", balance=900000, balance_rev=2)])["applied"] == 1 and not wallets.get("W1")["has_password"]
           and wallets.get("W1")["apple_account"] == "khac@example.com", "đổi sang tài khoản Apple KHÁC → xoá mật khẩu đã lưu (là của tài khoản cũ)")
        # đổi loại tiền
        wallets.apply_events([{"id": 9002, "device": "W1", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": 50000, "job": "78"}])
        chf = C(rev=6, apple_account="khac@example.com", currency="CHF", balance=6350, balance_rev=3)
        ok(wallets.apply_config([chf])["applied"] == 0 and wallets.get("W1")["currency"] == "JPY", "đổi loại tiền khi vừa nhận tiền của đơn mà web chưa xác nhận → chờ nhịp sau, chưa đổi")
        wallets.acked([9001, 9002])
        r = wallets.apply_config([dict(chf, balance_rev=2)])
        ok(r["applied"] == 0 and len(r["errors"]) == 1 and "tạm giữ" in r["errors"][0] and "nhập lại số dư" in r["errors"][0]
           and wallets.get("W1")["currency"] == "JPY" and rep()["web_rev"] == 5,
           "đổi loại tiền KHÔNG kèm số dư mới khi sổ còn TẠM GIỮ (có thể là thật) → không đổi, báo cách gỡ (chốt đơn / nhập lại số dư)", r)
        wallets.apply_events([{"id": 9003, "device": "W1", "kind": "release", "currency": "JPY", "d_balance": 0, "d_held": -50000, "job": "78"}])
        wallets.acked([9003])
        r = wallets.apply_config([chf])
        w = wallets.get("W1")
        ok(r == {"applied": 1, "errors": []} and w["currency"] == "CHF" and w["balance"] == 6350 and w["held"] == 0 and rep()["web_rev"] == 6 and rep()["web_balance_rev"] == 3
           and wallets._totals(wallets._ledger(), "W1", "JPY") == (0, 0), "hết tạm giữ → đổi sang CHF: số dư JPY về 0, số dư CHF = số admin nhập", w)
        ok(wallets.claim_info("W1")["currency"] == "CHF" and wallets.claim_info("W1")["available"] == 6350, "xin đơn: gửi đúng loại tiền + số còn dùng được mới")
        # sổ lệch tạm giữ (bản tool khác nhận mất «tạm giữ», chỉ nhận «nhả») + đổi loại tiền KÈM số dư mới (web nạp chỉ cho nhập khi không có đơn
        # chờ đối soát) → đưa số dư + tạm giữ loại tiền cũ về 0, áp loại tiền mới — không kẹt mãi với lời báo «chốt đơn» không có thật
        w6 = C(device="W6", apple_account="vi.w6@example.com", balance=200000, balance_rev=1)
        wallets.apply_config([chf, w6])
        wallets.apply_events([{"id": 9301, "device": "W6", "kind": "release", "currency": "JPY", "d_balance": 0, "d_held": -120000, "job": "91"}])
        wallets.acked([9301])
        ok(wallets.get("W6")["held"] == -120000, "(chuẩn bị) sổ lệch: tạm giữ âm")
        r = wallets.apply_config([chf, dict(w6, rev=2, currency="CHF", balance=5000, balance_rev=2, balance_after_event=9301)])
        w6v = wallets.get("W6")
        ok(r["errors"] == [] and w6v["currency"] == "CHF" and w6v["balance"] == 5000 and w6v["held"] == 0 and wallets._totals(wallets._ledger(), "W6", "JPY") == (0, 0),
           "đổi loại tiền kèm số dư mới khi sổ lệch tạm giữ → đổi được, loại tiền cũ về 0 cả số dư lẫn tạm giữ", [r, w6v])
        w7 = C(device="W7", apple_account="vi.w7@example.com", balance=200000, balance_rev=1)
        wallets.apply_config([chf, w6, w7])
        wallets.apply_events([{"id": 9401, "device": "W7", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": 70000, "job": "92"}])
        wallets.acked([9401])
        w7chf = dict(w7, rev=2, currency="CHF", balance=4000, balance_rev=2, balance_after_event=9401)
        r = wallets.apply_config([chf, w6, w7chf], defer_balance=True)
        ok(r["errors"] == [] and wallets.get("W7")["currency"] == "JPY" and wallets.get("W7")["held"] == 70000,
           "đổi loại tiền kèm số dư mới nhưng web còn gửi dở tiền của đơn → chờ nhịp sau, KHÔNG báo lỗi «nhập lại số dư» (vừa nhập rồi)", r)
        r = wallets.apply_config([chf, w6, w7chf])
        ok(r["errors"] == [] and wallets.get("W7")["currency"] == "CHF" and wallets.get("W7")["balance"] == 4000 and wallets._totals(wallets._ledger(), "W7", "JPY") == (0, 0),
           "nhịp sau: tạm giữ DƯƠNG lệch của loại tiền cũ cũng về 0 cùng số dư", wallets.get("W7"))
        # nhiều máy, mỗi máy một loại tiền; một dòng hỏng không chặn dòng khác
        r = wallets.apply_config([chf, C(device="W2", apple_account="vi.w2@example.com", currency="kr", balance=10000), {"device": "W3"}, C(device="W4", apple_account="vi.w4@example.com", balance=None, balance_rev=0)])
        ok(r["applied"] == 2 and wallets.get("W2")["currency"] == "KR" and wallets.get("W2")["balance"] == 10000 and wallets.get("W4")["balance"] == 0 and wallets.get("W3") is None,
           "nhiều máy mỗi máy một loại tiền; dòng hỏng bị bỏ qua, các máy khác vẫn được khai", r)
        # bỏ ví ở tool / đổi tên máy: cấu hình cũ trên web KHÔNG dựng lại ví ma với số dư cũ
        wallets.apply_events([{"id": 9004, "device": "W2", "kind": "purchase", "currency": "KR", "d_balance": -4000, "d_held": 0, "job": "79"}])
        w2 = C(device="W2", apple_account="vi.w2@example.com", currency="kr", balance=10000)
        w4 = C(device="W4", apple_account="vi.w4@example.com", balance=None, balance_rev=0)
        ALL = [chf, w2, w4]
        wallets.remove("W2")
        ok(wallets.apply_config(ALL)["applied"] == 0 and wallets.get("W2") is None and rep("W2") is None,
           "bỏ ví ở tool: web gửi lại cấu hình CŨ → không dựng lại (web thấy máy chưa nhận → chưa giao đơn)")
        wallets.save("W2", "tu.khai.o.tool@example.com", "KR")
        ok(rep("W2")["web_rev"] == 0 and rep("W2")["web_balance_rev"] == 0 and wallets.apply_config(ALL)["applied"] == 0 and wallets.get("W2")["apple_account"] == "tu.khai.o.tool@example.com",
           "bỏ ví rồi khai lại NGAY Ở TOOL (tài khoản khác): báo web «chưa áp» (0/0) → web không giao đơn rồi ghi nhầm tài khoản", rep("W2"))
        ok(wallets.apply_config([chf, dict(w2, rev=2), w4])["applied"] == 1 and wallets.get("W2")["balance"] == 6000 and rep("W2")["web_rev"] == 2,
           "admin LƯU LẠI trên web (rev mới) → ví trở lại, số dư theo SỔ (6.000), không bật về số đã nhập cũ")
        ALL[1] = dict(w2, rev=2)
        wallets.rename("W2", "W2b")
        r = wallets.apply_config(ALL)
        ok(r["applied"] == 0 and wallets.get("W2") is None and wallets.get("W2b")["balance"] == 6000 and rep("W2b")["web_rev"] == 0 and rep("W2") is None,
           "máy đổi tên: ví + sổ sang tên mới; cấu hình web của TÊN CŨ không dựng ví ma (không có ví 2 nơi cùng số dư)", [r, wallets.report()])
        # sửa ví khai-trên-web ngay ở tool → nhịp sau web áp lại (mật khẩu vừa nhập giữ nguyên)
        wallets.save("W1", "khac@example.com", "CHF", note="sửa ở tool", active=False, password="mk-moi")
        ok(rep()["web_rev"] == 0 and wallets.claim_info("W1") is None, "sửa ví khai-trên-web ở tool (tắt ví): báo web «chưa khớp» ngay (web_rev 0) → web chưa giao đơn")
        r = wallets.apply_config(ALL)
        ok(r["applied"] == 1 and wallets.get("W1")["active"] and wallets.get("W1")["note"] == "máy w1" and wallets.get("W1")["has_password"] and rep()["web_rev"] == 6
           and wallets.get("W1")["balance"] == 6350 and wallets.claim_info("W1") is not None, "nhịp sau: web áp lại thông tin (bật lại ví), mật khẩu mới giữ, số dư không đổi → máy không đứng chờ mãi", wallets.get("W1"))
        # ĐẶT SỐ DƯ quanh lúc có đơn: mốc balance_after_event
        base = C(device="W5", apple_account="vi.w5@example.com", balance=500000, balance_rev=10, balance_after_event=9100)
        wallets.apply_config(ALL + [base])
        ev = lambda i, d: {"id": i, "device": "W5", "kind": "purchase", "currency": "JPY", "d_balance": d, "d_held": 0, "job": str(i)}
        wallets.apply_events([ev(9101, -120000)])
        ok(wallets.get("W5")["balance"] == 380000, "đơn xong sau lần đặt → trừ vào số dư (3.800)")
        nxt = dict(base, rev=2, balance=900000, balance_rev=11, balance_after_event=9101)
        wallets.apply_events([ev(9102, -120000)])                # đơn đang mua dở lúc admin nhập: sự kiện sinh SAU mốc nhưng tới CÙNG nhịp, trước cấu hình
        wallets.apply_config(ALL + [nxt])
        ok(wallets.get("W5")["balance"] == 780000, "admin nhập 9.000 (mốc 9101), đơn 9102 xong sau mốc nhưng tới TRƯỚC lần đặt → vẫn bị trừ: 7.800 (không bật lên 9.000)", wallets.get("W5"))
        ok(wallets.apply_config(ALL + [dict(nxt, rev=3, balance=900000, balance_rev=12, balance_after_event=9102)])["applied"] == 1 and wallets.get("W5")["balance"] == 900000,
           "nhập lại 9.000 sau khi đơn 9102 đã tính (mốc 9102) → đúng 9.000")
        # lưu wallets.json hỏng NGAY SAU khi ghi dòng sổ «đặt số dư»: nhịp sau không đặt lần nữa (đặt lại sẽ xoá tiền của đơn tới trong lúc đó)
        nxt2 = dict(nxt, rev=4, balance=1000000, balance_rev=13, balance_after_event=9102)
        real_save = wallets._save
        def boom(d): raise OSError("đĩa bận")
        wallets._save = boom
        try:
            try:
                wallets.apply_config(ALL + [nxt2]); ok(False, "lưu hỏng phải báo lỗi")
            except OSError:
                ok(wallets.get("W5")["balance"] == 1000000 and rep("W5")["web_balance_rev"] == 12, "lưu tệp ví hỏng sau khi đã ghi sổ: sổ đã có dòng đặt 10.000, tệp chưa ghi nhận")
        finally:
            wallets._save = real_save
        wallets.apply_events([ev(9103, -120000)])
        wallets.apply_config(ALL + [nxt2])
        ok(wallets.get("W5")["balance"] == 880000 and rep("W5")["web_balance_rev"] == 13 and sum(1 for e in wallets._ledger() if e.get("web_balance_rev") == 13) == 1,
           "nhịp sau: KHÔNG đặt lại lần nữa (dòng sổ là bằng chứng) → đơn 9103 vẫn bị trừ: 8.800", wallets.get("W5"))
        # sổ lệch TẠM GIỮ (sự kiện «tạm giữ» bị bản tool khác nhận mất trước khi có mã bản tool, chỉ nhận được «nhả»): đặt số dư từ web cũng
        # đặt lại tạm giữ — không thì «còn dùng được» cao hơn thật / ví kẹt tạm giữ
        wallets.apply_events([{"id": 9201, "device": "W5", "kind": "release", "currency": "JPY", "d_balance": 0, "d_held": -120000, "job": "88"}])
        ok(wallets.get("W5")["held"] == -120000 and wallets.get("W5")["available"] == 1000000, "(chuẩn bị) sổ lệch: tạm giữ âm → còn dùng được cao hơn số dư")
        wallets.apply_config(ALL + [dict(nxt2, rev=5, balance=880000, balance_rev=14, balance_after_event=9201)])
        ok(wallets.get("W5")["held"] == 0 and wallets.get("W5")["balance"] == 880000 and wallets.get("W5")["available"] == 880000,
           "nhập lại số dư trên web → tạm giữ về 0 (không có đơn chờ đối soát lúc nhập), còn dùng được = đúng số nhập", wallets.get("W5"))
        wallets.apply_events([{"id": 9202, "device": "W5", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": 50000, "job": "89"},
                              {"id": 9203, "device": "W5", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": 30000, "job": "90"}])
        wallets.apply_config(ALL + [dict(nxt2, rev=6, balance=880000, balance_rev=15, balance_after_event=9202)])
        ok(wallets.get("W5")["held"] == 30000 and wallets.get("W5")["available"] == 850000,
           "tạm giữ của đơn SAU mốc vẫn giữ (30.000), tạm giữ trước mốc (đã nằm trong số admin nhập) bỏ", wallets.get("W5"))
        # admin bỏ khai trên web: ví ở tool giữ nguyên, thôi là ví khai-trên-web
        wallets.apply_config(ALL)
        ok(wallets.get("W5")["balance"] == 880000 and rep("W5")["web_rev"] == 0 and wallets.apply_config([])["applied"] == 0 and wallets.get("W1") is not None and rep()["web_rev"] == 0,
           "admin bỏ khai trên web (máy không còn trong danh sách, kể cả danh sách rỗng) → ví ở tool giữ nguyên, hết gắn với web")

        # luồng nền đồng bộ: áp tiền của đơn TRƯỚC rồi mới áp cấu hình; đủ một lô sự kiện thì hoãn đặt số dư
        calls = []

        class FakeW:
            def report(self): return []
            def pending_acks(self): return []
            def acked(self, ids): pass
            def apply_events(self, ev): calls.append(("events", len(ev))); return len(ev)
            def apply_config(self, cfg, defer_balance=False): calls.append(("config", len(cfg), defer_balance)); return {"applied": 1, "errors": list(self.errs)}
            errs = []

        class FakeGw:
            def __init__(self, resp): self.resp = resp
            def sync(self, body, timeout=12): return dict(self.resp, scripts_rev=body.get("scripts_rev"), need_scripts=False)
        def tick(resp, w):
            rp = presence.Reporter(lambda: FakeGw(resp), lambda: ([], []), wallets=w)
            rp.once()
            return rp
        evs = [{"id": i} for i in range(1, 4)]
        fw = FakeW()
        rp = tick({"ok": True, "wallet_events": evs, "wallet_config": [C()]}, fw)
        ok(calls == [("events", 3), ("config", 1, False)], "đồng bộ: áp tiền của đơn trước, rồi áp ví khai trên web", calls)
        del calls[:]
        tick({"ok": True, "wallet_events": evs, "wallet_events_more": True, "wallet_config": [C()]}, fw)
        ok(calls == [("events", 3), ("config", 1, True)], "web báo còn sự kiện chưa gửi hết (wallet_events_more) → hoãn đặt số dư", calls)
        del calls[:]
        tick({"ok": True, "wallet_events": [], "wallet_config": []}, fw)
        ok(calls == [("config", 0, False)], "web bỏ khai hết (danh sách rỗng) → vẫn báo cho ví biết", calls)
        del calls[:]
        tick({"ok": True, "wallet_events": []}, fw)
        ok(calls == [], "web nạp bản cũ (không có wallet_config) → không đụng tới ví khai trên web", calls)
        del calls[:]
        fw.errs = ["máy «W1»: ví đang tạm giữ"]
        rp = tick({"ok": True, "wallet_events": [], "wallet_config": [C()]}, fw)
        ok("ví khai trên web nạp chưa áp được" in (rp.state().get("wallet_error") or ""), "ví khai trên web không áp được → hiện lỗi ở trạng thái đồng bộ", rp.state())
    finally:
        store.DATA_DIR = real
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
