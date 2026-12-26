// devices.js — trang «Thiết bị»: danh sách máy (board ESP32 + iPhone nối USB), thẻ con / tìm kiếm / phân trang, đổi nhãn, gán board, xoá,
// «dò máy» (nhận ra iPhone nào đang nối board nào) và hộp «Kiểm tra iPhone» (Trust, Developer Mode, Developer Disk Image, Bluetooth).

/* =========================================================
   DEVICES
   ========================================================= */
// Các lượt tải có thể chồng nhau: câu trả lời CŨ hơn cái đã hiện (theo số lượt) thì bỏ — trả lời muộn không ghi đè kết quả mới hơn.
let DEV_SEQ = 0, DEV_GOT = 0, IOS_GOT = 0;
async function loadDevices() {
  const seq = ++DEV_SEQ, w = holdWork("devices", "", null, { key: "devices:" + seq, drop: () => { if (seq === DEV_SEQ) DEVICES_LOADING = IOS_LOADING = false; },
    overdue: () => { if (!DEVICES.length) DEVICES_ERROR = "app chưa trả lời"; renderIOS(); } });
  IOS_LOADING = true;
  DEVICES_LOADING = true;
  renderIOS();                      // hiện spinner bảng iPhone
  let list = [], err = "";
  try { list = await API().list_devices() || []; }
  catch (e) { err = String(e); }
  if (seq < DEV_GOT) { w.end(); return; }
  DEV_GOT = seq;
  if (err) toast("Lỗi tải thiết bị: " + err, "bad");
  DEVICES = list; DEVICES_ERROR = err;
  DEVICES_READY = true;
  DEVICES_LOADING = false;
  renderDevices();
  renderDevicePicker();
  if (GROUP) { renderMembers(); renderGroupAddDev(); renderScriptMachines(); }   // (tên hiển thị của máy trong dải «Chạy» cũng lấy từ danh sách này)
  updateCounts();
  let ios = [];
  try { ios = await API().ios_list() || []; } catch (e) { ios = []; }
  w.end();
  if (seq < IOS_GOT) return;
  IOS_GOT = seq;
  IOS = ios;
  IOS_LOADING = false;
  renderIOS();
  updateCounts();
}

function updateCounts() {
  const online = DEVICES.filter(d => d.board_online).length;
  const iosConn = DEVICES.filter(d => d.ios_connected).length;
  const bleN = DEVICES.filter(d => d.ble === true).length;
  $("#nav-dev-count").textContent = DEVICES.length;
  $("#nav-esp-count").textContent = ESP.length;
  $("#nav-flow-count").textContent = GROUPS.length;
  $("#dev-summary").textContent =
    `${online}/${DEVICES.length} board online · ${bleN} Bluetooth nối · ${iosConn} iPhone USB`;
  $("#dev-count-lbl").textContent = `${DEVICES.length} board`;

  // stat cards
  $("#dev-stats").innerHTML = `
    ${stat(DEVICES.length, "Tổng board", "accent")}
    ${stat(online, "Board online", online === DEVICES.length && DEVICES.length ? "ok" : online ? "warn" : "bad")}
    ${stat(bleN, "Bluetooth nối iPhone", bleN ? "ok" : "warn")}
    ${stat(IOS.length, "iPhone đang cắm USB", "accent")}`;

  setConn(true, "Đã kết nối");
}
function bleBadge(ble) {
  const s = ble === true ? ["ok", "Bluetooth nối"]
          : ble === false ? ["bad", "Bluetooth rớt"]
          : ["mut", "Bluetooth ?"];
  return `<div style="margin-top:5px"><span class="pill ${s[0]}" style="font-size:.68rem">${s[1]}</span></div>`;
}
function stat(val, lbl, kind = "") {
  return `<div class="stat ${kind}"><div class="stat-val">${val}</div><div class="stat-lbl">${esc(lbl)}</div></div>`;
}

function shortPort(p) {
  if (!p) return "—";
  return String(p).replace(/^\/dev\/(cu\.|tty\.?)?/, "");   // /dev/cu.usbserial-5 → usbserial-5
}

// Ô UDID: hiện rút gọn + nút copy (bấm copy đầy đủ); rê chuột thấy full.
function udidCell(udid, emptyText = "chưa gán") {
  if (!udid) return `<span class="pill mut">${emptyText}</span>`;
  return `<span class="udid-wrap">
    <span class="mono udid-txt" title="${esc(udid)}">${esc(udid.slice(0, 12))}…</span>
    <button class="btn-copy" data-copyudid="${esc(udid)}" title="Copy UDID đầy đủ"><i class="ti tabler-copy"></i></button>
  </span>`;
}
function wireCopyUdid(root) {
  $$("[data-copyudid]", root).forEach(b => b.onclick = () => copyText(b.dataset.copyudid));
}

/* ---- tab con (Tất cả / Board / iPhone) + phân trang + tìm kiếm ---- */
const PAGE_SIZE = 8;
let DEV_TAB = "all", DEV_PAGE = 1, IOS_PAGE = 1, DEV_Q = "";
let PROBING = false;   // đang "dò máy" → tạm khoá quét ESP để không tranh cổng serial

function matchDev(d) {
  if (!DEV_Q) return true;
  return [d.name, d.label, d.udid, d.model, d.device_name, d.ios, d.port]
    .join(" ").toLowerCase().includes(DEV_Q);
}
function matchIos(p) {
  if (!DEV_Q) return true;
  return [p.name, p.model, p.product_type, p.udid, p.ios]
    .join(" ").toLowerCase().includes(DEV_Q);
}
function setSearch(q) {
  DEV_Q = (q || "").trim().toLowerCase();
  DEV_PAGE = 1; IOS_PAGE = 1;
  const clr = $("#dev-q-clear"); if (clr) clr.hidden = !DEV_Q;
  renderDevices(); renderIOS();
}

function setDevTab(t) {
  DEV_TAB = t;
  $$("#dev-tabs .seg-btn").forEach(b => b.classList.toggle("active", b.dataset.dtab === t));
  $("#card-board").hidden = (t === "ios");
  $("#card-ios").hidden = (t === "board");
}

function renderPager(elId, total, page, go) {
  const el = $("#" + elId);
  if (!el) return;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  if (total <= PAGE_SIZE) { el.innerHTML = ""; el.hidden = true; return; }
  el.hidden = false;
  const from = (page - 1) * PAGE_SIZE + 1, to = Math.min(total, page * PAGE_SIZE);
  let nums = "";
  for (let i = 1; i <= pages; i++)
    nums += `<button class="pg ${i === page ? "active" : ""}" data-pg="${i}">${i}</button>`;
  el.innerHTML = `
    <span class="pager-info">${from}–${to} / ${total}</span>
    <div class="pager-btns">
      <button class="pg" data-pg="${page - 1}" ${page <= 1 ? "disabled" : ""}>‹</button>
      ${nums}
      <button class="pg" data-pg="${page + 1}" ${page >= pages ? "disabled" : ""}>›</button>
    </div>`;
  $$(".pg[data-pg]", el).forEach(b => b.onclick = () => { if (!b.disabled) go(parseInt(b.dataset.pg)); });
}

function clampPage(page, total) { return Math.min(Math.max(1, page), Math.max(1, Math.ceil(total / PAGE_SIZE))); }

function renderDevices() {
  const tb = $("#dev-tbody");
  tb.innerHTML = "";
  const cnt = $("#seg-board-c"); if (cnt) cnt.textContent = DEVICES.length;
  const list = DEVICES.filter(matchDev);
  const emptyEl = $("#dev-empty");
  if (!list.length) {
    renderPager("dev-pager", 0, 1, () => {});
    if (!DEVICES.length) {
      emptyEl.textContent = "Chưa có board nào. Bấm “Quét board”.";
      emptyEl.hidden = SCANNING;
      if (SCANNING) tb.innerHTML = `<tr><td colspan="4" class="p-4 text-center text-muted">
        <span class="spinner" style="width:18px;height:18px;vertical-align:-4px"></span>
        &nbsp; Đang quét board…</td></tr>`;
    } else {
      emptyEl.textContent = `Không board nào khớp “${DEV_Q}”.`;
      emptyEl.hidden = false;
    }
    return;
  }
  emptyEl.hidden = true;
  DEV_PAGE = clampPage(DEV_PAGE, list.length);
  const slice = list.slice((DEV_PAGE - 1) * PAGE_SIZE, DEV_PAGE * PAGE_SIZE);
  slice.forEach(d => {
    const online = d.board_online;
    const model = d.model || "";
    const phoneName = d.device_name || "";
    const statusHtml = online
      ? `<span class="dot on"></span><span class="txt">online</span>`
      : (SCANNING
          ? `<span class="spinner" style="width:12px;height:12px;border-width:2px"></span><span class="txt">quét…</span>`
          : `<span class="dot off"></span><span class="txt">offline</span>`);
    // cột iPhone gộp gọn: dòng 1 = model · tên máy; dòng 2 = iOS + UDID
    let phoneCell;
    if (d.udid || d.ios) {
      const title = d.ios
        ? `${esc(model || "iPhone")}${phoneName ? ` <span class="cell-sub" style="font-weight:400">· ${esc(phoneName)}</span>` : ""}`
        : "";
      const iosP = d.ios ? `<span class="pill ok">iOS ${esc(d.ios)}</span>` : `<span class="pill warn">chưa kết nối</span>`;
      phoneCell = `${title ? `<div class="cell-name">${title}</div>` : ""}
        <div class="cell-pills">${iosP} ${udidCell(d.udid)}</div>`;
    } else {
      phoneCell = `<span class="pill mut">chưa gán iPhone</span>`;
    }

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="col-status">
        <div class="status-cell">${statusHtml}</div>
        ${online ? bleBadge(d.ble) : ""}</td>
      <td>
        <div class="cell-name">${esc(d.label || d.name)}</div>
        <div class="cell-sub mono nowrap">${esc(d.name)} · ${esc(shortPort(d.port))}</div>
        <div class="cell-grp">
          <span class="group-chip ${d.group_id ? "has" : ""}" title="Các nhóm máy này thuộc về (thêm / bớt máy trong trang của từng nhóm)">${d.group_name ? "👥 " + esc(d.group_name) : "Chưa vào nhóm nào"}</span>
          ${d.running ? `<span class="pill ok" style="font-size:.66rem" title="Một máy chỉ chạy một kịch bản một lúc">▶ đang chạy ${esc([d.run_group, d.run_script].filter(Boolean).join(" · "))}</span>` : ""}
        </div>
        <div class="cell-run">${runControlsHtml(d.name, devRunState(d))}</div></td>
      <td>${phoneCell}</td>
      <td class="ta-r">
        <div class="row-actions-h">
          ${(d.board_online && d.ble === true) ? `<button class="btn btn-sm btn-primary" data-probe="${esc(d.name)}" title="Rung chuột để nhận diện iPhone đang nối board này">Dò máy</button>` : ""}
          ${d.udid ? `<button class="btn btn-sm btn-label-secondary" data-ready="${esc(d.udid)}" data-rname="${esc(d.label || d.name)}">Kiểm tra</button>` : ""}
          ${(d.board_online && d.ble === true && d.udid && !d.running) ? `<button class="btn btn-sm btn-label-secondary" data-pointer="${esc(d.name)}" data-busykey="pointer:${esc(d.name)}" title="Tự vào Cài đặt iPhone: bật Tăng độ tương phản, tắt Tự động ẩn con trỏ, viền con trỏ màu xanh lá — con trỏ nổi trên nền game tối (2–4 phút)">Con trỏ</button>` : ""}
          ${(d.board_online && d.ble === true && d.udid && !d.running && !d.hold) ? `<button class="btn btn-sm btn-label-secondary" data-catalog="${esc(d.name)}" data-busykey="catalog:${esc(d.name)}" title="Quét CẢ danh sách gói đang mở trên iPhone (chỉ lướt, không bấm ô nào): mỗi gói của web nạp khớp mấy ô — gói trùng / khai sai chữ hiện ra trước khi bán">Danh mục</button>` : ""}
          ${d.board_online ? `<button class="btn btn-sm btn-label-secondary" data-boardmenu="${esc(d.name)}" title="Nạp lại / xoá firmware của board, cài lại driver">Board ▾</button>` : ""}
          <button class="btn btn-sm btn-label-secondary" data-edit="${esc(d.name)}">Sửa</button>
          ${d.configured ? `<button class="btn btn-sm btn-label-danger" data-del="${esc(d.name)}">Xoá</button>` : ""}
        </div>
        ${d.board_online ? `<div class="row-actions-h board-menu" data-boardbox="${esc(d.name)}" hidden style="margin-top:6px">
          <button class="btn btn-sm btn-label-warning" data-board="reflash" data-bname="${esc(d.name)}" data-busykey="board-reflash:${esc(d.name)}" title="Nạp đè firmware mới nhất, giữ tên — iPhone tự nối lại Bluetooth">Nạp lại firmware</button>
          ${d.win ? `<button class="btn btn-sm btn-label-warning" data-board="driver" data-bname="${esc(d.name)}" data-busykey="board-driver:${esc(d.name)}" title="Cài lại driver USB của board (Windows) — dùng khi board không nhận / sau khi cập nhật Windows">Cài lại driver</button>` : ""}
          <button class="btn btn-sm btn-label-danger" data-board="erase" data-bname="${esc(d.name)}" data-busykey="board-erase:${esc(d.name)}" title="Xoá sạch firmware — mất ghép nối Bluetooth">Xoá firmware</button>
        </div>` : ""}</td>`;
    tb.appendChild(tr);
  });
  $$("[data-edit]", tb).forEach(b => b.onclick = () => editDevice(b.dataset.edit));
  $$("[data-ready]", tb).forEach(b => b.onclick = () => openReadiness(b.dataset.ready, b.dataset.rname));
  $$("[data-del]", tb).forEach(b => b.onclick = () => deleteDevice(b.dataset.del));
  $$("[data-probe]", tb).forEach(b => b.onclick = () => probeMatch(b.dataset.probe));
  $$("[data-pointer]", tb).forEach(b => b.onclick = () => pointerFix(b.dataset.pointer, b));
  $$("[data-catalog]", tb).forEach(b => b.onclick = () => catalogOpen(b.dataset.catalog, b));
  $$("[data-boardmenu]", tb).forEach(b => b.onclick = () => {
    const box = $(`[data-boardbox="${CSS.escape(b.dataset.boardmenu)}"]`, tb);
    if (box) box.hidden = !box.hidden;
  });
  $$("[data-board]", tb).forEach(b => b.onclick = () => boardAction(b.dataset.board, b.dataset.bname, b));
  bindRunControls(tb);
  wireCopyUdid(tb);
  renderPager("dev-pager", list.length, DEV_PAGE, p => { DEV_PAGE = p; renderDevices(); });
}

// «Kiểm tra danh mục»: quét cả danh sách gói trên máy, đếm mỗi gói khớp mấy ô (0 = khai sai / không có; 1 = đúng; 2+ = trùng → web nạp không giao)
// Nút «Danh mục»: máy đã có kết quả → mở kết quả lần trước (có nút «Kiểm tra lại»); chưa có → kiểm luôn.
const CATALOG_LAST_MS = 5000;          // chờ kết quả cũ (tệp trên máy này) tối đa chừng này; không có thì hỏi kiểm mới luôn
const CATALOG_OPENING = new Set();     // máy đang chờ kết quả cũ / đang hỏi: bấm đúp không sinh hộp hỏi thứ hai (lúc đang KIỂM thì holdWork giữ)
async function catalogOpen(name, btn) {
  if (CATALOG_OPENING.has(name)) { toast(`Đang mở «Danh mục» của máy ${name} rồi — chờ hộp hiện ra`, "warn"); return; }
  const opened = () => CATALOG_OPENING.delete(name);
  CATALOG_OPENING.add(name);
  try {
    let last = null;
    try { const r = await inTime(API().catalog_results(), CATALOG_LAST_MS); last = r && r.results && r.results[name]; } catch (e) { last = null; }
    if (last && last.ok) { showCatalog(name, last, btn); return; }
    await catalogCheck(name, btn, null, opened);
  } finally { opened(); }
}

async function catalogCheck(name, btn, currency, asked) {        // asked(): đã hỏi xong — trả cờ «đang mở» TRƯỚC khi chờ lần kiểm trên máy
  if (!currency && !(await confirmBox(`Kiểm tra danh mục gói trên iPhone của «${name}»?

Mở sẵn DANH SÁCH GÓI trong game trước. Tool chỉ lướt danh sách (không bấm ô nào), khoảng 1–2 phút.`))) return;
  if (asked) asked();
  const w = holdWork("catalog", name, btn);
  if (!w) return;
  let r;
  try { r = await API().catalog_check(name, null, currency || null); } catch (e) { r = { ok: false, msg: String(e) }; }
  if (w.gone(r, (pre) => toast(pre + lateText(r) + (r && r.ok ? "\nBấm «Danh mục» để xem từng gói" : ""), r && r.ok ? "" : "warn", 30000))) return;      // (kết quả backend đã lưu lại)
  w.end();
  if (r && r.need_currency) {
    const f = await askForm("Loại tiền của cửa hàng", r.msg || "", [{ key: "cur", label: "Loại tiền (như máy hiện: ¥, CHF, kr…)", value: "¥" }]);
    if (f && f.cur) return catalogCheck(name, btn, f.cur);
    return;
  }
  if (!r || !r.ok) { toast((r && r.msg) || "Không kiểm được", "bad", 10000); return; }
  showCatalog(name, r, btn);
}

function catalogEsc(e) {
  if (e.key === "Escape" && !$("#catalog-modal").hidden) { e.preventDefault(); e.stopPropagation(); closeCatalog(); }
}
function closeCatalog() {
  $("#catalog-modal").hidden = true;
  document.removeEventListener("keydown", catalogEsc);
}

function showCatalog(name, r, btn) {
  const rows = Object.entries(r.packages || {}).map(([code, v]) => {
    const n = v.count;
    const cls = n === 1 ? "ok" : n === null || n === undefined ? "mut" : n === 0 ? "warn" : "bad";
    const txt = n === 1 ? "đúng 1 ô" : n === null || n === undefined ? (v.why || "—") : n === 0 ? "không thấy" : `${n} ô — TRÙNG`;
    const seen = (v.cards || []).map(c => `<div class="small text-muted mono">${esc(c)}</div>`).join("");
    return `<tr><td class="mono">${esc(code)}</td><td>${esc(v.name || "")}${seen}</td><td><span class="pill ${cls}">${esc(txt)}</span></td></tr>`;
  }).join("");
  const extra = (r.unclaimed || []).length ? `<div class="mt-3 small"><b>Ô không gói nào nhận (${r.unclaimed.length}):</b><ul class="mb-0">${r.unclaimed.map(u => `<li class="mono">${esc(u)}</li>`).join("")}</ul></div>` : "";
  const when = r.at ? new Date(r.at * 1000).toLocaleString() : "";
  const html = `<div class="small text-muted mb-2">Máy «${esc(name)}» · pool <span class="mono">${esc(r.pool)}</span> · ${esc(r.currency)} · ${r.cards} ô trên ${r.screens} màn${when ? " · kiểm lúc " + esc(when) : ""}</div>
    <table class="table table-sm mb-0"><thead><tr><th>Mã gói</th><th>Tên</th><th>Kết quả</th></tr></thead><tbody>${rows}</tbody></table>${extra}
    <div class="small text-muted mt-2">«TRÙNG»: web nạp không giao gói này cho máy dùng ${esc(r.currency)} — thêm chữ phụ cho gói ở trang sửa game. «Không thấy»: chữ gói / giá khai sai, hoặc cửa hàng của tài khoản này không có gói.</div>`;
  const ov = $("#catalog-modal");
  const body = $("#catalog-body");
  body.innerHTML = html;
  body.scrollTop = 0;
  ov.hidden = false;
  document.removeEventListener("keydown", catalogEsc);
  document.addEventListener("keydown", catalogEsc);
  ov.onclick = (e) => { if (e.target === ov) { closeCatalog(); } };
  $("#catalog-close").onclick = () => { closeCatalog(); btn && btn.focus && btn.focus(); };
  $("#catalog-again").onclick = () => { closeCatalog(); catalogCheck(name, btn); };
}

async function pointerFix(name, btn) {
  if (!(await confirmBox(`Làm rõ con trỏ trên iPhone của «${name}»?\n\nTool sẽ tự mở Cài đặt → Trợ năng → Điều khiển con trỏ: bật «Tăng độ tương phản», tắt «Tự động ẩn con trỏ», chọn viền màu xanh lá. iPhone để ngôn ngữ khác English / Tiếng Việt thì tool đổi sang English qua cáp USB trước (tự khởi động lại iPhone). Bước nào không thấy thì nhờ AI (nếu đã cấu hình). Mất 2–6 phút — đừng động vào máy.`))) return;
  const w = holdWork("pointer", name, btn);
  if (!w) return;
  try {
    const r = await API().pointer_fix(name, "green");
    if (w.gone(r)) return;
    toast((r && r.msg) || "Không rõ kết quả", r && r.ok ? "ok" : "bad", r && r.restart ? 30000 : 10000);
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  w.end();
}

async function boardAction(act, name, btn) {
  if (act === "reflash") {
    if (!(await confirmBox(`Nạp lại firmware cho board «${name}»?\n\nNạp đè bản mới nhất, giữ nguyên tên — ghép nối Bluetooth vẫn còn, iPhone tự nối lại. Khoảng 30 giây.`))) return;
  } else if (act === "erase") {
    if (!(await confirmBox(`XOÁ SẠCH firmware của board «${name}»?\n\n⚠️ Mất ghép nối Bluetooth: sau đó phải nạp lại firmware rồi vào iPhone → Bluetooth → «Quên thiết bị này» và ghép lại từ đầu.\n\nChỉ cần cập nhật? Dùng «Nạp lại firmware».`))) return;
  } else if (act === "driver") {
    if (!(await confirmBox("Cài lại driver USB của board? Windows sẽ hỏi quyền quản trị. Xong thì rút board ra cắm lại."))) return;
  } else return;
  const w = holdWork("board-" + act, name, btn);
  if (!w) return;
  try {
    const r = act === "reflash" ? await API().board_reflash(name)
            : act === "erase" ? await API().board_erase(name)
            : await API().sys_install_tool("esp-driver");
    const say = (pre = "") => {          // (nạp / xoá board không bao giờ nhả cờ nên không có trả lời «muộn»; cài driver thì có — cùng một lời báo)
      if (r && r.ok) { toast(pre + (act === "reflash" ? "Đã nạp lại firmware" : act === "erase" ? "Đã xoá firmware" : "Đã cài driver — rút board ra cắm lại"), "ok", pre ? 30000 : undefined); return; }
      const last = String((r && (r.log || r.error)) || "").split("\n").filter(Boolean).slice(-1)[0] || "";
      toast(pre + ((r && r.busy) ? "Đang có việc cài / gỡ khác — chờ xong rồi bấm lại"
            : (act === "driver" ? "Chưa cài được driver" : act === "erase" ? "Xoá thất bại" : "Nạp thất bại") + (last ? ": " + last : "")), "bad", pre ? 30000 : 10000);
    };
    if (w.gone(r, say)) return;
    say();
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  w.end();
  if (act !== "driver") rescan();
}

async function deleteDevice(name) {
  if (!(await confirmBox(`Xoá thiết bị “${name}” khỏi danh sách?\n(Chỉ xoá cấu hình trong app — không ảnh hưởng iPhone hay board ESP.)`))) return;
  try {
    const r = await API().delete_device(name);
    if (r && r.ok === false) { toast("Lỗi: " + (r.error || "?"), "bad"); return; }
    if (r && r.note) toast(r.note, "warn", 30000);      // (vừa gỡ dòng cũ chắn việc đổi tên: tên đó trong danh sách bây giờ là máy khác — đọc xong đã)
    else toast("Đã xoá " + name, "ok");
    await loadDevices();
  } catch (e) { toast("Lỗi xoá: " + e, "bad"); }
}

/* =========================================================
   DÒ MÁY — nhận diện iPhone đang nối board (rung chuột + so màn)
   ========================================================= */
let PROBE_LATE = false;                // lần dò đang giữ cờ đã quá hạn: cho đóng hộp (cờ vẫn giữ — backend không có chốt chặn lần dò thứ hai)
function closeProbe() {
  if (PROBING && !PROBE_LATE) { toast("Đang dò máy — chờ xong rồi đóng hộp này", "warn"); return; }
  $("#probe-modal").hidden = true;
}
async function probeMatch(name) {
  const w = holdWork("probe", name, null, { key: "probe", drop: () => { PROBING = PROBE_LATE = false; }, overdue: () => { PROBE_LATE = true;
    $("#probe-body").innerHTML = `<div class="text-danger p-2">App chưa trả lời — việc dò có thể vẫn đang chạy. Đóng hộp này được; xem nhật ký trước khi dò lại.</div>`; } });
  if (!w) return;
  PROBING = true;
  $("#probe-sub").textContent = `Board: ${name}`;
  $("#probe-body").innerHTML = `<div class="py-4 text-center text-muted">
    <span class="spinner"></span><br><br>
    Đang rung chuột qua board &amp; so màn hình các iPhone…<br>
    <span class="small">Đừng động vào máy. Cần iPhone bật AssistiveTouch (con trỏ hiện) + đã mount DDI.</span></div>`;
  $("#probe-modal").hidden = false;
  try {
    const r = await API().probe_match(name);
    w.end();                                       // (trước loadDevices: lần tải danh sách máy không thuộc việc dò)
    renderProbe(name, r);
    if (r && r.ok) await loadDevices();
  } catch (e) {
    $("#probe-body").innerHTML = `<div class="text-danger p-2">Lỗi: ${esc(e)}</div>`;
  } finally { w.end(); }
}

function renderProbe(name, r) {
  const body = $("#probe-body");
  const rankHtml = (r && r.ranked && r.ranked.length)
    ? `<div class="mt-3 small text-muted">Mức phản ứng từng máy: ${r.ranked.map(x => `${esc(x.name || "?")} = ${x.score}`).join(" · ")}</div>`
    : "";
  if (!r || !r.ok) {
    body.innerHTML = `<div class="pill warn" style="padding:.45rem .75rem">${esc((r && r.error) || "Không xác định được máy")}</div>${rankHtml}
      <div class="mt-3"><button class="btn btn-sm btn-primary" data-reprobe="${esc(name)}">Dò lại</button></div>`;
  } else {
    body.innerHTML = `
      <div class="pill ok mb-3" style="padding:.45rem .75rem">✓ Đã nhận diện &amp; gán vào board ${esc(name)}</div>
      <div class="ov-kv"><span>iPhone</span><span>${esc(r.name || "—")}</span></div>
      <div class="ov-kv"><span>Model</span><span>${esc(r.model || "—")}</span></div>
      <div class="ov-kv"><span>iOS</span><span>${esc(r.ios || "—")}</span></div>
      <div class="ov-kv"><span>UDID</span><span class="mono">${esc((r.udid || "").slice(0, 18))}…</span></div>
      ${r.shot ? `<img src="${r.shot}" alt="màn hình" style="width:100%;max-height:340px;object-fit:contain;margin-top:12px;border-radius:10px;border:1px solid var(--bs-border-color)">` : ""}
      ${rankHtml}`;
    toast(`Board ${name} → ${r.name || (r.udid || "").slice(0, 8)}`, "ok");
  }
  $$("[data-reprobe]", body).forEach(b => b.onclick = () => probeMatch(b.dataset.reprobe));
}

function renderIOS() {
  const tb = $("#ios-tbody");
  tb.innerHTML = "";
  const cnt = $("#seg-ios-c"); if (cnt) cnt.textContent = IOS.length;
  const lbl = $("#ios-count-lbl"); if (lbl) lbl.textContent = IOS.length ? `${IOS.length} máy` : "";
  const list = IOS.filter(matchIos);
  const emptyEl = $("#ios-empty");
  if (!list.length) {
    renderPager("ios-pager", 0, 1, () => {});
    if (!IOS.length) {
      emptyEl.textContent = "Không có iPhone nào đang cắm.";
      emptyEl.hidden = IOS_LOADING;
      if (IOS_LOADING) tb.innerHTML = `<tr><td colspan="3" class="p-4 text-center text-muted">
        <span class="spinner" style="width:18px;height:18px;vertical-align:-4px"></span>
        &nbsp; Đang tải iPhone…</td></tr>`;
    } else {
      emptyEl.textContent = `Không iPhone nào khớp “${DEV_Q}”.`;
      emptyEl.hidden = false;
    }
    return;
  }
  emptyEl.hidden = true;
  const mapped = new Set(DEVICES.filter(d => d.udid).map(d => d.udid));
  IOS_PAGE = clampPage(IOS_PAGE, list.length);
  const slice = list.slice((IOS_PAGE - 1) * PAGE_SIZE, IOS_PAGE * PAGE_SIZE);
  slice.forEach(p => {
    const isMapped = mapped.has(p.udid);
    const dv = DEVICES.find(d => d.udid && d.udid === p.udid);          // board đang điều khiển iPhone này (nếu đã gán)
    const u = esc(p.udid || "");
    const nm = esc(p.name || "—");
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>
        <div class="cell-name">${nm}</div>
        <div class="cell-pills">${isMapped
          ? `<span class="pill ok">đã gán board</span>`
          : `<span class="pill warn">chưa gán board</span>`}
          ${dv && dv.running ? `<span class="pill ok" style="font-size:.66rem">▶ đang chạy ${esc([dv.run_group, dv.run_script].filter(Boolean).join(" · "))}</span>` : ""}</div>
        ${dv ? `<div class="cell-run">${runControlsHtml(dv.name, devRunState(dv))}</div>` : ""}</td>
      <td>
        <div class="cell-name">${esc(p.model || p.product_type || "iPhone")}</div>
        <div class="cell-pills">${p.ios ? `<span class="pill ok">iOS ${esc(p.ios)}</span>` : `<span class="pill mut">—</span>`} ${udidCell(p.udid, "—")}</div></td>
      <td class="ta-r">
        <div class="row-actions-h">
          <button class="btn btn-sm btn-primary"          data-iosact="check"   data-u="${u}" data-nm="${nm}">Kiểm tra</button>
          <button class="btn btn-sm btn-label-secondary"  data-iosact="pair"    data-u="${u}" data-busykey="ios-pair:${u}">Ghép nối</button>
          <button class="btn btn-sm btn-label-secondary"  data-iosact="devmode" data-u="${u}" data-busykey="ios-devmode:${u}" title="Hiện mục Developer Mode trong Cài đặt của iPhone — rồi tự bật trên máy">Bật Dev</button>
          <button class="btn btn-sm btn-label-secondary"  data-iosact="mount"   data-u="${u}" data-busykey="ios-mount:${u}">Mount</button>
          ${dv ? `<button class="btn btn-sm btn-label-secondary" data-iosact="setup" data-u="${u}" data-b="${esc(dv.name)}" data-busykey="setup:${u}" title="Con trỏ rõ + xoá bàn phím Tiếng Việt + đổi máy sang tiếng Anh">Setup</button>
          <button class="btn btn-sm btn-label-secondary" data-iosact="proxy" data-u="${u}" data-b="${esc(dv.name)}" data-busykey="proxy:${u}" title="Đặt proxy HTTP cho mạng Wi-Fi đang nối của iPhone">Proxy</button>` : ""}
          ${isMapped ? "" : `<button class="btn btn-sm btn-label-secondary" data-iosact="assign" data-u="${u}" data-nm="${nm}">Gán board</button>`}
        </div></td>`;
    tb.appendChild(tr);
  });
  $$("[data-iosact]", tb).forEach(b => b.onclick = () => iosRowAction(b.dataset.iosact, b));
  bindRunControls(tb);
  wireCopyUdid(tb);
  renderPager("ios-pager", list.length, IOS_PAGE, p => { IOS_PAGE = p; renderIOS(); });
}

// Developer Mode: app chỉ làm HIỆN mục đó trong Cài đặt của iPhone — bật thì người dùng tự bấm trên máy. (Không bật từ xa: máy có đặt
// mật mã thì iOS từ chối, mà máy nào ở đây cũng có mật mã.)
const DEVMODE_HOWTO = "Đã hiện mục Developer Mode trên iPhone. Tự bật trên máy: Cài đặt → Quyền riêng tư & Bảo mật → Developer Mode "
  + "(Chế độ nhà phát triển, ở cuối trang) → bật → bấm «Khởi động lại» → máy khởi động lại xong thì mở khoá, bấm «Bật» và nhập mật mã. "
  + "Chưa thấy mục đó: tắt hẳn app Cài đặt rồi mở lại.";

async function iosRowAction(act, btn) {
  const u = btn.dataset.u;
  if (!u) { toast("iPhone này chưa đọc được UDID", "warn"); return; }
  if (act === "check")  return openReadiness(u, btn.dataset.nm || "");
  if (act === "assign") return assignBoard(u, btn.dataset.nm || "");
  if (act === "setup")  return iphoneSetup(btn.dataset.b, btn);
  if (act === "proxy")  return iphoneProxy(btn.dataset.b, btn);
  const map = {
    pair:    { note: "Nhìn iPhone → bấm “Tin cậy” + nhập passcode." },
    devmode: { note: DEVMODE_HOWTO, ms: 15000 },
    mount:   { note: "Đang tải & mount DDI (lần đầu cần mạng)." },
  }[act];
  const fn = { pair: "ios_pair", devmode: "ios_reveal_devmode", mount: "ios_mount" }[act];
  if (!fn) return;
  const w = holdWork("ios-" + act, btn.dataset.nm || "", btn, { key: "ios-" + act + ":" + u });
  if (!w) return;
  try {
    const r = await API()[fn](u);
    if (r && r.ok) { toast("Xong", "ok"); if (map.note) toast(map.note, "", map.ms); }
    else toast("Lỗi: " + ((r && (r.log || r.error)) || "không rõ"), "bad");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  w.end();
}

// «Setup»: chuẩn bị máy cho farm, BẤM MỘT LẦN — xem iphonesetup.py. Đổi ngôn ngữ đi qua cáp USB và làm TRƯỚC: tool tự khởi động lại iPhone,
// mount lại DDI, mở lại máy; chỉ máy có MẬT MÃ mới phải tự khởi động lại + mở khoá (r.restart).
async function iphoneSetup(board, btn) {
  if (!board) return;
  if (!(await confirmBox(`Setup iPhone của «${board}»?\n\nTool sẽ tự làm lần lượt:\n• đổi ngôn ngữ máy sang English qua cáp USB (iPhone để tiếng gì cũng được — tool tự khởi động lại iPhone, tự mount lại, tự mở lại máy; riêng iPhone có MẬT MÃ thì bạn phải tự khởi động lại + mở khoá)\n• làm rõ con trỏ (tương phản, không tự ẩn, viền xanh lá)\n• xoá bàn phím Tiếng Việt, giữ / thêm bàn phím English (các bàn phím khác để nguyên)\n• tắt tự viết hoa / tự sửa của bàn phím ngoài\n• xoá dữ liệu web konami.net trong Safari (KHÔNG đổi được ngôn ngữ trang đăng nhập KONAMI mở từ game — trang đó đi theo tài khoản vừa chuyển dữ liệu)\n\nBước nào không thấy thì nhờ AI (nếu đã cấu hình); một bước hỏng vẫn làm tiếp các bước sau. Mất 5–10 phút — đừng động vào máy.`))) return;
  const w = holdWork("setup", board, btn);
  if (!w) return;
  try {
    const r = await API().iphone_setup(board);
    const say = (pre = "") => {
      toast(pre + ((r && r.msg) || "Không rõ kết quả"), r && r.ok ? "ok" : "bad", pre || (r && !r.ok) ? 30000 : 12000);
      if (r && r.restart) noticeBox(       // không chờ: hộp có thể nằm đó rất lâu, nút phải nhả ngay. Trả lời muộn cũng phải hiện: iPhone đang chờ người khởi động lại
        (pre ? `iPhone của «${board}» — ` : "") + "Đã đặt ngôn ngữ English nhưng tool không tự khởi động lại iPhone (máy có mật mã, hoặc không đọc được máy có mật mã hay không).\n\nKhởi động lại iPhone (tắt hẳn rồi bật lại), mở khoá máy, bấm «Mount» ở hàng iPhone này rồi bấm «Setup» lần nữa.");
    };
    if (w.gone(r, say)) return;
    say();
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  w.end();
}

// «Proxy»: iOS chỉ có proxy HTTP theo TỪNG mạng Wi-Fi → đặt cho mạng đang nối. Để trống = tắt proxy.
async function iphoneProxy(board, btn) {
  if (!board) return;
  const r = await askForm("Proxy cho iPhone", `Máy: ${board}\nĐặt proxy HTTP cho mạng Wi-Fi iPhone đang nối. Để trống «Máy chủ» = tắt proxy.\n`
    + "Tool đọc lại máy chủ / cổng / tên sau khi lưu; mật khẩu thì không kiểm được (ảnh chụp không thấy ô mật khẩu).", [
    { key: "host", label: "Máy chủ", value: "", placeholder: "vd 1.2.3.4 hoặc proxy.example.com" },
    { key: "port", label: "Cổng", value: "", placeholder: "vd 8080" },
    { key: "user", label: "Tên đăng nhập (nếu có)", value: "" },
    { key: "pass", label: "Mật khẩu (nếu có)", type: "password", value: "" },
  ]);
  if (!r) return;
  const host = (r.host || "").trim();
  const text = host ? [host, (r.port || "").trim()].concat((r.user || "").trim() ? [(r.user || "").trim(), r.pass || ""] : []).join(":") : "";
  const w = holdWork("proxy", board, btn);
  if (!w) return;
  try {
    const res = await API().iphone_proxy(board, text);
    if (w.gone(res)) return;
    toast((res && res.msg) || "Không rõ kết quả", res && res.ok ? "ok" : "bad", 12000);
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  w.end();
}

async function assignBoard(udid, name) {
  if (!DEVICES.length) { toast("Chưa có board nào. Quét board trước rồi gán.", "warn"); return; }
  const options = DEVICES.map(d => ({
    value: d.name,
    label: d.name
      + (d.ble === true ? "  ·  ● Bluetooth đang nối" : d.ble === false ? "  ·  Bluetooth rớt" : "")
      + (d.udid ? (d.udid === udid ? "  ·  (máy này)" : "  ·  (đã gán máy khác)") : "  ·  (trống)")
  }));
  // ưu tiên board ĐANG NỐI Bluetooth và chưa gán — nhiều khả năng là cái đang điều khiển máy này
  const prefer = DEVICES.find(d => d.ble === true && !d.udid)
              || DEVICES.find(d => d.ble === true) || DEVICES[0];
  const r = await askForm("Gán iPhone vào board",
    `iPhone: ${name} · ${udid.slice(0, 12)}…\nMẹo: chọn board đang “Bluetooth nối” — đó là board đang điều khiển máy này.`, [
    { key: "board", label: "Chọn board", type: "select", value: prefer.name, options },
    { key: "label", label: "Nhãn hiển thị", value: name, placeholder: "VD: Máy 01" },
  ]);
  if (!r || !r.board) return;
  try {
    const res = await API().set_udid(r.board.trim(), udid, r.label.trim());
    if (res && res.ok === false) { toast("Lỗi: " + (res.error || "?"), "bad"); return; }
    toast("Đã gán iPhone vào " + r.board, "ok");
    await loadDevices();
  } catch (e) { toast("Lỗi gán: " + e, "bad"); }
}

async function editDevice(name) {
  const d = DEVICES.find(x => x.name === name);
  if (!d) return;
  const fields = [];
  if (IOS.length || d.udid) {
    const opts = [{ value: "", label: "— Bỏ trống (gỡ gán) —" }];
    IOS.forEach(p => opts.push({ value: p.udid,
      label: `${p.name || "iPhone"} · ${p.model || p.product_type || ""} · ${(p.udid || "").slice(0, 8)}…` }));
    if (d.udid && !IOS.some(p => p.udid === d.udid))   // máy đã gán nhưng giờ không cắm USB
      opts.push({ value: d.udid, label: `(đã gán, hiện không cắm) ${d.udid.slice(0, 8)}…` });
    fields.push({ key: "udid", label: "iPhone (chọn máy đang cắm USB)", type: "select", value: d.udid || "", options: opts });
  } else {
    fields.push({ key: "udid", label: "UDID iPhone", value: d.udid || "", placeholder: "40 ký tự UDID" });
  }
  fields.push({ key: "label", label: "Nhãn hiển thị", value: d.label || "", placeholder: "VD: Máy 01" });
  const r = await askForm("Gán iPhone cho board", `Board: ${name}`, fields);
  if (!r) return;
  try {
    const res = await API().set_udid(name, r.udid.trim(), r.label.trim());
    if (res && res.ok === false) { toast("Lỗi: " + (res.error || "không rõ"), "bad"); return; }
    toast("Đã cập nhật " + name, "ok");
    await loadDevices();
  } catch (e) { toast("Lỗi: " + e, "bad"); }
}

async function rescan() {
  setConn(true, "Đang quét…");
  try {
    const r = await API().rescan();
    if (r && r.ok === false) { toast("Lỗi quét: " + (r.error || ""), "bad"); }
    else toast("Đã quét lại board", "ok");
    await loadDevices();
  } catch (e) { toast("Lỗi quét: " + e, "bad"); }
}

/* =========================================================
   Kiểm tra iPhone (sẵn sàng chụp màn hình)
   ========================================================= */
let READY_UDID = null, READY_NAME = "", READY_BOARD = "", READY_BLE = null;

function openReadiness(udid, name) {
  READY_UDID = udid; READY_NAME = name || "";
  const dev = DEVICES.find(d => d.udid === udid);
  READY_BOARD = dev ? dev.name : "";
  READY_BLE = dev ? dev.ble : null;   // theo lần quét gần nhất; có nút "Dò lại" để kiểm tra trực tiếp
  $("#ready-sub").textContent = `${name || ""} · ${udid.slice(0, 12)}…`;
  $("#ready-modal").hidden = false;
  checkReady();
}

async function checkReady() {
  const body = $("#ready-body");
  body.innerHTML = `<div class="py-4 text-center text-muted"><span class="spinner"></span>&nbsp; Đang kiểm tra…</div>`;
  let r;
  try { r = await API().ios_check(READY_UDID); }
  catch (e) { body.innerHTML = `<div class="text-danger p-2">Lỗi: ${esc(e)}</div>`; return; }
  if (!r || !r.ok) { body.innerHTML = `<div class="text-danger p-2">Lỗi: ${esc((r && r.error) || "không rõ")}</div>`; return; }
  renderReady(r);
}

// ok: true = ✓ · false = ✕ (hỏng / thiếu) · null = «–» chưa kết luận được (vd iPhone chưa gán board nên chưa biết hỏi board nào)
function readyRow(ok, title, desc, actionsHtml) {
  return `<div class="ready-item">
    <div class="ready-ico ${ok === true ? "ok" : ok === null ? "" : "bad"}">${ok === true ? "✓" : ok === null ? "–" : "✕"}</div>
    <div class="ready-info"><div class="ready-title">${esc(title)}</div><div class="ready-desc">${desc}</div></div>
    <div class="ready-act">${ok ? `<span class="pill ok">OK</span>` : actionsHtml}</div>
  </div>`;
}

function renderReady(r) {
  const body = $("#ready-body");
  const ble = READY_BLE;
  const shotBadge = r.ready
    ? `<span class="pill ok">✓ Chụp màn hình (USB): sẵn sàng</span>`
    : `<span class="pill warn">Chụp màn hình (USB): chưa sẵn sàng</span>`;
  // Trạng thái Bluetooth là của BOARD đã gán cho iPhone này. Chưa gán → app không biết hỏi board nào: nói đúng thế (kèm nút «Gán board»),
  // KHÔNG báo «chưa nối» + bảo ghép lại — board có thể đã nối Bluetooth rồi (gặp thật: board «Bluetooth nối» mà hộp này báo ✕).
  const noBoard = !READY_BOARD;
  const free = DEVICES.filter(d => d.ble === true && !d.udid).map(d => d.name);   // board đang nối Bluetooth mà chưa gán iPhone nào
  const bleBadge = noBoard ? `<span class="pill warn">Điều khiển (Bluetooth): chưa gán board</span>`
                 : ble === true ? `<span class="pill ok">✓ Điều khiển (Bluetooth): đã nối</span>`
                 : ble === false ? `<span class="pill bad">✕ Điều khiển (Bluetooth): chưa nối</span>`
                 : `<span class="pill mut">Điều khiển (Bluetooth): ?</span>`;
  const bleDesc = noBoard
    ? "iPhone này chưa gán board nào nên app chưa biết board nào điều khiển nó (Bluetooth có thể đã nối). Bấm «Gán board» rồi chọn board đang "
      + "nối Bluetooth với iPhone này" + (free.length === 1 ? ` — có vẻ là <b>${esc(free[0])}</b> (đang nối Bluetooth, chưa gán iPhone nào).`
        : free.length ? ` (đang nối Bluetooth, chưa gán: ${free.map(esc).join(", ")}).` : ".")
    : ble === true ? "Board ESP32 đã nối Bluetooth với iPhone — bấm/gõ được."
    : ble === false ? "Vào iPhone → Bluetooth → ghép lại board ESP32 (nếu vừa xoá/nạp thì “Quên thiết bị này” rồi ghép lại)."
    : `Chưa biết board ${esc(READY_BOARD)} có đang nối Bluetooth không — bấm «Dò lại» để hỏi board.`;
  const bleOk = noBoard || (ble !== true && ble !== false) ? null : ble;
  body.innerHTML = `
    <div class="mb-3 d-flex flex-wrap gap-2">${shotBadge}${bleBadge}</div>
    <div class="ready-sec">Chụp màn hình — qua cáp USB</div>
    ${readyRow(r.trusted, "Tin cậy máy tính (Trust)", "Cắm USB → bấm “Tin cậy” + nhập passcode trên iPhone",
      `<button class="btn btn-sm btn-primary" data-act="pair" data-busykey="ios-pair:${esc(READY_UDID)}">Ghép nối</button>`)}
    ${readyRow(r.dev_mode, "Developer Mode", "iOS 16+ cần bật: bấm «Hiện mục» rồi tự bật trên iPhone — Cài đặt → Quyền riêng tư &amp; Bảo mật → Developer Mode, cuối trang (máy sẽ khởi động lại). Chưa thấy mục đó: tắt hẳn app Cài đặt rồi mở lại",
      `<button class="btn btn-sm btn-primary" data-act="reveal" data-busykey="ios-devmode:${esc(READY_UDID)}">Hiện mục</button>`)}
    ${readyRow(r.ddi, "Developer Disk Image", "Mount để chụp màn (lần đầu cần mạng)",
      `<button class="btn btn-sm btn-primary" data-act="mount" data-busykey="ios-mount:${esc(READY_UDID)}">Tải &amp; Mount</button>`)}
    <div class="ready-sec">Điều khiển chuột/phím — qua Bluetooth</div>
    ${readyRow(bleOk, "Bluetooth (board ESP32 ↔ iPhone)", bleDesc, noBoard
      ? `<button class="btn btn-sm btn-primary" data-act="assign">Gán board</button>`
      : `<button class="btn btn-sm btn-label-secondary" data-act="blerecheck">Dò lại</button>`)}`;
  $$("[data-act]", body).forEach(b => b.onclick = () => readyAction(b.dataset.act, b));
}

async function recheckBle(btn) {
  if (!READY_BOARD) { toast("Board chưa gán, không dò được", "warn"); return; }
  const board = READY_BOARD, w = holdWork("ble", board, btn);
  if (!w) return;
  let ble = null;
  try {
    const r = await API().ble_status(board);
    if (w.gone(r, (pre) => toast(pre + ((r && (r.status || r.error)) || "không rõ"), "warn", 15000))) return;
    if (r && r.ok) ble = !String(r.status).includes("disconnected");
    else toast("Không dò được: " + ((r && r.error) || "?"), "warn");
  } catch (e) { if (w.gone(e)) return; toast("Lỗi dò BLE: " + e, "bad"); }
  const d = DEVICES.find(x => x.name === board);
  if (d) { d.ble = ble; renderDevices(); updateCounts(); }
  w.end();
  if (READY_BOARD !== board) return;                   // hộp đã mở sang iPhone khác trong lúc chờ
  READY_BLE = ble;
  checkReady();   // dựng lại đầy đủ (query lại USB + BLE mới) để chắc chắn
}

async function readyAction(act, btn) {
  if (act === "blerecheck") return recheckBle(btn);
  if (act === "assign") {                              // gán board ngay trong hộp kiểm, rồi kiểm lại với board vừa gán
    await assignBoard(READY_UDID, READY_NAME);
    const dev = DEVICES.find(d => d.udid === READY_UDID);
    READY_BOARD = dev ? dev.name : ""; READY_BLE = dev ? dev.ble : null;
    return checkReady();
  }
  const map = {
    pair:    { fn: "ios_pair",           confirm: null, note: "Nhìn iPhone và bấm “Tin cậy” + nhập passcode." },
    reveal:  { fn: "ios_reveal_devmode", confirm: null, note: DEVMODE_HOWTO + " Xong bấm “Kiểm tra lại”.", ms: 15000 },
    mount:   { fn: "ios_mount",          confirm: null, note: null },
  }[act];
  if (!map) return;
  const udid = READY_UDID;                             // iPhone của hộp này lúc bấm (hộp có thể mở sang máy khác trong lúc hỏi)
  if (map.confirm && !(await confirmBox(map.confirm))) return;
  const kind = "ios-" + (act === "reveal" ? "devmode" : act), w = holdWork(kind, READY_NAME, btn, { key: kind + ":" + udid });      // cùng khoá với nút ở bảng iPhone
  if (!w) return;
  try {
    const r = await API()[map.fn](udid);
    if (r && r.ok) { toast("Xong", "ok"); if (map.note) toast(map.note, "", map.ms); }
    else toast("Lỗi: " + ((r && r.log) || "không rõ"), "bad");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  w.end();
  setTimeout(checkReady, 900);
}
