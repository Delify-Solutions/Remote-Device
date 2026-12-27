#!/usr/bin/env python3
"""
Kiểm KHỞI ĐỘNG của giao diện (phần cuối app/web/main.js): chờ cầu nối, chạy init() đúng một lần, hỏng thì nói ra, và lần tải danh sách nhóm đầu tiên.
Không cần trình duyệt, không đụng máy thật.

Vì sao có: pywebview dựng cầu nối bằng HAI lần chạy script — `window.pywebview.api = {}` RỖNG trước, các hàm + sự kiện «pywebviewready» sau. Trang mà
khởi động ở giữa hai lúc đó thì init() lỗi giữa chừng, không bao giờ làm lại, và không báo gì: «Nhóm & Kịch bản» đứng ở số 0. test_ui_boot tự gọi init()
nên không thấy phần này. Bài này chạy mã THẬT của trang với đúng hai script của pywebview (đọc từ gói đã cài; không có gói thì dùng bản rút gọn cùng
trình tự), cầu nối của bản web (webdev.SHIM) và API giả của trang thử (_mock.js). Đồng hồ giả: chờ 15 giây chỉ là một phép cộng.

    ./.venv/bin/python app/tests/test_ui_init.py        (cần lệnh `node`; không có thì bỏ qua)
"""
from __future__ import annotations
import importlib.util, json, os, shutil, sys, tempfile
import nodejs     # noqa: E402 — chạy mã JS qua tệp tạm (dòng lệnh Windows có giới hạn độ dài)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from test_ui_controls import page_scripts
from test_ui_confirm import PAGE
import webdev

WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = 0

# Bản rút gọn của js/api.js + js/finish.js (pywebview 6.2.1) — chỉ dùng khi máy chạy test không cài pywebview
API_JS = """window.pywebview = { api: {}, _returnValuesCallbacks: {}, _createApi: function (list) { list.forEach(function (f) {
  window.pywebview._returnValuesCallbacks[f.func] = {};
  window.pywebview.api[f.func] = function () { var a = Array.prototype.slice.call(arguments), id = (Math.random() + '').substring(2);
    var p = new Promise(function (ok, no) { window.pywebview._returnValuesCallbacks[f.func][id] = function (r) { if (r.isError) no(new Error(JSON.parse(r.value).message)); else ok(JSON.parse(r.value)); }; });
    window.chrome.webview.postMessage([f.func, JSON.stringify(a), id]); return p; }; }); } };"""
FINISH_JS = "window.pywebview._createApi(JSON.parse('%(functions)s')); window.dispatchEvent(new CustomEvent('pywebviewready'));"

HARNESS = r"""
const fs = require("fs"), path = require("path"), vm = require("vm");
const [WEB, CFG] = [process.argv[process.argv.length - 2], JSON.parse(fs.readFileSync(process.argv[process.argv.length - 1], "utf8"))];
const res = [], check = (name, cond, ctx) => res.push([!!cond, name, ctx === undefined ? null : ctx]);
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const settle = async () => { for (let i = 0; i < 12; i++) await new Promise(r => setImmediate(r)); };
const G1 = { id: "g1", name: "Nhóm A", devices: [], scripts: [] }, G2 = { id: "g2", name: "Nhóm B", devices: [], scripts: [] };
const NAMES = [...new Set(CFG.files.flatMap(f => [...fs.readFileSync(path.join(WEB, f), "utf8").matchAll(/API\(\)\.([a-z_]+)\(/g)].map(m => m[1])).concat(["reload_ui", "ios_pair"]))];
// Một trang mới tinh. `mode`: "pywebview" (chưa có gì — bài test tự chạy hai script), "mock" (trang thử), "web" (bản web)
async function page(mode, hash) {
  __DOM__
  const p = { T: 1000, skew: 0, timers: [], posted: [], toasts: [], closed: [], errors: [], reloads: 0, reply: {}, el };
  let N = 0;
  const add = (f, ms, every) => { p.timers.push({ id: ++N, f, at: p.T + (ms || 0), every }); return N; };
  const clear = (id) => { p.timers = p.timers.filter(t => t.id !== id); };
  class FakeDate extends Date { constructor(...a) { if (a.length) super(...a); else super(p.T + p.skew); } static now() { return p.T + p.skew; } }
  const L = {}, location = { hash: hash || "", href: "http://127.0.0.1/", reload() { p.reloads++; } };
  class Ev { constructor(t) { this.type = t; } }
  const win = { document, console: { log() {}, error() {}, warn() {} }, Date: FakeDate, performance: { now: () => p.T }, URL, location, CustomEvent: Ev, Event: Ev, Window: class {}, Node: class {},
    setTimeout: (f, ms) => add(f, ms), clearTimeout: clear, setInterval: (f, ms) => add(f, ms, ms || 1), clearInterval: clear,
    history: { pushState(a, b, h) { location.hash = h; }, replaceState(a, b, h) { location.hash = h; } }, localStorage: { getItem: () => null, setItem() {} }, navigator: {}, CSS: { escape: String },
    addEventListener: (ev, f) => { (L[ev] = L[ev] || []).push(f); }, dispatchEvent: (e) => { (L[e.type] || []).slice().forEach(f => { try { f(e); } catch (x) { p.errors.push(String(x)); } }); return true; },
    // phía «Python»: lệnh gửi sang được ghi lại; trả lời theo p.reply[tên] (hàm → giá trị / ném lỗi / p.HANG = không bao giờ trả lời tới khi gọi p.late())
    chrome: { webview: { postMessage: ([name, params, id]) => { p.posted.push(name); answer(name, JSON.parse(params), (r) => win.pywebview._returnValuesCallbacks[name][id](r)); } } } };
  p.HANG = {}; p.hung = [];
  const DEF = { groups_list: () => [G1], list_devices: () => [], ios_list: () => [], esp_scan: () => [], run_status: () => ({}), history_live: () => ({ ok: true, live: {}, now: 1 }) };
  function answer(name, args, back) {
    let v; const say = (x) => back({ value: JSON.stringify(x) });
    try { v = (p.reply[name] || DEF[name] || (() => ({ ok: true })))(...args); } catch (e) { back({ isError: true, value: JSON.stringify({ message: e.message, name: "Error", stack: "" }) }); return; }
    if (v === p.HANG) p.hung.push([name, say]); else say(v);
  }
  p.late = async (k, v) => { p.hung[k][1](v); await settle(); };
  win.window = win; p.ctx = vm.createContext(win);
  p.run = (src, file) => vm.runInContext(src, p.ctx, { filename: file || "test" });
  p.js = (src) => p.run(src);
  if (mode === "mock") p.run(fs.readFileSync(path.join(WEB, "_mock.js"), "utf8"), "_mock.js");
  if (mode === "web") {
    win.EventSource = function () {}; win.fetch = async (u, o) => { const name = u.replace("/api/", ""); p.posted.push(name);
      return new Promise((ok) => answer(name, JSON.parse(o.body).args, (r) => ok({ status: 200, headers: { get: () => "application/json" }, json: async () => r.isError ? { ok: false, error: JSON.parse(r.value).message } : { ok: true, result: JSON.parse(r.value) } }))); };
    p.run(CFG.shim, "__devshim.js");
  }
  for (const f of CFG.files) p.run(fs.readFileSync(path.join(WEB, f), "utf8"), f);
  win.__toast = (m, k) => { p.toasts.push([String(m), k || ""]); return { _close: () => p.closed.push(String(m)) }; };
  p.js("var __inits = 0, __init = init; init = function () { __inits++; return __init(); }; toast = __toast;");
  p.inits = () => p.js("__inits");
  p.api = () => p.run(CFG.api, "api.js");                                                       // pywebview, lần 1: `api: {}` rỗng
  p.finish = async () => { p.run(CFG.finish.replace("%(functions)s", JSON.stringify(NAMES.map(n => ({ func: n, params: [] })))), "finish.js"); await settle(); };      // lần 2: nạp hàm + bắn sự kiện
  p.go = async (ms) => { const end = p.T + ms; for (;;) { const t = p.timers.filter(x => x.at <= end).sort((a, b) => a.at - b.at || a.id - b.id)[0]; if (!t) break;
    p.T = Math.max(p.T, t.at); if (t.every) t.at = p.T + t.every; else clear(t.id); try { t.f(); } catch (x) { p.errors.push(String(x)); } await settle(); } p.T = end; await settle(); };
  p.asks = () => p.posted.filter(n => n === "groups_list").length;
  p.count = () => el("#nav-flow-count").textContent;
  p.bar = () => el("#boot-error").hidden === false ? el("#boot-error").textContent : "";
  p.warn = () => p.toasts.filter(t => t[0].includes("Chưa tải được danh sách nhóm"));
  el("#boot-error").hidden = true; el(".view.active").id = "view-monitor"; el("#modal").hidden = el("#confirm-modal").hidden = true;
  await settle();
  return p;
}
const started = async (hash, set) => { const p = await page("pywebview", hash); if (set) set(p); p.api(); await p.finish(); return p; };

(async () => {
  let p;
  // ---- a. trình tự của pywebview ----
  p = await page("pywebview"); await p.go(1000);
  check("chưa có window.pywebview: vòng hỏi không khởi động gì", p.inits() === 0 && p.errors.length === 0, [p.inits(), p.errors]);
  p.api(); check("(script thứ nhất của pywebview dựng `api` RỖNG)", same(p.js("JSON.stringify(Object.keys(window.pywebview.api))"), "[]"));
  await p.go(3000); check("`api: {}` rỗng: các nhịp hỏi 100 ms KHÔNG khởi động (trước đây init() chạy ở đây rồi lỗi giữa chừng)", p.inits() === 0 && p.posted.length === 0 && p.errors.length === 0, [p.inits(), p.posted, p.errors]);
  await p.finish(); check("nạp hàm + «pywebviewready» → khởi động, danh sách nhóm được hỏi, số ở thanh bên đúng", p.inits() === 1 && p.asks() === 1 && String(p.count()) === "1" && p.errors.length === 0, [p.inits(), p.asks(), p.count(), p.errors]);
  p.js("window.dispatchEvent(new CustomEvent('pywebviewready'))"); await p.go(20000);
  check("sự kiện bắn thêm + các nhịp hỏi sau đó: init() vẫn chỉ chạy MỘT lần; không báo lỗi gì", p.inits() === 1 && p.bar() === "" && p.warn().length === 0, [p.inits(), p.bar(), p.toasts]);
  p = await page("pywebview"); p.api(); await p.go(300); p.js("window.dispatchEvent = () => true"); await p.finish(); const n0 = p.inits(); await p.go(200);
  check("lỡ mất sự kiện (đã bắn trước khi trang nghe): vòng hỏi tự khởi động", n0 === 0 && p.inits() === 1, [n0, p.inits()]);
  p = await page("pywebview"); p.api(); p.timers = []; await p.go(60000); await p.finish();
  check("sự kiện đến sau khi vòng hỏi đã thôi → vẫn khởi động, đúng một lần", p.inits() === 1 && String(p.count()) === "1", [p.inits(), p.count()]);

  // ---- b. khởi động hỏng phải ồn ----
  p = await page("pywebview"); p.api(); const wait = p.js("BOOT.apiMs"); await p.go(wait - 200); const quiet = p.bar(); await p.go(400); const said = p.bar();
  check("cầu nối chưa sẵn sàng sau BOOT.apiMs (15 giây) → dải lỗi trên trang nói rõ + nói phải làm gì; trước đó thì im", wait === 15000 && quiet === "" && said.includes("15 giây") && said.includes("«Tải lại GD»") && said.includes("đóng app rồi mở lại") && p.inits() === 0, [quiet, said]);
  await p.go(30000); await p.finish(); check("…vẫn chờ: hàm về muộn (45 giây) thì khởi động, dải lỗi tự cất", p.inits() === 1 && p.bar() === "" && String(p.count()) === "1", [p.inits(), p.bar()]);
  p = await page("pywebview"); p.js("loadOverview = () => { throw new Error('hỏng giữa chừng'); }"); p.api(); await p.finish();
  check("init() ném lỗi giữa chừng → dải lỗi nêu lỗi + phải làm gì; lỗi vẫn ra console", p.bar().includes("hỏng giữa chừng") && p.bar().includes("«Tải lại GD»") && p.errors.some(e => e.includes("hỏng giữa chừng")), [p.bar(), p.errors]);
  p.js("window.dispatchEvent(new CustomEvent('pywebviewready'))"); await p.go(20000); check("…không chạy lại init() (chạy lại là gắn trùng), dải lỗi còn nguyên", p.inits() === 1 && p.bar().includes("hỏng giữa chừng"), [p.inits(), p.bar()]);
  p.el("#btn-reload-ui").onclick(); await settle(); check("nút «Tải lại GD» dùng được khi init() hỏng: nhờ backend điều hướng lại", p.posted.includes("reload_ui") && p.reloads === 0, p.posted.slice(-3));
  p = await page("pywebview"); p.api(); p.el("#btn-reload-ui").onclick(); await settle(); check("…và cả khi cầu nối còn rỗng (init chưa chạy): tải lại trang", p.reloads === 1, p.reloads);
  p = await started("", (q) => { q.reply.reload_ui = () => q.HANG; }); p.el("#btn-reload-ui").onclick(); await p.go(6000); check("«Tải lại GD» mà app không trả lời → có báo, không im", p.toasts.some(t => t[1] === "bad" && t[0].includes("đóng app rồi mở lại")), p.toasts);

  p = await page("pywebview"); p.api(); p.js("window.dispatchEvent = () => true"); await p.go(40000); await p.finish(); const lateOff = p.inits(); await p.go(200);
  check("hàm API đến SAU 15 giây mà KHÔNG có sự kiện nào → vòng hỏi vẫn còn, tự khởi động", lateOff === 0 && p.inits() === 1 && p.bar() === "" && String(p.count()) === "1", [lateOff, p.inits(), p.bar()]);
  p = await page("pywebview"); p.js("loadAI = () => { throw new Error('hỏng ngay đầu'); }"); p.api(); await p.finish(); const conn = () => p.el("#conn-text").textContent; const c0 = conn(); p.js("updateCounts()");
  check("init() hỏng ngay đầu → dòng trạng thái ghi lỗi (không «Đang kết nối…» / «Đã kết nối»), việc tải xong sau đó không đổi lại; dải lỗi chỉ đúng nút", c0 === "Khởi động lỗi" && conn() === "Khởi động lỗi" && p.el("#conn-dot").className === "conn-dot bad" && p.bar().includes("cạnh nút «Dừng tất cả»"), [c0, conn(), p.bar()]);

  // «Dừng tất cả»: nút an toàn, dùng được trước / không cần init()
  const press = async (q) => { q.toasts.length = 0; q.posted.length = 0; q.el("#btn-stop-all").onclick({ currentTarget: null }); await settle(); return [q.toasts.slice(), q.posted.filter(x => x === "run_status").length]; };
  let s1 = await press(p); check("«Dừng tất cả» khi init() hỏng ngay đầu → vẫn chạy (đọc trạng thái, trả lời)", s1[1] === 1 && s1[0].length === 1 && s1[0][0][0] === "Không có máy nào đang chạy", s1);
  p = await page("pywebview"); s1 = await press(p); p.api(); const s2 = await press(p); const deaf = (s) => s[1] === 0 && s[0].length === 1 && s[0][0][1] === "bad" && ["CHƯA dừng được máy nào", "chưa nối được", "farm stop <máy>"].every(x => s[0][0][0].includes(x));
  check("«Dừng tất cả» trước khi hàm API sẵn sàng (chưa có cầu nối / `api: {}` rỗng) → toast nói rõ CHƯA dừng gì + dừng bằng dòng lệnh", deaf(s1) && deaf(s2) && p.errors.length === 0, [s1, s2, p.errors]);
  await p.finish(); p.js("stopMonitor()"); s1 = await press(p); check("…nối được rồi thì nút chạy bình thường, mỗi cú bấm đúng một lần", s1[1] === 1 && s1[0].length === 1 && s1[0][0][0] === "Không có máy nào đang chạy", s1);

  // ---- c. lần tải danh sách nhóm đầu tiên ----
  const late = async (move) => { let k = 0; const q = await started("#flows/g1", (x) => { x.reply.groups_list = () => ++k === 1 ? x.HANG : [G1, G2]; }); if (move) q.js(move); await q.go(9000); return q; };
  p = await late("showView('devices')"); p.el(".view.active").id = "view-devices"; check("danh sách nhóm về MUỘN mà người dùng đã tự đổi trang → chỉ cập nhật số đếm, KHÔNG kéo họ sang nhóm trong địa chỉ", String(p.count()) === "2" && p.js("GROUP") === null, [p.count(), p.js("GROUP ? GROUP.id : null")]);
  p = await started("#flows/g1", (x) => { x.reply.groups_list = () => x.HANG; }); p.js("showView('devices')"); p.el(".view.active").id = "view-devices"; await p.go(4000); await p.late(0, [G1, G2]);
  check("…kể cả khi danh sách về ĐÚNG HẠN (giây thứ 4) mà người dùng đã đổi trang trước đó", String(p.count()) === "2" && p.js("GROUP") === null, [p.count(), p.js("GROUP ? GROUP.id : null")]);
  p = await late(""); check("…người dùng chưa đổi trang → vẫn mở đúng nhóm trong địa chỉ", p.js("GROUP ? GROUP.id : null") === "g1", p.count());
  let n = 0;
  p = await started("", (q) => { q.reply.groups_list = () => { if (++n < 3) throw new Error("mất kết nối"); return [G1, G2]; }; }); await p.go(20000);
  check("bị từ chối 2 lần rồi được → tự thử lại, số nhóm đúng, không báo lỗi", p.asks() === 3 && String(p.count()) === "2" && p.warn().length === 0, [p.asks(), p.count(), p.toasts]);
  p = await started("", (q) => { q.reply.groups_list = () => { throw new Error("mất kết nối"); }; }); await p.go(60000);
  check("bị từ chối mãi → 1 lần đầu + 3 lần thử lại rồi thôi, cảnh báo nêu lý do + phải làm gì", p.asks() === 4 && p.warn().length === 1 && p.warn()[0][1] === "bad" && p.warn()[0][0].includes("mất kết nối") && p.warn()[0][0].includes("«Tải lại GD»"), [p.asks(), p.toasts]);
  p.reply.groups_list = () => [G1]; await p.js("loadGroups()"); await settle(); check("…mở trang «Nhóm & Kịch bản» tải được → số đúng, cảnh báo tự đóng", String(p.count()) === "1" && p.closed.some(m => m.includes("Chưa tải được danh sách nhóm")), [p.count(), p.closed]);
  n = 0; p = await started("", (q) => { q.reply.groups_list = () => ++n === 1 ? q.HANG : [G1, G2]; }); await p.go(4900); const a1 = p.asks(); await p.go(1300);
  check("không trả lời trong BOOT.groupsMs (5 giây) → thử lại, số nhóm đúng", p.js("BOOT.groupsMs") === 5000 && a1 === 1 && p.asks() === 2 && String(p.count()) === "2", [a1, p.asks(), p.count()]);
  await p.late(0, [G1]); check("trả lời MUỘN của lần đầu không ghi đè kết quả mới hơn", p.js("GROUPS.length") === 2 && String(p.count()) === "2", [p.js("GROUPS.length"), p.count()]);
  p = await started("#flows/g1", (q) => { q.reply.groups_list = () => q.HANG; }); await p.go(90000); const w1 = p.warn().length, a2 = p.asks();
  check("không bao giờ trả lời → hết lượt thì cảnh báo (không im, không hỏi mãi)", w1 === 1 && a2 === 4, [w1, a2]);
  await p.late(1, [G1, G2]); check("…trả lời tới sau khi đã thôi → vẫn dùng: số đúng, cảnh báo đóng, mở đúng trang theo địa chỉ", String(p.count()) === "2" && p.closed.length >= 1 && p.js("GROUP ? GROUP.id : null") === "g1", [p.count(), p.closed, p.js("GROUP ? GROUP.id : null")]);
  n = 0; p = await started("#flows/g2", (q) => { q.reply.groups_list = () => ++n === 1 ? [] : [G1, G2]; }); const e1 = [p.asks(), p.js("GROUP_PAGE")]; await p.go(3100);
  check("lần đầu về RỖNG → hỏi lại một lần sau ~3 giây, rồi mới định tuyến: mở đúng nhóm trong địa chỉ", same(e1, [1, "list"]) && p.asks() >= 2 && String(p.count()) === "2" && p.js("GROUP ? GROUP.id : null") === "g2", [e1, p.asks(), p.count()]);
  p = await started("", (q) => { q.reply.groups_list = () => []; }); await p.go(60000); check("app thật sự chưa có nhóm: hỏi đúng 2 lần, số 0, không cảnh báo", p.asks() === 2 && String(p.count()) === "0" && p.warn().length === 0, [p.asks(), p.count(), p.toasts]);
  p = await started("#flows/g1"); await p.go(200); check("bình thường: mở đúng trang theo địa chỉ ngay khi có danh sách", p.js("GROUP ? GROUP.id : null") === "g1" && p.js("GROUP_PAGE") === "detail", p.js("GROUP_PAGE"));

  // ---- hai cách khởi động còn lại ----
  p = await page("mock"); await p.go(1500); check("trang thử (_mock.js): khởi động đúng một lần, có danh sách nhóm", p.inits() === 1 && Number(p.count()) >= 1 && p.bar() === "" && p.errors.length === 0, [p.inits(), p.count(), p.bar(), p.errors]);
  p = await page("web"); await p.go(1500); check("bản web (webdev.SHIM — không có sự kiện «pywebviewready»): khởi động đúng một lần, có danh sách nhóm", p.inits() === 1 && String(p.count()) === "1" && p.bar() === "" && p.errors.length === 0, [p.inits(), p.count(), p.bar(), p.errors]);
  process.stdout.write(JSON.stringify(res)); process.exit(0);
})().catch(e => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm chạy tới cuối", String(e && e.stack)]]))); process.exit(0); });
"""
HARNESS = HARNESS.replace("__DOM__", PAGE[PAGE.index("function any(name)"):PAGE.index("const location = ")].replace('G.make ? G.make() : any("moi")', 'any("moi")'))

# Làm hỏng mã trên bản sao tạm: (tệp, đoạn cũ, đoạn mới, chữ phải có trong tên phép kiểm ĐỎ — node sập thì không tính là «đã bắt được»)
BREAKS = {
    "coi `api: {}` rỗng là sẵn sàng": ("main.js", 'return !!api && typeof api.groups_list === "function";', "return !!api;", "KHÔNG khởi động"),
    "không nghe «pywebviewready»": ("main.js", 'window.addEventListener("pywebviewready", tryInit);', "", "sau khi vòng hỏi đã thôi"),
    "init() lỗi mà im": ("main.js", "bootError(`Khởi động giao diện bị LỖI", "(() => {})(`Khởi động giao diện bị LỖI", "init() ném lỗi giữa chừng"),
    "không báo khi chờ quá 15 giây": ("main.js", "bootError(`Giao diện CHƯA nối", "(() => {})(`Giao diện CHƯA nối", "BOOT.apiMs"),
    "thôi hỏi cầu nối sau 15 giây": ("main.js", "bootError(`Giao diện CHƯA nối", "clearInterval(BOOT_POLL); bootError(`Giao diện CHƯA nối", "KHÔNG có sự kiện nào"),
    "«Dừng tất cả» không gắn lúc nạp trang": ("main.js", "if (b) b.onclick = (e) => stopAll(e.currentTarget);", "if (b) b.onclick = () => {};", "«Dừng tất cả» trước khi"),
    "«Dừng tất cả» gắn trong init()": ("main.js", '  const restartBtn = $("#btn-restart");', '  $("#btn-stop-all").onclick = (e) => { stopAll(e.currentTarget); stopAll(e.currentTarget); };\n  const restartBtn = $("#btn-restart");', "mỗi cú bấm đúng một lần"),
    "«Dừng tất cả» chưa nối được mà im": ("run.js", '    toast("CHƯA dừng được máy nào', '    ((...a) => 0)("CHƯA dừng được máy nào', "«Dừng tất cả» trước khi"),
    "init() hỏng mà trạng thái vẫn «Đã kết nối»": ("main.js", "    BOOT_FAILED = true;\n", "", "hỏng ngay đầu"),
    "kéo người dùng khỏi trang đang xem": ("main.js", "if (VIEW_SEQ === view0 && location.hash === hash0) routeFromHash();", "routeFromHash();", "người dùng đã tự đổi trang"),
    "về đúng hạn thì vẫn kéo đi": ("main.js", "if (VIEW_SEQ === view0 &&", "if (Date.now() - BOOT_AT < 5000 || VIEW_SEQ === view0 &&", "giây thứ 4"),
    "nuốt lỗi danh sách nhóm": ("main.js", "GROUPS_NOTE = toast(", "GROUPS_NOTE = ((...a) => null)(", "bị từ chối mãi"),
    "không thử lại danh sách nhóm": ("main.js", "groupsRetryMs: [1000, 2000, 4000]", "groupsRetryMs: []", "tự thử lại"),
    "không hỏi lại khi rỗng": ("main.js", "const again = readGroups();", "const again = Promise.resolve();", "hỏi đúng 2 lần"),
    "trả lời muộn ghi đè": ("groups.js", "if (seq < GROUPS_GOT) return;", "", "không ghi đè"),
    "nút «Tải lại GD» chờ init()": ("main.js", "if (b) b.onclick = reloadUi;", "", "init() ném lỗi|Tải lại GD|chạy tới cuối"),
}


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def pywebview_js():
    """Hai script thật của pywebview đã cài: (js/api.js, js/finish.js) — None nếu máy không có gói."""
    spec = importlib.util.find_spec("webview")
    d = os.path.join(os.path.dirname(spec.origin), "js") if spec and spec.origin else ""
    try:
        api, fin = (open(os.path.join(d, n), encoding="utf-8").read() for n in ("api.js", "finish.js"))
    except OSError:
        return None
    return (api % {"token": "t", "platform": "edgechromium"}, fin.replace("window.pywebview.platform == 'qtwebengine'", "false"))


def run(node, web, cfg):
    r = nodejs.run([node, "-e", HARNESS, web, cfg], capture_output=True, text=True, encoding="utf-8", timeout=120)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return [[False, "chạy được mã giao diện bằng node", (r.returncode, r.stdout[-300:], r.stderr[-900:])]]


def main():
    node = shutil.which("node")
    if not node:
        print("  (BỎ QUA: máy không có node)")
        return 0
    real = pywebview_js()
    print("== Khởi động (%s) ==" % ("hai script thật của pywebview" if real else "bản rút gọn của hai script pywebview — máy này không cài gói"))
    tmp = tempfile.mkdtemp(prefix="uiinit-")
    try:
        cfg = os.path.join(tmp, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"files": page_scripts(), "api": (real or (API_JS, ""))[0], "finish": (real or ("", FINISH_JS))[1], "shim": webdev.SHIM}, f)
        rows = run(node, WEB, cfg)
        for good, name, ctx in rows:
            ok(good, name, json.dumps(ctx, ensure_ascii=False)[:900])
        copy = os.path.join(tmp, "web"); os.mkdir(copy)
        for what, (name, old, new, want) in BREAKS.items():
            for n in ["_mock.js"] + page_scripts():
                src = open(os.path.join(WEB, n), encoding="utf-8").read()
                if n == name:
                    assert old in src, (what, old)
                    src = src.replace(old, new, 1)
                with open(os.path.join(copy, n), "w", encoding="utf-8") as f:
                    f.write(src)
            bad = [r[1] for r in run(node, copy, cfg) if not r[0]]
            ok(any(w in b for w in want.split("|") for b in bad), "tự chứng minh (bản sao tạm): %s → phép kiểm ĐỎ" % what, bad)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
