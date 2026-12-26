#!/usr/bin/env python3
"""
Kiểm VÍ của từng máy do TOOL quản lý (app/wallets.py) + đồng bộ ví với gateway (presence.Reporter):
khai ví, mã hoá mật khẩu Apple ID, nạp / chỉnh số dư, áp tiền của đơn do gateway gửi (mỗi sự kiện MỘT lần), báo «đã áp», bản sao gửi gateway,
gói «1 lần» còn mua được (chữ «Remaining: 1» trong đúng ô gói).

    ./.venv/bin/python app/tests/test_wallets.py
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import store, wallets, presence, jobflow, stepexec

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


LEDGER = "wallet-ledger.jsonl"


def _raw(name):
    with open(os.path.join(store.DATA_DIR, name), "rb") as f:
        return f.read()


def _put(name, data):
    with open(os.path.join(store.DATA_DIR, name), "wb") as f:
        f.write(data)


def _new_wallet(hold=0):
    """Thư mục dữ liệu mới + ví T1 (JPY, 100.000 ×100 = 1.000 ¥), tuỳ chọn đang tạm giữ."""
    store.DATA_DIR = tempfile.mkdtemp(prefix="ipf-wal-")
    wallets.save("T1", "may@example.com", "JPY")
    wallets.topup("T1", "1000")
    if hold:
        wallets.apply_events([{"id": 3, "device": "T1", "kind": "hold", "currency": "JPY", "d_balance": 0, "d_held": hold}])


def _torn_files():
    return sorted(n for n in os.listdir(store.DATA_DIR) if n.startswith(LEDGER + ".torn-"))


BUY = lambda i, n=-30000: {"id": i, "device": "T1", "job": "J%d" % i, "kind": "purchase", "currency": "JPY", "d_balance": n, "d_held": 0}


def torn_tests():
    print("== 12. Sổ ví có dòng CUỐI ghi dở (mất điện giữa lúc ghi) → dòng ghi kế tiếp không được dính vào mà mất ==")
    real = store.DATA_DIR
    try:
        for what, tail in (("cắt giữa dòng", b'{"t": 1, "machine": "T1", "kind": "top'), ("toàn byte 0", b"\x00" * 40), ("cắt giữa một chữ có dấu", '{"note": "nạ'.encode("utf-8")[:-1])):
            for name, do, want in (("nạp tiền", lambda: wallets.topup("T1", "5"), 100500), ("áp tiền đơn", lambda: wallets.apply_events([BUY(7)]), 70000)):
                _new_wallet()
                whole = _raw(LEDGER)
                _put(LEDGER, whole + tail)
                bal = wallets.get("T1")["balance"]
                do()
                torn = _torn_files()
                ok(bal == 100000 and wallets.get("T1")["balance"] == want and _raw(LEDGER).startswith(whole) and _raw(LEDGER).count(b"\n") == whole.count(b"\n") + 1
                   and len(torn) == 1 and _raw(torn[0]) == tail,
                   "%s → %s: dòng mới KHÔNG mất, số dư đúng, các dòng cũ nguyên byte, mảnh dở cất riêng" % (what, name), (bal, wallets.get("T1")["balance"], torn, _raw(LEDGER)))
        wallets.apply_events([BUY(7)])
        ok(wallets.get("T1")["balance"] == 70000 and wallets._load()["applied"] == [7], "…web gửi lại cùng sự kiện → không áp lần hai")
        # dòng cuối TRỌN VẸN, chỉ thiếu dấu xuống dòng → giữ, chỉ thêm xuống dòng
        _new_wallet()
        whole = _raw(LEDGER)
        _put(LEDGER, whole.rstrip(b"\r\n"))
        wallets.topup("T1", "5")
        ok(wallets.get("T1")["balance"] == 100500 and not _torn_files() and _raw(LEDGER).startswith(whole.rstrip(b"\r\n") + b"\n"),
           "dòng cuối trọn vẹn mà thiếu dấu xuống dòng → chỉ thêm xuống dòng, không cất gì, cả hai dòng đều tính", _raw(LEDGER))
        # cả tệp chỉ có một mảnh dở
        _new_wallet()
        _put(LEDGER, b'{"t": 1')
        wallets.topup("T1", "5")
        ok(wallets.get("T1")["balance"] == 500 and [_raw(n) for n in _torn_files()] == [b'{"t": 1'], "sổ chỉ có một mảnh dở → cất, ghi dòng mới vào đầu sổ")
        # không cất được mảnh dở → không ghi gì
        _new_wallet()
        _put(LEDGER, _raw(LEDGER) + b'{"do')
        before, real_open = _raw(LEDGER), open
        import builtins

        def no_torn(file, mode="r", *a, **k):
            if ".torn-" in str(file):
                raise OSError(28, "hết chỗ (giả)")
            return real_open(file, mode, *a, **k)
        builtins.open = no_torn
        try:
            got = "ghi"
            try:
                wallets.topup("T1", "5")
            except OSError:
                got = "ném"
        finally:
            builtins.open = real_open
        ok(got == "ném" and _raw(LEDGER) == before, "không cất được mảnh dở (hết chỗ) → ném lỗi, sổ nguyên từng byte", got)
        # đổi tên máy: ghi lại cả sổ
        _new_wallet()
        _put(LEDGER, _raw(LEDGER) + b'{"do')
        ok(wallets.rename("T1", "T2") and wallets.get("T2")["balance"] == 100000 and [_raw(n) for n in _torn_files()] == [b'{"do'],
           "đổi tên máy khi dòng cuối ghi dở → mảnh dở được cất, ví + sổ sang tên mới")
    finally:
        store.DATA_DIR = real


def fault_tests():
    print("== 13. Sổ ví / tệp ví bị giữ, tệp ví hỏng → ném: không coi là «hết tiền» / «không có ví», không ghi gì ==")
    from io_faults import fail_read, fail_replace
    real, wait = store.DATA_DIR, store.BUSY_WAIT
    store.BUSY_WAIT = 0.001
    C = lambda **k: dict({"device": "T1", "apple_account": "may@example.com", "currency": "JPY", "rev": 1, "balance_rev": 1, "balance": 100000}, **k)
    acts = (("xin đơn (claim_info)", lambda: wallets.claim_info("T1")), ("xem ví", lambda: wallets.get("T1")), ("báo web (report)", wallets.report),
            ("đổi tên máy", lambda: wallets.rename("T1", "T2")), ("bỏ ví đang tạm giữ", lambda: wallets.remove("T1")),
            ("đổi loại tiền khi ví còn tiền", lambda: wallets.save("T1", "may@example.com", "CHF")), ("nạp tiền", lambda: wallets.topup("T1", "5")),
            ("áp tiền đơn", lambda: wallets.apply_events([BUY(7)])), ("web đặt số dư", lambda: wallets.apply_config([C()])))

    def attempt(fn):
        try:
            fn()
            return "không ném"
        except wallets.WalletError as e:
            return str(e)
    files = lambda: {n: _raw(n) for n in os.listdir(store.DATA_DIR) if not n.endswith(".lock")}
    try:
        for name, fn in acts:
            _new_wallet(hold=500)
            before = files()
            with fail_read(LEDGER):
                busy = attempt(fn)
            ok("giữ" in busy and files() == before, "%s: sổ bị giữ → WalletError, mọi tệp nguyên byte" % name, busy)
        _new_wallet()
        with fail_read(LEDGER, 1):
            wallets.apply_config([C()])
        ok(wallets.get("T1")["balance"] == 100000, "sổ bị giữ thoáng qua lúc web đặt số dư 1.000 → vẫn đúng 1.000 (trước đây cộng đôi thành 2.000)", wallets.get("T1")["balance"])
        # đổi loại tiền + đặt số dư trong cùng một lời của web: đọc sổ một lần, dòng vừa ghi phải được tính
        _new_wallet()
        wallets.apply_config([C(currency="CHF", balance=5000)])
        ok(wallets.get("T1")["balance"] == 5000 and wallets._totals(wallets._ledger(), "T1", "JPY") == (0, 0), "đổi loại tiền kèm số dư mới → số dư cũ về 0, số dư mới đúng")
        # khoá mã hoá đang bị giữ ≠ chưa lưu mật khẩu; tuyệt đối không tạo khoá mới
        _new_wallet()
        wallets.save("T1", "may@example.com", "JPY", password="mk-gia")
        key = _raw("secret.key")
        with fail_read("secret.key"):
            got = attempt(lambda: wallets.apple("T1"))
        ok("secret.key" in got and _raw("secret.key") == key and wallets.apple("T1")["password"] == "mk-gia", "secret.key bị giữ → ném (không phải «chưa lưu mật khẩu»), không tạo khoá mới", got)
        _new_wallet()
        before = files()
        with fail_replace("wallets.json"):
            got = attempt(lambda: wallets.save("T1", "khac@example.com", "JPY"))
        ok("Không ghi được" in got and files() == before, "tệp ví bị giữ lúc thay → ném, không sót tệp tạm", (got, list(files())))
        _new_wallet()
        for bad in (b'{"wallets": []}', b"[]", b'{"wallets": {"T1": "x"}}'):
            _put("wallets.json", bad)
            ok("sai dạng" in attempt(lambda: wallets.claim_info("T1")), "tệp ví sai dạng %s → ném, không phải «không có ví»" % bad.decode())
    finally:
        store.DATA_DIR, store.BUSY_WAIT = real, wait


BAD1 = b'{"t": 2, "KHONG-IN-RA": \n'
BAD2 = b'\xff\xfe hong "KHONG-IN-RA"\r\n'
MARK = "wallet-ledger.reported.json"
WCFG = lambda **k: dict({"device": "T1", "apple_account": "may@example.com", "currency": "JPY", "rev": 1, "balance_rev": 1, "balance": 100000}, **k)


def _thrown(fn):
    try:
        fn()
        return None
    except Exception as e:
        return e


def _no_tmp():
    return not [n for n in os.listdir(store.DATA_DIR) if n.endswith(".tmp")]


class _Web:
    """Web nạp giả cho luồng tự báo; trả sẵn sự kiện tiền / ví khai trên web."""
    def __init__(self, **resp):
        self.resp = resp

    def sync(self, body, timeout=12):
        return dict({"ok": True, "wallet_events": [], "scripts_rev": body["scripts_rev"]}, **self.resp)


def _reporter(told, web=None, facts=lambda: ([], []), alert=None):
    """Luồng tự báo (đồng hồ tự nhảy 3 giây mỗi lần hỏi) + chỗ hứng lời báo: told = [("log", câu) | ("tin", loại, tên, câu)]."""
    now = [0.0]

    def clock():
        now[0] += 3
        return now[0]
    return presence.Reporter(web or (lambda: _Web()), facts, wallets=wallets, clock=clock, log=lambda text: told.append(("log", text)),
                             alert=alert or (lambda ev, name, lines: told.append(("tin", ev, name, " ".join(lines)))))


def _page(datas):
    """HTML mà trang «Ví & Apple» (web/wallets.js) dựng ra với từng dữ liệu của wallet_list; None = máy này không có node."""
    import nodejs
    node = shutil.which("node")
    if not node:
        return None
    with open(os.path.join(os.path.dirname(HERE), "web", "wallets.js"), encoding="utf-8") as f:
        src = f.read()
    js = ("const box = {innerHTML: \"\"}, $ = () => box, $$ = () => []; const esc = s => String(s ?? \"\").replace(/[&<>\"]/g, c => ({\"&\":\"&amp;\",\"<\":\"&lt;\",\">\":\"&gt;\",'\"':\"&quot;\"}[c]));\n"
          + src + "\nprocess.stdout.write(JSON.stringify(%s.map(d => { WAL.data = d; renderWallets(); return box.innerHTML; })));" % json.dumps(datas))
    r = nodejs.run([node, "-e", js], capture_output=True, text=True, encoding="utf-8", timeout=30)
    return json.loads(r.stdout) if r.returncode == 0 else [r.stderr[-300:]]


def bad_line_tests():
    print("== 14. Sổ ví có dòng hỏng Ở GIỮA → bỏ qua dòng hỏng, ví vẫn dùng được, chỉ báo ==")
    os.environ["IPF_NO_TELEGRAM"] = "1"
    from io_faults import fail_read, fail_replace
    from gateway import GatewayError
    import gui, notify
    real, wait = store.DATA_DIR, store.BUSY_WAIT
    store.BUSY_WAIT = 0.001
    kinds = lambda told: [t[0] for t in told]
    try:
        # (1) đọc
        weird = b'{"t": 2, "machine": "T1", "kind": "topup", "currency": "JPY", "d_balance": "KHONG-IN-RA"}\n'
        for what, mix, lines in (("ở đầu", lambda a, b: BAD1 + a + b, [1]), ("ở giữa", lambda a, b: a + BAD1 + b, [2]),
                                 ("nhiều dòng, có dòng số tiền không phải số", lambda a, b: BAD2 + a + BAD1 + weird + b, [1, 3, 4]), ("lồng quá sâu", lambda a, b: a + b"[" * 7000 + b"\n" + b, [2])):
            _new_wallet(hold=500)
            a, b = _raw(LEDGER).splitlines(True)
            _put(LEDGER, mix(a, b))
            e = _thrown(lambda: wallets.get("T1"))
            w, c, r, d = (wallets.get("T1"), wallets.claim_info("T1"), wallets.report()[0], wallets.damage()) if e is None else (None,) * 4
            ok(e is None and (w["balance"], w["held"]) == (100000, 500) and c == {"currency": "JPY", "available": 99500, "applied": [3]} and (r["balance"], r["held"]) == (100000, 500)
               and d["lines"] == lines and "KHONG-IN-RA" not in d["text"] and len(wallets.ledger("T1")) == 2, "dòng hỏng %s: get / claim_info / report tính đúng phần đọc được" % what, (e, w, c, d))
        # (2) + (3) ghi khi có dòng hỏng giữa, có / không kèm đuôi ghi dở
        for tail in (b"", b'{"t": 3, "do dang'):
            for name, fn, want in (("nạp tiền", lambda: wallets.topup("T1", "5"), 100500), ("áp tiền đơn", lambda: wallets.apply_events([BUY(7)]), 70000),
                                   ("web đặt số dư", lambda: wallets.apply_config([WCFG(balance=5000)]), 5000)):
                _new_wallet()
                mid = _raw(LEDGER) + BAD1 + BAD2
                _put(LEDGER, mid + tail)
                e = _thrown(fn)
                now = _raw(LEDGER)
                new = now[len(mid):]
                ok(e is None and now.startswith(mid) and new.count(b"\n") == 1 and isinstance(json.loads(new), dict) and wallets.get("T1")["balance"] == want
                   and [_raw(n) for n in _torn_files()] == ([tail] if tail else []),
                   "%s khi sổ có dòng hỏng giữa%s: dòng mới nguyên vẹn, dòng hỏng nguyên byte, số dư đúng" % (name, " + đuôi ghi dở" if tail else ""), (e, now, _torn_files()))
        # (4) dòng hỏng là của sự kiện đã áp
        _new_wallet()
        wallets.apply_events([BUY(7), BUY(8, -100)])
        rows = _raw(LEDGER).splitlines(True)
        _put(LEDGER, rows[0] + rows[1][:30] + b"\n" + rows[2])
        before = _raw(LEDGER)
        e = _thrown(lambda: wallets.apply_events([BUY(7), BUY(8, -100)]))
        ok(e is None and _raw(LEDGER) == before and wallets.claim_info("T1")["applied"] == [8],
           "dòng hỏng là của sự kiện đã áp, web gửi lại → không áp lần hai; lời xin đơn không khai đã trừ khoản nằm ở dòng hỏng", e)
        # (5) báo đúng một lần cho mỗi lần phát hiện
        _new_wallet()
        good = _raw(LEDGER)
        told = []
        rep = _reporter(told)
        rep.once()
        ok(told == [] and rep.state().get("ledger_warn") == "" and wallets.damage() is None and not os.path.exists(wallets._p(MARK)), "sổ lành → không báo gì, không tạo tệp dấu")
        _put(LEDGER, good + BAD1 + good)
        for _ in range(1000):
            wallets.get("T1")
        ok(told == [], "đọc ví 1.000 lần: việc đọc không tự phát lời")
        for _ in range(40):
            rep.once()
        st, text = rep.state(), told[0][1] if told else ""
        ok(kinds(told) == ["log", "tin"] and told[1][1] in notify.EVENTS and told[1][1] in notify.ICON and told[1][1] != "wallet", "luồng tự báo 40 nhịp → đúng MỘT dòng nhật ký + MỘT tin", told)
        ok(all(x in text for x in ("app/data/wallet-ledger.jsonl", "1 dòng", "dòng 2", "Chỉnh số dư", "ĐỪNG")) and text in told[1][3] and "KHONG-IN-RA" not in str(told)
           and store.DATA_DIR not in str(told), "lời báo: tên tệp, số dòng, cách sửa, chỉ chọn một cách; không nội dung dòng, không đường dẫn đầy đủ", told)
        ok(st["ledger_warn"] == text and st["wallet_error"] == "" and st["ok"] is True, "trường RIÊNG ledger_warn; wallet_error vẫn trống, vẫn báo web được", st)
        told2 = []
        _reporter(told2).once()
        ok(told2 == [], "dựng lại luồng tự báo (mở lại app) → không báo lại", told2)
        _put(LEDGER, good + good + BAD1 + good)
        _reporter(told2).once()
        ok(told2 == [], "cùng dòng hỏng, đổi số thứ tự dòng → không báo lại", told2)
        _put(LEDGER, _raw(LEDGER) + BAD1)
        r2 = _reporter(told2)
        r2.once(); r2.once()
        ok(kinds(told2) == ["log", "tin"] and "2 dòng" in told2[0][1], "thêm một dòng hỏng nữa (kể cả trùng nội dung) → báo thêm đúng một lần", told2)
        _put(LEDGER, good)
        r2.once()
        ok(r2.state()["ledger_warn"] == "" and len(told2) == 2, "sửa xong sổ → hết cảnh báo, không báo gì thêm")

        def no_gw():
            raise GatewayError(0, "not_configured", "chưa cấu hình")
        for what, kw in (("chưa cấu hình web nạp", {"web": no_gw}), ("không đọc được danh sách máy", {"facts": lambda: 1 / 0})):
            _new_wallet()
            _put(LEDGER, BAD1 + _raw(LEDGER))
            told = []
            rep = _reporter(told, **kw)
            rep.once(); rep.once()
            ok(kinds(told) == ["log", "tin"] and rep.state()["ledger_warn"], "%s → vẫn báo dòng hỏng, đúng một lần" % what, told)
        # tệp dấu không đọc / ghi được: ví vẫn chạy, một tiến trình vẫn chỉ báo một lần
        _new_wallet()
        _put(LEDGER, BAD1 + _raw(LEDGER))
        told = []
        rep = _reporter(told)
        with fail_replace(MARK), fail_read(MARK):
            for _ in range(5):
                rep.once()
            bal = wallets.get("T1")["balance"]
        ok(kinds(told) == ["log", "tin"] and bal == 100000 and rep.state()["wallet_error"] == "" and _no_tmp(), "không đọc / ghi được tệp dấu → ví vẫn chạy, một tiến trình báo một lần", (told, bal))
        rep.once()
        told2 = []
        _reporter(told2).once()
        ok(told2 == [] and os.path.exists(wallets._p(MARK)), "…ghi được lại → dấu được lưu ở nhịp sau", told2)
        for junk in (b'{"hong', b"[1]", b'{"lines": {"x": "y"}}'):
            _put(MARK, junk)
            told2 = []
            _reporter(told2).once()
            ok(kinds(told2) == ["log", "tin"] and wallets.get("T1")["balance"] == 100000, "tệp dấu hỏng %s → báo lại một lần, ví không ảnh hưởng" % junk.decode(), told2)
        os.remove(wallets._p(MARK))
        told, broke = [], [True]

        def shaky(ev, name, lines):
            if broke:
                broke.pop()
                raise store.DataBusy("settings.json đang bị giữ")
            told.append(("tin", ev))
        rep = _reporter(told, alert=shaky)
        for _ in range(4):
            rep.once()
        ok(kinds(told) == ["log", "tin"], "kênh tin ném lỗi một lần → nhịp sau gửi lại, nhật ký không lặp", told)
        # (6) web đặt lại số dư
        _new_wallet()
        _put(LEDGER, BAD1 + _raw(LEDGER))
        for _ in range(3):
            e = _thrown(lambda: wallets.apply_config([WCFG(balance=80000)]))
        ok(e is None and wallets.get("T1")["balance"] == 80000 and _raw(LEDGER).count(b"web_balance_rev") == 1 and _raw(LEDGER).startswith(BAD1),
           "web đặt lại số dư khi sổ có dòng hỏng → đúng số; gửi lại → không đổi", e)
        # (7) sổ bị giữ ≠ dòng hỏng ≠ đã lành
        told = []
        rep = _reporter(told)
        rep.once()
        warn = rep.state()["ledger_warn"]
        with fail_read(LEDGER):
            es = [_thrown(f) for f in (lambda: wallets.get("T1"), wallets.damage, wallets.report)]
            rep.once()
        ok(all(isinstance(e, wallets.WalletError) and "giữ" in str(e) for e in es) and warn and rep.state()["ledger_warn"] == warn and len(told) == 2, "sổ bị giữ → vẫn ném, không coi là dòng hỏng / đã lành",
           (es, rep.state()))
        # (8) khối > 8 KB không xuống dòng
        for what, alone in (("cả sổ", True), ("sau dòng tốt", False)):
            for blob in (b"x" * 9000, b"\x00" * 20000):
                _new_wallet()
                head = b"" if alone else _raw(LEDGER)
                _put(LEDGER, head + blob)
                e = _thrown(lambda: wallets.topup("T1", "5"))
                ok(e is None and _raw(LEDGER).startswith(head + blob + b"\n{") and wallets.get("T1")["balance"] == (500 if alone else 100500) and not _torn_files() and wallets.damage()["n"] == 1,
                   "khối %d byte không xuống dòng (%s) → ghi nối được, khối nguyên byte, tính là một dòng hỏng" % (len(blob), what), (e, _raw(LEDGER)[-60:]))
        # app: trang «Ví & Apple» + hai kênh
        cur, gui.Api._wallet_currencies = gui.Api._wallet_currencies, lambda self: ([], {})
        try:
            r = gui.Api().wallet_list()
            _new_wallet()
            r0 = gui.Api().wallet_list()
        finally:
            gui.Api._wallet_currencies = cur
        ok("không đọc được" in r.get("ledger_warn", "") and r0.get("ledger_warn") == "", "wallet_list trả cảnh báo thường trực chừng nào sổ còn dòng hỏng", (r.get("ledger_warn"), r0.get("ledger_warn")))
        page = _page([{"ok": True, "devices": devs, "wallets": {}, "ledger_warn": warn, "sync": {"configured": False}}
                      for warn in ("Sổ ví <b>x</b> có 1 dòng", "") for devs in ([], [{"name": "T1", "label": "T1"}])])
        ok(page is None or ([("wal-ledger-warn" in x, "Sổ ví &lt;b&gt;x&lt;/b&gt; có 1 dòng" in x) for x in page] == [(True, True)] * 2 + [(False, False)] * 2),
           "trang «Ví & Apple»: có cảnh báo khi sổ còn dòng hỏng — kể cả chưa có máy / chưa cấu hình web nạp; sổ lành thì không" + (" (bỏ qua: không có node)" if page is None else ""), page)
        got, keep, n0 = [], gui.RUNNER.alert, len(gui.RUNNER.logs)
        gui.RUNNER.alert = lambda *a: got.append(a)
        try:
            gui.PRESENCE._log("câu thử"); gui.PRESENCE._alert("ledger", "Sổ ví", ["câu thử"])
        finally:
            gui.RUNNER.alert = keep
        ok(len(gui.RUNNER.logs) == n0 + 1 and gui.RUNNER.logs[-1]["text"] == "câu thử" and got == [("ledger", "Sổ ví", ["câu thử"])], "luồng tự báo của app nối đúng nhật ký + kênh Telegram", got)
    finally:
        store.DATA_DIR, store.BUSY_WAIT = real, wait


def rename_tests():
    print("== 15. Đổi tên ví: trên byte gốc, chạy lại được ở mọi điểm hỏng ==")
    from io_faults import fail_read, fail_replace
    real, wait, real_replace = store.DATA_DIR, store.BUSY_WAIT, os.replace
    store.BUSY_WAIT = 0.001
    go = lambda: wallets.rename("T1", "T2")
    names = lambda: (sorted(json.loads(_raw("wallets.json"))["wallets"]), [json.loads(x)["machine"] for x in _raw(LEDGER).splitlines()])
    done = lambda n: names() == (["T2"], ["T2"] * n) and wallets.get("T2")["balance"] == 100500 and wallets.get("T1") is None and _no_tmp()

    def fresh():
        _new_wallet()
        wallets.topup("T1", "5", "ghi chú tiếng Việt ậ")

    def half_new():
        """Ví đã ở tên mới, sổ còn dòng tên cũ."""
        fresh()
        d = json.loads(_raw("wallets.json"))
        d["wallets"]["T2"] = d["wallets"].pop("T1")
        _put("wallets.json", json.dumps(d).encode())
    try:
        fresh()
        a, b = _raw(LEDGER).splitlines(True)
        other = b'{"machine":"T9",   "currency":"JPY","d_balance":1.0,"note":"\\u1ead"}\r\n'
        _put(LEDGER, b"\xef\xbb\xbf" + a[:-1] + b"\r\n" + BAD1 + other + BAD2 + b"\n" + b)
        e = _thrown(go)
        want = b"\xef\xbb\xbf" + a[:-1].replace(b'"T1"', b'"T2"') + b"\r\n" + BAD1 + other + BAD2 + b"\n" + b.replace(b'"T1"', b'"T2"')
        ok(e is None and _raw(LEDGER) == want and wallets.get("T2")["balance"] == 100500, "chỉ viết lại dòng của máy; BOM, CRLF, dòng hỏng, UTF-8 sai, dòng máy khác nguyên byte + thứ tự", (e, _raw(LEDGER)))
        for f in ("wallets.json", LEDGER):
            fresh()
            before = _raw(LEDGER), _raw("wallets.json")
            with fail_replace(f):
                e = _thrown(go)
            ok(isinstance(e, wallets.WalletError) and (_raw(LEDGER), _raw("wallets.json")) == before and _no_tmp(), "%s không thay được → ném, sổ + ví nguyên từng byte ở tên cũ" % f, (e, names()))
            ok(go() is True and done(2), "…gọi lại → xong", names())
        # lỗi kép: sổ đã thay, tệp ví không lưu được, trả sổ lại cũng không được
        fresh()
        n = [0]

        def twice(src, dst, *a, **k):
            base = os.path.basename(dst)
            n[0] += base == LEDGER
            if base == "wallets.json" or (base == LEDGER and n[0] > 1):
                raise PermissionError(13, "đang bị giữ (giả)", dst)
            return real_replace(src, dst, *a, **k)
        os.replace = twice
        try:
            e = _thrown(go)
        finally:
            os.replace = real_replace
        ok(isinstance(e, wallets.WalletError) and names() == (["T1"], ["T2", "T2"]) and _no_tmp(), "lỗi kép → ném (không báo xong)", (e, names()))
        wallets.apply_events([BUY(7, -500)])                       # tiền của đơn tới đúng lúc dở dang
        ok(go() is True and names() == (["T2"], ["T2"] * 3) and wallets.get("T2")["balance"] == 100000, "…gọi lại → làm nốt, không nhân đôi dòng, gồm cả tiền vừa tới", names())
        ok(go() is False and wallets.get("T2")["balance"] == 100000, "…gọi lần nữa → không đổi gì")
        for die_at in (LEDGER, "wallets.json"):
            for after in (False, True):
                fresh()

                def die(src, dst, *a, **k):
                    if os.path.basename(dst) != die_at:
                        return real_replace(src, dst, *a, **k)
                    if after:
                        real_replace(src, dst, *a, **k)
                    raise SystemExit()
                os.replace = die
                try:
                    go()
                except SystemExit:
                    pass
                finally:
                    os.replace = real_replace
                go()
                ok(done(2), "chết %s lúc thay %s → gọi lại là xong, tổng không đổi" % ("ngay sau" if after else "ngay trước", die_at), names())
        half_new()
        store.save_rename("T1", "T2", flashed=True)
        with fail_read(LEDGER):
            e = _thrown(go)
        ok(isinstance(e, wallets.WalletError), "ví ở tên mới mà chưa đọc được sổ → ném, không báo xong", e)
        ok(go() is True and done(2) and go() is False, "ví tên mới + sổ tên cũ, đang đổi tên dở → làm nốt sổ", names())
        # không có dấu đang đổi tên: có thể là tiền của ví CŨ ĐÃ BỎ, không phải của ví này → không gộp, cũng không báo xong
        half_new()
        before = _raw(LEDGER)
        e = _thrown(go)
        ok(isinstance(e, wallets.WalletError) and "T1" in str(e) and _raw(LEDGER) == before, "không có dấu đang đổi tên → không tự gộp tiền của ví đã bỏ, ném nói rõ", e)
        store.save_rename("T7", "T8")
        ok(isinstance(_thrown(go), wallets.WalletError) and _raw(LEDGER) == before, "…dấu của cặp máy khác cũng không tính")
        _put(store.RENAME, b'{"hong')
        ok(isinstance(_thrown(go), wallets.WalletError) and _raw(LEDGER) == before, "…dấu hỏng → WalletError, không đụng sổ")

        # giao diện vừa hỏi dấu và chờ hết lượt (BUSY_MEMO), tệp dấu lại bị giữ thoáng qua: bên GHI phải tự chờ đủ lượt, không từ chối theo lần hỏi đó
        def touchy(prep, fn):
            prep()
            store.save_rename("T1", "T2", flashed=True)
            with fail_read(store.RENAME) as f:
                first = store.rename_block("T3")
                f.left = 3                                          # nhả sau 3 lần thử
                return _thrown(fn), f.left, bool(first)

        def config():
            res = wallets.apply_config([WCFG(device="T3")])
            if res != {"applied": 1, "errors": []}:
                raise AssertionError(res)
        for what, prep, fn in (("save", _new_wallet, lambda: wallets.save("T3", "ba@example.com", "JPY")), ("rename", half_new, go), ("apply_config", _new_wallet, config)):
            got = touchy(prep, fn)
            ok(got == (None, 0, True), "%s: tệp dấu bị giữ thoáng qua ngay sau một lời hỏi của giao diện → chờ rồi làm, không từ chối sớm" % what, got)
        _new_wallet()
        store.save_rename("T1", "T2")
        with fail_read(store.RENAME) as f:
            store.rename_block("T3"); f.hits = 0
            store.rename_block("T3"); quick = f.hits
            store.rename_block("T3", patient=True)
        ok(quick == 1 and f.hits == 1 + store.BUSY_TRIES, "rename_block: lời hỏi thường theo BUSY_MEMO (một lần), `patient` chờ đủ lượt", (quick, f.hits))
        store.clear_rename()

        print("== 16. Đang đổi tên dở: tiền của đơn KHÔNG bị hoãn ==")
        ev = lambda i, m: dict(BUY(i, -100), device=m)
        for what in ("dấu còn", "dấu hỏng", "dấu bị giữ"):
            _new_wallet()
            wallets.save("T3", "ba@example.com", "JPY"); wallets.topup("T3", "10")
            store.save_rename("T1", "T2")
            if what == "dấu hỏng":
                _put(store.RENAME, b'{"hong')
            rep = _reporter([], lambda: _Web(wallet_events=[ev(11, "T1"), ev(12, "T2"), ev(13, "T3")],
                                             wallet_config=[WCFG(balance=5), WCFG(device="T3", apple_account="ba@example.com", balance=7000)]))
            with fail_read(store.RENAME, None if what == "dấu bị giữ" else 0):
                rep.once()
            led, t3 = [(e["event"], e["machine"]) for e in wallets._ledger() if e.get("event")], wallets.get("T3")["balance"]
            ok(led == [(11, "T1"), (12, "T2"), (13, "T3")] and wallets.get("T1")["balance"] == 99900 and sorted(wallets.pending_acks()) == [11, 12, 13]
               and t3 == (7000 if what == "dấu còn" else 900) and ("chưa biết máy nào" in rep.state()["wallet_error"]) == (what != "dấu còn"),
               "%s: tiền của đơn (tên cũ, tên mới, máy khác) đều vào sổ; chỉ phần KHAI ví bị hoãn" % what, (led, t3, rep.state()["wallet_error"]))
    finally:
        store.DATA_DIR, store.BUSY_WAIT = real, wait


def write_tests():
    print("== 17. Ghi tiền: đã ghi thì báo thành công, báo lỗi thì chưa ghi gì; hai tiến trình không dính dòng ==")
    from io_faults import fail_read
    import subprocess, time
    real, wait, real_append, real_fsync = store.DATA_DIR, store.BUSY_WAIT, wallets._append, os.fsync
    store.BUSY_WAIT = 0.001
    try:
        for name, fn, want in (("topup", lambda: wallets.topup("T1", "5"), 100500), ("adjust", lambda: wallets.adjust("T1", "-5", "đối chiếu"), 99500)):
            _new_wallet()
            hold, got, e = [fail_read(LEDGER), fail_read("wallets.json")], None, None

            def then_busy(entry):
                real_append(entry)
                for h in hold:
                    h.__enter__()
            wallets._append = then_busy
            try:
                got = fn()
            except Exception as x:
                e = x
            finally:
                wallets._append = real_append
                for h in hold[::-1]:
                    h.__exit__()
            store._BUSY.clear()
            ok(e is None and got == wallets.get("T1") and got["balance"] == want, "%s: đã ghi dòng sổ rồi tệp bị giữ → vẫn trả thành công, đúng số dư (không mời làm lại)" % name, (e, got))
        # lỗi ngay trong lúc ghi nối (đĩa đầy…) → sổ về như trước: người vận hành làm lại không bị cộng đôi
        _new_wallet()
        before, n = _raw(LEDGER), [0]

        def first_fails(fd):
            n[0] += 1
            if n[0] == 1:
                raise OSError(28, "hết chỗ (giả)")
            return real_fsync(fd)
        os.fsync = first_fails
        try:
            e = _thrown(lambda: wallets.topup("T1", "5"))
        finally:
            os.fsync = real_fsync
        ok(isinstance(e, OSError) and _raw(LEDGER) == before, "ghi nối báo lỗi → dòng đó không còn trong sổ", (e, _raw(LEDGER)[len(before):]))
        _new_wallet()
        before = _raw("wallets.json")
        with fail_read(LEDGER):
            e = _thrown(lambda: wallets.save("T1", "khac@example.com", "JPY"))
        ok(isinstance(e, wallets.WalletError) and _raw("wallets.json") == before, "save: không đọc được sổ → ném TRƯỚC khi lưu", e)
        # hai tiến trình: gọi thẳng _append — đường DUY NHẤT ghi nối phải tự khoá, không trông vào bên gọi
        _new_wallet()
        head = lambda: "import sys, time; sys.path.insert(0, %r); import store, wallets; store.DATA_DIR = %r\n" % (os.path.dirname(HERE), store.DATA_DIR)
        half = head() + ("with wallets._flock():\n    f = open(wallets._p('wallet-ledger.jsonl'), 'ab', 0); f.write(b'{\"machine\": \"T1\", \"currency\": \"JPY\", '); print('giu', flush=True)\n"
                       "    time.sleep(1.0); f.write(b'\"d_balance\": 100, \"d_held\": 0}\\n'); f.close()\n")
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", half], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        wallets._append({"t": 1, "machine": "T1", "currency": "JPY", "d_balance": 100, "d_held": 0})
        p.wait(30); p.stdout.close()
        ok(wallets.get("T1")["balance"] == 100200 and not _torn_files() and _raw(LEDGER).count(b"\n") == 3, "tiến trình khác đang ghi dở dưới khoá → _append chờ, hai dòng đều nguyên vẹn",
           (_raw(LEDGER), _torn_files()))
        _new_wallet()
        code = head() + "[wallets._append({'t': i, 'machine': 'T1', 'currency': 'JPY', 'd_balance': 100, 'd_held': 0, 'note': 'x' * (i * 7 % 200)}) for i in range(150)]"
        rc = [x.wait(120) for x in [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code]) for _ in "ab"]]
        ok(rc == [0, 0] and len(wallets._ledger()) == 301 and wallets.get("T1")["balance"] == 130000 and wallets.damage() is None and not _torn_files(), "hai tiến trình × 150 dòng → đủ dòng, không dòng dính", rc)
        # bên GHI không thất bại sớm vì «vừa chờ hết lượt» (BUSY_MEMO) của một bên đọc
        for name, files, fn in (("topup", ("wallets.json", LEDGER), lambda: wallets.topup("T1", "5")), ("save", ("wallets.json", LEDGER), lambda: wallets.save("T1", "may@example.com", "JPY")),
                                ("apply_events", ("wallets.json", LEDGER), lambda: wallets.apply_events([BUY(7)])), ("acked", ("wallets.json",), lambda: wallets.acked([1])),
                                ("apply_config", ("wallets.json", LEDGER), lambda: wallets.apply_config([WCFG()]))):
            for f in files:
                _new_wallet()
                store._BUSY[wallets._p(f)] = time.monotonic()
                with fail_read(f, 3) as x:
                    e = _thrown(fn)
                ok(e is None and x.hits == 3, "%s: %s vừa bị giữ → bên ghi vẫn chờ đủ lượt" % (name, f), (e, x.hits))
        store._BUSY.clear()

        def full(fd):
            raise OSError(28, "hết chỗ (giả)")
        for what, kw in (("tệp ví", {}), ("khoá mã hoá", {"password": "mk-gia"})):
            _new_wallet()
            before = _raw("wallets.json")
            os.fsync = full
            try:
                e = _thrown(lambda: wallets.save("T1", "khac@example.com", "JPY", **kw))
            finally:
                os.fsync = real_fsync
            ok(isinstance(e, OSError) and _no_tmp() and _raw("wallets.json") == before and not os.path.exists(wallets._p("secret.key")), "%s: hết chỗ khi ghi tệp tạm → ném, không sót tệp tạm" % what,
               (e, os.listdir(store.DATA_DIR)))
        for key in (b"", b"KHONG-IN-RA"):
            _new_wallet()
            _put("secret.key", key)
            before = _raw("wallets.json")
            e = _thrown(lambda: wallets.save("T1", "may@example.com", "JPY", password="mk-gia"))
            ok(isinstance(e, wallets.WalletError) and "secret.key" in str(e) and "KHONG-IN-RA" not in str(e) and _raw("secret.key") == key and _raw("wallets.json") == before,
               "secret.key %s → lưu mật khẩu báo WalletError rõ nghĩa, không đè khoá, không lưu ví" % ("hỏng" if key else "trống"), repr(e))

        print("== 18. Ca cho các đột biến từng sống sót ==")
        _new_wallet()
        wallets.apply_config([WCFG(balance=7000), WCFG(balance=9000, balance_rev=2, rev=2)])
        ok(wallets.get("T1")["balance"] == 9000, "hai cấu hình cùng một máy trong một lần gọi → cái sau tính trên dòng cái trước vừa ghi", wallets.get("T1")["balance"])
        for bad in (b'{"wallets": {"T1": {"apple_account": "a@example.com"}}}', b'{"wallets": {"T1": {"currency": ""}}}'):
            _put("wallets.json", bad)
            e = _thrown(lambda: wallets.claim_info("T1"))
            ok(isinstance(e, wallets.WalletError) and "sai dạng" in str(e), "ví thiếu loại tiền → «sai dạng», không KeyError", repr(e))
        _put("wallets.json", b'{"wallets": {"T1": {"pw": "KHONG-IN-RA" hong')
        e, chain = _thrown(lambda: wallets.get("T1")), []
        while e is not None:
            chain.append(str(e))
            e = e.__cause__
        ok(chain and "wallets.json" in chain[0] and "KHONG-IN-RA" not in "".join(chain), "tệp ví hỏng → lời lỗi nêu tên tệp, không kèm nội dung tệp", chain)
    finally:
        store.DATA_DIR, store.BUSY_WAIT, wallets._append, os.fsync = real, wait, real_append, real_fsync


def last_round_tests():
    print("== 19. Bỏ ví khi đang đổi tên dở; dòng sổ sai kiểu; ghi nối hỏng nửa chừng; khoá ví bị giữ; lời lỗi không lộ đường dẫn ==")
    import builtins, time
    from io_faults import WINDOWS, fail_read, fail_replace, hold_file
    real, wait, real_open, real_fsync = store.DATA_DIR, store.BUSY_WAIT, builtins.open, os.fsync
    store.BUSY_WAIT = 0.001
    leaks = lambda s: [x for x in (store.DATA_DIR, os.path.expanduser("~"), tempfile.gettempdir()) for v in (x, x.replace("\\", "\\\\")) if v.lower() in str(s).lower()]
    try:
        # hai tên cùng có ví + dấu khớp cặp: bỏ ví còn tiền rồi gọi lại là sổ hai ví GỘP → phải đưa về 0 trước
        def both():
            _new_wallet()
            wallets.save("T2", "hai@example.com", "JPY"); wallets.topup("T2", "50")
            store.save_rename("T1", "T2", flashed=True)
        both()
        e = _thrown(lambda: wallets.rename("T1", "T2"))
        ok(isinstance(e, wallets.WalletError) and "về 0" in str(e) and "TRƯỚC khi bỏ" in str(e), "hai tên đều có ví → lời báo dặn đưa số dư về 0 TRƯỚC khi bỏ", e)
        for name in ("T1", "T2"):
            before = _raw("wallets.json"), _raw(LEDGER)
            e = _thrown(lambda: wallets.remove(name))
            ok(isinstance(e, wallets.WalletError) and "về 0" in str(e) and (_raw("wallets.json"), _raw(LEDGER)) == before, "đang đổi tên dở, ví «%s» còn tiền → không cho bỏ, tệp nguyên byte" % name, e)
        wallets.adjust("T2", "-50", "đưa về 0")
        ok(wallets.remove("T2") is True and wallets.rename("T1", "T2") is True and wallets.get("T2")["balance"] == 100000, "…đưa về 0 rồi bỏ → đổi tên làm nốt, số dư đúng của máy (không cộng 50)", wallets.get("T2"))
        both()
        _put(store.RENAME, b'{"hong')
        ok(isinstance(_thrown(lambda: wallets.remove("T2")), wallets.WalletError) and wallets.get("T2"), "dấu hỏng (không biết máy nào đang dở) → chưa cho bỏ ví còn tiền")
        store.clear_rename()
        ok(wallets.remove("T2") is True, "không có dấu → bỏ ví còn tiền được như trước")
        # dấu chỉ khớp MỘT nửa cặp tên không phải là dấu của lần đổi tên này
        for pair in (("T1", "T9"), ("T9", "T2")):
            _new_wallet()
            d = json.loads(_raw("wallets.json"))
            d["wallets"]["T2"] = d["wallets"].pop("T1")
            _put("wallets.json", json.dumps(d).encode())
            store.save_rename(*pair, flashed=True)
            before = _raw(LEDGER)
            e = _thrown(lambda: wallets.rename("T1", "T2"))
            ok(isinstance(e, wallets.WalletError) and _raw(LEDGER) == before, "dấu %s→%s không cho phép gộp sổ T1→T2 (đối chiếu cả cặp)" % pair, e)

        # kind / currency không phải chữ
        for key in ("kind", "currency"):
            for v in ([1], {"a": 1}, 5):
                _new_wallet()
                _put(LEDGER, _raw(LEDGER) + (json.dumps(dict({"t": 1, "machine": "T1", "kind": "topup", "currency": "JPY", "d_balance": 100, "d_held": 0}, **{key: v})) + "\n").encode())
                got = [_thrown(lambda: wallets.ledger("T1")), _thrown(lambda: wallets.traces("T1")), _thrown(lambda: wallets.get("T1"))]
                bad = wallets.damage()
                ok(got == [None] * 3 and bad and bad["lines"] == [2] and wallets.get("T1")["balance"] == 100000, "dòng sổ có %s = %s → là dòng hỏng, không làm trang ví / đổi tên sập" % (key, json.dumps(v)), (got, bad))

        # ghi nối: ghi thiếu / cắt lại không được
        class Shaky:
            """Tệp sổ mở để ghi nối: `short` = chỉ ghi được một phần dòng; `stuck` = không cắt lại được."""
            def __init__(self, f, short, stuck):
                self.f, self.short, self.stuck = f, short, stuck

            def write(self, data):
                return self.f.write(data[:9] if self.short else data)

            def truncate(self, *a):
                if self.stuck:
                    raise OSError(5, "ổ đĩa lỗi (giả)", "C:\\Users\\ten-that\\x")
                return self.f.truncate(*a)

            def __getattr__(self, n):
                return getattr(self.f, n)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.f.close()

        def append(short, stuck):
            builtins.open = lambda file, mode="r", *a, **k: Shaky(real_open(file, mode, *a, **k), short, stuck) if mode == "ab" and str(file).endswith(LEDGER) else real_open(file, mode, *a, **k)
            n = []

            def fsync(fd):
                n.append(1)
                if not short and len(n) == 1:
                    raise OSError(28, "hết chỗ (giả)")
                return real_fsync(fd)
            os.fsync = fsync
            try:
                return _thrown(lambda: wallets.topup("T1", "5"))
            finally:
                builtins.open, os.fsync = real_open, real_fsync
        _new_wallet()
        before = _raw(LEDGER)
        e = append(True, False)
        ok(isinstance(e, OSError) and _raw(LEDGER) == before and wallets.get("T1")["balance"] == 100000, "hệ điều hành chỉ ghi được một phần dòng → báo lỗi, sổ về như trước (không báo «đã nạp»)", (e, _raw(LEDGER)[len(before):]))
        for short in (True, False):
            _new_wallet()
            e = append(short, True)
            ok(isinstance(e, wallets.WalletError) and "KHÔNG chắc" in str(e) and "xem sổ" in str(e), "ghi hỏng mà cũng không cắt lại được → nói rõ KHÔNG chắc dòng đã vào sổ, đừng làm lại ngay", e)

        # wallets.lock: thoáng qua thì thử lại, giữ mãi thì báo có giới hạn, không lộ đường dẫn
        def lock_busy(times):
            left = [times]

            def fake(file, mode="r", *a, **k):
                if str(file).endswith("wallets.lock") and left[0]:
                    left[0] -= 1
                    raise PermissionError(13, "Permission denied", str(file))
                return real_open(file, mode, *a, **k)
            return fake
        _new_wallet()
        builtins.open = lock_busy(3)
        try:
            e = _thrown(lambda: wallets.topup("T1", "5"))
        finally:
            builtins.open = real_open
        ok(e is None and wallets.get("T1")["balance"] == 100500, "tệp khoá ví bị giữ thoáng qua → thử lại, ghi được", e)
        builtins.open = lock_busy(10 ** 6)
        try:
            t0 = time.time()
            e = _thrown(lambda: wallets.topup("T1", "5"))
            sec = time.time() - t0
        finally:
            builtins.open = real_open
        ok(isinstance(e, wallets.WalletError) and "wallets.lock" in str(e) and not leaks(e) and sec < 5, "…giữ mãi → WalletError nêu tên tệp, không treo, không đường dẫn", (repr(e), sec))
        if WINDOWS:
            with hold_file(wallets._p("wallets.lock")):
                e = _thrown(lambda: wallets.topup("T1", "5"))
            ok(isinstance(e, wallets.WalletError) and not leaks(e) and _thrown(lambda: wallets.topup("T1", "5")) is None, "…tiến trình khác giữ THẬT → báo; nhả ra thì ghi được", repr(e))

        # mọi lời lỗi của trang ví / luồng tự báo khi tệp có vấn đề
        import gui
        keep = gui.PRESENCE.kick
        gui.PRESENCE.kick = lambda: None
        api, seen = gui.Api(), []
        try:
            for what in ("wallets.json.tmp", LEDGER + ".tmp", "wallets.lock", LEDGER, LEDGER + ".torn"):
                _new_wallet()
                if what.endswith(".torn"):
                    _put(LEDGER, _raw(LEDGER) + b'{"do')

                    def deny(file, mode="r", *a, **k):
                        if ".torn-" in str(file):
                            raise PermissionError(13, "Permission denied", str(file))
                        return real_open(file, mode, *a, **k)
                    builtins.open = deny
                else:
                    if os.path.exists(wallets._p(what)):
                        os.remove(wallets._p(what))
                    os.mkdir(wallets._p(what))
                try:
                    seen += [api.wallet_topup("T1", "5"), api.wallet_save("T1", {"apple_account": "may@example.com", "currency": "JPY", "note": "x"}), api.wallet_remove("T1")]
                    rep = _reporter([], lambda: _Web(wallet_events=[BUY(9)]))
                    rep.once()
                    seen.append(rep.state()["wallet_error"])
                    seen.append(_thrown(lambda: wallets.rename("T1", "T9")))
                finally:
                    builtins.open = real_open
        finally:
            gui.PRESENCE.kick = keep
        ok(len([x for x in seen if isinstance(x, dict) and x["ok"] is False]) >= 5 and not leaks(seen), "lời lỗi trang ví + `wallet_error` của luồng tự báo + đổi tên: không câu nào có đường dẫn đầy đủ", [str(x)[:200] for x in seen if leaks(x)])

        # sổ lành rồi hỏng lại đúng nội dung cũ
        _new_wallet()
        good, told = _raw(LEDGER), []
        rep = _reporter(told)
        for data, want in ((good + BAD1, 2), (good, 2), (good + BAD1, 4), (good + BAD1, 4)):
            _put(LEDGER, data)
            rep.once(); rep.once()
            ok(len(told) == want, "sổ %s → tổng %d lời báo (nhật ký + tin)" % ("hỏng" if data != good else "đã lành", want), told)
        _put(LEDGER, good); _reporter([]).once()
        _put(LEDGER, good + BAD1)
        _reporter(told).once()
        ok(len(told) == 6, "…kể cả khi mở lại app giữa hai lần", told)
    finally:
        builtins.open, os.fsync = real_open, real_fsync
        store.DATA_DIR, store.BUSY_WAIT = real, wait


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

        for fn in (torn_tests, fault_tests, bad_line_tests, rename_tests, write_tests, last_round_tests):
            try:
                fn()
            except Exception:
                ok(False, "%s dừng giữa chừng" % fn.__name__, traceback.format_exc(limit=4))
    finally:
        store.DATA_DIR = real
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
