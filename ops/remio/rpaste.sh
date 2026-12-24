#!/bin/sh
# rpaste.sh '<lệnh PowerShell>' [giây chờ] — DÁN một lệnh vào tab PowerShell ĐANG MỞ trên máy phụ (qua Remio), nhấn Enter, chờ, chụp lại.
# Phải DÁN chứ không gõ: máy phụ bật bộ gõ tiếng Việt (UniKey) làm biến đổi chữ gõ («[» → «ơ»).
# Trước đó: tự mở PowerShell trên máy phụ (biểu tượng Terminal ở thanh tác vụ → «+»). KHÔNG dán vào tab «iPhone Farm» / cmd.exe
# (console của app đang chạy).
D="$(dirname "$0")"
powershell -NoProfile -ExecutionPolicy Bypass -File "$D/fg.ps1" | tr -d '\r'
# Escape trước khi dán: người ngồi laptop gõ trúng lúc cửa sổ Remio ở trước → ký tự lạ nằm sẵn trên dòng lệnh làm hỏng lệnh dán; Escape xoá dòng
# lệnh đang gõ dở trong PowerShell. Lỗi thì vẫn dán như cũ.
sh "$D/rc.sh" press-key --key Escape --no-screenshot >/dev/null 2>&1 || true
sh "$D/rc.sh" paste-text --text "$1" --no-screenshot >/dev/null 2>&1 || { echo "dán lệnh lỗi (thử lại)"; exit 1; }
sleep 1
sh "$D/rc.sh" press-key --key Return --no-screenshot >/dev/null 2>&1 || { echo "Enter lỗi (thử lại press-key Return)"; exit 1; }
sleep "${2:-4}"
sh "$D/rc.sh" get-app-state --max-elements 3
