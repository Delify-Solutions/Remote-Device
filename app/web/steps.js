// steps.js — CÁC BƯỚC của một kịch bản: mỗi loại bước viết thành một câu đọc được (stepSentence), nhãn + biểu tượng của từng loại, bước
// «nếu thấy chữ … thì bấm …», rồi cả danh sách vẽ thành LỘ TRÌNH — mỗi bước một trạm, kèm ảnh mẫu và các nút thử / sửa / xoá của bước đó.
// Thêm / sửa bước (bảng chọn hành động, hộp thoại hỏi tham số) và chạy thử cả kịch bản: stepedit.js.

/* =========================================================
   FLOWS — step builder
   ========================================================= */
function stepText(s) {
  switch (s.type) {
    case "tap": return `(${s.x}, ${s.y})`;
    case "tap_text": return `“${s.text}”` + (s.near ? ` + “${s.near}”` : "") + (Number(s.timeout) > 0 ? ` (chờ ${Number(s.timeout)}s)` : "");
    case "tap_image": return `vùng ảnh ${Number(s.w) || "?"}×${Number(s.h) || "?"}` + (Number(s.timeout) > 0 ? ` (chờ ${Number(s.timeout)}s)` : "");
    case "tap_if": return ifCases(s).map(k => `“${k.text}” → ${ifKey(k) ? "phím " + ifKey(k) : ifAt(k) ? `(${ifAt(k).join(", ")})` : `“${k.tap || k.text}”`}`).join("; ") + ` (${s.timeout || 0}s)`;
    case "type": return `“${s.text}”`;
    case "key": return s.name;
    case "combo": return s.keys;
    case "launch": return s.app + (isOn(s.fresh) ? " (mở mới)" : "");
    case "home": return "màn hình chính";
    case "wait": return s.seconds + "s";
    case "wait_text": return `“${s.text}” (${s.timeout || 15}s)`;
    case "assert_text": return `“${s.text}”` + (s.near ? ` + “${s.near}”` : "");
    case "swipe": return s.dir ? (SWIPE_DIR[s.dir] || s.dir) : `(${s.x1}, ${s.y1}) → (${s.x2}, ${s.y2})`;
    case "hold": return `(${s.x}, ${s.y}) · ${s.seconds || 1}s`;
    case "hold_text": return `“${s.text}” · ${s.seconds || 1}s`;
    default: return "";
  }
}
const SWIPE_DIR = { left: "sang trái (trang sau)", right: "sang phải (trang trước)", up: "lên (cuộn xuống dưới)", down: "xuống (cuộn lên trên)" };
const STEP_LABEL = {
  tap: "Tap", tap_text: "Tap chữ", tap_image: "Bấm vào", tap_if: "Nếu thấy thì bấm", type: "Gõ", key: "Phím", combo: "Tổ hợp",
  launch: "Mở app", home: "Home", wait: "Chờ", wait_text: "Chờ chữ", assert_text: "Kiểm chữ",
  swipe: "Vuốt", hold: "Bấm giữ", hold_text: "Giữ chữ",
};

// Loại bước → [nhóm (màu biểu tượng), biểu tượng]. Nhóm: touch = chạm · key = bàn phím · app = ứng dụng · wait = chờ và kiểm.
const STEP_KIND = {
  tap: ["touch", "tabler-pointer"], tap_text: ["touch", "tabler-hand-finger"], hold: ["touch", "tabler-hand-stop"],
  hold_text: ["touch", "tabler-hand-stop"], swipe: ["touch", "tabler-hand-move"], tap_if: ["touch", "tabler-arrows-split"],
  tap_image: ["touch", "tabler-photo-search"],
  type: ["key", "tabler-keyboard"], key: ["key", "tabler-keyboard"], combo: ["key", "tabler-command"],
  launch: ["app", "tabler-apps"], home: ["app", "tabler-home"],
  wait: ["wait", "tabler-clock"], wait_text: ["wait", "tabler-eye"], assert_text: ["wait", "tabler-checks"],
};
function stepKind(type) {                    // (hasOwnProperty: loại bước lạ trùng tên thuộc tính có sẵn của Object — «constructor»… — không làm hỏng trang)
  return Object.prototype.hasOwnProperty.call(STEP_KIND, type) ? STEP_KIND[type] : ["", "tabler-point"];
}
// Phần do người dùng nhập của một bước: in đậm; {{biến}} thành nhãn riêng để thấy ngay chỗ nào lấy dữ liệu.
// Trường bật/tắt của bước (clear, fresh…) — CÙNG luật với stepexec._truthy: true / 1 / "1" / "true" / "yes" là bật, còn lại (kể cả "false", "0") là tắt
function isOn(v) {
  return v === true || v === 1 || (typeof v === "string" && ["1", "true", "yes"].includes(v.trim().toLowerCase()));
}
function stepVal(v) {
  return `<b>${esc(String(v ?? "")).replace(/\{\{\s*([A-Za-z0-9_.]+)\s*\}\}/g, "<code>{{$1}}</code>")}</b>`;
}
// Ô «giống tối thiểu (%)» của bước «bấm vào vùng ảnh» → số phần trăm 50…99. Trống / không phải số / số âm → 90 (mặc định); gõ kiểu 0.8 → 80.
function parseImageMin(raw) {
  let pm = parseFloat(raw);
  if (!(pm > 0)) pm = 90;
  else if (pm <= 1) pm *= 100;
  return Math.round(Math.min(99, Math.max(50, pm)));
}
// Ảnh mẫu của bước «bấm vào vùng ảnh» (PNG base64) → địa chỉ `data:` để hiện lên trang; không đúng dạng base64 → "" (không đưa chuỗi lạ vào trang).
function imageSrc(b64) {
  return typeof b64 === "string" && b64.length <= 1200000 && /^[A-Za-z0-9+/]+={0,2}$/.test(b64) ? "data:image/png;base64," + b64 : "";
}
// Một bước viết thành MỘT CÂU đọc được: «Bấm vào chữ «Mua»», «Chờ thấy chữ «Shop» tối đa 15 giây». Bước MỐC TIỀN (`money: true`) có thêm chú thích.
function stepSentence(s) {
  const m = moneyNote(s);
  return stepSentenceBase(s) + (m ? ` <span class="flow-dim">${esc(m.slice(3))}</span>` : "");
}
function stepSentenceBase(s) {
  const dim = (t) => ` <span class="flow-dim">${esc(t)}</span>`;
  switch (s.type) {
    case "tap": return `Bấm tại ${stepVal(`(${s.x}, ${s.y})`)}` + (shotNote(s.shot) ? dim(shotNote(s.shot).slice(3)) : "");
    case "tap_text": return `Bấm vào chữ ${stepVal(`«${s.text}»`)}${cardText(s)}${Number(s.timeout) > 0 && !sheetNote(s) ? dim(`chờ tối đa ${Number(s.timeout)} giây`) : ""}`
      + (sheetNote(s) ? dim(sheetNote(s).slice(3)) : "")
      + (imageSrc(s.image) ? `<br>Hoặc thấy hình <img class="flow-thumb" src="${imageSrc(s.image)}" alt="hình mẫu"> thì bấm vào hình` : "")
      + (IF_KEYS.includes(s.else_key) ? dim(`không thấy thì nhấn phím ${s.else_key}`) : "");
    case "tap_image": {                                                // hình cần bấm hiện ngay trong câu
      const src = imageSrc(s.image);
      return `Bấm vào hình ${src ? `<img class="flow-thumb" src="${src}" alt="vùng ảnh cần bấm">` : stepVal("(ảnh không đọc được)")}`
        + (Number(s.timeout) > 0 ? dim(`chờ tối đa ${Number(s.timeout)} giây`) : "");
    }
    case "tap_if":                                                     // mỗi trường hợp một dòng: «Nếu thấy chữ A thì bấm B»
      return ifCases(s).map(k => `Nếu thấy chữ ${stepVal(`«${k.text}»`)} thì ` + (ifKey(k) ? `nhấn phím ${stepVal(ifKey(k))}`
        : ifAt(k) ? `bấm tại ${stepVal(`(${ifAt(k)[0]}, ${ifAt(k)[1]})`)}` : `bấm ${stepVal(`«${k.tap || k.text}»`)}`)
        + (ifThenKey(k) ? ` (bấm không ăn thì nhấn phím ${stepVal(ifThenKey(k))})` : "")
        + (scrollNote(k) ? dim(scrollNote(k).slice(3)) : "")
        + (shotNote(k.shot || s.shot) ? dim(shotNote(k.shot || s.shot).slice(3)) : "")).join("<br>")
        // `image` của bước: chữ không đọc được (vd trang tiếng Nhật) thì nhận bằng hình rồi bấm vào hình — xem stepexec «tap_if»
        + (imageSrc(s.image) ? `<br>Hoặc thấy hình <img class="flow-thumb" src="${imageSrc(s.image)}" alt="hình mẫu"> thì bấm vào hình` : "")
        + dim((ifCases(s).length > 1 ? "không thấy gì thì bỏ qua · " : "") + (Number(s.timeout) > 0 ? `chờ tối đa ${s.timeout} giây` : "xem một lần")
              + (s.until ? ` · xong khi thấy «${s.until}»` : "") + (s.until && Number(s.ai_after) > 0 ? ` · chờ quá ${Number(s.ai_after)} giây thì hỏi AI` : ""));
    case "type": return (isOn(s.clear) ? "Xoá ô rồi gõ " : "Gõ ") + stepVal(`«${s.text}»`) + (Number(s.gap) > 0 ? dim(`từng ký tự, cách nhau ${Number(s.gap)} giây`) : "");   // có ngoặc: thấy được cả chữ rỗng / khoảng trắng ở đầu, cuối
    case "key": return `Nhấn phím ${stepVal(s.name)}`;
    case "combo": return `Nhấn tổ hợp ${stepVal(s.keys)}`;
    case "launch": return `Mở app ${stepVal(s.app)}` + (isOn(s.fresh) ? dim("tắt hẳn rồi mở mới") : "");
    case "home": return "Về màn hình chính";
    case "wait": return `Chờ ${stepVal(`${s.seconds} giây`)}`;
    case "wait_text": return `Chờ thấy chữ ${stepVal(`«${s.text}»`)}${typeof s.with === "string" && s.with.trim() ? ` cùng ${stepVal(`«${s.with.trim()}»`)}` : ""}${dim((isOn(s.word) ? "trọn từ · " : "") +`tối đa ${s.timeout || 15} giây` + (Number(s.ai_after) > 0 ? ` · chờ quá ${Number(s.ai_after)} giây thì hỏi AI` : ""))}`;
    case "assert_text": return `Kiểm có chữ ${stepVal(`«${s.text}»`)}${cardText(s)}`;
    case "swipe": return s.dir ? `Vuốt ${stepVal(SWIPE_DIR[s.dir] || s.dir)}` : `Vuốt từ ${stepVal(`(${s.x1}, ${s.y1})`)} tới ${stepVal(`(${s.x2}, ${s.y2})`)}`;
    case "hold": return `Bấm giữ tại ${stepVal(`(${s.x}, ${s.y})`)}${dim(`trong ${s.seconds || 1} giây`)}`;
    case "hold_text": return `Bấm giữ vào chữ ${stepVal(`«${s.text}»`)}${dim(`trong ${s.seconds || 1} giây` + (Number(s.timeout) > 0 ? ` · chờ chữ tối đa ${Number(s.timeout)} giây` : ""))}`;
    default: return `${esc(STEP_LABEL[s.type] || s.type)} ${stepVal(stepText(s))}`;
  }
}

// Bước «nếu thấy chữ … thì bấm …»: danh sách trường hợp [{text, tap}] — bước ghi `cases` (nhiều) hoặc `text` / `tap` (một).
function ifCases(s) {
  const cs = Array.isArray(s.cases) ? s.cases.filter(k => k && typeof k === "object") : [];
  return cs.length ? cs : [{ text: s.text, tap: s.tap, key: s.key, at: s.at, then_key: s.then_key, shot: s.shot, scroll: s.scroll, scroll_max: s.scroll_max,
                             exact: s.exact, check: s.check, tap_retry: s.tap_retry, repeat: s.repeat, repeat_gap: s.repeat_gap }];
}
// phím dùng được ở trường hợp «thì nhấn phím» (hộp thoại không nhận cú bấm của con trỏ)
const IF_KEYS = ["esc", "enter", "tab", "back", "space"];
function ifKey(k) {                      // phím hợp lệ của một trường hợp, hoặc "" (dữ liệu lạ không được đưa vào trang)
  const v = String((k && k.key) || "").trim().toLowerCase();
  return IF_KEYS.includes(v) ? v : "";
}
function ifThenKey(k) {                  // «bấm không ăn thì nhấn phím …» của trường hợp bấm (then_key), hoặc ""
  const v = String((k && k.then_key) || "").trim().toLowerCase();
  return !ifKey(k) && IF_KEYS.includes(v) ? v : "";
}
// Người dùng gõ mỗi dòng một trường hợp: «thấy chữ gì => bấm chữ gì» (bỏ «=> …» thì bấm chính chữ đó; cũng nhận «->» và «→»).
// «=> phím esc» (hoặc «=> key esc»): NHẤN PHÍM thay cho bấm — cho hộp thoại không nhận cú bấm của con trỏ (vd iOS hỏi «lưu mật khẩu»).
// «=> Always Require | phím enter»: bấm như thường, bấm rồi mà hộp thoại VẪN còn thì lần sau nhấn phím đó (then_key).
function parseIfCases(text) {
  const out = [];
  String(text || "").split(/\r?\n/).forEach(line => {
    const m = /^(.*?)(?:=>|->|→)(.*)$/.exec(line);
    const seen = (m ? m[1] : line).trim();
    let tap = m ? m[2].trim() : "", thenKey = "";
    const tk = /^(.*?)\s*\|\s*(?:phím|phim|key)\s+([a-z]+)$/i.exec(tap);
    if (tk && IF_KEYS.includes(tk[2].toLowerCase())) { tap = tk[1].trim(); thenKey = tk[2].toLowerCase(); }
    if (!seen) return;
    const one = { text: seen };
    const k = /^(?:phím|phim|key)\s+([a-z]+)$/i.exec(tap);
    const xy = /^@\s*(\d{1,4})\s*[,; ]\s*(\d{1,4})$/.exec(tap);         // «=> @667,571»: bấm tại toạ độ (nút không đọc được chữ)
    if (k && IF_KEYS.includes(k[1].toLowerCase())) one.key = k[1].toLowerCase();
    else if (xy) one.at = [Number(xy[1]), Number(xy[2])];
    else if (tap && tap !== seen) one.tap = tap;
    if (thenKey && !one.key) one.then_key = thenKey;
    out.push(one);
  });
  return out.slice(0, 12);
}
// Sửa bước «nếu thấy chữ … thì bấm» bằng ô chữ (parseIfCases) không có chỗ cho ẢNH BẰNG CHỨNG (`shot` — tool chụp màn hình trước khi bấm, làm
// ảnh của đơn): trường hợp mới cùng chữ «thấy» với một trường hợp cũ giữ lại `shot` của nó — sửa dòng khác không làm mất ảnh của đơn.
// Cùng cách đó giữ «lướt trong hộp tìm nút» (`scroll` + `scroll_max`, nút nằm cuối nội dung dài của hộp — xem stepexec.scroll_tap).
const IF_SCROLL = ["up", "down", "left", "right"];
// Trần «bấm lại» của một trường hợp — PHẢI bằng stepexec.IF_REPEAT_MAX (test_ui_steps.py so hai bên): thấp hơn thì chỉ mở bước ra rồi lưu là mất số đang ghi
// (hộp «konami.net»: 20). Giai đoạn mua có trần riêng thấp hơn, bộ chạy tự áp (IF_REPEAT_BUY).
const IF_REPEAT_MAX = 20;
function keepCaseShots(cases, old) {
  const extras = {};
  (Array.isArray(old) ? old : []).forEach(k => {
    if (!k || !k.text || Object.hasOwn(extras, String(k.text))) return;
    const e = {};
    const v = typeof k.shot === "string" ? k.shot.trim().toLowerCase() : "";
    if (/^[a-z][a-z0-9_]{0,19}$/.test(v)) e.shot = v;
    const sc = typeof k.scroll === "string" ? k.scroll.trim().toLowerCase() : "";
    if (IF_SCROLL.includes(sc)) {
      e.scroll = sc;
      const n = parseInt(k.scroll_max);
      if (Number.isFinite(n)) e.scroll_max = Math.max(1, Math.min(20, n));
    }
    if (k.exact === true) e.exact = true;                // chữ nút khớp NGUYÊN DÒNG («Show» ≠ «Don't Show»)
    if (typeof k.check === "string" && k.check.trim()) {  // tích ô bên trái dòng chữ đó rồi mới bấm nút (+ số lần bấm lại ô tích khi không ăn)
      e.check = k.check.trim().slice(0, 120);
      const t = parseInt(k.tap_retry);
      if (Number.isFinite(t)) e.tap_retry = Math.max(0, Math.min(5, t));
    }
    // «bấm lại» RIÊNG của trường hợp (`repeat` lần, cách nhau `repeat_gap` giây — hộp hệ thống có lúc không nhận cú bấm, xem stepexec.case_repeat)
    const rp = parseInt(k.repeat), rg = parseFloat(k.repeat_gap);
    if (rp >= 1) e.repeat = Math.min(IF_REPEAT_MAX, rp);
    if (rg > 0) e.repeat_gap = Math.min(30, rg);
    extras[String(k.text)] = e;
  });
  (cases || []).forEach(k => {
    const e = Object.hasOwn(extras, k.text) ? extras[k.text] : null;
    if (!e) return;
    if (e.shot) k.shot = e.shot;
    if (e.repeat) k.repeat = e.repeat;
    if (e.repeat_gap) k.repeat_gap = e.repeat_gap;
    if (e.scroll && !k.key && !k.at) { k.scroll = e.scroll; if (e.scroll_max) k.scroll_max = e.scroll_max; }
    if (e.exact && !k.key && !k.at) k.exact = true;
    if (e.check && !k.key && !k.at) { k.check = e.check; if (e.tap_retry !== undefined) k.tap_retry = e.tap_retry; }
  });
  return cases;
}
function scrollNote(k) {                 // «· lướt lên tìm nút (tối đa 8 lần) · tích ô «…»» trong câu mô tả trường hợp; dữ liệu lạ chỉ in đã thoát
  const sc = k && typeof k.scroll === "string" ? k.scroll.trim().toLowerCase() : "";
  const n = parseInt(k && k.scroll_max);
  const s1 = IF_SCROLL.includes(sc) ? ` · lướt ${({ up: "lên", down: "xuống", left: "sang trái", right: "sang phải" })[sc]} trong hộp tìm nút (tối đa ${Number.isFinite(n) ? Math.max(1, Math.min(20, n)) : 8} lần)` : "";
  const ck = k && typeof k.check === "string" ? k.check.trim() : "";
  const t = parseInt(k && k.tap_retry);
  const s2 = ck ? ` · tích ô bên trái «${ck}» trước (không ăn thì bấm lại tối đa ${Number.isFinite(t) ? Math.max(0, Math.min(5, t)) : 3} lần)` : "";
  const rp = parseInt(k && k.repeat), rg = parseFloat(k && k.repeat_gap);
  const s3 = rp >= 1 ? ` · hộp chưa đóng thì bấm lại (tối đa ${Math.min(IF_REPEAT_MAX, rp)} lần${rg > 0 ? `, cách nhau ${Math.min(30, rg)} giây` : ""})` : "";
  return s1 + s2 + s3;
}
// Bước «bấm vào chữ» của BẢNG MUA hệ thống (`sheet` — xem stepexec.sheet_tap): «· chỉ bấm khi bảng «App Store» đủ … · chờ «…» … bấm lại …».
// Số lạ / ngoài giới hạn hiện theo đúng giới hạn tool dùng; chữ lạ chỉ in đã thoát (bên gọi bọc dim()).
function sheetNote(s) {
  const a = s && typeof s.sheet === "string" ? s.sheet.trim() : "";
  if (!a) return "";
  const num = (v, d, lo, hi) => { const n = parseFloat(v); return Number.isFinite(n) ? Math.max(lo, Math.min(hi, n)) : d; };
  const p = typeof s.price === "string" && s.price.trim() ? ` + đúng giá «${s.price.trim()}»` : "";
  const c = typeof s.confirm === "string" ? s.confirm.trim() : "";
  const r = c ? Math.max(0, Math.min(2, parseInt(s.retry) || 0)) : 0;
  return ` · chỉ bấm khi bảng «${a}» đủ (nút nguyên dòng${p}) và đứng yên — chờ bảng tối đa ${num(s.sheet_wait, 90, 0, 180)} giây`
    + (c ? ` · bấm xong chờ «${c}» tối đa ${num(s.confirm_wait, 50, 0, 120)} giây` + (r ? `; bảng vẫn y nguyên sau ${num(s.retry_after, 8, 5, 600)} giây thì bấm lại (tối đa ${r} lần)` : "") : "");
}
function moneyNote(s) {                    // «· MỐC TIỀN …» — bước `money: true` (jobflow: báo «đang mua» + ghi sổ ngay trước cú chạm có thể trừ tiền)
  return s && s.money === true ? " · MỐC TIỀN: ngay trước cú bấm này tool báo «đang mua»; lỗi trước đó là thất bại thường, từ đây lỗi là đối soát" : "";
}
function shotNote(v) {                   // «· chụp ảnh «login»» trong câu mô tả bước; dữ liệu lạ không được in ra
  const t = typeof v === "string" ? v.trim().toLowerCase() : "";
  return /^[a-z][a-z0-9_]{0,19}$/.test(t) ? ` · chụp ảnh «${t}» cho đơn` : "";
}
function ifAt(k) {                       // toạ độ hợp lệ của trường hợp «bấm tại», hoặc null
  const a = k && k.at;
  return Array.isArray(a) && a.length === 2 && a.every(v => Number.isInteger(v) && v >= 0 && v < 10000) ? a : null;
}
function ifCaseLine(k) {                 // một trường hợp viết lại thành một dòng của ô nhập (ngược với parseIfCases)
  const then = ifThenKey(k) ? ` | phím ${ifThenKey(k)}` : "";
  return ifKey(k) ? `${k.text} => phím ${ifKey(k)}` : ifAt(k) ? `${k.text} => @${ifAt(k)[0]},${ifAt(k)[1]}${then}`
    : (k.tap && k.tap !== k.text) ? `${k.text} => ${k.tap}${then}` : then ? `${k.text} => ${k.text}${then}` : `${k.text}`;
}

let STEP_RES = new WeakMap();        // bước (đối tượng) → {ok, msg} của lần thử gần nhất. Sửa bước tạo đối tượng mới nên kết quả cũ tự mất.
let ADD_TO = null;                   // bảng chọn hành động đang mở để thêm vào đâu: {list, at} (at = null: cuối danh sách)
let PICK_TO = null;                  // lần bấm lên ảnh kế tiếp chèn bước chạm vào đâu: {list, after} — ngay SAU bước `after` (đối tượng bước; null = đầu danh sách)

function updateDirty() {
  const el = $("#ed-dirty");
  if (el) el.hidden = !(GROUP_PAGE === "detail" && GROUP_SUB === "script" && groupDirty());
}

// Các bước vẽ thành LỘ TRÌNH: mỗi bước là một trạm đánh số trên đường ray; thử xong thì trạm đổi màu (xanh = được, đỏ = trượt) kèm lời báo.
// Kịch bản nhận đơn: hai trạm đầu là việc của web nạp (chờ đơn, giữ chỗ), rồi tới từng giai đoạn của đơn; trạm «báo kết quả» nằm trước giai đoạn kết thúc.
function renderSteps() {
  const ol = $("#steps"), pal = $("#step-palette"), sc = scriptOrders(), lists = flowLists();
  closePalette();                                                 // bảng chọn có thể đang nằm trong một <li> sắp bị vẽ lại → đưa về chỗ cũ trước
  ol.innerHTML = "";
  const total = lists.reduce((n, l) => n + l.steps.length, 0);
  let no = 0;                                                     // số thứ tự trạm, đếm xuyên suốt cả lộ trình
  $("#steps-empty").hidden = total > 0 || !!sc;
  $("#step-count").textContent = total ? String(total) : "";
  $("#step-add-label").textContent = total ? "Thêm bước" : "Thêm bước đầu tiên";
  $("#flow-add").hidden = !!sc;                                   // kịch bản nhận đơn: mỗi giai đoạn có nút thêm bước riêng…
  $("#btn-flow-test").hidden = !!sc;                              // …và nút thử riêng (không «chạy thử» một mạch qua cả bước mua)
  if (sc) { ol.appendChild(fixedStation(++no, "wait")); ol.appendChild(fixedStation(++no, "hold")); }
  lists.forEach(l => {
    let slot = null;
    if (sc) { const head = sectionHead(l); ol.appendChild(head.li); slot = head.slot; }
    l.steps.forEach((s, i) => ol.appendChild(stepItem(l, s, i, ++no)));
    if (sc) {
      ol.appendChild(slot);                                       // chỗ đặt bảng chọn khi bấm «Thêm bước» của giai đoạn (cuối giai đoạn)
      if (l.key === "after") ol.appendChild(fixedStation(++no, "result"));
    }
  });
  if (!sc && !total && pal) { pal.hidden = false; $("#btn-step-add").setAttribute("aria-expanded", "true"); }   // kịch bản trống: mở sẵn bảng chọn
  renderOrdersUi();                                               // (kịch bản nhận đơn: trạm chọn pool + dòng «còn thiếu gì»; ngoài ra thì ẩn)
  updateDirty();
  paintProgress();
}

function fixedStation(no, kind) {      // trạm do TOOL tự làm với web nạp — không phải bước bấm trên máy nên không sửa / xoá được
  const [icon, title, note] = {
    wait: ["tabler-hourglass", "Chờ đơn từ web nạp", "Máy đứng chờ. Cứ vài giây tool hỏi web nạp một lần xem pool này có đơn không."],
    hold: ["tabler-lock", "Giữ chỗ cho máy", "Web nạp giao đơn cho đúng một máy. Từ lúc này shop không huỷ đơn được nữa."],
    result: ["tabler-send", "Báo kết quả cho web nạp", "Tool tự gửi ảnh bill và kết quả. Không chắc đã nạp hay chưa thì đơn chuyển đối soát và máy dừng chờ kiểm tra."],
  }[kind];
  const li = document.createElement("li");
  li.className = "flow-step flow-fixed";
  li.innerHTML = `<span class="flow-node" aria-hidden="true">${no}</span>
    <div class="flow-body">
      <div class="flow-line"><i class="ti ${icon} flow-ico"></i><span class="flow-text">${esc(title)}</span></div>
      ${kind === "wait" ? `<div class="flow-pool"><label class="flow-dim" for="flow-pool">của pool</label><select id="flow-pool" class="form-select form-select-sm"></select><span id="flow-pool-note"></span></div>` : ""}
      <div class="flow-note">${esc(note)}</div>
    </div>`;
  return li;
}

function sectionHead(l) {              // đầu mỗi giai đoạn của đơn: tên + tình trạng + «Thêm bước» / «Thử»
  const n = l.steps.length;
  const state = n ? `<span class="flow-dim">${n} bước</span>`
    : l.required ? `<span class="text-danger">bắt buộc, chưa có bước nào</span>`
    : `<span class="flow-dim">${l.key === "otp" ? "để trống thì tool gõ mã rồi nhấn Enter" : "chưa có bước (bỏ qua giai đoạn này)"}</span>`;
  const li = document.createElement("li");
  li.className = "flow-sec";
  li.innerHTML = `<div class="flow-sec-row"><span class="flow-sec-title" title="${esc(l.help)}">${esc(l.label)}</span>${state}
      <span class="flow-sec-acts">
        ${n ? `<button class="flow-sec-btn" data-op="test" data-busykey="phase:${esc(EDIT_SID)}:${esc(l.key)}" title="Chạy thử các bước của giai đoạn này trên máy đang chọn"><i class="ti tabler-player-play"></i>Thử</button>` : ""}
        <button class="flow-sec-btn" data-op="add" title="Thêm một bước vào cuối giai đoạn «${esc(l.label)}»"><i class="ti tabler-plus"></i>Thêm bước</button>
      </span></div>
    ${n ? "" : `<div class="flow-sec-help">${esc(l.help)}</div>`}`;        // đã có bước thì thôi lời dẫn (rê chuột vào tên giai đoạn vẫn xem được)
  const slot = document.createElement("li");
  slot.className = "flow-slot";
  $('[data-op=add]', li).onclick = () => openPalette({ list: l.steps, at: null }, slot);
  const t = $('[data-op=test]', li);
  if (t) t.onclick = (e) => testPhase(l, e.currentTarget);
  return { li, slot };
}

// Bước THAO TÁC được kiểm màn hình trước khi làm (khớp screencheck.CHECK_TYPES ở backend)
const SCREEN_TYPES = ["tap", "tap_text", "tap_image", "hold", "hold_text", "type", "key", "combo", "swipe"];
const screenOn = (s) => !!(s.screen && s.screen_check !== false);

// Lượt chạy thử trả về ẢNH MẪU (màn hình ngay trước bước) cho các bước thao tác: bước nào chưa có ảnh mẫu thì gắn vào.
// Có bước mới được gắn → kịch bản có thay đổi chưa lưu.
function adoptScreens(steps, results) {
  let n = 0;
  (results || []).forEach(x => {
    const st = steps && steps[x.i];
    if (st && x.ok && x.screen && !st.screen && SCREEN_TYPES.includes(st.type)) { st.screen = x.screen; n++; }
  });
  if (n) { log(`   📷 đã lưu ảnh mẫu cho ${n} bước — bấm «Lưu» để giữ`, "ok"); updateDirty(); }
  return n;
}

// Ảnh mẫu của một bước: xem, chụp lại từ máy đang chọn, xoá, bật / tắt «kiểm màn hình trước khi làm».
async function screenPrompt(s) {
  const has = !!s.screen;
  const r = await askForm("Ảnh mẫu của bước",
    has ? `Trước khi làm bước này, tool so màn hình với ảnh mẫu (theo chữ trên màn hình; ít chữ thì theo hình). Khác thì chờ ${8} giây, vẫn khác thì xử lý màn hình lạ (AI) hoặc tạm dừng máy chờ admin.`
        : "Bước này chưa có ảnh mẫu nên chưa được kiểm màn hình. Ảnh mẫu tự có khi «Chạy thử» bước thành công, hoặc chụp ngay màn hình của máy đang chọn.", [
    ...(has ? [{ type: "image", alt: "Ảnh mẫu của bước", src: /^[A-Za-z0-9+/=]+$/.test(String(s.screen.img || "")) ? "data:image/jpeg;base64," + s.screen.img : "" }] : []),
    { key: "act", type: "select", label: "Ảnh mẫu", value: "keep", options: [
      { value: "keep", label: has ? "Giữ ảnh mẫu này" : "Chưa có — để vậy" },
      { value: "shot", label: "Chụp lại từ màn hình máy đang chọn" + (SEL ? ` (${SEL})` : " — chưa chọn máy") },
      ...(has ? [{ value: "del", label: "Xoá ảnh mẫu (bước này không kiểm màn hình nữa)" }] : [])] },
    ...(has ? [{ key: "check", type: "select", label: "Kiểm màn hình trước khi làm bước", value: s.screen_check === false ? "0" : "1",
                 options: [{ value: "1", label: "Có" }, { value: "0", label: "Không (giữ ảnh mẫu nhưng không kiểm)" }] }] : []),
  ]);
  if (!r || stepLost(null, s)) return;
  if (r.act === "shot") {
    if (!SEL) { toast("Chọn máy ở khung màn hình trước", "warn"); return; }
    try {
      const res = await API().screen_capture(SEL);
      if (!res || !res.ok) { toast("Không chụp được: " + ((res && res.error) || "?"), "bad"); return; }
      if (stepLost(null, s)) return;
      s.screen = res.screen;
      toast(`Đã chụp ảnh mẫu (${res.screen.texts.length} dòng chữ)`, "ok");
    } catch (e) { toast("Lỗi: " + e, "bad"); return; }
  } else if (r.act === "del") { delete s.screen; delete s.screen_check; }
  if (s.screen && r.check === "0") s.screen_check = false; else delete s.screen_check;
  renderSteps(); updateDirty();
}

// Hộp sửa / thêm bước vừa đóng: danh sách `list` (và bước `s`, nếu có) còn là cái ĐANG HIỆN không — lưu xong / nhóm nạp lại trong lúc hộp mở là cả danh sách bị
// thay bằng bản mới, ghi vào bản cũ thì mất tăm. Mất chỗ → báo rõ + true.
function stepLost(list, s) {
  if (flowLists().some(l => (!list || l.steps === list) && (!s || l.steps.includes(s)))) return false;
  toast(`${s ? "Bước vừa bị thay" : "Danh sách bước vừa được nạp lại"} trong lúc sửa — thay đổi CHƯA được ghi, mở lại ${s ? "bước để sửa" : "bảng «Thêm bước» để thêm"}`, "warn", 15000);
  return true;
}

function stepItem(l, s, i, no) {
  const list = l.steps;
  const [kind, icon] = stepKind(s.type);
  const res = STEP_RES.get(s);
  const editable = s.type !== "home";
  const fromOk = !!progScript();                          // kịch bản 1 lần / lặp: chạy từ bước này + tô tiến độ của máy đang chạy
  const li = document.createElement("li");
  li.className = "flow-step" + (kind ? " k-" + kind : "") + (HOLDS.has(stepKey(s)) ? " is-run" : res ? (res.ok ? " is-ok" : " is-bad") : "");
  if (fromOk) li.dataset.si = String(i);
  li.innerHTML = `
    <span class="flow-node" aria-hidden="true">${res ? `<i class="ti ${res.ok ? "tabler-check" : "tabler-x"}"></i>` : no}</span>
    <div class="flow-body" ${editable ? `data-op="edit" role="button" tabindex="0" title="Bấm để sửa bước này"` : `style="cursor:default"`}>
      <div class="flow-line"><i class="ti ${icon} flow-ico"></i><span class="flow-text">${stepSentence(s)}${s.optional ? `<span class="flow-tag">bỏ qua nếu lỗi</span>` : ""}</span></div>
      ${res && res.msg ? `<div class="flow-result">${esc(res.msg)}</div>` : ""}
    </div>
    <div class="flow-ops">
      <button data-op="test" data-busykey="${stepKey(s)}" title="Chạy thử bước này" aria-label="Chạy thử bước ${no}"><i class="ti tabler-player-play"></i></button>
      ${fromOk ? `<button data-op="from" title="Chạy kịch bản trên máy đang chọn, BẮT ĐẦU từ bước này (bỏ qua các bước trước)" aria-label="Chạy kịch bản từ bước ${no}"><i class="ti tabler-player-track-next"></i></button>` : ""}
      ${SCREEN_TYPES.includes(s.type) ? `<button data-op="screen" class="${screenOn(s) ? "on" : ""}" title="${s.screen ? (screenOn(s) ? "Có ảnh mẫu — kiểm màn hình trước khi làm" : "Có ảnh mẫu nhưng đang TẮT kiểm màn hình") : "Chưa có ảnh mẫu (chạy thử bước thành công để tự có)"}" aria-label="Bước ${no}: ảnh mẫu"><i class="ti ${s.screen ? "tabler-photo-check" : "tabler-photo"}"></i></button>` : ""}
      <button data-op="opt" class="${s.optional ? "on" : ""}" aria-pressed="${s.optional ? "true" : "false"}" title="Bỏ qua nếu lỗi: bước này trượt (vd không thấy chữ) thì vẫn chạy tiếp bước sau" aria-label="Bước ${no}: bỏ qua nếu lỗi"><i class="ti tabler-arrow-forward-up"></i></button>
      <button data-op="up" title="Đưa lên" aria-label="Đưa bước ${no} lên" ${i === 0 ? "disabled" : ""}><i class="ti tabler-chevron-up"></i></button>
      <button data-op="down" title="Đưa xuống" aria-label="Đưa bước ${no} xuống" ${i === list.length - 1 ? "disabled" : ""}><i class="ti tabler-chevron-down"></i></button>
      <button data-op="del" title="Xoá bước" aria-label="Xoá bước ${no}"><i class="ti tabler-trash"></i></button>
    </div>
    <button class="flow-ins" data-op="ins" title="Chèn một bước vào sau bước ${no}" aria-label="Chèn một bước vào sau bước ${no}">+</button>`;
  $('[data-op=opt]', li).onclick = () => { if (s.optional) delete s.optional; else s.optional = true; renderSteps(); };
  const from = $('[data-op=from]', li);
  if (from) from.onclick = () => { if (!SEL) { toast("Chọn máy ở khung màn hình trước", "warn"); return; } runFrom(SEL, list.indexOf(s)); };
  const scr = $('[data-op=screen]', li);
  if (scr) scr.onclick = () => screenPrompt(s);
  $('[data-op=up]', li).onclick = () => { const k = list.indexOf(s); if (k > 0) { [list[k - 1], list[k]] = [list[k], list[k - 1]]; renderSteps(); } };
  $('[data-op=down]', li).onclick = () => { const k = list.indexOf(s); if (k >= 0 && k < list.length - 1) { [list[k + 1], list[k]] = [list[k], list[k + 1]]; renderSteps(); } };
  $('[data-op=del]', li).onclick = () => { const k = list.indexOf(s); if (k >= 0) { list.splice(k, 1); renderSteps(); } };
  $('[data-op=ins]', li).onclick = () => openPalette({ list, at: list.indexOf(s) + 1 }, li);
  if (editable) {
    const body = $('[data-op=edit]', li);
    const edit = async () => {
      const ns = await stepPrompt(s.type, s, list);
      if (!ns || stepLost(list, s)) return;
      list[list.indexOf(s)] = ns; renderSteps();
    };
    body.onclick = edit;
    body.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); edit(); } };
  }
  $('[data-op=test]', li).onclick = (ev) => testStep(l, s, ev.currentTarget);
  return li;
}

// Khoá «đang chạy thử» của một bước (data-busykey của nút thử): theo ĐỐI TƯỢNG bước, nên lộ trình vẽ lại / bước đổi chỗ thì nút đang hiện của đúng bước
// đó vẫn xoay + khoá.
const STEP_KEYS = new WeakMap();
let STEP_KEY_N = 0;
function stepKey(s) {
  if (!STEP_KEYS.has(s)) STEP_KEYS.set(s, "step:" + (++STEP_KEY_N));
  return STEP_KEYS.get(s);
}
function stepRunLook(s, on) {          // tô / bỏ tô «đang chạy thử» trên trạm ĐANG HIỆN của bước (renderSteps có thể đã thay phần tử lúc bấm)
  $$("#steps [data-op=test]").filter(b => b.dataset.busykey === stepKey(s)).forEach(b => {
    const li = b.closest("li");
    li.classList.toggle("is-run", on);
    if (on) li.classList.remove("is-ok", "is-bad");
  });
}
// Nút «Chạy thử bước này» của MỘT bước. Bước của giai đoạn «Mua» (kịch bản nhận đơn) là bấm thật trong cửa hàng → hỏi trước, cùng hàm với nút «Thử» của
// giai đoạn (askBuy). `btn` phải lấy trước mọi await (sau đó ev.currentTarget là null).
async function testStep(l, s, btn) {
  if (!SEL) { toast("Chọn máy để thử ở khung màn hình", "warn"); return; }
  const name = SEL, orders = !!ordersCfg(), what = `${STEP_LABEL[s.type] || s.type} ${stepText(s)}`.trim();
  const t = testPlan(l, name, [s]);
  if (l.key === "purchase" && !(await askBuy(t, `Thử bước ${l.steps.indexOf(s) + 1} của giai đoạn «${l.label}» — ${what} — sẽ BẤM THẬT`))) return;
  const w = holdWork("test", `${name} · ${what}`, btn, { key: stepKey(s), ms: testLimit(t.sent), arm: !orders, drop: () => stepRunLook(s, false) });
  if (!w) return;
  testBegin(w, t.live);
  stepRunLook(s, true);
  log(`▶ thử ${what}`);
  try {
    // kịch bản nhận đơn: cùng bộ chạy với lúc nạp thật (thế {{biến}}); kịch bản thường: một bước = một kết quả {ok, msg, screen}
    const one = (x) => ({ ok: true, results: [{ i: 0, ok: !!(x && x.ok), msg: (x && x.msg) || "", screen: x && x.screen }] });
    const r = orders ? await runApiSteps(t, w) : one(await API().run_step(name, t.sent[0]));
    if (w.gone(r, (pre) => testReport(w, t, r, pre))) return;
    if (r !== null) testReport(w, t, r, "", true);
  } catch (e) { if (w.gone(e)) return; log("   ✗ " + e, "bad"); STEP_RES.set(s, { ok: false, msg: String(e) }); }
  w.end();
  renderSteps();
  if (["tap", "tap_text", "tap_image", "tap_if", "swipe", "hold", "hold_text"].includes(s.type)) setTimeout(() => shot(null), 900);
}
