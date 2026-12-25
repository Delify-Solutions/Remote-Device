// orders.js — phần RIÊNG của KỊCH BẢN NHẬN ĐƠN (cách chạy «orders»: máy chờ đơn của web nạp rồi chạy các bước theo từng giai đoạn của đơn):
// các giai đoạn + dữ liệu của đơn dùng được trong bước, thử một giai đoạn, trạm chọn pool + dòng «còn thiếu gì», chép một lần bước đời cũ
// từ web nạp (adoptGwSteps / applyAdopted), đổi cách chạy của kịch bản, và kết nối web nạp (cấu hình, danh sách pool, dòng «tự báo»).

/* ---- KỊCH BẢN NHẬN ĐƠN: cách chạy «orders» — máy chờ web nạp → có đơn thì tool giữ chỗ cho máy → chạy các bước theo giai đoạn của đơn ---- */
const ORDER_LABEL = { login: "Đăng nhập", otp: "Nhập OTP", nav: "Vào danh sách gói", purchase: "Mua một gói", after: "Sau mỗi lần mua", finish: "Kết thúc đơn" };
// giai đoạn BẮT BUỘC: không có bước thì máy không nhận đơn
const REQUIRED_PHASES = ["login", "purchase", "finish"];
function scriptOrders() {            // kịch bản đang sửa nếu nó là kịch bản nhận đơn, không thì null
  const sc = (GROUP && GROUP_SUB === "script") ? currentScript() : null;
  return sc && sc.mode === "orders" ? sc : null;
}
function ordersCfg() {               // cấu hình nhận đơn của kịch bản đang sửa (không phải kịch bản nhận đơn → null)
  const sc = scriptOrders();
  return sc ? sc.orders : null;
}
// Dữ liệu của ĐƠN dùng được trong các bước của một danh sách (giai đoạn): {items: [{name, label, secret}], note}; không phải kịch bản
// nhận đơn → null. Tên các trường đăng nhập do POOL trên web nạp quy định (mỗi game một khác) nên phải đọc được pool mới liệt kê — KHÔNG
// đoán tên: bước dùng một trường mà đơn không có thì máy dừng đơn đó. `only` = chỉ lấy các tên bắt đầu bằng tiền tố này.
function orderVars(list, only) {
  const cfg = ordersCfg();
  if (!cfg) return null;
  const phase = (API_PHASES.find(([k]) => cfg.steps[k] === list) || [""])[0];
  const known = !!(GW_POOL && GW_POOL.code === cfg.pool);
  const items = (known && Array.isArray(GW_POOL.login_fields) ? GW_POOL.login_fields : [])
    .filter(f => f && typeof f.key === "string" && /^[A-Za-z0-9_.]+$/.test(f.key))
    .map(f => ({ name: f.key, label: String(f.label || f.key), secret: !!f.secret }));
  if (phase === "otp") items.push({ name: "otp", label: "Mã OTP khách gửi", secret: true });
  if (phase === "purchase" || phase === "after") {
    items.push({ name: "package.ocr_text", label: "Chữ của gói", secret: false }, { name: "package.price_text", label: "Giá của gói", secret: false },
               { name: "package.name", label: "Tên gói", secret: false });
  }
  if (only) { const some = items.filter(v => v.name.startsWith(only)); return some.length ? { items: some, note: "" } : null; }
  const note = known ? "" : cfg.pool ? "Chưa đọc được pool (game nối iPhone Farm) trên web nạp nên chưa biết đơn có những trường đăng nhập nào."
                                     : "Chọn pool ở trạm «Chờ đơn» để thấy các trường đăng nhập của đơn.";
  return { items, note };
}
function scriptStepCount(sc) {
  return sc.mode === "orders" && sc.orders ? API_PHASES.reduce((n, [k]) => n + sc.orders.steps[k].length, 0) : sc.steps.length;
}
// Các DANH SÁCH BƯỚC đang hiện trong trình sửa, theo thứ tự chạy: kịch bản thường có một; kịch bản nhận đơn có sáu (mỗi giai đoạn của đơn một danh sách).
// Bước của một giai đoạn chỉ là các bước ghi trong kịch bản — giai đoạn trống thì không có bước nào để chạy.
function flowLists() {
  const sc = scriptOrders();
  if (!sc) return [{ key: "", steps: FLOW.steps }];
  return API_PHASES.map(([k, help]) => ({ key: k, label: ORDER_LABEL[k], help, steps: sc.orders.steps[k], required: REQUIRED_PHASES.includes(k) }));
}

// Bước MUA chỉ được chạy thử sau khi người dùng đồng ý bấm thật. MỌI đường chạy thử gửi bước của giai đoạn «Mua» lên máy đi qua hàm này (nút «Thử» của
// giai đoạn: testPhase; nút «Chạy thử bước này»: testStep) và MỌI bước của giai đoạn đều hỏi — không đoán bước nào «trông giống» nút mua.
// `what` = đang thử cái gì. true = đã đồng ý, và sau câu hỏi máy + các bước vẫn y như lúc hỏi.
async function askBuy(t, what) {
  if (!(await confirmBox(`${what} trên máy đang chọn (${t.name}) — có thể trừ tiền / tiêu gói của tài khoản đang đăng nhập trên máy đó.\n\nVẫn chạy thử?`))) return false;
  return testStill(t);
}
// Một lượt chạy thử của kịch bản nhận đơn, chốt NGAY lúc bấm: thứ gửi lên máy là bản sao `sent` — đúng thứ người dùng đã thấy và đồng ý — không bao giờ là
// danh sách đang sửa. `steps` = danh sách sống (cả giai đoạn hoặc [một bước]), `live` = chính các đối tượng bước lúc bấm (để gắn kết quả).
function testPlan(l, name, steps) {
  return { l, name, steps, live: steps.slice(), sent: JSON.parse(JSON.stringify(steps)) };
}
// Máy đang chọn + các bước còn y như lúc bấm không (kiểm lại sau MỖI hộp: câu hỏi mua, hộp nhập giá trị thử). Khác → báo + false.
function testStill(t) {
  if (SEL !== t.name) { toast(`Máy đang chọn đã đổi (${t.name} → ${SEL || "không có máy"}) trong lúc hỏi — CHƯA chạy thử. Kiểm tra máy rồi bấm lại`, "warn", 10000); return false; }
  const cur = flowLists().find(x => x.key === t.l.key);
  if (!cur || cur.steps !== t.l.steps || !t.steps.every(s => cur.steps.includes(s)) || JSON.stringify(t.steps) !== JSON.stringify(t.sent)) {
    toast(`Các bước của giai đoạn «${t.l.label}» đã đổi trong lúc hỏi — CHƯA chạy thử. Xem lại rồi bấm lại`, "warn", 10000); return false;
  }
  return true;
}

// Thử MỘT giai đoạn của kịch bản nhận đơn trên máy đang chọn.
async function testPhase(l, btn) {
  if (!SEL) { toast("Chọn máy để thử ở khung màn hình", "warn"); return; }
  const name = SEL, steps = l.steps;                     // máy chốt ngay từ đầu: SEL tự nhảy sang máy khác được khi danh sách máy đổi
  if (!steps.length) { toast("Giai đoạn này chưa có bước nào để thử", "warn"); return; }
  const t = testPlan(l, name, steps);
  if (l.key === "purchase" && !(await askBuy(t, "Thử giai đoạn «Mua một gói» sẽ BẤM MUA THẬT"))) return;
  const w = holdWork("test", `${name} · giai đoạn «${l.label}»`, btn, { key: `phase:${EDIT_SID}:${l.key}`, ms: testLimit(t.sent), arm: false });
  if (!w) return;
  testBegin(w, t.live);
  log(`▶ Chạy thử giai đoạn «${l.label}» trên ${name}`);
  try {
    const r = await runApiSteps(t, w);
    if (w.gone(r, (pre) => testReport(w, t, r, pre))) return;
    if (r !== null) {
      testReport(w, t, r);
      if (r && r.ok) setTimeout(() => shot(null), 600);
    }
  } catch (e) { if (w.gone(e)) return; log("✗ " + e, "bad"); toast("Lỗi: " + e, "bad"); }
  w.end();
  renderSteps();
}

// Trạm «Chờ đơn từ web nạp»: chọn pool mà kịch bản nhận đơn này phục vụ
function renderOrdersPool() {
  const sel = $("#flow-pool"), sc = scriptOrders();
  if (!sel || !sc) return;
  const cur = sc.orders.pool || "";
  const opts = [`<option value="">— chọn pool —</option>`]
    .concat(GW.pools.map(p => `<option value="${esc(p.code)}">${esc(p.name || p.code)}${p.active === false ? " (tạm dừng)" : ""}</option>`));
  if (cur && !GW.pools.some(p => p.code === cur)) opts.push(`<option value="${esc(cur)}">${esc(cur)} (không thấy trên web nạp)</option>`);
  sel.innerHTML = opts.join("");
  sel.value = cur;
  sel.onchange = (e) => { sc.orders.pool = e.target.value; GW_POOL = null; updateDirty(); loadGwPool(); };
  const note = $("#flow-pool-note");
  note.innerHTML = (!GW.url || !GW.has_key) ? `<a href="#" id="flow-gw-link">Nối web nạp trước</a>`
    : GW.ok === false ? `<span class="text-danger">web nạp lỗi: ${esc(GW.error)}</span>` : "";
  const a = $("#flow-gw-link");
  if (a) a.onclick = (ev) => { ev.preventDefault(); gatewaySettings(); };
}
// Kịch bản nhận đơn `sc` còn thiếu gì thì máy chưa nhận đơn được → danh sách lời nhắc (HTML đã thoát); đủ cả thì rỗng.
// Giai đoạn bắt buộc phải có bước NGAY TRONG kịch bản (không còn nguồn bước nào khác).
function ordersMissing(sc) {
  const miss = [];
  if (!GW.url || !GW.has_key) miss.push("chưa nối web nạp");
  else if (!sc.orders.pool) miss.push("chưa chọn pool ở trạm «Chờ đơn từ web nạp»");
  else if (GW_POOL && GW_POOL.code === sc.orders.pool) {
    (GW_POOL.missing_rules || []).forEach(r => miss.push(`pool chưa có luật <b>«${esc(r)}»</b> (thêm ở trang quản trị web nạp → sửa game → tab «Tool nạp tự động»)`));
  }
  REQUIRED_PHASES.forEach(k => { if (!sc.orders.steps[k].length) miss.push(`chưa có bước cho giai đoạn <b>«${esc(ORDER_LABEL[k])}»</b>`); });
  return miss;
}
// Dòng cảnh báo phía trên lộ trình: kịch bản nhận đơn còn thiếu gì thì máy chưa nhận đơn được
function renderOrdersUi() {
  const box = $("#orders-warn"), sc = scriptOrders();
  if (!box) return;
  if (!sc) { box.hidden = true; box.innerHTML = ""; return; }
  renderOrdersPool();
  const miss = ordersMissing(sc);
  box.hidden = !miss.length;
  box.innerHTML = miss.length ? `<i class="ti tabler-alert-triangle me-1"></i><b>Máy sẽ KHÔNG nhận đơn</b> cho tới khi bổ sung: ${miss.join("; ")}.` : "";
}
// Hàng tuỳ chọn riêng của kịch bản nhận đơn (dưới dải «Chạy»): chờ kết quả đăng nhập / mua tối đa bao lâu + có kiểm bàn phím lúc bắt đầu không
function renderOrdersOpts(sc) {
  const on = !!(sc && sc.mode === "orders" && sc.orders);
  $("#script-orders-opts").hidden = !on;
  if (!on) return;
  $("#orders-login-wait").value = sc.orders.login_wait;
  $("#orders-purchase-wait").value = sc.orders.purchase_wait;
  $("#orders-kb").checked = sc.orders.check_keyboard;
}

/* ---- bước đời cũ còn lưu ở pool trên web nạp: backend chép MỘT LẦN vào các giai đoạn còn trống của kịch bản rồi đánh dấu `gw_steps_copied` ---- */
// Lời báo sau một lần chép: copied = {giai đoạn: số bước}; không chép bước nào → "".
function adoptedText(copied) {
  const parts = API_PHASES.map(([k]) => [k, Number((copied || {})[k]) || 0]).filter(([, n]) => n > 0);
  if (!parts.length) return "";
  return `Đã chép ${parts.reduce((s, [, n]) => s + n, 0)} bước cũ từ web nạp vào kịch bản (${parts.map(([k, n]) => `${ORDER_LABEL[k]}: ${n}`).join(", ")}) — từ giờ sửa bước ở đây`;
}
// Backend vừa chép (orders_adopt, hoặc ngay trước khi chạy kịch bản): r = {copied, group: bản mới của nhóm}. Thay nhóm trong GROUPS rồi nạp lại
// nhóm đang mở từ bản đó (vẫn ở trang con đang xem). Đang sửa dở (có thay đổi chưa lưu / hộp thoại sửa bước đang mở) thì giữ bản đang sửa:
// lúc lưu, backend giữ lại các giai đoạn lần chép đã điền mà bản đang sửa còn để trống, rồi trình sửa nạp lại bản đã lưu (saveGroupSilent).
function applyAdopted(r) {
  const g = r && r.group, i = g ? GROUPS.findIndex(x => x.id === g.id) : -1;
  if (i < 0) return;
  GROUPS[i] = g;
  if (GROUP && GROUP.id === g.id) {
    if (groupDirty() || !$("#modal").hidden) return;
    selectGroup(g.id);
  }
  const msg = adoptedText(r.copied);
  if (msg) toast(msg, "ok");
}
// Hỏi backend chép cho kịch bản nhận đơn đang mở — chỉ khi nó chưa được đánh dấu, đã chọn pool, web nạp đang nối và nhóm không có thay đổi
// chưa lưu (đang sửa dở thì thôi: lưu xong sẽ hỏi lại). Backend không chép được (vd web nạp không trả lời) → im lặng, lần sau hỏi lại.
const ADOPTING = new Set();          // "<nhóm>/<kịch bản>" đang chờ backend trả lời (không hỏi chồng)
async function adoptGwSteps() {
  const sc = scriptOrders();
  if (!sc || sc.orders.gw_steps_copied || !sc.orders.pool || GW.ok !== true || groupDirty()) return;
  const gid = GROUP.id, key = gid + "/" + sc.id;
  if (ADOPTING.has(key)) return;                         // (tự hỏi ngầm, không phải một cú bấm: không cần báo)
  const w = holdWork("adopt", sc.name, null, { key: "adopt:" + key, drop: () => ADOPTING.delete(key) });
  if (!w) return;
  ADOPTING.add(key);
  try {
    let r = null;
    try { r = await API().orders_adopt(gid, sc.id); } catch (e) {}
    // muộn: bước đã nằm trong kịch bản đã lưu — báo như thường, rồi ĐỌC LẠI nhóm (không dùng bản kèm theo câu trả lời cũ)
    if (w.gone(r, (pre) => { toast(pre + ((r && r.ok && (adoptedText(r.copied) || "không có bước cũ nào cần chép")) || lateText(r)), "warn", 15000); if (r && r.ok) loadGroups(); })) return;
    if (r && r.ok) applyAdopted(r);                      // (nạp lại nhóm trong lúc còn giữ khoá ở trên → không tự hỏi lại lần nữa)
    else if (r && r.blocked) toast(r.error, "warn");     // bước đời cũ ở web nạp sai dạng → nói rõ cho người vận hành (máy sẽ không chạy cho tới khi xử lý)
  } finally { w.end(); }
}
// Đổi cách chạy của kịch bản. Sang «nhận đơn»: các bước đang có thành giai đoạn «Đăng nhập» (mở game là việc đầu tiên của một đơn).
// Về lại «1 lần» / «lặp»: nếu chỉ giai đoạn «Đăng nhập» có bước thì các bước đó quay về làm danh sách bước của kịch bản.
function setScriptMode(sc, mode) {
  const was = sc.mode;
  sc.mode = mode === "loop" || mode === "orders" ? mode : "once";
  if (sc.mode === "orders") {
    sc.orders = normApi(sc.orders);
    if (was !== "orders" && sc.steps.length && API_PHASES.every(([k]) => !sc.orders.steps[k].length)) { sc.orders.steps.login = sc.steps; sc.steps = []; }
  } else {
    if (was === "orders" && sc.orders && !sc.steps.length && API_PHASES.every(([k]) => k === "login" || !sc.orders.steps[k].length)) {
      sc.steps = sc.orders.steps.login; sc.orders.steps.login = [];
    }
    if (was !== sc.mode) sc.loops = sc.mode === "loop" ? 0 : 1;
  }
}

/* ---- kịch bản nhận đơn: các giai đoạn của 1 đơn nạp (mỗi giai đoạn 1 danh sách bước) — [khoá, lời dẫn] ---- */
const API_PHASES = [
  ["login",    "Mở game và đăng nhập tài khoản của khách. Biến: {{username}} {{password}} (mọi trường đăng nhập của pool)."],
  ["otp",      "Chạy khi game đòi OTP và khách đã gửi mã. Biến: {{otp}}. Để trống = gõ mã rồi Enter."],
  ["nav",      "Từ màn hình sau đăng nhập đi tới danh sách gói nạp."],
  ["purchase", "Mua MỘT gói, lặp theo số lượng. Dừng ở màn hình báo kết quả (tool chụp bill ở đó). Biến: {{package.ocr_text}} {{package.price_text}} {{package.name}}."],
  ["after",    "Sau mỗi lần mua được: đóng thông báo, quay lại danh sách gói để mua tiếp."],
  ["finish",   "Kết thúc đơn: đóng thông báo, về màn hình chính. eFootball không có «Đăng xuất»: đơn sau đổi tài khoản ở bước «Đăng nhập» bằng Data Transfer."],
];
let GW = { url: "", has_key: false, key_hint: "", ok: null, error: "", pools: [] };
let GW_POOL = null;                    // cấu hình pool của kịch bản nhận đơn đang mở (trường đăng nhập của đơn, luật còn thiếu)
let TEST_VARS = {};                    // giá trị thử cho {{biến}} (chỉ giữ trong phiên, không lưu)

function normApi(a) {
  a = a || {};
  const steps = {};
  API_PHASES.forEach(([k]) => { steps[k] = Array.isArray((a.steps || {})[k]) ? a.steps[k] : []; });
  const out = { pool: a.pool || "", steps, login_wait: a.login_wait || 45, purchase_wait: a.purchase_wait || 60,
                check_keyboard: a.check_keyboard !== false, gw_steps_copied: a.gw_steps_copied === true };
  // «dùng lại phiên đăng nhập khi đơn sau cùng tài khoản» (jobflow — mặc định TẮT): chỉ giữ khi kịch bản đã ghi rõ bật / tắt
  if (typeof a.reuse_login === "boolean") out.reuse_login = a.reuse_login;
  if (typeof a.hold_relaunch === "boolean") out.hold_relaunch = a.hold_relaunch;
  return out;
}

function setGwState() {
  const cls = "gw-dot " + (GW.ok === true ? "ok" : GW.ok === false ? "bad" : "");
  ["#gw-dot", "#gw-dot-tab"].forEach(s => { const dot = $(s); if (dot) dot.className = cls; });
  renderGatewayCfg();
}

// Thẻ «Cài đặt → Web nạp»: tình trạng kết nối + nút sửa. Sửa dùng CHÍNH hộp của nút «Web nạp» ở trang Nhóm & Kịch bản (gatewaySettings) —
// một chỗ lưu, hai chỗ mở (chủ dự án tìm cấu hình web nạp ở «Cài đặt» mà không thấy).
function renderGatewayCfg() {
  const box = $("#gwcfg-body");
  if (!box) return;
  const set = !!(GW.url && GW.has_key);
  const pools = Array.isArray(GW.pools) ? GW.pools : [];
  const [cls, text] = !set ? ["", "Chưa nối web nạp — kịch bản nhận đơn chưa lấy được đơn."]
    : GW.ok === true ? ["ok", `Đã nối — web nạp có ${pools.length} pool.`]
    : GW.ok === false ? ["bad", "Không nối được: " + (GW.error || "không rõ lỗi")]
    : ["", "Đang kiểm tra kết nối…"];
  box.innerHTML = `
    <div class="d-flex align-items-center gap-2 mb-3"><span class="gw-dot ${cls}"></span><b>${esc(text)}</b></div>
    <div class="ov-kv"><span>Địa chỉ web nạp</span><span class="mono">${esc(GW.url || "—")}</span></div>
    <div class="ov-kv"><span>Khoá Tool</span><span class="mono">${GW.has_key ? esc(GW.key_hint || "đã lưu") : "—"}</span></div>
    ${GW.ok === true && pools.length ? `<div class="ov-kv"><span>Pool</span><span>${pools.map(p => esc(p.name || p.code || "?")
      + (p.active === false ? " (tạm dừng)" : "")).join(", ")}</span></div>` : ""}
    <div class="mt-3"><button class="btn btn-primary btn-sm" id="btn-gwcfg-edit">${set ? "Sửa kết nối" : "Nối web nạp"}</button></div>
    <div class="text-muted small mt-2">Khoá tạo ở trang quản trị web nạp → «Tool nạp tự động» → iPhone Farm → «Tạo khoá».</div>`;
  $("#btn-gwcfg-edit").onclick = gatewaySettings;
}

// Dòng «tự báo web nạp»: tool tự gửi lên web nạp máy nào rảnh ở kịch bản nào + danh mục kịch bản (web nạp không gọi được vào tool).
let GW_SYNC_SIG = "";
function gwSyncHtml(st) {
  if (!st || st.configured === false) return "";                                   // chưa cấu hình web nạp → nút Web nạp đã nói rồi
  const link = ` <a href="#" id="gw-sync-now" title="Gửi ngay thay vì chờ nhịp kế (~20 giây)">báo ngay</a>`;
  if (st.ok === false) return `<span class="text-danger">Chưa báo được cho web nạp:</span> ${esc(st.error || "?")} ·${link}`;
  if (st.ok !== true) return `Đang báo cho web nạp…`;
  const at = st.at ? new Date(st.at * 1000).toLocaleTimeString("vi-VN", { hour12: false }) : "";
  const clash = (st.conflicts || []).length
    ? ` <span class="text-danger">· Máy đang thuộc bản tool khác dùng cùng khoá: ${st.conflicts.map(esc).join(", ")} — web nạp không giao đơn cho các máy này ở bản tool này (đổi tên máy, hoặc «Chuyển máy» ở trang tool của web nạp)</span>`
    : "";
  return `<span class="text-success">●</span> Đã báo web nạp lúc <b>${esc(at)}</b>: ${st.devices} máy (<b>${st.idle} rảnh</b>) · ${st.scripts} kịch bản ·${link}${clash}`;
}
async function refreshGwSync(now = false) {
  const el = $("#gw-sync");
  if (!el) return;
  let st = null;
  try { st = await API().gateway_sync(!!now); } catch (e) { return; }
  const html = gwSyncHtml(st);
  const sig = html;
  if (sig === GW_SYNC_SIG) return;                                                  // không vẽ lại khi không đổi (giữ cú bấm đang dở)
  GW_SYNC_SIG = sig;
  el.hidden = !html;
  el.innerHTML = html;
  const a = $("#gw-sync-now");
  if (a) a.onclick = (ev) => { ev.preventDefault(); toast("Đang báo cho web nạp…"); refreshGwSync(true); setTimeout(() => refreshGwSync(), 2500); };
}

let GW_SEQ = 0;                                       // lượt kiểm web nạp mới nhất — lượt cũ về muộn không đè kết quả mới
async function loadGateway() {
  const seq = ++GW_SEQ;
  let cfg = null;
  try { cfg = await API().gateway_get(); } catch (e) {}
  if (seq !== GW_SEQ) return;
  if (cfg) Object.assign(GW, cfg);
  if (!GW.url || !GW.has_key) { GW.ok = null; GW.pools = []; setGwState(); renderOrdersUi(); return; }
  GW.ok = null; setGwState();
  let r = null, err = "";
  try { r = await API().gateway_pools(); } catch (e) { err = String(e); }
  if (seq !== GW_SEQ) return;
  GW.ok = !!(r && r.ok); GW.error = (r && r.error) || err; GW.pools = (r && r.pools) || [];
  setGwState();
  if (ordersCfg()) loadGwPool(); else renderOrdersUi();
}

// Nạp cấu hình pool của kịch bản nhận đơn đang mở (gọi khi mở kịch bản, đổi pool, vừa nối web nạp, vừa lưu xong) rồi vẽ lại lộ trình.
async function loadGwPool() {
  const oc = ordersCfg(), code = oc && oc.pool;
  const redraw = () => { if (scriptOrders()) renderSteps(); else renderOrdersUi(); };
  if (!code || GW.ok !== true) { GW_POOL = null; redraw(); return; }
  if (!GW_POOL || GW_POOL.code !== code) {
    try {
      const r = await API().gateway_pool(code);
      GW_POOL = (r && r.ok) ? r : null;
      if (r && !r.ok) toast("Không tải được pool: " + r.error, "warn");
    } catch (e) { GW_POOL = null; }
  }
  redraw();
  adoptGwSteps();
}

async function gatewaySettings() {
  try { Object.assign(GW, await API().gateway_get()); } catch (e) {}
  const r = await askForm("Kết nối web nạp",
    "Tạo khoá ở trang quản trị web nạp → «Tool nạp tự động» → iPhone Farm → «Tạo khoá». Khoá chỉ lưu trên máy này.", [
    { key: "url", label: "Địa chỉ web nạp", value: GW.url, placeholder: "https://web-nap.cua-ban.vn" },
    { key: "key", label: "Khoá tool (farm_…)", type: "password", value: "",
      placeholder: GW.has_key ? `để trống = giữ khoá đang lưu (${GW.key_hint})` : "farm_…" },
  ]);
  if (!r) return;
  try {
    const res = await API().gateway_save(r.url, r.key);
    if (res && res.ok) toast(`Đã nối web nạp — khoá «${res.key || "tool"}»`, "ok");
    else toast("Chưa nối được: " + ((res && res.error) || "?"), "bad");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  await loadGateway();
}

// Chạy thử các bước của kịch bản nhận đơn: hỏi giá trị cho {{biến}} rồi chạy bằng đúng bộ chạy lúc nạp thật.
// `t` = lượt thử đã chốt lúc bấm (testPlan): gửi đúng bản sao t.sent, tới đúng máy t.name, và chỉ khi máy + bước vẫn y như lúc bấm (hộp nhập giá trị có
// thể mở lâu). `w` = lần giữ cờ của lượt thử (holdWork, arm: false): chỉ bắt đầu tính giờ khi gọi Python. Bước của giai đoạn «Mua» phải qua askBuy TRƯỚC
// khi vào đây. Trả nguyên câu trả lời của Python; null = không gửi gì (huỷ / đã đổi — đã báo).
async function runApiSteps(t, w) {
  const names = [...new Set((JSON.stringify(t.sent).match(/\{\{\s*[A-Za-z0-9_.]+\s*\}\}/g) || []).map(s => s.replace(/[{}\s]/g, "")))];
  let vars = {};
  if (names.length) {
    const field = (n) => ((GW_POOL && Array.isArray(GW_POOL.login_fields) ? GW_POOL.login_fields : []).find(f => f && f.key === n)) || {};   // tên dễ đọc của trường, theo pool
    const r = await askForm("Giá trị thử cho dữ liệu của đơn", "Chỉ dùng cho lần chạy thử này, không lưu lại.",
      names.map(n => ({ key: n, label: field(n).label ? `${field(n).label} — {{${n}}}` : `{{${n}}}`, value: TEST_VARS[n] || "",
                        type: (field(n).secret || /pass|otp|pin|secret|token|cookie/i.test(n)) ? "password" : "text" })));
    if (!r) return null;
    vars = r; Object.assign(TEST_VARS, r);
  }
  if (!testStill(t)) return null;
  w.arm();
  return (await API().test_api_steps(t.name, t.sent, vars)) || { ok: false, error: "Chạy thử lỗi" };
}
