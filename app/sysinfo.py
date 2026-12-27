#!/usr/bin/env python3
"""
sysinfo.py — Thông tin hệ thống + kiểm tra/cài thư viện & công cụ cho app.

Dùng cho trang «Cài đặt → Hệ thống»: phát hiện OS (Mac/Linux/Win), kiểm tra Python, các gói pip cần thiết, và những thứ app cần ngoài
thư viện Python (firmware ESP32 dựng sẵn; trên Windows: driver USB của board + phần mềm nhận iPhone qua USB); kèm hành động cài đặt.

Nguyên tắc: app KHÔNG dựa vào biến PATH. Thứ gì đi kèm bản cài thì tìm ngay trong thư mục cài; thứ của hệ điều hành thì HỎI hệ điều hành
(dịch vụ có chạy không, thiết bị có driver chưa) — không đoán bằng cách tìm tên lệnh. Bản cài mang sẵn wheel của mọi thư viện + firmware
dựng sẵn, nên cài / sửa thư viện và nạp board ở đây không cần mạng. KHÔNG kèm được (không phải của ta để phát hành lại): driver USB của
hãng chip, «Apple Devices» của Apple — app dò tình trạng rồi mở đúng chỗ tải.
"""
from __future__ import annotations
import importlib.util, importlib.metadata as md
import glob, json, platform, re, shutil, subprocess, sys, os, tempfile, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fwimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # thư mục cài (chứa app/, .venv/, wheels/, drivers/…)

VENV_PY = sys.executable

# (import_name, pip_name, mô tả)
PACKAGES = [
    ("pymobiledevice3", "pymobiledevice3", "Chụp màn hình + đọc thông tin iPhone"),
    ("serial",          "pyserial",        "Điều khiển board ESP32 qua cổng serial"),
    ("cv2",             "opencv-python-headless",   "Nhận diện nút/con trỏ trên ảnh"),
    ("numpy",           "numpy",           "Xử lý ảnh"),
    ("PIL",             "pillow",          "Đọc/ghi ảnh"),
    ("pytesseract",     "pytesseract",     "OCR dự phòng (cần cả tesseract) — tuỳ chọn"),
    ("webview",         "pywebview",       "Giao diện app desktop (cửa sổ native)"),
    ("esptool",         "esptool",         "Nạp/xoá firmware ESP32"),
]
# Bộ đọc chữ: macOS dùng Apple Vision CÓ SẴN; Windows / Linux cần RapidOCR (xem ocr.py) — trên macOS không bắt buộc nên không liệt kê.
if platform.system() != "Darwin":
    PACKAGES.append(("rapidocr", "rapidocr", "Đọc chữ trên màn hình (Windows / Linux — macOS dùng Apple Vision có sẵn)"))
    PACKAGES.append(("onnxruntime", "onnxruntime", "Chạy mô hình đọc chữ của RapidOCR (rapidocr KHÔNG tự cài gói này)"))

# Gói KHÔNG bắt buộc: thiếu thì app vẫn chạy đủ (bộ đọc chữ chính là Apple Vision / RapidOCR). Trang Hệ thống vẫn liệt kê + cho cài,
# nhưng KHÔNG tính vào huy hiệu «thiếu N» ở menu — huy hiệu đó chỉ dành cho thứ thiếu là app hỏng việc.
OPTIONAL_PACKAGES = {"pytesseract"}

# Chip USB-serial trên board ESP32 (VID, PID) → tên. (esp.py có bảng y hệt để lọc cổng — test_firmware canh hai bảng khớp nhau.)
UART_CHIPS = {
    (0x10C4, 0xEA60): "CP2102",
    (0x1A86, 0x7523): "CH340",
    (0x1A86, 0x55D4): "CH9102",
    (0x0403, 0x6001): "FT232",
}
PREBUILT = os.path.join(ROOT, "app", "firmware", "prebuilt")
# Driver USB-serial cho Windows. Bản cài công khai KHÔNG kèm: giấy phép của Silicon Labs chỉ cho phát hành lại kèm .inf đã sửa (mà sửa thì
# mất chữ ký), WCH không ghi điều khoản cho gói .zip. Nút «Cài driver» tải driver của hãng qua Windows Update (install_drivers_wu; máy thử
# không tự cài khi cắm board, máy khác có thể tự cài). Máy không mạng: giải nén gói driver vào thư mục dưới đây (mỗi driver một thư mục
# con) để nút «Cài driver» cài từ đó.
DRIVERS_DIR = os.path.join(ROOT, "drivers")
DRIVER_PAGES = {
    "CP2102": "https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers",
    "CH340":  "https://www.wch-ic.com/downloads/CH341SER_EXE.html",
    "CH9102": "https://www.wch-ic.com/downloads/CH343SER_EXE.html",
    "FT232":  "https://ftdichip.com/drivers/vcp-drivers/",
}
APPLE_STORE = "ms-windows-store://pdp/?ProductId=9NP83LWLPZ9K"      # «Apple Devices» trên Microsoft Store
APPLE_STORE_WEB = "https://apps.microsoft.com/detail/9NP83LWLPZ9K"
TESSERACT_CMD = {
    "Darwin":  "brew install tesseract tesseract-lang",
    "Linux":   "sudo apt install -y tesseract-ocr tesseract-ocr-vie",
    "Windows": "winget install UB-Mannheim.TesseractOCR",
}
TESSERACT_UNINSTALL = {                              # chạy lần lượt; kết quả lấy theo lệnh CUỐI (macOS: tesseract-lang có thể chưa cài)
    "Darwin":  ["brew uninstall tesseract-lang", "brew uninstall tesseract"],
    "Linux":   ["sudo apt remove -y tesseract-ocr tesseract-ocr-vie"],
    "Windows": ["winget uninstall --id UB-Mannheim.TesseractOCR -e --silent --accept-source-agreements"],
}
JOB_NAMES = {"esp-driver": "driver board ESP32", "apple-usb": "Apple Devices", "tesseract": "tesseract", "pip": "thư viện Python"}

OS_NAME = {"Darwin": "macOS", "Windows": "Windows", "Linux": "Linux"}


def system_info():
    sysname = platform.system()
    v = sys.version_info
    return {
        "os": OS_NAME.get(sysname, sysname),
        "os_raw": sysname,
        "os_version": platform.release(),
        "arch": platform.machine(),
        "python": f"{v.major}.{v.minor}.{v.micro}",
        "python_ok": v >= (3, 9),
        "venv": os.path.dirname(os.path.dirname(VENV_PY)),
        "has_brew": shutil.which("brew") is not None,
        "has_apt": shutil.which("apt") is not None or shutil.which("apt-get") is not None,
        "has_winget": shutil.which("winget") is not None,
        "ocr": _ocr_engine(),
    }


def _ocr_engine() -> str:
    """Bộ đọc chữ app đang dùng (Apple Vision / RapidOCR / không có — kèm lý do; RapidOCR không nhận được dấu «¥» thì cũng nói rõ vì sao)."""
    try:
        import ocr, yenmark
        if not ocr.available():
            return "không có — " + ocr.why_unavailable()
        why = yenmark.problem() if ocr.engine() == "rapid" else ""      # (Apple Vision tự đọc được «¥»)
        return ocr.engine_name() + (" — KHÔNG nhận được giá tiền Yên («¥»): " + why if why else "")
    except Exception as e:
        return "lỗi: %s" % e


def _pkg_version(pip_name):
    try: return md.version(pip_name)
    except Exception: return None


def check_packages():
    out = []
    for imp, pip_name, desc in PACKAGES:
        ok = importlib.util.find_spec(imp) is not None
        out.append({"name": pip_name, "import": imp, "desc": desc, "optional": pip_name in OPTIONAL_PACKAGES,
                    "ok": ok, "version": _pkg_version(pip_name) if ok else None})
    return out


# ------------------------- THỨ CẦN NGOÀI THƯ VIỆN PYTHON -------------------------
# Mỗi mục: {name, title, desc, ok, optional, note, action, cmd}
#   ok      True = sẵn sàng · False = thiếu / hỏng · None = lúc này chưa kết luận được (vd chưa cắm board nào nên chưa biết driver có nhận không)
#   optional  thiếu thì app vẫn chạy đủ — không tính vào «thiếu N»
#   note    một câu nói rõ tình trạng (hiện dưới mô tả) · action = chữ trên nút (rỗng = không có gì để bấm) · cmd = lệnh / địa chỉ để tự làm tay
#   uninstall  chữ trên nút GỠ khi đã cài (rỗng = app không gỡ được mục này)
def _row(name, title, desc, ok, note="", optional=False, action="", cmd="", uninstall=""):
    return {"name": name, "title": title, "desc": desc, "ok": ok, "optional": bool(optional), "note": note, "action": action, "cmd": cmd,
            "uninstall": uninstall}


def _firmware_row():
    try:
        kit = fwimage.load(PREBUILT)
        with open(kit["app"], "rb") as f:
            info = fwimage.inspect(f.read())
        if not info["checksum_ok"] or info["hash_ok"] is False:
            raise fwimage.ImageError("Tệp firmware dựng sẵn sai dấu kiểm — cài lại app.")
        return _row("firmware", "Firmware ESP32 (dựng sẵn)", "Nạp vào board bằng esptool — không cần arduino-cli hay bộ biên dịch", True,
                    "Bản v%s, kèm sẵn trong app." % kit.get("fw_version", "?"))
    except fwimage.ImageError as e:
        return _row("firmware", "Firmware ESP32 (dựng sẵn)", "Nạp vào board bằng esptool — không cần arduino-cli hay bộ biên dịch", False, str(e))


def _tesseract_removable(sysname, path):
    """tesseract nằm đúng chỗ trình quản lý gói cài vào (brew trên macOS, winget / bộ cài UB-Mannheim trên Windows) → app gỡ được bằng chính
    trình đó. Cài cách khác (tự biên dịch, MacPorts…) thì không đụng."""
    p = str(path or "").replace("\\", "/").lower()
    if sysname == "Darwin":                           # brew để lối tắt ở …/bin, tệp thật trong …/Cellar/tesseract/<bản>/bin
        return bool(shutil.which("brew")) and "/cellar/tesseract/" in os.path.realpath(str(path or "")).replace("\\", "/").lower()
    if sysname == "Windows":
        return bool(shutil.which("winget")) and "/tesseract-ocr/" in p
    return False


def _tesseract_row(sysname):
    import ocr
    path = ocr.find_tesseract()
    can = (sysname == "Darwin" and shutil.which("brew")) or (sysname == "Windows" and shutil.which("winget"))
    return _row("tesseract", "tesseract", "Bộ đọc chữ dự phòng — tuỳ chọn (bộ đọc chính là Apple Vision / RapidOCR đã có sẵn)", path is not None,
                path or "Chưa cài — không sao, app vẫn đọc chữ bằng bộ đọc chính.", optional=True,
                action="" if path else ("Cài" if can else ""), cmd="" if path else TESSERACT_CMD.get(sysname, ""),
                uninstall="Gỡ" if path and _tesseract_removable(sysname, path) else "")


def usbmuxd_listening() -> bool:
    """Windows: phần nhận iPhone qua USB của Apple đang nghe ở 127.0.0.1:27015 không (dò mới, không dùng kết quả nhớ của ios.py)."""
    import ios
    return ios.usbmuxd_up(fresh=True)


APPLE_STORE_PKG = "AppleInc.AppleDevices"            # gói Microsoft Store của «Apple Devices»
APPLE_LAUNCHER = "AppleMobileDeviceLauncher.exe"     # tác vụ khởi động của gói đó → chạy AppleMobileDeviceProcess.exe (nghe ở 127.0.0.1:27015)


def apple_installed():
    """Windows: máy đã cài phần mềm của Apple nào. "store" = «Apple Devices» bản Microsoft Store (KHÔNG có dịch vụ Windows — phần nhận iPhone
    chạy theo tác vụ khởi động cùng Windows); "service" = có dịch vụ «Apple Mobile Device Service» (iTunes bản tải từ apple.com);
    False = chưa cài; None = không hỏi được."""
    ps = ("$a = Get-AppxPackage -Name '%s' -ErrorAction SilentlyContinue; "
          "$s = Get-Service -DisplayName 'Apple Mobile Device Service' -ErrorAction SilentlyContinue; "
          "if ($a) { 'IPF-APPLE=store' } elseif ($s) { 'IPF-APPLE=service' } else { 'IPF-APPLE=no' }" % APPLE_STORE_PKG)
    rc, out, _err = _powershell(ps)
    m = re.search(r"IPF-APPLE=(store|service|no)", out)
    if not m:
        return None
    return False if m.group(1) == "no" else m.group(1)


def start_apple_service(wait=12.0):
    """Windows, bản Store: chạy NGAY phần nhận iPhone (tác vụ khởi động của gói) trong phiên của người dùng, khỏi phải khởi động lại máy, rồi chờ
    tới khi 127.0.0.1:27015 nghe. Phải chạy trong bối cảnh gói (Invoke-CommandInDesktopPackage) — tệp trong WindowsApps không chạy thẳng được.
    Trả {ok, log}."""
    # $ErrorActionPreference=Stop + try/catch: lỗi nào (kể cả lỗi chỉ dừng MỘT câu lệnh) cũng nhảy vào catch → dấu IPF-LAUNCH=ok chỉ in khi
    # thật sự gọi được. AppId lấy từ manifest của gói (không đoán).
    ps = ("$ErrorActionPreference = 'Stop'; try { "
          "$p = @(Get-AppxPackage -Name '%s')[0]; if (-not $p) { throw 'chưa cài Apple Devices' }; "
          "$id = @((Get-AppxPackageManifest $p).Package.Applications.Application)[0].Id; "
          "Invoke-CommandInDesktopPackage -PackageFamilyName $p.PackageFamilyName -AppId $id -Command (Join-Path $p.InstallLocation '%s'); "
          "'IPF-LAUNCH=ok' } catch { 'IPF-LAUNCH=err ' + $_.Exception.Message }" % (APPLE_STORE_PKG, APPLE_LAUNCHER))
    rc, out, err = _powershell(ps, timeout=40)
    if "IPF-LAUNCH=ok" not in out:
        m = re.search(r"IPF-LAUNCH=err (.*)", out)
        why = (m.group(1) if m else ((err or out).strip().splitlines() or ["không rõ lỗi"])[0]).strip()[:300]
        return {"ok": False, "log": "Không chạy được phần nhận iPhone của «Apple Devices» (%s). Khởi động lại máy là nó tự chạy." % why}
    end = time.time() + wait
    while time.time() < end:
        if usbmuxd_listening():
            return {"ok": True, "log": "Đã bật phần nhận iPhone của Apple (đang nghe ở 127.0.0.1:27015). Cắm iPhone, bấm «Tin cậy» trên máy."}
        time.sleep(0.5)
    return {"ok": False, "log": "Đã chạy phần nhận iPhone của «Apple Devices» nhưng sau %d giây nó vẫn chưa nghe ở 127.0.0.1:27015. "
                               "Khởi động lại máy rồi bấm «Kiểm tra lại»." % wait}


def _apple_row():
    title, desc = "Apple Devices (nhận iPhone qua USB)", "Phần mềm của Apple để Windows nói chuyện được với iPhone — thiếu thì app không thấy iPhone, không chụp được màn hình"
    if usbmuxd_listening():
        return _row("apple-usb", title, desc, True, "Dịch vụ Apple Mobile Device đang chạy.")
    kind = apple_installed()
    if kind is None:
        return _row("apple-usb", title, desc, None, "Không hỏi được Windows đã cài phần mềm của Apple chưa (PowerShell không chạy được). "
                    "Bấm «Kiểm tra lại».")
    if kind == "store":
        # Bản Microsoft Store KHÔNG cài dịch vụ Windows: phần nhận iPhone (AppleMobileDeviceProcess.exe) là tác vụ khởi động cùng Windows → vừa cài
        # xong thì chưa chạy cho tới lần đăng nhập sau (đo trên máy thật). Không tính là «thiếu»; có nút chạy nó ngay.
        return _row("apple-usb", title, desc, None, "Đã cài «Apple Devices» nhưng phần nhận iPhone chưa chạy (nó tự chạy mỗi lần đăng nhập Windows). "
                    "Bấm «Bật dịch vụ Apple» — hoặc khởi động lại máy.", action="Bật dịch vụ Apple")
    if kind:
        return _row("apple-usb", title, desc, None, "Đã cài iTunes nhưng dịch vụ «Apple Mobile Device Service» chưa chạy. Khởi động lại máy, hoặc mở "
                    "services.msc → Apple Mobile Device Service → Start.")
    return _row("apple-usb", title, desc, False,
                "Chưa cài. Cài «Apple Devices» từ Microsoft Store, mở nó một lần, cắm iPhone rồi bấm «Kiểm tra lại». "
                "Cài rồi mà vẫn báo thiếu: cài iTunes bản tải từ apple.com (bản đó kèm Apple Mobile Device Service).",
                action="Mở Microsoft Store", cmd=APPLE_STORE_WEB)


def _powershell(script, timeout=25):
    """Chạy một câu PowerShell. Trả (mã thoát, stdout, stderr) — TÁCH hai luồng: lần chạy đầu trên máy mới PowerShell in dòng tiến độ ra stderr,
    trộn vào thì hỏng phần đọc JSON."""
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                           capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout or "", p.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", "hết thời gian chờ"
    except Exception as e:
        return 1, "", str(e)


def windows_usb_serial():
    """Windows: các thiết bị USB-serial của board ESP32 mà hệ điều hành ĐANG THẤY (kể cả cái chưa có driver) — hỏi thẳng Windows.
    Trả [{chip, name, cls, problem}] (problem = mã lỗi của Device Manager, 0 = chạy tốt, 28 = chưa cài driver…), hoặc None nếu không hỏi được.
    Win32_PnPEntity giữ cả thiết bị ĐÃ RÚT (Present = False, mã 45) → lọc ngay trong câu hỏi, và lọc lần nữa lúc đọc."""
    ps = ("Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPDeviceID -match 'VID_(10C4|1A86|0403)&PID_' -and $_.Present -ne $false } | "
          "Select-Object Name, PNPDeviceID, PNPClass, ConfigManagerErrorCode, Present, Service | ConvertTo-Json -Compress")
    rc, out, _err = _powershell(ps)
    if rc != 0:
        return None
    return parse_usb_serial(out)


def parse_usb_serial(text):
    """Chữ JSON của lệnh PowerShell ở trên → [{chip, name, cls, problem, service}] (chỉ giữ chip USB-serial của board ESP32). Rỗng = không thấy
    thiết bị nào. `service` = dịch vụ driver đang gắn với thiết bị (vd «silabser», «FTDIBUS»); None = dữ liệu không có trường này."""
    text = (text or "").strip()
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0], default=-1)
    if start < 0:
        return []
    try:
        data = json.loads(text[start:])
    except ValueError:
        return None
    out = []
    for d in data if isinstance(data, list) else [data]:
        if not isinstance(d, dict):
            continue
        m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", str(d.get("PNPDeviceID") or ""))
        chip = UART_CHIPS.get((int(m.group(1), 16), int(m.group(2), 16))) if m else None
        if not chip:
            continue
        try:
            problem = int(d.get("ConfigManagerErrorCode") or 0)
        except (TypeError, ValueError):
            problem = -1
        if d.get("Present") is False or problem == 45:          # đã rút khỏi máy (Windows còn nhớ) — không phải «đang cắm»
            continue
        out.append({"chip": chip, "name": str(d.get("Name") or chip), "cls": str(d.get("PNPClass") or ""), "problem": problem,
                    "id": str(d.get("PNPDeviceID") or ""),
                    "service": str(d.get("Service") or "") if "Service" in d else None})
    return out


def windows_board_devices():
    """Windows: MỌI thiết bị USB-serial của board ESP32 mà Windows từng ghi nhận — kể cả cái ĐÃ MẤT KẾT NỐI (Present = False, «PHANTOM»: dây
    lỏng, board mất nguồn, cổng USB ngắt). Trả [{chip, name, port, present, problem, id}] hoặc None nếu không hỏi được."""
    ps = ("Get-PnpDevice | Where-Object { $_.InstanceId -match 'VID_(10C4|1A86|0403)&PID_' } | "
          "Select-Object FriendlyName, InstanceId, Present, Problem, Status | ConvertTo-Json -Compress")
    rc, out, _err = _powershell(ps)
    if rc != 0:
        return None
    return parse_board_devices(out)


def parse_board_devices(text):
    """Chữ JSON của windows_board_devices → [{chip, name, port, present, problem, status, id}]. `problem`: tên mã lỗi của Windows (vd
    «CM_PROB_PHANTOM» = đã mất kết nối, «CM_PROB_FAILED_INSTALL» / mã 28 = thiếu driver), rỗng = chạy tốt."""
    text = (text or "").strip()
    start = min([i for i in (text.find("["), text.find("{")) if i >= 0], default=-1)
    if start < 0:
        return []
    try:
        data = json.loads(text[start:])
    except ValueError:
        return None
    out = []
    for d in data if isinstance(data, list) else [data]:
        if not isinstance(d, dict):
            continue
        m = re.search(r"VID_([0-9A-Fa-f]{4})&PID_([0-9A-Fa-f]{4})", str(d.get("InstanceId") or ""))
        chip = UART_CHIPS.get((int(m.group(1), 16), int(m.group(2), 16))) if m else None
        if not chip:
            continue
        name = str(d.get("FriendlyName") or chip)
        com = re.search(r"\((COM\d+)\)", name)
        prob = d.get("Problem")
        prob = "" if prob in (None, 0, "0", "CM_PROB_NONE") else str(prob)
        out.append({"chip": chip, "name": name, "port": com.group(1) if com else "", "present": d.get("Present") is not False,
                    "problem": prob, "status": str(d.get("Status") or ""), "id": str(d.get("InstanceId") or "")})
    return out


def missing_boards(known, found, last_port, devs):
    """Các board ĐÃ BIẾT (tên máy trong danh sách thiết bị) mà lượt quét không thấy → [{name, port, state, note, driver}]:
    `known`: tên các máy; `found`: {tên board: cổng} lượt quét vừa thấy; `last_port`: {tên: cổng lần cuối thấy}; `devs`: windows_board_devices()
    (None = không phải Windows / không hỏi được). `state`: «gone» (Windows không thấy / đã mất kết nối) · «driver» (Windows thấy nhưng lỗi
    driver) · «silent» (cổng có, board không trả lời) · «unknown». `driver` = cho nút «Cài lại driver»; `flash` = cho nút «Nạp lại firmware» (cổng còn mà board câm). Board MẤT KẾT NỐI thì cài driver / nạp
    lại đều vô ích (Windows không còn thấy thiết bị) — chỉ có cắm lại."""
    out = []
    taken = set(found.values())                       # cổng lượt quét vừa thấy board KHÁC đang dùng — không bao giờ gán cho board mất
    lost = [n for n in known if n not in found]
    gone_devs = [d for d in devs or [] if d["port"] and d["port"] not in taken and (not d["present"] or d["problem"] in ("CM_PROB_PHANTOM", "45"))]
    no_port_bad = [d for d in devs or [] if not d["port"] and d["present"] and d["problem"]]     # chip có mặt mà lỗi driver → chưa có cổng COM
    for name in known:
        if name in found:
            continue
        port = last_port.get(name, "")
        if port in taken:                             # cổng cũ của nó giờ là của board khác (cùng khe USB, chip không số sê-ri)
            port = ""
        known_port = bool(port)
        if not port and len(lost) == 1 and len(gone_devs) == 1:      # một board mất, Windows nhớ đúng một cổng ĐÃ MẤT KẾT NỐI không ai nhận → nó
            port = gone_devs[0]["port"]
        same = [d for d in devs or [] if port and d["port"] == port]
        dev = next((d for d in same if d["present"]), None) or (same[0] if same else None)     # cùng cổng: bản ĐANG CẮM trước bản Windows còn nhớ
        if dev is None and no_port_bad and len(lost) == 1 and len(no_port_bad) == 1:      # đúng một chip lỗi driver, đúng một board mất → nó
            dev = dict(no_port_bad[0], port=port)
        if devs is None:
            state, note = "unknown", "Lượt quét không thấy board này trên USB. Kiểm tra dây / nguồn của board rồi bấm «Quét board»."
        elif dev is None:
            state, note = "gone", ("Windows không thấy board này (lần cuối ở %s). Board đã mất kết nối USB: dây lỏng, board mất nguồn hoặc cổng USB "
                                   "ngắt — rút ra cắm lại (thử cổng / dây khác) rồi bấm «Quét board»." % port if port else
                                   "Lượt quét không thấy board này trên USB. Rút ra cắm lại (thử cổng / dây khác) rồi bấm «Quét board».")
        elif not dev["present"] or dev["problem"] in ("CM_PROB_PHANTOM", "45"):
            state, note = "gone", ("Windows báo board ở %s ĐÃ MẤT KẾT NỐI (%s): dây lỏng, board mất nguồn hoặc cổng USB ngắt — phần mềm không tự "
                                   "nối lại được. Rút ra cắm lại (thử cổng / dây khác) rồi bấm «Quét board»." % (port, dev["chip"]))
        elif dev["problem"]:
            state, note = "driver", ("Windows thấy board (%s%s) nhưng driver lỗi (mã %s). Bấm «Cài lại driver», xong rút ra cắm lại board."
                                     % (dev["chip"], " ở " + port if port else "", dev["problem"]))
        else:
            state, note = "silent", ("Cổng %s vẫn có nhưng board không trả lời (chưa nạp firmware, đang kẹt, hoặc cổng đang bị chương trình khác giữ). "
                                     "Nhấn nút RESET trên board hoặc rút ra cắm lại; vẫn vậy thì nạp lại firmware ở thẻ cổng %s." % (port, port))
        out.append({"name": name, "port": port, "state": state, "note": note, "driver": state == "driver", "flash": state == "silent" and known_port})
    return out


def judge_esp_driver(devs):
    """(ok, câu nói rõ tình trạng) từ danh sách của windows_usb_serial(). Thế nào là «có driver»: xem missing_driver_chips."""
    if devs is None:
        return None, "Không hỏi được Windows về thiết bị USB (PowerShell không chạy được)."
    if not devs:
        return None, ("Windows KHÔNG thấy board ESP32 nào đang cắm (chip %s). Đã cắm mà vẫn vậy: đổi cáp (cáp chỉ sạc không truyền dữ liệu) hoặc "
                      "đổi cổng USB — lỗi này không phải do thiếu driver." % " / ".join(sorted(set(UART_CHIPS.values()))))
    bad = missing_driver_chips(devs)
    if bad:
        return False, "Windows thấy board (%s) nhưng CHƯA có driver." % ", ".join(bad)
    return True, "%d board đã có driver: %s." % (len(devs), "; ".join(d["name"] for d in devs)[:200])


def missing_driver_chips(devs):
    """Tên các chip mà Windows thấy nhưng chưa có driver. Có driver = Device Manager KHÔNG báo mã lỗi VÀ thiết bị có dịch vụ driver gắn vào
    (trường Service). Hai trường hợp «chưa có driver» đã gặp trên máy thật: mã lỗi 28; và — ngay sau khi gỡ driver — mã 0 nhưng Service +
    lớp đều trống. KHÔNG đòi lớp «Ports»: driver của FTDI chạy hai tầng (nút USB thuộc lớp «USB», cổng COM là nút con). Dữ liệu không có
    trường Service (bản ghi cũ) thì xét theo lớp: có lớp = có driver."""
    def has_driver(d):
        if d["problem"] != 0:
            return False
        return bool(d.get("service")) if d.get("service") is not None else bool(d["cls"])
    return sorted({d["chip"] for d in devs or [] if not has_driver(d)})


def why_no_board():
    """Trang «Quản lý ESP32» quét không ra board nào → MỘT câu nói rõ nên xem gì. Windows: hỏi thẳng Windows (thiếu driver hay không thấy thiết
    bị); nơi khác: driver có sẵn trong hệ điều hành, nên là cáp / cổng."""
    if platform.system() == "Windows":
        ok, note = judge_esp_driver(windows_usb_serial())
        if ok is True:
            return "Windows có thấy board (%s) nhưng app chưa mở được cổng — rút ra cắm lại rồi bấm «Quét board»." % note.rstrip(".")
        return note + (" Xem thêm ở Cài đặt → Hệ thống." if ok is False else "")
    return ("Không thấy cổng USB-serial nào của board ESP32 (chip %s). Đã cắm mà vẫn vậy: đổi cáp (cáp chỉ sạc không truyền dữ liệu) hoặc đổi cổng USB."
            % " / ".join(sorted(set(UART_CHIPS.values()))))


def bundled_drivers():
    """Các tệp .inf của driver board mà người dùng (hoặc bản dựng riêng) đặt trong <thư mục cài>/drivers. Bỏ thư mục dành cho Windows 9x, và
    mỗi TÊN tệp chỉ lấy một bản — bản nằm nông nhất (gói của WCH lặp lại cùng một .inf ở vài thư mục con)."""
    best = {}
    for path in glob.glob(os.path.join(DRIVERS_DIR, "**", "*.inf"), recursive=True) + glob.glob(os.path.join(DRIVERS_DIR, "**", "*.INF"), recursive=True):
        rel = os.path.relpath(path, DRIVERS_DIR)
        if re.search(r"(^|[\\/])win ?9x([\\/]|$)", rel, re.I):
            continue
        key = os.path.basename(path).lower()
        if key not in best or rel.count(os.sep) < os.path.relpath(best[key], DRIVERS_DIR).count(os.sep):
            best[key] = path
    return sorted(best.values())


def removable_driver(devs):
    """Có board đang chạy bằng gói driver CÀI THÊM (gỡ được) không — board chạy driver sẵn của Windows (dịch vụ «usbser», vd CH9102) thì
    «Gỡ driver» không có gì để gỡ. Dữ liệu không có trường dịch vụ (None) → cứ cho bấm, script tự báo."""
    return any(d.get("problem") == 0 and (d.get("service") is None or (d.get("service") or "").lower() not in ("", "usbser")) for d in devs or [])


def _driver_row():
    devs = windows_usb_serial()
    ok, note = judge_esp_driver(devs)
    if ok is not False:                      # đã có driver / chưa thấy board nào → không có gì để cài (có driver thì gỡ được)
        return _row("esp-driver", "Driver board ESP32 (USB-serial)", "Driver CP210x / CH340 để Windows mở được cổng COM của board", ok, note,
                    uninstall="Gỡ driver" if ok is True and removable_driver(devs) else "")
    if bundled_drivers():
        return _row("esp-driver", "Driver board ESP32 (USB-serial)", "Driver CP210x / CH340 để Windows mở được cổng COM của board", False,
                    note + " Thư mục «drivers» của bản cài đang có driver → bấm «Cài driver».", action="Cài driver")
    return _row("esp-driver", "Driver board ESP32 (USB-serial)", "Driver CP210x / CH340 để Windows mở được cổng COM của board", False,
                note + " Bấm «Cài driver»: app tải driver chính thức qua Windows Update rồi cài (cần mạng, Windows hỏi quyền quản trị). "
                "Muốn tự cài tay: trang tải driver của hãng ở dưới.",
                action="Cài driver", cmd=DRIVER_PAGES.get(missing_driver_chips(devs)[0], ""))


def check_tools():
    sysname = platform.system()
    rows = [_firmware_row()]
    if sysname == "Windows":
        rows += [_driver_row(), _apple_row()]
    rows.append(_tesseract_row(sysname))
    return rows


def overview():
    pkgs = check_packages()
    tools = check_tools()
    return {
        "system": system_info(),
        "packages": pkgs,
        "tools": tools,
        "pkgs_ok": sum(1 for p in pkgs if p["ok"]),
        "pkgs_total": len(pkgs),
        "tools_missing": sum(1 for t in tools if t["ok"] is False and not t["optional"]),
        "job": current_job(),                # việc cài / gỡ đang chạy → giao diện khoá mọi nút (kể cả khi trang được mở lại giữa chừng)
    }


# ------------------------- CÀI ĐẶT -------------------------
_JOB_LOCK = threading.Lock()
_JOB = {}


ORPHAN_MAX = 30 * 60                                 # việc nâng quyền bỏ dở (quá giờ) coi là còn chạy tối đa chừng này giây


ORPHAN_PID_MAX = 2 * 3600                            # tiến trình nâng quyền còn sống mà quá chừng này (cài / gỡ driver không lâu thế) → thôi chờ


def _boot_time():
    """Windows: thời điểm máy khởi động (giây, như time.time()); máy khác / lỗi → None."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        k = ctypes.WinDLL("kernel32")
        k.GetTickCount64.restype = ctypes.c_ulonglong
        return time.time() - k.GetTickCount64() / 1000.0
    except Exception:
        return None


def _filetime_unix(high, low):
    """FILETIME của Windows (số khoảng 100 ns kể từ 1601-01-01) → giây Unix."""
    return ((int(high) << 32) | int(low)) / 1e7 - 11644473600


def _pid_alive(pid, born_before=None):
    """Tiến trình `pid` còn chạy không. `born_before` (Windows): tiến trình phải được tạo TRƯỚC thời điểm đó (lần ghi nhật ký cuối của nó)
    — mã tiến trình được dùng lại cho một tiến trình mới sinh sau thì không tính. Windows: OpenProcess với quyền hỏi tối thiểu. App (quyền
    thường) MỞ ĐƯỢC tiến trình nâng quyền của chính nó (đã thử trên Windows 11 thật: đọc được cả thời điểm tạo) → khi đang hỏi về việc của
    app (`born_before`), bị từ chối truy cập = tiến trình của người khác / dịch vụ hệ thống đang mang mã đó → không phải việc của app. Không
    có `born_before`: bị từ chối = tiến trình CÓ tồn tại. Lỗi bất ngờ → coi như không còn (không khoá cả trại máy)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.restype, k.OpenProcess.argtypes = wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
            k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
            k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
            k.CloseHandle.argtypes = (wintypes.HANDLE,)
            h = k.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                if born_before is not None:
                    return False                            # việc của app thì mở được — không mở được = tiến trình khác mang mã này
                return ctypes.get_last_error() == 5         # ERROR_ACCESS_DENIED = có tiến trình, chỉ là không mở được
            try:
                code = wintypes.DWORD()
                if not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value != 259:    # STILL_ACTIVE
                    return False
                if born_before is not None:
                    ft = [wintypes.FILETIME() for _ in range(4)]
                    if k.GetProcessTimes(h, *[ctypes.byref(f) for f in ft]):
                        made = _filetime_unix(ft[0].dwHighDateTime, ft[0].dwLowDateTime)
                        if made > born_before + 2:
                            return False                    # sinh SAU lần ghi cuối của tiến trình cũ = mã tiến trình đã được dùng lại
                return True
            finally:
                k.CloseHandle(h)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def _orphan_job():
    """(Windows) Việc nâng quyền của lần trước VẪN đang chạy sau khi app thôi chờ (quá giờ → thư mục tạm được để nguyên): thư mục ipf_drv_*
    mà nhật ký chưa có dấu «IPF-END» (script nào cũng ghi khi kết thúc) và
      • có «IPF-PID» → tiến trình đó còn chạy VÀ sinh trước lần ghi cuối (mã tiến trình dùng lại không tính), tối đa ORPHAN_PID_MAX —
        không đoán theo giờ: tải lâu không ghi gì vẫn được tính, bị tắt thì hết bận ngay;
      • nhật ký có từ trước lần khởi động máy này → không thể còn chạy;
      • chưa có PID (hộp UAC còn mở, chưa khởi động, hay tệp .cmd của pnputil) → mới hơn ORPHAN_MAX.
    Đồng hồ máy lùi (thời điểm sửa ở tương lai) → bỏ qua, không khoá mãi. Không cần nhớ gì trong app — mở lại app vẫn thấy. Thư mục của việc
    ĐANG chạy bình thường cũng khớp, nhưng lúc đó _JOB đã có và khoá đang giữ."""
    if platform.system() != "Windows":
        return None
    boot = _boot_time()
    for d in glob.glob(os.path.join(glob.escape(tempfile.gettempdir()), "ipf_drv_*")):
        log = os.path.join(d, "result.log")
        try:
            last = max(os.path.getmtime(d), os.path.getmtime(log))
            with open(log, encoding="utf-8-sig", errors="replace") as f:
                said = f.read()
        except OSError:
            continue
        age = time.time() - last
        if "IPF-END" in said or not 0 <= age <= ORPHAN_PID_MAX or (boot is not None and last < boot):
            continue                                  # xong rồi · quá lâu / đồng hồ lùi · có từ TRƯỚC lần khởi động máy này (không thể còn chạy)
        pid = re.search(r"IPF-PID=(\d+)", said)
        if (_pid_alive(pid.group(1), born_before=last) if pid else age <= ORPHAN_MAX):
            return {"kind": "install", "name": "elevated", "since": time.time() - age, "label": "chờ Windows làm xong việc trước",
                    "detail": "App đã thôi chờ vì quá giờ nhưng Windows vẫn đang chạy việc cài / gỡ trước (hoặc hộp hỏi quyền còn mở). "
                              "Chờ nó xong — các nút tự mở lại."}
    return None


def shown(said):
    """Chữ nhật ký của script nâng quyền để HIỆN cho người dùng: bỏ các dòng đánh dấu nội bộ (IPF-END, IPF-PID, IPF-STEP)."""
    return re.sub(r"(?m)^IPF-(END|PID=\d+|STEP=\w+)\s*$\n?", "", str(said or "")).strip()


def current_job():
    """Việc cài / gỡ đang chạy ({kind, name, label, since}) hoặc None — kể cả việc nâng quyền bỏ dở vẫn đang chạy (_orphan_job)."""
    return dict(_JOB) or _orphan_job()


def _exclusive(kind, name, fn):
    """Chạy MỘT việc cài / gỡ một lúc. Việc thứ hai (bấm lại khi việc trước chưa xong, hay bấm nút khác) bị từ chối ngay — gặp trên máy
    Windows thật: bấm «Cài driver» lần nữa khi lần trước chưa xong → hai lần cài chạy song song, lần sau mở nhầm trang của hãng."""
    if not _JOB_LOCK.acquire(blocking=False):
        j = current_job() or {}
        return {"ok": False, "busy": True, "log": "Đang %s — chờ xong rồi bấm lại." % (j.get("label") or "cài / gỡ một mục khác")}
    orphan = _orphan_job()
    if orphan:
        _JOB_LOCK.release()
        return {"ok": False, "busy": True, "log": "Đang %s — chờ vài phút rồi bấm «Kiểm tra lại»." % orphan["label"]}
    try:
        _JOB.update(kind=kind, name=name, label=("cài " if kind == "install" else "gỡ ") + JOB_NAMES.get(name, name), since=time.time())
        return fn()
    finally:
        _JOB.clear()
        _JOB_LOCK.release()


def _run(cmd_list, timeout=600):
    try:
        p = subprocess.run(cmd_list, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + "\n" + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "Hết thời gian chờ."
    except Exception as e:
        return 1, str(e)


def pip_install(names):
    """Cài 1 hoặc nhiều gói pip vào venv. names = list hoặc 'all' (cài hết gói thiếu). Một việc cài / gỡ một lúc (_exclusive)."""
    return _exclusive("install", "pip", lambda: _pip_install(names))


def _pip_install(names):
    if names == "all" or not names:
        names = [p["name"] for p in check_packages() if not p["ok"]]
    if isinstance(names, str):
        names = [names]
    if not names:
        return {"ok": True, "log": "Không có gói nào thiếu."}
    # Chỉ cài các gói app CẦN (danh sách PACKAGES): tên khác — kể cả tuỳ chọn của pip như «--index-url …» hay địa chỉ git — bị từ chối,
    # vì `pip install <thứ bất kỳ>` là chạy mã bất kỳ trên máy này.
    known = {p[1] for p in PACKAGES}
    bad = [n for n in names if not isinstance(n, str) or n not in known]
    if bad:
        return {"ok": False, "log": "Chỉ cài được các gói app cần: %s. Bị từ chối: %s" % (", ".join(sorted(known)), ", ".join(map(str, bad)))}
    # Bản cài mang sẵn wheel của mọi thư viện → cài từ đó trước (không cần mạng, đúng bản đã thử); không có / không đủ thì mới lên mạng.
    wheels = wheel_dir()
    pin = os.path.join(ROOT, "constraints.txt")
    pin = ["-c", pin] if os.path.isfile(pin) else []           # bản cài ghim ĐÚNG bản của từng thư viện đã thử — cài lại cũng theo đó
    if wheels:
        rc, log = _run([VENV_PY, "-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--find-links", wheels, *pin, *names], timeout=900)
        if rc == 0:
            return {"ok": True, "log": ("(cài từ bộ wheel kèm theo — không cần mạng)\n" + log)[-4000:]}
        offline = "(cài từ bộ wheel kèm theo không được — thử tải từ mạng)\n" + log[-1500:] + "\n"
    else:
        offline = ""
    rc, log = _run([VENV_PY, "-m", "pip", "install", "--upgrade", *pin, *names], timeout=900)
    return {"ok": rc == 0, "log": (offline + log)[-4000:]}


def wheel_dir():
    """Thư mục wheel kèm bản cài (<thư mục cài>/wheels — bộ cài Windows lẫn macOS đều để lại đó). Chạy từ mã nguồn thì không có → None."""
    d = os.path.join(ROOT, "wheels")
    return d if os.path.isdir(d) and glob.glob(os.path.join(d, "*.whl")) else None


STALE_SECS = 6 * 3600                               # thư mục tạm để lại sau lần quá giờ: sau 6 giờ tiến trình nâng quyền chắc đã xong


def _sweep_stale(prefix="ipf_drv_"):
    """Dọn các thư mục tạm cũ của _run_elevated (chỉ còn sót sau lần quá giờ — xem 124 ở dưới)."""
    for d in glob.glob(os.path.join(glob.escape(tempfile.gettempdir()), prefix + "*")):
        try:
            if time.time() - os.path.getmtime(d) > STALE_SECS:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            pass


def _ps_err_text(err):
    """Lời lỗi PowerShell in ra stderr → chữ đọc được (bỏ vỏ «#< CLIXML <Objs>…» và mã xuống dòng _x000D__x000A_)."""
    t = re.sub(r"_x000[DA]_", " ", re.sub(r"<[^>]+>", " ", str(err or "").replace("#< CLIXML", "")))
    return re.sub(r"\s+", " ", t).strip()[-300:]


def _run_elevated(body, ext, timeout=300):
    """Chạy một script với quyền quản trị (Windows hỏi một lần — UAC) và đọc lại nhật ký nó ghi. `body(log_path)` trả nội dung script; script
    phải GHI NỐI vào log_path. Trả (mã thoát của PowerShell, chữ trong nhật ký — nhật ký trống thì chữ PowerShell in ra, rồi tới lời lỗi
    của nó). Mã 1223 = người dùng không cho quyền; 124 = quá giờ — khi đó thư mục tạm được ĐỂ NGUYÊN vì tiến trình nâng quyền có thể vẫn
    đang chạy và ghi vào đó (lần chạy sau dọn các thư mục cũ hơn STALE_SECS).
    Thư mục tạm của Python (mkdtemp — từ 3.12.4 trên Windows chỉ SYSTEM, Administrators và «OWNER RIGHTS» vào được: người khác không sửa được
    script trong lúc hộp UAC đang mở). Bẫy đã gặp trên máy thật: tệp do tiến trình NÂNG QUYỀN tạo ra có chủ là nhóm Administrators →
    «OWNER RIGHTS» thuộc về nhóm đó → app (quyền thường) không đọc lại được → cài xong mà báo «chưa cài được». Nên tệp nhật ký được app
    TẠO SẴN (chủ là người dùng); tiến trình nâng quyền chỉ ghi nối vào, chủ tệp không đổi → app đọc được.
    Cách trao đường dẫn (cả .ps1 lẫn .cmd) đã chạy thử trên Windows 11 thật với thư mục tạm tên «ipf_O'Neil O’Hara (Work) 50%_…»."""
    _sweep_stale()
    tmp = tempfile.mkdtemp(prefix="ipf_drv_")
    rc = None
    try:
        log_path, script = os.path.join(tmp, "result.log"), os.path.join(tmp, "run" + ext)
        open(log_path, "w", encoding="utf-8").close()
        if ext == ".cmd":
            with open(script, "w", encoding="utf-8", newline="\r\n") as f:
                f.write(body(log_path))
            # /s: cmd chỉ bỏ cặp nháy NGOÀI CÙNG → đường dẫn có dấu cách + ( ) & ^ (vd «C:\Users\Tran (Work)») vẫn nguyên
            launch = "-FilePath $env:ComSpec -ArgumentList '/s', '/c', %s" % _ps_str('""%s""' % script)
        else:
            # .ps1 có BOM: PowerShell 5.1 đọc tệp không BOM theo bảng mã ANSI → đường dẫn có dấu (tên người dùng tiếng Việt) bị hỏng
            with open(script, "w", encoding="utf-8-sig", newline="\r\n") as f:
                f.write(body(log_path))
            launch = ("-FilePath powershell.exe -ArgumentList '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', %s"
                      % _ps_str('"%s"' % script))
        ps = "try { $p = Start-Process %s -Verb RunAs -Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode } catch { exit 1223 }" % launch
        rc, out, err = _powershell(ps, timeout=timeout + 20)    # 124 = quá giờ (tiến trình nâng quyền có thể vẫn đang chạy)
        try:
            with open(log_path, "r", encoding="utf-8-sig", errors="replace") as f:
                said = f.read().replace("\ufeff", "").strip()
        except OSError:
            said = ""
        return rc, said or out.strip() or _ps_err_text(err)
    finally:
        if rc != 124:
            shutil.rmtree(tmp, ignore_errors=True)


PS_QUOTES = "'\u2018\u2019\u201a\u201b"               # PowerShell coi CẢ nháy cong là nháy đơn (vd thư mục người dùng «O’Neil»)


def _ps_str(s):
    """Chuỗi PowerShell trong nháy đơn: mọi ký tự nháy đơn (kể cả nháy cong) bên trong được nhân đôi."""
    return "'" + "".join(c * 2 if c in PS_QUOTES else c for c in str(s)) + "'"


def hardware_ids(devs):
    """Mã phần cứng (vd «usb\\vid_10c4&pid_ea60», chữ thường) của các board đang THIẾU driver — để hỏi Windows Update đúng driver."""
    bad = set(missing_driver_chips(devs))
    out = []
    for d in devs or []:
        m = re.match(r"(USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4})", str(d.get("id") or ""), re.I)
        if d["chip"] in bad and m and m.group(1).lower() not in out:
            out.append(m.group(1).lower())
    return out


WU_SCRIPT = r"""$ErrorActionPreference = 'Stop'
$log = %(log)s
function W($m) { Add-Content -LiteralPath $log -Value $m -Encoding UTF8 }
try {
  W 'IPF-STEP=start'
  W ('IPF-PID=' + $PID)
  $want = @(%(want)s)
  $s = New-Object -ComObject Microsoft.Update.Session
  # ServerSelection 2 = máy chủ Windows Update của Microsoft, không hỏi WSUS nội bộ của máy công ty (WSUS thường không có driver).
  # Chưa thử trên máy có WSUS; trên máy thường cho cùng kết quả với mặc định (đã thử trên Windows 11 thật).
  $q = $s.CreateUpdateSearcher(); $q.Online = $true; $q.ServerSelection = 2
  W 'IPF-STEP=search'
  $r = $q.Search("IsInstalled=0 and Type='Driver'")
  $pick = New-Object -ComObject Microsoft.Update.UpdateColl
  foreach ($u in $r.Updates) {
    $h = ([string]$u.DriverHardwareID).ToLower()
    if (-not $h) { continue }
    foreach ($w in $want) {
      if ($h -eq $w -or $h.StartsWith($w + '&')) { W ('IPF-PICK=' + $u.Title); if (-not $u.EulaAccepted) { $u.AcceptEula() }; [void]$pick.Add($u); break }
    }
  }
  if ($pick.Count -eq 0) { W 'IPF-WU=none'; exit 0 }
  W 'IPF-STEP=download'
  $d = $s.CreateUpdateDownloader(); $d.Updates = $pick; $dr = $d.Download(); W ('IPF-DL={0} 0x{1:X8}' -f [int]$dr.ResultCode, $dr.HResult)
  if ($dr.ResultCode -ne 2 -and $dr.ResultCode -ne 3) { exit 0 }
  W 'IPF-STEP=install'
  $i = $s.CreateUpdateInstaller(); $i.Updates = $pick
  if ($i.RebootRequiredBeforeInstallation) { W 'IPF-NEEDREBOOT'; exit 0 }
  $ir = $i.Install()
  W ('IPF-INST={0} 0x{1:X8}' -f [int]$ir.ResultCode, $ir.HResult)
  for ($k = 0; $k -lt $pick.Count; $k++) {
    $ur = $ir.GetUpdateResult($k); W ('IPF-UPD={0}|0x{1:X8}|{2}' -f [int]$ur.ResultCode, $ur.HResult, $pick.Item($k).Title)
  }
  W ('IPF-REBOOT=' + $ir.RebootRequired)
} catch { W ('IPF-ERR=' + $_.Exception.Message) } finally { W 'IPF-END' }
"""


def install_drivers_wu(hwids):
    """Windows: tải + cài driver CHÍNH THỨC cho các mã phần cứng `hwids` qua Windows Update (Microsoft phát — ta không phát hành lại tệp nào
    nên repo vẫn công khai được). Máy thử không tự cài driver khi cắm board (máy khác có thể tự cài), nhưng hỏi Windows Update đúng mã
    phần cứng thì có. Đã chạy thật trên Windows 11 (2026-11-29): gỡ driver CP210x → bấm «Cài driver» trong app → UAC «Yes» → cài
    «Silicon Laboratories Inc. - Ports - 11.2.0.167», báo xong đúng, board nhận cổng COM; bấm «No» → báo từ chối quyền. API của Windows
    Update không cho tải / cài từ phiên đăng nhập từ xa (SSH → E_ACCESSDENIED) — chỉ chạy từ app trên chính máy đó.
    Cần quyền quản trị (UAC) và mạng.
    Trả {ok, log[, none | failed]}: none = Windows Update không có driver cho máy này; failed = Windows Update không dùng được trên máy này
    (lỗi trước khi tìm thấy driver: dịch vụ tắt, mạng, chính sách, script không chạy được, dừng giữa chừng). Lỗi SAU khi đã tìm thấy driver
    (chấp nhận điều khoản / tải / cài, dừng giữa chừng trước khi tải, máy chờ khởi động lại, cài xong mà không driver nào cài được) không
    tính là failed — bấm lại sau ít phút có thể được."""
    if not hwids:
        return {"ok": False, "log": "Không có board nào đang thiếu driver."}
    rc, said = _run_elevated(lambda log: WU_SCRIPT % {"log": _ps_str(log), "want": ", ".join(_ps_str(h) for h in hwids)}, ".ps1", timeout=600)
    if rc == 1223:
        return {"ok": False, "log": "Chưa cài: bạn đã không cho quyền quản trị (hộp hỏi của Windows). Bấm «Cài driver» lại và chọn Yes."}
    if rc == 124:
        return {"ok": False, "log": "Quá 10 phút chưa có kết quả — Windows Update có thể vẫn đang tải / cài ở chế độ nền (mạng chậm?), hoặc hộp "
                                   "hỏi quyền của Windows vẫn đang chờ bạn bấm. Chờ vài phút rồi bấm «Kiểm tra lại»; vẫn chưa có driver thì bấm "
                                   "«Cài driver» lần nữa."}
    picks = [p.strip() for p in re.findall(r"IPF-PICK=(.+)", said)]
    found = "; ".join(picks)
    steps = re.findall(r"IPF-STEP=(\w+)", said)
    last = steps[-1] if steps else ""
    err = re.search(r"IPF-ERR=(.+)", said)
    # ResultCode của Windows Update: 2 = xong, 3 = xong nhưng có lỗi nhỏ, 4 = hỏng, 5 = bị huỷ; kèm HRESULT (0x…) của bước đó
    inst = re.search(r"IPF-INST=(\d+)(?: (0x[0-9A-Fa-f]{8}))?", said)
    done = bool(inst) and inst.group(1) in ("2", "3")
    if err and not done and picks:
        # đã thấy driver rồi mới lỗi (chấp nhận điều khoản / tải / cài) → bấm lại có thể được
        stage = {"download": "tải", "install": "cài"}.get(last, "chuẩn bị tải")
        return {"ok": False, "log": "Windows Update đã tìm thấy driver (%s) nhưng %s bị lỗi: %s. Bấm «Cài driver» lại sau ít phút; vẫn lỗi thì "
                                   "tải driver ở trang của hãng." % (found, stage, wu_error_text(err.group(1)))}
    if err and not done:
        return {"ok": False, "failed": True, "log": "Windows Update không dùng được: %s" % wu_error_text(err.group(1))}
    if "IPF-WU=none" in said:
        return {"ok": False, "none": True, "log": "Windows Update không có driver cho board này."}
    if not steps:
        # script nâng quyền không chạy tới dòng đầu (vd chính sách chỉ cho chạy script có chữ ký, hoặc PowerShell bị chặn)
        return {"ok": False, "failed": True, "log": "Không chạy được bước cài qua Windows Update trên máy này (có thể chính sách của máy chặn chạy script). "
                                                 "Chi tiết: %s" % (shown(said)[-200:] or "không có")}
    if last in ("start", "search") and picks:
        return {"ok": False, "log": "Windows Update đã tìm thấy driver (%s) nhưng dừng giữa chừng trước khi tải. Bấm «Cài driver» lại." % found}
    if last in ("start", "search"):
        # có chạy nhưng dừng trước khi biết có driver hay không (vd tiến trình bị tắt giữa chừng) — chưa tìm thấy gì để bấm lại cho
        return {"ok": False, "failed": True, "log": "Windows Update dừng giữa chừng khi đang tìm driver. Chi tiết: %s" % shown(said)[-200:]}
    dl = re.search(r"IPF-DL=(\d+)(?: (0x[0-9A-Fa-f]{8}))?", said)
    if dl and dl.group(1) not in ("2", "3"):
        return {"ok": False, "log": "Windows Update chưa tải được driver (%s, mã %s%s). Kiểm tra mạng rồi bấm «Cài driver» lại; vẫn lỗi thì tải "
                                   "driver ở trang của hãng." % (found, dl.group(1), _hresult(dl.group(2)))}
    if "IPF-NEEDREBOOT" in said:
        return {"ok": False, "log": "Windows Update đã tải driver (%s) nhưng Windows cần KHỞI ĐỘNG LẠI MÁY trước khi cài thêm (đang chờ hoàn tất "
                                   "bản cập nhật trước). Khởi động lại máy rồi bấm «Cài driver» lần nữa." % found}
    upd = re.findall(r"IPF-UPD=(\d+)\|(0x[0-9A-Fa-f]{8})\|(.+)", said)
    bad = ["%s — %s" % (t.strip(), wu_error_text(h) if int(h, 16) else "mã %s" % c) for c, h, t in upd if c not in ("2", "3")]
    good = [t.strip() for c, h, t in upd if c in ("2", "3")] if upd else (picks if inst and inst.group(1) == "2" else [])
    reboot = "\n(Cần khởi động lại máy để hoàn tất.)" if "IPF-REBOOT=True" in said else ""
    late = "\n(Sau khi cài, Windows Update báo thêm lỗi: %s)" % wu_error_text(err.group(1)) if err else ""
    if not done or not good:
        why = "mã %s%s" % (inst.group(1), _hresult(inst.group(2))) if inst else "không rõ kết quả: %s" % (shown(said)[-200:] or "trống")
        return {"ok": False, "log": "Windows Update chưa cài được driver (%s). Bấm «Cài driver» lại sau ít phút, hoặc tải driver ở trang của hãng.%s%s"
                                   % ("; ".join([why] + bad), reboot, late)}
    part = "\n(Có driver chưa cài được: %s)" % "; ".join(bad) if bad else ""         # 3 = xong nhưng có cái hỏng (nhiều driver một lúc)
    return {"ok": True, "log": "Đã cài qua Windows Update: %s. Rút board ra cắm lại nếu chưa thấy cổng COM.%s%s%s"
                               % ("; ".join(good), part, reboot, late)}


DRIVER_UNINSTALL_SCRIPT = r"""$ErrorActionPreference = 'Stop'
$log = %(log)s
function W($m) { Add-Content -LiteralPath $log -Value $m -Encoding UTF8 }
function InfOf($d) { (Get-PnpDeviceProperty -InstanceId $d.PNPDeviceID -KeyName DEVPKEY_Device_DriverInfPath -ErrorAction SilentlyContinue).Data }
try {
  W 'IPF-STEP=start'
  W ('IPF-PID=' + $PID)
  # board USB-serial đang cắm (ĐÚNG cặp VID / PID của chip board) và gói driver CÀI THÊM (oemNN.inf) đang gắn với chúng
  $boards = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPDeviceID -match '(%(ids)s)' -and $_.Present -ne $false })
  W ('IPF-DEVS=' + $boards.Count)
  $infs = @($boards | ForEach-Object { InfOf $_ } | Where-Object { $_ -match '^oem\d+\.inf$' } | Sort-Object -Unique)
  W ('IPF-ACTIVE=' + ($infs -join ','))
  if ($infs.Count -eq 0) { W 'IPF-NONE'; exit 0 }
  # cùng gói đó mà còn bản khác trong kho driver (vd bản của hãng + bản của Windows Update) → gỡ luôn, không thì Windows lấy bản kia gắn lại
  $drv = @()
  try { $drv = @(Get-WindowsDriver -Online) } catch { W ('IPF-NOTE=không đọc được kho driver (' + $_.Exception.Message + ') — chỉ gỡ gói đang gắn với board') }
  $names = @($drv | Where-Object { $infs -contains $_.Driver } | ForEach-Object { [IO.Path]::GetFileName([string]$_.OriginalFileName).ToLower() } |
    Where-Object { $_ } | Sort-Object -Unique)
  $pk = @(@($drv | Where-Object { $names -contains [IO.Path]::GetFileName([string]$_.OriginalFileName).ToLower() } | ForEach-Object { $_.Driver }) + $infs |
    Sort-Object -Unique)
  # «/uninstall» gỡ gói khỏi MỌI thiết bị đang dùng nó → gói nào còn gắn với thiết bị KHÔNG phải board (vd mạch gỡ lỗi khác cùng hãng) thì bỏ qua
  $bound = @(Get-CimInstance Win32_PnPSignedDriver | Where-Object { $_.InfName -and $pk -contains $_.InfName })
  $ErrorActionPreference = 'Continue'
  foreach ($p in $pk) {
    $others = @($bound | Where-Object { $_.InfName -eq $p -and [string]$_.DeviceID -notmatch '(%(ids)s)' } | ForEach-Object { [string]$_.DeviceName + ' (' + [string]$_.DeviceID + ')' })
    if ($others.Count -gt 0) { W ('IPF-SKIP={0}|{1}' -f $p, ($others -join '; ')); continue }
    $out = (& pnputil.exe /delete-driver $p /uninstall 2>&1 | Out-String) -replace '\s+', ' '
    W ('IPF-DEL={0}|{1}|{2}' -f $p, $LASTEXITCODE, $out.Trim())
  }
  # kiểm lại: board còn gắn gói cài thêm nào không (gói bị bỏ qua, hay Windows vừa gắn lại một bản khác)
  Start-Sleep -Seconds 2
  $now = @(Get-CimInstance Win32_PnPEntity | Where-Object { $_.PNPDeviceID -match '(%(ids)s)' -and $_.Present -ne $false })
  W ('IPF-AFTER=' + (@($now | ForEach-Object { InfOf $_ } | Where-Object { $_ -match '^oem\d+\.inf$' } | Sort-Object -Unique) -join ','))
} catch { W ('IPF-ERR=' + $_.Exception.Message) } finally { W 'IPF-END' }
"""


def board_id_pattern():
    """Biểu thức PowerShell -match khớp ĐÚNG các cặp VID / PID của chip board (UART_CHIPS) — không cả hãng: máy có thể cắm thiết bị khác
    của Silicon Labs / WCH / FTDI (vd mạch nạp CH341A 1A86:5512) mà driver của nó không được đụng. «[&+]»: thiết bị con của FTDI có dạng
    FTDIBUS\\VID_0403+PID_6001."""
    return "|".join("VID_%04X[&+]PID_%04X" % (v, p) for v, p in sorted(UART_CHIPS))


def uninstall_drivers():
    """Windows: gỡ driver của board — gói driver cài thêm (oemNN.inf) đang gắn với board USB-serial, cùng các bản khác của gói đó trong kho
    driver — bằng `pnputil /delete-driver <gói> /uninstall`. Driver sẵn của Windows thì không đụng. Gói còn gắn với thiết bị KHÁC (không
    phải board — vd mạch gỡ lỗi cùng hãng) thì bỏ qua và báo: «/uninstall» gỡ gói khỏi mọi thiết bị dùng nó. Gỡ xong kiểm lại board còn gói
    nào không. Hỏi quyền quản trị một lần (UAC)."""
    rc, said = _run_elevated(lambda log: DRIVER_UNINSTALL_SCRIPT % {"log": _ps_str(log), "ids": board_id_pattern()}, ".ps1", timeout=300)
    if rc == 1223:
        return {"ok": False, "log": "Chưa gỡ: bạn đã không cho quyền quản trị (hộp hỏi của Windows). Bấm «Gỡ driver» lại và chọn Yes."}
    if rc == 124:
        return {"ok": False, "log": "Gỡ driver quá 5 phút chưa xong (hoặc hộp hỏi quyền của Windows vẫn đang chờ bạn bấm). Chờ vài phút rồi bấm "
                                   "«Kiểm tra lại»."}
    err = re.search(r"IPF-ERR=(.+)", said)
    if err:
        return {"ok": False, "log": "Không gỡ được driver: %s" % err.group(1).strip()[:300]}
    if "IPF-NONE" in said:
        if re.search(r"IPF-DEVS=0\b", said):
            return {"ok": False, "log": "Không thấy board nào đang cắm — cắm board rồi bấm «Kiểm tra lại»."}
        return {"ok": False, "log": "Board đang dùng driver sẵn của Windows (không phải gói cài thêm) — không có gì để gỡ."}
    dels = re.findall(r"IPF-DEL=([^|\r\n]+)\|(-?\d+)\|(.*)", said)
    skips = re.findall(r"IPF-SKIP=([^|\r\n]+)\|(.*)", said)
    after = (re.search(r"IPF-AFTER=(.*)", said) or [None, ""])[1].strip()
    notes = [n.strip() for n in re.findall(r"IPF-NOTE=(.+)", said)]
    if not dels and not skips:
        return {"ok": False, "log": "Không rõ kết quả gỡ driver: %s" % (shown(said)[-300:] or "trống")}
    # pnputil: 0 = xong · 3010 = xong, cần khởi động lại
    lines = ["%s: %s" % (p, "đã gỡ" if c in ("0", "3010") else "lỗi (mã %s) — %s" % (c, t.strip()[:200])) for p, c, t in dels]
    lines += ["%s: KHÔNG gỡ — gói này còn phục vụ thiết bị khác: %s" % (p, t.strip()[:300]) for p, t in skips]
    lines += ["(%s)" % n[:300] for n in notes]
    if after:
        lines.append("Board VẪN đang dùng gói driver %s (gói bị bỏ qua ở trên, hoặc Windows vừa tự gắn lại một bản khác) — bấm «Kiểm tra lại»." % after)
    reboot = "\n(Cần khởi động lại máy để hoàn tất.)" if any(c == "3010" for _p, c, _t in dels) else ""
    text = "\n".join(lines) + reboot
    if dels and all(c in ("0", "3010") for _p, c, _t in dels) and not skips and not after:
        return {"ok": True, "log": "Đã gỡ driver của board:\n%s\nMuốn dùng lại: bấm «Cài driver»." % text}
    return {"ok": False, "log": "Gỡ driver chưa xong:\n%s" % text}


def _hresult(h):
    """«: <lời giải thích>» cho mã HRESULT khác 0 (để nối vào câu báo); 0 hoặc không có → chuỗi rỗng."""
    return ": " + wu_error_text(h) if h and int(h, 16) else ""


WU_ERRORS = {                                       # mã lỗi hay gặp của Windows Update → câu cho người vận hành
    "0x80070422": "dịch vụ Windows Update đang bị tắt trên máy này",
    "0x8024401c": "hết thời gian chờ máy chủ Windows Update — kiểm tra mạng / proxy",
    "0x8024402c": "không kết nối được Windows Update — kiểm tra mạng / proxy",
    "0x80072ee2": "hết thời gian chờ khi kết nối Windows Update — kiểm tra mạng",
    "0x80072efd": "không kết nối được Windows Update — kiểm tra mạng",
    "0x80072ee7": "không tìm được máy chủ Windows Update — máy đang không có mạng?",
    "0x80240016": "Windows đang cài một bản cập nhật khác hoặc đang chờ khởi động lại máy — Windows nhắc khởi động lại thì khởi động lại, "
                  "không thì chờ vài phút rồi bấm lại",
    "0x80070005": "Windows từ chối quyền (đã gặp khi chạy qua SSH) — mở app ngay trên máy rồi bấm lại",
    "0x8024002e": "chính sách của máy cấm kết nối thẳng tới Windows Update (máy công ty)",
}


def wu_error_text(msg):
    """Lời lỗi của Windows Update (thường kèm mã HRESULT) → câu dễ hiểu, giữ nguyên văn ngắn ở cuối để tra."""
    m = re.search(r"0x[0-9A-Fa-f]{8}", str(msg))
    known = WU_ERRORS.get(m.group(0).lower()) if m else None
    raw = str(msg).strip()[:200]
    return "%s (%s)" % (known, raw) if known else raw


def install_drivers():
    """Windows: cài các driver trong <thư mục cài>/drivers bằng `pnputil /add-driver <tệp .inf> /install` — TỪNG tệp một (Microsoft khuyên vậy để
    mã trả về có nghĩa). Cần quyền quản trị → Windows hỏi một lần (UAC). Tiến trình được nâng quyền không trả chữ về được, nên nó ghi kết
    quả ra tệp tạm rồi ta đọc lại."""
    infs = bundled_drivers()
    if not infs:
        return {"ok": False, "manual": True, "log": "Thư mục «drivers» của bản cài không có driver nào. Tải driver ở trang của hãng rồi cài."}

    def body(log_path):
        lines = ["@echo off", "chcp 65001 >nul"]           # tệp này viết UTF-8; không có dòng chcp cmd đọc theo bảng mã OEM → đường dẫn có dấu hỏng
        log = log_path.replace("%", "%%")                  # trong tệp .cmd «%» mở tên biến → «%%» mới là chữ «%»
        for inf in infs:
            lines += ['pnputil /add-driver "%s" /install >> "%s" 2>&1' % (inf.replace("%", "%%"), log), 'echo IPF-RC=%%errorlevel%% >> "%s"' % log]
        lines.append('echo IPF-END >> "%s"' % log)          # dấu «đã xong» (xem _orphan_job)
        return "\n".join(lines) + "\n"
    rc, said = _run_elevated(body, ".cmd")
    if rc == 1223:
        return {"ok": False, "log": "Chưa cài: bạn đã không cho quyền quản trị (hộp hỏi của Windows). Bấm «Cài driver» lại và chọn Yes."}
    if rc == 124:
        return {"ok": False, "log": "pnputil chạy quá 5 phút chưa xong (hoặc hộp hỏi quyền của Windows vẫn đang chờ bạn bấm). Chờ vài phút rồi bấm "
                                   "«Kiểm tra lại»; vẫn chưa có driver thì bấm «Cài driver» lần nữa."}
    # pnputil: 0 = xong · 259 = máy đã có driver bằng / mới hơn, hoặc chưa cắm board khớp (driver vẫn vào kho) · 3010 = xong, cần khởi động lại
    codes = [int(c) for c in re.findall(r"IPF-RC=(-?\d+)", said)]
    ok = len(codes) == len(infs) and all(c in (0, 259, 3010) for c in codes)
    tail = "\n(Cần khởi động lại máy để hoàn tất.)" if 3010 in codes else ""
    text = re.sub(r"IPF-RC=", "mã trả về: ", shown(said))[-3000:]
    return {"ok": ok, "log": (text + tail) if ok else ("pnputil chưa cài được (mã %s):\n%s" % (codes or rc, text))}


def _open(url):
    os.startfile(url)                                   # Windows: mở bằng chương trình mặc định (trình duyệt / Microsoft Store)


def tool_install(name):
    """Bấm nút ở một mục của «công cụ hệ thống». Trả {ok, log[, manual, cmd, busy]}; manual = app đã mở chỗ cần làm / đưa lệnh, phần còn lại
    làm tay; busy = đang có việc cài / gỡ khác (không chạy)."""
    return _exclusive("install", name, lambda: _tool_install(name))


def tool_uninstall(name):
    """Bấm nút «Gỡ» ở một mục của «công cụ hệ thống». Trả như tool_install."""
    return _exclusive("uninstall", name, lambda: _tool_uninstall(name))


def _tool_uninstall(name):
    sysname = platform.system()
    if name == "esp-driver" and sysname == "Windows":
        return uninstall_drivers()
    if name == "tesseract":
        import ocr
        path = ocr.find_tesseract()
        cmds = TESSERACT_UNINSTALL.get(sysname, [])
        if not path:
            return {"ok": False, "log": "tesseract chưa cài — không có gì để gỡ."}
        if not _tesseract_removable(sysname, path):
            return {"ok": False, "manual": True, "cmd": "; ".join(cmds),
                    "log": "Không tự gỡ được từ app (%s không phải do trình quản lý gói cài, hoặc cần quyền sudo).%s"
                           % (path, ("\nMở Terminal và chạy:\n  " + "; ".join(cmds)) if cmds else "")}
        logs, rc = [], 1
        for c in cmds:
            rc, out = _run(c.split(), timeout=600)
            logs.append("$ %s\n%s" % (c, out))
        return {"ok": rc == 0, "log": "\n".join(logs)[-4000:]}
    return {"ok": False, "log": "Mục này không gỡ được từ app."}


def _tool_install(name):
    sysname = platform.system()
    if name == "esp-driver" and sysname == "Windows":
        if bundled_drivers():
            return install_drivers()
        devs = windows_usb_serial()
        if devs is None:
            return {"ok": False, "log": "Không hỏi được Windows danh sách thiết bị USB (PowerShell lỗi). Bấm «Kiểm tra lại» rồi thử lại."}
        chips = missing_driver_chips(devs)
        if not chips:
            return {"ok": False, "log": "Không có board nào đang thiếu driver."}
        hw = hardware_ids(devs)
        r = install_drivers_wu(hw) if hw else {"ok": False, "failed": True,
                                               "log": "Không đọc được mã phần cứng của board %s để hỏi Windows Update" % chips[0]}
        if not (r.get("none") or r.get("failed")):
            return r                                          # cài xong, hoặc lỗi mà bấm lại có thể được (từ chối quyền, cài hỏng giữa chừng)
        # Windows Update không có driver / không dùng được trên máy này → trang tải driver của hãng (tự làm tay)
        url = DRIVER_PAGES.get(chips[0], "")
        why = "Windows Update không có driver cho %s" % chips[0] if r.get("none") else r["log"]
        try:
            _open(url)
            return {"ok": False, "manual": True, "cmd": url,
                    "log": "%s — đã mở trang tải driver của hãng. Tải bản cho Windows, cài, rút board ra cắm lại rồi bấm «Kiểm tra lại»." % why}
        except Exception as e:
            return {"ok": False, "manual": True, "cmd": url, "log": "%s. Mở tay trang của hãng: %s (%s)" % (why, url, e)}
    if name == "apple-usb" and sysname == "Windows":
        if not usbmuxd_listening() and apple_installed() == "store":
            return start_apple_service()
        try:
            _open(APPLE_STORE)                                     # mở đúng trang «Apple Devices» trong Microsoft Store
            return {"ok": False, "manual": True, "cmd": APPLE_STORE_WEB,
                    "log": "Đã mở Microsoft Store ở trang «Apple Devices». Cài xong mở nó một lần, cắm iPhone, rồi bấm «Kiểm tra lại»."}
        except Exception as e:
            return {"ok": False, "manual": True, "cmd": APPLE_STORE_WEB, "log": "Không mở được Microsoft Store (%s). Mở tay địa chỉ: %s" % (e, APPLE_STORE_WEB)}
    if name == "tesseract":
        cmd = TESSERACT_CMD.get(sysname, "")
        if (sysname == "Darwin" and shutil.which("brew")) or (sysname == "Windows" and shutil.which("winget")):
            rc, log = _run(cmd.split(), timeout=900)
            return {"ok": rc == 0, "log": log[-4000:], "cmd": cmd}
        return {"ok": False, "manual": True, "cmd": cmd,
                "log": "Không tự cài được từ app (cần quyền sudo hoặc chưa có trình quản lý gói).\nMở Terminal và chạy lệnh:\n  " + cmd}
    return {"ok": False, "log": "Mục này không có gì để cài."}
