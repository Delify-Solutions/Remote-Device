#!/usr/bin/env python3
"""
build_firmware.py — DỰNG LẠI bộ firmware ESP32 dựng sẵn (app/firmware/prebuilt/). Việc của người phát triển, chạy khi sửa esp32_hid.ino:

    python packaging/build_firmware.py [--config .arduino/arduino-cli.yaml]

Cần arduino-cli + core esp32 + hai thư viện BLE đã cài theo tệp cấu hình đó (máy dùng app KHÔNG cần những thứ này — app nạp bằng esptool từ
bộ dựng sẵn, xem app/fwimage.py). Script biên dịch, chép 4 tệp cần nạp, ghi manifest.json (SHA-256 từng tệp, SHA-256 của mã nguồn .ino, bản
core + thư viện đã dùng) rồi tự kiểm: tệp ứng dụng đúng dấu kiểm, có đúng một ô tên, ghi tên thử vào vẫn hợp lệ.
`app/tests/test_firmware.py` canh việc manifest còn khớp mã nguồn: sửa .ino mà quên dựng lại là test đỏ.
"""
from __future__ import annotations
import argparse, glob, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import fwimage  # noqa: E402

SKETCH = os.path.join(ROOT, "app", "firmware", "esp32_hid")
OUT = os.path.join(ROOT, "app", "firmware", "prebuilt")
FQBN = "esp32:esp32:esp32:PartitionScheme=huge_app"
# (vị trí nạp, tên tệp trong bộ dựng sẵn, vai trò) — đúng thứ tự + vị trí mà core esp32 dùng khi nạp
LAYOUT = (("0x1000", "bootloader.bin", "bootloader"), ("0x8000", "partitions.bin", "partitions"),
          ("0xe000", "boot_app0.bin", "boot_app0"), ("0x10000", "esp32_hid.bin", "app"))


def sha(path) -> str:
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def cli(config, *args) -> str:
    r = subprocess.run(["arduino-cli", *args, "--config-file", config], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit("arduino-cli %s lỗi:\n%s" % (" ".join(args), (r.stderr or r.stdout)[-2000:]))
    return r.stdout


def local_paths(data: bytes) -> list:
    """Các đường dẫn THƯ MỤC NHÀ của máy dựng còn nằm trong một tệp nhị phân (/Users/<tên>/…, /home/<tên>/…, C:\\Users\\<tên>\\…). Đường dẫn của
    máy dựng toolchain của Espressif (…/.gitlab-runner/…, nằm sẵn trong thư viện biên dịch trước) không phải của ta → bỏ qua."""
    found = re.findall(rb"(?:/Users/|/home/|[A-Za-z]:\\Users\\)[^/\\\x00-\x1f]{1,64}[/\\][\x20-\x7e]{0,120}", data)
    return [m for m in found if b".gitlab-runner" not in m]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--config", default=os.path.join(ROOT, ".arduino", "arduino-cli.yaml"), help="tệp cấu hình arduino-cli (thư mục data + user)")
    a = ap.parse_args()
    if not shutil.which("arduino-cli"):
        sys.exit("Chưa có arduino-cli (chỉ cần khi DỰNG LẠI firmware).")
    cores = json.loads(cli(a.config, "core", "list", "--format", "json"))
    cores = cores if isinstance(cores, list) else cores.get("platforms", [])          # arduino-cli đời cũ trả thẳng một danh sách
    core = next((c for c in cores if c.get("id") == "esp32:esp32"), None)
    if not core:
        sys.exit("Chưa cài core esp32:esp32 theo tệp cấu hình %s." % a.config)
    libs = json.loads(cli(a.config, "lib", "list", "--format", "json"))
    libs = {x["library"]["name"]: x["library"]["version"] for x in libs.get("installed_libraries", [])
            if x["library"]["name"] in ("ESP32 BLE HID Combo", "NimBLE-Arduino")}
    dirs = json.loads(cli(a.config, "config", "dump", "--format", "json"))
    dirs = dirs.get("config", dirs).get("directories") or {}
    data_dir = dirs.get("data") or os.path.dirname(os.path.abspath(a.config))
    user_dir = dirs.get("user") or ""
    boot_app0 = glob.glob(os.path.join(data_dir, "packages", "esp32", "hardware", "esp32", core["installed_version"], "tools", "partitions", "boot_app0.bin"))
    if not boot_app0:
        sys.exit("Không thấy boot_app0.bin của core esp32 %s dưới %s." % (core["installed_version"], data_dir))

    tmp = tempfile.mkdtemp(prefix="ipf_fwbuild_")
    try:
        print("Biên dịch %s (core esp32 %s)…" % (os.path.relpath(SKETCH, ROOT), core["installed_version"]))
        # Mã của core / thư viện nhúng ĐƯỜNG DẪN tệp nguồn (__FILE__ trong các câu assert) vào tệp ứng dụng. Tệp này vào repo công khai → đổi
        # mọi đường dẫn của máy dựng (thư mục nhà, tên tài khoản) thành tên trung tính ngay lúc biên dịch. Thứ tự: chung trước, riêng sau
        # (gcc lấy quy tắc khớp SAU CÙNG). --clean: không dùng lại phần core đã biên dịch từ lần trước (nó mang đường dẫn cũ).
        maps = " ".join("-fmacro-prefix-map=%s=%s" % (src, dst) for src, dst in
                        ((os.path.expanduser("~"), "/builder"), (ROOT, "/src"), (user_dir, "/arduino-user"), (data_dir, "/arduino")) if src)
        cli(a.config, "compile", "--clean", "--fqbn", FQBN, "--output-dir", tmp, "--build-property", "compiler.c.extra_flags=" + maps,
            "--build-property", "compiler.cpp.extra_flags=" + maps, SKETCH)
        src = {"bootloader": os.path.join(tmp, "esp32_hid.ino.bootloader.bin"), "partitions": os.path.join(tmp, "esp32_hid.ino.partitions.bin"),
               "boot_app0": boot_app0[0], "app": os.path.join(tmp, "esp32_hid.ino.bin")}
        os.makedirs(OUT, exist_ok=True)
        parts = []
        for offset, name, role in LAYOUT:
            shutil.copyfile(src[role], os.path.join(OUT, name))
            parts.append({"offset": offset, "file": name, "role": role, "sha256": sha(os.path.join(OUT, name))})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    with open(os.path.join(SKETCH, "esp32_hid.ino"), "r", encoding="utf-8") as f:
        ino = f.read()
    fw = int(ino.split("#define FW_VERSION", 1)[1].split()[0])
    man = {"fw_version": fw, "fqbn": FQBN, "source_sha256": hashlib.sha256(ino.encode("utf-8")).hexdigest(),
           "core": "esp32:esp32@" + core["installed_version"], "libraries": libs, "built": time.strftime("%Y-%m-%d"), "parts": parts}
    with open(os.path.join(OUT, fwimage.MANIFEST), "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False, indent=2)
        f.write("\n")

    # tự kiểm bộ vừa dựng
    kit = fwimage.load(OUT)
    with open(kit["app"], "rb") as f:
        img = f.read()
    info = fwimage.inspect(img)
    named = fwimage.inspect(fwimage.set_name(img, "iPhoneFarm-99"))
    if not (info["checksum_ok"] and info["hash_ok"] and named == dict(info, name="iPhoneFarm-99")):
        sys.exit("Bộ vừa dựng KHÔNG đạt tự kiểm: %s / %s" % (info, named))
    leaks = sorted({m.decode("ascii", "replace") for p in kit["parts"] for m in local_paths(open(p["path"], "rb").read())})
    if leaks:
        sys.exit("Bộ vừa dựng còn mang đường dẫn của máy dựng (không được đưa vào repo công khai):\n  " + "\n  ".join(leaks[:10]))
    print("✓ %s: firmware v%d, %d tệp, tệp ứng dụng %d byte, tên mặc định «%s»" % (os.path.relpath(OUT, ROOT), fw, len(parts), info["size"], info["name"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
