// monitor.js — hai trang để XEM: «Theo dõi» (máy nào đang chạy bước nào + lịch sử theo máy / theo đơn; tự hỏi lại mỗi 2 giây khi đang mở)
// và «Hệ thống» (hệ điều hành, thư viện Python, công cụ hệ thống — kèm nút cài cái còn thiếu).

/* =========================================================
   THEO DÕI — máy nào đang chạy bước nào + lịch sử theo máy / theo đơn (dữ liệu từ app/history.py)
   ========================================================= */
// turn / at / wall / note / where: lượt hỏi ra MON.live đang hiện (core.js — takeData, dataAge)
let MON = { timer: null, live: {}, now: 0, machine: "", events: [], tab: "machine", sig: "", order: null, turn: 0, at: null, wall: 0, note: null, where: "" };

// Khoảng thời gian đọc được: «6 giây», «2 phút 10 giây», «1 giờ 3 phút».
function monDur(sec) {
  sec = Math.max(0, Math.round(Number(sec) || 0));
  if (sec < 60) return `${sec} giây`;
  if (sec < 3600) return `${Math.floor(sec / 60)} phút` + (sec % 60 ? ` ${sec % 60} giây` : "");
  return `${Math.floor(sec / 3600)} giờ` + (Math.floor(sec % 3600 / 60) ? ` ${Math.floor(sec % 3600 / 60)} phút` : "");
}
function monClock(t, withDay) {               // giờ địa phương HH:MM:SS (kèm ngày/tháng nếu cần)
  const d = new Date((Number(t) || 0) * 1000), p = (n) => String(n).padStart(2, "0");
  const hm = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  return withDay ? `${p(d.getDate())}/${p(d.getMonth() + 1)} ${hm}` : hm;
}
// Kết quả của một đơn → [chữ, kiểu nhãn]
function monResult(r) {
  return ({ done: ["Hoàn tất", "ok"], failed: ["Thất bại", "bad"], review: ["Chờ đối soát", "warn"], error: ["Bộ chạy lỗi giữa chừng", "bad"],
            paused: ["Tạm dừng chờ khách", "warn"], stale: ["Bỏ — đơn đã sang lần chạy khác", "mut"],
            pause_unsure: ["Không chắc web đã nhận tạm dừng — kiểm tra đơn", "bad"],
            // «kẹt sau đăng nhập»: máy dừng khi đơn còn TREO (giữ tài khoản khách) / quản trị đã xử lý đơn treo trên web
            held: ["Đơn đang treo — máy dừng, giữ tài khoản khách", "warn"], hold_ended: ["Đơn treo đã được quản trị xử lý trên web", "mut"],
            // sổ đơn không ghi được → kết quả CHƯA gửi web nạp (đơn có thể đã mua) — tuyệt đối không phải «web đã đóng đơn»
            unlogged: ["Không ghi được sổ đơn — chưa gửi kết quả, cần đối soát", "bad"] })[r] || ["Web nạp đã đóng đơn", "mut"];
}
function monItems(items) {                    // «1050 Coins ×2, Gói khởi đầu ×1»
  return (Array.isArray(items) ? items : []).map(it => `${(it && (it.name || it.code)) || "?"} ×${(it && it.qty) || 1}`).join(", ");
}
// Việc một máy ĐANG làm → {head, step, since}: «nạp Efootball · đơn T-12», «Đăng nhập · bước 5/16 — Bấm vào chữ «Login»», mốc bắt đầu bước.
function monLiveLine(v) {
  if (!v) return null;
  const head = [v.kind, [v.group, v.script].filter(Boolean).join(" · "), v.order ? `đơn ${v.order.ref || v.order.id}` : ""].filter(Boolean).join(" — ");
  const st = v.step, la = v.last;
  const pos = (x) => [x.phase, x.i ? `bước ${x.i}${x.n ? "/" + x.n : ""}` : ""].filter(Boolean).join(" · ");
  if (st) return { head, step: [pos(st), st.what].filter(Boolean).join(" — "), since: st.since, running: true };
  if (la) return { head, step: [pos(la), la.what].filter(Boolean).join(" — "), since: la.t, running: false, ok: !!la.ok, msg: la.msg || "" };
  return { head, step: v.phase || "", since: v.since, running: false };
}
// Các sự kiện (cũ → mới) gom thành TỪNG LƯỢT CHẠY, lượt mới nhất đứng trước: [{run: sự kiện run_begin | null, end: run_end | null, items: [...]}]
function monGroup(events) {
  const blocks = [];
  let cur = null;
  (Array.isArray(events) ? events : []).forEach(e => {
    if (!e || typeof e !== "object") return;
    const rid = e.ev === "run_begin" ? e.id : (e.run || null);
    if (!cur || cur.id !== rid) { cur = { id: rid, run: null, end: null, items: [] }; blocks.push(cur); }
    if (e.ev === "run_begin") cur.run = e;
    else if (e.ev === "run_end") cur.end = e;
    else cur.items.push(e);
  });
  return blocks.reverse();
}
function monEventHtml(e) {                    // một dòng của lịch sử; mọi chữ lấy từ dữ liệu đều được thoát
  if (e.ev === "step") {
    const pos = [e.phase, e.i ? `${e.i}${e.n ? "/" + e.n : ""}` : ""].filter(Boolean).join(" ");
    return `<div class="mon-ev ${e.ok ? "ok" : "bad"}"><span class="mon-mark">${e.ok ? "✓" : "✗"}</span><span class="mon-t">${monClock(e.t)}</span>`
      + `<span class="mon-what">${pos ? `<span class="mon-pos">${esc(pos)}</span>` : ""}${esc(e.what || "")}${e.msg ? `<span class="mon-msg"> — ${esc(e.msg)}</span>` : ""}</span>`
      + `<span class="mon-dur">${esc(monDur(e.dur))}</span></div>`;
  }
  if (e.ev === "order_begin") return `<div class="mon-ev order"><span class="mon-mark">▸</span><span class="mon-t">${monClock(e.t)}</span><span class="mon-what"><b>Đơn ${esc(e.ref || e.order || "")}</b>${e.resumed ? " (làm tiếp)" : ""} — ${esc(monItems(e.items) || "không có gói")}</span></div>`;
  if (e.ev === "order_end") {
    const [label, cls] = monResult(e.result);
    return `<div class="mon-ev order"><span class="mon-mark">■</span><span class="mon-t">${monClock(e.t)}</span><span class="mon-what"><b>Đơn ${esc(e.ref || e.order || "")}</b> <span class="pill ${cls}">${esc(label)}</span>${e.msg ? `<span class="mon-msg"> — ${esc(e.msg)}</span>` : ""}</span><span class="mon-dur">${esc(monDur(e.dur))}</span></div>`;
  }
  if (e.ev === "note") return `<div class="mon-ev note ${e.kind === "bad" ? "bad" : ""}"><span class="mon-mark">·</span><span class="mon-t">${monClock(e.t)}</span><span class="mon-what">${esc(e.text || "")}</span></div>`;
  return "";
}
function monBlocksHtml(events, empty) {
  const blocks = monGroup(events);
  if (!blocks.length) return `<div class="api-note">${esc(empty)}</div>`;
  return blocks.map(b => {
    const r = b.run, first = r || b.items[0] || b.end || {};
    const title = r ? [r.kind, [r.group, r.script].filter(Boolean).join(" · ")].filter(Boolean).join(" — ") : "Thao tác lẻ (ngoài lượt chạy)";
    const tail = b.end ? `${b.end.status ? esc(b.end.status) + " · " : ""}${esc(monDur(b.end.dur))}` : (r ? `<span class="pill ok">đang chạy</span>` : "");
    return `<div class="mon-block"><div class="mon-block-head"><span class="mon-t">${monClock(first.t, true)}</span><b>${esc(title)}</b><span class="mon-block-tail">${tail}</span></div>`
      + (b.items.map(monEventHtml).join("") || `<div class="api-note">Chưa có bước nào.</div>`) + `</div>`;
  }).join("");
}

function monName(n) { const d = DEVICES.find(x => x.name === n); return d ? (d.label || d.name) : n; }
const monAge = () => dataAge(MON, "mon-live", (note) => $("#mon-live").before(note));      // «Dữ liệu lúc…» ngay trên danh sách máy
function renderMonLive() {
  const box = $("#mon-live");
  const names = [...new Set([...DEVICES.filter(d => d.board_online || d.udid).map(d => d.name), ...Object.keys(MON.live), ...Object.keys(RUN_STATUS)])];
  if (!names.length) {
    // Chưa biết thì không nói «không có»: phải nạp xong danh sách máy VÀ quét xong board (board chưa gán iPhone chỉ lộ ra sau khi quét).
    // Nạp lỗi thì nói là lỗi. Chỉ vẽ lại khi trạng thái đổi (trang này vẽ 2 giây một lần — không để vòng quay giật lại từ đầu).
    const state = DEVICES_ERROR ? "err:" + DEVICES_ERROR : (DEVICES_READY && !SCANNING) ? "none" : "wait";
    if (box.dataset.empty !== state) {
      box.dataset.empty = state;
      box.innerHTML = DEVICES_ERROR ? `<div class="api-note text-danger">Không tải được danh sách máy: ${esc(DEVICES_ERROR)} — bấm «Nạp lại» ở thanh trên để thử lại.</div>`
        : state === "none" ? `<div class="api-note">Chưa có máy nào.</div>` : `<div class="api-note"><span class="spinner"></span>&nbsp; Đang tìm máy…</div>`;
    }
    return;
  }
  box.dataset.empty = "";
  // đang chọn bước «Tiếp tục từ bước…» của một đơn treo: không vẽ lại (vẽ lại 2 giây một lần làm đóng ô chọn đang mở)
  const ae = document.activeElement;
  if (ae && box.contains(ae) && ae.matches && ae.matches("[data-holdpick]")) return;
  let busy = 0;
  box.innerHTML = names.map(n => {
    const st = RUN_STATUS[n] || {}, v = monLiveLine(MON.live[n]);
    const running = !!st.running || !!(v && v.running);
    if (running) busy++;
    const state = st.hold && !st.running ? `<span class="pill bad" title="${esc(st.hold)}">dừng chờ kiểm tra</span>` : st.parked ? `<span class="pill warn">đang dừng để xử lý tay</span>`
      : st.running ? `<span class="pill ok">${esc(st.status || "đang chạy")}</span>` : (v && v.running) ? `<span class="pill ok">đang chạy thử</span>` : `<span class="pill mut">nghỉ</span>`;
    const line = v ? `<div class="mon-live-head">${esc(v.head)}</div>`
      + (v.step ? `<div class="mon-live-step ${v.running ? "" : (v.ok === false ? "bad" : "done")}">${v.running ? "" : (v.ok === false ? "✗ " : "✓ ")}${esc(v.step)}${v.msg ? ` — ${esc(v.msg)}` : ""}`
        + (v.since ? `<span class="mon-dur">${v.running ? esc(monDur(MON.now - v.since)) : "xong " + esc(monDur(MON.now - v.since)) + " trước"}</span>` : "") + `</div>` : "") : "";
    // đơn TREO «kẹt sau đăng nhập»: nhãn + ô «Tiếp tục từ bước…» (run.js — loginHoldHtml)
    const held = st.login_hold ? `<div class="mon-live-hold">${loginHoldHtml(n, st)}</div>`
      : st.unsure ? `<div class="mon-live-step bad">${esc(st.hold)}</div>` : "";          // «chưa rõ có giữ đơn khách không»: nói đủ lời, không chỉ ở chú thích
    return `<div class="mon-live-row ${running ? "on" : ""}" data-mon-pick="${esc(n)}" role="button" tabindex="0" title="Xem lịch sử của máy này">
      <span class="dot ${running ? "on" : ""}"></span><div class="mon-live-main"><div class="mon-live-name">${esc(monName(n))} ${state}</div>${held}${line}</div></div>`;
  }).join("");
  $$("[data-mon-pick]", box).forEach(r => r.onclick = () => { setMonTab("machine"); pickMonMachine(r.dataset.monPick); });
  bindLoginHold(box);
  const badge = $("#nav-mon-count"); if (badge) { badge.hidden = !busy; badge.textContent = String(busy); }
  const sel = $("#mon-machine"), keep = MON.machine || sel.value;
  const opts = names.map(n => `<option value="${esc(n)}">${esc(monName(n))}</option>`).join("");
  if (sel.dataset.sig !== opts) { sel.innerHTML = opts; sel.dataset.sig = opts; }
  if (keep && names.includes(keep)) sel.value = keep;
  if (!MON.machine && sel.value) pickMonMachine(sel.value);
}
async function pollMonitor(auto) {       // auto = nhịp hẹn giờ gọi (không phải một cú bấm)
  const ask = askData();
  try {
    const [r, st] = await Promise.all([API().history_live(), API().run_status()]);
    // hai loại số liệu xét RIÊNG: một lượt có thể hỏng một nửa (history_live trả ok:false) mà nửa kia vẫn là số mới nhất
    if (st && takeData(RUN_DATA, ask)) RUN_STATUS = st;
    if (r && r.ok && takeData(MON, ask)) { MON.live = r.live || {}; MON.now = r.now || Date.now() / 1000; monAge(); }
  } catch (e) { renderMonLive(); return; }      // hỏi không được (máy chủ dừng / phiên web hết hạn): vẫn vẽ — danh sách máy nạp lỗi thì dòng báo lỗi phải hiện ra
  renderMonLive();
  // máy đang xem vừa có bước mới xong → nạp lại lịch sử của nó (không nạp lại mỗi nhịp: tránh làm trôi chỗ người dùng đang đọc)
  const v = MON.live[MON.machine], sig = v ? JSON.stringify([v.last && v.last.t, v.order && v.order.id, !!v.step]) : "";
  if (sig === MON.sig) return;
  const orders = MON.tab !== "machine";
  if (auto && !tickFree(orders ? "history_orders" : "history_machine")) return;      // lần nạp trước chưa về: giữ MON.sig cũ → nhịp sau nạp
  MON.sig = sig;
  if (orders) loadMonOrders(); else loadMonMachine();
}
async function pickMonMachine(n) { MON.machine = n; MON.sig = ""; $("#mon-machine").value = n; await loadMonMachine(); }
async function loadMonMachine(older) {
  if (!MON.machine) return;
  try {
    const before = older && MON.events.length ? MON.events[0].t : null;
    const r = await API().history_machine(MON.machine, 300, before);
    const ev = (r && r.events) || [];
    MON.events = older ? ev.concat(MON.events) : ev;
    $("#btn-mon-older").hidden = ev.length < 300;
  } catch (e) { return; }
  $("#mon-machine-info").textContent = MON.events.length ? `${MON.events.filter(e => e.ev === "step").length} bước gần nhất` : "";
  $("#mon-timeline").innerHTML = monBlocksHtml(MON.events, "Máy này chưa có lịch sử — chạy một kịch bản hoặc bấm «Thử» một bước là có.");
}
async function loadMonOrders() {
  const box = $("#mon-orders");
  let rows = [];
  try { rows = ((await API().history_orders(200)) || {}).orders || []; } catch (e) { return; }
  if (!rows.length) { box.innerHTML = `<div class="api-note">Chưa có đơn nào chạy qua tool này.</div>`; $("#mon-order-detail").hidden = true; return; }
  box.innerHTML = `<div class="mon-table"><div class="mon-tr head"><span>Lúc</span><span>Đơn</span><span>Máy</span><span>Gói</span><span>Kết quả</span><span>Mất</span></div>`
    + rows.map(o => { const [label, cls] = monResult(o.result);
      return `<div class="mon-tr ${MON.order === String(o.id) ? "sel" : ""}" data-mon-order="${esc(o.id)}" role="button" tabindex="0" title="${esc(o.msg || "")}">
        <span class="mon-t">${monClock(o.t, true)}</span><span><b>${esc(o.ref || o.id)}</b></span><span>${esc(monName(o.machine || ""))}</span>
        <span>${esc(monItems(o.items))}</span><span><span class="pill ${cls}">${esc(label)}</span>${o.failed ? ` <small class="text-muted">${Number(o.failed)} bước lỗi</small>` : ""}</span><span>${esc(monDur((o.end || 0) - (o.t || 0)))}</span></div>`; }).join("") + `</div>`;
  $$("[data-mon-order]", box).forEach(r => r.onclick = () => openMonOrder(r.dataset.monOrder));
}
async function openMonOrder(id) {
  MON.order = String(id);
  $$("#mon-orders .mon-tr").forEach(r => r.classList.toggle("sel", r.dataset.monOrder === MON.order));
  const box = $("#mon-order-detail");
  box.hidden = false; box.innerHTML = `<div class="api-note">Đang tải…</div>`;
  try {
    const r = await API().history_order(id);
    const ev = (r && r.events) || [];
    box.innerHTML = `<h6 class="mon-title">Các bước của đơn ${esc(((r.runs || [])[0] || {}).ref || id)}</h6>`
      + (ev.length ? ev.map(monEventHtml).join("") : `<div class="api-note">Không còn lịch sử các bước của đơn này (đã quá cũ).</div>`);
  } catch (e) { box.innerHTML = `<div class="api-note">Không tải được: ${esc(String(e))}</div>`; }
}
function setMonTab(tab) {
  MON.tab = tab;
  $$(".mon-tab").forEach(b => b.classList.toggle("active", b.dataset.monTab === tab));
  $("#mon-pane-machine").hidden = tab !== "machine";
  $("#mon-pane-orders").hidden = tab !== "orders";
  if (tab === "orders") loadMonOrders(); else loadMonMachine();
}
function startMonitor() {
  if (!DEVICES_READY && !DEVICES_LOADING) loadDevices();
  pollMonitor();
  if (!MON.timer) MON.timer = setInterval(() => { monAge(); if (tickFree("history_live", "run_status")) pollMonitor(true); }, 2000);
}
function stopMonitor() { if (MON.timer) { clearInterval(MON.timer); MON.timer = null; } }
// «Nạp lại» ở thanh trên / tự đọc lại khi đang ở «Theo dõi»: QUÉT BOARD — trang này vẫn làm vậy từ trước (quét xong tự nạp lại danh sách máy).
// Phải quét định kỳ vì trạng thái board / Bluetooth của máy đang NGHỈ chỉ được đọc lại ở lượt quét: không quét thì board mới cắm, Bluetooth
// vừa nối lại không tự hiện ra, và lời báo cho web nạp cứ dựa mãi vào lượt quét lúc mở app. Lượt quét bỏ qua máy đang chạy; đang quét dở thì
// không quét chồng (cờ kẹt thì setScanning tự gỡ). Người dùng BẤM «Nạp lại» thì nạp lại thêm lịch sử đang xem; việc đang chạy thì trang tự hỏi 2 giây một lần.
function refreshMonitor(manual) {
  if (!SCANNING) espScan();
  if (!manual) return;
  MON.sig = null;                      // ép nạp lại lịch sử đang xem ở nhịp hỏi này
  pollMonitor();
}

/* =========================================================
   HỆ THỐNG (Cài đặt → Hệ thống) — hệ điều hành, thư viện, công cụ
   ========================================================= */
function osIcon(os) {
  return os === "macOS" ? "tabler-brand-apple"
       : os === "Windows" ? "tabler-brand-windows"
       : "tabler-brand-ubuntu";
}

// Kết quả kiểm hệ thống gần nhất (lúc mở app đã kiểm một lần cho huy hiệu «thiếu N»). Mở trang Hệ thống → vẽ NGAY kết quả đó rồi kiểm lại
// ngầm; tự đọc lại (60 giây) cũng ngầm. Vòng quay «Đang kiểm tra…» chỉ hiện khi chưa có kết quả nào. Trước đây mỗi lần đọc lại đều xoá
// trang thành vòng quay → trang co lại, nhảy về đầu, nút đang định bấm biến mất (gặp trên máy Windows thật).
// `fresh` (sau khi cài, nút «Kiểm tra lại»): kết quả phải phản ánh trạng thái từ GIỜ — lượt kiểm đang chạy có thể bắt đầu trước khi cài
// xong, nên chạy THÊM một lượt ngay sau nó (lời hứa trả về là của lượt mới đó).
let OV_LAST = null, OV_BUSY = null, OV_NEXT = null;
function loadOverview(fresh) {
  if (OV_BUSY) {                                      // đang kiểm dở: lượt thường dùng chung; lượt «mới» xếp ngay sau (gộp nhiều yêu cầu làm một)
    if (!fresh) return OV_BUSY;
    if (!OV_NEXT) {
      const next = () => { OV_NEXT = null; return loadOverview(); };
      OV_NEXT = OV_BUSY.then(next, next);              // lượt đang dở hỏng thì vẫn kiểm lại — không để OV_NEXT kẹt mãi
    }
    return OV_NEXT;
  }
  const body = $("#ov-body");
  if (OV_LAST) { try { renderOverview(OV_LAST); } catch (e) { OV_LAST = null; } }
  if (!OV_LAST) body.innerHTML = `<div class="py-5 text-center text-muted"><span class="spinner"></span>&nbsp; Đang kiểm tra hệ thống…</div>`;
  OV_BUSY = (async () => {
    let r;
    try { r = await inTime(API().sys_overview(), WORK.overview.ms); }          // quá hạn = lỗi: lượt sau hỏi lại được, câu trả lời muộn bỏ
    catch (e) { r = { ok: false, error: String(e) }; }
    if (r === NO_REPLY) r = { ok: false, error: `app chưa trả lời sau ${fmtSecs(Math.round(WORK.overview.ms / 1000))}` };
    if (!r || !r.ok) {
      const msg = "Lỗi kiểm hệ thống: " + ((r && r.error) || "không rõ");
      if (OV_LAST) toast(msg, "bad"); else body.innerHTML = `<div class="text-danger p-3">${esc(msg)}</div>`;
      return;
    }
    try {
      sysBadge(r);
      renderOverview(r, true);
      OV_LAST = r;
    } catch (e) {                                      // dữ liệu lạ làm hỏng phần vẽ: báo rõ, không để lời hứa bị từ chối (không ai bắt)
      body.innerHTML = `<div class="text-danger p-3">${esc("Không vẽ được trang Hệ thống: " + e)}</div>`;
    }
  })().finally(() => { OV_BUSY = null; });
  return OV_BUSY;
}

// Huy hiệu «thiếu N» ở mục «Cài đặt» + thẻ «Hệ thống»: số thứ app BẮT BUỘC cần mà máy này chưa có (thư viện Python bắt buộc, Python quá cũ,
// công cụ bắt buộc đang THIẾU — vd Windows chưa có driver cho board đang cắm, chưa cài Apple Devices). Kiểm ngay lúc mở app nên lộ ra từ màn
// hình đầu. Không tính: thứ tuỳ chọn (`optional`) và thứ chưa kết luận được (`ok === null`, vd chưa cắm board nào).
function sysBadge(r) {
  const n = (r.packages || []).filter(p => !p.ok && !p.optional).length + (r.system && r.system.python_ok === false ? 1 : 0)
    + (r.tools || []).filter(t => t.ok === false && !t.optional).length;      // công cụ BẮT BUỘC thiếu (vd Windows chưa có driver board / Apple Devices)
  ["#nav-sys-missing", "#nav-sys-tab"].forEach(sel => { const b = $(sel); if (b) { b.hidden = !n; b.textContent = n ? "thiếu " + n : ""; } });
}

// Việc cài / gỡ đang chạy (null = rảnh): {kind: "install" | "uninstall", name, label}. Trong lúc đó MỌI nút cài / gỡ trên trang bị khoá —
// kể cả khi trang tự vẽ lại (60 giây) — để không chạy hai việc cùng lúc (gặp trên máy Windows thật: bấm «Cài driver» lần nữa khi lần trước
// chưa xong → hai lần cài song song, lần sau mở nhầm trang của hãng). Backend cũng từ chối việc thứ hai (r.busy) và báo việc đang chạy qua
// sys_overview (r.job) — mở lại trang / app giữa chừng vẫn khoá đúng.
let OV_JOB = null, OV_JOB_POLL = null;

function renderOverview(r, fresh) {
  const s = r.system;
  const job = OV_JOB || r.job || null;
  const lock = job ? ` disabled title="${esc("Đang " + job.label + " — chờ xong rồi bấm")}"` : "";
  const runs = (kind, name) => !!job && job.kind === kind && job.name === name;
  const spin = (verb) => `<span class="spinner" style="width:14px;height:14px;border-width:2px"></span> Đang ${verb}…`;
  const jobPill = job ? `<span class="pill warn ov-job" title="${esc(job.detail || "Các nút cài / gỡ tạm khoá tới khi xong")}"><span class="spinner" style="width:12px;height:12px;border-width:2px"></span>
    Đang ${esc(job.label)}</span>` : "";
  const pipJob = !!job && job.name === "pip";
  const pm = [s.has_brew ? "brew" : null, s.has_apt ? "apt" : null, s.has_winget ? "winget" : null].filter(Boolean).join(", ") || "—";
  const sysCard = `
    <div class="card mb-4"><div class="card-body">
      <div class="d-flex align-items-center gap-3 mb-3">
        <div class="ov-os"><i class="ti ${osIcon(s.os)}"></i></div>
        <div>
          <div class="h5 mb-1">${esc(s.os)} <span class="text-muted fw-normal">${esc(s.os_version)}</span></div>
          <div class="text-muted small">${esc(s.arch)} · Python ${esc(s.python)}
            ${s.python_ok ? `<span class="pill ok">OK</span>` : `<span class="pill bad">cần ≥ 3.9</span>`}</div>
        </div>
      </div>
      <div class="ov-kv"><span>Thư mục môi trường</span><span class="mono">${esc(s.venv)}</span></div>
      <div class="ov-kv"><span>Trình quản lý gói</span><span>${esc(pm)}</span></div>
      <div class="ov-kv"><span>Bộ đọc chữ</span><span>${esc(s.ocr || "—")}</span></div>
    </div></div>`;

  const pkgMissing = r.packages.filter(p => !p.ok);
  const pkgRows = r.packages.map(p => `
    <div class="ready-item">
      <div class="ready-ico ${p.ok ? "ok" : p.optional ? "" : "bad"}">${p.ok ? "✓" : p.optional ? "–" : "✕"}</div>
      <div class="ready-info"><div class="ready-title">${esc(p.name)} ${p.version ? `<span class="text-muted" style="font-weight:400;font-size:.78rem">v${esc(p.version)}</span>` : ""}</div>
        <div class="ready-desc">${esc(p.desc)}</div></div>
      <div class="ready-act">${p.ok ? `<span class="pill ok">đã cài</span>` : `<button class="btn btn-sm btn-primary" data-pip="${esc(p.name)}"${lock}>Cài</button>`}</div>
    </div>`).join("");
  const pkgCard = `
    <div class="card mb-4">
      <div class="card-header d-flex justify-content-between align-items-center">
        <h5 class="mb-0">Thư viện Python <span class="text-muted" style="font-size:.8rem">(${r.pkgs_ok}/${r.pkgs_total})</span></h5>
        ${pipJob ? jobPill : pkgMissing.length ? `<button class="btn btn-sm btn-primary" id="btn-pip-all"${lock}>Cài tất cả thiếu (${pkgMissing.length})</button>` : `<span class="pill ok">Đủ</span>`}
      </div>
      <div class="card-body">${pkgRows}</div>
    </div>`;

  // Mỗi mục tự mang tình trạng: ok true = sẵn sàng (✓) · false = thiếu (✕ nếu bắt buộc, «–» nếu tuỳ chọn) · null = chưa kết luận được (vd chưa
  // cắm board nào). `note` nói rõ đang thế nào; `action` = chữ trên nút (không có thì không có nút); `cmd` = lệnh / địa chỉ để tự làm tay;
  // `uninstall` = chữ trên nút GỠ khi đã cài (rỗng = app không gỡ được).
  const toolRows = r.tools.map(t => {
    const bad = t.ok === false && !t.optional;
    return `
    <div class="ready-item">
      <div class="ready-ico ${t.ok === true ? "ok" : bad ? "bad" : ""}">${t.ok === true ? "✓" : bad ? "✕" : "–"}</div>
      <div class="ready-info"><div class="ready-title">${esc(t.title || t.name)}</div>
        <div class="ready-desc">${esc(t.desc)}${t.note ? `<div class="ov-note ${bad ? "bad" : ""}">${esc(t.note)}</div>` : ""}
          ${t.ok !== true && t.cmd ? `<div class="ov-cmd mono">${esc(t.cmd)}</div>` : ""}</div></div>
      <div class="ready-act">${t.ok === true ? `<span class="pill ok">sẵn sàng</span>${t.uninstall
          ? ` <button class="btn btn-sm btn-label-danger" data-untool="${esc(t.name)}" data-title="${esc(t.title || t.name)}"${lock}>${runs("uninstall", t.name) ? spin("gỡ") : esc(t.uninstall)}</button>` : ""}` :
        `${t.action ? `<button class="btn btn-sm btn-primary" data-tool="${esc(t.name)}" data-title="${esc(t.title || t.name)}"${lock}>${runs("install", t.name) ? spin("cài") : esc(t.action)}</button>` : ""}
         ${t.cmd ? `<button class="btn btn-sm btn-label-secondary" data-copy="${esc(t.cmd)}">Copy</button>` : ""}
         ${!t.action && !t.cmd ? `<span class="pill ${bad ? "bad" : "mut"}">${bad ? "thiếu" : t.optional ? "tuỳ chọn" : "chưa rõ"}</span>` : ""}`}</div>
    </div>`; }).join("");
  const toolMissing = r.tools.filter(t => t.ok === false && !t.optional).length;
  const toolCard = `
    <div class="card mb-4">
      <div class="card-header d-flex justify-content-between align-items-center">
        <h5 class="mb-0">Công cụ hệ thống</h5>
        ${job && !pipJob ? jobPill : toolMissing ? `<span class="pill warn">thiếu ${toolMissing}</span>` : `<span class="pill ok">Đủ</span>`}
      </div>
      <div class="card-body">${toolRows}</div>
    </div>`;

  $("#ov-body").innerHTML = sysCard + pkgCard + toolCard + `<div id="ov-cleanup"></div>`;
  loadCleanup();
  // việc cài / gỡ do lần mở trước bấm (trang / app được mở lại giữa chừng, hay Windows vẫn đang làm sau khi app thôi chờ): hỏi lại vài
  // giây một lần tới khi xong để mở khoá — chỉ khi đang xem trang này (rời trang thì thôi; mở lại trang là kiểm lại)
  if (fresh) {                                         // chỉ sau kết quả MỚI — bản cũ vẽ lại lúc bắt đầu tải còn mang `job` cũ
    clearTimeout(OV_JOB_POLL);
    OV_JOB_POLL = r.job && !OV_JOB ? setTimeout(() => { if (($(".view.active") || {}).id === "view-overview") loadOverview(true); }, 5000) : null;
  }

  $$("[data-pip]", $("#ov-body")).forEach(b => b.onclick = () => installPip([b.dataset.pip]));
  const allBtn = $("#btn-pip-all"); if (allBtn) allBtn.onclick = () => installPip("all");
  $$("[data-tool]", $("#ov-body")).forEach(b => b.onclick = () => installTool(b.dataset.tool, b.dataset.title, b.textContent.trim()));
  $$("[data-untool]", $("#ov-body")).forEach(b => b.onclick = () => uninstallTool(b.dataset.untool, b.dataset.title, b.textContent.trim()));
  $$("[data-copy]", $("#ov-body")).forEach(b => b.onclick = () => copyText(b.dataset.copy));
}

// ---- Dọn dữ liệu cũ: quét (số tệp + dung lượng từng loại) → chọn → xác nhận → dọn ----
function fmtBytes(n) {
  if (!n) return "0 B";
  const u = ["B", "KB", "MB", "GB"]; let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return (i ? n.toFixed(1) : n) + " " + u[i];
}
let CLEAN_RUNNING = false;
async function loadCleanup() {
  const box = $("#ov-cleanup");
  if (!box || CLEAN_RUNNING) return;                  // đang dọn: không vẽ lại (nút bật lại giữa chừng)
  let r;
  try { r = await API().cleanup_scan(); } catch (e) { r = { ok: false, error: String(e) }; }
  if (!r || !r.ok) { box.innerHTML = `<div class="card mb-4"><div class="card-body text-danger">Không quét được dữ liệu cũ: ${esc((r && r.error) || "?")}</div></div>`; return; }
  const cats = r.categories || [];
  const rows = cats.map(c => {
    const none = !c.files;
    const size = c.why ? "không rõ" : c.key === "connection" ? (none ? "chưa nối" : "đang lưu") : (none ? "trống" : `${c.files} tệp · ${fmtBytes(c.bytes)}`);
    return `<label class="d-flex align-items-start gap-2 mb-2" data-clean-row="${esc(c.key)}">
        <input type="checkbox" class="form-check-input mt-1" data-clean="${esc(c.key)}" ${c.default && !none ? "checked" : ""} ${none ? "disabled" : ""}>
        <span class="flex-grow-1"><span class="fw-medium" data-clean-title>${esc(c.title)}</span> <span class="text-muted small">— ${esc(size)}</span>
          <div class="small text-muted">${esc(c.why || c.desc)}</div></span></label>`;
  }).join("");
  const total = cats.filter(c => c.key !== "connection").reduce((s, c) => s + (c.bytes || 0), 0);
  box.innerHTML = `
    <div class="card mb-4">
      <div class="card-header d-flex justify-content-between align-items-center">
        <h5 class="mb-0">Dọn dữ liệu cũ</h5><span class="pill mut">${esc(fmtBytes(total))}</span>
      </div>
      <div class="card-body">
        <div class="small text-muted mb-3">Không bao giờ đụng: danh sách máy, nhóm + kịch bản, ví + sổ ví, mã bản tool, sổ đơn, lịch sử của máy hiện có.</div>
        ${rows}
        <button class="btn btn-sm btn-label-danger mt-2" id="btn-clean-run">Dọn mục đã chọn</button>
      </div>
    </div>`;
  const runBtn = box.querySelector("#btn-clean-run");
  if (runBtn) runBtn.onclick = runCleanup;
}
async function runCleanup() {
  const box = $("#ov-cleanup");
  const keys = $$("[data-clean]:checked", box).map(b => b.dataset.clean);
  if (!keys.length) { toast("Chưa chọn mục nào", "warn"); return; }
  const names = keys.map(k => { const t = box.querySelector(`[data-clean-row="${k}"] [data-clean-title]`); return t ? t.textContent : k; });
  const conn = keys.includes("connection") ? "\n\nĐã chọn xoá KẾT NỐI WEB NẠP: phải nhập lại địa chỉ + khoá ở «Nối web nạp»." : "";
  if (!(await confirmBox("Xoá hẳn (không khôi phục được):\n\n• " + names.join("\n• ") + conn))) return;
  const w = holdWork("clean", "", null, { drop: () => { CLEAN_RUNNING = false; } });
  if (!w) return;
  const btn = $("#btn-clean-run"); if (btn) btn.disabled = true;      // nút ĐANG HIỆN (trang Hệ thống có thể đã vẽ lại trong lúc hỏi)
  CLEAN_RUNNING = true;
  let r;
  try { r = await API().cleanup_run(keys); } catch (e) { r = { ok: false, errors: [String(e)], done: [], skipped: [] }; }
  w.end();
  (r.skipped || []).forEach(s => toast(s.why, "warn", 8000));
  if (r.errors && r.errors.length) { logOv("Dọn dữ liệu cũ — lỗi:\n  " + r.errors.join("\n  ")); toast("Có tệp chưa xoá được — xem nhật ký bên dưới", "bad"); }
  else if ((r.done || []).length) toast("Đã dọn — giải phóng " + fmtBytes(r.freed || 0), "ok");
  loadCleanup();
}

function logOv(t) {
  const c = $("#ov-logcard"), l = $("#ov-log");
  c.hidden = false; l.textContent += (t + "\n"); l.scrollTop = l.scrollHeight;
}

// Chạy MỘT việc cài / gỡ: khoá mọi nút ngay (vẽ lại trang với OV_JOB), chờ backend, ghi nhật ký, báo, rồi kiểm lại (mở khoá).
async function runOvJob(job, line, call, report) {
  if (OV_JOB) { toast("Đang " + OV_JOB.label + " — chờ xong rồi bấm", "warn"); return; }
  const w = holdWork("tool", job.label, null, { key: "tool", drop: () => { OV_JOB = null; }, overdue: () => { loadOverview(true); } });    // quá hạn: hỏi lại backend — việc còn chạy thật thì nút vẫn khoá theo r.job
  if (!w) return;
  OV_JOB = job;
  if (OV_LAST) { try { renderOverview(OV_LAST); } catch (e) { /* vẽ lỗi thì nút cũ vẫn bị chặn bởi OV_JOB ở trên */ } }
  let r;
  try { logOv(line); r = (await call()) || {}; }
  catch (e) { r = { ok: false, log: "Lỗi: " + e }; }
  const say = (pre = "") => {                          // đúng hạn hay muộn: cùng nhật ký + cùng lời báo (muộn thì có thêm lời dẫn, ở lại lâu)
    logOv((pre ? pre + "\n" : "") + (r.log || ""));
    if (r.busy) toast(pre + (r.log || "Đang có việc cài / gỡ khác — chờ xong rồi bấm"), "warn");
    else { const [text, kind, ms] = report(r); if (pre) toast(pre + text, kind, 30000); else if (ms) toast(text, kind, ms); else toast(text, kind); }
  };
  if (!w.gone(r, say)) { w.end(); say(); }
  return loadOverview(true);
}

function installPip(names) {
  return runOvJob({ kind: "install", name: "pip", label: "cài thư viện Python" },
    `$ pip install ${names === "all" ? "(các gói thiếu)" : names.join(" ")}  — có thể mất 1–2 phút…`,
    () => API().sys_install_pip(names === "all" ? null : names),
    r => [r.ok ? "Cài thư viện xong" : "Cài thất bại — xem nhật ký", r.ok ? "ok" : "bad"]);
}

function installTool(name, title, what) {
  return runOvJob({ kind: "install", name, label: "cài «" + (title || name) + "»" }, `— ${title || name}: ${what || "Cài"}…`,
    () => API().sys_install_tool(name),
    r => r.ok ? ["Cài xong", "ok"] : r.manual ? ["Còn bước làm tay — xem nhật ký bên dưới", "warn", 8000] : ["Chưa cài được — xem nhật ký bên dưới", "bad"]);
}

async function uninstallTool(name, title, what) {
  if (OV_JOB) { toast("Đang " + OV_JOB.label + " — chờ xong rồi bấm", "warn"); return; }
  const effect = name === "esp-driver"
    ? "MỌI board ESP32 đang cắm sẽ mất cổng COM (app không điều khiển được iPhone) cho tới khi bấm «Cài driver» lại. Windows sẽ hỏi quyền quản trị."
    : "Muốn dùng lại thì bấm nút cài trên trang này.";
  if (!(await confirmBox(`${what || "Gỡ"}: ${title || name}\n\nGỡ khỏi máy này? ${effect}`))) return;      // (runOvJob tự kiểm lại OV_JOB sau câu hỏi)
  return runOvJob({ kind: "uninstall", name, label: "gỡ «" + (title || name) + "»" }, `— ${title || name}: ${what || "Gỡ"}…`,
    () => API().sys_uninstall_tool(name),
    r => r.ok ? ["Gỡ xong", "ok"] : r.manual ? ["Còn bước làm tay — xem nhật ký bên dưới", "warn", 8000] : ["Chưa gỡ được — xem nhật ký bên dưới", "bad"]);
}
