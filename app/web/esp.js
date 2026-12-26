// esp.js — trang «ESP32»: quét các board đang cắm USB (kết quả về dần từng board), thẻ của từng board và các việc làm trên board:
// nạp firmware, đổi tên Bluetooth (nạp lại), xoá trắng, đọc thông tin chip — nhật ký của việc đó hiện ngay trong thẻ.

/* =========================================================
   ESP32
   ========================================================= */
async function espScan(btn) {
  if (PROBING) { if (btn) toast("Đang dò máy, thử lại sau khi xong", "warn"); return; }
  const seq = ++ESP_SEQ, w = holdWork("scan", "", btn, { key: "scan:" + seq });
  setScanning(true);
  $("#esp-summary").textContent = "Đang quét cổng USB…";
  renderDevices();                     // hiện "đang quét" ở bảng thiết bị
  let list = [], err = "";
  try { list = await API().esp_scan() || []; } // trả ngay các cổng (flashed=null) → hiện khung + spinner
  catch (e) { err = String(e); }
  w.end();
  if (seq < ESP_GOT || w.late) return;          // lượt mới hơn đã trả lời / quá hạn (setScanning đã chốt lượt này): danh sách cũ không ghi đè
  ESP_GOT = seq;
  if (err) { toast("Lỗi quét ESP: " + err, "bad"); setScanning(false); }
  else ESP_SCANNED = true;
  ESP = list;
  renderESP();
  updateCounts();
  updateEspSummary();
  // kết quả từng board về qua __espUpdate/__devBoard; __scanDone kết thúc
}
let ESP_SEQ = 0, ESP_GOT = 0;          // lượt quét board mới nhất đã gửi / đã trả lời

function updateEspSummary() {
  const pending = ESP.filter(b => b.flashed === null || b.flashed === undefined).length;
  $("#esp-summary").textContent = pending
    ? `Đang kiểm tra ${ESP.length - pending}/${ESP.length} board…`
    : (ESP.length ? `Tìm thấy ${ESP.length} board trên USB.`
                  : "Không thấy board nào. Cắm ESP32 rồi bấm “Quét board”.");
  if (!pending && !ESP.length && ESP_SCANNED && !SCANNING) explainNoBoard();
}

// Quét xong mà không ra board nào: hỏi backend vì sao (Windows: thiếu driver, hay Windows không thấy thiết bị nào → cáp / cổng USB) và nói
// ngay tại đây — người vận hành gặp lỗi ở trang này, không phải ai cũng biết vào Cài đặt → Hệ thống.
async function explainNoBoard() {
  try {
    const r = await API().esp_why_empty();
    if (r && r.ok && r.note && !ESP.length && !SCANNING) $("#esp-summary").textContent = r.note;
  } catch (e) {}
}

// Board ĐÃ BIẾT (máy trong danh sách thiết bị) mà lượt quét không thấy — hỏi backend tình trạng theo Windows (mất kết nối USB / lỗi driver /
// cổng còn mà board không trả lời) để thẻ của nó KHÔNG biến mất: người vận hành thấy ngay board nào mất, vì sao, và nút để làm tiếp.
let ESP_MISSING = [];
async function loadMissingBoards() {
  try {
    const r = await API().esp_missing();
    ESP_MISSING = (r && r.ok && r.boards) || [];
  } catch (e) { ESP_MISSING = []; }
  renderESP();
}

function missingCard(m) {
  const pill = m.state === "gone" ? `<span class="pill bad">mất kết nối USB</span>`
    : m.state === "driver" ? `<span class="pill bad">lỗi driver</span>`
    : m.state === "silent" ? `<span class="pill warn">không trả lời</span>` : `<span class="pill mut">không thấy</span>`;
  return `
      <div class="esp-top">
        <div>
          <div class="esp-port">${esc(m.port || "—")}</div>
          <div class="esp-chip">${esc(m.name)}</div>
        </div>
        ${pill}
      </div>
      <div class="esp-meta">
        <div class="row"><span>Tên BLE</span><span class="val esp-name-big">${esc(m.name)}</span></div>
        <div class="row"><span>Cổng lần cuối</span><span class="val">${esc(m.port || "chưa biết")}</span></div>
        <div class="esp-health warn">${esc(m.note)}</div>
      </div>
      <div class="esp-actions">
        <button class="btn btn-sm btn-primary" data-miss="scan">Quét lại</button>
        ${m.driver ? `<button class="btn btn-sm btn-label-warning" data-miss="driver">Cài lại driver</button>` : ""}
        ${m.flash ? `<button class="btn btn-sm btn-label-warning" data-miss="flash" data-port="${esc(m.port)}" data-name="${esc(m.name)}">Nạp lại firmware</button>` : ""}
      </div>
      <div class="esp-logbox"></div>`;
}

async function handleMissing(action, btn) {
  const card = btn.closest(".esp-card");
  if (action === "scan") return espScan(btn);
  if (espBusy(card)) return;
  if (action === "driver") {
    const w = espHold(card, "board-driver", "Đang cài lại driver… (Windows sẽ hỏi quyền quản trị)");
    if (!w) return;
    try {
      const r = await API().sys_install_tool("esp-driver");
      const say = (pre = "") => {
        toast(pre + (r && r.ok ? "Đã cài driver — rút board ra cắm lại rồi bấm «Quét lại»"
          : r && r.busy ? "Đang có việc cài / gỡ khác — chờ xong rồi bấm lại"
          : r && r.manual ? "Cần cài tay — xem nhật ký trong thẻ" : "Chưa cài được driver"), r && r.ok ? "ok" : r && (r.busy || r.manual) ? "warn" : "bad", pre ? 30000 : undefined);
        showEspLog(card, (r && r.log) || "");
      };
      if (w.gone(r, say)) return;
      w.end();
      say();
    } catch (e) { if (w.gone(e)) return; w.end(); toast("Lỗi: " + e, "bad"); }
  } else if (action === "flash") {
    const port = btn.dataset.port, name = btn.dataset.name;
    if (!(await confirmBox(`Nạp lại firmware (tên «${name}») vào ${port}?\n\nNạp đè giữ nguyên ghép nối Bluetooth — iPhone tự nối lại.`))) return;
    if (!espStillThere(btn, card, name)) return;
    const w = espHold(card, "esp-flash", "Đang nạp firmware… (khoảng 30 giây)");
    if (!w) return;
    try {
      const r = await API().esp_flash(port, name);
      w.end();
      if (r && r.ok) { toast(`Đã nạp firmware: ${r.name}`, "ok"); showEspLog(card, r.log); await espScan(); }
      else { toast(flashFailText(r), "bad"); showEspLog(card, (r && r.log) || ""); }
    } catch (e) { w.end(); toast("Lỗi: " + e, "bad"); }
  }
}

// Thông báo nổi khi lệnh nạp trả về không xong. `renamed`: board ĐÃ nhận tên mới, chỉ dữ liệu của máy (ví, iPhone, nhóm) chưa chuyển xong — app tự làm nốt.
function flashFailText(r) {
  return r && r.renamed ? `Board đã mang tên «${r.renamed}», dữ liệu của máy chưa chuyển xong — xem nhật ký trong thẻ` : "Nạp thất bại";
}

function renderESP() {
  const grid = $("#esp-grid");
  grid.innerHTML = "";
  const known = new Set(ESP.map(b => b.name).filter(Boolean));
  const missing = SCANNING ? [] : ESP_MISSING.filter(m => !known.has(m.name));
  $("#esp-empty").hidden = ESP.length > 0 || missing.length > 0;
  ESP.forEach((b, idx) => {
    const card = document.createElement("div");
    card.className = "esp-card";
    card.dataset.port = b.port;
    card.dataset.key = "port:" + b.port;
    const loading = (b.flashed === null || b.flashed === undefined);
    const flashed = b.flashed === true;
    const working = !!b.busy;            // máy đang chạy: lượt quét không đụng vào cổng của nó
    const badge = loading
      ? `<span class="pill mut"><span class="spinner" style="width:10px;height:10px;border-width:2px;vertical-align:-1px"></span> đang dò</span>`
      : working ? (b.locked ? `<span class="pill mut">🔒 đang được điều khiển</span>` : `<span class="pill ok">▶ đang chạy</span>`)
      : flashed ? `<span class="pill ok">đã nạp</span>` : `<span class="pill bad">chưa nạp</span>`;

    let body = `
      <div class="esp-top">
        <div>
          <div class="esp-port">${esc(b.port)}</div>
          <div class="esp-chip">${esc(b.chip_desc || "ESP32")}</div>
        </div>
        ${badge}
      </div>
      <div class="esp-meta">
        ${b.serial ? `<div class="row"><span>Serial</span><span class="val">${esc(b.serial)}</span></div>` : ""}
        ${(b.vid || b.pid) ? `<div class="row"><span>VID:PID</span><span class="val">${esc(b.vid || "?")}:${esc(b.pid || "?")}</span></div>` : ""}
        ${flashed ? `<div class="row"><span>Tên BLE</span><span class="val esp-name-big">${esc(b.name || "—")}</span></div>` : ""}
        ${flashed ? `<div class="row"><span>Bluetooth</span><span class="val">${b.ble === true ? "✓ đã nối iPhone" : b.ble === false ? "✕ chưa nối" : "?"}</span></div>` : ""}
        ${(flashed && b.health && b.health.ram_total) ? `<div class="row"><span>RAM</span><span class="val">dùng ${Math.round(b.health.ram_used / 1024)} / ${Math.round(b.health.ram_total / 1024)} KB (${Number(b.health.ram_pct)}%)</span></div>` : ""}
        ${(flashed && b.health) ? `<div class="esp-health ${esc(b.health.level)}" title="${esc((b.health.notes || []).join("\n"))}">${esc(b.health.ram_total ? b.health.summary.replace(/^RAM dùng [^·]*· /, "") : b.health.summary)}${(b.health.notes || []).map(n => `<div>⚠ ${esc(n)}</div>`).join("")}</div>` : ""}
      </div>`;

    if (loading) {
      body += `<div class="esp-actions"><span class="muted" style="font-size:.82rem">Đang kiểm tra firmware…</span></div>`;
    } else if (working) {
      body += b.locked
        ? `<div class="esp-actions"><span class="muted" style="font-size:.82rem">Cổng này đang do một chương trình ngoài app giữ (lệnh <b>farm</b> hoặc AI chạy lúc app chưa mở). Lần điều khiển kế tiếp sẽ tự đi qua app.</span></div>`
        : `<div class="esp-actions"><span class="muted" style="font-size:.82rem">Máy này đang chạy — dừng máy (tab Nhóm &amp; Kịch bản) rồi mới đổi tên / nạp lại được.</span></div>`;
    } else if (flashed) {
      body += `
        <div class="esp-actions">
          <button class="btn btn-sm btn-label-secondary" data-esp="rename" data-port="${esc(b.port)}" data-name="${esc(b.name || "")}">Đổi tên</button>
          <button class="btn btn-sm btn-label-secondary" data-esp="chip" data-port="${esc(b.port)}">Thông tin chip</button>
          <button class="btn btn-sm btn-label-warning" data-esp="restart" data-port="${esc(b.port)}" data-name="${esc(b.name || "")}" title="Khởi động lại board ESP32 (Bluetooth rớt vài giây rồi iPhone tự nối lại)">Khởi động lại</button>
          ${b.ble === true ? `<button class="btn btn-sm btn-label-warning" data-esp="btoff" data-port="${esc(b.port)}" data-name="${esc(b.name || "")}" title="Huỷ kết nối Bluetooth với iPhone đang nối (30 giây sau iPhone tự nối lại)">Huỷ kết nối BT</button>` : ""}
          <button class="btn btn-sm btn-danger" data-esp="erase" data-port="${esc(b.port)}" data-name="${esc(b.name || "")}">Xoá sạch</button>
        </div>`;
    } else {
      body += `
        <div class="esp-flash-row">
          <input data-flashname="${idx}" placeholder="Tên BLE, VD: iPhoneFarm-01">
          <button class="btn btn-sm btn-primary" data-esp="flash" data-port="${esc(b.port)}" data-idx="${idx}">Nạp firmware</button>
        </div>`;
    }

    body += `<div class="esp-logbox" data-logbox="${esc(b.port)}"></div>`;
    card.innerHTML = body;
    grid.appendChild(card);
  });

  missing.forEach(m => {
    const card = document.createElement("div");
    card.className = "esp-card esp-missing";
    card.dataset.port = m.port || "";
    card.dataset.key = "miss:" + m.name;
    card.innerHTML = missingCard(m);
    grid.appendChild(card);
  });
  $$(".esp-card", grid).forEach(card => { const w = espWorkOf(card); if (w) espSpinLook(card, w.text, true); });   // việc đang chạy: thẻ vừa vẽ lại vẫn xoay + khoá nút

  $$("[data-esp]", grid).forEach(btn => {
    btn.onclick = () => handleEsp(btn.dataset.esp, btn);
  });
  $$("[data-miss]", grid).forEach(btn => {
    btn.onclick = () => handleMissing(btn.dataset.miss, btn);
  });
}

// Lưới board VẼ LẠI liên tục (quét định kỳ, từng board đẩy về) → thẻ cầm từ trước rời khỏi trang bất cứ lúc nào. Việc đang chạy vì vậy nhớ theo KHOÁ
// của thẻ («port:<cổng>» / «miss:<tên>»): vòng xoay, khoá nút và nhật ký luôn đặt lên thẻ ĐANG HIỆN.
const ESP_WORK = new Map();            // khoá thẻ → {text: việc đang làm, port, hold: lần giữ cờ (core.js holdWork)}
// Bắt đầu một việc trên thẻ board: nhớ theo khoá thẻ + xoay + khoá nút. Trả lần giữ cờ (w.end() trả thẻ về như cũ), hoặc null nếu bị chặn (đã báo).
function espHold(card, kind, text) {
  const key = card.dataset.key, port = card.dataset.port || "", e = { text, port, hold: null };
  e.hold = holdWork(kind, port || key, null, { key: "esp:" + key, drop: () => {
    if (ESP_WORK.get(key) === e) ESP_WORK.delete(key);
    const live = $$(".esp-card", $("#esp-grid")).filter(c => c.dataset.key === key || (port && c.dataset.port === port));      // (thẻ «mất kết nối» quét lại thành thẻ thường)
    (live.length ? live : [card]).forEach(c => { if (!espWorkOf(c)) espSpinLook(c, "", false); });
  } });
  if (!e.hold) return null;
  ESP_WORK.set(key, e);
  espSpinLook(espLiveCard(card) || card, text, true);
  return e.hold;
}
function espLiveCard(card) {
  return $$(".esp-card", $("#esp-grid")).find(c => c.dataset.key === card.dataset.key) || null;
}
function espWorkOf(card) {             // việc đang chạy trên thẻ này (hoặc trên cùng cổng: thẻ «mất kết nối» vừa quét lại thành thẻ thường)
  return ESP_WORK.get(card.dataset.key) || [...ESP_WORK.values()].find(w => w.port && w.port === card.dataset.port) || null;
}
function espBusy(card) {
  const w = espWorkOf(card);
  if (w && w.hold && w.hold.late) holdBlocked(w.hold);           // quá hạn mà cờ vẫn giữ: nói cách gỡ
  else if (w) toast(`Board này đang có việc: ${w.text} Chờ xong rồi bấm lại`, "warn");
  return !!w;
}
// Sau một câu hỏi: board đã nêu còn đó không — thẻ đang hiện phải còn ĐÚNG nút vừa bấm, cho đúng cổng + tên board đó, và chưa có việc nào đang chạy.
function espStillThere(btn, card, name) {
  const port = btn.dataset.port || "", live = espLiveCard(card), who = name || port;
  const same = (b) => b.dataset.esp === btn.dataset.esp && b.dataset.miss === btn.dataset.miss && (b.dataset.port || "") === port && (b.dataset.name || "") === (btn.dataset.name || "");
  if (live && espBusy(live)) return false;
  if (live && $$("button", live).some(same)) return true;
  toast(live ? `Tình trạng board ${who} đã đổi trong lúc hỏi (đang dò lại / đang chạy / đã đổi tên) — CHƯA làm gì. Chờ quét xong rồi bấm lại`
             : `Board ${who} không còn trong danh sách${SCANNING ? " (đang quét lại)" : ""} — CHƯA làm gì. Cắm lại / quét lại rồi bấm lại`, "warn", 10000);
  return false;
}
function espSpinLook(card, text, on) {
  let sp = $(".card-spinner", card);
  if (on) {
    if (!sp) {
      sp = document.createElement("div");
      sp.className = "card-spinner";
      sp.innerHTML = `<span class="spinner"></span><span>${esc(text)}</span>`;
      card.appendChild(sp);
    }
    $$("button, input", card).forEach(el => { if (!el.closest(".card-spinner")) el.disabled = true; });
  } else {
    if (sp) sp.remove();
    $$("button, input", card).forEach(el => el.disabled = false);
  }
}

function showEspLog(card, logText) {
  const box = $(".esp-logbox", espLiveCard(card) || card);
  if (!box) return;
  box.innerHTML = `
    <details class="esp-log-wrap" open>
      <summary>Nhật ký thao tác</summary>
      <div class="esp-log">${esc(logText || "(trống)")}</div>
    </details>`;
}

async function handleEsp(action, btn) {
  const port = btn.dataset.port;
  const card = btn.closest(".esp-card");
  if (espBusy(card)) return;

  if (action === "rename") {
    const newName = await askOne("Đổi tên board", "Tên BLE mới", btn.dataset.name, "iPhoneFarm-01");
    if (!newName) return;
    const w = espHold(card, "esp-flash", "Đang nạp lại firmware với tên mới… (khoảng 30 giây)");
    if (!w) return;
    try {
      const r = await API().esp_flash(port, newName.trim());
      w.end();
      if (r && r.ok) { toast(`Đã đổi tên → ${r.name}`, "ok"); showEspLog(card, r.log); await espScan(); }
      else { toast(flashFailText(r), "bad"); showEspLog(card, (r && r.log) || ""); }
    } catch (e) { w.end(); toast("Lỗi: " + e, "bad"); }

  } else if (action === "flash") {
    const idx = btn.dataset.idx;
    const inp = $(`[data-flashname="${idx}"]`, card);
    const name = (inp && inp.value.trim()) || "";
    if (!name) { toast("Nhập tên BLE trước", "warn"); if (inp) inp.focus(); return; }
    const w = espHold(card, "esp-flash", "Đang nạp firmware… (khoảng 30 giây)");
    if (!w) return;
    try {
      const r = await API().esp_flash(port, name);
      w.end();
      if (r && r.ok) { toast(`Đã nạp firmware: ${r.name}`, "ok"); showEspLog(card, r.log); await espScan(); }
      else { toast(flashFailText(r), "bad"); showEspLog(card, (r && r.log) || ""); }
    } catch (e) { w.end(); toast("Lỗi: " + e, "bad"); }

  } else if (action === "erase") {
    if (!(await confirmBox(`Xoá sạch flash của board ${port}?\n\n⚠️ CẢNH BÁO: Xoá sạch sẽ MẤT ghép nối Bluetooth với iPhone.\nSau đó iPhone sẽ KHÔNG tự thấy lại board — phải vào iPhone →\nBluetooth → "Quên thiết bị này" rồi ghép lại từ đầu.\n\n👉 Chỉ cần đổi tên / cập nhật? Hãy dùng "Đổi tên" hoặc "Nạp\nfirmware" (nạp đè) — giữ nguyên ghép nối, iPhone tự nối lại.\n\nVẫn muốn xoá sạch?`))) return;
    if (!espStillThere(btn, card, port)) return;
    const w = espHold(card, "esp-erase", "Đang xoá flash… (~10s)");
    if (!w) return;
    try {
      const r = await API().esp_erase(port);
      w.end();
      if (r && r.ok) { toast("Đã xoá sạch board", "ok"); showEspLog(card, r.log); await espScan(); }
      else { toast("Xoá thất bại", "bad"); showEspLog(card, (r && r.log) || ""); }
    } catch (e) { w.end(); toast("Lỗi: " + e, "bad"); }

  } else if (action === "restart" || action === "btoff") {
    const name = btn.dataset.name;
    if (!name) { toast("Board chưa có tên BLE", "warn"); return; }
    const restart = action === "restart";
    if (!(await confirmBox(restart
        ? `Khởi động lại board «${name}»?\n\nBluetooth rớt vài giây rồi iPhone đã ghép tự nối lại. Không làm được khi máy đang chạy.`
        : `Huỷ kết nối Bluetooth của board «${name}» với iPhone đang nối?\n\nBoard ngừng quảng bá 30 giây (iPhone không nối lại liền), sau đó iPhone đã ghép tự nối lại. Không làm được khi máy đang chạy.`))) return;
    if (!espStillThere(btn, card, name)) return;
    const w = espHold(card, restart ? "esp-restart" : "esp-btoff", restart ? "Đang khởi động lại board… (~10s)" : "Đang huỷ kết nối Bluetooth…");
    if (!w) return;
    try {
      const r = restart ? await API().board_restart(name) : await API().board_disconnect_bt(name, 30);
      if (w.gone(r)) return;
      w.end();
      if (r && r.ok) { toast(r.msg, "ok"); await espScan(); }
      else toast((r && r.error) || "Không làm được", "bad");
    } catch (e) { if (w.gone(e)) return; w.end(); toast("Lỗi: " + e, "bad"); }

  } else if (action === "chip") {
    const w = espHold(card, "esp-chip", "Đang đọc thông tin chip… (~5s)");
    if (!w) return;
    try {
      const r = await API().esp_chip(port);
      w.end();
      if (r && r.ok) { toast(`Chip: ${r.chip}`, "ok"); showEspLog(card, `Chip: ${r.chip}\nMAC: ${r.mac}`); }
      else { toast("Không đọc được chip", "bad"); }
    } catch (e) { w.end(); toast("Lỗi: " + e, "bad"); }
  }
}
