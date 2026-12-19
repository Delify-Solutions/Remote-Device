#!/usr/bin/env python3
"""
iosdev.py — Kiểm tra & chuẩn bị iPhone cho việc CHỤP MÀN HÌNH (dịch vụ developer).

Phần điều khiển (chuột/phím qua ESP32 BLE) KHÔNG cần gì ở đây.
Phần chụp màn hình (pymobiledevice3 dvt screenshot) cần 3 thứ, mỗi máy làm 1 lần:
  1. Trust  — đã tin cậy máy tính (ghép nối lockdown)
  2. Dev Mode — Developer Mode đang bật (iOS 16+)
  3. DDI    — DeveloperDiskImage đã mount

Hàm check() trả trạng thái 3 mục; các hàm còn lại là hành động "bấm 1 cái để sửa" (riêng Developer Mode: chỉ làm hiện mục trong
Cài đặt của iPhone, bật thì tự bấm trên máy).
"""
from __future__ import annotations
import os, re, json, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import venvbin
PMD = venvbin.tool("pymobiledevice3")          # trong .venv (Windows: .exe), không có thì tìm trong PATH

_NOISE = re.compile(r"(urllib3|OpenSSL|LibreSSL|NotOpenSSLWarning|warnings\.warn)", re.I)


def _run(args, timeout=30):
    """Chạy pymobiledevice3, trả (rc, stdout, stderr) đã lọc dòng cảnh báo rác."""
    try:
        p = subprocess.run([PMD, *args], capture_output=True, text=True, timeout=timeout)
        out = "\n".join(l for l in p.stdout.splitlines() if not _NOISE.search(l))
        err = "\n".join(l for l in p.stderr.splitlines() if not _NOISE.search(l))
        return p.returncode, out.strip(), err.strip()
    except subprocess.TimeoutExpired:
        return 124, "", "hết thời gian chờ"
    except Exception as e:
        return 1, "", str(e)


def _first_json(text):
    """Lấy khối JSON đầu tiên trong text (bỏ qua dòng rác đứng trước)."""
    for i, ch in enumerate(text):
        if ch in "[{":
            try:
                return json.loads(text[i:])
            except Exception:
                break
    return None


# ------------------------- KIỂM TRA -------------------------
def is_trusted(udid):
    rc, out, err = _run(["lockdown", "info", "--udid", udid], timeout=15)
    return rc == 0 and out.lstrip().startswith("{")


def dev_mode_on(udid):
    rc, out, err = _run(["amfi", "developer-mode-status", "--udid", udid], timeout=15)
    return "true" in (out + err).lower()


def ddi_mounted(udid):
    rc, out, err = _run(["mounter", "list", "--udid", udid], timeout=15)
    data = _first_json(out)
    if not isinstance(data, list):
        return False
    return any(str(d.get("DiskImageType", "")).lower() in ("developer", "personalized")
               for d in data if isinstance(d, dict))


def check(udid):
    """Trả {trusted, dev_mode, ddi, ready} — ready = chụp màn hình được."""
    trusted = is_trusted(udid)
    dev = dev_mode_on(udid) if trusted else False
    ddi = ddi_mounted(udid) if trusted else False
    return {
        "udid": udid,
        "trusted": trusted,
        "dev_mode": dev,
        "ddi": ddi,
        "ready": bool(trusted and dev and ddi),
    }


# ------------------------- LỜI BÁO -------------------------
# pymobiledevice3 in lỗi dạng dòng nhật ký: «2026-11-29 10:31:59 ten-may.local pymobiledevice3.__main__[15499] ERROR <câu báo>», kèm một dòng
# «Run again with -v for the full traceback…». Người vận hành chỉ cần <câu báo> — và với lỗi hay gặp thì cần biết PHẢI LÀM GÌ.
_LOG_HEAD = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\s+.*?\S+\[\d+\]\s+(?:CRITICAL|ERROR|WARNING|INFO|DEBUG)\s+")
_RERUN = re.compile(r"^Run again with -v\b", re.I)
MAX_RAW = 600                                  # lời lạ của công cụ dài hơn thế này thì chỉ giữ phần cuối

# (các đoạn chữ nhận ra lỗi — so theo chữ thường, lấy từ câu báo của pymobiledevice3; câu nói với người vận hành)
_KNOWN = (
    (("developer mode is disabled",),
     "iPhone chưa bật Developer Mode. Bấm «Bật Dev» (trong hộp «Kiểm tra iPhone» là nút «Hiện mục») để hiện mục đó trong Cài đặt của iPhone, "
     "tự bật trên máy, rồi làm lại."),
    (("password protected", "unlock the device with its passcode"),
     "iPhone đang khoá màn hình. Mở khoá máy (nhập mật mã) rồi làm lại."),
    (("answer the trust dialog",),
     "iPhone đang hỏi «Tin cậy máy tính này?». Bấm «Tin cậy» + nhập mật mã trên máy, rồi làm lại."),
    (("refused to trust this computer",),
     "Trên iPhone đã bấm «Không tin cậy». Rút cáp cắm lại, bấm «Ghép nối» rồi chọn «Tin cậy» trên máy."),
    (("is not paired", "pairing record", "pairing with the device failed"),
     "iPhone chưa tin cậy máy tính này. Bấm «Ghép nối», rồi bấm «Tin cậy» + nhập mật mã trên iPhone."),
    (("device is not connected", "device not found"),
     "Không thấy iPhone này qua cáp USB. Cắm lại cáp rồi bấm «Làm mới»."),
    (("connect to usbmuxd",),
     "Máy tính chưa nhận được iPhone qua USB (dịch vụ usbmuxd không chạy). Trên Windows: cài «Apple Devices» hoặc iTunes, rồi cắm lại cáp."),
    (("could not find a developerdiskimage",),
     "Không tìm được Developer Disk Image cho bản iOS của máy này (lần đầu cần có mạng để tải)."),
    (("hết thời gian chờ",),
     "iPhone không trả lời kịp (lần đầu tải Developer Disk Image thì có thể do mạng chậm). Mở khoá máy, kiểm tra cáp USB / mạng rồi làm lại."),
)


def plain(text):
    """Lời của pymobiledevice3 bỏ phần đầu dòng nhật ký (ngày giờ, tên máy tính, tiến trình[pid], mức) và câu «Run again with -v…»."""
    out = []
    for line in str(text or "").splitlines():
        line = _LOG_HEAD.sub("", line.strip()).strip()
        if line and not _RERUN.search(line):
            out.append(line)
    return "\n".join(out)


def explain(text):
    """Câu báo lỗi cho NGƯỜI VẬN HÀNH. Lỗi hay gặp → câu tiếng Việt nói rõ phải làm gì, dòng dưới kèm CÂU ĐẦU trong lời của công cụ (để
    tra — phần sau thường là gợi ý chạy lệnh mà app không dùng); lỗi lạ → nguyên văn đã bỏ phần rác, quá dài thì giữ phần CUỐI (vết lỗi
    của Python kết thúc bằng câu báo). Không có gì để nói → chuỗi rỗng."""
    said = plain(text)
    low = said.lower()
    for needles, vi in _KNOWN:
        hit = next((n for n in needles if n in low), None)
        if hit:
            line = next(l for l in said.splitlines() if hit in l.lower())           # đúng dòng chứa câu báo đó
            return vi + "\nCông cụ báo: " + re.split(r"(?<=[.!?])\s", line, 1)[0][:200]
    return said if len(said) <= MAX_RAW else "…" + said[-MAX_RAW:]


def _result(ok, out, err, done):
    """Kết quả của một hành động: xong → lời của công cụ (hoặc câu `done` khi nó không nói gì); lỗi → câu báo đã làm rõ."""
    text = (out + "\n" + err).strip()
    return {"ok": bool(ok), "log": (plain(text) or done) if ok else (explain(text) or "Không rõ lỗi (công cụ không báo gì).")}


# ------------------------- HÀNH ĐỘNG -------------------------
PAIR_TIMEOUT = 40


def pair(udid):
    """Ghép nối (iPhone sẽ hiện hỏi 'Tin cậy máy tính này?' → bấm Tin cậy)."""
    rc, out, err = _run(["lockdown", "pair", "--udid", udid], timeout=PAIR_TIMEOUT)
    if rc == 124:
        # quá giờ ở bước này gần như luôn là: iPhone đang hiện hỏi «Tin cậy máy tính này?» mà chưa ai bấm (thử trên máy thật) — câu chung về
        # «máy không trả lời / mạng chậm» làm người vận hành đi tìm sai chỗ
        return {"ok": False, "log": "iPhone chưa trả lời yêu cầu ghép nối trong %d giây. Mở khoá iPhone, bấm «Tin cậy» và nhập mật mã trên máy, "
                                   "rồi bấm «Ghép nối» lại.\nCông cụ báo: hết thời gian chờ" % PAIR_TIMEOUT}
    return _result(rc == 0, out, err, "Đã gửi yêu cầu ghép nối.")


def reveal_dev_mode(udid):
    """Làm HIỆN mục Developer Mode trong Cài đặt → Quyền riêng tư & Bảo mật của iPhone. Bật thì người dùng tự bấm trên máy (máy khởi động
    lại rồi hỏi xác nhận + mật mã). App không bật từ xa: iOS từ chối khi máy có đặt mật mã."""
    rc, out, err = _run(["amfi", "reveal-developer-mode", "--udid", udid], timeout=20)
    return _result(rc == 0, out, err, "Đã hiện mục trong Cài đặt → Quyền riêng tư & Bảo mật (chưa thấy: tắt hẳn app Cài đặt rồi mở lại).")


def get_language(udid):
    """Ngôn ngữ của iPhone (vd «en-VN», «vi-VN») hoặc "" nếu không đọc được."""
    rc, out, err = _run(["lockdown", "language", "--udid", udid], timeout=20)
    if rc != 0:
        return ""
    v = _first_json(out) if out.lstrip().startswith(("{", "[")) else None
    return str(v if v is not None else out).strip().strip('"')


def set_language(udid, lang="en"):
    """Đổi ngôn ngữ iPhone qua cáp USB (lockdown, khoá «Language» của com.apple.international). iOS chỉ đổi chữ sau khi KHỞI ĐỘNG LẠI.
    Đã đúng ngôn ngữ (cùng mã gốc: «en-VN» là English) thì không làm gì. Trả {"ok", "log", "changed", "before", "after"}.
    Không đổi trong Cài đặt: bảng «Áp dụng cài đặt này sẽ khởi động lại iPhone» bỏ qua cú bấm của con trỏ (đo thật, iPhone 8 iOS 16)."""
    before = get_language(udid)
    if not before:
        return {"ok": False, "changed": False, "before": "", "after": "", "log": "Không đọc được ngôn ngữ của iPhone (máy đã tin cậy máy tính này chưa?)"}
    if before.split("-")[0].split("_")[0].lower() == lang.split("-")[0].lower():
        return {"ok": True, "changed": False, "before": before, "after": before, "log": "Ngôn ngữ đã là %s" % before}
    rc, out, err = _run(["lockdown", "language", lang, "--udid", udid], timeout=20)
    after = get_language(udid)
    if rc != 0 or after.split("-")[0].lower() != lang.split("-")[0].lower():
        r = _result(False, out, err, "")
        return {"ok": False, "changed": False, "before": before, "after": after, "log": r["log"]}
    return {"ok": True, "changed": True, "before": before, "after": after, "log": "Đã đổi ngôn ngữ %s → %s (khởi động lại iPhone để áp dụng)" % (before, after)}


def mount_ddi(udid):
    """Tải (nếu cần) & mount DeveloperDiskImage. Lần đầu cần mạng."""
    rc, out, err = _run(["mounter", "auto-mount", "--udid", udid], timeout=180)
    ok = rc == 0 or "already mounted" in (out + "\n" + err).lower()
    return _result(ok, out, err, "Đã mount DDI.")


# ------------------------- NGÔN NGỮ / KHỞI ĐỘNG LẠI QUA USB -------------------------
# Dùng cho «Setup» / «Con trỏ» và bộ nhận đơn (iphonesetup.ensure_english): iPhone để ngôn ngữ nào cũng đưa được về English mà KHÔNG cần đọc
# màn hình — đặt ngôn ngữ, khởi động lại, chờ máy lên lại, mount lại DDI đều đi qua cáp USB.

def base_lang(code) -> str:
    """Mã ngôn ngữ gốc, chữ thường: «en-VN» → «en», «zh-Hans-CN» → «zh», «vi_VN» → «vi», «» → «»."""
    return str(code or "").strip().strip('"').replace("_", "-").split("-")[0].lower()


def has_passcode(udid):
    """iPhone có đặt mật mã không — True / False / None (không đọc được). Máy có mật mã thì sau khi khởi động lại phải có NGƯỜI mở khoá
    (tool không tự mở được), nên bên gọi không tự khởi động lại máy đó."""
    rc, out, err = _run(["lockdown", "info", "--udid", udid], timeout=20)
    data = _first_json(out) if rc == 0 else None
    if not isinstance(data, dict) or "PasswordProtected" not in data:
        return None
    return bool(data.get("PasswordProtected"))


def restart(udid):
    """Khởi động lại iPhone qua USB (dịch vụ diagnostics). Trả (ok, lời của công cụ)."""
    rc, out, err = _run(["diagnostics", "restart", "--udid", udid], timeout=40)
    return rc == 0, plain(err or out)


def present(udid) -> bool:
    """iPhone `udid` đang cắm USB và usbmux thấy nó. (ios.list_connected trả [] cả khi usbmux trục trặc → bên gọi chờ máy TẮT phải thấy
    vắng nhiều lần liền, đừng tin một lần.)"""
    import ios
    want = str(udid or "").replace("-", "").upper()
    return any(str(d.get("udid") or "").replace("-", "").upper() == want and str(d.get("connection") or "USB").upper() == "USB"
               for d in ios.list_connected())


def boot_time(udid):
    """Lúc iPhone khởi động gần nhất — giờ bắt đầu của launchd (pid 1), đọc qua dịch vụ developer (cần DDI đã mount) → chuỗi ISO (UTC, tới
    giây); None khi không đọc được. Dùng để biết máy ĐÃ THẬT SỰ khởi động lại chưa: khoá ngôn ngữ của lockdown chỉ là giá trị ĐÃ ĐẶT (đọc
    lại ra đúng giá trị vừa ghi, kể cả khi chưa khởi động lại), còn tên biểu tượng của SpringBoard thì đổi theo sau vài giây — đo thật
    2026-12-19 (iPhone 8 iOS 16.7.9): đặt «vi» rồi đặt lại «en», không khởi động lại → lockdown «en», SpringBoard «Cài đặt»."""
    try:
        import asyncio, contextlib, fastshot
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.services.dvt.instruments.dvt_provider import DvtProvider
        from pymobiledevice3.services.dvt.instruments.device_info import DeviceInfo
    except Exception:
        return None

    async def run():
        lockdown = await create_using_usbmux(serial=udid)
        try:
            async with DvtProvider(lockdown) as dvt:
                async with DeviceInfo(dvt) as info:
                    procs = await info.proclist()
        finally:
            with contextlib.suppress(Exception):
                await lockdown.close()
        for p in procs or []:
            d = p.get("startDate") if isinstance(p, dict) and p.get("pid") == 1 else None
            if d is not None:
                return d.replace(microsecond=0).isoformat() if hasattr(d, "isoformat") else str(d)
        return None
    try:
        fut = asyncio.run_coroutine_threadsafe(run(), fastshot._get_loop())
    except Exception:
        return None
    try:
        return fut.result(30)
    except Exception:
        fut.cancel()
        return None
