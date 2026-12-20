#!/usr/bin/env python3
"""
fake_shop.py — WEB NẠP GIẢ cho bài thử: máy chủ HTTP chạy trong tiến trình (thư viện chuẩn), phục vụ đúng hợp đồng `/api/tool/farm/*`
mà trang shop phục vụ cho tool (cùng hợp đồng với Topup Gateway cũ). Trạng thái nằm trong bộ nhớ.

Ngữ nghĩa chép theo mã PHP của shop (nguồn chuẩn — đọc khi cần đối chiếu):
  app/Repositories/FarmJobRepository.php   claim / nhận lại đơn đang giữ / kiểm ví, view + tên trạng thái, nhịp tim, tiến độ, OTP, ảnh, kết quả
  app/Repositories/FarmSyncRepository.php  sync: danh mục kịch bản (scripts_rev / need_scripts), máy, ví, wallet_events / wallet_acks
  app/Tools/FarmTool.php · FarmWallets.php pool nhìn từ API, báo giá theo loại tiền, ví không đủ, tiền của đơn (mua / tạm giữ / admin chốt)
  app/Controllers/FarmApiController.php    đường dẫn, khoá (401 / 429), mã bản tool bắt buộc (header X-Farm-Install, thiếu → 426), lỗi dạng
                                           {ok:false, error, message}. (Quyền sở hữu máy giữa NHIỀU bản tool không giả lập ở đây — kiểm ở test PHP của
                                           shop và bài thử thật với stack dev.)
  app/Repositories/ToolJobRepository.php   expireStale: job im lặng 30 phút → review (timeout)

Khác Topup Gateway cũ: không có API cho shop / webhook; mã job là chuỗi số; đơn không máy nào nhận thì KHÔNG «hết hạn» mà chỉ rơi khỏi
hàng đợi của tool (về xử lý tay); huỷ đơn đang chờ = admin chuyển sang xử lý tay; mã pool = slug của game; pool không giữ bước nào.

Đây là đồ giả cho bài thử, không phải sản phẩm: giữ ngắn, dễ đọc. Ngoài API của tool còn các hàm «phía shop / khách / admin» để bài thử
dựng tình huống và đọc kết quả (create_order, job, submit_otp, move_to_manual, force_timeout, resolve, set_price, device, wallet_events…).

    shop = FakeShop()
    shop.add_game("game-test", "Game test", rules=[...], packages=[...])
    h = shop.create_order("T-001", "a@example.com", "Mk#1", [{"code": "coin_1050", "qty": 2}])
    ... tool chạy với Gateway(shop.url, shop.key) ...
    shop.wait_job(h, ("done", "failed", "review"))
    shop.close()
"""
from __future__ import annotations
import json, re, threading, time, unicodedata
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIX = "/api/tool/farm"
TIMEOUT_MINUTES = 30            # ToolConnector::TIMEOUT_MINUTES — job im lặng chừng này → review (timeout)
MAX_WAIT_MINUTES = 30           # ToolConnector::MAX_WAIT_MINUTES — đơn chờ tool quá chừng này → không còn được giao (về xử lý tay)
OTP_WAIT_MAX = 25
IMAGE_MAX_BYTES = 5 * 1024 * 1024
IMAGE_MAX_SEQ = 30
MONEY_MAX = 10 ** 12            # trần số tiền ×100 (FarmMoney::MAX — chỉ cần đủ lớn)
RATE_MAX = 20                   # sai khoá chừng này lần (một IP) → 429
LIMIT_TYPES = ("multi", "once", "daily", "weekly", "monthly")
RULE_WHEN = ("logged_out", "login_success", "login_fail", "need_otp", "otp_wrong", "otp_expired", "purchase_success", "purchase_fail",
             "package_unavailable", "once_left")
STATUS = ("idle", "running", "orders", "paused", "hold", "manual", "offline")
PHASES = ("login", "otp", "nav", "purchase", "after", "finish")
_ID = r"[A-Za-z0-9_.-]{1,40}"


# ---------------------------------------------------------------------- tiện ích (giống FarmTool::clean / FarmMoney::currency)
def clean(v, n: int) -> str:
    """Bỏ ký tự điều khiển (\\p{C}), cắt khoảng trắng hai đầu, cắt độ dài. Không phải số / chữ / bool → chuỗi rỗng."""
    if isinstance(v, bool):
        v = "1" if v else ""
    elif not isinstance(v, (str, int, float)):
        return ""
    s = "".join(c for c in str(v) if not unicodedata.category(c).startswith("C"))
    return s.strip()[:n]


def currency(v):
    c = str(v).strip().upper().replace(".", "") if isinstance(v, (str, int, float)) and not isinstance(v, bool) else ""
    ok = 1 <= len(c) <= 6 and all(ch.isalpha() or unicodedata.category(ch) == "Sc" for ch in c)
    return c if ok else None


def mask(acc: str) -> str:
    acc = (acc or "").strip()
    at = acc.rfind("@")
    if at > 0:
        return acc[0] + "***" + acc[at:]
    return "*" * len(acc) if len(acc) <= 4 else acc[:2] + "***" + acc[-2:]


def iso(t):
    return None if t is None else time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _image_type(b: bytes):
    """Kiểm THẬT là ảnh PNG / JPEG / WEBP (như getimagesizefromstring) — chỉ xét chữ ký đầu tệp."""
    if b.startswith(b"\x89PNG\r\n\x1a\n") and len(b) > 24:
        return "png"
    if b.startswith(b"\xff\xd8\xff") and len(b) > 4:
        return "jpg"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


class ApiError(Exception):
    def __init__(self, code, error, message="", **extra):
        super().__init__(error)
        self.code, self.body = code, dict({"ok": False, "error": error, "message": message}, **extra)


# ====================================================================== web nạp giả
class FakeShop:
    def __init__(self, key: str = "farm_test_0123456789abcdef"):
        self.key = key
        self.installs = set()                               # các mã bản tool đã gọi (header X-Farm-Install)
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)       # báo cho lượt chờ OTP: khách vừa nhập mã / đơn vừa đổi
        self.shift = 0.0                                    # dời đồng hồ của web nạp (giây) — để thử «quá hạn» mà không phải chờ thật
        self.paused = False                                 # admin tạm dừng tool farm
        self.games, self.orders, self.jobs = {}, {}, {}
        self.devices, self.scripts, self.info = {}, {}, {}
        self.events, self.wallets, self.logs = [], {}, []
        self.fails = {}                                     # ip -> số lần sai khoá
        self._oid, self._jid, self._eid, self._img = 1000, 0, 0, 0
        self.calls = []                                     # (method, path) mọi lần gọi API — để bài thử soi nếu cần
        shop = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                shop._serve(self, "GET")

            def do_POST(self):
                shop._serve(self, "POST")

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    legacy_otp = False              # True = web nạp bản CŨ: không trả `max`, không ghi «otp_relogin» khi đang chờ mã quá hạn

    def now(self) -> float:
        return time.time() + self.shift

    # ------------------------------------------------------------------ HTTP
    def _serve(self, h, method):
        u = urllib.parse.urlsplit(h.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        n = int(h.headers.get("Content-Length") or 0)
        raw = h.rfile.read(n) if n > 0 else b""
        try:
            code, out = self._route(method, u.path, q, raw, h.headers, h.client_address[0])
        except ApiError as e:
            code, out = e.code, e.body
        except Exception as e:                              # lỗi của chính đồ giả → 500 như máy chủ thật (tool gửi lại được)
            code, out = 500, {"ok": False, "error": "server_error", "message": "Lỗi máy chủ (đồ giả): %r" % e}
        data = json.dumps(out, ensure_ascii=False).encode("utf-8")
        h.send_response(code)
        h.send_header("Content-Type", "application/json; charset=utf-8")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)

    def _route(self, method, path, q, raw, headers, ip):
        self.calls.append((method, path))
        if not path.startswith(PREFIX + "/"):
            raise ApiError(404, "not_found", "Không có API này.")
        parts = path[len(PREFIX) + 1:].split("/")
        routes = {
            ("GET", ("ping",)): lambda: (200, {"ok": True, "paused": self.paused, "server_time": iso(self.now())}),
            ("GET", ("pools",)): self.api_pools,
            ("POST", ("heartbeat",)): lambda: self.api_heartbeat(self._json(raw)),
            ("POST", ("sync",)): lambda: self.api_sync(self._json(raw, 1048576)),
            ("POST", ("claim",)): lambda: self.api_claim(self._json(raw)),
        }
        fn = routes.get((method, tuple(parts)))
        if fn is None and len(parts) == 2 and parts[0] == "pools" and method == "GET":
            fn = lambda: self.api_pool(urllib.parse.unquote(parts[1]))
        if fn is None and len(parts) >= 2 and parts[0] == "jobs":
            jid, rest = parts[1], tuple(parts[2:])
            wait = q.get("wait", "")
            seq = q.get("seq", "")
            fn = {
                ("GET", ()): lambda: (200, {"ok": True, "job": self.view(self._job404(jid), True, False)}),
                ("POST", ("progress",)): lambda: self.api_progress(self._job404(jid), self._json(raw)),
                ("POST", ("otp", "request")): lambda: self.api_otp_request(self._job404(jid), self._json(raw)),
                ("GET", ("otp",)): lambda: self.api_otp_read(jid, int(wait) if wait.isdigit() and len(wait) <= 3 else 0),
                ("POST", ("images",)): lambda: self.api_image(self._job404(jid), int(seq) if seq.isdigit() and len(seq) <= 3 else 0,
                                                              q.get("kind", "bill"), raw),
                ("POST", ("result",)): lambda: self.api_result(self._job404(jid), self._json(raw)),
            }.get((method, rest))
        if fn is None:
            raise ApiError(404, "not_found", "Không có API này.")
        self._auth(headers, ip)
        with self.lock:                                    # (lượt chờ OTP nhả khoá trong lúc chờ — Condition.wait)
            return fn()

    def _auth(self, headers, ip):
        bearer = (headers.get("Authorization") or "")
        bearer = bearer[7:].strip() if bearer.lower().startswith("bearer ") else ""
        with self.lock:
            if bearer and bearer == self.key:              # khoá ĐÚNG luôn qua (kể cả IP đang bị chặn)
                inst = str(headers.get("X-Farm-Install") or "").strip().lower()
                if not re.fullmatch(r"[0-9a-f]{32}", inst):
                    raise ApiError(426, "install_required", "Tool thiếu mã bản tool (header X-Farm-Install) — cập nhật tool iPhone Farm lên bản mới.")
                self.installs.add(inst)
                return
            if self.fails.get(ip, 0) >= RATE_MAX:
                raise ApiError(429, "rate_limited", "Sai khoá quá nhiều lần, thử lại sau.")
            self.fails[ip] = self.fails.get(ip, 0) + 1
        raise ApiError(401, "unauthorized", "Sai hoặc thiếu khoá tool (Authorization: Bearer …).")

    @staticmethod
    def _json(raw: bytes, mx: int = 65536) -> dict:
        if len(raw) > mx:
            raise ApiError(413, "too_large", "Thân yêu cầu quá lớn.")
        if not raw:
            return {}
        try:
            d = json.loads(raw.decode("utf-8"))
        except ValueError:
            d = None
        if not isinstance(d, dict):
            raise ApiError(400, "invalid_json", "Thân yêu cầu không phải JSON object.")
        return d

    def _job404(self, jid):
        with self.lock:
            j = self.jobs.get(int(jid)) if str(jid).isdigit() and len(str(jid)) <= 18 else None
            if j is None:
                raise ApiError(404, "job_not_found", "Không có đơn này.")
            return j

    # ------------------------------------------------------------------ cấu hình (phía admin shop)
    def add_game(self, slug, name, rules=(), otp=None, require_image=True, currencies=(), packages=(), active=True,
                 fields=None):
        """Game nối tool farm = một pool (mã pool = slug). `packages`: [{code, name, ocr_text, price_text, limit_type, max_qty, active,
        prices: {CUR: {amount, display}}}]. `fields`: ô đăng nhập của form đặt đơn (mặc định username + password)."""
        o = {"enabled": True, "timeout": 300, "max_requests": 3, "hint": "Mã xác thực gửi về email / số điện thoại của tài khoản game."}
        o.update(otp or {})
        o["timeout"] = max(30, min(1800, int(o["timeout"])))
        o["max_requests"] = max(1, min(10, int(o["max_requests"])))
        with self.lock:
            self.games[slug] = {
                "slug": slug, "name": name, "active": active, "require_image": bool(require_image), "otp": o,
                "rules": [{"when": r["when"], "value": r["value"], "note": r.get("note", "")} for r in rules
                          if r.get("when") in RULE_WHEN and str(r.get("value") or "").strip()],
                "currencies": [c for c in (currency(x) for x in currencies) if c],
                "fields": fields or [
                    {"key": "username", "label": "Tài khoản", "type": "text", "required": True, "secret": False, "hint": "", "options": []},
                    {"key": "password", "label": "Mật khẩu", "type": "password", "required": True, "secret": True, "hint": "", "options": []}],
                "packages": {},
            }
            for p in packages:
                self.games[slug]["packages"][p["code"]] = {
                    "code": p["code"], "name": p.get("name", p["code"]), "ocr_text": p.get("ocr_text", ""), "price_text": p.get("price_text", ""),
                    "limit_type": p.get("limit_type") if p.get("limit_type") in LIMIT_TYPES else "multi", "max_qty": int(p.get("max_qty") or 0),
                    "active": p.get("active", True), "sold_out": False, "prices": dict(p.get("prices") or {})}

    def set_price(self, pool, code, cur, amount, display):
        """Admin khai giá gói ở một loại tiền (×100) + chữ giá như App Store của vùng đó hiện."""
        with self.lock:
            self.games[pool]["packages"][code]["prices"][currency(cur)] = {"amount": int(amount), "display": display}

    def clear_price(self, pool, code, cur):
        with self.lock:
            self.games[pool]["packages"][code]["prices"].pop(currency(cur), None)

    def _packages(self, game):
        return [p for p in game["packages"].values() if p["active"]]

    # ------------------------------------------------------------------ phía khách / shop
    def create_order(self, ref, username, password, items, pool="game-test") -> str:
        """Khách đặt + thanh toán một đơn nạp game → đơn nằm chờ tool (thay `new_job` của gateway cũ). Trả mã đơn (handle) để theo dõi."""
        with self.lock:
            if pool not in self.games:
                raise ValueError("không có game «%s»" % pool)
            self._oid += 1
            self.orders[self._oid] = {"id": self._oid, "code": ref, "game": pool, "status": "pending", "mode": None,
                                      "login": {"username": username, "password": password},
                                      "items": [{"code": it["code"], "qty": int(it.get("qty", 1))} for it in items],
                                      "created_at": self.now()}
            return str(self._oid)

    def _order(self, handle):
        return self.orders[int(handle)]

    def _job_of(self, order_id):
        return next((j for j in self.jobs.values() if j["order_id"] == order_id), None)

    def job_id(self, handle):
        """Mã job tool nhìn thấy (chuỗi số) của một đơn — None khi chưa máy nào nhận."""
        with self.lock:
            j = self._job_of(int(handle))
            return str(j["id"]) if j else None

    def job(self, handle) -> dict:
        """Đơn nhìn từ phía shop/admin: chưa máy nào nhận → status «queued» (còn trong hàng đợi của tool) hoặc «manual» (đã rơi khỏi hàng đợi:
        admin chuyển xử lý tay / chờ quá lâu); máy đã nhận → đúng view của job (claimed / running / need_otp / done / failed / review)."""
        with self.lock:
            o = self._order(handle)
            j = self._job_of(o["id"])
            if j is None:
                st = "queued" if self._awaiting(o) else "manual"
                return {"id": None, "ref": o["code"], "pool": o["game"], "status": st, "message": None, "device": None,
                        "otp": {"state": None, "seq": 0}, "items": [dict(i) for i in o["items"]], "result": None, "images": []}
            return self.view(j)

    def wait_job(self, handle, statuses, timeout=40):
        end = time.time() + timeout
        j = self.job(handle)
        while j["status"] not in statuses and time.time() < end:
            time.sleep(0.1)
            j = self.job(handle)
        return j

    def submit_otp(self, handle, otp):
        """Khách (trang đơn) nhập OTP cho lần tool đang xin. Trả None hoặc câu lỗi (FarmJobRepository::submitOtp)."""
        otp = re.sub(r"\s+", "", str(otp))
        if not re.fullmatch(r"[A-Za-z0-9]{3,12}", otp):
            return "Mã xác minh gồm 3–12 chữ / số."
        with self.lock:
            j = self._job_of(int(handle))
            if j is None or j["status"] != "sent" or j["otp_state"] != "waiting":
                return "Đơn không ở bước chờ mã xác minh (máy chưa xin, hoặc đã nhận mã)."
            if j["otp_deadline"] is not None and self.now() > j["otp_deadline"]:
                return "Đã quá hạn nhập mã của lần này — máy sẽ xin lại nếu cần."
            j.update(otp_enc=otp, otp_state="submitted")
            self._log(j["order_id"], "tool_otp_submitted", "Khách đã gửi mã xác minh (lần %d)." % j["otp_seq"])
            self.changed.notify_all()
        return None

    def move_to_manual(self, handle) -> bool:
        """Admin chuyển đơn CHƯA giao cho tool sang «xử lý tay» → đơn rơi khỏi hàng đợi của tool (thay «huỷ đơn» của gateway cũ).
        False khi đơn đã từng được giao cho tool (mỗi đơn chỉ giao một lần — không đổi được nữa)."""
        with self.lock:
            o = self._order(handle)
            if self._job_of(o["id"]) is not None:
                return False
            o["mode"] = "manual"
            return True

    def move_all_queued_to_manual(self):
        with self.lock:
            for o in self.orders.values():
                if self._awaiting(o):
                    o["mode"] = "manual"

    def force_timeout(self, handle) -> bool:
        """Như tool im lặng quá 30 phút về job này: lượt quét quá hạn chuyển job đang làm sang review (timeout). True nếu đã chuyển."""
        with self.lock:
            j = self._job_of(int(handle))
            if j is None or j["status"] != "sent":
                return False
            j["seen_at"] = self.now() - TIMEOUT_MINUTES * 60 - 1
            return self.expire_stale() > 0

    def resolve(self, handle, action, charge=None, note=""):
        """Admin chốt job đang review: «done» (đã nạp đủ, trừ ví `charge` ×100 — None = đúng chi phí) / «manual» (chưa nạp, nhả tạm giữ)."""
        with self.lock:
            j = self._job_of(int(handle))
            if j is None or j["status"] != "review":
                raise ValueError("Job này không còn ở trạng thái chờ đối soát.")
            o = self.orders[j["order_id"]]
            to = "done" if action == "done" else "failed"
            j.update(otp_enc=None, stage=to, resolved_by="admin", finished_at=self.now(), status=to)
            self._device_free(j["device"])
            if j.get("wallet_state") == "held":
                self._wallet_resolve(j, to, j["cost"] if charge is None else int(charge), note, "admin:1")
            if to == "done":
                self._complete(o)
            else:
                o["status"] = "pending"
            self._log(o["id"], "tool_resolved", "Quản trị đối soát: " + ("ĐÃ nạp đủ" if to == "done" else "CHƯA nạp"))

    def secrets_cleared(self, handle) -> bool:
        """Đơn đã kết thúc: mật khẩu khách đã bị xoá khỏi đơn và mã OTP đã bị bỏ khỏi job."""
        with self.lock:
            o = self._order(handle)
            j = self._job_of(o["id"])
            return "password" not in o["login"] and (j is None or j["otp_enc"] is None)

    def late_reports(self, handle) -> list:
        with self.lock:
            return [m for (oid, act, m) in self.logs if oid == int(handle) and act == "tool_late"]

    def order_log(self, handle) -> list:
        with self.lock:
            return [(act, m) for (oid, act, m) in self.logs if oid == int(handle)]

    def device(self, name):
        with self.lock:
            d = self.devices.get(name)
            return dict(d) if d else None

    def wallet_events(self, handle=None, unacked=False) -> list:
        with self.lock:
            jid = None if handle is None else (self._job_of(int(handle)) or {}).get("id")
            return [dict(e) for e in self.events if (handle is None or e["job_id"] == jid) and (not unacked or e["acked_at"] is None)]

    def wallet_mirror(self, device):
        with self.lock:
            w = self.wallets.get(device)
            return dict(w) if w else None

    def tool_info(self) -> dict:
        with self.lock:
            return dict(self.info)

    def catalog(self) -> list:
        with self.lock:
            return [dict(self.scripts[u]) for u in sorted(self.scripts)]

    def forget_scripts(self):
        """Như web nạp vừa mất danh mục kịch bản (cài lại CSDL): lần sync sau phải đòi lại (need_scripts)."""
        with self.lock:
            self.info.pop("scripts_rev", None)
            self.scripts.clear()

    # ------------------------------------------------------------------ máy
    def _device_touch(self, name, pool, state, job_id):
        d = self.devices.setdefault(name, {"name": name, "status": None, "synced_at": None})
        d.update(pool_code=pool, state=state, job_id=job_id, last_seen_at=self.now())

    def _device_free(self, name):
        if name and name in self.devices:
            self.devices[name].update(state="free", job_id=None)

    def _log(self, order_id, action, message):
        self.logs.append((order_id, action, message))

    # ------------------------------------------------------------------ pool
    def _pool_view(self, g):
        packages = []
        for p in self._packages(g):
            mx = 1 if p["limit_type"] != "multi" else (p["max_qty"] if p["max_qty"] > 0 else 99)
            packages.append({"code": p["code"], "name": p["name"], "limit_type": p["limit_type"], "max_qty": mx, "ocr_text": p["ocr_text"],
                             "price_text": p["price_text"], "prices": {c: v for c, v in sorted(p["prices"].items()) if c in g["currencies"]},
                             "sold_out": p["sold_out"]})
        return {"code": g["slug"], "name": g["name"], "game": g["name"], "active": g["active"], "login_fields": [dict(f) for f in g["fields"]],
                "otp": dict(g["otp"]), "packages": packages, "currencies": list(g["currencies"]), "rules": [dict(r) for r in g["rules"]],
                "require_image": g["require_image"]}

    def api_pools(self):
        return 200, {"ok": True, "pools": [{"code": g["slug"], "name": g["name"], "game": g["name"], "active": g["active"],
                                            "packages": len(self._packages(g))} for g in self.games.values()]}

    def api_pool(self, code):
        g = self.games.get(code.strip().lower())
        if g is None:
            raise ApiError(404, "pool_not_found", "Không có pool này (game chưa nối tool iPhone Farm).")
        return 200, {"ok": True, "pool": self._pool_view(g)}

    # ------------------------------------------------------------------ claim
    def _awaiting(self, o) -> bool:
        """Đơn còn nằm trong hàng đợi của tool (ToolJobRepository::sqlAwaiting): chờ xử lý, không bị kéo về tay, CHƯA từng có job, chưa chờ quá lâu."""
        return (o["status"] == "pending" and o["mode"] != "manual" and self._job_of(o["id"]) is None
                and o["created_at"] > self.now() - MAX_WAIT_MINUTES * 60)

    def api_claim(self, body):
        device = clean(body.get("device"), 80)
        if not device:
            raise ApiError(422, "missing_device", "Thiếu device (tên máy).")
        g = self.games.get(str(body.get("pool") or "").strip().lower()) if isinstance(body.get("pool"), (str, int)) else None
        if g is None:
            raise ApiError(404, "pool_not_found", "Không có pool này (game chưa nối tool iPhone Farm).")
        self.expire_stale()
        held = next((j for j in sorted(self.jobs.values(), key=lambda x: x["id"]) if j["device"] == device and j["status"] == "sent"), None)
        if held is not None:                               # máy còn giữ một job chưa xong (tool khởi động lại / mất phản hồi) → trả lại đúng job đó
            held["seen_at"] = self.now()
            self._device_touch(device, g["slug"], "busy", held["id"])
            return 200, {"ok": True, "paused": False, "resumed": True, "job": self.view(held, True, True)}
        self._device_touch(device, g["slug"], "free", None)
        if self.paused:
            return 200, {"ok": True, "paused": True, "job": None}
        wallet = None
        if body.get("wallet") is not None:
            tw = body["wallet"] if isinstance(body["wallet"], dict) else {}
            cur, av = currency(tw.get("currency", "")), tw.get("available")
            if cur is None or not is_int(av) or abs(av) > MONEY_MAX:
                raise ApiError(422, "invalid_wallet", "wallet phải là {currency: nhãn loại tiền (vd JPY, ¥, kr), available: số nguyên ×100}.")
            applied = list(tw.get("applied") or [])[-500:] if isinstance(tw.get("applied"), list) else []
            wallet = {"currency": cur, "available": av + self._pending_effect(device, cur, applied)}
        cands = sorted((o for o in self.orders.values() if o["game"] == g["slug"] and self._awaiting(o)), key=lambda o: (o["created_at"], o["id"]))
        skipped = {}
        for o in cands[:100 if wallet is not None else 10]:
            r = self._dispatch(o, g, device, wallet)
            if "job" in r:
                self._device_touch(device, g["slug"], "busy", r["job"]["id"])
                return 200, {"ok": True, "paused": False, "job": self.view(r["job"], True, True)}
            if "short" in r:
                skipped.setdefault(r["short"][0], []).append(r["short"][1])
        if wallet is not None and skipped:                 # có đơn nhưng ví của máy này không trả được → để máy khác nhận
            return 200, {"ok": True, "paused": False, "job": None, "wallet_short": self._short_info(wallet, skipped)}
        return 200, {"ok": True, "paused": False, "job": None}

    def _build(self, g, o):
        """Việc cho máy từ đơn (FarmJobRepository::build): gói của tool, kiểm ô đăng nhập, định danh tài khoản cho gói «1 lần»."""
        if not o["items"]:
            return None, "Đơn không có dòng gói nào.", None
        by = {}
        for it in o["items"]:
            p = g["packages"].get(it["code"])
            if p is None or not p["active"]:
                return None, "Gói «%s» chưa gắn với gói của tool." % it["code"], None
            if it["qty"] < 1:
                return None, "Số lượng gói không hợp lệ.", None
            row = by.setdefault(p["code"], {"code": p["code"], "name": p["name"], "qty": 0, "ocr_text": p["ocr_text"],
                                            "price_text": p["price_text"], "limit_type": p["limit_type"]})
            row["qty"] += it["qty"]
        for it in by.values():
            if it["limit_type"] != "multi" and it["qty"] > 1:
                return None, "Gói «%s» chỉ mua được 1 lần mỗi đơn." % it["name"], None
        identity = ""
        for f in g["fields"]:
            v = str(o["login"].get(f["key"]) or "").strip()
            if f["required"] and not v:
                return None, "Đơn thiếu ô «%s» (tool cần để đăng nhập)." % f["label"], None
            if not identity and not f["secret"] and f["required"] and f["type"] != "select" and v:
                identity = v.lower()
        return list(by.values()), "", (g["slug"] + ":" + identity) if identity else None

    def _bought_once(self, account_key, items, order_id):
        want = {it["code"]: it["name"] for it in items if it["limit_type"] == "once"}
        for j in self.jobs.values():
            if j["account_key"] == account_key and j["order_id"] != order_id and j["status"] in ("sent", "review", "done"):
                for it in j["payload"]["items"]:
                    if it["code"] in want:
                        return want[it["code"]]
        return None

    def _dispatch(self, o, g, device, wallet):
        def skip(why):
            self._new_job(o, status="skipped", message=why[:500], finished_at=self.now())
            self._log(o["id"], "tool_skipped", "Tool iPhone Farm bỏ qua đơn: " + why + " Đơn ở lại hàng chờ để xử lý tay.")
            return {}
        items, why, account_key = self._build(g, o)
        if items is None:
            return skip(why)
        if account_key is not None:
            hit = self._bought_once(account_key, items, o["id"])
            if hit is not None:
                return skip("Tài khoản game này đã mua gói «%s» ở một đơn khác — gói chỉ mua được 1 lần / tài khoản." % hit)
        cost = None
        if wallet is not None:
            q = self._quote(items, wallet["currency"], g)
            if q["missing"]:
                return {"short": ("no_price", q)}
            if q["cost"] > wallet["available"]:
                return {"short": ("insufficient", q)}
            items, cost = q["items"], q["cost"]
        j = self._new_job(o, status="sent", device=device, stage="claimed", payload={"pool": g["slug"], "items": items},
                          account_key=account_key, currency=wallet["currency"] if wallet else None, cost=cost,
                          sent_at=self.now(), seen_at=self.now())
        o["status"] = "processing"
        self._log(o["id"], "tool_sent", "Đã giao cho máy «%s» (job #%d)." % (device, j["id"]))
        return {"job": j}

    def _new_job(self, o, **kw):
        self._jid += 1
        j = {"id": self._jid, "order_id": o["id"], "status": None, "device": None, "stage": None, "payload": {"pool": o["game"], "items": []},
             "account_key": None, "currency": None, "cost": None, "otp_state": None, "otp_seq": 0, "otp_enc": None, "otp_deadline": None,
             "otp_message": None, "message": None, "review_reason": None, "result": None, "images": {}, "late_report": None,
             "wallet_state": None, "resolved_by": None, "sent_at": None, "seen_at": None, "finished_at": None, "created_at": self.now()}
        j.update(kw)
        self.jobs[j["id"]] = j
        return j

    # ------------------------------------------------------------------ view
    @staticmethod
    def api_status(j) -> str:
        if j["status"] != "sent":
            return "failed" if j["status"] == "skipped" else j["status"]
        if j["otp_state"] in ("waiting", "submitted"):
            return "need_otp"
        return "claimed" if j["stage"] in (None, "", "claimed") else "running"

    def view(self, j, for_tool=False, with_login=False) -> dict:
        o = self.orders.get(j["order_id"])
        items = []
        for it in j["payload"]["items"]:
            row = {"code": it["code"], "name": it["name"], "qty": it["qty"]}
            if for_tool:
                row.update(ocr_text=it.get("ocr_text", ""), price_text=it.get("price_display") or it.get("price_text", ""),
                           limit_type=it.get("limit_type", "multi"))
                if "price" in it:
                    row.update(price=it["price"], currency=it.get("currency", ""))
            items.append(row)
        out = {"id": str(j["id"]), "ref": o["code"] if o else "", "pool": j["payload"]["pool"], "status": self.api_status(j),
               "stage": j["stage"], "message": j["message"], "review_reason": j["review_reason"], "device": j["device"],
               "otp": {"state": j["otp_state"], "seq": j["otp_seq"], "deadline": iso(j["otp_deadline"]), "message": j["otp_message"]},
               "items": items, "result": j["result"] or None,
               "images": [{"seq": s, "kind": im["kind"], "url": im["url"]} for s, im in sorted(j["images"].items())],
               "created_at": iso(j["created_at"]), "claimed_at": iso(j["sent_at"]), "finished_at": iso(j["finished_at"])}
        if for_tool and j["currency"] and j["device"]:
            out["wallet"] = {"source": "tool", "currency": j["currency"], "cost": j["cost"]}
        if with_login:                                     # chỉ job máy ĐANG làm mới kèm thông tin đăng nhập
            out["login"] = dict(o["login"]) if j["status"] == "sent" and o else {}
        return out

    # ------------------------------------------------------------------ nhịp tim, tiến độ
    def api_heartbeat(self, body):
        devs = body.get("devices") if isinstance(body.get("devices"), list) else []
        for d in devs[:200]:
            if not isinstance(d, dict):
                continue
            name = clean(d.get("name"), 80)
            if not name:
                continue
            job = clean(d.get("job"), 20)
            self._device_touch(name, clean(d.get("pool"), 60) or None, "busy" if d.get("state") == "busy" else "free",
                               int(job) if job.isdigit() else None)
        act = body.get("active") if isinstance(body.get("active"), list) else []
        for v in act[:100]:
            v = str(v) if is_int(v) else (v.strip() if isinstance(v, str) else "")
            if v.isdigit() and len(v) <= 18 and int(v) in self.jobs and self.jobs[int(v)]["status"] == "sent":
                self.jobs[int(v)]["seen_at"] = self.now()  # máy còn giữ job này → không bị coi là im lặng
        self.expire_stale()
        return 200, {"ok": True, "server_time": iso(self.now())}

    def api_progress(self, j, body):
        stage = clean(body.get("stage"), 40).lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", stage):
            raise ApiError(422, "invalid_stage", "stage gồm chữ thường/số/_ (vd login, logged_in, purchasing).")
        msg = clean(body.get("message"), 300)
        # đang chờ mã mà ĐÃ QUÁ HẠN (khách không kịp nhập): tool báo «otp_relogin» (đăng nhập lại lấy mã mới) thì ghi nhận được — web bản cũ
        # (self.legacy_otp) bỏ qua, chỉ ghi nhận còn sống
        late = (not self.legacy_otp and j["otp_state"] == "waiting" and j["otp_deadline"] is not None and self.now() > j["otp_deadline"])
        if j["status"] == "sent" and (j["otp_state"] in (None, "read") or late):
            if stage != j["stage"]:
                self._log(j["order_id"], "tool_progress", "Máy «%s»: %s%s" % (j["device"], stage, (" — " + msg) if msg else ""))
            j.update(stage=stage, message=msg or None, seen_at=self.now())
            return 200, {"ok": True, "status": "running"}
        if j["status"] == "sent":                          # đang chờ OTP: chỉ ghi nhận còn sống
            j["seen_at"] = self.now()
            return 200, {"ok": True, "status": self.api_status(j)}
        raise ApiError(409, "conflict", "Đơn đã kết thúc hoặc không còn do máy này giữ.", status=self.api_status(j))

    # ------------------------------------------------------------------ OTP
    def api_otp_request(self, j, body):
        otp = self.games[self.orders[j["order_id"]]["game"]]["otp"]
        if not otp["enabled"]:
            raise ApiError(409, "otp_disabled", "Pool này không bật OTP.")
        if j["status"] != "sent":
            raise ApiError(409, "conflict", "Đơn đã kết thúc.", status=self.api_status(j))
        a = body.get("attempt")
        attempt = int(a) if is_int(a) or (isinstance(a, str) and a.isdigit()) else 0
        if 1 <= attempt <= j["otp_seq"] and j["otp_state"] in ("waiting", "submitted"):
            j["seen_at"] = self.now()                      # tool gửi lại lần xin đã được ghi nhận → không tính thêm lượt
            return 200, {"ok": True, "replayed": True, "otp": self._otp_view(j["otp_state"], j["otp_seq"], j["otp_deadline"], otp)}
        if j["otp_seq"] >= otp["max_requests"]:
            raise ApiError(409, "otp_limit", "Đã xin OTP đủ %d lần cho đơn này." % otp["max_requests"], max=otp["max_requests"])
        msg = clean(body.get("message"), 300)
        deadline = self.now() + otp["timeout"]
        j.update(otp_state="waiting", otp_seq=j["otp_seq"] + 1, otp_enc=None, otp_deadline=deadline, otp_message=msg or None, stage="otp",
                 seen_at=self.now())
        self._log(j["order_id"], "tool_otp", "Tool xin mã xác minh (OTP) lần %d." % j["otp_seq"])
        self.changed.notify_all()
        return 200, {"ok": True, "otp": self._otp_view("waiting", j["otp_seq"], deadline, otp)}

    def _otp_view(self, state, seq, deadline, otp) -> dict:
        """Trạng thái lần xin OTP trả cho tool. `max` (số lần xin tối đa của đơn) có từ bản web biết «đăng nhập lại lấy mã mới»; web bản cũ
        (self.legacy_otp) không trả."""
        v = {"state": state, "seq": seq, "deadline": iso(deadline), "timeout": otp["timeout"]}
        if not self.legacy_otp:
            v["max"] = otp["max_requests"]
        return v

    def api_otp_read(self, jid, wait):
        """Lấy OTP khách vừa nhập, chờ tối đa `wait` giây (≤ 25). Lần đọc đầu đổi trạng thái sang «đã đọc»; đọc lại trả đúng mã cũ."""
        until = time.time() + max(0, min(OTP_WAIT_MAX, wait))
        with self.changed:
            while True:
                j = self._job404(jid)
                if j["status"] == "sent":
                    j["seen_at"] = self.now()
                if j["otp_enc"] is not None and j["otp_state"] in ("submitted", "read"):
                    if j["otp_state"] == "submitted" and j["status"] == "sent":
                        j.update(otp_state="read", stage="otp_entered")
                        self._log(j["order_id"], "tool_otp_read", "Máy đã lấy mã xác minh lần %d." % j["otp_seq"])
                    return 200, {"ok": True, "state": "ready", "otp": j["otp_enc"], "seq": j["otp_seq"]}
                if j["status"] != "sent" or j["otp_state"] != "waiting":
                    return 200, {"ok": True, "state": "none", "status": self.api_status(j)}
                if j["otp_deadline"] is not None and self.now() > j["otp_deadline"]:
                    return 200, {"ok": True, "state": "expired", "seq": j["otp_seq"]}
                left = until - time.time()
                if left <= 0:
                    return 200, {"ok": True, "state": "waiting", "seq": j["otp_seq"], "deadline": iso(j["otp_deadline"])}
                self.changed.wait(min(left, 0.2))

    # ------------------------------------------------------------------ ảnh
    @staticmethod
    def _accepts_evidence(j) -> bool:
        """Còn nhận ảnh / lời báo: đang làm, hoặc chờ đối soát VÌ QUÁ HẠN mà admin chưa chốt (ảnh muộn = bằng chứng)."""
        return j["status"] == "sent" or (j["status"] == "review" and j["review_reason"] == "timeout" and j["resolved_by"] is None)

    def api_image(self, j, seq, kind, data):
        if not 1 <= seq <= IMAGE_MAX_SEQ:
            raise ApiError(422, "invalid_seq", "seq phải trong 1..%d." % IMAGE_MAX_SEQ)
        kind = kind if kind in ("bill", "screenshot", "error") else "bill"
        if not self._accepts_evidence(j):
            raise ApiError(409, "conflict", "Đơn không còn nhận ảnh (gửi ảnh TRƯỚC khi báo kết quả).", status=self.api_status(j))
        if not data or len(data) > IMAGE_MAX_BYTES:
            raise ApiError(413, "too_large", "Ảnh rỗng hoặc lớn hơn 5 MB.")
        ext = _image_type(data)
        if ext is None:
            raise ApiError(415, "not_image", "Không phải ảnh PNG / JPEG / WEBP hợp lệ.")
        self._img += 1
        url = "/files/tool-farm/%08x.%s" % (self._img, ext)
        j["images"][seq] = {"kind": kind, "url": url, "size": len(data)}
        if j["status"] == "sent":
            j["seen_at"] = self.now()
        return 200, {"ok": True, "seq": seq, "url": url}

    # ------------------------------------------------------------------ kết quả
    def api_result(self, j, body):
        """Kết quả cuối của máy — idempotent: cùng kết quả cho job đã chốt → 200; mâu thuẫn → 409.
        sent+done → done (pool bắt buộc ảnh mà chưa có ảnh → review no_bill) · sent+failed → failed (đơn về xử lý tay) · sent+review → review ·
        review (quá hạn, chưa chốt) + bất kỳ → lưu lời báo muộn, không đổi gì (failed → 409)."""
        res = body.get("result") if isinstance(body.get("result"), str) else ""
        if res not in ("done", "failed", "review"):
            raise ApiError(422, "invalid_result", "result phải là done | failed | review.")
        msg = clean(body.get("message"), 500)
        items = []
        for it in (body.get("items") if isinstance(body.get("items"), list) else [])[:30]:
            if isinstance(it, dict):
                q = it.get("qty_done")
                items.append({"code": clean(it.get("code"), 60), "qty_done": max(0, min(1000, int(q) if is_int(q) or isinstance(q, float) else 0)),
                              "status": it.get("status") if it.get("status") in ("done", "unavailable", "failed", "skipped") else "done",
                              "message": clean(it.get("message"), 200)})
        o = self.orders[j["order_id"]]
        st = j["status"]
        conflict = ApiError(409, "conflict", "Mâu thuẫn với kết quả đã chốt.", status=self.api_status(j))
        if st in ("done", "failed"):
            if res != st:
                raise conflict
            out = {"ok": True, "status": st}
        elif st == "skipped":
            raise conflict
        elif st == "review":
            if self._accepts_evidence(j):
                per = ", ".join("%s %s %d" % (i["code"], i["status"], i["qty_done"]) for i in items)
                late = ("Tool báo muộn: " + res + ((" — " + msg) if msg else "") + ((" [" + per + "]") if per else ""))[:700]
                if late != (j["late_report"] or ""):
                    j["late_report"] = late
                    self._log(o["id"], "tool_late", late + ". Đơn vẫn chờ đối soát.")
            if res == "failed":
                raise conflict
            out = {"ok": True, "status": "review"}
        else:                                              # st == "sent"
            base = {"result": items or None, "otp_enc": None}
            no_bill = not any(im["kind"] == "bill" for im in j["images"].values())      # chỉ ảnh BILL mới là bằng chứng đã nạp
            if res == "review" or (res == "done" and self.games[o["game"]]["require_image"] and no_bill):
                reason, why = ("tool", msg or "Tool không chắc đã nạp xong hay chưa.") if res == "review" else \
                    ("no_bill", "Tool báo đã nạp xong nhưng không gửi ảnh bill nào" + ((" (" + msg + ")") if msg else "") + ".")
                j.update(base, status="review", stage="review", review_reason=reason, message=why[:500], seen_at=self.now())
                self._settle(j, "review", [], "tool")
                self._log(o["id"], "tool_review", "Tool iPhone Farm: chờ đối soát — " + why)
                out = {"ok": True, "status": "review"}
            elif res == "failed":
                j.update(base, status="failed", stage="failed", message=msg or None, finished_at=self.now())
                self._settle(j, "failed", items, "tool")
                o["status"] = "pending"                    # đơn về hàng chờ để xử lý tay (đã có job → không bao giờ giao lại cho tool)
                self._log(o["id"], "tool_failed", "Tool iPhone Farm báo CHƯA nạp" + ((": " + msg) if msg else "") + ".")
                out = {"ok": True, "status": "failed"}
            else:
                j.update(base, status="done", stage="done", message=msg or None, finished_at=self.now())
                self._settle(j, "done", items, "tool")
                self._complete(o)
                self._log(o["id"], "tool_done", "Tool iPhone Farm (máy «%s») đã nạp xong, %d ảnh." % (j["device"], len(j["images"])))
                out = {"ok": True, "status": "done"}
        self.changed.notify_all()
        if out.get("status") in ("done", "failed", "review"):
            self._device_free(j["device"])
        return 200, out

    def _complete(self, o):
        o["status"] = "completed"
        o["login"].pop("password", None)                   # đơn kết thúc → xoá mật khẩu game của khách khỏi đơn

    # ------------------------------------------------------------------ quá hạn
    def expire_stale(self, now=None) -> int:
        """Job `sent` im lặng quá 30 phút (seen_at) → review (timeout): tạm giữ ví, bỏ OTP, nhả máy. Không trả đơn về hàng chờ."""
        cutoff = (self.now() if now is None else now) - TIMEOUT_MINUTES * 60
        n = 0
        with self.lock:
            for j in sorted(self.jobs.values(), key=lambda x: x["id"]):
                if j["status"] == "sent" and (j["seen_at"] or j["sent_at"] or 0) < cutoff:
                    j.update(status="review", review_reason="timeout", stage="review", otp_enc=None,
                             message="Connector không nhắc tới job này suốt %d phút (tool không báo lại kết quả)." % TIMEOUT_MINUTES)
                    self._settle(j, "review", [], "system")
                    self._device_free(j["device"])
                    self._log(j["order_id"], "tool_review", "Tool nạp tự động: chờ đối soát — " + j["message"])
                    n += 1
            if n:
                self.changed.notify_all()
        return n

    # ------------------------------------------------------------------ ví (FarmWallets)
    def _quote(self, items, cur, g):
        cost, missing, out = 0, [], []
        for it in items:
            it = dict(it)
            p = (g["packages"].get(it["code"]) or {}).get("prices", {}).get(cur)
            if p is None or not str(p.get("display") or "").strip():
                missing.append(it["code"])
            else:
                it.update(price=p["amount"], currency=cur, price_display=p["display"])
                cost += it["qty"] * p["amount"]
            out.append(it)
        return {"cost": cost, "items": out, "missing": missing}

    @staticmethod
    def _short_info(base, skipped):
        if skipped.get("insufficient"):
            q = min(skipped["insufficient"], key=lambda x: x["cost"])
            codes = list(dict.fromkeys(i["code"] for i in q["items"]))
            return dict({"reason": "insufficient"}, **base, need=q["cost"], package_codes=codes)
        codes = []
        for q in skipped.get("no_price", []):
            for c in q["missing"]:
                if c not in codes:
                    codes.append(c)
        return dict({"reason": "no_price"}, **base, need=None, package_codes=codes)

    def _event(self, j, kind, d_balance, d_held, actor, note="", code=None, qty=None):
        self._eid += 1
        self.events.append({"id": self._eid, "device": j["device"], "job_id": j["id"], "kind": kind, "currency": j["currency"],
                            "d_balance": d_balance, "d_held": d_held, "package_code": code, "qty": qty, "note": note[:300],
                            "actor": actor[:60], "created_at": self.now(), "acked_at": None})

    def _pending_effect(self, device, cur, applied=()):
        ids = {v for v in applied if is_int(v) and v > 0}
        recent = self.now() - 120
        return sum(e["d_balance"] - e["d_held"] for e in self.events
                   if e["device"] == device and e["currency"] == cur and
                   (e["acked_at"] is None if not ids else ((e["acked_at"] is None or e["acked_at"] > recent) and e["id"] not in ids)))

    def _settle(self, j, new, reported, actor):
        """Tiền ví của job lúc đổi trạng thái: done → «mua» (số gói đã mua × đơn giá lúc giao); review → tạm giữ cả chi phí; failed → không trừ.
        Chỉ một lần cho mỗi job (wallet_state đổi có điều kiện) → báo muộn / gửi lại không tính tiền hai lần."""
        if not (j["currency"] and j["device"]) or j["wallet_state"] is not None:
            return
        j["wallet_state"] = {"done": "charged", "failed": "none"}.get(new, "held")
        if j["wallet_state"] == "held":
            self._event(j, "hold", 0, j["cost"], actor, "Tạm giữ cả chi phí đơn trong lúc chờ đối soát")
        elif j["wallet_state"] == "charged":
            done = {}
            for r in reported:
                done[r["code"]] = done.get(r["code"], 0) + max(0, int(r.get("qty_done") or 0))
            for it in j["payload"]["items"]:
                n = min(it["qty"], done.get(it["code"], 0)) if reported else it["qty"]
                if n > 0 and "price" in it:
                    self._event(j, "purchase", -n * it["price"], 0, actor, "Mua " + it["name"], it["code"], n)

    def _wallet_resolve(self, j, to, charge, note, actor):
        j["wallet_state"] = "charged" if to == "done" else "released"
        if to == "done":
            self._event(j, "charge", -charge, -j["cost"], actor, note or "Admin chốt «đã nạp» — trừ tiền đơn")
        else:
            self._event(j, "release", 0, -j["cost"], actor, note or "Admin chốt «chưa nạp» — nhả tạm giữ")

    # ------------------------------------------------------------------ sync (FarmSyncRepository)
    @staticmethod
    def _uid(v) -> str:
        v = str(v).strip() if isinstance(v, (str, int)) and not isinstance(v, bool) else ""
        return v if re.fullmatch(_ID + ":" + _ID, v, re.ASCII) else ""

    def api_sync(self, body):
        rev = str(body.get("scripts_rev")).strip().lower() if isinstance(body.get("scripts_rev"), (str, int)) else ""
        if not re.fullmatch(r"[a-f0-9]{16,64}", rev):
            rev = ""
        has_scripts, has_devices, has_wallets = "scripts" in body, "devices" in body, "wallets" in body
        # kiểm HẾT trước, rồi mới ghi: lời báo bị từ chối thì không ghi dở dang gì
        if has_scripts:
            if not isinstance(body["scripts"], list):
                raise ApiError(422, "invalid_scripts", "scripts phải là một danh sách.")
            if not rev:
                raise ApiError(422, "missing_rev", "Gửi scripts thì phải kèm scripts_rev (mã băm của danh mục, 16–64 ký tự hex).")
            if len(body["scripts"]) > 300:
                raise ApiError(422, "too_many_scripts", "Tối đa 300 kịch bản.")
        if has_devices:
            if not isinstance(body["devices"], list):
                raise ApiError(422, "invalid_devices", "devices phải là một danh sách.")
            if len(body["devices"]) > 200:
                raise ApiError(422, "too_many_devices", "Tối đa 200 máy.")
        wallets = []
        if has_wallets:
            if not isinstance(body["wallets"], list) or len(body["wallets"]) > 200:
                raise ApiError(422, "invalid_wallets", "wallets phải là một danh sách (tối đa 200 ví).")
            seen_w = set()
            for w in body["wallets"]:
                dev = clean(w.get("device"), 80) if isinstance(w, dict) else ""
                cur = currency(w.get("currency", "")) if isinstance(w, dict) else None
                if not dev or cur is None or dev in seen_w:
                    continue
                seen_w.add(dev)
                num = lambda v: max(-MONEY_MAX, min(MONEY_MAX, v)) if is_int(v) else 0
                wallets.append({"device": dev, "apple_account": mask(clean(w.get("apple_account"), 160)), "currency": cur,
                                "balance": num(w.get("balance", 0)), "held": max(0, num(w.get("held", 0))),
                                "active": w.get("active", True) is True, "note": clean(w.get("note"), 200), "reported_at": self.now()})
        acks = body.get("wallet_acks")[:1000] if isinstance(body.get("wallet_acks"), list) else []

        if has_scripts:
            self._save_catalog(body["scripts"])
            self.info["scripts_rev"] = rev
        count = None
        if has_devices:
            seen = set()
            for d in body["devices"]:
                name = clean(d.get("name"), 80) if isinstance(d, dict) else ""
                if not name or name in seen:
                    continue
                seen.add(name)
                self._save_device(name, d)
            for name, d in list(self.devices.items()):     # máy tool không còn khai = đã gỡ: xoá; còn đứng tên một job thì giữ, đánh dấu «removed»
                if d.get("synced_at") is not None and d.get("status") != "removed" and name not in seen:
                    if d.get("job_id") is None:
                        del self.devices[name]
                    else:
                        d.update(status="removed", status_note=None, scripts=None, running=None)
            for name, d in list(self.devices.items()):
                if d.get("status") == "removed" and d.get("job_id") is None:
                    del self.devices[name]
            count = len(seen)
        if acks:
            ids = {int(v) for v in acks if is_int(v) or (isinstance(v, str) and v.isdigit() and len(v) <= 18)}
            for e in self.events:
                if e["acked_at"] is None and e["id"] in ids:
                    e["acked_at"] = self.now()
        if has_wallets:                                    # bản sao ví = ảnh chụp TOÀN BỘ tool báo
            self.wallets = {w["device"]: w for w in wallets}
        tool = body.get("tool") if isinstance(body.get("tool"), dict) else {}
        self.info.update(app=clean(tool.get("app"), 40), mode=tool.get("mode") if tool.get("mode") in ("desktop", "web") else "",
                         accepting=(tool["accepting"] is True) if "accepting" in tool else None, synced_at=self.now())
        if count is not None:
            self.info["devices"] = count
        have = self.info.get("scripts_rev") or ""
        pending = [{"id": e["id"], "device": e["device"], "job": str(e["job_id"]), "kind": e["kind"], "currency": e["currency"],
                    "d_balance": e["d_balance"], "d_held": e["d_held"], "package_code": e["package_code"], "qty": e["qty"],
                    "note": e["note"], "at": iso(e["created_at"])} for e in self.events if e["acked_at"] is None][:200]
        return 200, {"ok": True, "server_time": iso(self.now()), "scripts_rev": have or None, "need_scripts": bool(rev) and have != rev,
                     "devices": sum(1 for d in self.devices.values() if d.get("synced_at") is not None and d.get("status") != "removed"),
                     "scripts": len(self.scripts), "wallet_events": pending}

    def _save_device(self, name, d):
        known = d.get("status") in STATUS
        uids = []
        for u in (d.get("scripts") if isinstance(d.get("scripts"), list) else []):
            u = self._uid(u)
            if u and u not in uids:
                uids.append(u)
                if len(uids) >= 100:
                    break
        run = None
        if isinstance(d.get("running"), dict):
            r = d["running"]
            it = r.get("iter")
            run = {k: v for k, v in {"uid": self._uid(r.get("uid", "")), "group": clean(r.get("group"), 160), "script": clean(r.get("script"), 160),
                                     "iter": max(0, min(100000000, int(it))) if is_int(it) or isinstance(it, float) else 0}.items()
                   if v not in ("", 0)} or None
        row = self.devices.setdefault(name, {"name": name, "state": "free", "pool_code": None, "job_id": None})
        row.update(label=clean(d.get("label"), 120) or None, status=d["status"] if known else "offline",
                   status_note=(clean(d.get("note"), 200) or None) if known else "tool báo trạng thái lạ",   # trạng thái lạ thì KHÔNG coi là rảnh
                   scripts=uids, running=run, synced_at=self.now(), last_seen_at=self.now())

    def _save_catalog(self, rows):
        keep = {}
        for r in rows:
            uid = self._uid(r.get("uid", "")) if isinstance(r, dict) else ""
            if not uid or uid in keep:
                continue
            gid, sid = uid.split(":", 1)
            outline = []
            for s in (r.get("outline") if isinstance(r.get("outline"), list) else []):
                t = s.get("type") if isinstance(s, dict) and isinstance(s.get("type"), str) else ""
                if not re.fullmatch(r"[a-z][a-z_]{0,19}", t):
                    continue
                row = {"type": t, "note": clean(s.get("note"), 120), "optional": bool(s.get("optional"))}
                if s.get("phase") in PHASES:
                    row["phase"] = s["phase"]
                outline.append(row)
                if len(outline) >= 80:
                    break
            vs = []
            for v in (r.get("vars") if isinstance(r.get("vars"), list) else []):
                v = str(v).strip() if isinstance(v, (str, int)) else ""
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]{0,59}", v) and v not in vs and len(vs) < 40:
                    vs.append(v)
            mode = r.get("mode") if r.get("mode") in ("loop", "orders") else "once"
            num = lambda v, mx, d: max(0, min(mx, int(v))) if is_int(v) or isinstance(v, float) else d
            keep[uid] = {"uid": uid, "group_id": gid, "group_name": clean(r.get("group"), 160), "script_id": sid,
                         "name": clean(r.get("name"), 160) or sid,
                         "pool_code": (clean(r.get("pool"), 60).lower() or None) if mode == "orders" else None,   # chỉ kịch bản NHẬN ĐƠN phục vụ một pool
                         "run_mode": mode, "loops": num(r.get("loops"), 1000000, 1), "step_count": num(r.get("step_count"), 100000, len(outline)),
                         "vars": vs, "outline": outline}
        self.scripts = keep
