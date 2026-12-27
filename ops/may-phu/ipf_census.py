# Đếm tình trạng tệp dữ liệu của bản cài theo ĐÚNG các điều kiện mà bản mới (đọc chặt) đòi — CHỈ ĐỌC, chỉ in SỐ ĐẾM (không in nội dung, không in
# tên máy / nhãn / khoá). Chỉ chạy khi app ĐÃ ĐÓNG. Tham số: thư mục cài. Dòng cuối: «KET LUAN: DAT» hoặc «KET LUAN: CHAN CAI — …».
# Chạy trước khi LÙI bản cũng bằng script này: dòng cuối có chữ «KHONG DUOC LUI» thì chỉ được cài bản mới, không được chép ngược bản cũ hơn.
import sys, os, json
d = os.path.join(sys.argv[1], "app", "data")
out, stop = [], []
APPLIED = None


def load(name):
    """(giá trị, None) | (None, lý do) | (None, "thieu") khi chưa có tệp."""
    p = os.path.join(d, name)
    try:
        raw = open(p, "rb").read()
    except FileNotFoundError:
        return None, "thieu"
    except Exception as e:
        return None, "KHONG MO DUOC (%s)" % type(e).__name__
    try:
        return json.loads(raw.decode("utf-8-sig")), ("CO BOM" if raw.startswith(b"\xef\xbb\xbf") else None)
    except Exception as e:
        return None, "HONG (%s)" % type(e).__name__


def listfile(name, key):
    v, why = load(name)
    if why == "thieu":
        out.append("%s: chua co tep" % name); return
    if v is None:
        out.append("%s: %s" % (name, why)); stop.append(name); return
    if not isinstance(v, list):
        out.append("%s: SAI DANG (%s)" % (name, type(v).__name__)); stop.append(name); return
    notdict = sum(1 for x in v if not isinstance(x, dict))
    nokey = sum(1 for x in v if isinstance(x, dict) and not x.get(key))
    keys = [x.get(key) for x in v if isinstance(x, dict) and x.get(key)]
    dup = len(keys) - len(set(map(str, keys)))
    out.append("%s: %d muc | khong phai doi tuong: %d | thieu '%s': %d | trung '%s': %d%s"
               % (name, len(v), notdict, key, nokey, key, dup, " | " + why if why else ""))
    if notdict or nokey:
        stop.append(name)


listfile("devices.json", "name")
listfile("groups.json", "id")

v, why = load("settings.json")
if why == "thieu":
    out.append("settings.json: chua co tep")
elif v is None or not isinstance(v, dict):
    out.append("settings.json: %s" % (why or "SAI DANG")); stop.append("settings.json")
else:
    out.append("settings.json: %d khoa | co dia chi web: %s | co khoa web: %s%s"
               % (len(v), bool(str(v.get("gateway_url") or "").strip()), bool(str(v.get("gateway_key") or "").strip()), " | " + why if why else ""))

v, why = load("wallets.json")
if why == "thieu":
    out.append("wallets.json: chua co tep")
elif v is None or not isinstance(v, dict):
    out.append("wallets.json: %s" % (why or "SAI DANG")); stop.append("wallets.json")
else:
    w, ap, ac, web = v.get("wallets", {}), v.get("applied", []), v.get("acks", []), v.get("web")
    APPLIED = ap
    bad_shape = not (isinstance(w, dict) and isinstance(ap, list) and isinstance(ac, list))
    nocur = sum(1 for x in w.values() if not (isinstance(x, dict) and x.get("currency"))) if isinstance(w, dict) else -1
    out.append("wallets.json: vi: %s | vi thieu loai tien / sai dang: %d | applied: %s | acks: %s | web: %s%s"
               % (len(w) if isinstance(w, dict) else "SAI DANG", nocur, len(ap) if isinstance(ap, list) else "SAI DANG",
                  len(ac) if isinstance(ac, list) else "SAI DANG", type(web).__name__, " | " + why if why else ""))
    if bad_shape or nocur:
        stop.append("wallets.json")

def nameless(x):
    """Muc so THIEU MA DON - cung luat voi jobflow.Journal.nameless: may co the con giu don khach ma khong ro don nao."""
    if not isinstance(x, dict) or x.get("job"):
        return False
    o = x.get("outcome") or {}
    return not (x.get("phase") == "finished" and x.get("delivered") is True and not (x.get("web_wait") or x.get("human") or x.get("hold")) and isinstance(o, dict) and o.get("result") != "review")


v, why = load("api_state.json")
BOOK = v if isinstance(v, dict) else {}
NONAME = 0                                           # may co muc thieu ma don
WAIT = HUMAN = 0                                     # may dang giu don cho web chot / chi nguoi go duoc (dem o duoi)
if why == "thieu":
    out.append("api_state.json: chua co tep")
elif v is None or not isinstance(v, dict):
    out.append("api_state.json: %s" % (why or "SAI DANG")); stop.append("api_state.json")
else:
    bad = sum(1 for x in v.values() if not (isinstance(x, dict) and isinstance(x.get("touched", []), list)))
    ph = {}
    owe = 0
    for x in v.values():
        if isinstance(x, dict):
            ph[str(x.get("phase"))] = ph.get(str(x.get("phase")), 0) + 1
            NONAME += nameless(x)
            if nameless(x) or x.get("phase") in ("claimed", "purchasing", "holding") or (x.get("phase") == "finished" and x.get("delivered") is False):
                owe += 1
    out.append("api_state.json: %d may | muc sai dang: %d | theo pha: %s | CON DON DO (claimed/purchasing/holding/chua gui): %d%s"
               % (len(v), bad, ", ".join("%s=%d" % kv for kv in sorted(ph.items())), owe, " | " + why if why else ""))
    wait = human = 0
    for x in v.values():
        r = x.get("web_wait") if isinstance(x, dict) else None
        # (web_wait co tu luc nhan don; chi con nghia khi don cho doi soat, hoac `settled` = web da chot ma may con phai dung)
        held = isinstance(r, dict) and x.get("phase") == "finished" and str(r.get("job")) == str(x.get("job")) and (
            bool(r.get("settled")) or (isinstance(x.get("outcome"), dict) and x["outcome"].get("result") == "review"))
        if held or (isinstance(x, dict) and x.get("phase") in ("holding", "purchasing")):
            human += bool(x.get("human"))
            wait += held and not x.get("human")
    WAIT, HUMAN = wait, human
    if NONAME:
        out.append("  LUU Y: %d may co muc THIEU MA DON (da tinh vao don do) - co the con giu don khach ma khong ro don nao: kiem tra may + don tren web; "
                   "chi ban app co lenh go muc nay moi go duoc bang «Da kiem tra xong»" % NONAME)
    if wait:
        out.append("  LUU Y: %d may con dung cho web chot don DOI SOAT (web_wait) - mo lai app thi may van giu, web chot xong tu nhan don tiep; ban CU hon khong hieu muc nay "
                   "(lui ban thi may do KHONG con bi giu)" % wait)
    if human:
        out.append("  LUU Y: %d may CHI NGUOI go duoc (human: don hong / con hop Apple / loi may / Apple bao da mua ma web chot chua nap...) - ban CU hon khong hieu muc nay: "
                   "kiem tra may va xu ly xong TRUOC khi lui ban" % human)
    if bad:
        stop.append("api_state.json")
    if owe:
        stop.append("con don do trong so don")

p = os.path.join(d, "wallet-ledger.jsonl")
try:
    raw = open(p, "rb").read()
except FileNotFoundError:
    out.append("wallet-ledger.jsonl: chua co tep")
except Exception as e:
    out.append("wallet-ledger.jsonl: KHONG MO DUOC (%s)" % type(e).__name__); stop.append("wallet-ledger.jsonl")
else:
    bom = raw.startswith(b"\xef\xbb\xbf")
    body = raw[3:] if bom else raw
    lines = body.split(b"\n")
    ok = bad_mid = bad_last = blank = 0
    longest = 0
    events = set()
    for n, ln in enumerate(lines, 1):
        longest = max(longest, len(ln))
        if not ln.strip():
            blank += 1; continue
        try:
            e = json.loads(ln.decode("utf-8"))
            good = isinstance(e, dict)
        except Exception:
            good = False
        if good:
            ok += 1
            if e.get("event") is not None:
                events.add(str(e.get("event")))
        elif n < len(lines):
            bad_mid += 1
        else:
            bad_last += 1
    out.append("wallet-ledger.jsonl: %d byte | dong doc duoc: %d | HONG o giua: %d | dong cuoi ghi do: %d | ket thuc bang xuong dong: %s | dong dai nhat: %d byte%s"
               % (len(raw), ok, bad_mid, bad_last, raw.endswith(b"\n") or not raw, longest, " | CO BOM" if bom else ""))
    if bad_mid:
        out.append("  LUU Y: so vi co %d dong hong o giua - ban moi BO QUA + bao mot lan (so du co the lech dung bang cac dong do)" % bad_mid)

    if isinstance(APPLIED, list):
        miss = sum(1 for x in APPLIED if str(x) not in events)
        out.append("applied: %d id | id KHONG co dong so nao mang ma su kien do: %d (khac 0 = so da mat dong tu truoc, ban moi khong tu bu)" % (len(APPLIED), miss))

for small in ("install.json", "control.json"):
    v, why = load(small)
    if why == "thieu":
        out.append("%s: chua co tep" % small)
    elif v is None or not isinstance(v, dict):
        out.append("%s: %s" % (small, why or "SAI DANG")); stop.append(small)
    else:
        out.append("%s: doc duoc, %d khoa%s" % (small, len(v), " | " + why if why else ""))
        if why:
            stop.append(small + " co BOM")

names = sorted(os.listdir(d)) if os.path.isdir(d) else []
tmpf = [n for n in names if n.endswith(".tmp")]
set_aside = [n for n in names if ".torn-" in n or ".corrupt-" in n]
out.append("tep .tmp sot: %d | tep da cat rieng (.torn- / .corrupt-): %d | dau doi ten do (rename_pending.json): %s" % (len(tmpf), len(set_aside), "CO" if "rename_pending.json" in names else "khong"))
if "rename_pending.json" in names:
    stop.append("con dau doi ten do")
books = [n for n in names if n.startswith("api_state.json.corrupt-")]
if books:
    out.append("  LUU Y: con %d so don hong da cat (%s) - doi soat xong thi chuyen ra khoi thu muc" % (len(books), ", ".join(books)))
v, why = load("api_unsure.json")
lost = ""                                            # may chua ro co giu don khach (dem dung nhu Journal.read_unsure + unsure_in, ipf_gate.py dung chinh hai ham do)
if why and why.startswith("KHONG MO DUOC"):
    out.append("api_unsure.json: %s" % why); stop.append("api_unsure.json")
elif why != "thieu":
    shape = isinstance(v, dict) and isinstance(v.get("all"), bool) and isinstance(v.get("clear"), list) and isinstance(v.get("files"), list) \
        and isinstance(v.get("machines"), dict) and all(isinstance(x, dict) for x in v["machines"].values())
    n = sum(1 for k, x in v["machines"].items() if x.get("live") is not True or k not in BOOK) if shape else 0
    lost = "MOI may" if not shape or v["all"] else "%d may" % n if n else ""
    out.append("  LUU Y: con dau «chua ro co giu don khach» (api_unsure.json%s): %s - kiem tra may roi bam «Da kiem tra xong» trong app" % ("" if shape else ", HONG", lost or "0 may"))
# DAT = CAI duoc ban moi. Con mot trong cac dau duoi day thi LUI ve ban cu hon la KHONG duoc: ban cu khong hieu, cac may do het bi chan khi game con o tai khoan khach
keep = (["%s chua ro co giu don khach (api_unsure.json)" % lost] if lost else []) + (["%d may cho web chot don doi soat (web_wait)" % WAIT] if WAIT else []) \
    + (["%d may chi nguoi go duoc (human)" % HUMAN] if HUMAN else []) + (["%d may co muc so thieu ma don" % NONAME] if NONAME else [])
no_back = "KHONG DUOC LUI ve ban cu hon: con " + "; ".join(keep) if keep else ""
out.append("KET LUAN: " + ("CHAN CAI — " + "; ".join(stop) + (" — " + no_back if keep else "") if stop else "DAT" if not keep else "DAT (chi de CAI ban moi) — " + no_back))
print("\n".join(out))
