#!/usr/bin/env python3
"""
order_loop_faults.py — phần 51 của test_api_mode.py (không chạy riêng): VÒNG NHẬN ĐƠN khi sổ đơn hỏng / bị giữ đúng khe hiểm (giữa đơn, giữa hai lần đọc),
lời báo không lộ đường dẫn máy tính, mật khẩu Apple ID không ở lại bộ nhớ. Tiếp nối order_faults.py (cùng cách tiêm lỗi, cùng web nạp giả).
"""
from __future__ import annotations
import builtins, json, os, re, shutil, sys, tempfile, threading, time, types

import history
import jobflow
import store
import wallets
from gateway import Gateway, GatewayError
from io_faults import fail_read
from jobflow import Journal, Outcome
from runner import HoldRequests, Runner

PATH_LEAK = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/](?!/)|[\\/]Users[\\/]|[\\/]home[\\/]|[\\/]tmp[\\/]")      # đường dẫn đầy đủ của máy tính


def leaks(texts):
    """Các lời có đường dẫn đầy đủ (ổ đĩa, thư mục người dùng, thư mục tạm của bài thử)."""
    roots = {os.path.expanduser("~").lower(), tempfile.gettempdir().lower()}
    return [t[:300] for t in map(str, texts) if PATH_LEAK.search(t) or any(r in t.lower() for r in roots)]


def run(env, shop, rig, rigs):
    ok, wait_until = env["ok"], env["wait_until"]
    print("\n== 51. Vòng nhận đơn: sổ đơn hỏng / bị giữ giữa hai lần đọc; lời báo; mật khẩu trong bộ nhớ ==")
    POOL, one, ends = "game-loop", [{"code": "coin_1050", "qty": 1}], ("done", "failed", "review")
    shop.add_game(POOL, "Game vòng", env["RULES"], env["OTP_CFG"], packages=[env["COIN"]])
    real_data, real_wait = store.DATA_DIR, store.BUSY_WAIT
    store.DATA_DIR, store.BUSY_WAIT = tempfile.mkdtemp(prefix="api-loop-"), 0.002

    class Spy(Gateway):
        def __init__(self, *a):
            super().__init__(*a)
            self.claims, self.sent, self.down = 0, [], False

        def claim(self, *a, **k):
            self.claims += 1
            return super().claim(*a, **k)

        def result(self, jid, result, *a, **k):
            self.sent.append(result)                       # (đếm cả lần gửi không tới)
            if self.down:
                raise GatewayError(0, "network", "mất mạng (giả)")
            return super().result(jid, result, *a, **k)

    def machine(tag, **beh):
        g = env["FakeGame"](env["accounts"](), **beh)
        r = rig(g, name="vong-" + tag, gateway_cls=Spy, pool=POOL)
        r.runner.NOT_READY_WAIT = 0.15
        r.alerts = []
        r.runner.alert = lambda ev, name, lines, photo=None: r.alerts.append((ev, " ".join(lines)))
        return g, r

    order = lambda ref: shop.create_order(ref, "a@test.vn", "PassA#1", one, pool=POOL)
    fin = lambda r, t=15: wait_until(lambda: not r.running(), t)

    def off(r):
        r.stop(force=True, wait=10)
        shop.move_all_queued_to_manual()

    def cut(r):
        with open(r.journal.state_file, "rb") as f:
            b = f.read()
        with open(r.journal.state_file, "wb") as f:
            f.write(b[:-9])

    def spoil_at(r, when, after=None):
        """Sổ hỏng ngay TRƯỚC lần ghi thoả `when`; `after(trường)` gọi sau mỗi lần ghi."""
        def set_(dev, **k):
            if when(k):
                cut(r)
            out = Journal.set(r.journal, dev, **k)
            if after:
                after(k)
            return out
        r.journal.set = set_
    finished = lambda k: k.get("phase") == "finished"
    try:
        # ---------- cờ «sổ hỏng, máy phải dừng giữ» ----------
        for tag, hold_read, say in (("co", False, "sổ hỏng lúc ghi kết quả đơn"), ("co-giu", True, "…và tệp sổ (mới) bị giữ đúng lần đọc kế tiếp")):
            g, r = machine(tag)
            h = order("T-051" + tag)
            with fail_read(r.journal.state_file, 0) as f:
                spoil_at(r, finished)
                sent = []

                def sent_mark(dev, job, run, _r=r, _f=f, _s=sent, **k):          # (tệp sổ mới bị giữ ngay sau khi ghi «đã gửi»)
                    out = Journal.set_same(_r.journal, dev, job, run, **k)
                    if k == {"delivered": True} and not _s:
                        _s.append(out)
                        _f.left = 25 if hold_read else _f.left
                    return out
                r.journal.set_same = sent_mark
                r.start()
                # (hạn chót rộng: ca đầu của phần này có thể phải chờ nạp bộ đọc chữ; điều được khẳng định vẫn là máy TỰ DỪNG, không mua lần hai)
                j = shop.wait_job(h, ends, 90)
                h2 = order("T-051%s-2" % tag)
                stopped = fin(r, 90)
                time.sleep(0.3)
            obs = (j["status"], shop.job(h2)["status"], len(g.purchases), stopped, r.runner.hold_reason(r.name))
            ok(j["status"] == "done" and sent == [True] and stopped and "HỎNG" in (obs[4] or "") and len(g.purchases) == 1 and shop.job(h2)["status"] == "queued",
               "%s → máy DỪNG GIỮ chờ đối soát, không nhận đơn kế tiếp" % say, obs)
            del r.journal.set, r.journal.set_same
            r.start()
            j2 = shop.wait_job(h2, ends, 90)
            ok(j2["status"] == "done" and len(g.purchases) == 2, "…«Chạy lại» → chạy tiếp, không dừng lần nữa vì cùng một lần sổ hỏng", (j2["status"], r.status().get("status")))
            off(r)
        g, r = machine("co-dung")
        h = order("T-051co-dung")
        spoil_at(r, finished, lambda k: finished(k) and r.runner.stop_machine(r.name))
        r.start()
        j = shop.wait_job(h, ends, 20)
        ok(fin(r) and j["status"] == "done" and "HỎNG" in (r.runner.hold_reason(r.name) or ""), "người vận hành bấm Dừng đúng lúc đó → máy vẫn ở trạng thái DỪNG GIỮ, không phải «đã dừng»",
           (j["status"], r.status().get("status")))
        off(r)

        # sổ hỏng giữa đơn + mất mạng lúc gửi kết quả: mục mới của máy phải đủ để gửi lại
        g, r = machine("gui-lai")
        h = order("T-051gui-lai")
        spoil_at(r, finished)
        r.client.down = True
        r.start()
        fin(r)
        rec = r.journal.get(r.name) or {}
        ok(str(rec.get("job")) == str(shop.job_id(h)) and rec.get("ref") == "T-051gui-lai" and rec.get("delivered") is False,
           "sổ hỏng giữa đơn: mục kết quả trong sổ mới có đủ mã đơn", rec)
        r.client.down = False
        r.start()
        j = shop.wait_job(h, ends, 15)
        ok(j["status"] == "done" and len(g.purchases) == 1, "…«Chạy lại» → gửi lại ĐÚNG kết quả «hoàn tất», không mua lại", (j["status"], j["message"], g.purchases))
        off(r)

        # ---------- đầu vòng ----------
        g, r = machine("dau")
        h = order("T-051dau")
        gwx = Gateway(shop.url, shop.key)
        jb = gwx.claim(r.name, POOL)["job"]
        gwx.progress(jb["id"], "purchasing", "x", run=jb.get("run"))
        gwx.upload_image(jb["id"], 1, "bill", b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9", run=jb.get("run"))
        r.journal.set(r.name, job=jb["id"], ref="T-051dau", run=jb.get("run"), phase="finished", delivered=False,
                      outcome=Outcome("done", "Nạp đủ 1 gói", [{"code": "coin_1050", "qty_done": 1, "status": "done", "message": ""}]).to_dict())
        gets = []

        def get(name):
            gets.append(1)
            if len(gets) == 1:
                raise store.DataBusy("bị giữ (giả)")
            return Journal.get(r.journal, name)
        r.journal.get = get
        r.start()
        j = shop.wait_job(h, ends, 15)
        ok(j["status"] == "done" and not g.purchases and not g.keylog, "sổ bị giữ ĐÚNG MỘT lần đọc đầu vòng → chờ đọc lại, gửi đúng kết quả còn nợ (không đi tiếp như «sổ trống»)", (j["status"], j["message"]))
        off(r)

        # web đã nhận kết quả mà dấu «đã gửi» chưa ghi được: chưa ghi được thì chưa làm gì khác, không gửi lại
        g, r = machine("no-dau")
        h = order("T-051no-dau")

        def no_mark(dev, job, run, **k):
            if k == {"delivered": True}:
                raise PermissionError(13, "tệp đang bị giữ (giả)", r.journal.state_file)
            return Journal.set_same(r.journal, dev, job, run, **k)
        r.journal.set_same = no_mark
        r.start()
        j = shop.wait_job(h, ends, 20)
        h2 = order("T-051no-dau2")
        time.sleep(1.2)
        ok(j["status"] == "done" and r.client.sent == ["done"] and shop.job(h2)["status"] == "queued" and r.running(),
           "không ghi được «đã gửi» → chờ ghi được đã, KHÔNG gửi lại kết quả, không xin đơn", (r.client.sent, shop.job(h2)["status"], r.status().get("status")))
        off(r)

        # ---------- tệp cài đặt / mã bản tool bị giữ đúng lúc bấm Chạy ----------
        if "webview" not in sys.modules:                             # (không mở cửa sổ thật)
            sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
        import gui
        in_dir = lambda n: os.path.join(store.DATA_DIR, n)

        def at_start(tag, file, spoil=None):
            """Máy lấy lời gọi web nạp bằng gui._gateway THẬT (địa chỉ của web giả). `spoil`: nội dung hỏng của tệp."""
            g, r = machine(tag)
            store.save_settings({"gateway_url": shop.url, "gateway_key": shop.key})
            store._INSTALL_IDS.pop(store.DATA_DIR, None)
            store.install_id()
            store._INSTALL_IDS.pop(store.DATA_DIR, None)               # như vừa mở app: chưa đọc mã bản tool lần nào
            r.opened, r.gw_ok = [], 0

            def factory():
                gui._gateway()                                         # (ném đúng lỗi của bản thật)
                r.gw_ok += 1
                return r.client
            r.runner._gateway = factory
            r.runner._session = lambda n: r.opened.append(n) or r.nav
            if spoil is not None:
                with open(in_dir(file), "wb") as f:
                    f.write(spoil)
            return g, r
        for tag, file in (("mo-caidat", "settings.json"), ("mo-ma", "install.json")):
            g, r = at_start(tag, file)
            h = order("T-051" + tag)
            with fail_read(in_dir(file)) as f:
                r.start()
                wait_until(lambda: r.alerts or not r.running(), 10)
                time.sleep(0.6)
                said = [e["text"] for e in r.logs if "Chưa nhận đơn" in e["text"]]
                obs = (r.running(), r.status().get("status"), r.client.claims, r.opened, len(r.alerts), said, shop.job(h)["status"])
                ok(r.running() and str(obs[1]).startswith("Chờ — ") and file in str(obs[1]) and "Không kết nối" not in str(obs[1]) and not r.client.claims and not r.opened and not g.keylog
                   and len(r.alerts) == 1 and file in r.alerts[0][1] and len(said) == 1 and obs[6] == "queued",
                   "%s bị giữ đúng lúc bấm Chạy → CHỜ (không dừng, không mở máy, không xin đơn), một dòng nhật ký, một tin admin" % file, obs)
                f.left = 0
                j = shop.wait_job(h, ends, 20)
            ok(j["status"] == "done" and len(g.purchases) == 1 and r.opened == [r.name], "…hết giữ → tự nhận đơn, không phải bấm Chạy lại", (j["status"], g.purchases, r.opened))
            off(r)
            # bấm Dừng trong lúc chờ
            g, r = at_start(tag + "-dung", file)
            with fail_read(in_dir(file)):
                r.start()
                wait_until(lambda: str(r.status().get("status")).startswith("Chờ — "), 10)
                r.stop()
                ok(not r.running() and r.status().get("status") == "đã dừng" and not r.opened and not r.runner.hold_reason(r.name) and "Bắt đầu nhận đơn" not in r.text(),
                   "…bấm Dừng trong lúc chờ → dừng ngay, chưa mở máy", (r.running(), r.status().get("status"), r.opened))
            # tệp HỎNG: chờ cũng vô ích → dừng, nêu tệp nào; không ghi đè
            g, r = at_start(tag + "-hong", file, b'{"cut')
            r.start()
            stopped = fin(r, 10)
            with open(in_dir(file), "rb") as f:
                same = f.read() == b'{"cut'
            ok(stopped and str(r.status().get("status")).startswith("DỪNG: ") and file in r.status()["status"] and "hỏng" in r.status()["status"] and same and not r.opened and not r.client.claims,
               "…%s HỎNG → máy dừng, nêu lý do, không ghi đè tệp" % file, (stopped, r.status().get("status"), same))
            off(r)
            os.remove(in_dir(file))
        g, r = at_start("mo-trong", "settings.json", b"{}")
        r.start()
        ok(fin(r, 10) and "Chưa cấu hình" in r.status().get("status") and not r.opened, "chưa cấu hình web nạp → vẫn dừng ngay như trước", r.status().get("status"))
        off(r)

        # bấm «Tạm dừng» trong lúc chờ: tệp nhả ra cũng KHÔNG mở máy, tới khi người vận hành bấm Tiếp tục
        g, r = at_start("mo-tam-dung", "settings.json")
        h = order("T-051mo-tam-dung")
        with fail_read(in_dir("settings.json")) as f:
            r.start()
            wait_until(lambda: str(r.status().get("status")).startswith("Chờ — "), 10)
            r.runner.pause_machine(r.name)
            f.left = 0
            wait_until(lambda: r.gw_ok, 10)
            paused = wait_until(lambda: r.status().get("paused") or r.opened, 10)
            time.sleep(0.6)
            obs = (paused, r.running(), r.status().get("status"), r.opened, r.client.claims, g.keylog, g.clicks, shop.job(h)["status"])
        ok(r.running() and not r.opened and not r.client.claims and not g.keylog and not g.clicks and str(obs[2]).startswith("TẠM DỪNG") and obs[7] == "queued",
           "bấm «Tạm dừng» trong lúc chờ tệp cài đặt → tệp nhả ra vẫn KHÔNG mở máy, không xin đơn", obs)
        r.runner.resume_machine(r.name)
        j = shop.wait_job(h, ends, 20)
        ok(j["status"] == "done" and r.opened == [r.name] and len(g.purchases) == 1, "…bấm «Tiếp tục» → mở máy, nhận đơn như thường", (j["status"], r.opened, g.purchases))
        off(r)
        g, r = at_start("mo-tam-dung2", "settings.json")
        with fail_read(in_dir("settings.json")) as f:
            r.start()
            wait_until(lambda: str(r.status().get("status")).startswith("Chờ — "), 10)
            r.runner.pause_machine(r.name)
            f.left = 0
            wait_until(lambda: r.status().get("paused"), 10)
            r.stop()
        ok(not r.running() and r.status().get("status") == "đã dừng" and not r.opened, "…đang tạm dừng như vậy mà bấm Dừng → dừng, chưa mở máy lần nào", (r.status().get("status"), r.opened))
        r.runner.resume_machine(r.name)

        # ---------- mọi lối thoát khi sổ vừa hỏng: máy ở trạng thái GIỮ, và chỉ dừng MỘT lần vì lần hỏng đó ----------
        resumable = lambda r: (r.status().get("login_hold") or {}).get("can_resume")
        import fake_shop
        had = shop.features
        for tag, what in (("setup", "dừng vì trang khác kịch bản (chưa gõ gì của khách)"), ("exc", "lỗi bất ngờ"), ("held", "đơn TREO rồi bấm Dừng")):
            if tag == "held":
                if env["OLD_SHOP"]:
                    continue                                      # (web bản cũ không có «treo»)
                shop.features = tuple(fake_shop.FEATURES) + (fake_shop.LOGIN_HOLD,)
            g, r = machine("thoat-" + tag, **({"shop_locked": True} if tag == "held" else {}))
            if tag == "held":
                r.script = env["order_script"](POOL, {"nav": [{"type": "tap_text", "text": "Cửa hàng"}, {"type": "wait_text", "text": "eFootball Coins", "timeout": 1}]})
            h, done = order("T-051thoat-" + tag), []

            def spoil(dev, _r=r, _done=done, **k):
                if k.get("phase") == "claimed" and not _done:
                    _done.append(1)
                    with open(_r.journal.state_file, "wb") as f:
                        f.write(b'{"x": {')
                return Journal.set(_r.journal, dev, **k)
            r.journal.set = spoil
            real_job = r.runner._handle_job

            def job(*a, _tag=tag, _real=real_job, **k):
                out = _real(*a, **k)
                if _tag == "exc":
                    raise RuntimeError("nổ (giả)")
                out.setup, out.result = True, "failed"
                return out
            if tag != "held":
                r.runner._handle_job = job
            r.start()
            if tag == "held":
                wait_until(lambda: resumable(r), 30)
                r.stop()
            stopped, r.runner._handle_job = fin(r, 20), real_job
            why = r.runner.hold_reason(r.name)
            ok(done and stopped and why and "HỎNG" in str((r.runner.workers.get(r.name) or {}).get("hold")) and not r.journal.broken,
               "sổ hỏng giữa đơn rồi thoát bằng: %s → máy ở trạng thái GIỮ, có nêu sổ hỏng" % what, (why, r.status().get("status"), r.journal.broken))
            n_claims = r.client.claims
            r.start()
            again = wait_until(lambda: not r.running() or resumable(r) or r.client.claims > n_claims, 20)
            time.sleep(0.4)
            ok(again and r.running(), "…«Chạy lại» → chạy luôn, không dừng thêm lần nữa vì cùng một lần sổ hỏng", (r.running(), r.status().get("status")))
            off(r)
        shop.features = had
        g, r = machine("thoat-ack")
        r.runner.workers[r.name] = {"thread": types.SimpleNamespace(is_alive=lambda: False), "hold": "đơn R cần đối soát", "mode": "api", "stop": threading.Event(), "abort": threading.Event(),
                                    "pause": threading.Event(), "group_id": "g", "iter": 0, "status": "", "counts": {}}
        r.journal.broken[r.name] = "sổ đơn HỎNG (giả)"
        ok(r.runner.ack_hold(r.name) is True and not r.journal.broken and not r.runner.hold_reason(r.name), "người vận hành bấm «Đã kiểm tra xong» → gỡ luôn cờ sổ hỏng của máy", r.journal.broken)
        r.start()
        ok(wait_until(lambda: r.client.claims, 15) and r.running(), "…chạy lại là nhận đơn, không dừng thừa", r.status().get("status"))
        off(r)

        # ---------- còn nợ kết quả đơn trước, web nhận rồi mà dấu «đã gửi» chưa ghi được: chưa xin đơn khác ----------
        g, r = machine("no-lai")
        h = order("T-051no-lai")
        gwx = Gateway(shop.url, shop.key)
        jb = gwx.claim(r.name, POOL)["job"]
        gwx.progress(jb["id"], "purchasing", "x", run=jb.get("run"))
        gwx.upload_image(jb["id"], 1, "bill", b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9", run=jb.get("run"))
        r.journal.set(r.name, job=jb["id"], ref="T-051no-lai", run=jb.get("run"), phase="finished", delivered=False,
                      outcome=Outcome("done", "Nạp đủ 1 gói", [{"code": "coin_1050", "qty_done": 1, "status": "done", "message": ""}]).to_dict())
        h2, bad, tries = order("T-051no-lai2"), [True], []

        def mark_late(dev, job, run, **k):
            if k == {"delivered": True} and bad:
                tries.append(r.client.claims)
                raise PermissionError(13, "tệp đang bị giữ (giả)", r.journal.state_file)
            return Journal.set_same(r.journal, dev, job, run, **k)
        r.journal.set_same = mark_late
        r.start()
        j = shop.wait_job(h, ends, 20)
        wait_until(lambda: len(tries) >= 4 or r.client.claims, 20)
        obs = (j["status"], len(tries), r.client.claims, shop.job(h2)["status"], r.status().get("status"))
        ok(j["status"] == "done" and len(tries) >= 4 and not r.client.claims and obs[3] == "queued", "gửi xong kết quả còn nợ mà chưa ghi được «đã gửi» → KHÔNG xin đơn khác tới khi ghi được", obs)
        bad.clear()
        j2 = shop.wait_job(h2, ends, 20)
        ok(j2["status"] == "done" and len(g.purchases) == 1, "…ghi được rồi mới nhận đơn sau", (j2["status"], g.purchases))
        off(r)

        # ---------- không quay vòng không nghỉ ----------
        def spins(tag, prep, n):
            g, r = machine(tag)
            order("T-051" + tag)
            count = []
            prep(r, count)
            r.start()
            time.sleep(1.2)
            seen, claims, logs = len(count), r.client.claims, len([e for e in r.logs if "sổ đơn" in e["text"]])
            ok(1 <= seen <= n and not claims and r.running() and logs <= 1, "%s → vòng nhận đơn có nghỉ, không xin đơn, không tràn nhật ký" % tag, (seen, claims, logs, r.running()))
            off(r)

        def held(exc):
            def prep(r, count):
                real = r.runner._held_record

                def rec(name, book=None):
                    if threading.current_thread() is (r.runner.workers.get(r.name) or {}).get("thread"):
                        count.append(1)
                        raise exc("giả")
                    return real(name, book)
                r.runner._held_record = rec
            return prep

        def flicker(r, count):                               # lần đọc nào cũng «hỏng» mà tới lúc cất thì tệp lại đọc được
            def get(name):
                count.append(1)
                raise store.DataCorrupt("giả")
            r.journal.get = get
            r.journal.settle_corrupt = lambda name: None
        spins("đơn treo không đọc được mãi", held(store.DataBusy), 12)
        spins("đơn treo đọc ra «hỏng» mãi", held(store.DataCorrupt), 5)
        spins("sổ đọc ra «hỏng» rồi lại đọc được mãi", flicker, 5)

        # ---------- lời báo: đúng số gói đã mua; không lộ đường dẫn ----------
        real_run = jobflow.JobFlow.run

        class NoFinish(Journal):
            def set(self, device, **f):
                if f.get("phase") == "finished":
                    raise PermissionError(13, "Permission denied", self.state_file)
                return Journal.set(self, device, **f)
        said = {}
        jd = tempfile.mkdtemp(prefix="journal-51-")
        try:
            for what, bought, marked, risky in (("chưa tới bước mua", 0, False, False), ("đã tới mốc, chưa mua", 0, True, False), ("đã chạm, chưa rõ", 0, True, True), ("mua 2", 2, True, False),
                                                ("mua 1, lần sau chưa rõ", 1, True, True)):
                def fake(self, b=bought, m=marked, k=risky):
                    self.bought, self._marked, self.risky = b, m, k
                    return Outcome("review", "x")
                jobflow.JobFlow.run = fake
                rr = Runner(lambda n: None, journal=NoFinish(jd))
                out = rr._handle_job("may", {}, None, None, {"id": "56", "ref": "R56", "run": 1, "status": "sent", "items": []}, False, {}, {}, {}, threading.Event(),
                                     lambda *a: None, lambda *a: None)
                said[what] = out.message
        finally:
            jobflow.JobFlow.run = real_run
            shutil.rmtree(jd, ignore_errors=True)
        head = lambda k: said[k].split(" — ")[0]
        ok("chưa tới bước mua" in head("chưa tới bước mua") and "chưa mua gói nào" in head("đã tới mốc, chưa mua") and "sau khi mua" not in head("đã tới mốc, chưa mua")
           and "chưa rõ" in head("đã chạm, chưa rõ") and "sau khi mua" not in head("đã chạm, chưa rõ") and "sau khi mua 2 gói" in head("mua 2")
           and "sau khi mua 1 gói" in head("mua 1, lần sau chưa rõ") and "chưa rõ" in head("mua 1, lần sau chưa rõ"),
           "không ghi được sổ lúc kết thúc đơn: lời nói đúng số gói ĐÃ mua (chưa mua gói nào thì không nói «sau khi mua»)", said)
        ok(all("app/data/api_state.json" in t for t in said.values()) and not leaks(said.values()), "…nêu app/data/<tên tệp>, không đường dẫn đầy đủ", said)

        g, r = machine("tam")
        h = order("T-051tam")
        real_open, on = builtins.open, [0]

        def no_tmp(file, mode="r", *a, **k):
            if on[0] and str(file).startswith(r.journal.state_file) and "w" in mode:
                raise PermissionError(13, "Permission denied", str(file))
            return real_open(file, mode, *a, **k)

        def mark(dev, **k):
            on[0] = 1
            try:
                return Journal.mark_purchasing(r.journal, dev, **k)
            finally:
                on[0] = 0
        r.journal.mark_purchasing = mark
        builtins.open = no_tmp
        try:
            r.start()
            j = shop.wait_job(h, ends, 20)
        finally:
            builtins.open = real_open
        ok(j["status"] in ends and not g.purchases and "api_state.json" in j["message"] and not leaks([j["message"]]),
           "không tạo được tệp tạm lúc ghi mốc mua → không mua, lời gửi WEB chỉ có tên tệp", (j["status"], j["message"]))
        off(r)

        jd = tempfile.mkdtemp(prefix="journal-51-")
        rr = Runner(lambda n: None, journal=Journal(jd))
        raw = PermissionError(13, "Permission denied", rr.journal.state_file)
        rr.journal.set("may", job="1", phase="holding", hold={"job": "1", "step": "x"})
        texts = [rr._unread_text(raw), rr._unread_text(store.DataBusy("x")), rr._unlogged(raw, "R", "lúc x", "done", lambda *a: None).message]
        rr.journal._read = lambda patient=False: (_ for _ in ()).throw(raw)
        texts += [rr.hold_reason("may"), rr.owes("may"), rr.data_trouble("may"), json.dumps(rr.status(), ensure_ascii=False), rr.manual_begin("may")[1]]
        rr.journal.settle_corrupt = lambda n: (_ for _ in ()).throw(raw)
        texts.append(rr._settle_corrupt("may", raw))
        ok(all(texts) and not leaks(texts), "mọi lời nêu sổ đơn (trạng thái máy, farm status, lời dừng) không có đường dẫn đầy đủ", leaks(texts) or texts)
        shutil.rmtree(jd, ignore_errors=True)

        # lỗi KHÔNG phải của tệp dữ liệu mà mang đường dẫn máy tính, ở ba chỗ của một đơn → mọi cửa ra (web nạp, Telegram, trạng thái máy, farm status) chỉ còn tên tệp
        X = "C:\\Users\\ten-that\\AppData\\Local\\anh.png"
        for tag, what in (("truoc-mua", "đọc màn hình ngay trước cú mua"), ("dang-xuat", "kiểm game đã đăng xuất"), ("boc", "lỗi bất ngờ giữa đơn")):
            g, r = machine("duong-dan-" + tag)
            r.raw_logs = True                                     # (nhật ký cục bộ được giữ nguyên lời lỗi — không tính ở phép kiểm cuối)
            h, real_text = order("T-051duong-dan-" + tag), g.text

            def text(_g=g, _r=r, _real=real_text, _tag=tag):
                if _tag == "truoc-mua" and (_r.journal.get(_r.name) or {}).get("phase") == "purchasing":
                    raise PermissionError(13, "Permission denied", X)
                if _tag == "dang-xuat":
                    raise OSError(28, "No space left", X)
                return _real()
            g.text = text
            sent, res, prog = [], r.client.result, r.client.progress
            r.client.result = lambda *a, _res=res, _sent=sent, **k: _sent.append(repr((a, k))) or _res(*a, **k)
            real_flow = jobflow.JobFlow._flow
            if tag == "boc":
                jobflow.JobFlow._flow = lambda self: (_ for _ in ()).throw(RuntimeError("không chạy được %s" % X))
            snaps = []
            try:
                r.start()
                end = time.time() + 40
                while time.time() < end and not (shop.job(h)["status"] in ends or not r.running()):
                    snaps.append(json.dumps(r.runner.status(), ensure_ascii=False))
                    time.sleep(0.02)
                fin(r, 3)
            finally:
                jobflow.JobFlow._flow = real_flow
            row = shop.job(h)
            outs = {"web": [str(row["message"]), json.dumps(shop.job_row(h), ensure_ascii=False, default=str)], "Telegram": [a[1] for a in r.alerts],
                    "trạng thái": snaps + [json.dumps(r.runner.status(), ensure_ascii=False), str(r.runner.hold_reason(r.name)), json.dumps(r.runner.customers(), ensure_ascii=False, default=str)]}
            low = lambda t: t.replace("\\\\", "\\").lower()
            bad = {k: [t[:300] for t in v if "ten-that" in t or "c:\\users" in low(t)] for k, v in outs.items()}
            said = " ".join(outs["Telegram"] + outs["trạng thái"]) if tag == "dang-xuat" else str(row["message"])
            why = {"truoc-mua": "Permission denied", "dang-xuat": "No space left", "boc": "không chạy được"}[tag]
            ok(not any(bad.values()) and "anh.png" in said and why in said and not g.purchases, "%s: không cửa ra nào mang đường dẫn; lời vẫn có tên tệp + lý do" % what, (bad, said[:300], row["status"], g.purchases))
            del g.text
            off(r)
        import control
        rr = Runner(lambda n: None)
        rr._log("may", "hỏng ở " + X)
        shown = control.Control(control.AppHost(None, rr, None)).farm_status().content[0]["text"]
        ok("ten-that" not in shown and "anh.png" in shown and X in rr.log_tail()[-1]["text"], "farm status: dòng nhật ký in ra đã lọc; nhật ký cục bộ giữ nguyên", shown)

        # ---------- từng cổng khi không đọc được tệp ----------
        jd = tempfile.mkdtemp(prefix="journal-51-")
        rr = Runner(lambda n: (_ for _ in ()).throw(RuntimeError("không mở máy")), journal=Journal(jd))
        rr.journal.set("may", job="1", ref="R1", run=1, phase="claimed")
        script = {"id": "s", "name": "S", "mode": "once", "steps": [{"type": "home"}]}
        rr.ident = lambda n: (_ for _ in ()).throw(store.DataBusy("devices.json bị giữ (giả)"))
        ok(rr.start_machine("may", {"id": "g", "name": "G"}, script) is False and "may" not in rr.workers and "devices.json" in (rr.data_trouble("may") or ""),
           "không đọc được bảng gán iPhone → KHÔNG chạy (không biết tên này trỏ vào máy nào), có lời nói vì sao")
        rr.ident = None

        class Alive:
            is_alive = staticmethod(lambda: True)
        req = HoldRequests()
        rr.workers["may"] = {"thread": Alive(), "stop": threading.Event(), "abort": threading.Event(), "pause": threading.Event(), "mode": "api", "hold_req": req, "status": "",
                             "group_id": "g", "iter": 0, "counts": {}}
        with fail_read(rr.journal.state_file):
            ok(rr._mark_hands("may") is False and not req.hands, "không đọc được sổ → KHÔNG cho thao tác tay (chưa đánh dấu được)")
            rr.pause_machine("may")
        ok(req.hands is True and req.touches >= 1, "…nhưng bấm «Dừng máy» thì nhớ «đã có thao tác tay»: đơn treo sau đó phải được người ở app xác nhận mới «Tiếp tục»", (req.hands, req.touches))
        rr.workers.clear()

        for bad in ([], {"may": 1}, {"may": {"touched": "77"}}):
            with open(rr.journal.state_file, "w", encoding="utf-8") as f:
                json.dump(bad, f)
            got = []
            for fn in (rr.journal.get, rr.journal.peek):
                try:
                    got.append(fn("may"))
                except store.DataCorrupt:
                    got.append("hỏng")
            ok(got == ["hỏng", "hỏng"] and rr.hold_reason("may"), "sổ đơn sai dạng %s → là sổ HỎNG, không phải «không có đơn»" % json.dumps(bad), got)

        import usbheal
        real_heal, real_win, asked = usbheal.heal, usbheal.windows, []
        usbheal.windows, usbheal.heal = (lambda: True), (lambda udid, log, busy=None: asked.append(busy()) or ("skipped", "x"))
        try:
            nav = type("N", (), {"e": type("E", (), {"udid": "u"})()})()
            rr._usb_heal("may-khac", nav, lambda *a: None, {})
            os.remove(rr.journal.state_file)
            rr._usb_heal("may-khac", nav, lambda *a: None, {})
        finally:
            usbheal.windows, usbheal.heal = real_win, real_heal
        ok(asked == [True, False], "không đọc được sổ đơn → coi như có máy đang giữ đơn: KHÔNG khởi động lại phần nhận iPhone dùng chung", asked)
        shutil.rmtree(jd, ignore_errors=True)

        # ---------- mật khẩu Apple ID ----------
        PW, hd = "MK-APPLE-GIA-51", tempfile.mkdtemp(prefix="hist-51-")
        g, r = machine("mk")
        shop.set_price(POOL, "coin_1050", "JPY", 160000, "1050")
        wallets.save(r.name, "may@example.com", "JPY", password=PW)
        wallets.topup(r.name, "100000")
        r.runner.history = history.History(hd)
        snaps, stop = [], []

        def poll():
            while not stop:
                snaps.append(json.dumps([r.runner.status(), r.runner.customers()], ensure_ascii=False, default=str))
                time.sleep(0.02)
        t = threading.Thread(target=poll, daemon=True)
        t.start()
        h = order("T-051mk")
        r.start()
        j = shop.wait_job(h, ends, 20)
        during = ((r.runner.workers[r.name].get("wallet") or {}).get("apple") or {}).get("password") == PW
        r.stop()
        left = ["wallet" in r.runner.workers[r.name]]
        r.runner._handle_job = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("nổ giữa đơn (giả)"))
        order("T-051mk2")
        r.start()
        fin(r)
        left.append("wallet" in r.runner.workers[r.name])
        stop.append(1)
        t.join(5)
        blob = "".join(snaps) + r.text() + json.dumps(r.alerts, ensure_ascii=False) + json.dumps(shop.job(h), ensure_ascii=False, default=str)
        for d in (hd, r.jdir, store.DATA_DIR):
            for b, _, fs in os.walk(d):
                for n in fs:
                    with open(os.path.join(b, n), "rb") as f:
                        blob += f.read().decode("utf-8", "replace")
        ok(j["status"] == "done" and during and left == [False, False], "mật khẩu Apple ID chỉ ở trong bộ nhớ lúc chạy; lần chạy kết thúc (dừng / lỗi bất ngờ) thì gỡ", (j["status"], during, left))
        ok(len(snaps) > 5 and PW not in blob, "…không có trong trạng thái, nhật ký, lịch sử, lời báo, tệp dữ liệu nào")
        shutil.rmtree(hd, ignore_errors=True)
        off(r)
    finally:
        shutil.rmtree(store.DATA_DIR, ignore_errors=True)
        store.DATA_DIR, store.BUSY_WAIT = real_data, real_wait

    # mọi lời của MỌI máy trong cả bộ thử: nhật ký, báo admin, trạng thái / lời giữ, lời gửi web nạp
    texts = [e["text"] for x in rigs if not getattr(x, "raw_logs", False) for e in x.logs] +[" ".join(a) for x in rigs for a in getattr(x, "alerts", []) if isinstance(a, tuple)]
    texts += [str(w.get(k) or "") for x in rigs for w in x.runner.workers.values() for k in ("status", "hold", "last_msg")]
    with shop.lock:
        texts += [str(row.get("message") or "") for row in shop.jobs.values()]
    ok(texts and not leaks(texts), "không lời nào (nhật ký, Telegram, trạng thái, web nạp) có đường dẫn đầy đủ của máy tính — %d lời" % len(texts), leaks(texts)[:5])
