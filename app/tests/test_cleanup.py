#!/usr/bin/env python3
"""
Kiểm «Dọn dữ liệu cũ» (app/cleanup.py, Cài đặt → Hệ thống): chỉ xoá đúng các loại đã chọn, KHÔNG BAO GIỜ đụng danh sách máy, kịch bản, ví +
sổ ví + khoá, mã bản tool, sổ đơn, lịch sử của máy còn trong danh sách; kết nối web nạp chỉ xoá khi chọn riêng và không có máy đang chạy.
Chạy hoàn toàn trong thư mục tạm (không đụng app/data thật).

    python app/tests/test_cleanup.py
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import store, cleanup, history     # noqa: E402

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → " + json.dumps(ctx, ensure_ascii=False, default=str)[:400]))


def put(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _fingerprint_real():
    """Dấu (đường dẫn + sha256) MỌI tệp trong thư mục dữ liệu THẬT và thư mục logs — bài thử phải để y nguyên (đã có lần bài thử ghi đè cài
    đặt thật). Không in nội dung."""
    import hashlib
    out = {}
    for base in (store.DATA_DIR, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(store.__file__))), "logs")):
        for dp, _dn, fn in os.walk(base):
            for f in fn:
                p = os.path.join(dp, f)
                if f == "presence.lock":
                    continue
                try:
                    out[p] = hashlib.sha256(open(p, "rb").read()).hexdigest()
                except OSError:
                    out[p] = None
    return out


def main():
    before = _fingerprint_real()
    tmp = tempfile.mkdtemp(prefix="ipf-cleanup-")
    real, real_root = store.DATA_DIR, cleanup.ROOT
    data = os.path.join(tmp, "app", "data")
    store.DATA_DIR = data
    cleanup.ROOT = tmp
    try:
        keep = ["devices.json", "groups.json", "install.json", "control.json", "webdev.json", "wallets.json", "wallet-ledger.jsonl", "secret.key",
                "wallets.json.bak-truoc-sua", "secret.key.bak", "install.json.bak-1", "history/don.jsonl", "settings.json.bak-gw-2",
                "api_state.json", "api_state.json.bak", "api_journal.jsonl"]
        for f in keep:
            put(os.path.join(data, f), "{}")
        # CHẶN CỨNG: đường dẫn cài đặt mà không nằm trong thư mục tạm thì DỪNG ngay (không chạy tiếp tới chỗ ghi / xoá kết nối)
        assert os.path.dirname(store._settings_file()) == data and os.path.dirname(store._groups_file()) == data \
            and os.path.dirname(store._devices_file()) == data, "store không trỏ vào thư mục tạm — DỪNG để không đụng dữ liệu thật"
        ok(True, "cài đặt / máy / kịch bản của bài thử nằm trong thư mục TẠM (store tính đường dẫn theo DATA_DIR)")
        store.save_settings({"gateway_url": "https://shop.example.com/api/tool/farm/", "gateway_key": "farm_test", "theme": "dark"})
        h = history.History(lambda: os.path.join(data, "history"))
        mine, gone = h._path("iPhone 1"), h._path("M-cu")
        put(mine, "{}\n")
        put(gone, "{}\n" * 50)
        trash = ["debug/tap/a.png", "debug/tap/b.png", "groups.json.bak-fix-20261201", "devices.json.bak-1", "control.json.bak",
                 "flows.json", "kich-ban-log/2026-11-26.json"]
        for f in trash:
            put(os.path.join(data, f), "x" * 100)
        put(os.path.join(data, "groups.json.123.tmp"), "dở")
        os.utime(os.path.join(data, "groups.json.123.tmp"), (1, 1))
        put(os.path.join(data, "groups.json.999.tmp"), "đang ghi")         # tệp tạm MỚI (đang ghi) → không xoá
        put(os.path.join(tmp, "logs", "iproxy_abc.log"), "l")
        put(os.path.join(tmp, "logs", "wda_abc.log"), "l")
        for f in ("wallets.json.7.tmp", "secret.key.8.tmp", "install.json.9.tmp", "api_state.json.tmp"):       # tệp tạm của ví / khoá / mã / sổ đơn: GIỮ
            put(os.path.join(data, f), "dở")
            os.utime(os.path.join(data, f), (1, 1))
            keep.append(f)
        mine_case = h._path("IPHONEFARM-07")                                       # tên máy đổi HOA / thường (macOS, Windows: cùng một tệp)
        put(mine_case.replace("IPHONEFARM-07", "iphonefarm-07"), "{}\n")
        put(os.path.join(tmp, "logs", "app.log"), "giữ")

        print("== 1. Quét ==")
        DEV = ["iPhone 1", "IPHONEFARM-07"]
        rows = {r["key"]: r for r in cleanup.scan(DEV)}
        ok(set(rows) == {"debug", "backups", "obsolete", "history", "connection"}, "đủ 5 loại", sorted(rows))
        ok(rows["debug"]["files"] == 2 and rows["backups"]["files"] == 3 and rows["obsolete"]["files"] == 5 and rows["history"]["files"] == 1,
           "đếm đúng: 2 ảnh gỡ lỗi, 3 bản sao lưu (trừ cài đặt / ví / khoá / mã bản tool / sổ đơn), 5 tệp cũ (flows, kich-ban-log, tệp tạm bỏ lại, "
           "nhật ký iproxy + WDA), 1 lịch sử của máy đã xoá (tên khác HOA / thường vẫn là máy hiện có)", {k: v["files"] for k, v in rows.items()})
        ok(rows["connection"]["default"] is False and rows["history"]["default"] is False and all(rows[k]["default"] for k in ("debug", "backups", "obsolete")),
           "mặc định KHÔNG chọn: kết nối web nạp, lịch sử máy đã xoá (bằng chứng đơn cũ); các loại khác mặc định chọn")
        ok(cleanup._targets("history", None) == [] and cleanup._targets("history", []) == [],
           "không biết danh sách máy (lỗi / trống) → KHÔNG dọn lịch sử nào")
        ok(os.path.exists(os.path.join(data, "debug")), "quét không xoá gì")

        print("== 2. Dọn ==")
        r = cleanup.run(["debug", "backups", "obsolete", "history", "khong-co"], DEV)
        ok(r["ok"] and r["freed"] > 0 and [d["key"] for d in r["done"]] == ["debug", "backups", "obsolete", "history"], "dọn 4 loại, bỏ qua loại lạ", r)
        ok(all(not os.path.exists(os.path.join(data, f)) for f in trash) and not os.path.exists(gone)
           and not os.path.exists(os.path.join(tmp, "logs", "iproxy_abc.log")) and not os.path.exists(os.path.join(tmp, "logs", "wda_abc.log"))
           and not os.path.exists(os.path.join(data, "groups.json.123.tmp")),
           "đã xoá: ảnh gỡ lỗi, bản sao lưu, tệp cũ, tệp tạm bỏ lại, nhật ký iproxy, lịch sử máy đã xoá")
        lost = [f for f in keep if not os.path.exists(os.path.join(data, f))] + [x for x, p in (("lịch sử máy hiện có", mine),
                ("lịch sử máy (khác hoa / thường)", mine_case.replace("IPHONEFARM-07", "iphonefarm-07")), ("settings.json", os.path.join(data, "settings.json")),
                ("logs/app.log", os.path.join(tmp, "logs", "app.log")), ("tệp đang ghi", os.path.join(data, "groups.json.999.tmp"))) if not os.path.exists(p)]
        ok(not lost and all(os.path.exists(os.path.join(data, f)) for f in keep) and os.path.exists(mine) and os.path.exists(os.path.join(data, "settings.json"))
           and os.path.exists(os.path.join(tmp, "logs", "app.log")) and os.path.exists(os.path.join(data, "groups.json.999.tmp")),
           "GIỮ NGUYÊN: máy, kịch bản, ví + sổ ví + khoá (cả bản sao lưu của chúng), mã bản tool, sổ đơn, lịch sử máy hiện có, cài đặt, nhật ký khác, tệp đang ghi", lost)
        ok(store.get_settings().get("gateway_key") == "farm_test", "không chọn «kết nối web nạp» → kết nối còn nguyên")

        print("== 3. Kết nối web nạp ==")
        r = cleanup.run(["connection"], DEV, busy="Đang có máy chạy (iPhone 1) — dừng các máy đó trước.")
        ok(r["skipped"] and "Đang có máy chạy" in r["skipped"][0]["why"] and store.get_settings().get("gateway_key") == "farm_test",
           "đang có máy chạy → KHÔNG xoá kết nối (máy đang nhận đơn mất kết nối giữa đơn)", r)
        r = cleanup.run(["connection"], DEV)
        s = store.get_settings()
        ok(r["ok"] and s.get("gateway_url") == "" and s.get("gateway_key") == "" and s.get("theme") == "dark",
           "rảnh → xoá địa chỉ + khoá web nạp, cài đặt khác giữ nguyên", s)
        rows = {r["key"]: r for r in cleanup.scan(DEV)}
        ok(all(rows[k]["files"] == 0 for k in rows), "quét lại: không còn gì để dọn", {k: v["files"] for k, v in rows.items()})
        if os.name == "nt":
            print("== 4. Windows: đường dẫn rút gọn 8.3 + junction ==")
            import ctypes, subprocess
            buf = ctypes.create_unicode_buffer(1024)
            ctypes.windll.kernel32.GetShortPathNameW(tmp, buf, 1024)
            longdir = os.path.join(tmp, "Thu muc co ten rat dai")
            put(os.path.join(longdir, "data", "debug", "tap", "a.png"), "x" * 10)
            ctypes.windll.kernel32.GetShortPathNameW(longdir, buf, 1024)
            short_data = os.path.join(buf.value or longdir, "data")
            store.DATA_DIR = short_data                     # máy dựng GitHub: thư mục tạm dạng «RUNNER~1» — realpath khác đường dẫn
            r = cleanup.run(["debug"], DEV)
            ok(r["ok"] and not os.path.exists(os.path.join(longdir, "data", "debug")),
               "thư mục thường gọi qua đường dẫn rút gọn 8.3 KHÔNG bị coi là liên kết — vẫn dọn được", r)
            target = os.path.join(tmp, "ngoai")
            put(os.path.join(target, "giu.txt"), "giữ")
            subprocess.run(["cmd", "/c", "mklink", "/J", os.path.normpath(os.path.join(longdir, "data", "debug")), os.path.normpath(target)], capture_output=True)
            r = cleanup.run(["debug"], DEV)
            ok(r["ok"] and not os.path.lexists(os.path.join(longdir, "data", "debug")) and os.path.exists(os.path.join(target, "giu.txt")),
               "«debug» là junction trỏ ra ngoài → chỉ gỡ junction, tệp ở thư mục đích còn nguyên", r)
            store.DATA_DIR = data
    finally:
        store.DATA_DIR, cleanup.ROOT = real, real_root
        shutil.rmtree(tmp, ignore_errors=True)
    ok(_fingerprint_real() == before, "tệp dữ liệu THẬT (cài đặt, máy, kịch bản, mã bản tool) y nguyên sau bài thử")
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
