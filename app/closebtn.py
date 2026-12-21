#!/usr/bin/env python3
"""
closebtn.py — tìm NÚT ĐÓNG «X» của banner / quảng cáo ở GÓC TRÊN-PHẢI màn hình, bằng hình (không cần chữ, không cần khai trước).

Vì sao: sau khi đăng nhập, game (eFootball) hay bật banner gói / sự kiện — lúc có lúc không, chữ mỗi lần một khác («Epic Japan — Limited
Draw», «BLACK FRIDAY Campaign», khảo sát…) — che mất màn hình mà bước kế tiếp cần (đơn thật NG261221B1AE3 hỏng vì vậy). Cái chung của các
banner là nút X tròn ở góc trên-phải. Module này chỉ TÌM nút đó; bấm hay không là việc của stepexec.close_banner (chỉ bật trong chặng «vào
danh sách gói» của đơn, không bao giờ ở giai đoạn mua).

Cách tìm (đo trên ảnh thật 2026-12-21: banner «Limited Draw» ở máy 04 → (1278,55) trên ảnh 1334×750; hộp khảo sát trong tài liệu luồng nạp):
  1. Chỉ xét vùng góc trên-phải (ROI) — nút đóng của banner luôn ở đó; nút mua (×1 100 / ×10 900), «See All»… nằm ngoài vùng này.
  2. So khớp với mẫu chữ X (hai nét chéo) ở nhiều cỡ / độ dày nét (TM_CCOEFF_NORMED; lấy |điểm| nên X sáng trên nền tối hay X tối trên
     nền sáng đều được).
  3. Lọc chặt (thà bỏ sót còn hơn bấm nhầm vào tài khoản của khách): nét X phải tương phản rõ với nền ngay trong ô; VÀ vòng quanh X theo 4
     hướng ngang/dọc (tránh đầu nhánh chéo) phải là MỘT màu đều, cùng màu nền trong ô — tức X nằm giữa một nút trơn (hình tròn / vuông).
     Chữ «x» trong một dòng chữ có chữ khác kề bên → vòng không đều → loại. Biểu tượng nhà / mũi tên «↗» ở góc trên-phải trang Shop:
     điểm khớp ≤ 0,70 và vòng không đều → loại (đo trên ảnh thật: nút X thật 0,92–0,93, vòng lệch chuẩn 1–4).
Biết trước còn hở: nút X KHÔNG có nền trơn bao quanh (X trần trên ảnh nền có hoa văn) bị bỏ qua; X trên một mảng màu trơn thì được coi là
nút đóng (thường đúng là vậy). Banner không có X (chỉ có «Continue») — stepexec.close_banner lo.
"""
from __future__ import annotations
import math

import cv2
import numpy as np

ROI = (0.60, 1.0, 0.0, 0.30)    # (x0, x1, y0, y1) theo tỉ lệ khung ảnh: góc trên-phải
SIZES = [0.010 * 1.12 ** k for k in range(14)]   # cạnh ô mẫu X theo tỉ lệ BỀ RỘNG ảnh (~13 px … ~58 px trên ảnh 1334)
STROKES = (0.10, 0.16, 0.22)    # độ dày nét X theo tỉ lệ cạnh ô
PEAKS = 4                       # mỗi cỡ mẫu xét tối đa chừng này đỉnh khớp
SCORE_MIN = 0.80                # điểm khớp mẫu tối thiểu (thật: 0,92–0,93; vật khác ở góc trên-phải: ≤ 0,70)
CONTRAST_MIN = 60.0             # chênh sáng nét X ↔ nền trong ô (0–255) tối thiểu (thật: 87–94)
RING_STD_MAX = 8.0              # vòng quanh X: lệch chuẩn độ sáng tối đa (thật: 1–4; biểu tượng / chữ: ≥ 29; ảnh nền có hoa văn: ~12)
RING_BG_MAX = 30.0              # vòng quanh X phải cùng màu nền trong ô (chênh tối đa)
RING_COVER_MIN = 0.9            # vòng bị mép ảnh cắt quá nhiều → không đủ để chắc → bỏ
SAME_SPOT = 8                   # px: hai lần tìm trên hai ảnh liền nhau coi là CÙNG một nút khi lệch không quá chừng này


def _template(s: int, t: float) -> np.ndarray:
    """Ô s×s: nền 0, hai nét chéo 1 dày t px."""
    T = np.zeros((s, s), np.float32)
    m = max(1, int(round(t / 2)))
    w = max(1, int(round(t)))
    cv2.line(T, (m, m), (s - 1 - m, s - 1 - m), 1.0, w, cv2.LINE_AA)
    cv2.line(T, (s - 1 - m, m), (m, s - 1 - m), 1.0, w, cv2.LINE_AA)
    return T


def _ring(gray: np.ndarray, cx: float, cy: float, r0: float, r1: float):
    """Độ sáng trên vòng r0..r1 quanh (cx, cy), CHỈ theo 4 hướng ngang/dọc (±25°) — đầu nhánh chéo của X không lọt vào.
    Trả (trung bình, lệch chuẩn, tỉ lệ phần vòng nằm trong ảnh) hoặc None khi quá ít điểm."""
    h, w = gray.shape
    yy, xx = np.ogrid[:h, :w]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx)) % 90
    m = (d >= r0) & (d <= r1) & ((ang <= 25) | (ang >= 65))
    n = int(m.sum())
    if n < 20:
        return None
    v = gray[m]
    full = math.pi * (r1 * r1 - r0 * r0) * 50.0 / 90.0       # diện tích vòng (4 cung ±25°) nếu không bị mép ảnh cắt
    return float(v.mean()), float(v.std()), n / full


def find_all(img) -> list:
    """Mọi nút X đạt chuẩn trong vùng góc trên-phải của ảnh BGR `img`: [(x, y, điểm)] theo toạ độ ẢNH, điểm cao trước. Ảnh lỗi → []."""
    if img is None or not hasattr(img, "shape") or img.ndim != 3 or img.shape[2] < 3:
        return []
    H, W = img.shape[:2]
    x0, x1, y0, y1 = int(ROI[0] * W), int(ROI[1] * W), int(ROI[2] * H), int(ROI[3] * H)
    if x1 - x0 < 16 or y1 - y0 < 16:
        return []
    gray = cv2.cvtColor(np.ascontiguousarray(img[y0:y1, x0:x1, :3]), cv2.COLOR_BGR2GRAY).astype(np.float32)
    found = []
    for frac in SIZES:
        s = max(9, int(round(frac * W)))
        if gray.shape[0] < s + 2 or gray.shape[1] < s + 2:
            continue
        for tr in STROKES:
            T = _template(s, max(2.0, tr * s))
            score = np.abs(cv2.matchTemplate(gray, T, cv2.TM_CCOEFF_NORMED))
            score = np.nan_to_num(score, nan=0.0)                     # ô màu đều tuyệt đối → NaN
            for _ in range(PEAKS):
                _, mv, _, (px, py) = cv2.minMaxLoc(score)
                if mv < SCORE_MIN:
                    break
                score[max(0, py - s // 2):py + s // 2 + 1, max(0, px - s // 2):px + s // 2 + 1] = 0
                win = gray[py:py + s, px:px + s]
                stroke, bg = win[T > 0.5], win[T < 0.05]
                if stroke.size < 5 or bg.size < 5:
                    continue
                bg_mean = float(bg.mean())
                if abs(float(stroke.mean()) - bg_mean) < CONTRAST_MIN:
                    continue
                cx, cy = px + s / 2.0, py + s / 2.0
                rs = _ring(gray, cx, cy, 0.55 * s, 0.80 * s)
                if rs is None or rs[2] < RING_COVER_MIN or rs[1] > RING_STD_MAX or abs(rs[0] - bg_mean) > RING_BG_MAX:
                    continue
                found.append((int(round(cx + x0)), int(round(cy + y0)), round(float(mv), 3)))
    found.sort(key=lambda f: -f[2])
    out = []                                                           # gộp các lần thấy cùng một nút (nhiều cỡ mẫu)
    for f in found:
        if all(abs(f[0] - o[0]) > SAME_SPOT or abs(f[1] - o[1]) > SAME_SPOT for o in out):
            out.append(f)
    return out


def find(img):
    """Nút X đạt chuẩn rõ nhất: (x, y) theo toạ độ ảnh, hoặc None."""
    f = find_all(img)
    return (f[0][0], f[0][1]) if f else None


def still_at(img, pos, tol: int = SAME_SPOT) -> bool:
    """Ảnh `img` vẫn có một nút X đạt chuẩn ngay tại `pos` (lệch ≤ tol px)?"""
    return any(abs(x - pos[0]) <= tol and abs(y - pos[1]) <= tol for x, y, _ in find_all(img))
