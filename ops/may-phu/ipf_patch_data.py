# -*- coding: utf-8 -*-
"""!!! LÙI CODE = LÙI CẢ DỮ LIỆU. Lùi tool về bản TRƯỚC stepexec.stage_on / case_repeat (≤ 1ecda70) thì PHẢI khôi phục groups.json từ
groups.json.bak-data-<giờ> CÙNG LÚC (app đã đóng). Dữ liệu mới (mục 7–8) chạy trên code cũ:
  (a) luật «OK» thành luật luôn bật thường (bấm «OK» cả ở đoạn mở game, trước khi gõ tài khoản);
  (b) đơn nhiều gói dừng sau gói 1 → đối soát (luật «Purchase Successful» có `before_buy` chặn gói sau);
  (c) đơn treo rồi «Tiếp tục»: bản cũ TỰ ĐÓNG hộp «Purchase Successful» rồi mua tiếp — mua HAI lần nếu người vận hành đã mua tay.

Vá DỮ LIỆU kịch bản đang dùng trên máy đã cài (app\\data\\groups.json — ipf_update.py không đụng app\\data) cho khớp
app/defaults/groups.json (2026-12-21), trong mọi kịch bản NHẬN ĐƠN:
  1. Bước cuối chặng «Vào danh sách gói»: `wait_text «Product Details»` → «Terms of Use» (banner gói «Limited Draw» cũng có nút «Product
     Details» → bước chờ qua nhầm khi banner che trang coin; «Terms of Use» chỉ có ở đầu trang danh sách coin).
  2. Ảnh bằng chứng của đơn (trường `shot`, tool từ bản có app/money.py): bước «nếu thấy To Title Screen» (chặng vào gói) → `shot: login`;
     bước bấm nút tròn (665, 645) của màn tiêu đề → `shot: game`; trường hợp «You're all set» của bước mua cuối → thêm chữ iOS tiếng Việt
     «Bạn Đã Hoàn Tất» + `shot: store`. Chỉ thêm khi bước đó CHƯA có `shot` (chạy lại không đổi gì).
  3. (2026-12-22, đơn thật 74) Hộp «Previous Match Abandoned» («Unable to return to match. You have been handed a loss.» — khách đang đá dở
     trên máy của họ) → bấm «OK»: thêm trường hợp vào bước «nếu thấy chữ…» chờ màn tiêu đề (until «Konami Digital Entertainment») và bước chờ
     «Shop» của chặng vào gói (luật luôn bật KHÔNG chạy trong chặng này), và thêm luật luôn bật cùng chữ (đoạn mở game). Đã có thì thôi.
  4. (2026-12-22, chủ dự án chốt) Hộp «Purpose of Data Processing for Digital Advertising»: lướt lên trong hộp tới cuối, TÍCH ô bên trái
     «I consent to the display of personalized ads.» (nút «Consent» xám tới khi tích; không ăn thì bấm lại tối đa 3 lần) rồi bấm «Consent» →
     trường hợp đó (các bước «nếu thấy chữ…» của chặng vào gói) thành `tap: Consent, scroll: up, scroll_max: 8, check: …, tap_retry: 3`;
     thêm luật luôn bật cùng chữ + cùng cách.
  5. (2026-12-22) Hộp «Show Ad Rewards?» (nút «Don't Show» / «Show»): chủ dự án chốt bấm «Show» → các chỗ «Show Ad Rewards» → «Don't Show»
     của chặng vào gói đổi thành `tap: Show` + `exact: true` (khớp NGUYÊN DÒNG); thêm luật luôn bật cùng chữ có `before_buy: true` (hộp đè lên
     danh sách gói — tool xử lý MỘT lần ngay trước lần chạm mua đầu tiên của đơn).
  6. (2026-12-22, đơn thật 78 — CẦN bản tool có stepexec.sheet_tap) Bước «Purchase» của chặng mua → bước BẢNG MUA: chờ bảng App Store tối
     đa 90 giây, chỉ bấm khi bảng đủ + đứng yên + đúng giá gói, MỐC TIỀN ngay trước cú bấm (`money: true` — lỗi trước đó là thất bại thường),
     chưa thấy hộp mật khẩu mà bảng y nguyên → bấm lại tối đa 2 lần. Bước đã có `sheet` thì thôi; kịch bản đã có bước `money` khác thì KHÔNG
     thêm (báo cảnh báo — sửa tay). GIỮ `timeout: 20` (bản tool cũ bỏ qua các trường mới — lùi code mà không lùi dữ liệu thì bước chạy y như cũ).
  7. (2026-12-23, chủ dự án chốt «vào game hiện cái gì có chữ OK thì cứ bấm» — CẦN bản tool có stepexec.stage_on) Hai luật mới:
     «OK|0K» → bấm «OK» có `in_nav: true` — CHỈ ở chặng vào gói của đơn, xét trước mỗi bước + khi bước hỏng, chỉ dòng mà NGUYÊN DÒNG là OK;
     «Purchase Successful» → bấm «OK» có `before_buy: true` — hộp của lần mua TRƯỚC đè lên danh sách gói, trước lần chạm mua đầu tiên.
     Đừng chạy với bản tool cũ hơn: ở đó cờ `in_nav` bị bỏ qua, «OK» thành luật luôn bật thường (đoạn mở game trước khi gõ tài khoản).
  8. (2026-12-23, đơn thật job #27 — CẦN bản tool có stepexec.case_repeat) Hộp iOS «You're all set» có lúc không nhận cú bấm «OK»: trường hợp
     đó của bước mua cuối thêm `repeat: 7, repeat_gap: 20` (bấm lại khi CÒN thấy hộp, trải ≥ 120 giây). Đặt ở TRƯỜNG HỢP, không ở bước: `repeat`
     của bước áp cho cả «Confirmation» → «Buy» (bấm lặp nút đó có thể mua hai lần). Không dùng phím Enter (đã đo: hộp cùng họ không nhận).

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
ABANDON = "Previous Match Abandoned"
NOTE_ABANDON_TITLE = ("khách đang đá dở trận trên máy của họ: «Unable to return to match. You have been handed a loss.» che màn tiêu đề "
                      "(đơn thật 74, 2026-12-22)")
NOTE_ABANDON_SHOP = "hộp «trận trước bị bỏ» có thể hiện cả sau khi bấm vào game (đơn thật 74, 2026-12-22)"
RULES_MAX = 12          # (khớp store.RULES_MAX)
OK = "OK|0K"            # OCR hay đọc «OK» thành «0K»
OLD_BUY = "Purchase Successful"
STORE_AGAIN = {"repeat": 7, "repeat_gap": 20}       # 7 cú bấm cách nhau ≥ 20 giây = trải ≥ 120 giây, máy nhanh hay chậm cũng vậy
SAR = "Show Ad Rewards"
NOTE_SAR = "hộp «Show Ad Rewards?» (nút «Don't Show» / «Show»): chủ dự án chốt bấm «Show» — khớp NGUYÊN DÒNG («Show» là chuỗi con của «Don't Show»)"
PURPOSE = "Purpose of Data Processing for Digital Advertising"
CHECK = "I consent to the display of personalized"
NOTE_PURPOSE = ("lướt lên trong hộp tới cuối, TÍCH ô bên trái «I consent to the display of personalized ads.» (nút «Consent» xám tới khi tích; "
                "tích không ăn thì bấm lại tối đa `tap_retry` lần) rồi bấm «Consent» — chủ dự án chốt 2026-12-22; không bấm «Refusal»")
PURPOSE_DO = {"tap": "Consent", "scroll": "up", "scroll_max": 8, "check": CHECK, "tap_retry": 3}
NOTE_SHEET = ("nút xanh «Purchase» của bảng mua App Store (iPhone 8: bảng XOAY DỌC ở nửa phải màn hình). Chờ bảng tối đa 90 giây; chỉ bấm "
              "khi bảng đủ («App Store» + nút nguyên dòng + đúng MỘT dòng giá = giá gói) và đứng yên; MỐC TIỀN ngay trước cú bấm (lỗi trước đó = "
              "thất bại thường); bấm xong chưa thấy hộp mật khẩu mà bảng y nguyên sau 8 giây → bấm lại tối đa 2 lần (đơn thật 78, 2026-12-22)")
SHEET_DO = {"type": "tap_text", "text": "Purchase", "timeout": 20, "sheet": "App Store", "price": "{{package.price_text}}", "sheet_wait": 90,
            "confirm": "Sign in with Apple ID|Enter the password for", "confirm_wait": 50, "retry": 2, "retry_after": 8, "money": True,
            "note": NOTE_SHEET}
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
            for c in ([st] if st.get("type") == "tap_if" and not st.get("cases") else
                      [c for c in st.get("cases") or [] if isinstance(c, dict)] if st.get("type") == "tap_if" else []):
                if c.get("text") == SAR and c.get("tap") == "Don't Show":
                    c["tap"], c["exact"] = "Show", True
                    if c is st and "timeout" in st:      # giữ thứ tự khoá như bản mặc định (text, tap, exact, timeout, note)
                        st["timeout"] = st.pop("timeout")
                    c["note"] = NOTE_SAR
                    n += 1
                    print("sua:", name, "| nav buoc", k + 1, "-> «Show Ad Rewards» bam «Show» (nguyen dong)")
                elif c.get("text") == SAR and c.get("tap") == "Show":
                    print("da co roi:", name, "| nav buoc", k + 1, "«Show Ad Rewards» => Show")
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
            for c in st.get("cases") or [] if st.get("type") == "tap_if" and isinstance(st.get("cases"), list) else []:
                if isinstance(c, dict) and c.get("text") == PURPOSE:
                    if all(c.get(kk) == vv for kk, vv in PURPOSE_DO.items()):
                        print("da co roi:", name, "| nav buoc", k + 1, "«Purpose…» luot + tich o + Consent")
                    else:
                        c.pop("note", None)
                        c.update(PURPOSE_DO)
                        c["note"] = NOTE_PURPOSE
                        n += 1
                        print("sua:", name, "| nav buoc", k + 1, "-> «Purpose…» luot len, tich o «I consent…», bam «Consent»")
            if st.get("type") == "tap_if" and isinstance(st.get("cases"), list) and st.get("until") in ("Konami Digital Entertainment", "Shop"):
                if any(isinstance(c, dict) and c.get("text") == ABANDON for c in st["cases"]):
                    print("da co roi:", name, "| nav buoc", k + 1, "«%s»" % ABANDON)
                else:
                    st["cases"].append({"text": ABANDON, "tap": "OK", "exact": True,       # «OK» khớp NGUYÊN DÒNG
                                        "note": NOTE_ABANDON_TITLE if st.get("until") == "Konami Digital Entertainment" else NOTE_ABANDON_SHOP})
                    n += 1
                    print("sua:", name, "| nav buoc", k + 1, "-> them «%s» => OK" % ABANDON)
        if isinstance(s.get("orders"), dict):
            rules = s.setdefault("rules", [])
            if any(isinstance(r, dict) and r.get("text") == ABANDON for r in rules):
                print("da co roi:", name, "| luat «%s»" % ABANDON)
            elif len(rules) >= RULES_MAX:
                print("CANH BAO:", name, "| da du %d luat, KHONG them luat «%s» — them tay" % (RULES_MAX, ABANDON))
            else:
                rules.append({"text": ABANDON, "tap": "OK"})
                n += 1
                print("sua:", name, "| them luat «%s» => OK" % ABANDON)
            pr = next((r for r in rules if isinstance(r, dict) and r.get("text") == PURPOSE), None)
            if pr is not None and all(pr.get(kk) == vv for kk, vv in PURPOSE_DO.items()):
                print("da co roi:", name, "| luat «Purpose…»")
            elif pr is not None:
                pr.update(PURPOSE_DO)
                n += 1
                print("sua:", name, "| luat «Purpose…» -> luot, tich o, bam Consent")
            elif len(rules) >= RULES_MAX:
                print("CANH BAO:", name, "| da du %d luat, KHONG them luat «Purpose…» — them tay" % RULES_MAX)
            else:
                rules.append(dict({"text": PURPOSE}, **PURPOSE_DO))
                n += 1
                print("sua:", name, "| them luat «Purpose…» => luot len, tich o, bam Consent")
            if any(isinstance(r, dict) and r.get("text") == SAR for r in rules):
                print("da co roi:", name, "| luat «Show Ad Rewards»")
            elif len(rules) >= RULES_MAX:
                print("CANH BAO:", name, "| da du %d luat, KHONG them luat «Show Ad Rewards» — them tay" % RULES_MAX)
            else:
                rules.append({"text": SAR, "tap": "Show", "before_buy": True})
                n += 1
                print("sua:", name, "| them luat «Show Ad Rewards» => Show (truoc khi mua)")
            for text, rule, label in ((OLD_BUY, {"tap": OK, "before_buy": True}, "hop mua cu, truoc khi mua"), (OK, {"tap": OK, "in_nav": True}, "chang vao goi, truoc moi buoc")):
                have = next((r for r in rules if isinstance(r, dict) and r.get("text") == text), None)
                if have is not None and all(have.get(kk) == vv for kk, vv in rule.items()):
                    print("da co roi:", name, "| luat «%s»" % text)
                elif have is not None:                       # có luật cùng chữ mà thiếu cờ (vd bản tool cũ lưu lại làm rơi `in_nav`) → đặt lại
                    have.update(rule)
                    n += 1
                    print("sua:", name, "| luat «%s» -> %s" % (text, label))
                elif len(rules) >= RULES_MAX:
                    print("CANH BAO:", name, "| da du %d luat, KHONG them luat «%s» — them tay" % (RULES_MAX, text))
                else:
                    rules.append(dict({"text": text}, **rule))
                    n += 1
                    print("sua:", name, "| them luat «%s» => OK (%s)" % (text, label))
        buy = steps.get("purchase") or []
        for k, st in enumerate(buy):
            if isinstance(st, dict) and st.get("type") == "tap_text" and st.get("text") == "Purchase":
                if st.get("sheet") and "timeout" not in st:          # bản 7f0d9c1 bỏ `timeout` — thêm lại (lùi code không lùi dữ liệu vẫn chạy như cũ)
                    st["timeout"] = 20
                    n += 1
                    print("sua:", name, "| mua buoc", k + 1, "«Purchase» bang mua -> them timeout 20")
                elif st.get("sheet"):
                    print("da co roi:", name, "| mua buoc", k + 1, "«Purchase» bang mua")
                elif any(isinstance(o, dict) and o.get("money") is True for o in buy):
                    print("CANH BAO:", name, "| mua buoc", k + 1, "«Purchase»: kich ban da co buoc «moc tien» khac — KHONG sua, sua tay")
                else:
                    st.clear()
                    st.update(SHEET_DO)
                    n += 1
                    print("sua:", name, "| mua buoc", k + 1, "-> «Purchase» bang mua (cho bang, dung gia, moc tien, bam lai <= 2)")
            for c in (st.get("cases") or []) if st.get("type") == "tap_if" and isinstance(st.get("cases"), list) else []:
                if not isinstance(c, dict) or str(c.get("text") or "").split("|")[0] != "You're all set":
                    continue
                if c.get("text") != STORE_TEXT and "Bạn Đã Hoàn Tất" not in str(c.get("text")):
                    c["text"] = STORE_TEXT
                    n += 1
                    print("sua:", name, "| mua buoc", k + 1, "-> them chu iOS tieng Viet")
                n += shot(c, "store", NOTE_STORE, name, "mua buoc %d «You're all set»" % (k + 1))
                if all(c.get(kk) == vv for kk, vv in STORE_AGAIN.items()):
                    print("da co roi:", name, "| mua buoc", k + 1, "«You're all set» bam lai")
                else:
                    c.update(STORE_AGAIN)
                    n += 1
                    print("sua:", name, "| mua buoc", k + 1, "«You're all set» -> bam lai toi da %(repeat)d lan, cach nhau %(repeat_gap)d giay" % STORE_AGAIN)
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
