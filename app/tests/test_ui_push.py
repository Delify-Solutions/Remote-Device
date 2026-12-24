#!/usr/bin/env python3
"""
Kiểm đường ĐẨY CẬP NHẬT LÊN CỬA SỔ (gui._push / gui.UiPusher): giao diện (WebView2) ngừng trả lời thì `evaluate_js` chặn mãi — không luồng làm
việc nào được chờ nó (2026-12-24: luồng nhận đơn đứng im 15 phút ở dòng «Bắt đầu nhận đơn…»).
  • cửa sổ chặn vĩnh viễn: _push về ngay, hàng đợi có giới hạn, đếm số lệnh bỏ; nhật ký bộ chạy, quét board và cả một đơn (web nạp giả) vẫn chạy;
  • cửa sổ khoẻ: đủ, đúng thứ tự; lỗi JS không lan ra, luồng gửi không chết;
  • cửa sổ chặn rồi nhả: gửi tiếp phần còn lại; báo «đứng» rồi «hết đứng», một lần mỗi đợt; `farm status` thấy được;
  • mất hẳn câu trả lời của một lệnh: các lệnh sau vẫn đi;  • đóng cửa sổ lúc đang kẹt: không lỗi, không treo, không báo.

    ./.venv/bin/python app/tests/test_ui_push.py
"""
from __future__ import annotations
import os, subprocess, sys, tempfile, threading, time, types

os.environ["IPF_NO_TELEGRAM"] = "1"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
if "webview" not in sys.modules:                       # không cần cửa sổ thật
    sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
import gui, history, control, notify, store

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def until(cond, secs=5.0):
    end = time.monotonic() + secs
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return bool(cond())


class Win:
    """Cửa sổ giả. `gate` đóng = giao diện đứng: evaluate_js không trả về cho tới khi mở."""
    def __init__(self, open_=True):
        self.got, self.calls, self.gate = [], 0, threading.Event()
        if open_:
            self.gate.set()

    def evaluate_js(self, js):
        self.calls += 1
        self.gate.wait()
        self.got.append(js)

    def sent(self):
        return [x for x in self.got if x != gui.UiPusher.PROBE]


def in_time(fn, secs=5.0):
    """Chạy fn ở luồng riêng (bản hỏng sẽ treo — bài thử thì không được treo theo). → (xong trong hạn?, số giây)"""
    t0 = time.monotonic()
    th = threading.Thread(target=fn, daemon=True)
    th.start(); th.join(secs)
    return not th.is_alive(), time.monotonic() - t0


def use(win, **kw):
    """Gắn cửa sổ giả + bộ đẩy mới (cùng hai hàm báo mà gui gắn thật) vào gui."""
    gui.UI.close(gui.WINDOW)                                # cửa sổ của phần trước còn kẹt thì không được báo «đứng» sang phần sau
    gui.WINDOW = win
    gui.UI =gui.UiPusher(on_stall=gui._ui_stalled, on_resume=gui._ui_resumed, **kw)
    return gui.UI


def main():
    tmp = tempfile.mkdtemp(prefix="ui-push-")
    store.DATA_DIR = tmp
    gui.HISTORY = gui.RUNNER.history = history.History(None)      # không ghi lịch sử vào dữ liệu thật
    alerts = []
    gui.RUNNER.alert = lambda *a: alerts.append(a)
    real_ui = gui.UI
    ok(real_ui.on_stall is gui._ui_stalled and real_ui.on_resume is gui._ui_resumed and (real_ui.limit, real_ui.retry, real_ui.cap) == (30.0, 15.0, 1000),
       "bộ đẩy thật của app: báo đứng sau 30 giây, giới hạn 1000 lệnh, có gắn hai hàm báo")

    print("\n== 1. Cửa sổ chặn vĩnh viễn ==")
    w = Win(False)
    ui = use(w)
    done, dt = in_time(lambda: gui._push("a0"))
    ok(done and dt < 0.5, "_push về ngay", dt)
    until(lambda: w.calls == 1)
    before = threading.active_count()
    done, dt = in_time(lambda: [gui._push("a%d" % i) for i in range(1, 10001)], 20)
    ok(done and dt < 5, "gọi 10.000 lần không chặn", dt)
    ok(len(ui._q) == ui.cap and ui.dropped == 10000 - ui.cap and threading.active_count() <= before,
       "hàng đợi dừng ở giới hạn, đếm đúng số lệnh bỏ, không sinh thêm luồng", (len(ui._q), ui.dropped, before, threading.active_count()))
    done, dt = in_time(lambda: gui.RUNNER._log("may-thu", "một dòng nhật ký"))
    ok(done and dt < 0.5 and gui.RUNNER.logs[-1]["text"] == "một dòng nhật ký" and "một dòng nhật ký" in gui.json.loads(ui._q[-1][1].split("__runLog(")[1][:-1])["text"],
       "Runner._log qua đúng on_log của gui: về ngay, dòng vẫn vào nhật ký + hàng đợi", (done, dt))
    w.gate.set()
    ok(until(lambda: len(w.got) == 1 + ui.cap) and w.got[0] == "a0" and w.got[1:-1] == ["a%d" % i for i in range(10002 - ui.cap, 10001)],
       "đầy thì bỏ lệnh CŨ NHẤT: nhả ra thì nhận đúng các lệnh mới nhất, đúng thứ tự", (len(w.got), w.got[:3]))

    print("\n== 2. Giao diện đứng: quét board và nhận đơn vẫn chạy ==")
    w = Win(False)
    use(w)
    real = (gui.esp.list_boards, gui.esp.probe, gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.sessions)
    gui.esp.list_boards = lambda: [{"port": "COM-THU"}]
    gui.esp.probe = lambda port, timeout=3.0: {"flashed": True, "name": "may-thu", "ble": True}
    gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.sessions = {}, {}, {}
    try:
        gui.Api().esp_scan()
        ok(until(gui.MGR.scan_idle.is_set, 3), "quét board xong hẳn (không kẹt cờ «đang quét» — kẹt thì tool thôi báo web nạp)")
    finally:
        gui.esp.list_boards, gui.esp.probe, gui.MGR.board_map, gui.MGR.ble_map, gui.MGR.sessions = real
        gui.MGR.scan_idle.set()
    import test_api_mode as T
    shop = T.make_shop()
    rig = T.Rig(shop, T.FakeGame(T.accounts()))
    rig.runner.on_log = gui.RUNNER.on_log
    try:
        rig.start()
        ok(until(lambda: rig.status().get("status") == "Chờ đơn", 40) and any("Bắt đầu nhận đơn" in e["text"] for e in rig.runner.logs),
           "vòng nhận đơn qua được lời «Bắt đầu nhận đơn…», tới «Chờ đơn»", rig.status())
        j = shop.create_order("T-UI", "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])
        job = shop.wait_job(j, ("done", "failed", "review"), 20)
        ok(job["status"] == "done" and rig.game.purchases == [("a@test.vn", "coin_1050")] and w.got == [],
           "cả một đơn (web nạp giả) chạy trọn, mua đúng 1 lần, trong lúc giao diện không trả lời lệnh nào", (job["status"], job.get("message"), w.got))
    finally:
        rig.runner.stop_all(force=True)
        T.wait_until(lambda: not rig.running(), 5)
        shop.close()

    print("\n== 3. Cửa sổ khoẻ, lỗi JS ==")
    w = Win()
    ui = use(w)
    for i in range(500):
        gui._push("k%d" % i)
    ok(until(lambda: len(w.got) == 500) and w.got == ["k%d" % i for i in range(500)] and ui.dropped == 0, "mọi lần đẩy tới nơi, đúng thứ tự, không bỏ lần nào", len(w.got))
    t0 = time.monotonic(); gui._push("nhanh")
    ok(until(lambda: w.got[-1] == "nhanh", 1) and time.monotonic() - t0 < 0.3, "không trễ thấy được", time.monotonic() - t0)

    class Bad(Win):
        def evaluate_js(self, js):
            if js.startswith("loi"):
                raise RuntimeError("lỗi JS")
            super().evaluate_js(js)
    w = Bad()
    ui = use(w)
    raised = None
    try:
        for js in ("loi1", "x1", "loi2", "x2"):
            gui._push(js)
    except Exception as e:
        raised = e
    ok(raised is None and until(lambda: w.got == ["x1", "x2"]) and ui._sender.is_alive() and ui._gen == 1, "evaluate_js ném lỗi: không lan ra người gọi, luồng gửi không chết", (raised, w.got))

    print("\n== 4. Chặn rồi nhả: báo một lần mỗi đợt ==")
    host = control.AppHost(gui.MGR, gui.RUNNER, None)
    host.ui_note = gui._ui_note
    status = lambda: control.Control(host).farm_status().content[0]["text"]
    logs = lambda word: [e for e in gui.RUNNER.logs if e["name"] == gui.UI_NAME and word in e["text"]]
    gui.RUNNER.logs.clear(); alerts.clear()
    hist = os.path.join(tmp, "history-thu")
    gui.HISTORY = gui.RUNNER.history = history.History(hist)
    w = Win(False)
    ui = use(w, limit=0.4, retry=10, tick=0.02, cap=5)
    ok("KHÔNG PHẢN HỒI" not in status(), "chưa đứng: farm status không cảnh báo")
    for i in range(8):
        gui._push("c%d" % i)
        if i == 0:
            until(lambda: w.calls == 1)
    ok(ui.stalled() is None and not alerts, "kẹt chưa đủ lâu → chưa báo")
    ok(until(lambda: alerts) and "KHÔNG PHẢN HỒI" in status() and ui.stalled() and ui.stalled()["dropped"] == 3,"kẹt đủ lâu → báo; farm status hiện cảnh báo", (alerts, status()))
    time.sleep(0.6)
    ok(len(alerts) == 1 and len(logs("không phản hồi")) == 1, "một đợt chỉ báo một lần (thông báo + nhật ký)", (len(alerts), len(logs("không phản hồi"))))
    ok(alerts and alerts[0][0] in notify.EVENTS and alerts[0][1] == gui.UI_NAME and "không phản hồi" in alerts[0][2][0], "thông báo thuộc loại mà notify nhận gửi", alerts)
    ok(gui.UI_NAME not in gui.RUNNER.status() and not os.path.exists(hist), "không sinh ra lịch sử của một «máy» không có thật", os.path.exists(hist))
    gui.HISTORY = gui.RUNNER.history = history.History(None)
    w.gate.set()
    ok(until(lambda: logs("phản hồi trở lại")) and "KHÔNG PHẢN HỒI" not in status() and ui.stalled() is None, "nhả ra → ghi nhận hết đứng, farm status hết cảnh báo", status())
    ok(until(lambda: '"kind": "ok"' in w.got[-1]) and w.got[0] == "c0" and w.got[1:5] == ["c4", "c5", "c6", "c7"],
       "các lệnh còn trong hàng được gửi tiếp, đúng thứ tự", w.got)
    ok(len(alerts) == 1 and "đã bỏ 3 " in logs("phản hồi trở lại")[0]["text"], "hết đứng chỉ ghi nhật ký (kèm số lần bỏ), không bắn thông báo", (alerts, logs("phản hồi trở lại")))
    time.sleep(0.1); w.gate.clear()
    gui._push("d1")
    ok(until(lambda: len(alerts) == 2) and len(logs("không phản hồi")) == 2, "đợt đứng SAU lại được báo", len(alerts))
    w.gate.set()
    until(lambda: len(logs("phản hồi trở lại")) == 2)       # xong hẳn đợt này rồi mới đổi cửa sổ

    print("\n== 5. Mất hẳn câu trả lời của một lệnh ==")
    class Lost(Win):
        def evaluate_js(self, js):
            if js == "mat":
                threading.Event().wait()                    # trang vẫn khoẻ nhưng lệnh này không bao giờ trả về
            super().evaluate_js(js)
    alerts.clear()
    w = Lost()
    ui = use(w, limit=2, retry=0.2, tick=0.02)
    for js in ("m1", "mat", "m2", "m3"):
        gui._push(js)
    ok(until(lambda: w.sent() == ["m1", "m2", "m3"]), "các lệnh sau vẫn tới, đúng thứ tự", w.got)
    time.sleep(0.1)
    ok(ui.stalled() is None and not alerts and ui._gen == 2, "giao diện vẫn khoẻ → không báo đứng, chỉ thay luồng gửi một lần", (alerts, ui._gen))
    senders = lambda: sum(t.name == "ui-push" for t in threading.enumerate())
    w, n0 = Win(False), senders()
    ui = use(w, limit=0.5, retry=0.1, tick=0.02)
    gui._push("e1")
    time.sleep(1.2)
    ok(len(alerts) == 1 and 2 <= w.calls <= 5, "đứng thật mà hàng đã rỗng: thay luồng không bị tưởng là hết đứng; các lần thay giãn dần", (len(alerts), w.calls))
    w.gate.set()
    ok(until(lambda: ui.stalled() is None) and w.sent().count("e1") == 1, "nhả ra → hết đứng, lệnh từng kẹt không bị gửi lại", w.got)
    ok(until(lambda: senders() == n0 + 1), "các luồng bị thay tự thoát khi được nhả: chỉ còn MỘT luồng gửi (hai luồng cùng gửi là lộn thứ tự)", (n0, senders()))

    class Slow(Win):
        def evaluate_js(self, js):
            time.sleep(0.15)
            raise RuntimeError("Main window failed to start")
    alerts.clear()
    ui = use(Slow(), limit=0.5, retry=0.1, tick=0.02)
    gui._push("f1")
    ok(until(lambda: len(alerts) == 1, 3), "trang không nạp được (mỗi lệnh chờ lâu rồi lỗi) cũng là đứng")
    ui.close(gui.WINDOW)

    print("\n== 6. Đóng cửa sổ, không có cửa sổ, chế độ web ==")
    alerts.clear()
    w = Win(False)
    ui = use(w, limit=0.3, retry=10, tick=0.02)
    gui._push("g1"); gui._push("g2")
    until(lambda: w.calls == 1)
    ui.close(w)
    done, dt = in_time(lambda: gui._push("g3"))
    time.sleep(0.6)
    ok(done and dt < 0.5 and not ui._q and w.calls == 1 and not alerts and ui.stalled() is None, "đóng lúc đang kẹt: lệnh sau bị bỏ êm, không báo đứng", (dt, len(ui._q), w.calls, alerts))
    w.gate.set(); time.sleep(0.05)
    ok(w.got == ["g1"], "luồng cũ được nhả thì tự thoát, không gửi tiếp", w.got)
    w = Win(False)
    ui = use(w)
    real_main = (gui.webview, gui.control.AppServer, gui._start_presence, gui._start_link_watch, store.get_settings, gui.CONTROL)
    hosts = []
    gui.webview = types.SimpleNamespace(create_window=lambda *a, **k: w, start=lambda: gui._push("h1"))
    gui.control.AppServer = lambda host, *a, **k: hosts.append(host) or types.SimpleNamespace(start=lambda p: True, stop=lambda: None, token="")
    gui._start_presence = gui._start_link_watch = lambda: None
    store.get_settings = lambda: {"ai_enabled": False}
    try:
        gui.main([])
    finally:
        gui.webview, gui.control.AppServer, gui._start_presence, gui._start_link_watch, store.get_settings, gui.CONTROL = real_main
    gui._push("h2")
    ok(ui._closed is w and not ui._q and hosts[0].ui_note is gui._ui_note, "main(): cửa sổ đóng thì ngừng đẩy; farm status được gắn câu cảnh báo", (len(ui._q),))
    code = ("import sys,threading,types; sys.path.insert(0, sys.argv[1]); sys.modules['webview'] = types.SimpleNamespace(); import gui; "
            "gui.WINDOW = types.SimpleNamespace(evaluate_js=lambda js: threading.Event().wait()); gui._push('x'); import time; time.sleep(0.2); print('het')")
    try:
        p = subprocess.run([sys.executable, "-c", code, os.path.dirname(HERE)], capture_output=True, text=True, timeout=60)
        out = (p.returncode, p.stdout.strip(), p.stderr[-300:])
    except subprocess.TimeoutExpired:
        out = "tiến trình không thoát"
    ok(out[:2] == (0, "het"), "tiến trình thoát được khi luồng đẩy còn kẹt (daemon)", out)
    ui = use(None)
    gui._push("z")
    ok(not ui._q and ui._sender is None, "chưa có cửa sổ → bỏ qua như cũ")
    w, got = Win(), []
    ui = use(w)
    gui.WEBDEV = types.SimpleNamespace(push=got.append)
    try:
        gui._push("web")
    finally:
        gui.WEBDEV = None
    ok(got == ["web"] and not w.got and ui._sender is None, "chế độ web: đẩy thẳng qua máy chủ web, không đụng cửa sổ", (got, w.got))
    import webdev
    wd = webdev.WebDev(None, tmp, "t" * 40, 0)
    page = webdev.queue.Queue(maxsize=3)                     # một trang đang mở nhưng không đọc gì
    wd._clients.append(page)
    done, dt = in_time(lambda: [wd.push("x") for _ in range(1000)])
    ok(done and dt < 1 and page.qsize() == 3, "WebDev.push không chặn khi trang web không đọc", dt)

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    sys.stdout.flush()
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
