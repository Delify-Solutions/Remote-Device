#!/usr/bin/env python3
"""
Kiểm HỢP ĐỒNG tool ⇄ web nạp THẬT (shopgame_v7, API /api/tool/farm) bằng đúng client của tool (gateway.py) — không đụng iPhone.

    SHOP_URL=http://localhost:8101 SHOP_FIXTURE="<lệnh chạy php trong stack của web nạp>" python app/tests/smoke_shop.py

SHOP_FIXTURE: lệnh (chuỗi, chạy qua shell) mà nối thêm tham số thì chạy `bin/farm-smoke-fixture.php` của web nạp trong stack DEV, vd
    docker compose exec -T -e FARM_SMOKE_OK=1 web php bin/farm-smoke-fixture.php        (chạy ở thư mục của web nạp)
    (lệnh kết thúc bằng dấu " — vd bọc trong `wsl … "…"` — thì tham số được nhét vào trong dấu nháy đó)
Fixture dựng game «smoke-efootball» + gói + khoá farm + đơn đã thanh toán (chỉ trên stack DEV), đóng vai khách gửi OTP, đọc trạng thái đơn.
Không có SHOP_URL / SHOP_FIXTURE → BỎ QUA (test này cần web nạp chạy thật).
"""
from __future__ import annotations
import json, os, shlex, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from gateway import Gateway, GatewayError     # noqa: E402

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → " + json.dumps(ctx, ensure_ascii=False, default=str)[:400]))


def fixture(*args) -> str:
    cmd = os.environ["SHOP_FIXTURE"]
    if cmd.rstrip().endswith('"'):                      # lệnh kiểu wsl … "…php file" → nhét tham số vào trong dấu nháy
        cmd = cmd.rstrip()[:-1] + " " + " ".join(shlex.quote(a) for a in args) + '"'
    else:
        cmd = cmd + " " + " ".join(shlex.quote(a) for a in args)
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise RuntimeError("fixture lỗi: " + r.stderr + r.stdout)
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""


def main() -> int:
    url = os.environ.get("SHOP_URL")
    if not url or not os.environ.get("SHOP_FIXTURE"):
        print("BỎ QUA: cần SHOP_URL + SHOP_FIXTURE (web nạp chạy thật, stack dev).")
        return 0
    setup = json.loads(fixture("setup"))
    order = setup["order"]
    A, B = "a1" * 16, "b2" * 16                          # hai bản tool của bài thử (không dùng / tạo mã bản tool thật trong app/data)
    gw = Gateway(url + "/api/tool/farm/", setup["key"], install=A)       # dán cả đường dẫn API cũng nhận
    print("Hợp đồng tool ⇄ web nạp (" + url + ")")
    try:
        Gateway(url, setup["key"], install="khong-hop-le").ping()
        ok(False, "thiếu / sai mã bản tool → 426")
    except GatewayError as e:
        ok(e.status == 426 and e.error == "install_required" and "cập nhật tool" in e.vi(), "đúng khoá nhưng mã bản tool sai dạng → 426 install_required, bảo cập nhật tool", e.vi())
    try:
        bad = Gateway(url, "farm_sai", install=A)
        bad.ping()
        ok(False, "sai khoá → 401")
    except GatewayError as e:
        ok(e.status == 401 and "khoá" in e.vi().lower(), "sai khoá → 401, câu báo tiếng Việt", e.vi())

    ok(gw.ping().get("ok") is True, "ping")
    pools = gw.pools()
    ok(any(p["code"] == "smoke-efootball" for p in pools), "pools có pool = slug game nối farm", pools)
    pool = gw.pool("smoke-efootball")
    ok([f["key"] for f in pool["login_fields"]] == ["email", "password"] and pool["packages"][0]["code"] == "coins_smoke"
       and pool["packages"][0]["prices"]["JPY"]["amount"] == 120000 and {r["when"] for r in pool["rules"]} >= {"logged_out", "login_success", "purchase_success"},
       "pool: ô đăng nhập = form đặt đơn, gói + giá JPY, luật", pool)

    s = gw.sync({"tool": {"app": "smoke", "mode": "desktop", "accepting": True}, "scripts_rev": "a" * 16,
                 "scripts": [{"uid": "g1:s1", "name": "Nạp", "mode": "orders", "pool": "smoke-efootball"}],
                 "devices": [{"name": "smoke-01", "status": "orders", "scripts": ["g1:s1"]}],
                 "wallets": [{"device": "smoke-01", "apple_account": "a@example.com", "currency": "JPY", "balance": 500000}]})
    ok(s.get("need_scripts") is False and isinstance(s.get("wallet_events"), list), "sync: nhận kịch bản + máy + ví", s)

    r = gw.claim("smoke-01", "smoke-efootball", {"currency": "JPY", "available": 500000, "applied": []})
    job = r.get("job") or {}
    jid = job.get("id")
    ok(job.get("ref") == order and job.get("login", {}).get("password") == "SmokePass!1" and job.get("wallet", {}).get("cost") == 120000
       and job["items"][0]["price_text"] == "¥1,200", "claim: máy nhận đúng đơn, kèm đăng nhập + chi phí theo ví", r)
    r2 = gw.claim("smoke-01", "smoke-efootball", {"currency": "JPY", "available": 500000, "applied": []})
    ok(r2.get("resumed") is True and (r2.get("job") or {}).get("id") == jid, "claim lại khi còn giữ job → resumed đúng job", r2)
    # bản tool THỨ HAI dùng cùng khoá: không giành được máy, không thấy job của bản A
    gb = Gateway(url, setup["key"], install=B)
    sb = gb.sync({"tool": {"app": "smoke-b", "mode": "desktop"}, "scripts_rev": "b" * 16, "devices": [{"name": "smoke-01", "status": "orders"}], "wallets": []})
    ok([c.get("device") for c in sb.get("conflicts") or []] == ["smoke-01"], "bản B báo máy cùng tên → web nạp trả conflicts (máy thuộc bản A)", sb.get("conflicts"))
    try:
        gb.claim("smoke-01", "smoke-efootball", None)
        ok(False, "bản B xin đơn bằng máy của A → 409")
    except GatewayError as e:
        ok(e.status == 409 and e.error == "device_owned_elsewhere" and "bản tool khác" in e.vi(), "bản B xin đơn bằng máy của A → 409, câu báo tiếng Việt", e.vi())
    try:
        gb.job(jid)
        ok(False, "bản B xem job của A → 403")
    except GatewayError as e:
        ok(e.status == 403 and e.error == "job_other_install", "bản B xem / báo job của A → 403 job_other_install (không lộ đăng nhập của khách; khác «không có đơn»)", e.status)
    ok(gw.heartbeat([{"name": "smoke-01", "state": "busy", "job": jid}], [jid]).get("ok") is True, "heartbeat")
    ok(gw.progress(jid, "login", "mở game").get("status") == "running", "progress")
    o = gw.otp_request(jid, "first", "game đòi mã", attempt=1)
    ok(o.get("otp", {}).get("state") == "waiting", "xin OTP", o)
    ok(gw.otp_read(jid, wait=0).get("state") == "waiting", "chưa có mã → waiting")
    ok(json.loads(fixture("otp", order, "246810")).get("error") is None, "khách gửi mã ở trang đơn")
    rd = gw.otp_read(jid, wait=5)
    ok(rd.get("state") == "ready" and rd.get("otp") == "246810", "tool đọc được mã", rd)
    ok(gw.progress(jid, "purchasing").get("status") == "running", "tiến độ sau OTP")
    import cv2, numpy as np
    jpeg = cv2.imencode(".jpg", np.full((40, 60, 3), 200, np.uint8))[1].tobytes()
    try:
        up = gw.upload_image(jid, 1, "bill", jpeg)
        ok(up.get("ok") is True, "gửi ảnh bill JPEG", up)
    except GatewayError as e:
        ok(False, "gửi ảnh bill JPEG", e.vi())
    res = gw.result(jid, "done", "xong", items=[{"code": "coins_smoke", "qty_done": 1, "status": "done"}])
    ok(res.get("status") == "done", "báo done → done", res)
    try:
        gw.result(jid, "failed", "mâu thuẫn")
        ok(False, "báo failed sau done → 409")
    except GatewayError as e:
        ok(e.status == 409, "báo failed sau done → 409 (tool dừng, không gửi lại)", e.status)
    st = json.loads(fixture("status", order))
    ok(st["order"]["status"] == "completed" and st["order"]["password_kept"] is False and st["job"]["wallet_state"] == "charged"
       and st["job"]["otp_cleared"] in (1, "1", True) and [e["kind"] for e in st["events"]] == ["purchase"],
       "web nạp: đơn hoàn tất, mật khẩu khách đã xoá, OTP đã xoá, ví máy có sự kiện «mua»", st)
    sb2 = gb.sync({"tool": {"app": "smoke-b"}})
    ok(not [e for e in sb2.get("wallet_events") or [] if e.get("job") == jid], "bản B KHÔNG nhận tiền của đơn do bản A làm", sb2.get("wallet_events"))
    s2 = gw.sync({"tool": {"app": "smoke"}})
    ev = [e for e in s2.get("wallet_events") or [] if e.get("job") == jid]
    ok(len(ev) == 1 and ev[0]["d_balance"] == -120000, "sync trả sự kiện trừ ¥1.200 cho tool áp vào sổ ví", s2.get("wallet_events"))
    gb.sync({"wallet_acks": [e["id"] for e in ev]})
    ok([e for e in gw.sync({}).get("wallet_events") or [] if e.get("job") == jid], "bản B «ack» thay sự kiện của A → bị bỏ qua, A vẫn nhận")
    gw.sync({"wallet_acks": [e["id"] for e in ev]})
    ok(not [e for e in gw.sync({}).get("wallet_events") or [] if e.get("job") == jid], "ack xong không gửi lại")
    print("cleanup:", fixture("cleanup"))
    print(("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS) if FAIL == 0 else ("❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
