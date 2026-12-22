#!/usr/bin/env python3
"""
gateway.py — khách (client) gọi API tool của WEB NẠP (shopgame_v7, đường dẫn /api/tool/farm/*). Trước đây là một dịch vụ «Topup Gateway»
riêng; nay web nạp phục vụ thẳng, cùng hợp đồng (tên lớp / tên cài đặt `gateway_*` giữ nguyên cho khỏi đổi dữ liệu đã lưu).

Tool KHÔNG nhận lệnh từ web nạp: nó tự hỏi việc khi máy trống, tự xin/lấy OTP, tự gửi ảnh và báo kết quả. Hợp đồng đầy đủ:
docs/FARM-TOOL.md của web nạp.

    gw = Gateway("https://web-nap.vn", "farm_xxx")
    r  = gw.claim("iPhoneFarm-01", "efootball")          # {"job": {...}} hoặc {"job": None}; pool = slug của game trên web nạp
    gw.progress(job_id, "login", run=job.get("run"))
    gw.result(job_id, "done", items=[...], run=job.get("run"))

«Chờ khách» (FARM-TOOL.md §4.1): web nạp bản mới trả `features` (ở `ping` và mọi phản hồi 200 của `claim`) — `pause` (tool tạm dừng job
chờ khách gỡ: không kịp nhập mã / hết lượt xin mã / sai email-mật khẩu), `run` (lần chạy của job: khách cho chạy lại thì job quay về hàng
chờ với run + 1), `login_refused` (game từ chối đăng nhập vì lý do khách không tự sửa được → web huỷ + hoàn tiền). Mọi lời báo theo job mang
`run` của job (body JSON, hoặc `?run=` với `GET otp` / `POST images`); `run` khác lần chạy hiện tại → 409 `stale_run`. Job không có `run`
(web bản cũ) thì không gửi gì thêm — đúng y lời gọi của bản trước.

«Kẹt sau đăng nhập» (FARM-TOOL.md §4.3, tính năng `login_hold`, năng lực tool `hold`): máy đã đăng nhập tài khoản khách mà lỗi ở chặng vào gói
(chưa chạm bước mua) thì TREO job (`hold`), giữ tài khoản khách, hỏi `GET jobs/{id}` chờ lệnh `hold.command` → `hold_ack`, hoặc người vận hành
bấm tiếp tục trên app (`hold_resume`). Quản trị kết thúc trên web → job `done` / `failed`.

Chỉ dùng thư viện chuẩn (urllib) — không thêm phụ thuộc.
"""
from __future__ import annotations
import http.client, json, socket, time
import urllib.error, urllib.parse, urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """API của web nạp không bao giờ chuyển hướng. Tự đi theo redirect thì header Authorization (khoá Tool)
    sẽ bị gửi sang máy chủ khác → từ chối, để lỗi 3xx nổi lên."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class GatewayError(Exception):
    """Lỗi khi gọi gateway. status=0 là lỗi mạng (không tới được máy chủ)."""

    def __init__(self, status: int, error: str, message: str = "", body: dict | None = None):
        super().__init__(f"[{status}] {error}" + (f": {message}" if message else ""))
        self.status = status
        self.error = error
        self.message = message
        self.body = body or {}

    @property
    def retryable(self) -> bool:
        """Lỗi tạm thời: mạng / 5xx / 429 → gửi lại y nguyên được. 4xx khác thì KHÔNG gửi lại."""
        return self.status == 0 or self.status >= 500 or self.status == 429

    def vi(self) -> str:
        """Câu ngắn tiếng Việt để hiện cho người vận hành."""
        if self.status == 0:
            return "Không kết nối được web nạp (" + (self.message or self.error) + ")"
        if self.status == 401:
            return "Web nạp từ chối khoá Tool (sai hoặc đã bị khoá)"
        if self.status == 429:
            return "Web nạp tạm chặn vì sai khoá quá nhiều lần"
        if self.error == "device_owned_elsewhere":
            return self.message or "Máy này đang thuộc một bản tool khác dùng cùng khoá"
        return self.message or f"Web nạp trả lỗi {self.status} ({self.error})"


def call_retry(fn, tries: int = 3, base: float = 1.0, sleep=time.sleep):
    """Gọi fn(); gặp lỗi TẠM THỜI thì chờ 1s, 2s, 4s… rồi thử lại (tối đa `tries` lần)."""
    delay = base
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except GatewayError as e:
            if not e.retryable or attempt >= tries:
                raise
            sleep(delay)
            delay = min(delay * 2, 30)


PREFIX = "/api/tool/farm"


def base_of(url: str) -> str:
    """Địa chỉ web nạp người dùng nhập → gốc trang (bỏ «/» cuối; dán cả đường dẫn API «…/api/tool/farm» cũng nhận)."""
    u = (url or "").strip().rstrip("/")
    for tail in (PREFIX, "/api/tool"):
        if u.lower().endswith(tail):
            u = u[: -len(tail)].rstrip("/")
    return u


INSTALL_HEADER = "X-Farm-Install"
# năng lực tool báo web nạp (claim + sync): «ident2» = hiểu nhận diện gói mới (dòng mốc, chữ phụ need / deny, quét hết danh sách) — web nạp chỉ
# giao gói cần nhận diện mới cho tool có năng lực này (tool cũ sẽ mua theo «số coin + giá» đơn thuần đúng ở chỗ không an toàn)
CAPS = ["ident2"]
# năng lực CHỈ báo khi xin đơn: «run» = hiểu lần chạy + tạm dừng chờ khách (FARM-TOOL.md §4.1) — web nạp chỉ giao lại job khách đã cho chạy lại
# (run > 1) cho lời xin có năng lực này (bản tool cũ không gửi `run` nên mọi lời báo của nó cho job đó sẽ bị coi là của lần chạy cũ).
# «hold» = hiểu hợp đồng «kẹt sau đăng nhập — treo chờ quản trị» (FARM-TOOL.md §4.3): web chỉ trả lại job đang TREO cho lời xin có năng lực này
# (bản thiếu năng lực nhận `job: null` + `update_required` — bản cũ sẽ chạy lại từ đầu, đăng nhập đè lên tài khoản khách đang giữ).
CLAIM_CAPS = CAPS + ["run", "hold"]


def features_of(resp) -> frozenset:
    """Tính năng web nạp báo trong phản hồi (`features` của ping / claim). Không có (web bản cũ) → tập rỗng: tool chạy đúng như trước."""
    f = (resp or {}).get("features") if isinstance(resp, dict) else None
    return frozenset(str(x) for x in f if isinstance(x, str)) if isinstance(f, list) else frozenset()


def run_of(v):
    """Đọc `run` (lần chạy của job) như web nạp / sổ đơn ghi: số nguyên ≥ 1 (int, số thực tròn, hoặc chuỗi chữ số) → int; thiếu / sai dạng
    (chữ, số âm, bool…) → None = coi như KHÔNG có (web bản cũ / dữ liệu hỏng): không gửi `run`, tính là lần chạy 1. MỘT chỗ đọc cho gateway,
    jobflow, runner — không chỗ nào tự ép kiểu (ép `int()` dữ liệu lạ thì ném lỗi giữa lúc làm đơn)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, float):
        v = int(v) if v.is_integer() else None
    elif isinstance(v, str):
        s = v.strip()
        # CHỈ chữ số ASCII 0–9: str.isdigit() nhận cả «²», «١» (chữ số Ả Rập)… mà int() ném lỗi / đọc khác ý → coi như sai dạng
        v = int(s) if s.isascii() and s.isdigit() and len(s) <= 5 else None
    return v if isinstance(v, int) and v >= 1 else None


def _with_run(body: dict, run) -> dict:
    """Thêm `run` (lần chạy của job) vào thân lời báo — chỉ khi job có `run` hợp lệ (web bản mới); không có / sai dạng = không gửi (web bản
    cũ, y như trước)."""
    n = run_of(run)
    if n is not None:
        body["run"] = n
    return body


class Gateway:
    def __init__(self, base_url: str, key: str, timeout: float = 30.0, install: str | None = None):
        self.base = base_of(base_url)
        self.key = (key or "").strip()
        self.timeout = timeout
        if not self.base or not self.key:
            raise GatewayError(0, "not_configured", "Chưa cấu hình địa chỉ / khoá web nạp")
        if install is None:
            import store
            try:
                install = store.install_id()
            except OSError as e:
                # không đọc / tạo được mã bản tool (đĩa đầy, quyền thư mục…): báo như lỗi kết nối web nạp — mọi nơi gọi đã xử lý GatewayError
                raise GatewayError(0, "install_id", "Không đọc / tạo được mã bản tool (app/data/install.json): %s" % e)
        # mã bản tool: web nạp chỉ giao máy / đơn / tiền của đơn / ví khai trên web cho đúng bản tool giữ máy (nhiều máy tính dùng chung khoá)
        self.install = install

    # ---------- lõi ----------
    def _call(self, method: str, path: str, body=None, raw: bytes | None = None,
              content_type: str | None = None, query: dict | None = None, timeout: float | None = None) -> dict:
        url = self.base + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {"Authorization": "Bearer " + self.key, "Accept": "application/json",
                   "User-Agent": "farm-tool/1.0", INSTALL_HEADER: self.install}
        data = None
        if raw is not None:
            data = raw
            headers["Content-Type"] = content_type or "application/octet-stream"
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with _OPENER.open(req, timeout=timeout or self.timeout) as resp:
                status = resp.status
                text = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if 300 <= e.code < 400:
                raise GatewayError(e.code, "redirect", "Web nạp chuyển hướng sang địa chỉ khác — kiểm tra lại địa chỉ web nạp (http/https, có www hay không)")
            text = e.read().decode("utf-8", "replace")
            j = self._json(text)
            raise GatewayError(e.code, str(j.get("error") or "http_error"),
                               str(j.get("message") or text[:200]), j)
        except (urllib.error.URLError, socket.timeout, ConnectionError, http.client.HTTPException, OSError) as e:
            # mọi lỗi đường truyền (kể cả phản hồi đứt giữa chừng) → lỗi mạng, gửi lại được
            raise GatewayError(0, "network", str(getattr(e, "reason", e)) or type(e).__name__)
        j = self._json(text)
        if not j:
            raise GatewayError(status, "bad_response", "Web nạp trả về dữ liệu không phải JSON")
        return j

    @staticmethod
    def _json(text: str) -> dict:
        try:
            d = json.loads(text)
            return d if isinstance(d, dict) else {}
        except ValueError:
            return {}

    # ---------- API tool ----------
    def ping(self) -> dict:
        return self._call("GET", PREFIX + "/ping")

    def pools(self) -> list:
        """Danh sách pool (để chọn trong giao diện)."""
        return self._call("GET", PREFIX + "/pools").get("pools") or []

    def pool(self, code: str) -> dict:
        """Cấu hình pool: trường đăng nhập, luật nhận diện, các bước, gói nạp."""
        return self._call("GET", PREFIX + "/pools/" + urllib.parse.quote(code, safe="")).get("pool") or {}

    def heartbeat(self, devices: list, active: list) -> dict:
        return self._call("POST", PREFIX + "/heartbeat", {"devices": devices, "active": active})

    def sync(self, body: dict, timeout: float = 12.0) -> dict:
        """Tự báo cho web nạp: máy nào rảnh ở kịch bản nào (+ danh mục kịch bản khi web nạp đòi). Xem presence.py.
        Trả nguyên phản hồi: {scripts_rev, need_scripts, devices, scripts}."""
        return self._call("POST", PREFIX + "/sync", body, timeout=timeout)

    def claim(self, device: str, pool: str, wallet: dict | None = None) -> dict:
        """Máy trống xin việc. `wallet` = ví của máy ở tool {currency, available ×100} (None = máy không có ví, không kiểm tiền).
        Trả nguyên phản hồi: {job|None, paused, resumed?, wallet_short?, features?} — `features_of(r)` = tính năng của web nạp; job có `run`
        (lần chạy) khi web bản mới."""
        body = {"device": device, "pool": pool, "caps": list(CLAIM_CAPS)}
        if wallet:
            body["wallet"] = {"currency": str(wallet["currency"]), "available": int(wallet["available"]),
                              "applied": [int(x) for x in (wallet.get("applied") or [])][-300:]}
        return self._call("POST", PREFIX + "/claim", body)

    def job(self, job_id: str) -> dict:
        return self._call("GET", f"{PREFIX}/jobs/{job_id}").get("job") or {}

    def progress(self, job_id: str, stage: str, message: str | None = None, run: int | None = None) -> dict:
        body = {"stage": stage}
        if message:
            body["message"] = message[:300]
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/progress", _with_run(body, run))

    def otp_request(self, job_id: str, reason: str = "first", message: str | None = None, attempt: int | None = None,
                    run: int | None = None) -> dict:
        """Xin khách nhập OTP. `attempt` = lần xin thứ mấy theo tool (đếm trong lần chạy): gửi lại cùng số (mất phản hồi) thì
        web nạp trả lại trạng thái cũ, không tốn thêm lượt."""
        body = {"reason": reason}
        if attempt:
            body["attempt"] = int(attempt)
        if message:
            body["message"] = message[:300]
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/otp/request", _with_run(body, run))

    def otp_read(self, job_id: str, wait: int = 20, run: int | None = None) -> dict:
        """Lấy OTP khách nhập; web nạp giữ kết nối tối đa `wait` giây nếu chưa có (kiểm `run` ở mỗi vòng chờ)."""
        return self._call("GET", f"{PREFIX}/jobs/{job_id}/otp", query=_with_run({"wait": int(wait)}, run), timeout=wait + 15)

    def upload_image(self, job_id: str, seq: int, kind: str, data: bytes, mime: str = "image/jpeg", timeout: float = 45,
                     run: int | None = None) -> dict:
        """Ảnh của đơn. `seq` đếm TRONG lần chạy (web lưu theo (run, seq) — ảnh lần chạy trước không bị ghi đè)."""
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/images", raw=data, content_type=mime,
                          query=_with_run({"seq": int(seq), "kind": kind}, run), timeout=timeout)

    def result(self, job_id: str, result: str, message: str | None = None, items: list | None = None,
               reason: str | None = None, run: int | None = None) -> dict:
        """Kết quả cuối. `reason` chỉ có nghĩa với `failed`: «login_refused» = game từ chối đăng nhập vì lý do khách không tự sửa được
        (web nạp huỷ đơn + hoàn tiền nếu job chưa từng tới bước mua) — chỉ gửi khi web nạp báo tính năng «login_refused»; «unavailable» = mọi
        gói của đơn là gói «1 lần» tài khoản đã mua trước đó, chưa chạm bước mua (web huỷ + hoàn) — chỉ khi web báo tính năng «unavailable_refund».
        Gói bỏ qua vì lý do đó trong một đơn còn mua được gói khác: kết quả gói `status: unavailable`, `qty_done: 0` (web hoàn gói đó)."""
        body = {"result": result}
        if message:
            body["message"] = message[:500]
        if items:
            body["items"] = items
        if reason:
            body["reason"] = reason
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/result", _with_run(body, run))

    def pause(self, job_id: str, reason: str, run: int, device: str, message: str | None = None) -> dict:
        """Tạm dừng job CHỜ KHÁCH (FARM-TOOL.md §4.1): `reason` ∈ otp_timeout | otp_limit | bad_login. Chỉ gọi khi tool CHẮC CHẮN chưa chạm
        bước mua (gửi `untouched: true`). Web nhận → job `paused`, nhả máy; gửi lại cùng lời (mất phản hồi) → 200 `replayed`.
        Từ chối: 409 stale_run / touched / conflict / not_holder / purchase_touched / stage_not_pausable / otp_pending / reason_mismatch,
        422 invalid_reason / missing_device / missing_run."""
        body = {"reason": reason, "untouched": True, "device": device}
        if message:
            body["message"] = message[:300]
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/pause", _with_run(body, run))

    # ---------- «kẹt sau đăng nhập — treo chờ quản trị» (FARM-TOOL.md §4.3, tính năng `login_hold`) ----------
    def hold(self, job_id: str, run: int, step: str, steps: list, message: str | None = None) -> dict:
        """TREO job: máy đã đăng nhập tài khoản khách (tiến độ `logged_in`), lỗi ở chặng vào gói, CHƯA chạm bước mua. `steps` = NHÃN các bước
        tiếp tục được (theo thứ tự, không trùng, ≤ 120 ký tự, 1..40), `step` = bước lỗi (có trong `steps`). KHÔNG chứa chữ đọc từ màn hình.
        200 {status: holding, hold} (gửi lại cùng bước → `replayed`). 409 not_logged_in / purchase_touched / already_holding / conflict / stale_run /
        hold_unavailable; 422 missing_run / invalid_steps / invalid_step."""
        body = {"step": step, "steps": list(steps)}
        if message:
            body["message"] = message[:300]
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/hold", _with_run(body, run))

    def hold_ack(self, job_id: str, run: int, token: str) -> dict:
        """Xác nhận lệnh «tiếp tục từ bước…» (`job.hold.command.token`) → 200 {status: running, step} (gửi lại cùng mã → `replayed`, cùng bước).
        422 invalid_token · 409 bad_token / not_holding / purchase_touched / stale_run · 410 command_expired → KHÔNG chạy, vẫn treo."""
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/hold/ack", _with_run({"token": str(token)}, run))

    def hold_resume(self, job_id: str, run: int, step: str) -> dict:
        """Người vận hành bấm «tiếp tục từ bước…» TRÊN APP: báo web TRƯỚC khi chạy → 200 {status: running, step}. 409 not_holding (đọc lại job) /
        purchase_touched / stale_run / hold_unavailable, 422 invalid_step → không chạy."""
        return self._call("POST", f"{PREFIX}/jobs/{job_id}/hold/resume", _with_run({"step": step}, run))
