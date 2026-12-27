#!/usr/bin/env python3
"""
order_unsure_faults.py — phần 52 của test_api_mode.py (không chạy riêng): NHIỀU MÁY chung một sổ đơn, sổ HỎNG và một máy cất nó đi → bản ghi của các máy
KHÁC mất theo. Máy không chạy vòng nhận đơn lúc đó là «CHƯA RÕ»: bị chặn như máy đang giữ đơn khách cho tới khi người vận hành xác nhận hoặc web nạp trả lời.
"""
from __future__ import annotations
import json, os, shutil, subprocess, sys, tempfile, threading, time, types

import jobflow
import store
from gateway import Gateway
from io_faults import fail_read, fail_replace
from jobflow import Journal, Outcome

UNSURE = "api_unsure.json"
WORD = "CHƯA RÕ"


def run(env, shop, rig, rigs):
    ok, wait_until, OLD = env["ok"], env["wait_until"], env["OLD_SHOP"]
    print("\n== 52. Sổ đơn hỏng khi có NHIỀU MÁY: máy chưa rõ bị chặn, máy đang nhận đơn chạy tiếp ==")
    import fake_shop
    one, ends = [{"code": "coin_1050", "qty": 1}], ("done", "failed", "review")
    TW, TT = lambda t: {"type": "wait_text", "text": t, "timeout": 3}, lambda t: {"type": "tap_text", "text": t}
    NAV = [TT("Cửa hàng"), {"type": "wait_text", "text": "eFootball Coins", "timeout": 1}]
    EF = {"login": [{"type": "launch", "app": "efootball"}, TW("Nhấn để bắt đầu"), TT("Data Transfer"), TW("Konami ID"), TT("Đăng nhập"), {"type": "type", "text": "{{username}}"},
                    {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
          "nav": NAV, "finish": [dict(TT("Đóng"), optional=True), {"type": "home"}]}
    NORMAL = {"id": "s-thuong", "name": "Thường", "mode": "once", "steps": [{"type": "home"}]}
    real_data, real_wait, had, n = store.DATA_DIR, store.BUSY_WAIT, shop.features, [0]
    store.BUSY_WAIT, tmp0 = 0.002, tempfile.mkdtemp(prefix="api-unsure-")
    if not OLD:
        shop.features = tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)

    class Spy(Gateway):
        def __init__(self, *a):
            super().__init__(*a)
            self.sent, self.ev, self.asks = [], [], []

        def claim(self, device, *a, **k):
            self.ev.append((device, "xin"))
            out = super().claim(device, *a, **k)
            self.asks.append((device, a[1] if len(a) > 1 else k.get("wallet"), (out.get("job") or {}).get("id")))
            return out

        def job(self, *a, **k):
            self.ev.append(("", "hỏi"))
            return super().job(*a, **k)

        def result(self, jid, res, *a, **k):
            self.sent.append((str(jid), res))
            return super().result(jid, res, *a, **k)

    class Farm:
        """Nhiều máy giả chung MỘT bộ chạy + MỘT sổ đơn (như app thật): sổ, danh sách máy, dấu «chưa rõ» cùng một thư mục dữ liệu."""

        def __init__(self, tag, names="AB", ef=False, old=None):
            if old is None:
                n[0] += 1
                self.pool, self.dir = "game-u%d" % n[0], os.path.join(tmp0, "%02d" % n[0])
                os.makedirs(self.dir)
                shop.add_game(self.pool, self.pool, env["RULES"], env["OTP_CFG"], packages=[env["COIN"]])
                self.name = {k: "%s-%02d-%s" % (k, n[0], tag) for k in names}
                self.game = {k: env["FakeGame"](env["accounts"](), **({"transfer": True} if ef else {})) for k in names}
            else:
                self.pool, self.dir, self.name, self.game, ef = old.pool, old.dir, old.name, old.game, old.ef
            self.ef, store.DATA_DIR = ef, self.dir
            if old is None:
                for k in names:
                    store.upsert_device(self.name[k], "UDID-" + self.name[k])
                store.save_group({"id": "g-test", "name": "Nhóm thử", "devices": list(self.name.values()), "scripts": []})
            self.rig = {k: rig(self.game[k], name=self.name[k], gateway_cls=Spy, pool=self.pool, local_steps=EF if ef else {"nav": NAV}, journal_dir=self.dir) for k in self.name}
            first = next(iter(self.rig.values()))
            self.run, self.journal, self.web, self.alerts, self.ev = first.runner, first.journal, first.client, [], first.client.ev
            self.run.NOT_READY_WAIT, by = 0.15, {self.name[k]: r.nav for k, r in self.rig.items()}
            self.run.alert = lambda ev, name, lines, photo=None: self.alerts.append((ev, name, " ".join(lines)))
            for k, r in self.rig.items():
                r.runner, r.journal, r.client, r.alerts, r.logs = self.run, self.journal, self.web, self.alerts, first.logs
                r.group = {"id": "g-test", "name": "Nhóm thử", "devices": list(self.name.values())}
                r.nav.e.udid = "UDID-" + r.name
                real = r.nav.h.send
                r.nav.h.send = lambda cmd, *a, _n=r.name, _real=real, **kw: (None if cmd == "status" else self.ev.append((_n, "chạm")), _real(cmd, *a, **kw))[1]
            self.run._session = lambda name: by[name]
            self.run.ident = lambda name: (next((d.get("udid") for d in store.get_devices() if d["name"] == name), None), None)

        def reopen(self):
            """Tắt app rồi mở lại: bộ chạy + sổ mới tinh, cùng thư mục dữ liệu, cùng màn hình iPhone."""
            self.off()
            return Farm("", old=self)

        def off(self):
            self.run.stop_all(force=True)
            wait_until(lambda: not self.run.running_names(), 10)

        def cut(self):
            """Sổ hỏng (mất đuôi)."""
            if not os.path.exists(self.journal.state_file):
                self.journal.set("x", phase="finished", delivered=True)
            with open(self.journal.state_file, "rb") as f:
                b = f.read()
            with open(self.journal.state_file, "wb") as f:
                f.write(b[:-9])

        def spoil(self, by="B"):
            """Máy `by` chạy kịch bản nhận đơn, gặp sổ hỏng, cất nó đi rồi dừng giữ."""
            self.cut()
            self.rig[by].start()
            wait_until(lambda: not self.rig[by].running(), 10)
            return bool((self.run.workers.get(self.name[by]) or {}).get("hold"))

        def hold(self, k="A"):
            return self.run.hold_reason(self.name[k]) or ""

        def order(self, tag):
            return shop.create_order("T-052%s-%d" % (tag, n[0]), "a@test.vn", "PassA#1", one, pool=self.pool)

        def files(self, part):
            return [x for x in os.listdir(self.dir) if part in x]

        def unsure(self, k="A"):
            """Máy `k` còn trong dấu «chưa rõ» không (kể cả đang chạy)."""
            return self.run._unsure_hold(self.name[k]) is not None

        def mark(self):
            with self.journal.lock:
                return self.journal.read_unsure()

        def normal(self, k="A"):
            """Kịch bản THƯỜNG có chạy được trên máy `k` không (chạy được thì chờ nó xong)."""
            yes = self.run.start_machine(self.name[k], self.rig[k].group, NORMAL)
            wait_until(lambda: not self.rig[k].running(), 10)
            return yes

    def prepare(f, kind):
        """Đưa máy A tới pha `kind`; trả mã đơn (None = không có đơn nào)."""
        r, g = f.rig["A"], f.game["A"]
        if kind == "none":
            f.journal.set(f.name["B"], phase="finished", delivered=True)
            return None
        h = f.order(kind)
        if kind == "holding":
            g.behavior["shop_locked"] = True
            r.start()
            assert wait_until(lambda: (r.status().get("login_hold") or {}).get("can_resume"), 40), r.text()
            r.stop()
            g.behavior["shop_locked"] = False
            return h
        jb = f.web.claim(r.name, f.pool)["job"]
        f.web.progress(jb["id"], "login" if kind == "claimed" else "purchasing", "x", run=jb.get("run"))
        f.journal.set(r.name, job=jb["id"], ref="T-052", run=jb.get("run"), phase="claimed")
        if kind != "claimed":
            f.journal.mark_purchasing(r.name, job=jb["id"])
        if kind == "finished":
            f.web.upload_image(jb["id"], 1, "bill", b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9", run=jb.get("run"))
            f.journal.set(r.name, phase="finished", delivered=False, outcome=Outcome("done", "Nạp đủ", [{"code": "coin_1050", "qty_done": 1, "status": "done", "message": ""}]).to_dict())
        g.user, g.screen = "a@test.vn", "main"
        return h

    def before_ask(ev, name):
        """Số lần chạm iPhone của máy `name` TRƯỚC lời gọi web đầu tiên của lần chạy này (ev: các sự kiện từ lúc bấm chạy)."""
        mine = [w for d, w in ev if d in (name, "")]
        k = next((i for i, w in enumerate(mine) if w in ("xin", "hỏi")), len(mine))
        return mine[:k].count("chạm"), k < len(mine)

    KINDS = ["none", "claimed", "purchasing", "finished"] + ([] if OLD else ["holding"])
    try:
        # ---------- A ở từng pha × app mở lại hay không × kiểu kịch bản ----------
        for ef in (False, True):
            for kind in KINDS:
                for again in (False, True):
                    tag = "%s · A %s%s" % ("eFootball" if ef else "kiểu cũ", kind, " · mở lại app" if again else "")
                    f = Farm("ab", ef=ef)
                    h = prepare(f, kind)
                    if again:
                        f = f.reopen()
                    A, g = f.name["A"], f.game["A"]
                    user, web0 = g.user, shop.job(h)["status"] if h else None
                    b_held = f.spoil()
                    mem = kind == "holding" and not again                 # bản ghi treo còn trong bộ nhớ: máy vẫn «đang TREO», không phải chưa rõ
                    aside, why = f.files(".corrupt-"), f.hold()
                    ok(b_held and len(aside) == 1 and f.normal() is False and (("TREO" in why) if mem else (WORD in why and aside[0] in why and f.dir not in why)),
                       "%s: B cất sổ hỏng → A bị GIỮ, kịch bản thường không chạy được, lời nêu tên tệp đã cất" % tag, (b_held, aside, why))
                    ok(not [e for e in f.ev if e == (A, "chạm")] or (kind == "holding" and not again), "…chưa ai chạm iPhone của A", f.ev[-5:])
                    # bền qua mở lại app
                    f = f.reopen()
                    ok(f.normal() is False and (WORD in f.hold()) and f.name["A"] in [c["name"] for c in f.run.customers()] and (f.rig["A"].status().get("hold") or "").startswith(WORD),
                       "…mở lại app: A vẫn bị giữ (dấu nằm trên đĩa), hiện ở trạng thái máy", (f.hold(), f.rig["A"].status()))
                    # chạy kịch bản NHẬN ĐƠN trên A: hỏi web trước khi chạm iPhone
                    r, start = f.rig["A"], len(f.ev)
                    login0 = g.keylog.count("a@test.vn")
                    ok(r.start() is True, "…chạy kịch bản nhận đơn trên A: được phép")
                    if kind == "holding":
                        wait_until(lambda: (r.status().get("login_hold") or {}).get("can_resume") or not r.running(), 20)
                        time.sleep(0.2)
                        lh, seen = r.status().get("login_hold") or {}, f.ev[start:]
                        ok(before_ask(seen, A) == (0, True) and (A, "chạm") not in seen and lh.get("can_resume") and lh.get("manual") is True and g.user == user,
                           "%s → A vào lại vòng chờ lệnh, KHÔNG chạm iPhone, bắt người xác nhận trước khi «Tiếp tục»" % tag, (seen[:6], lh, r.text()[-300:]))
                        no = f.run.hold_resume(A, lh.get("step") or "?")
                        ok(no[0] is False and "xác nhận" in no[1], "…«Tiếp tục» thiếu lời xác nhận «chưa tự mua» → từ chối", no)
                        r.stop()
                        ok("TREO" in f.hold() and f.run.ack_hold(A) is False, "…dừng: A mang trạng thái «đơn đang TREO» như thường (không gỡ bằng «Đã kiểm tra xong»)", f.hold())
                        ok(shop.job_row(h).get("hold_since") is not None and not g.purchases, "…đơn vẫn treo trên web, chưa mua gì", shop.job(h)["status"])
                    elif kind == "none":
                        h2 = f.order("moi")
                        j = shop.wait_job(h2, ends, 30)
                        ok(j["status"] == "done" and before_ask(f.ev[start:], A) == (0, True) and len(g.purchases) == 1 and not f.unsure(),
                           "%s → web không giao job cũ nào → A làm đơn mới như thường, hết dấu" % tag, (j["status"], j["message"], f.ev[start:start + 6], f.unsure(), r.text()[-300:]))
                    else:
                        wait_until(lambda: not r.running(), 20)
                        j, seen = shop.job(h), f.ev[start:]
                        ok(j["status"] == "review" and (A, "chạm") not in seen and before_ask(seen, A)[1] and not g.purchases and g.keylog.count("a@test.vn") == login0 and g.user == user,
                           "%s (web: %s) → đối soát, KHÔNG chạm iPhone, không chạy lại, không mua" % (tag, web0), (j["status"], seen[:6], g.purchases, r.text()[-300:]))
                        ok(aside[0] in f.hold() and aside[0] in (j["message"] or "") and f.dir not in f.hold(), "…lời báo nêu đúng tên tệp sổ đã cất để đối soát", (f.hold(), j["message"]))
                        ok(f.run.ack_hold(A) is True and not f.hold(), "…«Đã kiểm tra xong» → gỡ", f.hold())
                    f.off()
                    shop.move_all_queued_to_manual()

        # ---------- web đã kết thúc đơn treo / giao thẳng đơn MỚI: phải đăng xuất khách cũ TRƯỚC ----------
        if not OLD:
            for ef in (False, True):
                for stuck in (False, True):
                    f = Farm("ket-thuc", ef=ef)
                    h = prepare(f, "holding")
                    f = f.reopen()
                    f.spoil()
                    shop.admin_hold_done(h)
                    A, g, r = f.name["A"], f.game["A"], f.rig["A"]
                    h2 = f.order("moi")
                    if stuck and ef:
                        r.script["orders"]["steps"]["finish"] = [TT("Nút không có trên màn")]
                    elif stuck:
                        g.behavior["no_logout"] = True
                    start = len(f.ev)
                    r.start()
                    wait_until(lambda: not r.running() or shop.job(h2)["status"] in ends, 40)
                    j2 = shop.job(h2)
                    label = "%s: đơn treo đã kết thúc trên web, có sẵn ĐƠN MỚI" % ("eFootball" if ef else "kiểu cũ")
                    if stuck:
                        ok(j2["status"] == "queued" and not g.purchases and not r.running() and f.hold(), "%s mà không đăng xuất được khách cũ → KHÔNG nhận đơn mới (đơn còn nguyên cho máy khác), máy dừng giữ" % label,
                           (j2["status"], g.purchases, r.status().get("status")))
                        f = f.reopen()
                        ok(WORD in f.hold(), "…mở lại app: A vẫn «chưa rõ»", f.hold())
                    else:
                        ok(j2["status"] == "done" and len(g.purchases) == 1 and before_ask(f.ev[start:], A) == (0, True) and not f.unsure(),
                           "%s → hỏi web trước, đăng xuất khách cũ rồi mới làm, hết dấu" % label, (j2["status"], j2["message"], f.ev[start:start + 5], r.text()[-300:]))
                    f.off()
                    shop.move_all_queued_to_manual()

        # máy A không nợ gì + có SẴN đơn mới lúc hỏi: đơn đã trả tiền không được thành «thất bại» chỉ vì game vốn đã đăng xuất / bàn phím chưa kiểm
        f = Farm("don-san")
        prepare(f, "none")
        f.spoil()
        h, r = f.order("san"), f.rig["A"]
        r.script["orders"]["check_keyboard"], kb = True, []
        r.nav.ensure_english = lambda: (kb.append(len(f.game["A"].keylog)), (True, ""))[1]
        r.start()
        j = shop.wait_job(h, ends, 40)
        mine = [x for x in f.web.asks if x[0] == f.name["A"]]
        ok(j["status"] == "done" and kb == [0] and mine[0][1]["available"] < -10 ** 9 and mine[0][2] is None and mine[1][1] is None and mine[1][2],
           "A không nợ gì, có sẵn đơn mới → lời HỎI (ví âm) không nhận đơn nào; kiểm bàn phím + game xong mới xin và làm trọn đơn", (j["status"], j["message"], kb, mine))
        f.off()
        # máy im trong lúc iPhone khởi động lại để đổi ngôn ngữ (lâu hơn mọi lần thử): đơn vẫn nằm chờ, không thành «thất bại»
        f = Farm("ngon-ngu")
        prepare(f, "none")
        f.spoil()
        h, r, g, langs = f.order("nn"), f.rig["A"], f.game["A"], []

        def lang(nav, *a):
            langs.append(1)
            if len(langs) > 1:
                return "ok", None
            g.ble = False
            threading.Timer(1.6, lambda: setattr(g, "ble", True)).start()          # > 4 lần thử × 0,15 giây (+ 3 lần hỏi board mỗi lần)
            return "changed", None
        f.run._ensure_lang = lang
        real_pre, jobflow.preflight = jobflow.preflight, lambda nav: None if g.ble else "Bluetooth chưa nối với iPhone"
        try:
            r.start()
            j = shop.wait_job(h, ends, 40)
        finally:
            jobflow.preflight = real_pre
        ok(j["status"] == "done" and len(langs) == 1, "đổi ngôn ngữ xong iPhone lâu mới nối lại → chờ rồi vẫn làm trọn đơn", (j["status"], j["message"], langs))
        f.off()
        # phản hồi giao đơn không tới tool: job `claimed` trên web, A chưa làm gì cho nó — nhưng game có thể còn ở tài khoản khách CŨ
        f = Farm("chua-toi")
        prepare(f, "none")
        h = f.order("chua-toi")
        f.web.claim(f.name["A"], f.pool)
        f.game["A"].user, f.game["A"].screen = "otp@test.vn", "main"
        f.spoil()
        r = f.rig["A"]
        r.start()
        j = shop.wait_job(h, ends, 40)
        ok(j["status"] == "done" and f.game["A"].purchases == [("a@test.vn", "coin_1050")], "job web giao mà chưa tới tool, game còn ở khách khác → đăng xuất trước, mua đúng tài khoản",
           (j["status"], j["message"], f.game["A"].purchases))
        f.off()
        # web không còn giao job nào, chưa có đơn mới: game còn ở khách cũ → phải đăng xuất / chạy bước kết thúc RỒI mới xin đơn lần nữa
        for ef in (False, True):
            f = Farm("khach-cu", ef=ef)
            prepare(f, "none")
            f.game["A"].user, f.game["A"].screen = "otp@test.vn", "main"
            f.spoil()
            r, start, A = f.rig["A"], len(f.ev), f.name["A"]
            r.start()
            wait_until(lambda: f.ev[start:].count((A, "xin")) >= 2, 20)
            seen = [w for d, w in f.ev[start:] if d == A]
            second = [i for i, w in enumerate(seen) if w == "xin"][1:2]
            ok(second and seen[0] == "xin" and "chạm" in seen[1:second[0]] and (ef or f.game["A"].user is None) and not f.unsure(),
               "%s: web không giao job nào mà game còn ở khách cũ → %s xong mới gỡ dấu và xin đơn" % ("eFootball" if ef else "kiểu cũ", "chạy bước kết thúc" if ef else "đăng xuất"),
               (seen[:12], f.game["A"].user, r.text()[-300:]))
            f.off()
        # bấm «Dừng» thường đúng lúc web vừa giao đơn: đơn đã trong tay → làm nốt, không thành «thất bại»
        f = Farm("dung-giua")
        prepare(f, "none")
        f.spoil()
        h, r = f.order("dung"), f.rig["A"]

        def claim_then_stop(*a, **k):
            out = Spy.claim(f.web, *a, **k)
            if out.get("job"):
                f.run.stop_machine(f.name["A"])
            return out
        f.web.claim = claim_then_stop
        r.start()
        j = shop.wait_job(h, ends, 40)
        wait_until(lambda: not r.running(), 20)
        ok(j["status"] == "done" and not r.running() and len(f.game["A"].purchases) == 1, "bấm Dừng (thường) lúc web vừa giao đơn mới → làm nốt đơn rồi mới dừng", (j["status"], j["message"], r.status().get("status")))
        f.off()
        # sổ hỏng mất cả phần của máy A (không còn nhắc mã đơn): lời đối soát vẫn phải nêu tên tệp
        f = Farm("cut-sach")
        h = prepare(f, "finished")

        def cut_all():
            with open(f.journal.state_file, "wb") as fh:
                fh.write(b'{"x": {')
        f.cut = cut_all
        f.spoil()
        r = f.rig["A"]
        r.start()
        wait_until(lambda: not r.running(), 20)
        j, name = shop.job(h), f.files(".corrupt-")[0]
        ok(j["status"] == "review" and name in j["message"] and name in f.hold() and not f.game["A"].purchases, "sổ hỏng không còn dấu vết đơn của A → vẫn đối soát, lời vẫn nêu tên tệp đã cất", (j["message"], f.hold()))
        f.off()

        # web chưa trả lời rõ (mất mạng / bản web đòi cập nhật / câu trả lời lạ): không chạm iPhone, vẫn chưa rõ
        ODD = {"thieu-job": {"ok": True}, "job-rong": {"ok": True, "job": {}}, "job-chuoi": {"ok": True, "job": "77"}, "job-false": {"ok": True, "job": False},
               "job-khong-ma": {"ok": True, "job": {"ref": "x", "status": "running"}, "resumed": True}, "danh-sach": []}
        for how in ("mat-mang", "doi-cap-nhat") + tuple(ODD):
            f = Farm("cho")
            prepare(f, "none")
            f.spoil()
            r, start = f.rig["A"], len(f.ev)
            asked = []

            def claim(*a, _how=how, **k):
                asked.append(1)
                if _how == "mat-mang":
                    raise env["GatewayError"](0, "network", "mất mạng (giả)")
                if _how in ODD:
                    return ODD[_how]
                return {"ok": True, "job": None, "paused": False, "update_required": "cập nhật (giả)"}
            f.web.claim = claim
            r.start()
            wait_until(lambda: len(asked) >= 3, 15)
            ok(len(asked) >= 3 and (f.name["A"], "chạm") not in f.ev[start:] and r.running(), "web chưa trả lời rõ (%s) → A chờ, không chạm iPhone" % how, (len(asked), f.ev[start:]))
            if how in ODD:
                ok(f.unsure() and r.text().count("trả lời lạ") == 1, "…còn nguyên dấu «chưa rõ», nhật ký nói một lần", (f.unsure(), r.text()[-300:]))
            ok(f.run.ack_hold(f.name["A"]) is False and f.unsure(), "…đang chạy thì «Đã kiểm tra xong» không gỡ được")
            f.journal.set(f.name["B"], phase="finished", delivered=True)
            f.cut()
            f.journal.settle_corrupt(f.name["B"])               # sổ mới hỏng nữa đúng lúc A đang hỏi: A vẫn CHƯA RÕ hẳn, không phải «đang chạy nên tự biết»
            ok(f.mark()["machines"][f.name["A"]]["live"] is False, "…sổ hỏng lần nữa lúc A đang hỏi web → A vẫn chưa rõ, mục mới của nó không tự gỡ dấu", f.mark())
            r.stop()
            ok(WORD in f.hold(), "…dừng lại: vẫn chưa rõ", f.hold())
            f.off()
        # pool tạm dừng: web trả job đang giao TRƯỚC khi xét tạm dừng nên trả lời đó đã đủ rõ
        f = Farm("tam-dung")
        prepare(f, "none")
        f.spoil()
        shop.paused = True
        try:
            f.rig["A"].start()
            ok(wait_until(lambda: not f.unsure(), 20), "pool đang tạm dừng, web không giao job nào → kiểm máy xong là hết chưa rõ", f.rig["A"].text()[-300:])
        finally:
            shop.paused = False
        f.off()

        # ---------- hỏi web TRƯỚC khi làm bất cứ gì với máy ----------
        import boardhealth, usbheal
        real_rec, real_heal, real_win = boardhealth.recover, usbheal.heal, usbheal.windows
        for kind in ("claimed", "none"):
            f = Farm("thu-tu")
            h = prepare(f, kind)
            f.spoil()
            r, A, start, dead = f.rig["A"], f.name["A"], len(f.ev), [True]
            note = lambda what, _f=f, _A=A: _f.ev.append((_A, what))
            real_send, real_shot = r.nav.h.send, r.nav.e.screenshot
            r.nav.h.ser, r.nav.h.wait_connected = object(), lambda *a: True
            r.nav.h.send = lambda c, *a, _r=real_send, **k: "" if c == "status" and dead[0] else _r(c, *a, **k)

            def recover(hands, **k):
                note("cứu board")
                dead[0] = False
                return {"ok": True, "actions": [], "health": None}
            boardhealth.recover, usbheal.windows = recover, lambda: True
            usbheal.heal = lambda u, log, busy=None: (note("cứu USB"), ("skipped", "x"))[1]
            for what in ("_ensure_lang", "_ensure_logged_out"):
                setattr(f.run, what, lambda *a, _w=what, _r=getattr(f.run, what), **k: (note(_w + (" luật" if k.get("allow_rules", False) else "")), _r(*a, **k))[1])
            r.script["orders"]["check_keyboard"] = True
            r.nav.ensure_english = lambda: (note("bàn phím"), (True, ""))[1]
            shots = [0]

            def shot(*a, _r=real_shot, **k):
                shots[0] += 1
                if not dead[0] and shots[0] == 1:
                    raise RuntimeError("không chụp được (giả)")
                return _r(*a, **k)
            r.nav.e.screenshot = shot
            try:
                h2 = f.order("sau") if kind == "none" else None
                r.start()
                wait_until(lambda: not r.running() or (h2 and shop.job(h2)["status"] in ends), 40)
            finally:
                boardhealth.recover, usbheal.heal, usbheal.windows = real_rec, real_heal, real_win
            seen = [x for d, x in f.ev[start:] if d == A]
            if kind == "claimed":
                ok(seen == ["xin"] and shop.job(h)["status"] == "review", "board im + web còn giao job dở → CHỈ hỏi web rồi đối soát: không cứu board, không cứu USB, không ngôn ngữ / bàn phím / mở game", seen)
            else:
                first = seen[:seen.index("chạm")] if "chạm" in seen else seen
                ok(seen[0] == "xin" and shop.job(h2)["status"] == "done" and [x for x in first if x != "xin"] == ["cứu board", "cứu USB", "_ensure_lang", "bàn phím", "_ensure_logged_out"],
                   "board im + web không giao job nào → hỏi web, RỒI mới cứu board, cứu USB, kiểm ngôn ngữ, bàn phím, game (không bật luật tự bấm); không kẹt, làm được đơn sau", (seen[:9], r.text()[-300:]))
            f.off()
            shop.move_all_queued_to_manual()

        # web đang giao job của POOL KHÁC (chưa tới tool): kịch bản này không làm được → đối soát, không chạm iPhone
        f = Farm("pool-khac")
        prepare(f, "none")
        h = f.order("pk")
        f.web.claim(f.name["A"], f.pool)
        other = Farm("pool-hai")
        store.DATA_DIR = f.dir
        f.spoil()
        r, start = f.rig["A"], len(f.ev)
        r.script["orders"]["pool"] = other.pool
        r.start()
        wait_until(lambda: not r.running(), 20)
        ok(shop.job(h)["status"] == "review" and (f.name["A"], "chạm") not in f.ev[start:], "job đang giao thuộc pool khác → đối soát, KHÔNG chạm iPhone", (shop.job(h)["status"], f.ev[start:][:8]))
        f.off()

        # web tự chuyển đối soát vì máy im quá lâu → «không còn job»: không gỡ dấu lặng lẽ
        for kind in ("purchasing", "finished"):
            f = Farm("qua-han")
            h = prepare(f, kind)
            f = f.reopen()
            f.spoil()
            f.run.ack_hold(f.name["B"])
            f.spoil()                                    # hỏng LẦN HAI: bản ghi của A vẫn nằm ở tệp ĐẦU
            shop.force_timeout(h)
            f.rig["A"].start()
            wait_until(lambda: not f.unsure(), 30)
            aside, told = f.files(".corrupt-")[0], [t for e, nm, t in f.alerts if e == "review" and nm == f.name["A"]]
            ok(len(told) == 1 and len(f.files(".corrupt-")) == 2 and all(x in told[0] for x in f.files(".corrupt-")) and "đối chiếu" in told[0] and "chưa nạp" in told[0] and aside in f.rig["A"].text() and f.dir not in told[0],
               "%s: web đã tự chuyển đối soát rồi trả lời «không còn job» → báo admin + nhật ký: tên tệp sổ đã cất, đối chiếu trước khi chốt «chưa nạp»" % kind, (told, f.rig["A"].text()[-300:]))
            f.off()

        # không ghi được «máy đã rõ» → chưa nhận đơn; ghi được thì nhận
        f = Farm("go-dau", "ABD")
        prepare(f, "none")
        f.spoil()
        h, r = f.order("gd"), f.rig["A"]
        with fail_replace(os.path.join(f.dir, UNSURE)):
            r.start()
            wait_until(lambda: "dấu máy đã rõ" in str(r.status().get("status")), 30)
            time.sleep(0.5)
            ok(shop.job(h)["status"] == "queued" and r.running() and f.unsure(), "không ghi được dấu «đã rõ» → chưa xin đơn", (shop.job(h)["status"], r.status().get("status")))
        ok(shop.wait_job(h, ends, 40)["status"] == "done" and not f.unsure(), "…ghi được → nhận đơn như thường", r.text()[-300:])
        f.off()

        # máy đang chạy lúc cất sổ (`live`) mà KHÔNG tự biết mình: hỏi web, đối soát; mục mới nó vừa ghi không được tự gỡ dấu
        f = Farm("khong-tu-biet")
        h = prepare(f, "claimed")
        f.spoil()
        m = f.mark()
        m["machines"][f.name["A"]]["live"] = True
        store.write_json(os.path.join(f.dir, UNSURE), m)
        f.rig["A"].start()
        wait_until(lambda: not f.rig["A"].running(), 20)
        f = f.reopen()
        ok(shop.job(h)["status"] == "review" and WORD in f.hold(), "máy đang chạy mà không tự biết trạng thái → đối soát, mở lại app vẫn chưa rõ tới khi xác nhận", (shop.job(h)["status"], f.hold()))
        f.off()

        # ---------- CHÍNH máy gặp sổ hỏng (kể cả chỉ có một máy) ----------
        for kind in KINDS:
            f = Farm("chinh-no", "A")
            if kind == "none":
                f.journal.set(f.name["A"], phase="finished", delivered=True)
                h = None
            else:
                h = prepare(f, kind)
            f = f.reopen()
            user = f.game["A"].user
            f.spoil("A")
            ok("HỎNG" in f.hold(), "chỉ một máy, %s: gặp sổ hỏng → dừng giữ như trước" % kind, f.hold())
            f = f.reopen()
            r, A, g, start = f.rig["A"], f.name["A"], f.game["A"], len(f.ev)
            ok(WORD in f.hold() and f.normal() is False and r.start() is True, "…mở lại app: VẪN bị giữ, chỉ kịch bản nhận đơn chạy được", f.hold())
            if kind == "none":
                h = f.order("mot")
                j = shop.wait_job(h, ends, 40)
                ok(j["status"] == "done" and before_ask(f.ev[start:], A) == (0, True) and r.running() and not f.unsure(), "…không nợ gì → hỏi web rồi nhận đơn như thường", (j["status"], j["message"], r.text()[-300:]))
                r.stop()
                ok(not f.hold(), "…dừng: không còn giữ gì", f.hold())
            elif kind == "holding":
                wait_until(lambda: (r.status().get("login_hold") or {}).get("can_resume") or not r.running(), 20)
                ok((A, "chạm") not in f.ev[start:] and g.user == user and (r.status().get("login_hold") or {}).get("manual") is True, "…đơn đang TREO → quay lại chờ lệnh, KHÔNG chạm iPhone", (f.ev[start:], g.user))
                ok(not f.files(UNSURE), "…sổ mới đã ghi đơn treo → hết dấu «chưa rõ», từ đây là đơn treo như thường", f.mark())
            else:
                wait_until(lambda: not r.running(), 20)
                ok(shop.job(h)["status"] == "review" and (A, "chạm") not in f.ev[start:] and g.user == user and not g.purchases, "…đơn dở → đối soát, KHÔNG chạm iPhone, không đăng xuất khách", (shop.job(h)["status"], f.ev[start:][:6]))
                ok("cần đối soát" in f.hold(), "…lời giữ nói đơn cần đối soát, không chỉ «chưa rõ»", f.hold())
                ok(f.run.ack_hold(A) is True and not f.hold() and not f.reopen().hold(), "…«Đã kiểm tra xong» gỡ được, bền qua mở lại app", f.hold())
            f.off()
            shop.move_all_queued_to_manual()

        # ---------- tên CŨ (máy đã đổi tên / bị xoá) không được vào dấu ----------
        for how in ("doi-ten", "xoa", "khong-don"):
            f = Farm("ten-cu")
            prepare(f, "none")
            old, new = f.name["A"], f.name["A"] + "-moi"
            f.normal("A")                                           # để lại một lần chạy đã xong dưới tên cũ
            if how == "xoa":
                store.delete_device(old)
                f.run.forget_parked(old)
                store.upsert_device(new, "UDID-" + old)
            else:
                store.rename_device(old, new)
                if how == "doi-ten":
                    f.run.rename_parked(old, new)
            f.spoil()
            ok(old not in f.mark()["machines"] and new in f.mark()["machines"] and f.run.conflict(new, "UDID-" + old) == new and f.run.ack_hold(new) and f.run.conflict(new, "UDID-" + old) is None,
               "máy %s rồi sổ hỏng → dấu chỉ có tên đang dùng, «Đã kiểm tra xong» là dùng lại được" % {"doi-ten": "đã đổi tên", "xoa": "bị xoá rồi thêm lại tên khác", "khong-don": "đã đổi tên (bộ nhớ còn tên cũ)"}[how], f.mark())
            f.off()
        f = Farm("giu-theo-ten")
        f.spoil()
        B = f.name["B"]
        held_b = f.hold("B")
        f.run.rename_parked(B, "ten-b-moi")
        f.run.forget_parked("ten-b-moi")
        ok("HỎNG" in held_b and B not in f.run.workers and f.run.workers["ten-b-moi"]["hold"] == held_b, "trạng thái GIỮ thật đi theo máy sang tên mới, và không bị quên", list(f.run.workers))
        # tên mới cũng đang giữ một chuyện khác: hai lời giữ gộp lại, không bên nào mất
        f.run.workers["ten-cuoi"] = dict(f.run.workers["ten-b-moi"], name="ten-cuoi", hold="đơn R-52 cần đối soát", hold_mem=None)
        f.run.workers["ten-b-moi"]["hold_mem"] = mem = {"job": "52"}
        f.run.rename_parked("ten-b-moi", "ten-cuoi")
        w = f.run.workers["ten-cuoi"]
        ok("R-52" in w["hold"] and "HỎNG" in w["hold"] and w["hold_mem"] is mem and "ten-b-moi" not in f.run.workers, "đổi tên sang tên cũng đang giữ → gộp cả hai lời giữ", w["hold"])
        f.off()

        # ---------- «Đã kiểm tra xong»: ghi bền, không ghi được thì không gỡ ----------
        f = Farm("xac-nhan", "ABD")
        prepare(f, "none")
        f.spoil()
        with fail_replace(os.path.join(f.dir, UNSURE)):
            got, held_b, got_b = f.run.ack_hold(f.name["A"]), f.hold("B"), f.run.ack_hold(f.name["B"])
        ok(got is False and WORD in f.hold(), "không ghi được lời xác nhận xuống đĩa → KHÔNG gỡ", (got, f.hold()))
        ok(got_b is False and "HỎNG" in held_b and f.hold("B") == held_b, "…máy vừa cất sổ (B) cũng vậy: lời giữ trong bộ nhớ còn nguyên", (got_b, f.hold("B")))
        ok(f.run.ack_hold(f.name["A"]) is True and not f.hold() and f.normal() is True and WORD in f.hold("D"), "…ghi được → gỡ đúng máy đó, máy khác vẫn chưa rõ", (f.hold(), f.hold("D")))
        f = f.reopen()
        ok(not f.hold() and WORD in f.hold("D") and WORD in f.hold("B"), "…bền qua mở lại app; máy cất sổ (B) cũng còn bị giữ", (f.hold(), f.hold("D"), f.hold("B")))
        store.upsert_device("may-moi-52", "UDID-moi")
        f.run.ident = lambda name: ("UDID-moi" if name == "may-moi-52" else "UDID-" + name, None)
        ok(not f.run.hold_reason("may-moi-52") and f.run.start_machine("may-moi-52", f.rig["A"].group, dict(NORMAL, steps=[])) is True, "máy thêm mới sau đó không bị coi là chưa rõ")
        [f.run.ack_hold(f.name[k]) for k in "BD"]
        ok(not f.files(UNSURE), "…xác nhận máy cuối cùng → hết dấu", f.files("api_"))
        f.off()

        # ---------- máy C đang chạy vòng nhận đơn lúc B cất sổ ----------
        f = Farm("c-ranh", "ABC")
        prepare(f, "none")
        C, c = f.name["C"], f.rig["C"]
        c.start()
        ok(wait_until(lambda: (C, "xin") in f.ev, 60), "(máy C đang chờ đơn)", c.text()[-300:])      # (riêng bước kiểm «đã đăng xuất chưa» đã ~20 giây)
        real_get, gate = f.journal.get, threading.Event()
        f.journal.get = lambda name: (gate.wait(10) if name == C else None, real_get(name))[1]      # C đứng yên trong lúc B gặp + cất sổ
        time.sleep(0.5)
        held_b = f.spoil()
        gate.set()
        f.journal.get = real_get
        touched0, asks = f.ev.count((C, "chạm")), f.ev.count((C, "xin"))
        wait_until(lambda: f.ev.count((C, "xin")) >= asks + 3, 15)
        ok(f.ev.count((C, "xin")) >= asks + 3 and f.ev.count((C, "chạm")) == touched0 and "KHÔNG còn giao đơn nào" not in c.text(),
           "C đang chờ đơn, tự biết mình không giữ gì → chờ tiếp như thường, không đăng xuất / kiểm lại máy", (f.ev[-6:], c.text()[-300:]))
        h = f.order("c")
        j = shop.wait_job(h, ends, 30)
        ok(held_b and j["status"] == "done" and c.running() and len(f.game["C"].purchases) == 1 and WORD in f.hold("A"), "C đang chờ đơn lúc B cất sổ → C chạy tiếp, nhận đơn mới; A vẫn bị giữ",
           (held_b, j["status"], c.running(), touched0, c.text()[-300:]))
        c.stop()
        f = f.reopen()
        ok(not f.hold("C") and WORD in f.hold("A"), "…C dừng, mở lại app: C không bị coi là chưa rõ", f.hold("C"))
        f.off()
        # C đang giữa đơn, app tắt TRƯỚC khi C ghi được gì vào sổ mới → C cũng chưa rõ (không im lặng coi là rảnh)
        # bấm Dừng ĐÚNG LÚC máy khác cất sổ: máy đang chờ đơn (game đã kiểm sạch) tự biết là không giữ gì → dừng xong không thành «chưa rõ»
        f = Farm("dung-dung-luc", ef=True)
        prepare(f, "none")
        a, name, real_claim, cut = f.rig["A"], f.name["A"], f.web.claim, []
        a.start()
        ok(wait_until(lambda: f.ev.count((name, "xin")) >= 2, 60), "(máy A đang chờ đơn)", a.text()[-300:])

        def claim_and_stop(*x, **k):
            if not cut:
                f.cut()
                f.journal.settle_corrupt(f.name["B"])
                cut.append(f.mark()["machines"][name]["live"])
                f.run.workers[name]["stop"].set()
            return {"ok": True, "job": None, "paused": False}
        f.web.claim = claim_and_stop
        wait_until(lambda: not a.running(), 20)
        f.web.claim = real_claim
        ok(cut == [True] and not a.running() and not f.unsure() and not f.reopen().hold(), "bấm Dừng đúng lúc máy khác cất sổ → A dừng bình thường, không thành «chưa rõ»", (cut, f.hold()))
        f.off()

        f = Farm("c-tat", "ABC")
        prepare(f, "none")
        c = f.rig["C"]
        go, inside = threading.Event(), threading.Event()
        f.run._handle_job = lambda *a, **k: (inside.set(), go.wait(20), Outcome("review", "x"))[2]
        f.order("c-tat")
        c.start()
        inside.wait(20)
        held_b, mid = f.spoil(), f.hold("C")
        with open(os.path.join(f.dir, UNSURE), "rb") as fh:
            mark = fh.read()
        ok(held_b and c.running() and not mid, "C đang giữa đơn lúc B cất sổ → C không bị đụng tới", (held_b, c.running(), mid))
        go.set()
        f.off()
        with open(os.path.join(f.dir, UNSURE), "wb") as fh:                      # (như app bị tắt ngang lúc C còn giữa đơn)
            fh.write(mark)
        f = Farm("", old=f)
        ok(WORD in f.hold("C") and WORD in f.hold("A"), "app tắt trước khi C ghi được mục của mình vào sổ mới → C cũng «chưa rõ»", (f.hold("C"), f.hold("A")))
        f.journal.set(f.name["C"], phase="finished", delivered=True)
        ok(not f.hold("C"), "…C đã có mục của chính nó trong sổ mới → rõ", f.hold("C"))
        f.off()
        shop.move_all_queued_to_manual()

        # ---------- khe tắt app; cất hai lần; hai máy cùng gặp; một máy duy nhất ----------
        f = Farm("khe")
        prepare(f, "none")
        real_aside, order = store.set_aside, []

        def spy_aside(*a, **k):
            order.append(bool(f.files(UNSURE)))
            return real_aside(*a, **k)
        store.set_aside = spy_aside
        try:
            f.spoil()
        finally:
            store.set_aside = real_aside
        ok(order == [True], "dấu nằm trên đĩa TRƯỚC khi sổ hỏng được đổi tên (không có khe app tắt là mất)", order)
        f.journal.set(f.name["B"], phase="finished", delivered=True)
        f.run.ack_hold(f.name["B"])
        f.spoil()
        ok(len(f.files(".corrupt-")) == 2 and WORD in f.hold() and f.files(".corrupt-")[-1] in f.hold(), "sổ mới lại hỏng → cất lần hai, A vẫn chưa rõ, lời nêu tệp mới nhất", f.hold())
        f = f.reopen()
        ok(WORD in f.hold("B") and WORD in f.hold(), "…mở lại app: A chưa rõ, B (lại gặp sổ hỏng) cũng vậy dù từng được xác nhận", (f.hold("B"), f.hold()))
        f.off()

        f = Farm("ghi-dau")
        prepare(f, "none")
        with fail_replace(os.path.join(f.dir, UNSURE)):
            f.spoil()
            ok(not f.files(".corrupt-") and f.hold("A") and f.hold("B") and f.normal() is False, "không ghi được dấu → KHÔNG cất sổ: sổ vẫn hỏng, mọi máy vẫn bị chặn, B dừng giữ", (f.files("api_"), f.hold()))
        f.off()

        f = Farm("hai-may")
        prepare(f, "purchasing")
        f.cut()
        A, B = f.name["A"], f.name["B"]
        real_settle, once = f.journal.settle_corrupt, []

        def settle(dev):
            if dev == A and not once:                                       # B cất trước, đúng giữa lúc A đọc và A cất
                once.append(1)
                real_settle(B)
            return real_settle(dev)
        f.journal.settle_corrupt, start = settle, len(f.ev)
        f.rig["A"].start()
        wait_until(lambda: not f.rig["A"].running(), 20)
        ok((A, "chạm") not in f.ev[start:] and not f.game["A"].purchases and f.hold(), "hai máy cùng gặp sổ hỏng, B cất trước: A hỏi web trước, không chạm iPhone, dừng giữ", (f.ev[start:], f.hold()))
        f.off()

        f = Farm("mot-may", "B")
        h = f.order("mot")
        f.spoil()
        ok("HỎNG" in f.hold("B") and WORD not in f.hold("B") and f.files(UNSURE), "chỉ có MỘT máy: dừng giữ một lần, và có dấu bền cho chính nó", (f.hold("B"), f.files("api_")))
        f.rig["B"].start()
        j = shop.wait_job(h, ends, 30)
        ok(j["status"] == "done" and not f.files(UNSURE), "…«Chạy lại» không mở lại app → hỏi web, nhận đơn như thường, hết dấu", (j["status"], j["message"], f.files("api_")))
        f.off()
        # sổ hỏng GIỮA đơn: mục mới của máy ghi đủ việc của nó → không chưa rõ; dấu thừa được dọn
        f = Farm("giua-don", "B")
        h, once = f.order("gd"), []

        def set_(dev, **k):
            if k.get("phase") == "finished" and not once:
                once.append(1)
                f.cut()
            return Journal.set(f.journal, dev, **k)
        f.journal.set = set_
        f.rig["B"].start()
        j = shop.wait_job(h, ends, 40)
        wait_until(lambda: not f.rig["B"].running(), 20)
        f = f.reopen()
        ok(j["status"] == "done" and once and not f.hold("B"), "sổ hỏng giữa đơn của chính máy: sổ mới có mục của nó → mở lại app không «chưa rõ»", (j["status"], f.hold("B")))
        f.rig["B"].start()
        ok(wait_until(lambda: not f.files(UNSURE), 20), "…lần chạy sau dọn luôn dấu thừa", f.files("api_"))
        f.off()

        f = Farm("bi-giu")
        prepare(f, "none")
        with fail_read(f.journal.state_file):
            f.rig["B"].start()
            wait_until(lambda: str(f.rig["B"].status().get("status")).startswith("Chờ"), 10)
            time.sleep(0.4)
        ok(not f.files(UNSURE) and not f.files(".corrupt-") and not f.hold(), "sổ chỉ BỊ GIỮ (không hỏng) → không sinh dấu", (f.files("api_"), f.hold()))
        f.off()

        # ---------- dấu / danh sách máy không đọc được ----------
        f = Farm("dau-hong", "ABD")
        prepare(f, "none")
        f.spoil()
        A, D = f.name["A"], f.name["D"]
        with fail_read(os.path.join(f.dir, UNSURE)):
            ok(f.hold("B") and f.hold() and f.run.hold_reason("ten-la") and f.normal() is False, "dấu bị giữ → mọi máy coi như đang giữ", f.hold())
        with open(os.path.join(f.dir, UNSURE), "wb") as fh:
            fh.write(b'{"mach')
        f = f.reopen()
        ok(all(WORD in f.hold(k) for k in "ABD") and f.normal() is False and {A, D} <= {c["name"] for c in f.run.customers()}, "dấu HỎNG → mọi máy đều chưa rõ", [f.hold(k) for k in "ABD"])
        ok(f.run.ack_hold(A) is True and not f.hold() and WORD in f.hold("D") and f.normal() is True, "…«Đã kiểm tra xong» gỡ đúng máy đó", (f.hold(), f.hold("D")))
        f = f.reopen()
        ok(not f.hold() and WORD in f.hold("D"), "…bền qua mở lại app", (f.hold(), f.hold("D")))
        ok(WORD in (f.run.hold_reason("ten-la") or "") and f.run.conflict("ten-la") == "ten-la" and f.run.conflict(A) is None, "…tên không có trong danh sách máy cũng bị chặn khi hỏi đích danh", f.run.conflict("ten-la"))
        f.cut()
        f.journal.settle_corrupt(f.name["B"])
        ok(f.mark()["all"] is True and WORD in f.hold() and WORD in (f.run.hold_reason("ten-la") or ""), "…sổ hỏng lần nữa: vẫn là «mọi máy», máy đã xác nhận cũng phải xác nhận lại", f.mark())
        f.journal.clear_unsure(A, ())
        ok(f.mark()["all"] is True and WORD in (f.run.hold_reason("ten-la") or ""), "…gỡ một máy lúc không đọc được danh sách máy → không kết luận là đã hết", f.mark())
        f.journal.broken.clear()
        [f.run.ack_hold(f.name[k]) for k in "BD"]
        ok(not f.files(UNSURE), "…xác nhận hết mọi máy trong danh sách → hết dấu", f.files("api_"))
        f.off()

        f = Farm("ds-may")
        prepare(f, "none")
        with fail_read("devices.json"):
            f.run.ident = None
            f.spoil()
        ok(WORD in f.hold() and WORD in (f.run.hold_reason("ten-bat-ky") or "") and "HỎNG" in f.hold("B"), "không đọc được danh sách máy lúc cất → MỌI tên đều chưa rõ", (f.hold(), f.hold("B")))
        f.off()

        # ---------- từng cổng chặn của app / AI / dòng lệnh ----------
        if "webview" not in sys.modules:
            sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
        import control, gui, presence, usbheal
        f = Farm("cong", "ABD")
        prepare(f, "none")
        for k, p in (("A", "PORT-GIA-1"), ("B", "PORT-GIA-2")):
            f.rig[k].nav.h.port = p
        store.save_group({"id": "g-test", "name": "Nhóm thử", "devices": list(f.name.values()), "scripts": [NORMAL, dict(f.rig["A"].script)]})
        f.spoil()
        A, api, keep = f.name["A"], gui.Api(), {k: getattr(gui, k) for k in ("RUNNER", "_ios_udids", "esp", "_web_gate", "_driver_job")}
        maps, sess = dict(gui.MGR.board_map), dict(gui.MGR.sessions)
        flashed = []
        gui.RUNNER, gui._ios_udids = f.run, lambda: set()
        gui._driver_job = lambda: None                      # hàm thật đọc thư mục tạm CHUNG của máy: bộ test khác chạy cùng lúc cũng để dấu «đang cài driver» ở đó
        gui.esp = types.SimpleNamespace(probe=lambda port: {"name": {"PORT-GIA-1": A, "PORT-GIA-2": f.name["B"]}.get(port)}, chip_info=lambda *a, **k: flashed.append(a) or {"ok": True},
                                        flash=lambda *a, **k: flashed.append(a) or {"ok": True}, erase=lambda *a, **k: flashed.append(a) or {"ok": True})
        gui.MGR.board_map.clear(); gui.MGR.sessions.clear()
        gui.MGR.board_map.update({A: "PORT-GIA-1", f.name["B"]: "PORT-GIA-2"})
        f.run.ident = gui._ident_now
        host = control.AppHost(gui.MGR, f.run, api, gui.CLAIMS)
        try:
            busy = []
            real_heal, real_win = usbheal.heal, usbheal.windows
            usbheal.windows, usbheal.heal = (lambda: True), (lambda udid, log, busy=None, _b=busy: _b.append(busy()) or ("skipped", "x"))
            try:
                f.run._usb_heal("may-khac", types.SimpleNamespace(e=types.SimpleNamespace(udid="u")), lambda *a: None, {})
            finally:
                usbheal.windows, usbheal.heal = real_win, real_heal
            facts = {d["name"]: d for d in gui._presence_facts()[0]}
            st = presence.device_status(facts[A])
            said = control.Control(host).farm_status().content[0]["text"]
            err = lambda r: (r.get("error") or r.get("log") or "") if isinstance(r, dict) and not r.get("ok") else ""
            gates = [("chạy kịch bản thường trên máy", lambda: err(api.machine_run("g-test", A, NORMAL["id"])), WORD),
                     ("chạy kịch bản thường cả nhóm", lambda: (api.group_run("g-test", [A], NORMAL["id"]).get("held") or {}).get(A) or "", WORD),
                     ("thử bước / Setup / Con trỏ / Danh mục", lambda: gui._customer_hold(A) or "", WORD),
                     ("thao tác tay «Xử lý tay»", lambda: gui._ManualHold(A)._take() or "", "không"),
                     ("AI / dòng lệnh điều khiển", lambda: host.acquire(A) or "", WORD),
                     ("AI / dòng lệnh chạy kịch bản", lambda: call(lambda: control.Control(host).start_run("g-test", A, NORMAL["id"])), WORD),
                     ("AI xem màn hình", lambda: call(lambda: host.eyes(A)), "đơn của khách"),
                     ("gán iPhone cho máy", lambda: err(api.set_udid(A, "UDID-khac")), A),
                     ("gán iPhone của máy cho tên khác", lambda: err(api.set_udid("ten-khac", "UDID-" + A)), A),
                     ("nạp firmware board của máy", lambda: err(api.esp_flash("PORT-GIA-1", "iPhoneFarm-77")), A),
                     ("đặt tên máy đó cho board khác", lambda: err(api.esp_flash("PORT-GIA-9", A)), "Tên"),
                     ("hỏi chip board của máy", lambda: err(api.esp_chip("PORT-GIA-1")), A),
                     ("đổi tên máy", lambda: gui._rename_precheck(A, "iPhoneFarm-77", "PORT-GIA-1")[0] or "", WORD),
                     ("xoá máy", lambda: err(api.delete_device(A)), WORD),
                     ("xoá firmware board của máy", lambda: err(api.esp_erase("PORT-GIA-1")), A),
                     ("dò máy (rung chuột + gán iPhone)", lambda: err(api.probe_match(A)), WORD),
                     ("dò máy trên máy vừa cất sổ (B)", lambda: err(api.probe_match(f.name["B"])), "HỎNG"),
                     ("dò board khác mà ra đúng iPhone của máy", lambda: err(api.probe_match("ten-la-do")), A),
                     ("xoá nhóm", lambda: err(api.group_delete("g-test")), A)]
            gui.MGR.board_map["ten-la-do"] = "PORT-GIA-7"
            real_probe, real_list, real_eyes = gui.prober.identify, gui.ios.list_connected, gui.Eyes
            rung = []
            gui.prober.identify = lambda port, cands: (rung.append(port), (cands[0], [(cands[0], 9)], None))[1]
            gui.ios.list_connected = lambda: [{"udid": "UDID-" + A, "name": "x", "model": "m", "ios": "16"}]
            gui.Eyes = lambda udid: (_ for _ in ()).throw(RuntimeError("giả"))

            def call(fn):
                try:
                    fn()
                    return ""
                except control.ToolError as e:
                    return str(e)
            for what, fn, word in gates:
                gui.MGR.board_map.update({A: "PORT-GIA-1", f.name["B"]: "PORT-GIA-2", "ten-la-do": "PORT-GIA-7"})      # (dò máy đóng mọi phiên / bảng cổng)
                got = fn()
                ok(word in got and f.dir not in got and not flashed, "cổng «%s» → chặn máy chưa rõ" % what, (got, flashed))
            ok(rung == ["PORT-GIA-7"] and next(d["udid"] for d in store.get_devices() if d["name"] == A) == "UDID-" + A and "ten-la-do" not in [d["name"] for d in store.get_devices()],
               "…dò máy: không rung chuột trên máy đang giữ, không đổi bảng gán của ai", (rung, store.get_devices()))
            gui.prober.identify, gui.ios.list_connected, gui.Eyes = real_probe, real_list, real_eyes
            # máy đã lỡ bị đổi bảng gán: iPhone CŨ ghi trong dấu vẫn là iPhone của khách
            store.upsert_device(A, "UDID-moi-gan")
            ok(f.run.conflict("ai-do", "UDID-" + A) == A and f.run.conflict("ai-do", "udid-MOI-gan") == A and "đang làm đơn" in err(api.set_udid("ten-khac", "UDID-" + A)),
               "đổi bảng gán không giấu được iPhone của khách: chặn theo CẢ iPhone trong dấu lẫn iPhone gán hiện tại", f.run.customers())
            store.upsert_device(A, "UDID-" + A)
            # máy đang DỪNG GIỮ vì lý do khác (B: còn lần chạy trong bộ nhớ, ghi iPhone lúc chạy) cũng vậy
            B = f.name["B"]
            store.upsert_device(B, "UDID-moi-gan-b")
            ok("HỎNG" in f.hold("B") and f.run.conflict("ai-do", "UDID-" + B) == B and f.run.conflict("ai-do", "UDID-moi-gan-b") == B,
               "…máy đang dừng giữ cũng chặn theo cả iPhone lúc chạy lẫn iPhone gán hiện tại", f.run.customers())
            store.upsert_device(B, "UDID-" + B)
            # nhóm không có máy chưa rõ thì xoá được
            store.save_group({"id": "g-khac", "name": "Nhóm khác", "devices": ["may-khac"], "scripts": []})
            ok(api.group_delete("g-khac") == {"ok": True} and store.get_group("g-khac") is None, "nhóm KHÔNG có máy chưa rõ nào → vẫn xoá được")
            # bản web (trang có thể đang do AI điều khiển): không ai gỡ được bằng cách chạy kịch bản nhận đơn
            sid, real_web = f.rig["A"].script["id"], gui.WEBDEV
            gui.WEBDEV = object()
            try:
                web = api._held_what(store.get_group("g-test"), [A], sid)
            finally:
                gui.WEBDEV = real_web
            ok(WORD in web.get(A, ""), "chế độ web: kịch bản nhận đơn cũng không chạy được trên máy chưa rõ", web)
            # máy chưa rõ mà còn lần chạy cũ trong bộ nhớ (kịch bản thường vừa xong): trạng thái phải nói chưa rõ, không phải «xong»
            done = threading.Thread(target=lambda: None)
            done.start(), done.join()
            f.run.workers[A] = {"thread": done, "hold": None, "mode": "once", "group_id": "g-test", "script_id": "s-thuong", "iter": 1, "status": "xong", "stop": threading.Event(),
                                "pause": threading.Event(), "counts": {}}
            snap = f.run.status()[A]
            ok(snap["unsure"] is True and WORD in snap["hold"] and WORD in snap["status"], "…máy còn lần chạy cũ trong bộ nhớ cũng hiện «chưa rõ»", snap)
            f.run.workers[A]["hold"] = "đơn R cần đối soát"
            ok(f.run.unsure_only(A) is False and f.run.status()[A]["unsure"] is False and A in api._held_what(store.get_group("g-test"), [A], sid),
               "…còn lý do giữ khác (cần đối soát) → không được coi là «chỉ chưa rõ»", f.run.status()[A])
            del f.run.workers[A]
            store.upsert_device("ten-khac", "UDID-" + A)
            ok(gui._customer_conflict("ten-khac") == A and f.run.start_machine("ten-khac", {"id": "g"}, NORMAL) is False, "CÙNG iPhone dưới tên khác → cũng bị chặn", gui._customer_conflict("ten-khac"))
            ok(busy == [True], "…không khởi động lại phần nhận iPhone dùng chung khi còn máy chưa rõ", busy)
            ok(st[0] == presence.HOLD and "chưa rõ" in st[1].lower() and f.dir not in st[1], "nhịp báo web: máy «đang giữ», ghi chú nói chưa rõ", st)
            ok(WORD in said and "ON HOLD" in said and f.files(".corrupt-")[0] in said and f.dir not in said, "farm status nêu lý do + tên tệp đã cất", said[:400])
            ok(control.Control(host)._held([A], False) == {} and WORD in control.Control(host)._held([A], True).get(A, ""), "…máy chưa rõ không cản lệnh DỪNG cả nhóm; dừng đích danh thì nói rõ")
            # kịch bản NHẬN ĐƠN của máy chưa rõ chạy được từ giao diện; AI thì không
            sid = f.rig["A"].script["id"]
            ok(control.ToolError and WORD in call(lambda: control.Control(host).start_run("g-test", A, sid)), "AI / dòng lệnh không chạy được kịch bản nhận đơn trên máy chưa rõ (chỉ người ở app)")
            ok(f.run.status()[A].get("unsure") is True and not api._held_what(store.get_group("g-test"), [A], sid) and A in api._held_what(store.get_group("g-test"), [A], NORMAL["id"]),
               "giao diện: kịch bản nhận đơn được phép, kịch bản thường thì không", f.run.status()[A])
            with fail_replace(os.path.join(f.dir, UNSURE)):
                no = api.machine_ack(A)
            ok(no.get("ok") is False and UNSURE in no.get("error", ""), "«Đã kiểm tra xong» mà không ghi được → báo rõ, chưa gỡ", no)
            ok(api.machine_ack(A) == {"ok": True} and not f.hold() and gui._customer_hold(A) is None, "«Đã kiểm tra xong» → mọi cổng mở lại", (f.hold(), gui._customer_hold(A)))
            # tên MA còn trong dấu (máy đã đổi tên từ trước): khoá iPhone đó, nhưng hiện ra ở danh sách máy và gỡ được bằng nút
            m = f.mark()
            m["machines"]["ten-ma"] = {"live": False, "udid": "UDID-" + A, "port": None}
            store.write_json(os.path.join(f.dir, UNSURE), m)
            row = next((d for d in api.list_devices() if d["name"] == "ten-ma"), {})
            ok(gui._customer_conflict(A) == "ten-ma" and WORD in (row.get("hold") or "") and row.get("configured") is False, "dấu còn tên không máy nào mang → hiện ở trang Thiết bị kèm lý do giữ", row)
            ok(api.machine_ack("ten-ma") == {"ok": True} and gui._customer_conflict(A) is None and "ten-ma" not in [d["name"] for d in api.list_devices()], "…«Đã kiểm tra xong» trên dòng đó → máy thật dùng lại được")
            # đổi tên máy: dấu đi theo sang tên mới
            D = f.name["D"]
            f.journal.rename_unsure(D, "iPhoneFarm-88")
            ok(not f.hold("D") and WORD in (f.run.hold_reason("iPhoneFarm-88") or ""), "đổi tên dở được làm nốt sau khi cất sổ → dấu theo máy sang tên mới", (f.hold("D"), f.run.hold_reason("iPhoneFarm-88")))
        finally:
            for k, v in keep.items():
                setattr(gui, k, v)
            gui.MGR.board_map.clear(); gui.MGR.sessions.clear()
            gui.MGR.board_map.update(maps); gui.MGR.sessions.update(sess)
            f.off()

        # cất sổ trong lúc đang đổi tên dở (rename_pending.json): đi hết đường làm nốt thật của app
        f = Farm("ten")
        prepare(f, "none")
        A, new = f.name["A"], f.name["A"] + "-moi"
        store.save_rename(A, new, None, flashed=True)
        f.spoil()
        real_runner, gui.RUNNER = gui.RUNNER, f.run
        try:
            left = gui._rename_steps(store.rename_pending())
        finally:
            gui.RUNNER = real_runner
        ok(left is None and not store.rename_pending() and WORD in (f.run.hold_reason(new) or "") and not f.hold(), "dấu «chưa rõ» + đổi tên dở cùng lúc → đổi xong, máy mang tên mới vẫn bị giữ",
           (left, f.run.hold_reason(new), f.hold()))
        f.off()
        marks(ok, tmp0)
    finally:
        for x in rigs:
            x.runner.stop_all(force=True)
        shop.features = had
        shop.move_all_queued_to_manual()
        shutil.rmtree(tmp0, ignore_errors=True)
        store.DATA_DIR, store.BUSY_WAIT = real_data, real_wait


def marks(ok, tmp0):
    """Tệp dấu «chưa rõ» (Journal + Runner, không cần web nạp): gộp nhiều lần hỏng, đổi tên, gỡ, nội dung lạ, app chết giữa chừng; lệnh `farm` khi app đóng."""
    import control
    from runner import Runner
    A, B, D = "iPhoneFarm-01", "iPhoneFarm-02", "iPhoneFarm-04"
    count = [0]

    def app(names=(A, B, D), settle=B, old=None):
        """(sổ, bộ chạy) như app vừa mở trên một thư mục dữ liệu mới (hoặc trên thư mục của `old`); `settle` vừa cất sổ hỏng."""
        if old is None:
            count[0] += 1
            store.DATA_DIR = os.path.join(tmp0, "dau-%02d" % count[0])
            os.makedirs(store.DATA_DIR)
            for n in names:
                store.upsert_device(n, "UDID-" + n)
        j = Journal(store.DATA_DIR)
        r = Runner(lambda n: (_ for _ in ()).throw(RuntimeError("không mở máy")), journal=j)
        r.ident = lambda n: (next((d.get("udid") for d in store.get_devices() if d["name"] == n), None), None)
        if settle:
            again(j, settle)
        return j, r

    def again(j, who):
        j.set(who, phase="finished", delivered=True)
        with open(j.state_file, "ab") as f:
            f.write(b"}{")
        j.settle_corrupt(who)
    mark = lambda j: store.read_json(j.unsure_file) if os.path.exists(j.unsure_file) else None

    def edit(j, **machines):
        m = mark(j)
        m["machines"].update(machines)
        store.write_json(j.unsure_file, m)
    dead = threading.Thread(target=lambda: None)
    dead.start(), dead.join()
    worker = lambda t, **k: dict({"thread": t, "hold": None, "mode": "once", "udid": None, "port": None, "group_id": "g", "script_id": "s", "iter": 0, "status": "",
                                  "stop": threading.Event(), "pause": threading.Event(), "counts": {}}, **k)

    # --- gộp dấu qua nhiều lần hỏng ---
    j, r = app()
    j.set(A, phase="finished", delivered=True)
    ok(WORD in (r.hold_reason(A) or ""), "máy chưa rõ mà sổ mới có mục mang tên nó → vẫn chưa rõ (chỉ máy đang chạy lúc cất mới tự gỡ bằng mục mới)")
    again(j, A)
    ok(WORD in (app(old=1, settle=None)[1].hold_reason(A) or "") and mark(j)["machines"][A]["live"] is False and len(mark(j)["files"]) == 2, "chính máy chưa rõ gặp sổ hỏng lần hai → vẫn chưa rõ hẳn", mark(j))
    edit(j, **{"ten-chi-trong-dau": {"live": False, "udid": "U-Q", "port": None}})
    again(j, B)
    ok("ten-chi-trong-dau" in mark(j)["machines"], "gộp cả máy chỉ còn ghi trong dấu cũ")
    told = []
    j.on_corrupt = lambda who, text: told.append(text)
    again(j, B)
    ok(A in told[0] and D in told[0] and "CHƯA RÕ" in told[0], "lời báo admin kể tên các máy bị chặn", told)
    # đang chạy kịch bản thường / lần chạy đã xong không phải «đang nhận đơn»
    j, r = app(settle=None)
    stop = threading.Event()
    alive = threading.Thread(target=stop.wait, daemon=True)
    alive.start()
    r.workers[A], r.workers[D] = worker(alive), worker(dead, mode="api")
    again(j, B)
    ok(mark(j)["machines"][A]["live"] is False and mark(j)["machines"][D]["live"] is False and mark(j)["machines"][A]["udid"] == "UDID-" + A
       and A in [c["name"] for c in r.customers()], "đang chạy kịch bản THƯỜNG, hoặc lần nhận đơn đã xong → chưa rõ hẳn; dấu ghi iPhone của máy", mark(j))
    ok(r.ack_hold(A) is False and mark(j)["machines"].get(A), "xác nhận lúc máy đang chạy → từ chối, dấu còn nguyên")
    stop.set()
    r.ident = lambda n: (_ for _ in ()).throw(store.DataBusy("bị giữ (giả)"))
    ok(r.conflict("ai-do", "UDID-" + D) == D, "bảng gán không đọc được → vẫn nhận ra iPhone theo dấu")

    # --- dấu «mọi máy» ---
    j, r = app(settle=None)
    with fail_read("devices.json"):
        again(j, B)
    again(j, D)
    ok(mark(j)["all"] is True and all(WORD in (r.hold_reason(n) or "") for n in (A, B, D, "ten-la")), "«mọi máy» giữ qua lần hỏng sau dù lần này đọc được danh sách máy", mark(j))
    ok(mark(j)["clear"] == [], "…máy gặp sổ hỏng (D) không tự được ghi là «đã xác nhận»", mark(j))
    r.ack_hold(A)
    j.rename_unsure(A, A + "-moi")
    ok(not r.hold_reason(A + "-moi") and WORD in (r.hold_reason(A) or ""), "«mọi máy»: máy đã xác nhận đổi tên → lời xác nhận đi theo tên mới")
    store.rename_device(A, A + "-moi")
    with fail_read("devices.json"):
        r.ack_hold(B)
        ok(mark(j)["all"] is True, "xác nhận lúc không đọc được danh sách máy → chưa kết luận là hết")
    r.ack_hold(B), r.ack_hold(D)
    ok(mark(j) is None, "…xác nhận đủ → hết dấu", mark(j))

    # --- keep / rename / dọn mục `live` ---
    j, r = app()
    edit(j, **{A: {"live": True, "udid": "U", "port": None}, D: {"live": True, "udid": "U", "port": None}})
    j.keep_unsure(A)
    j.set(A, phase="finished", delivered=True)
    ok(WORD in (r.hold_reason(A) or ""), "máy tự nhận là không biết mình (keep_unsure) → mục mới không gỡ dấu")
    j.rename_unsure(D, D + "-moi")
    j.set(D + "-moi", phase="finished", delivered=True)
    ok(WORD in (r.hold_reason(D + "-moi") or "") and D not in mark(j)["machines"], "máy `live` chưa ghi gì mà đổi tên → tên mới chưa rõ hẳn")
    j, r = app()
    edit(j, **{A: {"live": True, "udid": "U", "port": None}})
    j.set(A, phase="finished", delivered=True)
    j.rename_unsure(A, "ten-da-ro")
    ok(not r.hold_reason("ten-da-ro") and A not in mark(j)["machines"], "máy `live` đã ghi mục của mình (đã rõ) đổi tên → không bị giữ oan")
    edit(j, **{A: {"live": True, "udid": "U", "port": None}})
    r.ack_hold(D), r.ack_hold(B)
    ok(mark(j) is None, "gỡ máy cuối → dọn luôn mục `live` đã rõ, không để sót tệp dấu", mark(j))

    # --- lỗi đĩa lúc xoá dấu; hai hàm mới của store ---
    j, r = app((B,))
    real_rm = os.remove

    def bad_rm(p, *a, **k):
        if str(p) == j.unsure_file:
            raise OSError(28, "lỗi đĩa (giả)")
        return real_rm(p, *a, **k)
    os.remove = bad_rm
    try:
        got = r.ack_hold(B)
    finally:
        os.remove = real_rm
    ok(got is False and WORD in (r.hold_reason(B) or ""), "xoá tệp dấu bị lỗi đĩa → CHƯA gỡ", got)
    store.remove(os.path.join(store.DATA_DIR, "khong-co"))
    p = os.path.join(store.DATA_DIR, "x.json")
    real_f, real_t, time.strftime, time.time = time.strftime, time.time, lambda *a: "S", lambda: 5.0
    try:
        open(store.aside_name(p), "wb").close()
        ok(not os.path.exists(store.aside_name(p)), "hai lần cất cùng một mili giây → tên khác nhau, không đè tệp đã cất")
    finally:
        time.strftime, time.time = real_f, real_t

    # --- nhiều sổ hỏng đã cất: lời đối soát chỉ đúng tệp có nhắc mã đơn, không phải cứ tệp mới nhất ---
    many, _ = app(settle=None)
    for i, text in enumerate(('{"%s": {"job": "777", "phase": "purchasing"' % A, '{"%s": {"job": "888"}, "x": {"job": "666"' % A, '{"%s": {"job": "666"' % A), 1):
        with open(many.state_file + ".corrupt-2026010%d-000000-000" % i, "w", encoding="utf-8") as f:
            f.write(text)
    notes = {x: many.aside_note(x) for x in ("777", "888", "666", "999")}
    named = {x: [i for i in (1, 2, 3) if "corrupt-2026010%d" % i in t] for x, t in notes.items()}
    ok(named == {"777": [1], "888": [2], "666": [2, 3], "999": [1, 2, 3]} and "nhắc tới" not in notes["999"],
       "nhiều sổ hỏng đã cất → lời đối soát nêu đúng (các) tệp có nhắc mã đơn; không tệp nào nhắc thì nêu hết", notes)

    # --- sổ hỏng nhiều lần: mỗi máy nhớ MỌI tệp có thể còn bản ghi của nó (đơn của A nằm ở tệp ĐẦU, không phải tệp mới nhất) ---
    j, r = app()
    first = mark(j)["files"][0]
    r.ack_hold(B)
    again(j, B)
    second = mark(j)["files"][-1]
    ok(first != second and first in r.hold_reason(A) and second in r.hold_reason(A) and second in r.hold_reason(B) and first not in r.hold_reason(B),
       "sổ hỏng hai lần → máy chưa rõ từ lần đầu: lời giữ nêu CẢ HAI tệp; máy đã xác nhận trước lần sau: chỉ tệp sau", (r.hold_reason(A), r.hold_reason(B)))
    j.rename_unsure(D, D + "-moi")
    ok(first in r.hold_reason(D + "-moi") and second in r.hold_reason(D + "-moi"), "…đổi tên máy → các tệp đi theo", r.hold_reason(D + "-moi"))
    for _ in range(6):
        again(j, B)
    every = [os.path.basename(p) for p in j._quarantined()]
    ok(len(every) == 8 and all(x in r.hold_reason(A) for x in every) and all(x in (app(old=1, settle=None)[1].hold_reason(A) or "") for x in every),
       "…hỏng tám lần → vẫn nhớ đủ, kể cả sau khi mở lại app", (every, r.hold_reason(A)))
    again(j, A)
    ok(all(x in j.broken[A] for x in [first, second, j._quarantined()[-1][len(j.dir) + 1:]]), "…chính máy chưa rõ gặp sổ hỏng → lời dừng giữ cũng nêu đủ", j.broken[A])
    m = mark(j)
    m["machines"][A].pop("files")
    store.write_json(j.unsure_file, m)
    ok(all(x in r.hold_reason(A) for x in every), "dấu không ghi tệp nào là của máy → nêu hết", r.hold_reason(A))
    with open(j.unsure_file, "w", encoding="utf-8") as f:
        f.write("[]")
    ok(all(x in r.hold_reason(A) for x in every), "dấu HỎNG → nêu hết mọi tệp còn trong thư mục", r.hold_reason(A))
    j, r = app(settle=None)
    with fail_read("devices.json"):
        again(j, B)
    r.ack_hold(A)
    again(j, B)
    m = mark(j)
    ok(all(x in r.hold_reason(D) for x in m["files"]) and m["files"][0] not in r.hold_reason(A) and m["files"][1] in r.hold_reason(A),
       "«mọi máy» rồi hỏng lần nữa: máy chưa xác nhận nêu cả hai tệp, máy đã xác nhận chỉ tệp sau", (r.hold_reason(D), r.hold_reason(A)))

    # --- script kiểm trước khi cài (ops/may-phu/ipf_census.py): dấu còn / hỏng / sai dạng thì không được in «DAT» trơn ---
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "ops", "may-phu", "ipf_census.py")
    inst = os.path.join(tmp0, "cai")
    os.makedirs(os.path.join(inst, "app", "data"))
    good = {"files": ["api_state.json.corrupt-x"], "at": 1.0e9, "all": False, "clear": [], "machines": {A: {"live": False, "udid": None, "port": None}}}

    def census(text):
        p = os.path.join(inst, "app", "data", UNSURE)
        if text is None:
            store.remove(p)
        else:
            with open(p, "w", encoding="utf-8") as f:
                f.write(text)
        out = subprocess.run([sys.executable, "-I", "-X", "utf8", script, inst], capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
        return out.strip().splitlines()[-1]
    clean = census(None)
    ok(clean == "KET LUAN: DAT", "census: không có dấu → DAT trơn", clean)
    odd = {"hỏng": "{", "danh sách": "[]", "rỗng": "{}", "thiếu all": json.dumps({k: v for k, v in good.items() if k != "all"}), "all sai kiểu": json.dumps(dict(good, all="x")),
           "machines sai kiểu": json.dumps(dict(good, machines=[])), "mục máy sai kiểu": json.dumps(dict(good, machines={A: 1})), "đúng dạng": json.dumps(good)}
    said = {k: census(v) for k, v in odd.items()}
    ok(all(v.startswith("KET LUAN: DAT (chi de CAI ban moi)") and "KHONG DUOC LUI" in v for v in said.values()), "census: còn dấu, kể cả hỏng / sai dạng → nói rõ KHÔNG ĐƯỢC LÙI", said)

    # --- nội dung lạ không được làm hỏng cổng chặn / nút gỡ ---
    base = mark(j)
    bad = []
    for at in (-1, 0, 10 ** 18, float("nan"), float("inf"), True, "x", None, [1]):
        j, r = app((A, B))
        store.write_json(j.unsure_file, dict(base, at=at, machines={A: {"live": False}}))
        try:
            good = WORD in r.hold_reason(A) and r.status()[A]["unsure"] and r.customers() and r.ack_hold(A) and not r.hold_reason(A)
        except Exception as e:
            good = repr(e)
        if good is not True:
            bad.append((at, good))
    for live in ("false", 1, None):
        j, r = app((A, B))
        store.write_json(j.unsure_file, dict(base, machines={A: {"live": live}}))
        j.set(A, phase="finished", delivered=True)
        if not r.hold_reason(A):
            bad.append(("live", live))
    ok(not bad, "giờ vô lý / cờ sai kiểu trong dấu → vẫn chặn, vẫn hiện, vẫn gỡ được", bad)

    # --- app chết ngay SAU khi đổi tên sổ (chưa kịp làm gì nữa) ---
    for names in ((A, B, D), (B,)):
        j, r = app(names, settle=None)
        real_aside = store.set_aside

        def die(*a, **k):
            real_aside(*a, **k)
            raise SystemExit("app chết (giả)")
        store.set_aside = die
        try:
            again(j, B)
        except SystemExit:
            pass
        finally:
            store.set_aside = real_aside
        r = app(old=1, settle=None)[1]
        ok(not os.path.exists(j.state_file) and all(WORD in (r.hold_reason(n) or "") for n in names), "app chết ngay sau khi đổi tên sổ, %d máy → mở lại: mọi máy chưa rõ, kể cả máy cất sổ" % len(names),
           [r.hold_reason(n) for n in names])

    # --- app ĐÓNG: lệnh `farm` tự làm tại chỗ ---
    j, r = app()
    r.ack_hold(D)
    host = control.StandaloneHost()
    ok(host.acquire(D) is None, "app đóng: máy không giữ gì → điều khiển được", host.acquire(D))
    why = host.acquire(A) or ""
    ok(WORD in why and "MỞ app" in why and store.DATA_DIR not in why and mark(j)["machines"][A], "app đóng: máy chưa rõ → từ chối, chỉ rõ phải mở app xác nhận; không gỡ gì", why)
    store.upsert_device("ten-khac", "UDID-" + A)
    ok(A in (host.acquire("ten-khac") or ""), "…cùng iPhone dưới tên khác cũng vậy", host.acquire("ten-khac"))
    for phase, extra in (("holding", {"hold": {"job": "7", "step": "x"}}), ("purchasing", {}), ("claimed", {})):
        j.set(D, job="7", ref="R7", phase=phase, delivered=False, **extra)
        ok("R7" in (host.acquire(D) or "") and "MỞ app" in host.acquire(D), "…máy còn đơn «%s» trong sổ → từ chối" % phase, host.acquire(D))
    with fail_read(j.state_file):
        ok("không đọc được sổ đơn" in (host.acquire(D) or ""), "…sổ đơn không đọc được → từ chối", host.acquire(D))
    called = []
    c = control.Control(host)
    host.session = lambda name: called.append(name)
    try:
        c.tap(A, 1, 2)
        refused = ""
    except control.ToolError as e:
        refused = str(e)
    ok(WORD in refused and not called and c.list_devices is not None, "…lệnh bấm bị chặn TRƯỚC khi mở cổng board", (refused, called))
    # NHÌN màn hình cũng bị chặn (có thể đang hiện tài khoản / mã OTP của khách); xem trạng thái thì không
    r.ack_hold(D)
    j.set(D, phase="finished", delivered=True)
    store.upsert_device("may-trong", "UDID-may-trong")
    real_eyes, seen = control.Eyes, []

    class Eye:
        def __init__(self, udid):
            seen.append(udid)

        def screenshot(self):
            raise RuntimeError("chụp (giả)")
    control.Eyes = Eye
    try:
        looks = {}
        for who in (A, "ten-khac", "may-trong"):
            for what, fn in (("read_screen", lambda: c.read_screen(who)), ("find_text", lambda: c.find_text("x", who)), ("wait_for_text", lambda: c.wait_for_text("x", who, timeout=0))):
                try:
                    looks["%s · %s" % (who, what)] = str(fn())
                except Exception as e:
                    looks["%s · %s" % (who, what)] = str(e)
        locked = [v for k, v in looks.items() if not k.startswith("may-trong · ")]
        ok(len(locked) == 6 and all(WORD in v and "MỞ app" in v for v in locked) and set(seen) == {"UDID-may-trong"} and len(seen) == 3,
           "app đóng: ba lệnh NHÌN màn hình cũng bị chặn ở máy chưa rõ (kể cả dưới tên khác), không chụp gì; máy trống vẫn xem được", (looks, seen))
        with fail_read(j.state_file):
            try:
                c.read_screen("may-trong")
                blind = ""
            except control.ToolError as e:
                blind = str(e)
        ok("không đọc được sổ đơn" in blind and len(seen) == 3, "…sổ đơn không đọc được → cũng không nhìn", blind)
        ok(c.list_groups().content and len(seen) == 3, "…lệnh xem danh sách nhóm vẫn chạy")
    finally:
        control.Eyes = real_eyes
