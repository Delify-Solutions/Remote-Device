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
RING_COVER_MIN = 0.7            # vòng bị mép ảnh cắt quá nhiều → không đủ để chắc → bỏ (nút sát mép vẫn còn ≥ 70% vòng)
BG_STD_MAX = 20.0               # phần NỀN trong ô mẫu (ngoài hai nét): lệch chuẩn tối đa — đầu mũi tên / hình vẽ khác chen vào ô → loại
ARM_DIFF_MAX = 0.35             # hai nét chéo lệch sáng nhau tối đa chừng này × độ tương phản (logo «X» nét dày nét mảnh → loại)
SAME_SPOT = 8                   # px: hai lần tìm trên hai ảnh liền nhau coi là CÙNG một nút khi lệch không quá chừng này


def _template(s: int, t: float, which: int = 3) -> np.ndarray:
    """Ô s×s: nền 0, nét chéo 1 dày t px — which: 1 = chỉ nét «\\», 2 = chỉ nét «/», 3 = cả hai (chữ X)."""
    T = np.zeros((s, s), np.float32)
    m = max(1, int(round(t / 2)))
    w = max(1, int(round(t)))
    if which & 1:
        cv2.line(T, (m, m), (s - 1 - m, s - 1 - m), 1.0, w, cv2.LINE_AA)
    if which & 2:
        cv2.line(T, (s - 1 - m, m), (m, s - 1 - m), 1.0, w, cv2.LINE_AA)
    return T


def _arms_even(win: np.ndarray, T: np.ndarray, s: int, t: float, bg_mean: float, contrast: float) -> bool:
    """Hai nét chéo của X ĐỀU nhau: độ sáng trung bình trên từng nét (bỏ phần giao nhau ở giữa) cùng phía so với nền và lệch nhau không quá
    ARM_DIFF_MAX × độ tương phản. Logo «X» một nét dày một nét mảnh / một nét đứt → loại."""
    d1, d2 = _template(s, t, 1) > 0.5, _template(s, t, 2) > 0.5
    only1, only2 = d1 & ~d2, d2 & ~d1
    if only1.sum() < 3 or only2.sum() < 3:
        return False
    m1, m2 = float(win[only1].mean()), float(win[only2].mean())
    if (m1 - bg_mean) * (m2 - bg_mean) <= 0:
        return False
    return abs(m1 - m2) <= ARM_DIFF_MAX * contrast


def _ring(gray: np.ndarray, cx: float, cy: float, r0: float, r1: float, diag: bool = False):
    """Độ sáng trên vòng r0..r1 quanh (cx, cy), CHỈ theo 4 hướng ngang/dọc (±25° — đầu nhánh chéo của X không lọt vào), hoặc với
    diag=True CHỈ theo 4 hướng chéo (±20°, nối dài các nhánh X ra ngoài đầu nét). Trả (trung bình, lệch chuẩn, tỉ lệ phần vòng nằm trong
    ảnh) hoặc None khi quá ít điểm."""
    h, w = gray.shape
    yy, xx = np.ogrid[:h, :w]
    d = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
    ang = np.degrees(np.arctan2(yy - cy, xx - cx)) % 90
    sector = (np.abs(ang - 45) <= 20) if diag else ((ang <= 25) | (ang >= 65))
    m = (d >= r0) & (d <= r1) & sector
    n = int(m.sum())
    if n < 20:
        return None
    v = gray[m]
    full = math.pi * (r1 * r1 - r0 * r0) * (40.0 if diag else 50.0) / 90.0     # diện tích vòng (4 cung) nếu không bị mép ảnh cắt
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
                contrast = abs(float(stroke.mean()) - bg_mean)
                # nền «xa nét» (cách nét mẫu ≥ ~0,12 cạnh ô — nét thật dày hơn nét mẫu không bị tính là nền lổn nhổn) phải trơn
                k = max(3, int(round(0.12 * s)) | 1)
                far = cv2.dilate((T > 0.05).astype(np.uint8), np.ones((k, k), np.uint8)) == 0
                far_bg = win[far] if int(far.sum()) >= 5 else bg
                if contrast < CONTRAST_MIN or float(far_bg.std()) > BG_STD_MAX:
                    continue
                if not _arms_even(win, T, s, max(2.0, tr * s), bg_mean, contrast):
                    continue
                cx, cy = px + s / 2.0, py + s / 2.0
                rs = _ring(gray, cx, cy, 0.55 * s, 0.80 * s)
                if rs is None or rs[2] < RING_COVER_MIN or rs[1] > RING_STD_MAX or abs(rs[0] - bg_mean) > RING_BG_MAX:
                    continue
                # ngoài ĐẦU các nét chéo (nét X dừng ở góc ô) cũng phải là nền trơn: đầu mũi tên «⤧» / hình vẽ nối dài → loại
                tip = _ring(gray, cx, cy, 0.80 * s, 0.95 * s, diag=True)
                if tip is None or tip[2] < RING_COVER_MIN or tip[1] > RING_STD_MAX or abs(tip[0] - bg_mean) > RING_BG_MAX:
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



AROUND_DIFF = 40        # một điểm ảnh «đã đổi» khi mức xám lệch quá chừng này
AROUND_SAME = 0.02      # màn hình còn «y như cũ» khi tỉ lệ điểm đã đổi (ngoài chỗ con trỏ) dưới mức này — banner đóng / màn đổi thì ≫ 20%
# «Vẫn CHÍNH banner đó» sau một cú bấm X (stepexec.close_banner): so chặt hơn nhiều — hai banner cùng khuôn, chỉ khác tên / tông màu, là HAI banner.
# Nhận nhầm hai banner là một thì đơn treo oan; nhận nhầm một thành hai chỉ là bấm X thêm (đã có giới hạn thời gian).
STUCK_DIFF = 12
STUCK_SAME = 0.005


def same_except(a, b, pos, r_excl: float, level: int = AROUND_DIFF, limit: float = AROUND_SAME) -> bool:
    """Ảnh `b` còn y như ảnh `a` trên CẢ màn hình, trừ hình tròn bán kính r_excl quanh `pos` (chỗ con trỏ đang đè) — dùng khi con trỏ ĐÈ
    lên chính nút X (ảnh lúc con trỏ tới nơi không vá được chỗ con trỏ) nên không nhận lại được nút: màn hình không đổi gì ngoài chỗ con
    trỏ = banner vẫn nằm yên đó. Banner đã đóng / màn hình đổi → khác nhiều → False. Ảnh khác cỡ / lỗi → False (không chắc thì không bấm)."""
    try:
        if a is None or b is None or not hasattr(a, "shape") or a.shape != b.shape or a.ndim != 3:
            return False
        H, W = a.shape[:2]
        ga = cv2.cvtColor(np.ascontiguousarray(a[:, :, :3]), cv2.COLOR_BGR2GRAY)
        gb = cv2.cvtColor(np.ascontiguousarray(b[:, :, :3]), cv2.COLOR_BGR2GRAY)
        diff = cv2.absdiff(ga, gb) > level
        cv2.circle(diff.view(np.uint8), (int(pos[0]), int(pos[1])), int(math.ceil(r_excl)), 0, -1)
        return float(diff.mean()) < limit
    except Exception:
        return False


RING_SAME = 0.01        # vành SÁT quanh nút (ngay ngoài chỗ con trỏ có thể phủ) còn «y như cũ» khi tỉ lệ điểm đã đổi dưới mức này


def same_ring(a, b, pos, r_in: float, r_out: float) -> bool:
    """Vành r_in..r_out quanh `pos` của ảnh `b` còn y như ảnh `a` (chặt hơn same_except: ≤ RING_SAME) — phần banner sát quanh nút X, ngay
    ngoài chỗ con trỏ có thể phủ. Vành bị mép ảnh cắt quá nửa / ảnh lỗi → False."""
    try:
        if a is None or b is None or not hasattr(a, "shape") or a.shape != b.shape or a.ndim != 3:
            return False
        H, W = a.shape[:2]
        x, y = float(pos[0]), float(pos[1])
        x0, y0, x1, y1 = max(0, int(x - r_out)), max(0, int(y - r_out)), min(W, int(x + r_out) + 1), min(H, int(y + r_out) + 1)
        if x1 <= x0 or y1 <= y0:
            return False
        ga = cv2.cvtColor(np.ascontiguousarray(a[y0:y1, x0:x1, :3]), cv2.COLOR_BGR2GRAY)
        gb = cv2.cvtColor(np.ascontiguousarray(b[y0:y1, x0:x1, :3]), cv2.COLOR_BGR2GRAY)
        yy, xx = np.ogrid[y0:y1, x0:x1]
        d = np.sqrt((xx - x) ** 2 + (yy - y) ** 2)
        m = (d > r_in) & (d <= r_out)
        if m.sum() < 0.5 * math.pi * (r_out * r_out - r_in * r_in):
            return False
        return float((cv2.absdiff(ga, gb) > AROUND_DIFF)[m].mean()) < RING_SAME
    except Exception:
        return False
