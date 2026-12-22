#!/usr/bin/env python3
"""
catalog.py — «Kiểm tra danh mục» (openspec package-identity-v2, giai đoạn 2): quét CẢ danh sách gói đang mở trên một máy, đếm mỗi gói khai ở
web nạp khớp bao nhiêu ô KHÁC NHAU (0 / 1 / từ 2), liệt kê ô không gói nào nhận. Chỉ đọc màn hình + lướt danh sách: KHÔNG bấm ô nào, không
vào luồng mua. Kết quả lưu ở app/data/catalog.json (theo máy) và gửi web nạp ở lần đồng bộ sau (giai đoạn 4) — web nạp không giao gói khớp
từ 2 ô cho máy cùng loại tiền.

Chạy trên máy RẢNH đang mở sẵn danh sách gói (không chạy / giữ đơn nào). Danh sách dài: lướt tối đa LIMIT lần mỗi chiều.
"""
from __future__ import annotations
import json, os, threading, time

import cards
import stepexec
import store

LIMIT = 24
_lock = threading.Lock()


def _file() -> str:
    return os.path.join(store.DATA_DIR, "catalog.json")


def _look(nav, abort=None):
    stepexec.park(nav)
    return stepexec._look_lines(nav, stepexec.settle(nav, abort))


def scan(nav, marker, direction: str = "left", abort=None) -> dict:
    """Về đầu danh sách, lướt tới cuối, ghi các ô KHÁC NHAU (cards.CardBook). Trả {ok, cards:[{fp, lines, size}], screens, error}."""
    if not marker:
        return {"ok": False, "error": "pool chưa khai dòng mốc của ô gói (luật «card_marker») — không gom được ô"}
    lines, size, txt = _look(nav, abort)
    if not cards.group_cards(lines, size, marker):
        return {"ok": False, "error": "màn hình hiện tại không phải danh sách gói (không thấy ô nào có «%s») — mở danh sách gói rồi kiểm tra lại" % marker[0]}
    look = lambda: stepexec._look_cards(nav, marker, abort)
    swipe = lambda d: stepexec._card_swipe(nav, d)[:2]
    # màn hình «không đổi» = cùng các ô (dòng đếm ngược / dòng đầu trang hay bị đọc lệch không tính)
    key = lambda lines, size, txt: tuple((c["fp"], c["partial"]) for c in cards.group_cards(lines, size, marker)) or txt
    ended, why = stepexec.sweep(look, swipe, stepexec._BACK[direction], LIMIT, key=key)       # về đầu danh sách
    if not ended:
        return {"ok": False, "error": "không về được đầu danh sách: %s" % why}
    book, screens = cards.CardBook(), [0]

    def record(lines, size):                             # lướt tới cuối, ghi mọi ô khác nhau
        screens[0] += 1
        cs = cards.group_cards(lines, size, marker)
        for c in cs:
            c["size"] = size
        book.add_screen(cs)
    ended, why = stepexec.sweep(look, swipe, direction, LIMIT, record, key=key)
    if not ended:
        return {"ok": False, "error": "không thấy cuối danh sách: %s" % why}
    # mỗi ô khác nhau kèm MỌI lần thấy (đối chiếu gói trên mọi lần thấy: OCR đọc sai lần đầu thì lần sau vẫn nhận ra)
    return {"ok": True, "screens": screens[0], "cards": [dict(s["card"], seen=list(s["seen"])) for s in book.cards]}


def match(found: list, packages: list, currency: str | None) -> dict:
    """Mỗi gói của pool khớp bao nhiêu ô (chữ gói + giá loại tiền `currency` cùng ô + chữ phụ need / deny). Gói chưa có giá theo loại tiền →
    «no_price». Trả {packages: {code: {count, name, why?}}, unclaimed: [chữ của ô không gói nào nhận]}."""
    claimed, out = set(), {}
    for p in packages or []:
        code = str(p.get("code") or "")
        if not code:
            continue
        prices = p.get("prices") if isinstance(p.get("prices"), dict) else {}
        disp = str(((prices.get(currency) or {}) if currency else {}).get("display") or "")
        if not disp:
            out[code] = {"count": None, "name": p.get("name") or code, "why": "chưa có giá %s" % (currency or "?")}
            continue
        alts = stepexec.alternatives(str(p.get("ocr_text") or ""))
        # giá có SỐ TIỀN (×100) → so theo số tiền + loại tiền như bước mua (money.Price: «$0.89» = «0,89 US$»); không có thì so chữ như cũ
        import money
        price = money.Price.of((prices.get(currency) or {}).get("amount"), currency, disp)
        near = [price] if price is not None else stepexec.alternatives(disp)
        need = [x for x in (p.get("need") or []) if str(x).strip()]
        deny = [x for x in (p.get("deny") or []) if str(x).strip()]
        hits = [i for i, c in enumerate(found)
                if any(cards.matches(v, alts, near, v.get("size") or (1, 1), "below", need, deny) for v in (c.get("seen") or [c]))]
        claimed.update(hits)
        out[code] = {"count": len(hits), "name": p.get("name") or code,
                     "cards": [" · ".join(found[i]["fp"][:4]) for i in hits[:3]],          # chữ của các ô khớp (để người vận hành nhìn ra ô nào)
                     # nhận diện ĐÃ DÙNG để đếm: web nạp so với cấu hình gói hiện tại — admin sửa gói sau lần kiểm thì kết quả cũ không còn tính
                     "ident": {"ocr": str(p.get("ocr_text") or ""), "price": disp, "need": [str(x) for x in need], "deny": [str(x) for x in deny]}}
    unclaimed = [" · ".join(c["fp"][:4]) for i, c in enumerate(found) if i not in claimed]
    return {"packages": out, "unclaimed": unclaimed}


def check(nav, device: str, pool: dict, currency: str | None, direction: str = "left", abort=None) -> dict:
    """Quét + đối chiếu + lưu. `pool` = cấu hình pool từ web nạp ({code, rules, packages})."""
    marker = []
    for r in pool.get("rules") or []:
        if r.get("when") == "card_marker" and str(r.get("value") or "").strip():
            marker += stepexec.alternatives(str(r.get("value")))
    s = scan(nav, marker, direction, abort)
    if not s["ok"]:
        return s
    m = match(s["cards"], pool.get("packages") or [], currency)
    res = {"ok": True, "device": device, "pool": str(pool.get("code") or ""), "currency": currency or "", "at": time.time(),
           "cards": len(s["cards"]), "screens": s["screens"], "packages": m["packages"], "unclaimed": m["unclaimed"], "sent": False}
    save(device, res)
    return res


def load() -> dict:
    with _lock:
        try:
            with open(_file(), "r", encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}


def save(device: str, res: dict) -> None:
    with _lock:
        d = {}
        try:
            with open(_file(), "r", encoding="utf-8") as f:
                d = json.load(f)
            d = d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            pass
        d[device] = res
        os.makedirs(os.path.dirname(_file()), exist_ok=True)
        tmp = _file() + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _file())


def report() -> list:
    """Kết quả CHƯA gửi web nạp (gửi kèm /sync): [{device, pool, currency, checked_at, cards,
    packages: {code: {count, ocr, price, need, deny}}}] — ocr / price / need / deny = nhận diện đã dùng để đếm."""
    out = []
    for dev, r in load().items():
        if not isinstance(r, dict) or r.get("sent") or not r.get("ok"):
            continue
        out.append({"device": dev, "pool": r.get("pool") or "", "currency": r.get("currency") or "",
                    "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(r.get("at") or 0))), "cards": int(r.get("cards") or 0),
                    "packages": {c: {"count": v["count"], **(v.get("ident") or {})} for c, v in (r.get("packages") or {}).items()
                                 if isinstance(v, dict) and v.get("count") is not None}})
    return out


def mark_sent(entries) -> None:
    """Web nạp đã xử lý xong các kết quả này (so theo máy + lúc kiểm — `catalog_ack` của /sync) → thôi gửi."""
    with _lock:
        try:
            with open(_file(), "r", encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return
        changed = False
        for e in entries or []:
            r = d.get(e.get("device")) if isinstance(d, dict) else None
            if isinstance(r, dict) and time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(r.get("at") or 0))) == e.get("checked_at"):
                r["sent"] = True
                changed = True
        if changed:
            tmp = _file() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, _file())
