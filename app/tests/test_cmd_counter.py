#!/usr/bin/env python3
"""
Câu trả lời của board mất / cụt trên đường về mà bộ đếm lệnh `cmds=` chứng minh board đã xử lý dòng lệnh → «đã chạy» (Hands._ran); không chứng minh được → vẫn
«không rõ» y như trước. Kèm bước `tap_if` ngoài giai đoạn mua nhìn lại sau một kết quả «không rõ» khi `repeat` khai ở bước.

Board giả đếm Y NHƯ handle() của firmware (app/firmware/esp32_hid): mọi dòng không rỗng, kể cả `status` / dòng bị ERR, cộng TRƯỚC khi xét. Đồng hồ giả.

Giai đoạn MUA: bộ đếm KHÔNG được dùng, không một câu `status` nào thêm — so từng lệnh, từng giây, từng lời với bản gốc trong hai tiến trình riêng (mục 12).

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_cmd_counter.py
    … test_cmd_counter.py --pair <thư mục app> <từ> <tới>      (tiến trình con của mục 12: chạy các kịch bản mua với mã ở <thư mục app>, in mỗi kịch bản một dòng JSON)
"""
from __future__ import annotations
import contextlib, gc, importlib.util, io, json, os, random, shutil, subprocess, sys, tarfile, tempfile, types

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path[:0] = [sys.argv[2] if sys.argv[1:2] == ["--pair"] else APP, HERE]
import hands
import stepexec
import test_late_reply as L
from hands import Hands

Count = getattr(hands, "Count", None)          # (bản gốc — tiến trình con của mục 12 — chưa có)
PASS = FAIL = 0
ORIGIN = "e424658"                  # bản chạy trước thay đổi này (đối chiếu «mọi câu trả lời nguyên vẹn»)


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✅", name)
    else:
        FAIL += 1
        print("  ❌", name, "→", ctx)


class Board:
    """Cổng serial + firmware giả. `plan(n, lệnh)` → điều xảy ra với dòng thứ n:
      gone: dòng không tới board (không đếm) · junk: board nhận thêm một dòng rác ngay trước dòng này — đếm thêm, trả «ERR cmd?» ("mute": câu đó mất) · reboot: board khởi động lại ngay trước dòng này, dòng mất (boot: dòng BOOT có về không)
      lost / cut (bỏ mấy chữ đầu) / tail (bỏ mấy chữ cuối) / late (giây) / text (thay hẳn) / log: câu trả lời · hang: board đứng chừng ấy giây.
    `off` = các quãng (từ, tới) Bluetooth mất. `fate` = số lần mỗi dòng ĐÃ chạy thật, theo thứ tự ghi.
    Lệnh mồi `ping` (Hands._prime): board đếm và trả «pong» như firmware, nhưng không nằm trong `sent` / `fate` và không chiếm số thứ tự của `plan` → cùng một kịch bản lỗi thì
    bản có mồi và bản không mồi gặp cùng lỗi trên cùng lệnh. Có trong nhật ký cổng `c.log` (bỏ bằng no_ping()); `pings` = số lần; `pongs(k)` → {lost, late, cut, gone} của `ping` thứ k."""
    pongs = staticmethod(lambda k: {})
    pings = 0

    def __init__(self, clock, plan=None, off=(), form=None):
        self.c, self.plan, self.off, self.form = clock, plan or (lambda n, w: {}), off, form or (lambda s: s)
        self.timeout, self.q, self.way, self.free, self.last, self.hit = 2.0, b"", [], 0.0, 0.0, None
        self.sent, self.fate, self.cmds, self.rxerr, self.ovf, self.rst, self.t0, self.dead = [], [], 9000, 0, 0, "poweron", clock.t - 500, False

    def ble(self, t): return not any(a <= t < b for a, b in self.off)

    def write(self, data):
        if self.dead:
            raise OSError("cổng serial rớt")
        self.c.log.append((round(self.c.t, 6), "gửi", data.decode()))
        for cmd in data.decode().split("\n"):
            if not cmd:
                continue
            if cmd == "ping":
                self.pings += 1
                how = self.pongs(self.pings) or {}
                if how.get("gone"):
                    continue
                self.cmds += 1
                self.free = max(self.free, self.c.t)
                if not how.get("lost"):
                    self.last = max(self.last, self.free + how.get("late", 0.0))
                    self.way.append((self.last, ("pong"[how.get("cut", 0):] + "\n").encode()))
                continue
            w, n = cmd.split(" ")[0], len(self.sent) + 1
            self.sent.append(cmd); self.fate.append(0)
            how = self.plan(n, w) or {}
            t = max(self.free, self.c.t) + how.get("hang", 0.0)
            if how.get("reboot"):
                self.cmds, self.t0, self.rst = 0, t, how["reboot"]
                if how.get("boot", True):
                    self.way.append((t, b"BOOT iPhoneFarm-00 fw=4 rst=%s\n" % self.rst.encode()))
                continue
            if how.get("gone"):
                self.rxerr += how.get("rxerr", 0)
                continue
            if how.get("junk"):
                self.cmds += 1
                if how["junk"] != "mute":
                    self.way.append((t, b"ERR cmd?\n"))
            self.cmds += 1
            took = 0.002 + (0.001 * max(abs(int(v)) for v in cmd.split(" ")[1:3]) if w == "move" else 0.05 if w in ("home", "combo") else 0.0)
            if w == "status":
                text = self.form("OK ble=%s fw=4 up=%d heap=150000 tot=320000 min=120000 blk=90000 rst=%s rxerr=%d ovf=%d drop=%d cmds=%d" % (
                    "connected" if self.ble(t) else "disconnected", t - self.t0, self.rst, self.rxerr, self.ovf, sum(a <= t for a, _ in self.off), self.cmds))
            elif self.ble(t) and w == "key" and cmd[4:] not in stepexec.KEYS:
                text = "ERR key?"
            elif self.ble(t):
                self.fate[-1] = 1
                if self.hit:
                    self.hit(cmd)                    # (iPhone giả nhận lệnh — mục 12)
                text = "OK " + (cmd if w == "key" else "type %d" % (len(cmd) - 5) if w == "type" else w)
            else:
                text, took = "ERR not-connected", 0.001
            self.free = t + took
            if how.get("log"):
                self.way.append((self.free, b"[D][BLE] conn interval 24\n"))
            text = how.get("text", text)[how.get("cut", 0):]
            text = text[:len(text) - how.get("tail", 0)]
            if not how.get("lost"):
                self.last = max(self.last, self.free + how.get("late", 0.0))          # trễ trên đường truyền không đổi thứ tự
                self.way.append((self.last, (text + "\n").encode()))

    _arrive, reset_input_buffer, flush, in_waiting, read = L.Board._arrive, L.Board.reset_input_buffer, L.Board.flush, L.Board.in_waiting, L.Board.read

    def count(self, *words): return sum(w.split(" ")[0] in words for w in self.sent)
    def ran(self, *words): return sum(f for w, f in zip(self.sent, self.fate) if w.split(" ")[0] in words)


def no_ping(log): return [x for x in log if x[1:] != ("gửi", "ping\n")]


class Screen(L.Screen):
    """Như L.Screen, chụp màn hình tốn giờ của CHÍNH đồng hồ `c` (bản gốc và bản mới mỗi bên một đồng hồ)."""
    def __init__(self, h, text, c): super().__init__(h, text); self.c = c
    def screenshot(self): self.c.t += 0.3; return {"txt": self.text()}


def rig(plan=None, off=(), form=None, mark=True, mods=(hands, stepexec), **attrs):
    """(đồng hồ, board, Hands thật, nav tối thiểu, nhật ký «không rõ»). `mark`: app đã hỏi `status` một lần (như lúc mở phiên) → có mốc; `plan` đếm dòng từ SAU đó."""
    c = L.Clock()
    mods[0].time = mods[1].time = c
    h = mods[0].Hands.__new__(mods[0].Hands)
    b = Board(c, None, off, form)
    h.ser, h._rx, h._sent_at, h.port = b, b"", 0.0, "GIA"
    for k, v in attrs.items():
        setattr(h, k, v)
    if mark:
        h.status()
        b.sent.clear(); b.fate.clear(); c.log.clear()
    b.plan = plan or b.plan
    log = []
    h.on_unsure, h.may_prove = log.append, lambda: True
    return c, b, h, types.SimpleNamespace(h=h), log


ONE = ("key space", "combo ctrl tab", "click", "rclick", "down", "up", "home", "move 5 0", "move -3 4")
INTACT = {"key space": "OK key space", "combo ctrl tab": "OK combo", "move 5 0": "OK move", "move -3 4": "OK move"}
first = lambda **how: (lambda n, w: how if n == 1 else {})


def clean(h): return h._pending == () and h._owed is False


def proven_tests():
    print("== 1. Lệnh ĐÃ chạy, câu trả lời mất / cụt / muộn → đúng như câu trả lời nguyên vẹn, không gửi lại gì ==")
    for name, how in (("mất hẳn", {"lost": True}), ("cụt 1 chữ đầu", {"cut": 1}), ("cụt 3 chữ đầu (chỉ còn tên lệnh)", {"cut": 3}),
                      ("về muộn 0,55 giây", {"late": 0.55}), ("về muộn 1,2 giây", {"late": 1.2}), ("board đứng 0,9 giây rồi mới làm", {"hang": 0.9}), ("thay bằng dòng lạ", {"text": "#@!"}),
                      ("mất + có dòng log chen vào", {"lost": True, "log": True})):
        bad = []
        for cmd in ONE:
            c, b, h, n, log = rig(first(**how))
            r = h.send(cmd)
            want = INTACT.get(cmd, "OK " + cmd)
            if r != want or b.ran(cmd.split(" ")[0]) != 1 or [w for w in b.sent if w != "status"] != [cmd] or not 2 <= b.count("status") <= 4 or not clean(h) \
                    or len(log) != 1 or "ĐÃ CHẠY" not in log[0] or (cmd == "home") != (h._homed_at is not None):
                bad.append((cmd, r, b.sent, h._pending, log))
        ok(not bad, "câu trả lời %s → «OK …», chỉ gửi thêm `status`" % name, bad[:2])
    c, b, h, n, log = rig(first(lost=True))
    r = [stepexec.hid(n, "key space", tries=1), stepexec.hid(n, "key enter")]
    ok(r == [(True, "", True)] * 2 and b.sent == ["key space", "status", "status", "key enter"] and len(log) == 1, "đơn thật 2027-01-01 (phím cách mất câu trả lời): hid() báo đã nhấn", (r, b.sent))
    # sổ sạch sau khi kết luận: lệnh KẾ bị từ chối thật vẫn nhận ra được là «chắc chắn chưa chạy» → chờ nối lại rồi gửi đúng một lần
    c, b, h, n, log = rig(first(lost=True), off=((1002.5, 1005.0),))
    h.send("key space"); c.t = 1002.6
    r = stepexec.hid(n, "key enter")
    ok(r == (True, "", True) and b.ran("key") == 2 and b.sent.count("key enter") == 2, "sau khi kết luận, ERR thật của lệnh kế vẫn là ERR chắc chắn (rớt rồi nối lại → gửi đúng một lần nữa)", (r, b.sent, b.fate))
    # h.do / h.move (di chuột, ghim góc): trước đây im lặng là gửi LẠI; nay biết đã chạy thì thôi
    c, b, h, n, log = rig(first(lost=True))
    h.do("home"); b.plan = lambda n, w: {"lost": w == "move"}
    h.move(50, 60)
    ok(b.count("home") == 1 and b.count("move") == 1, "ghim góc / di chuột mất câu trả lời mà board đã làm → không làm lần hai", b.sent)


def doubt_tests():
    print("== 2. Không chứng minh được → y như trước: «không rõ», không kết luận gì ==")
    silent = (False, "board không phản hồi (không rõ lệnh đã chạy hay chưa)", True)
    c, b, h, n, log = rig(first(gone=True))
    r = stepexec.hid(n, "key space")
    ok(r == silent and b.ran("key") == 0 and b.count("key") == 1 and "KHÔNG RÕ" in log[0] and "không khớp" in log[0] and "+2 / đã ghi 3" in log[0],
       "dòng lệnh KHÔNG tới board (bộ đếm hụt một) → vẫn «không rõ», không gửi lại", (r, b.sent, log))
    b.plan = lambda n, w: {"lost": w == "key"}
    r = stepexec.hid(n, "key tab")
    ok(r == (True, "", True) and clean(h), "…mốc được đặt lại ngay trong lượt hỏi đó: lệnh sau mất câu trả lời vẫn chứng minh được", (r, log))
    for name, plan in (("dòng lệnh mất + đường truyền báo lỗi khung", first(gone=True, rxerr=1)), ("lệnh chạy nhưng lỗi khung tăng", None)):
        c, b, h, n, log = rig(plan or first(lost=True))
        if plan is None:
            b.rxerr += 1
        r = h.send("key space")
        ok(r == "" and "trục trặc" in log[0], "%s → không kết luận" % name, (r, log))
    c, b, h, n, log = rig(first(lost=True))
    b.ovf += 1
    ok(h.send("click") == "" and "trục trặc" in log[0], "`ovf` đổi → không kết luận", log)
    c, b, h, n, log = rig(first(lost=True, junk="mute"))
    ok(h.send("key space") == "" and "không khớp" in log[0], "board đếm DƯ một dòng (rác trên đường truyền, câu ERR của nó cũng mất) → không kết luận", log)
    # dòng rác làm bộ đếm dư một + một dòng lệnh mất thật: hai sai số bù nhau. Câu ERR của dòng rác tố cáo nó, dù tới trước, trong hay sau lệnh
    got = []
    for plan in (lambda n, w: {"gone": w == "key", "junk": n == 3}, lambda n, w: {"gone": w == "key", "junk": n == 1 and w != "key"}, lambda n, w: {"gone": w == "key", "junk": w == "combo"}):
        c, b, h, n, log = rig(plan)
        if len(got):
            h.send("combo gui h")
        got.append((h.send("key space"), b.ran("key"), "ĐÃ CHẠY" in log[-1]))
    ok(got == [("", 0, False)] * 3, "dòng lệnh mất mà rác làm bộ đếm dư đúng một → không kết luận nhầm", got)

    print("  -- câu `status` hỏng --")
    for bad_form, name in ((lambda s: s[3:], "cụt đầu"), (lambda s: s[:-3], "cụt đuôi, mất trường cuối"), (lambda s: s.replace(" blk=90000", ""), "thiếu một trường"),
                           (lambda s: s.replace("cmds=", "cmd="), "lệch chữ"), (lambda s: s + " x", "thừa chữ")):
        if name == "cụt đuôi, mất trường cuối":
            bad_form = lambda s: s[:s.index(" cmds=")]
        got = []
        for many in (False, True):
            c, b, h, n, log = rig(first(lost=True))
            k = [0]

            def form(s, k=k, many=many, bad_form=bad_form):
                k[0] += 1
                return bad_form(s) if many or k[0] == 1 else s
            b.form = form
            got.append((h.send("key space"), b.count("status"), b.count("key"), many or clean(h)))
        ok(got == [("OK key space", 3, 1, True), ("", 4, 1, True)], "`status` %s: một lần → hỏi tiếp rồi kết luận; mọi lần → hỏi đúng 4 câu rồi thôi, «không rõ»" % name, got)
    # một chữ số của bộ đếm bị rơi: câu vẫn đúng dạng nhưng sai số → cặp liền nhau không khớp
    c, b, h, n, log = rig(first(lost=True))
    k = [0]
    b.form = lambda s: s if k.__setitem__(0, k[0] + 1) or k[0] != 1 else s[:-1]
    ok(h.send("key space") == "OK key space" and b.count("status") == 3, "`status` rơi mất một chữ số của bộ đếm → không dùng câu đó, hỏi thêm", (b.sent, log))
    c, b, h, n, log = rig(lambda n, w: {"lost": True})
    t = c.t
    ok(h.send("key space") == "" and b.sent == ["key space"] + ["status"] * 4 and c.t - t < 5 and h._base is None, "board im hẳn → 4 câu `status` rồi thôi", (b.sent, c.t - t))

    print("  -- board khởi động lại --")
    for boot in (True, False):
        c, b, h, n, log = rig(first(reboot="brownout", boot=boot))
        r = h.send("key space")
        ok(not r.startswith("OK") and b.count("key") == 1 and "khởi động lại" in log[0], "khởi động lại đúng lúc gửi lệnh (dòng BOOT %s) → không kết luận" % ("có về" if boot else "mất"), (r, log))
    # bộ đếm sau khởi động lại trùng đúng số cần có (rác trên đường truyền): `rst` / `up` / dòng BOOT vẫn chặn
    got = []
    for rst, up, boot in (("sw", 400, False), ("poweron", 0, False), ("poweron", 500, True)):
        c, b, h, n, log = rig(first(reboot=rst, boot=boot))
        real = b.write

        def write(data, b=b, real=real, rst=rst, up=up, c=c):
            k = data.startswith(b"key")
            real(data)
            if k:
                b.cmds, b.t0 = h._base_cmds + 1, c.t - up
        h._base_cmds = h._base.cmds
        b.write = write
        got.append((h.send("key space")[:2], "khởi động lại" in log[0]))
    ok(got == [("", True), ("", True), ("BO", True)], "…kể cả khi bộ đếm mới tình cờ trùng: `rst` đổi / `up` đi lùi / có dòng BOOT → không kết luận", got)

    print("  -- Bluetooth --")
    c, b, h, n, log = rig(first(lost=True), off=((1000.03, 1000.4),))      # rớt đúng lúc lệnh tới, nối lại ngay; câu ERR bị mất
    c.t = 1000.05
    ok(h.send("key space") == "" and b.ran("key") == 0 and "trục trặc" in log[0], "lệnh bị từ chối (ERR mất), Bluetooth nối lại ngay → `drop` đổi → không kết luận", (b.fate, log))
    c, b, h, n, log = rig(first(lost=True), off=((1000.2, 1020),))
    ok(h.send("key space") == "" and b.ran("key") == 1 and "mất kết nối" in log[0], "Bluetooth đang rớt lúc hỏi → không kết luận", log)
    c, b, h, n, log = rig(first(lost=True), off=((990.0, 1000.3),))        # mốc lấy lúc Bluetooth CHƯA nối: lệnh bị từ chối rồi mới nối, `drop` không đổi
    ok(h._base is None and h.send("key space") == "" and b.ran("key") == 0 and "chưa có mốc" in log[0], "câu `status` lúc Bluetooth chưa nối không được làm mốc", (b.fate, log))
    got = []
    for cut in (0, 2, 4, 8):                                              # câu từ chối về nhưng bị cụt đầu / không chắc của ai
        c, b, h, n, log = rig(first(text="ERR not-connected", cut=cut))
        if not cut:
            h._owed, h._pending = True, ("move",)
        got.append(h.send("key space") not in ("OK key space",) and "ERR" in log[0] and b.count("status") == 0)
    ok(all(got), "có dòng ERR (nguyên vẹn mà không rõ của lệnh nào, hoặc cụt đầu) → không hỏi, không kết luận", (got, log))
    c, b, h, n, log = rig(first(lost=True))
    ok(h.send("key f13") == "" and b.count("status") == 0 and b.ran("key") == 0, "lệnh sai dạng (board đếm rồi chê, câu chê mất) → «đã xử lý» không phải «đã chạy»", (b.sent, log))

    print("  -- mốc --")
    c, b, h, n, log = rig(first(lost=True), mark=False)
    ok(h.send("key space") == "" and b.sent == ["key space"] and "chưa có mốc" in log[0], "chưa có mốc nào → không gửi thêm câu nào, y như trước", (b.sent, log))
    # mốc sai (câu `status` muộn của lần hỏi trước bị đọc thành của lần này) + một dòng lệnh mất thật: hai sai số bù nhau
    c, b, h, n, log = rig(lambda n, w: {"late": 0.9} if n == 1 else {"late": 1.2} if n == 2 else {}, mark=False)
    h.status(); h._owed = False                                           # (_owed tắt: bỏ quãng chờ board im → câu muộn rơi đúng vào lần hỏi kế)
    r = h.status()
    late_mark = h._base
    b.plan = lambda n, w: {"gone": True} if w == "key" else {}
    r2 = h.send("key space")
    ok(r.startswith("OK ble=") and late_mark is None and r2 == "" and b.ran("key") == 0, "câu `status` muộn không được làm mốc → dòng lệnh mất ngay sau đó vẫn «không rõ»", (r, late_mark, r2, log))
    c, b, h, n, log = rig(lambda n, w: {"lost": w == "key", "gone": n == 1})
    h.status(); h.send("combo gui h"); h.status()                         # một câu `status` không tới board: sau một lệnh trả lời bình thường là lấy được mốc mới
    ok(h.send("key space") == "OK key space" and b.ran("key") == 1, "`status` mất trên đường → mốc mới lấy được ở lần hỏi sau", (b.sent, log))
    # ghi ra cổng lỗi giữa chừng: không biết mấy dòng đã đi → bỏ mốc; đầu bước kế hỏi lại
    c, b, h, n, log = rig()
    b.dead = True
    try: h.send("key tab")
    except OSError: pass
    b.dead, was = False, h._base
    h.remark()
    ok(was is None and h._base is not None and b.sent == ["status"], "cổng ném lỗi lúc ghi → bỏ mốc; remark() hỏi lại một câu", (was, b.sent))
    b.sent.clear(); h.remark(); h._forget(); gone = h._base
    ok(b.sent == [] and gone is None, "còn mốc → remark() không gửi gì; mở lại cổng (_forget) → bỏ mốc")
    c, b, h, n, log = rig()
    b.cmds, b.t0, b.rst, b.q = 0, c.t, "sw", b"BOOT iPhoneFarm-00 fw=4 rst=sw\n"      # board tự khởi động lại lúc rảnh, dòng BOOT nằm sẵn trong hàng chờ đọc
    h.send("key tab"); was = h._base; h.remark()
    b.plan = lambda n, w: {"lost": w == "key"}
    ok(was is None and b.sent == ["key tab", "status"] and h.send("key space") == "OK key space", "thấy dòng BOOT → bỏ mốc ngay; bước kế lấy mốc mới của board vừa bật lại", (was, b.sent, log))
    c, b, h, n, log = rig(first(lost=True))
    real = b.write

    def dies(data):
        if data == b"status\n":
            raise OSError("cổng serial rớt")
        real(data)
    b.write = dies
    ok(h.send("key space") == "" and "cổng serial lỗi" in log[0], "cổng chết lúc đang hỏi → vẫn trả «không rõ», không ném lỗi mới", log)

    print("  -- hàm xét (từng điều kiện một) --")
    base = Count(100, 10, True, 1, 2, 3, "poweron", 50)
    a, z = base._replace(cmds=102, sent=12, up=51), base._replace(cmds=103, sent=13, up=51)
    ok(Hands._doubt(base, a, z) == "", "đủ mọi điều kiện → chứng minh được")
    bad = [x for x in (dict(a=a._replace(cmds=101)), dict(z=z._replace(cmds=104)), dict(a=a._replace(ble=False)), dict(z=z._replace(ble=False)), dict(a=a._replace(rst="sw")), dict(z=z._replace(rst="sw")),
                       dict(a=a._replace(up=49)), dict(z=z._replace(up=50)), dict(a=a._replace(drop=4)), dict(z=z._replace(drop=4)), dict(a=a._replace(rxerr=2)), dict(z=z._replace(rxerr=2)),
                       dict(a=a._replace(ovf=3)), dict(z=z._replace(ovf=3)), dict(a=a._replace(cmds=101), z=z._replace(cmds=102)), dict(a=a._replace(cmds=103), z=z._replace(cmds=104)))
           if not Hands._doubt(base, x.get("a", a), x.get("z", z))]
    ok(not bad, "sai MỘT điều kiện bất kỳ → không", bad)


def old_firmware_tests():
    print("== 3. Firmware không có `cmds=`: không một câu `status` nào thêm, kết quả như trước ==")
    got = []
    for form in (lambda s: s[:s.index(" fw=")], lambda s: s[:s.index(" cmds=")]):
        c, b, h, n, log = rig(lambda n, w: {"lost": w in ("key", "click")}, form=form)
        for _ in range(3):
            stepexec.exec_step(L.Screen(h, lambda: ""), {"type": "key", "name": "enter"}, {})
        r = stepexec.click(n)
        got.append((b.count("status"), h._base, h._counts, r[0], r[2], b.sent[-3:] == ["click", *Hands.WAKE]))
    ok(got == [(0, None, False, False, True, True)] * 2, "v1 («OK ble=…») và bản thiếu `cmds=`", got)


def gesture_tests():
    print("== 4. Mạch nhiều lệnh: cú bấm, bấm có giữ, nhịp WAKE muộn / không, bấm giữ, vuốt ==")
    click = lambda h, n: stepexec.click(n)
    acts = (("click + WAKE", {}, click, ("click",)), ("--wake late", {"CLICK_WAKE": "late"}, click, ("click",)), ("--wake none", {"CLICK_WAKE": "none"}, click, ("click",)),
            ("--press", {"CLICK_HOLD": 0.1}, click, ("down",)), ("--press --wake late", {"CLICK_HOLD": 0.1, "CLICK_WAKE": "late"}, click, ("down",)),
            ("Hands.click", {}, lambda h, n: (h.click() == "OK click", "", True), ("click",)),
            ("bấm giữ", {}, lambda h, n: (h.hold(0.5), "", True), ("down",)), ("vuốt", {}, lambda h, n: (h.swipe(200, 0), "", True), ("down",)))
    for name, attrs, act, words in acts:
        c, b, h, n, log = rig(**attrs)
        r0, lines = act(h, n), [w for w in b.sent if w != "status"]
        mine = len(lines)
        bad, asked = [], 0
        for drop in range(1, 2 ** min(mine, 7)):           # mọi tập con các câu trả lời bị mất (7 dòng đầu là đủ trọn mạch chính)
            for how in ("lost", "cut"):
                fate = {k + 1: {"lost": True} if how == "lost" else {"cut": 2} for k in range(min(mine, 7)) if drop >> k & 1}
                c, b, h, n, log = rig(lambda k, w, fate=fate: fate.get(k, {}), **attrs)
                r = act(h, n)
                hid = [w for w in b.sent if w != "status"]
                # chỉ được có `status` SAU lệnh cuối của cú bấm / cử chỉ (nhịp `--wake late` vốn tự kèm một `status` sau cùng)
                k = next((i for i, w in enumerate(b.sent) if w == "status"), len(b.sent))
                extra = mine + (4 if name.startswith(("--press", "bấm giữ")) else 0)          # lệnh NHẢ gửi lại một lần khi chưa thấy xác nhận: như trước giờ
                asked += bool(log)
                if r != r0 or b.ran(*words) != 1 or len(hid) > extra or any(w != "status" for w in b.sent[k:]) or (log and not clean(h)) or h._up_due or h._wake_due != (name == "--wake none"):
                    bad.append((fate, r, b.sent, h._pending, h._wake_due, log))
        ok(r0[0] is True and not bad and asked, "%s: mất / cụt bất kỳ câu trả lời nào → báo xong, nhấn đúng một lần, `status` chỉ sau khi cú bấm đã trọn" % name, (r0, len(bad), bad[:2]))
        k = next(i for i, w in enumerate(lines) if w.split(" ")[0] in words) + 1
        c, b, h, n, log = rig(lambda m, w, k=k: {"gone": m == k} if m <= k else {}, **attrs)
        r = act(h, n)
        ok(r[0] is False and b.count(*words) == 1 and b.ran(*words) == 0, "%s: lệnh nhấn KHÔNG tới board → không báo xong, không nhấn lại" % name, (r, b.sent, log))
    c, b, h, n, log = rig(lambda m, w: {"lost": m == 1}, off=((1000.55, 1003),))      # «OK click» mất, Bluetooth rớt ngay sau cú bấm: hai câu ERR là của nhịp nhích
    b.free = 0
    c.t = 1000.0
    real = b.ble
    b.ble = lambda t: b.sent[-1] == "click" and len(b.sent) == 1 or real(t)
    r = stepexec.click(n)
    ok(r[0] is False and r[2] is True and b.count("click") == 1, "«OK click» mất + nhịp nhích bị từ chối → «không rõ», không bấm lại", (r, b.sent, log))
    for attrs in ({}, {"CLICK_WAKE": "late"}, {"CLICK_HOLD": 0.1}):
        c, b, h, n, log = rig(off=((1000.2, 1003),), **attrs)
        r = stepexec.click(n)
        ok(r == (True, "", True) and b.ran("click", "down") == 1 and b.count("click", "down") == 2 and not log,
           "bị từ chối THẬT (ERR nguyên vẹn) %s → chờ nối lại rồi bấm một cú như trước; không phải «không rõ» nên không ghi" % (attrs or ""), (r, b.sent, log))
    # bấm có giữ: lệnh NHẤN không tới board, lệnh nhả bị từ chối, chờ nối lại (hỏi `status` → mốc mới) rồi mới nhả được: mốc phải là mốc TRƯỚC lệnh nhấn
    c, b, h, n, log = rig(lambda m, w: {"gone": w == "down"}, off=((1000.55, 1002),), CLICK_HOLD=0.1)
    r = stepexec.click(n)
    ok(r[0] is False and r[2] is True and b.count("down") == 1 and b.count("up") == 2, "--press: mốc lấy giữa lúc nhấn và lúc nhả không được dùng cho lệnh nhấn", (r, b.sent, log))
    c, b, h, n, log = rig(CLICK_WAKE="none")
    h.click_once(); b.plan = lambda m, w: {"lost": w == "move"}
    ok(h.wake_end() is True and b.count("move") == 2, "hết lần chạy `--wake none`: nhịp «đã nhả» mất câu trả lời mà board đã làm → coi là đã báo", (b.sent, log))


def type_tests():
    print("== 5. `type` giữ cách cũ; nhật ký không lộ gì ==")
    secret = "Mk9-bi mat77"
    lines = []
    for how in ({"lost": True}, {"cut": 3}, {"late": 3.0}, {"gone": True}, {"tail": 1}):
        c, b, h, n, log = rig(first(**how))
        r = stepexec.hid(n, "type " + secret, wait=1.5)
        lines += log
        if r[0] or r[2] is not True or b.count("status") or b.count("type") != 1 or len(log) != 1:
            ok(how == {"tail": 1} and r[0], "lệnh gõ không được nâng", (how, r, b.sent, log))
    ok(len(lines) >= 4 and not any(w in x for x in lines for w in (secret, "bi mat", "Mk9", "12", "OK type 1")) and all("type" in x for x in lines),
       "gõ mất câu trả lời → vẫn «không rõ», không hỏi `status`; nhật ký chỉ có tên lệnh, không chữ gõ, không độ dài", lines)
    c, b, h, n, log = rig(first(lost=True))
    stepexec.hid(n, "key space")                              # dấu cách của mật khẩu gõ từng ký tự
    ok("space" not in log[0], "`key space`: nhật ký chỉ ghi «key»", log)
    # bước gõ thật (gõ cả chuỗi / từng ký tự) qua exec_step: chữ của khách không có trong lời nào gửi vào nhật ký máy
    said = []
    for gap in (0, 0.12):
        for buying in (False, True):
            c, b, h, n, log = rig(lambda m, w: {"lost": w in ("type", "key", "combo")})
            h.on_unsure = None
            nav = L.Screen(h, lambda: "Password")
            nav.buying, nav.observer = buying, types.SimpleNamespace(note=said.append, step_begin=lambda *a: None, step_end=lambda ok_, why: said.append(why))
            stepexec.exec_step(nav, {"type": "type", "text": "{{password}}", "clear": True, "gap": gap}, {"password": secret})
    ok(len(said) > 8 and any("«type»" in x for x in said) and not any(p in x for x in said for p in secret.split() + [secret]), "bước gõ: lời vào lịch sử máy không có chữ của khách", said)


def log_tests():
    print("== 6. Nhật ký «không rõ» tới nhật ký app / lịch sử máy ==")
    c, b, h, n, log = rig(first(cut=3))
    h.on_unsure = None
    rules, hist = [], []
    nav = L.Screen(h, lambda: "")
    nav.observer = types.SimpleNamespace(note=hist.append, step_begin=lambda *a: None, step_end=lambda *a: None)
    nav.rule_log = rules.append
    r = stepexec.exec_step(nav, {"type": "key", "name": "enter"}, {})
    ok(r[0] is True and len(rules) == 1 and hist == [] and all(x in rules[0] for x in ("«key»", "chờ 0.5 giây", "board gửi: key enter", "+3 / đã ghi 3 dòng", "ĐÃ CHẠY")) and len(rules[0]) < 300,
       "đang có bộ chạy: một dòng vào nhật ký app — tên lệnh, giây đã chờ, dòng thô, chênh bộ đếm, kết luận", (rules, hist))
    nav.rule_log = None
    b.plan = lambda m, w: {"lost": w == "combo"}
    stepexec.exec_step(nav, {"type": "combo", "keys": "gui h"}, {})
    ok(len(hist) == 1 and "«combo»" in hist[0] and len(rules) == 1, "chạy tay / AI (không có bộ chạy): vào lịch sử máy", hist)

    def boom(x): raise RuntimeError("đĩa đầy")
    nav.rule_log = h.on_unsure = boom
    ok(h.send("combo gui h") == "OK combo", "ghi nhật ký lỗi không làm hỏng lệnh")


def remark_tests():
    print("== 7. Ranh giới bước: chỉ hỏi `status` khi board có bộ đếm mà đang mất mốc ==")
    c, b, h, n, log = rig()
    nav = L.Screen(h, lambda: "")
    stepexec.exec_step(nav, {"type": "key", "name": "enter"}, {})
    was = list(b.sent)
    h._base = None
    stepexec.exec_step(nav, {"type": "wait", "seconds": 0}, {})
    mid = list(b.sent)
    stepexec.exec_step(nav, {"type": "key", "name": "enter"}, {})
    ok(was == ["key enter"] and mid == was and b.sent == ["key enter", "status", "key enter"], "còn mốc: không gì thêm; mất mốc: một `status` TRƯỚC lệnh đầu của bước; bước không thao tác: không hỏi", b.sent)
    h._base, b.dead, r = None, True, None
    try: stepexec.exec_step(nav, {"type": "key", "name": "enter"}, {})
    except OSError as e: r = e
    ok(isinstance(r, OSError), "cổng chết: remark() không nuốt mất lỗi của bước — lệnh của bước vẫn ném như trước", r)


# ---------------------------------------------------------------- tap_if: ngoài giai đoạn mua / giai đoạn mua ----------------------------------------------------------------
BOX = {"type": "tap_if", "text": "konami.net", "tap": "Continue", "timeout": 5, "repeat": 20}


@contextlib.contextmanager
def phase(nav, how):
    nav.buying = how == "buying"
    try:
        with stepexec.careful_ocr(nav) if how == "careful" else contextlib.nullcontext():
            yield
    finally:
        nav.buying = False


def box_run(step, eats, mute, how=None, count=True, mods=(hands, stepexec), word="click", off=(), text="konami.net Continue", kind="lost"):
    """Chạy bước `step` với hộp đóng sau cú thứ `eats` ĐÃ tới máy (None: không bao giờ), câu trả lời của cú thứ `mute` (tập số) bị mất. `count`: board có `cmds=`."""
    k = [0]

    def plan(n, w):
        if w == word:
            k[0] += 1
            return {kind: True} if k[0] in mute else {}
        return {}
    c, b, h, _, log = rig(plan, off, None if count else (lambda s: s[:s.index(" cmds=")]), mods=mods)
    nav = Screen(h, lambda: "Sign in page" if eats and b.ran(word) >= eats else text, c)
    nav.notes, h.on_unsure, h.may_prove = [], None, None
    nav.rule_log = nav.notes.append
    with phase(nav, how):
        r = mods[1].exec_step(nav, step, {})
    return r, b, nav, c


def tap_if_tests():
    print("== 8. `tap_if`: kết quả «không rõ» khi `repeat` khai ở BƯỚC ==")
    keyed = {"type": "tap_if", "text": "konami.net", "key": "esc", "timeout": 5, "repeat": 20}
    many = {"type": "tap_if", "timeout": 5, "repeat": 6, "cases": [{"text": "konami.net", "tap": "Continue"}, {"text": "Save Password", "key": "esc"}]}
    for what, step, word in (("bấm", BOX, "click"), ("phím", keyed, "key"), ("nhiều trường hợp", many, "click")):
        bad = []
        for eats in (1, 2, 3, 5):
            for mute in ({1}, {2}, {1, 2, 3}, set(range(1, 99))):
                r, b, nav, _ = box_run(step, eats, mute, count=False, word=word)
                if r[0] is not True or r[2] is not True or b.ran(word) != eats or b.count(word) != eats:
                    bad.append((eats, mute, r, b.count(word)))
        ok(not bad, "%s, ngoài giai đoạn mua, board không có bộ đếm: nhìn lại, còn hộp mới làm tiếp, hộp đóng là xong ngay" % what, bad[:2])
    r, b, nav, _ = box_run(BOX, 2, {1}, count=False)
    ok(sum("nhìn lại" in x for x in nav.notes) == 1 and sum("không rõ lệnh" in x and "«click" in x for x in nav.notes) == 1 and r[1].count("(2 lần)") == 1, "…ghi vào nhật ký máy", (nav.notes, r))
    r, b, nav, _ = box_run(dict(BOX, repeat=3), None, {1, 2, 3}, count=False)
    ok(r[0] is False and b.count("click") == 3, "hộp không đóng, cú nào cũng không rõ → không quá `repeat` cú", (r, b.count("click")))
    got = []
    for st in ({k: v for k, v in BOX.items() if k != "repeat"}, dict(BOX, repeat=1)):
        for eats in (None, 1):
            r, b, nav, _ = box_run(st, eats, {1}, count=False)
            got.append((r[0], r[2], b.count("click")))
    ok(got == [(False, True, 1)] * 4, "không khai `repeat` / đã hết lượt → dừng ngay như trước", got)
    # board im thật từ lúc bấm / Bluetooth rớt hẳn: hộp còn đó → dừng ngay, không đưa con trỏ thêm lần nào
    k = [0]
    c, b, h, _, log = rig(lambda n, w: {"lost": bool(k[0]) or w == "click" and not k.__setitem__(0, 1)}, form=lambda s: s[:s.index(" cmds=")])
    nav = L.Screen(h, lambda: "konami.net Continue")
    r = stepexec.exec_step(nav, BOX, {})
    ok(r[0] is False and r[2] is True and r[1].startswith("board ESP32 không trả lời") and "không thử tiếp" in r[1] and b.count("click") == 1, "board im hẳn sau cú bấm, hộp còn đó → dừng, nói rõ board không trả lời", (r, b.count("click")))
    r, b, nav, _ = box_run(BOX, None, {1}, count=False, off=((1002.35, 9999),))
    ok(r[0] is False and b.ran("click") <= 1 and b.count("click") <= 3, "Bluetooth rớt hẳn quanh cú bấm → dừng", (r, b.sent[-6:]))
    k[0] = 0
    c, b, h, _, log = rig(lambda n, w: {"lost": bool(k[0]) or w == "click" and not k.__setitem__(0, 1)}, form=lambda s: s[:s.index(" cmds=")])
    nav = L.Screen(h, lambda: "Sign in page" if b.ran("click") else "konami.net Continue")
    r = stepexec.exec_step(nav, BOX, {})
    ok(r[0] is True and b.count("click") == 1, "…mà hộp đã đóng → bước xong", r)
    # `repeat` của trường hợp: như trước (đếm cú, kết quả)
    case = {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 7}]}
    r, b, nav, _ = box_run(case, 3, {1, 2}, count=False)
    ok(r[0] is True and b.count("click") == 3, "`repeat` ở trường hợp: vẫn nhìn lại + thử tiếp như cũ", r)
    # giai đoạn MUA: `repeat` ở bước không cho thử tiếp, không cất con trỏ, không hỏi board
    got = []
    for how in ("buying", "careful"):
        for eats in (None, 1, 2):
            r, b, nav, _ = box_run(BOX, eats, {1}, how, count=False)
            got.append((r[0], r[2], b.count("click"), b.sent[-3:], [x for x in nav.notes if "nhìn lại" in x]))
    ok(got == [(False, True, 1, ["click", *Hands.WAKE], [])] * 6, "giai đoạn MUA, không chứng minh được → bước hỏng ngay sau cú đó, không một lệnh nào thêm (như trước)", got[:2])


def load_origin(ref=ORIGIN):
    """(hands, stepexec) của bản `ref` từ lịch sử git, hoặc None (bản chép không có lịch sử)."""
    tmp = tempfile.mkdtemp(prefix="ipf-goc-")
    try:
        mods = []
        for name in ("hands", "stepexec"):
            p = subprocess.run(["git", "-C", APP, "show", "%s:app/%s.py" % (ref, name)], capture_output=True)
            if p.returncode:
                return None
            path = os.path.join(tmp, name + "_goc.py")
            with open(path, "wb") as f:
                f.write(p.stdout)
            spec = importlib.util.spec_from_file_location(name + "_goc", path)
            m = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(m)
            mods.append(m)
        return tuple(mods)
    except OSError:
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def origin_tests(rounds=1500):
    print("== 9. Đối chiếu với bản %s ==" % ORIGIN)
    old, new = load_origin(), (hands, stepexec)
    if old is None:
        print("  (bỏ qua: bản chép này không có lịch sử git)")
        return
    STEPS = (BOX, {"type": "key", "name": "enter"}, {"type": "combo", "keys": "gui h"}, {"type": "type", "text": "{{password}}", "clear": True}, {"type": "type", "text": "{{otp}}", "gap": 0.12},
             {"type": "tap", "x": 10, "y": 20}, {"type": "home"}, {"type": "tap_if", "timeout": 3, "repeat": 4, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 7}, {"text": "Other", "key": "esc"}]},
             {"type": "tap_if", "timeout": 3, "text": "konami.net", "tap": "Continue", "then_key": "enter", "repeat": 3})

    def play(mods, seed, lose_mark):
        rnd = random.Random(seed)
        eats = rnd.choice((1, 1, 2, 3, 30))
        off = [(x, x + rnd.choice((0.2, 1.0, 4.0))) for x in sorted(1000 + rnd.uniform(0, 60) for _ in range(rnd.choice((0, 0, 1, 3))))]
        attrs = rnd.choice(({}, {}, {"CLICK_HOLD": 0.1}, {"CLICK_WAKE": "late"}, {"CLICK_WAKE": "none"}))
        off = [] if lose_mark else off                     # (câu `status` lấy mốc tốn ~0,1 giây: giờ Bluetooth rớt phải cố định thì mới so được)
        c, b, h, _, log = rig(off=off, mods=mods, **attrs)
        nav = Screen(h, lambda: "page" if b.ran("click", "down") % (eats + 1) == eats else "konami.net Continue", c)
        out = []
        for _ in range(rnd.randint(2, 5)):
            buying, kind, a = rnd.random() < 0.4 if lose_mark else seed % 3 == 0, rnd.randint(0, 7), rnd.randint(-90, 90)      # (ra khỏi giai đoạn mua: thêm một `status` lấy mốc)
            nav.buying = buying
            if kind < 4:
                st = rnd.choice(STEPS)
                if lose_mark and hasattr(h, "_base"):
                    h._base = None
                r = mods[1].exec_step(nav, st, {"password": "Ab1 x", "otp": "123456"})
            else:
                r = (lambda: h.do("home"), lambda: h.move(a, 40), lambda: h.swipe(a, 0), lambda: h.hold(0.3))[kind - 4]()
            out.append(r)
        return out, [x for x in no_ping(c.log) if not (x[1] == "gửi" and x[2] == "status\n")] if not lose_mark else [w for w in b.sent if w != "status"], b.sent, b.ran("click", "down", "key", "combo"), log
    bad, same_time, lines = [], 0, 0
    for seed in range(rounds):
        for lose in (False, True):
            a, z = play(old, seed, lose), play(new, seed, lose)
            lines += len(a[2])
            if a[0] != z[0] or a[3] != z[3] or a[1] != z[1] or (not lose and a[2] != z[2]):
                if not (lose and a[3] == z[3] and not a[4]):
                    bad.append((seed, lose, a[0], z[0], a[2][:40], z[2][:40]))
    ok(not bad and lines > 20000, "mọi câu trả lời nguyên vẹn (kể cả từ chối thật): %d chuỗi × 2, %d dòng — cùng kết quả, cùng chuỗi lệnh; còn mốc thì cùng cả TỪNG GIÂY và không một `status` nào thêm" % (rounds, lines),
       (len(bad), bad[:1]))

    # Giai đoạn MUA: y nguyên bản gốc từng lệnh, từng quãng nghỉ, từng lời — dù board có bộ đếm và cú đó đã chạy thật (chặng mua không thêm cú bấm nào)
    bought = {"type": "tap_if", "timeout": 5, "cases": [{"text": "You're all set", "tap": "OK", "repeat": 7}]}
    buy = {"type": "tap_if", "timeout": 5, "repeat": 20, "cases": [{"text": "Confirmation", "tap": "Buy"}]}
    bought_key = {"type": "tap_if", "timeout": 5, "cases": [{"text": "You're all set", "key": "enter", "repeat": 7}]}
    bad, n, noted = [], 0, 0
    for how in ("buying", "careful"):
        for step, text, word in ((bought, "You're all set OK", "click"), (buy, "Confirmation Buy", "click"), (bought_key, "You're all set OK", "key"), (BOX, "konami.net Continue", "click")):
            for eats in (None, 1, 2, 3, 8):
                for mute in ((), {1}, {2}, {1, 2}, {3}, set(range(1, 99))):
                    for kind in ("lost", "gone"):
                        for count in (True, False):
                            a, z = (box_run(step, eats, mute, how, count=count, mods=m, word=word, text=text, kind=kind) for m in (old, new))
                            n += 1
                            noted += any("giai đoạn mua, không xét bộ đếm" in x for x in z[2].notes)
                            if a[0] != z[0] or a[3].log != no_ping(z[3].log) or a[2].notes != [x for x in z[2].notes if not x.startswith("không rõ lệnh «")]:
                                bad.append((how, text, eats, mute, kind, count, a[0], z[0], a[1].sent[-9:], z[1].sent[-9:]))
    ok(not bad and noted > 300, "giai đoạn MUA (%d kịch bản, %d có lần «không rõ» — vẫn được ghi nhật ký): bỏ dòng `ping` mồi ra thì y nguyên bản gốc từng lệnh, từng quãng nghỉ, từng lời" % (n, noted), (noted, bad[:2]))


def fuzz_tests(rounds=6000):
    print("== 10. Nhồi ngẫu nhiên (%d chuỗi): báo «đã chạy» thì PHẢI đã chạy, không lệnh nào chạy hai lần ==" % rounds)
    lied, twice, seq, proven, unsure, acts, old_way = [], [], [], 0, 0, 0, 0
    for seed in range(rounds):
        rnd = random.Random(seed)
        worst, cache = rnd.choice((0.05, 0.2, 0.5)), {}

        def plan(n, w):
            if n not in cache:
                x = rnd.random()
                cache[n] = rnd.choice(({"lost": True}, {"cut": rnd.randint(1, 8)}, {"tail": rnd.randint(1, 8)}, {"late": rnd.choice((0.3, 0.6, 0.9, 1.4, 2.0, 4.0))}, {"gone": True},
                                       {"gone": True}, {"gone": True, "rxerr": 1}, {"junk": True}, {"hang": rnd.choice((0.7, 2.0))}, {"log": True, "lost": True},
                                       {"reboot": rnd.choice(("sw", "brownout", "poweron")), "boot": rnd.random() < 0.5})) if x < worst else {}
            return cache[n]
        off = [(x, x + rnd.choice((0.05, 0.3, 2.0, 9.0))) for x in sorted(1000 + rnd.uniform(0, 40) for _ in range(rnd.choice((0, 0, 1, 4))))]
        c, b, h, n, log = rig(plan, off, CLICK_HOLD=rnd.choice((0.0, 0.0, 0.1)), CLICK_WAKE=rnd.choice(("now", "now", "late", "none")))
        for _ in range(rnd.randint(3, 8)):
            k = rnd.randint(0, 9)
            if k < 2:
                h.remark() if k else h.status()
                continue
            n0, log0 = len(b.sent), len(log)
            word, act = ((("key",), lambda: stepexec.hid(n, "key space")[:]), (("combo",), lambda: stepexec.hid(n, "combo ctrl tab")), (("click", "down"), lambda: stepexec.click(n)),
                         (("click",), lambda: (h.click() == "OK click", "", True)), (("home",), lambda: (h.send("home").startswith("OK"), "", True)),
                         (("type",), lambda: stepexec.hid(n, "type abc", wait=1.0)), (("down",), lambda: (h.hold(0.2), "", True)), (("down",), lambda: (h.swipe(80, 0), "", True)))[k - 2]
            r = act()
            did = sum(f for w, f in zip(b.sent[n0:], b.fate[n0:]) if w.split(" ")[0] in word)
            acts += 1
            proven += sum("ĐÃ CHẠY" in x for x in log[log0:]); unsure += sum("KHÔNG RÕ" in x for x in log[log0:])
            if r[0] and not did and len(log) > log0:       # (không có dòng «không rõ» nào: «OK» muộn của lệnh CÙNG TÊN trước đó — cách đọc có từ trước, không thuộc phần này)
                lied.append((seed, word, r, b.sent[n0:], log[log0:]))
            old_way += r[0] and not did and len(log) == log0
            if did > 1:
                twice.append((seed, word, r, b.sent[n0:]))
            if not r[2] and did and "ERR cmd?" not in r[1]:      # (câu ERR của dòng rác bị đọc thành của lệnh này — cách đọc có từ trước)
                lied.append((seed, word, r, b.sent[n0:], "báo chưa làm mà đã làm"))
            if any("«type»" in x and "ĐÃ CHẠY" in x for x in log[log0:]):
                seq.append((seed, log[log0:]))
    ok(not lied and not twice and not seq and proven > 500 and unsure > 500, "%d lệnh: %d lần chứng minh được, %d lần vẫn «không rõ» — không lần nào sai" % (acts, proven, unsure), (len(lied), len(twice), proven, unsure, lied[:2], twice[:1]))
    print("     («OK» muộn của lệnh cùng tên trước đó bị đọc nhầm — có từ trước thay đổi này: %d lần)" % old_way)


def switch_tests():
    print("== 11. Giai đoạn MUA: không dùng bộ đếm, không `status` nào thêm; ra khỏi đó thì dùng lại ==")
    key = {"type": "key", "name": "enter"}
    for how in ("buying", "careful"):
        c, b, h, _, log = rig()
        h.may_prove = None
        nav = Screen(h, lambda: "", c)
        got = []
        for turn in (how, None, None, how, how, None, None):             # gói 1 → các bước giữa → gói 2 → sau đó
            b.sent.clear(); log.clear()
            b.plan = lambda n, w: {"lost": w == "key"}                    # lần nào câu trả lời cũng mất
            with phase(nav, turn):
                r = stepexec.exec_step(nav, key, {})
            got.append((r[0], b.sent[:], "ĐÃ CHẠY" in log[0], len(log)))
        buy, back, on = (False, ["key enter"], False, 1), (True, ["status", "key enter", "status", "status"], True, 1), (True, ["key enter", "status", "status"], True, 1)
        ok(got == [buy, back, on, buy, buy, back, on], "%s: lúc mua vẫn «không rõ», không một `status`; ra ngoài lấy mốc mới một lần rồi chứng minh lại được; vào gói sau lại tắt" % how, got)
        # lúc mua board nhận dư một dòng rác (câu ERR mất) → mốc cũ thấp hơn thật đúng một; ra ngoài, MỘT lệnh không tới board: dùng mốc cũ là kết luận sai
        c, b, h, _, log = rig(lambda n, w: {"junk": "mute"} if n == 1 else {"gone": w == "key"})
        nav = Screen(h, lambda: "", c)
        with phase(nav, how):
            r1 = stepexec.hid(nav, "key tab")
        r2 = stepexec.hid(nav, "key space")
        ok(r1[0] is True and r2[0] is False and r2[2] is True and "chưa có mốc" in log[-1], "%s: mốc có từ trước giai đoạn mua không được dùng sau đó" % how, (r2, log))
        # đổi giai đoạn rồi gọi THẲNG xuống board (ghim góc, vuốt, di chuột của Nav), chưa qua bước nào của stepexec: câu hỏi phải được trả lời lúc này, không phải lúc gắn
        c, b, h, _, log = rig()
        h.may_prove = None
        nav = Screen(h, lambda: "", c)
        stepexec.exec_step(nav, key, {})
        b.plan = lambda n, w: {"lost": w in ("home", "up", "combo")}
        b.sent.clear()
        with phase(nav, how):
            r = [h.send("home"), h.swipe(50, 0), h.send("combo gui h")]
        bought = b.sent[:]
        h.status(); b.sent.clear()
        r.append(h.send("combo gui h"))
        ok(r == ["", False, "", "OK combo"] and "status" not in bought and b.sent == ["combo gui h", "status", "status"] and ["ĐÃ CHẠY" in x for x in log] == [False] * 3 + [True],
           "%s: vừa vào / vừa ra khỏi giai đoạn mua, lệnh gọi thẳng xuống board cũng theo đúng giai đoạn đang đứng" % how, (r, bought, b.sent, log))
    c, b, h, _, log = rig(lambda n, w: {"lost": w == "key"})
    h.may_prove = h._base = None
    r = stepexec.exec_step(Screen(h, lambda: "", c), key, {})
    ok(r[0] is True and b.sent == ["status", "key enter", "status", "status"], "bước ĐẦU TIÊN của phiên tự gắn câu hỏi trước khi lấy mốc", (r, b.sent))
    c, b, h, n, log = rig(lambda n, w: {"lost": w == "click"})
    h.may_prove = None
    r = stepexec.click(n)
    ok(r == (True, "", True) and b.count("click") == 1 and b.count("status") == 2, "click() gọi thẳng (không qua bước) cũng tự gắn", (r, b.sent))
    acts = {"send": lambda h: h.send("key enter"), "do": lambda h: h.do("home"), "move": lambda h: h.move(9, 9), "click": lambda h: h.click(), "click_once": lambda h: h.click_once(),
            "press": lambda h: h.press(0.1), "hold": lambda h: h.hold(0.2), "swipe": lambda h: h.swipe(80, 0), "wake_end": lambda h: (h.click_once(), h.wake_end()), "remark": lambda h: h.remark()}
    old = load_origin()
    if old is None:
        print("  (bỏ qua phần đối chiếu từng đường gửi lệnh: bản chép này không có lịch sử git)")
        return

    def boom(): raise RuntimeError("nav đã đóng")
    bad, n = [], 0
    for name, ask in (("chưa ai gắn", None), ("đang mua", lambda: False), ("hỏi lỗi", boom)):
        for what, act in acts.items():
            for wake in ("now", "late", "none"):
                for how in ({"lost": True}, {"cut": 3}, {"late": 0.9}):
                    got = []
                    for mods in (old, (hands, stepexec)):
                        if what == "remark" and mods[0] is old[0]:
                            got.append(([], None, []))
                            continue
                        c, b, h, _, log = rig(lambda k, w: how if w != "status" else {}, mods=mods, CLICK_WAKE=wake)
                        h.may_prove = ask
                        if what == "remark":
                            h._base = None
                        got.append((b.sent, act(h), no_ping(c.log)) if what != "remark" else (act(h) or b.sent, None, no_ping(c.log)))
                    n += 1
                    if got[0] != got[1] or any("ĐÃ CHẠY" in x for x in log) or what != "remark" and not log and how.get("lost"):
                        bad.append((name, what, wake, how, got[0][:2], got[1][:2], log))
    ok(not bad, "chưa gắn câu hỏi / đang mua / hỏi lỗi: %d đường gửi lệnh × 3 kiểu WAKE, câu trả lời mất / cụt / muộn (%d ca) → ngoài dòng `ping` mồi thì y bản gốc từng lệnh, từng giây" % (len(acts), n), (len(bad), bad[:2]))


# ---------------- Cặp giai đoạn mua: cùng kịch bản, cùng lỗi đường truyền, mã gốc ↔ mã mới, mỗi bên một tiến trình ----------------
def pair_plan(rnd):
    worst, cache = rnd.choice((0.0, 0.05, 0.15, 0.4)), {}

    def plan(n, w):
        if n not in cache:
            x = rnd.random()
            cache[n] = rnd.choice(({"lost": True}, {"lost": True}, {"cut": rnd.randint(1, 8)}, {"tail": rnd.randint(1, 8)}, {"late": rnd.choice((0.3, 0.6, 0.9, 1.4, 2.0, 4.0))}, {"gone": True},
                                   {"junk": True}, {"hang": rnd.choice((0.7, 2.0))}, {"log": True, "lost": True}, {"text": "OK ble=conn"},
                                   {"reboot": "sw", "boot": rnd.random() < 0.5})) if x < worst else {}
        return cache[n]
    plan.hit = lambda: {k for how in cache.values() for k in how}         # các kiểu lỗi đã xảy ra
    return plan


LAST = []


def pair_rig(rnd):
    """Như lúc mở phiên thật: đã có mốc, chưa ai gắn nhật ký / câu hỏi giai đoạn. Đồng hồ bắt đầu từ 0."""
    off = [(x, x + rnd.choice((0.1, 1.0, 6.0))) for x in sorted(rnd.uniform(0, 90) for _ in range(rnd.choice((0, 0, 0, 1, 3))))]
    c, b, h, _, _ = rig(mark=False, **rnd.choice(({}, {}, {}, {"CLICK_HOLD": 0.1}, {"CLICK_WAKE": "late"}, {"CLICK_WAKE": "none"})))
    c.t, b.t0, h._sent_at, h.on_unsure, h.may_prove = 0.0, -500.0, 0.0, None, None
    h.status()
    c.t = 0.0
    b.sent.clear(); b.fate.clear(); c.log.clear()
    b.plan, b.off = pair_plan(rnd), off
    LAST[:] = c, b                                                       # (kịch bản ném lỗi giữa chừng vẫn so được những gì đã ghi ra cổng)
    return c, b, h


def pair_steps(rnd):
    """Bước bất kỳ + cử chỉ gọi thẳng, cả chuỗi trong giai đoạn mua."""
    c, b, h = pair_rig(rnd)
    eats = rnd.choice((1, 2, 3, 30))
    text = rnd.choice(("You're all set OK", "Confirmation Buy", "Require password for Always Require", "App Store Purchase $9.99", "konami.net Continue"))
    nav = Screen(h, lambda: "page Purchase Successful" if b.ran("click", "down") % (eats + 1) == eats else text, c)
    nav.key_dialogs, nav.notes = rnd.random() < 0.5, []
    nav.rule_log = nav.notes.append
    boxes = [{"text": "Require password for", "tap": "Always Require"}, {"text": "Confirmation", "tap": "Buy"}, {"text": "You're all set", "tap": "OK", "repeat": 7}]
    steps = ({"type": "tap_if", "timeout": 6, "until": "Purchase Successful", "cases": boxes}, {"type": "tap_if", "timeout": 6, "repeat": 20, "cases": boxes}, BOX,
             {"type": "type", "text": "{{apple.password}}"}, {"type": "type", "text": "{{apple.password}}", "clear": True}, {"type": "type", "text": "{{apple.password}}", "gap": 0.12},
             {"type": "tap_text", "text": "Purchase", "timeout": 3}, {"type": "key", "name": "enter"}, {"type": "combo", "keys": "gui h"}, {"type": "tap", "x": 9, "y": 9}, {"type": "home"})
    out = []
    with phase(nav, rnd.choice(("buying", "careful"))):
        for _ in range(rnd.randint(2, 5)):
            k, a = rnd.randint(0, 9), rnd.randint(-90, 90)
            out.append(stepexec.exec_step(nav, rnd.choice(steps), {"apple.password": "Ab1 x"}) if k < 5 else
                       (lambda: h.do("home"), lambda: h.move(a, 40), lambda: h.swipe(a, 0), lambda: h.hold(0.3), lambda: (stepexec.click(nav), h.wake_end()))[k - 5]())
    return out, nav.notes, c, b


def pair_boxes(rnd):
    """Hộp của Apple trên ảnh vẽ thật (test_key_dialogs.BuyNav), máy bật / tắt cờ `key_dialogs`, iPhone giả chỉ nhận những lệnh board ĐÃ chạy."""
    import test_key_dialogs as K
    c, b, h = pair_rig(rnd)

    class Phone(K.BuyNav):
        T = property(lambda s: c.t, lambda s, v: setattr(c, "t", v))
    t = c.t
    n = Phone(flag=rnd.random() < 0.7, words=rnd.choice((K.PAID, K.PAID, K.PAID, K.CONFIRM, K.REQUIRE)), eats=rnd.choice((None, 1, 2, 3)), dead=rnd.choice((0, 0, 1)))
    c.t, n.h = t, h
    b.hit = lambda cmd: n.send("click" if cmd == "down" else cmd) if cmd != "up" else None
    st = rnd.choice((K.BUY, K.BUY7, K.BUY7, dict(K.BUY, repeat=9)))
    with phase(n, rnd.choice(("buying", "careful"))):
        out = [stepexec.exec_step(n, dict(st, timeout=8), {})]
    return out + [n.open, n.clicks, n.wrong, n.sent], n.notes, c, b


def pair_order(rnd, nap):
    """Cả chặng mua của jobflow (test_buyfix.CoinGame): bấm gói, bảng App Store, mật khẩu Apple, hộp Apple, hộp của game, gói thứ hai."""
    import test_buyfix as F
    c, b, h = pair_rig(rnd)
    F.Clock = c
    stepexec.time, stepexec._sleep, F.jobflow.time = nap
    g = F.CoinGame([rnd.choice(({}, {}, {"err": True, "credit": 1}, {"no_apple": True, "credit": 1})) for _ in range(2)])
    g.h, g.e.careful, g.key_dialogs, g.notes, clicks = h, False, rnd.random() < 0.5, [], []
    g.rule_log = g.notes.append

    def hit(cmd):
        g.cmds.append(cmd)
        if cmd in ("click", "down") and g.pointer:
            clicks.append(stepexec.money(g))
            g.click(*g.pointer)
    b.hit = hit

    def tap_at(x, y, click=True, verify=None, **kw):                     # như CoinGame.tap_at, con trỏ về góc thì cú bấm không trúng gì
        c.t += 3.0
        if verify is not None and not verify(g.e.screenshot()):
            g.miss = F.VANISHED
            return False
        g.pointer = (x, y)
        return h.click().startswith("OK") if click else True
    g.tap_at = tap_at
    out, fl, gw, log, proofs = F.run(g, rnd.choice(((F.P1,), (F.P1, F.P5))))
    return [out.result, out.message, fl.bought, fl.risky, g.taps, log, gw.stages, [k for k, _ in gw.images], [(p.get("said"), p.get("bought")) for p in proofs], all(clicks)], g.notes, c, b


def pair_main(first, last):
    """Tiến trình con: mỗi kịch bản một dòng JSON."""
    naps = stepexec._sleep
    import test_key_dialogs, test_buyfix as F                            # (test_buyfix đặt đồng hồ riêng cho stepexec / jobflow lúc nạp)
    fake = stepexec.time, F._sleep, F.jobflow.time
    want = os.path.normcase(os.path.abspath(sys.argv[2]))                # hai tệp được so phải nạp từ ĐÚNG thư mục đã chỉ (các tệp khác giống nhau ở hai bản)
    assert all(os.path.normcase(os.path.dirname(os.path.abspath(m.__file__))) == want for m in (hands, stepexec, F.stepexec, F.jobflow.stepexec)), "nạp nhầm bản"
    say, sys.stdout = sys.stdout, io.StringIO()
    for seed in range(first, last):
        if seed % 40 == 0:
            gc.collect()                                                 # (máy giả tham chiếu vòng, mỗi máy giữ vài ảnh 3 MB)
        rnd = random.Random(seed)
        kind = ("bước", "bước", "hộp", "đơn")[seed % 4]
        stepexec._sleep = naps
        try:
            out, notes, c, b = pair_order(rnd, fake) if kind == "đơn" else (pair_boxes if kind == "hộp" else pair_steps)(rnd)
        except Exception as e:                                          # (máy giả có chốt số lệnh; cổng giả ném lỗi: cả hai bản phải như nhau)
            out, notes, c, b = ["%s: %s" % (e.__class__.__name__, e)], [], *LAST
        unsure = [x for x in notes if x.startswith("không rõ lệnh «")]
        row = {"seed": seed, "kind": kind, "out": out, "notes": [x for x in notes if x not in unsure], "wire": [x for x in no_ping(c.log) if x[1] == "gửi"], "end": round(c.t, 6),
               "ran": b.ran("click", "down", "key", "combo", "type")}
        say.write(json.dumps({"row": json.loads(json.dumps(row, default=str)), "unsure": len(unsure), "pings": b.pings, "mixed": "junk" in b.plan.hit() and bool({"late", "hang"} & b.plan.hit()), "proven": sum("ĐÃ CHẠY" in x for x in unsure)}) + "\n")
    say.flush()


def pair_tests(first=0, last=800, ref=ORIGIN):
    print("== 12. Giai đoạn MUA, lỗi đường truyền nhồi ngẫu nhiên: mã mới (bỏ dòng `ping` mồi) ↔ bản %s ==" % ref)
    tmp = tempfile.mkdtemp(prefix="ipf-goc-")
    try:
        p = subprocess.run(["git", "-C", os.path.dirname(APP), "archive", "--format=tar", ref, "app"], capture_output=True)
        if p.returncode:
            print("  (bỏ qua: bản chép này không có lịch sử git)")
            return
        with tarfile.open(fileobj=io.BytesIO(p.stdout)) as t:
            t.extractall(tmp)
        env = dict(os.environ, PYTHONUTF8="1")
        runs = [subprocess.Popen([sys.executable, os.path.abspath(__file__), "--pair", d, str(first), str(last)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) for d in (os.path.join(tmp, "app"), APP)]
        import threading
        outs = [None, None]
        ts = [threading.Thread(target=lambda i=i: outs.__setitem__(i, runs[i].communicate())) for i in (0, 1)]
        [t.start() for t in ts]; [t.join() for t in ts]
        rows = [[json.loads(x) for x in o[0].decode("utf-8").splitlines()] for o in outs]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # Dòng rác (câu ERR của nó bị ghi sổ cho lệnh khác — sổ hụt, có từ trước) + câu trả lời muộn trong CÙNG một kịch bản: lệnh mồi có thể gửi lúc còn một câu muộn đang tới và
    # chờ nó → các lệnh sau lệch giờ vài chục mili giây. Ở những kịch bản đó so mọi thứ trừ giờ; còn lại so cả giờ.
    shifted = 0
    for a, z in zip(*rows):
        if z["mixed"] and a["row"] != z["row"] and max((abs(x[0] - y[0]) for x, y in zip(a["row"]["wire"], z["row"]["wire"])), default=0) <= 1.0:
            shifted += 1
            for r in (a["row"], z["row"]):
                r["wire"], r["end"] = [x[1:] for x in r["wire"]], None
    bad = [(a["row"]["seed"], a["row"]["kind"], {k: (a["row"][k], z["row"][k]) for k in a["row"] if a["row"][k] != z["row"][k]}) for a, z in zip(*rows) if a["row"] != z["row"]]
    ok(shifted <= (last - first) / 200, "lệch giờ (không lệch gì khác) chỉ ở %d / %d kịch bản, đều có cả dòng rác lẫn câu trả lời muộn" % (shifted, last - first), shifted)
    for kind, least in (("bước", 100), ("hộp", 30), ("đơn", 30)):
        mine = [z for z in rows[1] if z["row"]["kind"] == kind]
        hit, diff = sum(bool(z["unsure"]) for z in mine), [x for x in bad if x[1] == kind]
        ok(len(rows[0]) == len(rows[1]) == last - first and not diff and hit >= least * (last - first) / 800 and not any(z["proven"] for z in mine) and sum(z["pings"] for z in mine) > len(mine) / 2 and sum(len(z["row"]["wire"]) for z in mine) > 2 * len(mine),
           "%s: %d kịch bản (%d có lần «không rõ»), %d lần ghi ra cổng + %d `ping` mồi — 0 khác về chuỗi lệnh, giờ gửi, kết quả, số cú bấm, lời báo" % (kind, len(mine), hit, sum(len(z["row"]["wire"]) for z in mine), sum(z["pings"] for z in mine)),
           (len(diff), hit, str(diff[:1])[:1500], [o[1].decode("utf-8", "replace")[-600:] for o in outs]))
    orders = [z["row"]["out"] for z in rows[1] if z["row"]["kind"] == "đơn" and len(z["row"]["out"]) > 5]
    ends = {k: sum(o[0] == k for o in orders) for k in sorted({o[0] for o in orders})}
    ok(orders and all(o[-1] for o in orders) and ends.get("done", 0) > 5 and len(ends) > 1, "…đơn đi tới đủ kiểu kết thúc, mọi cú bấm đều nằm trong giai đoạn mua: %s" % ends, ends)


def main():
    real = hands.time, stepexec.time
    try:
        for fn in (proven_tests, doubt_tests, old_firmware_tests, gesture_tests, type_tests, log_tests, remark_tests, tap_if_tests, origin_tests, fuzz_tests, switch_tests, pair_tests):
            fn()
    finally:
        hands.time, stepexec.time = real
    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if FAIL == 0 else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--pair"]:
        sys.exit(pair_main(int(sys.argv[3]), int(sys.argv[4])))
    sys.exit(main())
