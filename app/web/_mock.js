// _mock.js — giả lập window.pywebview.api để render thử giao diện trong trình duyệt.
// CHỈ dùng để test UI, không ảnh hưởng app thật.
(function () {
  const P = (v) => new Promise((res) => setTimeout(() => res(v), 120));
  const SMALL_PNG =
    "data:image/svg+xml;utf8," + encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" width="375" height="667"><rect width="100%" height="100%" fill="#223"/><text x="50%" y="50%" fill="#8af" font-size="26" text-anchor="middle">MOCK SCREEN</text></svg>'
    );
  let DEVICES = [
    { name: "iPhoneFarm-01", udid: "1111aaaa2222bbbb3333cccc4444dddd5555eeee", label: "Máy 01", configured: true, ble: true,
      board_online: true, port: "/dev/cu.usbserial-0001", ios_connected: true, ios: "16.7.10", model: "iPhone 8", device_name: "iPhone 8 (demo)" },
    { name: "iPhoneFarm-02", udid: "6666ffff7777aaaa8888bbbb9999cccc0000dddd", label: "Máy 02", configured: true, ble: false,
      board_online: true, port: "/dev/cu.usbserial-5", ios_connected: false, ios: null, model: null, device_name: null },
    { name: "iPhoneFarm-03", udid: null, label: "iPhoneFarm-03", configured: false, ble: null,
      board_online: true, port: "/dev/cu.usbserial-7", ios_connected: false, ios: null, model: null, device_name: null },
  ];
  const BOARDS = [
    { port: "/dev/cu.usbserial-0001", chip_desc: "CP2102 (Silicon Labs)", vid: 0x10c4, pid: 0xea60, serial: "0001", flashed: true, name: "iPhoneFarm-01", ble: true,
      health: { level: "ok", summary: "RAM dùng 129 / 256 KB (51%) · chạy 14 phút · reset: poweron · BLE rớt 0", notes: [], fw: 3,
                ram_used: 132096, ram_total: 262144, ram_pct: 50, connected: true, bthold: 0 } },
    { port: "/dev/cu.usbserial-7", chip_desc: "CH340", vid: 0x1a86, pid: 0x7523, serial: null, flashed: false, name: null },
  ];
  const IOS = [
    { udid: "1111aaaa2222bbbb3333cccc4444dddd5555eeee", name: "iPhone 8 (demo)", model: "iPhone 8", product_type: "iPhone10,1", ios: "16.7.10", connection: "USB" },
    { udid: "aaaa1111bbbb2222cccc3333dddd4444eeee5555", name: "XS Max", model: "iPhone XS Max", product_type: "iPhone11,6", ios: "18.7", connection: "USB" },
  ];
  // nhóm = {id, name, devices, scripts}; cách chạy nằm trong từng kịch bản (1 lần / lặp / nhận đơn)
  let GROUPS = [
    { id: "g1", name: "iPhone 8 · 16.7", devices: ["iPhoneFarm-01"],
      scripts: [{ id: "k1", name: "Kịch bản 1", steps: [{ type: "home" }, { type: "wait", seconds: 2 }], mode: "loop", loops: 0 }] },
    { id: "g2", name: "eFootball · nhận đơn", devices: ["iPhoneFarm-02"],
      scripts: [{ id: "don", name: "Nhận đơn", steps: [], mode: "orders", loops: 1,
        orders: { pool: "efootball-ios", login_wait: 45, purchase_wait: 60, check_keyboard: true, gw_steps_copied: false,
                  steps: { login: [], otp: [], nav: [], purchase: [{ type: "tap", x: 320, y: 610 }, { type: "tap_text", text: "Mua" }], after: [], finish: [] } } }] },
  ];
  let GWCFG = { url: "https://gateway.example.com", key: "gwt_demo1234" };
  const GWPOOLS = [{ code: "efootball-ios", name: "eFootball (iOS) — Konami ID", game: "eFootball", active: true },
                   { code: "idv-asia", name: "Identity V (Asia)", game: "Identity V", active: false }];
  // bước đời cũ còn lưu ở pool trên gateway: orders_adopt (và lúc bấm chạy) chép MỘT LẦN vào các giai đoạn còn trống của kịch bản
  const GW_LEGACY = {
    login: [{ type: "launch", app: "efootball" }, { type: "wait_text", text: "Đăng nhập", timeout: 20 }, { type: "tap_text", text: "Đăng nhập" },
            { type: "type", text: "{{username}}" }, { type: "key", name: "tab" }, { type: "type", text: "{{password}}" }, { type: "key", name: "enter" }],
    nav: [{ type: "tap_text", text: "Cửa hàng" }, { type: "tap_text", text: "eFootball Coins" }],
    purchase: [{ type: "tap_text", text: "{{package.ocr_text}}" }, { type: "tap_text", text: "Mua" }],
    after: [{ type: "tap_text", text: "OK" }], finish: [{ type: "tap_text", text: "Đăng xuất" }, { type: "home" }] };
  const GWPOOL = { ok: true, code: "efootball-ios", name: "eFootball (iOS) — Konami ID", active: true,
    rules: [{ when: "logged_out", value: "Konami ID|Đăng nhập", note: "" }, { when: "login_success", value: "Trang chủ", note: "" }],
    packages: [{ code: "coin_1050", name: "1050 eFootball Coins" }],
    login_fields: [{ key: "username" }, { key: "password" }], otp: { enabled: true },
    missing_rules: ["Nạp gói THÀNH CÔNG"] };
  // chép bước đời cũ vào kịch bản nhận đơn `sc` (chỉ giai đoạn đang trống, chỉ một lần) → {giai đoạn: số bước}; không phải lúc chép → null
  function mockAdopt(sc) {
    if (!sc || sc.mode !== "orders" || !sc.orders || sc.orders.gw_steps_copied || sc.orders.pool !== GWPOOL.code) return null;
    const copied = {};
    Object.keys(GW_LEGACY).forEach(k => { if (!(sc.orders.steps[k] || []).length) { sc.orders.steps[k] = JSON.parse(JSON.stringify(GW_LEGACY[k])); copied[k] = GW_LEGACY[k].length; } });
    sc.orders.gw_steps_copied = true;
    return copied;
  }
  // kịch bản của nhóm theo id / tên; không ghi thì chỉ khi nhóm có đúng một kịch bản
  function pickScript(g, ref) {
    const list = (g && g.scripts) || [];
    return ref ? (list.find(x => x.id === ref || x.name === ref) || null) : (list.length === 1 ? list[0] : null);
  }
  let RUN = {};   // name -> {running, stopping, status, iter, last_ok, last_msg, group_id, mode, job, counts}
  function mockRun(g, sc, start) {
    const who = { group_name: g && g.name, script_id: sc && sc.id, script_name: sc && sc.name };
    const steps = (sc && sc.steps) || [], s0 = Math.max(0, Math.min(Number(start) || 0, steps.length));
    const prog = sc && sc.mode !== "orders" && steps.length ? { n: steps.length, types: typeof stepsSig === "function" ? stepsSig(steps) : "", iter: 1, start: s0,
      at: Math.min(s0 + 1, steps.length - 1), done: steps.map((_, i) => i).filter(i => i >= s0 && i < Math.min(s0 + 1, steps.length - 1)), skip: [], bad: null, msg: "", next: Math.min(s0 + 1, steps.length - 1) } : null;
    return sc && sc.mode === "orders"                       // máy đang nhận đơn: trạng thái chạy mang mode «api»
      ? { ...who, running: true, stopping: false, mode: "api", group_id: g.id, iter: 2, status: "NG261124A008 · Đang mua 1050 eFootball Coins (1/1)",
          job: "NG261124A008", last_ok: true, last_msg: "NG261124A007: HOÀN TẤT", counts: { done: 2, failed: 1, review: 0 } }
      : { ...who, running: true, stopping: false, mode: (sc && sc.mode) || "once", group_id: g && g.id, iter: 1, status: "đang chạy · vòng 1",
          last_ok: true, last_msg: "2/2 bước OK", counts: { done: 0, failed: 0, review: 0 }, prog };
  }
  function mockStop(n, force) {
    const r = RUN[n]; if (!r) return;
    if (r.mode === "api" && !force && !r.stopping) { r.stopping = true; return; }     // dừng thường: làm nốt đơn
    r.running = false; r.stopping = false; r.status = "đã dừng";
  }
  function syncGroupFields() {
    DEVICES.forEach(d => { d.groups = []; d.group_id = null; d.group_name = null; d.running = !!(RUN[d.name] && RUN[d.name].running); });
    GROUPS.forEach(g => (g.devices || []).forEach(dn => { const d = DEVICES.find(x => x.name === dn); if (d) { d.groups.push({ id: g.id, name: g.name }); } }));
    DEVICES.forEach(d => { if (d.groups.length) { d.group_id = d.groups[0].id; d.group_name = d.groups.map(x => x.name).join(", "); } });
  }
  syncGroupFields();

  const OV = {
    ok: true,
    system: { os: "macOS", os_raw: "Darwin", os_version: "25.5.0", arch: "arm64", python: "3.9.6",
      python_ok: true, venv: "/duong/dan/Remote-Device/.venv", has_brew: true, has_apt: false, has_winget: false },
    packages: [
      { name: "pymobiledevice3", desc: "Chụp màn hình + đọc thông tin iPhone", ok: true, version: "11.59.0" },
      { name: "pyserial", desc: "Điều khiển board ESP32 qua cổng serial", ok: true, version: "3.5" },
      { name: "opencv-python", desc: "Nhận diện nút/con trỏ trên ảnh", ok: true, version: "4.10.0" },
      { name: "numpy", desc: "Xử lý ảnh", ok: true, version: "2.0.2" },
      { name: "pillow", desc: "Đọc/ghi ảnh", ok: true, version: "11.3.0" },
      { name: "pytesseract", desc: "OCR dự phòng (cần cả tesseract) — tuỳ chọn", optional: true, ok: false, version: null },
      { name: "pywebview", desc: "Giao diện app desktop", ok: true, version: "6.2.1" },
      { name: "esptool", desc: "Nạp/xoá firmware ESP32", ok: true, version: "4.14.0" },
    ],
    tools: [
      // (trang thử cho thấy đủ các tình trạng — hai mục giữa chỉ có trên Windows)
      { name: "firmware", title: "Firmware ESP32 (dựng sẵn)", desc: "Nạp vào board bằng esptool — không cần arduino-cli hay bộ biên dịch", ok: true, optional: false,
        note: "Bản v4, kèm sẵn trong app.", action: "", cmd: "", uninstall: "" },
      { name: "esp-driver", title: "Driver board ESP32 (USB-serial)", desc: "Driver CP210x / CH340 để Windows mở được cổng COM của board", ok: null, optional: false,
        note: "Windows KHÔNG thấy board ESP32 nào đang cắm. Đã cắm mà vẫn vậy: đổi cáp (cáp chỉ sạc không truyền dữ liệu) hoặc đổi cổng USB — lỗi này không phải do thiếu driver.",
        action: "", cmd: "", uninstall: "" },
      { name: "apple-usb", title: "Apple Devices (nhận iPhone qua USB)", desc: "Phần mềm của Apple để Windows nói chuyện được với iPhone — thiếu thì app không thấy iPhone, không chụp được màn hình",
        ok: true, optional: false, note: "Dịch vụ Apple Mobile Device đang chạy.", action: "", cmd: "", uninstall: "" },
      { name: "tesseract", title: "tesseract", desc: "Bộ đọc chữ dự phòng — tuỳ chọn (bộ đọc chính là Apple Vision / RapidOCR đã có sẵn)", ok: false, optional: true,
        note: "Chưa cài — không sao, app vẫn đọc chữ bằng bộ đọc chính.", action: "Cài", cmd: "brew install tesseract tesseract-lang", uninstall: "" },
    ],
    pkgs_ok: 7, pkgs_total: 8, tools_missing: 0,
  };
  // cầu nối AI (MCP) — số liệu giả để xem thử trang «Kết nối AI»
  const AI = { enabled: true, token: "tok-vidu-0123456789abcdefghij" };
  const AI_TOOLS = [["list_devices", "devices", "Danh sách máy: board, Bluetooth, iPhone, nhóm, đang chạy hay không", true],
    ["read_screen", "screen", "Chụp màn hình + đọc chữ kèm toạ độ", true], ["find_text", "find", "Tìm chữ trên màn hình → toạ độ", true],
    ["tap", "tap", "Bấm vào toạ độ (x y) hoặc vào chữ (--text)", false], ["swipe", "swipe", "Vuốt theo hướng hoặc theo toạ độ", false],
    ["type_text", "type", "Gõ chữ (chỉ ASCII) vào ô đang được chọn", false], ["farm_status", "status", "Trạng thái các máy + nhật ký chạy gần đây", true],
    ["start_run", "start", "Cho nhóm (hoặc một máy của nhóm) chạy", false], ["stop_run", "stop", "Dừng một máy (hoặc --group nhóm)", false]];
  const AIINFO = () => ({
    enabled: AI.enabled, running: AI.enabled, port: AI.enabled ? 47821 : null, token: AI.token, error: null,
    url: AI.enabled ? "http://127.0.0.1:47821/mcp" : null, farm: "/duong/dan/Remote-Device/farm", active: AI.enabled ? ["iPhoneFarm-01"] : [],
    claude_code: "claude mcp add iphone-farm -- /duong/dan/Remote-Device/farm mcp",
    json: JSON.stringify({ mcpServers: { "iphone-farm": { command: "/duong/dan/Remote-Device/farm", args: ["mcp"] } } }, null, 2),
    tools: AI_TOOLS.map(([name, cli, help, read_only]) => ({ name, cli, help, read_only })),
  });
  const TG = { token: "", chat: "", events: ["paused", "review", "failed", "link", "wallet"] };
  const AIS = { provider: "anthropic", enabled: true, p: { anthropic: { key: "", model: "", base_url: "" }, openai: { key: "", model: "", base_url: "" } } };
  // một dòng tóm tắt đơn — đủ các khoá của dòng «order» trong app/history.py
  const MOCK_ORDER = () => { const now = Date.now() / 1000; return { ev: "order", id: "7", ref: "DH-1001", machine: "iPhoneFarm-02", t: now - 900, end: now - 715, result: "done", msg: "",
    items: [{ code: "coin_1050", name: "1050 eFootball Coins", qty: 1 }], steps: 2, failed: 0, resumed: false, run: "1764299000-1", group: "eFootball · nhận đơn", script: "Nhận đơn" }; };
  window.pywebview = { api: {
    sys_overview: () => P(OV),
    sys_install_pip: (n) => P({ ok: true, log: "Collecting pytesseract…\nSuccessfully installed pytesseract-0.3.13" }),
    sys_install_tool: (n) => P({ ok: true, log: "==> Pouring tesseract…\n🍺  tesseract installed" }),
    sys_uninstall_tool: (n) => P({ ok: true, log: "Uninstalling tesseract… done" }),
    catalog_check: (name) => P({ ok: true, device: name, pool: "goi-in-game-ios", currency: "JPY", cards: 15, screens: 6, msg: "Đã kiểm 15 ô trên 6 màn",
      packages: { coin_100: { count: 1, name: "100 Coin" }, coin_500: { count: 1, name: "500 Coin" }, sale_1500: { count: 1, name: "1.500 Coin Sale" },
                  sale_500: { count: 0, name: "500 Coin Sale" }, sale_4500: { count: null, name: "4.500 Coin Sale", why: "chưa có giá JPY" } },
      unclaimed: ["190 · paid 97 · free 93 · 120", "800 · paid 477 · free 323 · 590"] }),
    catalog_results: () => P({ ok: true, results: {} }),
    cleanup_scan: () => P({ ok: true, categories: [
      { key: "debug", title: "Ảnh chụp gỡ lỗi", desc: "Ảnh màn hình app tự lưu khi bấm trượt.", default: true, files: 64, bytes: 37748736 },
      { key: "backups", title: "Bản sao lưu cũ", desc: "Tệp *.bak trong thư mục dữ liệu.", default: true, files: 12, bytes: 409600 },
      { key: "obsolete", title: "Tệp của phiên bản cũ", desc: "flows.json, kich-ban-log…", default: true, files: 3, bytes: 30000 },
      { key: "history", title: "Lịch sử của máy đã xoá", desc: "Lịch sử chạy của máy không còn trong danh sách.", default: true, files: 0, bytes: 0 },
      { key: "connection", title: "Kết nối web nạp", desc: "Xoá địa chỉ + khoá web nạp đã lưu.", default: false, files: 1, bytes: 0 },
    ] }),
    cleanup_run: (keys) => P({ ok: true, done: (keys || []).map(k => ({ key: k, files: 1, bytes: 1024 })), skipped: [], errors: [], freed: 38188336 }),
    restart_app: () => P({ ok: true }),
    rescan: () => P({ ok: true, boards: { "iPhoneFarm-01": "/dev/cu.usbserial-0001" } }),
    list_devices: () => P(DEVICES),
    set_udid: (n, u, l) => P({ ok: true }),
    delete_device: (n) => { const i = DEVICES.findIndex(d => d.name === n); if (i >= 0) DEVICES.splice(i, 1); return P({ ok: true }); },
    esp_scan: () => {
      // mô phỏng backend streaming: trả ngay danh sách cổng (flashed=null),
      // rồi đẩy từng board về qua __espUpdate/__devBoard, kết thúc bằng __scanDone.
      const ports = BOARDS.map(b => ({ port: b.port, chip_desc: b.chip_desc, vid: b.vid, pid: b.pid, serial: b.serial, flashed: null, name: null }));
      BOARDS.forEach((b, i) => setTimeout(() => {
        window.__espUpdate && window.__espUpdate(Object.assign({}, b));
        window.__devBoard && window.__devBoard({ name: b.name, port: b.port, ble: b.ble });
      }, 600 + i * 900));
      setTimeout(() => window.__scanDone && window.__scanDone(BOARDS.length), 600 + BOARDS.length * 900 + 400);
      return P(ports);
    },
    esp_chip: (p) => P({ ok: true, chip: "ESP32-D0WD-V3", mac: "b4:a6:4a:72:05:e0" }),
    esp_flash: (p, n) => P({ ok: true, name: n, log: "Nạp firmware v4 (tên: " + n + ") vào " + p + "…\n✓ Nạp xong. Chờ board khởi động…\nKiểm tra: OK, tên=" + n }),
    esp_erase: (p) => P({ ok: true, log: "Đã xoá sạch flash." }),
    board_reflash: (n) => P({ ok: true, name: n, log: "Nạp firmware v4 (tên: " + n + ")…\n✓ Nạp xong." }),
    board_erase: (n) => P({ ok: true, log: "Đã xoá sạch flash." }),
    iphone_setup: (n) => P({ ok: true, restart: false, pointer: "green", failed: [],
      changed: ["đổi ngôn ngữ máy sang English (đã tự khởi động lại iPhone)", "xoá bàn phím Tiếng Việt"],
      msg: "Đã đổi ngôn ngữ máy sang English (đã tự khởi động lại iPhone), xoá bàn phím Tiếng Việt" }),
    iphone_proxy: (n, t) => P(t ? { ok: true, msg: "Đã đặt proxy cho mạng Wi-Fi đang nối" } : { ok: true, msg: "Đã tắt proxy cho mạng Wi-Fi đang nối" }),
    pointer_fix: (n, c) => P({ ok: true, changed: ["bật Tăng độ tương phản", "tắt Tự động ẩn con trỏ", "màu viền Lục"], msg: "Đã bật Tăng độ tương phản, tắt Tự động ẩn con trỏ, màu viền Lục" }),
    esp_missing: () => P({ ok: true, boards: [{ name: "iPhoneFarm-03", port: "COM10", state: "gone", driver: false, flash: false,
      note: "Windows báo board ở COM10 ĐÃ MẤT KẾT NỐI (CP2102): dây lỏng, board mất nguồn hoặc cổng USB ngắt — phần mềm không tự nối lại được. Rút ra cắm lại (thử cổng / dây khác) rồi bấm «Quét board»." }] }),
    esp_why_empty: () => P({ ok: true, note: "Không thấy cổng USB-serial nào của board ESP32 (chip CH340 / CH9102 / CP2102 / FT232). Đã cắm mà vẫn vậy: đổi cáp (cáp chỉ sạc không truyền dữ liệu) hoặc đổi cổng USB." }),
    ios_list: () => P(IOS),
    ios_check: (u) => P({ ok: true, udid: u, trusted: true, dev_mode: false, ddi: false, ready: false }),
    ios_pair: (u) => P({ ok: true, log: "Đã ghép nối." }),
    ios_reveal_devmode: (u) => P({ ok: true, log: "Đã hiện mục trong Cài đặt." }),
    ios_mount: (u) => P({ ok: true, log: "Đã mount DDI." }),
    probe_match: (name) => new Promise((res) => setTimeout(() => res({
      ok: true, board: name, udid: "1111aaaa2222bbbb3333cccc4444dddd5555eeee", label: "Máy 01",
      name: "iPhone 8 (demo)", model: "iPhone 8", ios: "16.7.10", shot: SMALL_PNG,
      ranked: [{ name: "iPhone 8 (demo)", udid: "1111aaaa…", score: 4210 }, { name: "XS Max", udid: "aaaa1111…", score: 60 }],
    }), 1500)),
    screenshot: (n) => P({ ok: true, img: SMALL_PNG, w: 375, h: 667 }),
    ble_status: (n) => P({ ok: true, status: "OK ble=connected", health: { level: "ok", summary: "RAM dùng 129 / 256 KB (51%) · chạy 14 phút · reset: poweron · BLE rớt 0", notes: [] } }),
    board_restart: (n) => P({ ok: true, msg: "Đã khởi động lại board " + n + " — iPhone đã nối lại Bluetooth." }),
    board_disconnect_bt: (n, hold) => P({ ok: true, msg: "Đã huỷ kết nối Bluetooth của board " + n + "; sau " + hold + " giây iPhone sẽ tự nối lại." }),
    run_step: (n, s) => P({ ok: true, msg: "test " + s.type + " OK" }),
    // ---- nhóm & chạy ----
    groups_list: () => P(JSON.parse(JSON.stringify(GROUPS))),
    group_save: (g) => { g = JSON.parse(JSON.stringify(g)); if (!g.id) g.id = "g" + Date.now(); if (!Array.isArray(g.scripts)) g.scripts = []; const i = GROUPS.findIndex(x => x.id === g.id); if (i >= 0) GROUPS[i] = g; else GROUPS.push(g); syncGroupFields(); return P(JSON.parse(JSON.stringify(g))); },
    group_delete: (id) => { GROUPS = GROUPS.filter(x => x.id !== id); syncGroupFields(); return P({ ok: true }); },
    group_add_device: (gid, name) => { const g = GROUPS.find(x => x.id === gid); if (g && !g.devices.includes(name)) g.devices.push(name); syncGroupFields(); return P({ ok: !!g }); },
    group_remove_device: (gid, name) => { const g = GROUPS.find(x => x.id === gid); if (g) g.devices = g.devices.filter(n => n !== name); syncGroupFields(); return P({ ok: !!g }); },
    // chạy: phải chỉ rõ kịch bản, trừ khi nhóm có đúng một kịch bản. Kịch bản nhận đơn còn bước đời cũ trên gateway → chép ngay trước khi chạy,
    // trả thêm {copied, group} để trình sửa nạp lại bản mới.
    group_run: (gid, names, script) => {
      const g = GROUPS.find(x => x.id === gid), sc = pickScript(g, script);
      if (!sc) return P({ ok: false, error: "Không rõ chạy kịch bản nào của nhóm — phải chỉ rõ kịch bản." });
      const copied = mockAdopt(sc);
      const targets = (names || g.devices), busy = {}, started = [];
      targets.forEach(n => { if (RUN[n] && RUN[n].running) busy[n] = [RUN[n].group_name, RUN[n].script_name].filter(Boolean).join(" · "); else { RUN[n] = mockRun(g, sc); started.push(n); } });
      syncGroupFields(); return P(Object.assign({ ok: true, started, busy }, copied ? { copied, group: JSON.parse(JSON.stringify(g)) } : {}));
    },
    group_stop: (gid, force, script) => { const g = GROUPS.find(x => x.id === gid); (g ? g.devices : []).forEach(n => { const r = RUN[n]; if (r && r.group_id === gid && (!script || r.script_id === script)) mockStop(n, force); }); syncGroupFields(); return P({ ok: true }); },
    machine_run: (gid, name, script, start_at) => {
      const g = GROUPS.find(x => x.id === gid), sc = pickScript(g, script);
      if (!sc) return P({ ok: false, error: "Không rõ chạy kịch bản nào của nhóm — phải chỉ rõ kịch bản." });
      const copied = mockAdopt(sc);
      RUN[name] = mockRun(g, sc, start_at); syncGroupFields();
      return P(Object.assign({ ok: true, started: true }, copied ? { copied, group: JSON.parse(JSON.stringify(g)) } : {}));
    },
    // chép (một lần) rồi trả nhóm mới nhất; đã chép / không có gì để chép → copied rỗng; không đọc được pool → lỗi, chưa đánh dấu gì
    orders_adopt: (gid, sid) => {
      const g = GROUPS.find(x => x.id === gid), sc = g && (g.scripts || []).find(x => x.id === sid);
      if (!g) return P({ ok: false, error: "nhóm không tồn tại" });
      const o = sc && sc.mode === "orders" ? sc.orders : null;
      if (o && o.pool && !o.gw_steps_copied && o.pool !== GWPOOL.code) return P({ ok: false, error: "Không đọc được pool «" + o.pool + "» trên gateway." });
      return P({ ok: true, copied: mockAdopt(sc) || {}, group: JSON.parse(JSON.stringify(g)) });
    },
    machine_ack: (name) => { const r = RUN[name]; if (!(r && !r.running && r.hold)) return P({ ok: false, error: "Máy không ở trạng thái chờ kiểm tra." }); r.hold = null; return P({ ok: true }); },
    // «Tiếp tục từ bước…» của đơn TREO «kẹt sau đăng nhập» (RUN[name].login_hold = {step, steps, can_resume, …})
    machine_hold_resume: (name, step) => { const r = RUN[name], lh = r && r.login_hold; if (!(r && r.running && lh && lh.can_resume)) return P({ ok: false, error: "Máy không có đơn đang treo chờ lệnh." }); if (!(lh.steps || []).includes(step)) return P({ ok: false, error: "Bước không có trong danh sách đã báo lúc treo." }); r.login_hold = null; r.status = "Tiếp tục từ bước «" + step + "»"; return P({ ok: true, message: "Đã gửi lời tiếp tục từ bước «" + step + "»" }); },
    machine_manual: (name, a) => { const r = RUN[name]; return P(r && r.login_hold ? { ok: true } : { ok: false, error: "Máy không có đơn đang treo." }); },
    machine_pause: (name) => { const r = RUN[name] = RUN[name] || { running: false, counts: {} }; r.parked = true; if (r.running) { r.pause_requested = true; r.paused = true; } r.status = "ĐANG DỪNG · xử lý tay rồi bấm Tiếp tục"; return P({ ok: true, running: !!r.running, in_use: false }); },
    machine_resume: (name) => { const r = RUN[name]; if (!(r && r.parked)) return P({ ok: false, error: "Máy không đang dừng." }); r.parked = false; r.pause_requested = false; r.paused = false; r.status = r.running ? "đang chạy · vòng 1" : "nghỉ"; return P({ ok: true }); },
    stop_all: (force) => { const on = Object.keys(RUN).filter(n => RUN[n].running); on.forEach(n => mockStop(n, true)); syncGroupFields(); return P({ ok: true, stopped: on.length }); },
    machine_stop: (name, force) => { mockStop(name, force); syncGroupFields(); return P({ ok: true }); },
    wallet_list: () => P({ ok: true, devices: [{ name: "iPhoneFarm-01", label: "iPhoneFarm-01" }, { name: "iPhoneFarm-02", label: "iPhoneFarm-02" }],
      wallets: { "iPhoneFarm-01": { machine: "iPhoneFarm-01", apple_account: "apple01@example.com", currency: "JPY", active: true, note: "vùng Nhật", has_password: true,
        balance: 2400000, held: 0, available: 2400000, balance_text: "24.000 JPY", held_text: "0 JPY", available_text: "24.000 JPY" } },
      currencies: ["JPY", "CHF"], pools: { "efootball-ios": { name: "eFootball (iOS)", currencies: ["JPY", "CHF"], sample: { JPY: "100 Coins = ¥160" } } }, sync: { configured: true, ok: true } }),
    wallet_save: () => P({ ok: true, wallet: {} }), wallet_topup: () => P({ ok: true, wallet: { balance_text: "25.500 JPY" } }),
    wallet_adjust: () => P({ ok: true, wallet: { balance_text: "23.000 JPY" } }), wallet_remove: () => P({ ok: true }),
    wallet_ledger: () => P({ ok: true, entries: [{ t: 1764300000, kind: "topup", kind_label: "Nạp tiền", currency: "JPY", d_balance: 2400000, d_balance_text: "24.000 JPY", d_held: 0, note: "Số dư ban đầu", actor: "tool" }] }),
    run_status: () => P(JSON.parse(JSON.stringify(RUN))),
    run_log: () => P([{ t: "10:02:11", name: "iPhoneFarm-02", text: "Bắt đầu nhận đơn từ pool «efootball-ios»", kind: "" },
                      { t: "10:02:40", name: "iPhoneFarm-02", text: "Nhận đơn NG261124A007 — 1050 eFootball Coins×1", kind: "" },
                      { t: "10:04:02", name: "iPhoneFarm-02", text: "Đơn NG261124A007 → HOÀN TẤT — Nạp đủ 1 gói", kind: "ok" }]),
    test_flow: (name, steps) => P({ ok: true, results: (steps || []).map((s, i) => ({ i, type: s.type, ok: true, msg: "test " + s.type })) }),
    test_api_steps: (name, steps, vars) => P({ ok: true, results: (steps || []).map((s, i) => ({ i, type: s.type, ok: true, msg: "thử " + s.type + " (biến: " + Object.keys(vars || {}).join(",") + ")" })) }),
    // ---- gateway ----
    ai_info: () => P(AIINFO()),
    ai_set_enabled: (on) => { AI.enabled = !!on; return P(AIINFO()); },
    ai_renew_token: () => { AI.token = "tok-" + Math.random().toString(36).slice(2, 12) + "-moi-" + Math.random().toString(36).slice(2, 12); return P(AIINFO()); },
    gateway_get: () => P({ url: GWCFG.url, has_key: !!GWCFG.key, key_hint: GWCFG.key ? GWCFG.key.slice(0, 8) + "…" : "" }),
    gateway_save: (url, key) => { GWCFG.url = url; if (key) GWCFG.key = key; return P({ ok: true, key: "iPhone Farm (demo)" }); },
    gateway_test: () => P({ ok: true, key: "iPhone Farm (demo)" }),
    telegram_get: () => P({ has_token: !!TG.token, token_hint: TG.token ? TG.token.split(":")[0] + ":…" : "", chat: TG.chat, events: TG.events,
                            all_events: [{ key: "paused", label: "Máy dừng chờ admin" }, { key: "review", label: "Đơn cần đối soát" },
                                         { key: "failed", label: "Bước lỗi / kịch bản dừng" }, { key: "link", label: "Board / Bluetooth mất kết nối" },
                                         { key: "wallet", label: "Ví tài khoản Apple không đủ tiền" }, { key: "ledger", label: "Sổ ví có dòng không đọc được" }],
                            last_error: "", sent: 0 }),
    telegram_save: (token, chat, events) => { if (token) TG.token = token; if (chat != null) TG.chat = chat; if (events) TG.events = events;
                                             return P({ ok: true, has_token: !!TG.token, chat: TG.chat, events: TG.events }); },
    screen_capture: (n) => P({ ok: true, screen: { v: 1, w: 1334, h: 750, texts: ["home", "shop", "extras"],
                                                  img: "/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=" } }),
    ai_screen_get: () => { const prov = (p) => ({ has_key: !!AIS.p[p].key, key_hint: AIS.p[p].key ? (AIS.p[p].key.length >= 24 ? "…" + AIS.p[p].key.slice(-4) : "đã lưu") : "",
                                                   model: AIS.p[p].model, base_url: AIS.p[p].base_url, default_model: { anthropic: "claude-opus-5-5", openai: "gpt-5" }[p] });
                           const a = AIS.p[AIS.provider];
                           return P({ provider: AIS.provider, model: a.model || { anthropic: "claude-opus-5-5", openai: "gpt-5" }[AIS.provider], base_url: a.base_url,
                                      enabled: AIS.enabled, has_key: !!a.key, usable: AIS.enabled && !!a.key, editable: true,
                                      defaults: { anthropic: "claude-opus-5-5", openai: "gpt-5" }, providers: { anthropic: prov("anthropic"), openai: prov("openai") } }); },
    ai_settings_save: (cfg) => {
      for (const p of ["anthropic", "openai"]) {
        const e = (cfg.providers || {})[p]; if (!e) continue;
        if (!e.key && AIS.p[p].key && (e.base_url || "") !== (AIS.p[p].base_url || "")) return P({ ok: false, error: p + ": đổi máy chủ thì phải NHẬP LẠI API key." });
        AIS.p[p] = { key: e.key || AIS.p[p].key, model: e.model, base_url: e.base_url };
      }
      AIS.provider = cfg.active || AIS.provider; if (cfg.enabled != null) AIS.enabled = !!cfg.enabled;
      return window.pywebview.api.ai_screen_get().then(r => Object.assign(r, { ok: true }));
    },
    ai_screen_test: () => P({ ok: true, kind: "ad", reason: "Hộp quảng cáo «Special offer»", close: "X", x: 945, y: 185, secs: 3.2, model: "claude-opus-5-5" }),
    telegram_chats: (token) => P(token || TG.token ? { ok: true, error: "", chats: [{ id: "-1001234567890", title: "Farm admin", type: "supergroup" }, { id: "123456789", title: "Người nhận thử", type: "private" }] }
                                                   : { ok: false, error: "chưa nhập mã bot", chats: [] }),
    telegram_test: () => P(TG.token && TG.chat ? { ok: true, error: "" } : { ok: false, error: "chưa nhập mã bot và chat id" }),
    gateway_sync: () => P({ configured: !!GWCFG.key, ok: GWCFG.key ? true : null, at: Date.now() / 1000, error: "", devices: 2, idle: 1, scripts: 1, sent: 1 }),
    gateway_pools: () => P(GWCFG.url && GWCFG.key ? { ok: true, pools: GWPOOLS } : { ok: false, error: "Chưa cấu hình", pools: [] }),
    gateway_pool: (code) => P(code === "efootball-ios" ? JSON.parse(JSON.stringify(GWPOOL)) : { ok: false, error: "Không có pool này." }),
    // trang «Theo dõi»: máy nào đang ở bước nào + lịch sử theo máy / theo đơn. Từng dòng mang ĐÚNG các khoá mà app/history.py ghi ra
    // (test_ui_steps mục 12 so khoá với bản thật). «Đang làm» đi theo run_status: máy nào đang chạy mới có bước đang chạy.
    history_live: () => { const now = Date.now() / 1000, live = {};
      Object.keys(RUN).forEach(n => { const r = RUN[n]; if (!r || !r.running) return;
        live[n] = r.mode === "api"
          ? { since: now - 200, kind: "nhận đơn", group: r.group_name, script: r.script_name, mode: "api", order: { id: "8", ref: r.job, since: now - 40, steps: 2 }, phase: "Đăng nhập",
              step: { what: "Tap chữ «Đăng nhập»", type: "tap_text", i: 3, n: 17, phase: "Đăng nhập", since: now - 4 } }
          : { since: now - 30, kind: "kịch bản", group: r.group_name, script: r.script_name, mode: r.mode, step: { what: "Chờ 2 giây", type: "wait", i: 2, n: 2, phase: null, since: now - 1 } }; });
      // máy đang nghỉ nhưng vừa «Thử» một bước: còn hiện bước vừa xong thêm ít giây
      if (!live["iPhoneFarm-01"]) live["iPhoneFarm-01"] = { since: null, last: { what: "Tap chữ «Shop»", ok: false, msg: "không thấy chữ «Shop» trên màn hình", t: now - 8, i: null, n: null, phase: null } };
      return P({ ok: true, now, live }); },
    history_machine: (name) => { const now = Date.now() / 1000; return P({ ok: true, name, events: name !== "iPhoneFarm-01" ? [] : [
      { t: now - 60, ev: "run_begin", id: "1764300000-1", kind: "kịch bản", group: "iPhone 8 · 16.7", script: "Kịch bản 1", mode: "loop" },
      { ev: "step", t: now - 50, dur: 6.2, what: "Mở app efootball", type: "open_app", ok: true, msg: "", i: 1, n: 2, run: "1764300000-1" },
      { ev: "step", t: now - 40, dur: 15.1, what: "Chờ chữ «Shop»", type: "wait_text", ok: false, msg: "chờ 15 giây không thấy chữ «Shop»", i: 2, n: 2, run: "1764300000-1" },
      { t: now - 24, ev: "run_end", run: "1764300000-1", status: "LỖI ở bước 2", dur: 36.0 },
      { t: now - 9, ev: "run_begin", id: "1764300051-2", kind: "chạy thử một bước" },
      { ev: "step", t: now - 9, dur: 1.1, what: "Tap chữ «Shop»", type: "tap_text", ok: false, msg: "không thấy chữ «Shop» trên màn hình", run: "1764300051-2" },
      { t: now - 8, ev: "run_end", run: "1764300051-2", status: "", dur: 1.1 }] }); },
    history_orders: () => P({ ok: true, orders: [MOCK_ORDER()] }),
    history_order: (id) => { const o = MOCK_ORDER(), base = { run: o.run, order: o.id, machine: o.machine }; return P({ ok: true, id: String(id), runs: [o], events: [
      { t: o.t, ev: "order_begin", ref: o.ref, items: o.items, resumed: false, ...base },
      { ev: "step", t: o.t + 2, dur: 6.0, what: "Mở app efootball", type: "open_app", ok: true, msg: "", i: 1, n: 17, phase: "Đăng nhập", ...base },
      { ev: "step", t: o.t + 9, dur: 4.2, what: "Tap chữ «Đăng nhập»", type: "tap_text", ok: true, msg: "", i: 2, n: 17, phase: "Đăng nhập", ...base },
      { t: o.end, ev: "order_end", ref: o.ref, result: o.result, msg: o.msg, dur: 185.0, ...base }] }); },
  }};
  // báo giao diện API đã sẵn sàng
  setTimeout(() => window.dispatchEvent(new Event("pywebviewready")), 60);
})();
