#!/usr/bin/env python3
"""
stepexec.py — chạy MỘT BƯỚC của kịch bản trên một máy: bảng loại bước, thế {{biến}}, mô tả bước (đã che dữ liệu riêng), bấm / gõ / dò chữ / dò ảnh
có kiểm lại, ảnh mẫu + kiểm màn hình trước bước. Đây là bộ chạy bước DUY NHẤT của app — kịch bản thường (engine.run_step), lúc nhận đơn
(jobflow.JobFlow), «thử bước» trong trình sửa và cầu nối AI (control.run_steps) đều đi qua exec_step ở đây.

Dạng của một bước (dict JSON) — xem phần đầu engine.py.

Chỉ dùng các thao tác cơ bản của máy (để test được bằng máy giả):
  nav.h.send(cmd, wait)  nav.h.wait_connected(t)
  nav.e.screenshot()  nav.e.read_text(img)  nav.e.find_text(chữ, img)
  nav.tap_at(x, y, click=False, verify=hàm_kiểm_ảnh)
"""
from __future__ import annotations
import contextlib, json, os, re, time

import keyfocus
from eyes import IMAGE_TOO_MANY, decode_image, norm_text, text_has

# MỌI loại bước mà bộ chạy (exec_step) biết làm — bảng gốc DUY NHẤT. Trình sửa trong giao diện (app/web/steps.js: STEP_LABEL + bảng chọn hành
# động), lời mô tả công cụ cho AI (control.py) và ảnh mẫu (screencheck.CHECK_TYPES) phải khớp bảng này — có phép thử canh.
STEP_TYPES = ("tap", "tap_text", "tap_image", "tap_if", "type", "key", "combo", "home", "launch", "wait", "wait_text", "assert_text",
              "swipe", "hold", "hold_text")


INPUT_TYPES = ("tap", "tap_text", "tap_image", "tap_if", "type", "key", "combo", "launch", "home",
               "swipe", "hold", "hold_text")                                    # bước có (thể) gửi thao tác vào máy


SWIPE_DIRS = {"left": "trái", "right": "phải", "up": "lên", "down": "xuống"}


KEYS = ("enter", "return", "tab", "esc", "back", "space")


COMBO_MODS = ("gui", "cmd", "ctrl", "alt", "shift")


def combo_keys(value) -> str:
    """Chuẩn hoá + kiểm một tổ hợp phím: các phím bổ trợ rồi ĐÚNG MỘT phím cuối («gui h», «GUI+Space», «ctrl shift 4»).
    Sai dạng → ConfigError (không gửi thứ gì lạ xuống board)."""
    toks = str(value or "").lower().replace("+", " ").split()
    last = toks[-1] if toks else ""
    if not toks or len(toks) > 6 or any(t not in COMBO_MODS for t in toks[:-1]) \
            or not (last in ("enter", "return", "tab", "space") or (len(last) == 1 and 33 <= ord(last) <= 126)):
        raise ConfigError("tổ hợp phím phải có dạng «gui h», «gui space», «ctrl space»: các phím bổ trợ "
                          "(gui/cmd, ctrl, alt, shift) rồi MỘT phím cuối")
    return " ".join(toks)


def key_dialogs_on(nav) -> bool:
    """Máy này bật cờ «bấm hộp thoại bằng phím» (store «key_dialogs», lệnh `farm keydialogs`): iPhone đang bật Full Keyboard Access. Nơi tạo Nav đặt sẵn."""
    return getattr(nav, "key_dialogs", False) is True


def refuse_fka_combo(keys: str) -> None:
    """Full Keyboard Access có lệnh mặc định nguy hiểm đều mang đủ ctrl + alt + cmd: P (Pass-Through — đã làm tính năng đứng chết), R (khởi động lại — máy
    bypass không được khởi động lại), S (SOS). `keys` = tổ hợp đã chuẩn hoá (combo_keys); mang đủ ba phím bổ trợ đó → ConfigError, không gửi gì."""
    mods = {"gui" if t == "cmd" else t for t in keys.split()[:-1]}
    if {"ctrl", "alt", "gui"} <= mods:
        raise ConfigError("tổ hợp «%s» bị chặn: máy này bật Full Keyboard Access, các tổ hợp ctrl + alt + cmd là lệnh hệ thống của nó (khởi động lại máy, SOS, "
                          "ngắt bàn phím) — chưa gửi gì" % keys)


STEP_GAP = 0.35


# Chụp màn hình giờ gần như tức thì (trước đây mỗi ảnh tự trễ ~1 giây vì phải khởi động lệnh chụp, vô tình
# đủ cho hiệu ứng chuyển màn của iOS chạy xong). Bước «nhìn MỘT lần rồi quyết» (bấm chữ, kiểm chữ, giữ chữ)
# vì thế phải chờ màn hình đứng yên trước khi nhìn — nếu không sẽ đọc phải khung hình đang trượt dở.
LOOK_SETTLE = 0.9


WAIT_TEXT_TIMEOUT = 15   # bước «chờ thấy chữ» không ghi thời gian chờ → chờ tối đa chừng này giây (trình sửa cũng hiện đúng con số này)


FRESH_SETTLE = 2.0       # nghỉ sau khi «tắt hẳn rồi mở mới» một app, cho app kịp lên màn hình
RELAUNCH_HOME = 1.0      # nghỉ sau khi về màn hình chính, TRƯỚC khi tắt hẳn app (cho app nhả bàn phím — xem bước «launch»)


PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*\}\}")


class ConfigError(Exception):
    """Cấu hình bước sai (lỗi phía người cấu hình/tool, không phải lỗi của khách)."""


class InputError(Exception):
    """Dữ liệu của khách không dùng được (vd mật khẩu có ký tự tool không gõ được)."""


class Aborted(Exception):
    """Người vận hành bấm «Dừng ngay»."""


def uses_var(text, name: str) -> bool:
    """Chữ của bước có dùng biến {{name}} không (chấp nhận cả «{{ name }}» có khoảng trắng — subst cũng nhận như vậy)."""
    return any(m.group(1) == name for m in PLACEHOLDER.finditer(str(text or "")))


def strict_ident(ident) -> bool:
    """Gói cần nhận diện THÊM (chữ phụ / quét hết danh sách / đã chốt một ô) — không được mua theo «chữ gói + giá» đơn thuần."""
    return bool(ident) and bool(ident.get("need") or ident.get("deny") or ident.get("scan") == "all" or ident.get("fp"))


def subst(text: str, vars: dict) -> str:
    """Thế {{biến}} bằng giá trị thật. Biến không có giá trị → lỗi cấu hình (không gõ nguyên chữ {{…}})."""
    def rep(m):
        k = m.group(1)
        if vars.get(k) is None:
            raise ConfigError("bước dùng biến {{%s}} nhưng đơn không có giá trị này" % k)
        return str(vars[k])
    return PLACEHOLDER.sub(rep, text)


def show(text: str, vars: dict) -> str:
    """Chữ để GHI NHẬT KÝ: chỉ thế các biến về gói ({{package.*}}), giữ nguyên tên biến bí mật."""
    def rep(m):
        k = m.group(1)
        return str(vars[k]) if k.startswith("package.") and vars.get(k) is not None else m.group(0)
    return PLACEHOLDER.sub(rep, text)


def alternatives(text: str) -> list:
    """«1050|1,050» → ['1050', '1,050'] (dùng cho bước dò chữ)."""
    return [a.strip() for a in text.split("|") if a.strip()]


def placeholders(steps) -> list:
    """Các tên biến xuất hiện trong danh sách bước (để hỏi giá trị khi chạy thử)."""
    return sorted(set(PLACEHOLDER.findall(json.dumps(steps, ensure_ascii=False))))


def describe(step: dict, vars: dict | None = None) -> str:
    return _describe(step, vars or {}) + (" (bỏ qua nếu lỗi)" if step.get("optional") else "")


def _describe(step: dict, vars: dict) -> str:
    t = step.get("type")
    if t == "tap":
        return f"Tap ({step.get('x')},{step.get('y')})"
    if t in ("tap_text", "wait_text", "assert_text"):
        name = {"tap_text": "Tap chữ", "wait_text": "Chờ chữ", "assert_text": "Kiểm chữ"}[t]
        out = f"{name} «{show(str(step.get('text') or ''), vars)}»"
        if t != "wait_text" and str(step.get("near") or "").strip():
            out += " có «%s» %s" % (show(str(step.get("near")), vars), NEAR_DIRS.get(str(step.get("near_dir") or "below"), "ngay dưới"))
        if t != "wait_text" and str(step.get("scroll") or "") in SWIPE_DIRS:
            out += " (chưa thấy thì lướt %s)" % SWIPE_DIRS[str(step.get("scroll"))]
        if is_sheet(step):
            out += " (nút của bảng mua «%s»)" % show(str(step.get("sheet")), vars)
        if t == "wait_text" and str(step.get("with") or "").strip():
            out += " (cùng «%s»)" % show(str(step.get("with")), vars)
        return out + (_ai_after_note(step) if t == "wait_text" else "") + (" · mốc tiền" if step.get("money") is True else "")
    if t == "tap_image":
        try:
            size = "%d×%d" % (int(step.get("w")), int(step.get("h")))
        except (TypeError, ValueError, OverflowError):
            size = ""
        return ("Bấm vào vùng ảnh " + size).strip()
    if t == "tap_if":
        cases = step.get("cases") if isinstance(step.get("cases"), list) and step.get("cases") else [step]
        def one(c):
            seen = show(str(c.get("text") or ""), vars)
            if c.get("key"):
                return "Nếu thấy chữ «%s» thì nhấn phím %s" % (seen, str(c.get("key")).strip().lower())
            then = str(c.get("then_key") or "").strip().lower()
            tail = (" (bấm không ăn thì nhấn phím %s)" % then) if then else ""
            if isinstance(c.get("at"), (list, tuple)) and len(c["at"]) == 2:
                return "Nếu thấy chữ «%s» thì bấm tại (%s, %s)%s" % (seen, c["at"][0], c["at"][1], tail)
            return "Nếu thấy chữ «%s» thì bấm «%s»%s" % (seen, show(str(c.get("tap") or "") or str(c.get("text") or ""), vars), tail)
        out = "; ".join(one(c) for c in cases if isinstance(c, dict))
        if step.get("image"):
            out += " (hoặc thấy hình mẫu thì bấm vào hình)"
        if str(step.get("until") or "").strip():
            out += " (xong khi thấy «%s»)" % show(str(step.get("until")), vars) + _ai_after_note(step)
        return out
    if t == "type":
        return ("Xoá ô rồi gõ" if _truthy(step.get("clear")) else "Gõ") + f" «{show(str(step.get('text') or ''), vars)}»"
    if t == "key":
        return f"Phím {step.get('name')}"
    if t == "combo":
        return f"Tổ hợp {step.get('keys')}"
    if t == "launch":
        return f"Mở app {step.get('app')}" + (" (tắt hẳn rồi mở mới)" if step.get("fresh") else "")
    if t == "wait":
        return f"Chờ {step.get('seconds')}s"
    if t == "home":
        return "Về màn hình chính"
    if t == "swipe":
        if step.get("dir"):
            return "Vuốt %s" % SWIPE_DIRS.get(step.get("dir"), step.get("dir"))
        return "Vuốt (%s,%s) → (%s,%s)" % (step.get("x1"), step.get("y1"), step.get("x2"), step.get("y2"))
    if t == "hold":
        return "Bấm giữ (%s,%s) %ss" % (step.get("x"), step.get("y"), step.get("seconds", 1))
    if t == "hold_text":
        return "Bấm giữ chữ «%s» %ss" % (show(str(step.get("text") or ""), vars), step.get("seconds", 1))
    return str(t)


# ====================== thao tác cơ bản ======================
def _sleep(sec: float, abort=None):
    end = time.time() + max(0.0, sec)
    while True:
        if abort and abort():
            raise Aborted()
        left = end - time.time()
        if left <= 0:
            return
        time.sleep(min(0.25, left))


SETTLE_MIN = 0.35       # settle: nghỉ ít nhất chừng này trước ảnh đầu (iOS bắt đầu chuyển cảnh chậm hơn lúc lệnh trả lời)
SETTLE_STEP = 0.1       # settle: nghỉ giữa hai ảnh liền nhau
SETTLE_STILL = 0.003    # settle: hai ảnh liền nhau khác nhau ít hơn tỉ lệ này = màn hình đã đứng yên (con trỏ ~0,15%, chuyển cảnh ≫ 1%)


def money(nav) -> bool:
    """Máy đang ở giai đoạn MUA (tiền thật) — giữ nguyên cách chờ / cách vuốt cũ, không dùng đường tắt cho nhanh. `buying` chỉ bật quanh
    bước kiểm màn hình trước khi mua; cả giai đoạn mua (kể cả bước bấm gói, lướt tìm gói) nằm trong careful_ocr (jobflow) → xét cả hai."""
    return bool(getattr(nav, "buying", False) or getattr(getattr(nav, "e", None), "careful", False))


def settle_still(nav, abort=None, cap=None):
    """Như settle() nhưng trả (ảnh, đứng_yên): đứng_yên = True khi thấy hai ảnh liên tiếp gần như y hệt; False khi hết giờ mà màn vẫn đổi,
    hoặc ở giai đoạn MUA (chỉ ngủ cố định, không biết màn đã đứng chưa — ảnh là None)."""
    e = getattr(nav, "e", None)
    if money(nav) or LOOK_SETTLE < SETTLE_MIN or not hasattr(e, "changed_fraction"):
        _sleep(LOOK_SETTLE, abort)
        return None, False
    end = time.time() + (LOOK_SETTLE if cap is None else cap)
    _sleep(SETTLE_MIN, abort)
    a = e.screenshot()
    while True:
        if time.time() >= end:
            return a, False
        _sleep(SETTLE_STEP, abort)
        b = e.screenshot()
        if e.changed_fraction(a, b) < SETTLE_STILL:
            return b, True
        a = b


def settle(nav, abort=None, cap=None):
    """Chờ màn hình ĐỨNG YÊN, tối đa LOOK_SETTLE giây (như trước). Trả ảnh chụp cuối cùng (bên gọi dùng luôn làm lần nhìn, khỏi chụp lại)
    hoặc None khi chỉ ngủ đủ LOOK_SETTLE. Trước đây luôn ngủ cố định 0,9 giây — đo thật 2026-12-09 (máy phụ, «Con trỏ» từ trang gốc): 20
    lần chờ = 18 giây, phần lớn là màn hình đã đứng yên từ lâu. Đứng yên = hai ảnh cách nhau SETTLE_STEP gần như y hệt (khung đang trượt /
    danh sách còn trôi thì khác nhau nhiều).
    `cap`: chờ tối đa bao nhiêu giây (mặc định LOOK_SETTLE) — trang Cài đặt trượt vào có lúc ~1,5 s (đo thật) thì bên gọi cho dài hơn.
    Hết giờ mà chưa đứng yên → trả ảnh mới nhất (như trước: nhìn sau một quãng chờ cố định).
    Đang ở giai đoạn MUA (money) hoặc LOOK_SETTLE ngắn hơn SETTLE_MIN (test) → ngủ cố định như cũ: luồng tiền thật không đổi cách chờ."""
    e = getattr(nav, "e", None)
    if money(nav) or LOOK_SETTLE < SETTLE_MIN or not hasattr(e, "changed_fraction"):
        _sleep(LOOK_SETTLE, abort)
        return None
    end = time.time() + (LOOK_SETTLE if cap is None else cap)
    _sleep(SETTLE_MIN, abort)
    a = e.screenshot()
    while True:
        if time.time() >= end:
            return a
        _sleep(SETTLE_STEP, abort)
        b = e.screenshot()
        if e.changed_fraction(a, b) < SETTLE_STILL:
            return b
        a = b


def _refused(r: str) -> bool:
    """Board từ chối chính lệnh vừa gửi vì chưa nối Bluetooth (Hands.refused — ở đây cho cả board giả của test)."""
    return r.startswith("ERR") and "not-connected" in r


def _ran_after_all(nav, cmd: str) -> bool:
    """Hỏi ngay trước khi gửi LẠI `cmd` vì nó bị từ chối: board có vừa báo «OK» cho nó không (Hands.ran_after_all)? Có → lệnh có thể đã chạy, không gửi lại."""
    fn = getattr(nav.h, "ran_after_all", None)
    return bool(fn and fn(cmd))


def _listen(nav):
    """Nối lời báo «không rõ lệnh đã chạy hay chưa» của board (Hands.on_unsure — đã bỏ tham số lệnh) vào nhật ký của máy: nav.rule_log khi đang có bộ chạy (nhật ký app
    + lịch sử máy), không thì lịch sử máy (nav.observer). Kèm câu hỏi «được dùng bộ đếm lệnh của board không» (Hands.may_prove): chỉ ngoài giai đoạn MUA — đã hứa
    với chủ dự án: chặng mua không thêm một cú bấm nào. Hàm đọc money(nav) NGAY LÚC được hỏi. Board giả không có chỗ nối → thôi."""
    def say(text):
        obs = getattr(nav, "observer", None)
        if getattr(nav, "rule_log", None):
            rule_note(nav, text)
        elif obs is not None:
            obs.note(text)
    h = getattr(nav, "h", None)
    if getattr(h, "on_unsure", say) is None:
        h.on_unsure = say
    if hasattr(h, "may_prove"):
        h.may_prove = lambda: not money(nav)


def hid(nav, cmd: str, wait: float = 0.5, tries: int = 3):
    """Gửi 1 lệnh bàn phím/chuột ĐÚNG MỘT LẦN. Chỉ gửi lại khi board báo rõ «not-connected» cho CHÍNH lệnh này
    (chắc chắn chưa làm gì). Trả (ok, lý do, acted) — acted=True: lệnh CÓ THỂ đã được thực hiện.
    `tries=1`: bị từ chối cũng KHÔNG gửi lại (vẫn chờ nối lại) — cho lệnh chỉ đúng với màn hình vừa nhìn (phím cách của «bấm bằng phím»)."""
    _listen(nav)
    r = ""
    for _ in range(tries):
        # Đếm TRƯỚC khi gửi: nếu cổng serial ném lỗi sau khi đã ghi lệnh thì bên gọi vẫn biết lệnh
        # có thể đã tới iPhone (xem JobFlow._buy_one — «không chắc» chứ không phải «chưa mua»).
        nav._hid_sent = getattr(nav, "_hid_sent", 0) + 1
        r = str(nav.h.send(cmd, wait=wait) or "")
        if r.startswith("OK"):
            return True, "", True
        if not _refused(r):
            break
        nav.h.wait_connected(8)
        time.sleep(0.2)
        if _ran_after_all(nav, cmd):
            r = ""
            break
    if _refused(r):
        return False, "Bluetooth chưa nối với iPhone", False
    if r == "":
        return False, "board không phản hồi (không rõ lệnh đã chạy hay chưa)", True
    if r.startswith("ERR"):               # board TỪ CHỐI lệnh (sai cú pháp, phím lạ…) → chắc chắn chưa làm gì
        return False, "board báo lỗi «%s»" % r[:60], False
    # dòng lạ (vd một dòng log của board chen vào) KHÔNG chứng minh được là lệnh chưa chạy
    return False, "board trả lời lạ «%s» (không rõ lệnh đã chạy hay chưa)" % r[:60], True


KEY_SETTLE = 0.4        # nghỉ sau mỗi lệnh bàn phím (gõ / phím / tổ hợp) cho app kịp xử lý rồi mới làm bước kế


UNSURE = ("board không phản hồi", "board trả lời lạ")      # lý do của hid() khi KHÔNG rõ lệnh đã chạy hay chưa


TYPE_TRIES = 3          # bước gõ có `clear`, ngoài giai đoạn mua: board im lặng thì chờ nó trả lời lại rồi xoá + gõ lại, tổng tối đa chừng này lượt
BOARD_BACK = 25.0       # chờ board trả lời lại + Bluetooth nối lại tối đa chừng này giây


def board_back(nav, abort=None, limit: float | None = None) -> str:
    """Board vừa im lặng → chờ tới khi nó trả lời lại VÀ Bluetooth đang nối, tối đa `limit` giây. Trả "" khi được, không thì lý do (nói rõ board có trả lời
    `status` không). Board làm lệnh theo thứ tự, trả lời đúng thứ tự: có câu trả lời của `status` nghĩa là mọi lệnh thao tác trước đó đã chạy xong hoặc đã mất
    hẳn — không còn phím nào của lượt trước tới sau lúc này. (Hands._pending còn một lệnh thao tác = câu vừa đọc là của `status` hỏi trước lệnh đó → hỏi tiếp.)"""
    end, heard = time.time() + (BOARD_BACK if limit is None else limit), False
    while True:
        try:
            r = str(nav.h.send("status", wait=1.0) or "")
        except Aborted:
            raise
        except Exception as e:
            return "cổng serial lỗi (%s)" % e.__class__.__name__
        if r.startswith("OK ble="):
            heard = True
            if r.startswith("OK ble=connected") and not any(w not in ("status", "ping") for w in getattr(nav.h, "_pending", ())):
                return ""
        if time.time() >= end:
            return "board có trả lời `status` nhưng Bluetooth chưa nối lại với iPhone" if heard else "board không trả lời cả lệnh `status`"
        _sleep(0.5, abort)


def _type_once(nav, text: str, gap: float, clear: bool, abort=None):
    """Một lượt của bước «gõ chữ»: (xoá ô nếu `clear`) rồi gõ `text`. Trả (ok, lý do, acted) như hid()."""
    acted = False
    if clear:
        # Xoá chữ CŨ trong ô trước khi gõ (Cmd+A rồi Xoá — như ô tìm kiếm của bước «Mở app»): ô email của KONAMI nhớ sẵn tài khoản
        # lần trước, con trỏ gõ lại đứng ở ĐẦU ô → gõ thêm vào thành «email-mới+email-cũ» (gặp trên máy thật).
        for cmd, pause in (("combo cmd a", CLEAR_PAUSE), ("key back", CLEAR_PAUSE)):
            ok, why, a = hid(nav, cmd, wait=0.5)
            acted = acted or a
            if not ok:
                return False, why, acted
            _sleep(pause, abort)
    if text == "":                                   # không có gì để gõ (ô đã được xoá nếu bước yêu cầu — đơn để trống tài khoản thì ô cũng trống)
        return True, "", acted
    if gap <= 0:
        ok, why, a = _keyed(hid(nav, "type " + text, wait=0.8 + 0.08 * len(text)), abort)
        return ok, why, acted or a
    # Gõ TỪNG ký tự, nghỉ `gap` giây sau mỗi ký tự: ô mã «mỗi số một ô» tự nhảy sang ô kế bằng mã của trang, gõ liền một mạch thì
    # các phím tới trong lúc trang đang chuyển ô bị rơi (đo trên trang mã xác minh của KONAMI: gõ liền 6 số chỉ vào được 2 số).
    for ch in text:
        ok, why, a = hid(nav, "key space" if ch == " " else "type " + ch, wait=0.8)
        acted = acted or a
        if not ok:
            return False, why, acted
        _sleep(gap, abort)
    _sleep(max(0.0, KEY_SETTLE - gap), abort)        # sau ký tự cuối vẫn nghỉ đủ nhịp bàn phím như mọi lệnh gõ khác
    return True, "", True


def _ai_after_note(step: dict) -> str:
    """Đuôi mô tả của bước có «hỏi AI sớm» (trường `ai_after`, xem AiWatch); không có / sai dạng → rỗng."""
    try:
        sec = float(step.get("ai_after") or 0)
    except (TypeError, ValueError):
        return ""
    return (" · chờ quá %g giây thì hỏi AI" % sec) if sec > 0 else ""


def _truthy(v) -> bool:
    """Trường bật/tắt của một bước (true / 1 / "1" / "true" / "yes")."""
    return v is True or v == 1 or (isinstance(v, str) and v.strip().lower() in ("1", "true", "yes"))


def _keyed(result, abort=None):
    """Sau một lệnh BÀN PHÍM đã gửi được: nghỉ KEY_SETTLE. Lệnh xuống board giờ trả về ngay khi board làm xong
    (trước đây mỗi lệnh tự trễ thêm ~0,4s) — giữ lại nhịp cũ cho bàn phím để ô nhập kịp nhận chữ, kịp chuyển ô sau
    phím Tab, Spotlight kịp hiện kết quả. Phần được tăng tốc là con trỏ và chụp màn hình, không phải bàn phím."""
    if result[0]:
        _sleep(KEY_SETTLE, abort)
    return result


def park(nav):
    """Đưa con trỏ về góc trên-trái để nó KHÔNG che chữ trên màn hình trước khi đọc (con trỏ nằm đè lên
    đúng chữ cần đọc thì OCR đọc hụt). Chỉ di chuột, không bấm gì → không tính là thao tác vào app."""
    try:
        nav.h.send("home")
    except Exception:
        pass


def _tap(nav, x: int, y: int, verify=None, abort=None, linked=None):
    """Đưa con trỏ tới (x,y) rồi MỚI bấm. Con trỏ không tới nơi thì KHÔNG bấm.
    `verify(ảnh)`: kiểm trên ảnh chụp gần nhất (lúc con trỏ chưa che đích) rằng thứ cần bấm VẪN ở đó —
    đưa con trỏ tới nơi mất hơn chục giây, màn hình có thể đã đổi (hộp thoại bật lên, danh sách trôi).
    `linked()` (nếu có): hỏi board + Bluetooth trước khi đưa con trỏ LẠI; False → thôi (Bluetooth rớt thì mỗi lượt đứng nhiều phút)."""
    lost, off = 0, 0                                 # số lần đã đưa lại vì mất dấu (≤ 1) / vì «ngoài màn hình» (≤ OFFSCREEN_TRIES)
    while True:
        if nav.tap_at(int(x), int(y), click=False, verify=verify):
            return click(nav)
        why = getattr(nav, "miss", None)
        if not isinstance(why, str) or money(nav):   # giai đoạn MUA: không đưa lại lần nào
            break
        if linked is not None and why.startswith((LOST, OFFSCREEN)) and not linked():
            break
        # (nav.VANISHED — con trỏ tới nơi mà thứ cần bấm không còn ở đó: KHÔNG đưa lại vào CHỖ CŨ bằng hàm kiểm cũ. Nút chỉ đổi màu dưới con trỏ đã
        # được Nav xét ngay tại chỗ — nav._tap_at → hover_park. Màn hình đổi thật thì bước gọi hàm này TÌM LẠI đích từ đầu — xem _moved_on.)
        if why.startswith(LOST) and lost < 1:
            # Hết lượt nhìn mà chưa xác nhận được con trỏ — chưa có cú bấm nào. Đo thật 2026-12-16 (vòng 60 phút, eFootball): 2/17 lượt hỏng
            # đúng kiểu này trên nền game chuyển động (bong bóng màn tiêu đề, banner màn Home) dù con trỏ có viền vẫn hiện rõ; các cú bấm khác
            # trên cùng màn qua được → ghim góc, đưa lại thêm MỘT lần (lỗi gốc — bám con trỏ trên nền chuyển động — ghi ở HANDOFF §4).
            lost += 1
            if abort and abort():                    # bấm «Dừng» trong lúc đưa con trỏ → dừng ở đây, không đưa lại
                raise Aborted()
            park(nav)
            continue
        if why.startswith(OFFSCREEN) and off < OFFSCREEN_TRIES:
            # Điểm (theo ảnh THẲNG) nằm ngoài ảnh vừa chụp = màn hình đang xoay dở (vd vừa mở game ngang). Chỗ sửa gốc ở Eyes.upright (xét
            # lại ngay khi máy báo đổi hướng; khung ngang + máy báo ngang = thẳng); đây là lớp phòng hờ: chưa có cú bấm nào → chờ rồi thử lại.
            off += 1
            _sleep(OFFSCREEN_WAIT, abort)
            continue
        break
    return False, "con trỏ không tới được vị trí cần bấm, hoặc màn hình đã đổi trước khi kịp bấm" + (
        " — %s" % why if isinstance(why, str) and why else ""), False


REFIND_WAIT = 3.0       # tìm lại đích sau khi màn hình đổi giữa đường (_moved_on): chờ nó hiện tối đa chừng này giây


def _moved_on(nav, ok, acted, abort=None) -> bool:
    """Cú bấm vừa rồi CHẮC CHẮN chưa được thực hiện (`acted` False) vì màn hình đổi trong lúc con trỏ đang đi (nav.VANISHED), và KHÔNG ở giai đoạn mua →
    cất con trỏ, chờ màn hình đứng yên, trả True: bên gọi TÌM LẠI đích từ đầu (ảnh nền mới, vị trí mới, hàm kiểm mới) và thử thêm ĐÚNG MỘT lần. Ảnh nền
    của lần đầu chụp ngay sau bước trước — trang web còn đang cho hiện thêm thứ khác (đo thật 2026-12-24: nút trò chuyện của trang KONAMI hiện ~5 giây
    sau khi gõ xong) là chuyện thường, không phải đích đã mất. Giai đoạn mua: luôn False — không thêm lần đưa con trỏ nào."""
    if ok or acted or money(nav) or not str(getattr(nav, "miss", None) or "").startswith(VANISHED):
        return False
    if abort and abort():
        raise Aborted()
    park(nav)
    _sleep(LOOK_SETTLE, abort)
    return True


from nav import LOST, OFFSCREEN, VANISHED  # noqa: E402  (câu nav._tap_at ghi vào nav.miss — nav chỉ import stepexec trong hàm, không vòng)
OFFSCREEN_TRIES = 3
OFFSCREEN_WAIT = 1.5


def click(nav):
    """Bấm tại chỗ con trỏ đang đứng, ĐÚNG MỘT LẦN (cùng quy ước trả về với hid()).
    Board thật: đứng yên CLICK_DWELL giây rồi gửi [bấm, nhích-về] trong một mạch — KHÔNG nhích trước cú bấm (iOS bỏ qua cú bấm ngay sau
    khi con trỏ nhúc nhích — xem Hands.WAKE). Hands.CLICK_HOLD > 0 (chỉ khi đo: `farm run … --press`): nhấn – giữ – nhả thay cho lệnh `click`.
    Hands.CLICK_WAKE khác "now" (chỉ khi đo: `--wake late | none`): nhịp nhích-về gửi muộn / không gửi sau cú bấm."""
    _listen(nav)
    if not hasattr(nav.h, "burst"):
        return hid(nav, "click")
    wake = list(getattr(nav.h, "WAKE", ()))
    keep = float(getattr(nav.h, "CLICK_HOLD", 0) or 0)
    time.sleep(float(getattr(nav.h, "CLICK_DWELL", 0) or 0))      # con trỏ đứng yên trên nút một chút rồi mới bấm (xem Hands.CLICK_DWELL)
    r, refused = [], False          # refused = CHÍNH lệnh bấm bị board từ chối vì chưa nối Bluetooth
    for _ in range(3):
        nav._hid_sent = getattr(nav, "_hid_sent", 0) + 1       # đếm TRƯỚC khi gửi (xem hid)
        if keep > 0:
            down, up = nav.h.press(keep)
            if down.startswith("OK down") and up:
                return True, "", True
            # như lệnh `click`: chỉ nhấn lại khi CHÍNH lệnh nhấn bị từ chối vì chưa nối Bluetooth (chắc chắn chưa nhấn gì)
            refused = _refused(down)
            r = [down] if refused else [x for x in (down, "OK up" if up else "chưa báo nhả nút") if x]
        else:
            if hasattr(nav.h, "click_once"):
                done, refused, r = nav.h.click_once()
            else:
                r = [str(x) for x in (nav.h.burst(["click", *wake], wait=float(getattr(nav.h, "CLICK_ACK", 1.0) or 1.0)) or [])]
                done, refused = any(x.startswith("OK click") for x in r), len(r) > len(wake) and _refused(r[0])
            if done:
                return True, "", True
        # Chỉ gửi lại khi CHẮC CHẮN chính lệnh bấm bị board từ chối vì chưa nối Bluetooth (Hands.click_once). «not-connected» của lệnh khác (nhịp nhích, câu trả
        # lời muộn của lệnh trước) không nói gì về cú bấm: nó có thể đã chạy mà mất phản hồi — gửi lại sẽ thành bấm đôi.
        if not refused:
            break
        nav.h.wait_connected(8)
        time.sleep(0.2)
        if _ran_after_all(nav, "down" if keep > 0 else "click"):
            refused, r = False, [*r, "sau đó lại báo đã chạy"]
            break
    if refused:
        return False, "Bluetooth chưa nối với iPhone", False
    return False, "board không phản hồi đủ (không rõ lệnh bấm đã chạy hay chưa)" + (" — board trả lời: %s" % " | ".join(x[:40] for x in r[:4]) if r else " — board im lặng"), True


def gesture(nav, label: str, fn):
    """Chạy một cử chỉ nhiều lệnh (vuốt, bấm giữ) của Nav. Trả (ok, lý do, acted).
    Cử chỉ hỏng: nếu nút chuột CHƯA hề được nhấn (con trỏ không tới được điểm đầu) thì chắc chắn chưa chạm vào
    app → acted=False. Đã nhấn rồi mới hỏng, hoặc không biết được (máy không đếm số lần nhấn) → acted=True,
    bên gọi coi là «không chắc»."""
    before = getattr(nav.h, "presses", None)
    sent0 = getattr(nav, "_hid_sent", 0)
    nav._hid_sent = sent0 + 1                   # đếm TRƯỚC (xem hid): cử chỉ ném lỗi giữa chừng thì bên gọi vẫn biết có thể đã chạm
    ok = bool(fn())
    if ok:
        return True, "", True
    pressed = before is None or getattr(nav.h, "presses", None) != before
    if not pressed:
        nav._hid_sent = sent0                   # không có lệnh nhấn nào ra cổng
        return False, "%s không thực hiện được: con trỏ không tới được điểm bắt đầu (chưa chạm vào máy)" % label, False
    return False, "%s không trọn vẹn (board không phản hồi đủ — không rõ đã chạm vào máy hay chưa)" % label, True


PATCH_R = 60             # px: nửa cạnh vùng ảnh quanh chỗ bấm dùng để so «màn hình có đổi không» (nhanh hơn đọc chữ lại hàng trăm lần)
PATCH_DIFF = 40         # một điểm ảnh lệch sáng quá chừng này (0–255) = điểm đó ĐÃ ĐỔI
PATCH_SAME = 0.002      # tỉ lệ điểm ảnh đã đổi trong vùng dưới mức này = vẫn y như cũ (đổi MỘT chữ số «1.000» → «1.300» là ~1–2% vùng —
                        # lấy trung bình độ lệch thì lọt, đếm điểm đổi thì không)


def _patch_same(a, b, pos, r: int = PATCH_R, limit: float = PATCH_SAME) -> bool:
    """Vùng quanh `pos` của ảnh `b` còn giống ảnh `a`? Khác cỡ / lỗi → False (bên gọi đọc chữ lại cho chắc)."""
    try:
        if a is b:
            return True
        import cv2
        if a is None or b is None or not hasattr(a, "shape") or a.shape != b.shape:
            return False
        H, W = a.shape[:2]
        x, y = int(pos[0]), int(pos[1])
        x0, y0, x1, y1 = max(0, x - r), max(0, y - r), min(W, x + r), min(H, y + r)
        if x1 <= x0 or y1 <= y0:
            return False
        pa = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype("int16")
        pb = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY).astype("int16")
        return float((abs(pa - pb) > PATCH_DIFF).mean()) < limit
    except Exception:
        return False


def _remember(nav, img, pos):
    """Nhớ ảnh mà chữ / nút được thấy ĐỨNG YÊN ở `pos` — để lúc con trỏ tới nơi chỉ cần so vùng ảnh quanh đó (_still_there), khỏi đọc chữ lại
    cả màn hình (trên Windows, màn có hộp thoại xoay dọc: đọc lại mất ~5 giây mỗi cú bấm)."""
    try:
        nav._seen_at = (img, (int(pos[0]), int(pos[1])))
    except Exception:
        pass


def _still_there(nav, alts: list, pos, tol: int = 45):
    """Hàm kiểm cho bước «tap chữ»: chữ cần bấm còn nằm quanh vị trí cũ trên ảnh `img` không.
    Nhanh: vùng ảnh quanh chỗ bấm y hệt ảnh lúc thấy chữ đứng yên (_remember) → còn. Khác → đọc chữ lại như trước (chắc chắn)."""
    seen = None if getattr(nav, "buying", False) else getattr(nav, "_seen_at", None)     # đang MUA: luôn đọc chữ lại (chắc hơn nhanh)

    def check(img) -> bool:
        if seen and seen[1] == (int(pos[0]), int(pos[1])) and _patch_same(seen[0], img, pos):
            return True
        for a in alts:
            p = nav.e.find_text(a, img)
            if p and abs(p[0] - pos[0]) <= tol and abs(p[1] - pos[1]) <= tol:
                return True
        return False
    return check


def _screen_text(nav) -> str:
    return norm_text(nav.e.read_text(nav.e.screenshot()))


def _has_word(txt: str, needle) -> bool:
    """`needle` có trong `txt` (đã norm_text) như TRỌN TỪ — không phải một phần của từ dài hơn («password» trong «passwords»)."""
    n = norm_text(needle)
    return bool(n) and re.search(r"(?<![^\W_])" + re.escape(n).replace(r"\ ", r"\s*") + r"(?![^\W_])", txt) is not None


TEXT_WAIT_MAX = 60.0     # bước «bấm / giữ vào chữ» chịu chờ chữ hiện ra tối đa chừng này giây (trường `timeout` của bước)


def _text_wait(tmpl: dict, what: str) -> float:
    """Số giây một bước «bấm / giữ vào chữ» chịu chờ cho chữ HIỆN RA. Không ghi `timeout` (hoặc 0) = nhìn đúng một lần, như trước giờ."""
    try:
        return max(0.0, min(float(tmpl.get("timeout") or 0), TEXT_WAIT_MAX))
    except (TypeError, ValueError):
        raise ConfigError("bước «%s»: thời gian chờ chữ hiện ra phải là số giây" % what)


FIND_EXTRA = 3          # hết thời gian chờ mà chữ vừa thấy chưa đứng yên: nhìn thêm tối đa chừng này lần
FIND_STILL = 45         # px: chữ thấy ở hai lần nhìn liền nhau lệch không quá chừng này mới coi là đã đứng yên (= dung sai của _still_there:
                        # tâm phần chữ khớp có thể xê dịch vài chục px giữa hai lần đọc của cùng một màn hình đứng yên)


MOVING = "moving"       # _find_wait: có thấy chữ nhưng vị trí chưa đứng yên tới hết thời gian chờ
COVERED = "covered"     # _find_wait: thôi chờ sớm vì banner đang che (chỉ khi bên gọi đưa `watch` — xem BannerWatch)


def _find_wait(nav, alts: list, wait: float, abort=None, pic=None, watch=None):
    """Tìm một trong các cách viết `alts` trên màn hình; chưa thấy thì nhìn lại mỗi giây cho tới hết `wait` giây. Trả (x, y) hoặc None.
    Màn hình game chuyển cảnh mất 1–3 giây nên nhìn MỘT lần ngay sau bước trước thường hụt (đo trên eFootball: bấm «Data Transfer»
    xong, 0,9 giây sau màn kế chưa vẽ xong). Thấy chữ rồi thì nhìn LẠI sau LOOK_SETTLE: chỉ nhận vị trí khi hai lần nhìn liền nhau thấy chữ
    ở CÙNG một chỗ — kể cả lần nhìn đầu (đo trên eFootball, Windows: màn «Data Transfer» còn đang trượt vào lúc nhìn lần đầu → lấy
    vị trí giữa chừng, con trỏ tới nơi thì chữ đã ở chỗ khác → bước «bấm chữ» hỏng với lý do «màn hình đã đổi», 2/12 vòng).
    Thấy chữ mà tới hết giờ (cộng FIND_EXTRA lần nhìn) nó vẫn chưa đứng yên → trả MOVING (bên gọi báo đúng lý do, không phải «không thấy").
    `pic` (step_image — trường `image` của bước «bấm vào chữ»): cách nhận THỨ HAI cho nút mà bộ đọc chữ không đọc được (nút «ログイン» của KONAMI). Hình có
    trên màn thì lấy chỗ của hình — cả khi có chữ khớp ở chỗ khác (vd email «…login…» trong ô nhập); không có thì y như không khai. Kết quả nhận
    bằng hình: nav._found_pic = True.
    `watch` (BannerWatch): lần nhìn nào không thấy chữ thì xét thêm trên CHÍNH ảnh đó — banner nằm yên che đủ lâu → trả COVERED, khỏi chờ hết giờ."""
    shot = {}
    nav._found_pic = False

    def look(img=None):
        img = nav.e.screenshot() if img is None else img
        shot["img"] = img
        if pic is not None:
            p = nav.e.find_image(pic[0], img, pic[1], pic[2])[0]
            nav._found_pic = bool(p)
            if p:
                return p
        return next((p for p in (nav.e.find_text(a, img) for a in alts) if p), None)
    end = time.time() + wait
    prev, extra, ready = None, 0, None
    while True:
        if prev:
            # Lần nhìn lại: vùng ảnh quanh chữ y hệt lần trước = đứng yên — khỏi đọc chữ lần nữa (nhanh). Khác thì mới đọc lại.
            img = ready if ready is not None else nav.e.screenshot()
            ready = None
            if not getattr(nav, "buying", False) and _patch_same(shot.get("img"), img, prev):
                _remember(nav, img, prev)
                return prev
            pos = look(img)
        else:
            pos = look()
        if pos and prev and abs(pos[0] - prev[0]) <= FIND_STILL and abs(pos[1] - prev[1]) <= FIND_STILL:
            _remember(nav, shot["img"], pos)
            return pos
        if pos:
            prev = pos                                 # thấy (lần đầu, hoặc ở chỗ khác lần trước) → nhìn lại ngay sau khi chờ đứng yên
            ready = settle(nav, abort)                 # ảnh lúc đã đứng yên = lần nhìn lại (vẫn là HAI lần nhìn riêng, cùng chỗ mới nhận)
            if time.time() >= end:                     # hết giờ chờ mà chữ đang hiện: cho thêm tối đa FIND_EXTRA lần nhìn để nó đứng yên
                extra += 1
                if extra > FIND_EXTRA:
                    return MOVING
            continue
        prev = None
        if time.time() >= end:
            return None
        if watch is not None and watch.covered(shot["img"]):
            return COVERED
        _sleep(1.0, abort)


# Không có «ngay trên»: trong một ô gói, giá nằm DƯỚI số coin, nên «ngay trên» với chữ cần tìm là số coin sẽ vớ giá của ô HÀNG TRÊN (cách
# ~139 px, gần hơn giá của chính ô đó). Bố cục có chữ đi kèm nằm trên thì ghi ngược lại: tìm chữ phía trên, chữ đi kèm là chữ ngay dưới nó.
NEAR_DIRS = {"below": "ngay dưới", "right": "bên phải", "left": "bên trái"}


SCROLLS_MAX = 20         # số lần lướt tối đa của bước «bấm vào chữ … chưa thấy thì lướt» (mỗi chiều)


def card_opts(tmpl: dict, vars: dict):
    """Tuỳ chọn «trong cùng ô» của bước bấm / kiểm chữ: {near_alts, near_label, dir, scroll, scrolls} hoặc None nếu bước không dùng.
    `near`: chữ PHẢI nằm cùng ô với chữ cần tìm (vd giá của gói); `near_dir`: chữ đó nằm ở đâu so với chữ cần tìm (mặc định ngay dưới);
    `scroll`: chưa thấy thì lướt danh sách theo hướng này (left / right / up / down); `scrolls`: lướt tối đa bao nhiêu lần (mặc định 8)."""
    near_raw = str(tmpl.get("near") or "")
    scroll = str(tmpl.get("scroll") or "").strip().lower()
    if not near_raw.strip() and not scroll:
        return None
    if scroll and scroll not in SWIPE_DIRS:
        raise ConfigError("hướng lướt «%s» không hỗ trợ (chỉ: left, right, up, down)" % scroll)
    d = str(tmpl.get("near_dir") or "below").strip().lower()
    if d not in NEAR_DIRS:
        raise ConfigError("vị trí của chữ đi kèm «%s» không hỗ trợ (chỉ: %s)" % (d, ", ".join(NEAR_DIRS)))
    try:
        n = int(tmpl.get("scrolls") if tmpl.get("scrolls") not in (None, "") else 8)
    except (TypeError, ValueError):
        raise ConfigError("bước «Bấm vào chữ»: số lần lướt phải là số")
    near_alts = near_targets(near_raw, vars) if near_raw.strip() else []
    if near_raw.strip() and not near_alts:
        raise ConfigError("bước «Bấm vào chữ»: chữ đi kèm trong ô đang để trống")
    label = show(near_raw, vars)
    prices = [a for a in near_alts if not isinstance(a, str)]
    if prices:
        label += " (so theo số tiền: %s)" % " / ".join(str(p) for p in prices)
    return {"near_alts": near_alts, "near_label": label, "dir": d, "scroll": scroll or None,
            "scrolls": max(0, min(n, SCROLLS_MAX)), "label": None}


PRICE_VAR = "package.price_text"


def price_of(vars: dict):
    """GIÁ của gói đang mua theo SỐ TIỀN + LOẠI TIỀN (money.Price) — khi web nạp gửi `price` (×100) + `currency` của gói (máy có ví); None
    khi không có / sai dạng (máy chưa khai ví): bên gọi giữ cách so CHỮ giá như cũ."""
    import money
    return money.Price.of((vars or {}).get("package.price"), (vars or {}).get("package.currency"),
                          str((vars or {}).get(PRICE_VAR) or ""))


def near_targets(near_raw: str, vars: dict) -> list:
    """Các cách viết của «chữ đi kèm trong cùng ô». Cách viết ĐÚNG BẰNG {{package.price_text}} mà gói có giá theo số tiền (price_of) → một
    money.Price (dòng khớp khi CẢ DÒNG là giá có cùng số tiền + loại tiền — «$0.89» = «0,89 US$»; số không có loại tiền KHÔNG khớp); còn lại
    → chữ như cũ (thế biến rồi tách «|»)."""
    out = []
    price = None
    for raw in str(near_raw or "").split("|"):
        m = PLACEHOLDER.fullmatch(raw.strip())
        if m and m.group(1) == PRICE_VAR:
            price = price if price is not None else price_of(vars)
            if price is not None:
                out.append(price)
                continue
        out += alternatives(subst(raw, vars))
    return out


def _flat(s) -> str:
    return norm_text(s).replace(" ", "")


def _line_hits(lines: list, alts: list, size=None) -> list:
    """Các dòng mà CẢ DÒNG đúng bằng một trong `alts` (bỏ dấu câu / ký hiệu, không phân biệt hoa thường / dấu) — KHÔNG lấy dòng chỉ «có chứa»:
    «500» không khớp «1,500», «100» không khớp «Paid: 100», giá «26.000đ» không khớp «126.000đ». Bỏ dòng CHẠM MÉP màn hình (ô bị cắt dở:
    «1,500» bị cắt còn «500» sẽ thành khớp nhầm). Đọc chữ ra khác đi (vd «1.000» thay vì «1,000») thì khai thêm cách viết bằng «|»."""
    import ocr as _ocr
    want = [_flat(a) for a in alts if isinstance(a, str) and _flat(a)]
    # GIÁ theo số tiền (money.Price — xem near_targets): cả dòng phải là một giá đúng số tiền + loại tiền
    prices = [a for a in alts if not isinstance(a, str)]
    W = size[0] if size else None
    out = []
    for ln in lines:
        by_text = any(_ocr.whole_line(_flat(ln.get("text")), w) for w in want)
        by_price = not by_text and any(p.matches(ln.get("text")) for p in prices)
        if not (by_text or by_price):
            continue
        if W:
            half = float(ln.get("w") or 0) / 2.0
            if float(ln["x"]) - half <= 3 or float(ln["x"]) + half >= W - 3:
                continue
        if _number_piece(ln, lines):
            continue
        if by_price and _price_piece(ln, lines):
            continue
        out.append(ln)
    return out


def _price_piece(ln: dict, lines: list) -> bool:
    """Dòng giá này có thể chỉ là MẢNH của một giá dài hơn: bộ đọc chữ tách «14,29 US$» thành «1» + «4,29 US$» (hay «4,» + «29 US$») — mảnh
    vẫn là một «giá» đọc được nhưng SAI số tiền. Mảnh = có một dòng khác CÙNG HÀNG, nằm SÁT (khe hở không quá một chiều cao chữ) mà phía giáp
    dòng giá là chữ số / dấu phân cách. Không chắc thì không nhận (chính xác hơn nhạy)."""
    x, y, w, h = float(ln["x"]), float(ln["y"]), float(ln.get("w") or 0), float(ln.get("h") or 0)
    for o in lines:
        if o is ln:
            continue
        t = str(o.get("text") or "").strip()
        if not t:
            continue
        ox, oy, ow, oh = float(o["x"]), float(o["y"]), float(o.get("w") or 0), float(o.get("h") or 0)
        hh = max(h, oh, 1.0)
        if abs(oy - y) > 0.5 * hh or abs(ox - x) - (w + ow) / 2.0 > hh:
            continue
        edge = t[-1] if ox < x else t[0]                 # ký tự của dòng kia ở phía giáp dòng giá
        if edge.isdigit() or edge in ".,'":
            return True
    return False


_NUMERIC = re.compile(r"^[0-9][0-9.,' ]*$|^[.,'][0-9][0-9.,' ]*$|^[0-9.,' ]*[0-9][.,']$")


def _number_piece(ln: dict, lines: list) -> bool:
    """Dòng toàn số này chỉ là MẢNH của một số lớn hơn: bộ đọc chữ có lúc tách «1,500» thành «1,» + «500» — mảnh «500» khớp nguyên dòng với
    gói 500 là bấm nhầm ô. Mảnh = có một dòng toàn số / dấu phân cách khác CÙNG HÀNG, nằm SÁT (khe hở không quá một chiều cao chữ)."""
    t = str(ln.get("text") or "").strip()
    if not _NUMERIC.match(t):
        return False
    x, y, w, h = float(ln["x"]), float(ln["y"]), float(ln.get("w") or 0), float(ln.get("h") or 0)
    for o in lines:
        if o is ln or not _NUMERIC.match(str(o.get("text") or "").strip()):
            continue
        ox, oy, ow, oh = float(o["x"]), float(o["y"]), float(o.get("w") or 0), float(o.get("h") or 0)
        hh = max(h, oh, 1.0)
        if abs(oy - y) <= 0.5 * hh and abs(ox - x) - (w + ow) / 2.0 <= hh:
            return True
    return False


def pick_card(lines: list, alts: list, near_alts: list, size, direction: str = "below"):
    """Trong các dòng chữ `lines` ([{text, x, y, w, h}]) của ảnh cỡ `size` = (W, H): dòng khớp `alts` mà CÙNG Ô có một dòng khớp `near_alts`
    nằm theo hướng `direction`. Trả (x, y) của dòng khớp `alts` (chỗ sẽ bấm), hoặc None.
    «Cùng ô» = lệch theo trục còn lại không quá 15% màn hình và cách theo trục hướng không quá 35% (dưới) hay 25% (trái / phải) màn
    hình (đo trên danh sách gói eFootball, iPhone 8 ngang: số coin và giá trong một ô thẳng cột, cách nhau ~146 px; ô bên cạnh cách ~590 px,
    hàng dưới ~285 px). Ngoài ra GIỮA hai chữ không được có dòng nào cùng loại với chữ cần tìm (một số coin khác = đã sang ô khác) — giá của
    ô hàng dưới / ô bên cạnh không ghép nhầm được vào số coin của ô này.
    Từ HAI ô trở lên cùng đủ điều kiện → None (nhập nhằng: không đoán — bấm nhầm ô là mua nhầm gói)."""
    W, H = size
    A = _line_hits(lines, alts, size)
    if not near_alts:
        return (int(A[0]["x"]), int(A[0]["y"])) if len(A) == 1 else None
    B = _line_hits(lines, near_alts, size)

    def fits(a, b):
        dx, dy = float(b["x"]) - float(a["x"]), float(b["y"]) - float(a["y"])
        if direction == "below":
            return abs(dx) <= 0.15 * W and 0 < dy <= 0.35 * H, dy
        along = dx if direction == "right" else -dx
        return abs(dy) <= 0.6 * max(float(a.get("h") or 0), float(b.get("h") or 0), 0.03 * H) and 0 < along <= 0.25 * W, along
    def kind(t):                                        # «loại» của một dòng: số thuần («1,500», «300») hay khung chữ («Starter Set: …»)
        f = re.sub(r"[^0-9a-z]", "", _flat(t))          # cả CỤM số thành một ký hiệu: «500 Coins» và «1,500 Coins» cùng loại «9coins»
        return "#" if f.isdigit() else re.sub(r"[0-9]+", "9", f)

    def between(a, b):                                  # các dòng nằm GIỮA a và b theo hướng đã chọn (cùng cột / cùng hàng)
        out = []
        for ln in lines:
            if ln is a or ln is b:
                continue
            if direction == "below":
                if abs(float(ln["x"]) - float(a["x"])) <= 0.15 * W and float(a["y"]) < float(ln["y"]) < float(b["y"]):
                    out.append(ln)
            elif abs(float(ln["y"]) - float(a["y"])) <= 0.6 * max(float(a.get("h") or 0), 0.03 * H) and \
                    min(float(a["x"]), float(b["x"])) < float(ln["x"]) < max(float(a["x"]), float(b["x"])):
                out.append(ln)
        return out
    pairs = [(a, b) for a in A for b in B if a is not b and fits(a, b)[0]]
    good = []
    for a, b in pairs:
        if any(kind(ln.get("text")) == kind(a.get("text")) for ln in between(a, b)):
            continue                                    # giữa hai chữ có một dòng CÙNG LOẠI với chữ cần tìm (số coin của ô khác) → đã sang ô khác
        good.append(a)
    if len({id(a) for a in good}) != 1:
        return None
    return int(good[0]["x"]), int(good[0]["y"])


def _line_kind(t) -> str:
    """«Loại» của một dòng (như trong pick_card): số thuần → «#», còn lại = khung chữ coi mọi cụm số như nhau («500 Coins» ~ «1,500 Coins»)."""
    f = re.sub(r"[^0-9a-z]", "", _flat(t))
    return "#" if f.isdigit() else re.sub(r"[0-9]+", "9", f)


def once_left_in_card(lines: list, pos, left_flat: list, size, price_alts=None) -> bool:
    """Trong CÙNG ô với chữ của gói (dòng nằm ở `pos`) có dòng chứa chữ «còn 1 lượt» (`left_flat` đã chuẩn hoá)? «Cùng ô» = cách chữ của
    gói trong khung ô (≤ 15% bề ngang, ≤ 35% bề cao) VÀ chữ của gói là dòng «cùng loại» GẦN NHẤT với nó (dòng số coin của ô bên cạnh
    gần hơn = chữ đó thuộc ô bên cạnh).
    `price_alts` = các cách viết GIÁ của gói (bước mua tìm ô theo «số coin + giá ngay dưới»): dòng giá của chính ô này không phải «số coin
    của ô khác». Cần vì bộ đọc chữ có lúc bỏ mất ký hiệu tiền («¥120» đọc thành «120» — đo trên danh sách gói eFootball thật, iPhone 8):
    dòng giá thành số thuần, lại nằm sát «Remaining: 1» hơn dòng số coin → gói «1 lần» còn lượt bị coi là đã mua."""
    W, H = size
    if not lines or not left_flat:
        return False
    a = min(lines, key=lambda ln: (float(ln["x"]) - pos[0]) ** 2 + (float(ln["y"]) - pos[1]) ** 2)
    ka = _line_kind(a.get("text"))
    if ka == "#":
        # chữ của gói là số thuần (số coin): «cùng loại» = dòng chỉ có chữ số + dấu phân cách TRÊN CHỮ GỐC — giá «¥160» / «$9.99» sau khi
        # chuẩn hoá cũng thành số thuần nhưng KHÔNG phải số coin của ô khác
        peers = [ln for ln in lines if _NUMERIC.match(str(ln.get("text") or "").strip())]
        if price_alts:
            # dòng đúng bằng GIÁ của gói, nằm NGAY DƯỚI chữ của gói trong khung ô = giá của chính ô này (không phải số coin ô khác). Giá theo
            # SỐ TIỀN (money.Price) KHÔNG nhận dòng số trần («120» của «¥120» đọc mất ký hiệu) — bên gọi phải đưa vào ĐÚNG lần đọc màn hình đã
            # chọn ô (lần đọc có dòng giá khớp — jobflow._once_left dùng card["found_look"]), không đọc lại.
            own = [q for q in _line_hits(lines, price_alts, size) if q is not a
                   and abs(float(q["x"]) - float(a["x"])) <= 0.15 * W and 0 < float(q["y"]) - float(a["y"]) <= 0.35 * H]
            peers = [p for p in peers if not any(p is q for q in own)]
    else:
        peers = [ln for ln in lines if _line_kind(ln.get("text")) == ka]
    if a not in peers:
        peers.append(a)
    import cards
    left_words = [cards.words(x) for x in left_flat]
    for ln in lines:
        f = _flat(ln.get("text"))
        wl = cards.words(ln.get("text"))
        # khớp chuỗi con như cũ, HOẶC theo dãy TỪ (cùng cách tách chữ ↔ số của cards.words — bộ đọc bỏ «:» / khoảng trắng: «Remaining1»)
        if not any(x in f for x in left_flat) and \
                not any(w and any(wl[i:i + len(w)] == w for i in range(len(wl) - len(w) + 1)) for w in left_words):
            continue
        if abs(float(ln["x"]) - float(a["x"])) > 0.15 * W or abs(float(ln["y"]) - float(a["y"])) > 0.35 * H:
            continue
        # Chữ «còn 1 lượt» thuộc ô nào: trong một ô, chữ đọc từ trên xuống là «số coin → giá → còn 1 lượt» ⇒ chủ của nó là dòng cùng loại
        # GẦN NHẤT PHÍA TRÊN trong cùng cột (danh sách 2 hàng: chữ của ô hàng trên nằm sát số coin ô hàng dưới hơn số coin của chính nó —
        # tính theo khoảng cách thì ô hàng dưới, đã mua rồi, bị coi là còn lượt). Không có dòng nào phía trên trong khung ô (bố cục chữ nằm
        # TRÊN số coin) thì mới lấy dòng gần nhất.
        above = [p for p in peers if abs(float(p["x"]) - float(ln["x"])) <= 0.15 * W and 0 < float(ln["y"]) - float(p["y"]) <= 0.35 * H]
        if above:
            owner = max(above, key=lambda p: float(p["y"]))
        else:
            owner = min(peers, key=lambda p: (float(p["x"]) - float(ln["x"])) ** 2 + (float(p["y"]) - float(ln["y"])) ** 2)
        if owner is a:
            return True
    return False


@contextlib.contextmanager
def careful_ocr(nav):
    """Trong khối này máy chỉ đọc chữ bằng bộ đọc CHÍNH (không dùng đường nhanh ocr.quick_find) — giai đoạn MUA (tiền thật): chắc hơn nhanh."""
    e = getattr(nav, "e", None)
    old = getattr(e, "careful", False)
    try:
        if e is not None:
            e.careful = True
    except Exception:
        e = None
    try:
        yield
    finally:
        if e is not None:
            try:
                e.careful = old
            except Exception:
                pass


def _look_lines(nav, img=None):
    """(dòng chữ, (W, H), chữ cả màn) của ảnh hiện tại / ảnh `img`."""
    img = nav.e.screenshot() if img is None else img
    lines = nav.e.text_lines(img)
    h, w = img.shape[:2] if hasattr(img, "shape") else (0, 0)
    if not w and lines:                                  # (máy giả không có ảnh thật) → ước cỡ màn hình theo chữ
        w = max(int(ln["x"]) + int(ln.get("w") or 0) for ln in lines) or 1
        h = max(int(ln["y"]) + int(ln.get("h") or 0) for ln in lines) or 1
    return lines, (w or 1, h or 1), "\n".join(str(ln.get("text")) for ln in lines)


IDENT_TOL = 12           # hai cách chọn ô coi là cùng một chỗ khi lệch không quá chừng này (pixel)


def card_blocked(lines, card) -> str:
    """Chữ của một hộp đang ĐÈ lên danh sách gói (card["blockers"] — luật `before_buy`, vd «Show Ad Rewards») có trên màn này không: trả
    chữ đó, "" nếu không. Hộp che thì chữ mờ của ô gói phía sau vẫn đọc được — chọn ô / bấm lúc đó là bấm vào hộp."""
    blockers = (card or {}).get("blockers") or []
    if not blockers:
        return ""
    txt = norm_text(" ".join(str(ln.get("text") or "") for ln in lines or []))
    return next((b for b in blockers if text_has(txt, b)), "")


def _decide(lines, size, alts, card):
    """Chọn ô trên MỘT ảnh. Không có nhận diện gói (card["ident"]) → như cũ (pick_card). Có → cách MỚI (gom ô theo dòng mốc, cards.py) chạy
    cùng cách cũ, chỉ được TỪ CHỐI nhiều hơn: trả (vị trí, "") khi chắc; (None, "") khi không thấy; (None, lý do) khi KHÔNG CHẮC (ô trùng,
    hai cách chọn khác nhau, thiếu dòng mốc mà gói cần) — bên gọi dừng, không bấm, không coi là «không có gói»."""
    blk = card_blocked(lines, card)
    if blk:
        return None, "hộp «%s» đang che danh sách gói — không chọn ô nào" % blk
    old = pick_card(lines, alts, card["near_alts"], size, card["dir"])
    ident = card.get("ident")
    if not ident:
        return old, ""
    strict = strict_ident(ident)
    if not ident.get("marker"):
        return (None, "pool chưa khai dòng mốc của ô gói (luật «card_marker») mà gói cần nhận diện thêm") if strict else (old, "")
    import cards
    cs = cards.group_cards(lines, size, ident["marker"])
    card["last_cards"] = cs                              # các ô của màn này (_find_card ghi vào sổ để biết hai lần khớp có phải cùng một ô)
    new, why, c = cards.pick_package_card(lines, size, alts, card["near_alts"], card["dir"], ident, grouped=cs)
    if why:
        return None, why
    if new is not None and ident.get("fp") and not cards.same_fp(c["fp"], ident["fp"]):
        new = None                                       # không phải ô đã quét (quét hết danh sách) → coi như chưa thấy ở màn này
    if new is None:
        if old is None:
            return None, ""
        # cách cũ thấy «chữ gói + giá» mà cách mới không nhận: xem cách cũ trỏ vào ô nào
        oc = cards.card_at(cs, old)
        if oc is None:
            # không gom được ô chứa nó (dòng mốc của ô đó không đọc được / sai chữ mốc) → không kết luận được gì, kể cả «không có gói»
            return None, "không gom được ô chứa «chữ gói + giá» (dòng mốc «%s» không thấy ở ô đó)" % ident["marker"][0]
        if oc["partial"]:
            card["partial_seen"] = True                  # ô bị mép màn hình cắt: chưa thấy đủ — lướt tiếp; hết tìm mà chỉ thấy ô cắt = không chắc
            card["partial_hits"] = card.get("partial_hits", 0) + 1
            return None, ""
        if strict and (not ident.get("fp") or not cards.same_fp(oc["fp"], ident["fp"])):
            return None, ""                             # ô đủ, đã xét: thiếu chữ phụ / có chữ cấm / không phải ô đã chốt = không phải ô của gói
        return None, "cách nhận diện mới không xác nhận được ô cách cũ chọn"
    card["matched"] = c
    if old is None:
        if not strict:
            return None, "cách cũ không thấy ô mà cách mới thấy"
        # gói có chữ phụ: cách cũ chỉ được từ chối vì có NHIỀU ô «chữ gói» (chữ phụ tách được chúng) — một ô duy nhất mà cách cũ không nhận
        # thì hai cách đang hiểu màn hình khác nhau
        if len(_line_hits(lines, alts, size)) < 2:
            return None, "cách cũ không thấy ô mà cách mới thấy"
        return new, ""
    if abs(old[0] - new[0]) > IDENT_TOL or abs(old[1] - new[1]) > IDENT_TOL:
        return None, "hai cách nhận diện chọn hai ô khác nhau"
    return old, ""


def loose_price_card(lines, size, alts, card) -> str:
    """Bước tìm gói so giá theo SỐ TIỀN (money.Price trong card["near_alts"]): trên màn này có chữ của gói mà NGAY DƯỚI (trong khung ô, như
    pick_card) là một dòng TRÔNG như giá của gói nhưng không đọc chắc được (Price.loose: «120» thay «¥120», «S0.89»)? Trả chữ dòng đó, "" nếu
    không. Chỉ để KHÔNG kết luận «không có gói» (jobflow._once_left) — không bao giờ dùng để bấm."""
    prices = [p for p in (card or {}).get("near_alts") or [] if not isinstance(p, str)]
    if not prices or str((card or {}).get("dir") or "below") != "below" or not lines:
        return ""
    W, H = size
    A = _line_hits(lines, alts, size)
    for b in lines:
        t = b.get("text")
        if any(p.matches(t) for p in prices) or not any(p.loose(t) for p in prices):
            continue
        for a in A:
            if a is not b and abs(float(b["x"]) - float(a["x"])) <= 0.15 * W and 0 < float(b["y"]) - float(a["y"]) <= 0.35 * H:
                return str(t)
    return ""


def text_card_seen(lines, size, alts, card) -> str:
    """Trên màn này có CHỮ của gói (khớp nguyên dòng, không chạm mép) — có nhận diện gói thì trong một ô có đủ chữ phụ `need`, không có chữ
    cấm `deny` — dù giá không khớp? Trả chữ dòng đó, "" nếu không. Gói «1 lần» KHÔNG được coi là «đã mua» khi ô cùng chữ gói vẫn còn trên màn
    (đơn thử 69: giá khai lệch cũng trông như «không thấy ô») — đó là lệch dữ liệu / đọc sai, không phải gói đã mua."""
    hits = _line_hits(lines, alts, size)
    # ô cùng chữ mà là của GÓI KHÁC trong pool (chữ + giá khớp đúng gói đó — vd ô thường «500 · CHF 3.80» cạnh ô sale «500 · CHF 2.30» đã
    # mua): đã giải thích được, không phải lệch dữ liệu (card["explain"] — jobflow._explainer)
    explain = (card or {}).get("explain")
    if hits and callable(explain):
        try:
            known = explain(lines, size)
        except Exception:
            known = set()
        hits = [h for h in hits if (int(float(h["x"])), int(float(h["y"]))) not in known]
    if not hits:
        return ""
    ident = (card or {}).get("ident") or {}
    if ident.get("marker") and (ident.get("need") or ident.get("deny")):
        import cards
        for c in cards.group_cards(lines, size, ident["marker"]):
            if not any(h in c["lines"] for h in hits):
                continue
            if any(not cards.card_has(c, x) for x in ident.get("need") or ()) or any(cards.card_has(c, x) for x in ident.get("deny") or ()):
                continue
            return str(next(h for h in hits if h in c["lines"]).get("text"))
        return ""
    return str(hits[0].get("text"))


def _doubt_shot(nav, img, why):
    """Lưu ảnh lúc nhận diện ô KHÔNG CHẮC (để dò lại) — app/data/debug/ident; lỗi thì bỏ qua."""
    try:
        import cv2, store
        d = os.path.join(store.DATA_DIR, "debug", "ident")
        os.makedirs(d, exist_ok=True)
        if hasattr(img, "shape"):
            slug = re.sub(r"[^0-9a-z]+", "-", norm_text(str(why or "")))[:40].strip("-") or "doubt"
            name = "%s-%03d-%s.png" % (time.strftime("%Y%m%d-%H%M%S"), int(time.time() * 1000) % 1000, slug)
            cv2.imwrite(os.path.join(d, name), img)
            return "debug/ident/" + name
    except Exception:
        pass
    return ""


def _card_look(nav, alts, card, img=None):
    """(vị trí | None, chữ cả màn, lý do KHÔNG CHẮC)."""
    img = nav.e.screenshot() if img is None else img
    if not card["near_alts"] and not card.get("ident") and not getattr(nav, "buying", False) and not getattr(nav.e, "careful", False):
        import ocr
        pos = ocr.quick_find(img, alts)                  # Windows: đường nhanh (~0,1 s) — chỉ khi đúng MỘT dòng đúng bằng chữ cần tìm
        if pos:
            return (int(pos[0]), int(pos[1])), "", ""
    lines, size, seen = _look_lines(nav, img)
    pos, doubt = _decide(lines, size, alts, card)
    card["look_lines"] = (lines, size)                   # dòng chữ của lần nhìn này (đầu danh sách — edge_more; ô đã chọn — found_look)
    card["look_img"] = img
    card.setdefault("looks", []).append((lines, size))   # mọi lần nhìn của lần tìm này (jobflow._once_left: cửa hàng / danh mục gói đã thấy)
    del card["looks"][:-400]
    if not pos and not card.get("loose_seen"):
        card["loose_seen"] = loose_price_card(lines, size, alts, card)
    if not pos and not card.get("text_seen"):
        card["text_seen"] = text_card_seen(lines, size, alts, card)
    if any(not c["partial"] for c in card.get("last_cards") or []):
        card["shop_seen"] = True                         # có TRỌN một ô gói (gom theo dòng mốc của pool) — đang ở danh sách gói thật
    if doubt:
        shot = _doubt_shot(nav, img, doubt)
        if shot:
            doubt = "%s (ảnh: %s)" % (doubt, shot)
    return pos, seen, doubt


def _card_swipe(nav, direction: str):
    """Lướt danh sách một nhịp theo hướng ngón tay (left = kéo sang trái để xem phần bên phải). Kéo ~55% màn hình, giữa vùng nội dung."""
    img = nav.e.screenshot()
    H, W = img.shape[:2]
    r = None
    for k in (0.45, 0.62):                               # con trỏ không tới được điểm bắt đầu (chưa chạm gì) → thử lại ở độ cao khác một lần
        pts = {"left": (0.78 * W, k * H, 0.23 * W, k * H), "right": (0.22 * W, k * H, 0.77 * W, k * H),
               "up": (k * W, 0.75 * H, k * W, 0.3 * H), "down": (k * W, 0.3 * H, k * W, 0.75 * H)}[direction]
        r = gesture(nav, "lướt %s" % SWIPE_DIRS[direction], lambda: nav.swipe(*[int(v) for v in pts]))
        if r[0] or r[2]:
            return r
    return r


_BACK = {"left": "right", "right": "left", "up": "down", "down": "up"}


def _find_card(nav, alts, card, wait: float, abort=None):
    """Tìm ô (xem _decide); chưa thấy thì nhìn lại tới hết `wait` giây, rồi (nếu có `scroll`) lướt danh sách theo hướng đó, hết danh
    sách (lướt mà chữ trên màn hình không đổi) hoặc đủ số lần thì lướt NGƯỢC lại (máy có thể đang đứng giữa danh sách). Gói bật «quét hết
    danh sách» (ident.scan = all) → _scan_all. Trả ((x, y) | None, lý do, acted) — acted = đã có thao tác lướt (đã chạm vào máy). Nhận diện
    KHÔNG CHẮC → None + card["doubt"] (bên gọi coi là lỗi máy, không phải «không có gói»)."""
    label = "«%s»" % card["label"] if card.get("label") is not None else " / ".join("«%s»" % a for a in alts)
    what = label + ((" có «%s» %s" % (card["near_label"], NEAR_DIRS[card["dir"]])) if card["near_alts"] else "")
    card.pop("doubt", None)
    card.pop("partial_seen", None)
    card.pop("matched", None)
    card.pop("loose_seen", None)
    card.pop("text_seen", None)
    card.pop("swept", None)
    card.pop("shop_seen", None)
    card.pop("found_look", None)
    card.pop("look_lines", None)
    card.pop("looks", None)

    def doubt(why, acted):
        card["doubt"] = why
        return None, "nhận diện ô %s không chắc: %s" % (what, why), acted

    # Sổ các ô thấy trong LẦN TÌM này (có nhận diện gói): hai lần khớp gói mà sổ không chứng minh được là cùng một ô (khác chữ, hoặc giống
    # hệt nhưng hàng xóm khác) → hai ô khác nhau cùng khớp → không bấm.
    import cards as _cards
    book, hit_ids = _cards.CardBook(), set()

    def note():
        cs = card.pop("last_cards", None)
        if cs is None:
            return
        ids = book.add_screen(cs)
        m = card.get("matched")
        for c, k in zip(cs, ids):
            if c is m and k is not None:
                hit_ids.add(k)

    def found(p, acted):
        if len(hit_ids) > 1:
            return doubt("hai ô khác nhau cùng khớp gói khi lướt danh sách", acted)
        # ĐÚNG lần đọc màn hình đã chọn ô này (bước kiểm «còn 1 lượt» xét trên chính lần đọc đó — jobflow._once_left)
        card["found_look"] = (card.get("look_img"), ) + tuple(card.get("look_lines") or ((), (1, 1)))
        return p, "", acted

    def not_found(msg, acted):
        if card.get("partial_seen"):
            # ô khớp chỉ thấy khi bị mép màn hình cắt (chưa lần nào thấy đủ) → không kết luận «không có gói»
            return doubt("ô khớp gói chỉ thấy bị mép màn hình cắt, chưa lần nào thấy đủ", acted)
        return None, msg, acted

    ident = card.get("ident") or {}
    if ident.get("scan") == "all" and not ident.get("fp"):
        if not card["scroll"]:
            return doubt("gói bật «quét hết danh sách» mà bước không có «lướt danh sách»", False)
        return _scan_all(nav, alts, card, what, doubt, abort)
    park(nav)
    ready = settle(nav, abort)
    end = time.time() + wait
    def screen_key(now):                                 # so hai màn theo các ô khi có dòng mốc (chữ đếm ngược / đầu trang đọc lệch không tính)
        cs = card.get("last_cards")
        return tuple((c["fp"], c["partial"]) for c in cs) if cs else now

    def stable_look():
        """Nhìn SAU MỘT CÚ LƯỚT. Có dòng mốc (nhận diện gói): chỉ dùng lần nhìn khi các ô y hệt lần nhìn trước (danh sách đã đứng — đo thật:
        tự trượt về trang lâu hơn 0,9 s); lần nhìn lúc còn trượt KHÔNG ghi vào sổ, kết luận «không chắc» của nó cũng không tính. Tối đa 4 lần
        nhìn rồi dùng lần cuối. Không có mốc → một lần nhìn như cũ."""
        prev_key, res = None, None
        for _i in range(4):
            card.pop("matched", None)
            card.pop("last_cards", None)
            img, still = settle_still(nav, abort)
            res = _card_look(nav, alts, card, img)
            cs = card.get("last_cards")
            if cs is None:                               # pool không có mốc / không có nhận diện gói: như cũ
                break
            key = tuple((c["fp"], c["partial"]) for c in cs)
            if key == prev_key or (still and not any(c["partial"] for c in cs)):
                break
            prev_key = key
            _sleep(0.6, abort)
            park(nav)
        now = screen_key(res[1])
        note()
        return res[0], now, res[2]
    while True:
        card.pop("matched", None)
        pos, seen, why = _card_look(nav, alts, card, ready)
        seen = screen_key(seen)
        note()
        ready = None
        if why:
            return doubt(why, False)
        if pos:
            return found(pos, False)
        if time.time() >= end:
            break
        _sleep(1.0, abort)
    if not card["scroll"]:
        return not_found(("chờ %gs không thấy ô %s" % (wait, what)) if wait else "không thấy ô %s trên màn hình" % what, False)
    back = _BACK[card["scroll"]]
    # Một cú lướt HOÀN TẤT chỉ trượt danh sách, không bấm vào gì → không tính là «đã chạm» (không thấy gói sau khi lướt = «chưa mua», không
    # phải «không chắc»: gói sale hết hạn không được làm máy dừng chờ đối soát). Chỉ cú lướt hỏng GIỮA CHỪNG (không rõ đã nhả nút chưa —
    # có thể thành một cú bấm) mới là «đã chạm».
    acted, swipes, ends = False, 0, 0
    moved = False                                        # có cú lướt nào THẬT SỰ đổi màn hình chưa (lướt không ăn / hộp thoại che ≠ hết danh sách)
    # card["prove"] (jobflow._once_left): lần tìm này phải CHỨNG MINH được «ô không có» nếu không thấy — xem _sweep_proof. Thêm một lượt lướt
    # NGƯỢC LẠI về đầu kia, mỗi đầu phải được xác nhận bằng END_CONFIRM cú lướt nữa vẫn không đổi.
    prove = bool(card.get("prove"))
    need = 2 + (END_CONFIRM if prove else 0)
    plan = [(card["scroll"], card["scrolls"]), (back, 2 * card["scrolls"])] + ([(card["scroll"], 2 * card["scrolls"])] if prove else [])
    passes = []                                          # mỗi lượt: (hướng, các màn KHÁC NHAU theo thứ tự thấy, đã tới đầu?, dòng chữ màn cuối)
    for direction, limit in plan:
        same = 0
        keys, ended = [seen], False
        for _ in range(limit + need - 1):
            ok, why, a = _card_swipe(nav, direction)
            if not ok:
                # lướt hỏng: chưa tìm hết danh sách → không kết luận «không có gói» (với gói «1 lần» đó là báo khách «đã mua» sai)
                return doubt("lướt danh sách không được (%s) — chưa tìm hết" % (why or "lỗi lướt"), a)
            swipes += 1
            park(nav)
            pos, now, why = stable_look()
            if why:
                return doubt(why, acted)
            if pos:
                # nhìn lại lần nữa để lấy vị trí bấm (danh sách có thể còn nhích)
                park(nav)
                pos2, _, why2 = stable_look()
                if why2:
                    return doubt(why2, acted)
                if pos2:
                    return found(pos2, acted)
                continue
            if now == seen:
                same += 1
                if same >= need:                        # HAI lần lướt liên tiếp mà màn hình không đổi = hết danh sách theo hướng này
                    ends += 1                           # (một lần lướt có thể bị nuốt — coi là hết thì bỏ sót phần sau của danh sách)
                    ended = True
                    break
                continue
            same, seen, moved = 0, now, True
            keys.append(now)
        passes.append((direction, keys, ended, card.get("look_lines")))
    if ends < len(plan):
        # hết lượt lướt mà chưa tới được cả hai đầu danh sách: chưa tìm hết → không kết luận «không có gói» (với gói «1 lần» đó là báo khách
        # «đã mua» sai) — bên gọi coi là lỗi máy
        card["doubt"] = "chưa lướt hết danh sách"
        return None, "lướt %d lần chưa tới cả hai đầu danh sách, chưa thấy ô %s — chưa tìm hết (tăng «số lần lướt» của bước nếu danh sách dài)" % (
            swipes, what), acted
    card["swept"] = prove and moved and _sweep_proof(passes, card["scroll"], card.get("start_mark") or (), card.get("end_mark") or ())
    return not_found("lướt hết danh sách (%d lần) không thấy ô %s" % (swipes, what), acted)


END_CONFIRM = 2         # tìm có CHỨNG MINH (card["prove"]): tới «đầu danh sách» (2 lần lướt không đổi) rồi lướt thêm chừng này lần nữa vẫn không đổi
_EDGE_OF = {"left": "right", "right": "left", "up": "bottom", "down": "top"}     # lướt theo hướng ngón tay → mép phía danh sách còn tiếp


def edge_more(look_lines, direction) -> bool:
    """Màn `look_lines` = (dòng chữ, (W, H)) còn chữ CHẠM mép phía danh sách tiếp diễn theo hướng lướt `direction` (ô bị cắt ở mép = còn nội
    dung phía đó) → CHƯA phải đầu danh sách. Không có dòng chữ → coi như còn (không chứng minh được)."""
    if not look_lines:
        return True
    lines, size = look_lines
    if not lines:
        return True
    W, H = size
    side = _EDGE_OF[direction]
    for ln in lines:
        x, y, w, h = float(ln["x"]), float(ln["y"]), float(ln.get("w") or 0), float(ln.get("h") or 0)
        if (side == "right" and x + w / 2 >= W - 3) or (side == "left" and x - w / 2 <= 3) or \
                (side == "bottom" and y + h / 2 >= H - 3) or (side == "top" and y - h / 2 <= 3):
            return True
    return False


def has_mark(look_lines, marks) -> bool:
    """Màn `look_lines` = (dòng chữ, cỡ) có MỘT DÒNG đúng bằng chữ mốc (một trong các cách viết `marks`, khớp NGUYÊN DÒNG sau chuẩn hoá — như
    neo chữ gói, _line_hits; không khớp chuỗi con trên chữ cả màn: «COIN SHOP TOP» không được khớp nhờ «… COIN SHOP TOP SALE …»)."""
    if not look_lines or not marks:
        return False
    lines, size = look_lines
    return bool(_line_hits(lines or [], [m for m in marks if str(m).strip()], size))


def _sweep_proof(passes, fwd=None, start_mark=(), end_mark=()) -> bool:
    """Ba lượt lướt (tới / lui / tới lại) có CHỨNG MINH được đã đi hết danh sách không. «Lướt mà màn hình không đổi» chỉ là tín hiệu ÂM (cú lướt
    bị nuốt / banner che / bị chặn cũng y như vậy) — cần tín hiệu DƯƠNG:
      • mỗi ĐẦU «lui» (về đầu danh sách) phải có một dòng đúng bằng CHỮ MỐC ĐẦU DANH SÁCH (`start_mark` — luật pool «list_start»: chữ chỉ có ở
        màn đầu danh sách), mỗi đầu «tới» một dòng đúng bằng CHỮ MỐC CUỐI (`end_mark` — luật «list_end»); pool thiếu một trong hai → KHÔNG chứng
        minh (đầu tới chỉ dựa danh mục gói thường thì sai khi đuôi danh sách toàn gói «1 lần»). Bên gọi kiểm thêm danh mục gói
        (jobflow._once_left: mọi gói thường của pool đều đã thấy nguyên ô);
      • (lớp thêm) mọi lượt đều tới đầu (đã xác nhận bằng END_CONFIRM lần lướt thêm), mép phía danh sách tiếp diễn ở mỗi đầu KHÔNG có ô bị cắt
        (edge_more), lượt tới lại cho ra ĐÚNG dãy màn của lượt lui theo thứ tự ngược, mọi màn thấy ở lượt đầu đều có trong lượt lui.
    Thiếu một điều → không chứng minh (bên gọi: lỗi máy — không hoàn, không mua)."""
    if len(passes) < 3 or not all(p[2] for p in passes) or not start_mark or not end_mark:
        return False
    for direction, _keys, _e, look in passes:
        if not has_mark(look, end_mark if direction == fwd else start_mark):
            return False
    if any(edge_more(look, direction) for direction, _keys, _e, look in passes):
        return False
    a, b, c = passes[0][1], passes[1][1], passes[2][1]
    return len(b) >= 2 and c == list(reversed(b)) and all(k in b for k in a)


SCAN_SETTLE = 3.0       # quét cả danh sách: chờ màn đứng yên tối đa bao lâu (danh sách eFootball tự trượt về trang sau cú lướt, lâu hơn LOOK_SETTLE)


def _look_cards(nav, marker, abort=None):
    """Nhìn màn danh sách gói khi quét cả danh sách («quét hết», «Danh mục»): chờ màn đứng yên (tối đa SCAN_SETTLE); còn ô bị cắt mà các ô vẫn
    đổi giữa hai lần nhìn (danh sách còn trượt về trang) → nhìn lại, tối đa 3 lần. Đo thật 2026-12-18: chụp lúc danh sách còn trượt làm cột
    phải bị cắt ở mọi trang → 3 gói «không thấy»."""
    import cards
    prev = None
    for _ in range(4):
        park(nav)
        img, still = settle_still(nav, abort, cap=SCAN_SETTLE)
        lines, size, txt = _look_lines(nav, img)
        cs = cards.group_cards(lines, size, marker)
        key = tuple((c["fp"], c["partial"]) for c in cs)
        # settle THẤY màn đứng yên + không ô nào bị cắt → xong. Giai đoạn MUA (chỉ ngủ cố định), hết giờ mà màn còn đổi, hoặc còn ô bị cắt
        # → phải thấy CÙNG các ô ở hai lần nhìn liền nhau
        if key == prev or (still and not any(c["partial"] for c in cs)):
            break
        prev = key
        _sleep(0.6, abort)
    return lines, size, txt


def sweep(look, swipe, direction, limit, on_screen=None, key=None, need=2, info=None):
    """Lướt theo `direction` tới HẾT danh sách. Hết = hai lần lướt LIÊN TIẾP mà màn hình không đổi — một lần lướt có thể bị nuốt (máy chậm,
    con trỏ hụt), coi một lần không đổi là hết thì bỏ sót phần sau của danh sách (sót một ô trùng = tưởng gói chỉ có một ô).
    on_screen(lines, size) được gọi cho mỗi màn MỚI (kể cả màn đang đứng). `key(lines, size, txt)` = cái để so hai màn (mặc định cả chữ màn
    hình; danh sách gói nên so theo các ô — dòng đếm ngược đổi theo giờ, dòng đầu trang hay bị đọc lệch). Trả (True, None) khi tới hết;
    (False, lý do) khi lướt lỗi / quá `limit` lần lướt. `need`: số lần lướt LIÊN TIẾP không đổi mới coi là hết (tìm có chứng minh: thêm
    END_CONFIRM lần xác nhận). `info` (dict) nhận: keys = các màn KHÁC NHAU theo thứ tự thấy, last = (dòng chữ, cỡ) của màn cuối."""
    prev, same = None, 0
    keys = []
    for _ in range(limit + need):
        lines, size, txt = look()
        txt = key(lines, size, txt) if key else txt
        if info is not None:
            info["last"] = (lines, size)
        if prev is not None and txt == prev:
            same += 1
            if same >= need:
                if info is not None:
                    info["keys"] = keys
                return True, None
        else:
            same, prev = 0, txt
            keys.append(txt)
            if on_screen is not None:
                on_screen(lines, size)
        ok, why = swipe(direction)
        if not ok:
            return False, why or "không lướt được"
    return False, "không thấy hết danh sách sau %d lần lướt" % limit


def _scan_all(nav, alts, card, what, doubt, abort=None):
    """«Quét hết danh sách» (gói dễ trùng): về đầu danh sách, lướt tới cuối, đếm các ô KHÁC NHAU khớp gói (cards.CardBook); đúng MỘT thì lướt
    ngược lại tới ô đó, kiểm lại dấu vân tay + hàng xóm rồi trả vị trí. Không về được đầu / không thấy cuối / từ hai ô trở lên → không bấm."""
    import cards
    ident = card["ident"]
    fwd, back = card["scroll"], _BACK[card["scroll"]]
    limit = 2 * card["scrolls"] + 4
    acted = False

    class _Blocked(Exception):
        pass

    def look():
        r = _look_cards(nav, ident["marker"], abort)
        card.setdefault("looks", []).append((r[0], r[1]))     # mọi màn đã nhìn (jobflow._once_left: danh mục gói đã thấy)
        del card["looks"][:-400]
        blk = card_blocked(r[0], card)
        if blk:
            raise _Blocked(blk)                          # hộp đang che danh sách: không quét / không chọn ô nào
        return r

    def swipe(direction):
        nonlocal acted
        ok, why, a = _card_swipe(nav, direction)
        if not ok:
            acted = acted or a                           # chỉ cú lướt HỎNG giữa chừng mới có thể thành một cú bấm (xem _find_card)
        return ok, why

    def key(lines, size, txt):                           # màn hình «không đổi» = cùng các ô (chữ đếm ngược / dòng đầu trang đọc lệch không tính)
        return tuple((c["fp"], c["partial"]) for c in cards.group_cards(lines, size, ident["marker"])) or txt
    try:
        prove = bool(card.get("prove"))
        need = 2 + (END_CONFIRM if prove else 0)
        info1, info2 = {}, {}
        ended, why = sweep(look, swipe, back, limit, key=key, need=need, info=info1)  # 1) về đầu danh sách
        if not ended:
            return doubt("không về được đầu danh sách: %s" % why, acted)
        book, hits, unproven = cards.CardBook(), set(), []
        screens = [0]

        def record(lines, size):                             # 2) lướt tới cuối, ghi mọi ô
            screens[0] += 1
            cs = cards.group_cards(lines, size, ident["marker"])
            for c, k in zip(cs, book.add_screen(cs)):
                if k is not None and cards.matches(c, alts, card["near_alts"], size, card["dir"], ident.get("need") or (), ident.get("deny") or ()):
                    hits.add(k)
            # cách cũ thấy «chữ gói + giá» ở chỗ KHÔNG thuộc ô đủ nào (dòng mốc không đọc được / ô bị mép cắt): chưa xét được ô đó
            old = pick_card(lines, alts, card["near_alts"], size, card["dir"])
            if not card.get("loose_seen"):
                card["loose_seen"] = loose_price_card(lines, size, alts, card)
            if not card.get("text_seen"):
                card["text_seen"] = text_card_seen(lines, size, alts, card)
            if any(not c["partial"] for c in cs):
                card["shop_seen"] = True
            oc = cards.card_at(cs, old) if old else None
            if old and (oc is None or oc["partial"]):
                unproven.append("ô bị mép màn hình cắt" if oc is not None else "dòng mốc «%s» không đọc được ở ô đó" % ident["marker"][0])
        ended, why = sweep(look, swipe, fwd, limit, record, key=key, need=need, info=info2)
        if not ended:
            return doubt("không xác định được cuối danh sách: %s" % why, acted)
        if len(hits) > 1:
            return doubt("có %d ô khác nhau khớp gói trong cả danh sách" % len(hits), acted)
        if not hits:
            if unproven:
                # không kết luận «không có gói» (với gói «1 lần» đó là báo khách «đã mua» sai)
                return doubt("quét hết không thấy ô đủ nào khớp gói, nhưng thấy «chữ gói + giá» ở chỗ chưa xét được (%s)" % unproven[0], acted)
            if prove:
                # bằng chứng «ô không có»: lướt NGƯỢC lại về đầu, dãy màn phải đúng là dãy lúc quét theo thứ tự ngược (xem _sweep_proof)
                info3 = {}
                ended3, _why3 = sweep(look, swipe, back, limit, key=key, need=need, info=info3)
                card["swept"] = bool(ended3) and screens[0] >= 2 and _sweep_proof([
                    (back, info1.get("keys") or [], True, info1.get("last")), (fwd, info2.get("keys") or [], True, info2.get("last")),
                    (back, info3.get("keys") or [], True, info3.get("last"))], fwd, card.get("start_mark") or (), card.get("end_mark") or ())
            return None, "quét hết danh sách không thấy ô %s" % what, acted
        target = book.cards[hits.pop()]
        ident["fp"] = list(target["fp"])                     # các bước sau (kiểm «còn 1 lượt», bấm mua) chỉ nhận đúng ô này
        # (cả danh sách chỉ có MỘT ô khớp gói — sổ tính «không chứng minh được là cùng ô» thành hai — nên lúc lướt lại, ô khớp gói không mâu thuẫn
        # hàng xóm chính là ô đó)
        for _ in range(limit):                               # 3) lướt ngược lại tới ô đã quét
            lines, size, txt = look()
            cs = cards.group_cards(lines, size, ident["marker"])
            for i, c in enumerate(cs):
                if c["partial"] or not any(cards.same_fp(f, c["fp"]) for f in target["fps"]):
                    continue
                pv = cs[i - 1]["fp"] if i > 0 and not cs[i - 1]["partial"] else None
                nx = cs[i + 1]["fp"] if i + 1 < len(cs) and not cs[i + 1]["partial"] else None
                if (pv and target["prevs"] and not any(cards.same_fp(p, pv) for p in target["prevs"])) \
                        or (nx and target["nexts"] and not any(cards.same_fp(n, nx) for n in target["nexts"])):
                    continue
                pos = cards.matches(c, alts, card["near_alts"], size, card["dir"], ident.get("need") or (), ident.get("deny") or ())
                if pos:
                    card["matched"] = c
                    card["found_look"] = (None, lines, size)     # đúng lần đọc đã chọn ô (jobflow._once_left xét «còn 1 lượt» trên đó)
                    return pos, "", acted
            ok, why = swipe(back)
            if not ok:
                return doubt("lướt lại tới ô đã quét không được (%s)" % (why or "lỗi lướt"), acted)
        return doubt("đã quét thấy đúng một ô nhưng lướt lại không tìm lại được ô đó", acted)
    except _Blocked as e:
        return doubt("hộp «%s» đang che danh sách gói — không quét / không chọn ô nào" % e, acted)


def _card_still_there(nav, alts, card, pos, tol: int = 45):
    """Hàm kiểm của bước bấm vào ô: ô đó (chữ + chữ đi kèm) còn ở quanh vị trí cũ trên ảnh `img` không."""
    def check(img) -> bool:
        lines, size, _ = _look_lines(nav, img)
        p, why = _decide(lines, size, alts, card)        # (có nhận diện gói: cùng luật lúc chọn — trùng ô / khác ô thì KHÔNG bấm)
        return bool(p) and not why and abs(p[0] - pos[0]) <= tol and abs(p[1] - pos[1]) <= tol
    return check


TYPE_GAP_MAX = 2.0       # quãng nghỉ dài nhất giữa hai ký tự của bước «gõ chữ» (trường `gap`)
CLEAR_PAUSE = 0.6        # bước «gõ chữ» có `clear`: nghỉ sau Cmd+A và sau phím Xoá cho ô kịp chọn hết / xoá hết


IMAGE_MIN = 0.9          # độ giống tối thiểu mặc định của bước «bấm vào vùng ảnh» (xem eyes.locate_image)


def step_image(tmpl: dict):
    """Đọc bước «bấm vào vùng ảnh»: (ảnh mẫu BGR, độ giống tối thiểu 0,5…0,99, chỗ hình được cắt ra (cx, cy) | None). Sai → ConfigError."""
    try:
        pic = decode_image(tmpl.get("image"))
    except ValueError as e:
        raise ConfigError("bước «Bấm vào vùng ảnh»: %s" % e)
    try:
        need = float(tmpl.get("min") or IMAGE_MIN)
    except (TypeError, ValueError):
        raise ConfigError("bước «Bấm vào vùng ảnh»: độ giống tối thiểu phải là số")
    if not (need > 0):                                   # số âm, 0, NaN → mặc định (không tụt về mức dễ dãi nhất)
        need = IMAGE_MIN
    if need > 1:                                         # ghi theo phần trăm (90) cũng nhận
        need /= 100.0
    need = max(0.5, min(need, 0.99))
    try:
        near = (int(tmpl["x"]) + int(tmpl["w"]) // 2, int(tmpl["y"]) + int(tmpl["h"]) // 2)
    except (KeyError, TypeError, ValueError, OverflowError):
        near = None
    return pic, need, near


def _find_image_wait(nav, pic, need: float, near, wait: float, abort=None):
    """Tìm ảnh mẫu trên màn hình; chưa thấy thì nhìn lại mỗi giây tới hết `wait` giây. Trả ((x, y) | None, điểm giống cao nhất đã gặp).
    Thấy ở lần nhìn LẠI thì chờ màn hình đứng yên rồi lấy lại vị trí (lần nhìn đầu thì bên gọi đã chờ LOOK_SETTLE; _find_wait của bước
    «bấm chữ» chặt hơn: luôn đòi hai lần nhìn cùng chỗ)."""
    def look():
        return nav.e.find_image(pic, nav.e.screenshot(), need, near)
    end = time.time() + wait
    again, top = False, 0.0
    while True:
        pos, score = look()
        top = max(top, score)
        if pos and again:
            _sleep(LOOK_SETTLE, abort)
            pos, score = look()
            top = max(top, score)
        if pos:
            return pos, top
        if time.time() >= end:
            return None, top
        again = True
        _sleep(1.0, abort)


def _image_still_there(nav, pic, need: float, pos, tol: int = 45):
    """Hàm kiểm cho bước «bấm vào vùng ảnh»: hình cần bấm còn nằm quanh vị trí cũ trên ảnh `img` không."""
    def check(img) -> bool:
        p, _ = nav.e.find_image(pic, img, need, pos)
        return bool(p) and abs(p[0] - pos[0]) <= tol and abs(p[1] - pos[1]) <= tol
    return check


def _not_seen(label: str, wait: float) -> str:
    return ("chờ %gs không thấy chữ «%s» trên màn hình" % (wait, label)) if wait else "không thấy chữ «%s» trên màn hình" % label


def _not_still(label: str) -> str:
    return "thấy chữ «%s» nhưng nó chưa đứng yên (màn hình còn đang chuyển cảnh / trôi) — không bấm vào chỗ đang chạy" % label


def observed_what(step: dict, vars: dict) -> str:
    """Lời mô tả bước để GHI LỊCH SỬ. Bước gõ chữ ghi TRỰC TIẾP (không qua {{biến}}) có thể là mật khẩu gõ tay → chỉ ghi số ký tự."""
    if _literal_typed(step):
        return "Gõ %d ký tự" % len(str(step.get("text") or "")) + (" (bỏ qua nếu lỗi)" if step.get("optional") else "")
    return describe(step, vars)


def _literal_typed(step: dict) -> str:
    """Chữ gõ TRỰC TIẾP của bước «gõ chữ» (không qua {{biến}}) — có thể là mật khẩu gõ tay; "" nếu không phải."""
    raw = str(step.get("text") or "") if step.get("type") == "type" else ""
    return raw if raw and not PLACEHOLDER.search(raw) else ""


def observed_why(step: dict, why) -> str:
    """Lời kết quả của bước để GHI LỊCH SỬ / lời báo của đơn: bỏ chữ gõ trực tiếp («…» trong lời mô tả bước có nhắc lại nó) ra khỏi lời."""
    why = str(why or "")
    raw = _literal_typed(step)
    return why.replace("«%s»" % raw, "«(%d ký tự)»" % len(raw)) if raw else why


def said(step: dict, vars: dict) -> str:
    """Tên bước trong lời báo HỎNG của một giai đoạn / đơn (đi vào nhật ký, lời báo của đơn, lịch sử): như describe nhưng bước gõ chữ
    trực tiếp chỉ nói số ký tự."""
    return observed_what(step, vars) if _literal_typed(step) else _describe(step, vars)


def watch_phase(nav, label, total=None, start=0):
    """Báo cho bộ theo dõi của máy (nav.observer — xem history.Tracker): sắp chạy một DANH SÁCH bước (giai đoạn `label`, `total` bước),
    bắt đầu từ bước thứ `start` (0 = đầu; «chạy tiếp từ bước N» thì các bước được đếm tiếp từ N)."""
    obs = getattr(nav, "observer", None)
    if obs is not None:
        try:
            obs.phase(label, total, start) if start else obs.phase(label, total)
        except Exception:
            pass


def exec_step(nav, tmpl: dict, vars: dict, abort=None):
    """Chạy 1 bước (mẫu chưa thế biến). Trả (ok, lý do, acted). Lý do không chứa giá trị bí mật.
    Máy có bộ theo dõi (nav.observer) thì báo cho nó lúc BẮT ĐẦU và lúc XONG bước — «máy nào đang chạy bước nào» + lịch sử. Chữ báo đi là
    lời mô tả ĐÃ CHE (describe: giữ nguyên tên {{username}}, {{password}}, {{otp}}). Theo dõi trục trặc không bao giờ làm hỏng bước."""
    _listen(nav)
    remark = getattr(getattr(nav, "h", None), "remark", None) if tmpl.get("type") in INPUT_TYPES else None
    if remark is not None:
        remark()                                    # ranh giới bước: bộ đếm lệnh của board đang mất mốc thì hỏi `status` một lần (còn mốc: không gửi gì)
    obs = getattr(nav, "observer", None)
    if obs is None:
        return _exec_step(nav, tmpl, vars, abort)
    try:
        obs.step_begin(observed_what(tmpl, vars), tmpl.get("type"))
    except Exception:
        return _exec_step(nav, tmpl, vars, abort)
    try:
        r = _exec_step(nav, tmpl, vars, abort)
    except Aborted:
        obs.step_end(False, "đã dừng theo yêu cầu")
        raise
    except (ConfigError, InputError) as e:              # lời của hai loại lỗi này do tool tạo ra (đã che biến bí mật; chữ gõ trực tiếp bỏ ra ở observed_why)
        obs.step_end(False, observed_why(tmpl, e))
        raise
    except Exception as e:
        obs.step_end(False, "lỗi: %s" % e.__class__.__name__)
        raise
    obs.step_end(r[0], observed_why(tmpl, r[1]))
    return r


def _coords(tmpl: dict, what: str) -> tuple:
    """Toạ độ (x, y) của bước. Thiếu / không phải số → lỗi cấu hình: không bao giờ bấm bừa vào (0,0)."""
    try:
        return int(tmpl["x"]), int(tmpl["y"])
    except (KeyError, TypeError, ValueError):
        raise ConfigError("bước «%s» thiếu toạ độ x, y (phải là số)" % what)


def _seconds(tmpl: dict, key: str, default: float, what: str) -> float:
    """Số giây ghi ở bước; KHÔNG ghi thì lấy mặc định, ghi 0 thì là 0 (không coi 0 là «không ghi»). Không phải số → lỗi cấu hình."""
    v = tmpl.get(key)
    if v is None or v == "":
        return float(default)
    try:
        return max(0.0, float(v))
    except (TypeError, ValueError):
        raise ConfigError("bước «%s»: số giây phải là số" % what)


# ---- Nút xác nhận của BẢNG MUA hệ thống (App Store) — bước «bấm vào chữ» có `sheet` ----
# Đơn thật 78 (2026-12-22, máy 04, «Starter Set: Luis Suárez» $0.99): 20 giây sau bước bấm «Purchase» bảng App Store VẪN mở, nút vẫn xanh,
# không có hộp mật khẩu (ảnh lúc hỏng: bộ đọc đọc được chữ dọc «Purchase» nguyên dòng giữa nút) — cú bấm không ăn (bảng chưa nhận chạm lúc
# StoreKit còn tải — cùng kiểu hộp «Require password», đơn 70) / StoreKit chậm, hoặc bước cũ (khớp chuỗi con, cả màn) bấm vào chỗ khác có chữ
# «Purchase» (nền là trang chi tiết gói của game) — ảnh không phân định được. Bước có `sheet` vì thế:
#   (1) CHỜ bảng hiện (tối đa `sheet_wait` giây, mặc định SHEET_WAIT — máy phản hồi chậm): chỉ bấm khi bảng ĐỦ và ĐỨNG YÊN — chữ `sheet`
#       («App Store») nguyên dòng + nút nguyên dòng CÙNG HƯỚNG CHỮ với nó (bảng xoay dọc trên iPhone 8; nút của game nằm ngang không tính) +
#       (gói có giá theo số tiền, `price`) ĐÚNG MỘT dòng giá trong vùng bảng, khớp giá gói — hai lần nhìn liền nhau giống nhau. Giá lệch / hai
#       dòng giá / hai nút → không bấm. Thấy chữ lỗi của game (luật pool — nav.purchase_stops) → dừng ngay;
#   (2) ngay trước cú bấm đầu: gọi MỐC TIỀN (nav.money_mark — jobflow: báo «purchasing», ghi sổ; từ đây lỗi = đối soát); bấm (con trỏ tới nơi
#       thì nhìn lại: bảng vẫn y nguyên, chưa có hộp mật khẩu / chữ kết quả);
#   (3) chờ chữ `confirm` (hộp mật khẩu) tối đa `confirm_wait` giây (mỗi cú bấm còn ít nhất SHEET_TAP_WINDOW giây); chưa thấy mà sau
#       `retry_after` giây bảng VẪN Y NGUYÊN ở MỌI lần nhìn từ sau cú bấm (chữ bảng + giá + nút cùng chỗ, vùng ảnh quanh nút giống ảnh trước cú
#       bấm đầu; một lần thấy khác là thôi hẳn) và cả lần nhìn lúc con trỏ tới nơi → bấm lại, tối đa `retry` lần (≤ SHEET_RETRY_CAP). NGOẠI LỆ
#       CÓ CHỦ ĐÍCH của luật «giai đoạn mua không bấm lại» — chỉ ở bước này. Vì sao không thành mua hai lần:
#         • một bảng = MỘT yêu cầu thanh toán của game (StoreKit); bấm lại nút của CÙNG bảng không tạo giao dịch thứ hai; bảng đã nhận chạm thì
#           iOS đổi nút (vòng xoay / «Done») hoặc đóng bảng → không còn nút nguyên dòng ở chỗ cũ / vùng ảnh quanh nút khác → không bấm lại;
#         • máy «Always Require» (điều kiện của máy nhận đơn): chưa gõ mật khẩu thì chưa trừ tiền — cú bấm chỉ mở hộp mật khẩu;
#         • máy KHÔNG «Always Require» (trong 15 phút sau lần gõ mật khẩu trước): cú bấm ăn = mua luôn, bảng đóng → không còn nút → không bấm
#           lại; thấy chữ KẾT QUẢ mua (luật pool) → không bấm nữa (chữ «thành công» thì vẫn chờ hộp mật khẩu: có thể là hộp của lần mua trước);
#         • mỗi cú bấm lại đều nhìn MỚI ngay trước khi bấm (kiểm lúc con trỏ tới nơi): có hộp mật khẩu / chữ kết quả / bảng đổi → không bấm.
#       Chữ «Purchase» ở chỗ khác («Purchase Successful», «Purchase Details» của game, «In-App Purchase» của bảng) không bao giờ là nút: nút
#       phải là MỘT DÒNG đúng bằng chữ cần bấm.
#   Hết `confirm_wait` mà chưa thấy → bước hỏng (đã qua mốc tiền → đối soát) — không bao giờ gõ mật khẩu vào chỗ khác.
SHEET_WAIT = 90.0            # giây chờ bảng mua hiện sau khi bấm ô gói (máy / StoreKit phản hồi chậm)
SHEET_WAIT_MAX = 180.0
SHEET_SETTLE = 1.5           # giây giữa hai lần nhìn «bảng đứng yên»
SHEET_SETTLE_MAX = 5.0
SHEET_RETRY_CAP = 2          # bấm lại nút của bảng tối đa chừng này lần (tổng ≤ 3 cú bấm)
SHEET_RETRY_AFTER = 8.0      # chưa thấy hộp mật khẩu sau chừng này giây kể từ cú bấm gần nhất mới xét bấm lại
SHEET_RETRY_AFTER_MIN = 5.0  # không bao giờ bấm lại sớm hơn (bảng có thể đang xử lý cú bấm trước)
SHEET_CONFIRM_WAIT = 50.0    # giây chờ hộp mật khẩu kể từ cú bấm đầu…
SHEET_CONFIRM_MAX = 120.0
SHEET_TAP_WINDOW = 15.0      # …và MỖI cú bấm (kể cả cú bấm lại) còn ít nhất chừng này giây để hộp mật khẩu hiện (máy phụ: đọc chữ bảng xoay dọc
                             # ~5 s / lần nhìn — một vòng bấm lại mất cả chục giây; cú bấm lại ăn sát hạn chót không được thành «không thấy»)
SHEET_SAME = 12              # px: nút ở hai lần nhìn lệch không quá chừng này = cùng chỗ
SHEET_PANEL = 0.8            # phần điểm ảnh SÁNG (> 200) của nửa phải màn hình từ chừng này = có thể đang có bảng mua (sheet_panel)


def is_sheet(st: dict) -> bool:
    """Bước «bấm vào chữ» của BẢNG MUA hệ thống (có `sheet`)."""
    return isinstance(st, dict) and st.get("type") == "tap_text" and bool(str(st.get("sheet") or "").strip())


def sheet_opts(tmpl: dict, vars: dict):
    """Tuỳ chọn của bước bảng mua (xem trên) hoặc None nếu bước không có `sheet`. `price` không ra được giá theo số tiền (máy không ví / web cũ
    không gửi giá) → không kiểm giá (như cách cũ)."""
    anchor = alternatives(subst(str(tmpl.get("sheet") or ""), vars))
    if not anchor:
        return None
    what = "Bấm vào chữ (bảng mua)"
    price = None
    if str(tmpl.get("price") or "").strip():
        price = next((a for a in near_targets(str(tmpl.get("price")), vars) if not isinstance(a, str)), None)
    confirm = alternatives(subst(str(tmpl.get("confirm") or ""), vars))
    try:
        retry = int(tmpl.get("retry") if tmpl.get("retry") not in (None, "") else 0)
    except (TypeError, ValueError):
        raise ConfigError("bước «%s»: số lần bấm lại phải là số" % what)
    return {"anchor": anchor, "price": price, "confirm": confirm, "name_need": str(vars.get("package.sheet_text") or "").strip(),
            "wait": min(_seconds(tmpl, "sheet_wait", SHEET_WAIT, what), SHEET_WAIT_MAX),
            "settle": min(max(_seconds(tmpl, "settle", SHEET_SETTLE, what), 0.5), SHEET_SETTLE_MAX),
            "retry": max(0, min(retry, SHEET_RETRY_CAP)) if confirm else 0,      # bấm lại chỉ khi có chữ `confirm` để biết cú bấm đã ăn
            "after": max(_seconds(tmpl, "retry_after", SHEET_RETRY_AFTER, what), SHEET_RETRY_AFTER_MIN),
            "cwait": min(_seconds(tmpl, "confirm_wait", SHEET_CONFIRM_WAIT, what), SHEET_CONFIRM_MAX)}


def _tall(ln) -> bool:
    return float(ln.get("h") or 0) > float(ln.get("w") or 0)


def _box(ln):
    x, y, w, h = float(ln["x"]), float(ln["y"]), float(ln.get("w") or 0), float(ln.get("h") or 0)
    return x - w / 2, y - h / 2, x + w / 2, y + h / 2


def sheet_state(lines, alts, o):
    """Bảng mua trên các dòng chữ `lines` (nav.e.text_lines). Trả (trạng thái, lý do, chắc_không_bấm):
    trạng thái = {"pos": tâm nút, "price": chữ dòng giá | None, "name": chữ dòng tên gói | None} khi bảng ĐỦ để bấm; None + lý do khi chưa.
    chắc_không_bấm = bảng đã có chữ bảng + nút mà giá LỆCH / có hai dòng giá / hai nút — không phải «chưa tải xong»."""
    import ocr as _ocr
    import money as _money
    whole = lambda ln, al: any(_ocr.whole_line(_flat(ln.get("text")), _flat(a)) for a in al)
    anchors = [ln for ln in lines or [] if whole(ln, o["anchor"])]
    if len(anchors) != 1:
        return None, ("chưa thấy chữ «%s» của bảng mua" % o["anchor"][0]) if not anchors else \
            "thấy %d dòng «%s» — không rõ bảng mua" % (len(anchors), o["anchor"][0]), False
    an = anchors[0]
    tall = _tall(an)
    buttons = [ln for ln in lines if _tall(ln) == tall and whole(ln, alts)]
    if not buttons:
        return None, "chưa thấy nút «%s» (một dòng đúng bằng chữ đó, cùng hướng chữ với «%s»)" % (alts[0], o["anchor"][0]), False
    if len(buttons) > 1:
        return None, "thấy %d nút «%s» trên bảng mua — không biết bấm nút nào" % (len(buttons), alts[0]), True
    bt = buttons[0]
    a0, b0 = _box(an), _box(bt)
    x0, y0, x1, y1 = min(a0[0], b0[0]), min(a0[1], b0[1]), max(a0[2], b0[2]), max(a0[3], b0[3])
    mx, my = 0.1 * (x1 - x0), 0.1 * (y1 - y0)
    inside = [ln for ln in lines if ln is not an and ln is not bt and _tall(ln) == tall
              and x0 - mx <= float(ln["x"]) <= x1 + mx and y0 - my <= float(ln["y"]) <= y1 + my]
    priced = [ln for ln in inside if _money.parse(str(ln.get("text") or "")) is not None]
    st = {"pos": (int(bt["x"]), int(bt["y"])), "price": None, "name": None}
    # tên gói (ghi nhật ký + lời báo đối soát): dòng dài nhất nằm GIỮA chữ «App Store» và dòng giá theo trục đọc của bảng (bảng dọc: trục x —
    # ảnh thật đơn 78: «App Store» 734 · tên 850 · giá 1016 · «Account: <Apple ID>» 1135 · nút 1263; bảng ngang: trục y). Dòng tài khoản luôn
    # ở SAU giá nên không bao giờ được chọn; thêm _safe_name cho chắc. Không có dòng giá → không ghi tên.
    if len(priced) == 1:
        axis = (lambda ln: float(ln["x"])) if tall else (lambda ln: float(ln["y"]))
        lo, hi = sorted((axis(an), axis(priced[0])))
        named = [ln for ln in inside if ln not in priced and lo < axis(ln) < hi and len(_flat(ln.get("text"))) >= 4 and _safe_name(ln.get("text"))]
        if named:
            st["name"] = str(max(named, key=lambda ln: len(str(ln.get("text") or ""))).get("text") or "")
    if o.get("name_need"):
        # web gửi chữ tên gói trên bảng (`sheet_text` của gói): bảng phải có dòng chứa chữ đó — không có → không bấm (bảng của gói khác)
        if not any(text_has(norm_text(ln.get("text")), o["name_need"]) for ln in inside):
            return None, "bảng mua không có chữ «%s» của gói" % o["name_need"], True
    p = o["price"]
    if p is not None:
        if not priced:
            return None, "bảng mua chưa có dòng giá (cần %s)" % p, False
        if len(priced) > 1:
            return None, "bảng mua có %d dòng giá (%s) — không biết dòng nào là giá gói" % (
                len(priced), ", ".join("«%s»" % ln.get("text") for ln in priced)), True
        if not p.matches(priced[0].get("text")):
            return None, "bảng App Store ghi giá «%s» khác giá gói %s" % (priced[0].get("text"), p), True
    if priced:
        st["price"] = str(priced[0].get("text") or "")
    return st, "", False


def _safe_name(t) -> bool:
    """Chữ đọc trên bảng KHÔNG giống tài khoản / Apple ID («Account: …», email — kể cả đọc sai «Acc0unt…», «…©tilvex.click») — mới được ghi
    vào lời báo. Phỏng đoán theo chữ: thà bỏ tên gói còn hơn lộ Apple ID của máy."""
    raw = str(t or "")
    n = norm_text(raw)
    return not (re.search(r"[@©®]", raw) or re.search(r"acc[o0]unt|tai khoan|apple ?id", n) or re.search(r"\w\.[a-z]{2,}\b", n))


def sheet_panel(img) -> bool:
    """TẤM SÁNG lớn ở nửa phải màn hình (bảng mua App Store dọc trên iPhone 8 phủ cả nửa phải: ảnh thật đơn 78 — 93% điểm ảnh nửa phải sáng;
    cửa hàng eFootball ~1%, hộp «Purpose…» ~50%). Kiểm bằng HÌNH, thêm cho kiểm bằng chữ khi bộ đọc đọc hụt một bảng cũ."""
    import cv2
    if not hasattr(img, "shape"):
        return False
    H, W = img.shape[:2]
    half = img[:, W // 2:]
    g = cv2.cvtColor(half, cv2.COLOR_BGR2GRAY) if half.ndim == 3 else half
    return float((g > 200).mean()) > SHEET_PANEL


def _sheet_same(a, b) -> bool:
    return (abs(a["pos"][0] - b["pos"][0]) <= SHEET_SAME and abs(a["pos"][1] - b["pos"][1]) <= SHEET_SAME
            and norm_text(a["price"] or "") == norm_text(b["price"] or ""))


def _stops(nav) -> tuple:
    """(chữ «nạp thành công», chữ thất bại / không mua được) của luật pool — jobflow đặt nav.purchase_stops quanh các bước mua."""
    s = getattr(nav, "purchase_stops", None) or {}
    return list(s.get("ok") or []), list(s.get("fail") or [])


def _buy_error(nav, img, txt) -> bool:
    """Lần nhìn này (ảnh `img`, chữ `txt`) là hộp lỗi mua của game SAU khi Apple đã báo xong lần mua này? jobflow trả lời (nav.purchase_stops["err"]); không có / hỏng → không."""
    fn = (getattr(nav, "purchase_stops", None) or {}).get("err")
    try:
        return bool(fn and fn(img, txt))
    except Aborted:
        raise
    except Exception:
        return False


def _money_mark(nav):
    """MỐC TIỀN (jobflow đặt nav.money_mark quanh bước có `money: true`): từ đây cú chạm có thể làm Apple trừ tiền — jobflow báo «purchasing»,
    ghi sổ «bắt đầu mua», lỗi sau đó = đối soát. Ném lỗi (web đóng đơn…) = không được bấm."""
    fn = getattr(nav, "money_mark", None)
    if fn is not None:
        fn()


def sheet_tap(nav, tmpl: dict, alts: list, label: str, vars: dict, abort=None):
    """Bước «bấm vào chữ» có `sheet` — nút xác nhận của bảng mua hệ thống (xem chú thích đầu mục). Trả (ok, lời, đã chạm máy?)."""
    o = sheet_opts(tmpl, vars)
    ok_txt, fail_txt = _stops(nav)
    ready = getattr(nav, "sheet_ready", False)
    try:
        nav.sheet_ready = False                          # dấu dùng MỘT lần: bước bảng mua thứ hai trong cùng lượt không có lần kiểm nào trước nó
    except Exception:
        pass
    if not ready:
        # chỉ bấm nút của bảng mua trong ĐƠN THẬT, khi jobflow đã thấy KHÔNG có bảng nào (hai lần nhìn + kiểm bằng hình) ngay trước cú bấm ô gói
        # của chính lần mua này — bảng đang thấy chắc chắn là bảng vừa mở, không phải bảng cũ (gói khác cùng giá)
        return False, "chưa xác nhận «không có bảng mua» ngay trước khi bấm ô gói của lần mua này — không bấm «%s»" % label, False

    def look():
        img = nav.e.screenshot()
        lines = nav.e.text_lines(img) or []
        return img, lines, norm_text(" ".join(str(ln.get("text") or "") for ln in lines))

    def has(txt, al):
        return next((a for a in al if text_has(txt, a)), None)
    # (1) chờ bảng đủ + đứng yên
    park(nav)
    end = time.time() + o["wait"]
    prev, prev_img, firm, last = None, None, None, ""
    while True:
        img, lines, txt = look()
        c, f, s = has(txt, o["confirm"]), has(txt, fail_txt), has(txt, ok_txt)
        if s:
            # chữ «nạp thành công» khi CHƯA bấm nút của bảng: không thể là của lần mua này (chưa có cú chạm nào trả tiền được) — thông báo của lần
            # mua TRƯỚC trên tài khoản đó (đơn thật job #26). Không bấm, KHÔNG tới mốc tiền, không bao giờ tính là đã mua (jobflow._buy_one)
            return False, "thấy chữ «%s» khi chưa bấm «%s» — thông báo của lần mua trước, không bấm, chưa thể trừ tiền" % (s, label), False
        if f:
            return False, "game báo «%s» trước khi bấm «%s» — chưa bấm, chưa thể trừ tiền" % (f, label), False
        if c:
            return False, "hộp «%s» đã hiện TRƯỚC khi bấm «%s» — không bấm" % (c, label), False
        st, why, definite = sheet_state(lines, alts, o)
        if st and prev and _sheet_same(prev, st) and _patch_same(prev_img, img, st["pos"]):
            break
        if definite:                                     # giá lệch / hai dòng giá / hai nút: thấy y vậy ở hai lần nhìn liền nhau → thôi
            if firm == why:
                return False, "%s — không bấm «%s» (chưa thể trừ tiền)" % (why, label), False
            firm = why
        else:
            firm = None
        prev, prev_img = (st, img) if st else (None, None)
        last = why or last
        if time.time() >= end:
            return False, "bảng mua %s không hiện đủ sau %d giây (%s) — chưa bấm «%s», chưa thể trừ tiền" % (
                o["anchor"][0], int(o["wait"]), last or "bảng chưa đứng yên", label), False
        _sleep(o["settle"] if st else 1.0, abort)
    base, first = img, st
    # lời báo: giá + tên gói đọc trên bảng (tên qua _safe_name — không bao giờ dòng giống Apple ID); trước mốc tiền thì lời hỏng chỉ có lý do
    info = "bảng %s%s%s" % (o["anchor"][0], (" · «%s»" % st["name"]) if st["name"] else "", (" · giá «%s»" % st["price"]) if st["price"] else "")
    named = info
    try:
        nav.sheet_info = {"name": st["name"], "price": st["price"]}          # jobflow ghi nhật ký máy
    except Exception:
        pass

    def still(im) -> bool:                               # lúc con trỏ tới nơi: bảng vẫn y nguyên, chưa có hộp mật khẩu / chữ kết quả
        ls = nav.e.text_lines(im) or []
        t = norm_text(" ".join(str(ln.get("text") or "") for ln in ls))
        if has(t, o["confirm"]) or has(t, ok_txt) or has(t, fail_txt):
            return False
        s2, _w, _d = sheet_state(ls, alts, o)
        return bool(s2) and _sheet_same(first, s2)
    # (2) mốc tiền rồi bấm
    _money_mark(nav)
    evidence(nav, tmpl)
    taps, clicks, acted, changed = 0, 0, False, False
    cend, t0 = None, time.time()
    while True:
        ok, why, a = _tap(nav, first["pos"][0], first["pos"][1], verify=still, abort=abort)
        acted = acted or a
        taps += 1                                        # lần THỬ bấm (kể cả lần con trỏ tới nơi thấy bảng đã đổi → không bấm)
        clicks += 1 if a else 0                          # cú bấm ĐÃ gửi xuống máy
        changed = changed or (a and not ok)              # không rõ cú bấm này đã chạy chưa → thôi hẳn bấm lại, chỉ còn chờ hộp mật khẩu
        if not ok and taps == 1:
            return False, "%s: bấm «%s» không được — %s" % (info, label, why), acted
        last_tap = time.time()
        cend = max(cend or 0.0, (last_tap + o["cwait"]) if taps == 1 else 0.0, last_tap + SHEET_TAP_WINDOW)
        if not o["confirm"]:
            return ok, ("" if ok else why), acted
        # (3) chờ hộp mật khẩu; bảng y nguyên quá `retry_after` giây → bấm lại (≤ retry lần). MỘT lần nhìn thấy bảng đã đổi / vắng / vùng ảnh
        # quanh nút khác (kể cả trong `retry_after` giây đầu) là CHỐT luôn «không bấm lại» — bảng hiện lại y hệt sau đó có thể là yêu cầu thanh
        # toán MỚI của game, không phải bảng cũ.
        while True:
            park(nav)
            _sleep(1.0, abort)
            img, lines, txt = look()
            c, s, f = has(txt, o["confirm"]), has(txt, ok_txt), has(txt, fail_txt)
            if s:
                # chữ «nạp thành công» mà CHƯA thấy hộp mật khẩu: không chắc là của lần mua này (hộp của lần mua trước có thể trượt vào lúc này, còn cú
                # bấm vừa rồi không ăn / hộp mật khẩu hiện chậm — đơn thật 81: 36 giây) → thôi hẳn bấm lại, chờ tiếp hộp mật khẩu cho hết giờ; ghi dấu
                # cho jobflow (nav.sheet_early: chữ có TRƯỚC khi gõ mật khẩu — phải có hộp xác nhận của Apple mới tính là đã mua)
                changed = True
                try:
                    nav.sheet_early = True
                except Exception:
                    pass
            if c:
                return True, "%s: bấm «%s» %d lần → thấy «%s»" % (named, label, clicks, c), acted
            if f:
                return False, "%s: sau khi bấm «%s» thấy chữ kết quả «%s» — không bấm lại" % (info, label, f), acted
            if time.time() >= cend:
                return False, "%s: đã bấm «%s» %d lần, chờ %d giây không thấy «%s» — không bấm thêm" % (
                    info, label, clicks, int(time.time() - t0), o["confirm"][0]), acted
            s2, _w, _d = sheet_state(lines, alts, o)
            if not (s2 and _sheet_same(first, s2) and _patch_same(base, img, first["pos"])):
                changed = True
            if changed or taps > o["retry"] or time.time() - last_tap < o["after"]:
                continue
            break                                        # bảng y nguyên như trước cú bấm đầu ở MỌI lần nhìn từ đó → cú bấm chưa ăn → bấm lại
                                                         # (lúc con trỏ tới nơi còn nhìn mới lần nữa — `still`)


def money_index(plist):
    """Chỉ số bước MỐC TIỀN (`money: true`) của danh sách bước mua, hoặc None (kịch bản không khai — mốc ở bước mua đầu tiên như cũ)."""
    return next((i for i, st in enumerate(plist or []) if isinstance(st, dict) and st.get("money") is True), None)


def sheet_open(lines, st: dict, vars: dict) -> bool:
    """CÓ THỂ đang có bảng mua của bước `st` (có `sheet`) trên các dòng chữ `lines`: thấy chữ bảng («App Store») nguyên dòng HOẶC nút
    («Purchase») nguyên dòng — một trong hai là đủ (không xét giá / hướng chữ) — jobflow dùng để KHÔNG bấm ô gói khi bảng của lần trước còn mở
    (kèm sheet_panel — kiểm bằng hình)."""
    import ocr as _ocr
    anchor = alternatives(subst(str(st.get("sheet") or ""), vars))
    alts = alternatives(subst(str(st.get("text") or ""), vars))
    if not anchor or not alts:
        return False
    whole = lambda ln, al: any(_ocr.whole_line(_flat(ln.get("text")), _flat(a)) for a in al)
    return any(whole(ln, anchor) or whole(ln, alts) for ln in lines or [])


def _exec_step(nav, tmpl: dict, vars: dict, abort=None):
    if abort and abort():
        raise Aborted()
    nav._seen_at = None                               # ảnh «đã thấy đứng yên» chỉ dùng trong chính bước này (xem _remember)
    t = tmpl.get("type")
    if t == "tap":
        xy = _coords(tmpl, "Bấm tại toạ độ")
        evidence(nav, tmpl)
        return _tap(nav, *xy, abort=abort)

    if t in ("tap_text", "wait_text", "assert_text"):
        raw = str(tmpl.get("text") or "")
        alts = alternatives(subst(raw, vars))
        if not alts:
            raise ConfigError("bước dò chữ đang để trống chữ cần tìm")
        label = show(raw, vars)
        card = card_opts(tmpl, vars) if t != "wait_text" else None
        if card is not None:
            # hộp đang che danh sách gói (luật `before_buy` của kịch bản — JobFlow đặt nav.card_blockers): thấy chữ của nó → không chọn ô nào
            card["blockers"] = getattr(nav, "card_blockers", None)
        if uses_var(raw, "package.ocr_text"):
            # bước tìm ô của GÓI trong đơn: nhận diện gói (dòng mốc + chữ phụ + quét hết) JobFlow đặt cho gói đang mua
            ident = getattr(nav, "card_ident", None)
            if card is not None:
                card["ident"] = ident
            elif t == "tap_text" and strict_ident(ident):
                raise ConfigError("gói cần nhận diện thêm (chữ phụ / quét hết danh sách) nhưng bước bấm gói không tìm theo ô "
                                  "(cần «chữ giá» đi kèm hoặc «lướt danh sách») — không mua theo chữ gói đơn thuần")
        # «bấm chữ» thường (_find_wait) tự nhìn hai lần để chắc màn hình đứng yên — không chờ trước; bước có «ô» (_find_card) tự chờ đứng yên
        if t == "tap_text" and is_sheet(tmpl):
            # nút xác nhận của BẢNG MUA hệ thống (App Store): chờ bảng đủ + đứng yên + đúng giá, mốc tiền, bấm, chờ hộp mật khẩu (sheet_tap)
            if card is not None:
                raise ConfigError("bước «Bấm vào chữ» của bảng mua (`sheet`) không dùng chung với «trong cùng ô» / «lướt»")
            return sheet_tap(nav, tmpl, alts, label, vars, abort)
        if (t == "assert_text" and not card) or (card and money(nav)):       # giai đoạn MUA: chờ như cũ
            _sleep(LOOK_SETTLE, abort)
        if card:
            # «Bấm vào chữ A trong ô có chữ B» (vd số coin + giá của MỘT gói): tìm đúng ô, chưa thấy thì lướt danh sách để tìm
            wait = _text_wait(tmpl, "Bấm vào chữ")
            card["label"] = label                       # lời báo chỉ dùng chữ đã che (show): {{username}}… giữ nguyên tên
            pos, why, acted = _find_card(nav, alts, card, wait, abort)
            if not pos:
                return False, why, acted
            if t == "assert_text":
                evidence(nav, tmpl)
                return True, "", acted
            evidence(nav, tmpl)
            ok, why2, acted2 = _tap(nav, pos[0], pos[1], verify=_card_still_there(nav, alts, card, pos), abort=abort)
            return ok, why2, acted or acted2
        if t == "tap_text":
            wait = _text_wait(tmpl, "Bấm vào chữ")
            pic = step_image(tmpl) if tmpl.get("image") else None
            spare = str(tmpl.get("else_key") or "").strip().lower()
            if spare and spare not in KEYS:
                raise ConfigError("bước «Bấm vào chữ»: phím «%s» không hỗ trợ (chỉ: %s)" % (spare, ", ".join(KEYS)))
            # (bước có `else_key`: «không thấy chữ» là lúc nhấn phím thay — không thôi chờ sớm)
            cover = None if spare else getattr(nav, "_banner_watch", None)
            pos = _find_wait(nav, alts, wait, abort, pic, cover)
            if pos == MOVING:
                return False, _not_still(label), False
            if pos == COVERED:
                return False, cover.why(label), False
            if not pos:
                if spare:                                # `else_key`: không thấy nút nào để bấm (chưa bấm gì) → nhấn phím đó thay — không bao giờ cả hai
                    ok, why, acted = _keyed(hid(nav, "key " + spare), abort)
                    return ok, why or "không thấy nút → đã nhấn phím %s" % spare, acted
                return False, _not_seen(label, wait) + (" (cả bằng hình mẫu)" if pic else ""), False
            evidence(nav, tmpl)

            def go(at):
                if pic and nav._found_pic:
                    ok, why, acted = _tap(nav, at[0], at[1], verify=_image_still_there(nav, pic[0], pic[1], at), abort=abort)
                    return ok, why or "bấm theo hình mẫu", acted
                return _tap(nav, at[0], at[1], verify=_still_there(nav, alts, at), abort=abort)
            res = go(pos)
            if _moved_on(nav, res[0], res[2], abort):
                again = _find_wait(nav, alts, min(wait, REFIND_WAIT), abort, pic)
                if again and again != MOVING:            # tìm lại không ra → giữ nguyên lời báo của lần đầu
                    res = go(again)
            return res
        if t == "assert_text":
            txt = _screen_text(nav)
            ok = any(text_has(txt, a) for a in alts)
            if ok:
                evidence(nav, tmpl)
            return ok, ("" if ok else "màn hình không có chữ «%s»" % label), False
        timeout = _seconds(tmpl, "timeout", WAIT_TEXT_TIMEOUT, "Chờ thấy chữ")
        end = time.time() + timeout
        # `ai_after`: chờ lâu chưa thấy thì nhờ luật luôn bật / AI xem có gì đang che (xem AiWatch). Được giúp KHÔNG tính là «bước đã đụng
        # vào máy»: bước này chỉ nhìn, làm lại vô hại, và hết giờ thì luật luôn bật vẫn phải được thử — trừ cú bấm theo AI không rõ tới máy chưa.
        watch = AiWatch(nav, tmpl)
        cover = getattr(nav, "_banner_watch", None)       # (chỉ khi bộ chạy đang canh banner cho bước này — xem _exec_watched)
        # `with`: chữ phải CÙNG có trên màn (vd «E-mail address» + «konami.net» = form đăng nhập KONAMI, tiếng gì cũng vậy); `word`: khớp TRỌN TỪ («Password»
        # không khớp «Passwords» — nút của thanh phụ bàn phím iOS lúc một ô nhập đang có con trỏ)
        extra = alternatives(subst(str(tmpl.get("with") or ""), vars))
        seen = _has_word if _truthy(tmpl.get("word")) else text_has
        while True:
            txt = _screen_text(nav)
            if any(seen(txt, a) for a in alts) and (not extra or any(text_has(txt, a) for a in extra)):
                evidence(nav, tmpl)
                return True, "", False
            if time.time() >= end:
                return False, "chờ %ds không thấy chữ «%s»" % (int(timeout), label), False
            if cover is not None and cover.active() and cover.covered(nav.e.screenshot()):       # banner nằm yên che màn hình: thôi chờ, để bộ chạy đóng nó rồi làm lại bước
                return False, cover.why(label), False
            if watch.due():
                if watch.rules_first(abort):              # hộp thoại ĐÃ BIẾT (luật luôn bật) thì luật làm — không tốn tiền AI
                    end = max(end, time.time() + AI_WATCH_GRACE)
                    continue
                if not watch.can_ask():                   # máy chưa cấu hình AI / đã hỏi đủ lần: lát nữa cho luật thử lại
                    watch.later()
                else:
                    kind, note = watch.ask("đã chờ %d giây chưa thấy chữ «%s»" % (int(time.time() - watch.t0), label))
                    if kind == "unsure":                  # cú bấm theo AI không rõ đã tới máy chưa → dừng bước, không chờ / bấm tiếp
                        return False, "chưa thấy chữ «%s» (AI: %s)" % (label, note), True
                    if kind:
                        end = max(end, time.time() + AI_WATCH_GRACE)
                        continue
            _sleep(1.0, abort)

    if t == "tap_image":
        # «Bấm vào VÙNG ẢNH»: tìm đúng hình đã cắt từ ảnh màn hình (nút không có chữ, biểu tượng…) rồi bấm vào GIỮA hình — thay cho bấm
        # theo toạ độ cố định (toạ độ thì bấm bừa cả khi nút chưa hiện / màn hình khác). `timeout`: hình chưa hiện thì nhìn lại tới hết
        # ngần ấy giây; `min`: độ giống tối thiểu (mặc định 0,9); `x,y,w,h`: chỗ hình được cắt ra — có nhiều chỗ giống thì lấy chỗ gần đó nhất.
        pic, need, near = step_image(tmpl)
        wait = _text_wait(tmpl, "Bấm vào vùng ảnh")
        park(nav)               # con trỏ còn nằm trên chính hình cần tìm (vd vừa bấm nút đó ở bước trước) thì điểm giống tụt dưới ngưỡng
        _sleep(LOOK_SETTLE, abort)
        pos, best = _find_image_wait(nav, pic, need, near, wait, abort)
        if not pos and best >= IMAGE_TOO_MANY:
            return False, "có quá nhiều chỗ giống hệt vùng ảnh cần bấm trên màn hình — khoanh vùng đặc trưng hơn (kèm chữ / biểu tượng riêng của nút)", False
        if not pos:
            return False, "%s vùng ảnh cần bấm trên màn hình (chỗ giống nhất %d%%, cần %d%%)" % (
                ("chờ %gs không thấy" % wait) if wait else "không thấy", int(best * 100), int(round(need * 100))), False
        evidence(nav, tmpl)
        res = _tap(nav, pos[0], pos[1], verify=_image_still_there(nav, pic, need, pos), abort=abort)
        if _moved_on(nav, res[0], res[2], abort):
            again, _ = _find_image_wait(nav, pic, need, near, min(wait, REFIND_WAIT), abort)
            if again:
                res = _tap(nav, again[0], again[1], verify=_image_still_there(nav, pic, need, again), abort=abort)
        return res

    if t == "tap_if":
        # «NẾU thấy chữ A THÌ bấm chữ B» (hoặc nhấn một PHÍM) — cho thứ LÚC CÓ LÚC KHÔNG ngay sau một bước (hộp thoại Game Center, hỏi
        # lưu mật khẩu, thông báo, quảng cáo…). Một bước có thể mang NHIỀU trường hợp (`cases`); mỗi lần nhìn, trường hợp nào thấy trước
        # thì xử lý trước.
        #   • chờ tối đa `timeout` giây xem có trường hợp nào hiện ra không; KHÔNG thấy gì → bước XONG, không làm gì;
        #   • thấy → bấm chữ (hoặc nhấn phím) của trường hợp đó rồi NHÌN LẠI: còn thấy thì làm lại (cú bấm lên hộp thoại hệ thống có lúc
        #     không «ăn» — đo trên iPhone 8), hết thì xong. Bước nhiều trường hợp còn chờ thêm `timeout` giây xem hộp thoại KHÁC có hiện
        #     nối theo không; bước một trường hợp thì xong ngay khi hộp thoại đã đóng;
        #   • làm IF_REPEAT lần mà vẫn thấy, hoặc hết thời gian chờ mà thấy chữ nhưng không có chữ cần bấm → bước HỎNG (màn hình đang bị
        #     chắn — đi tiếp là bấm nhầm). Vì thế đừng dùng bước này cho thứ bấm xong VẪN CÒN trên màn hình (thẻ, nút bật / tắt): dùng
        #     «bấm vào chữ».
        cases = if_cases(tmpl, vars)
        # `until`: chữ chỉ hiện khi KHÔNG còn hộp thoại nào che (vd tab «Shop» của màn chính) → thấy nó mà không thấy trường hợp nào thì XONG
        # ngay, không chờ hết `timeout`. Nhờ vậy chờ được lâu (hộp thoại hiện muộn sau khi game tải) mà không tốn thời gian khi đã sạch.
        until = alternatives(subst(str(tmpl.get("until") or ""), vars))
        try:
            timeout = max(0.0, min(float(tmpl.get("timeout") or 0), IF_TIMEOUT_MAX if not money(nav) else IF_TIMEOUT_BUY))
        except (TypeError, ValueError):
            raise ConfigError("bước «Nếu thấy chữ … thì bấm»: thời gian chờ phải là số giây")
        done, hits, acted_any = [], [0] * len(cases), False
        # Chỗ chữ của từng trường hợp lúc được xử lý (where), đã từng mất đi sau đó chưa (gone), đã cho thêm thời gian chờ nút hiện chưa
        # (regrace) — để phân biệt «chữ còn ở CHỖ KHÁC sau khi hộp thoại đóng» với «hộp thoại HIỆN LẠI mà nút chưa kịp hiện».
        where, gone, regrace = [None] * len(cases), [False] * len(cases), [False] * len(cases)
        # `repeat`: bấm lại tối đa bao nhiêu lần khi bấm rồi mà hộp thoại vẫn còn (mặc định IF_REPEAT). Bước MỘT trường hợp: `timeout` chỉ là giờ chờ hộp
        # HIỆN RA, không cắt vòng bấm lại (còn thấy hộp + nút thì bấm tiếp tới đủ số lần; hộp đi là xong ngay)
        try:
            repeat = max(1, min(int(tmpl.get("repeat") or IF_REPEAT), IF_REPEAT_MAX if not money(nav) else IF_REPEAT_BUY))
        except (TypeError, ValueError):
            raise ConfigError("bước «Nếu thấy chữ … thì bấm»: số lần bấm lại phải là số")
        # số lần bấm tối đa của TỪNG trường hợp (case_repeat): `repeat` riêng của trường hợp, không thì của bước; giai đoạn mua chỉ hộp báo mua XONG
        # được bấm lại nhiều — bấm lặp «Buy» của tờ xác nhận còn mở lúc đang xử lý = có thể mua hai lần
        limits = [case_repeat(nav, c, repeat) for c in cases]
        tapped_at = [None] * len(cases)               # lúc bấm gần nhất của từng trường hợp (`repeat_gap`)
        if getattr(nav, "buying", False):
            repeat = min(repeat, IF_REPEAT)
        max_done = max(IF_MAX_TAPS, repeat) + sum(max(0, n - repeat) for n in limits)
        moving = 0                                    # số lần thấy nút mà nó chưa đứng yên (xem IF_MOVING_MAX)
        last_at = None                                # chỗ của cú bấm gần nhất (để lưu bằng chứng khi bấm rồi mà hộp thoại không đóng)
        flips = 0                                     # số lần «thấy lại rồi lại không thấy» (chữ nhấp nháy / đọc lúc được lúc không)
        errs = 0                                      # giai đoạn mua: số lần nhìn liền nhau thấy hộp lỗi mua của game (_buy_error)
        cleared_pointer = False                       # đã cất con trỏ ra góc vì thấy hộp thoại mà chưa đọc ra chữ nút (xem dưới)
        scrolled = [False] * len(cases)               # trường hợp có `scroll` đã lướt trong hộp tìm nút chưa (mỗi trường hợp một lần)
        # `image` (+ `min`, `x,y,w,h` — như bước «bấm vào vùng ảnh»): cách nhận THỨ HAI cho cùng một thứ khi bộ đọc chữ không đọc được chữ của nó (dòng
        # «KONAMI ID khác» của trang KONAMI tiếng Nhật). Chữ của trường hợp luôn được xét trước; mỗi lần nhìn chỉ thêm một phép so ảnh.
        pic = step_image(tmpl) if tmpl.get("image") else None
        pic_hits = 0
        pic_refound, refound = False, [False] * len(cases)      # đã tìm lại đích MỘT lần sau khi màn hình đổi giữa đường chưa (_moved_on)
        # Con trỏ không tới đích, chỉ tính ngoài giai đoạn mua: số lượt hụt LIÊN TIẾP ở cùng một trường hợp (`missed` — IF_MISS_MAX) / số cú bấm thật + số lượt hụt của từng trường hợp (cho
        # lời báo) / vừa bấm hoặc vừa hụt xong — không thấy hộp ở MỘT lần nhìn thì phải nhìn thêm lần nữa rồi mới kết luận hộp đã đóng
        misses, missed, sent, lost, look_twice = 0, None, [0] * len(cases), [0] * len(cases), False
        confirm = False                               # lần nhìn này là lần nhìn THÊM sau cú bấm thật, lần trước đã thấy hộp đóng
        unsure = [""] * len(cases)                    # giai đoạn MUA: lệnh bấm / phím của trường hợp này KHÔNG RÕ đã chạy chưa (lời của nó) → không gửi lần nào nữa
        lost_word = "lượt con trỏ không tới đích"      # (có lượt hụt vì phím / lệnh bấm bị từ chối thì lời báo nói chung là «không bấm được»)

        def case_at(c, img):
            return next((p for p in (nav.e.find_text(a, img) for a in c["alts"]) if p), None)

        def tap_pos(c, img):
            # chữ cần bấm của trường hợp: `exact` → DÒNG đúng bằng chữ đó (_button_at — «Show» không khớp «Don't Show»); không thì như cũ
            if c["exact"]:
                return _button_at(nav.e.text_lines(img) or [], c["tap_alts"])
            return next((p for p in (nav.e.find_text(a, img) for a in c["tap_alts"]) if p), None)

        # ---- «bấm bằng phím» (máy bật cờ `key_dialogs`, xem key_dialogs_on) — thay cho một cú BẤM LẠI mà hộp thoại không nhận ----
        pressed, tabs, key_off = [0] * len(cases), [0] * len(cases), [""] * len(cases)      # số lần nhấn phím cách / ctrl tab / lời báo «không dùng được ở bước này»
        parked = [""] * len(cases)                    # lời cảnh báo «khung còn đỗ ở nút AssistiveTouch»
        streak = [0] * len(cases)                     # số phím cách LIỀN NHAU mà từ đó tới giờ chưa lần nào thấy hộp đóng (thấy đóng → về 0, xem key_shut)
        unpark_due = [False] * len(cases)             # giai đoạn mua: phím cách đã đóng hộp, khung ở nút AssistiveTouch mà CHƯA gửi ctrl tab nào vì màn mong đợi chưa hiện → vòng nhìn chính xét tiếp

        def key_case(k) -> bool:
            """Trường hợp `k` có được dùng phím không. Giai đoạn MUA: chỉ hộp báo mua XONG — đúng phép phân loại đang cho nó bấm lại nhiều lần (case_repeat:
            success_anchor), trừ hộp của GAME; khi con trỏ đã bấm THẬT ít nhất một cú, nút đọc được chữ (không bấm theo toạ độ) và MỌI cách viết của chữ nút đều
            là chữ đóng hộp (danh sách cho phép KEY_CLOSE — kịch bản khai nút nào khác, vd «Confirm» / «Subscribe», thì chỉ bấm con trỏ như cũ).
            Mọi hộp khác ở giai đoạn mua («Confirmation» → «Buy», «Require password…», hộp game): không một lệnh phím nào, kể cả ctrl tab."""
            c = cases[k]
            return not money(nav) or (success_anchor(c["text"]) and not any(KEY_GAME_OK in norm_text(a) for a in c["alts"]) and not c["at"] and sent[k] > 0
                                      and all(norm_text(a) in KEY_CLOSE for a in c["tap_alts"]))

        def key_safe(im) -> bool:
            """Giai đoạn MUA: trên ảnh `im` không có hộp nào KHÁC đang bấm được (chữ + nút của một trường hợp không phải hộp mua xong) — có thì không gửi phím nào."""
            if not money(nav):
                return True
            seen = norm_text(nav.e.read_text(im))
            return not any(any(text_has(seen, a) for a in c["alts"]) and (c["key"] or c["at"] or tap_pos(c, im)) for c in cases if not success_anchor(c["text"]))

        def key_home(im, seen=None) -> bool:
            """Giai đoạn MUA: ảnh `im` có đúng là màn mong đợi SAU khi hộp mua xong đóng không — thấy chữ `until` của bước và không có chữ của trường hợp nào đã
            khai. Màn không nhận ra được (hộp đọc hụt chữ nút, bảng mua App Store, hộp «Sign In»…, hoặc bước không có `until`) → không: ctrl tab ở đó có thể đưa
            khung tới «Buy» / «Purchase». `seen` = chữ đã đọc của chính ảnh đó (khỏi đọc lại)."""
            if not money(nav):
                return True
            seen = norm_text(nav.e.read_text(im)) if seen is None else seen
            return any(text_has(seen, u) for u in until) and not any(text_has(seen, a) for c in cases for a in c["alts"])

        def key_same_box(c, a, b, ring) -> bool:
            """Giai đoạn MUA: cả phần hộp từ chữ nhận ra nó tới nút ở ảnh `b` còn y như ảnh `a` — hộp KHÁC có thể hiện thay chỗ với nút «OK» ở đúng chỗ cũ."""
            p = case_at(c, a)
            if not p:
                return False
            x0, y0, x1, y1 = max(0, min(p[0] - PATCH_R, ring[0])), max(0, min(p[1] - PATCH_R, ring[1])), max(p[0] + PATCH_R, ring[2]), max(p[1] + PATCH_R, ring[3])
            return _patch_same(a[y0:y1, x0:x1], b[y0:y1, x0:x1], ((x1 - x0) // 2, (y1 - y0) // 2), r=max(x1 - x0, y1 - y0))

        def key_look(c, k):
            """Một lần nhìn của lượt phím: (hộp còn không, ảnh, khung chọn, chỗ nút — None: chữ hộp còn ở chỗ cũ mà không đọc ra nút)."""
            im = nav.e.screenshot()
            if not any(text_has(norm_text(nav.e.read_text(im)), a) for a in c["alts"]):
                return False, im, [], None
            at = c["at"] or tap_pos(c, im)
            if not at:                                # chữ còn mà ở CHỖ KHÁC, không có nút: chữ của trang vừa mở, hộp đã đóng (cùng cách xét với vòng nhìn chính)
                p = case_at(c, im)
                if p and where[k] and not same_place(p, where[k], im):
                    return False, im, [], None
            return True, im, keyfocus.rings(im), at

        def key_frame(frames, at, shape):
            """Khung chứa `at`, xét riêng hình học. Khung đang ở nút AssistiveTouch thì không bao giờ là khung của nút cần bấm, kể cả khi nút đó nằm ĐÈ lên chỗ bấm
            (phím cách ở đó mở menu của nó)."""
            return None if any(keyfocus.on_assistive(r, shape) for r in frames) else keyfocus.pick(frames, at, shape)

        def key_same(a, b, at, ring) -> bool:
            """Vùng quanh nút và phần bên trong khung ở ảnh `b` còn y như ảnh `a` (ảnh đã đọc chữ) không — khung có thể còn nguyên chỗ mà hộp dưới nó đã khác."""
            x0, y0, x1, y1 = ring[0] + KEY_RING_IN, ring[1] + KEY_RING_IN, ring[2] - KEY_RING_IN, ring[3] - KEY_RING_IN
            return _patch_same(a, b, at) and _patch_same(a[y0:y1, x0:x1], b[y0:y1, x0:x1], ((x1 - x0) // 2, (y1 - y0) // 2), r=max(x1 - x0, y1 - y0))

        def key_on_button(c, im, frames, at):
            """Khung chọn đang nằm trên ĐÚNG nút ở `at`, hoặc None. Trong khung chỉ được có MỘT dòng chữ và cả dòng đúng là chữ của nút; nút bấm theo toạ độ (không đọc
            được chữ): không được có dòng nào. Còn chữ khác = khung của cả hộp / của nhiều nút. (Các dòng này là của chính lượt đọc chữ vừa rồi — ocr nhớ theo ảnh.)"""
            ring = key_frame(frames, at, im.shape) if at else None
            if not ring:
                return None
            inside = [ln for ln in nav.e.text_lines(im) or [] if ring[0] <= ln["x"] <= ring[2] and ring[1] <= ln["y"] <= ring[3]]
            if c["at"]:
                return None if inside else ring
            return ring if len(inside) == 1 and _button_at(inside, c["tap_alts"]) else None

        def key_stuck(im) -> bool:
            """Ảnh `im` có khung chọn đang ở nút AssistiveTouch không."""
            return any(keyfocus.on_assistive(r, im.shape) for r in keyfocus.rings(im))

        def key_unpark(k, im, go=True, seen=None) -> bool:
            """Không để khung đỗ trên nút AssistiveTouch: ở đó mọi phím gõ chữ của các bước sau đều mất (đo thật 2026-12-31). Ctrl tab thêm (tối đa KEY_PARK_STEPS,
            nhìn lại sau mỗi lần) tới khi khung rời nút đó; `go` = False: board vừa không nhận lệnh → không gửi thêm, chỉ ghi lời cảnh báo. Trả True nếu đã
            gửi — màn đã khác `im`. Giai đoạn MUA: trước MỖI lần còn phải nhận ra đúng màn mong đợi (key_home), không thì chỉ ghi lời cảnh báo. Người vận hành bấm
            Dừng giữa chừng (_sleep ném Aborted) thì dừng luôn, khung nằm đâu để đó: đã bấm Dừng là không gửi thêm phím nào; khung tự ẩn sau 15 giây và lượt phím kế tiếp luôn nhìn lại từ đầu."""
            nonlocal acted_any
            moved = False
            for _ in range(KEY_PARK_STEPS):
                if not go or not key_stuck(im) or not key_home(im, seen):
                    break
                moved = True
                go, _, acted = hid(nav, "combo ctrl tab")
                tabs[k] += acted
                acted_any = acted_any or acted
                _sleep(KEY_FOCUS_WAIT, abort)
                im, seen = nav.e.screenshot(), None
            parked[k] = KEY_PARKED if key_stuck(im) else ""
            return moved

        def key_shut(k, im) -> bool:
            """Ảnh `im` cho thấy hộp của trường hợp `k` đã đóng, sau (các) phím vừa gửi: đếm phím cách lại từ 0 (hộp hiện lại thì lại được dùng phím), và không để
            khung đỗ ở nút AssistiveTouch (iOS tự chuyển khung đi khi hộp mất). Trả True nếu đã gửi ctrl tab — màn đã khác `im`, bên gọi phải nhìn lại.
            Giai đoạn MUA: chỉ làm sau một phím cách chắc chắn đã chạy; không rõ, hoặc hộp đóng khi chưa có phím cách nào → không gửi gì, chỉ ghi lời cảnh báo.
            Màn mong đợi chưa hiện ở ảnh này (chữ `until` tới trễ) → để vòng nhìn chính xét tiếp (unpark_due): mỗi lần hộp đóng chỉ một đợt."""
            go = not money(nav) or (streak[k] > 0 and not unsure[k])
            streak[k] = 0
            was = key_unpark(k, im, go)
            unpark_due[k] = bool(money(nav) and go and not was)
            if parked[k]:
                rule_note(nav, "hộp «%s» đã đóng%s" % (cases[k]["label"], parked[k]))
            return was

        def key_press(k, pos):
            """Một lượt «bấm bằng phím» cho trường hợp `k`: chuyển khung chọn của iOS Full Keyboard Access bằng ctrl tab tới khi NHÌN THẤY nó trên đúng nút rồi nhấn
            phím cách MỘT lần. Trả (kết quả, chỗ nút mới nhất): kết quả = (ok, lý do, acted) của phím cách như hid(); "closed" = hộp không còn ở lần nhìn vừa rồi
            (không nhấn gì); None = không dùng được, bên gọi bấm con trỏ. Phím cách không bao giờ gửi «mù»: chữ hộp + nút + khung chứa nút phải cùng có trên
            MỘT ảnh, và ảnh chụp ngay trước khi nhấn còn y như vậy (đọc chữ mất vài giây). KEY_PRESS_MAX lần liền mà hộp không đóng → thôi hẳn tới hết bước."""
            nonlocal acted_any
            c, sent_all, first = cases[k], True, tabs[k]
            if streak[k] >= KEY_PRESS_MAX:            # khung vẽ đúng ở nút mà phím không ăn (iOS treo, đo thật 2026-12-31): đừng để nó ăn hết lượt bấm của bước
                key_off[k] = "; đã nhấn phím cách %d lần không đóng → quay về con trỏ" % streak[k]
                rule_note(nav, "thấy «%s»%s" % (c["label"], key_note(k)))
                return None, pos
            for i in range(KEY_FOCUS_STEPS + 1):      # (lần nhìn cuối là để xem cú ctrl tab cuối đưa khung tới đâu)
                here, im, frames, at = key_look(c, k)
                if not here:
                    if tabs[k] > first or streak[k]:  # đã chuyển khung ở lượt này / đã nhấn phím cách trước đó (chưa gửi phím nào thì không đụng gì)
                        key_shut(k, im)
                    return "closed", pos
                if not key_safe(im):
                    break
                pos = at or pos
                ring = key_on_button(c, im, frames, at)
                if ring:
                    now = nav.e.screenshot()          # (chỉ so hình — không đọc chữ lại, để ảnh này sát lúc nhấn)
                    still = key_frame(keyfocus.rings(now), at, now.shape)
                    if not still or max(abs(a - b) for a, b in zip(still, ring)) > 4 or not key_same(im, now, at, ring) \
                            or (money(nav) and not key_same_box(c, im, now, ring)):
                        im = now
                        continue                     # màn vừa đổi: nhìn lại từ đầu, chưa nhấn gì
                    ok, why, acted = _keyed(hid(nav, "key space", tries=1), abort)
                    if not acted:                     # board từ chối: chắc chắn chưa nhấn
                        break
                    pressed[k] += 1                   # (cả khi không rõ đã chạy chưa)
                    streak[k] += 1
                    return (ok, why if ok else "%s — lúc nhấn phím cách vào nút %s (%d lần ctrl tab)" % (why, key_name(c), tabs[k]), acted), pos
                if i == KEY_FOCUS_STEPS:
                    break
                ok, _, acted = hid(nav, "combo ctrl tab")
                tabs[k] += acted
                acted_any = acted_any or acted
                if not ok:                            # không gửi được, hoặc không rõ đã chạy chưa (khung có thể nhảy lúc khác → không nhấn phím cách nữa)
                    sent_all = acted and not money(nav)      # (giai đoạn mua: không rõ thì không gửi thêm phím nào)
                    if acted:                         # lệnh có thể đã chạy: khung nay ở đâu phải nhìn lại mới biết
                        _sleep(KEY_FOCUS_WAIT, abort)
                        im = nav.e.screenshot()
                    break
                _sleep(KEY_FOCUS_WAIT, abort)
            key_unpark(k, im, sent_all)
            key_off[k] = "; bấm bằng phím không dùng được (%d lần ctrl tab)" % tabs[k]
            rule_note(nav, "thấy «%s»%s → bấm bằng con trỏ" % (c["label"], key_note(k)))
            return None, pos

        def key_name(c) -> str:
            return "tại (%d, %d)" % c["at"] if c["at"] else "«%s»" % c["tap_label"]

        def key_note(k) -> str:
            """Đuôi lời báo: đường phím không dùng được, hoặc đã ctrl tab mà hộp đóng trước khi nhấn phím cách; không có gì → rỗng (luôn vậy ở máy tắt cờ)."""
            return (key_off[k] or ("; đã %d lần ctrl tab, chưa nhấn phím cách" % tabs[k] if tabs[k] and not pressed[k] else "")) + parked[k]

        def key_said(k, n) -> str:
            """Lời báo cho trường hợp đã có lượt bấm bằng phím: `n` = tổng số lần bấm (con trỏ + phím)."""
            c, rest = cases[k], n - pressed[k]
            return (("%s %d lần, " % (c["act"], rest)) if rest > 0 else "") + "nhấn phím cách vào nút %s %d lần (%d lần ctrl tab)" % (key_name(c), pressed[k], tabs[k])

        def tap_still(c, pos):
            still = _still_there(nav, c["tap_alts"], pos)
            if c["exact"]:
                def still(im):
                    p2 = _button_at(nav.e.text_lines(im) or [], c["tap_alts"])
                    return bool(p2) and abs(p2[0] - pos[0]) <= 45 and abs(p2[1] - pos[1]) <= 45
            if not money(nav):
                return still
            # Giai đoạn mua: lúc con trỏ tới nơi, chữ của CHÍNH hộp đó cũng phải còn trên màn — không chỉ nút: hộp Apple «You're all set» vừa đóng thì
            # game hiện «Purchase Successful» cũng có nút «OK» gần chỗ đó; bấm nhầm là đóng mất kết quả mua trước khi đọc → đối soát oan
            def both(im):
                if not still(im):
                    return False
                txt = norm_text(nav.e.read_text(im))
                return any(text_has(txt, a) for a in c["alts"])
            return both

        def same_place(p, q, img):
            tol = max(40.0, 0.05 * max(img.shape[:2])) if hasattr(img, "shape") else 40.0
            return abs(p[0] - q[0]) <= tol and abs(p[1] - q[1]) <= tol
        end = time.time() + timeout
        until_since = None                            # lúc bắt đầu thấy chữ «until» liên tục (màn hình sạch phải giữ đủ UNTIL_STABLE giây)
        # `ai_after` (chỉ khi bước có `until`): chờ lâu mà chưa thấy chữ «until» lẫn trường hợp nào đã khai → nhờ AI xem có hộp thoại LẠ nào
        # đang che để đóng (xem AiWatch). Hộp thoại đã khai thì bước tự bấm như thường, không hỏi AI.
        watch = AiWatch(nav, tmpl) if until else None
        # Banner che màn trong lúc canh «until» (chỉ chặng bật close_banners, không ở giai đoạn mua — chủ dự án chốt 2026-12-30 «đóng tới khi thấy Shop»):
        # nút đóng nằm yên đủ BANNER_SOON giây mà không trường hợp nào bấm được → đóng ngay rồi canh tiếp (shut_banner), không ngồi chờ hết giờ. Lớp canh
        # RIÊNG của bước này, không phải nav._banner_watch: bước không dừng sớm vì nó.
        cover = BannerWatch(nav) if until else None
        shuts, shut_said = 0, ""                      # số banner đã tự đóng ở bước này / lời báo «không đóng được» gần nhất (không ghi lặp)

        def shut_banner():
            """Đóng một banner bằng close_banner (mọi chốt dừng, sổ đếm của nó giữ nguyên) rồi canh tiếp. True = đã làm được gì đó, phải nhìn lại từ đầu.
            KHÔNG tính vào `acted_any` / `done` (như các bước khác: nav.banner_taps giữ sổ; trần max_done là của trường hợp đã khai)."""
            nonlocal cover, shuts, shut_said, end, until_since, moving, cleared_pointer
            t0, taps = time.time(), getattr(nav, "banner_taps", 0) or 0
            did, note = close_banner(nav, abort)
            if did or note != shut_said:
                rule_note(nav, note and note + (" — canh tiếp" if did else ""))
            shut_said = "" if did else note
            cover = BannerWatch(nav) if until else None
            if did:
                shuts += (getattr(nav, "banner_taps", 0) or 0) > taps
                until_since, moving, cleared_pointer = None, 0, False
                if watch is not None:
                    watch.restart()
                park(nav)                             # con trỏ đang đứng ngay chỗ nút X — che mất nút X của banner kế
                _sleep(IF_AFTER_TAP, abort)
                end = time.time() + (timeout if until or len(cases) > 1 else 0)
            elif not nav.banner_stop:
                end += time.time() - t0               # nhìn mà chưa bấm (banner tự đi / chưa đứng yên): không ăn vào giờ chờ của bước
            return did

        def own_close(c, img) -> bool:
            """Trường hợp `c` có phải chỉ là «đóng banner» khai bằng tay không: chỗ bấm của nó CHÍNH LÀ nút X nhận được trên màn, hoặc chữ nó bấm là nút
            đóng BANNER_TEXTS («Continue») đang hiện. Chỉ các trường hợp này được bấm quá trần (qua shut_banner); OK / Consent / Download… thì không."""
            if c["key"] or not getattr(nav, "close_banners", False) or money(nav):
                return False
            try:
                hit = _banner_button(nav, img)
            except Aborted:
                raise
            except Exception:
                return False
            if hit is None:
                return False
            if c["at"]:
                return hit[1] and all(abs(a - b) <= CASE_X_NEAR for a, b in zip(hit[0], c["at"]))
            return all(norm_text(a) in [norm_text(b) for b in BANNER_TEXTS] for a in c["tap_alts"])
        if not money(nav):
            # Con trỏ của bước TRƯỚC có thể đang che đúng dòng chữ / hình cần nhận → «không thấy» → bỏ qua oan. Cất nó trước lần nhìn đầu (như «bấm vào vùng
            # ảnh»); cú bấm nào cũng tự ghim con trỏ về góc trước khi đi (nav._tap_at → anchor) nên đường đi không dài thêm. Giai đoạn mua: như cũ.
            park(nav)
        _sleep(LOOK_SETTLE, abort)
        while True:
            if flips > IF_FLIPS_MAX:                  # chốt dừng: không kết luận được hộp thoại đã đóng hay chưa thì DỪNG, không nhìn mãi
                return False, "hộp thoại lúc thấy lúc không sau %d lần nhìn lại — không xác định được đã đóng hay chưa" % flips, acted_any
            img = nav.e.screenshot()
            txt = norm_text(nav.e.read_text(img))
            # Trường hợp «bấm chữ» chỉ «xảy ra» khi thấy CẢ chữ của nó LẪN chữ cần bấm. Thấy chữ mà chưa thấy nút (hộp thoại đang trượt
            # vào, hoặc đây là một màn hình khác cũng có chữ đó — vd «Tính năng mới trong Game Center» chỉ có nút «Tiếp tục») thì xét
            # trường hợp kế; không trường hợp nào đủ thì NHÌN LẠI tới hết thời gian chờ rồi mới báo hỏng. Trường hợp «nhấn phím»: thấy chữ là đủ.
            k, pos, blocked, scroll_hit = None, None, None, False
            aside = []                                # trường hợp mà chữ chỉ còn ở CHỖ KHÁC: hộp của nó đã đóng
            for i, c in enumerate(cases):
                if not any(text_has(txt, a) for a in c["alts"]):
                    gone[i] = gone[i] or bool(hits[i])
                    continue
                if c["key"] or c["at"]:
                    k = i
                    break
                pos = tap_pos(c, img)
                if pos and not c["check"]:
                    k = i
                    break
                if (c["scroll"] or c["check"]) and not scrolled[i]:
                    # nút nằm cuối nội dung dài của hộp (vd «Purpose of Data Processing…») / phải tích ô trước khi nút bấm được: lướt TRONG hộp tìm
                    # nút [, tích ô] rồi bấm — một lần mỗi trường hợp (có ô tích thì LUÔN đi đường này: nút còn xám thì bấm cũng không ăn)
                    scrolled[i] = True
                    where[i] = case_at(c, img)                # chỗ chữ của hộp lúc xử lý (nhận ra hộp HIỆN LẠI ở lần nhìn sau)
                    sok, swhy, sacted = scroll_tap(nav, c["alts"], c["tap_alts"], c["scroll"] or "up", c["scroll_max"] if c["scroll"] else 0, abort,
                                                   check_alts=c["check"], retry=c["tap_retry"])
                    acted_any = acted_any or sacted
                    if not sok:
                        return False, "thấy «%s»: %s" % (c["label"], swhy), acted_any
                    hits[i] += 1
                    done.append("%s (thấy «%s», %s)" % (c["act"], c["label"], swhy))
                    scroll_hit = True
                    break
                if confirm:                           # chỉ hỏi «hộp còn NGUYÊN (chữ + nút) không»; chỉ có chữ (vd địa chỉ của trang vừa mở) thì vẫn là đã đóng
                    continue
                if hits[i]:
                    # Đã xử lý rồi mà chữ còn, nút không còn: chữ ở CHỖ KHÁC (vd «konami.net» trên thanh địa chỉ của trang vừa mở) = hộp
                    # thoại đã đóng; chữ ở ĐÚNG CHỖ cũ (không đo được chỗ thì: chữ đã mất rồi hiện lại) = hộp thoại HIỆN LẠI, nút chưa kịp hiện.
                    p = case_at(c, img)
                    if not (same_place(p, where[i], img) if (p and where[i]) else gone[i]):
                        aside.append(i)
                        continue
                    if not regrace[i]:                # cho nút thêm IF_REAPPEAR_WAIT giây để hiện (hộp thoại đang trượt vào)
                        regrace[i] = True
                        end = max(end, time.time() + IF_REAPPEAR_WAIT)
                blocked = blocked or c                # thấy chữ mà không có nút để bấm: màn hình đang bị chắn
            confirm = False
            # Đơn thật 2026-12-29: hộp Apple báo mua xong tự đóng, game hiện hộp LỖI MUA thay chỗ → không trường hợp nào, không `until`: đứng chờ hết giờ cũng vậy. Thấy hai lần
            # nhìn liền nhau thì thôi chờ, jobflow đọc kết quả ngay (chỉ giai đoạn mua, chỉ khi Apple đã báo xong lần mua này — jobflow đặt «err» trong nav.purchase_stops)
            errs = errs + 1 if k is None and not scroll_hit and _buy_error(nav, img, txt) else 0
            if errs >= 2:
                return True, (("đã " + ", ".join(done) + "; ") if done else "") + "game hiện hộp lỗi mua sau khi Apple đã báo xong — thôi chờ", acted_any
            if scroll_hit:                            # đã lướt + bấm nút của hộp (scroll_tap): cho hộp kịp đóng rồi nhìn lại
                if watch is not None:
                    watch.restart()
                until_since = None
                _sleep(IF_AFTER_TAP, abort)
                end = time.time() + (timeout if len(cases) > 1 else 0)
                continue
            # Hộp vừa được nhấn phím cách nay đã đóng (chỉ máy bật cờ mới có `streak`): khung có thể vừa nhảy sang nút AssistiveTouch → đưa nó rời đi rồi nhìn lại
            if any(key_shut(i, img) for i in range(len(cases)) if streak[i] and i != k and (i in aside or not any(text_has(txt, a) for a in cases[i]["alts"]))):
                continue
            if any(unpark_due) and key_stuck(img):
                due = unpark_due.index(True)
                if k is None and not any(unsure) and key_home(img, txt):
                    unpark_due[due] = False
                    key_unpark(due, img, seen=txt)
                    rule_note(nav, "hộp «%s» đã đóng%s" % (cases[due]["label"], parked[due] or " — đã đưa khung chọn rời nút AssistiveTouch"))
                    continue
                if not parked[due]:                   # khung hiện trễ mà chưa phải màn mong đợi: không gửi gì, chỉ ghi lời cảnh báo (một lần cho mỗi lần hộp đóng)
                    parked[due] = KEY_PARKED
                    rule_note(nav, "hộp «%s» đã đóng%s" % (cases[due]["label"], parked[due]))
            if k is None and blocked and not cleared_pointer:
                # Thấy hộp thoại mà chưa đọc ra chữ nút: con trỏ có thể đang ĐÈ lên chữ nút (đo thật: con trỏ có viền màu to ~60px đứng ngay
                # trên «Tiếp tục» của hộp «konami.net» sau bước trước → «thấy hộp mà không thấy chữ Tiếp tục», hỏng 1/4 vòng) → cất con trỏ
                # ra góc một lần rồi nhìn lại.
                park(nav)
                cleared_pointer = True
                _sleep(0.4, abort)
                continue
            if k is None and pic is not None and not blocked and not done:
                p = nav.e.find_image(pic[0], img, pic[1], pic[2])[0]
                if p and pic_hits:                    # đã bấm mà hình còn: trang mới đang tải hay cú bấm không ăn? chờ thêm rồi nhìn lại (như hộp thoại)
                    _sleep(IF_RECHECK, abort)
                    p = nav.e.find_image(pic[0], nav.e.screenshot(), pic[1], pic[2])[0]
                elif p:                               # lần đầu: hình phải ĐỨNG YÊN mới bấm (trang còn đang tải / trượt)
                    _sleep(LOOK_SETTLE, abort)
                    p2 = nav.e.find_image(pic[0], nav.e.screenshot(), pic[1], p)[0]
                    if not (p2 and abs(p2[0] - p[0]) <= FIND_STILL and abs(p2[1] - p[1]) <= FIND_STILL):
                        moving += 1
                        if moving > IF_MOVING_MAX:
                            return False, _not_still("(hình mẫu)"), acted_any
                        continue
                    p = p2
                if p:
                    if pic_hits >= IF_REPEAT:
                        return False, "đã bấm vào hình mẫu %d lần mà vẫn còn thấy hình" % pic_hits, acted_any
                    ok, why, acted = _tap(nav, p[0], p[1], verify=_image_still_there(nav, pic[0], pic[1], p), abort=abort)
                    acted_any = acted_any or acted
                    if not ok:
                        if not pic_refound and _moved_on(nav, ok, acted, abort):
                            # lần này chưa bấm gì: nhìn lại một lần từ đầu; hình không còn thì bước vẫn HỎNG với lý do của lần đầu — trừ khi cú bấm
                            # TRƯỚC đó đã chạy (trang mở chậm, hình mất trong lúc con trỏ đi bấm lại): hình đi là vì cú bấm đó
                            pic_refound = True
                            if pic_hits or nav.e.find_image(pic[0], nav.e.screenshot(), pic[1], pic[2])[0]:
                                continue
                        return False, why, acted_any
                    pic_hits += 1
                    # Con trỏ đang đứng NGAY TRÊN hình: nó che hình (độ giống 0,91 → 0,25) nên nhìn lại lúc này sẽ tưởng hình đã mất dù cú bấm bị bỏ qua
                    # → cất con trỏ ra góc rồi mới nhìn
                    park(nav)
                    _sleep(IF_AFTER_TAP, abort)
                    continue
                if pic_hits:
                    return True, "thấy hình mẫu → đã bấm vào hình%s" % ((" (%d lần)" % pic_hits) if pic_hits > 1 else ""), acted_any
            if k is None:
                # «Sạch» = thấy chữ «until» mà không có trường hợp nào, LIÊN TỤC đủ UNTIL_STABLE giây (đo trên eFootball: tab «Shop» hiện
                # thoáng qua vài giây TRƯỚC khi «Login Bonus» / «Sign Players» trượt vào — kết luận ở lần thấy đầu là quá sớm).
                if until and not blocked and any(text_has(txt, u) for u in until):
                    until_since = until_since or time.time()
                else:
                    until_since = None
                clear = until_since is not None and time.time() - until_since >= UNTIL_STABLE
                if look_twice and not clear and time.time() >= end:
                    confirm, look_twice = look_twice == "tap" and not blocked, False      # một khung hình đọc chữ hụt không phải bằng chứng hộp đã đóng
                    _sleep(1.0, abort)
                    continue
                if clear or time.time() >= end:
                    extra = " (tự đóng %d banner)" % shuts if shuts else ""
                    if any(lost):
                        extra = "; %d %s" % (sum(lost), lost_word) + extra
                    extra += "".join(key_note(i) for i in range(len(cases)))
                    if blocked:
                        return False, "thấy chữ «%s» nhưng không thấy chữ «%s» để bấm" % (blocked["label"], blocked["tap_label"]), acted_any
                    if not done and any(lost):
                        return True, "thấy %s nhưng hộp thoại đã đóng trước khi bấm được cú nào" % " / ".join("«%s»" % c["label"] for c, n in zip(cases, lost) if n) + extra, acted_any
                    if not done:
                        return True, ("thấy «%s» — không có gì phải xử lý" % show(str(tmpl.get("until")), vars)) + extra if clear else \
                            "không thấy %s — bỏ qua" % " / ".join("«%s»" % c["label"] for c in cases) + extra, acted_any
                    if len(cases) == 1 and not any("bấm không ăn" in d for d in done):
                        c, n = cases[0], sent[0] if lost[0] else hits[0]
                        if pressed[0]:
                            return True, "thấy «%s» → đã %s" % (c["label"], key_said(0, n)) + extra, acted_any
                        return True, "thấy «%s» → đã %s%s" % (c["label"], c["act"], (" (%d lần)" % n) if n > 1 else "") + extra, acted_any
                    return True, "đã " + ", ".join(done) + extra, acted_any
                if cover is not None:
                    # (`blocked` cũng tính: banner sự kiện có chữ «… Campaign» mà không có nút «Continue», chỉ có X — chờ thì cũng chỉ tới hết giờ)
                    if until_since is not None:
                        cover = BannerWatch(nav)      # đang thấy chữ «until»: không phải bị che, đếm lại từ đầu
                    elif cover.covered(img):
                        shut_banner()
                        continue
                if watch is not None and until_since is None and not blocked and watch.due():
                    if watch.rules_first(abort):          # hộp thoại ĐÃ BIẾT (luật luôn bật) thì luật làm — không tốn tiền AI
                        acted_any = True
                        end = max(end, time.time() + AI_WATCH_GRACE)
                        continue
                    if not watch.can_ask():               # máy chưa cấu hình AI / đã hỏi đủ lần: lát nữa cho luật thử lại
                        watch.later()
                    else:
                        kind, note = watch.ask("đã chờ %d giây chưa thấy «%s», cũng không thấy hộp thoại nào đã khai" % (
                            int(time.time() - watch.t0), show(str(tmpl.get("until")), vars)))
                        if kind == "unsure":              # cú bấm theo AI không rõ đã tới máy chưa → dừng bước
                            return False, "chưa thấy «%s» (AI: %s)" % (show(str(tmpl.get("until")), vars), note), True
                        if kind:
                            acted_any = True
                            end = max(end, time.time() + AI_WATCH_GRACE)
                            continue
                _sleep(1.0, abort)
                continue
            c = cases[k]
            if not c["key"] and not c["at"]:
                # Nút phải ĐỨNG YÊN mới bấm: nhìn lại sau LOOK_SETTLE, nút còn ở gần chỗ cũ mới lấy (hộp thoại đang trượt / phóng to vào thì
                # vị trí ở lần nhìn đầu là vị trí giữa chừng — như bước «bấm chữ», xem _find_wait).
                _sleep(LOOK_SETTLE, abort)
                img2 = nav.e.screenshot()
                if not getattr(nav, "buying", False) and _patch_same(img, img2, pos):   # vùng quanh nút y hệt → đứng yên, khỏi đọc lại
                    p2 = pos
                else:
                    p2 = tap_pos(c, img2)
                if not (p2 and abs(p2[0] - pos[0]) <= FIND_STILL and abs(p2[1] - pos[1]) <= FIND_STILL):
                    if not p2 and not any(text_has(norm_text(nav.e.read_text(img2)), a) for a in c["alts"]):
                        flips += 1                    # hộp thoại vừa đóng giữa hai lần nhìn → «thấy rồi không thấy», không phải «chưa đứng yên»
                        if streak[k]:
                            key_shut(k, img2)
                        continue
                    moving += 1
                    if moving > IF_MOVING_MAX:
                        return False, _not_still(c["tap_label"]), acted_any
                    continue
                pos, img = p2, img2
                _remember(nav, img, pos)
            if hits[k] and c["repeat_gap"] and hits[k] < limits[k] and tapped_at[k] is not None and time.time() - tapped_at[k] < c["repeat_gap"]:
                # `repeat_gap`: hộp chưa nhận cú bấm (giao dịch còn xử lý) — chưa tới lượt bấm lại: nhìn tiếp (hộp tự đóng thì thôi bấm)
                _sleep(1.0, abort)
                continue
            if hits[k]:
                # Đã xử lý trường hợp này rồi mà vẫn thấy: hộp thoại ĐÓNG CHẬM hay cú bấm không ăn? Chờ thêm rồi nhìn lại một lần nữa —
                # vẫn còn mới làm lại (nhấn phím esc lần hai lúc hộp thoại đã tự đóng sẽ rơi vào màn hình bên dưới).
                _sleep(IF_RECHECK, abort)
                img = nav.e.screenshot()
                if not any(text_has(norm_text(nav.e.read_text(img)), a) for a in c["alts"]):
                    flips += 1
                    if streak[k]:
                        key_shut(k, img)
                    continue                          # đã đóng trong lúc chờ → nhìn lại từ đầu
                if not c["key"] and not c["at"]:
                    pos = tap_pos(c, img)
                    if not pos:
                        flips += 1
                        continue
                _keep_unclosed(nav, c, img, last_at[1:] if last_at and last_at[0] == k else None)
            if not c["at"]:
                where[k] = case_at(c, img)            # nhớ chỗ chữ của hộp thoại lúc xử lý (xem `same_place` ở trên)
            gone[k] = regrace[k] = unpark_due[k] = False
            hits[k] += 1
            if (hits[k] > limits[k] or len(done) >= max_done) and own_close(c, img):
                # Chạm trần mà trường hợp này chỉ là «đóng banner» (vd «Limited Draw» → bấm X): các banner cùng chữ hiện NỐI NHAU trông hệt như «bấm mà
                # không đóng» → giao cho close_banner — nó so HÌNH nên phân biệt được hai chuyện đó, và có chốt dừng riêng
                if shut_banner():
                    hits[k] -= 1
                    continue
                moving += 1
                if not nav.banner_stop and moving <= IF_MOVING_MAX:      # nút chưa đứng yên / banner vừa tự đi: nhìn lại từ đầu
                    hits[k] -= 1
                    continue
            if hits[k] > limits[k] and unsure[k]:
                return False, "%s; nhìn lại vẫn còn thấy «%s» — giai đoạn mua, không bấm lại" % (unsure[k], c["label"]), acted_any
            if hits[k] > limits[k]:
                what = ("%s 1 lần rồi nhấn phím %s %d lần" % (c["act"], c["then_key"], limits[k] - 1)) if c["then_key"] and not c["key"] and limits[k] > 1 \
                    else "%s %d lần" % (c["act"], limits[k])
                if lost[k]:                           # số cú bấm THẬT tách khỏi số lượt con trỏ không tới đích
                    what = "%s %d lần (thêm %d %s)" % ("bấm / nhấn phím" if c["then_key"] else c["act"], sent[k], lost[k], lost_word)
                if pressed[k]:
                    what = key_said(k, sent[k] if lost[k] else limits[k]) + (" (thêm %d %s)" % (lost[k], lost_word) if lost[k] else "")
                what += key_note(k)
                return False, "đã %s mà vẫn còn thấy «%s» (hộp thoại không đóng)" % (what, c["label"]), acted_any
            if len(done) >= max_done:
                return False, "đã xử lý %d hộp thoại liên tiếp mà vẫn còn thấy «%s» — dừng lại (một bước xử lý tối đa %d lần)" % (len(done), c["label"], max_done), acted_any
            until_since = None
            if watch is not None:
                watch.restart()
            if cover is not None:
                cover = BannerWatch(nav)
            use_key = c["key"] or (c["then_key"] if hits[k] > 1 else "")
            if use_key and not c["key"]:
                # «bấm không ăn thì nhấn phím»: nhìn lại NGAY trước khi nhấn — hộp thoại phải còn đó (phím rơi vào màn hình khác, nhất là ở
                # giai đoạn mua, là thao tác lạ); đã đóng thì thôi
                im = nav.e.screenshot()
                if not any(text_has(norm_text(nav.e.read_text(im)), a) for a in c["alts"]):
                    hits[k] -= 1
                    flips += 1
                    continue
            if hits[k] == 1:
                evidence(nav, tmpl, c, img)           # ảnh bằng chứng của trường hợp này (chụp NGAY trước khi xử lý — chỉ lần đầu)
            again = not money(nav) and bool(c["repeat"] or tmpl.get("repeat"))      # được thử tiếp sau lượt con trỏ hụt (xem `retry` dưới)
            linked = (lambda: not board_problem(nav, abort)) if again else None
            # Sắp BẤM LẠI một hộp thoại chưa đóng (máy bật cờ; giai đoạn mua chỉ hộp báo mua XONG — key_case): thử bằng phím trước, thay cho đúng một cú bấm,
            # không cộng thêm lượt. Phím cách không rõ đã chạy chưa thì đi đúng nhánh của cú bấm không rõ ở dưới (giai đoạn mua: không gửi lại gì nữa).
            by_key = None
            if hits[k] > 1 and not use_key and not key_off[k] and key_dialogs_on(nav) and key_case(k):
                before = tabs[k]
                by_key, pos = key_press(k, pos)
                last_at = None                        # bằng chứng của cú bấm con trỏ trước đã lưu ở trên (_keep_unclosed) — lượt phím không có gì để lưu
                if by_key == "closed":
                    hits[k] -= 1
                    flips += 1
                    end = time.time() + (timeout if len(cases) > 1 else 0)
                    continue                          # đã đóng trong lúc chờ → nhìn lại từ đầu
            if by_key:
                ok, why, acted = by_key
            elif use_key:
                ok, why, acted = _keyed(hid(nav, "key " + use_key), abort)
            elif c["at"]:
                # nút không đọc được chữ (vd «OK» xanh nhạt của hộp «Sign Players»): bấm theo toạ độ — nhưng CHỈ khi chữ của hộp thoại còn
                # đang hiện ngay trước cú bấm (không bấm mù vào chỗ đó khi hộp thoại đã đóng)
                ok, why, acted = _tap(nav, c["at"][0], c["at"][1], verify=lambda im, c=c: any(text_has(norm_text(nav.e.read_text(im)), a) for a in c["alts"]), abort=abort, linked=linked)
            else:
                ok, why, acted = _tap(nav, pos[0], pos[1], verify=tap_still(c, pos), abort=abort, linked=linked)
            acted_any = acted_any or acted
            tapped_at[k] = time.time()
            # Con trỏ hụt được thử tiếp khi có khai `repeat`, ở BƯỚC (dạng gọn `text` / `tap`, hoặc bước có `cases`) hay ở trường hợp đều như nhau (đo thật
            # 2026-12-30: 1/84 lượt con trỏ không tới đích, hộp «konami.net» đi tới 20 lượt). `acted` False = chắc chắn lệnh bấm chưa chạy (Hands.click_once: ERR muộn của
            # lệnh khác không tính). Lượt sau luôn nhìn lại, còn thấy hộp mới bấm; không mở ở giai đoạn MUA: ở đó `repeat` của trường hợp theo cách cũ bên dưới, `repeat` của bước không cho thử tiếp.
            retry = again and not ok and not acted
            if acted:
                misses, look_twice = 0, False
                sent[k] += 1
            elif not ok:
                misses, missed = misses + 1 if missed == k else 1, k      # sang hộp khác thì đếm lại: lượt hụt ở hộp trước không nói gì về hộp này
            # Không rõ cú bấm / phím đã chạy chưa, NGOÀI giai đoạn mua, `repeat` khai ở BƯỚC (đơn thật 2027-01-01, hộp «konami.net»): coi như đã gửi — đi tiếp như sau
            # một cú bấm thường: nhìn lại, chỉ làm lần nữa khi còn thấy hộp. Hộp còn đó mà board im / Bluetooth rớt thật thì dừng.
            look_on = again and acted and not ok and not c["repeat"] and hits[k] < limits[k]
            if look_on:
                park(nav)                             # (con trỏ đang đè lên chữ nút)
                _sleep(LOOK_SETTLE, abort)
                if any(text_has(norm_text(nav.e.read_text(nav.e.screenshot())), a) for a in c["alts"]):
                    down = board_problem(nav, abort)
                    if down:
                        return False, "%s — không thử tiếp (%s)" % (down, why), acted_any
                rule_note(nav, "thấy «%s»: %s → nhìn lại" % (c["label"], why))
            if not ok and not look_on:
                if not acted:
                    # Cú bấm KHÔNG thực hiện được (màn hình đổi trước khi con trỏ tới nơi): rất có thể hộp thoại vừa tự đóng trong lúc con trỏ
                    # đang đi → nhìn lại; đã hết thì (lần bấm trước là đủ / hộp thoại tự đi) không tính đây là lỗi. Cả với lần bấm ĐẦU: đo thật
                    # 2026-12-16, eFootball: hộp «To Title Screen» tự đóng sau Data Transfer trong lúc con trỏ đang đi tới nút (nền màn tiêu đề
                    # chuyển động → mất dấu 34 lần nhìn) → bước báo hỏng dù màn hình đã đúng. Hộp thoại còn đó thì vẫn báo hỏng như cũ.
                    # Cất con trỏ trước khi nhìn: cú bấm hỏng để con trỏ đứng ngay cạnh nút — đè lên chữ thì đọc hụt, tưởng hộp thoại đã đóng.
                    moved = not use_key and _moved_on(nav, ok, acted, abort)       # (True: đã cất con trỏ + chờ)
                    if not moved:
                        park(nav)
                        _sleep(LOOK_SETTLE, abort)
                    im = nav.e.screenshot()
                    seen = any(text_has(norm_text(nav.e.read_text(im)), a) for a in c["alts"])
                    if retry:
                        lost[k] += 1
                        last_at = None                # cú bấm trước đó đã lưu bằng chứng rồi (_keep_unclosed); lượt này không có cú bấm nào để lưu
                        if not str(why).startswith("con trỏ"):
                            lost_word = "lượt không bấm được"
                        if not seen:                  # một khung hình đọc chữ hụt không phải bằng chứng hộp đã đóng: nhìn lại rồi mới tin
                            _sleep(1.0, abort)
                            im = nav.e.screenshot()
                            seen = any(text_has(norm_text(nav.e.read_text(im)), a) for a in c["alts"])
                    if not seen:
                        hits[k] -= 1
                        flips += 1
                        end = time.time() + (timeout if len(cases) > 1 else 0)
                        continue
                    if retry:
                        tally = "đã bấm thật %d lần, %d %s" % (sent[k], lost[k], lost_word)
                        down = board_problem(nav, abort)
                        if down:                      # Bluetooth rớt / board im: một lượt đưa con trỏ đứng nhiều phút (đo bằng cổng giả: 3–18) → thôi ngay
                            return False, "%s — không thử tiếp (%s)" % (down, tally), acted_any
                    if moved and not refound[k] and (c["at"] or tap_pos(c, im)) and not (retry and misses >= IF_MISS_MAX):
                        refound[k] = True             # hộp + nút còn đó, chỉ là có thứ khác vừa hiện ra lúc con trỏ đang đi: tìm lại, thử thêm ĐÚNG MỘT lần
                        hits[k] -= 1
                        if retry:
                            end, look_twice = time.time() + (timeout if len(cases) > 1 else 0), True
                        continue
                    if retry:
                        if misses < IF_MISS_MAX and hits[k] < limits[k]:
                            # một lượt con trỏ hụt tính MỘT lần thử; còn thấy hộp thì thử tiếp, hộp đã đóng thì xong như sau một cú bấm thật (xem look_twice)
                            end, look_twice = time.time() + (timeout if len(cases) > 1 else 0), True
                            continue
                        return False, "%s (%s, %d lượt liền)" % (why, tally, misses), acted_any
                if acted and money(nav) and c["repeat"] and hits[k] < limits[k]:
                    # giai đoạn MUA, không rõ cú bấm đã chạy chưa: không bao giờ gửi lại. Chỉ nhìn tiếp ở chỗ trước đây được bấm lại: hộp đóng thì cú bấm đã
                    # ăn, còn đó thì bước hỏng. (Đã hết số lần khai thì hỏng ngay như cũ — bước đi tiếp có thể bấm thêm vào hộp kế.)
                    unsure[k], limits[k], last_at = why, hits[k], None
                    end = time.time() + timeout
                    continue
                if c["repeat"] and hits[k] < limits[k]:
                    # trường hợp được bấm lại nhiều lần (hộp báo mua XONG): một lần đưa con trỏ hỏng / đọc hụt cũng tính MỘT lần thử rồi nhìn lại, không
                    # bỏ cả bước — lần sau vẫn chỉ bấm khi còn thấy hộp
                    end = time.time() + timeout
                    continue
                return False, why, acted_any
            # Cú bấm xong cũng vậy: lần nhìn kế đọc hụt chữ mà coi là «hộp đã đóng» thì bước xong oan khi hộp còn đó. Giai đoạn mua: như cũ
            look_twice = "" if money(nav) else "tap"
            # chỉ cú bấm ĐÃ chạy của chính trường hợp này — chụp lại nhật ký / ảnh của NÓ (lần bấm sau, kể cả hỏng, ghi đè nav.trace)
            last_at = None
            if ok and acted and not use_key and not by_key:
                last_at = (k, c["at"] or pos, list(getattr(nav, "trace", None) or []), dict(getattr(nav, "_seen", None) or {}))
            moving = 0                                # đếm «chưa đứng yên» cho từng hộp thoại, không cộng dồn qua các hộp thoại
            if ok and acted and not use_key and not by_key:      # (không rõ — `look_on`: con trỏ đã được cất ở trên)
                # Bấm xong con trỏ đứng NGAY TRÊN chữ nút. Cú bấm không ăn (hộp thoại còn) thì lần nhìn sau đọc chữ nút hụt vì bị con trỏ che
                # → cho cất con trỏ lại (đo thật: hộp «konami.net», bấm «Continue» không ăn, con trỏ che «ti» → «thấy hộp mà không thấy
                # Continue» tới hết giờ, 2/2 vòng).
                cleared_pointer = False
                if not money(nav):
                    # … và khi chữ nút cũng là chữ NHẬN RA trường hợp («Log In with Another KONAMI ID»): con trỏ che nó thì lần nhìn sau tưởng đã đi dù
                    # cú bấm bị bỏ qua → cất con trỏ NGAY, trước khi nhìn lại (như nhánh hình mẫu). Giai đoạn mua: giữ nguyên cách cũ.
                    park(nav)
            did = "nhấn phím cách vào nút %s (%d lần ctrl tab)" % (key_name(c), tabs[k] - before) if by_key else \
                ("nhấn phím %s (bấm không ăn)" % use_key) if use_key and not c["key"] else c["act"]
            done.append("%s (thấy «%s»%s)" % (did, c["label"], "" if ok else ", không rõ lệnh đã chạy chưa"))
            _sleep(IF_AFTER_TAP, abort)               # cho hộp thoại vừa xử lý kịp đóng / hộp thoại kế kịp hiện
            end = time.time() + (timeout if len(cases) > 1 else 0)      # một trường hợp: chỉ nhìn lại xem hộp thoại đã đóng chưa

    if t == "type":
        text = typable(str(tmpl.get("text") or ""), vars)
        try:
            gap = max(0.0, min(float(tmpl.get("gap") or 0), TYPE_GAP_MAX))
        except (TypeError, ValueError):
            raise ConfigError("bước «Gõ chữ»: quãng nghỉ giữa các ký tự phải là số giây")
        clear = _truthy(tmpl.get("clear"))
        acted = False
        # (giai đoạn MUA: không gửi lại phím nào khi không rõ. Mã xác minh: mỗi số một ô, Cmd+A có thể chỉ chọn ô đang đứng → không làm lại ở đây, jobflow nhìn từng
        # ô rồi điền tiếp — JobFlow._otp_fill. Bước khác thì `gap` không đổi gì: mật khẩu eFootball gõ từng ký tự 0,12 giây vào MỘT ô)
        tries = TYPE_TRIES if clear and not money(nav) and not uses_var(tmpl.get("text"), "otp") else 1
        for attempt in range(tries):
            ok, why, a = _type_once(nav, text, gap, clear, abort)
            acted = acted or a
            if ok or not (a and why.startswith(UNSURE)) or tries == 1:
                return ok, why, acted
            # Board im lặng / trả lời lạ giữa chừng (không rõ đã gõ tới đâu — đo thật: 1/25 vòng): ô CÓ xoá trước nên làm lại cả
            # «xoá + gõ» là an toàn (không thành gõ đôi) — nhưng chỉ SAU KHI board đã trả lời lại: đơn thật 2026-12-30, làm lại ngay lúc board còn
            # im thì hỏng luôn, ô mật khẩu còn 5 ký tự gõ dở. Ô không xoá thì không làm lại được — dừng như trước.
            down = board_back(nav, abort)
            if down:
                return False, "%s — đã chờ %d giây: %s" % (why, BOARD_BACK, down), acted
        return False, "%s — đã xoá và gõ lại, đủ %d lượt; board vẫn trả lời `status`" % (why, tries), acted

    if t == "key":
        name = str(tmpl.get("name") or "").strip().lower()
        if name not in KEYS:
            raise ConfigError("phím «%s» không hỗ trợ (chỉ: %s)" % (name, ", ".join(KEYS)))
        evidence(nav, tmpl)
        return _keyed(hid(nav, "key " + name), abort)

    if t == "combo":
        if not str(tmpl.get("keys") or "").strip():
            raise ConfigError("bước «Tổ hợp phím» đang để trống")
        if key_dialogs_on(nav):
            refuse_fka_combo(combo_keys(tmpl.get("keys")))
        evidence(nav, tmpl)
        return _keyed(hid(nav, "combo " + combo_keys(tmpl.get("keys"))), abort)

    if t == "home":
        r = hid(nav, "combo gui h")
        _sleep(1.2, abort)
        return r

    if t == "launch":           # về home → Spotlight → xoá ô → gõ tên app → Enter
        app = subst(str(tmpl.get("app") or ""), vars).strip()
        if not app:
            raise ConfigError("bước «Mở app» đang để trống tên app")
        fresh = _truthy(tmpl.get("fresh"))
        if not fresh and any(not (32 <= ord(c) <= 126) for c in app):
            raise ConfigError("tên app ở bước «Mở app» chỉ gõ được chữ không dấu (vd «Settings», «eFootball») — «%s» có ký tự không gõ được" % app)
        if fresh:
            # «Tắt hẳn rồi mở MỚI» qua USB (không gõ phím): mở bằng ô tìm kiếm chỉ đưa app ra trước, app đang chạy dở ở màn nào thì
            # vẫn ở màn đó — kịch bản chạy lại sau một lượt dở dang sẽ bắt đầu từ một màn hình bất kỳ. Không làm được thì HỎNG
            # (không lặng lẽ quay về cách mở cũ: người viết kịch bản đã yêu cầu «bắt đầu từ màn đầu»).
            # VỀ MÀN HÌNH CHÍNH TRƯỚC rồi mới tắt hẳn: tắt app ngay lúc nó đang ở trước mặt và giữ BÀN PHÍM (một ô nhập đang được chọn) thì
            # iOS vẫn giao bàn phím ngoài cho tiến trình đã chết — mọi chữ board gõ vào app mở lại sau đó đều MẤT (ô có vạch nhập mà gõ
            # không ra chữ, phím Tab cũng không ăn) tới khi một app khác nhận bàn phím. Đo thật (Cài đặt iPhone 8, ô Tìm kiếm đang chọn):
            # tắt ngay → gõ hỏng; về màn hình chính trước → 2/2 gõ được. Về màn hình chính không đụng gì vào app → không tính «đã làm».
            # Gửi MỘT lần, không chờ nối lại khi Bluetooth rớt (bước mở mới đi qua USB — đừng để nó đứng chờ Bluetooth ~24 s); không về được
            # màn hình chính thì vẫn mở mới như trước (các bước sau sẽ tự báo lỗi Bluetooth).
            try:
                nav.h.send("combo gui h")
            except Exception:
                pass
            _sleep(RELAUNCH_HOME, abort)
            try:
                nav.e.relaunch(app)
            except LookupError as e:                 # không chọn được app theo tên → chắc chắn chưa đụng gì vào máy
                return False, "không tắt hẳn / mở mới được app «%s»: %s" % (app, e), False
            except Exception as e:                   # hết giờ, rút cáp… → app CÓ THỂ đã bị tắt mà chưa mở lại được
                return False, "không tắt hẳn / mở mới được app «%s»: %s" % (app, e), True
            _sleep(FRESH_SETTLE, abort)
            return True, "đã tắt hẳn rồi mở mới", True
        acted = False
        # Quãng nghỉ sau từng phím: Spotlight cần thời gian mở ra và CHỌN xong kết quả đầu trước khi nhận Enter
        # (nhấn Enter sớm thì app không mở — gặp trên máy thật khi lệnh xuống board được gửi nhanh hơn).
        for cmd, pause in (("combo gui h", 1.1), ("combo gui space", 1.7), ("combo cmd a", 0.6),
                           ("key back", 0.8), ("type " + app, 1.7), ("key enter", 3.0)):
            ok, why, a = hid(nav, cmd, wait=(0.8 + 0.08 * len(app)) if cmd.startswith("type ") else 0.5)
            acted = acted or a
            if not ok:
                return False, why, acted
            _sleep(pause, abort)
        return True, "", True

    if t == "wait":
        _sleep(_seconds(tmpl, "seconds", 1.0, "Chờ"), abort)
        return True, "", False

    if t == "swipe":
        if tmpl.get("dir"):
            d = str(tmpl.get("dir")).lower()
            if d not in SWIPE_DIRS:
                raise ConfigError("hướng vuốt «%s» không hỗ trợ (chỉ: left, right, up, down)" % d)
            return gesture(nav, "vuốt %s" % SWIPE_DIRS[d], lambda: nav.flick(d))
        try:
            pts = [int(tmpl[k]) for k in ("x1", "y1", "x2", "y2")]
        except (KeyError, TypeError, ValueError):
            raise ConfigError("bước «Vuốt» thiếu hướng hoặc toạ độ x1,y1 → x2,y2")
        return gesture(nav, "vuốt", lambda: nav.swipe(*pts))

    if t == "hold":
        x, y = _coords(tmpl, "Bấm giữ")
        sec = max(0.2, min(_seconds(tmpl, "seconds", 1.0, "Bấm giữ"), 10.0))
        evidence(nav, tmpl)
        return gesture(nav, "bấm giữ", lambda: nav.hold_at(x, y, sec))

    if t == "hold_text":
        raw = str(tmpl.get("text") or "")
        alts = alternatives(subst(raw, vars))
        if not alts:
            raise ConfigError("bước «Bấm giữ vào chữ» đang để trống chữ cần tìm")
        sec = max(0.2, min(_seconds(tmpl, "seconds", 1.0, "Bấm giữ vào chữ"), 10.0))
        wait = _text_wait(tmpl, "Bấm giữ vào chữ")
        pos = _find_wait(nav, alts, wait, abort)              # tự nhìn hai lần (chắc màn hình đứng yên) — không chờ trước
        if pos == MOVING:
            return False, _not_still(show(raw, vars)), False
        if not pos:
            return False, _not_seen(show(raw, vars), wait), False
        evidence(nav, tmpl)
        return gesture(nav, "bấm giữ", lambda: nav.hold_at(pos[0], pos[1], sec, verify=_still_there(nav, alts, pos)))

    raise ConfigError("loại bước lạ: %s" % t)


IF_MOVING_MAX = 8        # bước «nếu … thì bấm»: thấy nút mà nó chưa đứng yên quá chừng này lần → dừng, báo lỗi (không nhìn mãi)
# Trường `repeat` của bước «nếu … thì bấm» (bấm liên tục tới khi hộp thoại đóng) không vượt quá chừng này lần. 10 → 20 (2026-12-30) là GIẢM RỦI RO trong khi
# tìm gốc, KHÔNG phải sửa gốc: đo trên máy thật, hộp iOS «"konami.net" to Sign In» của một iPhone chỉ nhận khoảng 1/4 số cú bấm dù con trỏ đúng đích (đã loại
# trừ vị trí bấm, giữ nút, nhịp nhích sau bấm, thời gian đứng yên) — 8 cú thì khoảng 1/10 đơn hỏng ở bước đăng nhập (chưa đụng tiền). 20 cú
# chỉ giảm tỉ lệ đó khi các cú bấm hụt độc lập với nhau — từng có lượt hụt 9 cú liền. Tìm ra gốc thì xét hạ lại.
IF_REPEAT_MAX = 20
IF_REPEAT_BUY = 10       # … ở giai đoạn MUA: giữ trần cũ
IF_REPEAT = 2            # cùng một trường hợp của bước «nếu … thì bấm» được bấm tối đa chừng này lần (bấm rồi vẫn thấy mãi = hộp thoại không đóng)
IF_MISS_MAX = 3          # … con trỏ không tới đích chừng này lượt LIỀN nhau thì thôi, dù `repeat` còn lượt (một cú bấm đã gửi thì đếm lại từ 0). Ngoài giai đoạn mua


def board_problem(nav, abort=None) -> str:
    """"" nếu board trả lời và Bluetooth đang nối iPhone, không thì lý do. Chỉ hỏi lệnh `status` sẵn có, tối đa 3 lần (câu trả lời đầu đôi khi còn là của lệnh trước).
    Cùng cách xét, cùng lời với jobflow.preflight (chỗ đó còn chụp màn hình) — notify.link_trouble nhận ra lỗi kết nối theo lời này. Hỏi mà lỗi = hỏng."""
    heard = False
    for i in range(3):
        if i:
            _sleep(0.4, abort)
        try:
            r = str(nav.h.send("status") or "")
        except Aborted:
            raise
        except Exception as e:
            return "board ESP32 không trả lời — cổng serial lỗi (%s)" % e.__class__.__name__
        if "ble=connected" in r:
            return ""
        heard = heard or bool(r)
    return "Bluetooth chưa nối với iPhone" if heard else "board ESP32 không trả lời (kiểm tra cáp USB / nguồn của board)"


# «Bấm bằng phím» của bước «nếu … thì bấm» (máy bật cờ `key_dialogs`): số lần ctrl tab tối đa để khung chọn tới nút (đo: 3–4), nghỉ sau mỗi lần, số lần
# ctrl tab thêm để khung rời nút AssistiveTouch, số phím cách liền nhau tối đa mà hộp vẫn không đóng (đủ thì quay về con trỏ), phần thụt vào
# để so bên trong khung (viền dày 7–8 px + khử răng cưa)
KEY_FOCUS_STEPS = 6
KEY_FOCUS_WAIT = 0.5
KEY_PARK_STEPS = 3
KEY_PRESS_MAX = 2
KEY_RING_IN = 12
KEY_PARKED = " — khung chọn còn đỗ ở nút AssistiveTouch, bước gõ chữ sau có thể mất chữ"
KEY_GAME_OK = "purchase successful"      # chữ «mua thành công» của hộp GAME (cũng nằm trong SHOT_BUY_OK; hộp của Apple viết «Your purchase WAS successful»)
KEY_CLOSE = ("ok", "0k", "close", "done", "dong", "xong")      # giai đoạn mua: CHỈ nút có chữ đúng bằng một trong các chữ này (đã norm_text) mới được nhấn bằng phím


IF_MAX_TAPS = 6          # tổng số lần bấm tối đa của một bước «nếu … thì bấm»


IF_TIMEOUT_MAX = 300.0   # `timeout` của bước «nếu … thì bấm» không vượt quá chừng này giây (chờ game mở: 180 — đơn thật 2026-12-29, game đứng ở logo > 2 phút)
IF_TIMEOUT_BUY = 120.0   # … ở giai đoạn MUA: giữ trần cũ


IF_AFTER_TAP = 1.2       # nghỉ sau mỗi lần bấm rồi mới nhìn lại


UNTIL_STABLE = 4.0       # bước «nếu thấy chữ…» có `until`: màn hình phải «sạch» liên tục chừng này giây mới kết thúc sớm


IF_FLIPS_MAX = 4         # số lần tối đa «thấy lại hộp thoại vừa xử lý rồi lại không thấy» trong một bước; quá thì dừng (không nhìn mãi)


IF_REAPPEAR_WAIT = 3.0   # hộp thoại VỪA xử lý hiện lại (chữ ở đúng chỗ cũ) mà nút chưa thấy: chờ nút thêm chừng này rồi mới báo «bị chắn»


IF_RECHECK = 1.5        # thấy lại một hộp thoại VỪA xử lý: chờ thêm chừng này rồi nhìn lần nữa, vẫn còn mới làm lại (hộp thoại đóng chậm ≠ cú bấm không ăn)


def _keep_unclosed(nav, c, img, last):
    """Cú bấm VỪA RỒI của trường hợp `c` đã chạy (con trỏ đo được ở đích, board báo đã bấm) mà hộp thoại vẫn còn: lưu nhật ký đưa con trỏ +
    ảnh của CHÍNH cú bấm đó (`last` = (chỗ bấm, nhật ký, ảnh) chụp lại ngay sau khi bấm) cùng ảnh lúc này vào thư mục lỗi bấm (như lần đưa
    con trỏ hỏng, xem Nav._keep_miss). Lỗi kiểu này lúc có lúc không (đo trên eFootball, Windows: «Tiếp tục» của hộp «konami.net» 3/12
    vòng) — không có bằng chứng của chính lần hỏng thì không tìm được nguyên nhân. Chỉ ghi tệp, không đổi cách chạy."""
    keep = getattr(nav, "_keep_miss", None)
    if keep is None or not last or not last[1]:              # «nhấn phím» / chưa có cú bấm nào chạy → không có gì để lưu
        return
    at, trace, seen = last
    old = (getattr(nav, "miss", None), getattr(nav, "trace", None), getattr(nav, "_seen", None))
    try:
        nav.miss = "đã bấm (con trỏ ở đích, board báo đã bấm) mà vẫn thấy «%s» — hộp thoại không đóng" % c["label"]
        nav.trace, nav._seen = trace, dict(seen)
        if img is not None:
            nav._seen["after-screen"] = img           # ảnh lúc thấy lại hộp thoại — HỆ TRỤC CỦA ẢNH CHỤP (ref / img: hệ trục chuột)
        keep(*at)
    except Exception:
        pass
    finally:
        nav.miss, nav.trace, nav._seen = old


IF_GAP_MAX = 30.0        # `repeat_gap` của một trường hợp: hai cú bấm cách nhau tối đa chừng này giây


def case_repeat(nav, c: dict, step_repeat: int) -> int:
    """Số lần bấm tối đa của trường hợp `c` (if_cases): `repeat` RIÊNG của nó, không khai thì `repeat` của bước. Giai đoạn MUA (money): chỉ trường hợp mà
    chữ của nó là màn mua THÀNH CÔNG (success_anchor — «You're all set»: Apple đã trừ tiền xong, nút «OK» chỉ đóng hộp) mới được quá IF_REPEAT lần;
    và cũng không quá IF_REPEAT_BUY; «Confirmation» → «Buy», «Require password…» luôn ≤ IF_REPEAT dù bước / trường hợp khai bao nhiêu."""
    n = c["repeat"] or step_repeat
    return n if not money(nav) else min(n, IF_REPEAT_BUY if success_anchor(c["text"]) else IF_REPEAT)


def if_cases(tmpl: dict, vars: dict) -> list:
    """Các trường hợp của bước «nếu thấy chữ … thì bấm …»: [{alts, tap_alts, label, tap_label, key, act}].
    Bước ghi `cases: [{text, tap | key}, …]` (nhiều trường hợp) hoặc `text` + `tap` / `key` (một trường hợp). `tap` để trống = bấm chính chữ
    vừa thấy. `key` = nhấn PHÍM đó thay cho bấm (hộp «lưu mật khẩu» của iOS không nhận cú bấm của con trỏ, chỉ đóng được bằng phím esc).
    `then_key` = bấm như thường, nhưng bấm rồi mà hộp thoại VẪN còn thì lần làm lại nhấn PHÍM đó thay vì bấm nữa (enter = nút chính của hộp
    thoại iOS) — đo thật 2026-12-21: hộp «Require password for additional purchases» của App Store, con trỏ ở đúng «Always Require», board
    báo đã bấm, 2 lần, hộp không đóng."""
    raw_cases = tmpl.get("cases") if isinstance(tmpl.get("cases"), list) and tmpl.get("cases") else [{"text": tmpl.get("text"), "tap": tmpl.get("tap"), "key": tmpl.get("key"), "at": tmpl.get("at"), "then_key": tmpl.get("then_key"),
                                                                                                    "scroll": tmpl.get("scroll"), "scroll_max": tmpl.get("scroll_max"), "exact": tmpl.get("exact"),
                                                                                                    "check": tmpl.get("check"), "tap_retry": tmpl.get("tap_retry"), "repeat_gap": tmpl.get("repeat_gap")}]
    out = []
    for c in raw_cases[:12]:
        if not isinstance(c, dict):
            raise ConfigError("bước «Nếu thấy chữ … thì bấm»: mỗi trường hợp phải ghi chữ cần thấy")
        raw = str(c.get("text") or "")
        alts = alternatives(subst(raw, vars))
        if not alts:
            raise ConfigError("bước «Nếu thấy chữ … thì bấm» đang để trống chữ cần thấy")
        key = str(c.get("key") or "").strip().lower()
        if key and key not in KEYS:
            raise ConfigError("bước «Nếu thấy chữ … thì nhấn phím»: phím «%s» không hỗ trợ (chỉ: %s)" % (key, ", ".join(KEYS)))
        then_key = str(c.get("then_key") or "").strip().lower()
        if then_key and (key or then_key not in KEYS):
            raise ConfigError("bước «Nếu thấy chữ … thì bấm»: «bấm không ăn thì nhấn phím» chỉ dùng với trường hợp bấm, phím «%s» phải là một trong: %s"
                              % (then_key, ", ".join(KEYS)))
        at = None
        if c.get("at") is not None and not key:
            try:
                at = (int(c["at"][0]), int(c["at"][1]))
                if len(c["at"]) != 2 or min(at) < 0:
                    raise ValueError
            except (TypeError, ValueError, IndexError, KeyError, OverflowError):
                raise ConfigError("bước «Nếu thấy chữ … thì bấm tại»: toạ độ phải là hai số x, y")
        # `repeat` (0 = theo bước) + `repeat_gap` (giây giữa hai cú bấm) RIÊNG của trường hợp: hộp hệ thống có lúc không nhận cú bấm trong lúc giao
        # dịch còn xử lý (đơn thật job #27: «You're all set» phớt lờ 2 cú bấm; hộp cùng họ: một cú bấm muộn hơn thì đóng ngay) — xem case_repeat
        try:
            rep = max(0, min(int(c.get("repeat") or 0), IF_REPEAT_MAX))
            gap = max(0.0, min(float(c.get("repeat_gap") or 0), IF_GAP_MAX))
        except (TypeError, ValueError, OverflowError):
            raise ConfigError("bước «Nếu thấy chữ … thì bấm»: số lần bấm lại / số giây giữa hai cú bấm của trường hợp phải là số")
        tap_raw = str(c.get("tap") or "") or raw
        tap_label = show(tap_raw, vars)
        act = ("nhấn phím %s" % key) if key else ("bấm tại (%d, %d)" % at) if at else "bấm «%s»" % tap_label
        out.append({"alts": alts, "tap_alts": alternatives(subst(tap_raw, vars)) or alts, "label": show(raw, vars), "tap_label": tap_label,
                    "key": key, "at": at, "act": act, "then_key": then_key, "shot": c.get("shot"), "text": raw, "tap": str(c.get("tap") or ""),
                    "repeat": rep, "repeat_gap": gap,
                    "scroll": scroll_opts(c)[0] if not (key or at) else "", "scroll_max": scroll_opts(c)[1],
                    # `exact`: chữ cần bấm phải khớp NGUYÊN DÒNG (vd «Show» — chuỗi con của «Don't Show» và của tiêu đề «Show Ad Rewards?»)
                    "exact": _truthy(c.get("exact")) and not (key or at),
                    # `check` (+ `tap_retry`): tích ô bên trái dòng chữ đó rồi mới bấm nút (nút xám tới khi tích) — xem scroll_tap / _tick
                    "check": check_opts(c)[0] if not (key or at) else [], "tap_retry": check_opts(c)[1]})
    return out


# ====================== ảnh bằng chứng của bước (`shot`) ======================
# Trường `shot: "<loại>"` của một bước (hay của MỘT trường hợp của bước «nếu thấy chữ … thì bấm»): chụp màn hình NGAY TRƯỚC khi bước bấm /
# nhấn phím (bước chờ / kiểm chữ: lúc thấy chữ) và giao cho bộ chạy đơn (nav.evidence — JobFlow gắn trong lúc chạy đơn thật) làm ảnh của đơn
# loại đó («login», «game», «store»…). Không bao giờ thêm thao tác nào tới máy, không bao giờ làm hỏng bước: không có bộ nhận / lỗi → bỏ qua.
# Khách xem được MỌI ảnh của đơn → KHÔNG cho chụp ở bước gõ chữ, và ở bước / trường hợp có tài khoản Apple / mật khẩu (bảng «Sign in with
# Apple ID», «Enter the password for», ô «Password», nút «Sign In»): màn đó lộ Apple ID của shop (lỗi cấu hình — xem check_shots).
SHOT_KIND = re.compile(r"[a-z][a-z0-9_]{0,19}")
# (so trên chữ đã chuẩn hoá — chữ thường, bỏ dấu: «ID Apple» → «id apple», «Tài khoản Apple» → «tai khoan apple»)
SHOT_SECRET = ("apple id", "id apple", "apple account", "tai khoan apple", "password", "mat khau", "sign in", "dang nhap bang apple",
               "touch id", "face id", "{{apple", "{{password", "{{username", "{{otp")
# thêm ở giai đoạn mua / sau khi mua: mọi màn «đăng nhập» ở đó là của Apple (bảng mua của App Store)
SHOT_SECRET_BUY = ("dang nhap", "log in", "login")


def _shot_kind(d) -> str:
    return str((d or {}).get("shot") or "").strip().lower() if isinstance(d, dict) else ""


SHOT_ANCHORED = ("tap_text", "wait_text", "assert_text", "tap_if", "hold_text")    # bước «neo theo chữ» (biết màn hình là màn gì)


# giai đoạn mua: chữ (đã chuẩn hoá) của màn mua THÀNH CÔNG — chỉ ở đó mới được chụp ảnh bằng chứng
SHOT_BUY_OK = ("you're all set", "youre all set", "your purchase was successful", "purchase successful", "ban da hoan tat",
               "giao dich mua cua ban da thanh cong")
SHOT_BUY_KINDS = ("store", "bill")
SHOT_CLEAR = ("tap_text", "wait_text", "assert_text")     # bước neo CHỮ: thấy chữ (không thuộc chữ cấm) = đã sang màn khác sau khi gõ


def success_anchor(text) -> bool:
    """Mọi cách viết («|») của `text` đều là chữ của màn mua THÀNH CÔNG (SHOT_BUY_OK)."""
    alts = alternatives(str(text or ""))
    return bool(alts) and all(any(p in norm_text(a) for p in SHOT_BUY_OK) for a in alts)


def shot_problem(step: dict, phase: str = "") -> str:
    """Lý do bước `step` KHÔNG được mang `shot` (ở bước hay ở một trường hợp); "" nếu được / không có `shot`. Giai đoạn mua / sau khi mua
    (`phase` purchase / after — nơi hiện bảng Apple ID): chỉ bước NEO THEO CHỮ mới được chụp (bước bấm toạ độ / phím / ảnh không biết màn hình
    đang là màn gì — có thể đúng bảng Apple ID)."""
    if not isinstance(step, dict):
        return ""
    cases = step.get("cases") if step.get("type") == "tap_if" and isinstance(step.get("cases"), list) and step.get("cases") else None
    kinds = [_shot_kind(step)] + [_shot_kind(c) for c in cases or []]
    if not any(kinds):
        return ""
    for k in kinds:
        if k and not SHOT_KIND.fullmatch(k):
            return "loại ảnh «%s» không hợp lệ (chữ thường không dấu, vd login / game / store)" % k[:30]
    if step.get("type") == "type":
        return "bước «Gõ chữ» không được chụp ảnh bằng chứng (lộ chữ đang gõ)"
    if phase in ("purchase", "after") and step.get("type") not in SHOT_ANCHORED:
        return "ở giai đoạn mua chỉ bước tìm / chờ CHỮ mới được chụp ảnh bằng chứng (bước toạ độ / phím / ảnh có thể đúng bảng Apple ID)"
    if phase in ("purchase", "after"):
        # giai đoạn mua: danh sách CHO PHÉP — chỉ chụp ở màn mua THÀNH CÔNG (bảng xác nhận mua của iOS — Mua / Xác nhận / Confirm / Double Click
        # to Pay / iCloud — hiện Apple ID của shop)
        for k in [k for k in kinds if k]:
            if k not in SHOT_BUY_KINDS:
                return "ở giai đoạn mua chỉ được chụp ảnh loại %s (không phải «%s»)" % (" / ".join(SHOT_BUY_KINDS), k)
        anchors = []
        if _shot_kind(step):
            anchors += [str(step.get("text") or "")] if not cases else [str(c.get("text") or "") for c in cases if isinstance(c, dict)]
        anchors += [str(c.get("text") or "") for c in cases or [] if isinstance(c, dict) and _shot_kind(c)]
        bad = next((a for a in anchors if not success_anchor(a)), None)
        if bad is not None:
            return ("ở giai đoạn mua chỉ được chụp ảnh ở bước neo vào chữ màn mua THÀNH CÔNG (%s) — «%s» không phải (bảng xác nhận mua của "
                    "iOS hiện Apple ID)" % (", ".join("«%s»" % p for p in SHOT_BUY_OK[:3]), bad[:40]))

    words = SHOT_SECRET + (SHOT_SECRET_BUY if phase in ("purchase", "after") else ())

    def secret(d):
        f = " ".join(str(d.get(k) or "") for k in ("text", "tap", "until", "near") if isinstance(d, dict))
        n = norm_text(f)
        return next((w for w in words if w in n or w in f.lower()), "")
    if _shot_kind(step):
        w = secret(step) or next((secret(c) for c in cases or [] if secret(c)), "")
        if w:
            return "bước có «%s» (màn tài khoản Apple / mật khẩu) không được chụp ảnh bằng chứng — khách xem được mọi ảnh của đơn" % w
    for c in cases or []:
        if _shot_kind(c) and (secret(c) or secret({"until": step.get("until")})):
            return "trường hợp «%s» có chữ của màn tài khoản Apple / mật khẩu — không được chụp ảnh bằng chứng" % str(c.get("text") or "")[:40]
    return ""


def check_shots(steps, phase: str = "") -> None:
    """Ném ConfigError nếu bước nào mang `shot` ở chỗ không được (xem shot_problem) — bộ chạy gọi trước khi XIN ĐƠN, JobFlow trước khi đăng
    nhập tài khoản khách."""
    # Từ NGAY SAU bước GÕ CHỮ cho tới khi có một bước neo CHỮ (SHOT_CLEAR) mà chữ không thuộc chữ cấm (đã thấy màn khác): màn hình có thể còn
    # hiện chữ vừa gõ (email, mã OTP, mật khẩu chưa che kịp) → không chụp. Ngoại lệ duy nhất: ảnh neo vào chữ màn mua THÀNH CÔNG (success_anchor
    # — tự nó chứng minh màn hình là màn khác). Mỗi giai đoạn xét riêng (giữa hai giai đoạn bộ chạy đơn chờ màn kết quả).
    tainted = False
    words = SHOT_SECRET + (SHOT_SECRET_BUY if phase in ("purchase", "after") else ())
    for st in steps or []:
        why = shot_problem(st, phase)
        if not isinstance(st, dict):
            continue
        cases = [c for c in (st.get("cases") or []) if isinstance(c, dict)] if st.get("type") == "tap_if" else []
        shots = ([(str(st.get("text") or ""), _shot_kind(st))] if _shot_kind(st) and not cases else []) + \
            [(str(c.get("text") or ""), _shot_kind(c) or _shot_kind(st)) for c in cases if _shot_kind(c) or _shot_kind(st)]
        if not why and tainted and any(not success_anchor(t) for t, _k in shots):
            why = "bước sau bước «Gõ chữ» (chưa có bước chờ / bấm CHỮ nào cho thấy đã sang màn khác) không được chụp ảnh bằng chứng — màn hình có thể còn hiện chữ vừa gõ"
        if why:
            raise ConfigError("%s: %s" % (describe(st, {}), why))
        if st.get("type") == "type":
            tainted = True
        elif tainted and st.get("type") in SHOT_CLEAR:
            n = norm_text(str(st.get("text") or ""))
            if n and not any(w in n for w in words):
                tainted = False


def evidence(nav, tmpl: dict, case: dict | None = None, img=None) -> None:
    """Bước (hoặc trường hợp `case` của bước «nếu thấy chữ…») có `shot` → giao ảnh màn hình (`img`, không có thì chụp) cho nav.evidence.
    Chỉ đọc màn hình, KHÔNG thao tác gì tới máy; mọi lỗi bị bỏ qua (bằng chứng không bao giờ làm hỏng bước)."""
    try:
        cb = getattr(nav, "evidence", None)
        kind = _shot_kind(case) or _shot_kind(tmpl)
        if cb is None or not kind or shot_problem(tmpl):
            return
        cb(kind, img)
    except Aborted:
        raise
    except Exception:
        pass


def typable(raw: str, vars: dict) -> str:
    """Chữ sẽ gõ của một bước «gõ chữ» (đã thế {{biến}}); ném InputError nếu tool không gõ được (ký tự có dấu, khoảng trắng cuối…)."""
    text = subst(raw, vars)
    # tên chữ trong lời báo: chữ có {{biến}} thì giữ TÊN biến (show); chữ gõ trực tiếp (có thể là mật khẩu gõ tay) thì chỉ nói số ký tự
    label = "«%s»" % show(raw, vars) if PLACEHOLDER.search(raw) else "chữ gõ trực tiếp (%d ký tự)" % len(raw)
    if any(not (32 <= ord(c) <= 126) for c in text):
        raise InputError("%s có ký tự tool không gõ được (chỉ gõ được chữ không dấu, số, ký hiệu thường)" % label)
    if text != text.rstrip():
        raise InputError("%s kết thúc bằng khoảng trắng — tool không gõ được" % label)
    return text


def check_typable(steps: list, vars: dict):
    """Kiểm TRƯỚC khi chạy: mọi bước «gõ chữ» trong `steps` đều gõ được với dữ liệu này (không thì ném InputError) — để một tài khoản /
    mật khẩu tool không gõ được bị từ chối NGAY, khi chưa đụng gì vào game (không gõ dở nửa chừng)."""
    for st in steps or []:
        if st.get("type") == "type":
            typable(str(st.get("text") or ""), vars)


SCREEN_WAIT = 8.0        # màn hình khác ảnh mẫu của bước: chờ tối đa chừng này giây (game đang chuyển màn / hiệu ứng) rồi mới coi là «lạ»


RULE_MAX = 4            # một bước được luật «cứu» tối đa chừng này lần, rồi mới báo hỏng như thường
RULE_THEN_MAX = 1800    # (khớp store.RULE_THEN_MAX)


def compile_rules(raw) -> list:
    """Luật luôn bật của kịch bản (đã chuẩn hoá bởi store.norm_rules) → [{alts, tap_alts, then_alts, then_max, label}] cho apply_rules."""
    out = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        text = str(r.get("text") or "")
        alts = alternatives(text)
        if not alts:
            continue
        tap = str(r.get("tap") or "") or text
        then = str(r.get("then") or "")
        try:
            then_max = max(1.0, min(float(r.get("then_max") or 600), RULE_THEN_MAX))
        except (TypeError, ValueError):
            then_max = 600.0
        sc, sc_max = scroll_opts(r)
        out.append({"alts": alts, "tap_alts": alternatives(tap) or alts, "then_alts": alternatives(then), "then_max": then_max,
                    "scroll": sc, "scroll_max": sc_max, "in_nav": r.get("in_nav") is True,
                    "before_buy": r.get("before_buy") is True and r.get("in_nav") is not True,
                    "check_alts": check_opts(r)[0], "tap_retry": check_opts(r)[1],
                    "label": "thấy «%s» → %s%sbấm «%s»%s" % (text, ("lướt %s tìm nút, " % SWIPE_DIRS[sc]) if sc else "",
                                                          ("tích ô «%s», " % check_opts(r)[0][0]) if check_opts(r)[0] else "", tap,
                                                        (" → chờ «%s» rồi bấm" % then) if then else "")})
    return out


SCROLL_MAX_DEFAULT = 8          # «lướt trong hộp tìm nút» (luật luôn bật / trường hợp của bước «nếu thấy chữ…»): số lần lướt tối đa mặc định
SCROLL_MAX_CAP = 20


def scroll_opts(d) -> tuple:
    """(hướng lướt | "", số lần tối đa) của luật / trường hợp có `scroll` (up / down / left / right — theo hướng ngón tay) + `scroll_max`."""
    sc = str((d or {}).get("scroll") or "").strip().lower() if isinstance(d, dict) else ""
    if sc not in SWIPE_DIRS:
        return "", 0
    try:
        n = int(float(d.get("scroll_max") or SCROLL_MAX_DEFAULT))
    except (TypeError, ValueError, OverflowError):
        n = SCROLL_MAX_DEFAULT
    return sc, max(1, min(n, SCROLL_MAX_CAP))


CHECK_RETRY_DEFAULT = 3     # «tích ô rồi bấm nút»: ô tích bấm không ăn → bấm lại thêm tối đa chừng này lần (trường `tap_retry`)
CHECK_RETRY_CAP = 5
CHECK_SETTLE = 0.8          # nghỉ sau khi bấm ô tích rồi mới nhìn lại (nút đổi từ xám sang bấm được)
CHECK_LATE = 1.2            # chưa thấy đổi: chờ thêm chừng này rồi nhìn lần nữa TRƯỚC khi bấm lại (dấu tích hiện chậm — bấm lại lúc đó là GỠ tích)
CLOSE_LOOKS = (0.8, 1.5)    # sau khi bấm nút của hộp: nhìn lại sau chừng này giây xem hộp đã đóng chưa


def check_opts(d) -> tuple:
    """(các cách viết dòng chữ đứng NGAY BÊN PHẢI ô tích, số lần bấm lại ô tích khi không ăn) của luật / trường hợp có `check` + `tap_retry`."""
    if not isinstance(d, dict):
        return [], 0
    alts = alternatives(str(d.get("check") or ""))
    try:
        n = int(float(d.get("tap_retry") if d.get("tap_retry") not in (None, "") else CHECK_RETRY_DEFAULT))
    except (TypeError, ValueError, OverflowError):
        n = CHECK_RETRY_DEFAULT
    return alts, max(0, min(n, CHECK_RETRY_CAP))


CHECKBOX_MIN, CHECKBOX_MAX = 0.55, 1.6      # cạnh ô tích so với chiều cao DÒNG chữ của bộ đọc (ảnh thật, RapidOCR: ô 42 px; dòng gộp ô 51 px → 0,82,
                                            # dòng không gộp 45–46 px → 0,92; bộ đọc khung sát hơn (Vision, ~30 px) → 1,4)
CHECKBOX_REACH = 3.0                        # tìm từ mép trái dòng − chừng này chiều cao dòng (ô + khoảng hở nằm TRƯỚC chữ; dòng khung sát vẫn tới)
CHECKBOX_SIDE = 0.85                        # mỗi cạnh (60% giữa) phải có nét tối ở ≥ chừng này phần
CHECKBOX_FILL = 0.82                        # diện tích trong đường viền / diện tích khung: ô bo góc thật 0,87; vòng tròn / chữ «O» «o» «Q» ≤ 0,79
CHECKBOX_HOLLOW = 0.10                      # ruột ô (bỏ 30% mỗi phía) chưa tích: phần nét tối ≤ chừng này
CHECKBOX_TICKED = 0.04                      # sau khi bấm: ≥ chừng này phần ruột ô đổi màu rõ (> CHECKBOX_DIFF) = đã có dấu tích
CHECKBOX_DIFF = 50                          # mức đổi màu của một điểm ảnh (0–255, kênh lệch nhiều nhất) được tính là «đổi»


TICKED_WHY = "ô vuông ở đầu dòng không rỗng ruột (đã tích sẵn?) — không bấm (bấm là gỡ tích)"


def find_checkbox(img, line):
    """Ô tích CHƯA TÍCH ở đầu dòng `line` (xem checkbox_state): ((x, y) tâm ô, khung ô) hoặc (None, lý do) — ô đã tích sẵn cũng là (None, lý do)."""
    kind, a, b = checkbox_state(img, line)
    if kind == "empty":
        return a, b
    return None, (TICKED_WHY if kind == "ticked" else a)


def checkbox_state(img, line):
    """Ô TÍCH (khung vuông viền tối trên nền sáng) ở ĐẦU dòng chữ `line`, tìm BẰNG HÌNH: vùng từ mép trái dòng
    − CHECKBOX_REACH chiều cao dòng tới mép trái + 2 chiều cao dòng, cùng dải dọc với dòng. Không dựa vào chữ: bộ đọc chữ có lúc GỘP ô vào
    dòng thành «O I consent…» (đo trên ảnh thật — mép trái dòng lúc đó nằm TRƯỚC ô). Một khung được nhận là ô khi: cạnh CHECKBOX_MIN–
    CHECKBOX_MAX × chiều cao dòng, gần vuông (tỉ lệ 0,8–1,25), cả 4 cạnh có nét, VUÔNG chứ không tròn (diện tích trong đường viền ≥
    CHECKBOX_FILL × khung — loại vòng tròn, chữ «O» / «o» / «Q»), ruột rỗng. Thấy đúng MỘT ô như thế VÀ ô là nét đầu tiên của hàng (bên trái
    ô — trong 2 cạnh ô, cùng dải — không có nét nào; loại chữ nằm giữa dòng) → ("empty", (x, y) tâm ô, (x0, y0, x1, y1) khung ô). Không có ô
    rỗng nào mà có đúng MỘT khung vuông như thế (đứng đầu dòng) nhưng ruột CÓ nét (dấu tích / tô đặc) → ("ticked", tâm, khung) — ô ĐÃ tích
    sẵn. Không thì (None, lý do, None) — bên gọi không bấm đoán."""
    import cv2
    import numpy as np
    if not hasattr(img, "shape"):
        return None, "không có ảnh màn hình để tìm ô tích", None
    H, W = img.shape[:2]
    lh = max(float(line.get("h") or 0), 12.0)
    left = float(line["x"]) - float(line.get("w") or 0) / 2
    cy = float(line["y"])
    x0, x1 = int(max(0, left - CHECKBOX_REACH * lh)), int(min(W, left + 2 * lh))
    y0, y1 = int(max(0, cy - 0.9 * lh)), int(min(H, cy + 0.9 * lh))
    if x1 - x0 < 10 or y1 - y0 < 10:
        return None, "vùng đầu dòng quá nhỏ", None
    roi = img[y0:y1, x0:x1]
    gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
    bg = float(np.percentile(gray, 75))
    if bg < 150:
        return None, "nền quanh đầu dòng không sáng (không phải hộp thoại sáng)", None
    mask = (gray < bg - 28).astype(np.uint8)
    found = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    contours = found[0] if len(found) == 2 else found[1]
    smin, smax = CHECKBOX_MIN * lh, CHECKBOX_MAX * lh
    cands, filled = [], []
    for c in contours:
        bx, by, bw, bh = cv2.boundingRect(c)
        if not (smin <= bw <= smax and smin <= bh <= smax and 0.8 <= bw / float(bh) <= 1.25):
            continue
        if cv2.contourArea(c) < CHECKBOX_FILL * bw * bh:
            continue
        t = max(2, int(round(0.12 * min(bw, bh))))      # bề dày dải sát mép khung (viền + khử răng cưa)
        mx0, mx1 = bx + int(0.2 * bw), bx + int(0.8 * bw)
        my0, my1 = by + int(0.2 * bh), by + int(0.8 * bh)
        sides = [mask[by:by + t, mx0:mx1].any(axis=0), mask[by + bh - t:by + bh, mx0:mx1].any(axis=0),
                 mask[my0:my1, bx:bx + t].any(axis=1), mask[my0:my1, bx + bw - t:bx + bw].any(axis=1)]
        if any(len(sd) == 0 or float(sd.mean()) < CHECKBOX_SIDE for sd in sides):
            continue
        inner = mask[by + int(0.3 * bh):by + int(0.7 * bh), bx + int(0.3 * bw):bx + int(0.7 * bw)]
        if inner.size == 0:
            continue
        (filled if float(inner.mean()) > CHECKBOX_HOLLOW else cands).append((bx, by, bw, bh))   # ruột có nét: ô ĐÃ tích / tô đặc

    def one(lst):                                       # đường viền trong / ngoài của CÙNG một khung → một ô
        uniq = []
        for c in sorted(lst, key=lambda q: -q[2] * q[3]):
            cxc, cyc = c[0] + c[2] / 2, c[1] + c[3] / 2
            if any(abs(cxc - (u[0] + u[2] / 2)) <= 0.3 * u[2] and abs(cyc - (u[1] + u[3] / 2)) <= 0.3 * u[3] for u in uniq):
                continue
            uniq.append(c)
        return uniq

    def head(c):                                        # cùng dải, bên trái ô (tới 2 cạnh ô): trống — ô là nét ĐẦU TIÊN của hàng
        bx, by, bw, bh = c
        before = mask[by:by + bh, max(0, bx - 2 * bw):bx]
        return not (before.size and int((before.sum(axis=0) >= max(3, int(0.15 * bh))).sum()) > 0)

    def out(kind, c):
        bx, by, bw, bh = c
        return kind, (int(bx + x0 + bw / 2), int(by + y0 + bh / 2)), (bx + x0, by + y0, bx + x0 + bw, by + y0 + bh)
    uniq, full = one(cands), one(filled)
    if len(uniq) > 1:
        return None, "thấy %d ô vuông — không biết bấm ô nào" % len(uniq), None
    if uniq:
        if not head(uniq[0]):
            return None, "khung vuông tìm được không đứng đầu dòng (bên trái nó còn nét chữ / hình) — không bấm", None
        return out("empty", uniq[0])
    if len(full) == 1 and head(full[0]):
        return out("ticked", full[0])
    return None, ("thấy %d khung vuông có ruột — không rõ ô nào" % len(full)) if full else "không thấy ô vuông nào", None


def _box_changed(a, b, rect) -> bool:
    """Ruột ô tích (bỏ 25% mỗi phía) đổi giữa hai ảnh — đã có dấu tích / đổi màu: ≥ CHECKBOX_TICKED phần điểm ảnh đổi màu rõ (dấu tích
    mảnh vài điểm ảnh cũng đủ; nhiễu nén ảnh thì không)."""
    import numpy as np
    if not (hasattr(a, "shape") and hasattr(b, "shape")) or a.shape != b.shape:
        return False
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    ia = a[y0 + h // 4:y1 - h // 4, x0 + w // 4:x1 - w // 4].astype(int)
    ib = b[y0 + h // 4:y1 - h // 4, x0 + w // 4:x1 - w // 4].astype(int)
    if ia.size == 0:
        return False
    d = np.abs(ia - ib)
    d = d.max(axis=2) if d.ndim == 3 else d
    return float((d > CHECKBOX_DIFF).mean()) >= CHECKBOX_TICKED


_STRAY = {"o", "0", "d", "q", "□", "☐", "口"}


def _strip_stray(t, raw: bool = False) -> str:
    """Chữ dòng bỏ MỘT ký tự lẻ ở đầu mà bộ đọc hay đọc ra từ ô tích («O I consent…» → «I consent…»). `raw`: giữ nguyên chữ (để báo), không
    thì trả dạng đã chuẩn hoá (để so)."""
    s = " ".join(str(t or "").split())
    parts = s.split(" ", 1)
    if len(parts) == 2 and norm_text(parts[0]) in _STRAY:
        s = parts[1]
    return s if raw else norm_text(s)


def _tick(nav, line, tap_pos, retry: int, abort=None, check_alts=None):
    """Bấm Ô TÍCH ở đầu dòng chữ `line`: tìm ô BẰNG HÌNH (find_checkbox — khung vuông rỗng quanh đầu dòng); không thấy chắc đúng một ô → KHÔNG
    bấm đoán (bước hỏng, lý do rõ). Bấm vào TÂM ô rồi NHÌN LẠI: chỉ coi là đã tích khi RUỘT Ô đổi so với ảnh chụp TRƯỚC LẦN BẤM ĐẦU TIÊN, hoặc
    nút sẽ bấm (`tap_pos`) đổi từ xám sang bấm được. So với ảnh trước lần bấm ĐẦU: tích rồi gỡ (hai cú bấm) thì quay về y như cũ → không tính.
    Chưa đổi → chờ thêm CHECK_LATE rồi nhìn lần nữa (dấu tích hiện chậm — bấm lại lúc đó là gỡ tích) → vẫn chưa thì bấm lại, thêm tối đa
    `retry` lần. Trả (đã tích?, lời, đã chạm máy?)."""
    hgt = max(float(line.get("h") or 0), 12.0)
    cy = int(float(line["y"]))
    text = str(line.get("text") or "")
    shown = _strip_stray(text, raw=True)
    r = int(max(20, 1.2 * hgt))
    alts = [_strip_stray(a) for a in (check_alts or [])] or [_strip_stray(text)]

    def still(im):                                       # dòng chữ của ô tích vẫn ở đúng hàng đó lúc con trỏ tới (bỏ ký tự lẻ ở đầu, so lỏng)
        return any(abs(float(ln["y"]) - cy) <= 0.8 * hgt and any(text_has(_strip_stray(ln.get("text")), a) for a in alts)
                   for ln in nav.e.text_lines(im) or [])
    acted = False
    park(nav)
    _sleep(0.3, abort)
    base = nav.e.screenshot()                            # ảnh TRƯỚC lần bấm đầu tiên (ô chưa tích, nút xám)
    kind, box, rect = checkbox_state(base, line)
    if kind == "ticked":
        # ô ĐÃ tích sẵn (vd lần trước tích xong mà bấm nút không thành): KHÔNG bấm ô (bấm là gỡ tích) — bên gọi bấm thẳng nút rồi kiểm hộp đóng
        return True, "ô ở đầu dòng «%s» đã tích sẵn — không bấm ô" % shown, False
    if kind is None:
        return False, "không tìm thấy chắc chắn ô tích ở đầu dòng «%s» (%s) — không bấm đoán" % (shown, box), False
    cx, cy_box = box

    def changed():
        after = nav.e.screenshot()
        return _box_changed(base, after, rect) or not _patch_same(base, after, tap_pos, r)
    for k in range(retry + 1):
        ok, why, a = _tap(nav, cx, cy_box, verify=still, abort=abort)
        acted = acted or a
        if not ok:
            return False, "bấm ô tích ở đầu dòng «%s» không được — %s" % (shown, why), acted
        park(nav)
        _sleep(CHECK_SETTLE, abort)
        hit = changed()
        if not hit:
            _sleep(CHECK_LATE, abort)
            hit = changed()
        if hit:
            return True, "đã tích ô ở đầu dòng «%s»%s" % (shown, (" (lần bấm thứ %d)" % (k + 1)) if k else ""), acted
    return False, ("đã bấm ô tích ở đầu dòng «%s» %d lần mà ô / nút không đổi (nút vẫn xám?) — không bấm nút" % (shown, retry + 1)), acted


def scroll_tap(nav, anchor_alts, tap_alts, direction: str, limit: int, abort=None, check_alts=None, retry: int = CHECK_RETRY_DEFAULT):
    """Hộp thoại có nút nằm CUỐI một nội dung dài (vd «Purpose of Data Processing for Digital Advertising» của eFootball — phải lướt xuống
    trong hộp mới thấy nút): lướt TRONG HỘP theo `direction` (ngón tay) tối đa `limit` lần, mỗi lần nhìn lại; thấy nút (một DÒNG đúng bằng
    một cách viết `tap_alts`, nằm trong cột của hộp) thì bấm (kiểm lại nút còn đó lúc con trỏ tới). Vị trí lướt tính theo DÒNG chữ của hộp
    (`anchor_alts` — tiêu đề) lúc bắt đầu: cùng cột với tiêu đề, từ dưới tiêu đề ~12% tới ~45% chiều cao màn hình (không quá 85%) — không vuốt
    ra ngoài hộp vào nền game. `check_alts`: hộp cần TÍCH Ô trước khi nút bấm được (vd «I consent to the display of personalized…» rồi
    «Consent») — lướt tới khi thấy CẢ dòng chữ của ô tích lẫn nút, tích ô (_tick: nhìn lại, chỉ đi tiếp khi màn hình đổi; không ăn thì bấm lại
    thêm tối đa `retry` lần), rồi mới bấm nút. KHÔNG BAO GIỜ chạy ở giai đoạn MUA (stepexec.money). Trả (đã bấm?, lời, đã chạm máy?)."""
    if money(nav):
        return False, "không lướt / bấm hộp thoại trong giai đoạn mua", False
    img = nav.e.screenshot()
    lines = nav.e.text_lines(img) or []
    h, w = img.shape[:2] if hasattr(img, "shape") else (0, 0)
    W, H = (w or 1334), (h or 750)
    anchor = next((ln for ln in lines if any(text_has(norm_text(str(ln.get("text") or "")), a) for a in anchor_alts)), None)
    if anchor is None:
        return False, "không thấy dòng «%s» để biết hộp thoại nằm đâu" % anchor_alts[0], False
    ax, ay = float(anchor["x"]), float(anchor["y"])
    lo, hi = ay + 0.12 * H, min(ay + 0.45 * H, 0.85 * H)
    mid = (lo + hi) / 2
    pts = {"up": (ax, hi, ax, lo), "down": (ax, lo, ax, hi), "left": (ax + 0.2 * W, mid, ax - 0.2 * W, mid),
           "right": (ax - 0.2 * W, mid, ax + 0.2 * W, mid)}[direction]
    pts = tuple(int(max(5, min(v, (W if i % 2 == 0 else H) - 5))) for i, v in enumerate(pts))

    def button(ls):
        p = _button_at([ln for ln in ls if abs(float(ln["x"]) - ax) <= 0.4 * W and float(ln["y"]) > ay - 0.05 * H], tap_alts)
        return p
    def still_open(ls, pos):                             # hộp còn đó: nút vẫn ở chỗ cũ, hoặc (hộp có ô tích) dòng ô tích còn trên màn
        p2 = button(ls)
        if p2 and abs(p2[0] - pos[0]) <= 45 and abs(p2[1] - pos[1]) <= 45:
            return True
        return bool(check_alts) and check_line(ls) is not None

    def check_line(ls):
        return next((ln for ln in ls if abs(float(ln["x"]) - ax) <= 0.4 * W and float(ln["y"]) > ay - 0.05 * H
                     and any(text_has(_strip_stray(ln.get("text")), _strip_stray(a)) for a in check_alts)), None)
    acted = False
    for k in range(limit + 1):
        pos = button(lines)
        cl = check_line(lines) if check_alts else None
        if pos and (cl is not None or not check_alts):
            ticked = ""
            if check_alts:
                tok, twhy, ta = _tick(nav, cl, pos, retry, abort, check_alts)
                acted = acted or ta
                if not tok:
                    return False, twhy, acted
                ticked = twhy + ", "
                try:
                    lines = nav.e.text_lines(nav.e.screenshot()) or []
                except Aborted:
                    raise
                except Exception:
                    lines = []
                pos = button(lines)
                if not pos:
                    return False, "%skhông còn thấy nút «%s» để bấm" % (ticked, tap_alts[0]), acted

            def still(im, pos=pos):
                p2 = button(nav.e.text_lines(im) or [])
                return bool(p2) and abs(p2[0] - pos[0]) <= 45 and abs(p2[1] - pos[1]) <= 45
            ok, why, a = _tap(nav, pos[0], pos[1], verify=still, abort=abort)
            acted = acted or a
            if not ok:
                return False, why, acted
            # hộp phải ĐÓNG (nút + dòng ô tích không còn ở đó) — bấm rồi mà hộp còn (nút còn xám vì ô chưa tích, cú bấm không ăn) là HỎNG, không
            # báo «xong»
            for wait in CLOSE_LOOKS:
                park(nav)
                _sleep(wait, abort)
                try:
                    ls = nav.e.text_lines(nav.e.screenshot()) or []
                except Aborted:
                    raise
                except Exception:
                    continue
                if not still_open(ls, pos):
                    return True, "đã lướt %d lần trong hộp, %sbấm «%s» — hộp đã đóng" % (k, ticked, tap_alts[0]), acted
            return False, ("%sđã bấm «%s» mà hộp «%s» vẫn còn (%s)" % (ticked, tap_alts[0], anchor_alts[0],
                           "ô tích chưa ăn / nút còn xám?" if check_alts else "cú bấm không ăn?")), acted
        if k == limit:
            break
        ok, why, a = gesture(nav, "lướt trong hộp", lambda: nav.swipe(*pts))
        acted = acted or a or ok
        if not ok:
            return False, "lướt trong hộp không được (%s)" % (why or "lỗi lướt"), acted
        _sleep(LOOK_SETTLE, abort)
        try:
            lines = nav.e.text_lines(nav.e.screenshot()) or []
        except Aborted:
            raise
        except Exception:
            lines = []
    return False, "đã lướt %d lần trong hộp «%s» mà không thấy %s" % (
        limit, anchor_alts[0], ("dòng «%s» + nút «%s»" % (check_alts[0], " / ".join(tap_alts))) if check_alts else "nút «%s»" % " / ".join(tap_alts)), acted


def _line_still(nav, alts, pos, tol: int = 45):
    """Hàm kiểm của cú bấm vào nút chọn bằng _button_at: lúc con trỏ tới, vẫn có một DÒNG đúng bằng chữ nút ở quanh vị trí cũ (cùng cách so
    NGUYÊN DÒNG lúc chọn — không lấy «Show» trong «Show Ad Rewards?» / «Don't Show» làm bằng chứng)."""
    def check(img) -> bool:
        import ocr
        for ln in nav.e.text_lines(img) or []:
            if any(ocr.whole_line(_flat(ln.get("text")), _flat(a)) for a in alts) and \
                    abs(float(ln["x"]) - pos[0]) <= tol and abs(float(ln["y"]) - pos[1]) <= tol:
                return True
        return False
    return check


def _button_at(lines, alts):
    """Tâm của DÒNG chữ (trong `lines` = nav.e.text_lines) mà CẢ DÒNG đúng bằng một trong `alts` — bỏ dấu, không phân biệt hoa thường /
    khoảng trắng / dấu câu bao quanh (ocr.whole_line: «Update ›» vẫn là «Update»). Nút của luật luôn là một dòng riêng; so trọn dòng để
    «Mở» không khớp nhầm «Có gì mới», «Update» không khớp «Update Available»."""
    import ocr
    for ln in lines or []:
        if any(ocr.whole_line(_flat(ln.get("text")), _flat(a)) for a in alts):
            return int(ln["x"]), int(ln["y"])
    return None


def rule_note(nav, note: str):
    """Ghi một dòng «luật đã làm gì» vào nhật ký của máy (bộ chạy gắn nav.rule_log); không có thì thôi."""
    fn = getattr(nav, "rule_log", None)
    if fn and note:
        try:
            fn(note)
        except Exception:
            pass


STAGE_TOTAL = 12        # cả chặng «vào gói»: luật `in_nav` được làm tối đa chừng này lần (mỗi bước: RULE_MAX)


class stage_on:
    """Bật luật `in_nav` của kịch bản nhận đơn (nav.order_rules — vd «thấy dòng OK thì bấm», chủ dự án chốt 2026-12-23) trong chặng «vào danh sách
    gói»: run_steps xét chúng TRƯỚC mỗi bước (stage_sweep) và khi một bước hỏng (_rescue). Để RIÊNG ở nav.stage_rules, KHÔNG đặt vào nav.rules:
    nav.rules bật thì bộ chạy cho cả AI cứu bước (runner._step_helper) và mọi luật khác («Download», «Upgrade»…) bấm trên tài khoản của khách.
    `allow` False → không bật gì (JobFlow: đơn đã chạm tiền; đơn từng TREO — hộp «OK» lúc đó có thể là «mua thành công» của gói người vận hành vừa tự
    mua cho khách, không dựa vào việc bộ đọc đọc được tiêu đề hộp). Ra khỏi đoạn — kể cả vì lỗi — thì tắt."""

    def __init__(self, nav, allow=True):
        self.nav, self.allow = nav, allow

    def __enter__(self):
        try:
            self.nav.stage_rules = [r for r in (getattr(self.nav, "order_rules", None) or []) if r.get("in_nav")] if self.allow else None
            self.nav.stage_used = 0
        except Exception:
            pass
        return self

    def __exit__(self, *exc):
        try:
            self.nav.stage_rules = None
        except Exception:
            pass
        return False


def clear_stage(nav, abort=None):
    """MỘT lần xét luật `in_nav` của chặng đang chạy (stage_on). Không bao giờ ở giai đoạn MUA (money). Trả (đã_làm_gì, lời_báo) như apply_rules;
    nav.stage_taps = số cú bấm (có thể) đã tới máy của bước này (run_steps đặt về 0)."""
    rules = getattr(nav, "stage_rules", None)
    if not rules or money(nav) or (getattr(nav, "stage_used", 0) or 0) >= STAGE_TOTAL:
        return False, ""
    before = getattr(nav, "rules_used", 0) or 0
    fired, note = apply_rules(nav, abort, rules)
    if (getattr(nav, "rules_used", 0) or 0) > before:
        nav.stage_used = (getattr(nav, "stage_used", 0) or 0) + 1
    if fired:
        nav.stage_taps = (getattr(nav, "stage_taps", 0) or 0) + 1
    return fired, note


def stage_sweep(nav, abort=None):
    """TRƯỚC khi làm một bước của chặng «vào gói»: xét luật `in_nav` tới khi không còn gì để bấm (tối đa RULE_MAX lần mỗi bước). Hộp che màn chính mà
    thanh menu quanh nó vẫn đọc được (job #26: «Purchase Successful» của lần mua trước, chữ «Shop» vẫn thấy) thì bước «bấm Shop» tưởng xong mà cú
    bấm bị hộp nuốt — phải đóng hộp trước."""
    if not getattr(nav, "stage_rules", None):
        return
    for _ in range(RULE_MAX):
        fired, note = clear_stage(nav, abort)
        if note:
            rule_note(nav, note)
        if not fired:
            return
        _sleep(IF_AFTER_TAP, abort)                      # cho hộp kịp đóng / hộp kế kịp hiện rồi nhìn lại


def _box_title(lines, pos, size) -> str:
    """Tiêu đề (đoán) của hộp có nút ở `pos`, chỉ để ghi nhật ký máy: dòng chữ trên cùng nằm thẳng hàng dọc với nút. Không bao giờ là dòng có thể
    lộ tài khoản (_safe_name, User ID)."""
    tol = max(40.0, 0.06 * (size or 0))
    ups = [ln for ln in lines or [] if float(ln["y"]) < pos[1] and abs(float(ln["x"]) - pos[0]) <= tol
           and sum(ch.isalpha() for ch in str(ln.get("text") or "")) >= 3 and _safe_name(ln.get("text")) and "user id" not in norm_text(ln.get("text"))]
    return str(min(ups, key=lambda ln: float(ln["y"])).get("text"))[:60] if ups else ""


def apply_rules(nav, abort=None, only=None):
    """LUẬT LUÔN BẬT của kịch bản đang chạy (`nav.rules` — bộ chạy gắn vào lúc chạy thật): nhìn màn hình MỘT lần; luật ĐẦU TIÊN khớp —
    thấy chữ của luật VÀ thấy nút của luật (trọn dòng) — thì bấm nút đó (có kiểm lại nút còn ở đó lúc bấm); luật có «rồi chờ» thì chờ nút
    đó hiện (tối đa then_max giây, vd App Store tải xong bản cập nhật) rồi bấm. Trả (đã_làm_gì, lời_báo).
    Mỗi BƯỚC chỉ được luật làm tối đa RULE_MAX lần, đếm chung mọi đường (nav.rules_used — bộ chạy đặt về 0 khi bắt đầu một bước).
    Đang ở bước MUA (nav.buying) thì không làm gì. Lỗi chụp / đọc màn hình = không làm gì (một lần nhìn hỏng, không làm hỏng bước).
    `only`: chỉ xét các luật này (luật `in_nav` của chặng vào gói — clear_stage). Luật `in_nav` không bao giờ là luật luôn bật."""
    rules = only if only is not None else [r for r in (getattr(nav, "rules", None) or []) if not r.get("in_nav")]
    if not rules or getattr(nav, "buying", False):    # đang ở bước MUA (tiền thật): tool không tự bấm gì ngoài bước đã soạn
        return False, ""
    used = getattr(nav, "rules_used", 0) or 0
    if used >= RULE_MAX:
        return False, ""
    try:
        park(nav)
        img = settle(nav, abort)
        img = nav.e.screenshot() if img is None else img
        lines = nav.e.text_lines(img) or []
    except Aborted:
        raise
    except Exception:
        return False, ""
    txt = norm_text(" ".join(str(l.get("text") or "") for l in lines))
    if _guard_ok(nav, img, txt) is not True:       # đoạn an toàn của đơn mà màn hình đang ở tài khoản ĐÃ đăng nhập (hay không đọc được) → không bấm
        return False, ""
    for r in rules:
        if not any(text_has(txt, a) for a in r["alts"]):
            continue
        pos = _button_at(lines, r["tap_alts"])
        if r.get("check_alts") or (not pos and r.get("scroll")):
            # nút nằm cuối nội dung dài của hộp / phải tích ô trước: lướt TRONG hộp tìm nút [, tích ô] rồi bấm (scroll_tap — không bao giờ ở
            # giai đoạn mua). Có ô tích thì LUÔN đi đường này (nút còn xám thì bấm cũng không ăn)
            nav.rules_used = used + 1
            ok, why, acted = scroll_tap(nav, r["alts"], r["tap_alts"], r["scroll"] or "up", r["scroll_max"] if r.get("scroll") else 0, abort,
                                        check_alts=r.get("check_alts"), retry=r.get("tap_retry", CHECK_RETRY_DEFAULT))
            if not ok:
                return acted, "luật %s: %s" % (r["label"], why)
        elif not pos:
            continue
        else:
            nav.rules_used = used + 1
            ok, why, acted = _tap(nav, pos[0], pos[1], verify=_line_still(nav, r["tap_alts"], pos), abort=abort)
            if not ok:
                return acted, "luật %s: chưa bấm được — %s" % (r["label"], why)
            if only is not None and not r["then_alts"]:
                title = _box_title(lines, pos, img.shape[1] if hasattr(img, "shape") else 0)
                return True, "đã bấm «%s» (hộp «%s»)" % (r["tap_alts"][0], title or "không đọc rõ tiêu đề")
        if not r["then_alts"]:
            return True, "luật %s" % r["label"]
        rule_note(nav, "luật %s: đã bấm, đang chờ nút cuối (tối đa %ds)…" % (r["label"], int(r["then_max"])))
        park(nav)                                     # nút cuối hay hiện đúng chỗ vừa bấm — con trỏ đừng che nó
        end = time.time() + r["then_max"]
        while True:
            _sleep(2.0, abort)
            try:
                img = nav.e.screenshot()
                lines = nav.e.text_lines(img) or []
            except Aborted:
                raise
            except Exception:
                lines, img = [], None                 # một lần nhìn hỏng: nhìn lại tới hết giờ
            allow = _guard_ok(nav, img, norm_text(" ".join(str(l.get("text") or "") for l in lines))) if img is not None else None
            if allow is False:
                # trong lúc chờ, game đã vào một tài khoản (vd đăng xuất hỏng ở đơn trước) → KHÔNG bấm tiếp
                return True, "luật %s — thôi chờ: màn hình đã vào một tài khoản, không bấm tiếp" % r["label"]
            pos = _button_at(lines, r["then_alts"]) if allow else None   # không đọc được để biết → lần này không bấm, nhìn lại
            if pos:
                ok, why, _ = _tap(nav, pos[0], pos[1], verify=_line_still(nav, r["then_alts"], pos), abort=abort)
                return True, "luật %s%s" % (r["label"], "" if ok else " — bấm nút cuối chưa được: %s" % why)
            if time.time() >= end:
                return True, "luật %s — chờ %ds chưa thấy nút cuối" % (r["label"], int(r["then_max"]))
    return False, ""


def _guard_ok(nav, img, lines_text: str):
    """Rào chắn của đoạn an toàn (nav.rules_guard — xem rules_on) cho phép bấm không: True = cho · False = KHÔNG (màn hình đang ở tài
    khoản đã đăng nhập) · None = không đọc được để biết (bên gọi KHÔNG bấm; đang chờ thì nhìn lại). Đọc ĐỦ chữ như bộ nhận diện «đăng nhập
    thành công» (read_text: Vision + tesseract) cộng chữ theo dòng. Không có rào chắn → True."""
    guard = getattr(nav, "rules_guard", None)
    if guard is None:
        return True
    try:
        full = norm_text(nav.e.read_text(img))
    except Aborted:
        raise
    except Exception:
        return None
    try:
        return bool(guard(full + " " + lines_text))
    except Exception:
        return None


# «Banner đóng đến khi thấy chữ Shop» (chủ dự án chốt 2026-12-30): KHÔNG giới hạn số banner mỗi bước — đêm 29-12 màn Home có 3 banner sự kiện hiện
# NỐI NHAU, giới hạn 2 cái cũ làm đơn treo. Hai điểm dừng thay cho nó: tổng thời gian (BANNER_TIME) và «bấm mà màn không đổi» (BANNER_STUCK).
BANNER_TIME = 180.0        # giây: một bước được đóng banner trong tổng cộng chừng này, tính từ banner ĐẦU TIÊN của bước. Xét TRƯỚC mỗi lần đóng — cú đưa con
                           # trỏ đang chạy dở không bị cắt ngang
BANNER_STUCK = 3           # bấm nút đóng chừng này lần liền mà màn hình vẫn y nguyên → coi là không đóng được, không bấm nữa
BANNER_SOON = 3.0          # giây: đang chờ chữ của bước mà nút đóng nằm yên MỘT chỗ chừng này (ở MỌI lần nhìn) → thôi chờ, đóng banner ngay (BannerWatch)
BANNER_TEXTS = ("Continue",)   # banner không có nút X: nút chữ (TRỌN dòng) bấm để đi tiếp — chủ dự án chốt 2026-12-21 («X góc trên phải hoặc Continue»)
CASE_X_NEAR = 25           # px: chỗ bấm khai tay của một trường hợp («Limited Draw» → (1278, 55)) cách tâm nút X nhận được không quá chừng này = chính nút đó
BANNER_RECHECK = 0.6       # giây: nhìn LẦN HAI sau chừng này để chắc nút X đứng yên đúng chỗ (banner đang trượt vào thì chưa bấm)


def _banner_reset(nav):
    """Bắt đầu một BƯỚC mới: xoá sổ «tự đóng banner» của bước trước."""
    nav.banners_used = 0                                # số lần đã đưa con trỏ tới nút đóng (kể cả lần không bấm được)
    nav.banner_taps = nav.banners_closed = 0            # đã (có thể) bấm tới máy / đã bấm đóng thật
    nav.banner_t0 = None                                # lúc nhận ra banner đầu tiên của bước (BANNER_TIME)
    nav.banner_stop = ""                                # vì sao thôi đóng banner (hết giờ / bấm không đóng) — vào lời báo hỏng của bước
    nav._banner_last = None                             # cú bấm đóng gần nhất: (ảnh, chỗ, số lần liền trên CHÍNH banner đó, mấy lần đã tính vào
                                                        # banners_closed) — nhận ra «bấm mà màn không đổi»
    nav._banner_cut = False                             # bước vừa thôi chờ sớm vì banner (_exec_watched)


def _banner_timeup(nav) -> bool:
    t0 = getattr(nav, "banner_t0", None)
    return t0 is not None and time.time() - t0 >= BANNER_TIME


def _banner_button(nav, img):
    """Nút đóng banner nhận được CHẮC CHẮN trên ảnh `img`: ((x, y), là_nút_X) — nút X góc trên-phải (closebtn) trước, không có thì nút chữ trọn
    dòng BANNER_TEXTS. Không có → None (vd màn đang tải: không X, không «Continue»)."""
    import closebtn
    pos = closebtn.find(img)
    if pos is not None:
        return pos, True
    pos = _button_at(nav.e.text_lines(img) or [], BANNER_TEXTS)
    return None if pos is None else (pos, False)


def _banner_label(pos, is_x: bool) -> str:
    return "nút X (%d, %d)" % tuple(pos) if is_x else "«%s»" % "|".join(BANNER_TEXTS)


class BannerWatch:
    """Canh banner trong lúc một bước đang CHỜ chữ (_find_wait / «chờ chữ»): banner nằm yên che màn hình thì chờ hết giờ của bước là phí (mỗi banner
    ~10 giây). Chỉ kết luận «bị che» khi nút đóng nhận được chắc chắn (_banner_button) nằm ở CÙNG một chỗ qua mọi lần nhìn trong BANNER_SOON giây mà
    chữ của bước vẫn không thấy. Màn đang tải không có nút đóng nên không bao giờ bị cắt. Ở đây KHÔNG bấm gì — close_banner nhận lại nút từ đầu rồi
    mới bấm; nó không bấm thì bước được làm lại với đủ thời gian chờ (retry_with_rules): không bước nào hỏng sớm hơn vì lớp canh này."""

    def __init__(self, nav):
        self.nav, self.at, self.since, self.cut = nav, None, 0.0, False

    def active(self) -> bool:
        """Đang được canh không: chặng có bật tự đóng banner, không phải giai đoạn mua, bước chưa hết giờ đóng banner. Bên gọi phải hỏi TRƯỚC khi chụp
        thêm ảnh cho `covered` — chặng khác không được có thêm lần chụp nào."""
        return bool(getattr(self.nav, "close_banners", False)) and not money(self.nav) and not _banner_timeup(self.nav)

    def covered(self, img) -> bool:
        """Lần nhìn này (ảnh `img`, không thấy chữ của bước) đã đủ để thôi chờ chưa."""
        nav = self.nav
        if not self.active():
            return False
        import closebtn
        try:
            hit = _banner_button(nav, img)
        except Aborted:
            raise
        except Exception:
            hit = None                                  # một lần nhìn hỏng: tính như không thấy, đếm lại từ đầu
        now = time.time()
        if hit is None or self.at is None or hit[1] != self.at[1] or \
                any(abs(a - b) > closebtn.SAME_SPOT for a, b in zip(hit[0], self.at[0])):
            self.at, self.since = hit, now
            return False
        self.cut = now - self.since >= BANNER_SOON
        return self.cut

    def why(self, label: str) -> str:
        return "chưa thấy chữ «%s» — banner đang che (%s), thôi chờ để đóng nó trước" % (label, _banner_label(*self.at))


def _exec_watched(nav, st: dict, vars: dict, abort=None):
    """exec_step có canh banner (BannerWatch). CHỈ dùng ở nơi mà bước hỏng thì chắc chắn tới retry_with_rules. nav._banner_cut = bước vừa rồi thôi chờ
    sớm vì banner."""
    watch = nav._banner_watch = BannerWatch(nav)
    try:
        return exec_step(nav, st, vars, abort)
    finally:
        nav._banner_watch = None
        nav._banner_cut = watch.cut


def close_banner(nav, abort=None):
    """TỰ ĐÓNG MỘT BANNER đang che màn hình — chỉ khi bộ chạy BẬT (nav.close_banners, xem banners_on: JobFlow bật quanh chặng «vào danh sách
    gói» của đơn) và KHÔNG ở giai đoạn mua (money). Gọi khi bước vừa hỏng mà chưa đụng gì vào máy (retry_with_rules) hoặc màn hình khác
    ảnh mẫu (screen_gate): banner gói / sự kiện lúc có lúc không, chữ mỗi lần một khác, hay trượt vào SAU khi bước trước đã thấy màn hình
    đích (đơn thật NG261221B1AE3) — khai từng banner trong kịch bản không bao giờ đủ.
    Cách làm: nhìn màn hình đứng yên → nút X ở góc trên-phải (closebtn — nhận bằng hình, lọc chặt) thấy ở CÙNG chỗ trên hai ảnh cách nhau
    BANNER_RECHECK giây → bấm (lúc con trỏ tới nơi kiểm lại nút X vẫn ở đó). Không có X → nút chữ trọn dòng «Continue» → bấm (kiểm lại chữ).
    Không thấy gì chắc chắn → không bấm. Banner hiện nối nhau: bên gọi làm lại bước rồi gọi lại hàm này, tới khi thấy chữ bước cần — không giới hạn số
    banner; dừng khi quá BANNER_TIME giây kể từ banner đầu của bước, hoặc bấm BANNER_STUCK lần liền mà màn hình vẫn y nguyên (lý do ở
    nav.banner_stop). Trả (đã_làm_gì, lời_báo) như apply_rules."""
    if not getattr(nav, "close_banners", False) or money(nav):
        return False, ""
    nav.banner_stop = ""
    if _banner_timeup(nav):
        nav.banner_stop = "đã đóng banner quá %d giây ở bước này (%d lần) — thôi đóng" % (int(BANNER_TIME), getattr(nav, "banners_used", 0) or 0)
        return False, "đóng banner: " + nav.banner_stop
    import closebtn
    try:
        park(nav)
        img = settle(nav, abort)
        img = nav.e.screenshot() if img is None else img
        hit = _banner_button(nav, img)
        if hit is None:
            return False, ""
        pos, is_x = hit
        label = _banner_label(pos, is_x)
        if getattr(nav, "banner_t0", None) is None:
            nav.banner_t0 = time.time()
        _sleep(BANNER_RECHECK, abort)                   # nút phải còn ĐÚNG chỗ ở lần nhìn thứ hai (màn chưa đứng yên thì chưa bấm)
        seen = nav.e.screenshot()
        if is_x:
            if not closebtn.still_at(seen, pos):
                return False, "thấy nút X ở (%d, %d) nhưng chưa đứng yên — chưa bấm" % pos
            verify = _x_still_there(nav, seen, pos)
        else:
            again = _button_at(nav.e.text_lines(seen) or [], BANNER_TEXTS)
            if again is None or abs(again[0] - pos[0]) > closebtn.SAME_SPOT or abs(again[1] - pos[1]) > closebtn.SAME_SPOT:
                return False, "thấy nút «%s» nhưng chưa đứng yên — chưa bấm" % "|".join(BANNER_TEXTS)
            verify = _still_there(nav, list(BANNER_TEXTS), pos)
        # Cú bấm trước vào đúng chỗ này mà màn hình vẫn y nguyên (trừ chỗ con trỏ) = vẫn CHÍNH banner đó. So bằng hình, không theo chỗ của nút: các
        # banner khác nhau hiện nối nhau đều có nút X ở cùng một chỗ.
        last, times = getattr(nav, "_banner_last", None), 0
        if last is not None and all(abs(a - b) <= closebtn.SAME_SPOT for a, b in zip(last[1], pos)) and \
                closebtn.same_except(last[0], seen, pos, _pointer_reach(nav, seen), closebtn.STUCK_DIFF, closebtn.STUCK_SAME):
            times = last[2]
        if times >= BANNER_STUCK:
            nav.banners_closed = max(0, (getattr(nav, "banners_closed", 0) or 0) - last[3])   # các cú bấm đó không đóng được gì (xem run_steps)
            nav._banner_last = last[:3] + (0,)          # (đã trừ — gặp lại lần nữa thì không trừ hai lần)
            nav.banner_stop = "bấm %s %d lần mà màn hình không đổi — banner không đóng được, thôi bấm" % (label, times)
            return False, "đóng banner: " + nav.banner_stop
    except Aborted:
        raise
    except Exception:
        return False, ""                                # một lần nhìn hỏng: không bấm gì, bước báo hỏng như thường
    if abort and abort():                               # bấm «Dừng» trong lúc nhìn → không bấm nữa
        raise Aborted()
    nav.banners_used = (getattr(nav, "banners_used", 0) or 0) + 1
    ok, why, acted = _tap(nav, pos[0], pos[1], verify=verify, abort=abort)
    if acted:                                           # cú bấm (có thể) đã tới máy — run_steps tính vào «đã đụng máy»
        nav.banner_taps = (getattr(nav, "banner_taps", 0) or 0) + 1
        nav._banner_last = (seen, pos, times + 1, (last[3] if times else 0) + (1 if ok else 0))
    if ok:                                             # đã BẤM ĐÓNG thật (không chỉ định bấm) — run_steps dùng để bấm lại bước trước
        nav.banners_closed = (getattr(nav, "banners_closed", 0) or 0) + 1
    if not ok:
        if not acted and _banner_gone(nav, label):
            # chưa bấm gì (con trỏ tới nơi thì nút đã không còn) mà banner đã TỰ đóng → làm lại bước được (bước chưa đụng máy)
            return True, "đóng banner: %s đã tự biến mất trước khi bấm" % label
        return acted, "đóng banner: chưa bấm được %s — %s" % (label, why)
    return True, "đóng banner: đã bấm %s" % label


def _rewind_ok(st: dict, vars: dict) -> bool:
    """Bước trước có được BẤM LẠI sau khi đóng banner không (run_steps): chỉ «bấm vào chữ» thường — không phải ô gói (bấm nhầm ô là nhầm
    gói), không có {{biến}} (tài khoản / mã…), không phải bước «bỏ qua nếu lỗi». Bấm lại tìm lại chữ trên màn hình hiện tại: chữ không còn
    (màn đã đi tiếp) thì không bấm gì."""
    try:
        return (st.get("type") == "tap_text" and not st.get("optional") and not PLACEHOLDER.search(str(st.get("text") or ""))
                and not card_opts(st, vars))
    except Exception:
        return False


def _pointer_reach(nav, img) -> float:
    """Bán kính quanh nút mà con trỏ đang đè có thể phủ: con trỏ có viền (tới 1,75 × D/2) + tâm đo lệch (tol 12 px mỗi trục)."""
    try:
        D = float(nav.e.pointer_size(img))
    except Exception:
        D = 38.0
    return 0.875 * D + 17


def _x_still_there(nav, seen, pos):
    """Hàm kiểm lúc con trỏ tới nút X: nhận lại được nút X đúng chỗ → còn. Không nhận được vì CON TRỎ ĐÈ lên chính nút (Nav không vá được
    chỗ con trỏ trên ảnh — nền chuyển động) → so CẢ màn hình (trừ chỗ con trỏ) với ảnh lúc thấy nút đứng yên: không đổi gì = banner vẫn nằm
    yên đó → còn. Banner đã đi / màn hình đã đổi → khác → không bấm."""
    import closebtn
    try:
        D = float(nav.e.pointer_size(seen))
    except Exception:
        D = 38.0
    r_excl = _pointer_reach(nav, seen)

    def check(im) -> bool:
        # (đầy đủ: cả màn hình gần như không đổi VÀ vành sát quanh nút — ngay ngoài chỗ con trỏ — y như cũ: banner quanh nút X còn nguyên)
        return closebtn.still_at(im, pos) or (closebtn.same_except(seen, im, pos, r_excl)
                                              and closebtn.same_ring(seen, im, pos, r_excl, r_excl + 0.8 * D))
    return check


def _banner_gone(nav, label) -> bool:
    """Sau lần bấm KHÔNG thành (chưa có cú bấm nào): màn hình không còn nút X / «Continue» nào nữa = banner đã tự đóng."""
    import closebtn
    try:
        park(nav)                                       # con trỏ vừa đưa tới nút — cất đi kẻo nó che nút X, nhận nhầm là «đã biến mất»
        img = nav.e.screenshot()
        if label.startswith("nút X"):
            return closebtn.find(img) is None
        return _button_at(nav.e.text_lines(img) or [], BANNER_TEXTS) is None
    except Aborted:
        raise
    except Exception:
        return False


class banners_on:
    """Bật «tự đóng banner» (close_banner) trong một đoạn — JobFlow bật quanh chặng «vào danh sách gói» của đơn (sau khi đăng nhập, trước
    giai đoạn mua). Ra khỏi đoạn — kể cả vì lỗi — thì trả như cũ."""

    def __init__(self, nav):
        self.nav = nav

    def __enter__(self):
        self.saved = getattr(self.nav, "close_banners", False)
        try:
            self.nav.close_banners = True
        except Exception:
            pass
        return self

    def __exit__(self, *exc):
        try:
            self.nav.close_banners = self.saved
        except Exception:
            pass
        return False


def _rescue(nav, abort=None):
    """Một lần «cứu» màn hình trước khi làm lại bước: luật luôn bật của kịch bản trước, không khớp luật nào thì tự đóng banner (khi bật).
    Chặng «vào gói» của đơn: luật `in_nav` (nút «OK» — stage_on) trước hết. Trả (đã_làm_gì, lời_báo)."""
    fired0, note0 = clear_stage(nav, abort)
    if fired0:
        return fired0, note0
    fired, note = apply_rules(nav, abort)
    if fired:
        return fired, note
    fired2, note2 = close_banner(nav, abort)
    return fired2, "; ".join(n for n in (note0, note, note2) if n)


AI_STEP_TYPES = ("tap_text", "tap_if", "wait_text", "assert_text", "hold_text")   # bước hỏng loại này mới hỏi AI cứu (xem ai_rescue)
AI_REPEAT_SAFE = ("tap_if", "wait_text", "assert_text")   # bước làm lại được dù đã bấm (bấm lại hộp thoại / chỉ nhìn) — các bước khác chỉ khi CHƯA đụng
AI_STEP_TRIES = 2          # một bước hỏng được hỏi AI tối đa chừng này lần (mỗi lần hỏi đều tốn tiền)
AI_WATCH_MAX = 2           # bước đang CHỜ có «ai_after» được hỏi AI tối đa chừng này lần (xem AiWatch)
AI_WATCH_GAP = 15.0        # … hai lần hỏi cách nhau ít nhất chừng này giây
AI_WATCH_GRACE = 15.0      # AI vừa xử lý (đóng hộp thoại / bảo «đang tải») lúc bước sắp hết giờ → bước được chờ thêm chừng này giây
AI_WATCH_LIMIT = 600.0     # trần của trường `ai_after`


class AiWatch:
    """«HỎI AI SỚM» cho một bước đang CHỜ (trường `ai_after` của bước — số giây; trống / 0 = không): chờ quá ngần ấy giây mà chưa thấy thứ
    bước cần thì nhờ AI xem màn hình có gì đang CHE (hộp thoại lạ, quảng cáo) để đóng — không đợi bước hết giờ rồi mới cứu (ai_rescue).
    Dùng cho màn hình mở game: hộp thoại hiện ngẫu nhiên, lúc có lúc không, mỗi máy mỗi khác; hộp đã biết thì khai trong bước / luật luôn
    bật (không tốn tiền AI), thứ CHƯA biết mới tới AI.
    Tới hạn thì «luật luôn bật» của kịch bản thử TRƯỚC (kể cả khi máy chưa cấu hình AI); không khớp luật nào mới hỏi AI — chỉ khi máy có
    `nav.step_helper` (AI đã cấu hình; với máy nhận đơn bộ đó tự từ chối ngoài đoạn an toàn của đơn). Không bao giờ ở giai đoạn MUA. AI chỉ được đóng thứ đang che hoặc bảo «đang tải» (không có nút nào của bước để bấm thay). Tối đa
    AI_WATCH_MAX lần mỗi bước, cách nhau AI_WATCH_GAP giây."""

    def __init__(self, nav, tmpl):
        try:
            self.after = max(0.0, min(float(tmpl.get("ai_after") or 0), AI_WATCH_LIMIT))
        except (TypeError, ValueError):
            raise ConfigError("«chờ quá … giây thì hỏi AI» phải là số giây")
        # Sổ của BƯỚC đang chạy (nav._ai_watch = (bước, số lần đã hỏi, có cú bấm không rõ) — bộ chạy xoá khi sang bước mới): bước được làm
        # lại (luật luôn bật vừa cứu) không hỏi lại từ đầu, và ai_rescue biết bước này đã hỏi AI mấy lần.
        rec = getattr(nav, "_ai_watch", None)
        self.nav, self.tmpl = nav, tmpl
        self.asked = rec[1] if rec and rec[0] is tmpl else 0      # (so CHÍNH đối tượng bước — không so id: dict tạm hay trùng địa chỉ)
        self.t0 = time.time()
        self.next = self.t0 + self.after

    def due(self) -> bool:
        """Tới lượt xem lại màn hình chưa (luật luôn bật trước, AI sau)? Không phụ thuộc máy có AI hay không: luật vẫn phải chạy."""
        return bool(self.after) and time.time() >= self.next and not money(self.nav)

    def can_ask(self) -> bool:
        """Còn được hỏi AI không: máy có AI (nav.step_helper) và chưa hết AI_WATCH_MAX lần của bước."""
        return self.asked < AI_WATCH_MAX and getattr(self.nav, "step_helper", None) is not None

    def later(self):
        """Lần này không làm gì được (luật không khớp, AI không có / hết lượt) → AI_WATCH_GAP giây nữa xem lại."""
        self.next = time.time() + AI_WATCH_GAP

    def rules_first(self, abort=None) -> bool:
        """Trước khi hỏi AI: cho «luật luôn bật» của kịch bản thử MỘT lần (hộp thoại đã biết — «Update Available», Game Center… — luật bấm,
        không tốn tiền AI). Luật làm được → True (bước chờ tiếp, lần hỏi AI lùi lại AI_WATCH_GAP giây). Trong ngân sách RULE_MAX của bước."""
        fired, note = apply_rules(self.nav, abort)
        if note:
            rule_note(self.nav, note + (" — chờ tiếp" if fired else ""))
        if fired:
            self.next = time.time() + AI_WATCH_GAP
        return bool(fired)

    def ask(self, why: str):
        """Hỏi AI một lần. Trả (kind, lời) như aiscreen.rescue: «cleared» (đã đóng thứ che / đã chờ màn hình tải) · «unsure» (cú bấm theo AI
        không rõ đã tới máy chưa) · None (AI không làm gì)."""
        self.asked += 1
        kind = None
        try:
            kind, note = self.nav.step_helper(self.tmpl, why, [])
        finally:
            self.next = time.time() + AI_WATCH_GAP
            try:
                self.nav._ai_watch = (self.tmpl, self.asked, kind == "unsure")
            except Exception:
                pass
        return kind, note

    def restart(self):
        """Bước vừa TỰ xử lý được một hộp thoại đã khai → tính lại hạn hỏi AI từ lúc này (đừng hỏi ngay lần nhìn kế chỉ vì bước chạy đã lâu)."""
        self.next = max(self.next, time.time() + self.after)


def ai_targets(st: dict, vars: dict) -> list:
    """Chữ của nút bước `st` muốn BẤM — AI được bấm thay bước đúng nút có chữ đó (aiscreen.rescue). [] = không cho AI bấm thay: bước chỉ
    nhìn / chờ chữ, bấm GIỮ (cú chạm thường không thay được), «bấm chữ A trong ô có chữ B» (ô gói — bấm nhầm ô là nhầm gói).
    Chữ có {{biến}} (tên tài khoản, mã…) không bao giờ được đưa cho AI — bỏ ra."""
    t = st.get("type")
    try:
        if t == "tap_text" and not card_opts(st, vars) and not is_sheet(st) and not PLACEHOLDER.search(str(st.get("text") or "")):
            return alternatives(str(st.get("text") or ""))
        if t == "tap_if":
            raw = st.get("cases") if isinstance(st.get("cases"), list) and st.get("cases") else [st]
            # (trường hợp `exact` — chữ nút là chuỗi con của nút khác, vd «Show» / «Don't Show» — không giao cho AI bấm thay)
            # (… và trường hợp phải TÍCH Ô trước khi nút bấm được — `check`)
            return [a for c, r in zip(if_cases(st, vars), raw) if not c["key"] and not c["at"] and not c["exact"] and not c["check"]
                    and not PLACEHOLDER.search(str(r.get("tap") or "") or str(r.get("text") or "")) for a in c["tap_alts"]]
    except Exception:
        return []
    return []


def ai_rescue(nav, st: dict, vars: dict, abort, why, acted):
    """Bước `st` vẫn HỎNG sau luật luôn bật: máy có `nav.step_helper` (bộ chạy gắn vào khi AI đã cấu hình — runner._step_helper) thì hỏi AI
    xem màn hình: AI bấm thay đúng nút của bước («bấm chữ»: thế là xong bước), hoặc đóng quảng cáo / hộp thông báo đang che / chờ màn hình
    tải — rồi kiểm màn hình và LÀM LẠI bước. Không bao giờ trong giai đoạn MUA (nav.buying), bước «bỏ qua nếu lỗi», bước gõ / bấm toạ độ.
    Bước đã đụng vào máy chỉ làm lại khi lặp lại vô hại (AI_REPEAT_SAFE). Trả (ok, why, acted, đã_dùng_AI)."""
    helper = getattr(nav, "step_helper", None)
    t = st.get("type")
    if helper is None or getattr(nav, "buying", False) or st.get("optional") or t not in AI_STEP_TYPES:
        return False, why, acted, False
    if acted and t not in AI_REPEAT_SAFE:
        return False, why, acted, False
    targets = ai_targets(st, vars)
    used = False
    # «Hỏi AI sớm» của chính bước này (AiWatch) tính chung ngân sách: đã hỏi mấy lần lúc chờ thì bớt ngần ấy lần ở đây; đã có cú bấm theo AI
    # không rõ tới máy chưa → không hỏi / bấm thêm gì nữa.
    def book():
        rec = getattr(nav, "_ai_watch", None)
        return (rec[1], rec[2]) if rec and rec[0] is st else (0, False)
    try:
        while True:
            # Đọc lại sổ MỖI vòng: bước vừa được làm lại có thể đã tự hỏi AI trong lúc chờ (AiWatch).
            asked, unsure = book()
            if unsure:                                    # đã có cú bấm theo AI không rõ tới máy chưa → không hỏi / bấm thêm gì nữa
                return False, why, True, used
            if asked >= AI_STEP_TRIES:
                break
            kind, note = helper(st, observed_why(st, why), targets)
            try:
                nav._ai_watch = (st, asked + 1, kind == "unsure")
            except Exception:
                pass
            if kind == "unsure":                          # cú bấm theo AI có thể đã tới máy → tính là đã đụng, không làm lại bước
                return False, "%s (AI: %s)" % (why, note), True, True
            if not kind:
                if used:
                    why = "%s (AI: %s)" % (why, note) if note else why
                break
            used, acted = True, True
            if kind == "target" and t == "tap_text":
                return True, "AI bấm thay: %s" % note, True, True
            seen, gwhy = screen_gate(nav, st, abort)
            if not seen:
                return False, gwhy, True, True
            ok, why, acted2 = exec_step(nav, st, vars, abort)
            if ok:
                return True, ("%s (sau khi AI xử lý)" % why) if why else "làm lại được sau khi AI xử lý", True, True
            if acted2 and t not in AI_REPEAT_SAFE:
                break
        return False, why, acted, used
    finally:
        try:
            nav._ai_watch = None          # sổ chỉ sống trong MỘT bước: nơi gọi không tự xoá (Setup / Con trỏ) cũng không mang sang bước sau
        except Exception:
            pass


def retry_with_rules(nav, st: dict, vars: dict, abort, ok, why, acted, say=None, ai=True):
    """Bước `st` vừa KHÔNG làm được: nếu nó CHƯA đụng gì vào máy (acted False — bước nhìn không thấy thứ cần tìm, chờ chữ hết giờ…) thì thử
    luật luôn bật; luật làm được → kiểm lại màn hình (ảnh mẫu) rồi làm lại bước. Bước có thể đã chạy (bấm / gõ dở) thì KHÔNG làm lại —
    gửi lại có thể thành bấm đôi / gõ đôi mật khẩu. Vẫn hỏng → hỏi AI cứu (ai_rescue — khi máy có nav.step_helper). Trong ngân sách RULE_MAX của bước. `say(lời)`: ghi thêm (ngoài nhật ký máy).
    Banner (close_banner — chỉ chặng bật banners_on) hiện nối nhau: đóng cái nào làm lại bước cái đó, tới khi thấy chữ bước cần (BANNER_TIME / BANNER_STUCK).
    `ai=False`: không hỏi AI. Trả (ok, why, acted, đã_dùng_luật)."""
    used = False
    # Chặng «vào gói»: bước lặp lại vô hại (AI_REPEAT_SAFE — vd «nếu thấy…» đã đóng một banner rồi hộp «OK» hiện che hết màn tới hết giờ) được luật
    # `in_nav` cứu cả khi ĐÃ đụng máy; các bước khác (và mọi luật khác) vẫn chỉ khi chưa đụng.
    again = bool(getattr(nav, "stage_rules", None)) and st.get("type") in AI_REPEAT_SAFE
    while not ok and (not acted or again):
        cut, nav._banner_cut = getattr(nav, "_banner_cut", False), False            # bước thôi chờ sớm vì thấy banner (BannerWatch)?
        fired, note = clear_stage(nav, abort) if acted else _rescue(nav, abort)     # luật luôn bật; không khớp luật thì tự đóng banner (close_banner)
        if not fired:
            if note:
                rule_note(nav, note)
            if not cut:
                break
            # Thôi chờ sớm mà rốt cuộc không đóng được gì (banner tự đi, chưa đứng yên, bấm không đóng…): bước chưa được chờ đủ giờ của nó → làm lại
            # với ĐỦ thời gian chờ (không canh banner) rồi mới xét tiếp
            ok, why, acted = exec_step(nav, st, vars, abort)
            continue
        used = True
        rule_note(nav, note + " — làm lại bước")
        if say:
            say(note)
        seen, gwhy = screen_gate(nav, st, abort)
        if not seen:
            return False, gwhy, acted, used
        ok, why, acted = _exec_watched(nav, st, vars, abort)
    if not ok and ai:                                 # luật không cứu được → hỏi AI (khi đã cấu hình — xem ai_rescue)
        ok, why, acted, asked = ai_rescue(nav, st, vars, abort, why, acted)
        used = used or asked
    if not ok and getattr(nav, "banner_stop", ""):    # nói rõ vì sao thôi đóng banner trong chính lời báo hỏng của bước
        why = "%s (%s)" % (why, nav.banner_stop)
    return ok, why, acted, used


class rules_on:
    """Bật «luật luôn bật» của kịch bản NHẬN ĐƠN (nav.order_rules) trong một đoạn AN TOÀN — chưa đụng tài khoản của khách: kiểm game trước
    khi nhận đơn, đoạn mở game của giai đoạn đăng nhập (tắt lại ngay trước khi gõ tài khoản — xem JobFlow). `guard(chữ_màn_hình)` trả False
    → luật không bấm gì (JobFlow: màn hình khớp luật «đăng nhập thành công» của pool = đang ở tài khoản của ai đó). Ra khỏi đoạn — kể cả vì
    lỗi — thì trả như cũ."""

    def __init__(self, nav, guard=None):
        self.nav, self.guard = nav, guard

    def __enter__(self):
        self.saved = getattr(self.nav, "rules", None)
        self.saved_guard = getattr(self.nav, "rules_guard", None)
        try:
            self.nav.rules = getattr(self.nav, "order_rules", None) or self.saved
            self.nav.rules_guard = self.guard
        except Exception:
            pass
        return self

    def __exit__(self, *exc):
        try:
            self.nav.rules, self.nav.rules_guard = self.saved, self.saved_guard
        except Exception:
            pass
        return False


def capture_screen(nav):
    """ẢNH MẪU của màn hình đang hiện (cho bước sắp làm): đưa con trỏ ra góc (không che chữ), chụp + đọc chữ HAI lần cách nhau một nhịp,
    chỉ giữ chữ thấy ở cả hai lần (xem screencheck.capture)."""
    import screencheck
    park(nav)
    time.sleep(0.3)
    img = nav.e.screenshot()
    lines = nav.e.text_lines(img)
    time.sleep(0.5)
    return screencheck.capture(img, lines, nav.e.text_lines(nav.e.screenshot()))


def _screen_matches(nav, step: dict) -> bool:
    """Nhìn MỘT lần: màn hình đang khớp ảnh mẫu của bước (bước không có ảnh mẫu → True)? Không luật, không AI, không tạm dừng máy — dùng khi
    làm lại bước sau khi đóng banner (run_steps): không khớp thì thôi làm lại. Lỗi chụp / đọc → False."""
    import screencheck
    if not screencheck.wants_check(step):
        return True
    try:
        park(nav)
        shot = nav.e.screenshot()
        return bool(screencheck.score(step["screen"], shot, nav.e.text_lines(shot)).get("ok"))
    except Aborted:
        raise
    except Exception:
        return False


def screen_gate(nav, step: dict, abort=None, rules_left=RULE_MAX):
    """KIỂM MÀN HÌNH trước khi làm bước (chỉ bước thao tác có ảnh mẫu — xem screencheck.wants_check). Trả (ok, lý do).
    • Khớp ảnh mẫu (ngay, hoặc trong SCREEN_WAIT giây) → (True, "").
    • Vẫn khác: bước «bỏ qua nếu lỗi» → (False, lý do) để bên gọi bỏ qua bước (không tạm dừng máy vì một bước được phép bỏ qua).
      Máy có `nav.screen_helper` (bộ chạy gắn vào khi chạy thật: hỏi AI xử lý quảng cáo, không được thì TẠM DỪNG MÁY chờ admin bấm
      Tiếp tục) thì giao cho nó — nó trả (ok, lý do). Không có (chạy thử, AI / dòng lệnh điều khiển) → (False, lý do): không làm bước.
    • Chụp / đọc chữ lỗi giữa chừng: tính là một lần nhìn hỏng, nhìn lại tới hết thời gian chờ (không làm hỏng cả lượt chạy).
    Bị dừng ngay (`abort`) giữa lúc chờ → ném Aborted như mọi bước khác."""
    import screencheck
    if not screencheck.wants_check(step):
        return True, ""
    ref = step["screen"]
    end = time.time() + SCREEN_WAIT
    img, sc, err, parked = None, None, None, False
    while True:
        try:
            shot = nav.e.screenshot()
            cur = screencheck.score(ref, shot, nav.e.text_lines(shot))
            img, sc, err = shot, cur, None
            if cur["ok"]:
                return True, ""
        except Aborted:
            raise
        except Exception as e:
            err = e
        if time.time() >= end:
            break
        if not parked:                              # con trỏ nằm đè lên chữ làm tụt điểm: cất ra góc rồi nhìn lại
            park(nav)
            parked = True
        _sleep(1.0, abort)
    why = screencheck.describe(sc) if sc is not None else "không đọc được màn hình để so với ảnh mẫu (%s)" % (err or "?")
    if rules_left > 0:                              # luật luôn bật của kịch bản thử TRƯỚC (vd hộp «Update Available»), rồi mới hỏi AI / tạm dừng
        tried = getattr(nav, "banners_used", 0) or 0
        fired, note = _rescue(nav, abort)           # (trong ngân sách RULE_MAX của bước — nav.rules_used)
        if fired:
            rule_note(nav, note + " — nhìn lại màn hình")
            # (đóng banner không trừ vào `rules_left`: nó có điểm dừng riêng — BANNER_TIME / BANNER_STUCK, xem close_banner)
            return screen_gate(nav, step, abort, rules_left - (1 if (getattr(nav, "banners_used", 0) or 0) == tried else 0))
        if note:
            rule_note(nav, note)
    helper = getattr(nav, "screen_helper", None)
    if helper is None or step.get("optional"):
        return False, why
    return helper(step, why, img)


def run_steps(nav, steps: list, vars: dict, abort=None, on_step=None):
    """Chạy tuần tự, dừng ở bước lỗi đầu tiên.
    Trả (ok, lý do, chỉ_số_bước_lỗi|None, touched) — touched: đã có thao tác nào (có thể) tới máy chưa."""
    touched = False
    # Chặng «vào gói» (stage_on): `last_tap` = bước «bấm vào chữ» gần nhất đã bấm; `lost` = bước đó khi SAU nó tool phải đóng một hộp «OK» — hộp có thể
    # đã trượt vào đúng lúc bấm và nuốt cú bấm (bước vẫn «xong» mà màn không đi tiếp) → bước sau hỏng thì làm lại từ đó, MỘT lần.
    last_tap = lost = None
    for i, st in enumerate(steps):
        if on_step:
            on_step(i, st)
        nav.rules_used = 0                              # ngân sách «luật luôn bật» của bước này
        _banner_reset(nav)                              # … và «tự đóng banner» (close_banner)
        nav.stage_taps = 0                              # … và luật `in_nav` của chặng vào gói (clear_stage)
        nav._ai_watch = None                            # … và sổ «hỏi AI sớm» của bước (xem AiWatch)
        stage_sweep(nav, abort)                         # (chỉ khi chặng bật stage_on) đóng hộp «OK» đang che TRƯỚC khi làm bước
        seen, why = screen_gate(nav, st, abort)
        touched = touched or bool(getattr(nav, "banner_taps", 0) or nav.stage_taps)      # screen_gate có thể đã bấm đóng banner (close_banner)
        if not seen:                                    # màn hình không phải màn hình của bước này → KHÔNG làm bước (bấm nhầm còn tệ hơn)
            if st.get("optional"):
                continue
            return False, "%s — %s" % (said(st, vars), why), i, touched
        ok, why, acted = _exec_watched(nav, st, vars, abort)
        touched = touched or acted or (ok and st.get("type") in INPUT_TYPES)
        if not ok:                                      # bước không làm được: luật luôn bật của kịch bản «cứu» rồi làm lại bước
            ok, why, acted, used = retry_with_rules(nav, st, vars, abort, ok, why, acted)
            touched = touched or used or acted or (ok and st.get("type") in INPUT_TYPES)
        touched = touched or bool(getattr(nav, "banner_taps", 0) or nav.stage_taps)
        if nav.stage_taps and last_tap is not None:
            lost = last_tap
        if not ok and lost is not None and (not acted or st.get("type") in AI_REPEAT_SAFE) and not money(nav):
            k, lost, last_tap = lost, None, None
            rule_note(nav, "đã đóng hộp «OK» mà bước %d vẫn hỏng — làm lại từ bước %d (cú bấm trước có thể đã rơi vào hộp)" % (i + 1, k + 1))
            for j in range(k, i + 1):                   # bấm lại tìm lại chữ trên màn HIỆN TẠI: màn đã đi tiếp thì không thấy chữ → không bấm gì
                stage_sweep(nav, abort)
                if not _screen_matches(nav, steps[j]):
                    break
                ok, why2, a = exec_step(nav, steps[j], vars, abort)
                touched = touched or a
                if j == i:
                    why, acted = why2, a
                elif not ok and not steps[j].get("optional"):
                    break
                else:
                    ok = False                          # (bước i chưa làm lại xong)
                    _sleep(STEP_GAP, abort)
            nav.banners_closed = 0                      # đã làm lại rồi: không làm lại lần nữa vì banner (ngay dưới)
            if ok and _rewind_ok(st, vars):
                last_tap = i
        elif st.get("type") == "tap_text" and ok and acted:
            last_tap, lost = (i if _rewind_ok(st, vars) else None), None     # cú bấm mới đã chạy: màn đã đi tiếp, không cần làm lại bước cũ
        elif acted and st.get("type") not in AI_REPEAT_SAFE:
            last_tap = lost = None                      # bước khác đã đụng máy (bấm toạ độ, gõ…): không bao giờ làm lại xuyên qua nó
        if (not ok and not acted and i > 0 and getattr(nav, "banners_closed", 0) and _rewind_ok(steps[i - 1], vars)
                and not money(nav)):
            # Đã BẤM ĐÓNG banner ở bước này mà bước vẫn hỏng (và bước này chưa đụng gì vào máy): banner có thể đã trượt vào ĐÚNG lúc bước trước
            # bấm (vd «Shop») — cú bấm rơi vào banner, bước trước vẫn «xong» mà màn hình không đi tiếp. Banner giờ đã đóng → bấm lại bước
            # trước MỘT lần rồi làm lại bước này — mỗi lần đều qua kiểm màn hình (ảnh mẫu) như thường.
            rule_note(nav, "đã đóng banner mà bước %d vẫn hỏng — làm lại bước %d (cú bấm trước có thể đã rơi vào banner)" % (i + 1, i))
            pok, pacted = False, False
            if _screen_matches(nav, steps[i - 1]):     # màn hình không còn là màn của bước trước → thôi (không hỏi AI / không tạm dừng)
                pok, _, pacted = exec_step(nav, steps[i - 1], vars, abort)
            touched = touched or pacted or pok
            if pok:
                _sleep(STEP_GAP, abort)
                if _screen_matches(nav, st):
                    ok, why, acted = _exec_watched(nav, st, vars, abort)
                    if not ok:                          # màn vừa mở lại có banner khác → vẫn đóng tới khi thấy chữ (chung thời gian của bước; không hỏi AI)
                        ok, why, acted, _ = retry_with_rules(nav, st, vars, abort, ok, why, acted, ai=False)
                    touched = touched or acted or bool(nav.banner_taps or nav.stage_taps) or (ok and st.get("type") in INPUT_TYPES)
        if not ok and not st.get("optional"):
            return False, "%s — %s" % (said(st, vars), observed_why(st, why)), i, touched
        _sleep(STEP_GAP, abort)
    return True, "", None, touched
