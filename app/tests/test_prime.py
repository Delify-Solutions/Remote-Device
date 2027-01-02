#!/usr/bin/env python3
"""
Lệnh mồi (Hands._prime): cổng serial im một lúc thì câu trả lời ĐẦU TIÊN hay bị mất, nên trước một lệnh thao tác app gửi `ping` và chỉ ghi lệnh thật ngay sau khi vừa
nhận được «pong». Mồi không được đổi gì khác: không thêm / bớt / gửi lại lệnh bấm, phím, gõ nào; «đã chạy / bị từ chối / không rõ» của lệnh thật xét y như khi không mồi.

Board giả của test_cmd_counter (đếm `cmds=` như firmware, đồng hồ giả). Bản đối chiếu: %s (bản chạy trước thay đổi này), lấy từ lịch sử git.

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_prime.py [tên hàm …]
"""
from __future__ import annotations
import os, random, re, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import hands
import stepexec
import test_cmd_counter as C
import test_late_reply as L
from hands import Hands

BEFORE = "badda09"
__doc__ %= BEFORE
NEW = (hands, stepexec)
RTT = 0.03                          # board thật trả lời trong ~0,03 giây
CLICK = "click\nmove 1 0\nmove -1 0\n"
PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✅", name)
    else:
        FAIL += 1
        print("  ❌", name, "→", ctx)


def rig(plan=None, pongs=None, off=(), rtt=RTT, **kw):
    """Như C.rig (app đã có mốc), cổng đã nghỉ 3 giây. `pongs(k)`: {lost, late, cut, gone} của «pong» thứ k."""
    c, b, h, n, log = C.rig(plan, off, **kw)
    c.t += 3.0
    b.pongs = lambda k: {"late": rtt, **((pongs(k) if pongs else None) or {})}
    return c, b, h, n, log


def wire(c): return [x[2] for x in c.log if x[1] == "gửi"]


def when(c, text): return [x[0] for x in c.log if x[1:] == ("gửi", text)]


def when_tests():
    print("== 1. Khi nào mồi ==")
    c, b, h, n, log = rig()
    h.send("key enter"); h.send("key tab"); h.send("move 5 0"); h.send("click")
    ok(wire(c) == ["ping\n", "key enter\n", "key tab\n", "move 5 0\n", "click\n"] and not log, "cổng nghỉ 3 giây → đúng một `ping` trước lệnh ĐẦU; các lệnh gửi liền sau không mồi", wire(c))
    got = {}
    for idle in (0.05, 0.09, 0.11, 0.15, 1.0):
        c, b, h, n, log = rig()
        h.send("key enter"); c.log.clear(); c.t = h._io_at + idle
        h.MIN_GAP = 0
        h.send("key enter"); got[idle] = b.pings - 1
    ok(got == {0.05: 0, 0.09: 0, 0.11: 1, 0.15: 1, 1.0: 1} and Hands.MIN_GAP < Hands.PRIME_IDLE, "ngưỡng PRIME_IDLE = %g giây, lớn hơn nhịp MIN_GAP" % Hands.PRIME_IDLE, got)
    got = {}
    for cmd in C.ONE + ("type abc", "ping", "status", "whoami", "reset"):
        c, b, h, n, log = rig()
        h.send(cmd); got[cmd] = b.pings - (cmd == "ping")
    ok({k for k, v in got.items() if v} == set(C.ONE) - {"up"} | {"type abc"} and max(got.values()) == 1, "mồi: bấm, phím, tổ hợp, gõ, nhấn, `move`, `home`; không mồi: `up`, lệnh hỏi, `reset`", got)
    # nghỉ nhịp nằm TRƯỚC lệnh mồi: từ «pong» tới lệnh thật không có quãng chờ nào (kể cả quãng chờ iOS nhận cú nhả trước khi ghim góc, quãng chờ board im)
    c, b, h, n, log = rig()
    h.send("click"); h.send("home")
    k = next(i for i, x in enumerate(c.log) if x[2] == "home\n")
    ok(c.log[k - 1][1:] == ("gửi", "ping\n") and c.log[k - 2][1] == "nghỉ" and abs(c.log[k][0] - c.log[k - 1][0] - RTT) < 1e-4, "ghim góc sau cú bấm: chờ AFTER_RELEASE → mồi → «pong» → ghim ngay", c.log[-4:])
    c, b, h, n, log = rig(lambda m, w: {"lost": w == "up"})
    h._counts = False; h.may_prove = None
    h.send("up"); t = c.t; h._pending = ()                          # lệnh trước chưa có câu trả lời (_owed) → chờ board im trước, rồi mới mồi
    h.send("key enter")
    ok(wire(c) == ["up\n", "ping\n", "key enter\n"] and when(c, "ping\n")[0] - t >= 0.25 and when(c, "key enter\n")[0] - when(c, "ping\n")[0] < RTT + 1e-4, "còn nợ câu trả lời: quãng chờ board im nằm trước lệnh mồi", c.log)
    c, b, h, n, log = rig(lambda m, w: {"late": 2.0} if m == 1 else {})
    h.may_prove = None
    h.send("home"); r = h.send("key enter")
    ok(wire(c)[-1] == "key enter\n" and b.pings == 1, "sổ còn lệnh chưa được trả lời → không mồi («pong» chỉ về sau câu muộn đó): gửi như trước", wire(c))
    c, b, h, n, log = rig()                                         # câu trả lời tới từ lâu, nằm sẵn trong bộ đệm: không làm cổng «vừa hoạt động»
    b.q = b"[D][BLE] conn interval 24\n"
    h.send("key enter")
    ok(b.pings == 1, "dòng log cũ dọn ra lúc sắp gửi không tính là cổng vừa hoạt động")
    c, b, h, n, log = rig()
    h.send("key enter"); c.t -= 3600; h._sent_at = b.free = b.last = 0.0; c.log.clear(); h.send("key tab")
    ok(wire(c) == ["ping\n", "key tab\n"], "đồng hồ máy bị chỉnh lùi → vẫn mồi", wire(c))


def pong_tests():
    print("== 2. «pong» mất / muộn / cụt ==")
    c, b, h, n, log = rig(pongs=lambda k: {"lost": k == 1})
    r = stepexec.hid(n, "key enter")
    p = when(c, "ping\n")
    ok(r == (True, "", True) and wire(c) == ["ping\n", "ping\n", "key enter\n"] and abs(p[1] - p[0] - Hands.PRIME_WAIT) < 0.01 and abs(when(c, "key enter\n")[0] - p[1] - RTT) < 1e-3
       and len(log) == 1 and "lần 1/3" in log[0] and "mồi lại" in log[0] and (h.primes, h.primes_lost, h.primes_out) == (2, 1, 0),
       "mất «pong» đầu → mồi lại sau %g giây, có «pong» mới gửi lệnh thật; một dòng nhật ký" % Hands.PRIME_WAIT, (r, c.log, log))
    c, b, h, n, log = rig(pongs=lambda k: {"lost": True})
    t = c.t; r = stepexec.hid(n, "key enter"); d = when(c, "key enter\n")[0] - t
    ok(r == (True, "", True) and wire(c) == ["ping\n"] * 3 + ["key enter\n"] and b.ran("key") == 1 and d <= Hands.PRIME_TRIES * Hands.PRIME_WAIT + 0.01 and len(log) == 3
       and "lần 3/3" in log[2] and "vẫn gửi lệnh như thường" in log[2] and (h.primes, h.primes_lost, h.primes_out) == (3, 3, 1), "không «pong» nào → 3 lần rồi lệnh thật vẫn đi, trễ thêm %.2f giây; ghi nhật ký" % d, (r, c.log, log))
    c, b, h, n, log = rig(pongs=lambda k: {"cut": 1} if k == 1 else {})
    r = h.send("key enter")
    ok(r == "OK key enter" and wire(c) == ["ping\n", "ping\n", "key enter\n"] and "bị cụt" in log[0], "«ong» không phải câu trả lời nguyên vẹn → mồi lại", (wire(c), log))
    # mọi cách «pong» về muộn, kể cả đúng lúc đang đọc câu trả lời của lệnh thật, × lệnh thật chạy / mất câu trả lời / không tới board / bị từ chối: kết luận như không mồi
    acts = {"phím": lambda h, n: stepexec.hid(n, "key enter", tries=1), "bấm": lambda h, n: h.click_once()[:2], "bấm có giữ": lambda h, n: h.press(0.1), "--wake late": lambda h, n: h.click_once()[:2],
            "giữ": lambda h, n: h.hold(0.3), "vuốt": lambda h, n: h.swipe(80, 0), "gõ": lambda h, n: stepexec.hid(n, "type abc", wait=1.0, tries=1)}
    bad, cases, strays = [], 0, 0
    for name, act in acts.items():
        for ends in ((), (0.251,), (0.26, 0.26, 0.26), (0.5, 0.25001, 0.3), (0.3, 0.3), (0.7, 0.5), (0.9, 0.9, 0.7), (1.2, 0.9, 0.6), (None, 0.4, None), (None,) * 3, (0.9, 0.9, 0.9), (2.0,), (4.0, 3.0, 9.0)):
            for cut in (0, 2):
                for fate in ("ok", "lost", "lost1", "gone", "refused"):
                    for buying in (False, True):
                        got = []
                        for idle in (None, Hands.PRIME_IDLE):
                            pongs = (lambda k: {} if k > len(ends) else {"lost": True} if ends[k - 1] is None else {"late": ends[k - 1], "cut": cut})
                            plan = {"lost": lambda m, w: {"lost": True}, "lost1": lambda m, w: {"lost": m == 1}, "gone": lambda m, w: {"gone": m == 1}}.get(fate)
                            c, b, h, n, log = rig(plan, pongs, off=((0, 9e9),) if fate == "refused" else (), PRIME_IDLE=idle, CLICK_WAKE="late" if "late" in name else "now")
                            h.wait_connected = lambda t: False
                            h.may_prove = lambda: not buying
                            r = act(h, n)
                            got.append((r, b.sent, b.fate, h._wake_due, h._owed, h._pending, [x.split("→")[-1] for x in log if not x.startswith("lệnh mồi")]))
                            strays = max(strays, h._strays)
                        cases += 1
                        if ends[2:] == (0.9,) or ends[:1] in ((2.0,), (4.0,)) or name == "bấm có giữ" and any(ends):
                            # cả đường truyền chậm hơn hạn chờ của lệnh thật (board trả lời đúng thứ tự: câu của lệnh thật nằm sau «pong» muộn; hạn của `down` chỉ bằng quãng giữ)
                            # → được phép thành «không rõ», không được thêm lệnh thao tác nào (trừ nhả lại), không được nói sai
                            (_, s0, f0, *_), (r, s1, f1, *_) = got
                            hid = lambda s, f: [x for x in zip(s, f) if x[0] != "status"]
                            done = r[0] if isinstance(r, tuple) else r
                            # (`--wake late`: lệnh bấm bị từ chối mà chưa biết chắc thì vẫn báo lại «đã nhả» bằng nhịp nhích, như trước giờ)
                            same = [x for x in hid(s0, f0) if x[0][:4] != "move"] == [x for x in hid(s1, f1) if x[0][:4] != "move"] or name in ("bấm có giữ", "giữ") and [x for x in hid(s1, f1) if x[0] == "down"] == [x for x in hid(s0, f0) if x[0] == "down"]
                            ran = sum(f for x, f in zip(s1, f1) if x.split(" ")[0] in Hands.ONCE)
                            if not same or done in (True, "OK down") and not ran or name == "--wake late" and r[1] and ran:
                                bad.append((name, ends, cut, fate, buying, got))
                        elif got[0] != got[1]:
                            bad.append((name, ends, cut, fate, buying, got))
    ok(not bad and cases == 1820 and strays, "%d ca: «pong» mất / muộn 0,25–2 giây / cụt, lệnh thật chạy / mất câu trả lời / không tới board / bị từ chối → cùng chuỗi lệnh, cùng kết luận, cùng sổ như không mồi" % cases,
       (len(bad), bad[:2]))
    c, b, h, n, log = rig(pongs=lambda k: {"lost": True}, off=((1003.7, 1006),))
    r = stepexec.hid(n, "key enter")
    ok(r == (True, "", True) and b.sent.count("key enter") == 2 and b.ran("key") == 1, "«pong» mất hết, lệnh thật bị «ERR not-connected» → vẫn là TỪ CHỐI chắc chắn: chờ nối lại rồi gửi đúng một lần nữa", (r, b.sent, log))
    # hai dòng của «pong» dính nhau / mẩu sót lại: không dính vào câu trả lời của lệnh thật
    c, b, h, n, log = rig(pongs=lambda k: {"lost": True})
    real = b.write

    def write(data):
        real(data)
        if data == b"ping\n":
            b.way.append((c.t + 0.1, b"po"))
    b.write, h.may_prove = write, None                            # (không cho bộ đếm cứu)
    r = h.send("key enter")
    ok(r == "OK key enter" and h._rx == b"", "«pong» mất phần đuôi và dấu xuống dòng → mẩu sót không dính vào «OK key enter»", (r, c.log, h._rx))


    # câu ERR lạc về NGAY SAU «pong», trước khi lệnh thật được ghi: không phải của lệnh thật (đọc nhầm thành «bị từ chối» là gửi lại = bấm đôi)
    got = []
    for act, word in ((lambda n: stepexec.hid(n, "key enter"), "key"), (stepexec.click, "click")):
        c, b, h, n, log = rig(lambda m, w: {"lost": True}, rtt=0.0)
        real, h.may_prove = b.write, None

        def write(data, b=b, c=c, real=real):
            real(data)
            if data == b"ping\n":
                b.way.append((c.t, b"ERR not-connected\n" * 3))
        b.write = write
        r = act(n)
        got.append((r[0], r[2], b.count(word), b.ran(word)))
    ok(got == [(False, True, 1, 1)] * 2, "câu ERR lạc về cùng lúc với «pong», lệnh thật mất câu trả lời → «không rõ», không gửi lại", got)


def guard_tests():
    print("== 3. Không chen vào lệnh gấp / giữa cử chỉ ==")
    got = {}
    for name, kw, act in (("click + WAKE", {}, lambda h, n: stepexec.click(n)), ("Hands.click", {}, lambda h, n: h.click()), ("--wake late", {"CLICK_WAKE": "late"}, lambda h, n: stepexec.click(n)),
                          ("--press 0.3", {"CLICK_HOLD": 0.3}, lambda h, n: stepexec.click(n)), ("--press 0.3 --wake late", {"CLICK_HOLD": 0.3, "CLICK_WAKE": "late"}, lambda h, n: stepexec.click(n)),
                          ("bấm giữ", {}, lambda h, n: h.hold(1.0)), ("vuốt", {}, lambda h, n: h.swipe(0, 300))):
        for lost in (False, True):
            c, b, h, n, log = rig(lambda m, w, lost=lost: {"lost": lost and w in ("down", "up", "click")}, **kw)
            h.may_prove = None
            act(h, n)
            got[name, lost] = (b.pings, wire(c)[0])
    ok(set(got.values()) == {(1, "ping\n")}, "bấm / bấm có giữ / bấm giữ / vuốt: đúng một `ping`, trước lệnh đầu của cử chỉ; không `ping` nào giữa nhấn và nhả, kể cả nhả gửi lại và nhịp WAKE gửi muộn", got)
    c, b, h, n, log = rig(CLICK_HOLD=0.3)
    stepexec.click(n)
    down, up = when(c, "down\n")[0], when(c, "up\nmove 1 0\nmove -1 0\n")[0]
    ok(abs(up - down - 0.3) < 0.01, "quãng giữ nút không đổi", up - down)
    c, b, h, n, log = rig()                                        # kéo bằng lệnh rời: nhấn … di … nhả, cách quãng
    h.down(); c.t += 2; h.move(40, 0); c.t += 2; h.key("enter"); c.t += 2; h.up(); c.t += 2; h.move(5, 5)
    ok(wire(c) == ["ping\n", "down\n", "move 40 0\n", "key enter\n", "up\n", "ping\n", "move 5 5\n"], "nhấn rồi di rồi nhả bằng lệnh rời: không chen gì tới khi đã nhả", wire(c))
    c, b, h, n, log = rig()
    h.burst(["click"], urgent=True); c.t += 1; h.burst(["home"], urgent=True)
    ok(b.pings == 0, "lệnh `urgent` không bao giờ mồi", wire(c))
    # ngay sau cú bấm mà lệnh mồi của nó kéo dài: ghim góc vẫn phải chờ đủ AFTER_RELEASE kể từ lúc nhả THẬT
    gaps = []
    for pongs in (None, lambda k: {"lost": k <= 3}):
        c, b, h, n, log = rig(pongs=pongs)
        stepexec.click(n); h.send("home")
        gaps.append(when(c, "home\n")[0] - when(c, CLICK)[0])
    ok(all(Hands.AFTER_RELEASE <= g < Hands.AFTER_RELEASE + 0.3 for g in gaps), "mồi kéo dài trước cú bấm → quãng chờ sau khi nhả vẫn đủ", gaps)


def ledger_tests():
    print("== 4. Sổ lệnh, bộ đếm, `ping` của bên gọi ==")
    c, b, h, n, log = rig(lambda m, w: {"lost": w == "key"}, lambda k: {"lost": k == 1})
    r = h.send("key space"); mine = [x for x in log if not x.startswith("lệnh mồi")]
    ok(r == "OK key space" and len(mine) == 1 and "+5 / đã ghi 5 dòng" in mine[0] and "ĐÃ CHẠY" in mine[0] and h._pending == () and not h._owed, "bộ đếm tính cả `ping`: lệnh mất câu trả lời vẫn chứng minh được là đã chạy", (r, log))
    c, b, h, n, log = rig(lambda m, w: {"gone": w == "key"}, lambda k: {"lost": k == 1})
    ok(h.send("key space") == "" and "+4 / đã ghi 5 dòng" in log[-1], "…lệnh thật không tới board → vẫn «không rõ»", log)
    c, b, h, n, log = rig(lambda m, w: {"lost": w == "key"}, lambda k: {"gone": k == 1})
    ok(h.send("key space") == "" and "KHÔNG RÕ" in log[-1] and b.ran("key") == 1, "`ping` không tới board → bộ đếm hụt một → không kết luận (an toàn)", log)
    # câu `status` về muộn quanh lúc mồi + lệnh thật không tới board: không được lấy mốc thấp rồi kết luận nhầm
    bad = []
    for late in [x / 20 for x in range(8, 80)]:
        for miss in (0, 1, 2):
            c, b, h, n, log = rig(lambda m, w: {"late": late} if m == 1 else {"gone": w == "key"}, lambda k: {"gone": k <= miss})
            h.status()
            r = h.send("key space")
            r2 = h.send("key tab")
            if r == "OK key space" or r2 == "OK key tab" or b.ran("key"):
                bad.append((late, miss, r, r2, c.log, log))
    ok(not bad, "`status` muộn 0,4–4 giây quanh lệnh mồi, `ping` mất, lệnh thật không tới board → không bao giờ báo đã chạy", bad[:1])
    for m, free in (("mua", False), ("ngoài", True)):
        c, b, h, n, log = rig()
        h.may_prove = lambda free=free: free
        h.send("key enter")
        ok((h._base is None) is not free and b.sent == ["key enter"], "mốc bộ đếm quanh lệnh mồi: như cũ (%s giai đoạn mua)" % m, h._base)
    # bên gọi tự hỏi `ping` (boardhealth.alive, mở lại cổng) khi «pong» của lệnh mồi còn có thể về
    import boardhealth
    c, b, h, n, log = rig(lambda m, w: {"lost": True}, lambda k: {"lost": k <= 3})
    h.may_prove = None
    h.send("key enter"); left = h._strays
    ok(left == 3 and boardhealth.alive(h, 1) is True and h._pending == ("key", "ping"), "mất mọi «pong» mồi và câu trả lời của lệnh thật, rồi board sống lại → alive() thấy ngay; sổ không nhận «pong» mơ hồ là bằng chứng", (left, h._pending))
    b.plan = lambda m, w: {}
    r = h.send("status"); h._owed = False
    ok(r.startswith("OK ble=") and h._pending == () and h._strays == 0, "…câu trả lời đúng tên của lệnh sau dọn sạch sổ", (h._pending, h._strays))
    got = h.burst(["ping"] * 100)
    ok(got == ["pong"] * 100, "bên gọi gửi 100 `ping` liền → nhận đủ 100 «pong»", len(got))
    c, b, h, n, log = rig(lambda m, w: {"lost": True}, lambda k: {"lost": True})
    h.may_prove = None
    h.send("down"); h._forget()
    ok((h._strays, h._held, h._io_at, h._pending) == (0, False, 0.0, ()), "mở lại cổng (_forget) → quên mọi trạng thái của lệnh mồi")
    # cổng hỏng đúng lúc mồi: lệnh thật tự báo như trước, đã đếm là có thể đã bấm
    for how in ("ghi", "đọc"):
        got = []
        for idle in (None, Hands.PRIME_IDLE):
            c, b, h, n, log = rig(PRIME_IDLE=idle)
            b.dead = True
            if how == "đọc":
                b.dead = False
                b.read = types.MethodType(lambda s, n=1: (_ for _ in ()).throw(OSError("cổng serial rớt")), b)
            try: r = stepexec.click(n)
            except OSError as e: r = str(e)
            got.append((r, h.presses, n._hid_sent, b.sent, h._base))
        ok(got[0] == got[1] and got[0][0] == "cổng serial rớt", "cổng chết lúc %s → ném đúng lỗi cũ, đếm như cũ" % how, got)


def log_tests():
    print("== 5. Nhật ký và số đo ==")
    secret = "Mk9-bi mat77"
    lines = []
    for gap in (0, 0.12):
        for buying in (False, True):
            c, b, h, n, log = rig(pongs=lambda k: {"lost": k % 2})
            h.on_unsure = None
            nav = C.Screen(h, lambda: "Password", c)
            nav.buying, nav.rule_log = buying, lines.append
            r = stepexec.exec_step(nav, {"type": "type", "text": "{{password}}", "clear": True, "gap": gap}, {"password": secret})
            ok(r[0] is True and sum(x.startswith("lệnh mồi trước «") for x in lines) >= 3, "bước gõ (gap %g%s): mất «pong» → ghi vào nhật ký máy" % (gap, ", giai đoạn mua" if buying else ""), (r, lines[-3:]))
    ok(not any(p in x for x in lines for p in secret.split() + [secret, "Mk9", "space", "cmd", "back"]), "nhật ký chỉ có TÊN lệnh, không tham số", lines[:3])

    def boom(x): raise RuntimeError("đĩa đầy")
    c, b, h, n, log = rig(pongs=lambda k: {"lost": k == 1})
    h.on_unsure = boom
    ok(h.send("key enter") == "OK key enter", "ghi nhật ký lỗi không làm hỏng lệnh")
    got = [x for x in ("pong", "ong", "ng", "g", "p", "po", "pon", "pongpong", "ngpong", "o", "n", "OK", "pongOK click", "OK up", "ping") if Hands._PONG.fullmatch(x)]
    ok(got == ["pong", "ong", "ng", "g", "p", "po", "pon", "pongpong", "ngpong"], "mẩu «pong» nhận ra: đầu / đuôi của nó, không phải chữ lẻ còn lại của câu trả lời khác", got)


def cost_tests():
    print("== 6. Chi phí (đồng hồ giả, board trả lời sau %g giây) ==" % RTT)
    step = {"type": "type", "text": "123456", "gap": 0.12}
    for what, act in (("phím", lambda h, nav: stepexec.exec_step(nav, {"type": "key", "name": "enter"}, {})), ("cú bấm tại chỗ", lambda h, nav: stepexec.click(nav)),
                      ("vuốt", lambda h, nav: h.swipe(0, 300)), ("gõ 6 số, gap 0,12", lambda h, nav: stepexec.exec_step(nav, step, {})),
                      ("gõ cả chuỗi", lambda h, nav: stepexec.exec_step(nav, {"type": "type", "text": "abcdefgh", "clear": True}, {}))):
        got = []
        for idle in (None, Hands.PRIME_IDLE):
            c, b, h, n, log = rig(PRIME_IDLE=idle)
            nav = C.Screen(h, lambda: "", c); t = c.t
            act(h, nav); got.append((b.pings, c.t - t, b.sent))
        ok(got[0][2] == got[1][2] and 0 < got[1][0] <= 6 and got[1][1] - got[0][1] <= got[1][0] * (RTT + 0.002), "%s: +%d `ping`, +%.2f giây" % (what, got[1][0], got[1][1] - got[0][1]), got)
    # trần: ảnh cuối → cú bấm của `tap_if` khi mọi «pong» mất
    delay = []
    for lost in (None, False, True):
        c, b, h, n, log = rig(pongs=lambda k: {"lost": bool(lost)}, PRIME_IDLE=None if lost is None else Hands.PRIME_IDLE)
        shots = []

        class Cam(C.Screen):
            def screenshot(self): r = super().screenshot(); shots.append(self.c.t); return r
        nav = Cam(h, lambda: "page" if b.ran("click") else "konami.net Continue", c); nav.buying = True
        stepexec.exec_step(nav, {"type": "tap_if", "text": "konami.net", "tap": "Continue", "timeout": 5}, {})
        t = when(c, CLICK)[0]
        delay.append(t - max(x for x in shots if x < t))
    cap = Hands.PRIME_TRIES * Hands.PRIME_WAIT
    ok(delay[1] - delay[0] < 0.04 and cap - 0.01 < delay[2] - delay[0] < cap + 0.02, "`tap_if`, ảnh cuối → cú bấm: %.2f giây khi không mồi, %.2f khi mồi, %.2f khi mất mọi «pong» (trần +%.2f)" % (*delay, cap), delay)


# ------------------------------------------------------------------ đối chiếu với bản trước ------------------------------------------------------------------
STEPS = (C.BOX, {"type": "key", "name": "enter"}, {"type": "combo", "keys": "gui h"}, {"type": "type", "text": "{{password}}", "clear": True}, {"type": "type", "text": "{{otp}}", "gap": 0.12},
         {"type": "type", "text": "{{password}}", "clear": True, "gap": 0.12}, {"type": "tap", "x": 10, "y": 20}, {"type": "home"}, {"type": "wait", "seconds": 1}, {"type": "tap_text", "text": "Continue", "timeout": 3},
         {"type": "tap_if", "timeout": 3, "repeat": 4, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 7}, {"text": "Other", "key": "esc"}]},
         {"type": "tap_if", "timeout": 3, "text": "konami.net", "tap": "Continue", "then_key": "enter", "repeat": 3})


def play(mods, seed, phase, idle=Hands.PRIME_IDLE, pongs=None, calm=False):
    """Một chuỗi việc ngẫu nhiên với lỗi đường truyền ngẫu nhiên (như nhau ở hai bản). `phase`: "ngoài" | "mua" | "lẫn". `calm`: không có lỗi nào phụ thuộc GIỜ (trễ, board đứng, Bluetooth chớp)."""
    rnd, faults = random.Random(seed), random.Random("lỗi %d" % seed)       # (hai nguồn riêng: số lần rút lỗi không đổi việc kế tiếp)
    eats = rnd.choice((1, 1, 2, 3, 30))
    off = [(x, x + rnd.choice((0.1, 1.0, 6.0))) for x in sorted(1000 + rnd.uniform(0, 90) for _ in range(rnd.choice((0, 0, 1, 3))))]
    attrs = rnd.choice(({}, {}, {}, {"CLICK_HOLD": 0.1}, {"CLICK_WAKE": "late"}, {"CLICK_WAKE": "none"}))
    c, b, h, _, _ = C.rig(mods=mods, **attrs)
    c.t = 1001.0                                                          # (giờ tròn: câu `status` lấy mốc đã xong)
    base = C.pair_plan(faults)
    # Dòng rác (câu ERR của nó bị ghi sổ cho một lệnh khác) và câu trả lời muộn không gặp nhau trong CÙNG một chuỗi: sổ vốn hụt khi có cả hai (có từ trước, xem _answered),
    # khi đó lệnh mồi có thể gửi lúc còn một câu muộn đang tới và chờ nó → giờ gửi lệch.
    drop = ("late", "hang") if calm or seed % 2 else ("junk",)
    # (`status` cụt đuôi: cũng bỏ — mất một chữ số của `cmds=` thì còn đúng dạng hay không tuỳ bộ đếm đang có mấy chữ số, mà bộ đếm của bản có mồi cao hơn)
    b.plan, b.off = (lambda n, w: {k: v for k, v in base(n, w).items() if k not in drop and (k, w) != ("tail", "status")}), () if calm else off
    h.on_unsure = h.may_prove = None
    if mods is NEW:
        h.PRIME_IDLE = idle
        b.pongs = pongs or b.pongs
        if pongs and "CLICK_HOLD" in attrs:                               # (--press chỉ chờ «OK down» bằng quãng giữ 0,1 giây: đường truyền chậm hơn thế thì vốn đã là «không rõ»)
            b.pongs = lambda k: {"late": RTT} if "late" in pongs(k) else pongs(k)
    nav = C.Screen(h, lambda: "page" if b.ran("click", "down") % (eats + 1) == eats else "konami.net Continue", c)
    nav.notes = []                                                        # (hộp bấm bằng phím cần ảnh thật: order_tests)
    nav.rule_log = nav.notes.append
    out = []
    for _ in range(rnd.randint(2, 6)):
        kind, a, st = rnd.randint(0, 9), rnd.randint(-90, 90), rnd.choice(STEPS)
        how = rnd.choice(("buying", "careful"))
        how = how if phase == "mua" or phase == "lẫn" and rnd.random() < 0.5 else None
        try:
            with C.phase(nav, how):
                out.append(mods[1].exec_step(nav, st, {"password": "Ab1 x", "otp": "123456"}) if kind < 5 else
                           (lambda: h.do("home"), lambda: h.move(a, 40), lambda: h.swipe(a, 0), lambda: h.hold(0.3), lambda: (mods[1].click(nav), h.wake_end()))[kind - 5]())
        except OSError as e:
            out.append(str(e))
    mine = [re.sub(r"bộ đếm của board \+-?\d+ / đã ghi \d+", "bộ đếm", x) for x in nav.notes if not x.startswith("lệnh mồi trước «")]      # (chỉ khác ở số dòng đã đếm)
    return {"kết quả": out, "cổng": c.log, "đã chạy": b.fate, "gửi": b.sent, "nhật ký": mine, "sổ": (h._pending, h._owed, h._extra, h._wake_due, h._up_due, h.presses), "hết": c.t, "ping": b.pings}


def pair_tests(rounds=2500):
    print("== 7. Đối chiếu cặp với %s: lỗi ngẫu nhiên trên mọi lệnh không phải `ping` ==" % BEFORE)
    old = C.load_origin(BEFORE)
    if old is None:
        print("  (bỏ qua: bản chép này không có lịch sử git)")
        return
    for phase in ("ngoài", "mua", "lẫn"):
        bad, lines, pings, unsure, wrong = [], 0, 0, 0, []
        for seed in range(rounds):
            a, z = play(old, seed, phase), play(NEW, seed, phase)
            full = z["cổng"]
            z["cổng"], n, a["ping"] = C.no_ping(full), z["ping"], z["ping"]
            lines, pings, unsure = lines + len(z["gửi"]), pings + n, unsure + bool(z["nhật ký"])
            if a != z:
                bad.append((seed, {k: (a[k], z[k]) for k in a if a[k] != z[k]}))
            # `ping` chỉ đứng ngay trước một lệnh đủ điều kiện, cùng lúc với nó (board trả lời tức thì), và cổng đã im quá ngưỡng trước đó
            sent = [x for x in full if x[1] == "gửi"]
            for p, x, y in zip([(0.0,)] + sent, sent, sent[1:] + [(0, "", "")]):
                if x[2] == "ping\n" and (y[2].split(" ")[0].split("\n")[0] not in Hands.ONCE + ("home", "move") or y[0] != x[0] or x[0] - p[0] <= Hands.PRIME_IDLE):
                    wrong.append((seed, p, x, y))
        ok(not bad and not wrong and pings > rounds and unsure > rounds / 8, "%s giai đoạn mua: %d chuỗi (%d có lần «không rõ»), %d lệnh + %d `ping` — bỏ `ping` ra thì cùng chuỗi lệnh, cùng TỪNG GIÂY, cùng kết quả, số cú chạy, sổ, nhật ký" % (
            phase, rounds, unsure, lines, pings), (len(bad), str(bad[:1])[:1500], wrong[:2]))
    same = [s for s in range(rounds) for off in (None, 0) if play(old, s, "lẫn") != play(NEW, s, "lẫn", idle=off)]
    ok(not same, "công tắc tắt (PRIME_IDLE = None / 0): %d chuỗi y hệt %s từng byte, từng giây, không một `ping`" % (rounds, BEFORE), same[:3])
    # «pong» cũng mất / muộn / cụt: giờ gửi dời đi (≤ trần mồi), nhưng vẫn cùng chuỗi lệnh, cùng kết quả, cùng số cú chạy
    bad, lost = [], 0
    for seed in range(rounds):
        rnd = random.Random(-seed - 1); worst, fate = rnd.choice((0.1, 0.5, 0.9)), {}

        def pongs(k):
            if k not in fate:
                fate[k] = rnd.choice(({"lost": True}, {"cut": rnd.randint(1, 3)}, {"late": rnd.choice((0.2, 0.26, 0.3, 0.45))})) if rnd.random() < worst else {"late": RTT}
            return fate[k]
        a, z = play(old, seed, "lẫn", calm=True), play(NEW, seed, "lẫn", pongs=pongs, calm=True)
        lost += sum(x != {"late": RTT} for x in fate.values())
        keys = ("kết quả", "gửi", "đã chạy")
        for x in (a, z):
            x["kết quả"] = re.sub(r"up=\d+", "up=…", repr(x["kết quả"]))      # (lời báo chép cả số giây board đã chạy)
        if any(a[k] != z[k] for k in keys):
            bad.append((seed, {k: (a[k], z[k]) for k in keys if a[k] != z[k]}))
    ok(not bad and lost > rounds, "%d «pong» mất / muộn / cụt: vẫn cùng chuỗi lệnh, cùng kết quả, cùng số cú chạy" % lost, (len(bad), str(bad[:2])[:2500]))


def fuzz_tests(rounds=6000):
    print("== 8. Nhồi ngẫu nhiên cả «pong» lẫn lệnh thật (%d chuỗi): không lệnh nào chạy hai lần, không báo sai ==" % rounds)
    twice, lied, acts, sure, refused, primes = [], [], 0, 0, 0, 0
    for seed in range(rounds):
        rnd = random.Random(seed); worst, cache = rnd.choice((0.05, 0.2, 0.5)), {}

        def fault(n, w=None):
            k = (n, w is None)
            if k not in cache:
                cache[k] = rnd.choice(({"lost": True}, {"lost": True}, {"cut": rnd.randint(1, 4)}, {"late": rnd.choice((0.2, 0.3, 0.6, 0.9, 1.4, 2.0, 4.0))}, {"gone": True},
                                       {"hang": rnd.choice((0.7, 2.0))} if w else {"lost": True})) if rnd.random() < worst else {"late": rnd.choice((0.0, RTT))}
            return cache[k]
        off = [(x, x + rnd.choice((0.05, 0.3, 2.0, 40.0))) for x in sorted(1000 + rnd.uniform(0, 40) for _ in range(rnd.choice((0, 0, 1, 4))))]
        c, b, h, n, log = C.rig(fault, off, CLICK_HOLD=rnd.choice((0.0, 0.0, 0.1)), CLICK_WAKE=rnd.choice(("now", "now", "late", "none")))
        b.pongs = fault
        free = rnd.random() < 0.5
        h.may_prove = lambda: free
        for _ in range(rnd.randint(3, 8)):
            c.t += rnd.choice((0.0, 0.0, 0.5, 3.0))
            k = rnd.randint(0, 7)
            if k < 2:
                (h.status if k else lambda: h.do("home"))()
                continue
            n0, log0 = len(b.sent), len(log)
            word, act = ((("key",), lambda: stepexec.hid(n, "key space")), (("combo",), lambda: stepexec.hid(n, "combo ctrl tab")), (("click", "down"), lambda: stepexec.click(n)),
                         (("type",), lambda: stepexec.hid(n, "type abc", wait=1.0)), (("down",), lambda: (h.hold(0.2), "", True)), (("down",), lambda: (h.swipe(80, 0), "", True)))[k - 2]
            r = act()
            did = sum(f for w, f in zip(b.sent[n0:], b.fate[n0:]) if w.split(" ")[0] in word)
            acts, sure, refused = acts + 1, sure + (r[0] is True), refused + (not r[2])
            if did > 1:
                twice.append((seed, word, r, b.sent[n0:]))
            if not r[2] and did or r[0] and not did and any("ĐÃ CHẠY" in x for x in log[log0:]):
                lied.append((seed, word, r, b.sent[n0:], log[log0:]))
        primes += h.primes
    ok(not twice and not lied and sure > 1000 and refused > 10 and primes > rounds, "%d lệnh, %d `ping`: không lệnh nào chạy hai lần; «đã chạy» / «chưa làm» đều đúng" % (acts, primes), (len(twice), len(lied), sure, refused, twice[:1], lied[:1]))


def order_tests():
    C.PASS = C.FAIL = 0
    C.pair_tests(800, 1200, BEFORE)                                       # cả chặng mua qua jobflow, hộp Apple có / không `key_dialogs`, bước bất kỳ (tiến trình riêng cho mỗi bản)
    global PASS, FAIL
    PASS, FAIL = PASS + C.PASS, FAIL + C.FAIL


TESTS = (when_tests, pong_tests, guard_tests, ledger_tests, log_tests, cost_tests, pair_tests, fuzz_tests, order_tests)


def main(names):
    real = hands.time, stepexec.time
    try:
        for fn in TESTS:
            if not names or fn.__name__ in names:
                fn()
    finally:
        hands.time, stepexec.time = real
    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if FAIL == 0 else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
