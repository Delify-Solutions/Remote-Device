# Đọc thử BẢN CHÉP của app\data bằng các hàm đọc của BẢN MỚI (chỉ đọc, chỉ in số đếm / số dư; không in khoá, nhãn máy, tài khoản).
# Tham số: <thư mục app của bản mới> <bản chép data>. Dòng cuối: «CONG DOC: DAT» hoặc «CONG DOC: KHONG DAT — …».
import sys, os, re, json, traceback
sys.path.insert(0, sys.argv[1])
bad = []
def step(name, fn):
    try:
        print("%s: %s" % (name, fn()))
    except Exception as e:
        bad.append(name)
        print("%s: LOI %s: %s" % (name, type(e).__name__, str(e)[:160]))
import store
D = store.DATA_DIR = sys.argv[2]
import wallets as w, jobflow
j = lambda n: store.read_json(os.path.join(D, n))
step("may (doc chat)", lambda: "%d may" % len(store.get_devices_strict()))
step("nhom (doc chat)", lambda: "%d nhom" % len(store.get_groups_strict()))
step("cai dat", lambda: "%d khoa | co dia chi web: %s | co khoa web: %s" % ((lambda s: (len(s), bool(str(s.get("gateway_url") or "").strip()), bool(str(s.get("gateway_key") or "").strip())))(store.get_settings())))
def ma():
    good = bool(re.fullmatch("[0-9a-f]{32}", str(j("install.json").get("id"))))
    if not good: bad.append("ma ban tool sai dang")
    return "dung dang: %s" % good
step("ma ban tool", ma)
def dau():
    has = bool(store.rename_pending())
    if has: bad.append("con dau doi ten do")
    return "CO" if has else "khong"
step("dau doi ten do", dau)
def led():
    good, badl = w._scan()
    raw = open(os.path.join(D, "wallet-ledger.jsonl"), "rb").read() if os.path.exists(os.path.join(D, "wallet-ledger.jsonl")) else b""
    if badl: print("  LUU Y: so vi co %d dong hong o giua - ban moi BO QUA + bao mot lan" % len(badl))
    return "doc duoc %d | hong %d | damage: %s | ket thuc xuong dong: %s | BOM: %s" % (len(good), len(badl), w.damage() is not None, raw.endswith(b"\n") or not raw, raw.startswith(w.BOM))
step("so vi", led)
def vi():
    out = []
    for x in w.all_wallets():
        out.append("%s = %s (giu %s)" % (x["machine"], x["balance_text"], x["held_text"]))
    return "%d vi | %s" % (len(out), "; ".join(out))
step("vi", vi)
def mo():
    good, _ = w._scan()
    names = {e.get("machine") for e in good} - {x["machine"] for x in w.all_wallets()}
    left = [m for m in names if w._money_left(m)]
    ap = set(map(str, j("wallets.json").get("applied", []))) if os.path.exists(os.path.join(D, "wallets.json")) else set()
    ev = {str(e.get("event")) for e in good if e.get("event") is not None}
    return "ten khong co vi ma con tien trong so: %d | id da ap ma thieu dong so: %d" % (len(left), len(ap - ev))
step("doi chieu so vi", mo)
def so():
    jr = jobflow.Journal(D)
    d = jr._read()
    owe = sum(1 for v in d.values() if v.get("phase") in ("claimed", "purchasing", "holding") or (v.get("phase") == "finished" and v.get("delivered") is False))
    if owe: bad.append("con don do trong so don")
    return "%d may trong so | con don do: %d" % (len(d), owe)
step("so don", so)
def chua_ro():
    # (chi la LUU Y, khong chan) may bi chan vi so don hong da cat; ban truoc khi co dau nay thi khong co ham doc
    jr = jobflow.Journal(D)
    if not hasattr(jr, "read_unsure"): return "ban nay khong co dau"
    m = jr.read_unsure()
    if m is None: return "khong"
    d = jr._read()
    return "LUU Y: con dau - %s; kiem tra may roi bam «Da kiem tra xong»" % ("MOI may" if m["all"] else "%d may" % sum(1 for n in m["machines"] if jr.unsure_in(m, d, n)))
step("may chua ro co giu don khach", chua_ro)
books = [f for f in os.listdir(D) if f.startswith("api_state.json.corrupt-")]
if books: print("  LUU Y: con %d so don hong da cat (%s) - doi soat xong thi chuyen ra khoi thu muc" % (len(books), ", ".join(books)))
left = [f for f in os.listdir(D) if re.search(r"\.tmp$|\.torn-|\.corrupt-", f)]
print("tep .tmp / da cat rieng: %d" % len(left))
print("CONG DOC: " + ("DAT" if not bad else "KHONG DAT — " + "; ".join(bad)))
