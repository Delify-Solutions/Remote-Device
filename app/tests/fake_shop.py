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

«Chờ khách» (docs/FARM-TOOL.md §4.1 của shop, migration 2026_12_20_farm_customer_wait): `features` trả ở ping + mọi claim 200; job có `run`;
lời báo theo job kiểm `run` (409 stale_run); `POST jobs/{id}/pause`; khách «Đăng nhập lại» / sửa thông tin (resume_by_customer /
update_account_and_resume → requeued, run + 1) / huỷ (cancel_by_customer → hoàn tiền); `result` + `reason: login_refused` → huỷ + hoàn tiền
khi job chưa từng tới bước mua (cờ một chiều purchase_touched). BẰNG CHỨNG MUA tới sau khi máy đã nhả job (tiến độ ở bước mua / ảnh hoá đơn /
kết quả done · review · failed có gói đã mua — của lần chạy hiện tại hoặc ngay trước): job chờ khách / xếp hàng lại / máy khác đã nhận lại →
đối soát (wait_touched) — progress → 409 conflict + status review, result → 200 review, ảnh hoá đơn → lưu, 200 + status review; lần chạy cũ
hơn → stale_run như cũ; job đã kết thúc → ghi bằng chứng muộn (late_report). Ba thế hệ web để thử tương thích ngược:
  * mặc định             — web bản mới (FEATURES).
  * features = ()        — web CHƯA có «chờ khách»: không features, job không có run, không kiểm run, không có API pause, bỏ qua `reason`.
  * + legacy_otp = True  — web cũ hơn nữa: không trả `max` của otp/request, «otp_relogin» không được ghi khi đang chờ mã quá hạn.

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
RULE_WHEN = ("logged_out", "login_success", "login_fail", "login_refused", "need_otp", "otp_wrong", "otp_expired", "purchase_success",
             "purchase_fail", "package_unavailable", "once_left",
             # (web đang làm, 2026-12-22) chữ mốc đầu / cuối danh sách gói — tool cần để CHỨNG MINH gói «1 lần» không còn (unavailable_refund)
             "list_start", "list_end")
FEATURES = ("pause", "run", "login_refused")          # FarmJobRepository::FEATURES
# web đang làm song song (2026-12-21): gói «1 lần» tài khoản đã mua → tool bỏ qua gói đó, mua phần còn; `result` failed + `reason: unavailable`
# (mọi gói đều đã mua, chưa chạm bước mua) → huỷ + hoàn. Bật riêng từng bài thử: shop.features = FEATURES + (UNAVAILABLE_REFUND,)
UNAVAILABLE_REFUND = "unavailable_refund"
CAP_RUN = "run"                                       # FarmTool::CAP_RUN
# «Kẹt sau đăng nhập — treo chờ quản trị» (FARM-TOOL.md §4.3, migration 2026_12_22_farm_login_hold — web ĐÃ lên thật 2026-12-22): web báo tính năng
# «login_hold», tool gửi năng lực «hold». Bật riêng từng bài thử: shop.features = FEATURES + (LOGIN_HOLD,) — mặc định TẮT (các phần cũ chạy y như trước)
LOGIN_HOLD = "login_hold"
CAP_HOLD = "hold"                                     # FarmTool::CAP_HOLD
HOLD_CMD_TTL = 900                                    # FarmJobRepository::HOLD_CMD_TTL — lệnh «tiếp tục từ bước…» hết hạn sau chừng này giây
HOLD_STEPS_MAX = 40                                   # FarmJobRepository::HOLD_STEPS_MAX
WAIT_REASONS = ("otp_timeout", "otp_limit", "bad_login")
WAIT_SECONDS = 7200
PAUSE_STAGES = ("claimed", "login", "otp", "otp_entered", "otp_relogin")
PRE_PURCHASE_STAGES = ("claimed", "login", "otp", "otp_entered", "otp_relogin", "logged_in")
ACCOUNT_EDIT_MAX = 5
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


def plain_text(s, n: int) -> str:
    """PushEvents::plainText: ký tự điều khiển / định dạng (\\p{Cc} \\p{Cf}, U+2028/2029) → khoảng trắng, gộp khoảng trắng, cắt hai đầu; dài hơn
    `n` → cắt còn n − 1 ký tự + «…». (Web lọc tên bước / lời máy của API hold bằng hàm này.)"""
    s = "".join(" " if unicodedata.category(c) in ("Cc", "Cf") or c in "\u2028\u2029" else c for c in str(s))
    s = re.sub(r"\s+", " ", s).strip()
    return (s[: n - 1].rstrip() + "…") if len(s) > n else s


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
        self.edits = {}                                     # order_id -> số lần khách sửa thông tin đăng nhập (farm_account_edits)
        self._oid, self._jid, self._eid, self._img = 1000, 0, 0, 0
        self.calls = []                                     # (method, path) mọi lần gọi API — để bài thử soi nếu cần
        # lời báo THEO JOB: {method, path, job, run (tool gửi; None = không gửi), code (HTTP), error} — soi «tool gửi gì, sau stale_run có gọi
        # thêm không» mà không phải đoán
        self.job_calls = []
        # «kẹt sau đăng nhập»: thân lời treo đã qua kiểm dạng {job, step, steps, message} / lời xác nhận {job, token} / lời tiếp tục của app {job, step}
        self.hold_calls, self.ack_calls, self.resume_calls = [], [], []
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
    features = FEATURES             # () = web nạp chưa có «chờ khách» (không features / run / pause / login_refused) — xem đầu tệp
    pause_refuse = None             # bài thử: (HTTP, error) — API pause từ chối như vậy (không đổi gì), vd (409, "stage_not_pausable")
    pause_flaky = 0                 # bài thử: số lần ĐẦU gọi pause bị lỗi tạm (503) — tool phải gửi lại đúng lời đó
    pause_lost = 0                  # bài thử: số lần gọi pause mà web ĐÃ XỬ LÝ (nhận / trả lại «replayed») nhưng phản hồi bị mất (503)
    job_flaky = 0                   # bài thử: số lần ĐẦU gọi GET jobs/{id} bị lỗi tạm (503)
    hold_refuse = None              # bài thử: (HTTP, error) — API hold từ chối như vậy (không đổi gì), vd (409, "hold_unavailable")
    hold_flaky = 0                  # bài thử: số lần ĐẦU gọi POST hold bị lỗi tạm (503, không đổi gì)
    hold_lost = 0                   # bài thử: số lần gọi POST hold mà web ĐÃ XỬ LÝ nhưng phản hồi bị mất (503)
    ack_lost = 0                    # bài thử: số lần gọi hold/ack mà web ĐÃ XỬ LÝ nhưng phản hồi bị mất (503)
    ack_refuse = None               # bài thử: (HTTP, error) — hold/ack từ chối như vậy (không đổi gì), vd (409, "bad_token") / (410, "command_expired")
    job_down = False                # bài thử: GET jobs/{id} lỗi mạng (503) cho tới khi tắt cờ (máy treo vẫn phải treo, thử lại)

    def now(self) -> float:
        return time.time() + self.shift

    def _has(self, feature) -> bool:
        return feature in (self.features or ())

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
        parts = u.path[len(PREFIX) + 1:].split("/") if u.path.startswith(PREFIX + "/") else []
        if len(parts) >= 2 and parts[0] == "jobs":
            run = q.get("run")
            if run is None and raw:
                try:
                    b = json.loads(raw.decode("utf-8"))
                    run = b.get("run") if isinstance(b, dict) else None
                except ValueError:
                    run = None
            with self.lock:
                self.job_calls.append({"method": method, "path": u.path, "job": parts[1], "what": "/".join(parts[2:]) or "job",
                                       "run": run, "code": code, "error": out.get("error") if isinstance(out, dict) else None,
                                       "t": time.time()})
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
            ("GET", ("ping",)): lambda: (200, self._with_features({"ok": True, "paused": self.paused, "server_time": iso(self.now())})),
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
                ("GET", ()): lambda: self.api_job(jid),
                ("POST", ("progress",)): lambda: self.api_progress(self._job404(jid), self._json(raw)),
                ("POST", ("otp", "request")): lambda: self.api_otp_request(self._job404(jid), self._json(raw)),
                ("GET", ("otp",)): lambda: self.api_otp_read(jid, int(wait) if wait.isdigit() and len(wait) <= 3 else 0, q.get("run")),
                # thiếu `kind` / loại lạ → «error» (nội bộ) — không bao giờ tự thành hoá đơn (FarmJobRepository::addImage)
                ("POST", ("images",)): lambda: self.api_image(self._job404(jid), int(seq) if seq.isdigit() and len(seq) <= 3 else 0,
                                                              q.get("kind", ""), raw, q.get("run")),
                ("POST", ("result",)): lambda: self.api_result(self._job404(jid), self._json(raw)),
            }.get((method, rest))
            if fn is None and (method, rest) == ("POST", ("pause",)) and self._has("pause"):     # web bản cũ: không có API này (404)
                fn = lambda: self.api_pause(self._job404(jid), self._json(raw))
            if fn is None and self._has(LOGIN_HOLD):       # web chưa có «kẹt sau đăng nhập»: không có các API này (404)
                fn = {("POST", ("hold",)): lambda: self.api_hold(self._job404(jid), self._json(raw)),
                      ("POST", ("hold", "ack")): lambda: self.api_hold_ack(self._job404(jid), self._json(raw)),
                      ("POST", ("hold", "resume")): lambda: self.api_hold_resume(self._job404(jid), self._json(raw))}.get((method, rest))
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
        prices: {CUR: {amount, display}}}]. `fields`: ô đăng nhập của form đặt đơn (mặc định username + password).
        `otp`: {enabled, timeout, max_requests, hint} + `digits` (số chữ số của mã — web bản mới; không đưa = web cũ, không có trường này)
        — đi nguyên vào `pool.otp` tool đọc. Ô nhập mã của khách (submit_otp) ở đây KHÔNG chặn theo `digits` (vẫn 3–12 ký tự như web cũ) để
        bài thử kiểm được chốt thứ hai của tool."""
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

    # ---- «chờ khách» (FarmJobRepository: resumeByCustomer / updateAccountAndResume / cancelByCustomer / expireWaits) ----
    def _customer_job(self, handle, action):
        """(job, None) hoặc (None, câu từ chối) — customerRefusal rút gọn: chỉ job ĐANG CHỜ KHÁCH, chưa từng tới bước mua."""
        j = self._job_of(int(handle))
        if j is None:
            return None, "Đơn không do máy nạp tự động xử lý."
        if j["status"] == "requeued":
            return None, "Đơn đã xếp hàng chờ máy nạp đăng nhập lại."
        if j["status"] != "paused":
            return None, "Đơn không còn ở trạng thái chờ bạn."
        if j["purchase_touched"]:
            return None, "Máy nạp đã tới bước mua gói — không huỷ / sửa được; cửa hàng sẽ đối soát."
        if action != "cancel" and j["wait_until"] is not None and self.now() > j["wait_until"]:
            return None, "Đã hết thời gian chờ — đơn sẽ tự huỷ và hoàn tiền."
        if action == "resume" and j["wait_reason"] not in ("otp_timeout", "otp_limit"):
            return None, "Game báo sai email / mật khẩu — sửa thông tin đăng nhập rồi máy mới đăng nhập lại."
        if action == "edit" and j["wait_reason"] != "bad_login":
            return None, "Đơn không chờ sửa thông tin đăng nhập — bấm «Đăng nhập lại»."
        return j, None

    def _requeue(self, j):
        """Job đang chờ khách → xếp hàng chờ máy nhận lại: lần chạy mới, vòng xin mã mới (otp_seq = 0)."""
        j.update(status="requeued", run=j["run"] + 1, otp_seq=0, otp_state=None, otp_enc=None, otp_deadline=None, otp_message=None,
                 wait_reason=None, wait_until=None, requeued_at=self.now(), stage=None, message=None)
        self.changed.notify_all()
        return j["run"]

    def resume_by_customer(self, handle):
        """Khách bấm «Đăng nhập lại» (máy dừng vì không kịp nhập mã / hết lượt xin mã). Trả None hoặc câu từ chối."""
        with self.lock:
            j, why = self._customer_job(handle, "resume")
            if why:
                return why
            run = self._requeue(j)
            self._log(j["order_id"], "tool_resumed", "Khách bấm «Đăng nhập lại» — đơn xếp hàng chờ máy nạp (lần chạy %d)." % run)
            return None

    def update_account_and_resume(self, handle, fields: dict):
        """Khách sửa thông tin đăng nhập (máy dừng vì sai email / mật khẩu) rồi cho đăng nhập lại. Ô bí mật để trống = giữ giá trị cũ;
        không đổi gì → từ chối. Trả None hoặc câu từ chối."""
        with self.lock:
            j, why = self._customer_job(handle, "edit")
            if why:
                return why
            o = self.orders[j["order_id"]]
            g = self.games[o["game"]]
            if self.edits.get(o["id"], 0) >= ACCOUNT_EDIT_MAX:
                return "Bạn đã sửa thông tin đăng nhập %d lần cho đơn này — huỷ đơn để nhận lại tiền hoặc liên hệ hỗ trợ." % ACCOUNT_EDIT_MAX
            new = {}
            for f in g["fields"]:
                v = str(fields.get(f["key"]) or "").strip()
                new[f["key"]] = o["login"].get(f["key"], "") if (v == "" and f["secret"]) else v
            if all(new[k] == o["login"].get(k, "") for k in new):
                return "Thông tin đăng nhập chưa thay đổi — sửa ô bị sai rồi gửi lại."
            o["login"] = new
            self.edits[o["id"]] = self.edits.get(o["id"], 0) + 1
            run = self._requeue(j)
            self._log(o["id"], "tool_account_edited", "Khách sửa thông tin đăng nhập — đơn xếp hàng chờ máy nạp đăng nhập lại (lần chạy %d)." % run)
            return None

    def cancel_by_customer(self, handle):
        """Khách huỷ đơn đang chờ khách → huỷ + hoàn tiền đúng một lần. Trả None hoặc câu từ chối."""
        with self.lock:
            j, why = self._customer_job(handle, "cancel")
            if why:
                return why
            self._refund(j, "customer", "Khách huỷ đơn khi máy nạp đang chờ")
            return None

    def _refund(self, j, end_reason, why):
        """Huỷ đơn + hoàn tiền cho job CHƯA TỪNG tới bước mua (refundLocked): job failed + end_reason, ví máy «không trừ», đơn huỷ."""
        if j["purchase_touched"]:
            raise ValueError("Máy nạp đã tới bước mua gói — không tự huỷ / hoàn tiền được.")
        o = self.orders[j["order_id"]]
        if o["status"] == "cancelled":
            raise ValueError("Đơn đã huỷ.")
        j.update(status="failed", stage="failed", end_reason=end_reason, message=why[:500], finished_at=self.now(), otp_enc=None, otp_state=None,
                 otp_deadline=None, otp_message=None, wait_until=None, requeued_at=None)
        self._settle(j, "failed", [], "system")
        o["status"] = "cancelled"
        o["refunded"] = o.get("refunded", 0) + 1
        o["login"].pop("password", None)
        self._log(o["id"], "tool_refunded", "Máy nạp iPhone Farm: %s — đã huỷ + hoàn tiền." % end_reason)
        self.changed.notify_all()

    def expire_waits(self) -> int:
        """Cron farm.waits: `paused` quá wait_until → huỷ + hoàn tiền (expired); `requeued` quá 30 phút → về nhân viên (requeue_timeout)."""
        n = 0
        with self.lock:
            for j in list(self.jobs.values()):
                if j["status"] == "paused" and j["wait_until"] is not None and self.now() > j["wait_until"]:
                    self._refund(j, "expired", "Hết thời gian chờ khách")
                    n += 1
                elif j["status"] == "requeued" and j["requeued_at"] is not None and j["requeued_at"] <= self.now() - MAX_WAIT_MINUTES * 60:
                    j.update(status="failed", stage="failed", end_reason="requeue_timeout", finished_at=self.now(), requeued_at=None, otp_enc=None)
                    self.orders[j["order_id"]]["status"] = "pending"
                    n += 1
        return n

    def simulate_run_moved(self, handle) -> int:
        """Bài thử: job ĐANG do máy giữ bỗng sang lần chạy mới (như web đã nhận lời tạm dừng mà tool mất phản hồi, rồi khách bấm «Đăng nhập
        lại») — job `requeued`, run + 1. Mọi lời báo sau đó của lần chạy cũ → 409 stale_run. Trả run mới."""
        with self.lock:
            j = self._job_of(int(handle))
            self._device_free(j["device"])
            return self._requeue(j)

    def refunded(self, handle) -> int:
        """Số lần đơn đã được hoàn tiền (phải luôn ≤ 1)."""
        with self.lock:
            return int(self._order(handle).get("refunded", 0))

    def order_status(self, handle) -> str:
        with self.lock:
            return self._order(handle)["status"]

    def job_row(self, handle) -> dict:
        """Dòng job thô (để bài thử soi run / wait_reason / end_reason / purchase_touched / ảnh theo khoá)."""
        with self.lock:
            j = self._job_of(int(handle))
            return json.loads(json.dumps(j, default=str)) if j else {}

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

    def _with_features(self, out: dict) -> dict:
        """Mọi phản hồi 200 của ping / claim mang `features` (web bản mới). Web chưa có «chờ khách» → không có trường này."""
        if self.features:
            out["features"] = list(self.features)
        return out

    def api_claim(self, body):
        code, out = self._claim(body)
        return code, (self._with_features(out) if code == 200 else out)

    def _claim(self, body):
        device = clean(body.get("device"), 80)
        if not device:
            raise ApiError(422, "missing_device", "Thiếu device (tên máy).")
        g = self.games.get(str(body.get("pool") or "").strip().lower()) if isinstance(body.get("pool"), (str, int)) else None
        if g is None:
            raise ApiError(404, "pool_not_found", "Không có pool này (game chưa nối tool iPhone Farm).")
        self.expire_stale()
        self.last_caps = caps = [str(c) if isinstance(c, (str, int)) and not isinstance(c, bool) else "" for c in body.get("caps")] \
            if isinstance(body.get("caps"), list) else []
        run_cap = self._has("run") and CAP_RUN in caps
        held = next((j for j in sorted(self.jobs.values(), key=lambda x: x["id"]) if j["device"] == device and j["status"] == "sent"), None)
        if held is not None and not run_cap and held["run"] > 1:
            # máy giữ job khách đã cho chạy lại mà bản tool đang xin không hiểu `run` → không trả job (mọi lời báo của nó sẽ là stale_run)
            self._device_touch(device, g["slug"], "busy", held["id"])
            return 200, {"ok": True, "paused": False, "job": None, "update_required": "Máy đang giữ đơn khách đã cho chạy lại (lần %d) mà bản tool "
                         "đang chạy không báo năng lực «run» — cài lại bản tool mới." % held["run"]}
        if held is not None and self._holding(held) and CAP_HOLD not in caps:
            # job TREO mà bản tool đang xin không hiểu hợp đồng treo → không trả job (bản cũ sẽ chạy lại từ đầu); job vẫn treo, máy vẫn bận
            self._device_touch(device, g["slug"], "busy", held["id"])
            return 200, {"ok": True, "paused": False, "job": None, "update_required": "Máy đang giữ đơn KẸT SAU ĐĂNG NHẬP chờ quản trị mà bản tool "
                         "đang chạy không báo năng lực «hold» — cài lại bản tool mới; đơn vẫn treo tới khi quản trị xử lý."}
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
        cands = [(o, None) for o in cands[:100 if wallet is not None else 10]]
        if run_cap:
            # job khách vừa cho chạy lại (requeued) đi TRƯỚC đơn mới (cũ trước); quá 30 phút không máy nào nhận thì không giao nữa
            req = sorted((j for j in self.jobs.values() if j["status"] == "requeued" and self.orders[j["order_id"]]["game"] == g["slug"]
                          and j["requeued_at"] is not None and j["requeued_at"] > self.now() - MAX_WAIT_MINUTES * 60),
                         key=lambda j: (j["requeued_at"], j["id"]))
            cands = [(self.orders[j["order_id"]], j) for j in req] + cands
        skipped = {}
        for o, again in cands:
            r = self._dispatch(o, g, device, wallet, again)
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
            if j["account_key"] == account_key and j["order_id"] != order_id and j["status"] in ("sent", "review", "done", "paused", "requeued"):
                for it in j["payload"]["items"]:
                    if it["code"] in want:
                        return want[it["code"]]
        return None

    def _dispatch(self, o, g, device, wallet, again=None):
        """Giao MỘT đơn cho máy. `again`: job `requeued` (khách cho chạy lại) — giao lại CÙNG dòng job, kiểm lại mọi điều kiện như lần đầu (ô
        đăng nhập đọc lại, gói 1 lần, ví của máy nhận lần này); không còn hợp lệ → failed (requeue_invalid), đơn về nhân viên."""
        def skip(why):
            if again is not None:
                again.update(status="failed", stage="failed", end_reason="requeue_invalid", message=why[:500], finished_at=self.now(),
                             requeued_at=None, otp_enc=None)
                o["status"] = "pending"
                self._log(o["id"], "tool_failed", "Máy nạp iPhone Farm: giao lại không được (" + why + "). Đơn về hàng chờ để xử lý tay.")
                return {}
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
        if again is not None:
            again.update(status="sent", device=device, stage="claimed", payload={"pool": g["slug"], "items": items}, account_key=account_key,
                         currency=wallet["currency"] if wallet else None, cost=cost, sent_at=self.now(), seen_at=self.now(), requeued_at=None)
            self._log(o["id"], "tool_sent", "Giao lại cho máy «%s» (job #%d, lần chạy %d)." % (device, again["id"], again["run"]))
            return {"job": again}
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
             "wallet_state": None, "resolved_by": None, "sent_at": None, "seen_at": None, "finished_at": None, "created_at": self.now(),
             # «chờ khách» (§4.1): lần chạy, lý do / hạn chờ khách, lúc xếp hàng lại, cờ MỘT CHIỀU «đã từng tới bước mua», lý do kết thúc
             "run": 1, "wait_reason": None, "wait_until": None, "requeued_at": None, "purchase_touched": False, "end_reason": None,
             # «kẹt sau đăng nhập» (§4.3): lúc treo / bước lỗi / danh sách bước / lời máy / lệnh tiếp tục đang chờ (bước, mã, hạn, người ra lệnh) /
             # mã lệnh máy đã xác nhận gần nhất (xác nhận lại vì mất phản hồi → trả cùng bước)
             "hold_since": None, "hold_step": None, "hold_steps": None, "hold_message": None, "hold_cmd_step": None, "hold_cmd_token": None,
             "hold_cmd_expires": None, "hold_cmd_by": None, "hold_ack_token": None}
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
        if self._has("run"):                               # lần chạy (tool gửi lại ở mọi lời báo theo job) + lý do đang chờ khách
            out.update(run=j["run"], wait_reason=j["wait_reason"])
        if for_tool and j["currency"] and j["device"]:
            out["wallet"] = {"source": "tool", "currency": j["currency"], "cost": j["cost"]}
        if for_tool and self._holding(j):                  # job TREO: {since, step, steps, message, command} (command = lệnh còn hạn hoặc None)
            out["hold"] = self._hold_view(j)
        if with_login:                                     # chỉ job máy ĐANG làm mới kèm thông tin đăng nhập
            out["login"] = dict(o["login"]) if j["status"] == "sent" and o else {}
        return out

    def api_job(self, jid):
        """GET jobs/{id} — xem job (FarmApiController::job)."""
        j = self._job404(jid)
        if self.job_flaky > 0:                             # (bài thử) lỗi tạm của máy chủ
            self.job_flaky -= 1
            raise ApiError(503, "server_error", "Lỗi máy chủ (đồ giả, tạm thời).")
        if self.job_down:                                  # (bài thử) mất mạng kéo dài
            raise ApiError(503, "server_error", "Lỗi máy chủ (đồ giả, mất kết nối kéo dài).")
        return 200, {"ok": True, "job": self.view(j, True, False)}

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

    def _stale(self, j, run):
        """FarmJobRepository::staleRun: lời báo không thuộc lần chạy hiện tại → 409 stale_run (kèm `run` hiện tại). Không gửi `run` chỉ được khi
        job chưa từng chạy lại. Web chưa có «chờ khách» (features rỗng) không biết `run` → bỏ qua."""
        if not self._has("run"):
            return
        cur = j["run"]
        if run is None or run == "":
            if cur == 1:
                return
        else:
            # (chỉ chữ số ASCII — như gateway.run_of: str.isdigit() nhận cả «²», «١» mà int() ném lỗi / đọc khác ý)
            n = run if is_int(run) else (int(run) if isinstance(run, str) and run.isascii() and run.isdigit() and len(run) <= 5 else -1)
            if n == cur:
                return
        raise ApiError(409, "stale_run", "Lời báo của lần chạy cũ — job đang ở lần chạy %d." % cur, run=cur)

    def _stale_out(self, j, run):
        """409 stale_run cho lời báo `run` (staleOut): câu của _stale; lần chạy vừa đổi giữa chừng thì câu chung."""
        self._stale(j, run)
        raise ApiError(409, "stale_run", "Lời báo của lần chạy cũ — job đang ở lần chạy %d." % j["run"], run=j["run"])

    # ---- BẰNG CHỨNG MUA tới sau khi máy đã nhả job (FarmJobRepository::runClass / evidenceLocked / waitTouchedLocked / lateEvidenceLocked) ----
    def _run_class(self, j, run):
        """Lời báo thuộc lần chạy nào (runClass): ('current' | 'previous' (run − 1: lần đã tạm dừng chờ khách) | 'stale', lần chạy của lời báo).
        Thiếu `run` = lần chạy 1. Web chưa có «chờ khách» (không biết `run`) → luôn 'current'."""
        cur = j["run"]
        if not self._has("run"):
            return "current", cur
        if run is None or run == "":
            n = 1
        else:
            n = run if is_int(run) else (int(run) if isinstance(run, str) and run.isascii() and run.isdigit() and len(run) <= 5 else -1)
        return ("current" if n == cur else "previous" if cur > 1 and n == cur - 1 else "stale"), n

    def _evidence(self, j, report_run, what) -> str:
        """Xếp một bằng chứng mua (tiến độ ở bước mua / ảnh hoá đơn / kết quả đã mua) của lần chạy `report_run` (evidenceLocked):
          'running' — job `sent` ở ĐÚNG lần chạy báo (nơi gọi xử lý như thường) · 'moved' — job chờ khách / xếp hàng lại / máy khác đã nhận lại
          (`sent` ở lần chạy sau): VỪA chuyển đối soát (wait_touched) · 'review' — đã đối soát từ trước · 'closed' — đã kết thúc · 'stale' — cũ
          hơn lần chạy ngay trước."""
        cls, _ = self._run_class(j, report_run)
        if cls == "stale":
            return "stale"
        st = j["status"]
        if st == "sent" and cls == "current":
            return "running"
        if st == "review":
            if cls == "previous" and not self._accepts_evidence(j):
                self._late_evidence(j, report_run, what)          # máy khác đã nhận lại và báo xong mà lần chạy trước cũng báo đã mua
            return "review"
        if st in ("paused", "requeued", "sent"):
            self._wait_touched(j, report_run, what)
            return "moved"
        if st == "failed" or (st == "done" and cls == "previous"):
            self._late_evidence(j, report_run, what)
        return "closed"

    def _wait_touched(self, j, report_run, what):
        """Máy gửi bằng chứng mua cho job đã NHẢ (waitTouchedLocked): job → review (wait_touched), cờ một chiều purchase_touched, xoá hạn chờ /
        hàng chờ / lần xin mã, tạm giữ ví, nhật ký; nhả máy chỉ nếu máy đó còn ghi giữ đúng job này (deviceRelease)."""
        where = {"paused": "đơn đang chờ khách (%s)" % (j["wait_reason"] or "chờ khách"),
                 "requeued": "đơn đang xếp hàng chờ máy nạp đăng nhập lại"}.get(j["status"], "máy «%s» đã nhận lại đơn (lần chạy %d)" % (j["device"], j["run"]))
        why = ("máy nạp gửi %s của lần chạy %d trong lúc %s — có thể đã mua gói. Không huỷ / hoàn tiền / chạy lại được nữa; đối soát ở trang "
               "«Tool nạp tự động»." % (what, report_run, where))
        j.update(status="review", stage="review", review_reason="wait_touched", message=why[:500], purchase_touched=True, wait_reason=None,
                 wait_until=None, requeued_at=None, otp_enc=None, otp_state=None, otp_deadline=None, otp_message=None)
        self._settle(j, "review", [], "tool")
        self._log(j["order_id"], "tool_review", "Tool iPhone Farm: chờ đối soát — " + why)
        d = self.devices.get(j["device"]) if j["device"] else None
        if d is not None and d.get("job_id") == j["id"]:
            self._device_free(j["device"])
        self.changed.notify_all()

    def _late_evidence(self, j, report_run, what):
        """Bằng chứng mua tới job không nhận nữa (lateEvidenceLocked): ghi `late_report` + nhật ký đơn, một lần cho mỗi lời khác nhau."""
        state = {"done": "đơn đã hoàn thành ở lần chạy %d — có thể đã mua HAI lần" % j["run"], "review": "job đang chờ đối soát"}.get(
            j["status"], "đơn đã huỷ + hoàn tiền" if j["end_reason"] in ("customer", "admin_cancel", "expired", "login_refused", "unavailable", "hold_cancel") else "đơn đã về nhân viên")
        late = ("Máy nạp gửi %s của lần chạy %d SAU KHI job đã kết thúc / không còn nhận (%s) — có thể đã mua gói, cần đối soát tay"
                % (what, report_run, state))[:700]
        if late != (j["late_report"] or ""):
            j["late_report"] = late
            self._log(j["order_id"], "tool_late", late + ".")

    def api_progress(self, j, body):
        stage = clean(body.get("stage"), 40).lower()
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", stage):
            raise ApiError(422, "invalid_stage", "stage gồm chữ thường/số/_ (vd login, logged_in, purchasing).")
        cls, report_run = self._run_class(j, body.get("run"))
        touch = stage not in PRE_PURCHASE_STAGES
        if cls == "stale" or (cls == "previous" and not touch):
            self._stale_out(j, body.get("run"))
        # job TREO: tiến độ thường → 409 holding (máy phải nhận lệnh trước); tiến độ ở bước mua = bằng chứng mua → hết treo, đi tiếp như thường
        if cls == "current" and self._holding(j):
            if not touch:
                raise ApiError(409, "holding", "Job đang treo (kẹt sau đăng nhập) — chờ lệnh tiếp tục.", hold=self._hold_view(j))
            self._hold_clear(j, "máy báo tiến độ ở bước mua «%s»" % stage)
        # giai đoạn ngoài danh sách «chắc chắn trước bước mua» → cờ MỘT CHIỀU purchase_touched, kể cả khi giai đoạn không được ghi (đang chờ mã).
        # Web có «chờ khách»: đó là BẰNG CHỨNG MUA — máy đã nhả job (chờ khách / xếp hàng lại / máy khác nhận lại) mà vẫn tới bước mua → đối soát
        if touch and self._has("run"):
            ev = self._evidence(j, report_run, "tiến độ «%s»" % stage)
            if ev == "stale":
                self._stale_out(j, report_run)
            if ev != "running":
                raise ApiError(409, "conflict", "Đơn đã kết thúc." if ev == "closed" else "Đơn đang chờ đối soát — máy dừng job này, không mua gì thêm.",
                               status="review" if ev == "moved" else self.api_status(j))
            j["purchase_touched"] = True
        elif touch and j["status"] == "sent":
            j["purchase_touched"] = True
        msg = clean(body.get("message"), 300)
        # đang chờ mã mà ĐÃ QUÁ HẠN (khách không kịp nhập): tool báo «otp_relogin» (đăng nhập lại lấy mã mới) thì ghi nhận được VÀ lần xin quá
        # hạn bị ĐÓNG (otp_state / hạn / lời nhắn / mã về None, giữ otp_seq) — web bản cũ (self.legacy_otp) bỏ qua, chỉ ghi nhận còn sống
        late = (not self.legacy_otp and stage == "otp_relogin" and j["otp_state"] == "waiting" and j["otp_deadline"] is not None
                and self.now() > j["otp_deadline"])
        if j["status"] == "sent" and (j["otp_state"] in (None, "read") or late):
            if late:
                j.update(otp_state=None, otp_deadline=None, otp_message=None, otp_enc=None)
                self._log(j["order_id"], "tool_otp", "Lần xin mã xác minh (OTP) %d hết hạn mà chưa có mã — đã đóng; máy đăng nhập lại." % j["otp_seq"])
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
        self._stale(j, body.get("run"))
        if j["status"] != "sent":
            raise ApiError(409, "conflict", "Đơn đã kết thúc.", status=self.api_status(j))
        if self._holding(j):
            raise ApiError(409, "holding", "Job đang treo (kẹt sau đăng nhập) — không xin mã khi chưa nhận lệnh tiếp tục.", hold=self._hold_view(j))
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

    def api_otp_read(self, jid, wait, run=None):
        """Lấy OTP khách vừa nhập, chờ tối đa `wait` giây (≤ 25). Lần đọc đầu đổi trạng thái sang «đã đọc»; đọc lại trả đúng mã cũ.
        `run` (?run=) kiểm ở MỖI vòng chờ: khách cho chạy lại giữa lúc chờ → 409 stale_run ngay."""
        until = time.time() + max(0, min(OTP_WAIT_MAX, wait))
        with self.changed:
            while True:
                j = self._job404(jid)
                self._stale(j, run)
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
        """Còn nhận ảnh / lời báo: đang làm, hoặc chờ đối soát mà admin chưa chốt VÌ QUÁ HẠN (ảnh muộn = bằng chứng) hoặc VÌ MÁY MUA LÚC ĐƠN
        ĐANG CHỜ KHÁCH (wait_touched)."""
        return j["status"] == "sent" or (j["status"] == "review" and j["review_reason"] in ("timeout", "wait_touched") and j["resolved_by"] is None)

    def api_image(self, j, seq, kind, data, run=None):
        """Ảnh tool gửi. `seq` đếm TRONG lần chạy; lưu ở khoá (run − 1) × 30 + seq (run = lần chạy CỦA ẢNH) → ảnh lần chạy trước không bị lần
        sau ghi đè. Ảnh HOÁ ĐƠN là bằng chứng mua: của lần chạy hiện tại / ngay trước cho job đã nhả (chờ khách / xếp hàng lại / máy khác nhận
        lại) → job sang đối soát, ảnh được LƯU, trả kèm `status: review`; job đã kết thúc → không lưu, ghi bằng chứng muộn. Ảnh loại khác của
        lần chạy trước → stale_run như cũ."""
        if not 1 <= seq <= IMAGE_MAX_SEQ:
            raise ApiError(422, "invalid_seq", "seq phải trong 1..%d." % IMAGE_MAX_SEQ)
        # web mới (2026-12-21) nhận thêm ảnh bằng chứng: login (Data Transferred) / game (màn tiêu đề) / store (App Store xác nhận mua);
        # web bản cũ (features = ()) chưa biết các loại này → «error» như trước
        known = ("bill", "screenshot", "error") + (("login", "game", "store") if self.features else ())
        kind = kind if kind in known else "error"
        bill = kind == "bill"
        cls, img_run = self._run_class(j, run)
        if cls == "stale" or (cls == "previous" and not bill):
            self._stale_out(j, run)
        what = "ảnh hoá đơn (số %d)" % seq
        evidence = self._has("run")                        # web chưa có «chờ khách»: không có đường «bằng chứng mua» (y như trước)
        if not self._accepts_evidence(j) and not (evidence and bill and j["status"] in ("sent", "paused", "requeued", "review")):
            if evidence and bill and j["status"] in ("failed", "done"):
                self._evidence(j, img_run, what + " — không lưu vì job đã kết thúc")      # không lưu ảnh, chỉ ghi bằng chứng muộn
            raise ApiError(409, "conflict", "Đơn không còn nhận ảnh (gửi ảnh TRƯỚC khi báo kết quả).", status=self.api_status(j))
        if not data or len(data) > IMAGE_MAX_BYTES:
            raise ApiError(413, "too_large", "Ảnh rỗng hoặc lớn hơn 5 MB.")
        ext = _image_type(data)
        if ext is None:
            raise ApiError(415, "not_image", "Không phải ảnh PNG / JPEG / WEBP hợp lệ.")
        if evidence and bill:
            ev = self._evidence(j, img_run, what)
            if ev == "stale":
                self._stale_out(j, img_run)
            if ev == "closed" or not self._accepts_evidence(j):
                raise ApiError(409, "conflict", "Đơn không còn nhận ảnh.", status=self.api_status(j))
        elif cls != "current":
            self._stale_out(j, run)
        self._img += 1
        url = "/files/tool-farm/%08x.%s" % (self._img, ext)
        key = (max(1, img_run) - 1) * IMAGE_MAX_SEQ + seq
        j["images"][key] = {"kind": kind, "url": url, "size": len(data), "run": img_run}
        if j["status"] == "sent":
            j["seen_at"] = self.now()
        if bill:
            j["purchase_touched"] = True                   # có hoá đơn = có thể đã mua: cờ một chiều
            if self._holding(j):                           # job TREO nhận bằng chứng mua → hết treo, lệnh đang chờ bị huỷ
                self._hold_clear(j, "máy gửi " + what)
        out = {"ok": True, "seq": seq, "url": url}
        if self._has("run"):
            out.update(run=img_run, key=key)
            if self.api_status(j) == "review":
                out["status"] = "review"                   # job đang chờ đối soát: máy dừng job này (không mua gì thêm)
        return 200, out

    # ------------------------------------------------------------------ kết quả
    def api_result(self, j, body):
        """Kết quả cuối của máy — idempotent: cùng kết quả cho job đã chốt → 200; mâu thuẫn → 409.
        sent+done → done (pool bắt buộc ảnh mà chưa có ảnh → review no_bill) · sent+failed → failed (đơn về xử lý tay) · sent+review → review ·
        review (quá hạn, chưa chốt) + bất kỳ → lưu lời báo muộn, không đổi gì (failed → 409)."""
        res = body.get("result") if isinstance(body.get("result"), str) else ""
        if res not in ("done", "failed", "review"):
            raise ApiError(422, "invalid_result", "result phải là done | failed | review.")
        cls, report_run = self._run_class(j, body.get("run"))
        # lý do kèm «failed»: chỉ «login_refused» có nghĩa (web chưa có tính năng này thì bỏ qua → failed thường)
        refused = res == "failed" and body.get("reason") == "login_refused" and self._has("login_refused")
        # «mọi gói đều là gói 1 lần tài khoản đã mua» (tính năng unavailable_refund): xử lý như login_refused — huỷ + hoàn nếu chưa chạm bước mua
        gone_all = res == "failed" and body.get("reason") == "unavailable" and self._has(UNAVAILABLE_REFUND)
        refused = refused or gone_all
        msg = clean(body.get("message"), 500)
        items = []
        for it in (body.get("items") if isinstance(body.get("items"), list) else [])[:30]:
            if isinstance(it, dict):
                q = it.get("qty_done")
                items.append({"code": clean(it.get("code"), 60), "qty_done": max(0, min(1000, int(q) if is_int(q) or isinstance(q, float) else 0)),
                              "status": it.get("status") if it.get("status") in ("done", "unavailable", "failed", "skipped") else "done",
                              "message": clean(it.get("message"), 200)})
        # BẰNG CHỨNG MUA: máy nói đã xong / không chắc, hoặc «chưa xong» mà có gói đã mua được — từ job đã nhả (chờ khách…) cũng không bỏ qua
        evidence = res != "failed" or any(i["qty_done"] > 0 for i in items)
        if cls == "stale" or (cls == "previous" and not evidence):
            self._stale_out(j, body.get("run"))
        if cls == "current" and self._holding(j):
            # job TREO chỉ quản trị kết thúc được: kết quả KHÔNG có bằng chứng mua (failed, kể cả login_refused / unavailable) → 409 holding;
            # có bằng chứng mua → hết treo, đi tiếp như thường
            if not evidence:
                raise ApiError(409, "holding", "Job đang treo (kẹt sau đăng nhập) — chỉ quản trị kết thúc được.", hold=self._hold_view(j))
            self._hold_clear(j, "máy báo kết quả «%s» (có thể đã mua)" % res)
        o = self.orders[j["order_id"]]
        per = ", ".join("%s %s %d" % (i["code"], i["status"], i["qty_done"]) for i in items)
        if evidence and self._has("run"):
            ev = self._evidence(j, report_run, "kết quả «%s» (lần chạy %d)%s%s" % (res, report_run, (" — " + msg) if msg else "",
                                                                                  (" [" + per + "]") if per else ""))
            if ev == "stale":
                self._stale_out(j, report_run)
            if ev == "moved":
                # máy đã nhả job (chờ khách / xếp hàng lại / máy khác nhận lại) mà vẫn báo đã mua: lưu lời báo cho người đối soát
                j["late_report"] = ("Tool báo muộn: " + res + ((" — " + msg) if msg else "") + ((" [" + per + "]") if per else ""))[:700]
                if items:
                    j["result"] = items
                self.changed.notify_all()
                return 200, {"ok": True, "status": "review"}
        st = j["status"]
        conflict = ApiError(409, "conflict", "Mâu thuẫn với kết quả đã chốt.", status=self.api_status(j))
        if st in ("done", "failed"):
            # lời báo của lần chạy TRƯỚC cho job đã chốt (bởi lần chạy sau / huỷ + hoàn / về nhân viên) không bao giờ là «gửi lại» của kết quả đó
            if res != st or cls == "previous":
                raise conflict
            out = {"ok": True, "status": st}
            if st == "failed" and j["end_reason"] in ("login_refused", "unavailable"):
                out["refunded"] = True                     # gửi lại lời «bị từ chối đăng nhập» đã huỷ + hoàn → đúng phản hồi cũ, không hoàn thêm
        elif st in ("skipped", "paused", "requeued"):      # paused / requeued: máy đã nhả job — lời báo không chốt được gì
            raise conflict
        elif st == "review":
            if self._accepts_evidence(j):
                late = ("Tool báo muộn: " + res + ((" — " + msg) if msg else "") + ((" [" + per + "]") if per else ""))[:700]
                if late != (j["late_report"] or ""):
                    j["late_report"] = late
                    self._log(o["id"], "tool_late", late + ". Đơn vẫn chờ đối soát.")
            # «chưa nạp» mà không có gói nào đã mua là mâu thuẫn với «chờ đối soát»; có gói đã mua (web có «chờ khách») thì đúng là đối soát
            if res == "failed" and not (evidence and self._has("run")):
                raise conflict
            out = {"ok": True, "status": "review"}
        else:                                              # st == "sent"
            base = {"result": items or None, "otp_enc": None}
            no_bill = not any(im["kind"] == "bill" for im in j["images"].values())      # chỉ ảnh BILL mới là bằng chứng đã nạp
            touched = j["purchase_touched"] or not no_bill or any(i["qty_done"] > 0 for i in items)
            if res == "review" or (res == "done" and self.games[o["game"]]["require_image"] and no_bill) or (refused and touched):
                reason, why = ("tool", msg or "Tool không chắc đã nạp xong hay chưa.") if res == "review" else \
                    ("tool", "Tool báo game từ chối đăng nhập (login_refused) nhưng job đã tới bước mua / có bill / có gói đã mua.") if res == "failed" else \
                    ("no_bill", "Tool báo đã nạp xong nhưng không gửi ảnh bill nào" + ((" (" + msg + ")") if msg else "") + ".")
                j.update(base, status="review", stage="review", review_reason=reason, message=why[:500], seen_at=self.now(), purchase_touched=True)
                self._settle(j, "review", [], "tool")
                self._log(o["id"], "tool_review", "Tool iPhone Farm: chờ đối soát — " + why)
                out = {"ok": True, "status": "review"}
            elif refused:
                # game từ chối đăng nhập vì lý do khách không sửa được, job CHƯA từng tới bước mua → huỷ đơn + hoàn tiền (đúng một lần)
                if items:
                    j["result"] = items
                if gone_all:
                    self._refund(j, "unavailable", "Mọi gói của đơn là gói 1 lần tài khoản đã mua" + ((": " + msg) if msg else ""))
                else:
                    self._refund(j, "login_refused", "Game từ chối đăng nhập" + ((": " + msg) if msg else ""))
                out = {"ok": True, "status": "failed", "refunded": True}
            elif res == "failed":
                j.update(base, status="failed", stage="failed", message=msg or None, finished_at=self.now())
                self._settle(j, "failed", items, "tool")
                o["status"] = "pending"                    # đơn về hàng chờ để xử lý tay (đã có job → không bao giờ giao lại cho tool)
                self._log(o["id"], "tool_failed", "Tool iPhone Farm báo CHƯA nạp" + ((": " + msg) if msg else "") + ".")
                out = {"ok": True, "status": "failed"}
            else:
                j.update(base, status="done", stage="done", message=msg or None, finished_at=self.now(), purchase_touched=True)
                self._settle(j, "done", items, "tool")
                self._complete(o)
                self._log(o["id"], "tool_done", "Tool iPhone Farm (máy «%s») đã nạp xong, %d ảnh." % (j["device"], len(j["images"])))
                out = {"ok": True, "status": "done"}
        self.changed.notify_all()
        if out.get("status") in ("done", "failed", "review"):
            d = self.devices.get(j["device"]) if j["device"] else None
            if j["review_reason"] == "wait_touched" or cls == "previous":
                # job đi qua «chờ khách» / lời báo của lần chạy trước: máy ghi ở job có thể đang làm job khác → chỉ nhả nếu còn giữ đúng job này
                if d is not None and d.get("job_id") == j["id"]:
                    self._device_free(j["device"])
            else:
                self._device_free(j["device"])
        return 200, out

    # ------------------------------------------------------------------ tạm dừng chờ khách (FarmJobRepository::pause)
    def api_pause(self, j, body):
        """Tool tạm dừng job CHỜ KHÁCH. Chỉ nhận khi: job `sent`, đúng máy giữ, đúng lần chạy, `untouched === true`, chưa từng tới bước mua,
        giai đoạn thuộc PAUSE_STAGES, lý do khớp tình trạng mã. Nhận → `paused`, hạn chờ 2 giờ, đóng lần xin mã (giữ otp_seq), nhả máy.
        Gửi lại đúng lời đó (mất phản hồi) → 200 `replayed`. (Bài thử: `pause_lost` > 0 → web XỬ LÝ lời đó như thường rồi phản hồi bị mất — 503.)"""
        code, out = self._pause(j, body)
        if self.pause_lost > 0:
            self.pause_lost -= 1
            raise ApiError(503, "server_error", "Phản hồi bị mất (đồ giả: web đã xử lý lời tạm dừng).")
        return code, out

    def _pause(self, j, body):
        if self.pause_flaky > 0:                           # (bài thử) lỗi tạm của máy chủ: không đổi gì, tool gửi lại được
            self.pause_flaky -= 1
            raise ApiError(503, "server_error", "Lỗi máy chủ (đồ giả, tạm thời).")
        reason = body.get("reason") if isinstance(body.get("reason"), str) else ""
        if reason not in WAIT_REASONS:
            raise ApiError(422, "invalid_reason", "reason phải là " + " | ".join(WAIT_REASONS) + ".")
        device = clean(body.get("device"), 80)
        if not device:
            raise ApiError(422, "missing_device", "Thiếu device (tên máy đang giữ job).")
        if "run" not in body or body["run"] is None:
            raise ApiError(422, "missing_run", "Thiếu run (lần chạy của job, lấy từ claim).")
        self._stale(j, body["run"])
        if body.get("untouched") is not True:
            raise ApiError(409, "touched", "Chỉ tạm dừng được khi tool CHẮC CHẮN chưa bấm mua gì (untouched: true).")
        if self.pause_refuse:                              # (bài thử) web từ chối vì một lý do của nó — không đổi gì
            raise ApiError(self.pause_refuse[0], self.pause_refuse[1], "Từ chối (đồ giả).")
        msg = clean(body.get("message"), 300)
        if j["status"] == "paused" and j["wait_reason"] == reason and j["device"] == device:
            return 200, {"ok": True, "status": "paused", "replayed": True, "run": j["run"], "wait_reason": reason, "wait_until": iso(j["wait_until"])}
        if j["status"] != "sent":
            raise ApiError(409, "conflict", "Job không còn do máy giữ.", status=self.api_status(j))
        if j["device"] != device:
            raise ApiError(409, "not_holder", "Job không do máy «%s» giữ." % device)
        if self._holding(j):
            raise ApiError(409, "holding", "Job đang treo (kẹt sau đăng nhập) — máy đã đăng nhập, không tạm dừng chờ khách được; chờ quản trị.")
        if j["purchase_touched"]:
            raise ApiError(409, "purchase_touched", "Job đã tới bước mua — không tạm dừng được; báo result (done / review).")
        stage = j["stage"] or "claimed"
        if stage not in PAUSE_STAGES:
            raise ApiError(409, "stage_not_pausable", "Chỉ tạm dừng được ở bước đăng nhập / mã xác minh; job đang ở «%s»." % stage, stage=stage)
        mx = self.games[self.orders[j["order_id"]]["game"]]["otp"]["max_requests"]
        if j["otp_state"] == "submitted":
            raise ApiError(409, "otp_pending", "Khách vừa gửi mã xác minh — đọc mã (GET otp) thay vì tạm dừng.")
        if reason == "otp_timeout" and j["otp_state"] == "waiting" and j["otp_deadline"] is not None and self.now() <= j["otp_deadline"]:
            raise ApiError(409, "otp_pending", "Lần xin mã còn hạn — khách vẫn nhập được.")
        if reason == "otp_timeout" and j["otp_seq"] < 1:
            raise ApiError(409, "reason_mismatch", "otp_timeout nhưng job chưa xin mã xác minh lần nào.")
        if reason == "otp_limit" and j["otp_seq"] < mx:
            raise ApiError(409, "reason_mismatch", "otp_limit nhưng job mới xin %d/%d lần mã." % (j["otp_seq"], mx), max=mx)
        until = self.now() + WAIT_SECONDS
        j.update(status="paused", wait_reason=reason, wait_until=until, message=msg or None, otp_state=None, otp_enc=None, otp_deadline=None,
                 otp_message=None, seen_at=self.now())
        self._device_free(device)
        self._log(j["order_id"], "tool_paused", "Máy «%s» tạm dừng, CHỜ KHÁCH: %s%s." % (device, reason, (" — " + msg) if msg else ""))
        self.changed.notify_all()
        return 200, {"ok": True, "status": "paused", "run": j["run"], "wait_reason": reason, "wait_until": iso(until)}

    # ------------------------------------------------------------------ «kẹt sau đăng nhập» (FarmJobRepository: hold / holdAck / holdResumeByTool)
    @staticmethod
    def _holding(j) -> bool:
        return j is not None and j["status"] == "sent" and j.get("hold_since") is not None

    def _hold_view(self, j) -> dict:
        cmd = None
        if j["hold_cmd_token"] and j["hold_cmd_expires"] is not None and j["hold_cmd_expires"] > self.now():
            cmd = {"step": j["hold_cmd_step"], "token": j["hold_cmd_token"], "expires_at": iso(j["hold_cmd_expires"]), "by": j["hold_cmd_by"]}
        return {"since": iso(j["hold_since"]), "step": j["hold_step"] or "", "steps": list(j["hold_steps"] or []),
                "message": j["hold_message"] or "", "command": cmd}

    _HOLD_CLEAR = {"hold_since": None, "hold_step": None, "hold_steps": None, "hold_message": None, "hold_cmd_step": None,
                   "hold_cmd_token": None, "hold_cmd_expires": None, "hold_cmd_by": None}

    def _hold_clear(self, j, why):
        if self._holding(j):
            j.update(self._HOLD_CLEAR)
            self._log(j["order_id"], "tool_hold_cleared", "Máy «%s» hết treo: %s." % (j["device"], why))

    def api_hold(self, j, body):
        """Tool TREO job (hold): chỉ khi job `sent`, tiến độ `logged_in`, chưa từng tới bước mua. Gửi lại cùng bước khi đang treo → replayed;
        bước khác → 409 already_holding. (Bài thử: hold_refuse / hold_flaky / hold_lost.)"""
        if self.hold_flaky > 0:
            self.hold_flaky -= 1
            raise ApiError(503, "server_error", "Lỗi máy chủ (đồ giả, tạm thời).")
        code, out = self._hold(j, body)
        if self.hold_lost > 0:
            self.hold_lost -= 1
            raise ApiError(503, "server_error", "Phản hồi bị mất (đồ giả: web đã xử lý lời treo).")
        return code, out

    def _hold(self, j, body):
        if self.hold_refuse:
            raise ApiError(self.hold_refuse[0], self.hold_refuse[1], "Từ chối (đồ giả).")
        if "run" not in body or body["run"] is None:
            raise ApiError(422, "missing_run", "Thiếu run (lần chạy của job, lấy từ claim).")
        self._stale(j, body["run"])
        steps = []
        for st in body.get("steps") if isinstance(body.get("steps"), list) else []:
            name = plain_text(st, 120) if isinstance(st, str) else ""
            if not name or name in steps:
                raise ApiError(422, "invalid_steps", "steps: danh sách tên bước (chuỗi, không rỗng, không trùng, ≤ 120 ký tự).")
            steps.append(name)
        if not steps or len(steps) > HOLD_STEPS_MAX:
            raise ApiError(422, "invalid_steps", "steps: 1..%d bước của chặng vào gói." % HOLD_STEPS_MAX)
        step = plain_text(body["step"], 120) if isinstance(body.get("step"), str) else ""
        if step not in steps:
            raise ApiError(422, "invalid_step", "step (bước lỗi) phải là một tên trong steps.")
        msg = plain_text(body["message"], 300) if isinstance(body.get("message"), str) else ""
        self.hold_calls.append({"job": j["id"], "step": step, "steps": list(steps), "message": msg})
        if self._holding(j):
            if j["hold_step"] == step:
                return 200, {"ok": True, "status": "holding", "replayed": True, "hold": self._hold_view(j)}
            raise ApiError(409, "already_holding", "Job đang treo ở bước «%s» — chờ lệnh tiếp tục." % j["hold_step"], hold=self._hold_view(j))
        if j["status"] != "sent":
            raise ApiError(409, "conflict", "Job không còn do máy giữ.", status=self.api_status(j))
        if j["purchase_touched"] or (j["stage"] not in (None, "") and j["stage"] not in PRE_PURCHASE_STAGES):
            raise ApiError(409, "purchase_touched", "Job đã tới bước mua — không treo được; báo result (done / review) như cũ.")
        if j["stage"] != "logged_in":
            raise ApiError(409, "not_logged_in", "Chỉ treo được job ĐÃ đăng nhập (tiến độ logged_in) — lỗi trước đăng nhập báo như cũ.")
        j.update(hold_since=self.now(), hold_step=step, hold_steps=steps, hold_message=msg or None, hold_cmd_step=None, hold_cmd_token=None,
                 hold_cmd_expires=None, hold_cmd_by=None, otp_enc=None, seen_at=self.now())
        self._log(j["order_id"], "tool_hold", "Máy «%s» KẸT SAU ĐĂNG NHẬP ở bước «%s»%s." % (j["device"], step, (" — " + msg) if msg else ""))
        self.changed.notify_all()
        return 200, {"ok": True, "status": "holding", "hold": self._hold_view(j)}

    def api_hold_ack(self, j, body):
        """Máy xác nhận lệnh «tiếp tục từ bước…» (hold/ack {run, token}). (Bài thử: ack_lost — web xử lý rồi phản hồi bị mất.)"""
        code, out = self._hold_ack(j, body)
        if self.ack_lost > 0:
            self.ack_lost -= 1
            raise ApiError(503, "server_error", "Phản hồi bị mất (đồ giả: web đã xử lý lời xác nhận).")
        return code, out

    def _hold_ack(self, j, body):
        self._stale(j, body.get("run"))
        token = body.get("token") if isinstance(body.get("token"), str) else ""
        self.ack_calls.append({"job": j["id"], "token": token})
        if self.ack_refuse:
            raise ApiError(self.ack_refuse[0], self.ack_refuse[1], "Từ chối (đồ giả).", hold=self._hold_view(j) if self._holding(j) else None)
        if not re.fullmatch(r"[0-9a-f]{32}", token):
            raise ApiError(422, "invalid_token", "token: mã lệnh 32 ký tự hex lấy từ hold.command.")
        if not self._holding(j):
            if j["status"] == "sent" and j["hold_ack_token"] == token:
                return 200, {"ok": True, "status": "running", "replayed": True, "step": j["hold_cmd_step"]}
            raise ApiError(409, "not_holding", "Job không còn treo.", status=self.api_status(j))
        if not j["hold_cmd_token"] or j["hold_cmd_token"] != token:
            raise ApiError(409, "bad_token", "Mã lệnh không đúng (đã bị thay / chưa có lệnh) — job vẫn treo.", hold=self._hold_view(j))
        if j["hold_cmd_expires"] is None or j["hold_cmd_expires"] <= self.now():
            raise ApiError(410, "command_expired", "Lệnh tiếp tục đã hết hạn — job vẫn treo, chờ lệnh mới.", hold=self._hold_view(j))
        if j["purchase_touched"]:
            raise ApiError(409, "purchase_touched", "Job đã tới bước mua — không tiếp tục từ xa được.")
        step = j["hold_cmd_step"]
        j.update(self._HOLD_CLEAR)
        j.update(hold_cmd_step=step, hold_ack_token=token, seen_at=self.now())
        self._log(j["order_id"], "tool_hold_resumed", "Máy «%s» đã nhận lệnh tiếp tục — chạy tiếp từ bước «%s»." % (j["device"], step))
        self.changed.notify_all()
        return 200, {"ok": True, "status": "running", "step": step}

    def api_hold_resume(self, j, body):
        """Người vận hành bấm «tiếp tục từ bước…» trên app tool (hold/resume {run, step})."""
        self._stale(j, body.get("run"))
        step = plain_text(body["step"], 120) if isinstance(body.get("step"), str) else ""
        self.resume_calls.append({"job": j["id"], "step": step})
        if not self._holding(j):
            raise ApiError(409, "not_holding", "Job không còn treo.", status=self.api_status(j))
        if step not in (j["hold_steps"] or []):
            raise ApiError(422, "invalid_step", "step phải là một bước trong danh sách đã báo lúc treo.")
        if j["purchase_touched"]:
            raise ApiError(409, "purchase_touched", "Job đã tới bước mua — không tiếp tục được.")
        j.update(self._HOLD_CLEAR)
        j["seen_at"] = self.now()
        self._log(j["order_id"], "tool_hold_resumed", "Người vận hành tool tiếp tục máy «%s» từ bước «%s» (bấm trên app tool)." % (j["device"], step))
        self.changed.notify_all()
        return 200, {"ok": True, "status": "running", "step": step}

    # ---- phía quản trị (trang đơn / bot Telegram): tiếp tục từ bước… / đã nạp tay / huỷ + hoàn ----
    def admin_hold_resume(self, handle, step, by="admin:1"):
        """Quản trị ra lệnh «tiếp tục từ bước…» (adminHoldResume): mã một lần 32 hex, hạn HOLD_CMD_TTL. Trả None hoặc câu từ chối
        (job không treo / bước lạ / đã có lệnh còn hạn)."""
        import secrets
        with self.lock:
            j = self._job_of(int(handle))
            if not self._holding(j):
                return "Đơn không còn treo."
            if step not in (j["hold_steps"] or []):
                return "Bước không có trong danh sách máy đã báo."
            v = self._hold_view(j)
            if v["command"]:
                return "Đã có lệnh tiếp tục từ bước «%s» đang chờ máy nhận." % v["command"]["step"]
            j.update(hold_cmd_step=step, hold_cmd_token=secrets.token_hex(16), hold_cmd_expires=self.now() + HOLD_CMD_TTL, hold_cmd_by=by[:40])
            self._log(j["order_id"], "tool_hold_command", "Lệnh tiếp tục từ bước «%s» — chờ máy «%s» nhận." % (step, j["device"]))
            self.changed.notify_all()
            return None

    def expire_hold_command(self, handle):
        """Bài thử: lệnh «tiếp tục» đang chờ của đơn hết hạn ngay (như quá HOLD_CMD_TTL — không phải dời đồng hồ của cả web)."""
        with self.lock:
            j = self._job_of(int(handle))
            if j is not None and j["hold_cmd_expires"] is not None:
                j["hold_cmd_expires"] = self.now() - 1

    def admin_hold_done(self, handle):
        """«Đã nạp tay → hoàn tất» (adminHoldDone): job done (quản trị chốt), đơn hoàn tất, ví máy KHÔNG trừ, nhả máy."""
        with self.lock:
            j = self._job_of(int(handle))
            if not self._holding(j):
                return "Đơn không còn treo."
            j.update(self._HOLD_CLEAR)
            # (ví máy KHÔNG trừ — đồ giả không mô phỏng phần ví của đường này)
            j.update(status="done", stage="done", resolved_by="admin", finished_at=self.now(), otp_enc=None)
            self._complete(self.orders[j["order_id"]])
            self._device_free(j["device"])
            self._log(j["order_id"], "tool_hold_done", "Quản trị: đã nạp tay đơn máy treo → hoàn tất.")
            self.changed.notify_all()
            return None

    def admin_hold_cancel(self, handle):
        """«Huỷ + hoàn tiền» (adminHoldCancel): job failed (end_reason hold_cancel), đơn huỷ + hoàn đúng một lần, nhả máy."""
        with self.lock:
            j = self._job_of(int(handle))
            if not self._holding(j):
                return "Đơn không còn treo."
            j.update(self._HOLD_CLEAR)
            self._refund(j, "hold_cancel", "Cửa hàng huỷ đơn khi máy nạp gặp lỗi sau đăng nhập")
            self._device_free(j["device"])
            return None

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
                # job TREO «kẹt sau đăng nhập» không bao giờ bị coi là im lặng (treo MÃI tới khi quản trị xử lý)
                if j["status"] == "sent" and not self._holding(j) and (j["seen_at"] or j["sent_at"] or 0) < cutoff:
                    j.update(status="review", review_reason="timeout", stage="review", otp_enc=None, purchase_touched=True,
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
