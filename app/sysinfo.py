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
import glob, json, platform, re, shutil, socket, subprocess, sys, os, tempfile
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
# mất chữ ký), WCH không ghi điều khoản cho gói .zip. Máy có mạng thì Windows thường tự tải khi cắm board; máy không mạng: tải ở trang của
# hãng rồi cài, hoặc giải nén gói driver vào thư mục dưới đây (mỗi driver một thư mục con) để nút «Cài driver» cài từ đó.
DRIVERS_DIR = os.path.join(ROOT, "drivers")
DRIVER_PAGES = {
    "CP2102": "https://www.silabs.com/developers/usb-to-uart-bridge-vcp-drivers",
    "CH340":  "https://www.wch-ic.com/downloads/CH341SER_EXE.html",
    "CH9102": "https://www.wch-ic.com/downloads/CH343SER_EXE.html",
    "FT232":  "https://ftdichip.com/drivers/vcp-drivers/",
}
APPLE_STORE = "ms-windows-store://pdp/?ProductId=9NP83LWLPZ9K"      # «Apple Devices» trên Microsoft Store
APPLE_STORE_WEB = "https://apps.microsoft.com/detail/9NP83LWLPZ9K"
USBMUXD_PORT = 27015                                 # Apple Mobile Device Service nghe ở 127.0.0.1:27015 (pymobiledevice3 nối vào đây)
TESSERACT_CMD = {
    "Darwin":  "brew install tesseract tesseract-lang",
    "Linux":   "sudo apt install -y tesseract-ocr tesseract-ocr-vie",
    "Windows": "winget install UB-Mannheim.TesseractOCR",
}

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
    """Bộ đọc chữ app đang dùng (Apple Vision / RapidOCR / không có — kèm lý do)."""
    try:
        import ocr
        return ocr.engine_name() if ocr.available() else "không có — " + ocr.why_unavailable()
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
def _row(name, title, desc, ok, note="", optional=False, action="", cmd=""):
    return {"name": name, "title": title, "desc": desc, "ok": ok, "optional": bool(optional), "note": note, "action": action, "cmd": cmd}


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


def _tesseract_row(sysname):
    import ocr
    path = ocr.find_tesseract()
    can = (sysname == "Darwin" and shutil.which("brew")) or (sysname == "Windows" and shutil.which("winget"))
    return _row("tesseract", "tesseract", "Bộ đọc chữ dự phòng — tuỳ chọn (bộ đọc chính là Apple Vision / RapidOCR đã có sẵn)", path is not None,
                path or "Chưa cài — không sao, app vẫn đọc chữ bằng bộ đọc chính.", optional=True,
                action="" if path else ("Cài" if can else ""), cmd="" if path else TESSERACT_CMD.get(sysname, ""))


def usbmuxd_listening(timeout=0.5) -> bool:
    """Windows: dịch vụ nhận iPhone qua USB của Apple (Apple Mobile Device Service — đi kèm «Apple Devices» / iTunes) đang nghe không."""
    try:
        with socket.create_connection(("127.0.0.1", USBMUXD_PORT), timeout=timeout):
            return True
    except OSError:
        return False


def apple_installed():
    """Windows: máy ĐÃ CÀI phần mềm của Apple chưa (dịch vụ «Apple Mobile Device Service», hoặc app Store «Apple Devices» / iTunes) — kể cả khi
    dịch vụ lúc này chưa chạy. True / False; None = không hỏi được."""
    ps = ("$s = Get-Service -DisplayName 'Apple Mobile Device Service' -ErrorAction SilentlyContinue; "
          "$a = Get-AppxPackage -Name '*Apple*Devices*' -ErrorAction SilentlyContinue; $i = Get-AppxPackage -Name '*iTunes*' -ErrorAction SilentlyContinue; "
          "if ($s -or $a -or $i) { 'IPF-APPLE=yes' } else { 'IPF-APPLE=no' }")
    rc, out, _err = _powershell(ps)
    if "IPF-APPLE=yes" in out:
        return True
    return False if "IPF-APPLE=no" in out else None


def _apple_row():
    title, desc = "Apple Devices (nhận iPhone qua USB)", "Phần mềm của Apple để Windows nói chuyện được với iPhone — thiếu thì app không thấy iPhone, không chụp được màn hình"
    if usbmuxd_listening():
        return _row("apple-usb", title, desc, True, "Dịch vụ Apple Mobile Device đang chạy.")
    if apple_installed():
        # đã cài mà dịch vụ chưa nghe: KHÔNG phải «thiếu» (không tính vào huy hiệu) — chỉ cần mở app của Apple / cắm iPhone
        return _row("apple-usb", title, desc, None, "Đã cài nhưng dịch vụ nhận iPhone chưa chạy. Mở «Apple Devices» (hoặc iTunes) một lần, cắm iPhone, "
                    "bấm «Tin cậy» trên máy rồi bấm «Kiểm tra lại».")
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
          "Select-Object Name, PNPDeviceID, PNPClass, ConfigManagerErrorCode, Present | ConvertTo-Json -Compress")
    rc, out, _err = _powershell(ps)
    if rc != 0:
        return None
    return parse_usb_serial(out)


def parse_usb_serial(text):
    """Chữ JSON của lệnh PowerShell ở trên → [{chip, name, cls, problem}] (chỉ giữ chip USB-serial của board ESP32). Rỗng = không thấy thiết bị nào."""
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
        out.append({"chip": chip, "name": str(d.get("Name") or chip), "cls": str(d.get("PNPClass") or ""), "problem": problem})
    return out


def judge_esp_driver(devs):
    """(ok, câu nói rõ tình trạng) từ danh sách của windows_usb_serial(). Board có driver = Device Manager không báo mã lỗi cho nó."""
    if devs is None:
        return None, "Không hỏi được Windows về thiết bị USB (PowerShell không chạy được)."
    if not devs:
        return None, ("Windows KHÔNG thấy board ESP32 nào đang cắm (chip %s). Đã cắm mà vẫn vậy: đổi cáp (cáp chỉ sạc không truyền dữ liệu) hoặc "
                      "đổi cổng USB — lỗi này không phải do thiếu driver." % " / ".join(sorted(set(UART_CHIPS.values()))))
    bad = missing_driver_chips(devs)
    if bad:
        return False, ("Windows thấy board (%s) nhưng CHƯA có driver. Máy có mạng: rút ra cắm lại, Windows thường tự tải driver. Không được thì cài "
                       "driver của hãng." % ", ".join(bad))
    return True, "%d board đã có driver: %s." % (len(devs), "; ".join(d["name"] for d in devs)[:200])


def missing_driver_chips(devs):
    """Tên các chip mà Windows thấy nhưng chưa có driver: Device Manager báo mã lỗi (28 = chưa cài driver…). KHÔNG đòi thiết bị thuộc lớp
    «Ports»: driver của FTDI chạy hai tầng — nút USB thuộc lớp «USB», cổng COM là nút con — đòi vậy thì board FT232 đang chạy tốt bị báo oan."""
    return sorted({d["chip"] for d in devs or [] if d["problem"] != 0})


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


def _driver_row():
    devs = windows_usb_serial()
    ok, note = judge_esp_driver(devs)
    if ok is not False:                      # đã có driver / chưa thấy board nào → không có gì để cài
        return _row("esp-driver", "Driver board ESP32 (USB-serial)", "Driver CP210x / CH340 để Windows mở được cổng COM của board", ok, note)
    if bundled_drivers():
        return _row("esp-driver", "Driver board ESP32 (USB-serial)", "Driver CP210x / CH340 để Windows mở được cổng COM của board", False,
                    note + " Thư mục «drivers» của bản cài đang có driver → bấm «Cài driver».", action="Cài driver")
    return _row("esp-driver", "Driver board ESP32 (USB-serial)", "Driver CP210x / CH340 để Windows mở được cổng COM của board", False, note,
                action="Mở trang tải driver", cmd=DRIVER_PAGES.get(missing_driver_chips(devs)[0], ""))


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
    }


# ------------------------- CÀI ĐẶT -------------------------
def _run(cmd_list, timeout=600):
    try:
        p = subprocess.run(cmd_list, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + "\n" + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, "Hết thời gian chờ."
    except Exception as e:
        return 1, str(e)


def pip_install(names):
    """Cài 1 hoặc nhiều gói pip vào venv. names = list hoặc 'all' (cài hết gói thiếu)."""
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


def install_drivers():
    """Windows: cài các driver trong <thư mục cài>/drivers bằng `pnputil /add-driver <tệp .inf> /install` — TỪNG tệp một (Microsoft khuyên vậy để
    mã trả về có nghĩa). Cần quyền quản trị → Windows hỏi một lần (UAC). Tiến trình được nâng quyền không trả chữ về được, nên nó ghi kết
    quả ra tệp tạm rồi ta đọc lại."""
    infs = bundled_drivers()
    if not infs:
        return {"ok": False, "manual": True, "log": "Thư mục «drivers» của bản cài không có driver nào. Tải driver ở trang của hãng rồi cài."}
    tmp = tempfile.mkdtemp(prefix="ipf_drv_")
    try:
        log_path, script = os.path.join(tmp, "pnputil.log"), os.path.join(tmp, "install.cmd")
        with open(script, "w", encoding="utf-8", newline="\r\n") as f:
            f.write("@echo off\n")
            f.write("chcp 65001 >nul\n")                  # tệp này viết UTF-8; không có dòng này cmd đọc theo bảng mã OEM → đường dẫn có dấu bị hỏng
            for inf in infs:
                f.write('pnputil /add-driver "%s" /install >> "%s" 2>&1\n' % (inf, log_path))
                f.write('echo IPF-RC=%%errorlevel%% >> "%s"\n' % log_path)
        ps = ("try { $p = Start-Process -FilePath $env:ComSpec -ArgumentList '/c', '\"%s\"' -Verb RunAs -Wait -PassThru -WindowStyle Hidden; exit $p.ExitCode } "
              "catch { exit 1223 }" % script)
        rc, out, _err = _powershell(ps, timeout=300)
        try:
            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                said = f.read().strip()
        except OSError:
            said = ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if rc == 1223:
        return {"ok": False, "log": "Chưa cài: bạn đã không cho quyền quản trị (hộp hỏi của Windows). Bấm «Cài driver» lại và chọn Yes."}
    # pnputil: 0 = xong · 259 = máy đã có driver bằng / mới hơn, hoặc chưa cắm board khớp (driver vẫn vào kho) · 3010 = xong, cần khởi động lại
    codes = [int(c) for c in re.findall(r"IPF-RC=(-?\d+)", said)]
    ok = len(codes) == len(infs) and all(c in (0, 259, 3010) for c in codes)
    tail = "\n(Cần khởi động lại máy để hoàn tất.)" if 3010 in codes else ""
    text = re.sub(r"IPF-RC=", "mã trả về: ", said or out)[-3000:]
    return {"ok": ok, "log": (text + tail) if ok else ("pnputil chưa cài được (mã %s):\n%s" % (codes or rc, text))}


def _open(url):
    os.startfile(url)                                   # Windows: mở bằng chương trình mặc định (trình duyệt / Microsoft Store)


def tool_install(name):
    """Bấm nút ở một mục của «công cụ hệ thống». Trả {ok, log[, manual, cmd]}; manual = app đã mở chỗ cần làm / đưa lệnh, phần còn lại làm tay."""
    sysname = platform.system()
    if name == "esp-driver" and sysname == "Windows":
        if bundled_drivers():
            return install_drivers()
        chips = missing_driver_chips(windows_usb_serial())
        url = DRIVER_PAGES.get(chips[0], "") if chips else ""
        if not url:
            return {"ok": False, "log": "Không có board nào đang thiếu driver."}
        try:
            _open(url)
            return {"ok": False, "manual": True, "cmd": url,
                    "log": "Đã mở trang tải driver %s của hãng. Tải bản cho Windows, cài, rút board ra cắm lại rồi bấm «Kiểm tra lại»." % chips[0]}
        except Exception as e:
            return {"ok": False, "manual": True, "cmd": url, "log": "Không mở được trình duyệt (%s). Mở tay địa chỉ: %s" % (e, url)}
    if name == "apple-usb" and sysname == "Windows":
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
