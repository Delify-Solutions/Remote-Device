#!/usr/bin/env python3
"""
Câu trả lời của board tới MUỘN / mất / lặp / đảo / lẫn dòng log: một lệnh bấm hay một phím không bao giờ chạy HAI lần (hands.py, stepexec.py, jobflow.py).

«ERR not-connected» không mang tên lệnh. Trước đây ERR muộn của lệnh TRƯỚC bị đọc thành «lệnh bấm vừa gửi bị từ chối» → bấm lần nữa trong khi cú đầu đã chạy.
Board giả ở đây trả lời như firmware thật (app/firmware/esp32_hid): đúng một dòng mỗi lệnh, đúng thứ tự; việc trễ / mất / chèn log là của đường truyền. Đồng hồ giả.

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_late_reply.py
"""
from __future__ import annotations
import os, random, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path[:0] = [APP, HERE]
import hands
import jobflow
import stepexec
from hands import Hands

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✅", name)
    else:
        FAIL += 1
        print("  ❌", name, "→", ctx)


class Clock:
    """Đồng hồ giả: ngủ là nhảy giờ. `log` = mọi quãng nghỉ và mọi lần ghi ra cổng, theo thứ tự."""
    def __init__(self): self.t, self.log = 1000.0, []
    def time(self): return self.t
    perf_counter = monotonic = time
    def sleep(self, s):
        self.log.append((round(self.t, 6), "nghỉ", round(s, 6)))
        self.t += max(0.0, s)
    def __getattr__(self, k):                       # strftime…
        import time as real
        return getattr(real, k)


class Board:
    """Cổng serial + firmware giả. `plan(n, lệnh)` → {lost, late, dup, log} cho câu trả lời của lệnh thứ n; `up(t)` = Bluetooth có đang nối lúc t không.
    `ran` = những lệnh ĐÃ chạy thật (tới iPhone).
    `ping` (lệnh mồi của Hands): trả «pong» dù Bluetooth có nối hay không, như firmware; không chiếm số thứ tự của `plan` (cùng kịch bản lỗi có mồi hay không mồi).
    `pongs(k)` → {lost, late, cut} cho «pong» thứ k."""
    pongs = staticmethod(lambda k: {})
    pings = 0

    def __init__(self, clock, plan=None, up=None):
        self.c, self.plan, self.up = clock, plan or (lambda n, w: {}), up or (lambda t: True)
        self.timeout, self.q, self.way, self.free, self.n, self.ran, self.swap, self.gone = 2.0, b"", [], 0.0, 0, [], None, 0.0

    def write(self, data):
        self.c.log.append((round(self.c.t, 6), "gửi", data.decode()))
        for cmd in data.decode().split("\n"):
            if not cmd:
                continue
            w = cmd.split(" ")[0]
            if w == "ping":
                self.pings += 1
                how = self.pongs(self.pings) or {}
                self.free = max(self.free, self.c.t)
                if not how.get("lost"):
                    self.gone = max(self.gone, self.free + how.get("late", 0.0))
                    self.way.append((self.gone, ("pong"[how.get("cut", 0):] + "\n").encode()))
                continue
            self.n += 1
            how = self.plan(self.n, w) or {}
            t = max(self.free, self.c.t) + how.get("hang", 0.0)         # (hang: board đứng chừng ấy giây rồi mới làm lệnh này — và mọi lệnh sau nó)
            took = 0.002 + (0.001 * max(abs(int(v)) for v in cmd.split(" ")[1:3]) if w == "move" else 0.05 if w in ("home", "combo") else 0.0)
            if w == "status":
                text = "OK ble=" + ("connected" if self.up(t) else "disconnected")
            elif self.up(t):
                self.ran.append((round(t, 4), w))
                text = "OK " + (cmd if w == "key" else "type %d" % (len(cmd) - 5) if w == "type" else w)
            else:
                text, took = "ERR not-connected", 0.001
            self.free = t + took
            if how.get("log"):
                self.way.append((self.free, b"[D][BLE] not-connected?\n"))
            if not how.get("lost"):
                self.gone = max(self.gone, self.free + how.get("late", 0.0))         # trễ trên đường truyền không đổi thứ tự
                self.way += [(self.gone, (text + "\n").encode())] * (2 if how.get("dup") else 1)
        if self.swap:                               # đảo hai câu trả lời (firmware không làm vậy; phải an toàn cả khi có)
            i, j = self.swap
            if len(self.way) > max(i, j):
                (a, x), (b, y) = self.way[i], self.way[j]
                self.way[i], self.way[j], self.swap = (a, y), (b, x), None

    def _arrive(self):
        while self.way and self.way[0][0] <= self.c.t:
            self.q += self.way.pop(0)[1]

    def reset_input_buffer(self): self._arrive(); self.q = b""
    def flush(self): pass

    @property
    def in_waiting(self): self._arrive(); return len(self.q)

    def read(self, n=1):
        self._arrive()
        if not self.q:
            end = self.c.t + self.timeout
            self.c.t = max(self.c.t, min(end, self.way[0][0])) if self.way else end
            self.c.t += 1e-6
            self._arrive()
        out, self.q = self.q[:n], self.q[n:]
        return out

    def count(self, *words): return sum(w in words for _, w in self.ran)


def rig(plan=None, up=None, **attrs):
    """(đồng hồ, board, Hands thật, nav tối thiểu) — hands / stepexec / jobflow dùng đồng hồ giả này."""
    c = Clock()
    hands.time = stepexec.time = c
    h = Hands.__new__(Hands)
    h.ser, h._rx, h._sent_at, h.port = Board(c, plan, up), b"", 0.0, "GIA"
    for k, v in attrs.items():
        setattr(h, k, v)
    return c, h.ser, h, types.SimpleNamespace(h=h)


KEY = lambda n: stepexec.hid(n, "key enter")
#          tên, làm, các lệnh tính là «đã chạy»
ACTS = (("bấm", stepexec.click, ("click", "down")), ("phím", KEY, ("key",)), ("tổ hợp", lambda n: stepexec.hid(n, "combo gui h"), ("combo",)),
        ("gõ", lambda n: stepexec.hid(n, "type abc", wait=1.0), ("type",)))
LOW = (("Hands.click", lambda h: h.click(), "click"), ("Hands.key", lambda h: h.key("enter"), "key"), ("Hands.do", lambda h: h.do("combo gui space"), "combo"),
       ("Hands.type", lambda h: h.type("abc"), "type"), ("Hands.down", lambda h: h.down(), "down"))


def one_fault_tests():
    print("== 1. MỘT lỗi đường truyền ngay trước / trong lệnh bấm, phím: chạy đúng một lần ==")
    late = (0.3, 0.45, 0.6, 0.8, 1.0, 1.3, 1.6, 1.8, 2.0, 2.5, 3.0, 3.6, 5.0)
    for name, act, words in ACTS:
        for keep in ((0.0, 0.1) if name == "bấm" else (0.0,)):
            bad, sure = [], 0
            for d in late:
                for lost in (False, True):          # câu trả lời của CHÍNH lệnh này: có / mất
                    for prev in ("move 50 60", "home", "key back"):
                        # lệnh trước bị từ chối thật (Bluetooth nối lại ngay sau đó), câu ERR của nó tới muộn d giây
                        c, b, h, n = rig(lambda k, w, d=d, lost=lost: {"late": d} if k == 1 else {"lost": True} if lost and k == 2 else {}, up=lambda t: t > 1000.05, CLICK_HOLD=keep)
                        h.send(prev)
                        r = act(n)
                        sure += r == (True, "", True)
                        if b.count(*words) != 1 or r[2] is not True or (r[0] and lost):
                            bad.append((prev, d, lost, r, b.ran))
            ok(not bad and sure >= 15, "%s%s: ERR muộn 0,3–5 s của lệnh trước → chạy đúng một lần; câu trả lời của chính nó mất thì báo «không rõ» (không bao giờ «chưa bấm»)"
               % (name, " có giữ" if keep else ""), (sure, bad[:3]))
    for name, act, word in LOW:
        bad = []
        for d in late:
            for lost in (False, True):
                c, b, h, n = rig(lambda k, w, d=d, lost=lost: {"late": d} if k == 1 else {"lost": True} if lost and k == 2 else {}, up=lambda t: t > 1000.05)
                h.send("move 50 60")
                r = act(h)
                if b.count(word) != 1 or lost and r.startswith(("OK", "ERR")):
                    bad.append((d, lost, r, b.ran))
        ok(not bad, "%s: như trên — im lặng / ERR của lệnh khác không làm nó gửi lại" % name, bad[:3])
    # Bluetooth rớt ngay SAU cú bấm: nhịp nhích bị từ chối, «OK click» mất → hai dòng ERR đều KHÔNG phải của cú bấm
    c, b, h, n = rig(lambda k, w: {"lost": True} if w == "click" else {}, up=lambda t: not 1000.501 < t < 1003)
    r = stepexec.click(n)
    ok(b.count("click") == 1 and r[0] is False and r[2] is True, "«OK click» mất + nhịp nhích bị từ chối → không bấm lại, báo «không rõ»", (r, b.ran))
    # câu trả lời LẶP (firmware không làm vậy): ERR thừa của lệnh trước nằm đúng chỗ câu trả lời của lệnh này
    for name, act, words in ACTS:
        for lost in (False, True):
            c, b, h, n = rig(lambda k, w: {}, up=lambda t: t > 1000.05)
            h.send("home")
            real, words_ = b.write, words

            def write(data, b=b, c=c, real=real, words=words_):         # bản lặp của câu ERR vừa đọc tới ngay sau khi lệnh kế được gửi
                if data.decode().split("\n")[0].split(" ")[0] in words and not b.count(*words):
                    b.way.append((c.t, b"ERR not-connected\n"))
                real(data)
            b.write = write
            b.plan = lambda k, w, words=words_, lost=lost: {"lost": lost and w == "move"}      # (cú bấm: kèm mất câu của nhịp nhích)
            r = act(n)
            if b.count(*words) != 1 or r[2] is not True:
                ok(False, "ERR bị LẶP lọt vào chỗ câu trả lời của lệnh «%s»" % name, (lost, r, b.ran, c.log))
                break
        else:
            ok(True, "ERR bị LẶP lọt vào chỗ câu trả lời của lệnh «%s» → vẫn chỉ chạy một lần, không báo «chưa bấm»" % name)
    got = []
    for name, act, word in LOW[1:] + (("stepexec.click", None, "click"),):
        # …ở đường Hands.do / Hands.type; và cú bấm mà «OK click» của nó còn tới SAU hai câu của nhịp nhích
        c, b, h, n = rig()
        real, h.wait_connected = b.write, lambda t, h=h: h.status()

        def write(data, b=b, c=c, real=real):
            first = not b.n
            real(data)
            if first:
                b.way = [(c.t + 0.01, x) for x in (b"ERR not-connected\n", *(y for _, y in b.way[1:]), b.way[0][1])]
        b.write = write
        r = act(h) if act else stepexec.click(n)
        got.append((name, b.count(word), r if act else r[2]))
    ok(got == [(name, 1, "") for name, _, _ in LOW[1:]] + [("stepexec.click", 1, True)], "«OK» của chính lệnh tới sau một dòng ERR lạc, trong lúc chờ nối lại → không gửi lại, báo «không rõ»", got)
    # ĐẢO hai câu trả lời bất kỳ trong mạch bấm; dòng log có chữ «not-connected» chen vào mọi chỗ
    bad = []
    for swap in ((0, 1), (0, 2), (1, 2), None):
        for lost in (0, 1, 2, 3):
            c, b, h, n = rig(lambda k, w, lost=lost: {"log": True, "lost": k == lost})
            b.swap = swap
            r = stepexec.click(n)
            if b.count("click") != 1 or r[2] is not True or (lost != 1 and not r[0]):
                bad.append((swap, lost, r, b.ran))
    c, b, h, n = rig(lambda k, w: {"log": True, "lost": True})
    r = KEY(n)
    ok(not bad and b.count("key") == 1 and r[2] is True, "đảo thứ tự câu trả lời + dòng log «not-connected» chen giữa → một cú bấm / một phím", (bad[:3], r))


def true_refusal_tests():
    print("== 2. Bluetooth rớt THẬT đúng lúc bấm: vẫn chờ nối lại rồi bấm đúng một cú, không thành «không rõ» ==")
    for name, act, words in ACTS:
        for keep in ((0.0, 0.1) if name == "bấm" else (0.0,)):
            bad = []
            for back in (0.3, 1.0, 2.5, 6.0):
                for log in (False, True):
                    c, b, h, n = rig(lambda k, w, log=log: {"log": log}, up=lambda t, back=back: not 1000.45 < t < 1000.45 + back, CLICK_HOLD=keep)
                    h.send("move 50 60")
                    c.t = 1000.46
                    r = act(n)
                    if r != (True, "", True) or b.count(*words) != 1:
                        bad.append((back, log, r, b.ran, c.log))
            ok(not bad, "%s%s: rớt 0,3–6 s rồi nối lại → đúng một lần, xong" % (name, " có giữ" if keep else ""), bad[:2])
            c, b, h, n = rig(up=lambda t: False, CLICK_HOLD=keep)
            r = act(n)
            ok(r == (False, "Bluetooth chưa nối với iPhone", False) and b.count(*words) == 0, "%s%s: không nối lại được → báo chắc chắn CHƯA làm" % (name, " có giữ" if keep else ""), r)
    # lệnh trước cũng bị từ chối, trả lời kịp: sổ không còn nợ gì → ERR của cú bấm vẫn là chắc chắn
    c, b, h, n = rig(up=lambda t: t > 1004)
    h.send("home"); h.send("move 5 5")
    r = stepexec.click(n)
    ok(r == (True, "", True) and b.count("click") == 1, "rớt từ trước cú bấm vài lệnh → nối lại rồi bấm một cú", (r, b.ran))
    # câu trả lời muộn đã tới trong lúc con trỏ đứng yên (trước khi gửi lệnh bấm): được ghi sổ rồi mới bỏ → ERR thật của cú bấm vẫn nhận ra được
    for d in (0.6, 0.9, 1.4):
        c, b, h, n = rig(lambda k, w, d=d: {"late": d} if k == 1 else {}, up=lambda t: not 1001.5 < t < 1005)
        h.send("move 50 60"); c.t = max(c.t, 1001.6)
        r = stepexec.click(n)
        ok(r == (True, "", True) and b.count("click") == 1 and h._pending == (), "câu trả lời muộn (%.1f s) đã về trước lệnh bấm: dọn hàng chờ mà vẫn ghi sổ → rớt thật vẫn được bấm bù đúng một cú" % d, (r, b.ran))
    # câu muộn chiếm hết chỗ của mạch bấm (3 dòng) → đọc tiếp tới câu của chính cú bấm: bấm xong là «xong», bị từ chối thật là bấm bù
    got = []
    for up in (lambda t: True, lambda t: t > 1006):
        c, b, h, n = rig(lambda k, w: {"late": 2.5} if k <= 3 else {}, up=up)
        h.burst(["move 1 0", "move -1 0", "move 5 5"], wait=0.5)
        got.append((stepexec.click(n), b.count("click")))
    ok(got == [((True, "", True), 1)] * 2, "ba câu trả lời muộn tới ngay sau khi gửi lệnh bấm → vẫn đọc ra câu của chính cú bấm (OK, hoặc từ chối thật rồi bấm bù một cú)", got)
    c, b, h, n = rig(up=lambda t: False)            # lệnh nhả (urgent) không chờ board im: câu đã nằm sẵn trong bộ đệm vẫn phải được ghi sổ
    h._pending, b.q = ("down",), b"ERR not-connected\n"
    r = h.burst(["up"], urgent=True)
    ok(r == ["ERR not-connected"] and h._pending == (), "lệnh gửi gấp: câu trả lời đã về được ghi sổ rồi mới bỏ → sổ không còn nợ ảo", (r, h._pending))
    # nửa dòng còn trong bộ đệm lúc gửi lệnh kế: ghép tiếp chứ không mất
    c, b, h, n = rig()
    h._pending, h._rx = ("move",), b"OK mo"
    b.way = [(c.t + 0.02, b"ve\n")]
    r = h.send("key enter")
    c2, b2, h2, _ = rig()
    h2._rx = b"[D] nua dong lo"
    r2 = h2.send("key enter")
    ok(r == "OK key enter" and h._pending == () and r2 == "OK key enter", "câu trả lời mới về một nửa → đọc tiếp cho trọn; nửa dòng log khi không còn nợ gì → bỏ, không dính vào câu trả lời kế", (r, h._pending, r2))


def fuzz_tests(rounds=6000):
    print("== 3. Nhồi ngẫu nhiên: trễ, mất, dòng log, Bluetooth chớp tắt (%d chuỗi) ==" % rounds)
    twice, lied, acts, refused, unclear = [], [], 0, 0, 0
    for seed in range(rounds):
        rnd = random.Random(seed)
        worst = rnd.choice((0.1, 0.3, 0.5))
        cache = {}

        def plan(k, w):
            if k not in cache:
                x = rnd.random()
                cache[k] = {"late": rnd.choice((0.3, 0.6, 0.9, 1.4, 1.8, 3.0, 5.0))} if x < worst else {"lost": True} if x < worst * 1.4 else {}
                cache[k]["log"] = rnd.random() < 0.1
            return cache[k]
        flips = sorted(1000 + rnd.uniform(0, 40) for _ in range(rnd.choice((0, 1, 4, 12))))
        c, b, h, n = rig(plan, up=lambda t: sum(f <= t for f in flips) % 2 == 0, CLICK_HOLD=rnd.choice((0.0, 0.0, 0.1)))
        for _ in range(rnd.randint(2, 6)):
            for _ in range(rnd.randint(0, 2)):
                rnd.choice((lambda: h.do("home"), lambda: h.move(50, 60), lambda: h.send("move 5 5"), h.status, lambda: h.burst(list(Hands.WAKE))))()
            name, act, words = rnd.choice(ACTS)
            before = b.count(*words)
            r = act(n)
            did = b.count(*words) - before
            acts += 1
            refused, unclear = refused + (not r[2]), unclear + (r[2] and not r[0])
            if did > 1:
                twice.append((seed, name, r, did))
            if did and not r[2]:
                lied.append((seed, name, r, did))
    ok(not twice and not lied and refused > 10 and unclear > 200, "%d lệnh bấm / phím: không lệnh nào chạy hai lần, không lần nào báo «chưa bấm» khi đã bấm" % acts,
       (len(twice), len(lied), refused, unclear, twice[:2], lied[:2]))


class Screen:
    """Nav giả có Hands THẬT trên board giả: con trỏ luôn tới đích; `text()` = chữ trên màn."""
    def __init__(self, h, text): self.h, self.e, self.text, self.miss = h, self, text, None
    def screenshot(self): hands.time.t += 0.3; return {"txt": self.text()}
    def read_text(self, img=None, **k): return img["txt"]
    def text_lines(self, img=None, **k): return []
    def find_text(self, a, img=None, **k): return (300, 300) if stepexec.norm_text(a) in stepexec.norm_text(img["txt"]) else None
    def tap_at(self, x, y, click=True, verify=None, **k):
        self.h.do("home"); self.h.move(50, 60)
        return verify is None or bool(verify(self.screenshot()))


def money_tests():
    print("== 4. Giai đoạn MUA: không rõ cú bấm / phím đã chạy chưa → không gửi lại, chỉ nhìn ==")
    import contextlib
    box = lambda b, eats: (lambda: "Data Transfer" if eats and b.count("click", "down", "key") >= eats else "You're all set OK")
    step = {"type": "tap_if", "timeout": 5, "cases": [{"text": "You're all set", "tap": "OK", "repeat": 7}]}
    keyed = {"type": "tap_if", "timeout": 5, "cases": [{"text": "You're all set", "key": "enter", "repeat": 7}]}
    for what, st, word in (("bấm", step, "click"), ("phím", keyed, "key")):
        bad = []
        for careful in (False, True):
            for eats in (None, 1, 2, 3):
                for mute in (1, 2, 3):              # mất câu trả lời của cú thứ mấy
                    seen = [0]
                    c, b, h, _ = rig(lambda k, w, mute=mute: {"lost": seen.__setitem__(0, seen[0] + 1) or seen[0] == mute} if w == word else {})
                    n = Screen(h, box(b, eats))
                    n.buying = not careful
                    with stepexec.careful_ocr(n) if careful else contextlib.nullcontext():
                        r = stepexec.exec_step(n, st, {})
                    want = min(mute, eats or 99)    # tới cú không rõ là hết; hộp đóng trước đó thì thôi ở đó
                    if b.count(word) != want or r[0] is not bool(eats and eats <= mute) or r[2] is not True or not r[0] and "không bấm lại" not in r[1]:
                        bad.append((careful, eats, mute, r, b.count(word)))
        ok(not bad, "bước «nếu thấy» có `repeat`, %s: mất câu trả lời ở lần 1–3 → không gửi thêm; hộp đóng thì bước xong, còn đó thì hỏng" % what, bad[:3])
    got = []                                        # cú không rõ là cú CUỐI được khai: hỏng ngay, không nhìn tiếp rồi bấm sang hộp kế
    for careful in (False, True):
        c, b, h, _ = rig(lambda k, w: {"lost": w == "click"})
        n = Screen(h, lambda b=b: "Second box Close" if b.count("click") else "First box Buy")
        n.buying = not careful
        with stepexec.careful_ocr(n) if careful else contextlib.nullcontext():
            r = stepexec.exec_step(n, {"type": "tap_if", "timeout": 5, "cases": [{"text": "First box", "tap": "Buy", "repeat": 1}, {"text": "Second box", "tap": "Close"}]}, {})
        got.append((r[0], r[2], b.count("click")))
    ok(got == [(False, True, 1)] * 2, "cú không rõ mà đã hết số lần khai → bước hỏng ngay, hộp kế không bị bấm", got)
    kept, real_keep = [], stepexec._keep_unclosed      # bằng chứng «bấm mà hộp không đóng»: mỗi cú một lần
    stepexec._keep_unclosed = lambda nav, c, img, last: kept.append(last)
    try:
        seen = [0]
        c, b, h, _ = rig(lambda k, w: {"lost": seen.__setitem__(0, seen[0] + 1) or seen[0] == 2} if w == "click" else {})
        n = Screen(h, lambda: "You're all set OK")
        n.buying = True
        stepexec.exec_step(n, step, {})
    finally:
        stepexec._keep_unclosed = real_keep
    ok([bool(x) for x in kept] == [True, False], "bằng chứng của cú bấm đã chạy không bị lưu lần nữa sau cú không rõ", kept)
    # nút của bảng mua App Store (retry 2): cú thứ nhất chắc chắn đã gửi mà bảng y nguyên → được bấm lại; cú nào không rõ là cú cuối
    real = stepexec.sheet_state, stepexec._patch_same
    stepexec.sheet_state = lambda lines, alts, o: ({"pos": (10, 10), "name": "", "price": "$1"}, "", False)
    stepexec._patch_same = lambda *a, **k: True
    try:
        got = []
        for mute in (None, 1, 2):
            seen = [0]
            c, b, h, _ = rig(lambda k, w, mute=mute: {"lost": seen.__setitem__(0, seen[0] + 1) or seen[0] == mute} if w == "click" else {})
            n = Screen(h, lambda: "App Store Purchase")
            n.sheet_ready = n.buying = True
            r = stepexec.exec_step(n, {"type": "tap_text", "text": "Purchase", "sheet": "App Store", "confirm": "Sign in with Apple ID", "confirm_wait": 50, "retry": 2, "retry_after": 8, "money": True}, {})
            got.append((b.count("click"), r[0], r[2]))
    finally:
        stepexec.sheet_state, stepexec._patch_same = real
    ok(got == [(3, False, True), (1, False, True), (2, False, True)], "nút «Purchase» của bảng mua: board luôn báo OK → đủ 3 cú như cũ; không rõ ở cú 1 / 2 → dừng ở đúng cú đó", got)
    # ERR muộn của lệnh trước ở mọi độ trễ: mỗi bước mua một cú
    bad = []
    for d in (0.45, 0.8, 1.2, 1.4, 1.7, 2.2, 3.0):
        for lost in (False, True):
            moves = [0]

            def plan(k, w, d=d, lost=lost):
                if w == "click":
                    return {"lost": lost}
                moves[0] += w == "move"
                return {"late": d} if w == "move" and moves[0] == 1 else {}
            c, b, h, _ = rig(plan)
            real_up = b.up
            b.up = lambda t, b=b: not (b.n and moves[0] == 1 and b.plan_word == "move")
            w0 = b.plan
            b.plan = lambda k, w, b=b, w0=w0: (setattr(b, "plan_word", w), w0(k, w))[1]
            n = Screen(h, lambda: "Sign In")
            n.buying = True
            r = stepexec.exec_step(n, {"type": "tap_text", "text": "Sign In", "timeout": 5}, {})
            if b.count("click") != 1 or r[2] is not True or r[0] is lost:
                bad.append((d, lost, r, b.ran))
    ok(not bad, "«Sign In» (xác nhận mua) sau một lệnh di chuột có ERR muộn → đúng một cú, không báo «chưa bấm»", bad[:2])
    # gõ mật khẩu (`clear`): ngoài giai đoạn mua vẫn làm lại «xoá + gõ» một lần như cũ; giai đoạn mua thì không gửi lại phím nào
    got = []
    for buying in (False, True):
        seen = [0]
        c, b, h, _ = rig(lambda k, w: {"lost": seen.__setitem__(0, seen[0] + 1) or seen[0] == 1} if w == "type" else {})
        n = Screen(h, lambda: "Password")
        n.buying = buying
        r = stepexec.exec_step(n, {"type": "type", "text": "abc", "clear": True}, {})
        got.append((r[0], r[2], b.count("type")))
    ok(got == [(True, True, 2), (False, True, 1)], "bước gõ có `clear`, board im: ngoài giai đoạn mua xoá rồi gõ lại; giai đoạn mua không gõ lại", got)
    # board ĐỨNG / Bluetooth rớt vài giây đúng lúc gõ (đơn thật 2026-12-30): chờ nó trả lời lại rồi mới xoá + gõ lại từ đầu, tối đa 3 lượt
    step, words = {"type": "type", "text": "abcdefgh", "clear": True}, lambda b: [w for _, w in b.ran]
    # …bước mật khẩu THẬT của eFootball gõ từng ký tự (`gap` 0,12) vào MỘT ô: board im ở ký tự thứ 6 (ô còn 5 dấu chấm) — cũng phải xoá sạch và gõ lại từ đầu
    for text, fine in (("abcdefgh", True), ("{{otp}}", False)):
        seen = [0]
        c, b, h, _ = rig(lambda k, w: {"hang": 9.0} if w == "type" and not seen.__setitem__(0, seen[0] + 1) and seen[0] == 6 else {})
        r = stepexec.exec_step(Screen(h, lambda: "Password"), dict(step, text=text, gap=0.12), {"otp": "12345678"})
        ok((r == (True, "", True) and words(b)[-10:] == ["combo", "key"] + ["type"] * 8 and b.count("type") == 14) if fine else (r[0] is False and b.count("type") == 6),
           "gõ TỪNG ký tự có xoá ô, board im ở ký tự 6 → xoá sạch, gõ lại đủ từ đầu" if fine else "…riêng {{otp}} (mỗi số một ô) thì bước dừng ở đó, không gõ mù tiếp", (r, b.ran))
    for hang in (4.0, 9.0, 15.0, 22.0):
        seen = [0]
        c, b, h, _ = rig(lambda k, w: {"hang": hang} if w == "type" and not seen.__setitem__(0, seen[0] + 1) and seen[0] == 1 else {})
        r = stepexec.exec_step(Screen(h, lambda: "Password"), step, {})
        ok(r == (True, "", True) and words(b) == ["combo", "key", "type"] * 2 and b.ran[3][0] > b.ran[2][0] and b.ran[2][0] > 1000 + hang,
           "board đứng %g giây lúc gõ → chờ nó làm xong lệnh cũ, rồi xoá sạch và gõ lại từ đầu" % hang, (r, b.ran))
        # …giai đoạn MUA: không hỏi, không gửi lại gì
        seen = [0]
        c, b, h, _ = rig(lambda k, w: {"hang": hang} if w == "type" else {})
        n = Screen(h, lambda: "Password")
        n.buying = True
        r = stepexec.exec_step(n, step, {})
        ok(r == (False, "board không phản hồi (không rõ lệnh đã chạy hay chưa)", True) and [x[2].split(" ")[0].strip() for x in c.log if x[1] == "gửi" and x[2] != "ping\n"] == ["combo", "key", "type"],
           "…giai đoạn MUA: đúng ba lệnh như cũ (ngoài lệnh mồi), không `status`, không gõ lại, lời báo như cũ", (r, c.log[-3:]))
    down = [0.0]
    c, b, h, _ = rig(lambda k, w: {"lost": True} if w == "type" and down[0] == 0 and not down.__setitem__(0, 1000 + 12.0) else {}, up=lambda t: not (down[0] and t < down[0]))
    r = stepexec.exec_step(Screen(h, lambda: "Password"), step, {})
    ok(r[0] is True and words(b)[-3:] == ["combo", "key", "type"] and b.ran[-3][0] > 1012, "Bluetooth rớt 12 giây ngay sau khi gõ → chờ nối lại rồi mới xoá + gõ lại", (r, b.ran))
    c, b, h, _ = rig(lambda k, w: {"hang": 1e6} if w == "type" else {})
    r = stepexec.exec_step(Screen(h, lambda: "Password"), step, {})
    ok(r[0] is False and r[1].startswith("board không phản hồi") and "không trả lời cả lệnh `status`" in r[1] and b.count("type") == 1 and c.t < 1040,
       "board chết hẳn → hỏng sau ~25 giây chờ, không gõ mù, lời báo nói board không trả lời cả `status`", (r, c.t))
    c, b, h, _ = rig(lambda k, w: {"lost": w == "type"})
    r = stepexec.exec_step(Screen(h, lambda: "Password"), step, {})
    ok(r[0] is False and r[1].startswith("board không phản hồi") and "vẫn trả lời `status`" in r[1] and b.count("type") == 3, "lệnh gõ nào cũng mất trả lời → đúng 3 lượt rồi hỏng, nói rõ board vẫn trả lời", (r, b.ran))


def unlock_tests():
    print("== 5. Gỡ lỗi mua (sau mốc tiền): cú bấm không rõ → nhìn, không bấm lại ==")

    class Flow(jobflow.JobFlow):
        def __init__(self, nav): self.nav, self.abort, self._rc, self.said = nav, None, {"touched": False}, []
        def _say(self, text, kind=""): self.said.append(text)
        def _rc_look(self, img=None, rc=None):
            hands.time.t += 0.3
            return {"kind": "list" if self.gone() else "error", "pos": (10, 10), "why": "", "bal": None, "ab": None}
    got = []
    for lost, eats in ((False, 2), (True, 1), (True, None)):
        seen = [0]
        c, b, h, _ = rig(lambda k, w: {"lost": seen.__setitem__(0, seen[0] + 1) or (lost and seen[0] == 1)} if w == "click" else {})
        jobflow.time = c
        fl = Flow(Screen(h, lambda: ""))
        fl.gone = lambda: bool(eats) and b.count("click") >= eats
        cur = fl._rc_go(fl._rc_look(), "OK của hộp lỗi mua", ("list",), c.t + 600)
        got.append((cur["kind"], b.count("click"), "không bấm lại" in cur["why"]))
    ok(got == [("list", 2, False), ("list", 1, False), ("late", 1, True)], "board báo OK mà màn y nguyên → bấm lại như cũ; không rõ mà màn đã đi → làm tiếp; không rõ, màn y nguyên → đối soát", got)


def status_tests():
    print("== 6. Hỏi board (board_problem / preflight): câu trả lời đầu mất hoặc là của lệnh trước ==")
    got = []
    for plan, up in ((lambda k, w: {"lost": k == 1}, True), (lambda k, w: {"lost": k <= 2}, True), (lambda k, w: {"lost": True}, True), (lambda k, w: {}, False), (lambda k, w: {"lost": k == 1}, False)):
        c, b, h, n = rig(plan, up=lambda t, up=up: up)
        got.append((stepexec.board_problem(n), b.n))
    ok(got == [("", 2), ("", 3), ("board ESP32 không trả lời (kiểm tra cáp USB / nguồn của board)", 3), ("Bluetooth chưa nối với iPhone", 3), ("Bluetooth chưa nối với iPhone", 3)],
       "mất câu trả lời `status` đầu (hoặc hai câu đầu) → hỏi tiếp và biết board tốt; mất cả ba → «không trả lời»", got)
    c, b, h, n = rig(lambda k, w: {"late": 0.7} if k == 1 else {}, up=lambda t: t > 1000.05)
    h.send("home")
    why = stepexec.board_problem(n)
    ok(why == "" and b.n == 2, "ERR muộn của lệnh trước không bị đọc thành câu trả lời của `status`", (why, b.n))


def normal_tests():
    print("== 7. Board bình thường: chuỗi lệnh và quãng nghỉ của một cú bấm / phím y như trước ==")
    c, b, h, n = rig()
    h.send("move 50 60"); c.log.clear(); t = c.t
    stepexec.click(n); KEY(n); h.send("home")
    acts = [(k, v) for _, k, v in c.log]
    naps = [round(v, 2) for k, v in acts if k == "nghỉ"]
    ok([v for k, v in acts if k == "gửi"] == ["ping\n", "click\nmove 1 0\nmove -1 0\n", "key enter\n", "ping\n", "home\n"] and naps[0] == Hands.CLICK_DWELL and len(naps) == 3 and naps[1] <= Hands.MIN_GAP
       and naps[2] <= Hands.AFTER_RELEASE + 0.15 and c.t - t < 1.4, "đứng yên 0,5 s → một mạch bấm; phím chờ nhịp ngắn; ghim góc chờ AFTER_RELEASE; chỉ thêm một lệnh mồi sau mỗi quãng nghỉ dài, không quãng nghỉ nào thêm", (acts, c.t - t))


def main():
    real = hands.time, stepexec.time, jobflow.time
    try:
        for fn in (one_fault_tests, true_refusal_tests, fuzz_tests, money_tests, unlock_tests, status_tests, normal_tests):
            fn()
    finally:
        hands.time, stepexec.time, jobflow.time = real
    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if FAIL == 0 else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
