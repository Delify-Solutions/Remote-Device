# -*- coding: utf-8 -*-
"""Vá DỮ LIỆU kịch bản đang dùng trên máy đã cài (app\\data\\groups.json — ipf_update.py không đụng app\\data):
bước cuối chặng «Vào danh sách gói» `wait_text «Product Details»` → «Terms of Use».
Vì sao: banner gói («Limited Draw») cũng có nút «Product Details» → bước chờ qua nhầm khi banner che trang coin; «Terms of Use» chỉ có ở đầu
trang danh sách coin (khớp app/defaults/groups.json từ commit đổi bước này).

    python ipf_terms.py <đường dẫn groups.json> [--dry]

CHỈ chạy khi app ĐÃ ĐÓNG (app đọc / ghi tệp này lúc chạy). Chạy lại nhiều lần không sao (đã đổi rồi thì báo «da co roi», không ghi).
Ghi qua tệp tạm rồi thay (không để tệp dở dang); sao lưu bản cũ thành groups.json.bak-terms-<giờ>.
"""
import json, os, shutil, sys, tempfile, time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
p = sys.argv[1]
dry = "--dry" in sys.argv
with open(p, encoding="utf-8-sig") as f:
    d = json.load(f)
NOTE = "chữ ở đầu trang danh sách coin — KHÔNG dùng «Product Details»: banner gói («Limited Draw») cũng có nút «Product Details»"
n = 0
groups = d if isinstance(d, list) else d.get("groups", [])
for g in groups:
    for s in g.get("scripts", []):
        nav = ((s.get("orders") or {}).get("steps") or {}).get("nav")
        if not nav:
            continue
        for k, st in enumerate(nav):
            if st.get("type") == "wait_text" and st.get("text") == "Product Details":
                st["text"] = "Terms of Use"
                st["note"] = NOTE
                n += 1
                print("sua:", g.get("name"), "/", s.get("name"), "| buoc", k + 1)
            elif st.get("type") == "wait_text" and st.get("text") == "Terms of Use":
                print("da co roi:", g.get("name"), "/", s.get("name"), "| buoc", k + 1)
print("so buoc sua:", n)
if n and not dry:
    bk = p + ".bak-terms-" + time.strftime("%Y%m%d-%H%M%S")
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
