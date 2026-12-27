// core.js — iPhone Farm Manager: phần DÙNG CHUNG của mọi trang (tệp nạp đầu tiên).
// Cầu nối tới backend (API() = window.pywebview.api, hàm nào cũng async), trạng thái chung của app, thoát HTML, thông báo nổi + hộp thoại
// nhập liệu, nhật ký, chuyển trang (showView), copy, nạp lại + tự động đọc lại. Việc khởi động (init) nằm ở main.js — tệp nạp sau cùng.

const $  = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
// API() bọc thêm một lớp: lệnh nào cũng được đếm «đã trả lời chưa» (countCall, ngay dưới); hàm nằm trong LONG_OPS (việc chạy lâu trên máy thật) còn được
// theo dõi bằng toast «đang chạy» (trackRun, bên dưới).
const _API_WRAP = new WeakMap();
const API = () => {
  const raw = window.pywebview.api;
  if (!raw || typeof Proxy === "undefined") return raw;
  let w = _API_WRAP.get(raw);
  if (!w) {
    w = new Proxy(raw, { get(t, k) {
      const f = t[k];
      if (typeof f !== "function") return f;
      const send = (a) => countCall(k, () => f.apply(t, a));
      return Object.prototype.hasOwnProperty.call(LONG_OPS, k) ? (...a) => trackRun(LONG_OPS[k], a, () => send(a)) : (...a) => send(a);
    } });
    _API_WRAP.set(raw, w);
  }
  return w;
};

/* ---- NHỊP HẸN GIỜ KHÔNG DỒN LỆNH ----
   Mỗi lệnh gửi sang Python mà trang không nhận được trả lời giữ MỘT luồng của app tới khi tắt app; nhịp 2 giây cứ gửi tiếp thì cửa sổ đứng 108 phút là
   ~1.000 luồng (máy thật 2026-12-26). Luật: nhịp hẹn giờ chỉ gửi khi `tickFree(các hàm nó sẽ gọi)`; gọi TAY sau một cú bấm thì không hỏi gì cả.
   Hạn chờ một câu trả lời là TICK_WAIT_MS, GẤP ĐÔI sau mỗi lệnh mất LIÊN TIẾP (có trả lời của một lệnh gửi SAU thì các lệnh mất trước đó thôi giữ nhịp):
     • cầu nối CÒN SỐNG mà mất riêng một câu → hạn không quá TICK_WAIT_MAX_MS (5 phút). «Còn sống» = từ lúc gửi lệnh mất đó, trang có nhận được gì từ
       Python: câu trả lời của bất kỳ hàm nào, hoặc «nhịp sống» __uiBeat Python đẩy lên 30 giây một lần lúc rảnh (gui.py — UiPusher);
     • cả cầu nối IM (cửa sổ đứng) → chỉ gấp đôi mãi: hỏi lại 5 phút một lần thì mỗi hàm giữ 288 luồng một ngày mà chẳng được gì.
   Chặn chung: cứ TICK_HELD_STEP lệnh mất (cộng mọi hàm, tính từ lần __uiAlive gần nhất) thì mọi hạn, cả trần 5 phút, gấp đôi thêm một lần.
   Trần tuyệt đối TICK_CAP_MS (30 phút) cho mọi hạn trên, để một đợt treo dài không làm nhịp chết sau khi Python sống lại: có hàm KHÁC đã được trả lời kể từ
   lúc gửi lệnh mất → trần tính riêng từng hàm; chưa hàm nào được trả lời → trần tính CHUNG cả trang (30 phút kể từ lệnh gần nhất của bất kỳ hàm nào): một
   lượt dò là đủ biết Python đã trả lời lại chưa, mười hàm cùng dò thì 7 ngày giữ hàng nghìn luồng.
   Sống lại thì nhịp chạy lại khi nào: các câu trả lời cũ về → ngay; mất hẳn mà cửa sổ từng bị báo đứng → lúc UiPusher dò được và đẩy __uiAlive (nó dò thưa
   nhất 30 phút một lần); không thì ở nhịp sống kế tiếp (30 giây một lần khi UiPusher rảnh) nếu trần 5 phút đã qua, chậm nhất là hết trần 30 phút.
   Số luồng sau 24 giờ / 7 ngày liên tục, ĐỨNG YÊN một trang (số của trang tốn nhất ở mỗi mốc), không tính các cú bấm tay (mỗi lệnh bấm tay mất trả lời thêm
   một luồng) — tests/test_ui_ticks.py:
     • cầu nối im: trang ~160 / ~740, UiPusher ~120 / ~410 → cả thảy ~280 / ~1.150, chạm 1.000 khoảng ngày thứ 6;
     • mọi hàm treo mà cầu nối còn sống: ~270 («Theo dõi») / ~1.060 («Nhóm & Kịch bản»).
   Đánh đổi: trần 15 phút thì phần tăng sau ngày đầu gấp đôi; không trần thì 7 ngày chỉ ~100 / ~350 luồng nhưng sống lại rồi vẫn nghỉ hàng giờ.
   Đồng hồ là performance.now(): giờ hệ thống lùi / nhảy không làm nhịp dừng. */
const TICK_WAIT_MS = 30000, TICK_WAIT_MAX_MS = 300000, TICK_CAP_MS = 1800000, TICK_HELD_STEP = 40;
// tên hàm → { open: số thứ tự → lúc gửi, của các lệnh CHƯA có trả lời; seen: số thứ tự lớn nhất đã có trả lời }
const CALLS = new Map();
// Các lệnh tới số này được gửi TRƯỚC lần gần nhất: LIFE_SEQ = trang nhận được gì đó từ Python; ANSWER_SEQ = có một câu trả lời; ALIVE_SEQ = __uiAlive
let CALL_SEQ = 0, LIFE_SEQ = 0, ANSWER_SEQ = 0, ALIVE_SEQ = 0;
let HELD = 0, SENT_AT = 0;             // số lệnh chưa có trả lời gửi từ lần __uiAlive gần nhất; lúc gửi lệnh gần nhất (của bất kỳ hàm nào)
function countCall(name, send) {       // gửi một lệnh + ghi sổ; trả về đúng lời hứa của lệnh đó (bị từ chối cũng là «đã trả lời»)
  const p = send();
  if (!p || typeof p.then !== "function") return p;
  if (!CALLS.has(name)) CALLS.set(name, { open: new Map(), seen: 0 });
  const c = CALLS.get(name), id = ++CALL_SEQ;
  const back = () => { c.open.delete(id); if (id > ALIVE_SEQ) HELD--; c.seen = Math.max(c.seen, id); LIFE_SEQ = ANSWER_SEQ = CALL_SEQ; };
  c.open.set(id, SENT_AT = performance.now()); HELD++;
  p.then(back, back);
  return p;
}
function tickFree(...names) {          // nhịp hẹn giờ gọi các hàm này được chưa? (chỉ hỏi, không ghi gì)
  const now = performance.now();
  return names.every(n => {
    const c = CALLS.get(n);
    let lost = 0, newest = 0, last = 0;            // các lệnh đang giữ nhịp: mấy lệnh, lệnh mới nhất là số mấy, gửi lúc nào
    if (c) for (const [id, at] of c.open) if (id > c.seen) { lost++; newest = id; last = at; }
    if (!lost) return true;
    const wait = TICK_WAIT_MS * 2 ** (lost - 1);
    return now - last >= (newest <= LIFE_SEQ ? Math.min(wait, TICK_WAIT_MAX_MS) : wait) * 2 ** Math.floor(HELD / TICK_HELD_STEP)
      || now - (newest <= ANSWER_SEQ ? last : SENT_AT) >= TICK_CAP_MS;
  });
}
window.__uiBeat = () => { LIFE_SEQ = CALL_SEQ; };                         // Python đẩy lúc rảnh: cầu nối còn sống
window.__uiAlive = () => { ALIVE_SEQ = CALL_SEQ; HELD = 0; CALLS.forEach(c => { c.seen = CALL_SEQ; }); };      // cửa sổ vừa hết đứng: thôi chờ các câu trả lời đã mất, nhịp chạy lại ngay
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

let DEVICES = [];
let DEVICES_READY = false;             // đã nạp danh sách máy ít nhất một lần (trước đó «không có máy» chỉ là chưa biết)
let DEVICES_LOADING = false;           // đang nạp danh sách máy (không nạp chồng)
let DEVICES_ERROR = "";                // lần nạp danh sách máy gần nhất bị lỗi gì ("" = nạp được)
let IOS = [];
let ESP = [];
let GROUPS = [];                       // danh sách nhóm
let GROUP = null;                      // nhóm đang chọn (bản sao để sửa)
let RUN_STATUS = {};                   // trạng thái chạy từng máy (poll)

/* ---- SỐ LIỆU ĐANG HIỆN LÀ CỦA LƯỢT HỎI NÀO ----
   Mỗi loại số liệu hỏi định kỳ có một sổ { turn: lượt hỏi thứ mấy, at / wall: lúc HỎI (đồng hồ đơn điệu để tính tuổi / giờ để hiện), note, where }.
   Tính từ lúc hỏi, không phải lúc trả lời: câu trả lời đi mất 5 phút thì số liệu đã cũ 5 phút. */
const RUN_DATA = { turn: 0, at: null, wall: 0, note: null, where: "" };      // của RUN_STATUS (pollStatus và pollMonitor cùng ghi)
const DATA_OLD_MS = 30000;             // cũ quá chừng này thì nói ra là số liệu của lúc nào
let DATA_TURN = 0;
const askData = () => ({ turn: ++DATA_TURN, at: performance.now(), wall: Date.now() / 1000 });
function takeData(o, ask) {            // nhận câu trả lời của lượt `ask`? Lượt CŨ mà về sau lượt mới hơn thì không: số cũ sẽ đè số mới
  if (ask.turn < o.turn) return false;
  Object.assign(o, ask);
  return true;
}
function dataAge(o, where, put) {      // số liệu cũ (Python im / chậm): một dòng nhỏ «Dữ liệu lúc…», `put(dòng)` đặt vào chỗ `where`; có số mới là mất
  const age = o.at === null ? 0 : performance.now() - o.at, old = age > DATA_OLD_MS;
  if (!o.note) {
    if (!old) return;
    o.note = document.createElement("div");
    o.note.className = "api-note";
  }
  o.note.hidden = !old;
  if (!old) return;
  if (o.where !== where) { o.where = where; put(o.note); }
  o.note.textContent = `Dữ liệu lúc ${monClock(o.wall, age > 12 * 3600000).slice(0, -3)}`;      // hh:mm, cũ quá nửa ngày thì kèm ngày
}
let SEL = null;                        // tên board đang chọn để thử (tab Nhóm)
let GROUP_PAGE = "list";               // tab Nhóm: "list" = danh sách nhóm, "detail" = trang quản lý 1 nhóm
let GROUP_SUB = "home";                // trong 1 nhóm: "home" = máy + danh sách kịch bản, "script" = trình sửa 1 kịch bản
let EDIT_SID = null;                   // id kịch bản đang sửa
let GROUP_SNAP = "";                   // ảnh chụp trạng thái nhóm lúc mở / lưu (để biết có thay đổi chưa lưu)
let SCREEN = { w: 0, h: 0 };
let FLOW = { id: "", name: "", steps: [] };   // bản steps đang dựng (của nhóm)
let ESP_SCANNED = false;               // đã quét ESP lần nào chưa (để tự quét khi mở tab)
let SCANNING = false;                  // đang quét board (serial) — hiện trạng thái "đang quét". Chỉ đổi qua setScanning()
let SCAN_WATCH = null;
const SCAN_MAX_MS = 45000;             // một lượt quét bình thường xong trong vài giây (các board được dò song song)
// Bật / hạ cờ «đang quét board». Quét xong thì backend gọi __scanDone để hạ cờ; lỡ MẤT tín hiệu đó (chế độ web rớt kết nối giữa lượt quét…)
// thì sau SCAN_MAX_MS tự coi như đã xong — không thì cờ bật mãi: tự đọc lại bị bỏ qua, «Nạp lại» không quét, trang «Theo dõi» đứng ở «Đang tìm máy…».
function setScanning(on) {
  SCANNING = !!on;
  if (SCAN_WATCH) { clearTimeout(SCAN_WATCH); SCAN_WATCH = null; }
  if (SCANNING) SCAN_WATCH = setTimeout(() => { SCAN_WATCH = null; if (SCANNING) window.__scanDone(); }, SCAN_MAX_MS);
}
let IOS_LOADING = false;               // đang tải danh sách iPhone qua USB

/* =========================================================
   Toasts + modal prompt + log
   ========================================================= */
// Thông báo nổi ở góc dưới. Cái nào cũng có nút × để đóng. LỖI ("bad") ở lại TOAST_BAD_MS (câu lỗi thường dài, phải đọc cho kịp — nhưng
// không ở lại mãi: lỗi cũ nằm lì sau khi đã hết lỗi thì gây hiểu nhầm); loại khác tự tắt sau 3,2 giây. `ms` tự chọn; `ms = 0` = ở lại tới
// khi đóng. Đang rê chuột vào thì chưa tắt (đang đọc / đang chép). Dòng ĐẦU của `msg` là câu chính; các dòng sau (vd nguyên văn lời của
// công cụ) hiện nhỏ + nhạt hơn ở dưới. Cùng một câu đang hiện thì không chồng thêm cái nữa (chỉ tính lại giờ); nhiều hơn TOAST_MAX cái
// thì đóng cái cũ nhất.
const TOAST_MAX = 4, TOAST_BAD_MS = 30000;
function toast(msg, kind = "", ms) {
  const icons = { ok: "✓", bad: "✕", warn: "!", "": "•" };
  const box = $("#toasts"), text = String(msg == null ? "" : msg), key = kind + "|" + text;
  const stay = ms === undefined ? (kind === "bad" ? TOAST_BAD_MS : 3200) : ms;
  const [head, ...more] = text.split("\n");
  const close = (t) => { clearTimeout(t._timer); t._timer = null; t.classList.add("out"); setTimeout(() => t.remove(), 260); };
  const held = () => !!(box.dataset && box.dataset.hold);      // đang có hộp hỏi: toast chưa tính giờ (toastsHold)
  const arm = (t) => { clearTimeout(t._timer); t._arm = () => arm(t); t._timer = stay > 0 && !held() ? setTimeout(() => close(t), stay) : null; };
  const shown = () => [...box.children].filter(t => !t.classList.contains("out"));
  const same = shown().find(t => t.dataset.key === key);
  if (same) { same._stay = stay === 0; arm(same); return same; }
  const t = document.createElement("div");
  t.className = "app-toast " + kind;
  t.dataset.key = key;
  t.setAttribute("role", kind === "bad" ? "alert" : "status");
  t.innerHTML = `<span class="ti">${icons[kind] || "•"}</span><span class="toast-msg">${esc(head)}${more.length ? `<span class="toast-sub">${esc(more.join("\n"))}</span>` : ""}</span>`
    + `<button type="button" class="toast-x" aria-label="Đóng thông báo" title="Đóng">×</button>`;
  t.querySelector(".toast-x").onclick = t._close = () => close(t);
  t.onmouseenter = () => { clearTimeout(t._timer); t._timer = null; };
  t.onmouseleave = () => { if (!t.classList.contains("out")) arm(t); };
  t._stay = stay === 0;
  box.appendChild(t);
  box.scrollTop = box.scrollHeight;      // chồng cao quá thì cuộn bên trong (style.css): luôn thấy cái mới nhất
  shown().filter(x => !x.classList.contains("run") && !x._stay).slice(0, -TOAST_MAX).forEach(close);     // toast «đang chạy» / «ở lại tới khi đóng» không bị đẩy ra
  arm(t);
  toastDock();
  return t;
}

// Hộp HỎI đang mở thì toast nằm dưới hộp, người dùng không đọc được → dừng giờ của mọi toast (đang hiện + mới tới); đóng hộp thì tính lại từ đầu.
// Toast «đang chạy» (trackRun) không có giờ nên không đổi gì. TOAST_MAX vẫn giữ số toast không dồn vô hạn.
function toastsHold(on) {
  const box = $("#toasts");
  if (!box) return;
  box.dataset.hold = on ? "1" : "";
  [...box.children].filter(t => t._arm && !t.classList.contains("out")).forEach(t => t._arm());
}

// Nút nhỏ góc DƯỚI-TRÁI: thu gọn cả chồng toast (không che nội dung) / mở lại. Thu gọn thì nút hiện số việc đang chạy (vòng xoay) + số
// thông báo đang có; nhớ lựa chọn qua lần mở app sau. Không có toast nào thì nút ẩn. Chồng toast đổi gì (thêm / đóng) thì nút tự cập nhật.
let TOASTS_MIN = false;
try { TOASTS_MIN = localStorage.getItem("toastsMin") === "1"; } catch (e) {}
let _DOCK_WATCH = null;
function toastDock() {
  const box = $("#toasts"), dock = $("#toast-dock");
  if (!box || !dock) return;
  if (!_DOCK_WATCH && typeof MutationObserver !== "undefined") {
    _DOCK_WATCH = new MutationObserver(() => toastDock());
    _DOCK_WATCH.observe(box, { childList: true, subtree: true, attributes: true, attributeFilter: ["class"] });
    dock.onclick = () => {
      TOASTS_MIN = !TOASTS_MIN;
      try { localStorage.setItem("toastsMin", TOASTS_MIN ? "1" : "0"); } catch (e) {}
      toastDock();
    };
  }
  const live = [...box.children].filter(t => !t.classList.contains("out"));
  const running = live.filter(t => t.classList.contains("run")).length;
  box.classList.toggle("min", TOASTS_MIN);
  dock.hidden = !live.length;
  dock.classList.toggle("min", TOASTS_MIN);
  dock.classList.toggle("busy", TOASTS_MIN && running > 0);
  // đang thu gọn mà có toast LỖI → nút đổi màu đỏ (lỗi không bị chìm hẳn trong con số)
  dock.classList.toggle("alert", TOASTS_MIN && live.some(t => t.classList.contains("bad")));
  const label = TOASTS_MIN ? (running ? `${running} đang chạy` : "") + (live.length - running ? `${running ? " · " : ""}${live.length - running} thông báo` : "") : "";
  const html = TOASTS_MIN ? `<span class="dock-ico" aria-hidden="true">${running ? "" : "▴"}</span><span>${esc(label)}</span>` : `<span aria-hidden="true">▾</span>`;
  if (dock.innerHTML !== html) dock.innerHTML = html;      // đồng hồ của toast «đang chạy» đổi mỗi giây: không vẽ lại nút (vòng xoay khỏi giật)
  dock.title = TOASTS_MIN ? "Mở thông báo (" + label + ")" : "Thu gọn thông báo (không che nội dung)";
  dock.setAttribute("aria-label", dock.title);
}

// Việc CHẠY LÂU trên máy thật: [tên việc, thời gian thường mất, vị trí tham số là tên máy / board (-1 = không ghi)]. Gọi qua API() là tự có
// toast «đang chạy» (trackRun). Không đưa các hàm đọc lại định kỳ / gọi khi mở trang (danh sách máy, trạng thái, gateway_sync, esp_scan,
// cleanup_scan…) vào đây: toast sẽ nháy liên tục.
const LONG_OPS = {
  iphone_setup: ["Setup iPhone", "thường 5–10 phút", 0],
  pointer_fix: ["Chỉnh con trỏ", "thường 2–6 phút", 0],
  iphone_proxy: ["Đặt proxy trên iPhone", "thường 2–4 phút", 0],
  catalog_check: ["Kiểm tra danh mục gói", "thường 1–2 phút", 0],
  board_reflash: ["Nạp lại firmware", "khoảng 30 giây", 0],
  board_erase: ["Xoá firmware", "", 0],
  board_restart: ["Khởi động lại board", "", 0],
  board_disconnect_bt: ["Ngắt Bluetooth", "", 0],
  esp_flash: ["Nạp firmware", "khoảng 30 giây", 1],
  esp_erase: ["Xoá firmware", "", 0],
  sys_install_tool: ["Cài công cụ", "", 0],
  probe_match: ["Dò iPhone của board", "", 0],
  ios_check: ["Kiểm tra iPhone", "", -1],
  rescan: ["Quét lại board", "", -1],
  test_flow: ["Chạy thử kịch bản", "", 0],
  test_api_steps: ["Chạy thử bước nhận đơn", "", 0],
  cleanup_run: ["Dọn dữ liệu cũ", "", -1],
  telegram_test: ["Gửi tin thử Telegram", "", -1],
  ai_screen_test: ["Thử hỏi AI", "", -1],
};
// việc xong nhanh hơn chừng này (ms) thì không hiện toast «đang chạy» (khỏi nháy)
const RUN_TOAST_AFTER = 700;
const fmtSecs = (s) => s < 60 ? s + " giây" : Math.floor(s / 60) + " phút" + (s % 60 ? " " + (s % 60) + " giây" : "");

// Toast «ĐANG CHẠY» của một việc: vòng xoay + đồng hồ đếm giây, không tự tắt, mỗi việc một toast (nhiều việc chạy cùng lúc thì hiện đủ cả).
// Việc xong → toast đó được thay bằng «Xong: …» / «Lỗi: …» kèm thời gian đã chạy (lời kết quả chi tiết vẫn do chỗ gọi báo như cũ).
function trackRun(op, args, call) {
  const [label, hint, at] = op;
  const who = at >= 0 && typeof args[at] === "string" && args[at] ? " · " + args[at] : "";
  const t0 = Date.now(), secs = () => Math.round((Date.now() - t0) / 1000);
  let el = null, tick = null;
  const sub = () => "đã chạy " + fmtSecs(secs()) + (hint ? " · " + hint : "");
  const timer = setTimeout(() => {
    const box = $("#toasts");
    if (!box) return;
    el = document.createElement("div");
    el.className = "app-toast run";
    el.setAttribute("role", "status");
    el.innerHTML = `<span class="ti" aria-hidden="true"></span><span class="toast-msg">Đang chạy: ${esc(label + who)}<span class="toast-sub">${esc(sub())}</span></span>`;
    box.appendChild(el);
    toastDock();                       // toast đầu tiên của phiên có thể là toast «đang chạy»: bật nút thu gọn (+ áp lựa chọn «thu gọn» đã nhớ)
    tick = setInterval(() => { const s = el.querySelector(".toast-sub"); if (s) s.textContent = sub(); }, 1000);
  }, RUN_TOAST_AFTER);
  const end = (kind, head) => {
    clearTimeout(timer); clearInterval(tick);
    if (!el) return;                   // xong nhanh: chưa hiện gì, khỏi báo thêm
    el.remove();
    toast(head + label + who + "\nsau " + fmtSecs(secs()), kind, kind === "ok" ? 5000 : 10000);
  };
  let p;
  try { p = Promise.resolve(call()); } catch (e) { end("bad", "Lỗi: "); throw e; }
  return p.then(r => {
    // «Xong» màu TRUNG TÍNH: chạy xong chưa chắc là thành công (vd chạy thử có bước hỏng vẫn trả ok) — kết quả chi tiết do chỗ gọi báo
    const bad = r && typeof r === "object" && (r.ok === false || (r.error && r.ok !== true)
      || (Array.isArray(r.results) && r.results.some(x => x && x.ok === false)));      // chạy thử: {ok: true, results: [{ok: false, …}]} = chạy được mà có bước HỎNG
    end(bad ? "warn" : "", bad ? "Xong (có lỗi): " : "Xong: ");
    return r;
  }, e => { end("bad", "Lỗi: "); throw e; });
}

/* ---- CHỜ PYTHON CÓ GIỚI HẠN + CỜ «ĐANG CHẠY» của từng việc ----
   Python có thể không bao giờ trả lời (luồng xử lý kẹt, cầu nối hỏng) mà cửa sổ vẫn sống. Quy tắc: KHÔNG cờ nào được giữ qua một lần chờ Python không
   giới hạn, và một lần bấm bị cờ chặn KHÔNG BAO GIỜ im lặng. */
const NO_REPLY = { noReply: true };     // inTime trả đúng đối tượng này khi hết hạn
async function inTime(p, ms) {          // chờ lời hứa `p` tối đa `ms`; `p` bị từ chối đúng hạn → ném lỗi như thường, sau hạn → bỏ qua
  let t = null;
  const late = new Promise(r => { t = setTimeout(() => r(NO_REPLY), ms); });
  try { return await Promise.race([p, late]); } finally { clearTimeout(t); }
}
// Mỗi LOẠI VIỆC: tên hiện cho người dùng · giới hạn chờ (≥ 2 lần thời gian lâu nhất mà giao diện hứa) · quá hạn thì `free` = NHẢ cờ (bấm lại được) hay
// giữ. Chỉ nhả khi chạy trùng chắc chắn không hại: phía Python TỪ CHỐI lần thứ hai (ghi ngay cạnh), hoặc việc chỉ đọc / lặp lại không đổi gì.
// Không có chốt như vậy → giữ khoá tới khi có trả lời, và vẫn phải báo.
const MIN_MS = 60000;
const WORK = {
  "setup":         { what: "Setup iPhone", ms: 30 * MIN_MS, free: true },            // «5–10 phút» · gui._Using → control.Claims.acquire
  "pointer":       { what: "Chỉnh con trỏ", ms: 15 * MIN_MS, free: true },           // «2–6 phút» · _Using
  "proxy":         { what: "Đặt proxy trên iPhone", ms: 10 * MIN_MS, free: true },   // «2–4 phút» · _Using
  "catalog":       { what: "Kiểm tra danh mục gói", ms: 8 * MIN_MS, free: true },    // «1–2 phút» · _Using
  "board-reflash": { what: "Nạp lại firmware", ms: 10 * MIN_MS, free: false },       // «30 giây» · gui.esp_flash chỉ XẾP HÀNG ở MGR.lock → lần hai vẫn chạy
  "board-erase":   { what: "Xoá firmware", ms: 5 * MIN_MS, free: false },            // «10 giây» · gui.esp_erase: như trên
  "board-driver":  { what: "Cài lại driver board", ms: 20 * MIN_MS, free: true },    // sysinfo._exclusive từ chối
  "esp-flash":     { what: "Nạp firmware", ms: 10 * MIN_MS, free: false },
  "esp-erase":     { what: "Xoá sạch flash", ms: 5 * MIN_MS, free: false },
  "esp-chip":      { what: "Đọc thông tin chip", ms: 3 * MIN_MS, free: false },      // «5 giây» · chỉ xếp hàng ở MGR.lock
  "esp-restart":   { what: "Khởi động lại board", ms: 3 * MIN_MS, free: true },      // «10 giây» · gui._board_op → _Using
  "esp-btoff":     { what: "Huỷ kết nối Bluetooth", ms: 3 * MIN_MS, free: true },    // _board_op → _Using
  "ios-pair":      { what: "Ghép nối iPhone", ms: 5 * MIN_MS, free: false },         // iosdev.pair / reveal / mount_ddi: không chốt nào
  "ios-devmode":   { what: "Hiện mục Developer Mode", ms: 3 * MIN_MS, free: false },
  "ios-mount":     { what: "Mount DDI", ms: 10 * MIN_MS, free: false },
  "probe":         { what: "Dò iPhone của board", ms: 10 * MIN_MS, free: false },    // gui.probe_match không giữ chỗ trong Claims
  "test":          { what: "Chạy thử", ms: 10 * MIN_MS, free: true },                // + 2 lần thời gian chờ ghi trong các bước (testLimit) · _Using
  "tool":          { what: "Cài / gỡ công cụ", ms: 30 * MIN_MS, free: true },        // sysinfo._exclusive từ chối
  "clean":         { what: "Dọn dữ liệu cũ", ms: 10 * MIN_MS, free: false },         // gui.cleanup_run không có khoá
  "manual":        { what: "Thao tác tay", ms: 3 * MIN_MS, free: true },             // runner.HoldRequests.enter / Claims.acquire từ chối
  "save":          { what: "Lưu nhóm / kịch bản", ms: MIN_MS, free: false },         // lần lưu cũ tới SAU lần lưu mới thì ghi đè bản mới → không nhả
  "run":           { what: "Chạy kịch bản", ms: 2 * MIN_MS, free: true },            // Claims.start + runner.start_machine: máy đang chạy thì không chạy thêm
  "stop":          { what: "Dừng kịch bản", ms: 15000, free: true },                 // gửi lại lời dừng vô hại — nút dừng luôn phải bấm lại được
  "adopt":         { what: "Chép bước cũ từ web nạp", ms: 2 * MIN_MS, free: true },  // store.adopt_gateway_steps: đã đánh dấu thì không chép lần nữa
  "scan":          { what: "Quét board", ms: SCAN_MAX_MS, free: true },              // chỉ đọc
  "devices":       { what: "Tải danh sách máy", ms: MIN_MS, free: true },            // chỉ đọc
  "overview":      { what: "Kiểm tra hệ thống", ms: 3 * MIN_MS, free: true },        // chỉ đọc
  "shot":          { what: "Chụp màn hình", ms: MIN_MS, free: true },                // chỉ đọc (qua USB)
  "ble":           { what: "Hỏi trạng thái Bluetooth", ms: MIN_MS, free: true },     // chỉ đọc · _Using
  "gateway":       { what: "Kiểm tra web nạp", ms: 2 * MIN_MS, free: true },         // chỉ đọc
  "telegram":      { what: "Telegram", ms: 2 * MIN_MS, free: false },                // lưu cấu hình / gửi tin: không chốt
  "ai":            { what: "Cấu hình AI", ms: 3 * MIN_MS, free: false },             // lưu cấu hình / hỏi AI (tốn tiền) / đổi khoá: không chốt
};
const HOLDS = new Map();                // khoá → lần giữ cờ đang chạy
let HOLD_SEQ = 0;
const holdName = (w) => WORK[w.kind].what + (w.who ? " · " + w.who : "");
function holdBlocked(w) {               // một lần bấm vừa bị cờ của `w` chặn: nói việc gì đang chạy
  toast(`«${holdName(w)}» đang chạy rồi (${fmtSecs(Math.round((Date.now() - w.at) / 1000))}) — chờ xong rồi bấm lại`
    + (w.late ? "\nApp chưa trả lời việc này: xem «farm status» / nhật ký. Chắc chắn việc đã dừng thì bấm «Tải lại GD» để mở khoá" : ""), "warn", w.late ? 10000 : undefined);
}
// Câu trả lời tới muộn nói gì, một dòng: được / không được + lời của Python. Chỉ đủ cho việc mà mọi thứ cần biết nằm trong `msg` / `error` / `log`; việc có
// kết quả nhiều phần (từng bước, danh sách máy, việc phải tự làm tiếp…) thì chỗ gọi tự báo qua tham số `say` của w.gone.
function lateText(r) {
  if (r instanceof Error) return "lỗi: " + r.message;
  const o = r && typeof r === "object" ? r : {};
  const said = o.msg || o.error || String(o.log || "").split("\n").filter(Boolean).pop() || "";
  const head = o.ok === true ? "xong" : o.ok === false ? "KHÔNG được" : "";
  return [head, said].filter(Boolean).join(" — ") || "không rõ kết quả";
}
// Bắt đầu MỘT lần giữ cờ của việc `kind` trên `who`; `btn` = nút xoay + khoá. Khoá trùng (nút khai data-busykey thì dùng nó, không thì opt.key, không thì
// «loại:máy») đang có lần chạy khác → báo + trả null: chỗ gọi phải dừng. Trả về lần giữ `w`:
//   w.end()    việc xong: trả cờ. Chỉ lần đầu có tác dụng, chỉ trả cờ của CHÍNH lần này (lần cũ đã hết hạn không mở khoá hộ lần mới);
//   w.gone(r, say)  gọi ngay khi có trả lời `r` (hoặc lỗi): true = lần này đã bị nhả cờ vì quá hạn → chỗ gọi dừng ở đó, không ghi đè gì của lần mới
//              hơn. `say(pre)` = tự báo ĐỦ nội dung câu trả lời (pre = lời dẫn «Trả lời MUỘN…»); không có thì báo + ghi nhật ký một dòng (lateText);
//   w.arm()    bắt đầu tính giờ — chỉ khi mở bằng opt.arm = false (còn phải hỏi NGƯỜI trước khi gọi Python: giờ đó không tính).
// opt: key · ms (giới hạn khác mặc định) · drop() dọn thêm lúc trả cờ · overdue() làm thêm lúc quá hạn · arm.
function holdWork(kind, who, btn, opt) {
  const o = opt || {}, lim = WORK[kind], key = busyKey(btn) || o.key || kind + ":" + (who || ""), cur = HOLDS.get(key);
  if (cur) { holdBlocked(cur); return null; }
  const w = { id: ++HOLD_SEQ, kind, who: who || "", key, on: true, done: false, late: false, at: Date.now(), timer: null, note: null };
  const unnote = () => { const t = w.note; w.note = null; if (t && t._close) t._close(); };
  const release = () => {
    if (!w.on) return;
    w.on = false;
    clearTimeout(w.timer);
    HOLDS.delete(key);
    busy(btn, false);
    if (o.drop) o.drop();
  };
  w.end = () => { if (w.on) w.done = true; unnote(); release(); };
  w.gone = (r, say) => {
    if (w.on || w.done) return false;    // (done: đã trả cờ đúng hạn — lỗi ném ra SAU đó là của phần vẽ, không phải trả lời muộn)
    unnote();
    const pre = `Trả lời MUỘN của lần bấm trước — «${holdName(w)}»: `;
    if (say && !(r instanceof Error)) { say(pre); return true; }
    log("⚠ " + pre + lateText(r), "bad");
    toast(pre + lateText(r), "warn", 15000);
    return true;
  };
  w.arm = () => {
    clearTimeout(w.timer);
    const ms = o.ms || lim.ms;
    w.timer = setTimeout(() => {
      if (!w.on) return;
      w.late = true;
      if (lim.free) release();
      w.note = toast(`«${holdName(w)}»: app chưa trả lời sau ${fmtSecs(Math.round(ms / 1000))}, việc có thể vẫn đang chạy — xem «farm status» / nhật ký trước khi bấm lại`
        + (lim.free ? "" : "\nNút của việc này vẫn khoá (app không tự chặn được lần chạy trùng). Chắc chắn việc đã dừng thì bấm «Tải lại GD» để mở khoá"), "bad", 0);
      if (o.overdue) o.overdue(w);
    }, ms);
  };
  HOLDS.set(key, w);
  busy(btn, true);
  if (o.arm !== false) w.arm();
  return w;
}

// Modal prompt — fields: [{key,label,value,placeholder}]. Trả về object {key:value} hoặc null nếu huỷ.
// Hộp nhập dùng CHUNG một khung: hộp mới thay hộp đang chờ thì hộp cũ kết thúc với null (như bấm Huỷ) — không lời hứa nào bị bỏ rơi.
let FORM_CLOSE = null;                 // hàm đóng của hộp nhập đang mở
function askForm(title, msg, fields) {
  if (FORM_CLOSE) FORM_CLOSE(null);
  return new Promise((resolve) => {
    const ov = $("#modal");
    $("#modal-title").textContent = title;
    $("#modal-msg").textContent = msg || "";
    const box = $("#modal-fields");
    box.innerHTML = "";
    fields.forEach((f, i) => {
      const wrap = document.createElement("div");
      if (f.type === "image") {                           // chỉ để XEM (ảnh mẫu của bước); `src` đã qua imageSrc()
        wrap.innerHTML = f.src ? `<img class="modal-thumb" src="${f.src}" alt="${esc(f.alt || "Hình cần bấm")}">` : `<div class="text-danger small">Ảnh của bước này không đọc được.</div>`;
        box.appendChild(wrap);
        return;
      }
      if (f.type === "select") {
        const opts = (f.options || []).map(o =>
          `<option value="${esc(o.value)}" ${String(o.value) === String(f.value) ? "selected" : ""}>${esc(o.label)}</option>`).join("");
        wrap.innerHTML = `<label>${esc(f.label)}</label>
          <select data-k="${esc(f.key)}" class="modal-select">${opts}</select>`;
      } else if (f.type === "textarea") {                 // ô nhiều dòng (Enter = xuống dòng, không phải «Xác nhận»)
        wrap.innerHTML = `<label>${esc(f.label)}</label>
          <textarea data-k="${esc(f.key)}" class="modal-select modal-area" rows="${f.rows || 4}" spellcheck="false" placeholder="${esc(f.placeholder ?? "")}">${esc(f.value ?? "")}</textarea>`;
      } else if (f.type === "check") {                    // ô tích (kết quả true / false)
        wrap.innerHTML = `<label class="d-flex gap-2 align-items-start"><input type="checkbox" class="form-check-input flex-shrink-0" data-k="${esc(f.key)}"><span>${esc(f.label)}</span></label>`;
      } else {
        wrap.innerHTML = `<label>${esc(f.label)}</label>
          <input type="${f.type === "password" ? "password" : "text"}" autocomplete="off" data-k="${esc(f.key)}" value="${esc(f.value ?? "")}" placeholder="${esc(f.placeholder ?? "")}">`;
      }
      if (f.vars && (f.vars.items.length || f.vars.note)) {      // dữ liệu của ĐƠN chèn được vào ô này: mỗi thứ một ô bấm
        wrap.insertAdjacentHTML("beforeend", varChips(f.vars));
        $$(".var-chip", wrap).forEach(b => b.onclick = () => insertAtCursor($("input, textarea", wrap), `{{${b.dataset.var}}}`));
      }
      box.appendChild(wrap);
    });
    ov.hidden = false;
    const first = box.querySelector("input, select, textarea"); if (first) { first.focus(); if (first.select && first.tagName !== "TEXTAREA") first.select(); }

    const close = FORM_CLOSE = (val) => {
      FORM_CLOSE = null;
      ov.hidden = true;
      $("#modal-ok").onclick = $("#modal-cancel").onclick = null;
      ov.onkeydown = null;
      resolve(val);
    };
    const collect = () => {
      const out = {};
      $$("#modal-fields input, #modal-fields select, #modal-fields textarea").forEach(inp => out[inp.dataset.k] = inp.type === "checkbox" ? inp.checked : inp.value);
      return out;
    };
    $("#modal-ok").onclick = () => close(collect());
    $("#modal-cancel").onclick = () => close(null);
    ov.onkeydown = (e) => {
      const own = e.target && (e.target.tagName === "TEXTAREA" || (e.target.classList && e.target.classList.contains("var-chip")));   // Enter ở đây có nghĩa riêng (xuống dòng / bấm ô)
      if (e.key === "Enter" && !own) { e.preventDefault(); close(collect()); }
      if (e.key === "Escape") { e.preventDefault(); close(null); }
    };
  });
}
async function askOne(title, label, value = "", placeholder = "", vars = null) {
  const r = await askForm(title, "", [{ key: "v", label, value, placeholder, vars }]);
  return r ? r.v : null;
}
// Hàng ô bấm «Lấy từ đơn» dưới một ô nhập: vars = {items: [{name, label, secret}], note}. Tên / nhãn đến từ web nạp → luôn thoát.
function varChips(vars) {
  const chips = vars.items.map(v =>
    `<button type="button" class="var-chip" data-var="${esc(v.name)}" title="Chèn {{${esc(v.name)}}} — lúc chạy, tool thay bằng giá trị trong đơn của khách">${v.secret ? `<i class="ti tabler-lock" aria-hidden="true"></i>` : ""}${esc(v.label)}</button>`).join("");
  return `<div class="modal-vars">${chips ? `<span class="modal-vars-title">Lấy từ đơn</span>${chips}` : ""}${vars.note ? `<span class="modal-vars-note">${esc(vars.note)}</span>` : ""}</div>`;
}
function insertAtCursor(inp, text) {   // chèn vào chỗ con trỏ (thay phần đang bôi), rồi đặt con trỏ ngay sau chỗ vừa chèn
  const a = inp.selectionStart ?? inp.value.length, z = inp.selectionEnd ?? inp.value.length;
  inp.value = inp.value.slice(0, a) + text + inp.value.slice(z);
  inp.focus();
  inp.setSelectionRange(a + text.length, a + text.length);
}

/* ---- HỘP HỎI «có chắc không» + HỘP THÔNG BÁO của app (#confirm-modal) ----
   Thay cho hộp sẵn có của trình duyệt: hộp đó làm ĐỨNG cả luồng JS của cửa sổ, Python đẩy lệnh sang không được trả lời → sau 30 giây app tự báo
   «giao diện KHÔNG PHẢN HỒI» (báo động giả). Hộp này không chặn gì: trang vẫn chạy bên dưới, nên chỗ gọi PHẢI `await` và phải kiểm lại những gì
   câu hỏi đã nêu trước khi làm.
     await confirmBox(câu hỏi) → true CHỈ khi người dùng chủ động bấm «Đồng ý»; mọi cách đóng khác → false.
     noticeBox(câu báo)        → một nút «Đã hiểu».
   Mỗi lúc một hộp; lời gọi đến sau xếp hàng. Phím nghe ở `window`, pha bắt: tiêu điểm có lạc ra ngoài hộp thì phím cũng không tới được trang phía sau. */
const ASK_GUARD_MS = 400;              // hộp vừa hiện: nút chính chưa nhận (bấm đúp / giữ Enter ở nút gốc không thành «Đồng ý»)
const ASKS = [];                       // các hộp đang chờ tới lượt
let ASK = null;                        // hộp đang hiện: {title, msg, ok, cancel, done, at: lúc hiện, down: lúc bắt đầu nhấn nút chính, back: [phần tử trả tiêu điểm về], on: phần tử trong hộp đang giữ tiêu điểm}
let ASK_HELD = "";                     // phím vừa đóng hộp mà người dùng còn đang giữ: các lần lặp của nó không được rơi xuống trang
let ASK_BOUND = false;
const askClock = () => typeof performance !== "undefined" ? performance.now() : Date.now();

function confirmBox(msg) { return askBox({ title: "Xác nhận", msg, ok: "Đồng ý", cancel: true }); }
async function noticeBox(msg) { await askBox({ title: "Lưu ý", msg, ok: "Đã hiểu", cancel: false }); }

function askPending() { return !!ASK || ASKS.length > 0; }             // có hộp hỏi / thông báo nào đang mở hoặc đang xếp hàng không
// Lúc sự kiện XẢY RA (trang bận thì xử lý muộn hơn) — theo cùng đồng hồ với ASK.at
function askWhen(e) { const now = askClock(); return e && e.timeStamp > 0 && e.timeStamp <= now ? e.timeStamp : now; }

function askBox(q) {
  return new Promise((done) => { ASKS.push(Object.assign({}, q, { done })); askNext(); });
}
function askNext() {
  if (ASK || !ASKS.length) return;
  const ov = $("#confirm-modal"), ok = $("#confirm-ok"), no = $("#confirm-cancel"), msg = $("#confirm-msg");
  if (!ov || !ok || !no || !msg) { ASKS.splice(0).forEach(q => q.done(false)); return; }      // trang thiếu hộp: không bao giờ coi như đã đồng ý
  ASK = ASKS.shift();
  ASK.back = [document.activeElement];
  $("#confirm-title").textContent = ASK.title;
  msg.textContent = String(ASK.msg == null ? "" : ASK.msg);             // chữ thường, không bao giờ là HTML (có tên máy, lý do giữ… từ ngoài)
  ok.textContent = ASK.ok;
  no.hidden = !ASK.cancel;
  ov.dataset.ask = ASK.cancel ? "1" : "";
  if (!ASK_BOUND) {
    ASK_BOUND = true;
    window.addEventListener("keydown", askKeyDown, true);
    window.addEventListener("keyup", askKeyUp, true);
    document.addEventListener("focusin", askFocusIn, true);
  }
  // Lúc BẮT ĐẦU nhấn nút chính. Một lần chạm phát pointerdown → (touchstart) → … nhả … → mousedown: chỉ tính loại đầu tiên mà trình duyệt có.
  ok.onpointerdown = (e) => { if (ASK) { ASK.kind = "pointer"; ASK.down = askWhen(e); } };
  ok.ontouchstart = (e) => { if (ASK && ASK.kind !== "pointer") { ASK.kind = "touch"; ASK.down = askWhen(e); } };
  ok.onmousedown = (e) => { if (ASK && !ASK.kind) ASK.down = askWhen(e); };
  ok.onclick = (e) => askPress(true, e);
  no.onclick = (e) => askPress(false, e);
  ov.onmousedown = (e) => { if (!askButtons().includes(e.target) && e.target !== msg) e.preventDefault(); };   // bấm lên lớp phủ: không làm gì, không mất tiêu điểm
  document.documentElement.classList.add("ask-open");      // toast nằm DƯỚI hộp trong lúc hộp mở (style.css): không gì che được chữ / nút của câu hỏi
  toastsHold(ASK.cancel);
  ov.hidden = false;
  msg.scrollTop = 0;
  ASK.at = askClock();
  askFocus(ok);
}
function askButtons() { return ASK && ASK.cancel ? [$("#confirm-cancel"), $("#confirm-ok")] : [$("#confirm-ok")]; }
function askFocus(el) { ASK.on = el; try { el.focus(); } catch (e) { /* lỗi tiêu điểm không được làm hỏng câu hỏi */ } }
function askPress(yes, e) {
  if (!ASK) return;
  if (yes) {
    // Tính theo lúc bắt đầu NHẤN, không theo lúc nhả (click). Click của chuột / chạm (detail > 0) mà không có lần nhấn nào trên nút này kể từ khi
    // hộp hiện = nhấn từ trước rồi nhả ở đây → bỏ. Không có lần nhấn (phím, trình đọc màn hình) → tính theo chính sự kiện.
    const down = e && e.type === "keydown" ? undefined : ASK.down;
    ASK.down = undefined;
    if ((e && e.repeat) || (down === undefined && e && e.detail > 0)) return;
    if ((down === undefined ? askWhen(e) : down) - ASK.at < ASK_GUARD_MS) return;
  }
  askClose(yes);
}
function askClose(yes) {
  const q = ASK;
  ASK = null;
  q.done(yes);                          // TRƯỚC mọi việc dọn dẹp: có lỗi gì bên dưới thì lời hứa cũng đã được trả lời (chỗ gọi chạy tiếp sau khi hàm này xong)
  $("#confirm-modal").hidden = true;
  document.documentElement.classList.remove("ask-open");
  toastsHold(false);
  const back = q.back.filter(el => el && el.isConnected && el !== document.body).pop();
  if (back) try { back.focus(); } catch (e) { /* mất chỗ trả tiêu điểm thì thôi: hộp kế tiếp vẫn phải hiện */ }
  askNext();
}
function askKeyDown(e) {
  const eat = () => { e.preventDefault(); e.stopPropagation(); };
  if (!ASK) {
    if (ASK_HELD && e.repeat && e.key === ASK_HELD) eat(); else ASK_HELD = "";
    return;
  }
  e.stopPropagation();
  const btns = askButtons(), at = document.activeElement, msg = $("#confirm-msg"), i = btns.indexOf(at);
  const act = e.key === "Enter" || e.key === " ", move = { ArrowDown: 40, ArrowUp: -40, PageDown: 200, PageUp: -200 }[e.key];
  if (act || e.key === "Escape" || e.key === "Tab") {
    e.preventDefault();
    if (e.repeat || e.isComposing) return;
    if (e.key === "Tab") { askFocus(i < 0 ? btns[btns.length - 1] : btns[(i + (e.shiftKey ? -1 : 1) + btns.length) % btns.length]); return; }
    if (e.key === "Escape") { ASK_HELD = e.key; askPress(false, e); return; }
    if (e.ctrlKey || e.altKey || e.metaKey) return;
    if (i >= 0) { ASK_HELD = e.key; askPress(at === $("#confirm-ok"), e); }        // tác động lên nút ĐANG giữ tiêu điểm
    else if (at !== msg) askFocus(ASK.on);
  } else if (move && at !== msg) { e.preventDefault(); msg.scrollTop += move; }     // câu dài: cuộn được bằng phím dù tiêu điểm ở nút
}
function askKeyUp(e) {
  if (!ASK && !(ASK_HELD && e.key === ASK_HELD)) return;
  if (!ASK) ASK_HELD = "";
  e.stopPropagation();
}
// Tiêu điểm chạy ra ngoài lúc hộp đang mở (vd một hộp nhập vừa mở bên dưới tự nhận con trỏ): kéo về hộp, nhớ chỗ đó để trả lại khi đóng.
function askFocusIn(e) {
  if (!ASK) return;
  const el = e.target;
  if ($("#confirm-modal").contains(el)) { ASK.on = el; return; }
  if (!(el.closest && el.closest("#toasts, #toast-dock"))) ASK.back.push(el);
  askFocus(ASK.on);
}

function log(line, kind = "") {
  const el = $("#log");
  const cls = kind === "ok" ? "lok" : kind === "bad" ? "lbad" : "";
  el.innerHTML += `<span class="${cls}">${esc(line)}</span>\n`;
  el.scrollTop = el.scrollHeight;
  const last = $("#log-last");                                   // khung nhật ký đang gập: dòng mới nhất vẫn thấy được ở tiêu đề
  if (last) { last.textContent = String(line).trim(); last.className = "ed-log-last" + (cls ? " " + cls : ""); }
}

let BOOT_FAILED = false;               // init() hỏng giữa chừng (main.js): dòng trạng thái đứng ở «lỗi», việc tải ngầm xong sau đó không được đổi lại thành «Đã kết nối»
function setConn(ok, text) {
  if (BOOT_FAILED) { ok = false; text = "Khởi động lỗi"; }
  const dot = $("#conn-dot");
  dot.className = "conn-dot " + (ok ? "ok" : "bad");
  $("#conn-text").textContent = text;
}

// Nút đang chạy việc dài (vòng xoay + khoá bấm). Bảng thiết bị / iPhone VẼ LẠI theo chu kỳ (nạp lại danh sách) → nút cũ bị thay bằng nút mới
// không còn vòng xoay, bấm lại được giữa lúc Setup đang chạy (đo thật máy phụ 2026-12-20). Nút nằm trong bảng tự vẽ lại thì khai
// `data-busykey="<việc>:<máy>"` (chỉ nút khai mới được nhớ — nút khác giữ cách cũ: có chỗ cố ý bật xoay rồi để vẽ lại tự xoá): busy() nhớ khoá
// đang chạy, nút cùng khoá vừa được vẽ lại tự có vòng xoay; xong thì nút đang hiện (dù là nút mới) mới trả lại như cũ.
// Đây chỉ là phần NHÌN THẤY của nút. Việc nào chờ Python thì gọi qua holdWork (giới hạn chờ + chặn chạy trùng), không gọi busy() thẳng.
const BUSY_KEYS = new Map();          // khoá → số việc đang chạy
let _BUSY_WATCH = null;

function busyKey(btn) {
  return (btn && btn.dataset && btn.dataset.busykey) || "";
}

function _busyLook(btn, on) {
  if (on) {
    if (btn.dataset._busy) return;    // đã xoay — không ghi đè chữ / trạng thái gốc bằng vòng xoay
    btn.dataset._busy = "1";
    btn.dataset._html = btn.innerHTML;
    btn.dataset._dis = btn.disabled ? "1" : "";
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:14px;height:14px;border-width:2px"></span>`;
  } else {
    btn.disabled = btn.dataset._busy ? btn.dataset._dis === "1" : false;   // nút vốn bị khoá lúc vẽ thì vẫn khoá
    delete btn.dataset._busy;
    delete btn.dataset._dis;
    if (btn.dataset._html) btn.innerHTML = btn.dataset._html;
  }
}

// Gắn lại vòng xoay cho các nút vừa vẽ lại mà khoá còn đang chạy (gọi từ MutationObserver).
function busyReapply(root) {
  if (!BUSY_KEYS.size) return;
  for (const b of (root || document).querySelectorAll("button[data-busykey]")) {
    if (!b.dataset._busy && BUSY_KEYS.has(busyKey(b))) _busyLook(b, true);
  }
}

function busy(btn, on) {
  if (!btn) return;
  const key = busyKey(btn);
  if (key) {
    const n = (BUSY_KEYS.get(key) || 0) + (on ? 1 : -1);
    if (n > 0) BUSY_KEYS.set(key, n); else BUSY_KEYS.delete(key);
  }
  _busyLook(btn, on);
  if (on && key) busyReapply();         // bảng đã vẽ lại trước khi việc bắt đầu (vd trong lúc hộp hỏi mở): nút ĐANG HIỆN cùng khoá xoay + khoá ngay
  if (!on && key && !BUSY_KEYS.has(key)) {
    for (const b of document.querySelectorAll("button[data-busykey]")) {
      if (b !== btn && b.dataset._busy && busyKey(b) === key) _busyLook(b, false);
    }
  }
  if (on && key && !_BUSY_WATCH && typeof MutationObserver !== "undefined" && document.body) {
    _BUSY_WATCH = new MutationObserver(() => busyReapply());
    _BUSY_WATCH.observe(document.body, { childList: true, subtree: true });
  }
}

/* =========================================================
   View navigation
   ========================================================= */
let VIEW_SEQ = 0;                      // số lần mở trang: main.js bootGroups biết người dùng đã tự đổi trang chưa
function showView(name) {
  VIEW_SEQ++;
  const was = ($(".view.active") || {}).id;
  // Menu có 5 mục; mục nào gồm nhiều trang con (data-views) thì các trang con hiện thành thanh thẻ #subnav ở đầu trang.
  const link = $$(".app-nav").find(b => (b.dataset.views || b.dataset.view).split(" ").includes(name));
  $$(".app-nav").forEach(b => b.closest(".menu-item").classList.toggle("active", b === link));
  $$(".view").forEach(v => v.classList.toggle("active", v.id === "view-" + name));
  const subs = $$(".app-sub").filter(b => { const mine = !!link && b.dataset.page === link.dataset.view; b.hidden = !mine; b.classList.toggle("active", b.dataset.view === name); return mine; });
  const bar = $("#subnav"); if (bar) bar.hidden = subs.length < 2;
  const pt = document.getElementById("page-title"), label = link && link.querySelector("div");
  if (pt) pt.textContent = label ? label.textContent : "";
  if (name === "overview") loadOverview();
  if (name === "gateway") loadGateway();
  if (name === "flows") {
    if (was === "view-flows" && GROUP_PAGE === "detail") backToList();   // bấm lại mục menu khi đang ở 1 nhóm → về danh sách
    (async () => { await loadGroups(); await loadGateway(); })();
    loadRunLog(); startStatusPoll();
  } else if (name === "devices") { startStatusPoll(); }
  else { stopStatusPoll(); }
  if (name === "monitor") startMonitor(); else stopMonitor();
  if (name === "esp" && !ESP_SCANNED) espScan();   // tự quét lần đầu mở tab ESP
  if (name === "ai") loadAI();
  if (name === "alerts") loadAlerts();
  if (name === "wallets") loadWallets();
}

async function copyText(t) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(t);
    } else {
      // pywebview (file://) không có clipboard API → fallback execCommand
      const ta = document.createElement("textarea");
      ta.value = t; ta.style.position = "fixed"; ta.style.top = "-1000px"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.focus(); ta.select();
      document.execCommand("copy"); ta.remove();
    }
    toast("Đã copy", "ok");
  } catch (e) { toast("Không copy được — tự bôi đen & copy", "warn"); }
}

/* =========================================================
   Nạp lại + tự động đọc lại (áp dụng toàn app)
   ========================================================= */
let AUTO_SECS = 0, AUTO_TIMER = null;

function refreshCurrentView(manual = false) {
  // bỏ qua khi đang quét/dò hoặc đang mở hộp thoại để không gián đoạn thao tác
  if (PROBING) { if (manual) toast("Đang dò máy — chờ xong rồi bấm «Nạp lại»", "warn"); return; }
  if (SCANNING && !manual) return;
  const m1 = $("#modal"), m2 = $("#ready-modal"), m3 = $("#probe-modal"), m4 = $("#confirm-modal");
  if (!manual && ((m1 && !m1.hidden) || (m2 && !m2.hidden) || (m3 && !m3.hidden))) return;
  if (!manual && m4 && !m4.hidden && m4.dataset.ask) return;      // đang hỏi có / không (hộp thông báo thì không tính: nó có thể nằm đó rất lâu)
  const active = $(".view.active");
  const id = active ? active.id : "";
  if (id === "view-overview") loadOverview();
  else if (id === "view-monitor") refreshMonitor(manual);
  else if (id === "view-esp" || id === "view-devices") { if (!SCANNING) espScan(); else toast("Đang quét board rồi — chờ xong rồi bấm lại", "warn"); }      // (lượt TỰ đọc lại đã dừng ở trên)
  else if (id === "view-flows") loadDevices();
  else if (id === "view-ai") loadAI();             // trang AI không đụng cổng serial → không quét board
  else if (id === "view-gateway") loadGateway();   // trang Web nạp: kiểm lại kết nối, không quét board
  else espScan();
}

// Các hàm mà một lượt TỰ đọc lại của trang đang mở gọi tới (kể cả phần chạy tiếp khi quét xong) — hàm nào trong đó chưa trả lời thì lượt này bỏ qua.
const AUTO_CALLS = { "view-overview": ["sys_overview", "cleanup_scan"], "view-flows": ["list_devices", "ios_list"], "view-ai": ["ai_info"],
                     "view-gateway": ["gateway_get", "gateway_pools", "gateway_pool"], "": ["esp_scan", "list_devices", "ios_list", "esp_missing", "esp_why_empty"] };
const autoCalls = () => AUTO_CALLS[($(".view.active") || {}).id] || AUTO_CALLS[""];

function setAuto(secs) {
  AUTO_SECS = secs | 0;
  try { localStorage.setItem("ipf-auto", String(AUTO_SECS)); } catch (e) {}
  if (AUTO_TIMER) { clearInterval(AUTO_TIMER); AUTO_TIMER = null; }
  if (AUTO_SECS > 0) AUTO_TIMER = setInterval(() => { if (tickFree(...autoCalls())) refreshCurrentView(false); }, AUTO_SECS * 1000);
}
