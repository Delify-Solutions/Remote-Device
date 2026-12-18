#!/usr/bin/env python3
"""
Dựng lại các tệp shop-NN.json (chữ OCR của 7 ảnh cửa hàng eFootball thật, iPhone 8 ngang, ¥) từ ảnh chụp gốc — ảnh gốc KHÔNG nằm trong repo
(thư mục shots/ bị .gitignore: ảnh có thể lộ tài khoản). Chỉ giữ {text, x, y, w, h} của từng dòng và kích thước ảnh; bỏ mọi dòng trông như
định danh (email, mã người chơi dạng ABCD-1234-…, dãy số dài).

    python app/tests/fixtures/efootball-shop-jpy/regen.py shots/efootball-shop-jpy-20261217

Lưu ý: kết quả phụ thuộc bộ đọc chữ (Apple Vision / RapidOCR / tesseract) — dựng lại bằng bộ khác có thể làm lệch vài dòng; chạy lại
app/tests/test_cards.py sau khi dựng và xem kỹ phần khác (git diff) trước khi commit.
"""
from __future__ import annotations
import glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.abspath(os.path.join(HERE, "..", "..", "..")))      # thư mục app/

_PRIVATE = [
    re.compile(r"[^\s@]+@[^\s@]+\.[a-z]{2,}", re.I),                            # email
    re.compile(r"\b[A-Z]{4}-[A-Z0-9]{4}(-[A-Z0-9]{3,4})*\b"),                    # mã người chơi / tài khoản game
    re.compile(r"\d{7,}"),                                                       # dãy số dài (mã khách, số điện thoại…)
]


def private(text: str) -> bool:
    return any(p.search(str(text or "")) for p in _PRIVATE)


def main(src: str) -> int:
    import cv2
    import ocr
    files = sorted(glob.glob(os.path.join(src, "shop-*.png")))
    if not files:
        print("không thấy ảnh shop-*.png trong %s" % src)
        return 1
    for f in files:
        img = cv2.imread(f)
        if img is None:
            print("không đọc được ảnh %s" % f)
            return 1
        H, W = img.shape[:2]
        rows = [{k: (r[k] if k == "text" else float(r[k])) for k in ("text", "x", "y", "w", "h")} for r in ocr.lines(img)]
        kept = [r for r in rows if not private(r["text"])]
        out = os.path.join(HERE, os.path.splitext(os.path.basename(f))[0] + ".json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"size": [W, H], "lines": kept}, fh, ensure_ascii=False, indent=1)
        print("%s: %d dòng (bỏ %d dòng trông như định danh) → %s" % (os.path.basename(f), len(kept), len(rows) - len(kept), os.path.basename(out)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else os.path.join("shots", "efootball-shop-jpy-20261217")))
