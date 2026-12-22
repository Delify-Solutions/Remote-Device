#!/usr/bin/env python3
"""
usbheal.py — Windows: TỰ GỠ «Apple Devices mất iPhone» mức 1. Đã gặp nhiều lần trên máy phụ (HANDOFF §6): board ESP32 vẫn nối Bluetooth mà
iPhone biến khỏi USB (không chụp được màn hình). Phần nhận iPhone của app «Apple Devices» (Microsoft Store) là tiến trình
AppleMobileDeviceProcess.exe — dừng nó thì phần khởi động của gói tự chạy lại (không thì tool tự gọi lại — sysinfo.start_apple_service), iPhone
thường hiện lại. Mức 2 (`pnputil /restart-device` cần quyền QUẢN TRỊ) KHÔNG tự làm: chỉ báo cho người vận hành đúng lệnh cần chạy.

An toàn:
  • chỉ Windows; nơi khác không làm gì;
  • chỉ dừng ĐÚNG tiến trình theo tên ảnh `AppleMobileDeviceProcess.exe` (taskkill /IM, khớp nguyên tên) — không đụng tiến trình nào khác;
  • dịch vụ này DÙNG CHUNG cho mọi iPhone của máy tính → bên gọi (runner) chỉ gọi khi máy rảnh (chưa nhận đơn) và không máy nào khác đang
    làm đơn / chạy kịch bản / bị điều khiển tay (`busy`), và chặn mọi máy xin đơn trong lúc gỡ;
  • tối đa MỘT lần mỗi HEAL_EVERY giây cho cả máy tính (mỗi lần dừng là mọi iPhone mất USB vài giây).
"""
from __future__ import annotations
import os, subprocess, threading, time

PROC = "AppleMobileDeviceProcess.exe"
HEAL_EVERY = 600.0          # giây: cả máy tính chỉ thử khởi động lại phần nhận iPhone tối đa một lần mỗi chừng này
PORT_WAIT = 20.0            # chờ phần nhận iPhone nghe lại ở 127.0.0.1:27015
PHONE_WAIT = 30.0           # chờ iPhone hiện lại qua USB sau khi phần nhận iPhone chạy lại
ADMIN_HINT = ("Mở PowerShell bằng quyền QUẢN TRỊ, chạy «pnputil /enum-devices /connected /class USB» để thấy các mã «USB\\VID_05AC&PID_12A8\\…» "
              "của iPhone, rồi «pnputil /restart-device \"<mã đó>\"» (bấm Yes ở hộp UAC), sau đó bấm «Quét board» trong app (hoặc «farm rescan»)")

_lock = threading.Lock()
_last = [0.0]               # lần thử gần nhất (đồng hồ của bên gọi)


def windows() -> bool:
    return os.name == "nt"


def kill(run=subprocess.run) -> tuple:
    """Dừng ĐÚNG tiến trình nhận iPhone của «Apple Devices» theo tên ảnh. (True, lời) khi đã dừng; (False, lời) khi không có / lỗi."""
    try:
        r = run(["taskkill", "/F", "/IM", PROC], capture_output=True, text=True, timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        return False, "không chạy được taskkill (%s)" % e.__class__.__name__
    if r.returncode == 0:
        return True, "đã dừng %s" % PROC
    out = ((r.stdout or "") + " " + (r.stderr or "")).strip()
    return False, "không dừng được %s (mã %s%s)" % (PROC, r.returncode, (": " + out[:120]) if out else "")


def missing(udid, present, looks: int = 2, gap: float = 1.0, sleep=time.sleep) -> bool:
    """iPhone `udid` VẮNG khỏi USB ở `looks` lần nhìn liền (một lần usbmux trả rỗng không đủ để kết luận)."""
    for k in range(looks):
        if k:
            sleep(gap)
        try:
            if present(udid):
                return False
        except Exception:
            return False                    # không hỏi được usbmux → không kết luận «mất» (không gỡ bừa)
    return True


def _wait(cond, secs: float, sleep, clock) -> bool:
    end = clock() + secs
    while True:
        try:
            if cond():
                return True
        except Exception:
            pass
        if clock() >= end:
            return False
        sleep(0.5)


def heal(udid, log, busy=lambda: False, present=None, run=subprocess.run, port_up=None, start=None, installed=None,
         clock=time.time, sleep=time.sleep) -> tuple:
    """Thử gỡ «iPhone `udid` mất khỏi USB» mức 1. Trả (kết_quả, lời): "healed" (iPhone đã hiện lại) | "failed" (đã thử, vẫn mất — lời kèm bước
    quản trị cho người vận hành) | "skipped" (không thử: không phải Windows / vừa thử gần đây / máy khác đang bận / iPhone không thật sự mất /
    bản «Apple Devices» không phải bản Store). `busy()` được hỏi NGAY trước khi dừng tiến trình."""
    if not windows() or not udid:
        return "skipped", ""
    if present is None:
        import iosdev
        present = iosdev.present
    if port_up is None:
        import ios
        port_up = lambda: ios.usbmuxd_up(fresh=True)
    if not _lock.acquire(blocking=False):
        return "skipped", "đang gỡ ở máy khác"
    try:
        if _last[0] and clock() - _last[0] < HEAL_EVERY:
            return "skipped", "vừa thử khởi động lại phần nhận iPhone cách đây %d giây (tối đa một lần mỗi %d phút)" % (
                clock() - _last[0], HEAL_EVERY // 60)
        if not missing(udid, present, sleep=sleep):
            return "skipped", "iPhone vẫn thấy qua USB"
        if installed is None:
            import sysinfo
            installed = sysinfo.apple_installed
        kind = installed()
        if kind != "store":
            # iTunes (dịch vụ Windows «Apple Mobile Device Service») cần quyền quản trị để khởi động lại — không tự làm
            return "skipped", ("máy dùng %s — không tự khởi động lại được. %s" % ("iTunes (dịch vụ Windows)" if kind == "service" else
                                                                             "phần mềm Apple chưa rõ loại", ADMIN_HINT))
        if busy():
            return "skipped", "máy khác đang làm đơn / chạy kịch bản — không khởi động lại phần nhận iPhone dùng chung lúc này"
        _last[0] = clock()
        ok, why = kill(run)
        log("iPhone mất khỏi USB (board vẫn nối) → khởi động lại phần nhận iPhone của «Apple Devices»: %s" % why)
        if not _wait(port_up, PORT_WAIT, sleep, clock):
            if start is None:
                import sysinfo
                start = sysinfo.start_apple_service
            r = start()
            log("Phần nhận iPhone chưa tự chạy lại → gọi lại: %s" % (r or {}).get("log", ""))
        if _wait(lambda: present(udid), PHONE_WAIT, sleep, clock):
            return "healed", "iPhone đã hiện lại qua USB sau khi khởi động lại phần nhận iPhone của «Apple Devices»"
        return "failed", "Đã khởi động lại phần nhận iPhone của «Apple Devices» mà iPhone vẫn không hiện qua USB. %s" % ADMIN_HINT
    finally:
        _lock.release()
