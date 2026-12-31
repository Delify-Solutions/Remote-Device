#!/usr/bin/env python3
"""
Board ESP32 rớt USB rồi lên lại (chập nguồn): handle cổng serial của phiên đã chết hẳn. Máy đang RẢNH trong vòng chờ đơn phải tự đóng handle đó, mở lại đúng
board của mình (cổng cũ hoặc cổng khác) rồi nhận đơn tiếp; đang làm đơn / mua / treo / chờ đối soát thì không được mở lại.

Hands, Runner, JobFlow, gui.Manager THẬT; cổng serial, board, iPhone, web nạp đều giả — không cổng COM nào được mở (serial.Serial.open bị chặn). Đồng hồ GIẢ hoàn
toàn (Clock): giờ chỉ tiến khi test cho tiến và mọi luồng của tool đang nghỉ → kết quả không phụ thuộc máy tính nhanh / chậm, và các mốc giờ (4 / 12 / 15 giây,
3 phút, 10 phút) là hằng số THẬT của tool.

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_usb_reopen.py
"""
from __future__ import annotations
import os, shutil, sys, tempfile, threading, time as real_time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import serial


def _no_real_port(self):
    raise AssertionError("test đụng cổng COM thật")


serial.Serial.open = _no_real_port
sys.modules.setdefault("webview", types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None))

import store
store.DATA_DIR = tempfile.mkdtemp(prefix="usb-reopen-")
import test_api_mode as T
import boardhealth, esp, fake_shop, gui, hands, jobflow, runner, stepexec, usbheal
from hands import Hands

DEAD = "WriteFile failed (PermissionError(13, 'The device does not recognize the command.', None, 22))"
PASS = FAIL = 0
ENDS = ("done", "failed", "review")


def ok(cond, name, ctx=None):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print("  %s %s%s" % ("✓" if cond else "✗", name, "" if cond or ctx is None else "   → %r" % (ctx,)))


class Clock:
    """Đồng hồ giả thay cho mô-đun `time`. Luồng của tool gọi sleep / wait thì nằm chờ tới giờ của nó; luồng chính (bài thử) gọi sleep(x) thì CHO GIỜ TIẾN x giây: nhảy tới
    giờ thức gần nhất, chờ mọi luồng làm xong việc và nghỉ lại, rồi mới nhảy tiếp."""
    def __init__(self):
        self.now, self.cv, self.waits, self.seen = real_time.time(), threading.Condition(), {}, set()

    def time(self): return self.now
    monotonic = perf_counter = time

    def localtime(self, t=None): return real_time.localtime(self.now if t is None else t)
    def strftime(self, fmt, t=None): return real_time.strftime(fmt, t or self.localtime())
    def __getattr__(self, k): return getattr(real_time, k)
    def sleep(self, secs): self.wait(max(0.0, secs))

    def poke(self):
        with self.cv:
            self.cv.notify_all()

    def wait(self, secs, ready=lambda: False):
        me = threading.current_thread()
        with self.cv:
            end = self.now + secs
            if me is not threading.main_thread():
                self.seen.add(me)
                self.waits[me] = (end, ready)
                self.cv.notify_all()
                while not ready() and self.now < end:
                    self.cv.wait(0.05)
                del self.waits[me]
                return ready()
            while True:
                self._settle()
                if ready() or self.now >= end:
                    return ready()
                self._jump(end)

    def _settle(self):
        """(đang giữ cv) chờ mọi luồng đã biết nằm nghỉ (hoặc xong hẳn)."""
        t0 = real_time.monotonic()
        while [t for t in self.seen if t.is_alive() and (t not in self.waits or self.waits[t][0] <= self.now or self.waits[t][1]())]:
            self.cv.wait(0.002)
            if real_time.monotonic() - t0 > 120:
                raise AssertionError("một luồng của tool không nghỉ sau 120 giây thật: %s" % [t.name for t in self.seen if t.is_alive() and t not in self.waits])
        self.seen = {t for t in self.seen if t.is_alive()}

    def _jump(self, end):
        self.now = max(self.now, min([end] + [self.waits[t][0] for t in self.seen]))
        self.cv.notify_all()

    def until(self, cond, secs):
        """Cho giờ tiến từng mốc tới khi `cond()` đúng, tối đa `secs` giây giả."""
        end = self.now + secs
        while True:
            with self.cv:
                self._settle()
            if cond():
                return True
            if self.now >= end:
                return False
            with self.cv:
                self._settle()                              # (`cond` có thể vừa đánh thức một luồng)
                self._jump(end)


time = CLK = Clock()
wait_until = CLK.until


class VEvent(threading.Event):
    def set(self):
        super().set()
        CLK.poke()

    def wait(self, timeout=None):
        return self.is_set() or CLK.wait(float("inf") if timeout is None else timeout, self.is_set)


class VLock:
    """Khoá mà người chờ cũng nằm trên đồng hồ giả (người giữ có thể đang nghỉ giữa lượt mở lại cổng)."""
    def __init__(self): self.k = threading.Lock()
    def locked(self): return self.k.locked()
    def __enter__(self): return self.acquire()
    def __exit__(self, *a): self.release()

    def acquire(self, blocking=True, timeout=-1):
        end = CLK.now + (float("inf") if timeout < 0 else timeout)
        while not self.k.acquire(False):
            if not blocking or CLK.now >= end:
                return False
            CLK.wait(end - CLK.now, lambda: not self.k.locked())
        return True

    def release(self):
        self.k.release()
        CLK.poke()


class VThread(threading.Thread):
    def start(self):
        super().start()
        with CLK.cv:
            CLK.seen.add(self)

    def join(self, timeout=None):
        CLK.wait(float("inf") if timeout is None else timeout, lambda: not self.is_alive())


class Threads:
    """Thay cho mô-đun `threading` của runner / gui."""
    Event, Thread = VEvent, VThread

    def __getattr__(self, k):
        return getattr(threading, k)


class Board:
    """Firmware giả: đúng một dòng trả lời mỗi lệnh, đúng thứ tự. `phone`: FakeHands (iPhone giả) hoặc None."""
    def __init__(self, name, phone=None):
        self.name, self.phone, self.silent, self.got, self.ble_at, self.owed = name, phone, False, [], 0.0, []

    def answer(self, cmd):
        self.got.append(cmd)
        if self.silent:
            return []
        old, self.owed = self.owed, []                     # câu trả lời của lệnh cũ (phiên trước) tới trước
        if cmd == "ping": r = "pong"
        elif cmd == "whoami": r = "NAME " + self.name
        elif time.time() < self.ble_at: r = "OK ble=disconnected" if cmd == "status" else "ERR not-connected"
        elif self.phone is not None: r = self.phone.send(cmd)
        else: r = "OK ble=connected" if cmd == "status" else "OK " + cmd.split(" ")[0]
        return old + [r]


class Bus:
    """Các cổng USB đang cắm: tên cổng → Board. Rút ra thì MỌI handle đang mở của board đó chết vĩnh viễn, cắm lại phải mở handle mới."""
    def __init__(self, **ports):
        self.ports, self.open, self.opens, self.resets, self.clash = dict(ports), {}, [], 0, 0

    def pull(self, port):
        b = self.ports.pop(port, None)
        s = self.open.pop(port, None)
        if s:
            s.dead = True
        return b

    def tried(self, port):
        return sum(p == port for p, _ in self.opens)


BUS = Bus()


class Port:
    """Thay QuietSerial."""
    def __init__(self):
        self.port, self.baudrate, self.timeout, self.dtr, self._rts, self.exclusive = None, 0, 0, False, False, None
        self.is_open, self.dead, self.q, self.board = False, False, b"", None

    rts = property(lambda s: s._rts)

    @rts.setter
    def rts(self, v):
        if v and self.is_open:
            BUS.resets += 1                                 # (DTR=0, RTS=1) = board bị reset
        self._rts = v

    def open(self):
        BUS.opens.append((self.port, time.time()))
        if self.port not in BUS.ports:
            raise serial.SerialException("could not open port %r: FileNotFoundError(2)" % self.port)
        if self.port in BUS.open:
            BUS.clash += 1
            raise serial.SerialException("could not open port %r: PermissionError(13, 'Access is denied.')" % self.port)
        BUS.open[self.port], self.board, self.is_open = self, BUS.ports[self.port], True

    def close(self):
        if BUS.open.get(self.port) is self:
            BUS.open.pop(self.port)
        self.is_open = False

    def _ok(self):
        if not self.is_open:
            raise serial.PortNotOpenError()
        if self.dead:
            raise serial.SerialException(DEAD)

    def write(self, data):
        self._ok()
        for c in data.decode().split("\n"):
            if c:
                self.q += "".join(x + "\n" for x in self.board.answer(c)).encode()

    def flush(self): self._ok()

    def reset_input_buffer(self):
        self._ok()
        self.q = b""

    @property
    def in_waiting(self):
        self._ok()
        return len(self.q)

    def read(self, n=1):
        self._ok()
        if not self.q:
            time.sleep(self.timeout)
        out, self.q = self.q[:n], self.q[n:]
        return out

    def readline(self):
        self._ok()
        if not self.q:
            time.sleep(self.timeout)
        i = self.q.find(b"\n") + 1 or len(self.q)
        out, self.q = self.q[:i], self.q[i:]
        return out


class Nav(T.FakeNav):
    """iPhone giả + bàn tay THẬT (Hands) trên cổng giả."""
    def __init__(self, game, port):
        super().__init__(game)
        self.h = Hands(port)


class Farm:
    """Một máy «fake-NN» có board ở COM5, chạy vòng nhận đơn thật; gui.MGR / gui.RUNNER trỏ vào nó."""
    def __init__(self, **kw):
        global BUS
        self.game = T.FakeGame(T.accounts(), **kw.pop("game", {}))
        self.r = r = T.Rig(SHOP, self.game, **kw)
        self.board = Board(r.name, T.FakeHands(self.game))
        self.bus = BUS = Bus(COM5=self.board)
        r.nav = self.nav = Nav(self.game, "COM5")
        self.h = self.nav.h
        store.upsert_device(r.name, "UDID-" + r.name)
        self.nav.e.udid = "UDID-" + r.name
        M = gui.MGR
        M.board_map, M.ble_map, M.last_port, M.flashed, M.sessions = {r.name: "COM5"}, {r.name: True}, {r.name: "COM5"}, {}, {r.name: self.nav}
        M.lock, M.scan_idle = VLock(), VEvent()
        M.scan_idle.set(); gui.MAINT.clear()
        gui.RUNNER = r.runner
        r.runner.ident = gui._ident_now
        for k in ("POLL_IDLE", "NOT_READY_WAIT", "HEARTBEAT_EVERY", "OTP_WAIT", "CLEAR_WAIT"):
            delattr(r.runner, k)                            # (Rig rút ngắn cho đồng hồ thật) → hằng số thật
        self.alerts, self.calls, self.back, self.claims = [], [], [], []      # back: giờ nối lại xong; claims: giờ xin đơn
        claim = r.client.claim
        r.client.claim = lambda *a, **k: self.claims.append(time.time()) or claim(*a, **k)
        r.runner.alert = lambda ev, name, lines, photo=None: self.alerts.append((ev, " ".join(lines)))
        real = getattr(gui, "_board_reopen", None)

        def hook(name, nav, error, stopped):
            w = r.runner.workers[name]
            entry = r.journal.get(name) or {}
            self.calls.append((time.time(), w.get("job_id"), entry.get("phase"), entry.get("delivered")))
            if real(name, nav, error, stopped):
                self.back.append(time.time())
                return True
            return False
        r.runner.reopen_board = hook if real else None

    def up(self):
        """Chạy + chờ tới «Chờ đơn»."""
        self.r.start()
        return self.idle()

    def text(self): return str(self.r.status().get("status"))
    def idle(self, t=60): return wait_until(lambda: self.text() == "Chờ đơn", t)
    def dead(self, t=20): return wait_until(lambda: "cổng serial lỗi" in self.text(), t)

    def order(self, tag):
        return SHOP.create_order("T-USB-" + tag, "a@test.vn", "PassA#1", [{"code": "coin_1050", "qty": 1}])

    def ended(self, job, t=1800):
        wait_until(lambda: SHOP.job(job)["status"] in ENDS, t)
        return SHOP.job(job)["status"]

    def flap(self, n):
        """Board rớt rồi lên lại ngay cùng cổng `n` lần, lần nào cũng chờ máy nối lại xong. Trả số lần đã nối lại."""
        first = len(self.back)
        for _ in range(n):
            k, self.bus.ports["COM5"] = len(self.back), self.bus.pull("COM5")
            wait_until(lambda: len(self.back) > k, 60)
        return len(self.back) - first

    def ports(self):
        """Mọi nơi giữ số cổng của máy."""
        n = self.r.name
        return {gui.MGR.board_map.get(n), gui.MGR.last_port.get(n), self.h.port, self.r.runner.workers[n].get("port"), gui._ident_now(n)[1]}

    def off(self):
        self.r.stop(force=True)
        SHOP.move_all_queued_to_manual()


SHOP = None


def loop_tests():
    print("== 1. Máy đang chờ đơn, board rớt USB rồi lên lại ==")
    f = Farm()
    ok(f.up(), "(máy tới «Chờ đơn»)", (f.r.status(), f.r.text()[-300:]))
    b, h, old = f.bus.pull("COM5"), f.h, f.h.ser
    seen = f.dead()
    st = f.r.status().get("status") or ""
    ok(seen and DEAD in st, "đang rớt: lời trạng thái như cũ, kèm câu lỗi của cổng", st)
    f.bus.ports["COM5"] = b
    ok(f.idle(20), "lên lại CÙNG cổng → tự về «Chờ đơn», không ai bấm gì", f.r.status().get("status"))
    ok(f.nav.h is h and h.ser is not old and not old.is_open and f.bus.resets == 0 and f.bus.clash == 0,
       "cùng đối tượng Hands (mọi nơi đang giữ dùng handle mới); handle cũ đã đóng; không reset board", (h.ser is old, f.bus.resets, f.bus.clash))
    ok(f.ports() == {"COM5"} and len([e for e in f.r.logs if "đã nối lại đúng board ở cổng COM5" in e["text"]]) == 1, "đúng MỘT dòng nhật ký nối lại", f.r.text()[-400:])
    ok("whoami" in b.got, "đã hỏi tên board sau khi mở lại")
    ok(f.ended(f.order("1")) == "done" and f.game.purchases == [("a@test.vn", "coin_1050")], "nhận + làm xong một đơn thật sau khi nối lại (mua đúng một lần)", f.game.purchases)
    f.off()

    print("== 2. Lên ở cổng KHÁC ==")
    f = Farm()
    f.up()
    b = f.bus.pull("COM5")
    f.dead()
    f.bus.ports["COM9"] = b
    gui.MGR.board_map["ten-cu"] = "COM9"                    # bảng quét cũ: COM9 từng là board khác
    ok(f.idle() and f.ports() == {"COM9"} and "ten-cu" not in gui.MGR.board_map, "tìm ra board ở COM9; bảng cổng, cổng lần cuối, phiên, lần chạy đều đổi theo",
       (f.r.status().get("status"), f.ports(), gui.MGR.board_map))
    ok("trước ở COM5" in f.r.text(), "nhật ký nói cổng cũ → cổng mới")
    ok(f.ended(f.order("2")) == "done", "nhận đơn ở cổng mới")
    f.off()

    print("== 3. Cổng cũ bị board KHÁC chiếm ==")
    f = Farm()
    f.up()
    b = f.bus.pull("COM5")
    f.dead()
    alien = f.bus.ports["COM5"] = Board("iPhoneFarm-99")
    wait_until(lambda: f.bus.tried("COM5") >= 3, 60)
    job = f.order("3")
    time.sleep(40)
    ok("whoami" in alien.got and set(alien.got) <= {"whoami", "ping"}, "chỉ hỏi tên, không gửi lệnh nào khác vào board lạ", alien.got[:6])
    ok(SHOP.job(job)["status"] == "queued" and "COM5" not in f.bus.open and f.dead(1), "không nhận board lạ: cổng đóng lại, máy chưa sẵn sàng, không xin đơn",
       (SHOP.job(job)["status"], f.bus.open))
    f.bus.ports["COM9"] = b
    ok(f.ended(job) == "done" and f.ports() == {"COM9"}, "board của máy lên ở COM9 → nối đúng nó, đơn đang chờ được làm", f.ports())
    f.off()

    print("== 4. Máy KHÁC đang chạy / có phiên: không ai đụng vào cổng của nó ==")
    f = Farm()
    f.up()
    others = {}
    for port, name, how in (("COM7", "may-chay", "chay"), ("COM8", "may-ranh", "phien"), ("COM11", "may-tay", "tay"), ("COM12", "bao-tri", "maint")):
        x = f.bus.ports[port] = Board(name)
        others[port] = x
        gui.MGR.board_map[name] = port
        if how in ("chay", "phien"):
            gui.MGR.sessions[name] = types.SimpleNamespace(h=Hands(port), e=None, close=lambda: None)
        if how == "chay":
            f.r.runner.workers[name] = dict(f.r.runner.workers[f.r.name], name=name, port=port, udid=None, thread=threading.main_thread())
    gui.CLAIMS.acquire("may-tay", "ai"); gui.MAINT.add("COM12")
    free = f.bus.ports["COM13"] = Board("board-trong")
    for x in others.values():
        x.got.clear()
    n0 = {p: f.bus.tried(p) for p in others}
    b = f.bus.pull("COM5")
    f.dead()
    wait_until(lambda: f.bus.tried("COM13") >= 3, 60)
    ok(f.bus.tried("COM13") >= 3 and {p: f.bus.tried(p) for p in others} == n0 and not any(x.got for x in others.values()),
       "cổng trống được hỏi; cổng của máy đang chạy / có phiên / điều khiển tay / bảo trì không bị mở, không nhận byte nào", (f.bus.opens[-6:], [x.got for x in others.values()]))
    f.bus.pull("COM7"); f.bus.pull("COM8")                  # board của máy lên ĐÚNG số cổng mà máy khác (phiên còn mở) đang giữ
    f.bus.ports["COM7"], n7 = b, f.bus.tried("COM7")
    time.sleep(40)
    ok(f.bus.tried("COM7") == n7, "phiên máy khác còn giữ cổng đó → vẫn không mở")
    gui.CLAIMS.release("may-tay", "ai"); gui.MAINT.clear()
    f.r.runner.workers.pop("may-chay"); gui.MGR.sessions.pop("may-chay"); gui.MGR.board_map.pop("may-chay")
    ok(f.idle() and f.ports() == {"COM7"}, "máy kia thôi giữ → nối được", (f.r.status().get("status"), f.ports()))
    f.off()

    print("== 5. Rớt lâu nhiều nhịp ==")
    f = Farm()
    f.up()
    n0, b = len(f.bus.opens), f.bus.pull("COM5")
    f.bus.ports["COM5"] = b; b.silent = True                # cổng lên rồi mà board còn im
    f.dead()
    time.sleep(50)
    t = [x[0] for x in f.calls]
    gaps = [y - x for x, y in zip(t, t[1:])]
    ok(len(t) >= 3 and min(gaps) >= 12, "thử theo nhịp REOPEN_EVERY (12 giây), không dồn dập", gaps)
    ok(sum(ev == "link" for ev, _ in f.alerts) == 1 and DEAD in f.r.status().get("status", "") and "COM5" not in f.bus.open,
       "báo admin đúng một lần, lời trạng thái vẫn là lỗi gốc, cổng để đóng", (f.alerts, f.r.status().get("status")))
    ok(not [e for e in f.r.logs if "đã nối lại" in e["text"]], "chưa được thì không báo nối lại")
    b.silent = False
    b.ble_at = time.time() + 60                             # board vừa bật nguồn: Bluetooth 1 phút nữa mới nối
    wait_until(lambda: "Bluetooth" in f.text(), 30)
    n, job = len(f.calls), f.order("5")
    time.sleep(10)
    ok("Bluetooth" in str(f.r.status().get("status")) and SHOP.job(job)["status"] == "queued", "cổng đã nối mà Bluetooth chưa → chưa nhận đơn", f.r.status().get("status"))
    ok(f.ended(job) == "done" and len(f.calls) == n, "Bluetooth nối lại → nhận đơn; không mở lại cổng thêm lần nào", (len(f.calls), n))
    ok(gui.MGR.ble_map.get(f.r.name) is True and f.bus.resets == 0, "không reset board")
    f.off()

    print("== 6. Bấm Dừng / Tạm dừng giữa chừng ==")
    f = Farm()
    f.up()
    b = f.bus.pull("COM5")
    b.silent = True
    f.dead()
    k = len(b.got)
    f.bus.ports["COM5"] = b
    wait_until(lambda: len(b.got) > k, 20)                  # đang giữa lúc hỏi tên
    asked, t0 = len(b.got) > k, time.time()
    f.r.stop()
    ok(asked and not f.r.running() and time.time() - t0 < 1.5 and "COM5" not in f.bus.open and gui.MGR.lock.acquire(timeout=0.1), "bấm Dừng giữa lúc hỏi tên → máy dừng ngay, cổng đóng, khoá đã nhả",
       (asked, f.r.running(), time.time() - t0))
    gui.MGR.lock.locked() and gui.MGR.lock.release()
    b.silent = False
    ok(f.up() and f.h.port == "COM5", "bấm Chạy lại (không cần quét) → tự nối", f.r.status())
    f.bus.pull("COM5")
    f.r.runner.pause_machine(f.r.name)
    wait_until(lambda: "TẠM DỪNG" in f.text(), 20)
    n, f.bus.ports["COM5"] = len(f.calls), b
    time.sleep(60)
    ok(len(f.calls) == n, "đang Tạm dừng → không đụng cổng")
    f.r.runner.resume_machine(f.r.name)
    ok(f.idle(), "Tiếp tục → tự nối lại")
    f.off()


def busy_tests():
    print("== 7. Đang làm đơn / mua / giữ đơn: KHÔNG mở lại ==")
    for what, screen in (("đang mua (hộp xác nhận)", "confirm"), ("đang đăng nhập", "login")):
        f = Farm()
        f.up()
        real, cut = f.board.phone.send, []

        def send(cmd, wait=0.5, _f=f, _s=screen):
            if not cut and _f.game.screen == _s and cmd != "status":
                cut.append(cmd)
                b = _f.bus.pull("COM5")
                _f.bus.ports["COM5"] = b                    # nguồn chập một nhịp: board lên lại ngay, chỉ handle chết
            return real(cmd)
        f.board.phone.send = send
        st = f.ended(f.order("7" + screen))
        time.sleep(40)
        mid = [c for c in f.calls if c[1] or not c[3]]      # (có job trong tay, hoặc sổ chưa ghi «đã gửi»)
        if screen == "confirm":
            ok(cut and st == "review" and not f.calls and not f.r.running() and f.game.purchases in ([], [("a@test.vn", "coin_1050")]),
               "%s mà cổng chết → đối soát, máy dừng giữ, không mở lại cổng lần nào" % what, (cut, st, f.calls, f.game.purchases))
            # người bấm «Chạy lại» khi máy còn mang lời giữ của đơn đó: chưa chắc máy sạch → vẫn không tự mở lại
            f.r.start()
            f.dead()
            time.sleep(40)
            ok(f.dead(1) and not f.calls, "máy còn mang lời giữ đối soát → vẫn chờ như cũ, không mở lại", (f.r.status().get("status"), f.calls))
        else:
            ok(cut and st in ("failed", "review") and not mid, "%s mà cổng chết → không mở lại khi đơn chưa xong" % what, (cut, st, f.calls))
        f.off()

    # đơn TREO «kẹt sau đăng nhập»
    had, SHOP.features = SHOP.features, tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)
    try:
        nav = [{"type": "tap_text", "text": "Cửa hàng"}, {"type": "wait_text", "text": "eFootball Coins", "timeout": 1}]
        f = Farm(game={"shop_locked": True}, local_steps={"nav": nav})
        f.up()
        job = f.order("7treo")
        held = wait_until(lambda: (f.r.journal.get(f.r.name) or {}).get("phase") == "holding" and jobflow.HOLD_WAITING in f.text(), 1800)
        f.bus.ports["COM5"] = f.bus.pull("COM5")
        time.sleep(40)
        a = len(f.calls)
        f.r.stop(force=True)                                # app chạy lại lúc đơn còn treo: sổ «holding», web chốt đơn → chờ máy sẵn sàng mới dọn (unready)
        SHOP.admin_hold_cancel(job)
        f.r.start()
        f.dead()
        time.sleep(40)
        ok(held and a == 0 and not f.calls and f.dead(1), "đơn treo (chờ lệnh, và khi chờ dọn sau khi web chốt) → không mở lại", (held, a, f.calls, f.r.status().get("status")))
        f.off()
    finally:
        SHOP.features = had


def other_tests():
    print("== 8. Board im mà cổng còn tốt; lỗi khác; quét / bảo trì ==")
    f = Farm()
    got, real = [], boardhealth.recover
    boardhealth.recover = lambda h, **k: got.append(1) or {"ok": True, "actions": [], "health": None}
    try:
        f.board.silent = True
        f.r.start()
        wait_until(lambda: "kiểm tra cáp USB" in f.text(), 60)
        time.sleep(40)
        ok(not f.calls and len(got) == 1 and f.bus.tried("COM5") == 1, "board im → đường cứu cũ (_board_check), không mở lại cổng", (f.calls, got, f.bus.opens))
        f.board.silent = False
        ok(f.idle(), "board trả lời lại → «Chờ đơn»")
    finally:
        boardhealth.recover = real
    f.off()
    if not hasattr(jobflow, "PortLost") or not hasattr(gui, "_board_reopen"):
        ok(False, "(mã cũ: không có đường mở lại cổng — bỏ các ca gọi thẳng)")
        return
    kind = lambda e: isinstance(jobflow.preflight(types.SimpleNamespace(h=types.SimpleNamespace(send=lambda c: (_ for _ in ()).throw(e)))), jobflow.PortLost)
    ok([kind(e) for e in (serial.SerialException("x"), PermissionError(13, "x"), OSError(5, "x"), serial.PortNotOpenError(), ValueError("x"), RuntimeError("x"))] == [True] * 4 + [False] * 2,
       "phân biệt lỗi cổng (SerialException / PermissionError / OSError) với lỗi khác")

    f = Farm()
    f.bus.ports["COM5"] = f.bus.pull("COM5")
    go = lambda stop=lambda: False: gui._board_reopen(f.r.name, f.nav, DEAD, stop)
    n = len(f.bus.opens)
    gui.MGR.scan_idle.clear(); a = go(); gui.MGR.scan_idle.set()
    gui.MAINT.add("*"); b = go(); gui.MAINT.clear()
    gui.MAINT.add("COM5"); c = go(); gui.MAINT.clear()
    real_job, gui._driver_job = gui._driver_job, lambda: "đang cài"
    d = go(); gui._driver_job = real_job
    e = go(lambda: True)
    with gui.MGR.lock:
        g = go()
    ok(not any((a, b, c, d, e, g)) and len(f.bus.opens) == n, "đang quét / bảo trì / cài driver / bấm Dừng / khoá đang bận → không mở cổng nào", f.bus.opens[n:])
    ok(go() and f.h.port == "COM5", "hết bận → nối được")
    f.off()

    # lượt quét board chạy liên tục cùng lúc với các lượt rớt / nối lại
    f = Farm()
    f.r.runner.FLAP_MAX = 10 ** 6                           # (ở đây chỉ xét khoá + cổng; ngừng nhận đơn vì chập chờn: phần 10)
    f.up()
    end, errs = time.time() + 200, []

    def scan():
        while time.time() < end:
            try:
                gui.Api().esp_scan()
                gui.MGR.scan_idle.wait(60)
            except Exception as x:
                errs.append(repr(x))
            time.sleep(1)
    t = VThread(target=scan, daemon=True)
    t.start()
    drops = 0
    while time.time() < end:
        x = f.bus.pull("COM5")
        time.sleep(3)
        f.bus.ports["COM5"] = x
        drops += f.idle()
        time.sleep(3)
    wait_until(lambda: not t.is_alive(), 120)
    ok(not t.is_alive() and not errs and f.bus.clash == 0 and drops >= 3 and f.idle() and f.ports() == {"COM5"},
       "quét board liên tục × rớt nhiều lần: không kẹt khoá, không hai bên cùng mở một cổng", (t.is_alive(), errs[:2], f.bus.clash, drops, f.ports()))
    f.off()

    # hai máy đổi cổng cho nhau
    f = Farm()
    A, B = f.r.name, "may-doi"
    f.bus.ports["COM6"] = Board(B)
    navB = types.SimpleNamespace(h=Hands("COM6"), e=None)
    gui.MGR.sessions[B], gui.MGR.board_map[B] = navB, "COM6"
    gui.RUNNER.workers.update({n: {"thread": threading.main_thread(), "mode": "api", "name": n} for n in (A, B)})
    a, b = f.bus.pull("COM5"), f.bus.pull("COM6")
    f.bus.ports.update(COM5=b, COM6=a)
    res = [gui._board_reopen(n, v, DEAD, lambda: False) for n, v in ((A, f.nav), (B, navB), (A, f.nav), (B, navB))[:3]]
    ok((f.h.port, navB.h.port) == ("COM6", "COM5") and gui.MGR.board_map == {A: "COM6", B: "COM5"} and f.h.send("whoami") == "NAME " + A and navB.h.send("whoami") == "NAME " + B,
       "hai board đổi cổng cho nhau → mỗi máy tìm lại đúng board của mình", (res, f.h.port, navB.h.port, gui.MGR.board_map))
    gui.RUNNER.workers.clear()


def stale_tests():
    print("== 9. Trạng thái của phiên cũ không lẫn sang phiên mới ==")
    f = Farm()
    h = f.h
    if not hasattr(h, "reopen"):
        return ok(False, "(mã cũ: Hands chưa mở lại được cổng)")
    h.send("home")
    f.board.silent = True
    h.send("click"); h.send("key enter")                    # hai lệnh chưa được trả lời; câu trả lời của chúng tới SAU khi mở lại
    h._rx = b"OK cl"
    before, h.CLICK_DWELL = h.presses, 0.7
    f.board.silent, f.board.owed = False, ["OK click", "ERR not-connected", "ick"]
    f.bus.ports["COM5"] = f.bus.pull("COM5")
    try:
        h.send("status")
    except serial.SerialException:
        pass
    h.drop(DEAD)
    try:
        h.send("click"); said = ""
    except serial.SerialException as e:
        said = str(e)
    ok(said == DEAD and h.presses == before, "cổng đã đóng: lệnh báo đúng lỗi gốc, không tính là đã bấm", (said, h.presses, before))
    heard = h.reopen("COM5", f.r.name, time.time() + 5)
    ok(heard == f.r.name and h._pending == () and h._rx == b"" and not h._owed and h._extra == () and not h.at_corner(0) and h.presses == before and h.CLICK_DWELL == 0.7 and h.ser.q == b"",
       "sổ trả lời / dòng đọc dở / «con trỏ ở góc» về không; số lần bấm và núm chỉnh giữ nguyên", (heard, h._pending, h._rx, h._extra, h.ser.q))
    f.game.ble = False
    r = h.click_once()
    f.game.ble = True
    ok(r[:2] == (False, True) and h.click_once()[:2] == (True, False), "lệnh bấm đầu tiên sau đó nhận đúng câu trả lời của chính nó", r)
    # tên hỏi được nhưng cổng rớt ngay trước «pong» → không giữ
    f.board.name, keep = "khac", f.board.name
    ok(h.reopen("COM5", keep, time.time() + 5) == "khac" and h.lost and "COM5" not in f.bus.open, "sai tên → đóng lại")
    f.board.name = keep
    f.board.silent = True
    t = time.time()
    ok(h.reopen("COM5", keep, time.time() + 2) == "" and h.lost and time.time() - t < 4 and "COM5" not in f.bus.open, "im → đóng lại trong hạn", time.time() - t)


def flap_tests():
    print("== 10. Cổng chập chờn (rớt rồi lên lại nhiều lần) ==")
    fact = lambda: gui.presence.device_status(next(x for x in gui._presence_facts()[0] if x["name"] == f.r.name))
    since = lambda t: next((c for c in f.claims if c > t), 0) - t      # bao lâu sau `t` máy mới xin đơn
    f = Farm()
    f.up()
    job = (f.flap(1), f.order("10a"), f.flap(1))[1]
    ok(f.ended(job) == "done" and len(f.back) == 2 and 0 < since(f.back[-1]) < 5 and not f.alerts and fact()[0] == "orders", "rớt 1–2 lần → nối lại, xin đơn ngay, không báo gì",
       (len(f.back), f.back and since(f.back[-1]), f.alerts, f.text()))
    f.off()

    f = Farm()
    f.up()
    n = 0
    for _ in range(5):
        n += f.flap(1)
        time.sleep(310)
    ok(n == 5 and not f.alerts and f.idle(1), "5 lần, cách nhau hơn 5 phút (10 phút nào cũng dưới 3 lần) → không coi là chập chờn", (n, f.alerts, f.text()))
    f.flap(2)
    ok(len(f.alerts) == 1 and "3 lần trong 10 phút" in f.alerts[0][1], "…thêm hai lần liền nhau → đủ 3 lần trong 10 phút → báo", f.alerts)
    f.off()

    f = Farm()
    f.up()
    n = f.flap(3)
    third, job = time.time(), f.order("10b")
    n += f.flap(12)
    time.sleep(170)
    asked = [c for c in f.claims if c >= third]
    ok(n == 15 and [ev for ev, _ in f.alerts] == ["link"] and "chập chờn" in f.alerts[0][1], "chập chờn 15 lần → báo admin ĐÚNG MỘT tin «mất kết nối»", (n, f.alerts))
    ok(not asked and SHOP.job(job)["status"] == "queued" and "chập chờn" in f.text() and "ngừng nhận đơn mới" in f.text(),
       "từ lần thứ 3 không xin đơn lần nào nữa, trạng thái nói rõ lý do", (len(asked), SHOP.job(job)["status"], f.text()))
    ok(fact()[0] == "paused" and "chập chờn" in fact()[1] and f.r.running(), "lời tự báo cho web: máy tạm ngừng, không phải «đang nhận đơn»", fact())
    b = f.bus.pull("COM5")                                  # rớt lâu (hơn 3 phút) trong lúc đang chập chờn
    f.dead()
    time.sleep(200)
    ok(f.dead(1) and len(f.alerts) == 1 and not [c for c in f.claims if c >= third], "rớt hẳn hơn 3 phút → không thêm tin, giờ cổng chết không tính là ổn định", (f.text(), f.alerts))
    f.bus.ports["COM5"] = b
    done, last = f.ended(job), f.back[-1] if f.back else 0
    calm = [e for e in f.r.logs if "đã ổn định" in e["text"]]
    ok(done == "done" and len(calm) == 1 and len(f.alerts) == 1 and fact()[0] == "orders", "cổng ổn định đủ lâu → một dòng nhật ký, nhận lại đơn đang chờ", (done, len(calm), f.alerts, fact()))
    ok(180 <= since(last) <= 190 and not [c for c in f.claims if third <= c < last + 180], "…xin đơn lại đúng 3 phút sau lần nối lại CUỐI, không sớm hơn", since(last))
    f.idle()                                                # (đơn «done» rồi máy còn đang đăng xuất)
    ok(f.flap(3) == 3 and [ev for ev, _ in f.alerts] == ["link"] * 2 and f.alerts[0][1] != f.alerts[1][1], "chập chờn lần sau → báo lại được (nội dung khác tin trước nên notify không bỏ)", f.alerts)
    wait_until(lambda: "ngừng nhận đơn mới" in f.text(), 10)
    t = time.time()
    f.r.stop()
    ok(not f.r.running() and time.time() - t < 0.5, "đang ngừng vì chập chờn mà bấm Dừng → dừng ngay", time.time() - t)
    f.off()

    print("== 11. Nhiều cổng im đứng trước cổng của board ==")
    f = Farm()
    f.up()
    b = f.bus.pull("COM5")
    mute = {p: Board("im") for p in ("COM5", "COM11", "COM12", "COM13", "COM14", "COM15")}
    for x in mute.values():
        x.silent = True
    n0 = len(f.bus.opens)
    f.bus.ports.update(mute)
    f.bus.ports["COM20"] = b
    got = f.dead() and f.idle(120)
    opens = f.bus.opens[n0:]
    heads = [next((p for p, at in opens if at >= c[0]), None) for c in f.calls]
    ok(got and f.ports() == {"COM20"}, "cổng cũ + 5 cổng khác đều im → vài lượt sau vẫn hỏi tới COM20 và nối được", (f.text(), [p for p, _ in opens]))
    ok(len(heads) >= 2 and set(heads) == {"COM5"}, "lượt nào cũng hỏi cổng cũ trước", heads)
    f.off()

    print("== 12. Máy «chưa rõ» có đang giữ đơn khách không ==")
    f = Farm()
    f.bus.ports["COM5"] = f.bus.pull("COM5")                # handle chết, board đã lên lại: mở lại là được ngay — nhưng máy chưa rõ
    store.write_json(f.r.journal.unsure_file, {"files": ["api_state.json.corrupt-x"], "at": real_time.time(), "all": False, "clear": [],
                                               "machines": {f.r.name: {"live": False, "udid": None, "port": None}}})
    f.r.start()
    asked = wait_until(lambda: "KHÔNG còn giao đơn nào cho máy" in f.r.text(), 60)      # web đã trả lời «không giao job nào» → chỉ còn chờ máy sẵn sàng để dọn
    dead = f.dead()
    time.sleep(60)
    ok(asked and dead and f.r.runner._unsure_hold(f.r.name) and not f.calls and f.dead(1), "chưa rõ → không tự mở lại cổng, chờ người", (asked, dead, f.calls, f.text()))
    f.off()


def main():
    global SHOP
    keep = hands.QuietSerial, esp.QuietSerial, esp.list_boards, usbheal.heal, gui._driver_job, gui._ios_udids
    clocked = (runner, jobflow, stepexec, hands, esp, gui, boardhealth, T)
    hands.QuietSerial = esp.QuietSerial = Port
    esp.list_boards = lambda: [{"port": p, "chip_desc": "giả", "vid": 0, "pid": 0, "serial": None} for p in list(BUS.ports)]
    for m in clocked:
        m.time = CLK
    runner.threading = gui.threading = Threads()
    gui._ios_udids = lambda *a: set()                       # (hàm thật hỏi USB của máy tính)
    usbheal.heal = lambda *a, **k: ("skipped", "")
    gui._driver_job = lambda: None                          # hàm thật đọc thư mục tạm chung của máy tính
    SHOP = T.make_shop()
    only = sys.argv[1:]
    try:
        for fn in (loop_tests, busy_tests, other_tests, stale_tests, flap_tests):
            if not only or fn.__name__ in only:
                try:
                    fn()
                except Exception as e:                      # (mã cũ: một ca đứng không che các ca sau)
                    import traceback
                    traceback.print_exc()
                    ok(False, "%s dừng giữa chừng" % fn.__name__, e)
                    gui.RUNNER.stop_all(force=True)
    finally:
        hands.QuietSerial, esp.QuietSerial, esp.list_boards, usbheal.heal, gui._driver_job, gui._ios_udids = keep
        for m in clocked:
            m.time = real_time
        runner.threading = gui.threading = threading
        SHOP.close()
        shutil.rmtree(store.DATA_DIR, ignore_errors=True)
    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
