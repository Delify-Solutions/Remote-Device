#!/usr/bin/env python3
"""
hands.py — điều khiển ESP32 (bàn phím+chuột BLE) qua Serial từ máy tính.

Dùng như thư viện:
    from hands import Hands
    h = Hands()                 # tự tìm cổng ESP32 (CP2102/CH340/CH9102)
    h.type("hello"); h.key("enter"); h.move(50,0); h.click()

Chạy trực tiếp để test tay:
    python app/hands.py                 # tự tìm cổng, mở REPL
    python app/hands.py /dev/cu.usbserial-0001
Trong REPL gõ thẳng lệnh firmware: ping / status / type ... / key enter / move 50 0 / click
Gõ 'q' để thoát.
"""
from __future__ import annotations
import collections, os, re, sys, time
import serial
from serial.tools import list_ports

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from quietserial import QuietSerial

try:
    import termios
    # Lỗi khi đọc / ghi mà nghĩa là CỔNG hỏng (rút dây, board mất nguồn: handle chết hẳn, cắm lại cũng không sống lại), khác với board im mà cổng còn
    # tốt. serial.SerialException và PermissionError đều là OSError; termios.error (macOS / Linux) thì không.
    PORT_ERRORS = (OSError, termios.error)
except ImportError:                 # Windows
    PORT_ERRORS = (OSError,)

UART_VIDPID = {(0x10C4, 0xEA60), (0x1A86, 0x7523), (0x1A86, 0x55D4), (0x0403, 0x6001)}


# Một câu `status` nguyên vẹn của board: các bộ đếm của nó + `sent` = số dòng máy tính đã ghi ra cổng tính tới CHÍNH lệnh `status` đó.
Count = collections.namedtuple("Count", "cmds sent ble rxerr ovf drop rst up")


def find_port() -> str | None:
    for p in list_ports.comports():
        if p.vid is not None and (p.vid, p.pid) in UART_VIDPID:
            return p.device
    return None


class Hands:
    def __init__(self, port: str | None = None, baud: int = 115200, timeout: float = 2.0,
                 reset: bool = False):
        self.port = port or find_port()
        if not self.port:
            raise RuntimeError("Không tìm thấy cổng ESP32 (CP2102/CH340). Cắm board + chạy doctor.")
        # Mở cổng KHÔNG reset board (giữ phiên BLE): QuietSerial hạ RTS trước DTR lúc mở (xem quietserial.py;
        # chỉ đặt dtr/rts=False trước khi open KHÔNG đủ — pyserial vẫn hạ DTR trước và board vẫn bị reset).
        self.ser = QuietSerial()
        self._open(self.ser, self.port, baud, timeout)
        self._rx = b""              # phần dòng chưa trọn vẹn đọc dở từ board
        self._sent_at = 0.0
        if reset:
            # chủ động reset nếu cần (EN qua RTS)
            self.ser.rts = True; time.sleep(0.1); self.ser.rts = False
            time.sleep(1.8)
        else:
            time.sleep(0.3)
        self._drain()

    @staticmethod
    def _open(ser, port: str, baud: int = 115200, timeout: float = 2.0):
        """Đặt cấu hình rồi mở `ser` (QuietSerial) ở `port`, không reset board."""
        ser.port = port
        ser.baudrate = baud
        ser.timeout = timeout
        ser.dtr = False
        ser.rts = False
        if os.name == "posix":
            # Khoá ĐỘC QUYỀN: app, lệnh `farm` và máy chủ MCP có thể cùng muốn điều khiển một board. Hai bên cùng
            # mở một cổng sẽ đọc lẫn phản hồi của nhau (lệnh bấm của bên này bị bên kia «nuốt» câu trả lời).
            # Có khoá thì bên mở sau nhận lỗi rõ ràng. (Windows vốn không cho mở một cổng COM hai lần.)
            ser.exclusive = True
        try:
            ser.open()
        except serial.SerialException as e:
            if "lock" in str(e).lower() or "busy" in str(e).lower():
                raise RuntimeError("Cổng %s đang được chương trình khác điều khiển (app iPhone Farm, lệnh farm hoặc AI)." % port)
            raise

    lost = None         # cổng đã chết và đã đóng (drop) → câu lỗi lúc nó chết; mọi lệnh ném lại đúng câu đó cho tới khi reopen() được

    def drop(self, why: str):
        """Cổng đã chết: đóng hẳn handle cũ (còn giữ nó thì Windows có thể không trả lại đúng số cổng cho board cắm lại)."""
        self.close()
        self.lost = self.lost or str(why)

    def reopen(self, port: str, name: str, end: float, give_up=lambda: False) -> str:
        """Mở lại cổng (sau drop) trong CHÍNH đối tượng này — mọi nơi đang giữ nó (phiên Nav, giao diện, cầu nối) dùng luôn handle mới. Không reset board.
        Chỉ giữ cổng khi board ở `port` tự xưng ĐÚNG tên `name`; tên khác / im tới hạn `end` / `give_up()` → đóng lại, vẫn ở trạng thái `lost`.
        Trả tên board vừa nghe được ("" = không nghe được gì). Cổng không mở được → ném lỗi.
        Board không giữ thiết lập nào của phiên (tên nằm trong firmware; độ trễ bấm… nằm ở đối tượng này) nên nó vừa bật nguồn lại cũng không phải gửi gì."""
        why, good = self.lost or "cổng %s đang mở lại" % port, False
        self.close()
        ser = QuietSerial()
        try:
            self._open(ser, port)
            self.ser, self.lost, heard = ser, None, ""
            self._forget()
            time.sleep(0.3)
            self._drain(end)
            while not heard and time.time() < end and not give_up():
                r = self.send("whoami")
                heard = r[5:].strip() if r.startswith("NAME ") else ""
            # Board trả lời đúng thứ tự: «pong» của lệnh này về nghĩa là mọi câu trước nó (của phiên cũ, của các lần hỏi tên dư) đã về hết → sổ sạch thật.
            if heard == name and not give_up() and self.send("ping") == "pong":
                self._forget()
                self.port, good = port, True
            return heard if good or heard != name else ""
        finally:
            if not good:
                try: ser.close()
                except Exception: pass
                self.lost = why

    def _forget(self):
        """Quên mọi điều chỉ đúng với phiên board cũ: dòng đọc dở, sổ «lệnh nào còn chờ trả lời», con trỏ đang ở góc. Không đụng `presses` (bên gọi so hiệu
        số), các núm chỉnh CLICK_* và dấu «chưa báo đã nhả» (_wake_due / _up_due: nợ với iPhone, không phải với cổng)."""
        self._rx, self._pending, self._owed, self._left, self._extra, self._homed_at = b"", (), False, 0, (), None
        self._base = None
        self._strays, self._held, self._io_at = 0, False, 0.0

    def _drain(self, end: float | None = None):
        """Đọc bỏ hết rác khởi động (boot log) cho tới khi im (`end`: hạn chót)."""
        self.ser.timeout = 0.3
        for _ in range(50):
            if not self.ser.readline() or (end is not None and time.time() >= end):
                break
        self.ser.timeout = 2.0
        self.ser.reset_input_buffer()

    # Dòng trả lời của từng lệnh (firmware trả đúng MỘT dòng cho mỗi lệnh). Lệnh không có ở đây → "OK <lệnh>".
    REPLY = {"ping": ("pong",), "whoami": ("NAME ",), "status": ("OK ble=",)}
    MIN_GAP = 0.06      # nghỉ tối thiểu giữa hai lệnh liên tiếp (đừng dồn sự kiện HID sát nhau quá)

    def _lines(self, deadline: float, prime: bool = False):
        """Sinh lần lượt từng DÒNG trọn vẹn board gửi về, cho tới hạn `deadline`. Dòng mới về một nửa thì gom
        tiếp chứ không trả nửa dòng (đọc theo timeout ngắn hay cắt đôi một dòng thành hai mẩu vô nghĩa).
        «pong» của lệnh mồi không phải câu trả lời của lệnh nào bên gọi đang chờ → chỉ _prime() (`prime`) thấy nó, mọi nơi đọc khác coi như không có."""
        while True:
            nl = self._rx.find(b"\n")
            if nl >= 0:
                line, self._rx = self._rx[:nl], self._rx[nl + 1:]
                text = line.decode("utf-8", "ignore").strip()
                if text:
                    self._io_at = time.time()
                    if self._stray_pong(text):
                        if prime:
                            yield text
                        continue
                    self._raw, self._raw_n = (*self._raw, text)[-64:], self._raw_n + 1
                    if text.startswith("BOOT"):
                        self._base = None                    # board vừa khởi động lại: bộ đếm của nó về 0
                    self._answered(text)
                    yield text
                continue
            left = deadline - time.time()
            if left <= 0:
                return
            self.ser.timeout = min(0.05, max(0.005, left))
            self._rx += self.ser.read(max(1, getattr(self.ser, "in_waiting", 0) or 1))

    presses = 0         # số lần lệnh nhấn nút chuột (click / down) đã được GHI ra cổng — xem stepexec.gesture()

    _owed = False       # lệnh trước CHƯA nhận được câu trả lời (hết giờ) → câu trả lời muộn của nó có thể còn tới

    # Tên các lệnh đã gửi mà câu trả lời CÒN CÓ THỂ tới, theo thứ tự gửi. Firmware trả đúng một dòng mỗi lệnh, đúng thứ tự → danh sách này không bao giờ
    # thiếu, chỉ có thể thừa (câu trả lời bị rơi; «OK» đúng tên của một lệnh sau đó dọn phần thừa). Mọi chỗ cần biết «dòng ERR này có CHẮC là của lệnh
    # vừa gửi không» đều dựa vào nó, vì gửi lại một cú bấm / một phím theo một ERR của lệnh KHÁC là bấm đôi. `_owed` không đủ: nó tắt ngay khi burst()
    # đếm đủ dòng, kể cả dòng muộn của lệnh trước.
    _pending = ()
    _left = 0           # lúc dòng trả lời vừa đọc tới, còn bao nhiêu lệnh chưa được trả lời (tính cả lệnh của chính dòng đó)
    _extra = ()         # tên các lệnh có «OK» tới khi sổ KHÔNG còn chờ lệnh nào tên đó, kể từ lệnh thao tác gần nhất — xem ran_after_all()

    def _answered(self, line: str):
        """Board vừa trả `line` → bỏ khỏi _pending những lệnh CHẮC CHẮN đã được trả lời (dòng này là của lệnh đầu tiên khớp, hoặc của lệnh sau nó)."""
        self._left = len(self._pending)
        if line == "pong" and self._strays:
            self._strays -= 1               # có `ping` của bên gọi đang chờ, mà «pong» này có thể là của lệnh mồi trước nó → không chứng minh được gì cho sổ
            return
        if line.startswith("ERR"):
            if not self._pending or "not-connected" not in line:
                self._base = None           # câu trả lời thừa, hoặc lời chê một dòng app không hề gửi (rác trên đường truyền) → bộ đếm của board có thể cao hơn sổ
            self._pending = self._pending[1:]
            return
        i = next((i for i, w in enumerate(self._pending) if line.startswith(self.REPLY.get(w, ("OK " + w,)))), None)
        if i is not None:
            self._pending = self._pending[i + 1:]
            self._strays = 0                # (lệnh vừa được trả lời ghi SAU lệnh mồi gần nhất — chỉ mồi khi sổ trống — nên «pong» chưa thấy thì đã mất hẳn)
            if line.startswith("OK ble="):
                self._heard(line)
        elif line.startswith("OK "):
            self._extra = (*self._extra, line.split(" ")[1])

    @staticmethod
    def refused(line: str) -> bool:
        """`line` là câu board TỪ CHỐI một lệnh vì chưa nối Bluetooth (lệnh đó chưa làm gì)? Chỉ dòng ERR: một dòng log có chữ «not-connected» không phải."""
        return line.startswith("ERR") and "not-connected" in line

    def ran_after_all(self, cmd: str) -> bool:
        """Lệnh thao tác gần nhất là `cmd` và đã bị coi là «từ chối» — hỏi NGAY TRƯỚC khi gửi lại nó: từ đó tới giờ (lúc chờ nối lại có hỏi `status`, board trả lời đúng thứ tự)
        có «OK» nào mang tên nó không? Có = ERR kia là một dòng lạc, lệnh CÓ THỂ đã chạy → không được gửi lại."""
        return cmd.split(" ", 1)[0] in self._extra

    # ---- Bộ đếm lệnh của board: «không rõ» → «đã chạy» khi CHỨNG MINH được ----
    # Đo thật 2027-01-01 trên hai board (7.200 lệnh mỗi board, qua chính send()): 3 lần không có câu trả lời nào, cả ba lần `cmds=` của board tăng ĐÚNG bằng số dòng
    # đã ghi → lệnh đã chạy, chỉ câu trả lời rơi trên đường về. Firmware cộng `cmds` cho MỌI dòng không rỗng, trước khi xét dòng đó là lệnh gì.
    #   Mốc (_base) = một câu `status` nguyên vẹn, Bluetooth đang nối, CHẮC là của lệnh `status` vừa gửi. Nhặt từ mọi câu `status` mà app vốn đã hỏi (mở phiên: Nav →
    # wait_connected; trước đơn: preflight; board_problem, board_back…), không lệnh nào thêm; mất mốc thì remark() hỏi lại ở đầu bước kế.
    #   Vì sao phép so BẰNG là đủ: `cmds` − `sent` của một câu `status` chỉ có thể THẤP hơn thật (dòng không tới board; câu trả lời muộn của một `status` trước bị ghép
    # vào `status` sau; board khởi động lại). Bằng đúng mốc nghĩa là không có chuyện nào trong số đó: mọi dòng từ mốc tới giờ đã được xử lý. Chỉ rác trên đường
    # truyền thành một dòng thừa mới làm nó CAO hơn — board trả ERR cho dòng đó: thấy câu trả lời thừa thì bỏ mốc (_answered), thấy lúc đang xét thì không kết luận.
    _base = None
    _wrote = 0              # số dòng lệnh đã ghi ra cổng (đếm ở hai chỗ ghi: _begin, _prime)
    _counts = False         # board này đã từng trả `status` có `cmds=` chưa (firmware cũ: không bao giờ → không bao giờ hỏi thêm câu nào)
    _raw, _raw_n = (), 0    # các dòng thô gần nhất board gửi về / tổng số dòng đã đọc
    _at = (None, 0.0, 0)    # lúc ghi lệnh thao tác gần nhất: (mốc có TRƯỚC nó, giờ, _raw_n)
    PROOF_ASKS = 4          # sau một kết quả «không rõ»: hỏi `status` tối đa chừng này lần
    may_prove = None        # () → lúc NÀY có được dùng bộ đếm không (stepexec._listen đặt: chỉ ngoài giai đoạn MUA). Hỏi mỗi lần dùng, không nhớ lại; chưa ai đặt = không
    on_unsure = None        # (lời) → nơi giữ phiên ghi nhật ký mọi lần «không rõ» (stepexec._listen đặt)

    _STATUS = re.compile(r"OK ble=(connected|disconnected) fw=\d+ up=(\d+) heap=\d+ tot=\d+ min=\d+ blk=\d+ rst=([a-z_]+) "
                         r"rxerr=(\d+) ovf=(\d+) drop=(\d+) cmds=(\d+)(?: bthold=\d+)?")
    # Lệnh mà firmware luôn trả «OK» khi Bluetooth đang nối → «đã xử lý dòng lệnh» cũng là «đã chạy». Lệnh sai dạng (board trả ERR) thì không. Không có `type`:
    # bước gõ có đường riêng (xoá ô rồi gõ lại).
    _RUNS = re.compile(r"click|rclick|down|up|home|move -?\d+ -?\d+|key (?:enter|return|tab|esc|back|space)|combo \S.*")
    _HID = ("click", "rclick", "down", "up", "home", "move", "key", "combo", "type")
    _ERRS = ("ERR not-connected", "ERR cmd?", "ERR key?", "ERR combo?", "ERR move x y", "ERR line-too-long", "ERR no-peer")

    def _free(self) -> bool:
        """Ngoài giai đoạn MUA? Không → y như trước khi có bộ đếm: không kết luận gì, không một câu `status` nào thêm. Không hỏi được thì coi như đang mua."""
        try:
            return self.may_prove is not None and bool(self.may_prove())
        except Exception:
            return False

    def _count(self, line: str):
        """Count của một câu `status` NGUYÊN VẸN (đủ các trường, đúng thứ tự); cụt / lệch dạng / firmware không có `cmds=` → None."""
        m = self._STATUS.fullmatch(line)
        return m and Count(int(m[7]), self._wrote, m[1] == "connected", int(m[4]), int(m[5]), int(m[6]), m[3], int(m[2]))

    def _heard(self, line: str):
        """Một câu `status` vừa về → lấy làm mốc mới nếu CHẮC nó là của lệnh `status` vừa gửi: _pending hết sạch = trong các lệnh còn chờ chỉ có đúng một `status` và nó
        là dòng ghi sau cùng. Còn `status` khác đang chờ thì câu này có thể là của lệnh kia (mốc thành thấp hơn thật → về sau bù đúng vào một lệnh bị mất)."""
        st = self._count(line)
        if st:
            self._counts = True
            if not self._pending:
                self._base = st if st.ble else None         # (đang mất Bluetooth: lệnh sau đó có thể bị từ chối mà `drop` không đổi)

    def remark(self):
        """Gọi ở ĐẦU BƯỚC: board có bộ đếm mà đang không có mốc (vừa mở lại cổng, vừa khởi động lại, lần «không rõ» trước chưa phân định được…) → hỏi `status` một lần.
        Còn mốc / firmware không có bộ đếm / giai đoạn mua → không gửi gì. Không ném lỗi: cổng hỏng thì lệnh kế của bước tự báo như trước giờ."""
        if self._counts and self._base is None and not self.lost and self._free():
            try:
                self.send("status")
            except Exception:
                pass

    @staticmethod
    def _doubt(base, a, b) -> str:
        """Hai câu `status` liên tiếp `a`, `b` (gửi SAU lệnh đang xét) và mốc `base` (có TRƯỚC nó) có chứng minh board đã xử lý mọi dòng từ mốc tới giờ không?
        Trả "" nếu có, không thì lý do."""
        if b.cmds - a.cmds != b.sent - a.sent:
            return "hai câu `status` không khớp nhau"
        if not (a.ble and b.ble):
            return "Bluetooth đang mất kết nối"
        if a.rst != base.rst or b.rst != base.rst or not base.up <= a.up <= b.up:
            return "board đã khởi động lại"
        if any((x.drop, x.rxerr, x.ovf) != (base.drop, base.rxerr, base.ovf) for x in (a, b)):
            return "Bluetooth / đường truyền có trục trặc từ lúc lấy mốc"
        if b.cmds - base.cmds != b.sent - base.sent:
            return "bộ đếm của board không khớp số dòng đã ghi"
        return ""

    def _ran(self, cmds, at=None) -> bool:
        """Vừa có kết quả «không rõ» cho (mạch) lệnh `cmds`, ghi ra cổng lúc `at` (None = lệnh thao tác gần nhất): board đã xử lý nó CHẮC CHẮN chưa? Chỉ gửi `status`, tối đa
        PROOF_ASKS lần, không bao giờ gửi lại / gửi thêm lệnh thao tác nào. True = đã chứng minh, bên gọi trả đúng như khi câu trả lời về nguyên vẹn; False = vẫn
        «không rõ» như trước giờ. Chỉ gọi khi cú bấm / cử chỉ đã xong hẳn (mọi lệnh của nó, kể cả lệnh nhả, đã ghi). Lần nào cũng ghi một dòng nhật ký."""
        base, t0, n0 = at or self._at
        waited, a, b = time.time() - t0, None, None

        def seen():
            return self._raw[-(self._raw_n - n0):] if self._raw_n > n0 else ()

        def refusal():                                      # (kể cả câu từ chối bị cụt đầu: «R not-connected», «cted»)
            return any("ERR" in x or any(e[4:] in x or e.endswith(x) for e in self._ERRS) for x in seen())
        if not self._free():
            why = "giai đoạn mua, không xét bộ đếm"         # (chỉ ghi nhật ký)
        elif not all(self._RUNS.fullmatch(c) for c in cmds):
            why = "lệnh gõ / lệnh lạ, không xét bộ đếm"
        elif base is None:
            why = "chưa có mốc bộ đếm của board"
        elif refusal():
            why = "board có trả ERR"
        else:
            why = "không đọc được hai câu `status` liền nhau"
            try:
                for _ in range(self.PROOF_ASKS):
                    a, b = b, self._count(self.send("status"))
                    if a and b and b.cmds - a.cmds == b.sent - a.sent:
                        why = ("board có trả ERR" if refusal() else
                               "board đã khởi động lại" if any(x.startswith("BOOT") for x in seen()) else self._doubt(base, a, b))
                        break
            except Exception as e:                          # cổng chết lúc đang hỏi: kết quả vẫn là «không rõ»; lệnh kế sẽ tự báo lỗi cổng
                why = "cổng serial lỗi lúc hỏi `status` (%s)" % e.__class__.__name__
            if not why:                                     # mọi dòng tới `b` đã được xử lý, `b` là câu trả lời của dòng ghi sau cùng → không còn câu nào sắp tới
                self._pending, self._base = (), b           # (_owed đã tắt khi `b` về)
            elif self._base is base:
                self._base = None                           # mốc cũ không còn dùng được; hỏi lại ở đầu bước kế (remark)
        if self.on_unsure is not None:
            # Chỉ TÊN lệnh, không tham số (`type` mang mật khẩu / mã OTP; `key space` có thể là một ký tự của mật khẩu); chữ số trong dòng lạ che đi («OK type 8» = độ dài)
            odd = [x if "ble=" in x else re.sub(r"\d", "#", x) for x in seen() if not self._count(x)]
            try:
                self.on_unsure("không rõ lệnh «%s» đã chạy chưa (chờ %.1f giây; board gửi: %s)%s → %s" % (
                    " + ".join(dict.fromkeys(c.split(" ", 1)[0] for c in cmds)), waited, " | ".join(x[:40] for x in odd[-5:]) or "không gì",
                    "; bộ đếm của board +%d / đã ghi %d dòng" % (b.cmds - base.cmds, b.sent - base.sent) if b else "",
                    "vẫn KHÔNG RÕ: " + why if why else "lệnh ĐÃ CHẠY"))
            except Exception:
                pass
        return not why

    # ---- Lệnh mồi: không để một lệnh thao tác là lệnh ĐẦU TIÊN sau quãng cổng nghỉ ----
    # Đo thật 2027-01-02 trên hai board: nghỉ vài giây rồi gửi ba lệnh liền nhau → câu trả lời của lệnh thứ nhất mất 33/1.560, của lệnh thứ hai / ba 0/2.360 (board đã chạy
    # lệnh, câu trả lời không về muộn; lệnh nào cũng vậy, kể cả `ping`). Trước mỗi cú bấm / phím app chụp + đọc màn hình vài giây → chính cú bấm là lệnh thứ nhất.
    #   Nên trước lệnh thao tác mà cổng đã im quá PRIME_IDLE: gửi `ping` (không đụng tới iPhone), và chỉ ghi lệnh thật NGAY SAU khi vừa nhận được «pong». Thử bằng
    # nguyên mẫu, xen kẽ: không mồi mất 7/760, có mồi 0/760. Mồi không bấm / gõ / gửi lại gì, không đổi sổ _pending / _owed: lệnh thật thành hay bại, rõ hay không rõ
    # đều xét y như khi không mồi; hết lượt mà không có «pong» nào thì lệnh thật vẫn đi như trước.
    PRIME_IDLE = 0.1        # cổng im (không ghi, không đọc được dòng nào) quá chừng này giây thì mồi. Lớn hơn nhịp MIN_GAP → các lệnh gửi liền nhau không mồi. None / 0 = tắt hẳn
    PRIME_WAIT = 0.25       # chờ «pong» của mỗi lệnh mồi tối đa chừng này giây (board trả lời trong ~0,03 giây; đo thật: không về ngay thì không về nữa)
    PRIME_TRIES = 3         # …tối đa chừng này lệnh mồi cho một lệnh thật → lệnh thật đi trễ thêm không quá PRIME_TRIES × PRIME_WAIT
    primes = primes_lost = primes_out = 0       # để đo ở máy thật: số `ping` mồi đã gửi / số không thấy «pong» / số lần hết lượt mà không có «pong» nào
    _io_at = 0.0            # lúc ghi / đọc được dòng gần nhất trên cổng
    _held = False           # đã ghi lệnh nhấn `down` mà chưa ghi lệnh nhả → đang ở GIỮA một cử chỉ: không chen gì vào
    _strays = 0             # số «pong» của lệnh mồi CÒN CÓ THỂ về (chỉ có thể thừa, không thiếu — như _pending)
    _PONG = re.compile(r"(?:ong|ng|g)?(?:pong)*(?:pon|po|p)?")     # «pong», hoặc mẩu đầu / mẩu đuôi của nó, kể cả dính nhau vì rơi dấu xuống dòng (chỉ so với dòng không rỗng)

    def _stray_pong(self, text: str) -> bool:
        """Dòng này là «pong» của một lệnh mồi (kể cả về muộn, cụt)? Không có lệnh mồi nào còn nợ «pong» → không bao giờ. Bên gọi cũng đang chờ một `ping` của nó thì để
        dòng đi tiếp cho bên gọi (board đúng là còn sống), phần sổ do _answered giữ."""
        if not self._strays or "ping" in self._pending or not self._PONG.fullmatch(text):
            return False
        self._strays -= 1
        return True

    def _cold(self, words: list) -> bool:
        """Mạch lệnh `words` sắp ghi có phải mồi trước không: có lệnh bấm / phím / gõ, hoặc bắt đầu bằng lệnh di chuột; cổng đã im quá PRIME_IDLE; không đang giữa cử chỉ."""
        return bool(self.PRIME_IDLE) and not self._held and (any(w in self.ONCE for w in words) or words[:1] in (["home"], ["move"])) \
            and not 0 <= time.time() - self._io_at <= self.PRIME_IDLE

    def _prime(self, words: list):
        """Gửi `ping` tới khi vừa nhận được một «pong», tối đa PRIME_TRIES lần. Chỉ gọi từ _begin, khi sổ _pending TRỐNG: không câu trả lời nào của lệnh trước còn có thể
        về trong lúc chờ. `ping` không vào sổ, không đặt _owed / _sent_at; nó vẫn là một dòng board đếm (_wrote). Không ném lỗi: cổng hỏng thì lệnh thật ngay sau tự báo."""
        for n in range(1, self.PRIME_TRIES + 1):
            got = why = ""
            try:
                base, self._base = self._base, None     # (ghi lỗi giữa chừng → mất mốc, như mọi lần ghi — xem _begin)
                self._wrote, self.primes, self._strays = self._wrote + 1, self.primes + 1, self._strays + 1
                self.ser.write(b"ping\n")
                self.ser.flush()
                self._io_at, self._base = time.time(), base
                got = next((x for x in self._lines(time.time() + self.PRIME_WAIT, prime=True) if self._PONG.fullmatch(x)), "")
                self.ser.timeout = 2.0
            except Exception as e:
                why = "cổng serial lỗi (%s)" % e.__class__.__name__
            if got == "pong":
                break
            self.primes_lost += 1                       # (mẩu «ong» cũng là mất: số đo chỉ bảo đảm sau một câu trả lời nguyên vẹn)
            out = bool(why) or n == self.PRIME_TRIES
            self.primes_out += out
            if self.on_unsure is not None:
                try:
                    self.on_unsure("lệnh mồi trước «%s»: lần %d/%d %s → %s" % (
                        " + ".join(dict.fromkeys(words)), n, self.PRIME_TRIES, why or "không có «pong» trong %g giây" % self.PRIME_WAIT if not got else "«pong» về bị cụt",
                        "thôi mồi, vẫn gửi lệnh như thường" if out else "mồi lại"))
                except Exception:
                    pass
            if out:
                break
        self._sweep()                                   # dòng lạ về cùng lúc với «pong» là có TRƯỚC lệnh thật → ghi sổ rồi bỏ, không để nó bị đọc thành câu trả lời của lệnh thật

    def _sweep(self):
        """Dọn hàng chờ đọc trước khi gửi lệnh mới: không chờ gì, và mọi câu trả lời đã về đều được GHI SỔ rồi mới bỏ (xoá trắng bộ đệm thì sổ tưởng chúng
        còn sắp tới). Dòng mới về một nửa mà còn lệnh chưa được trả lời thì giữ lại, đọc tiếp sau; không còn thì là mẩu log → bỏ."""
        try:
            n = self.ser.in_waiting
            if n:
                self._rx += self.ser.read(n)
        except Exception:                   # không đếm / đọc được: không vì thế mà lệnh kế (có thể là lệnh NHẢ nút) không được gửi; cổng chết thì write() báo
            self.ser.reset_input_buffer()
        for _ in self._lines(0.0):
            pass
        if not self._pending:
            self._rx = b""

    @staticmethod
    def _clean(cmd: str) -> str:
        """Một lệnh = MỘT dòng chữ ASCII in được. Xuống dòng lẫn trong tham số sẽ thành một lệnh thứ hai chạy mù
        trên board (vd tên app «Settings\\nclick» = bấm chuột bừa); chữ có dấu thì firmware gõ ra rác."""
        cmd = str(cmd).strip()
        if not cmd or any(not (32 <= ord(ch) <= 126) for ch in cmd):
            raise ValueError("lệnh gửi xuống board chỉ được gồm chữ không dấu, số, ký hiệu thường trên MỘT dòng")
        return cmd

    @staticmethod
    def _is_reply(line: str) -> bool:
        return line.startswith(("OK", "ERR", "pong", "NAME "))

    # Sau khi NHẢ nút chuột (bấm, nhả sau vuốt / giữ): chờ ít nhất chừng này giây rồi mới cho con trỏ DI XA (ghim về góc «home», «move»).
    # Đo thật (Cài đặt iPhone 8, bấm dòng «Wi-Fi» ngay sau khi mở lại app, rồi cất con trỏ về góc như mọi lần đọc màn hình): di liền sau cú
    # bấm → iOS hiểu cú bấm thành cú KÉO VĂNG (trang trôi tuột xuống cuối, trang mới không mở) 0/2 lần bấm đầu ăn; nghỉ 0,5 s → 2/2.
    AFTER_RELEASE = 0.5
    _released_at = 0.0

    _homed_at = None    # lúc board báo xong lệnh «home» gần nhất mà SAU ĐÓ chưa gửi lệnh nào khác (trừ hỏi trạng thái); None = con trỏ có thể ở chỗ khác

    def at_corner(self, rest: float = 0.3) -> bool:
        """Con trỏ đã nằm yên ở góc từ ít nhất `rest` giây trước (bước trước vừa cất nó đi, từ đó chưa có lệnh nào có thể đụng tới nó) — ghim góc lần
        nữa thì khỏi phải chờ nó lướt về (xem nav anchor)."""
        return self._homed_at is not None and time.time() - self._homed_at >= rest

    def _begin(self, data: str, urgent: bool = False):
        if self.lost:                       # cổng đã đóng: lệnh chắc chắn không đi đâu cả → không tính là đã gửi
            raise serial.SerialException(self.lost)
        words = [c.split(" ", 1)[0] for c in data.split("\n") if c.strip()]
        if self._wake_due and not urgent and any(w in ("home", "move", "click", "rclick", "down") for w in words):
            self.settle()                   # (chỉ có sau cú bấm `--wake none`) báo lại «đã nhả» TRƯỚC thao tác chuột này
        if any(w in ("click", "rclick", "down") for w in words):
            self.presses += 1               # đếm TRƯỚC khi ghi: ghi xong mà cổng lỗi thì lệnh vẫn có thể đã tới iPhone
        gap = self.MIN_GAP - (time.time() - self._sent_at)
        if words and words[0] in ("home", "move") and not urgent:
            gap = max(gap, self.AFTER_RELEASE - (time.time() - self._released_at))
        if gap > 0 and not urgent:          # lệnh NHẢ chuột thì gửi ngay, không chờ nhịp (không để điều gì chen vào trước nó)
            time.sleep(gap)
        if not urgent and any(w in ("click", "rclick", "up") for w in words):    # (lệnh nhả GỬI LẠI — urgent — không tính: không làm chậm thêm)
            self._released_at = time.time() + 0.05 * len(words)      # (ước lúc board chạy tới lệnh nhả trong mạch lệnh)
        if self._owed and not urgent:
            # Lệnh trước chưa trả lời: chờ board im hẳn (tối đa 1,5s) để câu trả lời muộn của nó tới và bị bỏ đi
            # TRƯỚC khi gửi lệnh mới — nếu không nó sẽ bị đọc thành câu trả lời của lệnh mới.
            end, quiet = time.time() + 1.5, time.time() + 0.25
            while time.time() < min(end, quiet):
                if next(self._lines(time.time() + 0.05), None) is not None:
                    quiet = time.time() + 0.25
        cold = not urgent and self._cold(words)     # (xét TRƯỚC khi dọn hàng chờ: dòng dọn ra đã tới từ lúc nào không biết)
        self._sweep()
        if cold and not self._pending:      # Sổ còn lệnh chưa được trả lời → không mồi: «pong» khi đó chỉ về sau câu muộn của lệnh trước, chờ nó là đổi giờ gửi và cách đọc của lệnh thật
            t = time.time()
            self._prime(words)
            if any(w in ("click", "rclick", "up") for w in words):
                self._released_at += time.time() - t        # (mốc AFTER_RELEASE ở trên ước từ trước khi mồi)
        if any(w not in ("ping", "status") for w in words):
            self._homed_at = None           # (lệnh «home» này được board báo xong thì send() ghi lại)
            self._extra = ()
            self._at = (self._base, time.time(), self._raw_n)
        self._pending = (*self._pending, *words)[-64:]      # (ghi TRƯỚC khi gửi: ghi lỗi giữa chừng thì lệnh vẫn có thể đã tới board)
        # Giai đoạn mua: dòng nào cũng làm mất mốc — ra khỏi đó thì lấy mốc mới (remark), không kết luận dựa trên những dòng đã ghi lúc mua.
        base, self._base = self._base if self._free() else None, None      # (ghi lỗi giữa chừng: không biết mấy dòng đã đi → cũng không còn mốc)
        self._wrote += len(words)                           # ngoài lệnh mồi, chỗ DUY NHẤT ghi ra cổng; đếm như firmware: mỗi dòng không rỗng là một lệnh
        for w in words:
            self._held = w == "down" or self._held and w not in ("up", "click", "rclick")
        self.ser.write(data.encode("ascii"))
        self.ser.flush()
        self._io_at = time.time()
        self._base = base

    def send(self, cmd: str, wait: float = 0.5) -> str:
        """Gửi 1 lệnh, trả dòng phản hồi của nó ("" nếu hết `wait` giây mà không có câu trả lời nào CHẮC là của nó).

        Trả về NGAY khi thấy dòng trả lời của chính lệnh này ("OK <lệnh>…") — không chờ thêm. "ERR…" không mang
        tên lệnh: nó chỉ được coi là của lệnh này khi không còn lệnh nào trước đó «nợ» câu trả lời (xem _pending). Các dòng
        khác (câu trả lời muộn của lệnh trước, dòng log của board) bị bỏ qua trong lúc chờ. Hết giờ: trả dòng
        LẠ cuối cùng nếu có (để bên gọi biết board có nói gì đó), còn «OK của lệnh khác» / «ERR mơ hồ» thì KHÔNG
        được trả về như thể là của lệnh này → trả "" (bên gọi coi là «không rõ đã chạy hay chưa»).
        Ngoài giai đoạn mua, lệnh thao tác (trừ `type`) hết giờ mà bộ đếm lệnh của board chứng minh nó đã chạy → trả «OK <lệnh>» như thường (xem _ran).
        `wait` = tối đa bao lâu chờ (tối thiểu 0.5s). Lệnh chạy lâu (gõ chuỗi dài, di chuột xa) chỉ trả lời
        SAU khi làm xong → phải truyền `wait` đủ lớn, nếu không sẽ tưởng «không phản hồi» khi board còn đang làm."""
        cmd = self._clean(cmd)
        word = cmd.split(" ", 1)[0]
        want = self.REPLY.get(word, ("OK " + word,))
        self._begin(cmd + "\n")
        owed, odd = self._owed, ""
        self._owed = True                   # cho tới khi thấy đúng câu trả lời của lệnh này
        try:
            for line in self._lines(time.time() + max(0.5, wait)):
                if line.startswith(want):
                    self._owed = False
                    if word == "home":
                        self._homed_at = time.time()
                    return line
                if line.startswith("ERR") and not owed and self._left == 1:
                    self._owed = False
                    return line             # không lệnh nào trước đó còn nợ → ERR này là của lệnh vừa gửi
                if not self._is_reply(line):
                    odd = line
        finally:
            self.ser.timeout = 2.0
            self._sent_at = time.time()
        if word in self._HID and self._ran([cmd]):
            if word == "home":
                self._homed_at = time.time()
            return "OK " + (cmd if word == "key" else word)
        return odd

    def wait_connected(self, timeout: float = 15.0) -> bool:
        """Chờ tới khi iPhone kết nối HID ổn định."""
        end = time.time() + timeout
        while time.time() < end:
            if "ble=connected" in self.status():
                return True
            time.sleep(1)
        return False

    cancel = None       # () → bên gọi muốn CẮT việc đang làm (chỉ thao tác tay đặt — xem Nav.cancel); None = không ai cắt

    # Lệnh mà chạy HAI lần là khác hẳn chạy một lần (bấm đôi, gõ đôi, «mở Spotlight» lần hai là đóng nó) → không gửi lại khi không rõ. Các lệnh còn lại
    # (home, move, up, hỏi trạng thái) không bấm / gõ gì; con trỏ lệch vì một lệnh `move` chạy hai lần thì Nav nhìn ảnh rồi chỉnh.
    ONCE = ("click", "rclick", "down", "key", "combo", "type")

    def do(self, cmd: str, retries: int = 3, wait: float = 0.5) -> str:
        """Gửi lệnh, tự chờ kết nối + thử lại nếu rớt. Lệnh bấm / gõ (ONCE) chỉ được gửi lại khi CHẮC CHẮN board đã từ chối chính nó."""
        once = cmd.strip().split(" ", 1)[0] in self.ONCE
        for _ in range(retries):
            r = self.send(cmd, wait=wait)
            if r.startswith("OK") or r == "pong" or (self.cancel is not None and self.cancel()):
                return r
            if self.refused(r) if once else ("not-connected" in r or r == ""):
                self.wait_connected(8)
                time.sleep(0.2)
                if once and self.ran_after_all(cmd):
                    return ""
                continue
            return r
        return r

    # tiện ích
    def ping(self):   return self.send("ping")
    def status(self): return self.send("status")

    def type(self, text: str) -> str:
        """Gõ chuỗi. Firmware gõ từng ký tự rồi mới trả "OK type N" nên chờ theo độ dài.
        KHÔNG gõ lại khi không rõ kết quả (phản hồi rỗng) — gõ trùng làm hỏng mật khẩu/OTP;
        chỉ thử lại khi board báo rõ "not-connected" (chắc chắn chưa gõ ký tự nào)."""
        return self.do("type " + text, wait=0.8 + 0.08 * len(text))

    def key(self, name: str):  return self.do("key " + name)

    def move(self, dx: int, dy: int):
        # firmware di ~1000 đơn vị/giây và chỉ trả lời khi di xong
        return self.do(f"move {dx} {dy}", wait=0.5 + max(abs(dx), abs(dy)) * 0.002)
    # Nhịp «nhích 1 đơn vị rồi về» — gửi SAU khi nhả nút (xem dưới). KHÔNG gửi ngay TRƯỚC cú bấm: con trỏ vừa nhúc nhích thì iOS chạy lại
    # hiệu ứng «trỏ vào nút» và cú bấm tới đúng lúc đó bị hộp thoại hệ thống BỎ QUA. Đo thật (hộp «konami.net» của eFootball trên iPhone 8,
    # lần bấm ĐẦU TIÊN có ăn không, 2 đợt): nhích rồi bấm liền 0/6 · bấm luôn không nhích (đứng yên 0,3–0,5 s) 7/8 · nhích, chờ 0,7 s rồi
    # bấm 6/7 · nhấn-giữ-nhả 1/4. Nút của game (Data Transfer…) ăn với mọi cách. (Trước đây nhịp này được gửi trước cú bấm để «đánh thức»
    # con trỏ đứng yên lâu — đo lại: con trỏ đứng yên ~4 s rồi bấm luôn vẫn ăn.) Bước «nếu thấy … thì bấm» bấm lại khi hộp chưa đóng.
    WAKE = ("move 1 0", "move -1 0")
    # Con trỏ vừa dừng trên nút → chờ chừng này giây cho hiệu ứng «trỏ vào nút» chạy xong rồi mới bấm (đợt đo 7/8 ở trên dùng 0,3–0,5 s).
    CLICK_DWELL = 0.5
    # Mỗi gói «di chuột» gửi lên iPhone đều mang kèm trạng thái nút. Nhích 1 đơn vị rồi về chỗ cũ NGAY SAU khi
    # nhả = gửi lại trạng thái «đã nhả» thêm 2 lần, phòng gói «nhả» bị rớt (chuột kẹt ở trạng thái nhấn thì mọi
    # thao tác sau đó thành kéo-thả). KHÔNG rung sau khi NHẤN: đã thử trên máy thật — iOS khi đó không còn coi
    # cú kéo là vuốt (lật trang hỏng 7/8 lần).
    def click(self) -> str:
        """Bấm chuột trái tại chỗ con trỏ đang đứng (đứng yên CLICK_DWELL giây rồi bấm, KHÔNG nhích trước — xem WAKE).
        Gửi ĐÚNG MỘT LẦN (không tự bấm lại khi mất phản hồi: bấm đôi còn tệ hơn không bấm)."""
        time.sleep(self.CLICK_DWELL)
        done, refused, _ = self.click_once()
        return "OK click" if done else "ERR not-connected" if refused else ""

    def click_once(self) -> tuple:
        """Gửi MỘT cú bấm (kèm WAKE theo CLICK_WAKE), không bao giờ gửi lại. Trả (đã bấm xong?, board CHẮC CHẮN từ chối chính lệnh bấm?, các dòng board
        trả lời). Cả hai đều False = không rõ, cú bấm CÓ THỂ đã chạy → bên gọi không được bấm lại."""
        if self.CLICK_WAKE != "now":
            return self.click_apart()
        cmds = ["click", *self.WAKE]
        r, own = self._burst(cmds, self.CLICK_ACK, need="OK click")
        # Từ chối: mọi lệnh của mạch đều có câu trả lời RIÊNG và câu của lệnh bấm là ERR. Thiếu một câu là không rõ: ERR thấy được có thể là của nhịp nhích
        # (Bluetooth rớt ngay SAU cú bấm) hay của lệnh trước tới muộn, còn «OK click» thì mất.
        done, refused = any(x.startswith("OK click") for x in r), not self._pending and len(own) == len(cmds) and self.refused(own[0])
        return done or not refused and self._ran(cmds), refused, r

    # Giữ nút chuột chừng này giây giữa «nhấn» và «nhả» của một cú bấm. 0 = dùng lệnh `click` của board như trước giờ (nhấn rồi nhả liền nhau, cách
    # vài mili giây). ĐỂ ĐO, chưa đổi mặc định: đêm 29-12 trên một máy ~20/28 cú bấm vào hộp hệ thống iOS không ăn dù con trỏ đúng đích — nghi cú
    # bấm quá ngắn. Phép đo cũ «nhấn-giữ-nhả 1/4 ăn» (xem WAKE) dùng hold(), vốn NHÍCH con trỏ ngay trước khi nhấn, nên không nói gì về việc giữ.
    # Đặt cho riêng một lần chạy tay: `farm run … --press 0.1`.
    CLICK_HOLD = 0.0

    # Nhịp WAKE sau một cú BẤM (lệnh `click` và press(); vuốt / bấm giữ không đổi). ĐỂ ĐO, chưa đổi mặc định: nghi cú nhích gửi sát sau khi nhả làm
    # hộp hệ thống iOS bỏ cú bấm (CHƯA chứng minh). "now" = liền một mạch với lệnh nhả như trước giờ; "late" = nhả xong nghỉ WAKE_LATE giây mới gửi;
    # "none" = không gửi sau cú bấm. Đặt cho riêng một lần chạy tay: `farm run … --wake late`.
    CLICK_WAKE = "now"
    WAKE_MODES = ("now", "late", "none")
    WAKE_LATE = 0.4
    # Cú bấm late / none vừa rồi chưa được báo lại «đã nhả» (và board chưa xác nhận nhịp báo lại đó). Gửi lại lệnh `up` không thay được: board nghĩ nút đã nhả thì `up` không phát gói nào lên iPhone
    # (thư viện chỉ gửi khi trạng thái nút ĐỔI), chỉ gói di chuột mới mang trạng thái nút. Mà gói đầu của «home» là một cú nhảy 127 đơn vị — nếu gói nhả
    # đã rớt thì nhả và nhảy đi tới cùng lúc. Nên _begin() nhích 1 đơn vị trước đã, rồi mới cho thao tác chuột kế tiếp đi.
    _wake_due = False

    _up_due = False         # …và cả lệnh `up` của cú bấm đó (--press) cũng chưa được board xác nhận → lần báo lại phải kèm `up`

    def _ask(self, cmds: list, urgent: bool = False) -> tuple:
        """Gửi `cmds` liền mạch rồi đọc tới khi CHẮC đã có câu trả lời của từng lệnh. Trả (own, seen): own = đúng len(cmds) câu trả lời của chính các
        lệnh này, None nếu không chắc; seen = mọi dòng đã thấy. Khác burst(): không đếm số dòng — câu trả lời MUỘN của lệnh trước (ERR không mang tên
        lệnh, «OK move»…) không bị nhận là của lệnh này, cũng không chiếm chỗ câu trả lời thật tới sau nó (xem _pending)."""
        self._begin("".join(self._clean(c) + "\n" for c in cmds), urgent)
        seen = []
        try:
            while self._pending:
                line = next((x for x in self._lines(time.time() + self.CLICK_ACK) if self._is_reply(x)), None)
                if line is None:
                    break
                seen.append(line)
        finally:
            self.ser.timeout = 2.0
            self._sent_at = time.time()
            self._owed = bool(self._pending)
        return (None if self._pending or len(seen) < len(cmds) else seen[-len(cmds):]), seen

    def click_apart(self) -> tuple:
        """MỘT lệnh `click` không kèm WAKE trong mạch, rồi WAKE theo CLICK_WAKE (late / none). Không gửi lại lệnh bấm. Trả (đã bấm xong?, board CHẮC CHẮN
        từ chối chính lệnh bấm?, các dòng board trả lời). Cả hai đều False = không rõ → bên gọi không được bấm lại."""
        done = refused = False
        seen = []
        try:
            own, seen = self._ask(["click"])
            at = self._at
            done = own is not None and own[0].startswith("OK click")
            refused = own is not None and "not-connected" in own[0]
        finally:                                                             # cổng lỗi lúc chờ trả lời: lệnh bấm có thể đã tới iPhone
            due = self._pending.count("click")
            late = self._wake_after(refused)
        if not done and due and sum(x.startswith("OK click") for x in late) >= due:      # «OK click» tới muộn, lẫn vào lượt đọc của WAKE
            done = True
        woke = self.CLICK_WAKE == "late"                                     # ("none": nhịp WAKE chưa gửi, còn nợ)
        if not refused and (not done or woke and self._wake_due) and self._ran(["click", *(self.WAKE if woke else ())], at):
            done, self._wake_due = True, not woke                            # chứng minh được = nhịp WAKE đã gửi cũng đã chạy
        return done, refused, seen + late

    def _wake_after(self, refused: bool) -> list:
        """Phần WAKE của CLICK_WAKE = late / none, gọi ngay sau khi lệnh nhả đã gửi xong ("now": đã gửi trong mạch → không làm gì). `refused` = board
        từ chối chính lệnh nhấn: chưa nhấn gì nên không cần. Trả các dòng board trả lời."""
        if refused or self.CLICK_WAKE == "now":
            return []
        self._wake_due = True
        if self.CLICK_WAKE == "none":
            return []
        try:
            time.sleep(self.WAKE_LATE)
        finally:                                                             # bị ngắt giữa quãng nghỉ vẫn báo «đã nhả»
            seen = self._nudge(urgent=True)                                  # urgent: không để _begin kéo quãng nghỉ thành AFTER_RELEASE
        return seen

    def _nudge(self, urgent: bool = False) -> list:
        """Gửi nhịp «đã nhả» còn thiếu. Dấu _wake_due chỉ được xoá khi board xác nhận TỪNG lệnh của nhịp; bị từ chối, im lặng, cổng lỗi → dấu còn đó
        (báo lại trước thao tác chuột kế / hết lần chạy). Trả các dòng board trả lời."""
        # Lệnh trước còn thiếu câu trả lời → kèm `status` (không gửi gì lên iPhone): nó được trả lời nghĩa là mọi câu trả lời trước nó đã tới hết, khỏi báo oan
        # «không xác nhận» chỉ vì một dòng cũ bị rơi.
        cmds = (["up"] if self._up_due else []) + list(self.WAKE) + (["status"] if self._pending else [])
        good, self._wake_due = False, False                                  # (gỡ tạm: chính nhịp này cũng đi qua _begin)
        try:
            own, seen = self._ask(cmds, urgent)
            good = own is not None and all(x.startswith(self.REPLY.get(c, ("OK " + c.split(" ")[0],))) for x, c in zip(own, cmds))
        finally:
            self._wake_due = not good
            self._up_due = self._up_due and not good
        return seen

    def settle(self) -> bool:
        """Cú bấm late / none còn thiếu nhịp «đã nhả» → gửi bây giờ (không sớm hơn AFTER_RELEASE sau khi nhả). Trả: không còn thiếu gì?"""
        if self._wake_due:
            self._nudge()
        return not self._wake_due

    def wake_end(self) -> bool:
        """Hết lần chạy có `--wake`: báo «đã nhả» nếu còn thiếu, rồi xoá dấu — lần chạy sau trên cùng phiên không gửi thêm lệnh nào."""
        try:
            return self.settle() or self._ran(self.WAKE)
        except Exception:                                                    # cổng lỗi: báo cho người đo, không che lỗi / kết quả của lần chạy
            return False
        finally:
            self._wake_due = self._up_due = False

    def press(self, seconds: float) -> tuple:
        """MỘT cú bấm có giữ: `down` → giữ `seconds` giây → `up` kèm WAKE. KHÔNG nhích con trỏ trước khi nhấn (khác hold()). Lệnh nhấn gửi đúng MỘT
        lần; lệnh nhả LUÔN được gửi, kể cả khi lệnh nhấn lỗi / mất phản hồi giữa chừng. Không chờ «OK down» lâu hơn quãng giữ: board trả lời
        muộn thì vẫn nhả đúng giờ (chờ thêm là thành bấm giữ). Trả (câu trả lời của lệnh nhấn | "" nếu không thấy, board đã báo nhả xong?).
        CLICK_WAKE = late / none: `up` gửi một mình, WAKE theo _wake_after().

        Quãng giữ tính từ lúc lệnh nhấn ĐÃ RA KHỎI cổng, không phải từ lúc gọi hàm: _begin() có thể đứng chờ (nhịp MIN_GAP, câu trả lời lệnh trước
        còn nợ) rồi mới ghi — tính từ trước đó thì hết giờ giữ ngay khi vừa nhấn. Không đọc bằng burst(): hạn chờ của nó tính lại sau mỗi dòng log của
        board (quãng giữ bị kéo dài). Đo bằng perf_counter: time.time() trên Windows nhảy ~16 ms một lần, sleep() có thể dậy sớm một nhịp."""
        keep = max(0.0, float(seconds))
        r, u = [], []
        try:
            self._begin("down\n")
            at = self._at
            t0 = time.perf_counter()                                        # đã write + flush xong
            try:
                while not r:
                    left = t0 + max(0.02, keep) - time.perf_counter()
                    if left <= 0:
                        break
                    line = next(self._lines(time.time() + left), None)
                    if line is not None and self._is_reply(line) and not self._pending:
                        r.append(line)                                       # (chỉ nhận dòng CHẮC là của lệnh nhấn — xem _pending)
            finally:
                self.ser.timeout = 2.0
                self._sent_at = time.time()
                self._owed = not r
            while True:
                left = t0 + keep - time.perf_counter()
                if left <= 0:
                    break
                time.sleep(left)
        finally:
            refused = bool(r) and "not-connected" in r[0]                    # lệnh nhấn bị từ chối: chưa nhấn gì → khỏi chờ nối lại để nhả
            try:
                for last in (False, True):
                    try:
                        u = u + (self.burst(["up", *self.WAKE], wait=self.CLICK_ACK, urgent=True) if self.CLICK_WAKE == "now" else
                                 self._ask(["up"], urgent=True)[1])
                    except Exception:                                        # cổng lỗi đúng lúc nhả: gửi lại một lần rồi mới để lỗi nổi lên
                        if last:
                            raise
                        continue
                    if refused or last or any(x.startswith("OK up") for x in u):
                        break
                    if any("not-connected" in x for x in u):                 # Bluetooth rớt đúng lúc đang giữ: chờ nối lại rồi mới nhả được
                        try:
                            self.wait_connected(8)
                        except Exception:
                            pass
                self._released_at = time.time()                              # như lệnh `click`: vừa nhả thì khoan di xa (AFTER_RELEASE)
                self._owed = self._owed or not r                             # chưa thấy trả lời của lệnh nhấn → câu muộn có thể còn tới
            finally:
                self._up_due = self.CLICK_WAKE != "now" and not refused and not any(x.startswith("OK up") for x in u)
                u = u + self._wake_after(refused)
        down = next((x for x in r + u if x.startswith("OK down")), r[0] if r else "")      # («OK down» tới muộn có thể lẫn vào lượt đọc sau)
        up = any(x.startswith("OK up") for x in u)
        woke = self.CLICK_WAKE == "late"
        if not refused and (not (down.startswith("OK down") and up) or woke and self._wake_due) \
                and self._ran(["down", "up", *(self.WAKE if woke else ())], at):               # (chỉ hỏi sau khi đã nhả xong)
            down, up, self._up_due, self._wake_due = "OK down", True, False, self.CLICK_WAKE == "none"
        return down, up

    # Chờ board báo «OK click» tối đa chừng này giây kể từ dòng trả lời cuối. Đo thật 2026-12-16 (vòng 60 phút, eFootball): 1/18 lượt cú bấm
    # «Shop» ĐÃ tới máy (ảnh lỗi: thẻ Shop đã mở) mà chưa thấy «OK click» sau 1,0 s → bước bị coi là «không rõ đã bấm chưa», đơn dừng oan.
    # Chỉ CHỜ lâu hơn — không gửi lại lệnh bấm (bấm đôi còn tệ hơn); lúc bình thường board trả lời ngay nên không chậm thêm. Nguyên nhân
    # (phản hồi tới muộn) mới là suy đoán hợp lý nhất: thông báo lỗi nay ghi kèm board đã trả lời gì để lần sau biết chắc.
    CLICK_ACK = 3.0

    def down(self):   return self.do("down")
    def up(self):     return self.do("up")

    def hold(self, seconds: float = 1.0) -> bool:
        """BẤM GIỮ tại chỗ con trỏ đang đứng rồi nhả. Luôn gửi lệnh nhả, kể cả khi có lỗi giữa chừng."""
        r = []
        try:                                # kể cả lệnh «nhấn» lỗi giữa chừng (đã ghi ra cổng) cũng phải có lệnh nhả
            r = self.burst([*self.WAKE, "down"], wait=1.0)
            at = self._at
            time.sleep(max(0.0, seconds))
        finally:
            u = self.burst(["up", *self.WAKE], wait=1.0, urgent=True)
            if not any(x.startswith("OK up") for x in u):
                if any("not-connected" in x for x in u):     # Bluetooth rớt đúng lúc đang giữ: chờ nối lại rồi mới nhả được
                    try:
                        self.wait_connected(8)
                    except Exception:
                        pass
                u = self.burst(["up", *self.WAKE], wait=1.0, urgent=True)
        return any(x.startswith("OK down") for x in r) and any(x.startswith("OK up") for x in u) or self._ran(["down", "up"], at)

    RELEASE_AGAIN = (0.12, 0.25)    # sau cú kéo: nghỉ từng quãng này (giây) rồi gửi lại trạng thái «đã nhả»

    def swipe(self, dx: int, dy: int) -> bool:
        """VUỐT từ chỗ con trỏ đang đứng: nhấn → kéo (dx,dy) → nhả, LIỀN MỘT MẠCH. Nếu nhấn rồi nửa giây
        sau mới kéo (gửi từng lệnh) thì iOS coi là bấm giữ chứ không phải vuốt.

        Lệnh NHẢ được gửi lại thêm vài lần, cách quãng. Lý do (gặp trên máy thật, ~1/4 số lần ở một board):
        cú kéo dài làm board gửi dồn dập hàng trăm gói Bluetooth, hàng chờ đầy, và gói «nhả» đi ngay sau đó bị
        RỚT cùng các gói nhích kèm theo → iPhone tưởng ngón tay vẫn đang giữ, trang bị kẹt lưng chừng cho tới
        thao tác chuột kế tiếp. Chờ hàng chờ vơi rồi báo «đã nhả» lần nữa thì hết; gói đầu đã tới nơi thì các
        lần sau vô hại (nhả một nút đang nhả = không có gì xảy ra)."""
        cmds = [*self.WAKE, "down", f"move {int(dx)} {int(dy)}", "up", *self.WAKE]
        r = []
        try:
            r = self.burst(cmds, wait=1.0 + max(abs(dx), abs(dy)) * 0.002)
            at = self._at
        finally:                            # lệnh chính lỗi giữa chừng (cổng rớt…) vẫn thử nhả nút thêm vài lần
            for pause in self.RELEASE_AGAIN:
                time.sleep(pause)
                try:
                    self.burst(["up", *self.WAKE], wait=0.6, urgent=True)
                except Exception:
                    pass
        if any(x.startswith("OK up") for x in r) and len(r) == len(cmds) and all(x.startswith("OK") for x in r):
            return True
        return self._ran(cmds, at)          # board không xác nhận đủ mạch chính (nhất là lệnh nhả) → «không chắc», trừ khi bộ đếm chứng minh được

    def burst(self, cmds: list, wait: float = 1.0, urgent: bool = False) -> list:
        """Gửi NHIỀU lệnh trong một lần ghi để board chạy LIỀN MẠCH (không có khoảng nghỉ giữa các lệnh như
        khi gửi từng lệnh). Cần cho cử chỉ: «nhấn → kéo → nhả» mà cách quãng thì iOS coi là bấm giữ chứ không
        phải vuốt. Trả danh sách phản hồi (đủ số lệnh thì dừng, hoặc hết `wait` giây kể từ dòng cuối).
        KHÔNG tự gửi lại."""
        return self._burst(cmds, wait, urgent)[0]

    def _burst(self, cmds: list, wait: float, urgent: bool = False, need: str = "") -> tuple:
        """Phần gửi + đọc của burst(). Trả (out, own): own = những dòng trong `out` CHẮC là của chính các lệnh này (tới khi mọi lệnh trước đã được trả lời).
        `need`: đủ số dòng rồi mà chưa có dòng nào bắt đầu bằng `need`, sổ lại còn lệnh chưa được trả lời → câu trả lời muộn của lệnh trước đã chiếm chỗ:
        đọc tiếp cho tới khi hết nợ / hết `wait` giây không có dòng nào."""
        cmds = [self._clean(c) for c in cmds]
        self._begin("".join(c + "\n" for c in cmds), urgent)
        out, own = [], []
        try:
            while len(out) < len(cmds) or (need and self._pending and not any(x.startswith(need) for x in out)):
                line = next(self._lines(time.time() + wait), None)     # còn lệnh đang chạy (di chuột dài) → chờ tiếp
                if line is None:
                    break
                if self._is_reply(line):                               # dòng log của board không tính là câu trả lời
                    out.append(line)
                    if self._left <= len(cmds):
                        own.append(line)
        finally:
            self.ser.timeout = 2.0
            self._sent_at = time.time()
            self._owed = len(out) < len(cmds)
        return out, own

    def close(self):
        try: self.ser.close()
        except Exception: pass


def repl(port: str | None):
    try:
        h = Hands(port)
    except Exception as e:
        print("Lỗi:", e); return
    print(f"Đã nối {h.port}. Gõ lệnh firmware (q để thoát).")
    print("Thử:  status  |  type xin chao  |  key enter  |  move 50 0  |  click")
    # đọc dòng BOOT nếu có
    try:
        h.ser.timeout = 0.5
        boot = h.ser.readline().decode("utf-8", "ignore").strip()
        if boot: print("  <", boot)
        h.ser.timeout = 2.0
    except Exception:
        pass
    while True:
        try:
            cmd = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if cmd in ("q", "quit", "exit"): break
        if not cmd: continue
        print("  <", h.send(cmd))
    h.close()
    print("Thoát.")


if __name__ == "__main__":
    port = sys.argv[1] if len(sys.argv) > 1 else None
    repl(port)
