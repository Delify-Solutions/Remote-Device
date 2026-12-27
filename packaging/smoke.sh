#!/usr/bin/env bash
# packaging/smoke.sh <windows|macos> — CÀI THỬ bộ cài vừa dựng (dist/) vào một thư mục tạm rồi chạy kiểm tra từ chính bản đã cài.
# Chặn mạng của bước cài (proxy chết) để chắc là cài được khi KHÔNG có mạng.
#
#   bắt buộc đạt : cài xong, nạp được mọi thư viện, lệnh pymobiledevice3 / farm chạy được, bộ đọc chữ, dữ liệu mặc định, firmware dựng sẵn còn
#                  nguyên vẹn, cài lại thư viện từ wheel kèm theo khi không có mạng, test_portable, test_wallets, test_mcp, test_webdev, test_firmware,
#                  mô hình đọc chữ thứ hai + test_yenmark (dấu «¥»; test này trên macOS chỉ báo cáo)
#   chỉ báo cáo  : các bộ test còn lại — kết quả in ra để xem, không làm hỏng lần dựng. (test_ocr viết cho Apple Vision: trên Windows bộ
#                  RapidOCR đọc sai DẤU tiếng Việt nên các mục so nguyên văn có dấu không đạt; app tìm chữ theo dạng bỏ dấu.)
set -uo pipefail

PLATFORM="${1:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
WORK="${RUNNER_TEMP:-$ROOT/build}"
INST="$WORK/ipf-smoke-install"
rm -rf "$INST"
bad=0
step() { echo; echo "---- $1"; }
must() { if "$@"; then echo "  ✓ $*"; else echo "  ✗ $*"; bad=$((bad + 1)); fi; }

OFFLINE=(env HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 http_proxy=http://127.0.0.1:9 https_proxy=http://127.0.0.1:9 NO_PROXY= no_proxy=)

if [ "$PLATFORM" = windows ]; then
  SETUP="$(ls dist/iPhoneFarm-Setup-*.exe | head -1)"
  # dữ liệu cũ giả lập của một lần cài trước: bộ cài PHẢI xóa app\data (chu dự án 2026-12-18: cài lại là xóa dữ liệu cũ thay thế)
  step "cài im lặng (không mạng): $SETUP"
  MSYS2_ARG_CONV_EXCL='*' "${OFFLINE[@]}" "$SETUP" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART "/DIR=$(cygpath -w "$INST")" "/LOG=$(cygpath -w "$WORK/ipf-setup.log")" || exit 1
  must test ! -e "$INST/app/data/old-sentinel.json"      # dữ liệu cũ bị xóa khi cài lại
  mkdir -p "$INST/app/data" && printf 'cu' > "$INST/app/data/old-sentinel.json" || exit 1
  MSYS2_ARG_CONV_EXCL='*' "${OFFLINE[@]}" "$SETUP" /VERYSILENT /SUPPRESSMSGBOXES /NORESTART "/DIR=$(cygpath -w "$INST")" || exit 1
  PY="$INST/.venv/Scripts/python.exe"; PMD="$INST/.venv/Scripts/pymobiledevice3.exe"; FARM=(cmd //c "$(cygpath -w "$INST/farm.bat")")
  must test -f "$INST/.venv/ipf-ok"
  # bộ cài thêm <thư mục cài>\bin (chỉ có lệnh «farm») vào PATH của người dùng; lệnh đó chạy được từ thư mục khác
  must bash -c 'MSYS2_ARG_CONV_EXCL="*" reg query "HKCU\\Environment" /v Path | grep -qi "ipf-smoke-install.bin"'
  must bash -c "cd / && cmd //c \"$(cygpath -w "$INST/bin/farm.bat")\" --help >/dev/null"
elif [ "$PLATFORM" = macos ]; then
  DMG="$(ls dist/iPhoneFarm-*-macos-arm64.dmg | head -1)"
  MNT="$WORK/ipf-smoke-mnt"
  hdiutil detach "$MNT" -quiet 2>/dev/null
  step "mở $DMG rồi cài (không mạng)"
  hdiutil attach "$DMG" -nobrowse -readonly -quiet -mountpoint "$MNT" || { echo "✗ không mở được dmg"; exit 1; }
  must test -L "$MNT/Applications"
  must env IPF_HOME="$INST" IPF_SETUP_ONLY=1 "${OFFLINE[@]}" "$MNT/iPhone Farm.app/Contents/MacOS/iPhoneFarm"
  # chạy lần hai: đã cài đúng bản → không cài lại (tệp đánh dấu giữ nguyên thời điểm)
  stamp1="$(stat -f %m "$INST/.ipf-installed" 2>/dev/null)"
  must env IPF_HOME="$INST" IPF_SETUP_ONLY=1 "${OFFLINE[@]}" "$MNT/iPhone Farm.app/Contents/MacOS/iPhoneFarm"
  must test "$stamp1" = "$(stat -f %m "$INST/.ipf-installed" 2>/dev/null)"
  # cài bản mới / cài lại (đánh dấu bản cũ): dữ liệu cũ trong app/data bị XÓA, app gieo lại mặc định kèm theo
  mkdir -p "$INST/app/data" && printf 'cu' > "$INST/app/data/old-sentinel.json"
  echo ban-cu > "$INST/.ipf-installed"
  must env IPF_HOME="$INST" IPF_SETUP_ONLY=1 "${OFFLINE[@]}" "$MNT/iPhone Farm.app/Contents/MacOS/iPhoneFarm"
  must test ! -e "$INST/app/data/old-sentinel.json" && must test "$(cat "$INST/.ipf-installed")" = "$(cat "$MNT/iPhone Farm.app/Contents/Resources/payload/VERSION")"
  hdiutil detach "$MNT" -quiet
  PY="$INST/.venv/bin/python"; PMD="$INST/.venv/bin/pymobiledevice3"; FARM=("$INST/farm")
  must test -f "$INST/.ipf-installed"
else
  echo "Dùng: packaging/smoke.sh <windows|macos>"; exit 2
fi

must test ! -e "$INST/app/data"          # bộ cài không mang theo / không tự tạo dữ liệu người dùng
must test -n "$(ls "$INST/wheels"/*.whl 2>/dev/null | head -1)"      # wheel được GIỮ ở thư mục cài (cài / sửa thư viện không cần mạng)
if [ -f "$INST/install.log" ]; then step "install.log (40 dòng cuối)"; tail -40 "$INST/install.log"; fi
[ -f "$PY" ] || { echo "✗ không có Python của bản cài — dừng"; exit 1; }

export PYTHONUTF8=1 PYTHONIOENCODING=utf-8 PYTHONWARNINGS=ignore
cd "$INST"

step "thư viện + lệnh đi kèm"
must "$PY" -c "import sys; assert sys.version_info[:2] == (3, 12), sys.version"
must "$PY" -c "import webview, serial, cv2, numpy, PIL, onnxruntime, rapidocr, pymobiledevice3, esptool, cryptography, anthropic, openai, pytesseract"
must "$PMD" version
must "${FARM[@]}" --help

step "bộ đọc chữ RapidOCR đọc được ảnh thật (không mạng)"
must env IPF_OCR=rapid "${OFFLINE[@]}" "$PY" -c "
import sys
sys.path.insert(0, 'app')
import ocr
assert ocr.available(), ocr.why_unavailable()
print('  bộ đọc chữ:', ocr.engine_name())"

step "mô hình đọc chữ thứ hai (nhận dấu «¥» của giá tiền Yên) có trong bản cài và nạp được (không mạng)"
must "${OFFLINE[@]}" "$PY" -c "
import sys
sys.path.insert(0, 'app')
import yenmark
assert not yenmark.problem(), yenmark.problem()
assert yenmark._reader._load() is not None, yenmark._reader.error
print('  mô hình thứ hai:', yenmark.MODEL)"

step "firmware ESP32 dựng sẵn: đủ tệp, đúng dấu kiểm, ghi tên vào vẫn hợp lệ (không cần arduino-cli)"
must "$PY" -c "
import sys
sys.path.insert(0, 'app')
import esp, fwimage
kit = fwimage.load(esp.PREBUILT)
img = open(kit['app'], 'rb').read()
a, b = fwimage.inspect(img), fwimage.inspect(fwimage.set_name(img, 'iPhoneFarm-42'))
assert a['checksum_ok'] and a['hash_ok'] and b == dict(a, name='iPhoneFarm-42'), (a, b)
print('  firmware v%s, %d tệp, ứng dụng %d byte' % (kit['fw_version'], len(kit['parts']), a['size']))"

step "trang Hệ thống: các mục kiểm + cài lại một thư viện từ wheel kèm theo (không mạng)"
must "${OFFLINE[@]}" "$PY" -c "
import sys
sys.path.insert(0, 'app')
import sysinfo
for t in sysinfo.check_tools():
    print('  [%s] %s — %s' % ({True: 'ok', False: 'thiếu', None: 'chưa rõ'}[t['ok']], t['title'], t['note'][:110]))
assert sysinfo.check_tools()[0]['name'] == 'firmware' and sysinfo.check_tools()[0]['ok'] is True
assert sysinfo.wheel_dir(), 'không thấy thư mục wheels của bản cài'
import subprocess
# GỠ hẳn một thư viện rồi bấm «Cài» như người dùng: phải cài lại được từ wheel kèm theo (đang chặn mạng) và nạp lại được
subprocess.run([sys.executable, '-m', 'pip', 'uninstall', '-y', '-q', 'pyserial'], check=True)
assert subprocess.run([sys.executable, '-c', 'import serial'], stderr=subprocess.DEVNULL).returncode != 0, 'gỡ pyserial không được'
r = sysinfo.pip_install(['pyserial'])
assert r['ok'] and 'không cần mạng' in r['log'], r['log'][-400:]
assert subprocess.run([sys.executable, '-c', 'import serial; print(serial.__version__)']).returncode == 0, 'cài lại xong mà không nạp được'
print('  gỡ pyserial rồi cài lại từ wheel kèm theo (không mạng): được')"
if [ "$PLATFORM" = windows ]; then
  if [ -d "$INST/drivers" ] && [ -n "$(find "$INST/drivers" -iname '*.inf' -print -quit)" ]; then
    echo "  driver kèm theo: $(find "$INST/drivers" -iname '*.inf' | wc -l | tr -d ' ') tệp .inf"
    # bộ cài (chạy im lặng, máy dựng có quyền quản trị) đã chạy pnputil /add-driver → driver phải nằm trong kho driver của Windows
    must bash -c 'pnputil //enum-drivers | grep -qi -E "silabser|ch341ser"'
  else
    echo "  (bản dựng này không kèm driver board)"
  fi
fi

step "cài đặt mặc định → điền sẵn địa chỉ web nạp (không có khoá)"
if [ -f app/defaults/settings.json ]; then
  must "$PY" -c "
import json, sys
sys.path.insert(0, 'app')
import store
want = json.load(open('app/defaults/settings.json', encoding='utf-8'))
assert set(want) == {'gateway_url'} and want['gateway_url'].startswith('http'), 'tệp cài đặt mặc định sai dạng (chỉ được có địa chỉ, KHÔNG có khoá)'
got = store.get_settings()                     # lần đọc đầu tiên: chưa có app/data/settings.json → nạp từ cài đặt mặc định
assert got == want, 'cài đặt mặc định không được nạp đúng (hoặc có thêm ô khác)'
assert json.load(open(store.SETTINGS_FILE, encoding='utf-8')) == got, 'chưa ghi thành cài đặt của người dùng'
print('  điền sẵn địa chỉ web nạp (khoá nhập trong app)')"
else
  echo "  (bản dựng này không kèm cài đặt mặc định)"
fi

step "dữ liệu mặc định → nhóm + kịch bản có sẵn ngay lần mở đầu"
if [ -f app/defaults/groups.json ]; then
  must "$PY" -c "
import json, sys
sys.path.insert(0, 'app')
import store
want = json.load(open('app/defaults/groups.json', encoding='utf-8'))
got = store.get_groups()                       # lần đọc đầu tiên: chưa có app/data/groups.json → nạp từ dữ liệu mặc định
disk = json.load(open(store.GROUPS_FILE, encoding='utf-8'))
# Tệp của người dùng mang ĐÚNG các nhóm mặc định. Không đòi tệp trên đĩa giống hệt kết quả đọc: dữ liệu mặc định có thể xuất từ bản app
# cũ hơn — app đổi sang dạng mới NGAY KHI ĐỌC, lần lưu kế tiếp mới ghi lại. Cái phải đúng: đọc lần nào cũng ra cùng một kết quả (id kịch
# bản không đổi giữa các lần đọc) và không kịch bản nào bị rơi khi đổi dạng.
assert [g['id'] for g in disk] == [g['id'] for g in want] and disk, 'chưa ghi thành dữ liệu của người dùng'
assert [g['id'] for g in got] == [g['id'] for g in want] and got, 'nhóm không được nạp'
assert got == store.get_groups() == [store.norm_scripts(dict(g)) for g in disk], 'đọc lại ra kết quả khác lần đầu'
# số kịch bản phải có sau khi đổi dạng: danh sách scripts của nhóm (nhóm đời đầu chỉ có steps → 1 kịch bản), cộng 1 nếu là «nhóm nhận đơn» kiểu cũ
exp = lambda w: (len(w['scripts']) if isinstance(w.get('scripts'), list) else int(bool(w.get('steps')))) + int(w.get('mode') == 'api')
assert [len(n['scripts']) for n in got] == [exp(w) for w in want], 'kịch bản mặc định bị rơi khi đổi sang dạng mới'
assert all(not g.get('devices') for g in want), 'dữ liệu mặc định còn tên máy'
print('  nhóm: %d, kịch bản: %d' % (len(got), sum(len(g.get('scripts') or []) for g in got)))"
else
  echo "  (bản dựng này không kèm dữ liệu mặc định)"
fi

# test_yenmark (nhận dấu «¥») bắt buộc trên Windows — nơi app đọc chữ bằng RapidOCR; macOS đọc bằng Apple Vision nên ở đó chỉ báo cáo
[ "$PLATFORM" = windows ] && YEN_MUST=test_yenmark YEN_MORE= || { YEN_MUST=; YEN_MORE=test_yenmark; }
step "bộ test bắt buộc"
for t in test_portable test_wallets test_mcp test_webdev test_firmware test_install test_cleanup $YEN_MUST; do
  out="$("$PY" "app/tests/$t.py" 2>&1)"; rc=$?
  echo "  $t rc=$rc :: $(printf '%s\n' "$out" | tail -1)"
  [ $rc -eq 0 ] || { printf '%s\n' "$out" | grep -E '✗|Error|Traceback' | head -20; bad=$((bad + 1)); }
done

step "bộ test còn lại (chỉ báo cáo)"
for t in test_history test_groups test_screencheck test_board test_notify test_ocr test_aiscreen test_nav $YEN_MORE; do
  out="$("$PY" "app/tests/$t.py" 2>&1)"; rc=$?
  echo "  $t rc=$rc :: $(printf '%s\n' "$out" | tail -1)"
  [ $rc -eq 0 ] || printf '%s\n' "$out" | grep -E '✗|Error|Traceback' | head -8 | sed 's/^/      /'
done

echo
if [ $bad -eq 0 ]; then echo "✅ bản cài $PLATFORM dùng được"; else echo "❌ $bad mục bắt buộc không đạt"; fi
exit $((bad > 0))
