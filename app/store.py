#!/usr/bin/env python3
"""
store.py — lưu trữ cấu hình dạng JSON (app/data/): máy, nhóm + kịch bản, cài đặt.

- devices.json : danh sách máy {name(board BLE), udid, label}
- groups.json  : nhóm máy, mỗi nhóm có danh sách kịch bản (các bước nằm trong kịch bản)
"""
from __future__ import annotations
import functools, json, os, re, threading, time, uuid

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")
DEVICES_FILE = os.path.join(DATA_DIR, "devices.json")
GROUPS_FILE = os.path.join(DATA_DIR, "groups.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")     # địa chỉ + khoá gateway (KHÔNG vào git)
_DEFAULT_DATA_DIR = DATA_DIR


def _file(name: str, const: str) -> str:
    """Đường dẫn tệp dữ liệu, tính LẠI theo DATA_DIR hiện tại (bài thử đổi thư mục dữ liệu thì mọi tệp đi theo — trước đây SETTINGS_FILE tính
    một lần lúc nạp module nên bài thử chỉ đổi DATA_DIR vẫn ghi đè cài đặt THẬT, hai lần). Hằng *_FILE bị gán đè tường minh thì dùng giá trị đó."""
    return os.path.join(DATA_DIR, name) if const == os.path.join(_DEFAULT_DATA_DIR, name) else const


def _devices_file() -> str:
    return _file("devices.json", DEVICES_FILE)


def _groups_file() -> str:
    return _file("groups.json", GROUPS_FILE)


def _settings_file() -> str:
    return _file("settings.json", SETTINGS_FILE)

# Kịch bản NHẬN ĐƠN: các giai đoạn của 1 đơn nạp. Mỗi giai đoạn có danh sách bước riêng.
#   login    đăng nhập tài khoản của khách
#   otp      nhập mã OTP khách vừa gửi ({{otp}})
#   nav      từ màn hình sau đăng nhập đi tới danh sách gói nạp
#   purchase mua MỘT gói (lặp theo số lượng) — dừng ở màn hình báo kết quả để tool chụp bill
#   after    sau khi mua xong 1 gói: đóng thông báo, quay lại danh sách gói
#   finish   kết thúc đơn: đăng xuất, về màn hình chính (để máy sẵn sàng cho đơn sau)
API_PHASES = ["login", "otp", "nav", "purchase", "after", "finish"]


DEFAULTS_DIR = os.path.join(os.path.dirname(__file__), "defaults")     # dữ liệu mặc định đi kèm bản phát hành (vd nhóm + kịch bản có sẵn)


# MỘT khoá cho mọi lần «đọc → sửa → ghi» các tệp ở đây. Giao diện gọi mỗi lệnh ở một luồng riêng, bộ chạy cũng ghi (chép bước đời cũ vào
# kịch bản): hai luồng cùng đọc-sửa-ghi mà không khoá thì bên ghi sau đè mất thay đổi của bên kia. (Khoá lồng được: hàm có khoá gọi nhau.)
_LOCK = threading.RLock()


def _locked(fn):
    @functools.wraps(fn)
    def run(*a, **k):
        with _LOCK:
            return fn(*a, **k)
    return run


# ====================== đọc / ghi tệp dữ liệu ======================
# Quy tắc chung của MỌI tệp dữ liệu (store, sổ đơn, bộ đệm, ví): một lần đọc hỏng KHÔNG BAO GIỜ thành «không có gì»; không ghi gì sau một lần đọc
# hỏng; «chưa có tệp» chỉ là đúng lỗi không-tìm-thấy. Windows từ chối đọc / thay tệp khi chương trình khác (chống vi-rút, sao lưu, một tiến trình
# khác của tool) đang mở nó mà không chia sẻ — thường chỉ thoáng qua, nên thử lại rồi mới báo.
class DataError(Exception):
    """Không đọc / ghi được một tệp dữ liệu (câu tiếng Việt hiện được ngay)."""


class DataBusy(DataError, OSError):
    """Tệp đang bị chương trình khác giữ (hoặc ổ đĩa / quyền có vấn đề) — thử lại sau thì có thể được."""


class DataCorrupt(DataError, ValueError):
    """Tệp hỏng / sai dạng — đọc lại cũng vậy, cần người xử lý."""


def shown(path) -> str:
    """Tên tệp để NÊU TRONG LỜI BÁO: «app/data/<tên>», không bao giờ đường dẫn đầy đủ — lời báo đi tới web nạp (khách đọc được), Telegram, AI; đường
    dẫn đầy đủ có tên người dùng của máy tính."""
    return "app/data/" + os.path.basename(path)


# CHỖ BẮT ĐẦU một đường dẫn TUYỆT ĐỐI trong câu (dấu gạch có thể nhân đôi — chuỗi đã repr):
#   «C:\» / «C:/»  chữ ổ đĩa không dính chữ / số nào phía trước, theo Unicode kể cả dấu tổ hợp («lỗi:/x» không phải);
#   «\\máy\»       sau khoảng trắng / dấu mở («..\\x» đã repr không phải);
#   «/Users/»…     một gốc đã biết của macOS / Linux, không phải phần giữa của địa chỉ web hay đường dẫn tương đối («./tmp/»).
_ABS = (r"(?:(?<![^\W_])(?<![\u0300-\u036f\u3099\u309a])[A-Za-z]:[\\/]" r"|(?<![^\s'\"(\[{<«“=,;|>])\\{2,}[^\\/\s'\"<>|]+[\\/]"
        r"|(?<![^\W_])(?<![\u0300-\u036f\u3099\u309a/:.~])/(?:Users|home|var|tmp|private|Volumes|opt|etc|usr|root)/)")
# CHỖ KẾT THÚC: mở ngay sau một dấu nháy → tới đúng dấu nháy đóng cùng loại trên dòng đó (bên trong có thể có dấu cách); không có nháy → tới khoảng trắng, dấu
# câu đóng, hoặc «.» / «:» cuối câu. Địa chỉ web bắt trước để đi qua nguyên vẹn.
_PATH = re.compile(r"https?://[^\s'\")\],;<>|»]*"
                   r"|(?<=')" + _ABS + r"[^'\n]*(?=')" r"|(?<=\")" + _ABS + r"[^\"\n]*(?=\")"
                   r"|" + _ABS + r"(?:(?![.:](?:\s|\Z))[^\s'\")\],;<>|»])*")


def no_paths(text) -> str:
    """Câu `text` với mọi đường dẫn tuyệt đối rút còn TÊN TỆP CUỐI. Dùng ở mọi CỬA RA (web nạp, Telegram, trạng thái máy, farm status): lỗi của thư viện / hệ
    điều hành hay kèm đường dẫn đầy đủ, trong đó có tên người dùng của máy tính. Mọi chữ ngoài đường dẫn giữ nguyên. Nhật ký cục bộ không lọc."""
    text = str(text)
    if "\\" not in text and "/" not in text:
        return text

    def cut(m):
        if m[0].startswith("http"):
            return m[0]
        *dirs, last = re.split(r"[\\/]+", m[0])
        return "(thư mục)" if last and dirs[-1].lower() in ("users", "home") else last      # (dừng ngay ở thư mục người dùng: mẩu cuối chính là tên người dùng)
    home = os.path.expanduser("~")
    if len(home) > 3:                                     # thư mục người dùng thật của máy này: rút trước — tên có ký tự lạ (dấu phẩy, nháy…) cũng không lọt
        for h in {home.replace("\\", "\\\\"), home, home.replace("\\", "/")}:
            text = re.sub(re.escape(h) + r"(?=[\\/]|\W|$)", lambda m: (home[:3] if home[1:2] == ":" else "/home/_/") + "_", text, flags=re.I)
    return _PATH.sub(cut, text)


def err_text(e) -> str:
    """Lời của lỗi `e` để đưa vào lời báo. Lỗi hệ điều hành thô mang tên tệp thì chỉ lấy lý do: str() của nó kèm đường dẫn đầy đủ (xem shown); lỗi khác thì
    lọc đường dẫn (no_paths)."""
    if isinstance(e, OSError) and not isinstance(e, DataError) and (e.filename is not None or e.filename2 is not None):
        return e.strerror or type(e).__name__
    return no_paths(e) or type(e).__name__


BUSY_TRIES, BUSY_WAIT = 20, 0.05         # tệp bị giữ: thử lại tối đa chừng này lần, cách nhau chừng này giây (~1 giây)
BUSY_MEMO = 1.0                          # vừa chờ hết lượt ở một tệp thì trong chừng này giây lời đọc khác chỉ thử MỘT lần (giao diện đọc nhiều lần
_BUSY = {}                               # liền: không nhân thời gian chờ lên). {đường dẫn: lúc (đồng hồ đơn điệu) chờ hết lượt}


def _retry(fn, path, what, tries=None):
    """fn() — bị từ chối (PermissionError) thì thử lại; hết lượt → DataBusy. Lỗi khác để nguyên."""
    n = tries or BUSY_TRIES
    for i in range(n):
        try:
            return fn()
        except PermissionError as e:
            if i == n - 1:
                raise DataBusy("Không %s được tệp %s — đang bị chương trình khác giữ hoặc thiếu quyền (%s). Thử lại sau ít giây."
                               % (what, os.path.basename(path), e.strerror or type(e).__name__)) from e
            time.sleep(BUSY_WAIT)


def read_bytes(path, patient=False, wait=True) -> bytes:
    """Nội dung tệp. Chưa có tệp → FileNotFoundError (để nguyên); bị giữ → thử lại rồi DataBusy; lỗi đọc khác → DataBusy. `patient`: luôn chờ đủ
    lượt (bên sắp GHI / luồng nhận đơn), không theo BUSY_MEMO. `wait=False`: chỉ thử MỘT lần (bên gọi đang giữ khoá mà nút Dừng cần)."""
    def once():
        with open(path, "rb") as f:
            return f.read()
    hot = not wait or (not patient and time.monotonic() - _BUSY.get(path, -1e9) < BUSY_MEMO)
    try:
        data = _retry(once, path, "đọc", 1 if hot else None)
    except FileNotFoundError:
        raise
    except DataBusy:
        if not hot:
            _BUSY[path] = time.monotonic()
        raise
    except OSError as e:
        raise DataBusy("Không đọc được tệp %s (%s)." % (os.path.basename(path), e.strerror or type(e).__name__)) from e
    _BUSY.pop(path, None)
    return data


def corrupt(path, why) -> DataCorrupt:
    return DataCorrupt("Tệp %s bị hỏng (%s) — không dùng, không ghi đè; khôi phục từ bản sao lưu hoặc sửa tay." % (os.path.basename(path), why))


def read_json(path, patient=False, wait=True):
    """Đọc một tệp JSON (có BOM cũng được — sửa tay bằng Notepad). Chưa có → FileNotFoundError; bị giữ → DataBusy; hỏng → DataCorrupt."""
    data = read_bytes(path, patient, wait)
    try:
        return json.loads(data.decode("utf-8-sig"))
    except json.JSONDecodeError as e:                     # (chỉ nêu vị trí: nội dung tệp có thể chứa khoá)
        raise corrupt(path, "không phải JSON, dòng %d cột %d" % (e.lineno, e.colno)) from None
    except (ValueError, RecursionError) as e:
        raise corrupt(path, "không đọc được chữ — %s" % type(e).__name__) from None


def _no_write(path, e) -> DataBusy:
    """Lỗi hệ điều hành lúc ghi (đầy đĩa, thiếu quyền tạo tệp tạm…) → DataBusy chỉ nêu TÊN tệp (xem shown)."""
    return DataBusy("Không ghi được tệp %s (%s)." % (os.path.basename(path), e.strerror or type(e).__name__))


def replace_retry(tmp, path):
    """os.replace có thử lại (tệp đích đang có bên mở). Không được thì xoá tệp tạm rồi ném — không bao giờ để sót `tmp`."""
    try:
        _retry(lambda: os.replace(tmp, path), path, "ghi")
    except BaseException as e:
        _drop(tmp)
        if isinstance(e, OSError) and not isinstance(e, DataError):
            raise _no_write(path, e) from e
        raise


def _drop(tmp):
    try:
        os.remove(tmp)
    except OSError:
        pass


def remove(path):
    """Xoá một tệp dữ liệu; vốn không có thì thôi. Bị giữ → thử lại rồi DataBusy, lỗi khác → DataBusy (tệp còn nguyên)."""
    try:
        _retry(lambda: os.remove(path), path, "xoá")
    except FileNotFoundError:
        pass
    except OSError as e:
        if isinstance(e, DataError):
            raise
        raise DataBusy("Không xoá được tệp %s (%s)." % (os.path.basename(path), e.strerror or type(e).__name__)) from e


def write_json(path, data, indent=2, mode=None):
    """Ghi trọn vẹn hoặc không ghi gì: tệp tạm (nằm hẳn trên đĩa) → thay tệp cũ. Hệ điều hành không cho ghi → DataBusy. `mode`: quyền của tệp ngay từ
    lúc tạo (vd 0o600 cho tệp có khoá)."""
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())      # tên tạm RIÊNG từng tiến trình / luồng: không ai ghi đè tệp tạm của ai
    private = {} if mode is None else {"opener": lambda p, flags: os.open(p, flags, mode)}
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w", encoding="utf-8", **private) as f:
            json.dump(data, f, ensure_ascii=False, indent=indent)
            f.flush()
            os.fsync(f.fileno())
    except OSError as e:
        _drop(tmp)
        raise _no_write(path, e) from e
    except BaseException:
        _drop(tmp)
        raise
    replace_retry(tmp, path)


CORRUPT = ".corrupt-"                    # tệp hỏng được đổi tên thành <tệp>.corrupt-<thời điểm> (giữ bằng chứng, không xoá)


def aside_name(path) -> str:
    """Tên sẽ đặt cho tệp hỏng: <tệp>.corrupt-<thời điểm>[-n], không trùng tệp nào đã có."""
    stamp = time.strftime("%Y%m%d-%H%M%S") + "-%03d" % (int(time.time() * 1000) % 1000)
    dst, k = path + CORRUPT + stamp, 1
    while os.path.exists(dst):
        dst = "%s%s%s-%d" % (path, CORRUPT, stamp, k)
        k += 1
    return dst


def set_aside(path, dst=None) -> str:
    """Đổi tên tệp hỏng thành aside_name (hoặc `dst` — tên bên gọi đã lấy trước để ghi vào chỗ khác TRƯỚC khi đổi tên), trả đường dẫn mới. Lỗi → ném (bên
    gọi KHÔNG ghi tệp mới)."""
    dst = dst or aside_name(path)
    try:
        _retry(lambda: os.rename(path, dst), path, "cất")
    except OSError as e:
        if isinstance(e, DataError):
            raise
        raise DataBusy("Không cất được tệp %s (%s)." % (os.path.basename(path), e.strerror or type(e).__name__)) from e
    return dst


def _missing(path) -> bool:
    """CHẮC CHẮN chưa có tệp (đúng lỗi không-tìm-thấy) — os.path.exists trả False cả khi không hỏi được (quyền, ổ đĩa lỗi): gieo tệp mặc định đè lên."""
    try:
        os.stat(path)
    except FileNotFoundError:
        return True
    except OSError:
        pass
    return False


@_locked
def _ensure():
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except OSError as e:
        raise DataBusy("Không mở được thư mục app/data (%s)." % (e.strerror or type(e).__name__)) from e
    if _missing(_devices_file()):
        _write(_devices_file(), [])
    if _missing(_groups_file()):
        # máy mới cài từ bản phát hành có kèm app/defaults/groups.json → bắt đầu với nhóm + kịch bản có sẵn. Chỉ khi CHƯA có tệp nhóm:
        # giải nén bản mới đè lên máy đang dùng không bao giờ ghi đè nhóm / kịch bản hiện có.
        seed = []
        try:
            with open(os.path.join(DEFAULTS_DIR, "groups.json"), "r", encoding="utf-8-sig") as f:
                raw = json.load(f)
            # chỉ nhận nhóm đúng dạng (có id, chuẩn hoá kịch bản được); tệp hỏng / sai dạng → bắt đầu trống, KHÔNG làm app không mở được
            for g in raw if isinstance(raw, list) else []:
                if not (isinstance(g, dict) and isinstance(g.get("id"), str) and g["id"]):
                    continue
                g = dict(g, devices=[])        # máy là của riêng từng nơi cài: không mang tên máy của nơi xuất sang
                try:
                    norm_scripts(dict(g))      # nhóm làm hỏng bước chuẩn hoá (vd số lần lặp vô hạn) sẽ làm app lỗi mỗi lần mở → bỏ
                except Exception:
                    continue
                seed.append(g)
        except (OSError, ValueError):
            seed = []
        _write(_groups_file(), seed)
    if _missing(_settings_file()):
        # máy mới cài từ bản phát hành có kèm app/defaults/settings.json → điền sẵn ĐỊA CHỈ web nạp (khoá tool người dùng nhập trong app). Chỉ khi
        # CHƯA có tệp cài đặt: cài đè lên máy đang dùng không bao giờ đổi địa chỉ / khoá người dùng đã nhập. Chỉ nhận ô địa chỉ; tệp hỏng → bỏ qua.
        seed = default_settings()
        if seed:
            _write(_settings_file(), seed)
            try:
                os.chmod(_settings_file(), 0o600)      # tệp này sẽ chứa khoá người dùng nhập → chỉ chủ máy đọc được
            except OSError:
                pass


def _read_strict(path, key=None, patient=False):
    """Tệp danh sách [{key: …}]. Thiếu tệp → FileNotFoundError; bị giữ → DataBusy; hỏng / sai dạng → DataCorrupt. Mọi đường ĐỌC–SỬA–GHI đọc với
    `patient` (chờ đủ lượt): một lời hỏi của giao diện vừa chờ hết lượt không được làm lần ghi kế tiếp hỏng oan (BUSY_MEMO)."""
    data = read_json(path, patient)
    if not isinstance(data, list):
        raise corrupt(path, "không phải một danh sách")
    if key and not all(isinstance(x, dict) and x.get(key) for x in data):
        raise corrupt(path, "có mục thiếu «%s»" % key)
    return data


def _read(path, key=None, patient=False):
    """Như _read_strict, chỉ khác: CHƯA có tệp → [] (chưa khai gì). Đọc hỏng thì ném — trả [] ở đó là lần ghi kế tiếp xoá sạch máy / nhóm."""
    try:
        return _read_strict(path, key, patient)
    except FileNotFoundError:
        return []


def _write(path, data):
    write_json(path, data)


# ---- devices ----
def get_devices(patient=False):
    _ensure(); return _read(_devices_file(), "name", patient)


def get_devices_strict():
    _ensure(); return _read_strict(_devices_file(), "name")


@_locked
def save_devices(devices):
    if not all(isinstance(d, dict) and d.get("name") for d in devices):       # ghi xuống là lần đọc sau từ chối CẢ tệp → mọi máy đều kẹt
        raise DataError("Máy phải có tên — chưa lưu gì vào danh sách máy.")
    _ensure(); _write(_devices_file(), devices); return devices


# Cờ của máy nói về một CÀI ĐẶT TRÊN iPHONE đang gán (không phải của board): «pointer_ring» — con trỏ có viền màu; «key_dialogs» — đã bật Full Keyboard Access,
# bước «nếu thấy … thì bấm» được bấm hộp thoại bằng phím (stepexec).
PHONE_FLAGS = ("pointer_ring", "key_dialogs")


@_locked
def upsert_device(name, udid, label=None):
    if not (isinstance(name, str) and name.strip()):
        raise DataError("Máy phải có tên — chưa lưu gì vào danh sách máy.")
    why = rename_block(name, patient=True)      # hỏi TRONG khoá (save_rename cũng ghi dấu trong khoá này): có dấu rồi thì không ai thêm được dòng cho hai
    if why:                                     # tên đang đổi dở — thêm được là việc đổi tên kẹt ở bước bảng gán
        raise DataError(why)
    devs = get_devices(patient=True)
    for d in devs:
        if d["name"] == name:
            if d.get("udid") != udid:
                for k in PHONE_FLAGS:                # cài đặt trên iPHONE: gán iPhone khác → chưa biết (chạy lại «Con trỏ», bật lại «bấm hộp thoại bằng phím»)
                    d.pop(k, None)
            d["udid"] = udid
            if label is not None: d["label"] = label
            break
    else:
        devs.append({"name": name, "udid": udid, "label": label or name})
    return save_devices(devs)


def device_flag(name, key):
    """Một cờ cấu hình riêng của máy (xem PHONE_FLAGS). Không có / lỗi đọc → None (chỉ dùng để CHỌN cách nhận con trỏ / cách bấm hộp thoại)."""
    try:
        return next((d.get(key) for d in get_devices() if d.get("name") == name), None)
    except Exception:
        return None


@_locked
def set_device_flag(name, key, value):
    """Đặt một cờ của máy; `value` None = gỡ hẳn khoá khỏi dòng (tệp trở lại đúng dạng như chưa từng đặt)."""
    devs = get_devices(patient=True)
    for d in devs:
        if d.get("name") == name:
            if value is None:
                d.pop(key, None)
            else:
                d[key] = value
            return save_devices(devs)
    return devs


@_locked
def delete_device(name):
    devs = [d for d in get_devices(patient=True) if d.get("name") != name]
    return save_devices(devs)


def bare_device(d) -> bool:
    """Dòng CHỈ CÓ TÊN trong danh sách máy: chưa gán iPhone, không nhãn riêng (vd bấm «Sửa» rồi bỏ trống iPhone). Cờ của iPhone (PHONE_FLAGS) → không tính."""
    return not d.get("udid") and d.get("label") in (None, "", d.get("name")) and set(d) <= {"name", "udid", "label", *PHONE_FLAGS}


@_locked
def drop_bare_device(name) -> bool:
    """Gỡ dòng chỉ-có-tên của máy `name`. Xét lại NGAY TRONG khoá: dòng vừa được gán iPhone / đặt nhãn thì giữ nguyên. True = vừa gỡ."""
    devs = get_devices(patient=True)
    keep = [d for d in devs if not (d["name"] == name and bare_device(d))]
    if len(keep) == len(devs):
        return False
    save_devices(keep)
    return True


@_locked
def rename_device(old_name, new_name):
    """Đổi tên board: chuyển cấu hình (udid/label) từ tên cũ -> tên mới. Gọi lại khi đã chuyển rồi thì không đổi gì. Tên mới đã có dòng: dòng TRƠ
    (bare_device — không mất gì) thì thay bằng dòng đang chuyển; có iPhone / nhãn riêng → ném (không xoá im bảng gán của máy khác).
    Dùng khi nạp lại firmware đổi tên BLE, để không để lại 'máy cũ tên cũ'."""
    if not old_name or not new_name or old_name == new_name:
        return get_devices()
    devs = get_devices(patient=True)
    old = next((d for d in devs if d.get("name") == old_name), None)
    if not old:
        return devs
    devs = [d for d in devs if not (d.get("name") == new_name and bare_device(d))]
    if any(d.get("name") == new_name for d in devs):
        raise DataError("Danh sách máy đã có một dòng «%s» với iPhone / nhãn riêng — không ghi đè; xoá dòng «%s» ở trang Thiết bị (vẫn xoá được lúc này), dòng của «%s» sẽ sang "
                        "tên đó." % (new_name, new_name, old_name))
    old["name"] = new_name
    if old.get("label") in (None, "", old_name):   # nhãn mặc định theo tên -> cập nhật theo tên mới
        old["label"] = new_name
    return save_devices(devs)


# ---- dấu «đang đổi tên máy dở» (rename_pending.json) ----
# Nạp firmware tên khác KHÔNG lùi được, còn dữ liệu của máy (ví, bảng gán, nhóm) phải chuyển theo sau. Dấu ghi TRƯỚC lệnh nạp và chỉ xoá khi mọi bước đã
# chuyển xong (hoặc board được thấy vẫn mang tên cũ): còn dấu thì không ai được dùng tên cũ lẫn tên mới. {old, new, at, port, flashed}: `flashed` = đã
# THẤY board mang tên mới — chỉ từ lúc đó mới chuyển dữ liệu; chưa có = chưa rõ board mang tên nào (app tắt giữa lúc nạp…).
RENAME = "rename_pending.json"
_RENAME_MEM = {}             # {đường dẫn tệp dấu: dấu} — lần đổi tên đang dở mà KHÔNG ghi được dấu xuống đĩa (xem keep_rename): tiến trình này vẫn coi là có dấu


def rename_pending(patient=False, wait=True):
    """Dấu đổi tên dở, None = CHẮC CHẮN không có. Không đọc được → DataBusy; hỏng / sai dạng → DataCorrupt (bên gọi phải coi như đang dở)."""
    path = os.path.join(DATA_DIR, RENAME)
    try:
        d = read_json(path, patient, wait)
    except FileNotFoundError:
        return dict(_RENAME_MEM[path]) if path in _RENAME_MEM else None
    if not (isinstance(d, dict) and all(isinstance(d.get(k), str) and d[k] for k in ("old", "new")) and d["old"] != d["new"]):
        raise corrupt(path, "sai dạng")
    return d


@_locked
def save_rename(old, new, port=None, flashed=False):
    """Ghi dấu; trả nội dung vừa ghi. Không ghi được → ném. Trong khoá chung: ai đang ghi danh sách máy thì xong hẳn trước khi có dấu (xem upsert_device)."""
    d = {"old": old, "new": new, "at": time.time(), "port": port, "flashed": bool(flashed)}
    path = os.path.join(DATA_DIR, RENAME)
    write_json(path, d)
    _RENAME_MEM.pop(path, None)
    return d


def keep_rename(old, new, port=None, flashed=False):
    """Board đã có thể mang tên mới mà KHÔNG ghi được dấu → nhớ cặp tên trong bộ nhớ: mọi chốt chặn và bước làm nốt của tiến trình này vẫn thấy (đóng app là mất)."""
    _RENAME_MEM[os.path.join(DATA_DIR, RENAME)] = {"old": old, "new": new, "at": time.time(), "port": port, "flashed": bool(flashed), "unsaved": True}


def clear_rename():
    path = os.path.join(DATA_DIR, RENAME)
    try:
        _retry(lambda: os.remove(path), path, "xoá")
    except FileNotFoundError:
        pass
    _RENAME_MEM.pop(path, None)


def rename_block(name=None, wait=True, patient=False):
    """Vì sao CHƯA dùng được máy `name` (None = bất kỳ máy nào) do đang đổi tên dở; None = không vướng. Chỉ đọc. Không đọc được dấu = không biết máy nào
    đang dở → mọi tên đều vướng. `patient` (bên sắp GHI) / `wait=False`: xem read_bytes (tệp dấu CÓ mà đang bị giữ → vướng ngay, không chờ)."""
    try:
        d = rename_pending(patient, wait)
    except DataCorrupt as e:
        return ("%s Đây là dấu «đang đổi tên máy dở» nên chưa biết máy nào đang dở — mọi máy tạm khoá. Cách gỡ: xem ví, danh sách máy và nhóm đã cùng một "
                "tên với board chưa (chưa thì hỏi người quản trị), rồi chuyển tệp app/data/%s ra khỏi thư mục đó." % (e, RENAME))
    except DataError as e:
        return "%s (Tệp app/data/%s là dấu «đang đổi tên máy dở»: chưa đọc được thì chưa dùng máy nào.)" % (e, RENAME)
    if d is None or (name is not None and name not in (d["old"], d["new"])):
        return None
    return ("Đang đổi tên máy «%s» → «%s» dở (app/data/%s) — hai tên này tạm khoá tới khi dữ liệu chuyển xong; app tự làm nốt khi mở lên hoặc khi bấm "
            "một lệnh trên máy đó." % (d["old"], d["new"], RENAME))


# ---- mã bản tool (install id) ----
_INSTALL_IDS = {}            # thư mục dữ liệu → mã đã đọc: MỘT mã cho cả đời tiến trình (luồng nhận đơn, nhịp tim, đồng bộ dùng chung)
_INSTALL_LOCK = threading.Lock()


def machine_fingerprint() -> str:
    """Dấu của MÁY TÍNH (băm, không lộ mã gốc): «m:…» từ Windows MachineGuid / macOS IOPlatformUUID / Linux machine-id; không đọc được → «h:…» từ
    tên máy tính (chỉ là dự phòng — tên có thể tự đổi, macOS đổi theo mạng). Dùng để biết thư mục dữ liệu có bị chép sang máy tính khác không."""
    import hashlib, platform, socket, subprocess
    raw = ""
    try:
        if os.name == "nt":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                                winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)) as k:
                raw = str(winreg.QueryValueEx(k, "MachineGuid")[0])
        elif platform.system() == "Darwin":
            ioreg = "/usr/sbin/ioreg" if os.path.exists("/usr/sbin/ioreg") else "ioreg"
            out = subprocess.run([ioreg, "-rd1", "-c", "IOPlatformExpertDevice"], capture_output=True, text=True, timeout=5).stdout
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    raw = line.split("=", 1)[-1].strip().strip('"')
                    break
        else:
            for fn in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                try:
                    with open(fn, "r", encoding="utf-8") as f:
                        raw = f.read().strip()
                except OSError:
                    continue
                if raw:
                    break
    except Exception:
        raw = ""
    if raw:
        return "m:" + hashlib.sha256(("ipf-install:" + raw).encode("utf-8")).hexdigest()[:24]
    return _host_fingerprint()


def _host_fingerprint() -> str:
    import hashlib, socket
    return "h:" + hashlib.sha256(("ipf-install-host:" + (socket.gethostname() or "?")).encode("utf-8")).hexdigest()[:24]


def _same_machine(stored: str, now: str) -> bool:
    """Thư mục dữ liệu vẫn ở máy tính đã tạo mã? CHỈ kết luận «khác máy» khi cả hai lần đều đọc được MÃ MÁY (m:) và khác nhau. Lần này chỉ đọc
    được tên máy (h: — đọc mã máy lỗi tạm thời) hay lần tạo chỉ có tên máy → KHÔNG đổi mã (đổi mã = mọi máy iPhone bị coi là của bản tool khác,
    admin phải «Chuyển máy» + nhập lại số dư từng máy). Giới hạn đã biết: thư mục tạo mã lúc chỉ đọc được tên máy, rồi bị chép sang máy khác
    TRƯỚC khi máy cũ đọc được mã máy (để ghi lại dấu m:) — hoặc tên máy đã đổi nên không nâng lên m: được — thì hai máy tính CÙNG MÃ: web nạp
    coi là một bản tool (không tự phát hiện được). Trang tool của web nạp cảnh báo khi một mã bản tool báo từ hai tên máy tính khác nhau."""
    if stored == now:
        return True
    return not (stored.startswith("m:") and now.startswith("m:"))


def install_id() -> str:
    """Mã RIÊNG của bản tool này (32 hex), gửi web nạp ở mọi lời gọi (header X-Farm-Install): web nạp biết máy / đơn / tiền của đơn thuộc bản
    tool nào khi nhiều máy tính dùng chung một khoá. Tạo một lần trong app/data/install.json, kèm dấu máy tính (machine_fingerprint): thư mục
    dữ liệu bị CHÉP sang máy tính khác → mã mới (xem _same_machine cho giới hạn khi không đọc được mã máy). Đọc MỘT lần mỗi tiến trình (không đổi giữa chừng). Tạo / thay
    mã dưới khoá tệp (O_EXCL): các tiến trình của cùng bản tool (app + máy chủ MCP) mở cùng lúc vẫn ra MỘT mã.
    CHỈ tạo mã khi chắc chắn chưa có tệp. Tệp đang bị giữ → DataBusy, hỏng → DataCorrupt, không ghi gì: tạo mã mới đè lên thì web nạp coi mọi máy là
    của bản tool khác. (Không đọc được thì lần hỏi sau đọc lại — chỉ nhớ mã đọc được.)"""
    import secrets
    ddir = DATA_DIR
    with _INSTALL_LOCK:
        if ddir in _INSTALL_IDS:
            return _INSTALL_IDS[ddir]
        path = os.path.join(ddir, "install.json")
        mach = machine_fingerprint()

        def read():
            """(id, machine, created) | None = chắc chắn chưa có tệp."""
            try:
                d = read_json(path, patient=True)
            except FileNotFoundError:
                return None
            i = str(d.get("id") or "") if isinstance(d, dict) else ""
            if not (len(i) == 32 and all(c in "0123456789abcdef" for c in i)):
                raise corrupt(path, "không có mã bản tool")
            return i, str(d.get("machine") or ""), str(d.get("created") or "")

        got = read()
        # mã tạo lúc chỉ đọc được TÊN máy (h:), nay đọc được MÃ máy (m:) và tên máy vẫn như cũ → cùng máy tính: ghi dấu m: vào tệp (giữ mã) để
        # từ nay chép thư mục sang máy khác thì nhận ra (không thì mã tạo bằng tên máy theo thư mục đi mãi)
        upgrade = bool(got) and got[1].startswith("h:") and mach.startswith("m:") and got[1] == _host_fingerprint()
        if upgrade or not (got and _same_machine(got[1], mach)):
            lock = path + ".lock"
            fd = None
            for _ in range(400):                       # ~20 giây (> thời hạn khoá bỏ lại 15 giây): tiến trình khác đang tạo / thay mã
                try:
                    os.makedirs(ddir, exist_ok=True)
                    fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    break
                except FileExistsError:
                    try:
                        if time.time() - os.path.getmtime(lock) > 15:
                            # khoá bỏ lại của tiến trình đã chết: ĐỔI TÊN rồi mới xoá — hai tiến trình cùng thấy khoá cũ thì chỉ một bên đổi
                            # tên được (bên kia FileNotFoundError), không bên nào xoá nhầm khoá mới của bên còn lại
                            dead = lock + ".%d.dead" % os.getpid()
                            os.rename(lock, dead)
                            os.remove(dead)
                            continue
                    except OSError:
                        pass
                    time.sleep(0.05)
                except OSError as e:
                    raise _no_write(lock, e) from e
            if fd is None:
                raise DataBusy("không lấy được khoá tạo mã bản tool (app/data/install.json.lock)")
            try:
                got = read()                           # tiến trình giữ khoá trước có thể đã tạo xong
                upgrade = bool(got) and got[1].startswith("h:") and mach.startswith("m:") and got[1] == _host_fingerprint()
                if upgrade or not (got and _same_machine(got[1], mach)):
                    keep = got[0] if upgrade else secrets.token_hex(16)
                    created = (got[2] if upgrade else "") or time.strftime("%Y-%m-%dT%H:%M:%S")
                    write_json(path, {"id": keep, "machine": mach, "created": created}, indent=None, mode=0o600)
                    got = read()
            finally:
                os.close(fd)
                try:
                    os.remove(lock)
                except OSError:
                    pass
        if not got:
            raise OSError("không tạo / đọc được app/data/install.json (mã bản tool)")
        _INSTALL_IDS[ddir] = got[0]
        return got[0]


# ---- settings (dict) ----
# những ô bản phát hành được phép điền sẵn: CHỈ địa chỉ web nạp. Khoá tool không bao giờ đi kèm bộ cài (repo công khai: ai tải bộ cài là có khoá
# → xin được đơn kèm mật khẩu game của khách). Tệp mặc định lỡ có khoá → khoá bị bỏ qua.
DEFAULT_SETTING_KEYS = ("gateway_url",)


def default_settings() -> dict:
    """Cài đặt đi kèm bản phát hành (app/defaults/settings.json): CHỈ địa chỉ web nạp, chỉ khi là http(s). Không có / hỏng → {}."""
    try:
        with open(os.path.join(DEFAULTS_DIR, "settings.json"), "r", encoding="utf-8-sig") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out = {k: raw[k].strip() for k in DEFAULT_SETTING_KEYS if isinstance(raw.get(k), str) and raw[k].strip() and len(raw[k]) <= 500}
    url = out.get("gateway_url", "")
    if not url.lower().startswith(("https://", "http://")):
        return {}
    return out


def get_settings(patient=False):
    """Cài đặt đã lưu; CHƯA có tệp → {}. Đọc hỏng → ném DataBusy / DataCorrupt (không phải «chưa cấu hình gì»)."""
    _ensure()
    try:
        d = read_json(_settings_file(), patient)
    except FileNotFoundError:
        return {}
    if not isinstance(d, dict):
        raise corrupt(_settings_file(), "sai dạng")
    return d


@_locked
def save_settings(patch):
    s = get_settings(patient=True)
    s.update(patch)
    _write(_settings_file(), s)
    try:
        os.chmod(_settings_file(), 0o600)      # có khoá API → chỉ chủ máy đọc được
    except OSError:
        pass
    return s


@_locked
def update_settings(fn):
    """Đọc → `fn(cài đặt)` sửa tại chỗ → ghi, trong CÙNG một khoá: cho mục nhiều máy cùng sửa một lúc (vd dấu «lang_pending» của
    iphonesetup — đọc ngoài khoá rồi save_settings thì hai máy ghi cùng lúc làm mất dấu của một máy)."""
    s = get_settings(patient=True)
    fn(s)
    _write(_settings_file(), s)
    try:
        os.chmod(_settings_file(), 0o600)
    except OSError:
        pass
    return s


# ---- groups (nhóm máy + danh sách kịch bản) ----
# group = {id, name, devices:[board_name...] (một máy có thể ở NHIỀU nhóm), created, updated,
#          scripts:[{id, name, steps:[...], mode:"once"|"loop"|"orders", loops:int, orders:{…}}]}
# Cách chạy nằm TRONG kịch bản (1 lần / lặp N vòng / nhận đơn từ gateway); một máy chỉ chạy một kịch bản một lúc (runner giữ chỗ theo tên máy).
# Kịch bản NHẬN ĐƠN mang khối `orders` = {pool, steps:{login:[],otp:[],nav:[],purchase:[],after:[],finish:[]}, login_wait, purchase_wait,
# check_keyboard, gw_steps_copied, gw_copied_phases}. Bước của một đơn CHỈ soạn ở đây (gateway không còn soạn bước); `gw_steps_copied` = đã
# chép một lần các bước đời cũ còn lưu ở pool trên gateway vào kịch bản, `gw_copied_phases` = những giai đoạn lần chép đó đã điền (sổ riêng
# của backend — giao diện không cần gửi lại; xem adopt_gateway_steps, save_group).
def api_defaults(api=None):
    """Chuẩn hoá khối cấu hình nhận đơn `orders` của kịch bản (thiếu gì bù mặc định)."""
    api = dict(api) if isinstance(api, dict) else {}
    steps = api.get("steps") if isinstance(api.get("steps"), dict) else {}
    api["pool"] = str(api.get("pool") or "")
    # mỗi giai đoạn là một DANH SÁCH các bước (dict); dữ liệu rác (chuỗi, số, phần tử không phải bước) bị bỏ — không để nó tới bộ chạy
    api["steps"] = {ph: [x for x in steps.get(ph) if isinstance(x, dict)] if isinstance(steps.get(ph), list) else [] for ph in API_PHASES}

    def _num(key, default, lo, hi):
        try:
            return max(lo, min(hi, int(api.get(key, default))))
        except (TypeError, ValueError):
            return default
    api["login_wait"] = _num("login_wait", 45, 5, 600)
    api["purchase_wait"] = _num("purchase_wait", 60, 5, 600)
    api["check_keyboard"] = bool(api.get("check_keyboard", True))
    # «dùng lại phiên đăng nhập khi đơn sau cùng tài khoản game trên cùng iPhone» (jobflow, chỉ kịch bản đổi tài khoản bằng Data Transfer):
    # MẶC ĐỊNH TẮT — chỉ bật (true) khi đã chạy thật A→B→A trên máy thật. Không phải true / false → bỏ (coi như tắt)
    if not isinstance(api.get("reuse_login"), bool):
        api.pop("reuse_login", None)
    # lối «Mở lại game (không đăng nhập lại)» khi đơn TREO sau đăng nhập (jobflow._reopen_steps): MẶC ĐỊNH TẮT — chỉ bật khi đã đo trên máy thật
    # rằng mở lại app thường (không `fresh`) vẫn còn ở tài khoản của khách
    if not isinstance(api.get("hold_relaunch"), bool):
        api.pop("hold_relaunch", None)
    api["gw_steps_copied"] = api.get("gw_steps_copied") is True
    filled = api.get("gw_copied_phases")
    api["gw_copied_phases"] = [ph for ph in API_PHASES if isinstance(filled, list) and ph in filled]
    return api


RULES_MAX = 12                   # số luật tối đa của một kịch bản
RULE_THEN_MAX = 1800            # «bấm xong thì chờ chữ …» chờ tối đa chừng này giây (tải bản cập nhật game có thể mất nhiều phút)


def norm_rules(raw):
    """«Luật luôn bật» của kịch bản → [{text, tap[, then, then_max][, scroll, scroll_max]}]: thấy chữ `text` → bấm nút `tap` (trống = bấm
    chính chữ đó); có `then` thì sau khi bấm chờ nút đó hiện (tối đa `then_max` giây) rồi bấm nó; có `scroll` thì nút chưa thấy → lướt TRONG
    hộp theo hướng đó (tối đa `scroll_max` lần) tìm nút. Luật thiếu chữ cần thấy bị bỏ; tối đa RULES_MAX luật."""
    out = []
    for r in raw if isinstance(raw, list) else []:
        if not isinstance(r, dict):
            continue
        text = " ".join(str(r.get("text") or "").split())[:120]
        if not text:
            continue
        rule = {"text": text, "tap": " ".join(str(r.get("tap") or "").split())[:120]}
        then = " ".join(str(r.get("then") or "").split())[:120]
        if then:
            try:
                wait = int(float(r.get("then_max") or 600))
            except (TypeError, ValueError, OverflowError):
                wait = 600
            rule.update(then=then, then_max=max(5, min(wait, RULE_THEN_MAX)))
        # `scroll` (up / down / left / right — hướng ngón tay) + `scroll_max`: nút nằm cuối nội dung dài của hộp → lướt TRONG hộp tìm nút
        # (stepexec.scroll_tap); hướng lạ → bỏ
        sc = str(r.get("scroll") or "").strip().lower()
        if sc in ("up", "down", "left", "right"):
            try:
                n = int(float(r.get("scroll_max") or 8))
            except (TypeError, ValueError, OverflowError):
                n = 8
            rule.update(scroll=sc, scroll_max=max(1, min(n, 20)))
        # `before_buy`: luật này được chạy THÊM một lần ngay trước lần chạm mua ĐẦU TIÊN của đơn (hộp đè lên danh sách gói, vd «Show Ad
        # Rewards?») — jobflow._clear_before_buy; không bao giờ sau khi đã chạm bước mua
        # `in_nav`: luật CHỈ dùng ở chặng «Vào danh sách gói» của đơn (đã đăng nhập, chưa mua), xét TRƯỚC mỗi bước + khi bước hỏng — không phải luật
        # luôn bật (stepexec.stage_on). Không đi cùng `before_buy`: chữ của luật đó thành chữ CHẶN ô gói (khớp chuỗi con — «OK» khớp cả «Tokens»)
        if r.get("in_nav") is True:
            rule["in_nav"] = True
        elif r.get("before_buy") is True:
            rule["before_buy"] = True
        # `check` (+ `tap_retry`): tích ô bên trái dòng chữ đó rồi mới bấm nút (nút xám tới khi tích) — stepexec.scroll_tap / _tick
        check = " ".join(str(r.get("check") or "").split())[:120]
        if check:
            try:
                n = int(float(r.get("tap_retry") if r.get("tap_retry") not in (None, "") else 3))
            except (TypeError, ValueError, OverflowError):
                n = 3
            rule.update(check=check, tap_retry=max(0, min(n, 5)))
        out.append(rule)
        if len(out) >= RULES_MAX:
            break
    return out


def norm_scripts(group):
    """Chuẩn hoá danh sách kịch bản của nhóm. MỖI kịch bản tự mang cách chạy của nó:
         {id, name, steps:[...], mode:"once"|"loop"|"orders", loops:int (chỉ khi lặp; 0 = vô hạn)}.
    Cách chạy «orders» = KỊCH BẢN NHẬN ĐƠN từ gateway: máy đứng chờ → gateway có đơn → tool giữ chỗ (xin đơn) cho máy → chạy các bước theo
    giai đoạn của đơn. Cấu hình nằm ở khoá `orders` (pool + bước từng giai đoạn + thời gian chờ) và được giữ lại cả khi kịch bản tạm chuyển
    sang cách chạy khác.
    Dữ liệu đời cũ được đổi NGAY KHI ĐỌC (lần lưu kế tiếp ghi lại dạng mới):
      • nhóm chỉ có `steps`, chưa có khoá `scripts` → 1 kịch bản «Kịch bản 1» (id cố định «k1»; chạy theo `mode`/`loops` cũ của nhóm);
      • NHÓM NHẬN ĐƠN kiểu cũ (`mode: "api"` + khối `api` của nhóm) → thêm 1 kịch bản nhận đơn «Nhận đơn» (id cố định «don») mang đúng cấu hình đó.
    Có khoá `scripts` (kể cả rỗng) thì danh sách đó là chuẩn — không dựng lại từ `steps` cũ. Sau khi chuẩn hoá nhóm KHÔNG còn `steps` /
    `active_script` / `mode` / `loops` / `api`: cách chạy chỉ nằm trong kịch bản."""
    raw = group.get("scripts")
    legacy_orders = group.get("mode") == "api"
    if raw is None:
        old_mode = "loop" if group.get("mode") == "loop" else "once"
        raw = [{"id": "k1", "name": "Kịch bản 1", "steps": group.get("steps") or [], "mode": old_mode,
                "loops": group.get("loops", 0 if old_mode == "loop" else 1)}] if group.get("steps") else []
    scripts, seen = [], set()
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict):
            continue
        sid = str(s.get("id") or "")
        while not sid or sid in seen:
            sid = uuid.uuid4().hex[:6]
        seen.add(sid)
        name = str(s.get("name") or "").strip()[:80] or "Kịch bản %d" % (len(scripts) + 1)
        steps = s.get("steps")
        mode = s.get("mode") if s.get("mode") in ("loop", "orders") else "once"
        try:
            loops = max(0, min(100000, int(s.get("loops", 0 if mode == "loop" else 1))))
        except (TypeError, ValueError):
            loops = 0 if mode == "loop" else 1
        sc = {"id": sid, "name": name, "steps": list(steps) if isinstance(steps, list) else [], "mode": mode, "loops": loops}
        if mode == "orders" or isinstance(s.get("orders"), dict):
            sc["orders"] = api_defaults(s.get("orders") if isinstance(s.get("orders"), dict) else None)
        rules = norm_rules(s.get("rules"))
        if rules:                                  # «luật luôn bật» (xem norm_rules) — chỉ ghi khi có
            sc["rules"] = rules
        scripts.append(sc)
    if legacy_orders:
        sid = "don"
        while sid in seen:                      # id phải Y HỆT ở mọi lần đọc (trước khi nhóm được lưu lại) → nối thêm «1», không lấy ngẫu nhiên
            sid += "1"
        scripts.append({"id": sid, "name": "Nhận đơn", "steps": [], "mode": "orders", "loops": 1, "orders": api_defaults(group.get("api"))})
    group["scripts"] = scripts
    for old in ("steps", "active_script", "mode", "loops", "api"):
        group.pop(old, None)
    return group


def pick_script(group, ref=None):
    """Kịch bản của nhóm theo id hoặc tên (không phân biệt hoa thường / dấu cách thừa); `ref` rỗng → chỉ khi nhóm có ĐÚNG 1 kịch bản.
    Không tìm ra / mơ hồ → None."""
    scripts = group.get("scripts") or []
    if not ref:
        return scripts[0] if len(scripts) == 1 else None
    want = " ".join(str(ref).split()).lower()
    hits = [s for s in scripts if s["id"] == ref] or [s for s in scripts if " ".join(s["name"].split()).lower() == want]
    return hits[0] if len(hits) == 1 else None


def get_groups(patient=False):
    _ensure(); return [norm_scripts(g) for g in _read(_groups_file(), "id", patient)]


def get_groups_strict():
    _ensure(); return [norm_scripts(g) for g in _read_strict(_groups_file(), "id")]


def get_group(group_id):
    for g in get_groups():
        if g["id"] == group_id:
            return g
    return None


@_locked
def save_group(group):
    _ensure()
    groups = get_groups(patient=True)
    if not group.get("id"):
        group["id"] = uuid.uuid4().hex[:8]
        group["created"] = time.time()
    norm_scripts(group)
    group.setdefault("devices", [])
    # Bản gửi lên có thể CŨ HƠN lần chép bước đời cũ từ gateway (trình sửa giữ bản sao của nhóm; việc chép diễn ra ở backend): kịch bản đã lưu
    # mang dấu «đã chép» mà bản gửi lên thì chưa → người sửa chưa hề thấy các bước vừa chép. Khi đó dấu được giữ, và CHỈ những giai đoạn lần
    # chép đã điền (gw_copied_phases) mà bản gửi lên còn để trống mới lấy theo bản đã lưu — giai đoạn khác người dùng xoá trống thì trống thật.
    was = {s["id"]: s for g in groups if g["id"] == group["id"] for s in g["scripts"] if "orders" in s}
    for s in group["scripts"]:
        old = was.get(s["id"])
        if not (old and "orders" in s):
            continue
        saved, new = old["orders"], s["orders"]
        if saved["gw_steps_copied"] and not new["gw_steps_copied"]:
            new["gw_steps_copied"] = True
            for ph in saved["gw_copied_phases"]:
                if not new["steps"][ph]:
                    new["steps"][ph] = saved["steps"][ph]
        if new["gw_steps_copied"] and not new["gw_copied_phases"]:
            new["gw_copied_phases"] = saved["gw_copied_phases"]          # sổ của backend: bản gửi lên không mang theo thì giữ cái đang có
    group["updated"] = time.time()
    for i, g in enumerate(groups):
        if g["id"] == group["id"]:
            groups[i] = group
            break
    else:
        groups.append(group)
    _write(_groups_file(), groups)
    return group


@_locked
def adopt_gateway_steps(group_id, script_id, legacy, bad=None):
    """CHÉP MỘT LẦN các bước đời cũ còn lưu ở pool trên gateway vào kịch bản nhận đơn. `legacy` = {giai đoạn: [bước dạng của tool]};
    `bad` = {giai đoạn: lời báo} cho giai đoạn mà bước đời cũ SAI DẠNG (không đổi được).
    Chỉ điền giai đoạn mà kịch bản đang TRỐNG, rồi đánh dấu `orders.gw_steps_copied` — từ đó không bao giờ chép lại (người dùng xoá hết bước
    của một giai đoạn thì nó trống thật). Kịch bản đang trống đúng một giai đoạn sai dạng → KHÔNG chép gì, không đánh dấu (`blocked`): trước
    đây máy từ chối chạy trong trường hợp đó, không được lặng lẽ chạy thiếu một giai đoạn.
    Trả None nếu nhóm không có kịch bản nhận đơn đó; ngược lại {"copied": {giai đoạn: số bước vừa chép}, "blocked": {giai đoạn: lời báo},
    "already": đã chép từ trước (không ghi gì)}."""
    groups = get_groups(patient=True)
    g = next((x for x in groups if x["id"] == group_id), None)
    sc = next((s for s in (g or {}).get("scripts", []) if s["id"] == script_id), None)
    if sc is None or sc.get("mode") != "orders":
        return None
    o = sc["orders"]
    if o["gw_steps_copied"]:
        return {"copied": {}, "blocked": {}, "already": True}
    blocked = {ph: str(msg) for ph, msg in (bad or {}).items() if ph in API_PHASES and not o["steps"][ph]}
    if blocked:
        return {"copied": {}, "blocked": blocked, "already": False}
    copied = {}
    for ph in API_PHASES:
        add = [dict(s) for s in (legacy.get(ph) or []) if isinstance(s, dict) and s.get("type")]
        if add and not o["steps"][ph]:
            o["steps"][ph] = add
            copied[ph] = len(add)
    o["gw_steps_copied"] = True
    o["gw_copied_phases"] = list(copied)
    g["updated"] = time.time()
    _write(_groups_file(), groups)
    return {"copied": copied, "blocked": {}, "already": False}


@_locked
def delete_group(group_id):
    groups = [g for g in get_groups(patient=True) if g["id"] != group_id]
    _write(_groups_file(), groups)
    return True


def groups_of_device(name):
    """Mọi nhóm (list dict) có máy `name` — một máy có thể ở NHIỀU nhóm."""
    return [g for g in get_groups() if name in g.get("devices", [])]


@_locked
def add_device_to_group(name, group_id):
    """Thêm máy vào nhóm `group_id` (giữ nguyên các nhóm khác của máy). False nếu nhóm không tồn tại."""
    groups = get_groups(patient=True)
    g = next((x for x in groups if x["id"] == group_id), None)
    if g is None:
        return False
    if name not in g.setdefault("devices", []):
        g["devices"].append(name)
        _write(_groups_file(), groups)
    return True


@_locked
def remove_device_from_group(name, group_id):
    """Bỏ máy khỏi MỘT nhóm (các nhóm khác của máy giữ nguyên). False nếu nhóm không tồn tại."""
    groups = get_groups(patient=True)
    g = next((x for x in groups if x["id"] == group_id), None)
    if g is None:
        return False
    if name in g.get("devices", []):
        g["devices"] = [d for d in g["devices"] if d != name]
        _write(_groups_file(), groups)
    return True


@_locked
def rename_in_groups(old_name, new_name):
    """Máy đổi tên (nạp lại firmware) → đổi tên trong MỌI nhóm chứa nó, giữ vị trí."""
    if not old_name or not new_name or old_name == new_name:
        return
    groups = get_groups(patient=True)
    changed = False
    for g in groups:
        devs = g.get("devices", [])
        if old_name in devs:
            out = []
            for d in devs:
                d = new_name if d == old_name else d
                if d not in out:
                    out.append(d)
            g["devices"] = out
            changed = True
    if changed:
        _write(_groups_file(), groups)
