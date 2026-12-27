#!/usr/bin/env python3
"""
Kiểm TẦNG ĐỌC / GHI TỆP DỮ LIỆU (store / wallets / jobflow.Journal / gamesessions / catalog) và các lệnh của app dùng nó:

    PYTHONUTF8=1 .venv/Scripts/python app/tests/test_dataio.py            (thêm --nhanh: bỏ phần dồn dập)
    … app/tests/test_dataio.py --quan-sat                                  chỉ IN hành vi quan sát được (không chấm) — dùng để so hai bản mã

Bất biến: một lần đọc hỏng không bao giờ thành «rỗng»; không ghi gì sau một lần đọc hỏng; «chưa có tệp» chỉ là đúng lỗi không-tìm-thấy; ghi bị
từ chối chia sẻ thì thử lại, hết lượt thì ném và không để sót tệp .tmp. Chỉ dùng thư mục tạm; không mở cửa sổ, không đụng thiết bị, không mạng ngoài.
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
os.environ["IPF_NO_TELEGRAM"] = "1"
import store
store.DATA_DIR = TMP0 = tempfile.mkdtemp(prefix="dataio-")          # TRƯỚC khi nạp gui / control (chúng chốt đường dẫn lúc nạp)
store.DEFAULTS_DIR = os.path.join(TMP0, "khong-co")                 # không gieo nhóm mặc định của bản phát hành
if "webview" not in sys.modules:
    sys.modules["webview"] = types.SimpleNamespace(create_window=lambda *a, **k: None, start=lambda *a, **k: None)
import catalog, cli, gamesessions, jobflow, notify, presence, wallets
import control, gui
from gateway import GatewayError
from io_faults import WINDOWS, fail_read, fail_replace, hold_file

LOOK = "--quan-sat" in sys.argv[1:]
QUICK = "--nhanh" in sys.argv[1:]
PASS = FAIL = 0
G, D, S, C, GS, W, L, J = ("groups.json", "devices.json", "settings.json", "catalog.json", "game_sessions.json", "wallets.json", "wallet-ledger.jsonl",
                           "api_state.json")
BAD = b'[{"id": "a", "cut'                                          # tệp ghi dở


def spoil(name):
    """Làm hỏng tệp `name`; trả nội dung hỏng. Sổ ví: một dòng hỏng Ở GIỮA (dòng cuối ghi dở là chuyện khác — xem test_wallets)."""
    data = BAD + b"\n" + raw(L) if name == L else BAD
    put(name, data)
    return data



UID = "ABCD-123-456-789"


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def fast(on=True):
    """Lượt thử lại ngắn: bài thử không phải chờ 1 giây ở mỗi ca (số lần thử giữ nguyên)."""
    store.BUSY_WAIT = 0.001 if on else 0.05
    getattr(store, "_BUSY", {}).clear()


def fresh():
    store.DATA_DIR = tempfile.mkdtemp(prefix="d-", dir=TMP0)
    fast()
    return store.DATA_DIR


def p(name):
    return os.path.join(store.DATA_DIR, name)


def raw(name):
    try:
        with open(p(name), "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def put(name, data):
    with open(p(name), "wb") as f:
        f.write(data)


def load(name):
    return json.loads(raw(name).decode("utf-8-sig"))


def tmps():
    return [n for n in os.listdir(store.DATA_DIR) if n.endswith(".tmp")]


def snap():
    """Mọi tệp dữ liệu (nguyên byte) — trừ tệp khoá."""
    return {n: raw(n) for n in os.listdir(store.DATA_DIR) if os.path.isfile(p(n)) and not n.endswith(".lock")}


def call(fn):
    """(loại, kết quả): "ném:<lớp>" / "trả"."""
    try:
        return "trả", fn()
    except Exception as e:
        return "ném:" + type(e).__name__, str(e)


def refused(got):
    """Lệnh đã báo lỗi rõ: ném lỗi, hoặc trả ok False kèm lời."""
    kind, r = got
    return kind != "trả" or (isinstance(r, dict) and r.get("ok") is False and bool(r.get("error") or r.get("msg") or r.get("errors")))


# ====================== dữ liệu mẫu ======================
ORDERS = {"id": "s1", "name": "Nạp", "mode": "orders", "steps": [], "loops": 1,
          "orders": {"pool": "game-x", "gw_steps_copied": True, "steps": {"purchase": [{"type": "home"}]}}}


def seed():
    fresh()
    for i in "abc":
        store.save_group({"id": i, "name": "Nhóm " + i, "devices": ["iPhoneFarm-01"],
                          "scripts": [json.loads(json.dumps(ORDERS)), {"id": "s2", "name": "Lặp", "mode": "once", "steps": [{"type": "home"}]}]})
    d = load(G)
    d[0]["scripts"][0]["orders"]["gw_steps_copied"] = False
    d[0]["scripts"][0]["orders"]["steps"]["purchase"] = []
    store._write(p(G), d)
    for k in (1, 2, 3):
        store.upsert_device("iPhoneFarm-0%d" % k, "udid-%d" % k, "Máy %d" % k)
    store.save_settings({"gateway_url": "http://127.0.0.1:9", "gateway_key": "khoa-gia-lap", "telegram_token": "12345:" + "A" * 24, "telegram_chat": "123456",
                         "ai_providers": {"anthropic": {"key": "sk-gia-lap-0123456789-abcdef"}}, "ai_enabled": False})
    wallets.save("iPhoneFarm-01", "a@example.com", "JPY", password="mk-gia")
    wallets.topup("iPhoneFarm-01", "1000")
    catalog.save("iPhoneFarm-01", {"ok": True, "device": "iPhoneFarm-01", "at": 1000.0, "packages": {"c": {"count": 1}}, "sent": False})
    acct = gamesessions.account_key("game-x", "khach@example.com")
    gamesessions.remember("iPhoneFarm-01", acct, UID, "game-x", "udid-1")
    j = jobflow.Journal(store.DATA_DIR)
    j.set("iPhoneFarm-01", job="7", ref="R7", run=1, phase="claimed")
    j.mark_purchasing("iPhoneFarm-01")
    return acct


ids = lambda: sorted(g["id"] for g in load(G))
devs = lambda: sorted(d["name"] for d in load(D))
N1, N2, N3 = "iPhoneFarm-01", "iPhoneFarm-02", "iPhoneFarm-03"


def rmw_rows():
    """(tên, tệp, việc, dữ liệu phải còn đúng sau khi đọc hỏng MỘT lần)."""
    jr = lambda: jobflow.Journal(store.DATA_DIR)
    acct = lambda: gamesessions.account_key("game-x", "khach@example.com")
    sess = lambda: "devices" in load(GS) and N1 in load(GS)["devices"]
    return [
        ("store.save_group", G, lambda: store.save_group({"id": "a", "name": "mới"}), lambda: ids() == ["a", "b", "c"]),
        ("store.delete_group", G, lambda: store.delete_group("a"), lambda: ids() == ["b", "c"]),
        ("store.adopt_gateway_steps", G, lambda: store.adopt_gateway_steps("a", "s1", {"purchase": [{"type": "home"}]}),
         lambda: ids() == ["a", "b", "c"] and load(G)[0]["scripts"][0]["orders"]["gw_steps_copied"] is True),
        ("store.add_device_to_group", G, lambda: store.add_device_to_group(N2, "b"), lambda: ids() == ["a", "b", "c"] and N2 in load(G)[1]["devices"]),
        ("store.remove_device_from_group", G, lambda: store.remove_device_from_group(N1, "b"), lambda: ids() == ["a", "b", "c"] and load(G)[1]["devices"] == []),
        ("store.rename_in_groups", G, lambda: store.rename_in_groups(N1, "iPhoneFarm-09"), lambda: all(g["devices"] == ["iPhoneFarm-09"] for g in load(G))),
        ("store.upsert_device", D, lambda: store.upsert_device(N1, "udid-9"), lambda: devs() == [N1, N2, N3]),
        ("store.set_device_flag", D, lambda: store.set_device_flag(N1, "pointer_ring", "green"),
         lambda: devs() == [N1, N2, N3] and store.device_flag(N1, "pointer_ring") == "green"),
        ("store.delete_device", D, lambda: store.delete_device(N3), lambda: devs() == [N1, N2]),
        ("store.rename_device", D, lambda: store.rename_device(N3, "iPhoneFarm-09"), lambda: devs() == [N1, N2, "iPhoneFarm-09"]),
        ("store.save_settings", S, lambda: store.save_settings({"x": 1}), lambda: load(S).get("gateway_key") and load(S)["x"] == 1),
        ("store.update_settings", S, lambda: store.update_settings(lambda s: s.update(x=1)), lambda: load(S).get("gateway_key") and load(S)["x"] == 1),
        ("catalog.save", C, lambda: catalog.save(N2, {"ok": True}), lambda: sorted(load(C)) == [N1, N2]),
        ("catalog.mark_sent", C, lambda: catalog.mark_sent([{"device": N1, "checked_at": "1970-01-01T00:16:40Z"}]), lambda: load(C)[N1]["sent"] is True),
        ("gamesessions.account_key", GS, acct, sess),
        ("gamesessions.remember", GS, lambda: gamesessions.remember(N2, "b" * 64, "ABCD-999-999-999", "game-x", "udid-2"),
         lambda: sorted(load(GS)["devices"]) == [N1, N2]),
        ("gamesessions.forget", GS, lambda: gamesessions.forget(N1), lambda: load(GS)["devices"] == {} and load(GS)["uids"]),
        ("wallets.save", W, lambda: wallets.save(N2, "b@example.com", "JPY"), lambda: sorted(load(W)["wallets"]) == [N1, N2]),
        ("wallets.topup (sổ)", L, lambda: wallets.topup(N1, "5"), lambda: wallets.get(N1)["balance"] == 100500),
        ("wallets.rename (sổ)", L, lambda: wallets.rename(N1, "iPhoneFarm-09"), lambda: wallets.get("iPhoneFarm-09")["balance"] == 100000),
        ("wallets.remove, đang tạm giữ (sổ)", L, lambda: wallets.remove(N1), lambda: wallets.get(N1) is None or wallets.get(N1)["balance"] == 100000),
        ("wallets.apply_events (sổ)", L, lambda: wallets.apply_events([{"id": 5, "device": N1, "kind": "purchase", "currency": "JPY", "d_balance": -100, "d_held": 0}]),
         lambda: wallets.get(N1)["balance"] == 99900),
        ("wallets.apply_config, web đặt 100000 (sổ)", L,
         lambda: wallets.apply_config([{"device": N1, "apple_account": "a@example.com", "currency": "JPY", "rev": 1, "balance_rev": 1, "balance": 100000}]),
         lambda: wallets.get(N1)["balance"] == 100000),
        ("Journal.set", J, lambda: jr().set(N2, job="8", phase="claimed"), lambda: load(J)[N1]["touched"] == ["7"] and load(J)[N2]["job"] == "8"),
        ("Journal.mark_purchasing", J, lambda: jr().mark_purchasing(N2, job="8"), lambda: load(J)[N1]["touched"] == ["7"] and load(J)[N2]["touched"] == ["8"]),
    ]


CACHE = (C, GS)                                    # bộ đệm: hỏng thì cất sang .corrupt-* rồi làm mới (không phải tiền)


def rmw_tests():
    print("\n== 1. Đọc–sửa–ghi khi lần ĐỌC hỏng: một lần thì vẫn ghi đúng, mãi mãi / tệp hỏng thì KHÔNG ghi gì ==")
    for name, file, fn, good in rmw_rows():
        seed()
        with fail_read(file, 1) as f:
            got = call(fn)
        try:
            kept = bool(good())
        except Exception as e:
            kept = "lỗi %s" % type(e).__name__
        if LOOK:
            print("%-44s | đọc hỏng 1 lần: %s; dữ liệu đúng: %s" % (name, got[0], kept))
        else:
            ok(f.hits == 1 and got[0] == "trả" and kept is True, "%s: tệp bị giữ thoáng qua → thử lại, dữ liệu cũ còn đủ" % name, (f.hits, got, kept))
        seed()
        before = snap()
        with fail_read(file):
            got = call(fn)
        same = snap() == before
        if LOOK:
            print("%-44s | đọc hỏng mãi: %s; tệp nguyên byte: %s" % ("", got[0], same))
        else:
            ok(got[0].startswith("ném") and same and not tmps(), "%s: tệp bị giữ mãi → ném lỗi, mọi tệp nguyên từng byte" % name, (got, same, tmps()))
        seed()
        spoil(file)
        before = snap()
        got = call(fn)
        after = snap()
        same = after == before
        put_aside = [n for n in after if n.startswith(file + ".corrupt-") and after[n] == BAD]
        if LOOK:
            print("%-44s | tệp hỏng: %s; tệp nguyên byte: %s; cất: %s" % ("", got[0], same, bool(put_aside)))
        elif file == L:
            ok(got[0] == "trả" and good() and after[L].startswith(BAD + b"\n") and wallets.damage()["n"] == 1 and not put_aside and not tmps(),
               "%s: sổ ví có dòng hỏng ở giữa → bỏ qua dòng đó, vẫn làm đúng, dòng hỏng nguyên byte" % name, (got, after.get(L)))
        elif file in CACHE:
            ok(got[0] == "trả" and len(put_aside) == 1, "%s: bộ đệm hỏng → cất nguyên byte sang .corrupt-*, làm mới" % name, (got, list(after)))
        elif file == J:
            ok(got[0] == "trả" and len(put_aside) == 1, "%s: sổ đơn hỏng lúc GHI → cất nguyên byte sang .corrupt-* rồi mới sổ mới" % name, (got, list(after)))
        else:
            ok(got[0].startswith("ném") and same and not tmps(), "%s: tệp hỏng → ném lỗi, không ghi gì" % name, (got, same))


def read_rows():
    jr = lambda: jobflow.Journal(store.DATA_DIR)
    return [("store.get_groups", G, store.get_groups), ("store.get_group", G, lambda: store.get_group("a")), ("store.get_groups_strict", G, store.get_groups_strict),
            ("store.groups_of_device", G, lambda: store.groups_of_device(N1)), ("store.get_devices", D, store.get_devices),
            ("store.get_devices_strict", D, store.get_devices_strict), ("store.get_settings", S, store.get_settings),
            ("wallets.get (wallets.json)", W, lambda: wallets.get(N1)), ("wallets.apple (wallets.json)", W, lambda: wallets.apple(N1)),
            ("wallets.apple (secret.key)", "secret.key", lambda: wallets.apple(N1)),
            ("wallets.get (sổ)", L, lambda: wallets.get(N1)), ("wallets.all_wallets (sổ)", L, wallets.all_wallets), ("wallets.report (sổ)", L, wallets.report),
            ("wallets.ledger (sổ)", L, lambda: wallets.ledger(N1)), ("wallets.claim_info (sổ)", L, lambda: wallets.claim_info(N1)),
            ("wallets.pending_acks", W, wallets.pending_acks), ("Journal.get", J, lambda: jr().get(N1)), ("Journal.peek", J, lambda: jr().peek(N1)),
            ("gamesessions.get", GS, lambda: gamesessions.get(N1)), ("catalog.load", C, catalog.load), ("catalog.report", C, catalog.report)]


def short(r):
    s = json.dumps(r, ensure_ascii=False, default=str)
    return s if len(s) < 90 else s[:87] + "…"


def read_tests():
    print("\n== 2. Hàm đọc: THIẾU tệp ≠ tệp HỎNG ≠ tệp BỊ GIỮ ==")
    for name, file, fn in read_rows():
        out = {}
        seed()
        os.remove(p(file))
        out["thiếu"] = call(fn)
        seed()
        with fail_read(file):
            out["bị giữ"] = call(fn)
        seed()
        with fail_read(file, 1):
            out["giữ 1 lần"] = call(fn)
        real = call(fn)
        seed()
        spoil(file)
        before = snap()
        out["hỏng"] = call(fn)
        kept = snap() == before or any(n.startswith(file + ".corrupt-") and b == BAD for n, b in snap().items())
        if LOOK:
            print("%-32s | %s" % (name, " | ".join("%s: %s %s" % (k, v[0], short(v[1]) if v[0] == "trả" else "") for k, v in out.items())))
            continue
        ok(out["bị giữ"][0].startswith("ném"), "%s: tệp bị giữ mãi → ném, không trả «rỗng»" % name, out["bị giữ"])
        ok(out["giữ 1 lần"][0] == "trả" and out["giữ 1 lần"] == real and (real[1] or name == "wallets.pending_acks"),
           "%s: bị giữ thoáng qua → thử lại, ra dữ liệu thật" % name, (out["giữ 1 lần"], real))
        if file == "secret.key":
            ok(out["hỏng"][0] == "trả" and "password" not in out["hỏng"][1] and out["thiếu"][0] == "trả", "%s: khoá hỏng / mất → coi như chưa có mật khẩu (như cũ)" % name, out)
        elif file in CACHE:
            ok(out["hỏng"][0] == "trả" and not out["hỏng"][1] and kept and out["thiếu"][0] == "trả" and not out["thiếu"][1],
               "%s: bộ đệm hỏng → cất rồi rỗng; thiếu → rỗng" % name, out)
        elif file == L:
            put(L, raw(L)[len(BAD) + 1:])                    # bỏ dòng hỏng đi → phải ra y hệt
            ok(out["hỏng"] == call(fn) and out["hỏng"][0] == "trả" and out["hỏng"][1] and kept and out["thiếu"][0] == "trả",
               "%s: sổ có dòng hỏng ở giữa → bỏ qua dòng đó, ra đúng phần đọc được, tệp nguyên byte" % name, out["hỏng"])
        else:
            ok(out["hỏng"][0].startswith("ném") and kept, "%s: tệp hỏng → ném, tệp còn nguyên" % name, out["hỏng"])
            ok(out["thiếu"][0] == "trả", "%s: chưa có tệp → rỗng / mặc định hợp lệ, không ném" % name, out["thiếu"])
    if LOOK:
        return
    seed()
    for name in (G, D, S, W, C, GS, J):
        put(name, b"\xef\xbb\xbf" + raw(name))
    put(L, b"\xef\xbb\xbf" + raw(L))
    ok(len(store.get_groups()) == 3 and len(store.get_groups_strict()) == 3 and len(store.get_devices()) == 3 and store.get_settings().get("gateway_key")
       and wallets.get(N1)["balance"] == 100000 and catalog.load() and gamesessions.get(N1) and jobflow.Journal(store.DATA_DIR).get(N1)["job"] == "7"
       and jobflow.Journal(store.DATA_DIR).peek(N1)["job"] == "7" and jobflow.Journal(store.DATA_DIR).touched_job("7") is True
       and not [n for n in os.listdir(store.DATA_DIR) if "corrupt" in n], "tệp có BOM (sửa tay bằng Notepad / PowerShell) → mọi kho đọc được, không bị coi là hỏng")
    seed()
    for name, data in ((G, b'{"khong": 1}'), (D, b'{"khong": 1}'), (S, b"[]"), (G, b"[1, 2]"), (D, b'[{"udid": "x"}]')):
        keep = raw(name)
        put(name, data)
        got = call({G: store.get_groups, D: store.get_devices, S: store.get_settings}[name])
        ok(got[0].startswith("ném") and raw(name) == data, "%s sai dạng (%s) → ném, không trả rỗng" % (name, data.decode()), got)
        put(name, keep)


def write_tests():
    print("\n== 3. Ghi: bị từ chối chia sẻ thì thử lại, hết lượt thì ném + không sót .tmp ==")
    for name, file, fn, good in rmw_rows():
        if (file == L and "rename" not in name) or name == "gamesessions.account_key":
            continue                                # sổ ví ghi NỐI (không thay tệp) — xem test_wallets; đã có muối thì account_key không ghi
        seed()
        with fail_replace(file, 19) as f:
            got = call(fn)
        try:
            kept = bool(good())
        except Exception as e:
            kept = "lỗi %s" % type(e).__name__
        if LOOK:
            print("%-44s | thay tệp bị từ chối 19 lần: %s; ghi đúng: %s; sót tệp tạm: %s" % (name, got[0], kept, bool(tmps())))
        else:
            ok(f.hits == 19 and got[0] == "trả" and kept is True and not tmps(), "%s: os.replace bị từ chối 19 lần → lần 20 ghi được" % name, (f.hits, got, kept, tmps()))
        seed()
        before = raw(file)
        with fail_replace(file):
            got = call(fn)
        if LOOK:
            print("%-44s | từ chối mãi: %s; tệp nguyên byte: %s; sót tệp tạm: %s" % ("", got[0], raw(file) == before, bool(tmps())))
        else:
            ok(got[0].startswith("ném") and raw(file) == before and not tmps(), "%s: bị từ chối mãi → ném, tệp cũ nguyên byte, không sót .tmp" % name, (got, tmps()))


# ====================== lệnh của app ======================
def api_rows():
    a = gui.Api()
    return [
        ("groups_list", G, a.groups_list), ("group_save", G, lambda: a.group_save({"id": "a", "name": "mới"})), ("group_delete", G, lambda: a.group_delete("a")),
        ("group_add_device", G, lambda: a.group_add_device("b", N2)), ("group_remove_device", G, lambda: a.group_remove_device("b", N1)),
        ("group_run", G, lambda: a.group_run("a", None, "s2")), ("machine_run", G, lambda: a.machine_run("a", N1, "s2")),
        ("orders_adopt", G, lambda: a.orders_adopt("a", "s1")), ("list_devices (nhóm)", G, a.list_devices), ("list_devices (máy)", D, a.list_devices),
        ("set_udid", D, lambda: a.set_udid(N2, "udid-9")), ("delete_device", D, lambda: a.delete_device(N2)), ("rescan", D, a.rescan),
        ("esp_missing", D, a.esp_missing),
        ("wallet_list (sổ)", L, a.wallet_list), ("wallet_list (ví)", W, a.wallet_list), ("wallet_save", W, lambda: a.wallet_save(N1, {"apple_account": "b@example.com", "currency": "JPY"})),
        ("wallet_save, đổi loại tiền (sổ)", L, lambda: a.wallet_save(N1, {"apple_account": "a@example.com", "currency": "CHF"})),
        ("wallet_topup (sổ)", L, lambda: a.wallet_topup(N1, "5")), ("wallet_remove (ví)", W, lambda: a.wallet_remove(N1)),
        ("wallet_ledger (sổ)", L, lambda: a.wallet_ledger(N1)),
        ("gateway_get", S, a.gateway_get), ("gateway_save", S, lambda: a.gateway_save("http://127.0.0.1:9", "khoa-moi")), ("gateway_test", S, a.gateway_test),
        ("ai_screen_get", S, a.ai_screen_get),
        ("ai_settings_save", S, lambda: a.ai_settings_save({"active": "anthropic", "enabled": True, "providers": {}})), ("ai_screen_test", S, a.ai_screen_test),
        ("telegram_save", S, lambda: a.telegram_save(None, "777777")), ("ai_info", S, a.ai_info), ("ai_set_enabled", S, lambda: a.ai_set_enabled(True)),
        ("cleanup_scan", S, a.cleanup_scan), ("cleanup_run(connection)", S, lambda: a.cleanup_run(["connection"])),
    ]


def api_tests():
    print("\n== 4. Lệnh giao diện khi tệp bị giữ / hỏng: báo lỗi rõ, không ghi gì ==")
    real = (gui.ios.list_connected, gui.fleet.discover, gui.RUNNER.journal, gui.PRESENCE.kick, gui.HISTORY, gui.RUNNER.history)
    gui.ios.list_connected, gui.fleet.discover, gui.PRESENCE.kick = (lambda: []), (lambda: {}), (lambda: None)
    gui.HISTORY = gui.RUNNER.history = gui.history.History(None)
    try:
        for name, file, fn in api_rows():
            for how in ("bị giữ", "hỏng"):
                seed()
                gui.RUNNER.journal = jobflow.Journal(store.DATA_DIR)
                gui.RUNNER.journal.set(N1, phase="claimed")          # («purchasing» mà máy không chạy = đang giữ đơn khách: cổng đó từ chối trước, không tới lỗi tệp)
                gui.Api._WCUR.update(at=0.0, list=[], pools={})
                gui.RUNNER.workers.clear()
                if how == "hỏng":
                    spoil(file)
                before = snap()
                if how == "bị giữ":
                    with fail_read(file):
                        got = call(fn)
                else:
                    got = call(fn)
                same = snap() == before
                gui.RUNNER.stop_all(True)
                if LOOK:
                    print("%-34s | %-6s | %s %s | tệp nguyên byte: %s" % (name, how, got[0], short(got[1]) if got[0] == "trả" else "", same))
                elif file == L and how == "hỏng":
                    # dòng hỏng ở giữa sổ ví KHÔNG chặn lệnh nào (chỉ báo). «Đổi loại tiền» vẫn bị từ chối — vì ví còn tiền, không phải vì dòng hỏng
                    want = "còn 1.000 JPY" if "đổi loại tiền" in name else None
                    ok(got[0] == "trả" and (want in got[1].get("error", "") if want else got[1].get("ok") is True) and raw(L).startswith(BAD + b"\n") and not tmps(),
                       "%s, sổ có dòng hỏng ở giữa → vẫn làm được, dòng hỏng nguyên byte" % name, got)
                else:
                    ok(refused(got) and same and not tmps(), "%s, tệp %s → báo lỗi, không ghi gì" % (name, how), (got, same))
    finally:
        gui.ios.list_connected, gui.fleet.discover, gui.RUNNER.journal, gui.PRESENCE.kick, gui.HISTORY, gui.RUNNER.history = real
        gui.RUNNER.workers.clear()


class Alive:
    def is_alive(self):
        return True


def worker(gid="a", sid="s1", **kw):
    return dict({"stop": threading.Event(), "abort": threading.Event(), "pause": threading.Event(), "thread": Alive(), "group_id": gid, "script_id": sid,
                 "script_name": "Nạp" if sid == "s1" else "Lặp", "mode": "loop", "status": "", "iter": 0, "counts": {}}, **kw)


def stop_tests():
    print("\n== 5. Nút dừng / tạm dừng KHÔNG phụ thuộc việc đọc tệp ==")
    a = gui.Api()
    real_j = gui.RUNNER.journal
    try:
        for how in ("bị giữ", "hỏng"):
            seed()
            gui.RUNNER.journal = jobflow.Journal(store.DATA_DIR)
            gui.RUNNER.workers.clear(); gui.RUNNER.parked.clear()
            ws = {N1: worker(), N2: worker(sid="s2"), N3: worker(gid="b")}
            gui.RUNNER.workers.update(ws)
            faults = [fail_read(x) for x in (G, D, J)] if how == "bị giữ" else []
            if how == "hỏng":
                for x in (G, D, J):
                    put(x, BAD)
            for f in faults:
                f.__enter__()
            try:
                t0 = time.time()
                r1 = call(lambda: a.group_stop("a", False, "Nạp"))
                s1 = {n: w["stop"].is_set() for n, w in ws.items()}
                r2 = call(lambda: a.group_stop("a"))
                s2 = {n: w["stop"].is_set() for n, w in ws.items()}
                r3 = call(lambda: a.machine_pause(N3))
                paused = N3 in gui.RUNNER.parked and ws[N3]["pause"].is_set()
                r4 = call(lambda: a.machine_stop(N3))
                r5 = call(lambda: a.stop_all(True))
                dt = time.time() - t0
            finally:
                for f in reversed(faults):
                    f.__exit__()
            if LOOK:
                print("%s: group_stop theo kịch bản %s dừng %s | group_stop %s dừng %s | machine_pause %s, đã dừng: %s | machine_stop %s | stop_all %s"
                      % (how, r1[0], [n for n in s1 if s1[n]], r2[0], [n for n in s2 if s2[n]], r3[0], paused, r4, r5))
                continue
            ok(s1 == {N1: True, N2: False, N3: False} and r1 == ("trả", {"ok": True}),
               "tệp nhóm %s: «Dừng» một kịch bản vẫn dừng ĐÚNG máy đang chạy kịch bản đó (theo việc đang chạy)" % how, (r1, s1))
            ok(s2 == {N1: True, N2: True, N3: False} and r2 == ("trả", {"ok": True}), "…«Dừng nhóm» vẫn dừng mọi máy của nhóm, không đụng nhóm khác", (r2, s2))
            ok(paused and r3[0] == "trả" and r3[1]["ok"] is True, "…«Dừng máy» (tạm dừng) vẫn ăn", (r3, paused))
            ok(r4 == ("trả", {"ok": True}) and r5[1].get("stopped") == 3 and all(w["stop"].is_set() for w in ws.values()), "…«Dừng» một máy, «Dừng tất cả» vẫn ăn", (r4, r5))
            ok(dt < 3, "…không chờ lâu (%.2f giây)" % dt)
    finally:
        gui.RUNNER.workers.clear(); gui.RUNNER.parked.clear()
        gui.RUNNER.journal = real_j


def boot_tests():
    print("\n== 6. App mở được khi settings / groups hỏng; luồng nền bỏ nhịp ==")
    fn = getattr(gui, "_boot_settings", None)
    for how in ("bị giữ", "hỏng"):
        seed()
        if how == "hỏng":
            for x in (S, G, D):
                put(x, BAD)
        before = snap()
        got = None
        with (fail_read(S) if how == "bị giữ" else fail_read("khong-co")):
            got = call(fn) if fn else call(store.get_settings)
        if LOOK:
            print("main() đọc cài đặt, tệp %s: %s %s" % (how, got[0], short(got[1])))
        else:
            ok(got[0] == "trả" and got[1][0].get("ai_enabled") is False and got[1][1] and snap() == before,
               "settings %s → app vẫn mở, KHÔNG tự bật cầu nối AI (người dùng có thể đã tắt), có lời cảnh báo, không ghi gì" % how, got)
    if not LOOK:
        fresh()
        ok(call(fn) == ("trả", (store.get_settings(), "")), "chưa có settings.json → như máy mới cài", call(fn))

    # Telegram: giữ cấu hình đọc được gần nhất
    seed()
    tg = notify.Telegram(store.get_settings)
    first = tg.config()
    with fail_read(S):
        held = call(tg.config)
        cold = call(notify.Telegram(store.get_settings).config)
    if LOOK:
        print("Telegram.config khi tệp bị giữ: còn mã bot: %s; chưa đọc được lần nào: %s" % (held[0] == "trả" and bool(held[1]["token"]), cold[0]))
    else:
        ok(first["token"] and held == ("trả", first), "Telegram: tệp cài đặt bị giữ → dùng cấu hình đọc được gần nhất (cảnh báo không mất im lặng)", held)
        ok(cold[0].startswith("ném"), "…chưa đọc được lần nào → ném (không coi là «chưa cấu hình»)", cold)

    # luồng báo web nạp
    seed()
    sent = []

    class Gw:
        def sync(self, body):
            sent.append(body)
            return {"scripts_rev": body["scripts_rev"], "wallet_events": []}

    def reporter(gw=lambda: Gw()):
        return presence.Reporter(gw, lambda: (store.get_devices_strict() and [], store.get_groups_strict()), wallets=wallets)
    states = {}
    for label, file, gw in (("groups", G, lambda: Gw()), ("settings", S, gui._gateway), ("ledger", L, lambda: Gw()), ("catalog", C, lambda: Gw())):
        seed()
        sent.clear()
        rep = reporter(gw)
        with fail_read(file):
            got = call(rep.once)
        states[label] = (got[0], rep.state(), [sorted(b) for b in sent], rep._last_sig)
        if LOOK:
            st = rep.state()
            print("presence.once, %s bị giữ: %s; configured=%s ok=%s error=%s wallet_error=%s; gửi: %s" % (label, got[0], st["configured"], st["ok"], st["error"][:70],
                                                                                                            st["wallet_error"][:70], [sorted(b) for b in sent]))
    if not LOOK:
        ok(states["groups"][0] == "trả" and not states["groups"][2] and states["groups"][1]["ok"] is False, "báo web: không đọc được nhóm / máy → bỏ nhịp, không gửi gì", states["groups"])
        st = states["settings"][1]
        ok(states["settings"][0] == "trả" and st["configured"] is not False and st["ok"] is False and "settings.json" in st["error"],
           "…không đọc được cài đặt → hiện đúng lỗi, KHÔNG nói «chưa cấu hình web nạp»", st)
        ok("wallets" not in states["ledger"][2][0] and "không đọc được ví" in states["ledger"][1]["wallet_error"], "…không đọc được sổ ví → KHÔNG gửi số dư 0, báo rõ", states["ledger"])
        ok(states["ledger"][3] is None, "…và thử lại ngay nhịp sau (không coi lời báo thiếu ví là đã xong)", states["ledger"][3])

    # tiền của đơn tới đúng lúc ví bị giữ: báo lỗi, nhịp sau áp đúng một lần
    seed()
    ev = [{"id": 71, "device": N1, "kind": "purchase", "currency": "JPY", "d_balance": -100, "d_held": 0}]

    class GwEv(Gw):
        def sync(self, body):
            r = Gw.sync(self, body)
            return dict(r, wallet_events=[] if 71 in (body.get("wallet_acks") or []) else ev)
    clock = [0.0]
    rep = presence.Reporter(lambda: GwEv(), lambda: ([], []), clock=lambda: clock[0], wallets=wallets)
    real_apply, broke = wallets.apply_events, []

    def busy_apply(events):
        broke.append(1)
        with fail_read(L):
            return real_apply(events)
    wallets.apply_events = busy_apply
    try:
        r0 = call(rep.once)
    finally:
        wallets.apply_events = real_apply
    err, bal0 = rep.state()["wallet_error"], load(W)["applied"]
    clock[0] += presence.Reporter.TICK
    call(rep.once)
    bal1 = wallets.get(N1)["balance"]
    if LOOK:
        print("tiền đơn tới lúc sổ bị giữ: %s, lỗi: %s; applied=%s; nhịp sau (3 giây) số dư %s" % (r0[0], err[:60], bal0, bal1))
    else:
        ok(broke and err and bal0 == [] and bal1 == 99900, "tiền của đơn tới lúc sổ bị giữ → báo lỗi, chưa đánh dấu đã áp; ngay nhịp sau áp đúng một lần", (err, bal0, bal1))

    # dòng lệnh farm: không đoán lại tham số khi không biết danh sách máy
    seed()
    tool = types.SimpleNamespace(cli="find", positional=("device", "text"), properties={"device": {"type": "string"}, "text": {"type": "string"}})
    ns = lambda: types.SimpleNamespace(pos_device="iPhoneFarm-01", pos_text=None, device=None, text=None)
    with fail_read(D):
        got = call(lambda: cli.collect(tool, ns()))
    if LOOK:
        print("farm find iPhoneFarm-01 khi devices.json bị giữ → tham số %s" % (got[1],))
    else:
        ok(got == ("trả", {"device": N1}), "dòng lệnh: không đọc được danh sách máy → KHÔNG dịch tham số (tên máy không thành chữ cần tìm)", got)


# ====================== cổng chặn khi không đọc được sổ đơn ======================
def gate_tests():
    print("\n== 7. Không đọc được sổ đơn: mọi cổng chặn coi như máy ĐANG GIỮ đơn khách ==")
    from runner import Runner
    script = {"id": "s2", "name": "Lặp", "mode": "once", "steps": [{"type": "home"}]}
    for how in ("bị giữ", "hỏng"):
        seed()
        jobflow.Journal(store.DATA_DIR).set(N2, job="9", ref="R9", run=1, phase="holding", hold={"job": "9", "step": "x", "steps": [], "udid": "udid-2", "port": "COM9"})
        ran = []
        r = Runner(lambda n: ran.append(n) or (_ for _ in ()).throw(RuntimeError("không mở máy trong bài thử")), journal=jobflow.Journal(store.DATA_DIR))
        cold = Runner(lambda n: None, journal=jobflow.Journal(store.DATA_DIR))              # app vừa mở: chưa đọc được sổ lần nào
        r.status()                                                                          # đã từng đọc được sổ
        if how == "hỏng":
            put(J, BAD)
        with (fail_read(J) if how == "bị giữ" else fail_read("khong-co")):
            obs = {"hold_reason": r.hold_reason(N2), "hold_reason (máy khác)": cold.hold_reason(N3), "customers": [c["name"] for c in r.customers()],
                   "status": call(r.status)[0], "conflict theo iPhone": r.conflict("ten-khac", "udid-2"), "conflict (chưa đọc được lần nào)": cold.conflict(N3),
                   "conflict theo cổng": cold.conflict(None, None, "COM5"),
                   "start_machine": call(lambda: r.start_machine(N2, {"id": "a", "name": "A"}, script)), "manual_begin": call(lambda: r.manual_begin(N3))[1],
                   "ack_hold": call(lambda: r.ack_hold(N2))[1], "hold_guard": call(lambda: r.hold_guard(N2))[0], "pause": call(lambda: r.pause_machine(N3))}
            busy = r._journal_held_names()
        intact = raw(J) == BAD if how == "hỏng" else True
        if LOOK:
            print(how + ": " + "; ".join("%s=%s" % (k, short(v)) for k, v in obs.items()) + "; ran=%s" % ran)
            continue
        ok(obs["hold_reason"] and obs["hold_reason (máy khác)"] and J in obs["hold_reason (máy khác)"], "sổ đơn %s: hold_reason → coi như đang giữ, nêu tên tệp sổ" % how, obs)
        ok(N2 in obs["customers"] and N2 in busy and obs["status"] == "trả", "…máy đang giữ đọc được lần trước vẫn nằm trong danh sách máy của khách", (obs, busy))
        ok(obs["conflict theo iPhone"] == N2 and obs["conflict (chưa đọc được lần nào)"] == N3 and obs["conflict theo cổng"],
           "…conflict: cùng iPhone với máy giữ → nhận ra; chưa biết gì → coi như trùng", obs)
        ok(obs["start_machine"] == ("trả", False) and not ran, "…start_machine kịch bản thường → từ chối, không chạm máy", (obs["start_machine"], ran))
        ok(isinstance(obs["manual_begin"], tuple) and obs["manual_begin"][0] is None and obs["ack_hold"] is False, "…thao tác tay, «Đã kiểm tra xong» → từ chối", obs)
        ok(obs["pause"] == ("trả", True) and r.is_parked(N3), "…«Dừng máy» vẫn ăn", obs["pause"])
        ok(intact, "…các lời HỎI của giao diện không cất / ghi đè sổ (việc đó của máy nhận đơn gặp nó đầu tiên)")


def restart_tests():
    print("\n== 7b. Mở lại app với sổ đơn HỎNG, bấm chạy kịch bản nhận đơn TỪ GIAO DIỆN → máy cất sổ rồi dừng giữ (không bị cổng chặn khoá mãi) ==")
    r, a = gui.RUNNER, gui.Api()
    keep = (r.journal, r._session, r.ident, gui._gateway, r._gateway, r.on_log, r.NOT_READY_WAIT, r.alert, gui.HISTORY, r.history)
    claims, alerts = [], []
    gw = types.SimpleNamespace(pool=lambda c: {"code": c, "rules": [], "packages": []}, claim=lambda *x, **k: claims.append(x) or {"job": None}, heartbeat=lambda *x: None)
    try:
        for entry in ("machine_run", "group_run"):
            seed()
            r.workers.clear(); r.parked.clear(); r._held_last = {}
            r.journal = jobflow.Journal(store.DATA_DIR)
            r.journal.on_corrupt = r._journal_corrupt
            r._session, r.ident = (lambda n: types.SimpleNamespace()), (lambda n: (None, None))
            gui._gateway = r._gateway = lambda: gw
            r.on_log, r.NOT_READY_WAIT = None, 0.05
            r.alert = lambda ev, n, lines, photo=None: alerts.append(ev)
            gui.HISTORY = r.history = gui.history.History(None)
            put(J, BAD)
            a.run_status(); a.list_devices()                          # giao diện đã hỏi trước
            blocked = call(lambda: a.machine_run("b", N1, "s2"))       # kịch bản THƯỜNG: vẫn bị chặn
            got = call(lambda: a.machine_run("b", N1, "s1") if entry == "machine_run" else a.group_run("b", None, "s1"))
            end = time.time() + 10
            while r.is_running(N1) and time.time() < end:
                time.sleep(0.05)
            hold, olds = r.hold_reason(N1), [n for n in os.listdir(store.DATA_DIR) if n.startswith(J + ".corrupt-")]
            if LOOK:
                print("%s: %s %s; giữ: %s; cất: %s; xin đơn: %s" % (entry, got[0], short(got[1]), hold, olds, len(claims)))
                continue
            ok(refused(blocked) and got[0] == "trả" and got[1].get("ok") is True and not r.is_running(N1) and hold and "HỎNG" in hold and len(olds) == 1 and raw(olds[0]) == BAD
               and not claims and "review" in alerts, "%s: máy chạy được, cất sổ hỏng nguyên byte, DỪNG GIỮ + báo admin, không xin đơn; kịch bản thường thì bị từ chối" % entry,
               (blocked, got, hold, olds, claims))
            ok(call(lambda: a.machine_ack(N1)) == ("trả", {"ok": True}) and r.hold_reason(N1) is None, "…đối soát xong bấm «Đã kiểm tra xong» → gỡ được")
    finally:
        r.workers.clear()
        r.journal, r._session, r.ident, gui._gateway, r._gateway, r.on_log, r.NOT_READY_WAIT, r.alert, gui.HISTORY, r.history = keep
    # loại tiền của các pool: không đọc được nhóm → danh sách lần trước, không nhớ «trống» 60 giây
    seed()
    gui.Api._WCUR.update(at=0.0, list=["JPY"], pools={"x": {}})
    with fail_read(G):
        got = call(a._wallet_currencies)
    if not LOOK:
        ok(got == ("trả", (["JPY"], {"x": {}})) and gui.Api._WCUR["at"] == 0.0, "loại tiền của pool: nhóm bị giữ → dùng danh sách lần trước, lần sau đọc lại", got)


# ====================== dồn dập ======================
def stress_tests():
    print("\n== 8. Dồn dập: nhiều luồng đọc / ghi + tiến trình ngoài giữ tệp ==")
    seed()
    fast(False)
    store.BUSY_WAIT = 0.05
    secs, end = 22, time.time() + 22
    bad, n = [], {"đọc": 0, "ghi": 0, "ném": 0}
    j = jobflow.Journal(store.DATA_DIR)

    def loop(fn, check, key):
        while time.time() < end:
            try:
                r = fn()
            except (store.DataError, wallets.WalletError):
                n["ném"] += 1
                continue
            except Exception as e:
                bad.append("%s: %s" % (type(e).__name__, e))
                return
            n[key] += 1
            if check and not check(r):
                bad.append(short(r))

    wrote = {"set": 0, "top": 0, "grp": 0}

    def w_settings():
        wrote["set"] += 1
        k = wrote["set"]
        try:
            store.save_settings({"dem": k})
        except store.DataError:
            wrote["set"] -= 1
            raise

    def w_top():
        wallets.topup(N1, "1")
        wrote["top"] += 1
        time.sleep(0.01)
    jobs = [(store.get_groups, lambda r: len(r) == 3, "đọc"), (store.get_devices, lambda r: len(r) == 3, "đọc"),
            (store.get_settings, lambda r: bool(r.get("gateway_key")), "đọc"), (lambda: j.get(N1), lambda r: bool(r) and r["touched"] == ["7"], "đọc"),
            (lambda: wallets.get(N1), lambda r: bool(r) and r["balance"] >= 100000, "đọc"),
            (lambda: store.save_group({"id": "a", "name": "a"}), None, "ghi"), (lambda: store.upsert_device(N1, "udid-1"), None, "ghi"),
            (w_settings, None, "ghi"), (lambda: j.set(N2, job="8"), None, "ghi"), (w_top, None, "ghi")]
    holders = [hold_file(p(x), 0.03, 0.05) for x in (G, D, S, J)] if WINDOWS else []
    for h in holders:
        h.__enter__()
    try:
        ts = [threading.Thread(target=loop, args=x, daemon=True) for x in jobs]
        [t.start() for t in ts]
        [t.join(secs + 30) for t in ts]
    finally:
        for h in holders:
            h.__exit__()
    fast()
    ok(not bad and not any(t.is_alive() for t in ts), "%d giây: không lần đọc nào ra rỗng / thiếu, không lỗi lạ (%s)" % (secs, n), bad[:3])
    ok(n["đọc"] > 100 and n["ghi"] > 50, "…có đủ lượt đọc / ghi", n)
    ok(ids() == ["a", "b", "c"] and devs() == [N1, N2, N3] and load(S)["gateway_key"] and load(S)["dem"] == wrote["set"] and load(J)[N1]["touched"] == ["7"]
       and wallets.get(N1)["balance"] == 100000 + 100 * wrote["top"] and not tmps(), "…hết giờ: không mất dữ liệu, sổ ví đủ mọi dòng, không sót tệp tạm",
       (ids(), devs(), load(S).get("dem"), wrote, wallets.get(N1)["balance"], tmps()))
    if WINDOWS:
        seed()
        with hold_file(p(G)):
            before = None
            got = call(lambda: store.save_group({"id": "a", "name": "x"}))
            r1 = call(store.get_groups)
        ok(got[0] == "ném:DataBusy" and r1[0] == "ném:DataBusy" and ids() == ["a", "b", "c"], "tiến trình khác giữ tệp (không chia sẻ) → DataBusy, tệp nguyên", (got, r1, before))
        # nút dừng khi tệp bị tiến trình khác giữ THẬT (thử lại đủ 20 × 50 ms): start_machine đang chờ đọc sổ không được giữ khoá của nút Dừng
        seed()
        fast(False)
        from runner import Runner
        r = Runner(lambda n: None, journal=jobflow.Journal(store.DATA_DIR))
        r.ident = lambda n: (store.get_devices() and "u", None)
        w = worker()
        r.workers[N3] = w
        with hold_file(p(J)), hold_file(p(D)):
            t = threading.Thread(target=lambda: r.start_machine(N1, {"id": "a", "name": "A"}, {"id": "s2", "name": "Lặp", "mode": "once", "steps": [{"type": "home"}]}), daemon=True)
            t.start()
            time.sleep(0.3)
            took = {}
            for k, fn in (("dừng máy", lambda: r.stop_machine(N3)), ("dừng tất cả", lambda: r.stop_all()), ("tiếp tục", lambda: r.resume_machine(N3))):
                t0 = time.time(); fn(); took[k] = round(time.time() - t0, 2)
            t0 = time.time(); r.pause_machine(N3); took["tạm dừng"] = round(time.time() - t0, 2)
            t.join(20)
        fast()
        ok(w["stop"].is_set() and max(v for k, v in took.items() if k != "tạm dừng") < 1.5 and took["tạm dừng"] < 3 and not r.is_running(N1),
           "tệp sổ + máy bị giữ thật, một lần «Chạy» đang chờ đọc → nút Dừng / Dừng tất cả vẫn ăn ngay", took)


def main():
    try:
        rmw_tests()
        read_tests()
        write_tests()
        api_tests()
        stop_tests()
        boot_tests()
        gate_tests()
        restart_tests()
        if not (LOOK or QUICK):
            stress_tests()
    finally:
        # (KHÔNG trả store.DATA_DIR về thư mục thật: luồng nền nào còn sống cũng chỉ thấy thư mục tạm đã xoá)
        shutil.rmtree(TMP0, ignore_errors=True)
    if LOOK:
        return 0
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
