# -*- coding: utf-8 -*-
"""Vá DỮ LIỆU kịch bản đang dùng trên máy đã cài (app\\data\\groups.json — ipf_update.py không đụng app\\data) cho khớp
app/defaults/groups.json (2026-12-21), trong mọi kịch bản NHẬN ĐƠN:
  1. Bước cuối chặng «Vào danh sách gói»: `wait_text «Product Details»` → «Terms of Use» (banner gói «Limited Draw» cũng có nút «Product
     Details» → bước chờ qua nhầm khi banner che trang coin; «Terms of Use» chỉ có ở đầu trang danh sách coin).
  2. Ảnh bằng chứng của đơn (trường `shot`, tool từ bản có app/money.py): bước «nếu thấy To Title Screen» (chặng vào gói) → `shot: login`;
     bước bấm nút tròn (665, 645) của màn tiêu đề → `shot: game`; trường hợp «You're all set» của bước mua cuối → thêm chữ iOS tiếng Việt
     «Bạn Đã Hoàn Tất» + `shot: store`. Chỉ thêm khi bước đó CHƯA có `shot` (chạy lại không đổi gì).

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
NOTE_LOGIN = ("hộp «Data Transferred — You can transfer your data N more times» sau khi đăng nhập: chụp làm ảnh «đăng nhập thành công» "
              "của đơn (tool đọc số lượt còn lại) rồi bấm")
NOTE_GAME = "nút tròn giữa màn tiêu đề (vào game): chụp màn tiêu đề (có User ID) làm ảnh «vào game» của đơn rồi bấm"
NOTE_STORE = ("hộp App Store «Your purchase was successful» (iOS tiếng Việt: «Giao dịch mua của bạn đã thành công»): chụp làm ảnh xác nhận "
              "mua của đơn rồi bấm OK")
STORE_TEXT = "You're all set|Bạn Đã Hoàn Tất"
n = 0


def shot(st, kind, note, name, where):
    """Thêm `shot` (+ ghi chú nếu bước chưa có) cho bước / trường hợp `st`; đã có `shot` thì thôi. Trả 1 nếu đã sửa."""
    if st.get("shot"):
        print("da co roi:", name, "|", where, "shot", st.get("shot"))
        return 0
    st["shot"] = kind
    if not st.get("note"):
        st["note"] = note
    print("sua:", name, "|", where, "-> shot", kind)
    return 1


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
            elif st.get("type") == "tap_if" and st.get("text") == "To Title Screen" and not st.get("cases"):
                n += shot(st, "login", NOTE_LOGIN, name, "nav buoc %d" % (k + 1))
            elif st.get("type") == "tap" and st.get("x") == 665 and st.get("y") == 645:
                n += shot(st, "game", NOTE_GAME, name, "nav buoc %d" % (k + 1))
        for k, st in enumerate(steps.get("purchase") or []):
            for c in (st.get("cases") or []) if st.get("type") == "tap_if" and isinstance(st.get("cases"), list) else []:
                if not isinstance(c, dict) or str(c.get("text") or "").split("|")[0] != "You're all set":
                    continue
                if c.get("text") != STORE_TEXT and "Bạn Đã Hoàn Tất" not in str(c.get("text")):
                    c["text"] = STORE_TEXT
                    n += 1
                    print("sua:", name, "| mua buoc", k + 1, "-> them chu iOS tieng Viet")
                n += shot(c, "store", NOTE_STORE, name, "mua buoc %d «You're all set»" % (k + 1))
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
