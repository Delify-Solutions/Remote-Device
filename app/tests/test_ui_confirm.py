#!/usr/bin/env python3
"""
Kiểm HỘP HỎI «có chắc không» của giao diện (app/web/core.js — confirmBox / noticeBox) và MỌI chỗ gọi nó. Không cần trình duyệt, không đụng máy thật.

Vì sao có: hộp confirm() / alert() của trình duyệt làm ĐỨNG luồng JS của cửa sổ → Python đẩy lệnh sang không được trả lời → sau 30 giây app tự báo
«giao diện KHÔNG PHẢN HỒI» (báo động giả). Hộp của app không chặn gì — đổi lại, chỗ gọi quên `await` thì thao tác chạy mà KHÔNG HỎI (`!Promise`
luôn sai), và trang vẫn chạy bên dưới nên trạng thái lúc làm có thể khác lúc hỏi. Ba lớp kiểm:
  a. TĨNH: không còn hộp chặn nào; mọi confirmBox( đều đứng sau `await` (tự chứng minh bắt được lỗi, trên bản sao trong thư mục tạm);
  b. HỘP: mã thật của core.js trên một DOM nhỏ có tiêu điểm, đường đi sự kiện và hành vi bấm nút bằng phím như trình duyệt; đồng hồ giả (không chập chờn);
  c + d. TỪNG CHỖ GỌI: mã thật của cả trang; hộp hỏi giả trả LỜI HỨA do bài test trả lời, sau khi (d) đã đổi trạng thái bên dưới.

    ./.venv/bin/python app/tests/test_ui_confirm.py        (cần lệnh `node`; không có thì chỉ chạy phần tĩnh)
"""
from __future__ import annotations
import json, os, re, shutil, sys, tempfile
import nodejs     # noqa: E402 — chạy mã JS qua tệp tạm (dòng lệnh Windows có giới hạn độ dài)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ui_controls import page_scripts

WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


# ---------------------------------------------------------------- a. kiểm tĩnh
ASKERS = ("confirmBox", "askLeave", "routeLeave")       # hàm trả LỜI HỨA «có được phép không»: thiếu await = coi như luôn được phép


def static_faults(web: str, files: list) -> list:
    """Các chỗ sai trong mã giao diện ở thư mục `web`: [(tệp, dòng, vì sao)]. Quét cả chú thích (nhắc tới hộp chặn thì viết «confirm» không kèm ngoặc)."""
    out = []
    for name in files:
        with open(os.path.join(web, name), encoding="utf-8") as f:
            src = f.read()
        def add(m, why):
            out.append((name, src.count("\n", 0, m.start()) + 1, why))
        for m in re.finditer(r"\b(?:window|self|globalThis|top|parent)\s*(?:\.\s*|\[\s*['\"`])(?:confirm|alert|prompt)\b", src):
            add(m, "hộp chặn của trình duyệt: " + m.group(0))
        for m in re.finditer(r"(?<![\w$.])(?:confirm|alert|prompt)\s*\(", src):
            add(m, "hộp chặn của trình duyệt: " + m.group(0))
        for fn in ASKERS:
            for m in re.finditer(r"(?<![\w$.])%s\b" % fn, src):
                before, after = src[:m.start()], src[m.end():]
                if re.search(r"\bfunction\s+$", before):
                    continue                                  # dòng định nghĩa
                if not after.startswith("("):
                    if re.search(r"[=(,:?]\s*$", before) and not re.search(r"(?m)//[^\n]*$", before.rsplit("\n", 1)[-1]):
                        add(m, fn + " bị chuyển đi như một giá trị (không kiểm được await)")
                    continue
                if not re.search(r"\bawait\s+$", before):
                    add(m, fn + "( không có await ngay trước")
    return out


def static_part():
    print("== a. Kiểm tĩnh: không còn hộp chặn, mọi câu hỏi đều được chờ ==")
    files = page_scripts() + ["index.html"]
    bad = static_faults(WEB, files)
    ok(not bad, "không tệp nào của giao diện gọi confirm / alert / prompt của trình duyệt; mọi câu hỏi đứng ngay sau `await`", bad)
    srcs = {n: open(os.path.join(WEB, n), encoding="utf-8").read() for n in files}
    calls = sum(len(re.findall(r"await confirmBox\(", s)) for s in srcs.values())
    ok(calls >= 26, "phép kiểm thật sự nhìn thấy các chỗ gọi (≥ 26 chỗ `await confirmBox(`)", calls)

    tmp = tempfile.mkdtemp(prefix="uiconfirm-")
    try:
        def faults_after(name, old, new):
            for n in files:
                with open(os.path.join(tmp, n), "w", encoding="utf-8") as f:
                    f.write(srcs[n].replace(old, new, 1) if n == name else srcs[n])
            assert old in srcs[name], (name, old)
            return static_faults(tmp, files)
        cases = {
            "thiếu await (groups.js)": ("groups.js", "await confirmBox(", "confirmBox("),
            "thiếu await (run.js)": ("run.js", "await confirmBox(", "confirmBox("),
            "thiếu await khi rời nhóm": ("groups.js", "!(await routeLeave(", "!(routeLeave("),
            "confirm( trần": ("ai.js", "await confirmBox(", "confirm("),
            "window.confirm(": ("core.js", "return askBox({ title: \"Xác nhận\"", "return window.confirm(msg); ({ title: \"Xác nhận\""),
            "window.alert(": ("devices.js", "noticeBox(", "window.alert("),
            "prompt( trần": ("wallets.js", "await confirmBox(", "prompt("),
            "chuyển hàm hỏi đi nơi khác": ("orders.js", "const name = SEL,", "const hoi = confirmBox; const name = SEL,"),
        }
        missed = [k for k, (n, a, b) in cases.items() if [x[0] for x in faults_after(n, a, b)] != [n]]
        ok(not missed, "tự chứng minh: trên bản sao tạm, mỗi kiểu lỗi (%s) đều làm phép kiểm ĐỎ đúng tệp" % ", ".join(cases), missed)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    html, test_html = srcs["index.html"], open(os.path.join(WEB, "_test.html"), encoding="utf-8").read()
    at = html.find('<div class="modal-overlay" id="confirm-modal" hidden>')
    box = html[at:html.find("\n</div>", at)] if at >= 0 else ""
    ok(all(x in box for x in ('role="alertdialog"', 'aria-modal="true"', 'aria-labelledby="confirm-title"', 'aria-describedby="confirm-msg"', 'id="confirm-title"', 'id="confirm-msg"'))
       and 0 < box.find('id="confirm-cancel">Huỷ<') < box.find('id="confirm-ok">Đồng ý<')
       and all(html.count('id="%s"' % i) == 1 for i in ("confirm-modal", "confirm-title", "confirm-msg", "confirm-cancel", "confirm-ok")),
       "trang có hộp hỏi riêng (không dùng chung #modal), đủ vai trò trợ năng, «Huỷ» đứng trước «Đồng ý»", box[:200])
    ok(test_html.replace('<script src="_mock.js"></script>\n', "", 1) == html, "_test.html = index.html + đúng một thẻ nạp API giả")
    css = open(os.path.join(WEB, "style.css"), encoding="utf-8").read()
    z = re.search(r"#confirm-modal\.modal-overlay \{[^}]*z-index: (\d+);", css)
    msg = re.search(r"\.confirm-box > \.confirm-msg \{([^}]*)\}", css)
    zt, zd = re.search(r"html\.ask-open #toasts \{ z-index: (\d+); \}", css), re.search(r"#toast-dock \{[^}]*z-index: (\d+);", css)
    ok(z and zt and zd and 3100 < int(zt.group(1)) < int(z.group(1)) and int(zd.group(1)) < int(z.group(1)) and ":has(#confirm" not in css and "z-index: 3200; }" in css,
       "lớp của hộp hỏi: trên hộp nhập (3100); trong lúc hộp mở (html.ask-open) toast + nút thu gọn nằm DƯỚI hộp — không gì che được câu hỏi; lúc thường toast vẫn 3200",
       [m and m.group(1) for m in (z, zt, zd)])
    ok(msg and all(x in msg.group(1) for x in ("overflow-y: auto", "min-height: 0", "white-space: pre-wrap", "overflow-wrap: anywhere"))
       and re.search(r"\.modal-box\.confirm-box \{[^}]*max-height: 100%;[^}]*flex-direction: column;", css),
       "câu dài: phần chữ cuộn riêng, giữ xuống dòng, chữ dài tự ngắt; hộp không cao quá khung nhìn (hai nút luôn với tới được)")


# ---------------------------------------------------------------- b. hành vi của hộp
BOX = r"""
const fs = require("fs"), path = require("path"), vm = require("vm");
const WEB = process.argv[process.argv.length - 1];
const res = [], check = (name, cond, ctx) => res.push([!!cond, name, ctx === undefined ? null : ctx]);
process.on("beforeExit", () => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm chạy tới cuối (đứng giữa chừng: có lời hứa không bao giờ được trả lời)", (res[res.length - 1] || [])[1]]]))); process.exit(0); });
let T = 1000;                                                     // đồng hồ giả (ms)
const L = { win: {}, doc: {} };
const on = (who) => (ev, f, cap) => { (L[who][ev + (cap ? ":cap" : "")] = L[who][ev + (cap ? ":cap" : "")] || []).push(f); };
const classes = () => { const s = new Set(); return { add: (c) => s.add(c), remove: (c) => s.delete(c), contains: (c) => s.has(c), toggle: (c, v) => { if (v === undefined ? !s.has(c) : v) s.add(c); else s.delete(c); }, set: (v) => { s.clear(); String(v).split(" ").filter(Boolean).forEach(c => s.add(c)); } }; };
// đồng hồ hẹn giờ giả (giờ của toast): chạy tới hạn khi bài test cho thời gian trôi bằng later()
const timers = []; const fakeSet = (fn, ms) => { const t = { fn, at: T + (ms || 0), on: true }; timers.push(t); return t; }, fakeClear = (t) => { if (t) t.on = false; };
const later = (ms) => { const end = T + ms; for (;;) { const t = timers.filter(x => x.on && x.at <= end).sort((a, b) => a.at - b.at)[0]; if (!t) break; T = Math.max(T, t.at); t.on = false; t.fn(); } T = end; };
class El {
  constructor(id, parent, tag) { this.id = id; this.parent = parent; this.kids = []; this.tag = tag || "div"; this.hidden = false; this.dataset = {}; this.textContent = ""; this.scrollTop = 0; this.clicks = 0; this.gone = false; if (parent) parent.kids.push(this); }
  set innerHTML(v) { throw new Error("hộp hỏi dùng innerHTML"); }
  get isConnected() { return !this.gone && (!this.parent || this.parent.isConnected); }
  get shown() { return !this.hidden && (!this.parent || this.parent.shown); }
  contains(x) { for (let e = x; e; e = e.parent) if (e === this) return true; return false; }
  closest(sel) { const ids = sel.split(",").map(s => s.trim().slice(1)); for (let e = this; e; e = e.parent) if (ids.includes(e.id)) return e; return null; }
  focus() { if (!this.isConnected || !this.shown || document.activeElement === this) return; document.activeElement = this; fire("focusin", this); }
}
class Toast extends El {                                          // phần tử toast (toast() dựng bằng innerHTML + className)
  constructor() { super("", null); this.classList = classes(); this.x = { onclick: null }; this.sub = { textContent: "" }; }
  set className(v) { this.classList.set(v); } set innerHTML(v) { this.html = v; } get innerHTML() { return this.html; }
  setAttribute() {} querySelector(s) { return s === ".toast-x" ? this.x : this.sub; } remove() { this.parent.kids = this.parent.kids.filter(k => k !== this); }
}
// Đường đi của sự kiện như trình duyệt: window (bắt) → document (bắt) → phần tử … → document → window. Trả sự kiện.
function fire(type, target, extra) {
  const e = Object.assign({ type, target, key: "", repeat: false, shiftKey: false, timeStamp: T, defaultPrevented: false, stop: false,
    preventDefault() { this.defaultPrevented = true; }, stopPropagation() { this.stop = true; } }, extra || {});
  const go = (list) => { if (!e.stop) (list || []).slice().forEach(f => f(e)); };
  go(L.win[type + ":cap"]); go(L.doc[type + ":cap"]);
  for (let n = target; n && !e.stop; n = n.parent) if (typeof n["on" + type] === "function") n["on" + type](e);
  go(L.doc[type]); go(L.win[type]);
  return e;
}
// Chuột: nhấn (pointerdown + mousedown) rồi nhả trên cùng phần tử → click (detail = 1). `extra` áp cho mọi sự kiện của cú bấm.
const hold = (el, extra) => { fire("pointerdown", el, extra); if (!fire("mousedown", el, extra).defaultPrevented) { if (el.tag === "button") el.focus(); else document.activeElement = body; } };
const release = (el, extra) => { el.clicks++; fire("click", el, Object.assign({ detail: 1 }, extra)); };
const click = (el, extra) => { if (!el.shown) return; hold(el, extra); release(el, extra); };
// Phím: hành vi có sẵn của trình duyệt (nút đang giữ tiêu điểm: Enter = bấm lúc nhấn, Cách = bấm lúc nhả; Tab = sang phần tử kế) trừ khi bị chặn.
let active = null;
function down(key, extra) {
  const at = document.activeElement, e = fire("keydown", at, Object.assign({ key }, extra || {}));
  if (e.defaultPrevented) return e;
  if (key === "Enter" && at.tag === "button") { at.clicks++; fire("click", at); }
  if (key === " " && at.tag === "button") active = at;
  if (key === "Tab") behind.focus();
  return e;
}
function up(key) { const at = document.activeElement, e = fire("keyup", at, { key }); if (!e.defaultPrevented && key === " " && active === at) { at.clicks++; fire("click", at); } active = null; return e; }
const press = (key, extra) => { const e = down(key, extra); up(key); return e; };

const body = new El("body", null), origin = new El("origin", body, "button"), behind = new El("behind", body, "button"), gone = new El("gone", body, "button");
const form = new El("modal", body), field = new El("field", form, "input"), toasts = new El("toasts", body), tx = new El("tx", toasts, "button");
const ov = new El("confirm-modal", body), box = new El("box", ov), title = new El("confirm-title", box), msg = new El("confirm-msg", box);
const no = new El("confirm-cancel", box, "button"), yes = new El("confirm-ok", box, "button");
ov.hidden = true;
const ids = { "#confirm-modal": ov, "#confirm-title": title, "#confirm-msg": msg, "#confirm-cancel": no, "#confirm-ok": yes, "#modal": form, "#toasts": toasts };
const html = { classList: classes() };
toasts.appendChild = (t) => { t.parent = toasts; toasts.kids.push(t); }; Object.defineProperty(toasts, "children", { get: () => toasts.kids }); toasts.classList = tx.classList = classes();
const document = { body, documentElement: html, activeElement: body, querySelector: (s) => ids[s] || null, querySelectorAll: () => [], addEventListener: on("doc"), createElement: () => new Toast() };
const win = { document, console, Promise, JSON, Math, Date, Object, Array, String, Number, Map, Set, WeakMap, Error, Proxy, setTimeout: fakeSet, clearTimeout: fakeClear, setInterval: () => 0, clearInterval() {},
  performance: { now: () => T }, localStorage: { getItem: () => null, setItem() {} }, addEventListener: on("win"),
  confirm() { throw new Error("gọi confirm của trình duyệt"); }, alert() { throw new Error("gọi alert của trình duyệt"); } };
win.window = win;
const ctx = vm.createContext(win);
vm.runInContext(fs.readFileSync(path.join(WEB, "core.js"), "utf8"), ctx, { filename: "core.js" });
const settle = () => new Promise(r => setTimeout(r, 0));
const ask = (m) => { const a = { v: "chưa", m }; ctx.confirmBox(m).then(v => { a.v = v; }, e => { a.v = "LỖI " + e; }); return a; };
const note = (m) => { const a = { v: "chưa" }; ctx.noticeBox(m).then(v => { a.v = v === undefined ? "xong" : v; }, e => { a.v = "LỖI " + e; }); return a; };
const at = () => document.activeElement.id;
let docEsc = 0; document.addEventListener("keydown", (e) => { docEsc++; });        // như catalogEsc: trang phía sau nghe phím ở document

(async () => {
  let a, b, c;
  // mở / đóng cơ bản
  origin.focus(); a = ask("Câu 1\n\n• dòng 2"); await settle();
  check("hỏi → hộp hiện, tiêu đề «Xác nhận», giữ nguyên xuống dòng, hai nút «Huỷ» / «Đồng ý», tiêu điểm vào «Đồng ý»",
    !ov.hidden && title.textContent === "Xác nhận" && msg.textContent === "Câu 1\n\n• dòng 2" && !no.hidden && yes.textContent === "Đồng ý" && at() === "confirm-ok" && a.v === "chưa", [ov.hidden, title.textContent, msg.textContent, at(), a.v]);
  T += 500; click(yes); await settle();
  check("bấm «Đồng ý» → true; hộp đóng, tiêu điểm về nút gốc", a.v === true && ov.hidden && at() === "origin", [a.v, ov.hidden, at()]);
  a = ask("x"); T += 500; click(no); await settle(); check("bấm «Huỷ» → false", a.v === false && ov.hidden && at() === "origin", [a.v, at()]);
  a = ask("x"); T += 500; docEsc = 0; press("Escape"); await settle();
  check("Esc → false; phím không lan ra document (hộp «Danh mục» phía sau không đóng theo)", a.v === false && ov.hidden && docEsc === 0, [a.v, docEsc]);
  a = ask("x"); T += 500; docEsc = 0; press("Enter"); await settle();
  check("Enter khi tiêu điểm ở «Đồng ý» → true; không lan ra document", a.v === true && docEsc === 0, [a.v, docEsc]);
  check("…và nút gốc phía sau không bị bấm theo", origin.clicks === 0, origin.clicks);
  a = ask("x"); T += 500; press(" "); await settle(); check("phím Cách ở «Đồng ý» → true, nút gốc không bị bấm lúc nhả phím", a.v === true && origin.clicks === 0, [a.v, origin.clicks]);
  a = ask("x"); T += 500; press("Tab"); const f1 = at(); press("Enter"); await settle();
  check("Tab sang «Huỷ» rồi Enter → false (Enter tác động lên nút ĐANG giữ tiêu điểm)", f1 === "confirm-cancel" && a.v === false, [f1, a.v]);
  a = ask("x"); T += 500; no.focus(); press(" "); await settle(); check("phím Cách ở «Huỷ» → false", a.v === false, a.v);

  // giữ tiêu điểm trong hộp
  a = ask("x"); T += 500; const seq = []; for (let i = 0; i < 4; i++) { press("Tab"); seq.push(at()); } for (let i = 0; i < 3; i++) { press("Tab", { shiftKey: true }); seq.push(at()); }
  check("Tab / Shift+Tab chỉ vòng giữa hai nút của hộp", seq.every(x => x === "confirm-ok" || x === "confirm-cancel") && new Set(seq).size === 2 && behind.clicks === 0, seq);
  no.focus(); document.activeElement = body; press("Enter"); await settle();
  check("tiêu điểm lạc ra ngoài hộp rồi Enter → KHÔNG đồng ý, tiêu điểm về nút đang đứng trước đó", a.v === "chưa" && at() === "confirm-cancel", [a.v, at()]);
  document.activeElement = body; press("Tab"); check("tiêu điểm lạc ra ngoài rồi Tab → vào lại hộp", at() === "confirm-ok", at());
  document.activeElement = body; docEsc = 0; press("Escape"); await settle(); check("tiêu điểm lạc ra ngoài rồi Esc → vẫn là huỷ câu hỏi, không lọt xuống trang", a.v === false && docEsc === 0, [a.v, docEsc]);
  origin.focus(); a = ask("x"); T += 500; no.focus(); field.focus();
  check("hộp nhập bên dưới giành tiêu điểm → bị kéo về ĐÚNG nút đang đứng («Huỷ», không nhảy sang «Đồng ý»)", at() === "confirm-cancel" && !ov.hidden, at());
  const f2 = [form.hidden, ov.hidden]; click(no); await settle();
  check("form đang mở vẫn nguyên bên dưới; đóng hộp hỏi thì trả tiêu điểm cho ô nhập của form", f2[0] === false && f2[1] === false && at() === "field" && a.v === false, [f2, at()]);
  origin.focus(); a = ask("x"); T += 500; click(tx); check("bấm × của thông báo nổi lúc hộp mở: tiêu điểm về lại hộp", at() === "confirm-ok" && a.v === "chưa", at());
  click(no); await settle(); check("…đóng hộp thì về nút gốc (không về nút ×)", at() === "origin", at());
  gone.focus(); a = ask("x"); gone.gone = true; T += 500; click(yes); await settle();
  check("nút gốc đã rời trang (bảng vẽ lại) → không lỗi, câu trả lời vẫn đúng", a.v === true, a.v);

  // chống đồng ý nhầm
  origin.focus(); a = ask("x"); click(yes); T += 100; click(yes); press("Enter"); press(" "); T += 250; click(yes); await settle();
  check("400 ms đầu: bấm chuột / Enter / Cách vào «Đồng ý» đều bị bỏ qua", a.v === "chưa" && !ov.hidden, a.v);
  T += 100; down("Enter", { repeat: true }); down("Enter", { repeat: true }); down(" ", { repeat: true }); await settle();
  check("giữ phím (phím lặp) không bao giờ thành «Đồng ý», dù đã quá 400 ms", a.v === "chưa" && !ov.hidden, a.v);
  no.focus(); down("Enter", { repeat: true }); down("Escape", { repeat: true }); await settle();
  check("phím lặp cũng không thành «Huỷ» (giữ Esc / Enter từ trước khi hộp hiện)", a.v === "chưa" && !ov.hidden, a.v); yes.focus();
  up("Enter"); T += 10; click(yes, { timeStamp: T - 300 }); await settle();
  check("cú bấm xảy ra trong 400 ms đầu mà trang bận, xử lý muộn → vẫn bị bỏ qua (tính theo lúc bấm)", a.v === "chưa", a.v);
  T += 500; press("Enter"); await settle(); check("sau 400 ms, bấm Enter mới → true", a.v === true, a.v);
  a = ask("x"); click(no); await settle(); check("«Huỷ» thì nhận ngay từ đầu", a.v === false, a.v);
  origin.onclick = () => { b = ask("từ nút gốc"); }; origin.focus(); b = null; down("Enter"); T += 600; for (let i = 0; i < 5; i++) { T += 30; down("Enter", { repeat: true }); } await settle();
  check("giữ Enter trên nút gốc: hộp mở ra và đứng yên chờ trả lời", b && b.v === "chưa" && !ov.hidden && origin.clicks === 1, [b && b.v, origin.clicks]);
  up("Enter"); down("Enter"); for (let i = 0; i < 5; i++) { T += 30; down("Enter", { repeat: true }); } await settle();
  check("đồng ý bằng Enter mà còn giữ phím: phím lặp không rơi xuống nút gốc (không hỏi lại lần nữa)", b.v === true && ov.hidden && origin.clicks === 1, [b.v, ov.hidden, origin.clicks]);
  up("Enter"); origin.onclick = null;

  // tính theo lúc NHẤN, không theo lúc nhả
  a = ask("x"); T += 60; hold(yes); T += 600; release(yes); await settle();
  check("nhấn «Đồng ý» 60 ms sau khi hộp hiện rồi nhả sau 600 ms → KHÔNG đồng ý", a.v === "chưa" && !ov.hidden, a.v);
  click(yes); await settle(); check("…bấm lại đàng hoàng → true (lần nhấn sớm không dính sang lần sau)", a.v === true, a.v);
  a = ask("x"); T += 60; hold(yes); T += 600; hold(yes); T += 50; release(yes); await settle(); check("nhấn sớm rồi kéo ra ngoài (không thành click), sau đó nhấn mới → true", a.v === true, a.v);
  a = ask("x"); T += 60; hold(yes); T += 600; press("Enter"); await settle(); check("nhấn chuột sớm bị bỏ, sau đó Enter mới → true (tính theo phím)", a.v === true, a.v);
  a = ask("x"); T += 600; release(yes); await settle(); check("nhấn từ trước khi hộp hiện, nhả trên «Đồng ý» → KHÔNG đồng ý", a.v === "chưa", a.v);
  T += 10; fire("mousedown", yes); fire("click", yes, { detail: 1 }); await settle(); check("máy không có pointerdown: mousedown + click vẫn dùng được", a.v === true, a.v);
  a = ask("x"); T += 60; fire("touchstart", yes); T += 600; fire("mousedown", yes); fire("click", yes, { detail: 1 }); await settle();
  check("chạm sớm nhả muộn (mousedown giả tới SAU khi nhả) → KHÔNG đồng ý", a.v === "chưa", a.v);
  click(no); await settle(); a = ask("x"); T += 60; fire("pointerdown", yes); T += 600; fire("mousedown", yes); fire("click", yes, { detail: 1 }); await settle();
  check("…kể cả khi trình duyệt chỉ báo lần chạm bằng pointerdown", a.v === "chưa", a.v);
  T += 10; fire("click", yes, { detail: 0 }); await settle(); check("bấm qua trình đọc màn hình (click không có lần nhấn) sau 400 ms → true", a.v === true, a.v);

  // lỗi tiêu điểm không treo lời hứa, không chặn hàng đợi
  origin.focus(); a = ask("A"); b = ask("B"); origin.focus = () => { throw new Error("hỏng tiêu điểm"); }; T += 500; let threw = "";
  try { click(yes); } catch (e) { threw = String(e); } await settle();
  check("trả tiêu điểm mà ném lỗi → lời hứa vẫn được trả lời, hộp kế tiếp vẫn hiện", threw === "" && a.v === true && b.v === "chưa" && !ov.hidden && msg.textContent === "B", [threw, a.v, b.v, msg.textContent]);
  delete origin.focus; click(no); await settle(); const f0 = yes.focus; yes.focus = () => { throw new Error("hỏng tiêu điểm"); };
  a = ask("C"); await settle(); click(no); await settle(); yes.focus = f0; check("đưa tiêu điểm vào hộp mà ném lỗi → hộp vẫn hỏi được, không tự trả lời", a.v === false && ov.hidden, a.v);

  // toast trong lúc hộp mở
  toasts.kids = []; const live = () => toasts.kids.filter(t => !t.classList.contains("out")).length, toast = (m, k, ms) => ctx.toast(m, k, ms);
  toast("trước", "ok"); later(3000); a = ask("hỏi"); check("hộp mở → trang được đánh dấu (toast xuống dưới hộp)", html.classList.contains("ask-open"));
  toast("trong lúc hỏi", "ok"); later(60000); check("hộp HỎI đang mở: toast đang hiện + mới tới đều KHÔNG hết giờ", live() === 2, live());
  for (let i = 0; i < 9; i++) toast("lỗi " + i, "bad"); later(1000); check("…và vẫn tối đa 4 cái (không dồn vô hạn)", live() === 4 && toasts.kids.length === 4, [live(), toasts.kids.length]);
  toasts.kids = []; toast("x", "ok"); later(9000); click(no); await settle(); check("đóng hộp → bỏ đánh dấu", !html.classList.contains("ask-open")); later(3000); const l1 = live(); later(400);
  check("đóng hộp → giờ của toast tính lại từ đầu (3 giây còn, 3,4 giây hết)", l1 === 1 && live() === 0, [l1, live()]);
  toast("ở lại", "warn", 0); a = ask("hỏi"); click(no); await settle(); later(99000); check("toast «ở lại tới khi đóng» không bị đặt giờ sau khi đóng hộp", live() === 1, live()); toasts.kids = [];
  a = ask("hỏi"); let end; const work = ctx.trackRun(["Việc lâu", "", -1], [], () => new Promise(r => { end = r; })); later(1000); const r1 = live(); end({ ok: true }); await work; await settle(); const r2 = live(); later(20000);
  check("toast «đang chạy» không đổi cách sống; lời «Xong» tới lúc đang hỏi thì ở lại chờ", r1 === 1 && r2 === 1 && live() === 1 && toasts.kids[0].html.includes("Xong"), [r1, r2, live()]);
  click(no); await settle(); toasts.kids = []; toast("trước", "ok"); c = note("báo"); toast("sau", "ok"); check("hộp thông báo mở → trang cũng được đánh dấu", html.classList.contains("ask-open")); later(3500);
  check("hộp THÔNG BÁO (một nút) đang mở: toast hết giờ như thường", live() === 0, live()); click(yes); await settle(); toasts.kids = [];
  a = ask("một"); toast("t", "ok"); c = note("hai"); T += 500; click(no); await settle(); later(3500); check("hộp hỏi đóng, hộp thông báo xếp hàng hiện tiếp → toast lại chạy giờ, trang vẫn đánh dấu", live() === 0 && html.classList.contains("ask-open")); click(yes); await settle(); toasts.kids = [];

  // lớp phủ
  a = ask("x"); T += 500; click(ov); click(box); await settle();
  check("bấm lên lớp phủ / nền hộp: không huỷ, không đồng ý, không mất tiêu điểm", a.v === "chưa" && !ov.hidden && at() === "confirm-ok", [a.v, at()]);
  msg.scrollTop = 0; press("ArrowDown"); press("PageDown"); check("câu dài: phím mũi tên / PageDown cuộn phần chữ", msg.scrollTop > 100, msg.scrollTop);
  click(no); await settle();

  // xếp hàng
  a = ask("câu A"); b = ask("câu B"); c = note("báo C"); await settle(); T += 500;
  check("ba lời gọi cùng lúc: chỉ hộp đầu hiện", msg.textContent === "câu A" && [a.v, b.v, c.v].every(v => v === "chưa"), msg.textContent);
  click(yes); await settle();
  check("đóng hộp đầu → hộp thứ hai hiện, lời hứa đầu nhận đúng câu trả lời của mình", a.v === true && b.v === "chưa" && !ov.hidden && msg.textContent === "câu B", [a.v, b.v, msg.textContent]);
  T += 100; click(yes); await settle(); check("hộp thứ hai có 400 ms riêng (bấm đúp ở hộp đầu không trả lời hộ hộp sau)", b.v === "chưa", b.v);
  click(no); await settle();
  check("hộp thứ hai «Huỷ» → false; rồi tới hộp thông báo: «Lưu ý», một nút «Đã hiểu»", b.v === false && c.v === "chưa" && title.textContent === "Lưu ý" && no.hidden && yes.textContent === "Đã hiểu" && msg.textContent === "báo C", [b.v, title.textContent, no.hidden]);
  press("Tab"); check("hộp thông báo: Tab đứng yên ở nút duy nhất", at() === "confirm-ok", at());
  T += 500; click(yes); await settle(); check("hộp thông báo đóng bằng nút; hết hàng đợi thì hộp ẩn", c.v === "xong" && ov.hidden, c.v);
  c = note("y"); T += 500; press("Escape"); await settle(); check("hộp thông báo đóng bằng Esc", c.v === "xong" && ov.hidden, c.v);
  a = ask("sau thông báo"); check("hộp hỏi sau hộp thông báo: lại đủ hai nút", !no.hidden && yes.textContent === "Đồng ý" && title.textContent === "Xác nhận"); click(no); await settle();

  // nội dung lạ
  const X = '<img src=x onerror="hack()"> & <b>máy</b>'; a = ask(X); check("câu hỏi có mã HTML: vẫn là chữ thường (textContent, không innerHTML)", msg.textContent === X && msg.kids.length === 0); click(no); await settle();
  // trang thiếu hộp
  delete ids["#confirm-ok"]; a = ask("x"); await settle(); check("trang thiếu phần tử của hộp → false, không bao giờ coi như đã đồng ý", a.v === false, a.v);
  process.stdout.write(JSON.stringify(res)); process.exit(0);
})().catch(e => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm hộp chạy tới cuối", String(e && e.stack)]]))); process.exit(0); });
"""

# ---------------------------------------------------------------- c + d. từng chỗ gọi, trên mã thật của cả trang
PAGE = r"""
const fs = require("fs"), path = require("path"), vm = require("vm");
const WEB = process.argv[process.argv.length - 2], FILES = JSON.parse(process.argv[process.argv.length - 1]);
const res = [], check = (name, cond, ctx) => res.push([!!cond, name, ctx === undefined ? null : ctx]);
process.on("beforeExit", () => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm chạy tới cuối (đứng giữa chừng: có lời hứa không bao giờ được trả lời)", (res[res.length - 1] || [])[1]]]))); process.exit(0); });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
function any(name) {                                              // phần tử giả: đọc gì cũng có, gọi gì cũng được, nhớ giá trị đã gán
  const store = {};
  return new Proxy(function () {}, {
    get(t, k) {
      if (k in store) return store[k];
      if (k === "then") return undefined;
      if (k === Symbol.iterator) return function* () {};
      if (k === Symbol.toPrimitive) return () => "";
      if (k === "length") return 0;
      if (["value", "textContent", "innerHTML", "id", "className"].includes(k)) return "";
      if (k === "dataset" || k === "style") return (store[k] = {});
      if (k === "classList") return { add() {}, remove() {}, toggle() {}, contains() { return false; } };
      if (k === "querySelectorAll") return () => [];
      if (k === "checked" || k === "disabled" || k === "hidden") return false;
      if (k === "options" || k === "children") return [];
      return any(name + "." + String(k));
    },
    set(t, k, v) { store[k] = v; return true; }, apply() { return any(name + "()"); }, construct() { return any(name); },
  });
}
const kept = {}, live = { buttons: [] }, handlers = {};
const el = (s) => kept[s] || (kept[s] = any(s));
const document = new Proxy({}, { get(t, k) {
  if (k === "querySelector") return el;
  if (k === "getElementById") return (i) => el("#" + i);
  if (k === "querySelectorAll") return (s) => s.includes("busykey") ? live.buttons : s.includes("data-mact") ? G.mact || [] : [];
  if (k === "createElement") return () => G.make ? G.make() : any("moi");
  if (k === "addEventListener" || k === "removeEventListener") return () => {};
  return any("document." + String(k));
} });
const location = { hash: "", href: "http://127.0.0.1/", reload() {} };
const win = { document, console, Promise, JSON, Math, Date, Object, Array, String, Number, Boolean, RegExp, Map, Set, WeakMap, Symbol, Error, Proxy, parseInt, parseFloat, isNaN, performance,
  // nghỉ ngắn của trang (< 3 giây) rút còn 2 ms; GIỚI HẠN CHỜ Python (≥ 3 giây) không bao giờ tự tới: bài nào thử quá hạn thì tự cho hết giờ (G.long)
  setTimeout: (f, ms) => { if (ms >= 3000) { const t = { f, ms, on: true }; G.long.push(t); return t; } return setTimeout(f, Math.min(ms || 0, 2)); },
  clearTimeout: (t) => { if (t && t.f) t.on = false; else clearTimeout(t); }, setInterval: () => 0, clearInterval() {}, location, URL,
  history: { pushState(a, b, h) { location.hash = h; }, replaceState(a, b, h) { location.hash = h; } },
  localStorage: { getItem: () => null, setItem() {} }, navigator: {}, CSS: { escape: String }, addEventListener: (ev, f) => { handlers[ev] = f; },
  confirm() { throw new Error("gọi confirm của trình duyệt"); }, alert() { throw new Error("gọi alert của trình duyệt"); } };
win.window = win;
const calls = [], toasts = [], asked = [], pend = [], notices = [];
const G = { groups: [], status: {}, reply: {}, long: [] };
win.pywebview = { api: new Proxy({}, { get: (t, name) => typeof name !== "string" || name === "then" ? undefined : async (...a) => {
  calls.push(JSON.parse(JSON.stringify([name, ...a])));
  if (G.reply[name]) return G.reply[name](...a);
  if (name === "run_status") return JSON.parse(JSON.stringify(G.status));
  if (name === "groups_list") return JSON.parse(JSON.stringify(G.groups));
  if (name === "group_save") { const g = JSON.parse(JSON.stringify(a[0])); G.groups = G.groups.map(x => x.id === g.id ? g : x); return g; }
  if (/list|scan|missing/.test(name)) return [];
  return { ok: true };
} }) };
const ctx = vm.createContext(win);
for (const f of FILES) vm.runInContext(fs.readFileSync(path.join(WEB, f), "utf8"), ctx, { filename: f });
const js = (src) => vm.runInContext(src, ctx);
const errs = []; process.on("unhandledRejection", (e) => errs.push(String(e && e.stack).split("\n").slice(0, 3).join(" | ")));
ctx.__toast = (m, k) => { toasts.push([String(m), k || ""]); return any("toast"); };
ctx.__ask = (m) => { asked.push(m); return new Promise(r => pend.push(r)); };
ctx.__note = (m) => { notices.push(m); return new Promise(() => {}); };          // hộp thông báo không ai bấm
js("var __realConfirm = confirmBox; toast = __toast; confirmBox = __ask; noticeBox = __note; log = () => {}; logOv = () => {}; GW.ok = false; DEVICES = [{ name: 'iPhoneFarm-01', label: 'Máy 01' }, { name: 'iPhoneFarm-02', label: 'Máy 02' }];");
const wait = (ms) => new Promise(r => setTimeout(r, ms || 8));
const M1 = "iPhoneFarm-01", M2 = "iPhoneFarm-02";
const seed = () => [
  { id: "g1", name: "Nhóm A", devices: [M1, M2], scripts: [
    { id: "don", name: "Nạp đơn", mode: "orders", steps: [], loops: 1, orders: { pool: "p1", gw_steps_copied: true, steps: { login: [{ type: "home" }], purchase: [{ type: "tap_text", text: "Mua" }], finish: [{ type: "home" }] } } },
    { id: "thuong", name: "Thường", mode: "once", loops: 1, steps: [{ type: "home" }, { type: "tap_text", text: "Chơi" }, { type: "home" }] }] },
  { id: "g2", name: "Nhóm B", devices: [M2], scripts: [{ id: "khac", name: "Khác", mode: "once", loops: 1, steps: [{ type: "home" }] }] },
];
const setStatus = (st) => { G.status = st; ctx.__st = JSON.parse(JSON.stringify(st)); js("RUN_STATUS = __st"); };
async function fresh(gid, sid, st) {                              // mở lại từ đầu: nhóm gid, kịch bản sid (rỗng = trang nhóm), trạng thái máy st
  G.groups = seed(); G.reply = {}; G.long = []; live.buttons = []; notices.length = 0;
  ctx.__g = seed(); js("GROUPS = __g; GROUP = null; SCRIPT_SEL = {}; SEL = 'iPhoneFarm-01'; HOLDS.clear(); BUSY_KEYS.clear(); ESP_WORK.clear(); CLEAN_RUNNING = false; OV_JOB = null; OV_LAST = null; LEAVE_ASKING = false; SCANNING = false; setGroupPage('list');");
  el(".view.active").id = "view-flows"; el("#modal").hidden = true;
  setStatus(st || {}); location.hash = "#flows";
  if (gid) { js(`openGroup(${JSON.stringify(gid)}, true, ${JSON.stringify(sid || "")})`); js("SEL = 'iPhoneFarm-01'"); }
  await wait(); clear();
}
const clear = () => { calls.length = toasts.length = asked.length = pend.length = 0; };
const SAFE = ["run_status", "groups_list", "list_devices", "ios_list", "esp_scan", "esp_missing", "cleanup_scan","screenshot", "sys_overview", "history_live", "gateway_sync", "wallet_list"];
const did = () => calls.filter(c => !SAFE.includes(c[0]));       // lệnh thật sự LÀM gì (bỏ các lệnh chỉ đọc lại)
const state = () => js("JSON.stringify([GROUP, GROUP_PAGE, GROUP_SUB, EDIT_SID, GROUPS])");
// Chạy một thao tác có hỏi: bấm → (đổi trạng thái bên dưới) → trả lời. Trả những gì đã xảy ra SAU câu trả lời + trước câu trả lời có lệnh nào lọt không.
async function go(start, answer, change) {
  const p = Promise.resolve(typeof start === "string" ? js(start) : start()); await wait();
  const early = did().length, q = asked.slice();
  if (change) { await change(); await wait(); }
  calls.length = 0; toasts.length = 0; const before = state();
  if (pend.length) pend.shift()(answer);
  await Promise.race([p, wait(60)]); await wait(12);
  return { q: q[0] || "", n: q.length, early, did: did(), all: calls.slice(), toasts: toasts.slice(), kept: before === state() };
}
const none = (r) => r.n === 1 && r.early === 0 && r.did.length === 0;
const warned = (r) => none(r) && r.toasts.length >= 1 && r.toasts.every(t => t[1] === "warn") && /bấm lại|dừng trước rồi mới|trước$/.test(r.toasts[0][0]);
// Mỗi chỗ gọi: «Huỷ» → không lệnh nào, không trạng thái nào đổi · «Đồng ý» → đúng lệnh `want` · câu hỏi có đủ các chữ `says`
async function pair(name, prep, start, want, says) {
  await prep(); const no = await go(start, false);
  await prep(); const yes = await go(start, true);
  check(name + ": «Huỷ» → không gọi lệnh nào, không trạng thái nào đổi", none(no) && no.all.length === 0 && no.toasts.length === 0 && no.kept, no);
  check(name + ": «Đồng ý» → đúng lệnh + tham số đã nêu trong câu hỏi", yes.n === 1 && yes.early === 0 && same(yes.did, want) && says.every(s => yes.q.includes(s)), yes);
}
const saved = () => { const g = JSON.parse(js("JSON.stringify(GROUP)")); return ["group_save", g]; };

(async () => {
  const HELD = { [M1]: { running: false, hold: "đơn T-1 cần đối soát", group_id: "g1", script_id: "don" } };
  let r;
  // ---- orders.js: thử giai đoạn MUA THẬT ----
  const PH = "testPhase(flowLists().find(x => x.key === 'purchase'), null)", BUY = [{ type: "tap_text", text: "Mua" }];
  await pair("thử giai đoạn «Mua một gói»", () => fresh("g1", "don"), PH, [["test_api_steps", M1, BUY, {}]], ["BẤM MUA THẬT", M1]);
  await fresh("g1", "don"); r = await go(PH, true, () => js(`SEL = '${M2}'`)); check("thử MUA: máy đang chọn nhảy sang máy khác trong lúc hỏi → KHÔNG chạy, có báo", warned(r) && r.toasts[0][0].includes(M1) && r.toasts[0][0].includes(M2), r);
  await fresh("g1", "don"); r = await go(PH, true, () => js("SEL = null")); check("thử MUA: không còn máy nào được chọn → KHÔNG chạy, có báo", warned(r), r);
  await fresh("g1", "don"); r = await go(PH, true, () => js("currentScript().orders.steps.purchase.push({ type: 'home' })")); check("thử MUA: danh sách bước đã đổi → KHÔNG chạy, có báo", warned(r), r);
  await fresh("g1", "don"); r = await go(PH, true, () => js("selectGroup('g1')")); check("thử MUA: nhóm được nạp lại (danh sách bước là bản khác) → KHÔNG chạy, có báo", warned(r), r);
  await fresh("g1", "don"); r = await go(PH, true, () => js("leaveGroup()")); check("thử MUA: nhóm đã đóng / bị xoá → KHÔNG chạy, có báo", warned(r), r);
  await fresh("g1", "don"); js("currentScript().orders.steps.purchase[0].text = '{{package.name}}'; var __form; askForm = () => new Promise(r => { __form = r; })");
  r = await go(PH, true); js(`SEL = '${M2}'; __form({ "package.name": "Gói" })`); await wait(20);
  check("thử MUA: máy đổi trong lúc hộp nhập giá trị thử đang mở → KHÔNG gửi gì, có báo", did().length === 0 && toasts.length === 1 && toasts[0][1] === "warn" && toasts[0][0].includes(M1) && toasts[0][0].includes(M2) && toasts[0][0].includes("CHƯA chạy thử"), [did(), toasts]);
  await fresh("g1", "don"); await js("testPhase(flowLists().find(x => x.key === 'login'), null)"); check("thử giai đoạn khác «Mua»: không hỏi, chạy luôn", asked.length === 0 && did()[0] && did()[0][0] === "test_api_steps", [asked, did()]);

  // lộ trình vẽ lại trong lúc hỏi: nút «Thử» MỚI (dựng bằng sectionHead thật) phải xoay + khoá khi việc chạy
  await fresh("g1", "don"); { const head = () => js("sectionHead(flowLists().find(x => x.key === 'purchase')).li.innerHTML"), key = () => (/data-op="test"[^>]*data-busykey="([^"]*)"/.exec(head()) || [])[1] || "";
    const mkb = () => ({ dataset: { busykey: key() }, innerHTML: "Thử", disabled: false }), twin = mkb(); ctx.__pb = mkb(); let end; G.reply.test_api_steps = () => new Promise(res => { end = () => res({ ok: true, results: [] }); });
    const p = js("testPhase(flowLists().find(x => x.key === 'purchase'), __pb)"); await wait(); live.buttons = [twin]; pend.shift()(true); await wait(); const locked = twin.disabled; end(); await p; await wait();
    check("thử MUA: lộ trình vẽ lại trong lúc hỏi → nút «Thử» đang hiện bị khoá suốt lúc chạy (lần chạy thứ hai không lọt), xong thì nhả", locked === true && twin.disabled === false && did().length === 1, [key(), locked, twin.disabled, did().length]); live.buttons = []; }

  // ---- groups.js: bắt đầu nhận đơn thật ----
  await fresh("g1", "don"); const S1 = saved();
  await pair("«Chạy» kịch bản nhận đơn", () => fresh("g1", "don"), "runScript(null)", [S1, ["group_run", "g1", [M1, M2], "don"]], ["2 máy", "NHẬN ĐƠN THẬT", "p1"]);
  const runCases = { "mở sang nhóm khác": "openGroup('g2')", "nhóm bị xoá (về danh sách)": "leaveGroup()", "đóng trình sửa kịch bản": "closeScript()", "đổi pool của kịch bản": "currentScript().orders.pool = 'p2'",
                     "một máy vừa chạy việc khác": `RUN_STATUS['${M2}'] = { running: true }`, "một máy vừa bị giữ chờ kiểm tra": `RUN_STATUS['${M2}'] = { running: false, hold: 'x' }`, "nhóm thêm / bớt máy": "GROUP.devices.pop()" };
  for (const k in runCases) { await fresh("g1", "don"); r = await go("runScript(null)", true, () => js(runCases[k])); check(`«Chạy» nhận đơn, trong lúc hỏi: ${k} → KHÔNG chạy, có báo`, warned(r), r); }
  await fresh("g1", "don"); r = await go("runScript(null)", true, () => js("selectGroup('g1')")); check("«Chạy» nhận đơn: nhóm nạp lại mà nội dung y nguyên → vẫn chạy", same(r.did.map(c => c[0]), ["group_save", "group_run"]), r);
  await fresh("g1", "thuong"); await js("runScript(null)"); check("«Chạy» kịch bản thường: không hỏi, chạy luôn", asked.length === 0 && same(did()[1], ["group_run", "g1", [M1, M2], "thuong"]), [asked, did()]);

  // ---- «Chạy lại» máy đang dừng chờ kiểm tra ----
  const btn = { dataset: { mrerun: M1 } }; const draw = () => { el("#script-machines").querySelectorAll = (s) => s === "[data-mrerun]" ? [btn] : []; js("renderScriptMachines()"); };
  const RR = () => { draw(); return btn.onclick(); };
  await pair("«Chạy lại» máy đang giữ", () => fresh("g1", "don", HELD), RR, [S1, ["machine_run", "g1", M1, "don"]], ["ĐƠN THẬT", M1, "T-1"]);
  // máy «chưa rõ có giữ đơn khách không» (sổ đơn hỏng đã cất; app vừa mở lại nên không biết nhóm / kịch bản nào): vẫn chạy được kịch bản nhận đơn, câu hỏi nói rõ hỏi web trước
  const UNSURE = { [M1]: { running: false, hold: "CHƯA RÕ máy có đang giữ đơn (đã cất thành sổ-1)", unsure: true } };
  await pair("«Chạy lại» máy chưa rõ", () => fresh("g1", "don", UNSURE), RR, [S1, ["machine_run", "g1", M1, "don"]], ["HỎI WEB NẠP trước khi chạm iPhone", "ĐƠN THẬT", M1, "sổ-1"]);
  js("GROUP_SUB = 'script'; renderScriptMachines()"); const unsureRow = String(el("#script-machines").innerHTML);
  check("máy chưa rõ ở khung «Chạy trên máy»: có nút «Chạy lại» lẫn «Đã kiểm tra xong»", unsureRow.includes("data-mrerun") && unsureRow.includes("data-mack"), unsureRow);
  // trang Theo dõi: máy chưa rõ nói ĐỦ lời ngay trên dòng (không chỉ ở chú thích), chữ được thoát ký tự HTML; máy giữ vì việc khác thì không có dòng này
  const monRow = (st) => { setStatus({ [M1]: st }); el("#mon-live").contains = () => false; js("renderMonLive()"); const h = String(el("#mon-live").innerHTML), at = h.indexOf('mon-live-step bad">'); return at < 0 ? "" : h.slice(at, h.indexOf("</div>", at)); };
  const shown = monRow({ running: false, hold: "CHƯA RÕ <img src=x onerror=1> sổ-1", unsure: true }), other = monRow({ running: false, hold: "đơn T-1 cần đối soát" });
  check("trang Theo dõi: dòng của máy chưa rõ nêu đủ lời, đã thoát HTML; máy giữ vì đối soát thì không thêm dòng", shown.includes("CHƯA RÕ &lt;img") && !shown.includes("<img") && shown.includes("sổ-1") && other === "", [shown, other]);
  const rrCases = { "lý do giữ đã đổi": () => { HELD2(); }, "máy hết bị giữ": () => setStatus({ [M1]: { running: false } }), "máy đã chạy lại": () => setStatus({ [M1]: { running: true, group_id: "g1", script_id: "don" } }),
                    "mở nhóm khác": () => js("openGroup('g2')"), "nhóm thành null": () => js("leaveGroup()"), "kịch bản bị sửa": () => js("currentScript().orders.steps.login.push({type:'home'})") };
  const HELD2 = () => setStatus({ [M1]: Object.assign({}, HELD[M1], { hold: "đơn T-2 cần đối soát" }) });
  for (const k in rrCases) { await fresh("g1", "don", HELD); r = await go(RR, true, rrCases[k]); check(`«Chạy lại», trong lúc hỏi: ${k} → KHÔNG chạy, có báo`, warned(r), r); }
  // nhóm đang mở đổi trong lúc chờ LƯU (sau khi đã đồng ý): lệnh chạy vẫn mang id nhóm đã nêu
  await fresh("g1", "don", HELD); G.reply.group_save = async (g) => { js("GROUP = Object.assign({}, GROUP, { id: 'gX' })"); return JSON.parse(JSON.stringify(g)); };
  r = await go(RR, true); check("«Chạy lại»: nhóm đổi trong lúc chờ lưu → lệnh vẫn mang ĐÚNG nhóm đã hỏi", same(r.did[1], ["machine_run", "g1", M1, "don"]), r.did);

  const swap = async (g) => { js("GROUP = Object.assign({}, GROUP, { id: 'gX' })"); return JSON.parse(JSON.stringify(g)); };
  await fresh("g1", "don"); G.reply.group_save = swap; r = await go("runScript(null)", true); check("«Chạy» nhận đơn: nhóm đổi trong lúc chờ lưu → lệnh vẫn mang ĐÚNG nhóm đã hỏi", same(r.did[1], ["group_run", "g1", [M1, M2], "don"]), r.did);
  await fresh("g1", "thuong"); G.reply.group_save = swap; r = await go(`runFrom('${M1}', 1)`, true); check("«Chạy từ bước»: nhóm đổi trong lúc chờ lưu → lệnh vẫn mang ĐÚNG nhóm đã hỏi", same(r.did[1], ["machine_run", "g1", M1, "thuong", 1]), r.did);

  // ---- «Chạy từ bước…» ----
  await fresh("g1", "thuong"); const S2 = saved();
  await pair("«Chạy từ bước 2»", () => fresh("g1", "thuong"), `runFrom('${M1}', 1)`, [S2, ["machine_run", "g1", M1, "thuong", 1]], ["bước 2/3", "Thường"]);
  const rfCases = { "máy vừa chạy việc khác": () => setStatus({ [M1]: { running: true } }), "máy vừa bị giữ": () => setStatus(HELD), "máy vừa dừng xử lý tay": () => setStatus({ [M1]: { parked: true } }),
                    "các bước đã đổi": () => js("currentScript().steps.splice(0, 1)"), "mở nhóm khác": () => js("openGroup('g2')"), "nhóm thành null": () => js("leaveGroup()") };
  for (const k in rfCases) { await fresh("g1", "thuong"); r = await go(`runFrom('${M1}', 1)`, true, rfCases[k]); check(`«Chạy từ bước», trong lúc hỏi: ${k} → KHÔNG chạy, có báo`, warned(r), r); }

  // ---- xoá kịch bản / xoá nhóm ----
  await pair("xoá nhóm", () => fresh("g1", ""), "delGroup()", [["group_delete", "g1"]], ["Nhóm A"]);
  await fresh("g1", ""); r = await go("delGroup()", true, () => js("openGroup('g2')")); check("xoá nhóm: nhóm đang mở đã là nhóm khác → KHÔNG xoá gì, có báo", warned(r), r);
  await fresh("g1", ""); r = await go("delGroup()", true, () => js("leaveGroup()")); check("xoá nhóm: nhóm đang mở thành null → KHÔNG xoá gì, có báo", warned(r), r);
  await fresh("g1", ""); r = await go("delGroup()", true, () => js("GROUP.name = 'Tên khác'")); check("xoá nhóm: nhóm đã đổi tên trong lúc hỏi → KHÔNG xoá gì, có báo", warned(r), r);
  await fresh("g1", ""); const S3 = saved(); S3[1].scripts = S3[1].scripts.filter(x => x.id !== "thuong");
  await pair("xoá kịch bản", () => fresh("g1", ""), "delScript('thuong')", [S3], ["Thường", "3 bước"]);
  const dsCases = { "kịch bản vừa chạy trên một máy": () => setStatus({ [M1]: { running: true, group_id: "g1", script_id: "thuong" } }), "mở nhóm khác": () => js("openGroup('g2')"), "nhóm thành null": () => js("leaveGroup()"),
                    "kịch bản đã bị xoá": () => js("GROUP.scripts.pop()"), "kịch bản đã bị sửa": () => js("GROUP.scripts[1].steps.pop()") };
  for (const k in dsCases) { await fresh("g1", ""); r = await go("delScript('thuong')", true, dsCases[k]); check(`xoá kịch bản, trong lúc hỏi: ${k} → KHÔNG xoá, có báo`, warned(r) && r.kept, r); }

  // ---- run.js: đối soát xong / dừng ngay / dừng tất cả ----
  await pair("«Đã kiểm tra xong»", () => fresh("", "", HELD), `ackHold('${M1}')`, [["machine_ack", M1]], [M1, "T-1"]);
  await fresh("", "", HELD); r = await go(`ackHold('${M1}')`, true, HELD2); check("«Đã kiểm tra xong»: lý do giữ đã đổi sang đơn khác → KHÔNG xác nhận, có báo", warned(r), r);
  await fresh("", "", HELD); r = await go(`ackHold('${M1}')`, true, () => setStatus({ [M1]: { running: false } })); check("«Đã kiểm tra xong»: máy hết bị giữ → KHÔNG xác nhận, có báo", warned(r), r);
  await fresh("", "", HELD); r = await go(`ackHold('${M1}')`, true, () => setStatus({ [M1]: { running: true, hold: HELD[M1].hold } })); check("«Đã kiểm tra xong»: máy đã chạy việc khác → KHÔNG xác nhận, có báo", warned(r), r);
  const LH = (o) => ({ [M1]: { running: true, mode: "api", login_hold: Object.assign({ ref: "T-9", job: 9, can_resume: true }, o || {}) } }), RUN = { [M1]: { running: true, mode: "api" } }, JOB = (job) => ({ [M1]: { running: true, mode: "api", job, status: "đang làm " + job } });
  await pair("«Dừng ngay» (biết mã đơn đang làm, đơn không đổi)", () => fresh("", "", JOB("T-1")), `stopMachine('${M1}', true)`, [["machine_stop", M1, true]], [M1, "bị bỏ dở"]);
  await pair("«Dừng ngay» (đơn đang làm)", () => fresh("", "", RUN), `stopMachine('${M1}', true)`, [["machine_stop", M1, true]], [M1, "bị bỏ dở"]);
  await pair("«Dừng ngay» (đơn đang treo)", () => fresh("", "", LH()), `stopMachine('${M1}', true)`, [["machine_stop", M1, true]], [M1, "T-9", "TREO"]);
  const smCases = { "đơn vừa thành TREO": [RUN, LH()], "đơn vừa hết treo": [LH(), RUN], "đơn treo khác": [LH(), LH({ ref: "T-10", job: 10 })], "hết chờ lệnh tiếp tục": [LH(), LH({ can_resume: false })],
                    "đơn treo khác mà cùng mã hiển thị": [LH(), LH({ job: 10 })], "máy đã sang làm đơn KHÁC": [JOB("T-1"), JOB("T-2")], "đơn đang làm vừa xong": [JOB("T-1"), JOB(null)], "máy vừa nhận đơn": [JOB(null), JOB("T-1")],
                    "máy đã dừng và đang giữ chờ kiểm tra": [RUN,{ [M1]: { running: false, hold: "đơn T-3 cần đối soát" } }] };
  for (const k in smCases) { await fresh("", "", smCases[k][0]); r = await go(`stopMachine('${M1}', true)`, true, () => setStatus(smCases[k][1])); check(`«Dừng ngay», trong lúc hỏi: ${k} → KHÔNG dừng, có báo`, warned(r), r); }
  await fresh("", "", RUN); await js(`stopMachine('${M1}')`); check("«Dừng» thường: không hỏi", asked.length === 0 && same(did(), [["machine_stop", M1, false]]), did());
  await fresh("", "", RUN); r = await go("stopAll(null)", false); check("«Dừng tất cả»: «Huỷ» → không dừng gì", none(r) && r.all.length === 0 && r.q.includes(M1), r);
  await fresh("", "", RUN); r = await go("stopAll(null)", true); check("«Dừng tất cả»: «Đồng ý» → stop_all(false)", same(r.did, [["stop_all", false]]), r);

  // bấm đúp ở chỗ «chờ một lệnh rồi mới hỏi»: chỉ MỘT hộp; xong lượt đó thì bấm lại hỏi lại được
  for (const [label, call, want] of [["«Dừng tất cả»", "stopAll(null)", ["stop_all", false]], ["«Danh mục»", `catalogOpen('${M1}', null)`, ["catalog_check", M1, null, null]]]) {
    await fresh("", "", RUN); js("showCatalog = () => {}"); G.reply.catalog_results = async () => ({ results: {} }); const p1 = js(call), p2 = js(call); await wait(); const n = asked.length, p3 = js(call); await wait(); const n3 = asked.length;
    pend.shift()(true); await wait(); while (pend.length) pend.shift()(false); await Promise.all([p1, p2, p3]); const ran = did().filter(c => c[0] === want[0]);
    const p4 = js(call); await wait(); const again = asked.length; while (pend.length) pend.shift()(false); await p4;
    check(label + ": bấm đúp → chỉ MỘT hộp hỏi, chạy một lần; lượt sau hỏi lại bình thường", n === 1 && n3 === 1 && same(ran, [want]) && again === 2, [n, n3, ran, again]);
  }
  await fresh("", "", RUN); G.reply.run_status = async () => { throw new Error("mất kết nối"); }; r = await go("stopAll(null)", false); G.reply = {};
  check("«Dừng tất cả»: đọc trạng thái LỖI → vẫn hỏi theo trạng thái biết gần nhất (nói rõ), không kết luận «không có máy nào đang chạy»", none(r) && r.q.includes(M1) && r.q.includes("theo trạng thái đọc lần gần nhất"), r);
  clear(); r = await go("stopAll(null)", false); check("«Dừng tất cả»: lượt trước lỗi → cờ đã nhả, bấm lại vẫn hỏi", r.n === 1 && !r.q.includes("lần gần nhất"), r);

  // ---- ví, dọn dữ liệu, gỡ công cụ, khoá AI ----
  await pair("bỏ ví", () => fresh(), `walletRemove('${M1}')`, [["wallet_remove", M1]], [M1, "KHÔNG kiểm tiền"]);
  const boxes = [{ dataset: { clean: "logs" } }, { dataset: { clean: "connection" } }];
  const clean = async () => { await fresh(); el("#ov-cleanup").querySelectorAll = () => boxes; el("#ov-cleanup").querySelector = () => null; el("#btn-clean-run").disabled = false; };
  await pair("dọn dữ liệu cũ", clean, "runCleanup()", [["cleanup_run", ["logs", "connection"]]], ["logs", "KẾT NỐI WEB NẠP"]);
  await clean(); r = await go("runCleanup()", true, () => js("holdWork('clean')")); check("dọn dữ liệu: một lượt dọn khác đang chạy → không dọn chồng, có báo", warned(r), r);
  await pair("gỡ công cụ", () => fresh(), "uninstallTool('esp-driver', 'Driver board', 'Gỡ driver')", [["sys_uninstall_tool", "esp-driver"]], ["Driver board", "mất cổng COM"]);
  await fresh(); r = await go("uninstallTool('esp-driver', 'Driver board', 'Gỡ driver')", true, () => js("OV_JOB = { label: 'cài «X»' }")); check("gỡ công cụ: việc cài khác vừa bắt đầu → không gỡ, có báo", none(r) && r.toasts[0] && r.toasts[0][1] === "warn", r); js("OV_JOB = null");
  js("renderAI = () => {}"); await pair("đổi khoá AI", () => fresh(), "renewAiToken()", [["ai_renew_token"]], ["Đổi khoá?"]);

  // ---- devices.js ----
  const mk = (key) => ({ dataset: { busykey: key }, innerHTML: "Nút", disabled: false }), OLD = {};
  js("rescan = async () => {}; loadDevices = async () => {}; showCatalog = () => {};");
  const dev = [["nạp lại firmware", "boardAction('reflash', M, __old)", ["board_reflash", M1], [M1]], ["XOÁ firmware", "boardAction('erase', M, __old)", ["board_erase", M1], [M1, "XOÁ SẠCH"]],
    ["cài lại driver", "boardAction('driver', M, __old)", ["sys_install_tool", "esp-driver"], ["driver USB"]], ["chỉnh con trỏ", "pointerFix(M, __old)", ["pointer_fix", M1, "green"], [M1]],
    ["kiểm danh mục", "catalogCheck(M, __old)", ["catalog_check", M1, null, null], [M1]], ["Setup iPhone", "iphoneSetup(M, __old)", ["iphone_setup", M1], [M1]]];
  js(`var M = '${M1}'`);
  for (const [label, call, want, says] of dev) {
    await pair(label, async () => { await fresh(); ctx.__old = mk("k:1"); }, call, [want], says);
    // bảng vẽ lại trong lúc hỏi: nút cũ rời trang, nút mới cùng khoá đang hiện
    await fresh(); ctx.__old = mk("k:1"); const twin = mk("k:1"), other = mk("k:2"); let end; G.reply[want[0]] = () => new Promise(res => { end = () => res({ ok: true }); });
    const p = js(call); await wait(); live.buttons = [twin, other]; pend.shift()(true); await wait();
    const during = [twin.disabled, other.disabled], p2 = js(call); await wait(); pend.shift()(true); await wait();
    const twice = did().length, told = toasts.slice(-1)[0]; end(); await p; await p2; await wait();
    check(label + ": bảng vẽ lại trong lúc hỏi → nút ĐANG HIỆN bị khoá khi việc chạy, xong thì nhả; câu hỏi thứ hai (bấm đúp) được đồng ý lúc việc còn chạy → không chạy chồng",
      same(during, [true, false]) && twin.disabled === false && twice === 1 && told && told[1] === "warn" && told[0].includes("bấm lại"), [during, twin.disabled, twice, told]);
  }
  await fresh(); ctx.__old = mk("k:1"); G.reply.iphone_setup = async () => ({ ok: true, msg: "xong", restart: true }); r = await go("iphoneSetup(M, __old)", true);
  check("Setup xong mà phải tự khởi động lại iPhone → hộp thông báo của app, KHÔNG chờ người bấm: nút nhả ngay", notices.length === 1 && notices[0].includes("Khởi động lại iPhone") && ctx.__old.disabled === false && js("BUSY_KEYS.size") === 0, [notices, ctx.__old.disabled]);
  await pair("xoá thiết bị", () => fresh(), "deleteDevice(M)", [["delete_device", M1]], [M1]);
  await fresh(); r = await go("deleteDevice(M)", true); check("xoá thiết bị xong → «Đã xoá …»", r.toasts.length === 1 && r.toasts[0][0] === "Đã xoá " + M1 && r.toasts[0][1] === "ok", r.toasts);
  await fresh(); G.reply.delete_device = async () => ({ ok: true, note: "Đã gỡ dòng cũ — ĐỪNG xoá nữa" }); r = await go("deleteDevice(M)", true); G.reply = {};
  check("xoá dòng cũ chắn việc đổi tên → hiện đúng lời của app thay cho «Đã xoá …», để lâu", r.toasts.length === 1 && r.toasts[0][0] === "Đã gỡ dòng cũ — ĐỪNG xoá nữa" && r.toasts[0][1] === "warn", r.toasts);

  // ---- esp.js: lưới board vẽ lại trong lúc hỏi ----
  const P1 = "COM5"; let cards = [];
  const card = (key, port, btns) => { const c = { dataset: { key, port }, kids: [], log: { innerHTML: "" } }; c.btns = btns.map(d => ({ dataset: d, disabled: false, closest: (s) => s === ".esp-card" ? c : null }));
    c.querySelectorAll = (s) => s.startsWith("button") ? c.btns : []; c.querySelector = (s) => s === ".esp-logbox" ? c.log : s === ".card-spinner" ? c.kids[0] || null : null;
    c.appendChild = (x) => { c.kids.push(x); x.remove = () => { c.kids.length = 0; }; }; return c; };
  const board = (name) => card("port:" + P1, P1, [{ esp: "erase", port: P1, name }, { esp: "restart", port: P1, name }, { esp: "btoff", port: P1, name }]);
  const lost = () => card("miss:B2", "COM7", [{ miss: "flash", port: "COM7", name: "B2" }]);
  el("#esp-grid").querySelectorAll = () => cards; js("espScan = async () => {}");
  const esp = async () => { await fresh(); cards = [board("B1"), lost()]; };
  const press = (i, k, fn) => () => { ctx.__b = cards[i].btns[k]; return js(`${fn}(__b.dataset.esp || __b.dataset.miss, __b)`); };
  const espCases = [["xoá sạch flash", press(0, 0, "handleEsp"), ["esp_erase", P1], [P1, "MẤT ghép nối"], 0, () => board("B1")], ["khởi động lại board", press(0, 1, "handleEsp"), ["board_restart", "B1"], ["B1"], 0, () => board("B1")],
    ["huỷ kết nối Bluetooth", press(0, 2, "handleEsp"), ["board_disconnect_bt", "B1", 30], ["B1", "30 giây"], 0, () => board("B1")], ["nạp lại board mất kết nối", press(1, 0, "handleMissing"), ["esp_flash", "COM7", "B2"], ["B2", "COM7"], 1, lost]];
  for (const [label, start, want, says, i, again] of espCases) {
    await pair(label, esp, start, [want], says);
    await esp(); r = await go(start, true, () => { cards = []; }); check(label + ": board không còn trong lưới → không làm, có báo", warned(r), r);
    await esp(); r = await go(start, true, () => { cards[i] = card(cards[i].dataset.key, cards[i].dataset.port, []); }); check(label + ": board đang dò lại / đang chạy (thẻ hết nút) → không làm, có báo", warned(r), r);
    await esp(); r = await go(start, true, () => { ctx.__k = cards[i].dataset; js("ESP_WORK.set(__k.key, { text: 'Đang nạp…', port: __k.port })"); }); check(label + ": trong lúc hỏi board đó vừa có việc khác → không chạy chồng, có báo", warned(r), r);
    await esp(); const old = cards[i]; let end; G.reply[want[0]] = () => new Promise(res => { end = res; });
    const p = start(); await wait(); cards[i] = again(); pend.shift()(true); await wait(); const now = cards[i], during = [now.kids.length, now.btns.every(b => b.disabled), old.kids.length];
    asked.length = 0; await press(i, 0, i ? "handleMissing" : "handleEsp")(); const second = [asked.length, did().length];
    cards[i] = again(); end({ ok: false, log: "NHAT-KY", error: "lỗi" }); await p; await wait();
    check(label + ": lưới vẽ lại → vòng xoay + khoá nút ở thẻ ĐANG HIỆN; bấm lần hai lúc đang chạy bị chặn; nhật ký ghi vào thẻ đang hiện; xong thì hết khoá",
      same(during, [1, true, 0]) && same(second, [0, 1]) && js("ESP_WORK.size") === 0 && (want[0].startsWith("esp_") ? cards[i].log.innerHTML.includes("NHAT-KY") : true), [during, second, cards[i].log]);
  }
  await esp(); r = await go(espCases[0][1], true, () => { cards[0] = board("B-KHAC"); }); check("xoá sạch flash: cổng đó giờ là board tên khác → không xoá, có báo", warned(r), r);
  await esp(); js("ESP = [{ port: 'COM5', flashed: true, name: 'B1' }]; ESP_MISSING = []; ESP_WORK.set('port:COM5', { text: 'Đang xoá', port: 'COM5' })");
  const made = []; el("#esp-grid").appendChild = (c) => made.push(c); el("#esp-grid").querySelectorAll = (s) => s === ".esp-card" ? made : []; ctx.__spun = []; js("espSpinLook = (c, t, on) => __spun.push([c.dataset.key, t, on]); renderESP()");
  check("lưới board tự vẽ lại giữa lúc đang làm (quét 60 giây / kết quả đẩy về) → thẻ mới vẫn xoay + khoá", same(ctx.__spun, [["port:COM5", "Đang xoá", true]]), ctx.__spun);

  // ---- định tuyến + quay về danh sách khi còn thay đổi chưa lưu ----
  const dirty = async () => { await fresh("g1", ""); el("#group-name").value = "Nhóm A sửa dở"; }, page = () => [js("GROUP ? GROUP.id : null"), js("GROUP_PAGE"), location.hash];
  const nav = (h) => () => { location.hash = h; return js("routeFromHash()"); };
  await dirty(); r = await go(nav("#flows/g2"), false); check("đổi địa chỉ sang nhóm khác, «Huỷ» → ở lại nhóm cũ (còn nguyên thay đổi), địa chỉ về trang hiện tại", none(r) && r.kept && same(page(), ["g1", "detail", "#flows/g1"]) && js("groupDirty()"), page());
  await dirty(); r = await go(nav("#flows/g2"), true); check("đổi địa chỉ sang nhóm khác, «Đồng ý» → sang đúng nhóm đó", r.n === 1 && same(page(), ["g2", "detail", "#flows/g2"]), page());
  await dirty(); r = await go(nav("#flows"), true); check("đổi địa chỉ về danh sách, «Đồng ý» → về danh sách", r.n === 1 && same(page(), [null, "list", "#flows"]), page());
  await dirty(); r = await go(nav("#flows"), false); check("đổi địa chỉ về danh sách, «Huỷ» → ở lại, địa chỉ khớp", none(r) && same(page(), ["g1", "detail", "#flows/g1"]), page());
  await dirty(); let p = nav("#flows/g2")(); await wait(); location.hash = "#flows"; await js("routeFromHash()"); await js("routeFromHash()"); const n1 = asked.length;
  pend.shift()(true); await wait(); const q2 = asked.slice(), mid = page(); if (pend.length) pend.shift()(true); await wait(); await p;
  check("hashchange thứ hai trong lúc đang hỏi → KHÔNG chồng câu hỏi", n1 === 1, n1);
  check("«Đồng ý» mà địa chỉ đã đổi → lời đồng ý cũ không mang sang: hỏi lại cho đích mới, rồi tới đúng đích mới", q2.length === 2 && q2[0].includes("chuyển nhóm") && q2[1].includes("quay về danh sách") && mid[0] === "g1" && same(page(), [null, "list", "#flows"]), [q2, mid, page()]);
  await dirty(); p = nav("#flows/g2")(); await wait(); location.hash = "#flows/g1"; await js("routeFromHash()"); pend.shift()(true); await wait(); await p;
  check("Back rồi Forward trong lúc hỏi, «Đồng ý» → địa chỉ đang là chính nhóm này: ở lại, không mất thay đổi", asked.length === 1 && same(page(), ["g1", "detail", "#flows/g1"]) && js("groupDirty()"), [asked.length, page()]);
  await dirty(); p = nav("#flows/g2")(); await wait(); location.hash = "#flows"; pend.shift()(false); await wait(); await p; check("«Huỷ» mà địa chỉ đã đổi → ở lại, địa chỉ về trang hiện tại", asked.length === 1 && same(page(), ["g1", "detail", "#flows/g1"]), page());
  await dirty(); p = nav("#flows/g2")(); await wait(); location.hash = "#la"; pend.shift()(true); await wait(); await p; check("«Đồng ý» mà địa chỉ thành địa chỉ lạ → ở lại, địa chỉ khớp trang", same(page(), ["g1", "detail", "#flows/g1"]), page());
  await dirty(); p = nav("#flows/g2")(); await wait(); js("leaveGroup()"); pend.shift()(false); await wait(); await p; check("nhóm bị xoá trong lúc hỏi, «Huỷ» → trang danh sách + địa chỉ khớp", same(page(), [null, "list", "#flows"]), page());
  await dirty(); r = await go("backToList()", false); check("«‹ Danh sách nhóm», «Huỷ» → ở lại, còn thay đổi", none(r) && r.kept && same(page(), ["g1", "detail", "#flows/g1"]), page());
  await dirty(); p = js("backToList()"); await wait(); pend.shift()(true); check("«‹ Danh sách nhóm», «Đồng ý» → về danh sách, trả true", (await p) === true && same(page(), [null, "list", "#flows"]), page());
  await dirty(); p = js("backToList()"); await wait(); js("openGroup('g2')"); pend.shift()(true); check("«‹ Danh sách nhóm»: không còn ở nhóm đã hỏi → không làm gì, trả false", (await p) === false && same(page(), ["g2", "detail", "#flows/g2"]), page());
  await dirty(); p = js("backToList()"); await wait(); location.hash = "#flows/g2"; await js("routeFromHash()"); const n2 = asked.length; pend.shift()(false); await p; check("bấm Back trong lúc «‹ Danh sách nhóm» đang hỏi → không chồng câu hỏi, «Huỷ» thì địa chỉ về đúng trang", n2 === 1 && same(page(), ["g1", "detail", "#flows/g1"]), [n2, page()]);
  await dirty(); p = nav("#flows/g2")(); await wait(); const bk = js("backToList()"); await wait(); const n4 = asked.length; while (pend.length) pend.shift()(false); await p; check("«‹ Danh sách nhóm» lúc bộ định tuyến đang hỏi → không chồng câu hỏi, trả false", n4 === 1 && (await bk) === false, n4);
  await dirty(); js("GROUPS = []"); location.hash = "#flows/g2"; const pa = js("routeFromHash()"), pb = js("routeFromHash()"); await wait(); const n5 = asked.length; while (pend.length) pend.shift()(false); await Promise.all([pa, pb]);
  check("hai lượt định tuyến cùng chờ danh sách nhóm → chỉ MỘT câu hỏi", n5 === 1, n5);
  await dirty(); p = nav("#flows")(); await wait(); js("openGroup('g2')"); el("#group-name").value = "Nhóm B sửa dở"; location.hash = "#flows"; pend.shift()(true); await wait(); const n6 = asked.length, pg6 = page(); while (pend.length) pend.shift()(false); await p;
  check("«Đồng ý» mà nhóm đang mở đã là nhóm KHÁC (cũng chưa lưu) → hỏi lại cho nhóm đó, không bỏ thay đổi của nó", n6 === 2 && pg6[0] === "g2" && same(page(), ["g2", "detail", "#flows/g2"]), [n6, pg6, page()]);

  // một hộp KHÁC đang mở / đang xếp hàng: Back / Forward không đi đâu, không xếp câu hỏi
  for (const [k, set] of [["đang mở", "ASK = { cancel: true }"], ["đang xếp hàng", "ASKS.push({})"]]) {
    await dirty(); js(set); await nav("#flows/g2")(); const a1 = [asked.length, page(), js("groupDirty()")]; await nav("#la")(); const a2 = page(); const bl = await js("backToList()"), a3 = [asked.length, page()]; js("ASK = null; ASKS.length = 0");
    check(`hộp khác ${k}: đổi địa chỉ → không điều hướng, không hỏi, địa chỉ về trang đang hiện; «‹ Danh sách nhóm» cũng không hỏi`,
      same(a1, [0, ["g1", "detail", "#flows/g1"], true]) && same(a2, ["g1", "detail", "#flows/g1"]) && bl === false && same(a3, [0, ["g1", "detail", "#flows/g1"]]), [a1, a2, bl, a3]);
  }
  await fresh("g1", ""); js("ASK = { cancel: true }"); await nav("#flows/g2")(); js("ASK = null"); check("hộp khác đang mở, nhóm KHÔNG có thay đổi: cũng không điều hướng", same(page(), ["g1", "detail", "#flows/g1"]), page());
  await dirty(); js("GROUPS = []"); location.hash = "#flows/g2"; p = js("routeFromHash()"); js("ASK = { cancel: true }"); await p; js("ASK = null"); check("hộp khác mở đúng lúc bộ định tuyến đang chờ danh sách nhóm → không hỏi, địa chỉ về trang hiện tại", asked.length === 0 && same(page(), ["g1", "detail", "#flows/g1"]), [asked, page()]);
  await fresh(); el(".view.active").id = "view-devices"; js("ASK = { cancel: true }"); location.hash = "#flows/g1"; ctx.__ev = { oldURL: "http://127.0.0.1/#cu" }; await js("routeFromHash(__ev)"); js("ASK = null"); check("hộp mở ở trang khác «Nhóm»: Back → trang đứng yên, địa chỉ về đúng địa chỉ trước đó", location.hash === "#cu" && js("GROUP") === null, location.hash);
  // trọn vẹn với hộp THẬT: đang sửa dở, hộp «Xoá nhóm» mở, bấm Back, rồi «Đồng ý»
  await dirty(); js("confirmBox = __realConfirm"); el("#confirm-modal").hidden = true; p = js("delGroup()"); await wait(); await nav("#flows")(); await wait(); const w1 = [el("#confirm-msg").textContent.includes("Xoá nhóm"), page()];
  await wait(450); el("#confirm-ok").onclick({}); await p; await wait(20); const w2 = [el("#confirm-modal").hidden, js("askPending()"), did(), page()]; js("confirmBox = __ask");
  check("hộp «Xoá nhóm» đang mở + Back + «Đồng ý» → xoá đúng nhóm, KHÔNG bật ra câu «có thay đổi CHƯA LƯU» của nhóm đã xoá", same(w1, [true, ["g1", "detail", "#flows/g1"]]) && same(w2, [true, false, [["group_delete", "g1"]], [null, "list", "#flows"]]), [w1, w2]);
  await fresh("g1", ""); js("backToList()"); check("không có thay đổi chưa lưu → về danh sách ngay, không hỏi", asked.length === 0 && same(page(), [null, "list", "#flows"]), page());

  // ---- tự đọc lại mỗi 60 giây: đang hỏi có / không thì thôi (như các hộp khác); hộp thông báo có thể nằm đó rất lâu nên không tính ----
  await fresh(); js("var __scans = 0; espScan = async () => { __scans++; }"); el(".view.active").id = "view-esp"; el("#ready-modal").hidden = el("#probe-modal").hidden = true;
  const cm = el("#confirm-modal"), scans = (open, ask) => { cm.hidden = !open; cm.dataset.ask = ask; js("__scans = 0; refreshCurrentView(false)"); return js("__scans"); };
  check("tự đọc lại: hộp hỏi đang mở → bỏ qua lượt này; hộp thông báo / không hộp nào → vẫn đọc", same([scans(true, "1"), scans(true, ""), scans(false, "1")], [0, 1, 1])); cm.hidden = true;

  // ---- main.js: khởi động lại app ----
  js("init()"); await wait(20); await pair("khởi động lại app", async () => { await fresh(); }, () => el("#btn-restart").onclick(), [["restart_app"]], ["Khởi động lại app?"]);
  // hàm «Kiểm tra iPhone»: hiện không việc nào phải hỏi; đổi máy trong lúc chờ thì lệnh vẫn đi tới iPhone lúc bấm
  await fresh(); js("READY_UDID = 'U-1'; checkReady = () => {}"); p = js("readyAction('pair', null)"); js("READY_UDID = 'U-2'"); await p; check("hộp «Kiểm tra iPhone»: lệnh đi tới đúng iPhone lúc bấm", same(did(), [["ios_pair", "U-1"]]), did());
  check("không lời hứa nào bị rơi lỗi trong cả bài", errs.length === 0, errs);
  process.stdout.write(JSON.stringify(res)); process.exit(0);
})().catch(e => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm các chỗ gọi chạy tới cuối", String(e && e.stack)]]))); process.exit(0); });
"""

PAGE_SETUP = PAGE[:PAGE.index("\n(async () => {\n  const HELD = ")]       # khung «cả trang + API giả» không kèm ca kiểm nào: test_ui_init, test_ui_holds dùng lại


def run_js(title, node, code, *args):
    print("== %s ==" % title)
    r = nodejs.run([node, "-e", code, *args], capture_output=True, text=True, encoding="utf-8", timeout=120)
    try:
        rows = json.loads(r.stdout)
    except ValueError:
        rows = []
    if not rows:                                         # không in ra gì (node sập) = HỎNG, không phải «không có lỗi»
        ok(False, "chạy được mã giao diện bằng node", (r.returncode, r.stdout[-300:], r.stderr[-600:]))
    for good, name, ctx in rows:
        ok(good, name, json.dumps(ctx, ensure_ascii=False)[:900])


def main():
    static_part()
    node = shutil.which("node")
    if not node:
        print("  (BỎ QUA phần chạy mã giao diện: máy không có node)")
    else:
        run_js("b. Hộp hỏi / hộp thông báo", node, BOX, WEB)
        run_js("c + d. Từng chỗ gọi: huỷ / đồng ý / trạng thái đổi trong lúc hỏi", node, PAGE, WEB, json.dumps(page_scripts()))
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
