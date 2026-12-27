#!/usr/bin/env python3
"""
order_faults.py — phần 50 của test_api_mode.py (không chạy riêng): TỆP DỮ LIỆU đọc / ghi hỏng trong luồng nhận đơn. Dùng web nạp giả, máy giả và bộ
đếm của test_api_mode (đưa vào qua `run`); lỗi tiêm ở mức tệp (io_faults) trên thư mục tạm. FARM_LOOK=1: in cả hành vi quan sát được.
"""
from __future__ import annotations
import json, os, shutil, tempfile, threading, time

import jobflow
from jobflow import Journal
from gateway import Gateway, GatewayError
from runner import Runner

ok = wait_until = FakeGame = accounts = order_script = RULES = OTP_CFG = COIN = None          # (của test_api_mode — xem run)


def run(env, shop, rig):
    for k in ("ok", "wait_until", "FakeGame", "accounts", "order_script", "RULES", "OTP_CFG", "COIN"):
        globals()[k] = env[k]
    data_fault_tests(shop, rig)


def data_fault_tests(shop, rig):
    """50. TỆP DỮ LIỆU đọc / ghi hỏng trong LUỒNG NHẬN ĐƠN (ví, sổ đơn, nhóm): bị chương trình khác giữ, hoặc hỏng → trạng thái an toàn (không nhận
    đơn mới / dừng giữ máy), không chết luồng, không bao giờ nhận đơn mà bỏ kiểm ví, không mua hai lần. Lỗi tiêm ở mức TỆP (io_faults) trên thư mục tạm."""
    print("\n== 50. Tệp dữ liệu (ví / sổ đơn / nhóm) bị giữ hoặc hỏng trong luồng nhận đơn → an toàn, không sai tiền ==")
    import store, wallets
    from io_faults import fail_read, fail_replace
    LOOKING = bool(os.environ.get("FARM_LOOK"))

    def show(name, obs):
        if LOOKING:
            print("  [quan sát] %s: %s" % (name, json.dumps(obs, ensure_ascii=False, default=str)[:900]))
    POOL = "game-data"
    shop.add_game(POOL, "Game tệp hỏng", RULES, OTP_CFG, packages=[COIN, {"code": "starter", "name": "Gói Khởi đầu", "ocr_text": "Khởi đầu",
                                                                          "price_text": "25.000", "limit_type": "multi", "max_qty": 5}])
    for c in ("coin_1050", "starter"):
        shop.set_price(POOL, c, "JPY", 160000 if c == "coin_1050" else 50000, "1050" if c == "coin_1050" else "25.000")
    one, ends = [{"code": "coin_1050", "qty": 1}], ("done", "failed", "review")
    real_data, real_wait = store.DATA_DIR, getattr(store, "BUSY_WAIT", None)
    store.DATA_DIR = tempfile.mkdtemp(prefix="api-dataio-")
    store.BUSY_WAIT = 0.002                                       # (thật: 0,05 giây × 20 lần)
    wal = lambda n: os.path.join(store.DATA_DIR, n)

    class Spy(Gateway):
        """Đếm lời xin đơn + kết quả; `after` = việc làm ngay khi web vừa giao đơn (trước khi bộ chạy nhận được)."""
        def __init__(self, *a):
            super().__init__(*a)
            self.claims, self.results, self.asked, self.after = [], [], 0, None

        def claim(self, device, pool, wallet=None):
            self.claims.append(wallet)
            r = super().claim(device, pool, wallet)
            if r.get("job") and self.after:
                f, self.after = self.after, None
                f()
            return r

        def result(self, jid, result, *a, **k):
            r = super().result(jid, result, *a, **k)
            self.results.append(result)
            return r

        def job(self, jid):
            self.asked += 1
            return super().job(jid)

    def machine(tag, wallet=False, script=None, **beh):
        g = FakeGame(accounts(), **beh)
        r = rig(g, name="tep-" + tag, gateway_cls=Spy, pool=POOL, local_steps=script)
        r.runner.NOT_READY_WAIT = 0.15
        r.alerts = []
        r.runner.alert = lambda ev, name, lines, photo=None: r.alerts.append((ev, " ".join(lines)))
        if wallet:
            wallets.save(r.name, "may@example.com", "JPY", password="mk-gia-50")
            wallets.topup(r.name, "100000")
        return g, r

    def order(ref, items=None):
        return shop.create_order(ref, "a@test.vn", "PassA#1", items or one, pool=POOL)

    def off(r):
        r.stop(force=True, wait=10)
        shop.move_all_queued_to_manual()

    def fin(r):                                                 # máy đã tự dừng?
        return wait_until(lambda: not r.running(), 20)
    def late_fault(r, f):
        """Tệp chỉ bị giữ từ lúc máy đã bắt đầu chạy (mở phiên) — trước vòng nhận đơn đầu tiên."""
        f.left, f.hits = 0, 0
        r.runner._session = lambda n: (setattr(f, "left", None), r.nav)[1]
    unexpected = lambda r: "không mong đợi" in r.text()
    idle = lambda r: wait_until(lambda: r.status().get("status") == "Chờ đơn", 10)

    try:
        # ---------- VÍ ----------
        for tag, file, how in (("vi-so", "wallet-ledger.jsonl", "sổ ví bị giữ"), ("vi-khai", "wallets.json", "tệp ví bị giữ")):
            g, r = machine(tag, wallet=True)
            h = order("T-050" + tag)
            with fail_read(wal(file)) as f:
                r.start()
                # (chờ theo ĐIỀU KIỆN, không theo giờ: máy tải nặng thì một vòng chờ lâu hơn nhiều — tới lúc đã báo admin rồi còn thử đọc thêm ≥ 2 vòng nữa)
                wait_until(lambda: r.client.claims or r.alerts or not r.running(), 90)
                seen = f.hits
                wait_until(lambda: r.client.claims or len(r.alerts) > 1 or not r.running() or f.hits >= seen + 2 * store.BUSY_TRIES + 2, 90)
                obs = {"xin đơn": len(r.client.claims), "ví gửi kèm": r.client.claims[:2], "đơn": shop.job(h)["status"], "còn chạy": r.running(),
                       "trạng thái": r.status().get("status"), "báo admin": len(r.alerts), "lời": [a[1][-160:] for a in r.alerts[:1]], "mua": len(g.purchases),
                       "lỗi không mong đợi": unexpected(r)}
            show(how + " trước khi nhận đơn", obs)
            ok(not r.client.claims and shop.job(h)["status"] == "queued" and obs["còn chạy"] and obs["báo admin"] == 1 and not g.purchases and not obs["lỗi không mong đợi"],
               "%s → KHÔNG xin đơn (không bao giờ xin như «máy không có ví»), luồng còn sống, báo admin đúng một lần" % how, obs)
            j = shop.wait_job(h, ends, 90) if r.running() else shop.job(h)
            ok(j["status"] == "done" and len(g.purchases) == 1 and (r.client.claims[-1] or r.client.claims[0] or {}).get("currency") == "JPY"
               and all(c for c in r.client.claims), "…đọc lại được → tự nhận đơn, xin đơn có kèm ví, mua đúng một lần", (j["status"], g.purchases, r.client.claims[:3]))
            off(r)

        # dòng hỏng Ở GIỮA sổ ví (chủ dự án chốt): bỏ qua dòng đó, máy VẪN nhận đơn, chỉ báo — nơi báo là luồng tự báo web, không phải bộ chạy đơn
        import presence
        g, r = machine("vi-hong", wallet=True)
        wallets.topup(r.name, "5")
        keep = open(wal("wallet-ledger.jsonl"), "rb").read()
        lines = keep.splitlines(True)
        with open(wal("wallet-ledger.jsonl"), "wb") as f:           # dòng cuối (nạp 5 ¥) còn, chèn một dòng hỏng ngay trước nó
            f.write(b"".join(lines[:-1]) + b'{"t": 1, "machine": "x", "ki\n' + lines[-1])
        told = []
        sync = lambda: presence.Reporter(lambda: Gateway(shop.url, shop.key), lambda: ([], []), wallets=wallets, log=lambda t: told.append(t),
                                         alert=lambda ev, name, ls: told.append((ev, " ".join(ls)))).once()
        sync()
        h = order("T-050vi-hong")
        r.start()
        j = shop.wait_job(h, ends, 20)
        sync(); sync()                                              # (mỗi lần một luồng tự báo MỚI — như mở lại app)
        sent = next((c for c in r.client.claims if c), None) or {}
        obs = {"đơn": j["status"], "mua": len(g.purchases), "ví gửi kèm": sent, "còn chạy": r.running(), "bộ chạy báo": r.alerts, "luồng tự báo": told, "lỗi không mong đợi": unexpected(r)}
        show("sổ ví hỏng ở giữa", obs)
        ok(j["status"] == "done" and len(g.purchases) == 1 and obs["còn chạy"] and sent.get("currency") == "JPY" and sent.get("available") == 10000500 and not obs["lỗi không mong đợi"],
           "sổ ví hỏng ở giữa → VẪN xin đơn, số dư tính trên các dòng đọc được, mua đúng một lần", obs)
        ok(len(told) == 2 and told[1][0] == "ledger" and "wallet-ledger.jsonl" in told[0] and '"machine"' not in told[0] and not [a for a in r.alerts if "wallet-ledger" in a[1]],
           "…báo admin đúng một lần (một dòng nhật ký + một tin), nêu tên tệp, không in nội dung dòng", (told, r.alerts))
        off(r)

        g, r = machine("vi-sau", wallet=True)
        h = order("T-050vi-sau")
        with fail_read(wal("wallets.json"), 0) as fw, fail_read(wal("wallet-ledger.jsonl"), 0) as fl:
            def broke():
                fw.left = fl.left = None
            r.client.after = broke
            r.start()
            j = shop.wait_job(h, ends, 8)
            time.sleep(0.6)
            obs = {"đơn": j["status"], "mua": len(g.purchases), "còn chạy": r.running(), "lỗi không mong đợi": unexpected(r), "xin đơn": len(r.client.claims)}
        show("ví bị giữ ngay SAU khi nhận đơn", obs)
        ok(j["status"] == "done" and len(g.purchases) == 1 and r.running() and not unexpected(r), "ví bị giữ ngay sau khi nhận đơn → đơn vẫn làm xong đúng một lần "
           "(dùng số đã đọc trước khi nhận), luồng không chết", obs)
        off(r)

        # ---------- SỔ ĐƠN: đầu vòng ----------
        def owed(r, ref):
            """Đơn ĐÃ mua xong mà kết quả chưa gửi được (app tắt đúng lúc đó)."""
            h = order(ref)
            jb = Gateway(shop.url, shop.key).claim(r.name, POOL)["job"]
            gwx = Gateway(shop.url, shop.key)
            gwx.progress(jb["id"], "purchasing", "x", run=jb.get("run"))
            gwx.upload_image(jb["id"], 1, "bill", b"\xff\xd8\xff\xe0" + b"0" * 64 + b"\xff\xd9", run=jb.get("run"))
            r.journal.set(r.name, job=jb["id"], ref=ref, run=jb.get("run"), phase="claimed")
            r.journal.mark_purchasing(r.name, job=jb["id"])
            r.journal.set(r.name, phase="finished", delivered=False, outcome=jobflow.Outcome(
                "done", "Nạp đủ 1 gói", [{"code": "coin_1050", "qty_done": 1, "status": "done", "message": ""}]).to_dict())
            return h, jb["id"]
        g, r = machine("so-dau")
        h, jid = owed(r, "T-050so-dau")
        with fail_read(r.journal.state_file) as fj:
            ok(r.start() is False and not r.running(), "sổ đơn đang bị giữ lúc bấm Chạy → chưa chạy (không biết máy có đang giữ đơn khách không)")
            late_fault(r, fj)
            r.start()
            wait_until(lambda: fj.hits, 15)
            time.sleep(1.2)
            obs = {"xin đơn": len(r.client.claims), "đơn": shop.job(h)["status"], "đã gửi": list(r.client.results), "còn chạy": r.running(), "giữ": r.runner.hold_reason(r.name),
                   "chạm máy": len(g.keylog), "lỗi không mong đợi": unexpected(r)}
        with open(r.journal.state_file, encoding="utf-8") as f:
            still = json.load(f)[r.name]
        show("sổ đơn bị giữ ở đầu vòng, còn kết quả «done» chưa gửi", obs)
        ok(not obs["xin đơn"] and not obs["đã gửi"] and obs["còn chạy"] and not g.keylog and still["touched"] == [str(jid)] and still["phase"] == "finished",
           "sổ đơn bị giữ ở đầu vòng → không xin đơn, không gửi gì, sổ (kết quả chưa gửi + dấu «đã chạm bước mua») còn nguyên", (obs, still))
        j = shop.wait_job(h, ends, 10)
        ok(j["status"] == "done" and not g.purchases, "…đọc lại được → gửi ĐÚNG kết quả «hoàn tất» cũ (không thành «đối soát»), không mua lại", (j["status"], j["message"], g.purchases))
        off(r)

        g, r = machine("so-treo", script={"nav": [{"type": "tap_text", "text": "Cửa hàng"}]})
        h = order("T-050so-treo")
        jb = Gateway(shop.url, shop.key).claim(r.name, POOL)["job"]
        r.journal.set(r.name, job=jb["id"], ref="T-050so-treo", run=jb.get("run"), phase="holding", hold={"job": jb["id"], "step": "x", "steps": ["x"], "state": "waiting"})
        r.client.claims.clear()
        with fail_read(r.journal.state_file) as fj:
            ok(r.start() is False and not r.running(), "sổ đơn đang bị giữ lúc bấm Chạy → chưa chạy (không biết máy có đang giữ đơn khách không)")
            late_fault(r, fj)
            r.start()
            wait_until(lambda: fj.hits, 15)
            time.sleep(1.2)
            obs = {"xin đơn": len(r.client.claims), "hỏi web": r.client.asked, "chạm máy": len(g.keylog) + g.clicks, "app": g.launches if hasattr(g, "launches") else None,
                   "còn chạy": r.running(), "trạng thái": r.status().get("status"), "đơn": shop.job(h)["status"]}
        show("sổ đơn bị giữ khi máy đang TREO đơn", obs)
        ok(not obs["xin đơn"] and not obs["chạm máy"] and obs["còn chạy"], "sổ đơn bị giữ khi máy đang giữ đơn TREO → không xin đơn, không đăng xuất, không chạm máy", obs)
        ok(wait_until(lambda: r.client.asked > 0, 8), "…đọc lại được → nhận ra đơn treo, hỏi web trạng thái TRƯỚC khi xin đơn")
        off(r)

        # sổ hỏng: giao diện hỏi trước, máy nhận đơn đầu tiên gặp nó dừng giữ, máy khác dùng chung sổ chạy tiếp
        g, r = machine("so-hong")
        g2, r2 = machine("so-hong2")
        r2.runner = r.runner
        r2.journal = r.journal
        r.runner._session = lambda n: r.nav if n == r.name else r2.nav
        r.journal.set(r.name, job="7049", ref="T-cu", run=1, phase="claimed")
        r.journal.mark_purchasing(r.name, job="7049")
        cut = open(r.journal.state_file, "rb").read()[:-9]
        with open(r.journal.state_file, "wb") as f:
            f.write(cut)
        asked = [r.runner.status() is not None, r.runner.hold_reason(r.name), r.runner.customers() is not None]
        r.start()
        stopped = fin(r) if not r.client.claims else False
        time.sleep(0.5)
        olds = [n for n in os.listdir(r.jdir) if ".corrupt-" in n]
        obs = {"dừng": stopped, "giữ": r.runner.hold_reason(r.name), "xin đơn": len(r.client.claims), "tệp cất": olds, "chạm máy": len(g.keylog), "báo": [a[0] for a in r.alerts],
               "job cũ đã chạm": r.journal.touched_job("7049"), "lỗi không mong đợi": unexpected(r)}
        show("sổ đơn hỏng ở đầu vòng (giao diện đã hỏi trước)", obs)
        ok(stopped and obs["giữ"] and not obs["xin đơn"] and len(olds) == 1 and open(os.path.join(r.jdir, olds[0]), "rb").read() == cut and not g.keylog and "review" in obs["báo"]
           and obs["job cũ đã chạm"] and not obs["lỗi không mong đợi"], "sổ đơn hỏng → máy gặp nó đầu tiên DỪNG GIỮ chờ đối soát, tệp hỏng cất nguyên byte, báo admin, "
           "không xin đơn — kể cả khi giao diện đã hỏi sổ trước đó", obs)
        h = order("T-050so-hong2")
        r2.start()
        j = shop.wait_job(h, ends, 20)
        ok(j["status"] == "done" and len(g2.purchases) == 1 and j["device"] == r2.name, "…máy khác dùng chung sổ chạy tiếp với sổ mới", (j["status"], j["device"], r2.runner.status().get(r2.name)))
        r.runner.stop_machine(r2.name, True)
        wait_until(lambda: not r.runner.is_running(r2.name), 10)
        h = order("T-050so-hong")
        r.start()
        j = shop.wait_job(h, ends, 20)
        ok(j["status"] == "done" and len(g.purchases) == 1, "…«Chạy lại» máy đã dừng giữ → nhận đơn bình thường với sổ mới", (j["status"], r.status()))
        off(r)

        # ---------- SỔ ĐƠN: giữa đơn ----------
        g, r = machine("so-nhan")
        h = order("T-050so-nhan")
        with fail_read(r.journal.state_file, 0) as fj:
            r.client.after = lambda: setattr(fj, "left", None)
            r.start()
            stopped = fin(r)
            obs = {"dừng": stopped, "giữ": (r.runner.workers.get(r.name) or {}).get("hold"), "mua": len(g.purchases), "đăng nhập": "a@test.vn" in g.keylog, "đã gửi": list(r.client.results),
                   "đơn": shop.job(h)["status"], "lỗi không mong đợi": unexpected(r)}
        show("sổ đơn bị giữ ngay sau khi web giao đơn", obs)
        ok(stopped and obs["giữ"] and not g.purchases and not obs["đăng nhập"] and not r.client.results and not unexpected(r) and "api_state.json" in obs["giữ"],
           "sổ đơn bị giữ ngay sau khi web giao đơn → không chạy bước nào, không báo gì, máy dừng giữ nêu tên tệp sổ", obs)
        r.start()
        j = shop.wait_job(h, ends, 20)
        ok(j["status"] == "done" and len(g.purchases) == 1, "…«Chạy lại» → nhận lại đúng đơn đó, mua đúng một lần", (j["status"], j["message"], g.purchases))
        off(r)

        # không ghi được mốc «đang mua» ngay trước cú bấm mua → KHÔNG bấm mua (kịch bản mốc sớm: ghi trước bước mua đầu tiên)
        def bad_mark(r, fr, upto=0):
            """Từ lần gọi mark_purchasing thứ `upto`+1: thay tệp sổ bị từ chối suốt lần gọi đó."""
            calls, real = [], r.journal.mark_purchasing

            def mark(*a, **k):
                calls.append(k.get("job"))
                if len(calls) <= upto:
                    return real(*a, **k)
                fr.left = None
                try:
                    return real(*a, **k)
                finally:
                    fr.left = 0
            r.journal.mark_purchasing = mark
            return calls
        lazy = {"purchase": [{"type": "tap_text", "text": "{{package.ocr_text}}"}, {"type": "wait_text", "text": "Xác nhận mua", "timeout": 3},
                             {"type": "tap_text", "text": "Mua ngay", "money": True}]}
        for tag, script, said in (("moc", None, "mốc ở bước mua đầu tiên"), ("moc-tien", lazy, "kịch bản khai mốc tiền (`money`)")):
            g, r = machine(tag, script=script)
            h = order("T-050" + tag)
            with fail_replace(r.journal.state_file, 0) as fr:
                calls = bad_mark(r, fr)
                r.start()
                j = shop.wait_job(h, ends, 20)
            obs = {"đơn": j["status"], "lời": j["message"], "gọi mốc": len(calls), "mua": len(g.purchases), "bị từ chối": fr.hits, "đã chạm": r.journal.touched_job(shop.job_id(h))}
            show("không ghi được mốc «đang mua», đơn 1 gói, " + said, obs)
            ok(j["status"] in ("failed", "review") and not g.purchases and len(calls) == 1, "không ghi được mốc «đang mua» (%s) → KHÔNG bấm mua" % said, obs)
            ok(fr.hits >= 20, "…đã thử lại đủ lượt trước khi bỏ", fr.hits)
            off(r)
        g, r = machine("moc-thoang")
        h = order("T-050moc-thoang")
        with fail_replace(r.journal.state_file, 0) as fr:
            real_mark = r.journal.mark_purchasing

            def flick(*a, **k):
                fr.left = 5
                return real_mark(*a, **k)
            r.journal.mark_purchasing = flick
            r.start()
            j = shop.wait_job(h, ends, 20)
        ok(j["status"] == "done" and len(g.purchases) == 1, "sổ chỉ bị giữ thoáng qua lúc ghi mốc → thử lại, mua đúng một lần (trước đây: đơn hỏng oan)", (j["status"], j["message"], fr.hits))
        off(r)

        # đơn nhiều gói, ĐÃ mua ≥ 1 gói: không bao giờ kết thúc «failed»
        two = [{"code": "coin_1050", "qty": 1}, {"code": "starter", "qty": 1}]
        g, r = machine("hai-goi")
        h = order("T-050hai-goi", two)
        with fail_replace(r.journal.state_file, 0) as fr:
            calls = bad_mark(r, fr, upto=1)
            r.start()
            j = shop.wait_job(h, ends, 30)
        ok(j["status"] == "review" and len(g.purchases) == 1 and "đã mua 1/2 gói" in r.text() and not unexpected(r), "đơn 2 gói: mua xong gói 1 mà không ghi được điều đó vào sổ → không mua gói 2, ĐỐI SOÁT, nhật ký nói đã mua mấy gói",
           (j["status"], g.purchases, j["message"], unexpected(r)))
        off(r)
        g, r = machine("hai-goi-du")
        real_mark, calls = r.journal.mark_purchasing, []
        r.journal.mark_purchasing = lambda *a, **k: (calls.append((k.get("proof") or {}).get("bought")), real_mark(*a, **k))[1]
        h = order("T-050hai-goi-du", two)
        r.start()
        j = shop.wait_job(h, ends, 30)
        ok(j["status"] == "done" and len(g.purchases) == 2 and calls == [None, 1, 2], "đơn 2 gói: mốc «đang mua» ghi MỘT lần (trước gói đầu), rồi mỗi gói mua xong ghi thêm một lần số gói đã mua", (j["status"], calls, g.purchases))
        off(r)
        g, r = machine("hai-goi-moc")
        h = order("T-050hai-goi-moc", two)
        real_buy = jobflow.JobFlow._buy_one

        def forget_mark(self, *a, **k):                          # giả định xấu nhất: gói 2 phải ghi mốc lại — và lần đó hỏng
            out = real_buy(self, *a, **k)
            self._marked = False
            return out
        with fail_replace(r.journal.state_file, 0) as fr:
            calls = bad_mark(r, fr, upto=1)
            jobflow.JobFlow._buy_one = forget_mark
            try:
                r.start()
                j = shop.wait_job(h, ends, 30)
            finally:
                jobflow.JobFlow._buy_one = real_buy
        obs = {"đơn": j["status"], "lời": j["message"], "mua": len(g.purchases), "hoàn tiền": shop.refunded(h), "gọi mốc": len(calls), "đã chạm": r.journal.touched_job(shop.job_id(h))}
        show("đã mua 1/2 gói rồi không ghi được mốc", obs)
        ok(j["status"] == "review" and len(g.purchases) == 1 and not obs["hoàn tiền"] and obs["đã chạm"] is True,
           "đã mua 1/2 gói rồi không ghi được mốc của gói 2 → ĐỐI SOÁT, không «failed», không hoàn nguyên đơn, không bấm mua thêm; dấu «đã chạm» còn", obs)
        off(r)
        g, r = machine("hai-goi-web")
        h = order("T-050hai-goi-web", two)
        real_prog, n_buy = jobflow.JobFlow._progress, []

        def prog(self, stage, *a, **k):
            if stage == "purchasing":
                n_buy.append(1)
                if len(n_buy) == 2:
                    raise GatewayError(503, "server_error", "lỗi (giả)")
            return real_prog(self, stage, *a, **k)
        jobflow.JobFlow._progress = prog
        try:
            r.start()
            j = shop.wait_job(h, ends, 30)
        finally:
            jobflow.JobFlow._progress = real_prog
        ok(j["status"] == "review" and len(g.purchases) == 1 and not shop.refunded(h), "…web lỗi lúc báo «đang mua» gói 2 → cũng ĐỐI SOÁT, không «failed»", (j["status"], j["message"], g.purchases))
        off(r)

        # đã mua xong mà không ghi được kết quả
        def bad_set(r, fr, when, name="set"):
            real = getattr(r.journal, name)

            def set_(*a, **f):
                if not when(f):
                    return real(*a, **f)
                fr.left = None
                try:
                    return real(*a, **f)
                finally:
                    fr.left = 0
            setattr(r.journal, name, set_)
            return real
        g, r = machine("sau-mua")
        h = order("T-050sau-mua")
        with fail_replace(r.journal.state_file, 0) as fr:
            real_set = bad_set(r, fr, lambda f: f.get("phase") == "finished")
            r.start()
            stopped = fin(r)
            r.journal.set = real_set
        rec = r.journal.get(r.name) or {}
        obs = {"dừng": stopped, "giữ": bool(r.runner.hold_reason(r.name)), "mua": len(g.purchases), "sổ": rec.get("phase"), "đã chạm": r.journal.touched_job(shop.job_id(h)), "đã gửi": list(r.client.results)}
        show("không ghi được kết quả sau khi mua", obs)
        ok(stopped and obs["giữ"] and len(g.purchases) == 1 and rec.get("phase") == "purchasing" and obs["đã chạm"] is True and not r.client.results,
           "mua xong mà không ghi được sổ → không gửi, máy dừng giữ, sổ vẫn «đang mua» + dấu «đã chạm»", obs)
        r.start()
        j = shop.wait_job(h, ends, 20)
        ok(j["status"] == "review" and len(g.purchases) == 1 and fin(r), "…«Chạy lại» → ĐỐI SOÁT, không mua lại", (j["status"], g.purchases))
        off(r)

        # kết quả đã gửi mà không ghi được «đã gửi»
        g, r = machine("co-gui")
        h = order("T-050co-gui")
        with fail_replace(r.journal.state_file, 0) as fr:
            real_set = bad_set(r, fr, lambda f: f == {"delivered": True}, "set_same")
            r.start()
            j = shop.wait_job(h, ends, 20)
            h2 = order("T-050co-gui2")
            time.sleep(1.5)
            obs = {"đơn": j["status"], "còn chạy": r.running(), "mua": len(g.purchases), "đơn sau": shop.job(h2)["status"], "gửi": list(r.client.results), "lỗi không mong đợi": unexpected(r)}
            r.journal.set_same = real_set
        show("không ghi được «đã gửi kết quả»", obs)
        ok(j["status"] == "done" and obs["còn chạy"] and len(g.purchases) <= 1 and obs["đơn sau"] == "queued" and not unexpected(r) and set(obs["gửi"]) == {"done"},
           "đã gửi kết quả mà không ghi được sổ → luồng không chết, KHÔNG xin đơn mới khi sổ chưa ghi được, chỉ gửi lại đúng kết quả đó", obs)
        j2 = shop.wait_job(h2, ends, 20)
        ok(j2["status"] == "done" and len(g.purchases) == 2 and (shop.job(h)["status"] == "done"), "…ghi lại được → nhận đơn sau như thường", (j2["status"], g.purchases))
        off(r)

        # đơn treo kết thúc trên web mà không ghi được sổ → dừng giữ, không quên đơn treo
        g, r = machine("treo-het")
        h = order("T-050treo-het")
        jb = Gateway(shop.url, shop.key).claim(r.name, POOL)["job"]
        r.journal.set(r.name, job=jb["id"], ref="T-050treo-het", run=jb.get("run"), phase="holding", hold={"job": jb["id"], "step": "x", "steps": ["x"], "state": "waiting"})
        Gateway(shop.url, shop.key).result(jb["id"], "failed", "xong", [], run=jb.get("run"))
        h2 = order("T-050treo-het2")
        g.user = "a@test.vn"; g.screen = "main"
        with fail_replace(r.journal.state_file, 0) as fr:
            real_set = bad_set(r, fr, lambda f: f.get("phase") == "finished")
            r.start()
            stopped = fin(r)
            r.journal.set = real_set
        obs = {"dừng": stopped, "giữ": r.runner.hold_reason(r.name), "sổ": (r.journal.get(r.name) or {}).get("phase"), "xin đơn": len(r.client.claims), "đơn sau": shop.job(h2)["status"],
               "lỗi không mong đợi": unexpected(r)}
        show("đơn treo kết thúc trên web, không ghi được sổ", obs)
        ok(stopped and obs["giữ"] and obs["sổ"] == "holding" and not r.client.claims and shop.job(h2)["status"] == "queued" and not unexpected(r),
           "đơn treo đã kết thúc trên web mà không ghi được sổ → máy dừng giữ, sổ vẫn nhớ đơn treo, không xin đơn mới", obs)
        off(r)

        # máy đang giữ đơn TREO mà web giao đơn MỚI: không ghi được sổ ở lúc nào thì cũng dừng giữ, đơn mới chưa bị đụng, không báo gì
        for tag, what in (("moi-a", "quên đơn treo cũ"), ("moi-b", "trả lại đơn mới (chưa đăng xuất được)")):
            g, r = machine(tag)
            r.journal.set(r.name, job="990099", ref="T-cu", run=1, phase="holding", hold={"job": "990099", "step": "x", "steps": ["x"], "state": "waiting"})
            r.runner._held_check = lambda *a, **k: "claim"           # (đơn treo kết thúc trên web đúng giữa lúc hỏi và lúc xin đơn)
            if tag == "moi-b":
                r.runner._held_gone = lambda *a, **k: True
                r.runner._finish = lambda *a, **k: False
            h = order("T-050" + tag)
            with fail_replace(r.journal.state_file, 0) as fr:
                bad_set(r, fr, lambda f: f.get("phase") == "finished")
                r.start()
                stopped = fin(r)
            obs = {"dừng": stopped, "giữ": r.runner.hold_reason(r.name), "mua": len(g.purchases), "đăng nhập": "a@test.vn" in g.keylog, "đã gửi": list(r.client.results),
                   "đơn mới": shop.job(h)["status"], "sổ": (r.journal.get(r.name) or {}).get("job"), "lỗi không mong đợi": unexpected(r)}
            show("web giao đơn mới khi máy còn đơn treo, không ghi được sổ lúc " + what, obs)
            ok(stopped and obs["giữ"] and not g.purchases and not obs["đăng nhập"] and not obs["đã gửi"] and obs["đơn mới"] == "claimed" and obs["sổ"] == "990099"
               and not unexpected(r), "web giao đơn mới khi máy còn đơn treo, không ghi được sổ lúc %s → dừng giữ, đơn mới chưa bị đụng, sổ còn đơn treo" % what, obs)
            off(r)

        # ---------- BỘ NHỚ PHIÊN GAME (không phải tiền): bị giữ suốt / hỏng → đăng nhập như thường, đơn vẫn đúng ----------
        shop.add_game("game-phien", "Game nhớ phiên", [x for x in RULES if x["when"] != "login_success"] + [{"when": "login_success", "value": "Trang chủ|Data Transferred"}],
                      OTP_CFG, packages=[COIN])
        T = lambda text, **k: dict({"type": "wait_text", "text": text, "timeout": 3}, **k)
        tap = lambda text: {"type": "tap_text", "text": text}
        phien = {"login": [{"type": "launch", "app": "efootball"}, T("Nhấn để bắt đầu"), tap("Data Transfer"), T("Konami ID"), tap("Đăng nhập"), {"type": "type", "text": "{{username}}"},
                           {"type": "key", "name": "tab"}, {"type": "type", "text": "{{password}}"}, {"type": "key", "name": "enter"}],
                 "nav": [{"type": "tap_if", "text": "To Title Screen", "timeout": 1}, T("Nhấn để bắt đầu"), tap("Nhấn để bắt đầu"), tap("Cửa hàng")],
                 "finish": [dict(tap("Đóng"), optional=True), {"type": "home"}]}
        for tag, how in (("phien-giu", "bị giữ suốt"), ("phien-hong", "hỏng")):
            g = FakeGame(accounts(), transfer=True, transferred=True, uids={"a@test.vn": "QWER-111-222-333"})
            r = rig(g, name="tep-" + tag, gateway_cls=Spy, pool="game-phien", local_steps=phien)
            r.nav.e.udid = "FAKE-UDID-50"
            r.script["orders"]["reuse_login"] = True
            if how == "hỏng":
                with open(wal("game_sessions.json"), "wb") as f:
                    f.write(b'{"salt": "cut')
            with fail_read(wal("game_sessions.json"), None if how == "bị giữ suốt" else 0):
                r.start()
                h = shop.create_order("T-050" + tag, "a@test.vn", "PassA#1", one, pool="game-phien")
                j = shop.wait_job(h, ends, 30)
            obs = {"đơn": j["status"], "lời": j["message"], "mua": len(g.purchases), "số lần đăng nhập": g.keylog.count("a@test.vn"), "lỗi không mong đợi": unexpected(r)}
            show("game_sessions.json %s" % how, obs)
            ok(j["status"] == "done" and len(g.purchases) == 1 and obs["số lần đăng nhập"] == 1 and not unexpected(r),
               "tệp nhớ phiên game %s (kịch bản bật «dùng lại phiên») → đăng nhập bình thường, mua đúng một lần" % how, obs)
            off(r)

        # không mở được máy vì bảng gán iPhone không đọc được → dừng, không nhận đơn
        g, r = machine("mo-may")
        h = order("T-050mo-may")

        def no_devices(n):
            raise store.DataBusy("Không đọc được tệp devices.json (giả)") if hasattr(store, "DataBusy") else OSError("giả")
        r.runner._session = no_devices
        r.start()
        ok(fin(r) and not r.client.claims and shop.job(h)["status"] == "queued" and not r.runner.hold_reason(r.name) and "devices.json" in r.status().get("status", ""),
           "không đọc được bảng gán iPhone lúc mở máy → dừng (nêu tệp), không xin đơn", r.status().get("status"))
        off(r)

        # ---------- NHÓM ----------
        for how, times in (("lúc chép bước đời cũ", None),):
            g, r = machine("nhom")
            r.script = order_script(POOL)
            r.script["orders"]["gw_steps_copied"] = False
            store.save_group(dict(r.group, scripts=[json.loads(json.dumps(r.script))]))
            before = open(wal("groups.json"), "rb").read()
            h = order("T-050nhom")
            with fail_read(wal("groups.json"), times) as fg:
                r.start()
                wait_until(lambda: fg.hits, 15)
                time.sleep(1.0)
                obs = {"xin đơn": len(r.client.claims), "còn chạy": r.running(), "trạng thái": r.status().get("status"), "lỗi không mong đợi": unexpected(r)}
            obs["nguyên byte"] = open(wal("groups.json"), "rb").read() == before
            show("groups.json bị giữ " + how, obs)
            ok(not obs["xin đơn"] and obs["còn chạy"] and obs["nguyên byte"], "không đọc được nhóm %s → chưa nhận đơn (không chạy bằng bước có thể thiếu / cũ), không ghi gì" % how, obs)
            j = shop.wait_job(h, ends, 20)
            ok(j["status"] == "done" and len(g.purchases) == 1, "…đọc lại được → nhận đơn", (j["status"], j["message"]))
            off(r)

        # ---------- gọi thẳng từng hàm ----------
        class Lang:
            udid = "udid-gia"
            language = staticmethod(lambda: "en-US")
        nav_l = type("N", (), {"e": Lang()})()
        store.save_settings({"lang_pending": {"udid-gia": {"boot": None, "at": time.time(), "shown": "vi"}}})
        rl = Runner(lambda n: None)
        with fail_read(wal("settings.json")):
            got = rl._ensure_lang(nav_l, lambda *a: None, lambda *a: None)
        show("settings.json bị giữ khi xét ngôn ngữ iPhone", got)
        ok(got[0] == "unread" and "settings.json" in got[1], "không đọc được dấu «chưa khởi động lại iPhone» → «chưa biết ngôn ngữ» (thử lại), không coi là đã English", got)

        jd = tempfile.mkdtemp(prefix="journal-50-")
        jr = Journal(jd)
        jr.set("may", job="9", ref="R9", run=1, phase="claimed")
        rr = Runner(lambda n: None, journal=jr)
        w = {"hold_mem": None}
        with open(jr.state_file, "wb") as f:
            f.write(b'{"may": {"job"')
        why = rr._save_hold("may", w, "9", "R9", 1, {"job": "9", "step": "x"})
        ok(why == "" and jr.get("may")["phase"] == "holding" and len([n for n in os.listdir(jd) if ".corrupt-" in n]) == 1,
           "ghi đơn treo đúng lúc sổ hỏng → cất sổ hỏng, ghi được đơn treo vào sổ mới (không chỉ nằm trong bộ nhớ)", (why, os.listdir(jd)))
        # đơn treo trong bộ nhớ + sổ bị giữ lúc nhận lại đơn → vẫn vào vòng chờ lệnh, không chạy lại từ đầu
        real_run, resumed_with = jobflow.JobFlow.run, []
        jobflow.JobFlow.run = lambda self: resumed_with.append(self) or jobflow.Outcome(None, "treo", held="x", session="in")
        try:
            with fail_read(jr.state_file):
                w = {"stop": threading.Event(), "hold_mem": {"job": "9", "ref": "R9", "run": 1, "step": "x", "steps": ["x"]}}
                out = rr._do_job("may", w, None, None, {"id": "9", "ref": "R9", "run": 1, "status": "running", "items": []}, True, {}, {}, {}, threading.Event(),
                                 lambda *a: None, lambda *a: None)
        finally:
            jobflow.JobFlow.run = real_run
        ok(out.held == "x" and len(resumed_with) == 1, "sổ bị giữ lúc nhận lại đơn đang TREO mà bộ nhớ còn → vào thẳng vòng chờ lệnh, không làm lại từ đầu", out.to_dict())
        shutil.rmtree(jd, ignore_errors=True)

        # lượt đơn kết thúc vì sổ không ghi được khi đang có đơn treo trong bộ nhớ → không quên đơn treo
        g, r = machine("nho-treo")
        h = order("T-050nho-treo")

        def fake_handle(name, w, *a, **k):
            w["hold_mem"] = {"job": "9", "ref": "R9", "run": 1}
            return jobflow.Outcome(None, "không ghi được sổ (giả)", halt=True, unlogged=True)
        r.runner._handle_job = fake_handle
        r.start()
        fin(r)
        ok((r.runner.workers[r.name].get("hold_mem") or {}).get("job") == "9" and r.runner.hold_reason(r.name), "lượt đơn kết thúc vì sổ không ghi được → KHÔNG xoá đơn treo trong bộ nhớ",
           r.runner.workers[r.name].get("hold_mem"))
        off(r)

        # kiểm game đã đăng xuất mà không đọc được sổ → chiều thận trọng (không tự bấm luật luôn bật)
        g, r = machine("dang-xuat")
        real_get, seen_rules, n_get = r.journal.get, [], []

        def get2(name):
            n_get.append(1)
            if len(n_get) == 2:                         # đầu vòng đọc được, lần đọc ở bước kiểm đăng xuất thì không
                raise PermissionError(13, "giả")
            return real_get(name)
        real_elo = r.runner._ensure_logged_out
        r.runner._ensure_logged_out = lambda *a, **k: seen_rules.append(k.get("allow_rules")) or real_elo(*a, **k)
        r.journal.get = get2
        r.start()
        wait_until(lambda: r.client.claims, 10)
        ok(seen_rules[:1] == [False], "không đọc được sổ lúc kiểm game đã đăng xuất → không tự bấm «luật luôn bật» (coi như có thể còn đơn dở)", (seen_rules, len(n_get)))
        off(r)
    finally:
        shutil.rmtree(store.DATA_DIR, ignore_errors=True)
        store.DATA_DIR = real_data
        if real_wait is not None:
            store.BUSY_WAIT = real_wait
        elif hasattr(store, "BUSY_WAIT"):
            del store.BUSY_WAIT
