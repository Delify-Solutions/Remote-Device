#!/bin/sh
# q.sh "<SQL>" — chạy SQL CHỈ-ĐỌC trên DB của shop thật qua `ssh ipf-vps`. Thông tin DB đọc từ .env NGAY TRÊN VPS (không in ra, không qua laptop).
# Câu SQL đi qua stdin (không bị shell bên VPS diễn giải lại: dấu `, $, " giữ nguyên) và chạy trong giao dịch READ ONLY — lệnh ghi sẽ bị từ chối.
# Mọi việc đổi dữ liệu thật: hỏi chủ dự án trước + sao lưu DB trước, làm bằng lệnh riêng (không qua script này).
# Không SELECT cột bí mật (otp_enc, account_data, payload, mật khẩu, token) ra màn hình.
SITE="${SHOP_DIR:-/www/wwwroot/shopgame}"
REMOTE='set -a; . ./.env >/dev/null 2>&1; set +a; MYSQL_PWD="$DB_PASSWORD" exec mysql --default-character-set=utf8mb4 -h"$DB_HOST" -P"${DB_PORT:-3306}" -u"$DB_USERNAME" "$DB_DATABASE"'
printf 'START TRANSACTION READ ONLY;\n%s\n;\nROLLBACK;\n' "$1" | ssh -o ConnectTimeout=15 ipf-vps "cd '$SITE' && $REMOTE"
