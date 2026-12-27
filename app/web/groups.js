// groups.js — trang «Nhóm & Kịch bản»: danh sách nhóm, trang của một nhóm (máy trong nhóm + danh sách kịch bản), mở / đóng trình sửa kịch bản,
// «Chạy trên máy» + tiến độ từng bước của máy đang chạy, địa chỉ trang (#flows/<nhóm>/<kịch bản>), nạp một nhóm vào trình sửa, tạo / lưu / xoá nhóm.
// Bước của kịch bản: steps.js, stepedit.js, screen.js · phần riêng của kịch bản nhận đơn: orders.js · bộ nút chạy / dừng một máy: run.js.

/* =========================================================
   NHÓM — tải / chọn / lưu / xoá / chạy + thành viên + trạng thái
   ========================================================= */
// Đọc danh sách nhóm vào GROUPS — MỌI chỗ đọc đi qua đây: câu trả lời cũ hơn cái đã có (theo số lượt gửi) thì bỏ, không ghi đè kết quả mới hơn.
let GROUPS_SEQ = 0, GROUPS_GOT = 0;
let GROUPS_NOTE = null;                 // thông báo «chưa tải được danh sách nhóm» đang hiện (main.js bootGroups): đọc được rồi thì tự đóng
async function readGroups() {
  const seq = ++GROUPS_SEQ, g = await API().groups_list();
  if (g && !Array.isArray(g)) throw new Error("danh sách nhóm sai dạng");
  if (seq < GROUPS_GOT) return;
  GROUPS_GOT = seq;
  GROUPS = g || [];
  if (GROUPS_NOTE && GROUPS_NOTE._close) GROUPS_NOTE._close();
  GROUPS_NOTE = null;
}
async function loadGroups(selectId, force) {
  try { await readGroups(); }
  catch (e) { toast("Lỗi tải nhóm: " + e + " — giữ nguyên dữ liệu đang hiện", "bad"); return; }   // KHÔNG coi như «không còn nhóm nào»: đang sửa dở thì giữ nguyên
  $("#nav-flow-count").textContent = GROUPS.length;
  renderGroupCards();
  if (GROUP_PAGE !== "detail") return;
  const cur = selectId || (GROUP && GROUP.id);
  const g = GROUPS.find(x => x.id === cur);
  if (!g) { leaveGroup(); return; }                                  // nhóm đang mở đã bị xoá
  if (force || !GROUP || GROUP.id !== cur || !groupDirty()) selectGroup(cur);
  else { GROUP.devices = (g.devices || []).slice(); renderMembers(); renderGroupAddDev(); }   // đang sửa dở: giữ bản sửa, chỉ cập nhật danh sách máy
}

/* ---- tab Nhóm: trang 1 = danh sách nhóm (thẻ), trang 2 = quản lý kịch bản + máy của 1 nhóm ---- */
function groupScriptLabel(g) {
  const k = (g.scripts || []).length;
  return k ? `${k} kịch bản` : "chưa có kịch bản";
}
function renderGroupCards() {
  const box = $("#group-cards");
  if (!box) return;
  $("#group-empty").hidden = GROUPS.length > 0;
  box.innerHTML = GROUPS.map(g => {
    const devs = g.devices || [];
    const mineRun = (n) => { const st = RUN_STATUS[n]; return st && (!st.group_id || st.group_id === g.id) ? st : null; };   // máy đang chạy việc nhóm khác không tính cho nhóm này
    const run = devs.filter(n => { const st = mineRun(n); return st && st.running; }).length;
    const halted = devs.filter(n => { const st = mineRun(n); return st && !st.running && /^DỪNG/.test(st.status || ""); }).length;
    const state = run ? `<span class="pill ok">▶ ${run}/${devs.length} máy đang chạy</span>`
                : halted ? `<span class="pill bad">⚠ ${halted} máy dừng — cần xem</span>`
                : `<span class="pill mut">Nghỉ</span>`;
    const names = devs.slice(0, 4).map(n => { const d = DEVICES.find(x => x.name === n); return `<span class="group-dev">${esc(d ? (d.label || d.name) : n)}</span>`; }).join("")
                + (devs.length > 4 ? `<span class="group-dev">+${devs.length - 4}</span>` : "");
    return `<div class="card group-card" role="button" tabindex="0" data-gid="${esc(g.id)}">
      <div class="card-body">
        <div class="d-flex justify-content-between align-items-start gap-2 mb-2">
          <h5 class="mb-0 group-card-name">${esc(g.name)}</h5>${state}
        </div>
        <div class="group-meta"><span><i class="ti tabler-device-mobile me-1"></i>${devs.length} máy</span>
          <span><i class="ti tabler-list-details me-1"></i>${esc(groupScriptLabel(g))}</span></div>
        <div class="group-devs">${names || `<span class="text-muted small">Chưa có máy</span>`}</div>
      </div></div>`;
  }).join("");
  $$(".group-card", box).forEach(c => {
    c.onclick = () => openGroup(c.dataset.gid);
    c.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openGroup(c.dataset.gid); } };
  });
}
function setGroupPage(page) {
  GROUP_PAGE = page;
  $("#groups-page").hidden = page !== "list";
  $("#group-detail").hidden = page !== "detail";
}
function setHash(h) {
  if (location.hash === h) return;
  try { history.pushState(null, "", h); } catch (e) { try { location.hash = h; } catch (e2) {} }
}
function openGroup(id, push = true, sub = "") {
  if (!GROUPS.some(g => g.id === id)) { leaveGroup(push); return; }
  GROUP_SUB = "home"; EDIT_SID = null;
  selectGroup(id);
  setGroupPage("detail");
  if (sub && validSub(sub)) openScript(sub, push);
  else if (push) setHash("#flows/" + id);
  else fixHash();
}
function leaveGroup(push = true) {
  GROUP = null; GROUP_SUB = "home"; EDIT_SID = null;
  setGroupPage("list");
  if (push) setHash("#flows"); else fixHash();
  renderGroupCards();
}
// trạng thái có thể sửa của nhóm đang mở: tên nhóm + mọi kịch bản (bước, cách chạy, cấu hình nhận đơn). Máy trong nhóm lưu ngay khi thêm/bớt nên không tính.
function groupState() {
  if (!GROUP) return "";
  return JSON.stringify([$("#group-name").value.trim(), GROUP.scripts]);
}
function groupDirty() { return !!GROUP && GROUP_SNAP !== "" && groupState() !== GROUP_SNAP; }
// Câu hỏi «bỏ thay đổi chưa lưu» khi rời nhóm: mỗi lúc MỘT câu — nút «quay về danh sách» và bộ định tuyến (Back / Forward) dùng chung cờ này.
let LEAVE_ASKING = false;
async function askLeave(msg) {
  LEAVE_ASKING = true;
  try { return await confirmBox(msg); } finally { LEAVE_ASKING = false; }
}
// Đưa địa chỉ về đúng trang ĐANG hiện (địa chỉ đã bị đổi trong lúc hỏi / người dùng chọn ở lại).
function hashToPage() { setHash(GROUP && GROUP_PAGE === "detail" ? currentHash() : "#flows"); }
// Trang «Nhóm» có đang ở đúng nhóm `gid` không (kiểm lại sau một câu hỏi: trong lúc hộp mở, nhóm có thể đã đổi hoặc đã bị xoá).
function stillInGroup(gid) { return !!GROUP && GROUP.id === gid && GROUP_PAGE === "detail"; }
async function backToList() {
  if (LEAVE_ASKING || askPending()) return false;          // hộp khác đang mở: không xếp thêm câu hỏi (tới lượt nó thì có khi nhóm đã lưu / đã xoá)
  if (GROUP_PAGE === "detail" && groupDirty()) {
    const gid = GROUP.id;
    const yes = await askLeave("Nhóm này có thay đổi CHƯA LƯU (bấm «Lưu kịch bản» để giữ).\n\nBỏ thay đổi và quay về danh sách?");
    if (!yes || !stillInGroup(gid)) { hashToPage(); return false; }
  }
  leaveGroup();
  return true;
}
/* ---- kịch bản trong nhóm: danh sách (trang nhóm) + trình sửa ---- */
const newSid = () => Math.random().toString(36).slice(2, 8);
function currentScript() { return GROUP && GROUP.scripts ? (GROUP.scripts.find(x => x.id === EDIT_SID) || null) : null; }
function currentHash() { return "#flows/" + (GROUP ? GROUP.id : "") + (GROUP_SUB === "script" ? "/" + EDIT_SID : ""); }
let SCRIPT_SEL = {};                   // máy được tích «chạy trên máy» của kịch bản đang mở (giữ qua các lần vẽ lại / lưu)
let SCRIPT_SEL_FOR = "";               // lựa chọn trên thuộc kịch bản nào ("<nhóm>/<kịch bản>")
function setGroupSub(sub) {
  GROUP_SUB = sub;
  $("#group-home").hidden = sub !== "home";
  $("#script-editor").hidden = sub !== "script";
  $("#group-config").hidden = sub === "script";          // đang sửa kịch bản: ẩn khung cấu hình nhóm cho gọn
  $("#group-head").hidden = sub === "script";            // …và hàng đầu trang của nhóm: trình sửa có hàng riêng «‹ nhóm / tên kịch bản … Lưu»
  closePalette();
  $("#log-box").open = sub !== "script";                 // trang nhóm: nhật ký mở sẵn (đang theo dõi máy chạy); trình sửa: gập, dòng mới nhất ở tiêu đề
  if (sub === "script") {
    $("#ed-group-name").textContent = GROUP.name || "Nhóm";
    const sc = currentScript();
    $("#script-name").value = sc ? sc.name : "";
    $("#script-run-card").hidden = !sc;
    if (sc) {
      $("#script-mode").value = sc.mode; $("#script-loops").value = sc.loops;
      $("#script-loops-wrap").hidden = sc.mode !== "loop";
      renderOrdersOpts(sc);
      renderRules();
      const key = GROUP.id + "/" + sc.id;
      if (SCRIPT_SEL_FOR !== key) { SCRIPT_SEL = {}; SCRIPT_SEL_FOR = key; }     // kịch bản khác → mặc định tích hết; cùng kịch bản → giữ lựa chọn của người dùng
      renderScriptMachines();
      if (sc.mode === "orders") { GW.ok === null ? loadGateway() : loadGwPool(); }   // kịch bản nhận đơn: cần danh sách pool + cấu hình pool đang chọn
    }
    bindSteps();
  }
  updateDirty();
}
// «Luật luôn bật» của kịch bản đang sửa (xem store.norm_rules): thấy chữ → bấm nút [→ chờ nút → bấm]; bộ chạy dùng khi một bước không làm
// được. Ô nhập ghi thẳng vào sc.rules (lưu cùng kịch bản); vẽ KHÔNG thêm khoá rỗng vào kịch bản (không làm «có thay đổi chưa lưu» giả).
function ruleExtra(r) {                  // tuỳ chọn của luật không có ô sửa riêng (lướt trong hộp / tích ô / chỉ trước khi mua) — hiện để biết; sửa luật vẫn giữ
  const out = [];
  if (["up", "down", "left", "right"].includes(r && r.scroll)) out.push(`lướt ${({ up: "lên", down: "xuống", left: "sang trái", right: "sang phải" })[r.scroll]} trong hộp tìm nút`);
  if (r && typeof r.check === "string" && r.check.trim()) out.push(`tích ô «${r.check.trim()}» trước`);
  if (r && r.before_buy === true) out.push("chạy cả ngay trước lần mua đầu tiên");
  if (r && r.in_nav === true) out.push("chỉ ở chặng «Vào danh sách gói» của đơn, xét trước mỗi bước");
  return out.join(" · ");
}
function renderRules() {
  const box = $("#script-rules"), list = $("#rules-list");
  const sc = currentScript();
  if (!box || !list) return;
  box.hidden = !sc;
  if (!sc) return;
  const rules = Array.isArray(sc.rules) ? sc.rules : [];
  const cnt = $("#rules-count"); if (cnt) cnt.textContent = rules.length ? `· ${rules.length} luật` : "· chưa có";
  list.innerHTML = rules.map((r, i) => `
    <div class="rule-row" data-ri="${i}">
      <label>Thấy chữ<input class="form-control form-control-sm" data-rk="text" value="${esc(r.text || "")}" placeholder="vd Update Available"></label>
      <label>Bấm nút<input class="form-control form-control-sm" data-rk="tap" value="${esc(r.tap || "")}" placeholder="trống = bấm chính chữ đó"></label>
      <label>Rồi chờ nút<input class="form-control form-control-sm" data-rk="then" value="${esc(r.then || "")}" placeholder="tuỳ chọn, vd Mở"></label>
      <label class="rule-wait"${r.then ? "" : " hidden"}>tối đa (giây)<input class="form-control form-control-sm" type="number" min="5" max="1800" data-rk="then_max" value="${esc(r.then_max || 600)}"></label>${ruleExtra(r) ? `<span class="text-muted small">${esc(ruleExtra(r))}</span>` : ""}
      <button type="button" class="btn btn-sm btn-label-secondary" data-rdel="${i}" title="Xoá luật" aria-label="Xoá luật ${i + 1}">✕</button>
    </div>`).join("");
  list.oninput = (e) => {
    const t = e.target, row = t && t.closest ? t.closest("[data-ri]") : null;
    const r = row ? rules[+row.dataset.ri] : null;
    if (!r || !t.dataset || !t.dataset.rk) return;
    if (t.dataset.rk === "then_max") { const n = parseInt(t.value); r.then_max = Math.max(5, Math.min(1800, Number.isFinite(n) ? n : 600)); }
    else r[t.dataset.rk] = t.value;
    if (t.dataset.rk === "then") { const w = row.querySelector && row.querySelector(".rule-wait"); if (w) w.hidden = !t.value.trim(); }
    updateDirty();
  };
  list.onchange = (e) => {                          // rời ô «tối đa» thì ô hiện đúng số sẽ lưu (5–1800)
    const t = e.target, row = t && t.closest ? t.closest("[data-ri]") : null;
    const r = row ? rules[+row.dataset.ri] : null;
    if (r && t.dataset && t.dataset.rk === "then_max") t.value = r.then_max;
  };
  list.onclick = (e) => {
    const b = e.target && e.target.closest ? e.target.closest("[data-rdel]") : null;
    if (!b) return;
    rules.splice(+b.dataset.rdel, 1);
    if (!rules.length) delete sc.rules;
    renderRules(); updateDirty();
  };
}
function addRule() {
  const sc = currentScript();
  if (!sc) return;
  (sc.rules = Array.isArray(sc.rules) ? sc.rules : []).push({ text: "", tap: "" });
  const box = $("#script-rules"); if (box) box.open = true;
  renderRules(); updateDirty();
}
// «Chạy trên máy»: mỗi máy của nhóm một ô tích; máy đang chạy việc gì thì ghi rõ «nhóm · kịch bản» và không tích được
function renderScriptMachines() {
  const box = $("#script-machines");
  const sc = currentScript();
  if (!box || !GROUP || !sc || GROUP_SUB !== "script") return;
  if (!GROUP.devices.length) { box.innerHTML = `<div class="text-muted small">Nhóm chưa có máy — thêm máy ở trang nhóm.</div>`; return; }
  box.innerHTML = GROUP.devices.map(n => {
    const d = DEVICES.find(x => x.name === n);
    const st = RUN_STATUS[n];
    const running = !!(st && st.running);
    const held = isHeld(st);
    const parked = !!(st && st.parked);
    const busy = running || held || parked;              // máy đang dừng để xử lý tay cũng không tích được — bấm Tiếp tục trên máy đó trước
    const mine = running && st.group_id === GROUP.id && st.script_id === sc.id;
    const note = running ? (mine ? `<span class="pill ok">▶ đang chạy kịch bản này</span>` : `<span class="pill warn">đang chạy ${esc(whatRuns(st))}</span>`) : "";
    // Máy đang DỪNG CHỜ KIỂM TRA sau một đơn của CHÍNH kịch bản nhận đơn này: «Chạy lại» được (máy tự kiểm game đã sạch rồi mới nhận đơn tiếp);
    // máy giữ vì việc khác thì chỉ có «Đã kiểm tra xong».
    const again = canRerunHeld(st, GROUP, sc);
    return `<div class="script-machine-row"><label class="script-machine ${busy ? "busy" : ""}"><input type="checkbox" data-m="${esc(n)}" ${busy ? "disabled" : (SCRIPT_SEL[n] !== false ? "checked" : "")}> ${esc(d ? (d.label || d.name) : n)} ${note}</label>
      <span class="script-machine-acts">${again ? `<button class="btn btn-sm btn-success" data-mrerun="${esc(n)}" title="Chạy lại CHÍNH kịch bản này trên máy đang dừng chờ kiểm tra: gỡ trạng thái đó rồi nhận đơn tiếp (kịch bản có bước đăng xuất thì máy tự đăng xuất + kiểm game sạch trước)">Chạy lại</button>` : ""}${runControlsHtml(n, st)}</span></div>`;
  }).join("");
  $$("input[data-m]", box).forEach(cb => cb.onchange = () => { SCRIPT_SEL[cb.dataset.m] = cb.checked; });
  $$("[data-mrerun]", box).forEach(b => b.onclick = () => rerunHeld(b.dataset.mrerun, sc.id));
  bindRunControls(box);
}
// Kịch bản `sid` của nhóm `gid` có còn đang mở và GIỐNG HỆT bản `was` (JSON lúc hỏi) không. So nội dung chứ không so đối tượng: nhóm được nạp lại
// (loadGroups, applyAdopted) là một bản sao mới của cùng kịch bản đó.
function scriptUnchanged(gid, sid, was) {
  const sc = stillInGroup(gid) ? currentScript() : null;
  return !!sc && sc.id === sid && JSON.stringify(sc) === was;
}
// «Chạy lại» máy đang dừng chờ kiểm tra: gỡ trạng thái giữ + nhận ĐƠN THẬT tiếp → sau câu hỏi, máy phải vẫn giữ vì ĐÚNG lý do đã nêu.
async function rerunHeld(n, sid) {
  const sc = currentScript();
  if (!GROUP || !sc || sc.id !== sid) return;
  const gid = GROUP.id, was = JSON.stringify(sc), hold = (RUN_STATUS[n] || {}).hold;
  const unsure = !!(RUN_STATUS[n] || {}).unsure;
  if (!(await confirmBox(unsure ? `Chạy kịch bản nhận đơn «${sc.name}» trên máy ${n} để hỏi web nạp?\n\n${hold}\n\nMáy HỎI WEB NẠP trước khi chạm iPhone. Đơn cũ còn treo: máy quay lại chờ lệnh; đơn cũ đang dở: chuyển đối soát, không chạy lại. Không còn đơn cũ nào: máy đăng xuất tài khoản có thể còn trong game rồi nhận ĐƠN THẬT tiếp theo của khách.`
    : `Chạy lại kịch bản «${sc.name}» trên máy ${n}?\n\nMáy đang DỪNG CHỜ KIỂM TRA: ${hold || "(không rõ lý do)"}\n\nChạy lại là gỡ trạng thái đó và máy nhận ĐƠN THẬT tiếp theo của khách.\nKịch bản có bước đăng xuất: máy tự đăng xuất + kiểm game sạch trước. Kịch bản đổi tài khoản ở bước Đăng nhập (eFootball): nhận đơn ngay, đơn sau tự sang tài khoản của khách mới.`))) return;
  if (!scriptUnchanged(gid, sid, was)) { toast(`Nhóm / kịch bản «${sc.name}» đã đổi trong lúc hỏi — CHƯA chạy máy ${n}. Mở lại kịch bản rồi bấm lại`, "warn", 10000); return; }
  const now = RUN_STATUS[n];
  if (!canRerunHeld(now, GROUP, currentScript()) || now.hold !== hold) { toast(`Trạng thái chờ kiểm tra của máy ${n} đã đổi trong lúc hỏi — CHƯA chạy lại. Xem lại máy rồi bấm lại`, "warn", 10000); return; }
  await runMachine(n, sid);
}
// Các máy sẽ chạy khi bấm «Chạy»: được tích, đang rảnh, không bị giữ
function scriptRunNames() {
  return GROUP.devices.filter(n => SCRIPT_SEL[n] !== false && !(RUN_STATUS[n] && (RUN_STATUS[n].running || RUN_STATUS[n].parked)) && !isHeld(RUN_STATUS[n]));
}
// Kết quả của group_run: máy nào đã chạy, máy nào bị bỏ qua và vì sao — nhật ký + toast. `pre` = lời dẫn khi trả lời tới MUỘN (toast khi đó nêu đủ tên máy).
function runReport(r, what, pre = "") {
  if (!r || !r.ok) { const why = pre + ((r && r.error) || "Lỗi không rõ"); if (pre) log("✗ " + why, "bad"); toast(why, "bad"); return; }
  const on = r.started || [], busyN = Object.keys(r.busy || {}), heldN = Object.keys(r.held || {}), skip = busyN.length + heldN.length;
  log(`▶ ${pre}Chạy «${what}: ${on.join(", ") || "(không máy nào)"}`);
  const why = [];
  if (busyN.length) why.push(`Bỏ qua máy đang bận: ${busyN.map(n => `${n} (${r.busy[n]})`).join(", ")}`);
  if (heldN.length) why.push(`Bỏ qua máy đang DỪNG CHỜ KIỂM TRA: ${heldN.map(n => `${n} (${r.held[n]})`).join(", ")}`);
  why.forEach(x => log("⚠ " + x, "bad"));
  if (pre) toast([`${pre}đã chạy trên ${on.length} máy${on.length ? " (" + on.join(", ") + ")" : ""}`].concat(why).join("\n"), skip || !on.length ? "warn" : "ok", 30000);
  else if (skip) toast(`Bỏ qua ${skip} máy (đang bận / đang chờ kiểm tra)`, "warn");
  else toast(`Đã chạy trên ${on.length} máy`, "ok");
}
async function runScript(btn) {
  const sc = currentScript();
  if (!GROUP || !sc) return;
  const gid = GROUP.id, gname = GROUP.name, names = scriptRunNames();
  if (!GROUP.devices.length) { toast("Nhóm chưa có máy nào", "warn"); return; }
  if (!names.length) { toast("Chưa chọn máy rảnh nào để chạy", "warn"); return; }
  const orders = sc.mode === "orders";
  if (!orders && !sc.steps.length) { toast("Kịch bản chưa có bước nào", "warn"); return; }
  if (orders) {
    const was = JSON.stringify(sc);
    if (!(await confirmBox(`${names.length} máy đã chọn sẽ bắt đầu NHẬN ĐƠN THẬT của khách từ pool «${(sc.orders && sc.orders.pool) || "chưa chọn"}» và chạy kịch bản này cho từng đơn.\n\nBắt đầu nhận đơn?`))) return;
    if (!scriptUnchanged(gid, sc.id, was)) { toast(`Nhóm / kịch bản «${sc.name}» đã đổi trong lúc hỏi — CHƯA chạy máy nào. Mở lại kịch bản, xem lại rồi bấm lại`, "warn", 10000); return; }
    if (scriptRunNames().join("\n") !== names.join("\n")) { toast("Danh sách máy rảnh đã đổi trong lúc hỏi — CHƯA chạy máy nào. Xem lại các máy rồi bấm lại", "warn", 10000); return; }
  }
  if (!(await saveToRun(btn))) return;                   // chạy đúng bản đang hiện trên màn hình
  const w =holdWork("run", `${gname} · ${sc.name}`, btn, { key: "run:" + gid + "/" + sc.id });
  if (!w) return;
  try {
    const r = await API().group_run(gid, names, sc.id);
    const what = `${gname} · ${sc.name}» (${runLabel(sc)})`;
    // muộn: báo đủ như thường; bước đời cũ vừa chép (r.copied) thì ĐỌC LẠI nhóm chứ không dùng bản kèm theo câu trả lời cũ
    if (w.gone(r, (pre) => { runReport(r, what, pre); if (r && r.copied) loadGroups(); })) { pollStatus(); return; }
    applyAdopted(r);                                    // backend vừa chép bước đời cũ từ web nạp ngay trước khi chạy (kể cả khi sau đó không chạy được) → trình sửa nạp lại bản đó
    runReport(r, what);
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  w.end();
  pollStatus();
}
async function stopScript(btn) {
  const sc = currentScript();
  if (!GROUP || !sc) return;
  const gid = GROUP.id, what = `${GROUP.name} · ${sc.name}`, w = holdWork("stop", what, btn, { key: "stop:" + gid + "/" + sc.id });
  if (!w) return;
  try {
    const r = await API().group_stop(gid, false, sc.id); // chỉ dừng máy đang chạy ĐÚNG kịch bản này của nhóm này
    const said = (pre = "") => {
      if (r && r.ok === false) { toast(pre + (r.error || "Không dừng được"), "bad"); return; }
      log(`■ ${pre}Dừng «${what}»`);
      toast(pre + (pre ? "đã yêu cầu dừng kịch bản này" : "Đã yêu cầu dừng kịch bản này"), "", pre ? 15000 : undefined);
    };
    if (w.gone(r, said)) { pollStatus(); return; }
    said();
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  w.end();
  pollStatus();
}

/* ---- TIẾN ĐỘ của máy chạy kịch bản (1 lần / lặp): máy đang ở bước nào, dừng ở bước nào, «Chạy tiếp từ bước N» ----
   Backend giữ tiến độ lượt chạy gần nhất của mỗi máy (run_status → prog: {n, types, iter, at, done, skip, bad, msg, next}).
   Kịch bản nhận đơn không có (không nhảy vào giữa đơn của khách) — theo dõi đơn ở trang «Theo dõi». */
function progScript() {                // kịch bản đang mở trong trình sửa nếu nó chạy 1 lần / lặp, không thì null
  const sc = (GROUP && GROUP_SUB === "script") ? currentScript() : null;
  return sc && sc.mode !== "orders" ? sc : null;
}
function progOf(n, sc) {               // trạng thái chạy của máy n nếu lượt gần nhất của nó là kịch bản sc (có tiến độ), không thì null
  const st = RUN_STATUS[n];
  return st && st.prog && GROUP && st.group_id === GROUP.id && st.script_id === sc.id ? st : null;
}
// «Dấu» của danh sách bước — tính ĐÚNG như runner.steps_sig (loại + chữ / phím / app, FNV-1a 32 bit trên đơn vị UTF-16)
function stepsSig(steps) {
  const s = steps.map(x => `${x.type}\x1f${x.text || x.name || x.app || x.keys || ""}`).join("\n");
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 0x01000193) >>> 0;
  return h.toString(16).padStart(8, "0");
}
function progStepName(sc, i) {
  const s = sc.steps[i];
  return s ? `${STEP_LABEL[s.type] || s.type} ${stepText(s)}`.trim() : "";
}
function progRowHtml(n, sc, watched) {
  const st = RUN_STATUS[n], p = st.prog;
  const same = p.types === stepsSig(sc.steps) && p.n === sc.steps.length;   // kịch bản chưa bị sửa khác đi kể từ lượt chạy đó
  const N = p.n || 0;                                                  // số bước của LƯỢT CHẠY đó (kịch bản đã sửa thì có thể khác bây giờ)
  const done = (p.done || []).length, loop = st.mode === "loop" ? ` · vòng ${p.iter || 1}` : "";
  const name = `<button class="run-prog-name" data-prog-watch="${esc(n)}" title="Tô tiến độ của máy này lên các bước">${esc(monName(n))}</button>`;
  const go = (i, label) => `<button class="run-prog-step" data-prog-goto="${i}" title="Xem bước ${i + 1}">${label}</button>`;
  const bar = `<span class="run-bar" aria-hidden="true"><i style="width:${N ? Math.round(100 * Math.min(done, N) / N) : 0}%"></i></span>`;
  const idle = !st.running && !st.parked && !isHeld(st);
  let state = "", acts = "", cls = "";
  if (st.running) {
    cls = st.paused ? "warn" : "on";
    const at = p.at != null ? p.at : (st.paused && (p.next || 0) < N ? (p.next || 0) : null);   // tạm dừng GIỮA hai bước: chờ trước bước kế
    state = at != null ? `${st.paused ? (p.at != null ? "tạm dừng ở" : "tạm dừng trước") : "đang làm"} ${go(at, "bước " + (at + 1) + "/" + N)}${same ? ` <span class="run-prog-what">${esc(progStepName(sc, at))}</span>` : ""}`
                       : `đang chạy · xong ${done}/${N} bước`;
    state += loop;
  } else if (p.bad != null) {
    cls = "bad";
    state = `dừng ở ${go(p.bad, "bước " + (p.bad + 1) + "/" + N)}${p.msg ? ` <span class="run-prog-why">${esc(p.msg)}</span>` : ""}`;
    if (idle && same) acts = `<button class="btn btn-sm btn-success" data-prog-from="${esc(n)}" data-i="${p.bad}" title="Chạy lại bước lỗi rồi đi tiếp — màn hình máy phải đang ở đúng chỗ của bước này">Chạy tiếp từ bước ${p.bad + 1}</button>`
      + (p.bad + 1 < N ? `<button class="btn btn-sm btn-label-secondary" data-prog-from="${esc(n)}" data-i="${p.bad + 1}" title="Bạn đã làm tay bước ${p.bad + 1} trên máy: bỏ qua nó, chạy từ bước sau">Bỏ qua, chạy từ bước ${p.bad + 2}</button>` : "")
      + `<button class="btn btn-sm btn-label-secondary" data-prog-from="${esc(n)}" data-i="0">Chạy lại từ đầu</button>`;
  } else if ((p.next || 0) < N) {
    cls = "mut";
    state = `đã dừng trước ${go(p.next || 0, "bước " + ((p.next || 0) + 1) + "/" + N)} · xong ${done} bước`;
    if (idle && same) acts = `<button class="btn btn-sm btn-success" data-prog-from="${esc(n)}" data-i="${p.next || 0}">Chạy tiếp từ bước ${(p.next || 0) + 1}</button>`;
  } else {
    cls = "ok";
    state = `chạy xong ${N}/${N} bước${(p.skip || []).length ? ` (${p.skip.length} bước «bỏ qua nếu lỗi» bị trượt)` : ""}`;
  }
  if (!same) state += ` <span class="run-prog-why">— kịch bản đã sửa sau lượt chạy này, số bước có thể lệch (dùng nút «Chạy từ bước này» ở từng bước)</span>`;
  else if (!idle && !st.running) state += ` <span class="run-prog-why">— máy đang dừng / chờ kiểm tra, xử lý ở dải máy phía trên</span>`;
  return `<div class="run-prog-row ${cls}${watched ? " watched" : ""}" data-row="${esc(n)}"><div class="run-prog-main">${name}<span class="run-prog-state">${state}</span>${bar}</div>${acts ? `<div class="run-prog-acts">${acts}</div>` : ""}</div>`;
}
// Gọi sau mỗi lần vẽ lộ trình và mỗi nhịp hỏi trạng thái: chỉ đổi lớp CSS của các trạm (không vẽ lại lộ trình → không mất chỗ đang sửa).
function paintProgress() {
  const box = $("#run-prog"), ol = $("#steps");
  if (!box || !ol) return;
  const sc = GROUP_PAGE === "detail" ? progScript() : null;
  const names = sc ? GROUP.devices.filter(n => progOf(n, sc)) : [];
  const watch = names.includes(SEL) ? SEL : (names.find(n => RUN_STATUS[n].running) || names[0] || null);   // máy được tô lên lộ trình
  const st = watch ? RUN_STATUS[watch] : null, p = st ? st.prog : null;
  const same = !!(p && sc && p.types === stepsSig(sc.steps) && p.n === sc.steps.length);
  $$("li[data-si]", ol).forEach(li => {
    const at = p && p.at != null ? p.at : (st && st.paused ? p.next : null);       // tạm dừng giữa hai bước → tô bước sắp làm
    const i = Number(li.dataset.si), now = same && st.running && at === i;
    li.classList.toggle("run-now", now);
    li.classList.toggle("run-paused", now && !!st.paused);
    li.classList.toggle("run-bad", same && !now && p.bad === i);
    li.classList.toggle("run-done", same && !now && (p.done || []).includes(i));
    li.classList.toggle("run-skip", same && !now && (p.skip || []).includes(i));
  });
  box.hidden = !names.length;
  // vẽ lại TỪNG DÒNG khi chính dòng đó đổi: máy A đang chạy (đổi mỗi nhịp) không làm mất nút «Chạy tiếp» đang rê chuột của máy B
  const rows = new Map([...box.children].map(el => [el.dataset.row, el]));
  let prev = null;
  names.forEach(n => {
    const html = progRowHtml(n, sc, n === watch && names.length > 1);
    let el = rows.get(n);
    rows.delete(n);
    if (!el || el.dataset.sig !== html) {
      const t = document.createElement("div"); t.innerHTML = html;
      const fresh = t.firstElementChild; fresh.dataset.sig = html;
      bindProgRow(fresh, ol);
      if (el) el.replaceWith(fresh);
      el = fresh;
    }
    const want = prev ? prev.nextElementSibling : box.firstElementChild;
    if (want !== el) box.insertBefore(el, want);
    prev = el;
  });
  rows.forEach(el => box.removeChild(el));               // máy không còn tiến độ của kịch bản này
}
function bindProgRow(row, ol) {
  $$("[data-prog-from]", row).forEach(b => b.onclick = () => runFrom(b.dataset.progFrom, Number(b.dataset.i)));
  $$("[data-prog-goto]", row).forEach(b => b.onclick = () => { const li = $(`li[data-si="${b.dataset.progGoto}"]`, ol); if (li) li.scrollIntoView({ block: "center", behavior: "smooth" }); });
  $$("[data-prog-watch]", row).forEach(b => b.onclick = () => {
    const n = b.dataset.progWatch, sel = $("#flow-device");
    if (sel && [...sel.options].some(o => o.value === n)) { sel.value = n; SEL = n; paintProgress(); }
    else toast(`Máy ${monName(n)} không có trong danh sách máy ở khung màn hình (chưa thấy board) — không tô lên các bước được`, "warn");
  });
}
// Chạy kịch bản đang mở trên máy `name`, BẮT ĐẦU từ bước thứ i (0 = bước 1) — sau khi máy dừng vì lỗi, xử lý tay xong thì chạy tiếp.
// (Kiểm máy rảnh hai lần: trước câu hỏi, và sau khi đồng ý — trong lúc hộp hỏi mở, máy có thể vừa chạy việc khác.)
async function runFrom(name, i) {
  const sc = progScript();
  if (!GROUP || !sc || !(i >= 0 && i < sc.steps.length)) return;
  const free = () => {
    const st = RUN_STATUS[name];
    if (st && (st.running || st.parked)) { toast(`Máy ${monName(name)} đang ${st.running ? "chạy" : "dừng để xử lý tay"} — dừng / bấm Tiếp tục trên máy đó trước`, "warn"); return false; }
    if (isHeld(st)) { toast(`Máy ${monName(name)} đang dừng chờ kiểm tra — xác nhận «Đã kiểm tra xong» trước`, "warn"); return false; }
    return true;
  };
  if (!free()) return;
  const gid = GROUP.id, gname = GROUP.name, was = JSON.stringify(sc), N = sc.steps.length;
  if (!(await confirmBox(i ? `Chạy kịch bản «${sc.name}» trên máy ${monName(name)} từ bước ${i + 1}/${N}?\n\nBước ${i + 1}: ${progStepName(sc, i)}\n\nBỏ qua ${i} bước đầu — màn hình máy phải đang ở đúng chỗ của bước ${i + 1}.${sc.mode === "loop" ? `\nCác vòng sau chạy lại từ bước 1; số vòng đếm lại từ đầu${Number(sc.loops) > 0 ? ` (${Number(sc.loops)} vòng)` : ""}.` : ""}`
                    : `Chạy lại kịch bản «${sc.name}» trên máy ${monName(name)} từ bước 1?`))) return;
  if (!scriptUnchanged(gid, sc.id, was)) { toast(`Nhóm / kịch bản «${sc.name}» đã đổi trong lúc hỏi — CHƯA chạy máy ${monName(name)}. Xem lại các bước rồi bấm lại`, "warn", 10000); return; }
  if (!free()) return;
  if (!(await saveToRun())) return;
  try {
    const r = await API().machine_run(gid, name, sc.id, i);
    if (r && r.ok) { log(`▶ Chạy «${gname} · ${sc.name}» trên ${name} từ bước ${i + 1}/${N}`); toast(`Máy ${monName(name)} chạy từ bước ${i + 1}`, "ok"); }
    else toast((r && r.error) || "Lỗi không rõ", "bad");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}
// id kịch bản có thật trong nhóm đang mở không
function validSub(sub) {
  return !!(GROUP && sub && GROUP.scripts.some(x => x.id === sub));
}
// địa chỉ trên thanh trình duyệt sai (nhóm / kịch bản không có) → sửa lại cho khớp trang đang hiện, không thêm vào lịch sử
function fixHash() {
  const h = GROUP && GROUP_PAGE === "detail" ? currentHash() : "#flows";
  if (location.hash !== h) { try { history.replaceState(null, "", h); } catch (e) {} }
}
function openScript(id, push = true) {
  if (!validSub(id)) { fixHash(); return; }
  EDIT_SID = id;
  setGroupSub("script");
  if (push) setHash(currentHash());
}
function closeScript(push = true) {
  EDIT_SID = null;
  setGroupSub("home");
  renderScripts(); renderMembers();                      // vẽ lại ngay (trạng thái chạy có thể đã đổi lúc đang sửa)
  if (push) setHash("#flows/" + GROUP.id);
}
function renderScripts() {
  const box = $("#script-list");
  if (!box || !GROUP) return;
  const n = GROUP.scripts.length;
  $("#script-count").textContent = n ? `(${n})` : "";
  $("#script-hint").textContent = "Bấm vào một kịch bản để sửa các bước, chọn cách chạy và máy chạy.";
  box.innerHTML = n ? GROUP.scripts.map(sc => {
    const on = Object.keys(RUN_STATUS).filter(m => { const st = RUN_STATUS[m]; return st && st.running && st.group_id === GROUP.id && st.script_id === sc.id; }).length;
    return `<div class="mem-row script-row" role="button" tabindex="0" data-sopen="${esc(sc.id)}">
      <div class="mem-info"><div class="mem-name">${esc(sc.name)} ${on ? `<span class="pill ok">▶ đang chạy trên ${on} máy</span>` : ""}</div>
        <div class="mem-sub">${scriptStepCount(sc) ? scriptStepCount(sc) + " bước" : "chưa có bước"} · ${esc(runLabel(sc))}</div></div>
      <div class="mem-act">
        <button class="btn btn-sm btn-label-secondary" data-sopen="${esc(sc.id)}">Sửa</button>
        <button class="btn btn-sm btn-label-secondary" data-sdel="${esc(sc.id)}" title="Xoá kịch bản">✕</button>
      </div></div>`;
  }).join("") : `<div class="text-muted small py-2">Chưa có kịch bản. Bấm <b>«Thêm kịch bản»</b> để bắt đầu.</div>`;
  const stop = (e) => e.stopPropagation();
  $$("[data-sopen]", box).forEach(b => b.onclick = (e) => { e.stopPropagation(); openScript(b.dataset.sopen); });
  $$(".script-row", box).forEach(r => r.onkeydown = (e) => { if (e.target === r && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openScript(r.dataset.sopen); } });
  $$("[data-sdel]", box).forEach(b => b.onclick = (e) => { stop(e); delScript(b.dataset.sdel); });
}
async function addScript() {
  if (!GROUP) return;
  const name = await askOne("Thêm kịch bản", "Tên kịch bản", "", "VD: Đăng nhập + mua gói");
  if (name == null) return;
  const sc = { id: newSid(), name: name.trim() || "Kịch bản " + (GROUP.scripts.length + 1), steps: [], mode: "once", loops: 1 };
  const gid = GROUP.id, scripts = GROUP.scripts;
  scripts.push(sc);
  const s = await saveGroupSilent();                         // lưu ngay: nhóm có kịch bản rồi mới sửa / chạy được
  if (s.blocked) { scripts.splice(scripts.indexOf(sc), 1); return; }            // lần lưu trước chưa xong (đã báo): chưa thêm gì
  if (!s.saved) { toast("Lỗi lưu nhóm", "bad"); return; }
  toast("Đã thêm kịch bản: " + sc.name, "ok");
  if (!stillInGroup(gid)) return;                            // đã sang trang khác trong lúc chờ lưu
  await loadGroups(gid);
  if (s.late) renderScripts();
  else openScript(sc.id);                                    // vào luôn trình sửa kịch bản vừa tạo
}
async function delScript(id) {
  const sc = GROUP && GROUP.scripts.find(x => x.id === id);
  if (!sc) return;
  const gid = GROUP.id, was = JSON.stringify(sc);
  const idle = () => {                                       // không máy nào đang chạy kịch bản này (kiểm cả trước lẫn SAU câu hỏi)
    const on = Object.keys(RUN_STATUS).filter(m => { const st = RUN_STATUS[m]; return st && st.running && st.group_id === gid && st.script_id === id; });
    if (on.length) toast(`Kịch bản đang chạy trên ${on.length} máy — dừng trước rồi mới xoá`, "warn");
    return !on.length;
  };
  if (!idle()) return;
  if (!(await confirmBox(`Xoá kịch bản “${sc.name}”${scriptStepCount(sc) ? ` (${scriptStepCount(sc)} bước)` : ""}?\n\nXoá ngay và không lấy lại được.`))) return;
  const cur = stillInGroup(gid) ? GROUP.scripts.find(x => x.id === id) : null;
  if (!cur || JSON.stringify(cur) !== was) { toast(`Nhóm / kịch bản “${sc.name}” đã đổi trong lúc hỏi — CHƯA xoá gì. Xem lại rồi bấm lại`, "warn", 10000); return; }
  if (!idle()) return;
  const scripts = GROUP.scripts, at = scripts.indexOf(cur);
  scripts.splice(at, 1);
  const s = await saveGroupSilent();                         // lưu ngay (như «Thêm kịch bản»): trên màn hình sao thì trong tệp vậy
  if (!s.saved) {                                            // chưa xoá được (bị chặn thì đã báo): trả kịch bản về chỗ cũ, không đụng phần sửa khác
    scripts.splice(at, 0, cur);
    if (stillInGroup(gid)) renderScripts();
    if (!s.blocked) toast("Lỗi lưu nhóm — chưa xoá", "bad");
    return;
  }
  toast("Đã xoá kịch bản: " + sc.name, "ok");
  if (stillInGroup(gid)) { await loadGroups(gid); renderScripts(); }          // (loadGroups giữ phần đang sửa dở thì không vẽ lại danh sách)
}

// địa chỉ trang: #flows (danh sách) / #flows/<id nhóm> / #flows/<id nhóm>/<id kịch bản> — tải lại trang hoặc bấm Back vẫn đúng chỗ
// Nhóm còn thay đổi chưa lưu thì hỏi — hộp hỏi không chặn trang, địa chỉ vẫn đổi được (Back / Forward) trong lúc hỏi: xem routeLeave.
const FLOW_HASH = /^#flows(?:\/([\w-]+)(?:\/([\w-]+))?)?$/;
// Hỏi trước khi rời nhóm đang mở để tới địa chỉ `target`. true = đi tiếp tới đúng địa chỉ đó. false = đã xử lý xong: «Huỷ» → ở lại, địa chỉ về trang
// đang hiện; «Đồng ý» mà địa chỉ (hoặc nhóm) đã đổi trong lúc hỏi → lời đồng ý cũ không mang sang, định tuyến lại từ đầu theo địa chỉ lúc này.
async function routeLeave(target, msg) {
  const gid = GROUP.id;
  const yes = await askLeave(msg);
  if (yes && location.hash === target && (!GROUP || GROUP.id === gid)) return true;
  if (yes && FLOW_HASH.test(location.hash)) await routeFromHash();
  else hashToPage();
  return false;
}
// Một hộp KHÁC (xoá nhóm, bắt đầu nhận đơn, thông báo…) đang mở / đang xếp hàng → không điều hướng, không xếp câu hỏi: trang đứng yên, địa chỉ về lại
// trang đang hiện (hộp của trình duyệt trước đây cũng không cho đi đâu lúc đang hỏi). Trang ngoài «Nhóm» không có địa chỉ riêng → trả đúng địa chỉ trước đó.
function routeBlocked(e) {
  if (!askPending()) return false;
  if (($(".view.active") || {}).id === "view-flows") hashToPage();
  else if (e && e.oldURL) setHash(new URL(e.oldURL).hash);
  return true;
}
async function routeFromHash(e) {
  if (LEAVE_ASKING) return;                                             // đang hỏi: không chồng câu thứ hai — có trả lời rồi routeLeave / backToList xét địa chỉ mới
  if (routeBlocked(e)) return;
  const target = location.hash, m = FLOW_HASH.exec(target);
  if (!m) return;
  const id = m[1] || "", sub = m[2] || "";
  const flowsOn = ($(".view.active") || {}).id === "view-flows";
  if (!flowsOn) showView("flows");
  if (!GROUPS.length) {
    try { await readGroups(); } catch (e) {}
    renderGroupCards();
    if (LEAVE_ASKING || routeBlocked(e)) return;                        // (một câu hỏi vừa mở trong lúc chờ danh sách nhóm)
  }
  if (id) {
    if (GROUP_PAGE === "detail" && GROUP && GROUP.id === id) {          // cùng nhóm: chỉ đổi giữa trang nhóm ↔ trình sửa kịch bản
      if (sub) openScript(sub, false); else if (GROUP_SUB === "script") closeScript(false);
      return;
    }
    if (GROUP_PAGE === "detail" && groupDirty() && !(await routeLeave(target, "Nhóm đang mở có thay đổi CHƯA LƯU.\n\nBỏ thay đổi và chuyển nhóm?"))) return;
    openGroup(id, false, sub);
  } else if (GROUP_PAGE === "detail") {
    if (groupDirty() && !(await routeLeave(target, "Nhóm đang mở có thay đổi CHƯA LƯU.\n\nBỏ thay đổi và quay về danh sách?"))) return;
    leaveGroup(false);
  }
}

// FLOW.steps luôn TRỎ vào đúng danh sách đang sửa của kịch bản thường (kịch bản nhận đơn: giai đoạn «Đăng nhập» — mỗi giai đoạn có nút thêm bước riêng)
function bindSteps() {
  if (!GROUP) return;
  const sc = currentScript();
  PICK_TO = null;                                        // đổi kịch bản: lần bấm ảnh kế tiếp không còn chỗ chèn cũ
  FLOW.steps = sc ? (sc.mode === "orders" && sc.orders ? sc.orders.steps.login : sc.steps) : [];
  FLOW.name = sc ? sc.name : GROUP.name;
  renderSteps();
}

// Nhóm đang có lần lưu CHƯA trả lời: mã nhóm → {obj: đúng đối tượng GROUP đã gửi, copy: bản đã gửi}. Mở lại nhóm lúc này thì dựng từ bản ĐANG LƯU, không
// từ GROUPS (bản trước khi lưu) — không thì trang giữ bản cũ và lần lưu / «Chạy» sau ghi đè bản vừa lưu.
const SAVING = new Map();
function selectGroup(id) {
  const pend = SAVING.get(id), g = GROUPS.find(x => x.id === id) && pend ? pend.copy : GROUPS.find(x => x.id === id);
  if (!g) { GROUP = null; GROUP_SNAP = ""; return; }
  if (pend && GROUP !== pend.obj) toast(`Nhóm «${g.name}» đang được lưu — trang hiện đúng bản đang lưu`, "warn", 8000);
  const sc = (g.scripts || []).map(x => {
    const mode = x.mode === "loop" || x.mode === "orders" ? x.mode : "once";
    const one = { id: x.id, name: x.name, steps: x.steps || [], mode, loops: Number.isFinite(+x.loops) ? +x.loops : (mode === "loop" ? 0 : 1) };
    if (mode === "orders" || x.orders) one.orders = normApi(x.orders);            // kịch bản nhận đơn: pool + bước từng giai đoạn của đơn
    if (Array.isArray(x.rules) && x.rules.length) one.rules = x.rules.map(r => Object.assign({}, r));   // «luật luôn bật» (giữ nguyên khi lưu lại)
    return one;
  });
  GROUP = JSON.parse(JSON.stringify({ id: g.id, name: g.name, scripts: sc, devices: g.devices || [] }));
  if (GROUP_SUB === "script" && !currentScript()) { GROUP_SUB = "home"; EDIT_SID = null; }   // kịch bản đang sửa đã bị xoá
  FLOW = { id: GROUP.id, name: GROUP.name, steps: [] };            // tái dùng renderSteps/addStep (bindSteps trỏ vào đúng danh sách bước)
  $("#group-name").value = GROUP.name || "";
  GROUP_SNAP = groupState();                                       // chụp TRƯỚC khi vẽ: các hàm vẽ bên dưới hỏi «có thay đổi chưa lưu không» trên bản vừa nạp
  bindSteps(); renderMembers(); renderGroupAddDev(); renderDevicePicker();
  $("#group-title").textContent = GROUP.name || "Nhóm";
  $("#group-sub").textContent = `${GROUP.devices.length} máy`;
  renderScripts(); setGroupSub(GROUP_SUB);
}

async function newGroup() {
  const name = await askOne("Tạo nhóm mới", "Tên nhóm", "", "VD: iPhone 8 · iOS 16.7");
  if (name == null) return;
  try {
    const g = await API().group_save({ name: name.trim() || "Nhóm mới", devices: [] });
    toast("Đã tạo nhóm: " + g.name, "ok");
    await loadGroups();
    openGroup(g.id);                                 // vào luôn trang quản lý nhóm vừa tạo
  } catch (e) { toast("Lỗi tạo nhóm: " + e, "bad"); }
}

// Gửi nhóm đang mở đi lưu — MỌI chỗ lưu đi qua đây, nên khoá «đang lưu» đặt ở đây: mỗi nhóm một lần lưu một lúc (lần cũ kẹt rồi tới SAU lần mới thì ghi đè
// bản mới). Trả {saved: bản đã lưu | null, late: trả lời quá hạn, blocked: lần lưu trước chưa xong — đã báo, chưa gửi gì}.
async function saveGroupSilent(btn) {
  if (!GROUP) return { saved: null, late: false, blocked: false };
  const w = holdWork("save", GROUP.name, btn, { key: "save:" + GROUP.id });
  if (!w) return { saved: null, late: false, blocked: true };
  const saved = await sendGroup(), late = w.late;
  w.end();
  return { saved: saved || null, late, blocked: false };
}
// Lưu rồi mới CHẠY: true = lưu xong đúng hạn. Lưu xong muộn → lời đồng ý và tình trạng máy lúc bấm đã cũ: không chạy, bảo bấm lại.
async function saveToRun(btn) {
  const s = await saveGroupSilent(btn);
  if (s.blocked) return false;
  if (!s.saved) { toast("Lỗi lưu nhóm — chưa chạy", "bad"); return false; }
  if (s.late) { toast("Lưu nhóm xong MUỘN — CHƯA chạy máy nào. Xem lại các máy rồi bấm lại", "warn", 15000); return false; }
  return true;
}
async function sendGroup() {
  GROUP.name = $("#group-name").value.trim() || GROUP.name;
  // bước, cách chạy và cấu hình nhận đơn đã nằm sẵn trong GROUP.scripts[] (FLOW.steps và các ô nhập chỉ ghi thẳng vào đó)
  const obj = GROUP, gid = obj.id, sent = groupState();        // cái ĐANG GỬI: sửa tiếp trong lúc chờ trả lời thì phần sửa đó vẫn là «chưa lưu»
  SAVING.set(gid, { obj, copy: JSON.parse(JSON.stringify(obj)) });
  let saved = null;
  try { saved = await API().group_save(obj); } catch (e) {}
  SAVING.delete(gid);
  if (!saved) {
    // lưu hỏng mà trang đã mở lại từ bản đang lưu: bản đó chưa hề nằm trong tệp → phải là «chưa lưu»
    if (GROUP && GROUP !== obj && GROUP.id === gid) { GROUP_SNAP = "(lưu hỏng)"; updateDirty(); }
    return null;
  }
  // GROUPS nhận bản vừa lưu NGAY, dù đang ở trang nào; các lần đọc gửi đi TRƯỚC lúc này có thể còn mang bản cũ → bỏ (readGroups so số lượt)
  GROUPS_GOT = ++GROUPS_SEQ;
  const at = GROUPS.findIndex(x => x.id === gid);
  if (at >= 0) GROUPS[at] = saved;
  try {
    // Chỉ khi trang còn đúng ĐỐI TƯỢNG đã gửi. Đã rời rồi mở lại → mốc của bản đang mở (chụp lúc mở, từ bản đang lưu) vốn đã đúng.
    if (GROUP === obj) {
      GROUP_SNAP = sent;                            // mốc «đã lưu» = đúng bản đã gửi; chỗ gọi nạp lại nhóm KHÔNG ép (loadGroups giữ phần đang sửa dở)
      // Bản vừa gửi cũ hơn một lần chép bước đời cũ từ web nạp (backend chép lúc trình sửa đang bận): backend giữ lại các bước đã chép
      // → bản đã lưu khác bản đang hiện. Nạp lại ngay từ bản đã lưu để màn hình (và lần chạy kế tiếp) đúng với cái được lưu.
      const newer = (saved.scripts || []).some(s => s.orders && s.orders.gw_steps_copied && !(((GROUP.scripts.find(x => x.id === s.id) || {}).orders || {}).gw_steps_copied));
      if (newer) applyAdopted({ group: saved });
    }
  } catch (e) { console.error(e); }                 // lỗi vẽ lại không biến một lần lưu ĐƯỢC thành «lỗi lưu»
  return saved;
}

async function saveGroup(btn) {
  if (!GROUP) return;
  const open = GROUP_SUB === "script" ? currentScript() : null;
  const { saved, blocked } = await saveGroupSilent(btn);
  if (blocked) return;
  if (saved) {
    toast(open ? "Đã lưu kịch bản: " + open.name : "Đã lưu nhóm: " + saved.name, "ok");
    await loadGroups();                                  // nhóm ĐANG MỞ (nếu có), không ép: đã sửa tiếp trong lúc chờ lưu thì phần đó còn nguyên và vẫn là «chưa lưu»
  }
  else toast("Lỗi lưu nhóm", "bad");
  updateDirty();
}

async function delGroup() {
  if (!GROUP) return;
  const gid = GROUP.id, name = GROUP.name;
  if (!(await confirmBox(`Xoá nhóm “${name}”?\n(Chỉ bỏ nhóm — các máy vẫn giữ nguyên, kể cả ở nhóm khác; không ảnh hưởng iPhone/board.)`))) return;
  if (!stillInGroup(gid) || GROUP.name !== name) { toast(`Nhóm đang mở không còn là “${name}” — CHƯA xoá gì. Mở lại nhóm rồi bấm lại`, "warn", 10000); return; }
  try {
    const r = await API().group_delete(gid);
    if (r && r.ok === false) { toast(r.error || "Không xoá được nhóm", "warn"); return; }
    toast("Đã xoá nhóm", "ok");
    leaveGroup();
    await loadGroups();
    await loadDevices();
  } catch (e) { toast("Lỗi xoá: " + e, "bad"); }
}

function renderMembers() {
  const box = $("#group-members");
  if (!box || !GROUP) { if (box) box.innerHTML = ""; return; }
  $("#group-mem-count").textContent = GROUP.devices.length ? `(${GROUP.devices.length} máy)` : "";
  if (!GROUP.devices.length) {
    box.innerHTML = `<div class="text-muted small py-2">Chưa có máy. Thêm máy ở trên, hoặc gán nhóm từ mục «Máy & board».</div>`;
    return;
  }
  box.innerHTML = "";
  GROUP.devices.forEach(name => {
    const d = DEVICES.find(x => x.name === name);
    const ro = runOf(name, GROUP.id);
    const st = ro.other ? null : RUN_STATUS[name];                      // máy đang chạy việc của nhóm khác → không hiện trạng thái của việc đó ở đây
    const running = !!(st && st.running);
    // máy dừng, cần người xem: đang giữ chờ kiểm tra (máy «chưa rõ» không ghi nhóm nào), hoặc tự dừng ở việc của nhóm này
    const halted = isHeld(st) || (!running && st && st.group_id === GROUP.id && /^DỪNG/.test(st.status || ""));
    const label = d ? (d.label || d.name) : name;
    const online = d ? d.board_online : false;
    const stAny = RUN_STATUS[name];
    const statusTxt = ro.other ? `đang chạy ${whatRuns(stAny)}` : st ? (running && whatRuns(st) ? `đang chạy ${whatRuns(st)} · ${st.status || ""}` : (st.status || (running ? "đang chạy" : "nghỉ"))) : "nghỉ";
    const dotStyle = running ? "" : halted ? "background:var(--bs-danger)" : online ? "background:var(--bs-warning)" : "background:var(--bs-secondary)";
    const c = (st && st.counts) || {};
    const counts = (c.done || c.failed || c.review)
      ? `<span class="mem-counts" title="Hoàn tất · Thất bại · Chờ đối soát (từ lúc bấm Chạy)">✓${c.done || 0} · ✕${c.failed || 0} · ?${c.review || 0}</span>` : "";
    // Tạm dừng / Tiếp tục / Dừng / «Đã kiểm tra xong» là của MÁY — dù nó đang chạy việc của nhóm này hay nhóm khác (chạy thì vào kịch bản mà bấm)
    const acts = (ro.other ? `<span class="pill warn" title="Một máy chỉ chạy một kịch bản một lúc — đang chạy ${esc(whatRuns(stAny))}">bận ở nhóm khác</span>` : "")
               + runControlsHtml(name, stAny);
    const row = document.createElement("div");
    row.className = "mem-row" + (halted ? " halted" : "") + (halted || (stAny && stAny.login_hold) ? " stack" : "");       // stack: nhiều nút + lời dài → lời xuống dòng riêng
    row.innerHTML = `
      <span class="dot ${running ? "on" : ""}" style="${dotStyle}"></span>
      <div class="mem-info">
        <div class="mem-name">${esc(label)} ${counts}</div>
        <div class="mem-sub" title="${esc(statusTxt)}">${esc(statusTxt)}${st && st.last_msg && !halted ? " · " + esc(st.last_msg) : ""}</div>
      </div>
      <div class="mem-act">
        ${acts}
        <button class="btn btn-sm btn-label-secondary" data-mremove="${esc(name)}" title="Bỏ khỏi nhóm">✕</button>
      </div>`;
    box.appendChild(row);
  });
  bindRunControls(box);
  $$("[data-mremove]", box).forEach(b => b.onclick = () => removeMember(b.dataset.mremove));
}

// tên các nhóm KHÁC (không phải nhóm đang mở) mà máy cũng ở trong
function otherGroupsOf(name) {
  return GROUPS.filter(g => (!GROUP || g.id !== GROUP.id) && (g.devices || []).includes(name)).map(g => g.name).join(", ");
}
// Máy làm một việc một lúc: trạng thái chạy chỉ tính cho nhóm nào đang chạy nó; nhóm khác chỉ thấy «bận ở nhóm …»
function runOf(name, gid) {
  const st = RUN_STATUS[name];
  if (!st || !st.running) return { st, mine: false, other: null };
  if (st.group_id && st.group_id !== gid) { const g = GROUPS.find(x => x.id === st.group_id); return { st, mine: false, other: g ? g.name : "khác" }; }
  return { st, mine: true, other: null };
}
function renderGroupAddDev() {
  const sel = $("#group-add-dev");
  if (!sel || !GROUP) return;
  const avail = DEVICES.filter(d => !GROUP.devices.includes(d.name));
  sel.innerHTML = `<option value="">+ Thêm máy…</option>` +
    avail.map(d => `<option value="${esc(d.name)}">${esc(d.label || d.name)}${otherGroupsOf(d.name) ? ` — cũng ở: ${esc(otherGroupsOf(d.name))}` : ""}</option>`).join("");
}

async function addMember(name) {
  if (!GROUP || !name) return;
  try { await API().group_add_device(GROUP.id, name); await loadGroups(GROUP.id); await loadDevices(); }
  catch (e) { toast("Lỗi: " + e, "bad"); }
}
async function removeMember(name) {
  try { await API().group_remove_device(GROUP.id, name); await loadGroups(GROUP.id); await loadDevices(); }
  catch (e) { toast("Lỗi: " + e, "bad"); }
}
