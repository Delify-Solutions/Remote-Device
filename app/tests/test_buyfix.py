#!/usr/bin/env python3
"""
Game báo LỖI MUA dù Apple đã báo mua xong + so số coin trước / sau mỗi lần mua (jobflow._rc_*, _coin_*).
  PYTHONUTF8=1 .venv/Scripts/python.exe app/tests/test_buyfix.py

Máy GIẢ mô phỏng đủ đường tiền: danh sách coin → bảng App Store → mật khẩu → hộp Apple → hộp của game (thành công / «An Error Occurred») → Back → Shop → vào lại. Mọi cú bấm được
ghi theo CHỮ nằm dưới con trỏ («<màn>:<chữ>») nên bấm nhầm ô gói / «Purchase» / «Sign In» / «Details» là lộ ngay. Đồng hồ giả, không cổng COM, không mạng; chữ + ảnh đều tự dựng.
"""
from __future__ import annotations
import json, os, sys, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)

import cv2
import numpy as np

import jobflow, stepexec
from eyes import norm_text
from nav import VANISHED

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → %s" % (ctx,)))


class Clock:
    t = 0.0


stepexec.time = jobflow.time = types.SimpleNamespace(time=lambda: Clock.t, sleep=lambda s: setattr(Clock, "t", Clock.t + max(0.01, s)), strftime=time.strftime, monotonic=lambda: Clock.t)


def _sleep(sec, abort=None):
    if abort and abort():
        raise stepexec.Aborted()
    Clock.t += max(0.0, sec)


stepexec._sleep = _sleep

STEPS = json.load(open(os.path.join(APP, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
TAIL = STEPS["nav"][-4:]                                                                   # đoạn cuối THẬT của kịch bản mặc định
BUY = [{"type": "tap_text", "text": "{{package.ocr_text}}"}] + STEPS["purchase"][1:]        # (máy giả không có ô gói ghép giá)
RULES = [{"when": "purchase_success", "value": "Purchase Successful"}, {"when": "purchase_fail", "value": "Unable to Purchase"}]
P1 = {"code": "c1000", "name": "1,000 Coins", "ocr_text": "1,000", "price_text": "$9.99", "price": 999, "currency": "USD", "qty": 1}
P5 = {"code": "c5000", "name": "5,000 Coins", "ocr_text": "5,000", "price_text": "$49.99", "price": 4999, "currency": "USD", "qty": 1}
SHEETS = {"1,000": (1000, "$9.99", "1000Coins(Paid937+Free63)"), "5,000": (5000, "$49.99", "5000Coins(Paid4685+Free315)")}
fmt = "{:,}".format


class CoinGame:
    """iPhone giả. `plan`: mỗi lần mua một dict —
      err: game báo lỗi mua sau hộp Apple; credit: game cộng coin ở lần VÀO LẠI danh sách thứ mấy (None = không bao giờ); box: lúc cộng có hiện hộp «A → B» không; pair: số ghi trên hộp
      (mặc định đúng số thật); again: các lần vào lại mà hộp lỗi hiện lại; land: màn sau cú Back («menu» / «home»); after_ok: màn sau khi đóng hộp lỗi; surprise: {lần vào lại: màn lạ};
      stuck: cú OK không đóng hộp lỗi; back_dead: cú Back không ăn; ad: có hộp «Show Ad Rewards» lúc vào lại; no_apple: không có hộp của Apple; err_ok / err_lines: chữ nút / chữ hộp lỗi;
      err_looks: hộp lỗi tự đổi thành hộp thành công sau chừng này lần chụp; add: số coin thật sự được cộng."""

    def __init__(self, plan=(), coins=30, corner=None, arrow=None, zoom=None, portrait=False, look=1.0, cards=()):
        self.cards = list(cards)
        self.plan = [dict(p) for p in plan]
        self.coins, self.corner, self.arrow, self.zoom, self.portrait, self.look = coins, corner or (lambda n, g: fmt(n)), arrow or (lambda a, b: "%s>%s" % (fmt(a), fmt(b))), zoom, portrait, look
        self.state, self.taps, self.cmds, self.shots, self.n, self.entries, self.wait = "list", [], [], 0, -1, 0, 0
        self.pair, self.cart, self.seen, self.hook, self.err_at, self.err_shots, self.buying = None, None, [], None, None, 0, False
        self.pointer = self.miss = None
        self.reads, self.fresh, self.done, self.apple_shots = 0, 0, [], 0
        g = self

        class H:
            def send(_s, cmd, wait=0.5):
                g.cmds.append(cmd)
                if g.hook:
                    g.hook("send", cmd)
                if cmd == "click" and g.pointer:
                    g.click(*g.pointer)
                return "OK " + cmd.split()[0]

            def wait_connected(_s, timeout=15.0):
                return True

        class E:
            careful = True

            def screenshot(_s):
                Clock.t += g.look
                g.shots += 1
                if g.hook:
                    g.hook("shot", g.shots)
                g.tick()
                img = g.image()
                g.seen = g.seen[-40:] + [(img, g.lines())]
                return img

            def _at(_s, img):
                return g.lines() if img is None else next((ls for im, ls in g.seen if im is img), None)

            def _count(_s, img):
                """reads: mọi lần gọi đọc chữ; fresh: lần phải đọc THẬT — bộ đọc nhớ kết quả của ảnh vừa đọc (ocr.lines), chỉ ảnh / mảnh cắt chưa đọc mới tốn thời gian."""
                g.reads += 1
                if not any(im is img for im in g.done):
                    g.fresh += 1
                    g.done = g.done[-40:] + [img]

            def text_lines(_s, img=None):
                _s._count(img)
                ls = _s._at(img)
                if ls is None:                                     # mảnh cắt phóng to của dòng «A → B»
                    return [{"text": t, "x": 50, "y": 50, "w": 60, "h": 20} for t in (g.zoom or [])]
                return [{"text": t, "x": x, "y": y, "w": w, "h": h} for t, x, y, w, h in ls]

            def read_text(_s, img=None, **kw):
                _s._count(img)
                return " ".join(t for t, *_r in _s._at(img))

            def find_text(_s, needle, img=None, **kw):
                _s._count(img)
                n, ls = norm_text(needle), _s._at(img)
                hit = next((l for l in ls if norm_text(l[0]) == n), None) or next((l for l in ls if n in norm_text(l[0])), None)
                return hit and (hit[1], hit[2])
        self.h, self.e = H(), E()

    # ---- hình ----
    def spot(self, x, y):
        """Toạ độ màn ngang 1334×750 → màn dọc 750×1334 (chữ nhỏ theo bề ngang; đầu / chân trang bám mép như game thật)."""
        if not self.portrait:
            return x, y
        s = 750 / 1334.0
        return x * s, y * s if y < 100 else 1334 - (750 - y) * s if y > 650 else 667 + (y - 375) * s

    def image(self):
        H, W = (1334, 750) if self.portrait else (750, 1334)
        img = np.full((H, W, 3), 40, np.uint8)
        img[0, 0] = self.shots % 250
        if self.state in ("sheet", "weird"):
            img[:, W // 2:] = 235
        elif self.state in ("pw", "apple", "err", "won", "ad", "other"):
            img[int(.33 * H):int(.66 * H), int(.3 * W):int(.7 * W)] = 240
        return img

    def lines(self):
        s, p = self.state, self.plan[self.n] if 0 <= self.n < len(self.plan) else {}
        corner = self.corner(self.coins, self)
        page = ([(corner, 79 + 5.5 * len(corner), 30, 11 * len(corner), 30)] if corner else []) + [
            ("Terms of Use", 433, 28, 170, 30), ("1,000", 300, 400, 80, 36), ("$9.99", 300, 450, 90, 34), ("5,000", 900, 400, 80, 36), ("$49.99", 900, 450, 90, 34),
            ("Back", 123, 705, 60, 30), ("Details", 666, 704, 90, 30)] + self.cards
        apple = [("You're all set.", 667, 300, 200, 34), ("Your purchase was successful.", 667, 350, 380, 30), ("OK", 668, 455, 40, 34)]
        name = SHEETS.get(self.cart, (0, "$9.99", "1000Coins(Paid937+Free63)"))
        sheet = [("App Store", 734, 631, 48, 188), (name[2], 850, 406, 31, 293), ("eFootballTM", 882, 484, 33, 143), ("In-App Purchase", 917, 455, 34, 201), (name[1], 1016, 646, 39, 94),
                 ("One-time charge", 1053, 590, 31, 199), ("Purchase", 1263, 375, 38, 123)]
        out = {
            "list": page, "opening": page[:2],
            "sheet": page[:2] + sheet,
            "pw": page[:2] + [("Sign in with Apple ID", 667, 290, 330, 34), ("Enter the password for a@example.com", 667, 330, 520, 30), ("Password", 667, 380, 120, 30), ("Cancel", 580, 440, 100, 34),
                              ("Sign In", 760, 440, 100, 34)],
            "apple": page + apple,
            "err": page + (p.get("err_lines") or [
                ("An Error Occurred", 667, 259, 260, 40), ("An error occurred when purchasing eFootball™ Coins.", 667, 320, 640, 30), ("Check the status of your purchase by going to", 667, 350, 560, 30),
                ("[Shop] > [eFootball™ Coins] > [Details].", 667, 380, 500, 30)]) + [(p.get("err_ok", "OK"), 667, 476, 40, 30)],
            "won": page + [("Purchase Successful", 667, 259, 330, 40)] + ([(self.arrow(*self.pair), 665, 367, 150, 34)] if self.pair else []) + [("OK", 667, 476, 40, 30)],
            "ad": [("Show Ad Rewards?", 667, 300, 300, 34), ("Don't Show", 560, 455, 150, 34), ("Show", 780, 455, 80, 34)],
            "menu": [("Shop", 90, 30, 80, 34), ("You can purchase eFootball™ Coins here", 400, 420, 460, 30), ("Limited Draw", 900, 420, 160, 30), ("Back", 123, 705, 60, 30)],
            "home": [("Home", 200, 700, 70, 30), ("Shop", 1200, 300, 80, 34), ("Contract", 700, 300, 120, 34)],
            "nolog": [("Currently Not Logged In", 872, 238, 380, 34), ("Log in", 876, 630, 90, 34), ("Home", 200, 700, 70, 30), ("Shop", 1200, 300, 80, 34)],
            "other": page + [("Limited time offer", 667, 300, 300, 34), ("Cancel", 560, 455, 90, 34), ("OK", 780, 455, 50, 34)],
            "weird": page, "blank": [("Loading", 667, 375, 120, 30)],
        }[s]
        return [(t,) + self.spot(x, y) + ((w * 750 / 1334.0, h * 750 / 1334.0) if self.portrait else (w, h)) for t, x, y, w, h in out]

    # ---- hành vi ----
    def tick(self):
        if self.state == "opening":
            self.wait -= 1
            self.state = "opening" if self.wait > 0 else "sheet"
        if self.state == "apple" and self.plan[self.n].get("apple_looks"):          # hộp Apple tự nhường chỗ cho hộp lỗi của game sau chừng này lần chụp (không đợi cú OK)
            self.apple_shots += 1
            if self.apple_shots > self.plan[self.n]["apple_looks"]:
                self.err_at, self.cmds_at, self.state = len(self.taps), len(self.cmds), "err"
        if self.state == "err":
            self.err_shots += 1
            k = self.plan[self.n].get("err_looks")
            if k and self.err_shots > k:
                self.credit(True)

    def credit(self, box):
        p, pack = self.plan[self.n], SHEETS[self.cart][0]
        self.pair = p.get("pair", (self.coins, self.coins + pack))
        self.coins += p.get("add", pack)
        self.state = "won" if box else "list"

    def enter(self):
        p = self.plan[self.n]
        self.entries += 1
        self.state = "list"
        if self.entries == p.get("credit"):
            self.credit(p.get("box", True))
        elif self.entries in p.get("again", ()):
            self.state = "err"
        elif self.entries in p.get("surprise", {}):
            self.state = p["surprise"][self.entries]

    def click(self, x, y):
        s = self.state
        hit = next((t for t, lx, ly, w, h in reversed(self.lines()) if abs(x - lx) <= w / 2 + 6 and abs(y - ly) <= h / 2 + 6), "?")
        self.taps.append("%s:%s" % (s, hit))
        p = self.plan[self.n] if 0 <= self.n < len(self.plan) else {}
        if s == "list" and hit in SHEETS:
            self.cart, self.state, self.wait = hit, "opening", 2
        elif s == "sheet" and hit == "Purchase":
            self.state = "pw"
        elif s == "pw" and hit == "Sign In":
            self.n, self.entries, self.err_shots = self.n + 1, 0, 0
            p = self.plan[self.n] if self.n < len(self.plan) else {}
            if self.n >= len(self.plan):
                self.plan.append({})
            self.state = "apple"
            if p.get("gone"):                                      # hộp Apple mất trước khi tool kịp nhìn: thấy ngay hộp «Purchase Successful» của game
                self.credit(True)
            elif p.get("no_apple"):
                self.err_at, self.state = len(self.taps), "err"
        elif s == "apple" and hit == "OK":
            if p.get("err"):
                self.err_at = len(self.taps) if self.err_at is None else self.err_at
                self.cmds_at = len(self.cmds)
                self.state = "err"
            elif p.get("silent"):
                self.state = p["silent"]
            else:
                self.credit(True)
        elif s == "err" and hit in ("OK", "0K") and not p.get("stuck"):
            self.state = p.get("after_ok", "list")
        elif s == "won" and hit == "OK":
            self.state = "list"
        elif s == "list" and hit == "Back" and not p.get("back_dead"):
            self.state = p.get("land", "menu")
        elif s == "home" and hit == "Shop":
            self.state = "menu"
        elif s == "menu" and hit.startswith("You can purchase"):
            if p.get("ad"):
                self.state = "ad"
            else:
                self.enter()
        elif s == "ad" and hit == "Show":
            self.enter()

    def tap_at(self, x, y, click=True, verify=None, **kw):
        Clock.t += 3.0
        if self.hook:
            self.hook("move", (x, y))
        if verify is not None and not verify(self.e.screenshot()):
            self.miss = VANISHED
            return False
        self.pointer = (x, y)
        if click:
            self.h.send("click")
        return True


class Gw:
    def __init__(self):
        self.images, self.stages = [], []

    def progress(self, jid, stage, message=None, run=None):
        self.stages.append(stage)
        return {"ok": True}

    def upload_image(self, jid, seq, kind, data, **k):
        self.images.append((kind, data))
        return {"ok": True}


def run(nv, items=(P1,), nav=TAIL, abort=None, tweak=None, rules=RULES):
    """Chạy cả chặng MUA của đơn (đã đứng ở danh sách coin). Trả (kết quả, flow, web giả, nhật ký, sổ bằng chứng)."""
    Clock.t = 0.0
    gw, log, proofs = Gw(), [], []
    fl = jobflow.JobFlow(nv, gw, {"id": "J", "run": 1, "items": [dict(i) for i in items]}, {"rules": rules},
                         {"login": [], "otp": [], "nav": nav, "purchase": BUY, "after": STEPS["after"], "finish": []},
                         opts={"purchase_wait": 60, "clear_wait": 8}, log=lambda t, k="": log.append((k, t)), abort=abort, on_proof=proofs.append)
    fl.session, fl.reached_nav = "in", True
    fl._flow = lambda: fl._buy_stage({"apple.password": "pw-test"})
    if tweak:
        tweak(fl)
    out = fl.run()
    return out, fl, gw, log, proofs


CYCLE = ["list:Back", "menu:You can purchase eFootball™ Coins here"]
ALLOWED = {"err:OK", "err:0K", "list:Back", "home:Shop", "menu:You can purchase eFootball™ Coins here", "ad:Show", "won:OK"}


def safe(nv, cards=("1,000",)):
    """Không bao giờ mua lại: mỗi gói đúng MỘT cú ô gói / «Purchase» / «Sign In»; sau hộp lỗi (đơn một gói) chỉ có các cú bấm được phép, không gõ phím nào."""
    t = nv.taps
    once = t.count("sheet:Purchase") == t.count("pw:Sign In") == len(cards) and [x[5:] for x in t if x in ("list:1,000", "list:5,000")] == list(cards)
    rest = t[nv.err_at:] if nv.err_at is not None else []
    typed = [c for c in nv.cmds[getattr(nv, "cmds_at", len(nv.cmds)):] if c != "click" and not c.startswith("home")]
    return once and (len(cards) > 1 or (set(rest) <= ALLOWED and not typed))


def after_err(nv):
    return nv.taps[nv.err_at:] if nv.err_at is not None else []


def said(log, *parts):
    return any(all(p in t for p in parts) for _k, t in log)


REVIEW = "Apple ĐÃ báo mua thành công"
TODO = jobflow.JobFlow.RC_TODO


def review(out, fl, nv, *parts, cards=("1,000",)):
    m = out.message
    return (out.result == "review" and fl.risky is True and m.startswith(REVIEW) and TODO in m and all(p in m for p in parts) and len(m) <= 480 and safe(nv, cards))


def happy_tests():
    print("== Gỡ hộp lỗi mua: OK → Back → vào lại cửa hàng → game cộng coin → ĐÃ MUA ==")
    for name, plan, kw, want in (
            ("hộp A → B hiện ở vòng 1", dict(credit=1), {}, ["err:OK"] + CYCLE + ["won:OK"]),
            ("nút đọc ra «0K»", dict(credit=1, err_ok="0K"), {}, ["err:0K"] + CYCLE + ["won:OK"]),
            ("cộng coin ở vòng 3", dict(credit=3), {}, ["err:OK"] + CYCLE * 3 + ["won:OK"]),
            ("cộng coin ở vòng 5 (vòng cuối)", dict(credit=5), {}, ["err:OK"] + CYCLE * 5 + ["won:OK"]),
            ("đóng hộp lỗi thì về trang Shop", dict(credit=1, after_ok="menu"), {}, ["err:OK"] + CYCLE[1:] + ["won:OK"]),
            ("Back đưa về màn chính có «Shop»", dict(credit=1, land="home"), {}, ["err:OK", "list:Back", "home:Shop", CYCLE[1], "won:OK"]),
            ("có hộp «Show Ad Rewards?» lúc vào lại", dict(credit=1, ad=True), {}, ["err:OK"] + CYCLE + ["ad:Show", "won:OK"]),
            ("hộp lỗi hiện lại ở vòng 1 và 2, cộng ở vòng 3", dict(credit=3, again=(1, 2)), {}, (["err:OK"] + CYCLE) * 3 + ["won:OK"]),
            ("màn DỌC 750×1334", dict(credit=2), dict(portrait=True), ["err:OK"] + CYCLE * 2 + ["won:OK"]),
            ("màn DỌC, số cũ một chữ số", dict(credit=1), dict(portrait=True, coins=2), ["err:OK"] + CYCLE + ["won:OK"]),
            ("chỉ có số ở góc, không hộp (ii), vòng 1", dict(credit=1, box=False), {}, ["err:OK"] + CYCLE),
            ("chỉ có số ở góc, không hộp (ii), vòng 3", dict(credit=3, box=False), {}, ["err:OK"] + CYCLE * 3),
            ("hộp hiện mà mũi tên đọc không ra, số ở góc đúng (ii)", dict(credit=1), dict(arrow=lambda a, b: "3o1,o3o"), ["err:OK"] + CYCLE + ["won:OK"])):
        nv = CoinGame([dict(plan, err=True)], **kw)
        old = nv.coins
        out, fl, gw, log, proofs = run(nv)
        line = "«1,000 Coins»: coin trước %s → sau %s (+1.000, khớp gói)" % (fl._coin_fmt(old), fl._coin_fmt(old + 1000))
        ok(out.result == "done" and fl.bought == 1 and fl.risky is False and after_err(nv) == want and safe(nv) and out.message == "Nạp đủ 1 gói · " + line and said(log, line)
           and [k for k, _d in gw.images] == ["store", "bill"] and proofs[-1]["bought"] == 1, name, (out.result, out.message, nv.taps, [k for k, _d in gw.images], log[-6:]))
    nv = CoinGame([dict(err=True, credit=1)])
    out, fl, gw, log, proofs = run(nv)
    ok(said(log, "đã bấm OK của hộp lỗi mua") and said(log, "đã bấm Back (vòng 1/5)") and said(log, "đã bấm «You can purchase» (vòng 1/5)") and said(log, "Gỡ lỗi mua xong"),
       "nhật ký có từng bước gỡ", log)
    ok(proofs[0]["said"] == jobflow.APPLE_SAID and proofs[0]["bought"] == 0, "bằng chứng «Apple ĐÃ báo» nằm trong sổ từ trước khi gỡ", proofs)
    # chữ thành công hiện ra TRƯỚC khi chạm gì → như mọi lần mua thường
    # (tới lần nhìn thứ 6; từ lần thứ 7 tool đã bấm OK của hộp lỗi — bước «nếu thấy» thôi chờ ngay khi hộp lỗi hiện, xem unable_tests — thì coin về theo đường vào lại cửa hàng)
    for k in range(7, 12):
        nv = CoinGame([dict(err=True, err_looks=k, credit=1)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "done" and after_err(nv) == ["err:OK"] + CYCLE + ["won:OK"] and safe(nv), "hộp lỗi chưa đổi gì cho tới lần nhìn thứ %d → gỡ như thường, đã mua" % k, (out.message, nv.taps, log[-4:]))
    for k in range(1, 7):
        nv = CoinGame([dict(err=True, err_looks=k)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "done" and after_err(nv) == ["won:OK"] and safe(nv) and not said(log, "đã bấm"),
           "hộp lỗi tự đổi thành hộp thành công sau %d lần nhìn (kể cả lúc con trỏ đang tới nút) → đã mua, không bấm hộp lỗi" % k, (out.message, nv.taps, log[-4:]))
    # chỉ có số ở góc, không hộp nào để đóng: bước «Sau khi mua» (tìm chữ «OK») không được bấm nhầm ô gói có mẩu chữ đó
    nv = CoinGame([dict(err=True, credit=1, box=False)], cards=[("Booking Set", 1100, 400, 200, 36)])
    out, fl, gw, log, proofs = run(nv)
    ok(out.result == "done" and after_err(nv) == ["err:OK"] + CYCLE and safe(nv), "không có hộp nào để đóng → không tìm «OK» trên danh sách gói («Booking Set» không bị bấm)", (out.message, nv.taps))


def two_tests():
    print("== Đơn nhiều gói: gỡ xong gói này thì mua tiếp gói sau; hộp trễ của gói trước không tính cho gói sau ==")
    two = ("1,000", "5,000")
    for name, plan in (("gói 1 lỗi, hộp A → B", [dict(err=True, credit=1), {}]), ("gói 1 lỗi, chỉ số ở góc", [dict(err=True, credit=2, box=False), {}]),
                       ("gói 2 lỗi (đúng cảnh đơn thật)", [{}, dict(err=True, credit=2)]), ("cả hai gói lỗi", [dict(err=True, credit=1, box=False), dict(err=True, credit=3)])):
        nv = CoinGame(plan)
        out, fl, gw, log, proofs = run(nv, (P1, P5))
        ok(out.result == "done" and fl.bought == 2 and safe(nv, two) and "30 → sau 1.030 (+1.000, khớp gói)" in out.message and "1.030 → sau 6.030 (+5.000, khớp gói)" in out.message
           and nv.coins == 6030 and [k for k, _d in gw.images] == ["store", "bill"] * 2, name + " → đủ 2 gói, mỗi gói mua đúng một lần", (out.result, out.message, nv.taps))
    # hộp «30 → 1.030» hiện ở trang Shop / màn chính (không phải trên danh sách) → tính đã mua, đóng hộp, tự về danh sách rồi mua gói sau
    for frm, land, want in (("list", "menu", ["won:OK", CYCLE[1]]), ("list", "home", ["won:OK", "home:Shop", CYCLE[1]])):
        nv = CoinGame([dict(err=True, credit=None, land=land), {}])
        base = nv.click

        def away(x, y, nv=nv, base=base, land=land):
            s = nv.state
            base(x, y)
            if nv.n == 0 and s == "list" and nv.state == land:
                nv.credit(True)
                nv.away = land
            elif s == "won" and nv.state == "list" and getattr(nv, "away", None):
                nv.state, nv.away = nv.away, None
        nv.click = away
        out, fl, gw, log, proofs = run(nv, (P1, P5))
        ok(out.result == "done" and fl.bought == 2 and safe(nv, two) and after_err(nv)[:2 + len(want)] == ["err:OK", "list:Back"] + want, "hộp thành công hiện ở %s → về lại danh sách, mua tiếp gói sau" % (
            "trang Shop" if land == "menu" else "màn chính"), (out.result, out.message, nv.taps))
    # …mà không về được danh sách (văng tài khoản) → dừng ở 1/2 gói, không mua gói sau
    nv = CoinGame([dict(err=True, credit=1), {}])
    base = nv.click

    def lost(x, y, nv=nv, base=base):
        s = nv.state
        base(x, y)
        if s == "won":
            nv.state = "nolog"
    nv.click = lost
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "review" and fl.bought == 1 and fl.risky is False and "1/2 gói" in out.message and nv.taps[-1] == "won:OK", "gỡ xong gói 1 nhưng bị văng tài khoản → đối soát 1/2 gói, không chạm gì thêm",
       (out.result, out.message, nv.taps))
    # hộp TRỄ của gói 1 (30 → 1.030) hiện đúng lúc đọc kết quả gói 2 mà gói 2 chưa được cộng → không tính là gói 2
    nv = CoinGame([dict(err=True, credit=1, box=False), dict(pair=(30, 1030), add=0)])
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "review" and fl.bought == 1 and fl.risky is True and safe(nv, two) and REVIEW in out.message, "hộp trễ của gói trước trượt vào gói sau → ĐỐI SOÁT gói sau, không tính nhầm",
       (out.result, out.message, nv.taps))
    nv = CoinGame([dict(err=True, credit=1, box=False), {}], arrow=lambda a, b: "3o1")
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "done" and fl.bought == 2 and safe(nv, two), "…hộp của gói sau không đọc được A → B nhưng số ở góc đúng gói sau → tính", (out.message, nv.taps))
    # số lượng 2 của cùng một gói
    nv = CoinGame([dict(err=True, credit=1), {}])
    out, fl, gw, log, proofs = run(nv, (dict(P1, qty=2),))
    ok(out.result == "done" and fl.bought == 2 and safe(nv, ("1,000", "1,000")) and nv.coins == 2030, "một gói số lượng 2, lượt 1 lỗi → gỡ, mua lượt 2", (out.message, nv.taps))
    # số cũ của gói 2: góc không đọc được thì dùng số sau gói 1 (chỉ khi số đó khớp phép cộng của gói 1); góc đọc khác số đó → không biết chắc → không gỡ
    nv = CoinGame([{}, dict(err=True, credit=1)], corner=lambda n, g: fmt(n) if g.n < 0 or g.n == 1 and g.state != "opening" else None)
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "done" and fl.bought == 2 and safe(nv, two), "số cũ của gói 2 lấy từ hộp «30 → 1.030» của gói 1 → vẫn gỡ được", (out.message, nv.taps))
    nv = CoinGame([dict(pair=(30, 530), add=500), dict(err=True, credit=1)], corner=lambda n, g: fmt(n) if g.n < 0 or g.n == 1 else None)
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "review" and "err:OK" not in nv.taps and "chưa thấy cộng đủ: phải có 1.030" in out.message and safe(nv, two), "…số sau gói 1 bị lệch → không dùng làm số cũ, không gỡ gói 2",
       (out.message, nv.taps))
    nv = CoinGame([{}, dict(err=True, credit=1)], corner=lambda n, g: fmt(n) if g.n < 0 else fmt(n + 3))
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "review" and "err:OK" not in nv.taps and safe(nv, two), "…số ở góc khác số sau gói 1 → không gỡ gói 2", (out.message, nv.taps))
    # gói 1 mua xong, gói 2 lỗi không gỡ được → lời đối soát kèm coin gói 1, gói 2 không mua lại
    nv = CoinGame([{}, dict(err=True, credit=None)])
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(review(out, fl, nv, "coin vẫn chưa cộng", cards=two) and fl.bought == 1, "gói 2 lỗi, 5 vòng vẫn chưa cộng → đối soát, không mua lại", (out.result, out.message, len(out.message)))


class LateGame(CoinGame):
    """Gói đầu báo thành công mà coin CHƯA về (plan `add=0`); coin đó về ở lần VÀO LẠI thứ `at` của gói lỗi `on`; `box`: kèm hộp «A → B» của gói đầu."""

    def __init__(self, plan, late=1000, at=1, on=1, box=False, **kw):
        super().__init__(plan, **kw)
        self.late, self.at, self.on, self.box = late, at, on, box

    def enter(self):
        super().enter()
        if self.n == self.on and self.entries == self.at and self.late:
            if self.box:
                self.pair, self.state = (self.coins, self.coins + self.late), "won"
            self.coins, self.late = self.coins + self.late, 0


def late_tests():
    print("== Coin về TRỄ của gói trước không bao giờ được tính cho gói sau ==")
    err = dict(err=True, credit=None)
    broken = lambda a, b: "3o1,o3o"
    two = (dict(P1, qty=2),)
    for name, first, kw in (("A1: hộp gói 1 không đọc được A → B", dict(add=0), dict(arrow=broken)), ("A2: hộp gói 1 ghi 30 → 30", dict(add=0, pair=(30, 30)), {}),
                            ("A3: hộp gói 1 ghi 30 → 1.030 mà danh sách còn 30", dict(add=0), {}), ("A4: hộp gói 1 ghi 30 → 30, hộp 30 → 1.030 của nó hiện trễ", dict(add=0, pair=(30, 30)), dict(box=True))):
        nv = LateGame([first, err], **kw)
        out, fl, gw, log, proofs = run(nv, two)
        ok(review(out, fl, nv, "phải có 1.030, danh sách ghi 30", cards=("1,000",) * 2) and fl.bought == 1 and after_err(nv) == [] and "Nạp đủ" not in out.message, name + " + coin về trễ → ĐỐI SOÁT gói 2, nói rõ lý do",
           (out.result, out.message, nv.coins, nv.taps))
    # mọi cặp cỡ gói × mọi kiểu gói 1 «đã mua mà chưa thấy coin» × coin gói 1 về lúc nào × coin gói 2 về lúc nào: «đủ 2 gói» chỉ khi coin thật ĐÃ đủ cả hai
    wrong, done, n = [], 0, 0
    for a, b in ((P1, P1), (P1, P5), (P5, P1)):
        pa, pb = SHEETS[a["ocr_text"]][0], SHEETS[b["ocr_text"]][0]
        for first, kw in ((dict(add=0), {}), (dict(add=0), dict(arrow=broken)), (dict(add=0, pair=(30, 30)), {}), (dict(add=0), dict(corner=lambda n, g: None)), (dict(add=0, pair=(30, 30)), dict(corner=lambda n, g: None)),
                          (dict(add=0), dict(corner=lambda n, g: fmt(n) if g.n >= 0 else None, arrow=broken)), (dict(add=pb), {}), ({}, dict(arrow=broken))):
            for at, credit, box in ((1, None, False), (1, None, True), (1, 1, False), (2, 1, True), (2, None, True), (9, 1, True), (9, 2, False)):
                nv = LateGame([first, dict(err=True, credit=credit, box=box)], late=pa - first.get("add", pa), at=at, box=box, **kw)
                out, fl, gw, log, proofs = run(nv, (a, b))
                n += 1
                done += out.result == "done"
                if (out.result == "done" and nv.coins != 30 + pa + pb) or not safe(nv, (a["ocr_text"], b["ocr_text"])) or (out.result == "review" and fl.risky and not out.message.startswith(REVIEW)):
                    wrong.append((pa, pb, first, at, credit, box, nv.coins, out.message))
    ok(not wrong and done >= 8, "%d cảnh (cỡ gói × kiểu gói 1 × lúc coin về): «đủ 2 gói» (%d cảnh) chỉ khi coin thật đã đủ cả hai gói" % (n, done), wrong[:2])
    # coin gói 1 về ngay trước lúc mua gói 2: danh sách ghi đúng số cả đơn phải có → đã đối chiếu đủ → gói 2 vẫn gỡ được
    nv = CoinGame([dict(add=0, pair=(30, 30)), dict(err=True, credit=2)])
    base = nv.click

    def arrive(x, y):
        s = nv.state
        base(x, y)
        if s == "won" and nv.n == 0:
            nv.coins = 1030
    nv.click = arrive
    out, fl, gw, log, proofs = run(nv, two)
    ok(out.result == "done" and fl.bought == 2 and nv.coins == 2030 and safe(nv, ("1,000",) * 2), "coin gói 1 về kịp trước khi mua gói 2 → đã đủ → gói 2 vẫn được gỡ và tính", (out.message, nv.taps))
    # góc không đọc được trước gói 1, hộp hiện ra là hộp CŨ của một đơn trước (30 → 1.030) trong khi coin gói 1 chưa về: số trên hộp không được làm mốc
    nv = LateGame([dict(add=0, pair=(30, 1030)), err], coins=1030, corner=lambda n, g: fmt(n) if g.n >= 0 else None)
    out, fl, gw, log, proofs = run(nv, two)
    ok(review(out, fl, nv, "không đối chiếu được coin của gói mua trước", cards=("1,000",) * 2) and after_err(nv) == [], "không có số đọc ở góc trước gói 1 → không lấy số trên hộp làm mốc, gói 2 lỗi thì đối soát",
       (out.result, out.message, nv.coins))
    # ba gói: nợ của gói 1 không mất dấu qua gói 2 mua thường (coin gói 1 về lúc mua gói 2, nhìn như khớp gói 2) → gói 3 lỗi: đối soát; lời gói 2 không nói «khớp gói»
    nv = LateGame([dict(add=0, pair=(30, 30)), {}, err], on=2)
    out, fl, gw, log, proofs = run(nv, (dict(P1, qty=3),))
    ok(review(out, fl, nv, "phải có 2.030, danh sách ghi 1.030", cards=("1,000",) * 3) and fl.bought == 2 and after_err(nv) == [], "ba gói: gói 1 còn nợ, gói 2 mua thường, gói 3 lỗi → đối soát gói 3",
       (out.result, out.message, nv.taps))
    # ba gói, coin gói 1 về nốt SAU khi gói 2 đã đọc số: danh sách trước gói 3 ghi đúng số cả đơn phải có → hết nợ, gói 3 gỡ được; coin gói 3 không về thì đối soát
    for credit, coins, want in ((2, 3030, "done"), (None, 2030, "review")):
        nv = CoinGame([dict(add=0, pair=(30, 30)), {}, dict(err=True, credit=credit)])
        base = nv.click

        def arrive2(x, y, nv=nv, base=base):
            s = nv.state
            base(x, y)
            if s == "won" and nv.n == 1:
                nv.coins += 1000
        nv.click = arrive2
        out, fl, gw, log, proofs = run(nv, (dict(P1, qty=3),))
        ok(out.result == want and nv.coins == coins and safe(nv, ("1,000",) * 3) and len(after_err(nv)) > 1 and "chưa thấy cộng đủ" not in out.message and (want == "review" or "lượt 3/3: coin trước 2.030 → sau 3.030 (+1.000, khớp gói)" in out.message),
           "ba gói, coin gói 1 về nốt trước gói 3 → %s" % ("gỡ được, đủ 3 gói" if want == "done" else "vào lại cửa hàng, coin gói 3 không về → đối soát"), (out.result, out.message, nv.coins, nv.taps))
    # lời kết quả không tự mâu thuẫn (hai gói mua thường)
    nv = CoinGame([dict(add=0, pair=(30, 30)), {}])
    out, fl, gw, log, proofs = run(nv, two)
    ok(out.result == "done" and out.message.count("CẢNH BÁO") == 2 and "(+1.000, nhưng cả đơn phải có 2.030)" in out.message and "khớp gói" not in out.message, "hai gói thường, thiếu coin gói 1 → vẫn «đã mua», lời gói 2 nói cả đơn còn lệch",
       out.message)
    nv = CoinGame([dict(add=0, pair=(30, 30)), dict(add=2000, pair=(30, 2030))])
    out, fl, gw, log, proofs = run(nv, two)
    ok(out.result == "done" and "(+2.000, đủ cả đơn, gồm coin về trễ của gói trước)" in out.message and out.message.count("CẢNH BÁO") == 1, "hai gói thường, coin gói 1 về cùng gói 2 → lời gói 2 nói đã đủ cả đơn", out.message)
    # số đọc MỘT lần sau gói 1 không khớp phép cộng → không được đem làm «coin trước» của gói 2 khi góc không đọc được
    nv = CoinGame([dict(add=500, pair=(30, 530)), {}], corner=lambda n, g: fmt(n) if g.n < 0 or g.state == "won" else None, arrow=lambda a, b: "3o1,o3o")
    out, fl, gw, log, proofs = run(nv, two)
    ok(out.result == "done" and "lượt 2/2" not in out.message and "lượt 1/2: coin trước 30 → sau 530" in out.message and said(log, "lượt 2/2: không đọc được số trước"), "số sau gói 1 bị lệch → không dùng làm số trước của gói 2",
       (out.message, log[-5:]))
    # gói trước còn nợ, gói sau báo lỗi rồi chữ thành công TỰ hiện: có thể là hộp trễ của gói trước → đối soát, không bấm gì
    # (hộp lỗi chỉ được thấy MỘT lần lúc bước «nếu thấy» đang chờ — 2, 3 lần chụp — cũng tính là game đã báo lỗi)
    for k in (2, 3, 4, 8, 20):
        nv = CoinGame([dict(add=0, pair=(30, 30)), dict(err=True, err_looks=k, pair=(30, 1030))])
        out, fl, gw, log, proofs = run(nv, two)
        ok(out.result == "review" and fl.risky and fl.bought == 1 and out.message.startswith(REVIEW) and (k >= 4 or "LỆCH gói 1.000" in out.message) and safe(nv, ("1,000",) * 2) and after_err(nv) == [],
           "gói trước còn nợ + hộp lỗi rồi sau %d lần chụp hộp thành công tự hiện → đối soát" % k, (out.result, out.message, nv.taps))
        if k >= 4:
            ok(review(out, fl, nv, "phải có 1.030", "không khớp chắc", cards=("1,000",) * 2), "…lời nói rõ gói trước còn thiếu coin (%d lần chụp)" % k, out.message)
    # số cũ đọc hỏng chữ số đầu («|530» của 1.530) mà coin CHƯA cộng: không được ra «khớp gói»
    for bad in ("|530", "'530", "(530"):
        nv = CoinGame([err], coins=1530, corner=lambda n, g, bad=bad: bad if g.n < 0 else fmt(n))
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "review" and after_err(nv) == [] and nv.coins == 1530, "số cũ đọc thành «%s», coin chưa cộng → đối soát" % bad, (out.result, out.message))


def drop_tests():
    print("== Rớt cú bấm: màn vẫn y nguyên → bấm lại đúng nút đó (có giới hạn); màn khác đi → không bấm lại ==")
    menu = CYCLE[1]

    def dropping(plan, what, k, then=None, **kw):
        nv = CoinGame(plan, **kw)
        base, left = nv.click, [k]

        def click(x, y):
            hit = next((t for t, lx, ly, w, h in reversed(nv.lines()) if abs(x - lx) <= w / 2 + 6 and abs(y - ly) <= h / 2 + 6), "?")
            if nv.err_at is not None and left[0] and "%s:%s" % (nv.state, hit) == what:
                left[0] -= 1
                nv.taps.append(what)
                if then:
                    nv.state = then
                return
            base(x, y)
        nv.click = click
        return nv
    full = ["err:OK", "list:Back", "home:Shop", menu, "ad:Show"]
    for i, what in enumerate(full):
        for k in (1, 2):
            nv = dropping([dict(err=True, credit=1, land="home", ad=True)], what, k)
            out, fl, gw, log, proofs = run(nv)
            ok(out.result == "done" and after_err(nv) == full[:i] + [what] * k + full[i:] + ["won:OK"] and safe(nv) and said(log, "vẫn y nguyên → bấm lại"), "rớt %d cú «%s» → bấm lại, gỡ xong" % (k, what), (out.message, after_err(nv)))
        nv = dropping([dict(err=True, credit=1, land="home", ad=True)], what, 9)
        out, fl, gw, log, proofs = run(nv)
        ok(review(out, fl, nv) and after_err(nv) == full[:i] + [what] * 3 and Clock.t < 900, "«%s» rớt mãi → tối đa 3 cú rồi đối soát" % what, (out.message, after_err(nv), Clock.t))
    for to in ("nolog", "sheet", "pw", "apple", "other", "blank"):
        nv = dropping([dict(err=True, credit=1)], "list:Back", 1, then=to)
        out, fl, gw, log, proofs = run(nv)
        ok(review(out, fl, nv) and after_err(nv) == ["err:OK", "list:Back"], "bấm Back mà ra màn «%s» → không bấm lại" % to, (out.message, after_err(nv)))
    # nút vẫn đó mà ĐỔI CHỖ sau cú bấm → không phải «y nguyên» → không bấm lại
    nv = dropping([dict(err=True, credit=1)], menu, 1)
    base = nv.lines
    nv.lines = lambda: [(t, x + 60 if nv.state == "menu" and t == menu[5:] and nv.taps[-1] == menu else x, y, w, h) for t, x, y, w, h in base()]
    out, fl, gw, log, proofs = run(nv)
    ok(review(out, fl, nv) and after_err(nv).count(menu) == 1, "nút đổi chỗ sau cú bấm → không bấm lại", (out.message, after_err(nv)))


def next_tests():
    print("== Gói sau một gói tính nhờ số ở góc: hộp của gói sau hiện chậm vẫn tính; chỉ mua khi đã thấy lại danh sách ==")
    two = ("1,000", "5,000")
    for k in (1, 2, 4, 6):
        nv = CoinGame([dict(err=True, credit=1, box=False), {}])
        base, seen = nv.lines, []

        def slow(nv=nv, base=base, seen=seen, k=k):
            ls = base()
            if nv.state == "won" and nv.n == 1:
                if nv.shots not in seen:
                    seen.append(nv.shots)
                if len(seen) <= k:
                    return [l for l in ls if ">" not in l[0] and l[0] != fmt(nv.coins)]
            return ls
        nv.lines = slow
        out, fl, gw, log, proofs = run(nv, (P1, P5))
        ok(out.result == "done" and fl.bought == 2 and safe(nv, two) and "1.030 → sau 6.030 (+5.000, khớp gói)" in out.message, "dòng số của gói 2 hiện chậm %d lần nhìn → vẫn «đã mua»" % k, (out.result, out.message))
    nv = CoinGame([dict(err=True, credit=1, box=False), {}], corner=lambda n, g: fmt(n) if g.n < 1 or g.state != "won" else None, arrow=lambda a, b: "3o1" if b > 2000 else "%s>%s" % (fmt(a), fmt(b)))
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "review" and REVIEW in out.message and safe(nv, two) and nv.taps[-1] == "apple:OK" and Clock.t < 400, "số của gói 2 không bao giờ đọc được → hết hạn ngắn thì đối soát, không bấm gì", (out.result, out.message, nv.taps, Clock.t))
    # màn đổi sau khi gói 1 được tính nhờ số ở góc
    for to in ("other", "err", "nolog", "blank", "menu", "home"):
        nv = CoinGame([dict(err=True, credit=1, box=False), {}])
        tick = nv.tick

        def flip(nv=nv, tick=tick, to=to, st={}):
            tick()
            if nv.n == 0 and nv.coins == 1030 and nv.state == "list" and id(nv) not in st and "bill" in [k for k in nv.kinds]:
                st[id(nv)], nv.state, nv.mark = 1, to, len(nv.taps)
        nv.tick, nv.kinds = flip, []

        def spy(fl, nv=nv):
            up = fl._upload
            fl._upload = lambda kind, *a, **k: (nv.kinds.append(kind), up(kind, *a, **k))[1]
        out, fl, gw, log, proofs = run(nv, (P1, P5), tweak=spy)
        rest = nv.taps[nv.mark:]
        if to in ("menu", "home"):
            good = out.result == "done" and fl.bought == 2 and rest[:2 if to == "home" else 1] == (["home:Shop"] if to == "home" else []) + CYCLE[1:]
        else:
            good = out.result == "review" and fl.bought == 1 and not fl.risky and rest == [] and "1/2 gói" in out.message and "danh sách gói" in out.message
        ok(good and nv.taps.count("sheet:Purchase") == fl.bought, "gói 1 tính nhờ số ở góc rồi màn đổi sang «%s» → %s" % (to, "về danh sách, mua tiếp" if to in ("menu", "home") else "dừng ở 1/2 gói, không chạm gì"),
           (out.result, out.message, rest))


def words_tests():
    print("== Lời gửi web nói rõ gói + lượt; ảnh lỗi của gói sau không dính số coin của gói trước ==")
    twice = (dict(P1, qty=2),)
    first = "«1,000 Coins» lượt 1/2: coin trước 30 → sau 1.030 (+1.000, khớp gói)"
    for name, p, still in (("game im lặng", dict(silent="blank"), "thấy"), ("bị văng tài khoản", dict(silent="nolog"), "thấy"), ("kịch bản không cho gỡ", dict(err=True, credit=None), "thấy"),
                           ("game báo thành công, không có hộp Apple", dict(no_apple=True, err_looks=3, pair=(5, 1005)), "đối chiếu được")):
        nv = CoinGame([{}, p])
        out, fl, gw, log, proofs = run(nv, twice, nav=TAIL[:1] if p.get("err") else TAIL)
        ok(out.result == "review" and fl.risky and "«1,000 Coins» lượt 2/2: CHƯA %s coin của lượt này" % still in out.message and first in out.message and out.message.index("CHƯA " + still) < out.message.index(first)
           and out.message.startswith(jobflow.GAME_SAID if p.get("no_apple") else REVIEW) and out.message.count("khớp gói") == 1 and len(out.message) <= 480,
           "lượt 2 không rõ (%s) → nói thẳng lượt 2 chưa %s coin, «khớp gói» ghi là của lượt 1" % (name, still), (out.result, out.message))
    # đã vào lại cửa hàng: lời đối soát tự ghi số ở góc bây giờ + lượt nào
    nv = CoinGame([{}, dict(err=True, credit=None)])
    out, fl, gw, log, proofs = run(nv, twice)
    ok(review(out, fl, nv, "Coin trước 1.030, gói 1.000, số ở góc giờ 1.030", "Gói «1,000 Coins» lượt 2/2", cards=("1,000",) * 2) and "CHƯA thấy" not in out.message, "lượt 2 gỡ không được → ghi số coin bây giờ + đúng lượt", out.message)
    # đứt ngay lúc chờ kết quả lượt 2
    nv = CoinGame([{}, dict(silent="blank")])
    out, fl, gw, log, proofs = run(nv, twice, abort=lambda: nv.n == 1 and nv.state == "blank")
    ok(out.result == "review" and out.message.startswith(REVIEW) and "lượt 2/2: CHƯA thấy coin" in out.message and first in out.message, "bấm Dừng lúc chờ kết quả lượt 2 → vẫn nói rõ lượt", (out.result, out.message))
    # tên dài + ba lượt: câu mở đầu và câu «chưa thấy» luôn còn, tổng ≤ 480
    nv = CoinGame([{}, {}, dict(silent="blank")])
    out, fl, gw, log, proofs = run(nv, (dict(P1, name="Gói một nghìn đồng xu eFootball khuyến mãi rất dài " * 3, qty=3),))
    ok(out.result == "review" and out.message.startswith(REVIEW) and "… lượt 3/3" not in out.message and "…» lượt 3/3: CHƯA thấy coin của lượt này" in out.message and len(out.message) <= 480, "tên gói dài, ba lượt → vẫn đủ câu cần, ≤ 480 ký tự",
       (len(out.message), out.message))
    fl._coin_lines, fl._buy_turn, fl.risky = (), "«%s» lượt 10/10" % ("x" * 28), True
    msg = fl._coin_tail(REVIEW + "y" * 600)
    ok(len(msg) == 480 and msg.startswith(REVIEW) and msg.endswith("lượt 10/10: CHƯA thấy coin của lượt này"), "câu gốc quá dài → cắt đuôi câu gốc, giữ câu của lượt", msg)
    # lượt 1 xong, lượt 2 hỏng TRƯỚC mốc tiền: không nói gì về coin của lượt 2 (chưa mua)
    nv = CoinGame([])
    out, fl, gw, log, proofs = run(nv, (P1, dict(P5, ocr_text="9,999", name="Gói lạ")))
    ok(out.result == "review" and not fl.risky and "1/2 gói" in out.message and "CHƯA" not in out.message and "«1,000 Coins»: coin trước 30 → sau 1.030" in out.message, "gói 2 hỏng trước mốc tiền → không có câu «chưa thấy coin»", (out.result, out.message))
    # ảnh lỗi: gói 1 gỡ xong, gói 2 dừng trước khi vào mua → ảnh nguyên màn, không dải số coin
    for name, plan, want in (("gói 1 phải gỡ lỗi", dict(err=True, credit=1), 750), ("gói 1 mua thường", {}, 750)):
        nv = CoinGame([plan])
        out, fl, gw, log, proofs = run(nv, (P1, dict(P5, limit_type="once")), tweak=lambda fl: setattr(fl, "_once_left", lambda *a, **k: (None, "máy không ở cửa hàng")))
        fl._upload("error")
        got = [cv2.imdecode(np.frombuffer(d, np.uint8), 1).shape[0] for k, d in gw.images if k == "error"]
        ok(out.result == "review" and fl.bought == 1 and got and set(got) == {want}, "%s, gói 2 dừng trước khi vào mua → ảnh lỗi không có dải «trước khi mua» của gói 1" % name, (out.result, out.message, got))
    nv = CoinGame([dict(err=True, credit=None)])
    out, fl, gw, log, proofs = run(nv)
    fl._upload("error")
    ok(cv2.imdecode(np.frombuffer(gw.images[-1][1], np.uint8), 1).shape[0] == 750 + 60 + 26, "(đối chứng) chính lần mua bị lỗi → ảnh lỗi vẫn có dải số coin trước khi mua")


def doubt_tests():
    print("== Không đủ bằng chứng → ĐỐI SOÁT, lời báo bắt đầu bằng «Apple ĐÃ báo…», không cú bấm nào vượt phạm vi ==")
    err = dict(err=True)
    for name, plan, kw, parts, n in (
            ("hết 5 vòng vẫn chưa cộng", dict(credit=None), {}, ("hết 5 vòng", "Coin trước 30, gói 1.000", "số ở góc giờ 30"), 1 + 2 * 5),
            ("cộng ở vòng 6 (quá số vòng)", dict(credit=6), {}, ("hết 5 vòng",), 1 + 2 * 5),
            ("bị văng ra «Currently Not Logged In»", dict(surprise={1: "nolog"}), {}, ("Currently Not Logged In", "đăng nhập ở máy khác"), 3),
            ("…ngay sau khi đóng hộp lỗi", dict(after_ok="nolog"), {}, ("Currently Not Logged In", "đăng nhập ở máy khác"), 1),
            ("bảng App Store bật ra", dict(surprise={1: "sheet"}), {}, ("có bảng mua",), 3),
            ("…ở vòng 2, sau khi hộp lỗi hiện lại", dict(again=(1,), surprise={2: "sheet"}), {}, ("vòng 2/5",), 6),
            ("hộp mật khẩu bật ra", dict(surprise={1: "pw"}), {}, ("hộp",), 3),
            ("hộp Apple hiện lại", dict(surprise={1: "apple"}), {}, ("Apple",), 3),
            ("hộp lạ có nút OK / Cancel", dict(surprise={1: "other"}), {}, ("hộp lạ",), 3),
            ("tấm sáng lạ không đọc được chữ", dict(surprise={1: "weird"}), {}, ("vòng 1/5",), 3),
            ("màn không nhận ra (trắng / đang tải)", dict(surprise={1: "blank"}), {}, ("không nhận ra",), 3),
            ("Back đưa về màn không nhận ra", dict(land="blank"), {}, ("Back",), 2),
            ("OK không bao giờ đóng được hộp lỗi", dict(stuck=True), {}, ("không đóng",), 3),
            ("Back không bao giờ ăn", dict(back_dead=True), {}, ("Back", "3 lần mà màn hình không đổi"), 1 + 3),
            ("hộp ghi số SAI (cộng 500)", dict(credit=1, pair=(30, 530), add=500), {}, ("hộp ghi 30 → 530",), 3),
            ("hộp ghi số SAI, số ở góc không đọc được", dict(credit=1, pair=(30, 530), add=500), dict(corner=lambda n, g: fmt(n) if g.n < 0 else None), ("hộp ghi 30 → 530",), 3),
            ("hộp ghi số cũ SAI", dict(credit=1, pair=(10, 1010)), {}, ("hộp ghi 10 → 1.010",), 3),
            ("số ở góc tăng SAI", dict(credit=1, box=False, add=500), {}, ("số ở góc giờ 530",), 3),
            ("số ở góc GIẢM", dict(credit=1, box=False, add=-20), {}, ("số ở góc giờ 10",), 3),
            ("mũi tên đọc không ra và góc không đọc được", dict(credit=1), dict(arrow=lambda a, b: "3o1,o3o", corner=lambda n, g: fmt(n) if g.n < 0 or g.coins == 30 else None), ("không đọc chắc",), 3),
            ("số ở góc hai lần nhìn mỗi lần một khác", dict(credit=1, box=False), dict(corner=lambda n, g: fmt(n) if g.coins == 30 else fmt(n + 7 * (g.shots % 2))), ("hết 5 vòng",), 1 + 2 * 5)):
        nv = CoinGame([dict(plan, **err)], **kw)
        out, fl, gw, log, proofs = run(nv)
        fl._upload("error")
        img = cv2.imdecode(np.frombuffer(gw.images[-1][1], np.uint8), 1)
        ok(review(out, fl, nv, *parts) and len(after_err(nv)) == n and img.shape[0] > 750 and Clock.t < 900, name, (out.result, out.message, after_err(nv), img.shape, Clock.t))
    # hộp «A → B» và số ở góc nói khác nhau trong cùng một lần nhìn
    nv = CoinGame([dict(credit=1, add=500, pair=(30, 1030), **err)])
    out, fl, gw, log, proofs = run(nv)
    ok(review(out, fl, nv), "hộp ghi 30 → 1.030 mà số ở góc là 530 → đối soát", (out.message, nv.taps))
    # số ở góc đã đủ NGAY khi vừa đóng hộp lỗi (chưa vào lại): không kết luận tại đó, vẫn vào lại một vòng rồi mới tính
    nv = CoinGame([dict(credit=None, **err)])
    base = nv.click

    def early(x, y):
        s = nv.state
        base(x, y)
        if s == "err" and nv.state == "list":
            nv.coins = 1030
    nv.click = early
    out, fl, gw, log, proofs = run(nv)
    ok(out.result == "done" and after_err(nv) == ["err:OK"] + CYCLE and safe(nv), "coin đã cộng lúc vừa đóng hộp lỗi → vẫn vào lại một vòng rồi mới tính", (out.message, nv.taps))
    # vừa đóng hộp lỗi thì hộp «nạp thành công» hiện luôn: A → B đọc được thì tính (i); đọc không ra thì số ở góc CHƯA tính được vì chưa vào lại (ii) → đối soát
    for arrow, want in ((None, "done"), (lambda a, b: "3o1", "review")):
        nv = CoinGame([dict(credit=None, **err)], arrow=arrow)
        base = nv.click

        def early(x, y, nv=nv, base=base):
            s = nv.state
            base(x, y)
            if s == "err" and nv.state == "list":
                nv.credit(True)
        nv.click = early
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == want and after_err(nv) == ["err:OK"] + (["won:OK"] if want == "done" else []) and safe(nv),
           "hộp thành công hiện ngay khi đóng hộp lỗi, A → B %s → %s" % ("đọc được" if want == "done" else "đọc không ra", want), (out.message, nv.taps))
    # màn ĐỔI đúng lúc con trỏ đang chạy tới nút → không bấm (cú bấm sẽ rơi vào màn mới)
    for name, frm, to, want, res in (
            ("hộp lỗi → hộp thành công", "err", "won", ["won:OK"], "done"), ("danh sách → hộp thành công", "list", "won", ["err:OK", "won:OK"], "done"), ("trang Shop → «Currently Not Logged In»", "menu", "nolog", ["err:OK", "list:Back"], "review"),
            ("danh sách → bảng App Store", "list", "sheet", ["err:OK"], "review"), ("trang Shop → hộp mật khẩu", "menu", "pw", ["err:OK", "list:Back"], "review"), ("màn chính → hộp lạ", "home", "other", ["err:OK", "list:Back"], "review")):
        nv = CoinGame([dict(credit=None, land="home" if frm == "home" else "menu", **err)])

        def hook(ev, x, nv=nv, frm=frm, to=to, st={"done": 0}):
            if ev == "move" and nv.err_at is not None and nv.state == frm and st.get(id(nv)) is None:
                st[id(nv)] = 1
                nv.credit(True) if to == "won" else setattr(nv, "state", to)
        nv.hook = hook
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == res and after_err(nv) == want and safe(nv), "màn đổi lúc con trỏ đang tới: %s → không bấm vào màn mới" % name, (out.result, out.message, nv.taps))


def gone_tests():
    print("== Game báo «Purchase Successful» mà không thấy hộp Apple: đã nạp CHỈ khi số coin A → B chứng minh được; thiếu một điều → đối soát như trước giờ ==")
    tail = " — không thấy hộp Apple, tính theo coin A → B"
    flow = ["list:1,000", "sheet:Purchase", "pw:Password", "pw:Sign In"]
    gone = dict(gone=True)
    slow = {"at": 0}

    def late_row(nv):                                              # tiêu đề hộp hiện trước, dòng số hiện sau 3 lần chụp
        base = nv.lines

        def lines():
            if nv.state == "won":
                slow["at"] = slow["at"] or nv.shots
            return [l for l in base() if nv.state != "won" or ">" not in l[0] or nv.shots >= slow["at"] + 3]
        nv.lines = lines
    for name, kw, line in (("màn ngang", {}, "coin trước 30 → sau 1.030"), ("màn DỌC, 35 → 1.035 (cảnh đơn thật)", dict(portrait=True, coins=35), "coin trước 35 → sau 1.035"),
                           ("mũi tên dính chữ, phóng to đọc được", dict(portrait=True, coins=2, arrow=lambda a, b: "21,002", zoom=["2->1,002"]), "coin trước 2 → sau 1.002"),
                           ("góc không đọc được lúc hộp che", dict(corner=lambda n, g: fmt(n) if n == 30 else None), "coin trước 30 → sau 1.030"),
                           ("dòng số hiện chậm", None, "coin trước 30 → sau 1.030")):
        nv = CoinGame([gone], **(kw or {}))
        if kw is None:
            late_row(nv)
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "done" and fl.bought == 1 and fl.risky is False and nv.taps == flow + ["won:OK"] and out.message == "Nạp đủ 1 gói · «1,000 Coins»: " + line + " (+1.000, khớp gói)" + tail
           and said(log, "KHÔNG thấy hộp Apple", "tính theo coin A → B") and [k for k, _d in gw.images] == ["bill"] and [p["said"] for p in proofs] == [jobflow.GAME_SAID, ""] and proofs[-1]["bought"] == 1,
           "đủ điều kiện, %s → ĐÃ NẠP, lời ghi rõ" % name, (out.result, out.message, nv.taps, proofs, log[-4:]))
    nv = CoinGame([{}, gone, gone, {}])
    out, fl, gw, log, proofs = run(nv, (dict(P1, qty=4),))
    ok(out.result == "done" and fl.bought == 4 and nv.coins == 4030 and safe(nv, ("1,000",) * 4) and out.message.count(tail) == 2 and "lượt 2/4: coin trước 1.030 → sau 2.030 (+1.000, khớp gói)" + tail in out.message,
       "bốn lượt, lượt 2 + 3 không thấy hộp Apple → đủ bốn, ghi đúng lượt", (out.result, out.message))

    def undecided(name, plan, kw=None, items=(P1,), tweak=None, cards=("1,000",), head=None, tap=None):
        nv = CoinGame(plan, **(kw or {}))
        if tap:
            tap(nv)
        out, fl, gw, log, proofs = run(nv, items, tweak=tweak)
        last = proofs[-1]["said"] if proofs else ""
        ok(out.result == "review" and fl.risky is True and fl.bought == len(cards) - 1 and out.message.startswith(head or jobflow.GAME_SAID) and tail not in out.message and nv.taps[-1].startswith("pw:") and len(out.message) <= 480
           and nv.taps.count("sheet:Purchase") == len(cards) and last == (head or jobflow.GAME_SAID), name + " → đối soát như trước giờ, không bấm gì thêm", (out.result, out.message, nv.taps[-3:], proofs[-1:]))
    undecided("không đọc được coin trước khi mua", [gone], dict(corner=lambda n, g: None))
    undecided("lượt 2 không đọc được góc trước khi mua (chỉ suy ra từ hộp của lượt 1)", [{}, gone], dict(corner=lambda n, g: fmt(n) if g.n < 0 else None), items=(dict(P1, qty=2),), cards=("1,000",) * 2)
    undecided("coin trước khi mua hai lần đọc khác nhau", [gone], dict(corner=lambda n, g: fmt(n + g.shots % 2)))
    undecided("A khác coin cũ (hộp trễ của một đơn trước)", [dict(gone, pair=(5, 1005))])
    undecided("B − A khác cỡ gói", [dict(gone, add=500, pair=(30, 530))])
    undecided("hộp trễ «30 → 30»", [dict(gone, add=0, pair=(30, 30))])
    undecided("không đọc được dòng A → B", [gone], dict(arrow=lambda a, b: "3o1,o3o"))
    undecided("dòng A → B mỗi lần đọc một khác", [gone], dict(arrow=(lambda st: lambda a, b: (st.append(1), "30>1,030" if len(st) % 2 else "30>1,080")[1])([])))
    # góc còn ghi số CŨ lúc hộp ghi 30 → 1.030 (coin chưa thấy vào tài khoản): chờ có hạn; hết hạn, hoặc sau đó chỉ đọc hụt chứ không thấy số mới → đối soát
    undecided("số ở góc mãi là số cũ", [gone], dict(corner=lambda n, g: "30"))
    ok(Clock.t <= 90, "…và chỉ chờ thêm có hạn", Clock.t)

    def slow_corner(n, then):
        st = {}

        def corner(v, g):
            if g.state != "won":
                return fmt(v)
            st.setdefault("at", g.shots)
            return "30" if g.shots - st["at"] < n else then
        return corner
    # (3 lần chụp đầu là của bước «nếu thấy» + lúc đọc kết quả; việc đối chiếu bắt đầu từ lần thứ 3)
    undecided("số ở góc là số cũ rồi không đọc được nữa", [gone], dict(corner=slow_corner(5, None)))
    for n in (1, 4, 8):
        nv = CoinGame([gone], corner=slow_corner(n, "1,030"))
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "done" and tail in out.message and nv.taps == flow + ["won:OK"], "số ở góc cập nhật chậm %d lần chụp rồi ra số mới → đã nạp" % n, (out.result, out.message, nv.taps))
    undecided("số ở góc nói khác", [gone], dict(corner=lambda n, g: "777" if g.state == "won" else fmt(n)))
    undecided("hộp trễ của gói trước (coin gói trước chưa thấy cộng)", [dict(add=0, pair=(30, 30)), dict(gone, pair=(30, 1030))], items=(dict(P1, qty=2),), cards=("1,000",) * 2)
    undecided("hộp của gói trước (tính nhờ góc) chưa hiện", [dict(err=True, credit=1, box=False), gone], items=(P1, P5), cards=("1,000", "5,000"))
    undecided("lần nhìn ngay trước «Sign In» không đọc được màn hình", [gone], tweak=lambda fl: setattr(fl, "_success_look", lambda store: (False, False)))
    old = SHEETS["1,000"]
    SHEETS["1,000"] = (1000, "$9.99", "1000Coins(Paid937+Free99)")
    try:
        undecided("không rõ cỡ gói", [gone])
    finally:
        SHEETS["1,000"] = old

    def over(states, extra, stop=None):
        """Chồng các dòng `extra` lên màn khi máy ở một trong `states`."""
        def tap(nv):
            base = nv.lines
            nv.lines = lambda: base() + (extra if nv.state in states and not (stop and stop(nv)) else [])
        return tap
    box = [("Purchase Successful", 667, 559, 330, 40)]
    undecided("chữ «Purchase Successful» đã có TRƯỚC «Sign In»", [gone], tap=over(("pw",), box))
    undecided("hộp Apple cũ đã có TRƯỚC «Sign In»", [gone], tap=over(("pw",), [("You're all set.", 667, 200, 200, 34)]))
    # Apple từ chối «Sign In»: hộp mật khẩu / hộp báo của Apple còn trên màn, hộp cũ của game (số trùng khít) trượt vào
    for name, extra in (("hộp mật khẩu hiện lại", [("Sign in with Apple ID", 667, 190, 330, 34), ("Enter the password for a@example.com", 667, 220, 520, 30)]), ("Apple báo lỗi", [("Your purchase could not be completed.", 667, 200, 420, 34)])):
        undecided("Apple từ chối «Sign In» (%s) mà hộp cũ của game khớp số" % name, [gone], tap=over(("won",), extra))
    # hộp Apple THẬT hiện muộn, lúc đang đọc lại số → không tính theo coin; lời nói đúng là Apple đã báo
    nv = CoinGame([gone])
    base = nv.lines
    nv.lines = lambda: base() + ([("You're all set.", 667, 200, 200, 34)] if nv.state == "won" and nv.late and nv.shots > nv.late else [])
    nv.late = None

    def mark(fl, nv=nv):
        read = fl._read_result
        fl._read_result = lambda fresh: (read(fresh), setattr(nv, "late", nv.shots))[0]
    out, fl, gw, log, proofs = run(nv, tweak=mark)
    ok(out.result == "review" and out.message.startswith(REVIEW) and tail not in out.message and nv.taps == flow, "hộp Apple hiện muộn trong lúc đọc lại số → đối soát, lời «Apple ĐÃ báo»", (out.result, out.message))
    # cú «Sign In» không chạy được (con trỏ không tới nút) rồi hộp khớp số hiện ra
    nv = CoinGame([gone])
    base_tap = nv.tap_at

    def lost(x, y, click=True, verify=None, **kw):
        if nv.state == "pw" and nv.taps[-1] == "pw:Password":
            nv.taps.append("pw:(rớt)")
            nv.n, nv.state = 0, "apple"
            nv.credit(True)
            nv.miss = VANISHED
            return False
        return base_tap(x, y, click=click, verify=verify, **kw)
    nv.tap_at = lost
    out, fl, gw, log, proofs = run(nv)
    ok(out.result == "review" and fl.risky and fl.bought == 0 and tail not in out.message and nv.taps[-1] == "pw:(rớt)", "cú «Sign In» không chạy → đối soát", (out.result, out.message, nv.taps))
    # kịch bản xác nhận bằng bước «nếu thấy»: nút «Sign In» không còn đó nên bước xong mà KHÔNG bấm gì → hộp khớp số không được tính
    nv = CoinGame([gone])

    def vanish(fl, nv=nv):
        look = fl._success_look

        def then(store):
            got = look(store)
            nv.taps.append("pw:(không bấm)")
            nv.n = 0
            nv.credit(True)
            return got
        fl._success_look = then
        fl.steps = dict(fl.steps, purchase=[dict(type="tap_if", timeout=3, cases=[{"text": "Sign In", "tap": "Sign In"}]) if s.get("text") == "Sign In" else s for s in fl.steps["purchase"]])
    out, fl, gw, log, proofs = run(nv, tweak=vanish)
    ok(out.result == "review" and fl.risky and fl.bought == 0 and tail not in out.message and nv.taps[-1] == "pw:(không bấm)", "bước xác nhận xong mà không bấm gì → đối soát", (out.result, out.message, nv.taps))
    # lần nhìn đầu đọc ra số KHÁC, các lần sau đọc đúng: hai lần đọc không giống nhau → không tính
    nv = CoinGame([gone])
    first = {"n": 0}
    base2, won_read = nv.lines, nv.e.text_lines

    def misread(img=None, nv=nv):
        ls = won_read(img)
        if nv.state != "won" or not first["n"] or not any(l["text"] == "30>1,030" for l in ls):
            return ls
        first["n"] += 1
        return [dict(l, text="30>1,080") if l["text"] == "30>1,030" and first["n"] == 2 else l for l in ls]
    nv.e.text_lines = misread

    def arm(fl):
        inst = fl._coin_instead
        fl._coin_instead = lambda: (first.update(n=1), inst())[1]
    out, fl, gw, log, proofs = run(nv, tweak=arm)
    ok(out.result == "review" and first["n"] == 2 and tail not in out.message and out.message.startswith(jobflow.GAME_SAID), "lần nhìn đầu ghi số khác → đối soát ngay, không chờ đọc ra số đúng", (out.result, out.message, first))
    # lượt 1 tính theo coin, đứt ở MỌI thời điểm về sau: lời / sổ không được mang câu «thiếu hộp Apple» của lượt 1 sang (lượt 1 đã chốt, lượt 2 có hộp Apple)
    for what in ("abort", "shot"):
        wrong, cut = [], 0
        for k in range(1, 90):
            nv = CoinGame([gone, {}])
            st = {"n": 0, "dead": False}

            def hook2(ev, x, st=st, k=k):
                if not st.get("on"):
                    return
                if st["dead"] and what != "abort":
                    raise OSError("mất cổng")
                if ev == "shot":
                    st["n"] += 1
                    if st["n"] >= k:
                        st["dead"] = True
                        if what != "abort":
                            raise OSError("mất cổng")
            nv.hook = hook2

            def after_one(fl, st=st):
                prove = fl._prove
                fl._prove = lambda: (prove(), st.update(on=True) if fl.bought else None)[0]
            out, fl, gw, log, proofs = run(nv, (dict(P1, qty=2),), abort=(lambda st=st: st["dead"]) if what == "abort" else None, tweak=after_one)
            if not st["dead"]:
                break
            cut += 1
            late = proofs[next(i for i, p in enumerate(proofs) if p["bought"]):]
            if (jobflow.GAME_SAID in out.message or any(p["said"] == jobflow.GAME_SAID for p in late) or fl.bought < 1 or out.items[0]["qty_done"] != fl.bought or nv.taps.count("sheet:Purchase") > 2
                    or out.result == "done" and fl.bought < 2 or out.result not in ("done", "review")):
                wrong.append((k, out.result, out.message, late, nv.taps[-4:]))
        ok(not wrong and cut >= 10, "lượt 1 tính theo coin rồi đứt kiểu «%s» ở từng lần chụp về sau (%d chỗ) → không dính câu của lượt 1, giữ đúng số gói đã mua" % (what, cut), wrong[:2])
    # đứt ở MỌI thời điểm từ sau «Sign In»
    for what in ("abort", "shot"):
        wrong, cut = [], 0
        for k in range(1, 60):
            nv = CoinGame([gone])
            st = {"n": 0, "dead": False}

            def hook(ev, x, nv=nv, st=st, k=k):
                if "pw:Sign In" not in nv.taps:
                    return
                if st["dead"] and what != "abort":
                    raise OSError("mất cổng")
                if ev == "shot":
                    st["n"] += 1
                    if st["n"] >= k:
                        st["dead"] = True
                        if what != "abort":
                            raise OSError("mất cổng")
            nv.hook = hook
            out, fl, gw, log, proofs = run(nv, abort=(lambda st=st: st["dead"]) if what == "abort" else None)
            if not st["dead"]:
                break
            last = proofs[-1]["said"] if proofs else ""
            if fl.bought:
                good = [i["qty_done"] for i in out.items] == [1] and proofs[-1]["bought"] == 1 and fl.risky is False
            else:
                cut += 1
                good = out.result == "review" and fl.risky is True and last in ("", jobflow.GAME_SAID) and (jobflow.GAME_SAID in out.message or not last) and "Apple ĐÃ" not in out.message
            if not good or nv.taps.count("pw:Sign In") != 1 or nv.taps.count("sheet:Purchase") != 1:
                wrong.append((k, out.result, out.message, last, nv.taps))
        ok(not wrong and cut >= 3, "đứt kiểu «%s» ở từng lần chụp sau «Sign In» (%d chỗ trước khi kết luận) → đối soát, sổ + lời đúng, không mua lại" % (what, cut), wrong[:2])


UNABLE = [("Unable to Purchase", 666, 258, 286, 37), ("An unexpected error has occurred. Error code: Error", 667, 328, 616, 34), ("code: 20-1-0-0", 666, 368, 188, 30)]

# hộp trên hiện SAU «Sign In» mà KHÔNG thấy hộp Apple nào. Bản nền 6f83280 kết luận «thất bại», risky False (117,95 giây) — SAI: Apple có thể đã trừ tiền mà hộp của nó bị hụt
NO_APPLE = (("review", True, 0), "Game báo nạp thất bại (chữ «Unable to Purchase») nhưng mật khẩu Apple của lần mua này ĐÃ được xác nhận («Sign In») nên Apple CÓ THỂ ĐÃ TRỪ TIỀN — "
            "kiểm coin trong game và lịch sử mua của Apple ID trước khi nạp tay / hoàn tiền. Gói «1,000 Coins»", 148.95)
BASE_FAIL = "1,000 Coins: game báo nạp thất bại"             # …còn khi CHƯA có cú «Sign In» nào thì đúng y bản nền: kết quả, lời, số giây


def confirmed_tests():
    print("== Mật khẩu Apple đã xác nhận («Sign In»): chữ lỗi của GAME không bao giờ thành «thất bại» / «không mua được»; chưa xác nhận thì như bản nền ==")
    ok(not any(w in getattr(jobflow.JobFlow, "NEG_PAID", w) for w in (jobflow.APPLE_SAID, jobflow.GAME_SAID)), "lời đối soát mới không chứa câu bằng chứng của Apple / của game (Runner._paid_proof đọc các câu đó)")
    err = dict(err=True, no_apple=True, err_lines=UNABLE)
    gone_rule = RULES[:1] + [{"when": "package_unavailable", "value": "Unable to Purchase"}]
    lead = NO_APPLE[1][:len("Game báo nạp thất bại (chữ «Unable to Purchase») nhưng mật khẩu Apple")]
    for name, rules, start in (("purchase_fail", RULES, lead), ("package_unavailable", gone_rule, lead.replace("nạp thất bại", "không mua được"))):
        for kw in ({}, dict(portrait=True)):
            nv = CoinGame([err], **kw)
            out, fl, gw, log, proofs = run(nv, rules=rules)
            ok(out.result == "review" and fl.risky is True and fl.bought == 0 and out.message.startswith(start) and "CÓ THỂ ĐÃ TRỪ TIỀN" in out.message and "lịch sử mua" in out.message and len(out.message) <= 480
               and after_err(nv) == [] and nv.taps.count("pw:Sign In") == 1 and all(p["said"] == "" for p in proofs), "luật «%s» sau «Sign In»%s → đối soát, không bấm gì" % (name, ", màn dọc" if kw else ""),
               (out.result, fl.risky, out.message, nv.taps, proofs))
    nv = CoinGame([{}, err])
    out, fl, gw, log, proofs = run(nv, (dict(P1, qty=3),))
    ok(out.result == "review" and fl.risky and fl.bought == 1 and nv.taps.count("sheet:Purchase") == 2 and "Gói «1,000 Coins» lượt 2/3" in out.message and out.items[0]["qty_done"] == 1 and len(out.message) <= 480,
       "lượt 2/3 bị vậy → đối soát đúng lượt, không mua lượt 3", (out.result, out.message, nv.taps))

    # cú «Sign In» đã gửi mà board im lặng (bước báo hỏng): lệnh vẫn có thể đã tới máy
    nv = CoinGame([err])
    send = nv.h.send
    nv.h.send = lambda cmd, wait=0.5: (send(cmd, wait), "" if cmd == "click" and nv.taps[-1] == "pw:Sign In" else "OK click")[1]
    out, fl, gw, log, proofs = run(nv)
    ok(out.result == "review" and fl.risky and out.message.startswith(lead), "«Sign In» đã gửi, board không trả lời → đối soát", (out.result, out.message, nv.taps))

    # chữ lỗi đã đọc chắc rồi đơn đứt giữa chừng → lời vẫn nói đủ; đứt trước đó → lời chung, không nói điều chưa chắc
    for wait, has in ((50, True), (5, False)):
        nv = CoinGame([err])
        at = {}
        tick = nv.tick
        nv.tick = lambda nv=nv, tick=tick, at=at: (tick(), at.setdefault("t", Clock.t) if nv.state == "err" else None)
        out, fl, gw, log, proofs = run(nv, abort=lambda at=at, wait=wait: "t" in at and Clock.t - at["t"] > 40 + wait)
        ok(out.result == "review" and fl.risky and out.message.startswith(lead) == has and out.message.count("CÓ THỂ ĐÃ TRỪ TIỀN") == int(has), "người vận hành dừng máy %d giây sau khi đọc kết quả → đối soát%s" % (
            wait, ", lời nói game báo gì" if has else ""), (out.result, out.message))
    # chữ lỗi chỉ thoáng hiện → không đem vào lời
    nv = CoinGame([dict(err, err_lines=[("Loading", 667, 300, 120, 30)])])
    base, first = nv.lines, {}

    def flash():
        ls = base()
        if nv.state == "err" and nv.err_shots >= 25:
            first.setdefault("at", nv.err_shots)
            if nv.err_shots - first["at"] < 3:
                ls = ls + UNABLE
        return ls
    nv.lines = flash
    out, fl, gw, log, proofs = run(nv)
    ok(first and out.result == "review" and fl.risky and out.message.startswith("Không xác nhận được kết quả mua"), "chữ lỗi chỉ thoáng hiện vài lần nhìn → đối soát với lời chung", (out.result, out.message))
    # chữ thành công về trễ sau hộp lỗi: vẫn chờ được (bản nền đã kết luận «thất bại» trước đó), xét theo luật A
    for k in (20, 40, 50):
        nv = CoinGame([dict(err, err_looks=k)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "done" and fl.bought == 1 and "tính theo coin A → B" in out.message and after_err(nv) == ["won:OK"], "game báo thành công trễ, %d lần chụp sau hộp lỗi → đã nạp theo coin A → B" % k,
           (out.result, out.message, round(Clock.t, 1)))

    # ---- như bản nền: chữ của APPLE; chưa có cú «Sign In»; kịch bản không có `shot: store` ----
    credit = [("Insufficient Remaining Store Credit", 667, 200, 420, 34)]
    for name, ls in (("riêng nó", credit), ("cùng màn với hộp lỗi của game", credit + UNABLE)):
        nv = CoinGame([dict(err, err_lines=ls)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "failed" and fl.risky is False and "Apple ID của máy không trả được" in out.message and round(Clock.t, 3) == 117.95, "Apple báo không đủ số dư (%s) → vẫn kết luận được, chưa trừ tiền" % name,
           (out.result, out.message, Clock.t))
    nv = CoinGame([dict(err=True, err_lines=UNABLE)])
    base_click = nv.click

    def closed(x, y, nv=nv):
        base_click(x, y)
        if nv.taps[-1] == "sheet:Purchase":                        # bảng mua tự đóng, hộp mật khẩu chưa từng hiện
            nv.n, nv.state = 0, "err"
    nv.click = closed
    out, fl, gw, log, proofs = run(nv)
    ok((out.result, fl.risky, out.message, round(Clock.t, 3)) == ("failed", False, BASE_FAIL, 58.75) and nv.taps[-1] == "sheet:Purchase", "game báo lỗi khi hộp mật khẩu chưa hiện → «thất bại», y bản nền",
       (out.result, fl.risky, out.message, round(Clock.t, 3), nv.taps))
    nv = CoinGame([dict(err=True, err_lines=UNABLE)])
    base_tap = nv.tap_at

    def missed(x, y, click=True, verify=None, nv=nv, **kw):
        if nv.state == "pw" and nv.taps[-1] == "pw:Password":      # đã gõ mật khẩu, con trỏ không tới được «Sign In»: không lệnh nào ra board
            nv.n, nv.state, nv.miss = 0, "err", VANISHED
            return False
        return base_tap(x, y, click=click, verify=verify, **kw)
    nv.tap_at = missed
    out, fl, gw, log, proofs = run(nv)
    ok((out.result, fl.risky, out.message) == ("failed", False, BASE_FAIL) and nv.taps[-1] == "pw:Password", "đã gõ mật khẩu nhưng cú «Sign In» chưa hề gửi → «thất bại», y bản nền",
       (out.result, fl.risky, out.message, nv.taps))

    def noshot(fl):
        steps = json.loads(json.dumps(fl.steps["purchase"]))
        for st in steps:
            for c in st.get("cases") or []:
                c.pop("shot", None)
        fl.steps = dict(fl.steps, purchase=steps)
    nv = CoinGame([err])
    out, fl, gw, log, proofs = run(nv, tweak=noshot)
    ok((out.result, fl.risky, out.message, round(Clock.t, 3)) == ("failed", False, BASE_FAIL, 117.95), "kịch bản KHÔNG có `shot: store` → y bản nền", (out.result, fl.risky, out.message, round(Clock.t, 3)))


def unable_tests():
    print("== Hộp lỗi «Unable to Purchase» của game: gỡ như «An Error Occurred» CHỈ khi có hộp Apple của lần mua này; không có thì không chạm gì ==")
    for name, plan, kw, want in (
            ("hộp A → B hiện ở vòng 1", dict(credit=1), {}, ["err:OK"] + CYCLE + ["won:OK"]),
            ("chỉ có số ở góc, vòng 2", dict(credit=2, box=False), {}, ["err:OK"] + CYCLE * 2),
            ("hiện lại ở vòng 1", dict(credit=2, again=(1,)), {}, (["err:OK"] + CYCLE) * 2 + ["won:OK"]),
            ("màn DỌC", dict(credit=1), dict(portrait=True), ["err:OK"] + CYCLE + ["won:OK"])):
        nv = CoinGame([dict(plan, err=True, err_lines=UNABLE)], **kw)
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "done" and fl.bought == 1 and after_err(nv) == want and safe(nv) and "khớp gói" in out.message, name, (out.result, out.message, nv.taps))
    # đúng cảnh đơn thật: gói thứ hai (khác cỡ) bị hộp này, coin mãi không về → đối soát, đúng gói, đúng số
    nv = CoinGame([{}, dict(err=True, credit=None, err_lines=UNABLE)])
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(review(out, fl, nv, "hết 5 vòng", "Coin trước 1.030, gói 5.000, số ở góc giờ 1.030", cards=("1,000", "5,000")) and fl.bought == 1, "gói 2 bị hộp này, coin không về → đối soát", (out.result, out.message))
    nv = CoinGame([{}, dict(err=True, credit=2, err_lines=UNABLE)])
    out, fl, gw, log, proofs = run(nv, (P1, P5))
    ok(out.result == "done" and fl.bought == 2 and nv.coins == 6030 and safe(nv, ("1,000", "5,000")), "gói 2 bị hộp này, coin về ở vòng 2 → đủ 2 gói", (out.result, out.message))
    # đã «Sign In» mà KHÔNG thấy hộp Apple: đối soát (xem confirmed_tests), đúng từng ấy giây, không gỡ, không bấm gì, không nói Apple đã báo
    nv = CoinGame([dict(err=True, no_apple=True, err_lines=UNABLE)])
    out, fl, gw, log, proofs = run(nv)
    ok((out.result, fl.risky, fl.bought) == NO_APPLE[0] and out.message == NO_APPLE[1] and round(Clock.t, 3) == NO_APPLE[2] and after_err(nv) == [] and "Apple ĐÃ" not in out.message and all(p["said"] == "" for p in proofs),
       "không có hộp Apple → không gỡ; đối soát, lời và thời gian đúng như đã đo", (out.result, fl.risky, fl.bought, out.message, round(Clock.t, 3), nv.taps, proofs))
    # hộp Apple của lần mua TRƯỚC → không gỡ
    nv = CoinGame([dict(err=True, credit=1, err_lines=UNABLE)])
    out, fl, gw, log, proofs = run(nv, tweak=lambda fl: setattr(fl, "_saw_store", (lambda saw: lambda: (saw(), setattr(fl, "_store_old", True))[0])(fl._saw_store)))
    ok(out.result == "review" and after_err(nv) == [] and not out.message.startswith(REVIEW), "hộp Apple là của lần mua trước → không gỡ", (out.result, out.message, nv.taps))
    # thiếu câu / có thêm chữ của Apple / nút lạ → không bấm
    for name, ls in (("chỉ có tiêu đề", UNABLE[:1]), ("chỉ có thân", UNABLE[1:]), ("tiêu đề + thân khác", UNABLE[:1] + [("This item cannot be purchased.", 667, 328, 400, 34)]),
                     ("kèm chữ của Apple", UNABLE + [("Your payment method was declined.", 667, 400, 400, 30)]), ("kèm nút khác", UNABLE + [("Retry", 500, 476, 80, 30)]), ("kèm «Sign In»", UNABLE + [("Sign In", 800, 476, 80, 30)])):
        nv = CoinGame([dict(err=True, credit=1, err_lines=ls)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "review" and fl.risky and out.message.startswith(REVIEW) and after_err(nv) == [] and safe(nv), "hộp «Unable to Purchase» %s → không bấm gì, đối soát" % name, (out.result, out.message, nv.taps))
    for lines in (None, UNABLE):
        # hộp Apple tự nhường chỗ cho hộp lỗi trước / trong lúc tool bấm OK của nó: không bao giờ mua lại, không «thất bại»
        wrong = []
        for k in range(1, 7):
            nv = CoinGame([dict(err=True, credit=1, apple_looks=k, **({"err_lines": lines} if lines else {}))])
            out, fl, gw, log, proofs = run(nv)
            if not (out.result == "done" and nv.coins == 1030 or out.result == "review" and fl.risky) or not (nv.taps.count("sheet:Purchase") == nv.taps.count("list:1,000") == 1 and set(after_err(nv)) <= ALLOWED):
                wrong.append((k, out.result, out.message, nv.taps))
        ok(not wrong, "hộp Apple tự đổi sang hộp lỗi «%s» sau 1–6 lần nhìn → đã mua (coin thật) hoặc đối soát, không mua lại" % (UNABLE[0][0] if lines else "An Error Occurred"), wrong[:2])
    # hộp lỗi thay chỗ hộp Apple: bước «nếu thấy» của chặng mua thôi chờ ngay (trước đây chờ hết 40 giây của bước), dù hộp Apple tự đóng hay do cú OK
    for k in (None, 1, 2, 4):
        nv = CoinGame([dict(err=True, credit=1, err_lines=UNABLE, **({"apple_looks": k} if k else {}))])
        at, tick, base = {}, nv.tick, nv.click
        nv.tick = lambda nv=nv, tick=tick, at=at: (tick(), at.setdefault("err", Clock.t) if nv.state == "err" else None)
        nv.click = lambda x, y, nv=nv, base=base, at=at: (at.setdefault("ok", Clock.t) if nv.state == "err" else None, base(x, y))
        out, fl, gw, log, proofs = run(nv)
        took = at.get("ok", 9999) - at["err"]
        ok(out.result == "done" and took <= 20 and safe(nv), "hộp lỗi hiện (hộp Apple %s) → bắt đầu gỡ sau %d giây" % ("đóng nhờ cú OK" if not k else "tự mất sau %d lần nhìn" % k, took), (out.result, at, log[-8:]))
    # bước «nếu thấy»: phải HAI lần nhìn LIỀN NHAU mới thôi chờ; câu trả lời hỏng / không có ai trả lời → chờ như cũ
    for name, seq, looks in (("thấy, không, thấy, thấy", [True, False, True, True], 4), ("thấy, thấy", [True, True], 2), ("hỏi bị lỗi", None, None), ("không ai trả lời", "none", None)):
        nv, asked = CoinGame(), []
        nv.state = "blank"

        def err(img, txt, seq=seq, asked=asked):
            asked.append(1)
            if seq is None:
                raise ValueError("x")
            return seq[len(asked) - 1]
        nv.purchase_stops = None if seq == "none" else {"ok": [], "fail": [], "err": err}
        t0 = Clock.t
        good, why, acted = stepexec.exec_step(nv, STEPS["purchase"][-1], {})[:3]
        ok(good and not acted and nv.taps == [] and (len(asked) == looks and "thôi chờ" in why and Clock.t - t0 < 15 if looks else Clock.t - t0 >= 39), "bước «nếu thấy» của chặng mua, hộp lỗi: %s → %s" % (name, "thôi chờ" if looks else "chờ hết giờ như cũ"),
           (good, why, acted, len(asked), Clock.t - t0))
    # …không có hộp Apple của lần mua này thì bước vẫn chờ như trước giờ (NO_APPLE ở trên giữ nguyên số giây)
    # trang Shop như màn thật (thanh thẻ trên cùng, nhãn khuyến mãi, câu mô tả ngắt hai dòng; chữ tự dựng) → nhận đúng, bấm đúng ô «eFootball Coins», không dừng nhầm
    fl = jobflow.JobFlow(nv, None, {"id": "J", "items": []}, {"rules": RULES}, {"nav": TAIL, "purchase": BUY})
    fl._rc = {"tail": fl._rc_tail(), "sheet": next(s for s in BUY if s.get("sheet")), "pv": {"package.price_text": "$9.99"}, "store": fl._store_alts(BUY)}
    page = [("1,234", 113, 30, 80, 36), ("56,789", 403, 29, 106, 35), ("9", 1273, 24, 31, 32), ("Sale Underway!", 513, 65, 168, 33), ("Home", 207, 106, 96, 38), ("Shop", 513, 107, 87, 48), ("Academy", 818, 107, 141, 46),
            ("Extras", 1126, 106, 101, 40), ("Expires soon", 666, 464, 135, 32), ("Campaign Now", 984, 471, 163, 36), ("Coin Sale Now On!", 216, 490, 193, 27), ("eFootballM Coins", 239, 548, 254, 37),
            ("eFootballTM Points", 637, 547, 264, 37), ("GP", 920, 548, 52, 37), ("You can purchase", 220, 598, 217, 33), ("You can exchange", 614, 599, 223, 36), ("Exchange GP for items", 1030, 599, 273, 36),
            ("eFootballTM Coins.", 218, 638, 210, 30), ("eFootballtM Points for", 630, 638, 251, 30), ("that update weekly.", 1014, 639, 239, 33), ("rewards here.", 589, 679, 170, 31)]
    for skip, kind, pos in ((None, "menu", (220, 598)), ("You can purchase", "home", (513, 107))):
        nv.lines = lambda skip=skip: [l for l in page if l[0] != skip]
        nv.state = "menu"
        got = fl._rc_look()
        ok((got["kind"], got["pos"]) == (kind, pos), "trang Shop như thật%s → «%s», chỗ bấm %s" % ("" if skip is None else " (đọc hụt «%s»)" % skip, kind, pos), got)


def gate_tests():
    print("== Chỉ gỡ khi đủ điều kiện; thiếu một điều → không chạm gì vào hộp lỗi ==")
    bad = dict(TAIL[1], text="Your coins")
    for name, plan, kw, rk, parts in (
            ("không có hộp Apple của lần mua này", dict(no_apple=True), {}, {}, ("Không xác nhận được",)),
            ("không đọc được số coin trước khi mua", {}, dict(corner=lambda n, g: None), {}, (REVIEW, "không đọc chắc số coin trước khi mua")),
            ("hai lần đọc số coin trước khi mua khác nhau", {}, dict(corner=lambda n, g: fmt(n + g.shots % 2)), {}, (REVIEW, "không đọc chắc số coin trước khi mua")),
            ("kịch bản không có đoạn cuối quen thuộc", {}, {}, dict(nav=[TAIL[0], bad] + TAIL[2:]), (REVIEW, "kịch bản không có đoạn cuối")),
            ("kịch bản không có chặng vào gói", {}, {}, dict(nav=[]), (REVIEW, "kịch bản không có đoạn cuối"))):
        nv = CoinGame([dict(plan, err=True, credit=1)], **kw)
        out, fl, gw, log, proofs = run(nv, **rk)
        ok(out.result == "review" and fl.risky is True and after_err(nv) == [] and all(p in out.message for p in parts) and safe(nv) and len(out.message) <= 480, name,
           (out.result, out.message, nv.taps))
    ok(TODO in out.message, "…lời đối soát vẫn dặn vào lại Shop xem coin", out.message)
    old = SHEETS["1,000"]
    SHEETS["1,000"] = (1000, "$9.99", "1000Coins(Paid937+Free99)")
    try:
        nv = CoinGame([dict(err=True, credit=1)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "review" and after_err(nv) == [] and "không rõ số coin của gói" in out.message, "tên gói trên bảng App Store không khớp tổng Paid + Free → không gỡ", (out.message, nv.taps))
    finally:
        SHEETS["1,000"] = old
    # hộp Apple là của lần TRƯỚC (đã có ngay trước «Sign In») → không gỡ
    nv = CoinGame([dict(err=True, credit=1)])

    def stale(fl):
        saw = fl._saw_store
        fl._saw_store = lambda: (saw(), setattr(fl, "_store_old", True))[0]
    out, fl, gw, log, proofs = run(nv, tweak=stale)
    ok(out.result == "review" and after_err(nv) == [] and not out.message.startswith(REVIEW), "hộp Apple là của lần mua trước → không gỡ, không nói «Apple ĐÃ báo»", (out.message, nv.taps))
    # hộp lỗi thiếu một trong hai câu / là hộp lỗi khác → như trước giờ (không bấm)
    for name, ls in (("chỉ có câu đầu", [("An error occurred when purchasing eFootball™ Coins.", 667, 320, 640, 30)]), ("chỉ có câu sau", [("Check the status of your purchase by going to", 667, 350, 560, 30)]),
                     ("lỗi kết nối", [("A communication error occurred.", 667, 320, 640, 30)])):
        nv = CoinGame([dict(err=True, credit=1, err_lines=ls)])
        out, fl, gw, log, proofs = run(nv)
        ok(out.result == "review" and after_err(nv) == [] and fl.risky is True and "chưa thấy game xác nhận" in out.message, "hộp lỗi %s → không bấm gì" % name, (out.message, nv.taps))
    # hộp lỗi chỉ thoáng hiện ở MỘT lần nhìn rồi tan (game chưa cộng gì) → chưa đủ hai lần nhìn → không gỡ
    nv = CoinGame([dict(err=True, credit=None)])
    tick = nv.tick

    def blink():
        tick()
        if nv.err_shots == nv.last_err:
            nv.state = "list"

    def first_read(fl, g):
        read = fl._read_result

        def wrapped(fresh):
            g.last_err = g.err_shots + 2                        # hộp còn đúng MỘT lần nhìn nữa lúc bắt đầu đọc kết quả
            return read(fresh)
        fl._read_result = wrapped
    nv.last_err = -1
    nv.tick = blink
    out, fl, gw, log, proofs = run(nv, tweak=lambda fl: first_read(fl, nv))
    ok(out.result == "review" and after_err(nv) == [] and "hộp lỗi mua" not in out.message, "hộp lỗi chỉ thấy ở một lần nhìn → không gỡ, như trước giờ", (out.message, nv.taps))
    # chữ «Purchase Successful» có trên màn CÙNG LÚC với chữ của hộp lỗi → chữ thành công thắng, không bấm hộp lỗi
    fl = jobflow.JobFlow(CoinGame(), None, {"id": "J", "items": []}, {"rules": RULES}, {"nav": TAIL, "purchase": BUY})
    fl._rc = {"tail": fl._rc_tail(), "sheet": None, "pv": {}, "store": fl._store_alts(BUY)}
    g = fl.nav
    g.plan, g.n, g.state = [{}], 0, "err"
    one = fl._rc_look()["kind"]
    g.cards = [("Purchase Successful", 667, 200, 330, 40)]
    both = fl._rc_look()["kind"]
    ok((one, both) == ("error", "success"), "chữ thành công + hộp lỗi trên cùng màn → là «thành công»", (one, both))
    # câu chữ bị ngắt dòng giữa chừng vẫn nhận ra; có thêm nút khác thì không bấm
    split = [("An error occurred when", 667, 300, 300, 30), ("purchasing eFootball™ Coins. Check the", 667, 325, 480, 30), ("status of your purchase by going to", 667, 350, 440, 30)]
    nv = CoinGame([dict(err=True, credit=1, err_lines=split)])
    out, fl, gw, log, proofs = run(nv)
    ok(out.result == "done" and safe(nv), "câu trong hộp lỗi bị ngắt dòng ở chỗ khác → vẫn nhận ra và gỡ", (out.message, nv.taps))
    nv = CoinGame([dict(err=True, credit=1, err_lines=split + [("Retry", 500, 476, 80, 30)])])
    out, fl, gw, log, proofs = run(nv)
    ok(review(out, fl, nv) and after_err(nv) == [], "hộp lỗi có thêm nút khác → không bấm", (out.message, nv.taps))
    # không có hộp lỗi: văng khỏi tài khoản lúc chờ kết quả → không chạm gì, lời nói rõ
    nv = CoinGame([dict(silent="nolog")])
    out, fl, gw, log, proofs = run(nv)
    ok(review(out, fl, nv, "đăng nhập ở máy khác") and nv.taps[-1] == "apple:OK", "không có hộp lỗi mà bị văng tài khoản → không bấm «Log in», lời nói rõ nguyên nhân", (out.message, nv.taps))
    nv = CoinGame([dict(silent="blank")])
    out, fl, gw, log, proofs = run(nv)
    ok(out.result == "review" and out.message.startswith(REVIEW) and TODO not in out.message and nv.taps[-1] == "apple:OK", "(đối chứng) game im lặng, không hộp lỗi → lời đối soát như trước giờ", out.message)


def cut_tests():
    print("== Đứt giữa chừng (Dừng ngay / rớt cổng / không chụp được) ở MỌI lúc trong khi gỡ → đối soát, Apple đã báo, không mua lại ==")
    plan = [dict(err=True, credit=2, land="home", ad=True)]
    ref = CoinGame(plan)
    marks = {}
    ref.hook = lambda ev, x: marks.setdefault("shots0", ref.shots) if ref.err_at is not None else None
    out, fl, gw, log, proofs = run(ref)
    ok(out.result == "done" and safe(ref), "(đối chứng) cảnh đủ mọi bước: Back → màn chính → Shop → You can purchase → Show, hai vòng", (out.message, ref.taps))
    n0, n1 = marks["shots0"], ref.shots
    for what in ("abort", "shot", "send"):
        wrong, cut, count = [], 0, 0
        for k in range(1, 90):
            nv = CoinGame(plan)
            st = {"n": 0, "dead": False}

            def hook(ev, x, nv=nv, st=st, k=k):
                if nv.err_at is None:
                    return
                if st["dead"] and what != "abort":
                    raise OSError("mất cổng")
                if ev == ("send" if what == "send" else "shot"):
                    st["n"] += 1
                    if st["n"] >= k:
                        st["dead"] = True
                        if what != "abort":
                            raise OSError("mất cổng")
            nv.hook = hook
            out, fl, gw, log, proofs = run(nv, abort=(lambda st=st: st["dead"]) if what == "abort" else None)
            if not st["dead"]:
                break
            count += 1
            won = fl.bought == 1
            if won:                                              # đứt SAU khi đã kết luận «đã mua» (chụp hoá đơn, đóng hộp): số gói đã mua phải còn
                if not (out.result in ("done", "review") and [i["qty_done"] for i in out.items] == [1] and safe(nv)):
                    wrong.append((k, out.result, out.message))
            else:
                cut += 1
                if not (out.result == "review" and fl.risky is True and out.message.startswith(REVIEW) and safe(nv) and proofs and proofs[-1]["said"] == jobflow.APPLE_SAID):
                    wrong.append((k, out.result, out.message, nv.taps))
        ok(not wrong and cut >= 5, "đứt kiểu «%s» ở từng thời điểm (%d chỗ, %d chỗ trước khi có kết luận)" % (what, count, cut), wrong[:3])
    print("    (lần gỡ mẫu: %d lần chụp)" % (n1 - n0))


def compare_tests():
    print("== So coin trước / sau ở MỌI lần mua thường: chỉ ghi + cảnh báo, không bao giờ đổi kết luận ==")
    flow = ["list:1,000", "sheet:Purchase", "pw:Password", "pw:Sign In", "apple:OK", "won:OK"]
    # Số ĐO Ở BẢN NỀN 6f83280 (chưa có phần so coin / gỡ lỗi) cho MỘT lần mua thường trên đúng máy giả này: 32 lần chụp, 68,9 giây, 24 lần gọi đọc chữ (23 ảnh phải đọc thật), 11 lệnh ra
    # board. Phần so coin chỉ được thêm ĐÚNG một lần gọi đọc trên ảnh vừa đọc (bộ đọc đã nhớ, không tốn giờ). Sửa số ở đây = lần mua của khách chậm đi / đổi thao tác: phải có lý do.
    SHOTS, SECS, READS, FRESH, CMDS = 32, 68.9, 24, 23, 11
    cost = lambda nv: (nv.shots, round(Clock.t, 3), nv.reads, nv.fresh, len(nv.cmds))
    base = CoinGame()
    out, fl, gw, log, proofs = run(base)
    ok(out.result == "done" and out.message == "Nạp đủ 1 gói · «1,000 Coins»: coin trước 30 → sau 1.030 (+1.000, khớp gói)" and base.taps == flow, "mua thường, đọc đủ → ghi «khớp gói»", (out.message, base.taps))
    ok(cost(base) == (SHOTS, SECS, READS + 1, FRESH, CMDS), "mua thường: số lần chụp / giây / lần đọc / lệnh đúng bằng bản nền 6f83280 (chỉ thêm 1 lần đọc ảnh đã nhớ)", cost(base))
    two = CoinGame()
    out, fl, gw, log, proofs = run(two, (dict(P1, qty=2),))
    ok(out.result == "done" and cost(two) == (2 * SHOTS, round(2 * SECS, 3), 2 * (READS + 1), 2 * FRESH, 2 * CMDS), "hai lượt liền nhau: cũng đúng gấp đôi bản nền", cost(two))
    for name, kw, plan, parts, warn in (
            ("không đọc được số nào", dict(corner=lambda n, g: None, arrow=lambda a, b: "???"), {}, None, False),
            ("đọc được trước, không đọc được sau", dict(corner=lambda n, g: fmt(n) if n == 30 else None, arrow=lambda a, b: "???"), {}, None, False),
            ("góc không đọc được, hộp «30 → 1,030» đọc được", dict(corner=lambda n, g: None), {}, ("30 → sau 1.030", "khớp gói"), False),
            ("mũi tên dính («301,030»), phóng to đọc được", dict(corner=lambda n, g: fmt(n) if n == 30 else None, arrow=lambda a, b: "301,030", zoom=["30->1,030"]), {}, ("30 → sau 1.030", "khớp gói"), False),
            ("cộng LỆCH (500)", {}, dict(add=500, pair=(30, 530)), ("CẢNH BÁO", "30 → sau 530", "LỆCH gói 1.000"), True),
            ("coin không đổi", {}, dict(add=0, pair=(30, 30)), ("CẢNH BÁO", "+0"), True),
            ("coin GIẢM", {}, dict(add=-10, pair=(30, 20)), ("CẢNH BÁO", "−10"), True),
            ("hộp ghi số cũ khác số ở góc, góc không đọc được lúc sau", dict(corner=lambda n, g: fmt(n) if n == 30 else None), dict(pair=(5, 1005)), ("coin 5 → 1.005", "đọc ra 30 — hai số trước không khớp nhau"), False),
            ("góc đọc nhầm «3» hai lần trước khi mua, hộp ghi 30 → 1,030", dict(corner=lambda n, g: "3" if n == 30 else fmt(n)), {}, ("coin 30 → 1.030", "đọc ra 3 — hai số trước không khớp nhau"), False),
            ("góc đọc nhầm «3», lúc sau góc không đọc được", dict(corner=lambda n, g: "3" if n == 30 else None), {}, ("coin 30 → 1.030", "đọc ra 3 — hai số trước không khớp nhau"), False),
            ("hộp của lần mua khác, số ở góc trước + sau đều nói thiếu", {}, dict(add=500, pair=(5, 1005)), ("CẢNH BÁO", "LỆCH gói 1.000"), True),
            ("số cũ không khớp mà hộp cũng cộng sai", dict(corner=lambda n, g: "3" if n == 30 else fmt(n)), dict(add=500, pair=(30, 530)), ("CẢNH BÁO", "LỆCH gói 1.000"), True)):
        nv = CoinGame([plan], **kw)
        out, fl, gw, log, proofs = run(nv)
        zoom = 2 if kw.get("zoom") else 0                          # (chỉ khi dòng «A → B» dính chữ: thêm hai lần đọc mảnh cắt nhỏ)
        ok(out.result == "done" and fl.bought == 1 and nv.taps == flow and cost(nv) == (SHOTS, SECS, READS + 1 + zoom, FRESH + zoom, CMDS) and out.message.startswith("Nạp đủ 1 gói")
           and not ("không khớp nhau" in out.message and ("LỆCH" in out.message or "khớp gói" in out.message))
           and (all(p in out.message for p in parts) if parts else out.message == "Nạp đủ 1 gói" and said(log, "không đọc được")) and any(k == "warn" and "CẢNH BÁO" in t for k, t in log) == warn,
           name + " → vẫn «đã mua», không chụp thêm / chậm thêm", (out.result, out.message, nv.taps, cost(nv), log[-4:]))
    # đường GỠ LỖI không được nới: số cũ ở góc khác số cũ trên hộp → vẫn đối soát
    nv = CoinGame([dict(err=True, credit=1)], corner=lambda n, g: "3" if n == 30 else fmt(n))
    out, fl, gw, log, proofs = run(nv)
    ok(review(out, fl, nv), "(gỡ lỗi) góc «3», hộp 30 → 1,030 → vẫn đối soát", (out.result, out.message))

    # mọi mẩu mới chen vào đường mua thường mà ném lỗi → vẫn «đã mua», đủ các cú bấm như cũ
    for part in ("_coin_int", "_coin_arrow", "_coin_old", "_coin_note", "_coin_package", "_rc_tail"):
        nv = CoinGame()
        out, fl, gw, log, proofs = run(nv, tweak=lambda fl: setattr(fl, part, lambda *a, **k: 1 / 0))
        ok(out.result == "done" and fl.bought == 1 and nv.taps == flow and [k for k, _d in gw.images] == ["store", "bill"], "%s ném lỗi giữa lần mua thường → vẫn «đã mua»" % part, (out.result, out.message, nv.taps))
    # ảnh
    out, fl, gw, log, proofs = run(CoinGame())
    kinds = dict(gw.images)
    bill = cv2.imdecode(np.frombuffer(kinds["bill"], np.uint8), 1)
    ok([k for k, _d in gw.images] == ["store", "bill"] and bill.shape == (750 + 60 + 26, 1334, 3) and cv2.imdecode(np.frombuffer(kinds["store"], np.uint8), 1).shape == (750, 1334, 3),
       "ảnh hoá đơn = dải số coin cũ + vạch + ảnh sau nguyên vẹn; không gửi thêm ảnh nào, ảnh «store» giữ nguyên", bill.shape)
    ok(len({k for k, _d in gw.images} - {"screenshot", "login", "game", "bill", "store", "error"}) == 0, "chỉ dùng loại ảnh web đã nhận")
    real = jobflow.cv2.imdecode
    for name, tw in (("giải mã ảnh hỏng", lambda fl: setattr(jobflow.cv2, "imdecode", lambda *a: None)), ("ghép ném lỗi", lambda fl: setattr(jobflow.cv2, "imdecode", lambda *a: 1 / 0))):
        try:
            out, fl, gw, log, proofs = run(CoinGame(), tweak=tw)
        finally:
            jobflow.cv2.imdecode = real
        img = cv2.imdecode(np.frombuffer(dict(gw.images).get("bill") or b"x", np.uint8), 1)
        img = np.zeros((1, 1, 3), np.uint8) if img is None else img
        ok(out.result == "done" and fl.bills == 1 and img.shape == (750, 1334, 3), "%s → gửi nguyên ảnh sau như trước giờ" % name, (out.message, img.shape))
    fl = jobflow.JobFlow(None, None, {"id": "J", "items": []}, {"rules": RULES}, {})
    after = cv2.imencode(".jpg", np.full((1334, 750, 3), 90, np.uint8))[1].tobytes()
    ok(fl._with_before(after) == after and fl._with_before(None) is None and fl._with_before(b"rac") == b"rac", "không có ảnh trước / không có ảnh / ảnh rác → trả đúng ảnh đưa vào")
    fl._before = np.full((750, 1334, 3), 200, np.uint8)
    got = cv2.imdecode(np.frombuffer(fl._with_before(after), np.uint8), 1)
    ok(got.shape[1] == 750 and got.shape[0] > 1334, "màn xoay chiều giữa hai ảnh → dải trước co theo bề ngang ảnh sau", got.shape)


def unit_tests():
    print("== Đọc số coin / tên gói / đoạn cuối kịch bản ==")
    F = jobflow.JobFlow
    fl = F(None, None, {"id": "J", "items": []}, {"rules": RULES}, {})
    L = lambda t, x, y, w, h: {"text": t, "x": x, "y": y, "w": w, "h": h}
    img, tall = np.zeros((750, 1334, 3), np.uint8), np.zeros((1334, 750, 3), np.uint8)
    head = L("Terms of Use", 433, 28, 170, 30)
    for t, want in (("30", 30), ("1,530", 1530), ("1.530", 1530), ("0", 0), ("12,345,678", 12345678), ("@ 1,530", None), ("|530", None), ("'530", None), ("(530", None), ("90530", None), ("1530", None), ("o30", None), ("1,53", None), ("01", None), ("1530k", None), (",530", None), ("", None)):
        ok(fl._coin_corner(img, [L(t, 112, 30, 66, 30), head]) == want, "số ở góc «%s» → %s" % (t, want), fl._coin_corner(img, [L(t, 112, 30, 66, 30), head]))
    ok(fl._coin_corner(img, [L("530", 125, 30, 50, 30), head]) is None, "mất chữ số ĐẦU (con trỏ che: «1,530» → «530», mép trái lệch) → không nhận")
    ok(fl._coin_corner(tall, [L("5,002", 63, 15, 50, 18), L("Terms of Use", 244, 17, 96, 18)]) == 5002 and fl._coin_corner(tall, [L("2", 48, 16, 11, 16), L("Terms of Use", 244, 17, 96, 18)]) == 2,
       "màn dọc: 5.002 và số một chữ số")
    ok(fl._coin_corner(img, [L("30", 112, 30, 66, 30)]) is None and fl._coin_corner(img, [L("30", 112, 30, 66, 30), L("7", 200, 30, 20, 30), head]) is None
       and fl._coin_corner(img, [L("30", 112, 300, 66, 30), L("Terms of Use", 433, 300, 170, 30)]) is None, "không có «Terms of Use» / hai số cùng hàng / không ở đầu trang → không nhận")
    title = L("Purchase Successful", 667, 259, 330, 40)
    for t, want in (("30>1,530", (30, 1530)), ("30 → 1,530", (30, 1530)), ("30->1,530", (30, 1530)), ("2-5,002", (2, 5002)), ("1,530 ＞ 2,530", (1530, 2530)), ("25,002", None), ("301,530", None), ("30>1,53", None),
                    ("01/02/2030 03:04 (UTC)", None), ("1,234 eFootball Coins", None), ("[Shop] > [eFootball Coins] > [Details].", None)):
        ok(fl._coin_arrow(img, [title, L(t, 665, 367, 150, 34)], zoom=False) == want, "dòng «%s» → %s" % (t, want), fl._coin_arrow(img, [title, L(t, 665, 367, 150, 34)], zoom=False))
    ok(fl._coin_arrow(img, [L("30>1,530", 665, 367, 150, 34)]) is None and fl._coin_arrow(img, [title, L("30>1,530", 300, 367, 150, 34)]) is None
       and fl._coin_arrow(img, [title, L("30>1,530", 665, 367, 150, 34), L("30>1,540", 665, 400, 150, 34)]) is None, "không có tiêu đề / dòng không ở giữa / hai dòng A → B → không nhận")
    for name, item, want in (("1000Coins(Paid937+Free63)", {}, 1000), ("1,000 Coins (Paid 937 + Free 63)", {}, 1000), ("1000C0ins(Paid937+Free63)", {}, 1000), ("1000Coins(Paid937+Free64)", {}, None),
                             ("1000Coins", {}, None), ("1000Coins", {"ocr_text": "1,000"}, 1000), ("1000Coins(Paid937+Free63)", {"ocr_text": "5,000"}, None), ("5000Coins", {"ocr_text": "1,000"}, None),
                             ("1000Coins(Paid937+Free63)", {"ocr_text": "Starter Set"}, 1000), ("Starter Set: Luis", {"ocr_text": "1,000"}, None), ("PaidCoins97 + Free3", {}, None), ("", {}, None), (None, {}, None)):
        ok(F._coin_package(name, item) == want, "tên gói %r (%s) → %s" % (name, item.get("ocr_text", ""), want), F._coin_package(name, item))

    def tail(nav):
        fl.steps = {"nav": nav}
        return fl._rc_tail()
    s, y, a, w = TAIL
    ok(tail(STEPS["nav"]) == {"shop": "Shop", "enter": "You can purchase", "ad": True}, "đoạn cuối của kịch bản mặc định → nhận ra", tail(STEPS["nav"]))
    ok(tail([{"type": "sleep", "seconds": 1}, s, y, w])["ad"] is False, "không có bước «Show Ad Rewards» → vẫn nhận, không bấm «Show»")
    for name, nav in (("rỗng", []), ("thiếu bước chờ", [s, y, a]), ("chờ chữ khác", [s, y, a, dict(w, text="Coins")]), ("thiếu «Shop»", [y, a, w]), ("«Shop» có cách viết khác", [dict(s, text="Shop|Buy"), y, a, w]),
                      ("vào bằng toạ độ", [s, {"type": "tap", "x": 1, "y": 1}, a, w]), ("«Shop» là bước mốc tiền", [dict(s, money=True), y, a, w]), ("«Shop» ghép giá", [dict(s, near="$1"), y, a, w]),
                      ("hộp quảng cáo bấm nút khác", [s, y, dict(a, tap="Don't Show"), w]), ("hộp quảng cáo không khớp nguyên dòng", [s, y, dict(a, exact=False), w]), ("có biến", [s, dict(y, text="{{package.name}}"), a, w]),
                      ("bước lạ chen giữa", [s, {"type": "sleep", "seconds": 1}, y, a, w]), ("bước hỏng dạng", [s, None, a, w])):
        ok(tail(nav) is None, "đoạn cuối %s → không gỡ" % name, tail(nav))


def main():
    only = sys.argv[1:]                              # (chạy riêng vài phần: tên hàm)
    for f in [globals()[n] for n in only] or (unit_tests, compare_tests, happy_tests, two_tests, words_tests, late_tests, drop_tests, next_tests, doubt_tests, gate_tests, unable_tests, confirmed_tests, gone_tests, cut_tests):
        f()
    print("\n%d đạt, %d hỏng" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
