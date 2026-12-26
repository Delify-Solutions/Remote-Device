#!/usr/bin/env python3
"""
Kiểm các CHỐT quanh tệp dữ liệu bị giữ / hỏng, bổ sung cho test_dataio.py:

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_dataguard.py

  1. tầng lưu trữ: lỗi ghi tệp tạm, tên trùng khi cất tệp hỏng, gieo tệp mặc định, bên GHI không bị lượt hỏi của giao diện làm hỏng oan;
  2. cổng chặn của board / nhóm: MỘT lần đọc sổ đơn cho một câu trả lời;
  3. lệnh DỪNG (`farm stop`, nút trong app) không phụ thuộc tệp nào;
  4. cầu nối AI / lệnh `farm`: tệp cài đặt / tệp khoá bị giữ lúc mở app → tự thử lại rồi áp ĐÚNG cài đặt đã lưu, không đổi khoá, không tự bật.
Chỉ dùng thư mục tạm; không mở cửa sổ, không cổng mạng, không đụng thiết bị.
"""
from __future__ import annotations
import builtins, contextlib, json, os, random, shutil, sys, tempfile, threading, time, types, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["IPF_NO_TELEGRAM"] = "1"
import store
store.DATA_DIR = TMP0 = tempfile.mkdtemp(prefix="guard-")           # TRƯỚC khi nạp gui / control (chúng chốt đường dẫn lúc nạp)
store.DEFAULTS_DIR = os.path.join(TMP0, "khong-co")
if "webview" not in sys.modules:
    sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
import catalog, cli, gateway, jobflow, mcpserver, wallets
import control, gui
import iphonesetup
from io_faults import WINDOWS, fail_read, fail_replace, hold_file

PASS = FAIL = 0
D, G, S, J, C, R = "devices.json", "groups.json", "settings.json", "api_state.json", "control.json", "rename_pending.json"
M1, M2 = "iPhoneFarm-01", "iPhoneFarm-02"
ONCE = {"id": "s2", "name": "Lặp", "mode": "once", "steps": [{"type": "home"}]}
OLD_TOKEN = "khoa-cu-gia-lap-0123456789"


def never(*a, **k):
    raise AssertionError("bài thử đụng tới thiết bị thật")


gui.esp.probe, gui.esp.flash, gui.esp.erase, gui.esp.chip_info, gui.esp.list_boards = never, never, never, never, lambda: []
gui.ios.list_connected, gui.prober.identify, gui.fleet.discover = (lambda: []), never, never
gui.HISTORY = gui.RUNNER.history = gui.history.History(None)
gui.RUNNER.alert = None
A = gui.Api()


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def p(name):
    return os.path.join(store.DATA_DIR, name)


def raw(name):
    for k in range(100):
        try:
            fd = os.open(p(name), os.O_RDONLY | getattr(os, "O_BINARY", 0))      # (không qua `open`: bộ tiêm lỗi chỉ chặn tool)
            break
        except FileNotFoundError:
            return None
        except PermissionError:                     # đúng lúc app (luồng khác) đang thay tệp — Windows từ chối trong chớp mắt đó
            if k == 99:
                raise
            time.sleep(0.02)
    with os.fdopen(fd, "rb") as f:
        return f.read()


def put(name, data):
    with open(p(name), "wb") as f:
        f.write(data if isinstance(data, bytes) else json.dumps(data).encode())


def call(fn):
    try:
        return fn()
    except AssertionError:
        raise
    except Exception as e:
        return e


def leaky(text):
    return store.DATA_DIR.lower() in str(text).lower() or os.path.expanduser("~").lower() in str(text).lower() or tempfile.gettempdir().lower() in str(text).lower()


class Alive:
    def is_alive(self):
        return True


def worker(gid="a", sid="s2", gname="Nhóm a", sname="Lặp", alive=True, **kw):
    return dict({"stop": threading.Event(), "abort": threading.Event(), "pause": threading.Event(), "group_id": gid, "group_name": gname, "script_id": sid,
                 "thread": Alive() if alive else types.SimpleNamespace(is_alive=lambda: False), "script_name": sname, "mode": "loop", "status": "", "iter": 0, "counts": {}}, **kw)


def seed():
    store.DATA_DIR = tempfile.mkdtemp(prefix="d-", dir=TMP0)
    store.BUSY_WAIT = 0.001
    store._BUSY.clear()
    control.ENDPOINT_FILE = p(C)
    r = gui.RUNNER
    r.workers.clear(); r.parked.clear(); r._held_last = {}
    r.journal = jobflow.Journal(store.DATA_DIR)
    gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.sessions, gui.MGR.last_port = {}, {}, {}, {}
    gui.CLAIMS.held.clear()
    for i in "ab":
        store.save_group({"id": i, "name": "Nhóm " + i, "devices": [M1, M2], "scripts": [json.loads(json.dumps(ONCE))]})
    store.upsert_device(M1, "udid-1", "Máy một")
    store.upsert_device(M2, "udid-2", "Máy hai")
    store.save_settings({"gateway_url": "http://127.0.0.1:9", "gateway_key": "khoa-gia"})


# ====================== 1. tầng lưu trữ ======================
def store_tests():
    print("\n== 1. Tầng lưu trữ ==")
    # bên GHI không bị lượt hỏi của giao diện (vừa chờ hết lượt) làm hỏng oan
    rows = [(D, lambda: store.upsert_device(M1, "udid-9")), (D, lambda: store.set_device_flag(M1, "pointer_ring", "green")), (D, lambda: store.rename_device(M1, "iPhoneFarm-09")),
            (D, lambda: store.delete_device(M1)), (G, lambda: store.save_group({"id": "a", "name": "x"})), (G, lambda: store.delete_group("a")),
            (G, lambda: store.add_device_to_group("m", "a")), (G, lambda: store.remove_device_from_group(M1, "a")), (G, lambda: store.rename_in_groups(M1, "m")),
            (G, lambda: store.adopt_gateway_steps("a", "s2", {})), (S, lambda: store.save_settings({"x": 1})), (S, lambda: store.update_settings(lambda s: None)),
            ("catalog.json", lambda: catalog.save(M1, {"ok": True})), ("catalog.json", lambda: catalog.mark_sent([])), (C, lambda: control.token())]
    bad = []
    for k, (file, fn) in enumerate(rows):
        seed()
        catalog.save(M2, {"ok": True}); control.save_endpoint(0, OLD_TOKEN)
        store._BUSY[p(file)] = time.monotonic()                     # một luồng khác vừa chờ hết lượt ở tệp này
        with fail_read(p(file), 5) as f:
            got = call(fn)
        if isinstance(got, Exception) or f.hits != 5:
            bad.append((k, file, repr(got), f.hits))
    ok(not bad, "đường đọc–sửa–ghi luôn chờ đủ lượt, dù giao diện vừa chờ hết lượt ở chính tệp đó (%d hàm)" % len(rows), bad)

    seed()
    before = raw(D)
    got = [call(lambda n=n: store.upsert_device(n, "u")) for n in ("", None, "   ")] + [call(lambda: store.save_devices([{"name": "", "udid": "x"}]))]
    ok(all(isinstance(x, store.DataError) for x in got) and raw(D) == before and len(store.get_devices()) == 2, "tên máy rỗng bị từ chối lúc GHI (ghi xuống là lần đọc sau từ chối cả tệp)", got)
    r = A.set_udid("", "u")
    ok(r["ok"] is False and "tên" in r["error"], "…giao diện nhận lời từ chối, không ném", r)

    # không tạo được tệp tạm / lỗi giữa chừng
    seed()
    before, real = raw(S), builtins.open
    path = p(S)

    def deny(file, mode="r", *a, **k):
        if str(file).startswith(path + ".") and "w" in mode:
            raise PermissionError(13, "Permission denied", str(file))
        return real(file, mode, *a, **k)
    builtins.open = deny
    try:
        got = call(lambda: store.save_settings({"x": 1}))
    finally:
        builtins.open = real
    ok(isinstance(got, store.DataBusy) and S in str(got) and not leaky(got) and raw(S) == before, "không tạo được tệp tạm → DataBusy chỉ nêu tên tệp, không đường dẫn; tệp cũ nguyên", repr(got))
    real_makedirs = os.makedirs
    os.makedirs = lambda q, *a, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied", str(q)))
    try:
        got = [call(lambda: store.write_json(path, {})), call(store.get_devices)]
    finally:
        os.makedirs = real_makedirs
    ok(all(isinstance(x, store.DataBusy) and not leaky(x) for x in got), "không mở / tạo được thư mục dữ liệu → DataBusy, không đường dẫn", got)
    real_fsync, synced = os.fsync, []

    def full(fd):
        raise OSError(28, "No space left on device")
    os.fsync = full
    try:
        got = call(lambda: store.write_json(path, {"x": 1}))
    finally:
        os.fsync = real_fsync
    ok(isinstance(got, store.DataBusy) and raw(S) == before and not [n for n in os.listdir(store.DATA_DIR) if n.endswith(".tmp")], "lỗi giữa lúc ghi (đầy đĩa) → DataBusy, tệp cũ nguyên, không sót .tmp",
       (repr(got), os.listdir(store.DATA_DIR)))
    got = call(lambda: store.write_json(path, {"x": object()}))
    ok(isinstance(got, TypeError) and raw(S) == before and not [n for n in os.listdir(store.DATA_DIR) if n.endswith(".tmp")], "…dữ liệu không ghi thành JSON được → cũng không sót .tmp", repr(got))
    real_replace, order = os.replace, []
    os.fsync, os.replace = (lambda fd: (order.append("fsync"), real_fsync(fd))[1]), (lambda a, b: (order.append("replace"), real_replace(a, b))[1])
    try:
        store.write_json(path, {"x": 1})
    finally:
        os.fsync, os.replace = real_fsync, real_replace
    ok(order == ["fsync", "replace"], "tệp tạm nằm hẳn trên đĩa (fsync) RỒI mới thay tệp cũ", order)
    os.replace = lambda a, b: (_ for _ in ()).throw(OSError(28, "No space left on device", a, None, b))
    try:
        got = call(lambda: store.write_json(path, {"x": 2}))
    finally:
        os.replace = real_replace
    ok(isinstance(got, store.DataBusy) and not leaky(got) and not [n for n in os.listdir(store.DATA_DIR) if n.endswith(".tmp")], "thay tệp gặp lỗi khác «bị giữ» → DataBusy, không đường dẫn, không sót .tmp", repr(got))

    # lỗi đọc khác «bị giữ» (ổ đĩa lỗi)
    def broken(file, mode="r", *a, **k):
        if str(file) == path:
            raise OSError(5, "Input/output error", str(file))
        return real(file, mode, *a, **k)
    builtins.open = broken
    try:
        got = [call(lambda: store.read_bytes(path)), call(store.get_settings)]
    finally:
        builtins.open = real
    ok(all(isinstance(x, store.DataBusy) and S in str(x) and not leaky(x) for x in got), "ổ đĩa lỗi lúc đọc → DataBusy nêu tên tệp, không phải OSError thô kèm đường dẫn", got)

    # gieo tệp mặc định: không hỏi được tệp có tồn tại không thì KHÔNG gieo đè
    seed()
    before, real_stat, real_exists = (raw(D), raw(G), raw(S)), os.stat, os.path.exists
    mine = {p(D), p(G), p(S)}

    def stat(q, *a, **k):
        if q in mine:
            raise PermissionError(13, "Access is denied", str(q))
        return real_stat(q, *a, **k)
    os.stat, os.path.exists = stat, lambda q: False if q in mine else real_exists(q)
    try:
        call(store._ensure)
    finally:
        os.stat, os.path.exists = real_stat, real_exists
    ok((raw(D), raw(G), raw(S)) == before, "không hỏi được tệp máy / nhóm có tồn tại không (thiếu quyền) → KHÔNG gieo tệp trống đè lên")

    # hai lần cất tệp hỏng trong cùng một mili giây
    seed()
    real_time, real_strf = time.time, time.strftime
    fake = types.SimpleNamespace(**{k: getattr(time, k) for k in ("sleep", "monotonic")}, time=lambda: 1000.5, strftime=lambda *a: "20260101-000000")
    keep, store.time = store.time, fake
    try:
        names = []
        for k in range(3):
            put("x.json", b"hong %d" % k)
            names.append(store.set_aside(p("x.json")))
    finally:
        store.time = keep
    ok(len(set(names)) == 3 and [open(n, "rb").read() for n in names] == [b"hong 0", b"hong 1", b"hong 2"], "cất ba tệp hỏng cùng thời điểm → ba tên khác nhau, không tệp nào bị đè", names)
    real_rename = os.rename
    put("x.json", b"hong")
    os.rename = lambda a, b: (_ for _ in ()).throw(OSError(5, "Input/output error", a, None, b))
    try:
        got = call(lambda: store.set_aside(p("x.json")))
    finally:
        os.rename = real_rename
    ok(isinstance(got, store.DataBusy) and not leaky(got) and raw("x.json") == b"hong", "không cất được → DataBusy không đường dẫn, tệp hỏng còn nguyên chỗ", repr(got))

    e = [store.err_text(PermissionError(13, "Permission denied", p(J))), store.err_text(OSError("đầy đĩa")), store.err_text(ValueError("x")), store.err_text(store.DataBusy("bận")), store.err_text(ValueError())]
    ok(e == ["Permission denied", "đầy đĩa", "x", "bận", "ValueError"] and store.shown(p(J)) == "app/data/" + J, "lời lỗi: lỗi hệ điều hành thô chỉ lấy lý do", e)

    # dấu ngôn ngữ iPhone: gỡ dấu hỏng không được che lời «không đặt được ngôn ngữ»
    names = ("get_language", "set_language")
    keep = [getattr(iphonesetup.iosdev, n) for n in names] + [iphonesetup.restart_pending, iphonesetup._read_boot, iphonesetup._pending_put, iphonesetup._pending_drop]
    iphonesetup.iosdev.get_language, iphonesetup.iosdev.set_language = (lambda u: "vi"), (lambda u, v: {"ok": False, "log": "cáp rút (giả)"})
    iphonesetup.restart_pending, iphonesetup._read_boot, iphonesetup._pending_put = (lambda u: False), (lambda *a: None), (lambda *a: None)
    try:
        got = []
        for exc in (store.DataCorrupt("hỏng"), store.DataBusy("bận")):
            iphonesetup._pending_drop = lambda u, exc=exc: (_ for _ in ()).throw(exc)
            got.append(call(lambda: iphonesetup.ensure_english(None, "u")))
    finally:
        iphonesetup.iosdev.get_language, iphonesetup.iosdev.set_language, iphonesetup.restart_pending, iphonesetup._read_boot, iphonesetup._pending_put, iphonesetup._pending_drop = keep
    ok(all(isinstance(x, iphonesetup.Failed) and "cáp rút" in str(x) for x in got), "không đặt được ngôn ngữ iPhone mà cũng không gỡ được dấu (tệp hỏng / bị giữ) → vẫn báo đúng lý do đầu", got)


# ====================== 2. cổng chặn ======================
def gate_tests():
    print("\n== 2. Cổng chặn board / nhóm khi sổ đơn hoặc bảng gán không đọc được ==")
    probed = []
    gui.esp.probe = lambda port, *a: probed.append(port) or {"flashed": True, "name": "Mx", "ble": True}

    def held(**hold):
        seed()
        gui.RUNNER.journal.set(M2, job="9", ref="R9", run=1, phase="holding", hold=dict({"job": "9", "step": "x", "steps": [], "udid": "udid-2", "port": "COM9"}, **hold))
    held()
    ok(M2 in (A._port_guard("COM9") or ""), "đối chứng: sổ đọc được → cổng của máy đang giữ đơn bị chặn, nêu tên máy")
    for n in (20, 40, 60):                                          # đúng 1 / 2 / 3 lượt đọc đầu hỏng, các lượt sau được
        held()
        with fail_read(p(J), n) as f:
            why = A._port_guard("COM9")
            f.left = 0
        ok(why, "sổ đơn bị giữ %d lần rồi nhả giữa lúc hỏi → cổng nạp firmware của máy đang giữ đơn KHÔNG mở" % n, why)
    held()
    with fail_read(p(J)):
        whys = [A._port_guard("COM9"), A.esp_flash("COM9", "iPhoneFarm-09")["log"], A.esp_erase("COM9")["log"], A.esp_chip("COM9")["error"], A.esp_flash("COM1", M1)["log"]]
        cust = gui.RUNNER.customers()
        grp = A.group_delete("b")
        gone = A.delete_device(M1)
        gui.MGR._udid, keep = (lambda n: (_ for _ in ()).throw(store.DataBusy("giả"))), gui.MGR._udid
        try:
            cold = gui._customer_hold(M1)
        finally:
            gui.MGR._udid = keep
    told = whys + [grp.get("error"), gone.get("error"), cold]
    ok(all(told) and not [t for t in told if "Đã kiểm tra xong" in t or "«%s»" % gui.RUNNER.UNREAD in t] and all("sổ đơn" in t for t in told),
       "không đọc được sổ → lời nói đúng là «không đọc được sổ đơn», không bảo bấm «Đã kiểm tra xong» trên một máy không có thật", told)
    ok(any(c["name"] == gui.RUNNER.UNREAD for c in cust) and grp["ok"] is False and len(store.get_groups()) == 2, "…nhóm nào cũng có thể là nhóm của máy đang giữ → chưa xoá nhóm", (cust, grp))

    held(group_id="a")
    r = [A.group_delete("a"), A.group_delete("b")]
    ok(r[0]["ok"] is False and M2 in r[0]["error"] and r[1]["ok"] is True, "đơn treo chỉ có trong sổ (app vừa mở lại): xoá ĐÚNG nhóm của máy đang giữ bị chặn, nhóm khác thì được", r)
    held()
    r = A.group_delete("a")
    ok(r["ok"] is False and len(store.get_groups()) == 2, "bản ghi treo cũ không ghi nhóm → chưa rõ là nhóm nào → chưa xoá", r)

    for how, ctx in (("bị giữ", lambda: fail_read(p(D))), ("hỏng", contextlib.nullcontext)):
        seed()
        gui.MGR.board_map = {M1: "COM5"}
        if how == "hỏng":
            put(D, b"[{cut")
        with ctx():
            r = call(lambda: A.esp_chip("COM5"))
        ok(isinstance(r, dict) and r["ok"] is False and D in r["error"], "«Thông tin chip» khi %s %s → trả lời báo, không ném ra giao diện" % (D, how), r)

    # không đọc được bảng gán: tên đang hỏi có thể đang trỏ vào iPhone của máy đang làm đơn
    seed()
    gui.RUNNER.workers[M2] = worker(mode="api", udid="udid-2", port="COM9")
    with fail_read(p(D)):
        hit = gui._customer_conflict("ten-khac")
    ok(hit == M2 and gui._customer_conflict("ten-khac") is None, "không đọc được bảng gán iPhone → coi như có thể trùng máy của khách, không phải «không trùng»", hit)
    gui.RUNNER.workers.clear()
    gui.esp.probe = never


def lock_tests():
    print("\n== 2b. Dấu đổi tên đọc trong khoá chung: nút Dừng không phải chờ, không mở khe đua ==")
    r = gui.RUNNER
    for what in ("dấu bị giữ đúng lúc đó", "dấu được ghi đúng lúc đó"):
        seed()
        store.BUSY_WAIT = 0.05                                      # như thật: chờ đủ lượt là ~1 giây
        w = r.workers[M2] = worker()
        real, took, stop = r._journal_all, [], []

        def tick():
            while not stop:
                t0 = time.time(); r.stop_machine(M2); took.append(time.time() - t0)
                time.sleep(0.005)
        with fail_read(p(R), 0) as f:
            def after_check():
                # start_machine đã hỏi dấu ở NGOÀI khoá (không vướng), sắp lấy khoá chung
                out = real()
                if what.startswith("dấu bị giữ"):
                    f.left = None
                elif raw(R) is None:
                    store.save_rename(M1, "iPhoneFarm-09", "COM5")
                return out
            r._journal_all = after_check
            t = threading.Thread(target=tick, daemon=True)
            t.start()
            try:
                got = r.start_machine(M1, {"id": "a", "name": "A"}, ONCE)
            finally:
                r._journal_all = real
                stop.append(1); t.join(5)
        ok(got is False and M1 not in r.workers and w["stop"].is_set() and max(took) < 0.4, "%s → không chạy máy, nút Dừng vẫn ăn ngay" % what, (got, round(max(took), 2)))
    seed()


# ====================== 3. lệnh DỪNG ======================
def stop_tests():
    print("\n== 3. `farm stop` / nút Dừng không phụ thuộc tệp dữ liệu ==")
    r = gui.RUNNER
    host = control.AppHost(gui.MGR, r, A, gui.CLAIMS)
    ctl = control.Control(host)
    say = lambda fn: (lambda x: x if isinstance(x, Exception) else x.content[0]["text"])(call(fn))
    for how in ("bị giữ", "hỏng", "mất"):
        for args, want in (({"device": M1}, {M1}), ({"device": "iphonefarm-01"}, {M1}), ({"group": "a"}, {M1, M2}), ({"group": "nhóm A"}, {M1, M2})):
            seed()
            ws = {M1: worker(), M2: worker(sid="s9"), "iPhoneFarm-03": worker(gid="b", gname="Nhóm b"), "iPhoneFarm-04": worker(alive=False)}
            r.workers.update(ws)
            r.journal.set("x", job="1", phase="finished", delivered=True)
            files = (D, G, S, J)
            for f in files:
                put(f, b'{"cut') if how == "hỏng" else os.remove(p(f)) if how == "mất" else None
            faults = [fail_read(p(f)) for f in files] if how == "bị giữ" else []
            [f.__enter__() for f in faults]
            try:
                t0 = time.time()
                got, sec = say(lambda: ctl.stop_run(**args)), time.time() - t0
            finally:
                [f.__exit__() for f in reversed(faults)]
            stopped = {n for n, w in ws.items() if w["stop"].is_set()}
            ok(isinstance(got, str) and want <= stopped and "iPhoneFarm-03" not in stopped, "farm stop %s khi mọi tệp %s → dừng đúng máy" % (args, how), (got, stopped, round(sec, 1)))
    seed()
    r.workers.update({M1: worker()})
    with fail_read(p(D)), fail_read(p(G)):
        got = [say(lambda: ctl.stop_run(device="Máy một")), say(lambda: ctl.stop_run(group="Nhóm lạ"))]
    ok(all(isinstance(x, control.ToolError) and M1 in str(x) and "Chưa dừng" in str(x) and not leaky(x) for x in got) and not r.workers[M1]["stop"].is_set(),
       "gọi bằng nhãn / tên không khớp việc nào mà tệp không đọc được → báo rõ, nêu các máy đang chạy để dừng đúng tên", got)
    got = say(lambda: ctl.stop_run(device="Máy một"))
    ok(isinstance(got, str) and r.workers[M1]["stop"].is_set(), "tệp đọc được → nhãn máy vẫn dùng được như cũ", got)
    # máy dừng chờ kiểm tra: vẫn từ chối (Dừng không phải lời xác nhận)
    seed()
    r.workers.update({M1: worker(alive=False, hold="đơn R1 cần đối soát"), M2: worker()})
    got = [say(lambda: ctl.stop_run(device=M1)), say(lambda: ctl.stop_run(group="Nhóm a"))]
    ok(all(isinstance(x, control.ToolError) and "CHỜ NGƯỜI KIỂM TRA" in str(x) for x in got) and r.workers[M1]["hold"], "máy đang giữ chờ kiểm tra → vẫn từ chối như trước, trạng thái giữ còn nguyên", got)

    # nút «Dừng» trong app
    for how in ("bị giữ", "mất"):
        seed()
        ws = {M1: worker(), M2: worker(sid="s9", sname="Khác")}
        r.workers.update(ws)
        if how == "mất":
            os.remove(p(G))
        with (fail_read(p(G)) if how == "bị giữ" else contextlib.nullcontext()) as f:
            one = A.group_stop("a", False, "lặp")
            s1 = {n for n, w in ws.items() if w["stop"].is_set()}
            touched = f.hits if f else 0
            none = A.group_stop("a", False, "khong-co")
            allr = A.group_stop("a")
        s2 = {n for n, w in ws.items() if w["stop"].is_set()}
        ok(one == {"ok": True} and s1 == {M1} and allr == {"ok": True} and s2 == {M1, M2} and not touched, "nút Dừng khi tệp nhóm %s → dừng đúng kịch bản / cả nhóm, không đọc tệp" % how, (one, s1, allr, s2, touched))
        ok(how == "mất" or none["ok"] is False and G in none["error"], "…kịch bản không máy nào đang chạy mà cũng không tra được tệp → nói rõ, không báo «đã dừng»", none)
    r.workers.clear()


# ====================== 3b. lệnh CHẠY kịch bản nhận đơn ======================
def start_tests():
    print("\n== 3b. Bấm Chạy / `farm start` kịch bản nhận đơn đúng lúc tệp cài đặt / mã bản tool bị giữ ==")
    r, ran = gui.RUNNER, []
    ctl = control.Control(control.AppHost(gui.MGR, r, A, gui.CLAIMS))
    real = r.start_machine
    r.start_machine = lambda name, group, script=None, start_at=0: ran.append(name) or True
    ways = (("Chạy một máy", lambda: A.machine_run("a", M1, "don"), [M1]), ("Chạy cả nhóm", lambda: A.group_run("a", None, "don"), [M1, M2]),
            ("farm start", lambda: ctl.start_run("a", M1, "don"), [M1]))

    def go(fn, file, copied, how, purchase=True):
        seed()
        steps = {"purchase": [{"type": "home"}]} if purchase else {}
        store.save_group({"id": "a", "name": "Nhóm a", "devices": [M1, M2], "scripts": [{"id": "don", "name": "Đơn", "mode": "orders", "steps": [],
                                                                                      "orders": {"pool": "p", "steps": steps, "gw_steps_copied": copied}}]})
        store.install_id()
        store._INSTALL_IDS.pop(store.DATA_DIR, None)                # như vừa mở app: chưa đọc mã bản tool
        if how == "hỏng":
            put(file, b'{"cut')
        ran.clear()
        with fail_read(p(file), None if how == "bị giữ" else 0):
            got = call(fn)
        good = got.get("ok") is True if isinstance(got, dict) else not isinstance(got, Exception)
        return good, str(got.get("error") if isinstance(got, dict) else got)
    try:
        for file in (S, "install.json"):
            for what, fn, names in ways:
                for copied in (True, False):
                    # (bước đời cũ chưa chép về: chưa biết thiếu bước nào → để vòng nhận đơn chép rồi kiểm)
                    good, said = go(fn, file, copied, "bị giữ", purchase=copied)
                    ok(good and ran == names, "%s, %s bị giữ (bước đời cũ %s) → vẫn cho chạy, vòng nhận đơn tự chờ" % (what, file, "đã chép" if copied else "chưa chép"), (said, ran))
                    good, said = go(fn, file, copied, "hỏng")
                    ok(not good and not ran and file in said and not leaky(said), "…%s HỎNG → không chạy, nêu lý do" % file, (said, ran))
        good, said = go(ways[0][1], S, True, "bị giữ", purchase=False)
        ok(not good and not ran and "bước mua" in said, "tệp bị giữ mà kịch bản thiếu bước mua → vẫn nói thiếu ngay", (said, ran))
    finally:
        r.start_machine = real


# ====================== 4. cầu nối AI ======================
def bridge_tests():
    print("\n== 4. Cầu nối AI / lệnh `farm`: tệp cài đặt / tệp khoá không đọc được lúc mở app ==")
    opened = []

    def serve(server, token, port, extra_health=None):
        opened.append(token)
        return types.SimpleNamespace(shutdown=lambda: None, server_close=lambda: None), 50001
    keep = (mcpserver.serve_http, gui.CONTROL, gui._start_link_watch, gui._start_presence, gui.BRIDGE_RETRY)
    mcpserver.serve_http, gui._start_link_watch, gui._start_presence, gui.BRIDGE_RETRY = serve, lambda: None, lambda: None, 0.05
    import atexit
    real_reg, atexit.register = atexit.register, lambda *a, **k: None
    logs = lambda: [e["text"] for e in gui.RUNNER.logs if "ầu nối AI" in e["text"]]
    up = lambda: gui.CONTROL.httpd is not None

    def wait(cond, sec=5):
        end = time.time() + sec
        while not cond() and time.time() < end:
            time.sleep(0.01)
        return bool(cond())

    def boot():
        gui.RUNNER.logs.clear(); opened.clear()
        got = call(lambda: gui.main([]))
        return None if got is None else repr(got)

    def quiet():                                                    # luồng thử lại của ca trước đã nghỉ
        wait(lambda: not gui._BRIDGE_WAIT["on"])
    try:
        for enabled in (True, False):
            for file in (S, C):
                for how in ("bị giữ", "hỏng"):
                    seed()
                    store.save_settings({"ai_enabled": enabled}); control.save_endpoint(0, OLD_TOKEN, False)
                    good = raw(file)
                    if how == "hỏng":
                        put(file, b'{"cut')
                    with fail_read(p(file), None if how == "bị giữ" else 0) as f:
                        err = boot()
                        time.sleep(0.4)
                        early, said, same = up(), logs(), raw(file) == (b'{"cut' if how == "hỏng" else good)
                        f.left = 0
                        put(file, good) if how == "hỏng" else None
                        came = wait(up, 3) if enabled else (time.sleep(0.4), up())[1]
                    what = "%s %s, cài đặt đã lưu: %s" % (file, how, "BẬT" if enabled else "TẮT")
                    ok(err is None and not early and not opened[1:] and same, "%s → app vẫn mở, chưa bật cầu nối, không ghi đè tệp" % what, (err, early, opened))
                    ok(came is enabled and set(opened) <= {OLD_TOKEN} and json.loads(raw(C))["token"] == OLD_TOKEN,
                       "…đọc lại được → tự áp đúng cài đặt (%s), khoá cầu nối GIỮ NGUYÊN" % ("bật" if enabled else "vẫn tắt"), (came, opened))
                    ok(len(said) == (0 if file == C and not enabled else 1) and not [t for t in said if leaky(t)], "…nhật ký một dòng dù thử lại nhiều lần", said)
                    quiet(); gui.CONTROL.stop()
        # đang chờ thử lại thì người dùng gạt TẮT / BẬT
        seed()
        control.save_endpoint(0, OLD_TOKEN, False)
        with fail_read(p(C)) as f:
            boot()
            info = A.ai_set_enabled(False)
            f.left = 0
            time.sleep(0.4)
            ok(info["enabled"] is False and not up() and not opened, "đang chờ thử lại mà người dùng TẮT cầu nối → không bao giờ tự bật lên nữa", (info, opened))
            f.left = None
            info = A.ai_set_enabled(True)
            ok(info["enabled"] is True and info["running"] is False and C in info["error"], "bật mà tệp khoá đang bị giữ → nói đúng lý do", info.get("error"))
            f.left = 0
            ok(wait(up) and opened == [OLD_TOKEN], "…rồi tự bật khi đọc lại được", opened)
        quiet()
        # khoá: BOM; tệp hỏng + bấm «Đổi khoá»; không ghi được
        gui.CONTROL.stop()
        put(C, b"\xef\xbb\xbf" + json.dumps({"port": 0, "token": OLD_TOKEN, "pid": 1}).encode())
        ok(control.token() == OLD_TOKEN and gui.CONTROL.start() and gui.CONTROL.token == OLD_TOKEN, "tệp khoá có BOM → vẫn khoá cũ")
        for bad in (b"[]", b'{"port": 1}', b'{"token": ""}'):
            put(C, bad)
            got = call(control.token)
            ok(isinstance(got, store.DataCorrupt) and raw(C) == bad, "tệp khoá thiếu khoá %s → là tệp HỎNG, không lặng lẽ tạo khoá mới" % bad.decode(), repr(got))
        put(C, b"{hong")
        gui.CONTROL.stop()
        ok(raw(C) == b"{hong" and gui.CONTROL.start() is False and C in gui.CONTROL.error and raw(C) == b"{hong", "tệp khoá hỏng → tắt / mở cầu nối không ném, không ghi đè", gui.CONTROL.error)
        A.ai_renew_token()
        new = json.loads(raw(C))["token"]
        ok(new not in (OLD_TOKEN, "") and gui.CONTROL.token == new, "…người dùng bấm «Đổi khoá» → ghi khoá mới (cách gỡ khi tệp hỏng)")
        ok(gui.CONTROL.start() and gui.CONTROL.token == new, "…mở lại được bằng khoá đó")
        with fail_replace(p(C)):
            got = call(A.ai_renew_token)
            ok(isinstance(got, store.DataError) and not up(), "đổi khoá mà không ghi được → báo lỗi, KHÔNG chạy tiếp bằng khoá đang nghi lộ", repr(got))
            ok(gui.CONTROL.start() is False and not up(), "không ghi được cổng + khoá → coi như chưa bật (lệnh farm không tìm thấy app)", gui.CONTROL.error)
        # phía dòng lệnh
        with fail_read(p(C)):
            got, tools = call(control.remote), control.proxied_tools()[0]
            ran = []
            t = next(x for x in control.build_tools(control.Control(types.SimpleNamespace(names=lambda: ran.append(1) or [], devices=lambda: ran.append(1) or []))) if x.name == "list_devices")
            via = call(next(x for x in tools if x.name == "list_devices").fn)
            text = cli.mcp_config()
        ok(isinstance(got, control.ToolError) and isinstance(via, control.ToolError) and "Không rõ app" in str(got) and not leaky(got),
           "dòng lệnh: không đọc được tệp cổng + khoá → nói «không rõ app có đang mở không», KHÔNG tự mở cổng board tại chỗ", (repr(got), repr(via)))
        ok("chưa rõ có đang mở không" in text and "Authorization" not in text, "farm mcp-config lúc đó → nói chưa đọc được, không sập", text[-200:])
        if os.name != "nt":
            control.save_endpoint(0, OLD_TOKEN)
            ok(os.stat(p(C)).st_mode & 0o777 == 0o600, "tệp khoá chỉ chủ máy đọc được (600)")
    finally:
        quiet()
        if gui.CONTROL is not None:
            gui.CONTROL.stop()
        mcpserver.serve_http, gui.CONTROL, gui._start_link_watch, gui._start_presence, gui.BRIDGE_RETRY = keep
        atexit.register = real_reg
    if WINDOWS:
        seed()
        a = store.install_id()
        store._INSTALL_IDS.clear()
        with hold_file(p("install.json")):
            got = call(store.install_id)
        store._INSTALL_IDS.clear()
        ok(isinstance(got, store.DataBusy) and store.install_id() == a, "mã bản tool: tiến trình khác giữ tệp THẬT → báo lỗi, nhả ra thì vẫn mã cũ", repr(got))


def open_app_tests():
    print("\n== 5. App ĐANG MỞ mà cầu nối chưa bật: `farm` nói đúng, không tranh cổng board ==")
    import atexit, subprocess
    keep = (mcpserver.serve_http, gui.CONTROL, gui._start_link_watch, gui._start_presence, gui.BRIDGE_RETRY, atexit.register, os.environ.pop("FARM_LOCAL", None))
    serve = lambda server, token, port, extra_health=None: (types.SimpleNamespace(shutdown=lambda: None, server_close=lambda: None), 50001)
    at_exit, scanned = [], []
    mcpserver.serve_http, gui._start_link_watch, gui._start_presence, gui.BRIDGE_RETRY, atexit.register = serve, lambda: None, lambda: None, 0.05, lambda fn, *a: at_exit.append(fn)
    gui.esp.list_boards = lambda: scanned.append(1) or []
    tools, host = control.proxied_tools()
    tool = lambda name: call(next(t for t in tools if t.name == name).fn)

    def boot():
        at_exit.clear(); scanned.clear()
        return call(lambda: gui.main([]))

    def close():
        for fn in at_exit:
            fn()
    told = lambda x: isinstance(x, control.ToolError) and "ĐANG MỞ" in str(x) and "chưa mở" not in str(x) and "--local" in str(x) and not leaky(x)
    try:
        for how in ("bị giữ", "hỏng"):
            seed()
            control.save_endpoint(0, OLD_TOKEN, False)
            good = raw(S)
            if how == "hỏng":
                put(S, b'{"cut')
            with fail_read(p(S), None if how == "bị giữ" else 0) as f:
                boot()
                got = [tool("farm_status"), tool("list_devices"), tool("tap"), tool("rescan_boards")]
                text = cli.mcp_config()
                ok(all(told(x) for x in got) and not scanned, "%s %s lúc mở app → mọi lệnh farm nói app ĐANG MỞ, KHÔNG quét / mở cổng board" % (S, how), ([str(x)[:200] for x in got], scanned))
                ok("ĐANG MỞ" in text and "chưa mở" not in text and OLD_TOKEN not in text, "…farm mcp-config cũng vậy", text[-260:])
                ok(json.loads(raw(C))["token"] == OLD_TOKEN, "…khoá cầu nối không đổi")
                os.environ["FARM_LOCAL"] = "1"
                try:
                    st = tool("farm_status")
                    ok(not isinstance(st, Exception) and "ĐANG MỞ" in st.content[0]["text"], "…--local vẫn làm tại chỗ như quy ước, farm status không nói «chưa mở»", st if isinstance(st, Exception) else st.content[0]["text"])
                finally:
                    os.environ.pop("FARM_LOCAL", None)
                f.left = 0
                put(S, good) if how == "hỏng" else None
                end = time.time() + 5
                while (gui.CONTROL.httpd is None or gui._BRIDGE_WAIT["on"]) and time.time() < end:
                    time.sleep(0.01)
            ep = json.loads(raw(C))
            ok(ep["port"] == 50001 and ep["enabled"] is True and ep["token"] == OLD_TOKEN, "…đọc lại được → cầu nối bật như thường", ep)
            close()
            ok(call(control.remote) is None and json.loads(raw(C))["token"] == OLD_TOKEN, "…đóng app → dấu mất, farm lại tự làm tại chỗ")
        # người dùng tắt cầu nối: app vẫn mở, vẫn giữ cổng board
        seed()
        store.save_settings({"ai_enabled": False})
        boot()
        ok(told(tool("list_devices")) and not scanned, "người dùng đã TẮT cầu nối mà app đang mở → cũng không tự mở cổng board", scanned)
        # dấu sót của app đã chết (không kịp dọn)
        ep = json.loads(raw(C))
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait(30)
        put(C, dict(ep, pid=dead.pid))
        ok(call(control.remote) is None, "dấu sót của app đã chết → coi như chưa mở")
        for pid in (0, -1, None, "x"):
            put(C, dict(ep, pid=pid))
            ok(call(control.remote) is None, "dấu có pid rác %r → coi như chưa mở, không sập" % (pid,))
        if WINDOWS:
            put(C, dict(ep, started=1000))
            ok(call(control.remote) is None, "số tiến trình đã được cấp cho chương trình KHÁC (mở sau lúc ghi dấu) → dấu sót")
        ok(set(ep) - {"marked_at"} == {"port", "token", "pid", "enabled", "started", "app_open"} and abs(ep.get("marked_at", 0) - time.time()) < 60, "tệp cổng + khoá: các trường cũ nguyên, chỉ thêm giờ ghi dấu", sorted(ep))
        put(C, ep)
        ok(told(call(control.remote)), "dấu của chính tiến trình đang sống này → app đang mở")
        # số tiến trình cũ nay thuộc một dịch vụ hệ thống: hỏi thì bị từ chối quyền, không so được giờ bắt đầu
        if WINDOWS:
            import ctypes
            up, real_dll, real_err = 5000.0, ctypes.WinDLL, ctypes.get_last_error          # máy khởi động cách đây 5000 giây

            def kernel(code, ticks=True):
                fns = {"OpenProcess": lambda *a: None}
                if ticks:
                    fns["GetTickCount64"] = lambda: int(up * 1000)
                for k in ("GetExitCodeProcess", "GetProcessTimes", "CloseHandle"):
                    fns[k] = lambda *a: never()
                ctypes.WinDLL, ctypes.get_last_error = (lambda *a, **k: types.SimpleNamespace(**fns)), lambda: code
            boot_at = time.time() - up
            rows = (("ghi TRƯỚC lần khởi động gần nhất → dấu sót", 5, {"marked_at": boot_at - 600}, True, False), ("ghi SAU lần khởi động → không phân định được, coi như app còn mở", 5, {"marked_at": boot_at + 600}, True, True),
                    ("ghi sát giờ khởi động (sai số đồng hồ) → vẫn coi như còn mở", 5, {"marked_at": boot_at - 1}, True, True), ("kiểu cũ, chưa có giờ ghi → như trước: coi như còn mở", 5, {"started": 1000}, True, True),
                    ("có giờ ghi rác → như chưa có", 5, {"marked_at": "x"}, True, True), ("không hỏi được giờ khởi động → coi như còn mở", 5, {"marked_at": 1000}, False, True),
                    ("mà không còn tiến trình nào mang số đó → dấu sót", 87, {"marked_at": boot_at + 600}, True, False))
            for name, code, change, ticks, is_open in rows:
                put(C, dict({k: v for k, v in ep.items() if k != "marked_at"}, **change))
                kernel(code, ticks)
                try:
                    got = call(control.remote)
                finally:
                    ctypes.WinDLL, ctypes.get_last_error = real_dll, real_err
                ok(told(got) if is_open else got is None, "bị từ chối quyền, dấu " + name if code == 5 else "dấu có giờ ghi " + name, repr(got))
                ok(not is_open or "mở lại app" in str(got) and "chắc chắn app đã đóng" in str(got), "…lời báo nói cách gỡ khi app thật ra đã đóng", str(got))
        put(C, ep)
        close()
    finally:
        mcpserver.serve_http, gui.CONTROL, gui._start_link_watch, gui._start_presence, gui.BRIDGE_RETRY, atexit.register = keep[:6]
        gui.esp.list_boards = lambda: []
        if keep[6] is not None:
            os.environ["FARM_LOCAL"] = keep[6]


def words_tests():
    print("\n== 6. Lời báo không mang đường dẫn máy tính ==")
    P, U = "C:\\Users\\ten-that\\AppData\\Local\\anh.png", "C:\\Users\\Ten That\\AppData\\Local\\x.png"

    def table(rows, name):                                          # so NGUYÊN chuỗi kết quả, không chỉ «không còn \Users\»
        bad = [(a, store.no_paths(a), b) for a, b in rows if store.no_paths(a) != b]
        ok(not bad, "%s (%d ca)" % (name, len(rows)), bad)
    table((("[Errno 13] Permission denied: %r — đã nạp 1/2 gói, đối soát" % P, "[Errno 13] Permission denied: 'anh.png' — đã nạp 1/2 gói, đối soát"),
           ("[Errno 13] Permission denied: %r (gói 1/2 đã mua)" % P, "[Errno 13] Permission denied: 'anh.png' (gói 1/2 đã mua)"),
           ("không đọc được '%s' khi mua gói 1/2" % P, "không đọc được 'anh.png' khi mua gói 1/2"), ("lỗi %r\nBước: 5/8" % P, "lỗi 'anh.png'\nBước: 5/8"),
           ("lỗi %r lúc https://a.b/c" % P, "lỗi 'anh.png' lúc https://a.b/c"), ("lỗi %r vì app/data/x.json" % P, "lỗi 'anh.png' vì app/data/x.json"),
           ("Permission denied: '%s'" % U, "Permission denied: 'x.png'"), ("Permission denied: %r" % U, "Permission denied: 'x.png'"), ('không mở được "%s" — 1/2' % U, 'không mở được "x.png" — 1/2'),
           ("(\"C:\\Users\\O'Ten\\a b.txt\") 1/2", '("a b.txt") 1/2'), ("chép 'C:\\a b\\c' -> 'D:/d e/f g.txt', còn 1/2", "chép 'c' -> 'f g.txt', còn 1/2"),
           ("bỏ '/Users/ten that/x y.log' rồi 1/2", "bỏ 'x y.log' rồi 1/2"), ("could not open port '\\\\.\\COM5': Access is denied.", "could not open port 'COM5': Access is denied."),
           ("mất '\\\\\\\\may-chu\\\\chung\\\\a b.txt' 1/2", "mất 'a b.txt' 1/2"), ("thư mục 'C:\\a b\\' 1/2", "thư mục '' 1/2")),
          "đường dẫn trong nháy → tên tệp, giữ hai dấu nháy và mọi chữ trước / sau")
    table((("không đọc được %s — đã nạp 1/2 gói" % P, "không đọc được anh.png — đã nạp 1/2 gói"), ("không mở được C:\\Tool\\adb vì 1/2 gói xong", "không mở được adb vì 1/2 gói xong"),
           ("Lỗi %s. Nạp được 1/2 gói" % P, "Lỗi anh.png. Nạp được 1/2 gói"), ("lỗi C:\\Tool\\adb. Nạp được 1/2 gói", "lỗi adb. Nạp được 1/2 gói"), ("FFMPEG %s exited 1 while tap/hold — chưa mua" % P[:-4], "FFMPEG anh exited 1 while tap/hold — chưa mua"),
           ("không đọc được (%s) → ĐÃ mua gói 1/2" % P, "không đọc được (anh.png) → ĐÃ mua gói 1/2"), ("[%s], %s; <%s>|%s" % (P, P, P, P), "[anh.png], anh.png; <anh.png>|anh.png"), ("«%s» 1/2" % P, "«anh.png» 1/2"),
           ("lỗi 'C:\\Tool\\adb vì 1/2 gói", "lỗi 'adb vì 1/2 gói"), ("lỗi 'C:\\Tool\\adb\nmáy 'X' 1/2", "lỗi 'adb\nmáy 'X' 1/2"), ("C:\\a\\x.png:12: lỗi", "x.png:12: lỗi"),
           ("C:/Users/ten/a/c.json hỏng", "c.json hỏng"), ("C:\\\\Users\\\\ten-that\\\\a.txt hỏng", "a.txt hỏng"), ("lỗi \\\\may-chu\\chung\\ten\\y.bin.", "lỗi y.bin."), ("\\\\?\\C:\\Users\\ten-that\\x.png", "x.png"),
           ("open /Users/ten/farm/app/z.log: no such file", "open z.log: no such file"), ("(/home/ten/k.txt)", "(k.txt)"), ("chép C:\\a\\b.txt sang D:\\c\\d.txt", "chép b.txt sang d.txt"),
           ("xem /var/log/a, /tmp/b; /private/c/d /Volumes/USB/e /opt/f/g /etc/h /usr/bin/i /root/j", "xem a, b; d e g h i j"), ("bỏ C:\\a\\b\\ rồi 1/2", "bỏ  rồi 1/2"),
           ("file:///C:/Users/ten/m.txt", "file:///m.txt"), ("lỗi:C:\\a\\b.txt", "lỗi:b.txt"), ("D:\\Người\\Tệp_ảnh.txt hỏng", "Tệp_ảnh.txt hỏng"), ("A:/B", "B")),
          "đường dẫn không có nháy (Windows, mạng, macOS / Linux, nhân đôi dấu gạch) → hết ở khoảng trắng / dấu câu, lời còn lại nguyên")
    same = ("Nạp đủ 1/2 gói — https://shop.example.com/home/x", "app/data/settings.json bị giữ", "Bước: 5/8 · Bấm «OK»", "9:/ 10:\\", "", "tỉ lệ 3/4 \\ lạ", "1/2 gói", "25/12", "https://example.com/a/b",
            "(https://x.vn/a-/home/b)", "http://x.vn/Users/a/b", "Ví & Apple", "10/20 Coins", "日本語/テスト \\ あ", "¥1,050 / 月", "lỗi:/x", "lỗi:/x y", "lỗi:\\nabc", unicodedata.normalize("NFD", "lỗi ở đĩ:/x"),
            "a/b", "và/hoặc", "N/A", "a\\b", "\\n", "tỉ lệ 3:/4", "../home/x", "./tmp/x", "..\\ten\\x", "'..\\\\ten\\\\x'", "AppData\\Local\\ten", "Nhóm A/B: C/D", "nháy ' lẻ 1/2 \" lẻ")
    table([(x, x) for x in same], "lời không có đường dẫn (địa chỉ web, app/data/…, phân số, tiếng Nhật) → nguyên từng chữ")
    ok((store.no_paths(None), store.no_paths(5)) == ("None", "5"), "không phải chuỗi → như str()")
    ok(not [x for x in ("C:\\Users\\ten-that", "'C:\\\\Users\\\\ten-that'", "C:\\Users\\ten-that\\", "/Users/ten-that", "/home/ten-that/") if "ten-that" in store.no_paths(x)],
       "đường dẫn dừng ngay ở thư mục người dùng → không còn tên người dùng", [store.no_paths(x) for x in ("C:\\Users\\ten-that", "/home/ten-that/")])
    home = os.path.expanduser("~")
    ok(home.lower() not in store.no_paths("lỗi ở %s và %r" % (os.path.join(home, "a.txt"), home)).lower(), "thư mục người dùng thật của máy này cũng vậy", store.no_paths(home))
    # tên người dùng CỦA MÁY NÀY có dấu cách / dấu nháy: rút trước nên không lọt cả khi đường dẫn không nằm trong nháy
    env = {k: os.environ.get(k) for k in ("USERPROFILE", "HOME")}
    try:
        for who in ("Ten That", "O'Ten, That"):
            os.environ["USERPROFILE"] = os.environ["HOME"] = "C:\\Users\\" + who
            u = U.replace("Ten That", who)
            table((("không chạy được %s (mã 5), 1/2 gói" % u, "không chạy được x.png (mã 5), 1/2 gói"), ("hỏng %s — 1/2" % u.replace("\\", "\\\\"), "hỏng x.png — 1/2"), ("hỏng %s — 1/2" % u.replace("\\", "/"), "hỏng x.png — 1/2")),
                  "thư mục nhà «%s», đường dẫn không có nháy" % who)
            ok(store.err_text(RuntimeError("hỏng " + u)) == "hỏng x.png", "err_text của lỗi bất kỳ cũng lọc", store.err_text(RuntimeError("hỏng " + u)))
    finally:
        for k, v in env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    # tính chất: lời thường trước / sau đường dẫn còn nguyên từng chữ
    rnd, bad = random.Random(20261226), []
    words = ("đã nạp 1/2 gói", "25/12", "https://example.com/a/b", "Ví & Apple", "10/20 Coins", "日本語/テスト", "¥1,050 / 月", "lỗi:/x", "a/b", "và/hoặc", "N/A", "(mã 5)", "«OK»", "…", "—", "đối soát.", "\n", "app/data/x.json", "3:/4", "\\ lạ")
    paths = ((P, "anh.png"), (P.replace("\\", "\\\\"), "anh.png"), (P.replace("\\", "/"), "anh.png"), ("D:\\Tool\\adb", "adb"), ("\\\\may-chu\\chung\\ten\\y.bin", "y.bin"), ("/Users/ten-that/farm/z.log", "z.log"), ("/tmp/a", "a"))
    for _ in range(200):
        a, b = (" ".join(rnd.choice(words) for _ in range(rnd.randint(0, 5))) for _ in "ab")
        path, name = rnd.choice(paths)
        l, r = rnd.choice((("'", "'"), ('"', '"'), ("(", ")"), ("", ""), ("[", "]"), ("«", "»"), ("", ","), ("", ". "), ("", ": ")))
        text, want = "%s %s%s%s %s" % (a, l, path, r, b), "%s %s%s%s %s" % (a, l, name, r, b)
        if store.no_paths(text) != want:
            bad.append((text, store.no_paths(text)))
    ok(not bad, "200 lời ghép ngẫu nhiên + một đường dẫn ở giữa: phần lời trước và sau còn nguyên", bad[:3])
    n, slow = 100000, {}
    for u in ("\\", "/", "'", '"', "a\\", "C:\\a ", "C:\\", "'C:\\a ", "'C:\\a' ", " \\\\a ", " \\\\ab\\c d", "/tmp/a b ", "a:/", "https://", "'\\\\"):
        for text in (u * (n // len(u)), "C:\\" + u * (n // len(u)), "'C:\\" + u * (n // len(u))):
            took = []
            for _ in range(3):                                      # (giờ CPU của luồng này, lấy lần nhanh nhất: máy đang tải nặng không làm đỏ oan)
                t0 = time.thread_time(); store.no_paths(text); took.append(time.thread_time() - t0)
            slow[text[:9]] = round(min(took), 3)
    ok(max(slow.values()) < 0.2, "chuỗi 100 KB toàn dấu gạch / nháy lẻ / đường dẫn dở → dưới 0,2 giây", slow)
    # từng CỬA RA tự lọc, kể cả khi lời đưa vào chưa ai lọc
    raw_msg, clean = "Permission denied: %r — đã nạp 1/2 gói" % P, "Permission denied: 'anh.png' — đã nạp 1/2 gói"
    sent, gw = [], gateway.Gateway("http://127.0.0.1:9", "khoa-gia")
    gw._call = lambda method, path, body=None, **k: sent.append((path.rsplit("/", 1)[-1], body.get("message"))) or {}
    gw.progress("7", "nav", raw_msg, run=1); gw.hold("7", 1, "a", ["a"], raw_msg)
    ok(sent == [("progress", clean), ("hold", clean)], "Gateway.progress / Gateway.hold: lời gửi web nạp đã lọc", sent)
    seed()
    gui.RUNNER.workers[M1] = worker(status=raw_msg, last_msg=raw_msg, login_hold={"message": raw_msg, "steps": [raw_msg]}, prog={"last": [raw_msg]})
    gui.RUNNER.workers[M2] = worker(alive=False, hold=raw_msg)
    got = [gui.RUNNER._snap(M1), gui.RUNNER._snap(M2)]
    ok([got[0][k] for k in ("status", "last_msg", "login_hold", "prog")] == [clean, clean, {"message": clean, "steps": [clean]}, {"last": [clean]}] and got[1]["hold"] == clean and "ten-that" not in str(got),
       "trạng thái máy (Runner._snap): mọi chữ bên trong đã lọc", got)
    gui.RUNNER.workers.clear()
    real = os.fsync
    for path in (P, None):                                          # lỗi hệ điều hành thô có / không kèm tên tệp
        os.fsync = lambda fd, path=path: (_ for _ in ()).throw(OSError(28, "No space left on device", path))
        try:
            got = call(lambda: wallets._put_file(p("wallets.json"), b"{}"))
        finally:
            os.fsync = real
        ok(isinstance(got, store.DataBusy) and "wallets.json" in str(got) and "No space left" in str(got) and "ten-that" not in str(got) and not leaky(got) and not os.path.exists(p("wallets.json.tmp")),
           "wallets._put_file gặp lỗi đĩa → DataBusy chỉ nêu tên tệp, không sót tệp tạm", repr(got))
    # xoá nhóm khi tệp nhóm bị giữ: trả lời báo, không ném ra giao diện
    for ctx in (fail_read, fail_replace):
        seed()
        with ctx(p(G)):
            r = call(lambda: A.group_delete("a"))
        ok(isinstance(r, dict) and r["ok"] is False and G in r["error"] and not leaky(r) and len(store.get_groups()) == 2, "xoá nhóm khi %s bị giữ (%s) → trả lời báo, nhóm còn nguyên" % (G, ctx.__name__), r)


def main():
    import traceback
    try:
        for fn in (store_tests, gate_tests, lock_tests, stop_tests, start_tests, bridge_tests, open_app_tests, words_tests):
            try:
                fn()
            except Exception:
                ok(False, "%s dừng giữa chừng" % fn.__name__, traceback.format_exc(limit=4))
    finally:
        gui.RUNNER.workers.clear()
        shutil.rmtree(TMP0, ignore_errors=True)          # (KHÔNG trả store.DATA_DIR về thư mục thật)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
