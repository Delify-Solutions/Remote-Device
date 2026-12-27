#!/usr/bin/env python3
"""
cleanup.py — «Dọn dữ liệu cũ» (Cài đặt → Hệ thống): xoá những thứ CHẮC CHẮN là cũ / thừa trong thư mục dữ liệu của app, giải phóng chỗ.

Mỗi loại dọn được chọn riêng; quét trước (đếm tệp + dung lượng) rồi mới xoá. KHÔNG BAO GIỜ đụng:
  danh sách máy (devices.json), nhóm + kịch bản (groups.json), VÍ + SỔ VÍ + khoá mã hoá (wallets*.json, wallet-ledger.jsonl, secret.key),
  mã bản tool (install.json — đổi mã = mọi iPhone bị web nạp coi là của bản tool khác), sổ đơn (history/don.jsonl), lịch sử của máy còn trong
  danh sách, cài đặt chế độ web (webdev.json), khoá điều khiển (control.json).
Kết nối web nạp (địa chỉ + khoá) chỉ xoá khi chọn RIÊNG, và chỉ khi không máy nào đang chạy (máy đang nhận đơn mất kết nối giữa đơn).
"""
from __future__ import annotations
import os, shutil, time

import store

# tên tệp / thư mục KHÔNG BAO GIỜ bị dọn (kể cả khi khớp mẫu của một loại — vd bản sao lưu của ví)
PROTECTED = ("devices.json", "groups.json", "settings.json", "install.json", "control.json", "webdev.json",
             "wallets.json", "wallet-ledger.jsonl", "secret.key", "presence.lock", "orders.lock")
# bản sao lưu / tệp tạm của ví, khoá, mã bản tool, sổ đơn của tool (api_*), CÀI ĐẶT (bản sao lưu cài đặt là đường khôi phục địa chỉ + khoá):
# giữ — người vận hành tự quyết
PROTECTED_PREFIX = ("wallet", "secret", "install", "api_", "settings")
OBSOLETE = ("flows.json", "kich-ban-log")                      # của phiên bản cũ, bản hiện tại không đọc nữa


def _data() -> str:
    return store.DATA_DIR


ROOT = None                  # bài thử đặt thư mục tạm; None = thư mục cài app


def _root() -> str:
    """Thư mục cài app (cha của app/) — nơi phiên bản cũ ghi nhật ký iproxy / WDA."""
    return ROOT or os.path.dirname(os.path.dirname(os.path.abspath(store.__file__)))


def _link(path: str) -> bool:
    """Liên kết (symlink, hoặc junction / mọi reparse point của Windows): không đi vào — chỉ gỡ chính liên kết, không đụng thứ nó trỏ tới.
    Đọc THUỘC TÍNH của mục (lstat), không so đường dẫn: trên Windows thư mục thường có thể có hai cách viết (tên rút gọn 8.3 kiểu «RUNNER~1»)
    nên so realpath với đường dẫn sẽ coi nhầm thư mục thường là liên kết."""
    try:
        if os.path.islink(path):
            return True
        st = os.lstat(path)
    except OSError:
        return False                                    # không còn / không đọc được → không phải liên kết (xoá sẽ tự báo lỗi nếu có)
    import stat as _stat
    return bool(getattr(st, "st_file_attributes", 0) & getattr(_stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def _size(path: str) -> int:
    if os.path.isdir(path) and not _link(path):
        n = 0
        for dp, _dn, fn in os.walk(path):
            for f in fn:
                try:
                    n += os.path.getsize(os.path.join(dp, f))
                except OSError:
                    pass
        return n
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


def _count(path: str) -> int:
    if os.path.isdir(path) and not _link(path):
        return sum(len(fn) for _dp, _dn, fn in os.walk(path))
    return 1 if os.path.exists(path) else 0


def _protected(name: str) -> bool:
    low = name.lower()
    return low in PROTECTED or low.startswith(PROTECTED_PREFIX)


def _targets(key: str, devices=None) -> list:
    """Đường dẫn sẽ xoá cho một loại. `devices` = tên các máy còn trong danh sách (loại «history»)."""
    d = _data()
    out = []
    if not os.path.isdir(d):
        return out
    if key == "debug":
        p = os.path.join(d, "debug")
        if os.path.isdir(p):
            out.append(p)
    elif key == "backups":
        for f in sorted(os.listdir(d)):
            p = os.path.join(d, f)
            if os.path.isfile(p) and ".bak" in f.lower() and not _protected(f):
                out.append(p)
    elif key == "obsolete":
        for f in OBSOLETE:
            p = os.path.join(d, f)
            if os.path.exists(p):
                out.append(p)
        for f in sorted(os.listdir(d)):                         # tệp tạm bỏ lại (ghi dở khi app tắt đột ngột)
            p = os.path.join(d, f)
            # (tệp tạm của ví / khoá / mã bản tool: để nguyên — có thể là lần ghi ví đang dở)
            if os.path.isfile(p) and f.lower().endswith((".tmp", ".dead")) and not f.lower().startswith(PROTECTED_PREFIX):
                try:
                    old = time.time() - os.path.getmtime(p) > 3600
                except OSError:
                    old = False                                 # vừa bị thay / xoá giữa chừng → bỏ qua
                if old:
                    out.append(p)
        logs = os.path.join(_root(), "logs")                    # nhật ký iproxy / WDA của cách điều khiển iPhone cũ
        if os.path.isdir(logs):
            for f in sorted(os.listdir(logs)):
                if f.lower().startswith(("iproxy_", "wda_")) and f.lower().endswith(".log"):
                    out.append(os.path.join(logs, f))
    elif key == "history":
        names = [n for n in (devices or []) if n]
        if not names:
            return out                                          # không biết máy nào còn (danh sách lỗi / trống) → không dọn lịch sử
        import history
        h = history.History(lambda: os.path.join(d, "history"))
        # so KHÔNG phân biệt hoa / thường (Windows, macOS: «iphonefarm-01» và «iPhoneFarm-01» là một tệp) — sai về phía GIỮ
        keep = {os.path.basename(h._path(n)).lower() for n in names}
        hd = os.path.join(d, "history")
        if os.path.isdir(hd):
            for f in sorted(os.listdir(hd)):
                p = os.path.join(hd, f)
                # chỉ lịch sử THEO MÁY của máy không còn trong danh sách; sổ đơn (don.jsonl) luôn giữ
                if os.path.isfile(p) and f.startswith("may-") and f.endswith(".jsonl") and f.lower() not in keep:
                    out.append(p)
    return out


CATEGORIES = [
    {"key": "debug", "title": "Ảnh chụp gỡ lỗi", "desc": "Ảnh màn hình app tự lưu khi bấm trượt (app/data/debug) — chỉ dùng khi dò lỗi.", "default": True},
    {"key": "backups", "title": "Bản sao lưu cũ", "desc": "Tệp *.bak trong thư mục dữ liệu (trừ bản sao lưu của cài đặt, ví, khoá, mã bản tool, sổ đơn).", "default": True},
    {"key": "obsolete", "title": "Tệp của phiên bản cũ", "desc": "Tệp bản hiện tại không còn đọc (flows.json, kich-ban-log, nhật ký iproxy / WDA, tệp tạm bỏ lại).", "default": True},
    {"key": "history", "title": "Lịch sử của máy đã xoá", "desc": "Lịch sử chạy (kể cả các bước của đơn cũ — bằng chứng khi đối soát) của máy KHÔNG còn trong danh sách"
     " máy, hay đã đổi tên. Lịch sử máy hiện có và sổ đơn giữ nguyên.", "default": False},
    {"key": "connection", "title": "Kết nối web nạp", "desc": "Xoá địa chỉ + khoá web nạp đã lưu (máy cài lại / chuyển sang web nạp khác). Phải nhập lại ở «Nối web nạp».", "default": False},
]
KEYS = tuple(c["key"] for c in CATEGORIES)


def scan(devices=None) -> list:
    """Mỗi loại: {key, title, desc, default, files, bytes} — chưa xoá gì."""
    out = []
    for c in CATEGORIES:
        row = dict(c)
        if c["key"] == "connection":
            s = store.get_settings()
            has = bool(str(s.get("gateway_url") or "").strip() or str(s.get("gateway_key") or "").strip())
            row.update(files=1 if has else 0, bytes=0)
        else:
            ts = _targets(c["key"], devices)
            row.update(files=sum(_count(p) for p in ts), bytes=sum(_size(p) for p in ts))
        out.append(row)
    return out


def run(keys, devices=None, busy=None) -> dict:
    """Dọn các loại `keys`. `busy` = lý do đang có máy chạy (None = rảnh) — loại «connection» bị từ chối khi bận.
    Trả {ok, done: [{key, files, bytes}], skipped: [{key, why}], errors: [câu], freed}."""
    keys = [k for k in (keys or []) if k in KEYS]
    res = {"ok": True, "done": [], "skipped": [], "errors": [], "freed": 0}
    for k in keys:
        if k == "connection":
            if busy:
                res["skipped"].append({"key": k, "why": "Chưa xoá kết nối web nạp: %s" % busy})
                continue
            s = store.get_settings()
            if s.get("gateway_url") or s.get("gateway_key"):
                store.save_settings({"gateway_url": "", "gateway_key": ""})
                res["done"].append({"key": k, "files": 1, "bytes": 0})
            continue
        files = size = 0
        for p in _targets(k, devices):
            n, b = _count(p), _size(p)
            try:
                if _link(p) and os.path.isdir(p):
                    os.rmdir(p)                                 # liên kết thư mục: chỉ gỡ liên kết, KHÔNG xoá thứ nó trỏ tới
                elif os.path.isdir(p):
                    shutil.rmtree(p)
                else:
                    os.remove(p)
                files += n
                size += b
            except OSError as e:
                res["errors"].append("%s: %s" % (os.path.basename(p), e.strerror or e))
        res["done"].append({"key": k, "files": files, "bytes": size})
        res["freed"] += size
    res["ok"] = not res["errors"]
    return res
