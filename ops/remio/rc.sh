#!/bin/sh
# rc.sh <lệnh orca computer> [tham số…] — chạy một thao tác (click / paste-text / press-key / get-app-state…) trên cửa sổ Remio
# (= màn hình máy phụ), in kết quả + đường dẫn ảnh chụp sau thao tác.
# Cần: Remio đang mở và đã nối máy phụ (tiến trình RemioClientWindow), lệnh `orca` có trong PATH.
# Toạ độ `click --x --y` tính theo ĐIỂM CỦA CỬA SỔ: ảnh bị thu nhỏ (--screenshot-max-edge 1600) → chia toạ độ trên ảnh cho
# result.screenshot.scale trong JSON (vd scale 0,826 → toạ độ ảnh × 1,21).
OUT="${TMPDIR:-${TEMP:-/tmp}}"
PY="$(dirname "$0")/../../.venv/Scripts/python.exe"
[ -x "$PY" ] || PY=python
PID=$(powershell -NoProfile -Command "(Get-Process RemioClientWindow -ErrorAction SilentlyContinue | Select-Object -First 1).Id" | tr -d '\r')
[ -z "$PID" ] && { echo "không thấy cửa sổ Remio"; exit 2; }
cmd="$1"; shift
orca computer "$cmd" --app "pid:$PID" --restore-window --screenshot-format jpeg --screenshot-max-edge 1600 --json "$@" > "$OUT/rc_last.json" 2> "$OUT/rc_last.err"
rc=$?
"$PY" - "$OUT/rc_last.json" "$OUT/rc_last.err" <<'EOF'
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception as e:
    print("json lỗi:", e)
    print(open(sys.argv[2], encoding="utf-8", errors="replace").read()[:400])
    sys.exit(1)
r = d.get("result") or {}
print("ok=%s" % d.get("ok"), "| title:", ((r.get("snapshot") or {}).get("window") or {}).get("title"))
print("shot:", (r.get("screenshot") or {}).get("path"), "| scale:", (r.get("screenshot") or {}).get("scale"))
if not d.get("ok"):
    print(json.dumps(d.get("error"), ensure_ascii=False)[:400])
EOF
exit $rc
