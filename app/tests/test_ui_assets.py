#!/usr/bin/env python3
"""
TỆP CỦA TRANG BỊ THIẾU lúc mở app (máy thật 28-12, 31-12-2026 và 02-01-2027: cửa sổ hiện mọi trang chồng nhau, bảng thành chữ xếp dọc, hoặc đứng ở «Đang kết nối…»).

  Dựng index.html THẬT (chèn API giả _mock.js như webdev.py chèn cầu nối) bằng Edge / Chrome KHÔNG CỬA SỔ, trên một máy chủ biết làm hỏng đúng tệp cần thử
  (đóng ngang, rỗng, cắt cụt, không bao giờ trả lời), và đếm từng yêu cầu. Trang tự gửi tình trạng của nó về máy chủ thử vài lần mỗi giây.
    a. kiểm tĩnh: dấu «đã áp dụng» của style.css, dấu «đã chạy» của từng tệp JS;
    b. bộ canh tệp nội tuyến trong index.html: thiếu CSS → nạp lại tại chỗ; thiếu JS → tải lại trang lúc khởi động, có trần; đang thao tác thì chờ; đủ tệp thì im;
    c. nguồn gốc: máy chủ thật của pywebview, luồng nhận chậm một nhịp → bản hàng chờ 5 mất tệp, bản gui._deepen_ui_queue thì không.

    ./.venv/bin/python app/tests/test_ui_assets.py        (cần Edge / Chrome cho phần b, c; cần pywebview cho phần c; thiếu thì nói rõ phần nào bị bỏ qua)
"""
from __future__ import annotations
import collections, concurrent.futures, http.server, json, mimetypes, os, re, shutil, socket, socketserver, struct, subprocess, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
os.environ["IPF_NO_TELEGRAM"] = "1"
from test_ui_controls import page_scripts
from test_ui_rows import find_browser

WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = SKIP = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name, flush=True)
    else:
        FAIL += 1; print("  ✗", name, "→", json.dumps(ctx, ensure_ascii=False, default=str)[:900] if ctx is not None else "", flush=True)


def skip(what):
    global SKIP
    SKIP += 1; print("  (BỎ QUA %s)" % what, flush=True)


def read(name):
    with open(os.path.join(WEB, name), encoding="utf-8") as f:
        return f.read()


# Chạy trong trang, trước core.js: API giả + reload_ui như gui.py (điều hướng tới địa chỉ khác), đếm init(), gửi tình trạng về máy chủ thử.
PROBE = """<script src="%(base)s/_mock.js"></script>
<script>(() => {
  const SAY = "%(base)s/__said", born = Date.now();
  window.pywebview.api.reload_ui = () => { setTimeout(() => { const u = new URL(location.href); u.searchParams.set("_r", Date.now()); location.href = u.href; }, 100); return Promise.resolve({ ok: true }); };
  const fn = (n) => { try { return (0, eval)("typeof " + n) === "function"; } catch (e) { return false; } };
  const look = () => {
    const box = document.querySelector("#boot-error"), vis = (x) => getComputedStyle(x).display !== "none", sheets = [...document.querySelectorAll('link[rel="stylesheet"]')].map(l => l.getAttribute("href").split("?")[0]);
    let n = 0; try { n = Number(sessionStorage.getItem("inits") || 0); } catch (e) { n = window.__n || 0; }
    const key = (() => { try { return sessionStorage.getItem("ipf-asset-reload"); } catch (e) { return "chan"; } })();
    return { at: Date.now() - born, ready: document.readyState, views: [...document.querySelectorAll(".view")].filter(vis).map(x => x.id), inits: n, here: window.__n || 0, bar: box && !box.hidden ? box.textContent : "", links: sheets, key,
      styled: getComputedStyle(document.querySelector("#modal") || document.body).position === "fixed", style: getComputedStyle(document.documentElement).getPropertyValue("--ipf-style").trim(),
      core: getComputedStyle(document.documentElement).getPropertyValue("--bs-primary").trim() !== "", ask: fn("confirmBox") ? !document.querySelector("#confirm-modal").hidden : null, conn: (document.querySelector("#conn-text") || {}).textContent, mark: window.__mark || "" };
  };
  window.__look = look;
  // init() là hàm khai báo ở main.js: bọc lại ngay khi có, trước nhịp hỏi cầu nối đầu tiên (100 ms)
  const wrap = setInterval(() => { if (typeof window.init !== "function" || window.init.__w) return; const f = window.init; window.init = function () { window.__n = (window.__n || 0) + 1; try { sessionStorage.setItem("inits", Number(sessionStorage.getItem("inits") || 0) + 1); } catch (e) {} return f(); }; window.init.__w = 1; }, 5);
  setInterval(() => { try { fetch(SAY, { method: "POST", mode: "no-cors", body: JSON.stringify(look()) }).catch(() => {}); } catch (e) {} }, 250);
})();</script>
<script>%(extra)s</script>
"""


class Site:
    """Máy chủ thử: phát app/web; `plan` = {tên tệp: [cách hỏng của yêu cầu thứ 1, thứ 2…]}, phần tử cuối lặp lại khi `forever`. Ghi lại mọi yêu cầu + lời trang nói."""
    def __init__(self, plan=None, forever=False, extra="", edit=None, start="index.html"):
        self.plan, self.forever, self.asks, self.said, self.cv = plan or {}, forever, [], [], threading.Condition()
        self.extra, self.edit, self.start, self.stop = extra, edit, start, threading.Event()
        site = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                with site.cv:
                    site.said.append(json.loads(body)); site.cv.notify_all()
                self.send_response(204); self.end_headers()

            def do_GET(self):
                path, _, query = self.path.partition("?")
                name = path.lstrip("/")
                with site.cv:
                    nth = sum(1 for a in site.asks if a[0] == name)
                    site.asks.append((name, query))
                hows = site.plan.get(name) or []
                how = hows[nth] if nth < len(hows) else hows[-1] if hows and site.forever else "ok"
                if how == "drop":                                   # như kết nối bị từ chối: không có câu trả lời nào
                    self.close_connection = True
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh" if os.name == "nt" else "ii", 1, 0))
                    return
                if how == "hang":
                    site.stop.wait(120)
                    self.close_connection = True
                    return
                full = os.path.join(WEB, *name.split("/"))
                if not os.path.isfile(full):
                    self.send_error(404); return
                with open(full, "rb") as f:
                    data = f.read()
                if name in ("index.html", "_test.html"):
                    data = site.page(data.decode("utf-8")).encode("utf-8")
                data = {"empty": b"", "cut": data[:len(data) // 2]}.get(how, data)
                self.send_response(200)
                self.send_header("Content-Type", (mimetypes.guess_type(name)[0] or "application/octet-stream") + ("; charset=utf-8" if name.endswith((".js", ".css", ".html")) else ""))
                self.send_header("Content-Length", str(len(data))); self.send_header("Cache-Control", "no-store")
                self.end_headers(); self.wfile.write(data)

        class S(http.server.ThreadingHTTPServer):
            request_queue_size = 128
            def handle_error(self, *a): pass
        self.httpd = S(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def page(self, html):
        html = self.edit(html) if self.edit else html
        probe = PROBE if '<script src="_mock.js">' not in html else PROBE.split("\n", 1)[1]      # trang thử tự nạp API giả rồi
        return re.sub(r'<script\s+src="core\.js"', lambda m: probe % {"base": self.base, "extra": self.extra} + m[0], html, count=1)

    def close(self):
        self.stop.set(); self.httpd.shutdown(); self.httpd.server_close()

    def n(self, name, query=None):
        with self.cv:
            return sum(1 for a in self.asks if a[0] == name and (query is None or query in a[1]))

    def wait(self, want, secs):
        """Tình trạng ĐẦU TIÊN (từ lúc gọi) thoả `want`; hết giờ thì tình trạng cuối cùng."""
        end, i = time.monotonic() + secs, 0
        with self.cv:
            i = max(0, len(self.said) - 1)
            while True:
                while i < len(self.said):
                    if want(self.said[i]):
                        return self.said[i]
                    i += 1
                left = end - time.monotonic()
                if left <= 0:
                    return dict(self.said[-1], HET_GIO=True) if self.said else {"HET_GIO": True}
                self.cv.wait(left)

    def rest(self, secs):
        time.sleep(secs)
        with self.cv:
            return self.said[-1] if self.said else {}


class Tab:
    """Một Edge / Chrome không cửa sổ, hồ sơ riêng, mở đúng một trang; tắt theo PID của chính nó."""
    def __init__(self, browser, url):
        self.dir = tempfile.mkdtemp(prefix="uiassets-")
        self.p = subprocess.Popen([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking",
                                   "--mute-audio", "--remote-debugging-port=0", "--user-data-dir=" + self.dir, "--window-size=1280,840", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def close(self):
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True)
        else:
            self.p.kill()
        self.p.wait(20)
        for _ in range(20):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not os.path.exists(self.dir):
                return
            time.sleep(0.25)


def healthy(s):
    return s.get("ready") == "complete" and s.get("style") == "1" and s.get("styled") and s.get("here") == 1 and s.get("views") == ["view-monitor"] and s.get("bar") == "" and s.get("conn") == "Đã kết nối"


CASES = []


def case(**kw):
    def put(fn):
        CASES.append((fn, kw)); return fn
    return put


# mỗi ca trả về danh sách (đạt?, tên, ngữ cảnh) — in ra theo đúng thứ tự khai báo
@case()
def c_healthy(s):
    got = s.wait(healthy, 30); after = s.rest(4)
    want = collections.Counter(["index.html"] + re.findall(r'(?:<link rel="stylesheet" href|<script\s+src)="([^"]+)"', read("index.html")))
    mine = collections.Counter(n for n, q in s.asks if n in want)
    return [(healthy(after) and mine == want and not any("_a=" in q for _, q in s.asks) and after["key"] is None and after["inits"] == 1,
             "đủ tệp: mỗi tệp được hỏi đúng MỘT lần, không tải lại trang, init() chạy một lần, không dải lỗi", (got, after, mine - want, want - mine))]


@case(edit=lambda h: re.sub(r"(?s)<script>\s*\(\(\) => \{\s*const CSS_WAIT.*?</script>", "", h))
def c_same_as_before(s):
    s.wait(healthy, 30); s.rest(2)
    return [(CASE_ASKS["c_healthy"] == sorted(s.asks) and "__ipfAssets" not in s.page(read("index.html")).split("<body>")[0], "…và danh sách yêu cầu y hệt trang không có bộ canh", (len(s.asks), len(CASE_ASKS["c_healthy"])))]


for how, what in (("drop", "bị từ chối kết nối"), ("empty", "trả về rỗng"), ("cut", "bị cắt cụt giữa chừng")):
    @case(plan={"style.css": [how]})
    def c_css_once(s, what=what):
        got = s.wait(healthy, 30); after = s.rest(2)
        return [(healthy(got) and healthy(after) and s.n("style.css") == 2 and s.n("style.css", "_a=") == 1 and s.n("index.html") == 1 and after["inits"] == 1 and after["links"][-1] == "style.css" and len(after["links"]) == 6,
                 "style.css %s lần đầu → tự nạp lại đúng tệp đó một lần, hết vỡ; không tải lại trang, vẫn đứng cuối các tệp CSS" % what, (got, after, s.n("style.css")))]


@case(plan={"style.css": ["hang"]})
def c_css_hang(s):
    # (không đòi readyState «complete»: Chromium có lúc giữ yêu cầu đã bỏ tới lần dọn bộ nhớ kế tiếp, sự kiện load của trang chờ theo)
    good = lambda x: healthy(dict(x, ready="complete"))
    got = s.wait(good, 50)
    return [(good(got) and s.n("style.css") == 2 and s.n("index.html") == 1, "style.css không bao giờ trả lời → sau 20 giây bỏ, nạp lại, trang hiện đúng kiểu, init() chạy", (got, s.n("style.css")))]


@case(plan={"style.css": ["drop"]}, forever=True)
def c_css_always(s):
    early = s.wait(lambda x: x["ready"] == "complete" and x["here"] == 1, 30)
    end = s.wait(lambda x: "5 lần không được" in x["bar"], 40); after = s.rest(5)
    return [(early["views"] == ["view-monitor"] and after["views"] == ["view-monitor"] and after["style"] == "", "style.css hỏng MỌI lần: vẫn chỉ một trang hiện (luật nội tuyến), thứ đang ẩn vẫn ẩn", (early, after)),
            ("style.css" in end["bar"] and "«Tải lại GD»" in end["bar"] and after["bar"] == end["bar"], "…dải lỗi nói thiếu style.css + bấm «Tải lại GD»", end),
            (s.n("style.css") == 6 and s.n("index.html") == 1 and after["inits"] == 1, "…đúng 5 lần nạp lại rồi thôi, không tải lại trang, init() vẫn chạy", (s.n("style.css"), s.n("index.html"), after["inits"]))]


@case(plan={"style.css": ["drop"]}, forever=True, edit=lambda h: re.sub(r"(?s)<style>.*?</style>", "", h, count=1))
def c_css_always_red(s):
    got = s.wait(lambda x: x["ready"] == "complete" and x["here"] == 1, 30)
    return [(len(got["views"]) > 5, "…tự chứng minh: bỏ luật nội tuyến → mọi trang hiện chồng nhau như máy thật", got)]


@case(plan={"vuexy/assets/vendor/css/core.css": ["drop"]})
def c_css_vuexy(s):
    got = s.wait(lambda x: healthy(x) and x["core"], 30)
    return [(healthy(got) and got["core"] and s.n("vuexy/assets/vendor/css/core.css") == 2 and s.n("index.html") == 1, "một tệp CSS của vuexy hỏng lần đầu → cũng tự nạp lại tại chỗ", got)]


@case(plan={"style.css": ["drop", "drop", "drop"]}, extra="window.__mark = ''; const __t = setInterval(() => { if (window.__n) { clearInterval(__t); confirmBox('Dừng máy?').then(() => {}); window.__mark = 'dau'; } }, 50);")
def c_css_while_asking(s):
    got = s.wait(lambda x: x["style"] == "1" and x["ask"], 30); after = s.rest(3)
    return [(got.get("ask") and after["ask"] and after["mark"] == "dau" and after["style"] == "1" and after["bar"] == "" and s.n("index.html") == 1, "đang mở hộp xác nhận mà style.css tới muộn → tự chữa tại chỗ, hộp còn nguyên, không tải lại trang", (got, after))]


for how, what in (("drop", "bị từ chối kết nối"), ("empty", "trả về rỗng"), ("cut", "bị cắt cụt")):
    @case(plan={"esp.js": [how]})
    def c_js_once(s, what=what):
        got = s.wait(healthy, 30); after = s.rest(3)
        return [(healthy(got) and healthy(after) and s.n("index.html") == 2 and after["inits"] == 1 and after["key"] is None, "esp.js %s lần đầu → tự tải lại trang đúng một lần lúc khởi động; init() chỉ chạy ở lần đủ tệp" % what, (got, after, s.n("index.html")))]


@case(plan={"main.js": ["drop"]})
def c_js_main(s):
    got = s.wait(healthy, 40)
    return [(healthy(got) and s.n("index.html") == 2, "chính main.js hỏng lần đầu → vẫn tự chữa (bộ canh không nhờ tệp nào của trang)", (got, s.n("index.html")))]


@case(plan={"esp.js": ["hang"]})
def c_js_hang(s):
    got = s.wait(healthy, 60)
    return [(healthy(got) and s.n("index.html") == 2, "esp.js không bao giờ trả lời → sau 20 giây tự tải lại trang, chạy bình thường", (got, s.n("index.html")))]


@case(plan={"esp.js": ["drop"], "ket.png": ["hang"]}, edit=lambda h: h.replace("<body>", '<body><img src="ket.png" hidden>', 1))
def c_js_load_stuck(s):
    got = s.wait(healthy, 60)
    return [(healthy(got) and s.n("index.html") == 2, "thiếu esp.js mà sự kiện load của trang bị một yêu cầu khác giữ mãi → sau 20 giây vẫn tự tải lại", (got, s.n("index.html")))]


@case(plan={"esp.js": ["drop"]}, forever=True)
def c_js_always(s):
    end = s.wait(lambda x: "Tự tải lại trang không được" in x["bar"], 60); seen = s.n("index.html"); after = s.rest(10)
    return [(seen == 4 and s.n("index.html") == 4, "esp.js hỏng MỌI lần → tự tải lại đúng 3 lần rồi thôi, không lặp vô hạn", (seen, s.n("index.html"))),
            ("thiếu tệp mã esp.js —" in end["bar"] and "«Tải lại GD»" in end["bar"] and after["bar"] == end["bar"] and after["inits"] == 0 and after["conn"] == "Thiếu tệp giao diện" and after["views"] == ["view-monitor"],
             "…dải lỗi nói đúng tệp thiếu + phải làm gì, init() không chạy nửa chừng", (end, after))]


@case(plan={"core.js": ["drop"]}, forever=True)
def c_js_core(s):
    end = s.wait(lambda x: "Tự tải lại trang không được" in x["bar"], 60)
    return [(s.n("index.html") == 4 and "thiếu tệp mã core.js —" in end["bar"] and "kể cả «Dừng tất cả»" in end["bar"] and "farm stop" in end["bar"],
             "core.js hỏng mọi lần (các tệp sau lỗi theo) → dải lỗi chỉ nêu core.js, nói cả «Dừng tất cả» không dùng được + cách dừng khác", (end, s.n("index.html")))]


@case(plan={"core.js": ["drop"] * 4}, extra="setInterval(() => { const b = document.querySelector('#boot-error'); if (b && b.textContent.includes('Tự tải lại trang không được')) document.querySelector('#btn-reload-ui').click(); }, 500);")
def c_js_core_click(s):
    got = s.wait(healthy, 60)
    return [(healthy(got) and s.n("index.html") == 5, "…hết lượt rồi bấm «Tải lại GD» vẫn có tác dụng dù main.js không chạy được", (got, s.n("index.html")))]


@case(plan={"vuexy/assets/vendor/js/menu.js": ["drop"]}, forever=True)
def c_js_vuexy(s):
    end = s.wait(lambda x: "Tự tải lại trang không được" in x["bar"] and x["here"] == 1, 60); after = s.rest(2)
    return [(s.n("index.html") == 4 and "menu.js" in after["bar"] and after["conn"] == "Đã kết nối" and after["here"] == 1, "chỉ thiếu tệp JS của vuexy mọi lần → hết lượt thì app vẫn khởi động (như trước nay), có dải lỗi", (end, after, s.n("index.html")))]


@case(plan={"esp.js": ["drop"]}, extra="window.__mark = ''; const __t = setInterval(() => { if (document.readyState !== 'complete' || location.search) return; clearInterval(__t); confirmBox('Dừng máy?').then(() => {}); window.__mark = 'dau';"
      " setTimeout(() => { window.__close = 1; document.querySelector('#confirm-cancel').click(); }, 7000); }, 50);")
def c_js_while_asking(s):
    got = s.wait(lambda x: x["ask"] and "Trang sẽ tự tải lại khi bạn đóng hộp thoại" in x["bar"], 20); held = s.rest(3); n = s.n("index.html")
    end = s.wait(healthy, 30)
    return [(got.get("ask") and held["ask"] and held["mark"] == "dau" and n == 1, "thiếu tệp JS mà hộp xác nhận đang mở → KHÔNG tải lại trang, dải lỗi nói đang chờ", (got, held, n)),
            (healthy(end) and s.n("index.html") == 2, "…đóng hộp rồi mới tải lại, chạy bình thường", (end, s.n("index.html")))]


@case(plan={"esp.js": ["drop"]}, extra="const __t = setInterval(() => { if (document.readyState !== 'complete' || location.search) return; clearInterval(__t); const i = document.createElement('input'); i.id = 'go'; document.body.appendChild(i); i.focus(); setTimeout(() => i.blur(), 6000); }, 20);")
def c_js_while_typing(s):
    s.wait(lambda x: "rời ô đang gõ" in x["bar"], 20); s.rest(2); n = s.n("index.html"); end = s.wait(healthy, 30)
    return [(n == 1 and healthy(end) and s.n("index.html") == 2, "…đang gõ trong một ô cũng vậy; rời ô thì mới tải lại", (n, end, s.n("index.html")))]


@case(edit=lambda h: h.replace('data-fn="handleEsp"', 'data-fn="hamDaDoiTen"'))
def c_js_wrong_fn(s):
    end = s.wait(lambda x: "Tự tải lại trang không được" in x["bar"], 60); after = s.rest(3)
    return [(s.n("index.html") == 4 and "esp.js" in end["bar"] and "«Tải lại GD»" in end["bar"] and after["bar"] == end["bar"] and after["views"] == ["view-monitor"] and after["styled"] and after["conn"] == "Thiếu tệp giao diện",
             "data-fn khai sai (hàm đổi tên mà quên sửa thẻ) → không màn trắng: trang vẫn hiện, dải lỗi nêu đúng tệp, tải lại đúng 3 lần rồi thôi", (end, after, s.n("index.html")))]


@case(start="_test.html")
def c_test_page(s):
    got = s.wait(healthy, 30); after = s.rest(3)
    names = ["_test.html"] + re.findall(r'(?:<link rel="stylesheet" href|<script\s+src)="([^"]+)"', read("_test.html"))
    mine = collections.Counter(n for n, _ in s.asks if n in names)
    return [(healthy(got) and healthy(after) and mine == collections.Counter(names) and mine["_mock.js"] == 1 and after["key"] is None, "trang thử _test.html (có thêm _mock.js): bộ canh không báo oan, mỗi tệp hỏi một lần, không tải lại", (got, after))]


@case(plan={"esp.js": ["drop"]}, edit=lambda h: h.replace("<head>", "<head><script>Object.defineProperty(window, 'sessionStorage', { get() { throw new Error('chặn'); } });</script>", 1))
def c_js_no_count(s):
    got = s.wait(lambda x: "Tự tải lại trang không được" in x["bar"], 20); s.rest(5)
    return [("esp.js" in got["bar"] and s.n("index.html") == 1, "không đếm được số lần (sessionStorage bị chặn) → không tự tải lại lần nào, báo ngay", (got, s.n("index.html")))]


CASE_ASKS = {}


def run_case(browser, item):
    fn, kw = item
    s = Site(**kw); t = Tab(browser, s.base + "/" + s.start)
    try:
        got = fn(s)
        CASE_ASKS.setdefault(fn.__name__, sorted(s.asks))
        return got
    except Exception as e:
        return [(False, fn.__name__, repr(e))]
    finally:
        t.close(); s.close()


def static_part():
    print("== a. Kiểm tĩnh ==")
    html, css = read("index.html"), read("style.css")
    ok(re.search(r":root \{ --ipf-style: 1; \}\s*$", css) is not None and css.count("--ipf-style:") == 1, "dấu «đã áp dụng» là luật CUỐI CÙNG của style.css (tệp bị cắt cụt là mất dấu)", css[-120:])
    bad = []
    for name in page_scripts():
        fn = re.search(r'<script src="%s" data-fn="(\w+)"></script>' % re.escape(name), html)
        last = re.findall(r"(?m)^(?:async )?function (\w+)", read(name))[-1:]
        if not fn or [fn[1]] != last:
            bad.append((name, fn and fn[1], last))
    ok(not bad, "mỗi tệp JS của app khai ở data-fn đúng hàm cấp ngoài CUỐI CÙNG của nó (đổi hàm thì sửa thẻ)", bad)
    ok("_mock.js" not in html and page_scripts("_test.html") == ["_mock.js"] + page_scripts(), "_mock.js chỉ có ở trang thử, không lọt vào trang thật", page_scripts("_test.html"))
    ok(html.index("<style>") < html.index("const CSS_WAIT") < html.index("<link rel=\"stylesheet\""), "luật nội tuyến + bộ canh đứng trước mọi tệp của trang")


def stall_queue(server_cls, conns=20, secs=1.0):
    """Máy chủ `server_cls` mà luồng nhận chưa chạy: bao nhiêu trong `conns` kết nối vào được."""
    srv = server_cls(("127.0.0.1", 0), None, bind_and_activate=True)
    res = [None] * conns
    def go(i):
        c = socket.socket(); c.settimeout(secs)
        try: c.connect(srv.server_address); res[i] = c
        except OSError: c.close()
    ts = [threading.Thread(target=go, args=(i,)) for i in range(conns)]
    for t in ts: t.start()
    for t in ts: t.join()
    got = sum(1 for c in res if c)
    for c in res:
        if c: c.close()
    srv.server_close()
    return got


def server_part(browser):
    print("== c. Máy chủ của pywebview: hàng chờ kết nối ==")
    sys.modules.pop("webview", None)
    try:
        from webview import http as web_http
    except ImportError:
        skip("phần c: máy không có pywebview"); return
    import gui
    plain, seen = web_http.make_server, []

    def spy(*a, **k):                                   # đứng ngay trên make_server thật của wsgiref: thấy đúng lớp máy chủ được dựng
        srv = plain(*a, **k); seen.append(srv); return srv

    def serve(site, deepen, stall):
        """Dựng máy chủ THẬT của pywebview trên một bản sao của trang; sau khi trả index.html, luồng nhận đứng `stall` giây một lần."""
        web_http.make_server = spy
        if deepen:
            gui._deepen_ui_queue()
        d = tempfile.mkdtemp(prefix="uiqueue-"); web = os.path.join(d, "web")
        shutil.copytree(WEB, web)
        with open(os.path.join(web, "index.html"), "w", encoding="utf-8") as f:
            f.write(site.page(read("index.html")))
        addr, _, _ = web_http.start_server([os.path.join(web, "index.html")])
        for _ in range(100):
            if seen: break
            time.sleep(0.05)
        srv = seen.pop(); base, app, due = srv._handle_request_noblock, srv.get_app(), [0]
        srv.asked = []

        def note(env, start):
            srv.asked.append((env["PATH_INFO"], env.get("QUERY_STRING", "")))
            if env["PATH_INFO"] == "/index.html" and not due[0]: due[0] = 1
            return app(env, start)

        def slow():
            if due[0] == 1:
                due[0] = 2; time.sleep(stall)
            base()
        srv.set_app(note); srv._handle_request_noblock = slow
        return srv, addr, d
    try:
        size = socketserver.TCPServer.request_queue_size
        s0 = Site(); srv0, _, d0 = serve(s0, False, 0); srv1, _, d1 = serve(s0, True, 0)
        ok(srv0.request_queue_size == 5 and srv1.request_queue_size == gui.UI_QUEUE >= 64 and socketserver.TCPServer.request_queue_size == size and type(srv1).__mro__[1].__name__ == type(srv0).__name__,
           "pywebview để hàng chờ mặc định 5; gui._deepen_ui_queue nới lên %d, chỉ cho máy chủ đó" % gui.UI_QUEUE, (srv0.request_queue_size, srv1.request_queue_size, socketserver.TCPServer.request_queue_size))
        if os.name == "nt":
            few, many = stall_queue(type(srv0)), stall_queue(type(srv1))
            ok(few < 20 and many == 20, "luồng nhận bận: hàng 5 từ chối bớt (%d/20 vào được), hàng mới nhận đủ 20/20" % few, (few, many))
        for x in (srv0, srv1): x.shutdown(); x.server_close()
        for x in (d0, d1): shutil.rmtree(x, ignore_errors=True)
        s0.close()
        again = web_http.make_server; gui._deepen_ui_queue()
        ok(web_http.make_server is again, "gọi lại không bọc chồng")
        if not browser:
            skip("dựng trang trên máy chủ của pywebview: máy không có Edge / Chrome")
        else:
            for deepen in (False, True):
                lost = 0
                for k in range(3):
                    s = Site(); srv, addr, d = serve(s, deepen, 0.5)
                    t = Tab(browser, addr + "index.html")
                    try:
                        got = s.wait(healthy, 40)
                    finally:
                        t.close(); srv.shutdown(); srv.server_close(); s.close(); shutil.rmtree(d, ignore_errors=True)
                    healed = [a for a in srv.asked if "_a=" in a[1]] or sum(1 for a in srv.asked if a[0].endswith("index.html")) > 1
                    lost += bool(healed)
                    if not healthy(got):
                        ok(False, "trang trên máy chủ của pywebview (nới hàng chờ: %s, lần %d) cuối cùng phải bình thường" % (deepen, k + 1), got)
                if deepen:
                    ok(lost == 0, "luồng nhận đứng 0,5 giây ngay sau index.html, hàng chờ đã nới → 3/3 lần đủ tệp ngay từ đầu, không phải tự chữa", lost)
                elif os.name == "nt":
                    ok(lost > 0, "…hàng chờ 5 của pywebview → mất tệp (%d/3 lần) và trang tự chữa được" % lost, lost)
    finally:
        web_http.make_server = plain
    # pywebview đổi cách gọi make_server: vẫn phải dựng được máy chủ (ném lỗi trong luồng máy chủ là cửa sổ trắng) + có dòng nhật ký
    logs, called = len(gui.RUNNER.logs), []
    web_http.make_server = lambda *a, **k: called.append((a, k)) or "máy chủ"
    try:
        gui._deepen_ui_queue(); back = web_http.make_server("h", 1, "app")
    finally:
        web_http.make_server = plain
    said = list(gui.RUNNER.logs)[logs:]
    ok(back == "máy chủ" and called == [(("h", 1, "app"), {})] and len(said) == 1 and "hàng chờ" in said[0]["text"], "pywebview gọi make_server kiểu khác → máy chủ vẫn dựng như cũ, nhật ký nói rõ", (back, called, said))
    logs, real = len(gui.RUNNER.logs), sys.modules.get("webview")
    sys.modules["webview"] = types.SimpleNamespace()
    try:
        gui._deepen_ui_queue()
    finally:
        sys.modules["webview"] = real
    said = list(gui.RUNNER.logs)[logs:]
    ok(len(said) == 1 and "hàng chờ" in said[0]["text"], "pywebview đổi cấu trúc → không ném lỗi, nhật ký nói rõ", said)


def main():
    static_part()
    browser = find_browser()
    print("== b. Bộ canh tệp của trang ==")
    if not browser:
        skip("phần b: máy không có Edge / Chrome")
    else:
        only = sys.argv[1:]
        todo = [c for c in CASES if not only or any(c[0].__name__.startswith(o) for o in only)]
        first = [c for c in todo if c[0] is c_healthy]                # ca sau so danh sách yêu cầu với ca này
        done = {id(c): run_case(browser, c) for c in first}
        with concurrent.futures.ThreadPoolExecutor(2) as pool:        # (chờ là chính: hai trình duyệt cùng lúc)
            rest = [c for c in todo if c not in first]
            done.update(zip(map(id, rest), pool.map(lambda c: run_case(browser, c), rest)))
        for c in todo:
            for cond, name, ctx in done[id(c)]:
                ok(cond, name, ctx)
    if not sys.argv[1:] or "server" in sys.argv[1:]:
        server_part(browser)
    print("\n%s%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL), " (BỎ QUA %d phần)" % SKIP if SKIP else ""))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
