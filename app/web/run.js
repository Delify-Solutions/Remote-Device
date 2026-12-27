// run.js — CHẠY / DỪNG máy, dùng chung cho trang Thiết bị, trang nhóm và trình sửa kịch bản: bộ nút của một máy (tạm dừng, tiếp tục, dừng,
// «Đã kiểm tra xong»), dừng tất cả, chạy lại một máy, nhật ký chạy do backend đẩy về, và nhịp hỏi trạng thái chạy mỗi 2,5 giây (pollStatus).

// «Chạy 1 lần» / «Lặp lại ∞» / «Lặp lại 5 vòng»
function runLabel(sc) {
  if (sc.mode === "orders") return `nhận đơn từ pool «${(sc.orders && sc.orders.pool) || "chưa chọn"}»`;
  return sc.mode === "loop" ? (sc.loops > 0 ? `lặp lại ${sc.loops} vòng` : "lặp lại ∞") : "chạy 1 lần";
}
function whatRuns(st) { return [st.group_name, st.script_name].filter(Boolean).join(" · "); }

// Bộ nút cho MỘT máy đang chạy — dùng chung ở trang Thiết bị, trang nhóm và trong kịch bản:
//   ⏸ Tạm dừng  = dừng để xử lý tay (việc đang chạy vẫn giữ nguyên, máy vẫn giữ chỗ);  ▶ Tiếp tục = chạy tiếp;  Dừng = kết thúc hẳn.
// Trạng thái chạy của một máy trong danh sách thiết bị (đủ cho bộ nút dùng chung)
function devRunState(d) {
  return { running: !!d.running, hold: d.hold, parked: !!d.parked, paused: d.paused, pause_requested: d.pause_requested, stopping: d.stopping, mode: d.run_mode, login_hold: d.login_hold || null };
}
// Máy đã dừng giữa đơn của khách và đang GIỮ nguyên màn hình chờ người kiểm tra / đối soát
function isHeld(st) { return !!(st && !st.running && st.hold); }
// Đơn TREO «kẹt sau đăng nhập» (máy đã đăng nhập tài khoản khách, lỗi trước khi mua — web đã báo quản trị qua Telegram): nhãn đỏ + (máy đang
// chờ lệnh) ô chọn «Tiếp tục từ bước…» + nút. Bước lỗi chọn sẵn; lựa chọn của người dùng giữ qua các lần vẽ lại (HOLD_PICK).
const HOLD_PICK = {};
function loginHoldHtml(name, st) {
  const lh = st && st.login_hold;
  if (!lh) return "";
  const steps = Array.isArray(lh.steps) ? lh.steps : [];
  const pick = steps.includes(HOLD_PICK[name]) ? HOLD_PICK[name] : (lh.step || steps[0] || "");
  const tip = `Đơn ${lh.ref || lh.job || ""} kẹt sau đăng nhập ở bước «${lh.step || "?"}» — máy GIỮ tài khoản khách, không nhận đơn khác, chờ quản trị (web / Telegram) hoặc bạn chọn bước để chạy tiếp.${lh.message ? "\n" + lh.message : ""}`;
  let h = `<span class="pill bad" title="${esc(tip)}">⚠ Kẹt sau đăng nhập — chờ quản trị</span>`;
  if (lh.manual) h += `<span class="pill warn" title="Người vận hành đã thao tác tay / tạm dừng máy trong lần treo này: lệnh tiếp tục từ web / Telegram không tự chạy, phải xác nhận «chưa mua tay» ở đây">đã có thao tác tay</span>`;
  if (lh.remote) h += `<span class="pill warn" title="Bước: ${esc(lh.remote)}">có lệnh tiếp tục từ xa đang chờ — người vận hành xác nhận tại app</span>`;
  if (lh.can_resume && steps.length) {
    h += `<select class="form-select form-select-sm d-inline-block w-auto" data-holdpick="${esc(name)}" title="Tiếp tục từ bước… (đưa màn hình iPhone về đúng màn của bước này trước)">`
       + steps.map(s => `<option value="${esc(s)}"${s === pick ? " selected" : ""}>${esc(s)}</option>`).join("") + `</select>
         <button class="btn btn-sm btn-warning" data-holdgo="${esc(name)}" title="Báo web nạp rồi chạy tiếp từ bước đã chọn">▶ Tiếp tục từ bước này</button>`;
  }
  h += `<button class="btn btn-sm btn-label-secondary" data-manual="${esc(name)}" title="Xem màn hình và tự bấm / vuốt / gõ trên máy này để gỡ chỗ kẹt, rồi bấm «Tiếp tục từ bước…»">Xử lý tay</button>`;
  return h;
}
function bindLoginHold(root) {
  $$("[data-holdpick]", root).forEach(s => { s.onclick = (e) => e.stopPropagation(); s.onchange = () => { HOLD_PICK[s.dataset.holdpick] = s.value; }; });
  $$("[data-holdgo]", root).forEach(b => b.onclick = (e) => {
    e.preventDefault(); e.stopPropagation();
    const n = b.dataset.holdgo, sel = $(`[data-holdpick="${CSS.escape(n)}"]`, root);
    holdResume(n, sel ? sel.value : "");
  });
  $$("[data-manual]", root).forEach(b => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); openManual(b.dataset.manual); });
}
// Khung «Xử lý tay» của máy có đơn TREO: ảnh màn hình (bấm = bấm, kéo = vuốt), phím, gõ chữ — từng thao tác một, qua machine_manual (chỉ app cửa
// sổ; máy ON HOLD đối soát bị từ chối). Không đổi trạng thái treo: xong thì người vận hành bấm «Tiếp tục từ bước…».
// Hai điểm trên trang (nhấn → nhả) + khung ảnh + cỡ ảnh thật → thao tác; điểm nhấn nằm ngoài ảnh → null.
function manualAction(a, b, rect, screen, hold) {
  if (!a || !b || !rect || !(rect.width > 0) || !(rect.height > 0) || !screen || !(screen.w > 0) || !(screen.h > 0)) return null;
  if (a.x < rect.left || a.y < rect.top || a.x >= rect.left + rect.width || a.y >= rect.top + rect.height) return null;
  const px = (v, lo, size, n) => Math.max(0, Math.min(n - 1, Math.round((v - lo) / size * n)));
  const p = (q) => [px(q.x, rect.left, rect.width, screen.w), px(q.y, rect.top, rect.height, screen.h)];
  const [x1, y1] = p(a), [x2, y2] = p(b);
  if (Math.abs(a.x - b.x) < 8 && Math.abs(a.y - b.y) < 8) return { type: hold ? "hold" : "tap", x: x1, y: y1 };
  return { type: "swipe", x1, y1, x2, y2 };
}
const MANUAL = { name: null, screen: null, busy: false, from: null, shot: 0 };
async function manualShot() {
  const name = MANUAL.name, img = $("#manual-img"), info = $("#manual-info"), seq = ++MANUAL.shot;
  info.textContent = "đang chụp…";
  let r = null;
  try { r = await inTime(API().screenshot(name), WORK.shot.ms); } catch (e) { r = { ok: false, error: String(e) }; }
  if (r === NO_REPLY) r = { ok: false, error: `app chưa trả lời sau ${fmtSecs(Math.round(WORK.shot.ms / 1000))} — bấm chụp lại` };
  if (MANUAL.name !== name || seq !== MANUAL.shot) return;     // đã đóng khung / mở máy khác / đã có lần chụp mới hơn
  if (r && r.ok) { img.src = r.img; img.hidden = false; MANUAL.screen = { w: r.w, h: r.h }; info.textContent = "Bấm vào ảnh = bấm · kéo = vuốt"; }
  else { img.hidden = true; img.removeAttribute("src"); MANUAL.screen = null; info.textContent = "Lỗi chụp: " + ((r && r.error) || ""); }
}
async function manualDo(action) {
  if (!action || !MANUAL.name) return;
  const name = MANUAL.name, w = holdWork("manual", name, null, { key: "manual", drop: () => {
    MANUAL.busy = false;
    $$("#manual-modal button[data-mact]").forEach(b => b.disabled = false);
  }, overdue: () => { if (MANUAL.name === name) $("#manual-info").textContent = "app chưa trả lời — chụp lại xem màn hình rồi hãy làm tiếp"; } });
  if (!w) return;
  MANUAL.busy = true;
  $("#manual-info").textContent = "đang làm trên máy…";
  $$("#manual-modal button[data-mact]").forEach(b => b.disabled = true);
  try {
    const r = await API().machine_manual(name, action);
    if (w.gone(r)) return;
    if (!(r && r.ok)) toast((r && r.error) || "Không làm được", "warn");
    await new Promise(res => setTimeout(res, 900));       // chờ màn hình đổi rồi mới chụp lại
    if (MANUAL.name === name) await manualShot();
  } catch (e) { if (w.gone(e)) return; toast("Lỗi: " + e, "bad"); }
  finally { w.end(); }
}
function closeManual() {
  $("#manual-modal").hidden = true;
  $("#manual-img").removeAttribute("src");                // không giữ ảnh màn hình của khách trong trang
  $("#manual-text").value = "";
  MANUAL.name = MANUAL.screen = MANUAL.from = null;
}
function openManual(name) {
  MANUAL.name = name; MANUAL.screen = MANUAL.from = null;
  $("#manual-title").textContent = `Xử lý tay — ${name}`;
  $("#manual-hold").checked = false;
  $("#manual-open").hidden = !((RUN_STATUS[name] || {}).login_hold || {}).app;
  $("#manual-open").onclick = () => manualDo({ type: "open_game" });
  const img = $("#manual-img");
  img.hidden = true;
  img.onpointerdown = (e) => { if (e.button) return; e.preventDefault(); MANUAL.from = { x: e.clientX, y: e.clientY }; try { img.setPointerCapture(e.pointerId); } catch (_) { /* vẫn dùng được trong phạm vi ảnh */ } };
  img.onpointercancel = () => { MANUAL.from = null; };
  img.onpointerup = (e) => {
    const a = MANUAL.from; MANUAL.from = null;
    manualDo(manualAction(a, { x: e.clientX, y: e.clientY }, img.getBoundingClientRect(), MANUAL.screen, $("#manual-hold").checked));
  };
  $$("#manual-modal [data-mkey]").forEach(b => b.onclick = () => manualDo({ type: "key", name: b.dataset.mkey }));
  const blocked = () => { if (!MANUAL.busy) return false; toast("Đang làm một thao tác tay khác trên máy — chờ xong rồi bấm lại", "warn"); return true; };
  $("#manual-send").onclick = () => { const t = $("#manual-text").value; if (t && !blocked()) { $("#manual-text").value = ""; manualDo({ type: "type", text: t }); } };      // bị chặn thì giữ nguyên chữ đang gõ
  $("#manual-shot").onclick = () => { if (!blocked()) manualShot(); };
  $("#manual-close").onclick = closeManual;
  $("#manual-modal").hidden = false;
  manualShot();
}
// Đơn đang TREO của máy lúc này: mã đơn để so «còn ĐÚNG đơn đó không» + có buộc phải tích «chưa tự mua» không (đã có thao tác tay / đang Tạm dừng).
function holdNow(name) {
  const st = RUN_STATUS[name] || {}, lh = st.login_hold || null;
  return { lh, id: lh ? JSON.stringify([String(lh.job ?? ""), String(lh.ref ?? "")]) : "", ref: lh ? String(lh.ref || lh.job || "?") : "",
           must: !!((lh && lh.manual) || st.parked || st.pause_requested) };
}
async function holdResume(name, step) {
  if (!step) return;
  const was = holdNow(name), must = was.must;
  const no = (why) => toast(`${why} — CHƯA tiếp tục gì. Xem lại máy rồi bấm lại`, "warn", 10000);
  if (!was.lh) { no(`Máy ${name} không còn đơn nào đang treo`); return; }
  const f = await askForm(`Máy ${name}: tiếp tục từ «${step}»`,
    "Bạn đã tự MUA gói bằng tay chưa? Nếu đã mua → KHÔNG tiếp tục (máy sẽ mua lần nữa): vào web bấm «Đã nạp tay → hoàn tất». "
    + "Chưa mua thì đưa màn hình iPhone về đúng màn của bước này trước; máy chạy tiếp rồi TỰ MUA gói cho khách.",
    must ? [{ key: "ok", type: "check", label: "Tôi xác nhận CHƯA tự mua gói bằng tay (qua app hoặc trên iPhone)" }] : []);
  if (!f) return;
  if (must && f.ok !== true) { toast("Chưa tích xác nhận «chưa tự mua gói bằng tay» — không tiếp tục", "warn"); return; }
  // Lời xác nhận chỉ cho ĐÚNG đơn treo đã hiện lúc hỏi: máy chạy tiếp là TỰ MUA gói cho đơn đang treo LÚC NÀY.
  const now = holdNow(name);
  if (!now.lh) { no(`Đơn ${was.ref} trên máy ${name} đã hết treo trong lúc hỏi`); return; }
  if (now.id !== was.id) { no(`Máy ${name} đang treo đơn KHÁC (${was.ref} → ${now.ref}), không phải đơn bạn vừa xác nhận`); return; }
  if (!now.lh.can_resume) { no(`Đơn ${was.ref} trên máy ${name} không còn chờ lệnh tiếp tục (quản trị vừa xử lý / máy đang chạy tiếp / đã dừng)`); return; }
  if (!(Array.isArray(now.lh.steps) && now.lh.steps.includes(step))) { no(`Bước «${step}» không còn trong danh sách tiếp tục của đơn ${was.ref}`); return; }
  if (now.must && !must) { toast(`Máy ${name} vừa có thao tác tay (hoặc vừa Tạm dừng) — CHƯA tiếp tục gì, bấm lại để xác nhận «chưa tự mua gói bằng tay»`, "warn", 10000); return; }
  try {
    const r = await API().machine_hold_resume(name, step, must ? true : false);
    if (r && r.ok) { log(`▶ ${name}: tiếp tục đơn treo từ bước «${step}»`); toast(r.message || "Đã gửi", "ok"); delete HOLD_PICK[name]; }
    else toast((r && r.error) || "Không tiếp tục được", "warn");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}
function runControlsHtml(name, st) {
  return loginHoldHtml(name, st) + runControlsBase(name, st);
}
function runControlsBase(name, st) {
  // máy đang «dừng để xử lý tay» mà không chạy gì: nhãn + nút Tiếp tục (dùng cho cả máy đang nghỉ lẫn máy đang giữ chờ kiểm tra)
  const parkedHtml = `<span class="pill warn" title="Bạn đã dừng máy này để xử lý tay: không kịch bản / đơn nào chạy lên máy cho tới khi bấm Tiếp tục">⏸ đang dừng · xử lý tay</span>
              <button class="btn btn-sm btn-success" data-mresume="${esc(name)}" title="Cho máy dùng lại bình thường">▶ Tiếp tục</button>`;
  if (isHeld(st)) {
    // Máy đang giữ chờ kiểm tra CÓ THỂ cũng đang «dừng để xử lý tay» (bấm Tạm dừng giữa đơn rồi đơn kết thúc ở «cần đối soát»):
    // phải hiện cả «Tiếp tục», không thì «Chạy lại» của kịch bản nhận đơn bị từ chối mà không có nút nào để gỡ.
    return `<span class="pill bad" title="${esc(st.hold)}">⚠ dừng chờ kiểm tra</span>
            <button class="btn btn-sm btn-label-danger" data-mack="${esc(name)}" title="Xác nhận bạn đã kiểm tra / đối soát xong máy này — sau đó máy mới chạy việc khác được">Đã kiểm tra xong</button>`
         + (st.parked ? parkedHtml : "");
  }
  if (!st || !st.running) {                             // máy đang NGHỈ: vẫn dừng / cho chạy lại được (để xử lý tay)
    if (st && st.parked) return parkedHtml;
    return `<button class="btn btn-sm btn-label-warning" data-mpause="${esc(name)}" title="Dừng máy này để xử lý tay: không kịch bản / đơn nào chạy lên máy cho tới khi bấm Tiếp tục">⏸ Dừng máy</button>`;
  }
  const n = esc(name), api = st.mode === "api";
  let h = "";
  if (st.paused) {
    h += `<span class="pill warn" title="Máy đang đứng yên chờ bạn xử lý tay">⏸ đang tạm dừng</span>
          <button class="btn btn-sm btn-success" data-mresume="${n}" title="Chạy tiếp từ chỗ đang dừng">▶ Tiếp tục</button>`;
  } else if (st.pause_requested) {
    h += `<span class="pill warn" title="${api ? "Làm nốt đơn đang dở rồi tạm dừng (không nhận đơn mới)" : "Làm nốt bước đang dở rồi tạm dừng"}">⏸ sắp tạm dừng…</span>
          <button class="btn btn-sm btn-label-success" data-mresume="${n}" title="Bỏ yêu cầu tạm dừng">▶ Tiếp tục</button>`;
  } else if (!st.stopping) {
    h += `<button class="btn btn-sm btn-label-warning" data-mpause="${n}" title="${api ? "Không nhận đơn mới (đơn đang làm vẫn làm nốt) rồi đứng chờ — để xử lý tay" : "Dừng trước bước kế tiếp để xử lý tay — bấm Tiếp tục để chạy tiếp"}">⏸ Tạm dừng</button>`;
  }
  if (st.stopping && api) {
    h += `<span class="pill warn" title="Không nhận đơn mới; làm nốt đơn đang dở rồi dừng">đang dừng…</span>
          <button class="btn btn-sm btn-danger" data-mforce="${n}" title="Bỏ dở đơn đang làm ngay lập tức">Dừng ngay</button>`;
  } else {
    h += `<button class="btn btn-sm btn-label-danger" data-mstop="${n}" title="${api ? "Không nhận đơn mới; đơn đang làm vẫn làm cho xong rồi kết thúc" : "Kết thúc việc đang chạy trên máy này"}">Dừng</button>`;
  }
  return h;
}
function bindRunControls(root) {
  $$("[data-mpause]", root).forEach(b => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); pauseMachine(b.dataset.mpause); });
  $$("[data-mresume]", root).forEach(b => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); resumeMachine(b.dataset.mresume); });
  $$("[data-mstop]", root).forEach(b => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); stopMachine(b.dataset.mstop); });
  $$("[data-mforce]", root).forEach(b => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); stopMachine(b.dataset.mforce, true); });
  $$("[data-mack]", root).forEach(b => b.onclick = (e) => { e.preventDefault(); e.stopPropagation(); ackHold(b.dataset.mack); });
  bindLoginHold(root);
}
// «Đã kiểm tra xong»: người vận hành xác nhận đã đối soát máy đang giữ (chế độ web không nhận lời xác nhận này — backend sẽ nói rõ)
async function ackHold(name) {
  const hold = (RUN_STATUS[name] || {}).hold;
  if (!(await confirmBox(`Xác nhận ĐÃ KIỂM TRA / ĐỐI SOÁT XONG máy ${name}?\n\nLý do máy đang giữ: ${hold || "(không rõ)"}\n\nSau khi xác nhận, máy được phép chạy việc khác (màn hình không còn được giữ nguyên).`))) return;
  // Lời xác nhận chỉ cho ĐÚNG lý do giữ đã hiện trong câu hỏi: trong lúc hỏi máy có thể đã hết giữ, hoặc đã giữ vì một đơn khác chưa ai kiểm.
  const now = RUN_STATUS[name];
  if (!isHeld(now)) { toast(`Máy ${name} không còn ở trạng thái chờ kiểm tra — CHƯA xác nhận gì. Xem lại máy, cần thì bấm lại`, "warn", 10000); return; }
  if (now.hold !== hold) { toast(`Lý do giữ máy ${name} đã đổi trong lúc hỏi — CHƯA xác nhận gì. Kiểm tra lý do mới rồi bấm lại\n${now.hold}`, "warn", 10000); return; }
  try {
    const r = await API().machine_ack(name);
    if (r && r.ok) { log(`✓ Đã xác nhận kiểm tra xong máy ${name}`); toast("Đã gỡ trạng thái chờ kiểm tra", "ok"); }
    else toast((r && r.error) || "Không gỡ được", "warn");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}
async function pauseMachine(name) {
  try {
    const r = await API().machine_pause(name);
    if (r && r.ok) {
      log(`⏸ Dừng máy ${name} để xử lý tay`);
      toast(r.running ? "Máy sẽ tạm dừng sau bước đang làm — xử lý tay xong bấm «Tiếp tục»"
          : r.in_use ? "Đã dừng máy — lệnh đang chạy dở trên máy (thử bước / AI) sẽ làm NỐT rồi mới hết; sau đó không gì chạy lên máy cho tới khi bấm «Tiếp tục»"
          : "Đã dừng máy — không gì chạy lên máy này cho tới khi bấm «Tiếp tục»", r.in_use ? "warn" : "ok");
    } else toast((r && r.error) || "Không dừng được máy", "warn");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}
async function resumeMachine(name) {
  try {
    const r = await API().machine_resume(name);
    if (r && r.ok) { log(`▶ Tiếp tục máy ${name}`); toast("Máy dùng lại bình thường", "ok"); }
    else toast((r && r.error) || "Không tiếp tục được", "warn");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}
// DỪNG TẤT CẢ máy đang chạy (nút ở thanh trên cùng). Nút AN TOÀN: bấm là phải có phản ứng trong vài giây, kể cả khi Python không trả lời gì.
const STOP_ALL_WAIT = { status: 3000, stop: 10000 };       // chờ tối đa (ms): đọc trạng thái trước câu hỏi · trả lời của lệnh dừng
let STOP_ALL_ASKING = "";                // lần bấm trước đang ở đâu ("" = rảnh): bấm đúp không sinh hộp hỏi thứ hai, nhưng luôn được trả lời
async function stopAll(btn) {
  if (!apiReady()) {                     // nút gắn ngay lúc nạp trang (main.js): bấm khi chưa nối được app thì nói thẳng là CHƯA dừng gì + cách dừng khác
    toast("CHƯA dừng được máy nào: giao diện chưa nối được với app\nDừng bằng dòng lệnh: «farm status» xem máy đang chạy, rồi «farm stop <máy>». Nối được rồi thì bấm lại nút này", "bad");
    return;
  }
  if (STOP_ALL_ASKING) { toast(`«Dừng tất cả»: lần bấm trước ${STOP_ALL_ASKING}`, "warn"); return; }
  STOP_ALL_ASKING = "đang đọc trạng thái các máy — hộp hỏi sẽ hiện trong vài giây";
  try { await stopAllNow(btn); } finally { STOP_ALL_ASKING = ""; }
}
// Lỗi của «Dừng tất cả»: ở lại tới khi đóng VÀ ghim trong khung chồng toast, cuộn tới đâu cũng thấy (style.css .toast-pin) — bao nhiêu toast khác tới sau cũng không khuất.
function toastPin(msg) { const t = toast(msg, "bad", 0); if (t && t.classList) t.classList.add("toast-pin"); return t; }
// Báo đúng theo câu trả lời của stop_all ({ok, stopped: số máy}) — không tự điền số máy khi app không nói. `pre` = lời dẫn khi trả lời tới muộn.
function stopAllSaid(r, pre = "") {
  const n = r && r.ok !== false && Number.isInteger(r.stopped) ? r.stopped : null;
  if (n === null) {
    const why = pre + ((r && r.error) || "app trả lời lệnh «Dừng tất cả» nhưng không nói đã dừng máy nào");
    log("■ " + why, "bad");
    toastPin(`${why} — CHƯA chắc các máy đã dừng\nKiểm bằng «farm status»; cần thì «farm stop <máy>» hoặc bấm lại nút này`);
    return;
  }
  log(`■ ${pre}Dừng tất cả (${n} máy)`);
  toast(pre + (n ? `Đã yêu cầu dừng ${n} máy` : "App báo không còn máy nào đang chạy"), n ? "ok" : "", pre ? 10000 : undefined);
}
async function stopAllNow(btn) {
  let st = null;
  try { st = await inTime(API().run_status(), STOP_ALL_WAIT.status); } catch (e) {}
  // Không đọc được (hết giờ / lỗi) thì VẪN hỏi, theo trạng thái biết gần nhất, và nói rõ như vậy — không bao giờ kết luận «không có máy nào chạy».
  const fresh = !!st && st !== NO_REPLY;
  if (!fresh) st = RUN_STATUS;
  const on = Object.keys(st).filter(n => st[n] && st[n].running);
  if (fresh && !on.length) { toast("Không có máy nào đang chạy", ""); return; }
  const list = on.map(n => "• " + n + (whatRuns(st[n]) ? " — " + whatRuns(st[n]) : "")).join("\n");
  const old = fresh ? "" : on.length ? "\n\n⚠️ Danh sách trên theo trạng thái đọc lần gần nhất — app chưa trả lời lần đọc mới."
    : "\n\n⚠️ Theo trạng thái đọc lần gần nhất thì không có máy nào đang chạy, nhưng app chưa trả lời lần đọc mới — có thể đã khác.";
  STOP_ALL_ASKING = "đang chờ bạn trả lời hộp hỏi";
  if (!(await confirmBox(`DỪNG TẤT CẢ ${on.length ? on.length + " " : ""}máy đang chạy?${list ? "\n\n" + list : ""}${old}\n\nKịch bản: kết thúc ngay sau bước đang làm. Máy nhận đơn: làm nốt đơn đang dở rồi dừng.`))) return;
  STOP_ALL_ASKING = "đã gửi lệnh dừng, đang chờ app trả lời";
  busy(btn, true);
  if (btn) btn.disabled = false;         // xoay nhưng KHÔNG khoá: nút khoá thì cú bấm mất tăm, ở đây bấm thêm phải được trả lời (STOP_ALL_ASKING)
  let note = null;
  try {
    const sent = API().stop_all(false), r = await inTime(sent, STOP_ALL_WAIT.stop);
    if (r === NO_REPLY) {
      note = toastPin(`Đã gửi lệnh DỪNG TẤT CẢ nhưng app chưa trả lời sau ${fmtSecs(Math.round(STOP_ALL_WAIT.stop / 1000))} — CHƯA chắc các máy đã dừng\nKiểm bằng «farm status»; cần thì «farm stop <máy>», bấm lại nút này, hoặc đóng app mở lại khi không còn đơn dở`);
      const closeNote = () => { if (note && note._close) note._close(); };
      sent.then(x => { closeNote(); stopAllSaid(x, "(trả lời muộn) "); pollStatus(); }, e => { closeNote(); stopAllSaid({ ok: false, error: "«Dừng tất cả» lỗi: " + e }, "(trả lời muộn) "); });
    } else stopAllSaid(r);
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  busy(btn, false);
  pollStatus();
}

// Máy đang dừng chờ kiểm tra có «Chạy lại» được bằng kịch bản `sc` của nhóm `group` không: chỉ khi nó dừng sau một đơn của CHÍNH kịch bản nhận đơn đó, hoặc
// máy «chưa rõ có giữ đơn khách không» (st.unsure — kịch bản nhận đơn nào cũng hỏi web nạp trước khi chạm iPhone).
function canRerunHeld(st, group, sc) {
  return !!(st && !st.running && st.hold && group && sc && sc.mode === "orders" && (st.unsure || (st.group_id === group.id && st.script_id === sc.id)));
}
async function runMachine(name, scriptId) {       // chạy kịch bản `scriptId` của nhóm đang mở trên MỘT máy («Chạy lại» máy đang dừng chờ kiểm tra)
  if (!GROUP) return;
  const gid = GROUP.id;                                  // chốt trước khi lưu: nhóm đang mở có thể đổi trong lúc chờ lưu
  if (!(await saveToRun())) return;
  try {
    const r = await API().machine_run(gid, name, scriptId);
    applyAdopted(r);
    if (r && r.ok) log(`▶ Chạy máy ${name}`);
    else toast((r && r.error) || "Lỗi không rõ", "bad");
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}
// Câu hỏi của «Dừng NGAY» theo trạng thái máy LÚC NÀY (hai bản: đơn đang TREO sau đăng nhập / đơn đang làm) + mã đơn treo + mã đơn đang làm:
// lời đồng ý chỉ cho đúng đơn đó — máy đã sang đơn khác trong lúc hỏi thì không được bỏ dở đơn mới.
function forceStopAsk(name) {
  const lh = (RUN_STATUS[name] || {}).login_hold;
  const text = lh && lh.can_resume
      ? `Dừng NGAY máy ${name}?\n\nĐơn ${lh.ref || ""} đang TREO «kẹt sau đăng nhập»: máy dừng, đơn VẪN treo trên web, game vẫn ở tài khoản khách (không đăng xuất). Chạy lại kịch bản nhận đơn để máy tiếp tục chờ quản trị.`
      : `Dừng NGAY máy ${name}?\n\nĐơn đang làm sẽ bị bỏ dở:\n• chưa chạm tới bước mua → báo «thất bại (chưa nạp)»\n• đã chạm bước mua → báo «chờ đối soát» để bạn kiểm tra trong game.`;
  return { text, held: lh ? String(lh.job || lh.ref || "") : null, job: String((RUN_STATUS[name] || {}).job || "") };     // đơn đang treo · đơn đang làm
}
async function stopMachine(name, force = false) {
  if (force) {
    const ask = forceStopAsk(name), wasOn = !!(RUN_STATUS[name] || {}).running;
    if (!(await confirmBox(ask.text))) return;
    const now = forceStopAsk(name);
    if (now.text !== ask.text || now.held !== ask.held || now.job !== ask.job || (wasOn && !(RUN_STATUS[name] || {}).running)) {
      toast(`Tình trạng đơn trên máy ${name} đã đổi trong lúc hỏi — CHƯA dừng gì. Xem lại máy rồi bấm lại`, "warn", 10000); return;
    }
  }
  try {
    const r = await API().machine_stop(name, force);
    if (r && r.ok === false) toast(r.error || "Không dừng được", "warn");
    else log(`■ ${force ? "Dừng ngay" : "Dừng"} máy ${name}`);
  } catch (e) { toast("Lỗi: " + e, "bad"); }
  pollStatus();
}

// nhật ký các máy đang nhận đơn: backend đẩy từng dòng về đây
let RUNLOG_LOADED = false;
function showRunLog(e) {
  log(`${e.t} [${e.name}] ${e.text}`, e.kind === "ok" ? "ok" : e.kind === "bad" ? "bad" : "");
}
async function loadRunLog() {
  if (RUNLOG_LOADED) return;
  RUNLOG_LOADED = true;
  try { (await API().run_log() || []).forEach(showRunLog); } catch (e) {}
}

// poll trạng thái chạy khi đang ở tab Nhóm & Kịch bản
let STATUS_TIMER = null;
let RUN_SIG = "";                      // dấu vết trạng thái chạy lần vẽ trước (để khỏi vẽ lại khi không có gì đổi)
async function pollStatus(force = true) {
  const ask = askData();
  let got;
  try { got = await API().run_status() || {}; } catch (e) { return; }
  if (takeData(RUN_DATA, ask)) RUN_STATUS = got;
  else if (!force) return;                               // lượt cũ về muộn: lượt mới hơn đã vẽ rồi (gọi tay thì vẫn vẽ lại như đã hứa, bằng số mới đang có)
  statusAge();
  if (force || tickFree("gateway_sync")) refreshGwSync();
  updateDirty();
  const active = $(".view.active");
  DEVICES.forEach(d => {                                 // trang Thiết bị: «đang chạy {nhóm} · {kịch bản}» theo trạng thái mới nhất
    const st = RUN_STATUS[d.name];
    d.running = !!(st && st.running); d.run_group = d.running ? st.group_name : null; d.run_script = d.running ? st.script_name : null;
    d.paused = d.running && !!st.paused; d.pause_requested = d.running && !!st.pause_requested; d.stopping = d.running && !!st.stopping; d.run_mode = d.running ? st.mode : null;
    d.hold = (st && !st.running && st.hold) || null;
    d.parked = !!(st && st.parked);
    d.login_hold = (st && st.login_hold) || null;                 // đơn TREO «kẹt sau đăng nhập» (bộ nút: ô «Tiếp tục từ bước…»)
  });
  // Chỉ vẽ lại khi trạng thái chạy THẬT SỰ đổi: vẽ lại mỗi 2,5 giây làm mất con trỏ / nuốt cú bấm đang dở
  const sig = JSON.stringify(Object.keys(RUN_STATUS).sort().map(n => { const x = RUN_STATUS[n]; return [n, x.running, x.paused, x.pause_requested, x.stopping, x.group_id, x.script_id, x.status, x.last_msg, x.hold, x.parked, x.counts,
                                                                                         x.login_hold ? [x.login_hold.step, x.login_hold.state, x.login_hold.can_resume, x.login_hold.steps, x.login_hold.manual, x.login_hold.remote] : null]; }));
  const changed = sig !== RUN_SIG || force;
  RUN_SIG = sig;
  if (active && active.id === "view-flows") paintProgress();     // tiến độ từng bước: mỗi nhịp, chỉ đổi lớp CSS / dải tiến độ (không vẽ lại lộ trình)
  if (!changed) return;
  if (active && active.id === "view-devices") { renderDevices(); renderIOS(); }
  if (active && active.id === "view-flows") {
    if (GROUP_PAGE !== "detail") renderGroupCards();
    else if (GROUP_SUB === "script") renderScriptMachines();
    else { renderMembers(); renderScripts(); }
  }
}
function statusAge() {                                   // «Dữ liệu lúc…» ở đầu trang đang mở («Nhóm & Kịch bản» / «Thiết bị»)
  const view = $(".view.active");
  if (view && STATUS_TIMER) dataAge(RUN_DATA, view.id, (note) => view.prepend(note));
}
function startStatusPoll() {
  if (STATUS_TIMER) return;
  pollStatus();
  STATUS_TIMER = setInterval(() => { statusAge(); if (tickFree("run_status")) pollStatus(false); }, 2500);     // định kỳ: lệnh trước chưa về thì chờ, chỉ vẽ lại khi có thay đổi; gọi tay (sau một cú bấm) thì luôn vẽ lại
}
function stopStatusPoll() {
  if (STATUS_TIMER) { clearInterval(STATUS_TIMER); STATUS_TIMER = null; }
}
