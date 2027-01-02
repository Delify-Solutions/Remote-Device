#!/usr/bin/env python3
"""
gui.py — App quản lý iPhone farm (desktop, cross-platform qua pywebview).

Chạy:  python app/gui.py       -> mở cửa sổ app (không cần trình duyệt)

Cấu trúc: Manager giữ phiên điều khiển từng board; Api là cầu nối cho giao diện
(web/index.html) gọi xuống Python; webview hiển thị giao diện trong cửa sổ native.
"""
from __future__ import annotations
import os, sys, base64, collections, threading, json, pathlib, re, time
sys.path.insert(0, os.path.dirname(__file__))

import cv2
import webview

import menuguard
import store, engine, fleet, esp, fwimage, ios, iosdev, sysinfo, prober, jobflow, stepexec, control, boardhealth, presence, history, notify, aiscreen, wallets, pointerfix, iphonesetup
from nav import Nav
from hands import Hands
from eyes import Eyes
from runner import Runner
from gateway import Gateway, GatewayError
import yenmark

WEB_DIR = os.path.join(os.path.dirname(__file__), "web")


class Manager:
    """Giữ phiên Nav cho từng board (mở lười, giữ cổng serial)."""
    def __init__(self):
        self.board_map = {}     # tên board -> cổng serial
        self.ble_map = {}       # tên board -> True/False/None (đã nối Bluetooth iPhone?)
        self.last_port = {}     # tên board -> cổng lần cuối thấy (board mất kết nối vẫn nói được nó từng ở cổng nào)
        self.flashed = {}       # tên board -> cổng vừa nạp tên đó (ánh xạ của board vừa nạp bị bỏ tới lượt quét sau — xem _other_board)
        self.sessions = {}      # tên board -> Nav
        self.lock = threading.Lock()
        self.scan_idle = threading.Event()      # set = không có lượt dò board nào đang mở cổng serial
        self.scan_idle.set()

    def close_all(self):
        """Đóng hết phiên để trả cổng serial (cho dò/nạp ESP)."""
        self.close_idle(())

    def close_idle(self, keep):
        """Đóng các phiên KHÔNG thuộc `keep` (tên máy đang chạy — cổng của chúng không được đụng)."""
        for name in [n for n in self.sessions if n not in keep]:
            try: self.sessions[name].close()
            except Exception: pass
            self.sessions.pop(name, None)

    def rescan(self):
        self.close_all()
        self.board_map = fleet.discover()
        self.last_port.update(self.board_map)
        # seed store nếu trống
        if not store.get_devices():
            for d in fleet.DEVICES:
                store.upsert_device(d["name"], d["udid"], d.get("label"))
        return self.board_map

    def _udid(self, name):
        for d in store.get_devices():
            if d["name"] == name:
                return d.get("udid")
        return None

    def hands(self, name):
        """Tay (cổng serial) của board `name` cho thao tác lẻ KHÔNG cần iPhone (khởi động lại, huỷ kết nối BT): dùng lại phiên đang mở nếu có;
        chưa có thì mở riêng một Hands (không đòi gán UDID, không chờ BLE). Trả (hands, hàm_đóng)."""
        with self.lock:
            nav = self.sessions.get(name)
            if nav is not None:
                return nav.h, (lambda: None)
        self.scan_idle.wait(20)
        with self.lock:
            nav = self.sessions.get(name)
            if nav is not None:
                return nav.h, (lambda: None)
            port = self.board_map.get(name)
        if not port:
            raise RuntimeError(f"Không thấy board '{name}' (bấm Quét board)")
        h = Hands(port)
        return h, (lambda: h.ser.close())

    def session(self, name):
        with self.lock:
            if name in self.sessions:
                return self.sessions[name]
        # phiên mới phải mở cổng serial → chờ lượt dò board (cũng đang mở cổng) xong đã,
        # hai bên cùng mở một cổng sẽ đọc lẫn phản hồi của nhau
        self.scan_idle.wait(20)
        with self.lock:
            if name in self.sessions:
                return self.sessions[name]
            port = self.board_map.get(name)
            if not port:
                raise RuntimeError(f"Không thấy board '{name}' (bấm Quét board)")
            udid = self._udid(name)
            if not udid:
                raise RuntimeError(f"Board '{name}' chưa gán iPhone (UDID)")
            nav = Nav(port, udid)
            nav.observer = HISTORY.tracker(name)        # mọi bước chạy trên máy này (kịch bản, đơn, chạy thử, AI) đều được ghi lại
            pointerfix.apply_device(nav, store.device_flag(name, "pointer_ring"))      # máy đã bật viền màu cho con trỏ → nhận con trỏ có viền
            nav.key_dialogs = store.device_flag(name, "key_dialogs") is True           # iPhone đã bật Full Keyboard Access → hộp thoại lì được bấm bằng phím (stepexec)
            self.sessions[name] = nav
            return nav


# «máy nào đang chạy bước nào» + lịch sử theo máy / theo đơn (app/data/history/ — không có trong git, không chứa thông tin đăng nhập của khách)
HISTORY = history.History(lambda: os.path.join(store.DATA_DIR, "history"))
MGR = Manager()


class UiPusher:
    """Đưa lệnh JS lên cửa sổ app mà KHÔNG luồng làm việc nào phải chờ giao diện. `Window.evaluate_js` chặn tới khi trang chạy xong đoạn JS; WebView2
    ngừng trả lời thì nó chặn MÃI (2026-12-24: luồng nhận đơn đứng im 15 phút ngay ở một dòng nhật ký). Ở đây `push` chỉ xếp hàng rồi về ngay;
    MỘT luồng nền gọi evaluate_js lần lượt, đúng thứ tự.
      • Hàng có giới hạn `cap`; đầy thì bỏ lệnh CŨ NHẤT: lúc giao diện sống lại, dòng nhật ký / trạng thái mới nhất mới là thứ cần thấy.
      • Lệnh kẹt quá `retry` giây: bỏ mặc luồng đang kẹt, luồng thay thế gửi một câu dò vô hại trước, trả lời được thì gửi tiếp hàng đợi — pywebview có
        đường làm mất hẳn câu trả lời của MỘT lệnh dù trang vẫn khoẻ, không được để lệnh đó khoá mọi lệnh sau. Các lần thay giãn dần tới RETRY_MAX;
        mỗi luồng bị bỏ mặc còn nằm đó tới khi giao diện trả lời, nên cứ HELD_STEP luồng như vậy (tính trong đợt đứng này) thì mọi hạn gấp đôi thêm một
        lần, nhưng không quá WAIT_CAP: cửa sổ sống lại thì chậm nhất chừng đó là biết. Đứng liên tục 24 giờ giữ ~120 luồng, 7 ngày ~410
        (chỉ có trần 5 phút thì ~290 và ~2.000).
      • Rảnh `beat` giây thì đẩy một «nhịp sống»: trang dựa vào đó để biết cầu nối còn sống mà gửi lại câu hỏi đã mất trả lời (core.js — tickFree), và cửa
        sổ đứng lúc không máy nào chạy cũng được phát hiện. Bắt đầu sau lệnh đầu tiên (trang vừa mở luôn quét board → có `__scanDone`).
      • Không lệnh nào được trả lời suốt `limit` giây = một ĐỢT ĐỨNG: gọi `on_stall(đợt)` một lần; gửi hết hàng đợi thì gọi `on_resume(đợt)`."""
    PROBE = "0"
    BEAT = "window.__uiBeat && window.__uiBeat()"
    RETRY_MAX = 300.0
    HELD_STEP = 40
    WAIT_CAP = 1800.0               # bằng TICK_CAP_MS của trang

    def __init__(self, on_stall=None, on_resume=None, limit=30.0, retry=15.0, cap=1000, tick=1.0, beat=30.0):
        self.on_stall, self.on_resume = on_stall, on_resume
        self.limit, self.retry, self.cap, self.tick, self.beat = limit, retry, cap, tick, beat
        self.dropped = 0                # tổng số lệnh đã bỏ vì hàng đầy
        self._cv = threading.Condition()
        self._q = collections.deque()   # (cửa sổ, js)
        self._gen = 0                   # luồng gửi hiện hành; luồng cũ đang kẹt mang số cũ, sống lại thì tự thoát
        self._sender = self._watcher = None
        self._window = self._closed = None
        self._call_at = None            # lệnh đang gửi bắt đầu lúc nào (None = luồng gửi đang rảnh)
        self._wait_from = None          # chờ giao diện trả lời từ lúc nào (qua cả các lần thay luồng)
        self._delay = retry             # lệnh đang gửi kẹt chừng này thì thay luồng gửi
        self._held = set()              # các luồng gửi (số thứ tự) bị bỏ mặc từ lần hết đứng gần nhất mà còn đang kẹt
        self._idle_at = None            # luồng gửi rảnh từ lúc nào (để đẩy nhịp sống)
        self._drop0 = 0                 # `dropped` lúc bắt đầu chờ
        self._stall = None              # đợt đứng đang diễn ra: {"since": giờ, "t0": đồng hồ đơn điệu, "drop0"}

    def push(self, window, js):
        """Xếp một lệnh JS cho `window`. Không bao giờ chờ giao diện."""
        with self._cv:
            if window is self._closed:
                return
            if len(self._q) >= self.cap:
                self._q.popleft()
                self.dropped += 1
            self._q.append((window, js))
            if self._sender is None or not self._sender.is_alive():
                self._start_sender()
            if self._watcher is None or not self._watcher.is_alive():
                self._watcher = threading.Thread(target=self._watch_loop, name="ui-watch", daemon=True)
                self._watcher.start()
            self._cv.notify()

    def close(self, window):
        """Cửa sổ đã đóng: bỏ mọi lệnh còn lại của nó, từ nay không nhận lệnh cho nó, không báo «đứng»."""
        with self._cv:
            self._closed = window
            self._q = collections.deque(x for x in self._q if x[0] is not window)
            if self._window is window and self._call_at is not None:
                self._abandon()                         # luồng đang kẹt với cửa sổ này
                self._sender, self._call_at, self._delay = None, None, self.retry
            self._wait_from = self._stall = self._idle_at = None

    def stalled(self):
        """Đợt đứng đang diễn ra {"since", "secs", "dropped"}, hoặc None."""
        with self._cv:
            return self._episode() if self._stall is not None else None

    # ---------- bên trong ----------
    def _episode(self):
        s = self._stall
        return {"since": s["since"], "secs": time.monotonic() - s["t0"], "dropped": self.dropped - s["drop0"]}

    def _abandon(self):
        """(đang giữ khoá) Bỏ mặc luồng gửi hiện hành (daemon); còn sống thì ghi vào `_held`, nó được nhả thì tự gỡ tên."""
        if self._sender is not None and self._sender.is_alive():
            self._held.add(self._gen)
        self._gen += 1

    def _start_sender(self, probe=None):
        """(đang giữ khoá) Luồng gửi mới; `probe` = cửa sổ phải dò trước khi gửi tiếp hàng đợi."""
        self._abandon()
        self._sender = threading.Thread(target=self._send_loop, args=(self._gen, probe), name="ui-push", daemon=True)
        self._sender.start()

    def _send_loop(self, gen, probe):
        answered = window = None
        while True:
            with self._cv:
                if gen != self._gen:                    # đã bị thay trong lúc kẹt: không gửi tiếp, không đụng trạng thái của luồng mới
                    self._held.discard(gen)
                    return
                if answered:
                    probe, self._wait_from, self._delay = None, None, self.retry
                elif answered is False:
                    probe = window
                answered = None
                while probe is None and not self._q:
                    self._call_at = self._wait_from = None
                    self._idle_at = time.monotonic()
                    self._cv.wait()
                window, js = (probe, self.PROBE) if probe is not None else self._q.popleft()
                if window is self._closed:
                    probe = None
                    continue
                t0 = time.monotonic()
                self._window, self._call_at = window, t0
                if self._wait_from is None:
                    self._wait_from, self._drop0 = t0, self.dropped
            answered = True
            try:
                window.evaluate_js(js)
            except Exception:
                # lỗi JS / cửa sổ đã huỷ thì có ngay; lỗi sau khi chờ lâu («Main window failed to start», pywebview chờ 20 giây) = trang không trả lời
                answered = time.monotonic() - t0 < self.retry

    def _watch_loop(self):
        tick = threading.Event()
        while True:
            tick.wait(self.tick)
            try:
                self._check()
            except Exception:
                pass

    def _check(self):
        call, episode = None, None
        with self._cv:
            now = time.monotonic()
            if self._stall is None:
                if self._wait_from is not None and now - self._wait_from >= self.limit:
                    self._stall = {"since": time.time() - (now - self._wait_from), "t0": self._wait_from, "drop0": self._drop0}
                    call, episode = self.on_stall, self._episode()
            elif self._call_at is None and not self._q:
                call, episode = self.on_resume, self._episode()
                self._stall = None
                self._held.clear()                      # giao diện đã trả lời: luồng nào còn kẹt là mất hẳn câu trả lời, không được làm chậm đợt sau
            if self._call_at is not None and now - self._call_at >= min(self._delay * 2 ** (len(self._held) // self.HELD_STEP), self.WAIT_CAP):
                self._call_at, self._delay = now, min(self._delay * 2, self.RETRY_MAX)
                try:
                    self._start_sender(probe=self._window)
                except RuntimeError:                    # không mở được luồng lúc này: lần xem sau thử lại, thông báo bên dưới vẫn phải đi
                    pass
            elif self._idle_at is not None and now - self._idle_at >= self.beat and self._call_at is None and not self._q:
                self._idle_at = None                    # đẩy một lần; luồng gửi rảnh lại thì tính lại từ đầu (đóng cửa sổ thì close() xoá)
                self._q.append((self._window, self.BEAT))
                self._cv.notify()
        if call is not None:
            call(episode)                               # ngoài khoá: bên nhận có thể gọi lại push()


UI_NAME = "Giao diện app"       # «tên máy» của các dòng nhật ký / thông báo về chính cửa sổ app
APP_NAME = "App"                # …về chính app (đổi tên máy còn dở, cầu nối AI) — chỉ là chữ trong nhật ký, không phải một máy


def _ui_log(text, kind, name=UI_NAME):
    """Dòng nhật ký về chính app (cửa sổ, sổ ví, đổi tên máy còn dở, cầu nối AI). Không qua RUNNER._log: nó mở lịch sử theo máy → hiện thêm một «máy» không có thật."""
    entry = {"t": time.strftime("%H:%M:%S"), "name": name, "text": text, "kind": kind}
    RUNNER.logs.append(entry)
    RUNNER.on_log(entry)


def _ui_span(ep):
    secs = int(ep["secs"])
    return "từ %s (%s)" % (time.strftime("%H:%M:%S", time.localtime(ep["since"])), "%d phút" % (secs // 60) if secs >= 60 else "%d giây" % secs)


def _ui_stalled(ep):
    # giờ bắt đầu nằm trong nội dung: notify bỏ tin trùng trong 10 phút, đợt đứng SAU phải là tin khác
    text = ("giao diện app không phản hồi từ %s — các máy vẫn chạy / nhận đơn, nhưng cửa sổ app đứng hình. Xem bằng `farm status`; khi không còn đơn dở "
            "thì đóng app rồi mở lại" % time.strftime("%H:%M:%S", time.localtime(ep["since"])))
    _ui_log(text, "bad")
    if RUNNER.alert is not None:
        RUNNER.alert("failed", UI_NAME, ["Lý do: " + text])


def _ui_resumed(ep):
    _push("window.__uiAlive && window.__uiAlive()")         # các nhịp hẹn giờ của trang thôi chờ những câu trả lời đã mất (core.js — tickFree)
    _ui_log("giao diện app đã phản hồi trở lại sau khi đứng %s%s" % (
        _ui_span(ep), "; đã bỏ %d lần cập nhật giao diện cũ" % ep["dropped"] if ep["dropped"] else ""), "ok")


def _menu_guard_failed(e):
    _ui_log("chưa chặn được phím Alt của cửa sổ app (%s) — app vẫn chạy bình thường, nhưng ĐỪNG bấm phím Alt một mình trong cửa sổ app: giao diện có thể "
            "đứng hình" % store.err_text(e), "bad")


def _ui_note():
    """Câu cho `farm status` khi giao diện đang đứng, hoặc None."""
    ep = UI.stalled()
    return ep and "CẢNH BÁO: giao diện app KHÔNG PHẢN HỒI %s — các máy vẫn chạy / nhận đơn; khi không còn đơn dở thì đóng app rồi mở lại." % _ui_span(ep)


UI = UiPusher(on_stall=_ui_stalled, on_resume=_ui_resumed)

# Cửa sổ pywebview (đặt trong main) để đẩy cập nhật streaming về giao diện.
WINDOW = None
WEBDEV = None           # chế độ web (`--web`): máy chủ web thay cửa sổ pywebview (xem webdev.py)
def _push(js):
    """Gọi 1 hàm JS trên giao diện. Về NGAY, không bao giờ chờ giao diện (luồng nhận đơn / chạy kịch bản gọi hàm này)."""
    try:
        if WEBDEV is not None:
            WEBDEV.push(js)                 # không chặn: put_nowait vào hàng của từng trang đang mở
        elif WINDOW is not None:
            UI.push(WINDOW, js)
    except Exception:
        pass


def _customer_machines():
    """Tên các máy đang làm đơn của KHÁCH (chế độ API đang chạy) hoặc vừa dừng giữa đơn và đang GIỮ nguyên màn hình chờ người kiểm tra —
    màn hình các máy này có thể đang hiện tài khoản, mã OTP của khách."""
    return [c["name"] for c in RUNNER.customers()]


def _customer_conflict(name):
    """`name` có phải (hoặc đang trỏ vào) một máy của khách không → tên máy của khách đó, hoặc None. So theo MÁY THẬT ghi lúc bắt đầu chạy:
    cùng tên, cùng iPhone (UDID) hoặc cùng board (cổng) — nên gán lại UDID / đổi tên / xoá máy trong bảng cũng không lách được."""
    unknown = False
    try:
        udid = MGR._udid(name)
    except store.DataError:
        udid, unknown = None, True                   # không đọc được bảng gán: tên này CÓ THỂ đang trỏ vào iPhone của khách
    except Exception:
        udid = None
    hit = RUNNER.conflict(name, udid, MGR.board_map.get(name))
    if not hit and unknown:
        hit = next((c["name"] for c in RUNNER.customers()), None)
    if hit:
        return hit
    nav = MGR.sessions.get(name)                     # phiên đã mở sẵn cho tên này có thể đang trỏ vào iPhone / board KHÁC với bảng gán hiện tại
    if nav is not None:
        return RUNNER.conflict(None, getattr(getattr(nav, "e", None), "udid", None), getattr(getattr(nav, "h", None), "port", None))
    return None


def _orders_pool_of(name) -> str:
    """Mã pool của kịch bản NHẬN ĐƠN đầu tiên có pool trong các nhóm của máy `name` (khối `orders` của kịch bản); "" nếu không có."""
    for g in store.groups_of_device(name):
        for s in g.get("scripts") or []:
            if s.get("mode") == "orders":
                code = store.api_defaults(s.get("orders"))["pool"].strip()
                if code:
                    return code
    return ""


def _customer_hold(name):
    """`name` đang (hoặc trỏ vào cùng iPhone / board với) một máy làm đơn của khách / DỪNG CHỜ NGƯỜI KIỂM TRA → câu từ chối; không → None.
    Mọi thao tác thử trên giao diện (chạy bước, «Con trỏ», «Setup», «Danh mục») đều chạm màn hình — màn hình đang giữ để đối soát phải giữ nguyên."""
    hit = _customer_conflict(name)
    if not hit:
        return None
    why = RUNNER.hold_reason(hit)
    if hit == RUNNER.UNREAD:                         # (không có máy nào mang tên này để mà «kiểm tra xong»)
        return "Máy «%s»: %s — không thao tác lên máy này cho tới khi đọc lại được." % (name, why or "vừa không đọc được sổ đơn")
    return "Máy «%s» %s%s — không thao tác lên máy này cho tới khi người vận hành xử lý xong." % (
        name, ("đang DỪNG CHỜ NGƯỜI KIỂM TRA (%s)" % why) if why else "đang làm đơn của khách",
        "" if hit == name else " (cùng iPhone / board với máy «%s»)" % hit)


def _web_privacy(name):
    """Chế độ WEB (`--web`): trang có thể đang được AI điều khiển qua trình duyệt → áp CÙNG luật riêng tư với cầu nối AI (control.AppHost.eyes):
    không chụp màn hình máy đang làm đơn của khách / đang giữ chờ kiểm tra. Trả câu từ chối, hoặc None nếu chụp được.
    Cửa sổ app thật (không --web) không bị ảnh hưởng."""
    if WEBDEV is None:
        return None
    hit = _customer_conflict(name)
    if hit:
        return ("Máy «%s» đang nhận đơn của khách (hoặc đang dừng chờ kiểm tra sau đơn của khách)%s — chế độ web không chụp màn hình lúc này "
                "(tránh lộ thông tin của khách). Xem trực tiếp trên máy, hoặc mở app dạng cửa sổ."
                % (name, "" if hit == name else " — cùng iPhone / board với máy «%s»" % hit))
    return None


def _web_hold(name):
    """Chế độ WEB: giao diện web KHÔNG được bấm / gõ / thử bước lên máy của khách (đang làm đơn hoặc đang dừng chờ kiểm tra) — như AI / dòng
    lệnh: màn hình phải giữ nguyên để đối soát, và «chờ chữ / kiểm chữ» sẽ thành cách dò nội dung màn hình. Trả câu từ chối hoặc None."""
    if WEBDEV is None:
        return None
    hit = _customer_conflict(name)
    if hit:
        why = RUNNER.hold_reason(hit)
        return ("Máy «%s» %s%s — chế độ web không điều khiển máy này cho tới khi người vận hành xử lý xong (ở app dạng cửa sổ)."
                % (name, ("đang DỪNG CHỜ NGƯỜI KIỂM TRA (%s)" % why) if why else "đang làm đơn của khách",
                   "" if hit == name else " (cùng iPhone / board với máy «%s»)" % hit))
    return None


# Chế độ WEB, khi đang có máy của khách: CHỈ các lệnh dưới đây được gọi (xem / chạy-dừng máy khác / sửa nhóm). Mọi lệnh khác — đổi bảng gán
# iPhone, xoá máy, nạp / xoá board, dò máy, khởi động lại, xoá nhóm, đổi gateway / cầu nối AI, cài đặt… — bị từ chối cho tới khi xử lý xong,
# vì chúng có thể làm mất dấu máy của khách hoặc gỡ trạng thái giữ. Lệnh mới thêm vào Api mặc định KHÔNG nằm trong danh sách này.
WEB_SAFE_WITH_CUSTOMERS = frozenset((
    "sys_overview", "reload_ui", "list_devices", "ios_list", "rescan", "esp_scan", "esp_why_empty", "esp_missing",
    "screenshot", "ble_status", "run_step", "test_flow", "test_api_steps",            # tự kiểm theo máy thật (_web_privacy / _web_hold)
    "groups_list", "group_save", "group_add_device", "group_remove_device",
    "group_run", "group_stop", "machine_run", "machine_pause", "machine_resume", "machine_stop", "machine_ack", "stop_all",
    "run_status", "run_log", "history_live", "history_machine", "history_orders", "history_order", "gateway_get", "gateway_test", "gateway_pools", "gateway_pool", "gateway_sync", "ai_info",
    "telegram_get", "ai_screen_get",                                                   # chỉ đọc, không có mã bot / API key
    "wallet_list", "wallet_ledger",                                                    # chỉ đọc ví (không bao giờ có mật khẩu Apple ID)
))


WEB_NO_ORDERS = ("Chế độ web là bản dev (trang có thể đang do AI điều khiển) nên KHÔNG chạy đơn của khách. Nhận đơn từ web nạp chỉ chạy ở app dạng "
                 "cửa sổ: tắt bản web rồi chạy `python app/gui.py` (không kèm --web).")


def _web_gate(method):
    """Cổng chặn của chế độ web (webdev gọi trước MỌI lệnh): None = cho qua, hoặc câu từ chối."""
    if method in WEB_SAFE_WITH_CUSTOMERS:
        return None
    busy = _customer_machines()
    if busy:
        return ("Đang có máy làm đơn của khách / dừng chờ kiểm tra (%s) — chế độ web tạm khoá lệnh «%s» cho tới khi xử lý xong các máy đó "
                "(đối soát ở app dạng cửa sổ)." % (", ".join(busy), method))
    return None


def _origin(url):
    """«giao thức://máy chủ:cổng» của một địa chỉ (chữ thường) — để biết hai địa chỉ web nạp có cùng MỘT máy chủ không."""
    import urllib.parse
    try:
        u = urllib.parse.urlsplit((url or "").strip())
        return ("%s://%s" % (u.scheme, u.netloc)).lower()
    except ValueError:
        return ""


def _gateway():
    """Khách gọi web nạp theo cấu hình đã lưu (ném GatewayError nếu chưa cấu hình). Tệp cài đặt không đọc được → GatewayError «settings_unreadable»
    (mọi nơi gọi đã xử lý GatewayError), KHÔNG phải «chưa cấu hình»."""
    try:
        s = store.get_settings()
    except store.DataError as e:
        raise GatewayError(0, "settings_unreadable", str(e)) from e
    return Gateway(s.get("gateway_url") or "", s.get("gateway_key") or "")


# chạy kịch bản nhóm / nhận đơn từ gateway; mỗi máy một worker, dừng độc lập
RUNNER = Runner(MGR.session, gateway_factory=_gateway, journal=jobflow.Journal(store.DATA_DIR),
                on_log=lambda entry: _push("window.__runLog && window.__runLog(%s)" % json.dumps(entry)))
RUNNER.history = HISTORY
# Thông báo Telegram cho admin (máy dừng chờ admin, đơn cần đối soát, bước lỗi, board / Bluetooth mất kết nối) — xem notify.py
TELEGRAM = notify.Telegram(store.get_settings)
RUNNER.alert = TELEGRAM.notify
def _ident_now(name):
    """iPhone + cổng board mà tên `name` sẽ DÙNG THẬT nếu chạy ngay bây giờ: phiên đã mở sẵn (nếu có), không thì theo bảng gán."""
    nav = MGR.sessions.get(name)
    udid = getattr(getattr(nav, "e", None), "udid", None) if nav is not None else None
    port = getattr(getattr(nav, "h", None), "port", None) if nav is not None else None
    return (udid or MGR._udid(name), port or MGR.board_map.get(name))


RUNNER.ident = _ident_now       # máy thật (iPhone + cổng board) ghi lại lúc bắt đầu chạy


# Máy chủ điều khiển cho AI (MCP) + dòng lệnh `farm` — tạo trong main() (cần đối tượng Api).
CONTROL = None

# Sổ «ai đang dùng cổng serial của máy nào»: AI / dòng lệnh, thao tác thử trên giao diện, và bộ chạy đều xin qua đây
# (cùng một khoá) → không bao giờ có hai bên cùng điều khiển một máy.
CLAIMS = control.Claims(running=RUNNER.is_running)


def _in_use():
    """Mọi máy mà cổng serial đang có người dùng: đang chạy kịch bản/đơn, hoặc đang được điều khiển tay (AI / giao diện)."""
    return set(RUNNER.running_names()) | set(CLAIMS.names())


def _driver_job():
    """Câu báo khi đang cài / gỡ driver board (cổng COM có thể mất giữa chừng), hoặc None."""
    j = sysinfo.current_job()
    if j and j.get("name") in ("esp-driver", "elevated"):
        return "Đang %s — chờ xong rồi mới làm (cổng COM của board có thể mất giữa chừng)." % j.get("label")
    return None


def _busy(name=None):
    """Lý do KHÔNG được đụng cổng serial lúc này (None = được). name=None: xét mọi máy."""
    drv = _driver_job()
    if drv:
        return drv
    running = RUNNER.running_names()
    held = CLAIMS.names()
    if name is None and running:
        return "Đang có máy chạy (%s) — dừng các máy đó trước." % ", ".join(running)
    if name is None and held:
        return "Đang có máy được điều khiển tay — AI / dòng lệnh / thao tác thử (%s) — chờ lệnh đó xong." % ", ".join(held)
    if name is not None and name in running:
        return f"Máy «{name}» đang chạy — dừng máy đó trước."
    if name is not None and name in held:
        return f"Máy «{name}» đang được điều khiển tay (AI / dòng lệnh / thao tác thử) — chờ lệnh đó xong."
    return None


_IOS_SEEN = {"at": None, "udids": None}


def _ios_udids(max_age=20.0):
    """UDID (dạng chuẩn) của các iPhone đang cắm USB (iPhone chỉ thấy qua Wi-Fi không tính: không chụp màn hình ổn định được).
    Hỏi usbmux phải mở một tiến trình con nên kết quả được NHỚ TẠM `max_age` giây (đồng hồ đơn điệu — chỉnh giờ máy không làm kẹt)."""
    now = time.monotonic()
    if _IOS_SEEN["udids"] is None or _IOS_SEEN["at"] is None or now - _IOS_SEEN["at"] > max_age:
        try:
            udids = {Runner.canon_udid(d.get("udid")) for d in ios.list_connected()
                     if d.get("udid") and str(d.get("connection") or "USB").upper() != "NETWORK"}
        except Exception:
            udids = set()
        _IOS_SEEN.update(at=now, udids=udids)
    return _IOS_SEEN["udids"]


# Cổng / máy đang BẢO TRÌ (nạp / xoá firmware, dò máy): cổng serial bận nhưng không qua sổ CLAIMS → luồng tự báo phải biết để không báo «rảnh».
MAINT = set()


# bộ chạy chỉ tự khởi động lại phần nhận iPhone DÙNG CHUNG của «Apple Devices» (usbheal) khi không có việc nào ngoài nó đang dùng iPhone:
# điều khiển tay (AI / dòng lệnh / thao tác thử), bảo trì, cài / gỡ driver
RUNNER.usb_busy = lambda: bool(CLAIMS.names()) or bool(MAINT) or bool(_driver_job())


def _auto_launch(name, g, sc, auto):
    """(Runner.launch) Web nạp đã chốt đơn máy `name` đang giữ → chạy lại kịch bản nhận đơn `sc` để máy tự dọn rồi nhận đơn tiếp. Cùng cổng với nút «Chạy lại»: không khi
    đang quét / nạp / dò board, cài driver, hay máy đang có người / AI dùng. Trả (đã chạy?, vì sao chưa) — nhịp sau tự thử lại, không báo hỏng."""
    port = MGR.board_map.get(name)
    if not MGR.scan_idle.is_set() or "*" in MAINT or (port and port in MAINT):
        return False, "đang quét / nạp board"
    if not port:
        return False, "không thấy board của máy (cáp USB / nguồn, hoặc bấm «Quét board») — thấy lại là tự chạy"
    why = _driver_job() or store.rename_block(name)
    if why:
        return False, why
    return CLAIMS.start([name], lambda: RUNNER.start_machine(name, g, sc, auto=auto))


RUNNER.launch = _auto_launch


REOPEN_LOCK = 1.0       # giây chờ MGR.lock (đang nạp / xoá board, mở phiên máy khác…): không được thì để nhịp sau
REOPEN_ROUND = 8.0      # giây tối đa cho một lượt tìm + mở lại…
REOPEN_PORT = 2.5       # …và cho mỗi cổng (board vừa bật nguồn cần ~1 giây mới trả lời)
_REOPEN_ASKED = {}      # máy → các cổng KHÁC đã hỏi từ lúc board rớt, hỏi lâu nhất đứng trước (dưới MGR.lock): một lượt không đủ giờ hỏi hết


def _board_reopen(name, nav, error, stopped):
    """(Runner.reopen_board) Cổng serial trong phiên của máy RẢNH `name` đã chết (`error`: câu lỗi) → đóng handle cũ, mở lại đúng board mang tên `name`: cổng cũ
    trước, rồi cổng khác (cắm lại có thể đổi số COM), mỗi lượt hỏi tiếp từ chỗ lượt trước dừng. True = board đã tự xưng đúng tên; chưa được → cổng để đóng, nhịp sau thử lại.
    Giữ MGR.lock suốt lượt: không lượt quét nào bắt đầu, không phiên nào mở cổng xen vào. KHÔNG hỏi vào cổng máy khác đang giữ: phiên còn mở cổng, máy đang
    chạy / đang được điều khiển / đang giữ đơn khách, cổng đang bảo trì."""
    h = getattr(nav, "h", None)
    if not hasattr(h, "reopen") or _driver_job():
        return False
    holding = {c["name"] for c in RUNNER.customers() if c["hold"]}
    if not MGR.lock.acquire(timeout=REOPEN_LOCK):
        return False
    port = None
    try:
        if stopped() or not MGR.scan_idle.is_set() or "*" in MAINT or MGR.sessions.get(name) is not nav:
            return False
        taken = set(MAINT) | {MGR.board_map.get(n) for n in (_in_use() | holding) - {name}}
        taken |= {getattr(s.h, "port", None) for n, s in list(MGR.sessions.items()) if n != name and not getattr(s.h, "lost", None)}
        h.drop(error)
        present = [b["port"] for b in esp.list_boards()]
        known = set(MGR.board_map.values())          # cổng ghi là của board khác: thử sau cùng (bảng quét có thể đã cũ)
        end = time.time() + REOPEN_ROUND
        asked = _REOPEN_ASKED.setdefault(name, [])
        rest = [p for p in dict.fromkeys([MGR.board_map.get(name), MGR.last_port.get(name), *sorted(present, key=lambda q: q in known)]) if p != h.port]
        for p in [h.port, *sorted(rest, key=lambda q: asked.index(q) if q in asked else -1)]:
            if p not in present or p in taken:
                continue
            if stopped() or time.time() > end - REOPEN_PORT:       # không đủ giờ hỏi trọn một cổng → để lượt sau
                break
            if p != h.port:
                asked[:] = [q for q in asked if q != p] + [p]
            try:
                heard = h.reopen(p, name, min(end, time.time() + REOPEN_PORT), stopped)
            except Exception:                        # chưa mở được (board chưa lên hẳn, chương trình khác đang giữ) / rớt nữa giữa lúc hỏi
                continue
            if heard == name:
                port = p
                break
            if heard and MGR.board_map.get(name) == p:
                MGR.board_map.pop(name)              # cổng này nay là board KHÁC → thôi giữ chỗ (hai board đổi cổng cho nhau: máy kia còn tìm được board của nó)
        if port is None:
            return False
        _REOPEN_ASKED.pop(name, None)
        for n in [n for n, q in MGR.board_map.items() if q == port and n != name]:
            MGR.board_map.pop(n)
            MGR.ble_map.pop(n, None)
        MGR.board_map[name] = MGR.last_port[name] = port
        try:
            if "ble=connected" in h.status():        # (chưa nối thì để nguyên: iPhone đang nối lại sau khi board bật nguồn, preflight chờ)
                MGR.ble_map[name] = True
        except Exception:
            pass                                     # rớt nữa ngay: nhịp sau của vòng chờ thấy
        ble = MGR.ble_map.get(name)
    finally:
        MGR.lock.release()
    _push("window.__devBoard && window.__devBoard(%s)" % json.dumps({"name": name, "port": port, "ble": ble}))
    return True


RUNNER.reopen_board = _board_reopen


class _Maint:
    """with _Maint(port) / _Maint("*"): đánh dấu cổng (hoặc MỌI máy) đang bảo trì trong lúc làm."""
    def __init__(self, what):
        self.what = what

    def __enter__(self):
        MAINT.add(self.what)

    def __exit__(self, *exc):
        MAINT.discard(self.what)
        return False


# ---- đổi tên máy (nạp firmware tên khác): dữ liệu của máy đi theo board ----
# Dấu store.rename_pending() ghi TRƯỚC lệnh nạp, xoá khi mọi bước đã xong. Còn dấu → mỗi lần gặp chốt chặn thử làm nốt rồi mới từ chối.
_RENAMING = threading.RLock()       # một lần đổi tên / làm nốt một lúc; esp_flash giữ suốt lúc nạp
RENAME_SCAN_WAIT = 20.0             # giây chờ lượt quét board xong rồi mới hỏi tên board trên cổng


def _rename_keeps(p):
    """Câu nói việc dở được nhớ ở đâu: tệp dấu trên đĩa, hay chỉ trong bộ nhớ của app này (store.keep_rename)."""
    if p.get("unsaved"):
        return "chưa ghi được dấu app/data/%s nên ĐỪNG tắt app trước khi làm xong" % store.RENAME
    return "đóng mở lại app cũng được (dấu: app/data/%s)" % store.RENAME


def _rename_steps(p):
    """Chuyển dữ liệu của máy sang tên mới (board ĐÃ thấy mang tên mới). Mỗi bước gọi lại được. None = xong, đã xoá dấu; hoặc câu nói bước nào hỏng."""
    old, new = p["old"], p["new"]
    # ví TRƯỚC: hỏng ở đây thì tên mới chưa có iPhone gán, không chạy được — không bao giờ có máy chạy mà ví còn ở tên kia
    for what, fn in (("ví", lambda: wallets.rename(old, new)), ("bảng gán iPhone", lambda: store.rename_device(old, new)),
                     ("nhóm máy", lambda: store.rename_in_groups(old, new)), ("trạng thái «đang dừng»", lambda: RUNNER.rename_parked(old, new)),
                     # (sau bảng gán: sổ hỏng đúng lúc này thì dấu ghi theo tên đang có trong bảng gán, chỗ này chuyển nốt)
                     ("dấu «chưa rõ có giữ đơn khách»", lambda: RUNNER.journal and RUNNER.journal.rename_unsure(old, new)),
                     ("xoá dấu đổi tên", store.clear_rename)):
        try:
            fn()
        except Exception as e:
            try:
                at = [w["machine"] for w in wallets.all_wallets() if w["machine"] in (old, new)]
                at = "Ví đang ở tên «%s»." % "», «".join(at) if at else "Máy không có ví."
            except Exception:
                at = "Ví đang ở tên «%s»." % (old if what == "ví" else new)
            return ("Đổi tên máy còn dở: Board ĐÃ mang tên mới «%s», dữ liệu CHƯA chuyển xong: bước «%s» hỏng — %s %s Hai tên «%s» và «%s» tạm khoá. Đóng chương trình đang giữ tệp "
                    "(hoặc sửa điều vừa nêu) rồi bấm lại một lệnh trên máy đó — app tự làm nốt; %s."
                    % (new, what, store.err_text(e).rstrip(".") + ".", at, old, new, _rename_keeps(p)))
    RUNNER._log(new, "Đổi tên máy «%s» → «%s»: đã chuyển xong ví, bảng gán iPhone, nhóm" % (old, new), "ok")
    return None


def _rename_ask(p):
    """Board đang đổi tên dở giờ mang tên nào: hỏi thẳng board (không tin bảng quét cũ). None = chưa hỏi được / không phải board đó."""
    if not MGR.scan_idle.is_set():
        return None
    used = {MGR.board_map.get(n) for n in _in_use()} | MAINT
    for port in dict.fromkeys((MGR.board_map.get(p["new"]), MGR.board_map.get(p["old"]), p.get("port"))):
        if port and port not in used and "*" not in used:
            name = esp.probe(port).get("name")
            if name in (p["old"], p["new"]):
                return name
    return None


def _rename_finish(seen=None, ask=True):
    """Thử làm nốt việc đổi tên dở. None = không còn gì dở; hoặc câu nói vì sao còn kẹt + cách gỡ. `seen`: tên vừa ĐỌC ĐƯỢC từ board; `ask`: được hỏi board."""
    try:
        p = store.rename_pending()
        if p is None:
            return None
        if not _RENAMING.acquire(blocking=False):
            return store.rename_block() or None            # đang nạp / luồng khác đang làm nốt
        try:
            p = store.rename_pending(patient=True)         # (đọc để ghi)
            if p is None:
                return None
            if p.get("unsaved"):                           # dấu mới chỉ ở trong bộ nhớ → thử đưa xuống đĩa; vẫn không được thì cứ làm tiếp theo cặp tên đó
                try:
                    p = store.save_rename(p["old"], p["new"], p.get("port"), p.get("flashed"))
                except (store.DataError, OSError):
                    pass
            if not p.get("flashed"):
                name = seen or (_rename_ask(p) if ask else None)
                if name == p["old"]:                       # board chưa hề đổi tên: chưa chuyển gì (chỉ chuyển sau khi có «flashed») → chỉ việc bỏ dấu
                    store.clear_rename()
                    return None
                if name != p["new"]:
                    return ("Lần nạp đổi tên «%s» → «%s» chưa rõ kết quả (board chưa trả lời tên) — hai tên này tạm khoá, chưa chuyển dữ liệu gì. Cách gỡ: cắm lại "
                            "board (cổng %s), bấm «Quét lại» ở trang ESP32; board vẫn im thì nạp lại firmware cho board đó với tên «%s» (hoặc «%s» để giữ tên cũ); %s."
                            % (p["old"], p["new"], p.get("port") or "?", p["new"], p["old"], _rename_keeps(p)))
                try:
                    p = store.save_rename(p["old"], p["new"], p.get("port"), flashed=True)      # nằm trên đĩa rồi mới chuyển
                except (store.DataError, OSError):
                    if not p.get("unsaved"):
                        raise
                    store.keep_rename(p["old"], p["new"], p.get("port"), flashed=True)          # (chỉ có trong bộ nhớ: ghi được hay không cũng chuyển theo cặp tên này)
                    p = store.rename_pending() or p
            return _rename_steps(p)
        finally:
            _RENAMING.release()
    except store.DataCorrupt:
        return store.rename_block() or None
    except (store.DataError, OSError) as e:
        return "%s Việc đổi tên máy còn dở (dấu: app/data/%s) — thử lại sau ít giây." % (store.err_text(e).rstrip(".") + ".", store.RENAME)


def _rename_gate(*names):
    """Chốt chặn: máy `names` đang đổi tên dở → THỬ làm nốt; vẫn dở thì trả câu từ chối. None = dùng được. (Không gọi khi đang giữ khoá nào.)"""
    if not any(store.rename_block(n) for n in names):
        return None
    why = _rename_finish()
    return why if why and any(store.rename_block(n) for n in names) else None


def _rename_stray(name):
    """`name` là tên MỚI của lần đổi tên dở mà danh sách máy đang có riêng một dòng mang tên đó (bên cạnh dòng của tên cũ) → việc đổi tên không xong được chừng nào
    dòng đó còn: trả TÊN CŨ. Không phải vậy / không đọc được → None (vẫn chặn). Gọi khi ĐANG GIỮ _RENAMING, và giữ tiếp tới khi làm nốt xong: buông giữa chừng thì
    lệnh khác làm nốt trước, dòng mang tên đó thành MÁY THẬT."""
    try:
        p = store.rename_pending() or {}
        names = {d["name"] for d in store.get_devices()} if p.get("new") == name else ()
    except store.DataError:
        return None
    return p["old"] if name in names and p["old"] in names else None


def _stray_note(old, name):
    """Vừa gỡ dòng cũ mang tên `name` chắn việc đổi tên «old» → «name» (đang giữ _RENAMING): làm nốt ngay, trả lời nói rõ «name» trong danh sách bây giờ là gì."""
    left = _rename_finish()                             # (chưa được thì lệnh sau trên máy đó thử lại)
    gone = "Đã gỡ dòng cũ mang tên «%s»; " % name
    if left:
        return gone + "việc đổi tên máy «%s» → «%s» vẫn CHƯA xong: %s" % (old, name, left)
    try:
        moved = name in {d["name"] for d in store.get_devices()}
    except store.DataError as e:
        return gone + "chưa đọc lại được danh sách máy (%s) — xem lại danh sách trước khi xoá gì thêm." % str(e).rstrip(".")
    if moved:
        return gone + "máy «%s» đã được đổi tên xong thành «%s» — «%s» trong danh sách bây giờ là máy đó, ĐỪNG xoá nữa." % (old, name, name)
    return gone + "board của máy «%s» vẫn mang tên «%s» nên không đổi tên nữa, dữ liệu của máy giữ nguyên." % (old, old)


def _rename_boot():
    """App vừa mở: làm nốt việc đổi tên dở (chưa hỏi board — giao diện sắp quét). Không bao giờ làm app không mở được. Trả lời cảnh báo hoặc None."""
    try:
        why = _rename_finish(ask=False)
    except Exception as e:
        why = "chưa kiểm được việc đổi tên máy dở (%s)" % store.err_text(e)
    if why:
        _ui_log(why, "bad", APP_NAME)
    return why


def _other_board(name, port):
    """Cổng của một board KHÁC (không phải ở `port`) đang mang tên `name`, hoặc None. Bảng quét có thể vừa bị xoá để quét lại, hoặc chưa kịp có board vừa nạp →
    hỏi thẳng board ở các cổng nhớ lần cuối của tên đó (cổng thấy lúc quét, cổng vừa nạp)."""
    MGR.scan_idle.wait(RENAME_SCAN_WAIT)
    q = MGR.board_map.get(name)
    if q and q != port:
        return q
    used = {MGR.board_map.get(n) for n in _in_use()} | MAINT
    for q in dict.fromkeys((MGR.last_port.get(name), MGR.flashed.get(name))):
        if q and q != port and q not in used and "*" not in used and esp.probe(q).get("name") == name:
            return q
    return None


def _board_name(port, want):
    """(tên board đang ở cổng, None) hoặc (None, vì sao chưa nạp được). Tên None = board trắng / không trả lời. Hỏi THẲNG board: bảng quét có thể đã cũ (đổi
    board ở cùng cổng) mà chuyển nhầm dữ liệu của máy khác là mất ví."""
    if not MGR.scan_idle.wait(RENAME_SCAN_WAIT):
        return None, "Đang quét board — chờ quét xong rồi nạp. Chưa nạp gì."
    known = next((n for n, q in list(MGR.board_map.items()) if q == port), None)
    if known in MGR.sessions:
        # phiên đang giữ cổng, mở từ TRƯỚC khi board bị rút: board cắm ở cổng này bây giờ có thể là board khác (vd vừa thay board hỏng) → đóng phiên (máy
        # đang rảnh — _port_guard) rồi mới hỏi được
        with MGR.lock:
            nav = None if known in _in_use() else MGR.sessions.pop(known, None)
        if nav is None:
            return known, None
        try: nav.close()
        except Exception: pass
    for _ in range(2):
        r = esp.probe(port)
        if r.get("name"):
            return str(r["name"]), None
        if r.get("error"):
            return None, "Không mở được cổng %s để hỏi tên board (%s) — có chương trình khác đang giữ, hoặc board vừa rút? Chưa nạp gì." % (port, r["error"])
    if known and known != want:
        return None, ("Cổng %s được ghi là máy «%s» nhưng board không trả lời nên không chắc là board nào. Muốn giữ dữ liệu của «%s»: nạp lại đúng tên «%s» trước, chạy "
                      "được rồi mới đổi tên. Là board khác vừa cắm vào: bấm «Quét lại» rồi nạp. Chưa nạp gì." % (port, known, known, known))
    return None, None


def _rename_precheck(old, new, port):
    """Nạp tên `new` lên board đang mang tên `old` được chưa → (vì sao chưa | None = đủ, có phải THAY BOARD không). Nạp không lùi được nên mọi thứ phải kiểm
    TRƯỚC; không đọc được tệp nào cũng là chưa đủ.
    THAY BOARD: `new` là máy sẵn có (có trong danh sách máy / có ví) còn tên `old` TRỐNG dữ liệu = board dự phòng lắp cho máy đó → không chuyển gì, không cần
    dấu. Còn lại là ĐỔI TÊN máy: dữ liệu của `old` sẽ chuyển sang `new` nên `new` phải chưa có gì."""
    try:
        devices = store.get_devices()
        groups = [g.get("name") or g["id"] for g in store.get_groups() if old in g.get("devices", [])]
        row = next((d for d in devices if d["name"] == new), None)
        taken = row is not None or wallets.get(new) is not None
        mine = (["đã gán iPhone"] if any(d["name"] == old and d.get("udid") for d in devices) else []) + wallets.traces(old)
        why = wallets.rename_problem(new)
        purse = wallets.get(old)
    except (store.DataError, wallets.WalletError) as e:
        return str(e).rstrip("."), False
    mine += ["nằm trong nhóm «%s»" % "», «".join(groups)] if groups else []
    mine += ["đang dừng để xử lý tay"] if RUNNER.is_parked(old) else []
    swap = taken and not mine
    if taken and mine:
        why = why or "tên «%s» đã có trong danh sách máy (%s) — xoá máy đó nếu không còn dùng, hoặc chọn tên khác" % (
            new, "đã gán iPhone" if row and row.get("udid") else "chưa gán iPhone")
        return ("%s. Tên «%s» của board này cũng đang có dữ liệu (%s): muốn dùng board này thay board của máy «%s» thì «Xoá sạch» board, hoặc gỡ dữ liệu của tên «%s» "
                "trước, rồi nạp" % (why, old, "; ".join(mine), new, old)), False
    if why and not swap:
        return why, False
    if purse and purse["held"]:
        # lệnh nhả / trừ khoản này web gửi sau vẫn ghi TÊN CŨ (không còn ví) → số dư ở tên mới sai mãi. Cùng luật với «Bỏ ví».
        return "ví của máy «%s» đang tạm giữ %s cho đơn chờ đối soát — chờ admin chốt đơn đó rồi mới đổi tên" % (old, purse["held_text"]), False
    other = _other_board(new, port)
    if other:
        return "một board khác (cổng %s) đang mang tên «%s» (đã rút / đổi board đó thì bấm «Quét lại» trước)" % (other, new), False
    for n in (old, new):
        owed = RUNNER.owes(n)
        why = owed or (RUNNER.hold_reason(n) and "máy «%s» đang dừng chờ người kiểm tra (%s)" % (n, RUNNER.hold_reason(n)))
        if owed and swap and n == new and not RUNNER._journal_unread():
            # board của máy này đang hỏng (nên mới thay) → «Chạy lại kịch bản» của owes() là lời không làm được
            why = ("%s — đối soát / kết thúc đơn đó ở web nạp (máy đang dừng chờ kiểm tra thì bấm «Đã kiểm tra xong»). Sổ đơn của tool chỉ bỏ mục này khi máy chạy lại được: "
                   "board cũ hỏng hẳn thì «Xoá sạch» board dự phòng này rồi nạp tên «%s» — đường đó KHÔNG kiểm đơn dở, người vận hành tự chịu trách nhiệm đã đối soát"
                   % (owed.rsplit(" — ", 1)[0], new))
        if why:
            return why, False
    return _rename_in_use(old, new), swap


def _swap_done(old, new):
    """Board dự phòng (tên cũ `old`) vừa thành board của máy `new`. Bỏ mọi phiên / cổng còn nhớ của hai tên (của `new` là của board HỎNG) để lượt quét sau nhận
    board mới; gỡ dòng chỉ-có-tên của `old`, không thì trang ESP32 báo mãi một «board mất». Không đụng dữ liệu của `new`. Trả các câu thêm vào nhật ký nạp."""
    with MGR.lock:
        for n in (old, new):
            nav = MGR.sessions.pop(n, None)
            for m in (MGR.board_map, MGR.ble_map, MGR.last_port):
                m.pop(n, None)
            if nav:
                try: nav.close()
                except Exception: pass
    said = ["Board này giờ là board của máy «%s» (trước mang tên «%s») — ví, iPhone, nhóm của máy giữ nguyên. Bluetooth ghép theo từng board: iPhone của máy phải ghép "
            "nối với board này." % (new, old)]
    try:
        store.drop_bare_device(old)
        left = any(d["name"] == old for d in store.get_devices())
    except (store.DataError, OSError) as e:
        said.append("Chưa gỡ được tên cũ «%s» khỏi danh sách máy (%s) — tên đó còn hiện là board mất kết nối; xoá máy «%s» ở trang Thiết bị." % (old, store.err_text(e).rstrip("."), old))
    else:
        if not left:
            RUNNER.forget_parked(old)                # tên cũ không còn máy nào
        else:                                        # dòng có nhãn người dùng đặt (hoặc vừa được gán iPhone trong lúc nạp): không tự xoá
            said.append("Tên cũ «%s» còn trong danh sách máy (dòng đó không chỉ có tên) — không dùng nữa thì xoá ở trang Thiết bị." % old)
    return said


def _rename_in_use(*names):
    with RUNNER.lock:                                      # start_machine đọc dấu + ghi máy vào danh sách chạy trong CÙNG khoá này
        busy = set(RUNNER.running_names())
    hit = [n for n in names if n in busy or n in CLAIMS.names()]
    return "máy «%s» đang chạy / đang được điều khiển" % hit[0] if hit else None


def _note_ble(name, status):
    """Ghi trạng thái Bluetooth vừa ĐỌC ĐƯỢC từ board (chuỗi trạng thái của firmware) vào MGR.ble_map — để luồng tự báo không dựa mãi
    vào kết quả của lượt quét board trước đó (vd vừa bấm «Huỷ kết nối BT» thì máy không còn được báo là rảnh)."""
    text = str(status or "")
    if "ble=connected" in text:
        MGR.ble_map[name] = True
    elif "ble=" in text:
        MGR.ble_map[name] = False


def _owes_order(name):
    """Máy còn ĐƠN DỞ trong sổ (jobflow.Journal — bền qua lần khởi động lại): đã nhận đơn mà chưa báo xong kết quả. Trạng thái «dừng chờ
    kiểm tra» chỉ nằm trong bộ nhớ, nên sau khi app khởi động lại đây là dấu vết duy nhất cho biết máy chưa được phép coi là rảnh."""
    j = RUNNER.journal
    if j is None:
        return False
    try:
        e = j.peek(name) if hasattr(j, "peek") else j.get(name)      # peek: đọc CHẶT (sổ hỏng thì ném lỗi, không trả «không có gì»)
    except Exception:
        return True                                  # không đọc được sổ → không dám nói máy rảnh
    return bool(e and e.get("job") and not e.get("delivered"))


def _presence_facts():
    """Dữ kiện cho luồng TỰ BÁO GATEWAY (presence.build): mọi máy + mọi nhóm. Không đụng cổng serial, không chụp màn hình.
    Trả None = «lúc này chưa có dữ kiện ổn định, bỏ nhịp này» (đang quét board: bảng board / Bluetooth đang được dựng lại).
    Tệp máy / nhóm không đọc được thì NÉM LỖI (không coi như «không còn máy / kịch bản nào» — web nạp sẽ xoá sạch theo)."""
    if not MGR.scan_idle.is_set():
        return None
    devices = store.get_devices_strict()
    groups = store.get_groups_strict()
    run = RUNNER.status()
    claimed = set(CLAIMS.names())
    ios_now = _ios_udids()
    out, seen = [], set()

    def fact(name, label, udid):
        w = run.get(name) or {}
        port = MGR.board_map.get(name)
        running, mode = bool(w.get("running")), w.get("mode")
        hold = bool(RUNNER.hold_reason(name)) or (not running and _owes_order(name))
        # Tên này có thể đang trỏ vào CÙNG iPhone / board với một máy của khách dưới tên khác (bộ chạy cũng xét theo máy thật, xem
        # Runner.conflict): máy thật đó đang giữ / đang làm đơn thì tên này cũng không rảnh.
        other = _customer_conflict(name)
        if other and other != name:
            if RUNNER.hold_reason(other):
                hold = True
            else:
                running, mode = True, "api"
        return {"name": name, "label": label, "udid": bool(udid),
                # board đã quét thấy VÀ cổng còn đó (rút dây thì tệp cổng biến mất, không cần chờ lượt quét sau)
                "board_online": bool(port) and (not str(port).startswith("/") or os.path.exists(port)),
                "ios_connected": bool(udid) and Runner.canon_udid(udid) in ios_now,
                "ble": MGR.ble_map.get(name),
                "running": running, "run_mode": mode, "shaky": bool(w.get("shaky")),
                "run_group_id": w.get("group_id"), "run_script_id": w.get("script_id"),
                "run_group": w.get("group_name"), "run_script": w.get("script_name"), "iter": w.get("iter"),
                "parked": RUNNER.is_parked(name), "hold": hold, "hold_note": RUNNER.watch_text(name), "unsure": bool(w.get("unsure")), "renaming": bool(store.rename_block(name)),
                "claimed": name in claimed or "*" in MAINT or (bool(port) and port in MAINT)}

    for d in devices:
        seen.add(d["name"])
        out.append(fact(d["name"], d.get("label") or "", d.get("udid")))
    for name in list(MGR.board_map):
        if name not in seen:
            out.append(fact(name, "", None))
    return out, groups


def _presence_tool():
    """Tool này là gì và có đang nhận đơn của khách không (bản web dev thì KHÔNG — web nạp phải biết để không trông vào máy của nó)."""
    import socket
    # host: tên máy tính — trang tool của web nạp hiện kèm mã bản tool để người quản trị nhận ra máy tính nào
    return {"app": "iphone-farm", "mode": "web" if WEBDEV is not None else "desktop", "accepting": bool(RUNNER.allow_api), "host": (socket.gethostname() or "")[:80]}


def _ledger_alert(*a):
    """Tin «sổ ví hỏng» cho admin. Chưa đọc được cài đặt Telegram lần nào → ném: luồng tự báo thử lại ở nhịp sau và CHƯA ghi dấu «đã báo» (tin chỉ nằm trong hàng
    chờ của notify thì tắt app là mất, mà dấu trên đĩa làm lần mở sau không báo lại)."""
    if RUNNER.alert is not None:
        if RUNNER.alert == TELEGRAM.notify:
            TELEGRAM.config()
        RUNNER.alert(*a)


# Luồng tự báo cho gateway: máy nào rảnh ở kịch bản nào + danh mục kịch bản (chạy trong main()).
PRESENCE = presence.Reporter(_gateway, _presence_facts, _presence_tool, wallets=wallets,     # kèm ví của các máy (tool quản lý)
                             log=lambda text: _ui_log(text, "bad", "Sổ ví"), alert=_ledger_alert)
yenmark.on_error = lambda text: _ui_log(text, "bad", "Bộ đọc chữ")       # (chỉ xếp hàng cho giao diện, không chờ — nơi gọi đang giữ khoá đọc chữ)
_PRESENCE_LOCK = None           # tệp khoá đang giữ: mỗi bản cài chỉ MỘT tiến trình được báo cho gateway
PRESENCE_RETRY = 5.0            # tiến trình chưa lấy được khoá thử lại mỗi bấy nhiêu giây (xem _watch_presence_lock)


LINK_EVERY = 20.0               # giây: nhịp hỏi board của các máy đang mở (rảnh) xem board / Bluetooth còn không
LINK_CONFIRM = 2                # phải thấy trạng thái MỚI chừng này nhịp liền mới tin (board vừa khởi động lại / BLE đang nối lại thì chập chờn)
_LINK = {}                      # tên máy -> {"base": (board trả lời?, Bluetooth đã nối?), "cand": trạng thái mới đang chờ xác nhận, "n": số nhịp, "quiet": đến lúc}
_LINK_LOCK = threading.Lock()


def _link_quiet(names=None, secs=120.0):
    """Người vận hành VỪA tự làm board / Bluetooth đổi trạng thái (khởi động lại board, huỷ kết nối BT, nạp firmware, gán máy, quét lại):
    trong `secs` giây tới không báo «mất kết nối» cho các máy đó (None = mọi máy), và quên trạng thái cũ để học lại từ đầu."""
    until = time.time() + secs
    with _LINK_LOCK:
        for n in (list(_LINK) if names is None else names):
            _LINK[n] = {"base": None, "cand": None, "n": 0, "quiet": until}
        if names is None:
            _LINK["*"] = {"quiet": until}


def _link_probe(name):
    """Hỏi board của máy `name` NGAY (chỉ khi máy đã có phiên mở trong tiến trình này, đang rảnh, không ai đang dùng): trả (board trả lời?,
    Bluetooth đã nối?) hoặc None = lúc này không hỏi được (không đụng vào máy đang chạy / đang được điều khiển / đang nạp, quét)."""
    nav = MGR.sessions.get(name)
    if nav is None or RUNNER.is_running(name) or not MGR.scan_idle.is_set() or "*" in MAINT:
        return None
    if getattr(getattr(nav, "h", None), "port", None) in MAINT:
        return None
    if store.rename_block(name):                     # đang đổi tên dở: nhịp hỏi nền không tự đi hỏi board / chuyển dữ liệu (_Using thử làm nốt)
        return None
    with _Using(name, board_only=True) as why:
        if why:
            return None
        try:
            st = nav.h.status()
        except Exception:
            return (False, None)                     # cổng serial hỏng / đã rút
        if not st:
            return (False, None)                     # board không trả lời
        _note_ble(name, st)
        return (True, "ble=connected" in st)


def _link_watch(probe=None, alert=None, names=None, now=None):
    """Một nhịp: hỏi board của các máy đang mở, trạng thái XẤU ĐI (board không trả lời / Bluetooth rớt) giữ đủ LINK_CONFIRM nhịp thì báo một
    lần. Không báo trạng thái lúc mới mở, không báo khi người vận hành vừa tự làm đổi (xem _link_quiet). Trả bảng trạng thái (để test)."""
    probe = probe or _link_probe
    alert = alert or RUNNER._alert
    now = time.time() if now is None else now
    if names is None:
        names = list(MGR.sessions)
        with _LINK_LOCK:                        # phiên đã đóng (quét lại, nạp firmware…): quên trạng thái cũ, mở lại thì học lại từ đầu
            for n in [n for n in _LINK if n != "*" and n not in names]:
                del _LINK[n]
    for n in names:
        obs = probe(n)
        if obs is None:
            continue
        with _LINK_LOCK:
            rec = _LINK.setdefault(n, {"base": None, "cand": None, "n": 0, "quiet": 0.0})
            quiet = now < max(rec.get("quiet") or 0.0, (_LINK.get("*") or {}).get("quiet") or 0.0)
            if rec["base"] is None or obs == rec["base"]:
                rec.update(base=obs, cand=None, n=0)
                continue
            if obs == rec["cand"]:
                rec["n"] += 1
            else:
                rec["cand"], rec["n"] = obs, 1
            if rec["n"] < LINK_CONFIRM:
                continue
            old = rec["base"]
            rec.update(base=obs, cand=None, n=0)
        if quiet:
            continue
        if old[0] and not obs[0]:
            alert(n, "link", "board ESP32 của máy không còn trả lời (rút cáp USB / mất nguồn / board treo?)")
        elif obs[0] and old[1] is True and obs[1] is False:
            alert(n, "link", "Bluetooth giữa board ESP32 và iPhone bị rớt")
    return _LINK


def _start_link_watch():
    def loop():
        while True:
            time.sleep(LINK_EVERY)
            try:
                _link_watch()
            except Exception:
                pass
    threading.Thread(target=loop, name="link-watch", daemon=True).start()


def _start_presence():
    """Chạy luồng tự báo — nhưng chỉ ở MỘT tiến trình của bản cài này. App cửa sổ và bản web chạy cùng lúc dùng chung khoá Tool; hai bên
    cùng báo thì ghi đè lời báo của nhau (bên không giữ máy sẽ báo máy của bên kia là «chưa sẵn sàng» hoặc tệ hơn là «rảnh»).
    Tiến trình không lấy được khoá thì KHÔNG báo và nói rõ lý do ở dòng trạng thái."""
    global _PRESENCE_LOCK
    try:
        import fcntl

        def grab(f):
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:                 # Windows: khoá byte đầu của tệp bằng msvcrt (không chờ; tiến trình tắt thì hệ điều hành tự nhả)
        import msvcrt

        def grab(f):
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    if _PRESENCE_LOCK is None:
        try:
            os.makedirs(store.DATA_DIR, exist_ok=True)
            f = open(os.path.join(store.DATA_DIR, "presence.lock"), "a+")
            try:
                grab(f)
            except OSError:
                f.close()
                PRESENCE.disable("Một cửa sổ / tiến trình khác của app đang báo cho web nạp — tiến trình này chưa báo (tránh ghi đè lẫn nhau); "
                                 "khi tiến trình đó thoát, tiến trình này sẽ tự tiếp quản.")
                _watch_presence_lock(grab)
                return False
            _PRESENCE_LOCK = f            # giữ tệp mở suốt đời tiến trình; tiến trình tắt thì hệ điều hành tự nhả khoá
        except OSError:
            pass                          # không tạo được tệp khoá (đĩa chỉ đọc…): vẫn báo
    PRESENCE.start()
    return True


def _watch_presence_lock(grab):
    """Tiến trình KHÔNG lấy được khoá báo thì thử lại định kỳ: khi tiến trình đang giữ thoát (vd đóng cửa sổ rồi mở lại trong vài giây — tiến trình
    cũ chưa kịp nhả khoá lúc tiến trình mới khởi động) thì tiến trình này tiếp quản việc báo. Trước đây bỏ cuộc vĩnh viễn: shop coi tool đã ngắt
    kết nối, trang đơn không hiện «xếp hàng», máy không nhận đơn cho tới khi khởi động lại app."""
    global _PRESENCE_LOCK

    def run():
        global _PRESENCE_LOCK
        while _PRESENCE_LOCK is None:
            time.sleep(PRESENCE_RETRY)
            try:
                f = open(os.path.join(store.DATA_DIR, "presence.lock"), "a+")
            except OSError:
                continue
            try:
                grab(f)
            except OSError:
                f.close()
                continue
            _PRESENCE_LOCK = f
            PRESENCE.enable()
    threading.Thread(target=run, daemon=True, name="presence-lock-watch").start()


class _ai_helper:
    """Trong lúc chạy nút «Setup» / «Con trỏ»: gắn bộ cứu bước hỏng bằng AI (aiscreen.step_helper) vào máy — khi AI đã cấu hình; lời của AI
    ghi vào nhật ký của máy. Ra khỏi đoạn (kể cả vì lỗi) thì trả lại bộ cũ."""
    def __init__(self, name, nav):
        self.name, self.nav = name, nav

    def __enter__(self):
        self.saved = getattr(self.nav, "step_helper", None)
        try:
            h = aiscreen.step_helper(self.nav, store.get_settings, log=lambda t, k="": RUNNER._log(self.name, t, k))
        except Exception:
            h = None
        self.nav.step_helper = h
        return h

    def __exit__(self, *exc):
        self.nav.step_helper = self.saved
        return False


def _claim_ui(name, held_order=False):
    """CLAIMS.acquire cho giao diện, rồi hỏi LẠI dấu đổi tên SAU khi đã giữ máy (như control.AppHost.acquire): _flash ghi dấu rồi mới xem máy có người
    dùng không — một trong hai bên chắc chắn thấy bên kia. None = đã giữ được máy."""
    why = CLAIMS.acquire(name, "ui", held_order=held_order)
    if why:
        return why
    try:
        why = store.rename_block(name)
    except BaseException:
        CLAIMS.release(name, "ui")
        raise
    if why:
        CLAIMS.release(name, "ui")
    return why


class _Using:
    """Giữ máy cho MỘT thao tác thử trên giao diện (chạy thử bước / kịch bản). Dùng:  with _Using(name) as why: …
    `why` khác None = không lấy được máy (đang chạy, hoặc AI / dòng lệnh đang điều khiển) → không được làm gì."""
    def __init__(self, name, board_only=False):
        # board_only: thao tác chỉ đụng tới BOARD (hỏi / huỷ Bluetooth, khởi động lại board), không bấm gõ lên iPhone → vẫn làm được khi
        # máy đang «dừng để xử lý tay» (đó chính là lúc người vận hành hay cần tới các thao tác này).
        self.name, self.why, self.board_only = name, None, board_only

    def __enter__(self):
        parked = None
        if RUNNER.is_parked(self.name) and not self.board_only:
            parked = "Máy «%s» đang DỪNG để xử lý tay — bấm «Tiếp tục» trên máy đó rồi mới thử." % self.name
        try:
            self.why = (parked or _web_hold(self.name) or (None if self.board_only else _customer_hold(self.name)) or _rename_gate(self.name)
                        or _claim_ui(self.name))
        except store.DataError as e:                    # (không ném qua `with`: mọi nơi gọi chỉ xét `why`)
            self.why = str(e)
        return self.why

    def __exit__(self, *exc):
        if self.why is None:
            CLAIMS.release(self.name, "ui")
        return False


class _ManualHold:
    """Giữ máy có đơn TREO «kẹt sau đăng nhập» cho MỘT thao tác tay của người vận hành (Api.machine_manual). Dùng như _Using. Đây là chỗ DUY NHẤT
    nới chặn máy của khách, và chỉ cho CỬA SỔ APP: chế độ web bị từ chối ở đây; AI / MCP / dòng lệnh đi đường control.AppHost (hold_reason /
    conflict / Claims «ai») — không qua lớp này. Máy ON HOLD đối soát / đang chạy đơn: Runner.manual_begin từ chối.
    Trong lúc thao tác, phiên của máy tạm KHÔNG có bộ theo dõi lịch sử, ảnh bằng chứng của đơn, AI cứu bước, luật luôn bật, tự đóng banner — chỉ
    đúng cú bấm của người vận hành, không ghi gì từ màn hình của khách."""
    QUIET = {"observer": None, "evidence": None, "step_helper": None, "rules": None, "close_banners": False}

    def __init__(self, name):
        self.name, self.why, self.done, self.nav, self.saved, self.cancel = name, None, None, None, {}, None

    def __enter__(self):
        self.why = self._take()
        return self.why

    def _take(self):
        name = self.name
        if WEBDEV is not None:
            return "Thao tác tay lên máy đang giữ đơn khách chỉ làm được ở app dạng cửa sổ (chạy `python app/gui.py` không kèm --web)."
        if RUNNER.is_parked(name):
            return "Máy «%s» đang DỪNG để xử lý tay — bấm «Tiếp tục» trên máy đó rồi mới thao tác." % name
        if _customer_conflict(name) != name:
            return "Máy «%s» không có đơn đang TREO «kẹt sau đăng nhập» — không thao tác tay." % name
        why = _rename_gate(name) or _claim_ui(name, held_order=True)
        if why:
            return why
        self.done, why = RUNNER.manual_begin(name)
        if self.done is None:
            CLAIMS.release(name, "ui")
            return why
        return None

    def session(self):
        nav = MGR.session(self.name)
        self.saved = {k: getattr(nav, k, v) for k, v in self.QUIET.items()}
        self.nav = nav
        for k, v in self.QUIET.items():
            setattr(nav, k, v)
        nav.cancel = nav.h.cancel = self.cancel = RUNNER.manual_cancel(self.name)      # «Dừng» cắt được thao tác đang dở, và không thao tác nào kéo dài mãi
        return nav

    def __exit__(self, *exc):
        if self.why is None:
            try:
                for k, v in self.saved.items():
                    setattr(self.nav, k, v)
                if self.nav is not None:
                    self.nav.cancel = self.nav.h.cancel = None
            finally:
                self.done()
                CLAIMS.release(self.name, "ui")
        return False


MANUAL_KEYS = ("enter", "back", "tab", "space", "esc")


def _manual_step(act, app=""):
    """Thao tác tay từ giao diện → (bước cho stepexec, lời ghi nhật ký). DANH SÁCH CHO PHÉP: bấm, bấm giữ, vuốt, phím, gõ chữ — chỉ lấy đúng các
    trường cần (không `shot`, không {{biến}}), và «mở app game» (`app` = tên app của kịch bản; KHÔNG `fresh` nên không tắt game). Về màn chính tuỳ ý /
    mở app khác / tổ hợp phím / mọi loại bước khác → ValueError. Lời nhật ký chỉ có LOẠI thao tác (không chữ, không phím, không toạ độ)."""
    act = act if isinstance(act, dict) else {}
    t = act.get("type")

    def num(k):
        v = act.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 10000:
            raise ValueError("toạ độ không hợp lệ")
        return int(v)
    if t == "tap":
        return {"type": "tap", "x": num("x"), "y": num("y")}, "bấm"
    if t == "hold":
        return {"type": "hold", "x": num("x"), "y": num("y"), "seconds": 1.2}, "bấm giữ"
    if t == "swipe":
        p = [num(k) for k in ("x1", "y1", "x2", "y2")]
        return dict(zip(("type", "x1", "y1", "x2", "y2"), ["swipe"] + p)), "vuốt"
    if t == "key" and act.get("name") in MANUAL_KEYS:
        return {"type": "key", "name": act["name"]}, "nhấn phím"
    if t == "type":
        text = act.get("text")
        if not isinstance(text, str) or not text or len(text) > 200 or "{{" in text:
            raise ValueError("chữ cần gõ trống, quá 200 ký tự, hoặc có {{…}}")
        return {"type": "type", "text": text}, "gõ chữ"
    if t == "open_game":
        if not app:
            raise ValueError("kịch bản không có bước mở app game — không biết mở app nào")
        return {"type": "launch", "app": app}, "mở app game"
    raise ValueError("thao tác tay chỉ gồm: bấm, bấm giữ, vuốt, phím (%s), gõ chữ, mở app game" % ", ".join(MANUAL_KEYS))


_RELOAD_N = iter(range(1, 1 << 62))                 # bộ đếm cho _reload_url — đồng hồ Windows thô, hai lần bấm liền có thể cùng giờ


def _reload_url(url: str) -> str:
    """URL để nạp lại giao diện: thêm / thay tham số `_r=<giờ>` cho KHÁC URL đang mở. WebView2 (Windows, pywebview 6.2) nạp URL bằng cách gán
    `Source`; gán đúng URL đang mở thì KHÔNG điều hướng, mà pywebview đã xoá cờ «đã nạp xong» → mọi lời gọi trả kết quả về giao diện chờ 20 giây
    rồi lỗi «Main window failed to start», nút cứ xoay mãi (máy phụ 2026-12-20, sau khi bấm «Tải lại GD»). Giữ các tham số khác + phần #."""
    from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
    p = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k != "_r"]
    q.append(("_r", "%d-%d" % (time.time_ns(), next(_RELOAD_N))))
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), p.fragment))


class Api:
    """Các hàm giao diện web gọi: window.pywebview.api.<tên>()"""

    # ---- tổng quan / môi trường ----
    def sys_overview(self):
        try:
            return {"ok": True, **sysinfo.overview()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def sys_install_pip(self, names=None):
        try:
            return sysinfo.pip_install(names or "all")
        except Exception as e:
            return {"ok": False, "log": str(e)}

    def sys_install_tool(self, name):
        if name == "esp-driver":
            why = _busy()
            if why:
                return {"ok": False, "busy": True, "log": "Chưa cài: %s Cài driver có thể làm các board cùng loại mất cổng COM một lúc." % why}
        try:
            return sysinfo.tool_install(name)
        except Exception as e:
            return {"ok": False, "log": str(e)}

    def sys_uninstall_tool(self, name):
        if name == "esp-driver":
            why = _busy()
            if why:
                return {"ok": False, "busy": True, "log": "Chưa gỡ: %s Gỡ driver làm MỌI board mất cổng COM (đang chạy đơn là kẹt đơn)." % why}
        try:
            return sysinfo.tool_uninstall(name)
        except Exception as e:
            return {"ok": False, "log": str(e)}

    # ---- dọn dữ liệu cũ (Cài đặt → Hệ thống) ----
    @staticmethod
    def _device_names():
        try:
            return [str(d.get("name") or "") for d in (store.get_devices_strict() or []) if isinstance(d, dict)]
        except Exception:
            return None                                 # danh sách máy đọc lỗi → KHÔNG biết máy nào còn: không dọn lịch sử theo máy

    def cleanup_scan(self):
        import cleanup
        try:
            names = self._device_names()
            rows = cleanup.scan(names or [])
            if names is None:
                rows = [dict(r, files=0, bytes=0, why="không đọc được danh sách máy") if r["key"] == "history" else r for r in rows]
            return {"ok": True, "categories": rows}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def cleanup_run(self, keys=None):
        import cleanup
        try:
            names = self._device_names()
            keys = [k for k in (keys or []) if not (k == "history" and names is None)]
            # xoá KẾT NỐI web nạp: như «Nối web nạp» — không ở bản web; không khi có máy đang chạy / máy dừng giữa đơn của khách (kết quả
            # chưa gửi được sẽ không còn đường gửi)
            busy = None
            if "connection" in keys:
                held = _customer_machines()
                busy = ("Bản web không đổi được kết nối web nạp — dùng app dạng cửa sổ." if WEBDEV is not None else
                        _busy() or ("Máy %s đang giữ đơn của khách (chờ đối soát) — xử lý xong rồi mới xoá kết nối." % ", ".join(held) if held else None))
            r = cleanup.run(keys, names or [], busy=busy)
            if any(d.get("key") == "connection" for d in r.get("done") or []):
                try:
                    PRESENCE.kick()                     # thôi báo web nạp theo kết nối cũ
                except Exception:
                    pass
            return r
        except Exception as e:
            return {"ok": False, "errors": [str(e)], "done": [], "skipped": [], "freed": 0}

    def reload_ui(self):
        """Tải lại giao diện (như F5) — phải do pywebview điều hướng để GẮN LẠI
        window.pywebview.api; location.reload() của JS làm MẤT cầu nối API trên macOS."""
        def _do():
            try:
                url = WINDOW.get_current_url() or pathlib.Path(os.path.join(WEB_DIR, "index.html")).as_uri()
                WINDOW.load_url(_reload_url(url))
            except Exception:
                pass
        threading.Timer(0.2, _do).start()
        return {"ok": True}

    def restart_app(self):
        """Khởi động lại toàn bộ app (đóng cửa sổ, chạy lại tiến trình)."""
        if WEBDEV is not None and _web_gate("restart_app"):
            # Trạng thái «đang làm đơn / đang giữ chờ kiểm tra» chỉ nằm trong bộ nhớ: khởi động lại là mất, và luật riêng tư không còn gì để dựa vào.
            return {"ok": False, "error": _web_gate("restart_app")}
        script = os.path.abspath(sys.argv[0])
        env = dict(os.environ)
        if WEBDEV is not None:                          # giữ phiên web qua lần khởi động lại — CHỈ đưa cho tiến trình mới, không để trong môi trường chung
            import webdev
            env[webdev.SESSION_ENV] = WEBDEV.session
        def _do():
            try:
                os.execve(sys.executable, [sys.executable, script] + sys.argv[1:], env)
            except Exception:
                os._exit(1)
        threading.Timer(0.4, _do).start()
        return {"ok": True}

    # ---- thiết bị ----
    def rescan(self):
        why = _busy()
        if why:
            return {"ok": False, "error": why}
        try:
            MGR.rescan()
            return {"ok": True, "boards": MGR.board_map}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def list_devices(self):
        # KHÔNG đụng serial ở đây (việc dò board do esp_scan làm, song song + streaming).
        # Hàm này chỉ ghép: store + board_map (đã có) + iOS (usbmux, không phải serial).
        try:
            ios_by_udid = {d["udid"]: d for d in ios.list_connected()}
        except Exception:
            ios_by_udid = {}
        grp_by_dev = {}                                      # tên máy → danh sách nhóm (một máy có thể ở nhiều nhóm)
        for g in store.get_groups():
            for dn in g.get("devices", []):
                grp_by_dev.setdefault(dn, []).append({"id": g["id"], "name": g.get("name", g["id"])})
        run_by_dev = RUNNER.status()
        def enrich(entry):
            info = ios_by_udid.get(entry.get("udid"))
            entry["ios_connected"] = info is not None
            entry["ios"] = info["ios"] if info else None
            entry["model"] = info["model"] if info else None
            entry["device_name"] = info["name"] if info else None
            gs = grp_by_dev.get(entry.get("name")) or []
            entry["groups"] = gs
            entry["group_id"] = gs[0]["id"] if gs else None                       # nhóm đầu tiên (chỗ cũ chỉ cần biết có nhóm hay không)
            entry["group_name"] = ", ".join(x["name"] for x in gs) if gs else None
            entry["running"] = RUNNER.is_running(entry.get("name"))
            run = run_by_dev.get(entry.get("name")) if entry["running"] else None
            entry["run_group"] = (run or {}).get("group_name")                      # «đang chạy {nhóm} · {kịch bản}»
            entry["run_script"] = (run or {}).get("script_name")
            entry["paused"] = bool((run or {}).get("paused"))
            entry["pause_requested"] = bool((run or {}).get("pause_requested"))
            entry["run_mode"] = (run or {}).get("mode")
            entry["stopping"] = bool((run or {}).get("stopping"))
            entry["hold"] = RUNNER.hold_reason(entry.get("name"))                 # đang dừng chờ người kiểm tra (đơn của khách)
            entry["parked"] = RUNNER.is_parked(entry.get("name"))                 # người vận hành bấm «Dừng máy» để xử lý tay
            return entry
        out = []
        for d in store.get_devices():
            out.append(enrich({
                "name": d["name"], "udid": d.get("udid"),
                "label": d.get("label", d["name"]),
                "board_online": d["name"] in MGR.board_map,
                "port": MGR.board_map.get(d["name"]),
                "ble": MGR.ble_map.get(d["name"]),
                "configured": True,     # có trong store → cho phép Xoá
                "pointer_ring": d.get("pointer_ring") or None, "key_dialogs": d.get("key_dialogs") is True, "win": sys.platform.startswith("win"),
            }))
        for name, port in MGR.board_map.items():
            if not any(o["name"] == name for o in out):
                out.append(enrich({"name": name, "udid": None, "label": name,
                                   "board_online": True, "port": port,
                                   "ble": MGR.ble_map.get(name), "configured": False, "win": sys.platform.startswith("win")}))
        # tên đang GIỮ mà không còn máy nào mang (dấu «chưa rõ» / sổ đơn còn nhớ tên cũ): vẫn chặn iPhone đó nên phải hiện ra để bấm «Đã kiểm tra xong»
        for c in RUNNER.customers():
            if c["hold"] and c["name"] != RUNNER.UNREAD and not any(o["name"] == c["name"] for o in out):
                out.append(enrich({"name": c["name"], "udid": c["udid"], "label": "%s (tên cũ, không còn trong danh sách máy)" % c["name"], "board_online": False,
                                   "port": None, "ble": None, "configured": False, "win": sys.platform.startswith("win")}))
        return out

    def set_udid(self, name, udid, label=None):
        why = _busy(name) or _rename_gate(name)
        if why:
            return {"ok": False, "error": why}
        hit = RUNNER.conflict(name, udid, MGR.board_map.get(name))
        if hit:         # tên này đang là máy của khách, hoặc iPhone định gán chính là máy của khách (đang làm đơn / đang dừng chờ kiểm tra)
            return {"ok": False, "error": "Máy «%s» đang làm đơn của khách / dừng chờ kiểm tra — chưa đổi bảng gán iPhone liên quan tới máy đó được." % hit}
        try:
            store.upsert_device(name, udid, label)
        except store.DataError as e:                # (tên rỗng, tệp bị giữ / hỏng)
            return {"ok": False, "error": str(e)}
        with MGR.lock:
            nav = MGR.sessions.pop(name, None)      # phiên cũ đang trỏ vào iPhone CŨ → bỏ, lần sau mở theo bảng gán mới
        if nav:
            try: nav.close()
            except Exception: pass
        return {"ok": True}

    @staticmethod
    def _delete_row(name):
        """Xoá dòng `name` khỏi danh sách máy nếu không dính đơn nào của khách. None = đã xoá; hoặc câu nói vì sao chưa."""
        hit = _customer_conflict(name)
        if hit:
            if RUNNER.hold_unread(hit):
                return "Chưa xoá: %s." % (RUNNER.hold_reason(hit) or "vừa không đọc được sổ đơn — thử lại")
            return "Máy «%s» đang làm đơn của khách / dừng chờ kiểm tra — xử lý xong («Đã kiểm tra xong») rồi mới xoá." % hit
        why = RUNNER.owes(name)                     # sổ đơn khoá theo tên máy: xoá tên là không ai gửi nốt kết quả / đối soát đơn đó
        if why:
            return "Chưa xoá: %s." % why
        try:
            store.delete_device(name)
        except store.DataError as e:                # (tệp bị giữ / hỏng — như set_udid)
            return "Chưa xoá: %s" % e
        return None

    def delete_device(self, name):
        renaming = store.rename_block(name)
        why = _busy(name) or _rename_gate(name)
        if why and renaming and _RENAMING.acquire(blocking=False):      # (đang nạp / đang làm nốt ở luồng khác → cứ từ chối)
            try:
                old = _rename_stray(name)           # dòng chắn đường việc đổi tên dở: xoá riêng dòng đó là cách gỡ (xem store.rename_device)
                if old:
                    why = _busy(name) or self._delete_row(name)
                    return {"ok": False, "error": why} if why else {"ok": True, "note": _stray_note(old, name)}
            finally:
                _RENAMING.release()
        if why:
            return {"ok": False, "error": why}
        if renaming:                                # chốt vừa làm nốt: tên này giờ là MÁY THẬT vừa chuyển sang, không phải dòng người dùng nhìn thấy lúc bấm
            return {"ok": False, "error": "Chưa xoá: app vừa xử lý xong lần đổi tên máy còn dở dính tới «%s» — xem lại danh sách máy; vẫn muốn xoá thì bấm Xoá lần nữa." % name}
        why = self._delete_row(name)
        if why:
            return {"ok": False, "error": why}
        RUNNER.forget_parked(name)                 # máy không còn → bỏ luôn trạng thái «đang dừng» (không để tên ma trong danh sách)
        with MGR.lock:
            nav = MGR.sessions.pop(name, None)      # đóng phiên cũ nếu có (trả cổng serial)
        if nav:
            try: nav.close()
            except Exception: pass
        return {"ok": True}

    def probe_match(self, board_name):
        """DÒ MÁY: xác định board này đang điều khiển iPhone nào (rung chuột + so màn),
        rồi tự (re)gán board -> UDID. Xử lý được ca thay/đổi máy."""
        why = _busy() or _rename_gate(board_name)       # dò máy rung chuột + đóng mọi phiên → không làm khi có máy đang chạy
        if why:
            return {"ok": False, "error": why}
        if RUNNER.is_parked(board_name):
            return {"ok": False, "error": "Máy «%s» đang DỪNG để xử lý tay — bấm «Tiếp tục» trên máy đó rồi mới dò (dò sẽ rung chuột trên máy)." % board_name}
        held = _customer_hold(board_name)               # dò = rung chuột trên iPhone đang giữ của khách, rồi đổi bảng gán của máy đó
        if held:
            return {"ok": False, "error": held}
        if WEBDEV is not None and _web_gate("probe_match"):     # dò = rung chuột + chụp MỌI iPhone, kể cả máy đang giữ màn hình của khách
            return {"ok": False, "error": _web_gate("probe_match")}
        try:
            with MGR.lock:
                MGR.close_all()                     # nhả cổng serial cho Hands dùng
                port = MGR.board_map.get(board_name)
            if not port:
                return {"ok": False, "error": "Không thấy board (bấm Quét lại board)."}
            try:
                cands = [c for c in ios.list_connected() if c.get("udid")]
            except Exception:
                cands = []
            if not cands:
                return {"ok": False, "error": "Không có iPhone nào đang cắm USB để dò."}

            with _Maint("*"):                       # dò = rung chuột trên board + chụp mọi iPhone: trong lúc đó không máy nào là «rảnh»
                best, ranked, note = prober.identify(port, cands)
            ranked_out = [{"name": c.get("name"), "udid": c.get("udid"), "score": s} for c, s in ranked]
            if not best:
                return {"ok": False, "error": note or "Không xác định được máy.", "ranked": ranked_out}

            udid = best["udid"]
            hit = RUNNER.conflict(board_name, udid, port)
            if hit:                                 # iPhone dò ra lại là iPhone của máy đang giữ đơn khách (dưới tên khác)
                return {"ok": False, "error": "Board «%s» đang nối iPhone của máy «%s» — máy đó đang làm đơn của khách / dừng chờ kiểm tra: chưa đổi bảng gán. Xử lý xong máy đó "
                                              "(«Đã kiểm tra xong») rồi dò lại." % (board_name, hit), "ranked": ranked_out}
            # giữ nhãn người dùng đặt riêng; nếu chưa đặt thì dùng tên máy dò được
            cur = next((d for d in store.get_devices() if d["name"] == board_name), None)
            keep = cur.get("label") if cur else None
            label = keep if keep not in (None, "", board_name) else (best.get("name") or board_name)
            store.upsert_device(board_name, udid, label)

            shot = None
            try:
                img = Eyes(udid).screenshot()
                ok, buf = cv2.imencode(".png", img)
                if ok:
                    shot = "data:image/png;base64," + base64.b64encode(buf.tobytes()).decode()
            except Exception:
                pass

            MGR.board_map = {}                      # buộc quét lại để mapping mới có hiệu lực
            _link_quiet()                           # gán lại máy: mọi phiên / board sắp đổi → không báo «mất kết nối» nhầm
            return {"ok": True, "board": board_name, "udid": udid, "label": label,
                    "name": best.get("name"), "model": best.get("model"), "ios": best.get("ios"),
                    "shot": shot, "ranked": ranked_out}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---- kiểm tra & chuẩn bị iPhone cho việc chụp màn hình ----
    def ios_check(self, udid):
        try:
            return {"ok": True, **iosdev.check(udid)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def ios_pair(self, udid):
        try: return iosdev.pair(udid)
        except Exception as e: return {"ok": False, "log": str(e)}

    def ios_reveal_devmode(self, udid):
        try: return iosdev.reveal_dev_mode(udid)
        except Exception as e: return {"ok": False, "log": str(e)}

    def ios_mount(self, udid):
        try: return iosdev.mount_ddi(udid)
        except Exception as e: return {"ok": False, "log": str(e)}

    # ---- quản lý ESP32 ----
    def esp_scan(self):
        """Quét SONG SONG tất cả cổng USB-UART. Trả ngay danh sách cổng (flashed=None
        = đang dò), rồi đẩy kết quả từng board về UI khi xong — cho cả tab ESP và Thiết bị.
        Nhiều board cũng chỉ tốn ~thời gian của 1 board, và hiện dần từng cái."""
        # Máy ĐANG CHẠY (đang nạp/đang chạy kịch bản) giữ cổng serial của nó: KHÔNG đóng phiên,
        # KHÔNG dò cổng đó (dò = gửi lệnh chen vào giữa lúc máy đang gõ/bấm).
        # (máy đang được AI / dòng lệnh điều khiển cũng vậy: cổng của nó đang giữa một thao tác)
        with MGR.lock:
            running = _in_use()
            ports = esp.list_boards()
            present = {b["port"] for b in ports}
            busy = {MGR.board_map[n]: n for n in running if MGR.board_map.get(n) in present}   # cổng -> tên máy
            MGR.close_idle(running)
            old_ble = dict(MGR.ble_map)
            old_names = {p: n for n, p in MGR.board_map.items()}      # cổng -> tên đã biết từ lượt quét trước
            MGR.board_map = {n: p for p, n in busy.items()}
            MGR.ble_map = {n: old_ble.get(n) for n in busy.values()}
            MGR.scan_idle.clear()
        initial, todo = [], []
        for b in ports:
            n = busy.get(b["port"])
            if n:
                initial.append(dict(b, flashed=True, name=n, ble=MGR.ble_map.get(n), busy=True))
            else:
                initial.append(dict(b, flashed=None, name=None))
                todo.append(b)

        def worker(b):
            locked = False
            try:
                p = esp.probe(b["port"])
                name, flashed, ble = p.get("name"), bool(p["flashed"]), p.get("ble")
                locked = bool(p.get("busy"))
                health = boardhealth.view(p.get("status"))      # RAM / thời gian chạy / lý do reset… (firmware v2)
            except Exception:
                name, flashed, ble, health = None, False, None, None
            if locked:
                # Cổng đang do một chương trình NGOÀI app giữ (lệnh `farm` / AI tự mở cổng lúc app chưa chạy):
                # không hỏi được tên, nhưng đó vẫn là board cũ → giữ tên đã biết, đừng báo «chưa nạp».
                name, flashed, ble, health = old_names.get(b["port"]), True, old_ble.get(old_names.get(b["port"])), None
            if name:
                with MGR.lock:
                    MGR.board_map[name] = b["port"]
                    MGR.last_port[name] = b["port"]
                    MGR.ble_map[name] = ble
            _push("window.__espUpdate(%s)" % json.dumps(dict(b, flashed=flashed, name=name, ble=ble, busy=locked, locked=locked, health=health)))
            _push("window.__devBoard(%s)" % json.dumps({"name": name, "port": b["port"], "ble": ble}))

        threads = [threading.Thread(target=worker, args=(b,), daemon=True) for b in todo]
        for t in threads:
            t.start()

        def waiter():
            try:
                for t in threads:
                    t.join()
            finally:
                MGR.scan_idle.set()         # từ đây phiên mới mới được mở cổng
            for port, n in busy.items():
                _push("window.__devBoard(%s)" % json.dumps({"name": n, "port": port, "ble": MGR.ble_map.get(n)}))
            _push("window.__scanDone(%d)" % len(ports))
            _rename_finish()                # board đang đổi tên dở vừa cắm lại → biết nó mang tên nào thì làm nốt ngay
        threading.Thread(target=waiter, daemon=True).start()
        return initial

    @staticmethod
    def _held_board(port, customers):
        """Mục (trong `customers`) của máy ĐANG GIỮ (đơn khách) mà board của nó đang ở cổng `port` — xét theo TÊN BOARD: cắm lại cáp thì board sang cổng
        khác với cổng ghi lúc giữ. Tên lấy từ lượt quét; cổng chưa biết tên mà còn máy đang giữ chưa thấy board ở đâu → hỏi thẳng board."""
        names = [n for n, p in list(MGR.board_map.items()) if p == port]
        if not names:
            if not any(c["hold"] and c["name"] not in MGR.board_map for c in customers):
                return None
            try:
                names = [str(esp.probe(port).get("name") or "")]
            except Exception:
                return None                          # board trống / không trả lời: không có tên nào để giữ
        for n in names:
            hit = RUNNER.conflict_with(n, MGR._udid(n), None, customers) if n else None
            if hit and hit["hold"]:
                return hit
        return None

    def _port_guard(self, port):
        """Cổng này có đang do một máy ĐANG CÓ NGƯỜI DÙNG giữ không (đang chạy, hoặc AI / dòng lệnh / thao tác thử
        đang điều khiển) → trả câu báo lỗi, không thì None. Mọi câu hỏi về máy đang giữ dựa trên MỘT lần đọc sổ đơn: đọc lại mà hai lần khác nhau
        thì cổng mở nhầm. Không đọc được bảng gán → ném store.DataError."""
        customers = RUNNER.customers()
        held = RUNNER.conflict_with(None, None, port, customers)
        if not (held and held["hold"]):
            held = self._held_board(port, customers) or held
        if held and held["hold"]:                   # nạp / xoá / đổi tên board của máy đang giữ sẽ làm mất dấu trạng thái giữ
            if held["name"] == RUNNER.UNREAD:
                return "Chưa rõ board này có thuộc máy đang giữ đơn của khách không: %s. Đọc lại được sổ đơn rồi mới thao tác với board." % held["hold"]
            return "Board này thuộc máy «%s» đang DỪNG CHỜ NGƯỜI KIỂM TRA — kiểm tra máy, bấm «Đã kiểm tra xong» rồi mới thao tác với board." % held["name"]
        running = set(RUNNER.running_names())
        for n in _in_use():
            if MGR.board_map.get(n) == port:
                return (f"Board này đang chạy (máy «{n}») — dừng máy đó trước." if n in running
                        else f"Board này đang được điều khiển tay (máy «{n}») — chờ lệnh đó xong.")
        return None

    def esp_chip(self, port):
        try:
            why = self._port_guard(port)
        except store.DataError as e:                 # (như esp_flash)
            why = "Chưa hỏi board — %s" % e
        if why:
            return {"ok": False, "error": why}
        with MGR.lock:
            MGR.close_idle(_in_use())
            return esp.chip_info(port)

    def esp_flash(self, port, name):
        """Nạp firmware với tên chọn (dùng để nạp mới hoặc đổi tên)."""
        try:
            why = self._port_guard(port)
        except store.DataError as e:                 # không đọc được bảng gán → không biết board này có thuộc máy đang giữ đơn khách không
            why = "Chưa nạp gì — %s" % e
        if why:
            return {"ok": False, "log": why}
        try:
            name = fwimage.check_name(name)          # tên sai → từ chối NGAY, chưa đóng phiên / chưa bỏ ánh xạ của board nào
        except fwimage.ImageError as e:
            return {"ok": False, "log": "Lỗi: %s" % e}
        hit = RUNNER.conflict_with(name)
        if hit and hit["hold"]:                      # đặt tên một board KHÁC trùng máy đang giữ đơn khách → hai board một tên, mất dấu máy đang giữ
            if hit["name"] == RUNNER.UNREAD:
                return {"ok": False, "log": "Chưa nạp gì — %s." % hit["hold"]}
            return {"ok": False, "log": "Tên «%s» đang là máy DỪNG CHỜ NGƯỜI KIỂM TRA / giữ đơn khách — đối soát xong (máy dừng chờ kiểm tra thì bấm «Đã kiểm tra xong») rồi mới "
                                         "nạp board tên này." % name}
        with _RENAMING:                              # các lượt nạp xếp hàng ở đây (trước đây: ở MGR.lock)
            return self._flash(port, name)

    def _flash(self, port, name):
        """Phần nạp của esp_flash (đang giữ _RENAMING). Tên khác tên board đang mang = ĐỔI TÊN MÁY: kiểm đủ điều kiện + ghi dấu → nạp → chuyển dữ liệu; hoặc
        THAY BOARD của máy sẵn có bằng board trống dữ liệu (_rename_precheck): kiểm → nạp, không chuyển gì."""
        stuck = _rename_finish()                     # lần đổi tên trước còn dở → làm nốt trước
        old, why = _board_name(port, name)
        if why:
            return {"ok": False, "log": why}
        if stuck and old:
            stuck = _rename_finish(seen=old)
        p, swap, fresh = None, False, False          # fresh: dấu do CHÍNH lần nạp này ghi (board chưa bị đụng thì bỏ được)
        if stuck:
            try:
                p = store.rename_pending() or {}
            except store.DataError:
                return {"ok": False, "log": stuck}
            mine = name in (p.get("old"), p.get("new"))
            if mine and not p.get("flashed") and old is None:
                old = p["old"]                       # board im sau lần nạp dở: nạp lại tên mới / tên cũ là làm tiếp CHÍNH lần đổi tên đó
            elif mine or old != name:                # dấu chỉ nhớ MỘT lần đổi tên; board khác nạp lại đúng tên đang mang thì không liên quan
                return {"ok": False, "log": "Chưa nạp gì. " + stuck}
            else:
                p = None
        elif old and old != name:
            why, swap = _rename_precheck(old, name, port)
            if why:
                return {"ok": False, "log": "Chưa nạp gì — không đổi tên «%s» → «%s» được: %s." % (old, name, why)}
            if not swap:                             # (thay board: không có gì phải chuyển nên không có gì để dở dang → không cần dấu)
                try:
                    p = store.save_rename(old, name, port)
                except (store.DataError, OSError) as e:
                    return {"ok": False, "log": "Chưa nạp gì — không ghi được dấu đổi tên app/data/%s (%s)." % (store.RENAME, store.err_text(e))}
                # kiểm lại TẤT CẢ sau khi có dấu: từ đây không ai bắt đầu dùng / gán / khai ví cho hai tên này được nữa, nên lần kiểm này mới là lần chắc chắn
                fresh = True
                why = _rename_precheck(old, name, port)[0]
        if not old:
            # board trắng / im: không có dữ liệu nào phải chuyển, nhưng không được thành hai board một tên, cũng không nạp tên của máy đang chạy. (Đơn dở / ví của tên
            # đó CỐ Ý không kiểm: đây là đường thay board đã hỏng hẳn. Máy đang GIỮ đơn khách — kể cả app tắt giữa lúc mua — thì esp_flash đã chặn: «Đã kiểm tra xong» trước.)
            why = _rename_in_use(name)
            other = None if why else _other_board(name, port)
            if other:
                why = "board ở cổng %s đang mang tên «%s» — nạp nữa là hai board một tên (đã rút / đổi board đó thì bấm «Quét lại» trước)" % (other, name)
        if not why:                                  # máy của board này có thể đã chạy lên trong lúc lệnh nạp chờ tới lượt
            try:
                why = self._port_guard(port)
            except store.DataError as e:
                why = str(e)
        if why:
            left = _rename_finish(seen=old) if fresh else None      # board chưa bị đụng, vẫn tên cũ → bỏ dấu
            return {"ok": False, "log": "Chưa nạp gì — %s.%s" % (why.rstrip("."), " " + left if left else "")}
        with MGR.lock:
            MGR.close_idle(_in_use())
            with _Maint(port):
                try:
                    r = dict(esp.flash(port, name))
                except Exception as e:               # đã có thể ghi dở vào board → đi đường «nạp báo lỗi», không để dấu nằm lại mà không ai xét
                    r = {"ok": False, "log": "Lỗi nạp: %s" % e}
        if swap:
            seen = name if r.get("ok") else None
            for _ in range(2):                       # (như đổi tên ở dưới: nạp báo lỗi mà board có thể đã mang tên mới)
                seen = seen or esp.probe(port).get("name")
            if seen == name:
                r.update(ok=True, name=name)
                said = _swap_done(old, name)
            else:
                said = ["Board %s — dữ liệu của máy «%s» giữ nguyên; nạp lại với tên «%s»." % ("vẫn mang tên «%s»" % seen if seen else "chưa trả lời", name, name)]
            r["log"] = "\n".join(x for x in [r.get("log")] + said if x)
        if p:
            seen = name if r.get("ok") else None
            for _ in range(2):                       # nạp báo lỗi: board vẫn có thể đã mang tên mới (vd khởi động chậm) → hỏi lại
                seen = seen or esp.probe(port).get("name")
            if seen != p["old"]:
                try:                                 # ghi lại cả dấu: tiến trình khác của tool (bản web) có thể đã hỏi board trước lúc nạp và bỏ dấu
                    store.save_rename(p["old"], p["new"], port, flashed=seen == p["new"])
                except (store.DataError, OSError):
                    # không ghi được: dấu cũ còn trên đĩa thì _rename_finish thử lại rồi nói rõ; dấu đã mất thì đi tiếp theo cặp tên này trong bộ nhớ
                    store.keep_rename(p["old"], p["new"], port, flashed=seen == p["new"])
            left = _rename_finish(seen=seen, ask=False)
            said = [r.get("log") or ""]
            if left:
                r["ok"] = False
                if seen == p["new"]:
                    r["renamed"] = seen              # board ĐÃ đổi tên, chỉ dữ liệu chưa chuyển xong: giao diện không được báo «Nạp thất bại» (esp.js flashFailText)
                said.append(left)
            elif seen == p["new"]:
                r.update(ok=True, name=seen)
                said.append("Dữ liệu của máy (ví, iPhone, nhóm) đã chuyển từ «%s» sang «%s»." % (p["old"], p["new"]))
            elif not r.get("ok"):
                said.append("Board vẫn mang tên «%s» — dữ liệu của máy giữ nguyên." % p["old"])
            r["log"] = "\n".join(x for x in said if x)
        with MGR.lock:                       # bỏ ánh xạ của riêng board này → lượt quét sau dò lại
            for n in [n for n, p in MGR.board_map.items() if p == port]:
                MGR.board_map.pop(n, None)
                MGR.ble_map.pop(n, None)
            if r.get("ok"):
                MGR.flashed[name] = port
        return r

    def esp_missing(self):
        """Board ĐÃ BIẾT (máy trong danh sách thiết bị) mà lượt quét vừa rồi không thấy: tên, cổng lần cuối, tình trạng theo Windows (mất kết nối /
        lỗi driver / không trả lời) và nên làm gì — để trang ESP32 vẫn hiện thẻ của board đó thay vì biến mất."""
        try:
            if not MGR.scan_idle.is_set():            # lượt quét còn đang dò: danh sách board chưa đủ → chưa kết luận board nào «mất»
                return {"ok": True, "boards": [], "scanning": True}
            with MGR.lock:
                found, last = dict(MGR.board_map), dict(MGR.last_port)
            known = [d["name"] for d in store.get_devices() if d.get("name")]
            devs = sysinfo.windows_board_devices() if sys.platform.startswith("win") else None
            return {"ok": True, "boards": sysinfo.missing_boards(known, found, last, devs)}
        except Exception as e:
            return {"ok": False, "error": str(e), "boards": []}

    def esp_why_empty(self):
        """Trang «Quản lý ESP32» quét không ra board nào: một câu nói rõ nên xem gì (Windows: thiếu driver hay Windows không thấy thiết bị)."""
        try:
            return {"ok": True, "note": sysinfo.why_no_board()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def esp_erase(self, port):
        try:
            why = self._port_guard(port)
        except store.DataError as e:                 # (như esp_flash)
            why = "Chưa xoá gì — %s" % e
        if why:
            return {"ok": False, "log": why}
        why = _rename_finish()
        if why:                                      # còn đổi tên dở: chỉ xoá board chắc chắn KHÔNG phải board đó
            name, no = _board_name(port, None)
            why = no or (_rename_finish(seen=name) if name else why)
            if why and (no or not name or store.rename_block(name)):
                return {"ok": False, "log": "Chưa xoá gì. " + why}
        with MGR.lock:
            MGR.close_idle(_in_use())
            with _Maint(port):
                r = esp.erase(port)
            for n in [n for n, p in MGR.board_map.items() if p == port]:
                MGR.board_map.pop(n, None)
                MGR.ble_map.pop(n, None)
        return r

    # ---- thiết bị iOS ----
    def ios_list(self):
        return ios.list_connected()

    def screenshot(self, name):
        try:
            why = _web_privacy(name)
            if why:
                return {"ok": False, "error": why}
            udid = MGR._udid(name)              # chỉ CHỤP: đi qua USB, không mở / không đụng cổng serial của board
            if not udid:
                return {"ok": False, "error": f"Board '{name}' chưa gán iPhone (UDID)"}
            img = Eyes(udid).screenshot()
            ok, buf = cv2.imencode(".png", img)
            b64 = base64.b64encode(buf.tobytes()).decode()
            h, w = img.shape[:2]
            return {"ok": True, "img": "data:image/png;base64," + b64, "w": w, "h": h}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def ble_status(self, name):
        if RUNNER.is_running(name):     # máy đang chạy: không chen lệnh vào cổng serial của nó
            return {"ok": True, "status": "OK ble=connected (máy đang chạy)"}
        with _Using(name, board_only=True) as why:       # AI / dòng lệnh đang điều khiển máy này → cũng không chen lệnh vào
            if why:
                return {"ok": True, "status": "OK ble=connected (máy đang được điều khiển)"}
            try:
                nav = MGR.session(name)
                st = nav.h.status()
                _note_ble(name, st)
                return {"ok": True, "status": st, "health": boardhealth.view(st)}
            except Exception as e:
                return {"ok": False, "error": str(e)}

    def _board_op(self, name, fn):
        """Thao tác lẻ trên board của máy `name` (khởi động lại / huỷ kết nối BT): không chen vào máy đang chạy hay đang được điều khiển."""
        if RUNNER.is_running(name):
            return {"ok": False, "error": "Máy đang chạy — dừng máy (tab Nhóm & Kịch bản) rồi mới làm được."}
        with _Using(name, board_only=True) as why:
            if why:
                return {"ok": False, "error": why}
            try:
                hands, close = MGR.hands(name)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            try:
                return fn(hands)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            finally:
                close()

    def board_restart(self, name):
        """KHỞI ĐỘNG LẠI board ESP32 (lệnh `reset`); Bluetooth rớt vài giây rồi iPhone đã ghép tự nối lại."""
        _link_quiet([name], 120)                    # người vận hành tự làm board / Bluetooth rớt: không báo «mất kết nối»
        def run(hands):
            r = boardhealth.restart(hands)
            if not r["ok"]:
                return {"ok": False, "error": "Board không khởi động lại được (đã thử cả reset cứng) — kiểm tra cáp USB / nguồn."}
            back = hands.wait_connected(20)
            st = hands.status()
            _note_ble(name, st)
            health = boardhealth.view(st)
            return {"ok": True, "msg": "Đã khởi động lại board %s (reset %s) — %s." % (name, r["how"], "iPhone đã nối lại Bluetooth" if back else "iPhone chưa nối lại Bluetooth (đợi thêm vài giây rồi bấm «Dò lại»)"),
                    "health": health}
        return self._board_op(name, run)

    def board_disconnect_bt(self, name, hold=30):
        """HUỶ kết nối Bluetooth với iPhone đang nối; board ngừng quảng bá `hold` giây rồi iPhone đã ghép tự nối lại."""
        try:
            secs = max(0, int(hold))
        except (TypeError, ValueError):
            secs = 30
        _link_quiet([name], secs + 90)              # người vận hành tự huỷ Bluetooth: không báo «mất kết nối» cho tới khi iPhone nối lại
        def run(hands):
            r = boardhealth.disconnect_bt(hands, int(hold))
            if not r["ok"]:
                return {"ok": False, "error": r.get("error") or "không huỷ được kết nối"}
            st = hands.status()
            _note_ble(name, st)                      # vừa huỷ kết nối: từ giờ máy không còn được báo là rảnh cho tới khi đọc lại thấy đã nối
            if r.get("none"):
                return {"ok": True, "msg": "Board %s hiện không nối với iPhone nào." % name, "health": boardhealth.view(st)}
            return {"ok": True, "msg": "Đã huỷ kết nối Bluetooth của board %s; %s." % (
                name, ("sau %d giây iPhone sẽ tự nối lại" % int(hold)) if int(hold) > 0 else "iPhone sẽ tự nối lại ngay"), "health": boardhealth.view(st)}
        return self._board_op(name, run)

    def pointer_fix(self, name, color="green"):
        """Nút «Con trỏ» (trang Máy & board): tự vào Cài đặt iPhone → Trợ năng → Điều khiển con trỏ, bật Tăng độ tương phản, tắt Tự động ẩn,
        chọn viền màu nổi — xem pointerfix.py. iPhone để ngôn ngữ khác English / Tiếng Việt thì đổi sang English qua USB trước (tự khởi động
        lại máy). Mất 2–6 phút; máy phải rảnh (không chạy kịch bản, không bị AI / dòng lệnh điều khiển)."""
        with _Using(name) as why:
            if why:
                return {"ok": False, "msg": why}
            try:
                nav = MGR.session(name)
                if not nav.e.udid:
                    return {"ok": False, "msg": "Board «%s» chưa gán iPhone" % name}
                color = str(color or "green") if str(color or "green") in pointerfix.COLORS else "green"
                # iPhone để ngôn ngữ mà tool không đọc được trong Cài đặt (không phải English / Tiếng Việt) → đưa về English qua USB trước
                # (tự khởi động lại máy) — bấm MỘT lần là xong, không bắt người vận hành tự đổi ngôn ngữ.
                try:
                    lang = iphonesetup.ensure_english(nav, nav.e.udid, keep=iphonesetup.READABLE)
                except stepexec.Aborted:
                    raise
                except Exception as e:
                    return {"ok": False, "msg": "Chưa đổi được ngôn ngữ máy (tool chỉ đọc được Cài đặt tiếng Anh / tiếng Việt): %s — xong thì bấm «Con trỏ» lần nữa" % e}
                if not lang.get("ok"):
                    return {"ok": False, "msg": "%s rồi bấm «Con trỏ» lần nữa" % lang.get("msg"), "restart": bool(lang.get("restart"))}
                with _ai_helper(name, nav):
                    r = pointerfix.make_visible(nav, color=color)
                if lang.get("changed"):
                    r = dict(r, msg="Đã %s. %s" % (lang["msg"], r.get("msg") or ""), changed=[lang["msg"]] + list(r.get("changed") or []))
                if r.get("ok"):
                    store.set_device_flag(name, "pointer_ring", color)     # các phiên sau nhận con trỏ có viền màu này
                return r
            except stepexec.Aborted:
                return {"ok": False, "msg": "đã dừng"}
            except Exception as e:
                return {"ok": False, "msg": "lỗi: %s" % e}

    def catalog_check(self, name, pool_code=None, currency=None):
        """Nút «Danh mục» (trang Máy): quét CẢ danh sách gói đang mở trên máy (chỉ đọc + lướt, không bấm ô nào) → mỗi gói của pool khớp
        bao nhiêu ô (catalog.py). Máy phải rảnh và đang mở sẵn danh sách gói. Pool: tham số, hoặc pool của kịch bản nhận đơn của máy;
        loại tiền: tham số, hoặc loại tiền ví của máy."""
        import catalog, wallets
        pool_code = str(pool_code or "").strip()
        if not pool_code:
            pool_code = _orders_pool_of(name)
        if not pool_code:
            return {"ok": False, "msg": "Máy «%s» chưa có kịch bản nhận đơn gắn pool — không biết kiểm danh mục của game nào" % name}
        w = wallets.get(name)
        cur = wallets.currency(currency) if currency else (w["currency"] if w else None)
        if not cur:
            return {"ok": False, "msg": "Máy «%s» chưa có ví — chọn loại tiền của cửa hàng trên máy (vd ¥, CHF) để đối chiếu giá" % name, "need_currency": True}
        with _Using(name) as why:                       # máy bận / đang làm hoặc giữ đơn của khách → từ chối TRƯỚC mọi việc khác
            if why:
                return {"ok": False, "msg": why}
            try:
                pool = _gateway().pool(pool_code)
            except Exception as e:
                return {"ok": False, "msg": "Không đọc được pool «%s» từ web nạp: %s" % (pool_code, e.vi() if isinstance(e, GatewayError) else e)}
            try:
                nav = MGR.session(name)
                r = catalog.check(nav, name, pool, cur)
            except stepexec.Aborted:
                return {"ok": False, "msg": "đã dừng"}
            except Exception as e:
                return {"ok": False, "msg": "lỗi: %s" % e}
        if r.get("ok"):
            try:
                PRESENCE.kick()                         # gửi kết quả cho web nạp ngay
            except Exception:
                pass
            return dict(r, msg="Đã kiểm %d ô trên %d màn" % (r["cards"], r["screens"]))
        return {"ok": False, "msg": r.get("error") or "không kiểm được"}

    def catalog_results(self):
        import catalog
        return {"ok": True, "results": catalog.load()}

    def iphone_setup(self, name):
        """Nút «Setup» (bảng iPhone cắm USB), BẤM MỘT LẦN: ngôn ngữ English (qua USB — tool tự khởi động lại iPhone, mount lại, mở lại máy;
        chỉ máy có mật mã mới phải tự khởi động lại) + con trỏ rõ + chỉ bàn phím English + bàn phím ngoài không tự viết hoa + xoá dữ liệu
        web konami.net của Safari (không đổi được ngôn ngữ trang đăng nhập KONAMI mở từ game — trang đó theo tài khoản vừa chuyển dữ liệu) — xem
        iphonesetup.setup. Mất 5–10 phút; máy phải rảnh."""
        with _Using(name) as why:
            if why:
                return {"ok": False, "msg": why}
            try:
                nav = MGR.session(name)
                if not nav.e.udid:
                    return {"ok": False, "msg": "Board «%s» chưa gán iPhone" % name}
                with _ai_helper(name, nav):
                    r = iphonesetup.setup(nav, nav.e.udid)
                if r.get("pointer"):
                    store.set_device_flag(name, "pointer_ring", r["pointer"])     # con trỏ đã có viền màu → các phiên sau nhận con trỏ có viền
                return r
            except stepexec.Aborted:
                return {"ok": False, "msg": "đã dừng"}
            except Exception as e:
                return {"ok": False, "msg": "lỗi: %s" % e}

    def iphone_proxy(self, name, text=""):
        """Nút «Proxy»: đặt proxy HTTP cho mạng Wi-Fi đang nối của iPhone (`text` trống = tắt proxy) — xem iphonesetup.set_proxy."""
        try:
            proxy = iphonesetup.parse_proxy(text)
        except ValueError as e:
            return {"ok": False, "msg": str(e)}
        with _Using(name) as why:
            if why:
                return {"ok": False, "msg": why}
            try:
                nav = MGR.session(name)
                if not nav.e.udid:
                    return {"ok": False, "msg": "Board «%s» chưa gán iPhone" % name}
                return iphonesetup.set_proxy(nav, proxy)
            except stepexec.Aborted:
                return {"ok": False, "msg": "đã dừng"}
            except Exception as e:
                return {"ok": False, "msg": "lỗi: %s" % e}

    def _board_port(self, name):
        with MGR.lock:
            return MGR.board_map.get(name)

    def board_reflash(self, name):
        """«Nạp lại firmware» cho board của máy `name` — nạp đè bản firmware mới nhất, GIỮ tên (và ghép nối Bluetooth: iPhone tự nối lại)."""
        port = self._board_port(name)
        if not port:
            return {"ok": False, "log": "Không thấy board «%s» đang cắm (bấm «Quét board»)." % name}
        return self.esp_flash(port, name)

    def board_erase(self, name):
        """«Xoá firmware» của board máy `name` (xoá sạch flash — mất ghép nối Bluetooth, phải nạp lại + ghép lại trên iPhone)."""
        port = self._board_port(name)
        if not port:
            return {"ok": False, "log": "Không thấy board «%s» đang cắm (bấm «Quét board»)." % name}
        return self.esp_erase(port)

    # ---- điều khiển lẻ (dùng trong trình dựng bước) ----
    def run_step(self, name, step):
        with _Using(name) as why:
            if why:
                return {"ok": False, "msg": why}
            tr = HISTORY.tracker(name)
            try:
                nav = MGR.session(name)
                tr.run_begin("chạy thử một bước")
                ref = engine.capture_ref(nav, step)          # ảnh mẫu (màn hình ngay trước bước) cho bước chưa có
                ok, msg = engine.run_step(nav, step)
                return dict({"ok": ok, "msg": msg}, **({"screen": ref} if ok and ref else {}))
            except Exception as e:
                return {"ok": False, "msg": str(e)}
            finally:
                tr.run_end()

    # ---- NHÓM (group) + chạy/dừng từng máy ----
    def groups_list(self):
        return store.get_groups()

    def group_save(self, group):
        return store.save_group(group)

    def group_delete(self, group_id):
        try:
            g = store.get_group(group_id)
        except store.DataError as e:
            return {"ok": False, "error": "Chưa xoá nhóm: %s" % e}
        if g:
            # (nhóm của máy đang giữ KHÔNG rõ — bản ghi treo cũ không ghi nhóm, sổ đơn không đọc được — thì có thể chính là nhóm này → chưa xoá)
            # Máy «chưa rõ» thì chỉ cản nhóm có nó (dấu «mọi máy»: cản mọi nhóm).
            # Máy giữ đơn đối soát / treo MÀ CÒN chưa rõ (`lost`) thì cản cả hai loại nhóm.
            has = lambda c: c["any"] or c["name"] in (g.get("devices") or [])
            mine = lambda c: has(c) if c.get("unsure") else c["group_id"] in (None, g.get("id")) or bool(c.get("lost") and has(c))
            held = [c for c in RUNNER.customers() if c["hold"] and mine(c)]
            unread = next((c for c in held if c["name"] == RUNNER.UNREAD), None)
            held = [c["name"] for c in held if c is not unread]
            if unread is not None and not held:
                return {"ok": False, "error": "Chưa xoá nhóm: %s." % unread["hold"]}
            if held:        # xoá nhóm không phải lời xác nhận «đã đối soát»: còn máy đang giữ thì chưa xoá
                return {"ok": False, "error": "Nhóm còn máy đang DỪNG CHỜ NGƯỜI KIỂM TRA (%s) — kiểm tra và bấm «Đã kiểm tra xong» trên các máy đó "
                                              "rồi mới xoá nhóm." % ", ".join(held)}
            RUNNER.stop_group(g)
        try:
            store.delete_group(group_id)
        except store.DataError as e:
            return {"ok": False, "error": "Chưa xoá nhóm (các máy đang chạy theo nhóm này đã được yêu cầu dừng): %s" % e}
        return {"ok": True}

    def group_add_device(self, group_id, name):
        """Thêm máy vào nhóm (máy có thể ở nhiều nhóm; các nhóm khác của máy giữ nguyên)."""
        return {"ok": bool(store.add_device_to_group(name, group_id))}

    def group_remove_device(self, group_id, name):
        """Bỏ máy khỏi MỘT nhóm."""
        return {"ok": bool(store.remove_device_from_group(name, group_id))}

    @staticmethod
    def _orders_ready(orders, what):
        """Cấu hình nhận đơn `orders` của kịch bản đủ để chạy chưa → None, hoặc câu báo thiếu gì. (Luật của pool + các giai đoạn bắt buộc
        được kiểm đầy đủ lúc máy bắt đầu nhận đơn — runner dừng máy và nói rõ thiếu gì.)"""
        o = store.api_defaults(orders)
        if not o["pool"]:
            return "%s chưa chọn pool của gateway." % what
        try:
            _gateway().pool(o["pool"])
        except GatewayError as e:
            if not e.file_busy:
                return e.vi()
            # tệp cài đặt / mã bản tool chỉ đang bị giữ → vẫn cho chạy: vòng nhận đơn tự chờ đọc được rồi mới hỏi pool, mở máy, xin đơn (Runner._run_api)
            if not o["gw_steps_copied"]:
                return None                          # bước đời cũ còn chưa chép về nên chưa biết thiếu bước nào — vòng nhận đơn chép rồi kiểm đủ
        if not jobflow.order_steps(o["steps"])["purchase"]:
            return "%s chưa có «các bước mua 1 gói»." % what
        return None

    @staticmethod
    def _takes_orders(g, script=None):
        """Lần chạy này có NHẬN ĐƠN CỦA KHÁCH không: kịch bản được chọn có cách chạy «nhận đơn từ web nạp»."""
        sc = store.pick_script(g, script)
        return bool(sc and sc.get("mode") == "orders")

    @staticmethod
    def _adopt_gateway_steps(g, script=None):
        """Kịch bản nhận đơn CHƯA chép bước đời cũ từ web nạp → chép (một lần; xem store.adopt_gateway_steps). Trả (nhóm đọc lại sau khi
        chép, {giai đoạn: số bước vừa chép}); không phải kịch bản nhận đơn / đã chép / chưa chọn pool → (nhóm như cũ, None).
        Không đọc được pool → ném GatewayError; bước đời cũ SAI DẠNG ở giai đoạn kịch bản đang trống → ném stepexec.ConfigError. Cả hai đều
        chưa đánh dấu gì (lần sau thử lại) và người gọi KHÔNG được cho máy chạy."""
        sc = store.pick_script(g, script)
        o = store.api_defaults(sc.get("orders")) if sc and sc.get("mode") == "orders" else None
        if not (o and o["pool"] and not o["gw_steps_copied"]):
            return g, None
        legacy, bad = jobflow.legacy_gateway_steps(_gateway().pool(o["pool"]))
        res = store.adopt_gateway_steps(g["id"], sc["id"], legacy, bad)
        if res is None:
            return g, None
        if res["blocked"]:
            raise stepexec.ConfigError(jobflow.legacy_blocked_text(res["blocked"]))
        return (store.get_group(g["id"]) or g), res["copied"]

    def orders_adopt(self, group_id, script_id):
        """Giao diện gọi khi mở một kịch bản nhận đơn chưa chép bước đời cũ từ web nạp: chép (một lần) rồi trả nhóm mới nhất để vẽ lại.
        Không chép được vì bước đời cũ sai dạng → `blocked` kèm lời báo (giao diện hiện cho người vận hành)."""
        g = store.get_group(group_id)
        if not g:
            return {"ok": False, "error": "nhóm không tồn tại"}
        try:
            g, copied = Api._adopt_gateway_steps(g, script_id)
        except GatewayError as e:
            return {"ok": False, "error": e.vi()}
        except stepexec.ConfigError as e:
            return {"ok": False, "blocked": True, "error": "Chưa chép được: %s." % e}
        return {"ok": True, "copied": copied or {}, "group": g}

    @staticmethod
    def _with_copy(result, g, copied):
        """Kết quả chạy kèm `copied` + `group` (nhóm mới nhất) khi lần gọi này vừa chép bước đời cũ vào kịch bản — KỂ CẢ khi sau đó không chạy
        được: bước đã nằm trong kịch bản đã lưu, trình sửa phải nạp lại bản đó."""
        return dict(result, copied=copied, group=g) if copied is not None else result

    def _runnable(self, g, script=None):
        """Nhóm (và kịch bản `script`) đủ điều kiện chạy chưa → None, hoặc câu báo thiếu gì."""
        drv = _driver_job()
        if drv:
            return drv
        scripts = g.get("scripts") or []
        if not scripts:
            return "Nhóm chưa có kịch bản nào."
        sc = store.pick_script(g, script)
        if sc is None:
            if script:
                return "Nhóm không có kịch bản «%s» (hoặc tên trùng nhau). Các kịch bản: %s." % (script, ", ".join(s["name"] for s in scripts))
            return "Nhóm có %d kịch bản — nói rõ chạy kịch bản nào (%s)." % (len(scripts), ", ".join(s["name"] for s in scripts))
        if sc.get("mode") == "orders":
            return Api._orders_ready(sc.get("orders"), "Kịch bản «%s»" % sc["name"])
        if not sc["steps"]:
            return "Kịch bản «%s» chưa có bước nào." % sc["name"]
        return None

    def _running_what(self, names):
        """{tên máy: «nhóm · kịch bản»} cho các máy trong `names` ĐANG CHẠY việc gì đó (một máy chỉ chạy một kịch bản một lúc)."""
        out = {}
        st = RUNNER.status()
        for n in names:
            w = st.get(n) or {}
            if w.get("running"):
                what = " · ".join(x for x in (w.get("group_name"), w.get("script_name")) if x)
                out[n] = what or "việc khác"
        return out

    def _held_what(self, g, names, script=None):
        """{tên máy: lý do} cho các máy trong `names` đang DỪNG CHỜ NGƯỜI KIỂM TRA mà nhóm `g` không được phép chạy đè lên (chỉ chính kịch bản nhận đơn
        đã gây ra trạng thái đó mới «Chạy lại» được — và ở chế độ web thì không ai được: gỡ giữ là lời xác nhận của người vận hành)."""
        out = {}
        st = RUNNER.status()
        # sổ đơn HỎNG: kịch bản nhận đơn vẫn chạy được trên máy không mang trạng thái giữ nào khác — máy đó cất tệp hỏng rồi tự dừng giữ, không chạm iPhone
        settle = WEBDEV is None and Api._takes_orders(g, script) and RUNNER.journal_corrupt()
        for n in names:
            if settle and not (RUNNER.workers.get(n) or {}).get("hold"):
                continue
            hold = RUNNER.hold_reason(n)
            if hold and WEBDEV is None and Api._takes_orders(g, script) and RUNNER.unsure_only(n):
                hold = None                                               # máy «chưa rõ»: vòng nhận đơn hỏi web nạp TRƯỚC khi chạm iPhone — đó là một cách gỡ
            w = st.get(n) or {}
            # «Chạy lại» chỉ dành cho CHÍNH lần nhận đơn đã để máy ở trạng thái giữ: cùng nhóm, và (với kịch bản nhận đơn) cùng kịch bản
            same_orders = Api._takes_orders(g, script) and w.get("group_id") == g.get("id") and w.get("script_id") == (store.pick_script(g, script) or {}).get("id")
            if hold and (WEBDEV is not None or not same_orders):       # chế độ web: «Chạy lại» cũng là gỡ giữ → chỉ làm ở app cửa sổ
                out[n] = hold
            elif not (st.get(n) or {}).get("running"):
                hit = _customer_conflict(n)                               # tên khác nhưng CÙNG iPhone / board với một máy của khách
                if hit and hit != n:
                    out[n] = "cùng iPhone / board với máy «%s» đang làm đơn của khách / dừng chờ kiểm tra" % hit
        return out

    def group_run(self, group_id, names=None, script=None):
        """Chạy một kịch bản của nhóm trên các máy (mặc định: mọi máy của nhóm) — máy nào đang bận việc khác thì bỏ qua và báo trong `busy`.
        Kịch bản nhận đơn vừa được chép bước đời cũ từ web nạp (một lần) thì kết quả kèm `copied` + `group` (nhóm mới nhất)."""
        g = store.get_group(group_id)
        if not g:
            return {"ok": False, "error": "nhóm không tồn tại"}
        if Api._takes_orders(g, script) and not RUNNER.allow_api:
            return {"ok": False, "error": WEB_NO_ORDERS}
        try:
            g, copied = Api._adopt_gateway_steps(g, script)
        except GatewayError as e:
            if not e.file_busy:                       # (tệp chỉ đang bị giữ → vòng nhận đơn chờ rồi tự chép, xem _orders_ready)
                return {"ok": False, "error": e.vi()}
            copied = None
        except stepexec.ConfigError as e:
            return {"ok": False, "error": "Chưa chạy: %s." % e}
        return Api._with_copy(self._group_run(g, names, script), g, copied)

    def _group_run(self, g, names, script):
        why = self._runnable(g, script)
        if why:
            return {"ok": False, "error": why}
        sc = store.pick_script(g, script)
        targets = list(names) if names is not None else list(g.get("devices") or [])
        stray = [n for n in targets if n not in (g.get("devices") or [])]
        if stray:
            return {"ok": False, "error": "Máy không thuộc nhóm «%s»: %s." % (g.get("name"), ", ".join(map(str, stray)))}
        held = self._held_what(g, targets, script)        # máy đang giữ chờ kiểm tra: KHÔNG khởi động (kể cả cố ý), báo lại cho người bấm
        go = [n for n in targets if n not in held]
        _rename_gate(*go)                                 # đổi tên dở: thử làm nốt trước; vẫn dở thì start_machine từ chối máy đó, lý do ở data_trouble
        started, why = CLAIMS.start(go, lambda: RUNNER.start_group(g, go, sc))
        if why:
            return {"ok": False, "error": why}
        left = [n for n in go if n not in (started or [])]
        busy, stuck = self._running_what(left), {}
        for n in left:
            if n not in busy and RUNNER.is_parked(n):
                busy[n] = "đang DỪNG để xử lý tay — bấm «Tiếp tục» trên máy đó"
            elif n not in busy:
                # máy không bận gì mà không chạy được: tệp dữ liệu / khoá chủ sổ
                stuck[n] = busy[n] = RUNNER.data_trouble(n, orders=(sc or {}).get("mode") == "orders") or "không chạy được lúc này"
        out = {"ok": True, "started": started, "busy": busy, "held": held}
        if stuck and not started:            # không máy nào chạy mà không phải vì các máy đang bận / đang giữ → không phải «đã chạy»
            says = {}
            for n, why in stuck.items():
                says.setdefault(why, []).append(n)
            out.update(ok=False, error="Không máy nào chạy được — %s" % "; ".join("%s: %s" % (", ".join(ns), why) for why, ns in says.items()))
        return out

    def group_stop(self, group_id, force=False, script=None):
        """Dừng các máy đang chạy việc của nhóm này. Có `script` → chỉ những máy đang chạy ĐÚNG kịch bản đó; không nêu → mọi việc của nhóm
        (kể cả máy đang chạy một kịch bản đã bị xoá khỏi nhóm)."""
        sid = None
        if script:
            # Nút DỪNG không được phụ thuộc việc đọc tệp: nhận ra kịch bản theo VIỆC ĐANG CHẠY (bộ chạy nhớ nhóm + kịch bản của từng máy); không khớp
            # việc nào mới tra tệp nhóm (vd kịch bản vừa đổi tên)
            norm = lambda s: " ".join(str(s or "").split()).lower()
            on = [w for n, w in list(RUNNER.workers.items()) if w.get("group_id") == group_id and RUNNER.is_running(n)]
            sids = {w.get("script_id") for w in on if w.get("script_id") == script} or {w.get("script_id") for w in on if norm(w.get("script_name")) == norm(script)}
            if len(sids) == 1:
                sid = sids.pop()
            else:
                try:
                    g = store.get_group(group_id)
                except store.DataError as e:
                    return {"ok": False, "error": "Chưa dừng: không máy nào của nhóm đang chạy đúng kịch bản «%s», và %s" % (script, e)}
                if g is None:
                    return {"ok": True}
                sc = store.pick_script(g, script)
                if sc is None:
                    return {"ok": False, "error": "Nhóm không có kịch bản «%s»." % script}
                sid = sc["id"]
        RUNNER.stop_group({"id": group_id}, bool(force), sid)          # không bao giờ gỡ «dừng chờ kiểm tra» (xem machine_ack)
        return {"ok": True}

    def machine_run(self, group_id, name, script=None, start_at=None):
        """Chạy máy `name` theo nhóm / kịch bản. start_at (số thứ tự bước, 0 = bước 1): «chạy tiếp từ bước N» — chỉ với kịch bản 1 lần / lặp;
        vòng đầu bỏ qua các bước trước N. Kịch bản nhận đơn không nhận (không bao giờ nhảy vào giữa đơn của khách)."""
        g = store.get_group(group_id)
        if not g:
            return {"ok": False, "error": "nhóm không tồn tại"}
        if Api._takes_orders(g, script) and not RUNNER.allow_api:
            return {"ok": False, "error": WEB_NO_ORDERS}
        try:
            g, copied = Api._adopt_gateway_steps(g, script)
        except GatewayError as e:
            if not e.file_busy:                       # (như group_run)
                return {"ok": False, "error": e.vi()}
            copied = None
        except stepexec.ConfigError as e:
            return {"ok": False, "error": "Chưa chạy: %s." % e}
        return Api._with_copy(self._machine_run(g, name, script, start_at), g, copied)

    def _machine_run(self, g, name, script, start_at):
        why = self._runnable(g, script)
        if why:
            return {"ok": False, "error": why}
        sc = store.pick_script(g, script)
        if name not in (g.get("devices") or []):
            return {"ok": False, "error": "Máy «%s» không thuộc nhóm «%s»." % (name, g.get("name"))}
        start = 0
        if start_at not in (None, "", 0, "0"):
            if sc is None or sc.get("mode") == "orders":
                return {"ok": False, "error": "«Chạy từ bước N» chỉ dùng cho kịch bản chạy 1 lần / lặp lại — kịch bản nhận đơn luôn chạy từ đầu mỗi đơn."}
            try:
                start = int(start_at)
            except (TypeError, ValueError):
                start = -1
            if isinstance(start_at, bool) or not 0 <= start < len(sc.get("steps") or []):
                return {"ok": False, "error": "Kịch bản «%s» không có bước %s (có %d bước)." % (sc["name"], start_at if start < 0 else start + 1, len(sc.get("steps") or []))}
        held = self._held_what(g, [name], script).get(name)
        if held:
            if RUNNER.viewing():                              # (lời giữ đã nói phải mở cửa sổ nào)
                return {"ok": False, "error": "Máy «%s» chưa chạy: %s." % (name, held)}
            return {"ok": False, "error": "Máy đang DỪNG CHỜ NGƯỜI KIỂM TRA (%s) — kiểm tra máy và xác nhận «Đã kiểm tra xong»%s rồi mới chạy việc khác trên máy này."
                                          % (held, " ở app dạng cửa sổ" if WEBDEV is not None else "")}
        why = _rename_gate(name)
        if why:
            return {"ok": False, "error": "Máy «%s» chưa chạy: %s" % (name, why)}
        ok, why = CLAIMS.start([name], lambda: RUNNER.start_machine(name, g, sc, start_at=start))
        if why:
            return {"ok": False, "error": why}
        if not ok:
            busy = self._running_what([name]).get(name)
            if busy:
                return {"ok": False, "error": "Máy đang chạy %s — một máy chỉ chạy một kịch bản một lúc, dừng bên đó rồi mới chạy ở đây." % busy}
            if RUNNER.is_parked(name):
                return {"ok": False, "error": "Máy «%s» đang DỪNG để xử lý tay — bấm «Tiếp tục» trên máy đó rồi mới chạy." % name}
            why = RUNNER.data_trouble(name, orders=(sc or {}).get("mode") == "orders")
            return {"ok": False, "error": ("Máy «%s» chưa chạy: %s" % (name, why)) if why else "Máy không chạy được lúc này."}
        return {"ok": True, "started": ok}

    def machine_pause(self, name):
        """«Dừng máy» để xử lý tay: máy đang chạy thì tạm dừng (không kết thúc việc đang chạy); máy đang nghỉ thì từ giờ không kịch bản / đơn
        nào chạy lên nó. Máy giữ trạng thái này cho tới khi bấm «Tiếp tục»."""
        if name not in RUNNER.workers and name not in MGR.board_map:      # (máy đang chạy / đang cắm: dừng ngay, không đọc tệp nào)
            try:
                known = {d["name"] for d in store.get_devices()}
            except store.DataError:
                known = {name}                       # không đọc được danh sách máy → vẫn cho dừng
            if name not in known and name not in RUNNER.status():
                return {"ok": False, "error": "Không có máy «%s»." % name}
        RUNNER.pause_machine(name)
        # in_use: đang có MỘT lệnh chạy dở trên máy (thử bước / thử kịch bản trên giao diện, hoặc AI / dòng lệnh). Lệnh đó làm nốt rồi mới
        # hết — «Dừng máy» chỉ chặn các lệnh SAU đó.
        return {"ok": True, "running": RUNNER.is_running(name), "in_use": name in CLAIMS.names()}

    def machine_resume(self, name):
        """«Tiếp tục»: bỏ trạng thái đang dừng của máy; việc đang tạm dừng (nếu có) chạy tiếp."""
        if RUNNER.resume_machine(name):
            return {"ok": True}
        return {"ok": False, "error": "Máy «%s» không đang dừng." % name}

    def stop_all(self, force=False):
        """DỪNG TẤT CẢ máy đang chạy (máy đang nhận đơn: làm nốt đơn dở rồi dừng; force: bỏ dở ngay). Không gỡ trạng thái «dừng chờ kiểm tra» —
        việc đó chỉ người vận hành làm từng máy."""
        n = len(RUNNER.running_names())
        RUNNER.stop_all(bool(force))
        return {"ok": True, "stopped": n}

    def machine_stop(self, name, force=False):
        """force=False: (chế độ API) không nhận đơn mới, làm nốt đơn đang dở rồi dừng.
        force=True: bỏ dở ngay — chưa chạm luồng mua thì báo failed, đã chạm thì báo review."""
        hold = RUNNER.hold_reason(name)
        if hold:            # máy đã dừng và đang giữ: «Dừng» không làm gì và KHÔNG phải lời xác nhận — dùng «Đã kiểm tra xong» (machine_ack)
            return {"ok": False, "error": "Máy «%s» đã dừng và đang CHỜ NGƯỜI KIỂM TRA (%s).%s" % (name, hold, "" if RUNNER.viewing() else " Kiểm tra máy rồi bấm «Đã kiểm tra xong».")}
        RUNNER.stop_machine(name, bool(force))
        return {"ok": True}

    def machine_ack(self, name):
        """«Đã kiểm tra xong»: người vận hành xác nhận đã kiểm tra / đối soát máy đang dừng chờ → gỡ trạng thái giữ. Chỉ nhận ở app dạng CỬA SỔ:
        trang web có thể đang do AI điều khiển, mà lời xác nhận này phải là của người."""
        hold = RUNNER.hold_reason(name)
        if not hold:
            return {"ok": False, "error": "Máy «%s» không ở trạng thái chờ kiểm tra." % name}
        if WEBDEV is not None:
            return {"ok": False, "error": "Máy «%s» đang DỪNG CHỜ NGƯỜI KIỂM TRA (%s). Xác nhận «đã kiểm tra xong» chỉ làm được ở app dạng cửa sổ "
                                          "(chạy `python app/gui.py` không kèm --web)." % (name, hold)}
        ok = bool(RUNNER.ack_hold(name))
        if not ok and RUNNER.viewing():
            return {"ok": False, "error": "Máy «%s»: CHƯA gỡ — %s." % (name, RUNNER.viewing())}
        if not ok and RUNNER._journal_unread():
            return {"ok": False, "error": "Máy «%s»: %s." % (name, RUNNER._journal_unread())}
        if not ok and RUNNER._journal_hold(name):
            return {"ok": False, "error": "Máy «%s» có đơn đang TREO «kẹt sau đăng nhập» (game vẫn ở tài khoản của khách) — chỉ quản trị xử lý trên web "
                                          "(tiếp tục từ bước… / đã nạp tay / huỷ + hoàn), hoặc Chạy lại kịch bản nhận đơn rồi «Tiếp tục từ bước…»." % name}
        if not ok and RUNNER.lock_trouble():                  # (lời xác nhận ghi vào sổ đơn / dấu «chưa rõ», mà hai tệp đó chỉ ghi được khi mở được tệp khoá)
            return {"ok": False, "error": "Máy «%s»: CHƯA gỡ — %s." % (name, RUNNER.lock_trouble())}
        if not ok and (RUNNER.hold_unread(name) or RUNNER._unsure_hold(name)):      # (máy mang cả hai dấu: ack_hold ghi dấu này trước)
            return {"ok": False, "error": "Máy «%s»: CHƯA gỡ — không ghi được lời xác nhận vào app/data/%s (tệp đang bị chương trình khác giữ / hết chỗ / thiếu quyền). "
                                          "Bấm lại sau ít giây." % (name, RUNNER.journal.UNSURE)}
        if not ok and RUNNER._review_hold(name):
            return {"ok": False, "error": "Máy «%s»: CHƯA gỡ — không ghi được lời xác nhận vào sổ đơn «%s». Bấm lại sau ít giây." % (name, RUNNER._book())}
        return {"ok": ok}

    def machine_hold_resume(self, name, step, not_bought=False):
        """«Tiếp tục từ bước…» cho máy có đơn TREO «kẹt sau đăng nhập» (FARM-TOOL.md §4.3): máy báo web (hold/resume) rồi chạy tiếp từ bước đó.
        Lời của NGƯỜI vận hành — chỉ nhận ở app dạng CỬA SỔ (trang web có thể đang do AI điều khiển; AI / MCP / dòng lệnh không có lệnh này)."""
        if WEBDEV is not None:
            return {"ok": False, "error": "«Tiếp tục từ bước…» của máy đang giữ đơn khách chỉ làm được ở app dạng cửa sổ (chạy `python app/gui.py` "
                                          "không kèm --web) — hoặc quản trị bấm trên trang đơn của web nạp / Telegram."}
        ok, msg = RUNNER.hold_resume(str(name), str(step or ""), not_bought is True)
        return {"ok": ok, ("message" if ok else "error"): msg}

    def machine_manual(self, name, action):
        """MỘT thao tác tay của NGƯỜI VẬN HÀNH lên máy có đơn TREO «kẹt sau đăng nhập» (khung «Xử lý tay»: bấm / kéo trên ảnh, phím, gõ chữ) để tự
        gỡ rồi bấm «Tiếp tục từ bước…». Chỉ app cửa sổ (_ManualHold). Không đổi trạng thái treo, không gọi web; mỗi thao tác một dòng nhật ký."""
        name = str(name)
        try:
            guard, app = RUNNER.hold_guard(name)
        except store.DataError as e:
            return {"ok": False, "error": "Chưa thao tác: %s" % e}
        try:
            step, said = _manual_step(action, app)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        hold = _ManualHold(name)
        with hold as why:
            if why:
                return {"ok": False, "error": why}
            t0 = time.monotonic()
            try:
                nav = hold.session()
                bad = jobflow.preflight(nav)
                if bad:                                  # Bluetooth rớt / board im: từng lệnh chờ hết hạn, một cú vuốt có thể đứng nhiều phút → từ chối ngay
                    raise RuntimeError(bad)
                # không mua qua app: đang có bảng mua App Store / hộp mật khẩu Apple → chỉ cho bấm để ĐÓNG chúng (jobflow.manual_gate); nhìn màn hình
                # MỚI trước khi làm và lần nữa lúc con trỏ tới nơi
                with stepexec.careful_ocr(nav):
                    do, stop = jobflow.manual_gate(nav, step, guard)
                    if do is None:
                        ok, msg = False, stop
                    elif step["type"] == "tap":
                        late = []

                        def still(im):                   # ngay trước cú bấm: màn hình MỚI vẫn cho đúng cú bấm này
                            again, why2 = jobflow.manual_gate(nav, step, guard, im)
                            late[:] = [] if again == do else [why2 or "màn hình vừa đổi — chưa bấm, chụp lại rồi thử"]
                            return not late
                        ok, msg, _ = stepexec._tap(nav, do["x"], do["y"], verify=still, abort=hold.cancel)
                        if not ok and late:
                            msg = late[0]
                    else:
                        ok, msg, _ = stepexec.exec_step(nav, step, {}, hold.cancel)
            except stepexec.Aborted:
                ok, msg = False, "đã cắt giữa chừng (bấm Dừng, hoặc thao tác quá lâu)"
            except Exception as e:
                ok, msg = False, "lỗi %s: %s" % (e.__class__.__name__, e)
            RUNNER._log(name, "Thao tác tay (đơn đang treo): %s%s" % (said, "" if ok else " — không được (sau %d giây)" % (time.monotonic() - t0)), "" if ok else "warn")
        return {"ok": True} if ok else {"ok": False, "error": "%s: %s" % (said, msg or "không làm được")}

    def run_status(self):
        return RUNNER.status()

    # ---- theo dõi: máy nào đang chạy bước nào + lịch sử theo máy / theo đơn ----
    def history_live(self):
        """{tên máy: việc đang làm}: lượt chạy (nhóm · kịch bản), đơn, giai đoạn, bước thứ mấy / tổng số, bước vừa xong."""
        return {"ok": True, "now": round(time.time(), 2), "live": HISTORY.live()}

    def history_machine(self, name, limit=300, before=None):
        try:
            return {"ok": True, "name": name, "events": HISTORY.machine(str(name), int(limit or 300), float(before) if before else None)}
        except Exception as e:
            return {"ok": False, "error": str(e), "events": []}

    def history_orders(self, limit=200, machine=None):
        try:
            return {"ok": True, "orders": HISTORY.orders(int(limit or 200), str(machine) if machine else None)}
        except Exception as e:
            return {"ok": False, "error": str(e), "orders": []}

    def history_order(self, order_id):
        try:
            return dict(HISTORY.order(order_id), ok=True)
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def run_log(self):
        """Nhật ký gần đây của các máy đang nhận đơn (để hiện lại khi mở tab)."""
        return RUNNER.log_tail()

    def test_flow(self, name, steps):
        """Chạy thử nguyên kịch bản (1 lượt) trên 1 máy — dùng trong trình dựng."""
        with _Using(name) as why:
            if why:
                return {"ok": False, "error": why}
            tr = HISTORY.tracker(name)
            try:
                nav = MGR.session(name)
                tr.run_begin("chạy thử kịch bản")
                return {"ok": True, "results": engine.run_flow(nav, steps, capture=True)}
            except Exception as e:
                return {"ok": False, "error": str(e)}
            finally:
                tr.run_end()

    def test_api_steps(self, name, steps, vars=None):
        """Chạy thử các bước của chế độ API trên 1 máy bằng ĐÚNG bộ chạy dùng khi nạp thật
        (bấm an toàn, dò chữ nhiều cách viết, thế {{biến}}). `vars` = giá trị thử cho các biến."""
        with _Using(name) as why:
            if why:
                return {"ok": False, "error": why}
            try:
                nav = MGR.session(name)
            except Exception as e:
                return {"ok": False, "error": str(e)}
            vars = {str(k): str(v) for k, v in (vars or {}).items()}
            tr = HISTORY.tracker(name)
            tr.run_begin("chạy thử một giai đoạn" if len(steps or []) > 1 else "chạy thử một bước")
            try:
                return self._test_api_steps(nav, steps, vars)
            finally:
                tr.run_end()

    @staticmethod
    def _test_api_steps(nav, steps, vars):
            results = []
            stepexec.watch_phase(nav, None, len(steps or []))
            for i, st in enumerate(steps or []):
                ref = engine.capture_ref(nav, st)            # ảnh mẫu (màn hình ngay trước bước) cho bước thao tác chưa có
                try:
                    ok, msg, _ = stepexec.exec_step(nav, st, vars)
                except (stepexec.ConfigError, stepexec.InputError) as e:
                    ok, msg = False, str(e)
                except Exception as e:
                    ok, msg = False, "lỗi: %s" % e
                results.append(dict({"i": i, "type": st.get("type"), "ok": ok,
                                     "msg": stepexec.describe(st, vars) + ((" — " + msg) if msg else "")}, **({"screen": ref} if ok and ref else {})))     # (bước có điều kiện: «đã bấm» hay «không thấy — bỏ qua»)
                if not ok:
                    break
                time.sleep(stepexec.STEP_GAP)
            return {"ok": True, "results": results}

    # ---- kết nối web nạp (cho các kịch bản nhận đơn) ----
    def gateway_get(self):
        s = store.get_settings()
        key = s.get("gateway_key") or ""
        return {"url": s.get("gateway_url") or "", "has_key": bool(key), "key_hint": (key[:8] + "…") if key else ""}

    def gateway_save(self, url, key=None):
        if WEBDEV is not None:
            # Khoá gateway là chìa vào đơn của khách; bản web (có thể đang do AI điều khiển) không chạy đơn nên cũng không được đổi nơi gửi khoá tới.
            return {"ok": False, "error": "Cấu hình web nạp chỉ đổi được ở app dạng cửa sổ (chạy `python app/gui.py` không kèm --web)."}
        url = (url or "").strip().rstrip("/")
        if url and not re.match(r"^https?://[^\s/]+", url):
            return {"ok": False, "error": "Địa chỉ web nạp phải bắt đầu bằng http:// hoặc https://"}
        was = _origin(store.get_settings().get("gateway_url"))
        held = [c for c in RUNNER.customers() if c["hold"]] if was and was != _origin(url) else []
        if held:
            # Máy đang giữ đơn hỏi web theo MÃ ĐƠN: sang web khác thì mã đó là đơn của người khác (đã chốt → máy tự gỡ nhầm), và «không còn giao đơn nào» của web mới làm mất
            # dấu máy chưa rõ
            unread = next((c["hold"] for c in held if c["name"] == RUNNER.UNREAD), None)
            return {"ok": False, "error": "Chưa đổi sang web nạp khác: %s." % (unread or "còn máy đang DỪNG CHỜ NGƯỜI KIỂM TRA, giữ đơn của web nạp hiện tại (%s) — xử lý xong các "
                                                                               "máy đó («Đã kiểm tra xong») rồi mới đổi" % ", ".join(c["name"] for c in held))}
        patch = {"gateway_url": url}
        new_key = str(key).strip() if key else ""
        if new_key:
            patch["gateway_key"] = new_key
        else:               # để trống = giữ khoá đang lưu — CHỈ khi vẫn là máy chủ cũ; đổi máy chủ mà giữ khoá cũ là gửi khoá cho máy chủ mới
            old = store.get_settings()
            if old.get("gateway_key") and _origin(old.get("gateway_url")) != _origin(url):
                return {"ok": False, "error": "Đổi địa chỉ web nạp sang máy chủ khác thì phải NHẬP LẠI khoá Tool (khoá cũ không tự gửi sang máy chủ mới)."}
        store.save_settings(patch)
        PRESENCE.kick()                       # cấu hình mới → tự báo ngay theo địa chỉ / khoá mới
        return self.gateway_test()

    def gateway_sync(self, now=False):
        """Trạng thái luồng TỰ BÁO cho web nạp (máy nào rảnh ở kịch bản nào + danh mục kịch bản). now=True: báo ngay thay vì chờ nhịp kế.
        Chỉ gửi tới địa chỉ web nạp + khoá đã lưu; nội dung bước, UDID không nằm trong lời báo (xem presence.py)."""
        if now:
            PRESENCE.kick()
        return PRESENCE.state()

    def gateway_test(self):
        try:
            r = _gateway().ping()
            return {"ok": True, "key": r.get("key"), "server_time": r.get("server_time")}
        except GatewayError as e:
            return {"ok": False, "error": e.vi()}

    def gateway_pools(self):
        try:
            return {"ok": True, "pools": _gateway().pools()}
        except GatewayError as e:
            return {"ok": False, "error": e.vi(), "pools": []}

    # ---- ảnh mẫu của bước (kiểm màn hình trước khi làm) ----
    def screen_capture(self, name):
        """Chụp ẢNH MẪU từ màn hình đang hiện của máy `name` (nút «Chụp lại ảnh mẫu» trong trình sửa bước)."""
        with _Using(name) as why:
            if why:
                return {"ok": False, "error": why}
            try:
                nav = MGR.session(name)
                priv = _web_privacy(name) if WEBDEV is not None else None
                if priv:
                    return {"ok": False, "error": priv}
                return {"ok": True, "screen": stepexec.capture_screen(nav)}
            except Exception as e:
                return {"ok": False, "error": str(e)}

    # ---- AI xử lý màn hình lạ (quảng cáo / hộp thông báo) ----
    @staticmethod
    def _key_hint(k):
        return ("…" + k[-4:]) if len(k) >= 24 else ("đã lưu" if k else "")

    def ai_screen_get(self):
        """Cấu hình AI cho trang «Thông báo & AI»: bật / tắt, nhà cung cấp đang dùng, và cấu hình RIÊNG của từng nhà cung cấp.
        Không bao giờ trả key (chỉ 4 ký tự cuối khi key dài)."""
        st = store.get_settings()
        c = aiscreen.config(st)
        provs = {p: {"has_key": bool(e["key"]), "key_hint": self._key_hint(e["key"]), "model": e["model"], "base_url": e["base_url"],
                     "default_model": aiscreen.DEFAULT_MODEL[p]} for p, e in aiscreen.providers(st).items()}
        return {"provider": c["provider"], "model": c["model"], "base_url": c["base_url"], "enabled": c["enabled"],
                "has_key": bool(c["key"]), "key_hint": self._key_hint(c["key"]), "usable": aiscreen.usable(c),
                "defaults": aiscreen.DEFAULT_MODEL, "providers": provs, "editable": WEBDEV is None}

    def ai_settings_save(self, cfg):
        """Lưu cả trang cấu hình AI: {"enabled", "active", "providers": {"anthropic": {model, key, base_url}, "openai": {…}}}.
        Mỗi nhà cung cấp giữ key riêng; `key` để trống = giữ key đang lưu của nhà cung cấp đó — trừ khi đổi MÁY CHỦ của nó (khi đó phải nhập
        lại: key cũ không tự gửi sang máy chủ mới). Không bao giờ trả key."""
        if WEBDEV is not None:
            # Ảnh màn hình (kể cả lúc làm đơn của khách) được gửi tới máy chủ AI này: bản web (có thể đang do AI điều khiển) không được đổi nơi gửi.
            return {"ok": False, "error": "Cấu hình AI chỉ đổi được ở app dạng cửa sổ (chạy `python app/gui.py` không kèm --web)."}
        cfg = cfg if isinstance(cfg, dict) else {}
        if not isinstance(cfg.get("providers") or {}, dict):
            return {"ok": False, "error": "cấu hình AI sai dạng"}
        st = store.get_settings()
        cur = aiscreen.providers(st)
        active = str(cfg.get("active") or aiscreen.config(st)["provider"]).strip().lower()
        if active not in aiscreen.DEFAULT_MODEL:
            return {"ok": False, "error": "Nhà cung cấp AI chỉ có: anthropic, openai"}
        out = {}
        for p, old in cur.items():
            e = (cfg.get("providers") or {}).get(p)
            if not isinstance(e, dict):
                out[p] = old
                continue
            url = str(e.get("base_url", old["base_url"]) or "").strip().rstrip("/")
            if url and not re.match(r"^https?://[^\s/]+", url):
                return {"ok": False, "error": "%s: địa chỉ máy chủ phải bắt đầu bằng http:// hoặc https://" % p}
            mdl = str(e.get("model", old["model"]) or "").strip()
            if mdl and not re.match(r"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,99}$", mdl):
                return {"ok": False, "error": "%s: tên model không hợp lệ" % p}
            key = str(e.get("key") or "").strip()
            if key and not re.match(r"^[\x21-\x7e]{8,300}$", key):
                return {"ok": False, "error": "%s: API key có ký tự lạ (dấu cách, xuống dòng…) — dán lại đúng key" % p}
            if not key:
                key = old["key"]
                if key and _origin(url) != _origin(old["base_url"]):
                    return {"ok": False, "error": "%s: đổi máy chủ thì phải NHẬP LẠI API key (key cũ không tự gửi sang máy chủ mới)." % p}
            out[p] = {"key": key, "model": "" if mdl == aiscreen.DEFAULT_MODEL[p] else mdl, "base_url": url}
        patch = {"ai_providers": out, "ai_provider": active, "ai_key": None, "ai_model": None, "ai_base_url": None}
        if cfg.get("enabled") is not None:
            patch["ai_screen"] = bool(cfg.get("enabled"))
        store.save_settings(patch)
        return dict(self.ai_screen_get(), ok=True)

    def ai_screen_save(self, provider=None, model=None, key=None, base_url=None, enabled=None):
        """(Kiểu cũ) lưu cấu hình MỘT nhà cung cấp và chọn nó làm nhà cung cấp đang dùng — xem ai_settings_save."""
        prov = str(provider or aiscreen.config(store.get_settings())["provider"]).strip().lower()
        e = {"key": key or ""}
        if model is not None:
            e["model"] = model
        if base_url is not None:
            e["base_url"] = base_url
        return self.ai_settings_save({"active": prov, "enabled": enabled, "providers": {prov: e}})

    def ai_screen_test(self):
        """Hỏi AI một lần với một ảnh thử (vẽ sẵn một hộp «Special offer» có nút X) — để biết key / model / máy chủ dùng được.
        Mỗi lần hỏi đều tốn tiền → chỉ app dạng cửa sổ (bản web có thể đang do AI điều khiển)."""
        if WEBDEV is not None:
            return {"ok": False, "error": "Thử AI chỉ làm được ở app dạng cửa sổ (mỗi lần hỏi đều tốn tiền)."}
        c = aiscreen.config(store.get_settings())
        if not aiscreen.usable(c):
            return {"ok": False, "error": "chưa có API key (hoặc đang tắt)"}
        import numpy as np
        img = np.full((750, 1334, 3), (60, 40, 30), np.uint8)
        cv2.rectangle(img, (367, 150), (967, 600), (240, 240, 240), -1)
        cv2.putText(img, "Special offer!", (450, 300), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (20, 20, 160), 3)
        cv2.putText(img, "Buy now", (560, 520), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (20, 120, 20), 3)
        cv2.putText(img, "X", (925, 195), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 3)
        t0 = time.time()
        try:
            d = aiscreen.ask(c, img, None, "Tap chữ «Shop»", "màn hình khác ảnh mẫu (thử kết nối)")
        except aiscreen.AIError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": str(e)[:200]}
        return {"ok": True, "kind": d["kind"], "reason": d["reason"], "close": d["close_label"], "x": d["x"], "y": d["y"],
                "secs": round(time.time() - t0, 1), "model": c["model"]}

    # ---- VÍ của từng máy (tài khoản Apple + loại tiền + số dư) — TOOL quản lý, gateway chỉ giữ bản sao ----
    _WCUR = {"at": 0.0, "list": [], "pools": {}}

    def _wallet_currencies(self):
        """Loại tiền dùng được = loại tiền các pool mà kịch bản NHẬN ĐƠN của tool đang phục vụ có bán (đọc pool trên web nạp, nhớ 60 giây).
        Kèm chữ giá mẫu của một gói theo từng loại tiền để người khai ví nhìn ra đúng vùng App Store. Web nạp lỗi / chưa cấu hình → []."""
        c = Api._WCUR
        if time.time() - c["at"] < 60:
            return c["list"], c["pools"]
        codes = []
        try:
            groups = store.get_groups()
            store.get_settings()
        except store.DataError:
            return c["list"], c["pools"]             # không đọc được nhóm / cài đặt → danh sách của lần trước, lần gọi sau đọc lại (không nhớ «trống» 60 giây)
        for g in groups:
            for sc in g.get("scripts") or []:
                pc = ((sc.get("orders") or {}).get("pool") or "") if sc.get("mode") == "orders" else ""
                if pc and pc not in codes:
                    codes.append(pc)
        out, pools = [], {}
        try:
            gw = _gateway()
            for pc in codes[:10]:
                p = gw.pool(pc)
                cur = [x for x in (p.get("currencies") or []) if isinstance(x, str)]
                sample = {}
                for k in p.get("packages") or []:
                    for cc, pr in (k.get("prices") or {}).items():
                        if cc not in sample and isinstance(pr, dict) and pr.get("display"):
                            sample[cc] = "%s = %s" % (k.get("name") or k.get("code"), pr["display"])
                pools[pc] = {"name": p.get("name") or pc, "currencies": cur, "sample": sample}
                out += [x for x in cur if x not in out]
        except Exception:
            pass
        c.update(at=time.time(), list=out, pools=pools)
        return out, pools

    def wallet_list(self):
        devs = [{"name": d["name"], "label": d.get("label") or d["name"]} for d in store.get_devices()]
        known = {d["name"] for d in devs}
        ws = wallets.all_wallets()
        for w in ws:
            if w["machine"] not in known:
                devs.append({"name": w["machine"], "label": w["machine"], "gone": True})       # máy đã gỡ khỏi tool nhưng ví còn (để tra / bỏ ví)
        cur, pools = self._wallet_currencies()
        bad = wallets.damage()                                  # sổ ví còn dòng không đọc được → cảnh báo thường trực ở đầu trang
        return {"ok": True, "devices": devs, "wallets": {w["machine"]: w for w in ws}, "currencies": cur, "pools": pools,
                "ledger_warn": bad["text"] if bad else "", "labels": {c: wallets.label(c) for c in set(cur) | {w["currency"] for w in ws}},
                "sync": PRESENCE.state()}

    def _wallet_do(self, fn):
        if WEBDEV is not None:
            # trang web có thể đang do AI điều khiển: tiền + mật khẩu Apple ID chỉ người vận hành sửa, ở app dạng cửa sổ
            return {"ok": False, "error": "Ví (tài khoản Apple, mật khẩu, số dư) chỉ sửa được ở app dạng cửa sổ — bản web chỉ xem."}
        try:
            w = fn()
        except wallets.WalletError as e:
            return {"ok": False, "error": str(e)}
        except (store.DataError, OSError) as e:      # tệp ví đang bị giữ / đĩa lỗi → báo rõ, không làm hỏng lệnh
            return {"ok": False, "error": "Không ghi được ví (%s) — thử lại sau ít giây." % store.err_text(e).rstrip(".")}
        PRESENCE.kick()                     # báo gateway bản sao mới ngay
        return {"ok": True, "wallet": w}

    def wallet_save(self, machine, data=None):
        d = data if isinstance(data, dict) else {}
        try:
            old = wallets.get(str(machine or ""))
        except (wallets.WalletError, store.DataError, OSError) as e:      # không đọc được ví → không biết có đang đổi loại tiền không → không lưu
            return {"ok": False, "error": store.err_text(e)}
        # so theo nhãn ĐÃ chuẩn hoá: gõ «¥» cho ví đang là JPY không phải là đổi loại tiền
        if old and (wallets.currency(d.get("currency")) or str(d.get("currency") or "").strip().upper()) != old["currency"] and (RUNNER.is_running(str(machine)) or RUNNER.hold_reason(str(machine))):
            # đơn đang chạy / chờ đối soát còn tính theo loại tiền cũ → tiền của đơn đó sẽ về sau, rơi vào loại tiền không còn ai thấy
            return {"ok": False, "error": "Máy đang chạy / chờ đối soát — dừng máy (và chốt đơn chờ đối soát) rồi mới đổi loại tiền của ví."}
        return self._wallet_do(lambda: wallets.save(str(machine or ""), d.get("apple_account"), d.get("currency"), d.get("note") or "",
                                                     d.get("active", True) is not False, d.get("password") or None, bool(d.get("clear_password"))))

    def wallet_topup(self, machine, amount, note=""):
        return self._wallet_do(lambda: wallets.topup(str(machine or ""), amount, note or ""))

    def wallet_adjust(self, machine, amount, note=""):
        return self._wallet_do(lambda: wallets.adjust(str(machine or ""), amount, note or ""))

    def wallet_remove(self, machine):
        why = RUNNER.hold_reason(str(machine or ""))
        if why:             # tiền của đơn máy đang giữ chỉ được trừ / nhả khi web chốt — lúc đó ví phải còn
            return {"ok": False, "error": "Chưa bỏ ví: máy «%s» đang dừng chờ người kiểm tra (%s)." % (machine, why)}
        return self._wallet_do(lambda: wallets.remove(str(machine or "")))

    def wallet_ledger(self, machine, limit=200):
        return {"ok": True, "entries": wallets.ledger(str(machine or ""), int(limit or 200))}

    # ---- thông báo Telegram cho admin ----
    def telegram_get(self):
        c = TELEGRAM.config()
        tok = c["token"]
        return {"has_token": bool(tok), "token_hint": (tok.split(":")[0] + ":…") if tok else "", "chat": c["chat"],
                "events": c["events"], "all_events": [{"key": k, "label": v} for k, v in notify.EVENTS.items()],
                "last_error": TELEGRAM.last_error, "sent": TELEGRAM.sent}

    def telegram_save(self, token=None, chat=None, events=None):
        """Lưu cấu hình Telegram. `token` để trống = giữ mã bot đang lưu. Trả cấu hình mới (không bao giờ trả mã bot)."""
        patch = {}
        tok = str(token or "").strip()
        if tok:
            if not re.match(r"^\d{5,}:[A-Za-z0-9_-]{20,}$", tok):
                return {"ok": False, "error": "Mã bot không đúng dạng — lấy ở @BotFather, dạng 123456789:AA…"}
            patch["telegram_token"] = tok
        if chat is not None:
            ch = str(chat).strip()
            if ch and not re.match(r"^(-?\d{3,}|@[A-Za-z0-9_]{4,})$", ch):
                return {"ok": False, "error": "Chat id phải là số (vd 123456789, nhóm thì -100…) hoặc @tên_kênh"}
            patch["telegram_chat"] = ch
        if events is not None:
            patch["telegram_events"] = [e for e in (events or []) if e in notify.EVENTS]
            patch["telegram_events_known"] = list(notify.EVENTS)     # các loại người dùng ĐÃ THẤY lúc lưu (loại thêm sau này tự bật)
        store.save_settings(patch)
        return dict(self.telegram_get(), ok=True)

    def telegram_chats(self, token=None):
        """Các chat vừa nói chuyện với bot (người nhắn cho bot, nhóm / kênh vừa kéo bot vào) — để chọn chat id. `token` trống = mã đang lưu.
        Không lưu gì, không trả mã bot."""
        tok = str(token or "").strip()
        if tok and not re.match(r"^\d{5,}:[A-Za-z0-9_-]{20,}$", tok):
            return {"ok": False, "error": "Mã bot không đúng dạng — lấy ở @BotFather, dạng 123456789:AA…", "chats": []}
        chats, err = TELEGRAM.chats(tok or None)
        return {"ok": not err, "error": err, "chats": chats}

    def telegram_test(self):
        ok, err = TELEGRAM.send_now("✅ iPhone Farm: thử thông báo — nếu bạn đọc được tin này thì cấu hình Telegram đã đúng.")
        return {"ok": ok, "error": err}

    # ---- cầu nối cho AI (MCP) + dòng lệnh `farm` ----
    def ai_info(self):
        s = store.get_settings()
        info = CONTROL.info() if CONTROL is not None else {"running": False, "error": "chưa khởi tạo"}
        info["enabled"] = s.get("ai_enabled", True) is not False
        info["tools"] = ([{"name": t.name, "cli": t.cli, "help": t.help, "read_only": t.read_only}
                          for t in CONTROL.server.tools.values()] if CONTROL is not None else [])
        return info

    def ai_set_enabled(self, on):
        with _BRIDGE_LOCK:
            store.save_settings({"ai_enabled": bool(on)})
            if CONTROL is not None:
                _BRIDGE_WAIT["on"] = False      # áp ngay theo lời vừa gạt; chưa áp được thì _bridge_start mở lượt thử lại mới
                _bridge_start()
        return self.ai_info()

    def ai_renew_token(self):
        """Đổi khoá. Không ghi được tệp khoá → ném (giao diện báo «Không đổi được khoá»)."""
        if CONTROL is not None:
            with _BRIDGE_LOCK:
                if CONTROL.httpd is not None:
                    if not CONTROL.renew_token():
                        raise store.DataError(CONTROL.error or "không mở lại được cầu nối")
                else:                           # đang tắt: chỉ đổi khoá, không mở cổng
                    CONTROL.token = control.save_endpoint(0, control.token(renew=True), enabled=False, app_open=CONTROL.app_open)["token"]
        return self.ai_info()

    def gateway_pool(self, code):
        """Cấu hình 1 pool cho trình sửa kịch bản nhận đơn: luật, gói, trường đăng nhập (bước thì soạn trong kịch bản, không lấy ở đây)."""
        try:
            pool = _gateway().pool(code)
            return {"ok": True, "code": pool.get("code"), "name": pool.get("name"), "active": pool.get("active"),
                    "rules": pool.get("rules") or [], "packages": pool.get("packages") or [],
                    "login_fields": pool.get("login_fields") or [], "otp": pool.get("otp") or {},
                    # thiếu các thứ này thì máy KHÔNG nhận đơn — giao diện phải nói rõ cho người vận hành
                    "missing_rules": jobflow.missing_rules(pool)}
        except GatewayError as e:
            return {"ok": False, "error": e.vi()}


def _boot_settings():
    """(cài đặt dùng lúc mở app, lời cảnh báo hoặc ""). settings.json bị giữ / hỏng KHÔNG làm app không mở được — nhưng cũng không coi là «chưa cài đặt
    gì»: người dùng có thể đã TẮT cầu nối AI, nên không tự bật. Không ghi gì."""
    try:
        return store.get_settings(), ""
    except store.DataError as e:
        return {"ai_enabled": False}, "%s Cầu nối AI / dòng lệnh chưa bật — app tự thử đọc lại, đọc được là áp đúng cài đặt đã lưu." % e


# ---- cầu nối AI / lệnh `farm`: bật / tắt ĐÚNG theo cài đặt đã lưu, kể cả khi lúc mở app chưa đọc được tệp ----
BRIDGE_RETRY = 3.0                  # giây giữa hai lần thử lại
_BRIDGE_LOCK = threading.RLock()    # «đọc cài đặt → bật / tắt» là MỘT việc: người dùng gạt công tắc giữa lúc luồng nền đang thử lại thì không bên nào đè bên nào
_BRIDGE_WAIT = {"on": False}        # còn luồng nền đang thử lại


def _bridge_mark():
    """Cầu nối chưa bật mà app đang mở → để dấu cho lệnh `farm` (control.AppServer.mark); cầu nối đang bật thì không làm gì."""
    fn = getattr(CONTROL, "mark", None)
    if fn is not None:
        fn()


def _bridge_apply():
    """Bật / tắt cầu nối theo `ai_enabled` đã lưu. None = đã áp xong; hoặc lời vì sao chưa (không đọc được settings.json / control.json) — KHÔNG đoán, không
    tự bật. (Không mở được cổng mạng thì coi là đã áp: lý do hiện ở trang AI, thử lại cũng vậy.)"""
    with _BRIDGE_LOCK:
        settings, warn = _boot_settings()
        if warn:
            _bridge_mark()
            return warn
        if settings.get("ai_enabled", True) is not False:
            CONTROL.start(int(settings.get("ai_port") or control.DEFAULT_PORT))
            _bridge_mark()                      # (không mở được cổng mạng…)
            unread = getattr(CONTROL, "unread", None)
            return "%s Cầu nối AI / dòng lệnh chưa bật — app tự thử lại." % unread if unread else None
        if getattr(CONTROL, "httpd", None) is not None:
            CONTROL.stop()
        _bridge_mark()
        try:
            CONTROL.token, CONTROL.error = control.token(), None      # (chỉ để trang AI hiện khoá)
        except store.DataError as e:
            CONTROL.error = str(e)
        return None


def _bridge_start():
    """Áp cài đặt cầu nối; chưa đọc được tệp thì một luồng nền thử lại mỗi BRIDGE_RETRY giây tới khi áp được (tệp hỏng cũng vậy: sửa xong là tự áp). Nhật
    ký: một dòng khi chưa áp được, một dòng khi áp xong."""
    why = _bridge_apply()
    if not why:
        return
    with _BRIDGE_LOCK:
        if _BRIDGE_WAIT["on"]:
            return
        _BRIDGE_WAIT["on"] = True
    _ui_log(why, "bad", APP_NAME)
    print(why, file=sys.stderr, flush=True)
    threading.Thread(target=_bridge_wait, daemon=True, name="bridge-retry").start()


def _bridge_wait():
    tick = threading.Event()
    while True:
        tick.wait(BRIDGE_RETRY)
        with _BRIDGE_LOCK:                          # áp xong và «thôi thử lại» trong cùng khoá: lần bật hỏng ngay sau đó mở được luồng mới
            try:
                if not _BRIDGE_WAIT["on"]:          # người dùng vừa gạt công tắc và đã áp được
                    return
                if _bridge_apply():
                    continue
            except Exception as e:                  # luồng này chết là cầu nối tắt cả phiên
                CONTROL.error = store.err_text(e)
                continue
            _BRIDGE_WAIT["on"] = False
        _ui_log("Đọc lại được tệp — cầu nối AI / dòng lệnh %s theo cài đặt đã lưu" % (
            "đã bật" if CONTROL.httpd is not None else "không bật được (%s)" % CONTROL.error if CONTROL.error else "đang tắt"), "ok", APP_NAME)
        return


UI_QUEUE = 128                      # số kết nối được xếp hàng chờ máy chủ tệp của cửa sổ (Windows cho tới 200)


def _ui_queue_failed(why):
    try:
        _ui_log("không nới được hàng chờ của máy chủ giao diện (%s) — app vẫn chạy; mở app mà trang thiếu tệp thì trang tự nạp lại, không được thì bấm «Tải lại GD»" % why, "bad")
    except Exception:
        pass


def _deepen_ui_queue():
    """Nới hàng chờ kết nối của máy chủ HTTP nội bộ mà pywebview dựng để phát app/web cho cửa sổ. Gọi TRƯỚC webview.start().
    Mặc định của Python là 5 (socketserver.TCPServer.request_queue_size), mà trình duyệt mở 6 kết nối cùng lúc — trang này có đúng 6 tệp CSS ở đầu,
    style.css là tệp thứ sáu. Luồng nhận đứng ~0,1 giây là hàng đầy, Windows TỪ CHỐI kết nối thứ sáu,
    trình duyệt không thử lại: cửa sổ mở ra thiếu style.css, có khi thiếu cả tệp JS (dựng lại được: tests/test_ui_assets.py; khớp với ba lần trang vỡ
    trên máy thật 28-12, 31-12-2026 và 02-01-2027 — vì sao luồng nhận đứng ở đó thì chưa đo được, có thể do các luồng khác tranh GIL lúc app khởi động). Chỉ đổi máy chủ của pywebview, không đổi máy chủ nào khác trong tiến trình. Hỏng thì app vẫn mở (trang tự kiểm tệp thiếu)."""
    try:
        from webview import http as web_http
        make = web_http.make_server
        if getattr(make, "ui_queue", 0):
            return

        def make_server(*a, **k):                   # (chạy trong luồng máy chủ của pywebview: ném lỗi ở đây là cửa sổ trắng)
            cls = k.get("server_class")
            if isinstance(cls, type):
                k["server_class"] = type(cls.__name__, (cls,), {"request_queue_size": UI_QUEUE})
            else:
                _ui_queue_failed("pywebview gọi make_server kiểu khác")
            return make(*a, **k)
        make_server.ui_queue = UI_QUEUE
        web_http.make_server = make_server
    except Exception as e:                          # pywebview đổi cấu trúc: không được làm app không mở được
        _ui_queue_failed(store.err_text(e))


def main(argv=None):
    """`python app/gui.py` mở cửa sổ app. `--web [--web-port N]` chạy giao diện như một trang WEB trên máy này (dev; xem webdev.py)."""
    global WINDOW, CONTROL, WEBDEV
    argv = sys.argv[1:] if argv is None else argv
    web_port = 47822
    if "--web" in argv and "--web-port" in argv:      # kiểm tham số TRƯỚC khi mở bất cứ cổng nào
        i = argv.index("--web-port")
        raw = argv[i + 1] if i + 1 < len(argv) else ""
        if not (raw.isascii() and raw.isdigit()) or not (1024 <= int(raw) <= 65515):          # start() có thể dời tối đa 20 cổng
            print("--web-port cần một số cổng từ 1024 tới 65515 (vd: --web-port 47822).", file=sys.stderr, flush=True)
            return 2
        web_port = int(raw)
    if "--web" in argv:
        # Chế độ web KHÔNG chạy đơn của khách → trong tiến trình này không bao giờ có «máy của khách». Đặt TRƯỚC khi mở bất cứ cổng nào
        # (cầu nối AI mở ngay dưới đây cũng gọi được «chạy nhóm»).
        RUNNER.allow_api = False
    api = Api()
    # Xem board / Bluetooth của các máy ĐANG MỞ trong tiến trình này (cổng serial mở độc quyền: mỗi board chỉ một tiến trình hỏi được → không báo trùng)
    _start_link_watch()
    # Máy chủ điều khiển cho AI (MCP) + lệnh `farm`: chỉ nghe trên máy này (127.0.0.1), cần khoá.
    host = control.AppHost(MGR, RUNNER, api, CLAIMS)
    host.ui_note = _ui_note
    host.rename_gate = _rename_gate
    _rename_boot()                              # trước khi mở cầu nối AI / giao diện: đổi tên máy còn dở thì làm nốt
    CONTROL = control.AppServer(host)
    CONTROL.app_open = True                     # từ đây tệp cổng + khoá nói «app đang mở», kể cả lúc cầu nối chưa bật được
    _bridge_start()
    import atexit
    atexit.register(getattr(CONTROL, "quit", CONTROL.stop))      # tắt app → CLI / `farm mcp` biết app không còn nghe, không còn mở
    if "--web" in argv:
        import webdev
        port = web_port
        token = webdev.load_or_create_token(os.path.join(store.DATA_DIR, "webdev.json"))
        WEBDEV = webdev.WebDev(api, WEB_DIR, token, port, gate=_web_gate)
        WEBDEV.start()
        atexit.register(WEBDEV.stop)
        _start_presence()                       # bản web vẫn báo máy + kịch bản, kèm «không nhận đơn»
        print("Giao diện WEB (dev, chỉ máy này): %s" % WEBDEV.url(), file=sys.stderr, flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            return
    _start_presence()
    RUNNER.start_watch()                        # máy đã dừng mà còn giữ đơn khách (kể cả từ lần mở app trước): hỏi web, chốt xong thì tự gỡ
    WINDOW = webview.create_window(
        "iPhone Farm Manager",
        os.path.join(WEB_DIR, "index.html"),
        js_api=api, width=1280, height=840, min_size=(1024, 640),
    )
    menuguard.install(WINDOW, _menu_guard_failed)
    _deepen_ui_queue()
    try:
        webview.start()
    finally:
        UI.close(WINDOW)


if __name__ == "__main__":
    from install_defaults import exclusive
    root = pathlib.Path(__file__).resolve().parent
    if not (root.parent / "VERSION").is_file():
        sys.exit(main())
    with exclusive(root):
        sys.exit(main())
