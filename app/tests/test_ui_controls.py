#!/usr/bin/env python3
"""
Kiểm BỘ NÚT điều khiển một máy trên giao diện (app/web/run.js → runControlsHtml) — không cần trình duyệt, không cần phần cứng.
Lấy đúng mã nguồn các hàm từ các tệp JS của trang, chạy bằng `node` trên MỌI tổ hợp trạng thái của máy, rồi kiểm:
  • không trạng thái nào «không có nút» (luôn có đường ra);
  • không bao giờ hiện cùng lúc «Dừng máy / Tạm dừng» và «Tiếp tục»;
  • máy đang nghỉ → «Dừng máy»; đang dừng để xử lý tay → «Tiếp tục»; đang chạy → «Tạm dừng» + «Dừng»;
  • máy đang GIỮ chờ kiểm tra → «Đã kiểm tra xong»; nếu đồng thời đang dừng để xử lý tay thì CÓ CẢ «Tiếp tục»
    (không có nút này thì «Chạy lại» của kịch bản nhận đơn bị từ chối mà không gỡ được);
  • tên máy lạ không chèn được mã HTML.

    ./.venv/bin/python app/tests/test_ui_controls.py        (cần lệnh `node`; không có thì bỏ qua)
"""
from __future__ import annotations
import itertools, json, os, re, shutil, subprocess, sys
import nodejs     # noqa: E402 — chạy mã JS qua tệp tạm (dòng lệnh Windows có giới hạn độ dài)

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = 0


def page_scripts(page: str = "index.html") -> list:
    """Tên các tệp JS RIÊNG của giao diện, đúng thứ tự trang nạp — đọc từ các thẻ `<script src>` của trang (bỏ thư viện trong vuexy/).
    Thêm / bớt / đổi tên một tệp JS của trang thì các bài test giao diện tự theo, không phải sửa danh sách tệp ở đâu cả."""
    with open(os.path.join(WEB, page), encoding="utf-8") as f:
        names = [s for s in re.findall(r'<script\s+src="([^"]+)"', f.read()) if not s.startswith("vuexy/")]
    if not names:
        raise RuntimeError("không thấy thẻ <script src> nào của giao diện trong " + page)
    return names


def ui_source() -> str:
    """Mã nguồn của CẢ giao diện: các tệp JS của trang thật (index.html) nối lại theo đúng thứ tự nạp."""
    parts = []
    for name in page_scripts():
        with open(os.path.join(WEB, name), encoding="utf-8") as f:
            parts.append(f.read())
    return "\n".join(parts)


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def function_source(src: str, name: str) -> str:
    """Mã nguồn nguyên văn của `function <name>(…) {…}` trong mã giao diện `src` (đếm ngoặc nhọn, bỏ qua chuỗi và chú thích)."""
    start = src.index("function %s(" % name)
    i = src.index("{", src.index(")", start))
    depth, quote, k = 0, None, i
    while k < len(src):
        ch = src[k]
        if quote:
            if ch == "\\":
                k += 2; continue
            if quote == "`" and ch == "$" and src[k + 1] == "{":      # ${…} trong chuỗi mẫu: nhảy qua biểu thức
                d = 1; k += 2
                while d:
                    if src[k] == "{": d += 1
                    elif src[k] == "}": d -= 1
                    k += 1
                continue
            if ch == quote:
                quote = None
        elif ch in "\"'`":
            quote = ch
        elif ch == "/" and src[k + 1] == "/":
            k = src.index("\n", k); continue
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start:k + 1]
        k += 1
    raise ValueError("không tìm thấy hết hàm " + name)


def main():
    node = shutil.which("node")
    if not node:
        print("BỎ QUA: cần lệnh `node` để chạy mã giao diện.")
        return 0
    src = ui_source()
    # (bộ nút = ô «Tiếp tục từ bước…» của đơn TREO «kẹt sau đăng nhập» + các nút chạy / dừng)
    funcs = "const HOLD_PICK = {};\n" + "\n".join(function_source(src, n) for n in ("isHeld", "loginHoldHtml", "runControlsBase", "runControlsHtml", "devRunState"))
    esc_line = next(l for l in src.splitlines() if l.startswith("const esc ="))
    states = []
    for running, parked, paused, pause_req, stopping, mode, hold in itertools.product(
            (False, True), (False, True), (False, True), (False, True), (False, True), ("once", "api"), (None, "đơn T-9 cần đối soát")):
        if (paused or pause_req or stopping) and not running:
            continue                                  # các cờ này chỉ có khi máy đang chạy
        if hold and running:
            continue                                  # giữ chờ kiểm tra chỉ có khi máy đã dừng
        states.append({"running": running, "parked": parked, "paused": paused, "pause_requested": pause_req, "stopping": stopping, "mode": mode, "hold": hold})
    script = """
%s
%s
const states = %s;
const out = states.map(st => runControlsHtml("M1", st));
out.push(runControlsHtml("M1", undefined));                         // máy chưa có trạng thái gì
out.push(runControlsHtml('x"><img src=x onerror=1>', {running: false}));   // tên máy lạ
out.push(JSON.stringify(devRunState({running: 1, hold: null, parked: 1, paused: 0, pause_requested: 1, stopping: 0, run_mode: "api"})));
// đơn TREO «kẹt sau đăng nhập»: máy đang chờ lệnh (ô chọn + nút, bước lỗi chọn sẵn, nhãn lạ được vô hiệu hoá) / máy đã dừng (chỉ nhãn)
const LH = {ref: "T-48", step: "Vào gói 2. Chờ chữ «Shop»", steps: ["Vào gói 1. Tap chữ «Cửa hàng»", "Vào gói 2. Chờ chữ «Shop»", 'Mua 1. "><img src=x>'], can_resume: true};
out.push(runControlsHtml("M1", {running: true, mode: "api", login_hold: LH}));
out.push(runControlsHtml("M1", {running: true, mode: "api", login_hold: Object.assign({}, LH, {manual: true, remote: '"><img src=x>'})}));
out.push(runControlsHtml("M1", {running: false, hold: "đơn T-48 đang TREO", login_hold: Object.assign({}, LH, {can_resume: false})}));
process.stdout.write(JSON.stringify(out));
""" % (esc_line, funcs, json.dumps(states, ensure_ascii=False))
    r = nodejs.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        ok(False, "chạy được mã giao diện bằng node", r.stderr[-400:]); return 1
    html = json.loads(r.stdout)
    rows = list(zip(states, html[:len(states)]))

    def has(h, attr):
        return ("data-%s=" % attr) in h

    print("== Bộ nút điều khiển một máy (%d trạng thái) ==" % len(rows))
    ok(all(any(has(h, a) for a in ("mpause", "mresume", "mstop", "mforce", "mack")) for _, h in rows), "trạng thái nào cũng có ít nhất một nút (luôn có đường ra)",
       [s for s, h in rows if not any(has(h, a) for a in ("mpause", "mresume", "mstop", "mforce", "mack"))][:2])
    ok(not any(has(h, "mpause") and has(h, "mresume") for _, h in rows), "không bao giờ hiện cùng lúc «Dừng máy / Tạm dừng» và «Tiếp tục»",
       [s for s, h in rows if has(h, "mpause") and has(h, "mresume")][:2])
    idle = [h for s, h in rows if not s["running"] and not s["hold"] and not s["parked"]]
    ok(idle and all(has(h, "mpause") and "Dừng máy" in h and not has(h, "mstop") and not has(h, "mack") for h in idle), "máy đang nghỉ → chỉ có «Dừng máy»")
    parked = [h for s, h in rows if not s["running"] and not s["hold"] and s["parked"]]
    ok(parked and all(has(h, "mresume") and "đang dừng" in h and not has(h, "mpause") for h in parked), "máy đang dừng để xử lý tay → nhãn «đang dừng» + «Tiếp tục»")
    held = [h for s, h in rows if s["hold"] and not s["parked"]]
    ok(held and all(has(h, "mack") and "Đã kiểm tra xong" in h and not has(h, "mresume") and not has(h, "mpause") for h in held), "máy đang giữ chờ kiểm tra → «Đã kiểm tra xong»")
    both = [h for s, h in rows if s["hold"] and s["parked"]]
    ok(both and all(has(h, "mack") and has(h, "mresume") for h in both),
       "máy VỪA đang giữ chờ kiểm tra VỪA đang dừng để xử lý tay → có cả «Đã kiểm tra xong» lẫn «Tiếp tục» (không thì «Chạy lại» không gỡ được)", both[:1])
    run_plain = [h for s, h in rows if s["running"] and not s["paused"] and not s["pause_requested"] and not s["stopping"]]
    ok(run_plain and all(has(h, "mpause") and has(h, "mstop") for h in run_plain), "máy đang chạy → «Tạm dừng» + «Dừng»")
    run_paused = [h for s, h in rows if s["running"] and (s["paused"] or s["pause_requested"])]
    ok(run_paused and all(has(h, "mresume") and not has(h, "mpause") and (has(h, "mstop") or has(h, "mforce")) for h in run_paused), "máy đang chạy mà đang / sắp tạm dừng → «Tiếp tục» + «Dừng»")
    api_stopping = [h for s, h in rows if s["running"] and s["stopping"] and s["mode"] == "api"]
    ok(api_stopping and all(has(h, "mforce") and "Dừng ngay" in h for h in api_stopping), "máy nhận đơn đang dừng dần → có «Dừng ngay»")
    ok(has(html[len(states)], "mpause"), "máy chưa có trạng thái gì (chưa từng chạy) → vẫn có «Dừng máy»")
    odd = html[len(states) + 1]
    ok("<img" not in odd and "&lt;img" in odd, "tên máy chứa mã HTML được vô hiệu hoá (không chèn được thẻ)", odd[:120])
    ok(json.loads(html[len(states) + 2]) == {"running": True, "hold": None, "parked": True, "paused": 0, "pause_requested": 1, "stopping": 0, "mode": "api",
                                              "login_hold": None},
       "trạng thái lấy từ danh sách thiết bị (devRunState) mang đủ các cờ, kể cả «đang dừng» / đơn treo", html[len(states) + 2])
    lh_wait, lh_hand, lh_stop = html[len(states) + 3:len(states) + 6]
    ok("Kẹt sau đăng nhập" in lh_wait and has(lh_wait, "holdpick") and has(lh_wait, "holdgo") and has(lh_wait, "mstop")
       and 'selected>Vào gói 2. Chờ chữ «Shop»</option>' in lh_wait and "<img" not in lh_wait,
       "máy có đơn TREO đang chờ lệnh → nhãn «Kẹt sau đăng nhập» + ô «Tiếp tục từ bước…» (bước lỗi chọn sẵn, nhãn lạ vô hiệu hoá) + nút Dừng", lh_wait[:300])
    ok("đã có thao tác tay" not in lh_wait and "đã có thao tác tay" in lh_hand and "có lệnh tiếp tục từ xa đang chờ" in lh_hand and "<img" not in lh_hand,
       "đơn treo đã có thao tác tay + lệnh từ xa đang chờ → hiện cả hai nhãn", lh_hand[:400])
    ok(has(lh_wait, "manual") and has(lh_stop, "manual") and not any(has(h, "manual") for h in html[:len(states)]),
       "nút «Xử lý tay» chỉ có ở máy đang treo sau đăng nhập — máy ON HOLD đối soát / đang chạy / nghỉ thì không")
    man = nodejs.run([node, "-e", function_source(ui_source(), "manualAction") + """
const R = {left: 100, top: 50, width: 667, height: 375}, S = {w: 1334, h: 750}, P = (x, y) => ({x, y});
process.stdout.write(JSON.stringify([manualAction(P(200, 100), P(203, 101), R, S, false), manualAction(P(200, 100), P(200, 100), R, S, true),
  manualAction(P(200, 100), P(400, 100), R, S, false), manualAction(P(90, 100), P(200, 100), R, S, false), manualAction(P(200, 100), P(200, 100), R, null, false)]));"""],
                     capture_output=True, text=True, timeout=60)
    ok(man.returncode == 0 and json.loads(man.stdout) == [{"type": "tap", "x": 200, "y": 100}, {"type": "hold", "x": 200, "y": 100},
                                                        {"type": "swipe", "x1": 200, "y1": 100, "x2": 600, "y2": 100}, None, None],
       "khung «Xử lý tay»: bấm / bấm giữ / kéo trên ảnh → toạ độ ảnh thật; ngoài ảnh hoặc chưa có ảnh → không làm gì", (man.stdout, man.stderr[-300:]))
    ok("Kẹt sau đăng nhập" in lh_stop and not has(lh_stop, "holdgo") and has(lh_stop, "mack"),
       "máy đã dừng khi đơn còn treo → chỉ nhãn (không có nút tiếp tục — phải Chạy lại để máy nhận lại job)", lh_stop[:300])

    print("== Hộp kiểm tra danh mục: cuộn được kết quả, luôn có nút đóng / kiểm tra lại ==")
    css = open(os.path.join(WEB, "style.css"), encoding="utf-8").read()
    page = open(os.path.join(WEB, "index.html"), encoding="utf-8").read()
    sub = page[page.index('id="catalog-modal"'):]
    sub = sub[:sub.index('</div>\n</div>')]
    tests = "\n".join(function_source(src, n) for n in ("catalogEsc", "closeCatalog"))
    probe = """
const els = {}; const mk = id => (els[id] = {id, hidden: true, innerHTML: "", scrollTop: 4, listeners: [], onclick: null,
  addEventListener: (n, f) => { this.listeners.push(f); }, removeEventListener: (n, f) => { this.listeners = this.listeners.filter(x => x !== f); },
  focus() { this.focused = true; }});
mk("catalog-modal"); mk("catalog-body"); mk("catalog-close"); mk("catalog-again"); mk("#btn");
const $ = s => els[s.startsWith("#") ? s.slice(1) : s];
const docL = []; const doc = {addEventListener: (n, f) => docL.push(f), removeEventListener: (n, f) => { const i = docL.indexOf(f); if (i >= 0) docL.splice(i, 1); }};
globalThis.document = doc;
%s
const show = %s;
show("M1", {packages: {a: {name: "A", count: 1}}, at: 0, pool: "p", currency: "JPY", cards: 1, screens: 1}, els["#btn"]);
const first = {open: !els["catalog-modal"].hidden, top: els["catalog-body"].scrollTop};
let down = false; for (const f of [...docL]) f({key: "Escape", preventDefault() {}, stopPropagation() { down = true; }});
const after = {open: !els["catalog-modal"].hidden, down, up: true, listener: docL.length};
process.stdout.write(JSON.stringify({first, after}));
""" % (tests, function_source(src, "showCatalog"))
    r = nodejs.run([node, "-e", esc_line + '\n' + probe], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        ok(False, "chạy được showCatalog bằng node", r.stderr[-220:])
    else:
        st = json.loads(r.stdout)
        ok(st["first"] == {"open": True, "top": 0} and st["after"] == {"open": False, "down": True, "up": True, "listener": 0},
           "mở kết quả danh mục: cuộn từ đầu; Esc đóng không lọt xuống dưới; gỡ listener", st)
    ok(all(x in css for x in ('max-height: calc(100vh - 2rem)', 'overflow-y: auto', 'box-sizing: border-box', 'scrollbar-gutter: stable')),
       "CSS hộp danh mục: giới hạn chiều cao, phần kết quả tự cuộn, box-sizing không tràn padding")
    ok(all(x in sub for x in ('class="modal-box catalog-box"', 'class="catalog-head"', 'id="catalog-close"', 'id="catalog-body" class="catalog-body"', 'class="catalog-foot"', 'id="catalog-again"')),
       "hộp danh mục: tiêu đề + Đóng, kết quả trong vùng cuộn, Kiểm tra lại ngoài vùng cuộn")

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
