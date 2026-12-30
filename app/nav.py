#!/usr/bin/env python3
"""
nav.py — điều hướng chuột tuyệt đối bằng cách VỀ GÓC rồi di lượng cố định.

Ý tưởng: con trỏ iOS không đọc được vị trí (mờ nhanh), nhưng:
  - "về góc" (di âm thật nhiều) luôn ghim con trỏ ở (0,0) -> gốc cố định.
  - cùng một chuỗi lệnh move -> con trỏ tới cùng một chỗ (lặp lại được).
Nên ta TÌM 1 lần vector move (ax,ay) click trúng mỗi nút, lưu lại, phát lại mãi.

    from nav import Nav
    n = Nav(port, udid)
    n.home()                 # ghim con trỏ góc trên-trái
    n.tap_move(ax, ay)       # di (ax,ay) từ góc rồi click
"""
from __future__ import annotations
import contextlib, math, os, random, re, shutil, sys, time

import cv2
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hands import Hands
from eyes import Eyes, norm_text


def _dist(a, b) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _unpoint(img, ref, p, d, disk=False):
    """Bản sao của `img` với ô vuông cạnh 2·d quanh con trỏ (tâm p) lấy từ ảnh nền `ref` (chụp lúc con trỏ ghim ở góc).
    Con trỏ trên ảnh (cả viền) rộng ~1.5·d → ô 2·d phủ hết. Cùng hệ trục, cùng cỡ ảnh; khác cỡ thì trả nguyên `img`.
    `disk`: chỉ vá HÌNH TRÒN bán kính 0,9·d (không vá cả ô vuông) — dùng khi `ref` là một ảnh còn con trỏ ở chỗ khác gần đó: con trỏ
    (kể cả viền màu: bán kính ≤ ~0,82·d, đo thật 56–62 px với d = 38) nằm gọn trong hình tròn 0,9·d; con trỏ của ảnh `ref` cách p từ
    1,8·d trở lên thì mép gần nhất của nó cách p ≥ 0,98·d — nằm hẳn ngoài hình tròn (góc ô vuông, cách tâm 1,41·d, thì có thể dính)."""
    if ref is None or ref.shape != img.shape:
        return img
    h, w = img.shape[:2]
    x0, y0 = max(0, int(p[0] - d)), max(0, int(p[1] - d))
    x1, y1 = min(w, int(p[0] + d) + 1), min(h, int(p[1] + d) + 1)
    out = img.copy()
    if disk:
        m = np.zeros((h, w), np.uint8)
        cv2.circle(m, (int(p[0]), int(p[1])), int(0.9 * d), 255, -1)
        out[m > 0] = ref[m > 0]
    else:
        out[y0:y1, x0:x1] = ref[y0:y1, x0:x1]
    return out


def _seg_dist(p, a, b) -> float:
    """Khoảng cách từ điểm p tới ĐOẠN THẲNG a–b."""
    vx, vy = b[0] - a[0], b[1] - a[1]
    L2 = vx * vx + vy * vy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / L2))
    return _dist(p, (a[0] + t * vx, a[1] + t * vy))


LOST = "chưa đưa được con trỏ tới nơi"            # lý do «không bấm» khi hết lượt nhìn mà chưa tới đích (stepexec._tap thử lại MỘT lần)
OFFSCREEN = "điểm cần bấm nằm ngoài màn hình"     # lý do «không bấm» khi đích nằm ngoài ảnh (stepexec._tap thử lại khi gặp câu này)
# lý do «không bấm» khi con trỏ ĐÃ tới đích mà hàm kiểm (verify) báo thứ cần bấm không còn ở đó (kể cả sau khi đã xét «nút chỉ đổi màu dưới
# con trỏ» — _tap_at/hover_park): màn hình đã đổi, hoặc không chứng minh được chỉ là nút đổi màu — như trước giờ, thà không bấm. Đưa con trỏ lại
# ĐÚNG chỗ cũ khi gặp câu này là vô nghĩa (stepexec._tap không làm); các bước bấm ngoài giai đoạn mua thì TÌM LẠI đích từ đầu một lần
# (stepexec._moved_on).
VANISHED = "con trỏ đã tới nơi nhưng thứ cần bấm không còn ở đó"
CANCELLED = "đã cắt giữa chừng (bấm Dừng, hoặc thao tác quá lâu) — chưa nhấn gì"      # Nav.cancel


# Ngưỡng của phép chứng minh «nút chỉ đổi màu dưới con trỏ» (_hover_block / _hover_same / _hover_still, dùng trong _tap_at → hover_park).
# Số đo (2026-12-21) — ảnh lỗi THẬT của đơn 2026-12-20 (nút «Login» trang e-mail KONAMI, MỘT cặp ảnh: ảnh nền + ảnh lúc hỏng, lưu nửa cỡ
# JPEG; thử ở cỡ đó (D=19) và phóng 2 lần (D=38), tâm con trỏ đặt TAY theo viền Lục — bộ dò con trỏ không tìm ra con trỏ trên cặp ảnh JPEG
# này) và ảnh dựng từ đúng màu đo được (chữ Hershey, cỡ chữ như nút thật; nguyên ảnh / làm mờ / JPEG q40–70 / thu nửa rồi phóng lại):
#   • ĐÚNG (chỉ đổi màu): ô xấu nhất 0 điểm ảnh trên ảnh thật (tâm con trỏ lệch tới ±6 px với cỡ con trỏ có viền, POINTER_MAX 1,75; nếu máy
#     có viền mà vẫn dùng cỡ thường 1,5 — chưa use_ring — chỉ còn chịu ±3 px: ±4 → 8, ±5 → 38 điểm → trượt, không bấm, không bấm sai), 0–1 trên
#     ảnh dựng. Nét chữ thấy được ngoài con trỏ: 102–149 điểm ở D=38 (ngưỡng HOVER_GLYPH·D² = 72).
#   • SAI (một ký tự khác NGOÀI chỗ con trỏ), chữ Hershey cỡ 1,2 nét 3 (≈ chữ nút thật): «59s→58s», «1234→1284», «10→16 Packs», «Level 18→19»,
#     «account 1→7» ≥ 117 điểm ảnh / ô; ca khó nhất «1,000 → 1.000» (phẩy → chấm) 9 (ảnh mờ) – 17; ký tự đổi sát mép con trỏ 10–18; chữ dời
#     3–8 px ≥ 47. Chữ cỡ 1,0 nét 2: thấp nhất 6. Chữ cỡ 0,7 nét 1 (nét chữ 1 px): «phẩy → chấm» chỉ còn 2–4, và 0 khi ảnh mờ — GIỚI HẠN: khác
#     biệt cỡ 1 điểm ảnh bị làm mờ mất thì không phép so ảnh nào thấy.
#   Ngưỡng HOVER_LOCAL·D² ≈ 1 điểm / ô ở D=38: ĐÚNG ≤ 1 < 2 ≤ SAI (trừ giới hạn trên). Mức tách đo trên CHỮ HERSHEY của OpenCV; phông thật của
#   iOS chưa đo ca «sai» nào (chỉ có một cặp ảnh thật, là ca «đúng»). Ký tự đổi nằm GỌN dưới con trỏ: phép so này KHÔNG thấy (0 điểm) — phần
#   đó do ảnh lúc con trỏ đã ra khỏi nút gánh (hover_park); phép so này chỉ là cửa DUY NHẤT trong 1–2 s giữa ảnh `away` và ảnh `back`.
HOVER_FG = 40          # điểm lệch khỏi màu nền của nút (trung vị) quá chừng này mức xám = nét chữ / hình trên nút — không cần biết chữ sáng hay tối
HOVER_FILL = 10.0      # nền nút phải PHẲNG: độ lệch chuẩn mức xám của phần nền ≤ chừng này ở CẢ hai ảnh
HOVER_SOLID = 0.8      # mảng đổi phải lấp ≥ 80% khung bao của nó (một khối nút, không phải các mẩu rời / nội dung lạ)
HOVER_GLYPH = 0.05     # nét chữ thấy được ngoài chỗ con trỏ (ở CẢ hai ảnh) ≥ chừng này × D² điểm ảnh (D=38: 72) — ít hơn thì không đủ bằng chứng
                       # (ảnh thật: con trỏ viền đè giữa chữ «Login», còn thấy 107–149 điểm ở D=38)
HOVER_BAND = 0.03      # quanh nút (lề D): phần đổi ngoài mảng nút ≤ 3% — không có gì khác đổi sát bên (chỉ xét ở _hover_same: hai ảnh cách nhau 1–2 s)
HOVER_DIFF = 0.4       # một điểm ảnh «khác» khi độ đậm nét chữ (0 = màu nền nút, 1 = màu chữ — tính riêng trên MỖI ảnh) lệch > chừng này
HOVER_WIN = 0.5        # cạnh ô so cục bộ = chừng này × D (≈ cỡ một ký tự)
HOVER_LOCAL = 0.001    # mọi ô: số điểm ảnh «khác» ≤ chừng này × D² (D=38: 1 điểm; D=19: 0) — một ký tự khác (vết khác ≥ 2 điểm ảnh) ở bất cứ đâu
                       # ngoài con trỏ là trượt
HOVER_SLACK = 0.12     # nới hình tròn bỏ quanh con trỏ thêm chừng này × D (tâm con trỏ đo được lệch vài px — viền lọt ra thì thành «nét lạ»)


def _pointer_r(d, pmax=1.0) -> float:
    """Bán kính hình tròn CHẮC CHẮN phủ con trỏ (kể cả viền màu) quanh tâm đo được: con trỏ thường ≈ 0,5·d; có viền Lục đo thật bán kính ngoài
    28–31 px ở d = 38 (≈ 0,8·d) → 0,45·d·pmax + 3 (pmax = Eyes.POINTER_MAX: 1,5 thường / 1,75 có viền)."""
    return 0.45 * d * pmax + 3


def _hover_block(a, b, p, at, d, pmax=1.0, alone=True):
    """Mảng đổi giữa `a` và `b` chứa con trỏ `p` và đích `at` có HÌNH DẠNG của một nút đổi màu không: to hơn hẳn con trỏ, ≤ Eyes.HOVER_MAX
    màn hình, một khối đặc (≥ HOVER_SOLID khung bao), quanh nút (lề d) phần đổi ngoài mảng ≤ HOVER_BAND diện tích dải lề (tỉ lệ DIỆN TÍCH —
    một ký hiệu nhỏ mới hiện sát nút vẫn lọt). Về NỘI DUNG của nút không chứng minh gì, nhưng KẾT QUẢ của nó được dùng tiếp: khung nút
    (x0, y0, w, h) là chỗ hover_park tính hướng / quãng đưa con trỏ RA khỏi nút và là vùng _hover_still so với ảnh nền; mask mảng là
    lòng nút mà _hover_same so từng ô.
    `alone`=False (cặp ảnh nền ↔ ảnh lúc con trỏ vừa tới, cách nhau nhiều giây — chỉ để biết KHUNG nút, không chứng minh gì): một thứ khác hiện ra
    cạnh nút không phủ quyết; nó sát nút tới mức phép lấp khe của Eyes._changed nối liền hai mảng thì tách lại bằng mask THÔ (chưa lấp khe).
    Trả ((mask mảng uint8, (x0, y0, w, h)), lời ghi) hoặc (None, lý do)."""
    if a is None or b is None or a.shape != b.shape:
        return None, "khác cỡ ảnh"
    raw, mask = Eyes._changed(a, b)
    got = _hover_shape(raw, mask, p, at, d, pmax, alone)
    if got[0] is None and not alone:
        split = _hover_shape(raw, raw, p, at, d, pmax, alone)
        if split[0] is not None:
            return split
    return got


def _hover_shape(raw, mask, p, at, d, pmax, alone):
    """Phần xét hình dạng của _hover_block trên một mask đã chọn."""
    H, W = mask.shape[:2]
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    x, y = int(p[0]), int(p[1])
    if not (0 <= x < W and 0 <= y < H) or not lab[y, x]:
        return None, "chỗ con trỏ không nằm trong mảng đổi"
    c = int(lab[y, x])
    ax, ay = int(at[0]), int(at[1])
    if not (0 <= ax < W and 0 <= ay < H) or int(lab[ay, ax]) != c:
        return None, "đích không nằm trong mảng đổi chứa con trỏ"
    x0, y0, w, h, area = (int(v) for v in st[c])
    r = _pointer_r(d, pmax)
    if area < 2 * math.pi * r * r:
        return None, "mảng đổi chỉ cỡ con trỏ (nút không đổi màu)"
    if w * h > Eyes.HOVER_MAX * W * H:
        return None, "mảng đổi quá lớn (%dx%d) — không phải một nút" % (w, h)
    if area < HOVER_SOLID * w * h:
        return None, "mảng đổi không phải một khối đặc (lấp %d%% khung bao)" % (100 * area // max(1, w * h))
    comp = (lab == c).astype(np.uint8)
    m = int(d)
    band = np.zeros((H, W), np.uint8)
    band[max(0, y0 - m):min(H, y0 + h + m), max(0, x0 - m):min(W, x0 + w + m)] = 1
    band[comp > 0] = 0
    nb = int(band.sum())
    if alone and nb and int(((raw > 0) & (band > 0)).sum()) > HOVER_BAND * nb:
        return None, "quanh nút còn chỗ khác đổi"
    return (comp, (x0, y0, w, h)), "nút %dx%d lấp %d%%" % (w, h, 100 * area // max(1, w * h))


def _worst_cell(m, d):
    """Số điểm ảnh bật nhiều nhất trong một ô vuông cạnh HOVER_WIN·d (trượt khắp ảnh) và tâm ô đó — phép đo CỤC BỘ: một ký tự khác ở
    bất cứ đâu dồn cả vào một ô, không bị «pha loãng» bởi phần chữ còn lại như một tỉ lệ chung trên cả nhãn."""
    s = max(5, int(round(HOVER_WIN * d))) | 1
    win = cv2.boxFilter(m.astype(np.float32), -1, (s, s), normalize=False, borderType=cv2.BORDER_CONSTANT)
    yy, xx = np.unravel_index(int(np.argmax(win)), win.shape)
    return float(win[yy, xx]), (int(xx), int(yy))


def _ink(im, inner):
    """Độ đậm NÉT CHỮ của từng điểm ảnh trên nút, tính riêng trên ảnh này: 0 = màu nền nút (trung vị trong `inner`), 1 = màu chữ (phân vị
    90 của các điểm lệch nền > HOVER_FG). Không phụ thuộc chữ sáng trên nền tối hay ngược lại, cũng không phụ thuộc độ tương phản: nút đổi
    màu (đỏ chữ trắng → hồng nhạt chữ xám, kể cả lúc đang chuyển màu) giữ nguyên bản đồ này tới từng điểm ảnh khử răng cưa — mép chữ là pha
    trộn tuyến tính nền/chữ với CÙNG tỉ lệ ở cả hai màu. Trả (bản đồ float32, số điểm nét chữ (đậm > 0,5), độ lệch chuẩn của nền)."""
    g = cv2.cvtColor(im, cv2.COLOR_BGR2GRAY).astype(np.float32)
    med = float(np.median(g[inner]))
    dev = np.abs(g - med)
    fg = inner & (dev > HOVER_FG)
    if not fg.any():
        return np.zeros_like(dev), 0, (float(g[inner].std()) if inner.any() else 999.0)
    c = max(float(np.percentile(dev[fg], 90)), float(HOVER_FG))
    ink = np.clip(dev / c, 0.0, 1.0)
    bg = inner & ~fg
    return ink, int((inner & (ink > 0.5)).sum()), (float(g[bg].std()) if bg.any() else 999.0)


def _hover_same(a, b, p, at, d, pmax=1.0):
    """`b` (con trỏ ở `p`, đứng trên nút) có phải CHÍNH nút của ảnh `a`, chỉ khác MÀU — ngoài chỗ con trỏ, từng ô cỡ một ký tự giống nhau
    không. Đủ MỌI điều kiện:
      • _hover_block(a, b): mảng đổi chứa con trỏ + đích có hình dạng một nút đổi màu;
      • trong lòng nút (bỏ dải mép d/4 — khử răng cưa, vệt JPEG — và hình tròn _pointer_r + HOVER_SLACK·d quanh `p`), ở CẢ hai ảnh: nền
        phẳng (≤ HOVER_FILL), nét chữ thấy được ≥ HOVER_GLYPH·d²;
      • bản đồ độ đậm nét chữ (_ink) của hai ảnh lệch nhau > HOVER_DIFF ở ≤ HOVER_LOCAL·d² điểm ảnh trong MỌI ô cạnh HOVER_WIN·d (_worst_cell).
    Phần nằm DƯỚI hình tròn quanh con trỏ KHÔNG được so (không thấy được) — bên gọi phải có bằng chứng khác cho phần đó (hover_park: ảnh lúc
    con trỏ đã rời hẳn nút). Viền con trỏ lọt ra ngoài hình tròn (máy có viền mà chưa bật use_ring) chỉ thêm «nét lạ» vào MỘT ảnh → trượt,
    không bao giờ đạt sai. Trả (True, lời ghi số đo) hoặc (False, lý do)."""
    blk, how = _hover_block(a, b, p, at, d, pmax)
    if blk is None:
        return False, how
    comp, (x0, y0, w, h) = blk
    H, W = a.shape[:2]
    r = _pointer_r(d, pmax) + max(2.0, HOVER_SLACK * d)
    disc = np.zeros((H, W), np.uint8)
    cv2.circle(disc, (int(p[0]), int(p[1])), int(math.ceil(r)), 1, -1)
    e = max(2, int(round(d / 4.0)))
    inner = (cv2.erode(comp, np.ones((2 * e + 1, 2 * e + 1), np.uint8)) > 0) & (disc == 0)
    if not inner.any():
        return False, "không còn chỗ nào của nút ngoài con trỏ"
    ia, na, fa = _ink(a, inner)
    ib, nb, fb = _ink(b, inner)
    if max(fa, fb) > HOVER_FILL:
        return False, "nền nút không phẳng (lệch chuẩn %.1f / %.1f)" % (fa, fb)
    least = HOVER_GLYPH * d * d
    if na < least or nb < least:
        return False, "nét chữ thấy được ngoài chỗ con trỏ quá ít (%d / %d điểm, cần ≥ %d)" % (na, nb, least)
    worst, at_cell = _worst_cell(inner & (np.abs(ia - ib) > HOVER_DIFF), d)
    if worst > HOVER_LOCAL * d * d:
        return False, "đường nét trên nút đã khác: ô quanh %s lệch %d điểm ảnh (chịu ≤ %.0f)" % (at_cell, worst, HOVER_LOCAL * d * d)
    return True, "%s, nền lệch chuẩn %.1f / %.1f, nét chữ %d / %d điểm, ô lệch nhiều nhất %d điểm ảnh" % (how, fa, fb, na, nb, worst)


def _hover_still(a, b, box, d):
    """Vùng nút `box` (x0, y0, w, h) có Y HỆT nhau ở hai ảnh không (không ô cạnh HOVER_WIN·d nào có quá HOVER_LOCAL·d² điểm ảnh
    khác — Eyes._changed, lệch > 14 ở một kênh màu). Dùng cho ảnh lúc con trỏ đã rời hẳn nút: nút phải trở lại ĐÚNG như lúc tìm thấy (ảnh
    nền) — bằng chứng duy nhất rằng việc đổi màu là DO con trỏ (nút khác màu mà cùng chữ thì trượt ở đây).
    CHỈ khung nút, không nới lề: thứ nằm NGOÀI nút không nói gì về nút. Đo thật 2026-12-24 (đơn thử, nút đỏ trang KONAMI 932×92): ~5 giây sau ảnh
    nền trang cho hiện nút trò chuyện cạnh nút đỏ — so nới lề D: ô xấu nhất 226 điểm ảnh → không bấm dù nút y hệt; so đúng khung nút (và cả khi nới
    10 px): 0. Trả (True|False, lời ghi)."""
    if a is None or b is None or a.shape != b.shape:
        return False, "khác cỡ ảnh"
    H, W = a.shape[:2]
    x0, y0, w, h = box
    sl = (slice(max(0, y0), min(H, y0 + h)), slice(max(0, x0), min(W, x0 + w)))
    raw, _ = Eyes._changed(a[sl], b[sl])
    worst, at_cell = _worst_cell(raw > 0, d)
    if worst > HOVER_LOCAL * d * d:
        return False, "ô quanh %s khác ảnh nền %d điểm ảnh" % ((at_cell[0] + sl[1].start, at_cell[1] + sl[0].start), worst)
    return True, "y hệt ảnh nền (ô lệch nhiều nhất %d điểm ảnh)" % worst


class Frame:
    """Hướng của ẢNH CHỤP so với HỆ TRỤC CỦA CHUỘT.

    Chuột Bluetooth luôn chạy theo hệ trục DỌC của máy: lệnh «về góc» ghim con trỏ ở góc trên-trái của máy cầm dọc, +x là sang phải,
    +y là xuống. Khi một app xoay NGANG (game), ảnh chụp màn hình xoay theo giao diện nhưng con trỏ thì KHÔNG — đo thật trên iPhone 8 đang
    mở eFootball: «về góc» đưa con trỏ lên góc trên-PHẢI của ảnh ngang, di +x làm con trỏ đi XUỐNG trên ảnh, di +y làm nó đi sang TRÁI.
    Mọi phép đo con trỏ vì vậy làm trong hệ trục của chuột: ảnh chụp được quay về hệ đó (`dev`), điểm cần bấm được đổi sang (`pt`),
    quãng kéo được đổi sang (`vec`); ảnh đưa cho hàm kiểm của bên gọi thì quay trả lại như ảnh chụp (`raw`).

    rot = 0      ảnh chụp cùng chiều với hệ trục của chuột (máy dọc);
    rot = "ccw"  quay ảnh 90° NGƯỢC chiều kim đồng hồ thì về hệ trục của chuột (góc «về» nằm ở trên-phải của ảnh ngang);
    rot = "cw"   quay ảnh 90° THEO chiều kim đồng hồ (góc «về» nằm ở dưới-trái của ảnh ngang)."""

    def __init__(self, rot=0, w: int = 0, h: int = 0):
        self.rot, self.w, self.h = rot, int(w), int(h)       # w, h = cỡ ẢNH CHỤP

    def dev(self, img):
        if self.rot == "ccw":
            return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        if self.rot == "cw":
            return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        return img

    def raw(self, img):
        if self.rot == "ccw":
            return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
        if self.rot == "cw":
            return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return img

    def pt(self, x, y):
        """Điểm (x, y) trên ảnh chụp → điểm trong hệ trục của chuột."""
        if self.rot == "ccw":
            return int(y), int(self.w - 1 - x)
        if self.rot == "cw":
            return int(self.h - 1 - y), int(x)
        return int(x), int(y)

    def vec(self, dx, dy):
        """Quãng (dx, dy) trên ảnh chụp → quãng di của chuột."""
        if self.rot == "ccw":
            return dy, -dx
        if self.rot == "cw":
            return -dy, dx
        return dx, dy


class Nav:
    _fr = Frame()         # hướng ảnh chụp ↔ hệ trục chuột của lần đưa con trỏ gần nhất (vuốt / lật trang dùng để đổi hướng kéo)

    # Tỉ lệ di RIÊNG cho nhịp xa (≥ hai nhịp ≤CAP liền nhau) và nhịp gần (một nhịp 40…CAP đơn vị): đo thật 29-12 trên một máy, nhịp xa 1,02–1,09
    # px/đơn vị, nhịp lẻ 84 đơn vị 0,91 — cùng một lệnh thì lần nào cũng đáp đúng một chỗ (5/5 lần lệch 0 px), nên tách ra là đi trúng luôn.
    # {"far" | "near": (tỉ lệ, số lần LIỀN đo khớp nhau)}. Chỉ học và chỉ dùng NGOÀI giai đoạn mua. Đủ TUNE_MIN lần khớp mới dùng (_tuned).
    tune = None
    TUNE_MIN = 2
    TUNE_TOL = 0.12       # hai lần đo lệch nhau quá chừng này → đếm lại từ đầu (máy vừa đổi tốc độ con trỏ, lệnh bị rớt…)
    _tunes = {}           # udid -> tune (như _learned)

    def _learn_tune(self, move, seen):
        """Ghi tỉ lệ `seen` (px / đơn vị) của lệnh `move` vừa được xác nhận."""
        big, kind = max(abs(move[0]), abs(move[1])), None
        if big > 1.5 * self.CAP:
            kind = "far"
        elif 40 <= big <= self.CAP:
            kind = "near"
        if kind is None or not (self.GAIN_RANGE[0] <= seen <= self.GAIN_RANGE[1]):
            return
        t = dict(self.tune or {})
        g, n = t.get(kind, (seen, 0))
        t[kind] = (0.6 * g + 0.4 * seen, n + 1) if n and abs(seen - g) <= self.TUNE_TOL * g else (seen, 1)
        self.tune = t

    def _tuned(self):
        """(tỉ lệ nhịp xa, tỉ lệ nhịp gần) khi cả hai đã chắc, không thì None."""
        t = self.tune or {}
        far, near = t.get("far"), t.get("near")
        if self.gain_sure is None or not far or not near or min(far[1], near[1]) < self.TUNE_MIN:
            return None
        return far[0], near[0]

    PACE_TOL = 0.25       # phép thử tại đích: quãng đi được phép lệch tỉ lệ đã nhớ của máy chừng này (đo thật: lặp lại đúng tới 0 px; giữa các hướng ≤ ~12%)

    PACE_NEW = 5

    def _paced(self, known, move, seen) -> bool:
        """Nhịp `move` đi `seen` px / đơn vị có ĐÚNG NHỊP của con trỏ máy này không. `known` = (xa, gần) đã chắc từ TRƯỚC lần bấm (vật lạ không dạy lại
        được giữa chừng), None = máy chưa học đủ → không xét. Lệch tỉ lệ cũ vẫn nhận khi tỉ lệ mới đã lặp lại PACE_NEW lần liền (người dùng vừa đổi tốc độ con trỏ)."""
        if known is None or max(abs(move[0]), abs(move[1])) < 40:
            return True
        k = 0 if max(abs(move[0]), abs(move[1])) > 1.5 * self.CAP else 1
        if abs(seen - known[k]) <= self.PACE_TOL * known[k]:
            return True
        g, n = (self.tune or {}).get(("far", "near")[k], (0, 0))
        return n >= self.PACE_NEW and abs(seen - g) <= self.TUNE_TOL * g

    _learned = {}         # udid -> (gain, gain_sure) đã học — phiên mới của CÙNG iPhone (phiên rảnh 25 s bị đóng, lượt chạy sau mở lại) dùng
                          # luôn thay vì học lại từ đầu (đo thật: lần bấm đầu của mỗi lượt chỉ đi được một nhịp 110 đơn vị rồi phải nhìn lại)

    def __init__(self, port: "str | None", udid: str):
        self.h = Hands(port, reset=False)
        self.e = Eyes(udid)
        if udid in Nav._learned:
            self.gain, self.gain_sure = Nav._learned[udid]
        self.tune = Nav._tunes.get(udid)
        self.h.wait_connected(15)

    # () → CẮT việc đang làm. Chỉ thao tác tay của người vận hành đặt (gui._ManualHold): đưa con trỏ lúc Bluetooth rớt / chụp màn chậm có thể mất cả chục phút (mỗi lệnh chờ
    # hết hạn ~26 giây, 34 lần nhìn), trong lúc đó «Dừng» phải chờ theo. Luồng chạy đơn không đặt (None) — cách đưa con trỏ khi mua không đổi.
    cancel = None

    def home(self, reps: int = 2):
        """Ghim con trỏ về góc trên-trái (0,0) — dùng lệnh 'home' nhanh của firmware."""
        for _ in range(reps):
            self.h.do("home")
            time.sleep(0.1)
        time.sleep(0.15)

    def move_from_home(self, ax: int, ay: int):
        """Về góc rồi di (ax,ay)."""
        self.home()
        self.h.move(ax, ay)
        time.sleep(0.2)

    def tap_move(self, ax: int, ay: int):
        """Về góc, di (ax,ay), click."""
        self.move_from_home(ax, ay)
        return self.h.click()

    # tham số calibrate (px = home + units*scale). Mặc định thô, nên chạy calibrate().
    sx = 1.09; sy = 1.0; hx = 15; hy = 15

    def _measure(self, ax, ay):
        """Về góc, di (ax,ay) BƯỚC NHỎ rồi chụp NGAY, trả vị trí con trỏ px."""
        self.home()
        self.h.move(ax, ay)
        img = self.e.screenshot()          # chụp ngay (con trỏ còn sáng)
        return self.e.find_pointer(img)

    def calibrate(self, verbose=True):
        """Đo 3 điểm -> tính scale & gốc. Lưu vào self.sx/sy/hx/hy."""
        pts = {}
        for name, (ax, ay) in {"A": (120, 120), "X": (650, 120), "Y": (120, 900)}.items():
            for _ in range(3):             # thử lại nếu chưa bắt được con trỏ
                p = self._measure(ax, ay)
                if p:
                    pts[name] = (p[0], p[1], ax, ay); break
            if verbose:
                print(f"  {name}: move({ax},{ay}) -> {pts.get(name)}")
        if len(pts) < 3:
            print("  calibrate: chưa bắt đủ con trỏ, thử lại."); return False
        ax1 = pts["A"]; px_x = pts["X"]; px_y = pts["Y"]
        self.sx = (px_x[0] - ax1[0]) / (px_x[2] - ax1[2])
        self.sy = (px_y[1] - ax1[1]) / (px_y[3] - ax1[3])
        self.hx = ax1[0] - ax1[2] * self.sx
        self.hy = ax1[1] - ax1[3] * self.sy
        if verbose:
            print(f"  => sx={self.sx:.3f} sy={self.sy:.3f} home=({self.hx:.0f},{self.hy:.0f})")
        return True

    def tap_px(self, px, py, click=True):
        """Open-loop: về góc rồi di tới pixel (px,py) theo calibrate, click."""
        ax = int((px - self.hx) / self.sx)
        ay = int((py - self.hy) / self.sy)
        self.home()
        self.h.move(ax, ay)
        time.sleep(0.15)
        if click:
            return self.h.click()
        return "OK moved"

    INV_SCALE = 1.05      # (cũ) đơn vị move trên mỗi pixel

    def locate_pointer(self, nudge=(6, 0)):
        """Nhích nhẹ cho con trỏ sáng rồi chụp tìm vị trí. Trả (x,y) px hoặc None."""
        self.h.move(*nudge)
        img = self.e.screenshot()
        p = self.e.find_pointer(img)
        return (p[0], p[1]) if p else None

    def _detect(self):
        """Chụp + tìm con trỏ, loại nhận diện sát mép (hay nhầm). Trả (x,y) hoặc None."""
        img = self.e.screenshot()
        H, W = img.shape[:2]
        p = self.e.find_pointer(img)
        if p is None:
            return None
        x, y = p[0], p[1]
        if x > W - 10 or y > H - 10 or x < 2 or y < 2:   # sát mép -> nghi ngờ
            return None
        return (x, y)

    CAP = 110      # giới hạn đơn vị mỗi lần di -> giữ tốc độ thấp, tránh gia tốc iOS

    NUDGE = 60            # quãng di THỬ (đơn vị move) khi chưa biết vệt nào là con trỏ. Lớn hơn 1,5 lần cỡ con trỏ
                          # để vị trí cũ và mới của con trỏ tách hẳn nhau trên ảnh.
    TRACK_SETTLE = 0.15   # nghỉ sau nhịp di cuối rồi mới chụp: để iOS vẽ xong con trỏ ở chỗ mới (ảnh chụp giờ gần như tức thì)
    HOVER_SETTLE = 0.4    # hover_park: nghỉ sau khi đưa con trỏ ra khỏi / quay lại nút rồi mới chụp — để nút đổi màu XONG (hiệu ứng :hover của trang
                          # web có thể chuyển màu dần; ảnh chụp giữa chừng thì phép so trượt → không bấm, không bao giờ bấm sai). Chưa đo trên máy thật.
    PRE_SETTLE = 0.25     # nghỉ trước khi chụp ảnh nền
    STALE_REF = 0.08      # ảnh mới khác ảnh nền quá 8% diện tích = màn hình đã ĐỔI (không phải chỉ có con trỏ / một nút sáng lên)
    REANCHOR_MAX = 3      # số lần tối đa chụp ảnh nền trong một lần bấm
    REFRESH_MAX = 16      # số lần tối đa LÀM MỚI ảnh nền tại chỗ (không ghim góc) trong một lần bấm — xem refresh trong _tap_at
    SAME = 6              # hai vệt lệch nhau ≤ 6px ở hai ảnh liên tiếp = cùng một thứ ĐỨNG YÊN
    gain = None           # con trỏ đi được bao nhiêu pixel cho mỗi đơn vị lệnh di. None = chưa đo trên máy này;
                          # tap_at tự HỌC ở nhịp xác nhận đầu tiên rồi dùng cho các lần sau. Mỗi máy / mỗi mức
                          # «tốc độ con trỏ» trong Cài đặt của iPhone một khác — đo thật trên hai iPhone 8:
                          # máy A 0,88–0,93 (một nhịp lẻ) … 1,00 (nhiều nhịp liền); máy B 0,94–1,17 … 1,27.
    gain_sure = None      # tỉ lệ ĐÃ CHẮC (hai lần đo liên tiếp khớp nhau trong 25%): chỉ tỉ lệ này mới được dùng để SIẾT phép kiểm
                          # «đi đúng quãng» (_match). Tỉ lệ mới đo một lần chỉ dùng để tính nhịp di — vì một vật lạ cũng có thể
                          # «dạy» tỉ lệ sai từ chuyển động của chính nó (verify vòng 8: học 0,4 từ vật sắp đỗ rồi để nó lọt qua).
    GAIN_RANGE = (0.5, 2.5)  # iPhone thật nằm trong khoảng này (đo: 0,9–1,4); số đo ngoài khoảng bị bỏ, không học
    FORGET = 2            # tỉ lệ đã học mà bấy nhiêu nhịp LIỀN không ghép được con trỏ → coi là sai, quên đi, học lại
    rng = random.Random()  # chọn hướng nhích thử (test gán Random(seed) để lặp lại được)
    STILL = 4             # lần nhìn «không ra lệnh» sau nhịp «nhích đi»: con trỏ thật đứng yên TUYỆT ĐỐI (đo thật 0 px trên 2 iPhone 8; cho ≤ 4px
                          # để chừa sai số đo / máy lướt chậm hơn); vật tự chuyển động thì không. Độ rộng này được ghim bằng test (jitter ±1 qua, ±4 trượt).

    @staticmethod
    def _went(a, b, move, gain=None) -> bool:
        """`b` có phải là «`a` sau khi đi theo lệnh di `move`» không: phải đi ĐÚNG HƯỚNG (lệch không quá ~25°) và
        quãng đi hợp lý so với quãng ra lệnh. Không so với một điểm đến cứng, vì tỉ lệ pixel/đơn vị tuỳ máy:
          • chưa biết tỉ lệ của máy (`gain=None`) → nhận dải rộng 0,45–2,6 lần;
          • đã đo được (`gain`) → chỉ nhận 0,6–1,6 lần quãng DỰ KIẾN (= gain × quãng ra lệnh)."""
        L = math.hypot(move[0], move[1])
        vx, vy = b[0] - a[0], b[1] - a[1]
        d = math.hypot(vx, vy)
        if L < 8 or d <= 6:
            return False
        lo, hi = (0.45 * L, 2.6 * L) if gain is None else (0.6 * gain * L, 1.6 * gain * L)
        if not (lo - 12 <= d <= hi + 12):
            return False
        return (vx * move[0] + vy * move[1]) / (d * L) >= 0.9

    NEAR_STATIC = 30      # vệt cách một vật ĐÃ BIẾT là cựa quậy tại chỗ (statics) chừng này = coi là chính vật đó (cỡ một icon)

    def _fresh(self, now, before, statics=()):
        """Các vệt MỚI của ảnh `now` (chỗ đó ở ảnh trước còn trống). Có từ hai vệt mới mà gạt các vệt nằm ở chỗ một vật ĐÃ BIẾT
        là nhấp nháy tại chỗ (`statics` — trong _tap_at là danh sách `jitter`: vệt cứ hiện lại ở cùng một chỗ, xa con trỏ) thì còn
        ĐÚNG MỘT → chỉ lấy vệt đó. Đo thật (máy 01, hộp «Sign Players» của eFootball): mũi tên cam cạnh «Step 2» nhích qua nhích lại liên tục, cứ ảnh này có ảnh kia không — mỗi
        lần nó hiện ra là thêm một «vệt mới» bên cạnh con trỏ, và vì phải có đúng một vệt mới nên con trỏ không bao giờ được xác
        nhận ở đúng các nhịp đó (phép thử «đi – về» tại nút OK hỏng ba lần liền, hết 34 lần nhìn → không bấm).
        Chỉ gạt khi nhờ đó còn đúng một vệt: con trỏ đi ngang qua đúng chỗ vật đó (không còn vệt nào khác) vẫn ghép được như cũ.
        Trả (các vệt mới dùng được, các vệt đã gạt)."""
        fresh = [c for c in now if not any(_dist(c, q) <= self.SAME for q in before)]
        if len(fresh) > 1 and statics:
            moving = [c for c in fresh if not any(_dist(c, q) <= self.NEAR_STATIC for q in statics)]
            if len(moving) == 1:
                return moving, [c for c in fresh if c not in moving]
        return fresh, []

    GUARD = 76            # vệt đã gạt (vật nhấp nháy) nằm trong chừng này quanh đường con trỏ đi → KHÔNG gạt (= 2 × cỡ con trỏ 38px)

    def _match(self, sources, now, before, move, statics=(), guard=None):
        """Trong ảnh mới, vệt nào là CON TRỎ? Chỉ nhận bằng chứng CHUYỂN ĐỘNG — con trỏ là thứ duy nhất trên màn
        hình đi theo lệnh di chuột. Vệt `b` (trong `now`) là con trỏ khi có vị trí cũ `a` (trong `sources`) mà:
          • b nằm ở chỗ «a đi theo quãng vừa ra lệnh di» — đúng hướng, quãng đường hợp lý (xem _went);
          • chỗ của b ở ảnh TRƯỚC còn trống — b vừa mới tới đó, không phải thứ đứng sẵn;
          • chỗ của a ở ảnh MỚI đã trống — thứ ở a đã rời đi; thứ đứng yên thì vẫn còn nguyên đó;
          • b là vệt mới DUY NHẤT trên cả màn hình. Có thêm một vệt mới nào khác (dù ở xa) thì chưa biết cái nào
            mới là con trỏ: lệnh di có thể bị rớt làm con trỏ dừng ở chỗ không ngờ, đúng lúc một icon hiện ra
            ngay chỗ «đáng lẽ» nó phải tới. Ngoại lệ duy nhất: vệt khác nằm ở chỗ một vật ĐÃ BIẾT là cựa quậy tại chỗ
            (`statics`, xem _fresh) VÀ ở xa (> `guard`, mặc định GUARD) cả ĐOẠN ĐƯỜNG từ chỗ cũ tới chỗ mới của con trỏ. Vệt bị
            gạt mà nằm gần đó thì rất có thể CHÍNH nó là con trỏ (lệnh di bị rớt một phần → con trỏ thật dừng ở đâu đó TRÊN đường đi,
            sát vật nhấp nháy) còn vệt «còn lại» là một vật khác — gạt nó đi là bấm nhầm (verify: bấm lệch 60px, rồi 99px khi chỉ
            xét hai đầu đoạn đường mà lệnh di dài bị rớt giữa chừng).
        `before` = mọi vệt cỡ con trỏ của ảnh trước. Trả cặp (a, b) khi có ĐÚNG MỘT cách ghép; không có, hoặc chưa
        phân định được → None.

        Vì sao phải chặt như vậy: icon tải muộn, số đếm, huy hiệu, nút tròn… đều «giống con trỏ» trên một ảnh tĩnh.
        Nhận nhầm một thứ như thế nằm đúng đích = bấm trong khi con trỏ thật đang ở chỗ khác."""
        fresh, dropped = self._fresh(now, before, statics)
        if len(fresh) != 1:
            return None                                     # không có vệt mới, hoặc có từ hai vệt mới → chưa phân định
        b = fresh[0]
        came_from = [a for a in sources
                     if not any(_dist(c, a) <= self.SAME for c in now)                       # chỗ cũ đã trống
                     and self._went(a, b, move, self.gain_sure)]                             # và b là «a đi theo lệnh di»
        if len(came_from) != 1:
            return None
        g = self.GUARD if guard is None else guard
        if any(_seg_dist(c, came_from[0], b) <= g for c in dropped):
            return None                                     # vệt bị gạt ở sát đường con trỏ đi → có thể chính nó là con trỏ
        return came_from[0], b

    FRAME_LOOKS = 3       # máy ngang: số lần nhìn (không di thêm) để thấy con trỏ rời góc trước khi phải ghim góc lại
    TAIL_LOOKS = 2        # số lần nhìn thêm (không ra lệnh) khi con trỏ còn đang lướt nốt đoạn cuối lúc chờ nó «đứng yên» — xem tail trong _tap_at
    CLEAR_GAP = 1.8       # hai chỗ con trỏ đứng cách nhau từ chừng này × D thì ảnh này lấy được phần bị con trỏ che ở ảnh kia (xem _unpoint)
    VIA = 2.6             # chỗ ghé cách đích chừng này × D (~100 px): đủ xa để chỗ con trỏ đứng không chạm chữ quanh đích, đủ gần để vào bằng một nhịp
    FAR_HOPS = 8          # số nhịp di tối đa giữa hai lần nhìn khi con trỏ còn xa đích (mỗi lần nhìn ~0,4 s; đo thật: 4 nhịp → luôn phải nhìn
                          # thêm một lần giữa đường với đích ở nửa kia màn hình ngang)
    RELOOK = 2            # số lần tối đa «chỉ nhìn lại» (không ra lệnh mới) khi con trỏ chưa hiện rõ sau một nhịp di

    def _gliding(self, sources, now, before, move, statics=()) -> bool:
        """Con trỏ có vẻ đang LƯỚT DỞ tới chỗ cuối: có đúng một vệt mới, chỗ cũ của nó đã trống, nó đi ĐÚNG HƯỚNG lệnh di
        nhưng mới được một đoạn NGẮN hơn dự kiến. iOS làm con trỏ lướt mượt ~0,4 s sau lệnh di — ảnh chụp trúng lúc đó
        thấy con trỏ ở giữa đường (hoặc mờ, không thấy). Khi đó phải CHỜ và nhìn lại, KHÔNG ra lệnh di thử mới: lệnh thừa
        kéo con trỏ ra khỏi chỗ nó vừa tới rồi lại lướt dở lần nữa (vòng lặp đo thật: bấm chậm 10–25 s hoặc hỏng)."""
        fresh = self._fresh(now, before, statics)[0]
        if len(fresh) != 1:
            return False
        b, L = fresh[0], math.hypot(move[0], move[1])
        g = self.gain or 1.0
        for a in sources:
            if any(_dist(c, a) <= self.SAME for c in now):
                continue
            vx, vy = b[0] - a[0], b[1] - a[1]
            d = math.hypot(vx, vy)
            if L >= 8 and d > 6 and d < 0.6 * g * L and (vx * move[0] + vy * move[1]) / (d * L) >= 0.9:
                return True
        return False

    def _frame(self, raw, verbose=False):
        """Hướng của ảnh chụp `raw` (chụp lúc con trỏ đang ghim ở góc) so với hệ trục của chuột. Gọi NGAY SAU khi đã ra lệnh rời góc
        (50, 50). Chụp thêm một ảnh rồi xem con trỏ vừa hiện ra ở gần góc nào — thử cả ba cách quay, phải có ĐÚNG MỘT cách cho thấy con
        trỏ nằm ở chỗ nó phải nằm (cách góc «về» chừng 50 đơn vị theo đường chéo).
          • Ảnh ngang: không phân định được → None (bên gọi không bấm).
          • Ảnh DỌC cũng phải xét: đo thật (iPhone 8 đặt nằm ngang, vừa thoát eFootball rồi mở Cài đặt — app chỉ có giao diện dọc) «về góc»
            đưa con trỏ lên góc trên-PHẢI của ảnh dọc, tức hệ trục chuột vẫn xoay 90° → coi ảnh dọc là «cùng chiều» thì mọi lệnh di đi lệch
            90°, con trỏ chạy lên mép trên rồi kẹt (nút «Con trỏ» / «Setup» mở Cài đặt xong hết 34 lần nhìn mà không bấm được gì). Ảnh dọc
            ra hướng xoay phải thấy HAI lần nhìn liền khớp nhau; không phân định được → cùng chiều như trước (máy dọc bình thường thấy
            con trỏ ở góc trên-trái ngay lần nhìn đầu nên không chậm thêm, không bỏ bấm)."""
        H, W = raw.shape[:2]
        self._frame_shot = None
        portrait = H >= W
        hits, seen = [], None
        # ảnh dọc: máy chuột nhanh (tới GAIN_RANGE[1] px/đơn vị) thì 50 đơn vị đi xa tới ~125px — nhận xa hơn kẻo phải nhìn lại vô ích
        far = int(50 * self.GAIN_RANGE[1]) + 20 if portrait else 120
        for look in range(self.FRAME_LOOKS + (1 if portrait else 0)):
            # Lần đầu ở một màn mới (đo thật, eFootball ngang: 2/2 lượt ở bước 4) con trỏ hiện ra CHẬM hơn TRACK_SETTLE → chưa thấy nó rời góc.
            # Chỉ NHÌN LẠI (con trỏ không được di thêm nên phép thử vẫn y nguyên) thay vì ghim góc lại từ đầu (mất ~2,5 s).
            time.sleep(self.TRACK_SETTLE if look == 0 else 0.25)
            try:
                raw2 = self.e.screenshot()
            except Exception:
                raw2 = None
            if raw2 is None or raw2.shape != raw.shape:
                if portrait:
                    return Frame(0, W, H)        # ảnh dọc: không xem được thì cùng chiều như trước
                if verbose: print("  (máy đang xoay ngang nhưng không chụp được ảnh để xem con trỏ nằm góc nào)")
                return None
            for rot in ("ccw", "cw", 0):
                fr = Frame(rot, W, H)
                a, b = fr.dev(raw), fr.dev(raw2)
                D = self.e.pointer_size(a)
                pts = [c[:2] for c in self.e.pointer_blobs(a, b, [(0, 0, int(D * 0.7), int(D * 0.7))])]
                for x, y in pts or self._rings(b):          # (nền sau góc đang chuyển động: con trỏ có viền vẫn nhận được trên chính ảnh đó)
                    if 20 <= x <= far and 20 <= y <= far and abs(x - y) <= 30:      # ~50 đơn vị theo đường chéo, tính từ góc «về»
                        hits.append(fr)
                        break
            if portrait and len(hits) == 1 and hits[0].rot:
                # Ảnh dọc mà ra hướng XOAY: chỉ tin khi lần nhìn sau (con trỏ không được di thêm) ra đúng hướng đó — một chấm nhấp nháy
                # gần góc khác lúc con trỏ thật chưa hiện không được làm cả lần bấm đi lệch 90°.
                if seen is not None and seen.rot == hits[0].rot:
                    break
                seen, hits = hits[0], []
                continue
            if hits:
                break
            seen = None
        if len(hits) == 1:
            self._frame_shot = raw2          # ảnh này đã thấy con trỏ rời góc → _tap_at dùng luôn làm lần nhìn đầu (khỏi chụp lại)
        if portrait:
            fr = hits[0] if len(hits) == 1 else Frame(0, W, H)
            if verbose and fr.rot: print("  (ảnh dọc nhưng hệ trục chuột xoay: ảnh quay %s)" % {"ccw": "90° ngược chiều kim đồng hồ", "cw": "90° theo chiều kim đồng hồ"}[fr.rot])
            return fr
        if len(hits) != 1:
            if verbose: print("  (máy đang xoay ngang: %s → KHÔNG bấm)" % ("không thấy con trỏ rời góc nào" if not hits else "con trỏ có vẻ ở nhiều góc cùng lúc"))
            return None
        if verbose: print("  (máy đang xoay ngang: hệ trục chuột = ảnh quay %s)" % {"ccw": "90° ngược chiều kim đồng hồ", "cw": "90° theo chiều kim đồng hồ", 0: "0°"}[hits[0].rot])
        return hits[0]

    def _rings(self, img) -> list:
        """Con trỏ có viền màu thấy trực tiếp trên ảnh (Eyes.ring_points) — chỉ NGOÀI giai đoạn mua, chỉ máy đã bật viền; không thì []."""
        if getattr(self, "buying", False) or getattr(self.e, "careful", False) or getattr(self.e, "RING_HUE", None) is None:
            return []
        see = getattr(self.e, "ring_points", None)
        return see(img) if see is not None else []

    def tap_at(self, px: int, py: int, tol: int = 12, iters: int = 34, click=True, verbose=False, verify=None, confirm=True):
        """Xem _tap_at. Trong lúc đưa con trỏ, cách quay ảnh THẲNG của máy được giữ nguyên (Eyes.steady)."""
        # Ảnh NỀN đầu tiên được chụp NGOÀI steady (được xét lại cách quay nếu tới hạn): bước bấm theo toạ độ không có lần nhìn nào trước đó,
        # cách quay nhớ từ màn hình trước có thể đã cũ. Từ sau ảnh đó mới giữ nguyên (xem anchor).
        self.miss, self.trace, self._seen = None, [], {}
        with contextlib.ExitStack() as hold:
            self._hold = hold
            try:
                ok = self._tap_at(px, py, tol, iters, click, verbose, verify, confirm)
            finally:
                self._hold = None
                udid = getattr(self.e, "udid", None)
                if isinstance(udid, str) and udid:
                    Nav._learned[udid] = (self.gain, self.gain_sure)
                    Nav._tunes[udid] = self.tune
        if not ok:
            self.miss = self.miss or "không rõ lý do"
            self._keep_miss(px, py)
        return ok

    MISS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "debug", "tap")   # app/data/ không vào git
    MISS_KEEP = 20

    MISS_NAME = re.compile(r"^\d{8}-\d{6}-\d{3}-")      # tên thư mục của một lần lưu (chỉ dọn đúng loại này)

    def _keep_miss(self, px, py):
        """Lưu lần đưa con trỏ HỎNG (nhật ký từng nhịp + ảnh nền + ảnh chụp cuối, trong hệ trục chuột) vào MISS_DIR, giữ MISS_KEEP lần
        gần nhất — lỗi kiểu này thường lúc có lúc không, không có bằng chứng của chính lần hỏng thì không tìm được nguyên nhân.
        Ảnh chụp màn hình có thể có tên / ID người chơi: chỉ lưu trên máy này (app/data/), không vào git."""
        if os.environ.get("IPF_NO_MISS_DUMP"):
            return
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S") + "-%03d" % (int(time.time() * 1000) % 1000)
            d = os.path.join(self.MISS_DIR, "%s-%s" % (stamp, re.sub(r"[^0-9A-Za-z]", "", str(getattr(self.e, "udid", "") or ""))[:8] or "may"))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "trace.txt"), "w", encoding="utf-8") as f:
                f.write("đích (ảnh chụp) = (%d, %d)\nlý do: %s\n\n" % (px, py, self.miss))
                f.write("\n".join(self.trace) + "\n")
            for name, img in (getattr(self, "_seen", None) or {}).items():
                if img is not None and hasattr(img, "shape"):
                    good, buf = cv2.imencode(".png", img)          # imwrite trên Windows không ghi được vào đường dẫn có dấu
                    if good:
                        with open(os.path.join(d, name + ".png"), "wb") as f:
                            f.write(buf.tobytes())
        except Exception:
            pass                        # chỉ là ghi chẩn đoán: không bao giờ làm hỏng lần bấm
        try:
            # Chỉ dọn thư mục do chính hàm này tạo (đúng mẫu tên); file lạ (.DS_Store, Thumbs.db…) không làm việc dọn dừng lại.
            old = sorted(n for n in os.listdir(self.MISS_DIR)
                         if self.MISS_NAME.match(n) and os.path.isdir(os.path.join(self.MISS_DIR, n)))
            for n in old[:-self.MISS_KEEP] if self.MISS_KEEP > 0 else old:
                shutil.rmtree(os.path.join(self.MISS_DIR, n), ignore_errors=True)
        except Exception:
            pass

    def _tap_at(self, px: int, py: int, tol: int = 12, iters: int = 34,
                click=True, verbose=False, verify=None, confirm=True):
        """Đưa con trỏ tới pixel (px,py) rồi click. Trả True nếu con trỏ ĐÃ tới nơi.
        KHÔNG tới được thì KHÔNG click (bấm bừa vào chỗ khác còn tệ hơn là không bấm).

        Vòng kín: ghim góc → chụp ảnh NỀN → nhích ra → lặp (chụp, tìm con trỏ, di ≤CAP về đích) tới khi sát đích.
        «Tới nơi» = con trỏ được ĐO trong ±tol quanh đích VÀ được xác nhận bằng chuyển động: vệt được coi là con trỏ
        khi nó dời đi đúng theo lệnh di (xem _match), rồi qua phép thử «đi – đứng yên – về» tại đích (nhích ra chỗ trống,
        đứng yên tuyệt đối, quay lại bằng một nhịp ngắn). Không có nhánh suy đoán nào: không đo được, không phân định
        được → không bấm.

        Ảnh nền được chụp lại (tối đa REANCHOR_MAX lần) khi màn hình đổi nhiều, hoặc khi xuất hiện một vệt ĐỨNG YÊN
        qua một lệnh di — tức một thứ mới thêm vào màn hình sau khi chụp nền (icon tải muộn…): đưa nó vào nền thì
        nó hết gây nhiễu, và con trỏ đi lên trên nó vẫn đo được.

        `verify(ảnh) -> bool`: gọi ngay trước khi báo «tới nơi», trên ảnh chụp gần nhất mà con
        trỏ chưa che đích. Trả False = thứ cần bấm không còn ở đó (màn hình đã đổi trong lúc đưa con
        trỏ tới) → không bấm, trả False. Ngoại lệ DUY NHẤT (ngoài giai đoạn MUA): quanh đích là cả một nút đổi màu dưới con trỏ (hiệu ứng
        rê chuột) → hover_park đưa con trỏ ra khỏi nút, gọi `verify` lần HAI trên ảnh hiện tại lúc nút đã về màu thường, quay lại rồi chứng
        minh nút chỉ đổi màu — xem hover_park; không đủ bằng chứng thì vẫn không bấm.

        `confirm=False` (CHỈ cho điểm bắt đầu của cú vuốt, ngoài bước MUA — xem swipe): bỏ phép thử «đi – về» tại đích; con trỏ vẫn phải được
        xác nhận bằng chuyển động như mọi nhịp. Cú vuốt chỉ cần bắt đầu ĐÚNG VÙNG (kéo cả trăm pixel thì iOS không coi là bấm), còn phép thử
        tốn ~1,5–2 giây mỗi lần (đo thật 2026-12-09, máy phụ).

        (px, py) và ảnh đưa cho `verify` là toạ độ / ảnh CỦA ẢNH CHỤP như bên gọi thấy. Bên trong, mọi thứ làm trong HỆ TRỤC CỦA CHUỘT
        (xem Frame): máy đang xoay ngang thì ảnh được quay về hệ đó trước khi đo."""
        tol = max(int(tol), 12)            # nhịp di nhỏ hơn 10 đơn vị không dùng làm bằng chứng chuyển động được
        fr = None                          # hướng ảnh chụp ↔ hệ trục chuột, xác định ở lần ghim góc đầu tiên
        t0 = time.time()
        trace = self.trace = []            # nhật ký lần bấm này (xem tap_at: lần hỏng được lưu lại kèm ảnh)
        shots = self._seen = {}            # ảnh nền + ảnh chụp gần nhất (trong hệ trục chuột), để lưu khi hỏng

        def note(msg):
            trace.append("%5.1fs %s" % (time.time() - t0, msg.strip()))
            if verbose:
                print(msg)

        def miss(reason):
            """Không bấm: ghi lý do (bên gọi đưa vào thông báo lỗi) rồi trả False."""
            self.miss = reason
            note("-> KHÔNG click: " + reason)
            return False

        def grab():
            """Chụp màn hình, trả ảnh đã quay về hệ trục của chuột."""
            img = fr.dev(self.e.screenshot())
            shots["img"] = img
            return img

        careful = bool(getattr(self, "buying", False) or getattr(self.e, "careful", False))      # giai đoạn MUA: mọi thứ «nhanh» dưới đây tắt hết

        first = [None]                     # ảnh _frame vừa chụp (con trỏ đã rời góc) — dùng làm lần nhìn ngay sau đó, khỏi chụp lại

        def anchor():
            """Ghim con trỏ về góc trên-trái (của hệ trục chuột), chụp ảnh NỀN (con trỏ không che gì), rồi nhích ra cho con trỏ hiện."""
            nonlocal fr
            first[0] = None
            parked = getattr(self.h, "at_corner", None)
            if not careful and parked is not None and parked():
                # Bước trước đã cất con trỏ về góc và nó nằm yên ở đó rồi (stepexec.park trước khi đọc màn hình): ghim lại MỘT lần cho chắc, không
                # chờ nó lướt về / hiệu ứng rê chuột tắt như khi nó vừa ở giữa màn hình (bớt ~0,5 giây mỗi cú bấm).
                self.home(1)
            else:
                self.home()
                time.sleep(self.PRE_SETTLE)
            try:
                shot = self.e.screenshot()
            except Exception as e:
                shot = None
                self.miss = "không chụp được ảnh nền (%s)" % (str(e)[:80] or type(e).__name__)
            hold, steady = getattr(self, "_hold", None), getattr(self.e, "steady", None)
            if hold is not None and steady is not None and fr is None:
                hold.enter_context(steady())          # từ đây tới hết lần bấm: giữ nguyên cách quay ảnh của máy
            self.h.move(50, 50)            # rời góc để con trỏ hiện (ở góc là nửa hình, khó thấy)
            if shot is None:
                return None
            seen_frame = fr is None            # lần ghim góc đầu: _frame vừa chụp một ảnh con trỏ đã rời góc
            if fr is None:
                fr = self._frame(shot, verbose)
                if fr is None:
                    # Lần này không thấy con trỏ rời góc (đo thật, eFootball trên Windows: 1 lần / ~40 lần bấm, lúc hộp thoại hệ thống
                    # vừa hiện) — ghim góc lại, chụp lại và xem thêm MỘT lần trước khi bỏ cuộc.
                    note("     (không thấy con trỏ rời góc → ghim góc lại, xem hướng màn hình thêm một lần)")
                    self.home()
                    time.sleep(self.PRE_SETTLE)
                    try:
                        shot = self.e.screenshot()
                    except Exception:
                        shot = None
                    self.h.move(50, 50)
                    fr = self._frame(shot, verbose) if shot is not None else None
                if fr is None:
                    self.miss = "không xác định được hướng màn hình (máy đang xoay ngang: không thấy con trỏ rời góc)"
                    return None
            elif shot.shape[:2] != (fr.h, fr.w):
                self.miss = "cỡ / chiều ảnh chụp đổi giữa chừng (màn hình đã khác)"
                return None
            shots["ref"] = fr.dev(shot)
            fs = getattr(self, "_frame_shot", None) if seen_frame else None
            self._frame_shot = None
            first[0] = fr.dev(fs) if fs is not None and fs.shape == shot.shape else None
            return shots["ref"]

        ref = anchor()
        anchors = 1
        if ref is None:
            return miss(self.miss or "không chụp được ảnh nền")
        self._fr = fr
        px, py = fr.pt(px, py)             # từ đây (px, py) là điểm đích TRONG HỆ TRỤC CỦA CHUỘT
        H, W = ref.shape[:2]
        if not (0 <= px < W and 0 <= py < H):
            return miss(OFFSCREEN)
        D = self.e.pointer_size(ref)
        corner = [(0, 0, int(D * 0.7), int(D * 0.7))]       # phần tư con trỏ ghim ở góc trong ảnh nền
        clear = ref if _dist((px, py), (0, 0)) > 1.5 * D else None    # ảnh đích chưa bị con trỏ che
        # sources: các vị trí Ở ẢNH TRƯỚC có thể là con trỏ (None = chưa có ảnh nào để so);  before: mọi vệt của ảnh trước;
        # move: quãng đã ra lệnh di kể từ ảnh trước;  expect: chỗ con trỏ nhiều khả năng đang đứng;  streak: số nhịp xác nhận liền nhau
        sources, before, move, expect, streak, pos = None, [], (50, 50), (54, 54), 0, None
        misses = 0                         # số nhịp liền có đủ dữ kiện để ghép (có vị trí cũ, có vệt, có lệnh di) mà không ghép được
        relooks = 0                        # số lần liền đã «chỉ nhìn lại» (xem _gliding)
        statics = []                       # vệt ĐÃ BIẾT là đứng yên / cựa quậy tại chỗ, không phải con trỏ (icon đồng hồ có kim chạy…)
        lost = 0                           # số lần liền hoàn toàn không thấy vệt nào dù đã nhìn lại (mất dấu hẳn)
        trail = []                         # các chỗ con trỏ ĐÃ được xác nhận trong lần bấm này
        sight = []                         # (nhịp, chỗ) các vệt thấy ở xa con trỏ — để nhận ra vật nhấp nháy tại chỗ
        jitter = []                        # vật NHẤP NHÁY tại chỗ đã nhận ra (xem bên dưới) — RIÊNG danh sách này được gạt khi ghép con
                                           # trỏ (_match). Không dùng `statics`: vật «đứng yên qua một lệnh di» có thể chính là con trỏ khi
                                           # lệnh di bị rớt (verify: chỗ con trỏ đứng ngay ở đích lọt vào statics)

        def reanchor(fresh_screen=False):
            """Ghim lại góc + chụp lại ảnh nền, bỏ mọi hiểu biết cũ về vị trí con trỏ. False = không chụp được ảnh nền.
            `fresh_screen`: chụp lại vì màn hình đã đổi nhiều → quên luôn các vật nhấp nháy đã nhận ra."""
            nonlocal ref, clear, anchors, sources, before, move, expect, streak, pos, misses, away_ok, away_pending, relooks, lost, via, doubt
            anchors += 1
            via = None
            doubt = doubt or (away_pending and not careful)
            ref = anchor()
            if ref is None:
                return miss(self.miss or "không chụp lại được ảnh nền")
            clear = ref if _dist((px, py), (0, 0)) > 1.5 * D else None
            sources, before, move, expect, streak, pos = None, [], (50, 50), (54, 54), 0, None
            misses, away_ok, away_pending, relooks, lost = 0, False, False, 0, 0
            if fresh_screen:                   # màn hình đã ĐỔI hẳn: vật nhấp nháy của màn cũ không còn ý nghĩa
                del jitter[:], sight[:]
            return True
        away_pending = False               # vừa ra lệnh «nhích đi» TẠI ĐÍCH, đang chờ xem con trỏ có đi theo không
        away_ok = False                    # …và con trỏ đã đi theo (bước 1 của phép thử «đi – về»); bước 2 là nhịp quay lại đích
        away_vec = None                    # lệnh «nhích đi» của phép thử đó (nhịp quay lại = lệnh này đảo dấu)
        # CHẶNG GHÉ (chỉ ngoài giai đoạn mua, khi tỉ lệ di của máy đã chắc — _tuned): thay vì đi tới đích rồi mới «nhích đi – đứng yên – về», đi
        # một mạch từ góc tới một chỗ trống NGẪU NHIÊN cạnh đích (`via`), nhìn thêm một lần không ra lệnh ở đó, rồi vào đích bằng một nhịp ngắn.
        # Đủ cả ba phần của phép thử cũ — đi theo một lệnh không đoán trước được, đứng yên tuyệt đối, quay vào đích — chỉ bớt các nhịp dò dẫm quanh
        # đích trước đó. Bất cứ phần nào không khớp CHẶT (đúng một vệt trên màn hình, quãng lệch ≤ 20%, đáp gần `via`) → bỏ chặng ghé, làm phép
        # thử đầy đủ tại đích như cũ.
        via = None
        known = None if careful else self._tuned()
        gain0 = (self.gain, self.gain_sure)    # tỉ lệ của máy trước lần bấm này (để trả lại nếu lần học trong lần bấm này hoá ra do vật lạ)

        def plan(frm, limit, safe=False):
            """Các nhịp di (mỗi nhịp ≤CAP) để đi ~90% quãng từ `frm` tới đích, tối đa `limit` nhịp. Trả tổng (gx, gy).
            Quãng còn lại (pixel) được đổi ra đơn vị lệnh theo tỉ lệ đã học của máy này (self.gain)."""
            g = self.gain or 1.0
            ex, ey = (px - frm[0]) / g, (py - frm[1]) / g
            if safe:
                # Không tới được mép màn hình kể cả khi máy đi nhanh nhất có thể (GAIN_RANGE[1] px/đơn vị — tỉ lệ đã nhớ có thể đã sai):
                # con trỏ đâm vào mép thì quãng đi bị cụt, không ghép được, mất dấu (test_nav: tốn gấp đôi ảnh).
                m, top = 1.5 * D, self.GAIN_RANGE[1]
                rx = ((W - m - frm[0]) if ex > 0 else (frm[0] - m)) / top
                ry = ((H - m - frm[1]) if ey > 0 else (frm[1] - m)) / top
                ex = math.copysign(min(abs(ex), max(0.0, rx)), ex)
                ey = math.copysign(min(abs(ey), max(0.0, ry)), ey)
            hops = min(limit, -(-int(max(abs(ex), abs(ey)) * 0.9) // self.CAP))
            least = max(8, int(math.ceil(10.0 / g)))              # nhịp nhỏ nhất còn dùng làm bằng chứng chuyển động (≥ ~10px)
            gx = gy = 0
            for k in range(max(1, hops)):
                mx = max(-self.CAP, min(self.CAP, int((ex - gx) * 0.9)))
                my = max(-self.CAP, min(self.CAP, int((ey - gy) * 0.9)))
                if mx == 0 and my == 0:
                    break
                big = max(abs(mx), abs(my))
                if k == 0 and big < least:      # còn lệch rất ít: vẫn phải di đủ một nhịp «thấy được»
                    mx, my = int(round(mx * least / big)), int(round(my * least / big))
                self.h.move(mx, my); time.sleep(0.1)
                gx += mx; gy += my
            return gx, gy

        def leap(frm, to, tuned):
            """Đi MỘT MẠCH từ `frm` tới `to` (px) theo tỉ lệ đã chắc của máy (`tuned`, xem _tuned), chia nhịp ≤CAP. Không đáp sát mép: máy đi quá dự
            kiến 15% thì con trỏ vẫn còn nguyên trên màn hình. Trả tổng lệnh đã ra."""
            dx, dy = to[0] - frm[0], to[1] - frm[1]
            for d, a, size in ((dx, frm[0], W), (dy, frm[1], H)):
                room = (size - D - a) if d > 0 else (a - D)
                if abs(d) * 1.15 > room > 0:
                    k = room / (abs(d) * 1.15)
                    dx, dy = dx * k, dy * k
            far, near = tuned
            g = far if max(abs(dx), abs(dy)) / near > 1.5 * self.CAP else near
            ux, uy = int(round(dx / g)), int(round(dy / g))
            if max(abs(ux), abs(uy)) < 40:
                return plan(frm, 1)                    # còn rất gần: nhịp ngắn như thường (có sàn «nhịp nhỏ nhất còn làm bằng chứng»)
            big, gx, gy = max(abs(ux), abs(uy)), 0, 0
            for k in range(self.CAP, big + self.CAP, self.CAP):      # các nhịp ĐỦ CAP rồi mới tới phần lẻ — như cách đi lúc học tỉ lệ
                f = min(1.0, k / big)
                self.h.move(int(round(ux * f)) - gx, int(round(uy * f)) - gy); time.sleep(0.1)
                gx, gy = int(round(ux * f)), int(round(uy * f))
            return ux, uy

        def turned(a, b):
            """Hai hướng đi lệch nhau ≥ ~37° (một vật cứ bay thẳng về phía đích không khớp được cả hai)."""
            la, lb = math.hypot(*a), math.hypot(*b)
            return la > 0 and lb > 0 and (a[0] * b[0] + a[1] * b[1]) / (la * lb) <= 0.8

        def detour(frm):
            """Chọn chỗ ghé: cách đích VIA·D, trống, đủ xa mép, đi `frm` → chỗ đó → đích là một đường GÃY; ngẫu nhiên trong các chỗ trống nhất."""
            cands = []
            for k in range(16):
                a = 2 * math.pi * (k + self.rng.random()) / 16
                q = (px + self.VIA * D * math.cos(a), py + self.VIA * D * math.sin(a))
                score = busy(*q) if turned((q[0] - frm[0], q[1] - frm[1]), (px - q[0], py - q[1])) else None
                if score is not None:
                    cands.append((score, q))
            best = min((c[0] for c in cands), default=0)
            return self.rng.choice([q for score, q in cands if score <= best * 1.5 + 6]) if cands else None

        grad_cache = {}

        def busy(cx, cy):
            """Độ «bận» của ảnh nền quanh (cx,cy): trung bình độ lớn gradient trong cửa sổ ~1,6·D (chữ, icon, hình vẽ = cao;
            hình nền trống = thấp). Con trỏ đáp xuống chỗ bận (nhất là lên nhãn chữ dưới icon) rất khó tách ra khỏi nền.
            None = chỗ đáp quá sát mép màn hình (không dùng)."""
            if grad_cache.get("ref") is not ref:
                gray = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)
                grad_cache["g"] = cv2.magnitude(cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1))
                grad_cache["ref"] = ref
            r = int(0.8 * D)
            x0, y0, x1, y1 = int(cx) - r, int(cy) - r, int(cx) + r, int(cy) + r
            m = int(1.5 * D)                    # lề an toàn: con trỏ sát mép màn hình hay bị cắt / mờ (đo thật: các vết lỗi đi kèm chỗ đáp x ≈ 710–722)
            if cx < m or cy < m or cx > W - m or cy > H - m:
                return None
            if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
                return None
            return float(grad_cache["g"][y0:y1, x0:x1].mean())

        def nudge(frm, scale=1.0):
            """Một lệnh di THỬ (quãng ~NUDGE·1,4) đáp xuống CHỖ TRỐNG của ảnh nền: thử 8 hướng (4 chéo + 4 thẳng), bỏ hướng
            đẩy con trỏ ra mép / lên chỗ có chữ và icon (đo thật: nhích chéo từ icon «Sách» rơi đúng lên nhãn «Sách» → con
            trỏ biến mất khỏi ảnh, bấm hỏng hoặc chậm 10–25 s), rồi chọn NGẪU NHIÊN trong các hướng trống nhất — một vật tự
            chuyển động không đoán trước được hướng nên không thể giả vờ đi theo."""
            g = self.gain or 1.0
            n = int(self.NUDGE * scale)
            if not careful:
                # Phải ra đủ xa để ảnh lúc con trỏ đứng ở chỗ trống thấy TRỌN chỗ đích (CLEAR_GAP — bước kiểm cuối trên nền đã đổi dùng ảnh đó): máy đi
                # chậm (0,9 px/đơn vị) thì 60 đơn vị chéo chỉ được ~65 px → không dựng được ảnh đích, bỏ bấm oan.
                n = max(n, int(math.ceil((self.CLEAR_GAP * D + 8) / (1.4 * min(g, (self._tuned() or (g, g))[1])))))
            cands = []
            for vx, vy in ((n, n), (n, -n), (-n, n), (-n, -n), (int(n * 1.4), 0), (-int(n * 1.4), 0), (0, int(n * 1.4)), (0, -int(n * 1.4))):
                score = busy(frm[0] + vx * g, frm[1] + vy * g)
                if score is not None:
                    cands.append((score, vx, vy))
            if cands:
                best = min(c[0] for c in cands)
                vx, vy = self.rng.choice([(c[1], c[2]) for c in cands if c[0] <= best * 1.5 + 6])
            else:                                   # ảnh nền quá chật để chọn: nhích ngang về phía giữa màn hình
                vx, vy = (n if frm[0] < W / 2 else -n), 0
            self.h.move(vx, vy)
            return vx, vy

        refreshes = 0                      # số lần đã làm mới ảnh nền TẠI CHỖ (xem refresh) trong lần bấm này

        def refresh(img1):
            """Ảnh nền đã cũ (màn hình đổi nhiều — banner / hiệu ứng của game chạy liên tục) mà con trỏ đang ở GIỮA ĐƯỜNG: làm mới ảnh nền
            NGAY TẠI CHỖ thay vì ghim con trỏ về góc (ghim góc = mất cả quãng đã đi; màn hình lại đổi trước khi kịp tới nơi → đo thật
            2026-12-16, màn Home eFootball: ghim góc 4 lần rồi hết 34 lần nhìn, không bấm — 2/17 lượt).
            Cách làm: nhích con trỏ một quãng ĐÃ BIẾT ra chỗ trống, chụp ảnh thứ hai; so HAI ẢNH LIỀN NHAU (cách ~0,3 s — vùng chuyển động
            thường chưa kịp đổi) tìm ĐÚNG MỘT cặp vệt «a ở ảnh 1, b ở ảnh 2, b = a đi theo lệnh vừa nhích» (cùng phép kiểm _went của
            _match). Ảnh nền mới = ảnh 1 với ô quanh a lấy từ ảnh 2 (con trỏ đã rời chỗ đó) → không còn con trỏ ở đâu cả. Con trỏ đi tiếp
            từ b. Không tìm được đúng một cặp → trả False, bên gọi làm như cũ (ghim góc). Mọi phép xác nhận trước cú bấm giữ nguyên."""
            nonlocal ref, clear, sources, before, move, expect, streak, pos, misses, away_ok, away_pending, relooks, lost, refreshes, last_img, away_vec, keep_base, away_shot, via
            refreshes += 1
            via = None
            g = self.gain or 1.0
            step = nudge(expect, 1.6)
            time.sleep(self.TRACK_SETTLE)
            img2 = grab()
            last_img = img2
            if img2.shape != img1.shape:
                return False
            a_s = [c[:2] for c in self.e.pointer_blobs(img2, img1)]          # vệt có ở ảnh 1 mà ảnh 2 không có
            b_s = [c[:2] for c in self.e.pointer_blobs(img1, img2)]          # vệt có ở ảnh 2 mà ảnh 1 không có
            pairs = [(a, b) for a in a_s for b in b_s if self._went(a, b, step, self.gain_sure)]
            # ô vá phải che hết con trỏ ở a mà KHÔNG chạm con trỏ ở b
            pmax = max(1.0, float(getattr(self.e, "POINTER_MAX", 1.0) or 1.0))
            half = int(0.6 * D * pmax) + 2
            # ô vá là HÌNH VUÔNG ±half quanh a: con trỏ ở b (bán kính ~0,5·D·pmax) phải nằm hẳn ngoài nó theo ÍT NHẤT một trục
            sep = (max(abs(pairs[0][1][0] - pairs[0][0][0]), abs(pairs[0][1][1] - pairs[0][0][1])) if len(pairs) == 1 else 0)
            if len(pairs) != 1 or sep < half + 0.6 * D * pmax + 2:
                move = (move[0] + step[0], move[1] + step[1])                 # (cộng dồn: lần nhìn sau vẫn ghép theo đúng tổng lệnh đã di)
                expect = (expect[0] + step[0] * g, expect[1] + step[1] * g)
                keep_base = True                                              # ảnh gốc của tổng lệnh vẫn là ảnh trước lệnh cũ, không phải img2
                note("     (làm mới ảnh nền tại chỗ không được: %d cặp vệt đi theo lệnh nhích)" % len(pairs))
                return False
            a, b = pairs[0]
            fresh = img1.copy()
            x0, y0 = max(0, int(a[0]) - half), max(0, int(a[1]) - half)
            x1, y1 = min(W, int(a[0]) + half + 1), min(H, int(a[1]) + half + 1)
            fresh[y0:y1, x0:x1] = img2[y0:y1, x0:x1]
            ref = fresh
            shots["ref"] = ref
            clear = ref
            now2 = [c[:2] for c in self.e.pointer_blobs(ref, img2, corner)]
            if away_pending and away_vec is not None and confirm and _dist(a, expect) <= D and abs(a[0] - away_vec[0] * g - px) <= 2 * tol and abs(a[1] - away_vec[1] * g - py) <= 2 * tol:
                # Đang chờ xem con trỏ có đi theo lệnh «nhích đi» (bước «đi» của phép thử đi–về) thì ảnh nền phải làm mới: cặp a→b cho thấy con
                # trỏ ĐÃ ở đúng chỗ bước «đi» đưa tới (a) rồi lại đi đúng theo cú nhích làm mới (b) — đi theo HAI lệnh ngẫu nhiên liền nhau, bằng
                # chứng mạnh hơn bước «đứng yên». Quay về bằng ĐÚNG tổng hai lệnh đảo ngược (về chỗ trước bước «đi», trong ±tol của đích), lần
                # nhìn sau ghép con trỏ ở đích trên ảnh nền mới rồi mới bấm.
                sources, before = [b], [c[:2] for c in self.e.pointer_blobs(ref, img2, corner)]
                streak, pos, misses, relooks, lost = 0, None, 0, 0, 0
                away_ok, away_pending = True, False
                away_shot = (img1, a, i)
                move = (-(step[0] + away_vec[0]), -(step[1] + away_vec[1]))
                self.h.move(*move); time.sleep(0.1)
                expect = (b[0] + move[0] * g, b[1] + move[1] * g)
                note("     màn hình đổi → làm mới ảnh nền TẠI CHỖ (lần %d) ngay sau bước «đi» (con trỏ ở %s, đi theo cả lệnh «đi» lẫn cú nhích) → quay về đích"
                     % (refreshes, a))
                return True
            if abs(a[0] - px) <= tol and abs(a[1] - py) <= tol and confirm and away_ok:
                # Đang ở bước «về» của phép thử đi–về (đã đi ra + đứng yên, đã ra lệnh quay về) và ảnh 1 cho thấy con trỏ ĐÃ về tới đích
                # (cặp a→b là bằng chứng chuyển động của chính nó) → phép thử đã đủ. Đảo đúng cú nhích vừa rồi để quay lại a; lần nhìn sau
                # ghép con trỏ ở đích trên ảnh nền mới rồi mới bấm (như nhịp quay về của phép thử).
                sources, before = [b], [c[:2] for c in self.e.pointer_blobs(ref, img2, corner)]
                streak, pos, misses, relooks, lost = 0, None, 0, 0, 0
                away_pending = False
                move = (-step[0], -step[1])
                self.h.move(*move); time.sleep(0.1)
                expect = a
                note("     màn hình đổi → làm mới ảnh nền TẠI CHỖ (lần %d) đúng lúc con trỏ VỀ tới đích %s (phép thử đi–về đã đủ) → quay lại đích" % (refreshes, a))
                return True
            if abs(a[0] - px) <= tol and abs(a[1] - py) <= tol and confirm:
                # Con trỏ đang ở ĐÚNG đích lúc ảnh nền phải làm mới: cú nhích vừa rồi chính là bước «đi» của phép thử đi–về (đi ra chỗ
                # trống theo một lệnh ngẫu nhiên). Lần nhìn sau ghép lại b trên ảnh nền mới, rồi «đứng yên» và «về» như phép thử thường.
                sources, before = [a], [c[:2] for c in self.e.pointer_blobs(ref, img1, corner)]     # ảnh TRƯỚC bước «đi»: con trỏ ở a
                streak, pos, misses, relooks, lost = 0, None, 0, 0, 0
                away_ok, away_pending, away_vec = False, True, step
                move, expect = step, b
                last_img = img1                                               # ảnh ngay trước lệnh `move` (= cú nhích) là img1, không phải img2
                note("     màn hình đổi → làm mới ảnh nền TẠI CHỖ (lần %d) lúc con trỏ ở đích %s: cú nhích %s là bước «đi» của phép thử đi–về"
                     % (refreshes, a, step))
                return True
            sources, before = [b], now2
            streak, pos, misses, away_ok, away_pending, relooks, lost = 0, None, 0, False, False, 0, 0
            if _dist(b, (px, py)) > 1.5 * D:
                move = plan(b, self.FAR_HOPS if self.gain_sure is not None else 4)
            else:
                move = nudge(b)
            expect = (b[0] + move[0] * g, b[1] + move[1] * g)
            note("     màn hình đổi → làm mới ảnh nền TẠI CHỖ (lần %d): con trỏ %s → %s đi theo lệnh nhích %s" % (refreshes, a, b, step))
            return True

        last_img = None                    # ảnh chụp gần nhất
        # `cmd_img` = ảnh chụp NGAY TRƯỚC lệnh di đang chờ (`move`) — con trỏ ở `sources` trên ảnh đó. KHÔNG phải «ảnh của lần nhìn trước»:
        # nhìn lại không ra lệnh mới (đang lướt dở) hay cú nhích làm mới hỏng (lệnh cộng dồn vào `move`) thì ảnh gốc của `move` vẫn là ảnh cũ.
        # Ghép hai ảnh (frame_pair) trên ảnh sai = đo quãng đi sai → học sai tỉ lệ / nhận vật lạ làm con trỏ.
        cmd_img, move_tag, keep_base = None, None, False
        doubt = False                      # phép thử tại đích ĐÃ TRƯỢT ở bước «đi» / «đứng yên» → vật ở đích đáng ngờ: phải qua thêm một phép thử nữa
        blank, reblank = False, False          # nhịp vào đích có ảnh KHÔNG thấy con trỏ đâu cả?  /  đã làm lại phép thử vì vậy rồi (một lần mỗi cú bấm)
        leg = None                         # tỉ lệ (px / đơn vị) đo được ở nhịp «nhích đi» của phép thử đi–về đang làm (None: không có)
        away_shot = None                   # (ảnh, chỗ con trỏ, lần nhìn) lúc con trỏ ĐỨNG YÊN ở chỗ trống trong phép thử đi–về

        def frame_pair(prev, cur, mv):
            """Ghép con trỏ trên HAI ẢNH LIỀN NHAU thay vì so với ảnh nền (ảnh nền đã cũ vì màn hình tự chuyển động): `a` có ở ảnh trước
            mà ảnh này không có, `b` có ở ảnh này mà ảnh trước không có, b = «a đi theo lệnh di `mv`» (_went, như _match), a ở đúng chỗ con
            trỏ vừa đứng (`sources`), và b là vệt mới DUY NHẤT — cùng các điều kiện của _match. Trả (a, b) hoặc None."""
            if prev is None or prev.shape != cur.shape or max(abs(mv[0]), abs(mv[1])) < 8:
                return None
            # pointer_blobs so khác biệt: giữa hai ảnh liền nhau CẢ chỗ cũ lẫn chỗ mới của con trỏ đều thành vệt (máy không viền màu) — nên
            # không đòi «đúng một vệt mới»: đòi ĐÚNG MỘT cặp (a, b) đi theo lệnh, và mọi vệt khác (ở cả hai phía) chỉ nằm ở a hoặc b.
            gone = [c[:2] for c in self.e.pointer_blobs(cur, prev)]
            new = [c[:2] for c in self.e.pointer_blobs(prev, cur)]
            pairs = [(a, b) for a in gone for b in new if self._went(a, b, mv, self.gain_sure)
                     and (not sources or any(_dist(a, q) <= 2 * D for q in sources))]
            if len(pairs) != 1:
                return None
            a, b = pairs[0]
            if any(_dist(c, a) > self.SAME and _dist(c, b) > self.SAME for c in gone + new):
                return None                                  # còn vật lạ khác đổi chỗ ở hai ảnh liền nhau → chưa phân định
            return a, b

        def same_around(src, cur, p_at, was):
            """Hai ảnh có GIỐNG nhau ở vành SÁT quanh chỗ vá (hình vành khăn bán kính D … 1,4·D quanh `p_at`, bỏ chỗ con trỏ đứng ở ảnh
            `src`) không. Khác = màn hình ngay quanh đích đã đổi giữa hai ảnh (banner sang slide khác) → chỗ vá lấy từ `src` sẽ mang nội
            dung CŨ của đích: không dùng. Vành còn lại sau khi bỏ chỗ con trỏ cũ < 60% → không kết luận «giống». Vành đổi ĐỀU một mức
            nhẹ (≤ 30 mức xám, độ lệch ≤ 12) = hiệu ứng rê chuột của iOS, vẫn coi là giống. Vành phải HẸP: đo thật 2026-12-16 (nút «Shop» trên thanh tab eFootball, ngay dưới là dải chữ
            chạy) — vành rộng ±2·D chạm dải chữ chạy → lúc nào cũng «đã đổi» → verify phải đọc ảnh còn con trỏ đè lên chữ → không bấm (1/9)."""
            raw, _ = self.e._changed(src, cur)
            ring = np.zeros(raw.shape[:2], np.uint8)
            x, y = int(p_at[0]), int(p_at[1])
            cv2.circle(ring, (x, y), int(1.4 * D), 255, -1)
            cv2.circle(ring, (x, y), int(D), 0, -1)
            full = cv2.countNonZero(ring)
            # bỏ chỗ con trỏ đứng ở ảnh `src` — vừa khít con trỏ (0,9·D), KHÔNG rộng hơn: vòng bỏ to (1,2·D) che gần hết phần vành quay về
            # phía con trỏ cũ (±41°) → banner nằm đúng phía đó đổi slide mà không thấy. Vành còn lại quá ít (< 60%) → không kết luận «giống».
            cv2.circle(ring, (int(was[0]), int(was[1])), int(0.9 * D), 0, -1)
            n_ring = cv2.countNonZero(ring)
            if n_ring == 0 or n_ring < 0.6 * full:
                return False
            if cv2.countNonZero(cv2.bitwise_and(raw, ring)) <= 0.05 * n_ring:
                return True
            # Vành đổi — nhưng nếu đổi ĐỀU một mức nhẹ (cả vùng sáng lên / sẫm đi, đường nét giữ nguyên) thì đó là hiệu ứng rê chuột của iOS
            # (nút đổi màu khi con trỏ nằm trên nó: đo trên iPhone 8 cả nút sẫm đi ~19 mức xám), không phải nội dung khác.
            on = ring > 0
            dg = cv2.cvtColor(cur, cv2.COLOR_BGR2GRAY).astype(np.int16)[on] - cv2.cvtColor(src, cv2.COLOR_BGR2GRAY).astype(np.int16)[on]
            return bool(abs(float(dg.mean())) <= 30 and float(dg.std()) <= 12)

        def hover_park(p, img, now):
            """Con trỏ ĐÃ tới đích (qua phép thử đi–về), hàm kiểm không thấy thứ cần bấm, mà quanh đích là cả một nút đổi màu (hiệu ứng rê chuột
            — đơn thật 2026-12-20: nút «Login» KONAMI đỏ sẫm chữ trắng → hồng nhạt chữ xám khi con trỏ nằm trên nó). Con trỏ còn trên nút thì nút
            còn nhạt màu, nên KHÔNG có ảnh nào vừa thấy được nút ở màu thường vừa có con trỏ ở đích. Chứng minh bằng HAI ảnh chụp thêm:
              1. đưa con trỏ RA HẲN khỏi nút (theo trục, phía gần nhất còn chỗ trống), xác nhận bằng chuyển động (_match) rằng nó đã ra ngoài khung
                 nút nới lề D, chụp ảnh `away`: nút phải trở lại Y HỆT lúc tìm thấy (_hover_still so KHUNG NÚT với ảnh nền — nút khác màu mà cùng
                 chữ trượt ở đây; thứ khác vừa hiện ra NGOÀI nút, vd nút trò chuyện của trang KONAMI, thì không liên quan) VÀ CHÍNH hàm kiểm của cú bấm phải thấy thứ cần bấm trên ảnh đó — ảnh HIỆN TẠI, nguyên vẹn, không vá mẩu nào từ ảnh cũ;
              2. quay về bằng ĐÚNG các nhịp đó đảo dấu, xác nhận con trỏ về lại trong ±tol của đích (_match), chụp ảnh `back`: so `away` ↔ `back`
                 TỪNG Ô cỡ một ký tự ngoài chỗ con trỏ (_hover_same): chỉ được khác MÀU — một ký tự khác ở bất cứ đâu ngoài con trỏ là trượt.
            Phần nút nằm dưới con trỏ ở ảnh `back` không thấy được: nó được thấy ở ảnh `away` (≈ 1–2 s trước, qua hàm kiểm + y hệt ảnh nền) — rủi ro
            còn lại là ĐÚNG phần đó đổi trong 1–2 s ấy mà mọi chỗ khác của nút giữ nguyên (cách cũ vá chỗ con trỏ bằng ảnh nền cũ hơn nhiều).
            Hàm này KHÔNG bấm. Trả None (đủ bằng chứng — bên gọi bấm, con trỏ đang ở đích) hoặc lý do không bấm."""
            pmax = max(1.0, float(getattr(self.e, "POINTER_MAX", 1.0) or 1.0))
            blk, how = _hover_block(ref, img, p, (px, py), D, pmax, alone=False)
            if blk is None:
                return "không phải nút đổi màu dưới con trỏ: " + how
            _, (x0, y0, bw, bh) = blk
            g = self.gain
            if not g:
                return "chưa đo được tỉ lệ di chuột của máy — không đưa con trỏ ra khỏi nút được"
            rp = _pointer_r(D, pmax)
            m = D + rp + 6                     # tâm con trỏ cách khung nút ≥ chừng này → cả con trỏ nằm hẳn ngoài khung nút (còn dư lề D)
            cands = []
            for vx, vy in ((0, y0 - m - p[1]), (0, y0 + bh + m - p[1]), (x0 - m - p[0], 0), (x0 + bw + m - p[0], 0)):
                # lệnh di = 1,2 lần quãng cần (theo tỉ lệ đã học): chỗ đáp dự kiến phải cách mép màn hình ≥ 1,5·D (con trỏ sát mép hay bị cắt / mờ
                # — như nudge / busy); máy đi xa hơn dự kiến (tới 1,4 lần quãng cần) thì con trỏ vẫn chưa chạm mép (chạm mép = quãng đi bị cụt,
                # nhịp quay về không về đúng chỗ cũ)
                lx, ly = p[0] + 1.2 * vx, p[1] + 1.2 * vy
                fx, fy = p[0] + 1.4 * vx, p[1] + 1.4 * vy
                if not (1.5 * D <= lx <= W - 1.5 * D and 1.5 * D <= ly <= H - 1.5 * D
                        and rp + 4 <= fx <= W - rp - 4 and rp + 4 <= fy <= H - rp - 4):
                    continue
                score = busy(lx, ly)                   # chỗ đáp TRỐNG nhất của ảnh nền (không lên chữ / icon / ô nhập — con trỏ dễ khuất, đổi hình)
                if score is not None:
                    cands.append((score, abs(vx) + abs(vy), vx, vy))
            if not cands:
                return "quanh nút không có chỗ trống để đưa con trỏ ra"
            _, _, vx, vy = min(cands)
            ux, uy = int(round(1.2 * vx / g)), int(round(1.2 * vy / g))
            n_h = max(1, -(-max(abs(ux), abs(uy)) // self.CAP))
            hops = [(ux * (k + 1) // n_h - ux * k // n_h, uy * (k + 1) // n_h - uy * k // n_h) for k in range(n_h)]
            note("     (hàm kiểm không thấy thứ cần bấm; quanh đích là cả nút đổi màu (%s) → đưa con trỏ ra khỏi nút %s, chụp, rồi quay lại)"
                 % (how, (ux, uy)))
            for hx, hy in hops:
                self.h.move(hx, hy); time.sleep(0.1)
            time.sleep(self.HOVER_SETTLE)
            away = grab()
            shots["away"] = away
            if away.shape != ref.shape:
                return "cỡ / chiều ảnh chụp đổi giữa chừng (màn hình đã khác)"
            now_a = [c[:2] for c in self.e.pointer_blobs(ref, away, corner)]
            pa = self._match([p], now_a, now, (ux, uy), jitter, 2 * D)
            if pa is None:
                return "không xác nhận được con trỏ đã ra khỏi nút (vệt=%s)" % now_a
            q = pa[1]
            ex0, ey0, ex1, ey1 = x0 - D, y0 - D, x0 + bw + D, y0 + bh + D
            out = math.hypot(max(ex0 - q[0], 0, q[0] - ex1), max(ey0 - q[1], 0, q[1] - ey1))
            if out < rp + 2:
                return "con trỏ chưa ra hẳn khỏi nút (ở %s, cách khung nút nới lề %.0f px)" % (q, out)
            same, how_s = _hover_still(ref, away, (x0, y0, bw, bh), D)
            if not same:
                return "con trỏ đã ra khỏi nút mà nút KHÔNG trở lại như lúc tìm thấy (%s) — không phải chỉ đổi màu dưới con trỏ" % how_s
            if not verify(fr.raw(away)):
                return "con trỏ đã ra khỏi nút, hàm kiểm vẫn không thấy thứ cần bấm (màn hình đã đổi)"
            for hx, hy in reversed(hops):
                self.h.move(-hx, -hy); time.sleep(0.1)
            time.sleep(self.HOVER_SETTLE)
            back = grab()
            if back.shape != ref.shape:
                return "cỡ / chiều ảnh chụp đổi giữa chừng (màn hình đã khác)"
            now_b = [c[:2] for c in self.e.pointer_blobs(ref, back, corner)]
            pb = self._match([q], now_b, now_a, (-ux, -uy), jitter, 2 * D)
            if pb is None:
                return "không xác nhận được con trỏ đã quay lại nút (vệt=%s)" % now_b
            p2 = pb[1]
            if abs(p2[0] - px) > tol or abs(p2[1] - py) > tol:
                return "con trỏ quay lại lệch đích (ở %s)" % (p2,)
            same, how_b = _hover_same(away, back, p2, (px, py), D, pmax)
            if not same:
                return "nút lúc con trỏ quay lại khác nút lúc con trỏ ở ngoài (%s)" % how_b
            note("     (nút chỉ đổi màu dưới con trỏ: con trỏ ra ngoài ở %s → nút %s, hàm kiểm thấy thứ cần bấm; quay lại %s → %s)"
                 % (q, how_s, p2, how_b))
            return None

        def tail(pair, now, now2):
            """Con trỏ vừa được xác nhận (`pair`: a → b) mà ảnh sau, KHÔNG có lệnh nào thêm, lại thấy nó xa hơn một chút: ảnh trước chụp trúng lúc nó
            còn lướt nốt đoạn cuối (đơn hỏng 29-12: ghép ở (636, 588), chỗ dừng thật (636, 610)). Trả chỗ mới khi đúng là vậy: vệt mới DUY NHẤT, chỗ
            cũ đã trống, đi tiếp ĐÚNG HƯỚNG lệnh, một đoạn ngắn (≤ 40% quãng), và cả quãng a → chỗ mới vẫn khớp lệnh. Không thì None. Chỉ là lý do để
            NHÌN LẠI: con trỏ vẫn phải đứng yên tuyệt đối ở lần nhìn sau mới được tính."""
            a, b = pair
            if careful or any(_dist(c, b) <= self.STILL for c in now2):
                return None
            new = [c for c in now2 if not any(_dist(c, q) <= self.STILL for q in now)]
            if len(new) != 1:
                return None
            c, L = new[0], math.hypot(*move)
            d = _dist(b, c)
            along = ((c[0] - b[0]) * move[0] + (c[1] - b[1]) * move[1]) / (d * L) if d * L else 0
            ok = d <= 0.4 * _dist(a, c) and along >= (0.9 if d >= 12 else 0.7) and self._went(a, c, move, self.gain_sure)
            return c if ok else None

        def beside(p, pair, now, tuned):
            """Con trỏ (ở `p`) đáp ĐÚNG chỗ ghé `via` cạnh đích: đi khớp chặt với lệnh (vệt duy nhất, quãng lệch ≤ 20%, hướng lệch ≤ ~14°), đủ xa đích, và
            đường vào đích là một khúc gãy. Màn hình đang đổi so với ảnh nền thì phải xa thêm cả sai số ±tol: ảnh lúc đứng ở đây là ảnh duy nhất thấy trọn
            đích cho bước kiểm cuối. Trả (đúng chỗ ghé?, đi khớp chặt?)."""
            gap = self.CLEAR_GAP * D + (1.42 * tol if changed > self.STALE_REF else 0)
            L = math.hypot(*move)
            v = (p[0] - pair[0][0], p[1] - pair[0][1])
            tight = (tuned is not None and len(now) == 1 and forced is None and abs(math.hypot(*v) - tuned[0] * L) <= 0.2 * tuned[0] * L
                     and (v[0] * move[0] + v[1] * move[1]) >= 0.97 * math.hypot(*v) * L)
            return bool(tight and _dist(p, via) <= 1.4 * D and gap <= _dist(p, (px, py)) <= 4 * D
                        and turned(v, (px - p[0], py - p[1]))), bool(tight)

        fixed = {}

        def spots(im):
            """(các vệt giống con trỏ trên `im`, thấy trực tiếp?). Máy có viền màu, ngoài giai đoạn mua: nhận thẳng cái VÒNG trên chính ảnh này
            (Eyes.ring_points — nền chuyển động không ảnh hưởng), trừ vòng đã nằm sẵn ở đúng chỗ đó trên ảnh nền. Không thấy vòng nào / máy không
            có viền → so với ảnh nền như thường."""
            got = self._rings(im)
            if got:
                if fixed.get("ref") is not ref:
                    fixed["ref"], fixed["pts"] = ref, self._rings(ref)
                got = [c for c in got if not any(_dist(c, q) <= self.SAME for q in fixed["pts"])]
            if got:
                return got, True
            return [c[:2] for c in self.e.pointer_blobs(ref, im, corner)], False

        for i in range(iters):
            if self.cancel is not None and self.cancel():      # (chưa nhấn gì: cắt ở đây là chắc chắn chưa chạm vào app)
                return miss(CANCELLED)
            if keep_base:
                keep_base = False          # `move` vừa được cộng dồn / đặt lại kèm ảnh gốc của nó → giữ cmd_img
            elif move is not move_tag:
                cmd_img = last_img         # có lệnh di MỚI từ lần nhìn trước: ảnh chụp gần nhất chính là ảnh ngay trước lệnh đó
            move_tag = move
            prev_img = cmd_img
            if first[0] is not None:
                img, first[0] = first[0], None
                shots["img"] = img
            else:
                time.sleep(self.TRACK_SETTLE)
                img = grab()
            last_img = img
            if img.shape != ref.shape:     # cỡ / chiều ảnh đổi giữa chừng: toạ độ đích không còn đúng → không bấm
                return miss("cỡ / chiều ảnh chụp đổi giữa chừng (màn hình đã khác)")
            now, direct = spots(img)
            # Vật NHẤP NHÁY tại chỗ: đo thật, mũi tên cam của hộp «Sign Players» cứ một ảnh có, một ảnh không, KHÔNG BAO GIỜ hiện ở hai
            # ảnh liền nhau nên không bao giờ lọt vào `still` bên dưới. Vệt hiện lại ở CÙNG một chỗ (≤ 2·SAME) ở một ảnh khác, mà chỗ đó
            # xa mọi chỗ con trỏ đã được xác nhận, xa chỗ con trỏ đang được chờ tới và xa đích (> 2·D) → nhớ là vật cựa quậy tại chỗ.
            # Chỉ tính lần thấy mà CÙNG ẢNH còn vệt khác ở xa nó (lúc vật nhấp nháy hiện thì con trỏ cũng đang hiện ở chỗ khác): con trỏ
            # là vệt duy nhất trên ảnh thì không bao giờ bị nhận nhầm — kể cả khi nó đáp xa chỗ dự đoán nhiều lần (tỉ lệ đã học sai).
            for c in now:
                if (any(_dist(c, q) <= 2 * D for q in trail) or _dist(c, expect) <= 2 * D or _dist(c, (px, py)) <= 2 * D
                        or any(_dist(c, q) <= self.NEAR_STATIC for q in jitter) or not any(_dist(c, q) > 2 * D for q in now)):
                    continue
                if any(j != i and _dist(c, q) <= 2 * self.SAME for j, q in sight):
                    jitter.append(c)
                    del jitter[:-16]           # màn game nền động có thể có nhiều vật nhấp nháy (đo thật: 5–6 trên màn chính eFootball)
                    statics.append(c)
                    del statics[:-16]
                    note("     vệt hiện lại ở cùng chỗ %s, xa con trỏ → vật nhấp nháy tại chỗ" % (c,))
                sight.append((i, c))
            del sight[:-64]
            # `vis` = các vệt KHÔNG nằm gần vật đã biết là đứng yên / cựa quậy tại chỗ (cỡ một icon, ~30px). Chỉ dùng `vis` để chọn
            # «chỗ con trỏ có thể đang đứng» và để xét «mất dấu» — đừng di chuột theo vệt kim đồng hồ (đo thật: con trỏ bị đẩy sát
            # mép và mất dấu hẳn). Phép GHÉP chuyển động vẫn dùng đủ `now`: con trỏ đi ngang qua một vật tĩnh vẫn phải ghép được.
            vis = [c for c in now if not any(_dist(c, q) <= self.NEAR_STATIC for q in statics)]
            moved = max(abs(move[0]), abs(move[1])) >= 8
            # Ảnh nền hết dùng được khi: (a) màn hình ĐỔI NHIỀU so với nó (chuyển trang chưa xong lúc chụp nền, nội
            # dung tải muộn, hộp thoại vừa bật…); (b) có vệt ĐỨNG YÊN qua một lệnh di = một thứ mới thêm vào màn hình.
            still = [c for c in vis if moved and any(_dist(c, q) <= self.SAME for q in before)]
            # nút ĐANG CẦN BẤM sáng lên / đổi màu khi con trỏ nằm trên nó (hiệu ứng rê chuột của iOS) không phải «màn hình đã đổi» —
            # chỉ bỏ qua khi con trỏ (chỗ đo được lần trước / chỗ đang được đưa tới) nằm TRONG chính mảng đổi màu đó: con trỏ ở chỗ
            # khác thì nút không thể đang sáng vì nó, một mảng đổi chứa đích lúc đó (hộp thoại bật lên đè lên nút…) vẫn tính như trước
            changed = self.e.changed_fraction(ref, img, hover=[(px, py)], pointer=[q for q in (pos, expect) if q is not None], margin=D)
            stale = changed > self.STALE_REF
            if (not careful and relooks < 1 and pos is not None and moved and len(now) == 1 and _dist(now[0], pos) <= self.STILL and still):
                # Vệt DUY NHẤT vẫn ở đúng chỗ con trỏ vừa được xác nhận: nhiều khả năng ảnh chưa kịp thấy lệnh vừa rồi (đo thật 29-12: ảnh chậm hơn
                # lệnh tới ~0,5 s), không phải «vật mới đứng yên». Nhìn lại MỘT lần, không ra lệnh; vẫn nằm đó (lệnh bị rớt / đúng là vật lạ) → như cũ.
                relooks += 1
                note("     (con trỏ còn ở chỗ cũ %s — ảnh chưa kịp thấy lệnh vừa rồi → nhìn lại, KHÔNG ra lệnh mới)" % (pos,))
                time.sleep(0.3)
                continue
            if still:
                statics.extend(still)
                del statics[:-16]
            forced, fresh_clear = None, False
            # Banner NHỎ (≤ HOVER_MAX) đổi slide ngay chỗ con trỏ / đích: `changed_fraction` coi mảng đó là hiệu ứng rê chuột nên không báo «ảnh
            # nền cũ» — nhưng con trỏ nằm trong mảng đã đổi thì so với ảnh nền không thấy được nữa (giả lập: đích trong banner 16% màn hình
            # bấm được 0/12). Chỉ khi phép ghép thường KHÔNG thấy con trỏ mà màn hình (tính cả mảng đó) đổi nhiều → xử lý như ảnh nền cũ.
            hidden = (not stale and not careful and not direct and refreshes < self.REFRESH_MAX and sources is not None and moved
                      and self._match(sources, now, before, move, jitter, 2 * D) is None
                      and self.e.changed_fraction(ref, img) > self.STALE_REF)
            if hidden:
                stale = True
                changed = self.e.changed_fraction(ref, img)       # (để nhật ký ghi đúng mức đổi thật, tính cả mảng quanh đích)
            if stale and not direct and relooks < self.RELOOK and not careful and getattr(self.e, "RING_HUE", None) is not None and not (
                    sources is not None and moved and self._match(sources, now, before, move, jitter, 2 * D)):
                # Máy có viền màu mà ảnh này không thấy vòng nào: con trỏ chưa hiện / đang mờ (đo thật 29-12: ngay sau khi ghim góc, lúc đang lướt)
                # → chỉ NHÌN LẠI. Đừng làm mới ảnh nền ngay: cú nhích của nó đẩy con trỏ đi thêm một quãng mò trong lúc chưa biết nó ở đâu.
                relooks += 1
                blank = blank or (away_ok and not now)
                note("     (màn hình đã đổi %d%%, chưa thấy con trỏ → nhìn lại, KHÔNG ra lệnh mới)" % (changed * 100))
                time.sleep(0.3)
                continue
            if stale and not careful and (direct or refreshes < self.REFRESH_MAX):
                # Ảnh nền cũ chỉ có hại khi nó làm MẤT DẤU con trỏ. Lần nhìn này vẫn ghép được con trỏ (đúng phép ghép chuyển động — vd
                # banner đổi ở chỗ khác trên màn hình) → đi tiếp, KHÔNG ghim góc / làm mới (mỗi lần làm phá phép thử đi–về đang dở: đo bằng
                # giả lập, đích ngoài banner từ 12/12 tụt còn 3/9). Ảnh «đích chưa bị che» cũ bỏ đi: bước kiểm cuối dùng ảnh MỚI.
                tracked = self._match(sources, now, before, move, jitter, 2 * D) if (sources is not None and moved) else None
                if tracked is None and direct:
                    # Thấy con trỏ ngay trên ảnh này: ảnh nền cũ không còn cần để tìm nó → không làm mới, không ghim góc; đi tiếp như một lần nhìn
                    # thường (chưa phân định thì ra lệnh rồi xem vòng nào đi theo).
                    note("     màn hình đã đổi %d%% so với ảnh nền, thấy trực tiếp viền con trỏ → không cần ảnh nền" % (changed * 100))
                    stale = False
                elif tracked is None and sources is not None and moved:
                    forced = frame_pair(prev_img, img, move)
                    if forced is not None:
                        note("     màn hình đã đổi %d%% so với ảnh nền → ghép con trỏ trên HAI ẢNH LIỀN NHAU: %s → %s" % ((changed * 100,) + forced))
                        tracked = forced
                if tracked is not None:
                    if forced is None:
                        note("     màn hình đã đổi %d%% so với ảnh nền nhưng vẫn bám được con trỏ → dùng tiếp ảnh nền" % (changed * 100))
                    stale = False
                    # Ảnh «đích chưa bị con trỏ che» cho bước kiểm cuối (verify): ảnh nền đã cũ nên lấy ẢNH HIỆN TẠI, vá chỗ con trỏ bằng ảnh
                    # LIỀN TRƯỚC (lúc đó con trỏ còn ở chỗ khác) — không để None: verify sẽ đọc chữ trên ảnh có con trỏ đè lên đích → báo nhầm
                    # «thứ cần bấm không còn» (đo thật 2026-12-16: bấm «Shop» hỏng đúng kiểu này).
                    a_t, p_t = tracked
                    # KHÔNG BAO GIỜ vá bằng ảnh nền ở đây: nó đang cũ (>STALE_REF) — đích nằm trong banner thì ô vá sẽ mang NỘI DUNG CŨ
                    # của đích, verify đọc thấy nút cũ và cho bấm lên slide mới. Nhịp vừa rồi quá ngắn (ảnh trước con trỏ còn đè lên chỗ
                    # này) → lấy ảnh lúc con trỏ đứng yên ở chỗ trống của phép thử đi–về (≤ 3 lần nhìn trước); không có thì để None:
                    # verify đọc ảnh hiện tại nguyên vẹn (con trỏ che chữ → thà KHÔNG bấm).
                    src = None
                    if prev_img is not None and prev_img.shape == img.shape and _dist(a_t, p_t) >= 1.8 * D and same_around(prev_img, img, p_t, a_t):
                        src = prev_img
                    elif (away_shot is not None and i - away_shot[2] <= 3 and away_shot[0].shape == img.shape
                          and _dist(away_shot[1], p_t) >= 1.8 * D and same_around(away_shot[0], img, p_t, away_shot[1])):
                        src = away_shot[0]
                    clear = _unpoint(img, src, p_t, D, disk=True) if src is not None else None
                    fresh_clear = True
                elif not direct:
                    note("     màn hình đã đổi %d%% so với ảnh nền" % (changed * 100))
                    # Làm mới được hay không cũng NHÌN LẠI: refresh đã nhích con trỏ → ảnh `img` đã cũ (con trỏ thật không còn ở đó). Không
                    # được thì lần nhìn sau ghép theo tổng lệnh đã di (refresh đã cộng dồn `move`) — không bao giờ ghép / bấm theo ảnh trước cú nhích.
                    refresh(img)
                    continue
            if (stale or still) and anchors < self.REANCHOR_MAX:
                note("     %s → chụp lại ảnh nền (lần %d)" % ("màn hình đã đổi %d%% so với ảnh nền" % (changed * 100) if stale else "có vật mới đứng yên %s" % still, anchors + 1))
                if not reanchor(fresh_screen=stale):
                    return False
                continue
            if stale or still:
                note("     %s nhưng đã hết lượt chụp lại ảnh nền (%d)" % ("màn hình đã đổi %d%% so với ảnh nền" % (changed * 100) if stale else "có vật mới đứng yên %s" % still, anchors))

            pair = forced if forced is not None else (
                self._match(sources, now, before, move, jitter, 2 * D) if (sources is not None and moved) else None)
            p = pair[1] if pair else None
            note(f"  [{i}] vệt={now} | con trỏ={'%s (đã xác nhận %d nhịp)' % (p, streak + 1) if p else 'CHƯA phân định'}")
            if (p is None and moved and relooks < self.RELOOK
                    and (not vis or (sources is not None and self._gliding(sources, now, before, move, jitter)))):
                # Không thấy vệt nào, hoặc con trỏ mới đi được nửa đường (đang lướt): CHỜ rồi nhìn lại, không ra lệnh mới.
                relooks += 1
                blank = blank or (away_ok and not careful and not now)
                note("     (con trỏ chưa hiện rõ / đang lướt dở → nhìn lại, KHÔNG ra lệnh mới)")
                time.sleep(0.3)
                continue
            if (p is not None and not careful and relooks < 1 and self.gain_sure is not None and math.hypot(*move) >= 40
                    and _dist(*pair) < 0.75 * self.gain_sure * math.hypot(*move)):
                # Đi đúng hướng nhưng hụt hẳn so với tỉ lệ đã chắc: thường là ảnh chụp lúc con trỏ còn giữa đường. Ra lệnh tiếp từ chỗ này là đi lố rồi
                # phải dò lại mấy nhịp → nhìn lại MỘT lần, không ra lệnh; vẫn hụt (lệnh bị rớt một phần, chạm mép) thì đi tiếp từ đó như cũ.
                relooks += 1
                note("     (mới đi được %d/%d px → có thể còn đang lướt, nhìn lại, KHÔNG ra lệnh mới)" % (_dist(*pair), self.gain_sure * math.hypot(*move)))
                time.sleep(0.3)
                continue
            if p is not None and away_ok and not careful and relooks < 1:
                # Nhịp VÀO ĐÍCH. Ảnh có thể chụp lúc con trỏ còn lướt: chỗ dừng thật nằm giữa chỗ đang thấy và chỗ lệnh đưa tới. Cả hai cùng ở đích, hoặc
                # cùng ở ngoài, thì kết luận được ngay; một trong một ngoài thì nhìn lại MỘT lần (đã dừng thật thì vẫn thấy ở đúng chỗ này) — thay vì
                # bấm lúc nó còn trôi qua đích, hay ra thêm lệnh từ một chỗ nó không còn đứng.
                r = leg if leg is not None else (self._tuned() or (None, self.gain_sure or self.gain))[1]
                land = (pair[0][0] + move[0] * r, pair[0][1] + move[1] * r) if r else p
                if (max(abs(p[0] - px), abs(p[1] - py)) <= tol) != (max(abs(land[0] - px), abs(land[1] - py)) <= tol + 2):
                    relooks += 1
                    note("     (thấy con trỏ ở %s, theo lệnh thì tới (%d, %d) → có thể còn đang lướt, nhìn lại, KHÔNG ra lệnh mới)" % ((p,) + land))
                    time.sleep(0.15)
                    continue
            relooks = 0
            lost = lost + 1 if (p is None and not vis) else 0
            if lost >= 2 and anchors < self.REANCHOR_MAX + 1:
                # Hoàn toàn không thấy vệt nào dù đã nhìn lại: con trỏ có thể đã bị đẩy sát mép / ra khỏi tầm nhìn. Ghim lại góc và
                # chụp lại ảnh nền (được MỘT lần thêm ngoài hạn mức của vật đứng yên) thay vì di chuột mò trong bóng tối.
                note("     (mất dấu con trỏ hẳn → ghim lại góc, chụp lại ảnh nền (lần %d))" % (anchors + 1))
                if not reanchor():
                    return False
                continue
            if p is None:
                doubt = doubt or (away_pending and not careful)
                # Lần nhìn đầu / vừa mất dấu / chưa phân định được → ra một lệnh di THỬ rồi nhìn lại: vệt nào dời đi
                # đúng theo lệnh thì đó là con trỏ. Nếu có vệt ở gần chỗ con trỏ hay đứng thì di thử luôn MỘT nhịp
                # về phía đích tính từ vệt đó (đoán đúng thì khỏi phí một nhịp); đang sát đích thì nhích ngang.
                streak, pos, away_ok, away_pending, via = 0, None, False, False, None
                if sources and now and moved:
                    misses += 1
                    if misses >= self.FORGET and self.gain is not None:
                        # Có vệt cũ, có vệt mới, có lệnh di mà mấy nhịp liền không cặp nào «đi theo lệnh»: nhiều khả năng
                        # tỉ lệ đã học không còn đúng (người dùng đổi tốc độ con trỏ, hoặc lần học rơi vào nhịp bị rớt lệnh).
                        note("     (tỉ lệ đã học %.2f không còn khớp → quên, đo lại)" % self.gain)
                        self.gain, self.gain_sure, misses = None, None, 0
                        if not careful: self.tune = None
                guess = min(vis, key=lambda c: _dist(c, expect)) if vis else None
                # Lần nhìn đầu ngay sau khi ghim góc mà tỉ lệ của máy ĐÃ CHẮC: đi luôn cả quãng về phía đích (tối đa FAR_HOPS nhịp) thay vì
                # một nhịp 110 đơn vị — phép ghép chuyển động ở lần nhìn sau vẫn y nguyên (con trỏ phải đi đúng hướng, đúng quãng của lệnh).
                # Chưa chắc tỉ lệ thì vẫn một nhịp: đi xa theo tỉ lệ sai dễ đâm vào mép màn hình (quãng đi bị cụt → không ghép được).
                far = sources is None and self.gain_sure is not None
                sources, before = list(now), list(now)
                tuned = self._tuned() if far and not careful else None
                if (tuned is not None and guess is not None and len(now) == 1 and 20 <= min(guess) and max(guess) <= 50 * self.GAIN_RANGE[1] + 20
                        and abs(guess[0] - guess[1]) <= 14 and _dist(guess, (px, py)) > 6 * D):
                    # Con trỏ vừa rời góc (vệt DUY NHẤT, đúng chỗ lệnh (50, 50) đưa tới) và tỉ lệ di đã chắc: đi một mạch tới sát đích.
                    via = detour(guess) if confirm else (px, py)
                    if via is not None:
                        move = leap(guess, via, tuned)
                        expect = (guess[0] + move[0] * tuned[0], guess[1] + move[1] * tuned[0])
                        continue
                if guess is not None and max(abs(px - guess[0]), abs(py - guess[1])) > 1.5 * D:
                    move = plan(guess, self.FAR_HOPS, safe=True) if far else plan(guess, 1)
                else:
                    move = nudge(guess or expect)
                g = self.gain or 1.0
                expect = ((guess or expect)[0] + move[0] * g, (guess or expect)[1] + move[1] * g)
                continue

            streak += 1
            misses = 0
            tuned = self._tuned() if not careful else None
            at_via, onward = False, None
            if via is not None and confirm:
                at_via, tight = beside(p, pair, now, tuned)
                onward = detour(p) if tight and not at_via and _dist(p, (px, py)) > 6 * D else None        # (mạch đầu bị chặn ở mép: đi thêm một mạch nữa)
                if at_via:
                    note("     (tới chỗ ghé cạnh đích → nhìn thêm một lần không ra lệnh, rồi vào đích)")
            if away_pending or at_via:
                # Con trỏ ĐÃ đi theo lệnh «nhích đi» ra khỏi đích. Nhìn thêm MỘT lần KHÔNG ra lệnh gì, ngay tại chỗ trống này:
                # con trỏ thật đứng yên tuyệt đối (đo thật: lệch 0 px), vật tự chuyển động (hoạt ảnh, vật nhảy) thì đã đi chỗ khác.
                # Làm ở đây chứ không ở đích: iOS làm con trỏ mờ dần / chuyển sang vùng sáng của icon khi nó đứng yên trên icon
                # (đo thật: để con trỏ «đứng chờ» trên icon đích → bộ dò mất dấu, bấm chậm 10–25 s hoặc hỏng).
                time.sleep(self.TRACK_SETTLE)
                still_img = grab()
                if still_img.shape != ref.shape:
                    return miss("cỡ / chiều ảnh chụp đổi giữa chừng (màn hình đã khác)")
                last_img = still_img
                now2, direct2 = spots(still_img)
                for _ in range(self.TAIL_LOOKS):
                    q = tail(pair, now, now2)
                    if q is None:
                        break
                    note("     (con trỏ còn lướt nốt %s → %s → nhìn thêm một lần, KHÔNG ra lệnh)" % (p, q))
                    p, pair, now, img = q, (pair[0], q), now2, still_img
                    time.sleep(self.TRACK_SETTLE)
                    still_img = grab()
                    if still_img.shape != ref.shape:
                        return miss("cỡ / chiều ảnh chụp đổi giữa chừng (màn hình đã khác)")
                    last_img = still_img
                    now2, direct2 = spots(still_img)
                if (not direct2 and not any(_dist(c, p) <= self.STILL for c in now2) and not careful
                        and self.e.changed_fraction(ref, still_img, hover=[(px, py)], pointer=[p], margin=D) > self.STALE_REF):
                    # Không thấy con trỏ đứng yên — nhưng chính ẢNH NỀN đã cũ (banner đổi giữa chừng): so HAI ẢNH LIỀN NHAU — quanh chỗ con
                    # trỏ (vừa được xác nhận ở `p` trên ảnh trước) KHÔNG có gì mất đi / hiện ra = nó vẫn đứng yên ở đó. Con trỏ biến mất / dời đi
                    # thì ảnh trước có vệt ở p mà ảnh này không có. Không kết luận được thì làm mới ảnh nền, làm lại phép thử.
                    # Đếm điểm ảnh THÔ khác nhau trong hình tròn bán kính ~D quanh p (không dựa vào pointer_blobs: nó cố ý không đoán khi
                    # cả một mảng lớn đổi — đúng lúc banner đổi slide ngay chỗ con trỏ, «không có vệt nào» KHÔNG phải bằng chứng đứng yên)
                    rawd, _ = self.e._changed(img, still_img)
                    disk = np.zeros(rawd.shape[:2], np.uint8)
                    cv2.circle(disk, (int(p[0]), int(p[1])), int(D), 255, -1)
                    inside_n = cv2.countNonZero(disk)
                    moved_near = inside_n == 0 or cv2.countNonZero(cv2.bitwise_and(rawd, disk)) > 0.02 * inside_n
                    if not moved_near:
                        note("     (màn hình đổi giữa phép thử đi–về: so hai ảnh liền nhau — con trỏ vẫn đứng yên ở %s)" % (p,))
                        now2 = [p]
                    elif refreshes < self.REFRESH_MAX:
                        note("     (đang thử đi–về thì màn hình đổi → chưa kết luận, làm mới ảnh nền)")
                        m0 = move              # lệnh đã được ghép xong tới lúc này (lệnh «đi» + các cú nhích cộng dồn trước đó, nếu có)
                        if not refresh(still_img):
                            # không làm mới được: đã nhích con trỏ → bỏ phép thử đi–về đang dở, nhìn lại bằng ảnh mới (KHÔNG trả lại tỉ lệ cũ,
                            # không nhích thêm). Lệnh «đi» ĐÃ được ghép xong (con trỏ ở p): lệnh còn chờ chỉ là cú nhích, tính từ p trên
                            # ảnh still_img — refresh đã cộng dồn nó vào lệnh đã ghép xong (m0) nên trừ m0 ra.
                            streak, pos, away_ok, away_pending = 0, None, False, False
                            sources, before = [p], list(now2)
                            if keep_base:
                                move = (move[0] - m0[0], move[1] - m0[1])
                                cmd_img = still_img
                        continue
                if not any(_dist(c, p) <= self.STILL for c in now2):
                    note("     (vệt đã dời đi dù không có lệnh nào → không phải con trỏ, đo lại)")
                    doubt = not careful
                    streak, pos, away_ok, away_pending, via = 0, None, False, False, None
                    self.gain, self.gain_sure = gain0
                    sources, before = list(now2), list(now2)
                    move = nudge(p)
                    expect = (p[0] + move[0] * (self.gain or 1.0), p[1] + move[1] * (self.gain or 1.0))
                    continue
                # (chỗ dừng thật sau khi lướt hết có thể không còn là chỗ ghé hợp lệ → không tính, tới đích rồi làm phép thử đầy đủ)
                away_ok, away_pending = bool(not at_via or beside(p, pair, now, tuned)[0]), False
                away_shot = (still_img, p, i)
                leg = None if at_via else _dist(*pair) / max(1.0, math.hypot(*move))      # tỉ lệ thật của nhịp «nhích đi» — nhịp quay về đi đúng bằng vậy
                back = None if at_via else away_vec            # nhịp quay về đích = đúng lệnh «nhích đi» đảo ngược (xem dưới)
            else:
                back = None
            via = None
            if away_ok and not self._paced(known, move, _dist(*pair) / max(1.0, math.hypot(*move))):
                # Đi đúng hướng nhưng quãng không giống con trỏ của máy này (lệnh bị rớt một phần, hoặc một vật lạ đang trôi cùng hướng): nhịp này không
                # được tính vào phép thử tại đích — vào đích rồi làm lại phép thử từ đầu.
                note("     (đi %d px cho lệnh %s — không đúng nhịp của máy này → phép thử tại đích phải làm lại)" % (_dist(*pair), move))
                away_ok, back = False, None
            if math.hypot(move[0], move[1]) >= 40:
                # Học tỉ lệ pixel/đơn vị của máy này từ nhịp vừa xác nhận: lần đầu lấy thẳng số đo, các lần sau làm mượt.
                # Biết tỉ lệ thì nhịp sau đi vừa tới đích (không vọt quá ra mép màn hình) và phép kiểm «đi theo lệnh» chặt hơn.
                seen = _dist(p, pair[0]) / math.hypot(move[0], move[1])
                if not careful and len(now) == 1:
                    self._learn_tune(move, seen)
                if self.GAIN_RANGE[0] <= seen <= self.GAIN_RANGE[1]:       # ngoài khoảng của iPhone thật → không tin, không học
                    if self.gain is None:
                        self.gain = seen
                    else:
                        agree = abs(seen - self.gain) <= 0.25 * self.gain      # khớp với lần đo trước → mới coi là «chắc»
                        self.gain = 0.5 * self.gain + 0.5 * seen
                        self.gain_sure = self.gain if agree else None
            pos = p
            trail.append(p)
            del trail[:-32]
            ex, ey = px - p[0], py - p[1]
            if abs(ex) <= tol and abs(ey) <= tol:
                if blank and away_ok and not reblank:
                    # Trong lúc vào đích có ảnh không thấy con trỏ đâu, rồi một vệt hiện ra ngay đích: con trỏ có thể đã tắt hẳn (lệnh vừa rồi bị rớt) và đây
                    # là một thứ khác vừa hiện → làm lại phép thử một lần; thứ không phải con trỏ thì không đi ra theo lệnh mới được.
                    note("     (mất dấu con trỏ trên đường vào đích → làm lại phép thử)")
                    away_ok, reblank = False, True
                blank = False
                if doubt and away_ok:
                    # Con trỏ thật gần như luôn qua phép thử ngay lần đầu; một vật nhảy lung tung quanh đích thì thử nhiều lần cũng có lúc trúng. Đã trượt một
                    # lần thì một lần đạt chưa đủ: phải đạt hai lần liền.
                    note("     (phép thử tại đích từng trượt → phải qua thêm một lần nữa)")
                    away_ok, doubt = False, False
                if not away_ok and confirm:
                    # PHÉP THỬ «ĐI – VỀ» TẠI ĐÍCH, bắt buộc trước mỗi cú bấm: nhích ra chỗ trống (hướng ngẫu nhiên), thấy con
                    # trỏ đi theo; rồi quay lại đích bằng một nhịp ngắn, thấy nó quay lại. Một vật chỉ bay tới rồi đỗ ở đích
                    # (verify vòng 8) không làm theo được lệnh «đi ra» — chuyển động ĐỀU là thứ duy nhất nó không bắt chước nổi.
                    sources, before = [p], list(now)
                    away_ok, away_pending, leg = False, True, None
                    move = away_vec = nudge(p)
                    note("     (tới đích → phép thử đi–về: nhích %s)" % (move,))
                    expect = (p[0] + move[0] * self.gain, p[1] + move[1] * self.gain) if self.gain else (p[0] + move[0], p[1] + move[1])
                    continue
                if (verify is not None and not careful and not fresh_clear and clear is not None
                        and not same_around(clear, img, p, (-10 * D, -10 * D))):
                    # `clear` dựng ở một lần nhìn TRƯỚC (con trỏ còn xa đích / lúc banner đang ở slide khác) mà ngay quanh đích nay đã khác
                    # ảnh đó: banner quay về slide cũ, hoặc một banner NHỎ đổi slide đúng chỗ đích (mảng đổi chứa đích + con trỏ ≤ HOVER_MAX
                    # bị coi là hiệu ứng rê chuột nên không tính «ảnh nền cũ») → đừng cho verify đọc nội dung đã qua.
                    # Quanh đích giống ảnh nền → vá từ ảnh nền như thường lệ; không thì đọc ảnh nguyên (con trỏ che chữ → thà không bấm).
                    # (Khi MUA / careful: giữ nguyên cách cũ.)
                    # Thứ tự dựng lại: ảnh lúc con trỏ đứng yên ở chỗ trống của phép thử đi–về (mới nhất, ≤ 3 lần nhìn) → ảnh nền → bỏ.
                    if (away_shot is not None and i - away_shot[2] <= 3 and away_shot[0].shape == img.shape
                            and _dist(away_shot[1], p) >= 1.8 * D and same_around(away_shot[0], img, p, away_shot[1])):
                        clear, how = _unpoint(img, away_shot[0], p, D, disk=True), "dựng lại từ ảnh lúc con trỏ đứng ở chỗ trống"
                    elif same_around(ref, img, p, (-10 * D, -10 * D)):
                        clear, how = _unpoint(img, ref, p, D), "dựng lại từ ảnh nền"
                    else:
                        clear, how = None, "bỏ, bước kiểm đọc ảnh hiện tại"
                    note("     (ảnh «đích chưa bị che» dựng ở lần nhìn trước, nay quanh đích đã đổi → %s)" % how)
                if verify is not None and not verify(fr.raw(clear if clear is not None else img)):      # bên gọi kiểm trên ảnh như ảnh chụp
                    # Hàm kiểm không thấy thứ cần bấm trên ảnh vừa dựng. Đo thật 2026-12-20 (đơn thật, nút «Login» trang e-mail KONAMI): màn hình
                    # KHÔNG đổi — con trỏ đứng trên nút thì iOS tô CẢ nút đỏ → hồng nhạt, chữ trắng → xám (lệch ~150 mức xám, `same_around` chỉ chịu
                    # ≤ 30) nên ảnh kiểm hoặc là nút nhạt màu còn mẩu ảnh nền đỏ vá ở chỗ con trỏ, hoặc là ảnh nguyên có viền con trỏ đè lên chữ →
                    # bộ đọc chữ hụt. Nhìn lại không gỡ được: con trỏ còn trên nút thì nút còn nhạt màu. Gỡ ở GỐC (hover_park): đưa con trỏ RA khỏi
                    # nút, kiểm bằng CHÍNH hàm kiểm trên ảnh HIỆN TẠI lúc nút đã về màu thường, quay lại rồi chứng minh từng ô của nút chỉ đổi màu.
                    # (Bản trước — so MỘT tỉ lệ nét chữ trùng nhau trên cả nhãn rồi kiểm trên vùng nút lấy từ ẢNH NỀN — để lọt «Resend 59s → 58s»,
                    # «account 1 → 7»…: một ký tự khác chỉ là vài % nét chữ, còn hàm kiểm đọc chữ CŨ nên không chứng minh gì về màn hình hiện tại.)
                    # Giai đoạn MUA (careful = nav.buying hoặc careful_ocr — như stepexec.money): giữ nguyên cách cũ, không xét gì thêm.
                    if careful:
                        return miss(VANISHED + " (màn hình đã đổi)")
                    why = hover_park(p, img, now)
                    if why is not None:
                        return miss(VANISHED + " (%s)" % why)
                if self.cancel is not None and self.cancel():
                    return miss(CANCELLED)
                note("     (%s → %s)" % ("đã qua phép thử đi–về (đi → đứng yên → về)" if confirm else "tới điểm đầu cú vuốt (không làm phép thử đi–về)",
                                     "bấm" if click else "tới nơi, không bấm"))
                if click: self.h.click()
                return True
            if _dist(p, (px, py)) > 1.5 * D:
                # Con trỏ còn xa ĐIỂM bấm — nhưng nhãn chữ rộng hơn con trỏ nhiều («Data Transfer» ~200px, con trỏ cách đích 65px vẫn
                # đè lên «sfer» → verify đọc hụt chữ, báo nhầm «màn hình đã đổi»: đo thật 3/5 lần trên eFootball). Vá chỗ con trỏ
                # bằng đúng vùng đó của ảnh NỀN: phần còn lại vẫn là ảnh MỚI (thấy được màn hình đổi), chỉ bỏ cái con trỏ che chữ.
                if not fresh_clear:        # (ảnh nền đang cũ mà vẫn bám được con trỏ: `clear` đã lấy từ ảnh mới ở trên — không vá đè bằng ảnh nền cũ)
                    clear = _unpoint(img, ref, p, D)
            sources, before = [p], list(now)
            if back is not None:
                # Quay về bằng ĐÚNG lệnh vừa «nhích đi», đảo dấu: con trỏ về lại chỗ nó đứng trước khi nhích (đã ở trong ±tol của đích) bất kể tỉ
                # lệ của máy. Tính lại theo tỉ lệ (plan, đi 90%) thì hay hụt vài pixel ra ngoài ±tol → mất thêm một lần nhìn (đo thật: 13 px).
                move = (-back[0], -back[1])
                self.h.move(*move); time.sleep(0.1)
            elif onward is not None:
                via = onward
                move = leap(p, via, tuned)
            elif tuned is not None:
                move = leap(p, (px, py), tuned)
            else:
                move = plan(p, self.FAR_HOPS if self.gain_sure is not None else 4)   # lúc còn xa thì di nhiều nhịp liền rồi mới chụp; càng gần càng đo từng nhịp
            g = self.gain or 1.0
            expect = (p[0] + move[0] * g, p[1] + move[1] * g)
        return miss(LOST + " sau %d lần nhìn (con trỏ cuối=%s, đã chụp ảnh nền %d lần)" % (iters, pos, anchors))

    # Kéo một mạch dài thì con trỏ đi được ÍT pixel hơn số đơn vị gửi xuống, và hụt THẤT THƯỜNG (board gửi dày
    # nên rớt gói; đo trên iPhone 8: 560 đơn vị ≈ 340–450px). Vì vậy vuốt là thao tác ƯỚC LƯỢNG, không chính xác
    # từng pixel: cuộn một đoạn rồi đọc lại màn hình xem tới đâu, đừng tin vào quãng đã yêu cầu.
    SWIPE_GAIN = 1.28

    def hold_at(self, px: int, py: int, seconds: float = 1.0, verify=None) -> bool:
        """BẤM GIỮ tại pixel (px,py) trong `seconds` giây rồi nhả (menu ngữ cảnh, chế độ sửa màn hình chính…).
        Con trỏ không tới nơi thì không nhấn, trả False."""
        if not self.tap_at(px, py, click=False, verify=verify):
            return False
        return self.h.hold(seconds)

    def _swipe_confirm(self) -> bool:
        """Điểm bắt đầu cú vuốt có phải qua phép thử «đi – về» không: CÓ khi đang ở giai đoạn MUA (luồng tiền thật giữ nguyên cách cũ)."""
        import stepexec
        return stepexec.money(self)

    def swipe(self, x1: int, y1: int, x2: int, y2: int) -> bool:
        """VUỐT từ pixel (x1,y1) về phía (x2,y2): đưa con trỏ tới điểm đầu → nhấn-kéo-nhả liền một mạch.
        Quãng kéo thực tế chỉ xấp xỉ (xem SWIPE_GAIN). Con trỏ không tới được điểm đầu thì không làm gì."""
        if not self.tap_at(x1, y1, click=False, confirm=self._swipe_confirm()):
            return False
        dx, dy = self._fr.vec(x2 - x1, y2 - y1)          # hướng kéo trên ảnh chụp → hướng di của chuột (máy xoay ngang thì khác nhau)
        return self.h.swipe(round(dx * self.SWIPE_GAIN), round(dy * self.SWIPE_GAIN))

    def flick(self, direction: str, at: float | None = None) -> bool:
        """Vuốt cả trang theo hướng ngón tay: "left" | "right" (lật trang) | "up" | "down" (cuộn).
        Lật trang phải kéo qua NỬA màn hình mới ăn, mà quãng kéo hay bị hụt → kéo dài gần hết bề ngang
        (con trỏ chạm mép thì tự dừng): đo trên máy thật 5/5 lần mỗi hướng. `at` = vị trí trục còn lại
        theo tỉ lệ màn hình (mặc định giữa màn hình); tránh chỗ có nút AssistiveTouch."""
        img = self.e.screenshot()
        H, W = img.shape[:2]
        if direction in ("left", "right"):
            y = int(H * (0.52 if at is None else at))
            x, dx = (int(W * 0.93), -int(W * 1.2)) if direction == "left" else (int(W * 0.07), int(W * 1.2))
            return self.tap_at(x, y, click=False, confirm=self._swipe_confirm()) and self.h.swipe(*self._fr.vec(dx, 0))
        if direction in ("up", "down"):
            x = int(W * (0.5 if at is None else at))
            y, dy = (int(H * 0.75), -int(H * 0.32)) if direction == "up" else (int(H * 0.32), int(H * 0.5))
            return self.tap_at(x, y, click=False, confirm=self._swipe_confirm()) and self.h.swipe(*self._fr.vec(0, dy))
        raise ValueError("hướng vuốt lạ: %s" % direction)

    # Chuỗi thử bàn phím + thứ nó biến thành khi đi qua bộ gõ tiếng Việt (đã bỏ dấu, bỏ khoảng trắng).
    # Bộ gõ GỘP từng cặp phím thành một chữ có dấu (Telex: «dd»→«đ», «aa»→«â»; VNI: «a6»→«â», «d9»→«đ»)
    # nên chuỗi gõ vào không còn nguyên văn; bàn phím tiếng Anh thì ra y như gõ.
    # (Chuỗi VNI tránh các số dễ bị OCR đọc nhầm thành chữ: 1/l, 5/s.)
    KB_PROBES = (("Telex", "dd aa ee oo dd aa ee oo", "daeodaeo"), ("VNI", "a6 e6 o7 u7 d9 a8 e6 o7", "aeoudaeo"))
    _OCR_FOLD = str.maketrans({"0": "o", "1": "l", "i": "l", "|": "l"})      # OCR hay lẫn o/0, l/1/i

    @classmethod
    def _run(cls, needle: str, text: str) -> int:
        """Độ dài đoạn LIỀN dài nhất của `needle` xuất hiện trong `text` (đã bỏ dấu, bỏ khoảng trắng,
        coi các ký tự OCR hay lẫn là một)."""
        sig = "".join(needle.lower().split()).translate(cls._OCR_FOLD)
        hay = "".join(norm_text(text).split()).translate(cls._OCR_FOLD)
        best, prev = 0, [0] * (len(hay) + 1)
        for ch in sig:
            cur = [0] * (len(hay) + 1)
            for j, hc in enumerate(hay, 1):
                if ch == hc:
                    cur[j] = prev[j - 1] + 1
                    if cur[j] > best:
                        best = cur[j]
            prev = cur
        return best

    @classmethod
    def keyboard_state(cls, probe: str, mangled: str, seen) -> str:
        """Đọc các chữ trên màn hình (`seen`: chuỗi hoặc danh sách chuỗi OCR) sau khi gõ `probe`:
          "ok"         thấy một đoạn LIỀN ≥ 60% chuỗi thử → bàn phím gõ NGUYÊN VĂN;
          "ime"        thấy chính cái chuỗi mà bộ gõ tiếng Việt tạo ra (`mangled`) → chắc chắn đang Telex/VNI;
          "unreadable" không đọc ra cái nào → KHÔNG kết luận gì (OCR hụt, Spotlight chưa mở…).
        Không đòi khớp cả chuỗi vì OCR hay nhầm một hai chữ và iPhone hiện chữ chậm hơn lúc gõ."""
        texts = [seen] if isinstance(seen, str) else list(seen or [])
        sig = "".join(probe.split())
        if any(cls._run(probe, t) >= max(6, int(len(sig) * 0.6)) for t in texts):
            return "ok"
        if any(cls._run(mangled, t) >= max(5, len(mangled) - 2) for t in texts):
            return "ime"
        return "unreadable"

    @classmethod
    def keyboard_ok(cls, probe: str, seen) -> bool:
        mangled = next((m for _, p, m in cls.KB_PROBES if p == probe), "\0")
        return cls.keyboard_state(probe, mangled, seen) == "ok"

    def _typed_texts(self, img):
        """Chữ đọc được ở những nơi Spotlight hiện lại chuỗi vừa gõ: ô tìm kiếm (cắt sát dòng chữ, đọc kiểu
        một-dòng), vùng gợi ý phía trên (dòng đầu lặp lại chuỗi gõ, nền sạch nên OCR đọc tốt hơn ô tìm
        kiếm vốn nằm trên nền mờ) và cả màn hình."""
        H, W = img.shape[:2]
        k = 1.5 if W > 900 else 1.0                                              # máy ×3 điểm ảnh
        field = (int(100 * k), H - int(78 * k), W - int(104 * k), H - int(22 * k))
        top = (0, int(110 * k), W, int(360 * k))
        out = []
        for kw in ({"region": field, "scale": 3, "lang": "eng", "psm": 7}, {"region": field, "scale": 3, "psm": 7},
                   {"region": top}, {}):
            try:
                out.append(self.e.read_text(img, **kw))
            except Exception:
                out.append("")
        return out

    def ensure_english(self, tries: int = 3, verbose=False):
        """Đảm bảo bàn phím cứng gõ NGUYÊN VĂN (tiếng Anh, không Telex/VNI). Bộ gõ tiếng Việt sẽ biến
        đổi tài khoản, mật khẩu, tên app gõ vào («afaf» → «âf», «a6» → «â»). Dùng ô Spotlight làm ô thử:
        gõ chuỗi thử, đọc lại trên màn hình.
          * đọc được nguyên văn cả hai chuỗi thử → đạt;
          * THẤY RÕ chữ đã bị bộ gõ biến đổi → Ctrl+Space đổi bộ gõ rồi thử lại;
          * không đọc được gì → KHÔNG đổi bộ gõ (đổi mò có thể làm máy đang đúng thành sai), chỉ thử lại.
        Trả (True/False, chữ đọc được lần cuối); lý do không đạt ở `self.kb_reason`: "ime" | "unreadable"."""
        self.kb_reason = ""
        self.h.do("combo gui h"); time.sleep(1.0)        # về home
        self.h.do("combo gui space"); time.sleep(1.5)    # mở Spotlight
        state, seen = "unreadable", ""
        for i in range(tries):
            for kind, probe, mangled in self.KB_PROBES:
                self.h.do("combo cmd a"); time.sleep(0.5); self.h.key("back"); time.sleep(0.8)   # xoá ô
                self.h.type(probe); time.sleep(1.6)       # iPhone hiện chữ chậm hơn lúc board báo gõ xong
                for look in range(3):                     # chưa đọc ra thì nhìn lại (chữ còn đang hiện dần)
                    texts = self._typed_texts(self.e.screenshot())
                    seen = next((t for t in texts if t), "")
                    state = self.keyboard_state(probe, mangled, texts)
                    if verbose:
                        print(f"  [{i}] thử {kind}: gõ {probe!r} → đọc được {[t[:44] for t in texts]!r} → {state}")
                    if state != "unreadable":
                        break
                    time.sleep(1.0)
                if state != "ok":
                    break
            self.h.do("combo cmd a"); time.sleep(0.5); self.h.key("back"); time.sleep(0.4)   # xoá lại
            if state == "ok":
                break
            if state == "ime":                            # chắc chắn đang ở bộ gõ tiếng Việt → đổi rồi thử lại
                self.h.do("combo ctrl space"); time.sleep(1.2)
            else:                                         # không đọc được: mở lại Spotlight cho chắc, KHÔNG đổi bộ gõ
                self.h.do("combo gui h"); time.sleep(1.0)
                self.h.do("combo gui space"); time.sleep(1.5)
        self.h.do("combo gui h")
        self.kb_reason = "" if state == "ok" else state
        return state == "ok", seen

    def shot(self, path: str):
        return self.e.save(path)

    def close(self):
        self.h.close()


if __name__ == "__main__":
    # Dùng: python app/nav.py <udid> <ax> <ay> [out.png] [cổng]   (cổng: /dev/cu.usbserial-… trên Mac, COM3… trên Windows; bỏ trống = tự dò)
    udid = sys.argv[1]
    ax = int(sys.argv[2]); ay = int(sys.argv[3])
    out = sys.argv[4] if len(sys.argv) > 4 else "shots/nav.png"
    n = Nav(sys.argv[5] if len(sys.argv) > 5 else None, udid)        # None → Hands tự dò cổng board (hands.find_port)
    print(f"tap_move({ax},{ay}) ->", n.tap_move(ax, ay))
    time.sleep(0.5)
    n.shot(out)
    n.close()
    print("chụp", out)
