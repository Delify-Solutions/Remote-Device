# -*- coding: utf-8 -*-
"""!!! LÙI CODE = LÙI CẢ DỮ LIỆU. Lùi tool về bản TRƯỚC stepexec.stage_on / case_repeat (≤ 1ecda70) thì PHẢI khôi phục groups.json từ
groups.json.bak-data-<giờ> CÙNG LÚC (app đã đóng). Dữ liệu mới (mục 7–8) chạy trên code cũ:
  (a) luật «OK» thành luật luôn bật thường (bấm «OK» cả ở đoạn mở game, trước khi gõ tài khoản);
  (b) đơn nhiều gói dừng sau gói 1 → đối soát (luật «Purchase Successful» có `before_buy` chặn gói sau);
  (c) đơn treo rồi «Tiếp tục»: bản cũ TỰ ĐÓNG hộp «Purchase Successful» rồi mua tiếp — mua HAI lần nếu người vận hành đã mua tay.
Dữ liệu mục 9 trên code TRƯỚC jobflow.konami_form (≤ 4edbe36): các trường `image` / `with` / `word` / `else_key` bị bỏ qua. Trang tiếng ANH: chạy y như
trước khi vá — kể cả LỖI CÓ SẴN của bản cũ: cú bấm «KONAMI ID khác» bị iOS bỏ qua mà con trỏ còn che dòng chữ đó thì bản cũ tưởng đã bấm, đi tiếp và gõ vào
trang còn nhớ tài khoản khách trước (con trỏ không che thì bước 11 báo lỗi, chưa gõ gì). Trang tiếng NHẬT: bước 11 không thấy chữ nên bỏ qua, bước chốt «Login» không còn chặn → bản cũ gõ
email của khách vào ô (hoặc vào trang còn nhớ tài khoản trước) rồi hỏng ở bước bấm «Login» — KHÔNG gửi gì đi, không gõ mật khẩu; lỗi máy, máy dừng sau 2 đơn
lỗi thay vì ngay đơn đầu → lùi về ≤ 4edbe36 cũng phải khôi phục groups.json.bak-data cùng lúc. (Hai chốt «form trống» / «đúng email vừa gõ» nằm trong
code mới — jobflow.form_problem, same_account — bản cũ không có.)
Dữ liệu mục 11 (drop_draw — bỏ các chỗ khai riêng banner «Limited Draw») trên code TRƯỚC stepexec.CASE_X_NEAR: banner đó che màn từ đầu thì bước chờ «Shop» đứng
tới hết giờ rồi bước «Shop» mới đóng, tối đa 2 cái mỗi bước → chậm, 3 cái nối nhau thì đơn treo (không bấm nhầm gì, chưa tới chặng mua) → lùi cả dữ liệu.
Dữ liệu mục 12 (`repeat: 20` của hộp «konami.net») trên code CŨ (stepexec.IF_REPEAT_MAX = 10): bản cũ tự kẹp về 10 lần — vẫn hơn 8 lần trước khi vá, không bấm
nhầm gì, chưa tới chặng mua → lùi code KHÔNG cần lùi mục này (mở bước đó trong trình sửa kịch bản bản cũ rồi lưu thì số ghi thành 10; cài lại bản mới thì chạy lại bộ vá).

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
  9. (2026-12-23, đơn thật job #28 — CẦN bản tool có jobflow.konami_form) Trang đăng nhập KONAMI đi theo ngôn ngữ của tài khoản vừa chuyển dữ liệu (tiếng Anh
     hoặc tiếng Nhật) → 5 chỗ của chặng «Đăng nhập»: dòng «KONAMI ID khác» nhận thêm bằng HÌNH mẫu; bước chốt «Login» → form KONAMI
     («E-mail address» + konami.net); hai lần bấm «Login» GIỮ NGUYÊN chữ, thêm HÌNH mẫu
     của nút tiếng Nhật (lần sau mật khẩu: không thấy nút thì Enter — Enter KHÔNG gửi được form email, đo thật); chờ «Password» khớp trọn từ. Chặng «Nhập OTP» KHÔNG đổi (tool tự thay
     bước chờ tiêu đề / toạ độ ô khi trang không phải tiếng Anh).
 10. (2026-12-30, đơn thật 2026-12-29: game đứng ở logo hơn 2 phút, tool bỏ sau ~120 giây — chủ dự án chốt «x3 thời gian đợi») Năm bước chờ game mở: chặng
     «Đăng nhập» và chặng «Vào danh sách gói», mỗi chặng bước «nếu thấy…» + bước chờ chữ của màn tiêu đề («Konami Digital Entertainment»), và bước «nếu thấy…»
     chờ «Shop» → `timeout: 180`. Chỉ NÂNG khi đang ghi số nhỏ hơn; không đụng chặng mua / sau mua / nhập mã. Không tìm đủ 5 bước (vd `until` đã ghi khác) → in
     CANH BAO nêu bước còn thiếu, không đoán. Bản tool cũ hơn stepexec.IF_TIMEOUT_MAX cắt bước
     «nếu thấy…» ở 120 giây — vô hại, lùi code không cần lùi mục này.
 12. (2026-12-30, đo trên máy thật — CẦN bản tool có stepexec.IF_REPEAT_MAX = 20, bản cũ kẹp về 10) Hộp iOS «"konami.net" to Sign In» của một iPhone chỉ nhận
     khoảng 1/4 số cú bấm → bước «Tiếp tục|Continue» của hộp đó ở chặng «Đăng nhập»: `repeat` 8 → 20. GIẢM RỦI RO trong khi tìm gốc, không phải sửa gốc.
     Chỉ NÂNG khi đang ghi số nhỏ hơn; không tìm thấy bước, bước đã sửa khác dạng → CANH BAO, không đụng.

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
DRAW = "Limited Draw"   # mục 11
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
# dòng «đăng nhập bằng KONAMI ID khác» bản tiếng Nhật (nửa sau của dòng, cắt từ ảnh thật 1334×750) — y hệt app/defaults/groups.json
LINK_JP = (
    "iVBORw0KGgoAAAANSUhEUgAAAKAAAAAmAgMAAAA+SHh7AAAADFBMVEX///7z///7/fqiwdndcFR+AAADnUlEQVR42r2UwYrjRhCGyw0itu5mllzWc3B2pp/CO6dBp45RWV5BaMcQGPwOQ8sGM949"
    "hbCKj7ENZnvqccJok1vuOasnQ0B0quXZJck5pA/davWn6qpS1Q/w34/uv1/ITw+7fzCEBc8dRBH1FAiKZjix8j6Vhyvq52QHAgaCPoPF8NsCXkAAVTmhd3uUyzmVCdlgtwUvvmJ4RUWX+GX3SNGc"
    "NmJdurg3inebFbyLg7UAhgnoefTnvSs6LkpsRlFvRiUCWzj5OQkrQmy7IPgh71xfasTGqChK6axKDu9p9wwWvT7iTCwxDCU2Q4N7o1U3gC63fUkwDMYYPOLnkYrN2kxI/6agk+61uzpgIYshB+wS"
    "RO29r9Dw7GtRrBtc6kqxEbad7F0a2+gGoFEt4KuvT2C86/PySzWSYp81U3nn8YrW6QD8CXCTS8M3Z07utu0WSN7rZkRrX43pLQrweMvnDY7pE5g5Xm6AxN5UMa0NB7StBJjqRgx1lf3MIACDpa4Y"
    "HAHNX3mUtM6axGbV9wxKOhrMajKKOB8SDX6XVRJi1E0qbYQ+2WsGdUU0bIauWXBWaMtgk17qSvag9E5ZEG9MstbVnMFRnLnz5pYtEb1yUjdz0h9pOPvJO/7PK8K4NBhA7GfV2hgMPt65WLuCTEp9"
    "9H/UXJoXFqnvka9+mEX610jja5MG8NrkODAK+tpndci6LLpcIgAvH1Zv9e89jT2TXsAHd/3NHMPBmXdZPWXwR7oPSWCLq73OD4idEMzdY4wSwkHm8WSRS1tXxTOYUjQ5NxMJd3Wc2m7mCjhWuH1S"
    "3AWHPXr2/gSi3HAF5ADbWn5prX4AiDA/e7p+IYiOmU8YNB9XNuRSDg17lD1KWC1DWOeYbJ8SBu1QNwH0SjCoJA1P/zreichzwxWlPKsXDAj0Lqx+KiyXwcH22ip6JDl+2TC4eh2f1exMj6sVg8Vm"
    "IYi9nVLnVG5JF019DC18AplzIUvgpKDS+4l8BpXK/PQYTuKtmw46meeYg1I8EFj+C1W8bH2slTLNuGjzt62nFwy6qe2HLtyFVPgKLri8MHtUY18t2v7Mv6gVW3Q4tqELx5YFpUROaVeyAIwhv8Xz"
    "pAXv/hyzj4gr227vB4OgURwnK8Uxh0WpOnl7shz/EOSrOMlbchxM4h1tdjDjnc03SU5vWm3IKed116WeCmh8HLznO+NwCVlLNs6tWrWgzQ8sZMQC14LF30V0wB+IHfwv4y+qyAHBFB5+uwAAAABJ"
    "RU5ErkJggg==")
LINK_DO = {"image": LINK_JP, "min": 0.8, "x": 696, "y": 461, "w": 160, "h": 38,
           "note": "trang KONAMI nhớ sẵn tài khoản trước → bấm «đăng nhập bằng KONAMI ID khác». Trang đi theo ngôn ngữ của tài khoản vừa chuyển dữ liệu: "
                   "bản tiếng Nhật bộ đọc chữ không đọc được dòng này → nhận bằng HÌNH mẫu (đo trên ảnh thật 2026-12-23: giống 91%, màn khác ≤ 29%). "
                   "Không thấy = trang không nhớ tài khoản nào → đi tiếp; thấy mà bấm không ăn → LỖI BƯỚC (đi tiếp là gửi mật khẩu khách mới vào "
                   "tài khoản khách cũ)"}
FORM_DO = {"type": "wait_text", "text": "E-mail address", "with": "konami.net", "timeout": 10,
           "note": "Chốt trước khi gõ tài khoản của khách: màn hình phải ĐÚNG LÀ form đăng nhập KONAMI (nhãn ô «E-mail address» trên tấm web konami.net) — "
                   "nhãn này để tiếng Anh ở mọi ngôn ngữ của trang. Trang khác thì đơn dừng ở đây, CHƯA gõ gì của khách. Trang tiếng Nhật là bình "
                   "thường (đi theo tài khoản vừa chuyển dữ liệu; nút «Setup» không đổi được)."}
# nút đỏ «ログイン» (thêm lề đỏ hai bên để KHÔNG khớp nút «パスキーでログイン» ngay dưới) — y hệt app/defaults/groups.json
BTN_JP = (
    "iVBORw0KGgoAAAANSUhEUgAAATEAAAAsAgMAAABwNGcKAAAADFBMVEW6X1+mISKeISSlHSFqAmkIAAADiElEQVR42sXWQWvjRhQA4Jc5ZdWf0EtZCK0d6G/on3ijWFRRLu5K02vlpAGv1Wvv"
    "E0PAiS4TSc+EnNycsu2fkBIMXffSQg09ylkW3PTJbm677U5q6ICRLJuPNzPvPQ3gv4/ALfGDxhfwAX9ya9ygFgebjA03O9NykzMNNjrTvr+h2DRK0l7e5htcfZ6gddye/hXx8NbLZh69uPvEuTFy"
    "sjhTajaoEP0xFhZadCgnq8zwsmUO2S/b4qyQ51XRNu7PcYn9rLbTeoau3hJJ08mhONgWr1j7M9/qGhryOmbSlBZafOxsA7S3qkLmQLmAfleaRQrD0+8vUQdBL7PRBh1YjZPiMBVE4rvgVo5lAkMF"
    "Y1kM3MpKC9Ra0zRImyvVQUUhOD+G0JoXvcJO8x+16GXCFxHWD5JScHQIggwnDVpo3UfNYK+5CDVDVAnQMOc4cd/RNvnWRQVtIk6OW7nSykC5c4Y0k614KoaefoJ2FYR8k4jF5NQc8CQ15vCsDuHc"
    "MzaVxZosjuAyToGKxKnODCXw+YXmHz66z+21FuI3YI4TYbLE2X91yitm/BK9pCVT0MpCa0LYqd03kE3Bua5gt3fCocEkRtxPOYuFVmij0Vq7OoDn8TG0Ii9d7XCJX5J+m4iTorTTWiWGMDqAURnC"
    "zvyo2VnC0rvuDxQ8s8relYasXYfC73Ldz38C+IwTBL3RrR/Cp9JW20X3Dm6U40cpFL+lIHJAdbNAd5nCbo2W67b78PAGRlHUXyRi3Mth94610f1sycVvltJSa0m9B+dfv9avwcn2QzHeazRpAgJh"
    "SrvYOHsV18J5VF0dseYSrbS+oh9SWw0fK0tH8W0KrUk8J8Mz5Yoj4i7qv+eF835t3ZF+d6sEslnsq+wONB56TRZT/92F9Q9V/7f2RwgwnAXuLNjj7D1sMCebqSdpprzgHjmpm3HXaE1J0MRS873H"
    "bsk3O+s1D/kbNygQp1iSjRb5c3hO3LoN9wu4WT9sZtrnTvLxflDbafF0vac7rIlz9IifhWutTQO3tNaIhzDN65TPIvxqj45Ad/GibZr9VNpOIxrUHoeQO6frXO3sbaFyv6IH0qWl5lZGz8qYNfKn"
    "w0aLopfjUl1/q5fqsoMeWmnTeDmo4qnB68F0tQsFynGsTB8VHivbE5c35M7IEaJ/H7nNtCKMs1qNZssokPT0s+U7Ctz8tzM5bvIU/X9pfwEv2NBJReVY6QAAAABJRU5ErkJggg==")
SEND_USER = {"type": "tap_text", "text": "Login", "timeout": 5, "image": BTN_JP, "min": 0.8, "x": 515, "y": 414, "w": 305, "h": 44,
             "note": "gửi form bằng nút «Login»; trang tiếng Nhật («ログイン») không đọc được chữ → nhận nút bằng HÌNH mẫu (đo trên ảnh thật 2026-12-23: "
                     "đúng nút 87–90%, chỗ sai cao nhất 64% ở nút «passkey» ngay dưới; mẫu cắt sát chữ giống nút đó tới 80% nên không dùng). KHÔNG dùng phím Enter: đo thật, Enter không gửi được form email này"}
SEND_PASS = {"type": "tap_text", "text": "Login", "timeout": 5, "image": BTN_JP, "min": 0.8, "x": 515, "y": 638, "w": 305, "h": 44, "else_key": "enter",
             "note": "gửi form bằng nút «Login» (trang tiếng Nhật: nhận nút bằng HÌNH mẫu). Không thấy nút (nằm dưới màn hình / bị bàn phím che) → nhấn "
                     "Enter thay: đo thật 2026-12-23, Enter gửi được form MẬT KHẨU"}
PASS_DO = {"type": "wait_text", "text": "Password", "word": True, "timeout": 25,
           "note": "trang mật khẩu đã hiện (nhãn «Password» để tiếng Anh ở mọi ngôn ngữ). Khớp trọn từ: «Passwords» là nút của thanh phụ bàn phím iOS"}
TITLE, OPEN_WAIT = "Konami Digital Entertainment", 180          # mục 10
SIGN_IN, SIGN_TAPS = '"konami.net" to Sign In', 20               # mục 12 (khớp stepexec.IF_REPEAT_MAX)
n = 0


def longer_wait(steps, name, where, untils):
    """Mục 10: nâng `timeout` của các bước chờ game mở trong một chặng. Trả số bước đã sửa. Thiếu bước nào trong số phải có (kể cả vì `until` / chữ chờ đã ghi khác
    dạng) → CANH BAO nêu đúng bước đó: máy vẫn bỏ sau 60 giây ở bước ấy mà không ai biết."""
    done, want = 0, [("tap_if", u) for u in untils] + [("wait_text", TITLE)]
    steps = [st if isinstance(st, dict) else {} for st in steps]
    for t, text in want:
        field = "until" if t == "tap_if" else "text"
        if not any(st.get("type") == t and st.get(field) == text for st in steps):
            others = ["buoc %d ghi «%s»" % (k + 1, str(st[field])[:60]) for k, st in enumerate(steps) if st.get("type") == t and st.get(field)]
            print("CANH BAO:", name, "|", where, "THIEU buoc", "«nếu thấy…» xong khi thấy" if t == "tap_if" else "chờ chữ", "«%s»" % text,
                  "-> CHUA nang len %d giay, xem tay" % OPEN_WAIT, "(cac buoc cung loai: %s)" % "; ".join(others) if others else "")
    for k, st in enumerate(steps):
        t = st.get("type") if isinstance(st, dict) else None
        if not (t == "tap_if" and st.get("until") in untils or t == "wait_text" and st.get("text") == TITLE):
            continue
        now = st.get("timeout")
        if isinstance(now, bool) or not isinstance(now, (int, float)):
            print("CANH BAO:", name, "|", where, "buoc", k + 1, "cho game mo: khong ghi so giay — KHONG sua, xem tay")
        elif now >= OPEN_WAIT:
            print("da co roi:", name, "|", where, "buoc", k + 1, "cho game mo %g giay" % now)
        else:
            st["timeout"] = OPEN_WAIT
            if isinstance(st.get("note"), str):
                st["note"] = st["note"].replace("tối đa %g giây" % now, "tối đa %d giây" % OPEN_WAIT)
            done += 1
            print("sua:", name, "|", where, "buoc", k + 1, "-> cho game mo %g -> %d giay" % (now, OPEN_WAIT))
    return done


def more_taps(login, name):
    """Mục 12: nâng `repeat` của hộp «"konami.net" to Sign In» → «Continue» ở chặng đăng nhập. Trả số chỗ sửa. Số ghi ở bước (bước một trường hợp) hoặc ở chính
    trường hợp đó (trình sửa ghi vậy khi bước có thêm trường hợp khác); không bao giờ nâng số của bước có nhiều trường hợp — nó áp cho cả các hộp kia."""
    done, found = 0, False
    for k, st in enumerate(login):
        if not isinstance(st, dict) or st.get("type") != "tap_if":
            continue
        cases = [c for c in st.get("cases") if isinstance(c, dict)] if isinstance(st.get("cases"), list) else []
        cases = cases or [st]
        for c in cases:
            if SIGN_IN not in str(c.get("text")).split("|") or "Continue" not in str(c.get("tap")).split("|"):
                continue
            found = True
            at = c if len(cases) > 1 or c.get("repeat") else st
            now = c.get("repeat") or st.get("repeat") or 2           # (không ghi = 2 lần: stepexec.IF_REPEAT)
            if isinstance(now, bool) or not isinstance(now, (int, float)):
                print("CANH BAO:", name, "| dang nhap buoc", k + 1, "hop «konami.net»: so lan bam lai ghi «%s» — KHONG sua, xem tay" % str(now)[:20])
            elif now >= SIGN_TAPS:
                print("da co roi:", name, "| dang nhap buoc", k + 1, "hop «konami.net» bam lai toi da %d lan" % now)
            else:
                at["repeat"] = SIGN_TAPS
                for x in (st, c) if c is not st else (st,):
                    if isinstance(x.get("note"), str):
                        x["note"] = x["note"].replace("tối đa %d lần" % now, "tối đa %d lần" % SIGN_TAPS)
                done += 1
                print("sua:", name, "| dang nhap buoc", k + 1, "hop «konami.net» -> bam lai toi da %d -> %d lan" % (now, SIGN_TAPS))
    if not found:
        others = ["buoc %d ghi «%s» → «%s»" % (k + 1, str(c.get("text"))[:60], str(c.get("tap"))[:40]) for k, st in enumerate(login)
                  if isinstance(st, dict) and st.get("type") == "tap_if"
                  for c in [st] + (st.get("cases") if isinstance(st.get("cases"), list) else []) if isinstance(c, dict) and "konami.net" in str(c.get("text"))]
        print("CANH BAO:", name, "| dang nhap: khong thay buoc hop «%s» → «Continue» -> CHUA nang so lan bam lai len %d, xem tay" % (SIGN_IN, SIGN_TAPS),
              "(%s)" % "; ".join(others) if others else "")
    return done


def two_langs(login, name):
    """Mục 9. Mỗi chỗ chỉ đổi khi bước còn ĐÚNG dạng cũ ở đúng vị trí quanh nó (bước người dùng đã tự sửa khác đi thì cảnh báo, không đụng). Trả số chỗ sửa."""
    done = 0
    typed = lambda k, var: 0 <= k < len(login) and login[k].get("type") == "type" and var in str(login[k].get("text"))
    if not any(st.get("type") == "tap_text" and st.get("text") == "E-mail address" for st in login):
        return 0                                            # không phải kịch bản đăng nhập KONAMI

    def put(k, new, what):
        login[k].clear()
        login[k].update(new)
        print("sua:", name, "| dang nhap buoc", k + 1, "->", what)
        return 1
    seen = set()
    for k, st in enumerate(login):
        t, text = st.get("type"), st.get("text")
        if t == "tap_if" and text == "Log In with Another KONAMI ID" and not st.get("cases"):
            seen.add("link")
            if st.get("image") != LINK_JP:
                done += put(k, dict({kk: v for kk, v in st.items() if kk not in LINK_DO}, **LINK_DO), "them hinh dong «KONAMI ID khac» tieng Nhat")
        elif t == "wait_text" and k + 1 < len(login) and login[k + 1].get("type") == "tap_text" and login[k + 1].get("text") == "E-mail address":
            if text == "Login":
                seen.add("form")
                done += put(k, FORM_DO, "chot = form KONAMI (E-mail address + konami.net), khong doi chu «Login»")
            elif text == "E-mail address" and st.get("with"):
                seen.add("form")
        elif typed(k - 1, "{{username}}") or typed(k - 1, "{{password}}"):
            user = typed(k - 1, "{{username}}")
            if t == "tap_text" and text == "Login":
                seen.add("user" if user else "pass")
                if st.get("image") != BTN_JP:
                    done += put(k, SEND_USER if user else SEND_PASS, "nut «Login» nhan them bang hinh (tieng Nhat)" + ("" if user else ", khong thay thi Enter"))
        elif t == "wait_text" and text == "Password":
            seen.add("word")
            if st.get("word") is not True:
                done += put(k, PASS_DO, "cho «Password» khop tron tu")
    miss = [w for w in ("link", "form", "user", "word", "pass") if w not in seen]
    if miss:
        print("CANH BAO:", name, "| dang nhap: khong thay buoc %s dang cu — KHONG sua, xem tay" % ", ".join(miss))
    elif not done:
        print("da co roi:", name, "| dang nhap KONAMI 2 ngon ngu")
    return done


def drop_draw(nav, name):
    """Mục 11 (2026-12-30, chủ dự án chốt «banner đóng tới khi thấy chữ Shop» — CẦN bản tool có stepexec.CASE_X_NEAR): tool tự đóng mọi banner có nút X nối
    nhau, khai riêng «Limited Draw» → (1278, 55) thành thừa → trong chặng «Vào danh sách gói»: bỏ trường hợp đó khỏi bước «nếu thấy…» chờ «Shop», và bỏ
    hẳn bước 12 giây chỉ canh nó ngay trước bước bấm «Shop» (bước «Shop» tự đóng banner trượt vào muộn). Chỉ bỏ khi còn ĐÚNG dạng cũ (không kể ghi chú);
    khác đi thì cảnh báo, không đụng — để nguyên vẫn chạy đúng. Trả số chỗ sửa."""
    done = 0
    bare = lambda x: {k: v for k, v in x.items() if k != "note"} if isinstance(x, dict) else x
    old = {"text": DRAW, "at": [1278, 55]}
    alone = {"type": "tap_if", "timeout": 12}                   # bước canh riêng: trình sửa của app ghi gọn một trường hợp vào thẳng bước (không `cases`)
    for k in range(len(nav) - 1, -1, -1):                       # (từ cuối lên: bỏ một bước không làm lệch số thứ tự các bước chưa xét)
        st = nav[k]
        if not isinstance(st, dict) or DRAW not in json.dumps(st, ensure_ascii=False):
            continue
        cases = st.get("cases") if isinstance(st.get("cases"), list) else []
        after = nav[k + 1] if k + 1 < len(nav) and isinstance(nav[k + 1], dict) else {}
        if (bare(st) == dict(alone, **old) or bare(st) == dict(alone, cases=cases) and [bare(c) for c in cases] == [old]) \
                and after.get("type") == "tap_text" and after.get("text") == "Shop":
            del nav[k]
            done += 1
            print("sua:", name, "| nav buoc", k + 1, "-> bo buoc canh rieng «%s» (tool tu dong banner)" % DRAW)
        elif st.get("type") == "tap_if" and st.get("until") == "Shop" and len(cases) > 1 and [bare(c) for c in cases].count(old) == 1:
            st["cases"] = [c for c in cases if bare(c) != old]
            done += 1
            print("sua:", name, "| nav buoc", k + 1, "-> bo truong hop «%s» (tool tu dong banner)" % DRAW)
        elif st.get("type") == "tap_if":
            print("CANH BAO:", name, "| nav buoc", k + 1, "«%s» khong con dung dang cu — KHONG sua, xem tay" % DRAW)
    if not done and not any(DRAW in json.dumps(st, ensure_ascii=False) for st in nav if isinstance(st, dict) and st.get("type") == "tap_if"):
        print("da co roi:", name, "| nav: khong con khai rieng «%s»" % DRAW)
    return done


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
        n += two_langs([st for st in steps.get("login") or [] if isinstance(st, dict)], name)
        if "konami" in json.dumps(steps, ensure_ascii=False).lower():             # (kịch bản game khác: không có các bước này là đúng)
            n += longer_wait(steps.get("login") or [], name, "dang nhap", (TITLE,))
            n += longer_wait(steps.get("nav") or [], name, "nav", (TITLE, "Shop"))
            n += more_taps(steps.get("login") or [], name)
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
        n += drop_draw(steps.get("nav") or [], name)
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
