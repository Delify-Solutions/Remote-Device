# -*- coding: utf-8 -*-
"""Vá DỮ LIỆU kịch bản đang dùng trên máy đã cài (app\\data\\groups.json — ipf_update.py không đụng app\\data) cho khớp
app/defaults/groups.json (2026-12-21), trong mọi kịch bản NHẬN ĐƠN:
  1. Bước cuối chặng «Vào danh sách gói»: `wait_text «Product Details»` → «Terms of Use» (banner gói «Limited Draw» cũng có nút «Product
     Details» → bước chờ qua nhầm khi banner che trang coin; «Terms of Use» chỉ có ở đầu trang danh sách coin).

    python ipf_patch_data.py <đường dẫn groups.json> [--dry]

CHỈ chạy khi app ĐÃ ĐÓNG (app đọc / ghi tệp này lúc chạy). Chạy lại nhiều lần không sao (đã vá rồi thì báo «da co roi», không ghi).
Ghi qua tệp tạm rồi thay (không để tệp dở dang); sao lưu bản cũ thành groups.json.bak-data-<giờ>.
"""
import json, os, shutil, sys, tempfile, time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
p = sys.argv[1]
dry = "--dry" in sys.argv
with open(p, encoding="utf-8-sig") as f:
    d = json.load(f)
NOTE_TERMS = "chữ ở đầu trang danh sách coin — KHÔNG dùng «Product Details»: banner gói («Limited Draw») cũng có nút «Product Details»"
n = 0


groups = d if isinstance(d, list) else d.get("groups", [])
for g in groups:
    for s in g.get("scripts", []):
        steps = (s.get("orders") or {}).get("steps") or {}
        name = "%s / %s" % (g.get("name"), s.get("name"))
        for k, st in enumerate(steps.get("nav") or []):
            if st.get("type") == "wait_text" and st.get("text") == "Product Details":
                st["text"], st["note"] = "Terms of Use", NOTE_TERMS
                n += 1
                print("sua:", name, "| nav buoc", k + 1)
            elif st.get("type") == "wait_text" and st.get("text") == "Terms of Use":
                print("da co roi:", name, "| nav buoc", k + 1)
print("so cho sua:", n)
if n and not dry:
    bk = p + ".bak-data-" + time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(p, bk)
    fd, tmp = tempfile.mkstemp(prefix=".groups-", suffix=".json", dir=os.path.dirname(os.path.abspath(p)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    print("sao luu:", os.path.basename(bk))
