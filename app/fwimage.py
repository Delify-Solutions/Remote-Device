#!/usr/bin/env python3
"""
fwimage.py — firmware ESP32 DỰNG SẴN: ghi tên board vào tệp .bin rồi nạp, không biên dịch lại.

Bản phát hành kèm sẵn firmware đã biên dịch (app/firmware/prebuilt/, xem manifest.json). Tên Bluetooth của từng board nằm trong một Ô CỐ ĐỊNH
của tệp ứng dụng: 8 byte dấu «IPFNAME:» + 32 byte tên (đệm \\0) — xem NAME_SLOT trong app/firmware/esp32_hid/esp32_hid.ino. Nạp một board =
chép tệp, ghi tên vào ô, TÍNH LẠI hai dấu kiểm của tệp (bootloader của ESP32 từ chối tệp sai dấu kiểm), rồi đưa cho esptool.

Dạng tệp ứng dụng của ESP32 (đủ dùng ở đây):
  • đầu tệp 24 byte: [0] = 0xE9, [1] = số đoạn, …, [23] = 1 nếu có SHA-256 gắn ở cuối;
  • mỗi đoạn: 8 byte (địa chỉ nạp, độ dài) + dữ liệu;
  • sau đoạn cuối: đệm \\0 sao cho byte DẤU KIỂM (XOR mọi byte dữ liệu của các đoạn, khởi đầu 0xEF) nằm ở cuối một khối 16 byte;
  • nếu [23] = 1: thêm 32 byte SHA-256 của mọi thứ đứng trước nó.
Không cần arduino-cli hay bộ biên dịch ở máy dùng app; dựng lại firmware (khi sửa .ino) là việc của người phát triển: packaging/build_firmware.py.
"""
from __future__ import annotations
import hashlib, json, os, re, struct

MARK = b"IPFNAME:"                    # phải khớp NAME_SLOT trong esp32_hid.ino
NAME_MAX = 32                         # kích thước ô tên (kể cả \0 kết thúc) → tên dài nhất NAME_MAX - 1 ký tự
MAGIC = 0xE9
HEADER = 24
MANIFEST = "manifest.json"
_NAME_OK = re.compile(r"^[A-Za-z0-9_\-]{1,%d}$" % (NAME_MAX - 1))


class ImageError(ValueError):
    """Tệp firmware không đúng dạng / không ghi được tên — lời báo viết cho người vận hành."""


def check_name(name) -> str:
    """Tên board hợp lệ: 1–31 ký tự chữ / số / «_» / «-» (tên Bluetooth hiện trên iPhone). Sai → ImageError."""
    name = str(name or "")
    if not _NAME_OK.fullmatch(name):               # fullmatch: «$» của match vẫn nhận một dấu xuống dòng ở cuối
        raise ImageError("Tên board chỉ gồm chữ không dấu, số, «-», «_», dài 1–%d ký tự (đang là «%s»)." % (NAME_MAX - 1, name[:60]))
    return name


def _layout(buf) -> tuple:
    """(vị trí byte dấu kiểm, dấu kiểm ĐÚNG, có SHA-256 ở cuối không). Tệp sai dạng → ImageError."""
    if len(buf) < HEADER or buf[0] != MAGIC:
        raise ImageError("Tệp firmware không phải tệp ứng dụng ESP32 (sai byte đầu).")
    pos, xor = HEADER, 0xEF
    for _ in range(buf[1]):
        if pos + 8 > len(buf):
            raise ImageError("Tệp firmware bị cụt (thiếu đầu đoạn).")
        size = struct.unpack_from("<I", buf, pos + 4)[0]
        pos += 8
        if pos + size > len(buf):
            raise ImageError("Tệp firmware bị cụt (thiếu dữ liệu đoạn).")
        for b in bytes(buf[pos:pos + size]):
            xor ^= b
        pos += size
    at = pos + (15 - pos % 16)                 # byte dấu kiểm nằm cuối khối 16 byte
    if at >= len(buf):
        raise ImageError("Tệp firmware bị cụt (thiếu byte dấu kiểm).")
    hashed = buf[23] == 1
    if hashed and len(buf) < at + 1 + 32:
        raise ImageError("Tệp firmware bị cụt (thiếu SHA-256 ở cuối).")
    return at, xor, hashed


def _slot(buf) -> int:
    """Vị trí ô tên (ngay sau dấu). Dấu phải có ĐÚNG MỘT lần — 0 = firmware đời cũ (tên đặt lúc biên dịch), >1 = không biết ô nào thật."""
    n = bytes(buf).count(MARK)
    if n != 1:
        raise ImageError("Tệp firmware %s — không ghi tên vào được."
                         % ("không có ô tên (firmware đời cũ, tên đặt lúc biên dịch)" if n == 0 else "có %d ô tên" % n))
    at = bytes(buf).index(MARK) + len(MARK)
    if at + NAME_MAX > len(buf):
        raise ImageError("Tệp firmware bị cụt ở ô tên.")
    return at


def read_name(image) -> str:
    """Tên đang nằm trong ô tên của tệp."""
    at = _slot(image)
    return bytes(image[at:at + NAME_MAX]).split(b"\0", 1)[0].decode("ascii", "replace")


def inspect(image) -> dict:
    """{name, checksum_ok, hash_ok (None = tệp không gắn SHA-256), size} — để kiểm một tệp firmware (test, lúc dựng bản phát hành)."""
    at, xor, hashed = _layout(image)
    return {"name": read_name(image), "size": len(image), "checksum_ok": image[at] == xor,
            "hash_ok": (hashlib.sha256(bytes(image[:at + 1])).digest() == bytes(image[at + 1:at + 33])) if hashed else None}


def set_name(image, name) -> bytes:
    """Bản sao của tệp firmware với tên board = `name`, hai dấu kiểm đã tính lại. Tệp gốc phải đang ĐÚNG dấu kiểm (không «sửa hộ» tệp hỏng)."""
    name = check_name(name)
    buf = bytearray(image)
    before = inspect(buf)
    if not before["checksum_ok"] or before["hash_ok"] is False:
        raise ImageError("Tệp firmware dựng sẵn đã hỏng (sai dấu kiểm) — cài lại app.")
    at = _slot(buf)
    buf[at:at + NAME_MAX] = name.encode("ascii").ljust(NAME_MAX, b"\0")
    pos, xor, hashed = _layout(buf)
    buf[pos] = xor
    if hashed:
        buf[pos + 1:pos + 33] = hashlib.sha256(bytes(buf[:pos + 1])).digest()
    return bytes(buf)


# ------------------------- bộ tệp dựng sẵn -------------------------
def load(folder) -> dict:
    """Đọc manifest của bộ firmware dựng sẵn và KIỂM từng tệp (có mặt, đúng SHA-256 ghi trong manifest). Trả
    {fw_version, fqbn, source_sha256, core, libraries, parts: [{offset:int, path, role}], app: đường dẫn tệp ứng dụng}. Hỏng → ImageError."""
    try:
        with open(os.path.join(folder, MANIFEST), "r", encoding="utf-8") as f:
            man = json.load(f)
        parts = []
        for p in man["parts"]:
            path = os.path.join(folder, p["file"])
            with open(path, "rb") as f:
                data = f.read()
            if hashlib.sha256(data).hexdigest() != p["sha256"]:
                raise ImageError("Tệp firmware «%s» không khớp manifest (tệp bị đổi / chép thiếu) — cài lại app." % p["file"])
            parts.append({"offset": int(str(p["offset"]), 0), "path": path, "role": p.get("role", "")})
        apps = [p for p in parts if p["role"] == "app"]
        if len(apps) != 1:
            raise ImageError("Manifest firmware phải có đúng một tệp ứng dụng (role = app).")
        return dict(man, parts=sorted(parts, key=lambda p: p["offset"]), app=apps[0]["path"])
    except ImageError:
        raise
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ImageError("Không đọc được bộ firmware dựng sẵn ở %s (%s) — cài lại app." % (folder, e))
