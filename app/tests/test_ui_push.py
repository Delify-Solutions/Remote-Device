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


def pusher(on_stall=None, on_resume=None, **kw):
    """Bộ đẩy riêng, hai hàm báo chỉ ghi lại đợt nhận được (không đẩy thêm dòng nhật ký nào vào hàng). → (bộ đẩy, các đợt đứng, các lần hết đứng)"""
    stalls, resumes = [], []

    def note(got, then):
        def fn(ep):
            got.append(ep)
            if then:
                then(ep)
        return fn
    return gui.UiPusher(on_stall=note(stalls, on_stall), on_resume=note(resumes, on_resume), **kw), stalls, resumes


class Losing(Win):
    """Trang khoẻ, nhưng câu trả lời của mọi lệnh «mat…» mất hẳn."""
    def evaluate_js(self, js):
        if js.startswith("mat"):
            threading.Event().wait()
        super().evaluate_js(js)


def episode_tests():
    print("\n== 7. Ranh giới của một đợt đứng ==")
    w = Win(False)
    ui, stalls, resumes = pusher(limit=0.2, retry=0.05, tick=0.01)
    ui.push(w, "a")
    until(lambda: stalls)
    n = w.calls
    ok(until(lambda: w.calls >= n + 2) and len(stalls) == 1 and not resumes and ui.stalled(),
       "hàng rỗng nhưng lệnh cuối còn kẹt: vẫn là đang đứng, không báo hết đứng (qua ít nhất hai lần dò nữa)", (len(stalls), len(resumes), w.calls))
    w.gate.set()
    ok(until(lambda: resumes) and len(stalls) == len(resumes) == 1, "lệnh kẹt được trả lời → báo hết đứng đúng một lần", (len(stalls), len(resumes)))

    # Luồng gửi vừa rảnh, một lệnh vừa vào hàng mà luồng gửi CHƯA kịp lấy: ngoài đời khe này chỉ vài micro-giây nên không thể chờ cho trúng. Vì vậy ở
    # đây — và chỉ ở đây — nhịp canh do bài thử gọi tay (tick rất dài), và giữ khoá `_cv` để luồng gửi chưa lấy được lệnh trong lúc nhịp canh xem.
    w = Win(False)
    ui, stalls, resumes = pusher(limit=0.05, retry=60, tick=3600)
    ui.push(w, "b1")
    until(lambda: w.calls == 1)
    until(lambda: ui._check() or stalls)
    w.gate.set()
    until(lambda: ui._call_at is None)
    w.gate.clear()
    with ui._cv:
        ui.push(w, "b2")
        ui._check()
        early = len(resumes)
    until(lambda: w.calls == 2)
    ui._check()
    ok(len(stalls) == 1 and early == 0 and not resumes, "còn lệnh trong hàng chưa gửi → chưa báo hết đứng", (len(stalls), early, len(resumes)))
    w.gate.set()
    ok(until(lambda: ui._check() or resumes) and w.got == ["b1", "b2"], "gửi hết hàng → báo hết đứng", (w.got, len(resumes)))

    class Busy(Win):
        def evaluate_js(self, js):
            time.sleep(0.02)
            super().evaluate_js(js)
    w = Busy()
    ui, stalls, resumes = pusher(limit=0.8, retry=60, tick=0.02)
    t0 = time.monotonic()
    for i in range(110):
        ui.push(w, i)
    sent = until(lambda: len(w.got) == 110, 20)
    ok(sent and time.monotonic() - t0 > 2 * ui.limit and not stalls, "trang vẫn trả lời đều, hàng bận liên tục lâu hơn ngưỡng → không báo đứng",
       (len(w.got), round(time.monotonic() - t0, 2), len(stalls)))

    w = Win(False)
    ui, stalls, resumes = pusher(limit=0.2, retry=60, tick=0.02, cap=2)
    for turn, extra in ((1, 5), (2, 4)):                    # hàng chứa 2 → đợt 1 bỏ 3 lệnh, đợt 2 bỏ 2 lệnh
        calls = w.calls
        ui.push(w, "c")
        until(lambda: w.calls == calls + 1)
        for _ in range(extra):
            ui.push(w, "c")
        until(lambda: len(stalls) == turn)
        w.gate.set()
        until(lambda: len(resumes) == turn)
        w.gate.clear()
    ok([ep["dropped"] for ep in resumes] == [3, 2] and ui.dropped == 5, "số lệnh đã bỏ tính riêng từng đợt đứng", ([ep["dropped"] for ep in resumes], ui.dropped))

    print("\n== 8. Nhịp thay luồng gửi ==")
    w = Losing()
    ui, stalls, resumes = pusher(limit=60, retry=0.1, tick=0.01)
    want = []
    for i in range(7):
        ui.push(w, "mat%d" % i); ui.push(w, "sau%d" % i)
        want.append("sau%d" % i)
    # đúng: mỗi lần mất chờ 0,1 giây (cả thảy ~0,7); không trả nhịp về ban đầu thì 0,1 + 0,2 + … + 6,4 = 12,7 giây
    ok(until(lambda: w.sent() == want, 7), "trang trả lời được thì lần kẹt sau lại được gỡ nhanh như lần đầu", w.sent())
    w = Win(False)
    ui, stalls, resumes = pusher(limit=60, retry=0.1, tick=0.01)
    ok(ui.RETRY_MAX == 300, "đứng lâu: cách nhau tối đa 5 phút lại dò một lần", ui.RETRY_MAX)
    ui.RETRY_MAX = 0.2                                      # rút ngắn trần cho bài thử
    ui.push(w, "d")
    # đúng: 0,1 + 7 × 0,2 = 1,5 giây; không có trần thì 0,1 + 0,2 + … + 12,8 = 25,5 giây
    ok(until(lambda: w.calls >= 9, 8), "nhịp dò giãn dần nhưng không vượt trần", w.calls)
    ui.close(w); w.gate.set()
    ok(until(lambda: not ui._held), "đóng cửa sổ rồi các luồng kẹt được nhả → không còn tính là đang giữ luồng nào", ui._held)
    w = Win(False)
    ui, stalls, resumes = pusher(limit=60, retry=0.1, tick=0.01)
    ok(ui.HELD_STEP == 40, "cứ 40 luồng bị bỏ mặc thì mọi hạn gấp đôi", ui.HELD_STEP)
    ui.RETRY_MAX, ui.HELD_STEP = 0.1, 3
    ui.push(w, "d")
    time.sleep(2.2)
    # đúng: 3 lần × 0,1 + 3 × 0,2 + 3 × 0,4 = 2,1 giây → ~10 lệnh; không chặn thì 22
    n = w.calls
    ok(n <= 11 and until(lambda: w.calls >= 4 and len(ui._held) == w.calls - 1, 5), "đứng mãi: càng nhiều luồng bị giữ thì dò càng thưa (đếm đúng số luồng đang giữ)", (n, w.calls, ui._held))
    w.gate.set()
    ok(until(lambda: not ui._held and ui._call_at is None), "giao diện trả lời → các luồng bị giữ tự thoát, đếm về 0", ui._held)
    w.gate.clear(); n = w.calls; ui.push(w, "d2")
    ok(until(lambda: w.calls >= n + 3, 1.5), "…đợt đứng sau lại dò nhanh như lần đầu", w.calls - n)
    ui.close(w); w.gate.set()

    # đồng hồ giả, không mở luồng: chạy thẳng _check() suốt mấy ngày đứng
    class Stuck:
        is_alive = staticmethod(lambda: True)
    clock, real_time = [0.0], gui.time
    gui.time = types.SimpleNamespace(monotonic=lambda: clock[0], time=lambda: clock[0])
    try:
        ui, stalls, resumes = gui.UiPusher(), [], []
        ui.on_stall, ui.on_resume, sent = stalls.append, resumes.append, []

        def start(probe=None):
            ui._abandon(); ui._sender = Stuck(); sent.append(clock[0])
        ui._start_sender, ui._sender, ui._window = start, Stuck(), object()

        def run(secs):
            for _ in range(int(secs)):
                clock[0] += 1; ui._check()
        ui._call_at = ui._wait_from = 0.0
        run(86400); day = len(ui._held)
        run(6 * 86400); gaps = [b - a for a, b in zip(sent, sent[1:])]
        ok(100 <= day <= 130 and 390 <= len(ui._held) <= 430, "đứng liền 24 giờ / 7 ngày: giữ ~120 / ~410 luồng", (day, len(ui._held)))
        ok(max(gaps) == ui.WAIT_CAP == 1800, "đứng bao lâu thì vẫn dò lại chậm nhất 30 phút một lần", max(gaps))
        ui._wait_from = ui._call_at = None; ui._delay = ui.retry      # luồng dò được trả lời, các luồng cũ thì mất hẳn (không luồng nào thoát)
        run(1)
        ok(len(stalls) == len(resumes) == 1 and not ui._held, "hết đứng → các luồng mất hẳn của đợt trước thôi tính vào hạn dò", (len(resumes), len(ui._held)))
        ui._call_at = ui._wait_from = clock[0]; n = len(sent); run(16)
        ok(len(sent) == n + 1, "…đợt sau thay luồng ngay sau `retry` giây như lần đầu", len(sent) - n)
        old = ui._gen - 1
        ui._send_loop(old, None)
        ok(old not in ui._held and not ui._held, "luồng bị bỏ mặc sống lại → tự gỡ đúng tên nó", ui._held)
        ui._sender = types.SimpleNamespace(is_alive=lambda: False); ui._abandon()
        ok(not ui._held, "luồng gửi đã chết (hoặc chưa từng mở được) → không tính là đang giữ", ui._held)
        ui._send_loop(1, None)
        ok(not ui._held, "luồng của đợt đã qua sống lại muộn → không làm sai số đếm", ui._held)
    finally:
        gui.time = real_time

    print("\n== 8b. Nhịp sống lúc rảnh ==")
    beat = gui.UiPusher.BEAT
    w = Win()
    ui, stalls, resumes = pusher(limit=0.6, retry=0.2, tick=0.01, beat=0.15)
    ok(gui.UiPusher().beat == 30, "app thật: rảnh 30 giây thì đẩy một nhịp", gui.UiPusher().beat)
    ui.push(w, "a")
    ok(until(lambda: w.got.count(beat) >= 3) and w.got[0] == "a" and w.calls < 60, "rảnh → cứ mỗi khoảng `beat` lại đẩy đúng một nhịp", w.got[:6])
    w.gate.clear()                                          # không ai đẩy gì nữa
    ok(until(lambda: stalls), "cửa sổ đứng lúc không có gì để đẩy → vẫn phát hiện (nhờ nhịp sống)", len(stalls))
    time.sleep(0.5)
    ok(not ui._q, "đang đứng → nhịp sống không dồn vào hàng đợi (hàng đầy là mất dòng nhật ký thật)", list(ui._q)[:3])
    w.gate.set()
    ok(until(lambda: resumes) and len(stalls) == 1, "…sống lại → báo hết đứng", (len(stalls), len(resumes)))
    ui.close(w); time.sleep(0.05); n = w.calls; time.sleep(0.5)
    ok(w.calls == n and not ui._q and ui._idle_at is None, "đóng cửa sổ rồi → không đẩy nhịp sống nữa", (n, w.calls))
    w = Win()
    ui, _, _ = pusher(limit=60, retry=60, tick=0.01, beat=0.6)
    ui.push(w, "a"); until(lambda: w.got == ["a"] and ui._idle_at is not None)
    w.gate.clear(); ui.push(w, "b"); until(lambda: w.calls == 2)
    time.sleep(1.0)
    ok(w.calls == 2 and not ui._q, "một lệnh thật đang kẹt → không xếp nhịp sống sau nó", (w.calls, list(ui._q)[:2]))
    ui.close(w); w.gate.set()

    print("\n== 9. Hàm báo chậm / lỗi, hết luồng, đóng cửa sổ ==")
    for which in ("đứng", "hết đứng"):
        inside, leave = threading.Event(), threading.Event()
        slow = lambda ep: (inside.set(), leave.wait(20))
        w = Win(False)
        ui, stalls, resumes = pusher(limit=0.1, retry=60, tick=0.01, **{"on_stall" if which == "đứng" else "on_resume": slow})
        ui.push(w, "e1")
        until(lambda: stalls)
        if which == "hết đứng":
            w.gate.set()
        came = inside.wait(5)
        done, dt = in_time(lambda: ui.push(w, "e2"), 3)
        ok(came and done and dt < 1, "hàm báo «%s» đang chạy lâu: push vẫn về ngay" % which, (came, done, round(dt, 2)))
        leave.set(); w.gate.set()

    def broken(ep):
        raise ValueError("hàm báo hỏng")
    w = Win(False)
    ui, stalls, resumes = pusher(on_stall=broken, limit=0.1, retry=60, tick=0.01)
    ui.push(w, "f1")
    until(lambda: stalls)
    w.gate.set()                                            # không đẩy thêm lệnh nào: lần đẩy sau sẽ dựng lại luồng canh, che mất lỗi
    ok(until(lambda: resumes) and len(stalls) == 1, "hàm báo ném lỗi: việc canh vẫn chạy tiếp, vẫn báo hết đứng", (len(stalls), len(resumes)))

    real_threading, spent = gui.threading, threading.Event()

    class Thread(threading.Thread):
        def start(self):
            if spent.is_set() and self.name == "ui-push":
                raise RuntimeError("can't start new thread")
            super().start()
    # chỉ thay ở module gui, và chỉ luồng gửi. limit = retry: báo đứng và thay luồng rơi vào CÙNG một nhịp canh
    gui.threading = types.SimpleNamespace(Thread=Thread, Event=threading.Event, Condition=threading.Condition)
    try:
        w = Win(False)
        ui, stalls, resumes = pusher(limit=0.2, retry=0.2, tick=0.01)
        ui.push(w, "g1")
        until(lambda: w.calls == 1)
        ui.push(w, "g2")
        spent.set()
        ok(until(lambda: stalls) and len(stalls) == 1, "máy hết luồng, không thay được luồng gửi: vẫn báo đứng", len(stalls))
        spent.clear(); w.gate.set()
        ok(until(lambda: resumes) and w.sent() == ["g1", "g2"], "mở lại được luồng → gửi tiếp phần còn lại, báo hết đứng", (w.got, len(resumes)))
        ok(until(lambda: not ui._held), "…các lần không mở được luồng không bị tính là luồng đang giữ", ui._held)
    finally:
        gui.threading = real_threading

    class Who(Win):
        def evaluate_js(self, js):
            self.thread = threading.current_thread()
            super().evaluate_js(js)
    w = Who(False)
    ui, stalls, resumes = pusher(limit=60, retry=60, tick=0.01)
    ui.push(w, "h1"); ui.push(w, "h2")
    until(lambda: w.calls == 1)
    ui.close(w); w.gate.set()
    ok(until(lambda: not w.thread.is_alive()) and w.got == ["h1"], "đóng cửa sổ lúc đang kẹt: luồng gửi cũ được nhả thì thoát hẳn, không ở lại chờ lệnh", w.got)


def telegram_tests():
    print("\n== 10. Tin Telegram của hai đợt đứng gần nhau ==")
    sent = []
    tele = notify.Telegram(lambda: {"telegram_token": "1:GIA", "telegram_chat": "1"}, clock=lambda: 1000.0,         # đồng hồ đứng yên: luôn trong hạn bỏ tin trùng
                           opener=lambda req, timeout: sent.append(req) or b'{"ok": true}')                       # không gọi mạng
    use(Win())
    old_alert, off = gui.RUNNER.alert, os.environ.pop("IPF_NO_TELEGRAM")
    results = []
    gui.RUNNER.alert = lambda *a: results.append(tele.notify(*a))
    try:
        t = time.time()
        for since in (t, t + 120, t + 120):
            gui.UI.on_stall({"since": since, "secs": 30.0, "dropped": 0})
        until(lambda: len(sent) == 2)
    finally:
        gui.RUNNER.alert = old_alert
        os.environ["IPF_NO_TELEGRAM"] = off
    ok(results == [True, True, False] and len(sent) == 2, "đợt đứng SAU, trong hạn bỏ tin trùng, vẫn được gửi (cùng một đợt thì không gửi lại)", (results, len(sent)))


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
    ok(status() == "Chưa có máy nào chạy.", "giao diện khoẻ: farm status không thêm chữ nào so với trước khi có câu cảnh báo", status())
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
    ok([i for i, x in enumerate(w.got) if "window.__uiAlive()" in x] == [len(w.got) - 2], "hết đứng → báo cho TRANG đúng một lần (window.__uiAlive), trước dòng nhật ký: các nhịp của trang chạy lại ngay", w.got[5:])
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
    real_guard, guards = gui.menuguard.install, []
    gui.menuguard.install = lambda window, on_error: guards.append((window, on_error))
    hosts = []
    gui.webview = types.SimpleNamespace(create_window=lambda *a, **k: w, start=lambda: gui._push("h1"))
    gui.control.AppServer = lambda host, *a, **k: hosts.append(host) or types.SimpleNamespace(start=lambda p: True, stop=lambda: None, token="")
    gui._start_presence = gui._start_link_watch = lambda: None
    store.get_settings = lambda: {"ai_enabled": False}
    try:
        gui.main([])
    finally:
        gui.webview, gui.control.AppServer, gui._start_presence, gui._start_link_watch, store.get_settings, gui.CONTROL = real_main
        gui.menuguard.install = real_guard
    n = len(gui.RUNNER.logs)
    if len(guards) == 1:
        guards[0][1](OSError("thử: không gắn được"))        # đúng hàm báo mà main() đưa cho bộ chặn phím Alt
    said = list(gui.RUNNER.logs)[n:]
    ok(len(guards) == 1 and guards[0][0] is w and len(said) == 1 and said[0]["kind"] == "bad" and said[0]["name"] == gui.UI_NAME
       and "thử: không gắn được" in said[0]["text"] and "ĐỪNG bấm phím Alt" in said[0]["text"], "main(): gắn bộ chặn phím Alt vào đúng cửa sổ; gắn hỏng → nhật ký ghi lỗi gì + phải tránh gì", (len(guards), said))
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
    episode_tests()
    telegram_tests()

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    sys.stdout.flush()
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
