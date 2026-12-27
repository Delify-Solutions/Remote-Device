#!/usr/bin/env python3
"""
Kiểm ĐỔI TÊN MÁY (nạp firmware tên khác) và XOÁ MÁY khi máy có ví / đơn dở:

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_rename.py

Bất biến: thiếu điều kiện thì từ chối TRƯỚC khi nạp (nạp không lùi được); nạp rồi mà dữ liệu chưa chuyển xong thì còn dấu rename_pending.json và cả hai
tên đều không dùng được; làm tiếp bao nhiêu lần cũng ra đúng một kết quả (ví, sổ ví, bảng gán, nhóm cùng một tên; số dư + số dòng sổ không đổi).
Board là hàm GIẢ (BOARDS); chỉ dùng thư mục tạm; không mở cửa sổ, không cổng serial, không mạng.
"""
from __future__ import annotations
import contextlib, json, os, shutil, sys, tempfile, threading, time, traceback, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["IPF_NO_TELEGRAM"] = "1"
import store
store.DATA_DIR = TMP0 = tempfile.mkdtemp(prefix="rename-")          # TRƯỚC khi nạp gui / control (chúng chốt đường dẫn lúc nạp)
store.DEFAULTS_DIR = os.path.join(TMP0, "khong-co")
if "webview" not in sys.modules:
    sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
import cleanup, jobflow, wallets
import control, gui
from io_faults import fail_read, fail_replace

cleanup.ROOT = TMP0
PASS = FAIL = 0
OLD, NEW, OTHER, P1, P2 = "iPhoneFarm-01", "iPhoneFarm-09", "iPhoneFarm-02", "COM5", "COM6"
D, G, W, L, J, R = "devices.json", "groups.json", "wallets.json", "wallet-ledger.jsonl", "api_state.json", "rename_pending.json"
ONCE = {"id": "s2", "name": "Lặp", "mode": "once", "steps": [{"type": "home"}]}

BOARDS = {}                      # cổng → tên board đang mang («» = không trả lời); cổng không có trong này = không mở được
FLASHED = []                     # các lần gọi esp.flash
HOW = {"flash": None}            # hàm (cổng, tên) → kết quả, thay cho lần nạp bình thường


def fake_probe(port, timeout=3.0):
    if port not in BOARDS:
        return {"flashed": False, "name": None, "ble": None, "error": "could not open port '%s': PermissionError(13, 'Access is denied.')" % port, "busy": False}
    return {"flashed": bool(BOARDS[port]), "name": BOARDS[port] or None, "ble": True}


def fake_flash(port, name, log=print):
    FLASHED.append((port, name))
    if HOW["flash"]:
        return HOW["flash"](port, name)
    BOARDS[port] = name
    return {"ok": True, "name": name, "log": "✓ Nạp xong."}


def never(*a, **k):
    raise AssertionError("bài thử đụng tới thiết bị thật")


gui.esp.probe, gui.esp.flash, gui.esp.chip_info, gui.esp.list_boards = fake_probe, fake_flash, never, lambda: []
gui.esp.erase = lambda port, log=print: FLASHED.append((port, None)) or BOARDS.update({port: ""}) or {"ok": True, "log": "đã xoá"}
gui.ios.list_connected, gui.prober.identify, gui.fleet.discover = (lambda: []), never, never
gui.HISTORY = gui.RUNNER.history = gui.history.History(None)
gui.RUNNER.alert = None
gui.RUNNER._session = lambda n: (_ for _ in ()).throw(RuntimeError("không mở máy trong bài thử"))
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
    try:
        fd = os.open(p(name), os.O_RDONLY | getattr(os, "O_BINARY", 0))      # (không qua `open`: bộ tiêm lỗi chỉ chặn tool, không chặn mắt của bài thử)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as f:
        return f.read()


def put(name, data):
    with open(p(name), "wb") as f:
        f.write(data if isinstance(data, bytes) else json.dumps(data).encode())


def load(name):
    return json.loads(raw(name).decode("utf-8-sig")) if raw(name) else None


def reopen():
    """Như đóng app rồi mở lại: bộ nhớ trống, chỉ còn các tệp."""
    r = gui.RUNNER
    end = time.time() + 5
    while r.running_names() and time.time() < end:
        time.sleep(0.01)
    r.workers.clear(); r.parked.clear(); r._held_last = {}
    r.journal = jobflow.Journal(store.DATA_DIR)
    gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.sessions, gui.MGR.last_port = {}, {}, {}, {}
    gui.CLAIMS.held.clear()
    getattr(store, "_BUSY", {}).clear()


def boot():
    fn = getattr(gui, "_rename_boot", None)
    return fn() if fn else None


def seed(wallet=True):
    store.DATA_DIR = tempfile.mkdtemp(prefix="d-", dir=TMP0)
    store.BUSY_WAIT = 0.001
    reopen()
    store.save_group({"id": "a", "name": "Nhóm a", "devices": [OLD, OTHER], "scripts": [ONCE]})
    store.upsert_device(OLD, "udid-1", "Máy một")
    store.upsert_device(OTHER, "udid-2", "Máy hai")
    if wallet:
        wallets.save(OLD, "a@example.com", "JPY", password="mk-gia")
        wallets.topup(OLD, "1000")
        wallets.apply_events([{"id": 5, "device": OLD, "job": "7", "kind": "purchase", "currency": "JPY", "d_balance": -20000, "d_held": 0}])
    wallets.save(OTHER, "b@example.com", "JPY")
    wallets.topup(OTHER, "500")
    BOARDS.clear(); BOARDS.update({P1: OLD, P2: OTHER})
    FLASHED.clear()
    HOW["flash"] = None
    gui.MGR.board_map = {OLD: P1, OTHER: P2}


def state():
    """Dữ liệu đang nằm ở tên nào."""
    rows = [json.loads(x) for x in (raw(L) or b"").splitlines()]
    return {"máy": {d["name"]: d.get("udid") for d in load(D)}, "nhóm": load(G)[0]["devices"], "ví": sorted((load(W) or {}).get("wallets") or {}),
            "sổ": {n: [r["d_balance"] for r in rows if r["machine"] == n] for n in (OLD, NEW, OTHER) if any(r["machine"] == n for r in rows)}, "dấu": load(R)}


MOVED = {"máy": {NEW: "udid-1", OTHER: "udid-2"}, "nhóm": [NEW, OTHER], "ví": [OTHER, NEW], "sổ": {NEW: [100000, -20000], OTHER: [50000]}, "dấu": None}
STAY = {"máy": {OLD: "udid-1", OTHER: "udid-2"}, "nhóm": [OLD, OTHER], "ví": [OLD, OTHER], "sổ": {OLD: [100000, -20000], OTHER: [50000]}, "dấu": None}


def moved():
    return state() == MOVED and wallets.get(NEW)["balance"] == 80000 and wallets.apple(NEW) == {"account": "a@example.com", "password": "mk-gia"}


def snap():
    return {n: raw(n) for n in os.listdir(store.DATA_DIR) if os.path.isfile(p(n)) and not n.endswith(".lock")}


def flash(port=P1, name=NEW):
    try:
        return A.esp_flash(port, name)
    except AssertionError:
        raise
    except Exception as e:
        return {"ok": None, "log": "NÉM %s: %s" % (type(e).__name__, e)}


def start(name):
    return gui.RUNNER.start_machine(name, {"id": "a", "name": "Nhóm a"}, ONCE)


def owe(name, **kw):
    gui.RUNNER.journal.set(name, **dict({"job": "7", "ref": "R7", "run": 1, "delivered": False}, **kw))


PHASES = {"kết quả chưa gửi": {"phase": "finished", "outcome": {"result": "done"}}, "đang mua dở": {"phase": "purchasing"}, "đã nhận đơn": {"phase": "claimed"},
          "đơn treo": {"phase": "holding", "hold": {"job": "7", "step": "x", "steps": [], "udid": "udid-khac", "port": "COM-khac"}}}


def gates(names=(OLD, NEW), key="đổi tên"):
    """Mọi chốt chặn từ chối cả hai tên, có lời nêu lý do. Trả danh sách chỗ LỌT."""
    leak = []
    host = control.AppHost(gui.MGR, gui.RUNNER, A, gui.CLAIMS)
    before = len(FLASHED)
    keys = (key,) if isinstance(key, str) else key
    told = lambda s: any(k in str(s).lower() for k in keys)
    for n in names:
        if start(n) is not False:
            leak.append("start_machine " + n)
        why = gui.RUNNER.data_trouble(n) or ""
        if not told(why):
            leak.append("data_trouble %s: %s" % (n, why))
        for what, fn, field in (("set_udid", lambda: A.set_udid(n, "udid-x"), "error"), ("probe_match", lambda: A.probe_match(n), "error"),
                                ("delete_device", lambda: A.delete_device(n), "error"), ("nạp", lambda: A.esp_flash(P2, n), "log")):
            r = fn()
            if r.get("ok") is not False or not told(r.get(field)):
                leak.append("%s %s: %s" % (what, n, r))
        r = host.acquire(n)
        if not r or not told(r):
            leak.append("AI %s: %s" % (n, r))
            host.release(n)
        r = control.StandaloneHost().acquire(n)
        if not r or not told(r):
            leak.append("farm (không có app) %s: %s" % (n, r))
    if len(FLASHED) != before:
        leak.append("đã nạp %s" % FLASHED[before:])
    return leak


# ====================== các ca ======================
def normal_tests():
    print("\n== 1. Đổi tên bình thường: mọi thứ đi theo máy ==")
    seed()
    gui.RUNNER.parked.add(OLD)
    r = flash()
    ok(r["ok"] is True and moved() and FLASHED == [(P1, NEW)], "ví + mật khẩu + sổ + bảng gán + nhóm sang tên mới, không còn dấu", (r, state()))
    ok(gui.RUNNER.is_parked(NEW) and not gui.RUNNER.is_parked(OLD), "trạng thái «đang dừng» đi theo máy")
    ok(OLD not in gui.MGR.board_map and OTHER in gui.MGR.board_map, "ánh xạ của board vừa nạp bị bỏ để quét lại, board khác giữ nguyên")
    seed()
    r = flash(P1, OLD)
    ok(r["ok"] is True and state() == STAY, "nạp lại CÙNG tên: dữ liệu nguyên", (r, state()))
    seed()
    owe(OLD, phase="finished", delivered=True)
    r = flash()
    ok(r["ok"] is True and moved(), "đơn cũ đã báo xong thì không cản", (r, state()))
    seed(wallet=False)
    r = flash()
    ok(r["ok"] is True and state()["máy"] == MOVED["máy"] and state()["dấu"] is None, "máy không có ví: vẫn đổi tên được", (r, state()))


def precheck_tests():
    print("\n== 2. Kiểm TRƯỚC khi nạp: thiếu điều kiện → từ chối, chưa nạp gì ==")

    def refused(what, prep=None, ctx=None, tell="", say_not=True):
        seed()
        closed = []
        if prep:
            prep()
        gui.MGR.sessions[OTHER] = types.SimpleNamespace(close=lambda: closed.append(1))
        getattr(store, "_BUSY", {}).clear()
        before = snap()
        with (ctx() if ctx else contextlib.nullcontext()):
            r = flash()
        ok(r["ok"] is False and not FLASHED and snap() == before and gui.MGR.board_map.get(OLD) == P1 and not closed
           and tell in r["log"] and (not say_not or "chưa nạp gì" in r["log"].lower()), what,
           (r, "đã nạp" if FLASHED else "chưa nạp", state() if not raw(D).startswith(b"[{cut") else "", closed))
    for f in (D, G, W, L):
        refused("%s đang bị giữ" % f, ctx=lambda f=f: fail_read(f), tell=f)
    refused("%s đang bị giữ" % J, prep=lambda: owe(OTHER, phase="claimed"), ctx=lambda: fail_read(J), tell="không đọc được sổ đơn", say_not=False)
    refused("%s hỏng" % D, prep=lambda: put(D, b"[{cut"), tell=D)
    # sổ ví có dòng hỏng ở giữa: bước kiểm KHÔNG có luật riêng — hàm đọc ví từ chối thì từ chối, hàm đọc cho qua thì cho qua
    seed(); put(L, b"{hong\n" + raw(L))
    try:
        wallets.all_wallets(); readable = True
    except wallets.WalletError:
        readable = False
    r = flash()
    ok(bool(r["ok"]) is readable and bool(FLASHED) is readable, "sổ ví có dòng hỏng: kiểm trước theo đúng hàm đọc ví (%s)" % ("đọc được" if readable else "không đọc được"), r)
    for what, f in PHASES.items():
        refused("tên CŨ còn đơn dở: %s" % what, prep=lambda f=f: owe(OLD, **f), say_not=what not in ("đơn treo", "đang mua dở"))
        refused("tên MỚI còn đơn dở: %s" % what, prep=lambda f=f: owe(NEW, **f), say_not=what not in ("đơn treo", "đang mua dở"))
    refused("tên MỚI đã có ví", prep=lambda: wallets.save(NEW, "c@example.com", "JPY"), tell="ví")
    refused("tên MỚI đã gán iPhone", prep=lambda: store.upsert_device(NEW, "udid-9"), tell="iPhone")

    def left_over():
        wallets.save(NEW, "c@example.com", "JPY"); wallets.topup(NEW, "70"); wallets.remove(NEW)
    refused("tên MỚI còn tiền trong sổ của ví đã bỏ (đổi tên là cộng vào số dư)", prep=left_over, tell="sổ ví")
    refused("tên MỚI đang ở một board khác đang cắm", prep=lambda: gui.MGR.board_map.update({NEW: "COM7"}), tell="COM7")
    refused("không ghi được dấu", ctx=lambda: fail_replace(R), tell=R)
    refused("máy tên CŨ đang được điều khiển tay", prep=lambda: gui.CLAIMS.acquire(OLD, "ai"), say_not=False)
    refused("máy tên MỚI đang được điều khiển tay", prep=lambda: gui.CLAIMS.acquire(NEW, "ai"))


def unknown_name_tests():
    print("\n== 3. Tên board đang mang: hỏi thẳng board, không tin bảng cũ ==")
    seed()
    gui.MGR.board_map = {}
    r = flash()
    ok(r["ok"] is True and moved(), "chưa quét lần nào: hỏi board → biết tên cũ → dữ liệu đi theo", (r, state()))
    seed()
    gui.MGR.board_map = {}
    owe(OLD, phase="purchasing")
    r = flash()
    ok(r["ok"] is False and not FLASHED, "chưa quét + tên cũ đang mua dở → từ chối", (r, FLASHED))
    seed()
    gui.MGR.board_map, BOARDS[P1] = {}, ""
    r = flash()
    ok(r["ok"] is True and state() == STAY and FLASHED == [(P1, NEW)], "board trắng → nạp như nạp mới, không chuyển gì", (r, state()))
    seed()
    gui.MGR.board_map, BOARDS[P1] = {}, ""
    r = flash(P1, OLD)
    ok(r["ok"] is True and state() == STAY, "board trắng thay cho board hỏng (cùng tên máy cũ) → nạp được, dữ liệu giữ nguyên", (r, state()))
    seed()
    gui.MGR.board_map = {}
    BOARDS.pop(P1)
    r = flash()
    ok(r["ok"] is False and not FLASHED, "không mở được cổng để hỏi → không đoán, chưa nạp", (r, FLASHED))
    seed()
    BOARDS[P1] = "iPhoneFarm-05"                       # đã đổi board ở cổng này mà chưa quét lại
    r = flash()
    ok(r["ok"] is True and state() == STAY, "cổng đã cắm board KHÁC mà chưa quét lại → không chuyển nhầm dữ liệu của máy cũ", (r, state()))
    seed()
    BOARDS[P1] = ""
    r = flash()
    ok(r["ok"] is False and not FLASHED and OLD in r["log"], "bảng ghi cổng này là máy cũ mà board không trả lời → không đổi tên", (r, FLASHED))
    r = flash(P1, OLD)
    ok(r["ok"] is True and state() == STAY, "…nạp lại ĐÚNG tên cũ thì được", (r, state()))
    seed()
    gui.MGR.scan_idle.clear()
    real, gui.RENAME_SCAN_WAIT = getattr(gui, "RENAME_SCAN_WAIT", None), 0.05
    try:
        r = flash()
    finally:
        gui.MGR.scan_idle.set(); gui.RENAME_SCAN_WAIT = real
    ok(r["ok"] is False and not FLASHED, "đang quét board → chưa nạp", (r, FLASHED))


@contextlib.contextmanager
def no_remove():
    real = os.remove

    def fake(path, *a, **k):
        if os.path.basename(str(path)) == R:
            raise PermissionError(13, "tệp đang bị giữ (giả)", path)
        return real(path, *a, **k)
    os.remove = fake
    try:
        yield
    finally:
        os.remove = real


STEPS = (("ví: tệp ví không ghi được", lambda: fail_replace(W), "ví", OLD), ("ví: sổ ví không ghi được", lambda: fail_replace(L), "ví", OLD),
         ("ví: sổ ví không đọc được", lambda: fail_read(L), "ví", OLD),
         ("bảng gán: không ghi được", lambda: fail_replace(D), "bảng gán", NEW), ("bảng gán: không đọc được", lambda: fail_read(D), "bảng gán", NEW),
         ("nhóm: không ghi được", lambda: fail_replace(G), "nhóm", NEW), ("xoá dấu: không xoá được", no_remove, "dấu", NEW))


def broken(ctx):
    """Nạp xong thì lỗi bắt đầu. Trả (kết quả, khối lỗi đang mở)."""
    held = []

    def go(port, name):
        BOARDS[port] = name
        c = ctx(); c.__enter__(); held.append(c)
        return {"ok": True, "name": name, "log": "✓ Nạp xong."}
    HOW["flash"] = go
    r = flash()
    HOW["flash"] = None
    getattr(store, "_BUSY", {}).clear()
    return r, held


def resume_tests():
    print("\n== 4. Nạp xong mà một bước chuyển dữ liệu hỏng → báo rõ, chặn cả hai tên, làm tiếp được ==")
    for what, ctx, step, at in STEPS:
        for again in ("chốt chặn", "mở lại app"):
            seed()
            r, held = broken(ctx)
            try:
                mark, total = load(R), sum(sum(v) for v in state()["sổ"].values())
                ok(r["ok"] is False and "ĐÃ mang tên mới" in r["log"] and "CHƯA chuyển xong" in r["log"] and step in r["log"] and "«%s»" % at in r["log"]
                   and mark and (mark["old"], mark["new"]) == (OLD, NEW) and total == 130000, "%s → ok False, nêu bước + ví đang ở đâu, còn dấu" % what, (r, state()))
                if again == "mở lại app":
                    reopen(); boot()
                    gui.MGR.board_map = {NEW: P1, OTHER: P2}
                leak = gates(key=("đổi tên", D) if "bảng gán: không đọc" in what else "đổi tên")
                ok(not leak and load(R), "…%s: cả hai tên bị chặn ở mọi cổng, còn dấu" % again, leak)
                if what != "bảng gán: không đọc được":            # (bảng gán không đọc được thì máy nào cũng bị chặn, vì lý do khác)
                    ok(control.AppHost(gui.MGR, gui.RUNNER, A, gui.CLAIMS).acquire(OTHER) is None, "…máy khác vẫn điều khiển được")
                gui.CLAIMS.held.clear()
            finally:
                for c in held:
                    c.__exit__(None, None, None)
            getattr(store, "_BUSY", {}).clear()
            if again == "mở lại app":
                reopen(); boot()
            else:
                got = A.set_udid(NEW, "udid-1")
                ok(got["ok"] is True, "…hết lỗi: lệnh kế tiếp tự hoàn tất rồi làm luôn", got)
            ok(moved(), "…%s: hoàn tất đúng, sổ không nhân đôi / mất dòng" % again, state())
    # dấu «board đã mang tên mới» không ghi được → chưa chuyển gì; hỏi lại board rồi làm tiếp
    seed()
    r, held = broken(lambda: fail_replace(R))
    try:
        ok(r["ok"] is False and dict(state(), dấu=None) == STAY and load(R), "không ghi được «đã nạp xong» → chưa chuyển gì, còn dấu", (r, state()))
        gui.MGR.board_map = {NEW: P1, OTHER: P2}
        ok(not gates(), "…vẫn chặn cả hai tên")
    finally:
        for c in held:
            c.__exit__(None, None, None)
    ok(A.set_udid(NEW, "udid-1")["ok"] is True and moved(), "…ghi được trở lại: hỏi board (tên mới) rồi hoàn tất", state())


def crash_tests():
    print("\n== 5. App tắt giữa chừng rồi mở lại ==")
    mark = lambda **k: put(R, dict({"old": OLD, "new": NEW, "at": 1000.0, "port": P1}, **k))

    def again(**k):
        seed(); mark(**k); reopen()
        boot()
    again(flashed=True)
    ok(moved(), "tắt ngay sau khi nạp xong → mở lại là tự hoàn tất", state())
    # tắt giữa hai lần ghi của bước ví: sổ đã sang tên mới, ví còn ở tên cũ
    seed()
    put(L, raw(L).replace(OLD.encode(), NEW.encode()))
    mark(flashed=True); reopen(); boot()
    ok(moved(), "tắt giữa lúc chuyển ví (sổ đã sang tên mới, ví chưa) → làm nốt, số dư đúng", state())
    seed()
    wallets.rename(OLD, NEW); store.rename_device(OLD, NEW)
    mark(flashed=True); reopen(); boot()
    ok(moved(), "tắt giữa bước bảng gán và nhóm → làm nốt phần còn lại", state())
    again()
    ok(state()["dấu"] and dict(state(), dấu=None) == STAY, "tắt giữa lúc NẠP (chưa rõ board mang tên nào) → lúc mở app chưa làm gì, còn dấu", state())
    got = A.set_udid(OLD, "udid-1")
    ok(got["ok"] is True and state() == STAY, "…board trả lời tên cũ → bỏ dấu, dữ liệu nguyên, dùng lại được ngay", (got, state()))
    again(); BOARDS[P1] = NEW
    got = A.set_udid(NEW, "udid-1")
    ok(got["ok"] is True and moved(), "…board trả lời tên mới → hoàn tất", (got, state()))
    again(); BOARDS.pop(P1)
    leak = gates()
    ok(not leak and dict(state(), dấu=None) == STAY and load(R), "…board không cắm → vẫn chặn cả hai tên, không đoán", (leak, state()))
    why = A.set_udid(NEW, "udid-1")["error"]
    ok("Quét lại" in why and "nạp lại" in why, "…lời báo nêu cách gỡ", why)
    BOARDS[P1] = ""                                     # board hỏng firmware vì nạp dở: phải nạp lại được
    r = flash(P1, "iPhoneFarm-08")
    ok(r["ok"] is False and not FLASHED, "…board im: nạp một tên THỨ BA → từ chối (dấu chỉ nhớ một lần đổi tên)", (r, FLASHED))
    r = flash(P1, NEW)
    ok(r["ok"] is True and moved(), "…board im: nạp lại tên mới → được, dữ liệu chuyển theo", (r, state()))
    again(); BOARDS[P1] = ""
    r = flash(P1, OLD)
    ok(r["ok"] is True and state() == STAY, "…board im: nạp lại tên cũ → được, bỏ dấu, dữ liệu nguyên", (r, state()))


def marker_tests():
    print("\n== 6. Tệp dấu hỏng / bị giữ; máy khác; dọn dữ liệu ==")
    for what, data in (("hỏng", b'{"old": "iPho'), ("sai dạng", {"old": OLD}), ("rỗng", b"")):
        seed(); put(R, data); reopen(); boot()
        gui.MGR.board_map = {OLD: P1, OTHER: P2}
        leak = gates((OLD, NEW, OTHER), key=R)
        ok(not leak and raw(R) == (data if isinstance(data, bytes) else json.dumps(data).encode()) and dict(state_no_mark(), dấu=None) == STAY,
           "tệp dấu %s → không biết máy nào đang đổi tên dở → chặn mọi tên, không đụng tệp" % what, leak)
        why = A.set_udid(OTHER, "u")["error"]
        ok(R in why and "app/data" in why and "chuyển tệp" in why, "…lời báo nêu tệp nào, làm gì", why)
        os.remove(p(R))
        ok(A.set_udid(OTHER, "udid-2")["ok"] is True, "…người vận hành dời tệp đi → dùng lại ngay, không phải mở lại app")
    seed(); put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1, "flashed": True})
    with fail_read(R):
        leak = gates((OLD, NEW, OTHER), key=R)
    ok(not leak and dict(state(), dấu=None) == STAY, "tệp dấu đang bị giữ → chặn", leak)
    # lần đổi tên / nạp khác khi còn dấu
    seed(); put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1}); BOARDS.pop(P1)
    r = flash(P2, "iPhoneFarm-08")
    ok(r["ok"] is False and not FLASHED and load(R)["old"] == OLD, "còn dấu: đổi tên board KHÁC → từ chối, không ghi đè dấu", (r, load(R)))
    r = flash(P2, OTHER)
    ok(r["ok"] is True and FLASHED == [(P2, OTHER)] and load(R), "…nạp lại CÙNG tên cho board không liên quan → được", (r, FLASHED))
    gui.MGR.board_map = {OTHER: P2}
    BOARDS[P1] = ""
    FLASHED.clear()
    r = A.esp_erase(P1)
    ok(r["ok"] is False and not FLASHED and "đổi tên" in r["log"], "…xoá firmware board chưa rõ tên → từ chối", (r, FLASHED))
    ok(A.esp_erase(P2)["ok"] is True, "…xoá firmware board không liên quan → được")
    seed(); put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1, "flashed": True})
    old = time.time() - 90000
    os.utime(p(R), (old, old))
    keys = ["debug", "backups", "obsolete", "history"]
    cleanup.run(keys, [OLD, OTHER])
    ok(load(R), "«Dọn dữ liệu cũ» không đụng tệp dấu")


def state_no_mark():
    data = raw(R)
    os.remove(p(R))
    try:
        return state()
    finally:
        put(R, data)


def flash_error_tests():
    print("\n== 7. Lệnh nạp báo lỗi sau khi đã ghi dấu ==")

    def run(named, res=None, exc=None):
        seed()

        def go(port, name):
            BOARDS[port] = name if named == "mới" else OLD if named == "cũ" else ""
            if exc:
                raise exc
            return res or {"ok": False, "log": "Lỗi nạp: giả"}
        HOW["flash"] = go
        r = flash()
        HOW["flash"] = None
        return r
    r = run("cũ")
    ok(r["ok"] is False and "Lỗi nạp: giả" in r["log"] and state() == STAY, "board vẫn tên cũ → bỏ dấu, dữ liệu nguyên, không kẹt", (r, state()))
    ok(gui.RUNNER.data_trouble(OLD) is None and A.set_udid(OLD, "udid-1")["ok"] is True, "…máy tên cũ dùng lại được ngay")
    r = run("mới")
    ok(moved() and r["ok"] is True and r.get("name") == NEW, "board đã mang tên mới dù lệnh nạp báo lỗi → chuyển dữ liệu", (r, state()))
    r = run("im")
    ok(r["ok"] is False and load(R) and dict(state(), dấu=None) == STAY and not gates(), "board im → GIỮ dấu, chặn cả hai tên", (r, state()))
    BOARDS[P1] = NEW
    ok(A.set_udid(NEW, "udid-1")["ok"] is True and moved(), "…board trả lời muộn (tên mới) → tự hoàn tất", state())
    r = run("cũ", exc=RuntimeError("esptool giả hỏng"))
    ok(r["ok"] is False and "esptool giả hỏng" in r["log"] and state() == STAY, "lệnh nạp NÉM lỗi → xử lý như báo lỗi", (r, state()))


def during_tests():
    print("\n== 8. Trong lúc đang nạp: không ai dùng tên cũ / tên mới, không ai dựng ví ở tên mới ==")
    seed()
    seen = {}

    def go(port, name):
        seen["dấu"] = load(R)
        seen["chạy"] = [start(OLD), start(NEW)]
        seen["gán"] = [A.set_udid(OLD, "u")["ok"], A.set_udid(NEW, "u")["ok"]]
        try:
            wallets.save(NEW, "c@example.com", "JPY"); seen["ví"] = "khai được"
        except wallets.WalletError:
            seen["ví"] = "từ chối"
        cfg = {"apple_account": "c@example.com", "currency": "JPY", "rev": 1, "balance_rev": 1, "balance": 7000}
        seen["web"] = wallets.apply_config([dict(cfg, device=NEW), dict(cfg, device="iPhoneFarm-04")])["applied"], (load(W) or {})["wallets"].keys() & {NEW}
        BOARDS[port] = name
        return {"ok": True, "name": name, "log": ""}
    HOW["flash"] = go
    r = flash()
    wallets.remove("iPhoneFarm-04")
    st = state()
    ok(seen["dấu"] and (seen["dấu"]["old"], seen["dấu"]["new"]) == (OLD, NEW), "dấu đã nằm trên đĩa TRƯỚC lệnh nạp", seen)
    ok(seen["chạy"] == [False, False] and seen["gán"] == [False, False], "không chạy / gán được cả hai tên", seen)
    ok(seen["ví"] == "từ chối" and seen["web"] == (1, set()), "khai ví tay / ví web gửi về cho tên đang đổi → hoãn; máy khác vẫn áp", seen)
    ok(r["ok"] is True and st["sổ"][NEW] == [100000, -20000] and st["ví"] == [OTHER, NEW] and st["dấu"] is None, "…rồi chuyển đúng", (r, st))
    # như ngoài thực tế: nạp ở MỘT luồng, các lệnh khác tới từ luồng khác giữa lúc nạp
    seed()
    inside, go_on, got, asked = threading.Event(), threading.Event(), [], []

    def slow(port, name):
        inside.set()
        go_on.wait(60)
        BOARDS[port] = name
        return {"ok": True, "name": name, "log": ""}
    HOW["flash"] = slow
    t = threading.Thread(target=lambda: got.append(flash()), daemon=True)
    t.start()
    inside.wait(30)
    real_probe, gui.esp.probe = gui.esp.probe, lambda port, *a: asked.append(port) or fake_probe(port)
    host = control.AppHost(gui.MGR, gui.RUNNER, A, gui.CLAIMS)
    leak = [n for n in (OLD, NEW) if start(n) or A.set_udid(n, "u")["ok"] or A.probe_match(n)["ok"] or A.delete_device(n)["ok"] or not host.acquire(n)]
    mark = load(R)
    gui.esp.probe = real_probe
    go_on.set()
    t.join(60)
    ok(not leak and not asked and mark and not mark["flashed"], "luồng khác, giữa lúc nạp: từ chối cả hai tên, không hỏi chen vào board, dấu nguyên", (leak, asked, mark))
    ok(got and got[0]["ok"] is True and moved(), "…nạp xong thì chuyển đủ", (got, state()))
    # tiến trình khác của tool hỏi board ngay trước lúc nạp (còn tên cũ) nên đã bỏ dấu → nạp xong vẫn chuyển dữ liệu
    seed()
    HOW["flash"] = lambda port, name: os.path.exists(p(R)) and os.remove(p(R)) or BOARDS.update({port: name}) or {"ok": True, "name": name, "log": ""}
    r = flash()
    ok(r["ok"] is True and moved(), "dấu bị tiến trình khác bỏ giữa lúc nạp → vẫn chuyển đủ", (r, state()))
    seed()
    HOW["flash"] = lambda port, name: os.remove(p(R)) or BOARDS.update({port: ""}) or {"ok": False, "log": "chưa thấy phản hồi"}
    r = flash()
    ok(r["ok"] is False and load(R) and dict(state(), dấu=None) == STAY, "…mà board im sau khi nạp → dấu được ghi lại, vẫn khoá", (r, state()))
    # máy được chạy đúng khe giữa «kiểm» và «ghi dấu» → nhả dấu, chưa nạp
    seed()
    if hasattr(store, "save_rename"):
        real = store.save_rename
        store.save_rename = lambda *a, **k: (gui.CLAIMS.acquire(OLD, "ai"), real(*a, **k))[1]
        try:
            r = flash()
        finally:
            store.save_rename = real
        ok(r["ok"] is False and not FLASHED and raw(R) is None, "máy vừa có người dùng ngay lúc ghi dấu → bỏ dấu, chưa nạp", (r, FLASHED, raw(R)))
    else:
        ok(False, "có dấu đổi tên", "mã hiện tại không có dấu")


def held_money_tests():
    print("\n== 8b. Ví của tên cũ còn tiền TẠM GIỮ → không đổi tên ==")
    hold = lambda i, x: wallets.apply_events([{"id": i, "device": OLD, "job": "8", "kind": "hold" if "hold" in wallets.EVENT_KINDS else sorted(wallets.EVENT_KINDS)[0],
                                               "currency": "JPY", "d_balance": 0, "d_held": x}])
    seed()
    hold(6, 16000)
    before = snap()
    r = flash()
    ok(wallets.get(OLD)["held"] == 16000 and r["ok"] is False and not FLASHED and snap() == before and "tạm giữ" in r["log"] and "chưa nạp gì" in r["log"].lower(),
       "đang tạm giữ tiền cho đơn chờ đối soát → từ chối TRƯỚC khi nạp, nêu lý do", (r, FLASHED))
    ok(flash(P1, OLD)["ok"] is True, "…nạp lại CÙNG tên thì vẫn được")
    FLASHED.clear()
    hold(7, -16000)
    r = flash()
    ok(r["ok"] is True and state()["ví"] == [OTHER, NEW] and wallets.get(NEW)["held"] == 0, "…admin chốt xong (nhả tạm giữ) → đổi tên được", (r, state()["ví"]))
    # tiền tạm giữ chỉ chặn TRƯỚC khi nạp: board đã mang tên mới rồi thì dữ liệu vẫn phải chuyển nốt
    seed()
    hold(6, 16000)
    put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1, "flashed": True}); reopen(); boot()
    ok(state()["dấu"] is None and state()["ví"] == [OTHER, NEW], "…lần đổi tên đã nạp xong từ trước → vẫn làm nốt, không kẹt", state())


SPARE = "iPhoneFarm-05"          # tên board dự phòng đang mang (cắm ở P1, thay cho board hỏng của máy OLD)


def spare(prep=None, **row):
    """Board của OLD đã hỏng, rút ra; board dự phòng mang tên SPARE cắm vào, đã quét lại. `row`: dòng của SPARE trong danh sách máy (không nêu = không có dòng)."""
    seed()
    if row:
        store.save_devices(load(D) + [dict({"name": SPARE}, **row)])
    BOARDS.update({P1: SPARE})
    gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.last_port = {SPARE: P1, OTHER: P2}, {SPARE: True, OTHER: True}, {OLD: "COM9", SPARE: P1, OTHER: P2}
    if prep:
        prep()
    getattr(store, "_BUSY", {}).clear()
    return snap()


def spare_tests():
    print("\n== 8e. Thay board hỏng bằng board DỰ PHÒNG đang mang tên khác ==")
    marks = []
    HOWTO = lambda port, name: marks.append(load(R)) or BOARDS.update({port: name}) or {"ok": True, "name": name, "log": "✓ Nạp xong."}
    # board dự phòng trống dữ liệu → nạp thẳng
    for what, row in (("chưa có trong danh sách máy", {}), ("dòng chỉ có tên", {"udid": "", "label": ""}), ("dòng chỉ có tên (nhãn = tên, còn cờ viền con trỏ)",
                                                                                                    {"udid": None, "label": SPARE, "pointer_ring": "green"})):
        before = spare(**row)
        closed = []
        gui.MGR.sessions[OLD] = types.SimpleNamespace(close=lambda: closed.append(1))          # phiên mở từ lúc board hỏng còn cắm
        HOW["flash"] = HOWTO
        r = flash(P1, OLD)
        HOW["flash"] = None
        ok(r["ok"] is True and r.get("name") == OLD and FLASHED == [(P1, OLD)] and marks.pop() is None and raw(R) is None, "%s → nạp thẳng một lần, không ghi dấu" % what, (r, FLASHED))
        after = snap()
        ok({k: v for k, v in after.items() if k != D} == {k: v for k, v in before.items() if k != D} and (row or after[D] == before[D])
           and state() == STAY and [d for d in load(D)] == [d for d in json.loads(before[D]) if d["name"] != SPARE],
           "…ví, sổ ví, nhóm của máy nguyên từng byte; bảng gán chỉ mất dòng trơ «%s»" % SPARE, state())
        ok(closed == [1] and not [m for m in (gui.MGR.sessions, gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.last_port) if OLD in m or SPARE in m] and gui.MGR.board_map == {OTHER: P2},
           "…phiên + ánh xạ của board hỏng bị bỏ, máy khác giữ nguyên", (closed, gui.MGR.board_map, gui.MGR.last_port))
        miss = A.esp_missing()
        ok(miss["ok"] and SPARE not in [b["name"] for b in miss["boards"]], "…trang ESP32 không hiện «%s» là board mất" % SPARE, miss)
        ok(gui.RUNNER.data_trouble(OLD) is None and A.set_udid(OLD, "udid-1")["ok"] is True, "…máy dùng được ngay, không bị khoá")
    # máy đích chỉ có ví, không có dòng / không có ví, chỉ có dòng
    spare(lambda: store.delete_device(OLD))
    before = snap()
    ok(flash(P1, OLD)["ok"] is True and snap() == before, "máy đích chỉ có ví → cũng nạp thẳng, không đổi tệp nào")
    seed(wallet=False)
    BOARDS[P1], gui.MGR.board_map, before = SPARE, {SPARE: P1}, snap()
    ok(flash(P1, OLD)["ok"] is True and snap() == before, "máy đích chỉ có iPhone → cũng nạp thẳng, không đổi tệp nào")
    # máy đích đang dừng để xử lý tay (đúng lúc người vận hành thay board)
    spare(lambda: gui.RUNNER.parked.add(OLD))
    ok(flash(P1, OLD)["ok"] is True and gui.RUNNER.is_parked(OLD), "máy đích đang «dừng để xử lý tay» → vẫn thay được board, vẫn đang dừng")
    # nhãn người dùng đặt: không phải dữ liệu của máy, nhưng không tự xoá
    before = spare(udid="", label="Dự phòng tủ 2")
    r = flash(P1, OLD)
    ok(r["ok"] is True and snap() == before and SPARE in r["log"] and "trang Thiết bị" in r["log"], "tên cũ có nhãn riêng → nạp được, KHÔNG tự xoá dòng đó, nhật ký nói cách xoá", r)
    # nạp xong mà không gỡ được dòng trơ → vẫn là nạp thành công, nói rõ
    spare(udid="")
    with fail_replace(D):
        r = flash(P1, OLD)
    ok(r["ok"] is True and "Chưa gỡ được" in r["log"] and raw(R) is None and state()["ví"] == STAY["ví"], "bảng gán bị giữ đúng lúc gỡ dòng trơ → board vẫn là đã nạp xong, nói rõ còn sót gì", r)
    # vừa có người gán iPhone cho tên cũ giữa lúc nạp → không xoá dòng đó
    spare(udid="")
    HOW["flash"] = lambda port, name: store.upsert_device(SPARE, "udid-5") and BOARDS.update({port: name}) or {"ok": True, "name": name, "log": ""}
    r = flash(P1, OLD)
    HOW["flash"] = None
    ok(r["ok"] is True and state()["máy"].get(SPARE) == "udid-5", "tên cũ vừa được gán iPhone giữa lúc nạp → dòng đó còn nguyên", (r, state()["máy"]))

    print("  -- không đủ điều kiện → từ chối, chưa nạp --")

    def refused(what, prep=None, tell="", ctx=None, **row):
        before = spare(prep, **row)
        with (ctx() if ctx else contextlib.nullcontext()):
            r = flash(P1, OLD)
        ok(r["ok"] is False and not FLASHED and snap() == before and BOARDS[P1] == SPARE and tell in r["log"], what, (r, FLASHED))
        return r["log"]
    said = refused("board đã gán iPhone", tell="đã gán iPhone", udid="udid-5")
    ok("Xoá sạch" in said and SPARE in said and OLD in said, "…lời từ chối nêu hai cách gỡ + đúng tên", said)
    refused("board có ví", lambda: wallets.save(SPARE, "s@example.com", "JPY"), "có ví")
    cfg = {"device": SPARE, "apple_account": "s@example.com", "currency": "JPY", "rev": 1}

    def gone():
        wallets.apply_config([cfg]); wallets.remove(SPARE)
    refused("board có ví khai trên web nạp (ví ở tool đã bỏ)", gone, "khai ví trên web nạp")

    def money():
        wallets.save(SPARE, "s@example.com", "JPY"); wallets.topup(SPARE, "70"); wallets.remove(SPARE)
    refused("sổ ví còn tiền dưới tên của board", money, "còn 70 JPY")

    def member():
        store.add_device_to_group(SPARE, "a")
    refused("board nằm trong một nhóm", member, "nhóm «Nhóm a»")
    refused("board đang dừng để xử lý tay", lambda: gui.RUNNER.parked.add(SPARE), "xử lý tay")
    refused("board đang được điều khiển tay", lambda: gui.CLAIMS.acquire(SPARE, "ai"))
    for n, who in ((SPARE, "tên của board"), (OLD, "máy đích")):
        for phase, f in PHASES.items():
            refused("%s còn đơn dở: %s" % (who, phase), lambda n=n, f=f: owe(n, **f))

        def held(n=n):
            gui.RUNNER.workers[n] = {"thread": threading.Thread(), "hold": "đơn R1 cần đối soát", "mode": "api", "udid": None, "port": None}
        refused("%s đang dừng chờ người kiểm tra" % who, held)
    refused("máy đích đang được điều khiển tay", lambda: gui.CLAIMS.acquire(OLD, "ai"))
    real = gui.RUNNER.running_names
    gui.RUNNER.running_names = lambda: [OLD]
    try:
        refused("máy đích đang chạy", tell="đang chạy")
    finally:
        gui.RUNNER.running_names = real
    refused("một board KHÁC đang cắm mang tên máy đích", lambda: gui.MGR.board_map.update({OLD: "COM7"}), "COM7")
    for f in (D, G, W, L):
        refused("%s đang bị giữ" % f, tell=f, ctx=lambda f=f: fail_read(f))
    refused("%s đang bị giữ" % J, lambda: owe(OTHER, phase="claimed"), "không đọc được sổ đơn", ctx=lambda: fail_read(J))
    refused("dấu đổi tên dở của máy đích", lambda: put(R, {"old": OLD, "new": NEW, "at": 1, "port": "COM8"}), "đổi tên")
    # dấu dở của CHÍNH tên board: board trả lời tên nào thì lần đổi tên cũ được làm nốt trước; chưa làm nốt được → từ chối
    def half():
        store.upsert_device("iPhoneFarm-07", "udid-7")
        put(R, {"old": "iPhoneFarm-07", "new": SPARE, "at": 1, "port": P1, "flashed": True})
    refused("dấu đổi tên dở của tên board, chưa làm nốt được", half, "còn dở", ctx=lambda: fail_replace(D))
    spare(half)
    r = flash(P1, OLD)
    ok(r["ok"] is False and not FLASHED and raw(R) is None and state()["máy"].get(SPARE) == "udid-7" and "đã gán iPhone" in r["log"],
       "…làm nốt được: iPhone của tên trước đã sang tên board → board CÓ dữ liệu → từ chối", (r, state()))
    refused("dấu đổi tên hỏng", lambda: put(R, b'{"hong'), R)

    print("  -- lệnh nạp báo lỗi --")
    for what, now, good in (("board vẫn tên cũ", SPARE, False), ("board im", "", False), ("board đã mang tên máy đích", OLD, True)):
        before = spare(udid="")
        HOW["flash"] = lambda port, name: BOARDS.update({port: now}) or {"ok": False, "log": "Lỗi nạp: giả"}
        r = flash(P1, OLD)
        HOW["flash"] = None
        ok(r["ok"] is good and "Lỗi nạp: giả" in r["log"] and raw(R) is None and (snap() == before if not good else state() == STAY) and gui.RUNNER.data_trouble(OLD) is None,
           "%s → %s, không để lại dấu" % (what, "coi là nạp xong" if good else "báo hỏng, dữ liệu nguyên từng byte"), (r, state()))
    # tên mới không phải máy sẵn có → vẫn là đổi tên như cũ, tiền của ví đã bỏ vẫn chặn
    spare(lambda: (wallets.save(NEW, "c@example.com", "JPY"), wallets.topup(NEW, "70"), wallets.remove(NEW)))
    r = flash(P1, NEW)
    ok(r["ok"] is False and not FLASHED and "sổ ví" in r["log"], "tên mới không phải máy sẵn có, chỉ còn tiền của ví đã bỏ → từ chối như cũ", r)
    # board thay vào đúng cổng cũ mà chưa quét lại, phiên của board hỏng còn mở: vẫn phải hỏi thẳng board đang cắm
    seed()
    store.upsert_device(SPARE, "udid-5")
    BOARDS[P1] = SPARE
    gui.MGR.sessions[OLD] = types.SimpleNamespace(close=lambda: None)
    before = snap()
    r = flash(P1, OLD)
    ok(r["ok"] is False and not FLASHED and snap() == before and SPARE in r["log"], "board của máy KHÁC cắm vào cổng cũ, phiên cũ còn mở → không nạp đè lên nó", (r, FLASHED))


def open_session_tests():
    print("\n== 8f. Phiên còn mở trên cổng: đóng rồi hỏi thẳng board ==")
    for what, named in (("nạp lại CÙNG tên", OLD), ("đổi tên", NEW)):
        seed()
        closed = []
        gui.MGR.sessions[OLD] = types.SimpleNamespace(close=lambda: closed.append(1))
        r = flash(P1, named)
        ok(r["ok"] is True and closed == [1] and FLASHED == [(P1, named)] and (state() == STAY if named == OLD else moved()), "%s khi máy đang mở phiên → đóng phiên đúng một lần, nạp như thường" % what,
           (r, closed, state()))


def ui_gate_tests():
    print("\n== 8c. Thử bước / thao tác tay trên giao diện cũng qua chốt «đang đổi tên dở» ==")
    opened = []
    keep = (gui.MGR.session, gui.MGR.hands)
    gui.MGR.session = gui.MGR.hands = lambda n: opened.append(n) or (_ for _ in ()).throw(RuntimeError("không mở máy trong bài thử"))
    calls = (("run_step", lambda n: A.run_step(n, {"type": "home"})), ("test_flow", lambda n: A.test_flow(n, [{"type": "home"}])), ("pointer_fix", A.pointer_fix), ("iphone_setup", A.iphone_setup),
             ("iphone_proxy", A.iphone_proxy), ("board_restart", A.board_restart), ("board_disconnect_bt", A.board_disconnect_bt))
    try:
        seed(); put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1}); BOARDS.pop(P1)          # board không cắm: chưa làm nốt được
        leak = []
        for what, fn in calls:
            for n in (OLD, NEW):
                r = fn(n)
                if r.get("ok") is not False or "đổi tên" not in str(r.get("msg") or r.get("error")).lower():
                    leak.append("%s %s: %s" % (what, n, r))
        ok(not leak and not opened and not gui.CLAIMS.names(), "đang đổi tên dở → mọi thao tác thử / board trên cả hai tên bị từ chối, không mở phiên, không giữ máy lại", (leak, opened, gui.CLAIMS.names()))
        A.run_step(OTHER, {"type": "home"})
        ok(opened == [OTHER], "…máy khác thì được", opened)
        # hết vướng: chính lệnh đó làm nốt rồi chạy
        opened.clear(); BOARDS[P1] = NEW
        A.run_step(NEW, {"type": "home"})
        ok(opened == [NEW] and moved(), "…board trả lời tên mới → lệnh kế tiếp tự hoàn tất rồi làm luôn", (opened, state()))
        # dấu được ghi đúng lúc giao diện vừa giữ được máy → nhả ra, không làm
        seed(); opened.clear()
        real = gui.CLAIMS.acquire
        gui.CLAIMS.acquire = lambda n, who, **k: (real(n, who, **k), store.save_rename(OLD, NEW, P1))[0]
        try:
            r = A.run_step(OLD, {"type": "home"})
        finally:
            gui.CLAIMS.acquire = real
        ok(r["ok"] is False and not opened and not gui.CLAIMS.names(), "dấu đổi tên xuất hiện ngay sau khi giữ máy → thôi, nhả máy", (r, opened, gui.CLAIMS.names()))
    finally:
        gui.MGR.session, gui.MGR.hands = keep


def toast_tests():
    print("\n== 8d. Thông báo nổi: board đã đổi tên mà dữ liệu chưa chuyển xong ≠ «Nạp thất bại» ==")
    r, held = broken(lambda: fail_replace(G)) if not seed() else (None, [])
    for c in held:
        c.__exit__(None, None, None)
    ok(r["ok"] is False and r.get("renamed") == NEW, "kết quả nói rõ board ĐÃ mang tên mới", r)
    seed()
    HOW["flash"] = lambda port, name: BOARDS.update({port: ""}) or {"ok": False, "log": "Lỗi nạp: giả"}
    r2 = flash()
    HOW["flash"] = None
    seed(); owe(OLD, phase="claimed")
    r3 = flash()
    ok(not r2.get("renamed") and not r3.get("renamed"), "board im / chưa nạp gì → không có dấu đó", (r2, r3))
    node = shutil.which("node")
    if not node:
        print("  (bỏ qua phần chạy esp.js: không có lệnh `node`)")
        return
    import nodejs
    from test_ui_controls import function_source, ui_source
    src = ui_source()
    js = function_source(src, "flashFailText") + "\nconsole.log(JSON.stringify(%s.map(flashFailText)));" % json.dumps([r, r2, r3, None])
    out = nodejs.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    said = json.loads(out.stdout) if out.returncode == 0 and out.stdout else None
    ok(said and NEW in said[0] and "chưa chuyển xong" in said[0] and "thất bại" not in said[0] and said[1:] == ["Nạp thất bại"] * 3, "trang ESP32 nói đúng từng trường hợp", said or out.stderr[-300:])
    ok(src.count("toast(flashFailText(r)") == 3 and 'toast("Nạp thất bại"' not in src, "…ở cả ba chỗ nạp của trang")


def delete_tests():
    print("\n== 9. Xoá máy khi còn đơn dở ==")
    for what, f in PHASES.items():
        seed(); owe(OLD, **f)
        r = A.delete_device(OLD)
        ok(r["ok"] is False and OLD in state()["máy"], "%s → từ chối" % what, (r, state()["máy"]))
    seed(); owe(OLD, phase="claimed")
    with fail_read(J):
        r = A.delete_device(OLD)
    ok(r["ok"] is False and OLD in state()["máy"], "không đọc được sổ đơn → từ chối", r)
    seed(); owe(OTHER, phase="claimed")
    r = A.delete_device(OLD)
    ok(r["ok"] is True and OLD not in state()["máy"], "đơn dở của máy KHÁC không cản", r)
    seed(); owe(OLD, phase="finished", delivered=True)
    ok(A.delete_device(OLD)["ok"] is True, "đơn đã báo xong không cản")


def store_tests():
    print("\n== 10. Hàm tầng dưới ==")

    def throws(fn):
        try:
            fn()
            return None
        except Exception as e:
            return e
    seed()
    store.upsert_device(NEW, "udid-9", "Máy chín")
    before = raw(D)
    e = throws(lambda: store.rename_device(OLD, NEW))
    ok(isinstance(e, store.DataError) and raw(D) == before, "rename_device: tên mới đã có dòng → ném, không xoá im", (e, state()["máy"]))
    seed()
    wallets.save(NEW, "c@example.com", "JPY")
    before = raw(W), raw(L)
    e = throws(lambda: wallets.rename(OLD, NEW))
    ok(isinstance(e, wallets.WalletError) and (raw(W), raw(L)) == before, "wallets.rename: tên mới đã có ví → ném, không im", (e, state()["ví"]))
    seed()
    got = [wallets.rename(OLD, NEW), wallets.rename(OLD, NEW), store.rename_device(OLD, NEW) and store.rename_device(OLD, NEW) and None,
           store.rename_in_groups(OLD, NEW), store.rename_in_groups(OLD, NEW)]
    ok(got[:2] == [True, False] and moved(), "gọi lại lần hai không đổi gì thêm", (got, state()))
    for f in (W, L):
        seed()
        with fail_replace(f):
            e = throws(lambda: wallets.rename(OLD, NEW))
        ok(isinstance(e, wallets.WalletError) and state() == STAY and not [n for n in os.listdir(store.DATA_DIR) if n.endswith(".tmp")],
           "wallets.rename: %s không ghi được → ném, ví và sổ vẫn cùng tên cũ" % f, (e, state()))


def stray_row_tests():
    print("\n== 11. Tên MỚI đã có dòng trong danh sách máy lúc còn dấu: không tạo ra được nữa; lỡ có rồi thì gỡ được trong app ==")

    def throws(fn):
        try:
            fn()
            return None
        except Exception as e:
            return e
    seed(); store.save_rename(OLD, NEW, P1)
    before = raw(D)
    es = [throws(lambda n=n: store.upsert_device(n, "udid-9")) for n in (NEW, OLD)]
    ok(all(isinstance(e, store.DataError) and "đổi tên" in str(e).lower() for e in es) and raw(D) == before, "ghi dòng cho hai tên đang đổi dở → tầng lưu trữ từ chối, tệp nguyên byte", es)
    ok(throws(lambda: store.upsert_device(OTHER, "udid-2b")) is None, "…máy khác vẫn ghi được")
    # «gán iPhone» cho tên mới đã qua chốt của giao diện, còn chờ tới lượt ghi, đúng lúc lệnh đổi tên ghi dấu
    seed()
    real, at, go, got = store.upsert_device, threading.Event(), threading.Event(), {}

    def late(*a, **k):
        at.set(); go.wait(20)
        return real(*a, **k)
    store.upsert_device = late
    t = threading.Thread(target=lambda: got.update(A.set_udid(NEW, "udid-9")), daemon=True)
    try:
        t.start(); at.wait(10)

        def during(port, name):
            go.set(); t.join(20)
            BOARDS[port] = name
            return {"ok": True, "name": name, "log": ""}
        HOW["flash"] = during
        r = flash()
    finally:
        store.upsert_device, HOW["flash"] = real, None
    ok(got.get("ok") is False and "đổi tên" in got.get("error", "").lower() and r["ok"] is True and moved(), "gán iPhone cho tên mới chen giữa lúc nạp → bị từ chối, đổi tên xong đủ", (got, r, state()))
    # …hoặc ghi xong đúng khe giữa «kiểm» và «ghi dấu»
    seed()
    mark = store.save_rename
    store.save_rename = lambda *a, **k: (load(R) or store.upsert_device(NEW, "udid-9"), mark(*a, **k))[1]
    try:
        r = flash()
    finally:
        store.save_rename = mark
    ok(r["ok"] is False and not FLASHED and raw(R) is None and state()["máy"][NEW] == "udid-9" and "chưa nạp gì" in r["log"].lower(), "dòng của tên mới xuất hiện ngay trước khi ghi dấu → kiểm lại, chưa nạp, bỏ dấu", (r, FLASHED, state()))

    def stuck(**row):
        seed()
        store.save_devices(load(D) + [dict({"name": NEW}, **row)])
        put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1, "flashed": True}); BOARDS[P1] = NEW
        reopen()
        return boot()
    why = stuck(udid="", label="")
    ok(why is None and moved(), "dấu + dòng TRƠ của tên mới (kẹt từ bản trước) → mở app là tự gỡ dòng trơ rồi làm nốt", (why, state()))
    why = stuck(udid="udid-9", label="Máy chín")
    ok(why and "«%s»" % NEW in why and "xoá" in why.lower() and "trang Thiết bị" in why and state()["máy"][NEW] == "udid-9", "dòng tên mới CÓ iPhone → không tự xoá, lời báo nói xoá dòng nào, ở đâu", why)
    r = A.delete_device(OLD)
    ok(r["ok"] is False and OLD in state()["máy"], "…xoá máy tên cũ vẫn bị chặn", r)
    owe(NEW, phase="claimed")
    r = A.delete_device(NEW)
    ok(r["ok"] is False and NEW in state()["máy"], "…tên mới còn đơn dở → vẫn chưa xoá", r)
    gui.RUNNER.journal.set(NEW, phase="finished", delivered=True)
    before = state()
    for how, on, off in (("đang chạy", lambda: setattr(gui.RUNNER, "running_names", lambda: [NEW]), lambda: gui.RUNNER.__dict__.pop("running_names")),
                         ("đang được điều khiển tay", lambda: gui.CLAIMS.acquire(NEW, "ai"), lambda: gui.CLAIMS.release(NEW, "ai"))):
        on()
        try:
            r = A.delete_device(NEW)
        finally:
            off()
        ok(r["ok"] is False and how in r["error"] and state() == before, "…máy tên mới %s → chưa xoá dòng đó, dấu còn nguyên" % how, (r, state()))
    seen, real_del = [], store.delete_device

    def peek():
        seen.append(gui._RENAMING.acquire(blocking=False))
        if seen[-1]:
            gui._RENAMING.release()

    def watched(n):                                             # một luồng khác hỏi khoá đổi tên đúng lúc dòng sắp bị xoá
        t = threading.Thread(target=peek, daemon=True)
        t.start(); t.join(10)
        return real_del(n)
    store.delete_device = watched
    try:
        r = A.delete_device(NEW)
    finally:
        store.delete_device = real_del
    ok(r["ok"] is True and moved(), "…xoá đúng dòng đó được dù còn dấu → việc đổi tên tự làm nốt", (r, state()))
    ok(seen == [False], "…suốt lúc đó khoá đổi tên được giữ: không lệnh nào chen giữa «xoá dòng» và «làm nốt»", seen)
    note = r.get("note") or ""
    ok("«%s»" % OLD in note and "«%s»" % NEW in note and "đổi tên xong" in note and "ĐỪNG xoá" in note, "…trả lời nói rõ: tên đó giờ là máy thật vừa đổi tên xong, đừng xoá nữa", r)
    # lần xoá thứ hai liền sau = xoá MÁY THẬT: đi qua mọi chốt thường
    for how, on, off in (("đơn dở", lambda: owe(NEW, phase="claimed"), lambda: gui.RUNNER.journal.set(NEW, phase="finished", delivered=True)),
                         ("đang chạy", lambda: setattr(gui.RUNNER, "running_names", lambda: [NEW]), lambda: gui.RUNNER.__dict__.pop("running_names")),
                         ("đang giữ chờ kiểm tra", lambda: gui.RUNNER.workers.update({NEW: {"thread": threading.Thread(), "hold": "đơn R1 cần đối soát", "mode": "api", "udid": "udid-1", "port": P1}}), lambda: gui.RUNNER.workers.clear())):
        on()
        try:
            r = A.delete_device(NEW)
        finally:
            off()
        ok(r["ok"] is False and not r.get("note") and moved(), "xoá lần nữa khi máy thật đó %s → từ chối" % how, (r, state()))
    r = A.delete_device(NEW)
    ok(r["ok"] is True and not r.get("note") and NEW not in state()["máy"], "…máy thật đang rảnh: là một lệnh xoá máy thường (không lời «dòng cũ»)", (r, state()))
    # xoá dòng chắn mà việc đổi tên vẫn chưa xong / hoá ra board vẫn tên cũ → không nói «đã đổi tên xong»
    stuck(udid="udid-9", label="Máy chín")
    with fail_replace(G):
        r = A.delete_device(NEW)
    note = r.get("note") or ""
    ok(r["ok"] is True and "đổi tên xong" not in note and "CHƯA" in note and G in note and raw(R), "xoá dòng cũ xong mà bước chuyển nhóm hỏng → nói còn dở, vì sao", (r, state()))
    seed(); store.save_devices(load(D) + [{"name": NEW, "udid": "udid-9", "label": "Máy chín"}])
    put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1}); reopen()
    real_ask, asks = gui._rename_ask, []
    gui._rename_ask = lambda q: asks.append(1) or (OLD if len(asks) > 1 else None)      # lần hỏi đầu board im, sau khi xoá dòng thì trả lời tên cũ
    try:
        r = A.delete_device(NEW)
    finally:
        gui._rename_ask = real_ask
    note = r.get("note") or ""
    ok(r["ok"] is True and "đổi tên xong" not in note and "vẫn mang tên «%s»" % OLD in note and state() == STAY, "…board hoá ra vẫn mang tên cũ → nói đúng như vậy, dữ liệu nguyên", (r, state()))
    # hai lệnh xoá xen kẽ: lệnh thứ hai chen vào đúng lúc lệnh đầu sắp xoá dòng chắn
    stuck(udid="udid-9", label="Máy chín")
    calls, got, at, go = [], {}, threading.Event(), threading.Event()

    def slow(n):
        calls.append(n)
        if len(calls) == 1:
            at.set(); go.wait(20)
        return real_del(n)
    store.delete_device = slow
    try:
        t = threading.Thread(target=lambda: got.update(A.delete_device(NEW)), daemon=True)
        t.start(); at.wait(20)
        second = A.delete_device(NEW)
        go.set(); t.join(20)
    finally:
        store.delete_device = real_del
    ok(got.get("ok") is True and second["ok"] is False and calls == [NEW] and moved(), "hai lệnh xoá xen kẽ → chỉ MỘT lần xoá dòng chắn, máy thật còn nguyên", (got, second, calls, state()))
    # …lệnh thứ hai đã qua mọi lần kiểm lúc còn dấu, tới lượt nó thì lệnh đầu đã làm xong hết
    stuck(udid="udid-9", label="Máy chín")
    real_gate = gui._rename_gate

    def gate(*names):
        why = real_gate(*names)
        gui._rename_gate = real_gate
        got["đầu"] = A.delete_device(NEW)
        return why
    gui._rename_gate = gate
    try:
        second = A.delete_device(NEW)
    finally:
        gui._rename_gate = real_gate
    ok(got["đầu"]["ok"] is True and second["ok"] is False and moved(), "…chen ở khe giữa «còn dấu» và «xét dòng chắn» → lệnh sau cũng không xoá máy thật", (got, second, state()))
    # bấm Xoá tên mới mà chính lúc đó việc đổi tên vừa làm xong: dòng còn lại là MÁY THẬT vừa chuyển sang
    seed(); put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1}); BOARDS[P1] = NEW
    r = A.delete_device(NEW)
    ok(r["ok"] is False and moved(), "xoá tên mới đúng lúc việc đổi tên vừa làm nốt → không xoá mất máy vừa chuyển sang, mời xem lại", (r, state()))


def lost_marker_tests():
    print("\n== 12. Dấu bị bỏ giữa lúc nạp VÀ không ghi lại được ==")

    def run(named, *faults):
        seed()
        held = []

        def go(port, name):
            os.remove(p(R)); BOARDS[port] = named
            for f in (fail_replace(R),) + tuple(f() for f in faults):
                f.__enter__(); held.append(f)
            return {"ok": bool(named), "name": named, "log": "nạp"}
        HOW["flash"] = go
        r = flash()
        HOW["flash"] = None
        return r, held

    def free(held):
        for f in reversed(held):
            f.__exit__(None, None, None)
        getattr(store, "_BUSY", {}).clear()
    r, held = run(NEW)
    free(held)
    ok(r["ok"] is True and moved(), "→ vẫn chuyển dữ liệu theo cặp tên đang làm, không báo «đã chuyển» suông", (r, state()))
    ok(store.rename_pending() is None and not [n for n in (OLD, NEW) if store.rename_block(n)] and gui.RUNNER.data_trouble(NEW) is None,
       "…làm xong rồi thì dấu trong BỘ NHỚ cũng hết: hai tên hết khoá, máy tên mới chạy được", (store.rename_pending(), gui.RUNNER.data_trouble(NEW)))
    r, held = run(NEW, lambda: fail_replace(D))
    try:
        leak = gates()
        ok(r["ok"] is False and r.get("renamed") == NEW and "CHƯA chuyển xong" in r["log"] and "ĐỪNG tắt app" in r["log"] and not leak, "…một bước chuyển cũng hỏng → báo chưa xong, hai tên vẫn khoá, dặn đừng tắt app", (r, leak))
    finally:
        free(held)
    got = A.set_udid(NEW, "udid-1")
    ok(got["ok"] is True and moved() and store.rename_pending() is None, "…hết lỗi: lệnh kế tiếp tự làm nốt", (got, state()))
    r, held = run("")
    try:
        ok(r["ok"] is False and dict(state(), dấu=None) == STAY and "vẫn mang tên" not in r["log"] and not gates(), "…board im → chưa rõ mang tên nào: vẫn khoá hai tên, không nói «vẫn mang tên cũ»", (r, state()))
    finally:
        free(held)
    BOARDS[P1] = OLD
    ok(A.set_udid(OLD, "udid-1")["ok"] is True and state() == STAY and store.rename_pending() is None, "…board trả lời tên cũ → bỏ khoá (cả dấu trong bộ nhớ), dữ liệu nguyên", (state(), store.rename_pending()))


def blank_board_tests():
    print("\n== 13. Board TRẮNG: không nạp tên của máy đang chạy / của board khác đang cắm ==")
    BLANK = "COM9"

    def blank(name=OLD, prep=None):
        seed(); BOARDS[BLANK] = ""
        if prep:
            prep()
        return A.esp_flash(BLANK, name)
    r = blank("iPhoneFarm-33")
    ok(r["ok"] is True and FLASHED == [(BLANK, "iPhoneFarm-33")], "đối chứng: tên chưa ai dùng → nạp được", r)
    real = gui.RUNNER.running_names
    gui.RUNNER.running_names = lambda: [OLD]
    try:
        r = blank(prep=lambda: gui.MGR.board_map.pop(OLD))
    finally:
        gui.RUNNER.running_names = real
    ok(r["ok"] is False and not FLASHED and "đang chạy" in r["log"], "tên của máy ĐANG CHẠY → chưa nạp", (r, FLASHED))
    r = blank(prep=lambda: gui.CLAIMS.acquire(OLD, "ai"))
    ok(r["ok"] is False and not FLASHED, "tên của máy đang được điều khiển tay → chưa nạp", (r, FLASHED))
    r = blank()
    ok(r["ok"] is False and not FLASHED and P1 in r["log"] and "hai board" in r["log"], "tên mà board ở cổng khác đang mang → chưa nạp, nêu cổng", (r, FLASHED))
    r = blank(prep=lambda: (gui.MGR.last_port.update(gui.MGR.board_map), gui.MGR.board_map.clear()))
    ok(r["ok"] is False and not FLASHED and P1 in r["log"], "…kể cả khi bảng quét vừa bị xoá để quét lại (hỏi thẳng cổng nhớ lần cuối)", (r, FLASHED))
    r = blank(prep=lambda: (gui.MGR.last_port.update({OLD: P1}), gui.MGR.board_map.pop(OLD), BOARDS.pop(P1)))
    ok(r["ok"] is True and state() == STAY, "board cũ hỏng đã rút → board trắng thay vào được như trước", (r, state()))
    seed(); BOARDS.update({BLANK: "", "COM8": ""})
    r = [A.esp_flash(BLANK, "iPhoneFarm-33"), A.esp_flash("COM8", "iPhoneFarm-33")]
    ok([x["ok"] for x in r] == [True, False] and len(FLASHED) == 1, "hai board trắng nạp liền nhau cùng một tên → board thứ hai bị từ chối", (r, FLASHED))
    r = blank(prep=lambda: (owe(OLD, phase="purchasing"), gui.MGR.board_map.pop(OLD), BOARDS.pop(P1)))
    ok(r["ok"] is False and not FLASHED and "Đã kiểm tra xong" in r["log"] and gui.RUNNER.ack_hold(OLD) is True and A.esp_flash(BLANK, OLD)["ok"] is True,
       "app tắt giữa lúc mua = máy đang giữ → board trắng phải bấm «Đã kiểm tra xong» trước, rồi nạp được", (r, FLASHED))
    r = blank(prep=lambda: (owe(OLD, phase="claimed"), gui.MGR.board_map.pop(OLD), BOARDS.pop(P1)))
    ok(r["ok"] is True, "(đơn dở của máy KHÔNG cản board trắng — đường gỡ có chủ ý khi board hỏng hẳn)", r)


def queue_tests():
    print("\n== 14. Máy chạy lên trong lúc lệnh nạp chờ tới lượt ==")
    seed()
    real, real_run, passed, got = gui.Api._port_guard, gui.RUNNER.running_names, threading.Event(), []

    def guard(self, port):
        why = real(self, port)
        passed.set()
        return why
    gui.Api._port_guard = guard
    gui._RENAMING.acquire()
    t = threading.Thread(target=lambda: got.append(flash(P1, OLD)), daemon=True)
    try:
        t.start(); passed.wait(10)
        gui.RUNNER.running_names = lambda: [OLD]             # qua chốt rồi, đang chờ lượt thì máy bắt đầu chạy
        gui._RENAMING.release()
        t.join(30)
    finally:
        gui.Api._port_guard, gui.RUNNER.running_names = real, real_run
    ok(got and got[0]["ok"] is False and not FLASHED and "đang chạy" in got[0]["log"], "→ hỏi lại ngay trước khi nạp, chưa nạp", (got, FLASHED))
    seed()
    n = []
    gui.Api._port_guard = lambda self, port: n.append(1) and None or ("cổng vừa có người dùng (giả)" if len(n) > 1 else None)
    try:
        r = flash()
    finally:
        gui.Api._port_guard = real
    ok(r["ok"] is False and not FLASHED and raw(R) is None and state() == STAY and "vừa có người dùng" in r["log"], "…lệnh ĐỔI TÊN bị chặn ở lần hỏi lại → bỏ dấu, dữ liệu nguyên", (r, FLASHED, state()))


def presence_tests():
    print("\n== 15. Máy đang đổi tên dở không được báo «rảnh» cho web nạp ==")
    real = gui._ios_udids
    gui._ios_udids = lambda *a: {gui.Runner.canon_udid(u) for u in ("udid-1", "udid-2")}

    def told():
        gui.MGR.ble_map = {OLD: True, OTHER: True}
        devs = gui.presence.build(*gui._presence_facts())[0]["devices"]
        return {d["name"]: (d["status"], d.get("note") or "") for d in devs}
    try:
        seed()
        ok({k: v[0] for k, v in told().items()} == {OLD: "idle", OTHER: "idle"}, "đối chứng: không có dấu → cả hai máy rảnh", told())
        put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1})
        got = told()
        ok(got[OLD][0] == "hold" and "đổi tên" in got[OLD][1] and got[OTHER][0] == "idle", "còn dấu → máy liên quan là «giữ» kèm lý do, máy khác vẫn rảnh", got)
        put(R, b"{hong")
        got = told()
        ok({v[0] for v in got.values()} == {"hold"}, "dấu hỏng → không máy nào chạy được nên không máy nào báo rảnh", got)
    finally:
        gui._ios_udids = real


def words_tests():
    print("\n== 16. Lời báo đúng với việc người vận hành làm được; nhật ký của app không đẻ ra máy ma ==")
    spare(lambda: owe(OLD, phase="claimed"))
    r = flash(P1, OLD)
    ok(r["ok"] is False and "web nạp" in r["log"] and "Xoá sạch" in r["log"] and "Chạy lại kịch bản" not in r["log"], "thay board hỏng mà máy còn đơn dở → không bảo «Chạy lại» trên board đã hỏng; nêu đối soát ở web + đường «Xoá sạch»", r["log"])
    spare(lambda: gui.RUNNER.workers.update({OLD: {"thread": threading.Thread(), "hold": "đơn R1 cần đối soát", "mode": "api", "udid": None, "port": None}}))
    r = flash(P1, OLD)
    ok(r["ok"] is False and "Đã kiểm tra xong" in r["log"], "…máy chỉ đang dừng chờ kiểm tra → nói bấm «Đã kiểm tra xong»", r["log"])
    seed(); store.upsert_device(NEW, "")
    r = flash()
    ok(r["ok"] is False and "chưa gán iPhone" in r["log"] and "(đã gán iPhone)" not in r["log"], "tên mới chỉ là dòng trơ → không nói «đã gán iPhone»", r["log"])
    named = []
    keep = gui.RUNNER.history
    gui.RUNNER.history = types.SimpleNamespace(tracker=lambda n: named.append(n))
    try:
        seed(); put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1}); reopen()
        n0 = len(gui.RUNNER.logs)
        why = boot()
        said = [e["text"] for e in list(gui.RUNNER.logs)[n0:]]
    finally:
        gui.RUNNER.history = keep
    ok(why and why in said and not named, "lời cảnh báo lúc mở app có trong nhật ký mà không mở lịch sử cho «máy» nào", (named, said))


def order_tests():
    print("\n== 17. Thứ tự và lần hỏi lại (các đột biến từng sống sót) ==")
    # ví TRƯỚC, bảng gán SAU: bước ví hỏng thì tên mới chưa có iPhone → không bao giờ có máy chạy được mà ví còn ở tên kia
    seed()
    r, held = broken(lambda: fail_replace(W))
    try:
        ok(r["ok"] is False and state()["máy"] == STAY["máy"] and state()["nhóm"] == STAY["nhóm"], "bước ví hỏng → bảng gán + nhóm chưa chuyển", state())
    finally:
        for c in held:
            c.__exit__(None, None, None)
    # AI / dòng lệnh: dấu xuất hiện ngay sau khi giữ được máy
    seed()
    host, real = control.AppHost(gui.MGR, gui.RUNNER, A, gui.CLAIMS), gui.CLAIMS.acquire
    gui.CLAIMS.acquire = lambda n, who, **k: (real(n, who, **k), store.save_rename(OLD, NEW, P1))[0]
    try:
        why = host.acquire(OLD)
    finally:
        gui.CLAIMS.acquire = real
    ok(why and "đổi tên" in why.lower() and not gui.CLAIMS.names(), "AI: dấu đổi tên xuất hiện ngay sau khi giữ máy → thôi, nhả máy", (why, gui.CLAIMS.names()))
    # khung «Xử lý tay»: máy ĐANG có đơn treo (điều kiện duy nhất để khung này mở được) + đang đổi tên dở
    keep = gui.MGR.session, gui.MGR.hands
    gui.MGR.session = gui.MGR.hands = never
    try:
        seed()
        owe(OLD, phase="holding", hold={"job": "7", "step": "x", "steps": ["x"], "udid": "udid-1", "port": P1})
        m = gui._ManualHold(OLD)
        ok(m.__enter__() is None, "đối chứng: có đơn treo, không đổi tên → khung «Xử lý tay» mở được", m.why)
        m.__exit__()
        put(R, {"old": OLD, "new": NEW, "at": 1, "port": P1}); BOARDS.pop(P1)
        why = gui._ManualHold(OLD).__enter__()
        ok(why and "đổi tên" in why.lower() and not gui.CLAIMS.names(), "máy có đơn treo mà đang đổi tên dở → khung «Xử lý tay» từ chối đúng vì đổi tên", (why, gui.CLAIMS.names()))
    finally:
        gui.MGR.session, gui.MGR.hands = keep


def held_file_tests():
    print("\n== 18. Xoá máy khi danh sách máy bị giữ ==")
    for ctx in (fail_read, fail_replace):
        seed()
        try:
            with ctx(D):
                r = A.delete_device(OLD)
        except Exception as e:
            r = {"ok": "NÉM %r" % e}
        ok(r["ok"] is False and D in str(r.get("error")) and TMP0 not in str(r) and OLD in state()["máy"], "%s: trả lời báo, không ném ra giao diện" % ctx.__name__, r)


def main():
    try:
        for fn in (normal_tests, precheck_tests, unknown_name_tests, resume_tests, crash_tests, marker_tests, flash_error_tests, during_tests, held_money_tests, spare_tests, open_session_tests, ui_gate_tests, toast_tests, delete_tests,
                   store_tests, stray_row_tests, lost_marker_tests, blank_board_tests, queue_tests, presence_tests, words_tests, order_tests, held_file_tests):
            try:
                fn()
            except Exception:
                ok(False, "%s dừng giữa chừng" % fn.__name__, traceback.format_exc(limit=4))
    finally:
        reopen()
        shutil.rmtree(TMP0, ignore_errors=True)          # (KHÔNG trả store.DATA_DIR về thư mục thật)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
