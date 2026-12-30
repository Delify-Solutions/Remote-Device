#!/usr/bin/env python3
"""
Kiểm phần LỘ TRÌNH CÁC BƯỚC của trình sửa kịch bản (app/web/steps.js, stepedit.js, screen.js, orders.js…) — lấy đúng mã nguồn các hàm từ các
tệp JS của trang (nối lại theo thứ tự nạp trong index.html), chạy bằng `node`, không cần trình duyệt:
  • mỗi loại bước viết thành một câu; chữ do người dùng / thiết bị đưa vào luôn được thoát HTML; {{biến}} thành nhãn riêng;
  • loại bước lạ (kể cả trùng tên thuộc tính có sẵn như «constructor») không làm hỏng trang;
  • đổi cách chạy của kịch bản sang «nhận đơn» và ngược lại: bước không bị mất, không bị nhân đôi;
  • «bấm lên ảnh để thêm bước chạm»: chèn theo BƯỚC đã chọn (không theo số thứ tự) — xoá / chèn bước khác không làm lệch chỗ;
    kịch bản nhận đơn mà chưa chọn giai đoạn thì không đoán chỗ;
  • ô bấm «Lấy từ đơn» của bước gõ chữ: đúng các trường đăng nhập của pool trên gateway theo từng giai đoạn, không đoán tên khi chưa đọc được pool;
  • bước của kịch bản nhận đơn CHỈ là bước ghi trong kịch bản (không mượn bước của gateway); giai đoạn bắt buộc trống thì có trong dòng «còn thiếu»;
    dấu «đã chép bước đời cũ từ gateway» được giữ qua các lần nạp / lưu, lời báo sau khi chép.

    ./.venv/bin/python app/tests/test_ui_steps.py
"""
from __future__ import annotations
import json, os, re, shutil, subprocess, sys
import nodejs     # noqa: E402 — chạy mã JS qua tệp tạm (dòng lệnh Windows có giới hạn độ dài)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ui_controls import function_source, ui_source

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def const_source(src: str, name: str) -> str:
    """Nguyên văn `const <name> = …;` (một dòng, hoặc nhiều dòng kết thúc bằng dòng `};` / `];`)."""
    start = src.index("const %s = " % name)
    line_end = src.index("\n", start)
    first = src[start:line_end]
    if first.rstrip().endswith(";"):
        return first
    m = re.compile(r"^[}\]];", re.M).search(src, line_end)
    return src[start:m.end()]


def holds_source(js: str, stubs: str = "") -> str:
    """Phần «chờ Python có giới hạn + cờ đang chạy» THẬT của core.js (inTime, holdWork…) cho các bài lấy riêng từng hàm. `stubs`: khai thêm những thứ
    bài đó chưa có (busy, SCAN_MAX_MS…). Hành vi của chính phần này: test_ui_holds.py."""
    line = lambda n: re.search(r"^const %s = .*$" % n, js, re.M).group(0)
    return "\n".join([stubs] + [line(n) for n in ("fmtSecs", "NO_REPLY", "MIN_MS")] + [const_source(js, "WORK")] + [line(n) for n in ("HOLDS", "holdName")]
                     + ["let HOLD_SEQ = 0;", "async " + function_source(js, "inTime")]
                     + [function_source(js, n) for n in ("busyKey", "holdBlocked", "lateText", "holdWork")])


HARNESS = r"""
const out = {};
// ---- 1. câu của từng loại bước + thoát HTML ----
const X = '<img src=x onerror=alert(1)>"\'&';
const samples = {
  tap: { type: "tap", x: 12, y: 34 }, tap_text: { type: "tap_text", text: X }, type: { type: "type", text: X },
  key: { type: "key", name: X }, combo: { type: "combo", keys: X }, launch: { type: "launch", app: X }, home: { type: "home" },
  wait: { type: "wait", seconds: 1.5 }, wait_text: { type: "wait_text", text: X, timeout: 30 }, assert_text: { type: "assert_text", text: X },
  swipe_dir: { type: "swipe", dir: "left" }, swipe_bad: { type: "swipe", dir: X }, swipe_xy: { type: "swipe", x1: 1, y1: 2, x2: 3, y2: 4 },
  hold: { type: "hold", x: 5, y: 6, seconds: 1.2 }, hold_text: { type: "hold_text", text: X }, strange: { type: X, text: X },
  tap_if: { type: "tap_if", text: "Game Center", tap: "Hủy", timeout: 8 }, tap_if_self: { type: "tap_if", text: X }, tap_if_x: { type: "tap_if", text: "A", tap: X, timeout: 0 },
};
out.sentences = {};
for (const k of Object.keys(samples)) out.sentences[k] = stepSentence(samples[k]);
out.vars = stepSentence({ type: "type", text: "{{username}} và {{ package.ocr_text }} — {{<b>}} {{}}" });
out.spaces = stepSentence({ type: "type", text: "  " });
out.kinds = ["tap", "type", "launch", "wait_text", "constructor", "__proto__", "toString", "la"].map(t => stepKind(t));
out.kindIf = stepKind("tap_if");
out.multi = stepSentence({ type: "tap_if", timeout: 8, cases: [{ text: "mật khẩu", tap: "Hủy" }, { text: X }, "rác", null] });
out.multiText = stepText({ type: "tap_if", timeout: 8, cases: [{ text: "A", tap: "B" }, { text: "C" }] });
out.parse = parseIfCases("Game Center => Hủy\n  mật khẩu|Password ->  Hủy \n\nChỉ thấy\nA→B\n => thiếu chữ cần thấy\nĐóng => Đóng");
out.parseEmpty = [parseIfCases(""), parseIfCases(null), parseIfCases("   \n => x")];
out.parseMany = parseIfCases(Array.from({ length: 20 }, (_, i) => "a" + i).join("\n")).length;

// ---- 2. đổi cách chạy ----
const A = { type: "home" }, B = { type: "launch", app: "g" };
let sc = { id: "s", name: "S", steps: [A, B], mode: "once", loops: 1 };
setScriptMode(sc, "orders");
out.toOrders = { mode: sc.mode, steps: sc.steps.length, login: sc.orders.steps.login.length, sameObjects: sc.orders.steps.login[0] === A && sc.orders.steps.login[1] === B,
                 phases: Object.keys(sc.orders.steps).length, count: scriptStepCount(sc) };
setScriptMode(sc, "orders");
out.ordersTwice = { login: sc.orders.steps.login.length, steps: sc.steps.length };
setScriptMode(sc, "once");
out.backOnce = { mode: sc.mode, steps: sc.steps.length, login: sc.orders.steps.login.length, loops: sc.loops, count: scriptStepCount(sc) };
setScriptMode(sc, "orders"); sc.orders.steps.purchase.push({ type: "tap_text", text: "Mua" });
setScriptMode(sc, "loop");
out.backWithOther = { mode: sc.mode, steps: sc.steps.length, login: sc.orders.steps.login.length, purchase: sc.orders.steps.purchase.length, loops: sc.loops };
setScriptMode(sc, "orders");
out.againOrders = { login: sc.orders.steps.login.length, purchase: sc.orders.steps.purchase.length, steps: sc.steps.length, count: scriptStepCount(sc) };
let sc2 = { id: "t", name: "T", steps: [A], mode: "once", loops: 1, orders: normApi({ pool: "p", steps: { nav: [B] } }) };
setScriptMode(sc2, "orders");
out.keepExisting = { steps: sc2.steps.length, login: sc2.orders.steps.login.length, nav: sc2.orders.steps.nav.length, pool: sc2.orders.pool };
let sc3 = { id: "u", name: "U", steps: [A], mode: "once", loops: 1 };
setScriptMode(sc3, "la-lung"); out.strangeMode = sc3.mode;
setScriptMode(sc3, "loop"); out.loopLoops = sc3.loops;

// ---- 3. bấm ảnh để thêm bước chạm ----
const T = (n) => ({ type: "tap", x: n, y: n });
const s1 = { type: "home" }, s2 = { type: "wait", seconds: 1 }, s3 = { type: "key", name: "enter" };
FLOW.steps = [s1, s2, s3];
ORDERS = null; PICK_TO = { list: FLOW.steps, after: s1 };
addPicked(T(1)); addPicked(T(2));
out.afterAnchor = FLOW.steps.map(x => x.type + (x.x || ""));
FLOW.steps.splice(0, 1);                       // xoá bước đứng TRƯỚC chỗ đang chèn
addPicked(T(3));
out.afterDeleteOther = FLOW.steps.map(x => x.type + (x.x || ""));
const anchor = PICK_TO.after;
FLOW.steps.splice(FLOW.steps.indexOf(anchor), 1);   // xoá chính bước đang làm mốc
addPicked(T(4));
out.anchorGone = FLOW.steps.map(x => x.type + (x.x || ""));
PICK_TO = { list: FLOW.steps, after: null };
addPicked(T(5));
out.head = FLOW.steps.map(x => x.type + (x.x || "")).slice(0, 2);
PICK_TO = null; FLOW.steps = [s1];
out.noTargetPlain = addPicked(T(6)) === true && FLOW.steps.map(x => x.type + (x.x || "")).join(",") === "home,tap6";
PICK_TO = null; ORDERS = { orders: { steps: { login: [] } } }; TOASTS.length = 0;
const before = JSON.stringify(FLOW.steps);
out.noTargetOrders = addPicked(T(7)) === false && JSON.stringify(FLOW.steps) === before && TOASTS.length === 1 && PICK_TO === null;
const other = [];
PICK_TO = { list: other, after: null };
addPicked(T(8));
out.intoOtherList = other.length === 1 && JSON.stringify(FLOW.steps) === before;
out.renders = RENDERS;

// ---- 4. dữ liệu của ĐƠN chèn được vào bước (ô bấm «Lấy từ đơn») ----
const names = (v) => v.items.map(x => x.name);
out.varsNoOrders = orderVars([]);                                   // không phải kịch bản nhận đơn
CFG = normApi({ pool: "p", steps: {} }); GW_POOL = null;
out.varsNoPool = orderVars(CFG.steps.login);                        // chưa đọc được pool
GW_POOL = { code: "khac", login_fields: [{ key: "username", label: "U" }] };
out.varsOtherPool = orderVars(CFG.steps.login);                     // đang giữ cấu hình của pool KHÁC
GW_POOL = { code: "p", login_fields: [{ key: "username", label: "Email <b>", secret: false }, { key: "password", label: "", secret: true }, { key: "x y", label: "rác" }, null, { key: 5 }, { label: "thiếu tên" }] };
out.varsLogin = orderVars(CFG.steps.login);
out.varsOtp = names(orderVars(CFG.steps.otp));
out.varsBuy = names(orderVars(CFG.steps.purchase));
out.varsAfter = names(orderVars(CFG.steps.after));
out.varsNav = names(orderVars(CFG.steps.nav));
out.varsFinish = names(orderVars(CFG.steps.finish));
out.varsStranger = names(orderVars([]));                            // danh sách không thuộc giai đoạn nào
out.pkgLogin = orderVars(CFG.steps.login, "package.");
out.pkgBuy = names(orderVars(CFG.steps.purchase, "package."));
GW_POOL = { code: "p", login_fields: "rác" };
out.varsBadFields = orderVars(CFG.steps.login);
CFG = normApi({ pool: "", steps: {} }); GW_POOL = null;
out.varsNoPoolChosen = orderVars(CFG.steps.login);
out.chips = varChips({ items: [{ name: "username", label: X, secret: false }, { name: "password", label: "Mật khẩu", secret: true }], note: "" });
out.chipsNote = varChips({ items: [], note: X });
const inp = { value: "abXYcd", selectionStart: 2, selectionEnd: 4, focus() { this.focused = true; }, setSelectionRange(a, b) { this.sel = [a, b]; } };
insertAtCursor(inp, "{{username}}");
out.insert = [inp.value, inp.sel, inp.focused === true];
const inp2 = { value: "ab", selectionStart: null, selectionEnd: null, focus() {}, setSelectionRange(a, b) { this.sel = [a, b]; } };
insertAtCursor(inp2, "{{otp}}");
out.insertEnd = [inp2.value, inp2.sel];

// ---- 5. bước «bấm / giữ vào chữ»: chờ chữ hiện ra ----
out.waitSentence = [stepSentence({ type: "tap_text", text: "A", timeout: 5 }), stepSentence({ type: "tap_text", text: "A", timeout: 0 }), stepSentence({ type: "tap_text", text: "A", timeout: X }),
                    stepSentence({ type: "hold_text", text: "A", seconds: 1, timeout: 3 }), stepSentence({ type: "hold_text", text: "A", seconds: 1 }), stepText({ type: "tap_text", text: "A", timeout: 5 }),
                    stepText({ type: "tap_text", text: "A" })];
out.waitField = [textWaitField(null).value, textWaitField({ type: "tap_text", text: "A" }).value, textWaitField({ type: "tap_text", text: "A", timeout: 7 }).value, textWaitField({ timeout: "x" }).value];
const ws = (raw) => { const st = { type: "tap_text", text: "A", timeout: 9 }; setTextWait(st, raw); return "timeout" in st ? st.timeout : null; };
out.waitSet = [ws("5"), ws("0"), ws(""), ws("abc"), ws("-3"), ws("999"), ws("2.5")];

// ---- 6. bước «bấm vào vùng ảnh» ----
const PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
out.imgSentence = [stepSentence({ type: "tap_image", image: PNG, w: 90, h: 90, timeout: 5 }), stepSentence({ type: "tap_image", image: PNG }),
                   stepSentence({ type: "tap_image", image: X }), stepSentence({ type: "tap_image" }), stepSentence({ type: "tap_image", image: PNG + '" onerror="alert(1)' })];
out.imgText = [stepText({ type: "tap_image", image: PNG, w: 90, h: 90, timeout: 5 }), stepText({ type: "tap_image", image: PNG, w: X, h: X })];
out.imgSrc = [imageSrc(PNG) === "data:image/png;base64," + PNG, imageSrc(""), imageSrc(null), imageSrc("abc def"), imageSrc("data:image/png;base64," + PNG), imageSrc("AAAA===="), imageSrc("A".repeat(1200001))];
out.imgKind = stepKind("tap_image");
// ---- 9. «trong cùng ô phải có chữ» + «chưa thấy thì lướt» ----
out.card = [stepSentence({ type: "tap_text", text: "{{package.ocr_text}}", near: "{{package.price_text}}", scroll: "left", timeout: 5 }),
            stepSentence({ type: "assert_text", text: "500", near: X, near_dir: "right", scroll: X }), stepSentence({ type: "tap_text", text: "A" }),
            stepText({ type: "tap_text", text: "500", near: "CHF 2.30" }), stepText({ type: "assert_text", text: "500" })];
const cs1 = { type: "tap_text", text: "A", near: "x", near_dir: "left", scroll: "up", scrolls: 3 };
setCard(cs1, { near: "  ", near_dir: "left", scroll: "" });
const cs2 = { type: "tap_text", text: "A" };
setCard(cs2, { near: " CHF 2.30 ", near_dir: "below", scroll: "left" });
const cs3 = { type: "tap_text", text: "A" };
setCard(cs3, { near: "B", near_dir: X, scroll: X });
out.setCard = [cs1, cs2, cs3];
const cs4 = { type: "tap_text", text: "A", near: "B", near_dir: "above" };          // hướng của bản trước, nay không còn
const f4 = cardFields(cs4, []).find(f => f.key === "near_dir");
setCard(cs4, { near: "B", near_dir: f4.value, scroll: "" });
out.legacyDir = [cs4, f4.options.some(o => o.value === "above"), stepSentence(cs4)];
// ---- 9b. bước «Purchase» của BẢNG MUA (`sheet` …) + MỐC TIỀN (`money`) ----
const SHEET = { type: "tap_text", text: "Purchase", sheet: "App Store", price: "{{package.price_text}}", sheet_wait: 90, confirm: "Sign in with Apple ID|Enter the password for",
                confirm_wait: 50, retry: 2, retry_after: 8, money: true };
const cs5 = JSON.parse(JSON.stringify(SHEET)); cs5.timeout = 20;
setCard(cs5, { near: "", near_dir: "below", scroll: "" }); setTextWait(cs5, "0");
out.sheet = [stepSentence(SHEET), stepSentence({ type: "tap_text", text: "Purchase", sheet: X, price: X, confirm: X, retry: 9, retry_after: 1, sheet_wait: 999, money: true }),
             stepSentence({ type: "tap_text", text: "A", timeout: 5, money: "true" }), stepSentence({ type: "tap_text", text: "A", sheet: "S", retry: 2 }), cs5];

// ---- 8. trang «Theo dõi» ----
out.atParse = parseIfCases("Sign Players => @667,571\nA => @ 12 ; 34\nB => @-1,5\nC => @x,y");
out.atLines = out.atParse.map(ifCaseLine);
out.thenParse = parseIfCases("Require password for => Always Require | phím enter\nA => B | key ESC\nC | phím enter\nD => phím esc | phím enter\nE => F | phím xyz\nG => @5,6 | phím enter");
out.thenLines = out.thenParse.map(ifCaseLine);
out.thenSentence = [stepSentence({ type: "tap_if", text: "Require password for", tap: "Always Require", then_key: "enter", timeout: 40 }),
                    stepSentence({ type: "tap_if", text: "A", key: "esc", then_key: "enter" })];
out.thenSingle = ifCases({ type: "tap_if", text: "A", tap: "B", then_key: "enter" }).map(ifCaseLine);
out.atSentence = [stepSentence({ type: "tap_if", text: "Sign Players", at: [667, 571], timeout: 9 }), stepSentence({ type: "tap_if", text: "A", at: [X, 1] }),
                  stepText({ type: "tap_if", text: "A", at: [1, 2], timeout: 3 }), stepSentence({ type: "tap_if", text: "A", at: [-5, 3] })];
out.ifAt = [ifAt({ at: [1, 2] }), ifAt({ at: [-1, 5] }), ifAt({ at: [1, 2, 3] }), ifAt({ at: [1.5, 2] }), ifAt({ at: [10000, 1] }), ifAt(null)];
out.until = [stepSentence({ type: "tap_if", text: "A", tap: "B", timeout: 60, until: "Shop" }), stepSentence({ type: "tap_if", text: "A", tap: "B", timeout: 60, until: X })];
out.monDur = [0, 6.4, 59.6, 60, 130, 3600, 3785, -5, "abc"].map(monDur);
out.monResult = ["done", "failed", "review", "error", null, X].map(monResult);
out.monItems = [monItems([{ name: "1050 Coins", qty: 2 }, { code: "starter" }, null]), monItems(null), monItems("rác")];
out.monLive = [monLiveLine(null),
  monLiveLine({ kind: "nhận đơn", group: "Nhóm A", script: "nạp Efootball", order: { id: "7", ref: "T-7" }, phase: "Đăng nhập", step: { what: "Bấm vào chữ «Login»", i: 5, n: 16, phase: "Đăng nhập", since: 100 } }),
  monLiveLine({ kind: "chạy thử một bước", last: { what: "Tap chữ «Shop»", ok: false, msg: "không thấy chữ", t: 90, i: 1 } }),
  monLiveLine({ kind: "kịch bản", group: "G", phase: "Mua một gói", since: 50 })];
const EV = [{ ev: "step", t: 1, what: "lẻ", ok: true, dur: 1 },
  { ev: "run_begin", t: 2, id: "r1", kind: "nhận đơn", group: "G", script: "S" }, { ev: "order_begin", t: 3, run: "r1", order: "7", ref: "T-7", items: [{ name: X, qty: 1 }] },
  { ev: "step", t: 4, run: "r1", order: "7", what: X, ok: false, msg: X, i: 2, n: 5, phase: "Đăng nhập", dur: 2.2 }, { ev: "note", t: 5, run: "r1", text: X, kind: "bad" },
  { ev: "order_end", t: 6, run: "r1", order: "7", ref: "T-7", result: "review", msg: X, dur: 70 }, { ev: "run_end", t: 7, run: "r1", status: "DỪNG", dur: 5 },
  { ev: "run_begin", t: 8, id: "r2", kind: "chạy thử" }, "rác", null];
const G8 = monGroup(EV);
out.monGroup = G8.map(b => [b.id, !!b.run, !!b.end, b.items.length]);
out.monGroupBad = [monGroup(null).length, monGroup("x").length];
out.monHtml = EV.filter(e => e && typeof e === "object").map(monEventHtml).join("|");
out.monBlocks = monBlocksHtml(EV, "trống");
out.monEmpty = monBlocksHtml([], X);
out.monClock = [monClock(0), monClock(1795700000, true)];
out.imgMin = ["90", "80", "0.8", "1", "", "abc", "-5", "0", "20", "100", "99.6"].map(parseImageMin);
const px = (list) => { const d = []; list.forEach(([r, g, b]) => d.push(r, g, b, 255)); return d; };
out.flat = [flatPixels(px(Array(100).fill([255, 0, 0]))), flatPixels(px(Array(100).fill([77, 77, 77]))), flatPixels(px(Array(50).fill([255, 0, 0]).concat(Array(50).fill([0, 255, 0])))),
            flatPixels(px(Array(50).fill([200, 200, 200]).concat(Array(50).fill([20, 20, 20])))), flatPixels([])];
const RECT = { left: 100, top: 50, width: 667, height: 375 }, SCR = { w: 1334, h: 750 };      // ảnh 1334×750 hiện thu nhỏ một nửa
out.region = [dragRegion({ x: 706, y: 368 }, { x: 751, y: 413 }, RECT, SCR),                    // kéo quanh nút menu (1257,682)
              dragRegion({ x: 751, y: 413 }, { x: 706, y: 368 }, RECT, SCR),                    // kéo ngược (từ dưới-phải lên trên-trái)
              dragRegion({ x: 300, y: 200 }, { x: 303, y: 204 }, RECT, SCR),                    // gần như không kéo → là một cú bấm
              dragRegion({ x: 300, y: 200 }, { x: 304, y: 208 }, RECT, SCR),                    // kéo tí tẹo → quá nhỏ
              dragRegion({ x: 110, y: 60 }, { x: 760, y: 420 }, RECT, SCR),                     // khoanh gần hết màn hình → quá lớn
              dragRegion({ x: 700, y: 380 }, { x: 900, y: 600 }, RECT, SCR),                    // kéo ra NGOÀI ảnh → cắt gọn trong ảnh
              dragRegion({ x: 300, y: 200 }, { x: 400, y: 300 }, { left: 0, top: 0, width: 0, height: 0 }, SCR), dragRegion({ x: 1, y: 1 }, { x: 50, y: 50 }, RECT, { w: 0, h: 0 }), dragRegion(null, null, RECT, SCR)];

// ---- 7. «nhấn phím» trong bước có điều kiện; mở mới app; gõ từng ký tự; «Chạy lại» máy đang giữ ----
out.keyParse = parseIfCases("lưu mật khẩu này => phím esc\nGame Center => Hủy\nx => key ENTER\ny => phim tab\nz => phím f13\nw => phím\nv => phím delete");
out.keyLines = out.keyParse.map(ifCaseLine);
out.keySentence = [stepSentence({ type: "tap_if", text: "lưu mật khẩu này", key: "esc", timeout: 5 }), stepSentence({ type: "tap_if", timeout: 0, cases: [{ text: "A", key: "esc" }, { text: "B", tap: "C" }] }),
                   stepSentence({ type: "tap_if", text: "A", key: X }), stepText({ type: "tap_if", text: "A", key: "esc", timeout: 3 })];
out.keyCases = [ifCases({ type: "tap_if", text: "A", key: "esc" }), ifKey({ key: " ESC " }), ifKey({ key: X }), ifKey(null)];
out.fresh = [stepSentence({ type: "launch", app: "efootball", fresh: true }), stepSentence({ type: "launch", app: "efootball" }), stepText({ type: "launch", app: "efootball", fresh: true }), stepText({ type: "launch", app: "efootball" })];
out.gap = [stepSentence({ type: "type", text: "{{otp}}", gap: 0.4 }), stepSentence({ type: "type", text: "abc" }), stepSentence({ type: "type", text: "abc", gap: X })];
out.clearType = [stepSentence({ type: "type", text: "{{username}}", clear: true }), stepSentence({ type: "type", text: "abc" }), stepSentence({ type: "type", text: "abc", clear: "false" })];
const G = { id: "g1" }, S = { id: "s1", mode: "orders" };
out.rerun = [canRerunHeld({ hold: "đơn cần đối soát", group_id: "g1", script_id: "s1" }, G, S), canRerunHeld({ hold: "x", group_id: "g1", script_id: "khac" }, G, S),
             canRerunHeld({ hold: "x", group_id: "khac", script_id: "s1" }, G, S), canRerunHeld({ hold: "x", group_id: "g1", script_id: "s1", running: true }, G, S),
             canRerunHeld({ group_id: "g1", script_id: "s1" }, G, S), canRerunHeld({ hold: "x", group_id: "g1", script_id: "s1" }, G, { id: "s1", mode: "once" }), canRerunHeld(null, G, S),
             canRerunHeld({ hold: "x", unsure: true }, G, S), canRerunHeld({ hold: "x", unsure: true }, G, { id: "s1", mode: "once" }), canRerunHeld({ hold: "x", unsure: true, running: true }, G, S)];

// ---- 10. kịch bản nhận đơn: bước chỉ nằm trong kịch bản; chép MỘT LẦN bước đời cũ từ gateway ----
const own = { type: "tap_text", text: "Mua" };
const OS = { id: "o", name: "O", steps: [], mode: "orders", loops: 1, orders: normApi({ pool: "p", steps: { purchase: [own] } }) };
ORDERS = OS;
// pool đang nạp có kèm khối `steps` kiểu cũ: giao diện không được đọc tới
GW_POOL = { code: "p", missing_rules: ["Nạp <b>"], required_phases: ["login", "purchase", "finish"], steps: { login: [{ type: "home" }], finish: [{ type: "home" }], nav: [{ type: "home" }] } };
const L = flowLists();
out.lists = { keys: L.map(l => l.key), labels: L.map(l => l.label), sameArrays: L.every(l => l.steps === OS.orders.steps[l.key]), counts: L.map(l => l.steps.length),
              required: L.filter(l => l.required).map(l => l.key), extra: [...new Set(L.flatMap(l => Object.keys(l)))].sort() };
ORDERS = null; FLOW.steps = [own];
out.listsPlain = flowLists().map(l => [l.key, l.steps === FLOW.steps]);
GW = { url: "https://gw", has_key: true };
out.missPool = ordersMissing(OS);
OS.orders.steps.login.push({ type: "home" }); OS.orders.steps.finish.push({ type: "home" });
out.missNone = ordersMissing(OS).filter(m => m.includes("giai đoạn"));
OS.orders.steps.login.length = 0; GW_POOL = null;
out.missNoPoolCfg = ordersMissing(OS);                          // chưa đọc được pool: bước bắt buộc còn thiếu vẫn phải được nhắc
GW = { url: "", has_key: false };
out.missNoGw = ordersMissing(OS);
out.copiedFlag = [normApi({}).gw_steps_copied, normApi({ gw_steps_copied: true }).gw_steps_copied, normApi({ gw_steps_copied: "true" }).gw_steps_copied, normApi({ gw_steps_copied: 1 }).gw_steps_copied,
                  normApi(JSON.parse(JSON.stringify(normApi({ gw_steps_copied: true })))).gw_steps_copied];
out.adoptText = [adoptedText({ after: 1, finish: 4 }), adoptedText({ finish: 2, login: 7, la: 9, nav: "3", otp: 0, purchase: -1 }), adoptedText({}), adoptedText(null), adoptedText({ login: X })];
// ảnh bằng chứng (`shot`) giữ nguyên khi chủ dự án mở bước ra sửa rồi lưu (ô chữ không có chỗ cho `shot`)
const P7 = { type: "tap_if", timeout: 40, until: "Purchase Successful", cases: [{ text: "Require password for", tap: "Always Require" },
            { text: "You're all set|Bạn Đã Hoàn Tất", tap: "OK", shot: "store", note: "n" }] };
const s7 = JSON.parse(JSON.stringify(P7));
setIfCases(s7, P7, ifCases(P7).map(ifCaseLine).join("\n"));                       // mở ra, không sửa gì, lưu
const s7b = JSON.parse(JSON.stringify(P7));
setIfCases(s7b, P7, ifCases(P7).map(ifCaseLine).join("\n") + "\nConfirmation => Buy");  // sửa: thêm một dòng
const s7c = JSON.parse(JSON.stringify(P7));
setIfCases(s7c, P7, "You're all set|Bạn Đã Hoàn Tất => OK");                      // bỏ bớt còn một trường hợp
const T1 = { type: "tap_if", text: "To Title Screen", timeout: 4, shot: "login" };
const t1 = JSON.parse(JSON.stringify(T1));
setIfCases(t1, T1, ifCases(T1).map(ifCaseLine).join("\n"));
const t1b = JSON.parse(JSON.stringify(T1));
setIfCases(t1b, T1, "To Title Screen\nKhác => Đóng");
const odd = { type: "tap_if", cases: [{ text: "A", shot: "<b>x</b>" }, { text: "B" }] };
const so = JSON.parse(JSON.stringify(odd));
setIfCases(so, odd, "A\nB");
out.shotKeep = [s7.cases, s7b.cases, s7c, t1, t1b, so.cases];
out.shotSentence = [stepSentence(P7), stepSentence(T1), stepSentence({ type: "tap", x: 1, y: 2, shot: "game" }), stepSentence(odd)];
// «lướt trong hộp tìm nút» (`scroll`, `scroll_max`) và «chữ nút khớp nguyên dòng» (`exact`) giữ nguyên khi sửa bước rồi lưu
const PU = { type: "tap_if", timeout: 60, until: "Konami Digital Entertainment", cases: [
  { text: "Purpose of Data Processing for Digital Advertising", tap: "Consent", scroll: "up", scroll_max: 8, check: "I consent to the display of personalized", tap_retry: 3 },
  { text: "Show Ad Rewards", tap: "Show", exact: true }] };
const pu = JSON.parse(JSON.stringify(PU));
setIfCases(pu, PU, ifCases(PU).map(ifCaseLine).join("\n") + "\nKhác => Đóng");
const SA = { type: "tap_if", text: "Show Ad Rewards", tap: "Show", exact: true, timeout: 5 };
const sa = JSON.parse(JSON.stringify(SA));
setIfCases(sa, SA, ifCases(SA).map(ifCaseLine).join("\n"));
const bad = { type: "tap_if", cases: [{ text: "A", tap: "B", scroll: "cheo", scroll_max: 3 }, { text: "C", key: "esc", scroll: "up", exact: true }] };
const bd = JSON.parse(JSON.stringify(bad));
setIfCases(bd, bad, "A => B\nC => phím esc");
out.scrollKeep = [pu.cases, sa, bd.cases, stepSentence(PU)];
// «bấm lại» riêng của trường hợp (`repeat`, `repeat_gap` — hộp Apple «You're all set») giữ nguyên khi sửa trường hợp khác
const AG = { type: "tap_if", timeout: 40, cases: [{ text: "Confirmation", tap: "Buy" }, { text: "You're all set", tap: "OK", shot: "store", repeat: 7, repeat_gap: 20 }] };
const ag = JSON.parse(JSON.stringify(AG));
setIfCases(ag, AG, "Confirmation => Mua\nYou're all set => OK");
const ag1 = JSON.parse(JSON.stringify(AG));
setIfCases(ag1, AG, "You're all set => OK");
// bước MỘT trường hợp (tuỳ chọn ghi ở bước) đổi thành nhiều trường hợp: «bấm lại» theo đúng trường hợp cũ, không lan sang trường hợp mới
const A1 = { type: "tap_if", text: "konami.net", tap: "Tiếp tục", timeout: 40, repeat: 8, repeat_gap: 5 };
const a1 = JSON.parse(JSON.stringify(A1));
setIfCases(a1, A1, "konami.net => Tiếp tục\nConfirmation => Buy");
const a2 = JSON.parse(JSON.stringify(A1));
setIfCases(a2, A1, "konami.net => Continue");
out.againKeep = [ag.cases, stepSentence(AG), ag1, a1, a2];
// hình mẫu của bước «nếu thấy…» (nhận dòng tiếng Nhật không đọc được chữ) + «cùng chữ» / «trọn từ» của bước chờ chữ: hiện ra, sửa bước không làm mất
const IM = { type: "tap_if", text: "Log In with Another KONAMI ID", timeout: 3, image: "iVBORw0KGgo=", min: 0.8, x: 696, y: 461, w: 160, h: 38 };
const im = JSON.parse(JSON.stringify(IM));
setIfCases(im, IM, ifCases(IM).map(ifCaseLine).join("\n") + "\nKhác => Đóng");
out.imageKeep = [im, stepSentence(IM), stepSentence({ type: "tap_if", text: "A", image: X }),
                 stepSentence({ type: "wait_text", text: "E-mail address", with: "konami.net", timeout: 10 }), stepSentence({ type: "wait_text", text: "A", with: X, word: true }),
                 stepSentence({ type: "tap_text", text: "Login", timeout: 5, image: "iVBORw0KGgo=", else_key: "enter" }), stepSentence({ type: "tap_text", text: "A", image: X, else_key: X })];
out.reuseApi = [normApi({}).reuse_login, normApi({ reuse_login: true }).reuse_login, normApi({ reuse_login: false }).reuse_login,
                normApi({ reuse_login: "yes" }).reuse_login, normApi(JSON.parse(JSON.stringify(normApi({ reuse_login: true })))).reuse_login];
console.log(JSON.stringify(out));
"""


IF_HARNESS = r"""
const STEPS = __STEPS__;
let TYPED = null;                                        // null = mở hộp rồi bấm Lưu, không sửa gì
const askForm = async (t, m, fields) => Object.assign(Object.fromEntries(fields.map(f => [f.key, f.value])), TYPED);
(async () => {
  const out = { changed: [], seen: 0 };
  CFG = { pool: "", steps: STEPS };
  for (const [phase, list] of Object.entries(STEPS)) for (const s of list) {
    if (s.type !== "tap_if") continue;
    out.seen++;
    const n = await stepPrompt("tap_if", s, list);
    if (Number(n.timeout) !== Number(s.timeout || 0)) out.changed.push([phase, s.timeout, n.timeout]);
    const again = (x) => JSON.stringify([x.repeat, (x.cases || []).map(k => k.repeat)]);          // «bấm lại» của bước / từng trường hợp
    if (again(n) !== again(s)) out.changed.push([phase, "repeat", again(s), again(n)]);
    if (s.repeat === 20) out.sign = (out.sign || 0) + 1;
  }
  const go = async (phase, had, typed) => {
    TYPED = typed == null ? null : { timeout: String(typed) };
    const list = phase ? STEPS[phase] : [];
    return (await stepPrompt("tap_if", { type: "tap_if", text: "A", tap: "B", timeout: had }, list)).timeout;
  };
  out.phases = {};
  for (const p of Object.keys(STEPS)) out.phases[p] = [await go(p, 180), await go(p, 8, 999), await go(p, 8, 45)];
  CFG = null;                                            // kịch bản thường, không phải nhận đơn
  out.plain = [await go("", 180), await go("", 8, 999), await go("", 8, "-5"), await go("", 8, "x")];
  console.log(JSON.stringify(out));
})().catch(e => { console.error(e.stack); process.exit(1); });
"""


def if_timeout_tests(node, src, esc_line):
    """Trần «chờ tối đa» của bước «nếu thấy chữ … thì bấm»: trình sửa kịch bản và bộ chạy (stepexec) phải cùng một số, kẻo mở bước ra rồi lưu là mất số đang ghi."""
    print("== 0. Sửa bước «nếu thấy chữ … thì bấm»: mở rồi lưu không làm mất thời gian chờ ==")
    app = os.path.dirname(HERE)
    py = open(os.path.join(app, "stepexec.py"), encoding="utf-8").read()
    pick = lambda text, pat: [float(x) for x in re.findall(pat, text, re.M)]
    both = [(pick(src, r"^const %s = ([\d.]+);" % n), pick(py, r"^%s = ([\d.]+)" % n)) for n in ("IF_TIMEOUT_MAX", "IF_TIMEOUT_BUY", "IF_REPEAT_MAX")]
    ok(all(len(a) == 1 and a == b for a, b in both), "trần của trình sửa = trần của bộ chạy (giờ chờ thường / giai đoạn mua, số lần bấm lại)", both)
    steps = json.load(open(os.path.join(app, "defaults", "groups.json"), encoding="utf-8"))[0]["scripts"][0]["orders"]["steps"]
    names = [n for n in ("IF_TIMEOUT_MAX", "IF_TIMEOUT_BUY", "API_PHASES", "IF_KEYS", "IF_SCROLL", "IF_REPEAT_MAX")]
    funcs = ("ordersCfg", "orderVars", "ifTimeoutMax", "ifCases", "parseIfCases", "ifKey", "ifThenKey", "ifAt", "ifCaseLine", "keepCaseShots", "setIfCases", "aiAfterField", "setAiAfter", "isOn")
    code = "\n".join(["let CFG = null, GW_POOL = null; const toast = (m) => { throw new Error(m); }; const scriptOrders = () => CFG && { orders: CFG };", esc_line]
                     + [const_source(src, n) for n in names] + [function_source(src, n) for n in funcs] + ["async " + function_source(src, "stepPrompt")])
    r = nodejs.run([node, "-e", code + IF_HARNESS.replace("__STEPS__", json.dumps(steps, ensure_ascii=False))],
                   capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return ok(False, "hộp sửa bước chạy được bằng node", r.stderr[-600:])
    o = json.loads(r.stdout)
    ok(o["seen"] >= 5 and o["changed"] == [] and o.get("sign") == 1,
       "kịch bản mặc định: mở từng bước «nếu thấy…» rồi lưu → thời gian chờ (cả 180 giây chờ game mở) và số lần bấm lại (cả 20 của hộp «konami.net») giữ nguyên", o)
    buy = ("purchase", "after")
    ok(set(buy) <= set(o["phases"]) and all(v == ([120, 120, 45] if p in buy else [180, 300, 45]) for p, v in o["phases"].items()) and o["plain"] == [180, 300, 0, 0],
       "gõ quá trần → 300 giây; chặng «Mua một gói» / «Sau mỗi lần mua» → 120 (đúng trần bộ chạy áp ở đó); kịch bản thường → 300", o)


def main():
    node = shutil.which("node")
    if not node:
        print("BỎ QUA: cần lệnh `node` để chạy mã giao diện.")
        return 0
    src = ui_source()
    esc_line = next(l for l in src.splitlines() if l.startswith("const esc ="))
    parts = [esc_line] + [const_source(src, n) for n in ("SWIPE_DIR", "STEP_LABEL", "STEP_KIND", "API_PHASES", "ORDER_LABEL", "REQUIRED_PHASES", "TEXT_WAIT_NEW", "REGION_DRAG", "IF_KEYS",
                                                         "NEAR_DIR_LABEL", "SCROLL_LABEL", "IF_SCROLL", "IF_REPEAT_MAX")]
    parts += [function_source(src, n) for n in ("monDur", "monClock", "monResult", "monItems", "monLiveLine", "monGroup", "monEventHtml", "monBlocksHtml")]
    parts += [function_source(src, n) for n in ("ifCases", "parseIfCases", "stepText", "stepKind", "isOn", "stepVal", "stepSentence", "normApi", "scriptStepCount", "setScriptMode", "addPicked",
                                                "orderVars", "varChips", "insertAtCursor", "textWaitField", "setTextWait", "imageSrc", "dragRegion",
                                                "ifKey", "ifThenKey", "ifAt", "ifCaseLine", "canRerunHeld", "parseImageMin", "flatPixels",
                                                "cardText", "setCard", "cardFields", "flowLists", "ordersMissing", "adoptedText",
                                                "keepCaseShots", "shotNote", "setIfCases", "scrollNote", "stepSentenceBase", "sheetNote", "moneyNote")]
    stubs = ("let FLOW = { steps: [] }; let PICK_TO = null; let ORDERS = null; let RENDERS = 0; const TOASTS = []; let CFG = null; let GW_POOL = null; let GW = { url: \"\", has_key: false };\n"
             "function scriptOrders() { return ORDERS; }\nfunction ordersCfg() { return CFG; }\nfunction renderSteps() { RENDERS++; }\nfunction toast(m) { TOASTS.push(m); }\n")
    r = nodejs.run([node, "-e", stubs + "\n".join(parts) + HARNESS], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        ok(False, "mã giao diện chạy được bằng node", r.stderr[-600:])
        print("\n❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL))
        return 1
    o = json.loads(r.stdout)

    if_timeout_tests(node, src, esc_line)

    print("== 1. Mỗi bước một câu; chữ lạ luôn được thoát ==")
    s = o["sentences"]
    ok(all("<img" not in v and "onerror=alert(1)>" not in v for v in s.values()), "không câu nào để lọt thẻ HTML do người dùng / thiết bị đưa vào", {k: v for k, v in s.items() if "<img" in v})
    ok(all("&lt;img src=x onerror=alert(1)&gt;" in s[k] for k in ("tap_text", "type", "key", "combo", "launch", "wait_text", "assert_text", "swipe_bad", "hold_text", "strange")),
       "…chữ đó hiện ra đúng nguyên văn (đã thoát) ở mọi loại bước có chữ")
    ok(s["tap"] == "Bấm tại <b>(12, 34)</b>" and s["home"] == "Về màn hình chính" and s["wait"] == "Chờ <b>1.5 giây</b>" and s["swipe_xy"] == "Vuốt từ <b>(1, 2)</b> tới <b>(3, 4)</b>",
       "câu của bước bấm toạ độ / về màn hình chính / chờ / vuốt theo toạ độ", [s["tap"], s["home"], s["wait"], s["swipe_xy"]])
    ok(s["tap_if"] == 'Nếu thấy chữ <b>«Game Center»</b> thì bấm <b>«Hủy»</b> <span class="flow-dim">chờ tối đa 8 giây</span>'
       and "xem một lần" in s["tap_if_x"] and s["tap_if_self"].count("&lt;img") == 2 and "&lt;img" in s["tap_if_x"],
       "bước có điều kiện: «Nếu thấy chữ … thì bấm …» + thời gian chờ; không ghi chỗ bấm thì bấm chính chữ đó; chữ lạ vẫn được thoát", [s["tap_if"], s["tap_if_x"]])
    ok(o["multi"].count("Nếu thấy chữ") == 2 and "<br>" in o["multi"] and "không thấy gì thì bỏ qua" in o["multi"] and "&lt;img" in o["multi"] and "<img" not in o["multi"]
       and o["multiText"] == "“A” → “B”; “C” → “C” (8s)",
       "bước nhiều trường hợp: mỗi trường hợp một dòng, phần tử rác bị bỏ, chữ lạ vẫn được thoát", [o["multi"], o["multiText"]])
    ok(o["parse"] == [{"text": "Game Center", "tap": "Hủy"}, {"text": "mật khẩu|Password", "tap": "Hủy"}, {"text": "Chỉ thấy"}, {"text": "A", "tap": "B"}, {"text": "Đóng"}],
       "gõ mỗi dòng «thấy => bấm»: nhận =>, ->, →; bỏ dòng trống / dòng thiếu chữ cần thấy; bấm chính chữ đó thì không ghi lặp", o["parse"])
    ok(o["parseEmpty"] == [[], [], []] and o["parseMany"] == 12, "không có dòng nào hợp lệ → rỗng; tối đa 12 trường hợp")
    ok("sang trái" in s["swipe_dir"] and "tối đa 30 giây" in s["wait_text"] and "trong 1.2 giây" in s["hold"] and s["type"].startswith("Gõ <b>«"), "vuốt theo hướng, thời gian chờ tối đa, thời gian giữ; chữ gõ nằm trong ngoặc «»")
    ok(o["vars"].count("<code>") == 2 and "<code>{{username}}</code>" in o["vars"] and "<code>{{package.ocr_text}}</code>" in o["vars"] and "{{&lt;b&gt;}}" in o["vars"],
       "{{biến}} hợp lệ thành nhãn riêng; thứ trông giống biến nhưng chứa ký tự lạ thì chỉ là chữ đã thoát", o["vars"])
    ok(o["spaces"] == "Gõ <b>«  »</b>", "chữ gõ toàn khoảng trắng vẫn thấy được (nằm trong ngoặc)", o["spaces"])
    k = o["kinds"]
    ok(k[0] == ["touch", "tabler-pointer"] and k[1][0] == "key" and k[2][0] == "app" and k[3][0] == "wait", "mỗi loại bước thuộc đúng nhóm (chạm / bàn phím / ứng dụng / chờ)", k[:4])
    ok(o["kindIf"][0] == "touch", "bước có điều kiện thuộc nhóm «chạm»", o["kindIf"])
    ok(all(x == ["", "tabler-point"] for x in k[4:]), "loại bước lạ — kể cả «constructor», «__proto__», «toString» — dùng biểu tượng mặc định, không làm hỏng trang", k[4:])

    print("== 2. Đổi cách chạy của kịch bản ==")
    ok(o["toOrders"] == {"mode": "orders", "steps": 0, "login": 2, "sameObjects": True, "phases": 6, "count": 2},
       "sang «nhận đơn»: các bước đang có thành giai đoạn «Đăng nhập» (chính các bước đó, không nhân đôi); đủ 6 giai đoạn", o["toOrders"])
    ok(o["ordersTwice"] == {"login": 2, "steps": 0}, "chọn lại «nhận đơn» lần nữa → không đổi gì")
    ok(o["backOnce"] == {"mode": "once", "steps": 2, "login": 0, "loops": 1, "count": 2}, "về «1 lần» khi chỉ «Đăng nhập» có bước → các bước quay về danh sách thường", o["backOnce"])
    ok(o["backWithOther"] == {"mode": "loop", "steps": 0, "login": 2, "purchase": 1, "loops": 0},
       "về «lặp» khi giai đoạn KHÁC cũng có bước → giữ nguyên cấu hình nhận đơn (không gộp bừa, không mất bước); số vòng về mặc định của «lặp»", o["backWithOther"])
    ok(o["againOrders"] == {"login": 2, "purchase": 1, "steps": 0, "count": 3}, "quay lại «nhận đơn» → mọi giai đoạn còn nguyên", o["againOrders"])
    ok(o["keepExisting"] == {"steps": 1, "login": 0, "nav": 1, "pool": "p"}, "kịch bản đã có sẵn cấu hình nhận đơn → KHÔNG chép đè bước thường lên giai đoạn «Đăng nhập»", o["keepExisting"])
    ok(o["strangeMode"] == "once" and o["loopLoops"] == 0, "cách chạy lạ bị coi là «1 lần»; «lặp» mặc định lặp vô hạn")

    print("== 3. Bấm lên ảnh để thêm bước chạm ==")
    ok(o["afterAnchor"] == ["home", "tap1", "tap2", "wait", "key"], "chèn ngay sau bước đã chọn; bấm tiếp thì nối tiếp theo thứ tự bấm", o["afterAnchor"])
    ok(o["afterDeleteOther"] == ["tap1", "tap2", "tap3", "wait", "key"], "xoá một bước KHÁC ở phía trước → lần bấm kế vẫn vào đúng chỗ (neo theo bước, không theo số thứ tự)", o["afterDeleteOther"])
    ok(o["anchorGone"] == ["tap1", "tap2", "wait", "key", "tap4"], "bước làm mốc bị xoá → thêm vào CUỐI (không đoán vị trí)", o["anchorGone"])
    ok(o["head"] == ["tap5", "tap1"], "mốc «đầu danh sách» → chèn ở vị trí đầu", o["head"])
    ok(o["noTargetPlain"] is True, "kịch bản thường, chưa chọn chỗ → thêm vào cuối")
    ok(o["noTargetOrders"] is True, "kịch bản nhận đơn mà chưa chọn giai đoạn → KHÔNG thêm, nhắc chọn giai đoạn")
    ok(o["intoOtherList"] is True and o["renders"] >= 6, "chèn vào đúng danh sách của giai đoạn đã chọn (không lẫn sang danh sách khác); vẽ lại sau mỗi lần thêm")

    print("== 4. Dữ liệu của đơn chèn được vào bước ==")
    login = ["username", "password"]
    pkg = ["package.ocr_text", "package.price_text", "package.name"]
    ok(o["varsNoOrders"] is None, "kịch bản thường (không nhận đơn) → không có ô «Lấy từ đơn»", o["varsNoOrders"])
    ok(o["varsLogin"] == {"items": [{"name": "username", "label": "Email <b>", "secret": False}, {"name": "password", "label": "password", "secret": True}], "note": ""},
       "giai đoạn «Đăng nhập»: đúng các trường đăng nhập của POOL (tên + nhãn + có phải bí mật); trường sai dạng / tên có ký tự lạ bị bỏ; thiếu nhãn thì dùng tên", o["varsLogin"])
    ok(o["varsNoPool"]["items"] == [] and "Chưa đọc được pool" in o["varsNoPool"]["note"] and o["varsOtherPool"]["items"] == [] and o["varsOtherPool"]["note"]
       and o["varsBadFields"]["items"] == [],
       "chưa đọc được pool (hoặc đang giữ cấu hình của pool KHÁC) → KHÔNG đoán tên trường, nói rõ lý do", [o["varsNoPool"], o["varsOtherPool"]])
    ok("Chọn pool" in o["varsNoPoolChosen"]["note"] and o["varsNoPoolChosen"]["items"] == [], "kịch bản chưa chọn pool → nhắc chọn pool", o["varsNoPoolChosen"])
    ok(o["varsOtp"] == login + ["otp"] and o["varsNav"] == login and o["varsFinish"] == login and o["varsStranger"] == login,
       "mã OTP chỉ có ở giai đoạn «Nhập OTP»; các giai đoạn khác chỉ có trường đăng nhập", [o["varsOtp"], o["varsNav"], o["varsFinish"], o["varsStranger"]])
    ok(o["varsBuy"] == login + pkg and o["varsAfter"] == login + pkg, "thông tin gói đang mua chỉ có ở «Mua một gói» và «Sau mỗi lần mua»", [o["varsBuy"], o["varsAfter"]])
    ok(o["pkgLogin"] is None and o["pkgBuy"] == pkg, "bước «tìm chữ» chỉ được gợi ý chữ của gói (không bao giờ gợi ý tài khoản / mật khẩu), và chỉ ở giai đoạn mua", [o["pkgLogin"], o["pkgBuy"]])
    c = o["chips"]
    ok("<img" not in c and "&lt;img" in c and c.count('class="var-chip"') == 2 and 'data-var="username"' in c and 'data-var="password"' in c
       and c.count("tabler-lock") == 1 and c.count("Lấy từ đơn") == 1,
       "mỗi dữ liệu một ô bấm; nhãn đến từ gateway luôn được thoát; trường bí mật có hình khoá", c)
    ok("<img" not in o["chipsNote"] and "&lt;img" in o["chipsNote"] and "var-chip" not in o["chipsNote"] and "Lấy từ đơn" not in o["chipsNote"],
       "không có dữ liệu nào → chỉ hiện lời nhắn (đã thoát), không có hàng ô trống", o["chipsNote"])
    ok(o["insert"] == ["ab{{username}}cd", [14, 14], True] and o["insertEnd"] == ["ab{{otp}}", [9, 9]],
       "bấm ô → chèn {{tên}} vào chỗ con trỏ (thay phần đang bôi), con trỏ đứng ngay sau; không biết chỗ con trỏ thì chèn ở cuối", [o["insert"], o["insertEnd"]])

    print("== 5. Bước «bấm / giữ vào chữ»: chờ chữ hiện ra ==")
    w = o["waitSentence"]
    ok(w[0] == 'Bấm vào chữ <b>«A»</b> <span class="flow-dim">chờ tối đa 5 giây</span>' and w[1] == w[2] == "Bấm vào chữ <b>«A»</b>" and "<img" not in w[2],
       "câu của bước nói rõ thời gian chờ khi có ghi; không ghi / 0 / giá trị lạ → câu như cũ (không in giá trị lạ ra trang)", w[:3])
    ok("trong 1 giây · chờ chữ tối đa 3 giây" in w[3] and "chờ chữ" not in w[4] and w[5] == "“A” (chờ 5s)" and w[6] == "“A”", "bấm giữ vào chữ và dòng nhật ký cũng nói thời gian chờ", w[3:])
    ok(o["waitField"] == ["5", "0", "7", "0"], "bước MỚI mặc định chờ 5 giây; bước cũ không ghi gì hiện 0 (đang nhìn một lần) — không tự đổi hành vi của bước đã có", o["waitField"])
    ok(o["waitSet"] == [5, None, None, None, None, 60, 2.5], "lưu: 0 / trống / không phải số / âm → bỏ trường (nhìn một lần); quá lớn → 60 giây; số lẻ giữ nguyên", o["waitSet"])

    print("== 6. Bước «bấm vào vùng ảnh» ==")
    g = o["imgSentence"]
    ok(g[0].startswith('Bấm vào hình <img class="flow-thumb" src="data:image/png;base64,iVBOR') and g[0].endswith('<span class="flow-dim">chờ tối đa 5 giây</span>') and "flow-dim" not in g[1] and "<img" in g[1],
       "câu của bước hiện luôn HÌNH cần bấm (và thời gian chờ nếu có)", g[:2])
    ok(all("<img" not in x and "ảnh không đọc được" in x for x in g[2:]) and "onerror" not in "".join(g[2:]).replace("&quot;", ""),
       "ảnh không phải base64 / thiếu ảnh / có ký tự chen vào → KHÔNG đưa vào trang, ghi «ảnh không đọc được»", g[2:])
    ok(o["imgText"] == ["vùng ảnh 90×90 (chờ 5s)", "vùng ảnh ?×?"] and o["imgKind"] == ["touch", "tabler-photo-search"], "dòng nhật ký ghi cỡ vùng ảnh (cỡ lạ → «?»); bước thuộc nhóm «chạm»", [o["imgText"], o["imgKind"]])
    ok(o["imgMin"] == [90, 80, 80, 99, 90, 90, 90, 90, 50, 99, 99],
       "ô «giống tối thiểu (%)»: gõ 0.8 hiểu là 80%; trống / chữ / số âm / 0 → 90 (mặc định, không tụt về mức dễ dãi nhất); kẹp trong 50…99", o["imgMin"])
    ok(o["flat"] == [True, True, False, False, True],
       "vùng «gần như một màu» xét theo TỪNG kênh màu như phía máy: mảng đỏ thuần / xám thuần bị từ chối; hai màu đồng độ sáng hay sáng–tối đều được nhận", o["flat"])
    ok(o["imgSrc"] == [True, "", "", "", "", "", ""], "chỉ chuỗi base64 thuần (không khoảng trắng, không tiền tố, đệm đúng, không quá lớn) mới thành địa chỉ ảnh", o["imgSrc"])
    r = o["region"]
    ok(r[0] == {"x": 1212, "y": 636, "w": 90, "h": 90} and r[1] == r[0], "kéo một khung trên ảnh đang thu nhỏ → đúng vùng theo điểm ảnh của ảnh chụp, kéo xuôi hay ngược đều như nhau", r[:2])
    ok(r[2] is None and "quá nhỏ" in (r[3] or {}).get("error", "") and "quá lớn" in (r[4] or {}).get("error", ""),
       "gần như không kéo → coi là một cú BẤM (toạ độ); khung quá nhỏ / quá lớn → báo, không tạo bước", r[2:5])
    ok(r[5] == {"x": 1200, "y": 660, "w": 134, "h": 90} and r[6] is None and r[7] is None and r[8] is None,
       "kéo ra ngoài ảnh → vùng được cắt gọn trong ảnh; chưa có ảnh / thiếu điểm → không tạo gì", r[5:])

    print("== 9. «Trong cùng ô phải có chữ» + «chưa thấy thì lướt» ==")
    cd = o["card"]
    ok(cd[0] == 'Bấm vào chữ <b>«<code>{{package.ocr_text}}</code>»</b> có <b>«<code>{{package.price_text}}</code>»</b> ngay dưới <span class="flow-dim">chưa thấy thì lướt sang trái (xem phần bên phải)</span> <span class="flow-dim">chờ tối đa 5 giây</span>'
       and "bên phải" in cd[1] and "&lt;img" in cd[1] and "<img" not in cd[1] and "lướt" not in cd[1] and cd[2] == "Bấm vào chữ <b>«A»</b>"
       and cd[3] == "“500” + “CHF 2.30”" and cd[4] == "“500”",
       "câu của bước nói rõ «có … ngay dưới · chưa thấy thì lướt …»; chữ lạ được thoát; hướng lướt lạ không in ra; bước không dùng thì như cũ", cd)
    sc = o["setCard"]
    ok(sc[0] == {"type": "tap_text", "text": "A"} and sc[1] == {"type": "tap_text", "text": "A", "near": "CHF 2.30", "scroll": "left"} and sc[2] == {"type": "tap_text", "text": "A", "near": "B"},
       "lưu: để trống thì bỏ hẳn các tuỳ chọn (bước như cũ); «ngay dưới» là mặc định nên không ghi; giá trị lạ bị bỏ", sc)
    sh = o["sheet"]
    ok(sh[0].startswith('Bấm vào chữ <b>«Purchase»</b> <span class="flow-dim">chỉ bấm khi bảng «App Store» đủ (nút nguyên dòng + đúng giá «{{package.price_text}}») '
                        'và đứng yên — chờ bảng tối đa 90 giây · bấm xong chờ «Sign in with Apple ID|Enter the password for» tối đa 50 giây; bảng vẫn y nguyên sau 8 giây thì '
                        'bấm lại (tối đa 2 lần)</span> <span class="flow-dim">MỐC TIỀN:') and "chờ tối đa" not in sh[0],
       "câu của bước bảng mua: điều kiện bấm + giá + chờ hộp mật khẩu + bấm lại + MỐC TIỀN", sh[0])
    ok("&lt;img src=x onerror=alert(1)&gt;" in sh[1] and "<img" not in sh[1] and "tối đa 2 lần" in sh[1] and "sau 5 giây" in sh[1] and "tối đa 180 giây" in sh[1],
       "chữ lạ trong các trường bảng mua được thoát; số ngoài giới hạn hiện đúng giới hạn tool dùng (bấm lại ≤ 2, không sớm hơn 5 s, chờ bảng ≤ 180 s)", sh[1])
    ok("MỐC TIỀN" not in sh[2] and "bấm lại" not in sh[3] and "chờ «" not in sh[3],
       "`money` phải đúng là true mới là mốc tiền; bước bảng mua không có chữ xác nhận thì không bấm lại", [sh[2], sh[3]])
    ok(all(sh[4].get(k) == v for k, v in {"sheet": "App Store", "price": "{{package.price_text}}", "sheet_wait": 90, "confirm": "Sign in with Apple ID|Enter the password for",
                                           "confirm_wait": 50, "retry": 2, "retry_after": 8, "money": True}.items()) and "timeout" not in sh[4],
       "trình sửa bước «Bấm vào chữ» GIỮ nguyên các trường bảng mua + mốc tiền khi lưu lại (chỉ đổi ô / lướt / thời gian chờ chữ)", sh[4])
    lg = o["legacyDir"]
    ok(lg[0].get("near_dir") == "above" and lg[1] is True and "không còn dùng" in lg[2] and "ngay dưới" not in lg[2],
       "bước còn hướng CŨ («above»): mở ra lưu lại KHÔNG bị đổi lặng lẽ thành «ngay dưới» (đảo nghĩa) — giữ nguyên, câu của bước báo phải chọn lại", lg)

    ok(o["thenParse"][:2] == [{"text": "Require password for", "tap": "Always Require", "then_key": "enter"}, {"text": "A", "tap": "B", "then_key": "esc"}]
       and o["thenParse"][2] == {"text": "C | phím enter"} and o["thenParse"][3] == {"text": "D", "key": "esc"}
       and o["thenParse"][4] == {"text": "E", "tap": "F | phím xyz"} and o["thenParse"][5] == {"text": "G", "at": [5, 6], "then_key": "enter"}
       and o["thenLines"][0] == "Require password for => Always Require | phím enter" and o["thenLines"][5] == "G => @5,6 | phím enter"
       and o["thenSingle"] == ["A => B | phím enter"],
       "gõ «=> bấm chữ | phím enter»: bấm như thường, bấm không ăn thì nhấn phím (then_key); phím lạ / trường hợp «nhấn phím» thì không có; "
       "mở ra sửa hiện lại đúng dòng (cả bước một trường hợp)", (o["thenParse"], o["thenLines"], o["thenSingle"]))
    ok("bấm không ăn thì nhấn phím" in o["thenSentence"][0] and "enter" in o["thenSentence"][0] and "bấm không ăn" not in o["thenSentence"][1],
       "câu mô tả bước ghi rõ «bấm không ăn thì nhấn phím enter»; trường hợp «nhấn phím» thì không", o["thenSentence"])
    ok(o["atParse"] == [{"text": "Sign Players", "at": [667, 571]}, {"text": "A", "at": [12, 34]}, {"text": "B", "tap": "@-1,5"}, {"text": "C", "tap": "@x,y"}]
       and o["atLines"][:2] == ["Sign Players => @667,571", "A => @12,34"],
       "gõ «=> @x,y»: trường hợp BẤM TẠI TOẠ ĐỘ; toạ độ sai dạng thì vẫn là bấm vào chữ như đã gõ; mở ra sửa hiện lại đúng dòng", o["atParse"])
    ok("bấm tại <b>(667, 571)</b>" in o["atSentence"][0] and "bấm tại" not in o["atSentence"][1] and "<img" not in o["atSentence"][1] and o["atSentence"][2] == "“A” → (1, 2) (3s)",
       "câu của bước nói «bấm tại (x, y)»; toạ độ lạ không in ra", o["atSentence"])
    ok(o["ifAt"] == [[1, 2], None, None, None, None, None] and "bấm tại" not in o["atSentence"][3],
       "toạ độ hợp lệ = hai số nguyên không âm (< 10000); toạ độ âm / thừa số / số lẻ → không coi là «bấm tại»", o["ifAt"])
    ok(o["until"][0].endswith('<span class="flow-dim">chờ tối đa 60 giây · xong khi thấy «Shop»</span>') and "<img" not in o["until"][1] and "&lt;img" in o["until"][1],
       "câu của bước có điều kiện nói «xong khi thấy …»; chữ lạ được thoát", o["until"])
    print("== 8. Trang «Theo dõi» ==")
    ok(o["monDur"] == ["0 giây", "6 giây", "1 phút", "1 phút", "2 phút 10 giây", "1 giờ", "1 giờ 3 phút", "0 giây", "0 giây"], "khoảng thời gian viết thành chữ đọc được; số âm / chữ lạ → 0 giây", o["monDur"])
    ok(o["monResult"] == [["Hoàn tất", "ok"], ["Thất bại", "bad"], ["Chờ đối soát", "warn"], ["Bộ chạy lỗi giữa chừng", "bad"], ["Web nạp đã đóng đơn", "mut"], ["Web nạp đã đóng đơn", "mut"]],
       "kết quả của đơn → nhãn + màu; giá trị lạ không được in ra", o["monResult"])
    ok(o["monItems"] == ["1050 Coins ×2, starter ×1, ? ×1", "", ""], "gói của đơn viết thành «tên ×số lượng»", o["monItems"])
    ml = o["monLive"]
    ok(ml[0] is None and ml[1]["head"] == "nhận đơn — Nhóm A · nạp Efootball — đơn T-7" and ml[1]["step"] == "Đăng nhập · bước 5/16 — Bấm vào chữ «Login»" and ml[1]["running"] is True and ml[1]["since"] == 100,
       "máy ĐANG chạy: «nhận đơn — nhóm · kịch bản — đơn …» + «giai đoạn · bước 5/16 — tên bước»", ml[1])
    ok(ml[2]["running"] is False and ml[2]["ok"] is False and ml[2]["step"] == "bước 1 — Tap chữ «Shop»" and ml[2]["msg"] == "không thấy chữ" and ml[3]["step"] == "Mua một gói",
       "máy vừa xong một bước: hiện bước đó kèm kết quả / lý do; chưa có bước nào thì hiện giai đoạn", ml[2:])
    ok(o["monGroup"] == [["r2", True, False, 0], ["r1", True, True, 4], [None, False, False, 1]] and o["monGroupBad"] == [0, 0],
       "lịch sử gom theo TỪNG LƯỢT CHẠY, lượt mới nhất đứng trước; bước lẻ thành một khối riêng; dữ liệu rác bị bỏ", o["monGroup"])
    h = o["monHtml"] + o["monBlocks"] + o["monEmpty"]
    ok("<img" not in h and h.count("&lt;img") >= 6 and "Chờ đối soát" in o["monHtml"] and "Đăng nhập 2/5" in o["monHtml"] and "đang chạy" in o["monBlocks"]
       and "Thao tác lẻ" in o["monBlocks"] and "nhận đơn — G · S" in o["monBlocks"],
       "mọi chữ lấy từ lịch sử (tên bước, lý do, tên gói, lời nhắn) đều được thoát; khối đang chạy có nhãn «đang chạy»", h[:300])
    import re as _re
    ok(_re.fullmatch(r"\d\d:\d\d:\d\d", o["monClock"][0]) and _re.fullmatch(r"\d\d/\d\d \d\d:\d\d:\d\d", o["monClock"][1]), "giờ hiện dạng HH:MM:SS (kèm ngày/tháng ở đầu khối)", o["monClock"])

    print("== 7. «Nhấn phím» trong bước có điều kiện; mở mới app; gõ từng ký tự; «Chạy lại» ==")
    ok(o["keyParse"] == [{"text": "lưu mật khẩu này", "key": "esc"}, {"text": "Game Center", "tap": "Hủy"}, {"text": "x", "key": "enter"}, {"text": "y", "key": "tab"},
                         {"text": "z", "tap": "phím f13"}, {"text": "w", "tap": "phím"}, {"text": "v", "tap": "phím delete"}],
       "gõ «=> phím esc» (hoặc «key», không dấu): thành trường hợp NHẤN PHÍM; phím lạ / thiếu tên phím thì vẫn là «bấm vào chữ» như đã gõ", o["keyParse"])
    ok(o["keyLines"][:4] == ["lưu mật khẩu này => phím esc", "Game Center => Hủy", "x => phím enter", "y => phím tab"], "mở bước ra sửa: mỗi trường hợp hiện lại đúng một dòng như lúc gõ", o["keyLines"])
    ks = o["keySentence"]
    ok(ks[0].startswith("Nếu thấy chữ <b>«lưu mật khẩu này»</b> thì nhấn phím <b>esc</b>") and "nhấn phím <b>esc</b><br>Nếu thấy chữ <b>«B»</b> thì bấm <b>«C»</b>" in ks[1]
       and "<img" not in ks[2] and "nhấn phím" not in ks[2] and ks[3] == "“A” → phím esc (3s)",
       "câu của bước nói «nhấn phím …»; phím lạ trong dữ liệu không được đưa vào trang (coi như bấm chính chữ đó)", ks)
    ok(o["keyCases"] == [[{"text": "A", "key": "esc"}], "esc", "", ""], "bước một trường hợp ghi gọn `text` + `key`; tên phím được chuẩn hoá, phím lạ → rỗng", o["keyCases"])
    ok(o["fresh"] == ['Mở app <b>efootball</b> <span class="flow-dim">tắt hẳn rồi mở mới</span>', "Mở app <b>efootball</b>", "efootball (mở mới)", "efootball"], "câu của «Mở app» nói rõ khi chọn tắt hẳn rồi mở mới", o["fresh"])
    ok("từng ký tự, cách nhau 0.4 giây" in o["gap"][0] and "từng ký tự" not in o["gap"][1] and "từng ký tự" not in o["gap"][2] and "<img" not in o["gap"][2], "câu của «Gõ chữ» nói rõ khi gõ từng ký tự; giá trị lạ không được in ra", o["gap"])
    ok(o["clearType"][0].startswith("Xoá ô rồi gõ ") and o["clearType"][1].startswith("Gõ ") and o["clearType"][2].startswith("Gõ "), "câu của «Gõ chữ» nói rõ khi xoá chữ cũ trong ô trước; clear: \"false\" là TẮT (cùng luật với bên chạy)", o["clearType"])
    ok(o["rerun"] == [True, False, False, False, False, False, False, True, False, False],
       "«Chạy lại» chỉ hiện cho máy đang DỪNG CHỜ KIỂM TRA sau đơn của CHÍNH nhóm + kịch bản nhận đơn đang mở, hoặc máy «chưa rõ» với kịch bản nhận đơn (không phải kịch bản khác, nhóm khác, máy đang chạy, máy không giữ, kịch bản thường)", o["rerun"])

    print("== 10. Kịch bản nhận đơn: bước chỉ nằm trong kịch bản; chép một lần bước đời cũ từ gateway ==")
    phases = ["login", "otp", "nav", "purchase", "after", "finish"]
    ls = o["lists"]
    ok(ls["keys"] == phases and ls["sameArrays"] is True and ls["counts"] == [0, 0, 0, 1, 0, 0]
       and ls["labels"] == ["Đăng nhập", "Nhập OTP", "Vào danh sách gói", "Mua một gói", "Sau mỗi lần mua", "Kết thúc đơn"],
       "sáu giai đoạn theo thứ tự chạy; bước của mỗi giai đoạn là ĐÚNG danh sách ghi trong kịch bản — pool có kèm bước cũng không được mượn", ls)
    ok(ls["required"] == ["login", "purchase", "finish"] and ls["extra"] == ["help", "key", "label", "required", "steps"],
       "giai đoạn bắt buộc: Đăng nhập, Mua một gói, Kết thúc đơn; không còn số «bước của gateway» đi kèm giai đoạn", [ls["required"], ls["extra"]])
    ok(o["listsPlain"] == [["", True]], "kịch bản thường: một danh sách bước duy nhất", o["listsPlain"])
    ok(o["missPool"] == ["pool chưa có luật <b>«Nạp &lt;b&gt;»</b> (thêm ở trang quản trị web nạp → sửa game → tab «Tool nạp tự động»)",
                         "chưa có bước cho giai đoạn <b>«Đăng nhập»</b>", "chưa có bước cho giai đoạn <b>«Kết thúc đơn»</b>"],
       "dòng «còn thiếu»: luật pool chưa có (tên luật được thoát) + MỌI giai đoạn bắt buộc đang trống trong kịch bản, dù pool trên gateway có bước cho giai đoạn đó", o["missPool"])
    ok(o["missNone"] == [], "giai đoạn bắt buộc nào cũng có bước → không còn lời nhắc về giai đoạn", o["missNone"])
    ok(o["missNoPoolCfg"] == ["chưa có bước cho giai đoạn <b>«Đăng nhập»</b>"] and o["missNoGw"] == ["chưa nối web nạp", "chưa có bước cho giai đoạn <b>«Đăng nhập»</b>"],
       "chưa đọc được pool / chưa nối gateway: giai đoạn bắt buộc đang trống vẫn được nhắc (không còn chờ xem gateway có bước hay không)", [o["missNoPoolCfg"], o["missNoGw"]])
    sc_ = o["scrollKeep"]
    ok(sc_[0][0] == {"text": "Purpose of Data Processing for Digital Advertising", "tap": "Consent", "scroll": "up", "scroll_max": 8,
                     "check": "I consent to the display of personalized", "tap_retry": 3}
       and sc_[0][1] == {"text": "Show Ad Rewards", "tap": "Show", "exact": True} and sc_[0][2] == {"text": "Khác", "tap": "Đóng"}
       and sc_[1].get("exact") is True and sc_[1].get("tap") == "Show" and sc_[1].get("timeout") == 5
       and sc_[2] == [{"text": "A", "tap": "B"}, {"text": "C", "key": "esc"}] and "lướt lên trong hộp tìm nút (tối đa 8 lần)" in sc_[3]
       and "tích ô bên trái «I consent to the display of personalized» trước (không ăn thì bấm lại tối đa 3 lần)" in sc_[3],
       "sửa bước «nếu thấy chữ…» rồi lưu: «lướt trong hộp tìm nút» + «tích ô» + «khớp nguyên dòng» của trường hợp cùng chữ được GIỮ; hướng lạ / trường hợp "
       "nhấn phím thì bỏ; câu mô tả ghi rõ", sc_)
    ag_ = o["againKeep"]
    ok(ag_[0] == [{"text": "Confirmation", "tap": "Mua"}, {"text": "You're all set", "tap": "OK", "shot": "store", "repeat": 7, "repeat_gap": 20}]
       and "bấm lại (tối đa 7 lần, cách nhau 20 giây)" in ag_[1] and ag_[1].count("bấm lại") == 1 and ag_[2].get("repeat") == 7 and ag_[2].get("repeat_gap") == 20,
       "sửa trường hợp khác rồi lưu: «bấm lại» riêng (`repeat`, `repeat_gap`) của hộp «You're all set» được GIỮ, không lan sang «Confirmation»; câu mô tả ghi rõ", ag_)
    ok(ag_[3] == {"type": "tap_if", "timeout": 40, "cases": [{"text": "konami.net", "tap": "Tiếp tục", "repeat": 8, "repeat_gap": 5}, {"text": "Confirmation", "tap": "Buy"}]}
       and ag_[4] == {"type": "tap_if", "text": "konami.net", "tap": "Continue", "timeout": 40, "repeat": 8, "repeat_gap": 5},
       "bước một trường hợp đổi thành nhiều: `repeat` + `repeat_gap` đi theo trường hợp cũ, không áp cho trường hợp mới; vẫn một trường hợp thì giữ nguyên", ag_[3:])
    ik = o["imageKeep"]
    ok({k: ik[0].get(k) for k in ("image", "min", "x", "y", "w", "h")} == {"image": "iVBORw0KGgo=", "min": 0.8, "x": 696, "y": 461, "w": 160, "h": 38} and len(ik[0]["cases"]) == 2
       and 'src="data:image/png;base64,iVBORw0KGgo="' in ik[1] and "Hoặc thấy hình" in ik[1] and "Hoặc thấy hình" not in ik[2]
       and "«konami.net»" in ik[3] and "trọn từ" not in ik[3] and "trọn từ" in ik[4] and "Hoặc thấy hình" in ik[5]
       and "nhấn phím enter" in ik[5] and "Hoặc thấy hình" not in ik[6] and "nhấn phím" not in ik[6] and "<img src=x" not in "".join(ik[1:]),
       "bước «nếu thấy…» có HÌNH mẫu: câu mô tả hiện hình, sửa trường hợp vẫn giữ hình; bước chờ chữ nói rõ «cùng» / «trọn từ»; dữ liệu lạ không lọt vào trang", ik)
    sk = o["shotKeep"]
    ok(sk[0][1].get("shot") == "store" and "shot" not in sk[0][0] and sk[1][1].get("shot") == "store" and sk[1][2] == {"text": "Confirmation", "tap": "Buy"}
       and sk[2].get("shot") == "store" and "cases" not in sk[2] and sk[3].get("shot") == "login" and sk[3].get("text") == "To Title Screen"
       and "shot" not in sk[4] and sk[4]["cases"][0].get("shot") == "login" and "shot" not in sk[4]["cases"][1] and all("shot" not in k for k in sk[5]),
       "sửa bước «nếu thấy chữ … thì bấm» rồi lưu: `shot` của trường hợp cùng chữ được GIỮ (thêm / bớt dòng, một ↔ nhiều trường hợp); loại ảnh lạ bị bỏ",
       sk)
    ss = o["shotSentence"]
    ok("chụp ảnh «store»" in ss[0] and ss[0].count("chụp ảnh") == 1 and "chụp ảnh «login»" in ss[1] and "chụp ảnh «game»" in ss[2]
       and "<b>x" not in ss[3] and "chụp ảnh" not in ss[3], "câu mô tả bước ghi «chụp ảnh «…» cho đơn»; loại ảnh lạ không in ra", ss)
    ok(o["reuseApi"] == [None, True, False, None, True], "tuỳ chọn «dùng lại phiên» (reuse_login) của kịch bản: chỉ true / false, giữ qua nạp → lưu → nạp",
       o["reuseApi"])
    ok(o["copiedFlag"] == [False, True, False, False, True],
       "dấu «đã chép bước đời cũ» (gw_steps_copied): mặc định chưa; chỉ đúng `true` mới tính; giữ nguyên qua nạp → lưu → nạp", o["copiedFlag"])
    at = o["adoptText"]
    ok(at[0] == "Đã chép 5 bước cũ từ web nạp vào kịch bản (Sau mỗi lần mua: 1, Kết thúc đơn: 4) — từ giờ sửa bước ở đây"
       and at[1] == "Đã chép 12 bước cũ từ web nạp vào kịch bản (Đăng nhập: 7, Vào danh sách gói: 3, Kết thúc đơn: 2) — từ giờ sửa bước ở đây" and at[2:] == ["", "", ""],
       "lời báo sau khi chép: tổng số bước + từng giai đoạn theo thứ tự chạy; giai đoạn lạ / số lạ bị bỏ; không chép bước nào → không báo", at)

    print("== 11. MỘT bảng loại bước: giao diện, ảnh mẫu, lời mô tả cho AI đều khớp bộ chạy (stepexec.STEP_TYPES) ==")
    import inspect
    sys.path.insert(0, os.path.dirname(HERE))
    import jobflow, stepexec, screencheck, store
    app_dir = os.path.dirname(HERE)
    js = ui_source()
    html = open(os.path.join(app_dir, "web", "index.html"), encoding="utf-8").read()
    body_of = lambda name: const_source(js, name).split("=", 1)[1]
    arr = lambda name: json.loads(body_of(name).strip().rstrip(";"))
    types = set(stepexec.STEP_TYPES)
    label_keys, kind_keys = set(re.findall(r"([a-z_]+): \"", body_of("STEP_LABEL"))), set(re.findall(r"([a-z_]+): \[", body_of("STEP_KIND")))
    palette = set(re.findall(r'data-add="([a-z_]+)"', html)) - {"pick"}            # «pick» = bấm lên ảnh để thêm bước tap
    ok(len(stepexec.STEP_TYPES) == len(types) == 15 and label_keys == types and kind_keys == types and palette | {"tap"} == types,
       "mọi loại bước của bộ chạy đều có nhãn + biểu tượng + nút trong bảng chọn của trình sửa; giao diện không có loại nào bộ chạy không biết",
       {"thiếu nhãn": sorted(types - label_keys), "nhãn lạ": sorted(label_keys - types), "thiếu nút": sorted(types - palette - {"tap"}), "nút lạ": sorted(palette - types)})
    import glob
    from test_ui_controls import page_scripts
    on_disk = {os.path.basename(f) for f in glob.glob(os.path.join(app_dir, "web", "*.js"))} - {"_mock.js"}
    ok(set(page_scripts()) == on_disk and len(page_scripts()) == len(set(page_scripts())),
       "mọi tệp .js của giao diện đều được trang nạp (đúng một lần) — không tệp nào nằm đó mà không chạy", sorted(on_disk ^ set(page_scripts())))
    test_html = open(os.path.join(app_dir, "web", "_test.html"), encoding="utf-8").read()
    ok(set(re.findall(r'data-add="([a-z_]+)"', test_html)) == palette | {"pick"}, "trang thử (_test.html) có đúng bảng chọn hành động của trang thật")

    # Mỗi loại trong bảng phải có NHÁNH THẬT trong bộ chạy. Gọi bộ chạy với một máy «chạm vào là nổ»: vào đúng nhánh thì hoặc chạm máy (Touched),
    # hoặc xong, hoặc báo lỗi cấu hình KHÁC «loại bước lạ». Ngược lại, bộ chạy không được có nhánh cho loại nằm ngoài bảng.
    class Touched(Exception):
        pass

    class Boom:
        def __getattr__(self, name):
            raise Touched(name)
    minimal = {"tap": {"x": 1, "y": 1}, "tap_text": {"text": "a"}, "tap_image": {"image": "x"}, "tap_if": {"text": "a", "tap": "b"}, "type": {"text": "a"},
               "key": {"name": "enter"}, "combo": {"keys": "gui h"}, "home": {}, "launch": {"app": "a"}, "wait": {"seconds": 0}, "wait_text": {"text": "a"},
               "assert_text": {"text": "a"}, "swipe": {"dir": "left"}, "hold": {"x": 1, "y": 1}, "hold_text": {"text": "a"}}

    def enters(step):                # → "" nếu bộ chạy có nhánh cho bước này, không thì lời lỗi «loại bước lạ»
        try:
            stepexec._exec_step(Boom(), step, {})
        except stepexec.ConfigError as e:
            return str(e) if "loại bước lạ" in str(e) else ""
        except Exception:
            pass
        return ""
    real_sleep, stepexec._sleep = stepexec._sleep, (lambda *a, **k: None)
    try:
        lost = [t for t in stepexec.STEP_TYPES if enters(dict(minimal[t], type=t))]
        unknown = enters({"type": "loai_la"})
        run_src = inspect.getsource(stepexec._exec_step)
        branches = set(re.findall(r'"([a-z_]+)"', " ".join(re.findall(r"^    if t (?:==|in) ([^\n]*?):", run_src, re.M))))
        ok(sorted(minimal) == sorted(stepexec.STEP_TYPES) and lost == [] and branches == types and "loại bước lạ" in unknown,
           "bộ chạy có nhánh THẬT cho đủ các loại trong bảng và không có nhánh nào ngoài bảng; loại lạ → báo lỗi cấu hình (không lặng lẽ bỏ qua)",
           {"mất nhánh": lost, "nhánh ngoài bảng": sorted(branches - types), "thiếu trong bộ chạy": sorted(types - branches)})

        # bước bấm / giữ theo toạ độ mà THIẾU toạ độ → lỗi cấu hình trước khi chạm máy (không bao giờ bấm bừa vào 0,0)
        def refuses(step):
            try:
                stepexec._exec_step(Boom(), step, {})
            except stepexec.ConfigError as e:
                return "toạ độ" in str(e)
            except Exception:
                return False
            return False
        ok(all(refuses(st) for st in ({"type": "tap"}, {"type": "tap", "text": "Mua"}, {"type": "tap", "x": "a", "y": 1}, {"type": "hold", "seconds": 1}, {"type": "hold", "x": 5})),
           "bước «bấm / bấm giữ theo toạ độ» thiếu x, y (hoặc không phải số) → lỗi cấu hình, KHÔNG chạm vào máy")
        sec = stepexec._seconds
        bad_sec = None
        try:
            sec({"seconds": "abc"}, "seconds", 1.0, "Chờ")
        except stepexec.ConfigError as e:
            bad_sec = str(e)
        ok(sec({"seconds": 0}, "seconds", 1.0, "x") == 0.0 and sec({}, "seconds", 1.0, "x") == 1.0 and sec({"seconds": ""}, "seconds", 2.5, "x") == 2.5
           and sec({"seconds": "1.5"}, "seconds", 1.0, "x") == 1.5 and bad_sec and "số giây" in bad_sec,
           "số giây ghi 0 là 0 (không bị coi là «không ghi»); không ghi → mặc định; không phải số → lỗi cấu hình")
    finally:
        stepexec._sleep = real_sleep
    ok(arr("SCREEN_TYPES") == list(screencheck.CHECK_TYPES) and set(screencheck.CHECK_TYPES) <= types and set(stepexec.INPUT_TYPES) <= types,
       "loại bước có ảnh mẫu trong giao diện = screencheck.CHECK_TYPES; các bảng con (bước chạm máy, bước có ảnh mẫu) nằm trong bảng gốc", arr("SCREEN_TYPES"))
    js_phases = re.findall(r'\["([a-z]+)",', body_of("API_PHASES"))
    ok(js_phases == list(jobflow.PHASES) == list(store.API_PHASES) and arr("REQUIRED_PHASES") == list(jobflow.REQUIRED_PHASES)
       and set(re.findall(r"([a-z]+):", body_of("ORDER_LABEL"))) == set(jobflow.PHASES),
       "sáu giai đoạn của đơn + ba giai đoạn bắt buộc: giao diện, kho lưu và bộ chạy cùng một danh sách, cùng thứ tự", (js_phases, arr("REQUIRED_PHASES")))
    ok(set(arr("IF_KEYS")) <= set(stepexec.KEYS), "phím chọn được ở bước có điều kiện đều là phím bộ chạy nhận", arr("IF_KEYS"))

    # «chờ thấy chữ» không ghi thời gian: MỘT con số — trình sửa hiện / điền sẵn bao nhiêu thì bộ chạy chờ đúng bấy nhiêu
    in_text = re.findall(r'case "wait_text":[^\n]*s\.timeout \|\| (\d+)', js)
    in_form = re.findall(r'label: "Chờ tối đa \(giây\)", value: String\(c\.timeout \?\? (\d+)\)', js)
    in_save = re.findall(r"s\.text = r\.text; s\.timeout = parseFloat\(r\.timeout\) \|\| (\d+)", js)
    import types as types_mod

    class Blank:                     # màn hình không bao giờ có chữ cần chờ
        class e:
            screenshot = staticmethod(lambda: None)
            read_text = staticmethod(lambda img=None: "")
    clock = {"t": 0.0}

    def tick():
        clock["t"] += 4.0
        return clock["t"]
    real_time, real_sleep2, real_park = stepexec.time, stepexec._sleep, stepexec.park
    stepexec.time, stepexec._sleep, stepexec.park = types_mod.SimpleNamespace(time=tick, sleep=lambda s: None), (lambda *a, **k: None), (lambda nav: None)
    try:
        dflt = stepexec._exec_step(Blank(), {"type": "wait_text", "text": "zzz"}, {})
        zero = stepexec._exec_step(Blank(), {"type": "wait_text", "text": "zzz", "timeout": 0}, {})
    finally:
        stepexec.time, stepexec._sleep, stepexec.park = real_time, real_sleep2, real_park
    want = str(stepexec.WAIT_TEXT_TIMEOUT)
    ok(len(in_text) == 2 and len(in_form) == 1 and len(in_save) == 1 and set(in_text + in_form + in_save) == {want}
       and dflt[0] is False and ("chờ %ss không thấy" % want) in dflt[1] and zero[0] is False and "chờ 0s không thấy" in zero[1],
       "bước «chờ thấy chữ» không ghi thời gian: câu của bước, ô điền sẵn, giá trị ghi khi để trống và thời gian bộ chạy THẬT SỰ chờ là cùng một con số; ghi 0 = nhìn một lần",
       (in_text, in_form, in_save, dflt, zero))
    ctl = open(os.path.join(app_dir, "control.py"), encoding="utf-8").read()
    desc = ctl[ctl.index('Tool("run_steps"'):ctl.index('Tool(', ctl.index('Tool("run_steps"') + 10)]
    undocumented = [t for t in stepexec.STEP_TYPES if not re.search(r"(?<![a-z_])%s%s" % (t, r"(?![a-z_])" if t == "home" else r" \{"), desc)]
    ok(undocumented == [], "lời mô tả công cụ run_steps cho AI nêu đủ mọi loại bước kèm tham số của nó (dạng «tên {…}»)", undocumented)

    print("== 12. Menu 5 mục + thanh thẻ con: mọi trang đều tới được, đúng mục, đúng thẻ ==")
    html = open(os.path.join(app_dir, "web", "index.html"), encoding="utf-8").read()
    navs = [{"view": m.group(1), "views": m.group(2).split(), "label": m.group(3).replace("&amp;", "&")}
            for m in re.finditer(r'<a class="menu-link app-nav" data-view="([a-z]+)" data-views="([a-z ]+)"[^>]*>.*?<div>([^<]+)</div>', html, re.S)]
    subs = [{"page": m.group(1), "view": m.group(2), "label": m.group(3).strip().replace("&amp;", "&")}
            for m in re.finditer(r'<button type="button" class="seg-btn app-sub" data-page="([a-z]+)" data-view="([a-z]+)">([^<]+)', html)]
    sections = re.findall(r'<section class="view( active)?" id="view-([a-z]+)">', html)
    views = [v for _, v in sections]
    owned = [v for n in navs for v in n["views"]]
    raw = lambda cls: len(re.findall(r"""class=(["'])(?:(?!\1).)*?(?<![\w-])%s(?![\w-])(?:(?!\1).)*?\1""" % cls, html))   # đếm THÔ theo tên lớp, bất kể thứ tự lớp / kiểu nháy / cách viết thẻ
    ok([n["label"] for n in navs] == ["Theo dõi", "Máy & board", "Nhóm & Kịch bản", "Ví & Apple", "Cài đặt"] and raw("app-nav") == 5,
       "menu trái có đúng 5 mục (không mục nào viết khác kiểu mà phép thử bỏ sót)", ([n["label"] for n in navs], raw("app-nav")))
    ok(len(re.findall(r'\bid="view-', html)) == len(views) == raw("view") and raw("app-sub") == len(subs),
       "mọi khối trang (id «view-…») và mọi thẻ con trong trang đều được phép thử nhìn thấy — không khối nào viết khác kiểu nằm ngoài menu",
       (len(re.findall(r'\bid="view-', html)), len(views), raw("view"), raw("app-sub"), len(subs)))
    ok(sorted(owned) == sorted(views) and len(owned) == len(set(owned)) and all(n["view"] == n["views"][0] for n in navs),
       "mỗi trang (view) thuộc ĐÚNG một mục menu — không trang nào mồ côi, không trang nào ở hai mục; trang mở khi bấm mục là trang đầu của mục",
       {"mồ côi": sorted(set(views) - set(owned)), "lạ": sorted(set(owned) - set(views))})
    want_subs = [(n["view"], v) for n in navs if len(n["views"]) > 1 for v in n["views"]]
    ok([(x["page"], x["view"]) for x in subs] == want_subs and all(x["label"] for x in subs) and html.count('id="subnav"') == 1,
       "mục có nhiều trang thì có đủ thẻ con theo đúng thứ tự; mục một trang không có thẻ con", ([(x["page"], x["view"]) for x in subs], want_subs))
    active = [v for a, v in sections if a]
    active_item = re.search(r'<li class="menu-item active">\s*<a class="menu-link app-nav" data-view="([a-z]+)"', html)
    ok(active == ["monitor"] and active_item and active_item.group(1) == "monitor" and html.count('<li class="menu-item active">') == 1
       and 'id="page-title">Theo dõi<' in html, "lúc mở app: trang «Theo dõi» đang hiện, mục menu của nó được tô, tiêu đề khớp", active)
    ids = ["nav-mon-count", "nav-dev-count", "nav-flow-count", "nav-esp-count", "nav-alerts-state", "nav-ai-state", "nav-sys-missing", "nav-sys-tab", "page-title", "subnav"]
    ok(all(html.count('id="%s"' % i) == 1 for i in ids), "các huy hiệu / tiêu đề mà mã JS cập nhật đều có mặt đúng một lần", [i for i in ids if html.count('id="%s"' % i) != 1])
    ok(test_html.replace('<script src="_mock.js"></script>\n', "", 1) == html, "trang thử (_test.html) = trang thật + đúng một thẻ nạp API giả")
    init_src = function_source(js, "init")
    ok('showView("monitor")' in init_src and '$$(".app-sub").forEach(b => b.onclick = () => showView(b.dataset.view))' in init_src
       and '$$(".app-nav").forEach(b => b.onclick = () => showView(b.dataset.view))' in init_src and re.search(r'showView\("monitor"\);[^\n]*\n\s*loadOverview\(\);', init_src) and "loadDevices()" in init_src
       and init_src.index("loadDevices()") < init_src.index('showView("monitor")'),
       "lúc khởi động: nối cú bấm cho mục menu + thẻ con, nạp danh sách máy rồi mở «Theo dõi», và kiểm hệ thống ngay (huy hiệu «thiếu N»)")

    scan_max = re.search(r"const SCAN_MAX_MS = (\d+);", js)
    ok('$("#btn-mon-refresh").onclick = () => { MON.sig = null; pollMonitor(); };' in init_src and len(re.findall(r"\bSCANNING\s*=[^=]", js)) == 2
       and "SCANNING = !!on;" in function_source(js, "setScanning") and "setScanning(true);" in init_src and scan_max and 20000 <= int(scan_max.group(1)) <= 120000,
       "nút «Tải lại» của trang Theo dõi ép nạp lại lịch sử đang xem; cờ «đang quét» chỉ đổi qua setScanning (kể cả lúc khởi động) — có đồng hồ canh 20–120 giây",
       re.findall(r"\bSCANNING\s*=[^=][^\n]{0,40}", js))

    mock_src = open(os.path.join(app_dir, "web", "_mock.js"), encoding="utf-8").read()
    api_used = set(re.findall(r'API\(\)\.([A-Za-z_0-9]+)\(', js))
    api_fake = set(re.findall(r'(?:^|[\s,{])([A-Za-z_0-9]+)\s*:\s*(?:async\s*)?\(', mock_src))
    ok(len(api_used) > 50 and not (api_used - api_fake) and {"history_live", "history_machine", "history_orders", "history_order", "sys_overview"} <= api_used,
       "mọi lệnh API mà giao diện gọi đều có trong API giả của trang thử (trang mở đầu «Theo dõi» không gọi vào chỗ trống)", sorted(api_used - api_fake))

    # hành vi: chạy hàm showView THẬT trên các phần tử dựng từ đúng đánh dấu của trang
    loaders = ["loadOverview", "loadGroups", "loadGateway", "loadRunLog", "startStatusPoll", "stopStatusPoll", "startMonitor", "stopMonitor", "espScan",
               "loadAI", "loadAlerts", "loadWallets", "backToList"]
    harness = """
const NAVS = %s, SUBS = %s, VIEWS = %s;
const el = (extra) => { const e = Object.assign({ hidden: false, on: false, dataset: {} }, extra); e.classList = { toggle: (c, v) => { if (c === "active") e.on = !!v; } }; return e; };
const navs = NAVS.map(n => { const item = el({}); const a = el({ dataset: { view: n.view, views: n.views.join(" ") }, label: n.label });
  a.closest = () => item; a.querySelector = (sel) => ({ textContent: sel === "div" ? n.label : "SAI-PHAN-TU" }); a.item = item; return a; });
const subs = SUBS.map(x => el({ dataset: { page: x.page, view: x.view }, label: x.label }));
const views = VIEWS.map(v => el({ id: "view-" + v }));
const bar = el({ hidden: true }), title = { textContent: "" };
const $ = (sel) => sel === "#subnav" ? bar : sel === ".view.active" ? (views.find(v => v.on) || null) : null;
const $$ = (sel) => sel === ".app-nav" ? navs : sel === ".app-sub" ? subs : sel === ".view" ? views : [];
const document = { getElementById: (i) => i === "page-title" ? title : null };
let GROUP_PAGE = "list", ESP_SCANNED = true; const called = [];
%s
%s
const out = {};
for (const v of VIEWS) { called.length = 0; showView(v);
  out[v] = { menu: navs.filter(a => a.item.on).map(a => a.label), shown: views.filter(x => x.on).map(x => x.id), bar: !bar.hidden,
             tabs: subs.filter(x => !x.hidden).map(x => x.label), tabOn: subs.filter(x => x.on && !x.hidden).map(x => x.dataset.view), title: title.textContent, called: called.slice() }; }
process.stdout.write(JSON.stringify(out));
""" % (json.dumps(navs, ensure_ascii=False), json.dumps(subs, ensure_ascii=False), json.dumps(views),
       "\n".join("const %s = (...a) => { called.push(%s); return Promise.resolve(); };" % (n, json.dumps(n)) for n in loaders), "let VIEW_SEQ = 0;\n" + function_source(js, "showView"))
    node = shutil.which("node")
    if node:
        r = nodejs.run([node, "-e", harness], capture_output=True, text=True, timeout=30)
        got = json.loads(r.stdout) if r.returncode == 0 and r.stdout else {}
        bad = []
        for n in navs:
            mine = [x for x in subs if x["page"] == n["view"]]
            for v in n["views"]:
                g = got.get(v) or {}
                want = {"menu": [n["label"]], "shown": ["view-" + v], "bar": len(mine) > 1, "tabs": [x["label"] for x in mine] if len(mine) > 1 else [],
                        "tabOn": [v] if len(mine) > 1 else [], "title": n["label"]}
                if any(g.get(k) != w for k, w in want.items()):
                    bad.append((v, {k: g.get(k) for k in want}, want))
        ok(len(got) == len(views) and bad == [], "showView(mọi trang): đúng MỘT trang hiện, mục menu chứa nó được tô, tiêu đề = tên mục, thanh thẻ chỉ hiện ở mục nhiều trang với đúng thẻ đang chọn",
           (r.stderr[-300:] if r.returncode else bad[:2]))
        ok(got.get("monitor", {}).get("called", [None])[-1:] != [None] and "startMonitor" in got["monitor"]["called"] and "stopMonitor" in got["devices"]["called"]
           and "loadOverview" in got["overview"]["called"] and "loadAlerts" in got["alerts"]["called"] and "loadAI" in got["ai"]["called"] and "loadWallets" in got["wallets"]["called"]
           and "loadGateway" in got.get("gateway", {}).get("called", []) and got["gateway"].get("title") == got["alerts"].get("title"),
           "mở trang nào thì nạp dữ liệu của trang đó (kể cả khi vào qua thẻ con); rời «Theo dõi» thì dừng theo dõi", {k: v.get("called") for k, v in got.items()})
        # huy hiệu «thiếu N», trang «Theo dõi» lúc chưa có máy, nạp danh sách máy một lần, «Nạp lại» — chạy các hàm THẬT
        stubs = ["renderIOS", "renderDevices", "renderDevicePicker", "updateCounts", "toast", "pollMonitor", "espScan", "renderOverview", "loadAI", "loadMissingBoards"]
        real = [function_source(js, f) for f in ("sysBadge", "renderMonLive", "startMonitor", "refreshMonitor", "refreshCurrentView")]
        real += [function_source(js, "loadOverview"), "async " + function_source(js, "loadDevices"), "let DEV_SEQ = 0, DEV_GOT = 0, IOS_GOT = 0;",
                 holds_source(js, "const SCAN_MAX_MS = 45000, busy = () => {};")]
        h2 = """
const els = {};
const $ = (sel) => (els[sel] = els[sel] || { hidden: true, textContent: "", innerHTML: "", value: "", dataset: {} });
const $$ = () => [];
const esc = (s) => String(s);
let DEVICES = [], DEVICES_READY = false, DEVICES_LOADING = false, DEVICES_ERROR = "", IOS = [], IOS_LOADING = false, GROUP = null, RUN_STATUS = {}, SCANNING = false, PROBING = false;
const MON = { timer: 1, live: {}, now: 0, machine: "", sig: "" };
const calls = [], n = (name) => calls.filter(c => c === name).length;
let failList = false, OVR = null, OV_LAST = null, OV_BUSY = null, OV_NEXT = null;
const monLiveLine = () => null, monName = (x) => x;
const loginHoldHtml = () => "", bindLoginHold = () => {}, document = { activeElement: null };     // (ô «Tiếp tục từ bước…» của đơn treo — run.js)
const API = () => ({ list_devices: async () => { calls.push("list_devices"); await null; if (failList) throw new Error("mat ket noi"); return []; },
                     ios_list: async () => [], sys_overview: async () => { calls.push("sys_overview"); return OVR; } });
const tick = () => new Promise(r => setTimeout(r, 5));
%s
%s
(async () => {
  const out = {}, badge = () => [els["#nav-sys-missing"].hidden, els["#nav-sys-missing"].textContent, els["#nav-sys-tab"].hidden, els["#nav-sys-tab"].textContent];
  // 1) huy hiệu «thiếu N»
  sysBadge({ ok: true, system: { python_ok: true }, packages: [{ ok: true }, { ok: false }, { ok: false }, { ok: false, optional: true }] }); out.miss2 = badge();
  sysBadge({ ok: true, system: { python_ok: false }, packages: [{ ok: true }] }); out.oldPython = badge();
  sysBadge({ ok: true, system: { python_ok: true }, packages: [{ ok: true }, { ok: false, optional: true }], tools: [{ ok: false, optional: true }, { ok: null }, { ok: true }] }); out.allOk = badge();
  sysBadge({ ok: true, system: { python_ok: true }, packages: [{ ok: true }], tools: [{ ok: false }, { ok: false, optional: true }] }); out.reqTool = badge();
  OVR = { ok: true, system: { python_ok: true }, packages: [{ ok: false }] }; await loadOverview(); out.viaLoad = [badge()[1], badge()[3], n("renderOverview")];
  // 2) trang «Theo dõi» khi chưa có máy nào để hiện
  renderMonLive(); out.beforeLoad = els["#mon-live"].innerHTML;
  DEVICES_READY = true; SCANNING = true; renderMonLive(); out.scanning = els["#mon-live"].innerHTML;
  SCANNING = false; renderMonLive(); out.none = els["#mon-live"].innerHTML;
  els["#mon-live"].innerHTML = "GIU-NGUYEN"; renderMonLive(); out.noRedraw = els["#mon-live"].innerHTML;      // trạng thái không đổi → không vẽ lại
  DEVICES = [{ name: "A", board_online: true }]; renderMonLive(); out.rows = [els["#mon-live"].innerHTML.includes("mon-live-row"), els["#mon-live"].dataset.empty];
  DEVICES = []; renderMonLive(); out.emptyAgain = els["#mon-live"].innerHTML;                                  // có máy rồi lại hết máy → phải vẽ lại dòng «Chưa có máy nào»
  DEVICES_ERROR = "mat ket noi"; renderMonLive(); out.failed = els["#mon-live"].innerHTML;
  DEVICES_ERROR = ""; DEVICES_READY = false;
  // 3) lúc khởi động: init gọi loadDevices() rồi mở «Theo dõi» (startMonitor) — danh sách máy chỉ được nạp MỘT lần
  const p = loadDevices(); startMonitor(); await p; await tick();
  out.boot = [n("list_devices"), DEVICES_READY, DEVICES_LOADING];
  startMonitor(); await tick(); out.reopen = n("list_devices");
  DEVICES_READY = false; startMonitor(); await tick(); out.cold = [n("list_devices"), DEVICES_READY];
  failList = true; await loadDevices(); out.err = [DEVICES_ERROR, DEVICES_READY, DEVICES_LOADING];
  failList = false; await loadDevices(); out.errCleared = DEVICES_ERROR;
  // 4) đang ở «Theo dõi»: tự đọc lại = quét board như trước giờ (quét xong mới nạp lại danh sách máy), không đụng lịch sử đang xem;
  //    bấm «Nạp lại» = quét + nạp lại lịch sử; đang quét dở thì không quét chồng
  els[".view.active"] = { id: "view-monitor" };
  calls.length = 0; MON.sig = "x"; refreshCurrentView(false); await tick(); out.auto = [n("espScan"), n("list_devices"), n("pollMonitor"), MON.sig];
  calls.length = 0; MON.sig = "x"; refreshCurrentView(true); await tick(); out.manual = [n("espScan"), n("pollMonitor"), MON.sig];
  calls.length = 0; SCANNING = true; refreshCurrentView(false); await tick(); out.autoWhileScan = calls.length;
  calls.length = 0; MON.sig = "x"; refreshCurrentView(true); await tick(); out.manualWhileScan = [n("espScan"), n("pollMonitor"), MON.sig];
  calls.length = 0; els[".view.active"] = { id: "view-wallets" }; refreshCurrentView(false); await tick(); out.otherPageWhileScan = calls.length;
  els[".view.active"] = { id: "view-monitor" }; SCANNING = false;
  // rào chung của «đọc lại»: đang dò máy thì thôi hẳn; đang mở hộp thoại thì chỉ lượt TỰ đọc lại bị bỏ
  calls.length = 0; PROBING = true; refreshCurrentView(true); refreshCurrentView(false); await tick(); out.probing = [calls.filter(c => c !== "toast").length, n("toast")]; PROBING = false;      // (bấm tay bị chặn thì có báo, tự đọc lại thì thôi)
  calls.length = 0; els["#modal"] = { hidden: false }; refreshCurrentView(false); await tick(); out.modalAuto = calls.length;
  refreshCurrentView(true); await tick(); out.modalManual = n("espScan"); els["#modal"] = { hidden: true };
  process.stdout.write(JSON.stringify(out));
})();
""" % ("\n".join("const %s = (...a) => { calls.push(%s); };" % (f, json.dumps(f)) for f in stubs), "\n".join(real))
        r2 = nodejs.run([node, "-e", h2], capture_output=True, text=True, timeout=30)
        g2 = json.loads(r2.stdout) if r2.returncode == 0 and r2.stdout else {}
        why = g2 or r2.stderr[-400:]
        ok(g2.get("miss2") == [False, "thiếu 2", False, "thiếu 2"] and g2.get("oldPython") == [False, "thiếu 1", False, "thiếu 1"] and g2.get("allOk") == [True, "", True, ""]
           and g2.get("reqTool") == [False, "thiếu 1", False, "thiếu 1"],
           "huy hiệu «thiếu N» ở mục Cài đặt + thẻ Hệ thống: đếm thư viện + công cụ BẮT BUỘC còn thiếu (và Python quá cũ); thứ tuỳ chọn / chưa kết luận được không tính; đủ cả thì ẩn", why)
        ok(g2.get("viaLoad") == ["thiếu 1", "thiếu 1", 1] and "function loadOverview(" in js and "async function loadDevices(" in js,
           "kiểm hệ thống (loadOverview) xong là huy hiệu được cập nhật — không cần mở trang Hệ thống", why)
        ok(all("Đang tìm máy" in (g2.get(k) or "") and "Chưa có máy nào" not in (g2.get(k) or "") for k in ("beforeLoad", "scanning"))
           and "Chưa có máy nào" in (g2.get("none") or "") and "Không tải được" in (g2.get("failed") or "") and "mat ket noi" in (g2.get("failed") or "")
           and "Chưa có máy nào" not in (g2.get("failed") or ""),
           "trang «Theo dõi»: chưa nạp xong danh sách máy / còn đang quét board thì «Đang tìm máy…»; xong cả hai mà không có máy mới nói «Chưa có máy nào»; nạp lỗi thì nói lỗi", why)
        ok(g2.get("boot") == [1, True, False] and g2.get("reopen") == 1 and g2.get("cold") == [2, True]
           and g2.get("err") == ["Error: mat ket noi", True, False] and g2.get("errCleared") == "",
           "danh sách máy: lúc khởi động chỉ nạp MỘT lần (mở «Theo dõi» không nạp chồng), mở lại trang không nạp lại, chưa ai nạp thì trang tự nạp; nạp lỗi thì ghi lại lỗi", why)
        ok(g2.get("noRedraw") == "GIU-NGUYEN" and g2.get("rows") == [True, ""] and "Chưa có máy nào" in (g2.get("emptyAgain") or "") and "mon-live-row" not in (g2.get("emptyAgain") or "x"),
           "trang «Theo dõi»: dòng trạng thái chỉ vẽ lại khi trạng thái đổi (vòng quay không giật 2 giây một lần); có máy rồi lại hết máy thì không để lại dòng máy cũ", why)
        ok(g2.get("auto") == [1, 0, 0, "x"] and g2.get("manual") == [1, 1, None] and g2.get("autoWhileScan") == 0 and g2.get("manualWhileScan") == [0, 1, None],
           "đang ở «Theo dõi»: tự đọc lại vẫn quét board như trước (không đụng lịch sử đang xem); bấm «Nạp lại» = quét board + nạp lại lịch sử; đang quét dở thì không quét chồng", why)
        ok(g2.get("probing") == [0, 1] and g2.get("modalAuto") == 0 and g2.get("modalManual") == 1 and g2.get("otherPageWhileScan") == 0,
           "đọc lại: đang dò máy thì bỏ qua hẳn; đang mở hộp thoại thì chỉ lượt TỰ đọc lại bị bỏ (bấm tay vẫn chạy); đang quét board thì lượt tự đọc lại ở trang nào cũng bị bỏ", why)

        # cờ «đang quét board» từ đầu đến cuối — espScan / __scanDone / setScanning / loadDevices / pollMonitor THẬT, đồng hồ canh rút ngắn còn 120 ms
        stubs4 = ["renderIOS", "renderDevices", "renderDevicePicker", "updateCounts", "toast", "renderESP", "updateEspSummary", "busy", "loadOverview", "loadAI", "loadMissingBoards",
                  "loadMonMachine", "loadMonOrders"]
        real4 = [function_source(js, f) for f in ("setScanning", "renderMonLive", "refreshMonitor", "refreshCurrentView")]
        real4 += ["async " + function_source(js, f) for f in ("espScan", "loadDevices", "pollMonitor")]
        real4 += ["let DEV_SEQ = 0, DEV_GOT = 0, IOS_GOT = 0, ESP_SEQ = 0, ESP_GOT = 0;", holds_source(js)]
        real4 += ["let DATA_TURN = 0;", function_source(js, "takeData"), function_source(js, "dataAge")] + [re.search(r"^const %s = .*$" % c, js, re.M).group(0) for c in ("RUN_DATA", "DATA_OLD_MS", "askData", "monAge")]
        real4.append(re.search(r"window\.__scanDone = function \(\) \{.*?\n\};", js, re.S).group(0))
        h4 = """
const els = {};
const $ = (sel) => (els[sel] = els[sel] || { hidden: true, textContent: "", innerHTML: "", value: "", dataset: {} });
const $$ = () => [];
const esc = (s) => String(s);
const window = {};
let DEVICES = [], DEVICES_READY = false, DEVICES_LOADING = false, DEVICES_ERROR = "", IOS = [], IOS_LOADING = false, GROUP = null, RUN_STATUS = {}, PROBING = false;
let ESP = [], ESP_SCANNED = false, SCANNING = false, SCAN_WATCH = null; const SCAN_MAX_MS = 120;
const MON = { timer: 1, live: {}, now: 0, machine: "", sig: "", tab: "machine", turn: 0 };
const calls = [], n = (name) => calls.filter(c => c === name).length;
let failScan = false, failLive = false, failList = false;
const API = () => ({
  esp_scan: async () => { calls.push("esp_scan"); if (failScan) throw new Error("hong cong"); return []; },
  list_devices: async () => { calls.push("list_devices"); if (failList) throw new Error("mat ket noi"); return []; },
  ios_list: async () => [],
  history_live: async () => { if (failLive) throw new Error("mat ket noi"); return { ok: true, now: 1, live: {} }; },
  run_status: async () => ({}),
});
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const text = () => els["#mon-live"].innerHTML.replace(/<[^>]+>/g, "").replace("&nbsp;", "").trim();
const monLiveLine = () => null, monName = (x) => x;
%s
%s
(async () => {
  const out = {};
  els[".view.active"] = { id: "view-monitor" };
  // A) lượt quét bình thường: đang quét → «Đang tìm máy…»; backend báo xong → cờ hạ, danh sách máy được nạp lại, trang nói «Chưa có máy nào»
  await loadDevices(); calls.length = 0;
  const p = espScan(); out.flagDuring = SCANNING; await p; await pollMonitor(); out.during = text();
  window.__scanDone(); await sleep(5); await pollMonitor();
  out.afterDone = [SCANNING, SCAN_WATCH === null, n("list_devices"), text()];
  // B) MẤT tín hiệu «quét xong»: lúc đó bấm «Nạp lại» không quét chồng; quá hạn thì cờ tự hạ + danh sách máy được nạp lại → bấm «Nạp lại» lại quét được
  calls.length = 0; await espScan(); refreshCurrentView(true); refreshCurrentView(false); await sleep(5);
  out.lost = [SCANNING, n("esp_scan"), n("list_devices")];
  await sleep(SCAN_MAX_MS + 40); await pollMonitor();
  out.recovered = [SCANNING, n("esp_scan"), n("list_devices"), text()];
  refreshCurrentView(true); await sleep(5); out.rescan = [n("esp_scan"), SCANNING];
  window.__scanDone(); await sleep(5);
  // C) lệnh quét báo lỗi → cờ hạ ngay, không còn đồng hồ canh treo
  failScan = true; await espScan(); out.scanErr = [SCANNING, SCAN_WATCH === null]; failScan = false;
  // D) backend báo xong đúng hạn thì đồng hồ canh không «báo xong» thêm lần nữa
  calls.length = 0; await espScan(); window.__scanDone(); await sleep(SCAN_MAX_MS + 40); out.noDouble = n("list_devices");
  // F) quét xong rồi quét lượt MỚI: hẹn giờ canh của lượt cũ phải bị HUỶ — tới hạn cũ không được «báo xong» giữa lượt mới
  await espScan(); window.__scanDone(); await sleep(SCAN_MAX_MS * 0.6); calls.length = 0; await espScan(); await sleep(SCAN_MAX_MS * 0.6);
  out.staleWatch = [SCANNING, n("list_devices")]; window.__scanDone(); await sleep(5);
  // E) mọi lệnh hỏi đều lỗi (máy chủ dừng / phiên web hết hạn): trang vẫn vẽ — nói lỗi, không đứng ở «Đang tải…»
  failLive = true; failList = true; els["#mon-live"].innerHTML = "Đang tải…"; els["#mon-live"].dataset.empty = "";
  await loadDevices(); await pollMonitor(); out.allFail = text();
  process.stdout.write(JSON.stringify(out)); process.exit(0);
})();
""" % ("\n".join("const %s = (...a) => { calls.push(%s); };" % (f, json.dumps(f)) for f in stubs4), "\n".join(real4))
        r4 = nodejs.run([node, "-e", h4], capture_output=True, text=True, timeout=30)
        g4 = json.loads(r4.stdout) if r4.returncode == 0 and r4.stdout else {}
        why4 = g4 or r4.stderr[-400:]
        ok(g4.get("flagDuring") is True and g4.get("during") == "Đang tìm máy…" and g4.get("afterDone") == [False, True, 1, "Chưa có máy nào."],
           "quét board thật từ đầu đến cuối: đang quét thì «Đang tìm máy…»; backend báo xong (__scanDone) → cờ hạ, danh sách máy được nạp lại, trang nói «Chưa có máy nào»", why4)
        ok(g4.get("lost") == [True, 1, 0] and g4.get("recovered") == [False, 1, 1, "Chưa có máy nào."] and g4.get("rescan") == [2, True],
           "MẤT tín hiệu «quét xong»: không quét chồng lúc cờ còn bật; quá hạn thì cờ tự hạ + nạp lại danh sách máy (trang không đứng mãi ở «Đang tìm máy…»), bấm «Nạp lại» lại quét được", why4)
        ok(g4.get("scanErr") == [False, True] and g4.get("noDouble") == 1 and g4.get("staleWatch") == [True, 0],
           "lệnh quét báo lỗi → cờ hạ ngay, không còn đồng hồ canh; backend báo xong đúng hạn thì đồng hồ canh không báo thêm lần nữa — kể cả giữa lượt quét kế tiếp", why4)
        ok("Không tải được danh sách máy" in (g4.get("allFail") or "") and "mat ket noi" in (g4.get("allFail") or ""),
           "mọi lệnh hỏi đều lỗi (máy chủ dừng / phiên web hết hạn): trang «Theo dõi» vẫn vẽ và nói lỗi — không đứng ở «Đang tải…»", why4)

        # API giả của trang thử: cùng DẠNG với bản thật — dựng dữ liệu thật bằng app/history.py rồi so từng khoá
        mock_path = os.path.join(app_dir, "web", "_mock.js")
        h3 = """
globalThis.window = { dispatchEvent() {}, addEventListener() {} };
require(%s);
const api = window.pywebview.api;
(async () => {
  const out = { ov: await api.sys_overview(), liveIdle: await api.history_live(), runIdle: await api.run_status() };
  await api.group_run("g2", null, "don"); await api.machine_run("g1", "iPhoneFarm-01", "k1", 0);
  out.liveBusy = await api.history_live(); out.runBusy = await api.run_status();
  out.machine = await api.history_machine("iPhoneFarm-01", 300, null); out.orders = await api.history_orders(200); out.order = await api.history_order("7");
  await api.stop_all(true); out.liveStopped = await api.history_live(); out.runStopped = await api.run_status();
  process.stdout.write(JSON.stringify(out)); process.exit(0);
})();
""" % json.dumps(mock_path)
        r3 = nodejs.run([node, "-e", h3], capture_output=True, text=True, timeout=30)
        m = json.loads(r3.stdout) if r3.returncode == 0 and r3.stdout else {}
        import tempfile
        if app_dir not in sys.path:
            sys.path.insert(0, app_dir)
        import history, sysinfo
        with tempfile.TemporaryDirectory() as td:
            H = history.History(td)
            tr = H.tracker("M")
            tr.run_begin("nhận đơn", "G", "S", "api")
            tr.order_begin({"id": 7, "ref": "R", "items": [{"code": "c", "name": "n", "qty": 1}]})
            tr.phase("Đăng nhập", 2)
            tr.step_begin("a", "tap_text"); tr.step_end(True)
            tr.step_begin("b", "tap_text"); real_busy = H.live()["M"]; tr.step_end(False, "lỗi")
            tr.order_end("done", "")
            tr.run_end("xong")
            lone = H.tracker("N"); lone.step_begin("c", "tap"); lone.step_end(True); real_idle = H.live()["N"]
            real_ev = {}
            for e in H.machine("M") + H.machine("N"):
                real_ev.setdefault(e["ev"], set()).update(e)
            real_row, real_order = set(H.orders()[0]), H.order(7)
        real_oev = {}
        for e in real_order["events"]:
            real_oev.setdefault(e["ev"], set()).update(e)
        exact = ("run_end", "order_begin", "order_end")          # dòng có dạng cố định: API giả phải mang ĐÚNG bộ khoá
        bad = []
        for where, evs, realk in (("máy", (m.get("machine") or {}).get("events") or [], real_ev), ("đơn", (m.get("order") or {}).get("events") or [], real_oev)):
            for e in evs:
                want = realk.get(e.get("ev"), set())
                if not set(e) <= want or (e.get("ev") in exact and set(e) != want):
                    bad.append((where, e.get("ev"), sorted(set(e) ^ want)))
        mock_rows = ((m.get("orders") or {}).get("orders") or []) + ((m.get("order") or {}).get("runs") or [])
        ok(m and not bad and len((m.get("machine") or {}).get("events") or []) >= 4 and {e["ev"] for e in m["order"]["events"]} >= {"order_begin", "step", "order_end"}
           and len(mock_rows) == 2 and all(set(r) == real_row for r in mock_rows) and set(m["order"]) == set(real_order) | {"ok"},
           "API giả: lịch sử theo máy / theo đơn mang đúng các khoá mà history.py ghi ra (không bịa khoá — vd «dur» ở dòng đơn, «ok» ở run_end)",
           bad or (r3.stderr[-300:] if not m else [sorted(set(r) ^ real_row) for r in mock_rows]))
        real_live = set(real_busy) | set(real_idle)
        live_bad = []
        for when in ("liveIdle", "liveBusy", "liveStopped"):
            run = m.get(when.replace("live", "run")) or {}
            for name, v in ((m.get(when) or {}).get("live") or {}).items():
                if not set(v) <= real_live or ("step" in v and set(v["step"]) != set(real_busy["step"])) or ("order" in v and set(v["order"]) != set(real_busy["order"])) \
                        or ("last" in v and set(v["last"]) != set(real_idle["last"])) or ("step" in v) != bool((run.get(name) or {}).get("running")):
                    live_bad.append((when, name, sorted(v)))
        gui_src = open(os.path.join(app_dir, "gui.py"), encoding="utf-8").read()
        wrap = {f: set(re.findall(r'"(\w+)":', re.search(r'def %s\(self.*?return (\{[^\n]*\})' % f, gui_src, re.S).group(1))) for f in ("history_live", "history_machine", "history_orders")}
        ok(m and not live_bad and len(m["liveBusy"]["live"]) >= 2 and sum(1 for v in (m.get("runBusy") or {}).values() if v.get("running")) >= 2
           and not any(v.get("running") for v in (m.get("runStopped") or {}).values()) and {"step", "order"} <= set().union(*[set(v) for v in m["liveBusy"]["live"].values()])
           and any("last" in v for v in m["liveIdle"]["live"].values())
           and set(m["liveBusy"]) == wrap["history_live"] and set(m["machine"]) == wrap["history_machine"] and set(m["orders"]) == wrap["history_orders"],
           "API giả: «đang làm» cùng dạng với history.live() và khớp run_status (máy đang chạy mới có bước đang chạy); vỏ kết quả khớp gui.Api.history_*",
           live_bad or (r3.stderr[-300:] if not m else wrap))
        real_pk = sysinfo.check_packages()
        mock_pk = (m.get("ov") or {}).get("packages") or []
        ok(all(isinstance(p.get("optional"), bool) for p in real_pk) and {p["name"] for p in real_pk if p["optional"]} == set(sysinfo.OPTIONAL_PACKAGES) == {"pytesseract"}
           and mock_pk and all(set(p) <= set(real_pk[0]) for p in mock_pk) and {p["name"] for p in mock_pk if p.get("optional")} == set(sysinfo.OPTIONAL_PACKAGES),
           "kiểm hệ thống: mỗi thư viện có cờ «optional» (chỉ pytesseract là tuỳ chọn — mọi gói khác thiếu là tính vào huy hiệu); API giả đánh dấu giống bản thật",
           [(p["name"], p.get("optional")) for p in real_pk])
    else:
        print("  (máy không có node: bỏ qua các phép thử chạy mã giao diện thật — showView, huy hiệu «thiếu N», trang Theo dõi, API giả)")

    print("== 13. iPhone cắm USB: nút «Bật Dev» chỉ làm HIỆN mục Developer Mode — bật thì tự bấm trên máy ==")
    gui_src = open(os.path.join(app_dir, "gui.py"), encoding="utf-8").read()
    iosdev_src = open(os.path.join(app_dir, "iosdev.py"), encoding="utf-8").read()
    mock_src = open(os.path.join(app_dir, "web", "_mock.js"), encoding="utf-8").read()
    ok("ios_enable_devmode" not in js and "ios_enable_devmode" not in gui_src and "ios_enable_devmode" not in mock_src and "enable-developer-mode" not in iosdev_src
       and js.count('data-iosact="devmode"') == 1 and 'data-act="devmode"' not in js and js.count('data-act="reveal"') == 1,
       "không còn lệnh bật Developer Mode từ xa (giao diện, backend, API giả); hàng iPhone vẫn có nút «Bật Dev», hộp «Kiểm tra iPhone» chỉ còn nút «Hiện mục»")
    if app_dir not in sys.path:
        sys.path.insert(0, app_dir)
    import iosdev
    seen, real_run = [], iosdev._run
    try:
        iosdev._run = lambda args, timeout=30: (seen.append(list(args)) or (0, "", ""))
        r_ok = iosdev.reveal_dev_mode("UDID-X")
        iosdev._run = lambda args, timeout=30: (1, "", "thiết bị đang khoá")
        r_bad = iosdev.reveal_dev_mode("UDID-X")
    finally:
        iosdev._run = real_run
    ok(seen == [["amfi", "reveal-developer-mode", "--udid", "UDID-X"]] and r_ok["ok"] is True and "Cài đặt" in r_ok["log"]
       and r_bad == {"ok": False, "log": "thiết bị đang khoá"} and not hasattr(iosdev, "enable_dev_mode"),
       "backend: lệnh duy nhất gửi tới iPhone là «amfi reveal-developer-mode»; lỗi thì trả đúng lời của công cụ", (seen, r_ok, r_bad))
    node = shutil.which("node")
    if node:
        howto = re.search(r'const DEVMODE_HOWTO = "[^;]*;', js).group(0)
        h5 = """
const calls = [], toasts = [], confirms = [];
let reply = { ok: true }, READY_UDID = "UDID-Y", READY_NAME = "";
const API = () => new Proxy({}, { get: (_, name) => async (...a) => { calls.push([name, ...a]); return reply; } });
const toast = (msg, kind, ms) => toasts.push([msg, kind || "", ms === undefined ? null : ms]);
const confirmBox = async (m) => { confirms.push(m); return true; };      // trả LỜI HỨA như hộp thật: chỗ gọi thiếu `await` thì lộ ra
const busy = () => {}, openReadiness = () => {}, assignBoard = () => {}, recheckBle = () => {}, checkReady = () => {};
%s
%s
%s
(async () => {
  const out = { howto: DEVMODE_HOWTO };
  await iosRowAction("devmode", { dataset: { u: "UDID-X" } });
  out.row = { calls: calls.slice(), confirms: confirms.length, toasts: toasts.slice() };
  calls.length = 0; toasts.length = 0; reply = { ok: false, log: "thiết bị đang khoá" };
  await iosRowAction("devmode", { dataset: { u: "UDID-X" } }); out.rowFail = { calls: calls.slice(), toasts: toasts.slice() };
  calls.length = 0; toasts.length = 0; reply = { ok: true };
  await readyAction("reveal", {}); out.dlg = { calls: calls.slice(), confirms: confirms.length, toasts: toasts.slice() };
  calls.length = 0; toasts.length = 0;
  await readyAction("devmode", {}); out.dlgOld = calls.length + toasts.length;
  await iosRowAction("devmode", { dataset: {} }); out.noUdid = [calls.length, toasts.slice(-1)[0]];
  process.stdout.write(JSON.stringify(out)); process.exit(0);
})();
""" % (howto + "\n" + holds_source(js, "const SCAN_MAX_MS = 45000;"), "async " + function_source(js, "iosRowAction"), "async " + function_source(js, "readyAction"))
        r5 = nodejs.run([node, "-e", h5], capture_output=True, text=True, timeout=30)
        g5 = json.loads(r5.stdout) if r5.returncode == 0 and r5.stdout else {}
        why5 = g5 or r5.stderr[-400:]
        how = g5.get("howto") or ""
        row, dlg = g5.get("row") or {}, g5.get("dlg") or {}
        ok(all(w in how for w in ("Cài đặt", "Quyền riêng tư & Bảo mật", "Developer Mode", "Tự bật trên máy", "bấm «Khởi động lại»", "mật mã",
                                  "Chưa thấy mục đó: tắt hẳn app Cài đặt rồi mở lại")) and "tắt hẳn app Cài đặt rồi mở lại" in js.split("readyRow(r.dev_mode", 1)[1][:400],
           "câu hướng dẫn nói rõ: mục nằm ở đâu, tự bật trên máy, phải bấm «Khởi động lại» rồi nhập mật mã, và chưa thấy mục thì tắt hẳn app Cài đặt rồi mở lại (cả ở hộp «Kiểm tra iPhone»)", how)
        ok(row.get("calls") == [["ios_reveal_devmode", "UDID-X"]] and row.get("confirms") == 0 and row.get("toasts") == [["Xong", "ok", None], [how, "", 15000]],
           "bấm «Bật Dev» ở hàng iPhone: chỉ gọi lệnh HIỆN mục (không hỏi «sẽ khởi động lại»), rồi hiện hướng dẫn tự bật — ở lại 15 giây", why5)
        ok((g5.get("rowFail") or {}).get("calls") == [["ios_reveal_devmode", "UDID-X"]] and (g5.get("rowFail") or {}).get("toasts") == [["Lỗi: thiết bị đang khoá", "bad", None]]
           and g5.get("noUdid") == [0, ["iPhone này chưa đọc được UDID", "warn", None]],
           "lệnh hiện mục lỗi thì báo đúng lỗi (không báo «Xong»); iPhone chưa đọc được UDID thì không gọi gì", why5)
        ok(dlg.get("calls") == [["ios_reveal_devmode", "UDID-Y"]] and dlg.get("confirms") == 0 and len(dlg.get("toasts") or []) == 2
           and dlg["toasts"][1][0].startswith(how) and "Kiểm tra lại" in dlg["toasts"][1][0] and dlg["toasts"][1][2] == 15000 and g5.get("dlgOld") == 0,
           "hộp «Kiểm tra iPhone»: «Hiện mục» gọi đúng lệnh đó + hướng dẫn; hành động «bật» đời cũ không còn làm gì", why5)
        # dòng Bluetooth của hộp «Kiểm tra iPhone» khi iPhone CHƯA gán board (gặp thật: board «Bluetooth nối» mà hộp báo ✕ «chưa nối»)
        h6 = """
const els = {}, calls = [];
const $ = (sel) => (els[sel] = els[sel] || { innerHTML: "", textContent: "", hidden: true });
const $$ = () => [];
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
let DEVICES = [], READY_UDID = "UDID-Z", READY_NAME = "iPhone Z", READY_BOARD = "", READY_BLE = null;
const toast = () => {}, busy = () => {}, recheckBle = () => {}, confirmBox = async () => true, API = () => ({});
const checkReady = () => { calls.push(["checkReady", READY_BOARD, READY_BLE]); };
const assignBoard = async (udid, name) => { calls.push(["assign", udid, name]); DEVICES[0].udid = udid; };
%s
%s
%s
const R = { ready: true, trusted: true, dev_mode: true, ddi: true };
const ble = (html) => html.slice(html.indexOf("Bluetooth (board ESP32"));
const icoOf = (html) => { const pre = html.split("Bluetooth (board ESP32")[0]; return (pre.slice(pre.lastIndexOf("ready-ico")).match(/ready-ico ([a-z]*)">(.)/) || []).slice(1); };
const look = (html) => { const b = ble(html); return { ico: icoOf(html),
  assign: b.includes('data-act="assign"'), recheck: b.includes('data-act="blerecheck"'), badge: (html.match(/Điều khiển \\(Bluetooth\\): ([^<]*)</) || [])[1] || "",
  repair: b.includes("ghép lại board"), named: b.includes("<b>iPhoneFarm-06</b>") }; };
(async () => {
  const out = {};
  DEVICES = [{ name: "iPhoneFarm-06", ble: true, udid: "" }, { name: "B2", ble: false, udid: "" }];
  renderReady(R); out.unassigned = look(els["#ready-body"].innerHTML);
  DEVICES = [{ name: "B1", ble: true, udid: "" }, { name: "B2", ble: true, udid: "" }];
  renderReady(R); out.twoFree = ble(els["#ready-body"].innerHTML).includes("chưa gán: B1, B2");
  READY_BOARD = "B1"; READY_BLE = true; renderReady(R); out.on = look(els["#ready-body"].innerHTML);
  READY_BLE = false; renderReady(R); out.off = look(els["#ready-body"].innerHTML);
  READY_BLE = null; renderReady(R); out.unknown = look(els["#ready-body"].innerHTML);
  READY_BOARD = ""; READY_BLE = null; DEVICES = [{ name: "iPhoneFarm-06", ble: true, udid: "" }];
  await readyAction("assign", {}); out.calls = calls;
  process.stdout.write(JSON.stringify(out)); process.exit(0);
})();
""" % (function_source(js, "readyRow"), function_source(js, "renderReady"), "async " + function_source(js, "readyAction"))
        r6 = nodejs.run([node, "-e", h6], capture_output=True, text=True, timeout=30)
        g6 = json.loads(r6.stdout) if r6.returncode == 0 and r6.stdout else {}
        ok(g6.get("unassigned") == {"ico": ["", "–"], "assign": True, "recheck": False, "badge": "chưa gán board", "repair": False, "named": True}
           and g6.get("twoFree") is True
           and g6.get("on") == {"ico": ["ok", "✓"], "assign": False, "recheck": False, "badge": "đã nối", "repair": False, "named": False}
           and g6.get("off") == {"ico": ["bad", "✕"], "assign": False, "recheck": True, "badge": "chưa nối", "repair": True, "named": False}
           and g6.get("unknown") == {"ico": ["", "–"], "assign": False, "recheck": True, "badge": "?", "repair": False, "named": False}
           and g6.get("calls") == [["assign", "UDID-Z", "iPhone Z"], ["checkReady", "iPhoneFarm-06", True]],
           "hộp «Kiểm tra iPhone», dòng Bluetooth: iPhone CHƯA gán board → «–» + «chưa gán board» + nút «Gán board» (gợi ý đúng board đang nối "
           "Bluetooth mà chưa gán iPhone nào), KHÔNG báo «chưa nối» / bảo ghép lại; gán xong kiểm lại với board vừa gán · đã gán: nối ✓ · rớt ✕ "
           "+ ghép lại + «Dò lại» · chưa biết → «–» + «Dò lại»", g6 or r6.stderr[-400:])
    else:
        print("  (máy không có node: bỏ qua phép thử chạy mã thật của nút «Bật Dev»)")

    print("== 14. Thông báo nổi: nút × để đóng, lỗi ở lại tới khi đóng; lỗi của công cụ iPhone nói rõ phải làm gì ==")
    raw_err = ("2026-11-29 10:31:59 My-Mac.local pymobiledevice3.__main__[15499] ERROR Developer Mode is disabled. You can try to enable it using: "
               "pymobiledevice3 amfi enable-developer-mode\n"
               "2026-11-29 10:31:59 My-Mac.local pymobiledevice3.__main__[15499] INFO Run again with -v for the full traceback (include it when reporting an issue)")
    said = iosdev.explain(raw_err)
    ok(said.startswith("iPhone chưa bật Developer Mode.") and "«Bật Dev»" in said.split("\n")[0] and "«Hiện mục»" in said.split("\n")[0] and said.count("\n") == 1
       and said.split("\n")[1] == "Công cụ báo: Developer Mode is disabled."
       and not any(junk in said for junk in ("2026-11-29", "My-Mac", "[15499]", "ERROR", "Run again with -v", "enable-developer-mode")),
       "lỗi «Developer Mode is disabled»: dòng đầu nói bằng tiếng Việt phải làm gì (gọi đúng tên nút ở cả hai chỗ), dòng dưới là câu đầu của công cụ — "
       "không còn ngày giờ / tên máy / mã tiến trình / gợi ý chạy lệnh mà app không dùng", said)
    cases = {"Device is password protected. Please unlock and retry.": "Mở khoá máy", "Waiting for the user to answer the Trust dialog on the device.": "«Tin cậy»",
             "The user refused to trust this computer.": "Không tin cậy", "Device is not paired.": "«Ghép nối»", "Device is not connected.": "Cắm lại cáp",
             "hết thời gian chờ": "không trả lời kịp"}
    wrong = {k: iosdev.explain(k) for k, v in cases.items()
             if v not in iosdev.explain(k).split("\n")[0] or ("Công cụ báo: " + k.split(". ")[0].rstrip(".")) not in iosdev.explain(k).split("\n")[1]}
    trace = "Traceback (most recent call last):\n" + "\n".join("  File x.py, line %d, in f" % i for i in range(120)) + "\nValueError: câu báo nằm ở cuối"
    long_said = iosdev.explain(trace)
    ok(not wrong and iosdev.explain("lỗi lạ chưa ai gặp") == "lỗi lạ chưa ai gặp" and iosdev.explain("") == ""
       and iosdev.plain("  2026-01-02 03:04:05 host name co dau cach app.mod[7] WARNING chỉ còn câu này  ") == "chỉ còn câu này"
       and len(trace) > 2000 and len(long_said) == iosdev.MAX_RAW + 1 and long_said.startswith("…") and long_said.endswith("ValueError: câu báo nằm ở cuối"),
       "các lỗi hay gặp khác (máy khoá, chưa tin cậy, từ chối tin cậy, chưa ghép nối, rút cáp, quá giờ) cũng được nói rõ; lỗi lạ giữ nguyên văn — quá dài thì giữ phần cuối (nơi có câu báo)",
       wrong or long_said[:80])
    real_run = iosdev._run
    try:
        iosdev._run = lambda args, timeout=30: (1, "", raw_err)
        m_bad, p_bad = iosdev.mount_ddi("U"), iosdev.pair("U")
        iosdev._run = lambda args, timeout=30: (1, "", "2026-11-29 10:31:59 My-Mac.local x.y[1] ERROR The image is already mounted.")
        m_already = iosdev.mount_ddi("U")
        iosdev._run = lambda args, timeout=30: (0, "", "")
        m_ok, p_ok = iosdev.mount_ddi("U"), iosdev.pair("U")
        iosdev._run = lambda args, timeout=30: (1, "", "")
        p_silent = iosdev.pair("U")
        iosdev._run = lambda args, timeout=30: (124, "", "hết thời gian chờ")
        p_timeout, m_timeout = iosdev.pair("U"), iosdev.mount_ddi("U")
    finally:
        iosdev._run = real_run
    ok(m_bad == {"ok": False, "log": said} and p_bad == {"ok": False, "log": said} and m_already == {"ok": True, "log": "The image is already mounted."}
       and m_ok == {"ok": True, "log": "Đã mount DDI."} and p_ok["ok"] is True and p_ok["log"] and p_silent["ok"] is False and p_silent["log"].startswith("Không rõ lỗi")
       and p_timeout["ok"] is False and "bấm «Tin cậy»" in p_timeout["log"].split("\n")[0] and "Developer Disk Image" not in p_timeout["log"]
       and "Developer Disk Image" in m_timeout["log"],
       "Mount / Ghép nối trả lời báo đã làm rõ; «đã mount sẵn» vẫn tính là xong; công cụ lỗi mà không nói gì thì báo «Không rõ lỗi»; "
       "ghép nối quá giờ → nói đúng việc phải làm (bấm «Tin cậy» trên iPhone), không nói chuyện tải Developer Disk Image",
       (m_bad, m_already, p_silent, p_timeout))
    css = open(os.path.join(app_dir, "web", "style.css"), encoding="utf-8").read()
    ok(re.search(r"\.app-toast \.toast-msg \{[^}]*white-space: pre-line[^}]*max-height:[^;}]+;\s*overflow-y: auto", css) and re.search(r"\.app-toast \.toast-x \{[^}]*cursor: pointer", css)
       and re.search(r"\.app-toast \{[^}]*align-items: flex-start", css) and re.search(r"\.app-toast \.toast-sub \{[^}]*display: block", css)
       and re.search(r"#toasts \{[^}]*align-items: flex-end", css),
       "kiểu dáng: câu báo giữ xuống dòng và tự cuộn khi quá dài (khung không cao quá màn hình, × luôn bấm được), biểu tượng + × nằm trên cùng, dòng phụ nằm riêng, canh theo mép phải")
    if node:
        h6 = """
const timers = [];
const fakeSet = (fn, ms) => { const t = { fn, ms, on: true }; timers.push(t); return t; }, fakeClear = (t) => { if (t) t.on = false; };
const run = (pred) => timers.filter(t => t.on && pred(t)).forEach(t => { t.on = false; t.fn(); });
const mk = () => { const cls = new Set(); const e = { dataset: {}, attrs: {}, _html: "", parent: null,
  classList: { add: (c) => cls.add(c), contains: (c) => cls.has(c) }, setAttribute: (k, v) => { e.attrs[k] = v; },
  querySelector: (s) => s === ".toast-x" ? e.x : null, remove: () => { const i = box.children.indexOf(e); if (i >= 0) box.children.splice(i, 1); } };
  Object.defineProperty(e, "className", { set: (v) => { cls.clear(); String(v).split(" ").filter(Boolean).forEach(c => cls.add(c)); }, get: () => [...cls].join(" ") });
  Object.defineProperty(e, "innerHTML", { set: (v) => { e._html = v; e.x = /class="toast-x"/.test(v) ? { onclick: null } : null; }, get: () => e._html });
  return e; };
const box = { children: [], appendChild: (e) => { box.children.push(e); } };
const toast = new Function("setTimeout", "clearTimeout", "$", "document", "esc", %s + "; return toast;")(
  fakeSet, fakeClear, (s) => s === "#toasts" ? box : null, { createElement: mk }, (s) => String(s).replace(/</g, "&lt;"));
const live = () => box.children.filter(e => !e.classList.contains("out")).map(e => e.dataset.key);
const waits = () => timers.filter(t => t.on && t.ms !== 260).map(t => t.ms);
const out = {};
const a = toast("Đã lưu", "ok");
out.ok = { html: a.innerHTML, role: a.attrs.role, waits: waits(), hasX: !!(a.x && a.x.onclick) };
run(t => t.ms === 3200); out.okGone = [live().length, box.children.length]; run(t => t.ms === 260); out.okRemoved = box.children.length;
const b = toast("Lỗi: dòng 1\\ndòng <2>", "bad");
out.bad = { html: b.innerHTML, role: b.attrs.role, waits: waits(), cls: b.className };
toast("Lỗi: dòng 1\\ndòng <2>", "bad"); out.dup = [live().length, waits()];
b.onmouseenter(); out.hoverIn = waits(); b.onmouseleave(); out.hoverOut = waits();
b.x.onclick(); out.closed = [live().length, b.classList.contains("out")]; run(t => t.ms === 260); out.closedRemoved = box.children.length;
toast("hướng dẫn dài", "", 15000); out.custom = waits(); toast("ở lại", "warn", 0); out.sticky0 = waits();
run(t => t.ms === 15000); run(t => t.ms === 260);
for (let i = 1; i <= 6; i++) toast("lỗi " + i, "bad");
out.cap = live();
toast("ở lại", "warn", 0); out.dupOther = live().length;               // «ở lại tới khi đóng» không tính vào 4 cái, và không bị cái mới hơn đẩy ra
for (let i = 7; i <= 12; i++) toast("lỗi " + i, "bad"); out.stays = [live().includes("warn|ở lại"), live().length];
out.nul = [toast(null, "warn", 0).innerHTML.includes('<span class="toast-msg"></span>'), toast(undefined).innerHTML.includes("undefined")];
process.stdout.write(JSON.stringify(out));
""" % json.dumps(re.search(r"const TOAST_MAX = \d+, TOAST_BAD_MS = \d+;", js).group(0) + "\nfunction toastDock() {}\n" + function_source(js, "toast"))
        r6 = nodejs.run([node, "-e", h6], capture_output=True, text=True, timeout=30)
        g6 = json.loads(r6.stdout) if r6.returncode == 0 and r6.stdout else {}
        why6 = g6 or r6.stderr[-400:]
        t_ok, t_bad = g6.get("ok") or {}, g6.get("bad") or {}
        ok('class="toast-x"' in (t_ok.get("html") or "") and "Đóng" in t_ok["html"] and '<span class="toast-msg">Đã lưu</span>' in t_ok["html"] and t_ok.get("hasX") and t_ok.get("role") == "status" and t_ok.get("waits") == [3200]
           and g6.get("okGone") == [0, 1] and g6.get("okRemoved") == 0,
           "thông báo thường: có nút × (nhãn «Đóng»), tự tắt sau 3,2 giây rồi được gỡ khỏi trang", why6)
        ok(t_bad.get("waits") == [30000] and t_bad.get("role") == "alert" and "bad" in (t_bad.get("cls") or "") and '<span class="toast-msg">Lỗi: dòng 1<span class="toast-sub">dòng &lt;2></span></span>' in (t_bad.get("html") or "")
           and g6.get("dup") == [1, [30000]] and g6.get("hoverIn") == [] and g6.get("hoverOut") == [30000] and g6.get("closed") == [0, True] and g6.get("closedRemoved") == 0,
           "thông báo LỖI: ở lại 30 giây (rê chuột vào thì chưa tắt); dòng đầu là câu chính, dòng sau nằm riêng ở dưới; chữ lạ được thoát; cùng một câu không chồng thêm (chỉ tính lại giờ); bấm × là đóng", why6)
        ok(g6.get("custom") == [15000] and g6.get("sticky0") == [15000] and g6.get("cap") == ["warn|ở lại", "bad|lỗi 3", "bad|lỗi 4", "bad|lỗi 5", "bad|lỗi 6"] and g6.get("dupOther") == 5 and g6.get("stays") == [True, 5]
           and g6.get("nul") == [True, False],
           "thời gian hiện tự chọn (15 giây cho hướng dẫn; 0 = ở lại tới khi đóng); nhiều hơn 4 cái thì cái cũ nhất bị đóng (cái «ở lại tới khi đóng» không tính vào số đó và không bị đẩy ra)", why6)
        # toast «ĐANG CHẠY» của việc lâu (trackRun qua API()): hiện sau RUN_TOAST_AFTER, mỗi việc một toast, không bị đẩy ra; xong → «Xong / Lỗi»
        src7 = "\n".join([re.search(r"const TOAST_MAX = \d+, TOAST_BAD_MS = \d+;", js).group(0), "function toastDock() {}", function_source(js, "toast"),
                          const_source(js, "LONG_OPS"), const_source(js, "RUN_TOAST_AFTER"), const_source(js, "fmtSecs"), function_source(js, "trackRun"),
                          const_source(js, "_API_WRAP"), const_source(js, "API"), const_source(js, "CALLS"), "let CALL_SEQ = 0, LIFE_SEQ = 0, ANSWER_SEQ = 0, ALIVE_SEQ = 0, HELD = 0, SENT_AT = 0;", function_source(js, "countCall")])
        h7 = """
const timers = [], ivs = [];
let now = 0;
const fakeSet = (fn, ms) => { const t = { fn, ms, on: true }; timers.push(t); return t; }, fakeClear = (t) => { if (t) t.on = false; };
const fakeIv = (fn, ms) => { const t = { fn, ms, on: true }; ivs.push(t); return t; };
const run = (pred) => timers.filter(t => t.on && pred(t)).forEach(t => { t.on = false; t.fn(); });
const mk = () => { const cls = new Set(); const e = { dataset: {}, attrs: {}, _html: "", sub: { textContent: "" },
  classList: { add: (c) => cls.add(c), contains: (c) => cls.has(c) }, setAttribute: (k, v) => { e.attrs[k] = v; },
  querySelector: (s) => s === ".toast-x" ? e.x : s === ".toast-sub" ? e.sub : null,
  remove: () => { const i = box.children.indexOf(e); if (i >= 0) box.children.splice(i, 1); } };
  Object.defineProperty(e, "className", { set: (v) => { cls.clear(); String(v).split(" ").filter(Boolean).forEach(c => cls.add(c)); }, get: () => [...cls].join(" ") });
  Object.defineProperty(e, "innerHTML", { set: (v) => { e._html = v; e.x = /class="toast-x"/.test(v) ? { onclick: null } : null; }, get: () => e._html });
  return e; };
const box = { children: [], appendChild: (e) => { box.children.push(e); } };
const releases = {};
const raw = { iphone_setup: (n) => new Promise(res => { releases.setup = res; }), pointer_fix: (n) => new Promise((res, rej) => { releases.ptr = rej; }),
              list_devices: function (...a) { return Promise.resolve([this === raw, ...a]); }, hong: () => Promise.reject(new Error("hỏng")), so: 7, catalog_check: () => Promise.resolve({ ok: true }) };
const window = { pywebview: { api: raw } };
const Date = { now: () => now };
const [api, toastFn] = new Function("setTimeout", "clearTimeout", "setInterval", "clearInterval", "$", "document", "esc", "window", "Date", %s + "; return [API, toast];")(
  fakeSet, fakeClear, fakeIv, fakeClear, (s) => s === "#toasts" ? box : null, { createElement: mk }, (s) => String(s).replace(/</g, "&lt;"), window, Date);
const runs = () => box.children.filter(e => e.classList.contains("run") && !e.classList.contains("out"));
const heads = () => box.children.filter(e => !e.classList.contains("out")).map(e => e._html.replace(/<[^>]+>/g, "|"));
(async () => {
  const out = {};
  out.passthru = JSON.stringify(await api().list_devices(2, "x")) === '[true,2,"x"]' && await api().hong().then(() => "", e => e.message) === "hỏng" && api().so === 7 && api().khong_co === undefined && api() === api();
  const fast = api().catalog_check("M1"); await fast; run(t => t.ms === 700); out.fast = box.children.length;
  const p1 = api().iphone_setup("iPhoneFarm-04"), p2 = api().pointer_fix("iPhoneFarm-05", "green");
  out.before = runs().length;
  run(t => t.ms === 700);
  out.two = runs().map(e => e._html.replace(/<[^>]+>/g, "|"));
  for (let i = 1; i <= 6; i++) toastFn("lỗi " + i, "bad");
  out.evict = [runs().length, box.children.filter(e => !e.classList.contains("run") && !e.classList.contains("out")).length];
  now = 75000; ivs.filter(t => t.on).forEach(t => t.fn()); out.tick = runs()[0].sub.textContent;
  releases.setup({ ok: true, msg: "xong" }); const r1 = await p1;
  out.r1 = r1 && r1.msg; out.afterOne = [runs().length, heads()];
  releases.ptr(new Error("mất kết nối")); let err = null; try { await p2; } catch (e) { err = String(e); }
  out.err = err; out.afterTwo = [runs().length, heads()];
  process.stdout.write(JSON.stringify(out));
})();
""" % json.dumps(src7)
        r7 = nodejs.run([node, "-e", h7], capture_output=True, text=True, timeout=30)
        g7r = json.loads(r7.stdout) if r7.returncode == 0 and r7.stdout else {}
        why7 = g7r or r7.stderr[-600:]
        ok(g7r.get("passthru") is True and g7r.get("fast") == 0 and g7r.get("before") == 0,
           "API(): hàm thường giữ nguyên tham số, kết quả, lỗi (chỉ đếm thêm), không toast; việc lâu xong nhanh hơn 0,7 giây thì không hiện toast «đang chạy»; chưa tới 0,7 giây thì chưa hiện", why7)
        two = g7r.get("two") or []
        ok(len(two) == 2 and "Đang chạy: Setup iPhone · iPhoneFarm-04" in two[0] and "thường 5–10 phút" in two[0] and "Đang chạy: Chỉnh con trỏ · iPhoneFarm-05" in two[1]
           and g7r.get("tick", "").startswith("đã chạy 1 phút 15 giây"),
           "hai việc chạy CÙNG LÚC → hai toast «Đang chạy: … · <máy>», có đồng hồ đếm («đã chạy 1 phút 15 giây») + thời gian thường mất", why7)
        ok(g7r.get("evict") == [2, 4], "thêm 6 toast lỗi: toast «đang chạy» KHÔNG bị đẩy ra, các toast khác vẫn tối đa 4", why7)
        a1, a2 = g7r.get("afterOne") or [None, []], g7r.get("afterTwo") or [None, []]
        ok(g7r.get("r1") == "xong" and a1[0] == 1 and any("Xong: Setup iPhone · iPhoneFarm-04" in h and "sau 1 phút 15 giây" in h for h in a1[1])
           and g7r.get("err") and "mất kết nối" in g7r["err"] and a2[0] == 0 and any("Lỗi: Chỉnh con trỏ · iPhoneFarm-05" in h for h in a2[1]),
           "việc xong → toast «đang chạy» của nó đổi thành «Xong: … sau <thời gian>» (kết quả vẫn trả về chỗ gọi); việc lỗi → «Lỗi: …», lỗi vẫn ném về chỗ gọi", why7)
        # nút thu gọn góc dưới-trái (toastDock)
        src8 = "\n".join(["let TOASTS_MIN = false;", "try { TOASTS_MIN = localStorage.getItem(\"toastsMin\") === \"1\"; } catch (e) {}",
                          "let _DOCK_WATCH = null;", function_source(js, "toastDock")])
        h8 = """
const el = (cls) => { const c = new Set(cls); return { classList: { contains: (x) => c.has(x), toggle: (x, on) => on ? c.add(x) : c.delete(x) }, _c: c }; };
const box = Object.assign(el([]), { children: [] });
const dock = Object.assign(el([]), { hidden: true, innerHTML: "", title: "", setAttribute() {}, onclick: null });
const store = {};
const localStorage = { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = v; } };
class MutationObserver { constructor(fn) { this.fn = fn; } observe() {} }
const toastDock = new Function("$", "esc", "localStorage", "MutationObserver", %s + "; return toastDock;")(
  (s) => s === "#toasts" ? box : s === "#toast-dock" ? dock : null, (s) => String(s), localStorage, MutationObserver);
const out = {};
toastDock(); out.empty = dock.hidden;
box.children.push(el(["app-toast", "run"]), el(["app-toast", "ok"]), el(["app-toast", "bad"]), el(["app-toast", "out"]));
toastDock(); out.open = [dock.hidden, box._c.has("min"), dock.innerHTML];
dock.onclick(); out.min = [box._c.has("min"), dock._c.has("busy"), dock.innerHTML.replace(/<[^>]+>/g, "|"), store.toastsMin, dock._c.has("alert")];
dock.onclick(); out.back = [box._c.has("min"), store.toastsMin];
process.stdout.write(JSON.stringify(out));
""" % json.dumps(src8)
        r8 = nodejs.run([node, "-e", h8], capture_output=True, text=True, timeout=30)
        g8 = json.loads(r8.stdout) if r8.returncode == 0 and r8.stdout else {}
        why8 = g8 or r8.stderr[-600:]
        mn = g8.get("min") or [None, None, "", None]
        ok(g8.get("empty") is True and (g8.get("open") or [None])[0] is False and (g8.get("open") or [0, 1])[1] is False
           and mn[0] is True and mn[1] is True and "1 đang chạy · 2 thông báo" in mn[2] and mn[3] == "1" and mn[4] is True and g8.get("back") == [False, "0"],
           "nút góc trái: không có toast thì ẩn; bấm → THU GỌN (toast ẩn, nút hiện «1 đang chạy · 2 thông báo» + vòng xoay, có toast lỗi thì nút đỏ, nhớ lựa chọn); bấm lại → mở", why8)
        # nút đang chạy (busy): bảng vẽ lại theo chu kỳ → nút MỚI cùng khoá (data-busykey) vẫn xoay + khoá bấm; xong thì nút đang hiện trả lại
        # như cũ. Nút KHÔNG khai data-busykey giữ cách cũ (không nhớ, không lan sang nút khác cùng data-*).
        src9 = "\n".join(["const BUSY_KEYS = new Map();", "let _BUSY_WATCH = null;"] + [function_source(js, f) for f in ("busyKey", "_busyLook", "busyReapply", "busy")])
        h9 = """
let shown = [];
const document = { body: {}, querySelectorAll: (sel) => sel.includes("busykey") ? shown.filter(b => b.dataset.busykey) : shown };
let watch = null;
class MutationObserver { constructor(fn) { watch = fn; } observe() {} }
const mk = (ds, label, dis) => ({ dataset: Object.assign({}, ds), innerHTML: label, disabled: !!dis, id: "" });
const busy = new Function("document", "MutationObserver", %s + "; return busy;")(document, MutationObserver);
const look = (b) => [b.disabled, b.innerHTML.includes("spinner") ? "xoay" : b.innerHTML];
const out = {};
const SETUP = { iosact: "setup", u: "U1", b: "iPhoneFarm-04", busykey: "setup:U1" };
const a = mk(SETUP, "Setup"), other = mk({ iosact: "setup", u: "U2", busykey: "setup:U2" }, "Setup"), ptr = mk({ pointer: "F4", busykey: "pointer:F4" }, "Con trỏ");
shown = [a, other, ptr];
busy(a, true); busy(ptr, true);
out.on = [look(a), look(other)];
const a2 = mk(SETUP, "Setup"), other2 = mk(other.dataset, "Setup"), ptr2 = mk({ pointer: "F4", busykey: "pointer:F4" }, "Con trỏ");
shown = [a2, other2, ptr2];                          // bảng vẽ lại: nút cũ bị thay
watch(); watch();                                    // MutationObserver báo (có thể nhiều lần)
out.redrawn = [look(a2), look(other2), look(ptr2), a2.dataset._html];
busy(a, false);                                      // việc xong — gọi với nút CŨ (đã bị thay)
out.done = [look(a2), look(ptr2)];
busy(ptr, false);
out.done2 = look(ptr2);
const a3 = mk(SETUP, "Setup"); shown = [a3]; watch();
out.after = look(a3);
// nút không khai data-busykey: bật xoay rồi để vẽ lại tự xoá (vd «Đổi khoá» trang AI) → nút mới KHÔNG xoay; các nút «Thử» cùng data-op không lan
const t1 = mk({ op: "test" }, "Thử"), t2 = mk({ op: "test" }, "Thử");
shown = [t1, t2]; busy(t1, true); watch();
out.plain = [look(t1), look(t2)];
const t3 = mk({ op: "test" }, "Thử"); shown = [t3]; watch();
out.plainRedrawn = look(t3);
// nút vốn bị khoá lúc vẽ (vd chưa cấu hình) → bật/tắt xoay xong vẫn khoá
const d1 = mk({ busykey: "pointer:F5" }, "Con trỏ", true); shown = [d1];
busy(d1, true); busy(d1, false);
out.keepDisabled = look(d1);
process.stdout.write(JSON.stringify(out));
""" % json.dumps(src9)
        r9 = nodejs.run([node, "-e", h9], capture_output=True, text=True, timeout=30)
        g9 = json.loads(r9.stdout) if r9.returncode == 0 and r9.stdout else {}
        why9 = g9 or r9.stderr[-600:]
        X, S_ = [True, "xoay"], [False, "Setup"]
        ok(g9.get("on") == [X, S_] and g9.get("redrawn") == [X, S_, X, "Setup"] and g9.get("done") == [S_, X]
           and g9.get("done2") == [False, "Con trỏ"] and g9.get("after") == S_,
           "nút đang chạy: bảng vẽ lại giữa chừng → nút Setup MỚI của đúng máy đó vẫn xoay + khoá bấm (máy khác không); xong thì nút đang hiện "
           "trả lại «Setup»; việc khác (Con trỏ) vẫn xoay tới khi xong", why9)
        ok(g9.get("plain") == [X, [False, "Thử"]] and g9.get("plainRedrawn") == [False, "Thử"] and g9.get("keepDisabled") == [True, "Con trỏ"],
           "nút không khai data-busykey giữ cách cũ: không lan sang nút khác cùng data-*, vẽ lại thì hết xoay (không kẹt); nút vốn bị khoá thì "
           "tắt xoay xong vẫn khoá", why9)
    else:
        print("  (máy không có node: bỏ qua phép thử chạy hàm toast thật)")

    print("== 15. «Hệ thống»: công cụ tự kiểm thật (không dựa vào PATH), cài từ thứ kèm sẵn trong bản cài ==")
    import sysinfo
    KEYS = {"name", "title", "desc", "ok", "optional", "note", "action", "cmd", "uninstall"}
    here = sysinfo.check_tools()
    ov = sysinfo.overview()
    ok(all(set(t) == KEYS for t in here) and here[0]["name"] == "firmware" and here[0]["ok"] is True and not here[0]["optional"] and here[-1]["name"] == "tesseract"
       and here[-1]["optional"] and not ({"arduino-cli", "iproxy"} & {t["name"] for t in here}) and "tools_missing" in ov and "tools_total" not in ov
       and "arduino" not in open(os.path.join(app_dir, "sysinfo.py"), encoding="utf-8").read().replace("không cần arduino-cli", "").lower(),
       "danh sách công cụ: firmware dựng sẵn (bắt buộc, sẵn sàng) … tesseract (tuỳ chọn); không còn arduino-cli / iproxy; mỗi mục đủ các khoá", [sorted(t) for t in here][:1])
    one = '{"Name":"Silicon Labs CP210x USB to UART Bridge (COM3)","PNPDeviceID":"USB\\\\VID_10C4&PID_EA60\\\\0001","PNPClass":"Ports","ConfigManagerErrorCode":0}'
    mixed = ('[{"Name":"CP2102 USB to UART Bridge Controller","PNPDeviceID":"USB\\\\VID_10C4&PID_EA60\\\\0001","PNPClass":null,"ConfigManagerErrorCode":28},'
             '{"Name":"USB-SERIAL CH340 (COM5)","PNPDeviceID":"USB\\\\VID_1A86&PID_7523\\\\5","PNPClass":"Ports","ConfigManagerErrorCode":0},'
             '{"Name":"USB Mouse","PNPDeviceID":"USB\\\\VID_1A86&PID_E2E3\\\\5","PNPClass":"HIDClass","ConfigManagerErrorCode":0}]')
    ftdi = '{"Name":"USB Serial Converter","PNPDeviceID":"USB\\\\VID_0403&PID_6001\\\\A1","PNPClass":"USB","ConfigManagerErrorCode":0,"Present":true}'
    gone = ('[{"Name":"Silicon Labs CP210x USB to UART Bridge (COM7)","PNPDeviceID":"USB\\\\VID_10C4&PID_EA60\\\\0009","PNPClass":"Ports","ConfigManagerErrorCode":45,"Present":false},'
            '{"Name":"CP2102 USB to UART Bridge Controller","PNPDeviceID":"USB\\\\VID_10C4&PID_EA60\\\\0007","PNPClass":null,"ConfigManagerErrorCode":28,"Present":false}]')
    bare = '{"Name":"CP2102 USB to UART Bridge Controller","PNPDeviceID":"USB\\\\VID_10C4&PID_EA60\\\\0001","PNPClass":null,"ConfigManagerErrorCode":0,"Present":true,"Service":""}'
    bound = '{"Name":"Silicon Labs CP210x USB to UART Bridge (COM5)","PNPDeviceID":"USB\\\\VID_10C4&PID_EA60\\\\0001","PNPClass":"Ports","ConfigManagerErrorCode":0,"Present":true,"Service":"silabser"}'
    j = lambda text: sysinfo.judge_esp_driver(sysinfo.parse_usb_serial(text))
    ok(j(one)[0] is True and "COM3" in j(one)[1] and j(mixed)[0] is False and "CP2102" in j(mixed)[1] and "CH340" not in j(mixed)[1] and "CHƯA có driver" in j(mixed)[1]
       and sysinfo.missing_driver_chips(sysinfo.parse_usb_serial(mixed)) == ["CP2102"]
       and len(sysinfo.parse_usb_serial(mixed)) == 2 and j("")[0] is None and "cáp" in j("")[1] and "không phải do thiếu driver" in j("")[1]
       and j("{sai json")[0] is None and sysinfo.judge_esp_driver(None)[0] is None
       and j(ftdi)[0] is True and sysinfo.parse_usb_serial(gone) == [] and j(gone)[0] is None and "$_.Present" in open(os.path.join(app_dir, "sysinfo.py"), encoding="utf-8").read()
       and j(bare)[0] is False and "CP2102" in j(bare)[1] and j(bound)[0] is True and "COM5" in j(bound)[1]
       and "Present, Service | ConvertTo-Json" in open(os.path.join(app_dir, "sysinfo.py"), encoding="utf-8").read(),
       "driver board trên Windows: có cổng COM → sẵn sàng; Windows thấy board mà chưa có driver → thiếu (nêu đúng chip); KHÔNG thấy thiết bị nào → chưa kết luận, chỉ sang cáp / cổng USB; "
       "board FT232 (driver hai tầng, nút USB không thuộc lớp Ports) không bị báo oan; thiết bị ĐÃ RÚT mà Windows còn nhớ thì không tính; "
       "board vừa bị gỡ driver (mã 0 nhưng không có dịch vụ driver, lớp trống — gặp trên máy thật) vẫn là THIẾU driver",
       (j(one), j(mixed), j("")))
    import esp as _esp, hands as _hands, doctor as _doctor
    ps_vids = set(re.search(r"VID_\(([0-9A-F|]+)\)", open(os.path.join(app_dir, "sysinfo.py"), encoding="utf-8").read()).group(1).split("|"))
    ok(set(sysinfo.UART_CHIPS) == set(_esp.UART_VIDPID) == set(_hands.UART_VIDPID) == set(_doctor.KNOWN_UART)
       and ps_vids == {"%04X" % v for v, _ in sysinfo.UART_CHIPS},
       "bảng chip USB-serial của board giống nhau ở mọi chỗ (quét cổng, dò driver trên Windows, doctor) — và lệnh hỏi Windows lọc đủ các hãng đó")
    real = {k: getattr(sysinfo, k) for k in ("windows_usb_serial", "usbmuxd_listening", "bundled_drivers", "_run", "wheel_dir", "_open", "DRIVERS_DIR", "_powershell",
                                             "apple_installed", "install_drivers_wu", "hardware_ids")}
    real_mkdtemp = sysinfo.tempfile.mkdtemp

    PSQ = "'\u2018\u2019\u201a\u201b"                  # bộ nháy đơn của PowerShell — viết riêng ở đây, không lấy từ sysinfo

    def ps_arg(script, marker):
        """Đọc chuỗi PowerShell trong nháy đơn đứng sau `marker` ĐÚNG như PowerShell đọc: nháy thẳng hay nháy cong đều mở / đóng chuỗi,
        cặp nháy liền nhau (hai nháy bất kỳ) → giữ nháy thứ hai."""
        m = re.search(re.escape(marker) + r"\s*[%s]((?:[^%s]|[%s]{2})*)[%s]" % ((PSQ,) * 4), script)
        return re.sub(r"[%s]([%s])" % (PSQ, PSQ), r"\1", m.group(1)) if m else None
    real_sys = sysinfo.platform.system
    ran, opened = [], []
    try:
        sysinfo.platform.system = lambda: "Windows"
        sysinfo.windows_usb_serial = lambda: sysinfo.parse_usb_serial(mixed)
        sysinfo.usbmuxd_listening = lambda timeout=0.5: False
        sysinfo.apple_installed = lambda: None
        win_unknown = {t["name"]: t for t in sysinfo.check_tools()}
        sysinfo.apple_installed = lambda: False
        sysinfo.bundled_drivers = lambda: []
        win = {t["name"]: t for t in sysinfo.check_tools()}
        sysinfo.apple_installed = lambda: "store"
        win_idle = {t["name"]: t for t in sysinfo.check_tools()}
        sysinfo.apple_installed = lambda: "service"
        win_itunes = {t["name"]: t for t in sysinfo.check_tools()}
        sysinfo.apple_installed = lambda: False
        why_missing = sysinfo.why_no_board()
        sysinfo.bundled_drivers = lambda: [os.path.join(sysinfo.DRIVERS_DIR, "cp210x", "silabser.inf")]
        win_kit = {t["name"]: t for t in sysinfo.check_tools()}
        sysinfo.windows_usb_serial = lambda: sysinfo.parse_usb_serial(one)
        sysinfo.usbmuxd_listening = lambda timeout=0.5: True
        win_ok = {t["name"]: t for t in sysinfo.check_tools()}
        why_port = sysinfo.why_no_board()
        sysinfo.windows_usb_serial = lambda: []
        win_none = {t["name"]: t for t in sysinfo.check_tools()}
        why_cable = sysinfo.why_no_board()
        ok(list(win) == ["firmware", "esp-driver", "apple-usb", "tesseract"] and win["esp-driver"]["ok"] is False and win["esp-driver"]["action"] == "Cài driver"
           and "Windows Update" in win["esp-driver"]["note"]
           and win["esp-driver"]["cmd"] == sysinfo.DRIVER_PAGES["CP2102"] and win_kit["esp-driver"]["action"] == "Cài driver" and "«Cài driver»" in win_kit["esp-driver"]["note"]
           and win["apple-usb"]["ok"] is False and win["apple-usb"]["action"] == "Mở Microsoft Store" and "apps.microsoft.com" in win["apple-usb"]["cmd"] and "iTunes" in win["apple-usb"]["note"]
           and win_ok["esp-driver"]["ok"] is True and win_ok["apple-usb"]["ok"] is True and not win_ok["esp-driver"]["action"] and not win_ok["apple-usb"]["action"]
           and win_none["esp-driver"]["ok"] is None and not win_none["esp-driver"]["action"] and "cáp" in win_none["esp-driver"]["note"]
           and win_idle["apple-usb"]["ok"] is None and win_idle["apple-usb"]["action"] == "Bật dịch vụ Apple" and "đăng nhập Windows" in win_idle["apple-usb"]["note"]
           and win_itunes["apple-usb"]["ok"] is None and not win_itunes["apple-usb"]["action"] and "Apple Mobile Device Service" in win_itunes["apple-usb"]["note"]
           and win_unknown["apple-usb"]["ok"] is None and "Không hỏi được" in win_unknown["apple-usb"]["note"]
           and all(set(t) == KEYS for t in win.values()) and set(sysinfo.DRIVER_PAGES) == set(sysinfo.UART_CHIPS.values()),
           "Windows có thêm 2 mục BẮT BUỘC: driver board (thiếu → «Cài driver» — qua Windows Update, hoặc từ thư mục drivers nếu có; trang của hãng để tự làm "
           "tay; không thấy board → chỉ sang cáp) "
           "+ Apple Devices (chưa cài → «Mở Microsoft Store», nhắc iTunes; đã cài bản Store mà phần nhận iPhone chưa chạy → nút «Bật dịch vụ Apple», "
           "không tính là thiếu; iTunes mà dịch vụ dừng → chỉ cách bật); đủ rồi thì không còn nút")
        ok("CP2102" in why_missing and "Cài đặt → Hệ thống" in why_missing and "cáp" in why_cable and "không phải do thiếu driver" in why_cable
           and "rút ra cắm lại" in why_port and "COM3" in why_port,
           "trang quét board trống trên Windows nói luôn vì sao: thiếu driver (chỉ sang trang Hệ thống) · Windows không thấy thiết bị nào (cáp / cổng) · có cổng COM mà app chưa mở được",
           (why_missing[:70], why_cable[:70], why_port[:70]))
        # không có thư mục drivers → «Cài driver» = Windows Update; Windows Update không có driver → mở trang của hãng
        sysinfo._open = lambda url: opened.append(url)
        sysinfo.bundled_drivers = lambda: []
        sysinfo.windows_usb_serial = lambda: sysinfo.parse_usb_serial(mixed)
        wu_calls = []
        sysinfo.install_drivers_wu = lambda hwids: (wu_calls.append(list(hwids)), {"ok": True, "log": "WU-XONG"})[1]
        via_wu = sysinfo.tool_install("esp-driver")
        sysinfo.install_drivers_wu = lambda hwids: (wu_calls.append(list(hwids)), {"ok": False, "none": True, "log": "khong co"})[1]
        page = sysinfo.tool_install("esp-driver")
        sysinfo.install_drivers_wu = lambda hwids: (wu_calls.append(list(hwids)), {"ok": False, "failed": True, "log": "Windows Update không dùng được: dịch vụ tắt"})[1]
        wu_off = sysinfo.tool_install("esp-driver")
        sysinfo.install_drivers_wu = lambda hwids: (wu_calls.append(list(hwids)), {"ok": False, "log": "Chưa cài: bạn đã không cho quyền quản trị"})[1]
        wu_denied = sysinfo.tool_install("esp-driver")
        sysinfo.install_drivers_wu = lambda hwids: (wu_calls.append(list(hwids)), {"ok": False, "none": True, "log": "khong co"})[1]
        sysinfo._open = lambda url: (_ for _ in ()).throw(OSError("không có trình duyệt"))
        no_browser = sysinfo.tool_install("esp-driver")
        sysinfo._open = lambda url: opened.append(url)
        sysinfo.hardware_ids = lambda devs: []
        no_hwid = sysinfo.tool_install("esp-driver")
        sysinfo.hardware_ids = real["hardware_ids"]
        sysinfo.windows_usb_serial = lambda: None
        ps_failed = sysinfo.tool_install("esp-driver")
        sysinfo.windows_usb_serial = lambda: sysinfo.parse_usb_serial(one)
        nothing = sysinfo.tool_install("esp-driver")
        sysinfo.install_drivers_wu = real["install_drivers_wu"]
        ok(via_wu == {"ok": True, "log": "WU-XONG"} and wu_calls == [["usb\\vid_10c4&pid_ea60"]] * 5 and opened == [sysinfo.DRIVER_PAGES["CP2102"]] * 3
           and page.get("manual") is True and page["ok"] is False and "Windows Update không có driver cho CP2102" in page["log"]
           and wu_off.get("manual") is True and "dịch vụ tắt" in wu_off["log"] and "trang tải driver của hãng" in wu_off["log"]
           and wu_denied == {"ok": False, "log": "Chưa cài: bạn đã không cho quyền quản trị"}
           and no_browser.get("manual") is True and sysinfo.DRIVER_PAGES["CP2102"] in no_browser["log"] and "không có trình duyệt" in no_browser["log"]
           and no_hwid.get("manual") is True and "mã phần cứng" in no_hwid["log"] and "trang tải driver của hãng" in no_hwid["log"]
           and ps_failed["ok"] is False and "Không hỏi được Windows" in ps_failed["log"]
           and nothing["ok"] is False and "Không có board nào" in nothing["log"] and len(wu_calls) == 5 and len(opened) == 3,
           "«Cài driver» (không có thư mục drivers): hỏi Windows Update đúng mã phần cứng của board thiếu driver (chỉ board đó); Windows Update không có → "
           "mở trang của hãng; Windows Update không dùng được trên máy (dịch vụ tắt, mạng, chính sách…) → cũng mở trang của hãng; từ chối quyền → báo, "
           "KHÔNG mở trang (bấm lại có thể được); không mở được trình duyệt → đưa địa chỉ để mở tay; không đọc được mã phần cứng → trang của hãng (không gọi Windows "
           "Update); không board nào thiếu driver thì không làm gì",
           (via_wu, wu_calls, page, wu_off, opened))
        # install_drivers_wu với PowerShell giả: script nâng quyền ghi kết quả vào tệp nhật ký tạo sẵn
        wu_plan, wu_scripts, wu_timeouts, wu_dirs = [], [], [], []

        def fake_wu(script, timeout=25):
            rc, lines, *stderr = wu_plan.pop(0)
            wu_timeouts.append(timeout)
            arg = ps_arg(script, "'-File',") or ""          # PowerShell trao nguyên chuỗi (kể cả nháy kép) cho powershell.exe con
            path = arg[1:-1] if len(arg) > 1 and arg[0] == arg[-1] == '"' else ""
            if not os.path.isfile(path):                     # đọc sai đường dẫn = powershell.exe con không thấy script
                wu_scripts.append((script, "", False))
                return 1, "", ""
            raw = open(path, "rb").read()
            text = raw.decode("utf-8-sig")
            wu_scripts.append((script, text, raw[:3] == b"\xef\xbb\xbf"))
            wu_dirs.append(os.path.dirname(path))
            log = ps_arg(text, "$log =") or ""
            if lines is not None and os.path.isfile(log):
                with open(log, "a", encoding="utf-8-sig") as f:
                    f.write("".join(l + "\n" for l in lines))
            return rc, "", (stderr[0] if stderr else "")
        sysinfo._powershell = fake_wu
        tricky = "ipf_O'Neil O\u2019Hara (Work) 50%_"            # tên người dùng có nháy thẳng + nháy cong, dấu cách, ngoặc, %
        sysinfo.tempfile.mkdtemp = lambda *a, **k: real_mkdtemp(prefix=tricky)
        S0, OK0 = ["IPF-STEP=start", "IPF-STEP=search"], "0x00000000"
        SL = "Silicon Laboratories Inc. - Ports - 11.2.0.167"
        DL = ["IPF-STEP=download", "IPF-DL=2 " + OK0, "IPF-STEP=install"]
        wu_plan[:] = [
            (0, S0 + ["IPF-PICK=" + SL] + DL + ["IPF-INST=2 " + OK0, "IPF-UPD=2|%s|%s" % (OK0, SL), "IPF-REBOOT=False"]),  # 0 xong
            (0, S0 + ["IPF-WU=none"]),                                                                          # 1 không có driver
            (0, S0 + ["IPF-ERR=0x8024402C mat mang"]),                                                          # 2 lỗi lúc tìm
            (0, S0 + ["IPF-PICK=X"] + DL + ["IPF-INST=4 0x80240022", "IPF-UPD=4|0x8024200B|X", "IPF-REBOOT=False"]),  # 3 cài hỏng
            (1223, None),                                                                                       # 4 từ chối quyền
            (0, S0 + ["IPF-PICK=Y", "IPF-PICK=W", "IPF-PICK=V"] + DL + ["IPF-INST=3 " + OK0, "IPF-UPD=2|%s|Y" % OK0,
                      "IPF-UPD=4|0x80240016|W", "IPF-UPD=3|%s|V" % OK0, "IPF-REBOOT=True"]),                    # 5 xong một phần
            (0, ["IPF-STEP=start", "IPF-ERR=Exception from HRESULT: 0x80070422"]),                              # 6 dịch vụ tắt
            (1, []),                                                                                            # 7 script không chạy
            (0, S0 + ["IPF-PICK=Z"] + DL + ["IPF-ERR=Exception from HRESULT: 0x80240016"]),                     # 8 lỗi lúc cài
            (0, S0 + ["IPF-PICK=Z", "IPF-STEP=download", "IPF-DL=4 0x80072EE2"]),                               # 9 tải hỏng
            (124, None),                                                                                        # 10 quá giờ
            (0, ["IPF-ERR=khong tao duoc COM"]),                                                                # 11 lỗi trước mọi bước
            (0, S0 + ["IPF-PICK=Z", "IPF-STEP=download", "IPF-ERR=Exception from HRESULT: 0x80072EE2"]),        # 12 lỗi lúc tải
            (0, S0),                                                                                            # 13 dừng giữa chừng lúc tìm
            (0, S0 + ["IPF-PICK=Z", "IPF-STEP=download", "IPF-DL=3 " + OK0, "IPF-STEP=install", "IPF-NEEDREBOOT"]),  # 14 chờ khởi động lại
            (0, S0 + ["IPF-PICK=Z"] + DL + ["IPF-INST=2 " + OK0, "IPF-ERR=loi doc ket qua"]),                   # 15 cài xong rồi mới lỗi
            (0, S0 + ["IPF-PICK=Z", "IPF-ERR=Exception from HRESULT: 0x80070005"]),                             # 16 lỗi lúc chấp nhận điều khoản
            (1, None, "#< CLIXML\r\n<Objs Version=\"1.1.0.1\"><S S=\"Error\">powershell bi chan_x000D__x000A_</S></Objs>"),  # 17 PowerShell lỗi
            (0, ["IPF-STEP=start"]),                                                                            # 18 dừng ngay sau khi bắt đầu
            (0, S0 + ["IPF-PICK=Z"]),                                                                           # 19 dừng sau khi thấy driver
            (0, S0 + ["IPF-PICK=A", "IPF-PICK=B"] + DL + ["IPF-INST=3 " + OK0, "IPF-UPD=4|0x80240022|A",
                      "IPF-UPD=5|0x00000000|B", "IPF-REBOOT=True"]),                                            # 20 «3» mà không cái nào cài được
            (0, S0 + ["IPF-PICK=Z"] + DL + ["IPF-INST=3 " + OK0, "IPF-ERR=loi doc ket qua"]),                   # 21 «3» mà không biết từng cái
        ]
        n_wu = len(wu_plan)
        wr = [sysinfo.install_drivers_wu(["usb\\vid_10c4&pid_ea60"]) for _ in range(n_wu)]
        sysinfo.tempfile.mkdtemp = real_mkdtemp
        kept = [d for d in wu_dirs if os.path.isdir(d)]
        for d in kept:
            shutil.rmtree(d, ignore_errors=True)
        launch, body, bom = wu_scripts[0] if wu_scripts else ("", "", False)

        def retry(r):
            return r["ok"] is False and not (r.get("failed") or r.get("none"))
        ok(wr[0]["ok"] is True and SL in wr[0]["log"] and "khởi động lại" not in wr[0]["log"] and "chưa cài được" not in wr[0]["log"]
           and wr[1] == {"ok": False, "none": True, "log": "Windows Update không có driver cho board này."}
           and wr[2].get("failed") is True and "mat mang" in wr[2]["log"] and "kiểm tra mạng" in wr[2]["log"] and not wr[2].get("none")
           and retry(wr[3]) and "mã 4" in wr[3]["log"] and "0x80240022" in wr[3]["log"] and "X — 0x8024200B" in wr[3]["log"]
           and retry(wr[4]) and "quyền quản trị" in wr[4]["log"]
           and wr[5]["ok"] is True and "Đã cài qua Windows Update: Y; V." in wr[5]["log"] and "chưa cài được: W — " in wr[5]["log"] and "V — " not in wr[5]["log"]
           and "chờ khởi động lại" in wr[5]["log"] and "Cần khởi động lại" in wr[5]["log"]
           and wr[6].get("failed") is True and "dịch vụ Windows Update đang bị tắt" in wr[6]["log"]
           and wr[7].get("failed") is True and "chính sách" in wr[7]["log"]
           and retry(wr[8]) and "đang cài một bản cập nhật khác" in wr[8]["log"] and "cài bị lỗi" in wr[8]["log"] and "(Z)" in wr[8]["log"]
           and retry(wr[9]) and "chưa tải được" in wr[9]["log"] and "mã 4" in wr[9]["log"] and "hết thời gian chờ" in wr[9]["log"]
           and retry(wr[10]) and "quá 10 phút" in wr[10]["log"].lower() and "vẫn đang" in wr[10]["log"] and "hộp hỏi quyền" in wr[10]["log"]
           and wr[11].get("failed") is True and "khong tao duoc COM" in wr[11]["log"]
           and retry(wr[12]) and "tải bị lỗi" in wr[12]["log"] and "(Z)" in wr[12]["log"]
           and wr[13].get("failed") is True and "giữa chừng" in wr[13]["log"]
           and retry(wr[14]) and "KHỞI ĐỘNG LẠI MÁY" in wr[14]["log"]
           and wr[15]["ok"] is True and "báo thêm lỗi: loi doc ket qua" in wr[15]["log"] and "Windows Update: Z." in wr[15]["log"]
           and wr[18].get("failed") is True and "giữa chừng" in wr[18]["log"]
           and retry(wr[19]) and "(Z)" in wr[19]["log"] and "dừng giữa chừng trước khi tải" in wr[19]["log"]
           and retry(wr[20]) and "chưa cài được driver (mã 3" in wr[20]["log"] and "A — 0x80240022" in wr[20]["log"] and "B — mã 5" in wr[20]["log"]
           and "Cần khởi động lại" in wr[20]["log"]
           and retry(wr[21]) and "chưa cài được driver (mã 3" in wr[21]["log"] and "báo thêm lỗi: loi doc ket qua" in wr[21]["log"]
           and retry(wr[16]) and "chuẩn bị tải bị lỗi" in wr[16]["log"] and "đã gặp khi chạy qua SSH" in wr[16]["log"]
           and wr[17].get("failed") is True and "powershell bi chan" in wr[17]["log"] and "CLIXML" not in wr[17]["log"] and "_x000" not in wr[17]["log"]
           and len(wu_scripts) == n_wu and all(tricky in (ps_arg(s, "'-File',") or "") for s, _b, _m in wu_scripts)
           and set(wu_timeouts) == {620} and len(wu_dirs) == n_wu and kept == [wu_dirs[10]]
           and "-Verb RunAs" in launch and "powershell.exe" in launch and "-File" in launch and bom
           and "$q.ServerSelection = 2" in body and "if ($dr.ResultCode -ne 2 -and $dr.ResultCode -ne 3) { exit 0 }" in body
           and "W 'IPF-WU=none'; exit 0" in body and "[int]$dr.ResultCode, $dr.HResult" in body and "[int]$ir.ResultCode, $ir.HResult" in body
           and "$ir.GetUpdateResult($k)" in body and "if ($i.RebootRequiredBeforeInstallation) { W 'IPF-NEEDREBOOT'; exit 0 }" in body
           and body.index("IPF-PICK=") < body.index("AcceptEula") and body.index("RebootRequiredBeforeInstallation") < body.index(".Install()")
           and body.index("IPF-STEP=start") < body.index("New-Object -ComObject") < body.index("IPF-STEP=search") < body.index(".Search(")
           and body.index("IPF-STEP=download") < body.index(".Download()") < body.index("IPF-STEP=install") < body.index(".Install()")
           and "$want = @('usb\\vid_10c4&pid_ea60')" in body and "Type='Driver'" in body and "[void]$pick.Add($u)" in body
           and "CreateUpdateDownloader" in body and "CreateUpdateInstaller" in body and "Add-Content -LiteralPath $log" in body
           and "$h -eq $w -or $h.StartsWith($w + '&')" in body and sysinfo.install_drivers_wu([])["ok"] is False,
           "cài qua Windows Update: script nâng quyền (UAC, .ps1 có BOM) hỏi thẳng máy chủ của Microsoft, tìm driver đúng mã phần cứng, chấp nhận "
           "điều khoản, tải (tải hỏng thì không cài), máy chờ khởi động lại thì không cài, cài, ghi kết quả từng bước kèm mã HRESULT và kết quả "
           "từng driver; đường dẫn tạm có nháy thẳng / nháy cong / dấu cách / ngoặc / % vẫn đúng · xong (2/3; 3 = chỉ kể driver đã cài, nói rõ cái "
           "chưa cài được; nhắc khởi động lại khi cần; lỗi phụ sau khi cài vẫn tính là xong) · không có driver → «không có» · lỗi TRƯỚC khi thấy "
           "driver (dịch vụ tắt, mạng, script không chạy, PowerShell lỗi, dừng giữa chừng) → «không dùng được» (để mở trang của hãng) · lỗi SAU "
           "khi thấy driver (điều khoản / tải / cài, kèm lời giải thích mã lỗi), chờ khởi động lại, từ chối quyền → nói rõ, bấm lại được (không mở "
           "trang) · quá giờ → để nguyên thư mục tạm cho Windows Update chạy nốt",
           [w.get("log", "")[:60] for w in wr])
        # gỡ driver của board: script nâng quyền tìm gói cài thêm (oemNN.inf) của board + bản khác cùng gói, gỡ bằng pnputil
        wu_scripts.clear()
        DEL0 = "Driver package uninstalled. Driver package deleted successfully."
        wu_plan[:] = [
            (0, ["IPF-STEP=start", "IPF-ACTIVE=oem66.inf", "IPF-DEL=oem12.inf|0|" + DEL0, "IPF-DEL=oem66.inf|0|" + DEL0]),
            (0, ["IPF-STEP=start", "IPF-ACTIVE=", "IPF-NONE"]),
            (0, ["IPF-STEP=start", "IPF-ACTIVE=oem66.inf", "IPF-DEL=oem66.inf|3010|" + DEL0]),
            (0, ["IPF-STEP=start", "IPF-ACTIVE=oem66.inf", "IPF-DEL=oem66.inf|5|Access is denied."]),
            (1223, None), (0, ["IPF-STEP=start", "IPF-ERR=Get-WindowsDriver loi"]), (0, []), (124, None),
            (0, ["IPF-STEP=start", "IPF-DEVS=2", "IPF-ACTIVE=oem66.inf,oem70.inf", "IPF-DEL=oem66.inf|0|" + DEL0,
                 "IPF-SKIP=oem70.inf|ESP-Prog (USB\\VID_0403&PID_6010\\X)", "IPF-AFTER=oem70.inf", "IPF-END"]),
            (0, ["IPF-STEP=start", "IPF-DEVS=1", "IPF-ACTIVE=oem66.inf", "IPF-NOTE=không đọc được kho driver (DISM bận) — chỉ gỡ gói đang gắn với board",
                 "IPF-DEL=oem66.inf|0|" + DEL0, "IPF-AFTER=oem12.inf", "IPF-END"]),
            (0, ["IPF-STEP=start", "IPF-DEVS=0", "IPF-ACTIVE=", "IPF-NONE", "IPF-END"])]
        ur = [sysinfo.uninstall_drivers() for _ in range(11)]
        for d in wu_dirs:
            shutil.rmtree(d, ignore_errors=True)
        ubody = wu_scripts[0][1] if wu_scripts else ""
        pat = re.compile(sysinfo.board_id_pattern(), re.I)                 # PowerShell -match: không phân biệt hoa / thường
        hit = [bool(pat.search(x)) for x in ("USB\\VID_10C4&PID_EA60\\0001", "FTDIBUS\\VID_0403+PID_6001+A50285BIA\\0000",
                                             "usb\\vid_1a86&pid_7523\\5&1", "USB\\VID_1A86&PID_5512\\6&2", "USB\\VID_10C4&PID_EA70\\0001",
                                             "USB\\VID_0403&PID_6010\\7")]
        ok(ur[0]["ok"] is True and "oem12.inf: đã gỡ" in ur[0]["log"] and "oem66.inf: đã gỡ" in ur[0]["log"] and "bấm «Cài driver»" in ur[0]["log"]
           and ur[1]["ok"] is False and "driver sẵn của Windows" in ur[1]["log"]
           and ur[2]["ok"] is True and "khởi động lại" in ur[2]["log"]
           and ur[3]["ok"] is False and "lỗi (mã 5)" in ur[3]["log"] and "Access is denied" in ur[3]["log"]
           and ur[4]["ok"] is False and "không cho quyền quản trị" in ur[4]["log"] and "«Gỡ driver»" in ur[4]["log"]
           and ur[5]["ok"] is False and "Get-WindowsDriver loi" in ur[5]["log"] and ur[6]["ok"] is False and "Không rõ kết quả" in ur[6]["log"]
           and ur[7]["ok"] is False and "quá 5 phút" in ur[7]["log"] and len(wu_scripts) == 11
           and ur[8]["ok"] is False and "oem66.inf: đã gỡ" in ur[8]["log"] and "oem70.inf: KHÔNG gỡ — gói này còn phục vụ thiết bị khác: ESP-Prog" in ur[8]["log"]
           and "Board VẪN đang dùng gói driver oem70.inf" in ur[8]["log"]
           and ur[9]["ok"] is False and "DISM bận" in ur[9]["log"] and "Board VẪN đang dùng gói driver oem12.inf" in ur[9]["log"]
           and ur[10]["ok"] is False and "Không thấy board nào đang cắm" in ur[10]["log"]
           and "IPF-END" not in "".join(u["log"] for u in ur)
           and "$now = @(Get-CimInstance Win32_PnPEntity" in ubody and "($now | ForEach-Object { InfOf $_ }" in ubody
           and "Get-CimInstance Win32_PnPSignedDriver" in ubody and "[string]$_.DeviceID -notmatch '(%s)'" % sysinfo.board_id_pattern() in ubody
           and "W ('IPF-SKIP={0}|{1}' -f $p" in ubody and "W ('IPF-AFTER='" in ubody and "W ('IPF-DEVS=' + $boards.Count)" in ubody
           and "-match '(%s)'" % sysinfo.board_id_pattern() in ubody and hit == [True, True, True, False, False, False]
           and "DEVPKEY_Device_DriverInfPath" in ubody and "Where-Object { $_ -match '^oem\\d+\\.inf$' }" in ubody
           and "try { $drv = @(Get-WindowsDriver -Online) } catch" in ubody and "[IO.Path]::GetFileName([string]$_.OriginalFileName)" in ubody
           and "pnputil.exe /delete-driver $p /uninstall" in ubody and "/force" not in ubody
           and "W 'IPF-NONE'; exit 0" in ubody and ubody.rstrip().endswith("finally { W 'IPF-END' }"),
           "«Gỡ driver»: script nâng quyền chỉ lấy gói driver CÀI THÊM (oemNN.inf) đang gắn với board — ĐÚNG cặp VID / PID của chip board (kể cả thiết "
           "bị con FTDIBUS\\…+PID_…), không cả hãng (mạch nạp CH341A 1A86:5512 không bị đụng); driver sẵn của Windows không đụng; gói còn phục vụ "
           "thiết bị KHÁC (vd ESP-Prog cùng hãng) → bỏ qua + nói rõ; gỡ xong kiểm lại board còn gói nào không (còn → không báo xong); đọc kho driver "
           "hỏng vẫn gỡ được gói đang gắn + nói rõ; không thấy board nào → nói đúng thế; luôn ghi dấu «IPF-END» khi xong; "
           "gỡ cả bản khác của cùng gói trong kho (không thì Windows gắn lại), bằng pnputil /delete-driver … /uninstall (không /force) · 0 / 3010 = "
           "xong (3010 nhắc khởi động lại) · lỗi từng gói / từ chối quyền / quá giờ / không rõ kết quả → nói rõ",
           [u.get("log", "")[:60] for u in ur])
        # việc nâng quyền bỏ dở (quá giờ) vẫn đang chạy: thư mục tạm chưa có «IPF-END» → coi là đang bận, kể cả khi app vừa mở lại
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        real_tmp = sysinfo.tempfile.gettempdir
        with tempfile.TemporaryDirectory() as tdir:
            od = os.path.join(tdir, "ipf_drv_abc")
            lg = os.path.join(od, "result.log")

            def put(text, age=0):
                os.makedirs(od, exist_ok=True)
                with open(lg, "w", encoding="utf-8") as f:
                    f.write(text)
                t = sysinfo.time.time() - age
                os.utime(lg, (t, t))
                os.utime(od, (t, t))
                return sysinfo.current_job()
            real_alive, real_boot = sysinfo._pid_alive, sysinfo._boot_time
            alive_calls = []
            try:
                sysinfo.tempfile.gettempdir = lambda: tdir
                sysinfo._boot_time = lambda: None
                # tiến trình «còn sống» = đúng mã của bài thử; mã khác = đã tắt (ngữ nghĩa của _pid_alive thử riêng ở dưới)
                sysinfo._pid_alive = lambda pid, born_before=None: (alive_calls.append((int(pid), born_before is not None)), int(pid) == os.getpid())[1]
                none_yet = sysinfo.current_job()
                live = put("IPF-STEP=start\nIPF-PID=%d\nIPF-STEP=search\n" % os.getpid(), age=sysinfo.ORPHAN_MAX + 60)   # tải lâu không ghi gì
                blocked = sysinfo.tool_install("tesseract")
                gone = put("IPF-STEP=start\nIPF-PID=%d\n" % dead.pid)                      # tiến trình đã tắt (bị diệt / máy khởi động lại)
                nopid = put("")                                                            # hộp UAC còn mở / chưa khởi động
                nopid_old = put("", age=sysinfo.ORPHAN_MAX + 60)
                ended = put("IPF-STEP=start\nIPF-PID=%d\nIPF-WU=none\nIPF-END\n" % os.getpid())
                future = put("", age=-3600)                                                # đồng hồ máy lùi: thời điểm ở tương lai
                sysinfo._boot_time = lambda: sysinfo.time.time() - 30                      # máy vừa khởi động lại sau lần ghi nhật ký
                rebooted = put("IPF-STEP=start\nIPF-PID=%d\n" % os.getpid(), age=120)
                sysinfo._boot_time = lambda: sysinfo.time.time() - 3600
                same_boot = put("IPF-STEP=start\nIPF-PID=%d\n" % os.getpid(), age=120)
                sysinfo._boot_time = lambda: None
                too_long = put("IPF-STEP=start\nIPF-PID=%d\n" % os.getpid(), age=sysinfo.ORPHAN_PID_MAX + 60)
                sysinfo.platform.system = lambda: "Darwin"
                not_win = put("")
                sysinfo.platform.system = lambda: "Windows"
            finally:
                sysinfo.tempfile.gettempdir = real_tmp
                sysinfo.platform.system = lambda: "Windows"
                sysinfo._pid_alive, sysinfo._boot_time = real_alive, real_boot
        ok(none_yet is None and live and live["name"] == "elevated" and live["label"] == "chờ Windows làm xong việc trước" and "Windows vẫn đang chạy" in live["detail"]
           and blocked.get("busy") is True and "chờ vài phút" in blocked["log"] and gone is None and nopid and nopid["name"] == "elevated"
           and nopid_old is None and ended is None and future is None and not_win is None and rebooted is None and same_boot and too_long is None
           and alive_calls and all(bb for _p, bb in alive_calls)                     # luôn hỏi kèm «sinh trước lần ghi cuối»
           and sysinfo._pid_alive(os.getpid()) and not sysinfo._pid_alive(dead.pid) and not sysinfo._pid_alive("x") and not sysinfo._pid_alive(0)
           and sysinfo._filetime_unix(0, 0) == -11644473600 and sysinfo._filetime_unix(0x1DD7F94, 0x93A60000) == 1795910400
           and 'echo IPF-END >> "%s"' in __import__("inspect").getsource(sysinfo.install_drivers)
           and sysinfo.WU_SCRIPT.rstrip().endswith("finally { W 'IPF-END' }") and "W ('IPF-PID=' + $PID)" in sysinfo.WU_SCRIPT
           and "W ('IPF-PID=' + $PID)" in sysinfo.DRIVER_UNINSTALL_SCRIPT
           and sysinfo.shown("IPF-STEP=start\nIPF-PID=12\nDriver package added.\nIPF-RC=0\nIPF-END\n") == "Driver package added.\nIPF-RC=0",
           "việc nâng quyền bỏ dở (app thôi chờ vì quá giờ): nhật ký chưa có «IPF-END» + tiến trình (IPF-PID) còn chạy → bận, kể cả tải lâu không "
           "ghi gì và kể cả khi app vừa mở lại; tiến trình đã tắt → hết bận ngay; nhật ký có từ trước lần khởi động máy (mã tiến trình có thể đã "
           "được dùng lại) → hết bận; quá 2 giờ → hết bận; chưa có PID (hộp UAC còn mở) → bận tối đa 30 phút; đồng hồ lùi "
           "không khoá mãi; chỉ trên Windows; nhật ký hiện cho người dùng không có dòng đánh dấu nội bộ",
           (none_yet, live, gone, nopid, nopid_old, ended, future))
        # «Gỡ driver» chỉ hiện khi board dùng gói driver cài thêm
        ok(sysinfo.removable_driver([{"problem": 0, "service": "silabser"}]) and not sysinfo.removable_driver([{"problem": 0, "service": "usbser"}])
           and not sysinfo.removable_driver([{"problem": 28, "service": ""}]) and sysinfo.removable_driver([{"problem": 0, "service": None}])
           and not sysinfo.removable_driver([]) and not sysinfo.removable_driver(None),
           "nút «Gỡ driver» chỉ khi có board chạy bằng gói driver cài thêm (không phải driver sẵn «usbser» của Windows, vd CH9102)")
        # một việc cài / gỡ một lúc (backend)
        import threading as _th
        gate, entered, bg = _th.Event(), _th.Event(), {}

        def slow():
            entered.set()
            gate.wait(5)
            return {"ok": True, "log": "XONG"}
        th = _th.Thread(target=lambda: bg.update(r=sysinfo._exclusive("install", "esp-driver", slow)))
        th.start()
        entered.wait(5)
        during_job = sysinfo.current_job()
        others = [sysinfo.tool_install("tesseract"), sysinfo.tool_uninstall("esp-driver"), sysinfo.pip_install(["pyserial"])]
        gate.set()
        th.join(5)
        try:
            sysinfo._exclusive("uninstall", "tesseract", lambda: 1 / 0)
            boom = False
        except ZeroDivisionError:
            boom = True
        free_again = sysinfo._exclusive("install", "x", lambda: {"ok": True})
        ok(bg.get("r") == {"ok": True, "log": "XONG"} and during_job and during_job["kind"] == "install" and during_job["name"] == "esp-driver"
           and during_job["label"] == "cài driver board ESP32"
           and all(o.get("busy") is True and o["ok"] is False and "Đang cài driver board ESP32 — chờ xong" in o["log"] for o in others)
           and boom and free_again == {"ok": True} and sysinfo.current_job() is None
           and '"job": current_job()' in __import__("inspect").getsource(sysinfo.overview),
           "một việc cài / gỡ một lúc: đang cài thì cài / gỡ / cài thư viện khác bị từ chối ngay (busy, nói đang làm gì); lỗi giữa chừng vẫn mở khoá; "
           "trang Hệ thống biết việc đang chạy (overview.job)", (during_job, others))
        # gỡ tesseract: đúng trình quản lý gói đã cài nó; cài kiểu khác → đưa lệnh, không chạy
        import ocr as _ocr
        real_ft, real_rm, real_run2 = _ocr.find_tesseract, sysinfo._tesseract_removable, sysinfo._run
        ran_t = []
        try:
            sysinfo._run = lambda cmd, timeout=0: (ran_t.append(" ".join(cmd)), (1 if "tesseract-lang" in " ".join(cmd) else 0, "out"))[1]
            _ocr.find_tesseract = lambda: "/opt/homebrew/bin/tesseract"
            sysinfo._tesseract_removable = lambda s, p: True
            sysinfo.platform.system = lambda: "Darwin"
            t_mac = sysinfo.tool_uninstall("tesseract")
            sysinfo.platform.system = lambda: "Windows"
            t_win = sysinfo.tool_uninstall("tesseract")
            sysinfo._tesseract_removable = lambda s, p: False
            t_manual = sysinfo.tool_uninstall("tesseract")
            _ocr.find_tesseract = lambda: None
            t_none = sysinfo.tool_uninstall("tesseract")
            t_other = sysinfo.tool_uninstall("firmware")
        finally:
            _ocr.find_tesseract, sysinfo._tesseract_removable, sysinfo._run = real_ft, real_rm, real_run2
            sysinfo.platform.system = lambda: "Windows"
        real_which = sysinfo.shutil.which
        with tempfile.TemporaryDirectory() as bdir:
            cell = os.path.join(bdir, "Cellar", "tesseract", "5.5.1", "bin")
            os.makedirs(cell)
            os.makedirs(os.path.join(bdir, "bin"))
            open(os.path.join(cell, "tesseract"), "w").close()
            try:                                       # Windows: tạo symlink cần quyền admin / Developer Mode → bỏ phần đó
                os.symlink(os.path.join(cell, "tesseract"), os.path.join(bdir, "bin", "tesseract"))
                linked = True
            except OSError:
                linked = False
                open(os.path.join(bdir, "bin", "tesseract"), "w").close()
                print("  (bỏ qua kiểm tesseract qua symlink của brew: máy này không cho tạo symlink)")
            open(os.path.join(bdir, "bin", "tesseract-src"), "w").close()
            try:
                sysinfo.shutil.which = lambda n: "/x/" + n
                rm = [sysinfo._tesseract_removable("Darwin", os.path.join(bdir, "bin", "tesseract")),
                      sysinfo._tesseract_removable("Darwin", os.path.join(bdir, "bin", "tesseract-src")),
                      sysinfo._tesseract_removable("Windows", "C:\\Program Files\\Tesseract-OCR\\tesseract.exe"),
                      sysinfo._tesseract_removable("Linux", "/usr/bin/tesseract")]
                sysinfo.shutil.which = lambda n: None
                rm.append(sysinfo._tesseract_removable("Darwin", os.path.join(bdir, "bin", "tesseract")))
            finally:
                sysinfo.shutil.which = real_which
        ok(t_mac["ok"] is True and ran_t[:2] == ["brew uninstall tesseract-lang", "brew uninstall tesseract"]
           and t_win["ok"] is True and ran_t[2] == "winget uninstall --id UB-Mannheim.TesseractOCR -e --silent --accept-source-agreements" and len(ran_t) == 3
           and t_manual.get("manual") is True and "winget uninstall" in t_manual["cmd"] and t_none["ok"] is False and "chưa cài" in t_none["log"]
           and t_other["ok"] is False and rm == [linked, False, True, False, False],
           "«Gỡ» tesseract: macOS brew (tệp thật nằm trong Cellar; gỡ tesseract-lang trước — chưa cài cũng không sao, kết quả theo lệnh cuối), Windows "
           "winget; tesseract không do "
           "trình quản lý gói cài (hay Linux cần sudo) → đưa lệnh, không chạy; chưa cài / mục khác → từ chối", (ran_t, t_mac, t_manual, rm))
        # mã phần cứng chỉ lấy của board THIẾU driver
        two = sysinfo.parse_usb_serial(mixed)
        ok(sysinfo.hardware_ids(two) == ["usb\\vid_10c4&pid_ea60"] and sysinfo.hardware_ids(sysinfo.parse_usb_serial(one)) == []
           and sysinfo.hardware_ids([dict(d, id=str(d.get("id") or "").lower()) for d in two]) == ["usb\\vid_10c4&pid_ea60"]
           and sysinfo.hardware_ids(two + two) == ["usb\\vid_10c4&pid_ea60"]
           and sysinfo._ps_str("a'b") == "'a''b'" and sysinfo._ps_str("O\u2019Neil") == "'O\u2019\u2019Neil'",
           "mã phần cứng gửi Windows Update: chỉ của board đang thiếu driver (board đã có driver không bị đụng); chuỗi PowerShell thoát nháy đúng",
           sysinfo.hardware_ids(two))
        # cài driver từ thư mục drivers: pnputil chạy với quyền quản trị, TỪNG .inf một, đọc lại mã của từng lần
        infs = [os.path.join(sysinfo.DRIVERS_DIR, "cp210x", "silabser.inf"), os.path.join(sysinfo.DRIVERS_DIR, "ch341 100%", "CH341SER.INF")]
        sysinfo.bundled_drivers = lambda: infs
        plan = [(0, [0, 259]), (0, [3010, 0]), (1223, None), (0, [5, 0]), (0, [0]), (124, None)]
        scripts, pnp_dirs = [], []

        def cmd_path(script):
            """cmd /s /c <chuỗi>: bỏ cặp nháy ngoài cùng, phần còn lại là một đường dẫn trong nháy kép."""
            arg = ps_arg(script, "'/s', '/c',")
            return arg[2:-2] if arg and arg.startswith('""') and arg.endswith('""') else "KHONG-DOC-DUOC"

        def fake_ps(script, timeout=25):
            ran.append(script)
            rc, codes = plan.pop(0)
            if not os.path.isfile(cmd_path(script)):
                scripts.append("")
                return 1, "", ""
            text = open(cmd_path(script), encoding="utf-8").read()
            scripts.append(text)
            pnp_dirs.append(os.path.dirname(cmd_path(script)))
            m = re.search(r'>> "([^"]+result\.log)"', text)
            if codes is not None and m:
                with open(m.group(1).replace("%%", "%"), "w", encoding="utf-8") as f:
                    f.write("".join("Driver package added.\nIPF-RC=%d\n" % c for c in codes))
            return rc, "chữ của powershell", ""
        sysinfo._powershell = fake_ps
        sysinfo.tempfile.mkdtemp = lambda *a, **k: real_mkdtemp(prefix=tricky)
        res = [sysinfo.tool_install("esp-driver") for _ in range(6)]
        sysinfo.tempfile.mkdtemp = real_mkdtemp
        pnp_kept = [d for d in pnp_dirs if os.path.isdir(d)]
        for d in pnp_kept:
            shutil.rmtree(d, ignore_errors=True)
        scripts += [""] * (1 - len(scripts))
        lines = [l for l in scripts[0].splitlines() if l.startswith("pnputil")]
        ok([r["ok"] for r in res] == [True, True, False, False, False, False] and "quá 5 phút" in res[5]["log"] and pnp_kept == pnp_dirs[5:]
           and len(pnp_dirs) == 6 and "khởi động lại" in res[1]["log"] and "quyền quản trị" in res[2]["log"] and "[5, 0]" in res[3]["log"]
           and "[0]" in res[4]["log"] and "-Verb RunAs" in ran[0] and len(lines) == 2 and scripts[0].splitlines()[:2] == ["@echo off", "chcp 65001 >nul"]
           and all(l.startswith('pnputil /add-driver "%s" /install >> ' % p.replace("%", "%%")) for l, p in zip(lines, infs)) and "/subdirs" not in scripts[0] and "*.inf" not in scripts[0]
           and "mã trả về: 0" in res[0]["log"] and all(tricky in cmd_path(s) for s in ran) and tricky.replace("%", "%%") in scripts[0],
           "«Cài driver»: pnputil /add-driver <từng tệp .inf> /install với quyền quản trị (tệp lệnh đọc theo UTF-8 — tên người dùng có dấu không hỏng đường dẫn; "
           "đường dẫn có nháy / dấu cách + ngoặc / % vẫn đúng); "
           "mọi tệp trả 0 / 259 / 3010 = xong (3010 nhắc khởi động lại); từ chối quyền, "
           "một tệp lỗi, hoặc thiếu kết quả của một tệp → không báo xong; quá giờ → câu riêng, để nguyên thư mục tạm", [r["log"][:90] for r in res[2:]])
        ap = sysinfo.tool_install("apple-usb")
        ok(opened[-1] == sysinfo.APPLE_STORE and "ProductId=9NP83LWLPZ9K" in sysinfo.APPLE_STORE and ap.get("manual") is True and ap["ok"] is False and "Apple Devices" in ap["log"]
           and sysinfo.tool_install("firmware")["ok"] is False and sysinfo.tool_install("arduino-cli")["ok"] is False,
           "«Mở Microsoft Store»: mở đúng trang Apple Devices, báo còn bước làm tay; mục không có gì để cài thì từ chối")
        # hỏi Windows: chỉ đọc stdout (stderr của PowerShell có thể mang dòng tiến độ), mã thoát khác 0 → «không hỏi được»
        sysinfo.windows_usb_serial = real["windows_usb_serial"]
        asked = []
        sysinfo._powershell = lambda script, timeout=25: (asked.append(script), (0, one, "#< CLIXML <Objs>Preparing modules for first use.</Objs>"))[1]
        via_ps = sysinfo.windows_usb_serial()
        sysinfo._powershell = lambda script, timeout=25: (1, "", "powershell: not found")
        ps_down = sysinfo.windows_usb_serial()
        ok(via_ps and via_ps[0]["chip"] == "CP2102" and via_ps[0]["problem"] == 0 and ps_down is None and "Win32_PnPEntity" in asked[0] and "ConvertTo-Json" in asked[0],
           "hỏi Windows về thiết bị USB: đọc riêng stdout (dòng tiến độ ở stderr không làm hỏng kết quả); PowerShell lỗi → báo «không hỏi được», không báo bừa", (via_ps, ps_down))
        # thư mục drivers thật: bỏ bản cho Windows 9x, mỗi tên tệp lấy một bản (bản nằm nông nhất)
        sysinfo.bundled_drivers = real["bundled_drivers"]
        with tempfile.TemporaryDirectory() as dd:
            sysinfo.DRIVERS_DIR = dd
            for rel in ("cp210x/silabser.inf", "ch341/CH341SER/CH341SER.INF", "ch341/CH341SER/WIN 1X/CH341SER.INF", "ch341/CH341SER/WIN 9X/CH341SER.INF", "ch341/doc.txt"):
                os.makedirs(os.path.dirname(os.path.join(dd, rel)), exist_ok=True)
                open(os.path.join(dd, rel), "w").close()
            found = [os.path.relpath(p, dd).replace(os.sep, "/") for p in sysinfo.bundled_drivers()]
            sysinfo.DRIVERS_DIR = os.path.join(dd, "khong-co")
            empty_kit = sysinfo.bundled_drivers()
        ok(sorted(found, key=str.lower) == ["ch341/CH341SER/CH341SER.INF", "cp210x/silabser.inf"] and empty_kit == [],
           "thư mục drivers: lấy đúng một tệp .inf cho mỗi driver (bỏ thư mục Windows 9x và bản lặp nằm sâu hơn); không có thư mục thì coi như không có driver", found)
        # pip: cài từ wheel kèm theo trước, không được mới lên mạng
        sysinfo.platform.system = real_sys
        ran.clear(); codes = [0]
        sysinfo._run = lambda cmd, timeout=0: (ran.append(cmd), (codes.pop(0), "log"))[1]
        sysinfo.wheel_dir = lambda: "/noi/co/wheels"
        p1 = sysinfo.pip_install(["pyserial"])
        first = list(ran[0])
        ran.clear(); codes = [1, 0]
        p2 = sysinfo.pip_install(["pyserial"])
        second = [list(c) for c in ran]
        ran.clear(); codes = [0]
        sysinfo.wheel_dir = lambda: None
        p3 = sysinfo.pip_install(["pyserial"])
        ok(p1["ok"] and "--no-index" in first and first[first.index("--find-links") + 1] == "/noi/co/wheels" and first[-1] == "pyserial" and "không cần mạng" in p1["log"]
           and p2["ok"] and len(second) == 2 and "--no-index" in second[0] and "--no-index" not in second[1] and "thử tải từ mạng" in p2["log"]
           and p3["ok"] and len(ran) == 1 and "--no-index" not in ran[0],
           "«Cài» thư viện: lấy từ bộ wheel kèm bản cài trước (không cần mạng); bộ đó không có / không đủ thì mới tải từ mạng")
    finally:
        sysinfo.tempfile.mkdtemp = real_mkdtemp
        for k, v in real.items():
            setattr(sysinfo, k, v)
        sysinfo.platform.system = real_sys
    with tempfile.TemporaryDirectory() as td:
        real_root = sysinfo.ROOT
        try:
            sysinfo.ROOT = td
            none = sysinfo.wheel_dir()
            os.makedirs(os.path.join(td, "wheels")); open(os.path.join(td, "wheels", "a-1-py3-none-any.whl"), "w").close()
            win_dir = sysinfo.wheel_dir()
            os.remove(os.path.join(td, "wheels", "a-1-py3-none-any.whl"))
            empty = sysinfo.wheel_dir()
        finally:
            sysinfo.ROOT = real_root
        ok(none is None and win_dir == os.path.join(td, "wheels") and empty is None,
           "tìm bộ wheel kèm theo ở <thư mục cài>/wheels; không có thư mục / thư mục rỗng (chạy từ mã nguồn) thì coi như không có")
    import ocr
    real_which, real_isfile, real_name, real_env = ocr.shutil.which if hasattr(ocr, "shutil") else None, os.path.isfile, os.name, dict(os.environ)
    import shutil as _sh
    rw = _sh.which
    try:
        _sh.which = lambda n: None
        ocr.os.name = "nt"
        os.environ["ProgramFiles"] = "C:\\PF"
        want = os.path.join("C:\\PF", "Tesseract-OCR", "tesseract.exe")
        os.path.isfile = lambda p: p == want
        found_win = ocr.find_tesseract()

        class _Py:
            class pytesseract:
                tesseract_cmd = "tesseract"

            @staticmethod
            def get_tesseract_version():
                return "5"
        usable = ocr.usable_tesseract(_Py)
        set_cmd = _Py.pytesseract.tesseract_cmd
        os.path.isfile = lambda p: False
        missing = ocr.find_tesseract()
    finally:
        _sh.which, os.path.isfile, ocr.os.name = rw, real_isfile, real_name
        os.environ.clear(); os.environ.update(real_env)
    ok(found_win == want and usable is _Py and set_cmd == want and missing is None,
       "tesseract trên Windows: tìm thẳng ở chỗ cài mặc định (Program Files\\Tesseract-OCR) khi không có trong PATH, và chỉ đường dẫn đó cho pytesseract")
    real_sys = sysinfo.platform.system          # nhánh «không phải Windows» (câu cố định) — không phụ thuộc board đang cắm ở máy chạy test
    sysinfo.platform.system = lambda: "Linux"
    try:
        here_why = sysinfo.why_no_board()
    finally:
        sysinfo.platform.system = real_sys
    ok("cáp" in here_why and "CP2102" in here_why and 'API().esp_why_empty()' in js and "esp_why_empty" in mock_src and "esp_why_empty" in gui_src
       and '"esp_why_empty"' in re.search(r"WEB_SAFE_WITH_CUSTOMERS = frozenset\(\((.*?)\)\)", gui_src, re.S).group(1),
       "quét không ra board nào: backend có sẵn một câu nói rõ nên xem gì (lệnh chỉ đọc, dùng được cả ở chế độ web); giao diện + API giả đều có lệnh đó", here_why[:80])
    if node:
        h8 = """
const els = {};
const $ = (sel) => (els[sel] = els[sel] || { textContent: "" });
let ESP = [], ESP_SCANNED = true, SCANNING = false, asked = 0, reply = { ok: true, note: "CÂU CHẨN ĐOÁN" };
const API = () => ({ esp_why_empty: async () => { asked++; return reply; } });
const tick = () => new Promise(r => setTimeout(r, 5));
%s
%s
(async () => {
  const out = {};
  updateEspSummary(); await tick(); out.empty = [asked, els["#esp-summary"].textContent];
  ESP = [{ flashed: true }]; updateEspSummary(); await tick(); out.found = [asked, els["#esp-summary"].textContent];
  ESP = []; SCANNING = true; updateEspSummary(); await tick(); out.scanning = asked;
  SCANNING = false; ESP_SCANNED = false; updateEspSummary(); await tick(); out.notYet = asked;
  ESP_SCANNED = true; reply = { ok: false, error: "x" }; updateEspSummary(); await tick(); out.failed = [asked, els["#esp-summary"].textContent];
  process.stdout.write(JSON.stringify(out));
})();
""" % (function_source(js, "updateEspSummary"), "async " + function_source(js, "explainNoBoard"))
        r8 = nodejs.run([node, "-e", h8], capture_output=True, text=True, timeout=30)
        g8 = json.loads(r8.stdout) if r8.returncode == 0 and r8.stdout else {}
        ok(g8.get("empty") == [1, "CÂU CHẨN ĐOÁN"] and g8.get("found") == [1, "Tìm thấy 1 board trên USB."] and g8.get("scanning") == 1 and g8.get("notYet") == 1
           and (g8.get("failed") or [0, ""])[0] == 2 and "Không thấy board nào" in g8["failed"][1],
           "trang «Quản lý ESP32»: quét XONG mà không có board → hiện câu chẩn đoán ngay tại đó; có board / đang quét / chưa quét lần nào thì không hỏi; hỏi lỗi thì giữ câu mặc định",
           g8 or r8.stderr[-300:])
    tool_keys = set(re.findall(r"\bt\.([a-z_]+)\b", function_source(js, "renderOverview")))
    mock_tools = re.search(r"tools: \[\n(.*?)\n    \],", mock_src, re.S).group(1)
    ok(tool_keys <= KEYS and {"title", "note", "action", "optional"} <= tool_keys and all(k + ":" in mock_tools for k in KEYS)
       and 'data-tool="${esc(t.name)}" data-title="${esc(t.title || t.name)}"${lock}>${runs("install", t.name) ? spin("cài") : esc(t.action)}' in js
       and "tools_total" not in js and "tools_total" not in mock_src,
       "trang Hệ thống + API giả dùng đúng các khoá backend trả; chữ trên nút lấy từ backend («Cài driver», «Mở Microsoft Store»…)", sorted(tool_keys - KEYS))
    if node:
        h7 = """
const els = {};
const $ = (sel) => (els[sel] = els[sel] || { innerHTML: "", onclick: null });
const $$ = () => [];
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
let OV_JOB = null, OV_JOB_POLL = null, polls = 0;
const loadOverview = () => {}, setTimeout = () => ++polls, clearTimeout = () => {}, loadCleanup = () => {};
%s
%s
const sys = { os: "Windows", os_version: "11", arch: "AMD64", python: "3.12.7", python_ok: true, venv: "C:/x/.venv", has_winget: true, ocr: "RapidOCR" };
const row = (name, ok, extra) => Object.assign({ name, title: "T-" + name, desc: "D-" + name, ok, optional: false, note: "N-" + name, action: "", cmd: "" }, extra || {});
const draw = (tools) => { renderOverview({ system: sys, packages: [], tools, pkgs_ok: 0, pkgs_total: 0, tools_missing: 0 }); return els["#ov-body"].innerHTML; };
const part = (html, name) => { const i = html.indexOf("T-" + name); return html.slice(html.lastIndexOf("ready-item", i), html.indexOf("</div>\\n    </div>", i)); };
const html = draw([row("fw", true), row("drv", false, { action: "Cài driver" }), row("cable", null), row("tess", false, { optional: true, action: "Cài", cmd: "winget install X" }), row("apple", false, { action: "Mở Microsoft Store", cmd: "https://apps" })]);
const out = { missing: /thiếu 2/.test(html), full: /Đủ/.test(draw([row("fw", true), row("cable", null), row("tess", false, { optional: true })])) };
for (const n of ["fw", "drv", "cable", "tess", "apple"]) { const p = part(html, n);
  out[n] = { ico: (p.match(/ready-ico ([a-z]*)">(.)/) || []).slice(1), btn: (p.match(/data-tool="([^"]*)" data-title="[^"]*">([^<]*)</) || []).slice(1), copy: /data-copy=/.test(p), note: p.includes("N-" + n), pill: (p.match(/class="pill [a-z]+">([^<]*)</) || [])[1] || "" }; }
// nút «Gỡ» (mục đã cài có `uninstall`) + khoá mọi nút khi đang cài / gỡ
const set = [row("fw", true), row("drv", true, { uninstall: "Gỡ driver" }), row("tess", false, { optional: true, action: "Cài", cmd: "winget install X" })];
const idle = draw(set);
out.idle = { un: (idle.match(/data-untool="([^"]*)" data-title="[^"]*">([^<]*)</) || []).slice(1), disabled: (idle.match(/ disabled/g) || []).length, bar: idle.includes("tạm khoá"), polls };
OV_JOB = { kind: "install", name: "tess", label: "cài «Mục A»" };
const inst = draw(set);
out.installing = { disabled: (inst.match(/ disabled title="Đang cài «Mục A» — chờ xong rồi bấm"/g) || []).length, spin: part(inst, "tess").includes("Đang cài…"),
  unSpin: part(inst, "drv").includes("Đang gỡ…"), bar: /Công cụ hệ thống<\/h5>\s*<span class="pill warn ov-job"[^>]*><span class="spinner"[^<]*<\/span>\s*Đang cài «Mục A»<\/span>/.test(inst), polls };
OV_JOB = { kind: "uninstall", name: "drv", label: "gỡ «Mục B»" };
const un = draw(set); out.uninstalling = { spin: part(un, "drv").includes("Đang gỡ…"), tessSpin: part(un, "tess").includes("Đang cài…"), disabled: (un.match(/ disabled/g) || []).length };
OV_JOB = null;
const RJ = { system: sys, packages: [{ name: "pyserial", desc: "x", ok: false }], tools: set, pkgs_ok: 0, pkgs_total: 1, tools_missing: 0,
  job: { kind: "install", name: "pip", label: "cài thư viện Python", detail: "CHI TIET" } };
renderOverview(RJ); const pollsStale = polls;                       // vẽ lại bản cũ (lúc bắt đầu tải) → không hẹn hỏi lại
const ext = (() => { renderOverview(RJ, true); return els["#ov-body"].innerHTML; })();
out.backendJob = { disabled: (ext.match(/ disabled/g) || []).length, bar: /Thư viện Python[^]*?<span class="pill warn ov-job"[^>]*>[^]*?Đang cài thư viện Python<\/span>/.test(ext.split("Công cụ hệ thống")[0]),
  allBtn: ext.includes("btn-pip-all"), polls, pollsStale, pollSet: OV_JOB_POLL !== null, detail: ext.includes('title="CHI TIET"'), wrap: ext.includes("pill warn ov-job") };
process.stdout.write(JSON.stringify(out));
""" % (function_source(js, "osIcon"), function_source(js, "renderOverview"))
        r7 = nodejs.run([node, "-e", h7], capture_output=True, text=True, timeout=30)
        g7 = json.loads(r7.stdout) if r7.returncode == 0 and r7.stdout else {}
        ok(g7.get("fw") == {"ico": ["ok", "✓"], "btn": [], "copy": False, "note": True, "pill": "sẵn sàng"}
           and g7.get("drv") == {"ico": ["bad", "✕"], "btn": ["drv", "Cài driver"], "copy": False, "note": True, "pill": ""}
           and g7.get("cable") == {"ico": ["", "–"], "btn": [], "copy": False, "note": True, "pill": "chưa rõ"}
           and g7.get("tess") == {"ico": ["", "–"], "btn": ["tess", "Cài"], "copy": True, "note": True, "pill": ""}
           and g7.get("apple") == {"ico": ["bad", "✕"], "btn": ["apple", "Mở Microsoft Store"], "copy": True, "note": True, "pill": ""}
           and g7.get("missing") is True and g7.get("full") is True
           and g7.get("idle") == {"un": ["drv", "Gỡ driver"], "disabled": 0, "bar": False, "polls": 0}
           and g7.get("installing") == {"disabled": 2, "spin": True, "unSpin": False, "bar": True, "polls": 0}
           and g7.get("uninstalling") == {"spin": True, "tessSpin": False, "disabled": 2}
           and g7.get("backendJob") == {"disabled": 3, "bar": True, "allBtn": False, "polls": 1, "pollsStale": 0, "pollSet": True, "detail": True, "wrap": True}
           and "z-index: 3200;" in open(os.path.join(app_dir, "web", "style.css"), encoding="utf-8").read().split("#toasts {", 1)[1].split("}", 1)[0]
           and '#modal.modal-overlay { z-index: 3100; }' in open(os.path.join(app_dir, "web", "style.css"), encoding="utf-8").read(),
           "vẽ trang Hệ thống: ✓ sẵn sàng · ✕ thiếu thứ BẮT BUỘC (kèm nút đúng chữ) · «–» cho thứ tuỳ chọn / chưa kết luận được; câu tình trạng luôn hiện; đếm «thiếu N» chỉ tính thứ bắt buộc · "
           "mục đã cài mà gỡ được → nút «Gỡ…» · đang cài / gỡ → MỌI nút cài / gỡ bị khoá, nút đang chạy hiện «Đang cài… / Đang gỡ…», đầu THẺ liên quan "
           "báo việc đang chạy (không chèn dải đẩy trang xuống); việc do lần mở trước bấm (backend báo) cũng khoá + tự hỏi lại tới khi xong · hộp nhập "
           "(askForm) nằm TRÊN các hộp khác (mở «Gán board» từ «Kiểm tra iPhone»)",
           g7 or r7.stderr[-400:])

    if node:
        h10 = """
const els = {}, calls = [], toasts = [], confirms = [], logs = [];
const $ = (sel) => (els[sel] = els[sel] || { innerHTML: "", textContent: "", hidden: true, scrollTop: 0, scrollHeight: 0 });
let OV_JOB = null, OV_LAST = { tag: "cu" }, renders = [], loads = 0, answer = true, release = null, reply = { ok: true, log: "XONG" };
const renderOverview = (r) => renders.push(OV_JOB ? OV_JOB.label : "-");
const loadOverview = (fresh) => { loads++; return Promise.resolve(); };
const toast = (m, k) => toasts.push([m, k || ""]);
const confirmBox = async (m) => { confirms.push(m); return answer; };
const tick = () => new Promise(r => setTimeout(r, 5));
const API = () => new Proxy({}, { get: (_, name) => (...a) => { calls.push([name, ...a]); return new Promise(res => { release = () => res(reply); }); } });
%s
%s
%s
%s
%s
(async () => {
  const out = {};
  const p = installTool("esp-driver", "Driver board", "Cài driver");
  out.during = [OV_JOB && OV_JOB.label, renders.slice()];
  await installTool("tesseract", "tesseract", "Cài"); await uninstallTool("esp-driver", "Driver board", "Gỡ driver"); await installPip("all");
  out.blocked = [calls.length, toasts.slice(), confirms.length];
  release(); await p;
  out.after = [OV_JOB, loads, toasts.slice(-1)[0], els["#ov-log"].textContent];
  toasts.length = 0; calls.length = 0; answer = false;
  await uninstallTool("esp-driver", "Driver board", "Gỡ driver"); out.cancel = [calls.length, confirms.length, OV_JOB];
  answer = true; reply = { ok: true, log: "DA GO" };
  const q = uninstallTool("esp-driver", "Driver board", "Gỡ driver"); await tick(); out.unJob = OV_JOB && [OV_JOB.kind, OV_JOB.name]; release(); await q;
  out.un = [calls.slice(), toasts.slice(-1)[0], confirms.slice(-1)[0]];
  reply = { ok: false, busy: true, log: "Đang cài tesseract — chờ xong rồi bấm lại." }; toasts.length = 0;
  const b = installTool("esp-driver", "Driver board", "Cài driver"); release(); await b; out.busy = toasts.slice();
  reply = null; const n = installTool("esp-driver", "Driver board", "Cài driver"); release(); await n; out.nullReply = [OV_JOB, toasts.slice(-1)[0]];
  process.stdout.write(JSON.stringify(out)); process.exit(0);
})();
""" % (function_source(js, "logOv") + "\n" + holds_source(js, "const SCAN_MAX_MS = 45000, busy = () => {};"), "async " + function_source(js, "runOvJob"), function_source(js, "installPip"),
       function_source(js, "installTool"), "async " + function_source(js, "uninstallTool"))
        r10 = nodejs.run([node, "-e", h10], capture_output=True, text=True, timeout=30)
        g10 = json.loads(r10.stdout) if r10.returncode == 0 and r10.stdout else {}
        ok(g10.get("during") == ["cài «Driver board»", ["cài «Driver board»"]]
           and g10.get("blocked") == [1, [["Đang cài «Driver board» — chờ xong rồi bấm", "warn"]] * 3, 0]
           and g10.get("after") == [None, 1, ["Cài xong", "ok"], "— Driver board: Cài driver…\nXONG\n"]
           and g10.get("cancel") == [0, 1, None] and g10.get("unJob") == ["uninstall", "esp-driver"]
           and (g10.get("un") or [[]])[0] == [["sys_uninstall_tool", "esp-driver"]] and g10["un"][1] == ["Gỡ xong", "ok"]
           and "Gỡ khỏi máy này?" in g10["un"][2] and "Driver board" in g10["un"][2] and "MỌI board ESP32 đang cắm sẽ mất cổng COM" in g10["un"][2]
           and g10.get("busy") == [["Đang cài tesseract — chờ xong rồi bấm lại.", "warn"]]
           and (g10.get("nullReply") or [1])[0] is None and g10["nullReply"][1] == ["Chưa cài được — xem nhật ký bên dưới", "bad"],
           "trang Hệ thống, bấm cài / gỡ: khoá MỌI nút ngay (vẽ lại với việc đang chạy); bấm thêm (cài khác, gỡ, cài thư viện) khi chưa xong → chỉ báo "
           "«Đang … — chờ xong», không gọi backend, không hỏi xác nhận; xong → mở khoá + kiểm lại + báo; «Gỡ» hỏi xác nhận trước (huỷ → không làm gì); "
           "backend báo bận → báo vàng, không báo «chưa cài được»", g10 or r10.stderr[-400:])

    # thẻ «Cài đặt → Gateway»: tình trạng + nút sửa dùng chính hộp của nút «Gateway» ở trang nhóm
    if node:
        h11 = """
const els = {};
const $ = (sel) => (els[sel] = els[sel] || { innerHTML: "", className: "", onclick: null });
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
const gatewaySettings = () => "HOP";
let GW = {};
%s
%s
const look = () => ({ text: (els["#gwcfg-body"].innerHTML.match(/<b>([^<]*)<\\/b>/) || [])[1], dot: els["#gw-dot"].className, tab: els["#gw-dot-tab"].className,
  btn: (els["#gwcfg-body"].innerHTML.match(/id="btn-gwcfg-edit">([^<]*)</) || [])[1], edit: els["#btn-gwcfg-edit"].onclick === gatewaySettings,
  pools: /Pool<\\/span><span>A, B</.test(els["#gwcfg-body"].innerHTML), hint: els["#gwcfg-body"].innerHTML.includes("gwt_ab12…") });
const out = {};
GW = { url: "", has_key: false, ok: null, pools: [] }; setGwState(); out.none = look();
GW = { url: "https://gw.example.com", has_key: true, key_hint: "gwt_ab12…", ok: null, pools: [] }; setGwState(); out.checking = look();
GW.ok = true; GW.pools = [{ code: "a", name: "A" }, { code: "b", name: "B" }]; setGwState(); out.ok = look();
GW.ok = false; GW.error = "khoá sai"; GW.pools = []; setGwState(); out.bad = look();
GW = { url: "https://gw.example.com/<x>", has_key: true, key_hint: "gwt_ab12…", key: "gwt_BIMAT", ok: true,
       pools: [{ code: "a", name: "A<b>", active: false }] }; setGwState();
out.safe = { esc: !els["#gwcfg-body"].innerHTML.includes("<x>") && !els["#gwcfg-body"].innerHTML.includes("A<b>"), noKey: !els["#gwcfg-body"].innerHTML.includes("BIMAT"),
  paused: els["#gwcfg-body"].innerHTML.includes("A&lt;b> (tạm dừng)") };
GW = { ok: null, pools: [{ code: "c", name: "CU" }], url: "https://gw.example.com", has_key: true }; setGwState();
out.checkingHidesPools = !els["#gwcfg-body"].innerHTML.includes("CU");
GW = {}; setGwState(); out.empty = look();
process.stdout.write(JSON.stringify(out));
""" % (function_source(js, "setGwState"), function_source(js, "renderGatewayCfg"))
        r11 = nodejs.run([node, "-e", h11], capture_output=True, text=True, timeout=30)
        g11 = json.loads(r11.stdout) if r11.returncode == 0 and r11.stdout else {}
        html_src = open(os.path.join(app_dir, "web", "index.html"), encoding="utf-8").read()
        ok(g11.get("none") == {"text": "Chưa nối web nạp — kịch bản nhận đơn chưa lấy được đơn.", "dot": "gw-dot ", "tab": "gw-dot ", "btn": "Nối web nạp",
                               "edit": True, "pools": False, "hint": False}
           and g11.get("checking", {}).get("text") == "Đang kiểm tra kết nối…" and g11["checking"]["btn"] == "Sửa kết nối" and g11["checking"]["hint"] is True
           and g11.get("ok") == {"text": "Đã nối — web nạp có 2 pool.", "dot": "gw-dot ok", "tab": "gw-dot ok", "btn": "Sửa kết nối", "edit": True, "pools": True, "hint": True}
           and g11.get("bad", {}).get("text") == "Không nối được: khoá sai" and g11["bad"]["dot"] == "gw-dot bad" and g11["bad"]["tab"] == "gw-dot bad"
           and g11.get("safe") == {"esc": True, "noKey": True, "paused": True} and g11.get("checkingHidesPools") is True
           and (g11.get("empty") or {}).get("text") == "Chưa nối web nạp — kịch bản nhận đơn chưa lấy được đơn." and g11["empty"]["btn"] == "Nối web nạp"
           and 'data-view="gateway">Web nạp' in html_src and 'id="view-gateway"' in html_src and 'id="btn-gw-settings"' in html_src
           and re.search(r'\$\("#btn-gw-settings"\)\.onclick = \(\) => showView\("gateway"\)', js)
           and 'else if (id === "view-gateway") loadGateway();' in function_source(js, "refreshCurrentView")
           and "if (seq !== GW_SEQ) return;" in function_source(js, "loadGateway"),
           "«Cài đặt → Gateway»: thấy được tình trạng (chưa nối / đang kiểm tra / đã nối + pool, pool tạm dừng ghi rõ / lỗi), địa chỉ, gợi ý khoá "
           "(không bao giờ hiện khoá đầy đủ; chữ lạ được thoát); nút «Nối gateway / Sửa kết nối» mở hộp cấu hình; nút «Gateway» ở trang nhóm dẫn "
           "tới đây (như Telegram / AI); «Nạp lại» / tự đọc lại ở trang này kiểm lại gateway (không quét board); lượt kiểm cũ về muộn không đè "
           "lượt mới; chấm màu ở thẻ con đổi cùng chấm ở trang nhóm", g11 or r11.stderr[-300:])

    # «Luật luôn bật» trong trình sửa kịch bản: vẽ, sửa ghi thẳng vào sc.rules, thêm / xoá; vẽ không làm «có thay đổi» giả
    if node:
        h12 = """
const els = {}, dirty = [];
const $ = (sel) => (els[sel] = els[sel] || { innerHTML: "", textContent: "", hidden: true, open: false, oninput: null, onclick: null });
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;");
const updateDirty = () => dirty.push(1);
let SC = null; const currentScript = () => SC;
%s
%s
%s
const row = (i) => ({ dataset: { ri: String(i) } });
const input = (i, k, v) => els["#rules-list"].oninput({ target: { dataset: { rk: k }, value: v, closest: () => row(i) } });
const out = {};
SC = { id: "a", name: "A", steps: [] };
renderRules(); out.empty = [els["#script-rules"].hidden, els["#rules-count"].textContent, "rules" in SC, dirty.length];
addRule(); out.added = [SC.rules.length, els["#script-rules"].open, (els["#rules-list"].innerHTML.match(/data-rk=/g) || []).length, dirty.length];
input(0, "text", "Update Available"); input(0, "tap", "Update"); input(0, "then_max", "99999");
out.edited = JSON.parse(JSON.stringify(SC.rules));
SC.rules.push({ text: "A<b>\\"c", tap: "" }); renderRules();
out.escaped = !els["#rules-list"].innerHTML.includes("A<b>") && els["#rules-list"].innerHTML.includes("A&lt;b>&quot;c");
els["#rules-list"].onclick({ target: { closest: () => ({ dataset: { rdel: "0" } }) } });
out.deleted = [SC.rules.length, SC.rules[0].text];
els["#rules-list"].onclick({ target: { closest: () => ({ dataset: { rdel: "0" } }) } });
out.allGone = ["rules" in SC, els["#rules-count"].textContent];
// luật có tuỳ chọn không có ô sửa riêng (lướt trong hộp / tích ô / trước khi mua): hiện để biết, sửa ô khác vẫn GIỮ nguyên các trường đó
SC = { id: "b", name: "B", steps: [], rules: [{ text: "Purpose of Data Processing", tap: "Consent", scroll: "up", scroll_max: 8, check: "I consent", tap_retry: 3 },
                                              { text: "Show Ad Rewards", tap: "Show", before_buy: true }, { text: "OK|0K", tap: "OK|0K", in_nav: true }] };
renderRules(); input(0, "tap", "Consent");
out.extras = [JSON.parse(JSON.stringify(SC.rules)), els["#rules-list"].innerHTML.includes("tích ô «I consent» trước"),
              els["#rules-list"].innerHTML.includes("chạy cả ngay trước lần mua đầu tiên"), els["#rules-list"].innerHTML.includes("chỉ ở chặng «Vào danh sách gói»")];
SC = null; renderRules(); out.noScript = els["#script-rules"].hidden;
process.stdout.write(JSON.stringify(out));
""" % (function_source(js, "ruleExtra"), function_source(js, "renderRules"), function_source(js, "addRule"))
        r12 = nodejs.run([node, "-e", h12], capture_output=True, text=True, timeout=30)
        g12 = json.loads(r12.stdout) if r12.returncode == 0 and r12.stdout else {}
        sel_src = function_source(js, "selectGroup")
        ok(g12.get("empty") == [False, "· chưa có", False, 0] and g12.get("added") == [1, True, 4, 1]
           and g12.get("edited") == [{"text": "Update Available", "tap": "Update", "then_max": 1800}] and g12.get("escaped") is True
           and g12.get("deleted") == [1, 'A<b>"c'] and g12.get("allGone") == [False, "· chưa có"] and g12.get("noScript") is True
           and "if (Array.isArray(x.rules) && x.rules.length) one.rules" in sel_src and "renderRules();" in function_source(js, "setGroupSub")
           and '$("#btn-rule-add").onclick = addRule;' in js
           and g12.get("extras") == [[{"text": "Purpose of Data Processing", "tap": "Consent", "scroll": "up", "scroll_max": 8, "check": "I consent",
                                       "tap_retry": 3}, {"text": "Show Ad Rewards", "tap": "Show", "before_buy": True},
                                      {"text": "OK|0K", "tap": "OK|0K", "in_nav": True}], True, True, True],
           "trình sửa kịch bản → «Luật luôn bật»: vẽ không thêm khoá rỗng (không «thay đổi chưa lưu» giả); «Thêm luật» mở mục + thêm một hàng; sửa ô "
           "ghi thẳng vào kịch bản (chờ tối đa 1800 giây); chữ lạ được thoát; xoá hết thì bỏ khoá; nạp nhóm giữ nguyên luật khi lưu lại", g12 or r12.stderr[-300:])

    print("== 16. Lỗi gặp khi thử trên máy Windows thật ==")
    # (a) thư mục tạm dùng chung với tiến trình nâng quyền: mkdtemp (người khác không sửa được run.cmd) + tệp nhật ký TẠO SẴN bằng quyền thường
    seen_at_call, mk = {}, []
    real_ps2, real_bd, real_mkdtemp = sysinfo._powershell, sysinfo.bundled_drivers, sysinfo.tempfile.mkdtemp

    def spy_ps(script, timeout=25):
        m = re.search(r'""([^"]+run\.cmd)""', script)
        m = m and re.search(r'>> "([^"]+result\.log)"', open(m.group(1), encoding="utf-8").read())
        if not m:
            return 1, "", ""
        log = m.group(1)
        seen_at_call.update(exists=os.path.isfile(log), size=os.path.getsize(log) if os.path.isfile(log) else -1, dir=os.path.dirname(log))
        with open(log, "a", encoding="utf-8") as f:
            f.write("Driver package added successfully.\nIPF-RC=0\n")
        return 0, "", ""
    try:
        sysinfo._powershell, sysinfo.bundled_drivers = spy_ps, lambda: [os.path.join(sysinfo.DRIVERS_DIR, "cp210x", "silabser.inf")]
        sysinfo.tempfile.mkdtemp = lambda *a, **k: (mk.append(k.get("prefix")), real_mkdtemp(*a, **k))[1]
        res_a = sysinfo.install_drivers()
    finally:
        sysinfo._powershell, sysinfo.bundled_drivers, sysinfo.tempfile.mkdtemp = real_ps2, real_bd, real_mkdtemp
    ok(mk == ["ipf_drv_"] and seen_at_call.get("exists") is True and seen_at_call.get("size") == 0 and res_a["ok"] is True
       and "mã trả về: 0" in res_a["log"] and not os.path.exists(seen_at_call.get("dir", "/khong-co")),
       "«Cài driver»: thư mục tạm của Python (mkdtemp — người khác không sửa được run.cmd lúc hộp UAC đang mở); tệp nhật ký được app TẠO SẴN "
       "trước khi chạy tiến trình nâng quyền (chủ tệp là người dùng → đọc lại được — lỗi đã gặp trên máy Windows thật); dọn thư mục sau đó",
       (mk, seen_at_call, res_a.get("log", "")[:80]))
    # thư mục tạm để lại sau lần quá giờ: lần chạy sau dọn cái cũ hơn 6 giờ, để nguyên cái mới (có thể vẫn đang dùng)
    old_d, new_d = real_mkdtemp(prefix="ipf_drv_"), real_mkdtemp(prefix="ipf_drv_")
    os.utime(old_d, (sysinfo.time.time() - sysinfo.STALE_SECS - 60,) * 2)
    sysinfo._sweep_stale()
    swept = (os.path.isdir(old_d), os.path.isdir(new_d))
    shutil.rmtree(old_d, ignore_errors=True)
    shutil.rmtree(new_d, ignore_errors=True)
    ok(swept == (False, True) and "_sweep_stale()" in __import__("inspect").getsource(sysinfo._run_elevated),
       "thư mục tạm để lại sau lần quá giờ được dọn ở lần chạy sau (chỉ cái cũ hơn 6 giờ)", swept)
    # nút «Bật dịch vụ Apple»: chạy tác vụ khởi động của gói Apple Devices rồi chờ tới khi cổng 27015 nghe
    real_listen, real_sleep = sysinfo.usbmuxd_listening, sysinfo.time.sleep
    launched, polls = [], []
    try:
        sysinfo.time.sleep = lambda s: None
        sysinfo._powershell = lambda script, timeout=25: (launched.append(script), (0, "IPF-LAUNCH=ok\n", ""))[1]
        sysinfo.usbmuxd_listening = lambda: (polls.append(1), len(polls) >= 3)[1]
        st_ok = sysinfo.start_apple_service(wait=5)
        sysinfo._powershell = lambda script, timeout=25: (0, "IPF-LAUNCH=err Access is denied.\n", "")
        st_denied = sysinfo.start_apple_service(wait=5)
        sysinfo._powershell = lambda script, timeout=25: (1, "", "powershell: khong chay duoc\nchi tiet")
        st_nops = sysinfo.start_apple_service(wait=5)
        sysinfo._powershell = lambda script, timeout=25: (0, "IPF-LAUNCH=ok", "")
        sysinfo.usbmuxd_listening = lambda: False
        st_never = sysinfo.start_apple_service(wait=0.01)
        # tool_install("apple-usb"): bản Store đã cài mà cổng chưa nghe → bật dịch vụ; chưa cài → mở Store
        real_sys2, real_ai, real_start, real_open = sysinfo.platform.system, sysinfo.apple_installed, sysinfo.start_apple_service, sysinfo._open
        try:
            sysinfo.platform.system = lambda: "Windows"
            sysinfo.start_apple_service = lambda wait=12.0: {"ok": True, "log": "BAT"}
            opened2 = []
            sysinfo._open = lambda url: opened2.append(url)
            sysinfo.apple_installed = lambda: "store"
            via_store_pkg = sysinfo.tool_install("apple-usb")
            sysinfo.apple_installed = lambda: False
            via_none = sysinfo.tool_install("apple-usb")
        finally:
            sysinfo.platform.system, sysinfo.apple_installed, sysinfo.start_apple_service, sysinfo._open = real_sys2, real_ai, real_start, real_open
    finally:
        sysinfo._powershell, sysinfo.usbmuxd_listening, sysinfo.time.sleep = real_ps2, real_listen, real_sleep
    ok(st_ok["ok"] is True and len(polls) == 3 and "Invoke-CommandInDesktopPackage" in launched[0] and "AppleInc.AppleDevices" in launched[0]
       and "AppleMobileDeviceLauncher.exe" in launched[0] and "$ErrorActionPreference = 'Stop'" in launched[0] and "catch {" in launched[0]
       and "Get-AppxPackageManifest" in launched[0] and "-AppId 'App'" not in launched[0]
       and st_denied["ok"] is False and "(Access is denied.)" in st_denied["log"]
       and st_nops["ok"] is False and "powershell: khong chay duoc" in st_nops["log"] and "chi tiet" not in st_nops["log"]
       and st_never["ok"] is False and "Khởi động lại máy" in st_never["log"]
       and via_store_pkg == {"ok": True, "log": "BAT"} and via_none.get("manual") is True and opened2 == [sysinfo.APPLE_STORE],
       "«Bật dịch vụ Apple»: chạy AppleMobileDeviceLauncher trong bối cảnh gói «Apple Devices» (Invoke-CommandInDesktopPackage) rồi chờ cổng 27015 "
       "nghe; bị từ chối / chờ quá lâu → nói rõ và chỉ cách khởi động lại máy; nút trong app gọi đúng việc theo tình trạng (bật dịch vụ / mở Store)",
       (st_ok, st_denied, st_never, via_store_pkg, via_none))
    # (b) Windows chưa có dịch vụ nhận iPhone của Apple → không chạy pymobiledevice3 (mỗi lần ~4 giây)
    import ios as _ios
    spawned = []
    real_run, real_name, real_conn = _ios.subprocess.run, _ios.os.name, _ios.socket.create_connection
    _ios._down_until[0] = 0.0
    try:
        _ios.subprocess.run = lambda *a, **k: (spawned.append(a[0]), type("R", (), {"stdout": "[]"})())[1]
        _ios.os.name = "nt"
        _ios.socket.create_connection = lambda addr, timeout=None: (_ for _ in ()).throw(ConnectionRefusedError())
        win_down = _ios.list_connected()
        n_down = len(spawned)
        probes = []
        _ios.socket.create_connection = lambda addr, timeout=None: (probes.append(addr), (_ for _ in ()).throw(ConnectionRefusedError()))[1]
        _ios.list_connected(); _ios.list_connected()
        cached = len(probes)                                  # trong 5 giây: không dò lại
        fresh_down = _ios.usbmuxd_up(fresh=True)
        fresh_probes = len(probes)
        _ios._down_until[0] = 0.0

        class _Sock:
            def __enter__(self): return self
            def __exit__(self, *a): return False
        seen_addr = []
        _ios.socket.create_connection = lambda addr, timeout=None: (seen_addr.append((addr, timeout)), _Sock())[1]
        win_up = _ios.list_connected()
        n_up = len(spawned)
        _ios.os.name = "posix"
        _ios.socket.create_connection = lambda addr, timeout=None: (_ for _ in ()).throw(AssertionError("macOS không được dò cổng"))
        mac = _ios.list_connected()
        n_mac = len(spawned)
    finally:
        _ios.subprocess.run, _ios.os.name, _ios.socket.create_connection = real_run, real_name, real_conn
    _ios._down_until[0] = 0.0
    ok(win_down == [] and n_down == 0 and win_up == [] and n_up == 1 and seen_addr == [(("127.0.0.1", 27015), 0.5)] and mac == [] and n_mac == 2
       and cached == 0 and fresh_down is False and fresh_probes == 1,
       "danh sách iPhone: Windows mà dịch vụ Apple không nghe ở 127.0.0.1:27015 → trả rỗng NGAY, không chạy pymobiledevice3; dịch vụ có nghe → chạy như cũ; "
       "macOS không dò cổng; «không nghe» được nhớ 5 giây (không dò lại mỗi lần đọc danh sách máy), dò mới thì bỏ qua kết quả nhớ",
       (n_down, n_up, n_mac, seen_addr, cached, fresh_probes))
    # (c) trang Hệ thống: vẽ ngay kết quả gần nhất, đọc lại ngầm (không vòng quay), không chồng lượt; lỗi khi đã có kết quả → thông báo
    if node:
        h9 = """
const els = {};
const $ = (sel) => (els[sel] = els[sel] || { innerHTML: "", hidden: true, textContent: "" });
const esc = (s) => String(s);
let OV_LAST = null, OV_BUSY = null, OV_NEXT = null, calls = 0, renders = [], toasts = [], reply = null, release = null;
const toast = (m, k) => toasts.push([m, k]);
const sysBadge = () => {};
let renderOverview = (r) => { renders.push(r.tag); els["#ov-body"].innerHTML = "VE:" + r.tag; };
const API = () => ({ sys_overview: () => { calls++; return new Promise(res => { release = () => res(reply); }); } });
const tick = () => new Promise(r => setTimeout(r, 5));
%s
(async () => {
  const out = {};
  reply = { ok: true, tag: "A" };
  const p1 = loadOverview(); out.first = [els["#ov-body"].innerHTML.includes("Đang kiểm tra"), calls];
  const p2 = loadOverview(); out.shared = [p1 === p2, calls];                 // đang kiểm dở → không gọi thêm
  release(); await p1; out.afterFirst = [els["#ov-body"].innerHTML, renders.slice()];
  reply = { ok: true, tag: "B" };
  const p3 = loadOverview(); out.second = [els["#ov-body"].innerHTML, calls];   // có kết quả cũ → vẽ ngay, KHÔNG vòng quay
  release(); await p3; out.afterSecond = els["#ov-body"].innerHTML;
  reply = { ok: false, error: "hong" };
  const p4 = loadOverview(); release(); await p4; out.failKept = [els["#ov-body"].innerHTML, toasts.slice()];
  OV_LAST = null; reply = { ok: false, error: "hong" };
  const p5 = loadOverview(); release(); await p5; out.failEmpty = els["#ov-body"].innerHTML;
  // «mới»: đang kiểm dở (lượt bắt đầu TRƯỚC khi cài xong) → chạy thêm một lượt sau nó; nhiều yêu cầu «mới» gộp làm một
  calls = 0; reply = { ok: true, tag: "CU" };
  const q1 = loadOverview();
  const q2 = loadOverview(true), q3 = loadOverview(true);
  out.freshQueued = [calls, q2 === q3, q1 === q2];
  release(); await tick(); reply = { ok: true, tag: "MOI" }; release(); await q2;
  out.freshDone = [calls, els["#ov-body"].innerHTML];
  const q4 = loadOverview(true); out.freshIdle = calls; release(); await q4;
  // vẽ trang lỗi một lần (dữ liệu lạ): không bị từ chối lời hứa, báo lỗi trên trang; lượt «mới» xếp sau vẫn chạy
  let boom = true; const realRender = renderOverview;
  renderOverview = (r) => { if (boom && r.tag === "LOI") { boom = false; throw new Error("du lieu la"); } realRender(r); };
  calls = 0; reply = { ok: true, tag: "LOI" };
  let rejected = false;
  const y1 = loadOverview(); y1.catch(() => { rejected = true; }); release(); await y1; await tick();
  out.renderFail = [rejected, els["#ov-body"].innerHTML.includes("Không vẽ được trang Hệ thống"), calls];
  boom = true; calls = 0;
  const z1 = loadOverview(); const z2 = loadOverview(true); z1.catch(() => { rejected = true; });
  release(); await tick(); reply = { ok: true, tag: "SAU" }; release(); await z2;
  out.afterFail = [rejected, calls, els["#ov-body"].innerHTML];
  renderOverview = realRender;
  process.stdout.write(JSON.stringify(out));
})();
""" % (function_source(js, "loadOverview") + "\n" + holds_source(js, "const SCAN_MAX_MS = 45000, busy = () => {};"))
        r9 = nodejs.run([node, "-e", h9], capture_output=True, text=True, timeout=30)
        g9 = json.loads(r9.stdout) if r9.returncode == 0 and r9.stdout else {}
        ok(g9.get("first") == [True, 1] and g9.get("shared") == [True, 1] and g9.get("afterFirst") == ["VE:A", ["A"]]
           and g9.get("second") == ["VE:A", 2] and g9.get("afterSecond") == "VE:B"
           and (g9.get("failKept") or [""])[0] == "VE:B" and g9["failKept"][1] == [["Lỗi kiểm hệ thống: hong", "bad"]]
           and "Lỗi kiểm hệ thống: hong" in (g9.get("failEmpty") or "")
           and g9.get("freshQueued") == [1, True, False] and g9.get("freshDone") == [2, "VE:MOI"] and g9.get("freshIdle") == 3
           and g9.get("renderFail") == [False, True, 1] and g9.get("afterFail") == [False, 2, "VE:SAU"]
           and 'return loadOverview(true);' in function_source(js, "runOvJob")
           and all("runOvJob(" in function_source(js, f) for f in ("installTool", "installPip", "uninstallTool"))
           and '$("#btn-ov-refresh").onclick = () => loadOverview(true);' in js,
           "trang Hệ thống: lần đầu mới hiện vòng quay; sau đó vẽ NGAY kết quả gần nhất rồi đọc lại ngầm (trang không co lại / nhảy về đầu); "
           "đang kiểm dở thì không gọi chồng; lỗi khi đã có kết quả → giữ trang + thông báo; sau khi cài / bấm «Kiểm tra lại» thì kiểm MỚI "
           "(chạy thêm một lượt sau lượt đang dở, không hiện kết quả cũ)", g9 or r9.stderr[-300:])

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
