#!/bin/sh
# jobs.sh [số dòng] — xem (CHỈ ĐỌC) các đơn máy nạp mới nhất trên shop thật: trạng thái, giai đoạn, OTP lần mấy, máy, ảnh, giờ, lời báo.
# Không in payload / mã OTP / tài khoản khách.
N="${1:-3}"
sh "$(dirname "$0")/q.sh" "SELECT id, order_id, status, stage, otp_state, otp_seq, run, wait_reason, device, purchase_touched, TIME(sent_at) gui, TIME(updated_at) sua, TIME(finished_at) xong, LEFT(IFNULL(message,''),150) loi_bao FROM tool_jobs ORDER BY id DESC LIMIT $N; SELECT NOW() gio_may_chu"
