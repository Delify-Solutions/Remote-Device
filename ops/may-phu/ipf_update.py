# -*- coding: utf-8 -*-
# Chay TREN MAY PHU (app da DONG): cap nhat tai cho ban cai %LOCALAPPDATA%\iPhoneFarm len commit <sha> cua repo (giu nguyen app\data).
#   python ipf_update.py <sha> <ten VERSION moi> [--dry]
# Tai zip ma nguon commit tu GitHub, so NOI DUNG tung tep trong app/ (bo khac biet xuong dong, bo app/data), sao luu tep se thay + app\data +
# VERSION vao <thu muc cai>\backup-<ban cu>-<gio> (kem _tep_moi.txt = tep MOI them, de go khi lui ban), chep de, ghi VERSION.
# Chi dong bo thu muc app/: tep o goc (run.bat, farm.bat, requirements*.txt) khac ban cai thi IN CANH BAO de nguoi lam tay; tep da xoa trong repo
# van con o ban cai (vo hai voi Python vi khong ai import).
import os, sys, io, time, shutil, zipfile, urllib.request

REPO = "Delify-Solutions/Remote-Device"
ROOT_FILES = ("run.bat", "farm.bat", "requirements.txt", "requirements-windows.txt")
d = os.path.join(os.environ["LOCALAPPDATA"], "iPhoneFarm")
d_real = os.path.realpath(d)
sha, ver = sys.argv[1], sys.argv[2]
dry = "--dry" in sys.argv


def norm(b):
    return b.replace(b"\r\n", b"\n")


def inside(path):
    # chong ghi ra ngoai thu muc cai (ten tep la trong zip)
    p = os.path.realpath(path)
    return os.path.normcase(p).startswith(os.path.normcase(d_real) + os.sep)


url = "https://github.com/%s/archive/%s.zip" % (REPO, sha)
data = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=120).read()
z = zipfile.ZipFile(io.BytesIO(data))
root = z.namelist()[0].split("/")[0] + "/"
changed, warn = [], []
for n in z.namelist():
    if n.endswith("/") or not n.startswith(root):
        continue
    rel = n[len(root):]
    if rel in ROOT_FILES:
        dst = os.path.join(d, rel)
        if os.path.exists(dst) and norm(open(dst, "rb").read()) != norm(z.read(n)):
            warn.append(rel)
        continue
    if not rel.startswith("app/") or rel.lower().startswith("app/data/"):
        continue
    dst = os.path.join(d, *rel.split("/"))
    if ".." in rel.split("/") or not inside(dst):
        sys.exit("ten tep la trong zip, dung: %s" % rel)
    new = z.read(n)
    old = open(dst, "rb").read() if os.path.exists(dst) else None
    if old is None or norm(old) != norm(new):
        changed.append((rel, new, old is None))
print("commit %s | tep khac: %d" % (sha[:7], len(changed)))
for rel, _, isnew in changed:
    print("  ", rel, "(moi)" if isnew else "")
for rel in warn:
    print("  CANH BAO: %s o goc khac ban moi - script KHONG cap nhat tep nay, xem va lam tay neu can" % rel)
if dry:
    sys.exit(0)
cur = open(os.path.join(d, "VERSION"), encoding="utf-8").read().strip() if os.path.exists(os.path.join(d, "VERSION")) else "khong-ro"
bk = os.path.join(d, "backup-%s-%s" % (cur.replace("/", "_"), time.strftime("%Y%m%d-%H%M%S")))
os.makedirs(bk)
for rel, _, isnew in changed:
    if not isnew:
        dst = os.path.join(bk, *rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(d, *rel.split("/")), dst)
with open(os.path.join(bk, "_tep_moi.txt"), "w", encoding="utf-8") as f:
    f.write("".join(rel + "\n" for rel, _, isnew in changed if isnew))
shutil.copytree(os.path.join(d, "app", "data"), os.path.join(bk, "app", "data"))
if os.path.exists(os.path.join(d, "VERSION")):
    shutil.copy2(os.path.join(d, "VERSION"), os.path.join(bk, "VERSION"))
bad = 0
for rel, new, _ in changed:
    dst = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, "wb").write(new)
    bad += open(dst, "rb").read() != new
if bad:
    sys.exit("CHEP SAI %d tep - KHONG ghi VERSION; chep nguoc thu muc %s roi thu lai" % (bad, os.path.basename(bk)))
open(os.path.join(d, "VERSION"), "w", encoding="utf-8").write(ver + "\n")
print("sao luu:", os.path.basename(bk), "| chep:", len(changed), "| VERSION:", ver)
