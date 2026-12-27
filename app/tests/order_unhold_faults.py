#!/usr/bin/env python3
"""
order_unhold_faults.py — phần 53 của test_api_mode.py: máy ĐÃ DỪNG mà còn giữ đơn của khách (treo «kẹt sau đăng nhập» / đối soát) vẫn hỏi web nạp; web chốt đơn
xong thì máy tự dọn rồi nhận đơn tiếp (Runner.watch_once). Chạy riêng cho nhanh: `PYTHONUTF8=1 python app/tests/order_unhold_faults.py`.

Bảng: {treo, đối soát} × {người đã Dừng, máy tự dừng, đã mở lại app} × {web done, failed, gone, còn sống, mất mạng, 5xx, trả lời lạ} × {dọn sạch, dọn hỏng, hộp Apple
còn mở, board mất, sổ bị giữ / hỏng} + chen nhau với người bấm «Chạy lại» / «Đã kiểm tra xong» / «Xử lý tay» / «Dừng» / «Tạm dừng».
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [p for p in (os.path.dirname(HERE), HERE) if p not in sys.path]

import store
from gateway import Gateway, GatewayError
from io_faults import fail_read, fail_replace

USER = "khach@example.com"


def run(env, shop, rig, rigs):
    ok, wait_until, OLD, jobflow, stepexec = env["ok"], env["wait_until"], env["OLD_SHOP"], env["jobflow"], env["stepexec"]
    print("\n== 53. Máy đã DỪNG mà còn giữ đơn khách: vẫn hỏi web; web chốt xong thì tự dọn rồi nhận đơn tiếp ==")
    import fake_shop
    one, ends = [{"code": "coin_1050", "qty": 1}], ("done", "failed", "review")
    TW, TT = lambda t: {"type": "wait_text", "text": t, "timeout": 3}, lambda t: {"type": "tap_text", "text": t}
    NAV = [TT("Cửa hàng"), {"type": "wait_text", "text": "eFootball Coins", "timeout": 1}]
    EF = {"login": [{"type": "launch", "app": "efootball", "fresh": True}, TW("Nhấn để bắt đầu"), TT("Data Transfer"), TW("Konami ID"), TT("Đăng nhập"),
                    {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
          "nav": NAV, "finish": [dict(TT("Đóng|OK|Close"), optional=True), {"type": "home"}]}
    real_data, real_wait, real_poll, had, n = store.DATA_DIR, store.BUSY_WAIT, jobflow.JobFlow.HOLD_POLL, shop.features, [0]
    store.BUSY_WAIT, jobflow.JobFlow.HOLD_POLL, tmp0 = 0.002, 0.1, tempfile.mkdtemp(prefix="api-unhold-")
    if not OLD:
        shop.features = tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)
    import usbheal
    real_heal, usbheal.heal = usbheal.heal, lambda *a, **k: ("skipped", "")      # (thật thì DỪNG phần nhận iPhone dùng chung của máy tính đang chạy test)

    class Spy(Gateway):
        """Khách web ghi lại thứ tự lời gọi; `answer` (nếu đặt) trả lời thay web cho lời hỏi trạng thái job."""
        def __init__(self, *a):
            super().__init__(*a)
            self.ev, self.answer, self.result_down = [], None, False

        def claim(self, *a, **k):
            self.ev.append("xin")
            return super().claim(*a, **k)

        def job(self, *a, **k):
            self.ev.append("hỏi")
            if self.answer is not None:
                r = self.answer(lambda: super(Spy, self).job(*a, **k))
                if isinstance(r, Exception):
                    raise r
                return r
            return super().job(*a, **k)

        def result(self, *a, **k):
            if self.result_down:
                raise GatewayError(0, "network", "mất mạng (giả)")
            return super().result(*a, **k)

    class M:
        """Một máy giả + bộ chạy, dữ liệu riêng trên đĩa (sổ đơn, nhóm có kịch bản) — mở lại app = bộ chạy + sổ mới tinh trên cùng thư mục."""
        def __init__(self, tag="", ef=True, old=None):
            if old is None:
                n[0] += 1
                self.pool, self.dir, self.name = "game-h%d" % n[0], os.path.join(tmp0, "%02d" % n[0]), "m-%02d" % n[0]
                os.makedirs(self.dir)
                shop.add_game(self.pool, self.pool, env["RULES"], env["OTP_CFG"], packages=[env["COIN"]])
                self.g, self.ef, self.ref = env["FakeGame"]({USER: {"password": "PassA#1", "otp": None, "owned": set()}}, **({"transfer": True} if ef else {})), ef, "T-053%s-%d" % (tag, n[0])
            else:
                self.pool, self.dir, self.name, self.g, self.ef, self.ref = old.pool, old.dir, old.name, old.g, old.ef, old.ref
            store.DATA_DIR = self.dir
            self.r = r = rig(self.g, name=self.name, gateway_cls=Spy, pool=self.pool, local_steps=EF if self.ef else {"nav": NAV}, journal_dir=self.dir)
            if old is None:
                store.upsert_device(self.name, "UDID-" + self.name)
                store.save_group(dict(r.group, scripts=[json.loads(json.dumps(r.script))]))
            self.run, self.web, self.j, self.alerts = r.runner, r.client, r.journal, []
            self.run.NOT_READY_WAIT, self.run.WATCH_EVERY, self.run.WATCH_MAX, self.run.MANUAL_QUIET, self.run.MAX_FAULTS = 0.1, 0.0, 0.0, 0.0, 99
            self.run.alert = lambda ev, name, lines, photo=None: self.alerts.append((ev, " ".join(lines)))
            r.nav.e.udid = "UDID-" + self.name
            self.run.ident = lambda name: (next((d.get("udid") for d in store.get_devices() if d["name"] == name), None), None)
            r.nav.e.relaunch = self.relaunch
            self.relaunches, self.after_home = 0, None
            real = r.nav.h.send

            def send(cmd, *a, **kw):
                if cmd != "status":
                    self.web.ev.append("chạm")
                out = real(cmd, *a, **kw)
                if cmd == "combo gui h" and self.after_home:
                    self.g.screen = self.after_home              # hộp của Apple nằm đè lên màn hình chính
                return out
            r.nav.h.send = send
            self.opens, self.no_board, self.fails, self.run.OPEN_WAIT = 0, False, 99, 0.01       # (fails: mở máy hỏng chừng này lần rồi được)

            def session(name):
                self.opens += 1
                if self.no_board and self.fails > 0:
                    self.fails -= 1
                    raise RuntimeError("Không thấy board '%s' (bấm Quét board)" % name)
                return r.nav
            self.run._session = session

        def relaunch(self, app):
            self.relaunches += 1
            self.g.screen = "title" if self.ef else ("main" if self.g.user else "login")

        def reopen(self):
            self.off()
            return M(old=self)

        def off(self):
            self.run.stop_all(force=True)
            wait_until(lambda: not self.run.running_names(), 10)

        def order(self, tag="moi"):
            return shop.create_order("%s-%s" % (self.ref, tag), USER, "PassA#1", one, pool=self.pool)

        def hold(self):
            return self.run.hold_reason(self.name) or ""

        def said(self):
            return (self.run.status().get(self.name) or {}).get("status") or ""

        def entry(self):
            with self.j.lock, open(self.j.state_file, encoding="utf-8") as f:      # (giữ khoá sổ: máy đang chạy có thể đang thay tệp — Windows từ chối mở lúc đó)
                return json.load(f).get(self.name) or {}

        def tick(self, k=3):
            for _ in range(k):
                self.run.watch_once()
                time.sleep(0.02)

        def idle(self, t=20):
            return wait_until(lambda: not self.r.running(), t)

        def text(self):
            return self.r.text()[-500:]

    def make(kind, how="dừng", ef=True, tag=""):
        """Máy đang giữ đơn `kind` (treo / đối soát) và đã thôi chạy. how: «dừng» (người bấm Dừng) | «tự» (máy tự dừng) | «mở lại» (… rồi tắt, mở lại app)."""
        f = M(tag, ef)
        f.h = f.order("cu")
        f.g.behavior["shop_locked" if kind == "treo" else "freeze_on_buy"] = True
        f.r.start()
        if kind == "treo":
            assert wait_until(lambda: (f.r.status().get("login_hold") or {}).get("can_resume"), 40), f.r.text()
            f.r.stop()
        else:
            if how == "dừng":
                wait_until(lambda: f.g.screen == "frozen" or not f.r.running(), 30)
                f.run.stop_machine(f.name)
            assert f.idle(40) and shop.job(f.h)["status"] == "review", (shop.job(f.h)["status"], f.r.text())
        f.g.behavior.pop("shop_locked", None), f.g.behavior.pop("freeze_on_buy", None)
        f.g.screen = "main"                                      # (game trả lời lại; vẫn ở tài khoản của khách cũ)
        if how == "mở lại":
            h = f.h
            f = f.reopen()
            f.h = h
        f.start, f.bought = len(f.web.ev), len(f.g.purchases)
        return f

    def settle(f, kind, done=True):
        """Quản trị chốt đơn trên web."""
        if kind == "treo":
            assert (shop.admin_hold_done if done else shop.admin_hold_cancel)(f.h) is None
        else:
            shop.resolve(f.h, "done" if done else "manual")

    def ev(f):
        return f.web.ev[f.start:]

    KINDS, HOWS = (["đối soát"] if OLD else ["treo", "đối soát"]), ["dừng", "tự", "mở lại"]
    net = lambda code, err: lambda real: GatewayError(code, err, "giả")
    job = lambda **k: lambda real: dict(real(), hold=None, **k)
    # web CHƯA trả lời rõ «đơn đã chốt» (cho đúng lần chạy này) → giữ nguyên
    UNCLEAR = [("còn sống", None), ("mất mạng", net(0, "network")), ("5xx", net(503, "server_error")), ("trang HTML 403", net(403, "http_error")), ("sai khoá 401", net(401, "unauthorized")),
               ("chặn 429", net(429, "too_many")), ("gone 404", net(404, "job_not_found")), ("gone 403 bản tool khác", net(403, "job_other_install")), ("gone 409", net(409, "conflict")),
               ("200 rỗng", lambda real: {}), ("trạng thái lạ", job(status="abc")), ("requeued", job(status="requeued")), ("paused", job(status="paused")),
               ("done của ĐƠN KHÁC", job(status="done", id="987654")), ("failed của ĐƠN KHÁC", job(status="failed", id=987654)), ("done thiếu mã đơn", job(status="done", id=None)),
               ("danh sách", lambda real: [1, 2]), ("review", job(status="review")), ("running", job(status="running")), ("done của LẦN CHẠY KHÁC", job(status="done", run=7))]
    try:
        # ---------- web chưa chốt: không chạm iPhone, không xin đơn, giữ nguyên ----------
        for kind in KINDS:
            for how in HOWS:
                f = make(kind, how)
                f.order()                                        # (đơn khác đang chờ: máy không được nhận)
                before, bad = f.entry(), []
                for what, ans in UNCLEAR:
                    if kind == "đối soát" and what == "running":
                        continue
                    f.web.answer, k = ans, len(f.web.ev)
                    f.tick(2)
                    seen = f.web.ev[k:]
                    if not (seen == ["hỏi"] * 2 and not f.r.running() and f.hold() and f.entry() == before and f.g.user == USER):
                        bad.append((what, seen, f.r.running(), f.hold()[:80]))
                    if what == "mất mạng":
                        ok("chưa hỏi được web" in f.said(), "%s · %s: mất mạng → trạng thái nói đang thử hỏi lại web" % (kind, how), f.said())
                    if what == "còn sống":
                        ok("đang chờ web" in f.said(), "%s · %s: trạng thái nói đang chờ web chốt" % (kind, how), f.said())
                ok(not bad, "%s · %s: web chưa trả lời rõ «đã chốt» (%d kiểu) → 0 lần chạm iPhone, 0 lần xin đơn, vẫn giữ, sổ y nguyên" % (kind, how, len(UNCLEAR)), bad)
                f.off()
                shop.move_all_queued_to_manual()

        # ---------- web chốt: tự dọn rồi nhận đơn tiếp ----------
        for ef in (True, False):
            for kind in KINDS:
                for how in HOWS:
                    for done in (True, False):
                        tag = "%s · %s · %s · web %s" % ("eFootball" if ef else "kiểu cũ", kind, how, "done" if done else "failed")
                        f = make(kind, how, ef)
                        f.tick(2)
                        ok(set(ev(f)) == {"hỏi"} and not f.r.running(), "%s: (chưa chốt → chỉ hỏi)" % tag, ev(f)[:6])
                        f.web.answer = net(0, "network")
                        settle(f, kind, done)
                        f.tick(2)
                        ok("chạm" not in ev(f) and not f.r.running(), "%s: web chốt lúc máy mất mạng → chưa làm gì" % tag, ev(f)[:6])
                        f.web.answer = None
                        h2 = f.order()
                        f.tick(1)
                        j = shop.wait_job(h2, ends, 40)
                        seen = ev(f)
                        first = seen.index("chạm") if "chạm" in seen else -1
                        ok(j["status"] == "done" and len(f.g.purchases) == f.bought + 1 and f.r.running() and "xin" not in seen[:first] and "hỏi" in seen[:first],
                           "%s → tự dọn (trước khi xin đơn), làm trọn đơn kế, mua đúng 1 lần" % tag, (j["status"], j["message"], seen[:8], f.g.purchases, f.text()))
                        ok((f.relaunches >= 2 if ef else True) and not f.hold() and shop.job(f.h)["status"] == ("done" if done else "failed"),
                           "…%sđơn cũ giữ nguyên kết quả web đã chốt" % ("tắt / mở lại game; " if ef else ""), (f.relaunches, f.hold(), shop.job(f.h)["status"]))
                        f.r.stop()
                        ok(not f.hold() and not f.entry().get("web_wait"), "…dừng máy sau đó: không còn giữ gì", (f.hold(), f.entry()))
                        k = len(f.web.ev)
                        f.tick(3)
                        ok(f.web.ev[k:] == [] and not f.r.running(), "…bộ theo dõi không hỏi / không bật lại máy người đã dừng", f.web.ev[k:])
                        f.off()

        # ---------- dọn không được: đúng MỘT lần, chỉ người gỡ (bền qua mở lại app) ----------
        for kind in KINDS:
            for how, word in (("bước dọn hỏng", "bước kết thúc"), ("hộp Apple mở sẵn", "Apple"), ("hộp Apple hiện sau khi dọn", "Apple"), ("không đọc được màn hình sau khi dọn", "màn hình")):
                f = make(kind, "dừng", ef=how != "bước dọn hỏng")
                clicks = f.g.clicks
                if how == "bước dọn hỏng":
                    f.g.behavior["no_logout"] = True
                elif how == "hộp Apple mở sẵn":
                    f.g.screen = "store_ok"
                elif how == "hộp Apple hiện sau khi dọn":
                    f.after_home = "store_ok"
                else:
                    f.after_home, f.g.behavior["shot_fail_on"] = "spotlight", "spotlight"
                settle(f, kind)
                h2 = f.order()
                f.tick(1)
                f.idle()
                t1, opens = ev(f).count("chạm"), f.opens
                f.tick(4)
                f.idle()
                ok(f.hold() and word in f.hold() and "xin" not in ev(f) and not f.r.running() and shop.job(h2)["status"] == "queued" and len(f.g.purchases) == f.bought,
                   "%s: web chốt mà %s → máy GIỮ, nêu lý do, không xin đơn, không mua" % (kind, how), (f.hold(), ev(f)[:8], f.text()))
                ok(f.opens == opens and ev(f).count("chạm") == t1 and "người" in f.said(), "…không thử lại (chỉ người gỡ được)", (f.opens, opens, f.said()))
                if "Apple" in how:
                    ok(f.g.clicks == clicks and (t1 == 0 or "sau khi dọn" in how), "…không bấm hộp nào của Apple", (f.g.clicks - clicks, t1))
                f2 = f.reopen()
                f2.h, f2.start, f2.bought = f.h, 0, f.bought
                f2.tick(3)
                ok(f2.hold() and f2.opens == 0 and "chạm" not in f2.web.ev and "người" in f2.said(), "…mở lại app: vẫn chỉ người gỡ được", (f2.hold(), f2.web.ev, f2.said()))
                # người xử lý xong rồi bấm «Chạy lại» → làm tiếp như thường
                f2.after_home, f2.g.screen = None, "main"
                f2.g.behavior.pop("no_logout", None), f2.g.behavior.pop("shot_fail_on", None)
                ok(f2.r.start() is True and shop.wait_job(h2, ends, 40)["status"] == "done" and not f2.entry().get("human"), "…người xử lý xong, bấm «Chạy lại» → nhận đơn tiếp",
                   (shop.job(h2)["status"], f2.text()))
                f2.off()

        # ---------- máy chưa sẵn sàng ----------
        for kind in KINDS:
            # board / Bluetooth / chụp màn hỏng LÚC DỌN: không dọn nửa vời, chờ máy sẵn sàng lại rồi dọn
            for what in ("ble", "can_shot"):
                f = make(kind, "dừng")
                settle(f, kind)
                h2 = f.order()
                setattr(f.g, what, False)
                f.alerts.clear()
                f.tick(1)
                wait_until(lambda: "sẵn sàng" in f.said() and f.alerts, 15)
                ok("chạm" not in ev(f) and "xin" not in ev(f) and f.r.running() and "sẵn sàng" in f.said() and f.alerts, "%s: web chốt mà %s hỏng → chưa dọn, chưa xin đơn, có báo admin" % (kind, what),
                   (ev(f)[:6], f.said(), f.alerts[-1:]))
                setattr(f.g, what, True)
                ok(shop.wait_job(h2, ends, 40)["status"] == "done", "…máy sẵn sàng lại → dọn rồi nhận đơn", f.text())
                f.off()
            # không mở được máy: cổng COM bận thoáng qua → tự thử lại; hỏng liên tục → dừng, chỉ người
            f = make(kind, "dừng")
            settle(f, kind)
            f.no_board, f.fails = True, 2
            h2 = f.order()
            f.tick(1)
            ok(shop.wait_job(h2, ends, 40)["status"] == "done" and f.opens == 4 and not f.hold(), "%s: tự gỡ mà mở máy hỏng 2 lần rồi được → tự thử lại, dọn, nhận đơn (không thành «chỉ người gỡ»)" % kind,
               (f.opens, f.hold(), f.text()))
            f.off()
            f = make(kind, "dừng")
            settle(f, kind)
            f.no_board = True
            f.tick(1)
            f.idle()
            f.tick(4)
            ok(f.opens == 1 + f.run.OPEN_TRIES and f.hold() and "xin" not in ev(f) and "board" in f.said() and "người" in f.said(), "%s: board mất hẳn → thử OPEN_TRIES lần rồi dừng giữ, nêu lý do" % kind,
               (f.opens, f.said()))
            f.off()
            # người bấm «Dừng» / «Tạm dừng» giữa hai lần thử → không mở máy nữa
            f = make(kind, "dừng")
            settle(f, kind)
            f.no_board, f.run.OPEN_WAIT = True, 0.4
            f.tick(1)
            wait_until(lambda: f.opens == 2, 10)
            f.run.pause_machine(f.name)
            time.sleep(0.8)
            paused = f.opens
            f.r.stop()
            f.tick(3)
            ok(paused <= 3 and f.opens == paused and not f.r.running() and f.hold() and "chạm" not in ev(f), "%s: «Tạm dừng» rồi «Dừng» giữa các lần thử mở máy → thôi thử, máy giữ" % kind, (paused, f.opens, f.said()))
            f.off()
            # app chưa quét thấy board (vừa mở lại): cổng của app nói «chưa» → chờ, thấy board thì tự làm
            f = make(kind, "mở lại")
            settle(f, kind)
            real, gate = f.run.start_machine, ["không thấy board của máy"]
            f.run.launch = lambda name, g, sc, auto: (False, gate[0]) if gate[0] else (real(name, g, sc, auto=auto), None)
            h2 = f.order()
            f.tick(3)
            ok(f.opens == 0 and "không thấy board" in f.said() and "chạm" not in ev(f), "%s: web chốt, chưa thấy board → chưa bật máy, nói rõ đang chờ gì" % kind, (f.opens, f.said()))
            gate[0] = None
            f.tick(1)
            ok(shop.wait_job(h2, ends, 40)["status"] == "done", "…thấy board lại → tự dọn rồi nhận đơn", f.text())
            f.off()

        # ---------- sổ đơn ----------
        for kind in KINDS:
            f = make(kind, "mở lại")
            settle(f, kind)
            with fail_read(f.j.state_file):
                f.tick(3)
                ok(ev(f) == [] and f.hold() and not f.r.running(), "%s: sổ đơn bị giữ → không hỏi, không bật máy" % kind, (ev(f), f.hold()))
            with fail_replace(f.j.state_file):
                f.tick(1)
                f.idle()
                ok("xin" not in ev(f) and f.hold() and not f.r.running(), "…dọn xong mà không ghi được sổ → máy giữ, chưa nhận đơn", (ev(f)[-4:], f.hold()))
            f.off()
            f = make(kind, "dừng")
            settle(f, kind)
            with open(f.j.state_file, "rb") as fh:
                raw = fh.read()
            with open(f.j.state_file, "wb") as fh:
                fh.write(raw[:-9])
            f.tick(3)
            ok(ev(f) == [] and f.hold() and not f.r.running() and not [x for x in os.listdir(f.dir) if ".corrupt-" in x], "%s: sổ đơn HỎNG → không tự gỡ, không cất sổ" % kind, (ev(f), f.hold()))
            f.off()
            # sổ do máy khác cất đi: máy này «chưa rõ»
            f = make(kind, "mở lại")
            settle(f, kind)
            with open(f.j.state_file, "wb") as fh:
                fh.write(raw[:-9])
            f.j.settle_corrupt("may-khac")
            f.tick(3)
            ok(ev(f) == [] and "CHƯA RÕ" in f.hold() and not f.r.running(), "%s: máy «chưa rõ» → chỉ người gỡ" % kind, (ev(f), f.hold()))
            f.off()

        # ---------- đối soát chưa gửi được tới web ----------
        f = M("chua-gui")
        f.h = f.order("cu")
        f.g.behavior["freeze_on_buy"] = True
        f.web.result_down = True
        f.r.start()
        assert f.idle(40), f.r.text()
        f.start, f.bought = len(f.web.ev), len(f.g.purchases)
        f.web.answer = job(status="done")                        # (web nói «done» mà chưa hề nhận lời đối soát của tool)
        f.tick(3)
        ok(f.entry().get("delivered") is False and "hỏi" not in ev(f) and "chạm" not in ev(f) and not f.r.running() and "chưa gửi" in f.said(),
           "kết quả đối soát CHƯA tới web → chưa coi là «web đã chốt»: gửi lại trước, chưa hỏi, chưa chạm máy", (ev(f), f.said()))
        f.web.result_down, f.web.answer = False, None
        f.tick(1)
        ok(shop.job(f.h)["status"] == "review" and f.entry().get("delivered") is True and not f.r.running(), "…có mạng lại → bộ theo dõi gửi nốt lời đối soát, vẫn chờ web chốt", f.entry())
        f.g.behavior.pop("freeze_on_buy")
        f.g.screen = "main"
        shop.resolve(f.h, "done")
        h2 = f.order()
        f.tick(1)
        ok(shop.wait_job(h2, ends, 40)["status"] == "done", "…web chốt → tự nhận đơn tiếp", f.text())
        f.off()

        # …web TỪ CHỐI lời đối soát (quản trị chốt khi chưa hề nghe máy có thể đã mua) → chỉ người gỡ; cả khi bộ theo dõi gửi lại lẫn khi chính luồng máy gửi
        for late in (True, False):
            f = M("tu-choi")
            f.h = f.order("cu")
            f.g.behavior["freeze_on_buy"], f.web.result_down = True, late

            def close(_f=f):
                with shop.lock:
                    shop._job_of(int(_f.h)).update(status="done", stage="done", resolved_by="admin")
            real_result = f.web.result
            if not late:
                f.web.result = lambda *a, **k: (close(), real_result(*a, **k))[1]
            f.r.start()
            assert f.idle(40), f.r.text()
            f.start, f.bought, f.web.result_down = len(f.web.ev), len(f.g.purchases), False
            if late:
                close()
            f.alerts.clear()
            f.tick(4)
            ok(f.hold() and not f.r.running() and "chạm" not in ev(f) and "xin" not in ev(f) and "không nhận lời" in f.said() and (f.alerts or not late),
               "web từ chối lời đối soát (%s) → không tự gỡ, chỉ người, nói vì sao" % ("bộ theo dõi gửi lại" if late else "luồng máy gửi"), (f.hold(), f.said(), ev(f)[:4]))
            f.off()
        # app tắt giữa lúc đang tự dọn → mở lại không dọn lần nữa
        f = make(KINDS[-1], "dừng")
        settle(f, KINDS[-1])
        inside, go = threading.Event(), threading.Event()
        f.run._clean_held = lambda *a, **k: (inside.set(), go.wait(20), "x")[2]
        f.tick(1)
        ok(inside.wait(20), "(máy đang tự dọn)")
        with open(f.j.state_file, "rb") as fh:
            raw = fh.read()
        go.set()
        f.idle()
        with open(f.j.state_file, "wb") as fh:                   # (như app bị tắt ngang đúng lúc đó)
            fh.write(raw)
        f2 = f.reopen()
        f2.tick(3)
        ok(f2.opens == 0 and f2.hold() and f2.web.ev == [] and "tự dọn" in f2.said(), "app tắt giữa lúc tự dọn → mở lại: chỉ người gỡ, không dọn lần nữa", (f2.opens, f2.said()))
        f2.off()

        # ---------- lỗi của máy: Apple ID không trả được tiền ----------
        for kind in KINDS:
            f = make(kind, "mở lại")
            e = f.entry()
            rec = dict(e["hold"] if kind == "treo" else e["web_wait"], halt="Apple ID của máy không trả được (giả)")
            f.j.set(f.name, **{"hold" if kind == "treo" else "web_wait": rec})
            settle(f, kind)
            f.order()
            f.tick(1)
            f.idle()
            f.tick(3)
            ok("Apple ID" in f.hold() and "xin" not in ev(f) and "chạm" in ev(f) and f.opens == 1, "%s vì Apple ID không trả được tiền: web chốt → dọn rồi DỪNG, không nhận đơn" % kind, (f.hold(), ev(f)[-4:]))
            f.off()

        # ---------- chen nhau với người vận hành ----------
        for kind in KINDS:
            # «Chạy lại» đúng lúc tự gỡ: chỉ MỘT luồng chạy
            f = make(kind, "dừng")
            settle(f, kind)
            real, got = f.run.start_machine, []
            gid = store.get_group("g-test")

            def both(name, g, sc, auto):
                ts = [threading.Thread(target=lambda: got.append(real(name, g, sc, auto=auto))), threading.Thread(target=lambda: got.append(real(name, f.r.group, f.r.script)))]
                [t.start() for t in ts], [t.join() for t in ts]
                return True, None
            f.run.launch = both
            h2 = f.order()
            f.tick(1)
            j = shop.wait_job(h2, ends, 40)
            ok(sorted(got) == [False, True] and j["status"] == "done" and len(f.g.purchases) == f.bought + 1, "%s: người bấm «Chạy lại» đúng lúc tự gỡ → đúng một luồng chạy, mua 1 lần" % kind, (got, j["status"]))
            f.off()
            # người «Dừng» lúc máy đang tự gỡ → thôi, không tự bật lại
            f = make(kind, "dừng")
            settle(f, kind)
            f.g.ble = False
            f.tick(1)
            wait_until(lambda: "sẵn sàng" in f.said(), 5)
            f.r.stop()
            opens = f.opens
            f.g.ble = True
            f.tick(4)
            ok(not f.r.running() and f.opens == opens and f.hold() and "chạm" not in ev(f) and "Dừng" in f.said(), "%s: người bấm «Dừng» lúc máy đang tự gỡ → máy giữ, không tự bật lại nữa" % kind, (f.opens, opens, f.said()))
            f.off()
            # «Tạm dừng» → không bật; «Tiếp tục» → tự gỡ
            f = make(kind, "dừng")
            f.run.pause_machine(f.name)
            settle(f, kind)
            f.tick(3)
            ok(not f.r.running() and f.opens == 1 and "Tạm dừng" in f.said(), "%s: máy đang «Tạm dừng» → chưa tự bật, nói vì sao" % kind, f.said())
            f.run.resume_machine(f.name)
            f.tick(1)
            ok(wait_until(lambda: "xin" in ev(f), 20), "…bấm «Tiếp tục» → tự gỡ", f.text())
            f.off()
            # web đổi lời giữa hai lần hỏi (bộ theo dõi nghe «done», máy vừa bật hỏi lại thì chưa) → không chạm iPhone
            for back in ("requeued", "review"):
                f, said = make(kind, "dừng"), []
                f.web.answer = lambda real, _b=back, _s=said: dict(real(), hold=None, status="done" if not _s.append(1) and len(_s) == 1 else _b)
                f.order()
                f.tick(1)
                f.idle()
                f.tick(2)
                ok(len(said) >= 2 and "chạm" not in ev(f) and "xin" not in ev(f) and f.hold() and not f.r.running() and f.opens == 2, "%s: web vừa nói «done», hỏi lại là «%s» → chưa dọn gì, vẫn giữ" % (kind, back),
                   (len(said), ev(f)[:6], f.hold()))
                f.off()
        # dọn xong rồi mới dừng vì lý do khác → không quay về lời giữ cũ (không còn ai theo dõi)
        f = make(KINDS[-1], "dừng")
        settle(f, KINDS[-1])
        f.run._ensure_logged_out = lambda *a, **k: (f.run.stop_machine(f.name), "out")[1]
        f.tick(1)
        f.idle()
        ok(not f.hold() and "xin" not in ev(f), "dọn xong, người bấm Dừng trước khi nhận đơn → máy nghỉ, không còn lời giữ cũ", f.hold())
        f.off()
        # «Đã kiểm tra xong» (chỉ đối soát): người đã nhận máy → không tự bật, kể cả khi lời xác nhận tới đúng lúc bộ theo dõi vừa nhận «web đã chốt»
        for when in ("trước", "đúng lúc"):
            f = make("đối soát", "dừng")
            settle(f, "đối soát")
            real, acked = f.run.start_machine, []
            if when == "trước":
                acked.append(f.run.ack_hold(f.name))
            else:
                f.run.launch = lambda name, g, sc, auto: (acked.append(f.run.ack_hold(name)), (real(name, g, sc, auto=auto), None))[1]
            f.tick(3)
            ok(acked == [True] and not f.r.running() and f.opens == 1 and not f.hold(), "«Đã kiểm tra xong» %s lúc tự gỡ → máy tự do, không tự bật" % when, (acked, f.opens, f.hold()))
            f = f.reopen()
            f.tick(2)
            ok(not f.hold() and not f.r.running() and f.web.ev == [], "…bền qua mở lại app", (f.hold(), f.web.ev))
            f.off()
        f = make("đối soát", "mở lại")
        with fail_replace(f.j.state_file):
            got = f.run.ack_hold(f.name)
        ok(got is False and f.hold(), "«Đã kiểm tra xong» mà không ghi được xuống đĩa → chưa gỡ", (got, f.hold()))
        normal = {"id": "s-thuong", "name": "Thường", "mode": "once", "steps": [{"type": "home"}]}
        ok(f.run.start_machine(f.name, f.r.group, normal) is False and f.run.start_machine(f.name, {"id": "khac"}, f.r.script) is False and f.name in [c["name"] for c in f.run.customers()],
           "đối soát, mở lại app: máy vẫn GIỮ — kịch bản thường / nhóm khác không chạy đè", f.hold())
        ok(f.run.ack_hold(f.name) is True and not f.hold() and f.run.start_machine(f.name, f.r.group, normal) is True, "…ghi được → gỡ, chạy việc khác được", f.hold())
        f.off()

        if not OLD:
            # «Xử lý tay» đang làm / vừa làm → chưa bật
            f = make("treo", "dừng")
            f.run.MANUAL_QUIET = 0.5
            settle(f, "treo")
            done, why = f.run.manual_begin(f.name)
            f.tick(3)
            ok(done and not f.r.running() and f.opens == 1 and "Xử lý tay" in f.said(), "đang «Xử lý tay» → chưa tự bật, nói vì sao", (why, f.said()))
            done()
            f.tick(2)
            ok(not f.r.running(), "…vừa làm xong một thao tác (giữa hai cú bấm) → còn chờ", f.said())
            time.sleep(0.6)
            f.tick(1)
            ok(wait_until(lambda: "xin" in ev(f), 20), "…yên một lúc → tự gỡ", f.text())
            no, why = f.run.manual_begin(f.name)
            ok(no is None, "máy đang tự gỡ / đã nhận đơn → «Xử lý tay» bị từ chối", why)
            f.off()
            # đơn treo kết thúc trong lúc máy ĐANG chạy vòng chờ: hộp Apple còn mở → không bấm, dừng giữ
            f = M("song")
            f.h = f.order("cu")
            f.g.behavior["shop_locked"] = True
            f.r.start()
            wait_until(lambda: (f.r.status().get("login_hold") or {}).get("can_resume"), 40)
            f.g.screen, clicks, f.start = "store_ok", f.g.clicks, len(f.web.ev)
            h2 = f.order()
            shop.admin_hold_done(f.h)
            f.idle()
            ok("Apple" in f.hold() and f.g.clicks == clicks and "chạm" not in ev(f) and "xin" not in ev(f), "máy đang chờ lệnh, web chốt mà hộp Apple còn mở → không bấm gì, dừng giữ", (f.hold(), ev(f)[-3:]))
            f.off()
            shop.move_all_queued_to_manual()

        # ---------- nhóm / kịch bản không còn; lỗi bất ngờ; bản web dev; luồng thật ----------
        for kind in KINDS:
            f = make(kind, "mở lại")
            settle(f, kind)
            g0 = store.get_group("g-test")
            store.save_group(dict(g0, scripts=[]))
            f.tick(3)
            ok(not f.r.running() and "kịch bản" in f.said() and f.hold(), "%s: kịch bản đã giữ đơn không còn → không tự bật, nói vì sao" % kind, f.said())
            store.save_group(g0)
            f.run.allow_api, k = False, len(f.web.ev)
            f.tick(2)
            ok(len(f.web.ev) == k and not f.r.running(), "…tiến trình không được nhận đơn (web dev) → không hỏi, không bật")
            f.run.allow_api = True
            f.off()
            # tên máy nay trỏ sang iPhone khác / máy không còn trong danh sách (đổi tên, xoá mà bộ nhớ còn tên cũ) → không bật
            f = make(kind, "dừng")
            settle(f, kind)
            store.upsert_device(f.name, "UDID-khac")
            f.tick(3)
            ok(f.opens == 1 and not f.r.running() and "không khớp" in f.said() and f.hold(), "%s: tên máy đã gán sang iPhone khác → không tự bật, nói vì sao" % kind, (f.opens, f.said()))
            with open(os.path.join(f.dir, "devices.json"), "w", encoding="utf-8") as fh:
                fh.write("[]")
            k = len(f.web.ev)
            f.tick(3)
            ok(f.web.ev[k:] == [] and f.opens == 1 and not f.r.running(), "…máy không còn trong danh sách («máy ma») → không hỏi, không bật", f.web.ev[k:])
            store.upsert_device(f.name, "UDID-" + f.name)
            f.tick(1)
            ok(wait_until(lambda: "xin" in ev(f), 20), "…gán lại đúng iPhone → tự gỡ", f.text())
            f.off()
            f = make(kind, "dừng")
            settle(f, kind)
            f.run._held_check =lambda *a, **k: (_ for _ in ()).throw(RuntimeError("lỗi giả"))
            f.tick(1)
            f.idle()
            f.tick(4)
            ok(f.opens == 2 and "lỗi không mong đợi" in f.hold() and "xin" not in ev(f), "%s: lỗi bất ngờ khi tự gỡ → dừng giữ, không thử lại" % kind, (f.opens, f.hold()))
            f.off()
            f = make(kind, "dừng")
            f.run.WATCH_TICK = 0.05
            f.run.start_watch()
            f.run.start_watch()
            time.sleep(0.4)
            ok(ev(f).count("hỏi") >= 2 and set(ev(f)) == {"hỏi"}, "%s: luồng theo dõi thật hỏi đều đặn" % kind, ev(f)[:5])
            settle(f, kind)
            h2 = f.order()
            ok(shop.wait_job(h2, ends, 40)["status"] == "done" and [t.name for t in threading.enumerate()].count("order-watch") == 1, "…web chốt → tự nhận đơn tiếp, chỉ một luồng theo dõi", f.text())
            f.run.stop_watch()
            f.off()
        # nhịp hỏi: đều WATCH_EVERY, lỗi thì thưa dần tới WATCH_MAX
        f = make(KINDS[-1], "mở lại")
        f.run.WATCH_EVERY, f.run.WATCH_MAX, f.web.answer, at = 10.0, 60.0, net(0, "network"), []
        for t in range(0, 300):
            k = len(f.web.ev)
            f.run.watch_once(now=1000.0 + t)
            at += [t] if len(f.web.ev) > k else []
        ok(at[:5] == [0, 10, 30, 70, 130], "mất mạng: hỏi thưa dần 10 → 20 → 40 → 60 giây", at)
        f.off()

        # ---------- giao diện / dòng lệnh / nhịp báo web + hộp thoại Apple nhận đúng ----------
        gates(env, M, make, settle, ev, KINDS, shop)
        apple_box_table(env)
        lasting(env, M, make, settle, ev, KINDS, shop)
        paid_but_failed(env, make, settle, ev, KINDS, shop)
        cut_while_buying(env, M, settle, ev, shop)
        way_out(env, make, settle, ev, KINDS, shop)
        small_parts(env, make, settle, ev, KINDS, shop)
        proof_on_disk(env, M, shop)
        owed_results(env, M, make, ev, shop)
        two_apps(env, M, shop)
        viewer_and_lock(env, M, make, settle, ev, KINDS, shop)
        key_refused(env, M, make, ev, shop)
        other_job(env, M, make, settle, ev, KINDS, shop)
        opening(env, M, make, settle, ev, KINDS, shop)
    finally:
        for x in rigs:
            x.runner.stop_all(force=True)
            x.journal.disown()
        shop.features = had
        shop.move_all_queued_to_manual()
        time.sleep(0.2)
        shutil.rmtree(tmp0, ignore_errors=True)
        store.DATA_DIR, store.BUSY_WAIT, jobflow.JobFlow.HOLD_POLL, usbheal.heal = real_data, real_wait, real_poll, real_heal


def gates(env, M, make, settle, ev, KINDS, shop):
    """Qua app thật (gui): cùng cổng với nút bấm; trạng thái nói đúng; «Dừng» cắt được thao tác tay đang treo máy."""
    ok, wait_until = env["ok"], env["wait_until"]
    if "webview" not in sys.modules:
        sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
    import control, gui, presence
    keep = {k: getattr(gui, k) for k in ("RUNNER", "CLAIMS", "MGR", "WEBDEV", "_ios_udids", "_driver_job")}

    def attach(f):
        gui.RUNNER, gui.WEBDEV, gui._ios_udids, gui._driver_job = f.run, None, lambda *a: set(), lambda: None
        gui.MGR = gui.Manager()
        gui.MGR.board_map[f.name] = "COM-GIA"
        gui.MGR.sessions[f.name] = f.r.nav
        gui.CLAIMS = control.Claims(running=f.run.is_running)
        f.run.launch = gui._auto_launch
        api = gui.Api()
        return api, control.Control(control.AppHost(gui.MGR, f.run, api, gui.CLAIMS))
    try:
        for kind in KINDS:
            f = make(kind, "mở lại")
            api, ctl = attach(f)
            f.tick(1)
            fact = next(d for d in gui._presence_facts()[0] if d["name"] == f.name)
            st, said = presence.device_status(fact), ctl.farm_status().content[0]["text"]
            ok(st[0] == presence.HOLD and "chờ web" in st[1] and len(st[1]) <= 200 and "@" not in st[1], "%s: nhịp báo web nói máy giữ + đang chờ web chốt" % kind, st)
            ok("ON HOLD" in said and "đang chờ web" in said and f.dir not in said, "…farm status cũng nói vậy", said[:300])
            ok(api._held_what(store.get_group("g-test"), [f.name], f.r.script["id"]) == {}, "…nút «Chạy lại» đúng kịch bản vẫn bấm được sau khi mở lại app")
            settle(f, kind)
            gui.CLAIMS.acquire(f.name, "ui", held_order=True)
            f.tick(2)
            ok(not f.r.running() and "điều khiển tay" in f.said(), "…máy đang có người / AI dùng → chưa bật, nói vì sao", f.said())
            gui.CLAIMS.release(f.name, "ui")
            port, gui.MGR.board_map = gui.MGR.board_map, {}
            f.tick(1)
            ok(not f.r.running() and "board" in f.said(), "…chưa quét thấy board → chưa bật", f.said())
            gui.MGR.board_map = port
            gui.MGR.scan_idle.clear()
            f.tick(1)
            ok(not f.r.running(), "…đang quét board → chưa bật", f.said())
            gui.MGR.scan_idle.set()
            f.tick(1)
            ok(wait_until(lambda: "xin" in ev(f), 20), "…hết vướng → tự gỡ, nhận đơn", f.text())
            f.off()

        if "treo" in KINDS:
            # sự cố 26-12: bấm «Dừng» lúc một cú vuốt tay đang kẹt (Bluetooth rớt) → luồng máy phải thoát trong vài giây, không phải 9 phút
            f = M("vuot")
            f.h = f.order("cu")
            f.g.behavior["shop_locked"] = True
            f.r.start()
            wait_until(lambda: (f.r.status().get("login_hold") or {}).get("can_resume"), 40)
            api, _ = attach(f)
            inside, cut = threading.Event(), []

            def swipe(*a):
                inside.set()
                cut.append(wait_until(lambda: f.r.nav.cancel(), 8))
                return False
            f.r.nav.swipe = swipe
            act = {"type": "swipe", "x1": 5, "y1": 60, "x2": 5, "y2": 20}
            t = threading.Thread(target=lambda: cut.append(api.machine_manual(f.name, act)))
            t.start()
            inside.wait(10)
            t0 = time.time()
            f.r.stop()
            t.join(10)
            ok(cut[:1] == [True] and time.time() - t0 < 4 and not f.r.running() and getattr(f.r.nav, "cancel", None) is None, "bấm «Dừng» lúc thao tác tay đang dở → thao tác bị cắt, luồng máy thoát ngay", (cut, time.time() - t0))
            ok("giây" in f.r.text().split("Thao tác tay (đơn đang treo): vuốt")[-1][:60], "…nhật ký ghi thao tác tay hỏng sau bao nhiêu giây", f.r.text()[-200:])
            f.g.ble = False
            n0 = len(cut)
            res = api.machine_manual(f.name, act)
            ok(res["ok"] is False and "Bluetooth" in res["error"] and len(cut) == n0, "Bluetooth không nối → thao tác tay bị từ chối ngay, không kẹt", res)
            f.g.ble = True
            f.off()
    finally:
        for k, v in keep.items():
            setattr(gui, k, v)


def apple_box_table(env):
    """jobflow.apple_box: nhận hộp của Apple / App Store trên màn hình — chỉ nhìn."""
    ok, jobflow = env["ok"], env["jobflow"]
    import numpy as np
    dark, light = np.zeros((1334, 750, 3), np.uint8), np.full((1334, 750, 3), 255, np.uint8)
    steps = {"purchase": [{"type": "tap_text", "text": "Purchase", "sheet": "App Store"}, {"type": "tap_if", "cases": [{"text": "You're all set|Bạn Đã Hoàn Tất", "tap": "OK", "shot": "store"}]}]}

    def look(lines, img=dark, st=steps, home=False):
        ls = [{"text": t, "x": 100, "y": 100 + 60 * i, "w": 200, "h": 30} for i, t in enumerate(lines or [])]
        e = types.SimpleNamespace(screenshot=lambda: (_ for _ in ()).throw(RuntimeError("x")) if lines is None else img, text_lines=lambda im=None: ls)
        return jobflow.apple_box(types.SimpleNamespace(e=e), st, home=home)
    home = ["Settings", "App Store", "iTunes Store", "Apple TV", "Safari", "eFootball", "Photos", "10:05"]
    ok(not look(home, home=True) and not look(["Cài đặt", "App Store", "Ảnh", "Mua hàng", "Ví", "Sức khoẻ"], home=True), "màn hình chính sạch (vừa về đó) → sạch")
    ok(all(look(home + [b], home=True) and not look(home + [b]) for b in ("OK", "Cancel", "Huỷ", "Tiếp tục", "Close")), "trên màn hình chính còn nút của một hộp thoại (hộp không đọc ra chữ nào khác) → chưa sạch")
    ok(not look(home) and not look(home, light), "màn hình chính (có biểu tượng «App Store», nền tối / nền trắng) → không phải hộp Apple", (look(home), look(home, light)))
    game = [["eFootball Coins", "800", "Paid:477", "Free:323", "590", "Remaining: 1", "You can purchase eFootball Coins", "Payment Services Act", "Close"], ["Offers In-App Purchases", "Purchase History", "Select a payment method"],
            ["eFootballコイン", "購入", "購入履歴", "請求"], ["KONAMI ID", "Email", "Password", "Login", "Cancel"], ["Data Transfer", "Data Transferred", "To Title Screen"], ["Show Ad Rewards?", "Don't Show", "Show"]]
    ok(not [x for x in game if look(x)], "cửa hàng / đăng nhập / hộp của game (có chữ mua, thanh toán, 購入) → không nhận nhầm là hộp Apple", [x for x in game if look(x)])
    ok(not look(["Konami Digital Entertainment", "User ID: ABCD-123-456-789"]) and not look(["Purchase Successful", "eFootball Coins were added", "OK"]), "màn hình của game → không phải hộp Apple")
    bad = [w for w, ls, im in (("mua xong (tiếng Anh)", ["You're all set.", "Your purchase was successful.", "OK"], dark), ("mua xong (tiếng Việt)", ["Bạn Đã Hoàn Tất", "OK"], dark),
                              ("hộp mật khẩu", ["Sign in with Apple ID", "Password", "Cancel", "Sign In"], dark), ("mật khẩu, hụt tiêu đề", ["Password", "Cancel", "Sign In"], dark),
                              ("bảng mua", ["App Store", "800 Coins", "¥590", "Purchase"], light), ("bảng mua đọc hụt nút", ["App Store", "800 Coins", "$4.29", "Account: x", "abc"], light),
                              ("hết tiền", ["Insufficient Remaining Store Credit", "Continue", "Cancel"], dark), ("luôn hỏi mật khẩu", ["Require password for additional purchases?", "Always Require"], dark),
                              ("mua không xong", ["Your purchase could not be completed.", "For assistance, contact iTunes Support.", "OK"], dark),
                              ("đòi đăng nhập", ["Apple ID Sign In Requested", "Don't Allow", "Allow"], dark), ("đòi đăng nhập, nháy cong, hụt tiêu đề", ["Don’t Allow", "Allow"], dark),
                              ("đòi đăng nhập, mất dấu nháy", ["Dont Allow"], dark), ("đòi đăng nhập (Việt)", ["Yêu cầu Đăng nhập ID Apple", "Không Cho Phép", "Cho Phép"], dark),
                              ("đòi đăng nhập (Việt), hụt tiêu đề", ["Không Cho Phép", "Cho Phép"], dark), ("Sign-In Required", ["Sign-In Required", "Tap Continue and sign in", "Cancel", "Continue"], dark),
                              ("Face ID", ["Face ID", "Double Click to Pay"], dark), ("Touch ID", ["Touch ID for “App Store”", "Cancel"], dark), ("xác nhận mua", ["Confirm Your In-App Purchase", "Cancel", "Buy"], dark),
                              ("xác nhận mua (Việt)", ["Xác nhận Giao dịch mua trong ứng dụng", "Bạn có muốn mua 800 Coins với giá 119.000đ?", "Huỷ", "Mua"], dark),
                              ("mua không xong (Việt)", ["Không thể hoàn tất giao dịch mua của bạn", "OK"], dark), ("hết tiền (Việt)", ["Cần có thông tin thanh toán", "Huỷ", "Tiếp tục"], dark),
                              ("mua lại gói đã mua", ["You've already purchased this In-App Purchase", "OK"], dark), ("đổi điều khoản", ["Apple Media Services Terms and Conditions have changed"], dark),
                              # tiếng Nhật: chữ hộp ĐỌC ĐƯỢC trên Windows (đo bằng bộ đọc thật: chỉ còn phần Latin) / trên macOS (đọc được chữ Hán)
                              ("mật khẩu (Nhật, Windows)", ["Apple IDT+1>1>", "77-F", "ft>tL"], dark), ("tài khoản mới (Nhật, Windows)", ["Apple Accountl=+1>1>", "41>1y"], dark), ("Touch ID (Nhật, Windows)", ["Touch ID", "+t>tL"], dark),
                              ("xác nhận mua (Nhật, macOS)", ["App内課金の確認", "キャンセル", "購入する"], dark), ("hết tiền (Nhật, macOS)", ["お支払い情報が必要です", "続ける"], dark), ("đòi đăng nhập (Nhật, macOS)", ["許可しない", "許可"], dark),
                              ("tấm sáng, không đọc ra chữ", [], light),("không chụp được", None, dark)) if not look(ls, im)]
    ok(not bad, "mọi hộp của Apple / App Store (và màn hình không đọc được) → nhận ra", bad)
    ok(look(["You're all set."], st={}) != "", "kịch bản không khai hộp Apple → vẫn nhận ra")


ENDS = ("done", "failed", "review")
NORMAL = {"id": "s-thuong", "name": "Thường", "mode": "once", "steps": [{"type": "home"}]}


def lasting(env, M, make, settle, ev, KINDS, shop):
    """Dấu giữ phải BỀN ở mọi đường dọn: luồng còn sống, «Chạy lại», web giao đơn mới giữa chừng — app tắt lúc nào thì mở lại máy vẫn giữ tới khi đã dọn sạch."""
    ok, wait_until, jobflow = env["ok"], env["wait_until"], env["jobflow"]

    def still_held(f, why, word=""):
        """Mở lại app: vẫn giữ, kịch bản thường không chạy đè, bộ theo dõi không chạm máy; người xử lý xong bấm «Chạy lại» → nhận đơn tiếp."""
        f2 = f.reopen()
        f2.h, f2.start, f2.bought, k = f.h, 0, f.bought, f2.g.clicks
        normal = f2.run.start_machine(f2.name, f2.r.group, NORMAL)
        f2.tick(3)
        ok(f2.hold() and normal is False and f2.opens == 0 and "chạm" not in f2.web.ev and word in f2.hold() + f2.said() and f2.g.clicks == k, "%s → mở lại app: máy VẪN giữ, kịch bản thường không chạy đè" % why,
           (f2.hold(), normal, f2.web.ev[:4], f2.said()))
        return f2

    if "treo" in KINDS:
        def alive(tag, halt=""):
            """Máy đang CHẠY vòng chờ lệnh của đơn treo (luồng còn sống)."""
            f = make("treo", "mở lại" if halt else "dừng", tag=tag)
            if halt:
                f.j.set(f.name, hold=dict(f.entry()["hold"], halt=halt))
            f.g.behavior["shop_locked"] = True
            f.r.start()
            assert wait_until(lambda: (f.r.status().get("login_hold") or {}).get("can_resume"), 40), f.r.text()
            f.g.behavior.pop("shop_locked", None)
            f.start = len(f.web.ev)
            return f
        for what in ("hộp Apple còn mở", "không mở lại được game", "lỗi của máy", "app tắt giữa lúc dọn", "sổ bị giữ lúc dọn xong"):
            f, clicks = alive("ben", "Apple ID của máy không trả được (giả)" if what == "lỗi của máy" else ""), 0
            snap, clean = [], f.run._clean_held
            f.run._clean_held = lambda *a, _f=f, _c=clean, _cut=what == "app tắt giữa lúc dọn", **k: (snap.append(_f.entry()), "đang dọn dở (giả)" if _cut else _c(*a, **k))[1]
            clicks = f.g.clicks
            if what == "hộp Apple còn mở":
                f.g.screen = "store_ok"
            elif what == "không mở lại được game":
                f.r.nav.e.relaunch = lambda app: (_ for _ in ()).throw(RuntimeError("không mở được (giả)"))
            h2 = f.order()
            if what == "sổ bị giữ lúc dọn xong":
                gone = f.run._held_gone

                def locked(*a, _f=f, _g=gone, **k):
                    with fail_replace(_f.j.state_file):
                        return _g(*a, **k)
                f.run._held_gone = locked
            held, wrote, put = f.entry()["hold"], [], f.j.set
            f.j.set = lambda n, _p=put, _w=wrote, **k: (_w.append(k.get("phase")), _p(n, **k))[1]
            shop.admin_hold_done(f.h)
            f.idle()
            f.j.set = put
            e = snap[0] if snap else {}
            keep = ("job", "ref", "run", "group_id", "script_id", "udid", "port", "at", "step", "label")
            ok(wrote[:1] == ["holding"] and [(e.get("hold") or {}).get(k) for k in keep] == [held.get(k) for k in keep] and held.get("group_id") and held.get("udid"),
               "…từ lúc web chốt tới lúc dọn, sổ không lúc nào mất bản ghi treo (nhóm / kịch bản / iPhone / bước còn đủ)", (wrote, held, e))
            ok(e.get("phase") == "holding" and e.get("human") and str(e.get("job")) == str(shop.job_id(f.h)), "luồng còn sống, web chốt đơn treo (%s): dấu «đang dọn» đã nằm trên đĩa trước lệnh dọn đầu tiên" % what, e)
            ok(f.hold() and "xin" not in ev(f) and shop.job(h2)["status"] == "queued" and (what != "hộp Apple còn mở" or f.g.clicks == clicks), "…máy dừng giữ, không xin đơn", (f.hold(), ev(f)[-4:]))
            if what == "app tắt giữa lúc dọn":
                with open(f.j.state_file, encoding="utf-8") as fh:
                    d = json.load(fh)
                f.off()
                with open(f.j.state_file, "w", encoding="utf-8") as fh:                # (đĩa đúng như lúc đang dọn)
                    json.dump(dict(d, **{f.name: e}), fh, ensure_ascii=False)
            f2 = still_held(f, "…" + what, {"hộp Apple còn mở": "Apple", "lỗi của máy": "Apple ID", "app tắt giữa lúc dọn": "tự dọn"}.get(what, ""))
            f2.g.screen = "main"
            if what == "lỗi của máy":
                ok(f2.entry().get("phase") == "finished" and f2.run.ack_hold(f2.name) is True and not f2.hold() and not f2.reopen().hold(), "…(đã dọn sạch, chỉ còn lỗi của máy) người bấm «Đã kiểm tra xong» → gỡ, bền", f2.entry())
                f2.off()
                shop.move_all_queued_to_manual()
                continue
            ok(f2.r.start() is True and shop.wait_job(h2, ENDS, 40)["status"] == "done" and len(f2.g.purchases) == f.bought + 1 and not f2.entry().get("human"), "…người xử lý xong, bấm «Chạy lại» → dọn rồi nhận đơn",
               (shop.job(h2)["status"], f2.text()))
            f2.off()
        # app tắt SAU khi quản trị chốt mà trước khi tool ghi gì: sổ còn đơn treo, chưa chạm gì → mở lại tự gỡ như thường
        f = alive("truoc")
        with open(f.j.state_file, "rb") as fh:
            raw = fh.read()
        f.r.stop()
        f.off()
        shop.admin_hold_done(f.h)
        with open(f.j.state_file, "wb") as fh:
            fh.write(raw)
        f2 = f.reopen()
        h2 = f2.order()
        f2.tick(1)
        ok(shop.wait_job(h2, ENDS, 40)["status"] == "done", "app tắt ngay sau lúc web chốt (chưa chạm gì) → mở lại tự dọn, nhận đơn", f2.text())
        f2.off()
        # web giao ĐƠN MỚI đúng giữa lúc hỏi và lúc xin việc: dọn trước, không sạch thì trả lại đơn mới + giữ bền
        for box in (False, True):
            f = make("treo", "dừng", tag="moi")
            settle(f, "treo")
            h2, snap, clean = f.order(), [], f.run._clean_held
            f.run._clean_held = lambda *a, _f=f, _c=clean, **k: (snap.append(_f.entry()), _c(*a, **k))[1]
            f.web.answer = lambda real: dict(real(), status="running", hold=None)              # (lần hỏi cuối trước khi quản trị chốt)
            if box:
                f.g.screen = "store_ok"
            f.r.start()
            j = shop.wait_job(h2, ENDS, 40)
            ok(snap and snap[0].get("phase") == "holding" and snap[0].get("human"), "web giao đơn mới giữa chừng: dấu «đang dọn» nằm trên đĩa trước khi dọn", snap)
            if not box:
                ok(j["status"] == "done" and len(f.g.purchases) == f.bought + 1 and not f.entry().get("human"), "…dọn sạch → làm đơn mới", (j["status"], f.text()))
                f.off()
                continue
            f.idle()
            ok(j["status"] == "failed" and f.hold() and len(f.g.purchases) == f.bought, "…còn hộp Apple → trả lại đơn mới (chưa làm gì), máy giữ", (j["status"], f.hold()))
            f2 = still_held(f, "…trả lại đơn mới", "Apple")
            ok(f2.run.start_machine(f2.name, {"id": "khac"}, f2.r.script) is False and f2.run.ack_hold(f2.name) is True and not f2.hold(), "…chỉ gỡ bằng lời người («Đã kiểm tra xong»)", f2.hold())
            f2.off()
        shop.move_all_queued_to_manual()
        # máy «chưa rõ» (sổ mất, đơn treo đã kết thúc trên web) mà không đưa về sạch được → không nhận đơn mới, và mở lại app vẫn giữ
        # bằng dấu «chưa rõ» (chặt hơn: lần chạy sau phải hỏi web + đăng xuất trước), không bị lý do dừng của lần chạy này che mất
        for live in (False, True):
            f = make("treo", "dừng", tag="chuaro")
            settle(f, "treo")
            f.run.workers.clear()
            os.remove(f.j.state_file)
            store.write_json(f.j.unsure_file, {"files": ["so-cu (giả)"], "at": None, "all": False, "clear": [], "machines": {f.name: {"live": live}}})
            assert "CHƯA RÕ" in (f.hold() or ""), f.hold()
            f.r.script["orders"]["steps"]["finish"], h2 = [{"type": "tap_text", "text": "Nút không có trên màn"}], f.order()
            f.r.start()
            f.idle()
            j = shop.job(h2)                             # (máy chưa rõ dọn sạch rồi mới xin đơn → đơn mới nằm nguyên trong hàng chờ)
            ok(j["status"] == "queued" and f.hold() and len(f.g.purchases) == f.bought, "máy chưa rõ (%s) không đưa về sạch được → không nhận đơn mới, máy giữ" % ("lúc đó đang chạy" if live else "lúc đó đã dừng"), (j["status"], f.hold()))
            f2 = f.reopen()
            f2.h, f2.start, f2.bought = f.h, 0, f.bought
            ok("CHƯA RÕ" in (f2.hold() or "") and f2.run.start_machine(f2.name, f2.r.group, NORMAL) is False, "…mở lại app: máy VẪN giữ, kịch bản thường không chạy đè", f2.hold())
            f2.off()
            shop.move_all_queued_to_manual()

    for kind in KINDS:
        # người bấm «Dừng» lúc máy đang tự gỡ (chưa dọn gì): bền qua mở lại app
        f = make(kind, "dừng")
        settle(f, kind)
        f.g.ble = False
        f.tick(1)
        wait_until(lambda: "sẵn sàng" in f.said(), 5)
        f.r.stop()
        f.idle()
        f.g.ble = True
        f2 = still_held(f, "%s: người bấm «Dừng» lúc đang tự gỡ" % kind, "Dừng")
        f2.off()
        # tắt / mở lại game hỏng = chưa sạch
        f = make(kind, "dừng")
        settle(f, kind)
        f.r.nav.e.relaunch = lambda app: (_ for _ in ()).throw(RuntimeError("không mở được (giả)"))
        f.order()
        f.tick(1)
        f.idle()
        ok("mở lại được game" in f.hold() and "xin" not in ev(f), "%s: không tắt / mở lại được game → chưa sạch, máy giữ, không nhận đơn" % kind, (f.hold(), ev(f)[-3:]))
        f.off()
        shop.move_all_queued_to_manual()

    # hộp lạ chỉ đọc ra chữ «OK» (hộp tiếng Nhật ở Windows): không bấm, không coi là sạch
    S = env["SCREENS"]
    S["ok_la"] = "OK"
    try:
        for kind in KINDS:
            f = make(kind, "dừng")
            settle(f, kind)
            f.g.screen, f.after_home, clicks = "ok_la", "ok_la", f.g.clicks
            f.order()
            f.tick(1)
            f.idle()
            ok("hộp thoại" in f.hold() and f.g.clicks == clicks and "xin" not in ev(f), "%s: hộp chỉ đọc ra «OK» còn trên màn hình chính → không bấm, máy giữ" % kind, (f.hold(), f.g.clicks - clicks))
            f.off()
            shop.move_all_queued_to_manual()
    finally:
        S.pop("ok_la", None)

    # đơn đối soát vì lỗi của máy: lý do dừng ghi CÙNG kết quả, web chốt xong máy vẫn dừng
    f, real = M("halt"), jobflow.JobFlow.run

    def faulty(self):
        out = real(self)
        self._halt_why = "Apple ID của máy không trả được (giả)"
        return out
    f.h = f.order("cu")
    f.g.behavior["freeze_on_buy"] = True
    jobflow.JobFlow.run = faulty
    try:
        f.r.start()
        f.idle(40)
    finally:
        jobflow.JobFlow.run = real
    ok("Apple ID" in (f.entry().get("web_wait") or {}).get("halt", ""), "đối soát kèm lỗi của máy → lý do dừng nằm trong sổ", f.entry().get("web_wait"))
    f.g.behavior.pop("freeze_on_buy")
    f.g.screen = "main"
    h, f = f.h, f.reopen()
    shop.resolve(h, "done")
    f.order()
    f.tick(1)
    f.idle()
    ok("Apple ID" in f.hold() and "xin" not in f.web.ev, "…web chốt → dọn rồi DỪNG, không nhận đơn", (f.hold(), f.web.ev[-3:]))
    f = f.reopen()
    f.tick(2)
    ok("Apple ID" in f.hold() and f.web.ev == [], "…bền qua mở lại app: máy vẫn dừng vì lỗi của máy, không hỏi web nữa", (f.hold(), f.web.ev))
    f.off()
    shop.move_all_queued_to_manual()


def paid_but_failed(env, make, settle, ev, KINDS, shop):
    """Sổ của tool có bằng chứng ĐÃ mua mà web chốt CHƯA nạp → không tự nhận khách kế (Runner._paid_conflict)."""
    ok, wait_until, jobflow = env["ok"], env["wait_until"], env["jobflow"]
    F = jobflow.JobFlow
    ok(F.STORE_SAID.startswith(jobflow.APPLE_SAID) and F.STORE_GAME.startswith(jobflow.APPLE_SAID) and F.NO_STORE.startswith(jobflow.GAME_SAID)
       and not any(w in t for w in (jobflow.APPLE_SAID, jobflow.GAME_SAID) for t in (F.OLD_BOX, F.UNPAID_BOX, F.STORE_LEFT)), "câu bằng chứng trong lời đối soát khớp chữ bộ chạy tìm; các câu «hộp cũ» thì không")

    def said(f, message="", got=0):
        o = f.entry()["outcome"]
        o["message"] = message or o["message"]
        o["items"] = [dict(x, qty_done=got) for x in o.get("items") or [{"code": "coin_1050"}]]
        f.j.set(f.name, outcome=o)
        return f
    CASES = [("Apple đã báo mua xong", dict(message=F.STORE_SAID % "" + "x")), ("Apple báo xong, chữ game không gán được", dict(message=F.STORE_GAME % "")),
             ("game báo nạp thành công", dict(message=F.NO_STORE)), ("đã đếm được gói mua xong", dict(got=1))]
    for what, kw in CASES:
        f = said(make("đối soát", "dừng"), **kw)
        settle(f, "đối soát", False)
        h2 = f.order()
        f.alerts.clear()
        f.tick(3)
        human = f.entry().get("human") or ""
        ok(not f.r.running() and f.opens == 1 and "chạm" not in ev(f) and "xin" not in ev(f) and f.hold() and "CHƯA nạp" in human and "CHƯA nạp" in f.said() and len(f.alerts) == 1,
           "%s mà web chốt CHƯA nạp → máy dừng chờ người (ghi vào sổ), báo admin một lần, không nhận khách kế" % what, (f.opens, human, f.said(), f.alerts))
        f2 = f.reopen()
        f2.tick(3)
        ok(f2.hold() and f2.opens == 0 and f2.web.ev == [] and "CHƯA nạp" in f2.said() and f2.run.start_machine(f2.name, f2.r.group, NORMAL) is False, "…bền qua mở lại app", (f2.said(), f2.web.ev))
        ok(f2.r.start() is True and shop.wait_job(h2, ENDS, 40)["status"] == "done", "…người kiểm xong bấm «Chạy lại» → nhận đơn", f2.text())
        f2.off()
    # web chốt ĐÃ nạp → tự chạy tiếp; chỉ «đã bấm, không rõ kết quả» mà web chốt chưa nạp → tự chạy tiếp + một dòng nhật ký; hằng số tắt → như mọi đơn
    for what, done, kw, on in (("Apple báo đã mua, web chốt ĐÃ nạp", True, CASES[0][1], True), ("chỉ «đã bấm mua», web chốt chưa nạp", False, {}, True),
                               ("Apple báo đã mua, web chốt chưa nạp, luật tắt", False, CASES[0][1], False)):
        f = said(make("đối soát", "dừng"), **kw)
        f.run.STOP_WHEN_PAID_BUT_FAILED = on
        settle(f, "đối soát", done)
        h2 = f.order()
        f.tick(1)
        ok(shop.wait_job(h2, ENDS, 40)["status"] == "done" and len(f.g.purchases) == f.bought + 1, "%s → tự dọn, nhận đơn tiếp" % what, f.text())
        log = f.r.text()
        ok(("web chốt CHƯA nạp — máy vẫn dọn" in log) is not done and ("tới bước mua mà không rõ kết quả, web chốt" in log) is (not done and on), "…nhật ký %s" % ("không nhắc gì" if done else "ghi lại một dòng, nói đúng sổ có gì"), f.text())
        f.off()
    # web đổi lời giữa hai lần hỏi: bộ theo dõi nghe «done», máy hỏi lại thì «failed»
    f, n = said(make("đối soát", "dừng"), **CASES[0][1]), []
    f.web.answer = lambda real: dict(real(), hold=None, status="done" if not n.append(1) and len(n) == 1 else "failed")
    f.order()
    f.tick(1)
    f.idle()
    f.tick(2)
    ok(len(n) >= 2 and "chạm" not in ev(f) and "xin" not in ev(f) and "CHƯA nạp" in f.hold() and f.entry().get("human"), "web đổi lời thành «chưa nạp» đúng lúc máy vừa bật → chưa chạm gì, dừng giữ", (n, ev(f)[:5], f.hold()))
    f.off()
    shop.move_all_queued_to_manual()


def cut_while_buying(env, M, settle, ev, shop):
    """App tắt GIỮA LÚC MUA (sổ còn «purchasing»): mở lại máy vẫn giữ; lời đối soát được gửi, web chốt thì tự dọn. Không mua lại, không chạm máy trước đó."""
    ok, wait_until = env["ok"], env["wait_until"]

    def cut(tag, old=False):
        f = M(tag)
        f.h = f.order("cu")
        f.g.behavior["freeze_on_buy"] = True
        f.r.start()
        assert wait_until(lambda: f.g.screen == "frozen", 40), f.r.text()
        with open(f.j.state_file, encoding="utf-8") as fh:
            d = json.load(fh)
        f.web.result_down = True                                     # (tiến trình chết thì không gửi được gì)
        f.off()
        assert d[f.name]["phase"] == "purchasing", d
        if old:                                                      # sổ do bản tool cũ ghi: không có web_wait
            d[f.name].pop("web_wait", None)
        with open(f.j.state_file, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False)
        f.g.behavior.pop("freeze_on_buy")
        f.g.screen, h = "main", f.h
        f = f.reopen()
        f.h, f.start, f.bought = h, 0, len(f.g.purchases)
        return f
    for old in (False, True):
        tag = "sổ của bản tool cũ" if old else "app tắt giữa lúc mua"
        f = cut("dut", old)
        ok("GIỮA LÚC MUA" in f.hold() and "trừ tiền" in f.hold() and f.name in [c["name"] for c in f.run.customers()] and f.run.start_machine(f.name, f.r.group, NORMAL) is False
           and f.name in f.run.status() and f.run.status()[f.name].get("hold"), "%s → mở lại: máy GIỮ, lời nói rõ, kịch bản thường không chạy đè" % tag, f.hold())
        ok(old or f.run.start_machine(f.name, {"id": "khac"}, f.r.script) is False, "…nhóm khác cũng không")
        f.web.result_down = True
        f.tick(3)
        ok(f.entry().get("phase") == "finished" and f.entry().get("delivered") is False and "chưa gửi" in f.said() and shop.job(f.h)["status"] == "running", "…mất mạng: chuyển đối soát trong sổ, chưa gửi được thì vẫn giữ", (f.entry(), f.said()))
        f.web.result_down = False
        f.tick(3)
        ok(shop.job(f.h)["status"] == "review" and not f.r.running() and "chạm" not in ev(f) and "xin" not in ev(f) and f.hold(), "…gửi «đối soát» rồi chờ web chốt; không chạm máy, không mua lại", (shop.job(f.h)["status"], ev(f)))
        shop.resolve(f.h, "manual")
        h2 = f.order()
        f.tick(2)
        if old:
            ok(not f.r.running() and "chạm" not in ev(f) and "Đã kiểm tra xong" in f.hold() and "Chạy lại" not in f.said() and "bản tool cũ" in f.said(), "…sổ cũ không ghi máy / kịch bản nào → không tự bật, chỉ đúng đường gỡ", f.said())
            ok(f.run.ack_hold(f.name) is True and f.r.start() is True, "…người «Đã kiểm tra xong» rồi chạy MỘT lần là nhận đơn", f.hold())
        ok(shop.wait_job(h2, ENDS, 40)["status"] == "done" and len(f.g.purchases) == f.bought + 1, "…web chốt → dọn rồi nhận đơn kế, mua đúng một lần", (f.g.purchases, f.text()))
        f.off()
    # người bấm «Chạy lại» trước (đường cũ): đối soát + giữ, rồi vẫn được bộ theo dõi lo tiếp
    f = cut("dut2")
    f.r.start()
    f.idle()
    ok(shop.job(f.h)["status"] == "review" and "chạm" not in ev(f) and f.hold(), "đứt giữa lúc mua, người bấm «Chạy lại» trước → đối soát, không chạm máy, giữ", (shop.job(f.h)["status"], f.hold()))
    shop.resolve(f.h, "done")
    h2 = f.order()
    f.tick(1)
    ok(shop.wait_job(h2, ENDS, 40)["status"] == "done", "…web chốt → tự nhận đơn tiếp (không phải bấm lần nữa)", f.text())
    f.off()
    # «Đã kiểm tra xong» ngay: gỡ bền, nhưng web vẫn nhận được lời đối soát khi máy chạy lại
    f = cut("dut3")
    with fail_replace(f.j.state_file):
        ok(f.run.ack_hold(f.name) is False and f.hold(), "đứt giữa lúc mua, «Đã kiểm tra xong» mà không ghi được → chưa gỡ", f.hold())
    ok(f.run.ack_hold(f.name) is True and not f.hold(), "…ghi được → gỡ", f.hold())
    h, f = f.h, f.reopen()
    ok(not f.hold() and f.entry().get("delivered") is False and f.run.owes(f.name), "…bền qua mở lại app, kết quả vẫn còn nợ web", (f.hold(), f.entry()))
    h2 = f.order()
    f.r.start()
    ok(shop.wait_job(h2, ENDS, 40)["status"] == "done" and shop.job(h)["status"] == "review", "…chạy lại → gửi đối soát đơn cũ rồi nhận đơn kế", (shop.job(h)["status"], f.text()))
    f.off()
    # đúng lúc bộ theo dõi định ghi thì máy đã nhận đơn khác / đã qua pha khác → không đè
    f = cut("dut4")
    x = f.run._review_record(f.name)
    f.j.set(f.name, phase="finished", delivered=True, outcome={"result": "done"})
    ok(f.run._buy_cut(f.name, x) is False and f.entry()["outcome"] == {"result": "done"}, "mục đã sang pha khác → không ghi đè thành «đối soát»", f.entry())
    f.off()


def way_out(env, make, settle, ev, KINDS, shop):
    """Kịch bản / nhóm đã giữ đơn thay đổi: không tự bật bằng kịch bản khác, và lời chỉ đường phải làm được thật."""
    ok, wait_until = env["ok"], env["wait_until"]
    for kind in KINDS:
        f = make(kind, "dừng")
        settle(f, kind)
        g0 = store.get_group("g-test")
        store.save_group(dict(g0, devices=[]))
        h2 = f.order()
        f.tick(3)
        ok(not f.r.running() and f.opens == 1 and "thêm máy lại vào nhóm" in f.said(), "%s: máy đã rời nhóm → không tự bật, nói cách gỡ" % kind, f.said())
        store.save_group(g0)
        f.tick(1)
        ok(shop.wait_job(h2, ENDS, 40)["status"] == "done", "…thêm lại vào nhóm → tự chạy tiếp", f.text())
        f.off()
        # kịch bản nhận đơn bị thay bằng kịch bản nhận đơn KHÁC (mã mới)
        f = make(kind, "dừng")
        settle(f, kind)
        g0, new = store.get_group("g-test"), dict(json.loads(json.dumps(f.r.script)), id="s-moi", name="Nhận đơn mới")
        store.save_group(dict(g0, scripts=[new]))
        h2 = f.order()
        f.tick(3)
        said = f.said()
        ok(not f.r.running() and f.opens == 1 and "không còn" in said and f.run.start_machine(f.name, f.r.group, new) is False, "%s: kịch bản nhận đơn đã bị thay → không tự bật bằng kịch bản khác" % kind, said)
        if kind == "đối soát":
            ok("Đã kiểm tra xong" in said and f.run.ack_hold(f.name) is True and f.run.start_machine(f.name, f.r.group, new) is True, "…lời chỉ đường làm được: «Đã kiểm tra xong» rồi chạy kịch bản mới", said)
        else:
            ok("mở lại" in said and "Đã kiểm tra xong" not in said and f.run.ack_hold(f.name) is False, "…đơn treo: lời không bảo bấm nút bị từ chối", said)
            f = f.reopen()
            ok(f.run.start_machine(f.name, f.r.group, new) is True, "…lời chỉ đường làm được: đóng / mở lại app rồi chạy kịch bản mới", f.hold())
        ok(shop.wait_job(h2, ENDS, 40)["status"] == "done", "…máy dọn rồi nhận đơn", f.text())
        f.off()
    shop.move_all_queued_to_manual()


def small_parts(env, make, settle, ev, KINDS, shop):
    """Các điều kiện nhỏ mà ca chạy trọn không chạm tới từng cái một."""
    ok, wait_until, jobflow = env["ok"], env["wait_until"], env["jobflow"]
    d = tempfile.mkdtemp(prefix="api-same-")
    j = jobflow.Journal(d)
    j.set("m", job="7", run=2, phase="purchasing", outcome=None)
    got = [j.set_same("m", "8", 2, human="x"), j.set_same("m", "7", 1, human="x"), j.set_same("m", "7", 2, was="finished", human="x"), j.set_same("khac", "7", 2, human="x")]
    ok(got == [False] * 4 and "human" not in j.get("m") and j.get("khac") in (None, {}), "set_same: khác mã đơn / khác lần chạy / khác pha / máy khác → không ghi gì", (got, j.get("m")))
    ok(j.set_same("m", 7, "2", was="purchasing", human="y") is True and j.get("m")["human"] == "y" and j.get("m")["phase"] == "purchasing", "…đúng đơn, đúng lần chạy, đúng pha → ghi, giữ các trường khác", j.get("m"))
    shutil.rmtree(d, ignore_errors=True)
    fresh = jobflow.fresh_game({"login": [{"type": "launch", "app": "efootball", "fresh": True}, {"type": "tap_text", "text": "Data Transfer"}, {"type": "type", "text": "{{username}}"}],
                                "finish": [{"type": "home"}]})
    ok([x["type"] for x in fresh] == ["launch", "wait", "home"] and fresh[0].get("fresh") is True and fresh[1]["seconds"] >= 8, "tắt / mở lại game: chờ game lên (≥ 8 giây) rồi mới về màn hình chính", fresh)
    fin = [{"type": "tap_text", "text": "OK", "optional": True}, {"type": "tap_text", "text": "Log out"}, {"type": "wait", "seconds": 1, "optional": True}, {"type": "home"}]
    ok(jobflow.blind_taps_off(fin) == fin[1:] and jobflow.blind_taps_off(None) == [], "bước kết thúc khi đằng nào cũng tắt game: chỉ bỏ bước bấm «không thấy thì thôi»", jobflow.blind_taps_off(fin))

    # start_machine(auto=…) xét lại mọi điều kiện trong khoá, không tin bộ theo dõi
    for kind in KINDS:
        f = make(kind, "dừng")
        g, x = store.get_group("g-test"), f.run._waiting(f.name)
        auto, bad = {"key": x["key"], "review": x["review"]}, []
        go = lambda a=auto: f.run.start_machine(f.name, g, g["scripts"][0], auto=a)
        for what, a in (("mã đơn khác", {"key": ("999", 1), "review": x["review"]}), ("lần chạy khác", {"key": (x["key"][0], 9), "review": x["review"]})):
            bad += [what] if go(a) else []
        f.j.set_same(f.name, *x["key"], human="chỉ người")
        bad += ["có dấu chỉ người"] if go() else []
        f.j.set_same(f.name, *x["key"], human=None)
        store.write_json(f.j.unsure_file, {"files": ["so-cu (giả)"], "at": None, "all": False, "clear": [], "machines": {f.name: {"live": False}}})
        bad += ["máy chưa rõ"] if go() or "CHƯA RÕ" not in f.hold() else []
        os.remove(f.j.unsure_file)
        f.run._hands_on[f.name] = (1, time.monotonic())
        bad += ["đang xử lý tay"] if go() else []
        f.run._hands_on.pop(f.name)
        ident, f.run.ident = f.run.ident, lambda name: ("UDID-khac", None)
        bad += ["iPhone khác"] if go() else []
        f.run.ident = ident
        ok(not bad and f.opens == 1 and not f.r.running(), "%s: start_machine(auto) từ chối khi điều kiện vừa đổi" % kind, bad)
        ok(go() is True, "…đủ điều kiện → chạy", f.hold())
        f.off()

    # web đã nhận lời đối soát mà sổ chưa ghi được dấu «đã gửi»: nhớ theo ĐÚNG đơn, không dính sang đơn máy nhận sau đó
    def owing():
        f = make("đối soát", "dừng")
        f.j.set(f.name, delivered=False)
        f.web.result = lambda jid, result, *a, **k: {"status": result}
        return f
    f = owing()
    real, n = f.j.set_same, []

    def locked(dev, job, run, was=None, **k):
        if k.get("delivered") and len(n) < 3:
            n.append(1)
            raise store.DataBusy("tệp bị giữ (giả)")
        return real(dev, job, run, was=was, **k)
    f.j.set_same = locked
    f.web.answer = lambda real: dict(real(), status="done", hold=None)
    f.tick(3)
    ok(len(n) == 3 and f.entry().get("delivered") is False and not f.r.running() and "hỏi" not in ev(f), "dấu «đã gửi» chưa ghi được → bộ theo dõi ghi cho được đã, chưa hỏi / chưa bật máy", (len(n), ev(f)))
    f.tick(1)
    ok(f.entry().get("delivered") is True and not f.run._unsaved, "…tệp nhả ra → ghi nốt, hết nợ", (f.entry(), f.run._unsaved))
    f.off()
    f = owing()
    f.j.set_same = lambda *a, **k: (_ for _ in ()).throw(store.DataBusy("tệp bị giữ (giả)"))
    f.tick(1)
    key = f.run._unsaved.get(f.name, (None,))[0]
    f.j.set_same = type(f.j).set_same.__get__(f.j)
    f.j.set(f.name, job="999", run=1, phase="purchasing", outcome=None, delivered=False)            # (máy đã nhận đơn khác)
    f.run._save_sent(f.name)                             # (bộ theo dõi và luồng nhận đơn dùng chung hàm này)
    got = (f.entry()["delivered"], f.entry()["job"], dict(f.run._unsaved))
    ok(key == (str(shop.job_id(f.h)), 1) and got == (False, "999", {}),"máy đã sang đơn khác → dấu «đã gửi» của đơn cũ KHÔNG dính vào đơn mới", (key, got))
    f.off()

    # gui.main (app cửa sổ) bật bộ theo dõi trước khi mở cửa sổ
    import gui
    seen, keep = [], {k: getattr(gui, k) for k in ("_start_link_watch", "_rename_boot", "_bridge_start", "_start_presence", "webview", "RUNNER", "CONTROL", "WINDOW", "WEBDEV")}
    server = gui.control.AppServer
    try:
        for k in ("_start_link_watch", "_rename_boot", "_bridge_start", "_start_presence"):
            setattr(gui, k, lambda *a, **kw: None)
        gui.RUNNER = types.SimpleNamespace(allow_api=True, is_running=lambda n: False, start_watch=lambda: seen.append("theo dõi"))
        gui.control.AppServer = lambda *a, **k: types.SimpleNamespace(stop=lambda: None)
        gui.webview = types.SimpleNamespace(create_window=lambda *a, **k: seen.append("cửa sổ"), start=lambda *a, **k: None)
        gui.main([])
    finally:
        gui.control.AppServer = server
        for k, v in keep.items():
            setattr(gui, k, v)
    ok(seen == ["theo dõi", "cửa sổ"], "mở app cửa sổ → bộ theo dõi máy đang giữ được bật", seen)

    # đếm trước khi cài / lùi bản: nhắc máy chờ web chốt và máy chỉ người gỡ
    import subprocess
    d, script = tempfile.mkdtemp(prefix="api-census-"), os.path.join(os.path.dirname(os.path.dirname(HERE)), "ops", "may-phu", "ipf_census.py")
    data = os.path.join(d, "app", "data")
    os.makedirs(data)
    ww, review = {"job": "1", "run": 1}, {"result": "review"}
    book = {"a": {"job": "1", "phase": "finished", "delivered": True, "outcome": review, "web_wait": ww}, "b": {"job": "1", "phase": "finished", "delivered": True, "outcome": review, "web_wait": ww, "human": "x"},
            "c": {"job": "1", "phase": "finished", "delivered": True, "outcome": {"result": None}, "web_wait": dict(ww, settled=True), "human": "x"},
            "d": {"job": "1", "phase": "finished", "delivered": True, "outcome": {"result": "done"}, "web_wait": ww, "human": None}}
    for name, v in (("devices", [{"name": "a", "udid": "U"}]), ("groups", [{"id": "g", "devices": ["a"]}]), ("settings", {}), ("wallets", {"wallets": {}, "applied": [], "acks": []}), ("api_state", book)):
        with open(os.path.join(data, name + ".json"), "w", encoding="utf-8") as fh:
            json.dump(v, fh)
    out = subprocess.run([sys.executable, "-I", "-X", "utf8", script, d], capture_output=True, text=True, encoding="utf-8").stdout
    ok("LUU Y: 1 may con dung cho web" in out and "LUU Y: 2 may CHI NGUOI" in out and "KET LUAN: DAT" in out, "ipf_census: đếm riêng máy chờ web chốt và máy chỉ người gỡ được", out)
    shutil.rmtree(d, ignore_errors=True)


# kịch bản mua có hộp xác nhận của Apple (`shot: store`): như kịch bản máy thật
APPLE_BUY = [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "tap_text", "text": "Mua ngay"},
             {"type": "tap_if", "cases": [{"text": "You're all set", "tap": "OK", "shot": "store"}], "timeout": 1}]


def _two(f, shop, qty=2, apple=False):
    """Đơn `qty` gói cho máy `f`; `apple`: kịch bản có hộp Apple."""
    if apple:
        f.r.script["orders"]["steps"]["purchase"] = json.loads(json.dumps(APPLE_BUY))
        store.save_group(dict(store.get_group("g-test"), scripts=[json.loads(json.dumps(f.r.script))]))
    f.h = shop.create_order(f.ref + "-nhieu", USER, "PassA#1", [{"code": "coin_1050", "qty": qty}], pool=f.pool)


def _snap(f, when):
    """Chép sổ (cả tệp) NGAY sau lần ghi đầu tiên mà mục của máy thoả `when` — đúng thứ còn lại trên đĩa nếu tiến trình chết lúc đó. Kèm màn hình lúc đó."""
    real, got = f.j._write, {}

    def write(d):
        real(d)
        if not got and when(d.get(f.name) or {}):
            got.update(book=json.loads(json.dumps(d)), screen=f.g.screen, buys=len(f.g.purchases), images=len(f.shots))
    f.shots = []
    up = f.web.upload_image
    f.web.upload_image = lambda *a, **k: (f.shots.append(a), up(*a, **k))[1]
    f.j._write = write
    return got


def _dead(f, book, screen="main"):
    """Tiến trình chết với đúng `book` trên đĩa (web chưa nghe gì từ lúc đó) → app mở lại."""
    f.web.result_down = True
    f.off()
    with open(f.j.state_file, "w", encoding="utf-8") as fh:
        json.dump(book, fh, ensure_ascii=False)
    for k in ("freeze_on_buy", "slow_result"):
        f.g.behavior.pop(k, None)
    f.g.screen, h = screen, f.h
    f = f.reopen()
    f.h, f.start, f.bought = h, 0, len(f.g.purchases)
    return f


def proof_on_disk(env, M, shop):
    """A1: bằng chứng đã mua (số gói, Apple / game báo) nằm trong sổ NGAY lúc biết → app chết giữa đơn thì lời đối soát và luật «đã mua mà web chốt chưa nạp» vẫn đủ."""
    ok, wait_until, jobflow = env["ok"], env["wait_until"], env["jobflow"]
    for done in (False, True):
        f = M("bc")
        _two(f, shop)
        got = _snap(f, lambda e: (e.get("proof") or {}).get("bought") == 1)
        f.r.start()
        wait_until(lambda: len(f.g.purchases) >= 1, 40)
        f.g.behavior["freeze_on_buy"] = True
        assert wait_until(lambda: f.g.screen == "frozen", 40), f.r.text()
        ok(got and got["screen"] == "result_ok" and got["buys"] == 1 and got["images"] == 0, "đơn 2 gói: «đã mua 1 gói» nằm trong sổ trước khi đóng hộp kết quả / gửi ảnh hoá đơn", {k: got.get(k) for k in ("screen", "buys", "images")})
        with open(f.j.state_file, encoding="utf-8") as fh:
            book = json.load(fh)                                          # (sổ lúc đang kẹt ở gói 2)
        p = book[f.name].get("proof") or {}
        ok(book[f.name]["phase"] == "purchasing" and p.get("bought") == 1 and p.get("total") == 2 and p.get("job") == book[f.name]["job"], "…còn nguyên khi đang mua gói 2", p)
        f = _dead(f, book)
        f.tick(3)
        o, j = f.entry()["outcome"], shop.job(f.h)
        ok(j["status"] == "review" and "1/2 gói" in (j["message"] or "") and "1050 Coins×1" in j["message"] and [x["qty_done"] for x in o["items"]] == [1] and o["items"][0]["status"] == "failed",
           "…app chết ở gói 2 → lời đối soát gửi web nói đã mua chắc 1/2 gói, gói nào", (j["status"], j["message"], o["items"]))
        shop.resolve(f.h, "done" if done else "manual")
        kept, took = f.entry().get("proof"), _snap(f, lambda e, old=str(shop.job_id(f.h)): e.get("phase") == "claimed" and e.get("job") != old)
        h2 = f.order()
        if done:
            f.tick(1)
            ok(wait_until(lambda: took, 40) and kept and "proof" in took["book"][f.name] and took["book"][f.name]["proof"] is None, "…nhận đơn kế: bằng chứng của đơn cũ bị xoá ngay trong lần ghi «đã nhận đơn»", (kept, took.get("book")))
            ok(shop.wait_job(h2, ENDS, 40)["status"] == "done" and len(f.g.purchases) == f.bought + 1, "…web chốt ĐÃ nạp → tự dọn, nhận đơn kế, không mua lại gói nào", (f.g.purchases, f.text()))
        else:
            f.tick(3)
            ok(not f.r.running() and f.opens == 0 and "đã mua 1 gói" in (f.entry().get("human") or "") and shop.job(h2)["status"] not in ENDS, "…web chốt CHƯA nạp → máy dừng chờ người như khi app không chết", (f.opens, f.entry().get("human"), f.said()))
        f.off()
        shop.move_all_queued_to_manual()

    # Apple báo mua xong rồi app chết trước khi game xác nhận: câu của Apple ghi xuống sổ TRƯỚC cú bấm đóng hộp
    f = M("bc-apple")
    f.g.behavior["store_alert"] = True
    _two(f, shop, 1, apple=True)
    got = _snap(f, lambda e: (e.get("proof") or {}).get("said") == jobflow.APPLE_SAID)
    f.r.start()
    ok(shop.wait_job(f.h, ENDS, 40)["status"] == "done", "(kịch bản có hộp Apple chạy trọn đơn như thường)", f.r.text()[-300:])
    ok(got and got["screen"] == "store_ok" and got["buys"] == 1, "Apple báo mua xong → ghi sổ lúc hộp còn mở, trước cú bấm «OK»", {k: got.get(k) for k in ("screen", "buys")})
    if got:
        e = got["book"][f.name]
        out = f.run._cut_out(f.name, e)
        ok(out.message.startswith(f.run.BUY_CUT) and jobflow.APPLE_SAID in out.message and "1050 Coins" in out.message and len(out.message) <= 500 and f.run._paid_proof({"outcome": out.to_dict()}) == "Apple đã báo mua thành công",
           "…chết lúc đó → lời đối soát mang câu của Apple, được tính là bằng chứng đã mua", out.message)
        ok(jobflow.cut_outcome("x", dict(e["proof"], said=jobflow.GAME_SAID)).message.count(jobflow.GAME_SAID) == 1, "…câu của game cũng vậy")
        # bản tool cũ không biết (và không xoá) trường này: sổ đi qua bản cũ, máy nhận đơn khác rồi chết giữa lúc mua → bằng chứng của đơn trước không được dính vào
        for what, kw in (("đơn khác", {"job": "99999"}), ("lần chạy khác", {"run": 7}), ("trường sai dạng", {"proof": "abc"}), ("không có trường", {"proof": None})):
            o2 = f.run._cut_out(f.name, dict(e, **kw))
            ok(o2.message == f.run.BUY_CUT and o2.items == [], "…%s → không dùng bằng chứng đó, lời như trước giờ" % what, o2.message)
        ok(jobflow.cut_outcome("x", {"items": [None, 5, {"qty_done": None}], "total": None, "said": 3}).result == "review", "bằng chứng méo mó → vẫn ra lời đối soát, không lỗi")
    f.off()

    # game báo thành công mà KHÔNG có hộp Apple (kịch bản có khai hộp đó): cũng ghi ngay, trước khi gửi ảnh
    f = M("bc-game")
    _two(f, shop, 1, apple=True)
    got = _snap(f, lambda e: (e.get("proof") or {}).get("said") == jobflow.GAME_SAID)
    f.r.start()
    j = shop.wait_job(f.h, ENDS, 40)
    ok(j["status"] == "review" and got and got["images"] == 0 and got["book"][f.name]["phase"] == "purchasing", "game báo nạp xong mà thiếu hộp Apple → ghi sổ trước khi gửi ảnh / kết quả", (j["status"], {k: got.get(k) for k in ("screen", "images")}))
    f.off()

    # sổ KHÔNG ghi được bằng chứng → dừng ngay: không bấm / không mua tiếp, không gửi web; sổ ghi lại được thì lời đối soát mang đủ
    for apple in (False, True):
        f = M("bc-hong")
        f.g.behavior["store_alert"] = apple
        _two(f, shop, 2, apple)
        real, stop = f.j._write, []

        def broken(d, f=f, real=real, stop=stop):
            e = d.get(f.name) or {}
            if stop or (e.get("proof") or {}).get("bought" if not apple else "said"):
                stop.append(len(f.web.ev))
                raise store.DataBusy("tệp bị giữ (giả)")
            real(d)
        f.j._write = broken
        f.r.start()
        f.idle(40)
        e, what = f.entry(), "Apple báo xong" if apple else "mua xong gói 1"
        ok(len(f.g.purchases) == 1 and e["phase"] == "purchasing" and shop.job(f.h)["status"] == "running" and "không ghi được sổ đơn" in f.hold() and "chạm" not in f.web.ev[stop[0]:],
           "%s mà sổ không ghi được → không một lệnh nào nữa ra máy, không mua gói 2, không gửi web, máy dừng giữ nêu tệp sổ" % what, (f.g.purchases, e["phase"], f.web.ev[stop[0]:][:4], f.hold()[:120]))
        f.tick(2)
        ok(f.entry()["phase"] == "purchasing" and shop.job(f.h)["status"] == "running", "…sổ còn khoá: bộ theo dõi chưa gửi gì")
        f.j._write = real
        f.tick(3)
        o, j = f.entry()["outcome"], shop.job(f.h)
        ok(j["status"] == "review" and f.run._paid_proof(f.entry()) and f.run.BUY_LOST in o["message"] and (jobflow.APPLE_SAID in o["message"] if apple else o["items"][0]["qty_done"] == 1),
           "…sổ ghi lại được → gửi «đối soát» mang đủ điều đã biết", (j["status"], o["message"], o["items"]))
        ok("nay đã nhận lời" in f.said(), "…lời giữ ghi lúc trước nói «CHƯA gửi» → nói thêm web nay đã nhận", f.said())
        human = f.entry().get("human")
        shop.resolve(f.h, "done")
        k = f.opens
        f.tick(3)
        ok(human and f.hold() and f.opens == k and not f.r.running(), "…máy vẫn «chỉ người gỡ» (ghi trong sổ), web chốt cũng không tự bật", (human, f.opens))
        f.off()
    shop.move_all_queued_to_manual()


def owed_results(env, M, make, ev, shop):
    """A4: GỬI kết quả còn nợ tách khỏi việc GỠ máy."""
    ok, wait_until = env["ok"], env["wait_until"]
    H = "không ghi được sổ đơn (giả) — kiểm tra máy"

    def cut(tag, **more):
        f = M(tag)
        f.h = f.order("cu")
        f.g.behavior["freeze_on_buy"] = True
        f.r.start()
        assert wait_until(lambda: f.g.screen == "frozen", 40), f.r.text()
        with open(f.j.state_file, encoding="utf-8") as fh:
            book = json.load(fh)
        book[f.name].update(more)
        return _dead(f, book)

    # (a) máy mang dấu «chỉ người gỡ»: vẫn báo web, không gỡ dấu, web chốt cũng không tự bật
    f = cut("no-a", human=H)
    f.no_board = True
    f.tick(3)
    ok(shop.job(f.h)["status"] == "review" and f.entry().get("delivered") is True and f.entry().get("human") == H and H in f.hold() + f.said() and set(ev(f)) <= {"hỏi"} and f.opens == 0,
       "đứt giữa lúc mua + «chỉ người gỡ được» → web vẫn nhận «đối soát», dấu còn nguyên, không cần board", (shop.job(f.h)["status"], f.entry(), f.said(), ev(f)))
    shop.resolve(f.h, "done")
    f.order()
    f.tick(3)
    ok(f.opens == 0 and not f.r.running() and f.entry().get("human") == H and ev(f) == [], "…web chốt → vẫn chỉ người gỡ, không hỏi web", (f.opens, ev(f)))
    f.off()
    f = make("đối soát", "dừng")
    f.j.set(f.name, delivered=False, human=H)
    f.tick(1)
    ok(f.entry().get("delivered") is True and f.entry().get("human") == H, "kết quả «đối soát» chưa gửi + «chỉ người gỡ được» → gửi, giữ dấu", f.entry())
    f.off()

    # (b) người «Đã kiểm tra xong» trước khi web kịp nghe
    f = cut("no-b")
    f.no_board = True
    ok(f.run.ack_hold(f.name) is True and not f.hold() and f.run.owes(f.name), "người gỡ máy trước khi web kịp nghe → máy tự do, kết quả còn nợ", f.entry())
    f.tick(1)
    ok(shop.job(f.h)["status"] == "review" and f.run.owes(f.name) is None and not f.hold() and f.opens == 0 and not f.said().startswith("DỪNG"), "…bộ theo dõi tự gửi, không giữ máy lại, không bật máy", (shop.job(f.h)["status"], f.hold(), f.said()))
    k = len(f.web.ev)
    n, real = [], f.web.result
    f.web.result = lambda *a, **kw: (n.append(1), real(*a, **kw))[1]
    shop.resolve(f.h, "manual")
    f.tick(4)
    ok(n == [] and f.web.ev[k:] == [] and shop.job(f.h)["status"] == "failed", "…gửi đúng một lần, web chốt sau đó không bị động tới", (n, f.web.ev[k:]))
    f.off()

    # …web đã chốt đơn mà chưa hề nghe máy → từ chối: không đổi đơn, không giữ máy lại, báo admin một lần, thôi gửi
    f = cut("no-c")
    f.run.ack_hold(f.name)
    shop._job_of(int(f.h))["status"] = "done"
    f.alerts.clear()
    f.tick(4)
    ok(shop.job(f.h)["status"] == "done" and f.entry().get("delivered") is True and not f.hold() and len(f.alerts) == 1, "web đã chốt trước khi nghe máy → đơn không đổi, máy người đã nhận không bị giữ lại, báo admin một lần",
       (shop.job(f.h)["status"], f.hold(), f.alerts))
    f.off()
    # …máy còn mang dấu: lý do cũ không bị đè mất
    f = cut("no-d", human=H)
    shop._job_of(int(f.h))["status"] = "done"
    f.tick(3)
    ok(f.entry()["human"].startswith(H) and "không nhận lời" in f.entry()["human"], "…máy «chỉ người gỡ»: lý do mới nối sau lý do cũ", f.entry()["human"])
    f.off()

    # nhịp gửi lại thưa dần, cả với máy đã được người gỡ; đang chạy vòng nhận đơn thì để vòng đó gửi
    f = cut("no-e")
    f.run.ack_hold(f.name)
    f.run.WATCH_EVERY, f.run.WATCH_MAX, at, n = 10.0, 60.0, [], []
    real = f.web.result
    f.web.result = lambda *a, **kw: (n.append(1), real(*a, **kw))[1]
    f.web.result_down = True
    for t in range(0, 200):
        k = len(n)
        f.run.watch_once(now=1000.0 + t)
        at += [t] if len(n) > k else []
    ok(at[:5] == [0, 10, 30, 70, 130] and f.r.text().count("CHƯA gửi được") == 1, "mất mạng: gửi lại thưa dần 10 → 20 → 40 → 60 giây, nhật ký một dòng", (at, f.r.text()[-300:]))
    f.web.result_down, f.run._live_order = False, lambda name: True
    k = len(n)
    f.run.watch_once(now=5000.0)
    ok(len(n) == k, "…máy đang chạy vòng nhận đơn → bộ theo dõi không gửi chen")
    del f.run._live_order
    # đơn khác vừa ghi đè mục của máy đúng lúc đang gửi → dấu «đã gửi» không dính sang
    f.web.result = lambda *a, **kw: (f.j.set(f.name, job="999", run=1, phase="claimed", outcome=None, delivered=False), real(*a, **kw))[1]
    f.run.watch_once(now=9000.0)
    ok(shop.job(f.h)["status"] == "review" and f.entry()["job"] == "999" and f.entry()["delivered"] is False, "…máy vừa nhận đơn khác lúc đang gửi → không đánh dấu nhầm", f.entry())
    f.off()

    # đơn đang mua dở: không đổi được loại tiền của ví, không xoá được kết nối web
    import control, gui, wallets
    keep = {k: getattr(gui, k) for k in ("RUNNER", "CLAIMS", "MGR", "WEBDEV", "PRESENCE")}
    f = cut("no-vi")
    try:
        gui.RUNNER, gui.WEBDEV, gui.MGR, gui.CLAIMS = f.run, None, gui.Manager(), control.Claims(running=f.run.is_running)
        gui.PRESENCE = types.SimpleNamespace(kick=lambda: None)
        api = gui.Api()
        wallets.save(f.name, "may@example.com", "USD")
        store.save_settings({"gateway_url": "https://example.com", "gateway_key": "khoa-gia"})
        assert f.entry()["phase"] == "purchasing"
        r = api.wallet_save(f.name, {"apple_account": "may@example.com", "currency": "JPY"})
        ok(r["ok"] is False and "loại tiền" in r["error"] and wallets.get(f.name)["currency"] == "USD", "sổ còn «đang mua» (vừa mở lại app) → không đổi được loại tiền của ví", r)
        r = api.cleanup_run(["connection"])
        ok(store.get_settings().get("gateway_key") == "khoa-gia" and f.name in json.dumps(r, ensure_ascii=False), "…không xoá được kết nối web, lời nêu máy đang giữ đơn", r)
        f.run.ack_hold(f.name)
        f.web.result_down = False
        f.tick(1)
        r = [api.wallet_save(f.name, {"apple_account": "may@example.com", "currency": "JPY"}), api.cleanup_run(["connection"])]
        ok(r[0]["ok"] is True and not store.get_settings().get("gateway_key"), "(đối chứng) người đã nhận máy + web đã nghe → đổi / xoá được", r)
    finally:
        for k, v in keep.items():
            setattr(gui, k, v)
        f.off()
    shop.move_all_queued_to_manual()


# tiến trình «app thứ nhất»: làm chủ sổ, ghi đơn đang mua, rồi đứng đó tới khi bị giết
OTHER_APP = """import sys
sys.path.insert(0, sys.argv[1])
import jobflow
j = jobflow.Journal(sys.argv[2])
print("chủ" if j.own() else "không", flush=True)
j.mark_purchasing(sys.argv[3], job=sys.argv[4], proof={"job": sys.argv[4], "run": 1, "bought": 1, "total": 2, "got": "x1", "items": [{"code": "coin_1050", "qty_done": 1, "status": "skipped"}]})
j.set(sys.argv[3] + "-b", job="7", ref="don-b", run=1, phase="claimed", outcome=None, delivered=False)
print("đang mua", flush=True)
sys.stdin.read()
"""


def two_apps(env, M, shop):
    """A3: hai tiến trình thật trên cùng thư mục dữ liệu — chỉ tiến trình giữ khoá của hệ điều hành mới là chủ sổ; tiến trình kia chỉ xem, và tự tiếp quản khi chủ chết."""
    import subprocess
    ok, wait_until, jobflow = env["ok"], env["wait_until"], env["jobflow"]
    f = M("hai")
    f.h = f.order("cu")
    f.g.behavior["freeze_on_buy"] = True
    f.r.start()
    assert wait_until(lambda: f.g.screen == "frozen", 40), f.r.text()
    with open(f.j.state_file, encoding="utf-8") as fh:
        book = json.load(fh)
    f = _dead(f, book)
    f.j.disown()
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", OTHER_APP, os.path.dirname(HERE), f.dir, f.name, str(book[f.name]["job"])], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        got = [p.stdout.readline().strip(), p.stdout.readline().strip()]
        ok(got == ["chủ", "đang mua"], "(app thứ nhất làm chủ sổ, đang mua)", got)
        before = open(f.j.state_file, "rb").read()
        f.tick(4)
        logs = [e["text"] for e in f.run.logs if "chỉ xem" in e["text"]]
        ok(open(f.j.state_file, "rb").read() == before and f.web.ev == [] and shop.job(f.h)["status"] == "running" and len(logs) == 1, "app thứ hai: không đổi sổ, không gọi web, một dòng nhật ký nói vì sao", (f.web.ev, logs))
        ok("một cửa sổ / tiến trình khác" in f.hold() and "tool tắt" not in f.hold() and f.name in [c["name"] for c in f.run.customers()], "…lời giữ nói máy đang do app kia làm, không nói «tool tắt giữa lúc mua»", f.hold())
        ok(f.r.start() is False and f.run.start_machine(f.name, f.r.group, NORMAL) is False and "chỉ xem" in (f.run.data_trouble(f.name) or ""), "…không chạy được kịch bản nào trên máy đó, có lý do", f.run.data_trouble(f.name))
        ok(f.run.start_machine(f.name + "-b", f.r.group, NORMAL) is False and not f.run.is_running(f.name + "-b"), "…máy mới nhận đơn ở app kia (đang đăng nhập, chưa mua): kịch bản thường cũng không chen vào được")
        ok(f.run.start_machine(f.name + "-c", f.r.group, NORMAL) is True and wait_until(lambda: not f.run.is_running(f.name + "-c"), 10), "…máy không có đơn nào trong sổ: kịch bản thường vẫn chạy được")
        ok(f.run.ack_hold(f.name) is False and f.run.manual_begin(f.name)[0] is None and open(f.j.state_file, "rb").read() == before, "…«Đã kiểm tra xong» / «Xử lý tay» bị từ chối, sổ y nguyên")
        import gui
        keep = gui.RUNNER, gui.WEBDEV
        try:
            gui.RUNNER, gui.WEBDEV = f.run, None
            r = gui.Api().machine_ack(f.name)
        finally:
            gui.RUNNER, gui.WEBDEV = keep
        ok(r["ok"] is False and "CHƯA gỡ" in r["error"] and "chỉ xem" in r["error"] and "bấm lại sau ít giây" not in f.text(), "…nút «Đã kiểm tra xong» nói đúng lý do (cửa sổ này chỉ xem), không bảo bấm lại", (r, f.text()[-200:]))
        errs = []
        for fn in (lambda: f.j.set(f.name, human="x"), lambda: f.j.set_same(f.name, book[f.name]["job"], 1, human="x"), lambda: f.j.mark_purchasing(f.name), lambda: f.j.settle_corrupt(f.name)):
            try:
                fn()
            except store.DataError as e:
                errs.append(isinstance(e, jobflow.NotOwner) and f.dir not in str(e))
        ok(errs == [True] * 4 and open(f.j.state_file, "rb").read() == before, "…mọi đường ghi sổ đều bị từ chối (lỗi như sổ bị giữ, không lộ đường dẫn)", errs)
        f.run.pause_machine(f.name)
        f.run.resume_machine(f.name)
        ok(open(f.j.state_file, "rb").read() == before, "…«Tạm dừng» không ghi sổ")
    finally:
        p.kill()                                         # (đúng PID của mình) chủ sổ chết ngang, không kịp dọn gì
        p.wait(10)
        p.stdin.close(), p.stdout.close()
    ok(os.path.exists(os.path.join(f.dir, jobflow.OWNER)), "(tệp khoá của app đã chết còn nằm lại)")
    ok(wait_until(lambda: (f.tick(1), shop.job(f.h)["status"] == "review")[1], 15) and "1/2 gói" in shop.job(f.h)["message"], "app thứ nhất chết → app thứ hai tự tiếp quản: chuyển đối soát, gửi web kèm bằng chứng app kia đã ghi", (shop.job(f.h)["status"], shop.job(f.h)["message"], f.entry()))
    ok(f.run.viewing() == "" and any("làm chủ sổ" in e["text"] for e in f.run.logs), "…nhật ký nói đã tiếp quản")
    shop.resolve(f.h, "done")
    h2 = f.order()
    f.tick(2)
    ok(shop.wait_job(h2, ENDS, 40)["status"] == "done", "…web chốt → dọn rồi nhận đơn", f.text())
    f.off()

    # trong MỘT tiến trình nhiều bộ chạy / sổ dùng chung quyền chủ; bản web dev không giành quyền chủ của app
    d = tempfile.mkdtemp(prefix="api-chu-")
    a, b = jobflow.Journal(d), jobflow.Journal(d)
    probe = lambda: subprocess.run([sys.executable, "-X", "utf8", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import jobflow; j = jobflow.Journal(sys.argv[2]); print(j.foreign(), j.own())",
                                    os.path.dirname(HERE), d], capture_output=True, text=True, encoding="utf-8").stdout.split()
    a.set("m", job="1")
    ok(probe() == ["False", "True"], "ghi sổ khi chưa là chủ (vd bản web dev lúc app tắt) → chỉ giữ khoá trong lần ghi, không chiếm")
    ok(a.own() and b.own() and b.foreign() is False and probe() == ["True", "False"], "cùng tiến trình: sổ nào cũng là chủ; tiến trình khác thì không")
    ok(open(os.path.join(d, jobflow.OWNER), "rb").read() == b"" and shutil.copytree(d, d + "-chep") and not shutil.rmtree(d + "-chep"), "…đang giữ khoá vẫn chép được cả thư mục dữ liệu")
    a.disown()
    ok(probe() == ["False", "True"], "(thôi làm chủ → tiến trình khác nhận được)")
    f = M("web")
    f.j.disown()
    f.run.allow_api = False
    f.run.start_watch(), f.run.watch_once()
    ok(f.j._own_key() not in jobflow._OWNED, "bản web dev (không nhận đơn) không giành quyền chủ sổ")
    f.off()
    # không tạo được tệp khoá → không chứng minh được là chủ → không nhận đơn, không theo dõi
    real, jobflow._grab = jobflow._grab, lambda *a, **k: (_ for _ in ()).throw(PermissionError("cấm (giả)"))
    try:
        f = M("khong")
        f.tick(1)
        ok(f.r.start() is False and f.run._owner == "file" and any("tệp khoá" in e["text"] for e in f.run.logs), "không tạo được tệp khoá → chỉ xem, nhật ký nói vì sao", [e["text"] for e in f.run.logs])
    finally:
        jobflow._grab = real
    ok(f.r.start() is True, "…tạo được → nhận đơn như thường")
    f.off()
    shutil.rmtree(d, ignore_errors=True)
    shop.move_all_queued_to_manual()


# tiến trình «app đang làm chủ»: chỉ giữ khoá sổ đơn, không ghi gì
HOLDER = """import sys
sys.path.insert(0, sys.argv[1])
import jobflow
print("chủ" if jobflow.Journal(sys.argv[2]).own() else "không", flush=True)
sys.stdin.read()
"""


def _gui_api(f):
    """(Api, hàm trả lại): giao diện nối vào bộ chạy của máy `f`; nhóm trên đĩa có máy đó, thêm kịch bản thường."""
    import control, gui
    keep = {k: getattr(gui, k) for k in ("RUNNER", "CLAIMS", "MGR", "WEBDEV", "PRESENCE", "_gateway")}
    gui.RUNNER, gui.WEBDEV, gui.MGR, gui.CLAIMS = f.run, None, gui.Manager(), control.Claims(running=f.run.is_running)
    gui.PRESENCE, gui._gateway = types.SimpleNamespace(kick=lambda: None), lambda *a, **k: f.web
    g = store.get_group("g-test")
    orders = next(s for s in g["scripts"] if s.get("mode") == "orders")
    store.save_group(dict(g, devices=[f.name], scripts=[orders, {"id": "s-thuong", "name": "Thường", "mode": "once", "steps": [{"type": "wait", "seconds": 0.05}]}]))
    return gui.Api(), orders["id"], lambda: [setattr(gui, k, v) for k, v in keep.items()]


def viewer_and_lock(env, M, make, settle, ev, KINDS, shop):
    """Cửa sổ chỉ xem (không gửi / không hỏi web, lời giữ chỉ tới cửa sổ đang làm chủ) và app DUY NHẤT mà không mở được tệp khoá (mọi nút nói đúng lý do, tự thử lại)."""
    import subprocess
    ok, wait_until, jobflow = env["ok"], env["wait_until"], env["jobflow"]
    ADVICE = ("Chạy lại", "bấm «Đã kiểm tra xong»", "chạy kịch bản nhận đơn")

    def holder(f):
        f.j.disown()
        p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", HOLDER, os.path.dirname(HERE), f.dir], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        assert p.stdout.readline().strip() == "chủ"
        f.j._foreign_at = (0.0, False)                   # (bỏ câu trả lời nhớ từ trước khi app kia mở)
        return p

    def close(p):
        p.kill()                                         # (đúng PID của mình)
        p.wait(10)
        p.stdin.close(), p.stdout.close()

    # app chỉ xem: kết quả chưa gửi là việc của app đang làm chủ — ở đây không gửi, không hỏi, không ghi
    for kind in KINDS:
        f = make(kind, "mở lại", tag="xem")
        owe = kind == "đối soát"
        if owe:
            f.j.set(f.name, delivered=False)             # (web chỉ chốt sau khi nghe lời đối soát — ở dưới)
        else:
            settle(f, kind)
        h2, n, real = f.order(), [], f.web.result
        f.web.result = lambda *a, **kw: (n.append(1), real(*a, **kw))[1]
        own, p = f.hold(), holder(f)
        try:
            before, start = open(f.j.state_file, "rb").read(), len(f.web.ev)
            f.tick(5)
            ok(n == [] and f.web.ev[start:] == [] and f.opens == 0 and not f.r.running() and open(f.j.state_file, "rb").read() == before and shop.job(h2)["status"] == "queued",
               "app chỉ xem, máy %s → không gửi kết quả, không hỏi web, không bật máy, sổ y nguyên" % ("đối soát, kết quả chưa gửi" if owe else "treo, web đã chốt"), (n, f.web.ev[start:], f.opens))
            hold, owes = f.hold(), f.run.owes(f.name) or ""
            ok(f.run.ELSEWHERE in hold and not [a for a in ADVICE if a in hold + owes] and any(a in own for a in ADVICE), "…lời giữ chỉ tới cửa sổ đang làm chủ, không khuyên bấm nút ở cửa sổ này", (own, hold, owes))
            api, orders, back = _gui_api(f)
            try:
                got = [api.machine_run("g-test", f.name, orders), api.machine_run("g-test", f.name, "s-thuong"), api.machine_ack(f.name), api.machine_stop(f.name)]
            finally:
                back()
            ok(all(r["ok"] is False and "chỉ xem" in r["error"] and not [a for a in ADVICE if a in r["error"]] for r in got), "…các nút của máy cũng vậy", [r.get("error") for r in got])
        finally:
            close(p)
        if owe:
            ok(wait_until(lambda: (f.tick(1), f.entry().get("delivered"))[1], 20) and len(n) == 1, "…app kia đóng → gửi kết quả còn nợ, đúng một lần", (n, f.entry()))
            settle(f, kind)
        ok(wait_until(lambda: (f.tick(1), shop.job(h2)["status"] == "done")[1], 40), "…app kia đóng → tiếp quản: gửi / hỏi, dọn, nhận đơn", (n, f.text()))
        ok(any("Cửa sổ kia đã đóng" in e["text"] for e in f.run.logs), "…nhật ký nói cửa sổ kia đã đóng", [e["text"] for e in f.run.logs][-3:])
        f.off()
        shop.move_all_queued_to_manual()

    # máy chỉ người gỡ được / máy chưa rõ: lời giữ ở cửa sổ chỉ xem cũng không khuyên bấm nút ở đây
    f = make("đối soát", "mở lại", tag="xem-b")
    f.j.set(f.name, human="web đã chốt, máy chưa sạch", web_wait=dict(f.entry()["web_wait"], settled=True))
    f.j._put_unsure({"files": ["so-hong"], "at": time.time(), "all": False, "clear": [], "machines": {"m-chua-ro": {"live": False, "udid": None, "port": None, "files": ["so-hong"]}}})
    p = holder(f)
    try:
        got = f.hold(), f.run.hold_reason("m-chua-ro") or ""
        ok("máy chưa sạch" in got[0] and "CHƯA RÕ" in got[1] and all(f.run.ELSEWHERE in t.replace(". Cửa", ". cửa") and not [a for a in ADVICE if a in t] for t in got), "app chỉ xem: máy «chỉ người gỡ» và máy «chưa rõ» cũng chỉ tới cửa sổ đang làm chủ", got)
    finally:
        close(p)
    f.off()

    # app DUY NHẤT mà tệp khoá không mở được (chỉ đọc): không nhận đơn, nói đúng vì sao và phải làm gì
    f = M("khoa")
    api, orders, back = _gui_api(f)
    f.j.disown()
    path = os.path.join(f.dir, jobflow.OWNER)
    open(path, "a").close()
    os.chmod(path, 0o444)
    real = jobflow._grab
    if os.access(path, os.W_OK) and os.name != "nt":     # (root bỏ qua quyền tệp)
        jobflow._grab = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied"))
    try:
        f.tick(3)
        logs = [e["text"] for e in f.run.logs if "tệp khoá" in e["text"]]
        ok(len(logs) == 1 and "không mở được tệp khoá" in logs[0] and f.run.viewing() == "", "tệp khoá chỉ đọc → nhật ký một dòng nói đúng lý do, không nói có cửa sổ khác", logs)
        good = lambda r: r.get("ok") is False and "không mở được tệp khoá" in r["error"] and "chỉ đọc" in r["error"] and f.dir not in r["error"]
        r = api.machine_run("g-test", f.name, orders)
        ok(good(r) and not f.r.running(), "…«Chạy» một máy: nêu lý do + việc cần làm (không phải «không chạy được lúc này»)", r)
        r = api.group_run("g-test", None, orders)
        ok(good(r) and f.name in r["error"] and r["started"] == [] and f.name in r["busy"], "…chạy cả nhóm: ok = false khi không máy nào chạy, nêu lý do", r)
        r = api.group_run("g-test", None, "s-thuong")
        ok(r["ok"] is True and r["started"] == [f.name] and f.idle(10), "…kịch bản thường không cần tệp khoá → vẫn chạy", r)
        os.chmod(path, 0o644)
        jobflow._grab = real
        f.tick(1)
        logs = [e["text"] for e in f.run.logs]
        ok(any("Đã tạo được tệp khoá" in t and "nhận đơn được" in t for t in logs) and not any("Cửa sổ kia đã đóng" in t for t in logs), "…tệp hết bị giữ → tự nhận lại, nhật ký không nói sai «cửa sổ kia đã đóng»", logs[-3:])
        h = f.order()
        r = api.group_run("g-test", None, orders)
        ok(r["ok"] is True and shop.wait_job(h, ENDS, 40)["status"] == "done" and not f.run.lock_trouble(), "…chạy nhóm nhận đơn như thường", (r, f.text()))
    finally:
        os.chmod(path, 0o644)
        jobflow._grab = real
        back()
        f.off()

    # «Đã kiểm tra xong» lúc tệp khoá không mở được
    f = make("đối soát", "mở lại", tag="khoa-b")
    api, orders, back = _gui_api(f)
    f.j.disown()
    jobflow._grab = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied"))
    try:
        r = api.machine_ack(f.name)
        ok(r["ok"] is False and "CHƯA gỡ" in r["error"] and "không mở được tệp khoá" in r["error"] and f.hold(), "tệp khoá không mở được → «Đã kiểm tra xong» nói đúng lý do, máy vẫn giữ", r)
        jobflow._grab = real
        r = api.machine_ack(f.name)
        ok(r["ok"] is True and not f.hold(), "…mở được lại → bấm là gỡ", (r, f.hold()))
    finally:
        jobflow._grab = real
        back()
        f.off()
    # lời giữ lúc tệp khoá không mở được (orders.lock là một THƯ MỤC): gỡ tệp khoá trước, rồi mới tới nút (bấm lúc này thì bị từ chối)
    CORRUPT = '{"hỏng": '
    for what, kind in (("đối soát", "đối soát"), ("treo", "treo"), ("web đã chốt, chỉ người gỡ", "đối soát"), ("vừa đối soát vừa chưa rõ", "đối soát"), ("chưa rõ", None), ("sổ hỏng", None)):
        if kind and kind not in KINDS:                   # (web kiểu cũ không có đơn treo)
            continue
        f = make(kind, "mở lại", tag="khoa-d") if kind else M("khoa-d")
        if what.startswith("web đã chốt"):
            f.j.set(f.name, human="game chưa sạch — kiểm tra máy rồi bấm Chạy lại", web_wait=dict(f.entry()["web_wait"], settled=True))
        if "chưa rõ" in what:
            f.j._put_unsure({"files": ["so-hong"], "at": time.time(), "all": False, "clear": [], "machines": {f.name: {"live": False, "udid": None, "port": None, "files": ["so-hong"]}}})
        if what == "sổ hỏng":
            open(f.j.state_file, "w", encoding="utf-8").write(CORRUPT)
        said = lambda: [f.hold()] + [t for t in (f.run.owes(f.name),) if t]
        own = said()
        path = os.path.join(f.dir, jobflow.OWNER)
        f.j.disown()
        if os.path.exists(path):
            os.remove(path)
        os.mkdir(path)
        f.j._foreign_at = (0.0, False)
        try:
            first = lambda t: min(t.find(a) for a in ADVICE + (ADVICE[0].lower(),) if a in t)
            got = said()
            ok(own[0] and not [t for t in own if jobflow.OWNER in t] and all(t.count("gỡ lỗi tệp khoá «app/data/%s»" % jobflow.OWNER) == 1 and t.find("gỡ lỗi tệp khoá") < first(t) and "thư mục" in t
                                                                          and f.run.ELSEWHERE not in t and f.dir not in t for t in got),
               "tệp khoá không mở được, máy %s → lời giữ nói gỡ tệp khoá trước, rồi mới tới nút" % what, (own, got))
        finally:
            os.rmdir(path)
        ok(wait_until(lambda: said() == own, 10), "…mở được lại → lời giữ như thường", (own, said()))
        f.off()
    # tệp khoá hỏng rồi mới tới lượt một cửa sổ khác làm chủ: lý do đổi theo, mỗi lần đổi một dòng
    f = M("khoa-c")
    f.j.disown()
    jobflow._grab = lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied"))
    try:
        f.tick(2)
        jobflow._grab = real
        p = holder(f)
        try:
            f.tick(3)
            said = [e["text"] for e in f.run.logs if "tệp khoá" in e["text"] or "chỉ xem" in e["text"]]
            ok(len(said) == 2 and "tệp khoá" in said[0] and "cửa sổ / tiến trình khác" in said[1] and not f.run.lock_trouble(), "lỗi tệp khoá → có cửa sổ khác làm chủ: nhật ký nói lý do mới", said)
        finally:
            close(p)
        f.tick(1)
        ok("Cửa sổ kia đã đóng" in f.run.logs[-1]["text"], "…rồi cửa sổ kia đóng", f.run.logs[-1]["text"])
    finally:
        jobflow._grab = real
        f.off()
    shop.move_all_queued_to_manual()


def key_refused(env, M, make, ev, shop):
    """Web từ chối KHOÁ Tool lúc còn kết quả chưa gửi: tự nó không hết → nhật ký nhắc lại theo nhịp thưa, cả với máy đang giữ; gửi được thì thôi."""
    ok = env["ok"]
    for tag, free in (("máy đang giữ", False), ("máy người đã nhận", True)):
        f = make("đối soát", "mở lại", tag="khoa-api")
        f.j.set(f.name, delivered=False)
        if free:
            f.run.ack_hold(f.name)
            f.j.set(f.name, delivered=False)
        f.run.WATCH_EVERY, f.run.WATCH_MAX = 15.0, 120.0
        real, n, code = f.web.result, [], [401]

        def refuse(*a, **kw):
            n.append(1)
            if code[0] == 401 and len(n) > 20:           # (web thật: sai khoá 20 lần → chặn hẳn, không còn trả 401)
                raise GatewayError(429, "rate_limited", "giả")
            if code[0]:
                raise GatewayError(code[0], {401: "unauthorized", 429: "http_error"}.get(code[0], "server_error"), "giả")
            return real(*a, **kw)
        f.web.result = refuse
        told = lambda: f.r.text().count("nhập lại khoá Tool")
        at, was = [], told()
        for t in range(0, 7200, 5):
            f.run.watch_once(now=1000.0 + t)
            if told() > was:
                was = told()
                at.append(t)
        gaps = [b - a for a, b in zip(at, at[1:])]
        ok(at and at[0] == 0 and len(at) == 4 and all(f.run.KEY_REMIND <= g <= f.run.KEY_REMIND + 2 * f.run.WATCH_MAX for g in gaps) and len(n) > 40,
           "web từ chối khoá lúc gửi kết quả còn nợ (%s) → nhật ký nói ngay rồi nhắc lại mỗi ~30 phút, vẫn gửi lại đều" % tag, (at, len(n)))
        code[0] = 503
        k = told()
        f.run.watch_once(now=50000.0)
        ok(told() == k, "…lỗi khác thì không nhắc chuyện khoá")
        code[0], sent = 429, len(n)                      # (429 của nginx / WAF: quá nhiều lượt gọi, khoá vẫn đúng)
        for t in range(0, 7200, 5):
            f.run.watch_once(now=52000.0 + t)
        ok(told() == k and len(n) - sent > 40, "…429 không phải «rate_limited» (web chặn vì quá nhiều lượt) → vẫn gửi lại đều, không bảo nhập lại khoá", (told() - k, len(n) - sent))
        code[0] = 0
        f.run.watch_once(now=60000.0)
        k = told()
        f.run.watch_once(now=90000.0)
        ok(f.entry().get("delivered") is True and told() == k and not f.run._owing, "…nhập lại khoá → tự gửi, thôi nhắc", (f.entry(), f.run._owing))
        f.off()
    many, key = GatewayError(429, "http_error", "giả"), GatewayError(429, "rate_limited", "giả")
    ok("khoá" not in many.vi() and "thử lại" in many.vi() and "sai khoá" in key.vi() and many.kind == key.kind == "network" and [many.bad_key, key.bad_key] == [False, True],
       "câu báo 429: chỉ «rate_limited» mới nói sai khoá", (many.vi(), key.vi()))
    shop.move_all_queued_to_manual()


def other_job(env, M, make, settle, ev, KINDS, shop):
    """Web trả lời «done» đúng lần chạy nhưng là của ĐƠN KHÁC / không kèm mã đơn: không phải lời «đơn này đã chốt» → giữ máy, hỏi lại; nói một lần."""
    ok, wait_until, word = env["ok"], env["wait_until"], "không phải về đơn này"
    WRONG = (("đơn khác", lambda real: dict(real(), id="987654", status="done", hold=None)), ("thiếu mã đơn", lambda real: {k: v for k, v in dict(real(), status="done", hold=None).items() if k != "id"}))
    for kind in KINDS:
        for what, wrong in WRONG:
            tag = "%s · «done» %s" % (kind, what)
            # bộ theo dõi
            f = make(kind, "dừng")
            h2, before, opens = f.order(), f.entry(), f.opens
            f.web.answer = wrong
            f.tick(4)
            f.idle(5)
            ok(set(ev(f)) == {"hỏi"} and f.opens == opens and f.hold() and f.entry() == before and word in f.said() and f.r.text().count(word) == 1,
               "%s → bộ theo dõi không bật máy, vẫn giữ, sổ y nguyên, nhật ký một dòng" % tag, (ev(f)[:6], f.opens, f.hold()[:80], f.said(), f.r.text().count(word)))
            # vòng nhận đơn: bộ theo dõi nghe đúng «đã chốt», lần hỏi lại trước khi dọn thì web trả lạ
            asked = []
            f.web.answer = lambda real, _w=wrong: (asked.append(1), dict(real(), status="done", hold=None) if len(asked) == 1 else _w(real))[1]
            f.tick(1)
            wait_until(lambda: len(asked) >= 5, 15)
            ok(len(asked) >= 5 and "chạm" not in ev(f) and "xin" not in ev(f) and f.r.running() and word in f.said() and f.entry() == before and f.r.text().count(word) == 2,
               "%s lúc hỏi lại trước khi dọn → không chạm iPhone, không xin đơn, hỏi tiếp, nhật ký một dòng" % tag, (len(asked), ev(f)[:6], f.said(), f.r.text().count(word)))
            settle(f, kind)
            f.web.answer = lambda real: dict(real(), id=int(real()["id"]))       # (mã đơn dạng số cũng là đúng đơn)
            ok(shop.wait_job(h2, ENDS, 40)["status"] == "done" and not f.hold(), "…web trả lời đúng đơn → dọn, nhận đơn kế", (shop.job(h2)["status"], f.text()))
            f.off()
            if kind == "treo":                           # người bấm «Chạy lại» máy đang treo
                f = make(kind, "dừng")
                h2, before = f.order(), f.entry()
                f.web.answer = wrong
                f.r.start()
                wait_until(lambda: ev(f).count("hỏi") >= 5, 15)
                ok(ev(f).count("hỏi") >= 5 and set(ev(f)) == {"hỏi"} and word in f.said() and f.entry() == before and shop.job(h2)["status"] == "queued",
                   "%s, người bấm «Chạy lại» → cũng không đăng xuất khách, không xin đơn" % tag, (ev(f)[:6], f.said(), f.entry()))
                f.off()
            shop.move_all_queued_to_manual()


def opening(env, M, make, settle, ev, KINDS, shop):
    """Hai điều còn hở của việc thử mở máy lại: nghe «Tạm dừng» giữa các lần thử; chỉ lúc TỰ GỠ mới thử nhiều lần."""
    ok, wait_until = env["ok"], env["wait_until"]
    f = M("mo")
    f.no_board = True
    h = f.order()
    f.r.start()
    f.idle()
    ok(f.opens == 1 and "không mở được máy" in f.r.text() and shop.job(h)["status"] not in ENDS, "chạy thường mà không mở được máy → thử MỘT lần rồi dừng, nói lý do", (f.opens, f.r.text()[-200:]))
    f.off()
    shop.move_all_queued_to_manual()
    for kind in KINDS:
        f = make(kind, "dừng")
        settle(f, kind)
        f.no_board, f.run.OPEN_WAIT = True, 0.15
        f.tick(1)
        wait_until(lambda: f.opens >= 2, 10)
        f.run.pause_machine(f.name)
        told = wait_until(lambda: "TẠM DỪNG" in f.said(), 10)
        n = f.opens
        time.sleep(1.0)
        ok(told and f.opens == n and f.r.running() and "chạm" not in ev(f), "%s: «Tạm dừng» lúc đang chờ thử mở máy lại → không mở nữa, trạng thái nói đang tạm dừng" % kind, (told, n, f.opens, f.said()))
        f.no_board = False
        h2 = f.order()
        f.run.resume_machine(f.name)
        ok(shop.wait_job(h2, ENDS, 40)["status"] == "done", "…«Tiếp tục» → mở được máy, dọn, nhận đơn", f.text())
        f.off()
    shop.move_all_queued_to_manual()


if __name__ == "__main__":
    argv, sys.argv = sys.argv, sys.argv[:1] + [a for a in sys.argv[1:] if a == "--old-shop"]
    import test_api_mode as T
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-data-")
    SHOP, RIGS = T.make_shop(), []

    def RIG(game, **kw):
        RIGS.append(T.Rig(SHOP, game, **kw))
        return RIGS[-1]
    try:
        run(vars(T), SHOP, RIG, RIGS)
    finally:
        SHOP.close()
    print("\n%d đạt, %d hỏng" % (T.PASS, T.FAIL))
    sys.exit(1 if T.FAIL else 0)
