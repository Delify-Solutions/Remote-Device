# iPhone Farm Manager

Đọc `HANDOFF.md` trước khi làm: dự án là gì, việc đang dở, quy tắc làm việc (trả lời tiếng Việt, không chạy bước MUA, quét bí mật trước khi push — repo PUBLIC).
Nhật ký cài đặt / bài học máy thật: `SETUP.md`.

## Vận hành từ máy mới (VPS shop + máy phụ) — làm theo đúng thứ tự

Repo PUBLIC: KHÔNG ghi vào repo địa chỉ IP, tên miền, khoá SSH, mật khẩu, token, UDID, email khách. Những thứ đó hỏi chủ dự án / đọc tại chỗ.
Script hỗ trợ nằm trong `ops/` (chạy bằng Git Bash từ gốc repo).

### 0. Chuẩn bị máy mới (Windows)
1. Clone repo, tạo `.venv` theo `SETUP.md`. Gọi lệnh farm của repo bằng **đường dẫn đầy đủ** `<repo>\farm.bat` — gõ trần `farm` / `farm.bat`
   sẽ chạy bản CÀI SẴN cũ ở `%LOCALAPPDATA%\iPhoneFarm` (sai board ↔ iPhone, chiếm cổng COM). Tests: `PYTHONUTF8=1 .venv/Scripts/python app/tests/<tệp>.py`
   (thiếu `PYTHONUTF8=1` thì vài ca gọi `node` hỏng vì cp1252). Không chạy test song song khi đang đo thời gian trên máy thật.
2. Cần thêm: Git Bash, `gh` (đã `gh auth login`), Python 3.10, `orca` CLI (điều khiển cửa sổ Remio), app Remio (chủ dự án đăng nhập).

### 1. SSH vào VPS shop thật
1. Tạo khoá riêng cho máy này: `ssh-keygen -t ed25519 -f ~/.ssh/ipf_vps -C "<tên-máy>-vps"` (không đặt khoá vào repo).
2. Gửi **khoá công khai** (`~/.ssh/ipf_vps.pub`) cho chủ dự án — họ dán vào `/root/.ssh/authorized_keys` của VPS (qua Termius). Thu hồi = xoá dòng có nhãn đó.
3. Thêm vào `~/.ssh/config` (IP VPS hỏi chủ dự án):
   ```
   Host ipf-vps
     HostName <IP VPS>
     User root
     IdentityFile ~/.ssh/ipf_vps
     IdentitiesOnly yes
   ```
4. Thử: `ssh ipf-vps 'echo ok'`. Đọc nhanh đơn máy nạp: `sh ops/vps/jobs.sh 5`; SQL chỉ-đọc: `sh ops/vps/q.sh "SELECT …"` (thông tin DB đọc từ `.env`
   trên VPS, không in ra; không SELECT `otp_enc` / `account_data` / `payload` / token).

### 2. Sự thật về VPS (aaPanel)
- Shop thật: `/www/wwwroot/shopgame` (repo private của shop — hỏi chủ dự án quyền truy cập; nhánh `main`). Bản thứ hai `/www/wwwroot/shopgame1.*` có đơn thật của game khác — ĐỪNG đụng.
- PHP dòng lệnh: `sudo -u www /www/server/php/84/bin/php -d opcache.enable_cli=0 …` (thiếu `-d opcache.enable_cli=0` → sập rc 139; php hệ thống 8.1 không có pdo).
  Script CLI dùng app: `require "app/bootstrap.php";`. Migration: `bin/migrate.php`.
- Nạp lại PHP: `/etc/init.d/php-fpm-84 reload`. Cấu hình rewrite nginx của site: `/www/server/panel/vhost/rewrite/<tên site>.conf` (sao lưu trước khi sửa, `nginx -t`).
- Giờ trong DB là UTC; `NOW()` của MySQL là +07.
- `www` không có khoá GitHub → lệnh git chạy bằng root, xong `chown` lại cho www (bỏ qua `public/.user.ini` — aaPanel khoá cứng, `chown -R` báo lỗi ở tệp đó).
- Khoá API farm ở `/root/.farm-key` — không in ra.

### 3. Đưa bản web mới lên (shop) — chỉ khi chủ dự án đồng ý
1. Làm ở worktree + nhánh riêng, test PHP / phpstan / flow xanh, kiểm độc lập, PR → gộp vào `main`.
2. Ghi lại commit đang chạy (`ssh ipf-vps 'cd /www/wwwroot/shopgame && git rev-parse HEAD'`) vào HANDOFF, rồi sao lưu DB (mật khẩu đọc từ `.env` ngay trong lệnh):
   `ssh ipf-vps 'umask 077; mkdir -p /root/backups; cd /www/wwwroot/shopgame; set -a; . ./.env; set +a; F=/root/backups/shopgame-$(date +%Y%m%d-%H%M%S)-<lý-do>.sql.gz; MYSQL_PWD="$DB_PASSWORD" mysqldump -h"$DB_HOST" -P"${DB_PORT:-3306}" -u"$DB_USERNAME" --single-transaction --routines "$DB_DATABASE" | gzip > $F; chmod 600 $F; zcat $F | tail -1'`
   (dòng cuối phải là `-- Dump completed`).
3. **Migration TRƯỚC, đổi code SAU** (code mới trên lược đồ cũ làm hỏng đặt đơn — đã tái hiện 2026-12-27; code cũ trên lược đồ mới vẫn chạy):
   `cd /www/wwwroot/shopgame && git fetch -q origin` (so `origin/main` đúng commit đã kiểm) → `git checkout origin/main -- database/migrations`
   → chown www → `sudo -u www …/php -d opcache.enable_cli=0 bin/migrate.php` → `git merge --ff-only origin/main` → chown www (cả `.git`)
   → `/etc/init.d/php-fpm-84 reload`. Dừng giữa chừng sau bước migration thì làm nốt từ `git merge` bằng tay. Migration nào XOÁ / đổi nghĩa cột
   mà code cũ còn dùng thì thứ tự này không an toàn — phải xét riêng.
4. Kiểm: trang chủ / `push-sw.js` / `manifest.webmanifest` trả 200; `sh ops/vps/jobs.sh` thấy máy nạp vẫn hỏi đơn.
5. Lỗi → LÙI CODE TRƯỚC: `git reset --hard <commit đã ghi ở bước 2>` (hoặc `ORIG_HEAD` ngay sau merge), chown, reload PHP. Chỉ khôi phục DB từ
   bản sao lưu khi migration làm hỏng dữ liệu, và phải hỏi chủ dự án: khôi phục DB làm MẤT mọi đơn / nạp tiền thật phát sinh từ lúc sao lưu.
   **Trước khi lùi code về bản CHƯA có «hoàn một phần»** (cột `orders.refunded_amount`): chạy `sh ops/vps/q.sh "SELECT id, code, refunded_amount
   FROM orders WHERE refunded_amount > 0"`. Có dòng nào → KHÔNG lùi (bản cũ «Huỷ & hoàn tiền» hoàn nguyên `total` → hoàn ĐÔI phần đã hoàn);
   sửa tiến bằng commit mới, hoặc hỏi chủ dự án.
   **Trước khi lùi về `e293fab` hoặc cũ hơn** (chưa có mã giảm giá theo game): `SELECT id, code FROM coupons WHERE scope='games' AND is_active=1`
   — có dòng nào thì tắt mã đó trước (bản cũ áp nó cho MỌI game); xem thêm `user_game_discounts`, `order_items.discount > 0` (bản cũ bỏ qua khi
   hoàn một phần) và `game_packages.tool_product` không phải số nguyên.
6. Ảnh máy nạp nằm ở `storage/private/tool-farm` (ngoài `public/`, KHÔNG có trong bản sao lưu DB): sao lưu kèm khi deploy —
   `ssh ipf-vps 'umask 077; tar -C /www/wwwroot/shopgame -czf /root/backups/shopgame-anh-rieng-tu-$(date +%Y%m%d-%H%M%S).tar.gz storage/private'`.
   Lệnh `bin/farm-images-private.php` (chuyển ảnh cũ) chạy bằng `sudo -u www …/php -d opcache.enable_cli=0` — chạy bằng root làm hỏng quyền kho.

### 4. Máy phụ (Windows chạy 5 board, mạng khác — KHÔNG SSH được) qua Remio
1. Chủ dự án mở Remio trên máy đang dùng và nối máy phụ (cửa sổ «<TÊN MÁY> - Remio»).
2. `powershell -NoProfile -ExecutionPolicy Bypass -File ops/remio/fg.ps1` đưa cửa sổ Remio lên trước (Windows chặn đưa cửa sổ lên → phải gọi trước mỗi loạt thao tác).
3. `sh ops/remio/rc.sh get-app-state` → xem ảnh chụp (đường dẫn in ra). `sh ops/remio/rc.sh click --x X --y Y`: toạ độ theo ĐIỂM CỬA SỔ = toạ độ trên
   ảnh ÷ `scale` in ra (thường × 1,21). Thanh tác vụ đổi chỗ khi có app mới → luôn xem ảnh trước khi bấm.
4. Mở PowerShell trên máy phụ: biểu tượng Terminal ở thanh tác vụ → «+». KHÔNG gõ vào tab «iPhone Farm» / cmd.exe (console của app).
5. Chạy lệnh: `sh ops/remio/rpaste.sh '<lệnh PowerShell>' [giây chờ]` (DÁN, vì bộ gõ tiếng Việt bên đó làm sai chữ gõ). Lệnh `farm` trên máy phụ
   có trong PATH (bản cài ở `%LOCALAPPDATA%\iPhoneFarm`). Hộp UAC hiện qua Remio, bấm «Yes» được.
6. Bí mật (khoá API, mật khẩu) KHÔNG dán thẳng: xem HANDOFF «bộ nhớ tạm của Remio» (script bên máy phụ chờ chuỗi có dấu, rồi gỡ mục khỏi lịch sử Win+V).

### 5. Đưa bản tool mới lên máy phụ (giữ nguyên `app\data`) — chỉ khi máy KHÔNG có đơn dở
1. Commit + push `main` trước (máy phụ tải zip theo mã commit từ GitHub).
2. Chép `ops/may-phu/ipf_update.py` sang máy phụ (vd tải raw từ GitHub về `$env:TEMP\ipf_update.py` bằng `Invoke-WebRequest`).
3. `farm status` → không có đơn dở → `farm stop <máy>` (vd `iPhoneFarm-04`).
4. Đóng app: `Get-Process python* | ? MainWindowTitle -eq 'iPhone Farm Manager' | % { $_.CloseMainWindow() }` (đóng êm, không Kill).
5. `python $env:TEMP\ipf_update.py <sha> <VERSION mới> --dry` xem tệp sẽ đổi → bỏ `--dry` để chép (tự sao lưu vào `<thư mục cài>\backup-<bản cũ>-<giờ>`).
   Script chỉ đồng bộ `app/` (trừ `app/data`); `run.bat` / `farm.bat` / `requirements*.txt` khác thì nó IN CẢNH BÁO — làm tay (đổi requirements
   thì `pip install -r` trong venv của bản cài). Tệp đã xoá khỏi repo vẫn nằm lại ở bản cài (vô hại).
6. Mở lại app (`run.bat` trong thư mục cài), chờ ~75 giây cho app quét board; phải thấy «Đã kết nối» trên trang và `farm devices` thấy board (28-12: lần mở
   đầu ngay sau khi chép đứng mãi ở «Đang kết nối…», không board nào — đóng êm rồi mở lại app một lần là được), rồi `farm start "<nhóm>" <máy> --script "<kịch bản>"`
   (vd nhóm «Efootball ip8», kịch bản «nạp Efootball»), `farm status` thấy «Chờ đơn».
7. Lỗi → đóng app, chép ngược thư mục backup vừa tạo đè lên bản cài, xoá các tệp liệt kê trong `<backup>\_tep_moi.txt`, mở lại app.
   **Đợt cài có chạy `ops/may-phu/ipf_patch_data.py` (vá `app\data\groups.json`) thì LÙI CẢ DỮ LIỆU cùng lúc:** chép
   `groups.json.bak-data-<giờ>` (bộ vá tự tạo cạnh tệp) đè lại `groups.json` TRƯỚC khi mở app. Dữ liệu mới chạy với code cũ là nguy hiểm
   (đã thử 2026-12-23: luật «OK» của chặng vào gói thành luật luôn bật thường; đơn nhiều gói dừng sau gói 1; đơn treo rồi «Tiếp tục» thì
   bản cũ tự đóng hộp «mua thành công» rồi mua tiếp — người vận hành đã nạp tay là MUA ĐÔI). Thứ tự cài luôn là: code trước, vá dữ liệu sau.
   Mục 12 (hộp «konami.net» bấm lại 20 lần, cài 30-12 chiều): lùi code không cần lùi dữ liệu, bản cũ tự kẹp về 10.
   Đợt cài 30-12 vá mục 10 (chờ mở game 180 giây — lùi code không cần lùi mục này) + mục 11 (bỏ bước riêng của banner «Limited Draw» — lùi code về
   `f0141f3` trở về trước thì lùi cả `groups.json`: code cũ chỉ đóng 2 banner mỗi bước, 3 cái nối nhau là đơn treo).
   **Lùi từ bản `53ddd40` trở lên về bản CŨ hơn:** sau khi đóng app, kiểm `app\data` trước khi chép ngược — (a) KHÔNG còn
   `rename_pending.json` (đổi tên máy đang dở; bản cũ không hiểu dấu này → máy tên mới nhận đơn mà web không kiểm tiền): còn thì mở lại bản
   mới cho nó làm nốt việc đổi tên đã; (b) `wallet-ledger.jsonl` không có BOM, không dòng hỏng, không dòng cuối ghi dở (bản cũ đọc sai số
   dư / mất dòng ghi kế tiếp): còn thì sửa tay trước; (c) `ipf_census.py` không in «KHONG DUOC LUI» — còn máy nào trong dấu
   «máy chưa rõ» `api_unsure.json` (có từ bản sau `53ddd40`) thì bản cũ không hiểu, cho chạy kịch bản trên máy có thể còn nợ đơn khách: mở
   lại bản mới, đối chiếu từng máy rồi bấm «Đã kiểm tra xong» đã. Tệp còn đó mà census báo 0 máy chưa rõ thì lùi được.
   Dòng đó cũng hiện khi sổ đơn còn máy mang `web_wait` / `human` (đang giữ đơn chờ web chốt / chỉ người gỡ được): bản cũ coi máy đó là rảnh
   trong khi game có thể còn ở tài khoản khách → mở lại bản mới, xử lý xong máy đó đã. Máy có «mục thiếu mã đơn» (sổ từng hỏng đúng lúc đang ghi)
   thì `CHAN CAI` lẫn cấm lùi: ĐỪNG xoá mục đó để qua cổng — dừng lại, đối chiếu máy với đơn trên web, hỏi chủ dự án. Bản mới chạy trên dữ
   liệu của bản cũ thì không cần làm gì. `app\data\orders.lock` là tệp khoá của app (không chứa dữ liệu; bản cũ bỏ qua nó) — không chép, không xoá lúc app đang mở.
   **Lùi từ bản `01fc130` trở lên về bản CŨ hơn:** trước khi đóng app, tắt cờ «bấm hộp thoại bằng phím» ở mọi máy đang bật (`farm devices` có ghi) bằng
   `farm keydialogs <máy> off` — bản cũ đọc được `devices.json` có khoá `key_dialogs` nhưng đổi iPhone thì không xoá cờ (cài lại bản mới là cờ dính sang iPhone khác).
   Cờ đó chỉ được bật cho iPhone ĐÃ bật Full Keyboard Access; cách bật «khoẻ», tổ hợp phím cấm, cách gỡ khi gõ mất chữ: HANDOFF §3 (mục 31-12 19:30 và 01-01).
   Lùi `b049a74` (máy bật cờ đóng hộp «You're all set» bằng phím ở chặng mua) về `01fc130`: chỉ chép ngược code, cờ để nguyên. Máy bật cờ nhận đơn thật LẦN ĐẦU:
   đơn MỘT gói, có người theo dõi — tool không tự ép điều kiện này (HANDOFF §3 mục 01-01 09:12).
   Lùi `badda09` (mất câu trả lời của board thì hỏi bộ đếm lệnh `cmds=`) về `b049a74`: chỉ chép ngược code. Nhật ký bản này có dòng «không rõ lệnh … → lệnh ĐÃ CHẠY» là bình thường;
   nhiều dòng «vẫn KHÔNG RÕ: bộ đếm … không khớp» thì xem cáp / cổng USB của board (HANDOFF §3 mục 01-02 02:22).
   Lùi `1761fe5` (lệnh mồi: trước lệnh thao tác mà cổng serial đã im thì gửi `ping`, có «pong» mới ghi lệnh thật — chạy cả ở chặng mua) về `badda09`: chỉ chép ngược code. Nhật ký bản này có dòng
   «lệnh mồi trước «…»: lần n/3 … → mồi lại» là bình thường; nhiều dòng «… → thôi mồi, vẫn gửi lệnh như thường» thì xem cáp / cổng USB của board (HANDOFF §3 mục 01-02 19:32).
   Lùi `8241906` (sửa «giao diện vỡ»: hàng chờ máy chủ giao diện 128 + trang tự kiểm / tự nạp lại tệp của mình) về `1761fe5`: chỉ chép ngược code. Phải lùi khi dải lỗi «Giao diện thiếu tệp …» /
   «Trang sắp tự tải lại…» không hết sau khi bấm «Tải lại GD» và mở lại app một lần, hoặc trang tự tải lại lúc đang dùng (HANDOFF §3 mục 01-02 20:35 và 21:40).
8. Từ bản `53ddd40` bộ đọc dữ liệu CHẶT (từ chối cả tệp khi có máy thiếu `name` / nhóm thiếu `id` / ví thiếu `currency`) — hai bước kiểm
   kèm theo mỗi lần cài, script ở `ops/may-phu/` (tải về `$env:TEMP` như `ipf_update.py`; chỉ đọc, chỉ in số đếm + số dư ví):
   - **Đếm, lúc app ĐÃ ĐÓNG, TRƯỚC khi chép mã:** `python -I -X utf8 $env:TEMP\ipf_census.py "$env:LOCALAPPDATA\iPhoneFarm"` → dòng cuối phải
     là `KET LUAN: DAT` (không tệp hỏng / sai dạng, không đơn dở trong sổ đơn, không còn `rename_pending.json`; dòng sổ ví hỏng ở giữa chỉ
     là LƯU Ý). Cũng chạy bước này trước khi LÙI bản — khi lùi phải đọc HẾT dòng kết luận: dòng mở đầu `KET LUAN: DAT` mà có
     «KHONG DUOC LUI» nghĩa là cài mới được nhưng CẤM lùi; `CHAN CAI` thì cấm cả hai.
   - **Cổng đọc, SAU khi chép mã, TRƯỚC khi mở app:** chép các tệp của `app\data` sang một thư mục tạm, chạy
     `& "<thư mục cài>\.venv\Scripts\python.exe" -X utf8 $env:TEMP\ipf_gate.py "<thư mục cài>\app" <thư mục tạm>` → `CONG DOC: DAT`, so số dư
     ví in ra với bảng `farm_wallets` trên web, rồi XOÁ thư mục tạm (có khoá). Đừng gọi các hàm đọc thẳng trên dữ liệu thật — vài hàm có
     thể tạo tệp. Không đạt → chép ngược backup, chưa mở app. ĐỌC CẢ dòng `!!!!! CANH BAO` nếu có: kết luận vẫn `DAT` nhưng bộ đọc dấu «¥»
     không dùng được (thiếu tệp mô hình trong `rapidocr`) → đơn tiền Yên sẽ treo sau đăng nhập, đừng cho máy ví Yên nhận đơn.
   Mỗi thư mục dữ liệu chỉ MỘT app làm chủ sổ đơn (`orders.lock`): mở app thứ hai thì cửa sổ đó chỉ xem, mọi nút xử lý đơn bị từ chối; app kia
   tắt thì nó tự tiếp quản. App báo «không mở được tệp khoá» → gỡ chương trình đang giữ tệp / dấu «chỉ đọc» trước, chưa nhận đơn tới khi hết.
   App đang mở mà cầu nối AI tắt thì lệnh `farm` từ chối (không tự mở cổng board nữa) — trước khi rời máy ở xa, `farm status` phải trả
   lời được và máy phải «Chờ đơn».

### 6. Sự cố hay gặp trên máy phụ
- **App báo không thấy iPhone dù đang cắm**: dịch vụ USB của Apple là app «Apple Devices» (Microsoft Store). B1: `Stop-Process -Name AppleMobileDeviceProcess`
  rồi mở lại app. B2 (B1 không đủ): khởi động lại cổng USB của iPhone bằng quyền quản trị — `pnputil /restart-device "USB\VID_05AC&PID_12A8\<mã thiết bị>"`
  (chạy qua `Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -EncodedCommand <base64 UTF-16LE>'`, bấm Yes ở UAC), rồi `farm rescan`.
- Dán lệnh báo «Clipboard operation did not succeed» / không Enter → chạy lại `rpaste.sh` hoặc `rc.sh press-key --key Return`.
- **Cửa sổ app hiện mọi trang chồng nhau, bảng thành chữ xếp dọc** (bản `1761fe5` trở về trước, hay gặp ngay sau khi mở app; máy và đơn vẫn chạy): tệp `style.css` không nạp được trong lần mở đó.
  Gỡ: bấm «Tải lại GD» ở thanh trên cùng (cạnh «Dừng tất cả»). Từ `8241906` trang tự chữa; nếu hiện dải lỗi «Giao diện thiếu tệp …» thì cũng bấm «Tải lại GD», vẫn còn sau một lần mở lại app → lùi bản (§5.7).
- **Nhật ký app báo «giao diện app không phản hồi»** (cửa sổ đứng hình, các máy vẫn chạy / nhận đơn): một phím **Alt lẻ** tới cửa sổ app
  lúc tiêu điểm nằm trong trang đưa cửa sổ vào «chế độ menu» vô hình — lệnh giao diện chờ mãi, luồng dồn lại; đứng lâu (quá ~1.000 lệnh
  chờ) thì ~1.000 luồng kẹt hẳn tới khi đóng / mở lại app (tái hiện trong phòng thử 2026-12-26). Bản từ 2026-12-27 tối trở đi chặn phím Alt lẻ ở
  cửa sổ app (`app/menuguard.py`; đổi lại mất Alt+Space); lời dặn dưới đây còn đúng cho `53ddd40` trở về trước, hoặc khi nhật ký có dòng
  «chưa chặn được phím Alt của cửa sổ app». KHÔNG gửi phím Alt sang máy phụ khi cửa sổ app đang ở trước, và không dùng mẹo «bấm Alt giả rồi `SetForegroundWindow`» lúc cửa sổ Remio
  đang ở trước (Remio chuyển phím sang máy phụ) — `ops/remio/fg.ps1` nay đổi cửa sổ không cần phím. Gỡ: bấm chuột vào cửa sổ app (không
  phải lần nào cũng ăn); khi không còn đơn dở thì đóng app rồi mở lại.

### 7. Thử đơn thật
- Không bao giờ chạy bước MUA thử. Đơn thử dùng tài khoản web thử (email `@example.com`) — tài khoản game giả chỉ tới được bước đăng nhập.
- Nhập SAI mã OTP / đăng nhập lại không khoá tài khoản KONAMI và không tốn lượt; chỉ lần «Data Transferred» thành công mới tốn 1 lượt/tháng.
- Đơn thử để lại trên web thật thì ghi vào HANDOFF (mã đơn, đã hoàn chưa).
