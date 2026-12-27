#!/usr/bin/env python3
"""
Kiểm MÃ BẢN TOOL (store.install_id) + header X-Farm-Install mà mọi lời gọi web nạp mang theo + lời báo «máy đang thuộc bản tool khác».

Vì sao: nhiều máy tính dùng chung một khoá web nạp. Web nạp phân biệt chúng bằng mã bản tool — máy / đơn / tiền của đơn / ví khai trên web
chỉ tới đúng bản giữ máy. Nên: một bản tool = MỘT mã (kể cả nhiều tiến trình mở cùng lúc), chép thư mục dữ liệu sang máy tính khác → mã mới
(khi đọc được mã máy), mã luôn đi kèm mọi lời gọi.

    python app/tests/test_install.py
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)            # (Python dạng nhúng không tự thêm thư mục của tệp đang chạy)
import store, gateway, presence     # noqa: E402

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → " + json.dumps(ctx, ensure_ascii=False, default=str)[:400]))


def main():
    tmp = tempfile.mkdtemp(prefix="ipf-install-")
    real = store.DATA_DIR
    store.DATA_DIR = tmp                                   # KHÔNG đụng dữ liệu thật
    path = os.path.join(tmp, "install.json")
    try:
        print("== 1. Mã bản tool ==")
        fresh = lambda: store._INSTALL_IDS.clear()        # mô phỏng một TIẾN TRÌNH mới (mã được giữ suốt đời tiến trình)
        a = store.install_id()
        d = json.load(open(path, encoding="utf-8"))
        ok(len(a) == 32 and all(c in "0123456789abcdef" for c in a) and d["id"] == a and d.get("machine", "")[:2] in ("m:", "h:") and len(d["machine"]) == 26 and "host" not in d,
           "lần đầu: tạo mã 32 hex trong app/data/install.json kèm DẤU MÁY TÍNH đã băm (không lưu tên / mã máy gốc)")
        fresh()
        ok(store.install_id() == a and store.install_id() == a, "tiến trình mới đọc lại → cùng mã")
        real_fp = store.machine_fingerprint
        store.machine_fingerprint = lambda: "m:" + "f" * 24
        try:
            ok(store.install_id() == a, "trong CÙNG tiến trình mã không đổi giữa chừng (dù dấu máy tính đọc ra khác)")
            fresh()
            b = store.install_id()
            ok(b != a and json.load(open(path, encoding="utf-8"))["id"] == b,
               "thư mục dữ liệu chép sang máy tính KHÁC (dấu máy tính khác) → tiến trình mới tạo mã MỚI (hai máy tính không cùng mã)")
        finally:
            store.machine_fingerprint = real_fp
        fresh()
        c0 = store.install_id()
        ok(c0 not in (a, b), "quay về máy tính cũ với thư mục đã đổi mã → lại mã mới (không lấy lại mã của máy tính khác)")
        store.machine_fingerprint = lambda: "h:" + "1" * 24             # đọc mã máy LỖI tạm thời → chỉ có tên máy
        try:
            fresh()
            ok(store.install_id() == c0 and json.load(open(path, encoding="utf-8"))["id"] == c0,
               "tạm thời không đọc được mã máy (chỉ có tên máy) → GIỮ mã, không đổi (đổi mã = mọi iPhone bị coi là của bản tool khác)")
        finally:
            store.machine_fingerprint = real_fp
        fresh()
        ok(store.install_id() == c0, "đọc lại được mã máy → vẫn mã cũ")
        store.machine_fingerprint = lambda: "m:" + "9" * 24
        try:
            d2 = json.load(open(path, encoding="utf-8"))
            d2["machine"] = store._host_fingerprint()                    # mã tạo lúc chỉ đọc được tên máy (đúng tên máy này)
            json.dump(d2, open(path, "w", encoding="utf-8"))
            fresh()
            ok(store.install_id() == c0 and json.load(open(path, encoding="utf-8"))["machine"] == "m:" + "9" * 24
               and json.load(open(path, encoding="utf-8")).get("created") == d2.get("created"),
               "mã tạo lúc chỉ có tên máy, nay đọc được mã máy, tên máy như cũ → giữ mã và ghi dấu mã máy vào tệp")
            store.machine_fingerprint = lambda: "m:" + "8" * 24
            fresh()
            ok(store.install_id() != c0, "…từ đó thư mục bị chép sang máy tính khác (mã máy khác) → nhận ra, mã mới")
            d3 = json.load(open(path, encoding="utf-8"))
            cur = d3["id"]
            d3["machine"] = "h:" + "2" * 24                              # tạo bằng tên máy KHÁC (không chắc cùng máy)
            json.dump(d3, open(path, "w", encoding="utf-8"))
            fresh()
            ok(store.install_id() == cur and json.load(open(path, encoding="utf-8"))["machine"] == "h:" + "2" * 24,
               "mã tạo bằng tên máy khác, nay đọc được mã máy → giữ mã, không ghi đè dấu (không đủ căn cứ)")
        finally:
            store.machine_fingerprint = real_fp
        # tệp bị giữ / hỏng: KHÔNG BAO GIỜ tạo mã mới đè lên (web nạp coi mọi máy là của bản tool khác)
        from io_faults import fail_read, fail_replace
        keep = open(path, "rb").read()
        mine = json.loads(keep)["id"]
        real_wait, store.BUSY_WAIT = getattr(store, "BUSY_WAIT", None), 0.001

        def ask():
            fresh()
            try:
                return store.install_id()
            except Exception as e:      # noqa: BLE001
                return e

        def web():
            fresh()
            try:
                return gateway.Gateway("https://shop.example.com", "farm_test").install
            except Exception as e:      # noqa: BLE001
                return e
        with fail_read(path):
            held, gw_held = ask(), web()
        ok(isinstance(held, store.DataBusy) and open(path, "rb").read() == keep, "tệp mã đang bị chương trình khác giữ → báo lỗi, KHÔNG tạo mã mới, tệp nguyên từng byte", repr(held))
        ok(isinstance(gw_held, gateway.GatewayError) and gw_held.error == "install_id", "…khi đó không dựng được lời gọi web nạp nào (không gửi mã sai) — GatewayError", repr(gw_held))
        with fail_read(path, 5):
            ok(ask() == mine, "…bị giữ thoáng qua → thử lại, đúng mã cũ")
        ok(ask() == mine, "…nhả ra rồi → đọc lại được đúng mã cũ (lần hỏng không bị nhớ)")
        open(path, "wb").write(b"\xef\xbb\xbf" + keep)
        ok(ask() == mine, "tệp có BOM (sửa tay bằng Notepad) → vẫn mã cũ")
        for what, data in (("ghi dở", b'{"id": "ab'), ("rỗng", b""), ("thiếu mã", b'{"machine": "m:1"}'), ("không phải dict", b"[1]")):
            open(path, "wb").write(data)
            bad, gw_bad = ask(), web()
            ok(isinstance(bad, store.DataCorrupt) and isinstance(gw_bad, gateway.GatewayError) and open(path, "rb").read() == data and "install.json" in str(bad),
               "tệp mã %s → báo lỗi nêu tên tệp, không tạo mã mới, không gọi web, tệp nguyên" % what, (repr(bad), repr(gw_bad)))
        os.remove(path)
        with fail_replace(path):
            no = ask()
        ok(isinstance(no, store.DataError) and not os.path.exists(path) and not [f for f in os.listdir(tmp) if f.endswith((".tmp", ".lock"))],
           "chưa có tệp mà không ghi được → báo lỗi, không dùng một mã không nằm trên đĩa, không sót .tmp / .lock", (repr(no), os.listdir(tmp)))
        open(path, "wb").write(keep)
        store.BUSY_WAIT = real_wait or 0.05
        fresh()
        ok(not os.path.exists(path + ".lock"), "không để lại tệp khoá")
        open(path + ".lock", "w").close()
        os.utime(path + ".lock", (1, 1))                  # khoá bỏ lại của tiến trình đã chết (cũ)
        os.remove(path)
        fresh()
        ok(len(store.install_id()) == 32 and not os.path.exists(path + ".lock") and not [f for f in os.listdir(tmp) if f.endswith((".dead", ".tmp"))],
           "khoá cũ bỏ lại → được dọn (không để lại .dead / .tmp), vẫn tạo được mã")
        os.remove(path)
        got, errs = [], []

        def worker():
            try:
                got.append(store.install_id())
            except Exception as e:      # noqa: BLE001
                errs.append(repr(e))
        fresh()
        ts = [threading.Thread(target=worker) for _ in range(12)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        fresh()
        ok(not errs and len(got) == 12 and len(set(got)) == 1 and got[0] == store.install_id(),
           "12 luồng tạo mã cùng lúc → đúng MỘT mã", {"errs": errs, "ids": sorted(set(got))})

        print("== 2. Header X-Farm-Install trên mọi lời gọi ==")
        seen = []

        class Resp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b'{"ok": true}'

        class Opener:
            def open(self, req, timeout=None):
                seen.append({k.lower(): v for k, v in req.header_items()})
                return Resp()
        real_opener = gateway._OPENER
        gateway._OPENER = Opener()
        try:
            gw = gateway.Gateway("https://shop.example.com/api/tool/farm/", "farm_test")
            gw.ping()
            gw.sync({"devices": []})
            gw.claim("M1", "pool-x", None)
            gateway.Gateway("https://shop.example.com", "farm_test", install="f" * 32).ping()
        finally:
            gateway._OPENER = real_opener
        mine = store.install_id()
        ok(len(seen) == 4 and all(h.get("x-farm-install") for h in seen), "ping / sync / claim đều mang header X-Farm-Install", seen)
        ok([h["x-farm-install"] for h in seen[:3]] == [mine] * 3 and seen[3]["x-farm-install"] == "f" * 32,
           "mặc định = mã của bản tool này; truyền mã riêng (bài thử) thì dùng mã đó")
        ok(all(h.get("authorization", "").startswith("Bearer ") for h in seen), "khoá vẫn gửi ở Authorization như cũ")
        e = gateway.GatewayError(409, "device_owned_elsewhere", "Máy «M1» đang thuộc một bản tool khác dùng cùng khoá…")
        ok("bản tool khác" in e.vi() and not e.retryable, "409 device_owned_elsewhere → câu báo của web nạp, không gửi lại")

        real_iid = store.install_id
        store.install_id = lambda: (_ for _ in ()).throw(OSError("đĩa đầy"))
        try:
            try:
                gateway.Gateway("https://shop.example.com", "farm_test")
                ok(False, "không tạo được mã bản tool → GatewayError")
            except gateway.GatewayError as e:
                ok(e.status == 0 and "mã bản tool" in e.vi(), "không đọc / tạo được mã bản tool → GatewayError (mọi nơi gọi đã xử lý), không phải OSError", e.vi())
        finally:
            store.install_id = real_iid

        print("== 3. Đồng bộ: máy đang thuộc bản tool khác ==")

        class FakeGw:
            def __init__(self, resp): self.resp = resp
            def sync(self, body, timeout=12): return dict(self.resp, scripts_rev=body.get("scripts_rev"), need_scripts=False)
        rp = presence.Reporter(lambda: FakeGw({"ok": True, "conflicts": [{"device": "iPhoneFarm-06", "message": "…"}, {"x": 1}, "rác"]}), lambda: ([], []))
        rp.once()
        ok(rp.state().get("conflicts") == ["iPhoneFarm-06"], "phản hồi có conflicts → trạng thái đồng bộ liệt kê máy bị trùng (bỏ phần tử lạ)", rp.state())
        rp2 = presence.Reporter(lambda: FakeGw({"ok": True}), lambda: ([], []))
        rp2.once()
        ok(rp2.state().get("conflicts") == [], "không có conflicts → danh sách rỗng")
        js = open(os.path.join(os.path.dirname(HERE), "web", "orders.js"), encoding="utf-8").read()
        ok("st.conflicts" in js and "Chuyển máy" in js, "giao diện hiện dòng cảnh báo máy trùng (orders.js)")

        print("== 4. Bộ chạy đơn: đơn của bản tool khác ==")
        import runner as runner_mod, jobflow
        from gateway import GatewayError
        alerts, logs = [], []
        rn = runner_mod.Runner(lambda name: None)
        rn.alert = lambda event, name, lines, photo=None: alerts.append((event, name, lines))

        class GwOther:
            def result(self, *a, **k):
                raise GatewayError(403, "job_other_install", "Đơn này do một bản tool khác dùng cùng khoá nhận…", {"ok": False, "error": "job_other_install"})
        out = jobflow.Outcome("done", "mua xong 1 gói")
        res = rn._deliver(GwOther(), "M1", "77", "NG-1", out, lambda text, kind="info": logs.append((kind, text)))
        ok(res is True and any(k == "bad" and "bản tool khác" in s and "done" in s for k, s in logs) and alerts and alerts[0][0] == "review",
           "kết quả không gửi được vì đơn thuộc bản tool khác → KHÔNG im lặng bỏ: ghi lỗi kèm kết quả + báo admin, thôi gửi lại", {"logs": logs, "alerts": alerts})
        ok(GatewayError(403, "job_other_install", "x").retryable is False, "403 không gửi lại")
        st_lines, logs2, alerts2 = [], [], []
        rn.alert = lambda event, name, lines, photo=None: alerts2.append((event, name))       # loại «máy dừng chờ admin»
        w = {}
        e409 = GatewayError(409, "device_owned_elsewhere", "Máy «M1» đang thuộc một bản tool khác dùng cùng khoá…", {"error": "device_owned_elsewhere"})
        for _ in range(3):
            rn._claim_error("M1", e409, w, lambda s, k="info": logs2.append((k, s)), st_lines.append)
        ok(len(alerts2) == 1 and alerts2[0][0] == "paused" and len(logs2) == 1 and "bản tool khác" in st_lines[-1] and w.get("owned_elsewhere") is True,
           "xin đơn bị từ chối vì máy thuộc bản tool khác → hiện lý do mỗi lần, báo admin MỘT lần", {"alerts": alerts2, "logs": logs2})
        st_lines.clear()
        rn._no_job("M1", {"ok": True, "job": None, "wallet_sync": True, "balance_required": True}, w, lambda *a: None, st_lines.append)
        ok("chờ nhập lại số dư" in st_lines[-1], "web nạp giữ máy «chờ nhập lại số dư» → tool hiện đúng lý do", st_lines)
        rn._no_job("M1", {"ok": True, "job": None, "wallet_sync": True}, w, lambda *a: None, st_lines.append)
        ok("chưa đồng bộ xong" in st_lines[-1], "ví khai trên web chưa đồng bộ → hiện lý do riêng", st_lines)
        rn._no_job("M1", {"ok": True, "job": None}, w, lambda *a: None, st_lines.append)
        ok(st_lines[-1] == "Chờ đơn", "không có đơn → «Chờ đơn»")
        flow = jobflow.JobFlow.__new__(jobflow.JobFlow)
        flow.jid = "77"
        flow._status = lambda m: None

        class GwOther2:
            def progress(self, *a, **k):
                raise GatewayError(403, "job_other_install", "khác", {"error": "job_other_install"})
        flow.gw = GwOther2()
        try:
            flow._progress("purchasing")
            ok(False, "tiến độ bị từ chối vì đơn thuộc bản khác → dừng đơn")
        except jobflow.JobGone:
            ok(True, "đang làm đơn mà web nạp báo đơn thuộc bản tool khác → dừng đơn (JobGone), không mua tiếp")

        print("\n== Bộ cài «đặt lại cấu hình»: còn việc đối soát thì từ chối, không xoá gì ==")
        import install_defaults
        from pathlib import Path
        for name, body in (("api_unsure.json", b'{"files": []}'), ("api_state.json.corrupt-20260101-000000-000", b'{"x'), (None, b"")):
            root = Path(tmp) / ("cai-%s" % (name or "sach")) / "app"
            (root / "data").mkdir(parents=True)
            (root / "gui.py").write_text("")
            (root.parent / "VERSION").write_text("v0")
            (root / "data" / "api_state.json").write_text('{"may": {"phase": "finished", "delivered": true}}')
            if name:
                (root / "data" / name).write_bytes(body)
            before = {p.name: p.read_bytes() for p in (root / "data").iterdir()}
            real_check, install_defaults.validate = install_defaults.validate, lambda r: None
            said = []
            try:
                for check in (True, False):
                    try:
                        install_defaults.reset(root, check)
                        said.append("")
                    except RuntimeError as e:
                        said.append(str(e))
            finally:
                install_defaults.validate = real_check
            if name:
                ok(all(name in s and "đối soát" in s for s in said) and {p.name: p.read_bytes() for p in (root / "data").iterdir()} == before,
                   "còn %s → --check lẫn --apply đều từ chối, nêu tên tệp, dữ liệu còn nguyên" % name, said)
            else:
                ok(said == ["", ""] and not (root / "data").exists(), "không còn gì phải đối soát → đặt lại được như cũ", said)
    finally:
        store.DATA_DIR = real
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
