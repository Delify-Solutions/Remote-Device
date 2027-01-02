# Bàn giao ngữ cảnh (cho phiên Claude / máy khác)

> Cập nhật: 2026-12-23. Đọc file này trước khi làm tiếp. Nhật ký cài đặt chi tiết nằm ở `SETUP.md`.
> Repo này đang **PUBLIC**: không ghi tên tài khoản, email, UDID iPhone, tên wifi, địa chỉ IP, tên máy tính hay ID người chơi vào bất cứ file nào được commit.

## 1. Dự án là gì

**iPhone Farm Manager**: app (Python, cửa sổ pywebview) điều khiển nhiều iPhone để tự nạp game (eFootball) cho dịch vụ nạp game.

- **Bấm / gõ:** board ESP32 giả làm bàn phím + chuột Bluetooth (firmware trong `app/firmware/`).
- **Nhìn màn hình:** chụp màn hình qua USB (pymobiledevice3), đọc chữ bằng OCR, tìm con trỏ trên ảnh.
- **Nhận đơn:** web nạp (repo riêng, private: `shopgame_v7`). Tool gọi thẳng `/api/tool/farm/*`; gateway riêng đã bỏ ngày 2026-12-07.
- **Cầu nối cho AI:** MCP server (`./farm mcp`) và lệnh `farm …` (xem `farm --help`).
- **AI cứu bước hỏng:** `app/aiscreen.py` gọi một model có thị giác (đang cấu hình loại tương thích OpenAI) khi một bước không thấy chữ / bấm không ăn. Không bao giờ chạy trong giai đoạn mua.

## 2. Bản đồ code (các file hay đụng)

| File | Vai trò |
|---|---|
| `app/gui.py` | Cửa sổ app + lớp `Api` (mọi nút trên giao diện), `RUNNER` chạy kịch bản |
| `app/stepexec.py` | Chạy từng bước kịch bản: bấm chữ, lướt tìm (`_find_card`, `_decide`, `_scan_all`, `sweep`), chờ chữ, AI cứu bước (`ai_rescue`) |
| `app/cards.py`, `app/catalog.py` | Gom chữ thành ô gói theo dòng mốc (`card_marker`), sổ ô khác nhau (`CardBook`); nút «Danh mục» (kiểm tra danh mục gói) |
| `app/jobflow.py` | Luồng một đơn thật: kiểm gói → mua (`_buy_one`) → đọc kết quả. **Phần tiền thật: cẩn thận tối đa** |
| `app/nav.py` | Điều khiển con trỏ: `tap_at`, `swipe`, `flick`, theo dõi con trỏ trên ảnh |
| `app/eyes.py` | Chụp màn hình, `find_text`, `text_lines`, tìm con trỏ |
| `app/ocr.py` | Bộ đọc chữ: Apple Vision (Mac) / RapidOCR (Windows) + **đường nhanh Windows** (`quick_find`) |
| `app/pointerfix.py`, `app/iphonesetup.py` | Nút «Con trỏ» (viền màu cho con trỏ) và «Setup» (con trỏ + bàn phím + ngôn ngữ English) |
| `app/iosdev.py`, `app/ios.py` | USB: danh sách iPhone, tin cậy, Developer Mode, **mount ảnh đĩa Developer** |
| `app/mcpserver.py`, `app/control.py`, `app/cli.py` | MCP / lệnh `farm` |
| `app/webdev.py` | Chạy giao diện như trang web (`python app/gui.py --web`) |
| `app/tests/test_*.py` | 20 file test, chạy độc lập (không cần iPhone) |

## 3. Việc đã làm gần đây (mới nhất trước)

- **2027-01-03 04:40 — kiểm độc lập bản sửa nhận diện `cc0b4fa`: «CHƯA ĐƯỢC» — một CRITICAL (C1). Đã giao người viết vòng 2. KHÔNG gộp / cài `cc0b4fa`.**
  - **C1:** lần «quét hết» sau khi danh sách tự đổi vẫn BẤM dù chính nó đọc rõ HAI ô khớp gói (lượt kiểm chỉ hỏi «có ô khớp không», không đếm; `same_list` coi lệch đúng dòng giá là cùng ô; lượt lướt tới ô đích gặp ô khớp
    khác chữ thì bỏ qua). Tái hiện: chuỗi job 82 + một ô thứ hai «800 · $4.29» khác dòng Paid / Free + lượt đầu đọc sai giá ô đó → bản cũ từ chối, bản mới bấm. Thực tế thấp (cần hai gói cùng coin + giá — cửa hàng hiện
    không có), nhưng đúng lớp «cũ từ chối, mới bấm». Người kiểm có bản vá thử 4 dòng khép được (gặp ô khớp khác chữ ô đã chốt → coi là danh sách đổi), chưa tăng từ chối oan.
  - **W1:** mới sửa NỬA cuộc đua — gỡ ô đứng SAU ô đích (job 82) hết từ chối oan (24 / 720 thời điểm → 0); gỡ ô đứng TRƯỚC ô đích (mua 800 rồi 1.500; 190 rồi 800) vẫn từ chối như bản cũ (24 / 720). Đề xuất: mua xong gói
    «1 lần» thì chờ ô của nó biến mất (có trần) rồi mới tìm gói kế. **W2 / W3:** «hai lượt phải khớp» của `_scan_all` / `_once_left` làm tăng «không chắc» khi OCR chập chờn (mô hình nhiễu 1%: kiểm gói «1 lần» 66 / 400
    «đã mua» thành «không chắc») — hai đường này hiện chưa bật trên máy thật. **W4:** 6 đột biến chưa có test giữ.
  - **Điều đã được xác nhận:** 13.300 thế giới ngẫu nhiên không lần nào chọn ô không khớp gói; tìm thường trên danh sách yên Y HỆT bản cũ (0 / 305 ca khác về số lần nhìn / cú lướt / thời gian); khe «danh sách đổi ngay
    trước cú chạm» có sẵn từ bản cũ, không bị nới; dấu vết dò lại ổn (≤ 10 dòng × 270 ký tự, chỉ chữ của ô).
  - Lượt test đầy đủ của mình trên `cc0b4fa` (`fix30\res_id`) vẫn cho chạy nốt để biết sớm `test_api_mode` / `test_nav` có đỏ không; KHÔNG dùng để gộp (mã sẽ đổi).
- **2027-01-03 04:00 — trạng thái các việc đang làm (CHƯA gộp / cài gì mới; bản chạy thật vẫn là `8241906`). MÁY 02 KHÔNG XIN ĐƠN từ 01:25: app báo «Chưa sẵn sàng: Bluetooth chưa nối với iPhone» — cần NGƯỜI bật / nối lại
  Bluetooth trên iPhone 02 (đã báo chủ dự án 01:36; có thể Bluetooth bị tắt lúc nạp tay job 82). Máy 04 xin đơn đều nhưng ví 10 JPY → hiện không máy nào nhận được đơn.**
  - **Sửa nhận diện ô gói khi danh sách tự đổi:** người viết xong `cc0b4fa` (nhánh `fix/list-self-change` ở `fix30\idfix`; `cards.py` +63, `jobflow.py` +29, `stepexec.py` +294 / −65, mới `test_list_change.py` 74 ca; các bộ
    họ được chạy đều xanh, `test_buyfix` 331; đột biến 17 / 17). Cách nhận «tự đổi»: hai lần nhìn đều đứng yên + không cú lướt ở giữa + sổ chưa có hai ô khớp + có ô đứng nguyên chỗ mà ô cạnh đổi (`cards.changed_in_place`);
    khi đó bỏ sổ, tìm lại (≤ 2 lần, ≤ 300 giây), lần tìm lại phải quét hết và đúng MỘT ô khớp. `_scan_all` / `_once_left` nay đi hết danh sách HAI lượt, hai lượt phải khớp (`cards.same_list`). Hạn chế người viết nêu:
    khe «danh sách đổi sau lần đọc cuối, trước cú chạm» (có sẵn từ bản cũ; lớp chặn sau là bảng App Store so giá — không phân biệt được hai gói CÙNG giá); gỡ ô đứng TRƯỚC ô đích vẫn bị từ chối; chậm hơn ở ca tự đổi;
    «không chắc» có thể nhiều hơn khi OCR chập chờn. ĐANG kiểm độc lập (đề bài `cmds\VERIFY_ID.md`, trọng tâm: không bao giờ bấm nhầm, không từ chối oan / chậm hơn ở đường thường) + chạy đủ test trên cây ghép
    `fix30\id_run` (kết quả `fix30\res_id`, gồm `test_api_mode` hai kiểu + `test_nav` mà người viết không được chạy).
  - **Bộ canh tệp đợt 2 (`6015f6b`):** kiểm độc lập «ĐƯỢC GỘP + CÀI», không CRITICAL, app khoẻ không báo oan (118 tổ hợp ngẫu nhiên + các ca W1–W4, W6 đợt 1 đều đạt; bấm thử các nút khi thiếu từng tệp JS: giống hệt bản
    cũ). NHƯNG kém `8241906` ở ca «tệp im hẳn»: W1 tệp ở `<head>` im thì dải lỗi + nút «Tải lại GD» có trong DOM mà KHÔNG được vẽ (cửa sổ trắng; test đọc DOM nên đạt oan); W2 một tệp JS im đúng một lần thì không còn tự
    chữa (`8241906` tự vào app sau 38 giây); W3 `style.css` im hai lần: vẽ lần đầu ở giây 63 (so với 22). Người kiểm không dựng được ca «im hẳn» trên máy chủ pywebview thật (hàng chờ 128: tệp chỉ chậm, không mất).
    → CHƯA cài; đã giao người viết đợt 3 (commit chồng lên `6015f6b`): vẽ thật dải lỗi, hỏi dò tệp JS im rồi mới tự tải lại, rút ngắn ca CSS im hai lần.
  - **Thử lại khi bảng mua không hiện (job 67):** đề bài đã viết (scratchpad `cmds\BRIEF_RETAP.md`), CHƯA giao — chờ bản sửa nhận diện chốt xong (chồng lên `cc0b4fa`). Lưu ý trong đề bài: «Unable to Purchase» cũng có thể
    hiện SAU khi Apple đã trừ tiền (đơn thật 2026-12-29) → chỉ thử lại khi từ lúc bấm ô gói CHƯA lần nhìn nào thấy bảng mua / hộp Apple; nhìn lại lúc con trỏ tới nơi; tối đa 2 lần.
  - Chưa bắt đầu: tăng tốc con trỏ, Tab / Enter ở trang đăng nhập, bật Full Keyboard Access cho máy 04 + nút Setup (chủ dự án: «đồng bộ các máy đều kiểu mới»).
- **2027-01-03 01:45 — job 82 đã được chốt trên web (01:26, hoàn thành; ví máy 02 trừ đủ 13,67 → 282,18 USD), máy 02 tự chạy lại. Kiểm bổ sung + việc đang làm.**
  - **Đính chính mục 22:13 về job 67:** lần bấm gói đầu (22:04) KHÔNG phải cú bấm trượt. Ảnh `error` của job lúc treo (22:06:02): game hiện hộp **«Unable to Purchase — An unexpected error has occurred. Error code:
    20-26-0-0»** (nút OK) phủ trên danh sách gói. Tool không có luật nào cho chữ này ở chặng chờ bảng mua nên chờ đủ 90 giây rồi treo «bảng mua App Store không hiện». Người vận hành chạy lại từ «Shop» thì bảng mua ra
    và Apple hỏi đăng nhập. Chưa rõ mã lỗi nghĩa là gì (lần mua đầu của máy 02 sau nhiều ngày); 18 gói sau đó không gặp lại. → Việc «tự bấm lại gói 2 lần» chủ dự án chọn sẽ làm theo đúng ca này: trước mốc tiền, thấy
    hộp lỗi đó thì bấm OK rồi bấm lại gói (nhận diện lại từ đầu), tối đa 2 lần; màn hình y nguyên cũng vậy; đã thấy bảng mua / hộp của Apple ở bất kỳ lúc nào thì KHÔNG được coi là «chưa thể trừ tiền». CHƯA giao viết.
  - **Dựng lại lỗi job 82 bằng chính `cards.CardBook`:** hai màn giống nhau → 1 ô khớp; màn thứ hai thay ô «1.500» bằng ô «Starter Set» → 2 ô khớp; cả hai màn sau khi ô mất → 1. Trong `_find_card` chỉ đường «lướt rồi
    thấy» mới nhìn ô hai lần liền nhau (`stable_look` ×2) — đó là chỗ cuộc đua xảy ra. Đang giao viết bản sửa ở `fix30\idfix` (đề bài scratchpad `cmds\BRIEF_ID.md`: chỉ tha «danh sách TỰ ĐỔI khi không có cú lướt nào
    của tool ở giữa» → bỏ sổ, bắt đầu lại có trần; giữ mọi luật từ chối; xét cả `_scan_all` / `_once_left`; thêm dấu vết dò lại).
  - **Lịch sử bước của máy 02 từ 21:55 tới 01:28 (15 lần nhận đơn, 19 gói):** «Purchase» bấm 1 lần ở CẢ 19 gói; 13 dòng «lệnh mồi … → mồi lại», 0 dòng «thôi mồi»; 2 dòng «không rõ lệnh «move» … bộ đếm … → lệnh ĐÃ CHẠY»
    (đường bộ đếm của `badda09`, giữa chuỗi lệnh liền nhau); 0 dòng «board không phản hồi». Bước hỏng không tính bước tuỳ chọn: 3 (chờ bảng mua job 67; «Chờ chữ Terms of Use» 15 giây; «Tap chữ You can purchase» 8 giây).
    Thời gian theo loại bước (tổng ~7.080 giây): `tap_if` 3.681 (140 bước, TB 26 — phần lớn là chờ), `tap_text` 2.473 (221 bước, TB 11,2), `tap` 329 (44, TB 7,5), `wait_text` 225, `type` 186, `key` 12 (30, TB 0,4)
    → các cú bấm con trỏ (`tap_text` + `tap`) chiếm ~40% thời gian bước, ~190 giây mỗi đơn.
  - **Đối chiếu ví (chỉ đọc, 01:29):** tool 02 = 282,18 USD, 04 = 10 JPY, 05 = 432,13 USD — KHỚP web (`farm_wallets`), không còn khoản giữ. Dòng «ví còn 402,37» lúc 22:13 chỉ là lời ghi lúc nhận đơn, sổ vẫn đúng.
  - Đang chạy song song: người viết `fix30\idfix` (nhận diện ô) và người kiểm độc lập đợt 2 bộ canh tệp (`6015f6b`, đề bài `cmds\VERIFY_UI2.md`). Chưa gộp / cài gì mới. Việc tăng tốc con trỏ + phím ở trang đăng nhập +
    bật Full Keyboard Access cho máy 04 / nút Setup: CHƯA bắt đầu (phải đo trên máy thật; máy bật cờ lần đầu vẫn theo luật «đơn đầu một gói, có người xem» trừ khi chủ dự án bỏ).
- **2027-01-03 01:30 — (1) ĐƠN `NG270103D8B52` (job 82, 3 gói) Ở ĐỐI SOÁT, MÁY 02 DỪNG CHỜ WEB CHỐT; (2) chủ dự án chốt 4 việc + «đồng bộ các máy đều kiểu mới»; (3) từ 21:56 máy 02 đã xong 12 đơn thật trên `8241906`.**
  - **Job 82 — chuyện gì:** gói 1 «1.500 Coin Sale» mua xong 01:10:14 (coin 160 → 1.660, «Purchase» 1 lần). Tìm gói 2 «800 Coin Sale» (01:10:23 → 01:10:58) thì dừng: «nhận diện ô … không chắc: hai ô khác nhau cùng
    khớp gói khi lướt danh sách» → CHƯA bấm mua gói 2, gói 3 («190 Coin Sale») chưa làm → «Nạp được 1/3 gói», đối soát. Trừ thật 8,49 USD; ví máy 02 trên web: số dư 295,85 USD, đang GIỮ 13,67 USD tới khi chốt đơn.
    Máy 02: «máy dừng, còn giữ đơn của khách: đang chờ web nạp chốt đơn — chốt xong máy tự dọn rồi nhận đơn tiếp». Việc của người: nạp tay 2 gói còn lại rồi hoàn thành, hoặc «Hoàn một phần».
  - **Gốc lỗi (từ 2 ảnh của job trên web — `store` 01:10:14 và `error` 01:10:56 — + `cards.CardBook`):** gói Sale mua MỘT lần; mua xong game GỠ ô «1.500» khỏi danh sách. Ô «800» nằm ngay cạnh: lần nhìn đầu hàng xóm
    phải của nó là ô «1.500», lần nhìn sau đã là ô «Starter Set … $0.99». `CardBook.add_screen` thấy một phía cả hai lần đều biết hàng xóm mà hàng xóm KHÁC (`n_bad`) → không chứng minh được là cùng một ô → ghi
    thành ô thứ hai → `_find_card.found`: `len(hit_ids) > 1` → từ chối bấm. Là cuộc đua giữa lúc game làm mới danh sách và lúc tool bắt đầu tìm gói kế: job 73, 78 (cũng «1.500 Sale» rồi «800 Sale») qua được vì
    game kịp gỡ ô trước. KHÔNG do lệnh mồi / bản giao diện. Lượt nhìn của lần tìm không được ghi lại nên chưa tái hiện từng khung; bản sửa phải có test dựng đúng chuỗi này.
  - **Hướng sửa (chủ dự án đã được báo, sẽ làm):** trong một lần tìm, khi sổ ô ra hơn một ô khớp thì KHÔNG dừng ngay: chờ danh sách đứng yên (hai lần nhìn liền giống nhau), bỏ sổ, quét lại từ đầu (có trần số lần);
    quét lại trên danh sách đã yên mà vẫn hơn một ô khớp thì mới «không chắc». Giữ nguyên luật «hai ô khác nhau trên danh sách ĐỨNG YÊN thì không bấm».
  - **Chủ dự án chọn (hộp chọn, ~01:15):** «Làm cả hai» (tăng tốc con trỏ cho mọi máy + dùng Tab / Enter ở trang đăng nhập trên máy bật bấm phím; nút «Purchase» vẫn bấm bằng con trỏ; đo trên máy thật trước khi cài);
    «Tự bấm lại 2 lần» (bấm gói mà bảng mua App Store không hiện → tự bấm lại gói tối đa 2 lần rồi mới treo); «Bật lại cả 02 và 04» sau mỗi lần cài; số dư ví trong HANDOFF «Giữ như cũ». Nhắn thêm (nguyên văn):
    «hãy đồng bộ các máy đều kiểu mới chứ k mỗi loại 1 kiểu» → bật Full Keyboard Access + cờ `key_dialogs` cho MỌI máy (04 khi làm được, 05 khi iPhone cắm lại), nút Setup tự bật để máy mới cũng vậy. Trước đó
    (nguyên văn): «dùng con trỏ rà rà thấy lâu quá, dùng full phím đc k» — đã trả lời: phím chỉ tới được hộp thoại hệ thống, trang web đăng nhập, bảng Apple; nút trong game thì không (chưa thử trên máy thật).
  - **12 đơn xong trên máy 02 tối nay:** job 67–73, 77–81 (có đơn 2 và 3 gói), coin đều khớp; job 74–76 không tồn tại trên web. Ví web lúc 01:18: 02 = 295,85 USD (giữ 13,67), 04 = 10 JPY, 05 = 432,13 USD.
  - Đợt 2 bộ canh tệp: người viết xong `6015f6b` ở `fix30\uifix2` (40 bộ test xanh; W1–W6 có test; `app/gui.py` không đổi). Giữ nguyên hành vi «thiếu hẳn `run.js` thì không `init()`» (ép chạy thì «Dừng tất cả»
    chết mà trang không thấy trạng thái máy). CHƯA kiểm độc lập / chưa gộp. Kênh lệnh qua Remio chạy lại được từ ~01:19 (bộ nhớ tạm laptop đọc được lại).
- **2027-01-02 22:40 — đơn thứ ba trên máy 02 `NG270102DAB01` (job 69, HAI gói) HOÀN TẤT 22:35: «1.500 Coin Sale» coin 10 → 1.510, «300 Coin» 1.510 → 1.810 (khớp cả hai); ví máy 02 trên web 389,59 → 378,51 USD
  (trừ đúng 11,08). Ba đơn thật liền nhau trên máy 02 bằng bản `8241906` đều xong (991 / 606 / 716 giây), chỉ job 67 treo một lần TRƯỚC mốc tiền. 22:36 cả máy 02 và 04 «Chờ đơn», không đơn nào chờ.**
  - Đây là đơn NHIỀU GÓI đầu tiên của máy 02 với cờ «bấm hộp thoại bằng phím» — chạy khi có người vận hành ngồi ở app. Máy 02 hiện do người đó bật; phiên AI không dừng, không bật lại.
  - **Kênh lệnh qua Remio HỎNG từ ~22:16:** cửa sổ Remio trên laptop tự nối lại phiên lúc đó (tiêu đề «Connected» đếm lại từ 0); từ đó đọc bộ nhớ tạm của laptop luôn báo «Requested Clipboard operation did
    not succeed» khi Remio là chủ bộ nhớ tạm → `rs2.sh` không đọc được câu trả lời (yêu cầu có thể vẫn sang được máy phụ). Chưa thử đóng / mở lại Remio (app của chủ dự án). Trong lúc kênh hỏng các lần thử của
    phiên AI (22:20 → 22:39, ~6 lần) có thể đã ghi đè bộ nhớ tạm của người đang dùng máy phụ — đã NGỪNG dùng kênh. Theo dõi đơn / máy vẫn đủ qua web (`ops/vps/q.sh`).
  - **Còn nợ khi kênh chạy lại:** đọc lịch sử bước của job 68 / 69 (số cú bấm «Purchase» / «Buy», dòng «lệnh mồi» / «không rõ»), đối chiếu sổ ví của tool với web (web: 02 = 378,51 USD, 04 = 10 JPY, 05 = 432,13 USD).
- **2027-01-02 22:25 — đơn thứ hai trên máy 02 `NG270102D76A1` (job 68, «1.500 Coin Sale» ×1) HOÀN TẤT 22:22: coin 80 → 1.580 (+1.500, khớp gói), không treo lần nào; ví máy 02 trên web 398,08 → 389,59 USD (trừ đúng 8,49).
  Máy 02 đang chạy đơn thứ ba `NG270102DAB01` (job 69, HAI gói: «1.500 Coin Sale» ×1 + «300 Coin» ×1, 11,08 USD) — có người vận hành ngồi ở app (họ bật máy 02 lúc 21:55 và đã gỡ treo job 67).**
  - Phiên AI chỉ theo dõi qua web (`tool_jobs`: `status` / `stage` / `hold_since` / `message`), không đụng máy 02. Kênh lệnh qua Remio (bộ nhớ tạm) từ 22:20 không trả lời (2 lần hết giờ, 1 lần rỗng) — có thể do
    người vận hành đang dùng máy phụ; KHÔNG dùng kênh này khi họ đang thao tác (bộ nhớ tạm dùng chung). Việc còn nợ khi máy rảnh: đọc lịch sử bước của job 68 / 69 (tìm «lệnh mồi» / «không rõ», số cú bấm
    «Purchase» / «Buy») và đối chiếu sổ ví của tool với web.
- **2027-01-02 22:13 — ĐƠN `NG2701022D123` (job 67) HOÀN TẤT trên máy 02: coin 22 → 822 (+800, khớp gói), ví máy 02 trên web 402,37 → 398,08 USD. Đơn thật ĐẦU TIÊN trên bản có lệnh mồi, và lần mua thật đầu tiên
  của máy 02 (FKA bật, cờ `key_dialogs` bật).**
  - 22:08:43 người vận hành bấm trong app «Tiếp tục từ bước «Vào gói 6. Tap chữ «Shop»»» → vào lại shop, 22:10:20 bấm lại gói «800» / «$4.29» → lần này bảng mua HIỆN (lần đầu 22:04 bấm xong 90 giây không
    thấy — nhiều khả năng cú bấm gói không ăn hoặc shop chưa sẵn sàng ngay sau «Download Latest Data»; không phải gói «đã mua rồi»).
  - **Chặng mua (đọc từ lịch sử bước):** «Purchase» bấm ĐÚNG 1 lần (bảng «800Coins(Paid477+Free323)» · «$4.29») → «Sign in with Apple ID» → kịch bản tự gõ mật khẩu ví → «Sign In» → hộp «You're all set» đóng
    bằng PHÍM («nhấn phím cách vào nút «OK» (1 lần ctrl tab)» — đường của `b049a74`, lần đầu chạy thật) → «Đã mua» → đọc coin khớp. Không có hộp «Confirmation → Buy» lần này. Cả đơn 986,7 giây (gồm ~2,5 phút treo).
  - **Lệnh mồi trong đơn này:** 2 dòng «↺ lệnh mồi trước «home»: lần 1/3 không có «pong» … → mồi lại» (21:58:19 ở hộp «konami.net»; 22:11:28 NGAY trong chặng mua, ở bước bấm «Sign In») — cả hai lần lệnh thật sau
    đó chạy bình thường. KHÔNG có dòng «board không phản hồi» / «không rõ lệnh» nào. (Job 66 hôm 01-01 hỏng đúng ở hộp «konami.net» vì mất một câu trả lời như vậy.)
  - 22:13:17 máy 02 nhận luôn đơn thứ hai của cùng khách `NG270102D76A1` (job 68, «1.500 Coin Sale» ×1, 8,49 USD). Dòng nhận đơn của tool ghi «ví còn 402,37 USD» trong khi web đã trừ còn 398,08 —
    cần đối chiếu sổ ví của tool với web sau khi đơn này xong (chỉ đọc).
  - **Đáng cân nhắc (chưa làm, cần chủ dự án quyết):** bước «Mua 1» bấm gói xong mà 90 giây không có bảng mua thì treo chờ người; vì chưa qua mốc tiền, có thể cho tool tự bấm lại gói 1–2 lần trước khi treo.
- **2027-01-02 22:06 — ĐƠN KHÁCH `NG2701022D123` (job 67, «800 Coin Sale» ×1, 4,29 USD) ĐANG TREO TRÊN MÁY 02 «kẹt sau đăng nhập», CHƯA trừ tiền (`purchase_touched=0`). Máy giữ tài khoản game của khách. CHỜ NGƯỜI XỬ LÝ.**
  - **Ai bật máy 02:** 21:55:16 có người bật máy 02 trong app (KHÔNG phải phiên AI — phiên này chỉ bật máy 04 lúc 21:39:36; chủ dự án chưa nhắn gì trong phiên). 21:56:42 máy 02 nhận đơn (khách quen, không phải
    tài khoản thử). Đây là đơn đầu tiên chạy trên bản có lệnh mồi (`8241906`), và là lần đầu máy 02 (FKA bật, cờ `key_dialogs` bật) đi tới chặng mua.
  - **Chặng đăng nhập: QUA HẾT** — hộp «konami.net» (chỗ hỏng ở job 66 hôm 01-01) bấm được ở 21:58:09–21:58:29; ngay trong bước đó nhật ký có «↺ lệnh mồi trước «home»: lần 1/3 không có «pong» … → mồi lại»
    (lệnh mồi hứng đúng một lần mất câu trả lời đầu tiên sau quãng nghỉ); gõ tài khoản / mật khẩu, khách nhập OTP 22:00 (vào 6 / 6 ô), «Đăng nhập thành công» 22:02:56 (còn 9 lượt chuyển dữ liệu).
    Lúc 21:57:21 bước dọn hộp thoại đầu game chờ 32 giây rồi hỏi AI, AI không trả lời được (khoá OpenAI sai — việc cũ) nhưng bước vẫn xong.
  - **Chặng mua: DỪNG TRƯỚC mốc tiền.** 22:04:11 bấm gói «800» có «$4.29» (bước báo xong); 22:04:22 → 22:05:54 chờ 90 giây KHÔNG thấy bảng mua «App Store» → «chưa bấm «Purchase», chưa thể trừ tiền» → 22:06:01 treo
    trên web ở bước «Mua 1» («tiếp tục từ một bước / nạp tay / huỷ + hoàn»). Không có dòng «board không phản hồi» / «không rõ» nào. `hold_notified_at` trên web còn NULL (chưa thấy báo Telegram).
  - **Chưa biết vì sao bảng mua không hiện** (phiên AI không được xem màn hình máy đang giữ tài khoản khách). Khả năng: (1) gói «Sale» chỉ mua MỘT lần mỗi tài khoản game — tài khoản này đã mua rồi thì bấm không ra
    bảng mua (nhật ký 22:03:05: pool chưa khai `list_start` / `list_end` nên KHÔNG kiểm trước gói «1 lần»; web không có đơn cũ nào của tài khoản game này); (2) cú bấm gói trượt; (3) hộp của Apple (đăng nhập /
    mật khẩu) hiện thay cho bảng mua — lần đầu máy 02 thử mua thật. Người xem máy cần nhìn màn hình iPhone 02 rồi chọn: «Tiếp tục từ bước «Mua 1»» (an toàn: tool chưa bấm «Purchase»), nạp tay, hoặc huỷ + hoàn.
  - **Đơn thứ hai của cùng khách** `NG270102D76A1` («1.500 Coin Sale» ×1, đặt 21:59:25) đã trả tiền, CHƯA máy nào nhận: máy 02 đang treo, máy 04 ví 10 JPY, máy 05 nghỉ.
  - Phiên AI KHÔNG đụng máy 02, không tiếp tục / huỷ / hoàn đơn; chỉ đọc nhật ký + web, đã báo chủ dự án trong phiên (thông báo đẩy chỉ tới được màn hình laptop).
- **2027-01-02 21:40 — ĐÃ GỘP + CÀI `8241906` (sửa «giao diện app vỡ») lên máy phụ; 3 / 3 lần mở app trên bản mới đều hiện đúng; máy 04 «Chờ đơn» trở lại 21:39:36, web thấy nó xin đơn. Máy 02 VẪN DỪNG, máy 05 nghỉ.**
  - **Đổi gì:** `app/gui.py` (`_deepen_ui_queue`, gọi ngay trước `webview.start()`: bọc `webview.http.make_server` để máy chủ tệp của cửa sổ có hàng chờ kết nối 128 thay vì 5), `app/web/index.html` (luật ẩn / hiện
    trang nội tuyến + bộ canh tệp: CSS hỏng → nạp lại tại chỗ ≤ 5 lần; thiếu tệp JS lúc khởi động → tự tải lại trang ≤ 3 lần, hoãn khi người dùng đang bận; hết lượt → dải lỗi nêu tên tệp), `app/web/main.js`
    (hoãn `init()` khi thiếu tệp), `app/web/style.css` (dấu «đã áp dụng» ở dòng cuối), `app/web/_test.html`, test mới `test_ui_assets.py` (40 ca), `test_menuguard.py` (ghim một ngoại lệ cho `gui._deepen_ui_queue`).
  - **Kiểm trước khi gộp:** kiểm độc lập «ĐƯỢC GỘP + CÀI» (mục 20:35). Lượt của mình trên cây ghép (main + diff): 41 / 42 bộ xanh + `test_buyfix` 331 + `test_api_mode` 2718 / `--old-shop` 2145; bộ còn lại
    (`test_menuguard`) đỏ ở cây đó, người viết sửa ĐÚNG MỘT tệp test (`889bd2c`), chạy lại trên cây cuối 47 / 47; cây được gộp trùng cây đã chạy test (script gộp có cổng so mã băm cây `app/`).
  - **Cài 21:32:** đếm `KET LUAN: DAT`, cổng đọc `CONG DOC: DAT`, sao lưu `backup-v2026.12.19.1-157-g1761fe5-20270102-213251`, bộ cập nhật chép đúng 7 tệp. Không đụng `hands.py` → không chạy lại cổng board.
  - **Nhìn cửa sổ WebView2 THẬT (ảnh chụp cửa sổ Remio, scratchpad `o0102\mo*.jpg` — có tên hiển thị của máy, chỉ để tại chỗ):** mở 21:33:04, 21:35:05, 21:37:14 — mỗi lần chụp ở ~30 giây và ~80–90 giây:
    cả 6 ảnh đúng MỘT trang «Theo dõi», đúng kiểu, «Đã kết nối», không dải lỗi; nhật ký app không có dòng «không nới được hàng chờ…». Ảnh thứ 7 sau khi bật máy 04: vẫn đúng. Hai lần mở gần nhất của bản CŨ
    (17:49, 19:30) đều vỡ. **Đây là «3 / 3 lần mở sạch», KHÔNG phải «đã chứng minh gốc lỗi trên máy phụ»:** lỗi vốn thất thường, và cửa sổ lành không cho biết là nhờ hàng chờ 128 hay nhờ trang tự chữa êm.
  - Lần đóng app thứ hai (21:34:51, lúc app mới mở 1 phút 47 giây) mất hơn 5 giây mới tắt hẳn (bước đếm báo «app chưa tắt hẳn», vài giây sau tự hết, mở lại bình thường); lần đóng thứ ba ≤ 6 giây. Chưa rõ có
    liên quan bản mới không — lần cài tới để ý.
  - **Lùi `8241906` → `1761fe5`:** chỉ chép ngược code (thư mục sao lưu trên), không đụng dữ liệu. Dấu hiệu buộc lùi + phần còn nợ sửa (W1–W5): mục 20:35. `packaging/smoke.sh` chưa chạy `test_ui_assets`.
  - **Ba phép kiểm bổ sung 21:45 → 21:47 (máy 04 đang «Chờ đơn», không có đơn mở):** (1) bấm «Tải lại GD» trên bản MỚI qua Remio → 50 giây sau trang «Theo dõi» hiện lại đúng kiểu, «Đã kết nối», không dải lỗi
    (lệnh `reload_ui` thật chạy được với trang mới), máy 04 vẫn xin đơn; (2) `farm status` lấy nhật ký từ `runner.log_tail` — nơi `_ui_log` ghi vào — nên việc KHÔNG thấy dòng «không nới được hàng chờ…» là có nghĩa;
    (3) đối chiếu ví (CLAUDE.md §5.8, cho cả hai lần cài tối nay): tool 02 = 402,37 USD, 04 = 10 JPY, 05 = 432,13 USD — khớp bảng `farm_wallets` trên web.
  - **VIỆC PHẢI LÀM KHI CÓ ĐƠN ĐẦU TIÊN (job > 66) trên máy 04:** đây là lần mua đầu tiên có dòng `ping` ở giai đoạn mua — đọc lịch sử bước của đơn đó (`app\data\history\may-iPhoneFarm-04.jsonl`): tìm «lệnh mồi» /
    «không rõ», đếm số cú bấm «Buy», rồi mới coi là chạy thường. Tới 21:47 chưa có đơn thật nào chạy trên bản có lệnh mồi (mới chứng minh trên board thật lúc app đóng + mô phỏng).
- **2027-01-02 20:35 — bản sửa giao diện `889bd2c` (bản sao tạm `fix30\uifix`, CHƯA gộp): kiểm độc lập kết luận «ĐƯỢC GỘP + CÀI», không CRITICAL. CÒN NỢ SỬA W1–W5 (dưới).**
  - **Gốc lỗi dựng lại được trong phòng thử (người kiểm tự làm):** không `accept`, mở 150 kết nối → máy chủ của pywebview nhận 5, bản nới nhận 129. Trang thật trên lớp máy chủ của pywebview, luồng nhận
    đứng 0,02 giây → mất `style.css` trước tiên, 9 trang chồng nhau, 3 / 3 lần; đã nới: đứng 0,1 và 0,5 giây đủ tệp 3 / 3, đứng 5 giây vẫn đủ tệp. Vì sao luồng nhận khựng trên máy thật: VẪN là giả thuyết.
  - **Không tìm ra ca «báo oan» nào ở app khoẻ** (mở bằng `file://`, `_test.html`, cầu nối tới muộn, tệp chậm 25 giây, lỗi lúc chạy về sau…): không tự tải lại, không chặn `init()`, không dải lỗi.
    Luật ẩn / hiện nội tuyến: ~840 thuộc tính của hơn 1.000 phần tử trên cả 9 trang không khác bản cũ (`[hidden] … !important` vốn có ở `style.css:7`).
  - **`gui.py`:** an toàn (gọi hai lần không bọc chồng, `wsgiref` / `TCPServer` không đổi, `--web` thoát trước chỗ đó, lỗi chỉ ghi nhật ký). Ngoại lệ ghim trong `test_menuguard.py` không làm yếu phần bảo vệ
    cửa sổ .NET của luật; người kiểm chọn cách này hơn «dời sang mô-đun được miễn» và «đặt `WSGIServer.request_queue_size` cho cả tiến trình».
  - **NỢ SỬA — chỉ xảy ra khi có tệp hỏng thật trên đĩa hoặc chậm hơn 20 giây:**
    W1 kẹt mãi ở «Trang sắp tự tải lại…» (`index.html` ~101–107: `decided` chỉ bật một lần; tái hiện: hai tệp vuexy chậm 25 / 28 giây + `esp.js` rớt một lần + cầu nối tới sau sự kiện `load`) — nút «Tải lại GD» vẫn
    chạy nhưng dải lỗi không nhắc; W2 tệp CSS hết lượt mà về muộn thì dải «trang hiện sai kiểu» không tự cất; W3 thiếu HẲN một tệp phụ (`wallets.js` / `ai.js` / `esp.js`) thì bản cũ còn dùng được phần lớn,
    bản mới không chạy `init()` (chỉ khi tệp hỏng trên đĩa — tức lỗi lúc cài; rớt một lần thì tự chữa); **W4 có một đường tải lại trang SAU `init()`** (`index.html` ~115–116: thiếu mãi `menu.js` của vuexy VÀ
    app mất hơn 8 giây mới điều hướng; bình thường 0,2 giây) — trái đề bài «chỉ tự tải lại trước `init()`»; W5 chốt chưa có test giữ: lời gọi `_deepen_ui_queue()` trong `gui.main` (đáng thêm nhất — ghép vào
    ca kiểm thứ tự sẵn có của `test_menuguard`), `A.busy`, kiểm thông báo đang hiện, `API_MS`, luật `[hidden]` nội tuyến. Thêm: tệp JS chậm 40 giây mọi lần → tải lại đủ 3 lần, 150 giây mới vào app.
  - **Chưa thử:** WebView2 trong app thật (phải nhìn khi cài), WebKit của macOS (đọc mã: có thể thừa vài lần nạp CSS, không chặn `init()`).
  - **Dấu hiệu buộc lùi bản sau khi cài:** «Thiếu tệp giao diện» / «Trang sắp tự tải lại…» không hết sau khi bấm «Tải lại GD» và mở lại app một lần, hoặc trang tự tải lại khi đang dùng. Lùi = chỉ chép ngược code.
- **2027-01-02 20:12 — cửa sổ app trên máy phụ LẠI VỠ sau lần mở 19:30:08 (lần mở để cài `1761fe5`) — lần thứ hai trong hôm nay (lần trước: mở 17:49 → ảnh của chủ dự án ~18:00), lần thứ ba trong ba ngày.**
  - Nhìn qua ảnh chụp cửa sổ Remio (`ops/remio/rc.sh get-app-state`) lúc 20:10: đang chọn «Theo dõi» mà đầu trang là trang «Hệ thống» (`view-overview` — trang ĐẦU TIÊN trong `index.html`) với chữ xếp dọc;
    kiểu của vuexy vẫn có, «Đã kết nối», máy 04 vẫn «Chờ đơn» và xin đơn đều. Tức đúng kiểu `style.css` không được áp dụng → mọi `.view` hiện theo thứ tự trong trang.
  - Gỡ tại chỗ: bấm «Tải lại GD» qua Remio (20:11) → 20:12 trang «Theo dõi» hiện đúng kiểu, danh sách máy + lịch sử đủ. Ảnh trước / sau để tại scratchpad `o0102\` (có tên hiển thị của máy → không đưa vào repo).
  - Hai lần mở app gần nhất đều vỡ → sau khi cài bản sửa giao diện, lần mở đầu tiên là phép thử thật: chụp cửa sổ TRƯỚC khi bật máy 04 (một trang, «Đã kết nối», không dải lỗi).
  - Bản sửa giao diện: lượt test đầy đủ của mình bắt được 1 ca đỏ — `test_menuguard.py` (luật «ngoài `menuguard.py` không tệp nào nhập gì từ bên trong pywebview») vì `gui._deepen_ui_queue` có
    `from webview import http`. Người viết sửa bằng `889bd2c` (chỉ đổi test đó: ghim ĐÚNG MỘT ngoại lệ theo tệp + hàm + câu nhập + cách dùng, 15 kiểu gần giống vẫn bị bắt); chạy lại trên cây ghép cuối 47 / 47.
    Đang chờ kết luận kiểm độc lập (đề bài scratchpad `cmds\VERIFY_UI.md`, đã báo thêm phần này) + phần còn lại của lượt test (`fix30\res_ui`). Script gộp có cổng: scratchpad `d30\merge11.sh 889bd2c`.
- **2027-01-02 19:32 — ĐÃ GỘP + CÀI `1761fe5` («lệnh mồi») lên máy phụ; máy 04 «Chờ đơn» trở lại, web thấy nó xin đơn. Máy 02 VẪN DỪNG (chờ chủ dự án), máy 05 nghỉ.**
  - **Đổi gì (chỉ `app/hands.py`):** trong `Hands._begin`, trước một lệnh thao tác (`click`, `rclick`, `down`, `key`, `combo`, `type`, hoặc mạch bắt đầu bằng `move` / `home`) mà cổng serial đã im quá
    `PRIME_IDLE` = 0,1 giây (không gấp, không giữa cử chỉ, sổ `_pending` trống) thì gửi `ping`, chờ «pong» ≤ 0,25 giây, tối đa 3 lần; có «pong» là ghi lệnh thật NGAY. Không «pong» nào → lệnh thật vẫn đi
    như trước + ghi nhật ký. Chạy cả ở giai đoạn mua (chủ dự án chốt 14:17: chỉ thêm dòng `ping`, không thêm / bớt / đổi thứ tự lệnh bấm, phím, gõ). `PRIME_IDLE = None` / `0` = tắt hẳn, từng byte như `badda09`.
  - **Kiểm trước khi gộp:** người kiểm độc lập (đề bài scratchpad `cmds\VERIFY2.md`) kết luận «ĐƯỢC GỘP + CÀI», không CRITICAL / WARNING; tự chạy board giả mức byte: 309.852 ca không rớt Bluetooth — 0 khác về
    lệnh bấm / phím / gõ; 978.480 ca có rớt Bluetooth — 0 thao tác chạy hai lần; giai đoạn mua so `badda09` (lọc `ping`): 2.800 + 2.000 + 2.000 phần và 250 đơn qua `jobflow` — 0 khác về lệnh; công tắc tắt: 0 khác
    tới từng thao tác cổng; đột biến bắt 22 / 27 (3 cái không đổi hành vi, 2 cái là lỗ test N5). Lượt của mình trên đúng cây đã gộp: 41 / 41 bộ + `test_buyfix` 331 + `test_api_mode` 2718 / `--old-shop` 2145.
  - **Board thật:** bản ứng viên 17:06 → 17:46 (mồi TẮT mất 18 / 760, BẬT 0 / 760). **Cổng sau cài, bằng chính bản ĐÃ CÀI, app đóng, 19:11 → 19:28** (`lat8.py`: 320 vòng mỗi board, nghỉ 1–5 giây rồi một lệnh
    nhích con trỏ): lệnh thật mất câu trả lời 0 / 640; `ping` 320 + 321; «pong» mất 0 (board 02) + 1 (board 04, mồi lại lần hai là được); hết lượt 0; bộ đếm `cmds=` khớp. Nhật ký chỉ có đúng 1 dòng, là dòng «pong» mất.
  - **Cài:** đếm `KET LUAN: DAT`, cổng đọc `CONG DOC: DAT` (bộ đọc dấu «¥» dùng được), sao lưu `backup-v2026.12.19.1-152-gbadda09-20270102-191108`; app đóng 19:10:50 → 19:30:08 (không có đơn chờ); máy 04 bật 19:32:03.
  - **Hệ quả ở giai đoạn mua — ĐÃ BÁO chủ dự án (~18:35, sau câu «xong thì cài cả 2 lên máy phụ luôn»), CHƯA có lời xác nhận riêng:** trước đây mất câu trả lời đúng lúc bấm thì bước dừng ở «không rõ» và đơn vào
    đối soát; nay câu trả lời hầu như không mất nên bước đi tiếp theo luật bấm lại SẴN CÓ khi hộp còn đó (vd «Buy» tối đa 2 lần). Lệnh mồi không sinh cú bấm nào; số cú bấm thực tế ở những lần trước kia bị dừng có thể tăng.
  - **Còn lại đã biết (ghi chú của người kiểm, không chặn cài):** N1 «pong» về muộn + «pong» kế bị cụt mất dấu xuống dòng dính vào câu trả lời thật → lệnh đã chạy bị báo «không rõ» (thận trọng hơn, không bấm đôi);
    N2 dòng `ping` hỏng trên đường xuống board → board trả `ERR cmd?`, lệnh thật không chạy, tool báo lỗi / «không rõ» (chưa từng thấy hỏng chiều đi trên board thật); N4 cờ đo `--wake none`; N5 hai lỗ nhỏ của
    `test_prime` (dòng trừ `_strays`; dòng «đọc được dòng thì tính là cổng vừa hoạt động»). Mồi KHÔNG xoá được lỗi: nhịp gửi liền nhau vẫn mất ~1 / 3.000; mất đúng lúc «Buy» thì đơn vẫn vào đối soát.
    **Chưa giải thích:** «pong» của lệnh mồi (là câu trả lời ĐẦU TIÊN sau quãng nghỉ) mất ít hơn hẳn câu trả lời của lệnh thật đi đầu: 1 / 641 lần này, 4 / 535 lúc 17:06 → 17:46, so với 18 / 760 khi không mồi.
  - **Lùi `1761fe5` → `badda09`:** chỉ chép ngược code (thư mục sao lưu trên), không đụng dữ liệu. Nhật ký bản này có dòng «lệnh mồi trước «…»: lần n/3 … → mồi lại» là BÌNH THƯỜNG (đúng thứ nó sinh ra để hứng);
    nhiều dòng «… → thôi mồi, vẫn gửi lệnh như thường» thì xem cáp / cổng USB của board.
  - **Chuẩn bị cho đợt giao diện:** máy phụ dùng pywebview 6.2.1, `webview/http.py` trùng từng byte với bản trên laptop (đã so mã băm) → đường bọc `make_server` của bản sửa giao diện áp dụng như ở phòng thử.
  - **Việc ghi lại, chưa làm:** người kiểm lưu ý (N6) HANDOFF của repo PUBLIC có ghi số dư ví các máy (không kèm tên / tài khoản) — đang giữ như cũ, chờ ý chủ dự án; `packaging/smoke.sh` không chạy `test_ui_assets`
    (khi bản sửa giao diện vào main thì nên thêm).
- **2027-01-02 18:10 — GIAO DIỆN APP LẠI «VỠ» (chủ dự án gửi ảnh: mọi trang hiện chồng nhau, bảng ESP32 thành chữ xếp dọc) — lần hai, sau lần 31-12 12:47; cả hai đều ngay sau một lần mở lại app.**
  - **Đọc mã:** trang ẩn / hiện CHỈ bằng luật trong `app/web/style.css` (`.view { display: none } .view.active { display: block }`); trong ảnh kiểu của vuexy vẫn có → khớp với «`style.css` không được nạp /
    áp dụng trong lần mở đó». Trang không có phép kiểm «tệp của mình đã nạp đủ chưa». pywebview dựng máy chủ HTTP cục bộ lúc app đang khởi động nặng. Nguyên nhân kích hoạt CHƯA chứng minh.
  - **Gỡ tại chỗ:** bấm «Tải lại GD» ở thanh trên cùng (cạnh «Dừng tất cả») — nạp lại giao diện, không dừng máy. Máy / đơn không bị ảnh hưởng.
  - **Đang cho sửa** ở bản sao tạm `fix30\uifix` (đề bài: scratchpad `cmds\BRIEF_UI.md`): tìm gốc, trang tự kiểm + tự nạp lại tệp CSS / JS thiếu, luật ẩn / hiện trang tối thiểu nội tuyến trong
    `index.html`. Phải qua kiểm độc lập + test giao diện rồi mới cài (chung đợt «lệnh mồi» nếu kịp).
  - Bản «lệnh mồi» ứng viên `1cc2f28` (nhánh cục bộ `prime-da-kiem`) đã thử trên hai board thật 17:06 → 17:46 (760 vòng mỗi board, nghỉ 1–5 giây, xen kẽ): mồi TẮT mất 9/380 + 9/380, mồi BẬT 0/380 + 0/380,
    bộ đếm `cmds=` khớp. Sau mỗi lần mất câu trả lời, mồi ngừng tới khi một câu trả lời KHÁC TÊN dọn sổ `_pending` (luật «sổ còn lệnh chưa trả lời thì không mồi» của người viết). Đang kiểm độc lập + chạy đủ test.
- **2027-01-02 15:10 — chủ dự án chốt (14:17, nguyên văn): «thêm lệnh mồi đi, xong thì cài luôn».** Đang cho viết ở bản sao tạm `fix30\prime` (đề bài: scratchpad `cmds\BRIEF2.md`); CHƯA gộp, CHƯA cài.
  - **Thử nguyên mẫu trên board thật trước khi viết** (14:19 → 14:59, app đóng, `lat6.py`): 760 vòng mỗi board, nghỉ 1–5 giây, xen kẽ. KHÔNG mồi: câu trả lời của lệnh thật mất 3/380 (board 02) và 4/380
    (board 04). CÓ mồi (`ping`, chờ `pong` ≤ 0,25 giây, không thấy thì `ping` lại, tối đa 3, rồi mới gửi lệnh thật): 0/380 và 0/380; `pong` đầu mất 2 và 1 lần, lần nào `ping` thứ hai cũng có `pong`.
  - **ĐÍNH CHÍNH mục 04:45:** câu «board 02 nhạy hơn board 04 (02 mất từ 0,6 giây, 04 chỉ khi nghỉ > 4 giây)» dựa trên 6 sự kiện so với 0 — KHÔNG đứng vững: ở bài này board 04 mất 4/380 với quãng nghỉ
    1–5 giây. Hai board mất câu trả lời đầu tiên sau nghỉ với tỉ lệ cùng cỡ (~1–3%). Máy 02 lộ lỗi nhiều hơn trong lịch sử vì chỗ lộ ra (hộp hệ thống không nhận cú bấm, đường «bấm bằng phím»), không
    phải vì đường USB của nó tệ hơn rõ rệt.
  - **Lời hứa cũ bị thay thế:** «giai đoạn mua giữ y hệt bản cũ» (mục 02:22) KHÔNG còn đúng từ quyết định 14:17 — lệnh mồi hoạt động cả ở giai đoạn mua: thêm dòng `ping` (không gửi gì lên iPhone) và
    một độ trễ có trần trước lệnh thao tác; mọi lệnh bấm / phím / gõ, thứ tự và số lần phải giữ nguyên như `badda09` (đây là điều người kiểm độc lập phải chứng minh). Bộ đếm `cmds=` vẫn không dùng ở giai đoạn mua.
  - **Lệnh mồi không xoá hẳn việc mất câu trả lời:** nó đưa tỉ lệ về mức «gửi dồn» (đo được ~1 / 3.000 lệnh). Mất đúng ở nút mua thì đơn vẫn vào đối soát như cũ.
  - 15:05 mở lại app, 15:06 bật riêng máy 04. Máy 02 vẫn DỪNG.
- **2027-01-02 04:45 — ĐÃ KHOANH ĐƯỢC LỖI «board không phản hồi»: câu trả lời ĐẦU TIÊN sau một quãng board nghỉ bị mất trên đường USB về máy tính; lệnh gửi NGAY SAU nó không bao giờ mất.**
  Đo với app đóng (02:29 → 04:40, bốn đợt, giữa các đợt có mở lại app vài phút; không có đơn nào tới), script tạm `lat3.py` / `lat5.py`, lệnh vô hại qua chính `Hands.send(wait=0.5)`, công tắc bộ đếm TẮT (đo thô),
  mỗi vòng: nghỉ → 3 lệnh liền nhau. Lần nào mất câu trả lời bộ đếm `cmds=` của board cũng khớp (board ĐÃ chạy lệnh), và câu trả lời không về muộn (chờ thêm 2,5 giây vẫn không có).
  | Lượt (nghỉ 3–8 giây rồi gửi) | Board 02 (fw 4): lệnh 1 / lệnh 2 / lệnh 3 | Board 04 (fw 3) |
  |---|---|---|
  | `move` → `move` → `up`, cài đặt gốc | 9/380 · 0 · 0 | 3/380 · 0 · 0 |
  | như trên, đã TẮT «USB selective suspend» của Windows | 9/200 · 0 · 0 | 4/200 · 0 · 0 |
  | như trên, cài đặt gốc, KHÔNG cấu hình lại cổng (pyserial) | 3/200 · 0 · 0 | 5/200 · 0 · 0 |
  | `ping` → `move` → `move` (lệnh đầu không đụng Bluetooth) | 3/200 · 0 · 0 | 4/200 · 0 · 0 |
  - **Theo độ dài quãng nghỉ** (`ping` → `ping`, 110 vòng mỗi mức 0,15 / 0,3 / 0,6 / 1 / 2 / 4 giây): board 02 mất câu đầu 0 / 0 / 1 / 1 / 1 / 3; board 04: 0 ở mọi mức (0/660). Câu thứ hai: 0 ở cả hai.
    → board 02 bắt đầu mất từ quãng nghỉ ~0,6 giây, board 04 chỉ mất khi nghỉ lâu hơn ~4 giây. App thường nghỉ 1–4 giây (chụp màn hình + đọc chữ) trước mỗi cú bấm / phím → máy 02 dính, máy 04 gần như không.
  - **Đã loại:** firmware (v3 và v4 như nhau; nạp lại không đổi), Bluetooth / iPhone (`ping` cũng mất), tiết kiệm điện USB của Windows (tắt không đỡ — ĐÃ TRẢ về như cũ: AC = DC = 1), việc pyserial cấu hình lại cổng
    mỗi lần đặt `timeout`, tải CPU. **Chưa biết** cơ chế vật lý. Khác nhau giữa hai board: board 02 (COM10) nằm chung một hub USB với hai board khác, board 04 (COM5) ở hub khác; cả hai đều qua hai tầng hub.
    Mỗi board còn có `DeviceSelectiveSuspended=1`, `SelectiveSuspendTimeout=10000` trong registry của trình điều khiển CP210x 11.2.0.167 (chưa thử tắt).
  - **Vì sao lịch sử máy 04 không có lời báo này:** cú bấm «không rõ» mà màn hình đổi đúng thì bước vẫn xong, lệnh di chuột mất câu trả lời thì tự gửi lại — không để lại lời báo. Máy 02 lộ ra vì hộp hệ thống
    của nó hay không nhận cú bấm (hộp còn đó → bước hỏng) và vì đường «bấm bằng phím» gửi phím ngay sau quãng chụp màn hình. ĐÍNH CHÍNH mục 20:46: câu «máy 02 lỗi nhiều vì bị chạy thử nhiều» là sai.
  - **Đề xuất, CHƯA làm (chờ chủ dự án):** (a) phần mềm — trước một lệnh bấm / phím / gõ mà board đã nghỉ quá ~0,3 giây thì gửi một `ping` «mồi» (không gửi gì lên iPhone; mất câu trả lời của `ping` thì vô hại) rồi mới
    gửi lệnh thật; dùng được cả ở giai đoạn mua vì không thêm cú bấm / phím nào, chỉ thêm dòng `ping` — phải qua viết + kiểm độc lập + đủ test như mọi lần; (b) phần cứng — nhờ người ở máy phụ đổi chỗ cắm USB của
    board 02 với board 04 rồi đo lại (`lat5.py`) để biết do cổng / hub hay do board.
- **2027-01-02 02:22 — MÁY PHỤ ĐÃ CÀI `badda09` (`v2026.12.19.1-152-gbadda09`): mất câu trả lời của board thì hỏi BỘ ĐẾM LỆNH `cmds=` để biết chắc lệnh đã chạy. Chỉ máy 04 nhận đơn; máy 02 VẪN DỪNG (chờ chủ dự án).**
  - **Đổi gì (so với `b049a74` / `e424658`):** `app/hands.py` (đếm mọi dòng ghi ra cổng ở `_begin`; mốc = câu `status` nguyên vẹn mà app vốn đã hỏi; sau một kết quả «không rõ» chỉ gửi `status`, tối đa 4 câu;
    đủ điều kiện ở `_doubt` thì trả ra như câu trả lời nguyên vẹn; áp dụng cho `click` / `rclick` / `down` / `up` / `home` / `move` / `key` / `combo`, KHÔNG cho `type`), `app/stepexec.py` (`_listen` gắn công tắc
    `may_prove = not money(nav)` + ghi nhật ký; `look_on`: `tap_if` ngoài giai đoạn mua nhìn lại + thử tiếp sau «không rõ» khi `repeat` khai ở bước; đầu bước hỏi lại mốc khi mất), test mới
    `app/tests/test_cmd_counter.py` (101 ca; tự bỏ qua phần đối chiếu nếu lịch sử git thiếu `e424658`), sửa 1 ca ở `test_key_dialogs.py` + 1 ca ở `test_api_mode.py` (hai ca cũ đòi «dừng ngay» ở bước có `repeat`).
    Nhánh CỤC BỘ `cmds-da-kiem` = `9884320` (bản sao tạm `fix30\cmds`).
  - **GIAI ĐOẠN MUA GIỮ Y HỆT BẢN CŨ** (quyết định của trợ lý, theo lời đã nói với chủ dự án «chặng mua không thêm cú bấm nào»): `money(nav)` đúng thì không dùng bộ đếm, không gửi thêm câu `status` nào,
    mọi dòng ghi lúc mua làm mất mốc; công tắc chưa gắn = coi như đang mua. Ở bản đầu của người viết, «đã chạy» ở chặng mua cho phép bấm tiếp tới trần của đường bình thường — đã bỏ.
  - **Đã kiểm:** người viết: mọi bộ đạt (`test_cmd_counter` 101, `test_late_reply` 59, `test_board` 44, `test_key_dialogs` 268, `test_mcp` 254, `test_otp_boxes` 61, `test_pointerfix` 36, `test_usb_reopen` 56,
    `test_nav` 408, `test_api_mode` 2718 + `--old-shop` 2145, `test_buyfix` 331), đối chiếu chặng mua với `e424658` 10.000 kịch bản nhồi lỗi 0 khác, đột biến công tắc 17/17. Kiểm độc lập (board giả tự viết
    theo `handle()` của firmware): «ĐƯỢC GỘP + CÀI», không CRITICAL; chặng mua y hệt (4.000 lượt gói + 500 lượt cả chặng), `status` không bao giờ nằm giữa nhấn và nhả, 4.791 lần «đã chạy» đều đúng với các
    kiểu lỗi đã thấy trên board thật, không thao tác nào chạy hai lần; với đúng các kiểu lỗi đã thấy thật, số cú bấm ở một hộp mua của bản mới không bao giờ nhiều hơn bản cũ (30.000 chặng). Lưu ý (N3): chặng mua chỉ y hệt khi VÀO mua với cùng trạng thái sổ `_pending`; nếu chặng trước mua có lần «không rõ» đã được phân định thì sổ của bản mới sạch hơn, chuỗi lệnh lúc mua có thể lệch về giờ gửi. Lượt riêng của
    trợ lý trên bản sao sạch: 40/40 tệp test, `test_buyfix` 14 phần 331, `test_api_mode` 2718, `--old-shop` 2145.
  - **Thử trên BOARD THẬT lúc cài (app đóng, lệnh vô hại):** board 02 (fw 4) và 04 (fw 3): câu `status` khớp mẫu chặt, có mốc; giả lập mất câu trả lời ở phía máy tính → `send` trả «OK move» sau ~1 giây, chỉ
    gửi thêm 2 câu `status`, nhật ký «không rõ lệnh «move» đã chạy chưa … bộ đếm của board +23 / đã ghi 23 dòng → lệnh ĐÃ CHẠY»; với công tắc giai đoạn mua → trả rỗng như cũ, không gửi thêm dòng nào.
  - **Còn lại đã biết, KHÔNG chặn cài:** (W1) dòng lệnh bị HỎNG CHỮ trên đường tới board + câu `ERR` của board cũng mất (hai lỗi trùng một lệnh) → bộ đếm vẫn khớp, tool tưởng đã chạy; chỉ ngoài giai đoạn mua,
    không gây bấm đôi, nặng nhất là bước gõ có `clear` gõ nối vào chữ cũ; chưa từng thấy «hỏng chữ chiều đi» trên board thật; chú thích ở `hands.py` (khối «Vì sao phép so BẰNG là đủ») nói quá — cần sửa; hết
    gốc thì firmware phải đếm cả dòng bị ERR. (W2) ERR của dòng rác bị đọc thành lời từ chối của lệnh đã chạy: có sẵn ở bản cũ, bản mới nhiều hơn ~5% trong phép nhồi lỗi (sổ `_pending` sạch hơn). (N1) nhật
    ký có thể ghi chữ «space» của `OK key space` về muộn. (N2) board chết hẳn: mỗi lần «không rõ» ngoài giai đoạn mua chậm thêm ~3 giây, lúc đó nút «Dừng» không cắt được. **Lỗ CÓ SẴN ở cả bản cũ (việc
    riêng, chưa làm):** «OK click» cụt đầu + Bluetooth rớt ngay sau cú bấm + một dòng nhích bị vỡ đôi → `click_once` tưởng cú bấm bị từ chối và gửi lại (bấm đôi, kể cả ở hộp mua); cần có dòng vỡ đôi — chưa
    từng thấy trên board thật (60.000 chặng không có dòng rác / vỡ đôi: 0 ca).
  - **Cài:** 02:18 không đơn mở → dừng máy, census «KET LUAN: DAT», chép 5 tệp, sao lưu `backup-v2026.12.19.1-142-gb049a74-20270102-021902`, «CONG DOC: DAT» (ví 02 = 402,37 USD, 04 = 10 JPY, 05 = 432,13 USD — khớp
    web), mở app 02:19:53, 02:21:09 bật RIÊNG máy 04, 02:22 «Chờ đơn» + web thấy xin đơn (máy 04 ngừng xin đơn ~4 phút, không có đơn tới). Không vá dữ liệu. **LÙI về `b049a74`: chỉ chép ngược code.**
  - **Đọc nhật ký:** dòng «không rõ lệnh «…» đã chạy chưa … → lệnh ĐÃ CHẠY» là bình thường (câu trả lời của board mất, bộ đếm xác nhận); «→ vẫn KHÔNG RÕ: …» ghi kèm lý do (giai đoạn mua / chưa có mốc / bộ đếm
    không khớp / board có trả ERR…). Nhiều dòng «vẫn KHÔNG RÕ: bộ đếm … không khớp» = lệnh thật sự không tới board → xem cáp / cổng USB.
  - **Máy 02:** chủ dự án đã chọn «Để dừng» tới khi sửa xong và (12:52) «Thử 1 đơn có người xem» cho lần mua đầu → vẫn DỪNG, chờ chủ dự án nhắn. Ví máy 04 trên web còn 10 JPY (chủ dự án cần sửa).
- **2027-01-01 20:46 — ĐO LẦN HAI BẰNG CHÍNH LỚP `Hands` CỦA APP + BỘ ĐẾM LỆNH CỦA BOARD; chủ dự án chọn (hộp chọn ~20:20) «Sửa phần mềm» và «Để dừng» máy 02.**
  - **Đính chính mục 18:06:** «rơi chữ trên đường USB» mới là điều thấy ở bài đo ĐỌC THẲNG cổng; trong app, dòng trả lời cụt đầu sẽ ra lời báo «board trả lời lạ…», còn 15 lần của máy 02 đều là
    «board không phản hồi» (KHÔNG có dòng nào tới trong 0,5 giây). Nên phải đo lại bằng đúng đường đọc của app.
  - **Cách đo** (app đóng 20:33 → 20:44; script tạm `lat2.py`): 4 lượt × 1.800 lệnh vô hại mỗi board qua `Hands.send(…, wait=0.5)`, trước và sau mỗi lượt đọc `status` và so `cmds=` của board với số dòng đã
    ghi ra cổng. Kiểu A = y như app (mỗi lần đọc đặt lại `timeout` → pyserial 3.5 cấu hình lại cổng, ~5.000 lần / lượt); kiểu C = không cấu hình lại cổng. Hai lượt cuối chạy lúc máy phụ bị ép tải CPU
    (8 tiến trình bận / 6 lõi).
  - **Kết quả:** board 02: 2 / 7.200 lệnh «không có trả lời» (0,57 và 0,61 giây), board 04: 1 / 7.200 (0,62 giây). CẢ BA LẦN bộ đếm của board tăng ĐÚNG bằng số dòng đã ghi, `rxerr` / `ovf` / `drop` không đổi
    → board ĐÃ nhận và chạy lệnh, chỉ câu trả lời không về. Kiểu A và C như nhau (cấu hình lại cổng không phải thủ phạm); ép tải CPU không làm tăng. Khi gửi DỒN liên tục hai board như nhau (~1 / 3.000 lệnh).
    (Đính chính 01-02 04:45: câu cũ «lịch sử 15 / 0 là do máy 02 bị chạy thử nhiều» là SAI — xem mục 04:45: câu trả lời đầu tiên sau quãng nghỉ mới là chỗ mất, và board 02 nhạy hơn board 04.)
  - **Việc đang làm (chủ dự án đã chọn):** (1) lớp gửi lệnh: sau một kết quả «không rõ» chỉ gửi `status`, so bộ đếm → chứng minh được board đã xử lý dòng lệnh thì coi là ĐÃ CHẠY, không chứng minh được thì y như
    hiện nay; không thêm lệnh bấm / phím nào, không có đường gửi lại mới; riêng `type` giữ cách cũ; (2) `tap_if` ngoài giai đoạn mua: kết quả «không rõ» thì nhìn lại + thử tiếp khi `repeat` khai ở BƯỚC (riêng
    điều này đã đủ cứu job 66); (3) ghi nhật ký mọi lần «không rõ». Giai đoạn mua: chỉ có «không rõ → đã chạy», số cú bấm không được nhiều hơn bản `b049a74`. Viết ở bản sao tạm `fix30\cmds`, kiểm độc lập, đủ test rồi mới cài.
  - Phần theo dõi của trợ lý nay báo cả đơn ĐÃ TRẢ TIỀN mà quá 5 phút chưa máy nào nhận (đơn `pending` + `payment_status = paid` có gói mang `tool_code`). 20:44 mở lại app, 20:45 bật riêng máy 04.
- **2027-01-01 18:06 — NẠP LẠI FIRMWARE BOARD 02 (chủ dự án bảo «thử cài lại board latest») + ĐO THẲNG: lỗi «board không phản hồi» là CÂU TRẢ LỜI BỊ RƠI CHỮ trên đường USB, không phải firmware.**
  - **Sửa ghi chú cũ:** board 02 vốn ĐÃ chạy firmware v4 (bản dựng sẵn, mới nhất); board 04 — máy chạy mượt — chạy firmware **v3** (dòng 31-12 ghi «cùng firmware board 4» là sai). Mã nguồn v3 → v4
    chỉ khác chỗ để tên board.
  - **Cách đo** (app ĐÓNG 17:49:52 → 18:03:49, máy 04 không xin đơn 17:49 → 18:06, không có đơn nào tới): script tạm gửi thẳng qua cổng COM 4.500 lệnh vô hại mỗi board (500 `ping`, 3.000 lần nhích con trỏ
    1 điểm rồi nhích lại, 500 `up`, 500 `combo shift` = một báo cáo bàn phím rỗng), đo từng câu trả lời. Không bấm, không gõ gì vào iPhone.
  - **Kết quả:** cả hai board trả lời đều 32–34 ms (combo 63–66 ms), KHÔNG lần nào chậm quá 0,3 giây. Nhưng có câu trả lời bị hỏng / mất: board 02 trước khi nạp 2 / 4.500 (nhận «K move» và «move»
    thay cho «OK move» — rơi mấy chữ đầu dòng), board 04 1 / 4.500 (không nhận được gì), một lần của mỗi board rơi ĐÚNG CÙNG GIÂY 17:53:01. Nhật ký hệ thống Windows không ghi gì ở các giây đó.
  - **Nạp lại:** `esp.flash` firmware v4 vào board 02 (giữ tên, không xoá flash) → «Nạp xong», tên đúng, iPhone 02 tự nối lại Bluetooth sau 5 giây. Đo lại sau khi nạp (một mình board 02): 1 / 4.500
    vẫn hỏng kiểu cũ (nhận «ombo» thay cho «OK combo») → **nạp lại firmware không đổi gì**.
  - **Kết luận:** tool chờ đúng dòng «OK <lệnh>» trong 0,5 giây; dòng tới bị rơi chữ thì coi như không có → «không rõ lệnh đã chạy hay chưa» → cú bấm / phím một-lần làm hỏng bước (ngoài giai đoạn mua)
    hoặc đưa đơn vào đối soát (giai đoạn mua). Lệnh gần như chắc chắn ĐÃ chạy. Nguyên nhân rơi chữ chưa rõ (cáp / cổng / hub USB, nguồn, hay phía máy tính — hai cổng rơi cùng giây nghiêng về phía máy tính).
    Trong lịch sử bước: máy 02 15 lần / 3.100 bước, máy 04 0 / 2.618.
  - **Đề xuất, CHƯA làm (chờ chủ dự án):** (a) phần mềm — khi không nhận được dòng trả lời nguyên vẹn thì hỏi `status` (vô hại) và so bộ đếm lệnh `cmds=` của board với số dòng tool đã gửi: biết chắc
    board đã nhận lệnh hay chưa → không còn «không rõ», không gửi lại mù; kèm cho `tap_if` ngoài giai đoạn mua nhìn lại + thử tiếp sau kết quả «không rõ» khi `repeat` khai ở bước; (b) phần cứng — cắm
    board 02 sang cổng USB khác nằm thẳng trên máy (không qua hub), đổi cáp.
  - Đơn `NG270101D1302`: lúc 18:06 trên web đã là `completed` (chủ dự án tự xử lý). 18:03:49 mở lại app, 18:05:28 bật RIÊNG máy 04, 18:06 web thấy xin đơn. Máy 02 vẫn DỪNG.
- **2027-01-01 17:45 — ĐƠN KHÁCH ĐẦU TIÊN TRÊN MÁY 02 HỎNG Ở BƯỚC ĐĂNG NHẬP (chưa đụng tiền); đã cho máy 02 DỪNG. Đơn `NG270101D1302` đang `pending` trên web, CHỜ CHỦ DỰ ÁN xử lý.**
  - 17:26:34 có người bật máy 02 nhận đơn ngay trong app ở máy phụ (nhật ký app: «Bắt đầu nhận đơn từ pool…»; KHÔNG phải trợ lý bật — lệnh cuối của trợ lý trước đó là đọc lịch sử lúc 17:05).
  - 17:27 máy 04 nhận `NG27010195AEF` («300 Coin») → 17:36 «Đã mua», coin 327 → 627, khớp gói: **đơn thật đầu tiên trên bản `b049a74`, ổn**. Ví máy 04 trên web còn 10 JPY (370 − 360)
    → đơn kế (`NG270101D1302`, «1.000 Coin»×1, 220.000đ, job 66) rơi vào máy 02 (ví USD).
  - Máy 02, 17:38:58, bước hộp «konami.net»: cú con trỏ không ăn → đường phím: 3 `ctrl tab` → phím cách: **board không trả lời rõ** («board không phản hồi (không rõ lệnh đã chạy hay chưa) — lúc nhấn
    phím cách…») → bước hỏng → AI cứu không chạy (khoá OpenAI sai — việc cũ) → đơn «THẤT BẠI (chưa nạp)», `purchase_touched = 0`, ví không trừ. 17:41 trợ lý `farm stop iPhoneFarm-02` (máy không có đơn dở).
  - **Vì sao hỏng ngay:** kết quả «không rõ» (lệnh có thể đã chạy) của một cú bấm / phím trong `tap_if` chỉ được nhìn lại + thử tiếp khi `repeat` khai ở TRƯỜNG HỢP (`c["repeat"]`, `stepexec.py`
    nhánh `if c["repeat"] and hits[k] < limits[k]`); bước «konami.net» khai `repeat` ở BƯỚC → `return False`. Cú bấm con trỏ «không rõ» cũng hỏng y như vậy (3 lần trong lịch sử máy 02).
  - **Máy 02 có lỗi THỨ HAI, riêng của board / đường nối của nó:** lịch sử bước ghi 15 lần «board không phản hồi / không rõ lệnh» trong 3.100 bước (30-12 → 01-01, ở đủ loại lệnh: tap, type, combo,
    key, home; có 2 lần nằm trong đơn khách: job 62 lúc gõ mật khẩu, job 66); máy 04: 0 lần / 2.618 bước, máy 05: 0 / 321. `farm health iPhoneFarm-02` báo KHOẺ (RAM 51%, chạy 33 giờ, BLE rớt 1).
    Chưa rõ do cáp / cổng USB, board hay đường Bluetooth của iPhone 02. Gặp ở giai đoạn mua thì đơn sẽ vào đối soát.
  - **Chờ chủ dự án:** (1) đơn `NG270101D1302`: «giao lại cho tool» (máy nào? ví máy 04 trên web chỉ còn 10 JPY) hay hoàn tiền — trợ lý KHÔNG tự hoàn / tự giao lại; (2) máy 02: đổi cáp / cổng / board,
    và / hoặc sửa code cho kết quả «không rõ» ngoài giai đoạn mua được nhìn lại + thử tiếp khi bước có `repeat`; tới lúc đó máy 02 DỪNG; (3) sửa số dư ví máy 04 trên web theo số thật.
- **2027-01-01 17:05 — ĐO «BẤM TRƯỢT» CỦA 3 MÁY từ lịch sử bước trên máy phụ** (`app\data\history\may-<máy>.jsonl`, chỉ đọc; đếm lời báo của bước `tap_if` / bảng App Store:
  «đã bấm … (N lần)» = cần N cú, «… mà vẫn còn thấy …» = không đóng được). Chủ dự án hỏi «còn bấm trượt nhiều không, cả 3 máy».
  - **Máy 04** (19-12 → 31-12, 40 đơn): 251 hộp đã bấm, 237 ăn ngay cú đầu (94%), 13 cần 2 cú, 1 cần 3 cú, 2 không đóng (21-12 và 23-12). Riêng 28 → 31-12 (11 đơn): 43 hộp,
    41 ăn ngay, 2 cần cú thứ hai, không hộp nào kẹt. Hộp hệ thống «konami.net» 39/45 ăn ngay (nhiều nhất 3 cú), «You're all set» 13/14, nút «Purchase» bảng App Store 12/12.
    «Con trỏ không tới đích» 15 lần từ 19-12 (6 lần ngày 20-12, 5 lần ngày 24-12), từ 30-12 không có.
  - **Máy 05** (28 → 29-12, 7 đơn; từ 30-12 không chạy): 31 hộp, 30 ăn ngay, 1 cần 2 cú; 2 lần nút «Purchase» của bảng App Store bấm rồi không ra hộp mật khẩu (28-12).
  - **Máy 02** (29-12 → 01-01, gồm cả các lượt chạy thử ngày 31-12): hộp của game / trang web 207 lần, 203 ăn ngay (98%). Hộp kiểu HỆ THỐNG («konami.net» 2 nút, «You're all
    set», «Are you sure», hộp ghép đôi) 51 lần: chỉ 15 ăn ngay (29%), trung bình ~3 cú, có lần 11 cú, 5 lần không đóng được (2 lần là «You're all set» → job 47, 60 đối soát).
    Ngày 01-01 (bản có phím, cờ bật): 22 hộp, 18 ăn ngay bằng con trỏ, 4 hộp con trỏ trượt → đóng bằng đúng một phím cách cả 4, không hộp nào kẹt (ít mẫu, chưa có đơn mua).
  - Cú bấm vào nút thường (`tap` / `tap_text`) không đo được kiểu này: lịch sử không ghi cú bấm có ăn hay không, chỉ thấy gián tiếp khi bước sau không thấy chữ.
- **2027-01-01 09:12 — MÁY PHỤ ĐÃ CÀI `b049a74` (`v2026.12.19.1-142-gb049a74`): hộp «You're all set» ở chặng mua đóng được BẰNG PHÍM trên máy bật cờ `key_dialogs`.
  Chỉ máy 04 nhận đơn; cờ chỉ bật ở máy 02; máy 02 VẪN KHÔNG nhận đơn khách (chờ chủ dự án trả lời).** Chủ dự án chọn «Làm luôn» lúc 02:25.
  - **Đổi gì (so với `01fc130`):** `app/stepexec.py`, hai câu mô tả trong `app/control.py`, `app/tests/test_key_dialogs.py` (127 → 267 ca; ca thứ 266–267 thêm sau ở `e424658`, chỉ test). Nhánh CỤC BỘ
    `keydlg-mua-da-kiem` = `86ffcfa` (bản sao làm việc ở thư mục tạm `fix30\keydlg`; code chạy cuối là `f26bffb`, `d81ca18` + `86ffcfa` chỉ thêm ca test).
  - **Luật ở giai đoạn mua, máy bật cờ** (tắt cờ / ngoài giai đoạn mua: y như `01fc130`):
    - Chỉ trường hợp mà code cũ vốn đã xếp là hộp Apple báo mua THÀNH CÔNG (`success_anchor`; hộp «Purchase Successful» của game thì không), nút đọc được chữ, MỌI cách
      viết chữ nút nằm trong `KEY_CLOSE` (OK / 0K / Close / Done / Đóng / Xong), bước không bấm theo toạ độ và con trỏ đã bấm thật ít nhất một cú → lần bấm LẠI mới thử phím.
    - Trước phím cách: nhìn thấy khung chọn trên đúng nút; ảnh chụp lại ngay trước khi nhấn phải giống ảnh đã đọc ở cả vùng từ chữ của hộp tới nút (`key_same_box`);
      trên màn không có hộp nào khác bấm được (`key_safe`). Phím cách gửi đúng một lần (`tries=1`); 2 lần liền mà hộp không đóng → về con trỏ như cũ.
    - «Confirmation» → «Buy», «Require password…», «Sign In», hộp của game: KHÔNG một lệnh phím nào, kể cả `ctrl tab`.
    - Hộp đóng rồi: chỉ `ctrl tab` (≤ 3) đưa khung rời nút AssistiveTouch khi ảnh có chữ `until` của bước và không có chữ của trường hợp nào đã khai (`key_home`), và phím cách
      trước đó chắc chắn đã chạy. Chữ `until` hoặc khung hiện trễ thì vòng nhìn chính xét lại (mỗi lần hộp đóng một đợt). Không đủ điều kiện → không gửi gì, chỉ ghi cảnh báo
      «khung chọn còn đỗ ở nút AssistiveTouch, bước gõ chữ sau có thể mất chữ» (khung tự ẩn sau 15 giây cũng để lại cảnh báo này — sai về phía thận trọng).
  - **Đã kiểm:** tác giả trên `f26bffb`: `test_key_dialogs` 265 (trên `d81ca18`), `test_mcp` 254, `test_late_reply` 59, `test_otp_boxes` 61, `test_api_mode` 2717 + `--old-shop` 2144,
    `test_buyfix` 331; đối chiếu với `01fc130` 10.752 ca, 0 khác. Lượt riêng trên bản sao sạch: 39 tệp test còn lại đều đạt, `test_buyfix` 331, `test_key_dialogs` 265.
    Kiểm độc lập 4 lượt (`0963ce7`, `a6b200e`, `622f5e9`, `d81ca18`): không CRITICAL, «ĐƯỢC GỘP + CÀI»; ba nhóm «tắt cờ», «bật cờ ngoài giai đoạn mua», «bật cờ ở giai đoạn mua nhưng không phải hộp mua
    xong» giống hệt `01fc130` (0 khác trên mọi lượt so cặp); 192 cặp đơn giả 1–3 gói: đóng bằng con trỏ và bằng phím cho cùng kết quả, số lần mua, mốc tiền, bằng chứng.
    Đột biến của tác giả trên phần sửa cuối (xong 09:40, sau khi đã gộp): 28 mục, 27 bị bắt — một mục («không xoá lần hẹn đưa khung khi hộp được xử lý lại») nhờ ca test thêm ở
    `e424658`; mục còn sống (bỏ `k is None` ở vòng nhìn chính) là thay đổi tương đương: có trường hợp đang xử lý thì chữ của nó có trên ảnh và `key_home` đã từ chối.
    `test_buyfix` chạy liền một mạch trên laptop này bị hệ thống dừng vì thiếu bộ nhớ → chạy 14 phần nối tiếp (`python app/tests/test_buyfix.py <tên hàm>`), tổng vẫn 331.
  - **Còn lại đã biết, không chặn cài — nói thẳng với chủ dự án:** (W2) khe từ ảnh cuối tới lúc phím cách tới máy: để nhấn nhầm «Buy» phải đủ cả bốn điều cùng lúc (hộp tự đóng /
    cú con trỏ ăn trễ đúng khe đó, một «Confirmation» MỚI hiện ngay, iOS đặt khung lên «Buy») — bước này không mở yêu cầu mua mới nên coi như không xảy ra, nhưng code không bịt
    hẳn được. (W-a) bảng mua App Store / «Sign In» / hộp lỗi game (không khai trong bước) hiện CÙNG LÚC với chữ `until` thì vẫn có tối đa 3 `ctrl tab`; không có phím cách theo sau.
    (N1) chữ «You're all set» còn trên màn mà «OK» thuộc hộp khác thì phím cách nhấn «OK» đó — bản cũ cũng bấm lại đúng nút ấy bằng con trỏ.
    Khung vẫn có lúc nằm lại ở nút AssistiveTouch mà tool không đưa đi: phím cách không rõ đã chạy chưa, hộp đóng khi chưa có phím cách nào, hoặc bước không có `until`.
    Dữ liệu đang chạy (đọc 09:42): trường hợp «You're all set|Bạn Đã Hoàn Tất» → «OK» khai `repeat: 7`, `repeat_gap: 20` → phím không ăn thì vẫn còn lượt con trỏ;
    kịch bản nào KHÔNG khai `repeat` cho hộp này thì chỉ có 2 lượt (1 con trỏ + 1 phím cách).
  - **Cài:** 09:08 không đơn mở → dừng 02 + 04, census «KET LUAN: DAT», chép 3 tệp, sao lưu `backup-v2026.12.19.1-140-g01fc130-20270101-090935`, «CONG DOC: DAT» (ví 02 =
    402,37 USD, 04 = 370 JPY, 05 = 432,13 USD — khớp bảng ví trên web), mở app 09:09:52, 09:10:52 bật RIÊNG máy 04, 09:12 «Chờ đơn» + web thấy xin đơn lại (máy 04 ngừng xin
    đơn ~3 phút, không có đơn tới). Không vá dữ liệu. **LÙI về `01fc130`: chỉ chép ngược code** (dữ liệu không đổi dạng, cờ để nguyên được); lùi cũ hơn nữa thì tắt cờ trước.
  - **Vì sao đáng làm — lịch sử đơn thật của máy 02 trên web:** 4 đơn đã mua bằng con trỏ (job 46, 47 ngày 29-12; 60, 61 ngày 30-12 — lúc đó FKA còn TẮT). Cả 4 lần các nút trước khi
    trả tiền đều ăn; 2/4 (job 47, 60) kẹt đúng ở «You're all set» («hộp không đóng nên chưa thấy game xác nhận» → đối soát tay).
  - **MÁY 02 CHƯA ĐƯỢC NHẬN ĐƠN KHÁCH. Đường mới có hiệu lực NGAY khi máy 02 được bật nhận đơn — tool không tự ép điều kiện nào.** Người vận hành phải tự thu xếp: lần mua đầu
    trên máy 02 là đơn MỘT gói, có người theo dõi; thấy khung chọn rời được nút AssistiveTouch sau khi hộp đóng rồi mới cho đơn nhiều gói. **Chưa thử trên máy thật khi FKA bật:**
    gõ mật khẩu Apple vào hộp của hệ thống, «Sign In», «Confirmation» → «Buy» (vẫn bấm con trỏ), mã OTP ĐÚNG, chặng vào Shop, phím Esc ở hộp «lưu mật khẩu»; khung chọn ở hộp
    hệ thống MỘT nút cũng chưa đo được (không dựng ra được hộp như vậy mà không mua).
  - iPhone của máy 05 vẫn «CHƯA cắm USB / chưa gán» sau lần mở app này; máy 05 vẫn nghỉ.
  - **Chủ dự án chốt 01-01 ~12:52 (hộp chọn): «Thử 1 đơn có người xem».** Máy 02 VẪN DỪNG tới khi chủ dự án nhắn là có người ngồi xem; lúc đó mới bật máy 02, đơn thật
    đầu tiên phải là đơn MỘT gói, theo dõi nhật ký cùng lúc; ổn (khung chọn rời được nút AssistiveTouch, gõ mật khẩu Apple vào được) mới cho đơn nhiều gói. Muốn đơn rơi vào
    máy 02 thì tạm dừng máy 04 vài phút (như đơn thử 02:44). KHÔNG tự bật máy 02 khi chưa có lời nhắn đó. Lúc 12:45 web ghi máy 02 «offline» một nhịp rồi lại «idle» — chưa xem nguyên nhân.
- **2027-01-01 02:27 — MÁY PHỤ ĐÃ CÀI `01fc130` (`v2026.12.19.1-140-g01fc130`). Chỉ máy 04 nhận đơn; cờ «bấm hộp thoại bằng phím» (`key_dialogs`) CHỈ bật ở máy 02,
  máy 02 KHÔNG nhận đơn khách** (chủ dự án chốt 02:25: «Cài luôn», cho máy 02 đúng MỘT đơn thử, chặng mua «Làm luôn»).
  - **Thử thật trên iPhone 02 (FKA bật):** 5 lượt bước `tap_if` ở hộp «konami.net»: 3 lượt cú con trỏ hụt → tool tự chuyển sang phím (3 `ctrl tab` + 1 phím cách, cả bước
    ~47 giây), 2 lượt con trỏ ăn ngay (~21 giây); gõ email giả sau đó 5/5.
  - **Đơn thử `NG270101E3750`** (job 64, đơn 125, 02:45–02:53, máy 02, tài khoản web thử + tài khoản KONAMI thử của chủ dự án, cố ý sai 3 mã): hộp «konami.net» đóng bằng
    phím; email + mật khẩu thật gõ đúng (tới trang mã); 3 mã đều «Gõ mã: vào được 6/6 ô» (có «Dọn ô mã» 3/6 và 1/6), phím Enter gửi được; sau mã 3 trang báo phiên hết hạn →
    `otp_limit`, máy nhả đơn. Hộp «lưu mật khẩu» không hiện trên máy này. `purchase_touched = 0`; đã huỷ, **40.000đ đã hoàn (ví thử 260.000đ), không còn gì treo**. Máy 02 đã dừng.
  - Để đơn thử rơi vào máy 02 phải tạm dừng máy 04 ~2 phút (02:44–02:46). Lúc bật lại máy 04 mất ~2,5 phút mới xin đơn (đứng ở «Kiểm tra bàn phím tiếng Anh…» trong khi máy
    02 đang chạy đơn) — hai máy chạy cùng lúc thì bước khởi động chậm hẳn.
  - Sao lưu `backup-v2026.12.19.1-134-g05a74cd-20270101-022718`; không vá dữ liệu. **LÙI: chạy `farm keydialogs iPhoneFarm-02 off` TRƯỚC rồi mới chép ngược code.**
  - Sau lần mở app này `farm devices` báo iPhone của máy 05 «CHƯA cắm USB / chưa gán» (trưa 31-12 còn thấy) — chưa xem; máy 05 vẫn nghỉ.
  - Phần chặng mua (đóng hộp «You're all set» bằng phím) ĐÃ GỘP `b049a74` và cài 09:12 — xem mục ngay trên.
  - **Chưa thử trên máy thật khi FKA bật:** mã OTP ĐÚNG, chặng vào Shop + mua, bước gõ mật khẩu Apple, phím Esc ở hộp «lưu mật khẩu».
- **2027-01-01 01:45 — «BẤM HỘP THOẠI BẰNG PHÍM» ĐÃ VIẾT + KIỂM XONG (ĐÃ GỘP `01fc130` và cài 02:27 — xem mục ngay trên; phần dưới là mô tả bản đó).**
  - Bản đã kiểm: nhánh CỤC BỘ `keydlg-da-kiem` = `b14b826` trong repo trên laptop (không có trên GitHub; bản sao làm việc ở thư mục tạm `fix30\keydlg`). Nền `8bf0712`,
    đổi `app/keyfocus.py` (mới), `stepexec.py`, `store.py`, `control.py`, `gui.py`, `fleet.py` + `tests/test_key_dialogs.py` (mới).
  - Làm gì: cờ riêng từng máy `key_dialogs` (mặc định TẮT; bật / tắt: `farm keydialogs <máy> on|off`, chỉ bật khi iPhone đã bật Full Keyboard Access). Máy bật cờ, NGOÀI
    giai đoạn mua: bước «nếu thấy … thì bấm» sắp BẤM LẠI một hộp chưa đóng thì thử phím trước — `ctrl tab` (≤ 6) tới khi khung chọn ôm ĐÚNG MỘT dòng chữ là chữ của nút
    (không phải khung của nút home ảo), chụp lại so ảnh rồi mới `key space` một lần; 2 phím cách liền không đóng → quay về con trỏ; không dùng được → con trỏ như cũ.
    Khung đỗ ở nút home ảo thì đưa đi chỗ khác. Máy bật cờ từ chối mọi tổ hợp ctrl+alt+cmd.
  - Đã kiểm: 40/40 bộ test + `test_api_mode` 2717/2717 + kiểu web nạp cũ 2144/2144 (trên `1c7c8b9`; `b14b826` chỉ thêm ca test, 127/127). Kiểm độc lập 2 lượt: không còn
    CRITICAL / WARNING; máy TẮT cờ và giai đoạn MUA giống hệt `8bf0712` (≈ 8.000 cặp tình huống, 0 khác); 4 ảnh hộp thoại thật qua đúng bước của tool: 3 `ctrl tab` + 1 phím cách.
  - Khi được đồng ý: `sh <thư mục tạm>/d30/merge7.sh` (có cổng kiểm; thư mục tạm mất thì gộp tay `git diff main keydlg-da-kiem -- app | git apply`) → cài như mục 5 CLAUDE.md
    (mọi máy vẫn TẮT cờ) → `farm keydialogs iPhoneFarm-02 on` → thử bằng `farm run` một bước `tap_if` ở hộp «konami.net» (không cần đơn) → xin phép một đơn thử sai mã trên
    máy 02 (ô OTP, Enter, phím Esc ở hộp «lưu mật khẩu» khi FKA bật đều CHƯA thử) → hỏi riêng việc dùng phím cho hộp «You're all set» ở chặng mua.
  - **Trước khi LÙI bản có tính năng này: `farm keydialogs <máy> off`** (bản cũ đọc được `devices.json` có khoá `key_dialogs` nhưng đổi iPhone thì không xoá cờ).
  - Còn biết khi BẬT cờ (chưa phải lỗi nặng, xem khi thử máy thật): khung vẫn có thể nằm lại ở nút home ảo trong 3 tình huống hiếm (nhảy sang đó muộn; lượt chỉ có `ctrl tab`
    rồi con trỏ đóng được hộp; phím cách «không rõ» ở bước có `repeat`) → bước gõ sau có thể mất chữ; nút có hai dòng chữ / `tap` chỉ là một phần chữ của nút thì luôn về con trỏ.
- **2026-12-31 19:30 — iPhone 02: TÌM RA CÁCH BẤM HỘP THOẠI BẰNG BÀN PHÍM (Full Keyboard Access, viết tắt FKA) — CHƯA làm vào tool, đang chờ chủ dự án chọn.**
  - **Lỗi thật sự là gì:** con trỏ AssistiveTouch bấm nút của MỌI hộp kiểu «alert» (hộp hệ thống lẫn hộp trong app, vd hộp «Are you sure you want to turn off…» của Cài đặt)
    chỉ ăn 1 trong 2 … 11 lượt. Action sheet («Forget Device») 3/3, nút thường / game: ăn. Lệnh bấm của Accessibility qua USB cũng không ăn (cũng là chạm giả lập).
  - **Cách bấm được:** bật FKA (Settings → Accessibility → Keyboards → Full Keyboard Access). `combo ctrl tab` tới khi KHUNG XANH nằm trên đúng nút (thấy: không khung →
    Cancel → Cancel → [Cancel] → Continue, tức 3–4 lần nhấn), rồi `key space`. Hộp «konami.net»: **38/38** (mỗi lượt đều nhìn khung trước khi nhấn phím cách — `tab` hai lần rồi
    phím cách là vào «Cancel»). Bo không gửi được phím mũi tên / tổ hợp «Tab + chữ».
  - **Gõ khi FKA bật:** đúng chuỗi bước login của kịch bản (bấm con trỏ vào ô rồi gõ) chạy được: email giả 33 lượt đạt, mật khẩu giả ở trang 2: 2/2, kể cả sau khi trang đứng
    yên 150–170 giây và sau khi chuyển trang (iPhone hiện «Typing Mode: ⌃⇥ to exit»). NHƯNG một lần (16:49) 4 lượt gõ liền trong cùng một trang không vào chữ mà bước vẫn báo ✓
    — chưa rõ vì sao; ở trang khác, `tab` hai lần đưa khung vào ô thì gõ được → tool phải KIỂM chữ đã vào ô sau khi gõ email, không vào thì `tab` ×2 rồi gõ lại.
  - **CẤM khi FKA bật:** tổ hợp ⌃⌥⌘P (Pass-Through: sau khi vào / ra chế độ này khung đứng chết ở «Cancel», phím cách không ăn, phải tắt / bật lại FKA); mọi tổ hợp ⌃⌥⌘ khác
    (lệnh mặc định của FKA: ⌃⌥⌘R = Restart — máy bypass KHÔNG được khởi động lại, ⌃⌥⌘S = SOS).
  - **FKA dễ treo khi tắt / bật:** tắt FKA luôn hiện hộp hỏi lại (kiểu alert, lúc đó FKA tạm ngưng nên không trả lời bằng phím được → bấm con trỏ 1–11 lượt). Bật lại ngay sau
    khi tắt (trong ~1 phút, qua Accessibility Shortcut) → trang Cài đặt ghi «On» mà không có khung nào (chết). Cách bật KHOẺ: tắt bằng công tắc, chờ ~3 phút, bật bằng công tắc;
    kiểm: nhấn `tab` phải thấy khung xanh. Lần gõ đầu (Spotlight) ngay sau khi bật có lượt hụt.
  - **Chưa thử được:** ô mã OTP + Enter, phím Esc ở hộp «lưu mật khẩu», bước gõ mật khẩu Apple và hộp «You're all set» ở chặng mua (không chạy bước mua), FKA bật liền nhiều giờ.
  - **iPhone 02 lúc dừng (19:32): FKA ĐANG BẬT (khác máy 04).** Accessibility Shortcut và AssistiveTouch → «Long Press» đã trả về như cũ (trống / None). Tool hiện CHƯA hỗ trợ
    FKA → ĐỪNG cho máy 02 nhận đơn khi FKA còn bật. Không cần đổi board nữa (dòng «đổi chéo board» bên dưới đã lỗi thời).
  - Ghi nhận thêm: script gọi `farm run` dồn dập có 2 / ~40 lượt lệnh không in gì ra (không chạy bước nào) — chưa xem lỗi.
  - **Đo thêm 20:00–20:40 (ảnh PNG gốc 750×1334):** khung chọn là viền HAI LỚP MÀU CỐ ĐỊNH (không pha nền): RGB (52,120,246) và (153,188,235), tổng dày 7–8 px, góc bo.
    Quanh nút hộp thoại ≈ 265×86 px; quanh nút home ảo (AssistiveTouch) 120×120; còn có «viền nhóm» to bằng cả vùng nội dung. Bộ nhận bản mẫu (so đúng hai màu + cạnh thẳng
    ≥ 40 px) nhận đúng trên mọi ảnh thật, không nhầm nút «Back» xanh của game. Thứ tự `ctrl tab` ở hộp 2 nút: (chưa có khung) → Cancel → Cancel → Continue → **nút home ảo**
    → … — nhấn phím cách lúc khung ở nút home ảo là mở menu của nó, hộp thoại còn nguyên.
  - **Vì sao có lúc gõ không vào chữ:** phím đi tới TIẾN TRÌNH đang giữ khung chọn. Khung đứng trên nút home ảo (vd sau vài lần `tab` ở app Cài đặt) thì bước «Mở app» gõ vào
    Spotlight mất hết chữ. Gỡ: ở màn hình chính nhấn `ctrl tab` 2–3 lần tới khi khung sang chỗ khác (đã thử: gõ lại được). Trong trang KONAMI thì `tab` / `ctrl tab` chỉ đi
    quanh trong trang, không ra nút home ảo. Khung tự ẩn sau 15 giây không có phím → nhìn ảnh không biết nó đang ở đâu.
  - Lúc dừng 20:36: iPhone 02 ở màn hình chính, khung chọn đang ở một ô của màn hình chính (không ở nút home ảo), FKA vẫn bật.
- **2026-12-31 12:48 — MÁY PHỤ ĐÃ CÀI `05a74cd` (`v2026.12.19.1-134-g05a74cd`). Chỉ máy 04 nhận đơn** (web thấy nó xin đơn lại); 02 + 05 nghỉ như trước.
  - **Vì sao:** 08:15 máy phụ chớp nguồn, board 04 rớt USB rồi lên lại, tool giữ cổng COM chết → máy 04 không xin đơn 08:15–08:22, phải dừng + quét lại tay.
  - **Sửa:** máy đang CHỜ ĐƠN tự tìm và mở lại cổng board (thử mỗi 12 giây); nối lại ≥ 3 lần / 10 phút thì báo admin một tin và ngừng xin đơn tới khi ổn định 3 phút.
    41 bộ test đạt trên đúng bản này (`test_rename` đỏ 1 ca ở 1 lượt vì dấu «đang cài driver» trong thư mục tạm chung, 5 lượt khác đạt); kiểm độc lập: giai đoạn mua không đổi.
  - **Chưa thử rút board thật.** Máy đang GIỮ ĐƠN / đối soát mà cổng chết vẫn cần người. Còn ghi nhận, chưa sửa: web trả lời xin đơn bị mất đúng lúc cổng chập chờn; bấm Dừng
    rồi Chạy lại thì bộ đếm chập chờn về 0; nhịp thử 12 giây chưa có test.
  - Sao lưu `backup-v2026.12.19.1-131-g38bb39b-20261231-124742`; không vá dữ liệu, lùi chỉ cần chép ngược code.
- **2026-12-31 01:48 — MÁY PHỤ ĐÃ CÀI `38bb39b` (`v2026.12.19.1-131-g38bb39b`). Chỉ máy 04 nhận đơn; 02 NGHỈ (chủ dự án chọn, đừng tự bật), 05 nghỉ.**
  - **Lỗi gốc (job 61, đơn `NG261230610B4`):** sau mã sai, chữ số ở ô 1 còn sót (OCR không đọc được ô có con trỏ nhấp nháy nên tool tưởng đã trống), mã mới bị lệch;
    lời «Your verification code is incorrect.» CŨ còn trên màn lại bị hiểu là câu trả lời cho mã mới → cháy cả 3 lượt.
  - **Sửa:** nhìn từng ô bằng điểm ảnh (`boxes_ink` / `boxes_covered`), dọn rồi điền, đủ 6 ô đúng mã mới Enter; lời báo sai cũ không tính là câu trả lời; 22 giây màn không
    đổi thì Enter lại ĐÚNG MỘT lần (`OTP_RESEND`); hạn chung 240 giây cho mỗi mã, quá thì là lỗi máy (không báo khách nhập sai). Bước mật khẩu (`clear` + `gap`), chỉ ngoài
    giai đoạn mua: board im thì chờ ≤ 25 giây rồi xoá + gõ lại, tối đa 3 lần (`board_back`).
  - **Kiểm:** 40/40 lượt test trên đúng bản cài, kiểm độc lập 3 vòng đạt; giai đoạn mua 2.052/2.052 ca giống hệt `576cd14`; 540 vòng gây lỗi: 0 mã lạ, 0 lần Enter thiếu ô.
  - **Còn biết:** KONAMI trả lời chậm hơn ~26 giây thì một mã đúng có thể bị gửi hai lần (đo thật: 6, 8, 11 giây); iPhone tự lặp phím vẫn có thể ra mã sai như bản cũ;
    hai chú thích trong `jobflow.py` (nhánh kiểm số chữ số của `_otp`, docstring `_otp_clean`) còn ghi nhầm «nhập sai tốn một lượt».
  - **Đơn thử trên máy thật `NG261231034AB`** (job 63, 01:59–02:06, máy 04, tài khoản web thử + tài khoản KONAMI thử của chủ dự án, trang tiếng Nhật), cố ý nhập sai 3 mã:
    sau mã 1 nhật ký ghi «Dọn ô mã: còn 1/6 ô có số → bấm vào từng ô để xoá» rồi «Gõ mã: vào được 6/6 ô» — đúng lỗi gốc, đã xử lý được; mã 3 cũng 6/6. Mã 1 và 2 báo sai đúng;
    sau mã 3 trang không còn ô nhập → coi là hết phiên → `otp_limit`, máy nhả đơn. `purchase_touched = 0`; đã huỷ, **40.000đ đã hoàn, không còn gì treo**.
    Ảnh lưu trên web sau lần gõ lại: 6 ô đúng từng số của mã 2, không sót số cũ. Không có lần «Enter lại» nào (nhật ký không có dòng đó); trang tự bỏ ô nhập sau mã sai thứ 3.
    Chưa thử trên máy thật: nhập lại mã ĐÚNG sau mã sai, trang tiếng Anh, lần gõ lại mật khẩu khi board im.
  - Sao lưu `backup-v2026.12.19.1-127-gff637d2-20261231-014711`; không vá dữ liệu, lùi chỉ cần chép ngược code.
  - **Đơn 30-12 tối:** job 60 (`NG26123035E5B`): nút OK hộp «You're all set» bấm 7 lần không ăn → đối soát, admin đã chốt. Job 62 (`NG261230A3DA4`): board im lúc gõ mật khẩu, đã huỷ, chưa mua gì.
- **2026-12-31 — iPhone 02 hụt bấm ở HỘP THOẠI HỆ THỐNG (không phải ở game).** Đo ở hộp «konami.net to Sign In»: chỉ ~25–30% cú ăn; bấm trong game thì bình thường;
  máy 04 cùng loại iPhone 8 (board 04 chạy firmware v3, board 02 v4 — đo 01-01 18:06; ghi chú cũ «cùng firmware board 4» là sai) thì 6/6 ăn cú đầu. Đã thử và KHÔNG đỡ: phím Enter / cách 0/16; giữ 0 / 0,15 / 0,4 giây 4/9, 1/8, 0/9; tắt 3D Touch 3/21 (đã bật
  lại); khởi động lại `assistivetouchd` 5/17; lệnh bấm của Accessibility qua USB không có tác dụng. «Perform Touch Gestures» phải BẬT (tắt là game và vuốt không nhận con trỏ).
  **Thử đổi board từ xa (31-12 trưa) — CHƯA kết luận được lỗi do board 02 hay iPhone 02:** board 03 nạp lại firmware 4 thì iPhone 02 ghép được (cần xoá trắng flash VÀ «Forget This Device»;
  `esp.flash` một mình không xoá dấu ghép cũ). Ngay sau khi ghép: 2/2 cú tới đích nhưng chậm (10 và 20 giây). Từ đó tool không còn thấy con trỏ của board 03, kể cả khi nó là board duy nhất
  đang nối và vừa khởi động lại; phím Home của nó vẫn ăn. Chưa rõ vì sao → board 03 không dùng làm đối chứng được, CHƯA đo được cú nào ở hộp thoại bằng board khác.
  Hộp hệ thống khác cũng hụt như vậy: «Cancel» của hộp vị trí ăn ở cú thứ 4, «Ghép đôi» và «OK» của hộp ghép có lượt 6–8 cú liền không ăn.
  Bước tiếp: đổi chéo với board đang chạy tốt (05, hoặc 01 — cần biết 01 đang nối điện thoại nào).
- **2026-12-31 13:20 — giao diện app trên máy phụ hiện VỠ sau lần mở lại 12:47** (mọi trang dồn chung, chữ dính liền — như thiếu tệp CSS); máy 04 vẫn nhận đơn. Đóng rồi mở lại app là hết. Chưa rõ nguyên nhân.
- **2026-12-30 19:08 — MÁY PHỤ ĐÃ CÀI `ff637d2` (`v2026.12.19.1-127-gff637d2`).** Hết bấm đôi / gõ đôi vì trả lời ERR muộn: chỉ gửi lại khi chắc ERR là của
  chính lệnh đó; giai đoạn mua, cú không rõ thì không bấm lại (→ đối soát). Ngoài giai đoạn mua: một khung đọc trống chưa đủ để coi hộp đã đóng. 39/39 bộ test, kiểm
  độc lập phần tiền đạt (giả lập: lệnh chạy đôi 1.320 → 0; trả thừa 0; đơn vào đối soát khi cố ý gây lỗi 128 → 148 trên 322).
  Đơn thử `NG261230D8EE6` (19:11, tài khoản web thử, tài khoản game giả) chạy trên máy 04: 20/20 bước đăng nhập đạt, 0 lần «không rõ», 0 ERR, dừng đúng ở
  `bad_login`, `purchase_touched = 0`; đã huỷ, **40.000đ đã hoàn, không còn gì treo**. Chưa thử trên máy thật: chặng vào Shop + mua của bản này.
  Sao lưu `backup-v2026.12.19.1-125-g83e86bd-20261230-190741`. Lùi về `83e86bd`: an toàn về dữ liệu, nhưng bấm đôi quay lại.
  - **Để đợt sau (không sai tiền):** (a) `stepexec.py` ~2377 / ~2468: giai đoạn mua, cú không rõ mà hộp đóng chậm ≥ 8 giây rồi hiện hộp Apple khác → đối soát oan (comment nói
    «chỉ nhìn tiếp» nhưng code dừng sau vài giây); (b) ~2188–2206: lần nhìn thêm vẫn xử lý `scroll` / `check` / `key` / `at` khi chỉ thấy chữ; (c) ca test «chờ 0.3s» của `tap_image`
    (`test_api_mode.py` ~7010) đỏ khi CPU 100% — nên dùng đồng hồ giả; (d) thêm test cho 3 đột biến còn sống (báo cáo kiểm, scratchpad `fix30\v_dbl`).
- **2026-12-30 16:53 — MÁY PHỤ ĐÃ CÀI `83e86bd` (`v2026.12.19.1-125-g83e86bd`).** Con trỏ hụt một lượt không còn làm hỏng bước «konami.net»: hỏi board
  (`board_problem`) trước khi thử lại, 3 lượt hụt liền (`IF_MISS_MAX`) là thôi, chỉ ngoài giai đoạn mua. 38/38 bộ test, kiểm độc lập đạt (mua: 104.973 ca y hệt).
  Sao lưu `backup-v2026.12.19.1-123-gc014906-20261230-165246`. Chưa qua đơn thật nào. Đã biết: máy đặt DỌC mà Bluetooth rớt thì bước vẫn mất ~9 phút.
- **2026-12-30 14:41 — MÁY PHỤ ĐÃ CÀI `c014906` (`v2026.12.19.1-123-gc014906`) + vá dữ liệu mục 12.** 02 + 04 nhận đơn (web xác nhận 14:42), 05 nghỉ.
  Hộp «konami.net to Sign In» bấm lại tối đa 20 lần (trước 8) — GIẢM RỦI RO, chưa chữa gốc; giai đoạn mua giữ trần cũ. 38/38 bộ test, kiểm độc lập đạt.
  Sao lưu: `backup-v2026.12.19.1-121-g7227563-20261230-144039`, `groups.json.bak-data-20261230-144045` (lùi code không bắt buộc lùi tệp này: bản cũ kẹp về 10).
  - Một lần hỏng hẳn ở hộp này lưu 20 bộ ảnh, đẩy hết ảnh lỗi bấm cũ (`nav.MISS_KEEP`) → chép thư mục ra trước khi điều tra.
- **2026-12-30 11:37 — MÁY PHỤ ĐÃ CÀI `792de84` (`v2026.12.19.1-119-g792de84`, trước đó `f3f3ed7`): con trỏ nhanh hơn. 12:55 cài tiếp `7227563` (thêm `farm run --wake`,
  chỉ để đo; mặc định không đổi). 02 + 04 nhận đơn, 05 nghỉ. (Game bảo trì thứ Tư, 11:39 → khoảng 12:30.):**
  - **Đổi gì:** `Eyes.ring_points` thấy thẳng viền màu của con trỏ (chỉ ngoài giai đoạn mua, chỉ máy đã bật viền; 02 / 04 / 05 đều đã bật), một nhịp xa rồi
    chỉnh, mất dấu gần đích thì thử lại, phép thử trượt một lần phải qua hai lần liền mới bấm.
  - **Số đo MÔ PHỎNG (kiểm độc lập):** nền tĩnh 5,13 → 3,84 giây; nền trôi 5,62 → 4,19 giây và trúng 27/30 → 30/30; ảnh chậm 7,02 → 4,90 giây. Giai đoạn mua
    trùng bản cũ 798/798 lượt khi cùng đầu vào; tỉ lệ di học được ngoài mua mang sang có thể lệch tới 10%. Máy thật mới có 1 cú (10,4 → 8,1 giây).
  - **Kém hơn bản cũ:** nền trôi + vật có viền chạy theo lệnh thì từ chối nhiều hơn (bấm được 23 → 9/40, đổi lại sai 2 → 0); vật bám đúng từng lệnh lúc
    con trỏ thật bị ẩn dễ lừa hơn (30/30 so với 4/30, chỉ dựng trong mô phỏng); vừa đổi tốc độ con trỏ thì cú đầu chậm hơn.
  - **Test:** 38/38 bộ đạt (ca «đích cạnh dải tự đổi» đổi từ 6/6 may rủi sang ≥ 21/24 hạt giống cố định, 21 = số của bản cũ).
  - **Sao lưu:** `backup-v2026.12.19.1-116-gf3f3ed7-20261230-113735`. Không vá dữ liệu, nên lùi về `f3f3ed7` chỉ cần chép ngược code.
  - **Lỗi bấm hụt hộp «konami.net to Sign In» trên máy 02 — CHƯA RÕ GỐC, đã loại trừ (đo xen kẽ ngẫu nhiên 12:57–13:29, mỗi cú một kết quả):** nhích ngay
    sau bấm (đang dùng) 5/23, không nhích 6/23, nhích trễ 0,4 giây 0/7, không nhích + đứng yên 3 giây 3/16. Trên một hộp hụt ≥ 14 cú liền: 4 vị trí khác nhau trong
    nút và giữ 0,3 giây đều không ăn. **CHỈ MÁY 02 BỊ** (nhật ký đơn, cùng phần mềm):
    02 ăn 8/25 cú qua 8 đơn; 04 ăn ngay cú đầu 13/14 đơn gần nhất; 05 6/7 đơn → gốc nằm ở máy 02 (cách đặt / khoá xoay / cài đặt iPhone), không phải code.
    Đang nghi: hộp hiện DỌC trong khi game nằm ngang → so cách đặt và cài đặt của 02 với 04 (`pointerfix.py` dặn đặt máy nằm ngang).
    Giảm rủi ro: `repeat` của bước đó 8 → 20 (đã cài 14:41).
  - **Sau khi đo phải ĐÓNG hộp rồi mới `farm start`:** hộp còn mở thì máy dừng ở bước kiểm bàn phím (đã dính 13:34); kiểm `claim_seen_at` trên web.
  - Lỗi bấm hai lần vì trả lời muộn: ĐÃ SỬA ở `ff637d2` (mục trên).
- **2026-12-30 06:39 — MÁY PHỤ ĐÃ CÀI `f3f3ed7` (`v2026.12.19.1-116-gf3f3ed7`, trước đó `f0141f3`). Máy 02 + 04 nhận đơn, 05 nghỉ (chủ dự án xử lý tay, ĐỪNG tự bật):**
  - **Nội dung:** đăng nhập KONAMI khi trang nhớ tài khoản trước bằng ngôn ngữ lạ; gửi form mật khẩu bằng Enter; 5 bước chờ game mở 60 → 180 giây; đóng
    banner nối nhau tới khi thấy chữ của bước (dừng sau 180 giây hoặc 3 lần bấm màn không đổi, không chạy ở giai đoạn mua); `farm run --press` để đo.
    38/38 bộ test đạt trên đúng bản này, kiểm độc lập đạt.
  - **Cài:** sổ đơn sạch → đóng app → census ĐẠT → chép 12 tệp (sao lưu `backup-v2026.12.19.1-113-gf0141f3-20261230-063844`) → cổng đọc ĐẠT →
    vá `groups.json` 7 chỗ (5 chỗ chờ, 2 chỗ bỏ «Limited Draw»; sao lưu `groups.json.bak-data-20261230-063902`; chạy lại: 0 chỗ) → cổng đọc ĐẠT.
  - **Thử trên máy 02, trang KONAMI thật tiếng Indonesia, tài khoản GIẢ (không đặt đơn):** nhận đúng «ngôn ngữ khác» + ô còn tài khoản cũ + liên kết
    «Login dengan KONAMI ID Lain»; bấm vào thì form trống; gửi email → trang mật khẩu (nhãn vẫn là «Password»); Enter gửi được mật khẩu; trang báo sai mật
    khẩu được `error_box` nhận ra. (Lượt này chạy tay từng bước bằng `farm run`.)
  - **Đơn thử `NG26123081FA0` (07:04, tài khoản web thử, tài khoản game giả, 40.000đ) chạy trọn `jobflow` trên máy 02:** tự nhận ra trang nhớ tài khoản
    khác → bấm «KONAMI ID khác» → «không phải tiếng Anh, chạy theo cấu trúc» → gõ email, mật khẩu → kết luận đúng «sai email / mật khẩu» → tạm dừng chờ
    khách, máy về «Chờ đơn» sau 4 phút 36 giây; `purchase_touched = 0`. Đã huỷ bằng vai khách thử, **40.000đ đã hoàn, không còn gì treo**. CHƯA thử: trang OTP
    tiếng Indonesia và chặng vào Shop (đóng banner, chờ 180 giây) → đọc nhật ký đơn thật đầu tiên. Đơn cũ `NG261224904BF` nay là `completed` trên web
    → việc «Huỷ & hoàn tiền» đơn đó không còn.
  - **Đo kiểu bấm trên hộp «konami.net to Sign In» của máy 02 — KHÔNG kết luận được, giữ mặc định `--press 0`:** 6 lượt dùng được, cú đầu ăn 1/2 (thường),
    1/2 (giữ 0,1 giây), 0/2 (giữ 0,2 giây; một lượt hụt cả 9 cú liền). 3 lượt cuối bỏ (hộp còn mở từ lượt trước). Giữ nút lâu hơn không cứu được
    lượt hụt; gốc vẫn chưa rõ. Rủi ro còn lại: bước «Continue» bấm tối đa 8 lần, hụt hết thì đơn lỗi ở chặng đăng nhập (trước tiền).
  - **Con trỏ chậm / lag:** không có trong bản này, đã cài ở mục 11:37 trên.

- **2026-12-30 04:03 — WEB ĐÃ LÊN `21d8ba1` (trước đó `16d90cd`): sửa lỗi NGÂM ĐƠN; (phần tool: xem mục 06:39 ở trên):**
  - **Gốc lỗi ngâm đơn (đơn thật tối 29-12):** `FarmJobRepository::heldFor` để dành đơn 10 phút cho «máy cũ» của tài khoản chỉ vì máy đó còn hỏi
    việc; máy cũ còn 490 JPY không nhận nổi đơn 1.160 JPY nên máy USD rảnh, đủ tiền bị trả «không có việc» 11 phút. Nay chỉ để dành khi máy cũ
    nhận được CHÍNH đơn đó (dùng chung khối tính giá với `dispatch`). Shop PR #160; test đủ bộ 4449 + kiểm độc lập đạt.
  - **Lên cùng cả `main` của shop (chủ dự án chọn):** 11 commit #149–#159 của phiên khác, 4 migration. Sao lưu trước khi lên:
    `/root/backups/shopgame-20261230-040244-truoc-affinity.sql.gz` + ảnh riêng tư cùng giờ. Migration `review_auto_old_orders` làm đơn cũ chưa đánh
    giá dần thành 5★.
  - **VPS KHÔNG CÒN `git fetch` ĐƯỢC:** GitHub từ chối khoá của root, repo shop hiện không có deploy key nào (28-12 còn chạy) — chưa rõ ai gỡ, không
    tự cấp lại, chờ chủ dự án. Lần này chuyển bằng `git bundle` qua SSH: laptop `git bundle create x.bundle <bản đang chạy>..origin/main` → chép
    sang `/root` → `git fetch <tệp> refs/remotes/origin/main:refs/remotes/origin/main` → so mã commit → làm tiếp CLAUDE.md §3 bước 3 như thường.
  - **Máy phụ (lúc 04:03, đã cũ — xem mục 06:39):** chạy tool `f0141f3`. Máy 02 DỪNG có chủ đích (trang KONAMI trên máy đang nhớ tài khoản khách trước, tiếng Indonesia — giữ nguyên
    để thử bản sửa đăng nhập); 05 tạm dừng do người vận hành; chỉ 04 nhận đơn.
  - **Đo máy 02:** 6 lượt mở hộp «konami.net to Sign In» rồi bấm Cancel: cú đầu hụt 6/6, tính cả bấm lại ăn 6/25 (máy 04 trước đây ~80%). Con trỏ đúng
    đích, nút trong game ăn bình thường. Chưa rõ gốc; sẽ đo lại với kiểu bấm giữ ~0,1 giây.

- **2026-12-26 ~22:10 (đính chính 23:30) — ĐƠN THẬT ĐẦU TIÊN TRÊN `53ddd40` XONG (đơn 88, mua đủ 2/2 gói). GIAO DIỆN APP ĐỨNG HÀNG GIỜ +
  ~1.000 LUỒNG KẸT HẲN: **KHÔNG PHẢI LỖI CỦA `53ddd40`** — phòng thử cho thấy bản cũ y hệt; mồi nhiều khả năng là PHÍM ALT GIẢ trong công cụ
  đổi cửa sổ của tôi (đã bỏ); app còn lỗi tiềm ẩn «một phím Alt lẻ làm giao diện đứng» (chưa sửa). MÁY 04 ĐANG DỪNG CHỜ NGƯỜI KIỂM TRA sau
  đơn 89 (đọc mục này TRƯỚC NHẤT):**
  - **TRẠNG THÁI MỚI NHẤT nằm ở gạch đầu dòng «27-12 ~22:30» trong chính mục này.** Từ đó lỗi phím Alt ĐÃ SỬA trong mã (`app/menuguard.py`);
    các câu «chưa sửa» / «CHƯA giao» ngay dưới đây là ghi chép của 26-12 và chỉ còn đúng với bản đang cài trên máy phụ (`53ddd40`).
  - **ĐÍNH CHÍNH 23:30 (thay cho các câu «chỉ thấy trên `53ddd40`», «chặn cài đợt 2», «~520 luồng / giờ», «lùi `0cfdb33` hay không» trong
    bản ghi 22:10 — commit `c39276e`):** agent điều tra chỉ-báo-cáo (thư mục tạm `uistall\`, 43 lần chạy trên trang thử + mã app của cả
    hai bản lấy bằng `git archive`, dữ liệu giả, không cổng COM, không mạng; tôi đã kiểm `app/data` thật, `logs/` và `control.json` của bản
    cài trên laptop không đổi) báo:
    - **Cơ chế (đã tái hiện, giống hệt ở `0cfdb33` và `53ddd40`):** một thông điệp phím Alt LẺ tới cửa sổ app lúc tiêu điểm nằm trong
      WebView2 đưa cửa sổ chủ vào «chế độ menu» vô hình của Windows. Từ đó mọi `ExecuteScriptAsync` được nhận nhưng không hoàn tất, trong
      khi trang vẫn chạy và vẫn gọi API → luồng `_call` của pywebview dồn ở `semaphore.acquire()` (không hạn chờ). Thoát trạng thái: còn
      ≤ ~995 lệnh chờ thì nhả hết; nhiều hơn thì lệnh thứ 996–1995 (và 2996) không bao giờ hoàn tất → kẹt mãi 1.000–1.001 luồng. App thật
      bản CŨ trong hộp thử ra 1.012 luồng / 1.001 lệnh kẹt — trùng số đo máy phụ. Vậy 1.001 là TRẦN của cơ chế (không tăng mãi); con số
      «~520 luồng / giờ, tăng tiếp» tôi ghi lúc 22:10 là SAI.
    - **Không gây đứng:** thu nhỏ, ẩn, bị che, tải lại trang. Nhánh «tác vụ lỗi» tôi nghi lúc đầu không xảy ra lần nào.
    - **Vì sao tối 26-12 mới dính (rất có thể, CHƯA chứng minh trên máy thật):** `fgtool.ps1` (công cụ tạm của tôi) bấm một phím Alt giả
      (`keybd_event`) trước mỗi lần đổi cửa sổ; ở chế độ `desktop` và nửa sau của `kick`, cú Alt rơi lúc cửa sổ Remio đang ở trước → Remio
      chuyển sang máy phụ. Nhật ký của chính tôi khớp BA lần: 25-12 kick 02:03:36 → đứng từ 02:03:43, kick 02:04:20 → hết 02:04:23 (bản
      `bb09d31`); 26-12 `desktop` ~18:22 → đứng từ 18:22:37; `desktop` 18:30:24 → đứng từ 18:30:37. Năm lần kick 18:15–18:19 không đứng —
      chỉ giải thích được nếu lúc đó cửa sổ ở trước trên máy phụ là PowerShell chứ không phải app (không ai ghi lại). Chữ ký này có từ
      trước: ảnh ngăn xếp 24-12 16:33 (`scratchpad\dwm\hang_dump.txt`) đã có 393 luồng `_call` kẹt đúng chỗ đó. Mắt xích chưa đo: Remio có
      chuyển phím Alt giả không; ai đưa app lên trước lúc ~18:22.
    - **Đã làm 23:20–23:30:** `fgtool.ps1` bản 2 và `ops/remio/fg.ps1` (repo) KHÔNG còn phát phím nào — đổi cửa sổ bằng `AttachThreadInput`
      + `SetForegroundWindow`; đã thử trên laptop (đưa Remio lên / ra sau / kick đều đúng, Remio không bị thu nhỏ, vẫn «Connected»). CHƯA
      thử một vòng hỏi-đáp qua bộ nhớ tạm với bản 2 — phiên sau `x_ping` trước.
    - **Còn phải làm (xếp hàng, CHƯA giao):** sửa ở app — cửa sổ chủ nuốt `WM_SYSCOMMAND / SC_KEYMENU` (chữa mồi; mất Alt+Space), các
      nhịp hẹn giờ của trang (`monitor.js` 2 s, `run.js` 2,5 s, `main.js` 30 s, `core.js` 60 s — không cái nào có cờ «đang gọi dở») thôi
      gọi khi lệnh trước chưa về, và hạn chờ cho việc đưa giá trị trả về. Là MỘT việc riêng sau khi phần «máy chưa rõ» của đợt 2 commit
      (`gui.py`, `monitor.js`, `run.js` đang nằm trong phần sửa dở của agent đó). Phép kiểm cuối cần NGƯỜI THẬT bấm Alt một lần ở app.
    - **Hệ quả đúng:** lỗi rò luồng KHÔNG còn là lý do chặn cài đợt 2, và lùi về `0cfdb33` không chữa được gì (bỏ lựa chọn đó). Vẫn nên
      đóng / mở lại app máy phụ một lần để xả ~1.000 luồng đang kẹt (730 MB). Người ngồi ở máy phụ lỡ bấm phím Alt lẻ lúc app ở trước sẽ
      gặp lại hiện tượng (bấm chuột vào cửa sổ đôi khi thoát được) — tới khi app được sửa. Phiên mở kênh kế tiếp: TRƯỚC HẾT đọc các dòng
      «giao diện» từ 21:45 và số luồng (21:45 tôi còn rời bằng bản 1 có Alt). KHÔNG thử bấm Alt có chủ đích trên app đang chạy đơn.
    - **Cổng cài đợt 2 hiện giờ:** phần đợt 2 kiểm độc lập xong; máy 04 được NGƯỜI gỡ dừng giữ; kênh bộ nhớ tạm chạy được với công cụ đổi
      cửa sổ bản 2.
  - **Đơn 88 (`NG26122609FC3`, job #31, khách thật — cùng tài khoản đã đặt đơn 84 / 85; 800 Coin Sale ×1 + 190 Coin Sale ×1):** web giao
    21:12:34, tool bắt đầu 21:13:21, khách nhập OTP 21:16–21:19 (trang KONAMI không phải tiếng Anh → chạy theo cấu trúc), mua gói 1
    21:20–21:21 (bảng App Store đúng tên + giá «$4.29», bấm «Purchase» 1 lần), gói 2 21:22–21:24 («$0.89»), 21:24:38 «HOÀN TẤT — Nạp đủ
    2 gói». 49 bước, 0 bước hỏng. Web: job `done`, `wallet_state = charged`, 518 (USD nhỏ nhất), đơn `completed`, không hoàn. Sự kiện tiền
    #14 (−429) và #15 (−89) mỗi cái vào sổ ví của tool ĐÚNG MỘT dòng. Sau đơn máy về «Chờ đơn», xin đơn lại ngay.
  - **Bắt đầu trễ 47 giây — phía web, tool xử lý đúng:** nhật ký nginx của shop: `POST /api/tool/farm/claim` (lần đã tạo job) và một
    `POST /sync` cùng lúc bị trả **499** (tool tự ngắt sau 30 giây chờ), lần xin đơn kế 21:13:21 nhận lại job («Nhận lại đơn … lần giao
    trước chưa tới tool» — nhánh `status == claimed`, an toàn). Cùng lúc đó mọi lệnh cron của shop dồn lại xong một lượt lúc 21:13:12, còn
    các trang khách hỏi trạng thái vẫn trả bình thường. NGUYÊN NHÂN CHƯA XÁC ĐỊNH (nhật ký chậm của PHP chỉ có vết của một site KHÁC cùng
    máy chủ, đều đang chờ gọi ra ngoài) — đừng quy cho mã shop. 7 ngày gần nhất chỉ có 2 lần 499 như vậy (22-12 11h, 26-12 21h).
  - **Số dư ví máy 04 web thấy tụt 352,93 → 2,68 → 0 USD: KHÔNG phải lỗi — có người chỉnh tay ở app máy phụ.** Sổ ví
    (`wallet-ledger.jsonl`, đọc chỉ-đọc 21:34): 16 dòng lành, không BOM, kết thúc xuống dòng, không tệp `.torn-` / `.corrupt-` /
    `reported`, không `rename_pending.json`. Dòng 14 = `adjust`, `actor: tool`, 20:20:55, −34507 (ghi chú «admin») → 786; dòng 15–16 = hai
    sự kiện mua của đơn 88 → 268. `wallets.json`: `applied` 3…15, hàng chờ báo nhận rỗng. Nhật ký tool lúc nhận đơn: «chi phí 5,18 USD, ví
    còn 7,86 USD». 21:42 tool báo ví = 0 mà web không có sự kiện tiền mới → lần chỉnh tay thứ hai. Cấu hình ví trên web không đổi từ 19-12.
    Sổ web tự tính (50157 − 15382 = 34775) nay lệch với tool là vì hai lần chỉnh tay này — việc «chỉnh ví máy 04 trên web (đơn 84)» coi như
    người vận hành đã tự làm ở tool; CHƯA hỏi lại chủ dự án con số nào là số thật của tài khoản Apple.
  - **Có người đang làm việc tại máy phụ (21:3x–21:4x):** `farm status` 21:35–21:37 «Chưa sẵn sàng: Bluetooth chưa nối với iPhone» (vòng
    nhận đơn KHÔNG xin đơn khi chưa sẵn sàng — đúng thiết kế); 21:42 máy 04 «nghỉ — đã dừng», iPhone đang ở trang «Account» của App Store
    (có «Redeem Gift Card or Code» / «Add Money to Account»). Tôi KHÔNG bấm gì trên iPhone, không dừng / chạy máy. Kênh bộ nhớ tạm tôi mở
    21:33–21:45 (chỉ đọc: sổ ví, lịch sử đơn 88, `farm status`, một lần `farm screen`, một lần chụp ngăn xếp py-spy `--nonblocking`), đã
    đóng + dọn như mọi lần (vòng nhận thoát, lịch sử bộ nhớ tạm hai máy sạch mục kênh). **Máy 04 hiện KHÔNG nhận đơn cho tới khi người ở
    máy phụ bấm chạy lại** — đừng tự bật: ví đang 0 và họ đang thao tác tài khoản Apple.
  - **RÒ LUỒNG + GIAO DIỆN ĐỨNG — số đo, chưa có nguyên nhân:**
    - App bản mới mở 18:14:29: 44 luồng lúc 18:20. Nhật ký app: «giao diện app không phản hồi từ 18:22:37» → trở lại 18:29:55 (7 phút);
      «từ 18:30:37» → trở lại 20:19:32 (**108 phút**, «đã bỏ 90 lần cập nhật giao diện cũ»). 21:36: **1.043 luồng**, 730 MB riêng, 12.000
      handle; 21:37: 1.042; 21:43: 1.034 — KHÔNG tự rút sau khi giao diện đã trở lại → chỉ đóng / mở app mới sạch.
    - Chụp ngăn xếp 21:39: 1.001 luồng «Thread-N (_call)» cùng kẹt ở `webview/platforms/edgechromium.py` `EdgeChrome.evaluate_js` →
      `semaphore.acquire()` (pywebview 6.2.1 chờ KHÔNG hạn; `release()` chỉ nằm trong hàm nối tiếp của `ExecuteScriptAsync`): trang gọi
      `pywebview.api.…`, hàm Python đã chạy xong, giá trị trả về không bao giờ tới trang. Luồng nhận đơn, `ui-push`, `ui-watch`,
      `gateway-presence`, `mcp-http` đều bình thường — **đường tiền không dính** (đơn 88 chạy trọn sau hai đợt đứng).
    - Số đo bản cũ: `0cfdb33` chạy 24 giờ (25-12 18:27 → 26-12 18:12) vẫn 41 luồng và nhật ký không có dòng «không phản hồi» nào;
      `bb09d31` / `dfdf148` 40–48 luồng sau 16 giờ (một đợt đứng 39 giây lúc 02:03 ngày 25, tự hết). (Lúc 22:10 tôi suy ra «chỉ thấy trên
      `53ddd40`» — SAI, xem ĐÍNH CHÍNH ở đầu mục: mỗi bản chỉ có một lần so, và khác nhau là ở cửa sổ nào đang ở trước lúc tôi rời.)
    - Trùng giờ đáng ngờ: cả hai đợt đứng bắt đầu trong vòng một phút sau khi tôi rời cửa sổ Remio trên laptop (`fgtool.ps1 desktop` lúc
      ~18:22 và 18:30:24), đợt 1 hết đúng lúc tôi bấm biểu tượng app trên thanh tác vụ máy phụ (18:29:40, app bị thu nhỏ), đợt 2 hết khi
      có người thao tác tại máy phụ. Nhưng 18:14–18:22 Remio cũng ở sau từng quãng 40–97 giây mà không đứng (lúc đó cửa sổ ở trước trên
      máy phụ là PowerShell), và bản cũ để 24 giờ sau đúng kiểu «rời» ấy thì không đứng. 21:45 tôi lại rời theo cách cũ (còn phím Alt) → có
      thể đã có đợt đứng thứ ba; không kiểm lại được nếu không mở kênh. (Phần «hệ quả» ghi lúc 22:10 đã được thay bằng ĐÍNH CHÍNH ở đầu
      mục.)
  - **Lỗi của tôi — bộ theo dõi qua web chết oan 21:13–21:23:** `watch04.sh` ghép chuỗi có `claim_seen_at`, cột này NULL khi máy BẬN →
    cả dòng NULL → tưởng «không hỏi được web» và thoát đúng lúc đơn thật đầu tiên đang chạy (tôi thấy đơn khi nó đang ở bước mua, không
    phải từ đầu). Bản 2 (`watch04b.sh`, thư mục tạm): `IFNULL`, so theo id job đã kết thúc lớn nhất (job đang chạy lúc bật vẫn được báo),
    in số dư ví tool báo + id sự kiện tiền; chỉnh ví tay và máy đổi chế độ `orders ↔ idle` chỉ ghi một dòng; «ngừng xin đơn» chỉ tính khi
    máy đang ở chế độ nhận đơn. Đang chạy tới ~05:45.
  - **Việc chờ chủ dự án (đưa bằng hộp chọn ngay khi họ nhắn):** (1) đóng / mở lại app máy phụ để xả ~1.000 luồng — khi nào, ai làm;
    (2) có sửa app để một phím Alt lẻ không làm giao diện đứng (mất Alt+Space trong cửa sổ app) — tôi khuyên làm, sau phần «máy chưa rõ»;
    (2b) có làm phần «mua bằng tài khoản Apple tiền Yên» không, có trừ ví 1.870 JPY cho đơn 89 không; (3) hai lần chỉnh ví tay có phải của họ, số dư thật của tài khoản Apple;
    (4) các câu cũ ở mục 18:25 (đơn đã mua đủ mà không ghi được kết quả; tiền tới muộn dưới tên máy cũ; iPhone máy có ví gán sang tên
    chưa có ví; board hỏng lúc còn đơn dở; mã thiết bị viết cứng trong `app/fleet.py`). Việc cũ vẫn chờ: token bot Telegram. Đơn thử
    `NG261224904BF` (40.000 đ, tài khoản thử) web ghi `completed` từ 20:41 ngày 26-12, không hoàn — ai đó chốt trên web tối nay, không
    phải tôi; việc «Huỷ & hoàn tiền» đơn này coi như chủ dự án đã tự xử lý theo cách khác.
  - **Đợt 2:** agent viết phần «máy chưa rõ» vẫn đang chạy trên cây làm việc (chưa commit, chưa kiểm). Cổng cài: xem ĐÍNH CHÍNH ở đầu mục.
  - **Bổ sung 22:55 (ĐÃ SỬA 23:55 — lời giải thích «đúng quyết định Luôn dừng» lúc đầu là SAI):** từ 22:44 web ghi máy 04 ở chế độ `hold`.
    Đọc nhật ký máy 04 qua kênh lúc 23:47 (chủ dự án cho phép, chỉ đọc): 22:35:02 «Người vận hành dừng máy khi đơn đang TREO» (bấm
    «Dừng» 28 giây TRƯỚC khi web chốt `hold-done` 22:35:30) → tool thôi hỏi web về job #32; 22:44:01 «Thao tác tay (đơn đang treo): vuốt
    — không được» rồi luồng máy mới thoát với kết quả «held». Từ đó `api_state.json` vẫn ghi máy 04 `phase: holding` job 32 dù web đã `done`
    — **một máy đã dừng mà còn giữ đơn treo thì KHÔNG BAO GIỜ hỏi lại web; chỉ «Chạy lại» mới gỡ được.** Lý do treo của cả ba lần (lời
    của tool): «190 Coin Sale: thấy ô của gói … nhưng dòng giá đọc không rõ («120») — không kết luận gói đã mua, chưa mua». Nhật ký
    nginx: quản trị bấm nút chung `POST /admin/orders/89/status` NĂM lần (22:29:11 → 22:35:14), lần nào web cũng từ chối
    (`OrderRepository::assertNotWithTool` — job `sent`), chỉ `POST /admin/orders/89/hold-done` lúc 22:35:30 mới chốt được.
    Cùng lần đọc: app 1.032 luồng (không tăng), `GetGUIThreadInfo` flags = 0x0 (không ở chế độ menu), không có dòng «giao diện» nào sau
    20:19:32; WebView2 runtime 159.0.4402.78; cửa sổ ở trước trên máy phụ là PowerShell. Kênh với `fgtool.ps1` bản 2 chạy đúng (hỏi-đáp
    với Remio ở SAU, 0 lần kick). Kênh đóng 23:50, dọn sạch. KHÔNG bấm gì ở app / máy 04 (vẫn dừng giữ, chờ người bấm «Chạy lại»).
  - **YÊU CẦU MỚI + TÁM QUYẾT ĐỊNH CỦA CHỦ DỰ ÁN (26-12 ~23:40–23:55, qua hộp chọn).** Lời chủ dự án: «đơn trên web chuyển hoàn hành,
    hoàn thành tay, hủy, hoàn tiền thì đơn treo sẽ đồng bộ và xử lý theo, gỡ treo, dừng để qua đơn khác».
    1. Nút chung «Hoàn thành» / «Huỷ» / «Hoàn tiền» của quản trị được chốt đơn máy đang GIỮ ở: **«Tất cả, kể cả đối soát»** (treo sau
       đăng nhập, chờ khách, chờ máy nhận lại, đối soát). Với đối soát: Hoàn thành = coi như máy đã nạp đủ (trừ ví đủ); Huỷ / Hoàn tiền
       = coi như máy chưa nạp (nhả ví, hoàn khách). Máy đang chạy bước / đang mua thì VẪN chặn.
    2. Sau khi web chốt, máy đang dừng vì đơn đó: **«Tự dọn rồi chạy tiếp»** — cả đơn treo lẫn đơn đối soát (về màn hình chính, tắt / mở
       lại game, kiểm máy, nhận đơn khác); chỉ dừng khi máy hỏng thật (board, Bluetooth, không chụp được màn hình, tài khoản Apple
       không trả được tiền). THAY cho quyết định «Luôn dừng» (24-12).
    3. Hoàn thành tay đơn đang treo — ví máy: **«Hỏi lúc chốt»** (ô «Nạp tay bằng chính máy này — trừ ví máy», mặc định KHÔNG tích).
    4. Máy 04 tối nay: **«Mình đọc nhật ký qua Remio»** (chỉ đọc; không bật máy, không đóng app) — đã làm 23:47.
    5. Máy giữ đơn treo mà người vận hành đã bấm «Dừng»; web chốt xong: **«Gỡ treo rồi tự nhận đơn tiếp»**.
    6. Đưa lên chạy thật: **«Tự lên luôn khi kiểm xong»** (web: sao lưu rồi cập nhật shop thật; tool: cài máy phụ khi máy 04 không có đơn dở).
    7. Lỗi phím Alt lẻ làm đứng giao diện: **«Sửa, cài cùng đợt»** (mất Alt+Space trong cửa sổ app; kiểm cuối cần người thật bấm Alt).
    8. Tài khoản Apple tiền Yên: **«Làm, sau việc gỡ treo»** (nhận chắc dấu «¥» ở ô gói + bảng mua App Store, không nới chốt nhận diện gói).
    9. (27-12 ~00:05) `main` của repo shop đang đi trước bản chạy thật (`e293fab`) 8 commit + 5 migration của phiên khác (Identity V, giảm
       giá riêng từng khách, đánh giá mặc định, sửa nhiều gói…): **«Đưa cả main lên cùng lúc»** — phần web viết trên `origin/main`
       (`4442eb9`, nhánh `feat/farm-admin-close-held` ở worktree `C:\orca\shopgame-wallet`); lúc đưa lên chạy cả các migration đó (sao
       lưu DB + ảnh trước, theo CLAUDE.md §3).
  - **27-12 00:10 — đang chạy:** agent viết phần WEB (repo shop, test trước, không commit); phần «máy chưa rõ» của đợt 2 đã viết xong
    (13 tệp +491/−53, tệp test mới `app/tests/order_unsure_faults.py`, dấu bền `app/data/api_unsure.json`; tác giả báo `test_api_mode`
    1590 trên 3.10 và 3.12) — CHƯA commit, đang ở hai lượt kiểm độc lập trên bản chụp `scratchpad\b2u1\snap` (dấu vân tay
    `8b85191db485b20d`). Hai câu tác giả để lại cho chủ dự án: (a) khi sổ hỏng, các board nghỉ khác của máy phụ cũng hiện «chưa rõ»,
    phải xác nhận từng máy — chấp nhận không; (b) chính máy gặp sổ hỏng chỉ bị giữ trong bộ nhớ (mở lại app là hết giữ, như trước nay) —
    có muốn ghi bền không.
  - **27-12 ~01:33 — làm SONG SONG (chủ dự án: «tự làm hết đi, xong phần nào báo phần đó»):** ba bản sao cục bộ không remote ở
    `scratchpad\par\` — `unhold` (web chốt thì máy tự gỡ treo), `alt` (phím Alt lẻ), `yen` (nhận dấu «¥») — đều dựa trên bản chụp «máy
    chưa rõ»; xong thì lấy `git diff`, GỘP vào cây chính rồi kiểm độc lập BẢN GỘP mới commit / cài. Việc «không ghi được mốc mua → giữ máy
    chờ người» làm sau `unhold` (cùng đoạn mã).
  - **Kiểm A phần «máy chưa rõ»: KHÔNG ĐẠT (chưa commit), đang sửa.** Không có đường mua đôi / mua khi chưa ghi mốc. Lỗi chặn: tên máy cũ
    (đã đổi tên / xoá trong phiên app) bị ghi vào dấu, khoá luôn máy thật mà app không có nút gỡ. Tôi tự quyết (đã báo chủ dự án): chính máy
    gặp sổ hỏng cũng vào dấu BỀN, kể cả khi chỉ có một máy — trước đó «Chạy lại» đăng xuất khách trước khi hỏi web. Sửa kèm: hỏi web trước
    khi reset board; web nói «không còn job» thì báo admin tên tệp sổ đã cất; thêm test cho 26 đột biến lọt. Lượt kiểm B còn chạy.
  - **27-12 ~05:25 — tiến độ (CHƯA có gì commit / lên thật):**
    - **WEB:** kiểm độc lập ĐẠT CÓ GHI CHÚ (0 lỗi nặng; thử bấm trùng, đua, giả quyền: không ra lỗi tiền). Tác giả đang vá ghi chú trên bản đã
      gộp `origin/main` của shop (`dc3eee0`, 12 commit + ~7 migration chưa lên thật; bản thật vẫn `e293fab`). `ci.yml` trên main của shop hỏng
      cú pháp YAML nên CI không chạy từ 08-12 — sửa trong cùng đợt. Trước khi LÙI web về `e293fab` sau đợt này: ngoài `refunded_amount`, kiểm
      mã giảm giá đặt RIÊNG cho từng game (migration `2026_12_27_coupon_games.sql`) — bản cũ có thể áp cho mọi game.
    - **Phím Alt:** kiểm vòng một ĐẠT CÓ GHI CHÚ; lõi sau đó VIẾT LẠI (lớp .NET `NativeWindow` thay hàm cửa sổ bằng Python, vì bản Python có
      thể khoá chết GIL) → đang kiểm độc lập lại (`par\alt_snap2`, `alt_v2.diff`). `ipf_gate.py` cần thêm phép kiểm thiếu `menuguard.py`.
    - **Tiền Yên / tự gỡ treo:** viết xong, đang kiểm độc lập. Tiền Yên mới thử ảnh cửa hàng thật + ảnh BẢNG MUA dựng giả: chưa cho máy tiền
      Yên tự nhận đơn tới khi có ảnh bảng mua thật hoặc một đơn có người canh. Trước khi cài: kiểm venv máy phụ có
      `rapidocr\models\PP-OCRv6_rec_small.onnx`.
    - **Cài:** chủ dự án đã duyệt «xong thì cài lên máy phụ luôn» (khi bản GỘP đạt kiểm và không có đơn dở). Máy 04 còn giữ job 32 (web `done`).
  - **27-12 07:10 — WEB ĐÃ LÊN THẬT: `e293fab` → `16d90cd`** (PR #148 gộp vào main của shop; 7 migration chạy trước rồi mới đổi code, 8 giây,
    không lỗi). Sao lưu trên VPS: `/root/backups/shopgame-20261227-071029-truoc-chot-don-giu.sql.gz`, ảnh
    `shopgame-anh-rieng-tu-20261227-071030.tar.gz`. Kiểm trước khi lên: PHP 4304/4304 (Linux), 7 luồng trình duyệt 271/271, phpstan sạch, kiểm
    độc lập ba lượt (lượt cuối 146 ca ép mất kết nối lúc COMMIT). Sau khi lên: trang chủ, danh sách game, 3 trang game + đánh giá,
    `push-sw.js`, manifest trả 200; 0 migration còn thiếu. CHƯA bấm thử nút chốt đơn treo bằng đơn thật. Điều kiện lùi: CLAUDE.md §3 bước 5.
    - Với tool `53ddd40` (bản đang chạy ở máy phụ): đơn đối soát, hoặc đơn mà người đã bấm «Dừng» trên máy, thì web chốt xong vẫn phải bấm
      «Chạy lại» trên máy — tới khi cài bản «tự gỡ treo».
    - Lên cùng lúc (việc của phiên khác): bán gói Identity V theo danh mục, bảng sửa nhanh gói, giảm giá riêng / mã giảm theo game, phân trang +
      rà soát bảo mật, đánh giá mặc định 5★ sau 3 ngày (chỉ đơn hoàn thành từ 27-12 07:10; tắt ở `/admin/settings`).
    - CI của shop đọc được cấu hình rồi nhưng GitHub KHÔNG chạy vì tài khoản lỗi thanh toán / hết hạn mức → chủ dự án xử lý; tới lúc đó chạy
      test tay trên stack dev.
    - Để đợt sau: nút riêng «Huỷ đơn chờ khách» / «Chuyển nhân viên» hiện trang lỗi khi CSDL lỗi; ẩn cấu hình khỏi `var_dump(Database)`; đơn
      nhân viên sửa email rồi nạp tay thì gói «1 lần» còn tính theo email cũ.
    - Stack dev của shop: PHẢI đặt biến môi trường (`COMPOSE_PROJECT_NAME=napgamefarm`, cổng 8101, `APP_KEY`…, docs/DEV-WORKFLOW.md §1) trước
      `docker compose`, thiếu thì nó dựng một stack rỗng khác tên.
  - **Phần «tự gỡ treo» — kiểm độc lập: gộp được, CHƯA cài được** (0 lỗi nặng, 7 cảnh báo đang vá: dấu giữ máy phải bền qua lần mở lại app,
    hộp Apple nhận sót, một lỗi thoáng qua làm máy dừng hẳn…). Mặc định an toàn tôi đặt, CHỜ chủ dự án quyết: sổ của máy ghi «Apple ĐÃ báo mua
    thành công» mà web chốt «chưa nạp» thì máy dừng chờ người thay vì tự nhận khách kế.
  - **27-12 ~14:45 — «máy chưa rõ» XONG, đạt kiểm độc lập (0 lỗi nặng), commit riêng; CHƯA cài máy phụ.** Sổ đơn hỏng thì cất tệp + ghi dấu bền
    `app/data/api_unsure.json`: chính máy đó và mọi máy có thể còn nợ đơn bị chặn (kịch bản thường, AI, `farm` cả khi app đóng, đổi tên, nạp
    board, đặt lại dữ liệu) tới khi web trả lời hoặc người bấm «Đã kiểm tra xong»; máy khác chạy tiếp. Hỏi web TRƯỚC khi chạm iPhone / cứu
    board / USB. Lời báo nêu mọi tệp sổ đã cất. Cầu nối: hai app trên Windows không còn chung một cổng. Test: `test_api_mode` 1694/1694 trên
    3.12, 1693/1694 trên 3.10 (ca «chờ vùng ảnh 0,3 giây» lúc đỏ lúc xanh ở cả bản cũ).
    - Để sau: board sạch dò trúng iPhone của máy chưa rõ thì chuột vẫn rung trước khi app từ chối (bảng gán không đổi); `app/webdev.py` còn cho
      dùng chung cổng trên Windows; `test_rename` có thể đỏ oan khi bộ khác để `ipf_drv_*` trong thư mục tạm chung.
  - **27-12 ~14:35 — «tự gỡ treo» v3:** kiểm vòng 2 gộp được, 0 lỗi nặng, không mua đôi; đã vá thêm: bằng chứng đã mua ghi xuống sổ ngay sau
    từng gói (app chết ở gói 2 vẫn biết gói 1 đã mua), khoá `app/data/orders.lock` (app mở sau trên cùng dữ liệu chỉ xem), gửi kết quả còn nợ
    tách khỏi việc gỡ máy. Đổi hành vi: không ghi được sổ sau gói 1 thì DỪNG, không mua gói 2; sổ «đang mua» của app đã chết thì phải «Đã kiểm
    tra xong» mới đổi tên / nạp board / đổi loại tiền ví / xoá kết nối. Khe còn lại: app chết sau khi tiền trừ mà chưa đọc thấy chữ của Apple /
    game, web chốt «chưa nạp», màn sạch → máy nhận khách kế; nên xem lịch sử App Store trước khi chốt «chưa nạp».
  - **29-12 — HAI MÁY cùng nhận đơn (04 ví Yên, 05 ví USD); bản sửa «hộp lỗi mua + so coin» (việc ĐANG LÀM ở mục 28-12 ~18:45) đã xong và gộp. Tình trạng cài: xem dòng «Cài» cuối mục.**
    - Máy 05 Setup xong 28-12 21:42 (một lần bấm, ~9,5 phút), nhận đơn từ ~23:20. Điều kiện phải tự kiểm TRƯỚC khi cho một máy nhận đơn: iPhone đặt mật khẩu mua
      hàng «Always Require» — thiếu thì gói thứ hai Apple không hỏi mật khẩu, tool dừng đối soát (đơn 40, 41). Setup CHƯA kiểm điều này (việc nên làm).
    - Trang nhập OTP của KONAMI có lần bị lệch xuống ~119 px (nghi Safari phóng trang), cú bấm cố định vào ô mã trượt. Chủ dự án chỉnh tay, KHÔNG làm tự dò.
    - Đơn máy 05 phải đối soát: 40, 41 (thiếu «Always Require»); 42 gói 800: Apple báo xong, game hiện hộp **«Unable to Purchase — An unexpected error has occurred. Error
      code: 20-1-0-0»**, coin dừng ở 1.600 (đủ là 2.400), web chốt «đã nạp» sau 36 giây — CHƯA AI XÁC NHẬN khách đủ coin; 43: game ghi 35 → 1.035 mà tool không thấy hộp
      Apple; 44 (2.000 coin): không thấy cả hai hộp, coin dừng ở 2.035 — cùng tài khoản game với đơn 43 (1.035) nên chưa rõ khách đã tiêu 1.000 hay thiếu 1.000. Nghi có
      người bấm OK trên iPhone lúc máy đang chạy (đã hỏi, chưa trả lời); máy 04 chưa lần nào hụt hộp Apple.
    - Bản sửa: (1) có hộp «You're all set» của chính lần mua này rồi game hiện «An Error Occurred» / «Unable to Purchase» → tự OK → Back → vào lại shop chờ coin, tối đa 5 vòng, KHÔNG
      mua lại; coin không về → đối soát. (2) Chủ dự án chốt «A» 29-12 (thay một phần quyết định 23-12): không thấy hộp Apple nhưng game ghi A → B, A = coin cũ đọc chắc, B − A =
      đúng gói, góc màn hình không còn số cũ, mật khẩu đã xác nhận → tính ĐÃ NẠP, nhật ký ghi «không thấy hộp Apple, tính theo coin A → B». (3) Đã xác nhận mật khẩu Apple thì chữ
      lỗi của game không bao giờ ra «thất bại», luôn đối soát. (4) Lời kết quả có số coin trước → sau của từng gói / lượt.
    - Rủi ro đã biết: Apple từ chối im lặng đúng lúc coin nợ cùng cỡ của đơn trước về thì (2) tính nhầm cho khách này; đơn trước mới là đơn thiếu. Cảnh KHÔNG thấy cả hai hộp
      (đơn 44) vẫn đối soát.
    - Để sau: báo Telegram khi coin lệch / khi tính theo (2); chữ không dấu «TREN: truoc khi mua» trên ảnh khách xem; lời đối soát khi gói 1 không đọc được coin chưa nêu lý do.
    - Cài: XONG 29-12 05:38 = `f0141f3` (`v2026.12.19.1-113-gf0141f3`, 3 tệp, chỉ code; sao lưu `backup-v2026.12.19.1-108-g7c8891e-20261229-053859`). Census và cổng đọc: DAT, số dư
      hai ví trùng web. App mở lại 05:39, hai máy «Chờ đơn» từ 05:41. CHƯA có đơn thật nào chạy bản này → đọc nhật ký đơn đầu (dòng coin trước → sau; «không thấy hộp Apple…»).
    - Ví máy 04 còn 1.080 JPY nên nó bỏ qua phần lớn đơn (00:23 bỏ đơn cần 1.870 JPY); đơn dồn sang máy 05 tới khi chủ dự án nạp thêm / chỉnh số dư.
    - Còn hở, có từ trước: chữ «Insufficient…» cũ còn trên màn + hụt hộp Apple → có thể ra «thất bại» dù đã trừ tiền (chưa thấy xảy ra). Web chưa có cảnh báo đỏ cho lời «CÓ THỂ ĐÃ TRỪ TIỀN».
  - **28-12 ~18:45 — WEB ĐÃ MỞ LẠI nhận đơn; ba đơn đầu chạy bằng `7c8891e` (thay các câu «web tạm dừng», «chưa chạy với đơn thật nào» ở hai mục dưới).**
    - Mua bằng tiền Yên: CHẠY ĐƯỢC (đọc đúng giá trên bảng App Store, ví trừ khớp). Tự gỡ treo: CHẠY ĐƯỢC (web chốt đơn 90 → khoảng 40 giây sau máy
      tự nhận đơn 91).
    - Đơn 90 (hai gói): gói 1 xong; gói 2 Apple báo «You're all set» rồi game hiện hộp **«An Error Occurred — An error occurred when purchasing eFootball Coins.
      Check the status of your purchase…»**. Tool không biết hộp này → chờ 60 giây → đối soát. Người vận hành: Apple bị chậm; bấm OK → Back → vào lại
      shop coin, VÀI LẦN thì game hiện đã cộng. Chủ dự án chốt đơn «đã nạp»; số coin cuối 2.530 chưa ai xác nhận lại.
    - Đơn 91: máy đứng sau đăng nhập, lúc báo lỗi iPhone ở màn hình chính; chủ dự án đang đăng nhập ở máy khác để nạp tay → chốt «đã nạp tay»,
      ví máy 04 không trừ. Màn game «Currently Not Logged In» = tài khoản vừa được đăng nhập ở máy khác.
    - Đơn 92: nạp đủ, coin 2 → 5.002.
    - Tự gỡ hộp lỗi trên + so số coin trước / sau mỗi lần mua: xong, xem mục 29-12 ở trên.
  - **28-12 ~17:15 — ĐÃ CÀI `7c8891e` lên máy phụ (chép 17:05). WEB VẪN TẠM DỪNG tool iPhone Farm; máy 04 đang chạy kịch bản, hiện «Pool đang tạm dừng trên web nạp».**
    - Bluetooth nối lại → «Chạy lại» lúc 17:03: bước kết thúc đơn 89 xong, sổ đơn `finished` + đã báo web, web coi máy 04 rảnh, không giữ đơn nào.
    - Census trước khi chép: DAT. Chép 44 tệp, sao lưu `backup-v2026.12.19.1-95-g53ddd40-20261228-170509`. Cổng đọc: DAT, bộ đọc dấu yên dùng được, số dư
      ví trùng web.
    - **Lần mở app ĐẦU sau khi chép bị kẹt (17:05–17:10):** trang đứng ở «Đang kết nối…» không báo lỗi, `style.css` và mã trang không chạy nên không ai ra
      lệnh quét board (`farm devices`: mọi board «KHÔNG thấy»); lõi vẫn trả lời, máy chủ tệp nội bộ trả đủ tệp, cửa sổ dòng lệnh không in lỗi. Đóng / mở lại
      app một lần thì bình thường (đủ 5 board trong ~20 giây). NGUYÊN NHÂN CHƯA RÕ; chưa loại trừ bản mới. Dấu vết:
      sáu tệp trang vừa chép gồm đúng `style.css`, `core.js`, `main.js`, còn phần `vuexy/` không đổi thì nạp được → có thể do lần mở đầu ngay sau khi chép (giả thuyết, chưa thử).
    - Bộ chặn Alt: không có dòng «chưa chặn được phím Alt…» trong `farm status` / nhật ký lần mở 17:10. Kênh bộ nhớ tạm với máy phụ CÒN MỞ để đọc
      nhật ký sau khi thử Alt; xong thì đóng.
    - Còn lại, cần người: (1) bấm thử Alt trong cửa sổ app ở máy phụ; (2) ảnh thật bảng mua App Store tiền Yên (không mua, che email) hoặc ngồi xem đơn Yên
      đầu tiên → rồi mới mở nhận đơn trên web (cách mở: mục 12:35 ngay dưới); (3) chọn A / B khi máy có dấu hiệu đã mua mà web chốt «chưa nạp» (đang là A: dừng
      chờ người). Tự gỡ treo, tiền Yên CHƯA chạy với đơn thật nào.
  - **28-12 ~12:35 — (đã xong, xem mục trên) cài dở `7c8891e` lên máy phụ; web tạm dừng tool iPhone Farm từ 12:29.**
    - Mở lại nhận đơn CHỈ bằng trang quản trị web hoặc `ToolConnector::setPaused(false, null, 'farm')` (nó dời mốc giao đơn trước), KHÔNG sửa bảng `settings`
      bằng SQL: đơn CTV đã nạp tay trong lúc dừng sẽ bị giao lại cho máy (nạp hai lần). Mốc trước khi dừng: `paused = 0`.
    - Chủ dự án nhắn «bấm giúp» → đã bấm «Chạy lại» máy 04 lúc 12:30. Tool thấy đơn 89 đã chốt nhưng bước kết thúc («Về màn hình chính») hỏng vì
      BLUETOOTH board 04 ↔ iPhone chưa nối → máy dừng giữ lại, sổ đơn vẫn `holding` job #32. Tool từ chối điều khiển / xem màn máy đang giữ (đúng luật).
    - Đã thử xong, không đụng bản cài: ba script `ops/may-phu` khớp mã băm; chạy thử cập nhật 44 tệp, không cảnh báo tệp gốc; Python 3.12.16 của máy phụ đọc
      đúng «¥120», «¥590», `yenmark.problem()` rỗng.
    - Còn lại: người nối lại Bluetooth iPhone 04 → bấm «Chạy lại» → sổ hết `holding` → `farm stop` → đóng app → census → cập nhật → cổng đọc → mở app.
  - **27-12 ~22:30 — BẢN GỘP (tự gỡ treo + chặn phím Alt + tiền Yên) đạt kiểm độc lập, 0 lỗi nặng; commit cùng mục này. CHƯA cài máy phụ (vẫn `53ddd40`).**
    - Test bản chốt: `test_api_mode` 2475/2475 trên 3.10 và 3.12, `--old-shop` 1902/1902 cả hai; mọi bộ còn lại đạt trên 3.10. Python 3.12 của
      phòng thử thiếu RapidOCR → đọc giá Yên trên 3.12 phải thử ngay trên máy phụ (sau khi chép mã, trước khi mở app).
    - Người kiểm giết tiến trình 123 + 54 lần quanh các chỗ ghi sổ: không mua thừa, lời báo web khớp bằng chứng. Vá sau kiểm: mọi lần ghi sổ có
      đủ mã đơn (thiếu mã → giữ máy, người gỡ được); so mã đơn trong trả lời `GET jobs/{id}`; 429 chỉ là sai khoá khi web nói `rate_limited`;
      chỉ `job: null` mới tính là máy không giữ đơn; hàng máy đang giữ trong trang nhóm hết vỡ cột; cổng đọc cảnh báo khi thiếu mô hình «¥».
    - **Điều kiện cài:** (1) người bấm «Chạy lại» trên máy 04 (sổ còn `holding` job #32 → census chặn; đơn 89 web đã chốt); (2) tạm dừng nhận đơn
      trên web TRƯỚC khi mở app mới — máy 04 dùng ví Yên mà chưa có ảnh thật nào của bảng mua App Store tiền Yên; (3) census + cổng đọc +
      `yenmark.problem()` + thử đọc ảnh mẫu ¥ bằng venv máy phụ; (4) cài xong người thật bấm Alt một lần ở app. Census báo «thiếu mã đơn» → dừng.
    - **Chờ chủ dự án chọn:** máy có bằng chứng đã mua mà web chốt «chưa nạp» → A dừng chờ người (đang đặt, `Runner.STOP_WHEN_PAID_BUT_FAILED`)
      hay B nhận đơn tiếp.
    - Để sau: `_unsure_resume` (`runner.py`), `_pause_check` / `_hold_wait` (`jobflow.py`) chưa so mã đơn trong trả lời của web (web thật luôn trả
      đúng); thêm ca test cho `Journal.nameless` (dấu giữ còn lại trên mục đã gửi) và cho dòng bỏ mục không mã đơn trước khi gửi nợ; việc
      «không ghi được mốc đang mua → giữ máy chờ người» chưa làm.
  - **Kế hoạch (thứ tự):** (a) WEB — nút chung thành bộ phân việc tới các hàm chốt sẵn có (treo / đối soát / chờ khách / chờ máy nhận
    lại), chỉ quản trị; ô trừ ví khi nạp tay; làm NGAY ở repo shop (không đụng tệp của agent đợt 2); web lên trước nên phải chạy đúng
    với tool `53ddd40` chưa đổi. (b) TOOL «gỡ treo» — máy đang giữ đơn của khách mà không còn luồng chạy vẫn hỏi web; web đã chốt thì tự
    chạy lại đúng nhóm / kịch bản đã ghi để đường `_held_check` sẵn có dọn máy; đơn đối soát chờ web chốt rồi chạy tiếp. Vẫn CHỈ NGƯỜI gỡ
    được: sổ đơn hỏng / không đọc được, «máy chưa rõ», lỗi của máy (`halt`), bước kết thúc hỏng mà máy không sạch. Làm SAU khi phần «máy
    chưa rõ» commit (cùng tệp). (c) Lỗi phím Alt. (d) Tiền Yên. Mỗi việc kiểm độc lập riêng. Lưu ý cho chủ dự án: với ví tiền Yên, máy
    tự chạy tiếp thì đơn kế cũng treo sau đăng nhập cho tới khi xong (d). Cổng cài: `ipf_census.py` sẽ từ chối khi sổ đơn máy 04 còn
    `holding` job 32 → cần người bấm «Chạy lại» ở máy 04 trước lúc cài (hoặc hỏi chủ dự án cho một ngoại lệ hẹp lúc đó).
  - **Bổ sung 22:40 — đơn 89 (`NG2612269E904`, job #32, cùng tài khoản khách; 190 + 800 + 1.500 Coin Sale) KẸT SAU ĐĂNG NHẬP ba lần, quản
    trị nạp tay rồi chốt — nguyên nhân: tài khoản Apple TIỀN YÊN, bộ đọc chữ không đọc được dấu «¥»:**
    - Người ở máy phụ đã bỏ khai ví máy 04 trên web (bảng `farm_wallet_config` không còn dòng nào) và đặt ví ngay ở tool sang JPY (tool
      báo 50.990 JPY), bật lại máy 04 lúc ~22:06. Web giao đơn 89 lúc 22:07:37 với chi phí 1.870 JPY (= ¥120 + ¥590 + ¥1,160, đúng giá
      khai trong `tool_meta.prices.JPY.display` của ba gói).
    - 22:10 OTP, 22:11 đăng nhập xong; 22:17:30, 22:24:02, 22:28:35 tool treo «kẹt sau đăng nhập» ở bước «Mua 1. Tap chữ
      «{{package.ocr_text}}» có «{{package.price_text}}» ngay dưới»; người vận hành bấm «tiếp tục từ bước «Vào gói 7. Tap chữ «Shop»»» ở app
      tool hai lần (22:19:47, 22:24:18), lần nào cũng treo lại; 22:35:30 quản trị chốt «đã NẠP TAY … máy chưa mua gì» → đơn hoàn tất.
      `purchase_touched = 0`, `wallet_state = none` (ví tool KHÔNG bị trừ 1.870 JPY — nếu nạp tay bằng chính iPhone / tài khoản Apple của
      máy thì ví tool đang cao hơn thật đúng khoản đó; chưa hỏi chủ dự án).
    - Ảnh lỗi của job (xem tại chỗ, không chép): shop hiện thẻ «190» giá «¥120», thẻ «800» giá «¥590». Chạy bộ đọc chữ của `53ddd40`
      (RapidOCR) lên chính hai ảnh đó trên laptop: đọc ra «190», «800», «120», «590», «Remaining:1» — **mất hẳn dấu «¥»**. Bước tìm gói so
      giá theo SỐ TIỀN + LOẠI TIỀN nên không xác nhận được → không bấm → treo. Tức là tool hành xử đúng thiết kế an toàn (không mua khi chưa
      chắc gói), nhưng **với tài khoản Apple tiền Yên thì hiện đơn nào cũng sẽ treo sau đăng nhập**. Muốn chạy JPY cần một việc riêng (cách
      xác nhận loại tiền khi bộ đọc không đọc được «¥» mà không nới lỏng chốt nhận diện gói; cả bảng mua App Store cũng hiện «¥») — chưa
      làm, chờ chủ dự án chọn.
    - Luồng «treo sau đăng nhập → tiếp tục từ bước… ở app tool → quản trị chốt trên web» chạy đúng trên bản mới (lần đầu có đơn thật đi
      qua). 22:40 web còn ghi máy 04 «bận» với job #32 (đã chốt 22:35:30) — tool đang đăng xuất tài khoản khách / chưa trả máy; bộ theo dõi
      sẽ báo nếu quá ~16 phút.

- **2026-12-26 ~18:25 — ĐỢT 1 «TẦNG ĐỌC / GHI DỮ LIỆU» `53ddd40` ĐÃ CÀI: MÁY 04 NHẬN ĐƠN THẬT TRÊN `v2026.12.19.1-95-g53ddd40` TỪ 18:16:15
  («Chờ đơn» 18:17). ĐỢT 2 (hai việc sát cú bấm MUA) CHƯA LÀM (đọc mục này TRƯỚC NHẤT):**
  - **Chín quyết định của chủ dự án (mười câu trả lời qua hộp chọn, 25–26-12 — việc (3) được hỏi hai lần)** — thay cho «phương án ★» ở
    mục 18:40 bên dưới: (1) sổ ví có dòng hỏng ở GIỮA →
    **bỏ qua dòng hỏng, máy vẫn nhận đơn, chỉ báo**; (2) không ghi được mốc «đang mua» trước cú bấm MUA → **không bấm, GIỮ MÁY CHỜ NGƯỜI**
    (ĐỢT 2 — hiện vẫn như bản cũ: không mua, đơn thất bại); (3) sổ đơn hỏng → cất tệp, máy gặp đầu dừng giữ; hỏi lại sau khi kiểm thấy «cất
    sổ thì máy KHÁC đang treo đơn bị quên» → **«máy khác chạy tiếp, máy chưa rõ bị chặn»** (ĐỢT 2; có từ trước, cần ≥ 2 máy nhận đơn);
    (4) nạp firmware đổi tên khi còn đơn dở / tên mới đã có ví hay iPhone → từ chối; (5) mở app mà tệp cài đặt không đọc được → cầu nối
    `farm` **tự thử lại rồi bật / tắt theo cài đặt đã lưu**; (6) sổ đơn hỏng, chưa máy nhận đơn nào cất đi → kịch bản thường bị chặn;
    (7) **cách cài: «đợt này trước, hai việc sát cú mua đợt sau»**; (8) đổi tên máy khi ví còn tiền tạm giữ → từ chối; (9) thay board hỏng
    bằng board dự phòng mang tên khác → **cho nạp thẳng nếu tên hiện tại của board dự phòng trống dữ liệu**. Tôi tự quyết thêm (cùng nguyên
    tắc «chờ ở trạng thái an toàn»): bấm Chạy đúng lúc `settings.json` / `install.json` bị giữ → máy chờ rồi tự chạy.
  - **`53ddd40` gồm gì** (chi tiết ở lời commit): lõi `store.py` (`DataError / DataBusy / DataCorrupt`, `read_json / write_json /
    replace_retry / set_aside`, `no_paths` lọc đường dẫn khỏi lời gửi web / Telegram / trạng thái / nhà cung cấp AI); sổ ví (`wallets.py`:
    dòng cuối ghi dở cất sang `wallet-ledger.jsonl.torn-<giờ>`, dòng hỏng giữa bỏ qua + báo một lần — dấu `wallet-ledger.reported.json`,
    Telegram loại `ledger`, dòng thường trực ở trang Ví; lệnh ghi tiền không báo lỗi sau khi đã ghi); vòng nhận đơn chờ / dừng giữ khi tệp
    bị giữ / hỏng (`runner.py`, `jobflow.Journal`); đổi tên / xoá máy lúc nạp firmware (`gui.py`: kiểm trước khi nạp, dấu
    `app/data/rename_pending.json`, chuyển «ví trước» chạy lại được, còn dấu thì khoá cả hai tên); board dự phòng; `farm stop` không phụ
    thuộc tệp dữ liệu; cầu nối tự thử lại; dấu «app đang mở» trong `control.json` (`app_open` + pid + `marked_at`) — **đổi hành vi:** app
    đang mở mà cầu nối không bật (kể cả người dùng tự tắt) thì `farm` từ chối, không tự mở cổng board; `--local` như cũ. Test mới:
    `test_dataio` 305, `test_dataguard` 164, `test_rename` 275, `io_faults`, phần 50 (`order_faults`) + 51 (`order_loop_faults`) của
    `test_api_mode` (1385; `--old-shop` 1067), `test_wallets` 239.
  - **Kiểm độc lập bốn vòng (8 lượt agent chỉ-báo-cáo: 2 + 3 + 2 + 1):** vòng 1 — tầng dữ liệu đạt có ghi chú, đường tiền KHÔNG đạt (mất cờ dừng giữ,
    `farm stop` hỏng khi tệp bị giữ, cầu nối tắt cả phiên, + lỗi «máy khác bị quên» có từ trước); vòng 2 (ba lượt), vòng 3 (hai lượt), vòng 4
    (một lượt) — đều «đạt có ghi chú, không chặn cài». Tiêm lỗi: tiến trình ngoài giữ 7 tệp khi hai tiến trình đọc / ghi dồn dập — bản mới
    0 lần đọc rỗng, 0 mục mất (Python 3.10 và 3.12); mã cũ 66.831 lần đọc rỗng, mất 2/3 nhóm và khoá web nạp. Hơn 3.800 ca tiêm lỗi sổ ví
    (dòng cuối cắt ở mọi byte, hỏng giữa lúc ghi / đổi tên) số dư luôn đúng. Không ca nào mua đôi, bấm mua khi chưa ghi mốc, xin đơn khi
    chưa đọc được ví. Python 3.12 (bản máy phụ dùng) bản cuối: `test_api_mode` 1385, `test_wallets` 239, `test_dataio` 305,
    `test_dataguard` 164, `test_rename` 275 đạt. **Chưa thử bằng:** đơn thật, board / iPhone thật (nạp, đổi tên), cửa sổ pywebview thật.
  - **Cài 2026-12-26 18:12–18:22 (máy 04 nghỉ ~5,5 phút):** kênh bộ nhớ tạm mở lại 18:11 (bàn phím laptop nghỉ > 2 giờ); cổng dừng đạt
    (không đơn dở); `farm stop` 18:12; đóng app; hai script cài khớp mã băm; **đếm dữ liệu lúc app đóng: ĐẠT** (2 dòng `devices.json`, 1
    nhóm, 1 ví, sổ ví 13 dòng 0 hỏng, mọi id trong `applied` đều có dòng sổ, sổ đơn không đơn dở, không tệp `.tmp` / `.torn-` / `.corrupt-`
    / dấu đổi tên); `--dry` = đúng 31 tệp của `git diff --name-only 0cfdb33 53ddd40 -- app/`; chép 18:13:39, sao lưu
    `backup-v2026.12.19.1-93-g0cfdb33-20261226-181339`; **cổng đọc** (mã mới đọc một BẢN CHÉP `app\data`, rồi xoá bản chép): ĐẠT, số dư ví
    máy 04 mã mới tính trùng bản sao trên web; bộ vá dữ liệu chạy thử 0 thay đổi; app mở 18:14:29, `farm` trả lời qua cầu nối, đủ 5 board;
    `farm start` 18:16:15 → «Chờ đơn» 18:17:57, web thấy máy xin đơn cách 2–4 giây, ví do bản mới báo lên không đổi; 18:20 không cảnh báo,
    không tệp lạ (chỉ `control.json` được ghi lại lúc mở app); kênh ĐÓNG 18:22 (vòng nhận chết, lịch sử bộ nhớ tạm hai máy đã dọn).
    18:29:52–18:30:15 tôi lỡ thu nhỏ cửa sổ app ~25 giây (bấm biểu tượng app ở thanh tác vụ lúc nó đang ở trước) rồi đưa lại lên — ảnh
    chụp 18:30: «Đã kết nối», «Máy & board 5», «Nhóm & Kịch bản 1», máy 04 «Chờ đơn», không dải lỗi. Hai script đếm / cổng đọc nay ở
    `ops/may-phu/ipf_census.py`, `ipf_gate.py` (cách dùng: CLAUDE.md §5 mục 8); bản bọc để gửi qua bộ nhớ tạm còn ở scratchpad phiên này.
  - **LÙI BẢN (đọc trước khi lùi về `0cfdb33` hay cũ hơn):** đóng app; trong `app\data` KHÔNG được còn `rename_pending.json` (bản cũ không
    hiểu dấu → máy tên mới nhận đơn không kiểm tiền: phải mở lại bản mới cho nó làm nốt việc đổi tên trước) và sổ ví không có BOM / dòng
    hỏng / dòng cuối ghi dở (bản cũ đọc sai số dư hoặc ném lỗi); rồi chép ngược thư mục backup, xoá các tệp trong `<backup>\_tep_moi.txt`,
    mở lại app. `control.json` do bản mới ghi thì bản cũ đọc được (đã thử).
  - **QUY TẮC TẠM «không đổi tên máy có ví» — CHỈ NỚI MỘT PHẦN:** đổi tên bằng «nạp firmware tên mới» lên board mà app ĐÃ BIẾT tên cũ
    (đã quét) nay an toàn (kiểm trước, chuyển ví trước, có dấu). VẪN ĐỪNG: «Xoá sạch» board rồi nạp tên KHÁC, hay nạp tên mới lên board
    im / trắng của một máy có ví — đường này không chuyển dữ liệu, ví ở lại tên cũ; gán iPhone của máy đó sang tên mới thì máy tên mới
    nhận đơn mà web KHÔNG kiểm tiền (lỗ có từ trước, chờ chủ dự án quyết).
  - **ĐỢT 2 (đã chốt hướng, chưa làm — làm + kiểm riêng rồi cài lần nữa):** (a) không ghi được mốc «đang mua» → treo máy theo cơ chế «kẹt
    sau đăng nhập» (phải đổi thứ tự trong `jobflow`: ghi đĩa → đặt `_marked` → báo web `purchasing` → bấm; thử ghi lại 10–15 giây ngoài
    khoá; đã mua 1/2 gói thì giữ «đối soát»; bản ghi treo chỉ trong bộ nhớ mà tắt app là mất — cần dấu riêng trên đĩa; phân tích của người
    kiểm ở scratchpad `stageA\vA`); (b) «máy chưa rõ» sau khi cất sổ đơn hỏng (dấu trên đĩa, hỏi web trước khi chạm iPhone); (c) đơn đã mua
    đủ mà sổ bị giữ > ~1 giây lúc ghi `finished` → nay thành «đối soát» với lời sai «Tool bị tắt giữa lúc mua» (có từ trước; nên giữ kết
    quả trong bộ nhớ và ghi lại tới khi được).
  - **Còn mở, CÓ TỪ TRƯỚC, cần chủ dự án quyết (chưa hỏi):** tiền của đơn web gửi MUỘN dưới tên máy cũ sau khi đổi tên rơi vào sổ tên cũ;
    gán iPhone của máy có ví sang tên chưa có ví; board hỏng đúng lúc máy còn đơn dở / đơn treo (không nạp được tên máy đó lên board nào);
    `install.json` hỏng hẳn thì mọi lời gọi web dừng tới khi sửa tay (có cần nút «tạo mã mới»?); `app/fleet.py` có hằng UDID trong repo
    public và `Manager.rescan` ghi chúng vào `devices.json` khi danh sách máy trống.
  - **Điểm nhỏ còn lại của `53ddd40` (không chặn):** `control._alive` — đồng hồ Windows bị chỉnh LÙI > 2 giây giữa lúc app bắt đầu và lúc
    ghi dấu, hoặc nhảy TIẾN nhiều khi app chạy quyền khác, thì app đang mở có thể bị `farm` coi là đã đóng (chỉ hại khi cầu nối không trả
    lời); mở HAI app thì app sau đóng sẽ xoá dấu của app trước (bản cài có khoá `.install.lock` chặn); tắt máy kiểu Fast Startup có thể để
    `farm` báo nhầm «app ĐANG MỞ» (lời báo có cách gỡ; dùng «Khởi động lại»); `no_paths` còn sót phần sau của tên thư mục có dấu cách khi
    đường dẫn không nằm trong nháy và không thuộc thư mục nhà của máy; tin Telegram «sổ ví hỏng» là «nhiều nhất một lần» (mất mạng đúng lúc
    thì mất, dòng ở trang Ví vẫn còn); `wallets.lock` bị giữ hẳn thì mỗi lệnh ví chờ ~1,2 giây; vài bộ test (`test_presence`, `test_webdev`,
    `test_mcp`) còn tạo / đọc tệp trong `app/data` MẶC ĐỊNH → chạy test trên một BẢN CHÉP của cây, đừng chạy từ repo có dữ liệu thật.
  - **Hai sự cố trong lúc làm (để rút kinh nghiệm):** (1) agent sửa mã chạy `cleanup.run` mà quên đổi `cleanup.ROOT` → xoá 2 tệp nhật ký cũ
    trong `logs/` của laptop (dữ liệu `app/data` không bị đụng) → từ đó mọi agent chạy test trên bản chép trong scratchpad; (2) tôi mở hộp
    hỏi lúc 22:25 ngày 25-12 khi chủ dự án đã rời máy → cả dây chuyền đứng 14 giờ (hộp hỏi chặn luôn việc nhận kết quả agent).
  - **Việc chờ chủ dự án (không đổi):** bấm «Huỷ & hoàn tiền» đơn thử `NG261224904BF`; chỉnh ví máy 04 trên web (đơn 84); token bot
    Telegram; nói «gửi mã» để thử OTP đúng; `gitnexus` cài toàn cục + thư mục `.gitnexus/` trên laptop (agent phân tích để lại). **Vẫn chưa
    có đơn MUA thật nào chạy trên các bản từ `07a709e` tới nay** — đơn thật đầu tiên phải xem kỹ.

- **2026-12-25 ~18:40 — ĐỢT GIAO DIỆN THỨ HAI `0cfdb33` ĐÃ CÀI: MÁY 04 NHẬN ĐƠN THẬT TRÊN `v2026.12.19.1-93-g0cfdb33` TỪ 18:28:52. TẦNG
  ĐỌC / GHI DỮ LIỆU PYTHON CÓ LỖI TIỀM ẨN TRÊN ĐƯỜNG TIỀN — CHỦ DỰ ÁN ĐÃ DUYỆT SỬA (đọc SAU mục «2026-12-26 18:25» ở trên — đợt 1 đã cài):**
  - **QUY TẮC TẠM cho tới khi cài xong đợt Python:** KHÔNG đổi tên máy, KHÔNG nạp firmware với tên mới cho máy đang có ví (xem «đổi tên máy»
    bên dưới). Không sửa tay các tệp trong `app\data` bằng Notepad / PowerShell (tệp có BOM bị đọc thành rỗng).
  - **Chủ dự án chốt 2026-12-25:** ~10:25 «ok làm hết» = ba việc tôi nêu (lỗi «số đếm nhóm = 0», nút bị khoá khi Python không trả lời, hai
    chỗ ở bước mua). ~15:00 (AskUserQuestion) về lỗi tầng dữ liệu: **«Sửa cả hai, cài riêng»** = sửa cả phần nhóm / máy / cài đặt lẫn phần
    ví / sổ đơn, thành đợt riêng SAU đợt giao diện, kiểm độc lập kỹ rồi cài lần hai. Bốn câu hỏi về cách xử lý (tôi gửi ~16:00, CHƯA có trả
    lời → làm theo phương án ★ và HỎI LẠI trước khi cài): (1) sổ ví có dòng hỏng ở GIỮA tệp → ★ dừng ví (máy có ví ngừng nhận đơn tới khi
    sửa tay) / bỏ qua + báo động; (2) không ghi được mốc «đang mua» ngay trước cú bấm mua → ★ không bấm, đơn thất bại + hoàn tiền như hiện
    nay / dừng giữ máy; (3) sổ đơn hỏng → ★ cất tệp, dừng giữ máy gặp đầu tiên, máy khác chạy sổ mới / dừng mọi máy; (4) nạp firmware đổi
    tên khi máy còn đơn dở hoặc tên mới đã có ví / iPhone → ★ từ chối / cho ghi đè sau khi xác nhận. Bộ đệm (`catalog`, phiên game) hỏng
    thì cất tệp rồi làm mới (tôi tự chọn — không phải tiền). **CHƯA được duyệt, KHÔNG làm:** «máy từng có ví mà nay không có thì không
    nhận đơn»; «giữ bản `.bak` của `groups.json` trước mỗi lần ghi».
  - **Đợt giao diện thứ hai = commit `0cfdb33`** (chỉ `app/web/` + test giao diện; `gui.py` / `control.py` / `store.py` / `runner.py`
    KHÔNG đổi):
    • **Thử bước mua luôn hỏi:** nút «Chạy thử bước này» của TỪNG bước trong giai đoạn «Mua» trước đây chạy thẳng `test_api_steps` không hỏi;
      nay đi chung hàm `askBuy` (`orders.js`) với nút «Thử» cả giai đoạn — hỏi «… sẽ BẤM THẬT trên máy đang chọn (<máy>) …», mọi bước của
      giai đoạn mua đều hỏi. Thứ gửi lên máy là BẢN SAO các bước lúc đồng ý; máy đang chọn / bước đổi (kể cả lúc hộp nhập `{{biến}}` mở) →
      không gửi. Các đường khác KHÔNG tới được bước mua (`testFlow` chỉ gửi «Đăng nhập», `runFrom` bỏ qua kịch bản nhận đơn, `run_step` chỉ
      cho kịch bản thường — có test tĩnh khoá danh sách chỗ gọi). Khung «Xử lý tay» không đổi.
    • **«Tiếp tục từ bước…» (`holdResume`)**: sau khi xác nhận, kiểm lại đơn treo còn, `can_resume`, đúng `job` + `ref` đã hiện, bước còn
      trong danh sách, và không vừa có thao tác tay mà hộp chưa có ô tích; sai → không gửi lệnh. Python chưa nhận mã đơn ở lệnh này (trạng
      thái trên trang chậm tối đa ~2,5 giây) — bịt hẳn phải thêm tham số ở `machine_hold_resume`, CHƯA làm.
    • **Cờ «đang chạy»:** mọi lần chờ Python đi qua `holdWork` (`core.js`), giới hạn theo loại việc ở bảng `WORK`. Quá hạn → toast lỗi ở
      lại; chỉ NHẢ cờ ở việc phía Python có chốt từ chối chạy trùng (`_Using` / `Claims`, `sysinfo._exclusive`, `HoldRequests.enter`…);
      GIỮ cờ ở nạp / xoá firmware, đọc chip, ghép nối / Developer Mode / Mount, dò máy, dọn dữ liệu, lưu nhóm, Telegram / AI (không có chốt)
      — gỡ bằng «Tải lại GD». Trả lời muộn không phá lần chạy mới và vẫn hiện đủ kết quả. Lần bấm bị chặn luôn có toast.
    • **«Dừng tất cả»**: gắn ngay lúc nạp trang; app không trả lời lần đọc trạng thái (3 giây) → vẫn hỏi theo trạng thái đọc gần nhất (nói
      rõ trong hộp); lệnh dừng không được trả lời (10 giây) → báo «CHƯA chắc các máy đã dừng» + gửi lại được; chưa nối được app → chỉ cách
      `farm stop <máy>`.
    • **Khởi động:** `init()` chỉ chạy khi `window.pywebview.api.groups_list` đã là hàm, đúng một lần; hỏng / chờ quá 15 giây → dải đỏ đầu
      trang (chỉ nút «Tải lại GD»); lần tải danh sách nhóm đầu lỗi / im / rỗng → hỏi lại, hết lượt thì báo; danh sách về muộn không kéo
      người dùng khỏi trang đã mở.
    • **Lưu nhóm:** xếp hàng trong `saveGroupSilent`; lưu xong muộn → không chạy máy, yêu cầu bấm lại; phần sửa thêm lúc đang lưu vẫn «chưa
      lưu»; mở lại nhóm lúc đang lưu → hiện đúng bản đang lưu. `askForm`: hộp mới thay hộp cũ → hộp cũ về «huỷ». Vùng toast cuộn, không che
      thanh trên cùng; chạy thử có bước hỏng → «Xong (có lỗi)».
  - **Kiểm độc lập BA vòng, không CRITICAL** (soát mã + Chrome không giao diện; cửa sổ pywebview thật + `UiPusher` thật). Cửa sổ thật: nới
    khe nạp API 0,8 giây → bản cũ khởi động hỏng 12/12 (hai số đếm 0, không `hashchange`, không quét board, lỗi `groups_list is not a
    function`), bản mới đúng 12/12; khe tự nhiên khi nạp lại 3–12 ms, khi mở nguội 46–53 ms (bản cũ hỏi mỗi 100 ms nên CÓ THỂ trúng).
    «Dừng tất cả» khi `run_status` treo: bản cũ im lặng, bản mới ra hộp sau 3,0 giây. Thử bước mua: bản cũ chạy thẳng, bản mới hỏi, «Huỷ»
    không gọi lệnh. 13 toast dồn: 0 điểm của ba nút thanh trên bị che (trước khi sửa: che hết). Hộp hỏi mở 47 giây: 47/47 lệnh đẩy trả lời.
    `test_ui_confirm` 231, `test_ui_init` 50 (mới), `test_ui_holds` 298 (mới, ~2–3 phút / lần), `test_ui_boot` 11, `test_ui_steps` 184,
    `test_ui_controls` 20, `test_webdev` 106, `test_ui_push` 52, `test_mcp` 230, `test_install` 29, `test_portable` 19, `test_groups` 189,
    `test_presence` 123, `test_wallets` 102, `test_iphonesetup` 127, `test_api_mode` 1290 — 0 phép kiểm hỏng. Vòng 2 phát hiện hai lỗi do
    chính lượt sửa sinh ra (mở lại nhóm lúc đang lưu → ghi bản cũ đè bản mới; toast dồn che «Dừng tất cả») — đã sửa và kiểm lại ở vòng 3.
  - **Cài lên máy phụ 18:24–18:34:** mở kênh lúc chủ máy ngừng gõ 20 giây (cửa sổ app đang ở trước bên máy phụ → bấm Terminal → chọn
    «Windows PowerShell») → web không đơn dở → `farm stop` 18:25:55 → đóng app → mã băm bộ cài khớp → **đếm tệp dữ liệu lúc app đóng (chỉ
    số đếm):** mọi tệp `.json` đọc được, không BOM; `wallet-ledger.jsonl` 13 dòng, `api_journal.jsonl` 27 dòng — 0 dòng hỏng, đều kết thúc
    bằng xuống dòng; không có tệp `.tmp` sót → chạy thử ra ĐÚNG 20 tệp của `git diff --name-only bb09d31 0cfdb33 -- app/` → cài, sao lưu
    `backup-v2026.12.19.1-90-gbb09d31-20261225-182652` → bộ vá dữ liệu 0 chỗ sửa → mở app 18:27:13 → `farm start` **18:28:52** → 18:30:34
    «Chờ đơn», web thấy máy xin đơn cách 2 giây. Máy 04 nghỉ ~3 phút. Lùi = chép ngược thư mục sao lưu, xoá tệp ghi trong `_tep_moi.txt`
    (`test_ui_holds.py`, `test_ui_init.py`). Đóng kênh 18:34 (vòng nhận chết — kiểm hai lần; máy phụ gỡ 24 mục `IPF…:`, laptop gỡ hết).
    KHÔNG kiểm bằng UI Automation lần này (cố ý, xem dòng dưới) → trên máy thật mới chỉ biết: đúng phiên bản, app mở, máy nhận đơn.
  - **Đợt «không phản hồi» 39 giây lúc 02:03 — vẫn CHƯA rõ nguyên nhân; số liệu mới:** từ 02:04 tới 18:25 (16 giờ, máy 04 chạy, ~980 lượt
    tự quét) KHÔNG có đợt nào; lần mở app 18:27 KHÔNG đọc cây giao diện → 7 phút đầu không có đợt nào (một mẫu — chưa đủ kết luận). Giữ quy
    tắc: không chạy vòng đọc cả cây UI Automation lúc app mới mở / lúc máy đang nhận đơn.
  - **«Số đếm nhóm = 0» đêm 24→25 — nguyên nhân của LẦN ĐÓ vẫn chưa xác định.** ĐÃ LOẠI giả thuyết «`init()` chạy lúc `api` rỗng» cho
    lần đó: «Máy & board 5» chỉ có được qua lệnh đẩy của `Api.esp_scan`, mà chỉ trang mới gọi `esp_scan` → `init()` đã chạy qua dòng đó.
    Còn lại: câu trả lời `groups_list` không về trang, hoặc `store._read` trả `[]` vì tệp bị một tiến trình NGOÀI giữ đúng lúc (không tìm
    thấy gì trong app ghi `groups.json` lúc mở app). Chạy đua khởi động vẫn là lỗi CÓ THẬT (số đo ở trên) và đã bịt ở `0cfdb33`.
  - **LỖI TIỀM ẨN Ở TẦNG ĐỌC / GHI DỮ LIỆU (điều tra + tiêm lỗi vào mã thật trên thư mục tạm; CHƯA sửa):** `store._read` nuốt lỗi đọc →
    `[]`; `get_settings` → `{}`; `wallets._ledger` nuốt `OSError` → thiếu dòng; `store._write` / `Journal._write` không thử lại khi
    `os.replace` bị từ chối. Đo trên Windows: đọc tệp đúng lúc luồng khác `os.replace` → `PermissionError` ~6% số lần đọc trong vòng dồn dập
    (3.10 và 3.12 như nhau); `os.path.exists` KHÔNG sai giữa lúc thay tệp (0 / 260.000 lần) → `_ensure()` không gieo đè. Vì các lần đọc–sửa–
    ghi nằm trong khoá, chỉ một tiến trình NGOÀI giữ tệp đúng lúc mới gây được (xác suất thấp), nhưng khi xảy ra: `save_group` → mất các nhóm
    khác; `delete_group` → 0 nhóm; `upsert_device` → mất máy khác; `save_settings` → mất địa chỉ + khoá web nạp; `wallets.rename` → xoá
    trắng sổ ví; `apply_config` → web đặt 100.000 thành 200.000; `wallets.remove` → bỏ được ví đang tạm giữ tiền; `Journal.get` đọc hỏng →
    `None` (không thấy đường mua hai lần; kết quả «done» chưa gửi có thể thành «review»). **Ba lỗi KHÔNG cần tiến trình ngoài:** (N1) sổ
    ví có dòng cuối ghi dở (mất điện) → dòng ghi kế tiếp dính vào và MẤT, id vẫn vào `applied` (đã chạy: mua 30.000, số dư vẫn 100.000);
    (N2) nạp firmware đổi tên máy (`gui.py` ~1217–1285) không kiểm đơn dở trong sổ đơn (sổ khoá theo tên máy) và `except: pass` có thể bỏ
    qua `wallets.rename` khi `rename_in_groups` ghi hỏng → máy tên mới KHÔNG có ví → nhận đơn không kiểm tiền; (N3) tệp JSON có BOM bị đọc
    thành rỗng. Báo cáo + kế hoạch sửa chi tiết (8 bước C1–C8, bảng từng nơi gọi, danh sách test) nằm ở scratchpad
    `readrace\dieu-tra-tang-du-lieu.md` và `readrace\ke-hoach-sua-tang-du-lieu.md` — **kế hoạch là do MỘT agent viết, phần lớn dòng là «đọc
    mã», chưa ai kiểm chéo: coi là giả thuyết, bước đầu của agent sửa phải là test tiêm lỗi trên mã CHƯA đổi.**
  - **CÒN MỞ của `0cfdb33` (việc đầu của lần sửa giao diện sau; không cái nào chặn chạy đơn):** toast che hai nút «Xác nhận» / «Huỷ» của hộp
    nhập (`askForm`, vd «Tiếp tục từ bước…») ở cửa sổ nhỏ nhất 1024×640 từ 2 toast (có từ trước; cú bấm rơi vào toast nên không gửi gì;
    Enter / Esc vẫn dùng được) → cho toast xuống dưới hộp nhập như với hộp hỏi; rời nhóm lúc đang lưu vẫn hỏi «thay đổi CHƯA LƯU… Bỏ?» dù
    lần lưu đã gửi sẽ xong; đang mở hộp sửa bước mà rời hẳn nhóm rồi Xác nhận → phần sửa mất không báo; `group_save` trả `ok:false` bị coi
    là lưu xong (Python hiện chỉ ném lỗi); xoá nhóm lúc đang lưu mà lần lưu ghi sau → nhóm sống lại; vùng toast nhảy xuống cuối khi có
    toast mới; test còn để lọt: bản nhớ lúc lưu dùng chung đối tượng, ảnh mẫu chụp chậm không kiểm lại bước, mở trang theo địa chỉ bỏ so
    địa chỉ. Chưa kiểm được: thời gian thật của các giới hạn (đã rút ngắn hằng khi thử), tỉ lệ màn hình 125–150%, lệnh backend thật.
  - **Theo dõi:** `real2lang\watch04.sh` bật lại 18:30 (mỗi lượt 8 giờ rồi tự dừng — hết hạn thì bật lại). Kênh đã đóng → chỉ XEM được
    máy 04 qua web. Vẫn CHƯA có đơn MUA thật nào chạy trên các bản từ `07a709e` tới nay (đơn mới nhất vẫn #30).
  - **Agent điều tra đã cài `gitnexus` (npm toàn cục) trên laptop và để lại thư mục chỉ mục `.gitnexus/` trong repo** (đang bị bỏ qua bởi
    `.git/info/exclude`) — đã báo chủ dự án, chưa gỡ.

- **2026-12-25 ~02:30 — HỘP HỎI «CÓ CHẮC KHÔNG» NAY LÀ HỘP THOẠI RIÊNG CỦA APP (`bb09d31`), ĐÃ CÀI (đọc sau mục «18:40» ở trên — bản đang
  chạy nay là `0cfdb33`; các điểm «CÒN MỞ» (1) cờ kẹt và (2) hai chỗ ở bước mua, cùng lỗi khởi động, ĐÃ sửa ở `0cfdb33`):**
  - **Chủ dự án chốt 2026-12-24 ~23:10: «sửa ngay, cài luôn»** điểm (W1) của mục «19:50» bên dưới (để một hộp `confirm()` của app mở quá
    30 giây lúc máy có nhật ký → báo «giao diện KHÔNG PHẢN HỒI» nhầm). Các việc khác quanh bộ đẩy `UiPusher` CHƯA được duyệt — không làm.
  - **Bản sửa = commit `bb09d31`, chỉ phía giao diện** (`app/web/`: `core.js`, `groups.js`, `run.js`, `esp.js`, `devices.js`, `orders.js`,
    `monitor.js`, `ai.js`, `main.js`, `wallets.js`, `steps.js`, `style.css`, `index.html`, `_test.html`; test mới
    `app/tests/test_ui_confirm.py`; `gui.py` / `control.py` KHÔNG đổi). Không còn `confirm()` / `alert()` nào của trình duyệt trong `app/web`
    (trước: 27 chỗ `confirmBox`, một `confirm()` ở `ai.js`, một `alert()` ở `devices.js`).
    • Hộp `#confirm-modal` (lớp 3150, trên hộp nhập `#modal`): `confirmBox(msg)` trả lời hứa, `true` CHỈ khi người dùng chủ động bấm
      «Đồng ý»; `noticeBox(msg)` một nút «Đã hiểu». Chữ đưa vào bằng `textContent`. Mỗi lúc một hộp, lời gọi sau xếp hàng. Tiêu điểm giữ
      trong hộp; Enter / Space tác động lên nút đang giữ tiêu điểm; Esc = huỷ; bấm ra ngoài không làm gì; phím không lọt xuống trang. Cú
      bấm BẮT ĐẦU trong 400 ms đầu (hoặc trước khi hộp hiện) và phím lặp không bao giờ thành «Đồng ý» (bấm đúp / giữ Enter ở nút gốc).
    • **Hộp mới KHÔNG đóng băng trang** (hộp cũ thì có) → mọi chỗ gọi `await` rồi KIỂM LẠI sau câu hỏi; đã khác lúc hỏi thì KHÔNG LÀM + toast
      «bấm lại»: thử giai đoạn «Mua» (câu hỏi nay nêu tên máy; máy đang chọn `SEL` hoặc các bước đổi → không chạy), bắt đầu nhận đơn, «Chạy
      lại» / chạy từ bước, xoá nhóm / kịch bản, «Đã kiểm tra xong» (máy còn giữ đúng lý do đã hiện), «Dừng ngay» (đúng mã đơn đang làm +
      đơn treo), nạp / xoá / khởi động lại board (thẻ đang hiện của đúng cổng), Setup / con trỏ / danh mục (không chạy chồng việc cùng khoá).
    • Đang có hộp hỏi / thông báo thì đổi địa chỉ (nút Back) không điều hướng, không xếp thêm câu hỏi. Toast nằm DƯỚI hộp khi hộp mở (không
      che chữ / nút); hộp HỎI đang mở thì toast không tự hết hạn, đóng hộp tính lại giờ. Tự đọc lại 60 giây tạm nghỉ khi đang hỏi. Thông
      báo sau Setup không còn giữ nút. Bấm đúp «Dừng tất cả» / «Danh mục» chỉ ra một hộp.
    • **Quy tắc cho lần sửa sau:** thêm chỗ hỏi mới thì PHẢI `await confirmBox(…)` (thiếu `await` → `!Promise` luôn sai → thao tác chạy
      KHÔNG HỎI) và kiểm lại trạng thái sau câu hỏi. `test_ui_confirm.py` có phép kiểm tĩnh canh `await` + cấm `confirm(` / `alert(` /
      `prompt(` trong `app/web/*.js`.
  - **Kiểm độc lập HAI vòng, không CRITICAL** (một agent soát mã + Chrome không giao diện với phím / chuột thật qua CDP; một agent chạy cửa sổ
    pywebview thật + `UiPusher` thật, API giả). Cửa sổ thật, bấm đúng nút «Khởi động lại», đẩy `__runLog` mỗi giây: bản CŨ hộp mở 45 giây →
    đứng sau 30,2 giây, 0 lệnh được trả lời; bản MỚI hộp mở 48 giây → 48/48 lệnh trả lời, chậm nhất 7 ms, không đợt đứng, dòng nhật ký hiện
    trong trang lúc hộp mở. 15 ca toast + hộp (3 cỡ trang, 2 nền): quét lưới 6 px, 0 điểm của hộp bị che. Soát mã: không đường nào chạy thao
    tác khi chưa đồng ý; làm hỏng thử 72 kiểu, còn lọt 2 kiểu vô hại; `test_ui_confirm` 230 (10 lần liên tiếp), `test_ui_boot` 11,
    `test_ui_steps` 184, `test_ui_controls` 20, `test_webdev` 106, `test_ui_push` 52, `test_mcp` 230, `test_install` 29, `test_portable` 19,
    `test_groups` 189, `test_presence` 123, `test_wallets` 102, `test_iphonesetup` 127, `test_api_mode` 1290 — 0 phép kiểm hỏng. Vòng 1 tìm ra
    6 điểm, ĐÃ sửa trong cùng commit: «Dừng ngay» chưa so mã đơn đang làm; chặn 400 ms tính theo lúc nhả chuột; toast che chữ câu hỏi dài;
    câu «CHƯA LƯU» xếp hàng rồi bật ra khi đã hết đúng; lỗi tiêu điểm có thể treo lời hứa; bấm đúp ra hai hộp.
  - **Cài lên máy phụ 01:54–02:05** (kênh không gõ phím, CLAUDE.md §5): dừng vòng theo dõi → web không có đơn dở (đơn mới nhất #30,
    `job_id` rỗng) → `farm stop` 01:54:40 → đóng app êm → mã băm bộ cài khớp (`9f18a251…` / `0b554e3e…`) → chạy thử ra ĐÚNG 18 tệp của
    `git diff --name-only 5397af8 bb09d31 -- app/` (14 tệp `app/web`, 4 tệp test) → cài 01:55, sao lưu
    `backup-v2026.12.19.1-85-g5397af8-20261225-015527` → bộ vá dữ liệu 0 chỗ sửa; `store_anchors` / `store_problems` / `money_problems` như
    cũ → mở app → kiểm hộp mới (dòng dưới) → `farm start` **02:04:44**, 02:05:55 «Chờ đơn», web thấy máy xin đơn cách 3 giây. Máy 04 nghỉ
    ~10 phút (không phải ~5) vì tôi mở lại app thêm MỘT lần để soi điểm «số đếm nhóm = 0» bên dưới. Lùi = đóng app, chép ngược thư mục sao
    lưu trên, xoá tệp ghi trong `<backup>\_tep_moi.txt` (`app/tests/test_ui_confirm.py`), mở lại app — chỉ code, đợt này không vá dữ liệu.
  - **Đã thấy trên app thật bên máy phụ (UI Automation, trước khi bật máy 04):** bấm «Khởi động lại» → cây giao diện có «Xác nhận», câu
    «Khởi động lại app? …», nút «Huỷ», «Đồng ý»; «Invoke» lên «Huỷ» → hộp đóng, app vẫn đúng tiến trình đó, còn trả lời. Hộp để mở 55 giây,
    `farm status` không có dòng cảnh báo — nhưng lúc đó KHÔNG máy nào chạy nên gần như không có lệnh đẩy: đây chỉ chứng minh «bản cài có hộp
    mới + «Huỷ» ăn»; «hết báo nhầm» là theo số đo cửa sổ thật ở trên.
  - **ĐỢT «KHÔNG PHẢN HỒI» 39 GIÂY LÚC 02:03:43 — CHƯA RÕ NGUYÊN NHÂN (đợt đứng đầu tiên trên các bản mới; KHÔNG có hộp nào đang mở):**
    nhật ký app: «02:04:13 … giao diện app không phản hồi từ 02:03:43», «02:04:23 … đã phản hồi trở lại … (39 giây)». Mốc thô: app mở
    02:01:36; máy 04 CHƯA chạy (bật 02:04:44); một script PowerShell của tôi đọc cả cây UI Automation của cửa sổ app 4 lượt — xong lúc +20
    giây (< 1 giây), +80 giây (lượt này mất ~40 giây: 02:02:16 → 02:02:56), +110 giây (< 1 giây), +167 giây (mất ~27 giây: 02:03:56 →
    02:04:23). Lệnh đẩy mất trả lời từ 02:03:43, tức TRƯỚC khi lượt đọc thứ tư bắt đầu ~13 giây và đúng quanh nhịp «tự đọc lại 60 giây» thứ
    hai (trang «Theo dõi» → `espScan()` quét lại 5 board); hết đứng đúng lúc lượt đọc thứ tư xong. Lần mở app đầu (01:55:55, cũng bản mới,
    đọc cây giao diện từ giây thứ 98) không ghi nhận đợt nào trong 150 giây đầu — nhưng đó KHÔNG phải số liệu sạch: không máy nào chạy, và
    nếu khởi động của phiên đó hỏng (điểm «số đếm nhóm = 0» bên dưới) thì cũng không có lệnh đẩy của lượt quét, bộ canh không có gì để đo.
    Phiên bản cũ 19:32 → 01:55 (6 giờ, máy 04 chạy, ~380 lượt tự quét, có đọc cây giao diện lúc 19:40) không có đợt nào. Sau 02:04:23: tới 02:14 không thêm đợt nào (máy 04 đang chạy, ~10 lượt tự quét); số luồng app
    43 → 48 (02:07) → 40 (02:14). Đơn không phụ thuộc cửa sổ (5397af8). **Tin Telegram báo đứng có thể đã được gửi lúc 02:04** (nếu tool đã
    cấu hình). **Thử lại trong phòng thử (cửa sổ pywebview thật trên laptop, API giả, ~185 giây, đọc cây giao diện 8 lượt từ giây thứ 5):
    KHÔNG tái hiện được** — 221/221 lệnh đẩy được trả lời, chậm nhất 7,9 ms (đối chứng không đọc cây: 11,6 ms), mỗi lượt đọc cây 54–85 ms;
    phòng thử không quét board / iPhone thật nên kết quả này không buộc tội cũng không gỡ tội cho việc đọc cây. **Cho tới khi rõ nguyên
    nhân: KHÔNG chạy vòng đọc cả cây UI Automation lên app thật lúc app mới mở / lúc máy đang nhận đơn.** Cách phân định: lần mở app sau
    đừng đọc cây trong vài phút đầu, chỉ xem `farm status` có dòng «Giao diện app» không (có → việc đọc cây không phải nguyên nhân duy nhất).
  - **UI Automation «Invoke» lên nút của hộp mới (thử ở cửa sổ pywebview thật trên laptop):** ăn ngay lần đầu ở cả «Đồng ý» (lời hứa
    `true`) và «Huỷ» (`false`) — WebView2 sinh đủ chuỗi `pointerdown` → `mousedown` → `pointerup` → `mouseup` → `click` (đều `isTrusted`)
    nên phép chặn bấm sớm coi như bấm thật; không có lỗi trợ năng. Hai nút có `AutomationId` `confirm-ok` / `confirm-cancel` (tìm theo mã
    này chắc hơn theo chữ). «Invoke» có vẻ kéo cửa sổ app lên trước.
  - **Số đếm «Nhóm & Kịch bản» = 0 suốt ≥ 3 phút ở lần mở app đầu (01:55:55); vào trang thì nhóm hiện đủ và số thành 1; lần mở thứ hai số
    đúng từ giây 20.** Không phải do `bb09d31`: đoạn khởi động (`main.js` `init`) không đổi, trang thử bản cũ / bản mới cho cùng số đếm.
    **Nguyên nhân CHƯA rõ — hai giả thuyết, chưa cái nào được xác minh trên máy thật:** (A) `__tryInit` chạy `init()` ngay khi có
    `window.pywebview.api`, mà pywebview tạo `api: {}` RỖNG trước rồi mới nạp các hàm (`_createApi` trong `finish.js`, đã đọc mã pywebview
    6.2.1) → `API().groups_list` chưa có → `init()` ném lỗi ở dòng đó → phiên ấy không gắn `hashchange`, không chạy `espScan()` /
    `renderSteps()` lúc đầu; «Máy & board 5» của phiên đó vẫn giải thích được vì danh sách máy còn được nạp qua lệnh đẩy `__devBoard` /
    `__scanDone` của lượt quét phía Python. (B) lời gọi `groups_list` có đi nhưng câu trả lời không bao giờ về trang — cùng họ với các đợt
    «giao diện không phản hồi». **Cách phân định khi gặp lại (đừng mở lại app chỉ để thử):** trong phiên bị 0, nút Back có đổi trang nhóm
    không và trang «Quản lý ESP32» có tự quét lúc mở app không — không = (A), có = (B). Gặp lại thì đóng app mở lại là hết. CHƯA sửa.
  - **CÒN MỞ — việc đầu của đợt sửa sau (chưa cái nào chặn việc chạy đơn):**
    (1) **Các cờ «đang chạy» mới nhả trong `finally`** (`STOP_ALL_ASKING`, cờ «Danh mục», `ESP_WORK`, `BUSY_KEYS`): một lệnh Python KHÔNG
    BAO GIỜ trả lời (đúng ca giao diện / backend đứng) thì nút đó chết tới khi mở lại app — riêng «Dừng tất cả» thì im lặng. Bản cũ cho lần
    bấm sau gọi lệnh mới. Lúc đó dùng `farm stop <máy>` (dòng lệnh) hoặc nút dừng của từng máy; mở lại app là hết.
    (2) **Hai chỗ liên quan bước MUA, có sẵn từ trước, CHỜ CHỦ DỰ ÁN QUYẾT (chưa sửa):** nút «Chạy thử bước này» của TỪNG bước trong giai
    đoạn «Mua» chạy thẳng không hỏi (chỉ nút «Thử» cả giai đoạn mới hỏi «BẤM MUA THẬT») — đã đọc mã: `steps.js`, nút `data-op=test` của
    từng bước gọi `runApiSteps([bước])` → `test_api_steps` không qua `confirmBox`; backend (`gui._Using`) vẫn từ chối khi máy đang chạy /
    đang giữ chờ kiểm tra / đang dừng xử lý tay / đang bị AI hay dòng lệnh điều khiển, tức chỉ chạy được trên máy RẢNH; `holdResume` («Tiếp tục từ bước…», máy sẽ tự mua)
    dùng hộp `askForm` và không kiểm lại đơn treo sau khi người dùng xác nhận.
    (3) «Dừng tất cả» dừng mọi máy đang chạy LÚC ĐỒNG Ý, không so lại danh sách đã liệt kê (dừng êm: làm nốt đơn). Trạng thái máy trên giao
    diện chậm tối đa ~2,5 giây (máy đổi đơn ngay trước lúc bấm «Đồng ý» thì giao diện chưa biết — bịt hẳn phải gửi mã đơn kèm lệnh dừng,
    tức sửa Python). Có thể bị từ chối thừa một lần («bấm lại») khi đơn vừa xong / vừa vào đúng lúc đồng ý.
    (4) Hộp THÔNG BÁO để mở thì nút Back không đi đâu và toast tới trong lúc đó hết hạn dưới lớp phủ (cố ý). Địa chỉ gốc rỗng + hộp mở +
    địa chỉ đổi sang `#flows` thì địa chỉ không về rỗng (trang vẫn đứng yên).
  - **Chưa kiểm được:** bộ gõ tiếng Việt lúc hộp mở; trình đọc màn hình; tỉ lệ màn hình 125–150% (câu dài phải cuộn — đã thử cuộn ở Chrome
    không giao diện, chưa thử cửa sổ thật); lệnh backend thật sau câu hỏi (chỉ chạy với API giả); gửi Telegram thật; macOS.
  - **Kênh điều khiển máy phụ qua bộ nhớ tạm: mở lại 23:30 (24/12), ĐÃ ĐÓNG 02:18 (25/12).** Mở lại được vì lúc đó Remio đang ở trước trên
    laptop và chủ máy không gõ phím ~8 phút: bấm biểu tượng Terminal ở thanh tác vụ máy phụ → chọn cửa sổ «Windows PowerShell» (cửa sổ còn
    lại là console của app — không dán vào đó) → dán vòng nhận với mã phiên mới. Đóng: vòng nhận thoát — gọi thử 14 giây không trả lời, rồi
    lệnh `stop` có nạp lại suốt 30 giây cũng hết giờ. Máy phụ: xoá 3 tệp phụ trong `%TEMP%` (bộ cài, bộ vá, tệp soát), không còn tệp bước;
    gỡ 25 mục `IPF…:` khỏi lịch sử Win+V (lần gỡ thứ hai của tiến trình ẩn KHÔNG quan sát được; vài chuỗi yêu cầu vô hại của lần gọi thử
    cuối còn lại, mã phiên đã chết). Laptop: gỡ hết (25 + 7 mục, còn 0). Còn để lại bên máy phụ: `%TEMP%\ipf_pyspy\` và cửa sổ PowerShell
    đang ở TRƯỚC cửa sổ app. Script mới ở scratchpad `real2lang\`: `w_inst1..3` (cài), `x_uia3` / `x_uia4` (mở hộp «Khởi động lại» / bấm
    «Huỷ»), `x_uia5` (mở trang nhóm), `x_status2` (trạng thái + số luồng), `x_nav0` (mở lại app + đọc thanh bên — ĐỪNG dùng lại khi chưa rõ
    đợt đứng 02:03). Điều kiện dán lại vòng nhận như mục «19:50».
  - **Theo dõi:** `real2lang\watch04.sh` bật lại 02:07. **Kênh đã đóng = chỉ XEM được máy 04 qua web, KHÔNG sửa được từ xa** (báo «máy 04
    ngừng xin đơn» thì báo chủ dự án, không dán lệnh mù). Lúc đóng kênh (02:18): «Chờ đơn», app 41 luồng, còn trả lời, không thêm đợt đứng
    nào sau 02:04:23. **Vẫn CHƯA có đơn MUA thật nào chạy trên các bản từ `07a709e` tới nay** — đọc kỹ nhật ký đơn mua đầu tiên.
  - **Chờ chủ dự án (mới):** (a) có cho tìm nguyên nhân rồi sửa lỗi khởi động «số đếm nhóm = 0» không (chưa rõ nguyên nhân — hai giả thuyết ở
    trên; sửa xong cần một lần cài); (b) có sửa các cờ «đang chạy» kẹt khi backend không trả lời không (gộp cùng (a)); (c) nút «Chạy thử bước này» trong giai đoạn «Mua» có cần hỏi trước
    không, và `holdResume` có cần kiểm lại đơn treo sau khi xác nhận không (đường tiền — không tự sửa). Các mục chờ cũ ở mục «19:50» vẫn
    nguyên, trừ điểm (5) «hộp xác nhận» nay đã xong.

- **2026-12-24 ~19:50 — BẢN SỬA «GIAO DIỆN ĐỨNG KHÔNG CÒN LÀM TREO LUỒNG NHẬN ĐƠN» `5397af8` ĐÃ CÀI (đọc sau mục «2026-12-25 02:30» ở trên —
  bản đang chạy nay là `bb09d31`, điểm (W1) ĐÃ SỬA, kênh điều khiển đã mở lại rồi đóng lại đêm 24→25):**
  - **Bản sửa = commit `5397af8`** (`app/gui.py` lớp `UiPusher`; `app/control.py` thêm dòng cảnh báo ở `farm status`; `app/tests/test_ui_push.py`
    mới; `app/tests/test_webdev.py` +3 dòng chờ): `_push` chỉ xếp hàng rồi về ngay, MỘT luồng nền gọi `evaluate_js` lần lượt đúng thứ tự. Hàng
    tối đa 1000, đầy thì bỏ lệnh CŨ NHẤT (có đếm). Lệnh kẹt quá 15 giây → luồng thay thế gửi câu dò `0` trước, có trả lời mới gửi tiếp (các lần
    thay giãn dần tới 5 phút). 30 giây không lệnh nào được trả lời = MỘT ĐỢT ĐỨNG: một dòng nhật ký «Giao diện app», Telegram một lần / đợt
    (đi dưới nhãn «Bước lỗi / kịch bản dừng» — tắt loại đó là tắt luôn báo đứng), dòng «CẢNH BÁO: giao diện app KHÔNG PHẢN HỒI…» nằm NGAY DƯỚI
    dòng máy ở `farm status`; sống lại thì ghi một dòng. Đóng cửa sổ thì ngừng đẩy. `runner.py` không đổi.
  - **Kiểm độc lập: ĐẠT CÓ GHI CHÚ, không CRITICAL.** Đơn 2 gói trên web nạp giả với cửa sổ bị chặn từ đầu / lúc vừa nhận đơn / đúng lúc mua:
    kết quả TRÙNG ca khoẻ (trạng thái, số lần mua, sổ đơn, nhật ký) — bản cũ treo sau 1 lần mua. 100.000 lần đẩy từ 20 luồng: chậm nhất 9,5 ms.
    Cửa sổ pywebview thật: 8 luồng × 300 lệnh đúng thứ tự; cửa sổ đang kẹt vẫn đóng được ~1 giây. 12 lượt chập chờn 4.424 lệnh / 329 lần thay
    luồng: 0 mất, 0 trùng, 0 sai thứ tự. 24 bộ test 0 phép kiểm hỏng (`test_ui_push` 35, `test_webdev` 106, `test_mcp` 230, `test_api_mode`
    1290 / `--old-shop` 974). 40 bản phá: 27 bị bắt, 13 lọt (mã hiện tại đúng ở cả 13 điểm) — **đã bổ sung phép kiểm ở commit `5e805e1`** (`test_ui_push` 35 → 52: bắt 12
    bản; bản thứ 13 «không xoá mốc chờ khi rảnh» tương đương mã đúng). Chỉ sửa tệp test, KHÔNG cần cài lại máy phụ.
  - **Cài lên máy phụ 19:31–19:36** (qua kênh không gõ phím, theo CLAUDE.md §5): `farm stop` lúc «Chờ đơn» → kiểm web KHÔNG có đơn chen vào
    (đơn mới nhất vẫn #30, `farm_devices.job_id` rỗng) → đóng app êm → mã băm bộ cài khớp (`9f18a251…` / `0b554e3e…`) → chạy thử ra đúng 7 tệp
    `app/` (`control.py`, `gui.py`, `jobflow.py`, 4 tệp test) → cài, sao lưu `backup-v2026.12.19.1-79-g18ede05-20261224-193226` → bộ vá dữ liệu
    0 chỗ sửa; code mới soát kịch bản đang cài: `store_anchors` = [«You're all set|Bạn Đã Hoàn Tất»], `store_problems` = [], `money_problems`
    = [] (luật mới của `97af778` «`shot: store` ngoài chặng mua thì không nhận đơn» KHÔNG vướng) → mở app → `farm start` 19:34:33 →
    **19:36 dòng đầu `farm status` = «Chờ đơn»**, web thấy máy xin đơn cách 1 giây; không có dòng «KHÔNG PHẢN HỒI». Bản này gồm cả `97af778`
    («bịt hẳn» B + C + D) và `993d048` (`--dwell` báo lỗi khi board không có lệnh gửi liền mạch). Lùi = chép ngược thư mục sao lưu trên (chỉ
    code, đợt này không vá dữ liệu).
  - **Đã thấy trên máy thật là giao diện NHẬN ĐƯỢC lệnh đẩy của bản mới** (máy phụ: Python 3.12.16, pywebview 6.2.1 — người kiểm chỉ thử Python
    3.10): trang «Quản lý ESP32» hiện «Tìm thấy 5 board trên USB.» và 4 thẻ board có đủ tên / Bluetooth / RAM / giờ chạy — các thứ đó CHỈ tới
    trang qua lệnh đẩy `__espUpdate` (lệnh gọi `esp_scan` chỉ trả về danh sách cổng «đang dò»). App mở 19:32:49, lúc 19:46 có 43 luồng (mốc để
    so khi nghi dồn luồng).
  - **Cách đọc / bấm giao diện app bên máy phụ KHÔNG cần chuột, phím hay cửa sổ Remio ở trước:** UI Automation trong PowerShell máy phụ
    (`AutomationElement.FromHandle(<cửa sổ app>)`, tìm theo tên, `InvokePattern.Invoke()` trên mục menu / nút; đọc `Name` của mọi phần tử) —
    WebView2 lộ đủ cây giao diện (scratchpad `real2lang\x_uia1.ps1`, `x_uia2.ps1`). Dùng vì lúc 19:40 laptop có cửa sổ CrystalDiskInfo (chạy
    quyền quản trị) nằm trước → Windows không cho đưa Remio lên → `orca … click` từ chối, không gửi cú bấm nào (`fg.ps1` in `fg=False`).
  - **CÒN MỞ của bản sửa (chưa cái nào chặn việc chạy đơn):**
    (W1) **báo nhầm «không phản hồi»**: người vận hành để MỞ một hộp xác nhận của app (`confirm()` của trình duyệt — `core.js` `confirmBox`,
    ~27 chỗ gọi; `ai.js`; `alert()` ở `devices.js`) quá 30 giây trong lúc máy có nhật ký → nhật ký / Telegram / `farm status` báo đứng dù app
    khoẻ; bấm hộp xong thì tự hết. Đơn không bị ảnh hưởng (bản CŨ thì cùng tình huống này CHẶN LUÔN luồng nhận đơn). Sửa tận gốc = thay hộp
    `confirm()` bằng hộp HTML của app — **ĐÃ XONG ở `bb09d31`** (hộp `#confirm-modal` riêng, không dùng `askForm`; xem mục «2026-12-25 02:30»).
    (W2) khi đứng thật, pywebview vẫn dồn ~20 luồng `js_bridge_call` mỗi phút (trang vẫn gọi API mà không nhận được trả lời) — có sẵn từ
    trước; đứng nhiều giờ có thể cạn tài nguyên → **thấy cảnh báo đứng thì xử lý trong vài giờ**: máy hết đơn dở → đóng app → mở lại →
    `farm start`. Hướng sửa sau: trang ngừng hỏi định kỳ khi các lời gọi trước chưa có trả lời.
    (W3) ~~13 bản phá lọt bộ test~~ ĐÃ XONG ở `5e805e1` (hết đứng báo sớm, nhịp thay luồng không trả về 15 giây / vượt trần 5 phút, tin
    Telegram của đợt đứng sau bị bỏ vì trùng, luồng canh chết khi hàm báo ném lỗi, hết luồng thì mất báo, số lệnh đã bỏ ở đợt sau… nay đều
    có phép kiểm).
    Ghi chú khác: không báo khi chỉ lệnh thật mất trả lời còn câu dò vẫn sống (khó xảy ra; hướng sửa: đếm số lần thay luồng liên tiếp);
    `farm status --json` / dữ liệu có cấu trúc của MCP KHÔNG có trường `note` (phần chữ thì có); trang chưa sẵn sàng quá 20 giây thì lệnh
    đầu mất mà không được đếm; đóng app lúc đang đứng ghi một dòng «đã phản hồi trở lại» sai; sau khi đứng lâu có thể mất tới 5 phút mới
    biết giao diện sống lại. **Chưa kiểm được:** vì sao WebView2 ngừng trả lời hôm nay (không tái hiện được đúng ca «trang còn chạy mà mất
    trả lời»), đứng nhiều giờ thật, máy ngủ rồi thức, gửi Telegram thật.
  - **Kết quả giả lập «cú bấm OK bị nuốt» trên đúng cấu hình đang cài** (việc treo từ mục «16:50»): hộp «You're all set» → «OK» chịu được
    tới 6 cú bấm bị nuốt mà lần mua vẫn ra `ok` (`repeat: 7` = 7 cú; mỗi lần bấm lại cách 35–40 giây) → KHÔNG cần sửa. «Require password
    for…» → «Always Require» và «Confirmation» → «Buy» chỉ được 2 cú: hụt cả hai → `uncertain` → đối soát + dừng máy; riêng «Always Require»
    hụt đôi thì không có dấu đỏ dù tiền có thể đã trừ. Bấm lại «Buy» có rủi ro mua đôi nếu hộp còn nấn ná 20–30 giây sau cú bấm đã ăn →
    KHÔNG tăng số lần bấm «Buy» khi chưa đo. «Sign In» vẫn là MỘT cú bấm không kiểm lại (lịch sử thật 7/7) — theo dõi đơn thật.
  - **Kênh điều khiển máy phụ qua bộ nhớ tạm ĐÃ ĐÓNG lúc 19:47:** vòng nhận lệnh đã thoát — kiểm hai lần: gọi thử 14 giây không trả lời, rồi
    19:56 gửi lệnh `stop` có nạp lại suốt 30 giây cũng không ai trả lời. Lịch sử Win+V: máy phụ đã gỡ 25 mục có dấu `IPF…:` (lần gỡ thứ hai
    của tiến trình ẩn bên đó KHÔNG quan sát được); laptop đã gỡ hết (25 + 7 mục, còn 0). **Trong lịch sử Win+V của máy phụ còn vài chuỗi yêu
    cầu vô hại** (`IPFQ2:<mã phiên đã chết>:…:stop::`, `IPFN:…` của lần gọi thử cuối) — không gỡ được nữa vì kênh đã đóng; không chứa bí mật,
    mã phiên không còn ai nghe. Bên máy phụ đã ghi đè + xoá 35 tệp bước trong `%TEMP%` và 6 tệp phụ (`ipf_update.py`, `ipf_patch_data.py`,
    `ipf_chk.py`, `ipf_dump.txt`…). **Còn để lại bên máy phụ:** `%TEMP%\ipf_pyspy\` (py-spy — chụp ngăn xếp các luồng khi app đứng:
    `py-spy dump --pid <pid app>`) và cửa sổ PowerShell đã dùng (chưa nhìn lại sau khi vòng nhận thoát). Cần kênh lại (buổi thử OTP, đợt cài
    sau) thì dán lại vòng nhận `real2lang\rcv_loop2.txt` với mã phiên MỚI theo cách cũ (`rpaste.sh`) — **chỉ khi `fg.ps1` in `fg=True` VÀ ảnh
    chụp cho thấy PowerShell đang ở trước bên máy phụ** (lúc 19:40 cửa sổ app đang ở trước bên đó → dán mù là dán vào app).
  - **Theo dõi:** `real2lang\watch04.sh` (hỏi web 2 phút một lần) đã bật lại 19:46. **Đóng kênh = tối nay CHỈ XEM được máy 04, KHÔNG sửa
    được từ xa**: vòng theo dõi báo «máy 04 ngừng xin đơn» thì báo chủ dự án (không dán lệnh mù); muốn tự gỡ phải có Remio ở trước (Windows
    đang không cho vì cửa sổ quyền quản trị nằm trước trên laptop). **CHƯA có đơn mua thật nào chạy trên các bản từ `07a709e` tới nay** — đơn
    mua thật đầu tiên sẽ thử cùng lúc bước bảng mua, bấm lại «OK» và «bịt hẳn»; đọc kỹ nhật ký đơn đó. Báo đứng qua Telegram chưa từng được
    gửi thật (mới kiểm nhánh «chưa cấu hình»).
  - **Đã commit thêm trong ngày (đều nằm trong bản đang cài, trừ tài liệu):** `993d048` (`--dwell`: báo lỗi khi board không có lệnh `burst`;
    cách đọc số đo — kiểm phần chênh: đạt, `test_mcp` 230), `9ce9d6d` (`SETUP.md`: gỡ địa chỉ Apple ID của tài khoản Apple Developer + mã
    team Apple, thay bằng chỗ giữ chỗ — giá trị cũ VẪN còn trong lịch sử git; chủ dự án đã chốt «để nguyên» lịch sử).
  - **Chờ chủ dự án:** (1) nói «gửi mã» để thử gõ mã OTP ĐÚNG bằng tài khoản thử (phải dừng máy 04 ~15 phút, tốn 1 lượt Data Transfer / tháng
    của tài khoản đó; phải dựng lại kênh); (2) bấm «Huỷ & hoàn tiền» đơn thử `NG261224904BF`; (3) chỉnh ví máy 04 trên web (đơn 84, ít nhất
    −$0.89); (4) token bot Telegram ở `/admin/telegram`; (5) ~~có muốn thay hộp `confirm()` bằng hộp của app (W1) không~~ ĐÃ XONG (`bb09d31`); (6) nếu lần đăng nhập
    Apple bị từ chối 12:31 không phải của chủ dự án thì đổi mật khẩu Apple ID.

- **2026-12-24 ~16:50 — ĐÍNH CHÍNH MỤC «16:25» + SỰ CỐ: GIAO DIỆN APP ĐỨNG LÀM LUỒNG NHẬN ĐƠN TREO 15 PHÚT (đọc sau mục «19:50» ở trên —
  bản sửa đã commit `5397af8` và đã cài; kênh bộ nhớ tạm đã đóng):**
  - **Đính chính 1 — máy 04 KHÔNG nhận đơn từ 15:53 tới 16:37.** Lệnh `farm start` lúc 16:22:57 ghi được «Bắt đầu nhận đơn…» rồi luồng nhận
    đơn ĐỨNG IM ở trạng thái «chuẩn bị» (không xin đơn, app 0% CPU, không lỗi nào). Mục «16:25» ghi «bật lại 16:22:57» là viết khi CHƯA đọc lại
    dòng trạng thái. Phát hiện lúc 16:30 (advisor nhắc), gỡ lúc 16:35 bằng cách đóng app êm (`CloseMainWindow` — đóng được) rồi mở lại +
    `farm start`; **16:38 đọc được «Chờ đơn», web thấy máy xin đơn đều** (`farm_devices.claim_seen_at` cách 2 giây).
  - **Nguyên nhân (dấu vết các luồng lấy bằng py-spy lúc đang treo — scratchpad `dwm\hang_dump.txt`, 428 luồng):** luồng nhận đơn kẹt ở
    `Runner._log` → `on_log` → `gui._push` → `WINDOW.evaluate_js` → `Semaphore.acquire` (pywebview / WebView2). 393 luồng trả kết quả lệnh gọi
    từ giao diện và 21 luồng quét board kẹt cùng chỗ; luồng chính rảnh. Tức WebView2 ngừng hoàn tất lệnh chạy JS từ ~16:21 (giao diện đứng
    hình ở dòng «bước 8/9» của lượt thử cuối; đúng lúc đó cửa sổ «McAfee Security Scan Plus» bật lên bên máy phụ — lý do phía WebView2 CHƯA
    rõ), và `_push` là lệnh CHẶN nên **giao diện đứng = máy ngừng nhận đơn, có thể đứng giữa một đơn**. Lỗi có sẵn từ trước, không do các bản
    hôm nay. **Đang sửa** (agent apply, chưa commit): `_push` không bao giờ chặn luồng làm việc (hàng đợi có giới hạn + một luồng đẩy riêng),
    rà mọi đường từ luồng nền vào cửa sổ, có dấu hiệu «giao diện không phản hồi» thấy được ngoài giao diện. Xong → kiểm độc lập → commit → cài.
  - **Theo dõi máy 04 không qua máy phụ:** `real2lang\watch04.sh` (scratchpad) hỏi web mỗi 2 phút bằng SQL chỉ-đọc — máy «rảnh» mà quá 240
    giây không xin đơn thì báo; có job mới kết thúc thì in kết quả. Dùng `farm_devices` (`state`, `job_id`, `claim_seen_at`, `last_seen_at`).
    **Sau mỗi lần `farm start` phải đọc lại dòng đầu của `farm status` tới khi thấy «Chờ đơn»** — nhật ký «Bắt đầu nhận đơn» chưa đủ.
  - **Đính chính 2 — đề xuất «bấm lại Sign In» ở mục «16:25» nhắm SAI chỗ, đã rút.** Lịch sử thật (`history\may-iPhoneFarm-04.jsonl`, 8 đơn
    tới bước mua từ 12-21): «Sign In» ăn 7/7 (nó là cú bấm THỨ HAI trong hộp mật khẩu, sau «Password»). Hai đơn đối soát vì cú bấm hụt đều ở
    hộp VỪA HIỆN: «Require password for…» → «Always Require» (12-21: «đã bấm 2 lần mà vẫn còn thấy») và «You're all set» → «OK» (đơn 84,
    12-23: «đã bấm «OK» 2 lần mà vẫn còn thấy… (hộp thoại không đóng)» sau 45,8 giây). Cú «OK» đầu ăn 5/7 đơn — khớp ~80% đo được; khác buổi
    đo ở chỗ lần bấm lại NGAY cũng hụt. Kịch bản đã có `repeat: 7` / `repeat_gap: 20` cho «You're all set» từ sau đơn 84 nhưng CHƯA đơn thật
    nào đi qua. Đang nhờ agent kiểm giả lập trên đúng cấu hình đang cài: nuốt k cú «OK» đầu thì lần mua ra `ok` hay `uncertain` (đối soát =
    dừng máy, theo quyết định «luôn dừng»). Có kết quả mới đề xuất sửa gì.
  - **Đã commit thêm `97af778`** («bịt hẳn» B + C + D: «vừa gõ xong mật khẩu» xét bước thật sự gửi lệnh; `shot: store` ngoài chặng mua bị từ
    chối; test canh). Kiểm độc lập bản cuối: đạt, không CRITICAL, 24 bộ test 0 hỏng. Ba cảnh báo còn mở: (1) 90 ca giả lập đã trả tiền, hộp
    Apple có trên ảnh chụp lúc chạy BƯỚC MUA rồi tự đóng trước khi đọc kết quả → không dấu đỏ (hướng sửa: đưa chữ hộp Apple vào
    `nav.purchase_stops` để `sheet_tap` xếp ảnh); (2) hộp Apple cũ lộ ra TRƯỚC mốc tiền → web nhận ảnh `store` trước → từ chối treo, đơn vào đối
    soát; (3) lệnh bị board TỪ CHỐI vẫn được tính «đã gửi» ở dấu «vừa gõ xong» (hướng sửa: dùng `acted` của `exec_step`). **`97af778` CHƯA
    cài** — máy phụ vẫn chạy `18ede05`; gom cài cùng bản sửa giao diện + phần nối tiếp `--dwell` (đang chờ kiểm phần chênh) lúc máy không có đơn dở.
  - **Vòng nhận lệnh qua bộ nhớ tạm vẫn đang chạy trong PowerShell máy phụ** (nhận cả đoạn PowerShell tuỳ ý, có mã phiên): dừng nó
    (`rs2.sh stop`) và gỡ các mục của nó khỏi lịch sử Win+V hai máy sau đợt cài cuối + buổi thử OTP; nói cho chủ dự án biết nó tồn tại.

- **2026-12-24 ~16:25 — (CÓ HAI CHỖ SAI, xem mục «16:50» ở trên: máy 04 thật ra CHƯA nhận đơn lúc viết mục này; đề xuất «Sign In» đã rút)
  bản `v2026.12.19.1-79-g18ede05` («bịt hẳn» + bản sửa (A) + `--dwell`) đã cài; ĐO CÚ BẤM XONG: ĐỘ TRỄ KHÔNG GIÚP, hộp hệ thống iOS hụt ~1/5
  cú bấm đầu, không nhận phím:**
  - **Bản sửa (A) = commit `18ede05`** (`app/jobflow.py`, `app/tests/test_api_mode.py`): hộp «You're all set» thấy lúc đọc kết quả cũng được xếp
    ảnh `store` (`_store_look` dùng chung cho `_read_result` và lần nhìn cuối). Kiểm độc lập mốc A: đạt, không CRITICAL — 9.000 ca + 9.000 đơn
    giả lập trùng bản trước về kết luận / lời / lệnh / số lần chụp; `test_api_mode` 1274 / `--old-shop` 958. Đổi hành vi đã biết: hộp Apple CŨ
    lộ ra lúc đọc kết quả nay cũng thành ảnh `store` (chưa trả tiền mà có ảnh: 281 → 327 ca giả lập — hướng an toàn); hộp cũ lộ ra TRƯỚC mốc
    tiền thì web nhận ảnh trước → đơn vào đối soát thay vì treo (không kẹt, không tự hoàn sai). Còn 90 ca giả lập «đã trả tiền, hộp có trên
    ảnh chụp lúc chạy BƯỚC MUA rồi tự đóng trước khi đọc kết quả → không dấu đỏ» (bản trước cũng 90). Commit bằng cách xếp thẳng bản lưu mốc A
    vào chỉ mục git (cây làm việc vẫn giữ bản cuối B + C + D đang kiểm).
  - **Cài lên máy phụ 15:41** (qua kênh không gõ phím): sao lưu `backup-v2026.12.19.1-77-gb6a44cb-20261224-154148`, 2 tệp, bộ vá dữ liệu 0 chỗ
    sửa, code mới soát kịch bản đang cài không lỗi. **`farm start` máy 04 lúc 15:44.**
  - **Đơn thử `NG261224BAA27`** (tài khoản web thử, tài khoản game giả, 40.000đ): máy nhận 15:45:49 → «Trang KONAMI không phải tiếng Anh —
    chạy theo cấu trúc» → 15:49:05 «form mật khẩu hiện lại kèm hộp báo lỗi (nền hồng) → sai email / mật khẩu» → đơn «tạm dừng chờ khách», máy
    về «Chờ đơn» (3 phút 16 giây). Đã huỷ bằng vai khách thử 15:51 — **40.000đ đã hoàn về ví thử, không còn gì treo**. (Đơn thử cũ
    `NG261224904BF` vẫn chờ quản trị «Huỷ & hoàn tiền».)
  - **Kết quả đo cú bấm (14:43–15:40, 59 lượt hợp lệ, hộp hệ thống «"eFootball" Wants to Use "konami.net" to Sign In», bấm «Cancel» MỘT lần
    theo toạ độ):** `--dwell` 0,5 → 16/20 ăn; 1,0 → 16/20; 1,5 → 15/19. **Độ trễ không ảnh hưởng; ~20% cú bấm đầu vào hộp hệ thống không ăn.**
    Cùng các lượt đó cú bấm (một lần, không bấm lại) vào NÚT CỦA GAME «Transfer data linked to KONAMI ID account» ăn 59/59 → lỗi riêng ở hộp
    hệ thống. 12 lần hụt: bấm lại một lần là ăn 11, hai lần 1. Chuỗi ăn / hụt không theo quy luật thời gian. → **Giữ `CLICK_DWELL` = 0,5.**
  - **Thử phím cứng trên cùng hộp đó (15:56–16:22):** Esc 0/10, Enter 0/5 — hộp kiểu này (do hệ thống dựng, không phải của app) KHÔNG nhận
    phím → không thay con trỏ bằng phím được. Hộp mật khẩu Apple lúc mua có ô nhập nên CÓ THỂ nhận Enter — chưa đo (phải mua thật).
  - **Hệ quả cho đơn thật:** bước «Continue» lúc đăng nhập là «nếu thấy… thì bấm» có kiểm + bấm lại → không sao. Bước `tap_text «Sign In»`
    ở hộp mật khẩu Apple (chặng mua) bấm MỘT lần, không kiểm lại — hụt thì 40 giây sau thành «không chắc» → đối soát + dừng máy. Đề xuất (CHƯA
    làm, đụng chặng mua nên phải hỏi chủ dự án): bấm lại «Sign In» có kiểm, tối đa 1 lần, chỉ khi hộp mật khẩu còn NGUYÊN trên màn sau N giây
    (cùng kiểu chốt với bước bảng mua «Purchase»). Nên đọc nhật ký các đơn đối soát cũ để xem bao nhiêu đơn dừng ở đúng chỗ này trước khi làm.
  - **Máy 04 dừng nhận đơn 15:53–16:22** để thử phím; bật lại 16:22:57. Tệp đo ở scratchpad `dwm\` (`trials.log`, `keys.log`).
  - **Còn dở:** (1) bản cuối B + C + D của «bịt hẳn» — giả lập đã đạt (A → B và B → cuối 0 ca khác; chèn bước không bấm: chỉ `ok` →
    `uncertain`), đang chờ agent kiểm chạy hồi quy đủ bộ rồi commit; (2) việc nối tiếp nhỏ của `--dwell` (chưa commit, chờ kiểm phần chênh);
    (3) cả hai xong thì cài lúc máy không có đơn dở (`farm stop` → cài → `farm start`); (4) gõ mã OTP ĐÚNG bằng tài khoản thử — chờ chủ dự án
    gửi mã 6 số, phải `farm stop` máy 04 trong lúc thử.

- **2026-12-24 ~14:50 — MÁY PHỤ ĐANG CHẠY BẢN TẠM `b6a44cb` ĐỂ ĐO CÚ BẤM — CHƯA ĐƯỢC BẬT NHẬN ĐƠN; BẢN ĐĂNG NHẬP «2 NGÔN NGỮ» ĐÃ THỬ XONG
  TRÊN MÁY THẬT (đọc sau mục «16:25» ở trên — bản tạm đã được thay bằng `18ede05`, máy 04 đã bật):**
  - **⚠ Trước khi `farm start` máy 04 phải cài bản có bản sửa (A) của «bịt hẳn»** (mục «12:00»; đang kiểm độc lập, mốc A báo tạm «đạt, chưa
    thấy CRITICAL»). Bản đang cài `v2026.12.19.1-77-gb6a44cb` = `07a709e` («bịt hẳn» chưa có (A)) + núm `--dwell`; chủ dự án dặn «xong thì cài
    lên máy phụ luôn» và chọn đo cú bấm TRƯỚC khi bật nhận đơn, nên mình cài tạm để đo trong lúc chờ kiểm. Cài 14:33: sao lưu
    `backup-v2026.12.19.1-68-g344ac10-20261224-143330`, 6 tệp, bộ vá dữ liệu 0 chỗ sửa; code mới tự soát kịch bản đang cài: `store_anchors`
    = «You're all set|Bạn Đã Hoàn Tất», `store_problems` = [], `money_problems` = []. Lùi: chép ngược thư mục backup đó (không có vá dữ liệu).
  - **Núm `--dwell` = commit `b6a44cb`** (`app/control.py`, `app/tests/test_mcp.py`, `SETUP.md`): `farm run <máy> @tệp.json --dwell 1.0` /
    `run_steps {dwell}` — 0,2–3,0 giây, chỉ lần chạy tay đó, luôn trả lại trước khi nhả máy; kịch bản / đơn không bao giờ đi qua. Kiểm độc
    lập: đạt, không CRITICAL (22 bộ test đạt; chạy đua 400 lần đo × 32.983 lần khởi chạy kịch bản không lần nào thấy độ trễ còn đặt). **Đọc số
    đo cho đúng:** tổng thời gian con trỏ đứng yên trước lệnh bấm = `dwell` + ~0,25 giây + một lần chụp màn (+ lúc kiểm chữ ở `tap_text` /
    `tap_if`) → khi đo dùng bước `tap` theo toạ độ; `hold` / `swipe` / bước chỉ gửi phím không chịu `dwell`. Việc nối tiếp nhỏ đang làm (chưa
    commit): `nav.h` không có `burst` thì báo lỗi thay vì lặng lẽ bỏ qua; test `KeyboardInterrupt` / `SystemExit`; ghi chú trên vào mô tả.
  - **Thử bản đăng nhập trên máy thật (14:05–14:27, trang KONAMI đang ở TIẾNG NHẬT, tài khoản giả):** bước 11 (dòng «đăng nhập bằng KONAMI
    ID khác», nhận bằng ảnh mẫu) 4/4 lượt; bước 15 (nút đỏ sau khi gõ tài khoản) 4/4, mỗi lượt 9–10 giây, sang đúng trang mật khẩu; bước 19
    (nút đỏ sau khi gõ mật khẩu) 2/2, đúng MỘT lần gửi, không phải phím Enter thay — tài khoản giả ra trang báo sai tiếng Nhật. Nút trò chuyện
    của trang KONAMI KHÔNG hiện ở lượt nào (ca «nút hiện trước / giữa lúc con trỏ đi» vẫn chỉ có kết quả giả lập). **Trang hết phiên:** tờ đăng
    nhập để mở ~16 phút thì gửi mật khẩu ra «Your session has expired due to inactivity… [Top]» (tiếng Anh) — mở lại từ đầu là được.
  - **Màn OTP TIẾNG NHẬT đã chụp được bằng tài khoản thử của chủ dự án** (ảnh ở scratchpad `otp\otp_jp_1.jpg` — tiêu đề «二段階認証», 6 ô;
    `otp\otp_jp_2_wrong.jpg` — gõ mã sai `000000`: 6 ô viền đỏ + dòng đỏ «入力した確認コードが正しくありません。», công tắc «không hỏi lại trên
    máy này 180 ngày» đang BẬT sẵn; hai ảnh không có email / ID). Cho chính hàm của tool đọc hai ảnh thật: `jobflow.otp_boxes` ra đủ 6 ô ở cả
    hai, `boxes_red` = False / True đúng; ảnh form trống, trang mật khẩu, màn tiêu đề ra 0 ô → đường «nhận trang mã theo cấu trúc» của bản 2
    ngôn ngữ khớp trang thật. CHƯA thử: gõ mã ĐÚNG (chờ chủ dự án gửi mã 6 số), và cả đường OTP chạy trong một ĐƠN thật trên trang tiếng Nhật.
    Tài khoản thử: đã ghi đè + xoá `r1.json` / `r2.json` trên máy phụ, lịch sử bộ nhớ tạm hai máy không còn mục có dấu; không ghi ở đâu.
  - **eFootball hết bảo trì lúc ~13:59** (sớm hơn lịch 15:00). Trong hộp «konami.net», nút «Continue» có lượt phải bấm 2 lần mới ăn.
  - **Đang đo cú bấm (từ 14:43, ~45 phút):** mỗi lượt mở hộp «konami.net», bấm «Cancel» MỘT lần theo toạ độ (790,509) với `--dwell` 0,5 /
    1,0 / 1,5 xoay vòng, 2,5 giây sau nhìn lại hộp còn hay mất (sau Cancel game hiện «Cannot Transfer Data … [OK]» — lượt sau đóng nó trước).
    Đợt đầu 5/6 ăn. Kết quả từng lượt: scratchpad `dwm\trials.log`; tệp bước `dwm\dwt.json`, vòng đo `real2lang\dw_loop.sh`.
  - **Kênh điều khiển máy phụ KHÔNG gõ phím** (dùng khi người khác đang dùng máy phụ — hôm nay lệnh dán đã hai lần rơi vào cửa sổ app):
    một vòng nhận lệnh chạy trong PowerShell máy phụ (`real2lang\rcv_loop2.txt`, có mã phiên) đọc bộ nhớ tạm; laptop gửi bằng
    `real2lang\rs2.sh <op>` (`screen`, `home`, `run <tệp bước> [dwell]`, `put`, `x <lệnh PowerShell>`), `rx.sh <tệp .ps1>`. Remio đồng bộ bộ
    nhớ tạm theo sự kiện, có lúc sót → script tự «nạp lại». Đợt cài 14:33 làm hoàn toàn qua kênh này (không dán lệnh). Đóng cửa sổ PowerShell
    bên máy phụ là mất kênh (dán lại `rcv_loop2.txt`). Tên hàm PowerShell đừng đặt `R` (trùng bí danh `Invoke-History`).

- **2026-12-24 ~12:40 — CHỦ DỰ ÁN CHỐT 4 VIỆC; HỘP ID APPLE TRÊN MÁY 04 ĐÃ ĐÓNG; eFOOTBALL ĐANG BẢO TRÌ (đọc sau mục «14:50» ở trên):**
  - **Bốn quyết định (trả lời qua hộp chọn, 12:25):** (1) hộp «yêu cầu đăng nhập bằng ID Apple» → cho tool bấm «Không Cho Phép» (chỉ cho
    LẦN đó; hộp hiện lại thì không tự bấm, báo chủ dự án); (2) **sau đơn đối soát máy LUÔN DỪNG** như hiện nay — BỎ việc «máy tự chạy tiếp»
    (lý do ở mục «12:00»); nếu sau khi đo / sửa cú bấm vẫn hay đối soát thì làm nút «Chạy lại» từ xa (web / Telegram); (3) **buổi đo cú bấm
    làm NGAY KHI máy 04 dùng được, trước khi bật nhận đơn lại** — chấp nhận đơn thật đầu tiên chạy trên bản mới; (4) mã thiết bị còn trong
    lịch sử git và `app/fleet.py` → **để nguyên** (không chuyển private, không viết lại lịch sử; vẫn không thêm mã mới vào repo).
  - **Máy 04:** 12:31 bấm «Không Cho Phép» qua `farm tap` — ăn ngay lần đầu, hộp đóng (chụp trước / sau). Sau hộp là hộp của game «An
    unexpected problem has occurred while communicating with the eFootballM server» → «Retry» → **«Server Maintenance Underway»**: eFootball
    đang bảo trì máy chủ (lịch thường lệ thứ Năm, khoảng 09:00–15:00 giờ VN). Trong giờ bảo trì màn tiêu đề VẪN hiện, nhưng bấm «Transfer
    data linked to KONAMI ID account» thì báo bảo trì → không tới được hộp «konami.net»: chưa thử đăng nhập, chưa đo cú bấm được. Máy đã về
    màn chính. Vòng theo dõi mới `real2lang\poll4.sh` (scratchpad của phiên): 20 phút / lần mở game → menu → Data Transfer → chuyển dữ liệu
    KONAMI ID; thấy hộp «konami.net» = hết bảo trì (bấm Cancel, về màn chính, dừng vòng); thấy hộp ID Apple thì không chạm.
  - **Thứ tự việc khi hết bảo trì:** (a) thử bấm tay bản đăng nhập `344ac10` theo mục «04:30» (bước 15 hai ca, bước 19, trang mã tiếng Nhật
    bằng tài khoản thử của chủ dự án — mã sai; lần mã ĐÚNG chỉ khi chủ dự án gửi mã 6 số); (b) cài bản mới (phải gồm bản sửa (A) của mục
    «12:00» + núm `--dwell`) — chỉ khi cả hai đã kiểm độc lập và commit; (c) đo cú bấm trên hộp «konami.net» ~1 giờ (0,5 / 1,0 / 1,5 giây);
    (d) rồi mới `farm start` máy 04 + một đơn thử (đơn `NG261224904BF` đang chờ sẵn trên web sẽ được máy nhận).
  - **Đang làm song song:** agent apply sửa (A)–(D) của «bịt hẳn» (`app/jobflow.py`, `app/tests/test_api_mode.py`); agent apply khác làm núm
    `--dwell` (`app/control.py`, `app/tests/test_mcp.py`). Cả hai CHƯA commit; xong thì kiểm độc lập rồi mới commit.

- **2026-12-24 ~12:00 — «BỊT HẲN» ĐÃ COMMIT `07a709e` NHƯNG CHƯA ĐƯỢC CÀI (còn một điểm lùi về cảnh báo web, đang sửa); MÁY 04 VẪN HIỆN
  HỘP ID APPLE (đọc sau mục «12:40» ở trên — hộp ID Apple đã đóng, «chạy tiếp sau đối soát» đã chốt là KHÔNG làm):**
  - **Commit `07a709e`** (`app/jobflow.py`, `app/tests/test_api_mode.py`) + `e49611d` (`ops/remio/rpaste.sh`: nhấn Escape trước khi dán):
    kịch bản có trường hợp `shot: store` chỉ tính «đã nạp» khi thấy hộp «You're all set» của CHÍNH lần mua — thấy SAU một lệnh ra board kể
    từ bước trả tiền (mốc tiền; không khai mốc thì bước bảng mua) và không phải hộp có sẵn ngay trước «Sign In». Game báo thành công mà
    thiếu hộp đó → `review` (lời nói rõ); hộp Apple của lần mua TRƯỚC còn mở → không mua gói kế (`stale`, lời `STORE_LEFT`); lần nhìn cuối
    thấy hộp còn trên màn → ghi nhận + ảnh `store`; câu «Apple ĐÃ báo mua thành công» chỉ nói khi hộp đúng là của lần mua này (kể cả lúc
    người vận hành dừng máy). `validate` từ chối nhận đơn khi ảnh `store` neo vào chữ không phải màn mua thành công / có `{{biến}}` / trùng
    chữ «nạp thành công» của game trong luật pool (`store_problems`). Kịch bản KHÔNG khai `shot: store`: không đổi gì.
  - **Kiểm độc lập vòng 2: đạt, không CRITICAL.** 18.000 lượt mua giả lập cùng hạt giống so với bản trước: «đã nạp mà CHƯA trả tiền» 47 →
    21 (một gói; chỉ 1 ca thuộc kịch bản có `shot: store`) và 12 → 4 (đơn nhiều gói), không ca sai mới; kết luận âm mà đã trả tiền giữ
    nguyên tập cũ (17 / 13); 9.000 đơn nhiều gói không đơn nào đã mua mà báo thất bại; 409 ca `ok` → `uncertain` (383 ca đã trả tiền —
    tức «bịt hẳn» đổi lấy an toàn bằng việc đơn chuyển đối soát khi KHÔNG chụp được hộp Apple). Kịch bản không có `shot: store`: 1.844 ca mỗi
    chế độ trùng từng lệnh / lời / số lần chụp / thời gian. Phá thử 37 chỗ, 6 chỗ lọt → đã thêm test canh 4 chỗ trước khi commit (đặt lại
    `_store_mine` giữa hai lần mua; `pay_at` khi không khai mốc; `_finalize` mất câu «Apple ĐÃ báo» lúc dừng tay; nhánh chữ neo sai của
    `store_problems`). `test_api_mode` 1266 / `--old-shop` 950 đạt hết; 24 bộ test khác không hỏng ca nào.
  - **KHÔNG CÀI `07a709e` LÊN MÁY PHỤ — bản cài được đầu tiên là commit có bản sửa (A) dưới đây.** Đang sửa (agent apply; xong thì kiểm độc
    lập lại rồi mới commit): **(A) [chặn cài — lùi so với bản trước]** hộp Apple cũ có trước «Sign In», máy trả tiền thật, hộp thật chỉ lộ
    ra lúc đọc kết quả (`_read_result`) → lời chỉ nói «hộp đã có từ trước» và không có ảnh `store` → web KHÔNG hiện cảnh báo đỏ dù đã trả
    tiền (1 trong 7.156 ca giả lập). Sửa: hộp thấy trong `_read_result` cũng được xếp ảnh `store`. **(B)** bước chèn KHÔNG gửi lệnh nào
    (một «nếu thấy…» không khớp, một «bấm vào chữ» tuỳ chọn không thấy chữ) đứng giữa gõ mật khẩu và «Sign In» làm mất dấu «vừa gõ xong» →
    hộp Apple cũ được nhận là của lần này (bản trước cũng sai y vậy; kịch bản mặc định không dính vì gõ đứng ngay trước «Sign In»). Sửa:
    xét bước thật sự gửi lệnh, không xét loại bước. **(C)** `shot: store` khai ngoài chặng mua thì bộ lọc tắt mà không ai báo → cho
    `store_problems` từ chối. **(D)** test canh còn thiếu (`_store_old` giữa hai lần mua, nhánh `BUILTIN_RULES`).
  - **Chỗ hở đã biết, chấp nhận (ghi để người đối soát biết):** (1) hộp Apple cũ VÀ hộp game cũ cùng trượt vào sau «Sign In» mà lần nhìn
    ngay trước đó không thấy → vẫn `ok` (1 ca giả lập, bản trước cũng vậy); (2) hộp Apple cũ hiện SAU cú trả tiền vẫn sinh câu «Apple ĐÃ
    báo…» dù chưa trả tiền (193 ca, bản trước 355) — **đừng dùng riêng câu đó để cho máy tự chạy tiếp**; (3) hộp bị coi là cũ vẫn có thể
    kèm ảnh `store` → web đỏ trong khi lời nói «hộp cũ» (hướng an toàn; người đối soát kiểm coin trong game).
  - **Đã kiểm trước cho đợt cài sau (chỉ đọc):** kịch bản ĐANG CÀI trên máy phụ («nạp Efootball») có `shot: store` duy nhất ở trường hợp
    thứ ba của bước cuối chặng mua, neo «You're all set|Bạn Đã Hoàn Tất», bước gõ mật khẩu đứng ngay trước «Sign In», không có `shot: store`
    ở chặng khác → bản mới không từ chối nhầm và bộ lọc có hiệu lực. Câu «Apple ĐÃ báo mua thành công» ở tool và hằng `APPLE_PAID_TEXT` của
    web đã so TỪNG BYTE: trùng (cùng dạng NFC). Dữ liệu thật (`tool_jobs`, chỉ đọc): từ khi kịch bản có `shot: store` (2026-12-22) có 4 đơn
    mua tự động thành công, cả 4 đều có ảnh `store` kèm ảnh bill; đơn 84 có ảnh `store`, không có bill (đúng ca «Apple báo xong, game chưa
    xác nhận»). Mẫu nhỏ, nhưng chưa thấy đơn mua được nào thiếu hộp Apple.
  - **«Máy chạy tiếp sau đơn đối soát» (vòng 2 của kế hoạch chặng mua): CHƯA LÀM, chờ chủ dự án quyết lại.** Lý do đổi khuyến nghị: sau
    đơn đối soát, đơn kế mở lại game từ đầu rồi chuyển sang tài khoản KONAMI của khách KHÁC; nếu Apple đã trừ tiền mà game chưa kịp cộng
    coin (giao dịch còn treo) thì game có thể cộng coin đó SAU khi đổi tài khoản → coin rơi vào khách sau. Ca «hộp Apple còn mở» (đơn 84)
    đằng nào cũng phải dừng máy; các ca còn lại hiếm và không ca nào chứng minh game đã cộng coin. Gốc của đơn 84 là cú bấm trên hộp hệ
    thống → nên đo độ trễ bấm (núm `--dwell`) trước rồi mới quyết có cần «chạy tiếp» không.
  - **Núm `--dwell` cho `farm run`** (đo cú bấm trên hộp hệ thống, chủ dự án đã duyệt): thiết kế đã chốt (tham số tuỳ chọn 0,2–3,0 giây,
    chỉ cho lệnh chạy tay, đặt trên phiên của lần chạy đó rồi trả lại; không bao giờ áp cho kịch bản nhận đơn). Làm SAU vòng sửa (A)–(D).
  - **Máy 04:** hộp «yêu cầu đăng nhập bằng ID Apple» VẪN còn (lần nhìn 11:53); nội dung hộp nói ID Apple của máy đang được dùng để đăng
    nhập trên một iPhone khác (hộp có ghi khu vực — đã báo chủ dự án trong phiên, không chép vào đây). Tool / AI không bấm. Vòng theo dõi chỉ
    đọc đổi sang `real2lang\poll3.sh` (30 phút / lần, tự thử lại khi cú dán lệnh qua Remio hỏng — vòng trước dừng lúc 10:19 vì một cú dán
    hỏng), chạy tới khoảng 17:20.
  - **Chờ chủ dự án:** hộp ID Apple trên máy 04; quyết lại «chạy tiếp sau đối soát»; khung giờ vắng đơn để đo cú bấm; hộp thư tài khoản thử
    có nhận thư mã lúc ~01:53 / ~02:01 không; bấm «Huỷ & hoàn tiền» đơn thử `NG261224904BF`; quyết về mã thiết bị còn trong lịch sử git và
    trong `app/fleet.py`.

- **2026-12-24 ~07:30 — MÁY 04 ĐANG HIỆN HỘP «YÊU CẦU ĐĂNG NHẬP BẰNG ID APPLE» (chờ chủ dự án xử lý); «BỊT HẲN» ĐANG SỬA VÒNG 2, CHƯA
  COMMIT (đọc sau mục «12:00» ở trên — «bịt hẳn» nay đã commit):**
  - **Hộp của Apple trên máy 04:** hiện ra trong khoảng 05:50–06:10, tới 07:04 vẫn còn. iOS (tiếng Việt) báo ID Apple của máy đang được dùng
    để đăng nhập trên một iPhone khác ở gần, hai nút «Cho Phép» / «Không Cho Phép». **Tool / AI KHÔNG bấm nút nào và không được bấm** (việc
    của tài khoản Apple là của chủ dự án; không bao giờ gõ mật khẩu Apple ID). Không rõ nguồn: đêm nay chỉ mở game + Safari, không đăng nhập
    Apple ở đâu. Không phải chủ dự án / người của họ thì «Không cho phép» rồi đổi mật khẩu ID Apple (đây là tài khoản trả tiền của máy 04).
    **KHÔNG `farm start` máy 04 khi hộp còn trên màn**: luật «thấy OK thì bấm» / AI có thể bấm vào hộp, và ảnh của đơn sẽ dính email ID Apple.
  - **Vòng theo dõi:** vòng tự kiểm game của mục «04:30» đã dừng lúc thấy hộp; thay bằng vòng CHỈ ĐỌC màn hình (`real2lang\poll2.sh` ở
    scratchpad của phiên, ~18 phút / lần, tới khoảng 09:00): còn chữ của hộp thì không chạm máy; hết hộp mới mở game kiểm tiếp (dừng khi đọc
    được màn tiêu đề, khi máy bận, hoặc khi lệnh bị từ chối). Lần cuối nhìn được game (05:50) vẫn đứng ở màn logo. Mỗi lượt đưa cửa sổ Remio
    lên trước ~20 giây — phím người dùng gõ đúng lúc đó có thể rơi vào máy phụ.
  - **«Bịt hẳn» (vòng 1 của chặng mua) — code CHƯA commit, đang ở cây làm việc** (`app/jobflow.py`, `app/tests/test_api_mode.py`; kèm
    `ops/remio/rpaste.sh` thêm phím Escape trước khi dán): kịch bản có trường hợp `shot: store` chỉ tính «đã nạp» khi thấy hộp «You're all
    set» của CHÍNH lần mua (thấy sau một lệnh ra board kể từ bước trả tiền, và không phải hộp có sẵn ngay trước «Sign In»); game báo thành
    công mà không có hộp đó → `review`; hộp Apple của lần mua TRƯỚC còn mở thì không mua (`stale`). **Kiểm độc lập vòng 1: không CRITICAL** —
    9.000 ca một gói + 9.000 đơn nhiều gói so hai cây cùng hạt giống: chỉ `ok` → `uncertain` và từ chối trước khi mua, không thêm ca «đã nạp»
    sai, không đơn nào đã mua mà báo thất bại; 24 bộ test xanh. **4 cảnh báo đang sửa ở vòng 2:** (1) lời báo «chưa thấy hộp Apple» dù hộp
    đang hiện ở lần nhìn cuối → web không hiện cảnh báo đỏ «Apple ĐÃ báo…»; (2) thêm một lần chụp trước «Sign In» cả ở kịch bản không khai hộp
    Apple; (3) bộ lọc tắt IM LẶNG khi `shot: store` khai ở cấp bước của «nếu thấy…» nhiều trường hợp, hoặc neo vào chính chữ «nạp thành công»
    của game; (4) chèn một bước chờ giữa gõ mật khẩu và «Sign In» làm lọt hộp Apple cũ. Xong vòng 2 → kiểm độc lập lại → mới commit.
    **KHÔNG cài bản này trước khi bản đăng nhập `344ac10` được thử xong trên máy thật** (nó chỉ siết nên đi kèm đợt cài kế tiếp được).
  - **Luật thật của pool eFootball (đọc 07:25, chỉ đọc):** `purchase_success` = «Purchase Successful», không trùng chữ neo hộp Apple của kịch
    bản mặc định («You're all set|Bạn Đã Hoàn Tất»). Trước khi cài «bịt hẳn» lên máy phụ: xem chữ neo `shot: store` trong `groups.json` ĐANG
    CÀI có đúng là chữ hộp Apple không — bản mới từ chối nhận đơn nếu chữ neo đó trùng chữ «nạp thành công» của game.
  - **Chờ chủ dự án:** hộp ID Apple ở trên; hộp thư của tài khoản thử có nhận thư mã lúc ~01:53 / ~02:01 không; bấm «Huỷ & hoàn tiền» đơn thử
    `NG261224904BF`; quyết về mã thiết bị còn trong lịch sử git và trong `app/fleet.py`.

- **2026-12-24 ~04:30 — BẢN SỬA BƯỚC 15 `344ac10` ĐÃ CÀI LÊN MÁY PHỤ, MÁY 04 VẪN DỪNG: CHƯA thử lại được trên máy thật vì eFootball vẫn
  không vào được (đọc sau mục «07:30» ở trên):**
  - **Commit `344ac10`** (`VERSION` `v2026.12.19.1-68-g344ac10`): `nav._hover_still` chỉ so KHUNG NÚT với ảnh nền (không nới lề);
    `_hover_block(alone=False)` cho cặp ảnh nền ↔ ảnh lúc con trỏ vừa tới — thứ khác hiện cạnh nút không phủ quyết, dính liền thì tách bằng
    mask thô; `_hover_same` giữ nguyên. `stepexec._moved_on`: cú bấm CHẮC CHẮN chưa chạy vì màn hình đổi lúc con trỏ đang đi (`nav.VANISHED`)
    → cất con trỏ, chờ màn đứng yên, TÌM LẠI đích từ đầu, thử thêm đúng MỘT lần («bấm vào chữ», «bấm vào vùng ảnh», «nếu thấy… thì bấm»);
    tìm lại không ra thì giữ lỗi cũ, không nhấn phím thay. Kèm W4 (nhánh chữ của «nếu thấy… thì bấm» cất con trỏ ngay sau cú bấm + trước lần
    nhìn đầu), N1 (kịch bản khai `with: konami.net` mà không đọc ra trang KONAMI → dừng, không lặng lẽ bỏ hai chốt), N5 («@» đứng lẻ không
    còn bị coi là email điền sẵn), N3 (lời đầu bộ vá). **Giai đoạn mua KHÔNG đổi** (mọi đường mới sau `if not money(nav)`).
  - **Kiểm độc lập vòng 3: ĐẠT, không CRITICAL / WARNING.** So hai cây cùng hạt giống: 40.000 bước ở chế độ mua trùng từng lệnh gửi board;
    20.000 bước ngoài mua không ca nào bấm đôi; 768 lượt Nav với nút trò chuyện hiện ở mọi thời điểm → 636 bấm ngay, 132 bấm sau một lần tìm
    lại, 0 sai / đôi / từ chối; cặp ảnh thật của đơn thử: bản cũ 226 điểm ảnh → từ chối, bản mới 0. Hồi quy 24 lượt xanh (test_api_mode 1212,
    `--old-shop` 896, test_nav 335…). Advisor (lần này trả lời được) đồng ý phần tiền. **Ghi chú còn lại:** N6 — bước 19 trang tiếng Anh, nút
    «Login» trôi khỏi màn lúc tìm lại thì chữ có thể khớp dòng «Log In with Another KONAMI ID» (lỗi máy, không gửi mật khẩu; có sẵn từ trước);
    N7 — «@1987.vn» ngoài ô tài khoản không tính là email; N8 — thứ đổi sát nút không còn chặn (đúng chủ ý); lệnh cất con trỏ đầu bước
    «nếu thấy… thì bấm» chạy SAU khi tính hạn chờ → ăn bớt 1–2 giây trong 3 giây của bước 11 (không thấy dòng liên kết thì chốt «form trống»
    vẫn chặn — xem số lần nhìn trong nhật ký khi thử thật).
  - **Cài lên máy phụ 04:12** (máy 04 đang dừng, không đơn dở): mã băm hai script khớp bản trong commit; `ipf_update.py --dry` ra ĐÚNG 5 tệp
    (`app/jobflow.py`, `nav.py`, `stepexec.py`, `tests/test_api_mode.py`, `tests/test_nav.py`) → chép, sao lưu
    `backup-v2026.12.19.1-65-g6357e8f-20261224-041203`; bộ vá dữ liệu `--dry` = 0 (KHÔNG vá gì — dữ liệu giữ nguyên từ đợt 00:21). Lùi về
    `6357e8f` = chỉ chép ngược thư mục backup đó (dữ liệu không đổi); lùi xa hơn thì vẫn phải kèm `groups.json.bak-data-20261224-002158`.
    App đã mở lại bản mới, `farm devices` thấy máy 04 đủ board + Bluetooth + iPhone. **CỐ Ý CHƯA `farm start`** (lệch CLAUDE.md §5 bước 6):
    game còn hỏng thì đơn thật nào nhận về cũng hỏng.
  - **eFootball vẫn không vào được lúc 04:17** (mở game đứng mãi ở màn logo, > 90 giây không ra chữ nào). Đang có vòng tự kiểm 20 phút / lần
    (script ở scratchpad của phiên: mở game bằng `farm run` 3 bước, đọc màn, về màn chính; dừng khi thấy màn tiêu đề không kèm trang bảo trì).
  - **VIỆC PHẢI LÀM KHI GAME VÀO LẠI (theo thứ tự; bấm tay bằng lệnh `farm`, KHÔNG đặt đơn — một đơn thử qua được có thể chỉ do may: lỗi
    bước 15 là chuyện thời điểm nút trò chuyện hiện):** tệp bước thật đã trích sẵn từ `groups.json` đang cài, nằm ở `%TEMP%` máy phụ:
    `s11.json`, `s15.json`, `s19.json` (đúng hình mẫu + vùng); `kid.json` mở game tới tấm web KONAMI; `t1.json` gõ email giả, `t2.json` gõ mật
    khẩu giả. (A) gõ email xong CHỜ ≥ 8 giây, chụp màn xác nhận nút trò chuyện đã hiện, rồi chạy `s15.json`; (B) chạy `s15.json` NGAY sau khi
    gõ để nút trò chuyện hiện giữa lúc con trỏ đang đi — lặp 2–3 lần; (C) bước 19 y vậy với `t2.json`: đúng MỘT lần gửi, ra trang «sai mật
    khẩu». Đạt = mỗi lần đúng một cú bấm (ghi lại bấm ngay hay sau một lần tìm lại, mất thêm bao lâu); bước kết thúc mà không bấm = hỏng.
    Sau đó: chụp miễn phí trang mã bản tiếng Nhật bằng tài khoản thử thật của chủ dự án (tới trang mã, gõ một mã SAI để lấy trang «mã sai»;
    không tốn lượt), rồi mới `farm start` + một đơn thử trọn chặng đăng nhập bằng tài khoản giả. Lần gõ mã ĐÚNG (tốn 1 lượt chuyển dữ liệu của
    tài khoản thử, có thể đổi ngôn ngữ trang) chỉ làm một lần khi chủ dự án gửi mã: soạn sẵn tệp bước gõ mã + Enter trước khi xin mã, chụp
    màn trước mỗi cú bấm, xong thì xoá tệp + gỡ mục có dấu khỏi lịch sử Win+V ở cả hai máy.
  - **Thử phụ trên Safari đêm nay (bỏ dở, không ảnh hưởng gì):** Safari của máy 04 xoay DỌC (750×1334), trang my.konami.net ra tiếng Anh + bảng
    cookie. Bấm «Reject All Cookies» được; bấm «Log In >» / dòng «Log in to My KONAMI here» thì KHÔNG tới nơi 2/2 lần («con trỏ cuối=None, đã
    chụp ảnh nền 4 lần»). Nhật ký con trỏ của cú hỏng (`app\data\debug\tap` trên máy phụ): chỉ thấy vệt chuyển động ở góc (70,70) ngay sau
    lệnh ghim, 34 lần nhìn sau đó KHÔNG lần nào thấy con trỏ — CHƯA rõ nguyên nhân (cú bấm «Reject All Cookies» ngay trước đó trên cùng
    trang, cùng bản tool, vẫn được; trong game — màn ngang — không gặp). Gõ địa chỉ
    dài (34 ký tự) KHÔNG có `gap` vào thanh địa chỉ Safari bị rớt ký tự → thành lệnh tìm Google; có `gap 0.12` thì đủ. Laptop không tải được
    my.konami.net bằng curl (hết giờ) nên chưa tra được địa chỉ trang đăng nhập để mở thẳng.
  - **Đơn thử `NG261224904BF` vẫn «Chờ xử lý», CHƯA hoàn** (như mục dưới).

- **2026-12-24 rạng sáng — BẢN «2 NGÔN NGỮ» `6357e8f` ĐÃ CÀI LÊN MÁY PHỤ, MÁY 04 VẪN DỪNG: đơn thử thật hỏng ở bước 15 (đọc sau mục «04:30» ở trên):**
  - **Kiểm độc lập lần 2 của bản «2 ngôn ngữ»: ĐẠT CÓ GHI CHÚ**, không còn CRITICAL (C1 «mật khẩu khách mới vào tài khoản khách cũ» đã bịt ở gốc;
    bộ kiểm còn tái hiện được C1 ở bản `e8a3352` đang chạy cũ với trang tiếng Anh khi con trỏ che dòng chữ → bản mới an toàn hơn bản cũ). Hồi quy
    24 lượt xanh (test_api_mode 1206, `--old-shop` 890, test_ui_steps 184, test_groups, test_nav 327, test_mcp 207…). Ghi chú: **W4** trang
    tiếng Anh — cú bấm dòng «KONAMI ID khác» bị bỏ qua thì con trỏ che chữ, tool tưởng đã đi → chốt «form trống» chặn lại, đơn dừng oan (lỗi
    máy, không gõ gì; 11 lần bấm thật trong nhật ký chưa lần nào bị bỏ qua); **N1** `_blank_form` bỏ qua im lặng cả hai chốt khi điểm chặn
    không đọc ra trang KONAMI; **N2** nút đỏ khuất + chữ «login» nằm trong dòng khác (email / dòng liên kết) → bấm nhầm dòng đó, lỗi máy;
    **N3** lời đầu bộ vá sai một ý; **N4** bảng cookie hiện ở chặng nhập mã chưa được đóng.
  - **Commit `6357e8f`** (`VERSION` `v2026.12.19.1-65-g6357e8f`) — gồm cả `4edbe36`. **Cài lên máy phụ 00:21** (máy 04 đang dừng, không có đơn
    dở): cập nhật 12 tệp, sao lưu `backup-v2026.12.19.1-56-ge8a3352-20261224-002124`; bộ vá dữ liệu `--dry` báo ĐÚNG 5 chỗ (đăng nhập bước 11,
    12, 15, 16, 19) → vá → `--dry` lại = 0, sao lưu `app\data\groups.json.bak-data-20261224-002158`. **Lùi bản = chép ngược thư mục backup VÀ
    chép `groups.json.bak-data-20261224-002158` đè lại `groups.json` cùng lúc** (CLAUDE.md §5 bước 7).
  - **ĐƠN THỬ THẬT (00:26, tài khoản web thử id 19, tài khoản game giả `@example.com`, «100 Coin»): `NG261224904BF` (đơn 86, job #29) —
    HỎNG Ở BƯỚC 15, lỗi máy, chưa gõ mật khẩu, chưa mua gì.** Phần mới chạy ĐÚNG trên máy thật: bước 11 bấm dòng «KONAMI ID khác» bằng hình,
    chốt «form trống» cho qua, nhận ra trang không phải tiếng Anh, gõ email. Bước 15 (bấm nút đỏ «ログイン» tìm bằng hình): con trỏ tới nơi,
    nút đổi màu vì con trỏ nằm trên → phép chứng minh «nút chỉ đổi màu dưới con trỏ» (`nav.hover_park` → `_hover_still`) từ chối bấm:
    «ô quanh (171,1161) khác ảnh nền». **Gốc (xem ảnh gỡ lỗi của chính cú bấm):** trang KONAMI có NÚT TRÒ CHUYỆN nổi ở góc dưới phải (bong bóng
    đỏ «…», vòng xám, dấu ✕; dạng to có chữ «質問する») — nó ẩn lúc đang gõ / trang vừa cuộn và hiện lại sau ~5–7 giây rảnh, vòng xám nằm sát
    góc nút đỏ, trong dải lề mà phép so tính luôn → ảnh nền chụp ngay sau khi gõ xong chưa có nó, ảnh ~6 giây sau đã có ⇒ hỏng gần như lần nào
    cũng vậy (bước 19 sẽ dính y hệt). Nút này có ở mọi trang KONAMI, cả bản tiếng Anh (các đơn tiếng Anh hôm 23 qua được bước này 3/3).
    **ĐÃ SỬA ở `344ac10` (xem mục «04:30» ở trên):** thứ không liên quan hiện cạnh nút không còn quyền phủ quyết cú bấm ngoài giai đoạn mua
    (giai đoạn mua giữ nguyên); cú bấm chưa thực hiện vì màn hình đổi lúc con trỏ đang đi thì tìm lại đích và thử thêm đúng một lần; kèm W4,
    N1, N3, N5. Đã kiểm độc lập + cài; CHƯA thử lại trên máy thật.
  - **Máy 04 ĐANG DỪNG** (tôi dừng lại 00:37 sau đơn thử, điện thoại ở màn hình chính; app trên máy phụ đang mở bản `6357e8f`). Bật nhận đơn
    lúc này thì mọi đơn gặp trang tiếng Nhật sẽ hỏng ở bước 15.
  - **Đơn thử để lại trên shop thật: `NG261224904BF` (40.000đ từ ví tài khoản thử id 19) đang «Chờ xử lý», CHƯA hoàn** — khách không tự huỷ
    được ở trạng thái này; quản trị bấm «Huỷ & hoàn tiền» giúp (không có tiền thật, tài khoản game là giả).
  - **Thấy thêm đêm nay:** game mở chậm (màn tiêu đề 77 giây; một lần hộp «An unexpected problem has occurred while communicating with the
    eFootball™ server»); màn «Theo dõi» của app hiện TÊN ĐẶT của iPhone (tên riêng — không ghi ở đây) thay cho tên board — lệnh `farm` vẫn dùng `iPhoneFarm-04`.
    Advisor hết giờ 3 lần liên tiếp đêm nay (không hỏi được) — các quyết định trên dựa vào hai vòng kiểm độc lập + số đo máy thật.
  - **eFootball KHÔNG VÀO ĐƯỢC từ khoảng 00:40 (2026-12-24, thứ Năm):** mở game thì đứng ở màn khởi động > 75 giây rồi hiện trang «The online
    service is currently unavailable. The server may be undergoing maintenance or you may be using incorrect network settings.» (mạng iPhone
    bình thường — Safari mở được my.konami.net). Bảo trì hằng tuần các tuần trước rơi vào thứ Năm khoảng 9:00–15:00 giờ Việt Nam; chưa thấy
    thông báo cho hôm nay. **Đo trong lúc đó (01:45–02:02, bấm tay bằng lệnh `farm`, không qua đơn):** đóng trang bảo trì (✕ ở (1277,55)) →
    hộp «Continue Playing eFootball™?» → «Continue» → màn tiêu đề vẫn vào được menu ≡ → «Data Transfer»; hộp hệ thống «…Wants to Use
    "konami.net" to Sign In» hiện RẤT CHẬM (1,5–2 phút sau cú bấm, quá hạn 40 giây của bước 9); trang KONAMI vẫn mở, đăng nhập bằng TÀI KHOẢN
    THỬ THẬT của chủ dự án (xem dưới): sau bước mật khẩu trang trả **«404 アクセスされたページが見つかりません。»** cả 2 lần (gửi bằng nút đỏ và
    bằng Enter) — không tới màn nhập mã; bấm «Cancel» thì game báo «Cannot Transfer Data — Data transfer failed.» (nút «OK»). Ảnh trang 404
    bản tiếng Nhật chạy qua code mới: nhận đúng loại «404» (→ đăng nhập lại 1 lần), câu tiếng Anh của luật mặc định không khớp. Trang 404 của
    đơn 82 hôm 23 (bản tiếng Anh) có thể cùng nguyên nhân phía KONAMI.
  - **Chủ dự án đưa một tài khoản KONAMI THẬT để thử màn OTP + các hộp sau khi đăng nhập xong (01:39)** — tài khoản / mật khẩu KHÔNG ghi ở
    đâu trong repo / bộ nhớ; chuyển sang máy phụ bằng bộ nhớ tạm có dấu (bên máy phụ một vòng chờ đọc chuỗi `IPFAI1:<base64>` rồi ghi tệp
    bước tạm; dùng xong ghi đè + xoá tệp, gỡ mục có dấu khỏi lịch sử Win+V ở CẢ HAI máy — đã làm). Ý chủ dự án: đăng nhập xong mà hộp hiện
    tiếng Nhật thì «bấm OK hết»; xem bản tiếng Anh sau khi nhập mã đúng hiện gì rồi làm bản tiếng Nhật tương đương để trang ra tiếng nào cũng
    chạy. **Cách thử an toàn: bấm tay từng bước bằng lệnh `farm` (không đặt đơn) — đặt đơn bằng tài khoản thật mà đăng nhập xong thì tool sẽ đi
    tiếp tới bước MUA.** CHƯA làm được vì dịch vụ game đang hỏng (404 ở trên); làm lại khi game vào được; mã thật do chủ dự án đọc từ hộp thư.
  - **Va chạm khi làm qua Remio lúc chủ dự án đang gõ trên laptop (01:58):** mấy ký tự họ gõ rơi vào dòng lệnh PowerShell bên máy phụ ngay
    trước lệnh được dán → lệnh hỏng (vô hại lần này). Cách tránh: nhấn `Escape` (xoá dòng) ngay trước khi dán; mỗi lệnh tự gán biến mới,
    không dựa vào biến của lệnh trước (lần này lệnh hỏng in lại giá trị cũ của biến trùng tên). Bộ đọc chữ đọc biểu tượng xoay tải của game
    thành một dòng «@» — đã giao agent sửa chốt «form trống» để «@» đứng lẻ không chặn đơn.
  - **Còn mở sau vòng sửa này:** N2, N4 ở trên; trang mã (OTP) bản tiếng Nhật và form trống bản tiếng Anh vẫn CHƯA thấy trên máy thật.

- **2026-12-23 tối — MÁY 04 ĐANG DỪNG, CHỜ BẢN «2 NGÔN NGỮ» (đọc sau mục «rạng sáng 24» ở trên):**
  - **Đơn 85 (job #28, 17:15) — đơn thật đầu tiên trên `e8a3352` — hỏng ở bước đăng nhập 12 «Chờ chữ Login»:** trang đăng nhập KONAMI ID (tấm
    web mở từ game) hiện bằng TIẾNG NHẬT; máy chưa gõ gì của khách, theo luật cũ máy dừng ngay chờ «Setup». Quản trị đã chốt đơn 85 bằng tay.
  - **ĐÃ ĐO (bác bỏ giả thuyết cũ «do dữ liệu web konami.net, bấm Setup là về tiếng Anh»):** ngôn ngữ trang ĐI THEO TÀI KHOẢN vừa chuyển dữ
    liệu gần nhất và được nhớ ở phía GAME, không ở Safari. 9 tài khoản trước đó (job #18–26) đều ra trang tiếng Anh; ngay sau tài khoản của
    đơn 84 thì trang thành tiếng Nhật (trong chính lần đăng nhập của tài khoản đó mọi trang vẫn tiếng Anh). Chạy «Setup» máy 04 (18:05–18:13,
    có xoá dòng konami trong Website Data): Safari mở my.konami.net ra trang tiếng Anh sạch, nhưng tấm web trong game VẪN tiếng Nhật và vẫn nhớ
    tài khoản cũ. Cuối trang không có chỗ đổi ngôn ngữ. → **Mọi đơn trên máy 04 sẽ hỏng ở bước đăng nhập cho tới khi tool xử lý được trang
    tiếng Nhật, hoặc một tài khoản tiếng Anh đăng nhập xong.**
  - **Trang tiếng Nhật (ảnh ở scratchpad của phiên, có email khách — không đưa vào repo):** nhãn ô VẪN tiếng Anh («KONAMI ID / E-mail
    address», «Password»); dòng liên kết «別のKONAMI IDでログイン» và nút đỏ «ログイン» là tiếng Nhật — bộ đọc chữ của tool đọc dòng liên kết
    ra chữ rác (có chứa «KONAMI ID»), nút đỏ không ra dòng nào. Trang OTP + các câu báo lỗi bản tiếng Nhật CHƯA chụp được.
  - **ĐO THÊM trên máy 04 (21:25–22:00, tài khoản giả `@example.com`, bản tool `e8a3352`, lệnh `farm run / tap / type / key`):**
    (1) phím Enter KHÔNG gửi được form «KONAMI ID / E-mail address» (trang y nguyên, không báo lỗi) — phải BẤM NÚT ĐỎ; (2) bấm nút đỏ → sang
    trang mật khẩu (tài khoản không tồn tại vẫn sang); (3) Enter CÓ gửi được form mật khẩu (và form OTP như lâu nay); (4) sai mật khẩu bản
    tiếng Nhật: HỘP NỀN HỒNG chữ đỏ «ログイン出来ません…» chen lên trên form, form dịch xuống ~164 px, ô «Password» bị xoá trống; (5) mật khẩu
    TRỐNG + Enter: bong bóng trình duyệt «Fill out this field», không gửi; (6) để lâu rồi gửi: trang «Your session has expired due to
    inactivity…» bằng TIẾNG ANH + hộp «Our use of Cookies»; (7) bộ đọc chữ đọc nút đỏ «ログイン» lúc «gyty» / «nyt>» / không ra dòng nào, dòng
    liên kết ra «3IJOKONAMI IDT7"1Y» / «30KONAMI IDT7'1>» (bấm đúng toạ độ dòng đó thì sang form «KONAMI ID khác»); (8) gõ KHÔNG có `gap` làm
    rớt ký tự cuối trên ô web này, `gap 0.12` thì đủ. Trang OTP bản tiếng Nhật VẪN chưa chụp được (cần tài khoản thật).
  - **ĐO LẦN 3 trên máy 04 (23:10–23:30, ảnh CỠ ĐẦY ĐỦ 1334×750, tài khoản giả `@example.com`, tool cài vẫn `e8a3352`; các hàm nhận trang của
    bản «2 ngôn ngữ» chạy NGOẠI TUYẾN trên ảnh thật):** (1) trang còn nhớ tài khoản cũ → `form_problem` báo «ô tài khoản đang điền sẵn…»
    (chặn gõ); hình mẫu dòng «KONAMI ID khác» giống 0,91; (2) bấm dòng đó → form trống → `form_problem` rỗng (được gõ), hình mẫu dòng liên kết
    còn 0,28, hình mẫu nút đỏ 0,90; (3) gõ email giả xong mà con trỏ đứng đè lên chữ thì bộ đọc ra sai 4 ký tự — hai chốt luôn CẤT con trỏ
    trước khi nhìn nên không dính; (4) bấm nút đỏ → trang mật khẩu: `account_field` đọc đúng email giả, `same_account` đúng cả trước lẫn sau
    khi bấm vào ô «Password» (trang cuộn lên, dòng email vẫn còn trên màn); ở trang mật khẩu CHƯA cuộn nút đỏ nằm dưới mép màn hình, bấm vào ô
    «Password» xong trang cuộn thì nút ở (667,526); (5) gõ 16 ký tự mật khẩu, chưa gửi: `typed_marks` = 16 (ô trống = 0); (6) BẤM NÚT ĐỎ ở
    trang mật khẩu gửi được form (trước đây mới thử Enter) → trang báo sai: `error_box` đúng, ô mật khẩu về 0; (7) 5 ảnh trang mã tiếng Anh
    của các đơn cũ: `otp_boxes` thấy đủ 6 ô ở cả 5; trang hết phiên có hộp hồng nhưng không có form nên không bị coi là sai mật khẩu.
    Thấy thêm: trang KONAMI nay có nút trò chuyện «質問する» ở góc dưới phải (dấu ✕ của nó bộ đọc ra «X» ở khoảng (1309,550)) — không đè nút đỏ.
    Lúc mở game lần đầu (23:13) game đứng ở màn khởi động hơn 75 giây rồi hiện hộp «An unexpected problem has occurred while communicating
    with the eFootball™ server» (Cancel / Retry); mở lại thì vào được, màn tiêu đề mất 77 giây. CHƯA có ảnh form TRỐNG bản tiếng Anh (máy 04
    đang ra trang tiếng Nhật) — ảnh trang tiếng Anh của đơn cũ cho thấy bố cục giống hệt bản tiếng Nhật, chỉ khác chữ.
    Lưu ý khi làm qua Remio lúc chủ dự án đang ngồi laptop: bộ nhớ tạm dùng CHUNG — lệnh dán / dữ liệu lấy về có thể bị nội dung người dùng
    vừa chép đè lên → script lấy dữ liệu phải tự thử lại theo dấu mở đầu và KHÔNG in nội dung lạ ra.
  - **Kiểm độc lập bản «2 ngôn ngữ» lần 1: KHÔNG ĐẠT** — trang nhớ tài khoản cũ ở dạng CÓ SẴN Ô MẬT KHẨU + cú bấm «KONAMI ID khác» bị bỏ qua
    (con trỏ che hình mẫu nên tool tưởng đã bấm; bước 11 để `optional`; bước chốt không đòi form trống) → tool gõ mật khẩu khách mới vào tài
    khoản khách cũ. Đang sửa ở gốc: cất con trỏ rồi mới nhìn lại hình; bỏ `optional`; chốt trong code «form phải TRỐNG» trước khi gõ tài khoản
    và «trang mật khẩu phải hiện đúng email vừa gõ» trước khi gõ mật khẩu.
  - **Chủ dự án chốt (2026-12-23 tối):** «ngôn ngữ theo acc nữa nên phải làm 2 langs»; chọn **CHỜ bản «2 ngôn ngữ»** (không đăng nhập tay một
    tài khoản tiếng Anh để gỡ) → máy 04 không nhận đơn cho tới khi cài bản đó.
  - **ĐÃ XONG phần chính (xem mục «rạng sáng 24»):** bản «2 ngôn ngữ» = commit `6357e8f` — dòng «KONAMI ID khác» và nút đỏ nhận thêm bằng
    hình mẫu (hai lần gửi form vẫn là BẤM nút; riêng lần sau mật khẩu không thấy nút thì mới Enter), bước chốt theo cấu trúc form, hai chốt
    «form trống» / «đúng tài khoản vừa gõ», trang OTP / sai mật khẩu / mã sai bản tiếng Nhật nhận theo cấu trúc, bộ vá mục 9 + dữ liệu mặc
    định, sửa các lời mô tả sai về Setup. Đã cài cùng `4edbe36`. Việc còn lại: sửa lỗi bước 15 do đơn thử thật phát hiện → bật nhận đơn → đọc
    nhật ký đơn thật đầu tiên (trang OTP tiếng Nhật).
  - **Web shop ĐÃ LÊN `e293fab` (2026-12-23 20:40, trước đó `610fb99`; không migration):** đối soát job máy nạp — nút «Chưa nạp → trả về xử
    lý tay» có ô «Máy đã trả» (trừ ví đúng số máy đã trả thật, nhả phần còn lại, đơn vẫn về hàng chờ); cảnh báo đỏ khi Apple đã báo mua xong
    (ảnh mốc `store` của lần chạy CỦA KHOẢN TẠM GIỮ, hoặc lời báo / lời báo muộn có «Apple ĐÃ báo mua thành công»); hai ô có nhãn riêng theo
    nút, hộp xác nhận nêu số ví thật sẽ áp, chặn khi ô của nút kia đang có số; thẻ job hiện số đã trừ thật + phần đã nhả. Kiểm độc lập 2 vòng:
    ĐẠT CÓ GHI CHÚ (test PHP 3754/3754, phpstan sạch, các flow quản trị xanh). Sao lưu trước khi lên: `/root/backups/shopgame-20261223-204016-
    truoc-doi-soat-may-da-tra.sql.gz` + `shopgame-anh-rieng-tu-20261223-204017.tar.gz`; sau khi lên: 4 trang chính 200, `bin/reconcile.php`
    SẠCH, máy 04 vẫn liên lạc web. Lùi về `610fb99` an toàn (bản cũ đọc được dữ liệu kiểu mới). **Còn mở (không chặn):** tắt JS mà nhập nhầm
    ô thì ví vẫn nhả hết — bịt ở gốc bằng MỘT form hai nút + hai ô khác tên để máy chủ tự từ chối; đơn về hàng chờ chưa ghi gói nào máy đã
    mua (quản trị nên ghi tên gói vào «Ghi chú»); CTV thấy tên máy + số tiền ví trong lịch sử đơn; `bin/reconcile.php` không kiểm ví máy nạp.
    Nhắc quản trị TẢI LẠI trang đang mở để có form mới.
  - **Việc tool sau bản «2 ngôn ngữ» (chủ dự án đã chốt, xem mục «chiều»):** «bịt hẳn» bằng chứng mua; chạy tiếp sau đối soát khi hết gói
    phải mua; nút chỉnh `CLICK_DWELL` để đo cách bấm trên máy 04; rồi gộp các lần nhìn trước khi mua, nhớ trang ô gói. Hộp «konami.net» của
    kịch bản thật ĐÃ có `repeat: 8` (không cần làm thêm); 24 lần gặp hộp này thì 4 lần cú bấm đầu bị bỏ qua.

- **2026-12-23 chiều — ĐÃ CÀI tool `e8a3352` LÊN MÁY PHỤ (đọc sau mục «tối» ở trên, rồi mục «sáng» ngay dưới):**
  - **Máy phụ: tool `e8a3352`** (`VERSION` `v2026.12.19.1-56-ge8a3352`, cài 16:17–16:24 lúc máy 04 đang dừng, không có đơn dở), **máy 04
    «Chờ đơn»** (web thấy máy hỏi đơn). Sao lưu code `backup-v2026.12.19.1-51-g1ecda70-20261223-161730`; dữ liệu kịch bản thật đã vá bằng
    `ops/may-phu/ipf_patch_data.py` (`--dry` báo đúng 3 chỗ, vá 3, chạy lại 0), sao lưu `groups.json.bak-data-20261223-161910`.
    **LÙI = lùi CẢ code LẪN dữ liệu cùng lúc** (`CLAUDE.md` §5 bước 7 — dữ liệu mới + code cũ có đường mua đôi). Web shop không đổi (`610fb99`).
  - **Ba đơn thật thêm trong buổi sáng (đã đọc nhật ký máy):**
    - **Đơn 83 (job #26) — lần TREO thật đầu tiên, chạy đúng thiết kế:** ở màn chính sau đăng nhập, game hiện hộp «Purchase Successful / … /
      OK» của một lần mua TRƯỚC đơn này trên tài khoản đó (giờ ghi trên hộp sớm hơn lúc đơn đăng nhập xong). Chữ «Shop» của menu vẫn đọc được
      quanh hộp → bước `tap_if … until Shop` kết thúc, «Tap chữ Shop» báo xong nhưng cú bấm bị hộp nuốt, «Tap chữ You can purchase» hỏng → TREO.
      Người vận hành bấm OK tay, bấm «Tiếp tục từ bước 7» trên app → mua xong, 6 ảnh.
    - **Đơn 84 (job #27, 3 gói):** gói 1 qua bảng mua đúng, Apple hiện «You're all set. Your purchase was successful.» nhưng 2 cú bấm «OK»
      không đóng hộp → 60 giây không thấy «Purchase Successful» của game → đối soát, máy dừng, 2 gói sau chưa mua. Nhật ký con trỏ của hai cú
      bấm (`app\data\debug\tap` trên máy phụ): con trỏ đo được ở đích (lệch ≤ 7 px), qua phép thử đi–về, board báo đã bấm → **hộp hệ thống
      KHÔNG nhận cú bấm, không phải bấm lệch** (cùng họ với hộp «Require password…» 2026-12-21; đơn 81, 83 bấm 1 lần là đóng). Quản trị chốt
      «tool CHƯA nạp» (nhả toàn bộ tạm giữ ví) rồi hoàn thành đơn bằng tay → **ví máy 04 trên web KHÔNG trừ khoản Apple đã trừ cho gói 1**
      (đã báo chủ dự án chỉnh số dư ví).
  - **Chủ dự án chốt 2026-12-23:** (1) «vào game hiện cái gì nếu có chữ OK thì cứ bấm» (hộp có thể hiện trước và sau banner); (2) trang lỗi
    KONAMI sau «Login» → đăng nhập lại 1 lần, vẫn lỗi mới bỏ đơn, không tính lỗi máy; (3) «xong thì cài lên máy phụ luôn».
  - **Bản `e8a3352` gồm (`66d11cf` + `e8a3352`; `e17fede` chỉ tài liệu):**
    - Luật kịch bản có cờ `in_nav` («OK|0K» → bấm, chỉ dòng mà NGUYÊN DÒNG là OK): chỉ ở chặng «vào gói» của đơn CHƯA chạm tiền và CHƯA từng
      treo, xét TRƯỚC mỗi bước + khi bước hỏng (`stepexec.stage_on` / `stage_sweep` / `clear_stage`, tối đa 4 lần mỗi bước, 12 lần cả chặng);
      hộp nuốt cú bấm của bước «bấm chữ» ngay trước → đóng hộp rồi làm lại từ bước đó một lần. Luật `before_buy` «Purchase Successful» → «OK»
      cho hộp cũ đè danh sách gói (tự thôi dùng khi đơn đã mua được gói đầu). Đơn TỪNG TREO: tool không tự bấm «OK» chung, không tự đóng hộp
      «mua thành công» (có thể là gói người vận hành vừa nạp tay) — treo lại, lời treo mở đầu bằng lý do đó (`BOX_NOTE`).
    - Trường hợp của bước «nếu thấy … thì bấm» có `repeat` + `repeat_gap` RIÊNG (`stepexec.case_repeat`): hộp «You're all set» bấm lại tối đa
      7 lần cách nhau ≥ 20 giây, mỗi lần chỉ khi còn đọc thấy chữ của chính hộp đó; ở chặng mua, trường hợp không phải hộp «mua xong»
      («Confirmation → Buy», «Require password…») luôn ≤ 2 cú bấm. Lời đối soát mở đầu «Apple ĐÃ báo mua thành công…» khi đã thấy hộp đó.
    - Loại luật `login_retry` (chữ mặc định của tool «The page you requested was not found»; web CHƯA có loại luật này): đăng nhập lại tối đa 1
      lần mỗi lần chạy qua đúng `_login(again=True)`; vẫn lỗi → thất bại, không tính lỗi máy.
    - **Chữ «nạp thành công» chỉ tính là đã mua khi có BẰNG CHỨNG của chính lần mua** (`JobFlow._buy_one`): đã có cú chạm trả tiền VÀ (đã thấy
      hộp Apple «You're all set» — `_store_ok` — HOẶC hộp mật khẩu đã hiện sau mốc tiền, các bước sau chạy đủ, chữ đó chưa có trên màn trước cú
      «Sign In»). Sau mốc tiền mà thiếu bằng chứng → LUÔN đối soát (không «đã mua», không «chưa mua» / «không mua được»). Bước bảng mua thấy
      chữ thành công trong lúc chờ hộp mật khẩu → thôi bấm lại, chờ tiếp (`nav.sheet_early`). Cú bấm «OK» không còn rơi nhầm sang hộp của
      game khi hộp Apple vừa tự đóng.
  - **Kiểm độc lập 3 vòng → ĐẠT CÓ GHI CHÚ:** vòng 1 (`66d11cf`): không hồi quy nhưng còn lỗ có sẵn C1 (hộp cũ hiện SAU cú bấm «Purchase»
    → tính nhầm đã mua) → sửa; vòng 2: bản sửa C1 sinh hồi quy R1 (mua thật thiếu bằng chứng + nhãn khớp luật âm → «không mua được») → sửa;
    vòng 3: đạt. Test trên `e8a3352`: `test_api_mode` 1128, `--old-shop` 812, `test_ui_steps` 182, 9 bộ khác đạt (0 hỏng).
  - **CÒN MỞ — ưu tiên cho bản kế tiếp:**
    - **R2 (có sẵn từ trước, `1ecda70` cũng vậy):** đã thấy «You're all set» mà một nhãn khớp luật ÂM đứng yên 30 giây và chưa thấy «Purchase
      Successful» của game → vẫn kết luận «không mua được / thất bại» (đơn về nhân viên như chưa mua, máy chạy tiếp → nạp tay là mua đôi).
      Với luật thật của pool HIỆN NAY thì không gặp được: luật âm là chữ tiếng Việt («Đã mua», «Thanh toán thất bại») — màn game + iOS của máy
      nhận đơn là tiếng Anh; luật có sẵn `payment_problem` là hộp Apple báo thiếu tiền. **PHẢI sửa R2 TRƯỚC KHI thêm bất kỳ luật âm tiếng Anh
      nào vào pool trên web** (`purchase_fail` / `package_unavailable`). Hướng sửa: `_store_ok` bật thì mọi kết luận âm đổi thành «không chắc».
    - **Chỗ hở (b) (ghi trong chú thích `_buy_one`):** hộp «Purchase Successful» cũ hiện SAU cú «Sign In» mà Apple từ chối / chưa báo xong /
      cú bấm đó không ăn → vẫn tính đã mua (phải trùng hai sự cố hiếm). Bịt hẳn = chỉ tính đã mua khi đã thấy «You're all set»; đổi lại đơn
      nào không thấy hộp đó sang đối soát — **CHỜ chủ dự án quyết**. Chỗ hở (a): kịch bản không có phương tiện bằng chứng (không bảng mua có
      `confirm`, không trường hợp `shot: store`, không bước chờ hộp mật khẩu) giữ hành vi cũ — kịch bản máy thật có đủ.
    - Máy KHÔNG đặt «Always Require» mật khẩu mà Apple không hiện «You're all set» → đối soát dù đã mua (sai về phía an toàn; máy 04 đang
      «Always Require»).
    - **W3** trang 404 hiện sau cú «Login» ĐẦU (sau email) thì chưa được đăng nhập lại (bước chờ «Password» hỏng → lỗi bước, tính lỗi máy);
      **W4** `app/defaults/groups.json` chưa có 2 luật mới + `repeat` / `repeat_gap` (máy cài mới phải chạy bộ vá); **N4** `steps.js` `ifCases`
      không mang `repeat_gap` khi đổi bước một trường hợp thành nhiều trường hợp; trang lỗi KONAMI hiện SAU khi gửi OTP giữ như cũ (thất bại,
      tính lỗi máy — lượt chuyển dữ liệu có thể đã bị trừ).
    - **Web (việc sau):** nút đối soát «Chưa nạp → trả về xử lý tay» NHẢ TOÀN BỘ tạm giữ ví — đơn nhiều gói mà máy đã mua một phần (đơn 84)
      thì ví trên web lệch với Apple. Cách chốt đúng hiện có: «Đã nạp đủ → hoàn tất đơn» + ô «Máy đã trả» = số tiền máy đã trả THẬT (sau khi
      đã nạp tay / hoàn phần còn lại). Nên thêm cảnh báo ở nút «Chưa nạp» khi lời đối soát mở đầu «Apple ĐÃ báo mua thành công», hoặc cho nhập
      «máy đã trả» ở cả nút đó. Tới 16:30 ngày 23 sổ ví máy 04 CHƯA có dòng chỉnh nào cho đơn 84.
    - **Đang làm (agent, chưa commit):** R2 + W3 + W4 + N4 → kiểm độc lập → cài khi máy rảnh (lần này bộ vá `--dry` phải báo 0).
  - **CHỦ DỰ ÁN CHỐT 2026-12-23 chiều tối (sau khi xem phân tích chặng mua — CHƯA làm, làm ở các bản kế tiếp):**
    1. **«Bịt hẳn»:** chỉ tính «đã nạp» khi ĐÃ THẤY hộp Apple «You're all set» của chính lần mua (`_store_ok`); không thấy → đối soát (bịt chỗ
       hở (b)). Nhật ký: 5/5 lần mua thành công đều có hộp này. Kịch bản không có trường hợp `shot: store` thì không có phương tiện → nêu rõ.
    2. **Đo cách bấm trên hộp hệ thống: MÁY 04, lúc vắng đơn** (chủ dự án báo khung giờ; máy 04 ngừng nhận đơn ~1 giờ): hộp «konami.net» (không
       đăng nhập, không tốn tiền), so thời gian đứng yên trước cú bấm 0,5 / 1,0 / 1,5 giây. Cần tool cho chỉnh `CLICK_DWELL` lúc chạy trước đã.
    3. **Sau đơn đối soát:** Apple ĐÃ báo mua xong VÀ đơn không còn gói nào chưa mua → máy NHẬN ĐƠN TIẾP (đơn vẫn chờ quản trị chốt trên web);
       còn gói chưa mua, hoặc không có xác nhận của Apple → vẫn dừng chờ người (giữ tài khoản khách trên máy để nạp tay phần còn lại).
    4. **Web:** nút đối soát «Chưa nạp» hiện CẢNH BÁO khi Apple đã báo mua xong + có ô «Máy đã trả» để trừ ví đúng số máy đã trả thật.
  - **Phân tích chặng mua (nhật ký máy 04, 19–23/12 — 9 đơn tới chặng mua: 5 xong, 1 hỏng trước khi trả tiền, 3 đối soát):** cả 3 ca đối soát
    đều do thành phần HỆ THỐNG của iOS không phản ứng với cú bấm đã tới đúng chỗ (hộp «Require password for…» 21/12, nút «Purchase» của bảng
    mua 22/12, hộp «You're all set» 23/12). Hộp hệ thống gặp 30 lần, cú bấm ĐẦU bị bỏ qua 5 lần (17%: «konami.net» 3/23, hộp sau mua 2/7);
    nút của game không bị. Khớp số đo cũ ở `hands.py` (WAKE / CLICK_DWELL): iOS bỏ qua cú bấm tới lúc hiệu ứng «trỏ vào nút» còn chạy.
    Thời gian (đơn xong): đăng nhập 159–182 s, vào cửa hàng 112–130 s, mua một gói 131–207 s (kiểm màn hình trước khi bấm ô gói 32–36 s —
    khoảng 10 lần chụp-đọc, bản 22/12 chỉ 8 s; tìm + bấm ô gói 10–61 s; bảng mua + hộp mật khẩu 13–48 s; ô mật khẩu + gõ + «Sign In» ~21 s;
    chờ Apple + bấm «OK» + game báo 33–47 s), mỗi cú bấm ~8 s. **Việc tối ưu đã đề xuất (bên làm tự quyết, qua kiểm độc lập):** hộp
    «konami.net» bấm lại tới 5 lần; gộp ~10 lần chụp-đọc trước khi bấm ô gói thành 3 lần (giữ nguyên điều kiện an toàn, −20 s / gói); nhớ
    trang của từng ô gói để lướt thẳng tới (−20…−50 s với gói ở xa). KHÔNG đổi bước gõ mật khẩu Apple (Enter thay «Sign In» chỉ bớt ~10 s).
  - **CHƯA đo trên iPhone thật (đọc nhật ký ở lần gặp đầu):** luật `in_nav` (thời gian đọc màn thêm trước mỗi bước «vào gói», ảnh mốc
    `login` có bị lỡ không), 7 cú bấm lại có đóng được hộp «You're all set» không, `login_retry`, đường «thiếu bằng chứng → đối soát»; và các
    mục cũ: ô tích «I consent…», «Show Ad Rewards?», bấm LẠI «Purchase», «Xử lý tay».

- **2026-12-23 sáng — trạng thái BUỔI SÁNG (bản tool / máy 04 nay theo mục «chiều» ở trên; phần web + quy trình treo đơn vẫn đúng):**
  - **Máy phụ: tool `1ecda70`** (`VERSION` `v2026.12.19.1-51-g1ecda70`, origin/main = `1ecda70`), máy 04 «Chờ đơn». Đã cài lần lượt `9cf7e74` →
    `e4bb356` → `1ecda70` trong đêm 22→23 (mỗi bản đều qua kiểm độc lập, cài lúc không có đơn; sao lưu `backup-<bản cũ>-<giờ>` trong thư mục cài).
    Dữ liệu kịch bản THẬT của máy phụ (có các bước chủ dự án tự thêm: «Limited Draw», «Sign Players», «You can purchase») đã vá bằng
    `ops/may-phu/ipf_patch_data.py` (10 chỗ, chạy lại 0): «Purpose…» → lướt + tích ô + «Consent»; «Show Ad Rewards?» → «Show» (chủ dự án chốt
    lại 2026-12-23, trước đó dữ liệu ghi «Refusal» / «Don't Show»); «Previous Match Abandoned» → «OK»; bước «Purchase» dạng bảng mua (`money: true`).
  - **Web shop: `610fb99`** (không đổi từ 2026-12-22): đã có `login_hold` + bot Telegram — **chủ dự án CHƯA cài token bot** (`/admin/telegram`);
    chưa có thì đơn treo chỉ hiện cảnh báo đỏ ở trang quản trị. Ảnh công khai cũ CHƯA xoá (`bin/farm-images-private.php --delete-public` chưa chạy).
  - **Từ `e4bb356` máy phụ có «treo đơn sau đăng nhập» + «Xử lý tay»** (chủ dự án chốt: cho người vận hành bấm tay trong app khi treo; AI / dòng
    lệnh vẫn chặn). Quy trình đã dặn chủ dự án: bấm «Tạm dừng» TRƯỚC khi cầm iPhone và chờ app hiện «đã có thao tác tay»; đã tự nạp tay thì
    KHÔNG bấm «Tiếp tục» — vào web bấm «Đã nạp tay → hoàn tất».
  - **Hai đơn thật đầu tiên trên `1ecda70` (2026-12-23, 09:33–09:50 giờ VN) — đã đọc nhật ký máy** (`%LOCALAPPDATA%\iPhoneFarm\app\data\history\
    may-iPhoneFarm-04.jsonl` — đọc qua Remio; chép về laptop bằng `Set-Clipboard` bên máy phụ rồi `Get-Clipboard` bên laptop, bộ nhớ tạm Remio
    đồng bộ hai chiều):
    - **Đơn 81 (job #24, 15.000 Coin) nạp XONG, 551 giây.** Bước bảng mua mới chạy đúng trên iPhone thật: đọc đúng tên gói + giá trên bảng
      App Store, bấm «Purchase» 1 lần → hộp «Sign in with Apple ID» (36 giây). Đủ 5 ảnh mốc (`screenshot` lúc xin OTP, `login`, `game`, `store`,
      `bill`). Ví trên web trừ đúng giá gói.
    - **VẪN CHƯA đo được trên iPhone thật (hộp không hiện / ca không xảy ra ở hai đơn này):** ô tích «I consent…», «Show Ad Rewards?»,
      «Previous Match Abandoned», bấm LẠI «Purchase», treo / tiếp tục / «Xử lý tay». Gặp lần đầu thì đọc nhật ký như trên.
    - **Đơn 82 (job #25, gói Sale) HỎNG khi chưa đăng nhập xong:** gõ email + mật khẩu → bấm «Login» → trang web KONAMI ID hiện «404 — The page
      you requested was not found» (ảnh lỗi trên web), không tới trang OTP → «Không xác định được kết quả đăng nhập sau 45 giây». Chưa mua gì, ví
      không giữ tiền; đúng luật «chưa đăng nhập thì bỏ đơn như thường». Tính 1 lỗi máy (`fault=True`; `Runner.MAX_FAULTS = 2` → thêm MỘT đơn lỗi
      máy liên tiếp nữa là máy 04 tự dừng). Mới gặp 1 lần, nguyên nhân CHƯA rõ: tài khoản game của đơn này chưa từng đăng nhập ở job #19–24; còn
      đường «Log In with Another KONAMI ID» thì job #21–23 đi qua bình thường. Quản trị bấm «hoàn thành» tay đơn 82 sau đó 12 giây (đã báo chủ dự án).
    - **Chủ dự án ĐÃ chốt «đăng nhập lại 1 lần» (xem mục «chiều» ở trên — loại luật `login_retry`).** KHÔNG thêm chữ «404» vào `login_fail`
      (sẽ báo khách sai mật khẩu).
  - **Đơn 78 (Starter Set, 2026-12-22)** — nhật ký máy: bấm ô «50» 13:02:06 → «Tap chữ Purchase» báo OK 13:02:17 → không có hộp mật khẩu; ảnh lỗi:
    bảng mua còn mở, nút còn xanh. Chưa phân định cú bấm không ăn hay bước cũ bấm lệch dòng khác; bước bảng mua mới xử lý cả hai.
  - **Việc nhỏ còn lại cho bản kế tiếp (kiểm độc lập `1ecda70` nêu, không chặn):** bỏ «OK» khỏi danh sách nút đóng của màn nền trắng trong
    «Xử lý tay» (`jobflow.py` ~176) + thêm «Mua|Buy|Thanh toán|Payment» vào `MANUAL_APPLE`; `Journal.set` → `_journal_corrupt` còn ghi nhật ký khi
    giữ `book`; `start_machine` đọc sổ đơn khi giữ khoá chung. Web: thêm câu cảnh báo «đã tự nạp tay thì bấm ‹Đã nạp tay›» ở hộp xác nhận «Tiếp
    tục từ bước…» (web + Telegram); web nhận luật pool `list_start` / `list_end`; máy cũ giữ đơn dù không đủ điều kiện (W-A).

- **2026-12-23: ĐÃ GỘP nhánh «treo đơn sau đăng nhập» vào main (merge commit) — (lúc viết: chưa push; NAY ĐÃ push + đã lên máy phụ, xem mục trên).** Chi tiết hai phần: mục treo đơn ngay dưới + mục «bước «Purchase» của BẢNG MUA» (2026-12-22 tối). Hành vi sau gộp:
  - MỘT vị từ «đã chạm tiền»: `JobFlow.money_touched()`. Đã đăng nhập + chưa tới mốc tiền mà hỏng (vào gói; bảng mua không hiện sau 90 s, giá bảng
    lệch, hộp che, bảng mở sẵn; game / Apple báo lỗi trước cú bấm «Purchase» — `Outcome.premark`; rớt cổng serial) → TREO. Từ mốc trở đi → đối
    soát, không bao giờ treo. Vẫn như cũ, không treo: chưa đăng nhập, «Dừng ngay», gói «1 lần» đã mua, phiên dùng lại sai User ID, kịch bản không
    khai `money` (mốc = bước mua đầu), web cũ / web từ chối treo.
  - `risky` chỉ bật từ mốc: bước trước mốc ném lỗi khi lệnh đã ra cổng KHÔNG còn thành đối soát (web không treo → «thất bại» thường, trước đây là
    đối soát). Đã vào mốc mà ghi sổ / bấm lỗi → như sau mốc.
  - Bảng mua App Store đang mở lúc treo: KHÔNG tắt game, KHÔNG tự đóng bảng; lời treo + trạng thái máy ghi «BẢNG MUA App Store ĐANG MỞ» / «CÓ THỂ…»
    (`SHEET_NOTE`, câu cố định, đứng đầu để không bị cắt ở 300 ký tự). Người vận hành phải tự đóng bảng (✕ trong khung
    «Xử lý tay», hoặc trên iPhone) — quản trị chỉ có Telegram / web thì không gỡ được ca này (chỉ «đã nạp tay» / «huỷ + hoàn»).
  - Trước khi chạy tiếp từ BẤT CỨ bước nào (`_sheet_gate` — kể cả bước «Vào gói», vì bước toạ độ / đóng banner / AI có thể trúng nút «Purchase» khi
    đơn còn tính là chưa chạm tiền): bảng còn mở → treo lại, không gửi lệnh nào xuống máy. Bước «Vào gói» cần hai dấu (chữ «App Store» / nút /
    tấm sáng) để màn chính iPhone, trang nền trắng không chặn nhầm; chặng mua, hoặc lần treo trước đã thấy bảng: một dấu là đủ.
  - «Xử lý tay» (chủ dự án chốt 2026-12-23): máy đang TREO sau đăng nhập có nút «Xử lý tay» trong app cửa sổ — khung ảnh màn hình (bấm = bấm, kéo =
    vuốt, «bấm giữ»), phím Enter / Xoá lùi / Tab / Cách / Esc, gõ chữ — để người vận hành tự gỡ rồi bấm «Tiếp tục từ bước…».
    `gui.Api.machine_manual` (danh sách cho phép ở `_manual_step`; không về màn chính / mở app / tổ hợp phím) → `gui._ManualHold` = chỗ DUY NHẤT nới
    chặn, phân biệt theo NGUỒN: chỉ cửa sổ app (`WEBDEV is None`); AI / MCP / `farm` đi `control.AppHost.acquire / eyes` — không đổi, vẫn chặn cả
    bấm lẫn xem. `Runner.manual_begin` chỉ cho máy đang đứng ở vòng chờ (`login_hold.can_resume`) hoặc đã dừng mà sổ đơn còn «holding»; ON HOLD
    đối soát → chặn mọi nguồn như cũ. Thử bước / Chạy / Setup / Con trỏ trên máy treo vẫn bị chặn. `HoldRequests.open/close/enter/leave`: lệnh tiếp
    tục tới lúc đang thao tác dở thì đơn chờ thao tác xong mới chạy. Nhật ký chỉ ghi LOẠI thao tác (không chữ, phím, toạ độ); lúc đó tắt AI cứu
    bước, lịch sử bước, ảnh bằng chứng. Có thêm «Mở game» (mở app thường, KHÔNG `fresh`); không cho «về màn chính» tuỳ ý (chỉ dẫn ra app khác của
    máy, không cần cho việc gỡ kẹt). Chưa thử trên máy thật / qua Remio.
  - CHỐNG MUA HAI LẦN khi có tay người (kiểm độc lập W1, 2026-12-23):
    - **QUY TRÌNH VẬN HÀNH: bấm «Tạm dừng» TRƯỚC khi cầm máy; đã tự nạp tay thì KHÔNG bấm «Tiếp tục» — vào web bấm «Đã nạp tay → hoàn tất».**
    - màn hình đang có bảng mua App Store (hai dấu: chữ «App Store», nút «Purchase», tấm sáng) → app chỉ nhận cú BẤM ngoài dải nút «Purchase» (dải chạy
      hết màn theo chiều dài chữ nút, rộng = chữ + 40 px mỗi bên — khung chữ + 40 px vẫn hở hai đầu nút thật) để bấm ✕; hộp mật khẩu Apple → chỉ cú
      bấm trúng «Cancel» (tool bấm tâm chữ); còn lại từ chối. `jobflow.manual_gate`, nhìn màn hình mới trước khi làm + lần nữa lúc con trỏ tới nơi.
      CHƯA đo máy thật: chỗ ✕ của bảng xoay dọc, bộ đọc có đọc được «Cancel» không;
    - chỉ thấy tấm sáng của bảng mua mà không đọc ra chữ → từ chối mọi thao tác. Trang nền TRẮNG khác (vd web KONAMI) mà đọc được ≥ 4 dòng chữ, không dấu
      nào của bảng mua / hộp Apple (`MANUAL_APPLE`, không dòng giá) → chỉ bấm được nút đóng (Cancel / Close / Done / OK / Đóng / Huỷ / Xong — tool bấm tâm
      chữ) + «Mở game». Thử trên 10 ảnh thật trang KONAMI (tại chỗ, không vào repo): cả 10 bấm được «Cancel» / «Hủy»; ảnh bảng mua đơn 78 vẫn theo luật bảng mua; hộp mật khẩu đọc hụt tiêu đề vẫn nhận ra bằng «Password» + «Sign In» + «Cancel»;
    - THỨ TỰ KHOÁ của app ghi ở `runner.HoldRequests` (MGR.lock → Claims.lock → Runner.lock → khoá lá; `book` → khoá lá; hai khoá đó không giữ cùng lúc;
      không ghi nhật ký / gọi web khi đang giữ) — sửa runner / jobflow / gui thì giữ đúng; `test_api_mode` ghi lại cặp khoá thật để bắt chiều ngược;
    - cờ gắn với đơn, xoá khi đơn kết thúc; xét dưới MỘT khoá (`HoldRequests.book`) với chỗ đặt cờ: lần cuối ngay trước bước đầu tiên (`_hold_go`,
      `_start_gate`). Tạm dừng rơi vào lúc máy đang nhận lệnh → treo lại, lệnh coi như đã dùng. Tạm dừng SAU khi bước đầu đã chạy thì máy làm nốt đơn;
    - cờ `manual` trong bản ghi treo (sổ đơn, ghi TRƯỚC khi thao tác): có thao tác tay qua app, hoặc máy đã «Tạm dừng» trong lần treo → lệnh tiếp tục
      từ web / Telegram KHÔNG được xác nhận, không chạy (app hiện «có lệnh tiếp tục từ xa đang chờ…», lệnh tự hết hạn); chỉ người ở app tích
      «CHƯA tự mua gói bằng tay» mới chạy tiếp — đòi ở MỌI bước, vì lối nào cũng đi tới chặng mua;
    - CÒN HỞ: mua tay trên chính iPhone mà KHÔNG bấm «Tạm dừng» / «Xử lý tay» thì tool không biết → lệnh từ xa vẫn chạy và mua lần nữa. Quy trình:
      cầm iPhone thì bấm «Tạm dừng» trước; đã mua tay → web «Đã nạp tay → hoàn tất». Ý chưa làm: so số coin trên màn trước / sau khi treo — cần chữ
      và chỗ số coin đo trên máy thật.
  - `gateway.GatewayError.kind` = chỗ DUY NHẤT diễn giải lỗi web nạp (danh sách mã thật ở `WEB_ERRORS`): chỉ JSON đúng cặp HTTP + mã (`404 job_not_found`,
    `403 job_other_install`, `409 conflict`) mới là «đơn không còn của máy»; trang HTML / JSON lạ / 5xx = mất mạng → giữ trạng thái, thử lại (tiến độ, OTP,
    tạm dừng chờ khách, treo, ảnh, kết quả, pool). Web thêm mã lỗi mới thì phải thêm vào `WEB_ERRORS`. 409 `holding` (`JobHolding`) không bao giờ dẫn tới bước kết thúc: máy quay lại vòng treo.
  - Sổ đơn không ghi được lúc treo → giữ treo trong bộ nhớ (`w["hold_mem"]`), báo một lần; tắt app lúc đó thì web trả lại job kèm `hold` (coi như ĐÃ có
    thao tác tay).
  - Bản ghi treo có iPhone (UDID, chỉ ở sổ đơn trên máy) + cổng board: app mở lại / máy đổi tên vẫn bị nhận ra (`Runner.customers` → mọi chặn).
  - Lối «Mở lại game (không đăng nhập lại)» đứng đầu danh sách «tiếp tục từ bước» — SAU cờ dữ liệu `orders.hold_relaunch`, mặc định TẮT: CHƯA ĐO game
    mở lại (không `fresh`) có còn ở tài khoản của khách không. Đo được thì đặt `"hold_relaunch": true` trong khối `orders` của kịch bản (chưa có
    nút trên giao diện). Kịch bản phải có bước mở app + chờ màn tiêu đề ở đầu chặng Đăng nhập.
  - Apple ID của máy không trả được mà báo TRƯỚC mốc: đơn treo (giữ phiên khách), nhưng quản trị kết thúc đơn đó rồi thì máy đăng xuất và DỪNG như bản cũ
    (cờ `halt` trong bản ghi treo; tiếp tục mà mua được, hoặc qua được chỗ đó rồi hỏng vì lỗi khác, thì bỏ). Lỗi do game báo → nhận đơn mới bình thường.
  - Đơn treo nhận lại sau khởi động lại: kiểm cấu hình (`_check_config`: ví Apple, luật pool, mốc tiền) trước khi vào chặng mua; thiếu → treo lại.
  - CHƯA đo máy thật: treo / tiếp tục đơn thật; hộp / bảng nào làm `_sheet_seen` nhìn nhầm; đóng bảng bằng tay rồi tiếp tục «Mua 1»; game còn giữ
    phiên sau khi treo lâu. Test: `test_api_mode` «Bảng mua App Store × kẹt sau đăng nhập», phần 48 (treo), phần 49 (mốc tiền).

- **2026-12-22: TOOL «kẹt sau đăng nhập → TREO đơn, tiếp tục từ bước…» (web đã lên thật — FARM-TOOL.md §4.3 của shop; CHƯA thử máy thật,
  CHƯA lên máy phụ).** Chủ dự án chốt: đã đăng nhập thành công mà lỗi thì treo (không huỷ), web báo Telegram cho quản trị xử lý tay; chưa đăng
  nhập thì như cũ; đã chạm tiền thì như cũ (ON HOLD đối soát, không bao giờ tiếp tục từ xa).
  - Hợp đồng: `caps` của claim có `hold`; chỉ treo khi web báo tính năng `login_hold`. `POST jobs/{id}/hold {run, step, steps, message}` ·
    `GET jobs/{id}` mỗi `JobFlow.HOLD_POLL` = 6 s (không dùng claim để hỏi) · `job.hold.command {step, token}` → `POST …/hold/ack {run, token}` ·
    người vận hành bấm trong app → `POST …/hold/resume {run, step}` trước khi chạy · job `done` / `failed` (quản trị «đã nạp tay» / «huỷ + hoàn»)
    → bước kết thúc (đăng xuất) rồi nhận đơn mới. `gateway.Gateway.hold / hold_ack / hold_resume`.
  - Điều kiện treo (`JobFlow._can_hold`): web có `login_hold` + job có `run` + đã báo `logged_in` + `not money_touched()` (MỘT vị từ =
    `_marked or risky or bought` — mốc tiền do chặng mua đặt, treo không tự định nghĩa lại). Chỗ treo: kết quả «lỗi máy» (`failed` + `fault`,
    không `halt` / `reason` / `setup`), mọi lần mua hỏng TRƯỚC mốc tiền (`premark`), hoặc lỗi bất ngờ ở chặng sau đăng nhập (`_after_login`). Luật cũ THẮNG: Dừng ngay (Aborted), web đóng đơn /
    lần chạy khác, phiên dùng lại sai User ID (`hold_at = False`), gói «1 lần» đã mua, đã chạm tiền. Web từ chối (`not_logged_in` / `hold_unavailable` / 422…) → như cũ; `purchase_touched` → ĐỐI SOÁT.
  - Danh sách bước gửi web (`_hold_points` / `hold_label`): mọi bước «Vào gói» + lối vào chặng mua «Mua 1» (= bắt đầu mua như sau khi vào xong
    danh sách gói). Nhãn = «<chặng> <số>. <mô tả bước>» từ `stepexec.observed_what(bước, {})` — KHÔNG thế biến, không chữ màn hình, ≤ 120 ký
    tự, lọc như `PushEvents::plainText`. Lời treo cố định («Kẹt sau đăng nhập ở bước «…» — <loại lỗi>»), lý do chi tiết chỉ ở nhật ký máy.
  - Vòng treo (`_hold_wait`): nhịp tim vẫn chạy (job trong `active`), không nhận đơn khác, không đụng máy; mã bị từ chối (bad_token /
    command_expired / not_holding…) → không chạy, vẫn treo, không gửi lại mã đó; mất mạng → vẫn treo; job không treo mà còn giao cho máy → treo
    lại; chạy tiếp giữ nguyên JobFlow (nhật ký, số thứ tự ảnh, bộ đếm); bước lại hỏng → treo lại. Kịch bản đổi kể từ lúc treo (dấu nội dung
    `sig` khác / nhãn không còn) → xác nhận lệnh rồi TREO LẠI với danh sách mới + lời «Kịch bản đã đổi…». Treo / quản trị kết thúc không tính
    vào «lỗi liên tiếp».
  - Bền qua khởi động lại: sổ đơn (`api_state.json`) phase **`holding`** + `hold` {job, run, at, step, steps, sig, seq, state, ack…} (không mật
    khẩu / OTP / tài khoản). Dừng (êm hoặc ngay) lúc treo → máy dừng GIỮ (`w["hold"]`), không đăng xuất. Mở lại app: `Runner.hold_reason` /
    `customers()` đọc sổ → máy vẫn bị giữ (AI / CLI / kịch bản khác không chạy lên; «Đã kiểm tra xong» không gỡ). Chạy lại kịch bản nhận đơn:
    `_held_check` hỏi `GET jobs/{id}` TRƯỚC (bỏ kiểm ngôn ngữ / bàn phím / đăng xuất / board — đều đụng máy) → còn giao cho máy thì claim nhận
    lại (resumed + `hold`) → vòng chờ, KHÔNG tự chạy tiếp (mã xác nhận dở bị bỏ, job hết treo thì treo lại); đã kết thúc → đăng xuất rồi như thường.
    `Runner.status()` có máy treo của sổ đơn (kèm nhóm / kịch bản nhận đơn đã giữ nó) → app hiện «Chạy lại» đúng kịch bản đó. Mở lại app thì
    KHÔNG tự chạy lại: người vận hành phải bấm Chạy lại — tới lúc đó lệnh của quản trị chờ (hết hạn sau 15 phút, quản trị ra lệnh lại được).
    Job treo vừa kết thúc giữa lúc hỏi và lúc xin việc (web giao đơn MỚI) → đăng xuất trước; không được thì báo đơn mới «thất bại» (chưa đụng gì).
    Job treo của POOL KHÁC (máy chạy kịch bản nhận đơn của pool khác) → không báo đối soát (= bằng chứng mua, web hết treo): máy dừng giữ.
  - App: trang Theo dõi + bộ nút của máy (Thiết bị / nhóm / kịch bản) hiện «⚠ Kẹt sau đăng nhập — chờ quản trị» + ô chọn «Tiếp tục từ bước…»
    + nút (`Api.machine_hold_resume` — chỉ app cửa sổ, không có ở chế độ web / MCP / CLI). `farm status` thêm dòng «KẸT SAU ĐĂNG NHẬP — đơn …».
    Không thêm lệnh `farm` / MCP để tiếp tục (AI gọi được dòng lệnh — quyết định tiếp tục là của người).
  - Test: `test_api_mode` phần 48 (fake_shop có đủ hold / ack / resume / hold.command / 409 holding / admin_hold_resume / done / cancel; tính năng
    bật riêng `fake_shop.LOGIN_HOLD`).
  - CHƯA đo trên máy thật: treo / tiếp tục với kịch bản eFootball thật; màn hình sau khi quản trị xử lý tay rồi «tiếp tục từ bước» có khớp bước
    không; thời gian treo dài (game tự đăng xuất / mất phiên sau nhiều giờ?).

- **2026-12-21: fix OTP — trang mã KONAMI CUỘN sau khi gõ làm hỏng 2 đơn thật (CHƯA commit, CHƯA thử máy thật).** Bằng chứng: gõ mã xong bàn
  phím iOS còn mở, Safari cuộn trang → tiêu đề «Two-Step Verification» (luật `need_otp`) khuất, toạ độ ô mã (366,690) rơi vào thanh phụ bàn
  phím. Đơn A (job 12): mã 1 sai → mã 2 tới → `_at_otp()` sai → không dọn ô, bước chờ tiêu đề hết giờ → hỏng, mã 2 không được gõ. Đơn B
  (job 13): mã 5 số → bong bóng «Fill out this field» (mã chưa tới KONAMI) → «Không xác định được kết quả» → hỏng.
  Sửa ở `jobflow.py` (không ở dữ liệu kịch bản — máy phụ giữ kịch bản riêng):
  - `_otp_here`: còn ở trang mã = luật `need_otp` khớp HOẶC màn hình còn ≥ 80% các từ của mốc `_otp_mark` (trang mã chụp NGAY SAU khi gõ,
    trước Enter, sau khi màn hình đứng yên — đúng trạng thái cuộn của bằng chứng); thấy luật kết quả khác (đăng nhập được / sai / từ chối /
    hết phiên) thì không. Thay `_at_otp`. Mốc «game trả lời» (`before`) vẫn chụp trước khi gõ, nay chờ màn hình đứng yên trước khi chụp.
  - `_otp_restore` (mỗi lần gõ LẠI, kịch bản có bước trước bước gõ): chắc là trang mã → bấm «Done» của bàn phím iOS (`KB_DONE` = `Done|Xong`,
    chữ của iOS) → vuốt trang về đầu (≤ 3 lần) tới khi `need_otp` khớp, bàn phím đóng → mới chạy lại các bước «Nhập OTP» như lần đầu. Không
    đưa về được → không chạy bước, không xoá / gõ gì (lỗi máy).
  - `_clear_otp(walk)`: sau bước bấm ô, xoá lùi đủ lần tại chỗ → (chỉ khi bước gõ `{{otp}}` gõ từng ký tự, `gap` > 0 = trang «mỗi số một
    ô») Tab tới ô cuối có thể còn số → xoá lùi đủ lần: sạch 6 ô dù trang đặt con trỏ ở ô đầu hay ô trống đầu tiên. Số ô cần dọn do thứ ĐÃ
    gõ quyết định (mã dài nhất đã gõ trên trang; pool khai `digits` thì không quá số đó), KHÔNG theo mã sắp gõ — kiểm độc lập bắt được: mã
    sai «999999» rồi mã «12345» mà chỉ dọn 5 ô thì KONAMI nhận «123459». Kịch bản chỉ có bước gõ: xoá lùi tại chỗ như cũ.
  - `_otp_clean`: dọn xong NHÌN LẠI. Mốc «ô trống» (`_otp_blank`, lần gõ đầu trên trang: GIAO của HAI lần đọc — chỉ chữ số có ở cả hai
    lần; kiểm lần 4 bắt được bản lấy HỢP: giờ đọc lệch «9 41» / số ma «9» lúc lấy mốc che số «9» còn trong ô → «654329») và lần kiểm dùng
    CÙNG MỘT hàm đọc `_box_digits`: mọi TỪ chỉ gồm chữ số sau khi gọt ký tự VIỀN ô dính ở hai đầu («9.», «|9», «[9]» → «9»; «6-digit»,
    giờ «10:05», pin «85%» không tính; mốc chỉ được che số trên dòng CÓ CHỮ CÁI — số trên dòng chỉ có số, như dãy ô hay giờ đọc lệch
    «9 41», không bao giờ được che; không có vị trí dòng thì số một chữ số không bao giờ được che — kiểm lần 4 bắt được: đọc sai GIỐNG
    NHAU ở mọi lần lúc lấy mốc thì lấy GIAO cũng không lọc được); có vị trí dòng thì bỏ các dòng cùng HÀNG với
    dòng GIỜ của thanh trạng thái (dòng «hh:mm» ở 8% trên cùng ảnh) — không thấy dòng giờ thì không bỏ gì; không có vị trí dòng thì xét
    mọi cụm chữ số cả màn hình (an toàn). Chỉ coi là SẠCH khi HAI lần đọc LIỀN NHAU đều không thừa số nào so với mốc cùng cách đọc (đọc tối
    đa 4 lần) — số ma một lần vẫn qua, số trong ô lúc thấy lúc hụt thì bị chặn. Không đạt → KHÔNG gõ, dừng đơn (lỗi máy). Quyết định của
    người điều phối: ưu tiên không gửi mã lạ hơn là tránh đơn dừng. (Kiểm độc lập lần 3 bắt được bản trước gộp mốc với bản đọc cả màn
    hình: pin «9» che số «9» còn trong ô → KONAMI nhận «654329».)
  - `_otp_here` coi luật `otp_wrong` khớp cũng là đang ở trang mã (bố cục sau khi báo sai có thể lệch xa mốc).
  - `pool.otp.digits` (web mới; 0/thiếu = không ràng buộc; lần xin mã trả `otp.digits` thì theo đó): mã khách đưa (bỏ khoảng trắng) không
    đúng số chữ số → KHÔNG gõ, nhật ký ghi rõ, xin mã mới lý do `wrong` + lời nhắn cho khách, không tính `unaccepted` (không phải lỗi máy).
  - Test: `test_api_mode` phần 42 (22 kiểm tra) — máy giả trang KONAMI (6 ô, bàn phím, cuộn khi bấm ô / khi gõ số đầu, hai kiểu chuyển ô,
    trang không lùi ô, bố cục lệch sau khi báo sai, thanh trạng thái giờ / pin đổi số, bộ đọc chập chờn) tái hiện đúng 2 đơn (jobflow ở
    `HEAD` trước bản sửa: 21/22 ✗, lời lỗi đúng như đơn thật), mã sai 6 số rồi mã ngắn hơn, dọn không sạch thì không gõ (kể cả khi có giờ /
    pin / chập chờn), giờ / pin / chập chờn không chặn nhầm, mã sai độ dài khi pool khai 6 số (+ lời nhắn cho khách), mã có khoảng
    trắng, hết lượt do khách, màn lạ thì không đụng gì. Máy giả ô mã thường: Tab làm mất con trỏ (bắt lỗi Tab ra khỏi ô một ô nhập).
  - `app/defaults/groups.json` KHÔNG đổi: khối `rules` ở đó là luật luôn bật (bấm), luật `need_otp` nằm ở pool trên web; thêm chữ của trang
    đang cuộn vào bước chờ tiêu đề lại làm cú bấm toạ độ chạy trên trang cuộn.

- **2026-12-21: đợt «trang đơn + chờ khách + thông báo hệ thống» ĐÃ LÊN THẬT (tool `9aeb701` trên máy phụ; shop `b42309e` = PR #134).**
  Shop: sao lưu DB + `.env` vào `/root/backups/shopgame-20261221-044654-*`; 3 migration `2026_12_20_*` áp ngay sau khi đổi code; PHP-FPM 84
  nạp lại; khối nginx `location = /push-sw.js` thêm vào tệp rewrite của site (bản cũ cũng sao lưu ở `/root/backups/`); khoá VAPID tạo bằng
  `bin/push-keygen.php` (subject lấy «Email hỗ trợ»). Cron `farm.waits` (60 s) + `push.send` (15 s) có mặt và bật. Cloudflare ghi đè
  `Cache-Control` của `/push-sw.js` thành 4 giờ — chấp nhận được (trình duyệt tự kiểm bản service worker mới tối đa mỗi 24 giờ).
  **Chạy thử đầu-cuối trên máy thật** (tài khoản THỬ `farm-test-iphone06@example.com` = khách id 19, cộng 300.000đ qua sổ cái loại `adjust`
  ghi chú «TEST»; tài khoản game GIẢ `@example.com`; iPhone 06 của laptop làm «khách», máy 04 của máy phụ nhận đơn):
  - Web app «Thêm vào MH chính» trên iOS 16.7 → bấm «Bật thông báo» → hộp xin quyền của iOS → Allow → đăng ký `web.push.apple.com` lưu.
    Web app KHÔNG dùng chung đăng nhập với Safari (khách phải đăng nhập lại một lần trong web app).
  - Thông báo hệ thống HIỆN THẬT ở màn khoá / trung tâm thông báo («Đơn đã huỷ và hoàn tiền về số dư», «Sai tên đăng nhập hoặc mật khẩu…»),
    ~10 giây sau sự kiện. (Chuột Bluetooth không bấm mở được thông báo ở màn khoá — giới hạn iOS, phần «chạm mở đúng trang» do flow kiểm.)
  - Đơn NG2612218EAA1 (100 Coin): máy 04 nhận → bấm «Login» KONAMI qua được → game báo sai → `paused/bad_login` (hạn 2 giờ) → khách sửa
    tài khoản → `farm_account_edits` 1 dòng, job `run` 2 → máy chạy lại → `bad_login` lần 2 → khách «Huỷ đơn» → `cancelled/refunded`,
    `end_reason = customer`, sổ cái đúng MỘT bút toán `refund` +40.000đ, KHÔNG có push (khách tự huỷ). Ví Apple của máy không bị đụng
    (`wallet_state = none`, `purchase_touched = 0`). Đơn NG26122123236 (Starter Set) bị máy TỪ CHỐI đúng luật vì gói chưa khai giá USD
    → admin huỷ + hoàn (push «đã huỷ + hoàn» tới iPhone). Tài khoản thử + 2 đơn thử để lại trên shop thật (không xoá: có bút toán).
  - Game `goi-in-game-ios`: chỉ gói «100 Coin» có giá USD (`tool_meta.prices.USD`); các gói khác máy không nhận cho tới khi khai giá.
  - Tool điều khiển web SHOP bằng chuột Bluetooth hay hỏng «con trỏ không tới được» ở thẻ / nút có hiệu ứng rê chuột (thẻ nhô lên, nút đổi
    nền) và dòng chữ chạy ở trang chủ — không ảnh hưởng đơn thật (máy nạp không thao tác trên web shop), nhưng là cùng họ lỗi với nút
    «Login» đổi màu (xem mục dưới).
  - Máy phụ lại mất iPhone qua USB lần 4 khi cài bản mới: lần này khởi động lại app Apple Devices KHÔNG đủ; phải `pnputil /restart-device`
    các `USB\VID_05AC&PID_12A8\…` bằng quyền quản trị (UAC bấm qua Remio) rồi `farm rescan`.
  - Laptop: gọi `farm.bat` KHÔNG kèm đường dẫn đầy đủ là chạy vào BẢN CÀI CŨ (`%LOCALAPPDATA%\iPhoneFarm`, gán 06 sai) — tiến trình MCP cũ
    của nó còn giữ cổng COM của board 06. Luôn gọi `C:\orca\Remote-Device\farm.bat`.

- **Bước «bấm chữ» hỏng oan «thứ cần bấm không còn ở đó» (đơn thật 2026-12-20, nút «Login» trang e-mail KONAMI; CHƯA commit / CHƯA thử máy
  thật).** Bằng chứng (img.png + ref.png của lần hỏng): viền con trỏ nằm ĐÚNG trên chữ «Login», iOS tô CẢ nút đỏ sẫm → hồng nhạt, chữ trắng →
  xám (lệch ~150 mức xám; `same_around` chỉ chịu ≤ 30) → ảnh đưa cho hàm kiểm là ảnh nguyên có viền con trỏ đè lên chữ (hoặc nút nhạt màu vá
  mẩu ảnh nền đỏ) → bộ đọc chữ hụt ở MỌI lần kiểm lúc con trỏ còn trên nút. Hai lớp «nhìn lại tại chỗ» (`Nav._relook`) / «cất con trỏ, đưa
  lại» (`stepexec._seen_again`, `VANISH_*`) làm trước đó đã BỎ (giả thuyết «đọc hụt thoáng qua» bị bằng chứng bác).
  - **Bản đầu (`_hover_clear`, 2026-12-20) có LỖ AN TOÀN — đã BỎ hẳn (2026-12-21).** Kiểm độc lập tái hiện qua `tap_at` thật: 12/12 lần bấm
    vào nút KHÁC. Hai lỗi gốc: (1) so MỘT tỉ lệ «nét chữ trùng ±1 px» trên CẢ nhãn (≥ 95%) — một ký tự khác chỉ là vài % nét chữ của nhãn dài
    («Resend 59s→58s» 99%, «account 1→7» 97–98%, «Buy 10→16 Packs», «Level 18→19», «Code 1234→1284» đều qua); (2) rồi kiểm lại bằng hàm
    kiểm trên ảnh lấy vùng nút từ ẢNH NỀN — đọc chữ CŨ, nên không chứng minh gì về màn hình hiện tại: phép so tỉ lệ là cửa duy nhất.
  - **Cách mới (`Nav._tap_at` → `hover_park`; chỉ khi hàm kiểm báo «không còn», NGOÀI giai đoạn MUA):** (0) `_hover_block(ảnh nền, ảnh hiện
    tại)`: mảng đổi chứa con trỏ + đích có HÌNH một nút đổi màu (khối đặc ≤ `Eyes.HOVER_MAX`, quanh nút phần đổi ≤ 3% dải lề D — tỉ lệ diện
    tích) — không chứng minh gì về NỘI DUNG nút, nhưng KẾT QUẢ của nó được dùng tiếp: khung nút là chỗ tính hướng / quãng đưa con trỏ ra và là
    vùng `_hover_still` so với ảnh nền, mảng là lòng nút `_hover_same` so từng ô; (1) đưa con trỏ RA HẲN khỏi nút (theo trục, phía «trống
    nhất» của ảnh nền (`busy`), hoà thì phía gần nhất; lệnh = 1,2 × quãng cần theo tỉ lệ
    đã học, chia nhịp ≤ CAP), xác nhận bằng chuyển động (`_match`, như mọi nhịp) rằng con trỏ đã ra ngoài khung nút nới lề D, chụp ảnh `away`:
    nút phải trở lại Y HỆT ảnh nền (`_hover_still`: không ô cạnh D/2 nào khác quá 0,001·D² điểm ảnh) VÀ chính hàm kiểm của cú bấm phải thấy
    thứ cần bấm trên `away` — ảnh HIỆN TẠI, nguyên vẹn, không vá gì; (2) quay lại bằng đúng các nhịp đó đảo dấu, xác nhận con trỏ về trong ±tol
    của đích (`_match`), chụp `back`; `_hover_same(away, back)` so TỪNG Ô cạnh D/2 ngoài hình tròn quanh con trỏ (0,45·D·POINTER_MAX + 3 +
    0,12·D) trên bản đồ «độ đậm nét chữ» tính riêng mỗi ảnh (0 = màu nền nút, 1 = màu chữ — đổi màu / đảo sáng tối / đang chuyển màu đều giữ
    nguyên bản đồ này): mọi ô lệch ≤ 0,001·D² điểm (1 ở D=38), nét chữ thấy được ≥ 0,05·D², nền phẳng; (3) đủ hết mới bấm — MỘT lần, con trỏ
    đang ở đích. Thiếu bất cứ gì → không bấm, lý do `VANISHED (…)` ghi cụ thể bước trượt (stepexec không đưa lại). Giai đoạn MUA (`careful` =
    `nav.buying` hoặc `careful_ocr`, như `stepexec.money`) KHÔNG xét — và giai đoạn «Sau khi mua» (`jobflow`, giữa hai lần mua khi qty > 1)
    nay cũng chạy trong `careful_ocr` (trước đây nằm ngoài). Hệ quả phụ của việc đó (kiểm lần 2: W4 — đã đọc lại code): ở «Sau khi mua»
    cũng không còn đường đọc chữ nhanh (`ocr.quick_find`), không đưa lại con trỏ khi mất dấu, chờ / vuốt theo cách cũ (`stepexec.money`:
    ngủ cố định thay vì chờ màn hình đứng yên, điểm đầu cú vuốt qua phép thử đi–về); KHÔNG hỏi AI sớm và KHÔNG chạy luật luôn bật TRONG LÚC
    CHỜ (`AiWatch.due` trả False khi `money`) — còn SAU khi bước đã hỏng, `retry_with_rules` (qua `run_steps`) vẫn gọi `apply_rules` /
    `ai_rescue`, hai hàm này chỉ chặn `nav.buying`, không xét `careful`; không
    dùng đường tắt màn hình ngang (`Eyes`: máy báo ngang + khung ngang = thẳng — `careful` thì vẫn đoán chiều bằng chữ); `_tap_at` không làm
    mới ảnh nền tại chỗ khi màn hình đổi (`hidden` / `stale` đều gác `not careful`) — chậm hơn, có thể hỏng nhiều hơn ở bước đóng hộp «nạp
    thành công». Chỉ ảnh hưởng TỈ LỆ THÀNH CÔNG: hỏng ở đó thì đơn thành «đối soát», không mất tiền, không bấm sai.
  - **Chứng minh được:** ngoài hình tròn quanh con trỏ, nút ở lúc bấm (`back`) có cùng từng nét chữ với nút ở ảnh `away` (vết khác ≥ 2 điểm
    ảnh trong một ô cạnh D/2 → trượt); nút ở `away` y hệt lúc tìm thấy và qua chính hàm kiểm trên ảnh hiện tại; việc đổi màu là DO con trỏ
    (rời ra → về màu cũ, quay lại → đổi) — nút khác màu cùng chữ trượt ở `_hover_still`. **Chưa chứng minh (rủi ro còn lại):** (a) phần nút
    nằm DƯỚI con trỏ ở ảnh `back` chỉ được thấy ở ảnh `away` (~1–2 s trước) — nếu ĐÚNG phần đó đổi trong 1–2 s ấy mà mọi chỗ khác giữ nguyên
    thì vẫn BẤM: chưa chứng minh và CHƯA có test (test «ký tự đổi dưới con trỏ» đổi TRƯỚC khi con trỏ tới); đường bấm thường từ trước tới nay
    vá chỗ con trỏ bằng ảnh NỀN, cũ hơn nhiều — rủi ro này không lớn hơn; (b) mức tách đo trên chữ Hershey của OpenCV, chưa có ca «sai» nào bằng
    phông thật của iOS; chữ nét 1 px (cỡ 0,7) «phẩy → chấm» chỉ còn 2–4 điểm, 0 khi ảnh mờ — khác biệt cỡ 1 điểm ảnh thì phép so trong 1–2 s
    đó không thấy; (c) bằng chứng thật chỉ có MỘT cặp ảnh (nửa cỡ JPEG), bộ dò con trỏ không tìm ra con trỏ trên cặp ảnh đó — số đo trên ảnh
    thật là với tâm con trỏ đặt TAY, cặp ảnh thật chưa từng đi qua bộ dò con trỏ; (d) các lần chạy «cỡ con trỏ có viền» của test chỉ nới
    hình tròn bỏ đi — KHÔNG vẽ viền lên ảnh giả, không bật `use_ring` / `RING_HUE` (viền giả trong nút nhạt màu bộ dò không bám được): chưa
    phải cấu hình viền thật; (e) phụ thuộc `use_ring`: máy có viền mà chạy cỡ con trỏ thường (POINTER_MAX 1,5) chỉ chịu tâm con trỏ đo lệch
    ±3 px (cỡ viền 1,75: ±6 px) — lệch hơn thì trượt (không bấm, không bấm sai); (f) giai đoạn Đăng nhập / OTP / Vào danh sách gói / Kết thúc
    đơn vẫn dùng đường nới này (không chạm tiền — chủ dự án quyết có muốn chặt hơn không), kể cả «Kết thúc đơn» chạy sau khi «Sau khi mua»
    của gói cuối hỏng (lỗi đó được bỏ qua ở gói cuối); (g) (kiểm lần 2: W1) nút CÙNG CHỮ mà KHÁC MÀU được thay vào ĐÚNG GIỮA ảnh `away` và
    `back` → vẫn BẤM: ở `back` nút nào cũng đang nhạt màu dưới con trỏ, `_hover_same` so nét chữ (không xét màu) — đường bấm thường (hàm kiểm
    thấy ngay) cũng chưa bao giờ xét màu. So màu `back` với `away` là SAI (ở `back` nút nhạt màu là đúng); so màu nút đang rê ở ảnh trước khi
    đưa ra (`img`) với `back` thì có thể, nhưng `img` có thể chụp lúc nút đang chuyển màu (CSS transition) → hỏng oan, và nút mới có màu rê
    trùng màu cũ thì vẫn lọt — chưa làm. Test ghim hành vi hiện tại (bấm) để thấy ngay nếu đổi; (h) (kiểm lần 2: W2) «quanh nút không gì
    khác đổi» là tỉ lệ DIỆN TÍCH ≤ `HOVER_BAND` (3% dải lề D quanh nút) → một ký hiệu nhỏ mới hiện sát ngoài nút trong 1–2 s đó vẫn lọt, máy
    vẫn BẤM — thứ được bấm vẫn là chính nút đã kiểm (nút không đổi nét chữ); test ghim hành vi hiện tại.
  - **Số đo:** ĐÚNG (chỉ đổi màu) ô xấu nhất 0 trên ảnh thật, 0–1 trên ảnh dựng (nguyên / mờ / JPEG q40–70 / thu nửa rồi phóng; nét chữ thấy
    được 102–149 điểm ở D=38, ngưỡng 72); SAI (một ký tự khác ngoài con trỏ, chữ Hershey cỡ 1,2 nét 3) 5 cặp trên ≥ 117, «1,000→1.000» 9–17,
    ký tự đổi sát mép con trỏ 10–18, chữ dời 3–8 px ≥ 47; chữ cỡ 1,0 nét 2: thấp nhất 6; ngưỡng ≈ 1 (D=38) → ĐÚNG ≤ 1 < 2 ≤ SAI (trừ giới hạn
    (b)). Ký tự đổi nằm GỌN dưới con trỏ: 0 (không thấy) — phần đó do ảnh `away` gánh. Quét giả lập: 120/120 lần bấm được (3 kiểu nút × 2 cỡ
    con trỏ × 2 tỉ lệ chuột × 10 hướng nhích). Test mới chạy trên bản T3 cũ (ghép lại cửa `_hover_clear` vào một bản sao trong scratchpad, không
    phải checkout): 5 kiểm trượt (nút khác một ký tự: 10/10 bấm sai ở cả hai thời điểm đổi; ký tự đổi dưới con trỏ; nút khác màu; chữ dời).
    Script tái hiện của người kiểm (`e2e_swap.py`): nay 0/12 lần bấm; các script gọi `_hover_clear` (`dilute.py`, `neg_hover.py`,
    `real_hover2.py`, `real_blob.py`) sẽ lỗi vì hàm đã bỏ — đổi sang `_hover_same` / `_hover_still`.
  - Test: `test_nav` 3c (Nav thật, ảnh dựng từ màu đo được; bộ đọc chữ giả ĐỌC ẢNH): ca đúng (6/6 hướng nhích, nút dài, cỡ viền), 9 cặp nhãn
    dài đổi một ký tự xa con trỏ (hai cỡ con trỏ, con trỏ ở đầu / cuối nhãn), chữ dời 3–8 px, các ca không kết luận; qua `tap_at` từ đầu tới
    cuối: 5 cặp ở trên × 2 cỡ con trỏ × (đổi TRƯỚC khi con trỏ tới / đổi ĐÚNG GIỮA ảnh `away` và `back`) → không bấm (+ đối chứng không đổi →
    bấm), ký tự đổi gọn dưới con trỏ → không bấm, nút khác màu cùng chữ → không bấm, chữ dời → không bấm, careful_ocr / buying → không xét;
    GHIM rủi ro còn lại (g)/(h): nút cùng chữ khác màu thay vào giữa `away` và `back` → bấm (12/12: 3 hướng nhích × 2 cỡ con trỏ × màu rê
    khác / trùng), ký hiệu 9×17 px mới hiện sát ngoài nút giữa `away` và `back` → bấm (6/6).
    `test_api_mode`: FakeNav theo đúng hợp đồng (rời nút rồi kiểm); «Sau khi mua» chạy trong careful_ocr (đơn qty 2, gián điệp đo
    `stepexec.money` ở từng giai đoạn); sổ đơn không ghi được → lịch sử `unlogged` + nhãn trang Theo dõi (chạy `monResult` bằng node); sổ bị
    khoá lúc từ chối chạy lại / lúc nhận đơn / lúc «Chạy lại» đơn dở `purchasing` (vòng nhận đơn thật) → lời nêu tệp sổ, không gửi, máy
    giữ. Kết quả (2026-12-21, cây cuối): test_nav 327/327, test_api_mode 593/593, `--old-shop` 497/497 (phần 41 — nơi có các kiểm sổ đơn — bỏ ở chế độ đó), test_ui_steps 171, test_mcp 207,
    test_groups 189, test_notify 68 (đạt hết). Chưa chạy lại ở đợt sửa này (số của lần trước): test_iphonesetup 127, test_pointerfix 36,
    test_presence 123.
  - Rủi ro chỉ máy thật trả lời được (mọi cái dưới đây hỏng thì KHÔNG bấm — đơn hỏng như trước, không bấm sai): theo hình học của ảnh lỗi,
    hai phía dọc theo cạnh ngắn của nút là ô nhập e-mail (cách nút ~40 px) và thanh công cụ dưới của Safari (chữ «OR» ở giữa) — con trỏ được
    đưa ra phía «trống nhất» của ảnh nền (`busy`), tức một trong hai chỗ đó: trên ô nhập iOS đổi con trỏ thành vạch chữ I, trên nút của thanh
    công cụ con trỏ «hút» vào nút → bộ dò có thể không nhận ra con trỏ ở ảnh `away`; ô nhập đổi viền khi con trỏ rê tới mà viền đó lọt vào lề
    D quanh nút thì `_hover_still` trượt.
  - **Đơn thật ĐẦU TIÊN có bước «bấm chữ» gặp nút đổi màu — xem gì (kiểm lần 2: W5):**
    1. Nhật ký máy / trace của cú bấm: có dòng «hàm kiểm không thấy thứ cần bấm; quanh đích là cả nút đổi màu (…) → đưa con trỏ ra khỏi nút»
       không, rồi «nút chỉ đổi màu dưới con trỏ: …» (đã bấm) hay một lý do `VANISHED (…)` (không bấm — ghi rõ bước trượt).
    2. `HOVER_SETTLE` 0,4 s (CHƯA đo): nút có về ĐÚNG như ảnh nền trong 0,4 s sau khi con trỏ rời nút không — trượt ở `_hover_still` («nút
       KHÔNG trở lại như lúc tìm thấy») mà ảnh `away` cho thấy nút còn đang chuyển màu → tăng `Nav.HOVER_SETTLE`.
    3. Chỗ đáp của con trỏ: ô nhập (con trỏ thành vạch chữ I) / thanh công cụ (con trỏ «hút» vào nút) có làm bộ dò mất con trỏ không
       («không xác nhận được con trỏ đã ra khỏi nút»); quay về bằng nhịp đảo dấu có về đúng ±tol không («con trỏ quay lại lệch đích»); bộ dò
       thấy con trỏ viền trong nút nhạt màu ở ảnh `back` không.
    4. Ảnh: `app/data/debug/tap/` (lần bấm hỏng — lưu cả ảnh `away`). Ảnh có thể chứa e-mail của khách: KHÔNG đưa vào repo.

- **Sổ đơn / bộ chạy (cùng đợt kiểm, 2026-12-21, CHƯA commit).** (W4) `Journal.touched_why(job)` nói VÌ SAO job coi như đã chạm bước mua:
  `(True, …)` chỉ khi sổ GHI vậy; sổ hiện tại không đọc được / sai dạng, hoặc sổ hỏng đã cất `api_state.json.corrupt-*` nhắc tới mã job / không
  còn dấu vết gì → `(False, …)` kèm tên tệp. `touched_job` giữ nguyên (bool). Runner từ chối chạy lại: chỉ nói «ĐÃ tới bước mua» khi sổ ghi
  vậy, còn lại nói «Không loại trừ được … (tên tệp .corrupt-*)»; lời đó là lý do «đối soát» → máy dừng giữ + báo admin MỖI lần từ chối (không
  chỉ lần sổ vừa hỏng). (W5) `Journal.set` lỗi khi ghi kết quả cuối → «không ghi được sổ đơn sau khi mua — kiểm tra tệp sổ «<đường dẫn đầy
  đủ của api_state.json>» (…)… CHƯA gửi web nạp — đối soát đơn này», KHÔNG gửi kết quả (giữ thứ tự ghi sổ rồi mới gửi), máy dừng giữ — thay
  cho câu chung «lỗi không mong đợi». Sổ vẫn ở `purchasing` (đã ghi lúc bắt đầu mua) → lần khởi động / «Chạy lại» sau, đơn đó thành «đối
  soát»; web nạp chưa nhận kết quả nên đơn còn «đang chạy» ở web tới khi người vận hành xử lý. (S1) `fake_shop` đọc `run` chỉ chữ số ASCII
  như `gateway.run_of`.
  - (kiểm lần 2: W3) Ca đó có kết quả RIÊNG `Outcome.unlogged` (result vẫn None — không đếm, không gửi): lịch sử đơn ghi `result:
    "unlogged"`, trang Theo dõi «Không ghi được sổ đơn — chưa gửi kết quả, cần đối soát» (đỏ), «kết quả gần nhất» của máy «KHÔNG GHI ĐƯỢC SỔ
    ĐƠN — chưa gửi kết quả, cần đối soát» — trước đây rơi vào «Web nạp đã đóng đơn» (sai: đơn có thể đã mua mà kết quả chưa gửi). Máy dừng
    GIỮ (`halt` → `hold` + báo admin loại «review» với đúng lời ở trên); thông báo / MCP / presence chỉ đọc `hold` + lời đó, không đọc kết
    quả của đơn → không nơi nào coi là «web đã đóng». Cùng một hàm (`Runner._unlogged`, lời kèm ĐƯỜNG DẪN ĐẦY ĐỦ tệp sổ — đi vào tin
    Telegram cho admin + lịch sử máy; presence chỉ gửi ghi chú cố định) cho mọi lần ghi sổ trong luồng đơn: sau khi chạy đơn; khi chuyển đơn
    sang đối soát (`review()` — vd sổ bị KHOÁ: `touched_why` báo «không đọc được» rồi ghi cũng lỗi; lời kèm lý do đối soát); khi NHẬN đơn /
    nhận lại đơn (ghi `claimed` lỗi → không chạy đơn); trong `_unsure_resume`; và ở đầu vòng nhận đơn — đơn dở `purchasing` chuyển sang đối
    soát (đúng chỗ «Chạy lại» tới sau khi máy dừng vì sổ, sổ vẫn khoá → lại dừng giữ với lời nêu tệp sổ, sổ giữ `purchasing`). `mark_purchasing`
    lỗi thì ném TRƯỚC `_buy_one` (chưa mua) rồi lần ghi kết quả cũng lỗi → `unlogged`. Còn lại chưa bọc: `j.set(delivered=True)` trong
    `_deliver` (SAU khi web đã nhận kết quả — lỗi ở đó ra «lỗi không mong đợi», vẫn giữ máy vì chế độ nhận đơn). Lịch sử cắt `msg` ở 300 ký
    tự: đường dẫn dài + lời lỗi hệ thống (thường nhắc lại đường dẫn) có thể cắt mất đuôi «CHƯA gửi…» — nhãn `unlogged` vẫn nói đủ.

- **«Chờ khách» phía TOOL — đợt T1 (2026-12-20 tối, CHƯA commit / CHƯA thử máy thật). Hợp đồng: `docs/FARM-TOOL.md` §4 + §4.1 của web nạp
  (`shopgame_v7`, commit `102ecab`, web CHƯA deploy).** Chủ dự án chốt: khách không nhập mã kịp / hết lượt xin mã / sai mật khẩu thì máy KHÔNG
  tự xử lý nữa mà tạm dừng chờ khách, nhả máy; khách bấm «Đăng nhập lại» (hoặc sửa thông tin) ở trang đơn → job về hàng chờ với `run` + 1, máy
  nào rảnh cũng nhận.
  - `gateway`: lời xin đơn gửi `caps` = `CLAIM_CAPS` (`ident2` + `run`; `sync` vẫn chỉ `CAPS` = `ident2`); `features_of(r)` đọc `features` của
    ping / claim; mọi lời báo theo job nhận `run` (body của progress / otp/request / result, `?run=` của `GET otp` / `POST images`) — job không
    có `run` (web cũ) thì không gửi gì thêm; `pause(job, reason, run, device, message)` → `POST jobs/{id}/pause` kèm `untouched: true`;
    `result(..., reason=)`.
  - `jobflow`: tính năng lấy từ ĐÚNG phản hồi claim đã giao đơn (runner truyền `features` + tên máy). Điểm tạm dừng (chỉ khi web báo «pause»):
    (a) `GET otp` → `expired` → `otp_timeout` (thay cho `_otp_renew`); (b) `_otp_exhausted` (đủ `otp.max` / 409 `otp_limit`) → `otp_limit` —
    TRỪ khi hết lượt vì trang không nhận mã tool gõ (`unaccepted`, lỗi máy: giữ `failed` + lỗi máy như cũ); (c) luật `login_fail` (sau mật
    khẩu, sau mã, cả khi đăng nhập lại) → `bad_login`. `_untouched()`: chỉ tạm dừng khi chưa báo `logged_in` / chưa ghi sổ «bắt đầu mua» /
    không bước mua nào chạm / chưa mua, chưa xét gói nào — không chắc thì làm như cũ. Web nhận → `Outcome(result=None, paused=lý do)`: không gửi
    kết quả / ảnh gì nữa. Lỗi tạm / mất phản hồi / phản hồi lạ (web CÓ THỂ đã nhận) → CHỈ gửi lại ĐÚNG lời đó (§4.1), nghỉ dài dần
    `JobFlow.PAUSE_BACKOFF` (9 lần gửi, ~2,5 phút nghỉ — giới hạn theo số lần; bấm Dừng thì thôi gửi), không làm gì khác với job; hết lượt
    → HỎI `GET jobs/{id}`: `paused` ở lần chạy này → đã nhận; `run` lớn hơn → StaleRun; còn giao cho máy (claimed / running / need_otp) →
    chắc chưa tạm dừng → làm như cũ; đã kết thúc → JobGone; hỏi không được → KHÔNG BIẾT: `Outcome(unsure=lý do, halt)` — không báo gì
    thêm, máy dừng GIỮ (sổ đơn `pause_unsure`, trang Theo dõi «Không chắc web đã nhận tạm dừng»). Web TỪ CHỐI rõ ràng (4xx): 409
    `purchase_touched` / `touched` → `review` + giữ máy; 409 `conflict` / 403 / 404 → JobGone; còn lại (not_holder, stage_not_pausable,
    otp_pending, reason_mismatch, 422) → làm như cũ (đăng nhập lại / thất bại), ghi lý do — theo thứ tự kiểm của web, lời gửi lại của một lần
    đã nhận luôn được trả «replayed», nên từ chối = chưa tạm dừng. Khách ĐÃ nhập mã mà trang báo hết phiên (`otp_expired`) → vẫn đăng nhập
    lại ngay như trước.
  - Luật mới `login_refused` (web báo tính năng «login_refused»): xét TRƯỚC `login_fail` sau khi đăng nhập VÀ sau khi nhập mã → `failed` +
    `reason: login_refused` (web huỷ + hoàn tiền), không lỗi máy; phiên trong game vẫn coi là «không chắc» (bước kết thúc đơn phải chạy được).
    Web cũ: không xét luật đó (như trước: «không xác định được kết quả», lỗi máy).
  - 409 `stale_run` ở bất kỳ lời báo nào (`gone_error` → `StaleRun`, lớp con của `JobGone`): bỏ lần chạy ngay, không gọi gì thêm (kể cả ảnh lỗi
    / kết quả), làm bước kết thúc đơn, nhả máy, không lỗi máy (`Outcome.stale`). Riêng khi đã mua / đã chạm bước mua / đã ghi sổ «bắt đầu
    mua» (`_marked` — web không bao giờ cho chạy lại job như vậy) → vẫn `review` + giữ máy như `JobGone`. `_deliver` gặp `stale_run` với kết
    quả `done` / `review` (máy có thể đã mua — web chỉ nhận bằng chứng mua của lần chạy NGAY TRƯỚC) → báo admin (`_alert` «review») để đối
    soát tay, như đơn của bản tool khác.
  - `Outcome` thêm `reason` / `paused` / `stale` (ghi vào sổ đơn — gửi lại kết quả sau khi tool khởi động lại không mất `reason`); sổ đơn
    (`Journal`) ghi `run`; «đơn này của máy» = cùng job VÀ cùng lần chạy (phản hồi giao lại lần 2 bị mất trên máy đã tạm dừng lần 1 → chạy lần
    2, không đối soát); `mark_purchasing` ghi job vào `touched` (cờ một chiều, không bị `phase` ghi đè) → job lần chạy > 1 mà tool ghi đã chạm
    bước mua thì KHÔNG chạy, báo `review`; `touched_job` đóng an toàn — sổ đơn có mà hỏng / sai dạng → coi như ĐÃ chạm (chưa có tệp = chưa
    chạm). Số thứ tự ảnh đếm lại từ 1 mỗi lần chạy (web lưu khoá `(run − 1) × 30 + seq`). `run` đọc ở MỘT chỗ (`gateway.run_of`): số / chuỗi số
    ≥ 1 → số; sai dạng → coi như không có (không gửi, không ném lỗi) — dùng cho `_with_run`, `JobFlow`, `runner._do_job`, sổ đơn.
  - `runner`: tạm dừng / bỏ lần chạy không đổi bộ đếm kết quả, và GIỮ NGUYÊN bộ đếm lỗi máy liên tiếp (`MAX_FAULTS` — không xoá về 0; lần chạy
    bỏ mà mang lỗi máy vẫn +1); dòng trạng thái «TẠM DỪNG CHỜ KHÁCH (lý do)» / «BỎ — đơn đã sang lần chạy khác»; lịch sử đơn ghi
    kết quả `paused` / `stale` (trang Theo dõi — `web/monitor.js` — hiện «Tạm dừng chờ khách» / «Bỏ — đơn đã sang lần chạy khác» thay vì «Web
    nạp đã đóng đơn»); `_deliver` gửi `reason` + `run`, gặp `stale_run` thì thôi gửi.
  - Test giả: `fake_shop` mô phỏng web mới (`features`, `run`/`stale_run`, API pause đúng bảng lỗi, khách «Đăng nhập lại» / sửa thông tin /
    huỷ, `login_refused` → huỷ + hoàn, ảnh thiếu `kind` → `error`, `otp_relogin` đóng lần xin quá hạn, cờ `purchase_touched`; BẰNG CHỨNG MUA
    tới job máy đã nhả — `runClass` current / previous / stale: progress ở bước mua → 409 conflict + status review, result done / review /
    failed có gói đã mua → 200 review, ảnh hoá đơn → lưu theo lần chạy CỦA ẢNH + 200 status review, job → review `wait_touched` (claim không
    giao lại); cũ hơn run − 1 → stale_run; job đã kết thúc → `late_report`; núm thử `pause_lost` (web xử lý rồi mất phản hồi) / `job_flaky`);
    `features = ()` = web chưa có «chờ khách», `legacy_otp` = web cũ hơn nữa. `test_api_mode`: phần 3 + 40 chạy với web chưa có «chờ khách»
    (y kỳ vọng cũ), phần 41 cho web bản mới (89 kiểm: tạm dừng otp_timeout → khách «Đăng nhập lại» → MÁY KHÁC làm lần 2; otp_limit + lỗi tạm
    khi tạm dừng; bad_login → khách sửa mật khẩu; login_refused sau mật khẩu / sau mã + web cũ; stale_run; web từ chối tạm dừng; không tạm dừng
    khi đã chạm bước mua; job đã chạm bước mua giao lại → đối soát; + stale_run sau khi đã mua → đối soát + giữ máy + báo admin; bằng chứng
    mua của lần chạy ngay trước → web lưu hoá đơn + đối soát «wait_touched», không giao lại; «thất bại» →
    «bỏ lần chạy» lúc gửi ảnh lỗi; tạm dừng lỗi tạm mãi → hỏi job → làm như cũ; «replayed» thật; mọi phản hồi mất → hỏi job thấy paused; hỏi
    job cũng lỗi → không chắc + giữ máy; kịch bản đăng xuất kiểu cũ sau tạm dừng; bad_login sau khi nhập mã; otp_limit qua 409; 409
    purchase_touched → đối soát; tạm dừng không xoá bộ đếm lỗi máy; `run` sai dạng; sổ đơn hỏng → đã chạm; bấm Dừng giữa lúc gửi lại; bí mật
    không lọt). CẢ bộ với web chưa có «chờ khách»: `test_api_mode.py --old-shop` (hoặc `FARM_TEST_OLD_SHOP=1`) — bỏ phần 41, dòng cuối ghi rõ
    chế độ. Kết quả (2026-12-20 đêm, cây cuối — gồm cả đợt sửa nút đổi màu / sổ hỏng / «Chạy lại» khi không chắc tạm dừng / `run` «²»):
    test_api_mode 582/582; `--old-shop` 496/496; test_mcp 207, test_groups 189, test_notify 68, test_ui_steps 171, test_pointerfix 36,
    test_nav 314, test_iphonesetup 127, test_presence 123 (đạt hết).
  - Việc để ngỏ (cần chủ dự án quyết): (1) kịch bản đăng xuất KIỂU CŨ: tạm dừng ở trang nhập mã → bước «Kết thúc đơn» chạy chặt, không có nút
    «Đăng xuất» ở trang đó → máy dừng GIỮ (an toàn nhưng phải người gỡ; eFootball dùng Data Transfer nên không gặp); (2) web từ chối tạm dừng
    `otp_timeout` vì `otp_pending` (khách VỪA gửi mã) → hiện «làm như cũ» = đăng nhập lại, bỏ mất mã khách vừa gửi — nên quay lại đọc mã;
    (3) ĐÃ SỬA: sổ đơn hỏng / sai dạng lúc ghi → đổi tên thành `api_state.json.corrupt-<thời điểm>` (giữ nguyên), ghi lịch sử
    `journal_corrupt`, báo to (nhật ký máy + admin «review»), rồi mới sổ mới; không đổi tên được (tệp bị khoá) / lỗi đọc khác → ném lỗi, không
    ghi đè. `touched_job` xét cả các tệp đã cất: job được nhắc tới → đã chạm; tệp không đọc được / không còn dấu vết sổ (toàn byte 0) → MỌI job
    coi như đã chạm tới khi người vận hành chuyển tệp đó đi. `mark_purchasing(máy, job=…)` nhận mã job từ bên gọi;
    (4) ĐÃ SỬA: «Chạy lại» máy giữ vì «không chắc web đã nhận tạm dừng» (sổ đơn `pause_unsure`, cùng job + lần chạy, sổ ghi chưa chạm bước
    mua) → `Runner._unsure_resume` hỏi `GET jobs/{id}`: còn giao cho máy → làm lại từ đầu như «claimed»; `paused` → nhả; `run` lớn hơn → bỏ lần
    chạy; đã kết thúc / không còn của máy → thôi; hỏi không được → giữ máy lần nữa. Không bao giờ thành «đối soát» (trừ khi sổ ghi đã chạm);
    (5) bằng chứng mua của lần chạy trước mà tool báo `done` → web trả «review» nhưng máy vẫn coi là xong và nhận đơn tiếp (như `no_bill`).
  - Còn phải làm: thử trên máy thật sau khi web deploy (lượt Data Transfer thật!); chữ luật `login_refused` của eFootball cần chủ dự án khai ở
    web (chưa biết chữ thật trên màn hình — mới có «Data transfer failed» / «reached your data transfer limit» theo lời mô tả).

- **OTP hết hạn → tool đăng nhập LẠI lấy mã mới, số lần theo web nạp (2026-12-20 chiều, chủ dự án: «chờ đúng như web, hết hạn thì login lại
  lấy mã, tối đa 3 lần, đồng bộ web và tool»).**
  - `jobflow`: đoạn đăng nhập tách thành `_login()` (y nguyên mọi chốt: điểm chặn trước khi gõ tài khoản, bước chốt «Login», phiên còn sót) —
    dùng cho lần đầu VÀ lần đăng nhập lại (`_otp_renew`). Hai đường hết hạn: (1) web báo `expired` (khách không nhập trong hạn của web),
    (2) kết quả mới `otp_expired` sau khi gõ mã (hoặc trang đã báo trước khi gõ — `_otp_gone`): trang «session has expired». Cả hai → báo web
    giai đoạn `otp_relogin` → chạy lại các bước đăng nhập → tới lại trang nhập mã thì xin mã lý do `expired` (gửi ảnh trang MỚI); game không
    đòi mã nữa thì đi tiếp; hỏng thì dừng (bước chốt hỏng lúc đăng nhập lại là lỗi thường — không còn là «chưa gõ gì của khách, bấm Setup»;
    gặp game đã đăng nhập sẵn → dừng máy chờ người kiểm, lời báo riêng).
  - Giới hạn KHÔNG ghi cứng trong tool: web trả `otp.max` (số lần xin tối đa của đơn, cấu hình game — đang 3, tính cả lần đầu và lần mã sai);
    đủ số lần thì dừng «Hết số lần xin OTP…» (`_otp_exhausted`: do khách → không tính lỗi máy; từng có mã tool gõ mà trang không nhận → lỗi
    máy) mà không đăng nhập lại cho uổng. Web bản cũ (không trả `max`): tool đăng nhập lại thêm một lần rồi web chặn `otp_limit`.
  - Loại luật mới `otp_expired`; pool chưa khai thì tool dùng mặc định «session has expired» (`with_default_rules`).
  - Web (`shopgame_v7`, nhánh `feat/farm-otp-relogin-order-steps`, CHƯA push / deploy): `otpRequest` trả `max`; `progress()` ghi `otp_relogin`
    khi lần xin đã quá hạn; `customerView` thêm `stage_key`, `otp_max`; `RULE_WHEN` thêm `otp_expired` (commit `6c10b37`).
  - Web, cùng nhánh (`0def0ba`, `c235998`, CHƯA push / deploy, chờ chủ dự án duyệt ảnh giao diện): trang đơn của khách — khối «Máy nạp tự
    động» thành thanh tiến trình 6 bước (Xếp hàng → Máy nhận đơn → Đăng nhập → Mã xác minh → Vào cửa hàng & mua gói → Hoàn tất), bước mã có
    «Lần xin mã n/max», đếm ngược, «đây là mã mới», trạng thái «mã hết hạn — máy đang đăng nhập lại»; thẻ ảnh của đơn: ảnh máy chụp bước
    nhập mã (mọi trạng thái đơn) + hoá đơn (chỉ khi đơn hoàn thành — chờ chủ dự án xác nhận), xem + tải được, ảnh lỗi không bao giờ tới
    khách. Không có migration. Agent làm báo: test PHP 2916/2917 (1 lỗi `idv-role` do tệp compose cũ trong image dev), phpstan + schema đạt,
    flow farm 25/25, flow-topup-tool 81/81, flow-order-page 22/24 (2 phép so clipboard nhiều dòng trên Windows — chưa đối chứng với gốc).
    Đang có một lượt kiểm độc lập (bảo mật đường tải ảnh + logic trạng thái).
  - Tool `b2e562d` ĐÃ LÊN máy phụ (`VERSION` `v2026.12.19.1-20-gb2e562d`), máy 04 «Chờ đơn» — đang chạy với web bản CŨ (đường «web cũ»: đăng
    nhập lại thêm một lần rồi web chặn `otp_limit`).
  - Chưa thử trên máy thật (không lặp đăng nhập thật để thử — tốn lượt Data Transfer). Chưa biết sau trang «session has expired» thì các bước
    đăng nhập (đóng game, mở lại, Data Transfer) có gặp gì lạ không.
  - **Hạn chờ mã của game eFootball trên web THẬT đã hạ 300 → 180 giây** (2026-12-20 ~16:00, chủ dự án bảo; sửa thẳng `games.tool_config`
    `$.otp.timeout` của game nối tool farm bằng `JSON_SET`, đã so cấu hình trước / sau: chỉ khác đúng giá trị này). Mặc định trong mã
    (`FarmTool::defaults`) vẫn 300 cho game mới. Hạn phiên KONAMI chỉ biết là < ~4 phút: nếu vẫn gặp «session has expired» với mã nhập sát
    hạn thì hạ tiếp (đồng hồ của web bắt đầu sau lúc trang nhập mã hiện vài giây, tool gõ mã mất thêm ~10 giây).

- **Job 9 (2026-12-20 14:40, máy 04): đăng nhập QUA, tới trang «Two-Step Verification», nhập mã xong KONAMI báo «Your session has expired due
  to inactivity» — khách đưa mã quá chậm so với hạn phiên của KONAMI.**
  - Mốc giờ: 14:43:09 bấm «Login» sau mật khẩu (lần này iOS KHÔNG hỏi lưu mật khẩu) → trang nhập mã hiện ~14:43:20 → tool báo web, chờ khách →
    mã về 14:47:10 (khách mất ~3 phút 45 giây; web cho 300 giây — `FarmTool` `otp.timeout`) → gõ mã + Enter 14:47:23 → trang «session has
    expired… start over from the beginning» (nút «Top») → tool: «Không xác định được kết quả sau khi nhập OTP (45 giây)» (tính lỗi MÁY).
    ⇒ hạn phiên trang nhập mã của KONAMI NGẮN HƠN ~4 phút (từ lúc trang hiện tới lúc gửi mã); chưa đo được chính xác (3 phút?).
  - Hệ quả thiết kế (CHƯA sửa, chờ chủ dự án): (1) hạn chờ mã của web (300 s) dài hơn hạn phiên KONAMI → khách nhập ở phút thứ 4–5 chắc chắn
    hỏng; (2) tool không nhận ra trang «session has expired» (cần: đăng nhập lại từ đầu → KONAMI gửi mã MỚI → xin khách mã mới, lý do
    «expired»); (3) nhánh «khách chưa nhập kịp → xin lại» hiện xin mã lần nữa mà KHÔNG đăng nhập lại — phiên KONAMI lúc đó đã hết, và KONAMI
    không gửi thư mới.
  - Soi lại job 8: cùng luồng, nhưng 403 ngay sau mật khẩu. Khác biệt duy nhất biết được: job 8 chạy khi dữ liệu web konami.net VỪA BỊ XOÁ
    SẠCH (Setup), job 9 chạy khi đã có dữ liệu (từ job 8 + lần thử tài khoản giả). Giả thuyết cần theo dõi (mới 1 lần): lần đăng nhập thật
    ĐẦU TIÊN sau khi xoá dữ liệu web bị 403 — nếu lặp lại thì Setup nên mở trang đăng nhập một lần sau khi xoá.

- **Đơn thật đầu tiên qua được trang «Login» — KONAMI trả «403 Bad Request» sau khi gửi mật khẩu (job 8, 2026-12-20 13:54, máy 04, bản `5b71700`). CHƯA RÕ NGUYÊN NHÂN.**
  - Lịch sử đơn: 20 bước đăng nhập đều ✓ (chốt «Login» 1,3 s → gõ email → «Login» → «Password» → gõ mật khẩu → «Login» → thấy «save this
    password» → Esc), rồi «Không xác định được kết quả đăng nhập sau 45 giây». Ảnh lỗi (web giữ, `tool_jobs.images`): trang my.konami.net
    «KONAMI ID — 403 Bad Request — Sorry, you can't access this page». Trong 45 s chờ tool chỉ đọc màn hình (`wait_rules`), không bấm gì.
  - Thử tách nguyên nhân bằng tài khoản GIẢ `…@example.com` trên chính máy 04 (cùng mạng, cùng các bước, `farm run`): email giả → sang bước
    mật khẩu; mật khẩu giả → «Unable to log in. Please check your login ID and password.» (lỗi thường, KHÔNG 403, iOS không hỏi lưu mật
    khẩu). ⇒ máy / mạng không bị chặn gửi đăng nhập. Esc trên trang đứng yên không làm gì. Bước «Esc khi iOS hỏi lưu mật khẩu» đã đo thật
    từ tháng 11 (SETUP.md) và sau đó vẫn tới trang mã xác minh / vào game.
  - iOS hỏi lưu mật khẩu khi trang sau lúc gửi KHÔNG còn ô mật khẩu — trang 403 cũng thế — nên KHÔNG kết luận được mật khẩu thật đã được
    nhận. Còn hai khả năng: (a) KONAMI trả 403 ngay cho lần gửi tài khoản thật (tài khoản bị khoá / bị gắn cờ, ký tự trong mật khẩu…);
    (b) đăng nhập đúng rồi hỏng ở chặng sau (chuyển tiếp về game / trang mã xác minh). Cần chủ dự án: thử đăng nhập TAY đúng tài khoản đó
    (tốt nhất ngay trên iPhone 04 qua Data Transfer) xem có 403 không. Chưa từng có lần đăng nhập thành công nào qua tool trên máy phụ, và
    chưa có lần nào kể từ bản game «2027» (giữa tháng 12).
  - Việc nên làm sau khi biết nguyên nhân: luật nhận ra trang 403 (hiện rơi vào «không xác định», tính lỗi máy — 2 lần là dừng máy).
    Lưu ý khi thử tay: bước `tap_text «Login»` có lúc tự huỷ («thứ cần bấm không còn ở đó» — con trỏ tới nơi thì iOS làm nổi nút, OCR
    mất chữ) → chạy lại bước là được; đơn thật lần này không dính.
  - **Laptop:** Claude Code đặt `NoDefaultCurrentDirectoryInExePath=1` nên `.mcp.json` («./farm») chạy `farm` trong PATH = bản CÀI cũ
    (`%LOCALAPPDATA%\iPhoneFarm`, dữ liệu riêng → MCP nhận nhầm iPhone 06). Đã thêm mục MCP phạm vi «local» của máy này
    (`claude mcp add iphone-farm -s local -- <repo>\farm.bat mcp`; `claude mcp get iphone-farm` → Local config, Connected) — phiên Claude MỞ
    SAU mới dùng; `.mcp.json` trong repo giữ nguyên (dùng chung với Mac). Gõ `farm …` trong shell của Claude Code trên Windows cũng ra bản
    cài cũ → gọi `<repo>\farm.bat` bằng đường dẫn đầy đủ. App laptop (chạy từ repo qua `run.bat`) đã đóng / mở lại lấy mã mới nhất; không
    cho máy 06 nhận đơn.
    Sau lần mở lại đó app báo board 06 «KHÔNG thấy»: cổng COM của board còn, mở được, nhưng board im hẳn (không trả lời `status`, xung
    EN qua RTS không ra chữ khởi động nào) — trước khi mở lại app cũ vẫn báo «Bluetooth đã nối». Chưa rõ vì sao; cần RÚT CÁP board
    ra cắm lại rồi «Quét board».
  - **iPhone 8 thứ hai ở máy phụ: CHƯA gán.** «Dò máy» (`probe_match`) từ chối khi còn máy đang chạy và đóng mọi phiên → phải dừng máy 04
    (đơn chờ trên web tối đa 30 phút — `ToolConnector::MAX_WAIT_MINUTES`). Lúc 14:21: board 05 «Bluetooth đã nối» nhưng UDID đang gán không
    cắm USB; board 01 / 02 / 03 Bluetooth CHƯA nối → nhiều khả năng iPhone chưa gán đang nối board 05 (bảng gán của 05 cũ) — dò board 05.
    Không thêm máy mới vào nhóm nhận đơn khi chủ dự án chưa đồng ý.

- **Chốt «Login» hỏng → dừng máy ngay đơn đầu + Setup tìm konami.net bằng ô Search + toast «đang chạy» (2026-12-20 sáng, chủ dự án giao).**
  - `jobflow`: bước đăng nhập hỏng TRƯỚC điểm chặn (chưa gõ gì của khách), sau phép kiểm «phiên khách trước còn sót», nếu bước hỏng là
    BƯỚC CHỐT (`guard_step`: bước `wait_text` / `assert_text` CUỐI CÙNG trước bước gõ tài khoản — «Login» của kịch bản eFootball; các bước
    chờ chữ sớm hơn như «E-mail address» hỏng vì tải chậm vẫn là lỗi thường) VÀ màn hình khớp luật `logged_out` (đúng là trang đăng nhập, chỉ khác kịch bản — vd tiếng Nhật) → `Outcome.setup`
    = True. `runner`: dừng máy NGAY ở đơn đó, lời dừng «… — bấm «Setup» ở máy này rồi bấm Chạy lại», KHÔNG giữ máy chờ đối soát (giữ thì
    `gui._customer_hold` khoá luôn nút Setup). Hỏng khi màn hình KHÔNG phải trang đăng nhập (trang chưa tải, popup che) → lỗi thường, tính vào
    `MAX_FAULTS` như cũ. Mục (a) «Còn mở» của mục dưới: XONG.
  - `iphonesetup.clear_site_data`: bấm ô **Search** đầu trang Website Data (chữ ĐÚNG BẰNG «Search», nằm ở 35 % trên của màn hình), ⌘A, gõ
    «konami», đọc lại ô phải thấy chữ đó → danh sách chỉ còn dòng khớp (danh sách dài cả trăm trang không còn làm khuất dòng konami.net);
    xong / hỏng đều nhấn Esc thoát ô; đã lọc mà không thấy dòng = không có (khỏi lướt tìm «Show All Sites»). Ô Search không dùng được
    (không thấy ô; gõ rồi đọc lại không thấy chữ — đọc ở cả phần trên màn hình, ô có thể trượt lên) → ⌘A + xoá + Esc, rồi lui về cách cũ
    (lướt + «Show All Sites»).
    **Thử trên iPhone 8 thật (máy phụ, 2026-12-20 trưa):** Setup bản `6241940` KHÔNG thấy ô — RapidOCR đọc ô thành «Q Search» (kính lúp
    thành chữ «Q»), code cũ đòi dòng ĐÚNG BẰNG «Search» → lui về cách cũ. Sửa: `_search_field` / `_SEARCH_FIELD` cho phép một ký tự (kèm một
    dấu) đứng trước, «Tìmkiếm» dính liền; `_typed` nhận «Qkonami». Đo tay bằng `farm tap/combo/type/key`: con trỏ bấm trúng ô (110,159), gõ
    «konami» → ô trượt lên y≈85 («Q konami» + «Cancel»), danh sách chỉ còn «konami.com»; Esc → ô về «Q Search», danh sách đầy đủ.
    Chạy THẬT trọn luồng với `de59e49`: mở my.konami.net trong Safari máy 04 (không đăng nhập) để có dữ liệu konami.net → bấm Setup →
    log không còn «không thấy ô Search», không có «không có (không cần xoá)», không lỗi → lọc lại tay: chỉ còn «konami.com» (dòng
    konami.com KHÔNG bị nhận nhầm — `_is` khớp chuỗi con, có test). Setup không in dòng «đã xoá» ra log (chỉ trả về danh sách việc).
  - Giao diện: `API()` (core.js) bọc `window.pywebview.api` bằng Proxy — hàm trong `LONG_OPS` (Setup, Con trỏ, proxy, danh mục gói, firmware,
    dò máy, chạy thử…) tự có toast «Đang chạy: <việc> · <máy>» (vòng xoay + đồng hồ, hiện sau 0,7 s, mỗi việc một toast, không bị đẩy ra khi
    quá 4 toast); xong thì đổi thành «Xong / Xong (có lỗi) / Lỗi: … sau <thời gian>». Nút nhỏ góc dưới-TRÁI (`#toast-dock`, `toastDock`) thu gọn /
    mở cả chồng toast; thu gọn thì hiện «N đang chạy · M thông báo»; nhớ qua `localStorage`. Bỏ 4 toast «Đang …» cũ trong devices.js. Hàm đọc
    lại định kỳ / gọi khi mở trang (gateway_sync, esp_scan, cleanup_scan, orders_adopt…) KHÔNG đưa vào `LONG_OPS` (toast sẽ nháy).
  - **«Tải lại GD» làm hỏng mọi nút (2026-12-20 chiều, gặp thật ở máy phụ):** `reload_ui` nạp lại ĐÚNG URL đang mở; pywebview 6.2.1 xoá cờ
    «đã nạp xong» rồi trên Windows gán `webview.Source` — WebView2 không điều hướng khi Source không đổi → cờ không bật lại, mọi lời gọi
    giao diện (kết quả trả về qua `evaluate_js`) chờ 20 s rồi lỗi «Main window failed to start», nút xoay mãi. Đã tái hiện bằng script
    pywebview riêng trên laptop. Sửa: `gui._reload_url` thêm / thay `_r=<giờ>-<đếm>` cho URL luôn khác. Lỡ bấm «Tải lại GD» ở bản cũ thì
    phải đóng app mở lại.
    Thử THẬT trên máy phụ (`5b71700`, `VERSION` `v2026.12.19.1-15-g5b71700`): bấm «Tải lại GD» → «Làm mới» chạy xong bình thường, log
    không còn lỗi. Cũng thử thật nút Setup giữ vòng xoay: «Nạp lại» + đổi thẻ «Tất cả» ↔ «iPhone» (dựng lại hàng) + qua nhiều lượt tự
    làm mới 60 s, nút vẫn xoay; Setup xong (~7 phút) nút về «Setup». Máy 04 «Chờ đơn» lại.
  - **Nút đang chạy mất vòng xoay khi bảng vẽ lại (2026-12-20 chiều):** bảng thiết bị / iPhone vẽ lại theo chu kỳ → nút Setup mới không
    còn vòng xoay, bấm lại được (backend `_Using` vẫn từ chối chạy chồng). Sửa ở `busy()` (core.js): nút khai `data-busykey="<việc>:<máy>"`
    được nhớ khi đang chạy, nút cùng khoá vừa vẽ lại tự xoay (MutationObserver), xong mới trả lại; nút KHÔNG khai khoá giữ cách cũ (lần
    đầu làm tự động theo mọi data-*/id thì osf-verify bắt: «Đổi khoá» trang AI kẹt vĩnh viễn, mọi nút «Thử» cùng xoay). Khoá đã gắn: hàng
    iPhone (pair/devmode/mount/setup/proxy theo UDID — hộp «Kiểm tra iPhone» dùng chung khoá), hàng board (Con trỏ / Danh mục / Board ▾).
    Tắt xoay trả lại đúng trạng thái khoá bấm gốc. Kèm sửa nút nạp lại (#btn-reload-all) kẹt xoay (e.currentTarget null trong setTimeout).
    Đã thử trên Edge thật (headless) + test node. Lên máy phụ `755b7b8` (`VERSION` `v2026.12.19.1-13-g755b7b8`): chỉ tệp web + test →
    chép đè khi app đang chạy rồi bấm «Tải lại GD» (chính lần bấm này lộ ra lỗi «Tải lại GD» ở mục trên).
  - **Máy phụ trưa 2026-12-20:** cập nhật tại chỗ lên `6241940` (`VERSION` `v2026.12.19.1-8-g6241940`, 12 tệp, giữ `app\data`), bấm Setup máy
    04 thật (~10 phút; mọi bước «sẵn», konami.net «không có»), toast «Đang chạy» hiện đúng; bật lại tường lửa Windows (Domain/Private/Public —
    qua UAC trên Remio). Sau đó lên tiếp `de59e49` (sửa «Q Search», `VERSION` `v2026.12.19.1-9-gde59e49`); máy 04 «Chờ đơn» lại. Bật «chờ đơn» ngay sau khi mở app thì báo «Không thấy board» — đợi app quét board xong (~1 phút) rồi `farm start`. Máy phụ đang cắm thêm một iPhone 8 thứ hai (iOS 16.7.10) chưa gán board.
  - Máy phụ sáng 2026-12-20: app báo «Không có iPhone nào đang cắm» / shop thấy máy 04 «iPhone chưa cắm USB» — lại là dịch vụ USB của Apple
    (3uTools cũng «Hết thời gian kết nối»); người bên đó đã mở iTunes, dùng 3uTools «Sửa chữa nâng cao» (đã TẮT tường lửa Windows — nhắc bật
    lại). Khoảng 09:00 app đã chụp lại được màn hình iPhone 04. Bản cài cũ trên LAPTOP (`%LOCALAPPDATA%\iPhoneFarm`, v2026.12.02 — chính là cầu
    nối MCP) có dữ liệu riêng, gán iPhoneFarm-06 vào iPhone KHÁC → `list_devices` của MCP báo iPhone 06 không cắm dù app ở repo thấy bình thường.

- **GỐC THẬT của trang đăng nhập KONAMI tiếng Nhật («ログイン») — dữ liệu web lưu sẵn, KHÔNG phải ngôn ngữ iPhone (2026-12-20 đêm, chủ dự án
  giao «tự suy luận và test, cắm máy khác cũng được»).**
  - Đơn thử thứ hai (máy 04 đã English, bản `3c8b95e`) VẪN hỏng y như đơn đầu, sau khi đã gõ email khách (chưa mật khẩu, chưa mua) → bác bỏ
    giả thuyết «do ngôn ngữ máy» của mục dưới. Máy 04 đã DỪNG nhận đơn.
  - Thăm dò không dùng tài khoản khách: menu ≡ của game không có mục ngôn ngữ; Cài đặt → eFootball → Language = English (Default); chân trang
    KONAMI không có chỗ chọn ngôn ngữ; Safari THƯỜNG trên chính máy 04 mở my.konami.net bằng TIẾNG ANH (còn hỏi cookie = Safari chưa lưu gì của
    KONAMI); iPhone 06 (cùng `Language=en`, `Locale=vi_VN`) tiếng Anh. Khung đăng nhập mà game mở thì tiếng Nhật + điền sẵn email của khách
    trước. Xoá dòng konami.net (7,2 MB) trong Cài đặt → Safari → Advanced → Website Data → mở lại khung đăng nhập: TIẾNG ANH («Login», «OR»),
    không còn email cũ. Kết luận: khung đăng nhập nhớ ngôn ngữ trang (lưu từ hồi máy để tiếng Việt — KONAMI không có tiếng Việt) và tài khoản
    khách trước trong dữ liệu web của konami.net.
  - Nút trong Cài đặt (bảng «Clear History and Data», nút «Delete» đỏ, «Edit»/«Done», nút ‹ trên thanh) bấm bằng con trỏ KHÔNG ăn: iOS «hút»
    con trỏ vào nút, bộ dò mất con trỏ («con trỏ cuối=None») → xoá bằng cú VUỐT HẾT sang trái trên dòng (`farm swipe --x1 690 --y1 <y> --x2 30`):
    xoá luôn, không hỏi. Phím ⌘[ không phải lúc nào cũng về trang gốc Cài đặt (ở trang Safari thì không) — đi bằng `iphonesetup.open_root`.
  - Sửa: (1) kịch bản mặc định thêm bước `wait_text «Login»` (10 s) ngay trước bước bấm ô email (đăng nhập 20 bước; `install_defaults`
    kiểm 20) — trang không phải tiếng Anh thì đơn dừng TRƯỚC khi gõ gì của khách (luật `logged_out` «KONAMI ID / E-mail address» trang tiếng
    Nhật cũng có nên chốt cũ không bắt được); (2) Setup thêm bước 5 `iphonesetup.clear_site_data` (xoá dữ liệu web konami.net bằng cú vuốt).
    Việc ensure_english (mục dưới) vẫn giữ — cần cho các bước đi trong Cài đặt / chữ iOS, nhưng KHÔNG phải cách sửa lỗi «ログイン».
  - Shop KHÔNG có đường gửi lại một đơn cho máy nạp (mỗi đơn giao tool một lần — `FarmJobRepository::setOrderMode`), admin cũng không có
    nút tạo đơn hộ khách → đêm đó KHÔNG tạo đơn thử mới (phải đăng nhập tài khoản khách trên web; không ghi đơn thẳng vào CSDL thật).
  - **Đã lên máy phụ (`27b7ef0`, `VERSION` `v2026.12.19.1-5-g27b7ef0`, 6 tệp; kịch bản đang lưu vá thêm bước «Login» ở vị trí 12 — sao lưu
    `groups.json.bak-login-*`; laptop cũng vá + mở lại app).** Bấm «Setup» máy 04 thật: ngôn ngữ/con trỏ/bàn phím/bàn phím phần cứng sẵn,
    bước 5 vuốt xoá dòng konami.net (`Vuốt (637,1250) → (30,1250)`), tìm lại khắp trang không thấy → xong, về trang gốc (phần tìm lại chậm
    ~3,5 phút). Thăm dò không tài khoản khách: 12 bước đầu của kịch bản đã vá đều đạt, bước 12 chờ «Login» 0,5 s, trang tiếng Anh, không còn
    email cũ. Máy 04 «Chờ đơn» lại. CHƯA có đơn thật nào đi qua bản này.
  - **Máy khác (bản cài cũ, giữ dữ liệu) chưa tự có bước «Login»:** kịch bản đang lưu (`app\data\groups.json`) không tự lấy bản mặc định.
    Vá tay: trong `orders.steps.login` của kịch bản nhận đơn, chèn ngay TRƯỚC bước `tap_text «E-mail address»` đầu tiên một bước
    `{"type": "wait_text", "text": "Login", "timeout": 10}` (chưa có mới chèn; sao lưu tệp trước; đóng app trước khi sửa). Máy mới cài từ bộ
    cài sau `27b7ef0` thì có sẵn. Cắm iPhone khác: bấm «Setup» (đổi English + xoá dữ liệu web konami.net) TRƯỚC khi cho nhận đơn — bộ nhận
    đơn chỉ tự đổi ngôn ngữ, KHÔNG tự xoá dữ liệu web; máy còn dữ liệu cũ thì đơn dừng ở bước chốt «Login» (chưa gõ gì của khách) cho tới
    khi `MAX_FAULTS` dừng máy, lời báo chưa nhắc «bấm Setup». Chưa thử với iPhone thứ hai (iPhone kia của máy phụ chưa gán board).
  - **Còn mở (osf-verify PASS WITH NOTES):** (a) bước chốt «Login» hỏng được tính là lỗi máy — máy còn dữ liệu web cũ sẽ làm hỏng tới
    `MAX_FAULTS` = 2 đơn thật rồi mới dừng, lời báo không nhắc «bấm Setup» (nên dừng máy ngay đơn đầu — CHƯA làm, chờ chủ dự án);
    (b) chưa lần nào thấy bước chốt dừng THẬT trên trang tiếng Nhật (dữ liệu đã xoá trước khi có bước chốt; chữ OCR đọc từ trang tiếng Nhật
    đêm đó không khớp «Login» — đã thử bằng `text_has`); (c) Setup «không thấy dòng konami.net» = «không có dữ liệu» (OCR đọc hụt thì báo xong
    mà chưa xoá); (d) chưa có đơn thật nào qua bản này. Sửa nhỏ sau đó (restart_pending đọc lại giờ khởi động, test ghim vị trí bước chốt)
    CHƯA lên máy phụ (máy phụ đang `27b7ef0`, đang nhận đơn).
  - **Sự cố máy phụ đêm đó:** sau khi mở lại app, `usbmux` không thấy iPhone nào (Windows vẫn thấy 2 «Apple iPhone»; 3uTools báo «Hết thời gian
    kết nối cổng»). Dịch vụ là app «Apple Devices» (Microsoft Store, tiến trình `AppleMobileDeviceProcess`, không phải Windows service). Cách
    sửa đã dùng: `Stop-Process -Name AppleMobileDeviceProcess` rồi mở app Apple Devices (`shell:AppsFolder\<PackageFamilyName>!App`) → dịch vụ
    chạy lại, thấy đủ 2 iPhone. KHÔNG bấm Update / Sync trong Apple Devices.

- **iPhone để tiếng nào cũng dùng được; «Setup» / «Con trỏ» bấm một lần (2026-12-19 tối — chủ dự án: «tiếng nào cũng sài ổn, bấm 1 lần là
  dùng đc, cái nào k đc ping AI»).**
  - **Lỗi thật:** đơn thử trên máy phụ (iPhone 04 để tiếng Việt) hỏng ở bước 14: trang đăng nhập KONAMI hiện tiếng NHẬT («ログイン»), kịch bản
    tìm «Login» — sau khi đã gõ email của khách (chưa gõ mật khẩu, chưa mua). [SAU NÀY BÁC BỎ: gốc là dữ liệu web konami.net — xem mục trên;
    phần dưới vẫn đúng cho Setup / ngôn ngữ.] Nút Setup cũ đổi ngôn ngữ ở bước CUỐI và bắt người tự khởi động
    lại; bước «Bàn phím phần cứng» hỏng (báo ngay, không hỏi AI) nên chưa bao giờ tới bước ngôn ngữ.
  - **Cách làm:** KHÔNG thêm bảng chữ Nhật / Trung / Hàn (RapidOCR trên Windows đọc kém, kịch bản viết chữ tiếng Anh) — mọi máy được đưa về
    ENGLISH qua USB, không cần đọc màn hình: `iphonesetup.ensure_english` (đặt ngôn ngữ → ghi dấu → tự khởi động lại → chờ vắng 2 lần liền /
    lên lại → mount DDI → kiểm GIỜ KHỞI ĐỘNG đã đổi → mở Cài đặt qua USB để qua màn khoá → chờ Bluetooth → xoá dấu). Setup: ngôn ngữ làm
    TRƯỚC, bước hỏng không chặn bước sau, máy đang hiện tiếng tool không đọc được (ngoài en/vi) mà chưa đổi được thì bỏ qua các bước màn
    hình. «Con trỏ»: chỉ đổi khi ngôn ngữ ngoài en/vi. Cài đặt mở theo mã app `com.apple.Preferences`. Dòng «Hardware Keyboard» đi qua
    `open_row` (nhờ AI). Bộ nhận đơn (`Runner._ensure_lang`): mỗi lượt chạy, trước khi xin đơn, máy không phải English (hoặc còn dấu chưa
    khởi động lại) → tự đưa về English; đọc ngôn ngữ hụt 3 lần liền / không đổi được → dừng, không nhận đơn; «Dừng» thường cũng ngắt được.
  - **Đo thật hôm nay (iPhone 8 iOS 16.7.9, máy phụ):**
    - khoá `Language` của lockdown đọc lại ra NGAY giá trị vừa ghi (chưa khởi động lại) → không dùng nó để biết máy đang hiện tiếng gì;
    - tên biểu tượng SpringBoard (`springboard state get` → displayName) đổi theo ngôn ngữ vừa đặt sau vài giây, không cần khởi động lại →
      cũng không dùng được; dùng giờ bắt đầu của launchd (pid 1, DVT `DeviceInfo.proclist`) làm giờ khởi động;
    - `diagnostics restart` qua USB: máy tắt sau 12 s, lên lại sau 30 s, mất DDI (mount lại được);
    - máy không mật mã vừa khởi động lại: nút Home của AssistiveTouch bấm 2 lần vẫn ở «Press home to open»; mở app qua USB (DVT launch)
      thì vào thẳng — đó là cách qua màn khoá;
    - `iosdev._run` / `ios.list_connected` chạy công cụ dòng lệnh rồi đọc chữ: Python chạy `-X utf8` trên máy Windows tiếng Việt đọc hỏng
      tên máy có dấu (UnicodeDecodeError, danh sách rỗng). App thường (không `-X utf8`) chưa thấy lỗi này; script tạm nên gọi thẳng thư viện.
  - Kiểm: test_iphonesetup 104, test_api_mode 471 (mục 38), các bộ khác đạt; một lượt rà độc lập (1 nghiêm trọng + 7 cảnh báo → đã sửa) +
    osf-verify (3 cảnh báo → đã sửa).
  - **Chạy thật trên máy phụ (bản `d7b1f25`, cập nhật tại chỗ 11 tệp, `VERSION` `v2026.12.19.1-2-gd7b1f25`, sao lưu `backup-v2026.12.19-4-g8d24a86-*`):**
    đặt iPhone 04 về «vi» qua lockdown (không khởi động lại) rồi bấm «Setup» MỘT lần → tool thấy «vi», đặt English, tự khởi động lại qua
    USB, qua màn khoá, làm con trỏ (đã rõ sẵn), bàn phím (English (US), Emoji), bàn phím phần cứng (3 công tắc tắt sẵn — trước đây bước
    này hỏng khi máy tiếng Việt). Sau đó: giờ khởi động đổi 14:39 → 16:29 UTC, dấu đã xoá, lockdown «en». Lỗi còn thấy: ngay sau khi lên
    lại + mount, đọc giờ khởi động HỤT («dựa vào việc đã thấy iPhone tắt rồi lên lại») → thêm đọc lại `BOOT_TRIES` lần. 3uTools trên máy
    phụ tự bật lên mỗi lần iPhone nối lại USB (không ảnh hưởng). Sửa đó (`3c8b95e`) đã lên máy phụ (`VERSION` `v2026.12.19.1-3-g3c8b95e`), máy 04
    đang «Chờ đơn» (bước kiểm ngôn ngữ trước khi nhận đơn qua — máy English).
  - Máy iPhone 06 (laptop): eFootball không mở được do FairPlay; đã «Offload App»; «Reinstall App» đòi mật khẩu một Apple ID KHÁC với Apple
    ID đang đăng nhập (bản game được cài bằng tài khoản khác) — chưa gõ, chờ chủ dự án.

- **Hộp Game Center ngẫu nhiên, «hỏi AI sớm», bước OTP (2026-12-19 chiều — chủ dự án thử đơn thật trên máy phụ rồi yêu cầu).**
  - **Lỗi thật:** đơn thử hỏng ở bước chờ màn tiêu đề. Hộp «Chào mừng đến Game Center» (iPhone giao diện tiếng Việt) hiện SAU khi bước dọn hộp
    thoại (chỉ chờ 5 giây) đã bỏ qua, che màn tiêu đề → hết 60 giây → đơn THẤT BẠI (chưa nạp, chưa gõ tài khoản). Chủ dự án: hộp này «random,
    nhanh chậm tuỳ máy, tuỳ phiên, tuỳ lúc».
  - **Dữ liệu kịch bản** (mặc định trong repo; kịch bản ĐANG LƯU trên laptop và máy phụ đã vá, bản cũ ở `groups.json.bak-gamecenter-*`): bước
    `tap_if` sau khi mở game đổi thành `timeout 60` + `until «Konami Digital Entertainment»` (+ `ai_after 30`); thêm 2 luật luôn bật: thấy
    «Game Center» → bấm «Hủy|Cancel» / «Tiếp tục|Continue». Thử thật trên iPhone 04 của máy phụ (4 bước, không đăng nhập): thấy hộp, bấm
    «Hủy», tới màn tiêu đề (bước dọn 40,6 s).
  - **`ai_after` — «hỏi AI sớm»** (`stepexec.AiWatch`; bước `wait_text`, và `tap_if` có `until`): chờ quá ngần ấy giây chưa thấy thứ cần thì cho
    luật luôn bật thử TRƯỚC (kể cả máy CHƯA cấu hình AI), không khớp luật nào mới nhờ AI (`nav.step_helper`) đóng thứ đang che — không đợi
    bước hết giờ. Ngân sách hỏi AI của một
    bước tính chung với `ai_rescue` (`nav._ai_watch`, tối đa `AI_STEP_TRIES`); không bao giờ ở giai đoạn mua; máy nhận đơn chỉ trong đoạn
    trước lúc gõ tài khoản khách (bộ của runner tự từ chối). Trình sửa bước có ô «chờ quá … giây thì hỏi AI».
  - **OTP** (`JobFlow._otp` / `_enter_otp`): (1) chụp màn trang nhập mã gửi web nạp (`kind screenshot`, gửi một lần, hạn 15 giây) ngay trước
    mỗi lần xin mã; (2) gõ xong mà trang vẫn ở màn nhập mã và KHÔNG hiện thêm lời nào so với lúc ô mã vừa có con trỏ (thiếu số → trang không
    nhận) → dọn ô bằng phím xoá lùi (trước các bước và ngay trước bước gõ `{{otp}}`), gõ lại CHÍNH mã đó một lần; game đã trả lời (luật `otp_wrong`, hoặc có lời mới tool không
    nhận ra) thì không gõ lại — xin khách mã mới; (3) hai mã liền trang đều không nhận mà game không báo sai (hoặc hết lượt xin mã của pool sau một mã như
    thế) → lỗi MÁY (`fault`), không xin khách thêm mã và không ghi «khách nhập sai». Trước đây trường hợp (2) làm đơn thất bại ngay.
  - **Ảnh bill:** pool bắt buộc ảnh mà không ảnh BILL nào gửi được → tool tự báo đối soát (web nạp trước bản `3b858e4` đếm mọi loại ảnh, nên ảnh
    trang OTP có thể làm đơn thiếu bill thành «hoàn tất»; bản đang chạy trên VPS đã chỉ tính ảnh `bill`).
  - **Web nạp — ĐÃ LÊN VPS (2026-12-19 tối, chủ dự án đồng ý «Push + gộp + deploy»):** repo shop PR #133 gộp kiểu rebase → `main` =
    `3b858e4`. Trang đơn của khách hiện ảnh trang nhập mã (khối «Máy nạp tự động» + hộp nổi) lúc đang chờ mã; «done» phải có ảnh loại `bill`.
    Không đổi CSDL. Test shop 2875/2876 (lỗi còn lại là bài kiểm stack dev cũ, có từ trước), PHPStan sạch (chạy lại sau commit cuối); CI của
    repo shop vẫn bị chặn vì thanh toán GitHub (job không chạy). Trên VPS: sao lưu CSDL trước
    (`/root/backups/shopgame-20261219-203637-truoc-otp-screenshot.sql.gz`), `git merge --ff-only`, nạp lại php-fpm; trang chủ 200, API máy nạp
    trả 401 khi thiếu khoá (không 500). CHƯA thấy tận mắt ảnh OTP trên trang đơn thật — lúc deploy không có đơn nào đang chờ mã.
    Bẫy trên VPS: `php -l` bằng PHP dòng lệnh bị sập (rc 139) với MỌI tệp — thêm `-d opcache.enable_cli=0`; chạy `git status` bằng root
    làm `.git/index` đổi chủ sang root → `chown www:www .git/index`.
  - **AI trên máy phụ — ĐÃ CẤU HÌNH (2026-12-19 tối, chủ dự án chọn «Chép từ laptop sang»):** chép cấu hình AI đang dùng của laptop (loại
    tương thích OpenAI) qua bộ nhớ tạm của Remio — khoá không hiện ra màn hình, không nằm trong lệnh nào; mục chứa nó đã gỡ khỏi lịch sử bộ
    nhớ tạm (Win+V) của cả hai máy. Máy chủ AI trả 200 cho lời xin danh sách model từ máy phụ; CHƯA bấm «Thử AI» (tốn tiền). Cài đặt cũ của
    máy phụ: `app\data\settings.json.bak-ai-<giờ>`. Bộ chạy đọc cấu hình AI mỗi lần hỏi nên không phải khởi động lại app.
  - **Thử thật trên máy phụ bằng bản mới (iPhone 04, 4 bước, không đăng nhập):** mở mới eFootball 4,0 s; bước dọn hộp thoại có `ai_after 30`
    thấy màn tiêu đề sau 33,2 s (lần này không có hộp nào); xong thì bật nhận đơn lại.
  - **Chưa làm / chưa kiểm được:**
    - Luồng gõ lại OTP mới chạy trên máy giả. Trang KONAMI thật (ô «mỗi số một ô») phản ứng thế nào với phím xoá lùi, và có giữ con trỏ sau
      Enter hay không — CHƯA đo; lần đơn có OTP đầu tiên trên bản này phải xem nhật ký.
    - Hộp thoại hiện đúng lúc bước bấm nút ≡ theo TOẠ ĐỘ (bấm mù): cú bấm rơi vào hộp, menu không mở, bước «Data Transfer» hỏng — chưa có cách
      làm lại cú bấm đó.
    - Tool không phân biệt được «tool gõ sai một số» với «khách đưa mã sai» khi game báo mã sai (muốn phân biệt phải đọc lại các ô trước Enter).
    - Khoá tool đang lưu trên laptop bị web nạp từ chối (401) — chưa rõ vì sao (đổi khoá khi nối máy phụ?), chưa xem.
    - **eFootball trên iPhone 06 của laptop KHÔNG MỞ ĐƯỢC — lỗi của iPhone, không phải của tool (đã tìm ra 2026-12-19 tối).** Mở mới qua USB
      báo «a PID could not be found for the target Bundle Identifier»; mở bằng ô tìm kiếm và bấm thẳng biểu tượng cũng không lên; app Cài đặt
      mở mới bình thường. Nhật ký hệ thống của iPhone lúc mở game: `AppleFairplayTextCrypterSession::fairplayOpen() failed, error -42004` →
      `spawn failed, error=80: Authentication error` → SpringBoard «Bootstrapping failed». Tức iOS từ chối chạy bản game đang cài (giấy phép
      App Store / FairPlay của bản cài hỏng hoặc hết hiệu lực); không có nhật ký sập vì tiến trình chưa hề chạy. Khởi động lại iPhone KHÔNG
      hết. Máy vẫn đăng nhập Apple ID và «Media & Purchases». Cách sửa dự kiến (CHƯA làm — chủ dự án bảo chuyển sang thử máy phụ): Cài đặt →
      General → iPhone Storage → eFootball → «Offload App» rồi «Reinstall App» (giữ dữ liệu game, tải lại bản cài kèm giấy phép mới); không
      được mới tới xoá hẳn + cài lại. Cách nghe nhật ký: `pymobiledevice3` `OsTraceService(lockdown).syslog()` trong lúc ra lệnh mở app, lọc
      theo bundle id. Sau khi iPhone khởi động lại phải gắn lại ảnh đĩa Developer (`iosdev.mount_ddi`) thì kênh mở app / chụp màn mới có.
  - Bài thử: test_api_mode mục 36 / 36b / 37 (Game Center hiện muộn / ngay / không hiện; hỏi AI sớm, ngân sách, cú bấm không rõ; OTP gõ hụt,
    game trả lời lạ, bước gõ lỗi sau khi đã gửi, trang không bao giờ nhận, bill không gửi được).
  - **Đã lên máy phụ** (cập nhật tại chỗ như mục dưới, commit `8d24a86`, `VERSION` ghi `v2026.12.19-4-g8d24a86`; bản cũ + dữ liệu ở
    `<thư mục cài>\backup-v2026.12.19-<giờ>`): 9 tệp, kịch bản đang lưu có `ai_after 30`, máy 04 đang nhận đơn lại.
  - **Bản cài `v2026.12.19.1`** (Latest, 2026-12-19 tối — chủ dự án chọn «Ra ngay», không chờ đơn OTP thật): Windows `.exe` + macOS `.dmg`,
    dựng từ `main` có commit `8d24a86`. Máy phụ vẫn chạy bản cập nhật tại chỗ (cùng mã `app/`), `VERSION` bên đó vẫn ghi `v2026.12.19-4-g8d24a86`.

- **eFootball không đăng xuất — chỉ cần máy rảnh là nhận đơn (2026-12-19, chủ dự án chốt: «không cần đăng xuất, chỉ cần login tài khoản mới»).**
  - `jobflow.switch_login(login)`: kịch bản có bước bấm «Data Transfer» trước lúc gõ tài khoản = kiểu ĐỔI TÀI KHOẢN ngay ở bước Đăng nhập. Với
    kịch bản này `Runner._ensure_logged_out` trả «out» LUÔN — không mở game để dò, không chạy «Kết thúc đơn» trước khi xin đơn; «Kết thúc đơn»
    chỉ đóng hộp thoại + về màn hình chính. Kịch bản không có bước đó giữ nguyên cách cũ (dò game, đăng xuất, dò lại).
  - An toàn tài khoản vẫn do jobflow giữ (không đổi): ngay trước lúc gõ tài khoản phải thấy luật `logged_out` (thấy `login_success` → dừng);
    gõ xong phải thấy `login_success` («Data Transferred») mới đi tiếp tới cửa hàng.
  - Lỗi gốc trên máy thật (bản `v2026.12.18.5`, sáng 2026-12-19): máy dò game trước lúc nhận đơn rồi dừng «không nhận ra màn hình game».
    Bản `ddd05dc` bỏ bước dò nhưng trả «unknown» khi máy mang trạng thái chờ kiểm tra / sổ đơn còn «claimed» → «Chạy lại» máy đang giữ
    không bao giờ nhận đơn lại, tool tắt giữa lúc đăng nhập thì kẹt hẳn («Đã kiểm tra xong» cũng không gỡ). Đã sửa: trả «out» mọi trường hợp;
    các câu báo dừng / hộp «Chạy lại» không còn hứa «tự đăng xuất» với kịch bản này.
  - Hệ quả cố ý: game không còn được mở thử lúc rảnh → game đòi cập nhật thì «luật luôn bật» xử lý trong bước Đăng nhập của đơn đầu tiên sau
    đó (khách của đơn ấy chờ lâu hơn).
  - Chưa làm: kiểu kịch bản đang nhận bằng chữ «Data Transfer» viết cứng trong `switch_login` (chưa có cờ riêng trong kịch bản). Trong đoạn
    trước điểm chặn, «luật luôn bật» và AI cứu bước (gửi ảnh màn hình) chạy khi game còn dữ liệu của khách trước — có từ trước, chưa đổi.
  - Bài thử: test_api_mode 428 — mục 35 dùng game giả kiểu eFootball (`transfer`: khách cũ CÒN trong game, đơn sau vào đúng tài khoản khách
    mới; đối soát / «Dừng ngay» / tool tắt giữa lúc mua / giữa lúc đăng nhập rồi «Chạy lại»). Các ca mới đã thử «gỡ bản sửa → test hỏng».
  - Phát hành `v2026.12.19` (commit `2aa1da5`). **Máy phụ (5 board) đã lên `v2026.12.19` bằng cách CẬP NHẬT TẠI CHỖ, không chạy bộ cài** —
    bộ cài hiện tại xoá `app\data` khi cài lại (khoá web nạp, ví, gán board ↔ iPhone, mã bản tool). Cách làm (chỉ dùng được khi
    `git diff <bản đang cài> <bản mới> -- requirements* packaging app/firmware` rỗng): tải zip mã nguồn của tag từ GitHub về máy đó, so NỘI
    DUNG từng tệp trong `app/` với bản cài (bỏ khác biệt xuống dòng) — ra đúng 11 tệp, trùng `git diff --name-only`; đóng app; sao lưu các
    tệp đó + `app\data` + `VERSION` vào `<thư mục cài>\backup-<bản cũ>-<giờ>`; chép đè; ghi `VERSION`; mở lại app. Kiểm sau cập nhật trên máy
    đó: kịch bản đang lưu được nhận là kiểu Data Transfer, `_ensure_logged_out` trả «out», app nối web nạp, đủ 5 máy. CHƯA chạy đơn thật nào
    trên bản mới; máy 04 trước đó đang dừng «không nhận ra màn hình game» (0 đơn) — mở lại app thì trạng thái dừng không còn.
  - Máy phụ ở MẠNG KHÁC với laptop: SSH từ laptop không tới; điều khiển qua cửa sổ remote chủ dự án mở sẵn trên laptop. Bộ gõ tiếng Việt
    bên đó biến đổi chữ GÕ vào (`[` → `ơ`, `refs` → `ré`) → lệnh phải DÁN, không gõ.

- **Bộ cài đang gieo pool cũ `efootball-ios` → máy mới cài báo 404 (2026-12-18).** Trên VPS (shop `/www/wwwroot/shopgame`):
  log có `GET /api/tool/farm/pools/efootball-ios` → 404; bảng `games` chỉ có 1 game nối farm: slug `goi-in-game-ios` («eFootball Coin In-Game IOS»,
  `tool_auto = 1`). Một bản cài mới báo lên shop `farm_scripts.pool_code = efootball-ios`, 30 bước — đúng dữ liệu mặc định cũ (bản dựng
  2026-11-28), không phải kịch bản hiện tại (42 bước, pool `goi-in-game-ios`).
  - Sửa: `gh secret set IPF_DEFAULT_GROUPS_B64` = `groups.json` hiện tại (1 nhóm / 1 kịch bản «nạp Efootball», 42 bước, pool `goi-in-game-ios`, bỏ
    `devices`); phát hành lại bộ cài `v2026.12.18.3` (bộ cài vẫn gieo dữ liệu mặc định từ secret này).
  - Đã đưa `app/defaults/groups.json` (nhóm «Efootball ip8» + kịch bản «nạp Efootball» 42 bước, pool `goi-in-game-ios`, KHÔNG có danh sách máy) vào repo và bỏ
    `app/defaults/` khỏi `.gitignore` (chỉ còn `settings.json` bị bỏ qua — không bao giờ vào repo). Bản dựng thủ công lẫn người clone mã nguồn giờ có sẵn kịch
    bản đúng; secret `IPF_DEFAULT_GROUPS_B64` vẫn dùng khi dựng qua CI (cùng nội dung).
  - Máy ĐÃ cài trước đó không bị ghi đè nhóm / kịch bản khi cài lại (`store._ensure` chỉ gieo khi chưa có `groups.json`) → phải tự chọn lại pool
    «eFootball Coin In-Game IOS» ở trạm «Chờ đơn từ web nạp» (hoặc sửa `orders.pool` trong `groups.json` thành `goi-in-game-ios`).
  - Gateway đời cũ trên VPS (`gw.<tên miền cũ của shop>/storage/gateway.sqlite`) vẫn còn pool `efootball-ios` nhưng tên miền đã chết (không trả lời);
    shop không có pool cũ.

- **Nhận diện gói chắc chắn — package-identity-v2 (2026-12-18, chủ dự án chọn «làm cả 4 giai đoạn»; 0 ô / chưa kiểm = chỉ cảnh báo; «quét hết»
  bật theo từng gói).** Kế hoạch + ghi chú triển khai: `openspec/changes/package-identity-v2/` (design.md cuối tệp).
  - Tool: `cards.py` gom chữ thành ô theo dòng mốc của pool (luật `card_marker`, eFootball «Paid:»); gói = ô có chữ gói + giá cùng ô + chữ phụ
    `need` / không `deny`. Giai đoạn 1 chạy SONG SONG cách cũ (`pick_card`) — chỉ được từ chối nhiều hơn; khác nhau = lỗi tool, ảnh lưu ở
    `app/data/debug/ident/`. Mọi trường hợp không chắc (lướt hỏng, dòng mốc không đọc được, ô chỉ thấy bị cắt, hai ô khớp trên màn / khi lướt)
    = lỗi tool, KHÔNG BAO GIỜ thành «khách đã mua». Gói cần nhận diện thêm mà pool thiếu mốc / bước mua không tìm theo ô → từ chối TRƯỚC khi
    đăng nhập (`jobflow.ident_problem`). Tool báo `caps: ["ident2"]` khi xin đơn / đồng bộ.
  - Nút **«Danh mục»** (trang Máy; MCP `catalog_check`; `farm catalog`): máy đang mở danh sách gói, chỉ LƯỚT (không bấm) cả danh sách, đếm mỗi
    gói khớp mấy ô ở loại tiền ví của máy; kết quả ở `app/data/catalog.json`, gửi web nạp ở lần đồng bộ sau. Máy đang làm / giữ đơn khách
    → từ chối (`gui._customer_hold`, áp cho MỌI thao tác thử trên giao diện).
  - Shop (nhánh `feat/farm-package-identity`, CHƯA merge — chờ chủ dự án duyệt): chữ phụ / «quét hết» ở form gói, chặn lưu hai gói trùng nhận
    diện, chỉ giao gói cần nhận diện mới cho tool «ident2» + pool có mốc, bảng `farm_catalog_results`, gói «từ 2 ô» ở loại tiền nào thì không
    giao cho máy loại tiền đó (sửa gói sau lần kiểm thì hết chặn). Đã kiểm (chỉ đọc) 14 gói đang bán của shop thật: không cặp nào trùng.
  - Bài thử: `app/tests/test_cards.py` (ảnh chữ của 7 màn cửa hàng thật, `fixtures/efootball-shop-jpy/regen.py` dựng lại từ `shots/`).
  - Shop đã lên VPS (`cc81313`, migration `2026_12_18_farm_package_identity.sql`); pool `goi-in-game-ios` đã có luật `card_marker | Paid:`.
  - **Chạy thật (2026-12-18, iPhone 8 laptop, cửa hàng ¥, app chạy từ repo `--web` — không nhận đơn):** «Danh mục» 15 ô, 12 gói có giá ¥ mỗi gói
    đúng 1 ô (hai lần liền), 3 ô shop chưa bán (sale 190, sale 800, Starter Bambang), 2 gói chưa có giá ¥ (sale 500, sale 4.500 — không có ở
    cửa hàng ¥). Kết quả đã lên shop. Lần chạy đầu thiếu 3 gói vì chụp khi danh sách còn trượt về trang → đã sửa (`_look_cards`), cùng lỗi OCR
    đọc lệch một dòng thành ô ảo (`cards.same_fp` + gộp hai lần thấy chỉ khi có hàng xóm chung chứng minh). Kết quả đã báo chủ dự án.
    Máy iPhoneFarm-06 trên shop giờ thuộc bản tool chạy từ repo trên laptop — chạy bản cài khác cho máy này thì phải «Chuyển máy» ở trang tool
    của shop.
  - Chưa bật chữ phụ / «quét hết» cho gói nào (chưa cần: không gói nào trùng).
  - **Đơn thật đầu tiên (2026-12-18, đơn eFootball 100 coin ¥120, máy iPhoneFarm-06):** đăng nhập thành công, bấm mua, rồi Apple chặn bằng hộp
    thoại «Insufficient Remaining Store Credit — Payment information is required to continue purchasing» (Apple ID của máy hết số dư; số dư
    ¥1.000 khai trên web chỉ là số tool tự trừ). Tool lúc đó không nhận ra màn này → chờ 60 giây → «chờ đối soát» + máy dừng. Đã thêm kết quả
    mua `payment_problem` có sẵn trong tool (`jobflow.BUILTIN_RULES`): đơn báo THẤT BẠI (chưa trừ tiền, về nhân viên) và máy DỪNG với lý do
    «Apple ID của máy không trả được» — không nhận đơn tiếp (mỗi đơn kế tiếp sẽ đăng nhập tài khoản khách, tốn 1 lượt Data Transfer của họ).
    Cần admin chốt «chưa nạp» cho đơn cũ để nhả ¥120 tạm giữ; nạp tiền / thêm thanh toán cho Apple ID rồi sửa số dư ví ở web cho khớp thật.
  - Kịch bản «nạp Efootball» đã có bước mua đo thật: Purchase → «Sign in with Apple ID» → gõ `{{apple.password}}` → Sign In → (iOS hỏi «Require
    password for…» thì chọn «Always Require») → OK. Luật pool đã thêm trên shop: `card_marker | Paid:`, `logged_out | Konami Digital
    Entertainment` (màn tiêu đề = sẵn sàng đăng nhập; eFootball đổi tài khoản bằng Data Transfer).
  - Trang đơn của khách (shop `460e97c`): «đang xếp hàng chờ máy» + vị trí + đếm ngược hạn chờ (hết hạn → nhân viên), hộp nổi «Ở lại trang để
    nhập mã», ô OTP + đếm ngược.

- **Kiểm ổn định dài trên máy thật (2026-12-16, iPhone 8 cắm laptop, eFootball đã đăng nhập sẵn — KHÔNG mua):** mỗi vòng = mở game →
  «Product Details» của shop, rồi «Con trỏ» đổi viền.
  - Vòng 60 phút (17 vòng): «Con trỏ» 17/17 ok (84–93 s); eFootball → shop 15/17 ok (116–139 s). Cả 2 lượt hỏng: `_tap_at` hết 34 lần
    nhìn mà chưa xác nhận được con trỏ trên nền game chuyển động (bong bóng màn tiêu đề; banner màn Home) dù ảnh lỗi thấy rõ con trỏ có
    viền; chưa có cú bấm nào.
  - Sửa: `stepexec._tap` — mất dấu (`nav.LOST`) thì cất con trỏ, đưa lại thêm MỘT lần (không khi MUA; «Dừng» được kiểm trước khi đưa
    lại). Vòng 40 phút sau đó (11 vòng): eFootball → shop 11/11, «Con trỏ» 11/11. Thêm 1 vòng sau khi viết lại vòng thử lại: ok.
  - **Sửa gốc (`nav._tap_at`):** ảnh nền cũ (màn hình đổi > 8% — banner / hiệu ứng) KHÔNG còn ghim con trỏ về góc nữa (ghim = mất quãng
    đã đi, màn hình lại đổi trước khi tới nơi). Thay vào đó: vẫn ghép được con trỏ theo lệnh → đi tiếp; không thì ghép trên HAI ẢNH (ảnh
    ngay trước lệnh di `cmd_img` và ảnh này — `frame_pair`); không nữa thì làm mới ảnh nền TẠI CHỖ bằng một cú nhích đã biết (`refresh`,
    tối đa `REFRESH_MAX` 16). Phép thử đi–về trước cú bấm giữ nguyên. Ảnh đưa cho `verify` không bao giờ vá bằng ảnh nền cũ: vá hình tròn
    từ ảnh ngay trước lệnh / ảnh lúc con trỏ đứng ở chỗ trống, và chỉ khi vành quanh đích của hai ảnh giống nhau (`same_around`); không
    được thì verify đọc ảnh nguyên (thà không bấm). Khi MUA / `careful`: đường cũ (ghim góc), không đổi.
  - Kiểm sau sửa gốc: vòng 60 phút eFootball → shop 17/17 (108–163 s), «Con trỏ» 16/16 (95–98 s); sau hai đợt sửa theo agent kiểm tra,
    vòng 30 phút: 9/9 và 8/8. test_nav thêm các ca banner (đích trong / ngoài banner, banner đổi mọi ảnh, vật giả con trỏ, verify không
    nhận slide cũ, cú nhích làm mới hỏng, đang MUA).
  - **Đợt sửa tiếp (2026-12-17, sau lần kiểm tra code thứ ba + hai lỗi lộ ra khi chạy máy thật):**
    - Ảnh `clear` dựng lúc banner ở slide khác được kiểm lại ngay trước cú bấm (`clear_from`); vá hình tròn 0,9·D.
    - `same_around` chỉ xét vành khăn SÁT con trỏ (D…1,4·D). Bản đầu xét ô ±2·D: chạm dải chữ chạy ngay dưới thanh tab eFootball → nút
      «Shop» bị từ chối bấm oan (1/9 lượt, không có cú bấm sai).
    - `Hands.CLICK_ACK` 3 s (trước 1 s): 1/18 lượt cú bấm «Shop» ĐÃ tới máy mà board chưa kịp báo «OK click» → bước bị coi «không rõ đã
      bấm chưa», đơn dừng oan. Chỉ chờ lâu hơn, KHÔNG gửi lại. Nguyên nhân (phản hồi muộn) là suy đoán hợp lý nhất, chưa chứng minh —
      thông báo lỗi nay ghi kèm board đã trả lời gì.
    - test_nav 288 kiểm tra: thêm con trỏ CÓ VIỀN MÀU trên nền banner, banner sang slide khác rồi quay về, đích đứng yên cạnh dải tự
      đổi liên tục, cú nhích làm mới hỏng giữa phép thử đi–về. Các ca mới đều đã thử «gỡ bản sửa → test hỏng».
    - Kiểm máy thật trên code cuối: 44 phút (vòng bị dừng sớm vì máy thiếu RAM, không phải lỗi) — eFootball → shop 13/13 (107–153 s),
      «Con trỏ» 12/12 (95–98 s). Đo đối chứng «Con trỏ» code cũ / mới: 93,5–95,5 s / 93,4–102,7 s (không chậm đi).
  - **Đợt sửa thứ ba (2026-12-17) — đóng ba việc còn mở của `verify` / `same_around`:**
    - Banner NHỎ (≤ 20% màn hình) đổi slide ngay tại đích: trước đây không bị coi là «ảnh nền cũ» (lẫn với hiệu ứng rê chuột) nên
      verify có thể đọc slide đã qua. Nay: không ghép được con trỏ theo lệnh mà ảnh đổi > 8% → coi là ảnh nền cũ (`hidden`); và ngay
      trước cú bấm, ảnh `clear` LUÔN được so lại với ảnh hiện tại quanh đích — khác thì dựng lại từ ảnh lúc con trỏ đứng ở chỗ trống /
      ảnh nền, không được thì verify đọc ảnh hiện tại (bỏ `clear_from`).
    - `same_around`: vành bị vòng loại trừ quanh con trỏ cũ che > 40% → trả «khác» (hết góc khuất); vành đổi đều một mức sáng (trung
      bình ≤ 30, lệch chuẩn ≤ 12 — nút sáng lên khi rê tới) vẫn tính là «giống», nội dung đổi thì không.
    - test_nav 292 kiểm tra (thêm banner nhỏ 16%, nút sáng khi rê ở giữa / mép trái / mép trên); cả 20 tệp test đạt.
    - Kiểm máy thật trên code này: vòng 60 phút trọn — eFootball → shop 17/17 (108–133 s, giữa 118 s), «Con trỏ» 16/16 (98–103 s).
    - Luồng đăng nhập thật lần ba trên code này (`47c7f9b`, chạy bằng mã nguồn, KHÔNG mua): đăng nhập 19/19 bước 143 s → «Data
      Transferred» (KONAMI lại KHÔNG hỏi OTP, hộp thư không có thư mới); chặng nav 9/9 bước 111 s tới «Product Details». Đã dùng hết
      3 lượt đăng nhập thử được duyệt (còn 7 lượt Data Transfer trong tháng).
    - **Chặng OTP chạy thật trên code này (2026-12-17 chiều, tài khoản thử 1, KHÔNG mua):** đăng nhập 19/19 bước 152 s → «Two-Step
      Verification» → mã lấy từ hộp thư → chặng «Nhập OTP» 4/4 bước 16 s → nav 9/9 bước 123 s tới «Product Details»; cả luồng 298 s.
      Mẹo để KONAMI hỏi OTP lại trên máy đã được nhớ 180 ngày: Cài đặt → Safari → Advanced → Website Data → xoá riêng mục
      `konami.net` (đã làm bằng tool, các trang khác giữ nguyên). Tài khoản thử 2: KONAMI có hỏi OTP nhưng hộp thư của nó không đọc được.
    - Vòng 60 phút TRỌN trên bản `2eee40b` (2026-12-17, 02:01–03:00): eFootball → shop 17/17 (106–156 s, trung vị 115 s), «Con trỏ»
      16/16 (99–100 s). Không lượt hỏng.
    - Luồng đăng nhập THẬT theo kịch bản «nạp Efootball» (chạy từ mã nguồn, không mua): chặng login 19/19 bước 152 s; lần này KONAMI
      KHÔNG đòi OTP (máy đã được nhớ) → hiện thẳng «Data Transferred» (còn 8 lượt/tháng); chặng nav 9/9 bước 115 s tới «Product
      Details». Chặng OTP vì thế không được thử lại ở lượt này. Còn 1 lượt đăng nhập KONAMI đã được chủ dự án duyệt.
    - Một lượt «Con trỏ» hỏng sau 33 s khi đo đối chứng bằng code CŨ, không giữ được nhật ký, không lặp lại trong ~45 lượt sau.

- **Luồng eFootball chạy TRỌN tới shop trên máy thật (2026-12-16, iPhone 8 cắm laptop, 1 lần đăng nhập KONAMI theo phép chủ dự án).**
  Đăng nhập 19 bước → OTP 4 bước → vào game, Data Transfer xong (game đổi sang tài khoản đã chuyển) → «Product Details» của shop. KHÔNG
  chạy chặng MUA. Các lỗi gặp trên đường và cách sửa:
  - **Email bị iOS viết HOA chữ đầu** (đúng 19 ký tự, sai hoa/thường — đây là «email invalid» lần trước; mật khẩu mở đầu bằng chữ
    thường cũng sẽ hỏng): bàn phím ngoài (board) mặc định bật Auto-Capitalization / Auto-Correction / «.» Shortcut. «Setup» giờ tắt cả ba
    (`iphonesetup.fix_hw_typing`, Cài đặt → Cài đặt chung → Bàn phím → Bàn phím phần cứng; ~2 phút). Sau khi tắt: email khớp tuyệt đối,
    OTP 6 ô gõ đủ 6 số (lỗi mất số lần trước không lặp lại).
  - **Nút menu màn tiêu đề** (bản «2027» đổi hình, màu nút đổi trắng/vàng/xanh): dữ liệu kịch bản đổi bước 4 thành chờ chữ «Konami Digital
    Entertainment» → chờ 3 s (game còn tải thì bỏ qua cú bấm) → bấm (1257, 682). `tap_if` + `at` KHÔNG dùng được ở đây: chữ bản quyền
    vẫn hiện sau menu → bước bấm lại trúng nút ✕.
  - **Ảnh màn game bị quay sai → bấm toạ độ ngang «ngoài màn hình»:** bắt được bằng bộ ghi — `ocr.upright_turn` đọc màn tiêu đề (khung
    NGANG, máy báo ngang 3) ra «quay 1 lần» (cùng loại lỗi màn chọn ngôn ngữ ra lộn ngược 180°, 2026-12-10). Sửa gốc ở `Eyes.upright`:
    máy báo ngang (3/4) + khung ngang → ảnh đã xoay theo giao diện = thẳng, KHÔNG đoán bằng chữ (dịch vụ chụp chỉ trả ảnh đã xoay theo
    giao diện hoặc khung gốc dọc — kiểu sau vẫn đoán bằng chữ, nhớ theo cặp như cũ); máy báo hướng KHÁC lần xét trước → xét lại ngay,
    không chờ TURN_GAP. Thêm: `stepexec._tap` gặp «ngoài màn hình» thì chờ 1,5 s thử lại ≤ 3 lần (chưa có cú bấm; giai đoạn MUA không).
    Sau sửa: eFootball bước 1–11 3/3 lượt ok, không lần nào phải đoán hướng bằng chữ; «Con trỏ» 2/2 ok.
  - **Hộp thoại tự đóng trong lúc con trỏ đang đi tới** («To Title Screen» sau Data Transfer): `tap_if` giờ coi là xong cả ở lần bấm ĐẦU
    (trước chỉ lần bấm lặp); hộp thoại còn đó thì vẫn báo hỏng.
  - **Hộp «Campaign Reward — Tap to Close»** chắn tab Shop: dữ liệu kịch bản thêm trường hợp «Tap to Close» vào nav bước 5.
  - Dữ liệu kịch bản ở `app/data/groups.json` (không vào git) — bản sao lưu `groups.json.bak-menu-*`, `groups.json.bak-tapclose-*`.

- **fix: «Con trỏ» / «Setup» đứng luôn sau khi vào Cài đặt + bớt thời gian đọc chữ và lướt (2026-12-16, iPhone 8 cắm thẳng laptop).**
  - **Treo:** `Eyes._grab_png` (lệnh chụp dự phòng `pymobiledevice3 developer dvt screenshot`, dùng khi đường chụp nhanh hỏng) chạy
    không hạn giờ → đo thật đứng 37 phút ngay sau khi vào Cài đặt (máy chủ MCP cũng treo `read_screen` như thế). Giờ: `PNG_TIMEOUT` 25 s,
    không giữ ống stdout/stderr (Windows: subprocess.run chờ ống đóng không hạn) → quá hạn = «chụp thất bại», bước báo lỗi rõ ràng.
  - **Đoán hướng ảnh:** iPhone BÁO giao diện dọc-thẳng (hướng 1) + khung dọc + chữ ngang đọc xuôi rõ → `ocr.upright_turn(…, portrait_ui=True)`
    trả 0 luôn, khỏi đọc thêm bản xoay 180° (~1,5 s mỗi lần đổi trang Cài đặt trên laptop). Nội dung nghiêng trong khung dọc vẫn đọc đủ 4 hướng.
  - **`iphonesetup.seek`:** «đã tới mép trang» giờ so ẢNH phần dưới thanh trên (`_still`, < 1% đổi) thay vì chỉ so chữ (chữ gồm cả giờ / pin
    → trang vừa mở ở đầu vẫn bị lướt «về đầu» 2–3 lần, ~5 s mỗi lần). Cú lướt hụt trông như «tới mép» → không thấy thì tìm thêm MỘT lượt.
  - **Đo trên máy thật (laptop, RapidOCR ~1,3 s / lần):** «Con trỏ» từ trang gốc 88–96 s → 85–87 s (đọc chữ 15 → 10–11 lần); phần bàn
    phím của «Setup» 101 s → 84–97 s (lướt 7 → 5). Kiểm ổn định trong ngày: «Con trỏ» 10/10 lượt ok sau bản sửa (1 lượt trước đó treo vì lỗi chụp ở trên); «Setup» đủ bước 2/2 ok
    (155–157 s), riêng phần bàn phím 3/3 ok.
  - **Thử rồi BỎ:** cho nhịp di xa đầu tiên của `_tap_at` đi theo tỉ lệ đã chắc × 1,35 (thay trần 2,5) — test_nav bắt được ca tỉ lệ nhớ
    sai (máy đi 2,2) → đâm mép, không bấm được. Giữ nguyên. Tìm «Pointer Control» qua Spotlight: iOS 16 không có kết quả trang Cài đặt.

- **perf: chờ đứng yên thay vì chờ cố định + vuốt không làm phép thử đi–về (2026-12-10, chủ dự án đồng ý sửa phần dùng chung).**
  - `stepexec.settle(nav, abort, cap=None)`: chờ tới khi HAI ảnh liền nhau gần như y hệt (tối thiểu `SETTLE_MIN` 0,35 s, tối đa
    `LOOK_SETTLE` hoặc `cap`), trả ảnh cuối để bên gọi dùng luôn làm lần nhìn. Thay `_sleep(LOOK_SETTLE)` trong `_find_wait` (lần nhìn lại —
    vẫn là hai ảnh riêng), `_find_card` (trước lần nhìn đầu, sau mỗi cú lướt, lần nhìn lại), kiểm luật.
  - `nav.tap_at(..., confirm=True)`: chỉ `swipe` / `flick` truyền `confirm=False` → điểm đầu cú vuốt KHÔNG làm phép thử «đi – về» (con
    trỏ vẫn phải được xác nhận bằng chuyển động). Tiết kiệm ~1,5–2 s mỗi cú lướt.
  - **Giai đoạn MUA giữ nguyên cách cũ:** `stepexec.money(nav)` = `nav.buying` HOẶC `nav.e.careful` (careful_ocr bọc cả `_buy_one` /
    `_once_left`) → `settle` ngủ cố định, vuốt vẫn làm phép thử, bước có «ô» vẫn chờ 2 lần như trước. (Lưu ý: `buying` chỉ bật quanh bước
    kiểm màn hình — các đường tắt cũ `_patch_same` / `_seen_at` vẫn xét `buying`, chưa đổi sang `money()`; việc riêng, chưa quyết.)
  - pointerfix: `goto_pointer_page` nhìn một lần rồi đọc tiêu đề ngay (trước: lần nào cũng chờ 3 s tìm các dòng); tiêu đề rỗng → nhìn lại
    MỘT lần trước khi ⌘[; `_find_row(s)` nhìn lần đầu bằng `settle(cap=SLIDE_MAX=2,0)`.
  - **Đo trên máy thật (máy phụ, iPhone 8):** «Con trỏ» từ trang gốc **77,6 s → 60,7 / 59,9 s**, cả hai ok. Thử kéo dài cú lướt dọc
    (0,6 H) → không bớt được nhịp nào (62 s) → bỏ.
  - **Chia thời gian một lần đưa con trỏ (`_tap_at`, ~5–7 s):** nghỉ ngắn ~1/3, chụp ảnh ~1/4, lệnh xuống board ~1/5, ghim góc ~0,5 s,
    xét hướng ~0,4 s. Phép thử «đi – về» của cú bấm giữ nguyên (an toàn bấm).
  - **Luồng eFootball trên máy thật với code mới (2026-12-10, 1 lượt đăng nhập theo phép của chủ dự án):** đăng nhập bước 1–17 đạt
    (mỗi bước 3–27 s), OTP bước 1–4 đạt. Chưa vào tới shop vì: (a) mã OTP gõ vào 6 ô của my.konami.net mất 1 số (gõ cách 0,4 s), gõ lại
    không vào ô nào → chưa xử lý; (b) xem mục 4 về dữ liệu kịch bản.
  - Test: test_nav 272, test_pointerfix 36 (thêm goto_pointer_page), test_api_mode 390, test_ocr 117, test_iphonesetup đạt.

- **`118c135` perf(ocr): đường nhanh trên Windows.**
  - Đo trên 36 ảnh chụp thật của iPhone 8: RapidOCR ~5,06 s / ảnh, OCR có sẵn của Windows (`Windows.Media.Ocr`, gói winrt) ~0,11 s.
  - OCR Windows chỉ có gói tiếng Anh, đọc sai dấu tiếng Việt («được» → «durgc»), nên chỉ được tin khi:
    - chữ cần tìm là ASCII, dài ≥ 4 ký tự;
    - đúng **một** dòng trên màn hình đúng bằng chữ đó.
  - Còn lại về bộ đọc chính như cũ.
  - Không bao giờ dùng trong giai đoạn mua / kiểm ô gói: `stepexec.careful_ocr(nav)` bọc `_buy_one` và `_once_left`. Cũng không dùng cho ô có chữ đi kèm (`near_alts`).
  - **Bẫy đã gặp:** import winrt TRƯỚC onnxruntime thì onnxruntime hỏng DLL. `_load_win()` luôn nạp bộ đọc chính trước.
  - Tắt bằng `IPF_OCR_FAST=0`. `IPF_OCR=tesseract|vision` cũng tắt.
  - Test: `test_ocr.py` mục 9.
- **`ca07893`, `143d332`:** server web / MCP đọc bỏ phần thân yêu cầu chưa đọc trước khi trả lời lỗi. Trên Windows có lúc mất câu trả lời (WinError 10053) → test chập chờn. Đã sửa ở gốc.
- **`3207ab1`:** test_nav nhanh hơn (486 s → ~330 s).
- **`69209ce`, `7ee00cf`:** test_ocr / test_api_mode chạy đúng trên Windows.
- **`66c3654`:** «Setup» / «Con trỏ» nhờ AI khi không thấy / bấm không ăn dòng Cài đặt (`aiscreen.step_helper`, `gui._ai_helper`). Bộ test chạy trọn trên Windows (`app/tests/nodejs.py` lách giới hạn độ dài dòng lệnh).

**Trạng thái test lúc bàn giao:** 20/20 file đạt trên Windows. Cả bộ ~10 phút; test_nav chiếm ~5–6 phút.

- **Danh sách gói eFootball thật + cấu hình gói (2026-12-17 tối, iPhone 8 trên laptop, cửa hàng ¥):** vào «Product Details», lướt hết danh sách.
  - Gói «1 lần» (một hàng, có «Remaining: 1» + đồng hồ): Sale 190 · ¥120, Sale 800 · ¥590, Sale 1,500 · ¥1,160, Starter Set Bambang Pamungkas
    10 coin · ¥90, Luis Suárez 50 · ¥100, Iker Casillas 100 · ¥300. Gói thường (lưới 2 hàng): 100 · ¥120, 300 · ¥360, 500 · ¥590, 1,000 · ¥1,160,
    2,000 · ¥2,280, 3,000 · ¥3,300, 5,000 · ¥5,300, 10,000 · ¥10,000, 15,000 · ¥14,800.
  - Số coin trùng nhau («100»: gói thường và Starter Casillas) và giá trùng nhau (¥120 / ¥590 / ¥1,160: sale và thường) — chỉ CẶP «số coin + giá»
    là duy nhất. Mô phỏng `stepexec.pick_card` trên ảnh thật: 15/15 gói ra đúng một ô. Starter Set khoá bằng TÊN thì không chọn được ô → dùng số
    coin của bộ + giá. Quy ước đề xuất: mã `coin_<n>` / `sale_<n>` / `starter_<tên>`; chữ nhận diện = dòng số coin (kèm cách viết không dấu phẩy);
    chữ giá = số trên thẻ theo loại tiền của máy; «1 lần» = thẻ có «Remaining: 1».
  - **Sửa `stepexec.once_left_in_card`:** bộ đọc chữ trên máy này bỏ mất «¥» (giá đọc thành «120») → dòng giá bị coi là số coin ô khác → MỌI gói
    «1 lần» bị báo «đã mua» oan. Nay: `JobFlow._once_left` truyền giá của gói (dòng giá ngay dưới chữ của gói không tính là ô khác); và chữ «còn 1
    lượt» thuộc về dòng số coin GẦN NHẤT PHÍA TRÊN trong cùng cột (lưới 2 hàng: ô dưới đã mua không còn hưởng chữ của ô trên — lỗi có từ
    trước, chưa gặp trên máy). Ảnh thật: 6/6 gói «1 lần» ra «còn lượt», gói thường thì không. test_wallets 62.
  - **Cấu hình gói trên shop ĐANG SAI với máy này:** đã nhập giá CHF + mã theo bảng gói của gateway cũ; máy này là cửa hàng ¥ và gói sale trong
    game là 190 / 800 / 1,500 (shop bán «500 / 1.500 / 4.500 Coin Sale»). Luật `package_unavailable` / `purchase_fail` của pool còn là chữ tiếng
    Việt, chữ thật của màn mua xong / mua hỏng chưa thấy (không chạy bước MUA). Game đang `tool_auto = 0` nên chưa có đơn nào đi theo cấu hình
    này. Chờ chủ dự án chốt: gói sale của shop ứng với gói nào trong game; các máy dùng loại tiền nào.
- **Bộ cài mang cài đặt mặc định — CHỈ địa chỉ web nạp, KHÔNG BAO GIỜ có khoá (đổi 2026-12-18).** secret `IPF_DEFAULT_SETTINGS_B64` = {gateway_url}
  → `app/defaults/settings.json`; máy mới chưa có `settings.json` thì điền sẵn địa chỉ, khoá nhập trong app («Nối web nạp»). `build.sh` DỪNG nếu
  nguồn có ô nào khác ngoài `gateway_url` hoặc địa chỉ có user/mật khẩu/tham số; app bỏ qua khoá trong tệp mặc định. Lịch sử: 2026-12-17 chủ dự án
  cho kèm khoá (rc2); 2026-12-18 phát hiện repo công khai ⇒ ai tải bộ cài là có khoá, xin được đơn kèm mật khẩu game của khách ⇒ đã gỡ release
  + artifact rc1/rc2, ĐỔI khoá farm trên shop (khoá cũ trả 401; nhật ký truy cập: không ai ngoài mình dùng khoá cũ, shop chưa có job farm nào),
  đặt lại secret chỉ còn địa chỉ. **Bài học:** `test_groups.py` mục 0b lúc đầu
  xoá `app/data/settings.json` THẬT (test chưa trỏ `SETTINGS_FILE` sang thư mục tạm) — đã khôi phục từ `settings.json.bak-gw-*` + nhập lại địa
  chỉ / khoá shop, test nay dùng tệp tạm.

- **Ví của máy KHAI TRÊN WEB → đồng bộ về tool (2026-12-17 đêm; chủ dự án yêu cầu: mỗi máy một loại tiền, chọn tay máy nào đăng nhập tài khoản
  nào, nhập số dư, lưu đơn nào dùng tài khoản nào; «web chỉ lưu log»).** Sổ ví VẪN ở tool (`wallets.py`), web chỉ ghi + gửi đi.
  - Tool (đã push): `wallets.apply_config` áp `wallet_config` của `/sync` theo `rev` (thông tin) và `balance_rev` (đặt số dư, mỗi số một lần —
    bằng chứng là dòng sổ có `web_balance_rev`); số admin nhập là số dư tại mốc `balance_after_event`, sự kiện sau mốc trừ tiếp;
    `wallet_events_more` → hoãn đặt. `report()` báo lại `web_rev` / `web_balance_rev`. Bỏ ví / đổi tên máy ở tool → dấu `gone` (cấu hình cũ không
    dựng ví ma); sửa ví khai-trên-web ở tool → nhịp sau web áp lại (mật khẩu Apple ID giữ; đổi sang tài khoản KHÁC thì mật khẩu bị xoá).
    `runner` hiện «ví khai trên web chưa đồng bộ xong» khi web trả `wallet_sync`. test_wallets 94.
  - Shop (repo shopgame_v7): PR #126 + #127 đã merge (`98ad4b3`) và **đã lên VPS** (migration `2026_12_17_farm_wallet_config.sql` đã áp; sao
    lưu DB trước đó ở `/root/backups/…-pre-wallet-web*.sql.gz`). Bảng `farm_wallet_config`, `tool_jobs.apple_account`, form khai / sửa / bỏ
    khai ví ở trang tool nạp tự động, `docs/FARM-TOOL.md` §6. Chưa có ví nào được khai trên web. Máy có ví khai trên web chỉ nhận đơn khi tool
    đã áp đúng cấu hình ⇒ **tool bản cũ (kể cả rc2) không nhận đơn cho máy đã khai ví trên web** — cần bản tool mới (chưa ra rc3).
  - CI của repo shop bị chặn vì lỗi thanh toán GitHub; mở công khai tạm để chạy (được chủ dự án đồng ý) rồi khoá lại: test PHP + PHPStan +
    schema xanh; e2e của CẢ #126 lẫn #127 chạm giới hạn 25 phút ở bài «tool nạp tự động» (các bài trước xanh) — merge khi e2e chưa chạy
    hết. Chạy riêng trên máy (Windows + stack WSL): flow-topup-tool 57/58 (bước hỏng duy nhất là bước dọn cuối gọi `docker compose` trực tiếp);
    flow-tool-admin 13/18 — 5 lỗi y hệt trên code `e1068be` trước 2 PR (Manager giả không tới được từ Docker trong WSL); flow-idv-role tự bỏ
    qua (cần IDV_ROLE_API_BASE). Form ví bấm thật bằng Playwright trên dev: khai / sửa để trống số dư / chặn đổi loại tiền thiếu số dư / bỏ
    khai — 7/7 (kịch bản tạm, không commit).
  - Đã thử: vòng thật web dev ⇄ tool 18/18; shop 2781/2782 (lỗi còn lại: bài kiểm docker-compose của image dev cũ, không liên quan). Hai lượt
    kiểm độc lập (lượt 1: 1 nghiêm trọng + 5 cảnh báo → đã sửa; lượt 2: 5 cảnh báo → đã sửa, CHƯA kiểm lượt 3). Chưa làm: PHPStan, xem trang
    quản trị bằng trình duyệt, trang «Ví & Apple» của tool chưa ghi chú «ví này khai trên web».
  - **Giá ¥ đã nhập trên shop thật (2026-12-17):** pool `goi-in-game-ios` có loại tiền CHF + JPY; 9 gói thường có giá ¥ (¥120 … ¥14,800, chữ giá
    dạng «¥1,160» — đã mô phỏng trên ảnh thật, mỗi gói đúng 1 ô). Ảnh chụp cấu hình trước khi đổi: `/root/backups/farm-goi-in-game-ios-truoc-jpy-*.json`.
    CHƯA có giá ¥: sale_500 / sale_4500 (không có trong cửa hàng của máy này), sale_1500 và 2 Starter Set (số coin khớp game, mô phỏng
    khớp đúng ô + còn lượt — chờ chủ dự án chốt). Máy trả bằng ví ¥ sẽ không nhận đơn có các gói đó (đơn để máy khác / nạp tay).
    **Giá ¥ chỉ có tác dụng khi máy CÓ ví ¥** (khai trên web, tool bản mới): đơn giao cho máy KHÔNG có ví mang chữ giá mặc định «CHF …» → trên
    cửa hàng ¥ tool sẽ không thấy ô gói SAU KHI đã đăng nhập tài khoản khách (tốn OTP / Data Transfer của khách). iPhoneFarm-06 hiện chưa có ví.
    Trang tool của shop sẽ cảnh báo 5 gói thiếu giá JPY — đúng như dự kiến.
  - **Kế hoạch nhận diện gói chắc chắn** (gói trùng số coin + giá, gói không có coin, kiểm tra danh mục): `openspec/changes/package-identity-v2/`
    — đã triển khai ngày 2026-12-18 (xem mục đầu §3). Ảnh cửa hàng thật + nguyên mẫu: `shots/efootball-shop-jpy-20261217/`
    (thư mục không commit).

- **Nhiều bản tool dùng chung một khoá shop — mã bản tool (2026-12-18, chủ dự án chọn «Sửa tận gốc ngay»).** Lỗi gốc (kiểm độc lập tìm ra): bản tool
  không giữ máy vẫn nhận + báo «đã áp» tiền của đơn của máy khác ⇒ bản giữ máy tưởng còn nhiều tiền hơn thật; cấu hình ví khai trên web tới mọi bản.
  - Tool: `store.install_id()` — mã 32 hex trong `app/data/install.json` kèm dấu MÃ MÁY TÍNH đã băm (`machine_fingerprint`: Windows MachineGuid,
    macOS IOPlatformUUID, Linux machine-id; dự phòng tên máy), đọc MỘT lần mỗi tiến trình, tạo / thay dưới khoá tệp; thư mục dữ liệu chép sang máy
    tính khác (mã máy khác) → mã mới; tạm không đọc được mã máy → GIỮ mã. `Gateway` gửi header `X-Farm-Install` mọi lời gọi. Sync hiện
    `conflicts` (máy trùng tên thuộc bản khác); runner báo 1 lần khi xin đơn bị 409 `device_owned_elsewhere`, hiện «chờ nhập lại số dư»; 403
    `job_other_install` → dừng đơn (không mua) / kết quả không gửi được thì báo admin. Ví: đặt số dư từ web đặt lại cả TẠM GIỮ; đổi loại tiền kèm
    số dư mới đưa loại tiền cũ (số dư + tạm giữ) về 0. test_install 29, test_wallets 99.
  - Shop (PR #128 merge `726a6e3`, **đã lên VPS 2026-12-18**, sao lưu DB trước đó `/root/backups/…-pre-install-identity.sql.gz`; migration
    `2026_12_18_farm_install_identity.sql`): header bắt buộc
    (thiếu → 426, KHÔNG làm tool «còn sống»); máy thuộc một bản tool (`farm_device_owners`); job + tiền của đơn theo bản đã nhận job; «Chuyển
    máy» ở trang tool (chọn bản nhận máy) → máy «chờ nhập lại số dư» (`farm_device_rebalance`) — cờ chỉ gỡ khi bản GIỮ MÁY báo đã áp lần nhập số dư
    mới; migration giữ «chờ nhập lại số dư» mọi máy có dấu vết ví từ trước; job / tiền của đơn cũ (install_id rỗng) do bản đầu tiên giữ máy nhận
    về. `docs/FARM-TOOL.md` §7. Shop 2828/2829, PHPStan sạch, smoke_shop (2 bản tool) 26/26, vòng ví 18/18; 5 lượt kiểm độc lập.
  - Shop thật nay TỪ CHỐI tool không gửi mã (426): tool trên laptop (mã nguồn `393ce07`+) đã thử ping / đọc pool được. **Bản cài trong
    `%LOCALAPPDATA%\iPhoneFarm` (code cũ) và mọi bộ cài cũ không kết nối được nữa** — cài bản `v2026.12.18` (Latest, 2026-12-18: Windows
    .exe + macOS .dmg, đã cài thử trên máy dựng; bộ cài KHÔNG kèm khoá — nhập ở «Nối web nạp»).

- **«Dọn dữ liệu cũ» (Cài đặt → Hệ thống, 2026-12-18, chủ dự án yêu cầu):** `app/cleanup.py` + thẻ ở trang Hệ thống. Loại: ảnh gỡ lỗi, bản sao lưu
  *.bak (trừ cài đặt / ví / khoá / mã bản tool / sổ đơn), tệp của phiên bản cũ (flows.json, kich-ban-log, tệp tạm bỏ lại, nhật ký iproxy / WDA),
  lịch sử của máy đã xoá (mặc định KHÔNG chọn — bằng chứng đơn cũ; không biết danh sách máy thì không dọn), kết nối web nạp (mặc định không chọn;
  từ chối ở bản web / khi có máy chạy hoặc giữ đơn của khách). **Bài học:** `store.SETTINGS_FILE` tính một lần lúc nạp module ⇒ bài thử chỉ đổi
  `DATA_DIR` đã XOÁ TRẮNG địa chỉ + khoá web nạp thật (lần thứ hai) — đã khôi phục (địa chỉ từ bản sao lưu, khoá lấy từ VPS) và sửa gốc: store
  tính đường dẫn theo `DATA_DIR` hiện tại; test_cleanup chặn cứng + so dấu mọi tệp thật trước / sau. Cùng kiểu lỗi còn ở `control.py:28`,
  `gui.py:220` (sổ đơn), `nav.py:395` (ảnh gỡ lỗi) — chưa sửa.

## 4. Việc đang dở / bước tiếp theo

- **2026-12-22 (tối): bước «Purchase» của BẢNG MUA App Store làm lại + MỐC TIỀN là dữ liệu của bước — CHƯA push, CHƯA thử máy thật.**
  - Đơn thật 78 («Starter Set: Luis Suárez» $0.99, máy 04, bản `043792b`) dừng đối soát: 20 s sau bước bấm «Purchase» bảng App Store VẪN mở,
    nút vẫn xanh, không có hộp mật khẩu (ảnh lúc hỏng — có Apple ID của shop, KHÔNG vào repo). RapidOCR trên ảnh đó đọc được chữ dọc: «Purchase»
    nguyên dòng (1263, 375) giữa nút, «App Store», «$0.99», «In-App Purchase», «Account: …»; «Purchase Details» của game đọc ra rác. Bước cũ
    (`tap_text «Purchase»`): khớp NGUYÊN DÒNG trước, không có thì CHUỖI CON đầu tiên, trên CẢ màn, không kiểm bảng có đổi sau khi bấm (nút
    đọc hụt → lùi về «In-App Purchase» = nhãn — đã thử bằng cách xoá chữ trên nút). CHƯA PHÂN ĐỊNH (cần nhật ký bước mua đơn 78 trên máy phụ +
    ảnh trang chi tiết Starter Set KHÔNG có bảng, chủ dự án chụp tay): (A) ô Starter Set mở TRANG CHI TIẾT của game trước (nền ảnh lỗi là
    trang chi tiết + vòng xoay của game; gói coin thường thì bảng hiện ngay — đơn 71, 2026-11-27) và bước cũ đã bấm NÚT MUA CỦA GAME → bảng hiện
    nhưng không bước nào bấm nút của bảng; (B) bảng hiện ngay, bước cũ bấm đúng nút nhưng cú bấm không ăn (StoreKit còn tải — kiểu hộp «Require
    password», đơn 70) / StoreKit chậm. Bước mới xử lý (B); nếu là (A) thì đơn Starter Set sẽ dừng ở «bảng mua không hiện sau 90 giây — chưa
    bấm Purchase» (thất bại thường, không mất tiền — nhưng mỗi đơn như vậy vẫn tốn 1 lượt Data Transfer của khách) cho tới khi có bước bấm nút
    mua của game (cần chữ / chỗ thật của nút đó).
  - Bước mới (`stepexec.sheet_tap`, trường dữ liệu của bước «Bấm vào chữ»): `sheet` (chữ của bảng, «App Store»), `price`
    («{{package.price_text}}» — so theo SỐ TIỀN + loại tiền), `sheet_wait` (chờ bảng, mặc định 90 s, ≤ 180), `settle` (1,5 s), `confirm` (chữ hộp
    mật khẩu), `confirm_wait` (50 s; mỗi cú bấm còn ít nhất 15 s), `retry` (≤ 2), `retry_after` (≥ 5 s, mặc định 8), `money` (mốc tiền).
    (1) Chờ bảng ĐỦ + ĐỨNG YÊN (hai lần nhìn giống nhau): «App Store» nguyên dòng + nút nguyên dòng CÙNG HƯỚNG CHỮ (bảng dọc — nút ngang của game
    không tính) + đúng MỘT dòng giá trong vùng bảng khớp giá gói; giá lệch / hai dòng giá / hai nút (hai lần liền) → không bấm; chữ lỗi của game
    (luật pool MỚI xuất hiện) → dừng ngay. (2) Mốc tiền (trước khi đưa con trỏ — con trỏ mất dấu sau mốc = đối soát) → bấm (lúc con trỏ tới nơi
    nhìn lại: bảng y nguyên, chưa có hộp mật khẩu / chữ kết quả). (3) Chờ hộp mật khẩu; bảng y nguyên (chữ + giá + nút cùng chỗ + vùng ảnh quanh
    nút giống ảnh trước cú bấm đầu) ở MỌI lần nhìn từ sau cú bấm — một lần thấy bảng vắng / khác là thôi hẳn, bảng hiện lại y hệt có thể là
    yêu cầu thanh toán MỚI — và cả lần nhìn lúc con trỏ tới nơi, sau `retry_after` → bấm lại, tối đa 2 lần. Thời gian (máy giả 5 s / lần nhìn,
    đưa con trỏ 3 s): từ cú bấm đầu tới lúc thôi (3 cú bấm không ăn) ~66 s; máy thật đưa con trỏ lâu hơn (8–14 s) → ~72–84 s (từ mốc
    ~86–104 s) — DÀI hơn mục tiêu 45–60 s; núm chỉnh: `confirm_wait` (dữ liệu) và SHEET_TAP_WINDOW (15 s, code). Chốt «bảng đã đổi» nhạy: MỘT
    lần đọc hụt / đọc giá khác sau cú bấm đầu là thôi bấm lại (an toàn, nhưng có thể làm bớt tác dụng của bấm lại — cần đo máy thật). «bấm N
    lần» trong lời báo đếm cú bấm ĐÃ gửi xuống máy (lần con trỏ tới nơi thấy bảng đổi mà không bấm thì không đếm). Đây là NGOẠI LỆ có chủ đích của «giai đoạn mua
    không bấm lại», chỉ ở bước này: một bảng = MỘT yêu cầu thanh toán, bấm lại nút của cùng bảng không tạo giao dịch thứ hai; bảng đã nhận chạm
    thì nút đổi / bảng đóng → không bấm lại; máy «Always Require» chưa gõ mật khẩu chưa trừ tiền; máy KHÔNG «Always Require» thì cú bấm ăn = mua
    luôn, bảng đóng, game báo kết quả → không bấm lại (đọc kết quả); chữ «Purchase» ở chỗ khác («Purchase Successful», «Purchase Details»,
    «In-App Purchase») không bao giờ là nút. Giá đọc trên bảng ghi vào lời của bước; tên gói đọc trên bảng CHỈ ở lời thành công (nhật ký máy) —
    lời hỏng đi lên web không mang chữ đọc từ bảng ngoài giá (lọc dòng «Account: <Apple ID>» chỉ là phỏng đoán theo «@» / «account»).
    Thêm: bảng mua có thể đã mở SẴN trước khi bấm ô gói (bảng của lần trước — gói khác cùng giá) → không mua, chưa chạm gì: phải HAI lần nhìn
    liền nhau đều không thấy «App Store» nguyên dòng, không thấy nút «Purchase» nguyên dòng (hướng nào cũng tính) và không có tấm sáng lớn
    nửa phải màn (`stepexec.sheet_panel` — ảnh thật: bảng 93% sáng, cửa hàng ~1%, hộp «Purpose…» ~50%; ngưỡng 80%); qua rồi jobflow mới đặt
    `nav.sheet_ready` — bước bảng mua CHỈ nhận bảng hiện ra sau đó (sau cú bấm ô gói của chính lần mua này); bước bảng mua chạy ngoài đơn thật
    (chạy thử một bước…) không bao giờ bấm. Gói có `sheet_text` (web CHƯA gửi — hỗ trợ sẵn, biến `{{package.sheet_text}}`) → bảng phải có dòng
    chứa chữ đó mới bấm. Tên gói + giá đọc trên bảng: ghi nhật ký máy («Bảng mua App Store: gói «…» · giá «…»») + lời báo đối soát — tên là
    dòng dài nhất nằm GIỮA «App Store» và dòng giá theo trục đọc của bảng (dòng «Account: <Apple ID>» luôn ở sau giá), cộng `_safe_name` (bỏ dòng
    có «@» / «©» / «account» / «acc0unt» / dạng tên miền). `nav.sheet_ready` dùng MỘT lần; kịch bản khai mốc tiền thì chỉ được MỘT bước bảng
    mua và đó phải là bước mốc. Bước ô gói trước mốc phải có chữ ĐÚNG LÀ `{{package.ocr_text}}` («…|Buy» bị chặn).
  - MỐC TIỀN (`money: true`, tối đa một bước, chỉ ở chặng mua, không «bỏ qua nếu lỗi», bước bảng mua không được đứng trước nó —
    `jobflow.money_problems`; trước nó CHỈ được bước bấm ô gói («bấm vào chữ» có `{{package.ocr_text}}`) và chờ / chờ chữ / kiểm chữ / vuốt —
    mọi cú chạm khác (bấm chữ khác như «Purchase» kiểu cũ, bấm vùng ảnh, bấm toạ độ / giữ, phím, gõ, «nếu thấy … thì bấm») → máy không nhận
    đơn, vì một cú chạm trả tiền đứng trước mốc là lỗi bị báo «thất bại» thường → nhân viên nạp tay → khách nhận hai lần; chốt thứ hai trong
    `_buy_one`: bước mốc xong mà chưa tới mốc thì dừng, không chạy các bước sau như chưa chạm tiền): «purchasing» + ghi sổ «bắt đầu mua» (fsync) dời tới ngay trước cú chạm có thể trừ tiền (bước bảng
    mua: ngay trước cú bấm nút; bước khác: ngay trước bước). Lỗi TRƯỚC mốc (đã bấm ô gói) → «thất bại» thường (lỗi máy), web không nhận
    «purchasing» (purchase_touched = 0) — trừ khi game đang báo chữ của luật pool (đọc kết quả như thường: thất bại / không mua được / Apple
    chặn; «nạp thành công» = coi như đã chạm tiền). Từ mốc trở đi → như cũ (đối soát). Lệnh đã ra cổng mà bước ném lỗi → «không chắc» chỉ từ mốc
    trở đi (đổi lúc gộp 2026-12-23). Kịch bản không khai `money` → y như cũ (mốc trước bước mua đầu tiên). VỊ TỪ DUY NHẤT «đơn đã chạm tiền chưa»:
    `JobFlow.money_touched()` = `_marked` (đã qua mốc ở lượt nào đó) hoặc `risky` (lượt mua chưa xác nhận) hoặc `bought` — `_untouched()`
    (tạm dừng chờ khách) và `_clear_before_buy` (hộp `before_buy`) dùng nó; tính năng «treo đơn sau đăng nhập» nên dùng đúng hàm này —
    nhưng `money_touched()` False KHÔNG có nghĩa máy sạch: bảng App Store có thể còn mở (lỗi trước mốc) → treo thì giữ nguyên, báo rõ (2026-12-23); nhả máy thì bước kết thúc như cũ. GIỮ NGUYÊN từ bước mua đầu tiên (bấm ô gói):
    chỉ bộ đọc chính (careful_ocr), không luật luôn bật (nav.rules = None), không AI (bước mua gọi thẳng exec_step; AI cũng không bấm thay nút
    bảng mua), không đóng banner, không đưa lại con trỏ; ngoại lệ duy nhất = bấm lại nút bảng mua ở trên. `nav.buying` vốn chỉ bật quanh
    `screen_gate` (không bật lúc chạy bước mua) — các chốt dựa vào nó (giới hạn bấm lặp của «nếu thấy … thì bấm» ~stepexec:1633 — kịch bản
    mặc định không đặt `repeat` nên hiện không khác; «đang mua: luôn đọc chữ lại» ở `_still_there` / `_find_wait`) không có tác dụng trong
    bước mua — CHƯA sửa (đụng chặng mua), nên đổi sang `stepexec.money(nav)`.
  - CHƯA ĐO trên máy thật (đọc nhật ký đơn thật đầu tiên chạy bản này): (a) «một bảng = một khoản thanh toán» — chỗ dựa của bấm lại nút bảng:
    cú bấm thứ 2 / 3 trên CÙNG bảng không tạo giao dịch thứ hai (xem lịch sử mua của Apple ID nếu có lần bấm lại); (b) máy KHÔNG «Always
    Require» (trong 15 phút): cú bấm ăn = mua luôn, iOS hiện «You're all set» TRƯỚC thông báo của game — bước bảng mua không thấy hộp mật khẩu
    / chữ kết quả của pool → không bấm lại, chờ hết hạn rồi ĐỐI SOÁT (không mất tiền) — nghĩa là MỌI lần mua thành công trên máy đó đều ra
    đối soát tay (bước «You're all set → OK» phía sau không được chạy) — phải đặt «Always Require» cho mọi máy nhận đơn.
  - RỦI RO cần biết: (1) lỗi trước mốc để lại bảng App Store đang mở và máy đi tiếp đơn sau (không ON HOLD như trước) — dựa vào bước đăng
    nhập của đơn sau (`home` + `launch fresh` tắt hẳn game → bảng đóng; CHƯA đo trên máy thật) + chốt «bảng đã mở sẵn» ở trên; (2) mốc đặt sai
    (muộn hơn cú chạm trừ tiền thật) → lỗi bị báo «thất bại» thường trong khi Apple đã trừ → nhân viên nạp tay = nạp hai lần; `money_problems`
    chặn các kiểu bước rõ ràng, không chặn được «bấm chữ» trỏ nhầm vào nút mua; (3) «Always Require» là điều kiện của máy nhận đơn mà tool không
    tự kiểm được — nên đưa vào bước Setup.
  - Kịch bản mặc định: bước 2 chặng mua = bước bảng mua + `money: true`, GIỮ `timeout: 20` (bản tool cũ bỏ qua các trường mới — lùi code
    theo CLAUDE.md §5.7 mà không lùi `app\data` thì bước vẫn chạy y như cũ; bước bảng mua dùng `sheet_wait`, bỏ qua `timeout`);
    `ops/may-phu/ipf_patch_data.py` mục 6 (đã kiểm: áp lên defaults của `68ccb81`, `043792b`, `e53ba20`, `11771d0`, `7f0d9c1` ra đúng bản mặc
    định mới, chạy lại không đổi). Chưa đo: giá «¥» xoay dọc trên máy ví JPY (đọc hụt → không bấm, thất bại thường trước mốc); đã thử: vệt con
    trỏ cạnh / trên / dưới nút trên ảnh thật đơn 78 không làm đổi trạng thái bảng đọc ra. Trình sửa bước giữ các trường mới; câu mô tả bước
    hiện điều kiện bảng mua + «MỐC TIỀN». Đo trên ảnh thật đơn 78 (tại chỗ): bước mới nhận đúng bảng + giá «$0.99» + nút (1263, 375), tên
    «Starter Set: Luis Suärez»; giá gói $0.89 / ¥120 → không bấm; chỉ trang chi tiết game → không bấm; chốt «bảng đã mở sẵn» nhận ra bảng; đọc
    bảng dọc ~5,6 s / lần trên laptop. Test: `test_api_mode` «Bảng mua App Store» (máy giả theo hình học ảnh thật, đồng hồ giả 5 s / lần nhìn)
    + phần 49 «Mốc tiền».
  - Đơn 76: hỏng vì hộp «Purpose…» (bản `043792b` chưa xử lý) — đã sửa ở `11771d0`, kiểm trên ảnh chụp thẳng của chính đơn 76.

- **2026-12-22: sửa gấp sau 2 đơn thật hỏng trên máy phụ (bản `043792b`, máy 04 tự dừng sau 2 lỗi máy) — CHƯA push.**
  - Đơn 73 (190 Coin Sale $0.89; đơn thử 69 cũng vậy): bộ đọc chữ đọc ô thứ hai «Paid: 477» thành «Paid477» (mất «:» + khoảng trắng; «Free323»)
    → `cards.words` ra MỘT từ «paid477» → dòng mốc «Paid:» không nhận → cả màn một cột / một ô bị cắt → không chọn được ô 190. Sửa gốc:
    `cards.words` tách ranh giới CHỮ ↔ SỐ («paid» + «477») — dùng chung cho dòng mốc, chữ phụ need / deny, «còn 1 lượt», dấu vân tay ô;
    «free 3» vẫn ≠ «free 323». Ảnh cửa hàng $ thật (không thông tin khách) + dòng chữ bộ đọc đọc ra lúc đó: `app/tests/fixtures/efootball-shop-usd/`
    (`test_cards` phần 12: 190 @ $0.89 / 800 @ $4.29 / 1,500 @ $8.49 → đúng ô; «100» @ $0.89 → không ô nào; «Remaining:1» dính vẫn khớp;
    đường `_once_left` của đơn 73 → còn mua được). Cùng ảnh cho thấy bộ đọc chữ trên máy này ĐỌC ĐƯỢC «$» («$0.89», «$4.29») — giá theo số
    tiền dùng được cho máy ví USD.
  - Đơn 74: sau khi đăng nhập, màn tiêu đề bị hộp «Previous Match Abandoned — Unable to return to match. You have been handed a loss. — OK» che
    (khách đang đá dở trận trên máy của họ). LUẬT LUÔN BẬT KHÔNG chạy trong chặng vào gói (cố ý — không tự bấm trên tài khoản khách), nên chỉ
    thêm luật thì KHÔNG đủ: thêm trường hợp «Previous Match Abandoned → OK» vào bước «nếu thấy chữ…» chờ màn tiêu đề VÀ bước chờ «Shop» của
    kịch bản mặc định, cộng luật luôn bật cùng chữ (cho đoạn mở game / kiểm game trước khi nhận đơn). Máy phụ: `ops/may-phu/ipf_patch_data.py`
    (đã kiểm: áp lên `68ccb81` và `043792b` ra đúng bản mặc định mới, chạy lại không đổi). Test: `test_api_mode` «Hộp Previous Match Abandoned».
  - Hộp «Purpose of Data Processing for Digital Advertising» (chủ dự án chốt): nội dung dài, cuối hộp có ô tích bên trái «I consent to the
    display of personalized ads.», nút «Refusal» và «Consent» (XÁM tới khi tích). Trường dữ liệu MỚI của luật luôn bật và của trường hợp bước
    «nếu thấy chữ…»: `scroll` (up/down/left/right — hướng ngón tay) + `scroll_max` (≤ 20): nút chưa thấy → lướt TRONG hộp (cùng cột với dòng
    tiêu đề, từ dưới tiêu đề 12% tới 45% chiều cao màn hình — không vuốt ra nền game), mỗi lần nhìn lại; `check` (+ `tap_retry`, mặc định 3,
    ≤ 5): tích ô ở ĐẦU dòng chữ đó (ô tìm BẰNG HÌNH — xem mục «Kiểm độc lập `e53ba20` FAIL ở ô tích» ngay dưới), NHÌN LẠI — chỉ đi tiếp khi
    ruột ô đổi / nút hết xám; không đổi thì bấm lại tối đa `tap_retry` lần, vẫn không → bước hỏng, lý do rõ, KHÔNG bấm nút
    (`stepexec.scroll_tap` / `_tick` / `find_checkbox`). Kịch bản mặc định: hai trường hợp «Purpose…» ở chặng vào gói + luật luôn bật =
    `tap: Consent, scroll: up, scroll_max: 8, check: I consent to the display of personalized, tap_retry: 3` — không bấm «Refusal».
  - Hộp «Show Ad Rewards?» («Don't Show» / «Show») — chủ dự án chốt bấm «Show»: trường MỚI `exact: true` của trường hợp bước «nếu thấy chữ…»
    (chữ nút khớp NGUYÊN DÒNG — «Show» là chuỗi con của «Don't Show» và của tiêu đề); luật luôn bật vốn đã so nguyên dòng. Hộp hiện ĐÈ lên danh
    sách gói (chữ phía sau vẫn đọc được → bước chờ «Terms of Use» vẫn qua): trường MỚI `before_buy: true` của luật — JobFlow cho các luật đó chạy
    MỘT lần ngay sau chặng vào gói, TRƯỚC khi kiểm / tìm ô gói và trước lần chạm mua đầu tiên (chưa báo «purchasing»); từ khi đã chạm luồng mua
    thì không bao giờ — hộp mà còn lúc bắt đầu một lần mua thì KHÔNG mua (chưa chạm gì: «lỗi tool»; đã mua gói trước: đối soát).
  - Sau kiểm độc lập (PASS WITH NOTES) đã vá: (W1) ô tích so với ảnh TRƯỚC lần bấm ĐẦU (tích rồi gỡ không tính là đã tích), chưa đổi thì
    nhìn thêm 1,2 s trước khi bấm lại (dấu tích hiện chậm — bấm lại là gỡ tích); bấm nút xong phải thấy hộp ĐÓNG, còn thì bước hỏng (không
    báo «xong»); (W2) xử lý hộp «trước khi mua» xong mà chữ hộp còn (nhìn 2 lần) → dừng đơn TRƯỚC khi kiểm / tìm ô gói (lỗi máy); từ đó tới hết
    đơn, bước tìm / bấm ô gói (cả lúc con trỏ tới nơi) thấy chữ của hộp thì KHÔNG chọn ô (`stepexec.card_blocked`); đầu mỗi lần mua nhìn 2 lần
    (cất con trỏ trước), đọc lỗi = không mua; (W4) test «dòng Show không đọc được» (exact → không bấm; đối chứng không exact → bấm nhầm);
    (W5) «còn 1 lượt» cách cũ cũng khớp theo dãy từ («Remaining1»); «OK» của «Previous Match Abandoned» thêm `exact`. AI cứu bước (chỉ
    đoạn mở game của «Đăng nhập») không biết quyết định «bấm Consent» của chủ dự án.
  - **Kiểm độc lập `e53ba20` FAIL ở ô tích (đã sửa ở commit sau):** trên ẢNH THẬT của hộp Purpose (chủ dự án chụp; KHÔNG đưa vào repo — có
    User ID) RapidOCR GỘP ô vào dòng → «O I consent to the display of personalized», mép trái dòng x≈327 trong khi ô thật ở x 333–375 → cách cũ
    (mép trái − 1 chiều cao dòng = x≈276) trượt 8/8. Nay `stepexec.find_checkbox` tìm Ô BẰNG HÌNH quanh đầu dòng (mép trái − 3 tới + 2 chiều
    cao dòng, cùng dải dọc): khung viền tối trên nền sáng, cạnh 0,55–1,6 × chiều cao dòng (RapidOCR: dòng gộp ô 51 / không gộp 45–46, ô 42),
    tỉ lệ 0,8–1,25, cả 4 cạnh có nét, VUÔNG (diện tích trong đường viền ≥ 0,82 × khung: ô bo góc thật 0,87; vòng tròn / chữ «O» «o» «Q» ≤ 0,79),
    ruột rỗng, và là NÉT ĐẦU TIÊN của hàng (bên trái ô trống — loại chữ / khung nằm giữa dòng). Không đúng MỘT ô như thế → không bấm đoán, bước
    hỏng (lý do riêng: không có ô / 2 ô / không đứng đầu dòng / ruột không rỗng = có vẻ đã tích sẵn). Bấm tâm ô; kiểm sau bấm = RUỘT ô đổi (≥ 4%
    điểm ảnh đổi màu rõ so với ảnh trước lần bấm đầu — dấu tích mảnh 2 px cũng nhận, nhiễu JPEG 40 thì không) hoặc nút «Consent» hết xám.
    So dòng ô tích: bỏ một ký tự lẻ đầu dòng («O», «0», «D», «Q», «□»…) ở cả chữ dòng lẫn chữ `check`, so lỏng (`text_has` — chịu dính chữ).
    Tại chỗ trên ảnh thật + 11 biến thể (nội suy / JPEG 40–85 / lệch ±6 px / làm nét / làm mờ / thu nửa rồi phóng): 12/12 bấm (354, 274),
    trong ô (kiểm độc lập: 1230/1230 điểm bấm trong ô với chiều cao dòng 28–68, 17 biến thể ảnh); ảnh thật đầu hộp + «Show Ad Rewards?» không
    ra ô nào; chữ «O/D/0/Q/o/I» (Arial, Segoe, MS Gothic, nhiều cỡ) không bị nhận là ô ở chiều cao dòng kiểu RapidOCR (≥ ~1,7 × chữ hoa) —
    chỉ «□» / «口» (vốn là hình ô vuông). Ảnh chụp THẲNG từ iPhone của đầu hộp (đơn 76): tiêu đề đọc thành MỘT dòng ở y 110 (thanh cố định);
    chạy nguyên bước mặc định (nav 2 và nav 5) trên ảnh thật đầu hộp → cuối hộp: lướt 3 lần (664, 447) → (664, 200), trong hộp (x 145–1188,
    y 145–612), tích ô, bấm «Consent». Test: máy giả vẽ đúng hình học ảnh thật (ô BO GÓC — diện tích trong viền ≈ 0,85 như ô thật 0,87 — +
    chữ thật bên phải ô), các ca không «O» / khung sát / dính chữ / `check` ghi kèm «O» / chỉ ô đổi / chỉ nút đổi / dấu tích mảnh 2 px / không ô /
    vòng tròn / hình vuông nhỏ cỡ chữ / 2 ô / khung sau chữ / đã tích sẵn; đột biến (bỏ kiểm vuông, nâng ngưỡng vuông lên 0,9, hạ cạnh tối thiểu,
    nâng ngưỡng ruột đổi, bỏ kiểm ruột rỗng, bỏ kiểm ruột đổi, bỏ «nét đầu tiên», bỏ ký tự lẻ, cách cũ) đều làm test đỏ.
    CÒN MỞ: chưa có ảnh thật lúc ô ĐÃ tích (dấu tích trông thế nào — ngưỡng ruột đổi mới đo trên dấu giả lập); (commit sau `11771d0`, điều
    phối chốt) ô đã tích sẵn lúc vào (lần trước tích xong mà «Consent» hỏng — `stepexec.checkbox_state` → «ticked»: đúng MỘT khung vuông đầu
    dòng, ruột có nét) → KHÔNG bấm ô (bấm là gỡ tích), bấm thẳng «Consent», hộp phải đóng — không đóng thì bước hỏng (ô nhận nhầm là «đã
    tích» → «Consent» còn xám → hộp không đóng → hỏng, không gỡ gì); trên ảnh thật + dấu giả lập (tô xanh / dấu tích 2–3 px / dấu trắng trên
    nền xanh) đều ra «ticked», ảnh thật chưa tích ra «empty»; dấu tích hiện chậm hơn ~2 s thì cú bấm lại sẽ gỡ tích (bị chặn bởi kiểm «hộp phải đóng»); nhãn ô tích bắt đầu bằng chữ
    «D» («Do not show again»…) mà bộ đọc cho khung dòng sát (Vision trên Mac) → chữ «D» cũng qua kiểm vuông → «thấy 2 ô» → bước hỏng, không
    bấm (an toàn; nhãn mặc định «I consent…» không dính).
  - Trình sửa: `shot` / `scroll` / `scroll_max` / `check` / `tap_retry` / `exact` của trường hợp được giữ khi sửa bước; luật giữ mọi trường
    (hiện chú thích «lướt trong hộp / tích ô / trước khi mua»). `ops/may-phu/ipf_patch_data.py` thêm hết các mục trên (đã kiểm như trên).

- **Đợt 2026-12-21 tối (CHƯA commit, CHƯA thử máy thật): giá theo số tiền · ảnh bằng chứng · dùng lại phiên · tự gỡ «mất iPhone» · gói 1 lần
  hoàn phần.**
  - **Giá gói so theo SỐ TIỀN + LOẠI TIỀN** (`app/money.py`, `stepexec.near_targets` / `_line_hits` / `_price_piece`): bước có «chữ đi kèm»
    `{{package.price_text}}` mà đơn có `price` (×100) + `currency` (máy có ví) → dòng khớp khi CẢ DÒNG là một giá có ký hiệu / mã tiền
    tương thích, dấu phân cách hợp số chữ số lẻ (USD đúng 2 số lẻ: «$1,500» KHÔNG phải giá; JPY không có lẻ), chữ số = chữ số mong đợi
    («$0.89» = «0,89 US$» = «0.89US$»). Không có price/currency → so chữ như cũ. Dòng giá là mảnh của số dài hơn / chạm mép → không nhận.
    «Kiểm tra danh mục» (`catalog.match`) dùng cùng luật khi giá có `amount`.
    **⚠ RỦI RO ĐÃ THẤY TRÊN DỮ LIỆU THẬT:** 7 ảnh cửa hàng ¥ thật (`tests/fixtures/efootball-shop-jpy`) đọc MỌI dòng giá MẤT «¥»
    («120», «590», «1,160») → theo luật chặt (chủ dự án / điều phối chốt: thiếu loại tiền = không khớp) máy có ví JPY sẽ KHÔNG tìm thấy gói
    nào (không mua — an toàn, nhưng không chạy được). CHƯA đo: OCR trên máy 04 (ví USD) có đọc được «$» / «US$» không — đo trước khi để máy
    có ví nhận đơn bằng bản này (nếu không đọc được «$» thì mọi đơn của máy đó dừng ở «không thấy ô»). «Kiểm tra danh mục» của máy như vậy
    cũng sẽ báo 0 ô / gói lên web (qua đồng bộ).
  - **Ảnh bằng chứng** (trường `shot` của bước / của một trường hợp «nếu thấy chữ…»): chụp NGAY trước khi bấm (bước chờ chữ: lúc thấy), xếp
    hàng, GỬI ở chỗ an toàn (sau chặng đăng nhập / OTP / vào gói, sau khi lần mua có kết luận — «store» gửi trước «bill», trong `_finalize`),
    mỗi ảnh một lần thử 15 s, lỗi gửi không làm hỏng đơn; giữ đủ số thứ tự cho mọi ảnh bill + 1 ảnh lỗi (web: 30 ảnh / lần chạy). `shot`
    trên bước gõ / bước NGAY SAU bước gõ (mọi chặng) / màn Apple ID / mật khẩu («Sign in», «Password», «Apple ID», «ID Apple», «Apple Account»,
    «Tài khoản Apple», «Touch ID», «Face ID», {{apple…}}; ở giai đoạn mua cả «Đăng nhập» / «Log in»), hay trên bước KHÔNG neo theo chữ (toạ độ
    / phím / ảnh) ở giai đoạn mua / sau khi mua → lỗi cấu hình. Sau kiểm lần 2: giai đoạn mua / sau mua dùng danh sách CHO PHÉP — chỉ ảnh
    `store` / `bill` neo vào chữ màn mua THÀNH CÔNG («You're all set», «Your purchase was successful», «Purchase Successful», «Bạn Đã Hoàn
    Tất», «Giao dịch mua của bạn đã thành công»); ở mọi chặng, từ sau bước gõ cho tới khi có bước chờ / bấm CHỮ không thuộc chữ cấm thì không
    chụp (trừ ảnh neo vào màn mua thành công): bộ chạy dừng máy TRƯỚC khi xin đơn, JobFlow kiểm lại trước khi đăng nhập
    (`stepexec.check_shots`). Kịch bản mặc định: «To Title Screen» → `login` (đọc «transfer your data N more times» → nhật ký + tiến độ
    «còn N lượt chuyển dữ liệu» — chỉ CHỤP trong bước, đọc chữ lúc gửi ảnh sau bước để không làm chậm cú bấm), nút tròn (665, 645) → `game`, «You're all set|Bạn Đã Hoàn Tất» → `store`. Trình sửa bước giữ `shot` khi sửa
    bước «nếu thấy chữ…». Máy phụ: `ops/may-phu/ipf_patch_data.py` (đã kiểm: áp lên `68ccb81:app/defaults/groups.json` ra đúng bản mặc định
    mới, chạy lại không đổi gì). Web cũ chưa biết loại ảnh mới → «error» (vô hại). CHƯA đo: chữ tiếng Việt thật của hộp App Store; hộp
    «Data Transferred» còn hiện lúc chặng vào gói bắt đầu không (§3 ghi có lần nó TỰ ĐÓNG trong lúc con trỏ đang tới nút) — nếu đã đóng thì
    không có ảnh «login» và không đọc được số lượt còn lại (đơn vẫn chạy bình thường).
  - **Dùng lại phiên đăng nhập** (`app/gamesessions.py`, `jobflow._try_reuse` / `_nav_step`; tuỳ chọn kịch bản `orders.reuse_login`, MẶC ĐỊNH
    TẮT — chưa có nút trên giao diện, bật bằng dữ liệu kịch bản sau khi đã chạy thật A→B→A bằng tài khoản thử). Ở màn tiêu đề (hết «đoạn mở
    game», trước khi bấm menu): máy ghi nhớ đúng tài khoản của đơn (băm có muối tên đăng nhập + pool) VÀ User ID trên màn hình (dạng chặt
    `ABCD-123-456-789`, đọc 2 lần giống nhau) khớp, cùng iPhone (băm UDID; không biết UDID → không dùng / không ghi) → bỏ Data Transfer + OTP. Đăng nhập bình thường → xoá ghi nhớ của
    máy ngay ở điểm chặn, ghi lại sau khi tới màn tiêu đề ở chặng vào gói; sổ «User ID → băm» KHÔNG bị xoá theo máy: một User ID dưới hai băm
    (kể cả trên MỘT iPhone: B đăng nhập mà màn tiêu đề vẫn hiện User ID của A) → xoá hết, không ghi. Dùng lại mà tới màn tiêu đề User ID không còn khớp →
    dừng trước khi mua (lỗi máy) và xoá ghi nhớ của máy + tài khoản đó. Bật mà chặng vào gói thiếu bước chờ màn tiêu đề (chỗ kiểm lần 2) →
    lỗi cấu hình, máy dừng trước khi xin đơn (`jobflow.reuse_problem`). User ID trong mọi lời báo / nhật ký đã che («ABCD-***-***-789»), không
    gửi mã trần lên web. Tệp `app/data/game_sessions.json`. TRƯỚC KHI BẬT phải thử thật thêm ca «A chuyển dữ liệu (Data Transfer) về máy của
    mình rồi đặt đơn lại» — dữ liệu game trên iPhone của farm có còn hiện User ID của A dù A đã chuyển đi không. CHƯA đo: User ID có hiện / đọc được ở màn tiêu đề không, dạng thật có
    đúng 4 chữ-3-3-3 không, game có giữ phiên sau khi đóng hẳn + mở lại không.
  - **Tự gỡ «Apple Devices mất iPhone»** (`app/usbheal.py`, `runner._usb_heal`): máy RẢNH, board + Bluetooth tốt mà không chụp được màn hình,
    iPhone vắng khỏi usbmux 2 lần → `taskkill /F /IM AppleMobileDeviceProcess.exe` (chỉ đúng tên đó; chỉ bản Store), chờ 127.0.0.1:27015
    nghe lại (không thì `sysinfo.start_apple_service`), chờ iPhone hiện lại; tối đa 1 lần / 10 phút cho cả máy tính; chỉ khi không máy nào
    khác đang vào đơn (từ lúc xin đơn tới hết đơn; máy rảnh «Chờ đơn» không tính) / chạy kịch bản / điều khiển tay; trong lúc gỡ không máy nào
    xin đơn. Vẫn mất → báo (nhật ký + admin, một lần) bước
    `pnputil /restart-device` bằng quyền quản trị (không tự chạy). CHƯA đo trên máy phụ: tiến trình có tự chạy lại không, có đủ để iPhone hiện lại không.
  - **Gói «1 lần» đã mua → hoàn phần** (tính năng web `unavailable_refund`; web cũ: như trước): tới cửa hàng xong, TRƯỚC khi chạm luồng mua,
    kiểm mọi gói 1 lần; chỉ coi là «đã mua» khi CHỨNG MINH được (danh sách THẬT SỰ trượt — màn hình đổi sau cú lướt — tới cả hai đầu / quét
    hết mà không thấy, đang ở danh sách gói thật — trong lúc lướt thấy trọn một ô gom theo dòng mốc `card_marker`, hoặc màn cuối có trọn
    một ô gói khác của pool (chữ + giá) — không màn nào có chữ của gói mà không giải thích được bằng một gói
    khác của pool, không dòng nào trông như giá của gói) → gói đó
    `unavailable`, mua phần còn → `done`; mọi gói đều vậy → `failed` + `reason: unavailable` (web huỷ + hoàn). Không chắc → lỗi máy, không
    mua gì. Ô cùng chữ gói còn trên màn mà giá lệch (đơn thử 69) → lỗi máy, không bao giờ «đã mua» (cả web cũ).
    **Sửa sau kiểm độc lập (FAIL C1):** trước đây «hai cú lướt liền không đổi» = tới đầu danh sách → cú lướt bị nuốt / banner che ở giữa danh
    sách làm gói CÒN bị báo «đã mua» → web HOÀN TIỀN sai. Nay (`stepexec._sweep_proof`, chỉ khi tìm có chứng minh — `_once_left`): mỗi đầu
    phải được xác nhận thêm `END_CONFIRM` (2) cú lướt vẫn không đổi, màn ở đầu đó KHÔNG có chữ chạm mép phía danh sách còn tiếp (ô bị cắt =
    còn nội dung), và lướt ba lượt tới → lui → tới lại: lượt tới lại phải cho ĐÚNG dãy màn của lượt lui theo thứ tự ngược (quét hết: lui → tới
    → lui). Lệch bất kỳ → không chứng minh → lỗi máy (không hoàn, không mua). Tốn thêm vài cú lướt CHỈ khi không thấy ô. Giới hạn còn lại: danh
    sách bị chặn lướt Ở ĐÚNG chỗ mà màn đó tình cờ không có ô nào bị mép cắt thì vẫn có thể «chứng minh» sai — chưa thấy trên cửa hàng thật
    (ảnh giữa danh sách eFootball luôn có ô bị mép phải cắt).
    **Kiểm lần 2 (FAIL C1'):** lượt 3 bắt đầu từ chỗ lượt 2 dừng nên «c == ngược(b)» đúng cả khi lượt 2 dừng ở đầu GIẢ (một khối 4 cú bị nuốt
    sau cú lui đầu tiên khi bắt đầu ở cuối danh sách là đủ; chặn ổn định ở màn không có ô cắt cũng vậy). «Lướt không đổi» chỉ là tín hiệu ÂM.
    Nay CHỨNG MINH cần thêm hai tín hiệu DƯƠNG (thiếu dữ liệu → không chứng minh → lỗi máy, không hoàn, không mua): (a) đầu «lui» phải có
    một DÒNG đúng bằng CHỮ MỐC ĐẦU DANH SÁCH — luật pool MỚI `list_start` — và đầu «tới» một dòng đúng bằng CHỮ MỐC CUỐI — `list_end` (kiểm
    lần 3: chỉ có mốc đầu thì đầu «tới» dựa danh mục gói thường → sai khi đuôi danh sách toàn gói «1 lần»; mốc so NGUYÊN DÒNG); (b) MỌI gói THƯỜNG (không phải «1 lần», còn bán)
    của pool có giá theo loại tiền của đơn đều đã thấy NGUYÊN Ô trong lần lướt (`JobFlow._catalog_seen`). Lớp cũ (xác nhận đầu, edge_more, ba
    lượt) giữ nguyên. Test: `test_cards` phần 11 chạy đường thật `_once_left` trên ~2700 ca (khối nuốt mọi vị trí, bắt đầu ở cuối, hai khối
    cùng chỗ, chặn ổn định có / không ô cắt, nuốt ngẫu nhiên p 0,1–0,6): 0 ca «chứng minh» sai khi gói còn (logic cũ: có ca sai).
    **⚠ eFootball CHƯA có chữ mốc đầu danh sách hợp lệ:** «Terms of Use» (gợi ý của người kiểm) là đầu trang CỐ ĐỊNH — có ở CẢ 7 ảnh cửa hàng
    thật (`tests/fixtures/efootball-shop-jpy` shop-00…06, y = 28) nên KHÔNG đánh dấu được đầu danh sách; mép trái các trang cũng như nhau (lề
    ~116 px). ⇒ tới khi chủ dự án tìm được chữ chỉ có ở màn đầu danh sách và khai `list_start` cho pool trên web, gói «1 lần» đã mua luôn là lỗi
    máy (không tự bỏ qua + hoàn) — an toàn, nhưng «hoàn phần» chưa chạy cho eFootball. Web cần nhận loại luật `list_start` / `list_end`.
    **Kiểm lần 3 (web thật ĐÃ báo `unavailable_refund`):** pool chưa khai ĐỦ `list_start` + `list_end` (eFootball hiện tại) → tool KHÔNG kiểm
    trước, KHÔNG dùng đường «bỏ qua + hoàn»: chạy Y NHƯ web cũ (mua lần lượt; tới gói 1 lần đã mua thì dừng đơn như bản trước T5 — đối soát nếu
    đã mua gói khác, thất bại «gói đã mua» nếu chưa; KHÔNG tính lỗi máy, máy không tự dừng vì MAX_FAULTS). Hướng sau: lấy màn ĐẦU TIÊN khi vừa
    vào danh sách coin làm mốc đầu — cần đo trên máy thật game có luôn mở danh sách ở đầu không, và tìm chữ chỉ có ở màn cuối.
    (W1) «còn 1 lượt» xét trên ĐÚNG lần đọc màn hình đã chọn ô (`card["found_look"]`),
    không đọc lại — lần đọc sau có thể ra «120» thay «¥120». CẦN CHỦ DỰ ÁN XÁC NHẬN: với
    web có tính năng này, ô gói CÒN mà thiếu chữ «Remaining: 1» nay là lỗi máy (trước: «đã mua / hết lượt»); và gói 1 lần trùng chữ với gói
    thường mà pool không khai giá gói thường (vd Starter «100» với Coin «100») → lỗi máy, không hoàn.
  - Test mới: `test_cards` phần 9 (giá theo số tiền, ảnh cửa hàng ¥ thật), `test_api_mode` phần 43 (gói 1 lần hoàn phần), 44 (ảnh bằng
    chứng), 45 (dùng lại phiên, User ID giả), 46 (tự gỡ mất iPhone, lệnh hệ thống giả), `test_ui_steps` (giữ `shot` khi sửa bước,
    `reuse_login`), `test_wallets` (pool khai giá gói thường cùng chữ). Sau kiểm độc lập (C1/W1–W4): `test_cards` phần 10 (lướt
    bị nuốt 1 / 2 / 4 lần, bị chặn, banner che, danh sách 3–4 trang; «còn 1 lượt» trên đúng lần đọc), `test_api_mode` 44–45 (chữ Apple / bước
    ngay sau bước gõ, ReuseLost, che User ID, thiếu bước kiểm lần 2). Sau kiểm lần 2 (C1' + W3): `test_cards` phần 11 (đường `_once_left`, ~2700 ca
    lướt bị nuốt / bị chặn), `test_api_mode` 43 (pool chưa khai mốc, danh mục có gói chưa thấy), 44 (danh sách cho phép ở giai đoạn mua, «sau
    bước gõ» kéo dài tới bước neo chữ). Sau kiểm lần 3: `test_cards` 10–11 (cần CẢ mốc đầu + cuối, mốc nguyên dòng, t_swept4
    — đuôi danh sách toàn gói 1 lần), `test_api_mode` 43 (pool chưa khai đủ mốc → y như web cũ, không lỗi máy). Kết quả (2026-12-22, cây cuối,
    chạy tuần tự): test_api_mode 731/731, `--old-shop` 635/635, test_cards 112, test_ui_steps 176, test_iphonesetup 127, test_install 29, test_screencheck 39, test_mcp 207,
    test_groups 189, test_aiscreen 103, test_ui_controls 15, test_wallets 102, test_nav 327, test_ocr 128, test_presence 123, test_notify 68,
    và mọi tệp test_* khác (đạt hết).

- **Banner gói sau khi đăng nhập thành công (chủ dự án yêu cầu 2026-12-21) — ĐÃ có cách CHUNG bằng code (tự đóng banner), cộng bản vá dữ liệu
  «Limited Draw» cũ (giữ nguyên):**
  đơn thật NG261221B1AE3 (job 14): khách nhập đúng mã OTP lần đầu, đăng nhập xong; bước 5 «chờ tới Shop» đã xong (thấy «Shop» ổn định 4 s)
  RỒI banner gói «Epic Japan — Limited Draw 150/150» (nút X tròn góc trên phải, «See All», «Product Details», ×1 100 / ×10 900) mới trượt
  vào → bước 6 «Tap chữ Shop» 10 s không thấy → đơn thất bại (chưa mua; đơn về xử lý tay, web chỉ giao tool 1 lần/đơn). Sau khi gõ tài khoản
  khách thì luật luôn bật + AI cứu bước đều tắt (cố ý) nên banner lạ không ai đóng.
  - Đã làm (kịch bản trên máy phụ + `app/defaults/groups.json`, script vá ở scratchpad `ipf_banner.py`, sao lưu `groups.json.bak-banner-*`):
    thêm trường hợp `{"text":"Limited Draw","at":[1278,55]}` vào bước 5, và CHÈN trước «Tap chữ Shop» một bước `tap_if` một trường hợp đó,
    `timeout` 12 (không `until`: canh đủ 12 s vì banner trượt vào SAU khi «Shop» đã hiện) — mỗi đơn chậm thêm ~12 s.
  - Cách chung (code, 2026-12-21): `app/closebtn.py` nhận nút X tròn góc trên-phải BẰNG HÌNH (so mẫu X nhiều cỡ + nét tương phản + vòng
    quanh X một màu đều — lọc chặt, thà bỏ sót còn hơn bấm nhầm); `stepexec.close_banner` — chỉ khi bộ chạy bật (`banners_on`, JobFlow bật
    quanh `_phase("nav")` DUY NHẤT; tắt ở đăng nhập / OTP / bấm gói / MUA / sau mua / kết thúc) và không `money(nav)`: bước hỏng mà chưa
    đụng máy (hoặc màn hình khác ảnh mẫu) → thấy X ở CÙNG chỗ trên hai ảnh cách 0,6 s → bấm (kiểm lại X lúc con trỏ tới) → làm lại bước;
    không có X thì nút chữ trọn dòng «Continue» (cũng phải thấy đúng chỗ ở hai lần nhìn); tối đa 2 lần mỗi bước (từ `f3f3ed7`: đóng tới khi thấy chữ của bước, bỏ bước riêng «Limited Draw»); nhật ký máy ghi «đóng banner: đã bấm …». Luật luôn bật vẫn thử trước.
    Đo: ảnh thật — banner «Limited Draw» chụp lại trên iPhone 04 (máy phụ, chạy bộ nhận tại chỗ: (1278,55)), hộp khảo sát trong tài liệu
    luồng nạp → thấy đúng; 26 màn không có X (tài liệu + trang KONAMI + màn chính / Shop / tiêu đề / hộp lỗi trên iPhone 04) → không thấy gì.
    Nút X giả lập (nhiều cỡ / màu): ~93–97% nhận được. Tests: `test_api_mode` banner_tests + phần 1 (chỉ bật ở chặng vào danh sách gói).
  - Đã vá tiếp các chỗ hở mà lần kiểm độc lập (2026-12-21, PASS WITH NOTES) nêu: (1) con trỏ ĐÈ lên nút X ở ảnh của hàm kiểm (Nav không
    vá được chỗ con trỏ — thử trên ảnh thật: nhận lại nút X hỏng) → so CẢ màn hình trừ chỗ con trỏ với ảnh lúc thấy X đứng yên
    (`closebtn.same_except`) VÀ vành sát quanh nút ngay ngoài chỗ con trỏ có thể phủ (`same_ring`, ≤ 1%): không đổi = banner còn → bấm;
    đổi = không bấm. Chỉ chắc khi banner ĐỨNG YÊN — banner có hiệu ứng chuyển động thì không qua → không bấm (an toàn, đơn hỏng như cũ);
    hướng gốc nếu còn gặp: đưa con trỏ ra khỏi nút, nhận lại X trên ảnh sạch rồi quay lại (như hover_park của Nav). (2) Banner tự đóng lúc con trỏ đang tới (chưa bấm gì) → làm
    lại bước. (3) Banner trượt vào ĐÚNG lúc bấm «Shop» → bước sau hỏng → đã BẤM ĐÓNG banner → bấm LẠI bước «bấm chữ» ngay trước MỘT lần
    (`stepexec._rewind_ok`: không biến, không ô gói, không bước bỏ qua; chỉ khi bước hiện tại CHƯA đụng máy; mỗi bước làm lại phải khớp
    ảnh mẫu — `_screen_matches`, không AI / không tạm dừng) → làm lại bước. Cú bấm rơi vào thân banner mà game sang trang khác (không có
    nút X để đóng) thì vẫn hỏng như cũ. (4) Bước cuối chặng (bước 10) đổi `wait_text`
    «Product Details» → «Terms of Use» (banner «Limited Draw» cũng có «Product Details»; «Terms of Use» chỉ ở đầu trang coin — có trong ảnh
    shop thật `tests/fixtures/efootball-shop-jpy`); máy phụ vá `app\data\groups.json` bằng `ops/may-phu/ipf_patch_data.py` (CHỈ khi app đã
    đóng; ghi qua tệp tạm; sao lưu `groups.json.bak-data-*`; chạy lại không sao). (5) Bộ nhận chặt thêm: nền trong ô xa nét phải trơn, hai nét đều nhau (logo «X» nét dày nét mảnh → loại),
    nối dài ngoài đầu nét phải là nền (mũi tên chéo có đầu → loại); nút sát mép (còn ≥ 70% vòng) vẫn nhận. (6) «Continue» cũng phải đứng
    yên hai lần nhìn. (7) Cú bấm đóng banner ở bước kiểm màn hình tính vào «đã đụng máy».
  - Còn lại (không vá được bằng code / cố ý): chưa chạy trên đơn thật có banner (banner chỉ hiện lần vào đầu tiên trong ngày — thử khi có);
    mũi tên chéo đầu cực nhỏ (≈10% độ dài) và X trần trên mảng màu trơn được coi là nút đóng; X trần trên ảnh có hoa văn bị bỏ qua; banner
    hiện trong giai đoạn mua không được đóng (cố ý — mua không tự bấm). Chặng «nav» gồm cả màn tiêu đề (bước 1–5) và trong Shop (8–10) — đều
    sau khi đăng nhập, chưa mua (đúng yêu cầu «sau khi đăng nhập»). Nút X giả lập ~90% nhận được (chặt hơn để không bấm nhầm).
  - Lúc lấy dữ liệu trên iPhone 04 (2026-12-21, tài khoản thử của admin): game báo «Unable to Purchase — Error code: 3-26-1-27» khi mở danh
    sách Coins, rồi «eFootball server timed out (C_YPRH_0027)» / «Currently Not Logged In» → bấm «Log in» (đăng nhập lại máy chủ game, KHÔNG
    phải Data Transfer) là vào lại được. Lỗi 3-26-1-27 cần chủ dự án xem (mạng / ví Apple của máy 04?) trước khi máy 04 nhận đơn thật lại.

- **Hộp iOS «Require password for additional purchases» không nhận cú bấm (đơn thử NG26122173FDC, đơn 70, job 16, 2026-12-21):** sau
  «Sign In» (Apple đã nhận mật khẩu — rất có thể ĐÃ trừ 0,89 USD) iOS hỏi «Require password…»; tool bấm «Always Require» 2 lần — nhật ký
  con trỏ (`app\data\debug\tap` trên máy phụ): đích (376,771), con trỏ đứng (376,768), qua phép thử đi-về, board báo đã bấm — hộp KHÔNG
  đóng → không thấy «Purchase Successful» 60 s → đơn «chờ đối soát», máy 04 ON HOLD. Cùng họ với hộp «lưu mật khẩu» (chỉ đóng bằng phím).
  ĐO LẠI sau khi gỡ giữ (chủ dự án nhờ, ~17 phút sau): phím Enter qua board KHÔNG đóng hộp; bấm «Always Require» một lần (farm tap) thì
  ĐÓNG ngay → game hiện «Unable to Purchase — An unexpected error has occurred. Error code: …» (cùng lỗi 3-26-1-27 lúc chiều), coin vẫn 8
  (game KHÔNG cộng coin). Nhiều khả năng: hộp không nhận thao tác trong lúc giao dịch còn treo chờ máy chủ (máy 04 lúc đó còn «server
  timed out» / 3-26-1-27); giao dịch hỏng xong hộp mới bấm được. Apple có trừ tiền không: CHƯA biết — xem lịch sử mua của Apple ID máy 04.
  Code giữ trường `then_key` (bước «nếu thấy … thì bấm»: lần làm lại nhấn phím, nhìn lại ngay trước khi nhấn; cú pháp trình sửa «=> bấm |
  phím X») nhưng KHÔNG dùng cho hộp này (Enter đã đo là không ăn). Việc của tool ở ca này: đưa đơn sang «chờ đối soát» là ĐÚNG (không biết
  Apple đã trừ chưa). Gốc phải xử lý: lỗi 3-26-1-27 / mạng của máy 04 trước khi cho nhận đơn thật.
  Hộp mua của App Store hiện DỌC trên iPhone 8 (iOS vẽ màn mua theo chiều dọc ở máy không phải Plus) — không đổi được, tool đã xử lý dọc.
  Gốc hơn (chưa làm): đặt sẵn Cài đặt → Apple ID → Phương tiện & Mục mua → Cài đặt mật khẩu = «Luôn yêu cầu» ở bước Setup mỗi máy để hộp
  không bao giờ hiện.

- **Đơn đầu tiên máy tự nạp TRỌN (2026-12-21):** NG261221A45D6 (đơn 71, job 17), máy 04, bản `5f7ff33`: đăng nhập → vào trang coin
  → mua «100 Coin» $0.89 → «Nạp đủ 1 gói», web hoàn tất đơn (sau khi giá USD sửa thành «$0.89» và hộp «Require password» đã được chọn
  «Always Require» bằng tay). Sau đó máy phụ lên `68ccb81` (code + `ipf_patch_data.py` bước 10 «Terms of Use»), máy 04 «Chờ đơn» lại.
  Đơn nhiều gói: tool đăng nhập MỘT lần rồi mua lần lượt từng gói × số lượng (chưa chạy thật với >1 lượt mua); nhiều ĐƠN riêng cùng tài
  khoản = mỗi đơn đăng nhập lại (tốn lượt Data Transfer — tool chưa dùng lại phiên). Gói 500 / 10.000 coin chưa khai giá USD.

- **Giá gói so bằng CHỮ — cần sửa tool (chủ dự án xếp lịch, 2026-12-21) — ĐÃ LÀM ở tool (đầu §4, chưa commit / chưa đo máy thật):** đơn thử NG2612218A790 (đơn 69, job 15) đăng nhập + vào trang coin
  được nhưng không tìm ra gói «100 Coin»: web khai giá USD «0.89US$», game ghi «$0.89» → `cards.line_has` tách từ «0 89us» ≠ «0 89» → lướt
  hết 10 lần không thấy, dừng trước bước mua (không mua). Đã tạm sửa DỮ LIỆU web (giá USD của gói 241 = «$0.89»). Hướng sửa gốc ở tool: so
  giá theo SỐ TIỀN + loại tiền (đọc «$0.89» / «0.89US$» / «US$0.89» → 0,89 USD, so với `prices[cur].amount`) thay vì so nguyên chữ.
  Cùng lần đó: tài khoản thử có ô KHUYẾN MÃI «190» coin (Paid 97 + Free 93, «Remaining: 1») cùng giá $0.89 — chủ dự án chốt: đó là gói
  KHÁC, chỉ mua đúng ô «100» coin $0.89 (ô này có ở chỗ khác trong danh sách). Đừng nới chữ nhận diện gói thành «100|190».

- **Đơn thử còn trên shop thật (2026-12-21):** NG261221B1AE3 (đơn 68) là tài khoản thử của admin, KHÔNG phải khách thật — chủ dự án sẽ tự
  đăng nhập lại trên iPhone 04 để lấy dữ liệu banner; đơn còn `pending` (chưa mua). Máy 04 để «nghỉ» cho tới khi chủ dự án báo xong, rồi mới
  `farm start` lại. Đơn 66 (NG261221509F1) + 67 (NG261221F4984): admin đã huỷ + hoàn (mỗi đơn đúng MỘT bút toán `refund` +40.000đ).
  Đơn 63 để nguyên theo ý chủ dự án. Đơn 69 (NG2612218A790) + 70 (NG26122173FDC) — đơn thử của chủ dự án: job 16 chốt đối soát «chưa nạp» (`ToolJobRepository::resolve
  manual` — nhả tiền tạm giữ ví máy 04), rồi huỷ + hoàn cả hai (mỗi đơn đúng MỘT bút toán `refund` +40.000đ). Nếu lịch sử mua Apple ID máy
  04 có giao dịch 0,89 USD lúc ~19:27 ngày 21/12 thì ví máy 04 trên web lệch 0,89 USD (đã nhả giữ) — chủ dự án kiểm.

- **Fix OTP trang cuộn (§3, 2026-12-21) — chưa thử trên trang KONAMI thật:** (1) OCR có đọc được «Done» trên thanh phụ bàn phím không, bấm
  vào có đóng bàn phím không; (2) cú vuốt `flick down` bắt đầu ở 0,32 chiều cao — có rơi vào ô mã / công tắc «Skip…» không (kéo thì thường
  là cuộn, chưa đo); (3) ô của KONAMI: con trỏ vào ô được bấm hay ô trống đầu tiên, xoá lùi ở ô trống có lùi về ô trước không, Tab có đi
  qua từng ô không — cách dọn dựa trên giả định đó (máy giả mô phỏng cả hai kiểu chuyển ô); (4) ngưỡng 80% từ của mốc chưa đo trên ảnh thật:
  mốc chụp sau khi gõ + chờ đứng yên; nếu trang còn trượt / cuộn tiếp SAU lúc đó (vd sau Enter trang báo sai rồi cuộn chỗ khác) thì trang mã
  có thể không được nhận ra → đơn hỏng như trước (không bấm / gõ bừa); (5) web shop cần gửi `otp.digits` trong pool (và chặn ở ô nhập của
  khách) — tool đã đọc, web chưa có thì như cũ; (6) **web cũ (chưa gửi `digits` — production lúc sửa)**: bong bóng «Fill out this field»
  bị tính là «game trả lời» → xin khách mã mới + tính `unaccepted` (không gõ lại cùng mã) → khách đưa mã thiếu số HAI lần thì đơn kết thúc
  là LỖI MÁY (sai về bản chất — do khách). Hết khi web gửi `digits` (web đang làm); (7) `_otp_clean`: số đứng riêng trên TRANG (không phải
  thanh trạng thái) đổi theo thời gian (vd đếm ngược «gửi lại mã» dạng «59») → bị coi là «ô chưa sạch» → không gõ (hỏng về phía an toàn);
  ô còn số trùng đúng một số đứng riêng in sẵn mà số in sẵn đó lúc này khuất thì lọt; ngưỡng 5% thanh trạng thái chưa đo trên ảnh thật;
  (8) **web cũ + mã khách đưa DÀI hơn số ô thật** (vd 7 số cho 6 ô): (a) lần gõ đó số thừa rơi mất → KONAMI nhận mã BỊ CẮT (6 số đầu — mã
  khách không hề đưa, mất một lượt thử của tài khoản); (b) lần gõ sau: Tab theo «mã dài nhất đã gõ» đi ra khỏi dãy ô, dọn không sạch →
  `_otp_clean` chặn, đơn dừng là lỗi máy (không gửi mã lẫn). Hết khi web gửi `digits`; (9) mốc «game trả lời» vẫn chụp TRƯỚC khi gõ (cố
  ý — xem docstring `_otp_phase`); (9b) mốc «ô trống» chỉ được CHE số nằm trên dòng CÓ CHỮ CÁI (không có vị trí dòng: chỉ cụm nhiều
  số) — số trên dòng chỉ có số (đúng dạng dãy ô) hay số một chữ số khi không có vị trí dòng mà xuất hiện lúc kiểm thì LUÔN là «ô chưa
  sạch». Hệ quả: trang có dòng chỉ gồm số in sẵn / đổi theo thời gian (vd đếm ngược «59» đứng riêng) → không bao giờ gõ lại được, đơn
  dừng (an toàn); ngược lại số trong ô mà bộ đọc gộp chung một dòng với chữ cái của trang thì vẫn có thể bị che bởi đúng số đó in sẵn trên
  dòng chữ — cần đo bộ đọc thật tách dãy ô thành dòng riêng không (mục 10); ngược lại chữ in sẵn lúc đọc được lúc không → đơn dừng (an
  toàn). **Cần đo trên máy thật:** (10) OCR có đọc được chữ số trong TỪNG ô mã không (đọc tách hay gộp «999999»,
  có sót ô nào không) — `_otp_clean` dựa vào đó; (11) giờ / % pin có hiện trên trang KONAMI khi máy ở chiều NGANG không (game ngang, trang
  web có thể dọc / ngang), và dòng thanh trạng thái có nằm trong 5% trên cùng ảnh không.

- **Sau đợt 2026-12-21 (đã lên thật):** (1) đơn thật ĐẦU TIÊN tới trang mã OTP: xem ảnh máy chụp có ô «Skip two-factor … 180 days» đã tích
  chưa (chưa có bước tích); (2) xem dòng số đo `hover_park` trong trace của cú bấm «Login» ở đơn thật (lần thử 2026-12-21 qua được, chưa
  biết qua đường thường hay `hover_park`); (3) khai giá USD cho các gói eFootball khác ngoài «100 Coin» (form gói của game trên web) —
  không thì máy không nhận; (4) tool tự phát hiện + tự gỡ «Apple Devices mất iPhone» trên máy phụ (restart app → nếu vẫn mất thì
  `pnputil /restart-device`, cần quyền quản trị) hoặc ít nhất báo admin — mức 1 + báo ĐÃ LÀM (đầu §4); (5) luật `login_refused` (hết lượt Data Transfer, «Data transfer
  failed») chủ dự án khai ở cấu hình game trên web — chữ đang là đoán; (6) gán iPhone 8 thứ hai trên máy phụ cho board 05 (Probe/Setup).

- **Board iPhoneFarm-06 trên laptop có lúc IM LẶNG hoàn toàn (2026-12-19, khoảng 10 phút, rồi tự chạy lại) — chưa rõ nguyên nhân.** Lúc im:
  cổng CP2102 có mặt, không chương trình nào giữ cổng, nhưng ESP32 không trả lời `whoami`, nhấn reset qua RTS không in dòng khởi động nào,
  `esptool chip_id` báo «No serial data received»; app báo «board KHÔNG thấy». Khoảng 10–15 phút sau board trả lời lại bình thường
  (`farm health`: KHOẺ, lý do reset «sw», BLE rớt 0) — không ai nạp lại gì. Điều đáng ngờ (suy đoán, chưa chứng minh): cú nhấn reset qua
  RTS không ra dòng khởi động của ROM ⇒ đường reset tự động của board / cổng này có thể không ăn, tức `boardhealth.hard_reset` có thể không
  cứu được board khi firmware treo ở máy này. Lặp lại thì ghi giờ + `farm health` ngay sau khi board sống lại.

- **Vì sao đường chụp nhanh hỏng rồi lệnh chụp dự phòng treo (2026-12-16, ngay sau khi iPhone khởi động lại + mount DDI) — chưa rõ.**
  Bản sửa chỉ chặn treo (hỏng rõ ràng sau tối đa ~65 s); chưa tái hiện lại được. Bản app CÀI SẴN trên laptop (`%LOCALAPPDATA%\iPhoneFarm`,
  máy chủ MCP `iphone-farm` chạy từ đó) còn gán board 06 với iPhone CŨ và là code cũ → cập nhật bản cài / gán lại máy trước khi dùng MCP.
- **Nút «Proxy» chưa thử trên máy thật đợt này** (đổi cấu hình mạng của iPhone — cần chủ dự án đồng ý).

- **Dữ liệu kịch bản «nạp Efootball» đã sửa trên laptop (xem §3) — các máy / bản cài khác còn bản cũ** (máy phụ: bước 7 chờ 15 s, chưa
  có chữ tiếng Anh, còn bước ảnh mẫu nút menu) → đồng bộ trước khi chạy ở đó. Các máy đã «Setup» trước 2026-12-16 phải chạy lại «Setup»
  (tắt tự viết hoa của bàn phím ngoài) — không thì email / mật khẩu có thể bị viết hoa chữ đầu.
- **Chặng nav (đã đăng nhập sẵn, từ màn tiêu đề tới «Product Details»): 118 s.** Bước 5 (hộp thoại sau khi vào game) 40 s lúc thường;
  118–136 s chỉ ở lần vào ĐẦU sau Data Transfer (game tải dữ liệu mới + loạt hộp thưởng). Bước 6 «bấm Shop» mất ~30 s.
- **`hidden` (xem §3) có thể tốn thêm một cú nhích làm mới** ở màn hình có mảng sáng lớn khi con trỏ rê tới (không ghép được con trỏ
  theo lệnh + ảnh đổi > 8%). Chỉ tốn thời gian, có chặn trên (`REFRESH_MAX`); chưa gặp trên máy thật.
- **Đích nằm TRONG banner nhỏ đang đổi slide: giả lập bấm trúng 9/12 lượt** (3 lượt còn lại từ chối bấm, không bấm sai). Trước là 0/12.
- Mọi số đo bám con trỏ đợt này chỉ trên MỘT iPhone 8 (iOS 16.7) cắm laptop; chưa chạy lại trên máy phụ / máy khác đời.
- **Luật pool `efootball-ios` đã đối chiếu với màn thật (2026-12-17) — nhưng bằng BẢN LƯU ở gateway cũ trên laptop**
  (`Web-topup-gateway/storage/gateway.sqlite`, pool sửa lần cuối 2026-11-27), dùng đúng `stepexec.norm_text` + `jobflow.match_rule`:
  «Data Transferred» (màn thật) → khớp `login_success`; «Two-Step Verification» (màn thật) → khớp `need_otp`; menu «Data Transfer» lúc
  chưa đăng nhập và «Product Details» → không khớp luật nào (không nhận nhầm). Đủ luật bắt buộc. CHƯA đối chiếu với pool trên shop
  đang chạy thật (tool trên laptop trỏ `localhost:8765`, không có gì nghe ở đó; shop dev trong WSL cổng 8101 không có pool eFootball) —
  nếu luật trên shop thật đã sửa khác bản lưu này thì phải so lại. Luật `logged_out` («KONAMI ID / E-mail address») cũng khớp chữ
  đọc từ trang đăng nhập KONAMI thật (mở trang rồi bấm Cancel, không đăng nhập).
  Chủ dự án (2026-12-17) chấp nhận bản lưu này là luật hiện hành và chốt phạm vi kiểm là iPhone 8 trên laptop («máy này luôn»).
  `localhost:8765` chính là GATEWAY CŨ (đã bỏ 2026-12-07): khoá tool đang lưu trên laptop khớp khoá tool trong `gateway.sqlite` đó, mã nguồn
  gateway không còn (chỉ còn `storage/`). Tức bản luật đã so là dữ liệu của đúng nơi tool đang trỏ tới — nhưng tool trên laptop CHƯA
  được trỏ sang shop (shopgame_v7); muốn nhận đơn thật ở máy này phải nhập địa chỉ + khoá shop trong Cài đặt.
  Hợp đồng tool ⇄ shop đã chạy lại trên code này với shop dev THẬT (stack Docker trong WSL của laptop, cổng 8101, `smoke_shop.py` +
  fixture): 20/20 — khoá sai 401, pools / pool (ô đăng nhập, gói, giá, luật), sync, claim, xin + đọc OTP, ảnh bill, done, ví. Shop dev
  này không có pool `efootball-ios` (fixture dựng game «smoke-efootball» rồi dọn).
  **Đối chiếu trên VPS (2026-12-17, qua SSH từ laptop, chỉ đọc):** cơ sở dữ liệu gateway trên VPS có đúng pool `efootball-ios` với 10 luật
  GIỐNG HỆT bản trên laptop → khớp màn thật như trên (logged_out / need_otp / login_success; không nhận nhầm). Gateway trên VPS không còn
  phục vụ (tên miền không trả lời, sqlite sửa lần cuối 2026-11-28). Shop đang chạy trên VPS chỉ có game nối tool `idv`, CHƯA có game
  nối farm nào → pool eFootball chưa tồn tại trên shop; khi tạo bên shop phải nhập lại luật (chép 10 luật này) rồi so lại.
  **Nối tool ⇄ shop thật (2026-12-17 chiều, theo yêu cầu chủ dự án):** web shop trên VPS (thư mục `shopgame`) cập nhật từ `5e6dd6c` lên
  `e1068be` (sao lưu DB + uploads trước; migration áp hết, 0 còn treo; reload PHP-FPM; trang chủ 200, `/api/tool/farm/ping` 401 khi sai khoá).
  Game «eFootball Coin In-Game IOS» (slug = mã pool `goi-in-game-ios`) nối farm bằng đúng hàm của website (`FarmTool::configFromInput` /
  `packageFromInput`, `ToolConnector::generateKey`): 10 luật chép từ pool cũ, OTP 300 s × 3, ảnh bill bắt buộc, tiền CHF, 14 gói gắn mã +
  chữ OCR + giá CHF theo bảng gói của gateway cũ; **`tool_auto = 0`** (đơn KHÔNG tự sang tool — admin phải bấm «Giao cho tool»).
  Tool trên laptop: Cài đặt trỏ sang shop + khoá farm mới (bản cũ: `settings.json.bak-gw-*`); kịch bản «nạp Efootball» đổi pool
  `efootball-ios` → `goi-in-game-ios` (bản cũ: `groups.json.bak-pool-*`). Kiểm bằng client của tool: ping ok; pools thấy pool; pool trả đủ ô
  đăng nhập (username / password), OTP, 14 gói, 10 luật — `jobflow.validate` «đủ cấu hình»; luật lấy TỪ SHOP khớp màn thật (logged_out /
  need_otp / login_success, không nhận nhầm); sync + heartbeat ok; claim khi không có đơn → `job: null`. CHƯA chạy một đơn thật qua
  shop (cần đơn đã thanh toán; bước MUA không chạy).
  Sau đó (cùng ngày): đối chiếu hợp đồng với mã shop mới nhất (`e1068be`, 12 lệnh `/api/tool/farm/*` trong `public/index.php`) — client
  `app/gateway.py` khớp, không phải sửa code. Hai chỗ CẤU HÌNH khiến laptop chưa nhận đơn được đã sửa: iPhoneFarm-06 chưa nằm trong nhóm
  «Efootball ip8» (đã thêm; bản cũ `groups.json.bak-dev06-*`), và pool của kịch bản (ở trên). `presence.Reporter.once()` thật báo lên shop:
  shop ghi máy iPhoneFarm-06 «rảnh» ở pool `goi-in-game-ios` + kịch bản «nạp Efootball» (orders, 36 bước). Máy chưa khai ví → tool xin đơn
  không kèm kiểm tiền (`wallets.claim_info` trả None) — muốn shop chỉ giao đơn vừa túi thì khai ví CHF cho máy trong tool.
- Máy phụ: game eFootball đã được thiết lập lại từ đầu (quốc gia United Kingdom, năm sinh mặc định, tài khoản game mới — theo lời chủ dự án
  «điền bừa tạo tk mới»); đang dừng ở trang nhập OTP.

0. **Đã đo trên máy thật (2026-12-09, máy Windows phụ, board iPhoneFarm-06 + iPhone 8, code `6e12dd9`).** Chạy `pointerfix.make_visible`
   bằng script (không qua giao diện):
   - **6/6 lượt đạt** (`ok=True`).
   - Cài đặt mở sẵn ở trang Pointer Control: ~13 s / lượt, cả khi bật lẫn tắt đường nhanh (4 lượt xen kẽ: 13,2 / 13,9 / 13,2 / 13,1 s).
   - Cài đặt mở ở một trang khác: 74,5 s. Đi tới trang Accessibility mất 29,5 s, rồi tới Pointer Control mất 25,5 s.
   - Trên máy phụ đó, RapidOCR chỉ mất ~0,7 s / lần đọc (laptop i5-1135G7 mất ~5 s). Nên ở máy CPU mạnh, đường nhanh gần như không đổi
     thời gian; phần lớn thời gian nằm ở di con trỏ + chụp màn hình. Đường nhanh có lợi rõ ở máy yếu.
   - **Nút «‹» trên thanh điều hướng không bấm được bằng con trỏ:** iOS hút con trỏ vào nút trên thanh điều hướng (con trỏ biến mất,
     nút sáng lên) → `nav._tap_at` 34 lần nhìn không thấy con trỏ, hỏng ~20 s mỗi lần. Đã sửa: `pointerfix.go_back` nhấn **⌘[**. Trong
     Cài đặt iOS phím này về **thẳng trang gốc** (không phải lùi một trang — đo thật), nên bên gọi phải nhìn lại trang. «Con trỏ» không
     còn quay lại sau khi chọn màu (iOS lưu ngay). Đo lại từ trang gốc: đổi viền sang vàng 101 s ok, đổi về xanh 89,6 s ok.
   - Các nút khác trên thanh điều hướng (vd «Sửa», «Lưu» trong iphonesetup) có thể dính cùng vấn đề — chưa đo.
   - **Đo sau khi sửa (code `25b0e21`, từ trang gốc Cài đặt):**
     - «Con trỏ» 4/4 lượt ok, xen kẽ có / không đường nhanh: 78,5 / 71,3 / 75,8 / 74,2 s.
     - Đường nhanh giảm số lần đọc bằng RapidOCR (7–8 lần thay vì 11) và thời gian đọc (5,9–7,2 s thay vì 8,3–10 s), nhưng tổng thời
       gian không đổi rõ — phần lớn là di con trỏ + chụp màn hình.
     - «Setup» trọn vẹn: ok, 124,4 s, không phải khởi động lại (máy đã sẵn sàng). Phần kiểm bàn phím chiếm 92 s.
     - **Chia thời gian một lượt «Con trỏ» từ trang gốc (74,8 s, các mục lồng nhau nên cộng lại > tổng):**
       - đưa con trỏ tới đích (`nav._tap_at`): 4 lần, 28,2 s (~7 s mỗi lần);
       - lướt (`nav.swipe`, gồm đưa con trỏ tới điểm đầu): 2 lần, 17,9 s (~9 s mỗi lần) — lướt tìm «Accessibility» trên trang gốc;
       - `stepexec._sleep` (chờ đứng yên / nhìn lại): 20 lần, 18,0 s;
       - chụp màn hình: 53 lần, 13,6 s (~0,26 s mỗi lần trên máy này);
       - đọc chữ RapidOCR: 7 lần, 6,7 s; cất con trỏ: 10 lần, 2,0 s.
       - Muốn nhanh hơn thì phải sửa ở `nav._tap_at` (số ảnh mỗi lần đưa con trỏ) và các lần chờ cố định — ảnh hưởng mọi kịch bản
         (cả eFootball), phải đo lại trên máy thật trước khi đổi.
   - Trên máy phụ: bản code thử ở `~/ipf-dev` (chạy bằng môi trường Python của bản cài). iPhone được gán cho 06 trong bản dữ liệu chép
     riêng ở đó; dữ liệu của bản cài giữ nguyên.
1. **Đo tốc độ trên máy thật bằng giao diện (đo lại theo bảng lịch sử).**
   - Cắm board ESP32 và iPhone, mở khoá iPhone.
   - Mount ảnh đĩa Developer (iOS 16 cần thì mới chụp màn hình được):
     ```
     .venv/Scripts/python -c "import sys; sys.path.insert(0,'app'); import ios, iosdev; u=ios.list_connected()[0]['udid']; print(iosdev.mount_ddi(u))"
     ```
     hoặc bấm «Mount» trên app.
   - Bấm «Con trỏ» trên app, xem tab Lịch sử theo máy.
   - **Mốc trước khi sửa:** mỗi bước «Tap chữ … (chưa thấy thì lướt lên)» mất 44 s – 1 phút; «Màu/Color» 15 s, «Lục/Green» 8 s.
2. **Lướt tìm vẫn chậm ở màn CHƯA thấy chữ.**
   - Màn nào đường nhanh không thấy thì vẫn đọc lại bằng RapidOCR (~5 s) cho chắc.
   - Hướng có thể làm sau khi đo: biết chắc máy đang tiếng Anh (Setup đặt English; hỏi ngôn ngữ qua USB bằng `iosdev.get_language`) thì tin cả lần «không thấy» của đường nhanh.
   - **Phải đo trước:** OCR Windows có lúc đọc cụt chữ trên nền hình nền («Reminders» → «Reminde»).
3. **Chi phí khác mỗi bước:**
   - chụp màn hình ~0,7 s / ảnh (iPhone nén ảnh, khó giảm);
   - mỗi lần đưa con trỏ tới đích cần nhiều ảnh (`nav._tap_at`).
4. **Bản cài cũ trong `%LOCALAPPDATA%\iPhoneFarm`.**
   - Lệnh `farm` trong PATH (và MCP khi Claude khởi động) có thể trỏ vào bản cài này thay vì repo.
   - Dữ liệu của bản đó còn gán board với iPhone cũ → MCP báo «iPhone chưa cắm» dù app repo thấy máy.
   - Cách xử lý: dùng `./farm.bat` của repo, hoặc sửa cấu hình MCP trỏ vào repo. Chưa quyết.

## 5. Quy tắc làm việc (chủ dự án đặt)

**Giao tiếp**
- Trả lời bằng **tiếng Việt**. Comment trong code bằng tiếng Việt.

**Commit / push**
- Làm xong thì **commit + push** (repo này, nhánh main).
- Trước khi commit **code**, cho một agent kiểm tra độc lập (chỉ báo cáo, không sửa file).
  - Kiểm theo hướng: sửa đúng gốc, không vá triệu chứng, không bỏ dở.
  - Không cần với thay đổi chỉ có docs / test.
- **Quét diff trước khi push.** Không commit:
  - tên người / Apple ID, email;
  - UDID iPhone;
  - tên wifi, địa chỉ IP nội bộ, tên máy tính;
  - ID người chơi trong game;
  - file `app/data/*` (khoá, ví, token), `Web-topup-gateway/`, `Web-topup-gateway.zip`, `storage/`, `.env`.
- Test dùng tài khoản giả `example.com`.

**Bí mật**
- Không in token / API key ra màn hình (luôn che).

**Tiền thật và máy thật**
- **Không bao giờ chạy bước MUA.**
- Hỏi trước mọi việc tốn tiền hay đổi dữ liệu thật.
- Không tự gõ mật khẩu Apple ID.
- Không chạy test song song khi đang đo thời gian trên máy thật.

**Repo web nạp (`shopgame_v7`)**
- Push / merge / xoá dữ liệu / đụng môi trường thật đều phải hỏi trước.
- Làm trong worktree + nhánh riêng.

**Bẫy trên Windows**
- File có thể là CRLF: script sửa file phải giữ nguyên kiểu xuống dòng.
- `node -e` dài quá → WinError 206 (dùng `app/tests/nodejs.py`).
- Tạo symlink cần quyền → test tự bỏ qua.
- **Test phải chạy với `PYTHONUTF8=1`** (như các lệnh ở §6): thiếu thì Python dùng bảng mã cp1252 của Windows, in / đọc chữ tiếng Việt
  (✓ ✗, «…») hỏng — test báo lỗi oan hoặc chết vì UnicodeEncodeError. `test_api_mode.py --old-shop` cũng vậy.

## 6. Chạy

```bash
# app (cửa sổ)
PYTHONUTF8=1 .venv/Scripts/python app/gui.py          # Windows
./run                                                  # Mac

# một file test
PYTHONUTF8=1 .venv/Scripts/python app/tests/test_ocr.py

# cả bộ (tuần tự, ~10 phút)
for f in app/tests/test_*.py; do PYTHONUTF8=1 .venv/Scripts/python "$f" 2>&1 | grep -E '✅|❌' | tail -1; done

# điều khiển máy qua app đang mở
./farm.bat devices | screen <máy> | status | --help
```

Gói cần trên Windows: `requirements-windows.txt` (đã gồm `winrt-*` cho đường nhanh OCR). Phiên bản ghim: `packaging/constraints.txt`.
