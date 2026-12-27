#!/usr/bin/env python3
"""
yenmark.py — trả lại dấu «¥» mà RapidOCR (Windows / Linux) làm mất ở dòng giá tiền Yên. Chỉ ocr._rapid_raw gọi tệp này.

Vì sao mất dấu (đo 2026-12-27 trên hai ảnh cửa hàng thật, 1334×750): bước DÒ KHUNG đúng — khung của «¥120» trùm cả dấu; bước NHẬN CHỮ hỏng: mô
hình chữ Latin (latin_PP-OCRv3_rec_mobile) chỉ có 187 ký tự, KHÔNG có «¥», «￥», «円» → nó không thể viết ra dấu đó dù ảnh to / rõ tới đâu,
nên bỏ luôn và trả «120». Phóng ảnh hay nới khung không giúp được gì; phải hỏi một nguồn khác biết dấu «¥».

Dấu «¥» chỉ được thêm khi CHÍNH ẢNH đó có đủ HAI bằng chứng độc lập, thiếu một là giữ nguyên con số trần (= «đọc không rõ», không mua):
  1. HÌNH (glyph): nét đứng ngay trước chữ số đầu có dáng «¥» — hai nhánh chữ V tách nhau ở đỉnh, một chân ở giữa, ĐÚNG HAI gạch ngang ló ra cả
     hai bên chân ở cùng độ cao, cao bằng chữ số, bên trái nó trống. Bên phải con số cũng phải trống khoảng một chữ số và trong dòng không có khe rộng
     bất thường: bước dò khung có lúc hụt chữ số cuối, khi đó CẢ HAI mô hình cùng đọc thiếu («¥1160» → «¥116») nên chỉ hình phát hiện được. Rẻ (vài
     ms mỗi con số, không chạy mô hình) → màn hình không có «¥» không tốn thêm gì.
  2. CHỮ (Reader): mô hình thứ hai (PP-OCRv6 small — đi kèm sẵn trong gói rapidocr đã ghim, từ điển có «¥») đọc lại đúng mảnh ảnh của dòng và
     phải ra ĐÚNG «¥» + con số mà mô hình Latin đã đọc, từng ký tự kể cả dấu phẩy nghìn; cắt bỏ nét ở bước 1 rồi đọc lại thì phải ra đúng con số
     trần (dấu nằm đúng chỗ đó). Số tiền vì thế được HAI mô hình cùng đọc ra.
Không bằng chứng nào đủ một mình: đo trên ảnh dựng, mô hình thứ hai đọc «Ұ» (một gạch) thành «¥» gần như mọi lần, «₮» / «Ɏ» vài phần mười; còn hình
thì không đọc được con số. Chữ «円» đứng sau số KHÔNG được nhận: game và App Store viết «¥», chưa có ảnh thật nào có «円». Không bao giờ suy ra loại tiền từ ví / đơn / việc «không thấy ký hiệu nào».

GIỚI HẠN đã biết: một chữ số bị che một phần / bị biểu tượng đè lên mà hai mô hình cùng đoán ra một chữ số khác (hay cùng bỏ qua), hoặc hai con số đứng
gần nhau như hai chữ số thường, thì không phát hiện được. Khi đó còn các chốt phía sau (giá phải trùng đúng giá gói, hai mô tả ô cùng khớp).

Tệp này không quyết định gì về giá: dòng trả ra là «¥120» như bộ đọc của macOS vẫn trả, mọi chốt (money.Price, cùng ô, chạm mép, hai mô tả ô…)
giữ nguyên. «¥» trần được hiểu là JPY như trước giờ (money.TOKENS); «CN¥120» không được nhận (bên trái dấu không trống).
"""
from __future__ import annotations
import os, re, threading, time

MODEL = "PP-OCRv6_rec_small.onnx"        # nằm trong chính gói pip rapidocr==3.10.0 (requirements-windows.txt) — không bao giờ tải về
# con số trần viết đúng luật tiền Yên (không phần lẻ): «120», «1160», «1,160», «12,000»
NUMBER = re.compile(r"[1-9]\d{0,6}|[1-9]\d{0,2}(?:,\d{3}){1,2}")
# mô hình Latin gặp «¥» thường bỏ luôn, có lúc viết đại một chữ cái gần giống («Y120», «X120» — đo trên ảnh dựng). Chữ đó cũng phải qua đủ hai
# bằng chứng dưới đây («Y120» thật thì hình không có hai gạch → giữ nguyên). KHÔNG nhận khi nó viết ra chữ SỐ («4590»): số tiền không rõ.
STAND_INS = ("Y", "X", "V")
MIN_CONF = 0.80                          # độ chắc tối thiểu của RIÊNG dấu «¥» (xem Reader.read)
RETRY_SECS = 60.0        # nạp mô hình thứ hai hỏng → chừng này giây sau mới thử lại (như ocr.RETRY_SECS)

K = 4                    # phóng mảnh ảnh trước khi đo nét (giá trên iPhone 8 chỉ cao ~22 px)
N = 48                   # dáng chữ được đo trên lưới N×N
MIN_H = 11               # chữ số thấp hơn chừng này (px ảnh gốc) thì hai gạch của «¥» không còn tách nhau → không đo
# Các khoảng cách dưới đây tính theo chiều cao chữ số. Giá thật (phông game + 26 phông Windows, 22–40 px): khe sau dấu ≤ 0,28; khe giữa hai nét của
# con số ≤ 0,45 (chỉ phông đơn cách như Courier rộng hơn). Mất một chữ số, hay hai con số đứng cạnh nhau, thì khe rộng hơn thế.
MARK_GAP = 0.40          # khe rộng nhất giữa dấu và chữ số đầu
DIGIT_GAP = 0.50         # khe rộng nhất giữa hai nét liền nhau của con số
RIGHT = 0.75             # bên phải chữ số cuối phải trống chừng này (khoảng một chữ số) — đo trên 24 ô gói thật: chữ gần nhất cách giá hơn 10 lần thế
RIGHT_SEEN = 0.30        # …và ít nhất chừng này phải còn nằm trong ảnh (giá bị mép ảnh cắt thì không biết còn chữ số nào)
FAINT = 0.03             # bên phải: một cột NGẢ VỀ MÀU CHỮ trung bình từ chừng này là còn chữ số mờ dần / bị che (nền trống, JPEG 20–95: 99% dưới 0,021)


def _ink(crop, end=None):
    """Mảnh ảnh BGR → (S, T) của từng điểm, None khi quá mờ. S = độ «có mực» 0…1: khác màu nền tới đâu (chữ sáng nền tối hay ngược lại đều được).
    T = ngả về màu chữ tới đâu, CÓ DẤU: vết nén ảnh lệch cả hai phía nên trung bình một cột gần 0, còn nét chữ mờ thì không. Màu nền, màu chữ lấy từ
    các cột trước `end` (khung chữ) — thứ nằm ngoài khung không làm nét chữ thành nhạt đi."""
    import numpy as np
    c = crop.astype(np.float32)
    if c.ndim == 2:
        c = c[:, :, None]
    c = c[:, :, :3]
    bg = np.median(c[:, :end].reshape(-1, c.shape[2]), axis=0)
    d = np.abs(c - bg).max(axis=2)
    top = float(np.percentile(d[:, :end], 97))
    if top < 60:
        return None
    fg = c[:, :end][d[:, :end] >= 0.8 * top].mean(axis=0) - bg
    return np.clip(d / top, 0, 1), (c - bg) @ fg / max(1.0, float(fg @ fg))


def _bars(p) -> list:
    """Độ cao (giữa nét) các gạch ngang trong hồ sơ dọc `p` của một dải cột bên cạnh chân chữ: các quãng đậm TÁCH HẲN nhau, bỏ quãng của nhánh
    chữ V ở nửa trên. Hai gạch nhoè dính nhau, hay gạch dính vào nhánh → chỉ còn một quãng (không đếm thành hai)."""
    top = float(p.max())
    if top < 0.5:                                        # chỉ có vết nhoè / vết nén ảnh, không phải nét chữ
        return []
    out, i = [], 0
    while i < N:
        j = i
        while j < N and p[j] >= 0.5 * top:
            j += 1
        if j > i and (i + j - 1) / 2.0 >= 14:
            out.append((i + j - 1) / 2.0)
        i = max(j, i + 1)
    return out


def _yen_shape(G) -> bool:
    """Lưới N×N của MỘT dấu (đã cắt sát nét) có dáng «¥» không. Mỗi điều loại một nhóm dấu khác (đo trên phông Windows + ảnh thật)."""
    import numpy as np
    top, bot = G[3:9].mean(axis=0), G[N - 4:N].mean(axis=0)
    if top[19:29].min() > 0.35 or top[:18].max() < 0.5 or top[30:].max() < 0.5:
        return False                                     # đỉnh phải là hai nhánh tách nhau: loại ₮ T $ € £ F 千 đồng xu
    foot = np.where(bot >= 0.5)[0]
    if not len(foot) or (foot[-1] - foot[0] + 1) > 0.42 * N or abs((foot[-1] + foot[0]) / 2.0 / N - 0.5) > 0.1 \
            or bot[:9].mean() > 0.25 or bot[-9:].mean() > 0.25:
        return False                                     # chân phải là MỘT nét ở giữa: loại ₩ W X £ € H
    for c in (3, 6):                                     # dải cột sát mép dấu; phông có gạch ngắn thì dải lùi vào trong một chút
        a, b = _bars(G[:, c:c + 8].mean(axis=1)), _bars(G[:, N - c - 8:N - c].mean(axis=1))
        # đúng HAI gạch mỗi bên — loại Y V (không gạch), Ұ Ɏ (một gạch); gạch NẰM NGANG (hai bên cùng độ cao), cách nhau vừa phải
        if len(a) == 2 and len(b) == 2 and all(abs(i - j) <= 3 for i, j in zip(a, b)) and 6 <= a[1] - a[0] <= 18:
            return True
    return False


def glyph(img, box):
    """Dòng số nằm ở `box` (x0, y0, x1, y1) của ảnh BGR `img`: ngay trước chữ số đầu có nét dáng «¥» không? Trả (hộp của dấu đó, cột x cuối của quãng
    đã thấy là TRỐNG bên phải con số) theo pixel ảnh `img`; None nếu không thấy / không chắc: mờ, nhỏ quá, dính nét khác, bị mép ảnh cắt, bên trái
    còn ký hiệu khác, bên phải còn nét (khung dò có thể đã bỏ sót chữ số cuối), trong dòng có khe rộng bằng một chữ số."""
    import cv2
    import numpy as np
    x0, y0, x1, y1 = (int(v) for v in box)
    h, W = y1 - y0, img.shape[1]
    if h < MIN_H or x1 - x0 < h * 0.5:
        return None
    a, b = max(0, x0 - int(0.6 * h)), min(W, x1 + 2)
    ink = _ink(img[y0:y1, a:min(W, x1 + int(1.6 * h))], b - a)
    if ink is None:
        return None
    S, T = ink
    S = np.clip(cv2.resize(S, None, fx=K, fy=K, interpolation=cv2.INTER_CUBIC), 0, 1)
    dark = S.max(axis=0) >= 0.5
    cols = np.where(dark[:(b - a) * K])[0]
    cols = cols[cols >= (x0 - a) * K - int(0.12 * h * K)]
    if not len(cols):
        return None
    # chữ số CUỐI (luôn là một chữ số, không phải dấu phẩy) cho độ cao của cả dòng: đỉnh t, chân u; khung cắt ngang chữ số đó thì lấy cả phần bên ngoài
    s, r = int(cols[0]), int(cols[-1])
    e = r + 1
    while e < len(dark) and dark[e]:
        e += 1
    while r > 0 and dark[r - 1]:
        r -= 1
    rows = np.where(S[:, r:e].max(axis=1) >= 0.5)[0]
    t, u = int(rows[0]), int(rows[-1]) + 1
    H = u - t
    if H < MIN_H * K:
        return None
    # bên trái dấu phải TRỐNG một quãng: loại «CN¥120», «-¥120», đồng xu đứng sát, và dấu nằm sát mép ảnh (có thể bị cắt)
    if s < int(0.3 * H) or S[t:u, s - int(0.3 * H):s - int(0.08 * H)].max() >= 0.35:
        return None
    # bên phải chữ số cuối cũng phải TRỐNG khoảng một chữ số, kể cả nét mờ: khung dò hụt thì hai mô hình cùng đọc thiếu («¥1160» → «¥116»). Bỏ qua
    # quầng nhoè sát chữ số cuối
    beg, end = e + int(0.15 * H), max(e + int(RIGHT * H), (b - a) * K)
    if e + int(RIGHT_SEEN * H) > S.shape[1] or S[t:u, beg:end].max() >= 0.35 \
            or T[t // K:-(-u // K), -(-beg // K):-(-end // K)].mean(axis=0).max() >= FAINT:
        return None
    # khe giữa dấu và chữ số đầu: cột ít mực nhất trong khoảng bề rộng có thể có của dấu
    lo, hi = s + int(0.45 * H), min(e, s + int(1.08 * H))
    prof = S[t:u, lo:hi].mean(axis=0)
    if not len(prof) or prof.min() > 0.22:
        return None
    g = lo + int(np.argmax(prof <= prof.min() + 0.02))
    if S[t + int(0.3 * H):t + int(0.8 * H), g].max() >= 0.5:
        return None                                      # có nét chạy ngang qua khe: giá bị gạch bỏ / dính nét
    G = S[:, s:g]
    rr = np.where(G.max(axis=1) >= 0.5)[0]
    if not len(rr) or max(abs(int(rr[0]) - t), abs(int(rr[-1]) + 1 - u)) > 0.14 * min(H, int(rr[-1]) + 1 - int(rr[0])):
        return None                                      # dấu phải cao bằng chữ số cuối (biểu tượng đè lên chữ số cuối thì «chữ số» đó cao hơn dấu)
    G = G[rr[0]:rr[-1] + 1]
    cc = np.where(G.max(axis=0) >= 0.5)[0]
    G = G[:, cc[0]:cc[-1] + 1]
    if not 0.5 <= G.shape[1] / float(G.shape[0]) <= 1.1:
        return None
    if not _yen_shape(cv2.resize(G, (N, N), interpolation=cv2.INTER_AREA)):
        return None
    # khe giữa các nét còn lại (dấu, từng chữ số, dấu phẩy): rộng bất thường = mất một chữ số («¥12000» → «¥ 2000»), hay hai con số bị đọc gộp («¥110 5»)
    lit = np.where(dark[g:e])[0] + g
    if lit[0] - (s + int(cc[-1]) + 1) > MARK_GAP * H or np.diff(lit).max(initial=0) - 1 > DIGIT_GAP * H:
        return None
    return (a + s // K, y0 + int(rr[0]) // K, a + (s + int(cc[-1])) // K + 1, y0 + int(rr[-1]) // K + 1), min(W, a + end // K)


def _text(e) -> str:
    """Lỗi `e` thành một câu cho người vận hành (lỗi do chính tệp này nêu ra thì đã là một câu, không cần tên loại lỗi)."""
    return str(e) if isinstance(e, (RuntimeError, FileNotFoundError)) and str(e) else ("%s: %s" % (type(e).__name__, e)).rstrip(": ")


def _missing() -> str:
    return "thiếu tệp mô hình %s của gói rapidocr" % MODEL


def _model_path() -> str:
    """Đường dẫn mô hình thứ hai; không có tệp → FileNotFoundError. Phải hỏi TRƯỚC khi dựng bộ đọc: rapidocr thiếu tệp thì tự tải từ mạng."""
    import importlib.util
    spec = importlib.util.find_spec("rapidocr")          # không nạp gói: trang Hệ thống cũng hỏi hàm này
    path = os.path.join(os.path.dirname(spec.origin), "models", MODEL) if spec and spec.origin else ""
    if not os.path.isfile(path):
        raise FileNotFoundError(_missing())
    return path


class Reader:
    """Mô hình đọc chữ thứ hai (từ điển có «¥»), chỉ nạp khi lần đầu có dòng qua được phép kiểm hình. Thiếu tệp mô hình / nạp hỏng / từ điển
    không có «¥» → `error` có lý do, mọi lần đọc ném lỗi đó (restore giữ con số trần như trước — không mua), RETRY_SECS giây sau mới thử nạp lại;
    KHÔNG bao giờ tải gì từ mạng."""

    def __init__(self):
        self._rec, self.error, self._retry_at = None, "", 0.0
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._rec is not None or time.monotonic() < self._retry_at:
                return self._rec
            try:
                path = _model_path()
                from rapidocr.ch_ppocr_rec import TextRecognizer
                from rapidocr.main import DEFAULT_CFG_PATH
                from rapidocr.utils.parse_parameters import ParseParams
                cfg = ParseParams.load(DEFAULT_CFG_PATH)
                cfg.Rec.engine_cfg = cfg.EngineConfig[cfg.Rec.engine_type.value]
                cfg.Rec.engine_cfg.intra_op_num_threads = 2      # mảnh ảnh bé: nhiều nhân hơn không nhanh thêm, chỉ giành CPU của máy khác
                cfg.Rec.font_path, cfg.Rec.model_path = None, path
                rec = TextRecognizer(cfg.Rec)
                if "¥" not in rec.postprocess_op.character:
                    raise RuntimeError("từ điển của %s không có «¥»" % MODEL)
                self._rec, self.error = rec, ""
            except Exception as e:
                self.error, self._retry_at = _text(e), time.monotonic() + RETRY_SECS
            return self._rec

    def read(self, crops) -> list:
        """[(chữ, độ chắc)] của các mảnh ảnh một dòng; độ chắc = cận dưới của ký tự KÉM chắc nhất. Không có mô hình → RuntimeError nêu lý do."""
        rec = self._load()
        if rec is None:
            raise RuntimeError(self.error)
        from rapidocr.ch_ppocr_rec import TextRecInput
        res = rec(TextRecInput(img=list(crops), return_word_box=False))
        # mô hình cho độ chắc TRUNG BÌNH cả dòng; mỗi ký tự ≤ 1 → ký tự kém nhất (gần như luôn là «¥») ≥ n × trung bình − (n − 1)
        return [(str(t or ""), len(t or "") * float(c or 0.0) - (len(t or "") - 1)) for t, c in zip(res.txts, res.scores)]


_reader = Reader()

# Hỏng ở đây thì không mua nhầm, nhưng đơn tiền Yên nào cũng treo ở bước tìm gói → người vận hành phải thấy LÝ DO: một dòng nhật ký (on_error) và
# mục «Bộ đọc chữ» của trang Hệ thống (problem).
on_error = None          # app (gui.py) đặt: hàm(câu) ghi một dòng nhật ký. Gọi trong khoá của RapidOCR → không được chờ gì
SAY_SECS = 1800.0        # còn hỏng thì chừng này giây mới ghi lại một dòng (mỗi màn hình đọc lại là một lần hỏng)
_fault = {"why": "", "at": 0.0, "said": None}


def _fail(e):
    _fault["why"], _fault["at"] = _text(e), time.time()
    now = time.monotonic()
    if on_error is not None and (_fault["said"] is None or now - _fault["said"] >= SAY_SECS):
        _fault["said"] = now
        try:
            on_error("Không nhận được dấu «¥» trước giá tiền Yên (%s) — máy có ví tiền Yên không tìm được gói, đơn sẽ treo" % _fault["why"])
        except Exception:                                # ghi nhật ký hỏng thì lần đọc màn hình vẫn phải ra kết quả
            pass


def problem() -> str:
    """Vì sao lúc này không trả lại được dấu «¥»; "" = chưa thấy gì hỏng. Không nạp mô hình (trang Hệ thống hỏi mỗi lần mở)."""
    try:
        _model_path()
    except Exception as e:
        return _text(e)
    why = _fault["why"]
    return "" if not why or why == _missing() else "%s, lúc %s" % (why, time.strftime("%H:%M", time.localtime(_fault["at"])))      # (vừa bù tệp thiếu → hết lỗi)


def restore(rows, img):
    """Các dòng RapidOCR đọc thô (`text`, `raw`, `conf`, `box`, `cboxes`) của ảnh `img`: dòng là con số trần mà ảnh có đủ hai bằng chứng «¥» ngay
    trước nó → đổi (tại chỗ) thành «¥» + con số. Mọi dòng khác giữ nguyên. Gọi trong khoá của RapidOCR (dùng chung bộ onnxruntime)."""
    read = failed = False
    for r in rows:
        num = r["text"][1:] if r["text"][:1] in STAND_INS else r["text"]
        if not NUMBER.fullmatch(num):
            continue
        try:
            hit = glyph(img, r["box"])
            if hit is None:
                continue
            q, end = hit                                 # `end`: mô hình thứ hai cũng nhìn thấy quãng trống bên phải con số
            x0, y0, x1, y1 = r["box"]
            pad = (q[3] - q[1]) // 2                     # giữ quãng trống bên trái: còn ký hiệu nào khác ở đó thì mô hình cũng phải đọc ra
            (txt, conf), (rest, _) = _reader.read([img[y0:y1, max(0, min(x0, q[0] - pad)):end], img[y0:y1, q[2]:end]])
            read = True
        except Exception as e:                           # bước THÊM này hỏng thì giữ kết quả của bộ đọc chính, không làm hỏng cả lần đọc
            failed = True
            _fail(e)
            continue
        # cả dòng: đúng «¥» + con số; dòng đã CẮT BỎ nét mà phép kiểm hình chỉ ra: đúng con số trần (dấu nằm đúng ở nét đó, không còn dấu nào khác —
        # mô hình đọc gộp hai dấu liền nhau «¥¥70» thành một)
        if txt.replace("￥", "¥") != "¥" + num or conf < MIN_CONF or rest != num:
            continue
        if r.get("cboxes"):                              # hộp từng ký tự (ocr._rapid_range): đúng một hộp cho mỗi ký tự của dòng mới
            r["cboxes"] = [q] + list(r["cboxes"])[-len(num):]
        r["text"] = r["raw"] = "¥" + num
        r["box"] = (min(x0, q[0]), y0, x1, y1)
        r["conf"] = min(r["conf"], conf)
    if read and not failed:
        _fault["why"] = ""                               # đọc lại được rồi
    return rows
