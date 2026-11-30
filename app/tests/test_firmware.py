#!/usr/bin/env python3
"""
Kiểm firmware ESP32 KHÔNG cần board: soi mã nguồn + bộ firmware DỰNG SẴN mà app nạp (ghi tên vào tệp, dấu kiểm, lệnh esptool).

    ./.venv/bin/python app/tests/test_firmware.py

Bắt các lỗi như: thiếu lệnh trong giao thức, bỏ mất chốt an toàn (giới hạn dòng, watchdog, reset), sửa .ino mà QUÊN dựng lại bộ dựng sẵn,
ghi tên làm hỏng dấu kiểm của tệp. Máy có arduino-cli + core esp32 (máy người phát triển) thì biên dịch thật thêm một lượt; không có thì bỏ qua (nói rõ).
Thử trên board thật: app/tests/smoke_board.py.
"""
from __future__ import annotations
import hashlib, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
import esp
import fwimage

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


def main():
    src = open(os.path.join(esp.FW_DIR, "esp32_hid.ino"), encoding="utf-8").read()

    print("== 1. Soi mã nguồn firmware ==")
    cmds = set(re.findall(r'line == "([a-z]+)"', src)) | set(re.findall(r'cmd == "([a-z]+)"', src))
    want = {"ping", "whoami", "status", "info", "reset", "home", "type", "key", "combo", "move", "click", "rclick", "down", "up"}
    ok(want <= cmds and 'startsWith("disconnect ")' in src, "đủ lệnh giao thức: " + " ".join(sorted(want)) + " disconnect", sorted(want - cmds))
    i_set, i_dis = src.index("btHold = true"), src.index("srv->disconnect(")
    ok(i_set < i_dis and "else btHold = false;" in src, "đặt btHold TRƯỚC khi ngắt kết nối (onDisconnect cần biết để tắt quảng bá); `disconnect 0` gỡ lần giữ còn sót")
    ok("if (hold > 600) hold = 600;" in src and "if (hold < 0) hold = 0;" in src and "(int32_t)(millis() - btResumeAt) >= 0" in src,
       "giới hạn thời gian giữ 0–600 s và so hạn bằng hiệu có dấu (không sai khi millis() tràn số)")
    ok('" bthold="' in src, "status báo bthold (thời gian giữ còn lại)")
    ok('line == "disconnect" || line.startsWith("disconnect ")' in src, "chỉ nhận đúng lệnh «disconnect» hoặc «disconnect <số>» (không nhận «disconnectxyz»)")
    ok("temperatureRead" not in src and "temp=" not in src, "đã bỏ nhiệt độ (ESP32 gốc không có cảm biến thật, luôn báo 53,3 °C)")
    ok('" tot="' in src and "ESP.getHeapSize()" in src, "status báo TỔNG RAM (tot=) bên cạnh RAM trống (heap=)")
    ok("class FarmCombo" in src and "void onStarted(BLEServer *s) override" in src and "void onDisconnect(BLEServer *s) override" in src and "BleCombo::onDisconnect(s)" in src and "hid.srv->getPeerDevices(false)" in src and "= BLEDevice::getPeerDevices" not in src and "srv->disconnect(" in src and "stopAdvertising()" in src and "startAdvertising()" in src,
       "huỷ kết nối BT: lấy máy chủ BLE qua onStarted, ngắt từng kết nối, tắt quảng bá trong thời gian giữ rồi bật lại")
    doc = src.split("#include")[0]
    ok(all(c in doc for c in ("status", "info", "reset")), "đầu tệp ghi rõ các lệnh sức khoẻ (status / info / reset)")
    ok("String buf" not in src and "lineBuf[MAX_LINE" in src and "ERR line-too-long" in src,
       "dòng lệnh đọc vào bộ đệm CỐ ĐỊNH, quá MAX_LINE → ERR (không nối String vô hạn)")
    ok("setRxBufferSize" in src and src.index("setRxBufferSize") < src.index("Serial.begin"), "bộ đệm nhận serial được nới TRƯỚC khi mở cổng")
    ok("enableLoopWDT" in src and src.count("feedLoopWDT") >= 3, "watchdog bật + được «cho ăn» trong loop và trong các vòng gõ / di chuột chạy lâu")
    ok("esp_reset_reason" in src and "brownout" in src, "báo lý do reset lần trước (brownout / task_wdt / panic…)")
    ok(src.index('line == "reset"') < src.index("if (!hid.isConnected())"), "lệnh reset chạy được cả khi BLE chưa nối")
    slot = re.search(r'volatile char NAME_SLOT\[8 \+ NAME_MAX\] = "([^"]*)" "([^"]*)";', src)
    ok(slot and slot.group(1).encode() == fwimage.MARK and re.search(r"#define NAME_MAX (\d+)", src).group(1) == str(fwimage.NAME_MAX)
       and "__attribute__((used)) volatile char NAME_SLOT" in src and "DEVICE_NAME" not in re.sub(r"/\*.*?\*/|//[^\n]*", "", src, flags=re.S)
       and src.count("deviceName()") >= 4,
       "tên board nằm trong Ô CỐ ĐỊNH (dấu + kích thước khớp app/fwimage.py), đọc lúc CHẠY (volatile) ở cả 3 chỗ dùng tên — không còn tên đặt lúc biên dịch")
    ok(re.search(r"^status\b.*OK ble=", src, re.M) is None and 'String s = "OK ble=";' in src, "status vẫn mở đầu bằng «OK ble=» (app đang dò theo tiền tố này)")

    print("\n== 2. Bộ firmware dựng sẵn (app/firmware/prebuilt) ==")
    kit = fwimage.load(esp.PREBUILT)
    fw_src = int(re.search(r"#define FW_VERSION (\d+)", src).group(1))
    ok(kit["source_sha256"] == hashlib.sha256(src.encode("utf-8")).hexdigest() and kit["fw_version"] == fw_src,
       "bộ dựng sẵn được dựng từ ĐÚNG mã nguồn hiện tại (sửa .ino thì phải chạy lại packaging/build_firmware.py)",
       "manifest: v%s — mã nguồn: v%s" % (kit["fw_version"], fw_src))
    ok([(p["offset"], p["role"]) for p in kit["parts"]] == [(0x1000, "bootloader"), (0x8000, "partitions"), (0xe000, "boot_app0"), (0x10000, "app")]
       and all(os.path.getsize(p["path"]) > 1000 for p in kit["parts"]),
       "đủ 4 tệp ở đúng vị trí nạp của ESP32: bootloader 0x1000, bảng phân vùng 0x8000, boot_app0 0xe000, ứng dụng 0x10000")
    image = open(kit["app"], "rb").read()
    info = fwimage.inspect(image)
    ok(info["checksum_ok"] and info["hash_ok"] is True and info["name"] == slot.group(2) and image.count(fwimage.MARK) == 1 and len(image) < 3145728 * 0.9,
       "tệp ứng dụng: đúng dấu kiểm + SHA-256, có đúng MỘT ô tên (tên mặc định như trong mã nguồn), còn chỗ trong phân vùng", info)
    leaks = []
    for p in kit["parts"]:
        data = open(p["path"], "rb").read()
        leaks += [m.decode("ascii", "replace") for m in re.findall(rb"(?:/Users/|/home/|[A-Za-z]:\\Users\\)[^/\\\x00-\x1f]{1,64}[/\\][\x20-\x7e]{0,120}", data)
                  if b".gitlab-runner" not in m]
    ok(not leaks and b"/arduino/packages/esp32/" in image,
       "các tệp dựng sẵn không mang đường dẫn thư mục nhà của máy dựng (repo công khai) — chỉ còn tên trung tính «/arduino/…»", leaks[:3])

    print("\n== 3. Ghi tên board vào tệp (fwimage.set_name) ==")
    named = fwimage.set_name(image, "iPhoneFarm-06")
    longest = fwimage.set_name(image, "a" * (fwimage.NAME_MAX - 1))
    at = image.index(fwimage.MARK) + len(fwimage.MARK)
    ok(fwimage.inspect(named) == dict(info, name="iPhoneFarm-06") and fwimage.inspect(longest)["name"] == "a" * 31 and len(named) == len(image)
       and named[:at] == image[:at] and named[at:at + 32] == b"iPhoneFarm-06" + b"\0" * 19
       and fwimage.set_name(longest, "b")[at:at + 32] == b"b" + b"\0" * 31,
       "ghi tên: chỉ ô tên + hai dấu kiểm đổi, dấu kiểm vẫn đúng; tên dài nhất 31 ký tự; ghi tên ngắn đè lên tên dài không để sót chữ cũ")
    refused = []
    for bad in ("", "tên có dấu", "a b", "a" * 32, "x;rm", None, "iPhoneFarm-02\n"):
        try:
            fwimage.set_name(image, bad)
        except fwimage.ImageError:
            refused.append(bad)
    broken = bytearray(image); broken[len(broken) // 2] ^= 1
    errs = []
    for label, data in (("hỏng một byte", bytes(broken)), ("không phải firmware", b"xin chao" * 100), ("cụt", image[:5000]),
                        ("không có ô tên", image.replace(fwimage.MARK, b"XXXXXXXX")), ("hai ô tên", image + fwimage.MARK + b"\0" * 40)):
        try:
            fwimage.set_name(data, "ok")
            errs.append(label)
        except fwimage.ImageError:
            pass
    ok(len(refused) == 7 and not errs, "từ chối tên sai (rỗng, có dấu, có dấu cách, quá dài, ký tự lạ, kèm dấu xuống dòng) và tệp không dùng được (hỏng, sai dạng, cụt, không có / có hai ô tên)", (refused, errs))
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "named.bin")
        open(path, "wb").write(named)
        r = subprocess.run([esp.VENV_PY, "-m", "esptool", "--chip", "esp32", "image_info", "--version", "2", path], capture_output=True, text=True, timeout=60)
        said = r.stdout + r.stderr
        ok(r.returncode == 0 and re.search(r"Checksum: 0x[0-9a-f]+ \(valid\)", said) and re.search(r"Validation hash: [0-9a-f]{64} \(valid\)", said),
           "esptool (công cụ nạp) cũng xác nhận tệp đã ghi tên là hợp lệ: dấu kiểm + SHA-256", said[-300:])
        # manifest lệch tệp → không nạp
        fake = os.path.join(td, "kit"); shutil.copytree(esp.PREBUILT, fake)
        with open(os.path.join(fake, "partitions.bin"), "ab") as f:
            f.write(b"x")
        try:
            fwimage.load(fake); lied = True
        except fwimage.ImageError:
            lied = False
        try:
            fwimage.load(os.path.join(td, "khong-co")); missing = True
        except fwimage.ImageError:
            missing = False
        ok(not lied and not missing, "bộ dựng sẵn bị đổi một tệp / thiếu thư mục → báo lỗi rõ, không nạp thứ không khớp manifest")

    print("\n== 4. Lệnh nạp (esp.flash) — esptool giả, không đụng board ==")
    calls, probes, real_tool, real_probe, real_sleep = [], [], esp._esptool, esp.probe, esp.time.sleep
    seen_app = {}

    def fake_tool(args, timeout):
        calls.append(list(args))
        app = args[args.index("0x10000") + 1]
        seen_app["info"] = fwimage.inspect(open(app, "rb").read())
        return (fail.pop(0) if fail else 0), "A fatal error occurred: câu lỗi của esptool"
    try:
        esp._esptool, esp.time.sleep = fake_tool, lambda s: None
        esp.probe = lambda port, timeout=3.0: probes.append(port) or {"flashed": True, "name": "iPhoneFarm-07", "ble": False}
        fail = []
        r1 = esp.flash("/dev/cu.thu", "iPhoneFarm-07")
        c = calls[0]
        pairs = c[c.index("write_flash") + 1:]
        ok(r1["ok"] and r1["name"] == "iPhoneFarm-07" and len(calls) == 1 and c[:6] == ["--chip", "esp32", "--port", "/dev/cu.thu", "--baud", "460800"]
           and [pairs[i] for i in (7, 9, 11, 13)] == ["0x1000", "0x8000", "0xe000", "0x10000"] and pairs[:7] == ["-z", "--flash_mode", "keep", "--flash_freq", "keep", "--flash_size", "keep"]
           and seen_app["info"] == dict(info, name="iPhoneFarm-07") and "arduino" not in " ".join(c).lower() and "Kiểm tra: OK, tên=iPhoneFarm-07" in r1["log"],
           "nạp: MỘT lệnh esptool write_flash với 4 tệp đúng vị trí, tệp ứng dụng đã mang tên board + đúng dấu kiểm; không còn arduino-cli", c)
        calls.clear(); fail = [2]
        r2 = esp.flash("/dev/cu.thu", "iPhoneFarm-07")
        ok(r2["ok"] and [x[5] for x in calls] == ["460800", "115200"] and "thử lại chậm hơn" in r2["log"], "nạp nhanh không được thì tự thử lại ở tốc độ chậm", [x[5] for x in calls])
        calls.clear(); fail = [2, 2]
        r3 = esp.flash("/dev/cu.thu", "iPhoneFarm-07")
        ok(r3["ok"] is False and len(calls) == 2 and "Lỗi nạp" in r3["log"] and "câu lỗi của esptool" in r3["log"], "cả hai tốc độ đều lỗi → báo thất bại kèm lời của esptool", r3["log"][-200:])
        calls.clear(); probes.clear(); fail = []
        r4 = esp.flash("/dev/cu.thu", "tên có dấu")
        ok(r4["ok"] is False and not calls and not probes and "Tên board chỉ gồm" in r4["log"], "tên board sai → từ chối ngay, KHÔNG gọi esptool (board không bị đụng tới)", r4["log"])
        r5 = esp.flash("/dev/cu.thu", "iPhoneFarm-08")
        ok(r5["ok"] is False and "không phải «iPhoneFarm-08»" in r5["log"], "nạp xong mà board trả lời tên KHÁC tên vừa đặt → không báo thành công", r5["log"][-160:])
        esp.probe = lambda port, timeout=3.0: {"flashed": False, "name": None, "ble": None}
        r6 = esp.flash("/dev/cu.thu", "iPhoneFarm-07")
        ok(r6["ok"] is False and "chưa thấy phản hồi" in r6["log"], "nạp xong mà board không trả lời → không báo thành công")
    finally:
        esp._esptool, esp.probe, esp.time.sleep = real_tool, real_probe, real_sleep
    esp_src = open(os.path.join(APP, "esp.py"), encoding="utf-8").read()
    ok("arduino-cli\", \"compile" not in esp_src and "_arduino_cli" not in esp_src and not hasattr(esp, "_make_named_sketch") and not hasattr(esp, "ARDUINO_CFG"),
       "app không còn gọi arduino-cli ở đâu (máy dùng app không cần bộ biên dịch)")

    print("\n== 5. Biên dịch thật (chỉ máy có arduino-cli + core esp32 — máy người phát triển) ==")
    cli = shutil.which("arduino-cli")
    cfg = os.path.join(esp.ROOT, ".arduino", "arduino-cli.yaml")
    if not cli or not os.path.isdir(os.path.join(esp.ROOT, ".arduino", "packages", "esp32")):
        print("  (bỏ qua: không có arduino-cli hoặc chưa cài core esp32 trong .arduino — không cần cho việc dùng app)")
    else:
        with tempfile.TemporaryDirectory() as td:
            r = subprocess.run([cli, "compile", "--fqbn", kit["fqbn"], "--config-file", cfg, "--output-dir", td, esp.FW_DIR],
                               capture_output=True, text=True, env=dict(os.environ, ARDUINO_DIRECTORIES_DATA=os.path.join(esp.ROOT, ".arduino")), timeout=900)
            tail = (r.stderr or r.stdout)[-700:]
            ok(r.returncode == 0, "biên dịch thành công", tail)
            m = re.search(r"Sketch uses (\d+) bytes \((\d+)%\)", r.stdout)
            m2 = re.search(r"Global variables use (\d+) bytes \((\d+)%\)", r.stdout)
            if m and m2:
                print("    (flash %s%%, RAM tĩnh %s%%)" % (m.group(2), m2.group(2)))
                ok(int(m.group(2)) < 90 and int(m2.group(2)) < 60, "còn chỗ: flash < 90%, RAM tĩnh < 60% (BLE cần nhiều RAM lúc chạy)")
            built = os.path.join(td, "esp32_hid.ino.bin")
            if r.returncode == 0 and os.path.exists(built):
                fresh = fwimage.inspect(open(built, "rb").read())
                ok(fresh["checksum_ok"] and fresh["hash_ok"] and fresh["name"] == info["name"] and abs(fresh["size"] - info["size"]) < 4096,
                   "bản vừa biên dịch cùng dạng với bộ dựng sẵn (có ô tên, đúng dấu kiểm, cỡ tương đương)", (fresh, info))

    print("== Board đã biết mà quét không thấy: vẫn nói được tình trạng + việc nên làm ==")
    import sysinfo
    # Get-PnpDevice thật (Windows 11, board rút điện): Present=false, Problem=45 (CM_PROB_PHANTOM), Status=Unknown
    gone = '{"FriendlyName":"Silicon Labs CP210x USB to UART Bridge (COM10)","InstanceId":"USB\\\\VID_10C4&PID_EA60\\\\0001","Present":false,"Problem":45,"Status":"Unknown"}'
    devs = sysinfo.parse_board_devices(gone)
    ok(devs == [{"chip": "CP2102", "name": "Silicon Labs CP210x USB to UART Bridge (COM10)", "port": "COM10", "present": False, "problem": "45",
                 "status": "Unknown", "id": "USB\\VID_10C4&PID_EA60\\0001"}], "đọc được thiết bị đã mất kết nối (cổng, chip, mã lỗi)", devs)
    m = sysinfo.missing_boards(["iPhoneFarm-06", "iPhoneFarm-01"], {"iPhoneFarm-01": "COM3"}, {}, devs)
    ok(len(m) == 1 and m[0]["name"] == "iPhoneFarm-06" and m[0]["port"] == "COM10" and m[0]["state"] == "gone" and not m[0]["driver"]
       and not m[0]["flash"] and "cắm lại" in m[0]["note"],
       "board mất kết nối USB → thẻ «mất kết nối» (đoán đúng cổng lần cuối), bảo cắm lại; KHÔNG mời cài driver / nạp lại (vô ích)", m)
    bad = sysinfo.parse_board_devices(gone.replace('"Present":false', '"Present":true').replace('"Problem":45', '"Problem":28'))
    m2 = sysinfo.missing_boards(["iPhoneFarm-06"], {}, {"iPhoneFarm-06": "COM10"}, bad)
    ok(m2[0]["state"] == "driver" and m2[0]["driver"], "Windows thấy board nhưng lỗi driver → nút «Cài lại driver»", m2)
    fine = sysinfo.parse_board_devices(gone.replace('"Present":false', '"Present":true').replace('"Problem":45', '"Problem":0'))
    m3 = sysinfo.missing_boards(["iPhoneFarm-06"], {}, {"iPhoneFarm-06": "COM10"}, fine)
    ok(m3[0]["state"] == "silent" and m3[0]["flash"] and not m3[0]["driver"], "cổng còn mà board không trả lời → nút «Nạp lại firmware»", m3)
    ok(sysinfo.missing_boards(["iPhoneFarm-01"], {"iPhoneFarm-01": "COM3"}, {}, devs) == [], "board quét thấy → không có thẻ «mất»")
    swapped = sysinfo.parse_board_devices(gone.replace('"Present":false', '"Present":true').replace('"Problem":45', '"Problem":0').replace("COM10", "COM3"))
    m4 = sysinfo.missing_boards(["A", "B"], {"B": "COM3"}, {"A": "COM3", "B": "COM3"}, swapped)
    ok(m4[0]["name"] == "A" and m4[0]["port"] == "" and not m4[0]["flash"],
       "cổng cũ của board mất giờ là của board KHÁC (cùng khe USB) → không gán cổng đó, KHÔNG mời nạp đè lên board kia", m4)
    plugged = sysinfo.parse_board_devices(gone.replace('"Present":false', '"Present":true').replace('"Problem":45', '"Problem":0'))
    m5 = sysinfo.missing_boards(["A"], {}, {}, plugged)
    ok(m5[0]["port"] == "" and not m5[0]["flash"], "không đoán cổng từ thiết bị ĐANG CẮM (board mới chưa nạp) — chỉ đoán từ thiết bị đã mất kết nối", m5)
    nodrv = sysinfo.parse_board_devices('{"FriendlyName":"CP2102 USB to UART Bridge Controller","InstanceId":"USB\\\\VID_10C4&PID_EA60\\\\0001","Present":true,"Problem":28,"Status":"Error"}')
    m6 = sysinfo.missing_boards(["A"], {}, {"A": "COM10"}, nodrv)
    m7 = sysinfo.missing_boards(["A", "B"], {}, {"A": "COM5", "B": "COM6"}, nodrv)
    ok(all(x["state"] != "driver" for x in m7), "MỘT chip lỗi driver mà HAI board mất → không đổ cho cả hai (không biết là board nào)", m7)
    both = sysinfo.parse_board_devices("[" + gone.replace("COM10", "COM7") + "," + gone.replace("COM10", "COM7").replace('"Present":false', '"Present":true').replace('"Problem":45', '"Problem":0') + "]")
    m8 = sysinfo.missing_boards(["A"], {}, {"A": "COM7"}, both)
    ok(m8[0]["state"] == "silent", "Windows nhớ cả bản đã rút lẫn bản đang cắm của cùng cổng → xét bản ĐANG CẮM", m8)
    ok(m6[0]["state"] == "driver" and m6[0]["driver"], "thiếu driver (Windows chưa cấp cổng COM) → «lỗi driver» + nút «Cài lại driver», không phải «mất kết nối»", m6)

    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
