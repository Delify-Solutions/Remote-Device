#!/usr/bin/env python3
"""
order_merge_faults.py — phần 54 của test_api_mode.py: chỗ GẶP NHAU của «máy chưa rõ» (sổ đơn hỏng đã cất — phần 52) và «web chốt đơn thì máy tự gỡ» (phần 53).
Luật chung: máy chưa rõ không bao giờ tự gỡ / tự dọn / tự nhận đơn vì web chốt đơn khác, và khi dọn thì dọn như lúc tự gỡ (nhìn hộp Apple trước, không bấm).
Chạy riêng: `PYTHONUTF8=1 python app/tests/order_merge_faults.py`.
"""
from __future__ import annotations
import ast, importlib.util, json, os, re, shutil, subprocess, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [p for p in (os.path.dirname(HERE), HERE) if p not in sys.path]

import jobflow
import store
from gateway import Gateway, GatewayError
from io_faults import fail_replace

USER, UNSURE, WORD, ENDS = "khach@example.com", "api_unsure.json", "CHƯA RÕ", ("done", "failed", "review")
OPS = os.path.join(os.path.dirname(os.path.dirname(HERE)), "ops", "may-phu")
NORMAL = {"id": "s-thuong", "name": "Thường", "mode": "once", "steps": [{"type": "home"}]}


def run(env, shop, rig, rigs):
    ok, wait_until, OLD = env["ok"], env["wait_until"], env["OLD_SHOP"]
    print("\n== 54. Máy «chưa rõ» gặp «web chốt đơn thì tự gỡ»: không đường nào vòng qua đường kia ==")
    import fake_shop, usbheal
    TW, TT = lambda t: {"type": "wait_text", "text": t, "timeout": 3}, lambda t: {"type": "tap_text", "text": t}
    NAV = [TT("Cửa hàng"), {"type": "wait_text", "text": "eFootball Coins", "timeout": 1}]
    EF = {"login": [{"type": "launch", "app": "efootball", "fresh": True}, TW("Nhấn để bắt đầu"), TT("Data Transfer"), TW("Konami ID"), TT("Đăng nhập"),
                    {"type": "type", "text": "{{username}}"}, {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
          "nav": NAV, "finish": [dict(TT("Đóng|OK|Close"), optional=True), {"type": "home"}]}
    real_data, real_wait, real_poll, had, n = store.DATA_DIR, store.BUSY_WAIT, jobflow.JobFlow.HOLD_POLL, shop.features, [0]
    store.BUSY_WAIT, jobflow.JobFlow.HOLD_POLL, tmp0 = 0.002, 0.1, tempfile.mkdtemp(prefix="api-gop-")
    if not OLD:
        shop.features = tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)
    real_heal, usbheal.heal = usbheal.heal, lambda *a, **k: ("skipped", "")

    class Spy(Gateway):
        def __init__(self, *a):
            super().__init__(*a)
            self.ev, self.sent, self.down, self.after = [], [], False, None

        def claim(self, device, *a, **k):
            self.ev.append((device, "xin"))
            return super().claim(device, *a, **k)

        def job(self, *a, **k):
            self.ev.append(("", "hỏi"))
            return super().job(*a, **k)

        def result(self, jid, res, message=None, *a, **k):
            if self.down:
                raise GatewayError(0, "network", "mất mạng (giả)")
            self.sent.append((str(jid), res, message or ""))
            out = super().result(jid, res, message, *a, **k)
            if self.after:
                self.after()
            return out

    class Farm:
        """Hai máy giả A, B chung một bộ chạy + một sổ đơn; mở lại app = bộ chạy + sổ mới tinh trên cùng thư mục."""

        def __init__(self, tag="", ef=True, old=None, names="AB"):
            if old is None:
                n[0] += 1
                self.pool, self.dir, self.ef = "game-g%d" % n[0], os.path.join(tmp0, "%02d" % n[0]), ef
                os.makedirs(self.dir)
                shop.add_game(self.pool, self.pool, env["RULES"], env["OTP_CFG"], packages=[env["COIN"]])
                self.name = {k: "%s-g%02d" % (k, n[0]) for k in names}
                self.game = {k: env["FakeGame"]({USER: {"password": "PassA#1", "otp": None, "owned": set()}}, **({"transfer": True} if ef else {})) for k in names}
                self.tag, self.k = tag, 0
            else:
                self.__dict__.update({k: getattr(old, k) for k in ("pool", "dir", "ef", "name", "game", "tag", "k")})
            store.DATA_DIR = self.dir
            self.rig = {k: rig(self.game[k], name=self.name[k], gateway_cls=Spy, pool=self.pool, local_steps=EF if self.ef else {"nav": NAV}, journal_dir=self.dir) for k in self.name}
            r = self.r = self.rig["A"]
            self.a, self.g, self.run, self.j, self.web, self.alerts, self.after_home = self.name["A"], self.game["A"], r.runner, r.journal, r.client, [], None
            script = json.loads(json.dumps(r.script))
            if old is None:
                for k in self.name.values():
                    store.upsert_device(k, "UDID-" + k)
                store.save_group({"id": "g-test", "name": "Nhóm thử", "devices": list(self.name.values()), "scripts": [script, NORMAL]})
            self.run.NOT_READY_WAIT, self.run.WATCH_EVERY, self.run.WATCH_MAX, self.run.MANUAL_QUIET, self.run.MAX_FAULTS, self.run.REREAD_WAIT = 0.1, 0.0, 0.0, 0.0, 99, 0.02
            self.run.alert = lambda ev, name, lines, photo=None: self.alerts.append((ev, name, " ".join(lines)))
            by = {self.name[k]: x.nav for k, x in self.rig.items()}
            for k, x in self.rig.items():
                x.runner, x.journal, x.client, x.logs = self.run, self.j, self.web, r.logs
                x.script = script
                x.group = {"id": "g-test", "name": "Nhóm thử", "devices": list(self.name.values())}
                x.nav.e.udid = "UDID-" + x.name
                x.nav.h.port = "PORT-" + x.name
                x.nav.e.relaunch = lambda app, _g=self.game[k]: setattr(_g, "screen", "title" if self.ef else ("main" if _g.user else "login"))
                real = x.nav.h.send

                def send(cmd, *a, _n=x.name, _real=real, _g=self.game[k], **kw):
                    if cmd != "status":
                        self.web.ev.append((_n, "chạm"))
                    out = _real(cmd, *a, **kw)
                    if cmd == "combo gui h" and self.after_home:
                        _g.screen = self.after_home
                    return out
                x.nav.h.send = send
            self.opened = []
            self.run._session = lambda name: (self.opened.append(name), by[name])[1]
            self.run.ident = lambda name: (next((d.get("udid") for d in store.get_devices() if d["name"] == name), None), None)

        def reopen(self):
            self.off()
            h, bought = getattr(self, "h", None), getattr(self, "bought", 0)
            f = Farm(old=self)
            f.h, f.bought = h, bought
            return f

        def off(self):
            self.run.stop_all(force=True)
            wait_until(lambda: not self.run.running_names(), 15)

        def order(self, qty=1):
            self.k += 1
            return shop.create_order("T-054%s-%d-%d" % (self.tag, n[0], self.k), USER, "PassA#1", [{"code": "coin_1050", "qty": qty}], pool=self.pool)

        def files(self, part):
            return sorted(x for x in os.listdir(self.dir) if part in x)

        def spoil(self, by="B"):
            """Sổ hỏng (mất đuôi) rồi máy `by` gặp và cất đi, không qua vòng nhận đơn của nó."""
            with open(self.j.state_file, "rb") as fh:
                b = fh.read()
            with open(self.j.state_file, "wb") as fh:
                fh.write(b[:-9])
            self.j.settle_corrupt(self.name[by])
            self.j.take_broken(self.name[by])

        def book(self):
            try:
                with self.j.lock, open(self.j.state_file, encoding="utf-8") as fh:      # (giữ khoá sổ: máy đang chạy có thể đang thay tệp — Windows từ chối mở lúc đó)
                    return json.load(fh)
            except FileNotFoundError:
                return {}

        def entry(self):
            return self.book().get(self.a) or {}

        def hold(self, k="A"):
            return self.run.hold_reason(self.name[k]) or ""

        def unsure(self, k="A"):
            return self.run._unsure_hold(self.name[k]) is not None

        def stuck(self):
            """Đổi dấu của A thành «chưa rõ» hẳn (như khi dấu đã qua một lần chạy lại)."""
            self.j.keep_unsure(self.a)

        def tick(self, k=3):
            for _ in range(k):
                self.run.watch_once()
                time.sleep(0.02)

        def idle(self, t=30):
            return wait_until(lambda: not self.r.running(), t)

        def text(self):
            return self.r.text()[-500:]

        def touched(self, start=0):
            return [x for x in self.web.ev[start:] if x == (self.a, "chạm")]

        def asked(self, start=0):
            return [x for x in self.web.ev[start:] if x == (self.a, "xin")]

        def said(self):
            return (self.run.status().get(self.a) or {}).get("status") or ""

        def normal(self):
            yes = self.run.start_machine(self.a, self.r.group, NORMAL)
            self.idle(10)
            return yes

    def make(kind, ef=True, tag="", names="AB"):
        """Máy A đang giữ đơn `kind` (treo / đối soát), đã thôi chạy; game còn ở tài khoản khách."""
        f = Farm(tag, ef, names=names)
        f.h = f.order()
        f.g.behavior["shop_locked" if kind == "treo" else "freeze_on_buy"] = True
        f.r.start()
        if kind == "treo":
            assert wait_until(lambda: (f.r.status().get("login_hold") or {}).get("can_resume"), 40), f.r.text()
            f.r.stop()
        else:
            assert f.idle(60) and shop.job(f.h)["status"] == "review", (shop.job(f.h)["status"], f.r.text())
        f.g.behavior.pop("shop_locked", None), f.g.behavior.pop("freeze_on_buy", None)
        f.g.screen, f.bought = "main", len(f.g.purchases)
        return f

    def both(ef=True, tag="hai"):
        """Máy A mang CẢ HAI dấu, qua đường thật: đang làm đơn thì tắt app, sổ hỏng bị B cất, chạy lại A → web còn giao đơn → đối soát (web_wait) mà máy vẫn «chưa rõ»."""
        f = Farm(tag, ef)
        f.h = f.order()
        jb = f.web.claim(f.a, f.pool)["job"]
        f.web.progress(jb["id"], "purchasing", "x", run=jb.get("run"))
        f.j.set(f.a, job=jb["id"], ref=jb.get("ref"), run=jb.get("run"), phase="claimed")
        f.j.mark_purchasing(f.a, job=jb["id"])
        f.g.user, f.g.screen, f.bought = USER, "main", 0
        f.spoil()
        f.r.start()
        assert f.idle() and shop.job(f.h)["status"] == "review", (shop.job(f.h), f.r.text())
        return f

    def settle(f, kind="đối soát", done=True):
        if kind == "treo":
            assert (shop.admin_hold_done if done else shop.admin_hold_cancel)(f.h) is None
        else:
            shop.resolve(f.h, "done" if done else "manual")

    KINDS = ["đối soát"] if OLD else ["treo", "đối soát"]
    try:
        # ---------- chưa rõ + web chốt đơn: không tự gỡ, chỉ người; bền qua mở lại app; người gỡ được ----------
        for ef in (True, False):
            f = both(ef)
            kind = "eFootball" if ef else "kiểu cũ"
            ok(f.unsure() and f.entry().get("web_wait") and shop.job(f.h)["message"], "(%s: máy mang cả dấu «chưa rõ» lẫn đơn chờ đối soát)" % kind, f.entry())
            why = f.hold()
            ok("đối soát" in why and WORD in why and f.files(".corrupt-")[0] in why, "%s: lời giữ nói CẢ HAI lý do, nêu tệp sổ đã cất" % kind, why)
            ok(f.run.unsure_only(f.a) is False and f.run.status()[f.a]["unsure"] is False, "…không bị coi là «chỉ chưa rõ»", f.run.status()[f.a])
            settle(f)
            h2 = f.order()
            for again in (False, True):
                if again:
                    f = f.reopen()
                    ok(f.run.unsure_only(f.a) is False and WORD in f.hold() and "đối soát" in f.hold(), "…mở lại app: vẫn đủ hai lý do", f.hold())
                start = len(f.web.ev)
                f.opened.clear()
                f.tick(4)
                ok(not f.touched(start) and not f.asked(start) and not f.r.running() and not f.opened and f.hold() and "người" in f.said() and shop.job(h2)["status"] == "queued" and f.normal() is False,
                   "%s · %s: web chốt đơn đối soát của máy còn «chưa rõ» → KHÔNG tự gỡ / dọn / nhận đơn, nói chỉ người gỡ được" % (kind, "mở lại app" if again else "app đang mở"),
                   (f.web.ev[start:], f.said(), f.opened))
            with fail_replace(os.path.join(f.dir, UNSURE)):
                import gui
                keep, gui.RUNNER = (gui.RUNNER, gui.WEBDEV), f.run
                gui.WEBDEV = None
                try:
                    no = gui.Api().machine_ack(f.a)
                finally:
                    gui.RUNNER, gui.WEBDEV = keep
            ok(no.get("ok") is False and UNSURE in no["error"] and f.unsure() and f.entry().get("web_wait"), "«Đã kiểm tra xong» không ghi được dấu → chưa gỡ gì, nêu ĐÚNG tệp dấu", no)
            ok(f.run.ack_hold(f.a) is True and not f.hold() and not f.unsure() and not f.entry().get("web_wait"), "…ghi được → gỡ cả hai", (f.hold(), f.entry()))
            f = f.reopen()
            ok(not f.hold(), "…bền qua mở lại app", f.hold())
            f.off()
            shop.move_all_queued_to_manual()

            # người bấm chạy kịch bản nhận đơn thay cho lời xác nhận: hỏi web, dọn, làm đơn kế, hết cả hai dấu
            f = both(ef, "chay")
            settle(f)
            h2, start = f.order(), len(f.web.ev)
            ok(f.r.start() is True and shop.wait_job(h2, ENDS, 60)["status"] == "done" and f.web.ev[start][1] == "xin" and not f.unsure() and not f.entry().get("human"),
               "%s: người chạy lại kịch bản nhận đơn → hỏi web trước, dọn, làm trọn đơn kế" % kind, (f.web.ev[start:start + 6], shop.job(h2)["status"], f.text()))
            f.off()

        # ---------- sổ bị máy khác cất ĐÚNG LÚC máy đang tự gỡ ----------
        for kind in KINDS:
            for when in ("lúc mở máy", "lúc hỏi web", "đang dọn"):
                f = make(kind, tag="giua")
                settle(f, kind)
                h2, once = f.order(), []

                def cut(_f=f, _once=once):
                    if not _once:
                        _once.append(1)
                        _f.spoil()
                if when == "lúc mở máy":
                    real = f.run._session
                    f.run._session = lambda name, _r=real: (cut(), _r(name))[1]
                elif when == "lúc hỏi web":
                    real = f.web.job
                    f.web.job = lambda *a, _r=real, _f=f, **k: (_f.r.running() and cut(), _r(*a, **k))[1]
                else:
                    real = f.run._clean_held
                    f.run._clean_held = lambda *a, _r=real: (_r(*a), cut())[0]
                start = len(f.web.ev)
                f.tick(1)
                wait_until(lambda: once, 20)
                wait_until(lambda: not f.r.running() or shop.job(h2)["status"] in ENDS, 40)
                if when != "lúc mở máy" and kind == "treo":
                    # máy đang cầm bản ghi treo (web vừa chốt đúng đơn đó) và ghi được nó vào sổ mới → máy tự biết mình giữ gì, dọn xong nhận đơn tiếp là đúng
                    ok(shop.job(h2)["status"] == "done" and len(f.g.purchases) == f.bought + 1, "%s · sổ bị cất %s: máy ghi được mục của mình vào sổ mới → dọn, nhận đơn tiếp" % (kind, when), f.text())
                else:
                    ok(not f.r.running() and f.hold() and not f.asked(start) and (when == "đang dọn" or not f.touched(start)) and shop.job(h2)["status"] == "queued",
                       "%s · sổ bị cất %s → DỪNG giữ, không xin đơn%s" % (kind, when, "" if when == "đang dọn" else ", không chạm iPhone"), (f.web.ev[start:][:8], f.hold(), f.text()))
                    f.tick(3)
                    f = f.reopen()
                    f.tick(3)
                    ok(WORD in f.hold() and not f.r.running() and not f.web.ev and f.normal() is False, "…mở lại app: vẫn giữ («chưa rõ»), không tự làm gì", (f.hold(), f.web.ev))
                f.off()
                shop.move_all_queued_to_manual()

        # ---------- máy chưa rõ mà còn hộp Apple: nhìn trước, không bấm ----------
        for ef in (True, False):
            for how in ("mở sẵn", "hiện sau khi dọn", "không đọc được màn hình"):
                if not ef and how != "mở sẵn":
                    continue
                f = make("đối soát", ef, "apple")
                settle(f)
                f.spoil()
                f = f.reopen()
                f.r.script["orders"]["check_keyboard"] = True
                f.r.nav.ensure_english = lambda _f=f: (_f.web.ev.append((_f.a, "chạm")), (True, ""))[1]
                clicks, h2 = f.g.clicks, f.order()
                if how == "mở sẵn":
                    f.g.screen = "store_ok"
                elif how == "hiện sau khi dọn":
                    f.after_home = "store_ok"
                else:
                    real, shots = f.r.nav.e.text_lines, []
                    f.r.nav.e.text_lines = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("đọc hỏng (giả)"))
                f.r.start()
                f.idle(60)
                tag = "%s · hộp Apple %s" % ("eFootball" if ef else "kiểu cũ", how)
                ok(not f.r.running() and ("Apple" in f.hold()) and f.unsure() and f.g.clicks == clicks and shop.job(h2)["status"] == "queued",
                   "máy chưa rõ, %s → dừng giữ, 0 lần bấm, chưa gỡ dấu, không nhận đơn" % tag, (f.hold(), f.g.clicks - clicks, f.text()))
                if how != "hiện sau khi dọn":
                    ok(not f.touched(), "…không chạm iPhone (kể cả kiểm ngôn ngữ / bàn phím)", f.web.ev)
                f = f.reopen()
                f.tick(3)
                ok(WORD in f.hold() and not f.web.ev, "…mở lại app: vẫn giữ", (f.hold(), f.web.ev))
                f.g.screen = "main"
                ok(f.r.start() is True and shop.wait_job(h2, ENDS, 60)["status"] == "done" and f.g.clicks > clicks and not f.unsure(), "…người đóng hộp rồi chạy lại → dọn, nhận đơn, hết dấu", f.text())
                f.off()
        shop.move_all_queued_to_manual()

        evidence(env, Farm, make, both, settle, shop)
        narrow(env, Farm, make, settle, KINDS, shop)
        noname(env, Farm, make, settle, KINDS, shop)
        gates(env, Farm, make, both, settle, shop)
        census_gate(env, make, both, settle)
    finally:
        store.DATA_DIR, store.BUSY_WAIT, jobflow.JobFlow.HOLD_POLL, shop.features, usbheal.heal = real_data, real_wait, real_poll, had, real_heal
        for x in rigs:
            if x.running():
                x.stop(force=True, wait=5)
        shutil.rmtree(tmp0, ignore_errors=True)


def evidence(env, Farm, make, both, settle, shop):
    """Bằng chứng đã mua + tệp sổ đã cất trong lời gửi web / báo admin; kết quả còn nợ của máy chưa rõ."""
    ok, wait_until = env["ok"], env["wait_until"]
    # sổ hỏng khi máy đã có bằng chứng mua: tệp cất còn bằng chứng, lời báo nêu đúng tệp
    f = Farm("proof")
    f.h = f.order(2)
    f.g.behavior["slow_result"] = 3
    real, got = f.j._write, []

    def die(d):
        real(d)
        p = (d.get(f.a) or {}).get("proof") or {}
        if p.get("bought") == 1 and not got:
            got.append(json.loads(json.dumps(d)))
            f.run.workers[f.a]["abort"].set()
    f.j._write = die
    f.web.down = True
    f.r.start()
    ok(wait_until(lambda: got, 60), "(máy A đã mua chắc 1/2 gói, bằng chứng đã nằm trong sổ)", f.text())
    f.off()
    with open(f.j.state_file, "w", encoding="utf-8") as fh:
        json.dump(got[0] if got else {}, fh, ensure_ascii=False)             # (đúng thứ còn trên đĩa nếu app chết lúc đó)
    f.g.screen = "main"
    f = f.reopen()
    f.spoil()
    [aside] = f.files(".corrupt-")
    with open(os.path.join(f.dir, aside), encoding="utf-8") as fh:
        ok('"proof"' in fh.read() and WORD in f.hold() and aside in f.hold() and not f.entry(), "sổ có bằng chứng mua bị cất → tệp cất còn bằng chứng, máy «chưa rõ», lời giữ nêu đúng tệp", f.hold())
    f.r.start()
    f.idle()
    m = shop.job(f.h)["message"] or ""
    ok(shop.job(f.h)["status"] == "review" and aside in m and "TRƯỚC KHI chốt" in m and not f.touched() and len(m) <= 500, "…chạy lại: web còn giao đơn → đối soát, lời gửi nêu tệp + dặn đối chiếu trước khi chốt", m)
    f.off()

    # kết quả sổ không ghi được + sổ bị cất (LedgerLost gặp «chưa rõ»): lời gửi có bằng chứng ĐỨNG TRƯỚC danh sách tệp, dù có hàng chục tệp cũ
    f = Farm("mat")
    f.h = f.order(2)
    real_mark, state = f.j.mark_purchasing, []

    def mark(dev, **k):
        if (k.get("proof") or {}).get("bought") == 1:
            state.append(1)
            raise store.DataBusy("sổ đang bị giữ (giả)")
        return real_mark(dev, **k)
    f.j.mark_purchasing = mark
    real_set = f.j.set
    f.j.set = lambda dev, **k: (_ for _ in ()).throw(store.DataBusy("sổ đang bị giữ (giả)")) if state and k.get("phase") == "finished" else real_set(dev, **k)
    f.r.start()
    f.idle(60)
    f.j.mark_purchasing, f.j.set = real_mark, real_set
    ok(state and f.hold() and len(f.g.purchases) == 1, "ghi bằng chứng hỏng sau gói 1 → dừng giữ, không mua gói 2", (f.hold(), f.g.purchases))
    for k in range(14):
        with open(os.path.join(f.dir, "api_state.json.corrupt-20260101-0000%02d" % k), "w") as fh:
            json.dump({"x": {"job": str(shop.job_id(f.h))}}, fh)
    f.spoil()
    f.stuck()
    why, new = f.hold(), f.files(".corrupt-")[-1]
    ok("không ghi được sổ đơn" in why and WORD in why and new in why, "sổ không ghi được + sổ bị cất: lời giữ nói CẢ HAI, nêu tệp", why)
    settled = len(f.web.ev)
    f.tick(3)
    ok(not f.r.running() and not f.touched(settled) and not f.asked(settled), "…chỉ người gỡ: bộ theo dõi không làm gì", f.web.ev[settled:])
    f.g.screen = "main"
    f.r.start()
    f.idle()
    m = shop.job(f.h)["message"] or ""
    ok(shop.job(f.h)["status"] == "review" and "1/2" in m and new in m and m.index("1/2") < m.index(new) and "TRƯỚC KHI chốt" in m and "tệp nữa" in m and len(m) <= 500,
       "…lời gửi web: «đã mua 1/2» đứng trước danh sách tệp (mới trước, «và N tệp nữa»), còn lời dặn đối chiếu trước khi chốt, ≤ 500 chữ", (len(m), m))
    f.off()
    note = f.j.aside_note("khong-co")
    ok(new in note and "corrupt-20260101-000000" not in note and "tệp nữa" in note and len(note) < 260, "danh sách tệp trong lời gửi web: mới trước, gọn", (len(note), note))

    # Telegram: «web không còn giao đơn nào» của máy có rất nhiều tệp → lời dặn đứng trước tệp, còn trong phần đầu tin
    f = make("đối soát", tag="tele")
    settle(f)
    f.spoil()
    with f.j.lock:
        m = f.j.read_unsure()
    m["machines"][f.a]["files"] = ["api_state.json.corrupt-2026%04d-000000" % k for k in range(200)] + m["machines"][f.a]["files"]
    m["machines"][f.a]["live"] = False
    store.write_json(f.j.unsure_file, m)
    f = f.reopen()
    f.r.start()
    wait_until(lambda: any("KHÔNG còn giao" in t for _, _, t in f.alerts), 30)
    said = next((t for _, _, t in f.alerts if "KHÔNG còn giao" in t), "")
    ok("TRƯỚC KHI chốt" in said and f.files(".corrupt-")[-1] in said and len(said) < 1000, "báo admin: còn lời dặn đối chiếu trước khi chốt + tệp mới nhất, không bị cắt", (len(said), said[:600]))
    f.off()
    shop.move_all_queued_to_manual()

    # kết quả còn nợ của máy chưa rõ: gửi đúng đơn + lần chạy, không gỡ dấu, không chạm máy
    f = make("đối soát", tag="no")
    f.j.set(f.a, delivered=False)
    e = f.entry()
    f.spoil()
    f.j.set(f.a, **e)                       # (sổ mới có lại mục của máy, vd chép tay sổ cũ về)
    f.stuck()
    k = len(f.web.sent)
    f.tick(2)
    ok([x[:2] for x in f.web.sent[k:]] == [(str(e["job"]), "review")] and f.entry().get("delivered") is True and f.unsure() and f.entry().get("web_wait"), "máy chưa rõ còn nợ kết quả → gửi đúng đơn đó, dấu «chưa rõ» còn nguyên",
       (f.web.sent[k:], f.unsure(), f.entry()))
    settle(f)
    start = len(f.web.ev)
    f.tick(3)
    ok(not f.touched(start) and not f.asked(start) and f.unsure() and not f.r.running(), "…web chốt sau đó → vẫn chỉ người gỡ", f.web.ev[start:])
    f.off()
    # sổ bị máy khác cất ĐÚNG lúc web đang nhận kết quả: không được đẻ ra một mục trống làm máy thành «rõ»
    f = Farm("khe")
    f.h = f.order()
    f.g.behavior["freeze_on_buy"] = True
    f.web.after = lambda: (setattr(f.web, "after", None), f.spoil())
    f.r.start()
    f.idle(60)
    f.g.behavior.pop("freeze_on_buy", None)
    g = f.reopen()
    ok(shop.job(f.h)["status"] == "review" and WORD in g.hold() and g.normal() is False, "sổ bị cất đúng lúc gửi «đối soát» → mở lại app máy vẫn bị giữ", (g.hold(), g.entry()))
    g.off()


def gates(env, Farm, make, both, settle, shop):
    """Bảy cổng chặn: mỗi cổng xét đủ bốn tình trạng của máy (đối soát, đứt giữa lúc mua, chỉ người gỡ, chưa rõ) — không có lần chạy nào trong bộ nhớ (app vừa mở lại)."""
    ok, wait_until = env["ok"], env["wait_until"]
    if "webview" not in sys.modules:
        sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
    import control, gui, install_defaults, usbheal, wallets
    from pathlib import Path
    keep = {k: getattr(gui, k) for k in ("RUNNER", "WEBDEV", "_ios_udids", "_driver_job", "esp", "PRESENCE")}
    maps, sess = dict(gui.MGR.board_map), dict(gui.MGR.sessions)
    real_probe, real_list = gui.prober.identify, gui.ios.list_connected

    def state(what):
        if what in ("chưa rõ", "chưa rõ (cả hai dấu)"):
            f = both(tag="cong") if "hai" in what else make("đối soát", tag="cong")
            if "hai" not in what:
                f.spoil()
                f.stuck()
            return f.reopen()
        f = make("đối soát", tag="cong")
        if what == "đứt giữa lúc mua":
            f.j.set(f.a, phase="purchasing", outcome=None, delivered=False)
        elif what == "chỉ người gỡ":
            f.j.set_same(f.a, f.entry()["job"], f.entry().get("run"), human="còn hộp Apple (giả)")
        elif what == "web đã chốt, máy còn phải dừng":
            e = f.entry()
            f.j.set(f.a, outcome={"result": "failed", "message": "x"}, delivered=True, web_wait=dict(e["web_wait"], settled=True), human="lỗi máy (giả)")
        elif what == "có mục sổ thiếu mã đơn":
            f.off()
            store.write_json(f.j.state_file, {f.a: {k: v for k, v in f.entry().items() if k not in ("job", "ref", "run")}})
        return f.reopen()
    flashed = []
    gui._ios_udids, gui._driver_job, gui.WEBDEV = lambda *a: set(), lambda: None, None
    gui.PRESENCE = types.SimpleNamespace(kick=lambda: None, state=lambda: {})
    err = lambda r: (r.get("error") or r.get("log") or "") if isinstance(r, dict) and not r.get("ok") else ""

    def call(fn):
        try:
            fn()
            return ""
        except Exception as e:
            return str(e)
    try:
        for what in ("đối soát", "đứt giữa lúc mua", "chỉ người gỡ", "web đã chốt, máy còn phải dừng", "có mục sổ thiếu mã đơn", "chưa rõ","chưa rõ (cả hai dấu)"):
            f = state(what)
            f.j.disown()                                 # (app chưa chạy bộ theo dõi: chưa ai đổi «purchasing»)
            gui.RUNNER, api, a, b = f.run, gui.Api(), f.a, f.name["B"]
            f.run.ident = gui._ident_now
            gui.esp = types.SimpleNamespace(probe=lambda port: {"name": {"P-A": a}.get(port)}, chip_info=lambda *x, **k: flashed.append(x) or {"ok": True},
                                            flash=lambda *x, **k: flashed.append(x) or {"ok": True}, erase=lambda *x, **k: flashed.append(x) or {"ok": True})
            gui.MGR.board_map.clear(), gui.MGR.sessions.clear()
            store.save_group({"id": "g-khac", "name": "Nhóm khác", "devices": [a], "scripts": [NORMAL]})
            store.save_group({"id": "g-trong", "name": "Nhóm trống", "devices": ["may-ngoai"], "scripts": []})      # (máy B cũng có thể «chưa rõ»)
            wallets.save(a, "vi@example.com", "JPY")
            store.save_settings({"gateway_url": "https://cu.example.com", "gateway_key": "khoa-cu"})
            # (dò board P-7 của máy KHÁC là việc phải làm mới biết nó đang nối iPhone nào; đụng tới board P-A của máy đang giữ thì không được)
            gui.prober.identify = lambda port, cands: (port == "P-A" and flashed.append(port), (cands[0], [(cands[0], 9)], None))[1]
            gui.ios.list_connected = lambda: [{"udid": "UDID-" + a, "name": "x"}]
            busy = []
            real_heal, real_win = usbheal.heal, usbheal.windows
            usbheal.windows, usbheal.heal = (lambda: True), (lambda udid, log, busy=None, _b=busy: _b.append(busy()) or ("skipped", "x"))
            try:
                f.run._usb_heal(b, types.SimpleNamespace(e=types.SimpleNamespace(udid="u")), lambda *x: None, {})
            finally:
                usbheal.windows, usbheal.heal = real_win, real_heal
            inst = os.path.join(f.dir, "cai", "app")
            os.makedirs(os.path.join(inst, "data"))
            open(os.path.join(inst, "gui.py"), "w").close(), open(os.path.join(f.dir, "cai", "VERSION"), "w").close()
            for x in os.listdir(f.dir):
                if x.startswith("api_"):
                    shutil.copy(os.path.join(f.dir, x), os.path.join(inst, "data", x))
            host = control.StandaloneHost()
            table = [("đổi tên máy", lambda: gui._rename_precheck(a, "iPhoneFarm-77", "P-A")[0]),
                     ("nạp board của máy", lambda: err(api.esp_flash("P-A", "iPhoneFarm-77"))),
                     ("nạp tên máy đó lên board khác", lambda: err(api.esp_flash("P-9", a))),
                     ("xoá nhóm đã giữ đơn / có máy đó", lambda: err(api.group_delete("g-test"))),
                     ("dò máy", lambda: err(api.probe_match(a))),
                     ("dò máy khác ra đúng iPhone đó", lambda: err(api.probe_match("ten-la"))),
                     ("đặt lại cấu hình lúc cài", lambda: call(lambda: install_defaults.reset(Path(inst), True))),
                     ("lệnh farm lúc app đóng", lambda: host.acquire(a) or ""),
                     ("…xem màn hình lúc app đóng", lambda: call(lambda: host.eyes(a))),
                     ("đổi loại tiền ví", lambda: err(api.wallet_save(a, {"apple_account": "vi@example.com", "currency": "CHF"}))),
                     ("bỏ ví", lambda: err(api.wallet_remove(a))),
                     ("đổi sang web nạp khác", lambda: err(api.gateway_save("https://khac.example.com", "khoa-moi"))),
                     ("xoá máy", lambda: err(api.delete_device(a))),
                     ("chạy kịch bản thường", lambda: (api.group_run("g-khac", [a], NORMAL["id"]).get("held") or {}).get(a))]
            if "chưa rõ" in what:
                table.append(("xoá nhóm KHÁC có máy đó", lambda: err(api.group_delete("g-khac"))))
            left = []
            for gate, fn in table:
                gui.MGR.board_map.update({a: "P-A", "ten-la": "P-7"})
                got = fn()
                if not got or f.dir in got or flashed:
                    left.append((gate, got, list(flashed)))
                    flashed.clear()
            ok(not left, "máy %s (app vừa mở lại): %d cổng đều chặn" % (what, len(table)), left)
            ok(busy == [True], "…không khởi động lại phần nhận iPhone dùng chung", busy)
            ok(store.get_group("g-test") and wallets.get(a)["currency"] == "JPY" and store.get_settings()["gateway_url"] == "https://cu.example.com", "…không gì bị đổi")
            ok(f.j._own_key() not in jobflow._OWNED, "…hỏi các cổng không chiếm quyền chủ sổ")
            ok(err(api.group_delete("g-trong")) == "" and store.get_group("g-trong") is None, "…nhóm không liên quan vẫn xoá được")
            # đổi bảng gán không giấu được iPhone / board của máy đang giữ
            store.upsert_device(a, "UDID-moi-gan")
            ok(f.run.conflict("ai-do", "UDID-" + a) == a and f.run.conflict("ai-do", "UDID-moi-gan") == a, "…chặn theo cả iPhone lúc nhận đơn lẫn iPhone gán hiện tại", f.run.customers())
            store.upsert_device(a, "UDID-" + a)
            # người xác nhận → mọi cổng mở lại
            f.run.ack_hold(a)
            gui.MGR.board_map.update({a: "P-A"})
            left = [g for g, fn in table[:1] + table[4:5] + table[9:10] if (f.tick(1), gui.MGR.board_map.update({a: "P-A"}), fn())[2]] if what != "đứt giữa lúc mua" else []
            ok(not f.hold() and not left, "…«Đã kiểm tra xong» → mở lại", (f.hold(), left))
            flashed.clear()
            f.off()
    finally:
        for k, v in keep.items():
            setattr(gui, k, v)
        gui.prober.identify, gui.ios.list_connected = real_probe, real_list
        gui.MGR.board_map.clear(), gui.MGR.sessions.clear()
        gui.MGR.board_map.update(maps), gui.MGR.sessions.update(sess)

    # ---------- chỉ chủ sổ mới được cất sổ / ghi, gỡ dấu; lệnh farm lúc app đóng không giữ khoá ----------
    f = both(tag="chu")
    f.j.disown()
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import jobflow; j = jobflow.Journal(sys.argv[2]); print(j.own(), flush=True); sys.stdin.readline()",
                          os.path.dirname(HERE), f.dir], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        ok(p.stdout.readline().strip() == "True", "(tiến trình khác làm chủ sổ)")
        f.j._foreign_at = (0.0, False)
        snap = lambda: {x: open(os.path.join(f.dir, x), "rb").read() for x in os.listdir(f.dir) if x.startswith("api_")}
        before, refused = snap(), []
        for fn in (lambda: f.j.clear_unsure(f.a), lambda: f.j.keep_unsure(f.name["B"]), lambda: f.j.rename_unsure(f.a, "x"), lambda: f.j.settle_corrupt(f.a)):
            try:
                fn()
                refused.append(False)
            except store.DataError as e:
                refused.append(isinstance(e, jobflow.NotOwner))
        ok(refused == [True] * 4 and f.run.ack_hold(f.a) is False and snap() == before and WORD in f.hold(), "app chỉ xem: không cất sổ, không ghi / gỡ dấu «chưa rõ», vẫn THẤY máy bị giữ", (refused, f.hold()))
        with open(f.j.state_file, "wb") as fh:
            fh.write(b'{"hong')
        ok(f.r.start() is False and f.normal() is False and not [x for x in snap() if ".corrupt-" in x and x not in before], "…sổ hỏng lúc app kia làm chủ: cửa sổ chỉ xem không cất nó đi")
        with open(f.j.state_file, "wb") as fh:
            fh.write(before["api_state.json"])
        host = control.StandaloneHost()
        ok(WORD in (host.acquire(f.a) or "") and snap() == before, "…lệnh farm chạy tại chỗ: vẫn thấy dấu, từ chối, không ghi gì", host.acquire(f.a))
    finally:
        p.stdin.close(), p.wait(10), p.stdout.close()
    host = control.StandaloneHost()
    ok(WORD in (host.acquire(f.a) or "") and f.j._own_key() not in jobflow._OWNED and jobflow.Journal(f.dir).own(), "lệnh farm lúc app đóng: xét dấu mà không giữ khoá — app mở lên làm chủ được ngay", host.acquire(f.a))
    f.off()
    shop.move_all_queued_to_manual()


def narrow(env, Farm, make, settle, KINDS, shop):
    """Ba chỗ hẹp của lúc dọn / lúc gửi mà các ca khác không chạm tới."""
    ok, wait_until, stepexec = env["ok"], env["wait_until"], env["stepexec"]

    # máy chưa rõ, kịch bản có đăng xuất: hộp Apple bật lên SAU lần nhìn đầu, giữa lúc kiểm «đã đăng xuất chưa» → vẫn không bấm
    for when in ("trước bước kết thúc", "sau bước kết thúc"):
        f = make("đối soát", False, "hop")
        settle(f)
        f.spoil()
        f = f.reopen()
        h2, home = f.order(), jobflow.session_probe if when.startswith("trước") else stepexec.run_steps
        mod, what, hit = (jobflow, "session_probe", []) if when.startswith("trước") else (stepexec, "run_steps", [])

        def pop(*a, _real=home, **k):
            out = _real(*a, **k)
            if not hit:
                f.g.screen = "store_ok"
                hit.append(f.g.clicks)
            return out
        setattr(mod, what, pop)
        try:
            f.r.start()
            f.idle(40)
        finally:
            setattr(mod, what, home)
        ok(hit and f.g.clicks == hit[0] and "Apple" in f.hold() and f.unsure() and f.g.screen == "store_ok" and shop.job(h2)["status"] == "queued" and not f.r.running(),
           "máy chưa rõ, hộp Apple bật lên %s của lần kiểm đăng xuất → dừng giữ, không bấm hộp, chưa gỡ dấu, không nhận đơn" % when, (hit, f.g.clicks, f.g.screen, f.hold(), f.text()))
        f.off()
        shop.move_all_queued_to_manual()

    # vừa tự dọn xong: lần kiểm game đầu tiên không cho luật luôn bật tự bấm; làm xong một đơn bình thường rồi thì cho lại
    for kind in KINDS:
        f = make(kind, False, "luat")
        settle(f, kind)
        h2, real, seen = f.order(), f.run._ensure_logged_out, []
        f.run._ensure_logged_out = lambda *a, _r=real, **k: (seen.append(k.get("allow_rules")), _r(*a, **k))[1]
        f.tick(1)
        ok(shop.wait_job(h2, ENDS, 60)["status"] == "done" and wait_until(lambda: len(seen) >= 2, 20) and seen[:2] == [False, True],
           "%s · web chốt, máy tự dọn → lần kiểm game ngay sau đó không cho «luật luôn bật» bấm; đơn sau thì như thường" % kind, (seen, f.text()))
        f.off()

    # kết quả còn nhớ dài quá mức web nhận + sổ đã cất: phần kết quả bị cắt, lời dặn + tên tệp thì không
    f = Farm("dai")
    f.h = f.order()
    jb = f.web.claim(f.a, f.pool)["job"]                 # (web còn giao đơn cho máy, sổ thì đã mất)
    f.web.progress(jb["id"], "purchasing", "x", run=jb.get("run"))
    f.j.set(f.a, job=jb["id"], ref=jb.get("ref"), run=jb.get("run"), phase="purchasing")
    f.spoil()
    f.run._lost[f.a] = ((str(jb["id"]), 1), jobflow.Outcome("review", "đã mua 1/2 gói; " + "lời dài " * 100))
    f.r.start()
    f.idle(40)
    m, name = shop.job(f.h)["message"] or "", f.files(".corrupt-")[-1]
    ok(shop.job(f.h)["status"] == "review" and "đã mua 1/2 gói" in m and name in m and "TRƯỚC KHI chốt" in m and len(m) <= 500, "lời kết quả quá dài → web vẫn nhận đủ tên tệp sổ đã cất + lời dặn", (len(m), m, shop.job(f.h), f.text(), f.hold()))
    f.off()
    shop.move_all_queued_to_manual()


def noname(env, Farm, make, settle, KINDS, shop):
    """Mục sổ thiếu mã đơn: không lần ghi nào của bộ chạy được sinh ra nó, kể cả khi sổ bị cất ĐÚNG trong lần ghi đó; mục đã lỡ nằm trên đĩa thì giữ máy, người gỡ được thật."""
    ok, wait_until, GAP = env["ok"], env["wait_until"], "THIẾU MÃ ĐƠN"
    RUN = None if env["OLD_SHOP"] else 1                 # (web kiểu cũ không có số lần chạy: sổ ghi rõ `run` = null)

    # ---------- mọi lần ghi trọn mục đều nêu đủ đơn + lần chạy ----------
    with open(os.path.join(os.path.dirname(HERE), "runner.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    seen, short = 0, []
    for x in ast.walk(tree):
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and x.func.attr in ("set", "mark_purchasing") and x.args and getattr(x.args[0], "id", "") == "name":
            seen += 1
            if not {"job", "ref", "run"} <= {k.arg for k in x.keywords}:
                short.append(x.lineno)
    ok(seen >= 12 and not short, "runner.py: %d lần ghi mục sổ, lần nào cũng kèm job + ref + run" % seen, short)

    def tear(f):
        """Sổ đứt đuôi ngay lúc này (lần ghi kế tiếp gặp nó và cất đi)."""
        with open(f.j.state_file, "rb") as fh:
            b = fh.read()
        with open(f.j.state_file, "wb") as fh:
            fh.write(b[:-9])

    def once(f, obj, what):
        """Sổ đứt đúng trước lần đầu gọi obj.what; trả danh sách kết quả."""
        real, got = getattr(obj, what), []

        def go(*a, **k):
            if not got:
                got.append(None)
                tear(f)
                got[0] = real(*a, **k)
                return got[0]
            return real(*a, **k)
        setattr(obj, what, go)
        return got

    # «đang mua» → «đối soát»
    f = make("đối soát", tag="ten")
    f.j.set(f.a, phase="purchasing", outcome=None, delivered=False)
    f = f.reopen()
    real, hit = f.run._cut_out, []
    f.run._cut_out = lambda n, e: (real(n, e), hit or (hit.append(1), tear(f)))[0]
    f.r.start()
    f.idle(20)
    jid, e = str(shop.job_id(f.h)), f.entry()
    ok(hit and f.files(".corrupt-") and (str(e.get("job")), e.get("run", "thiếu"), bool(e.get("ref"))) == (jid, RUN, True) and "mong đợi" not in f.text(),
       "sổ bị cất đúng lúc chuyển «đang mua» sang «đối soát» → mục của sổ mới vẫn đủ mã đơn + lần chạy", (e, f.text()))
    ok(shop.job(f.h)["status"] == "review" and f.entry().get("delivered") is True, "…web nhận được «đối soát»", (shop.job(f.h), f.entry()))
    settle(f)
    f = f.reopen()
    h2 = f.order()
    f.tick(3)
    ok(f.hold() and f.normal() is False and not f.web.ev and shop.job(h2)["status"] == "queued", "…mở lại app: vẫn giữ, chỉ người gỡ (sổ hỏng ở chính máy này)", (f.hold(), f.web.ev))
    ok(f.run.ack_hold(f.a) is True and not f.hold() and f.r.start() is True and shop.wait_job(h2, ENDS, 60)["status"] == "done", "…«Đã kiểm tra xong» → gỡ thật, chạy lại làm trọn đơn kế", (f.hold(), f.text()))
    f.off()

    # bắt đầu mua
    f = Farm("ten-mua")
    f.h, got = f.order(), once(f, f.j, "mark_purchasing")
    f.r.start()
    f.idle(60)
    ok(got and got[0] and (str(got[0].get("job")), got[0].get("run", "thiếu"), bool(got[0].get("ref"))) == (str(shop.job_id(f.h)), RUN, True), "sổ bị cất đúng lúc bắt đầu mua → mục mới đủ mã đơn + lần chạy", got)
    f.off()

    for kind in KINDS:
        if kind != "treo":
            continue
        # đơn treo: dọn xong, ghi «đã kết thúc»; thôi treo (về «đã nhận»)
        f = make(kind, tag="ten-treo")
        settle(f, kind)
        got = once(f, f.run, "_held_gone")
        f.tick(1)
        f.idle(40)
        ok(got == [True] and str(f.entry().get("job")) == str(shop.job_id(f.h)) and f.entry().get("run") == 1, "sổ bị cất đúng lúc ghi «đơn treo đã kết thúc» → mục mới đủ mã đơn", (got, f.entry(), f.text()))
        f.off()
        f = make(kind, tag="ten-thoi")
        jid = str(shop.job_id(f.h))
        tear(f)
        f.run._save_hold(f.a, {}, jid, "R", 1, None)
        ok((f.entry().get("job"), f.entry().get("ref"), f.entry().get("run"), f.entry().get("phase")) == (jid, "R", 1, "claimed"), "…lúc ghi «thôi treo» cũng vậy", f.entry())
        f.off()
    shop.move_all_queued_to_manual()

    # ---------- mục đã lỡ thiếu mã đơn trên đĩa ----------
    was = {"job": "4", "ref": "R-cu", "run": 1, "group_id": "g-test", "script_id": "nd-test", "group_name": "Nhóm thử", "script_name": "Nạp theo đơn", "since": 1.0, "halt": ""}
    REVIEW = {"result": "review", "message": "Tool bị tắt giữa lúc mua — cần đối soát", "items": []}
    SHAPES = [("chưa gửi", {"phase": "finished", "outcome": REVIEW, "delivered": False, "human": None, "web_wait": was}, "R-cu"),       # (đúng mục người kiểm đã gặp)
              ("đã gửi", {"phase": "finished", "outcome": REVIEW, "delivered": True, "human": None, "web_wait": None}, ""),
              ("đang mua", {"phase": "purchasing", "touched": ["77"]}, ""), ("đang treo", {"phase": "holding", "hold": dict(was, step="x"), "delivered": False}, "R-cu"),
              ("chỉ «đã gửi»", {"delivered": True}, ""), ("rỗng", {}, "")]
    for what, bare, ref in SHAPES:
        for mark in (False, True):
            f = make("đối soát", tag="mo-coi")
            settle(f)
            if mark:
                f.spoil("A")                              # (máy tự gặp sổ hỏng: dấu «chưa rõ» của nó im khi sổ có mục của nó)
            book = f.book()
            book[f.a] = dict(bare, at=1.0)
            f.off()
            store.write_json(f.j.state_file, book)
            f = f.reopen()
            tag, h2, before = "mục thiếu mã đơn (%s%s)" % (what, ", còn dấu của sổ hỏng" if mark else ""), f.order(), f.book()
            f.tick(3)
            snap = f.run.status().get(f.a) or {}
            ok(GAP in f.hold() and ref in f.hold() and "«Đã kiểm tra xong»" in f.hold() and GAP in (snap.get("hold") or "") and GAP in str(f.run.owes(f.a)) and f.run.unsure_only(f.a) is False
               and any(c["name"] == f.a and c["hold"] for c in f.run.customers()) and f.normal() is False and not f.web.ev and f.book() == before,
               "%s → máy vẫn giữ, không gửi / không hỏi gì, kịch bản thường không chạy đè" % tag, (f.hold(), snap, f.run.owes(f.a), f.web.ev))
            f.r.start()
            ok(f.idle(20) and GAP in f.hold() and not f.web.ev and shop.job(h2)["status"] == "queued" and "mong đợi" not in f.text() and f.book() == before,
               "…chạy kịch bản nhận đơn → dừng giữ, nêu đúng lý do, không chạm iPhone, không xin đơn", (f.hold(), f.web.ev, f.text()))
            with fail_replace(f.j.state_file):
                no = f.run.ack_hold(f.a)
            ok(no is False and GAP in f.hold(), "…«Đã kiểm tra xong» mà sổ không ghi được → CHƯA gỡ", (no, f.hold()))
            ok(f.run.ack_hold(f.a) is True and not f.hold() and not f.unsure() and f.run.owes(f.a) is None and f.entry().get("touched") == bare.get("touched", []),
               "…ghi được → gỡ thật (kể cả dấu của sổ hỏng), còn nhớ đơn từng tới bước mua", (f.hold(), f.unsure(), f.entry()))
            f = f.reopen()
            ok(not f.hold() and not f.unsure() and f.r.start() is True and shop.wait_job(h2, ENDS, 60)["status"] == "done", "…bền qua mở lại app; chạy lại làm trọn đơn kế", (f.hold(), f.text()))
            f.off()
            shop.move_all_queued_to_manual()
    f = make("đối soát", tag="mo-coi")
    store.write_json(f.j.state_file, {f.a: {"phase": "finished", "delivered": True, "outcome": {"result": None, "ended": "done"}, "web_wait": None, "human": None, "hold": None}})
    f = f.reopen()
    ok(not f.hold() and not f.run.owes(f.a), "mục không mã đơn nhưng nói rõ đã xong, đã gửi, không dấu giữ → không giữ máy", f.hold())
    store.write_json(f.j.state_file, {f.a: {"phase": "purchasing"}})
    ok(f.j.set_same(f.a, None, None, delivered=True) is False and f.book() == {f.a: {"phase": "purchasing"}}, "ghi-đúng-đơn không bao giờ khớp mục thiếu mã đơn", f.book())
    f.off()


def census_gate(env, make, both, settle):
    """ops/may-phu: đếm trước khi cài / lùi + cổng đọc — đầu ra máy đọc được, không giữ khoá, không ghi tệp."""
    ok = env["ok"]
    app = os.path.dirname(HERE)

    def tool(script, *args):
        p = subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(OPS, script)] + list(args), capture_output=True, timeout=120)
        return (p.stdout + p.stderr).decode("utf-8", "replace").strip()

    def census(f):
        inst = os.path.join(f.dir, "dem")
        shutil.rmtree(inst, ignore_errors=True)
        os.makedirs(os.path.join(inst, "app"))
        shutil.copytree(f.dir, os.path.join(inst, "app", "data"), ignore=shutil.ignore_patterns("dem"))
        names = sorted(os.listdir(os.path.join(inst, "app", "data")))
        out = tool("ipf_census.py", inst)
        ok(sorted(os.listdir(os.path.join(inst, "app", "data"))) == names, "(census không tạo / đổi tệp nào)")
        return out.splitlines()[-1], out
    f = make("đối soát", tag="dem")
    last, out = census(f)
    ok(last.startswith("KET LUAN: DAT") and "KHONG DUOC LUI" in last and "CHAN" not in last and "Traceback" not in out, "census: còn máy chờ web chốt đơn đối soát → CÀI được, KHÔNG được lùi", last)
    ok("orders.lock" not in last and os.path.exists(os.path.join(f.dir, "orders.lock")), "…tệp khoá orders.lock không bị báo sai", out)
    f.j.set_same(f.a, f.entry()["job"], f.entry().get("run"), human="x")
    last, _ = census(f)
    ok(last.startswith("KET LUAN: DAT") and "KHONG DUOC LUI" in last, "census: còn máy chỉ người gỡ được → KHÔNG được lùi", last)
    f.j.set(f.a, delivered=False)
    last, _ = census(f)
    ok(last.startswith("KET LUAN: CHAN CAI") and "KHONG DUOC LUI" in last, "census: đang chặn cài mà còn các dấu đó → vẫn nói không được lùi", last)
    f.j.set(f.a, delivered=True)
    f.run.ack_hold(f.a)
    last, _ = census(f)
    ok(last == "KET LUAN: DAT", "census: người đã xác nhận → DAT trơn", last)
    # mục thiếu mã đơn = còn đơn dở, cả ở census lẫn cổng đọc; người gỡ xong thì thôi
    clean, data = f.book(), os.path.join(f.dir, "ban-chep-0")
    seen = []
    for bare in ({"phase": "purchasing"}, {"phase": "finished", "outcome": {"result": "review"}, "delivered": True, "web_wait": None}, {"delivered": True}, "gỡ"):
        if bare == "gỡ":
            f.run.ack_hold(f.a)
        else:
            store.write_json(f.j.state_file, dict(clean, **{f.a: bare}))
        last, out = census(f)
        shutil.rmtree(data, ignore_errors=True)
        shutil.copytree(f.dir, data, ignore=shutil.ignore_patterns("dem", "ban-chep*", "orders.lock"))
        store.write_json(os.path.join(data, "install.json"), {"id": "0" * 32})
        seen.append((last.startswith("KET LUAN: CHAN CAI") and "KHONG DUOC LUI" in last and "THIEU MA DON" in out, last == "KET LUAN: DAT", tool("ipf_gate.py", app, data).splitlines()[-1] == "CONG DOC: DAT", last))
    shutil.rmtree(data, ignore_errors=True)
    ok([x[:3] for x in seen] == [(True, False, False)] * 3 + [(False, True, True)], "census + cổng đọc: mục sổ thiếu mã đơn → CHAN CAI, KHÔNG được lùi, cổng đọc không đạt; người gỡ xong → DAT", seen)
    f.off()
    f = both(tag="dem2")
    last, _ = census(f)
    ok(last.startswith("KET LUAN: DAT") and "KHONG DUOC LUI" in last and UNSURE in last, "census: cả hai dấu → nêu đủ", last)
    # cổng đọc
    data = os.path.join(f.dir, "ban-chep")
    shutil.copytree(f.dir, data, ignore=shutil.ignore_patterns("dem", "ban-chep"))
    store.write_json(os.path.join(data, "install.json"), {"id": "0" * 32})
    names = sorted(os.listdir(data))
    out = tool("ipf_gate.py", app, data)
    ok(out.splitlines()[-1] == "CONG DOC: DAT" and sorted(os.listdir(data)) == names, "cổng đọc: nạp được các module như app, không tạo tệp", out[-900:])
    ok("menuguard" in out and "yenmark" in out, "…có thử nạp menuguard + yenmark", out[-600:])
    # nạp cả gui.py mà không mở gì: theo dõi bằng audit hook của Python từ trước lệnh đầu tiên của cổng đọc
    spy = ("import runpy, sys, threading\n"
           "seen = []\n"
           "def hook(ev, a):\n"
           "    if ev in ('socket.connect', 'socket.sendto', 'os.rename', 'os.remove', 'shutil.copyfile') or (\n"
           "            ev == 'socket.bind' and a[1][1] != 0) or (\n"                     # (cổng 0: thư viện mạng tự thử máy có IPv6 không, đóng ngay)
           "            ev == 'subprocess.Popen' and not str(a[1]).endswith(('--version', '\"ver\"'))) or (\n"      # (hỏi phiên bản Windows / tesseract)
           "            ev == 'open' and str(a[0]).lower() != 'nul' and (\n"
           "                (isinstance(a[1], str) and set(a[1]) & set('wax+')) or (a[1] is None and isinstance(a[2], int) and a[2] & 3))):\n"
           "        seen.append((ev, str(a)[:200]))\n"
           "sys.addaudithook(hook)\n"
           "path, sys.argv = sys.argv[1], sys.argv[1:]\n"
           "runpy.run_path(path, run_name='__main__')\n"
           "import webview\n"
           "print('THAY', seen, [t.name for t in threading.enumerate()], len(webview.windows))\n")
    p = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", spy, os.path.join(OPS, "ipf_gate.py"), app, data], capture_output=True, timeout=120)
    last = (p.stdout + p.stderr).decode("utf-8", "replace").strip().splitlines()[-1]
    ok(last == "THAY [] ['MainThread'] 0", "…không ghi tệp nào (kể cả __pycache__ trong bản cài), không mở cổng / kết nối mạng, không luồng nền còn lại, không cửa sổ", last)
    for bad in ("menuguard.py", "yenmark.py"):
        broken = os.path.join(f.dir, "app-hong-" + bad[:-3])
        shutil.copytree(app, broken, ignore=shutil.ignore_patterns("tests", "data", "__pycache__", "web", "firmware*"))
        with open(os.path.join(broken, bad), "w") as fh:
            fh.write("raise RuntimeError('hỏng (giả)')\n")
        out = tool("ipf_gate.py", broken, data)
        ok(out.splitlines()[-1].startswith("CONG DOC: KHONG DAT") and "KHONG DAT" in out, "cổng đọc: %s hỏng → KHÔNG ĐẠT" % bad, out[-400:])
        os.remove(os.path.join(broken, bad))
        out = tool("ipf_gate.py", broken, data)
        ok(out.splitlines()[-1].startswith("CONG DOC: KHONG DAT"), "cổng đọc: thiếu %s → KHÔNG ĐẠT" % bad, out[-400:])

    # bộ đọc dấu «¥» không dùng được: chỉ CẢNH BÁO (đơn tiền Yên treo an toàn), kết luận vẫn ĐẠT
    def variant(tag, edit):
        """Cổng đọc chạy trên bản chép của app đã sửa: edit(tên tệp, mã nguồn) → mã mới (None = bỏ tệp)."""
        inst = os.path.join(f.dir, "app-" + tag)
        shutil.copytree(app, inst, ignore=shutil.ignore_patterns("tests", "data", "__pycache__", "web", "firmware*"))
        for name in [x for x in os.listdir(inst) if x.endswith(".py")]:
            with open(os.path.join(inst, name), encoding="utf-8") as fh:
                src = fh.read()
            new = edit(name, src)
            if new is None:
                os.remove(os.path.join(inst, name))
            elif new != src:
                with open(os.path.join(inst, name), "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(new)
        return tool("ipf_gate.py", inst, data)
    only = lambda extra: lambda name, src: src + "\n" + extra + "\n" if name == "yenmark.py" else src
    out = tool("ipf_gate.py", app, data)
    ok(("CANH BAO" in out) == (importlib.util.find_spec("rapidocr") is None) and "dau yen" in out, "cổng đọc: có hỏi bộ đọc dấu «¥»; đủ mô hình thì không cảnh báo", out[-600:])
    out = variant("thieu-mo-hinh", only('MODEL = "khong-co-tep-nay.onnx"'))
    warn = [x for x in out.splitlines() if "CANH BAO:" in x]
    ok(out.splitlines()[-1] == "CONG DOC: DAT" and len(warn) == 1 and out.splitlines()[-2] == warn[0] and "khong-co-tep-nay.onnx" in warn[0] and "Yen" in warn[0],
       "cổng đọc: thiếu mô hình đọc «¥» → một dòng CẢNH BÁO ngay trên kết luận, vẫn ĐẠT", out[-700:])
    out = variant("hoi-loi", only("def problem():\n    raise RuntimeError('hỏi thì hỏng (giả)')"))
    ok(out.splitlines()[-1] == "CONG DOC: DAT" and "CANH BAO" in out.splitlines()[-2] and "hỏi thì hỏng (giả)" in out and "Traceback" not in out, "cổng đọc: hỏi bộ đọc «¥» mà ném lỗi → in ra, không sập, vẫn ĐẠT", out[-700:])

    # bản cài CŨ, chưa có hai module đó và không tệp nào nạp chúng: bỏ qua, không coi là thiếu tệp
    def older(name, src):
        if name in ("yenmark.py", "menuguard.py"):
            return None
        return re.sub(r"(?m)^(?:import (?:yenmark|menuguard)\b|yenmark\.on_error\b).*\n|, yenmark\b", "", src)
    out = variant("ban-cu", older)
    ok(out.splitlines()[-1] == "CONG DOC: DAT" and "CANH BAO" not in out and out.count("ban nay khong co") >= 3, "cổng đọc: bản cài cũ chưa có yenmark.py / menuguard.py → ĐẠT, nói rõ bản này không có", out[-900:])
    f.off()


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
