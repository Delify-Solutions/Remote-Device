#!/usr/bin/env python3
"""
wallets.py — VÍ của từng máy nạp, do TOOL quản lý (nguồn gốc; web nạp chỉ giữ bản sao).

Mỗi máy (tên máy trong tool) trả tiền mua gói bằng MỘT tài khoản Apple đăng nhập trên máy, ở MỘT loại tiền (vùng App Store):
  - wallets.json        : {"wallets": {máy: {apple_account, currency, active, note, pw}}, "applied": [id sự kiện web nạp đã áp], "acks": [id chờ báo]}
                           `pw` = mật khẩu Apple ID ĐÃ MÃ HOÁ (Fernet, khoá ở secret.key cạnh đó) — chỉ để gõ vào bảng mua của App Store.
  - wallet-ledger.jsonl : SỔ CHỈ GHI THÊM, mỗi dòng một việc: {t, machine, kind, currency, d_balance, d_held, note, job, event, actor}
                           số dư = tổng d_balance, đang tạm giữ = tổng d_held (×100, số nguyên), theo đúng loại tiền của dòng.
Tiền của từng ĐƠN (mua / tạm giữ / admin chốt / hoàn) do web nạp tính và gửi về thành sự kiện qua /api/tool/farm/sync (`wallet_events`):
tool áp MỖI id MỘT lần (nhớ trong `applied`), rồi báo lại trong `wallet_acks` ở lần đồng bộ sau. Nạp tiền / chỉnh số dư thì làm ở tool.
Khi xin đơn, tool gửi «loại tiền + còn dùng được» (claim_info) — web nạp tự trừ thêm các khoản tool chưa kịp nhận.
Ví cũng KHAI ĐƯỢC TRÊN WEB NẠP (máy nào · tài khoản Apple nào · loại tiền · số dư): web gửi về trong `wallet_config` của /sync, tool áp theo
số `rev` (thông tin) và `balance_rev` (đặt lại số dư — mỗi số một lần) rồi báo lại hai số đã áp trong bản sao ví (apply_config). Sổ vẫn ở đây.

Mật khẩu Apple ID KHÔNG BAO GIỜ ra khỏi máy tính này: không gửi web nạp / Telegram / AI, không trả về giao diện (chỉ «có / chưa có»).
"""
from __future__ import annotations
import collections, contextlib, hashlib, json, os, re, threading, time, unicodedata

import store

def _p(name: str) -> str:
    return os.path.join(store.DATA_DIR, name)        # tính lại mỗi lần: bài thử đổi thư mục dữ liệu thì ví đi theo


ZERO_DECIMAL = ("JPY", "KRW", "VND", "IDR", "CLP", "TWD", "HUF", "ISK")
MAX = 100_000_000_000_000          # giống gateway (Money::MAX)
APPLIED_KEEP = 5000                 # nhớ bấy nhiêu id sự kiện gần nhất đã áp (gateway chỉ gửi lại sự kiện CHƯA ack)
EVENT_KINDS = ("purchase", "hold", "release", "charge", "refund")
KINDS = {"topup": "Nạp tiền", "adjust": "Chỉnh số dư", "purchase": "Mua gói", "hold": "Tạm giữ", "release": "Nhả tạm giữ",
         "charge": "Trừ khi đối soát", "refund": "Hoàn tiền đơn"}
LINE_MAX = 8192                     # một dòng sổ không bao giờ dài tới vậy (ghi chú ≤ 300 chữ)
BOM = b"\xef\xbb\xbf"              # tệp sửa tay bằng Notepad / PowerShell có thể mang dấu này ở đầu
_lock = threading.RLock()
_held = threading.local()


@contextlib.contextmanager
def _flock():
    """Khoá GHI ví cho cả tiến trình lẫn giữa các tiến trình (app cửa sổ + bản web cùng mở): mọi «đọc–sửa–ghi» wallets.json và mọi lần
    ghi sổ đi qua đây. Gọi lồng nhau trong cùng luồng thì không khoá lại."""
    with _lock:
        if getattr(_held, "n", 0):
            _held.n += 1
            try:
                yield
            finally:
                _held.n -= 1
            return
        path = _p("wallets.lock")
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            f = store._retry(lambda: open(path, "a+b"), path, "mở")      # (chương trình khác mở tệp này không chia sẻ → thử lại như mọi tệp dữ liệu, rồi mới báo)
        except store.DataBusy as e:
            raise WalletError(str(e)) from e
        except OSError as e:
            raise WalletError("Không mở được tệp wallets.lock (%s) — chưa ghi gì vào ví." % store.err_text(e)) from e
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                while True:
                    try:
                        msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
                        break
                    except OSError:
                        time.sleep(0.05)
            else:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            _held.n = 1
            try:
                yield
            finally:
                _held.n = 0
                if os.name == "nt":
                    import msvcrt
                    try:
                        f.seek(0)
                        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                else:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        finally:
            f.close()


class WalletError(Exception):
    """Lỗi người dùng nhập (câu tiếng Việt hiện được ngay)."""


class KeyBroken(WalletError):
    """secret.key trống / hỏng (đọc được tệp nhưng không phải một khoá)."""


def _read(path) -> bytes:
    """store.read_bytes; đang giữ khoá ví (= đọc để SỬA rồi ghi) thì luôn chờ đủ lượt: lời đọc khác vừa chờ hết lượt không được làm bên ghi hỏng sớm."""
    return store.read_bytes(path, patient=bool(getattr(_held, "n", 0)))


def _put_file(path: str, data: bytes):
    """Thay trọn một tệp của ví (tệp tạm nằm hẳn trên đĩa → thay tệp cũ), dưới khoá ví. Hỏng ở bước nào cũng xoá tệp tạm, tệp cũ còn nguyên."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())                 # ghi hẳn xuống đĩa rồi mới thay tệp cũ (mất điện không để lại tệp dở)
        try:
            os.chmod(tmp, 0o600)                 # có mật khẩu Apple ID (đã mã hoá) / khoá / tiền → chỉ chủ máy đọc được
        except OSError:
            pass
        _replace(tmp, path)
    except OSError as e:
        raise store._no_write(path, e) from e    # (lời lỗi chỉ nêu tên tệp)
    finally:
        try:
            os.remove(tmp)                       # (thay xong thì không còn)
        except OSError:
            pass


# ---------- tiền ----------
# Ký hiệu / tên nước hay gõ → mã ISO (giống Money::ALIASES của gateway). Không có «KR»: «kr» viết hoa thành «KR» mà «kr» là tiền Bắc Âu.
ALIASES = {"¥": "JPY", "￥": "JPY", "円": "JPY", "JP": "JPY", "$": "USD", "US$": "USD", "US": "USD", "€": "EUR", "EU": "EUR",
           "£": "GBP", "GB": "GBP", "UK": "GBP", "₩": "KRW", "₫": "VND", "Đ": "VND", "VN": "VND", "CH": "CHF", "DK": "DKK",
           "SE": "SEK", "NO": "NOK", "CN": "CNY", "RMB": "CNY", "HK$": "HKD", "HK": "HKD", "S$": "SGD", "SG": "SGD", "NT$": "TWD", "TW": "TWD",
           "฿": "THB", "TH": "THB", "RP": "IDR", "ID": "IDR", "A$": "AUD", "AU": "AUD", "C$": "CAD", "CA": "CAD"}
SYMBOLS = {"JPY": "¥", "USD": "$", "EUR": "€", "GBP": "£", "KRW": "₩", "VND": "₫", "CHF": "Fr.", "CNY": "¥", "HKD": "HK$", "SGD": "S$",
           "TWD": "NT$", "THB": "฿", "IDR": "Rp", "AUD": "A$", "CAD": "C$", "DKK": "kr", "SEK": "kr", "NOK": "kr"}


def currency(v) -> str | None:
    """Nhãn loại tiền (chỉ để so khớp ví ⇄ giá gói và đối soát): «¥» / «JP» / «jpy» → «JPY»; nhãn khác («kr») giữ nguyên, viết hoa."""
    c = str(v or "").strip().upper()
    c = c.replace(".", "")                 # gateway bỏ dấu chấm trong nhãn («kr.» → «KR») — phải làm y hệt thì ví mới khớp giá
    c = ALIASES.get(c, c)
    # mã 3 chữ, hoặc nhãn khác (vd «kr» → «KR»): 1–6 chữ / ký hiệu tiền, không số, không khoảng trắng (giống Money::currency của gateway)
    return c if 1 <= len(c) <= 6 and all(ch.isalpha() or unicodedata.category(ch) == "Sc" for ch in c) else None


def label(cur) -> str:
    """«JPY ¥» — mã kèm ký hiệu cho giao diện."""
    c = str(cur or "").upper()
    return "%s %s" % (c, SYMBOLS[c]) if c in SYMBOLS else c


def parse_money(raw, cur: str, signed: bool = False) -> int | None:
    """Chữ người nhập → số tiền ×100 (đúng luật của web nạp, Money::parse): «1500», «1.500», «1,500.50», «1.500,50», «63,5»…
    Một dấu chấm / phẩy kèm 1–2 chữ số sau = phần lẻ; nhóm đúng 3 chữ số = dấu nghìn; tiền không phần lẻ (JPY…) mà có lẻ → sai."""
    s = str(raw if raw is not None else "").strip()
    for ch in (" ", " ", " ", "'", "_"):
        s = s.replace(ch, "")
    neg = False
    if s[:1] in ("-", "+"):
        if not signed:
            return None
        neg, s = s[0] == "-", s[1:]
    if not re.fullmatch(r"\d[\d.,]*\d|\d", s):
        return None
    dot, comma = s.rfind("."), s.rfind(",")
    int_part, frac = s, ""
    if dot >= 0 and comma >= 0:
        pos = max(dot, comma)
        int_part, frac = s[:pos], s[pos + 1:]
        if s[pos] in int_part:
            return None
    elif dot >= 0 or comma >= 0:
        parts = s.split("." if dot >= 0 else ",")
        if len(parts) == 2 and len(parts[1]) <= 2:
            int_part, frac = parts
        elif any(len(g) != 3 for g in parts[1:]):
            return None
    int_part = int_part.replace(".", "").replace(",", "")
    if not int_part or len(int_part) > 13 or len(frac) > 2 or not int_part.isdigit() or (frac and not frac.isdigit()):
        return None
    cents = int(frac.ljust(2, "0")) if frac else 0
    if cents and cur.upper() in ZERO_DECIMAL:
        return None
    v = int(int_part) * 100 + cents
    if v > MAX:
        return None
    return -v if neg else v


def fmt(x100, cur) -> str:
    """40000000 JPY → «400.000 JPY», 80 CHF → «0,80 CHF» (giống thông báo của tool / web nạp)."""
    try:
        v = int(x100)
    except (TypeError, ValueError):
        return "?"
    cur = str(cur or "").upper()
    neg, v = v < 0, abs(v)
    whole, part = divmod(v, 100)
    s = "{:,}".format(whole).replace(",", ".")
    if cur not in ZERO_DECIMAL:
        s += ",%02d" % part
    return ("-" if neg else "") + s + (" " + cur if cur else "")


def mask(acc: str) -> str:
    """apple01@example.com → a***@example.com (ghi nhật ký máy / gửi Telegram)."""
    acc = str(acc or "").strip()
    at = acc.rfind("@")
    if at > 0:
        return acc[0] + "***" + acc[at:]
    return "*" * len(acc) if len(acc) <= 4 else acc[:2] + "***" + acc[-2:]


# ---------- mã hoá mật khẩu Apple ID ----------
def _fernet():
    from cryptography.fernet import Fernet
    with _flock():                          # hai tiến trình cùng tạo khoá lần đầu → chỉ MỘT khoá (khác khoá là không giải mã được)
        path = _p('secret.key')
        try:
            key = _read(path)
        except FileNotFoundError:               # CHỈ khi chưa có khoá mới tạo (đang bị giữ mà tạo mới là mất mọi mật khẩu đã lưu)
            key = Fernet.generate_key()
            _put_file(path, key)
        except store.DataBusy as e:
            raise WalletError(str(e)) from e
        try:
            return Fernet(key.strip())
        except ValueError:
            raise KeyBroken("Khoá mã hoá mật khẩu (app/data/secret.key) trống hoặc hỏng — khôi phục tệp đó từ bản sao lưu; không có bản sao thì chuyển nó ra "
                            "chỗ khác rồi nhập lại mật khẩu Apple ID của từng máy.") from None


def _enc(text: str) -> str:
    return _fernet().encrypt(text.encode("utf-8")).decode("ascii")


def _dec(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except KeyBroken:
        return None                 # khoá hỏng: mật khẩu đã lưu không giải mã được nữa → như chưa lưu (bộ chạy đơn từ chối nhận đơn, báo admin)
    except WalletError:
        raise                       # tệp khoá đang bị giữ: KHÔNG phải «chưa lưu mật khẩu»
    except Exception:
        return None                 # khoá đổi / tệp hỏng → coi như chưa có mật khẩu (không đoán)


# ---------- tệp ----------
def _load() -> dict:
    """Tệp ví; CHƯA có tệp → chưa khai ví nào. Đang bị giữ / hỏng → WalletError: KHÔNG coi là rỗng — máy sẽ nhận đơn không kiểm tiền, và lần ghi sau
    xoá sạch ví + mật khẩu đã lưu."""
    try:
        d = store.read_json(_p('wallets.json'), patient=bool(getattr(_held, "n", 0)))      # (chờ đủ lượt khi đọc để sửa — xem _read)
    except FileNotFoundError:
        d = {}
    except store.DataBusy as e:
        raise WalletError(str(e)) from e
    except store.DataCorrupt as e:                       # (mất điện giữa lúc ghi…)
        raise WalletError("Tệp ví (app/data/wallets.json) đọc không được: %s" % e) from e
    if not isinstance(d, dict):
        raise WalletError("Tệp ví (app/data/wallets.json) sai dạng — khôi phục từ bản sao lưu rồi mở lại app.")
    d.setdefault("wallets", {})
    d.setdefault("applied", [])
    d.setdefault("acks", [])
    if not (isinstance(d["wallets"], dict) and isinstance(d["applied"], list) and isinstance(d["acks"], list)
            and all(isinstance(w, dict) and w.get("currency") for w in d["wallets"].values())):
        raise WalletError("Tệp ví (app/data/wallets.json) sai dạng — khôi phục từ bản sao lưu rồi mở lại app.")
    if not isinstance(d.get("web"), dict):
        d["web"] = {}                    # {máy: {rev, balance_rev}} — cấu hình ví khai trên web nạp đã áp tới số nào
    return d


def _save(d: dict):
    _put_file(_p('wallets.json'), json.dumps(d, ensure_ascii=False, indent=2).encode("utf-8"))


def _replace(tmp: str, path: str):
    """store.replace_retry (thử lại, không sót tệp tạm); hết lượt → WalletError."""
    try:
        store.replace_retry(tmp, path)
    except store.DataBusy as e:
        raise WalletError("Không ghi được tệp ví (đang bị chương trình khác giữ) — thử lại sau ít giây.") from e


def _ledger() -> list:
    """Mọi bản ghi ĐỌC ĐƯỢC của sổ; CHƯA có sổ → []. Đang bị giữ → WalletError. Dòng hỏng ở giữa thì bỏ qua (chủ dự án chốt: máy vẫn nhận đơn, chỉ
    báo) — việc báo ở damage() + luồng tự báo web, không ở đây: ví được đọc rất nhiều lần."""
    return _scan()[0]


def _line(raw: bytes):
    """Một dòng sổ → dict; không phải JSON / không phải một bản ghi / số tiền không phải số / loại việc, loại tiền không phải chữ → None."""
    try:
        e = json.loads(raw.decode("utf-8"))
        if not isinstance(e, dict) or not all(isinstance(e.get(k), (str, type(None))) for k in ("kind", "currency")):
            return None
        int(e.get("d_balance") or 0), int(e.get("d_held") or 0)
    except (ValueError, TypeError, OverflowError, RecursionError):       # (ValueError gồm cả UnicodeDecodeError)
        return None
    return e


def _torn(raw: bytes) -> bool:
    """Khối cuối tệp không có xuống dòng và không đọc được: một dòng GHI DỞ (True), hay phần sổ bị hỏng (False) — một lần ghi không bao giờ dài hơn
    LINE_MAX, dài hơn nghĩa là trong đó có thể có nhiều dòng thật → coi là dòng hỏng, để nguyên tại chỗ và báo."""
    return len(raw) <= LINE_MAX


def _scan() -> tuple:
    """(các bản ghi đọc được, [(số thứ tự, nguyên byte) các dòng HỎNG]). Chưa có tệp → ([], []); bị giữ → WalletError. Dòng CUỐI ghi dở (_torn — mất điện
    giữa lúc ghi) thì không tính là hỏng: nó chưa từng ghi xong; lần ghi kế tiếp cất nó đi (_mend_tail)."""
    try:
        data = _read(_p('wallet-ledger.jsonl'))
    except FileNotFoundError:
        return [], []
    except store.DataBusy as e:
        raise WalletError(str(e)) from e
    out, bad = [], []
    lines = data[len(BOM):].split(b"\n") if data.startswith(BOM) else data.split(b"\n")
    for n, raw in enumerate(lines, 1):
        if not raw.strip():
            continue
        e = _line(raw)
        if e is not None:
            out.append(e)
        elif n < len(lines) or not _torn(raw):
            bad.append((n, raw))
    return out, bad


# ---------- sổ có dòng hỏng: ghi nhận ở đây, luồng tự báo web (presence.Reporter) là nơi DUY NHẤT phát lời ----------
REPORTED = "wallet-ledger.reported.json"     # {"lines": {băm nội dung dòng: số dòng như vậy}} — các dòng hỏng ĐÃ BÁO, để mở lại app không báo lại


def damage() -> dict | None:
    """Các dòng hỏng đang có trong sổ: {n, lines: [số thứ tự], text: câu cho người vận hành, marks: {băm: số lần}}; sổ lành → None. Bị giữ → WalletError
    (= chưa biết, KHÔNG phải «lành»). Chỉ đọc."""
    with _lock:
        bad = _scan()[1]
    if not bad:
        return None
    at = [n for n, _ in bad]
    text = ("Sổ ví (app/data/wallet-ledger.jsonl) có %d dòng không đọc được (dòng %s%s). Tool bỏ qua các dòng đó, máy vẫn nhận đơn, nhưng số dư có thể lệch đúng "
            "bằng các dòng đó. Cách sửa: xem số dư thật trên máy rồi đặt lại số dư của máy ở trang tool của web nạp (tool ghi dòng «Chỉnh số dư»). Chỉ chọn "
            "MỘT cách: đã đặt lại số dư rồi thì ĐỪNG sửa tay dòng hỏng nữa — số dư sẽ lệch thêm đúng khoản đó."
            % (len(at), ", ".join(str(n) for n in at[:5]), " và %d dòng nữa" % (len(at) - 5) if len(at) > 5 else ""))
    return {"n": len(at), "lines": at, "text": text, "marks": dict(collections.Counter(hashlib.sha256(raw).hexdigest() for _, raw in bad))}


def reported() -> dict:
    """{băm: số lần} các dòng hỏng đã báo. Chưa có / không đọc được / hỏng → {} (cùng lắm báo lại một lần — tệp này không phải tiền)."""
    try:
        d = store.read_json(_p(REPORTED))
        return {k: v for k, v in d["lines"].items() if isinstance(v, int)}
    except (FileNotFoundError, store.DataError, KeyError, TypeError, AttributeError):
        return {}


def set_reported(marks: dict):
    store.write_json(_p(REPORTED), {"lines": marks})


def _mend_tail(path: str):
    """Trước khi ghi nối: tệp không kết thúc bằng xuống dòng thì dòng mới sẽ DÍNH vào dòng cuối và mất cả hai. Dòng cuối trọn vẹn, hoặc cả một khối hỏng
    (không phải một dòng ghi dở — _torn) → chỉ thêm xuống dòng; ghi dở → CẤT nguyên các byte đó sang wallet-ledger.jsonl.torn-<giờ> (nằm trên đĩa rồi mới
    cắt) và cắt sổ tới đúng sau dấu xuống dòng cuối. Không đụng byte nào khác. Lỗi → ném ra, bên gọi KHÔNG ghi gì."""
    try:
        f = store._retry(lambda: open(path, "r+b"), path, "ghi")
    except FileNotFoundError:
        return
    with f:
        data = f.read()
        if not data or data.endswith(b"\n"):
            return
        cut = data.rfind(b"\n") + 1
        tail = data[cut:]
        body = tail[len(BOM):] if cut == 0 and tail.startswith(BOM) else tail
        if not body.strip() or _line(body) is not None or not _torn(body):
            f.seek(0, os.SEEK_END)
            f.write(b"\n")
        else:
            stamp, k = time.strftime("%Y%m%d-%H%M%S"), 0
            while True:
                dst = "%s.torn-%s%s" % (path, stamp, "-%d" % k if k else "")
                try:
                    t = open(dst, "xb")
                    break
                except FileExistsError:
                    k += 1
                except OSError as e:
                    raise store._no_write(dst, e) from e         # (lời lỗi chỉ nêu tên tệp)
            with t:
                t.write(tail)
                t.flush()
                os.fsync(t.fileno())
            f.seek(cut)
            f.truncate()
        f.flush()
        os.fsync(f.fileno())


def _append(entry: dict):
    """Ghi nối một dòng vào sổ — đường DUY NHẤT ghi nối, dưới khoá ví. Không thử lại sau khi đã ghi (tránh ghi đôi). Ném lỗi = dòng đó KHÔNG có trong sổ
    (ghi hỏng giữa chừng thì cắt sổ về như trước): bên gọi / người vận hành làm lại không thành ghi đôi."""
    path = _p('wallet-ledger.jsonl')
    line = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
    with _flock():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _mend_tail(path)
        with store._retry(lambda: open(path, "ab", buffering=0), path, "ghi") as f:      # (chỉ thử lại lúc MỞ; không bộ đệm: đóng tệp không ghi thêm gì)
            size = f.seek(0, os.SEEK_END)
            try:
                if f.write(line) != len(line):
                    raise OSError("ghi thiếu dòng sổ ví (đĩa đầy?)")
                os.fsync(f.fileno())
            except Exception as e:
                try:
                    f.truncate(size)
                    os.fsync(f.fileno())
                except OSError:
                    raise WalletError("Ghi sổ ví hỏng giữa chừng — KHÔNG chắc dòng vừa ghi đã vào sổ hay chưa: xem sổ của máy trước khi làm lại (làm lại có thể "
                                      "thành ghi hai lần).") from e
                raise
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _totals(entries, machine: str, cur: str) -> tuple:
    bal = held = 0
    for e in entries:
        if e.get("machine") == machine and e.get("currency") == cur:
            bal += int(e.get("d_balance") or 0)
            held += int(e.get("d_held") or 0)
    return bal, held


# ---------- đọc ----------
def get(machine: str) -> dict | None:
    """Ví của máy (không kèm mật khẩu — chỉ `has_password`), kèm số dư / tạm giữ / còn dùng được; chưa khai → None."""
    with _lock:
        w = _load()["wallets"].get(machine)
        if not w:
            return None
        bal, held = _totals(_ledger(), machine, w["currency"])
    return _view(machine, w, bal, held)


def _view(machine, w, bal, held) -> dict:
    return {"machine": machine, "apple_account": w.get("apple_account") or "", "currency": w["currency"], "active": bool(w.get("active", True)),
            "note": w.get("note") or "", "has_password": bool(w.get("pw")), "balance": bal, "held": held, "available": bal - held,
            "currency_label": label(w["currency"]), "balance_text": fmt(bal, w["currency"]), "held_text": fmt(held, w["currency"]), "available_text": fmt(bal - held, w["currency"])}


def all_wallets() -> list:
    with _lock:
        d = _load()
        entries = _ledger()
        return [_view(m, w, *_totals(entries, m, w["currency"])) for m, w in sorted(d["wallets"].items())]


def ledger(machine: str, limit: int = 200) -> list:
    """Các dòng sổ của máy, mới nhất trước."""
    with _lock:
        entries = _ledger()
    out = [dict(e, kind_label=KINDS.get(e.get("kind"), e.get("kind")),
                d_balance_text=fmt(e.get("d_balance") or 0, e.get("currency")) if e.get("d_balance") else "",
                d_held_text=fmt(e.get("d_held") or 0, e.get("currency")) if e.get("d_held") else "")
           for e in entries if e.get("machine") == machine]
    return out[::-1][:max(1, int(limit))]


def claim_info(machine: str) -> dict | None:
    """Gửi kèm khi máy xin đơn: {currency, available, applied} — máy chưa có ví đang dùng → None (nhận đơn không kiểm tiền).
    `available` tính ĐỦ mọi dòng sổ; `applied` = id các sự kiện tiền của đơn tool ĐÃ áp vào sổ (gần nhất) → web nạp chỉ cộng thêm các sự kiện
    tool CHƯA áp. Không phụ thuộc lời «đã áp» đã tới web nạp hay chưa (mất phản hồi đồng bộ, lưu tệp hỏng giữa chừng): không khoản nào bị
    tính hai lần hay bỏ sót."""
    with _lock:
        d = _load()
        w = d["wallets"].get(machine)
        if not w or not w.get("active", True):
            return None
        bal = held = 0
        ids = []
        for e in _ledger():
            if e.get("machine") != machine:
                continue
            if isinstance(e.get("event"), int):
                ids.append(e["event"])
            if e.get("currency") == w["currency"]:
                bal += int(e.get("d_balance") or 0)
                held += int(e.get("d_held") or 0)
    return {"currency": w["currency"], "available": bal - held, "applied": ids[-300:]}


def apple(machine: str) -> dict:
    """Tài khoản + mật khẩu Apple ID của máy để GÕ vào bảng mua ({{apple.account}} / {{apple.password}}). Chỉ dùng trong bộ chạy đơn."""
    with _lock:
        w = _load()["wallets"].get(machine) or {}
    out = {}
    if w.get("apple_account"):
        out["account"] = w["apple_account"]
    if w.get("pw"):
        pw = _dec(w["pw"])
        if pw is not None:
            out["password"] = pw
    return out


def report() -> list:
    """Bản sao ví gửi web nạp (sync). KHÔNG có mật khẩu."""
    with _lock:
        web = _load()["web"]
        rows = all_wallets()
    # ví đã bỏ / máy đã đổi tên ở tool (dấu «gone») rồi được khai lại TẠI TOOL: không phải ví theo cấu hình web → báo 0, web chưa giao đơn theo cấu hình đó
    num = lambda m, k: 0 if (web.get(m) or {}).get("gone") else int((web.get(m) or {}).get(k) or 0)
    return [{"device": w["machine"], "apple_account": w["apple_account"], "currency": w["currency"], "balance": w["balance"],
             "held": w["held"], "active": w["active"], "note": w["note"],
             "web_rev": num(w["machine"], "rev"), "web_balance_rev": num(w["machine"], "balance_rev")} for w in rows]


# ---------- ghi ----------
def save(machine: str, apple_account: str, cur: str, note: str = "", active: bool = True, password: str | None = None,
         clear_password: bool = False) -> dict:
    """Khai / sửa ví của máy. `password` None hoặc rỗng = giữ mật khẩu cũ; clear_password=True = xoá mật khẩu.
    Đổi loại tiền khi ví còn tiền / đang tạm giữ → lỗi (đưa số dư về 0 trước, không thì số dư hai loại tiền lẫn nhau)."""
    machine = str(machine or "").strip()[:80]
    if not machine:
        raise WalletError("Chưa chọn máy.")
    acc = str(apple_account or "").strip()[:160]
    if not acc:
        raise WalletError("Chưa nhập tài khoản Apple đăng nhập trên máy.")
    c = currency(cur)
    if not c:
        raise WalletError("Loại tiền: gõ ký hiệu hoặc tên như máy hiện (vd ¥, kr, CHF) — tối đa 6 ký tự, không số, không khoảng trắng.")
    with _flock():
        why = store.rename_block(machine, patient=True)      # đang chuyển ví giữa hai tên: khai thêm ví ở đây là thành hai ví cho một máy
        if why:
            raise WalletError(why)
        d = _load()
        old = d["wallets"].get(machine)
        if old and old["currency"] != c:
            pend = set(int(x) for x in d["acks"] if isinstance(x, int))
            if any(e.get("machine") == machine and e.get("event") in pend for e in _ledger()):
                raise WalletError("Ví vừa nhận tiền của đơn mà web nạp chưa xác nhận — chờ vài giây (đồng bộ xong) rồi mới đổi loại tiền.")
            bal, held = _totals(_ledger(), machine, old["currency"])
            if bal or held:
                raise WalletError("Ví còn %s (tạm giữ %s) theo %s — chỉnh số dư về 0 trước rồi mới đổi loại tiền."
                                  % (fmt(bal, old["currency"]), fmt(held, old["currency"]), old["currency"]))
        w = dict(old or {})
        w.update(apple_account=acc, currency=c, note=str(note or "").strip()[:200], active=bool(active))
        if clear_password:
            w.pop("pw", None)
        elif password:
            w["pw"] = _enc(str(password))
        view = _view(machine, w, *_totals(_ledger(), machine, c))      # tính TRƯỚC khi lưu: lưu xong không đọc lại tệp nào nữa (đọc hỏng = báo lỗi việc đã làm)
        d["wallets"][machine] = w
        # ví khai trên web nạp: tài khoản / loại tiền / bật-tắt do WEB quyết — nhịp đồng bộ tới áp lại theo web (mật khẩu vừa nhập ở đây giữ
        # nguyên nếu vẫn là tài khoản đó). Không thì tool chạy một đằng, web ghi «đơn dùng tài khoản» một nẻo, máy đứng chờ đơn mãi.
        if isinstance(d["web"].get(machine), dict) and not d["web"][machine].get("gone"):
            d["web"][machine].pop("rev", None)
        _save(d)
    return view


# (web nạp đặt số dư được cho máy thường, nhưng KHÔNG cho hai tên đang đổi dở — apply_config hoãn — nên lời dặn chỉ tới nút «Chỉnh» của app)
ZERO_FIRST = ("Đưa số dư của ví sẽ bỏ về 0 TRƯỚC khi bỏ (nút «Chỉnh» ở trang «Ví & Apple» của app; đang tạm giữ thì chờ admin chốt đơn đó ở web nạp) — không thì số tiền đó "
              "cộng vào ví còn lại khi việc đổi tên làm nốt.")


def remove(machine: str) -> bool:
    """Bỏ ví của máy (sổ giữ nguyên để tra). Ví còn tiền tạm giữ → lỗi (đơn đang chờ đối soát còn tính vào ví này). Máy đang đổi tên dở mà sổ còn tiền dưới tên
    này → lỗi (ZERO_FIRST)."""
    with _flock():
        d = _load()
        w = d["wallets"].get(machine)
        if not w:
            return False
        try:
            p = store.rename_pending(patient=True) or {}
        except store.DataError as e:
            raise WalletError(str(e)) from e
        if machine in (p.get("old"), p.get("new")) and _money_left(machine):
            # tiền còn trong sổ dưới tên này sẽ được viết sang tên mới cùng ví kia khi việc đổi tên làm nốt → số dư hai ví cộng vào nhau
            raise WalletError("Ví của «%s» còn %s mà máy này đang đổi tên dở. %s" % (machine, _money_left(machine), ZERO_FIRST))
        _, held = _totals(_ledger(), machine, w["currency"])
        if held:
            raise WalletError("Ví đang tạm giữ %s cho đơn chờ đối soát — chờ admin chốt đơn đó rồi mới bỏ ví." % fmt(held, w["currency"]))
        del d["wallets"][machine]
        # ví này có khai trên web nạp: đánh dấu «đã bỏ ở tool» — cấu hình cũ trên web không dựng lại ví (apply_config) cho tới khi admin lưu lại
        # ở web; web thấy máy «chờ tool nhận» và chưa giao đơn cho nó
        if isinstance(d["web"].get(machine), dict):
            d["web"][machine]["gone"] = True
        _save(d)
    return True


def _moved(data: bytes, old: str, new: str) -> bytes:
    """Nội dung sổ với các dòng ĐỌC ĐƯỢC của máy `old` viết lại sang tên `new`. Mọi dòng khác — cả dòng hỏng, UTF-8 sai — nguyên byte, nguyên thứ tự; dấu BOM
    đầu tệp và kiểu xuống dòng của từng dòng cũng giữ."""
    head = BOM if data.startswith(BOM) else b""
    lines = data[len(head):].split(b"\n")
    for i, raw in enumerate(lines):
        e = _line(raw)
        if e is not None and e.get("machine") == old:
            lines[i] = json.dumps(dict(e, machine=new), ensure_ascii=False).encode("utf-8") + (b"\r" if raw.endswith(b"\r") else b"")
    return head + b"\n".join(lines)


def rename(old: str, new: str) -> bool:
    """Máy đổi tên (board đổi tên): ví + các dòng sổ đi theo máy sang tên mới (không thì máy mất kiểm tiền, tiền của đơn rơi vào ví mồ côi).
    True = vừa chuyển (hoặc vừa làm nốt lần chuyển dở); False = không có gì để chuyển (tên cũ chưa từng có ví, hoặc đã chuyển xong). Cả hai tên đều có ví
    → WalletError. Thay SỔ trước, tệp ví sau. Chết / hỏng ở bất cứ đâu thì gọi lại là làm nốt:
      - sổ đã sang tên mới, ví còn tên cũ: viết lại sổ không đổi gì thêm (trừ tiền của đơn vừa tới dưới tên cũ), rồi chuyển ví;
      - ví đã ở tên mới, sổ còn dòng tên cũ: CHỈ làm nốt khi dấu store.rename_pending() đúng là cặp tên này (nơi ghi dấu đã kiểm tên mới không có ví /
        tiền cũ). Không có dấu thì các dòng đó có thể là của một ví cũ ĐÃ BỎ, không liên quan → không gộp, WalletError nói rõ — không bao giờ báo «xong»."""
    old, new = str(old or "").strip(), str(new or "").strip()[:80]
    if not old or not new or old == new:
        return False
    path = _p('wallet-ledger.jsonl')
    with _flock():
        d = _load()
        if old in d["wallets"] and new in d["wallets"]:
            raise WalletError("Cả «%s» lẫn «%s» đều có ví — không gộp, không ghi đè; giữ lại MỘT ví, bỏ ví kia rồi làm lại. %s" % (old, new, ZERO_FIRST))
        if old not in d["wallets"]:
            if new not in d["wallets"] or not any(e.get("machine") == old for e in _ledger()):
                return False
            try:
                p = store.rename_pending(patient=True) or {}
            except store.DataError as e:
                raise WalletError(str(e)) from e
            if (p.get("old"), p.get("new")) != (old, new):
                raise WalletError("Ví đang ở tên «%s» nhưng sổ còn dòng của tên «%s», mà không có dấu đang đổi tên giữa hai tên này: có thể là tiền của một ví cũ đã bỏ "
                                  "→ không tự gộp. Xem sổ của «%s»; số dư của «%s» sai thì đặt lại ở trang tool của web nạp." % (new, old, old, new))
        _scan()                                                # không đọc được sổ → từ chối TRƯỚC khi đụng tệp nào
        _mend_tail(path)                                       # dòng cuối ghi dở (nếu có) được cất riêng, không mất theo lần ghi lại này
        try:
            before = _read(path)                               # nguyên byte, để trả lại khi tệp ví không lưu được
        except FileNotFoundError:
            before = b""
        except store.DataBusy as e:
            raise WalletError(str(e)) from e
        after = _moved(before, old, new)
        if after != before:
            _put_file(path, after)
        if old in d["wallets"]:
            d["wallets"][new] = d["wallets"].pop(old)
            if isinstance(d["web"].get(old), dict):
                d["web"][old]["gone"] = True  # cấu hình trên web nạp gắn với TÊN CŨ: không dựng lại ví ma ở tên cũ; tên mới khai lại ở web
            try:
                _save(d)
            except Exception:
                if after != before:
                    _put_file(path, before)                    # tệp ví không lưu được → trả sổ về như cũ (không trả được nữa: gọi lại là làm nốt)
                raise
    return True


def rename_problem(new: str) -> str | None:
    """Vì sao chưa đổi được một máy sang tên `new` (None = được): tên đó đã có ví, hoặc sổ còn tiền của một ví đã bỏ mang tên đó (đổi tên là số
    tiền ấy cộng vào ví của máy). Không đọc được ví / sổ → WalletError."""
    if any(w["machine"] == new for w in all_wallets()):
        return "tên «%s» đã có ví — bỏ ví đó (trang Ví) nếu không còn dùng, hoặc chọn tên khác" % new
    left = _money_left(new)
    if left:
        return ("sổ ví còn %s của ví cũ mang tên «%s» (đã bỏ) — số đó sẽ cộng nhầm vào ví của máy; chọn tên khác, hoặc khai lại ví tên đó, chỉnh số dư về 0 "
                "rồi bỏ" % (left, new))
    return None


def _money_left(machine: str) -> str:
    """Tiền còn trong sổ dưới tên `machine`, MỌI loại tiền (kể cả của ví đã bỏ); "" = về 0 hết. Không đọc được sổ → WalletError."""
    sums = {}
    for e in _ledger():
        if e.get("machine") == machine:
            b, h = sums.get(e.get("currency"), (0, 0))
            sums[e.get("currency")] = b + int(e.get("d_balance") or 0), h + int(e.get("d_held") or 0)
    return ", ".join("%s (tạm giữ %s)" % (fmt(b, c), fmt(h, c)) for c, (b, h) in sums.items() if b or h)


def traces(machine: str) -> list:
    """Những gì của ví đang nằm dưới tên `machine` (cụm chữ để nêu trong lời báo); [] = không có gì. Không đọc được → WalletError. Ví khai trên web nạp mà đã
    bỏ ở tool (dấu «gone») vẫn tính: web còn khai tên này, admin lưu lại là ví dựng lại ở tên này."""
    with _lock:
        d = _load()
        left = _money_left(machine)
    return ((["có ví"] if machine in d["wallets"] else []) + (["được khai ví trên web nạp"] if machine in d["web"] else [])
            + (["còn %s trong sổ ví" % left] if left else []))


def _changed(w: dict, amount: int) -> dict:
    """Ví `w` (get) sau khi vừa ghi `amount` vào sổ — tính từ số đã đọc trong cùng khoá, KHÔNG đọc lại tệp: tiền đã vào sổ rồi mà báo lỗi «thử lại» thì
    người vận hành làm lại là cộng đôi."""
    c = w["currency"]
    bal, free = w["balance"] + amount, w["available"] + amount
    return dict(w, balance=bal, available=free, balance_text=fmt(bal, c), available_text=fmt(free, c))


def topup(machine: str, raw_amount, note: str = "", actor: str = "tool") -> dict:
    with _flock():
        w = get(machine)
        if not w:
            raise WalletError("Máy này chưa có ví.")
        amount = parse_money(raw_amount, w["currency"])
        if amount is None or amount <= 0:
            raise WalletError("Số tiền nạp không hợp lệ" + (" (%s không có phần lẻ)." % w["currency"] if w["currency"] in ZERO_DECIMAL else "."))
        _append({"t": time.time(), "machine": machine, "kind": "topup", "currency": w["currency"], "d_balance": amount, "d_held": 0,
                 "note": str(note or "").strip()[:300] or "Nạp thêm tiền", "actor": actor})
    return _changed(w, amount)


def adjust(machine: str, raw_amount, note: str, actor: str = "tool") -> dict:
    with _flock():
        w = get(machine)
        if not w:
            raise WalletError("Máy này chưa có ví.")
        amount = parse_money(raw_amount, w["currency"], signed=True)
        if amount is None or amount == 0:
            raise WalletError("Số tiền chỉnh phải khác 0 (âm = bớt, dương = thêm).")
        note = str(note or "").strip()[:300]
        if not note:
            raise WalletError("Chỉnh số dư bắt buộc ghi lý do.")
        _append({"t": time.time(), "machine": machine, "kind": "adjust", "currency": w["currency"], "d_balance": amount, "d_held": 0,
                 "note": note, "actor": actor})
    return _changed(w, amount)


# ---------- sự kiện tiền của đơn (từ gateway) ----------
def apply_events(events) -> int:
    """Áp các sự kiện web nạp gửi (mỗi id MỘT lần — gửi lại / trùng thì bỏ qua). Mọi id hợp lệ đều được đưa vào hàng «chờ báo đã nhận».
    Trả số sự kiện vừa áp mới."""
    if not isinstance(events, list):
        return 0
    n = 0
    with _flock():
        d = _load()
        # SỔ là bằng chứng «đã áp»: id nào đã có dòng trong sổ thì không áp lại — kể cả khi lần lưu danh sách `applied` trước đó hỏng
        # (tiến trình chết / tệp bị khoá giữa lúc ghi sổ và lúc lưu) — không bao giờ trừ / hoàn hai lần
        applied = set(int(x) for x in d["applied"] if isinstance(x, int)) | {int(e["event"]) for e in _ledger() if isinstance(e.get("event"), int)}
        acks = [int(x) for x in d["acks"] if isinstance(x, int)]
        for e in events:
            if not isinstance(e, dict) or not isinstance(e.get("id"), int):
                continue
            eid = e["id"]
            if eid not in acks:
                acks.append(eid)
            if eid in applied:
                continue
            kind, cur = e.get("kind"), currency(e.get("currency"))
            machine = str(e.get("device") or "").strip()[:80]
            db, dh = e.get("d_balance"), e.get("d_held")
            if kind not in EVENT_KINDS or not cur or not machine or not isinstance(db, int) or not isinstance(dh, int):
                continue        # sự kiện lạ: không áp (vẫn báo đã nhận để gateway không gửi mãi) — không đoán
            _append({"t": time.time(), "machine": machine, "kind": kind, "currency": cur, "d_balance": db, "d_held": dh,
                     "note": str(e.get("note") or "")[:300], "job": str(e.get("job") or "")[:24] or None,
                     "package": e.get("package_code"), "qty": e.get("qty") if isinstance(e.get("qty"), int) else None,
                     "event": eid, "actor": "gateway"})
            applied.add(eid)
            d["applied"].append(eid)
            n += 1
        d["applied"] = d["applied"][-APPLIED_KEEP:]
        d["acks"] = acks[-2000:]
        _save(d)
    return n


# ---------- ví khai trên web nạp ----------
def apply_config(configs, defer_balance: bool = False) -> dict:
    """Áp các ví admin khai trên web nạp (`wallet_config` của /sync):
    [{device, apple_account, currency, active, note, rev, balance, balance_rev, balance_after_event}] — danh sách ĐẦY ĐỦ mỗi lần.
      - `rev` khác số đã áp → ghi tài khoản / loại tiền / bật-tắt / ghi chú. Mật khẩu Apple ID giữ nguyên, TRỪ KHI đổi tài khoản (mật khẩu cũ
        là của tài khoản khác — gõ vào bảng mua sẽ sai) → xoá, nhập lại ở tool. Đổi loại tiền KÈM số dư mới: số dư + tạm giữ loại tiền cũ
        đưa về 0 (web nạp chỉ cho nhập số dư khi máy không có đơn chờ đối soát). Không kèm số dư mới mà sổ còn tạm giữ, hoặc vừa nhận tiền của
        đơn mà web chưa xác nhận → CHƯA áp (báo cách gỡ / thử lại nhịp sau).
      - `balance_rev` lớn hơn số đã áp → ĐẶT số dư VÀ tạm giữ (tạm giữ = phần của đơn sau mốc; lúc nhập web nạp không cho máy có đơn chờ
        đối soát ⇒ tạm giữ tại mốc = 0 — sổ lệch tạm giữ được sửa luôn), đúng một lần cho mỗi số. Con số admin nhập là số dư TẠI mốc `balance_after_event` (id sự
        kiện tiền lớn nhất lúc nhập): tiền của đơn có id lớn hơn mốc (đơn xong SAU lúc nhập) vẫn được trừ tiếp — dù nó tới trước hay sau lần
        đặt này. Bằng chứng «đã đặt» là DÒNG SỔ (ghi kèm số balance_rev), không phải wallets.json: lưu tệp hỏng sau khi ghi sổ thì nhịp sau
        không đặt lại lần nữa (đặt lại sẽ xoá mất tiền của các đơn tới trong lúc đó).
        defer_balance=True (web còn sự kiện chưa gửi hết) → chưa đặt, để nhịp sau.
      - Ví đã BỎ ở tool / máy đã đổi tên: cấu hình cũ của tên đó không dựng lại ví (kẻo ví ma với số dư cũ) cho tới khi admin lưu lại trên web.
      - Máy không còn trong danh sách (admin bỏ khai trên web): ví ở tool giữ nguyên, thôi coi là ví khai trên web.
    Trả {"applied": số ví vừa đổi, "errors": [câu]} — không ném lỗi vì một ví hỏng (các ví khác vẫn được áp)."""
    out = {"applied": 0, "errors": []}
    if not isinstance(configs, list):
        return out
    is_int = lambda v: isinstance(v, int) and not isinstance(v, bool)

    def new_balance(c, st):
        """Cấu hình này mang một lần NHẬP SỐ DƯ mới chưa áp (cùng điều kiện cho bước đổi loại tiền và bước đặt số dư)."""
        b, t = c.get("balance_rev"), c.get("balance")
        return is_int(b) and b > int(st.get("balance_rev") or 0) and is_int(t) and 0 <= t <= MAX
    with _flock():
        try:
            p = store.rename_pending(patient=True) or {}
        except store.DataError as e:
            out["errors"].append("chưa biết máy nào đang đổi tên dở (%s)" % e)
            return out
        renaming = (p.get("old"), p.get("new"))
        d = _load()
        # sổ: đọc MỘT lần trước mọi lần ghi (đọc hỏng giữa chừng thì không có gì ghi dở); dòng nào ghi thêm ở đây thì nối luôn vào danh sách này
        entries = _ledger()

        def put(e):
            _append(e)
            entries.append(e)
        dirty = False
        seen = set()
        for c in configs[:500]:
            if not isinstance(c, dict):
                continue
            machine = str(c.get("device") or "").strip()[:80]
            if machine:
                seen.add(machine)                               # dòng hỏng vẫn tính là «web còn khai máy này» — không vì thế mà bỏ trạng thái
            if machine in renaming:
                continue                                        # ví đang chuyển giữa hai tên → nhịp sau
            acc = str(c.get("apple_account") or "").strip()[:160]
            cur = currency(c.get("currency"))
            rev, brev = c.get("rev"), c.get("balance_rev")
            if not machine or not acc or not cur or not is_int(rev) or rev <= 0:
                continue                                        # dòng lạ: không đoán
            st = d["web"].get(machine)
            st = dict(st) if isinstance(st, dict) else {}
            old = d["wallets"].get(machine)
            if st.get("gone") and st.get("rev") == rev:
                continue                                        # ví đã bỏ / máy đã đổi tên ở tool, web chưa lưu lại → không dựng lại
            changed = False
            if old is None or st.get("rev") != rev:
                if old and old["currency"] != cur:
                    pend = set(int(x) for x in d["acks"] if isinstance(x, int))
                    if any(e.get("machine") == machine and e.get("event") in pend for e in entries):
                        continue                                # vừa nhận tiền của đơn, web chưa xác nhận → nhịp sau
                    bal, held = _totals(entries, machine, old["currency"])
                    # Lần đổi loại tiền này KÈM số dư mới vừa nhập (web nạp bắt nhập số dư khi đổi loại tiền, và không cho nhập khi máy còn đơn
                    # chờ đối soát) ⇒ tạm giữ thật của loại tiền cũ = 0: số trong sổ (nếu có) là sổ lệch → đưa về 0 cùng số dư. Không kèm số dư mới
                    # (vd người vận hành đổi loại tiền ngay ở tool, web áp lại) thì tạm giữ có thể là THẬT → không đụng, báo cách gỡ.
                    fresh = new_balance(c, st) and not defer_balance
                    if held and not fresh:
                        if new_balance(c, st):
                            continue                            # chỉ đang chờ web gửi hết tiền của đơn — nhịp sau áp (không báo lỗi)
                        out["errors"].append("máy «%s»: sổ ví đang tạm giữ %s — có đơn chờ đối soát thì chốt đơn đó; không có thì nhập lại số dư ví của máy"
                                             " ở trang tool của web nạp (sổ được đặt lại) rồi loại tiền mới mới được áp" % (machine, fmt(held, old["currency"])))
                        continue
                    if bal or held:
                        put({"t": time.time(), "machine": machine, "kind": "adjust", "currency": old["currency"], "d_balance": -bal, "d_held": -held,
                             "note": "Đổi loại tiền (khai trên web nạp): đưa số dư%s %s về 0" % (" + tạm giữ" if held else "", old["currency"]),
                             "actor": "web"})
                w = dict(old or {})
                if old and str(old.get("apple_account") or "").strip().lower() != acc.lower():
                    w.pop("pw", None)
                w.update(apple_account=acc, currency=cur, note=str(c.get("note") or "").strip()[:200], active=bool(c.get("active", True)))
                d["wallets"][machine] = w
                st["rev"] = rev
                st.pop("gone", None)
                changed = True
            target = c.get("balance")
            if new_balance(c, st) and not defer_balance and d["wallets"][machine]["currency"] == cur:
                if not any(e.get("machine") == machine and e.get("web_balance_rev") == brev for e in entries):
                    cut = c.get("balance_after_event")
                    cut = cut if is_int(cut) and cut >= 0 else None
                    # tiền của đơn sinh ra SAU mốc đã nằm trong sổ → cộng vào đích (không thì lần đặt này xoá mất chúng)
                    after = [e for e in entries if cut is not None and e.get("machine") == machine and e.get("currency") == cur
                             and is_int(e.get("event")) and e["event"] > cut]
                    later = sum(int(e.get("d_balance") or 0) for e in after)
                    # TẠM GIỮ cũng đặt lại: lúc admin nhập số dư, web nạp không cho nhập khi máy còn đơn chờ đối soát ⇒ tạm giữ thật tại mốc = 0; chỉ
                    # còn phần tạm giữ của đơn sinh SAU mốc. Sổ có thể đang lệch tạm giữ (sự kiện «tạm giữ» / «nhả» bị bản tool khác nhận mất trước
                    # khi có mã bản tool) — để nguyên thì «còn dùng được» sai (âm → cao hơn thật; dương → ví kẹt, không đổi loại tiền / bỏ ví được).
                    later_held = sum(int(e.get("d_held") or 0) for e in after)
                    bal, held = _totals(entries, machine, cur)
                    put({"t": time.time(), "machine": machine, "kind": "adjust", "currency": cur, "d_balance": target + later - bal,
                         "d_held": later_held - held, "note": "Đặt số dư từ web nạp: %s" % fmt(target, cur), "actor": "web", "web_balance_rev": brev})
                st["balance_rev"] = brev
                changed = True
            if changed:
                d["web"][machine] = st
                dirty = True
                out["applied"] += 1
        for m in [m for m in d["web"] if m not in seen]:        # admin đã bỏ khai trên web
            del d["web"][m]
            dirty = True
        if dirty:
            _save(d)
    return out


def pending_acks() -> list:
    with _lock:
        return [int(x) for x in _load()["acks"] if isinstance(x, int)]


def acked(ids) -> None:
    """Web nạp đã nhận lời «đã áp» cho các id này → bỏ khỏi hàng chờ báo."""
    done = set(int(x) for x in ids or [] if isinstance(x, int))
    if not done:
        return
    with _flock():
        d = _load()
        d["acks"] = [x for x in d["acks"] if x not in done]
        _save(d)
