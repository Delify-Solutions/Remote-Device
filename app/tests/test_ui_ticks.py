#!/usr/bin/env python3
"""
Kiểm bốn NHỊP HẸN GIỜ của giao diện khi trang không nhận được trả lời của Python (core.js — countCall / tickFree): «Theo dõi» 2 giây (monitor.js),
trạng thái chạy 2,5 giây (run.js), Telegram / AI 30 giây (main.js), tự đọc lại 60 giây (core.js). Mã thật của cả trang, đồng hồ giả, không đụng máy thật.

Vì sao có: mỗi lệnh gửi sang Python mà trang không nhận được trả lời giữ MỘT luồng của pywebview tới khi tắt app. Trước đây nhịp cứ gửi tiếp: cửa sổ đứng
108 phút → ~1.000 luồng, 730 MB (máy thật 2026-12-26). Nay: lệnh trước chưa về thì nhịp không gửi thêm; quá hạn thì thử lại, hạn GẤP ĐÔI sau mỗi lệnh
mất (cầu nối còn sống thì không quá 5 phút; mọi trường hợp không quá 30 phút) → sau ngày đầu số lệnh treo chỉ tăng ~100 một ngày, mà nhịp không bao giờ chết
hẳn; gọi tay (sau một cú bấm) không bị chặn; số liệu cũ quá 30 giây thì trang «Theo dõi», «Nhóm & Kịch bản», «Thiết bị» nói ra; lượt cũ về muộn không đè số mới.

    ./.venv/bin/python app/tests/test_ui_ticks.py        (cần lệnh `node`; không có thì chỉ chạy phần tĩnh)
"""
from __future__ import annotations
import json, os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nodejs                                   # noqa: E402
from test_ui_controls import page_scripts       # noqa: E402
import test_ui_init as I                        # noqa: E402

WEB = os.path.join(os.path.dirname(HERE), "web")
PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


CASES = r"""
const ALL = (p, f) => { for (const n of NAMES) p.reply[n] = f(n); };
const silent = (p) => ALL(p, () => () => p.HANG), talk = (p) => { p.reply = {}; };
const view = (p, v) => { p.js(`showView('${v}')`); p.el(".view.active").id = "view-" + v; };
// (hộp thoại giả coi như đang ĐÓNG — đang mở thì lượt tự đọc lại 60 giây bị bỏ qua, bài này sẽ không thử được nó)
const open = async (v) => { const p = await started(""); p.el("#ready-modal").hidden = p.el("#probe-modal").hidden = true; await p.go(8000); if (v !== "monitor") view(p, v); await p.go(8000); return p; };
const tally = (list) => list.reduce((o, n) => (o[n] = (o[n] || 0) + 1, o), {});
const during = async (p, ms) => { p.posted.length = 0; await p.go(ms); return tally(p.posted); };
const MIN = 60000, DAY = 24 * 60 * MIN, ONLY = process.env.IPF_ONLY || "";      // IPF_ONLY: chỉ chạy một phần (phần tự chứng minh)
const part = (k) => (!ONLY || ONLY === k) && !!res.push([true, "§" + k, null]);      // dòng «§» đánh dấu phần nào bắt đầu, không phải phép kiểm
const LIVE = { ok: true, live: {}, now: 1 };
// «nhịp sống» Python đẩy lên 30 giây một lần (gui.UiPusher.BEAT — đúng chuỗi đó)
const beats = (p) => { const on = { yes: true }; p.timers.push({ id: 1e9, f: () => { if (on.yes) p.js(CFG.beat); }, at: p.T + 30000, every: 30000 }); return on; };
// như p.go nhưng cho nhiều NGÀY: chỉ chờ các lời hứa chạy khi có lệnh mới gửi / hẹn giờ một lần vừa tới; đã treo quá 1.200 lệnh thì thôi (đằng nào cũng hỏng)
const rush = async (p, ms) => { const end = p.T + ms; let n = p.posted.length; while (p.hung.length <= 1200) { let t = null; for (const x of p.timers) if (x.at <= end && (!t || x.at < t.at || (x.at === t.at && x.id < t.id))) t = x; if (!t) break;
  p.T = Math.max(p.T, t.at); if (t.every) t.at = p.T + t.every; else p.timers = p.timers.filter(x => x !== t); try { t.f(); } catch (x) { p.errors.push(String(x)); }
  if (p.posted.length !== n || !t.every) { n = p.posted.length; await settle(); } } p.T = end; await settle(); };
// các lúc `fn` được gửi trong `ms` tới, tính bằng giây
const sends = async (p, fn, ms, step = 1000) => { const at = [], t0 = p.T; let n = p.posted.filter(x => x === fn).length; while (p.T - t0 < ms) { await p.go(step); const k = p.posted.filter(x => x === fn).length; for (; n < k; n++) at.push((p.T - t0) / 1000); } return at; };
const gaps = (at) => at.slice(1).map((x, i) => x - at[i]);
(async () => {
  let p, r;
  if (part("0")) {
  // ---- bình thường: nhịp không đổi ----
  p = await open("monitor"); r = await during(p, MIN);
  check("bình thường, trang «Theo dõi»: vẫn hỏi 2 giây một lần", r.history_live === 30 && r.run_status === 30 && r.telegram_get === 4 && r.ai_screen_get === 4, r);
  p = await open("flows"); r = await during(p, MIN);
  check("bình thường, trang «Nhóm & Kịch bản»: vẫn hỏi 2,5 giây một lần, kèm việc đồng bộ web nạp", r.run_status === 24 && r.gateway_sync === 24, r);

  } if (part("a")) {
  // ---- a. im hẳn: số lệnh treo có trần ----
  for (const v of ["monitor", "flows", "devices", "overview", "gateway"]) {
    p = await open(v); silent(p); p.hung.length = 0; const at = [];
    await rush(p, 108 * MIN); at.push(p.hung.length); const per = tally(p.hung.map(h => h[0]));
    if (v === "monitor" && at[0] < 200) { await rush(p, DAY - 108 * MIN); at.push(p.hung.length); await rush(p, 6 * DAY); at.push(p.hung.length); }
    check(`trang «${v}» im hẳn 108 phút → dưới 70 lệnh treo, mỗi hàm dưới 20`, at[0] > 0 && at[0] < 70 && Object.values(per).every(n => n < 20), [at, per]);
    // từ ngày đầu trở đi: MỘT lượt dò (hai lệnh) mỗi 30 phút cho cả trang = 96 lệnh một ngày
    if (at.length > 1) check("…im hẳn 24 GIỜ / 7 NGÀY → vẫn dưới 180 / 780", at[1] > 100 && at[1] < 180 && at[2] < 780, [at, tally(p.hung.map(h => h[0]))]);
    // ---- sống lại: mọi câu trả lời cũ về một lượt → nhịp chạy lại ngay ----
    talk(p); p.posted.length = 0; for (const [n, say] of p.hung.splice(0)) say(/list|scan|missing/.test(n) ? [] : n === "history_live" ? { ok: true, live: {}, now: 1 } : n === "run_status" ? {} : { ok: true });
    await settle(); r = await during(p, 10000);
    if (v === "monitor") check("…trả lời cũ về hết → nhịp 2 giây chạy lại NGAY", r.history_live === 5 || r.history_live === 6, r);
    if (v === "flows") check("…trả lời cũ về hết → nhịp 2,5 giây chạy lại NGAY", r.run_status === 4, r);
    check(`…«${v}»: không lỗi nào trong lúc im / lúc sống lại`, p.errors.length === 0, p.errors.slice(0, 3));
  }

  } if (part("b")) {
  // ---- b. nhịp không chết vĩnh viễn ----
  for (const [v, fn, normal] of [["monitor", "history_live", 15], ["flows", "run_status", 12]]) {
    p = await open(v); let k = 0; p.reply[fn] = () => ++k === 1 ? p.HANG : (fn === "run_status" ? {} : { ok: true, live: {}, now: 1 });
    const lost = await during(p, 25000), back = await during(p, 15000), then = await during(p, 30000);
    check(`mất hẳn MỘT câu trả lời (${fn}) → nhịp đứng tối đa ~30 giây rồi tự chạy lại đúng nhịp cũ`, lost[fn] === 1 && back[fn] >= 2 && then[fn] === normal, [lost[fn], back[fn], then[fn]]);
  }
  p = await open("monitor"); silent(p); await p.go(20 * MIN); talk(p); p.hung.length = 0;                // các câu cũ mất HẲN, không có cả nhịp sống
  r = await during(p, 25 * MIN); check("đứng 20 phút, các câu trả lời cũ mất HẲN, không nhịp sống → nhịp vẫn tự chạy lại (chậm nhất bằng thời gian đã đứng)", r.history_live > 60, r.history_live);
  p = await open("monitor"); silent(p); await p.go(20 * MIN); talk(p); p.hung.length = 0; p.js("window.__uiAlive()");
  r = await during(p, 10000); check("…Python báo giao diện đã sống lại (__uiAlive) → chạy lại NGAY, không chờ", r.history_live === 5, r);
  p = await open("monitor"); silent(p); await rush(p, 108 * MIN); talk(p); p.hung.length = 0; beats(p); r = (await sends(p, "history_live", 12 * MIN))[0];
  check("đứng 108 phút, mọi câu trả lời cũ mất HẲN, chỉ có nhịp sống 30 giây của Python → nhịp chạy lại trong 40 giây", r <= 40, r);
  // đứng rất lâu, sống lại mà KHÔNG ai báo (không __uiAlive): trần tuyệt đối 30 phút, và mất thêm một câu nữa cũng không nghỉ quá chừng đó
  for (const [name, ms, on] of [["24 giờ", DAY, true], ["7 ngày", 7 * DAY, false]]) {
    p = await open("monitor"); silent(p); await rush(p, ms); talk(p); if (on) beats(p); r = (await sends(p, "history_live", 31 * MIN))[0];
    let k = 0; p.reply.history_live = () => ++k === 1 ? p.HANG : LIVE; const again = gaps(await sends(p, "history_live", 33 * MIN));
    check(`đứng ${name}, câu trả lời cũ mất HẲN, không ai báo đã sống lại${on ? " (chỉ có nhịp sống)" : ""} → nhịp chạy lại trong 30 phút, mất thêm MỘT câu cũng nghỉ không quá 30 phút`, r <= 1802 && again.length > 20 && Math.max(...again) <= 1802, [r, Math.max(...again), again.length]); }

  } if (part("h")) {
  // ---- h. mất câu trả lời mà cầu nối vẫn sống ----
  // MỘT hàm không bao giờ trả lời nữa, cầu nối vẫn sống: hỏi lại không thưa hơn 5 phút (3 giờ đầu), mà nhiều ngày cũng không dồn
  p = await open("flows"); p.hung.length = 0; p.reply.gateway_sync = () => p.HANG; r = gaps(await sends(p, "gateway_sync", 3 * 60 * MIN, 2500));
  check("một hàm im mãi (cầu nối sống nhờ câu trả lời của hàm khác, không cần nhịp sống) → hỏi lại 5 phút một lần, không thưa hơn", r.length > 30 && Math.max(...r) <= 305 && r[0] >= 30 && r[0] < 35 && r[2] > r[1] && r[1] > r[0], r.slice(0, 8));
  p = await open("monitor"); beats(p); silent(p); p.hung.length = 0; r = gaps(await sends(p, "history_live", 60 * MIN));
  // (mười hàm cùng im thì vài phút đã đủ 40 lệnh treo → trần 5 phút thành 10)
  check("mọi hàm im mà nhịp sống vẫn tới → các lần hỏi lại giãn 30 giây, 1, 2, 4 phút rồi không thưa hơn 10 phút trong giờ đầu", r.slice(0, 4).every((x, i) => Math.abs(x - 30 * 2 ** i) <= 4) && r.length >= 8 && Math.max(...r) <= 604, r);
  await rush(p, DAY - 60 * MIN); { const a = p.hung.length; await rush(p, 6 * DAY); check("…24 GIỜ / 7 NGÀY như vậy → dưới 300 / 950 lệnh treo (chỉ có trần 5 phút thì hàng nghìn)", a > 100 && a < 300 && p.hung.length < 950, [a, p.hung.length]); }
  if (!ONLY) { p = await open("flows"); beats(p); silent(p); p.hung.length = 0; await rush(p, 7 * DAY); check("…trang tốn nhất sau 7 ngày («Nhóm & Kịch bản», nhiều hàm riêng hơn) → dưới 1.150 lệnh treo", p.hung.length > 500 && p.hung.length < 1150, p.hung.length); }

  // cứ hai câu mất một: vẫn không rò luồng theo số nhịp
  p = await open("monitor"); let coin = 0; p.hung.length = 0; p.reply.history_live = () => ++coin % 2 ? p.HANG : LIVE;
  await rush(p, 6 * 60 * MIN); { const a = p.hung.length; if (!ONLY) await rush(p, 7 * DAY - 6 * 60 * MIN); check("cứ hai câu mất một, suốt 6 giờ / 7 ngày → dưới 200 / 600 lệnh treo (không chặn gì thì hàng nghìn)", a > 3 && a < 200 && p.hung.length < 600, [a, p.hung.length]); }

  // đồng hồ hệ thống lùi / nhảy: không ảnh hưởng gì
  for (const [name, h] of [["lùi 1 giờ", -1], ["nhảy tới 10 giờ", 10]]) {
    p = await open("monitor"); let k = 0; p.reply.history_live = () => ++k === 1 ? p.HANG : LIVE; await p.go(3000); p.skew += h * 60 * MIN; r = await sends(p, "history_live", 60000);
    check(`đồng hồ hệ thống ${name} lúc một câu đang mất → vẫn hỏi lại đúng hạn 30 giây`, r[0] >= 25 && r[0] <= 32 && r.length >= 12, r.slice(0, 3)); }

  // đợt đứng dài đã qua không làm nhịp «nhạy» mãi: mất hẳn câu trả lời → __uiAlive → mất thêm MỘT câu nữa thì nghỉ như lần đầu tiên, các lệnh của đợt trước không tính
  for (const [name, ms] of [["108 phút", 108 * MIN], ["24 giờ", DAY], ["7 ngày", 7 * DAY]]) {
    p = await open("monitor"); silent(p); await rush(p, ms); talk(p); p.js("window.__uiAlive()"); await p.go(MIN);
    let k = 0; p.reply.history_live = () => ++k === 1 ? p.HANG : LIVE; const t0 = p.T; while (k < 2 && p.T - t0 < 6 * 60 * MIN) await p.go(1000);
    check(`sau một đợt đứng ${name} mất hẳn câu trả lời rồi __uiAlive, mất thêm MỘT câu → nhịp chỉ nghỉ ~30 giây`, k === 2 && p.T - t0 <= 35000, (p.T - t0) / 1000); }
  // câu trả lời của lệnh gửi TRƯỚC __uiAlive về muộn: không được trừ vào số lệnh mất của đợt mới
  p = await open("monitor"); p.hung.length = 0; p.reply.history_live = () => p.HANG; await p.go(3000); p.js("window.__uiAlive()"); await p.go(3000);
  { const a = p.js("HELD"); await p.late(0, LIVE); const b = p.js("HELD"); await p.late(1, LIVE); check("câu trả lời của đợt cũ về muộn → không đếm sai số lệnh mất của đợt mới", a === 1 && b === 1 && p.js("HELD") === 0, [a, b, p.js("HELD")]); }

  } if (part("c")) {
  // ---- c. trả lời CHẬM: không gửi chồng ----
  p = await open("monitor"); p.hung.length = 0; p.reply.history_live = () => p.HANG; r = await during(p, 9000); const n1 = r.history_live;
  p.reply.history_live = undefined; await p.late(0, { ok: true, live: {}, now: 5 }); r = await during(p, 2000);
  check("một câu trả lời mất 9 giây → trong lúc đó không gửi lệnh thứ hai; về rồi thì nhịp kế tiếp hỏi tiếp", n1 === 1 && r.history_live === 1, [n1, r]);

  // lệnh A chậm, B mất hẳn, C (gửi sau cùng) đã trả lời; A về sau C: B vẫn là chuyện cũ, không được giữ nhịp trở lại
  p = await open("monitor"); p.js("stopMonitor()"); p.timers = []; p.hung.length = 0; p.reply.history_live = () => p.HANG; p.js("API().history_live(); API().history_live()"); p.reply.history_live = () => LIVE; p.js("API().history_live()"); await settle();
  const f1 = p.js("tickFree('history_live')"); await p.late(0, LIVE); check("câu trả lời của lệnh CŨ về sau câu mới hơn → nhịp vẫn mở (số lớn nhất đã trả lời không tụt lại)", f1 === true && p.js("tickFree('history_live')") === true, [f1, p.js("tickFree('history_live')")]);
  p = await open("monitor"); p.reply.history_live = () => { throw new Error("hỏng"); }; r = await during(p, MIN);
  check("Python trả về LỖI cũng là đã trả lời → nhịp 2 giây không đổi", r.history_live === 30, r);

  } if (part("d")) {
  // ---- d. một hàm hỏng riêng không kéo theo hàm khác ----
  p = await open("flows"); p.hung.length = 0; p.reply.gateway_sync = () => p.HANG; r = await during(p, 30 * MIN);
  check("chỉ gateway_sync không trả lời → trạng thái chạy vẫn đọc đủ nhịp, gateway_sync treo dưới 12", r.run_status === 720 && p.hung.length > 1 && p.hung.length < 12, [r.run_status, p.hung.length]);
  p = await open("monitor"); p.hung.length = 0; p.reply.run_status = () => p.HANG; r = await during(p, 30 * MIN);
  check("chỉ run_status không trả lời → nhịp «Theo dõi» chờ nó, treo dưới 12", p.hung.length > 1 && p.hung.length < 12 && r.history_live === p.hung.length, [p.hung.length, r.history_live]);
  p = await open("monitor"); p.hung.length = 0; p.reply.ai_screen_get = () => p.HANG; r = await during(p, 30 * MIN);
  check("chỉ ai_screen_get không trả lời → nhịp Telegram / AI 30 giây chờ nó, treo dưới 24 (mỗi nhịp hỏi hai lần)", p.hung.length > 1 && p.hung.length < 24 && r.history_live === 900, [p.hung.length, r]);
  // bước mới nhất xong đúng lúc lần nạp lịch sử trước còn kẹt, rồi máy KHÔNG có bước nào nữa: vẫn phải được nạp khi nhịp mở lại
  p = await open("monitor"); p.js("MON.machine = 'M1'"); { let t = 1; p.reply.history_live = () => ({ ok: true, live: { M1: { last: { t } } }, now: t }); p.reply.history_machine = () => ({ ok: true, events: [] }); await p.go(4000);
    p.reply.history_machine = () => p.HANG; t = 2; await p.go(4000); t = 3; await p.go(10000); p.reply.history_machine = () => ({ ok: true, events: [] }); r = await during(p, 40000);
    check("bước CUỐI xong lúc nhịp lịch sử đang bị giữ → vẫn được nạp sau đó, đúng một lần", r.history_machine === 1, r); }
  p = await open("monitor"); p.js("MON.machine = 'M1'"); let t = 0; p.reply.history_live = () => ({ ok: true, live: { M1: { last: { t: ++t } } }, now: t });
  p.reply.history_machine = () => ({ ok: true, events: [] }); await p.go(4000); p.hung.length = 0; p.reply.history_machine = () => p.HANG; r = await during(p, 30 * MIN);
  check("chỉ history_machine không trả lời, máy vẫn có bước mới liên tục → phần «đang chạy» vẫn 2 giây một lần, history_machine treo dưới 12", r.history_live === 900 && p.hung.length > 1 && p.hung.length < 12, [r.history_live, p.hung.length]);
  p.reply.history_machine = () => ({ ok: true, events: [] }); p.js("window.__uiAlive()"); r = await during(p, 4000); check("…trả lời lại được → lịch sử được nạp tiếp (bước mới không bị bỏ quên)", r.history_machine >= 1, r);

  } if (part("e")) {
  // ---- e. gọi TAY không bị chặn ----
  p = await open("monitor"); p.reply.history_live = () => p.HANG; await p.go(5000); p.reply.history_live = () => ({ ok: true, live: { M9: { last: { t: 1 } } }, now: 9 });
  p.posted.length = 0; p.el("#btn-mon-refresh").onclick(); await settle(); r = tally(p.posted);
  check("bấm «Tải lại» lúc nhịp đang chờ → hỏi NGAY, vẽ lại, nạp lại lịch sử đang xem", r.history_live === 1 && p.js("!!MON.live.M9"), r);
  r = await during(p, 4000); check("…được trả lời → nhịp chạy lại luôn, không chờ hết hạn", r.history_live === 2, r);
  p = await open("flows"); p.js("var __paint = 0; renderGroupCards = () => { __paint++; }"); p.reply.run_status = () => p.HANG; await p.go(5000); p.reply.run_status = undefined;
  p.posted.length = 0; const before = p.js("__paint"); p.js("pollStatus()"); await settle(); r = tally(p.posted);
  check("pollStatus() sau một cú bấm lúc nhịp đang chờ → hỏi NGAY, vẽ lại dù không có gì đổi, vẫn hỏi đồng bộ web nạp", r.run_status === 1 && r.gateway_sync === 1 && p.js("__paint") === before + 1, [r, before, p.js("__paint")]);
  p = await open("devices"); p.reply.esp_scan = () => p.HANG; await p.go(3 * MIN); p.posted.length = 0; p.js("SCANNING = false; refreshCurrentView(true)"); await settle();
  check("bấm «Nạp lại» lúc lượt tự đọc lại đang chờ → vẫn quét", p.posted.includes("esp_scan"), p.posted);

  } if (part("g")) {
  // ---- g. «Dữ liệu lúc hh:mm»: số liệu cũ quá 30 giây thì nói ra, có số mới là mất ----
  const note = (p) => { const n = p.js("MON.note"); return !n || n.hidden ? "" : n.textContent; }, hhmm = (ms, day) => p.js(`monClock(${ms / 1000}, ${!!day})`).slice(0, -3);
  const first = async () => { const q = await open("monitor"); q.put = []; q.el("#mon-live").before = (x) => q.put.push(x); return q; };
  p = await first(); await p.go(5 * MIN); check("số liệu đang chạy đều → không có dòng «Dữ liệu lúc…»", note(p) === "" && p.put.length === 0, [note(p), p.put.length]);
  p.skew += 5 * 60 * MIN + 17000; await p.go(4000); check("…đồng hồ hệ thống nhảy mà số liệu vẫn mới → vẫn không hiện, không nháy lên lần nào", note(p) === "" && p.put.length === 0, [note(p), p.put.length]);
  { const when = p.T + p.skew; silent(p); await p.go(28000); const n1 = note(p); await p.go(8000); const n2 = note(p); await p.go(20 * MIN); const n3 = note(p);
    check("Python im: dưới 30 giây chưa nói gì, quá 30 giây hiện «Dữ liệu lúc hh:mm» của lần hỏi được cuối cùng, giữ nguyên giờ đó", n1 === "" && [hhmm(when), hhmm(when - 2000)].map(x => "Dữ liệu lúc " + x).includes(n2) && n3 === n2 && /^Dữ liệu lúc \d\d:\d\d$/.test(n2), [n1, n2, n3, hhmm(when)]);
    check("…là đúng MỘT dòng, đặt ngay trên danh sách máy, kiểu chữ sẵn có của trang", p.put.length === 1 && p.put[0].className === "api-note" && p.put[0] === p.js("MON.note"), p.put.length);
    talk(p); p.js("window.__uiAlive()"); await p.go(2000); check("…có số mới → dòng đó mất ngay", note(p) === "" && p.put.length === 1, note(p));
    silent(p); await rush(p, 13 * 60 * MIN); check("số liệu cũ quá nửa ngày → kèm ngày / tháng", /^Dữ liệu lúc \d\d\/\d\d \d\d:\d\d$/.test(note(p)), note(p)); }
  p = await first(); p.reply.run_status = () => { throw new Error("hỏng"); }; await p.go(40000); check("Python trả lời LỖI mãi (số liệu không mới lên) → cũng hiện", note(p) !== "", note(p));
  p = await first(); p.js("stopMonitor()"); await p.go(10 * MIN); p.js("startMonitor()"); await settle(); await p.go(4000); check("rời trang 10 phút rồi quay lại → số mới về ngay, không nháy dòng cũ", p.put.length === 0, p.put.length);
  // hai lượt hỏi chồng nhau (bấm «Tải lại» lúc nhịp đang chờ), lượt CŨ về sau: không đè số cũ lên số mới
  p = await open("monitor"); p.js("stopMonitor()"); p.timers = []; p.hung.length = 0; p.reply.history_live = () => p.HANG; p.js("pollMonitor(true)"); await settle(); await p.go(9000);
  p.reply.history_live = () => ({ ok: true, live: { MOI: { last: { t: 9 } } }, now: 9 }); p.js("pollMonitor()"); await settle(); await p.late(0, { ok: true, live: { CU: { last: { t: 1 } } }, now: 1 });
  check("câu trả lời của lượt hỏi CŨ về sau lượt mới → giữ số mới", p.js("Object.keys(MON.live).join()") === "MOI", p.js("Object.keys(MON.live).join()"));
  // hai loại số liệu của một lượt xét riêng: lượt MỚI hỏng một nửa (history_live trả ok:false) thì nửa trạng thái chạy của nó vẫn là số mới nhất
  const names = (o) => p.js(`Object.keys(${o}).join()`), quiet = async (v) => { const q = await open(v); q.js("stopMonitor(); stopStatusPoll()"); q.timers = []; q.hung.length = 0; return q; };
  p = await quiet("monitor"); p.reply.history_live = p.reply.run_status = () => p.HANG; p.js("pollMonitor(true)"); await settle();
  p.reply.history_live = () => ({ ok: false }); p.reply.run_status = () => ({ MOI: {} }); p.js("pollMonitor()"); await settle(); const half = names("RUN_STATUS");
  for (const [n, say] of p.hung.splice(0)) say(n === "run_status" ? { CU: {} } : { ok: true, live: { CU: {} }, now: 1 }); await settle();
  check("lượt mới có history_live hỏng, lượt CŨ về sau → trạng thái chạy vẫn là của lượt mới; phần «đang chạy» lấy của lượt cũ (chưa có gì mới hơn)", half === "MOI" && names("RUN_STATUS") === "MOI" && names("MON.live") === "CU", [half, names("RUN_STATUS"), names("MON.live")]);
  // trạng thái chạy của hai trang kia: lượt cũ về muộn không đè, kể cả khi lượt mới là của trang «Theo dõi»
  for (const by of ["pollStatus()", "pollMonitor()"]) {
    p = await quiet("flows"); p.js("var __paint = 0; renderGroupCards = () => { __paint++; }"); p.reply.run_status = () => p.HANG; p.js("pollStatus(false); pollStatus()"); await settle();
    p.reply.run_status = () => ({ MOI: {} }); p.js(by); await settle(); const n0 = p.js("__paint"); await p.late(0, { CU: {} }); const n1 = p.js("__paint"); await p.late(1, { CU: {} });
    check(`trang «Nhóm & Kịch bản»: trạng thái máy của lượt hỏi CŨ về sau lượt mới (${by}) → giữ số mới; lượt cũ gọi tay thì vẫn vẽ lại, bằng số mới`, names("RUN_STATUS") === "MOI" && n1 === n0 && p.js("__paint") === n0 + 1, [names("RUN_STATUS"), n0, n1, p.js("__paint")]); }
  // tuổi tính từ lúc HỎI: câu trả lời đi mất 40 giây thì lúc tới nơi số liệu đã cũ 40 giây
  p = await quiet("monitor"); { const when = p.T + p.skew; p.reply.history_live = () => p.HANG; p.js("pollMonitor(true)"); await settle(); await p.go(40000); await p.late(0, LIVE);
    check("câu trả lời đi mất 40 giây → hiện luôn «Dữ liệu lúc…» với giờ lúc HỎI", note(p) === "Dữ liệu lúc " + hhmm(when), [note(p), hhmm(when)]); }
  // hai trang «Nhóm & Kịch bản», «Thiết bị»: cùng một dòng đó, ở đầu trang đang mở
  const age = (p) => { const n = p.js("RUN_DATA.note"); return !n || n.hidden ? "" : n.textContent; };
  p = await open("flows"); { const put = []; p.el(".view.active").prepend = (x) => put.push([p.el(".view.active").id, x]); await p.go(5 * MIN); const n0 = age(p), when = p.T + p.skew; silent(p); await p.go(28000); const n1 = age(p); await p.go(9000); const n2 = age(p);
    check("trang «Nhóm & Kịch bản»: Python im quá 30 giây → một dòng «Dữ liệu lúc hh:mm» ở đầu trang", n0 === "" && n1 === "" && [hhmm(when), hhmm(when - 2500)].map(x => "Dữ liệu lúc " + x).includes(n2) && put.length === 1 && put[0][1].className === "api-note", [n0, n1, n2, put.length]);
    view(p, "devices"); await p.go(3 * MIN); check("…sang trang «Thiết bị» lúc vẫn im → cũng dòng đó, dời sang trang mới một lần", age(p) === n2 && put.map(x => x[0]).join() === "view-flows,view-devices" && put[0][1] === put[1][1], [age(p), put.map(x => x[0])]);
    talk(p); p.js("window.__uiAlive()"); await p.go(2500); check("…có số mới → mất ngay", age(p) === "" && put.length === 2, [age(p), put.length]);
    view(p, "overview"); p.js("stopStatusPoll()"); silent(p); p.js("pollStatus()"); await p.go(40000); for (const [n, say] of p.hung) if (n === "run_status") say({}); await settle();
    check("…trang khác không hẹn giờ hỏi trạng thái → không đặt dòng đó vào (không ai gỡ)", age(p) === "" && put.length === 2, [age(p), put.map(x => x[0])]); }

  } if (part("f")) {
  // ---- f. bảng AUTO_CALLS phủ đủ các hàm mà lượt tự đọc lại của từng trang thật sự gọi ----
  for (const v of ["overview", "monitor", "devices", "esp", "flows", "ai", "gateway", "alerts", "wallets"]) {
    p = await open(v); p.reply.gateway_get = () => ({ url: "https://x.test", has_key: true }); p.reply.gateway_pools = () => ({ ok: true, pools: [] }); p.reply.gateway_pool = () => ({ ok: true, code: "p1" });
    p.reply.sys_overview = () => ({ ok: true, system: {}, packages: [], tools: [], pkgs_ok: 0, pkgs_total: 0 });
    p.js("ordersCfg = () => ({ pool: 'p1' }); GW_POOL = null; adoptGwSteps = () => {}; renderSteps = () => {}; renderOrdersUi = () => {}; SCANNING = false; OV_JOB_POLL = null"); p.timers = []; p.posted.length = 0;
    p.js("refreshCurrentView(false)"); await settle(); if (p.posted.includes("esp_scan")) p.js("window.__scanDone()"); await settle();
    const gate = JSON.parse(p.js("JSON.stringify(autoCalls())")), miss = p.posted.filter(n => !gate.includes(n));
    check(`tự đọc lại ở trang «${v}»: mọi hàm nó gọi đều nằm trong bảng chờ`, p.posted.length > 0 && miss.length === 0, [[...new Set(p.posted)], gate]);
  } }
  process.stdout.write(JSON.stringify(res)); process.exit(0);
})().catch(e => { process.stdout.write(JSON.stringify(res.concat([[false, "bài kiểm chạy tới cuối", String(e && e.stack)]]))); process.exit(0); });
"""

# Bỏ từng chốt trên bản sao tạm: (tệp, đoạn cũ, đoạn mới, chữ phải có trong tên phép kiểm ĐỎ)
BREAKS = {
    "nhịp «Theo dõi» không chờ": ("monitor.js", 'if (tickFree("history_live", "run_status")) pollMonitor(true);', "pollMonitor(true);", "«monitor» im hẳn"),
    "nhịp trạng thái chạy không chờ": ("run.js", 'if (tickFree("run_status")) pollStatus(false);', "pollStatus(false);", "«flows» im hẳn"),
    "nhịp Telegram / AI không chờ": ("main.js", 'if (!tickFree("telegram_get", "ai_screen_get")) return;', "", "im hẳn"),
    "tự đọc lại không chờ": ("core.js", "if (tickFree(...autoCalls())) refreshCurrentView(false);", "refreshCurrentView(false);", "«devices» im hẳn"),
    "đồng bộ web nạp không chờ": ("run.js", 'if (force || tickFree("gateway_sync")) refreshGwSync();', "refreshGwSync();", "chỉ gateway_sync"),
    "lịch sử máy không chờ": ("monitor.js", 'if (auto && !tickFree(orders ? "history_orders" : "history_machine")) return;', "", "chỉ history_machine"),
    "nhịp «Theo dõi» không chờ run_status": ("monitor.js", 'tickFree("history_live", "run_status")', 'tickFree("history_live")', "chỉ run_status"),
    "nhịp Telegram / AI không chờ ai_screen_get": ("main.js", 'tickFree("telegram_get", "ai_screen_get")', 'tickFree("telegram_get")', "chỉ ai_screen_get"),
    "ghi dấu lịch sử trước khi được gửi": ("monitor.js", '  const orders = MON.tab !== "machine";', '  MON.sig = sig;\n  const orders = MON.tab !== "machine";', "bước CUỐI"),
    "chờ mãi, không có hạn": ("core.js", "return now - last >= (", "return now - last >= Infinity * (", "mất hẳn MỘT"),
    "hạn không giãn": ("core.js", "TICK_WAIT_MS * 2 ** (lost - 1)", "TICK_WAIT_MS", "im hẳn"),
    "không có trần 5 phút": ("core.js", "Math.min(wait, TICK_WAIT_MAX_MS)", "wait", "một hàm im mãi"),
    "trần áp cả khi cầu nối im": ("core.js", "newest <= LIFE_SEQ ?", "true ?", "im hẳn 24 GIỜ"),
    "trả lời của hàm khác không tính là còn sống": ("core.js", "LIFE_SEQ = ANSWER_SEQ = CALL_SEQ;", "ANSWER_SEQ = CALL_SEQ;", "một hàm im mãi"),
    "nhịp sống không có tác dụng": ("core.js", "window.__uiBeat = () => { LIFE_SEQ = CALL_SEQ; };", "window.__uiBeat = () => {};", "chỉ có nhịp sống"),
    "nhịp sống xoá luôn chuyện đã mất": ("core.js", "window.__uiBeat = () => { LIFE_SEQ = CALL_SEQ; };", "window.__uiBeat = () => window.__uiAlive();", "mọi hàm im mà nhịp sống"),
    "__uiAlive không có tác dụng": ("core.js", "CALLS.forEach(c => { c.seen = CALL_SEQ; });", "", "(__uiAlive)"),
    "không chặn chung": ("core.js", " * 2 ** Math.floor(HELD / TICK_HELD_STEP)", "", "24 GIỜ / 7 NGÀY như vậy"),
    "chặn chung quá gắt": ("core.js", "TICK_HELD_STEP = 40", "TICK_HELD_STEP = 4", "một hàm im mãi"),
    "không có trần tuyệt đối": ("core.js", "TICK_CAP_MS = 1800000", "TICK_CAP_MS = Infinity", "không ai báo đã sống lại"),
    "trần tuyệt đối gấp đôi": ("core.js", "TICK_CAP_MS = 1800000", "TICK_CAP_MS = 3600000", "không ai báo đã sống lại"),
    "trần tuyệt đối 15 phút": ("core.js", "TICK_CAP_MS = 1800000", "TICK_CAP_MS = 900000", "im hẳn 24 GIỜ"),
    "trần tuyệt đối tính riêng từng hàm cả lúc im hẳn": ("core.js", "newest <= ANSWER_SEQ ? last : SENT_AT", "last", "24 GIỜ / 7 NGÀY như vậy"),
    "trần tuyệt đối luôn tính chung": ("core.js", "newest <= ANSWER_SEQ ? last : SENT_AT", "SENT_AT", "mất thêm MỘT câu cũng nghỉ"),
    "__uiAlive không quên các lệnh của đợt trước": ("core.js", "ALIVE_SEQ = CALL_SEQ; HELD = 0; ", "ALIVE_SEQ = CALL_SEQ; ", "chỉ nghỉ ~30 giây"),
    "trả lời muộn của đợt trước trừ nhầm": ("core.js", "if (id > ALIVE_SEQ) HELD--;", "HELD--;", "không đếm sai số lệnh mất"),
    "đo hạn từ lệnh mất CŨ nhất": ("core.js", "newest = id; last = at;", "newest = id; last = last || at;", "một hàm im mãi"),
    "trả lời về mà không mở nhịp": ("core.js", "p.then(back, back);", "", "nhịp 2 giây chạy lại NGAY"),
    "bị từ chối không tính là đã trả lời": ("core.js", "p.then(back, back);", "p.then(back, () => {});", "trả về LỖI"),
    "số đã trả lời tụt lại": ("core.js", "c.seen = Math.max(c.seen, id);", "c.seen = id;", "không tụt lại"),
    "dùng đồng hồ hệ thống": ("core.js", "performance.now()", "Date.now()", "đồng hồ hệ thống lùi"),
    "tuổi số liệu theo đồng hồ hệ thống": ("core.js", "performance.now()", "Date.now()", "đồng hồ hệ thống nhảy mà"),
    "tuổi tính từ lúc trả lời": ("core.js", "  Object.assign(o, ask);", "  Object.assign(o, ask, { at: performance.now(), wall: Date.now() / 1000 });", "với giờ lúc HỎI"),
    "«Theo dõi»: sổ lượt ghi trước khi có trả lời": ("monitor.js", "  const ask = askData();\n", "  const ask = askData(); MON.turn = ask.turn; MON.at = ask.at; MON.wall = ask.wall;\n", "quá 30 giây hiện"),
    "không ai xem tuổi số liệu": ("monitor.js", "setInterval(() => { monAge(); ", "setInterval(() => { ", "quá 30 giây hiện"),
    "có số mới mà dòng cũ còn": ("core.js", "  o.note.hidden = !old;\n", "", "dòng đó mất ngay"),
    "mỗi nhịp đặt lại dòng đó": ("core.js", "  if (o.where !== where) { ", "  { ", "đúng MỘT dòng"),
    "đổi trang mà dòng đó nằm lại trang cũ": ("core.js", "  if (o.where !== where) { ", "  if (!o.where) { ", "dời sang trang mới"),
    "không ai xem tuổi trạng thái chạy": ("run.js", "setInterval(() => { statusAge(); ", "setInterval(() => { ", "ở đầu trang"),
    "đặt dòng đó vào trang không hẹn giờ": ("run.js", "if (view && STATUS_TIMER)", "if (view)", "không ai gỡ"),
    "số cũ đè số mới": ("core.js", "  if (ask.turn < o.turn) return false;\n", "", "của lượt hỏi CŨ về sau lượt mới → giữ số mới"),
    "«Theo dõi»: gán trạng thái chạy trước khi kiểm lượt cũ": ("monitor.js", "if (st && takeData(RUN_DATA, ask)) RUN_STATUS = st;", "if (st) RUN_STATUS = st;", "trạng thái chạy vẫn là của lượt mới"),
    "«Theo dõi»: xét hai loại số liệu chung một sổ": ("monitor.js", "if (r && r.ok && takeData(MON, ask))", "if (r && r.ok && ask.turn >= RUN_DATA.turn && takeData(MON, ask))", "lấy của lượt cũ"),
    "gán RUN_STATUS trước khi kiểm lượt cũ": ("run.js", "if (takeData(RUN_DATA, ask)) RUN_STATUS = got;", "RUN_STATUS = got; if (takeData(RUN_DATA, ask));", "trạng thái máy của lượt hỏi CŨ"),
    "lượt cũ về muộn vẫn vẽ lại": ("run.js", "  else if (!force) return; ", "", "trạng thái máy của lượt hỏi CŨ"),
    "gọi tay về muộn thì bỏ, không vẽ lại": ("run.js", "  else if (!force) return; ", "  else return; ", "trạng thái máy của lượt hỏi CŨ"),
    "gọi tay cũng bị chặn": ("run.js", "async function pollStatus(force = true) {", 'async function pollStatus(force = true) {\n  if (!tickFree("run_status")) return;', "pollStatus() sau một cú bấm"),
    "bảng AUTO_CALLS thiếu": ("core.js", '"list_devices", "ios_list", "esp_missing"', '"list_devices", "esp_missing"', "nằm trong bảng chờ"),
}


def static_part():
    print("== a. Kiểm tĩnh ==")
    srcs = {n: open(os.path.join(WEB, n), encoding="utf-8").read() for n in page_scripts()}
    beats = sorted((n, m) for n, s in srcs.items() for m in re.findall(r"setInterval\((.{0,70})", re.sub(r"(?m)^\s*//.*", "", s)))
    known = [("core.js", "() => { const s = el.querySelector"), ("core.js", "() => { if (tickFree(...autoCalls()))"), ("main.js", "() => {   // hỏi tới khi được"),
             ("main.js", "() => {"), ("monitor.js", '() => { monAge(); if (tickFree("history_live", "run_status"))'), ("run.js", '() => { statusAge(); if (tickFree("run_status")) pollStatus(false)')]
    ok(len(beats) == 6 and all(any(b[0] == n and b[1].startswith(s) for b in beats) for n, s in known),
       "đúng sáu setInterval: bốn nhịp hỏi Python (đều qua tickFree) + đếm giây của toast + chờ cầu nối; thêm nhịp mới thì phải xét ở đây", beats)


def run(node, web, cfg, only=""):
    code = I.HARNESS[:I.HARNESS.index("\n(async () => {\n  let p;")] + CASES
    env = dict(os.environ, IPF_ONLY=only)
    try:
        r = nodejs.run([node, "-e", code, web, cfg], capture_output=True, text=True, encoding="utf-8", timeout=300, env=env)
    except subprocess.TimeoutExpired:
        return [[False, "chạy xong mã giao diện trong 5 phút", None]]
    try:
        return json.loads(r.stdout)
    except ValueError:
        return [[False, "chạy được mã giao diện bằng node", (r.returncode, r.stdout[-300:], r.stderr[-900:])]]


def main():
    static_part()
    node = shutil.which("node")
    if not node:
        print("  (BỎ QUA phần chạy mã giao diện: máy không có node)")
    else:
        real = I.pywebview_js()
        tmp = tempfile.mkdtemp(prefix="uiticks-")
        try:
            cfg = os.path.join(tmp, "cfg.json")
            beat = re.search(r'^    BEAT = "(.+)"$', open(os.path.join(os.path.dirname(WEB), "gui.py"), encoding="utf-8").read(), re.M).group(1)      # đúng chuỗi app đẩy lên
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump({"beat": beat, "files": page_scripts(), "api": (real or (I.API_JS, ""))[0], "finish": (real or ("", I.FINISH_JS))[1], "shim": I.webdev.SHIM}, f)
            print("== b. Mã thật của cả trang, Python im / chậm / mất câu trả lời ==")
            where, now = {}, ""                 # tên phép kiểm → phần chứa nó
            for good, name, ctx in run(node, WEB, cfg):
                if name.startswith("§"):
                    now = name[1:]
                    continue
                where[name] = now
                ok(good, name, json.dumps(ctx, ensure_ascii=False)[:900])
            print("== c. Tự chứng minh: bỏ từng chốt (bản sao tạm) → phép kiểm tương ứng ĐỎ ==")

            def broken(k):                      # chỉ chạy lại phần có phép kiểm phải đỏ
                name, old, new, want = BREAKS[k]
                parts = {s for n, s in where.items() if want in n}
                if len(parts) != 1:
                    return ["(chữ «%s» phải nằm trong đúng một phần: %s)" % (want, sorted(parts))]
                web = tempfile.mkdtemp(dir=tmp)
                for n in page_scripts():
                    src = open(os.path.join(WEB, n), encoding="utf-8").read()
                    if n == name:
                        if old not in src:
                            return ["(không thấy đoạn mã cần bỏ)"]          # không chứa `want` → bài này đỏ
                        src = src.replace(old, new)
                    with open(os.path.join(web, n), "w", encoding="utf-8") as f:
                        f.write(src)
                return [r[1] for r in run(node, web, cfg, parts.pop()) if not r[0]]
            with ThreadPoolExecutor(2) as pool:
                for what, bad in zip(BREAKS, pool.map(broken, BREAKS)):
                    ok(any(BREAKS[what][3] in b and not b.startswith("(") for b in bad), what, bad[:6])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
