// main.js — KHỞI ĐỘNG giao diện. Phải nạp SAU CÙNG: mã chạy ngay lúc nạp tệp đặt cả ở đây, các tệp trước nó chỉ khai báo hàm / biến
// (riêng alerts.js tự gắn nút «Tải lại» của trang mình). Gồm: các hàm backend gọi vào để đẩy kết quả về trang (window.__espUpdate,
// __devBoard, __scanDone, __runLog), init() — gắn nút của mọi trang với hàm ở các tệp kia rồi tải dữ liệu lần đầu — và phần chờ cầu nối
// pywebview sẵn sàng (sự kiện 'pywebviewready' + hỏi lại mỗi 100 ms), báo lỗi khi khởi động hỏng.

/* =========================================================
   Streaming — backend đẩy kết quả từng board về qua các hàm này
   ========================================================= */
window.__espUpdate = function (res) {
  const i = ESP.findIndex(b => b.port === res.port);
  if (i >= 0) ESP[i] = res; else ESP.push(res);
  renderESP(); updateCounts(); updateEspSummary();
};
window.__devBoard = function (b) {
  if (!b || !b.name) return;
  const d = DEVICES.find(x => x.name === b.name);
  if (d) { d.board_online = true; d.port = b.port; d.ble = b.ble; }
  else DEVICES.push({ name: b.name, udid: null, label: b.name, board_online: true,
    port: b.port, ble: b.ble, configured: false, ios: null, model: null, device_name: null, ios_connected: false });
  renderDevices(); updateCounts();
};
window.__scanDone = function () {
  setScanning(false);
  renderESP(); updateEspSummary();
  loadMissingBoards();   // board đã biết mà lượt quét không thấy → vẫn hiện thẻ + tình trạng + việc nên làm
  loadDevices();   // chốt lại: board không thấy = offline, đồng thời làm mới iPhone
};
window.__runLog = showRunLog;

/* =========================================================
   INIT
   ========================================================= */
let _inited = false;
function init() {
  if (_inited) return;
  _inited = true;
  setConn(true, "Đã kết nối");

  // nav
  $$(".app-nav").forEach(b => b.onclick = () => showView(b.dataset.view));
  $$(".app-sub").forEach(b => b.onclick = () => showView(b.dataset.view));          // thẻ con của mục menu đang mở
  const aiRefresh = $("#btn-ai-refresh");
  if (aiRefresh) aiRefresh.onclick = () => loadAI();
  if (typeof loadAI === "function") loadAI().catch(() => {});   // nhãn trạng thái ở thẻ «Kết nối AI» đúng ngay từ đầu

  // theme toggle (light/dark) — persist + reload so Vuexy re-themes the menu
  const themeBtn = $("#btn-theme");
  if (themeBtn) {
    const cur = document.documentElement.getAttribute("data-bs-theme") || "dark";
    const ic = themeBtn.querySelector("i");
    if (ic) ic.className = "ti " + (cur === "dark" ? "tabler-sun" : "tabler-moon") + " icon-md";
    themeBtn.onclick = () => {
      const next = (document.documentElement.getAttribute("data-bs-theme") === "dark") ? "light" : "dark";
      try { localStorage.setItem("ipf-theme", next); } catch (e) {}
      location.reload();
    };
  }

  // nạp lại + tự động đọc lại (toàn app)
  const reloadBtn = $("#btn-reload-all");
  // (dùng reloadBtn, không dùng e.currentTarget trong setTimeout: lúc đó nó đã là null → nút kẹt vòng xoay mãi)
  if (reloadBtn) reloadBtn.onclick = () => { busy(reloadBtn, true); refreshCurrentView(true); setTimeout(() => busy(reloadBtn, false), 800); };
  // nút ☰: ẩn / hiện menu bên trái, nhớ lựa chọn
  const menuBtn = $("#btn-menu");
  if (menuBtn) {
    const sync = () => menuBtn.setAttribute("aria-expanded", String(!document.documentElement.classList.contains("ipf-menu-off")));
    sync();
    menuBtn.onclick = () => {
      const off = document.documentElement.classList.toggle("ipf-menu-off");
      try { localStorage.setItem("ipf-menu", off ? "off" : "on"); } catch (e) {}
      sync();
    };
  }
  const restartBtn = $("#btn-restart");
  if (restartBtn) restartBtn.onclick = async () => {
    if (!(await confirmBox("Khởi động lại app? Cửa sổ sẽ đóng rồi mở lại (vài giây)."))) return;
    toast("Đang khởi động lại app…", "");
    try { await API().restart_app(); } catch (e) {}
  };
  const autoSel = $("#auto-sel");
  if (autoSel) {
    let saved = 60; try { const v = localStorage.getItem("ipf-auto"); saved = (v === null) ? 60 : (parseInt(v) || 0); } catch (e) {}
    autoSel.value = String(saved);
    setAuto(saved);
    autoSel.onchange = () => setAuto(parseInt(autoSel.value) || 0);
  }

  // devices
  $("#btn-refresh-dev").onclick = (e) => espScan(e.currentTarget);  // quét lại board + BLE (streaming)
  $("#btn-rescan").onclick = (e) => espScan(e.currentTarget);       // quét streaming (song song)
  $$("#dev-tabs .seg-btn").forEach(b => b.onclick = () => setDevTab(b.dataset.dtab));
  const q = $("#dev-q");
  if (q) q.oninput = (e) => setSearch(e.target.value);
  const qc = $("#dev-q-clear");
  if (qc) qc.onclick = () => { if (q) q.value = ""; setSearch(""); if (q) q.focus(); };

  // overview
  $("#btn-ov-refresh").onclick = () => loadOverview(true);
  $("#ov-logclear").onclick = () => { $("#ov-log").textContent = ""; $("#ov-logcard").hidden = true; };

  // esp
  $("#btn-esp-scan").onclick = (e) => espScan(e.currentTarget);

  // readiness modal
  $("#ready-close").onclick = () => { $("#ready-modal").hidden = true; };
  $("#ready-recheck").onclick = () => checkReady();

  // probe (dò máy) modal
  const pc = $("#probe-close"); if (pc) pc.onclick = closeProbe;

  // nhóm & kịch bản — chọn nhóm / tạo / xoá / lưu; kịch bản — cách chạy, máy chạy
  $("#btn-group-new").onclick = newGroup;
  $("#btn-group-back").onclick = () => backToList();
  $("#btn-group-save").onclick = (e) => saveGroup(e.currentTarget);
  $("#btn-script-new").onclick = addScript;
  $("#btn-script-back").onclick = () => closeScript();
  $("#script-name").oninput = (e) => { const sc = currentScript(); if (sc) sc.name = e.target.value; updateDirty(); };
  $("#script-mode").onchange = (e) => {
    const sc = currentScript();
    if (!sc) return;
    setScriptMode(sc, e.target.value);
    $("#script-loops").value = sc.loops; $("#script-loops-wrap").hidden = sc.mode !== "loop";
    renderOrdersOpts(sc);
    if (sc.mode === "orders") { GW.ok === null ? loadGateway() : loadGwPool(); }
    bindSteps();
  };
  $("#script-loops").oninput = (e) => { const sc = currentScript(); if (sc) sc.loops = Math.max(0, Math.min(100000, parseInt(e.target.value) || 0)); updateDirty(); };
  // tuỳ chọn của kịch bản nhận đơn: ghi thẳng vào sc.orders (5–600 giây; ô trống / chữ lạ → mặc định); rời ô thì ô hiện đúng số sẽ lưu
  [["#orders-login-wait", "login_wait", 45], ["#orders-purchase-wait", "purchase_wait", 60]].forEach(([sel, key, def]) => {
    $(sel).oninput = (e) => { const sc = scriptOrders(); if (sc) sc.orders[key] = Math.max(5, Math.min(600, parseInt(e.target.value) || def)); updateDirty(); };
    $(sel).onchange = (e) => { const sc = scriptOrders(); if (sc) e.target.value = sc.orders[key]; };
  });
  $("#orders-kb").onchange = (e) => { const sc = scriptOrders(); if (sc) sc.orders.check_keyboard = e.target.checked; updateDirty(); };
  $("#btn-script-run").onclick = (e) => runScript(e.currentTarget);
  $("#btn-rule-add").onclick = addRule;
  $("#btn-script-stop").onclick = (e) => stopScript(e.currentTarget);
  $("#btn-group-del").onclick = delGroup;
  $("#btn-gw-settings").onclick = () => showView("gateway");        // cấu hình ở trang «Cài đặt → Web nạp» (như Telegram / AI)
  $("#btn-gwcfg-check").onclick = async (e) => { const w = holdWork("gateway", "", e.currentTarget); if (!w) return; try { await loadGateway(); } finally { w.end(); } };
  $("#btn-tg-settings").onclick = () => showView("alerts");          // cấu hình ở trang «Thông báo & AI»
  $("#btn-ai-screen").onclick = () => showView("alerts");
  const walRefresh = $("#btn-wal-refresh"); if (walRefresh) walRefresh.onclick = () => loadWallets();
  loadAiScreen();
  loadTelegram();
  alertsBadge();                                     // nhãn ở thẻ «Thông báo & AI» (mục Cài đặt): đã cài Telegram / AI chưa
  loadGateway();                                     // chấm màu ở thẻ «Web nạp» + nút ở trang nhóm đúng ngay từ đầu
  setInterval(() => {
    if (!tickFree("telegram_get", "ai_screen_get")) return;
    loadTelegram(); loadAiScreen(); alertsBadge();   // lần gửi Telegram gần nhất lỗi thì chấm đỏ
  }, 30000);
  $("#group-add-dev").onchange = (e) => { const v = e.target.value; if (v) { addMember(v); e.target.value = ""; } };

  // màn hình thử
  $("#flow-device").onchange = (e) => { SEL = e.target.value || null; paintProgress(); };     // máy đang chọn có tiến độ của kịch bản này → tô nó lên lộ trình
  $("#btn-shot").onclick = (e) => shot(e.currentTarget);
  $("#btn-ble").onclick = (e) => bleStatus(e.currentTarget);
  $$(".mon-tab").forEach(b => b.onclick = () => setMonTab(b.dataset.monTab));
  $("#btn-mon-refresh").onclick = () => { MON.sig = null; pollMonitor(); };   // nút «Tải lại» của trang: đọc lại việc đang chạy + lịch sử đang xem (không quét board)
  $("#mon-machine").onchange = (e) => pickMonMachine(e.target.value);
  $("#btn-mon-older").onclick = () => loadMonMachine(true);
  $("#screen").onclick = onScreenClick;
  $("#screen").onpointerdown = onScreenDown;
  $("#screen").onpointermove = onScreenMove;
  $("#screen").onpointerup = onScreenUp;
  $("#screen").onpointercancel = onScreenCancel;
  $("#pick-mode").onchange = (e) => setPickMode(e.target.checked);

  // trình dựng kịch bản
  $("#btn-step-add").onclick = () => openPalette({ list: FLOW.steps, at: null }, null);
  $$("#step-palette .pal-item").forEach(b => b.onclick = () => pickAction(b.dataset.add));
  $("#step-palette").onkeydown = (e) => { if (e.key === "Escape") { e.stopPropagation(); closePalette(); $("#btn-step-add").focus(); } };
  $("#btn-save").onclick = (e) => saveGroup(e.currentTarget);
  $("#btn-flow-test").onclick = (e) => testFlow(e.currentTarget);
  $("#btn-clear-log").onclick = (e) => { e.preventDefault(); $("#log").innerHTML = ""; $("#log-last").textContent = ""; };   // preventDefault: nút nằm trong tiêu đề khung gập

  // initial load
  setScanning(true);
  loadDevices();           // máy + iPhone (USB); __scanDone sẽ chốt lại. Gọi TRƯỚC khi mở trang đầu để trang đó không nạp chồng lần nữa
  showView("monitor");     // trang mặc định: «Theo dõi» — máy nào đang làm gì
  loadOverview();          // kiểm hệ thống ngay lúc mở app: thiếu thư viện thì mục «Cài đặt» hiện «thiếu N» (mở trang Hệ thống thì kiểm lại lần nữa cho mới)
  bootGroups();            // số nhóm ở thanh bên + mở đúng trang theo địa chỉ (#flows/<nhóm>)
  window.addEventListener("hashchange", routeFromHash);
  espScan();          // quét song song + streaming → badge + board hiện dần
  renderSteps();
}

/* =========================================================
   KHỞI ĐỘNG — chờ cầu nối, chạy init() đúng một lần, hỏng thì NÓI RA
   ========================================================= */
const BOOT = {
  pollMs: 100,                          // nhịp hỏi cầu nối đã sẵn sàng chưa (hỏi tới khi được)
  apiMs: 15000,                         // cầu nối chưa sẵn sàng sau chừng này → báo lỗi trên trang (vẫn chờ tiếp)
  groupsMs: 5000,                       // chờ một lần trả lời danh sách nhóm
  groupsRetryMs: [1000, 2000, 4000],    // nghỉ trước mỗi lần thử lại danh sách nhóm (số phần tử = số lần thử lại)
  emptyMs: 3000,                        // danh sách nhóm về RỖNG lúc mở app: hỏi lại một lần sau chừng này
  reloadMs: 5000,                       // chờ trả lời của «Tải lại GD»
};

// Bộ canh tệp nội tuyến ở đầu index.html (trang thử không có thì coi như đủ tệp): hold() = còn thiếu tệp, chưa được chạy init(); note = câu của nó cho dải lỗi
const ASSETS = window.__ipfAssets || { note: "", hold: () => false, fresh() {} };
let BOOT_MSG = "";
function bootError(msg) {               // dải báo lỗi ở đầu trang (không phải toast: toast bị thu gọn / bị cái mới đẩy ra được); "" = cất đi
  BOOT_MSG = msg;
  const el = $("#boot-error");
  if (!el) { if (msg) toast(msg, "bad", 0); return; }
  msg = [msg, ASSETS.note].filter(Boolean).join("\n");       // câu về tệp thiếu không bị việc khởi động xong / hỏng xoá mất
  if (el.textContent !== msg) el.textContent = msg;
  el.hidden = !msg;
  document.documentElement.classList.toggle("boot-bad", !!msg);      // khung hẹp vốn giấu chữ của nút «Tải lại GD» — lúc này phải hiện (style.css)
}
// Mô tả đủ để không nhầm với nút «Tải lại» / «Nạp lại» của các trang
const RELOAD_HOW = "bấm nút «Tải lại GD» ở thanh trên cùng (ngay cạnh nút «Dừng tất cả» — không phải nút «Tải lại» trong trang)";

// «Tải lại GD»: gắn NGAY lúc nạp trang, không chờ init() — đây là nút phải dùng được khi khởi động hỏng.
async function reloadUi() {
  ASSETS.fresh();                       // người dùng tự bấm: bộ canh tệp được tự chữa lại từ đầu
  // Ưu tiên nhờ backend điều hướng lại (giữ cầu nối pywebview API). location.reload() trên pywebview/macOS làm MẤT window.pywebview.api.
  try {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.reload_ui) {
      if (await inTime(window.pywebview.api.reload_ui(), BOOT.reloadMs) === NO_REPLY)
        toast("App không trả lời lệnh «Tải lại GD» — đóng app rồi mở lại (khi không còn đơn dở)", "bad", 0);
      return;
    }
  } catch (e) {}
  location.reload();   // fallback (trình duyệt thường)
}
{ const b = $("#btn-reload-ui"); if (b) b.onclick = reloadUi; }
// «Dừng tất cả» cũng gắn ngay lúc nạp trang (init() KHÔNG gắn nữa): nút an toàn, bấm lúc chưa nối được app hay init() hỏng đều phải có phản ứng (stopAll).
{ const b = $("#btn-stop-all"); if (b) b.onclick = (e) => stopAll(e.currentTarget); }

// Danh sách nhóm lúc mở app: số «Nhóm & Kịch bản» ở thanh bên + mở đúng trang theo địa chỉ. Bị từ chối / không trả lời → thử lại (giãn dần), hết lượt thì
// báo; về rỗng → hỏi lại một lần. Câu trả lời tới muộn vẫn dùng được nếu chưa có cái nào mới hơn (readGroups lo việc đó).
async function bootGroups() {
  const pause = (ms) => new Promise(r => setTimeout(r, ms));
  let landed = false, gaveUp = false;
  const view0 = VIEW_SEQ, hash0 = location.hash;
  // Mở trang theo địa chỉ CHỈ khi người dùng chưa tự đổi trang từ lúc mở app, danh sách về nhanh hay chậm cũng vậy — không kéo họ khỏi trang đang xem.
  const land = () => {
    if (landed) return;
    landed = true; updateCounts(); renderGroupCards();
    if (VIEW_SEQ === view0 && location.hash === hash0) routeFromHash();
  };
  for (let k = 0; !GROUPS_GOT; k++) {
    let why = "app chưa trả lời";
    const asked = readGroups();
    asked.then(() => { if (GROUPS.length || gaveUp) land(); }, () => {});
    try { if (await inTime(asked, BOOT.groupsMs) !== NO_REPLY) break; } catch (e) { why = String(e); }
    if (GROUPS_GOT) break;                                   // (một lần đọc khác vừa có kết quả)
    if (k >= BOOT.groupsRetryMs.length) {
      gaveUp = true;
      GROUPS_NOTE = toast(`Chưa tải được danh sách nhóm & kịch bản sau ${k + 1} lần hỏi — số «Nhóm & Kịch bản» ở thanh bên CHƯA đúng\n${why}\nMở trang «Nhóm & Kịch bản» để tải lại; không được thì bấm «Tải lại GD» hoặc đóng app mở lại`, "bad", 0);
      return;
    }
    await pause(BOOT.groupsRetryMs[k]);
  }
  if (!GROUPS.length) {                                      // rỗng ngay lần đầu: có thể app chưa đọc xong dữ liệu; thật sự chưa có nhóm thì hỏi lại vẫn rỗng
    await pause(BOOT.emptyMs);
    if (!GROUPS.length) {
      const again = readGroups();
      again.then(updateCounts, () => {});
      try { await inTime(again, BOOT.groupsMs); } catch (e) { /* giữ câu trả lời rỗng của lần đầu */ }
    }
  }
  land();
}

// Cầu nối sẵn sàng = CÁC HÀM đã có. pywebview dựng `window.pywebview.api = {}` RỖNG trước, một lúc sau (lần chạy script khác) mới nạp hàm rồi bắn
// «pywebviewready»: chạy init() ở giữa hai lúc đó là lỗi giữa chừng, nửa trang chết. Bản web (webdev.py) và trang thử (_mock.js) có hàm ngay từ đầu.
const apiReady = () => { const api = window.pywebview && window.pywebview.api; return !!api && typeof api.groups_list === "function"; };
let BOOTED = false;                     // đã gọi init() (đúng một lần, kể cả khi nó hỏng giữa chừng: chạy lại là gắn trùng)
function tryInit() {
  if (BOOTED || ASSETS.hold() || !apiReady()) return;
  BOOTED = ASSETS.started = true;       // từ đây bộ canh tệp không bao giờ tự tải lại trang
  clearInterval(BOOT_POLL);
  bootError("");
  try { init(); }
  catch (e) {
    BOOT_FAILED = true;
    setConn(false, "");                                      // (chữ do BOOT_FAILED quyết: «Khởi động lỗi», giữ tới khi tải lại)
    bootError(`Khởi động giao diện bị LỖI giữa chừng — một phần trang không dùng được: ${e}\nHãy ${RELOAD_HOW}; vẫn lỗi thì đóng app rồi mở lại (khi không còn đơn dở).`);
    throw e;                                                 // vẫn ra console như mọi lỗi
  }
}
const BOOT_AT = Date.now();
const BOOT_POLL = setInterval(() => {   // hỏi tới khi được: sự kiện có thể đã bắn trước khi tệp này nạp xong, hoặc không bao giờ bắn
  tryInit();
  if (BOOTED) return;
  if (ASSETS.hold()) { setConn(false, "Thiếu tệp giao diện"); return; }      // dải lỗi do bộ canh tệp viết
  if (Date.now() - BOOT_AT < BOOT.apiMs) return;
  setConn(false, "Chưa nối được app");
  bootError(`Giao diện CHƯA nối được với phần xử lý của app sau ${fmtSecs(Math.round(BOOT.apiMs / 1000))} — các nút chưa dùng được. Trang vẫn đang chờ, nối được là tự chạy.\nQuá lâu thì ${RELOAD_HOW}; vẫn không được thì đóng app rồi mở lại (khi không còn đơn dở).`);
}, BOOT.pollMs);
window.addEventListener("pywebviewready", tryInit);
ASSETS.busy = () => HELD > 0;            // còn lệnh chưa trả lời (vd «Dừng tất cả»): chưa được tự tải lại trang
ASSETS.changed = () => bootError(BOOT_MSG);
