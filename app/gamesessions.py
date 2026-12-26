#!/usr/bin/env python3
"""
gamesessions.py — nhớ trên MÁY NÀY (app/data/game_sessions.json, không bao giờ vào repo) game trên từng iPhone đang ở tài khoản nào, để đơn sau
CÙNG tài khoản game trên CÙNG iPhone dùng lại phiên đăng nhập (không tốn một lượt «Data Transfer» — KONAMI giới hạn số lượt mỗi tháng).

Mỗi máy (tên board) một bản ghi: {acct: băm có muối của (pool, tên đăng nhập đã chuẩn hoá), uid: User ID đọc trên màn tiêu đề sau lần đăng nhập
thành công, dev: băm có muối UDID của iPhone (board có thể bị gán lại sang iPhone khác), pool, at}. Không lưu tên đăng nhập / UDID trần.
Bất biến: một User ID chỉ gắn với MỘT băm tên đăng nhập — sổ `uids` {User ID: băm} KHÔNG bị xoá khi máy đăng nhập tài khoản khác (forget), nên
cả trên MỘT iPhone: A ghi nhớ User ID X, rồi B đăng nhập mà màn tiêu đề vẫn hiện X (Data Transfer không đổi dữ liệu?) → X đang gắn với A ≠ B →
xoá mọi ghi nhớ của X / A / B, không ghi; đơn sau của A hay B đều đăng nhập bình thường. Tệp hỏng → cất đi, coi như không nhớ gì (muối mới → mọi
băm cũ hết hiệu lực); tệp đang bị giữ → ném lỗi, bên gọi (jobflow) đăng nhập bình thường: không bao giờ dẫn tới «dùng lại phiên».
"""
from __future__ import annotations
import hashlib, os, re, secrets, time

import store

FILE = "game_sessions.json"
# User ID của eFootball trên màn tiêu đề — dạng CHẶT (đo trên dữ liệu thật: «ABCD-123-456-789»): 4 chữ hoa - 3 số - 3 số - 3 số
UID_RE = re.compile(r"[A-Z]{4}-\d{3}-\d{3}-\d{3}")


def _path() -> str:
    return os.path.join(store.DATA_DIR, FILE)            # tính lại mỗi lần: bài thử đổi thư mục dữ liệu thì tệp đi theo


def _load() -> dict:
    """{} = chưa nhớ gì. Tệp đang bị giữ → ném store.DataBusy (không phải «không nhớ gì»: ghi muối mới lên là mất hết). Tệp hỏng / sai dạng → cất
    sang .corrupt-<giờ> rồi bắt đầu lại (chỉ là bộ đệm: đơn sau đăng nhập bình thường)."""
    with store._LOCK:
        try:
            d = store.read_json(_path(), patient=True)       # (mọi nơi gọi: luồng làm đơn, phần lớn là đọc–sửa–ghi)
        except FileNotFoundError:
            return {}
        except store.DataCorrupt:
            d = None
        if d == {}:
            return {}
        if not (isinstance(d, dict) and isinstance(d.get("salt"), str) and len(d["salt"]) >= 32 and isinstance(d.get("devices"), dict)):
            store.set_aside(_path())
            return {}
        return d


def _uids(d: dict) -> dict:
    u = d.get("uids")
    if not isinstance(u, dict):
        u = d["uids"] = {}
    return u


def _hash(d: dict, text) -> str:
    return hashlib.sha256(("%s\x00dev\x00%s" % (d["salt"], str(text or "").replace("-", "").strip().upper())).encode("utf-8")).hexdigest()


def _purge(d: dict, uid: str, accts) -> None:
    """Xoá mọi ghi nhớ dính tới User ID `uid` và các băm `accts` (bất biến bị vi phạm)."""
    accts = {a for a in accts if a}
    u = _uids(d)
    u.pop(uid, None)
    for k in [k for k, a in u.items() if a in accts]:
        u.pop(k, None)
    for k in [k for k, r in d["devices"].items() if not isinstance(r, dict) or r.get("uid") == uid or r.get("acct") in accts]:
        d["devices"].pop(k, None)


def _save(d: dict) -> None:
    store._write(_path(), d)


def _norm_user(username) -> str:
    return " ".join(str(username or "").split()).lower()


def account_key(pool, username) -> str:
    """Băm có muối (muối riêng của bản cài này) của (pool, tên đăng nhập đã chuẩn hoá); "" nếu không có tên đăng nhập."""
    u = _norm_user(username)
    if not u:
        return ""
    with store._LOCK:
        d = _load()
        if not d:
            d = {"salt": secrets.token_hex(16), "devices": {}}
            _save(d)
    return hashlib.sha256(("%s\x00%s\x00%s" % (d["salt"], str(pool or ""), u)).encode("utf-8")).hexdigest()


def valid_uid(uid) -> bool:
    return isinstance(uid, str) and bool(UID_RE.fullmatch(uid))


def get(device):
    """Bản ghi của máy `device` hoặc None."""
    r = _load().get("devices", {}).get(str(device or ""))
    return r if isinstance(r, dict) and r.get("acct") and valid_uid(r.get("uid")) else None


def forget(device, acct: str = "") -> None:
    """Xoá bản ghi của máy — gọi ngay lúc tool CHẮC CHẮN đăng nhập bình thường (sắp gõ tài khoản): game trên máy sắp đổi tài khoản.
    `acct`: xoá luôn mọi ghi nhớ của tài khoản đó (cả sổ User ID) — khi phiên dùng lại hoá ra không còn đúng (jobflow.ReuseLost)."""
    with store._LOCK:
        d = _load()
        if not d:
            return
        changed = d["devices"].pop(str(device or ""), None) is not None
        if acct:
            u = _uids(d)
            for k in [k for k, a in u.items() if a == acct]:
                u.pop(k, None)
                changed = True
            for k in [k for k, r in d["devices"].items() if isinstance(r, dict) and r.get("acct") == acct]:
                d["devices"].pop(k, None)
                changed = True
        if changed:
            _save(d)


def remember(device, acct, uid, pool="", udid="") -> tuple:
    """Ghi: game trên máy `device` (iPhone `udid`) đang ở tài khoản `acct` (băm) với User ID `uid` — chỉ gọi sau lần đăng nhập THÀNH CÔNG của
    chính đơn này + hai lần đọc User ID giống nhau. Trả (True, "") hoặc (False, lý do) — User ID đang gắn với băm khác thì xoá hết ghi nhớ dính
    tới nó, không ghi."""
    if not (device and acct and valid_uid(uid) and str(udid or "").strip()):
        return False, "thiếu máy / iPhone (UDID) / tài khoản / User ID đúng dạng"
    with store._LOCK:
        d = _load()
        if not d:
            return False, "chưa có muối băm (tệp nhớ phiên vừa tạo lại) — không ghi"
        u = _uids(d)
        if u.get(uid) not in (None, acct):
            _purge(d, uid, (u.get(uid), acct))
            _save(d)
            return False, "User ID này đang gắn với một tên đăng nhập KHÁC — đã xoá cả hai ghi nhớ"
        # một tài khoản một User ID: mã cũ của tài khoản này (nếu khác) hết hiệu lực
        for k in [k for k, a in u.items() if a == acct and k != uid]:
            u.pop(k, None)
        # tài khoản này vừa đăng nhập ở máy này: bản ghi của nó ở máy khác hết hiệu lực (dữ liệu game đã chuyển sang máy này)
        for k in [k for k, r in d["devices"].items() if isinstance(r, dict) and r.get("acct") == acct and k != str(device)]:
            d["devices"].pop(k, None)
        u[uid] = acct
        d["devices"][str(device)] = {"acct": acct, "uid": uid, "dev": _hash(d, udid), "pool": str(pool or ""), "at": time.time()}
        _save(d)
    return True, ""


def check(device, acct, uid, udid="") -> tuple:
    """Game trên máy `device` (iPhone `udid`) đang hiện User ID `uid` (hai lần đọc giống nhau): có CHẮC là tài khoản `acct` không? (True, "")
    hoặc (False, lý do). Bất biến bị vi phạm (User ID gắn với băm khác) → xoá các ghi nhớ liên quan, trả False."""
    if not (device and acct and valid_uid(uid) and str(udid or "").strip()):
        return False, "không đọc được User ID đúng dạng / không biết iPhone (UDID)"
    with store._LOCK:
        d = _load()
        rec = (d.get("devices") or {}).get(str(device)) if d else None
        if not isinstance(rec, dict) or rec.get("acct") != acct:
            return False, "máy này không ghi nhớ tài khoản của đơn"
        u = _uids(d)
        if u.get(uid) not in (None, acct):
            _purge(d, uid, (u.get(uid), acct))
            _save(d)
            return False, "User ID trên màn hình đang gắn với một tên đăng nhập KHÁC — đã xoá cả hai ghi nhớ"
        if rec.get("dev") != _hash(d, udid):
            return False, "iPhone của máy này khác iPhone lúc ghi nhớ (board đã gán lại?)"
        if rec.get("uid") != uid or u.get(uid) != acct:
            return False, "User ID trên màn hình KHÁC User ID đã ghi nhớ cho tài khoản này"
    return True, ""
