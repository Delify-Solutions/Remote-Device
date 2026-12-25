#!/usr/bin/env python3
"""
Kiểm ba chỗ an toàn của giao diện khi Python KHÔNG TRẢ LỜI hoặc trạng thái đổi giữa chừng. Mã thật của cả trang trên API giả, không đụng máy thật.

  a. CỜ «ĐANG CHẠY» (core.js holdWork): không cờ nào giữ qua một lần chờ Python không giới hạn; quá hạn thì báo; chỉ NHẢ khi chạy trùng chắc chắn không
     hại (phía Python từ chối lần thứ hai — bảng HOLD bên dưới là bản đã soát, đổi `free` trong core.js mà không soát lại Python thì bài này đỏ); trả lời
     muộn của lần cũ không phá lần mới; bấm lúc bị chặn luôn có báo. Riêng «Dừng tất cả»: bấm là có phản ứng, kể cả khi Python im hẳn.
  b. BƯỚC MUA: mọi đường chạy thử gửi bước của giai đoạn «Mua» lên máy đều hỏi «bấm thật» trước, và sau câu hỏi máy / bước phải còn như đã nêu.
  c. «TIẾP TỤC TỪ BƯỚC…» của đơn treo: lời xác nhận chỉ cho đúng đơn đã hiện lúc hỏi.

Mỗi phần tự chứng minh phép kiểm ĐỎ khi bỏ chốt tương ứng (trên bản sao trong thư mục tạm).

    ./.venv/bin/python app/tests/test_ui_holds.py        (cần lệnh `node`; không có thì chỉ chạy phần tĩnh)
"""
from __future__ import annotations
import json, os, re, shutil, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import nodejs     # noqa: E402 — chạy mã JS qua tệp tạm (dòng lệnh Windows có giới hạn độ dài)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_ui_controls import function_source, page_scripts
from test_ui_confirm import PAGE_SETUP

WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = 0
MIN = 60000

# loại việc → (quá hạn có NHẢ cờ không, giới hạn tối thiểu (ms) = 2 lần thời gian lâu nhất giao diện hứa)
HOLD = {
    "setup": (True, 20 * MIN), "pointer": (True, 12 * MIN), "proxy": (True, 8 * MIN), "catalog": (True, 4 * MIN),
    "board-reflash": (False, MIN), "board-erase": (False, 20000), "board-driver": (True, 0),
    "esp-flash": (False, MIN), "esp-erase": (False, 20000), "esp-chip": (False, 10000), "esp-restart": (True, 20000), "esp-btoff": (True, 0),
    "ios-pair": (False, 0), "ios-devmode": (False, 0), "ios-mount": (False, 0), "probe": (False, 0), "test": (True, 0),
    "tool": (True, 4 * MIN), "clean": (False, 0), "manual": (True, 0), "save": (False, 0), "run": (True, 0), "stop": (True, 0), "adopt": (True, 0),
    "scan": (True, 0), "devices": (True, 0), "overview": (True, 0), "shot": (True, 0), "ble": (True, 0), "gateway": (True, 0), "telegram": (False, 0), "ai": (False, 0),
}


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def static_part():
    print("== a. Kiểm tĩnh ==")
    srcs = {n: open(os.path.join(WEB, n), encoding="utf-8").read() for n in page_scripts()}
    core = srcs["core.js"]
    rows = dict((m[0], (m[1] == "true")) for m in re.findall(r'^  "([a-z-]+)":\s+\{ what: "[^"]+", ms: [^,]+, free: (true|false) \}', core, re.M))
    ok(rows == {k: v[0] for k, v in HOLD.items()}, "bảng WORK của core.js: đúng các loại việc và đúng «nhả / giữ» đã soát với Python",
       sorted(set(rows.items()) ^ set((k, v[0]) for k, v in HOLD.items())))
    # nút đang chờ Python đều đi qua holdWork: busy() thẳng chỉ còn ở core.js, nút «Nạp lại» (tự nhả sau 0,8 giây) và «Dừng tất cả» (chờ có hạn)
    direct = {n: len(re.findall(r"(?<![\w.])busy\(", re.sub(r"//.*", "", s))) for n, s in srcs.items() if n != "core.js"}
    ok({n: c for n, c in direct.items() if c} == {"main.js": 2, "run.js": 2} and "busy(btn, true);" in function_source(srcs["run.js"], "stopAllNow"),
       "không trang nào tự bật vòng xoay / khoá nút quanh một lần chờ Python mà không có giới hạn", direct)
    # mọi chỗ gửi bước lên máy để CHẠY THỬ: có thêm đường mới thì phải xét nó có tới được bước mua không rồi mới sửa danh sách này
    sites = {(n, api) for n, s in srcs.items() for api in ("test_api_steps", "run_step", "test_flow") if "API().%s(" % api in s}
    ok(sites == {("orders.js", "test_api_steps"), ("steps.js", "run_step"), ("stepedit.js", "test_flow")}
       and all(sum(s.count("API().%s(" % a) for s in srcs.values()) == 1 for a in ("test_api_steps", "run_step", "test_flow")),
       "ba lệnh chạy thử, mỗi lệnh đúng một chỗ gọi", sorted(sites))
    runs = {n: re.findall(r"await runApiSteps\(([^)]*)\)", s) for n, s in srcs.items()}
    ok({n: v for n, v in runs.items() if v} == {"orders.js": ["t, w"], "steps.js": ["t, w"]}
       and all("await askBuy(t," in function_source(srcs[n], f) for n, f in (("orders.js", "testPhase"), ("steps.js", "testStep"))),
       "bộ chạy bước nhận đơn (runApiSteps) chỉ có hai chỗ gọi: thử cả giai đoạn + thử một bước — cả hai đều qua askBuy", runs)
    ok("$('[data-op=test]', li).onclick = (ev) => testStep(l, s, ev.currentTarget);" in srcs["steps.js"] and "testPhase(l, e.currentTarget)" in srcs["steps.js"],
       "hai nút thử trên lộ trình gắn đúng hai hàm đó, nút lấy TRƯỚC mọi lần chờ")


    css = open(os.path.join(WEB, "style.css"), encoding="utf-8").read()
    ok(toast_top_ok(css) and re.search(r"#toasts > \.toast-pin \{ position: sticky; top: 0; bottom: 0;", css) and 'classList.add("toast-pin")' in function_source(srcs["run.js"], "toastPin")
       and all("toastPin(" in function_source(srcs["run.js"], f) for f in ("stopAllSaid", "stopAllNow")),
       "chồng toast (bao nhiêu cái cũng vậy) không chạm thanh trên cùng ở 1200×800, 1000×700, 650×700 — cuộn bên trong; lỗi của «Dừng tất cả» ghim luôn thấy")
    ok(not toast_top_ok(re.sub(r"max-height: calc\(100vh - 1\.25rem - 6rem\);", "", css)) and not toast_top_ok(css.replace("#toasts > * { flex: 0 0 auto; }", "")),
       "…tự chứng minh: bỏ giới hạn chiều cao, hoặc để toast bị ép dẹp thay vì cuộn → phép kiểm ĐỎ")


def toast_top_ok(css: str) -> bool:
    """Mép TRÊN cao nhất có thể của #toasts (khi đầy) luôn ở dưới thanh trên cùng (đáy thanh: 72px — đo trên Chrome), ở mọi cỡ khung."""
    rules = " ".join(re.findall(r"(?m)^#toasts \{([^}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)))
    bottom, cap = re.search(r"\bbottom: ([\d.]+)rem", rules), re.search(r"max-height: calc\(100vh - ([\d.]+)rem - ([\d.]+)rem\)", rules)
    if not (bottom and cap and "overflow-y: auto" in rules and "#toasts > * { flex: 0 0 auto; }" in css):
        return False
    return all(h - float(bottom.group(1)) * 16 - (h - (float(cap.group(1)) + float(cap.group(2))) * 16) >= 72 + 8 for h in (800, 700, 700))


CASES = r"""
const HOLD = JSON.parse(process.argv[process.argv.length - 3]);
const hung = [], HANG = (name) => { G.reply[name] = () => new Promise(r => hung.push(r)); };
const size = () => js("HOLDS.size"), last = () => toasts[toasts.length - 1] || ["", ""], bad = () => toasts.filter(t => t[1] === "bad"), nCalls = (n) => calls.filter(c => c[0] === n).length;
const mk = (key, extra) => ({ dataset: Object.assign(key ? { busykey: key } : {}, extra || {}), innerHTML: "Nút", disabled: false, focus() {} });
const start = async (src) => { js(src).catch(e => errs.push(String(e))); await wait(); while (pend.length) { pend.shift()(true); await wait(); } };
const expire = async () => { G.long.splice(0).filter(t => t.on).forEach(t => { t.on = false; t.f(); }); await wait(); };      // mọi giới hạn chờ đang chạy đều hết giờ
(async () => {
  let r, p;
  // ================= a1. «DỪNG TẤT CẢ» =================
  const RUN = { [M1]: { running: true, group_name: "Nhóm A", script_name: "Nạp đơn" }, [M2]: { running: true } }, S0 = JSON.parse(js("JSON.stringify(STOP_ALL_WAIT)"));
  check("«Dừng tất cả»: giới hạn 3 giây (đọc trạng thái) + 10 giây (lệnh dừng)", same(S0, { status: 3000, stop: 10000 }), S0);
  await fresh("", "", RUN); HANG("run_status"); ctx.__b = mk();
  p = js("stopAll(__b)"); await wait(); js("stopAll(__b)"); await wait(); const t1 = last(), n1 = asked.length;
  await expire(); js("stopAll(__b)"); await wait(); const t2 = last();
  check("Python không trả lời lần đọc trạng thái → hết giờ VẪN hỏi, danh sách theo trạng thái gần nhất, nói rõ như vậy", asked.length === 1 && asked[0].includes(M1 + " — Nhóm A · Nạp đơn") && asked[0].includes(M2) && asked[0].includes("theo trạng thái đọc lần gần nhất") && asked[0].includes("app chưa trả lời lần đọc mới"), asked);
  check("bấm lần hai lúc đang đọc / đang hỏi → không sinh hộp thứ hai, nhưng có báo", n1 === 0 && t1[1] === "warn" && t1[0].includes("đang đọc trạng thái") && t2[1] === "warn" && t2[0].includes("hộp hỏi") && asked.length === 1, [n1, t1, t2, asked.length]);
  hung.length = 0; HANG("stop_all"); pend.shift()(true); await wait(); js("stopAll(__b)"); await wait();
  check("đã gửi lệnh dừng, đang chờ: nút xoay nhưng không khoá → bấm nữa có báo, không gửi thêm", ctx.__b.innerHTML.includes("spinner") && ctx.__b.disabled === false && last()[0].includes("đã gửi lệnh dừng") && nCalls("stop_all") === 1, [ctx.__b, last(), nCalls("stop_all")]);
  await expire(); await p; await wait();
  check("lệnh dừng quá hạn → báo lỗi: đã gửi mà chưa chắc, kiểm bằng gì, làm gì tiếp; nút trả lại", same(did(), [["stop_all", false]]) && bad().length === 1 && ["farm status", "farm stop", "đóng app mở lại", "CHƯA chắc"].every(s => bad()[0][0].includes(s)) && ctx.__b.innerHTML === "Nút", [did(), toasts]);
  G.reply.run_status = async () => JSON.parse(JSON.stringify(G.status)); p = js("stopAll(__b)"); await wait(); const again = asked.length; pend.shift()(true); await wait();
  const spin = ctx.__b.innerHTML.includes("spinner"), stops = hung.slice(); stops[0]({ ok: true, stopped: 2 }); await wait();
  check("bấm lại sau khi quá hạn → hỏi lại và gửi được lệnh dừng MỚI; trả lời muộn của lệnh trước có báo mà không tắt vòng xoay của lệnh sau",
    again === 2 && nCalls("stop_all") === 2 && spin && ctx.__b.innerHTML.includes("spinner") && toasts.some(t => t[1] === "ok" && t[0].includes("trả lời muộn") && t[0].includes("2 máy")), [again, nCalls("stop_all"), spin, ctx.__b.innerHTML, toasts]);
  stops.forEach(f => f({ ok: true, stopped: 2 })); await p; await wait(); check("…lệnh sau trả lời → nút trả lại, hết cờ", ctx.__b.innerHTML === "Nút" && js("STOP_ALL_ASKING") === "", ctx.__b);
  await fresh("", "", {}); HANG("run_status"); p = js("stopAll(null)"); await wait(); await expire();
  check("chưa từng đọc được trạng thái nào → vẫn hỏi (không kết luận «không có máy nào đang chạy»), đồng ý vẫn gửi lệnh dừng", asked.length === 1 && asked[0].includes("có thể đã khác") && toasts.length === 0, [asked, toasts]);
  pend.shift()(true); await p; check("…và gửi thật", same(did(), [["stop_all", false]]), did());
  await fresh("", "", {}); await js("stopAll(null)"); check("đọc được và đúng là không máy nào chạy → chỉ báo, không hỏi", asked.length === 0 && last()[0] === "Không có máy nào đang chạy", [asked, toasts]);
  hung.length = 0;

  // ================= a2. từng loại cờ =================
  const LIM = JSON.parse(js("JSON.stringify(Object.fromEntries(Object.entries(WORK).map(([k, v]) => [k, v.ms])))"));
  const short = Object.keys(HOLD).filter(k => !(LIM[k] >= HOLD[k][1] && LIM[k] > 0)); check("giới hạn mỗi loại việc ≥ 2 lần thời gian lâu nhất giao diện hứa", short.length === 0, short.map(k => [k, LIM[k], HOLD[k][1]]));
  js(`var __real = { askForm, shot, manualShot, espScan }; var M = '${M1}'; rescan = async () => {}; loadAI = async () => {}; renderAI = () => {}; showCatalog = () => {}; loadCleanup = async () => {}; renderOverview = () => {}; sysBadge = () => {}; pollStatus = async () => {}; shot = async () => {}; manualShot = async () => {}; checkReady = () => {}; askForm = async () => ({ host: "proxy.example.com", port: "8080" });`);
  let cards = []; el("#esp-grid").querySelectorAll = (s) => s === ".esp-card" ? cards : [];
  const card = (key, port, ds) => { const c = { dataset: { key, port }, kids: [] }; c.btns = [Object.assign(mk("", ds), { closest: (s) => s === ".esp-card" ? c : null })];
    c.querySelectorAll = (s) => s.startsWith("button") ? c.btns : []; c.querySelector = (s) => s === ".card-spinner" ? c.kids[0] || null : null; c.appendChild = (x) => { c.kids.push(x); x.remove = () => { c.kids.length = 0; }; }; return c; };
  const esp = (ds, miss) => async () => { await fresh(); js("espScan = async () => {}"); cards = [card((miss ? "miss:B1" : "port:COM5"), "COM5", Object.assign({ port: "COM5", name: "B1" }, ds))]; ctx.__b = cards[0].btns[0]; };
  const dev = (key, ds) => async () => { await fresh(); ctx.__b = mk(key, ds); };
  const boxes = [{ dataset: { clean: "logs" } }];
  // [loại, tên, chuẩn bị, bấm nút, lệnh Python]
  const T = [["setup", "Setup iPhone", dev("setup:U1"), "iphoneSetup(M, __b)", "iphone_setup"], ["pointer", "Con trỏ", dev("pointer:" + M1), "pointerFix(M, __b)", "pointer_fix"],
    ["proxy", "Proxy", dev("proxy:U1"), "iphoneProxy(M, __b)", "iphone_proxy"], ["catalog", "Danh mục", dev("catalog:" + M1), "catalogOpen(M, __b)", "catalog_check"],
    ["board-reflash", "Nạp lại firmware", dev("board-reflash:" + M1), "boardAction('reflash', M, __b)", "board_reflash"], ["board-erase", "Xoá firmware", dev("board-erase:" + M1), "boardAction('erase', M, __b)", "board_erase"],
    ["board-driver", "Cài lại driver", dev("board-driver:" + M1), "boardAction('driver', M, __b)", "sys_install_tool"],
    ["esp-flash", "thẻ board: đổi tên (nạp lại)", esp({ esp: "rename" }), "askOne = async () => 'B2', handleEsp('rename', __b)", "esp_flash"], ["esp-flash", "thẻ «mất kết nối»: nạp lại", esp({ miss: "flash" }, true), "handleMissing('flash', __b)", "esp_flash"],
    ["esp-erase", "thẻ board: xoá sạch", esp({ esp: "erase" }), "handleEsp('erase', __b)", "esp_erase"], ["esp-chip", "thẻ board: thông tin chip", esp({ esp: "chip" }), "handleEsp('chip', __b)", "esp_chip"],
    ["esp-restart", "thẻ board: khởi động lại", esp({ esp: "restart" }), "handleEsp('restart', __b)", "board_restart"], ["esp-btoff", "thẻ board: huỷ Bluetooth", esp({ esp: "btoff" }), "handleEsp('btoff', __b)", "board_disconnect_bt"],
    ["board-driver", "thẻ «mất kết nối»: cài driver", esp({ miss: "driver" }, true), "handleMissing('driver', __b)", "sys_install_tool"],
    ["ios-pair", "Ghép nối", dev("ios-pair:U1", { u: "U1" }), "iosRowAction('pair', __b)", "ios_pair"], ["ios-devmode", "Bật Dev", dev("ios-devmode:U1", { u: "U1" }), "iosRowAction('devmode', __b)", "ios_reveal_devmode"],
    ["ios-mount", "Mount", dev("ios-mount:U1", { u: "U1" }), "iosRowAction('mount', __b)", "ios_mount"], ["ios-mount", "Mount ở hộp «Kiểm tra iPhone»", async () => { await dev("ios-mount:U1")(); js("READY_UDID = 'U1'"); }, "readyAction('mount', __b)", "ios_mount"],
    ["probe", "Dò máy", dev(""), "probeMatch(M)", "probe_match"], ["test", "Chạy thử một bước", async () => { await fresh("g1", "thuong"); ctx.__b = mk(js("stepKey(FLOW.steps[1])")); }, "testStep(flowLists()[0], FLOW.steps[1], __b)", "run_step"],
    ["test", "Thử một bước của đơn", async () => { await fresh("g1", "don"); ctx.__b = mk(js("stepKey(flowLists()[0].steps[0])")); }, "testStep(flowLists()[0], flowLists()[0].steps[0], __b)", "test_api_steps"],
    ["test", "Thử giai đoạn", async () => { await fresh("g1", "don"); ctx.__b = mk("phase:don:login"); }, "testPhase(flowLists()[0], __b)", "test_api_steps"], ["test", "Chạy thử cả kịch bản", async () => { await fresh("g1", "thuong"); ctx.__b = mk(); }, "testFlow(__b)", "test_flow"],
    ["tool", "Cài công cụ", dev(""), "installTool('tesseract', 'T', 'Cài')", "sys_install_tool"], ["tool", "Cài thư viện", dev(""), "installPip('all')", "sys_install_pip"], ["tool", "Gỡ công cụ", dev(""), "uninstallTool('tesseract', 'T', 'Gỡ')", "sys_uninstall_tool"],
    ["clean", "Dọn dữ liệu", async () => { await dev("")(); el("#ov-cleanup").querySelectorAll = () => boxes; el("#ov-cleanup").querySelector = () => null; }, "runCleanup()", "cleanup_run"],
    ["manual", "Xử lý tay", async () => { await dev("")(); js("MANUAL.name = M"); }, "manualDo({ type: 'tap', x: 1, y: 1 })", "machine_manual"], ["save", "Lưu kịch bản", async () => { await fresh("g1", "thuong"); ctx.__b = mk(); }, "saveGroup(__b)", "group_save"],
    ["run", "Chạy kịch bản", async () => { await fresh("g1", "thuong"); ctx.__b = mk(); }, "runScript(__b)", "group_run"], ["stop", "Dừng kịch bản", async () => { await fresh("g1", "thuong"); ctx.__b = mk(); }, "stopScript(__b)", "group_stop"],
    ["ble", "Trạng thái Bluetooth", async () => { await fresh("g1", "thuong"); ctx.__b = mk(); }, "bleStatus(__b)", "ble_status"], ["ble", "Dò lại ở hộp «Kiểm tra iPhone»", async () => { await dev("")(); js("READY_BOARD = M"); }, "recheckBle(__b)", "ble_status"],
    ["telegram", "Gửi thử Telegram", dev(""), "tgTest(__b)", "telegram_test"], ["telegram", "Tìm chat", dev(""), "tgFindChats(__b)", "telegram_chats"], ["telegram", "Lưu Telegram", dev(""), "tgSave(__b)", "telegram_save"],
    ["ai", "Thử hỏi AI", dev(""), "aiProvidersTest(__b)", "ai_screen_test"], ["ai", "Đổi khoá AI", dev(""), "renewAiToken()", "ai_renew_token"]];
  const done = new Set(T.map(t => t[0]));
  for (const [kind, name, prep, press, api] of T) {
    const free = HOLD[kind][0], what = js(`WORK['${kind}'].what`), look = () => ctx.__b && !press.includes("runCleanup") ? ctx.__b.disabled : null, hasBtn = press.includes("__b");
    await prep(); hung.length = 0; HANG(api);
    await start(press); const during = [nCalls(api), size(), look()];
    await start(press); const twice = [nCalls(api), last()];                              // bấm lần nữa lúc đang chạy
    await expire(); const over = bad().filter(t => t[0].includes("app chưa trả lời sau")), after = [size(), look()];
    check(`${name}: đang chạy mà bấm nữa → không gọi lần hai, có báo đang chạy việc gì`, same(during.slice(0, 2), [1, 1]) && (!hasBtn || during[2] === true) && twice[0] === 1 && twice[1][1] === "warn" && /đang chạy|đang có việc|Đang/.test(twice[1][0]), [during, twice]);
    check(`${name}: Python không trả lời → quá hạn có báo (tên việc, «farm status»), cờ ${free ? "NHẢ: Python tự từ chối chạy trùng" : "GIỮ: Python không có chốt"}`,
      over.length === 1 && over[0][0].includes(what) && over[0][0].includes("việc có thể vẫn đang chạy") && over[0][0].includes("farm status") && same(after, [free ? 0 : 1, hasBtn ? !free : after[1]]) && over[0][0].includes("vẫn khoá") === !free, [over, after]);
    clear(); await start(press); const n = nCalls(api);
    if (free) {
      const run2 = [n, size(), look()]; clear(); hung[0]({ ok: true, msg: "KQ-CU" }); await wait(20); const mid = [size(), look()], said = toasts.filter(t => !t[0].startsWith("Xong: ")); clear();     // («Xong: …» = toast theo dõi việc lâu, trackRun)
 hung[1]({ ok: true, results: [] }); await wait(20);
      check(`${name}: bấm lại được; trả lời MUỘN của lần trước → chỉ báo, không mở khoá / không tắt vòng xoay của lần đang chạy; lần sau xong thì hết khoá`,
        run2[0] === 1 && run2[1] === 1 && same(mid, [1, run2[2]]) && (!hasBtn || run2[2] === true) && said.length === 1 && said[0][0].includes("Trả lời MUỘN") && said[0][0].includes(what) && size() === 0 && (!hasBtn || ctx.__b.disabled === false), [run2, mid, said, size(), look()]);
    } else {
      const blocked = [n, last()]; hung[0]({ ok: true }); await wait(20); const freed = [size(), look()];
      check(`${name}: vẫn khoá — bấm lại không gọi Python, có báo + cách gỡ; Python trả lời (muộn) thì mới nhả`, blocked[0] === 0 && blocked[1][1] === "warn" && blocked[1][0].includes("«Tải lại GD»") && freed[0] === 0 && (!hasBtn || freed[1] === false), [blocked, freed]);
    }
    hung.length = 0;
  }
  // cờ không gắn với một nút việc
  await fresh(); js("DEVICES = []; DEVICES_READY = false; DEVICES_LOADING = false"); HANG("list_devices"); js("startMonitor()"); await wait(); js("startMonitor()"); await wait(); const l1 = nCalls("list_devices"); await expire();
  const st1 = [js("DEVICES_LOADING"), js("IOS_LOADING"), bad().length]; js("startMonitor()"); await wait(); const l2 = nCalls("list_devices"); hung[1]([{ name: M1 }, { name: M2 }]); await wait(); hung[0]([]); await wait();
  check("tải danh sách máy: Python im → hết hạn thì báo + nhả cờ (mở lại «Theo dõi» tải lại được); câu trả lời cũ tới muộn không xoá danh sách mới", l1 === 1 && same(st1, [false, false, 1]) && l2 === 2 && js("DEVICES.length") === 2, [l1, st1, l2, js("DEVICES.length")]);
  js(`stopMonitor(); DEVICES = [{ name: '${M1}', label: 'Máy 01' }, { name: '${M2}', label: 'Máy 02' }]`); hung.length = 0;
  await fresh(); js("OV_LAST = null; OV_BUSY = OV_NEXT = null"); HANG("sys_overview"); js("loadOverview()"); await wait(); await expire(); const ov1 = el("#ov-body").innerHTML; G.reply.sys_overview = async () => ({ ok: true, tag: 1 }); await js("loadOverview(true)");
  check("kiểm hệ thống: Python im → trang nói lỗi, bấm «Kiểm tra lại» hỏi lại được", ov1.includes("app chưa trả lời") && nCalls("sys_overview") === 2 && js("OV_LAST.tag") === 1, [ov1, nCalls("sys_overview")]);
  await fresh("g1", "don"); js("GW.ok = true; currentScript().orders.gw_steps_copied = false; GROUP_SNAP = groupState()"); hung.length = 0; HANG("orders_adopt"); for (let i = 0; i < 2; i++) { js("adoptGwSteps()"); await wait(); await expire(); } js("GW.ok = false");
  check("chép bước cũ từ web nạp (hỏi ngầm): Python im → nhả cờ, lần sau hỏi lại", nCalls("orders_adopt") === 2 && js("ADOPTING.size") === 0 && bad().length >= 1, [nCalls("orders_adopt"), toasts]); hung.length = 0;
  await fresh("", "", {}); js("PROBING = false"); HANG("probe_match"); js("probeMatch(M)"); await wait(); js("closeProbe()"); const pr1 = [el("#probe-modal").hidden, last()[1]]; js("refreshCurrentView(true)"); const pr2 = last(); await expire(); js("closeProbe()");
  check("hộp «Dò máy»: đang dò thì không đóng được nhưng có báo; bấm «Nạp lại» cũng có báo; quá hạn thì đóng được", same(pr1, [false, "warn"]) && pr2[0].includes("Đang dò máy") && el("#probe-modal").hidden === true, [pr1, pr2]); hung.splice(0).forEach(f => f({ ok: false })); await wait();
  await fresh(); G.reply.catalog_results = () => new Promise(() => {}); js("var __q = catalogOpen(M, null)"); await wait(); js("catalogOpen(M, null)"); await wait(); check("«Danh mục» đang mở: bấm nữa có báo, không im", asked.length === 0 && last()[1] === "warn" && last()[0].includes("Danh mục"), [asked, toasts]); js("CATALOG_OPENING.clear()");

  // giờ người dùng nghĩ không tính vào giới hạn; giới hạn chạy thử cộng thời gian chờ ghi trong bước
  await fresh("g1", "don"); js("currentScript().orders.steps.login[0] = { type: 'type', text: '{{username}}' }; var __form; askForm = () => new Promise(r => { __form = r; })"); HANG("test_api_steps");
  js("testPhase(flowLists()[0], null)"); await wait(); await expire(); const q0 = [bad().length, size()]; js("__form({ username: 'a@example.com' })"); await wait(); await expire();
  check("hộp nhập giá trị thử mở lâu → KHÔNG tính là Python im; gọi Python rồi mới bắt đầu đếm", same(q0, [0, 1]) && bad().length === 1 && size() === 0, [q0, toasts]); hung.length = 0;
  check("giới hạn chạy thử = mức chung + 2 lần thời gian chờ ghi trong các bước", js("testLimit([{ type: 'wait', seconds: 30 }, { type: 'wait_text', timeout: 600 }, { type: 'home' }])") === LIM.test + 2 * 630 * 1000);
  await fresh("g1", "thuong"); hung.length = 0; HANG("group_save"); js("saveGroup(null)"); await wait(); await expire(); js("GROUP.scripts[1].steps.push({ type: 'home' })"); hung[0](JSON.parse(js("JSON.stringify(GROUPS[0])"))); await wait(20);
  check("lưu xong MUỘN, người dùng đã sửa tiếp → phần sửa tiếp còn nguyên và vẫn là «chưa lưu»", js("GROUP.scripts[1].steps.length") === 4 && js("groupDirty()") === true && size() === 0, [js("GROUP.scripts[1].steps.length"), js("groupDirty()")]);
  await fresh("g1", "don"); hung.length = 0; HANG("group_save"); await start("runScript(null)"); await expire(); hung[0](JSON.parse(js("JSON.stringify(GROUPS[0])"))); await wait(20);
  check("«Chạy» nhận đơn mà lưu xong MUỘN → lời đồng ý đã cũ: KHÔNG chạy máy nào, có báo", nCalls("group_run") === 0 && last()[1] === "warn" && last()[0].includes("CHƯA chạy"), [did(), toasts]);

  // ================= b. BƯỚC MUA =================
  const BUY = [{ type: "tap_text", text: "Mua" }, { type: "home" }], many = async () => { await fresh("g1", "don"); js("currentScript().orders.steps.purchase.push({ type: 'home' }); GROUP_SNAP = groupState()"); };
  const L = "flowLists().find(x => x.key === 'purchase')", STEP = (i) => `testStep(${L}, ${L}.steps[${i}], null)`;
  const PATHS = [["nút «Thử» giai đoạn", `testPhase(${L}, null)`, BUY, "BẤM MUA THẬT"], ["nút thử bước 1 (bấm «Mua»)", STEP(0), [BUY[0]], "sẽ BẤM THẬT"], ["nút thử bước 2 (không trông giống nút mua)", STEP(1), [BUY[1]], "sẽ BẤM THẬT"]];
  const warned = (r) => none(r) && r.toasts.length === 1 && r.toasts[0][1] === "warn" && r.toasts[0][0].includes("CHƯA chạy thử");
  for (const [name, press, steps, says] of PATHS) {
    await many(); r = await go(press, false); check(`MUA — ${name}: «Huỷ» → không lệnh nào`, none(r) && r.kept && r.toasts.length === 0, r);
    await many(); r = await go(press, true); check(`MUA — ${name}: hỏi nêu tên máy + bấm thật + có thể trừ tiền; «Đồng ý» → đúng lệnh, đúng máy, đúng bước`, r.n === 1 && r.early === 0 && [says, `(${M1})`, "trừ tiền", "Mua một gói", "Vẫn chạy thử?"].every(s => r.q.includes(s)) && same(r.did, [["test_api_steps", M1, steps, {}]]), r);
    await many(); r = await go(press, true, () => js(`SEL = '${M2}'`)); check(`MUA — ${name}: máy đang chọn đổi trong lúc hỏi → KHÔNG chạy, có báo`, warned(r), r);
    await many(); r = await go(press, true, () => js(`${L}.steps.forEach(s => { s.timeout = 9; })`)); check(`MUA — ${name}: nội dung bước đổi trong lúc hỏi → KHÔNG chạy, có báo`, warned(r), r);
    await many(); r = await go(press, true, () => js(`${L}.steps.splice(0, 2)`)); check(`MUA — ${name}: bước bị xoá trong lúc hỏi → KHÔNG chạy, có báo`, warned(r), r);
    await many(); r = await go(press, true, () => js("selectGroup('g1')")); check(`MUA — ${name}: nhóm nạp lại trong lúc hỏi → KHÔNG chạy, có báo`, warned(r), r);
    await many(); r = await go(press, true, () => js("leaveGroup()")); check(`MUA — ${name}: đã rời nhóm trong lúc hỏi → KHÔNG chạy, có báo`, warned(r), r);
  }
  await many(); r = await go(STEP(1), false); check("câu hỏi của một bước nêu đúng số thứ tự + tên bước", r.q.includes("Thử bước 2 của giai đoạn «Mua một gói»") && r.q.includes(js("STEP_LABEL.home")), r.q);
  for (const k of ["login", "otp", "nav", "after", "finish"]) { await fresh("g1", "don"); js(`currentScript().orders.steps.${k} = [{ type: 'home' }]`); await js(`testStep(flowLists().find(x => x.key === '${k}'), flowLists().find(x => x.key === '${k}').steps[0], null)`); await js(`testPhase(flowLists().find(x => x.key === '${k}'), null)`);
    check(`giai đoạn «${k}»: thử bước / thử giai đoạn không hỏi, chạy luôn`, asked.length === 0 && same(did(), [["test_api_steps", M1, [{ type: "home" }], {}], ["test_api_steps", M1, [{ type: "home" }], {}]]), [asked, did()]); }
  await fresh("g1", "thuong"); await js("testStep(flowLists()[0], FLOW.steps[1], null)"); check("kịch bản 1 lần / lặp: thử bước không hỏi, đi qua run_step", asked.length === 0 && same(did(), [["run_step", M1, { type: "tap_text", text: "Chơi" }]]), [asked, did()]);
  await many(); await js("testFlow(null)"); await js(`runFrom('${M1}', 0)`); check("đường KHÔNG tới bước mua: «Chạy thử» cả kịch bản chỉ gửi danh sách «Đăng nhập»; «Chạy từ bước này» không làm gì với kịch bản nhận đơn", asked.length === 0 && same(did(), [["test_flow", M1, [{ type: "home" }]]]), [asked, did()]);
  // nút thật trên lộ trình (stepItem): bấm → hỏi; lộ trình vẽ lại trong lúc hỏi → nút + trạm MỚI xoay; bấm chồng không lọt
  const lis = []; const makeLi = () => { const cl = new Set(), kids = {}, li = { dataset: {}, set className(v) { cl.clear(); String(v).split(" ").forEach(c => cl.add(c)); }, classList: { add: (...c) => c.forEach(x => cl.add(x)), remove: (...c) => c.forEach(x => cl.delete(x)), toggle: (c, on) => { if (on) cl.add(c); else cl.delete(c); }, contains: (c) => cl.has(c) },
      set innerHTML(v) { li.html = v; }, get innerHTML() { return li.html; }, appendChild() {}, querySelectorAll: () => [], querySelector: (s) => kids[s] || (kids[s] = Object.assign(mk(s === "[data-op=test]" ? (/data-op="test" data-busykey="([^"]*)"/.exec(li.html) || [])[1] : ""), { closest: () => li })) }; lis.push(li); return li; };
  await many(); const item = () => { G.make = makeLi; try { return js(`stepItem(${L}, ${L}.steps[0], 0, 1)`); } finally { G.make = null; } }, btnOf = (li) => li.querySelector("[data-op=test]");
  const old = item(); await wait(); clear(); HANG("test_api_steps"); hung.length = 0; const click = (li) => btnOf(li).onclick({ currentTarget: btnOf(li) }); const p1 = click(old); await wait(); const asks1 = asked.length;
  const now = item(); live.buttons = [btnOf(now)]; ctx.__live = () => [btnOf(now)]; js("stepRunLook = (s, on) => __live().forEach(b => b.closest('li').classList.toggle('is-run', on))");
  const p2 = click(now); await wait(); pend.shift()(true); await wait(); const dur = [btnOf(now).disabled, now.classList.contains("is-run")]; pend.shift()(true); await wait();
  check("nút «Chạy thử bước này» thật: bấm → hỏi trước; lộ trình vẽ lại trong lúc hỏi → nút + trạm ĐANG HIỆN xoay; câu hỏi thứ hai được đồng ý lúc đang chạy → không chạy chồng, có báo",
    asks1 === 1 && same(dur, [true, true]) && nCalls("test_api_steps") === 1 && last()[1] === "warn" && last()[0].includes("đang chạy"), [asks1, dur, nCalls("test_api_steps"), last()]);
  const mid = item(); check("…trạm vẽ lại giữa lúc đang chạy vẫn mang dấu «đang chạy thử»", mid.classList.contains("is-run")); hung[0]({ ok: true, results: [{ i: 0, ok: true, msg: "được" }] }); await p1; await p2; await wait();
  const fin = item(); check("…xong thì nút nhả, dấu kết quả nằm ở đúng bước", btnOf(now).disabled === false && !now.classList.contains("is-run") && fin.classList.contains("is-ok"), [btnOf(now).disabled]); live.buttons = [];

  // ================= c. «TIẾP TỤC TỪ BƯỚC…» =================
  const LH = (o, s) => ({ [M1]: Object.assign({ running: true, mode: "api", login_hold: Object.assign({ job: "9", ref: "T-9", step: "B2", steps: ["B1", "B2"], can_resume: true, manual: false }, o || {}) }, s || {}) });
  const resume = async (before, answer, change) => { await fresh("", "", before); js("var __form = null, __fields = null; askForm = (t, m, f) => { __fields = f.length; return new Promise(r => { __form = r; }); }"); p = js(`holdResume('${M1}', 'B2')`); await wait(); const early = did().length, fields = js("__fields"); if (change) { change(); await wait(); } const pre = toasts.slice(); clear(); ctx.__a = answer; js("__form && __form(__a)"); await p; return { early, fields, pre, did: did(), toasts: toasts.slice() }; };
  const stop = (r, says) => r.early === 0 && r.did.length === 0 && r.toasts.length === 1 && r.toasts[0][1] === "warn" && r.toasts[0][0].includes("CHƯA tiếp tục") && r.toasts[0][0].includes("bấm lại") && says.every(s => r.toasts[0][0].includes(s));
  r = await resume(LH(), null); check("đơn treo: «Huỷ» → không lệnh nào", r.early === 0 && r.did.length === 0 && r.toasts.length === 0, r);
  r = await resume(LH(), {}); check("đơn treo: xác nhận, không gì đổi → đúng lệnh như cũ (chưa có thao tác tay: false)", r.fields === 0 && same(r.did, [["machine_hold_resume", M1, "B2", false]]), r);
  r = await resume(LH({ manual: true }), { ok: true }); check("đơn treo đã có thao tác tay: hộp có ô tích; tích → true", r.fields === 1 && same(r.did, [["machine_hold_resume", M1, "B2", true]]), r);
  r = await resume(LH({ manual: true }), { ok: false }); check("…không tích → không lệnh", r.did.length === 0 && r.toasts[0][1] === "warn", r);
  r = await resume(LH(), {}, () => setStatus(LH({ job: "10", ref: "T-10" }))); check("đơn treo đã là đơn KHÁC → không lệnh, nói rõ hai mã đơn", stop(r, ["T-9", "T-10", "KHÁC"]), r);
  r = await resume(LH(), {}, () => setStatus(LH({ job: "10" }))); check("cùng mã hiển thị mà khác job → không lệnh", stop(r, ["KHÁC"]), r);
  r = await resume(LH(), {}, () => setStatus({ [M1]: { running: true, mode: "api", login_hold: null } })); check("đơn đã hết treo → không lệnh", stop(r, ["T-9", "hết treo"]), r);
  r = await resume(LH(), {}, () => setStatus({})); check("máy không còn trong trạng thái → không lệnh", stop(r, ["hết treo"]), r);
  r = await resume(LH(), {}, () => setStatus(LH({ can_resume: false }))); check("đơn còn đó nhưng không còn chờ lệnh → không lệnh", stop(r, ["không còn chờ lệnh"]), r);
  r = await resume(LH(), {}, () => setStatus(LH({ steps: ["B1"] }))); check("bước đã chọn không còn trong danh sách → không lệnh", stop(r, ["«B2»", "không còn trong danh sách"]), r);
  for (const [k, st] of [["vừa có thao tác tay", LH({ manual: true })], ["vừa Tạm dừng", LH({}, { pause_requested: true })], ["vừa dừng để xử lý tay", LH({}, { parked: true })]]) { r = await resume(LH(), {}, () => setStatus(st)); check(`máy ${k} trong lúc hỏi mà hộp không có ô tích → không lệnh, bảo bấm lại để xác nhận`, stop(r, ["thao tác tay", "xác nhận"]), r); }
  r = await resume(LH({ manual: true }), { ok: true }, () => setStatus(LH())); check("đã tích, dấu thao tác tay mất đi → vẫn gửi lời xác nhận", same(r.did, [["machine_hold_resume", M1, "B2", true]]), r);
  r = await resume({ [M1]: { running: true } }, {}); check("bấm khi không còn đơn treo → không mở hộp, không lệnh, có báo", r.early === 0 && r.did.length === 0 && r.fields === null && r.pre.length === 1 && r.pre[0][1] === "warn", r);

  // ================= d. thứ GỬI ĐI đúng là thứ đã đồng ý; trả lời muộn báo đủ; hộp nhập; khoá lưu =================
  js("var __logs = []; log = (m, k) => { __logs.push([String(m), k || '']); }"); const logs = () => JSON.parse(js("JSON.stringify(__logs)")), noLogs = () => js("__logs.length = 0");
  const LP = "flowLists().find(x => x.key === 'purchase')";
  // 1. bước mua có {{biến}}: sau câu hỏi còn hộp nhập giá trị
  const withVar = async () => { await fresh("g1", "don"); js(`currentScript().orders.steps.purchase = [{ type: 'tap_text', text: '{{package.name}}' }, { type: 'home' }]; GROUP_SNAP = groupState(); var __form = null; askForm = () => new Promise(r => { __form = r; })`); };
  for (const [name, press, sent] of [["thử giai đoạn", `testPhase(${LP}, null)`, 2], ["thử một bước", `testStep(${LP}, ${LP}.steps[0], null)`, 1]]) {
    for (const [k, change] of [["thêm một bước vào giai đoạn", `${LP}.steps.push({ type: 'tap_text', text: 'BƯỚC MỚI' })`], ["sửa nội dung bước", `${LP}.steps[0].text = 'Mua {{package.name}} x10'`], ["xoá bước", `${LP}.steps.splice(0, 1)`], ["đổi máy đang chọn", `SEL = '${M2}'`]]) {
      await withVar(); p = js(press); await wait(); pend.shift()(true); await wait(); clear(); js(change); js("__form({ 'package.name': 'Gói' })"); await p; await wait();
      const other = sent === 1 && k.startsWith("thêm");                              // thêm bước KHÁC không đụng tới bước đang thử
      check(`MUA — ${name}, hộp nhập giá trị đang mở mà ${k} → ${other ? "vẫn chỉ gửi đúng bước đã đồng ý" : "KHÔNG gửi gì, có báo"}; cờ đã nhả`,
        size() === 0 && (other ? same(did(), [["test_api_steps", M1, [{ type: "tap_text", text: "{{package.name}}" }], { "package.name": "Gói" }]]) : did().length === 0 && toasts.length === 1 && toasts[0][1] === "warn" && toasts[0][0].includes("CHƯA chạy thử")), [did(), toasts, size()]);
    }
    await withVar(); p = js(press); await wait(); pend.shift()(true); await wait(); js("__form({ 'package.name': 'Gói' })"); await p; check(`MUA — ${name}, không gì đổi trong lúc nhập giá trị → gửi đủ, đúng máy`, did().length === 1 && did()[0][1] === M1 && did()[0][2].length === sent && did()[0][3]["package.name"] === "Gói", did());
  }
  // 2. chạy thử trả lời muộn
  const two = async () => { await fresh("g1", "don"); js("currentScript().orders.steps.purchase = [{ type: 'tap_text', text: 'Mua' }, { type: 'home' }]; GROUP_SNAP = groupState()"); hung.length = 0; HANG("test_api_steps"); noLogs(); };
  const BADR = { ok: true, results: [{ i: 0, ok: false, msg: "KHÔNG THẤY NÚT MUA" }] }, res0 = () => JSON.parse(js(`JSON.stringify(STEP_RES.get(${LP}.steps[0]) || null)`));
  for (const [name, press, n] of [["giai đoạn «Mua»", `testPhase(${LP}, null)`, 2], ["một bước mua", `testStep(${LP}, ${LP}.steps[0], null)`, 1]]) {
    await two(); await start(press); await expire(); clear(); hung[0](BADR); await wait(20);
    check(`trả lời MUỘN khi thử ${name} có bước hỏng → toast cảnh báo «0/${n} bước đạt» + lý do, nhật ký có dòng ✗ + lời, bước mang dấu hỏng`,
      toasts.some(t => t[1] === "warn" && t[0].includes("Trả lời MUỘN") && t[0].includes(`0/${n} bước đạt`) && t[0].includes("KHÔNG THẤY NÚT MUA")) && !toasts.some(t => t[1] === "ok" || /: xong/.test(t[0])) && logs().some(l => l[0].includes("✗") && l[0].includes("KHÔNG THẤY NÚT MUA") && l[1] === "bad") && same(res0(), { ok: false, msg: "KHÔNG THẤY NÚT MUA" }), [toasts, logs(), res0()]);
    await two(); await start(press); await expire(); js(`${LP}.steps[0].text = 'Khác'`); hung[0](BADR); await wait(20); check(`…bước đã bị sửa từ lúc đó (${name}) → vẫn báo, nhưng KHÔNG gắn dấu vào bước đã khác`, res0() === null && logs().some(l => l[0].includes("KHÔNG THẤY NÚT MUA")), res0());
    await two(); await start(press); await expire(); await start(press); hung[0](BADR); await wait(20); const r1 = res0(); hung[1]({ ok: true, results: [{ i: 0, ok: true, msg: "được" }] }); await wait(20); check(`…đã có lượt thử mới hơn (${name}) → kết quả cũ không đè dấu của lượt mới`, r1 === null && res0().ok === true, [r1, res0()]);
  }
  await fresh("g1", "thuong"); hung.length = 0; noLogs(); HANG("test_flow"); await start("testFlow(null)"); await expire(); clear(); hung[0]({ ok: true, results: [{ i: 0, type: "home", ok: true, msg: "được" }, { i: 1, type: "tap_text", ok: false, msg: "không thấy «Chơi»" }] }); await wait(20);
  check("«Chạy thử» cả kịch bản trả lời muộn → «1/3 bước đạt» + bước hỏng, đủ dòng nhật ký", toasts.some(t => t[1] === "warn" && t[0].includes("1/3 bước đạt") && t[0].includes("Bước 2")) && logs().filter(l => /^\s+\[\d\]/.test(l[0])).length === 2, [toasts, logs()]);
  await fresh("g1", "thuong"); hung.length = 0; noLogs(); HANG("run_step"); await start("testStep(flowLists()[0], FLOW.steps[1], null)"); await expire(); clear(); hung[0]({ ok: false, msg: "không thấy «Chơi»" }); await wait(20);
  check("thử một bước thường trả lời muộn → «0/1 bước đạt» + lý do", toasts.some(t => t[1] === "warn" && t[0].includes("0/1 bước đạt") && t[0].includes("không thấy «Chơi»")) && logs().some(l => l[0].includes("✗ không thấy")), [toasts, logs()]);
  // 3. các câu trả lời muộn khác có nội dung người dùng cần
  await fresh("g1", "thuong"); hung.length = 0; noLogs(); HANG("group_run"); await start("runScript(null)"); await expire(); clear(); hung[0]({ ok: true, started: [M1], busy: {}, held: { [M2]: "đơn T-7 cần đối soát" } }); await wait(20);
  check("«Chạy kịch bản» trả lời muộn → toast + nhật ký nêu máy đã chạy, máy bị bỏ qua và vì sao", toasts.some(t => t[1] === "warn" && ["Trả lời MUỘN", "đã chạy trên 1 máy", M1, M2, "T-7"].every(s => t[0].includes(s))) && logs().some(l => l[0].includes("▶") && l[0].includes(M1)) && logs().some(l => l[0].includes(M2) && l[0].includes("T-7")), [toasts, logs()]);
  await fresh("g1", "thuong"); hung.length = 0; HANG("group_run"); await start("runScript(null)"); await expire(); clear(); hung[0]({ ok: false, error: "Máy đang giữ đơn" }); await wait(20); check("…bị từ chối (muộn) → báo đúng lời từ chối", toasts.some(t => t[1] === "bad" && t[0].includes("Máy đang giữ đơn")), toasts);
  await fresh(); hung.length = 0; HANG("iphone_setup"); await start("iphoneSetup(M, null)"); await expire(); notices.length = 0; clear(); hung[0]({ ok: true, msg: "đặt xong", restart: true }); await wait(20);
  check("Setup trả lời muộn mà phải tự khởi động lại iPhone → vẫn hiện hộp hướng dẫn, nêu máy nào", notices.length === 1 && notices[0].includes("Khởi động lại iPhone") && notices[0].includes(M1) && toasts.some(t => t[0].includes("đặt xong")), [notices, toasts]);
  await fresh(); hung.length = 0; HANG("sys_install_tool"); await start("boardAction('driver', M, null)"); await expire(); clear(); hung[0]({ ok: true, log: "dòng cuối" }); await wait(20); check("cài driver trả lời muộn → vẫn nhắc rút board ra cắm lại", toasts.some(t => t[0].includes("rút board ra cắm lại")), toasts);
  await fresh("g1", "thuong"); hung.length = 0; HANG("ble_status"); await start("bleStatus(null)"); await expire(); clear(); hung[0]({ ok: true, status: "OK ble=disconnected" }); await wait(20); check("trạng thái Bluetooth trả lời muộn → nói đúng trạng thái", toasts.some(t => t[1] === "warn" && t[0].includes("ble=disconnected")), toasts);
  // 4. hộp nhập dùng chung một khung
  js("askForm = __real.askForm"); await fresh("g1", "don"); js("var __a = 'chưa', __b2 = 'chưa'; askForm('Một', '', [{ key: 'k', label: 'k' }]).then(v => { __a = v; }); askForm('Hai', '', [{ key: 'k', label: 'k' }]).then(v => { __b2 = v; })"); await wait(); const f1 = [js("__a"), js("__b2"), el("#modal").hidden, el("#modal-title").textContent];
  el("#modal-cancel").onclick(); await wait(); check("hộp nhập thứ hai thay hộp đầu → hộp đầu kết thúc với null (như Huỷ), hộp sau vẫn hiện và trả lời được", same(f1, [null, "chưa", false, "Hai"]) && js("__b2") === null && el("#modal").hidden === true, [f1, js("__b2")]);
  js(`currentScript().orders.steps.login = [{ type: 'type', text: '{{username}}' }]; testPhase(flowLists()[0], null)`); await wait(); const f2 = size(); js("askForm('Khác', '', [])"); await wait(); check("hộp giá trị thử bị hộp khác thay → cờ «Chạy thử» được nhả, không gửi gì", f2 === 1 && size() === 0 && did().length === 0, [f2, size(), did()]); el("#modal-cancel").onclick(); await wait();
  // 5. khoá «đang lưu» phủ mọi chỗ lưu
  const saves = () => nCalls("group_save"), firstHung = async (sid) => { await fresh("g1", sid); hung.length = 0; HANG("group_save"); await start("saveGroup(null)"); };
  for (const [name, sid, press] of [["«Chạy từ bước…»", "thuong", `runFrom('${M1}', 1)`], ["«Chạy lại» một máy", "thuong", `runMachine('${M1}', 'thuong')`], ["«Chạy»", "thuong", "runScript(null)"], ["thêm kịch bản", "", "askOne = async () => 'Mới', addScript()"], ["xoá kịch bản", "", "delScript('thuong')"], ["bấm «Lưu» lần nữa", "thuong", "saveGroup(null)"]]) {
    await firstHung(sid); await expire(); clear(); const ids = js("JSON.stringify(GROUP.scripts.map(s => s.id))"); await start(press); await wait();
    check(`lần lưu trước còn treo → ${name}: KHÔNG gửi lần lưu thứ hai, không chạy gì, có báo; danh sách kịch bản giữ nguyên`, saves() === 0 && did().length === 0 && last()[1] === "warn" && last()[0].includes("Lưu nhóm") && js("JSON.stringify(GROUP.scripts.map(s => s.id))") === ids, [did(), toasts]);
  }
  for (const [name, press] of [["«Chạy từ bước…»", `runFrom('${M1}', 1)`], ["«Chạy lại» một máy", `runMachine('${M1}', 'thuong')`]]) {
    await fresh("g1", "thuong"); hung.length = 0; HANG("group_save"); await start(press); await expire(); clear(); hung[0](JSON.parse(js("JSON.stringify(GROUPS[0])"))); await wait(20);
    check(`${name}: lưu xong MUỘN → KHÔNG chạy, bảo bấm lại`, nCalls("machine_run") === 0 && last()[1] === "warn" && last()[0].includes("CHƯA chạy"), [did(), toasts]);
  }
  await firstHung("thuong"); js("GROUP.scripts[1].steps.push({ type: 'wait', seconds: 7 })"); { const g = calls.find(c => c[0] === "group_save")[1]; G.groups = [g].concat(G.groups.slice(1)); hung[0](g); } await wait(20);
  check("lưu xong ĐÚNG HẠN mà người dùng đã sửa thêm trong lúc chờ → phần sửa thêm còn nguyên và vẫn là «chưa lưu»", js("GROUP.scripts[1].steps.length") === 4 && js("groupDirty()") === true && toasts.some(t => t[0].includes("Đã lưu")), [js("GROUP.scripts[1].steps.length"), js("groupDirty()"), toasts]);
  await fresh("g1", "thuong"); js("GROUP.scripts[1].steps.push({ type: 'home' })"); await js("saveGroup(null)"); check("lưu bình thường → hết «chưa lưu»", js("groupDirty()") === false && js("GROUP.scripts[1].steps.length") === 4);
  // M1. rời nhóm rồi mở lại TRONG LÚC ĐANG LƯU (kịch bản «thuong» trong tệp có 3 bước, bản gửi lưu có 4)
  const nSteps = () => js("GROUP ? GROUP.scripts.find(s => s.id === 'thuong').steps.length : null"), flying = async () => { await fresh("g1", "thuong"); hung.length = 0; HANG("group_save"); js("GROUP.scripts[1].steps.push({ type: 'wait', seconds: 77 }); renderSteps()"); await start("saveGroup(null)"); return calls.find(c => c[0] === "group_save")[1]; };
  const reply = async (g) => { delete G.reply.group_save; if (g) G.groups = [g].concat(G.groups.slice(1)); hung[0](g); await wait(20); };
  let g4 = await flying(); js("leaveGroup()"); clear(); js("openGroup('g1', true, 'thuong')"); await wait(); const re1 = [nSteps(), js("groupDirty()"), toasts.map(t => t[0]).join()];
  await reply(g4); const re2 = [nSteps(), js("groupDirty()")]; clear(); await start("runScript(null)"); await wait();
  check("mở lại nhóm lúc đang lưu → trang hiện đúng bản ĐANG LƯU (4 bước) + báo đang lưu; lưu xong không còn bản cũ «chưa lưu»", re1[0] === 4 && re1[1] === false && re1[2].includes("đang được lưu") && same(re2, [4, false]), [re1, re2]);
  check("…«Chạy» sau đó gửi đúng bản 4 bước (không ghi bản 3 bước đè lên), rồi chạy", nCalls("group_save") === 1 && calls.find(c => c[0] === "group_save")[1].scripts[1].steps.length === 4 && nCalls("group_run") === 1 && G.groups[0].scripts[1].steps.length === 4, did());
  g4 = await flying(); js("leaveGroup(); openGroup('g1', true, 'thuong'); GROUP.scripts[1].steps.push({ type: 'home' })"); await reply(g4); check("…sửa thêm SAU khi mở lại → phần đó còn nguyên trên nền bản vừa lưu, là «chưa lưu»", nSteps() === 5 && js("groupDirty()") === true, nSteps());
  g4 = await flying(); js("leaveGroup(); openGroup('g1', true, 'thuong')"); await reply(null); check("…mà lần lưu HỎNG → bản đang hiện là «chưa lưu» (chưa hề vào tệp), có báo lỗi", nSteps() === 4 && js("groupDirty()") === true && toasts.some(t => t[1] === "bad" && t[0].includes("Lỗi lưu")), [nSteps(), js("groupDirty()"), toasts]);
  g4 = await flying(); js("leaveGroup(); openGroup('g2', true)"); await reply(g4); check("đang mở nhóm KHÁC lúc lưu xong → nhóm đó đứng yên, không thành «chưa lưu»", js("GROUP.id") === "g2" && js("groupDirty()") === false, [js("GROUP.id"), js("groupDirty()")]);
  g4 = await flying(); js("leaveGroup()"); const oldList = JSON.parse(JSON.stringify(G.groups)), hs = hung.shift(); HANG("groups_list"); js("readGroups()"); hung.push(hs); { const rd = hung.shift(); delete G.reply.group_save; hung.shift()(g4); await wait(); js("openGroup('g1', true, 'thuong')"); const a = nSteps(); rd(oldList); await wait(); js("leaveGroup(); openGroup('g1', true, 'thuong')");
    check("đang ở danh sách nhóm lúc lưu xong → mở nhóm ra là bản mới ngay (chưa kịp đọc lại); lần đọc gửi TRƯỚC khi lưu xong mang bản cũ về thì bỏ", a === 4 && nSteps() === 4, [a, nSteps()]); }
  // M3. toast theo dõi việc lâu («Xong: …») không được nói trung tính khi có bước hỏng
  for (const [k, overdue] of [["đúng hạn", false], ["MUỘN", true]]) { await two(); await start(`testPhase(${LP}, null)`); await wait(20); if (overdue) await expire(); clear(); hung[0](BADR); await wait(20); check(`thử có bước hỏng, trả lời ${k} → không toast nào ghi «Xong» trung tính`, !toasts.some(t => t[0].startsWith("Xong: ")) && toasts.some(t => t[0].startsWith("Xong (có lỗi)") && t[1] === "warn"), toasts); }
  await two(); await start(`testPhase(${LP}, null)`); await wait(20); clear(); hung[0]({ ok: true, results: [{ i: 0, ok: true, msg: "a" }, { i: 1, ok: true, msg: "b" }] }); await wait(20); check("…mọi bước đạt → «Xong» như cũ", toasts.some(t => t[0].startsWith("Xong: ") && t[1] === ""), toasts);
  // các câu trả lời muộn / bị từ chối còn lại
  await fresh("", "", RUN); G.reply.stop_all = async () => ({ ok: false, stopped: 2, error: "bị chặn" }); await start("stopAll(null)"); await wait(); check("«Dừng tất cả» bị từ chối (ok: false) → báo lỗi, không nói đã dừng", last()[1] === "bad" && last()[0].includes("bị chặn") && last()[0].includes("CHƯA chắc"), toasts);
  js("var __ov = []; logOv = (t) => __ov.push(t)"); await fresh(); js("__ov.length = 0"); hung.length = 0; HANG("sys_install_tool"); await start("installTool('tesseract', 'T', 'Cài')"); await expire(); clear(); hung[0]({ ok: false, manual: true, log: "dòng một\ndòng hai" }); await wait(20);
  check("cài công cụ trả lời muộn → nhật ký đủ mọi dòng + lời báo như đúng hạn", js("__ov.join('|')").includes("dòng một\ndòng hai") && toasts.some(t => t[1] === "warn" && t[0].includes("Còn bước làm tay")), [js("__ov.join('|')"), toasts]);
  await fresh(); hung.length = 0; HANG("pointer_fix"); await start("pointerFix(M, null)"); await expire(); clear(); hung[0]({ ok: false, msg: "không thấy mục Con trỏ" }); await wait(20); check("trả lời muộn mà việc HỎNG → nói rõ «KHÔNG được»", toasts.some(t => t[0].includes("KHÔNG được — không thấy mục Con trỏ")), toasts);
  await fresh("g1", "thuong"); hung.length = 0; HANG("group_run"); await start("runScript(null)"); await expire(); clear(); hung[0]({ ok: true, started: [M1], copied: { login: 1 }, group: {} }); await wait(20); check("«Chạy» trả lời muộn mà backend vừa chép bước cũ → đọc lại nhóm", nCalls("groups_list") >= 1, calls.map(c => c[0]));
  // hộp sửa bước đóng khi bước không còn chỗ
  const lostMsg = () => toasts.length === 1 && toasts[0][1] === "warn" && toasts[0][0].includes("CHƯA được ghi"), before = () => js("JSON.stringify(GROUP.scripts)");
  await fresh("g1", "thuong"); js("var __real2 = { stepPrompt }, __sp = null; stepPrompt = () => new Promise(r => { __sp = r; })"); G.make = makeLi; const liE = js("stepItem(flowLists()[0], FLOW.steps[1], 1, 2)"); G.make = null; let pe = liE.querySelector("[data-op=edit]").onclick(); await wait(); js("selectGroup('g1')"); clear(); let b0 = before(); js("__sp({ type: 'home' })"); await pe;
  check("hộp SỬA bước đang mở mà nhóm nạp lại → báo «thay đổi CHƯA được ghi», không im lặng", lostMsg() && before() === b0, toasts);
  await fresh("g1", "thuong"); G.make = makeLi; const liF = js("stepItem(flowLists()[0], FLOW.steps[1], 1, 2)"); G.make = null; pe = liF.querySelector("[data-op=edit]").onclick(); await wait(); js("__sp({ type: 'wait', seconds: 3 })"); await pe; check("…không gì đổi → ghi như thường, không báo", toasts.length === 0 && js("FLOW.steps[1].type") === "wait", toasts);
  await fresh("g1", "thuong"); pe = js("addStepPrompt('home', { list: FLOW.steps, at: null })"); await wait(); js("selectGroup('g1')"); clear(); b0 = before(); js("__sp({ type: 'home' })"); await pe; check("hộp THÊM bước đang mở mà nhóm nạp lại → báo, không ghi vào bản đã bỏ", lostMsg() && before() === b0, toasts);
  await fresh("g1", "thuong"); js("askForm = () => new Promise(r => { __sp = r; })"); pe = js("screenPrompt(FLOW.steps[1])"); await wait(); js("selectGroup('g1')"); clear(); js("__sp({ act: 'del' })"); await pe; check("hộp ảnh mẫu đang mở mà nhóm nạp lại → báo", lostMsg(), toasts); js("stepPrompt = __real2.stepPrompt");
  // 6–9. lời báo của «Dừng tất cả», giới hạn của bảng mua
  for (const [k, ans, kind, says] of [["rỗng", null, "bad", "CHƯA chắc"], ["không có số máy", { ok: true }, "bad", "CHƯA chắc"], ["0 máy", { ok: true, stopped: 0 }, "", "không còn máy nào"], ["1 máy (danh sách hỏi có 2)", { ok: true, stopped: 1 }, "ok", "dừng 1 máy"]]) { await fresh("", "", RUN); G.reply.stop_all = async () => ans; await start("stopAll(null)"); await wait(); check(`«Dừng tất cả», app trả lời ${k} → lời báo đúng câu trả lời`, last()[1] === kind && last()[0].includes(says), toasts); }
  check("giới hạn chạy thử tính cả `retry_after` của bước bảng mua", js("testLimit([{ type: 'tap_text', confirm_wait: 50, retry: 2, retry_after: 600 }])") === LIM.test + 2000 * (50 + 1200) && js("testLimit([{ type: 'tap_text', retry_after: 30 }])") === LIM.test + 2000 * 30);
  // ảnh / danh sách CŨ tới sau cái mới
  js("shot = __real.shot; manualShot = __real.manualShot; espScan = __real.espScan"); const IMG = (n) => ({ ok: true, img: "data:" + n, w: 10, h: 20 });
  await fresh("g1", "thuong"); hung.length = 0; HANG("screenshot"); js("shot(null); shot(null)"); await wait(); hung[1](IMG("moi")); await wait(); hung[0](IMG("cu")); await wait(); check("chụp màn hình: ảnh cũ tới sau không đè ảnh mới", el("#screen").src === "data:moi", el("#screen").src);
  hung.length = 0; js("shot(null)"); await wait(); await expire(); hung[0](IMG("muon")); await wait(); check("…ảnh tới muộn mà chưa có lần chụp mới hơn → vẫn hiện, hết vòng xoay", el("#screen").src === "data:muon" && el("#screen-spin").hidden === true, el("#screen").src);
  hung.length = 0; js("MANUAL.name = M; manualShot(); manualShot()"); await wait(); hung[1](IMG("moi")); await wait(); hung[0](IMG("cu")); await wait(); check("khung «Xử lý tay»: ảnh cũ tới sau không đè ảnh mới", el("#manual-img").src === "data:moi", el("#manual-img").src);
  G.mact = [mk(), mk()]; G.reply = { screenshot: async () => IMG("x") }; hung.length = 0; HANG("machine_manual"); js("manualDo({ type: 'tap', x: 1, y: 1 })"); await wait(); const m1 = G.mact.map(b => b.disabled); hung[0]({ ok: true }); await wait(30); const m2 = [G.mact.map(b => b.disabled), js("MANUAL.busy")];
  js("manualDo({ type: 'tap', x: 1, y: 1 })"); await wait(); await expire(); check("khung «Xử lý tay»: nút khoá lúc đang làm, bật lại khi xong — và cả khi quá hạn", same(m1, [true, true]) && same(m2, [[false, false], false]) && G.mact.every(b => !b.disabled), [m1, m2]); G.mact = null; js("MANUAL.name = null");
  await fresh(); js("ESP = []"); hung.length = 0; HANG("esp_scan"); js("espScan(); espScan()"); await wait(); hung[1]([{ port: "COM9", flashed: null }]); await wait(); hung[0]([{ port: "COM1", flashed: null }]); await wait(); check("quét board: danh sách của lượt cũ tới sau không đè lượt mới", js("ESP.map(b => b.port).join()") === "COM9", js("ESP.map(b => b.port).join()")); js("setScanning(false); ESP = []");

  const untested =Object.keys(HOLD).filter(k => !done.has(k) && !["devices", "overview", "adopt", "scan", "shot", "gateway"].includes(k)); check("mọi loại việc trong bảng đều có ca kiểm", untested.length === 0, untested);
  check("không lời hứa nào bị rơi lỗi trong cả bài", errs.length === 0, errs);
  process.stdout.write(JSON.stringify(res)); process.exit(0);
})().catch(e => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm chạy tới cuối", String(e && e.stack)]]))); process.exit(0); });
"""

# Bỏ từng chốt trên bản sao tạm: (tệp, đoạn cũ, đoạn mới, chữ phải có trong tên một phép kiểm đỏ)
BREAKS = {
    "thử giai đoạn «Mua» không hỏi": ("orders.js", 'if (l.key === "purchase" && !(await askBuy(', 'if (l.key === "bỏ" && !(await askBuy(', "MUA — nút «Thử» giai đoạn: «Huỷ»"),
    "thử MỘT bước mua không hỏi": ("steps.js", 'if (l.key === "purchase" && !(await askBuy(', 'if (l.key === "bỏ" && !(await askBuy(', "MUA — nút thử bước 1 (bấm «Mua»): «Huỷ»"),
    "chỉ hỏi bước «trông giống» nút mua": ("steps.js", 'if (l.key === "purchase" && !(await', 'if (l.key === "purchase" && s.type === "tap_text" && !(await', "MUA — nút thử bước 2"),
    "không kiểm lại máy sau câu hỏi": ("orders.js", "if (SEL !== t.name) {", "if (false) {", "máy đang chọn đổi"),
    "không kiểm lại bước sau câu hỏi": ("orders.js", " || JSON.stringify(t.steps) !== JSON.stringify(t.sent)) {", ") {", "nội dung bước đổi"),
    "không kiểm bước còn trong danh sách": ("orders.js", "!t.steps.every(s => cur.steps.includes(s)) ||", "", "MUA — nút thử bước 1 (bấm «Mua»): bước bị xoá"),
    "không kiểm lại sau hộp nhập giá trị": ("orders.js", "  if (!testStill(t)) return null;\n", "", "hộp nhập giá trị đang mở mà"),
    "gửi danh sách sống (lỗi cũ)": ("orders.js", "  if (!testStill(t)) return null;\n  w.arm();\n  return (await API().test_api_steps(t.name, t.sent,", "  w.arm();\n  return (await API().test_api_steps(t.name, t.steps,", "mà thêm một bước vào giai đoạn"),
    "thử giai đoạn trả lời muộn chỉ nói một dòng": ("orders.js", "w.gone(r, (pre) => testReport(w, t, r, pre))", "w.gone(r)", "khi thử giai đoạn «Mua» có bước hỏng"),
    "thử một bước trả lời muộn chỉ nói một dòng": ("steps.js", "w.gone(r, (pre) => testReport(w, t, r, pre))", "w.gone(r)", "khi thử một bước mua có bước hỏng"),
    "chạy thử cả kịch bản trả lời muộn chỉ nói một dòng": ("stepedit.js", "w.gone(r, (pre) => testReport(w, t, r, pre))", "w.gone(r)", "«1/3 bước đạt»"),
    "kết quả muộn gắn vào bước đã sửa": ("stepedit.js", " && JSON.stringify(s) === JSON.stringify(t.sent[i])", "", "KHÔNG gắn dấu vào bước đã khác"),
    "kết quả muộn đè lượt mới": ("stepedit.js", "STEP_RUN.get(s) === w.id && ", "", "không đè dấu của lượt mới"),
    "«Chạy» trả lời muộn chỉ nói một dòng": ("groups.js", "w.gone(r, (pre) => { runReport(r, what, pre); if (r && r.copied) loadGroups(); })", "w.gone(r)", "«Chạy kịch bản» trả lời muộn"),
    "Setup trả lời muộn mất hộp hướng dẫn": ("devices.js", "      if (r && r.restart) noticeBox(", "      if (!pre && r && r.restart) noticeBox(", "Setup trả lời muộn"),
    "hộp nhập bị thay thì bỏ rơi": ("core.js", "  if (FORM_CLOSE) FORM_CLOSE(null);\n", "", "hộp nhập thứ hai thay hộp đầu"),
    "lưu không khoá": ("groups.js", '{ key: "save:" + GROUP.id }', '{ key: "save:" + Math.random() }', "KHÔNG gửi lần lưu thứ hai"),
    "lưu muộn vẫn chạy": ("groups.js", "if (s.late) { toast(", "if (false) { toast(", "«Chạy từ bước…»: lưu xong MUỘN"),
    "mở lại nhóm từ bản cũ (lỗi M1)": ("groups.js", "GROUPS.find(x => x.id === id) && pend ? pend.copy : ", "", "mở lại nhóm lúc đang lưu"),
    "lưu xong không kiểm đúng đối tượng": ("groups.js", "    if (GROUP === obj) {", "    if (GROUP) {", "đang mở nhóm KHÁC"),
    "danh sách nhóm không nhận bản vừa lưu": ("groups.js", "  if (at >= 0) GROUPS[at] = saved;\n", "", "đang ở danh sách nhóm lúc lưu xong"),
    "lần đọc cũ đè bản vừa lưu": ("groups.js", "  GROUPS_GOT = ++GROUPS_SEQ;\n", "", "đang ở danh sách nhóm lúc lưu xong"),
    "lưu hỏng mà bản mở lại coi như đã lưu": ("groups.js", 'GROUP_SNAP = "(lưu hỏng)"; ', "", "mà lần lưu HỎNG"),
    "toast phụ «Xong» khi có bước hỏng": ("core.js", "r.results.some(x => x && x.ok === false)", "false", "«Xong» trung tính"),
    "«Dừng tất cả» bỏ qua ok: false": ("run.js", "r && r.ok !== false && Number", "r && Number", "bị từ chối (ok: false)"),
    "cài công cụ muộn chỉ một dòng": ("monitor.js", "w.gone(r, say)", "w.gone(r)", "cài công cụ trả lời muộn"),
    "lateText bỏ «KHÔNG được»": ("core.js", 'o.ok === false ? "KHÔNG được" : ""', '""', "nói rõ «KHÔNG được»"),
    "«Chạy» muộn không đọc lại nhóm": ("groups.js", " if (r && r.copied) loadGroups();", "", "đọc lại nhóm"),
    "hộp sửa bước mất chỗ mà im": ("steps.js", "if (!ns || stepLost(list, s)) return;", "if (!ns || list.indexOf(s) < 0 || !flowLists().some(l => l.steps === list)) return;", "hộp SỬA bước"),
    "hộp thêm bước mất chỗ mà im": ("stepedit.js", "if (s && !stepLost(list)) addStep", "if (s) addStep", "hộp THÊM bước"),
    "nạp lại đè phần đang sửa thêm": ("groups.js", "    await loadGroups();                                  // nhóm ĐANG MỞ", "    await loadGroups(GROUP && GROUP.id, true);           // nhóm ĐANG MỞ","lưu xong ĐÚNG HẠN mà người dùng đã sửa thêm"),
    "mốc «đã lưu» = bản đang hiện": ("groups.js", "GROUP_SNAP = sent; ", "GROUP_SNAP = groupState(); ", "lưu xong ĐÚNG HẠN mà người dùng đã sửa thêm"),
    "tự điền số máy đã dừng": ("run.js", "Number.isInteger(r.stopped) ? r.stopped : null", "Number.isInteger(r.stopped) ? r.stopped : 2", "app trả lời không có số máy"),
    "không tính retry_after": ("stepedit.js", "num(s.retry_after) *", "0 *", "`retry_after`"),
    "ảnh chụp cũ đè ảnh mới": ("screen.js", "    if (!last()) return;\n", "", "chụp màn hình: ảnh cũ"),
    "ảnh «Xử lý tay» cũ đè ảnh mới": ("run.js", " || seq !== MANUAL.shot", "", "khung «Xử lý tay»: ảnh cũ"),
    "lượt quét board cũ đè lượt mới": ("esp.js", "seq < ESP_GOT || ", "", "quét board: danh sách"),
    "nút «Xử lý tay» không bật lại": ("run.js", 'forEach(b => b.disabled = false);\n  }, overdue', 'forEach(b => b);\n  }, overdue', "bật lại khi xong"),
    "«Dừng tất cả» chờ trạng thái mãi": ("run.js", "st = await inTime(API().run_status(), STOP_ALL_WAIT.status);", "st = await API().run_status();", "VẪN hỏi"),
    "«Dừng tất cả» bị chặn mà im": ("run.js", 'if (STOP_ALL_ASKING) { toast(', "if (STOP_ALL_ASKING) { ((...a) => 0)(", "bấm lần hai lúc đang đọc"),
    "quá hạn mà im": ("core.js", "w.note = toast(", "w.note = ((...a) => null)(", "quá hạn có báo"),
    "nhả cờ của việc không có chốt": ("core.js", "if (lim.free) release();", "release();", "GIỮ"),
    "trả lời muộn mở khoá lần sau": ("core.js", "    if (!w.on) return;\n    w.on = false;", "    w.on = false;", "bấm lại được"),
    "bấm lúc bị chặn mà im": ("core.js", "if (cur) { holdBlocked(cur); return null; }", "if (cur) return null;", "có báo đang chạy việc gì"),
    "tiếp tục không so mã đơn": ("run.js", "if (now.id !== was.id)", "if (false)", "đơn KHÁC"),
    "tiếp tục không xét thao tác tay mới": ("run.js", "if (now.must && !must)", "if (false)", "vừa có thao tác tay"),
}


def run(node, web):
    r = nodejs.run([node, "-e", PAGE_SETUP + CASES, json.dumps(HOLD), web, json.dumps(page_scripts())], capture_output=True, text=True, encoding="utf-8", timeout=120)
    try:
        return json.loads(r.stdout)
    except ValueError:
        return [[False, "chạy được mã giao diện bằng node", (r.returncode, r.stdout[-300:], r.stderr[-900:])]]


def main():
    static_part()
    node = shutil.which("node")
    if not node:
        print("  (BỎ QUA phần chạy mã giao diện: máy không có node)")
    else:
        print("== b. Mã thật của cả trang, Python im / trạng thái đổi giữa chừng ==")
        for good, name, ctx in run(node, WEB):
            ok(good, name, json.dumps(ctx, ensure_ascii=False)[:900])
        print("== c. Tự chứng minh: bỏ từng chốt (bản sao tạm) → phép kiểm tương ứng ĐỎ ==")
        tmp = tempfile.mkdtemp(prefix="uiholds-")
        try:
            def broken(k):                               # mỗi kiểu hỏng một thư mục riêng → chạy song song được
                name, old, new, _ = BREAKS[k]
                web = tempfile.mkdtemp(dir=tmp)
                for n in page_scripts():
                    src = open(os.path.join(WEB, n), encoding="utf-8").read()
                    if n == name:
                        assert old in src, (k, old)
                        src = src.replace(old, new, 1)
                    with open(os.path.join(web, n), "w", encoding="utf-8") as f:
                        f.write(src)
                return [r[1] for r in run(node, web) if not r[0]]
            with ThreadPoolExecutor(5) as pool:
                for what, bad in zip(BREAKS, pool.map(broken, BREAKS)):
                    ok(any(BREAKS[what][3] in b for b in bad), what, bad[:6])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
