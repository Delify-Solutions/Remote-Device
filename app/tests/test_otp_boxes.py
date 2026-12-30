#!/usr/bin/env python3
"""
Trang nhập mã «mỗi số một ô» (KONAMI, 6 ô): nhập LẠI mã sau khi mã trước sai (đơn thật 2026-12-30 — ô 1 còn số cũ, mã mới không vào ô nào mà khách bị báo «nhập sai»).

Trang giả VẼ ẢNH thật (khung ô, nét số, vạch con trỏ nhập, con trỏ chuột) nên otp_boxes / boxes_ink / boxes_red chạy thật; bộ đọc chữ giả hụt đúng ô đang có con
trỏ nhập, như đo trên ảnh thật. Chạy thẳng JobFlow._otp với web giả + đồng hồ giả (không Runner, không board).

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_otp_boxes.py
"""
from __future__ import annotations
import os, random, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path[:0] = [APP, HERE]
import cv2
import numpy as np
import jobflow
import stepexec
from test_late_reply import Clock

PASS = FAIL = 0
LOGIN_WAIT = 45
RULES = [{"when": "need_otp", "value": "Two-Step Verification"}, {"when": "otp_wrong", "value": "verification code is incorrect"},
         {"when": "login_success", "value": "Trang chu"}, {"when": "login_fail", "value": "Unable to log in"}]
STEPS = [{"type": "wait_text", "text": "Two-Step Verification", "timeout": 20}, {"type": "tap", "x": 366, "y": 690},
         {"type": "type", "text": "{{otp}}", "gap": 0.4}, {"type": "key", "name": "enter"}]


def ok(cond, name, ctx=None):
    global PASS, FAIL
    PASS, FAIL = PASS + bool(cond), FAIL + (not cond)
    print("  ✅ " + name if cond else "  ❌ %s → %s" % (name, ctx))


class Page:
    """iPhone giả đang ở trang nhập mã. Tuỳ chọn:
    nojump: sau khi báo sai, trang KHÔNG tự nhảy ô nữa · drop=p: mỗi phím (trừ Enter) rơi với xác suất p · dead: sau khi báo sai không phím nào vào ·
    keep_first: xoá lùi không xoá được ô đầu (chỉ chọn hết rồi xoá) · before: bấm vào ô có số thì con trỏ nhập đứng TRƯỚC số (xoá lùi không ăn) · stuck: ô đầu không
    cách nào xoá được · slow=giây trang trả lời · blind_caret: bộ đọc chữ hụt ô đang có con trỏ nhập · ocr=xác suất hụt từng ô · keep_error: lời báo sai còn tới khi có câu trả lời mới ·
    stall: sau khi báo sai, mỗi phím xoá lùi làm board im chừng ấy giây (phím vẫn chạy) · jp: trang không phải tiếng Anh (tiêu đề + lời báo sai đọc ra rác) · lost_enter: phím Enter thứ mấy bị rơi · tap: giây mỗi cú bấm · first_empty: bấm vào ô nào con trỏ cũng về ô TRỐNG đầu tiên · hide=(gõ tới số thứ mấy, giây): một hộp của iOS đè kín hàng ô · quiet={lần gõ số thứ mấy: giây im lặng}: phím vẫn chạy nhưng mất câu trả lời, board im chừng ấy giây."""

    def __init__(self, clock, right, seed=0, **opt):
        self.c, self.right, self.o, self.rnd = clock, right, dict({"slow": 3.0, "blind_caret": True, "keep_error": True}, **opt), random.Random(seed)
        self.box, self.at, self.front, self.open, self.scrolled = [""] * 6, None, False, False, False
        self.wrong = self.bubble = self.inside = False
        self.due = None
        self.sent, self.enters, self.log, self.typed, self.silent = [], 0, [], 0, 0.0
        self.pointer, self.moved = None, 0.0
        self.pics = {}

    # ---- trang ----
    def tick(self):
        if self.due and self.c.t >= self.due[0]:
            code, self.due = self.due[1], None
            self.inside, self.wrong = code == self.right, code != self.right

    def y(self): return 375 if self.scrolled else 691
    def centers(self): return [(367 + 120 * i, self.y()) for i in range(6)]

    def click(self):
        x, y = self.pointer or (0, 0)
        self.log.append("bấm")
        if self.inside:
            return
        if self.open and abs(x - 1256) < 60 and abs(y - 707) < 25:
            self.open, self.at = False, None
        elif self.open and y > 662:
            return                                       # thanh phụ bàn phím
        else:
            for i, (cx, cy) in enumerate(self.centers()):
                if abs(x - cx) <= 52 and abs(y - cy) <= 54:
                    if self.o.get("first_empty"):
                        i = next((j for j, d in enumerate(self.box) if not d), i)
                    self.at, self.front, self.open, self.scrolled = i, bool(self.o.get("before") and self.box[i]), True, True

    def hidden(self):
        n, sec = self.o.get("hide", (99, 0))
        if self.typed >= n and not hasattr(self, "until"):
            self.until = self.c.t + sec
        return getattr(self, "since", 0) <= self.c.t < getattr(self, "until", 0)

    def fell(self): return (self.o.get("dead") and self.wrong) or self.rnd.random() < self.o.get("drop", 0)

    def digit(self, ch):
        self.typed += 1
        if self.at is None or self.fell():
            return
        self.bubble = False
        if self.o.get("dead_late") and self.wrong and self.typed > 13:
            return
        if not self.o["keep_error"]:
            self.wrong = False
        if self.box[self.at]:
            if self.jump() and self.at < 5 and not self.front and not self.box[self.at + 1]:
                pass                                     # (ô đầy, con trỏ chưa nhảy: phím rơi)
            return
        self.box[self.at] = ch
        if self.jump():
            self.at = min(5, self.at + 1)

    def jump(self): return not (self.o.get("nojump") and self.wrong)

    def key(self, name):
        if name == "enter":
            self.enters += 1
            if self.enters == self.o.get("lost_enter"):
                return
            if self.o.get("vanish") and self.enters == 2:            # vanish=n: n giây sau khi gửi mã 2, một hộp đè kín hàng ô 30 giây
                self.until, self.since = self.c.t + self.o["vanish"] + 30, self.c.t + self.o["vanish"]
            if self.at is not None and all(self.box):
                self.sent.append("".join(self.box))
                self.due = (self.c.t + self.o["slow"], self.sent[-1])
            else:
                self.bubble = True
            return
        if self.at is None or self.fell():
            return
        if name == "tab":
            self.at = self.at + 1 if self.at < 5 else None
            self.front = False
        elif name == "back":
            i = self.at
            if self.box[i] and not (self.front or (i == 0 and (self.o.get("keep_first") or self.o.get("stuck")))):
                self.box[i] = ""
            elif i and (not self.box[i] or self.front):
                self.at, self.front = i - 1, bool(self.o.get("before"))
                if not self.front:
                    self.box[i - 1] = "" if i - 1 or not (self.o.get("keep_first") or self.o.get("stuck")) else self.box[0]
        elif name == "sel" and self.box[self.at]:
            self.sel = self.at

    # ---- board ----
    def send(self, cmd, wait=0.5):
        self.tick()
        self.c.t += 0.02
        if self.c.t < self.silent:                       # board im: không nhận thêm gì, không trả lời
            self.c.t += max(0.5, wait)
            return ""
        self.log.append(cmd)
        w, _, arg = cmd.partition(" ")
        if w == "status":
            return "OK ble=connected"
        if w == "home":
            self.pointer = None
        elif w == "click":
            self.click()
        elif w == "type" and not self.inside:
            for ch in arg:
                self.digit(ch)
            hush = self.o.get("quiet", {}).get(self.typed)
            if hush:
                self.silent = self.c.t + hush
                self.c.t += wait
                return ""
        elif cmd == "combo cmd a":
            self.pick = self.at if self.at is not None and not self.fell() else None
        elif w == "key" and not self.inside:
            if arg == "back" and getattr(self, "pick", None) is not None and self.box[self.pick]:
                if not self.fell() and not (self.o.get("stuck") and self.pick == 0):
                    self.box[self.pick], self.front = "", False
            else:
                self.key(arg)
        if cmd != "combo cmd a":
            self.pick = None
        if cmd == "key back" and self.wrong and self.o.get("stall"):
            self.silent = self.c.t + self.o["stall"]
            self.c.t += wait
            return ""
        return "OK " + (cmd if w == "key" else "type %d" % len(arg) if w == "type" else w)

    def wait_connected(self, t=15.0): return True

    # ---- mắt ----
    def lines(self):
        self.tick()
        L = lambda t, x, y: {"text": t, "x": x, "y": y, "w": 12 * len(t), "h": 34}
        if self.inside:
            return [L("Trang chu", 600, 300)]
        jp = self.o.get("jp")
        out = [L("Cancel", 86, 43), L("my.konami.net", 680, 44)] + ([] if self.scrolled else [L("2Fx E" if jp else "Two-Step Verification", 666, 378)])
        out += [L("X-lE#&nTL36MoE=-FJ LT<7L." if jp else "Please enter the 6-digit verification code contained in the email.", 666, self.y() - 158)]
        for i, (x, y) in enumerate(self.centers()):
            if self.box[i] and not self.hidden() and not (self.o["blind_caret"] and i == self.at) and self.rnd.random() >= self.o.get("ocr", 0):
                out.append(L(self.box[i], x, y))
        if self.scrolled:
            out += ([L("Kt#7L E+y" if jp else "Your verification code is incorrect.", 666, 463)] if self.wrong else []) + [L("Skip two-factor authentication on this device from next time on (valid for 180 days)", 706, 543)]
        return out + ([L("Fill out this field", 486, 260)] if self.bubble else []) + ([L("Done", 1256, 707)] if self.open else [])

    def screenshot(self):
        self.tick()
        self.c.t += 0.3
        k = (tuple(self.box), self.at, self.front, self.open, self.scrolled, self.wrong, self.bubble, self.inside, self.pointer, self.hidden())
        if k not in self.pics:
            img = np.full((750, 1334, 3), 255, np.uint8)
            if self.inside:
                img[:] = (90, 60, 30)
            else:
                img[:88] = 250
                for i, (x, y) in enumerate(self.centers()):
                    cv2.rectangle(img, (x - 51, y - 54), (x + 51, y + 54), (75, 65, 195) if self.wrong else (221, 221, 221), 2)
                    if self.box[i]:
                        cv2.putText(img, self.box[i], (x - 14, y + 17), cv2.FONT_HERSHEY_SIMPLEX, 1.6, (41, 37, 33), 4)
                    if i == self.at:
                        cx = x - 20 if self.front else x + 18 if self.box[i] else x
                        cv2.rectangle(img, (cx - 2, y - 30), (cx + 2, y + 30), (246, 130, 60), -1)
                if self.scrolled and self.wrong:
                    cv2.putText(img, "Your verification code is incorrect.", (420, 470), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (75, 65, 195), 2)
                if self.bubble:
                    cv2.rectangle(img, (356, 226), (616, 296), (245, 245, 245), -1)
                if self.hidden():
                    cv2.rectangle(img, (250, self.y() - 90), (1090, min(749, self.y() + 90)), (240, 240, 240), -1)
                if self.open:
                    img[662:] = 240
            if self.pointer:
                cv2.circle(img, self.pointer, 24, (170, 170, 170), -1)
                cv2.circle(img, self.pointer, 24, (75, 131, 70), 6)
            self.pics[k] = img
        return self.pics[k]


class Nav:
    def __init__(self, page):
        self.p = self.h = page
        self.e = types.SimpleNamespace(screenshot=page.screenshot, text_lines=lambda img=None: page.lines(), find_text=self.find,
                                       read_text=lambda img=None, **k: " ".join(x["text"] for x in page.lines()),
                                       changed_fraction=lambda a, b: 0.0 if a is b else float((a != b).mean()))

    def find(self, needle, img=None, **k):
        return next(((x["x"], x["y"]) for x in self.p.lines() if x["text"].lower() == needle.lower()), None)

    def tap_at(self, x, y, click=True, verify=None, **k):
        self.miss = None
        self.p.c.t += self.p.o.get("tap", 4.0)
        if verify is not None and not verify(self.p.screenshot()):
            self.miss = "màn hình đã đổi"
            return False
        self.p.pointer = (int(x), int(y))
        if click:
            self.p.send("click")
        return True

    def flick(self, way, at=None):
        if way == "down":
            self.p.scrolled = False
        return True


class Web:
    """Web nạp giả: khách đưa lần lượt `codes`; `asks` = (lý do, lời nhắn) của từng lần xin mã."""
    def __init__(self, codes): self.codes, self.asks = list(codes), []
    def otp_request(self, jid, reason, message=None, attempt=None, run=None):
        self.asks.append((reason, message))
        return {"otp": {"max": len(self.codes), "digits": 6}}
    def otp_read(self, jid, wait=20, run=None): return {"state": "ready", "otp": self.codes[len(self.asks) - 1]}


def play(codes, right, seed=0, login_wait=LOGIN_WAIT, hook=None, **opt):
    c = Clock()
    stepexec.time = jobflow.time = c
    page, web, says = Page(c, right, seed, **opt), Web(codes), []
    f = jobflow.JobFlow(Nav(page), web, {"id": "T-1"}, {"rules": RULES, "otp": {"enabled": True, "digits": 6}}, {"otp": STEPS}, {"login_wait": login_wait},
                        log=lambda t, kind="": says.append(t))
    f._otp_struct = f._foreign = bool(opt.get("jp"))
    f._upload = lambda *a, **k: True
    f._finalize = lambda msg, *a, **k: types.SimpleNamespace(result="failed", message=msg, fault=bool(k.get("fault")))
    f._pause = lambda *a, **k: None
    f._otp_renew = lambda v, why, un=0: (None, types.SimpleNamespace(result="relogin", message="đăng nhập lại: " + why))      # (trang không còn ô mã: đường sẵn có, ngoài bài thử này)
    if hook:
        hook(f, page)
    out = f._otp({})
    return types.SimpleNamespace(out=out, page=page, web=web, says=says, t=c.t - 1000, fault=getattr(out, "fault", None), ctx=(
        getattr(out, "message", "vào game"), page.sent, page.enters, web.asks, round(c.t - 1000), says[-6:]))


def once(sent):
    """Các mã KONAMI nhận, bỏ lần gửi lại liền sau của CHÍNH mã đó (Enter lại một lần — chỉ khi lời báo cũ còn y nguyên)."""
    return [x for i, x in enumerate(sent) if not i or x != sent[i - 1]]


def blamed(r):
    """Số lần khách bị báo «mã trước SAI» (lý do «wrong» không kèm lời giải thích)."""
    return sum(1 for why, note in r.web.asks if why == "wrong" and not note)


OLD, NEW, BAD = "777777", "314159", "205846"


def pixel_tests():
    print("== 1. Đếm nét số trong ô: vạch con trỏ nhập, viền đỏ, con trỏ chuột không phải số ==")
    c = Clock()
    p = Page(c, NEW)
    bad = []
    for scrolled in (False, True):
        for wrong in (False, True):
            for at in (None, 0, 3):
                for d in " 0123456789":
                    p.box, p.at, p.scrolled, p.wrong = [d.strip(), "", d.strip(), d.strip(), "", ""], at, scrolled, wrong
                    img = p.screenshot()
                    row = jobflow.otp_boxes(img)
                    if len(row) != 6 or jobflow.boxes_ink(img, row) != [bool(x) for x in p.box] or jobflow.boxes_covered(img, row):
                        bad.append((scrolled, wrong, at, d))
    ok(not bad, "mọi chữ số 0–9 / ô trống, có vạch con trỏ hay không, viền xám hay đỏ → đúng từng ô", bad[:4])
    p.box, p.at, p.scrolled = ["7", "", "", "", "", ""], 0, True
    row = jobflow.otp_boxes(p.screenshot())
    p.pointer = p.centers()[0]
    ok(jobflow.boxes_covered(p.screenshot(), row), "con trỏ chuột đang che ô → biết là bị che (không kết luận ô trống)")


def scenario_tests():
    print("== 2. Mã 1 sai → mã 2 ==")
    kinds = {"trang bình thường": {}, "không tự nhảy ô sau khi báo sai": {"nojump": True}, "xoá lùi không xoá ô đầu": {"keep_first": True},
             "con trỏ đứng trước số": {"before": True}, "xoá lùi không xoá ô đầu + không nhảy ô": {"keep_first": True, "nojump": True},
             "con trỏ đứng trước số + không nhảy ô + hụt chữ": {"before": True, "nojump": True, "ocr": 0.3}, "rơi 20% phím": {"drop": 0.2},
             "trả lời chậm 9 giây": {"slow": 9.0}, "chậm 9 giây + xoá lùi không xoá ô đầu": {"slow": 9.0, "keep_first": True},
             "lời báo sai tự mất khi gõ": {"keep_error": False}, "bấm ô nào con trỏ cũng về ô trống đầu tiên": {"first_empty": True},
             "về ô trống đầu tiên + không nhảy ô + rơi phím": {"first_empty": True, "nojump": True, "drop": 0.1}}
    for name, opt in kinds.items():
        r = play([OLD, NEW], NEW, **opt)
        ok(r.out is None and r.page.sent == [OLD, NEW] and blamed(r) == 1 and len(r.web.asks) == 2 and not r.page.bubble,
           "[%s] mã 2 đúng → vào được; KONAMI nhận đúng hai mã khách đưa" % name, r.ctx)
        r = play([OLD, BAD, NEW], NEW, **opt)
        ok(r.out is None and once(r.page.sent) == [OLD, BAD, NEW] and len(r.page.sent) <= 4 and blamed(r) == 2 and len(r.web.asks) == 3,
           "[%s] mã 2 sai THẬT → báo đúng một lần sai cho nó, mã 3 vào được" % name, r.ctx)
    for name, opt in (("không phím nào vào", {"dead": True}), ("ô đầu không xoá được", {"stuck": True})):
        r = play([OLD, NEW, NEW], NEW, **opt)
        ok(r.fault is True and r.page.sent == [OLD] and r.page.enters == 1 and blamed(r) == 1 and len(r.web.asks) == 2 and not r.page.bubble,
           "[%s] mã 2 không gửi được → không Enter, không báo khách nhập sai, không xin thêm mã: lỗi máy" % name, r.ctx)
    r = play([OLD, NEW, NEW], NEW, hide=(12, 1e6))
    ok(r.fault is True and r.page.enters == 1 and blamed(r) == 1 and len(r.web.asks) == 2, "gõ mã 2 xong hàng ô bị che mãi → không Enter mù, không báo khách nhập sai: lỗi máy", r.ctx)
    r = play([OLD, NEW], NEW, hide=(12, 15.0))
    ok(r.out is None and r.page.sent == [OLD, NEW] and blamed(r) == 1, "hàng ô bị che 15 giây rồi hiện lại → nhập lại chính mã đó, vào được", r.ctx)
    r = play([OLD, NEW, NEW], NEW, dead=True)
    ok("CHƯA được gửi" in r.out.message and "không phải do khách" in r.out.message or "vẫn còn số" in r.out.message, "…lời báo nói đúng", r.ctx)


def wait_tests():
    print("== 2b. Lời / viền đỏ CŨ còn nguyên: hàng ô bị che, Enter rơi, hạn chung ==")
    for sec in (14.0, 18.0):
        r = play([OLD, NEW], NEW, jp=True, hide=(12, sec))
        ok(r.out is None and r.page.sent == [OLD, NEW] and blamed(r) == 1, "[không phải tiếng Anh] hàng ô bị che %g giây sau khi gõ mã 2 → viền đỏ của mã 1 không thành «mã 2 sai»" % sec, r.ctx)
    for name, opt in (("tiếng Anh", {}), ("không phải tiếng Anh", {"jp": True})):
        r = play([OLD, NEW], NEW, lost_enter=2, **opt)
        ok(r.out is None and r.page.sent == [OLD, NEW] and r.page.enters == 3 and blamed(r) == 1, "[%s] Enter của mã 2 rơi → Enter lại một lần → vào được, khách không bị báo sai" % name, r.ctx)
        r = play([OLD, BAD, NEW], NEW, **opt)
        t2 = r.t - play([OLD, NEW], NEW, **opt).t
        ok(r.out is None and r.page.sent == [OLD, BAD, BAD, NEW] and blamed(r) == 2 and t2 < 45 + 40, "[%s] mã 2 sai thật → Enter lại đúng một lần, báo sai đúng một lần, hạn chờ không dài thêm" % name, (t2, r.ctx))
        for slow in (6.0, 11.0, 20.0):                   # (đo trên trang thật: 6, 8, 11 giây)
            r = play([OLD, NEW], NEW, slow=slow, **opt)
            ok(r.out is None and r.page.sent == [OLD, NEW], "[%s] trả lời chậm %g giây → không Enter lại (mã đúng không gửi hai lần)" % (name, slow), r.ctx)

        def clears(f, page):                             # lời / viền đỏ biến mất NGAY SAU lần nhìn ô của _otp_resend, trước phím Enter
            real = f._box_look

            def look(read=True):
                got = real(read)
                if page.enters == 2:
                    page.wrong = False
                return got
            f._box_look = look
        r = play([OLD, NEW], NEW, slow=32.0, hook=clears, **opt)
        ok(r.out is None and r.page.sent == [OLD, NEW], "[%s] lời báo cũ vừa mất ngay trước khi Enter lại → xét trên ảnh MỚI, không Enter" % name, r.ctx)
        # trang đổi sang thứ khác trong lúc chờ (không còn chắc đủ ô) → không Enter lại
        r = play([OLD, BAD, NEW], NEW, vanish=3, **opt)
        ok(r.page.enters <= 3 and r.page.sent[:2] == [OLD, BAD] and r.page.sent.count(BAD) == 1, "[%s] trang đã đổi khi chờ → không Enter lại" % name, r.ctx)
    r = play([OLD, NEW], NEW, nojump=True, tap=12.0)
    ok(r.out is None and r.page.sent == [OLD, NEW], "mỗi cú bấm 12 giây, trang không tự nhảy ô → vẫn kịp trong hạn chung", r.ctx)
    slow = play([OLD, NEW, NEW], NEW, nojump=True, tap=60.0)
    ok(slow.fault is True and slow.page.enters == 1 and blamed(slow) == 1 and len(slow.web.asks) == 2 and "hết 240 giây" in slow.out.message and slow.t < 240 + 60 + 80,
       "con trỏ quá chậm → hết hạn chung thì dừng là lỗi máy, không Enter, không báo khách nhập sai", slow.ctx)
    stall = play([OLD, NEW, NEW], NEW, stall=15.0)
    ok(stall.fault is True and stall.page.enters == 1 and blamed(stall) == 1 and len(stall.web.asks) == 2 and stall.t < 240 + 80 and "hết 240 giây" in " | ".join(stall.says),
       "board đứng 15 giây ở TỪNG phím xoá → dừng đúng hạn chung, lỗi máy, không báo khách nhập sai", stall.ctx)
    dead = play([OLD, NEW, NEW], NEW, dead_late=True, nojump=True, tap=20.0)
    ok(dead.fault is True and blamed(dead) == 1 and dead.t < 240 + 60 + 80, "phím không vào ô nào nữa → mọi lượt cộng lại vẫn trong hạn chung", dead.ctx)


def quiet_tests():
    print("== 3. Board im lặng giữa lúc gõ từng số: không gõ mù, nhìn ô rồi điền tiếp ==")
    for hush in (3.0, 12.0, 20.0):
        for nth in (2, 6):
            r = play([NEW], NEW, quiet={nth: hush})
            ok(r.out is None and r.page.sent == [NEW] and len(r.web.asks) == 1, "im %g giây ở số thứ %d → chờ, điền đủ, gửi đúng mã" % (hush, nth), r.ctx)
    r = play([NEW, NEW], NEW, quiet={3: 1e6})
    ok(r.fault is True and r.page.enters == 0 and len(r.web.asks) == 1, "board chết hẳn → lỗi máy, không Enter, không xin mã khác", r.ctx)
    r = play([NEW], NEW, quiet={3: 5.0})
    said = " | ".join(r.says)
    ok("3/6 ô" in said and "điền thêm 3 số" in said and "board im lặng 1 lần" in said and NEW not in said, "nhật ký ghi số ô có số, số lần điền thêm, board im lặng — không ghi mã", r.says)


def fuzz_tests(rounds=240):
    print("== 4. Nhồi ngẫu nhiên %d vòng: mã gửi đi luôn đúng bằng mã khách đưa ==" % rounds)
    bad, inside, faults = [], 0, 0
    for s in range(rounds):
        rnd = random.Random(s)
        code = lambda: "".join(rnd.choice("0123456789") for _ in range(6))
        codes = [code() for _ in range(3)]
        opt = {"nojump": rnd.random() < 0.4, "drop": rnd.choice((0, 0, 0.1, 0.25, 0.45)), "keep_first": rnd.random() < 0.3, "before": rnd.random() < 0.3, "stuck": rnd.random() < 0.05, "first_empty": rnd.random() < 0.2,
               "dead": rnd.random() < 0.05, "slow": rnd.choice((2.0, 5.0, 11.0)), "ocr": rnd.choice((0, 0.15, 0.6, 1.0)), "blind_caret": rnd.random() < 0.7, "keep_error": rnd.random() < 0.8, "hide": (rnd.randint(4, 14), rnd.choice((4, 15, 60))) if rnd.random() < 0.15 else (99, 0),
               "jp": rnd.random() < 0.2, "lost_enter": rnd.choice((0, 0, 0, 2)), "quiet": {rnd.randint(1, 14): rnd.choice((2.0, 8.0, 18.0))} if rnd.random() < 0.3 else {}}
        r = play(codes, rnd.choice(codes), seed=s, **opt)
        asked = codes[:len(r.web.asks)]
        wrong = sum(x != r.page.right for x in once(r.page.sent))
        inside += r.out is None
        faults += bool(r.fault)
        if [x for x in r.page.sent if x not in asked] or len(set(r.page.sent)) != len(once(r.page.sent)) or max(map(r.page.sent.count, r.page.sent or [""])) > 2 or r.page.bubble or blamed(r) > wrong or (r.out is None) != r.page.inside:
            bad.append((s, codes, opt, r.ctx))
    ok(not bad, "không mã lẫn / cụt nào, không mã nào gửi quá một lần Enter lại, không Enter khi thiếu ô, không báo oan khách", bad[:2])
    ok(inside > rounds * 0.6, "phần lớn vẫn vào được game (%d vào, %d lỗi máy)" % (inside, faults), (inside, faults))


def main():
    real = stepexec.time, jobflow.time
    try:
        for fn in (pixel_tests, scenario_tests, wait_tests, quiet_tests, fuzz_tests):
            try:
                fn()
            except AttributeError as e:                  # (chạy trên mã cũ chưa có boxes_ink)
                ok(False, fn.__name__, e)
    finally:
        stepexec.time, jobflow.time = real
    print("\n" + ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if FAIL == 0 else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
