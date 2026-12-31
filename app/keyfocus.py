#!/usr/bin/env python3
"""
keyfocus.py — nhận «khung chọn» của iOS Full Keyboard Access trên ảnh chụp màn hình (hàm thuần, không đụng máy).

iPhone bật Full Keyboard Access thì bàn phím ngoài điều khiển được: `combo ctrl tab` chuyển khung chọn sang phần tử kế, `key space` bấm phần tử đang có
khung. Bước «nếu thấy … thì bấm» (stepexec) dùng cách đó khi hộp thoại không nhận cú bấm con trỏ — và chỉ được nhấn phím cách khi NHÌN THẤY khung nằm trên
đúng nút, nên phải nhận ra khung bằng ảnh.

Đo trên máy thật 2026-12-31 (iPhone 8, iOS 16.7.10, ảnh PNG gốc 750×1334): khung là viền bo góc gồm HAI LỚP MÀU CỐ ĐỊNH nằm sát nhau, không pha với nền
(giống hệt trên nền tối / sáng / xám), mỗi lớp ≈ 4 px, tổng 7–8 px. Quanh nút hộp thoại ≈ 265×86 px, quanh nút AssistiveTouch 120×120 px; còn có «viền nhóm»
to bằng cả vùng nội dung. Khung tự ẩn sau 15 giây không có phím.
"""
from __future__ import annotations

import cv2
import numpy as np

LAYERS = ((246, 120, 52), (235, 188, 153))      # hai lớp màu của khung, BGR (ảnh của nav.e.screenshot() là BGR); RGB: (52,120,246) và (153,188,235)
TOL = 14                 # sai số mỗi kênh màu
MIN_RUN = 40             # cạnh ngang / cạnh đứng: đoạn thẳng ngắn nhất (px)
THICK = (3, 14)          # bề dày một cạnh (px): dưới = đường kẻ mảnh, trên = hình ĐẶC
MIN_LAYER = 2            # mỗi lớp màu phải dày ít nhất chừng này hàng ở cả cạnh trên lẫn cạnh dưới (viền MỘT màu khử răng cưa trên nền sáng có thể sinh ra
#                          một hàng màu pha trùng màu lớp kia)
ENDS = 34                # hai đầu của hai hàng liền nhau trong một cạnh, và của cạnh trên với cạnh dưới, lệch nhau tối đa (px)
MIN_GAP = 16             # khoảng hở tối thiểu giữa cạnh trên và cạnh dưới (px)
BIG = 0.35               # khung chiếm quá chừng này màn hình = viền của cả nhóm, không phải của một nút
ASSIST = (0.12, 0.22)    # cạnh khung quanh nút AssistiveTouch, tính theo CẠNH NGẮN của màn hình (đo: 120 px trên màn 750)


def _bands(mask):
    """Các dải ngang [y0, y1, x0, x1] (x1 không tính) của `mask`: những hàng liền nhau cùng có một đoạn thẳng ≥ MIN_RUN ở gần cùng chỗ, dày trong khoảng THICK."""
    m = (mask != 0).astype(np.int8)
    d = np.diff(np.pad(m, ((0, 0), (1, 1))), axis=1)
    ys, x0s = np.nonzero(d == 1)                      # theo thứ tự hàng rồi cột → điểm đầu và điểm cuối cùng thứ tự với nhau
    x1s = np.nonzero(d == -1)[1]
    keep = x1s - x0s >= MIN_RUN
    out, live = [], []
    for y, a, b in zip(ys[keep].tolist(), x0s[keep].tolist(), x1s[keep].tolist()):
        out += [r for r in live if r[1] < y - 1]
        live = [r for r in live if r[1] >= y - 1]
        r = next((r for r in live if r[1] == y - 1 and abs(a - r[2]) <= ENDS and abs(b - r[3]) <= ENDS), None)      # (góc bo: hàng trong dài hơn hàng ngoài;
        #                              điểm khử răng cưa còn cắt cụt đầu hàng thêm ~20 px — đo trên ảnh thật)
        if r is None:
            live.append([y, y, a, b])
        else:
            r[1], r[2], r[3] = y, min(r[2], a), max(r[3], b)
    return sorted(r for r in out + live if THICK[0] <= r[1] - r[0] + 1 <= THICK[1])


def _layered(layers, band) -> bool:
    """Cạnh `band` có đủ CẢ HAI lớp màu không: mỗi màu phủ quá nửa bề ngang ở ít nhất MIN_LAYER hàng."""
    y0, y1, x0, x1 = band
    return all(int(((m[y0:y1 + 1, x0:x1] != 0).sum(axis=1) * 2 > x1 - x0).sum()) >= MIN_LAYER for m in layers)


def rings(img) -> list:
    """Các khung chọn (x0, y0, x1, y1) trên ảnh BGR. Khung = cạnh trên + cạnh dưới khớp nhau hai đầu, có ít nhất một cạnh đứng, và đủ hai lớp màu —
    hình xanh ĐẶC, viền một màu, đường kẻ mảnh, chữ / biểu tượng xanh đều không phải."""
    if getattr(img, "ndim", 0) != 3 or img.shape[2] not in (3, 4) or min(img.shape[:2]) < MIN_RUN:      # (4 kênh: bỏ kênh alpha ở dưới)
        return []
    layers = [cv2.inRange(img[:, :, :3], tuple(max(0, v - TOL) for v in c), tuple(min(255, v + TOL) for v in c)) for c in LAYERS]
    mask = cv2.bitwise_or(*layers)
    flat = [b for b in _bands(mask) if _layered(layers, b)]
    if len(flat) < 2:
        return []
    posts = _bands(mask.T)                            # cạnh đứng: [x0, x1, y0, y1]
    found = []
    for i, t in enumerate(flat):
        for u in flat[i + 1:]:
            if u[0] - t[1] < MIN_GAP or abs(t[2] - u[2]) > ENDS or abs(t[3] - u[3]) > ENDS:
                continue
            x0, y0, x1, y1 = min(t[2], u[2]), t[0], max(t[3], u[3]), u[1]
            if any((abs(p[0] - x0) <= 18 or abs(p[1] + 1 - x1) <= 18) and p[2] >= y0 - 8 and p[3] <= y1 + 9 and p[3] - p[2] >= 0.4 * (y1 - y0) for p in posts):
                found.append((x0, y0, x1, y1))
    return found


def _area(r) -> int:
    return (r[2] - r[0]) * (r[3] - r[1])


def pick(found, point, shape):
    """Khung NHỎ NHẤT chứa `point` (x, y); khung chiếm quá BIG màn hình là viền nhóm → bỏ. Không có → None."""
    ok = [r for r in found if r[0] <= point[0] <= r[2] and r[1] <= point[1] <= r[3] and _area(r) <= BIG * shape[0] * shape[1]]
    return min(ok, key=_area) if ok else None


def on_assistive(ring, shape) -> bool:
    """Khung này có phải đang nằm trên nút AssistiveTouch (nút home ảo) không: gần vuông, cạnh bằng ASSIST của cạnh ngắn màn hình."""
    w, h, short = ring[2] - ring[0], ring[3] - ring[1], min(shape[:2])
    return h > 0 and 0.8 <= w / h <= 1.25 and all(ASSIST[0] * short <= v <= ASSIST[1] * short for v in (w, h))
