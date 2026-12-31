#!/usr/bin/env python3
"""
runner.py — chạy kịch bản của NHÓM trên từng máy bằng worker riêng.

Mỗi máy = 1 thread + cờ dừng riêng → dừng 1 máy không ảnh hưởng máy khác.

Cách chạy nằm trong từng KỊCH BẢN của nhóm (nhóm không tự chạy):
  "loop"    lặp kịch bản N vòng (0 = vô hạn)       ─┐ dùng `script.steps`
  "once"    chạy kịch bản 1 lần                     ─┘
  "orders"  NHẬN ĐƠN TỪ GATEWAY (trong worker gọi là chế độ «api»): máy trống tự xin việc → đăng nhập → OTP → mua gói → chụp bill
            → báo kết quả → đăng xuất → xin việc tiếp. Bước của từng giai đoạn soạn trong kịch bản (`script.orders.steps`) — tool là nơi
            DUY NHẤT soạn bước; pool trên web nạp cho luật nhận diện màn hình, gói và giá.

Dừng khi đang nhận đơn:
  * Dừng thường  = KHÔNG nhận đơn mới; đơn đang làm vẫn làm cho xong (an toàn tiền).
  * Dừng ngay    = bỏ dở: chưa chạm luồng mua → báo `failed`; đã chạm → báo `review`.
Máy tự dừng khi: có đơn cần đối soát, bước đăng xuất lỗi, hoặc lỗi do máy/tool liên tiếp.

Trước MỖI lần xin đơn, máy phải ở trạng thái «game chưa đăng nhập» đã được KIỂM (mở game, đọc màn hình):
đơn vừa xong, máy vừa bấm Chạy lại sau khi đối soát, tool vừa khởi động lại… đều đi qua bước này, nên
không đơn nào của khách bị tiêu tốn chỉ để phát hiện ra máy còn đăng nhập tài khoản của người trước.
"""
from __future__ import annotations
import json, os
import threading, time
from collections import deque

import engine
import store
import jobflow, stepexec
from jobflow import Outcome
from gateway import RESULT_SAID, GatewayError, call_retry, features_of, run_of

RESULT_LABEL = {"done": "HOÀN TẤT", "failed": "THẤT BẠI (chưa nạp)", "review": "CHỜ ĐỐI SOÁT"}
PAUSED_LABEL = "TẠM DỪNG CHỜ KHÁCH"         # web nạp đã nhận tạm dừng (FARM-TOOL.md §4.1) — không phải kết quả cuối, máy nhả đơn
STALE_LABEL = "BỎ — đơn đã sang lần chạy khác"           # web nạp trả «stale_run»: lần chạy của máy này không còn giá trị
UNSURE_LABEL = "KHÔNG CHẮC web đã nhận tạm dừng chờ khách"   # gửi tạm dừng mãi không có trả lời rõ — không báo gì thêm, máy giữ
# sổ đơn không ghi được kết quả → kết quả CHƯA gửi web nạp (Outcome.unlogged) — không phải «web đã đóng đơn»; máy giữ, cần đối soát
UNLOGGED_LABEL = "KHÔNG GHI ĐƯỢC SỔ ĐƠN — chưa gửi kết quả, cần đối soát"
# «kẹt sau đăng nhập» (FARM-TOOL.md §4.3): job TREO trên web mà máy dừng (giữ tài khoản khách) / quản trị đã xử lý đơn treo trên web
HELD_LABEL = "TREO — kẹt sau đăng nhập, chờ quản trị"
HOLD_ENDED_LABEL = "đơn treo đã được quản trị xử lý trên web"


class HoldRequests:
    """Lời «Tiếp tục từ bước…» người vận hành bấm trên app cho máy đang treo (một lời mỗi lần — JobFlow lấy ra ở vòng chờ).
    Kèm CỬA THAO TÁC TAY: chỉ mở trong lúc JobFlow đứng ở vòng chờ (open / close). close() chờ thao tác đang dở làm xong rồi mới trả → đơn không
    bao giờ chạy tiếp (hay đăng xuất) trong lúc người vận hành còn đang bấm trên cùng máy.

    THỨ TỰ KHOÁ của cả app (chỉ được xin khoá ở BÊN PHẢI khi đang giữ khoá bên trái — lấy ngược là hai luồng chờ nhau mãi):
        gui.MGR.lock → control.Claims.lock → Runner.lock → khoá lá
        HoldRequests.book → khoá lá
    «Khoá lá» = Journal.lock, store, history, wallets, notify, `_lock`, `_door`: đang giữ thì KHÔNG xin khoá nào khác. `book` và Runner.lock không bao
    giờ giữ cùng lúc. Đang giữ Runner.lock / Claims.lock / `book`: không gọi web, không ghi nhật ký (`_log` đẩy sang cửa sổ app — chờ giao diện), không
    gọi `usb_busy` (xin Claims.lock). Test: test_api_mode «thứ tự khoá»."""

    def __init__(self):
        self._lock = threading.Lock()
        self._label = None
        self._door = threading.Condition()
        self._open = self._using = False
        self.confirmed = False                       # lời «tiếp tục» vừa lấy ra có kèm xác nhận «chưa tự mua gói bằng tay» không
        # đã có thao tác tay / Tạm dừng kể từ lần tiếp tục gần nhất của ĐƠN `job` (JobFlow._hands). Đối tượng này sống theo lần chạy của MÁY nên cờ gắn
        # với đơn: đơn khác bắt đầu / đơn này kết thúc là về không (start_job)
        self.hands = False
        self.touches = 0                             # số lần đánh dấu (chỉ tăng): biết có thao tác tay MỚI kể từ một thời điểm (snap / touched_since)
        self.job = None
        self.is_paused = lambda: False               # máy đang «Tạm dừng» (Runner gắn vào)
        # MỘT khoá cho: đánh dấu thao tác tay / Tạm dừng, ghi bản ghi treo, và lúc JobFlow quyết định chạy tiếp (_hold_go / _start_gate)
        self.book = threading.RLock()

    def start_job(self, key):
        """Bắt đầu đơn `key` (None = không đơn nào): bỏ cờ thao tác tay + lời «tiếp tục» còn đọng của đơn trước."""
        with self.book:
            self.job, self.hands = key, False
        with self._lock:                             # (khoá lá: không lồng trong `book`)
            self._label, self.confirmed = None, False

    def snap(self):
        with self.book:
            return self.touches, bool(self.is_paused())

    def touched_since(self, seen) -> bool:
        """Có thao tác tay / lần bấm Tạm dừng nào SAU `seen` (snap) không. (Tạm dừng đặt trạng thái trước rồi mới đánh dấu — xét cả hai.)"""
        with self.book:
            return self.touches != seen[0] or (bool(self.is_paused()) and not seen[1])

    def open(self):
        with self._door:
            self._open = True

    def close(self):
        with self._door:
            self._open = False
            while self._using:
                self._door.wait(0.5)

    def enter(self) -> bool:
        """Bắt đầu MỘT thao tác tay; False = máy không đang đứng chờ lệnh (hoặc thao tác khác chưa xong)."""
        with self._door:
            if not self._open or self._using or self.pending():
                return False
            self._using = True
            return True

    def leave(self):
        with self._door:
            self._using = False
            self._door.notify_all()

    def put(self, label, confirmed=False):
        # lời xác nhận chỉ có giá trị cho các thao tác tay TỚI LÚC NÀY. Lấy TRƯỚC khi giữ `_lock` (snap xin `book`); thao tác tay lọt vào giữa hai dòng
        # này thì mốc cũ hơn nó → vẫn bị coi là «sau lời xác nhận» → không chạy (an toàn)
        seen = self.snap()
        with self._lock:
            self._label, self._sure, self._seen = str(label), bool(confirmed), seen

    def pending(self) -> bool:
        return self._label is not None

    def __call__(self):
        with self._lock:
            label, self._label = self._label, None
            self.confirmed = bool(label) and getattr(self, "_sure", False)
            self.confirmed_at = getattr(self, "_seen", (0, False))
            return label



def steps_sig(steps):
    """«Dấu» của danh sách bước (loại + chữ / phím / app của từng bước, băm FNV-1a 32 bit trên các đơn vị UTF-16) — giao diện tính
    đúng như vậy (stepsSig trong web/groups.js) để biết kịch bản có bị sửa khác đi kể từ lượt chạy không. Băm để chữ của bước không đi
    ra ngoài qua trạng thái chạy."""
    s = "\n".join("%s\x1f%s" % (st.get("type"), st.get("text") or st.get("name") or st.get("app") or st.get("keys") or "")
                  for st in steps if isinstance(st, dict))
    b, h = s.encode("utf-16-le"), 0x811c9dc5
    for k in range(0, len(b), 2):
        h = ((h ^ (b[k] | (b[k + 1] << 8))) * 0x01000193) & 0xffffffff
    return "%08x" % h

class Runner:
    # nhịp (giây) — test rút ngắn lại
    POLL_IDLE = 4.0           # không có đơn → bao lâu hỏi lại
    NOT_READY_WAIT = 15.0     # máy chưa sẵn sàng / gateway lỗi → bao lâu thử lại
    REREAD_WAIT = 0.5         # sổ đơn vừa hỏng / vừa đọc lại được giữa vòng → nghỉ chừng này rồi về đầu vòng (không bao giờ quay vòng không nghỉ)
    NOT_READY_ALERT = 2      # chưa sẵn sàng liền chừng này lần (~30 giây) thì báo admin (một lần cho tới khi sẵn sàng lại)
    REOPEN_EVERY = 12.0       # lúc RẢNH mà cổng serial của board chết: thử mở lại ngay, rồi không dày hơn chừng này giây một lần (xem _board_reopen)
    # cổng USB CHẬP CHỜN: nối lại được FLAP_MAX lần trong FLAP_WINDOW giây → báo admin một lần, ngừng xin đơn mới tới khi cổng sống liền FLAP_CALM giây
    FLAP_MAX, FLAP_WINDOW, FLAP_CALM = 3, 600.0, 180.0
    BOARD_CHECK_EVERY = 300.0  # lúc RẢNH (chưa nhận đơn) cứ chừng này giây kiểm sức khoẻ board ESP32 một lần (RAM, đơ…)
    POOL_REFRESH = 60.0       # bao lâu tải lại cấu hình pool
    HEARTBEAT_EVERY = 25.0
    RESULT_TRIES = 6          # số lần thử gửi kết quả (1s, 2s, 4s… giữa các lần)
    RESULT_BASE = 1.0
    OTP_WAIT = 20             # giây giữ kết nối mỗi lần hỏi OTP
    MAX_FAULTS = 2            # số đơn liên tiếp lỗi do máy/tool trước khi tự dừng máy
    CLEAR_WAIT = 8.0          # chờ hộp thoại «nạp thành công» của lần mua trước biến mất, quá thì dừng mua
    # máy ĐÃ DỪNG mà còn giữ đơn khách (xem watch_once)
    WATCH_TICK = 3.0          # nhịp soát máy nào cần hỏi web
    WATCH_EVERY = 15.0        # hỏi trạng thái đơn của mỗi máy mỗi chừng này giây…
    WATCH_MAX = 120.0         # …web không trả lời được thì thưa dần tới chừng này
    KEY_REMIND = 1800.0       # web từ chối khoá Tool mà còn kết quả chưa gửi được: nhắc lại trong nhật ký mỗi chừng này giây
    MANUAL_QUIET = 60.0       # vừa có thao tác «Xử lý tay» trong chừng này giây → người còn đang làm: chưa tự bật máy
    OPEN_TRIES = 5            # tự gỡ mà không mở được máy (cổng COM đang bận… — chưa chạm gì iPhone): thử lại tới chừng này lần rồi mới dừng chờ người…
    OPEN_WAIT = 5.0           # …nghỉ 5, 10, 20, 40 giây giữa các lần
    # Sổ của tool ghi Apple ĐÃ báo mua thành công mà web chốt CHƯA nạp: True = máy dừng chờ người kiểm coin / tài khoản; False = tự dọn rồi nhận đơn tiếp như mọi đơn đã chốt
    # (chờ chủ dự án chốt; một chỗ dùng: _paid_conflict)
    STOP_WHEN_PAID_BUT_FAILED = True

    def __init__(self, session_getter, gateway_factory=None, journal=None, on_log=None):
        self._session = session_getter          # name -> Nav
        self._gateway = gateway_factory         # () -> Gateway (ném GatewayError nếu chưa cấu hình)
        self.journal = journal                  # jobflow.Journal
        self.on_log = on_log                    # (entry dict) -> None
        self.lock = threading.Lock()
        self.workers = {}                       # name -> dict
        # name -> (udid iPhone, cổng board) lúc BẮT ĐẦU chạy. Luật «không đụng máy của khách» so theo máy THẬT này chứ không theo tên / bảng gán
        # hiện tại — tên và bảng gán có thể bị đổi (gán lại UDID, xoá máy, nạp lại board) trong lúc máy đang làm đơn.
        self.ident = None
        # False = tiến trình này KHÔNG được chạy đơn của khách (chế độ web dev: trang có thể đang do AI điều khiển). Nhận đơn chỉ chạy ở app cửa sổ.
        self.allow_api = True
        # Máy đang «DỪNG để xử lý tay» (người vận hành bấm Dừng máy / Tạm dừng): không kịch bản / đơn nào được chạy lên máy cho tới khi bấm
        # Tiếp tục. Là trạng thái của MÁY — có cả khi máy đang nghỉ, và vẫn còn sau khi việc đang chạy kết thúc.
        self.parked = set()
        self._held_last = {}                    # các bản ghi «holding» của lần đọc được sổ đơn gần nhất (xem _journal_all)
        self.logs = deque(maxlen=400)
        self.history = None                     # history.History: «máy nào đang chạy bước nào» + lịch sử theo máy / theo đơn (None = không ghi)
        self._watch = {}                        # máy đã dừng mà còn giữ đơn khách → {key, state, text, next, wait}: tình trạng hỏi web (watch_once)
        self._watch_thread, self._watch_stop = None, threading.Event()
        self._owner = None                      # nhịp theo dõi trước: "own" = là chủ sổ đơn · "other" = cửa sổ khác là chủ · "file" = không mở được tệp khoá (None = chưa có nhịp nào — _owner_tick)
        self._freed = {}                        # máy → (job, lần chạy) người đã nhận máy («Đã kiểm tra xong» / Chạy lại): bộ theo dõi không được bật nữa
        self._unsaved = {}                      # máy → ((job, lần chạy), các trường): web ĐÃ nhận kết quả đơn đó mà sổ chưa ghi được dấu «đã gửi» (_save_sent)
        self._lost = {}                         # máy → ((job, lần chạy), Outcome): kết quả đơn đã chạm bước mua mà sổ không ghi được (_cut_out)
        self._owing = {}                        # máy → {key, next, wait}: nhịp gửi lại kết quả còn nợ (_send_owed)
        self._hands_on = {}                     # máy → (số thao tác «Xử lý tay» đang làm, lúc làm xong gần nhất — đồng hồ đơn điệu)
        # (tên máy, nhóm, kịch bản, auto) -> (đã chạy?, lý do | None): bật máy lại sau khi web chốt đơn. gui gắn hàm đi qua cùng cổng với nút bấm (sổ «ai đang
        # dùng máy», board, đang quét / bảo trì). None = gọi thẳng start_machine.
        self.launch = None
        self._hb = None
        self._hb_wake = threading.Event()
        # (loại, tên máy, các dòng nội dung, ảnh JPEG | None) -> None: bắn thông báo cho admin (notify.Telegram.notify). None = không bắn.
        self.alert = None
        # () -> bool: có việc NGOÀI bộ chạy đang dùng iPhone qua USB (điều khiển tay / AI / bảo trì — gui gắn) → không khởi động lại phần nhận
        # iPhone dùng chung của «Apple Devices» (xem _usb_heal). None = không có gì ngoài bộ chạy.
        self.usb_busy = None
        self.usb_healing = False                # đang khởi động lại phần nhận iPhone (usbheal) → không máy nào được xin đơn mới
        # (tên máy, nav, câu lỗi, () -> thôi chưa?) -> bool: cổng serial của board đã chết → đóng, mở lại đúng board đó (gui._board_reopen). Gọi lúc KHÔNG giữ
        # khoá nào (nó xin gui.MGR.lock). None = không có ai mở lại được: máy chờ như cũ.
        self.reopen_board = None
        if journal is not None and hasattr(journal, "on_corrupt"):
            # sổ đơn hỏng (đã cất sang tệp .corrupt-*, bắt đầu sổ mới — xem Journal._load_for_write): báo TO ở nhật ký máy + báo admin đối soát
            journal.on_corrupt = self._journal_corrupt
        if journal is not None and hasattr(journal, "memory"):
            journal.memory = self._machines_now

    def _machines_now(self):
        """(Journal gọi lúc cất sổ hỏng — đang giữ khoá sổ: chỉ đọc bộ nhớ) mọi máy bộ chạy đang nhớ. `live` = đang chạy vòng nhận đơn; `busy` = đang chạy /
        đang giữ → iPhone + cổng ghi ở đây là của lần chạy đó. Tên không `busy` chỉ là vết của lần chạy cũ (máy có thể đã đổi tên / bị xoá / gán lại)."""
        out = {n: {"udid": (v.get("hold") or {}).get("udid"), "port": (v.get("hold") or {}).get("port"), "live": False, "busy": True}
               for n, v in dict(self._held_last).items() if isinstance(v.get("hold") or {}, dict)}
        for n, w in list(self.workers.items()):
            t = w.get("thread")
            alive = t is not None and t.is_alive()
            busy = n in out or alive or self._keeps(w)
            out[n] = {"udid": w.get("udid"), "port": w.get("port"), "live": w.get("mode") == "api" and alive, "busy": busy}
        return out

    @staticmethod
    def _keeps(w) -> bool:
        """Lần chạy này còn để lại trạng thái GIỮ thật (chờ người kiểm tra / đơn treo chỉ có trong bộ nhớ) — không được quên."""
        return bool(w.get("hold") or w.get("hold_mem"))

    def _journal_corrupt(self, name, text):
        self._log(name, text, "bad")
        self._alert(name, "review", text)

    @staticmethod
    def _wallet_why(short, machine=None):
        """Câu báo «ví không đủ» từ `wallet_short` của web nạp (không chứa dữ liệu khách). Tài khoản Apple lấy từ ví của máy ở tool (đã che)."""
        import notify, wallets
        try:
            mine = wallets.get(machine) if machine else None
        except Exception:                                # (chỉ là lời báo: ví đang bị giữ thì hiện «?»)
            mine = None
        acc, cur = (wallets.mask(mine["apple_account"]) if mine else "?"), short.get("currency") or ""
        codes = ", ".join(str(c) for c in (short.get("package_codes") or [])[:5])
        if short.get("reason") == "no_price":
            return "gói %s chưa có giá / chữ giá theo loại tiền %s của ví tài khoản Apple %s (khai giá ở form gói của game trên web nạp)" % (codes or "?", cur or "?", acc)
        return "ví tài khoản Apple %s còn %s, không đủ cho đơn cần %s%s" % (
            acc, notify.money(short.get("available"), cur), notify.money(short.get("need"), cur), (" (gói %s)" % codes) if codes else "")

    SCREEN_ALERT_JPEG = 70

    def _screen_helper(self, name, w):
        """Bộ xử lý MÀN HÌNH LẠ của một lần chạy (stepexec.screen_gate gọi khi màn hình vẫn khác ảnh mẫu của bước sau khi đã chờ):
        TẠM DỪNG MÁY ngay tại bước đó, báo admin (Telegram, kèm ảnh màn hình trừ lúc đang làm đơn của khách), chờ admin xử lý tay rồi bấm
        «Tiếp tục» → làm tiếp bước (admin đã xác nhận). Bấm Dừng → bước không làm; «Dừng ngay» giữa đơn → Aborted như mọi lần dừng ngay."""
        def helper(step, why, img):
            r = self._ai_fix(name, w, step, why, img)
            if r is not None and r[0]:
                return r
            if r is not None:
                if w["stop"].is_set():
                    return False, "đã dừng theo yêu cầu — %s" % why
                # Máy nhận đơn: lời của AI («màn hình có …») có thể nhắc chữ trên màn hình của khách → Telegram chỉ nhận câu cố định; lời đầy
                # đủ của AI đã ở nhật ký trên máy.
                ai = r[1] if w.get("mode") != "api" else "AI không xử lý được (chi tiết trong nhật ký của máy)"
                why, img = "%s — %s" % (why, ai), (r[2] if len(r) > 2 and r[2] is not None else img)
            return self._admin_pause(name, w, step, why, img)
        return helper

    def _ai_fix(self, name, w, step, why, img):
        """Hỏi AI xử lý màn hình lạ (quảng cáo / hộp thông báo → bấm nút đóng / bỏ qua) — xem aiscreen.handle. Trả None khi không dùng AI
        (chưa cấu hình / tắt / đã bấm Dừng), (True, "") khi màn hình đã KHỚP ảnh mẫu sau khi AI xử lý, (False, lý do, ảnh mới nhất) khi không
        xử lý được (bên gọi tạm dừng máy chờ admin, kèm lý do của AI). «Dừng ngay» trong lúc AI xử lý → Aborted như mọi lần dừng ngay."""
        import aiscreen, screencheck
        stop, abort = w["stop"], w.get("abort")
        if stop.is_set() or (abort is not None and abort.is_set()):
            return None
        try:
            cfg = aiscreen.config(store.get_settings())
        except Exception:
            return None
        if not aiscreen.usable(cfg):
            return None
        nav = w.get("nav")
        if nav is None:
            return None
        if getattr(nav, "buying", False):
            # Giai đoạn MUA: AI không được bấm gì — một cú bấm «đóng» nhầm lúc đang mua có thể là bấm mua / xác nhận thanh toán, và đơn phải
            # luôn đối soát được (mọi cú bấm của tool trong lúc mua đều phải được tính là «đã chạm»). Màn hình lạ lúc mua → admin xử lý.
            self._log(name, "Màn hình lạ trong giai đoạn mua — không hỏi AI, tạm dừng chờ admin", "warn")
            return None
        aborted = (lambda: abort.is_set()) if abort is not None else None

        def cancel():
            if abort is not None and abort.is_set():
                return "abort"
            return "stop" if stop.is_set() else None
        latest = {"img": img}

        def matches():
            try:
                shot = nav.e.screenshot()
                latest["img"] = shot
                sc = screencheck.score(step["screen"], shot, nav.e.text_lines(shot))
                return sc["ok"], shot, screencheck.describe(sc)
            except Exception as e:
                return False, None, "không đọc được màn hình (%s)" % e

        def tap(x, y, verify=None):
            ok, twhy, _ = stepexec._tap(nav, x, y, verify=verify)
            return ok, twhy
        w_status = w.get("status")
        w["status"] = "Màn hình lạ ở bước «%s» — đang hỏi AI" % stepexec.observed_what(step, {})
        self._log(name, "Màn hình lạ ở bước «%s»: %s — hỏi AI (%s)" % (stepexec.observed_what(step, {}), why, cfg["model"]), "warn")
        try:
            ok, ai_why = aiscreen.handle(nav, step, why, img, cfg, matches, tap, say=lambda t, k="": self._log(name, t, k),
                                         sleep=lambda sec: stepexec._sleep(sec, aborted), cancel=cancel)
        finally:
            w["status"] = w_status
        if ok:
            self._log(name, "AI đã xử lý màn hình lạ — làm tiếp bước «%s»" % stepexec.observed_what(step, {}), "ok")
            return True, ""
        return False, ai_why, latest["img"]

    def _step_helper(self, name, w):
        """Bộ CỨU BƯỚC HỎNG bằng AI của một lần chạy (stepexec.ai_rescue gọi khi một bước không thấy chữ / bấm không ăn / hộp thoại không
        đóng mà luật luôn bật không cứu được): helper(bước, lý do, chữ_nút_của_bước) → ("target" | "cleared", lời) hoặc (None, lý do).
        Không hỏi AI khi chưa cấu hình / đã tắt / đã bấm Dừng / đang MUA (như _ai_fix)."""
        def helper(step, why, targets):
            import aiscreen
            stop, abort = w["stop"], w.get("abort")
            if stop.is_set() or (abort is not None and abort.is_set()):
                return None, ""
            try:
                cfg = aiscreen.config(store.get_settings())
            except Exception:
                return None, ""
            nav = w.get("nav")
            if not aiscreen.usable(cfg) or nav is None or getattr(nav, "buying", False):
                return None, ""
            aborted = (lambda: abort.is_set()) if abort is not None else None

            def cancel():
                if abort is not None and abort.is_set():
                    return "abort"
                return "stop" if stop.is_set() else None

            def tap(x, y, verify=None):
                return stepexec._tap(nav, x, y, verify=verify)      # (bấm được?, lý do, có thể đã chạm)
            what = stepexec.observed_what(step, {})
            try:
                stepexec.park(nav)                       # con trỏ đừng che nút cho AI xem
                img = nav.e.screenshot()
            except stepexec.Aborted:
                raise
            except Exception:
                img = None
            if w.get("mode") == "api":
                # Máy NHẬN ĐƠN: chỉ cứu trong đoạn AN TOÀN mà luật luôn bật được bật (stepexec.rules_on — chưa đụng tài khoản của khách) và
                # rào chắn cho phép (màn hình không phải tài khoản đã đăng nhập). OTP / vào gói / sau khi mua / đăng xuất → không hỏi AI.
                if getattr(nav, "rules", None) is None or img is None:
                    return None, ""
                try:
                    lines = nav.e.text_lines(img) or []
                except Exception:
                    return None, ""
                if stepexec._guard_ok(nav, img, stepexec.norm_text(" ".join(str(l.get("text") or "") for l in lines))) is not True:
                    return None, ""
            w_status = w.get("status")
            w["status"] = "Bước «%s» hỏng — đang hỏi AI" % what
            self._log(name, "Bước «%s» hỏng: %s — hỏi AI (%s)" % (what, why, cfg["model"]), "warn")
            try:
                kind, note = aiscreen.rescue(nav, step, why, img, cfg, tap, targets, say=lambda t, k="": self._log(name, t, k),
                                             sleep=lambda sec: stepexec._sleep(sec, aborted), cancel=cancel)
            finally:
                w["status"] = w_status
            if not kind:
                self._log(name, "AI không cứu được bước «%s»: %s" % (what, note), "warn")
            return kind, note
        return helper

    def _admin_pause(self, name, w, step, why, img=None):
        what = stepexec.observed_what(step, {})
        stop, abort = w["stop"], w.get("abort")
        if abort is not None and abort.is_set():
            raise stepexec.Aborted()
        if stop.is_set():                                # đã bấm Dừng: không tạm dừng / không báo «chờ admin» nữa — bước không làm, dừng
            return False, "đã dừng theo yêu cầu — %s" % why
        # Người vận hành đã bấm «Tạm dừng» TỪ TRƯỚC (máy nhận đơn: làm nốt đơn này, không nhận đơn mới): nhớ lại để «Tiếp tục» của lần
        # tạm dừng vì màn hình lạ này không xoá mất yêu cầu đó.
        asked_before = w["pause"].is_set() and w.get("mode") == "api"
        before = w.get("status")
        with self.lock:
            self.parked.add(name)
            w["pause"].set()
        w["paused"] = True
        w["status"] = "TẠM DỪNG · màn hình lạ ở bước «%s» — xử lý tay rồi bấm Tiếp tục" % what
        self._log(name, "Màn hình lạ ở bước «%s»: %s — tạm dừng, chờ admin xử lý rồi bấm Tiếp tục" % (what, why), "warn")
        photo = None
        # Máy NHẬN ĐƠN: không bao giờ gửi ảnh — ngoài lúc đang làm đơn, game có thể còn đăng nhập tài khoản của khách (bước đăng xuất sau
        # đơn, «Chạy lại» máy đang giữ…). Bộ chạy cũng coi cả lần chạy nhận đơn là «máy của khách» (customers()).
        if img is not None and w.get("mode") != "api" and not w.get("job_id"):
            try:
                import cv2
                good, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, self.SCREEN_ALERT_JPEG])
                photo = buf.tobytes() if good else None
            except Exception:
                photo = None
        self._alert(name, "paused", "%s — máy đang TẠM DỪNG tại bước này; xử lý tay trên máy rồi bấm «Tiếp tục» trong app" % why, w,
                    photo=photo, step=what)
        while w["pause"].is_set() and not stop.is_set() and not (abort is not None and abort.is_set()):
            stop.wait(0.25)
        w["paused"] = False
        if abort is not None and abort.is_set():
            raise stepexec.Aborted()
        if stop.is_set():
            return False, "đã dừng theo yêu cầu (máy đang chờ admin xử lý màn hình lạ)"
        if asked_before:
            with self.lock:                                  # giữ yêu cầu «không nhận đơn mới» người vận hành đã bấm từ trước
                self.parked.add(name)
                w["pause"].set()
        w["status"] = before or "đang chạy"
        self._log(name, "Admin bấm Tiếp tục — làm tiếp bước «%s»" % what)
        return True, ""

    def _alert(self, name, event, text, w=None, photo=None, step=None):
        """Báo cho admin (Telegram) — không bao giờ làm hỏng máy đang chạy. Nội dung là lời tool tự tạo (đã che biến bí mật)."""
        if self.alert is None:
            return
        w = w or self.workers.get(name) or {}
        where = " · ".join(x for x in ("Nhóm: %s" % w["group_name"] if w.get("group_name") else "",
                                       "Kịch bản: %s" % w["script_name"] if w.get("script_name") else "") if x)
        lines = [where, store.no_paths("Bước: %s" % step) if step else "", store.no_paths("Lý do: %s" % text)]
        try:
            self.alert(event, name, [x for x in lines if x], photo)
        except Exception:
            pass

    # ====================== nhật ký ======================
    def _tracker(self, name):
        """Bộ theo dõi của máy `name` (history.Tracker), hoặc None nếu không ghi lịch sử."""
        try:
            return self.history.tracker(name) if self.history is not None else None
        except Exception:
            return None

    def _log(self, name, text, kind=""):
        entry = {"t": time.strftime("%H:%M:%S"), "name": name, "text": str(text), "kind": kind}
        self.logs.append(entry)
        tr = self._tracker(name)
        if tr is not None:
            tr.note(text, kind)
        if self.on_log:
            try:
                self.on_log(entry)
            except Exception:
                pass

    def log_tail(self, limit=200):
        return list(self.logs)[-limit:]

    # ====================== trạng thái ======================
    def is_running(self, name):
        """Máy có worker còn sống không (kể cả đang chờ làm nốt đơn để dừng) → cổng serial đang bận."""
        w = self.workers.get(name)
        return bool(w and w["thread"].is_alive())

    def running_names(self):
        return [n for n, w in list(self.workers.items()) if w["thread"].is_alive()]

    @classmethod
    def _no_paths(cls, v):
        """`v` (chữ, hoặc dict / list có chữ bên trong) với mọi đường dẫn máy tính rút còn tên tệp — cửa ra của trạng thái máy: giao diện, farm status, AI."""
        if isinstance(v, str):
            return store.no_paths(v)
        if isinstance(v, dict):
            return {k: cls._no_paths(x) for k, x in v.items()}
        return [cls._no_paths(x) for x in v] if isinstance(v, list) else v

    def _snap(self, name):
        w = self.workers.get(name)
        if not w:
            return {"name": name, "running": False, "status": "nghỉ"}
        alive = w["thread"].is_alive()
        hold = self._all_holds(name, (w.get("hold") or None) or self._journal_hold(name) or self._review_hold(name)) if not alive else None
        unsure = None if alive or hold else self._unsure_hold(name)          # «chưa rõ» là lý do giữ DUY NHẤT của máy
        note = self.watch_text(name) if hold else ""
        return self._no_paths({
            "name": name, "running": alive, "stopping": alive and w["stop"].is_set(),
            "group_id": w["group_id"], "group_name": w.get("group_name"), "script_id": w.get("script_id"), "script_name": w.get("script_name"),
            "mode": w["mode"],
            "pause_requested": alive and w["pause"].is_set(), "paused": alive and bool(w.get("paused")),     # tạm dừng để người xử lý tay
            "parked": name in self.parked, "shaky": alive and bool(w.get("shaky")),      # cổng USB chập chờn: đang thôi xin đơn mới
            "iter": w["iter"], "status": "DỪNG: " + unsure if unsure else w["status"] + (" · " + note if note else ""),
            "last_ok": w.get("last_ok"), "last_msg": w.get("last_msg"), "hold": hold or unsure, "unsure": bool(unsure),
            # đơn đang TREO «kẹt sau đăng nhập» (FARM-TOOL.md §4.3): {job, ref, step, steps, since, message, state, can_resume} — app hiện ô chọn
            # «Tiếp tục từ bước…» khi máy đang chờ lệnh (can_resume). Không chứa chữ màn hình / dữ liệu khách (nhãn bước của kịch bản).
            "login_hold": w.get("login_hold"),
            "job": w.get("job_ref"), "counts": dict(w["counts"]),
            # tiến độ của lượt chạy kịch bản (1 lần / lặp) gần nhất: máy đang ở bước nào, bước nào xong / lỗi — còn giữ sau khi máy dừng
            # để giao diện tô lên lộ trình và đưa nút «Chạy tiếp từ bước N». Mỗi lần cập nhật là một dict MỚI (không sửa tại chỗ).
            "prog": w.get("prog"),
        })

    def status(self):
        with self.lock:
            names, parked = list(self.workers), set(self.parked)
        # (đọc sổ đơn NGOÀI khoá chung: sổ đang bị ghi chậm thì nút Dừng / Tạm dừng vẫn ăn)
        out = {n: self._snap(n) for n in names}
        for n in self._journal_held_names():
            # máy có đơn TREO «kẹt sau đăng nhập» trong sổ đơn mà chưa có lần chạy nào (app vừa mở lại): hiện «dừng chờ kiểm tra» + đơn treo,
            # kèm nhóm / kịch bản nhận đơn đã giữ nó — app cho «Chạy lại» ĐÚNG kịch bản đó (nhận lại job treo); kịch bản khác không chạy đè
            if n in out:
                continue
            h = self._held_known(n) or {}
            out[n] = self._held_view(n, parked, self._all_holds(n, self._journal_hold(n)), h, self._hold_view(h, running=False))
        for n in self._review_names():                 # …hoặc đơn chờ ĐỐI SOÁT (app vừa mở lại): như trên
            if n not in out:
                out[n] = self._held_view(n, parked, self._all_holds(n, self._review_hold(n)), self._review_record(n, quiet=True) or {}, None)
        for n in self._unsure_names():
            if n not in out:                           # máy chưa rõ mà chưa có lần chạy nào (app vừa mở lại)
                text = self._unsure_hold(n) or ""
                out[n] = self._no_paths({"name": n, "running": False, "parked": n in parked, "status": "DỪNG: " + text, "hold": text or None, "unsure": bool(text)})
        for n in parked:                              # máy đang nghỉ nhưng bị dừng để xử lý tay cũng phải hiện ra
            if n not in out:
                out[n] = {"name": n, "running": False, "parked": True, "status": "ĐANG DỪNG · xử lý tay rồi bấm Tiếp tục"}
        return out

    def _held_view(self, name, parked, text, rec, login_hold):
        """Trạng thái của máy chưa có lần chạy nào mà sổ đơn ghi đang giữ đơn khách (kèm nhóm / kịch bản đã giữ nó: «Chạy lại» đúng kịch bản đó được)."""
        note = self.watch_text(name)
        return self._no_paths({"name": name, "running": False, "parked": name in parked, "status": "DỪNG: " + (text or "") + (" · " + note if note else ""), "hold": text,
                               "group_id": rec.get("group_id"), "script_id": rec.get("script_id"), "group_name": rec.get("group_name"),
                               "script_name": rec.get("script_name"), "mode": "api", "login_hold": login_hold, "counts": {"done": 0, "failed": 0, "review": 0}})

    def is_parked(self, name):
        return name in self.parked

    def forget_parked(self, name):
        """Máy bị xoá khỏi app → bỏ trạng thái «đang dừng» (không phải lời «Tiếp tục») và lần chạy cũ của tên đó: tên không còn máy nào mà còn nằm trong bộ
        nhớ kèm iPhone thì iPhone đó như đang có hai máy. Đang chạy / còn giữ thật thì để nguyên."""
        with self.lock:
            self.parked.discard(name)
            w = self.workers.get(name)
            if w and not w["thread"].is_alive() and not self._keeps(w):
                del self.workers[name]

    def rename_parked(self, old, new):
        """Board đổi tên → trạng thái «đang dừng để xử lý tay» và trạng thái GIỮ thật đi theo máy sang tên mới; lần chạy cũ (đã xong) của tên cũ thì bỏ."""
        with self.lock:
            if old in self.parked:
                self.parked.discard(old)
                self.parked.add(new)
            w = self.workers.get(old)
            if old == new or not w or w["thread"].is_alive():
                return
            del self.workers[old]
            if self._keeps(w):
                there = self.workers.get(new)
                if there and (there["thread"].is_alive() or self._keeps(there)):      # tên mới cũng đang giữ / chạy: gộp lời giữ, không bên nào mất
                    there["hold"] = "; ".join(x for x in (there.get("hold"), w.get("hold")) if x) or None
                    there["human"] = "; ".join(x for x in (there.get("human"), w.get("human")) if x) or None
                    there["hold_mem"] = there.get("hold_mem") or w.get("hold_mem")
                else:
                    w["name"] = new
                    self.workers[new] = w

    def _board_check(self, nav, say):
        """Kiểm sức khoẻ board ESP32 của `nav` LÚC RẢNH và tự phục hồi nếu cần (board im → reset cứng; thiếu RAM / phân mảnh → reset
        mềm sớm). Trả (ok, lý do nếu hỏng). Chỉ làm được với bàn tay thật (có cổng serial); bàn tay giả / lỗi khi kiểm → coi là ổn."""
        h = getattr(nav, "h", None)
        if h is None or not hasattr(h, "ser") or not hasattr(h, "wait_connected"):
            return True, ""
        import boardhealth
        try:
            rec = boardhealth.recover(h, log=lambda m: say("Board ESP32: " + m))
        except Exception as e:
            say("Không kiểm được board ESP32: %s" % e, "warn")
            return True, ""                       # lỗi lúc KIỂM không có nghĩa board hỏng
        health = rec.get("health")
        if rec["actions"]:
            say("Board ESP32: " + "; ".join(rec["actions"]) + ((" → " + health["summary"]) if health else ""), "warn")
        if health and health["level"] in ("warn", "bad") and health.get("findings"):
            say("Board ESP32 %s: %s" % ("NẶNG" if health["level"] == "bad" else "cảnh báo", "; ".join(f["text"] for f in health["findings"])), "warn")
        return (True, "") if rec["ok"] else (False, "board ESP32 không dùng được (%s)" % ((health or {}).get("summary") or "không trả lời"))

    def _idle_for_sure(self, name, w, st) -> bool:
        """Máy trong vòng chờ đơn KHÔNG giữ gì của khách: sổ (`st`: mục của máy đọc ở đầu vòng) không còn đơn dở, không mang lời giữ của lần chạy trước, không có
        đơn chờ đối soát. Không đọc được sổ → không chắc → False. (Đơn treo / máy chưa rõ: vòng chờ đã xét riêng.)"""
        if (st and st.get("job") and not st.get("delivered")) or any(w.get(k) for k in ("job_id", "in_order", "carry_hold", "human", "hold", "hold_mem")):
            return False
        try:
            return self._review_record(name) is None
        except store.DataError:
            return False

    def _board_reopen(self, name, nav, error, say, w) -> bool:
        """Máy RẢNH mà cổng serial của board đã chết (chập nguồn / rút cắm lại: handle cũ không sống lại dù board đã lên) → đóng, mở lại qua `reopen_board`.
        True = đã nối lại đúng board của máy. Chưa được thì không ghi gì: lời trạng thái + báo admin vẫn do vòng chờ lo."""
        if self.reopen_board is None:
            return False
        was = getattr(nav.h, "port", None)
        try:
            if not self.reopen_board(name, nav, error, lambda: w["stop"].is_set() or w["pause"].is_set()):
                return False
        except Exception as e:
            say("Chưa nối lại được board ESP32: %s" % store.err_text(e), "warn")
            return False
        w["port"] = nav.h.port
        say("Board ESP32 mất cổng serial (rớt USB / chập nguồn) rồi lên lại: đã nối lại đúng board ở cổng %s%s"
            % (nav.h.port, "" if nav.h.port == was else " (trước ở %s)" % was), "ok")
        now = time.monotonic()
        w["port_back"] = back = [t for t in w.get("port_back") or [] if now - t < self.FLAP_WINDOW] + [now]
        if len(back) >= self.FLAP_MAX and not w.get("shaky"):
            # nối lại được mãi thì bộ đếm «chưa sẵn sàng» không bao giờ tới lúc báo, mà rớt đúng lúc mua là đơn khách phải đối soát → thôi xin đơn mới (_run_api)
            w["shaky"] = "cổng USB của board ESP32 chập chờn (rớt rồi lên lại %d lần trong %d phút)" % (len(back), self.FLAP_WINDOW // 60)
            why = "%s, lần cuối lúc %s — ngừng nhận đơn mới tới khi cổng ổn định liền %d phút; kiểm tra cáp / nguồn / hub USB" % (
                w["shaky"], time.strftime("%H:%M:%S"), self.FLAP_CALM // 60)            # (có giờ: tin giống hệt trong 10 phút bị notify bỏ)
            say(why[0].upper() + why[1:], "warn")
            self._alert(name, "link", why, w)
        return True

    def _usb_heal(self, name, nav, say, w):
        """Máy RẢNH mà không chụp được màn hình (board + Bluetooth vẫn tốt): iPhone biến khỏi USB → usbheal.heal (Windows; nơi khác không làm gì).
        Phần nhận iPhone của «Apple Devices» DÙNG CHUNG cho mọi iPhone: chỉ khởi động lại khi KHÔNG máy nào khác đang vào đơn / chạy kịch bản và
        không có điều khiển tay (usb_busy); trong lúc gỡ không máy nào xin đơn mới (usb_healing). Vẫn mất → báo người vận hành bước quản trị
        (một lần cho mỗi lần mất)."""
        import usbheal
        udid = getattr(getattr(nav, "e", None), "udid", None)
        if not usbheal.windows() or not udid:
            return
        claimed = [False]

        def busy():
            # máy khác đã DỪNG mà còn giữ (đơn treo, đối soát, đứt giữa lúc mua, chưa rõ): phiên game của khách / người vận hành đang xem màn hình máy đó → không khởi
            # động lại phần dùng chung. Không đọc được sổ → không biết → coi như bận (mục UNREAD)
            if any(c["hold"] and c["name"] != name for c in self.customers()):
                return True
            with self.lock:
                for n, x in self.workers.items():
                    if n == name or not x["thread"].is_alive():
                        continue
                    if x.get("mode") != "api" or x.get("in_order") or x.get("job_id"):
                        return True
                self.usb_healing = claimed[0] = True     # từ đây không máy nào xin đơn; hỏi `usb_busy` SAU khi nhả khoá (nó xin Claims.lock)
            try:
                hit = self.usb_busy is not None and bool(self.usb_busy())
            except Exception:
                hit = True                               # không biết → coi như bận (không dừng dịch vụ dùng chung)
            if hit:
                with self.lock:
                    self.usb_healing = claimed[0] = False
            return hit
        try:
            res, why = usbheal.heal(udid, lambda m: say(m, "warn"), busy=busy)
        except Exception as e:
            res, why = "skipped", "lỗi khi thử gỡ (%s)" % e.__class__.__name__
        finally:
            if claimed[0]:
                with self.lock:
                    self.usb_healing = False
        if res == "healed":
            say(why, "ok")
            w["usb_heal"] = None
        elif res == "failed" or (res == "skipped" and "pnputil" in why):
            if w.get("usb_heal") != why:
                w["usb_heal"] = why
                say(why, "bad")
                self._alert(name, "link", why, w)

    @staticmethod
    def canon_udid(udid):
        """UDID ở dạng chuẩn để SO SÁNH: bỏ dấu gạch, chữ hoa (thư viện chụp màn hình coi «0000-ABC» và «0000abc» là một máy)."""
        return str(udid).replace("-", "").strip().upper() if udid else None

    def _ident(self, name):
        try:
            udid, port = self.ident(name) if self.ident else (None, None)
        except Exception:
            udid, port = None, None
        return self.canon_udid(udid), port or None

    def _ident_quiet(self, name):
        """Như _ident, không bao giờ ném."""
        try:
            return self._ident(name)
        except Exception:
            return None, None

    def _seen_nav(self, w, nav):
        """Ghi lại iPhone + cổng board của PHIÊN ĐANG DÙNG THẬT (không phải theo bảng gán — bảng có thể đã bị đổi sau khi phiên được mở).
        Đồng thời gắn bộ xử lý MÀN HÌNH LẠ của lần chạy này vào máy (xem _screen_helper); _guard gỡ ra khi lần chạy kết thúc."""
        try:
            nav.screen_helper = self._screen_helper(w.get("name") or "", w)
            nav.step_helper = self._step_helper(w.get("name") or "", w)      # bước hỏng → hỏi AI cứu (khi AI đã cấu hình)
            # «luật luôn bật» của kịch bản đang chạy: bước nào không làm được mà màn hình khớp một luật → làm luật rồi làm lại bước
            compiled = stepexec.compile_rules(w.get("rules"))
            nav.rules_used, nav.rules_guard = 0, None
            if w.get("mode") == "api":
                # kịch bản NHẬN ĐƠN: luật KHÔNG bật sẵn — JobFlow chỉ bật trong đoạn chưa đụng tài khoản của khách (kiểm game trước khi nhận
                # đơn, đoạn mở game của «Đăng nhập» — tắt ngay trước khi gõ tài khoản). OTP / vào gói / mua / sau khi mua / đăng xuất: không.
                nav.rules, nav.order_rules = None, compiled
            else:
                nav.rules, nav.order_rules = compiled, None
            nav.rule_log = (lambda m, _n=w.get("name") or "": self._log(_n, "↺ " + m))
            w["nav"] = nav
        except Exception:
            pass
        udid = self.canon_udid(getattr(getattr(nav, "e", None), "udid", None))
        port = getattr(getattr(nav, "h", None), "port", None)
        if udid:
            w["udid"] = udid
        if port:
            w["port"] = port

    def customers(self):
        """Các máy đang làm đơn của KHÁCH (chế độ API còn chạy) hoặc đang DỪNG CHỜ NGƯỜI KIỂM TRA — kèm iPhone + cổng board ghi lúc bắt đầu.
        Kể cả máy có đơn TREO «kẹt sau đăng nhập» trong sổ đơn mà chưa có lần chạy nào (vừa mở lại app): game vẫn ở tài khoản của khách."""
        out = []
        # MỘT lần đọc sổ cho cả lời trả lời: đọc hai lần mà tệp bị giữ xen kẽ thì có lúc vừa mất máy đang giữ vừa không có mục «chưa rõ» (UNREAD)
        book = self._journal_all()
        for n, w in list(self.workers.items()):
            alive = w["thread"].is_alive()
            hold = ((w.get("hold") or None) or self._journal_hold(n, book) or self._review_hold(n, book)) if not alive else None
            if (w.get("mode") == "api" and alive) or hold:
                out.append({"name": n, "udid": w.get("udid"), "port": w.get("port"), "running": alive, "hold": hold, "group_id": w.get("group_id")})
        for n in self._journal_held_names(book):
            # iPhone + cổng board ghi trong bản ghi treo: nhận ra MÁY THẬT dù app vừa mở lại / máy đã đổi tên (cũng xét kèm máy có worker — worker mới
            # có thể chưa mở được phiên nên chưa biết iPhone / cổng). Nhóm cũng lấy từ đó (gui.group_delete); không ghi nhóm → None = chưa rõ.
            h = self._held_known(n, book) or {}
            udid, port = h.get("udid"), h.get("port")
            if not udid and not port and n not in self.workers:
                udid, port = self._ident_quiet(n)            # bản ghi cũ chưa có: theo bảng gán hiện tại
            c = next((x for x in out if x["name"] == n), None)
            if c is None:
                out.append({"name": n, "udid": udid, "port": port, "running": False, "hold": self._journal_hold(n, book), "group_id": h.get("group_id")})
            else:
                c["udid"], c["port"], c["group_id"] = c["udid"] or udid, c["port"] or port, c["group_id"] or h.get("group_id")
        for n in self._review_names(book):                  # đơn chờ ĐỐI SOÁT mà chưa có lần chạy nào (app vừa mở lại)
            if not any(x["name"] == n for x in out):
                h = self._review_record(n, book, quiet=True) or {}
                out.append({"name": n, "udid": h.get("udid"), "port": h.get("port"), "running": self.is_running(n), "hold": self._review_hold(n, book), "group_id": h.get("group_id")})
        # máy «chưa rõ» xếp SAU: máy khác đang làm đơn trên cùng iPhone / board thì conflict() phải thấy máy đó trước. Đang chạy kịch bản thường từ trước lúc
        # sổ bị cất thì vẫn kể (iPhone đó có thể còn ở tài khoản khách)
        for n in self._unsure_names(book):
            if any(x["name"] == n for x in out):
                continue
            udid, port = self._ident_quiet(n)
            out.append({"name": n, "udid": udid, "port": port, "running": self.is_running(n), "hold": self._unsure_text(book[2], n), "group_id": None, "unsure": True,
                        "any": book[2]["all"]})
        # máy đang GIỮ: nhận ra theo MỌI iPhone / cổng từng ghi cho nó (lúc chạy, trong bản ghi treo, trong dấu) LẪN bảng gán hiện tại — chỉ theo một bên thì
        # đổi bảng gán là iPhone còn ở tài khoản khách thành «máy trống» dưới tên khác
        for c in out:
            if c["hold"]:
                n, h, r = c["name"], self._held_known(c["name"], book) or {}, self._review_record(c["name"], book, quiet=True) or {}
                t = (book[2] or {"machines": {}})["machines"].get(n) or {}
                ids = [(c["udid"], c["port"]), (h.get("udid"), h.get("port")), (r.get("udid"), r.get("port")), (t.get("udid"), t.get("port")), self._ident_quiet(n)]
                if not c.get("unsure") and self._unsure_hold(n, book) is not None:      # giữ vì lý do khác MÀ CÒN chưa rõ: cổng xoá nhóm xét cả hai
                    c["lost"], c["any"], c["hold"] = True, book[2]["all"], self._all_holds(n, c["hold"], book)
                c["udids"] = {self.canon_udid(u) for u, _ in ids if u}
                c["ports"] = {p for _, p in ids if p}
                c["udid"], c["port"] = c["udid"] or next((u for u, _ in ids if u), None), c["port"] or next((p for _, p in ids if p), None)
        if book[1] is not None:                            # không biết máy nào khác đang giữ đơn → các cổng chặn phải thấy là CÓ máy đang giữ
            out.append({"name": self.UNREAD, "udid": None, "port": None, "running": False, "hold": self._unread_text(book[1]), "group_id": None})
        return out

    # Sổ đơn không đọc được (tệp bị giữ / hỏng) = KHÔNG BIẾT máy có đang giữ đơn khách không → mọi cổng chặn coi như ĐANG GIỮ, không bao giờ
    # «không đọc được» → «không có gì». UNREAD: tên thay cho «máy nào đó chưa rõ» trong customers().
    UNREAD = "(chưa rõ máy — không đọc được sổ đơn)"

    def _journal_all(self):
        """(cả sổ đơn, None, dấu «chưa rõ» | None) hoặc (None, lỗi, None) — đọc cho giao diện / cổng chặn: không cất tệp hỏng, tệp vừa bị giữ hết lượt chờ thì
        không chờ lại. Sổ và dấu đọc trong CÙNG một lần giữ khoá (cất sổ = ghi dấu + đổi tên sổ, cũng trong khoá đó); dấu đang bị giữ = không đọc được."""
        j = self.journal
        if j is None or not hasattr(j, "_read"):
            return {}, None, None
        try:
            with j.lock:
                d = j._read()
                mark = j.read_unsure() if hasattr(j, "read_unsure") else None
        except Exception as e:
            return None, e, None
        self._held_last = {n: v for n, v in d.items() if isinstance(v, dict) and v.get("phase") == "holding" and v.get("job")}
        return d, None, mark

    # ---------- máy «chưa rõ» (dấu của Journal._mark_unsure) ----------
    def _known_names(self):
        """Tên mọi máy đang có (danh sách máy + máy đang chạy / đang giữ); None = không đọc được danh sách máy."""
        try:
            return {d["name"] for d in store.get_devices()} | {n for n, v in self._machines_now().items() if v["busy"]}
        except store.DataError:
            return None

    def _unsure_names(self, book=None):
        """Các máy chưa rõ. Dấu «mọi máy»: mọi tên đang có (tên khác vẫn bị chặn khi hỏi đích danh — _unsure_hold)."""
        d, _, mark = book or self._journal_all()
        if mark is None:
            return []
        names = list(mark["machines"])
        if mark["all"]:
            names += sorted((self._known_names() or set(self._machines_now())) - set(names))
        return [n for n in names if self.journal.unsure_in(mark, d, n) and not self._live_order(n)]

    def _live_order(self, name) -> bool:
        w = self.workers.get(name)
        return bool(w and w.get("mode") == "api" and w["thread"].is_alive())

    def _unsure_hold(self, name, book=None):
        """Lời giữ khi máy `name` chưa rõ có đang giữ đơn khách không (None = rõ, hoặc không đọc được sổ — đó là lời của _journal_hold)."""
        d, err, mark = book or self._journal_all()
        return self._unsure_text(mark, name) if err is None and mark is not None and self.journal.unsure_in(mark, d, name) else None

    def _aside(self, mark, name) -> str:
        """Tên MỌI tệp sổ hỏng đã cất có thể còn bản ghi của máy `name` (thiếu một tệp là người vận hành không thấy đơn rồi chốt nhầm «chưa nạp»)."""
        files = self.journal.aside_files(mark, name) if mark else []
        return ", ".join(files) + (" (xem cả %d tệp)" % len(files) if len(files) > 1 else "") if files else "tệp sổ hỏng (nay không còn trong app/data)"

    ASK_CURRENCY, ASK_AVAILABLE = "JPY", -10 ** 12

    def _ask_held(self, gw, name, pool_code):
        """HỎI web nạp máy `name` đang được giao job nào, KHÔNG xin đơn mới. Web không có lời gọi riêng cho việc này → lời xin đơn với ví ÂM: web trả lại job đang
        giao TRƯỚC khi xét ví, còn đơn mới thì không đơn nào vừa ví âm. (Không gửi «không có ví»: web sẽ giao đơn mà không kiểm tiền.) Không cần máy sống."""
        import wallets
        try:
            mine = wallets.claim_info(name) or {}
        except Exception:
            mine = {}                                    # (không đọc được ví: loại tiền nào cũng được, số dư gửi đi vẫn âm)
        return gw.claim(name, pool_code, {"currency": mine.get("currency") or self.ASK_CURRENCY, "available": self.ASK_AVAILABLE, "applied": mine.get("applied") or []})

    def _unsure_text(self, mark, name):
        why = "sổ đơn của tool đã hỏng%s (đã cất thành %s)" % (time.strftime(" lúc %H:%M %d-%m", time.localtime(mark["at"])) if isinstance(mark.get("at"), (int, float)) else "",
                                                              self._aside(mark, name))
        if mark.get("bad"):
            why += ", và dấu app/data/%s ghi máy nào chưa rõ cũng hỏng nên máy nào cũng coi là chưa rõ" % self.journal.UNSURE
        how = self._do("kiểm tra máy rồi bấm «Đã kiểm tra xong», hoặc chạy kịch bản nhận đơn để tool hỏi web nạp")
        return "CHƯA RÕ máy có đang giữ đơn của khách không — %s. %s." % (why, how[:1].upper() + how[1:])

    def unsure_only(self, name) -> bool:
        """Máy đang giữ CHỈ vì chưa rõ: kịch bản nhận đơn được chạy trên nó (vòng nhận đơn hỏi web trước khi chạm iPhone — _run_api)."""
        w, book = self.workers.get(name), self._journal_all()
        if w and (w["thread"].is_alive() or w.get("hold")):
            return False
        return not self._journal_hold(name, book) and not self._review_hold(name, book) and self._unsure_hold(name, book) is not None

    def _all_holds(self, name, why, book=None):
        """Lời giữ `why` của máy (đối soát / treo / lỗi máy) kèm lời «chưa rõ» nếu máy mang CẢ HAI — người gỡ phải biết đủ, và biết tệp nào còn bản ghi đơn cũ. Máy tự gặp sổ
        hỏng (sổ mới không có đơn nào của nó, lời giữ đã nêu hết các tệp đó) thì chỉ có MỘT lý do: không nhắc lại."""
        book = book or self._journal_all()
        if not why or self._unsure_hold(name, book) is None:
            return why
        files = self.journal.aside_files(book[2], name)
        if files and all(x in why for x in files) and not self._journal_hold(name, book) and not self._review_hold(name, book):
            return why
        return "%s · Máy còn CHƯA RÕ có đang giữ đơn khác của khách không: sổ đơn từng hỏng, đã cất thành %s — chỉ người gỡ được" % (why, self._aside(book[2], name))

    def _clear_unsure(self, name):
        """Máy đã rõ → gỡ dấu, bền trên đĩa. Không ghi được → ném store.DataError (vẫn chưa rõ)."""
        self.journal.clear_unsure(name, self._known_names() or ())

    def _journal_unread(self):
        """Lời «không đọc được sổ đơn» (None = đọc được)."""
        e = self._journal_all()[1]
        return self._unread_text(e) if e is not None else None

    def _book(self) -> str:
        """Tên tệp sổ đơn để nêu trong lời báo (không đường dẫn đầy đủ — xem store.shown)."""
        return store.shown(getattr(self.journal, "state_file", None) or "api_state.json")

    def _unread_text(self, e):
        return ("không đọc được sổ đơn của tool «%s» nên không biết máy có đang giữ đơn của khách không (%s) — coi như ĐANG GIỮ%s"
                % (self._book(), store.err_text(e)[:160],
                   "; " + self._do("chạy kịch bản nhận đơn thì máy đó cất tệp hỏng rồi dừng chờ đối soát") if isinstance(e, store.DataCorrupt) else ""))

    def journal_corrupt(self) -> bool:
        """Sổ đơn đang HỎNG (không phải chỉ bị giữ): kịch bản nhận đơn vẫn được chạy để máy đó cất tệp hỏng rồi dừng giữ (xem start_machine) — không
        thì không ai cất nó đi và mọi máy bị chặn mãi."""
        return isinstance(self._journal_all()[1], store.DataCorrupt)

    OWED = {"claimed": "đã nhận đơn, chưa xong; web đã đóng đơn đó thì mục này hết khi máy nhận xong đơn kế tiếp", "purchasing": "đơn đang mua dở", "holding": "đơn đang TREO chờ quản trị", "finished": "kết quả đơn chưa gửi được cho web nạp"}

    def owes(self, name):
        """Câu nói máy `name` còn ĐƠN DỞ trong sổ đơn (đã nhận / đang mua / đang treo / kết quả chưa gửi); None = chắc chắn không. Không đọc được sổ → cũng
        là một câu. Hỏi trước khi bỏ / đổi TÊN máy: sổ khoá theo tên, tên mất là không ai gửi nốt / đối soát đơn đó."""
        mem = (self.workers.get(name) or {}).get("hold_mem")
        if self.journal is None or hasattr(self.journal, "_read"):
            d, err, _ = self._journal_all()
            e = d.get(name) if d is not None else None
        else:
            e, err = self.journal.get(name), None
        if err is not None:
            return self._unread_text(err)
        if jobflow.Journal.nameless(e) and not mem:
            return "máy «%s»: %s" % (name, self._review_hold(name) or "sổ đơn có mục thiếu mã đơn của máy này")
        if isinstance(e, dict) and not e.get("delivered") and (e.get("job") or e.get("phase") in ("purchasing", "holding")):
            what, ref = self.OWED.get(e.get("phase"), "đơn dở"), e.get("ref") or e.get("job") or "?"
        elif mem:
            what, ref = self.OWED["holding"], mem.get("ref") or mem.get("job") or "?"
        else:
            return None
        return "máy «%s» còn đơn %s trong sổ đơn (%s) — %s" % (name, ref, what, self._do("Chạy lại kịch bản nhận đơn trên máy đó để xử lý / gửi nốt"))

    def data_trouble(self, name, orders=True):
        """Vì sao máy `name` không chạy được lúc này do tệp dữ liệu (đang đổi tên dở, bảng gán iPhone / sổ đơn không đọc được, không có khoá chủ sổ); None = không phải vì
        tệp. `orders`: hỏi cho kịch bản nhận đơn (kịch bản thường không cần tệp khoá)."""
        why = store.rename_block(name)
        if why:
            return why
        try:
            if self.ident:
                self.ident(name)
        except store.DataError as e:
            return str(e)
        except Exception:
            pass
        return self._journal_unread() or self.viewing() or (orders and self.lock_trouble()) or None

    # (`book` ở các hàm dưới: kết quả _journal_all() bên gọi đã đọc — nhiều câu hỏi cùng dựa trên MỘT lần đọc; không nêu = đọc ngay)
    def _journal_held_names(self, book=None):
        """Tên các máy có đơn TREO «kẹt sau đăng nhập» trong sổ đơn (bền qua lần khởi động lại) hoặc còn trong bộ nhớ (sổ không ghi được). Sổ không
        đọc được → theo lần đọc được gần nhất."""
        mem = [n for n, w in list(self.workers.items()) if w.get("hold_mem")]
        d, e, _ = book or self._journal_all()
        if e is not None:
            d = self._held_last
        book = [n for n, v in d.items() if isinstance(v, dict) and v.get("phase") == "holding" and v.get("job")]      # (thiếu mã đơn: _review_of)
        return book + [n for n in mem if n not in book]

    def _held_known(self, name, book=None):
        """Như _held_record nhưng để HIỆN / nhận ra máy: sổ không đọc được thì lấy bản ghi của lần đọc được gần nhất (hoặc None)."""
        try:
            return self._held_record(name, book)
        except store.DataError:
            return self._held_of(self._held_last.get(name))

    def _journal_hold(self, name, book=None):
        """Lời «đang giữ» khi sổ đơn ghi máy `name` đang có đơn TREO «kẹt sau đăng nhập» (None = không). KHÔNG đọc được sổ → cũng là một lời «đang
        giữ» (không biết = coi như có)."""
        try:
            h = self._held_record(name, book)
        except store.DataError as e:
            return self._unread_text(e)
        if h is None:
            return None
        return "đơn %s đang TREO «kẹt sau đăng nhập» (bước «%s») chờ quản trị — game vẫn ở tài khoản của khách; %s" % (
            h.get("ref") or h.get("job") or "?", h.get("step") or "?", self._do("Chạy lại kịch bản nhận đơn để máy tiếp tục chờ lệnh"))

    ELSEWHERE = "cửa sổ này chỉ xem — mở cửa sổ đang làm chủ sổ đơn để xử lý"

    def _do(self, what) -> str:
        """Việc người vận hành phải làm, trong lời giữ của máy. App chỉ xem: mọi nút ở đây đều bị từ chối → chỉ tới cửa sổ làm được. Không mở được tệp khoá: nút cũng bị từ
        chối cho tới khi gỡ được tệp đó → nói việc ấy trước."""
        if self.viewing():
            return self.ELSEWHERE
        first = self._lock_first()
        return "%s; app mở lại được tệp đó rồi thì %s" % (first, what[:1].lower() + what[1:]) if first else what

    LOCK_FIX = "đóng chương trình đang giữ tệp đó, bỏ dấu «chỉ đọc» của tệp / thư mục app/data, hoặc chuyển nó đi chỗ khác nếu nó là một thư mục"

    def _lock_first(self) -> str:
        """Việc phải làm trước mọi nút khi app không mở được tệp khoá chủ sổ ("" = mở được). Hỏi viewing() trước: lần hỏi đó cập nhật lý do."""
        why = getattr(self.journal, "own_error", "")
        return "trước hết gỡ lỗi tệp khoá «app/data/%s» (%s): %s" % (jobflow.OWNER, why, self.LOCK_FIX) if why else ""

    # ---------- đơn chờ ĐỐI SOÁT: máy giữ tới khi web chốt / người xác nhận ----------
    # Mục của máy trong sổ đơn có thêm `web_wait` = {job, ref, run, group_id, script_id, group_name, script_name, udid, port, since, halt}, ghi từ lúc nhận đơn và ghi lại CÙNG lần
    # ghi với kết quả «đối soát» → bền qua đóng / mở app. Chỉ có giá trị khi mục vẫn là đúng đơn đó (đơn khác ghi đè là hết) VÀ một trong ba: đơn chờ đối soát; sổ còn «purchasing»
    # mà máy không chạy (app tắt / chết giữa lúc MUA — có thể đã trừ tiền); `settled` = web đã chốt đơn, còn lại là lỗi của máy (chỉ người gỡ, không hỏi web nữa).
    # `human` = vì sao CHỈ NGƯỜI gỡ được máy (dọn hỏng, còn hộp Apple, lỗi máy, sổ hỏng, người bấm Dừng lúc đang tự gỡ) — cho cả đơn treo. Bản tool cũ không biết hai trường
    # này: bỏ qua, chạy như trước.
    CLEANING = "app tắt giữa lúc máy đang tự dọn"          # `human` trong lúc đang dọn: nằm trên đĩa TRƯỚC lệnh đầu tiên, dọn xong mới bỏ
    BUY_CUT = "Tool bị tắt giữa lúc mua — cần đối soát"
    BUY_LOST = "Đơn dừng giữa lúc mua, tool chưa ghi được kết quả vào sổ — cần đối soát"
    BY_ACK = "kiểm tra máy, bấm «Đã kiểm tra xong», rồi chạy kịch bản nhận đơn"

    def _review_wait(self, w, jid, ref, run, halt="", **more) -> dict:
        return dict({"job": str(jid), "ref": str(ref or jid), "run": run, "group_id": w.get("group_id"), "script_id": w.get("script_id"), "group_name": w.get("group_name"),
                     "script_name": w.get("script_name"), "udid": w.get("udid"), "port": w.get("port"), "since": time.time(), "halt": halt or ""}, **more)

    def _claimed(self, w, jid, ref, run) -> dict:
        """Ghi CÙNG lần ghi «đã nhận đơn»: máy / nhóm / kịch bản nào đang làm đơn → app tắt giữa lúc MUA thì vẫn biết đúng kịch bản để chờ web chốt (_review_of `cut`). Lần ghi lúc
        bắt đầu mua (Journal.mark_purchasing) giữ nguyên hai trường này."""
        return {"web_wait": self._review_wait(w, jid, ref, run), "human": None, "proof": None}

    @staticmethod
    def _key(rec) -> tuple:
        return str(rec.get("job")), run_of(rec.get("run")) or 1

    def _review_of(self, name, e):
        """Bản ghi chờ đối soát trong mục `e` của máy (None = không có / không còn giá trị / người đã nhận máy). Kèm `cut` = sổ còn «purchasing»; sổ do bản tool cũ ghi thì
        bản ghi đó chỉ có mã đơn (không nhóm / kịch bản / iPhone)."""
        if jobflow.Journal.nameless(e):                  # mục thiếu mã đơn: giữ, không rõ đơn nào — không gửi, không hỏi web được; chỉ người gỡ (_end_review)
            was = next((x for x in (e.get("web_wait"), e.get("hold")) if isinstance(x, dict)), {})
            return dict({k: was[k] for k in ("group_id", "script_id", "group_name", "script_name", "udid", "port") if k in was},
                        job=None, ref=e.get("ref") or was.get("ref"), run=e.get("run"), nameless=True)
        if not isinstance(e, dict) or not e.get("job"):
            return None
        r, cut = e.get("web_wait"), e.get("phase") == "purchasing"
        r = r if isinstance(r, dict) and self._key(r) == self._key(e) else None
        if cut:
            r = dict(r or {"job": str(e["job"]), "ref": str(e.get("ref") or e["job"]), "run": e.get("run")}, cut=True)
        elif r is None or e.get("phase") != "finished" or not (r.get("settled") or (e.get("outcome") or {}).get("result") == "review"):
            return None
        return None if self._freed.get(name) == self._key(r) else r

    def _review_record(self, name, book=None, quiet=False):
        """Bản ghi chờ đối soát của máy, None = không có. Sổ không đọc được → ném store.DataError (`quiet`: None — lời giữ khi đó là của _journal_hold)."""
        d, err, _ = book or self._journal_all()
        if err is not None:
            if quiet:
                return None
            raise err if isinstance(err, store.DataError) else store.DataBusy("Không đọc được sổ đơn (%s)" % store.err_text(err))
        return self._review_of(name, d.get(name))

    def _review_names(self, book=None):
        d = (book or self._journal_all())[0] or {}
        return [n for n, e in d.items() if self._review_of(n, e)]

    def _review_hold(self, name, book=None):
        """Lời «đang giữ» khi sổ đơn ghi máy đang chờ đối soát một đơn (None = không)."""
        book = book or self._journal_all()
        r = self._review_record(name, book, quiet=True)
        if r is None:
            return None
        ref = r.get("ref") or r.get("job")
        if r.get("nameless"):
            files = self.journal.few_files(self.journal._quarantined())
            return "sổ đơn có mục của máy này nhưng THIẾU MÃ ĐƠN%s — máy có thể còn giữ đơn của khách mà không rõ đơn nào, chỉ người gỡ được; %s" % (
                " (dấu vết còn lại: đơn %s)" % ref if ref else "",
                self._do("kiểm tra máy, đối chiếu đơn trên web%s rồi bấm «Đã kiểm tra xong»" % (" và tệp sổ hỏng đã cất %s" % files if files else "")))
        if r.get("cut") and self.viewing():
            return "đơn %s đang được một cửa sổ / tiến trình khác của app làm (cùng dữ liệu), đừng đụng vào máy; %s" % (ref, self.ELSEWHERE)
        if r.get("settled"):
            why = str(((book[0] or {}).get(name) or {}).get("human") or "đơn %s: web đã chốt, máy dừng chờ người kiểm tra" % ref)
            if self.viewing():
                return "%s · %s" % (why, self.ELSEWHERE)
            first = self._lock_first()                       # (lời `human` thường kết bằng «… rồi bấm Chạy lại» → việc gỡ tệp khoá đứng trước nó)
            return "%s; app mở lại được tệp đó rồi mới tới máy · %s" % (first, why) if first else why
        # (sổ do bản tool cũ ghi: không biết kịch bản nào đã giữ đơn → nút «Chạy lại» của app không nhận, chỉ còn lời xác nhận)
        how = self._do("kiểm tra máy rồi bấm Chạy lại, hoặc «Đã kiểm tra xong»" if "group_id" in r else self.BY_ACK)
        if r.get("cut"):
            return "đơn %s bị ngắt GIỮA LÚC MUA (tool tắt) — có thể đã trừ tiền, cần đối soát; %s" % (ref, how)
        return "đơn %s cần đối soát — %s" % (ref, how)

    def _cut_out(self, name, e) -> Outcome:
        """Lời «đối soát» của mục `e` còn «purchasing»: mang đủ bằng chứng đã biết — kết quả mà sổ chưa ghi được lúc đơn xong (`_lost`, app này chưa tắt), không thì bằng chứng
        JobFlow đã ghi xuống sổ lúc mua (`proof`, chỉ tin khi đúng đơn + lần chạy)."""
        key, lost = self._key(e), self._lost.get(name)
        if lost and lost[0] == key:
            return Outcome("review", "%s: %s" % (self.BUY_LOST, lost[1].message), lost[1].items)
        proof = e.get("proof")
        return jobflow.cut_outcome(self.BUY_LOST if e.get("human") else self.BUY_CUT, proof if isinstance(proof, dict) and self._key(proof) == key else None)

    def _buy_cut(self, name, rec, freed=False) -> bool:
        """Sổ còn «purchasing» mà máy không chạy → chuyển sang «đối soát, chưa gửi» (CHỈ ghi sổ: không mua lại, không chạm máy); bộ theo dõi / lần chạy sau gửi cho web như mọi
        kết quả còn nợ. `freed`: người đã nhận máy; không thì dấu «chỉ người gỡ» (nếu có) giữ nguyên. Mục đã đổi (máy vừa được chạy lại) → không ghi. Không ghi được → ném."""
        e = self.journal.get(name) or {}
        if e.get("phase") != "purchasing" or self._key(e) != self._key(rec):
            return False
        out = self._cut_out(name, e)
        more = {"web_wait": None, "human": None} if freed else {"web_wait": dict({k: v for k, v in rec.items() if k != "cut"}, since=time.time())}
        if not self.journal.set_same(name, *self._key(rec), was="purchasing", phase="finished", outcome=out.to_dict(), delivered=False, **more):
            return False
        self._lost.pop(name, None)
        self.journal.record(device=name, job=rec.get("job"), ref=rec.get("ref"), run=rec.get("run"), **out.to_dict())
        return True

    def _end_review(self, name) -> bool:
        """Người đã nhận máy (Chạy lại qua được bước kiểm / «Đã kiểm tra xong») → thôi chờ web cho đơn đối soát, BỀN trên đĩa. Không ghi được → ném, chưa đổi gì."""
        rec = self._review_record(name)
        if rec is None:
            return False
        if rec.get("nameless"):                          # (không ghi vào _freed: khoá theo mã đơn, mà mục này không có mã)
            return self.journal.free_nameless(name)
        self._freed[name] = key = self._key(rec)         # (đặt trước: bộ theo dõi vừa nhận «web đã chốt» cũng không bật máy được nữa)
        try:
            if not (rec.get("cut") and self._buy_cut(name, rec, freed=True)):       # (đứt giữa lúc mua: kết quả «đối soát» vẫn phải tới web)
                self.journal.set_same(name, *key, web_wait=None, human=None)
        except Exception:
            self._freed.pop(name, None)
            raise
        return True

    # ---------- máy ĐÃ DỪNG mà còn giữ đơn khách: vẫn hỏi web; web chốt xong → tự dọn rồi nhận đơn tiếp ----------
    # Chủ dự án chốt 2026-12-26: web chốt đơn (hoàn thành / huỷ / hoàn tiền) thì máy tự gỡ, kể cả khi người vận hành đã bấm Dừng lúc đơn đang treo. Bộ theo dõi CHỈ HỎI web
    # và bật máy (start_machine auto=…); việc dọn do chính vòng nhận đơn làm (_held_check — hỏi web lại rồi mới chạm iPhone). Tín hiệu DUY NHẤT: web trả job đúng lần chạy
    # đó ở trạng thái WEB_SETTLED. Không phải tín hiệu: mất mạng / 5xx / trả lời lạ; «paused / requeued» (đơn còn sống); và cả «gone» (404 / 403 bản tool khác): đổi mã
    # bản tool / địa chỉ web là ra đúng lỗi đó trong khi đơn còn sống → không có người ở đó thì không đăng xuất tài khoản khách.
    WEB_SETTLED = ("done", "failed")

    def _waiting(self, name, book=None):
        """Máy đang giữ đơn khách chờ web chốt: {key, rec, review, human, sent, entry} (None = không). Sổ không đọc được mà bộ nhớ cũng không có → ném store.DataError."""
        book = book or self._journal_all()
        rec, w, e = self._held_record(name, book), self.workers.get(name) or {}, (book[0] or {}).get(name) or {}
        review = rec is None
        if review:
            rec = self._review_record(name, book)
            if rec is None or rec.get("nameless"):       # (thiếu mã đơn: không có gì để hỏi web — chỉ người gỡ)
                return None
        same, key = self._key(e) == self._key(rec), self._key(rec)
        human = w.get("human") or (e.get("human") if same else None) or ("web đã chốt đơn, máy dừng chờ người kiểm tra" if rec.get("settled") else "")
        return {"key": key, "rec": rec, "review": review, "human": human, "entry": e if same else {},
                "sent": not review or e.get("delivered") is not False or (self._unsaved.get(name) or (None,))[0] == key}

    @staticmethod
    def _paid_proof(e) -> str:
        """Bằng chứng ĐÃ mua trong mục sổ `e` của đơn đối soát ("" = không có): Apple báo mua thành công (câu cố định của JobFlow, cũng là câu web dựa vào), game báo nạp
        thành công, hoặc đã đếm được gói mua xong. Chỉ «đã bấm mua, không rõ kết quả» thì KHÔNG phải bằng chứng."""
        o = e.get("outcome") or {}
        if o.get("result") != "review":
            return ""
        got, said = sum(int(x.get("qty_done") or 0) for x in o.get("items") or [] if isinstance(x, dict)), str(o.get("message") or "")
        return ("Apple đã báo mua thành công" if jobflow.APPLE_SAID in said else "game đã báo «nạp thành công»" if jobflow.GAME_SAID in said
                else "đã mua %d gói" % got if got else "")

    def _paid_conflict(self, e, st) -> str:
        """Vì sao máy KHÔNG được tự nhận khách kế sau khi web chốt đơn đối soát ở trạng thái `st`: tool có bằng chứng ĐÃ mua (_paid_proof) mà web chốt CHƯA nạp. "" = không
        vướng. Không có bằng chứng thì chạy tiếp (chủ dự án chốt). Đổi quyết định: STOP_WHEN_PAID_BUT_FAILED."""
        what = self._paid_proof(e) if self.STOP_WHEN_PAID_BUT_FAILED and st == "failed" else ""
        return what and ("sổ của tool ghi %s mà web chốt CHƯA nạp — kiểm coin / tài khoản của khách trong game và đơn trên web trước, rồi mới cho máy nhận đơn" % what)

    def watch_text(self, name) -> str:
        """Câu ngắn nối vào trạng thái của máy đang giữ: đang chờ web chốt / web đã chốt mà chưa tự gỡ được vì gì ("" = bộ theo dõi không theo dõi máy này)."""
        return "" if self.is_running(name) else (self._watch.get(name) or {}).get("text") or ""

    def start_watch(self):
        """Chạy luồng theo dõi (app cửa sổ — tiến trình được nhận đơn). Gọi lại không sinh luồng thứ hai."""
        with self.lock:
            if not self.allow_api or (self._watch_thread and self._watch_thread.is_alive()):
                return
            self._watch_stop.clear()
            self._own_book()                             # (làm chủ sổ ngay từ lúc mở app, không đợi nhịp đầu)
            self._watch_thread = threading.Thread(target=self._watch_loop, daemon=True, name="order-watch")
            self._watch_thread.start()

    def stop_watch(self):
        self._watch_stop.set()

    def _watch_loop(self):
        told = None
        while not self._watch_stop.wait(self.WATCH_TICK):
            try:
                self.watch_once()
                told = None
            except Exception as e:                       # một nhịp hỏng không được làm bộ theo dõi chết im lặng
                why = store.err_text(e)
                if why != told:                          # (không qua _log: nó mở lịch sử theo máy → hiện thêm một «máy» không có thật)
                    told = why
                    self.logs.append({"t": time.strftime("%H:%M:%S"), "name": "(theo dõi đơn)", "text": "Lỗi khi soát máy đang giữ đơn: %s" % why, "kind": "bad"})

    def watch_once(self, now=None):
        """Một nhịp: với mỗi máy đã dừng mà còn giữ đơn khách, tới lượt thì hỏi web; đã chốt thì bật máy lại. Không chạm iPhone, không xin đơn."""
        if not self.allow_api:
            return
        if not self._owner_tick():
            return
        now, book = time.monotonic() if now is None else now, self._journal_all()
        self._send_all_owed(book, now)
        try:
            here = {d["name"] for d in store.get_devices()}      # tên đã đổi / đã xoá có thể còn sót trong bộ nhớ: không theo dõi «máy ma»
        except store.DataError:
            return                                       # không biết máy nào còn → nhịp này không làm gì
        names = [] if book[1] is not None else [n for n in dict.fromkeys(self._journal_held_names(book) + self._review_names(book)) if n in here]
        for n in list(self._watch):
            if n not in names and (book[1] is None or self.is_running(n)):       # (sổ tạm không đọc được: giữ lời cũ, nhịp sau xét lại)
                self._watch.pop(n, None)
        for n in names:
            if self.is_running(n):
                self._watch.pop(n, None)
                continue
            try:
                self._watch_machine(n, book, now)
            except store.DataError:
                pass                                     # sổ vừa bị giữ / hỏng: không biết thì không làm gì

    def _own_book(self) -> bool:
        """Tiến trình này là CHỦ sổ đơn (Journal.own — khoá của hệ điều hành)? Chỉ chủ sổ mới được nhận đơn, coi «đang mua» trong sổ là bị cắt, dọn máy, gửi kết quả còn nợ."""
        return self.journal is None or not hasattr(self.journal, "own") or self.journal.own()

    def viewing(self) -> str:
        """Vì sao cửa sổ này CHỈ XEM ("" = không phải): tiến trình khác của app đang làm chủ sổ đơn."""
        if self.journal is None or not hasattr(self.journal, "foreign") or not self.journal.foreign():
            return ""
        return "một cửa sổ / tiến trình khác của app đang chạy trên cùng dữ liệu và làm chủ sổ đơn — cửa sổ này chỉ xem: không nhận đơn, không gửi, không tự dọn máy (cửa sổ kia đóng thì tự tiếp quản)"

    def lock_trouble(self) -> str:
        """Vì sao app chưa nhận đơn dù không thấy cửa sổ nào khác ("" = không phải): không tạo / không mở được TỆP khoá chủ sổ (chỉ đọc, bị chương trình khác giữ độc quyền, thiếu
        quyền) nên không chứng minh được mình là app duy nhất."""
        why = getattr(self.journal, "own_error", "")
        if not why:
            return ""
        return ("không tạo / không mở được tệp khoá «app/data/%s» (%s) nên không chắc có cửa sổ khác của app đang chạy — chưa nhận đơn. %s; app tự thử lại, xong thì chạy được"
                % (jobflow.OWNER, why, self.LOCK_FIX[:1].upper() + self.LOCK_FIX[1:]))

    def _owner_tick(self) -> bool:
        """Đầu mỗi nhịp theo dõi: là chủ sổ chưa (chưa thì thử làm chủ). Nhật ký một dòng mỗi lần ĐỔI — kể cả đổi lý do chưa làm chủ (cửa sổ khác / tệp khoá)."""
        ok, was = self._own_book(), self._owner
        now = "own" if ok else "file" if self.lock_trouble() else "other"
        self._owner = now
        if now != was and not (ok and was is None):
            why = ("%s — cửa sổ này làm chủ sổ đơn, nhận đơn được" % ("Đã tạo được tệp khoá «app/data/%s»" % jobflow.OWNER if was == "file" else "Cửa sổ kia đã đóng") if ok
                   else self.lock_trouble() or self.viewing() or "chưa lấy được khoá chủ sổ đơn — chỉ xem, đang thử lại")
            self.logs.append({"t": time.strftime("%H:%M:%S"), "name": "(theo dõi đơn)", "text": why[:1].upper() + why[1:], "kind": "ok" if ok else "warn"})
        if not ok:
            self._watch.clear()
        return ok

    def _send_all_owed(self, book, now):
        """GỬI kết quả còn nợ web — tách khỏi việc GỠ máy: mọi mục của sổ mà không có vòng nhận đơn nào đang chạy, kể cả máy «chỉ người gỡ được» và máy người đã nhận về.
        Không chạm iPhone, không cần board, không đổi trạng thái giữ của máy."""
        for n, e in (book[0] or {}).items():
            if isinstance(e, dict) and e.get("job") and not self._live_order(n):
                try:
                    self._send_owed(n, e, now)
                except store.DataError:
                    pass                                 # sổ vừa bị giữ: nhịp sau
            else:
                self._owing.pop(n, None)

    def _send_owed(self, name, e, now):
        key = self._key(e)
        if name in self._unsaved:                            # web đã nhận lời của tool, sổ chưa ghi được dấu đó → ghi cho được đã
            return self._save_sent(name)
        if e.get("phase") == "purchasing":                   # app tắt giữa lúc MUA (hoặc sổ không ghi được kết quả) → «đối soát, chưa gửi»; nhịp sau gửi
            rec = self._review_of(name, e) or {"job": e["job"], "ref": e.get("ref"), "run": e.get("run")}
            if self._buy_cut(name, rec):
                self._log(name, "Đơn %s bị ngắt giữa lúc mua — chuyển đối soát, không mua lại" % (e.get("ref") or key[0]), "bad")
            return None
        if e.get("phase") != "finished" or e.get("delivered") is not False or not (e.get("outcome") or {}).get("result"):
            return self._owing.pop(name, None)
        was = self._owing.get(name) or {}
        was = was if was.get("key") == key else {}
        if now < was.get("next", now):
            return None
        said, ref, denied = [], e.get("ref") or key[0], False
        try:
            ok = self._deliver(self._gateway(), name, key[0], ref, Outcome.from_dict(e["outcome"]), lambda *a: said.append(a), run=e.get("run"), tries=1, watch=True,
                               human=str(e.get("human") or ""))
        except GatewayError as err:                          # (web chưa nhận / chưa cấu hình web nạp)
            ok, denied = False, err.bad_key
            said.append(("Đơn %s: CHƯA gửi được kết quả (%s) — %s" % (ref, err.vi(), "nhập lại khoá Tool ở mục Web nạp, tool tự gửi lại" if denied else "sẽ tự gửi lại"), "bad"))
        # gửi hỏng: nói một lần (máy đang giữ thì đã có lời của _watch_machine). Web từ chối KHOÁ thì tự nó không hết → nhắc lại mỗi KEY_REMIND, máy nào cũng vậy
        told = was.get("told")
        tell = ok or (told is None or now - told >= self.KEY_REMIND if denied else not was and self._review_of(name, e) is None)
        if ok:
            self._owing.pop(name, None)
        else:
            wait = min(self.WATCH_MAX, 2 * (was.get("wait") or self.WATCH_EVERY / 2))
            self._owing[name] = {"key": key, "next": now + wait, "wait": wait, "told": now if tell and denied else told}
        if tell:
            for a in said:
                self._log(name, *a)

    def _watch_say(self, name, x, state, text, now, slow=False, alert=False):
        """Ghi tình trạng theo dõi của máy; nhật ký (+ báo admin) chỉ khi lời ĐỔI. `slow`: web không trả lời được → lần hỏi sau thưa gấp đôi."""
        was = self._watch.get(name) or {}
        wait = min(self.WATCH_MAX, 2 * (was.get("wait") or self.WATCH_EVERY / 2)) if slow else self.WATCH_EVERY
        self._watch[name] = {"key": x["key"], "state": state, "text": store.no_paths(text), "next": now + wait, "wait": wait if slow else 0}
        if (was.get("key"), was.get("text")) != (x["key"], store.no_paths(text)):
            self._log(name, "Đơn %s: %s" % (x["rec"].get("ref") or x["key"][0], text), "warn")
            if alert:
                self._alert(name, "review", "đơn %s: %s" % (x["rec"].get("ref") or x["key"][0], text), x["rec"])

    def _watch_machine(self, name, book, now):
        x, was = self._waiting(name, book), self._watch.get(name) or {}
        if x is None:
            return self._watch.pop(name, None)
        if x["human"]:
            mine = (self.workers.get(name) or {}).get("human")
            if mine and x["entry"] and not x["entry"].get("human"):          # (lúc máy dừng sổ chưa ghi được — _keep_human): ghi bù, mở lại app cũng không tự gỡ
                self.journal.set_same(name, *x["key"], human=store.no_paths(mine))
            return self._human_only(name, x, x["human"], now)
        if self._unsure_hold(name, book):
            return self._watch_say(name, x, "human", "chỉ người gỡ được: sổ đơn từng hỏng nên máy còn «chưa rõ»", now)
        if x["rec"].get("cut") or name in self._unsaved:     # (_send_owed vừa ghi / chưa ghi được sổ → nhịp sau đọc lại)
            return None
        if not x["sent"]:
            # web chưa nhận lời «đối soát» của tool thì chưa thể nói là web đã chốt nó (_send_owed gửi — cùng lời với lúc «Chạy lại»)
            if name in self._owing:
                return self._watch_say(name, x, "unsent", "kết quả đối soát chưa gửi được tới web nạp — vẫn giữ máy, đang gửi lại", now)
            return self._watch_say(name, x, "wait", self.WAIT_WEB, now)
        if was.get("key") == x["key"] and now < was.get("next", 0):
            return None
        (jid, run), offline = x["key"], "chưa hỏi được web nạp — vẫn giữ máy, đang thử lại"
        try:
            cur = self._gateway().job(jid)
        except GatewayError as e:
            if e.kind == "gone":
                return self._watch_say(name, x, "gone", "web nạp nói đơn không còn thuộc máy / bản tool này (%s) — không rõ đơn đã chốt chưa nên KHÔNG tự gỡ: kiểm tra đơn trên web "
                                       "rồi bấm Chạy lại" % e.error, now, slow=True)
            return self._watch_say(name, x, "offline", offline if e.status != 401 else "web nạp từ chối khoá Tool nên chưa hỏi được đơn — vẫn giữ máy", now, slow=True)
        if not self._same_job(cur, jid):
            return self._watch_say(name, x, "offline", self.OTHER_JOB, now, slow=True)
        st = str(cur.get("status") or "")
        if st not in self.WEB_SETTLED or (run_of(cur.get("run")) or 1) != run:
            return self._watch_say(name, x, "wait", self.WAIT_WEB, now)
        stop = self._paid_conflict(x["entry"], st) if x["review"] else ""
        if stop:
            if self.journal.set_same(name, jid, run, human=stop):        # bền trên đĩa rồi mới nói (không ghi được → ném, nhịp sau thử lại)
                self._human_only(name, x, stop, now, alert=True)
            return None
        done, why = self._auto_start(name, x, now)
        if done:
            self._watch.pop(name, None)
        else:
            self._watch_say(name, x, "ready", "web nạp đã chốt đơn (%s) nhưng máy chưa tự chạy lại được: %s" % (st, why), now, alert=True)

    def _human_only(self, name, x, why, now, alert=False):
        """Trạng thái «chỉ người gỡ được» + lý do; lý do đã nằm sẵn trong lời giữ của máy thì không nhắc lại."""
        said = why in (self.hold_reason(name) or "")
        sent = " (web nạp nay đã nhận lời «đối soát»)" if x["entry"].get("delivered") and "CHƯA gửi web nạp" in why else ""       # (lý do ghi lúc máy dừng: _unlogged)
        self._watch_say(name, x, "human", "chỉ người gỡ được%s%s — xử lý xong rồi bấm Chạy lại" % ("" if said else ": " + why, sent), now, alert=alert)

    WAIT_WEB = "đang chờ web nạp chốt đơn — chốt xong máy tự dọn rồi nhận đơn tiếp"
    OTHER_JOB = "web nạp trả lời không phải về đơn này (mã đơn khác hoặc thiếu) nên chưa rõ đơn đã chốt chưa — vẫn giữ máy, đang hỏi lại"

    @staticmethod
    def _same_job(cur, jid) -> bool:
        """Câu trả lời GET jobs/{id} có ĐÚNG là của đơn `jid` không (web trả mã đơn dạng chữ; số cũng nhận). Thiếu mã / đơn khác → không: tin «đã chốt» của đơn khác là đăng xuất
        tài khoản của khách đang được giữ."""
        got = cur.get("id") if isinstance(cur, dict) else None
        return isinstance(got, (str, int)) and not isinstance(got, bool) and str(got).strip() == str(jid)

    def _hands_busy(self, name) -> bool:
        """Người đang «Xử lý tay» máy: một thao tác đang làm, hoặc vừa làm xong chưa quá MANUAL_QUIET giây."""
        n, at = self._hands_on.get(name, (0, None))
        return n > 0 or (at is not None and time.monotonic() - at < self.MANUAL_QUIET)

    def _same_phone(self, rec, udid, port) -> bool:
        """Tên máy hiện có trỏ ĐÚNG vào chiếc máy đã giữ đơn `rec` không: theo iPhone đã ghi (số cổng COM đổi được khi cắm lại board nên chỉ dùng khi bản ghi không có
        iPhone). Không ghi gì / không biết hiện tại → không."""
        was = self.canon_udid(rec.get("udid"))
        return self.canon_udid(udid) == was if was else bool(rec.get("port")) and port == rec.get("port")

    def _auto_start(self, name, x, now):
        """Web đã chốt đơn máy đang giữ → chạy lại ĐÚNG kịch bản nhận đơn đã giữ nó. Trả (đã chạy?, vì sao chưa). Mọi điều kiện xét lại trong khoá ở start_machine."""
        if x["review"] and "group_id" not in x["rec"]:
            return False, "sổ do bản tool cũ ghi, không có tên kịch bản đã giữ đơn — " + self.BY_ACK
        if not self._same_phone(x["rec"], *self._ident(name)):
            return False, "iPhone / board đang gán cho máy này không khớp chiếc máy đã giữ đơn — kiểm tra bảng gán rồi người bấm Chạy lại"
        if name in self.parked:
            return False, "máy đang «Tạm dừng» để xử lý tay — bấm «Tiếp tục» trên máy"
        if self._hands_busy(name):
            return False, "có người đang «Xử lý tay» trên máy"
        try:
            g = store.get_group(x["rec"].get("group_id"))
        except store.DataError as e:
            return False, str(e)
        sc = next((s for s in (g or {}).get("scripts") or [] if s.get("id") == x["rec"].get("script_id") and s.get("mode") == "orders"), None)
        if sc is None:
            # start_machine chỉ nhận ĐÚNG kịch bản đã giữ đơn → nói đường gỡ có thật: đơn đối soát gỡ bằng lời xác nhận của người; đơn treo không xác nhận được, nhưng app mở lại
            # thì kịch bản nhận đơn nào cũng nhận tiếp được bản ghi treo trong sổ
            return False, "nhóm / kịch bản nhận đơn đã giữ đơn này không còn (đã xoá / thay bằng kịch bản khác) — " + (
                self.BY_ACK + " mới" if x["review"] else
                "đóng app rồi mở lại, chạy kịch bản nhận đơn mới trên máy này: máy tự dọn rồi nhận đơn")
        if name not in (g.get("devices") or []):
            return False, "máy không còn trong nhóm «%s» đã giữ đơn này — thêm máy lại vào nhóm đó là máy tự chạy tiếp" % (g.get("name") or "?")
        auto = {"key": x["key"], "review": x["review"]}
        ok, why = self.launch(name, g, sc, auto) if self.launch else (self.start_machine(name, g, sc, auto=auto), None)
        return bool(ok), why or self.data_trouble(name) or "máy vừa được dùng việc khác"

    def _save_sent(self, name) -> bool:
        """Ghi nốt dấu «web đã nhận kết quả» còn nợ của máy — CHỈ vào mục của đúng đơn + lần chạy đó; mục đã là của đơn khác / không còn (sổ vừa bị cất) thì dấu hết ý nghĩa,
        bỏ. Không ghi được → ném."""
        key, fields = self._unsaved[name]
        self.journal.set_same(name, *key, **fields)
        if (self._unsaved.get(name) or (None,))[0] == key:
            self._unsaved.pop(name, None)
        return True

    def _keep_human(self, name, w):
        """Lần chạy vừa kết thúc mà máy vẫn giữ đơn khách và chỉ NGƯỜI gỡ được (w["human"]) → ghi vào sổ, mở lại app cũng không tự gỡ. Không ghi được: còn trong bộ nhớ."""
        try:
            x = self._waiting(name) if w.get("human") else None
            if x is not None:
                self.journal.set_same(name, *x["key"], human=store.no_paths(w["human"]))
        except Exception as e:
            self._log(name, "Chưa ghi được vào sổ đơn là máy cần người gỡ (%s)" % store.err_text(e), "bad")

    def conflict(self, name, udid=None, port=None):
        """Tên máy của khách mà (`name` / iPhone `udid` / cổng `port`) trùng vào — None nếu không trùng máy nào. Trùng theo MÁY THẬT:
        cùng iPhone hoặc cùng board với một máy đang làm đơn / đang giữ thì coi là chính máy đó, dù đang mang tên khác."""
        c = self.conflict_with(name, udid, port)
        if c is None:
            return None
        return (name or c["name"]) if c["name"] == self.UNREAD else c["name"]     # không đọc được sổ: chính máy đang hỏi có thể đang giữ đơn khách

    def conflict_with(self, name, udid=None, port=None, among=None):
        """Như conflict() nhưng trả cả MỤC của customers() ({name, hold, …}; name = UNREAD: không đọc được sổ đơn) — cổng chặn dùng thẳng `hold` của mục
        đó, không hỏi hold_reason thêm một lần đọc nữa. `among`: danh sách customers() bên gọi đã lấy."""
        udid = self.canon_udid(udid)
        unread = None
        for c in (self.customers() if among is None else among):
            if c["name"] == self.UNREAD:
                unread = c
            elif c["name"] == name or (udid and udid in c.get("udids", {self.canon_udid(c["udid"])})) or (port and port in c.get("ports", {c["port"]})):
                return c
        if unread is None and name:                      # dấu «mọi máy chưa rõ»: tên không có trong danh sách máy cũng chưa rõ
            why = None if self._live_order(name) else self._unsure_hold(name)
            if why:
                return {"name": name, "udid": udid, "port": port, "running": self.is_running(name), "hold": why, "group_id": None}
        return unread

    def ack_hold(self, name):
        """Người vận hành XÁC NHẬN đã kiểm tra / đối soát xong máy đang giữ → gỡ giữ. Đây là cách DUY NHẤT gỡ trạng thái giữ mà không chạy lại
        (Dừng, Dừng nhóm, Dừng tất cả, xoá nhóm đều KHÔNG gỡ). True nếu vừa gỡ. Máy «chưa rõ»: lời xác nhận phải nằm trên đĩa đã — không ghi được thì
        không gỡ gì (False)."""
        if self._journal_hold(name):
            # đơn TREO «kẹt sau đăng nhập»: chỉ quản trị (web) kết thúc / ra lệnh tiếp tục được — «đã kiểm tra xong» không gỡ (game vẫn ở tài
            # khoản của khách, job vẫn treo trên web)
            return False
        if self.is_running(name) or self.viewing():          # (chỉ xem: lời xác nhận phải do cửa sổ đang làm chủ sổ đơn ghi)
            return False
        unsure = self._unsure_hold(name) is not None
        if unsure:
            try:
                self._clear_unsure(name)
            except store.DataError as e:
                self._log(name, "Chưa ghi được lời xác nhận «đã kiểm tra xong» (%s) — máy vẫn giữ, bấm lại sau ít giây" % store.err_text(e), "bad")
                return False
        try:
            unsure = self._end_review(name) or unsure         # đơn chờ đối soát: thôi chờ web, bền trên đĩa
        except Exception as e:
            self._log(name, "Chưa ghi được lời xác nhận «đã kiểm tra xong» vào sổ đơn (%s) — máy vẫn giữ, bấm lại sau ít giây" % store.err_text(e), "bad")
            return False
        with self.lock:
            w = self.workers.get(name)
            held = bool(w and not w["thread"].is_alive() and w.get("hold"))
            if held:
                w["hold"] = None
                w["carry_hold"] = None
        if not (held or unsure):
            return False
        self._take_broken(name)                              # lời xác nhận gồm cả lần sổ đơn hỏng máy này gặp: lần chạy sau không dừng thêm vì nó
        self._log(name, "Người vận hành xác nhận đã kiểm tra xong — gỡ trạng thái chờ kiểm tra")
        return True

    def hold_reason(self, name):
        """Lý do máy đang DỪNG CHỜ NGƯỜI KIỂM TRA (None = không). Máy nhận đơn tự dừng giữa chừng (đơn cần đối soát,
        không đăng xuất được, không nhận ra màn hình…) thì màn hình được GIỮ NGUYÊN để người vận hành xem — cho tới
        khi họ bấm «Đã kiểm tra xong» (ack_hold) hoặc Chạy lại, không ai khác (AI, dòng lệnh) được điều khiển máy đó."""
        w = self.workers.get(name)
        if w and w["thread"].is_alive():
            return None
        # máy có đơn TREO «kẹt sau đăng nhập» trong sổ đơn: game vẫn ở tài khoản của khách — giữ dù «Đã kiểm tra xong» / app vừa mở lại
        # …hoặc «chưa rõ» có đang giữ đơn khách không (sổ hỏng đã cất, bản ghi của máy này mất theo)
        book = self._journal_all()
        why = ((w.get("hold") or None) if w else None) or self._journal_hold(name, book) or self._review_hold(name, book)
        return self._all_holds(name, why, book) or self._unsure_hold(name, book)

    def hold_unread(self, name) -> bool:
        """Lời giữ của máy (hold_reason) CHỈ vì không biết: không đọc được sổ đơn, hoặc «chưa rõ» — không ghi chép nào nói máy này đang giữ gì."""
        if self.unsure_only(name):
            return True
        w = self.workers.get(name) or {}
        return not w.get("hold") and not w.get("hold_mem") and name not in self._held_last and self._journal_unread() is not None

    def hold_resume(self, name, label, not_bought=False):
        """Người vận hành bấm «Tiếp tục từ bước…» cho máy đang TREO «kẹt sau đăng nhập» (máy phải đang chạy và chờ lệnh): đưa lời vào vòng
        chờ của máy — máy báo web (hold/resume) rồi chạy tiếp; kết quả hiện ở nhật ký máy. Trả (True, lời) / (False, lý do).
        `not_bought`: người vận hành đã tích «tôi CHƯA tự mua gói bằng tay» — bắt buộc khi đã có thao tác tay / máy đang Tạm dừng (mọi lối tiếp tục
        đều đi tới chặng mua: đã mua tay mà chạy tiếp là mua hai lần)."""
        with self.lock:
            w = self.workers.get(name)
            if not (w and w["thread"].is_alive() and w.get("mode") == "api"):
                return False, "Máy «%s» không đang chạy kịch bản nhận đơn — bấm Chạy lại để máy nhận lại đơn đang treo rồi mới tiếp tục được." % name
            lh = w.get("login_hold") or {}
            if not lh.get("can_resume"):
                return False, "Máy «%s» không có đơn đang treo chờ lệnh." % name
            if str(label) not in (lh.get("steps") or []):
                return False, "Bước «%s» không có trong danh sách đã báo lúc treo." % label
            req = w.get("hold_req")
            if req is None:
                return False, "Máy «%s» chưa sẵn sàng nhận lời tiếp tục." % name
            if (req.hands or req.is_paused() or lh.get("manual")) and not_bought is not True:
                return False, ("Máy «%s» đã có thao tác tay — phải xác nhận CHƯA tự mua gói bằng tay mới tiếp tục được. Đã mua rồi thì KHÔNG tiếp tục: vào "
                               "web bấm «Đã nạp tay → hoàn tất»." % name)
        req.put(label, not_bought is True)               # NGOÀI khoá chung (put xin `book` — đang ghi sổ thì chờ, không kéo cả app chờ theo)
        self._log(name, "Người vận hành bấm «Tiếp tục từ bước «%s»» — máy báo web nạp rồi chạy tiếp" % label)
        return True, "Đã gửi lời tiếp tục từ bước «%s» — xem nhật ký của máy." % label

    def manual_begin(self, name):
        """Người vận hành (app cửa sổ — gui.Api.machine_manual) sắp làm MỘT thao tác tay lên máy có đơn TREO «kẹt sau đăng nhập» (chưa chạm
        tiền). Trả (hàm phải gọi khi làm xong, "") hoặc (None, lý do từ chối). Mọi trạng thái khác — đang chạy đơn, ON HOLD đối soát (đã chạm
        tiền), không giữ đơn nào — đều bị từ chối."""
        no = "Máy «%s» không có đơn đang TREO «kẹt sau đăng nhập» chờ lệnh — không thao tác tay." % name
        unread = self._journal_unread()                  # (hỏi NGOÀI khoá chung: tệp bị giữ thì chờ ở đây, không kéo nút Dừng chờ theo)
        if unread:
            return None, "Máy «%s»: %s — không thao tác tay." % (name, unread)
        if self.viewing():
            return None, "Máy «%s»: %s." % (name, self.viewing())
        with self.lock:
            w = self.workers.get(name)
            if w and w["thread"].is_alive():
                req = w.get("hold_req")
                if w.get("mode") != "api" or req is None or not (w.get("login_hold") or {}).get("can_resume"):
                    return None, no
                if not req.enter():
                    return None, "Máy «%s» vừa thôi chờ lệnh, hoặc đang làm một thao tác tay khác — thử lại." % name
                leave = req.leave
            else:
                # máy đã dừng / app vừa mở lại: sổ đơn «holding» = đơn còn treo, chắc chưa chạm bước mua (on_hold không ghi đè «purchasing»)
                if not self._journal_hold(name):
                    return None, no
                leave = lambda: None
            self._hands_on[name] = (self._hands_on.get(name, (0, None))[0] + 1, time.monotonic())    # (trong khoá: start_machine(auto=…) xét _hands_busy cũng trong khoá này)

            def done():
                with self.lock:
                    self._hands_on[name] = (max(0, self._hands_on[name][0] - 1), time.monotonic())
                leave()
        if not self._mark_hands(name):                   # đánh dấu TRƯỚC khi làm; không ghi bền được thì không làm
            done()
            return None, "Không ghi được sổ đơn của tool (đánh dấu «đã có thao tác tay») — không thao tác; kiểm tra tệp sổ đơn rồi thử lại."
        return done, ""

    MANUAL_MAX = 90.0         # một thao tác tay kéo dài quá chừng này giây → tự cắt (đưa con trỏ bình thường mất ≤ ~30 giây)

    def manual_cancel(self, name):
        """() → phải CẮT thao tác tay đang dở của máy `name` không: người vận hành bấm Dừng, hoặc quá MANUAL_MAX giây. Sự cố 2026-12-26: luồng máy đứng chờ
        một cú vuốt tay 9 phút sau khi bấm Dừng (mô phỏng: Bluetooth rớt / board im / chụp màn chậm thì từng lệnh chờ hết hạn, một cú vuốt mất 8–18 phút)."""
        w, end = self.workers.get(name) or {}, time.monotonic() + self.MANUAL_MAX
        stop = w.get("stop") if w.get("thread") is not None and w["thread"].is_alive() else None
        return lambda: time.monotonic() > end or (stop is not None and stop.is_set())

    def _mark_hands(self, name, force=False) -> bool:
        """Đánh dấu «đã có thao tác tay / Tạm dừng» vào đơn đang treo của máy (bộ nhớ + sổ đơn). False = sổ không ghi được nên
        KHÔNG đánh dấu gì (thao tác tay khi đó bị từ chối); `force` (Tạm dừng — người đã cầm máy rồi): sổ lỗi vẫn đánh dấu trong bộ nhớ."""
        w = self.workers.get(name) or {}
        req = w.get("hold_req") or HoldRequests()
        with req.book:
            try:
                rec = self._held_record(name)
            except store.DataError:
                # KHÔNG BIẾT máy có đang giữ đơn treo không: thao tác tay → từ chối; Tạm dừng (người đã cầm máy) → nhớ trong bộ nhớ là «đã có thao tác
                # tay» — đơn đang làm mà treo thì «Tiếp tục» phải được người ở app xác nhận
                if force and w.get("thread") is not None and w["thread"].is_alive():
                    req.hands = True
                    req.touches += 1
                return force
            if rec is None:
                return True
            if self.journal and (w.get("hold_unsaved") or not rec.get("manual")):
                try:
                    self.journal.set(name, phase="holding", job=rec.get("job"), ref=rec.get("ref"), run=rec.get("run"), hold=dict(rec, manual=True))
                except Exception:
                    if not force:
                        return False
            if w.get("thread") is not None and w["thread"].is_alive() and req.job in (None, str(rec.get("job"))):
                req.hands = True
                req.touches += 1
            if w.get("hold_mem"):
                w["hold_mem"] = dict(w["hold_mem"], manual=True)
            if isinstance(w.get("login_hold"), dict):
                w["login_hold"] = dict(w["login_hold"], manual=True)
            return True

    def hold_guard(self, name):
        """(chữ bảng mua / hộp mật khẩu theo kịch bản, tên app game) của đơn đang treo — cho khung «Xử lý tay». Không đọc được sổ đơn → ném
        (store.DataError): không biết chữ của bảng mua thì không được cho thao tác."""
        rec = self._held_record(name) or {}
        return rec.get("guard"), str(rec.get("app") or "")

    # ====================== điều khiển ======================
    def start_machine(self, name, group, script=None, start_at=0, auto=None):
        """Cho máy `name` chạy KỊCH BẢN `script` của nhóm — cách chạy nằm trong kịch bản: 1 lần / lặp N vòng / NHẬN ĐƠN từ web nạp (`orders`).
        Nhóm không tự chạy được: không nêu kịch bản → False. Máy đang chạy việc gì (kể cả của nhóm / kịch bản khác) → False: một máy chỉ
        chạy MỘT kịch bản một lúc.
        start_at: (chỉ kịch bản 1 lần / lặp) vòng ĐẦU bắt đầu từ bước thứ start_at (0 = đầu) — «chạy tiếp từ bước N» sau khi máy dừng vì
        lỗi; các vòng sau (lặp) chạy từ đầu. Kịch bản nhận đơn không nhận start_at (không bao giờ nhảy vào giữa đơn của khách) → False.
        auto: (chỉ bộ theo dõi — _auto_start) {key, review}: web đã chốt đơn máy đang giữ → chạy lại để tự dọn. Máy không còn giữ đúng đơn đó, chỉ người gỡ được, hoặc
        người đang «Xử lý tay» → False."""
        if isinstance(start_at, bool):
            return False
        try:
            start_at = int(start_at or 0)
        except (TypeError, ValueError):
            return False
        if not isinstance(script, dict):
            return False
        # KẾ HOẠCH CHẠY của worker, dựng từ KỊCH BẢN (ở cấp nhóm chỉ lấy mã + tên). mode «api» = lần chạy NHẬN ĐƠN: vòng xin đơn, sổ đơn, luật
        # «dừng chờ kiểm tra», lệnh cấm ở bản web. Dựng TRƯỚC mọi phép kiểm bên dưới để không phép kiểm nào của việc nhận đơn bị bỏ sót.
        if script.get("mode") == "orders":
            if start_at:
                return False
            plan = {"id": group.get("id"), "name": group.get("name"), "mode": "api", "api": store.api_defaults(script.get("orders"))}
            plan["rules"] = store.norm_rules(script.get("rules"))
        else:                     # «1 lần» / «lặp» — giá trị lạ coi là «1 lần»
            plan = {"id": group.get("id"), "name": group.get("name"), "mode": "loop" if script.get("mode") == "loop" else "once",
                    "loops": script.get("loops", 0), "steps": list(script.get("steps") or []), "rules": store.norm_rules(script.get("rules"))}
            if start_at and not 0 < start_at < len(plan["steps"]):
                return False                          # «chạy từ bước N» mà kịch bản không có bước N
        mode = plan["mode"]
        # Đọc bảng gán iPhone + sổ đơn NGOÀI khoá chung (tệp bị giữ thì chờ ở đây, nút Dừng vẫn ăn). Không đọc được → KHÔNG BIẾT tên này đang trỏ vào
        # máy nào / máy có đang giữ đơn khách không → không chạy. Sổ HỎNG mà là kịch bản nhận đơn thì vẫn cho chạy: vòng nhận đơn đọc sổ TRƯỚC khi chạm
        # máy, cất tệp hỏng rồi dừng giữ chờ đối soát (kịch bản thường bị chặn ở _journal_hold bên dưới).
        # (không ghi nhật ký ở đây: bên gọi đang giữ Claims.lock — lý do hỏi ở data_trouble)
        try:
            udid, port = self.ident(name) if self.ident else (None, None)
        except store.DataError:
            return False
        except Exception:
            udid, port = None, None
        udid, port = self.canon_udid(udid), port or None
        if store.rename_block(name):
            return False                                  # đang đổi tên dở: ví / bảng gán có thể còn ở tên kia (lý do: data_trouble)
        err = self._journal_all()[1]
        if err is not None and not (mode == "api" and isinstance(err, store.DataCorrupt) and auto is None):
            return False
        # Tiến trình khác của app đang làm chủ sổ đơn: không nhận đơn ở đây, và máy còn đơn trong sổ là máy tiến trình kia đang làm → không chạy gì lên nó (lý do: data_trouble)
        if (mode == "api" and self.allow_api and not self._own_book()) or (mode != "api" and self.viewing() and self.owes(name)):
            return False
        with self.lock:
            if self.is_running(name):
                return False
            if name in self.parked:
                return False                              # máy đang dừng để xử lý tay — bấm Tiếp tục trên máy đó rồi mới chạy được
            if store.rename_block(name, wait=False):
                # hỏi LẠI trong khoá: gui ghi dấu đổi tên rồi mới xem máy có đang chạy (cũng trong khoá này). KHÔNG chờ (nút Dừng cần khoá này): tệp dấu
                # có đó mà đang bị giữ = đang có một lần đổi tên → từ chối; bình thường tệp không tồn tại nên không ai giữ được nó.
                return False
            held = self.workers.get(name)
            if mode == "api" and not self.allow_api:
                return False                              # tiến trình này không chạy đơn của khách (chế độ web dev)
            other = self.conflict(name, udid, port)
            if other and other != name:
                # Tên này đang trỏ vào CÙNG iPhone / board với một máy của khách (đang làm đơn / đang dừng chờ kiểm tra) dưới tên khác:
                # chạy gì lên nó cũng là đọc / bấm lên máy của khách → không chạy.
                return False
            same_orders = (mode == "api" and plan["id"] is not None and script.get("id") is not None and held is not None
                           and held.get("group_id") == plan["id"] and held.get("script_id") == script.get("id"))
            wait = self._review_record(name, quiet=True)
            if wait is not None and not (mode == "api" and (("group_id" not in wait) or (wait.get("group_id") == plan["id"] and wait.get("script_id") == script.get("id")))):
                # đơn chờ ĐỐI SOÁT / đứt giữa lúc mua (bền qua mở lại app): chỉ chính kịch bản nhận đơn đã giữ nó chạy lại được, như luật ngay dưới (sổ của bản tool cũ không
                # ghi kịch bản nào → kịch bản nhận đơn nào cũng được: nó gửi đối soát rồi dừng, không chạm máy)
                return False
            if auto is not None:
                x = self._waiting(name) if mode == "api" else None
                if x is None or x["key"] != auto["key"] or x["human"] or self._unsure_hold(name) or self._hands_busy(name) or not self._same_phone(x["rec"], udid, port):
                    return False
            if mode != "api" and (self._journal_hold(name) or self._unsure_hold(name)):
                # đơn TREO «kẹt sau đăng nhập» (sổ đơn): game đang ở tài khoản của khách — chỉ kịch bản nhận đơn mới được chạy (nhận lại job treo). Máy
                # «chưa rõ» cũng vậy: vòng nhận đơn hỏi web trước khi chạm iPhone
                return False
            if held is not None and held.get("hold") and not same_orders:
                # Máy đang DỪNG CHỜ NGƯỜI KIỂM TRA sau đơn của khách (màn hình giữ nguyên, game có thể còn đăng nhập tài khoản của khách).
                # Chỉ «Chạy lại» của CHÍNH kịch bản nhận đơn đó mới được chạy tiếp (đường đó tự đăng xuất + kiểm game sạch trước; kịch bản đổi
                # tài khoản ở bước Đăng nhập — eFootball — thì nhận đơn tiếp ngay, đơn sau tự sang tài khoản của khách mới). Nhóm /
                # kịch bản khác không được chạy đè lên: người vận hành phải xác nhận «Đã kiểm tra xong» (ack_hold) trước.
                return False
            w = {"stop": threading.Event(), "abort": threading.Event(), "pause": threading.Event(), "paused": False, "name": name,
                 "udid": udid, "port": port,
                 # «Chạy lại» máy đang giữ: lý do giữ được MANG THEO cho tới khi lần chạy mới kiểm xong «game đã đăng xuất» (clean; kịch bản đổi
                 # tài khoản ở bước Đăng nhập thì tới lúc máy đã sẵn sàng xin đơn — không có gì để kiểm, xem _ensure_logged_out). Lần chạy mới
                 # mà dừng sớm (không mở được máy, cấu hình sai, bị bấm Dừng…) thì máy VẪN đang giữ — chưa ai kiểm tra gì cả.
                 "carry_hold": (held.get("hold") if held is not None else None) or (wait is not None and self._review_hold(name)) or None,
                 # tự gỡ (xem watch_once) / vì sao CHỈ NGƯỜI gỡ được trạng thái giữ (mang theo tới khi lần chạy này qua được bước kiểm)
                 "auto": auto, "human": (held.get("human") if held is not None else None),
                 "group_id": plan["id"], "mode": mode,
                 "group_name": plan["name"], "script_id": script.get("id"), "script_name": script.get("name"),
                 "iter": 0, "status": "chuẩn bị", "last_ok": None, "last_msg": None, "start_at": start_at,
                 # tiến độ lượt trước của CHÍNH kịch bản này được giữ cho tới khi vòng mới thật sự bắt đầu: «chạy tiếp» mà không mở được máy
                 # (board mất kết nối…) thì dải tiến độ + nút «Chạy tiếp từ bước N» vẫn còn
                 "prog": (held.get("prog") if held is not None and held.get("group_id") == plan["id"]
                          and held.get("script_id") == script.get("id") else None),
                 "job_id": None, "job_ref": None, "pool": None, "counts": {"done": 0, "failed": 0, "review": 0},
                 "rules": plan.get("rules") or [],
                 # «kẹt sau đăng nhập»: lời «Tiếp tục từ bước…» của người vận hành (app) + đơn đang treo hiện ở app (xem _snap)
                 "hold_req": HoldRequests(), "login_hold": None,
                 # bản ghi treo trong BỘ NHỚ (sổ không ghi được vẫn còn): đi theo máy qua «Chạy lại»
                 "hold_mem": (held.get("hold_mem") if held is not None else None), "hold_last": (held.get("hold_last") if held is not None else None)}
            w["hold_req"].is_paused = lambda: w["pause"].is_set() or name in self.parked
            target = self._run_api if mode == "api" else self._run
            t = threading.Thread(target=self._guard, args=(target, name, plan, w), daemon=True)
            w["thread"] = t
            self.workers[name] = w
            t.start()
        if mode == "api":
            self._ensure_heartbeat()
        return True

    def stop_machine(self, name, force=False):
        with self.lock:
            w = self.workers.get(name)
            if w:
                w["stop"].set()
                if force:
                    w["abort"].set()
        return True          # KHÔNG gỡ trạng thái giữ: gỡ giữ chỉ qua ack_hold (lời xác nhận rõ ràng) hoặc «Chạy lại» của chính kịch bản nhận đơn

    def pause_machine(self, name):
        """DỪNG MÁY để người xử lý tay — không kết thúc việc đang chạy, và máy giữ trạng thái «đang dừng» cho tới khi bấm Tiếp tục.
        Máy đang chạy kịch bản: dừng trước bước kế tiếp (bước đang làm dở làm nốt). Máy nhận đơn API: làm nốt đơn đang dở, không nhận đơn mới.
        Máy đang nghỉ: từ giờ không kịch bản / đơn nào được chạy lên máy. Luôn trả True."""
        with self.lock:
            first = name not in self.parked
            self.parked.add(name)
            w = self.workers.get(name)
            if w and w["thread"].is_alive():
                w["pause"].set()
        if first:
            self._log(name, "Dừng máy để xử lý tay", "warn")
        try:                                             # (máy đã dừng ở trên rồi — việc đọc sổ không cản được nút này)
            held = self._held_record(name) is not None
        except store.DataError:
            held = True                                  # không đọc được sổ → coi như có thể đang treo
        if held:
            self._mark_hands(name, force=True)           # đơn đang treo: người vận hành sắp cầm máy → «Tiếp tục» phải do người ở app xác nhận
        return True

    def resume_machine(self, name):
        """TIẾP TỤC: bỏ trạng thái «đang dừng» của máy; việc đang tạm dừng (nếu có) chạy tiếp. False nếu máy không đang dừng."""
        with self.lock:
            was = name in self.parked
            self.parked.discard(name)
            w = self.workers.get(name)
            if w and w["thread"].is_alive() and w["pause"].is_set():
                w["pause"].clear()
                was = True
        if was:
            self._log(name, "Tiếp tục — máy dùng lại bình thường")
        return was

    def start_group(self, group, names=None, script=None):
        targets = names if names is not None else list(group.get("devices", []))
        return [n for n in targets if self.start_machine(n, group, script)]

    def stop_group(self, group, force=False, script_id=None):
        """Dừng các máy ĐANG CHẠY THEO NHÓM NÀY (nếu có `script_id`: chỉ những máy đang chạy kịch bản đó). Máy có thể ở nhiều nhóm:
        máy đang chạy việc của nhóm / kịch bản khác thì KHÔNG đụng tới (dừng nhầm giữa đơn nạp thật là mất tiền).
        Không gỡ trạng thái «dừng chờ kiểm tra» của máy nào (xem ack_hold)."""
        gid = group.get("id")
        for n, w in list(self.workers.items()):          # theo VIỆC ĐANG CHẠY, không theo danh sách máy hiện tại của nhóm (máy có thể đã bị bỏ khỏi nhóm)
            if w.get("group_id") != gid or (script_id and w.get("script_id") != script_id):
                continue
            self.stop_machine(n, force)
        return True

    def stop_all(self, force=False):
        with self.lock:
            for w in self.workers.values():
                w["stop"].set()
                if force:
                    w["abort"].set()

    def _guard(self, target, name, plan, w):
        """Bọc worker: lỗi bất ngờ không được làm thread chết im lặng."""
        tr = self._tracker(name)
        if tr is not None:
            tr.run_begin("nhận đơn" if w.get("mode") == "api" else "kịch bản", w.get("group_name"), w.get("script_name"), w.get("mode"))
        try:
            target(name, plan, w)
        except Exception as e:
            why = store.err_text(e)
            w["status"] = "DỪNG: lỗi không mong đợi — %s" % why
            if w.get("mode") == "api":
                w["hold"] = w["human"] = "lỗi không mong đợi — %s" % why
            self._log(name, "Worker dừng vì lỗi không mong đợi: %s" % why, "bad")
            self._alert(name, "review" if w.get("hold") else "failed", "lỗi không mong đợi — %s" % why, w)
        finally:
            nav = w.pop("nav", None)
            if nav is not None and getattr(nav, "screen_helper", None) is not None:
                try:
                    nav.screen_helper = None             # chạy thử / AI điều khiển máy sau đó: không có ai bấm «Tiếp tục» → không tạm dừng
                except Exception:
                    pass
            if nav is not None and getattr(nav, "step_helper", None) is not None:
                try:
                    nav.step_helper = None
                except Exception:
                    pass
            if nav is not None:
                try:
                    nav.rules, nav.order_rules, nav.rule_log = None, None, None   # luật là của LẦN CHẠY này — chạy thử / AI sau đó không mang
                    nav.rules_used, nav.rules_guard = 0, None
                except Exception:
                    pass
            if tr is not None:
                tr.run_end(w.get("status") or "")
            w["job_id"] = w["job_ref"] = None
            w.pop("wallet", None)                            # (có mật khẩu Apple ID — chỉ giữ trong lúc chạy)
            if w.get("carry_hold") and not w.get("hold"):
                # «Chạy lại» máy đang giữ nhưng lần chạy này kết thúc TRƯỚC khi kiểm xong game đã đăng xuất → máy vẫn đang giữ như cũ
                w["hold"] = w["carry_hold"]
            broken = self._broken(name) if w.get("mode") == "api" else None
            if broken:
                # sổ đơn vừa hỏng ở lần chạy này mà lối thoát không đi qua `halt` (lỗi bất ngờ, đơn TREO + Dừng…): LỐI NÀO cũng để máy ở trạng thái giữ rồi
                # mới gỡ cờ — cờ còn sót thì lần chạy sau dừng thêm một lần vì chuyện đã xử lý
                w["hold"] = w["human"] = "%s; %s" % (w["hold"], broken) if w.get("hold") else broken
                w["status"] = "DỪNG: " + w["hold"]
                self._take_broken(name)
            if w.get("auto") and not w.get("human"):
                # tự gỡ chưa xong mà lần chạy đã kết thúc: không bao giờ tự thử lại (mỗi lần thử là một lần chạm iPhone đang ở tài khoản khách)
                w["human"] = "người vận hành bấm Dừng lúc máy đang tự gỡ" if w["stop"].is_set() else w.get("status") or "tự gỡ chưa xong"
            if w.get("mode") == "api":
                self._keep_human(name, w)

    # ====================== chế độ loop / once ======================
    def _run(self, name, plan, w):
        stop = w["stop"]
        mode = plan["mode"]
        loops = int(plan.get("loops") or 0)
        steps = plan["steps"]
        if not steps:
            w["status"] = "nhóm chưa có bước nào"
            self._alert(name, "failed", "kịch bản chưa có bước nào", w)
            return
        try:
            nav = self._session(name)
        except Exception as e:
            w["status"] = "lỗi mở máy: " + store.err_text(e)
            import notify
            self._alert(name, "link" if notify.link_trouble(e) else "failed", "không mở được máy — %s" % store.err_text(e), w)
            return
        self._seen_nav(w, nav)
        count = 0
        start = int(w.get("start_at") or 0)
        types = steps_sig(steps)          # «dấu» các bước: giao diện chỉ tô tiến độ / cho «chạy tiếp» khi kịch bản chưa bị sửa khác đi
        if start:
            self._log(name, "Chạy tiếp từ bước %d/%d (bỏ qua %d bước đầu)" % (start + 1, len(steps), start))

        def track(i, ok, msg):
            """Tiến độ của vòng đang chạy (xem _snap «prog»): bước đang làm, bước xong, bước lỗi, bước kế tiếp sẽ chạy nếu «chạy tiếp»."""
            p = dict(w.get("prog") or {})
            if ok is None:
                p["at"] = i
            else:
                p["at"] = None
                st = steps[i]
                if not ok and stop.is_set():                  # bị bấm Dừng (kể cả lúc đang chờ admin): bước chưa làm, không phải bước lỗi
                    pass
                elif ok:
                    p["done"] = p.get("done", []) + [i]
                    p["next"] = i + 1
                elif st.get("optional"):                       # «bỏ qua nếu lỗi»: trượt nhưng vẫn đi tiếp
                    p["skip"] = p.get("skip", []) + [i]
                    p["next"] = i + 1
                else:
                    p["bad"] = i
                    p["msg"] = stepexec.observed_why(st, msg)      # lời đã che (không lộ chữ gõ / biến bí mật)
            w["prog"] = p

        def gate():
            """Gọi trước mỗi bước: đang yêu cầu tạm dừng thì đứng đây (không chạm vào máy) cho tới khi tiếp tục hoặc bị dừng."""
            if not w["pause"].is_set():
                return
            w["paused"] = True
            w["status"] = "TẠM DỪNG · xử lý tay rồi bấm Tiếp tục"
            self._log(name, "Tạm dừng — chờ xử lý tay", "warn")
            while w["pause"].is_set() and not stop.is_set():
                stop.wait(0.25)
            w["paused"] = False
            if not stop.is_set():
                w["status"] = f"đang chạy · vòng {count}"
                self._log(name, "Tiếp tục chạy")

        while not stop.is_set():
            count += 1
            w["iter"] = count
            w["status"] = f"đang chạy · vòng {count}"
            s0 = start if count == 1 else 0                    # chỉ vòng ĐẦU chạy từ bước đã chọn; vòng sau của kịch bản lặp chạy từ đầu
            w["prog"] = {"n": len(steps), "types": types, "iter": count, "start": s0, "at": None, "done": [], "skip": [], "bad": None,
                         "msg": "", "next": s0}
            try:
                res = engine.run_flow(nav, steps, stop_check=lambda: stop.is_set(), pause_gate=gate, start=s0, on_step=track)
                oks = sum(1 for r in res if r.get("ok"))
                w["last_ok"] = (oks == len(res)) if res else True
                w["last_msg"] = f"{oks}/{len(res)} bước OK" + (f" (chạy từ bước {s0 + 1})" if s0 else "")
                bad = res[-1] if res and not res[-1].get("ok") and not steps[res[-1]["i"]].get("optional") else None
                if bad is not None and not stop.is_set():
                    import notify
                    st = steps[bad["i"]]
                    last = mode == "once" or (mode == "loop" and loops > 0 and count >= loops)
                    self._alert(name, "link" if notify.link_trouble(bad.get("msg")) else "failed",
                                "%s (%s)" % (stepexec.observed_why(st, bad.get("msg")),
                                             "kịch bản dừng ở bước này" if last else "vòng %d dừng ở bước này, máy chạy tiếp vòng sau" % count), w,
                                step="%d/%d · %s" % (bad["i"] + 1, len(steps), stepexec.observed_what(st, {})))
            except Exception as e:
                w["last_ok"] = False
                why = w["last_msg"] = store.err_text(e)
                p = dict(w.get("prog") or {})
                if p.get("at") is not None:                     # lỗi giữa một bước → bước đó là bước lỗi (chạy tiếp thì làm lại bước đó)
                    p["bad"], p["msg"] = p["at"], stepexec.observed_why(steps[p["at"]], ("lỗi khi chạy bước — %s" % why)[:300])
                w["prog"] = p
                if not stop.is_set():
                    self._alert(name, "failed", "lỗi khi chạy kịch bản — %s" % why, w)
            p = w.get("prog")
            if p and p.get("at") is not None:                   # dừng / huỷ giữa chừng: không còn bước nào «đang chạy»
                w["prog"] = dict(p, at=None)
            if stop.is_set():
                break
            if mode == "once":
                break
            if mode == "loop" and loops > 0 and count >= loops:
                break
            stop.wait(1.0)      # nghỉ giữa vòng, vẫn thoát ngay khi bị dừng
        w["status"] = "đã dừng" if stop.is_set() else "xong"

    # ====================== chế độ api (nhận đơn từ gateway) ======================
    @staticmethod
    def _wallet_read(name):
        """Mọi thứ vòng nhận đơn cần từ ví của máy, đọc trong MỘT lượt trước khi xin đơn. Không đọc được → ném (không bao giờ «không có ví»)."""
        import wallets
        return {"apple": wallets.apple(name), "claim": wallets.claim_info(name), "view": wallets.get(name)}

    def _settle_corrupt(self, name, e):
        """Luồng nhận đơn gặp sổ đơn HỎNG: cất tệp hỏng (báo to), trả lời để máy dừng giữ chờ đối soát; None = sổ vừa đọc lại được."""
        try:
            return self.journal.settle_corrupt(name)
        except Exception as e2:
            return "sổ đơn «%s» hỏng (%s) mà không cất đi được (%s) — kiểm tra tệp đó, đối soát đơn dở của máy ở web nạp" % (self._book(), store.err_text(e), store.err_text(e2))

    def _broken(self, name):
        """Lời «sổ đơn hỏng, máy này phải dừng giữ» còn treo cho máy (None = không) — chỉ XEM: gỡ (_take_broken) khi máy đã thật sự ở trạng thái giữ (`halt`,
        `_guard`) hoặc người vận hành xác nhận đã kiểm tra xong (ack_hold)."""
        return (getattr(self.journal, "broken", None) or {}).get(name)

    def _take_broken(self, name):
        if hasattr(self.journal, "take_broken"):
            self.journal.take_broken(name)

    def _adopt_gateway_steps(self, w, api, pool, say):
        """MỘT LẦN cho mỗi kịch bản nhận đơn: chép các bước đời cũ còn lưu ở pool trên web nạp vào những giai đoạn kịch bản đang TRỐNG
        (trước đây giai đoạn trống thì máy chạy bước của web nạp; giờ bước chỉ soạn ở tool). Ghi vào kịch bản đã lưu lẫn cấu hình của lần
        chạy này, rồi đánh dấu đã chép — không bao giờ chép lại. Trả None, hoặc LỜI BÁO khi không chép được (bước đời cũ sai dạng ở giai
        đoạn kịch bản đang trống) — khi đó máy không được chạy thiếu giai đoạn."""
        legacy, bad = jobflow.legacy_gateway_steps(pool)
        res = None
        try:
            res = store.adopt_gateway_steps(w.get("group_id"), w.get("script_id"), legacy, bad)
        except store.DataError:
            raise                                # không đọc / thay được tệp nhóm: không biết bản đã lưu có gì → chưa nhận đơn (vòng nhận đơn thử lại)
        except Exception as e:
            say("Chưa ghi được bước đời cũ vào kịch bản đã lưu (%s) — lần chạy này vẫn dùng chúng" % store.err_text(e), "warn")
        if res and res["already"]:               # kịch bản ĐÃ LƯU đã chép từ trước (lần chạy này cầm bản cũ hơn) → chạy theo bước của bản đã lưu
            saved = next((s for s in (store.get_group(w.get("group_id")) or {}).get("scripts", []) if s["id"] == w.get("script_id")), None)
            if saved and saved.get("orders"):
                api["steps"] = store.api_defaults(saved["orders"])["steps"]
            api["gw_steps_copied"] = True
            return None
        blocked = res["blocked"] if res else {ph: msg for ph, msg in bad.items() if not api["steps"][ph]}
        if blocked:
            return jobflow.legacy_blocked_text(blocked)
        copied = {}
        for ph, steps in legacy.items():
            if not api["steps"][ph]:
                api["steps"][ph] = [dict(s) for s in steps]
                copied[ph] = len(steps)
        api["gw_steps_copied"] = True
        if copied:
            say("Đã chép %d bước cũ từ web nạp vào kịch bản (%s) — từ giờ sửa bước ngay trong kịch bản này"
                % (sum(copied.values()), ", ".join("%s: %d" % (jobflow.PHASE_LABEL[p], n) for p, n in copied.items())))
        return None

    def _run_api(self, name, plan, w):
        stop, abort = w["stop"], w["abort"]
        api = store.api_defaults(plan.get("api"))
        pool_code = api["pool"]
        w["pool"] = pool_code
        for k in ("auto", "human", "carry_hold"):        # (start_machine đã đặt; gọi thẳng không qua đó thì chưa có)
            w.setdefault(k, None)

        def say(text, kind=""):
            self._log(name, text, kind)

        def status(text):
            w["status"] = store.no_paths(text)

        def halt(text, hold=False, web=False):
            """Dừng máy. `hold=True`: dừng giữa lúc đang làm việc với đơn / phiên đăng nhập của khách → màn hình phải
            được GIỮ NGUYÊN cho người kiểm tra (xem hold_reason). Lỗi cấu hình, lỗi kiểm bàn phím… thì không cần giữ — trừ khi sổ đơn vừa hỏng ở
            máy này: dừng vì lý do gì cũng phải giữ chờ đối soát.
            `web`: đơn chờ ĐỐI SOÁT — web chốt xong thì máy tự gỡ (watch_once); mọi lý do giữ khác chỉ người gỡ được (w["human"])."""
            broken = self._broken(name)
            if broken:
                hold, text = True, text if broken in text else "%s; %s" % (text, broken)
            status("DỪNG: " + text)
            w["hold"] = store.no_paths(text) if hold else None
            if hold or w["auto"]:
                w["human"] = None if web and not broken else store.no_paths(text)
            if broken:
                self._take_broken(name)                  # máy đã dừng giữ rồi: «Chạy lại» không dừng thêm lần nữa vì cùng một lần sổ hỏng
            say("Máy dừng: " + text, "bad")
            import notify
            self._alert(name, "review" if hold else ("link" if notify.link_trouble(text) else "failed"), text, w)

        if not pool_code:
            return halt("kịch bản nhận đơn chưa chọn pool của web nạp")
        waits = {}                # việc đang chờ → số lần liền chưa được (xem blocked)

        def blocked(key, why, event):
            """Tệp dữ liệu (cài đặt / ví / sổ đơn / nhóm) không đọc / ghi được → KHÔNG nhận đơn ở nhịp này, chờ rồi thử lại. Ghi nhật ký một lần; NOT_READY_ALERT
            lần liền vẫn chưa được thì báo admin một lần (được lại rồi mới hỏng nữa thì báo lại)."""
            waits[key] = n = waits.get(key, 0) + 1
            status("Chờ — " + why)
            if n == 1:
                say("Chưa nhận đơn: %s — thử lại" % why, "warn")
            if n == self.NOT_READY_ALERT:
                self._alert(name, event, "máy chưa nhận đơn được: " + why, w)
            stop.wait(self.NOT_READY_WAIT)

        gw = None
        while gw is None and not stop.is_set():
            try:
                gw = self._gateway()
            except Exception as e:
                # settings.json / install.json chỉ đang BỊ GIỮ (thường vài giây) → chờ, chưa mở máy, chưa xin đơn; hỏng / chưa cấu hình → dừng, nêu lý do
                if not (e.file_busy if isinstance(e, GatewayError) else isinstance(e, store.DataBusy)):
                    return halt(e.vi() if isinstance(e, GatewayError) else store.err_text(e))
                blocked("cài đặt", "không đọc được cài đặt của tool (%s)" % (e.message if isinstance(e, GatewayError) else store.err_text(e)), "failed")

        def rest():
            """Một nhịp «tạm dừng nhận đơn» (người vận hành bấm Tạm dừng): không chạm máy, không xin đơn."""
            if not w["paused"]:
                w["paused"] = True
                say("Tạm dừng nhận đơn — xử lý tay rồi bấm Tiếp tục", "warn")
            status("TẠM DỪNG · không nhận đơn — xử lý tay rồi bấm Tiếp tục")
            stop.wait(0.5)

        def resumed():
            if w["paused"]:
                w["paused"] = False
                say("Tiếp tục nhận đơn")
        while gw is not None and w["pause"].is_set() and not stop.is_set():      # bấm Tạm dừng trong lúc chờ ở trên → mở phiên cũng là chạm máy: chờ Tiếp tục đã
            rest()
        if gw is not None and not stop.is_set(): # (bấm Dừng trong lúc chờ → qua luôn vòng nhận đơn, kết thúc như mọi lần Dừng)
            resumed()
            nav, tries = None, self.OPEN_TRIES if w["auto"] else 1
            for k in range(tries):
                try:
                    nav = self._session(name)
                    break
                except Exception as e:                   # (tự gỡ: chưa chạm gì iPhone, cổng COM có thể chỉ bận thoáng qua → thử lại, thưa dần)
                    why = "không mở được máy — %s" % store.err_text(e)
                    if k + 1 >= tries:
                        return halt(why)
                    status("Web nạp đã chốt đơn máy đang giữ; %s — thử lại" % why)
                    if not k:
                        say("Tự gỡ: %s — thử lại (tối đa %d lần)" % (why, tries), "warn")
                    stop.wait(self.OPEN_WAIT * 2 ** k)
                    while w["pause"].is_set() and not stop.is_set():      # (bấm Tạm dừng trong lúc chờ: mở phiên cũng là chạm máy)
                        rest()
                    if stop.is_set():
                        break
                    resumed()
            if nav is not None:
                self._seen_nav(w, nav)
                say("Bắt đầu nhận đơn từ pool «%s»" % pool_code)
        pool, steps, pool_at = None, None, 0.0

        def relog():
            """Kịch bản đổi tài khoản ngay ở bước «Đăng nhập» (eFootball: Data Transfer — game không có nút đăng xuất)."""
            return jobflow.switch_login((steps or {}).get("login") or []) is not None

        kb_checked = not api["check_keyboard"]
        kb_errors = 0
        lang_checked = False      # đã kiểm ngôn ngữ iPhone (English) ở lượt chạy này chưa — xem _ensure_lang
        lang_errors = 0           # số lần liền không đọc được ngôn ngữ của iPhone
        board_checked, board_errors = 0.0, 0     # lần kiểm board ESP32 gần nhất (0 = chưa kiểm) / số lần liền board không dùng được
        clean = False             # đã KIỂM là game đang ở trạng thái chưa đăng nhập chưa
        cleaned = False           # vừa dọn máy sau khi web chốt đơn (_clean_held), chưa kiểm lại game
        probe_errors = 0
        not_ready = 0             # số lần liền máy «chưa sẵn sàng» (xem NOT_READY_ALERT)
        reopened = None           # lần gần nhất thử mở lại cổng board đã chết (đồng hồ đơn điệu; None = chưa lần nào)
        faults = 0
        asked = False             # máy «chưa rõ»: web nạp đã trả lời «không còn giao job nào cho máy» ở lượt chạy này
        alone = bool(w["auto"])   # lần chạy do bộ theo dõi bật (không có người ở đó), chưa qua bước kiểm game: máy hoá «chưa rõ» giữa chừng thì phải dừng
        no_tap = "%s — tool không bấm hộp nào của Apple; xử lý tay trên máy rồi bấm Chạy lại"
        alone_lost = ("sổ đơn của tool bị hỏng đúng lúc máy đang tự gỡ (đã cất thành %s) nên chưa rõ máy còn giữ đơn nào của khách — không tự nhận đơn; kiểm tra máy rồi "
                      "bấm Chạy lại")

        def stray():
            """Máy TỰ chạy lại mà gặp dấu «chưa rõ» (sổ vừa bị máy khác cất) → (sổ, lỗi, dấu); không thì None. Web chốt MỘT đơn không nói gì về bản ghi đã mất cùng sổ hỏng →
            không tự dọn, không tự hỏi / nhận đơn: chỉ người bấm Chạy lại mới đi đường «chưa rõ». Xét ở MỌI vòng: trước mọi lệnh ra iPhone, và sau khi hỏi web / dọn."""
            book = self._journal_all() if alone else None
            if not book or book[1] is not None or self._unsure_hold(name, book) is None:
                return None
            try:
                self.journal.keep_unsure(name)
            except store.DataError as e:
                say("Chưa ghi được dấu máy chưa rõ (%s)" % store.err_text(e), "warn")      # (dấu cũ còn đó và sổ mới chưa có mục của máy → vẫn chưa rõ)
            return book

        def known(why):
            """Đã rõ máy không giữ gì ngoài sổ mới → gỡ dấu «chưa rõ» (bền trên đĩa). False = chưa ghi được: chưa làm gì tiếp, chờ rồi thử lại."""
            try:
                self._clear_unsure(name)
            except store.DataError as e:
                blocked("dấu", "không ghi được dấu máy đã rõ (%s)" % store.err_text(e), "failed")
                return False
            waits.pop("dấu", None)
            say("Hết «chưa rõ»: %s" % why)
            return True

        def review_halt(job, outcome):
            """Đơn cần đối soát: DỪNG và giữ nguyên màn hình cho người kiểm tra; web chốt xong thì máy tự gỡ (máy còn «chưa rõ» thì không — _watch_machine)."""
            return halt("đơn %s cần đối soát%s — kiểm tra máy rồi bấm Chạy lại (%s)"
                        % (job.get("ref") or job["id"], (" (%s)" % outcome.message) if outcome.message else "",
                           "đơn sau tự đổi tài khoản ở bước Đăng nhập" if relog() else "máy sẽ tự đăng xuất trước khi nhận đơn mới"), hold=True, web=True)

        def tally(job, outcome):
            """Đếm + «kết quả gần nhất» của một đơn có kết quả cuối."""
            w["counts"][outcome.result] = w["counts"].get(outcome.result, 0) + 1
            w["last_ok"] = outcome.result == "done"
            w["last_msg"] = "%s: %s" % (job.get("ref") or job["id"], RESULT_LABEL.get(outcome.result, outcome.result))

        def turn_down(job, why, halt_text):
            """Không làm job web vừa giao (máy chưa sạch): báo «thất bại» — chắc chắn chưa đụng gì của đơn đó — rồi dừng giữ."""
            jid, ref = job["id"], job.get("ref") or job["id"]
            out = Outcome("failed", "%s — chưa làm gì cho đơn này" % why, fault=True, session="unknown")
            if self.journal:
                try:
                    # (kèm lý do dừng: máy chưa sạch dù đơn này chưa làm gì → mở lại app vẫn giữ. Máy còn «chưa rõ» thì dấu đó đã bền trên đĩa và chặt hơn —
                    # lần chạy sau phải hỏi web + đăng xuất trước —: để nguyên nó làm lời giữ, không ghi lời khác đè lên. Xét theo sổ SAU lần ghi này: có mục của máy
                    # trong sổ là dấu «lúc đó máy đang chạy» hết giá trị)
                    d, err, mark = self._journal_all()
                    more = {"web_wait": None, "human": None} if self._unsure_hold(name, (dict(d or {}, **{name: {}}), err, mark)) else {
                        "web_wait": self._review_wait(w, jid, ref, run_of(job.get("run")), settled=True), "human": store.no_paths(halt_text)}
                    self.journal.set(name, job=jid, ref=ref, run=run_of(job.get("run")), phase="finished", outcome=out.to_dict(), delivered=False, hold=None, **more)
                except Exception as e:
                    bad = self._unlogged(e, ref, "lúc trả lại đơn vừa nhận (chưa chạy bước nào)", out.result, say)
                    return halt("%s — kiểm tra máy rồi bấm Chạy lại" % bad.message, hold=True)
            self._deliver(gw, name, jid, ref, out, say, run=run_of(job.get("run")))
            return halt(halt_text, hold=True)
        opts = {"login_wait": api["login_wait"], "purchase_wait": api["purchase_wait"], "otp_wait": self.OTP_WAIT,
                "clear_wait": self.CLEAR_WAIT, "reuse_login": api.get("reuse_login") is True,
                "hold_relaunch": api.get("hold_relaunch") is True}
        while not stop.is_set():
            w["in_order"] = False                       # (đặt lại mỗi vòng — xem «máy trống → xin việc» và _usb_heal)
            # --- sổ đơn đọc được chưa? KHÔNG đọc được thì không biết máy còn nợ kết quả / đang giữ đơn nào → không chạm máy, không xin đơn ---
            if self._broken(name):                      # sổ vừa bị cất vì hỏng (lúc máy này ghi) — xét TRƯỚC khi đọc: tệp có bị giữ thì máy vẫn dừng
                break
            try:
                st = self.journal.get(name) if self.journal else None
            except store.DataCorrupt as e:
                broken = self._settle_corrupt(name, e)
                if broken:
                    return halt("%s — xong rồi bấm Chạy lại" % broken, hold=True)
                stop.wait(self.REREAD_WAIT)             # (vừa đọc lại được)
                continue
            except Exception as e:
                blocked("sổ", "không đọc được sổ đơn của tool (%s)" % store.err_text(e), "failed")
                continue
            waits.pop("sổ", None)
            if name in self._unsaved:
                # kết quả đơn trước web ĐÃ nhận mà sổ chưa ghi được «đã gửi» → sổ còn chưa ghi được thì chưa xin đơn (đơn mới cũng không ghi sổ được)
                try:
                    self._save_sent(name)
                except Exception as e:
                    blocked("ghi sổ", "không ghi được sổ đơn của tool (%s)" % store.err_text(e), "failed")
                    continue
                waits.pop("ghi sổ", None)
                continue
            if jobflow.Journal.nameless(st) and not w.get("hold_mem"):      # mục thiếu mã đơn: không gửi, không hỏi web được → dừng giữ, không chạm iPhone
                return halt(self._review_hold(name) or "sổ đơn có mục thiếu mã đơn của máy này — kiểm tra máy rồi bấm «Đã kiểm tra xong»", hold=True)
            # --- kết quả đơn trước còn nợ (tool chết giữa chừng / mất mạng lúc gửi) ---
            if st and not st.get("job"):
                st = None                                   # (không còn gì để gửi)
            if st and st.get("phase") == "purchasing":
                out = self._cut_out(name, st)
                try:
                    # (đủ job / ref / run: sổ hỏng và bị cất đúng trong lần ghi này thì mục của sổ mới vẫn nói đúng đơn nào)
                    self.journal.set(name, job=st.get("job"), ref=st.get("ref") or st.get("job"), run=st.get("run"), phase="finished", outcome=out.to_dict(), delivered=False,
                                     human=None, web_wait=self._review_wait(w, st.get("job"), st.get("ref"), st.get("run")))
                except Exception as e:
                    # đúng chỗ «Chạy lại» tới sau khi máy dừng vì sổ không ghi được (sổ vẫn `purchasing`) — sổ vẫn khoá thì nói đúng như vậy
                    # (không gửi «đối soát», sổ vẫn ở `purchasing` → lần sau lại tới đây), không phải «lỗi không mong đợi»
                    bad = self._unlogged(e, st.get("ref") or st.get("job"), "khi chuyển đơn dở giữa lúc mua sang đối soát", out.result, say)
                    return halt("%s — kiểm tra máy rồi bấm Chạy lại" % bad.message, hold=True)
                self._lost.pop(name, None)
                self.journal.record(device=name, job=st.get("job"), ref=st.get("ref"), run=st.get("run"), **out.to_dict())
                self._deliver(gw, name, st.get("job"), st.get("ref") or st.get("job"), out, say, run=st.get("run"))
                return halt("đơn %s bị gián đoạn giữa lúc mua — kiểm tra máy rồi bấm Chạy lại" % (st.get("ref") or st.get("job")), hold=True, web=True)
            if st and st.get("phase") == "finished" and not st.get("delivered") and (st.get("outcome") or {}).get("result"):
                # gửi lại đúng kết quả cũ, kèm lần chạy của nó (web có «chờ khách»: lời báo thiếu / sai lần chạy bị từ chối «stale_run»)
                if not self._deliver(gw, name, st["job"], st.get("ref") or st["job"], Outcome.from_dict(st["outcome"]), say, run=st.get("run")):
                    status("Chưa gửi được kết quả đơn trước — đang thử lại")
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                if name in self._unsaved:               # web đã nhận mà sổ chưa ghi được «đã gửi» → ghi cho được đã (đầu vòng), chưa xin đơn
                    continue
            # --- máy KHÁC vừa cất sổ hỏng trong lúc máy này đang chờ đơn: `clean` = chính lượt chạy này đã đọc sổ (không nợ gì) và kiểm game → tự biết ---
            if clean:
                book = self._journal_all()
                if book[1] is None and self._unsure_hold(name, book) and not known("máy đang chờ đơn, không giữ đơn nào"):
                    continue

            # --- người vận hành bấm «Tạm dừng»: KHÔNG chạm vào máy / không nhận đơn mới (đơn đang làm đã làm nốt ở vòng trước;
            #     kết quả đơn trước còn nợ đã được gửi ở trên — việc đó chỉ dùng mạng, không đụng máy) ---
            if w["pause"].is_set():
                clean = False                           # sau khi xử lý tay, game có thể đã khác → kiểm lại «đã đăng xuất chưa» trước khi nhận đơn
                rest()
                continue
            resumed()

            # --- cấu hình pool (làm mới định kỳ để ăn thay đổi trên gateway) ---
            if pool is None or time.time() - pool_at > self.POOL_REFRESH:
                try:
                    pool = gw.pool(pool_code)
                    pool_at = time.time()
                except GatewayError as e:
                    if e.error == "pool_not_found":
                        return halt("web nạp không có pool «%s»" % pool_code)
                    if e.status == 401:
                        return halt(e.vi())
                    status(e.vi())
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                if not api["gw_steps_copied"]:
                    try:
                        stuck = self._adopt_gateway_steps(w, api, pool, say)
                    except store.DataError as e:
                        pool = None                         # (vòng sau tải lại pool rồi chép lại — không chạy bằng bước có thể thiếu / cũ)
                        blocked("nhóm", str(e), "failed")
                        continue
                    waits.pop("nhóm", None)
                    if stuck:
                        return halt(stuck)
                steps = jobflow.order_steps(api["steps"])
                try:
                    # `shot` (ảnh bằng chứng) ở chỗ không được → dừng TRƯỚC khi xin đơn (không đốt đơn của khách: web chỉ giao tool một lần / đơn)
                    for ph in jobflow.PHASES:
                        stepexec.check_shots(steps.get(ph) or [], ph)
                except stepexec.ConfigError as e:
                    return halt("kịch bản nhận đơn: %s" % e)
                why = jobflow.reuse_problem(steps) if api.get("reuse_login") is True else ""
                if why:
                    return halt("kịch bản nhận đơn: %s" % why)          # (trước khi xin đơn)
                missing = jobflow.validate(pool, steps)
                if missing:
                    return halt("chưa đủ cấu hình để máy tự chạy đơn của pool «%s»: %s — luật thì thêm ở tab «Tool nạp tự động» của game trên web nạp, "
                                "bước thì thêm trong kịch bản nhận đơn ở tool" % (pool_code, "; ".join(missing)))

            # --- máy đang giữ đơn TREO «kẹt sau đăng nhập» (sổ đơn: phase holding — Chạy lại / mở lại app giữa lúc treo) ---
            #     game vẫn ở tài khoản của khách: KHÔNG kiểm ngôn ngữ (khởi động lại iPhone), bàn phím (gõ vào Spotlight), game đã đăng xuất (chạy
            #     bước kết thúc), board (reset) — HỎI web trạng thái job TRƯỚC (không xin việc trước: job đã kết thúc thì claim giao đơn MỚI trong
            #     lúc game còn ở tài khoản cũ). Job còn giao cho máy → xin việc để nhận LẠI job đó (vòng chờ lệnh); đã kết thúc → đăng xuất rồi
            #     nhận đơn như thường.
            try:
                hold_rec = self._held_record(name)
            except store.DataCorrupt:
                stop.wait(self.REREAD_WAIT)                 # sổ vừa hỏng → đầu vòng cất nó đi rồi dừng giữ
                continue
            except store.DataError as e:                    # (khoá riêng: đầu vòng vừa đọc được nên «sổ» đã về 0 — vẫn chỉ ghi nhật ký một lần)
                blocked("sổ treo", "không đọc được sổ đơn của tool (%s)" % store.err_text(e), "failed")
                continue
            waits.pop("sổ treo", None)
            book = stray()
            if book:
                return halt(alone_lost % self._aside(book[2], name), hold=True)
            # Tự gỡ đơn ĐỐI SOÁT (watch_once): cùng một đường dọn. Người bấm «Chạy lại» thì không — đó là lời xác nhận của người vận hành (xem `clean` bên dưới).
            review = self._review_record(name, quiet=True) if hold_rec is None and w["auto"] else None
            unready = False
            if hold_rec is not None or review is not None:
                verdict = self._held_check(name, w, gw, nav, steps, hold_rec or review, say, status, review=review is not None)
                if verdict == "wait":
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                unready = verdict == "unready"
                if verdict not in ("claim", "done", "unready"):
                    return halt(verdict, hold=True)
                if verdict == "done":                    # đã kết thúc + đã đăng xuất, sổ đã ghi xong: kiểm máy như thường ở dưới rồi mới nhận đơn
                    if w["auto"]:
                        say("Web nạp đã chốt đơn, máy đã dọn xong — tự nhận đơn tiếp", "ok")
                    hold_rec, clean, w["auto"], w["human"] = None, False, None, None
                    # web chốt + dọn xong + sổ đã ghi → hết lý do giữ (từ đây dừng vì gì khác thì không quay về lời giữ cũ, thứ không còn ai theo dõi)
                    w["carry_hold"], cleaned = None, True
                elif verdict == "claim" and review is not None:
                    # (hiếm) web vừa nói đã chốt, giờ lại nói chưa: chưa chạm gì → máy về trạng thái giữ như cũ, bộ theo dõi hỏi tiếp
                    w["auto"], w["hold"] = None, w["carry_hold"]
                    status("DỪNG: " + (w["hold"] or ""))
                    return say("Web nạp nói đơn đối soát chưa chốt — máy giữ tiếp", "warn")
                elif verdict == "claim":
                    w["auto"] = None                     # đơn treo còn giao cho máy → vào lại vòng chờ lệnh như «Chạy lại» thường
            elif w["auto"]:
                w["auto"] = None                         # (người vừa «Đã kiểm tra xong» đúng lúc máy tự chạy lại)
            book = stray()                               # (sổ bị cất đúng trong lúc hỏi web / dọn ở trên)
            if book:
                return halt(alone_lost % self._aside(book[2], name), hold=True)

            # --- máy «CHƯA RÕ» (sổ hỏng đã cất, bản ghi của máy này có thể mất theo — Journal._mark_unsure) ---
            #     Game có thể còn ở tài khoản của khách, web có thể còn giao job cho máy: HỎI web (_ask_held) TRƯỚC mọi thứ — kể cả cứu board / phần nhận
            #     iPhone khi máy «chưa sẵn sàng»: lời hỏi không cần máy sống. Hỏi xong (`asked`) mới đi đường thường: kiểm máy, đăng xuất, gỡ dấu, nhận đơn.
            book = self._journal_all()
            if book[1] is not None:
                blocked("dấu", self._unread_text(book[1]), "failed")
                continue
            lost = self._unsure_hold(name, book) is not None
            if lost and (book[0].get(name) or {}).get("phase") == "holding":
                if not known("sổ mới đã ghi đơn đang treo của máy"):
                    continue
                lost = False
            if lost:
                try:
                    self.journal.keep_unsure(name)          # (máy đang chạy lúc cất sổ mà không tự biết: từ đây chỉ gỡ bằng một trong các đường ở trên)
                except store.DataError as e:
                    blocked("dấu", "không ghi được dấu máy chưa rõ (%s)" % store.err_text(e), "failed")
                    continue
            elif book[2] is not None and name in book[2]["machines"]:
                try:                                        # dấu còn mục của máy nhưng sổ mới đã có mục của chính nó = đã rõ → dọn đi
                    self._clear_unsure(name)
                except store.DataError:
                    pass                                    # (dọn không được cũng không hại gì: mục đó hết nghĩa rồi)
            waits.pop("dấu", None)
            if lost and not asked and hold_rec is None:
                status("Chưa rõ máy có đang giữ đơn của khách không — hỏi web nạp trước khi chạm iPhone")
                try:
                    r = self._ask_held(gw, name, pool_code)
                except GatewayError as e:
                    if e.status == 401:
                        return halt(e.vi())
                    self._claim_error(name, e, w, say, status)
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                # web nói «máy không giữ đơn nào» bằng ĐÚNG một dạng: có trường `job` và nó là null. Thiếu trường, {} / chuỗi / đơn không mã = câu trả lời lạ (proxy, web lỗi):
                # không biết gì → giữ máy + giữ dấu, hỏi lại
                job = r.get("job") if isinstance(r, dict) else None
                if not (isinstance(r, dict) and "job" in r and (job is None or (isinstance(job, dict) and job.get("id")))):
                    blocked("hỏi web", "web nạp trả lời lạ khi hỏi máy có đang giữ đơn không, nên vẫn CHƯA RÕ", "failed")
                    continue
                waits.pop("hỏi web", None)
                if job is None and r.get("update_required"):     # web CÓ job đang giao cho máy mà không trả → vẫn chưa rõ
                    status("Chưa rõ máy có đang giữ đơn của khách không — web nạp chưa trả lại đơn: %s" % str(r.get("update_required"))[:200])
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                if job is None:
                    # đơn máy đang làm dở lúc sổ hỏng mà im quá lâu thì web TỰ chuyển đối soát → «không còn đơn» không có nghĩa là «chưa từng có»
                    why = ("sổ đơn của tool từng hỏng và web nạp trả lời KHÔNG còn giao đơn nào cho máy. Nếu lúc đó máy đang có đơn thì web có thể đã tự chuyển đơn đó sang đối "
                           "soát (máy im quá 30 phút): đối chiếu sổ hỏng đã cất trong app/data TRƯỚC KHI chốt đơn nào của máy này là «chưa nạp» — %s"
                           % (self.journal.few_files(self.journal.aside_files(book[2], name)) or "tệp nay không còn ở đó"))
                    say(why[0].upper() + why[1:] + " — giờ kiểm máy, đăng xuất tài khoản có thể còn trong game rồi mới nhận đơn", "warn")
                    self._alert(name, "review", why, w)
                    asked = True
                    continue
                if self._will_run(name, job, bool(r.get("resumed")), pool):
                    # job này máy phải chạy TỪ ĐẦU (lần giao trước chưa tới tool): để nguyên ở web, làm máy sạch theo đường thường rồi xin lại chính nó
                    w["job_id"], w["job_ref"] = job["id"], job.get("ref") or job["id"]      # nhịp tim: máy BẬN với job này (không thì web coi là im)
                    asked = True
                    continue
                if isinstance(job.get("hold"), dict):
                    # đơn đang TREO: ghi lại vào sổ mới rồi đi đúng đường của đơn treo ở vòng sau. Không biết đã có ai đụng tay vào máy chưa → coi như ĐÃ
                    ref, run = job.get("ref") or job["id"], run_of(job.get("run"))
                    try:
                        self.journal.set(name, job=job["id"], ref=ref, run=run, phase="holding", outcome=None, delivered=False, human=None,
                                         hold={"job": str(job["id"]), "ref": str(ref), "run": run, "step": str(job["hold"].get("step") or ""),
                                               "steps": [str(x) for x in job["hold"].get("steps") or []], "state": "waiting", "manual": True,
                                               "since": job["hold"].get("since"), "group_id": w.get("group_id"), "script_id": w.get("script_id"),
                                               "group_name": w.get("group_name"), "script_name": w.get("script_name"), "udid": w.get("udid"), "port": w.get("port")})
                    except Exception as e:
                        blocked("ghi sổ", "không ghi được sổ đơn của tool (%s)" % store.err_text(e), "failed")
                        continue
                    waits.pop("ghi sổ", None)
                    say("Web nạp: máy đang giữ đơn %s TREO «kẹt sau đăng nhập» — quay lại chờ lệnh, không chạm iPhone" % ref, "warn")
                    continue
                # job đang dở mà sổ không còn ghi chép (hoặc của pool khác): _do_job báo đối soát, không chạm iPhone
                outcome = self._handle_job(name, w, gw, nav, job, bool(r.get("resumed")), pool, steps, opts, abort, say, status, features=features_of(r))
                w["job_id"] = w["job_ref"] = None
                if outcome.result != "review":
                    return halt("%s — kiểm tra máy rồi bấm Chạy lại" % outcome.message, hold=True)
                tally(job, outcome)
                w["iter"] += 1
                return review_halt(job, outcome)

            # --- máy có sẵn sàng không? (không nhận đơn khi máy đang hỏng) ---
            try:
                problem = jobflow.preflight(nav)
            except Exception as e:
                problem = str(e)
            if problem:
                status("Chưa sẵn sàng: " + problem)
                # Cổng serial của board đã chết (khác với board im) thì không tự sống lại → mở lại, CHỈ khi máy rảnh thật. Đang giữ đơn treo / chờ đối soát /
                # chưa rõ có giữ đơn không → chờ người như cũ.
                if (isinstance(problem, jobflow.PortLost) and hold_rec is None and not unready and not lost and self._idle_for_sure(name, w, st)
                        and (reopened is None or time.monotonic() - reopened >= self.REOPEN_EVERY)):
                    reopened = time.monotonic()
                    if self._board_reopen(name, nav, problem.error, say, w):
                        if not_ready < self.NOT_READY_ALERT:        # nối lại được = hết lần rớt đó: rớt nữa ngay sau đây là lần khác (đếm ở `port_back`, báo MỘT tin)
                            not_ready = 0
                        continue                            # kiểm máy lại từ đầu (Bluetooth có thể còn đang nối lại)
                # Máy đang CHỜ ĐƠN không chạy bước nào nên không có «bước lỗi» để báo: chưa sẵn sàng LIỀN NOT_READY_ALERT lần thì báo admin
                # một lần (board / Bluetooth → «mất kết nối», còn lại → «bước lỗi / kịch bản dừng»); sẵn sàng lại thì lần sau báo lại được.
                not_ready += 1
                import notify
                if not_ready == self.NOT_READY_ALERT and not (w.get("shaky") and notify.link_trouble(problem)):      # (chập chờn: đã báo, đã thôi xin đơn)
                    self._alert(name, "link" if notify.link_trouble(problem) else "failed",
                                "máy nhận đơn chưa sẵn sàng (không nhận đơn được): %s" % problem, w)
                if time.time() - board_checked > 60:        # có thể do board ESP32 đơ: thử cứu (đang rảnh, chưa nhận đơn nào)
                    board_checked = time.time()
                    self._board_check(nav, say)
                if problem == jobflow.NO_SHOT:
                    # board + Bluetooth vẫn tốt mà không chụp được màn hình: iPhone có thể đã biến khỏi USB («Apple Devices» mất iPhone) —
                    # đang RẢNH (chưa nhận đơn): thử gỡ mức 1 (Windows)
                    self._usb_heal(name, nav, say, w)
                stop.wait(self.NOT_READY_WAIT)
                continue
            not_ready = 0
            w["usb_heal"] = None
            if unready:                                     # web đã chốt đơn máy đang giữ, máy vừa sẵn sàng lại → về đầu vòng để dọn
                stop.wait(self.REREAD_WAIT)
                continue
            if lost:
                # Dọn máy «chưa rõ» theo đúng luật của lúc tự gỡ (_clean_held): NHÌN trước lệnh đầu tiên — kiểm ngôn ngữ khởi động lại iPhone, kiểm bàn phím gõ vào Spotlight,
                # bước kết thúc bấm «OK» — còn hộp của Apple thì dừng, không bấm gì
                box = jobflow.apple_box(nav, steps)
                if box:
                    return halt(no_tap % box, hold=True)
            if not lang_checked and hold_rec is None:
                try:
                    # bấm «Dừng» (không chỉ «Dừng ngay») cũng ngắt được lúc đang chờ iPhone khởi động lại — chưa có đơn nào dở
                    kind, problem = self._ensure_lang(nav, say, status, lambda: abort.is_set() or stop.is_set())
                except stepexec.Aborted:
                    break
                if kind == "unread":
                    # CHƯA biết máy đang tiếng gì — không cho qua cả lượt chạy chỉ vì một lần đọc hụt (USB bận / công cụ hết giờ)
                    lang_errors += 1
                    if problem and lang_errors >= 3:
                        return halt("chưa biết iPhone đang hiện tiếng gì: %s — xử lý xong rồi bấm Chạy lại" % problem)
                    if lang_errors >= 3:
                        return halt("không đọc được ngôn ngữ của iPhone qua USB 3 lần liền — kiểm tra cáp USB / iPhone đã tin cậy máy tính rồi "
                                    "bấm Chạy lại")
                    status("Chưa đọc được ngôn ngữ của iPhone — thử lại")
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                lang_checked = True
                if kind == "halt":
                    return halt(problem)
                if kind == "changed":
                    continue                    # vừa khởi động lại iPhone → kiểm lại máy từ đầu (Bluetooth, chụp màn) rồi mới đi tiếp
            if not kb_checked and hold_rec is None:
                status("Kiểm tra bàn phím tiếng Anh…")
                try:
                    ok, _ = nav.ensure_english()
                except Exception as e:
                    # KHÔNG coi là đạt: máy đang Telex mà cứ chạy thì mọi mật khẩu gõ vào đều sai
                    kb_errors += 1
                    if kb_errors >= 3:
                        return halt("không kiểm tra được bàn phím iPhone (%s) — kiểm tra máy rồi bấm Chạy lại "
                                    "(hoặc tắt «Kiểm tra bàn phím» của kịch bản nhận đơn nếu chắc chắn máy đang gõ tiếng Anh)" % e)
                    status("Chưa kiểm tra được bàn phím (%s) — thử lại" % e)
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                if not ok and getattr(nav, "kb_reason", "ime") == "unreadable":
                    # không đọc được chữ vừa gõ (OCR hụt / Spotlight không mở) — CHƯA biết bàn phím đúng hay sai
                    kb_errors += 1
                    if kb_errors >= 3:
                        return halt("không đọc được chữ gõ thử trong ô tìm kiếm của iPhone để kiểm bàn phím — kiểm tra máy rồi bấm Chạy lại "
                                    "(hoặc tắt «Kiểm tra bàn phím» của kịch bản nhận đơn nếu chắc chắn máy đang gõ tiếng Anh)")
                    status("Chưa đọc được chữ gõ thử để kiểm bàn phím — thử lại")
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                kb_checked = True
                if not ok:
                    return halt("bàn phím iPhone đang ở bộ gõ tiếng Việt (Telex/VNI) nên chữ gõ vào bị biến đổi — "
                                "trên iPhone vào Cài đặt → Cài đặt chung → Bàn phím → Bàn phím, thêm «English» và xoá «Tiếng Việt», rồi bấm Chạy lại")

            # --- game phải đang ở trạng thái CHƯA đăng nhập thì mới được nhận đơn ---
            if not clean and hold_rec is None:
                if not relog():                     # kịch bản đổi tài khoản ở bước Đăng nhập: không có gì để kiểm (xem _ensure_logged_out)
                    status("Kiểm tra game đã đăng xuất chưa…")
                try:
                    # máy mang trạng thái chờ kiểm tra («Chạy lại» máy đang giữ), hoặc sổ đơn còn dở (tool bị tắt giữa lúc đăng nhập / mua) —
                    # game có thể còn ở tài khoản của khách: không tự bấm «luật luôn bật»
                    try:
                        jst = self.journal.get(name) if self.journal else None
                    except Exception:
                        jst = {"phase": "claimed"}          # không đọc được sổ → coi như còn đơn dở
                    unsure = lost or cleaned or bool(w.get("carry_hold")) or bool(jst and jst.get("phase") in ("claimed", "purchasing"))
                    state = self._ensure_logged_out(nav, steps, pool, api["login_wait"], say, abort.is_set, allow_rules=not unsure,
                                                    **({"look": lambda: jobflow.apple_box(nav, steps)} if lost else {}))
                except stepexec.Aborted:
                    break
                except Exception as e:
                    probe_errors += 1
                    if probe_errors >= 3:
                        return halt("không kiểm tra được trạng thái đăng nhập của game (%s)" % e, hold=True)
                    status("Chưa kiểm tra được trạng thái game (%s) — thử lại" % e)
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                probe_errors = 0
                if state.startswith(self.APPLE_BOX):
                    return halt(no_tap % state[len(self.APPLE_BOX):], hold=True)
                if state == "in":
                    return halt("game vẫn đang đăng nhập một tài khoản và tool không đăng xuất được — "
                                "đăng xuất tay trong game rồi bấm Chạy lại", hold=True)
                if state != "out":
                    return halt("không nhận ra màn hình game (không thấy chữ của luật «Màn hình CHƯA đăng nhập» "
                                "lẫn «Đăng nhập THÀNH CÔNG») — kiểm tra game và luật của pool rồi bấm Chạy lại", hold=True)
                if lost:
                    # kịch bản này không có gì để kiểm → dọn như lúc web chốt đơn (dấu «chưa rõ» còn trên đĩa tới khi dọn sạch, khỏi cần _mark_cleaning); kịch bản có
                    # đăng xuất: _ensure_logged_out vừa thấy game chưa đăng nhập
                    dirty = self._clean_held(nav, steps, say, status) if relog() else ""
                    if dirty:
                        return halt("%s; kiểm tra máy rồi bấm Chạy lại" % dirty, hold=True)
                    if not known("web nạp không còn giao đơn nào cho máy, game đã sẵn sàng cho khách mới"):
                        continue
                try:
                    self._end_review(name)                  # đơn đối soát cũ: người bấm «Chạy lại» và máy qua được bước kiểm → thôi chờ web cho đơn đó
                except Exception as e:
                    blocked("ghi sổ", "không ghi được sổ đơn của tool (%s)" % store.err_text(e), "failed")
                    continue
                w["human"], cleaned = None, False
                clean, alone = True, False
                # đã THẤY game ở trạng thái chưa đăng nhập → trạng thái giữ cũ (nếu có) hết hiệu lực. Kịch bản đổi tài khoản ở bước Đăng nhập
                # (eFootball) thì không có gì để thấy: «Chạy lại» là lời xác nhận của người vận hành, trạng thái giữ hết hiệu lực ngay tại đây.
                w["carry_hold"] = None
                if stop.is_set():
                    break

            # --- board ESP32 còn khoẻ không? (LÚC RẢNH — reset giữa đơn sẽ làm rớt BLE) ---
            if time.time() - board_checked > self.BOARD_CHECK_EVERY and hold_rec is None:
                board_checked = time.time()
                board_ok, board_why = self._board_check(nav, say)
                if not board_ok:
                    board_checked = 0.0                        # lần sau kiểm lại ngay
                    board_errors += 1
                    if board_errors >= 3:
                        return halt("%s — kiểm tra cáp USB / nguồn của board rồi bấm Chạy lại" % board_why)
                    status("%s — thử lại" % board_why)
                    stop.wait(self.NOT_READY_WAIT)
                    continue
                board_errors = 0
                if stop.is_set():
                    break

            # --- máy trống → xin việc (bấm «Tạm dừng» trong lúc đang kiểm tra ở trên thì KHÔNG xin nữa: quay lại đầu vòng để tạm dừng) ---
            if w["pause"].is_set():
                continue
            # Cổng USB đang chập chờn → chưa xin đơn MỚI (đơn treo của máy vẫn nhận lại). Handle đã chết không tự sống lại, mà máy vừa qua bước kiểm ở trên → cổng
            # sống liền từ lần nối lại cuối. Vòng vẫn quay theo nhịp chờ đơn: rớt nữa thì thấy, nối lại, tính lại từ đầu.
            if w.get("shaky") and hold_rec is None:
                if time.monotonic() - w["port_back"][-1] < self.FLAP_CALM:
                    status("Chờ — %s: ngừng nhận đơn mới tới khi cổng ổn định liền %d phút" % (w["shaky"], self.FLAP_CALM // 60))
                    stop.wait(self.POLL_IDLE)
                    continue
                w["shaky"], w["port_back"] = None, []
                say("Cổng USB của board ESP32 đã ổn định liền %d phút — nhận đơn tiếp" % (self.FLAP_CALM // 60), "ok")
            # VÍ: đọc MỘT lần ở đây, TRƯỚC khi xin đơn (tài khoản Apple + số gửi kèm lời xin + số hiện nhật ký) — sau khi nhận đơn không đọc lại để quyết
            # định gì nữa. Đọc hỏng → không xin đơn; KHÔNG BAO GIỜ thay bằng «máy không có ví» (web sẽ giao đơn mà không kiểm tiền).
            try:
                w["wallet"] = self._wallet_read(name)
            except Exception as e:
                w.pop("wallet", None)
                blocked("ví", "không đọc được ví của máy (%s)" % store.err_text(e), "wallet")
                continue
            waits.pop("ví", None)
            # bước mua cần {{apple.*}} (gõ mật khẩu Apple ID vào bảng mua) mà ví của máy chưa lưu → KHÔNG xin đơn (nhận đơn rồi mới thấy
            # thiếu thì đơn của khách hỏng); báo admin một lần
            need = sorted({k for k in stepexec.PLACEHOLDER.findall(json.dumps((steps.get("purchase") or []) + (steps.get("after") or []), ensure_ascii=False))
                           if k.startswith("apple.")})
            have = w["wallet"]["apple"]
            miss = [k for k in need if not have.get(k.split(".", 1)[1])]
            if miss and hold_rec is None:
                why = "bước mua cần %s nhưng ví của máy chưa lưu — khai ở trang «Ví & Apple» của tool" % ", ".join("{{%s}}" % k for k in miss)
                status("Chờ — " + why)
                if w.get("apple_missing") != tuple(miss):
                    w["apple_missing"] = tuple(miss)
                    say("Không nhận đơn: " + why, "warn")
                    self._alert(name, "wallet", why, w)
                stop.wait(self.NOT_READY_WAIT)
                continue
            w["apple_missing"] = None
            # đang khởi động lại phần nhận iPhone DÙNG CHUNG (máy khác mất iPhone khỏi USB — _usb_heal) → chưa xin đơn; ngược lại đánh dấu
            # «đang vào đơn» từ lúc xin đơn (cùng khoá với _usb_heal: không bao giờ vừa gỡ vừa nhận đơn). Không có đơn → bỏ dấu ngay.
            with self.lock:
                healing = self.usb_healing
                if not healing:
                    w["in_order"] = True
            if healing:
                status("Chờ — đang khởi động lại phần nhận iPhone của «Apple Devices» (máy khác mất iPhone khỏi USB)")
                stop.wait(self.NOT_READY_WAIT)
                continue
            try:
                r = gw.claim(name, pool_code, w["wallet"]["claim"])           # ví của máy (tool quản lý): gateway chỉ giao đơn vừa túi
            except GatewayError as e:
                with self.lock:
                    w["in_order"] = False
                if e.status == 401:
                    return halt(e.vi())
                self._claim_error(name, e, w, say, status)
                stop.wait(self.NOT_READY_WAIT)
                continue
            w["owned_elsewhere"] = False
            if r.get("paused") or not r.get("job"):
                with self.lock:
                    w["in_order"] = False
            if r.get("paused"):
                status("Pool đang tạm dừng trên web nạp")
                stop.wait(self.NOT_READY_WAIT)
                continue
            job = r.get("job")
            if not job and hold_rec is not None:
                # máy giữ đơn treo mà web không trả lại job (vd «update_required») — không nhận gì, hỏi lại sau (sổ đơn vẫn «holding»)
                status("%s — web nạp chưa trả lại đơn %s đang treo%s" % (jobflow.HOLD_WAITING, hold_rec.get("ref") or hold_rec.get("job"),
                                                                         (": " + str(r.get("update_required"))[:200]) if r.get("update_required") else ""))
                stop.wait(self.NOT_READY_WAIT)
                continue
            if not job:
                self._no_job(name, r, w, say, status)
                stop.wait(self.POLL_IDLE)
                continue
            if hold_rec is not None and str(job.get("id")) != str(hold_rec.get("job")):
                # Job treo vừa kết thúc trên web giữa lúc hỏi và lúc xin việc → web giao đơn MỚI trong khi game còn ở tài khoản của khách cũ:
                # đăng xuất TRƯỚC (bước kết thúc); không được thì KHÔNG làm đơn mới — báo «thất bại» (chắc chắn chưa đụng gì của đơn đó).
                #   (dấu «đang dọn» nằm trong sổ trước lệnh dọn đầu tiên; dọn xong mới bỏ đơn treo)
                old, stop_text, saved = hold_rec.get("ref") or hold_rec.get("job"), "", True
                try:
                    self._mark_cleaning(name, hold_rec)
                except Exception:
                    saved = False
                if saved:
                    dirty = self._clean_held(nav, steps, say, status)
                    if hold_rec.get("halt") or dirty:
                        stop_text = "đơn treo %s đã kết thúc; %s — kiểm tra máy rồi bấm Chạy lại" % (old, hold_rec.get("halt") or dirty)
                    saved = self._held_gone(name, w, hold_rec, "web giao đơn mới — đơn treo đã kết thúc", say, stop=stop_text)
                if not saved:
                    return halt("đơn treo %s đã kết thúc trên web nhưng không ghi được sổ đơn «%s» — chưa làm gì cho đơn mới; kiểm tra tệp đó rồi bấm Chạy lại"
                                % (old, self._book()), hold=True)
                if stop_text:
                    return turn_down(job, "Máy phải dừng sau đơn treo trước (%s)" % (hold_rec.get("halt") or "chưa đăng xuất được tài khoản"), stop_text)
                hold_rec = None
            w["wallet_short"] = None
            wl = job.get("wallet") if isinstance(job.get("wallet"), dict) else None
            if wl:
                import notify, wallets
                mine = w["wallet"]["view"]
                acc = wallets.mask(mine["apple_account"]) if mine else "?"
                say("Đơn %s — thanh toán bằng tài khoản Apple %s (%s), chi phí %s, ví còn %s" % (
                    job.get("ref") or job.get("id"), acc, wl.get("currency") or "?", notify.money(wl.get("cost"), wl.get("currency")) if "cost" in wl else "?",
                    notify.money(mine["available"], wl.get("currency")) if mine else "?"))

            clean = False         # sắp đụng vào game → phải kiểm lại trước đơn sau
            # tính năng của web nạp (FARM-TOOL.md §4.1) theo ĐÚNG phản hồi đã giao đơn này: «pause» / «run» / «login_refused» — không có
            # (web bản cũ) thì đơn chạy y như trước
            outcome = self._handle_job(name, w, gw, nav, job, bool(r.get("resumed")), pool, steps, opts, abort, say, status,
                                       features=features_of(r))
            w["job_id"] = w["job_ref"] = None
            if getattr(outcome, "rejoin", False) and not (stop.is_set() or abort.is_set()):
                # web trả 409 `holding` cho lời báo kết quả: job vẫn TREO → KHÔNG chạy bước kết thúc, nhận lại job treo ở vòng sau (_held_check)
                continue
            if not outcome.held and not outcome.unlogged:         # (sổ không ghi được → máy dừng giữ: không quên đơn treo còn trong bộ nhớ)
                w["login_hold"] = w["hold_mem"] = None
            if outcome.result:
                tally(job, outcome)
            elif outcome.paused:
                # web đã nhận tạm dừng CHỜ KHÁCH: không phải lỗi máy (không tính vào MAX_FAULTS), máy làm bước kết thúc đơn rồi nhận đơn khác
                w["last_ok"] = None
                w["last_msg"] = "%s: %s (%s)" % (job.get("ref") or job["id"], PAUSED_LABEL, jobflow.WAIT_LABEL.get(outcome.paused, outcome.paused))
            elif outcome.stale:
                # job đã sang lần chạy khác (khách cho chạy lại): lần chạy của máy này bỏ — không phải kết quả cuối
                w["last_ok"] = None
                w["last_msg"] = "%s: %s" % (job.get("ref") or job["id"], STALE_LABEL)
            elif outcome.unsure:
                w["last_ok"] = None
                w["last_msg"] = "%s: %s" % (job.get("ref") or job["id"], UNSURE_LABEL)
            elif outcome.unlogged:
                # kết quả chưa ghi sổ, chưa gửi (máy dừng giữ ngay dưới) — không để «kết quả gần nhất» còn mang chữ của đơn trước
                w["last_ok"] = False
                w["last_msg"] = "%s: %s" % (job.get("ref") or job["id"], UNLOGGED_LABEL)
            elif outcome.held:
                w["last_ok"] = None
                w["last_msg"] = "%s: %s" % (job.get("ref") or job["id"], HELD_LABEL)
            elif outcome.ended:
                w["last_ok"] = None
                w["last_msg"] = "%s: %s (%s)" % (job.get("ref") or job["id"], HOLD_ENDED_LABEL, outcome.ended)
            w["iter"] += 1

            if outcome.held:
                # Đơn TREO «kẹt sau đăng nhập» mà người vận hành bấm Dừng: KHÔNG đăng xuất, không báo kết quả — job vẫn treo trên web, sổ đơn vẫn
                # «holding». Máy GIỮ (AI / dòng lệnh / kịch bản khác không điều khiển được — game ở tài khoản của khách). Không báo admin từ tool:
                # web đã nhắc quản trị qua Telegram cho mỗi đơn treo. «Chạy lại» kịch bản nhận đơn → nhận lại job treo, tiếp tục chờ lệnh.
                text = ("đơn %s đang TREO «kẹt sau đăng nhập» (bước «%s») chờ quản trị — máy dừng, giữ tài khoản khách; bấm Chạy lại kịch bản "
                        "nhận đơn để máy tiếp tục chờ lệnh" % (job.get("ref") or job["id"], outcome.held))
                status("DỪNG: " + text)
                w["hold"], w["human"] = text, None
                if isinstance(w.get("login_hold"), dict):
                    w["login_hold"] = dict(w["login_hold"], can_resume=False)
                say("Máy dừng: " + text, "warn")
                return

            # Đơn cần đối soát: DỪNG và giữ nguyên màn hình cho người kiểm tra (không tự đăng xuất).
            # Lần «Chạy lại» sau đó sẽ tự đăng xuất + kiểm game sạch trước khi nhận đơn mới (kịch bản đổi tài khoản ở bước Đăng nhập thì
            # không có gì để đăng xuất: nhận đơn tiếp ngay, đơn sau tự sang tài khoản của khách mới).
            if outcome.result == "review":
                return review_halt(job, outcome)
            dirty = ""
            if outcome.ended and not abort.is_set():
                # quản trị vừa chốt đơn đang TREO: dọn máy (kể cả đơn treo vì lỗi của MÁY — Apple ID không trả được… — dọn xong thì DỪNG ngay dưới)
                # Sổ vẫn ghi đơn treo + dấu «đang dọn» (_do_job) cho tới khi dọn sạch; dọn hỏng → bản ghi đó ở lại, mở lại app máy vẫn giữ.
                ref = job.get("ref") or job["id"]
                dirty = self._clean_held(nav, steps, say, status)
                stop_text = "%s — kiểm tra máy rồi bấm Chạy lại" % outcome.message if outcome.halt else ""
                if not dirty and not self._held_gone(name, w, {"job": job["id"], "ref": ref, "run": run_of(job.get("run"))}, outcome.ended, say, stop=stop_text, told=True):
                    dirty = "không ghi được sổ đơn «%s»" % self._book()
            if outcome.halt:
                return halt("%s%s — kiểm tra máy rồi bấm Chạy lại" % (outcome.message, "; " + dirty if dirty else ""), hold=True)
            if dirty:
                return halt("đơn %s đã được quản trị xử lý trên web nhưng %s; kiểm tra rồi bấm Chạy lại" % (job.get("ref") or job["id"], dirty), hold=True)
            if outcome.setup:
                # Bước chốt trước khi gõ tài khoản hỏng: trang hiện ra mà không nhận ra form đăng nhập (khác kịch bản) — đơn sau nhiều khả năng hỏng y
                # như vậy → dừng NGAY ở đơn đầu. Chưa gõ gì của khách nên KHÔNG giữ máy chờ đối soát (giữ thì các nút của máy bị khoá —
                # gui._customer_hold). Không nhắc «Setup»: Setup không đổi được trang đăng nhập mở từ game. («khác
                # kịch bản» đã nằm trong lời của đơn — jobflow._login.)
                return halt("đơn %s: %s — xem ảnh lỗi / màn hình máy rồi bấm Chạy lại" % (job.get("ref") or job["id"], outcome.message))
            if abort.is_set():
                if outcome.session != "none":
                    # «Dừng ngay» giữa đơn: không chạy bước đăng xuất, nên game có thể CÒN ĐĂNG NHẬP tài khoản của khách → giữ máy cho người kiểm tra
                    return halt(("dừng ngay giữa đơn %s — game có thể đang ở tài khoản của khách; kiểm tra rồi bấm Chạy lại (đơn sau tự đổi tài khoản ở bước Đăng nhập)"
                                 if relog() else
                                 "dừng ngay giữa đơn %s — game có thể còn đăng nhập tài khoản của khách; kiểm tra / đăng xuất rồi bấm Chạy lại")
                                % (job.get("ref") or job["id"]), hold=True)
                break
            # đưa máy về trạng thái sạch cho đơn sau (đăng xuất…)
            if not outcome.ended and not self._finish(nav, steps, say, status, strict=outcome.session != "none"):
                return halt("bước kết thúc đơn%s bị lỗi — kiểm tra máy rồi bấm Chạy lại" % ("" if relog() else " (đăng xuất)"), hold=True)
            # Bộ đếm đơn lỗi LIÊN TIẾP: lỗi máy → +1; đơn có kết quả bình thường → về 0. Tạm dừng chờ khách / lần chạy bị bỏ vì «stale_run» không
            # phải bằng chứng máy đã ổn lại → giữ NGUYÊN bộ đếm (không xoá các lỗi máy trước đó). Lần chạy bỏ mà mang lỗi máy (kết quả «thất bại
            # do lỗi máy» bị đổi thành «stale» ở _do_job) vẫn tính là lỗi máy.
            # Đơn treo «kẹt sau đăng nhập» mà quản trị đã xử lý trên web (ended): không phải lỗi máy mà cũng không chứng minh máy đã ổn → giữ
            # NGUYÊN bộ đếm (treo không tính vào «lỗi liên tiếp»).
            if outcome.fault:
                faults += 1
            elif not (outcome.paused or outcome.stale or outcome.ended):
                faults = 0
            if faults >= self.MAX_FAULTS:
                return halt("%d đơn liên tiếp lỗi do máy/tool — kiểm tra máy và cấu hình bước" % faults, hold=True)

        if self._broken(name):
            # ra khỏi vòng (kể cả vì người vận hành bấm Dừng) mà sổ vừa hỏng trong đơn của máy này → vẫn phải DỪNG GIỮ chờ đối soát, không «đã dừng»
            return halt("%s — xong rồi bấm Chạy lại" % self._broken(name), hold=True)
        if clean and self._unsure_hold(name):                # bấm Dừng đúng lúc máy khác vừa cất sổ: máy này đang chờ đơn, tự biết là không giữ gì
            try:
                self._clear_unsure(name)
            except store.DataError as e:
                say("Chưa ghi được dấu máy đã rõ (%s) — máy hiện «chưa rõ», bấm «Đã kiểm tra xong»" % store.err_text(e), "warn")
        status("đã dừng")
        say("Đã dừng nhận đơn")

    # ---------- «kẹt sau đăng nhập — treo chờ quản trị» (FARM-TOOL.md §4.3) ----------
    def _held_record(self, name, book=None):
        """Bản ghi đơn TREO của máy: trong sổ đơn (phase «holding»), hoặc trong BỘ NHỚ khi sổ không ghi được (w["hold_mem"]); None nếu không có. Luôn
        có job / ref / run. BA trạng thái: có / không / KHÔNG BIẾT — sổ không đọc được mà bộ nhớ cũng không có → ném store.DataError (bên gọi coi như
        đang giữ), không bao giờ trả None."""
        mem = (self.workers.get(name) or {}).get("hold_mem")
        if self.journal is None or hasattr(self.journal, "_read"):
            d, err, _ = book or self._journal_all()
            st = d.get(name) if d is not None else None
        else:
            st, err = self.journal.get(name), None
        if err is not None:
            if mem:
                return dict(mem)
            raise err if isinstance(err, store.DataError) else store.DataBusy("Không đọc được sổ đơn (%s)" % store.err_text(err))
        if not (isinstance(st, dict) and st.get("phase") == "holding" and st.get("job")):
            return dict(mem) if mem else None
        if mem and str(mem.get("job")) == str(st.get("job")):
            return dict(mem)                         # bộ nhớ luôn mới bằng hoặc hơn sổ
        return self._held_of(st)

    @staticmethod
    def _held_of(st):
        """Mục «holding» của sổ đơn → bản ghi treo (None nếu không phải)."""
        if not (isinstance(st, dict) and st.get("job")):
            return None
        h = dict(st.get("hold")) if isinstance(st.get("hold"), dict) else {}
        h.update(job=str(st.get("job")), ref=str(h.get("ref") or st.get("ref") or st.get("job")), run=st.get("run"))
        return h

    HOLD_SAVE_TRIES = 4           # ghi bản ghi treo vào sổ đơn: số lần thử (nghỉ 0,2 giây)

    def _save_hold(self, name, w, jid, ref, run, rec) -> str:
        """Ghi / xoá (None) bản ghi treo ở sổ đơn. KHÔNG bao giờ ném lỗi: web đã nhận treo thì sổ không ghi được cũng không được biến thành «thất bại»
        → vẫn giữ treo trong bộ nhớ (w["hold_mem"]), trả lời báo cho người vận hành + admin MỘT lần ("" = không có gì để báo). Tắt app lúc đó: web vẫn treo job, claim trả lại kèm `hold`."""
        j, err = self.journal, None
        if not j:
            return ""
        for k in range(self.HOLD_SAVE_TRIES):
            if k:
                time.sleep(0.2)
            try:
                try:
                    phase = (j.get(name) or {}).get("phase")
                except store.DataCorrupt:
                    phase = None                     # sổ hỏng: j.set bên dưới cất nó đi rồi ghi sổ mới (web / JobFlow chắc đơn này chưa chạm bước mua)
                if phase != "purchasing":
                    if rec is None:
                        j.set(name, job=jid, ref=ref, run=run, phase="claimed", hold=None)
                    else:
                        j.set(name, job=jid, ref=ref, run=run, phase="holding", outcome=None, delivered=False, hold=rec, human=None)
                w["hold_unsaved"] = False
                return ""
            except Exception as e:
                err = e
        if rec is not None and not w.get("hold_unsaved"):
            w["hold_unsaved"] = True
            return ("đơn %s đang TREO nhưng KHÔNG ghi được sổ đơn của tool (%s) — máy vẫn giữ đơn treo trong bộ nhớ; ĐỪNG tắt app, kiểm tra tệp sổ đơn "
                   "(đang bị chương trình khác mở / hết chỗ / thiếu quyền)" % (ref, err.__class__.__name__))
        return ""

    def _mark_cleaning(self, name, rec, review=False):
        """Ghi vào sổ «máy đang tự dọn» (`human` = CLEANING) TRƯỚC lệnh dọn đầu tiên, ở MỌI đường dọn: app tắt / dọn hỏng / còn hộp Apple giữa chừng thì máy vẫn giữ sau khi
        mở lại app, kịch bản thường không chạy đè được; chỉ _held_gone (dọn sạch) bỏ dấu. Đơn treo: ghi đủ bản ghi (sổ có thể mới chỉ có trong bộ nhớ). Không ghi được → ném. False = mục của đơn đối soát không còn trong sổ
        (sổ vừa bị máy khác cất vì hỏng): chưa có dấu nào → chưa được dọn."""
        if not self.journal:
            return True
        if review:
            return self.journal.set_same(name, *self._key(rec), human=self.CLEANING)
        else:
            self.journal.set(name, job=str(rec["job"]), ref=str(rec.get("ref") or rec["job"]), run=rec.get("run"), phase="holding", outcome=None, delivered=False, hold=dict(rec),
                             human=self.CLEANING)

    def _clean_held(self, nav, steps, say, status) -> str:
        """Dọn máy đang giữ đơn khách SAU KHI web đã chốt đơn đó: bước kết thúc của kịch bản (đăng xuất / về màn hình chính) → tắt / mở lại game (jobflow.fresh_game).
        "" = sạch; hoặc vì sao chưa (chỉ người gỡ được). Hộp của Apple / App Store không bao giờ được bấm (đơn 84: Apple báo mua xong mà hộp còn mở): nhìn TRƯỚC lệnh đầu tiên,
        bỏ các bước bấm «còn hộp thì đóng» khi đằng nào cũng tắt hẳn game (jobflow.blind_taps_off — hộp tiếng Nhật bộ đọc có thể chỉ đọc ra chữ «OK»), và nhìn lại khi đã
        dọn xong. Bên gọi ghi _mark_cleaning trước."""
        no_tap = "%s — tool không bấm hộp nào của Apple, xử lý tay trên máy"
        box = jobflow.apple_box(nav, steps)
        if box:
            return no_tap % box
        fresh = jobflow.fresh_game(steps)
        if fresh:
            steps = dict(steps, finish=jobflow.blind_taps_off(steps.get("finish")))
        if not self._finish(nav, steps, say, status, strict=True):
            return "bước kết thúc đơn bị lỗi — game có thể còn ở tài khoản của khách"
        if fresh:
            if status:
                status("Đang tắt / mở lại game")
            try:
                ok, why, _, _ = stepexec.run_steps(nav, fresh, {})
            except Exception as e:
                ok, why = False, store.err_text(e)
            if not ok:
                say("Không tắt / mở lại được game: %s" % why, "bad")
                return "không tắt / mở lại được game"
        box = jobflow.apple_box(nav, steps, home=bool(fresh))          # (fresh_game kết thúc ở màn hình chính)
        return no_tap % box if box else ""

    def _held_check(self, name, w, gw, nav, steps, rec, say, status, review=False):
        """Máy có đơn TREO trong sổ (Chạy lại / mở lại app giữa lúc treo): hỏi web trạng thái job TRƯỚC khi xin việc. Trả "claim" (job vẫn
        giao cho máy ở đúng lần chạy đó → xin việc để nhận lại nó) | "done" (job đã kết thúc trên web → đã dọn máy + ghi sổ) | "wait"
        (không hỏi được web — thử lại, không đụng máy) | "unready" (đã kết thúc trên web nhưng máy chưa sẵn sàng để dọn: chưa chạm gì) | lời dừng máy (dọn lỗi).
        `review`: đơn chờ ĐỐI SOÁT (chỉ khi máy tự gỡ — watch_once): kết thúc = web đã chốt (WEB_SETTLED); chưa thì trả "claim" (bên gọi không xin việc)."""
        jid, ref = rec["job"], rec.get("ref") or rec["job"]
        w["job_id"], w["job_ref"] = jid, ref             # nhịp tim: máy BẬN với job này (job treo trong `active`)
        try:
            cur = call_retry(lambda: gw.job(jid), tries=2)
        except GatewayError as e:
            if e.kind == "gone" and not w.get("auto"):
                cur = None
            else:                                        # (tự gỡ: «gone» không phải lời «đã chốt» — xem WEB_SETTLED)
                status("%s — đơn %s; chưa hỏi được web nạp (%s), thử lại" % ("Chờ web chốt đơn đối soát" if review else jobflow.HOLD_WAITING, ref, e.vi()))
                return "wait"
        if cur is not None and not self._same_job(cur, jid):
            status("%s — đơn %s; %s" % ("Chờ web chốt đơn đối soát" if review else jobflow.HOLD_WAITING, ref, self.OTHER_JOB))
            if w.get("other_job") != str(jid):               # (một lần cho mỗi đơn)
                w["other_job"] = str(jid)
                say("Đơn %s: %s" % (ref, self.OTHER_JOB), "warn")
            return "wait"
        st = str((cur or {}).get("status") or "") if cur is not None else "gone"
        same = cur is not None and (run_of(cur.get("run")) or 1) == (run_of(rec.get("run")) or 1)
        if review and not (same and st in self.WEB_SETTLED):
            return "claim"
        if same and st not in jobflow.JobFlow.JOB_ENDED:
            status("%s — nhận lại đơn %s đang treo" % (jobflow.HOLD_WAITING, ref))
            return "claim"
        if w.get("auto") and not (same and st in self.WEB_SETTLED):
            return "đơn %s: web nạp vừa nói đã chốt, hỏi lại thì là trạng thái «%s» — tool chưa dọn gì; kiểm tra đơn trên web rồi bấm Chạy lại" % (ref, st[:40] or "?")
        note = ""
        if review:
            try:
                e = self.journal.get(name) or {}
            except store.DataError:
                return "wait"                            # sổ vừa bị giữ / hỏng: chưa chạm gì, vòng sau đọc lại
            stop = self._paid_conflict(e, st)            # (bộ theo dõi đã xét rồi; web vừa đổi lời giữa hai lần hỏi thì vẫn không tự nhận khách kế)
            if stop:
                return "đơn %s: %s" % (ref, stop)
            if st == "failed" and str(jid) in [str(x) for x in e.get("touched") or []]:
                note = "Đơn %s: %s, web chốt CHƯA nạp — máy vẫn dọn rồi nhận đơn tiếp" % (ref, self._paid_proof(e) or "tool đã tới bước mua mà không rõ kết quả")
        try:
            problem = jobflow.preflight(nav)
        except Exception as e:
            problem = store.err_text(e)
        if problem:                                      # board / Bluetooth / chụp màn hỏng: dọn dở dang còn tệ hơn chưa dọn → chờ máy sẵn sàng
            return "unready"
        if note:                                         # (sau preflight: máy chưa sẵn sàng thì vòng sau quay lại đây, đừng ghi lặp)
            say(note, "warn")
        say("Đơn %s (sổ đơn ghi %s) đã kết thúc trên web (%s) — chạy bước kết thúc (đăng xuất tài khoản khách) rồi mới nhận đơn mới"
            % (ref, "chờ đối soát" if review else "đang TREO", st or "?"), "warn")
        try:
            if self._mark_cleaning(name, rec, review) is False:
                return "wait"                            # đầu vòng sau xét lại theo sổ mới (máy thành «chưa rõ» → dừng)
        except Exception as e:
            return "đơn %s đã kết thúc trên web nhưng không ghi được sổ đơn «%s» (%s) — tool chưa dọn gì; kiểm tra tệp đó rồi bấm Chạy lại" % (ref, self._book(), store.err_text(e))
        dirty = self._clean_held(nav, steps, say, status)
        if dirty:
            w["job_id"] = w["job_ref"] = None
            return "đơn %s đã được quản trị xử lý trên web nhưng %s; kiểm tra rồi bấm Chạy lại" % (ref, dirty)
        stop = "đơn %s (đang %s) đã được quản trị xử lý trên web; máy DỪNG vì lỗi của máy: %s — sửa xong rồi bấm Chạy lại" % (
            ref, "chờ đối soát" if review else "treo", rec["halt"]) if rec.get("halt") else ""
        if not self._held_gone(name, w, rec, st or "gone", say, review, stop=stop):
            return "đơn %s %s đã kết thúc trên web nhưng không ghi được sổ đơn «%s» — kiểm tra tệp đó rồi bấm Chạy lại" % ("đối soát" if review else "treo", ref, self._book())
        return stop or "done"

    def _held_gone(self, name, w, rec, st, say, review=False, stop="", told=False) -> bool:
        """Đơn TREO trong sổ đã kết thúc trên web VÀ máy đã dọn xong: ghi sổ «finished» (không kết quả để báo), bỏ đơn treo khỏi app. False = sổ không ghi được: KHÔNG
        quên đơn treo (sổ + bộ nhớ giữ nguyên) — bên gọi dừng giữ máy, lần chạy sau hỏi lại web. `review`: đơn chờ đối soát — kết quả «đối soát» trong sổ giữ nguyên,
        chỉ thôi chờ web. `stop`: máy vẫn phải dừng chờ người (lỗi của máy…) → ghi CÙNG lần ghi đó (bản ghi `settled`): mở lại app máy vẫn giữ. `told`: đã ghi lịch sử đơn."""
        ref = rec.get("ref") or rec.get("job")
        out = Outcome(None, "Đơn %s đã kết thúc trên web (%s) — không báo kết quả" % ("chờ đối soát" if review else "treo «kẹt sau đăng nhập»", st), session="in", ended=str(st)[:40])
        if self.journal:
            still = {"web_wait": None, "human": None}
            if stop:
                still = {"web_wait": self._review_wait(w, rec.get("job"), ref, rec.get("run"), settled=True), "human": store.no_paths(stop)}
            try:
                if review:
                    self.journal.set_same(name, *self._key(rec), **still)
                else:
                    self.journal.set(name, job=rec.get("job"), ref=ref, run=rec.get("run"), phase="finished", outcome=out.to_dict(), delivered=True, hold=None, **still)
            except Exception as e:
                say("Đơn %s %s đã kết thúc trên web nhưng không ghi được sổ đơn (%s)" % ("đối soát" if review else "treo", ref, store.err_text(e)), "bad")
                w["job_id"] = w["job_ref"] = None
                return False
            if not told:
                self.journal.record(device=name, job=rec.get("job"), ref=ref, run=rec.get("run"), **out.to_dict())
        w["job_id"] = w["job_ref"] = None
        w["login_hold"] = w["hold_mem"] = None
        w["last_ok"], w["last_msg"] = None, "%s: %s (%s)" % (ref, HOLD_ENDED_LABEL, st)
        return True

    def _hold_view(self, rec, running=True):
        """Đơn treo cho app (_snap «login_hold»): nhãn bước của kịch bản + lời máy — không chữ màn hình / dữ liệu khách."""
        if not isinstance(rec, dict):
            return None
        return {"job": rec.get("job"), "ref": rec.get("ref"), "step": rec.get("step"), "steps": list(rec.get("steps") or []),
                "since": rec.get("since"), "message": rec.get("message"), "state": rec.get("state"),
                "manual": bool(rec.get("manual")), "remote": rec.get("remote") or "", "app": bool(rec.get("app")),
                "can_resume": bool(running and rec.get("state") == "waiting")}

    APPLE_BOX = "hộp Apple: "     # đầu lời trả của _ensure_logged_out khi `look` thấy hộp của Apple

    def _ensure_logged_out(self, nav, steps, pool, wait, say, abort=None, allow_rules=True, look=None) -> str:
        """Game đã sẵn sàng cho đơn kế tiếp chưa: "out" | "in" | "unknown".
        Kịch bản đăng nhập kiểu «đổi tài khoản bằng Data Transfer» (eFootball — game không có nút đăng xuất): KHÔNG có gì để kiểm. Game
        đang ở tài khoản nào cũng được: bước Đăng nhập của đơn kế tiếp tự bấm Data Transfer rồi đăng nhập tài khoản của khách mới (điểm
        chặn trước lúc gõ tài khoản và luật «đăng nhập thành công» sau đó vẫn do jobflow giữ). Trả "out" luôn, không chạm vào máy — chỉ
        cần máy rảnh là nhận đơn. KỂ CẢ khi máy mang trạng thái chờ kiểm tra / sổ đơn còn dở (`allow_rules=False`): trả "unknown" ở đó
        thì «Chạy lại» không bao giờ nhận đơn lại được (máy giữ mãi), còn tool bị tắt giữa lúc đăng nhập thì kẹt hẳn (sổ đơn chỉ đổi
        khi làm đơn, «Đã kiểm tra xong» không gỡ được).
        Kịch bản cũ (không có Data Transfer): mở game → đọc màn hình; còn đăng nhập / màn hình lạ thì chạy «Kết thúc đơn» rồi dò lại.
        `look`: (máy «chưa rõ») () → lời khi còn hộp Apple — hỏi ngay trước và sau các bước kết thúc (chúng có thể bấm «OK»); có hộp → APPLE_BOX + lời, không bấm."""
        rules = pool.get("rules") or []
        if jobflow.switch_login(steps.get("login") or []) is not None:
            return "out"
        state = jobflow.session_probe(nav, steps, rules, wait, abort, allow_rules=allow_rules)
        if state == "out":
            return state
        box = look() if look else ""
        if box:
            return self.APPLE_BOX + box
        say("Game %s → chạy các bước kết thúc đơn (đăng xuất) rồi kiểm lại"
            % ("còn đang đăng nhập một tài khoản" if state == "in" else "đang ở màn hình lạ"))
        try:
            stepexec.watch_phase(nav, jobflow.PHASE_LABEL["finish"], len(steps.get("finish") or []))
            stepexec.run_steps(nav, steps.get("finish") or [], {}, abort)
        except stepexec.Aborted:
            raise
        except Exception as e:
            say("Bước kết thúc đơn lỗi: %s" % e, "bad")
        box = look() if look else ""
        return self.APPLE_BOX + box if box else jobflow.session_probe(nav, steps, rules, wait, abort, allow_rules=allow_rules)

    def _ensure_lang(self, nav, say, status, abort=None):
        """Trước khi nhận đơn (một lần mỗi lượt chạy): iPhone phải ĐANG HIỆN tiếng Anh — kịch bản viết bằng chữ tiếng Anh (hộp thoại của iOS,
        chữ của game); bộ đọc chữ đọc tiếng Anh đúng nhất. (Trang đăng nhập KONAMI mở từ game KHÔNG theo ngôn ngữ máy: đo thật
        2026-12-23, nó theo tài khoản vừa chuyển dữ liệu gần nhất, nhớ ở phía game — xoá dữ liệu web Safari không đổi được; bộ chạy đơn chạy cả
        trang tiếng Nhật, xem jobflow.konami_form.) Máy để tiếng khác, hoặc đã ĐẶT English mà chưa khởi động lại (iphonesetup.restart_pending) →
        tự đưa về English qua USB (iphonesetup.ensure_english: đặt ngôn ngữ, tự khởi động lại, mở lại máy) — chưa nhận đơn nào nên làm được.
        Trả (loại, lời): ("ok", None) · ("changed", None) — vừa khởi động lại máy · ("unread", lý do | None) — chưa đọc được ngôn ngữ ·
        ("halt", lý do) — không đổi được, máy dừng. Máy không có đường đọc ngôn ngữ (phiên không đi qua USB) → ("ok", None)."""
        read = getattr(nav.e, "language", None)
        if read is None:
            return "ok", None
        try:
            cur = read()
        except Exception:
            cur = ""
        if not cur:
            return "unread", None
        import iosdev
        import iphonesetup
        udid = getattr(nav.e, "udid", None)
        try:
            pending = bool(udid) and iphonesetup.restart_pending(udid)
        except store.DataError as e:
            # không đọc được dấu «đã đặt English, chưa khởi động lại» → CHƯA biết máy đang hiện tiếng gì (lockdown đọc ra «en» ngay từ lúc đặt)
            return "unread", str(e)
        except Exception:
            pending = False
        if iosdev.base_lang(cur) == "en" and not pending:
            return "ok", None
        what = "đã đặt English nhưng chưa khởi động lại" if iosdev.base_lang(cur) == "en" else "đang để ngôn ngữ «%s»" % cur
        status("iPhone %s — đổi sang English qua USB (tự khởi động lại iPhone, 1–2 phút)…" % what)
        say("iPhone %s (hộp thoại của iOS và chữ của game đi theo ngôn ngữ máy, kịch bản viết bằng chữ tiếng Anh) — đưa về English trước khi nhận đơn"
            % what, "warn")
        try:
            r = iphonesetup.ensure_english(nav, udid, abort=abort, log=say)
        except stepexec.Aborted:
            raise
        except iphonesetup.Failed as e:
            return "halt", "iPhone %s và tool chưa tự đưa về English được: %s — rồi bấm Chạy lại" % (what, e)
        except Exception as e:
            return "halt", "iPhone %s và tool chưa tự đưa về English được (%s) — bấm «Setup» ở máy này rồi Chạy lại" % (what, e)
        if not r.get("ok"):
            return "halt", "iPhone %s: %s rồi bấm Chạy lại" % (what, r.get("msg"))
        say("Đã %s" % r.get("msg"))
        return ("changed" if r.get("changed") else "ok"), None

    def _finish(self, nav, steps, say, status=None, strict=True):
        """Chạy các bước kết thúc đơn (đăng xuất…).
        strict=True : game có thể đang đăng nhập tài khoản của khách → các bước PHẢI chạy được;
                      lỗi thì trả False để máy dừng (tránh đơn sau nạp nhầm tài khoản này).
        strict=False: chắc chắn chưa ai đăng nhập (vd sai mật khẩu) → chạy được thì tốt, lỗi thì
                      chỉ về màn hình chính rồi đi tiếp."""
        fin = steps.get("finish") or []
        if not fin:
            return True
        if status:
            status("Đang kết thúc đơn" + ("" if jobflow.switch_login(steps.get("login") or []) is not None else " (đăng xuất)"))
        try:
            stepexec.watch_phase(nav, jobflow.PHASE_LABEL["finish"], len(fin))
            ok, why, idx, _ = stepexec.run_steps(nav, fin, {})
        except Exception as e:
            ok, why = False, str(e)
        if ok:
            return True
        if strict:
            say("Bước kết thúc đơn lỗi: %s" % why, "bad")
            return False
        try:
            stepexec.hid(nav, "combo gui h")         # chưa đăng nhập gì → chỉ cần về màn hình chính
        except Exception:
            pass
        return True

    def _unlogged(self, e, ref, when, result, say, why="", verb="ghi"):
        """Sổ đơn KHÔNG ghi được (tệp bị khoá / đầy đĩa / sổ hỏng mà không cất được…) `when` — giữ thứ tự «ghi sổ rồi mới gửi»: KHÔNG gửi gì
        cho web nạp (sổ không có ghi chép thì lần sau không biết đã gửi hay chưa). Máy DỪNG giữ + báo admin ĐÚNG lý do kèm tên tệp sổ —
        không phải câu chung «lỗi không mong đợi». Lịch sử / trang Theo dõi / kết quả gần nhất: «không ghi được sổ đơn — chưa gửi kết quả,
        cần đối soát» (Outcome.unlogged), KHÔNG phải «web nạp đã đóng đơn». `why`: lý do của kết quả chưa gửi (vd lý do đối soát)."""
        msg = ("không %s được sổ đơn %s — kiểm tra tệp sổ «%s» (%s). Đơn %s: kết quả «%s» CHƯA gửi web nạp — đối soát đơn này%s"
               % (verb, when, self._book(), store.err_text(e)[:120], ref, result or "không có", (" (%s)" % why) if why else ""))
        say(msg, "bad")
        return Outcome(None, msg, halt=True, unlogged=True)

    def _will_run(self, name, job, resumed, pool) -> bool:
        """_do_job có CHẠY BƯỚC lên iPhone cho job này không (đúng các nhánh ở đó): không khi job đang treo, của pool khác, hoặc web nói máy đang giữ mà
        tool không còn ghi chép (→ đối soát)."""
        if isinstance(job.get("hold"), dict) or (job.get("pool") and pool.get("code") and job["pool"] != pool["code"]):
            return False
        if not resumed or job.get("status") == "claimed":
            return True
        try:
            st = self.journal.get(name) if self.journal else None
        except Exception:
            return False
        mine = bool(st and st.get("job") == job["id"] and (run_of(st.get("run")) or 1) == (run_of(job.get("run")) or 1))
        return mine and (st.get("phase") == "claimed" or (st.get("phase") == "finished" and bool((st.get("outcome") or {}).get("pause_unsure"))))

    def _handle_job(self, name, w, gw, nav, job, resumed, pool, steps, opts, abort, say, status, features=frozenset()):
        """Làm MỘT đơn (xem _do_job) — bọc thêm việc ghi lịch sử của đơn: bắt đầu, kết quả cuối."""
        tr = self._tracker(name)
        if tr is not None:
            tr.order_begin(job, resumed)
        out = None
        try:
            out = self._do_job(name, w, gw, nav, job, resumed, pool, steps, opts, abort, say, status, features)
            return out
        finally:
            if tr is not None:
                # không có kết quả cuối: «paused» (web đã nhận tạm dừng chờ khách) / «stale» (job sang lần chạy khác) / «pause_unsure» (không
                # biết web đã nhận tạm dừng hay chưa — máy giữ) / «unlogged» (sổ đơn không ghi được → kết quả CHƯA gửi web nạp, máy giữ, cần
                # đối soát) / None (web đã đóng đơn)
                res = "error" if out is None else (out.result or ("paused" if out.paused else "stale" if out.stale
                                                                  else "pause_unsure" if out.unsure else "unlogged" if out.unlogged
                                                                  else "held" if out.held else "hold_ended" if out.ended else None))
                tr.order_end(res, (out.message if out is not None else "bộ chạy dừng giữa chừng vì lỗi"))

    def _do_job(self, name, w, gw, nav, job, resumed, pool, steps, opts, abort, say, status, features=frozenset()):
        jid = job["id"]
        ref = job.get("ref") or jid
        # lần chạy của job (web có «chờ khách»: khách cho chạy lại → run + 1); None = web bản cũ / sai dạng (không gửi gì thêm, coi như lần 1).
        # Đọc MỘT lần ở đây (run_of) rồi dùng đúng giá trị đó cho sổ đơn, lời báo kết quả và lời giao lại.
        run = run_of(job.get("run"))
        run_n = run or 1
        w["job_id"], w["job_ref"] = jid, ref
        w.setdefault("hold_req", HoldRequests())         # (start_machine đã đặt; gọi thẳng không qua bộ chạy thì chưa có)
        j = self.journal
        try:
            st = j.get(name) if j else None
        except Exception as e:
            # Sổ không đọc được ngay sau khi nhận đơn: KHÔNG coi là «sổ không có gì». Đơn đang TREO mà bộ nhớ còn giữ bản ghi của đúng đơn + lần chạy
            # này thì đi tiếp bằng bộ nhớ (vào thẳng vòng chờ lệnh, không chạm máy); còn lại: chưa chạy bước nào, không báo gì, dừng giữ — web vẫn
            # giao đơn cho máy, «Chạy lại» nhận lại đúng đơn đó.
            mem = w.get("hold_mem") or {}
            # (sổ HỎNG + job khách cho chạy lại: đi tiếp xuống touched_why bên dưới — nó đóng an toàn, báo «đối soát» kèm lý do rồi máy dừng giữ.)
            if not (resumed and str(mem.get("job")) == str(jid) and (run_of(mem.get("run")) or 1) == run_n) \
                    and not (run_n > 1 and isinstance(e, store.DataCorrupt)):
                if isinstance(e, store.DataCorrupt):
                    self._settle_corrupt(name, e)
                return self._unlogged(e, ref, "lúc nhận đơn (chưa chạy bước nào)", None, say, verb="đọc")
            st = None

        def unlogged(e, when, result, why=""):
            return self._unlogged(e, ref, when, result, say, why)

        def review(msg, said, items=None):
            """Không chạy đơn: báo đối soát (ghi sổ trước, rồi gửi; `items`: kết quả từng gói nếu còn biết). Sổ không ghi được (vd tệp sổ đang bị khoá — đúng lúc touched_why vừa báo
            «không đọc được») → không gửi, máy dừng giữ với lời nêu tệp sổ (unlogged) — vẫn đóng an toàn: đơn không chạy."""
            out = Outcome("review", msg, items)
            say(said, "bad")
            if j:
                try:
                    j.set(name, job=jid, ref=ref, run=run, phase="finished", outcome=out.to_dict(), delivered=False, web_wait=self._review_wait(w, jid, ref, run), human=None)
                except Exception as e:
                    return unlogged(e, "khi chuyển đơn sang đối soát (đơn KHÔNG chạy)", out.result, msg)
                j.record(device=name, job=jid, ref=ref, run=run, **out.to_dict())
            self._deliver(gw, name, jid, ref, out, say, run=run)
            return out

        if job.get("pool") and pool.get("code") and job["pool"] != pool["code"] and (
                isinstance(job.get("hold"), dict) or (st and st.get("job") == jid and st.get("phase") == "holding")):
            # job TREO «kẹt sau đăng nhập» của POOL KHÁC (máy vừa chạy kịch bản nhận đơn của pool khác): KHÔNG báo đối soát (= bằng chứng mua → web
            # hết treo) — máy dừng GIỮ, job vẫn treo; chạy lại đúng kịch bản nhận đơn của pool đó để tiếp tục chờ quản trị
            web_hold = job.get("hold") if isinstance(job.get("hold"), dict) else {}
            if j and not (st and st.get("job") == jid and st.get("phase") == "holding"):
                try:
                    j.set(name, job=jid, ref=ref, run=run, phase="holding", outcome=None, delivered=False,
                          hold={"job": str(jid), "ref": str(ref), "step": str(web_hold.get("step") or ""),
                                "steps": [str(x) for x in web_hold.get("steps") or []], "state": "waiting"})
                except Exception as e:
                    return unlogged(e, "lúc nhận lại đơn đang treo của pool khác", None)
            step = str(web_hold.get("step") or ((st or {}).get("hold") or {}).get("step") or "?")
            say("Đơn %s đang TREO thuộc pool «%s» nhưng kịch bản đang chạy là của pool «%s» — không đụng tới, máy dừng giữ" % (ref, job["pool"], pool["code"]), "bad")
            return Outcome(None, "Máy đang giữ đơn TREO của pool «%s» — chạy kịch bản nhận đơn của pool đó" % job["pool"], session="in", held=step)
        if job.get("pool") and pool.get("code") and job["pool"] != pool["code"]:
            # máy đang giữ đơn của POOL KHÁC (máy vừa bị chuyển nhóm giữa chừng) → các bước/luật đang có không
            # phải của đơn này; không được chạy bằng cấu hình sai.
            return review("Máy đang giữ đơn của pool «%s» nhưng nhóm đang chạy pool «%s» — cần đối soát" % (job["pool"], pool["code"]),
                          "Đơn %s thuộc pool khác (%s) → chuyển đối soát, không chạy" % (ref, job["pool"]))

        def refuse_touched(why, rerun):
            """Không chạy job vì sổ đơn ghi / không loại trừ được job đã tới bước mua (Journal.touched_why) → đối soát. Lời báo nói ĐÚNG điều
            sổ đơn cho biết: «ĐÃ tới bước mua» chỉ khi sổ GHI vậy; sổ hỏng / không đọc được thì nói «không loại trừ được» kèm tên tệp. Lời này
            thành lý do của «đối soát» → máy dừng giữ và báo admin MỖI lần từ chối (không chỉ một lần lúc sổ vừa hỏng)."""
            sure, text = why
            what = "lần chạy %d" % run_n if rerun else "đơn dừng vì không chắc web đã nhận tạm dừng chờ khách"
            if sure:
                return review("Đơn đã từng tới bước mua (%s) — không chạy lại (%s), cần đối soát" % (text, what),
                              "Đơn %s (%s): %s → không chạy lại, chuyển đối soát" % (ref, what, text))
            return review("Không loại trừ được đơn đã từng tới bước mua: %s — không chạy lại (%s), cần đối soát" % (text, what),
                          "Đơn %s (%s): %s — KHÔNG loại trừ được đơn đã tới bước mua → không chạy lại, chuyển đối soát" % (ref, what, text))

        touched = j.touched_why(jid) if (run_n > 1 and j) else None
        if touched:
            # Job khách cho chạy lại mà tool này ghi là ĐÃ TỪNG chạm luồng mua (ở lần chạy trước) — hoặc sổ đơn hỏng nên không loại trừ được:
            # web không bao giờ cho chạy lại job như vậy — gặp thì không chạy (có thể mua trùng), báo đối soát.
            return refuse_touched(touched, True)

        hold_rec = None                 # «kẹt sau đăng nhập»: nhận LẠI job đang treo (xem bên dưới)
        if resumed:
            # «đơn này của máy» = CÙNG job VÀ cùng lần chạy (sổ đơn cũ không ghi lần chạy = lần 1): lần chạy trước của job (vd tạm dừng chờ
            # khách) không phải ghi chép của lần chạy này
            mine = bool(st and st.get("job") == jid and (run_of(st.get("run")) or 1) == run_n)
            web_hold = job.get("hold") if isinstance(job.get("hold"), dict) else None
            mem = w.get("hold_mem") or {}
            mem = mem if str(mem.get("job")) == str(jid) and (run_of(mem.get("run")) or 1) == run_n else None
            if (mine and st.get("phase") == "holding") or mem or web_hold is not None:
                # Job đang TREO «kẹt sau đăng nhập» (sổ đơn ghi máy đang treo job này, hoặc web trả job kèm `hold`): game vẫn ở tài khoản của
                # khách — KHÔNG làm lại từ đầu (đăng nhập lại = tốn lượt chuyển dữ liệu / OTP của khách), KHÔNG báo đối soát (= bằng chứng mua,
                # web hết treo): JobFlow vào thẳng vòng chờ lệnh. Không có ghi chép trong sổ → dựng từ `job.hold` của web.
                # …khi đó không biết người vận hành đã đụng tay vào máy chưa → coi như ĐÃ (người ở app phải xác nhận «chưa mua tay»)
                hold_rec = dict(mem) if mem else dict(st.get("hold")) if (mine and isinstance(st.get("hold"), dict)) else {"manual": True}
                if not hold_rec.get("steps") and web_hold is not None:
                    hold_rec.update(step=str(web_hold.get("step") or ""), steps=[str(x) for x in web_hold.get("steps") or []])
                hold_rec.update(job=str(jid), ref=str(ref), run=run)          # (ghi sổ: on_hold — ghi không được thì vẫn giữ treo trong bộ nhớ)
            elif mine and st.get("phase") == "claimed":
                # tool tắt TRƯỚC khi chạm luồng mua → làm lại từ đầu là an toàn
                # (game đã được kiểm «chưa đăng nhập» ngay trước khi xin đơn)
                say("Tiếp tục đơn %s (lần trước dừng trước khi mua) — làm lại từ đầu" % ref)
            elif not mine and job.get("status") == "claimed":
                # Gateway đã giao đơn nhưng phản hồi «nhận đơn» không tới tool (mất mạng đúng lúc đó).
                # Trạng thái trên gateway vẫn là «claimed» = CHƯA có lệnh nào của tool cho đơn này
                # (việc đầu tiên khi bắt đầu một đơn là báo tiến độ → «running») → bắt đầu bây giờ là an toàn.
                say("Nhận lại đơn %s — lần giao trước chưa tới tool, giờ mới bắt đầu" % ref)
                if j:
                    try:
                        j.set(name, job=jid, ref=ref, run=run, phase="claimed", outcome=None, delivered=False, **self._claimed(w, jid, ref, run))
                    except Exception as e:
                        # không có ghi chép thì không được chạy (lúc bắt đầu mua cũng phải ghi sổ được) — dừng giữ, nêu tệp sổ
                        return unlogged(e, "lúc nhận đơn (chưa chạy bước nào)", None)
            elif mine and st.get("phase") == "finished" and (st.get("outcome") or {}).get("pause_unsure") \
                    and not (st.get("outcome") or {}).get("result"):
                # Lần chạy NÀY đã dừng vì «không biết web đã nhận tạm dừng chờ khách» (jobflow._pause_check) mà web vẫn giao job cho máy:
                # tạm dừng chỉ được gửi khi CHẮC CHƯA tới bước mua (_untouched) — không phải job cần đối soát. Hỏi web như lúc gửi lại tạm dừng.
                touched = j.touched_why(jid) if j else None    # (đóng an toàn: sổ ghi / không đọc được → coi như đã chạm bước mua)
                if touched:
                    return refuse_touched(touched, False)
                out = self._unsure_resume(name, gw, jid, ref, run, run_n, st["outcome"]["pause_unsure"], say)
                if out is not None:
                    return out
            else:
                # ghi chép có thể nằm trong sổ hỏng đã cất (kể cả kết quả «hoàn tất» chưa gửi) → nêu đúng tên tệp để người đối soát mở
                lost = j.aside_note(jid) if j and hasattr(j, "aside_note") else ""
                lost = " (%s)" % lost if lost else ""
                known, what, items = self._lost.get(name), "Tool không còn dữ liệu về đơn đang giữ — cần đối soát", None
                if known and known[0] == (str(jid), run_n):
                    # app chưa tắt từ lúc sổ không ghi được kết quả của CHÍNH đơn này → còn biết đã mua gì. Bằng chứng đứng trước, cắt bớt để lời dặn + tên tệp vẫn tới web
                    what, items = ("%s: %s" % (self.BUY_LOST, known[1].message))[:RESULT_SAID - len(lost)], known[1].items
                out = review(what + lost, "Đơn %s: web nạp nói máy đang giữ nhưng tool không có ghi chép → chuyển đối soát%s" % (ref, lost), items)
                if known and out.result:                 # (sổ đã ghi được kết quả này)
                    self._lost.pop(name, None)
                return out
        else:
            if j:
                try:
                    j.set(name, job=jid, ref=ref, run=run, phase="claimed", outcome=None, delivered=False, hold=None, **self._claimed(w, jid, ref, run))
                except Exception as e:
                    return unlogged(e, "lúc nhận đơn (chưa chạy bước nào)", None)
            items = ", ".join("%s×%s" % (it.get("name") or it.get("code"), it.get("qty", 1)) for it in job.get("items") or [])
            say("Nhận đơn %s — %s%s" % (ref, items or "không có gói", (" (khách cho chạy lại — lần %d)" % run_n) if run_n > 1 else ""))

        def on_buy():
            with w["hold_req"].book:                 # (không để _mark_hands ghi đè phase «holding» lên «purchasing»)
                w["hold_mem"] = w["hold_last"] = None        # từ đây là chạm tiền: không còn đường nào quay lại «treo»
                if j:
                    j.mark_purchasing(name, job=jid, ref=ref, run=run)     # phase=purchasing + ghi job vào «đã chạm bước mua» (một chiều) — TRƯỚC khi bấm mua

        def on_proof(rec):
            """(JobFlow) bằng chứng đã mua → sổ đơn, ngay lúc biết (fsync; không ghi được thì ném → đơn dừng). Kèm đủ mã đơn + phase: sổ vừa hỏng giữa đơn thì mục mới vẫn nói đúng."""
            if j:
                with w["hold_req"].book:
                    j.mark_purchasing(name, job=jid, ref=ref, run=run, proof=dict(rec, job=str(jid), run=run))

        def on_hold(rec):
            """(JobFlow) lưu / xoá bản ghi đơn TREO: sổ đơn (phase «holding» — bền qua lần khởi động lại; xoá → về «claimed»: vẫn chắc chưa
            chạm bước mua) + hiện ở app. Không bao giờ ghi đè phase «purchasing»."""
            req = w["hold_req"]
            with req.book:
                if rec is not None:
                    # kèm nhóm / kịch bản nhận đơn đang giữ job (mở lại app thì «Chạy lại» đúng kịch bản đó được — Runner.status) và MÁY THẬT (iPhone +
                    # cổng board — đổi tên máy vẫn nhận ra, customers())
                    rec = dict(rec, job=str(jid), ref=str(ref), run=run, group_id=w.get("group_id"), script_id=w.get("script_id"),
                               group_name=w.get("group_name"), script_name=w.get("script_name"), udid=w.get("udid"), port=w.get("port"))
                    if req.hands:
                        rec["manual"] = True
                    w["hold_last"] = rec
                w["hold_mem"] = rec
                w["login_hold"] = self._hold_view(rec) if rec is not None else None
                why = self._save_hold(name, w, jid, ref, run, rec)
            if why:                                  # (báo SAU khi nhả khoá)
                say(why, "bad")
                self._alert(name, "paused", why, w)

        # ví: dùng ĐÚNG số đã đọc trước khi xin đơn (_run_api) — sau khi nhận đơn không đọc lại ví để quyết định gì nữa
        if "wallet" in w:
            apple = w["wallet"]["apple"]
        else:                                            # (gọi thẳng, không qua vòng nhận đơn)
            import wallets
            apple = wallets.apple(name)
        flow = jobflow.JobFlow(nav, gw, job, pool, steps, opts=opts,
                               status=lambda t: status("%s · %s" % (ref, t)), log=say,
                               abort=abort.is_set, on_purchase_start=on_buy,
                               apple=apple,                      # {{apple.account}} / {{apple.password}} cho bảng mua của App Store
                               device=name, features=features,
                               hold_resume=hold_rec, on_hold=on_hold, hold_request=w.get("hold_req"),
                               hold_stop=lambda: w["stop"].is_set(), on_proof=on_proof)
        w["hold_req"].start_job(str(jid))
        try:
            out = flow.run()
        finally:
            w["hold_req"].start_job(None)
        if out.held:
            # job VẪN TREO trên web, máy dừng (người vận hành bấm Dừng): không kết quả, không ảnh lỗi; sổ đơn GIỮ phase «holding» (on_hold)
            # — lần chạy sau nhận lại job treo. Chỉ ghi một dòng lịch sử.
            if j:
                j.record(device=name, job=jid, ref=ref, run=run, **out.to_dict())
            say("Đơn %s: %s" % (ref, out.message), "warn")
            return out
        if out.ended and j:
            # quản trị vừa chốt đơn đang treo trên web: không có kết quả để báo, nhưng game CÒN ở tài khoản khách → sổ giữ nguyên đơn treo, thêm dấu «đang dọn»; dọn sạch máy
            # xong (_run_api) mới ghi «finished»
            rec = self._held_known(name) or {}
            if self._key(rec) != self._key({"job": jid, "run": run}):
                rec = {"job": str(jid), "ref": str(ref), "run": run, "halt": flow._halt_why}
            try:
                self._mark_cleaning(name, rec)
            except Exception as e:
                return unlogged(e, "sau khi quản trị xử lý đơn treo (chưa dọn máy)", out.result)
            j.record(device=name, job=jid, ref=ref, run=run, **out.to_dict())
            say("Đơn %s: %s" % (ref, out.message))
            return out
        if out.result in ("failed", "review"):
            try:
                flow._upload("error")     # ảnh màn hình lúc lỗi → người đối soát nhìn được
            except jobflow.StaleRun as e:
                # job vừa sang lần chạy khác (khách cho chạy lại): «thất bại» của lần chạy này không còn ý nghĩa → không báo gì thêm. «Đối
                # soát» thì vẫn gửi (web từ chối «stale_run», lời báo được ghi lại) và máy vẫn dừng chờ người kiểm — đơn có thể đã chạm bước mua.
                if out.result == "failed":
                    # giữ nguyên các cờ về MÁY (halt / setup / session / fault) — chỉ phần về ĐƠN đổi
                    out.result, out.reason, out.stale = None, "", True
                    out.message = "Web nạp báo đơn đã sang lần chạy khác%s — bỏ lần chạy %s của máy này, không báo gì thêm (%s)" % (
                        (" (lần %s)" % e) if str(e) else "", run or "?", out.message)
        if j:
            try:
                # (kèm job / ref: sổ vừa hỏng giữa đơn thì mục của máy trong sổ mới còn trống — thiếu mã đơn là không gửi lại kết quả được)
                j.set(name, job=jid, ref=ref, run=run, phase="finished", outcome=out.to_dict(), delivered=False, hold=None,
                      **({"web_wait": self._review_wait(w, jid, ref, run, flow._halt_why), "human": None} if out.result == "review" else {"web_wait": None}))
            except Exception as e:
                # Sổ đơn KHÔNG ghi được kết quả sau khi đơn đã chạy — có thể đã mua. Không gửi kết quả (xem unlogged); sổ vẫn còn
                # phase=purchasing (nếu đã chạm bước mua) → lần sau gặp lại đơn này là đối soát.
                # Lời nói đúng số gói ĐÃ mua: `_marked` chỉ là đã tới mốc «đang mua» (bật trước cú bấm); `risky` = đã chạm mà chưa rõ có mua không.
                when = (("sau khi mua %d gói%s" % (flow.bought, "; lần mua kế tiếp chưa rõ kết quả" if flow.risky else "")) if flow.bought
                        else "sau khi đã chạm bước mua (chưa rõ có mua được không)" if flow.risky
                        else "sau khi tới bước mua (chưa mua gói nào)" if flow._marked else "sau khi chạy đơn (chưa tới bước mua)")
                self._lost[name] = ((str(jid), run_n), out)      # sổ ghi lại được thì lời «đối soát» mang đủ những gì đã biết (_cut_out)
                return unlogged(e, when, out.result)
            j.record(device=name, job=jid, ref=ref, run=run, **out.to_dict())
        self._deliver(gw, name, jid, ref, out, say, run=run)
        return out

    def _unsure_resume(self, name, gw, jid, ref, run, run_n, reason, say):
        """Web giao lại (resumed) đúng job + lần chạy mà lần trước máy dừng vì «không biết web đã nhận tạm dừng chờ khách» (sổ đơn: outcome
        `pause_unsure`, chưa chạm bước mua). HỎI web trạng thái job (GET jobs/{id}) như jobflow._pause_check:
          còn giao cho máy (claimed / running / need_otp) ở lần chạy này → web CHƯA tạm dừng: làm lại từ đầu như đơn «claimed» (None);
          `paused` ở lần chạy này → đã tạm dừng: không làm gì, không báo gì · `run` lớn hơn → bỏ lần chạy (stale) · đã kết thúc / không còn của máy →
          không báo gì · hỏi không được / trả lời lạ → vẫn KHÔNG BIẾT: dừng GIỮ máy lần nữa (không bao giờ thành «đối soát»).
        Trả None (chạy đơn) hoặc Outcome (đã ghi sổ + đã «gửi» — không có kết quả nào để gửi)."""
        j = self.journal
        label = jobflow.WAIT_LABEL.get(reason, reason)
        out = None
        try:
            cur = call_retry(lambda: gw.job(jid), tries=3)
        except GatewayError as e:
            if e.kind == "gone":
                out = Outcome(None, "Web nạp báo đơn không còn do máy này giữ (%s) — không chạy lại, không báo gì thêm" % e.vi())
            else:
                out = Outcome(None, "Lần trước gửi tạm dừng chờ khách (%s) mà không biết web nạp đã nhận hay chưa; hỏi lại trạng thái đơn cũng lỗi "
                              "(%s) — KHÔNG báo gì thêm cho đơn; kiểm tra đơn ở web nạp rồi bấm Chạy lại" % (label, e.vi()), halt=True, unsure=reason)
            cur = None
        if out is None:
            status = str((cur or {}).get("status") or "")
            crun = run_of((cur or {}).get("run")) or 1
            if crun > run_n:
                out = Outcome(None, "Web nạp báo đơn đã sang lần chạy %d — bỏ lần chạy %d của máy này, không báo gì thêm" % (crun, run_n), stale=True)
            elif status in jobflow.JobFlow.JOB_STATES_SENT and crun == run_n:
                say("Đơn %s: lần trước gửi tạm dừng chờ khách (%s) mà không rõ web đã nhận; web nạp xác nhận job CHƯA tạm dừng, vẫn giao cho máy — "
                    "đơn chưa tới bước mua → làm lại từ đầu" % (ref, label), "warn")
                if j:
                    try:
                        j.set(name, job=jid, ref=ref, run=run, phase="claimed", outcome=None, delivered=False, **self._claimed(self.workers.get(name) or {}, jid, ref, run))
                    except Exception as e:
                        return self._unlogged(e, ref, "lúc nhận lại đơn (chưa chạy bước nào)", None, say)
                return None
            elif status == "paused" and crun == run_n:
                out = Outcome(None, "Web nạp xác nhận đơn đã tạm dừng chờ khách (%s) — máy nhả đơn, không báo gì thêm" % label, paused=reason)
            elif status in ("done", "failed", "review", "requeued", "skipped"):
                out = Outcome(None, "Web nạp đã đóng đơn này (%s) — không chạy lại, không báo kết quả" % status)
            else:
                out = Outcome(None, "Lần trước gửi tạm dừng chờ khách (%s) mà không biết web nạp đã nhận hay chưa; web nạp vẫn chưa trả lời rõ "
                              "(trạng thái «%s») — KHÔNG báo gì thêm cho đơn; kiểm tra đơn ở web nạp rồi bấm Chạy lại" % (label, status or "?"),
                              halt=True, unsure=reason)
        if j:
            try:
                j.set(name, job=jid, ref=ref, run=run, phase="finished", outcome=out.to_dict(), delivered=False, web_wait=None)
            except Exception as e:
                return self._unlogged(e, ref, "sau khi hỏi lại web nạp", out.result, say, out.message)
            j.record(device=name, job=jid, ref=ref, run=run, **out.to_dict())
        self._deliver(gw, name, jid, ref, out, say, run=run)
        return out

    def _deliver(self, gw, name, jid, ref, out, say, run=None, tries=None, watch=False, human=""):
        """Gửi kết quả về web nạp (idempotent) — kèm `run` (lần chạy của lời báo; None = web bản cũ) và `reason` của kết quả (vd
        «login_refused»). Trả True khi không cần gửi lại nữa. `watch`: gọi từ bộ theo dõi máy đã dừng (ngoài luồng nhận đơn) → chỉ ghi «đã gửi» vào mục của đúng đơn này
        (máy có thể vừa nhận đơn khác). `tries`: số lần thử. `human`: lý do «chỉ người gỡ» máy đang mang (lời mới nối vào sau, không đè mất).
        Web TỪ CHỐI lời «đối soát» (đã chốt đơn mà chưa hề nghe máy có thể đã mua) → thôi gửi, nhưng máy chỉ NGƯỜI gỡ được (sổ: `human`)."""
        def done(refused=""):
            if self.journal:
                fields = {"delivered": True}
                if refused and out.result == "review":
                    fields["human"] = "web nạp không nhận lời «đối soát» của tool (%s) nên khi chốt đơn chưa biết máy có thể đã mua — đối soát đơn này" % refused
                    if watch:
                        self._alert(name, "review", "đơn %s: %s" % (ref, fields["human"]))
                    if human:
                        fields["human"] = "%s · %s" % (human, fields["human"])
                try:
                    # CHỈ vào mục của đúng đơn này: sổ có thể vừa bị máy khác cất (hỏng) trong lúc chờ web trả lời — ghi vào sổ mới là đẻ ra một mục không mã đơn, thứ
                    # làm máy đang giữ đơn khách thành «đã rõ» khi mở lại app
                    self.journal.set_same(name, jid, run, **fields)
                except Exception as e:
                    # web ĐÃ nhận; chỉ dấu «đã gửi» trong sổ là chưa ghi được → vòng nhận đơn ghi cho được dấu này rồi mới xin đơn khác
                    say("Đơn %s: đã xong với web nạp nhưng không ghi được «đã gửi» vào sổ đơn (%s) — chưa nhận đơn mới, sẽ thử ghi lại" % (ref, store.err_text(e)), "warn")
                    self._unsaved[name] = ((str(jid), run_of(run) or 1), fields)      # (nhớ theo ĐÚNG đơn + lần chạy: không dính sang đơn máy nhận sau đó — _save_sent)
            return True

        if not out.result:
            # web đã tự đóng đơn / đã nhận tạm dừng chờ khách / job sang lần chạy khác / không chắc web đã nhận tạm dừng → không có gì để báo
            say("Đơn %s: %s" % (ref, out.message), "bad" if out.unsure else "warn" if (out.paused or out.stale) else "")
            return done()
        try:
            r = call_retry(lambda: gw.result(jid, out.result, out.message, out.items, reason=out.reason or None, run=run),
                           tries=tries or self.RESULT_TRIES, base=self.RESULT_BASE)
        except GatewayError as e:
            if e.kind == "stale":
                why = "Đơn %s: kết quả «%s» là của lần chạy cũ (web nạp đang ở lần chạy %s) — web không nhận, không gửi lại%s" % (
                    ref, out.result, e.body.get("run") or "?", (" (" + out.message + ")") if out.message else "")
                say(why, "bad")
                if out.result != "failed":
                    # «hoàn tất» / «đối soát» = máy CÓ THỂ đã mua (bằng chứng mất tiền) mà web không nhận lời báo (job đã sang lần chạy cách xa
                    # lần này — web chỉ nhận bằng chứng mua của lần chạy ngay trước) → KHÔNG im lặng bỏ: báo admin đối soát tay, như đơn của
                    # bản tool khác bên dưới
                    self._alert(name, "review", why + ". Báo admin đối soát đơn này.")
                return done("đơn đã sang lần chạy khác")
            if e.error == "job_other_install":
                # web nạp nói đơn này do BẢN TOOL KHÁC nhận (mã bản tool của máy tính này đã đổi / máy đã «Chuyển máy»): gửi lại cũng không được,
                # nhưng KHÔNG im lặng bỏ — kết quả tool đang giữ là bằng chứng để admin đối soát
                why = "Đơn %s: web nạp báo đơn thuộc bản tool khác — KHÔNG gửi được kết quả «%s»%s. Báo admin đối soát đơn này." % (
                    ref, out.result, (" (" + out.message + ")") if out.message else "")
                say(why, "bad")
                self._alert(name, "review", why)
                return done("đơn thuộc bản tool khác")
            if e.kind == "holding" and watch:
                return False                             # (đưa máy về vòng treo là việc của luồng nhận đơn: người bấm «Chạy lại»)
            if e.kind == "holding":
                # job đang TREO trên web (chỉ quản trị kết thúc được) — KHÔNG phải «web đã chốt»: giữ máy, quay lại vòng treo, không báo kết quả
                w = self.workers.get(name) or {}
                last = w.get("hold_last") or {}
                rec = dict(last) if str(last.get("job")) == str(jid) else {"manual": True, "udid": w.get("udid"), "port": w.get("port"),
                                                                           "group_id": w.get("group_id"), "script_id": w.get("script_id"),
                                                                           "group_name": w.get("group_name"), "script_name": w.get("script_name")}
                rec.update(job=str(jid), ref=str(ref), run=run, state="rejoin", ack=None)
                w["hold_mem"] = w["hold_last"] = rec
                bad = self._save_hold(name, w, jid, ref, run, rec)
                if bad:
                    say(bad, "bad")
                    self._alert(name, "paused", bad, w)
                say("Đơn %s: web nạp báo job vẫn đang TREO — không gửi «%s», không đăng xuất; máy quay lại chờ quản trị" % (ref, out.result), "warn")
                out.result, out.held, out.rejoin = None, str(rec.get("step") or "?"), True
                return False
            if e.kind != "network" and e.status in (404, 409):      # web nạp đã chốt trạng thái khác (mã lỗi rõ) → không gửi lại
                say("Đơn %s: tool báo %s nhưng web nạp đã chốt «%s»" % (ref, out.result, e.body.get("status") or e.error), "bad")
                return done("web đã chốt «%s»" % (e.body.get("status") or e.error))
            if watch:
                raise                                    # (_send_owed ghi nhật ký theo nhịp của nó)
            say("Đơn %s: CHƯA gửi được kết quả (%s) — sẽ tự gửi lại" % (ref, e.vi()), "bad")
            return False
        final = r.get("status") or out.result
        kind = "ok" if final == "done" else "bad"
        say("Đơn %s → %s%s" % (ref, RESULT_LABEL.get(final, final), (" — " + out.message) if out.message else ""), kind)
        return done()

    # ---------- xin đơn: các câu trả lời KHÔNG có đơn ----------
    def _claim_error(self, name, e, w, say, status):
        """Xin đơn bị web nạp từ chối (không phải sai khoá): hiện lý do; máy cùng tên đang thuộc BẢN TOOL KHÁC dùng cùng khoá → không nhận đơn nào
        cho tới khi đổi tên máy / admin «Chuyển máy» — báo admin MỘT lần (không báo lại mỗi lần xin đơn)."""
        status(e.vi())
        if e.error == "device_owned_elsewhere" and not w.get("owned_elsewhere"):
            w["owned_elsewhere"] = True
            say("Không nhận đơn: " + e.vi(), "warn")
            self._alert(name, "paused", e.vi(), w)

    def _no_job(self, name, r, w, say, status):
        """Web nạp trả «không có đơn cho máy này»: hiện đúng lý do (ví không đủ / chưa đồng bộ ví / chờ nhập lại số dư / không có đơn)."""
        short = r.get("wallet_short") if isinstance(r.get("wallet_short"), dict) else None
        if short:
            # Có đơn nhưng gateway không giao cho máy này vì VÍ (tài khoản Apple trên máy) không đủ tiền / gói chưa có giá theo loại
            # tiền của ví: đơn để máy khác nhận. Báo admin MỘT lần cho mỗi tình trạng (không báo lại mỗi lần xin đơn).
            why = self._wallet_why(short, name)
            status("Chờ đơn — " + why)
            sig = (short.get("reason"), short.get("account"), short.get("currency"), tuple(short.get("package_codes") or ()))
            if w.get("wallet_short") != sig:
                w["wallet_short"] = sig
                say("Không nhận đơn: " + why, "warn")
                self._alert(name, "wallet", why + " — đơn để máy khác nhận; nạp thêm tiền vào ví của máy (trang «Ví & Apple» của app tool) hoặc khai giá gói ở web nạp", w)
        elif r.get("wallet_sync") is True and r.get("balance_required") is True:
            # web nạp giữ máy «chờ nhập lại số dư» (vừa «Chuyển máy»: sổ ví ở bản cũ không đi theo; hoặc ví từ trước khi có mã bản tool)
            w["wallet_short"] = None
            status("Chờ đơn — web nạp giữ máy «chờ nhập lại số dư» (vừa «Chuyển máy» / ví có từ trước khi nâng cấp): admin nhập lại số dư ví"
                   " của máy ở trang tool của web nạp, tool nhận xong mới nhận đơn")
        elif r.get("wallet_sync") is True:
            # ví của máy khai trên web nạp mà tool chưa áp đúng (vừa sửa trên web — chờ một nhịp đồng bộ; hoặc ví ở tool đã bị bỏ /
            # không áp được): web chưa giao đơn cho máy này
            w["wallet_short"] = None
            status("Chờ đơn — ví của máy khai trên web nạp chưa đồng bộ xong về tool (xem trang «Ví & Apple»; bỏ ví ở tool thì bỏ khai trên web)")
        else:
            w["wallet_short"] = None
            status("Chờ đơn")

    # ====================== nhịp tim ======================
    def _ensure_heartbeat(self):
        with self.lock:
            if self._hb and self._hb.is_alive():
                return
            self._hb_wake.clear()
            self._hb = threading.Thread(target=self._hb_loop, daemon=True)
            self._hb.start()

    def _hb_loop(self):
        while True:
            api = [(n, w) for n, w in list(self.workers.items()) if w["mode"] == "api" and w["thread"].is_alive()]
            if not api:
                return
            try:
                gw = self._gateway()
                devices = [{"name": n, "pool": w.get("pool") or "", "state": "busy" if w.get("job_id") else "free",
                            "job": w.get("job_id") or ""} for n, w in api]
                gw.heartbeat(devices, [w["job_id"] for _, w in api if w.get("job_id")])
            except Exception:
                pass                        # nhịp tim lỗi không được làm hỏng việc đang chạy
            self._hb_wake.wait(self.HEARTBEAT_EVERY)
