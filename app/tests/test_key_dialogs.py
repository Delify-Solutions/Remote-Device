#!/usr/bin/env python3
"""
Test «bấm hộp thoại bằng phím» (cờ máy `key_dialogs`, iPhone bật Full Keyboard Access):   ./.venv/bin/python app/tests/test_key_dialogs.py

  1. keyfocus — nhận khung chọn trên ảnh TỰ DỰNG;
  2. bước `tap_if` — máy giả có khung chọn đi theo `combo ctrl tab` đúng thứ tự đo trên máy thật: phím cách chỉ gửi khi khung nằm trên đúng nút;
     cờ tắt / giai đoạn mua: không một lệnh, một lần chụp, một lần đọc chữ nào khác trước;
  3. chặn tổ hợp ctrl + alt + cmd ở máy bật cờ;
  4. cờ trong devices.json, công cụ `key_dialogs` / `farm keydialogs`, danh sách máy.
Không đụng iPhone thật, không đụng dữ liệu thật.
"""
from __future__ import annotations
import contextlib, json, os, shutil, sys, tempfile, threading, time, types

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
os.environ["IPF_NO_TELEGRAM"] = "1"

import cv2
import numpy as np

import keyfocus, stepexec
from eyes import norm_text

PASS = FAIL = 0


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ✓ " + name)
    else:
        FAIL += 1
        print("  ✗ " + name + ("" if ctx is None else "   → %s" % (ctx,)))


W, H = 750, 1334
OUTER, INNER = keyfocus.LAYERS


def blob(img, x0, y0, x1, y1, r, color):
    """Hình bo góc ĐẶC phủ các điểm x0…x1-1, y0…y1-1."""
    cv2.rectangle(img, (x0 + r, y0), (x1 - 1 - r, y1 - 1), color, -1)
    cv2.rectangle(img, (x0, y0 + r), (x1 - 1, y1 - 1 - r), color, -1)
    for cx in (x0 + r, x1 - 1 - r):
        for cy in (y0 + r, y1 - 1 - r):
            cv2.circle(img, (cx, cy), r, color, -1)


def ring(img, box, layers=(OUTER, INNER), thick=4, r=14):
    """Khung chọn: các lớp màu `layers` nằm sát nhau từ ngoài vào, mỗi lớp `thick` px; ruột giữ nguyên nền cũ."""
    x0, y0, x1, y1 = box
    keep, n = img.copy(), 0
    for c in layers:
        blob(img, x0 + n, y0 + n, x1 - n, y1 - n, r - n // 2, c)
        n += thick
    hole = np.zeros(img.shape[:2], np.uint8)
    blob(hole, x0 + n, y0 + n, x1 - n, y1 - n, max(2, r - n // 2), 255)
    img[hole > 0] = keep[hole > 0]


def blank(color=(90, 90, 90)):
    return np.full((H, W, 3), color, np.uint8)


def near(a, b, tol=3):
    return bool(a) and all(abs(x - y) <= tol for x, y in zip(a, b))


def _raised(fn):
    """Kết quả của `fn`, hoặc chính lỗi nó ném ra."""
    try:
        return fn()
    except Exception as e:
        return e


def ring_tests():
    print("== Nhận khung chọn trên ảnh ==")
    box, bad = (380, 700, 645, 786), []
    for bg in ((0, 0, 0), (255, 255, 255), (128, 128, 128), (30, 60, 200)):
        img = blank(bg)
        ring(img, box)
        cv2.putText(img, "Continue", (440, 752), cv2.FONT_HERSHEY_SIMPLEX, 1, (246, 120, 52), 2)       # chữ xanh nằm trong nút
        r = keyfocus.rings(img)
        if len(r) != 1 or not near(r[0], box):
            bad.append((bg, r))
    ok(not bad, "khung hai lớp màu bo góc trên nền đen / trắng / xám / màu → đúng toạ độ ±3 px, đúng một khung", bad)
    img = blank()
    ring(img, box, layers=(INNER, OUTER))
    ok(near((keyfocus.rings(img) or [None])[0], box), "hai lớp màu đổi thứ tự trong / ngoài vẫn nhận")
    img, group, home = blank(), (0, 60, 750, 1265), (620, 900, 740, 1020)
    ring(img, group)
    ring(img, box)
    r = keyfocus.rings(img)
    ok(len(r) == 2 and any(near(x, box) for x in r) and any(near(x, group) for x in r), "viền nhóm + khung của nút cùng lúc → nhận cả hai", r)
    img2, mid = blank(), (95, 520, 655, 796)
    ring(img2, mid)
    ring(img2, box)
    r2 = keyfocus.rings(img2)
    ok(len(r2) == 2 and all(keyfocus.pick([x], (512, 743), img.shape) for x in r2) and all(near(keyfocus.pick(o, (512, 743), img.shape), box) for o in (r2, r2[::-1])),
       "pick: hai khung hợp lệ cùng chứa chỗ nút → lấy khung NHỎ NHẤT", r2)
    ok(keyfocus.pick(r, (180, 743), img.shape) is None and keyfocus.pick([], (1, 1), img.shape) is None, "pick: chỗ khác chỉ có viền nhóm (> 35% màn hình) → None")
    ring(img, home)
    a = [x for x in keyfocus.rings(img) if keyfocus.on_assistive(x, img.shape)]
    ok(len(a) == 1 and near(a[0], home), "on_assistive: chỉ khung vuông 120 px, không phải khung nút hộp thoại / viền nhóm", a)
    ok(keyfocus.on_assistive((0, 0, 120, 120), (750, 1334, 3)) and not keyfocus.on_assistive((0, 0, 60, 60), (1334, 750, 3))
       and not keyfocus.on_assistive((0, 0, 200, 200), (1334, 750, 3)) and not keyfocus.on_assistive((0, 0, 160, 110), (1334, 750, 3)),
       "on_assistive: tính theo cạnh NGẮN (màn ngang cũng vậy); quá nhỏ / quá to / không vuông → không")
    not_rings = {}
    img = blank()
    for i in range(86):                                      # nút xanh đặc của game, chuyển màu (40,96,197) → (70,156,188) RGB
        f = i / 85.0
        img[700 + i, 380:645] = (int(197 - 9 * f), int(96 + 60 * f), int(40 + 30 * f))
    not_rings["nút xanh ĐẶC của game"] = img
    for name, c in (("hình đặc màu lớp ngoài", OUTER), ("hình đặc màu lớp trong", INNER)):
        img = blank()
        blob(img, *box, 14, c)
        not_rings[name] = img
    for name, c in (("viền MỘT màu lớp ngoài", OUTER), ("viền MỘT màu lớp trong", INNER)):
        img = blank()
        ring(img, box, layers=(c,), thick=6)
        not_rings[name] = img
    img = blank((240, 240, 240))                             # viền một màu, hàng khử răng cưa trên nền sáng ra đúng màu pha trùng lớp trong
    ring(img, box, layers=(OUTER, tuple((a + 240) // 2 for a in OUTER)), thick=1)
    ring(img, box, layers=(OUTER,), thick=6)
    for y in (706, 779):
        img[y, 400:625] = tuple((a + 240) // 2 for a in OUTER)
    not_rings["viền một màu có hàng khử răng cưa"] = img
    for t in (1, 2):
        img = blank()                                        # đường viền mảnh, một màu / mỗi màu 1 px
        ring(img, box, layers=(OUTER,) if t == 2 else (OUTER, INNER), thick=t)
        not_rings["đường viền mảnh %d px" % t] = img
        img = blank()
        for y in (500, 600):
            img[y:y + t, 100:600] = OUTER
        not_rings["hai đường kẻ ngang %d px" % t] = img
    for name, d in (("màu lệch +20 mỗi kênh", 20), ("màu lệch −20 mỗi kênh", -20)):
        img = blank()
        ring(img, box, layers=[tuple(max(0, min(255, v + (d if v + d <= 255 else -20))) for v in c) for c in (OUTER, INNER)])
        not_rings[name] = img
    img = blank((255, 255, 255))
    for y in range(100, 1300, 60):
        cv2.putText(img, "Allow Full Keyboard Access", (20, y), cv2.FONT_HERSHEY_SIMPLEX, 1.4, OUTER, 5)
    not_rings["chữ xanh"] = img
    img = blank()
    ring(img, box, thick=10, r=24)
    not_rings["viền đủ hai lớp mà dày 20 px"] = img
    img = blank()                                            # hai cạnh ngang đủ hai lớp mà không có cạnh đứng nào
    for y in (700, 778):
        img[y:y + 4, 380:645], img[y + 4:y + 8, 380:645] = OUTER, INNER
    not_rings["không có cạnh đứng"] = img
    got = {k: keyfocus.rings(v) for k, v in not_rings.items()}
    ok(not any(got.values()), "KHÔNG nhận: " + ", ".join(got), {k: v for k, v in got.items() if v})
    img = blank()
    ring(img, box, layers=[tuple(v - 10 for v in c) for c in (OUTER, INNER)])
    ok(near((keyfocus.rings(img) or [None])[0], box), "màu lệch trong sai số (10) → vẫn nhận")
    ok(keyfocus.rings(None) == [] and keyfocus.rings(np.zeros((5, 5), np.uint8)) == [], "không có ảnh / ảnh xám → không khung, không lỗi")
    bad = [sh for sh in ((H, W, 1), (H, W, 2), (H, W, 5), (39, W, 3), (H, 39, 3), (0, 0, 3), (H, 0, 3), (2, H, W, 3)) if _raised(lambda: keyfocus.rings(np.zeros(sh, np.uint8))) != []]
    ok(not bad and _raised(lambda: keyfocus.rings("ảnh")) == [], "ảnh sai số kênh / nhỏ hơn một cạnh khung / rỗng → [], không ném lỗi", bad)
    img = blank()
    ring(img, box)
    ok(near((keyfocus.rings(np.dstack([img, np.full((H, W), 7, np.uint8)])) or [None])[0], box), "ảnh 4 kênh → bỏ kênh alpha, nhận như thường")
    img = blank()
    ring(img, group)
    ring(img, box)
    best = 9.0
    for _ in range(8):
        t = time.perf_counter()
        keyfocus.rings(img)
        best = min(best, time.perf_counter() - t)
    ok(best < 0.15, "một ảnh 1334×750: %.0f ms (đích ~50 ms khi máy rảnh)" % (best * 1000))


# ====================== máy giả có Full Keyboard Access ======================
SEEN = ["cancel", "cancel", "cancel", "continue", "assist", "group"]      # thứ tự `ctrl tab` đo trên máy thật (hộp 2 nút)
SPOT = {"cancel": (105, 700, 370, 786), "continue": (380, 700, 645, 786), "assist": (620, 900, 740, 1020), "group": (0, 60, 750, 1265), "box": (95, 520, 655, 796),
        "both": (100, 692, 650, 794), "over": (455, 690, 575, 810), "wide": (380, 700, 700, 786), "ok": (105, 700, 645, 786)}      # ôm cả hai nút / nút AssistiveTouch nằm đè lên «Continue» / nút khác rộng hơn
TITLE = '"konami.net" Wants to Sign In'
WORDS = {TITLE: (375, 580), "Cancel": (237, 743), "Continue": (512, 743)}


class KeyNav:
    """Hộp thoại phớt lờ con trỏ. `order` = khung chọn sau mỗi `ctrl tab` (hết thì quay lại đầu; None = không thấy khung); `eats` = cú bấm con trỏ thứ mấy thì đóng;
    `shut_tab` = tự đóng ngay sau `ctrl tab` thứ mấy; `say` = {lệnh: [câu trả lời lần 1, 2…]} (hết danh sách thì «OK»; phím mà board từ chối thì không chạy;
    trả lời "" thì `late` quyết định phím có chạy không); `dead` = số lần nhấn phím cách đầu bị iOS bỏ qua; `behind` = chữ của trang phía sau;
    `words` = chữ của hộp; `off` = các lần chụp đọc ra như hộp đã đóng dù nó còn đó."""

    press = "continue"                                       # phím cách chỉ «ăn» khi khung ở nút này

    def __init__(self, flag=True, order=SEEN, eats=None, shut_tab=None, say=None, late=False, dead=0, behind=None, dim=(), words=None, off=()):
        self.key_dialogs, self.order, self.eats, self.shut_tab, self.say, self.late, self.dead = flag, order, eats, shut_tab, {k: list(v) for k, v in (say or {}).items()}, late, dead
        self.behind, self.dim, self.e, self.h, self.open, self.at, self.tabs = behind or {"E-mail address": (300, 300)}, dim, self, self, True, -1, 0
        self.sent, self.wrong, self.shots, self.reads, self.clicks, self.taps, self.seen, self.notes = [], [], 0, 0, 0, 0, {}, []
        self.rule_log = self.notes.append
        self.T = 0.0
        self.words, self.off = words or WORDS, off

    def focus(self):
        return self.order[self.at % len(self.order)] if self.order and self.at >= 0 else None

    def spot(self):
        """Khung vẽ ở lần chụp này."""
        return self.focus()

    def shut(self):
        """Phím cách vừa đóng được hộp."""
        self.open = False

    def screenshot(self):
        self.shots += 1
        self.T += 0.3
        if self.shots > 1500:
            raise AssertionError("bước nhìn mãi, không có chốt dừng")
        seen = self.open and self.shots not in self.off
        img = blank((60, 60, 60) if seen else (200, 200, 200))
        spot = SPOT.get(self.spot()) if self.open or self.focus() == "assist" else None
        if spot:
            ring(img, spot)
        words = dict(self.words if seen else self.behind)
        if self.shots in self.dim:
            words.pop("Continue", None)
        self.seen[id(img)] = (img, words)
        while len(self.seen) > 8:                            # chỉ giữ vài ảnh cuối (3 MB mỗi ảnh, máy giả có tham chiếu vòng nên không được dọn ngay)
            self.seen.pop(next(iter(self.seen)))
        return img

    def _words(self, img):
        return self.seen[id(img)][1]

    def read_text(self, img=None, **kw):
        self.reads += 1
        return "\n".join(self._words(img))

    def find_text(self, needle, img=None, **kw):
        want = norm_text(needle).replace(" ", "")
        return next((p for w, p in self._words(img).items() if want in norm_text(w).replace(" ", "")), None)

    def text_lines(self, img=None, **kw):
        return [{"text": w, "x": x, "y": y, "w": 100, "h": 24} for w, (x, y) in self._words(img).items()]

    def tap_at(self, x, y, click=True, verify=None, **kw):
        self.taps += 1
        self.T += 10
        if verify is not None and not verify(self.screenshot()):
            self.miss = stepexec.VANISHED
            return False
        return True

    def wait_connected(self, t=8):
        self.T += t
        return True

    def send(self, cmd, wait=0.5):
        self.sent.append(cmd)
        if len(self.sent) > 400:
            raise AssertionError("bước không có chốt dừng")
        if cmd == "status":
            return "OK ble=connected"
        r = self.say[cmd].pop(0) if self.say.get(cmd) else "OK " + cmd
        if r.startswith("ERR") or (not r and not self.late):
            return r
        if cmd == "click":
            self.clicks += 1
            self.open = self.open and self.clicks != self.eats
        elif cmd == "combo ctrl tab":
            self.at += 1
            self.tabs += 1
            self.open = self.open and self.tabs != self.shut_tab
        elif cmd == "key space":
            if self.open and self.focus() == self.press:
                if self.dead:
                    self.dead -= 1
                else:
                    self.shut()
            else:
                self.wrong.append(self.focus())
        return r

    def keys(self):
        return [c for c in self.sent if c.startswith(("key", "combo"))]


STEP = {"type": "tap_if", "text": "konami.net|Wants to Sign In", "tap": "Continue", "timeout": 5, "repeat": 8}
TAB, SPACE = "combo ctrl tab", "key space"


def run(n, step=STEP, stop=None):
    """Chạy một bước với đồng hồ giả (giờ của máy `n`)."""
    real = (stepexec.time, stepexec._sleep)

    def nap(sec, abort=None):
        if abort and abort():
            raise stepexec.Aborted()
        n.T += max(0.01, sec)
    stepexec.time = types.SimpleNamespace(time=lambda: n.T, sleep=nap, monotonic=lambda: n.T, strftime=time.strftime)
    stepexec._sleep = nap
    try:
        return stepexec.exec_step(n, step, {}, stop)
    finally:
        stepexec.time, stepexec._sleep = real


def step_tests():
    print("== Bước «nếu thấy … thì bấm»: bấm lại bằng phím ==")
    n = KeyNav()
    r = run(n)
    ok(r[0] and n.clicks == 1 and n.keys() == [TAB] * 4 + [SPACE] and not n.wrong and not n.open,
       "cú bấm đầu bằng con trỏ không ăn → 4 lần ctrl tab, phím cách ĐÚNG MỘT LẦN lúc khung ở «Continue», bước đạt", (r, n.sent, n.wrong))
    ok("nhấn phím cách vào nút «Continue» 1 lần (4 lần ctrl tab)" in r[1] and "bấm «Continue» 1 lần" in r[1], "lời báo ghi phím cách + số lần ctrl tab", r[1])
    two = {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 8}, {"text": "Hop thoai khac", "tap": "Dong"}]}
    n = KeyNav()
    r = run(n, two)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and "nhấn phím cách vào nút «Continue» (4 lần ctrl tab)" in r[1], "bước nhiều trường hợp: cũng vậy, lời báo ghi từng việc", (r, n.sent))
    n = KeyNav(eats=1)
    r = run(n)
    ok(r[0] and n.keys() == [] and r[1] == "thấy «%s» → đã bấm «Continue»" % STEP["text"], "con trỏ ăn ngay → không phím nào, lời báo như cũ", (r, n.sent))
    n = KeyNav(dead=1)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE, SPACE] and n.clicks == 1 and "2 lần (4 lần ctrl tab)" in r[1], "phím cách bị bỏ qua → lượt sau nhìn lại, khung còn trên nút thì nhấn tiếp", (r, n.sent))
    print("== Bàn phím iOS treo: khung ở đúng nút mà phím cách không ăn ==")
    back = "đã nhấn phím cách 2 lần không đóng → quay về con trỏ"
    n = KeyNav(dead=99)
    r = run(n)
    ok(not r[0] and n.keys() == [TAB] * 4 + [SPACE] * 2 and n.clicks == 6 and not n.wrong,
       "đúng 2 phím cách rồi thôi, các lượt sau bấm con trỏ; tổng 8 lượt = trần `repeat` 8 như cũ (6 con trỏ + 2 phím)", (r, n.sent))
    after = n.sent[len(n.sent) - n.sent[::-1].index(SPACE):]
    ok(after.count("click") == 5 and set(after) == {"click", "home"}, "…chuỗi sau phím cách thứ 2 chỉ còn con trỏ", n.sent)
    ok(back in r[1] and "vẫn còn thấy" in r[1] and "bấm «Continue» 6 lần, nhấn phím cách vào nút «Continue» 2 lần" in r[1] and len(n.notes) == 1 and back in n.notes[0],
       "…lời báo và nhật ký nói rõ đã quay về con trỏ", (r[1], n.notes))
    for reps in (2, 3, 4):
        n = KeyNav(dead=99)
        r = run(n, dict(STEP, repeat=reps))
        ok(not r[0] and n.clicks + n.keys().count(SPACE) == reps and n.keys().count(SPACE) == min(2, reps - 1) and (back in r[1]) == (reps > 3),
           "…`repeat` %d: tổng số lượt không vượt trần cũ" % reps, (r, n.sent))
    n = KeyNav(dead=99, eats=3)
    r = run(n)
    ok(r[0] and n.keys().count(SPACE) == 2 and n.clicks == 3 and back in r[1], "…con trỏ sau đó ăn → bước đạt, lời báo vẫn ghi rõ", (r, n.sent))
    n = KeyNav(dead=99, eats=3)
    r = run(n, two)
    ok(r[0] and n.keys().count(SPACE) == 2 and n.clicks == 3 and back in r[1], "…bước nhiều trường hợp: cũng vậy", (r, n.sent))
    at = {"type": "tap_if", "text": "konami.net", "at": [512, 743], "timeout": 5, "repeat": 4}
    mute = {TITLE: (375, 580)}
    n = KeyNav(words=mute)
    r = run(n, at)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and "vào nút tại (512, 743)" in r[1], "trường hợp bấm theo TOẠ ĐỘ (nút không đọc được chữ): khung chứa toạ độ đó thì nhấn", (r, n.sent))
    for extra, want in (({"tap": "Continue", "then_key": "enter"}, ["key enter"]), ({"key": "esc"}, ["key esc", "key esc"])):
        n = KeyNav()
        r = run(n, dict({"type": "tap_if", "text": "konami.net", "timeout": 5}, **extra))
        ok(n.keys() == want, "trường hợp khai phím sẵn (%s) → không dùng đường này" % extra, (r, n.sent))

    print("== Khung không phải của nút cần bấm ==")
    blank_tap = {"type": "tap_if", "text": "Continue", "timeout": 5, "repeat": 8}
    joined = {TITLE: (375, 580), "Cancel Continue": (375, 743)}
    for name, wide, st, words in (("cả hộp", "box", STEP, None), ("cả hộp, chữ nhận ra hộp cũng là chữ nút (ô bấm để trống)", "box", blank_tap, None),
                                  ("cả hai nút", "both", STEP, None), ("cả hai nút, ô bấm để trống", "both", blank_tap, None), ("cả hộp, bấm theo toạ độ", "box", at, mute)):
        n = KeyNav(order=[wide, "continue"], words=words)
        r = run(n, st)
        ok(r[0] and n.keys() == [TAB, TAB, SPACE] and not n.wrong, "khung ôm %s → chưa nhấn, chuyển tiếp tới đúng nút" % name, (r, n.sent, n.wrong))
    n = KeyNav(order=["both"], words=joined, eats=2)
    r = run(n)
    ok(r[0] and SPACE not in n.keys(), "…bộ đọc gộp hai nút thành một dòng «Cancel Continue» → cũng không nhấn", (r, n.sent, n.wrong))
    n = KeyNav(words=WORDS, eats=2)
    r = run(n, at)
    ok(r[0] and SPACE not in n.keys(), "bấm theo toạ độ mà trong khung có dòng chữ → không nhấn", (r, n.sent, n.wrong))
    for name, st, words in (("chữ", STEP, None), ("toạ độ", at, mute)):
        n = KeyNav(order=["cancel", "over", "cancel"], words=words, eats=2)
        r = run(n, st)
        ok(r[0] and SPACE not in n.keys() and n.clicks == 2, "nút AssistiveTouch nằm đè lên chỗ bấm, khung đang ở nó (trường hợp %s) → không bao giờ nhấn" % name, (r, n.sent, n.wrong))
    n = KeyNav(order=["cancel", "continue"])
    r = run(n)
    ok(r[0] and n.keys() == [TAB, TAB, SPACE] and not n.wrong, "khung ở «Cancel» → không nhấn phím cách", (n.sent, n.wrong))
    n = KeyNav(order=["cancel", "continue", "cancel", "continue"], dim=(9,))
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and not n.wrong,
       "khung ĐANG ở nút mà ảnh đó đọc hụt chữ nút (hộp còn ở chỗ cũ) → không nhấn, chuyển tiếp tới lần thấy đủ", (n.shots, n.sent, n.wrong))

    print("== Màn đổi giữa lúc đọc chữ và lúc nhấn ==")

    class Swap(KeyNav):                                      # từ lần chụp thứ 2 có khung ở nút: chỗ `patch` khác đi / khung (chỉ lần đó) thành khung của thứ rộng hơn
        patch, wide, c, pressed_at = None, False, 0, None

        def spot(self):
            return "wide" if self.wide and self.focus() == "continue" and self.c == 2 else self.focus()

        def screenshot(self):
            self.c += self.focus() == "continue"
            img = super().screenshot()
            if self.patch and self.c >= 2:
                x0, y0, x1, y1 = self.patch
                img[y0:y1, x0:x1] = 0
            return img

        def send(self, cmd, wait=0.5):
            if cmd == SPACE:
                self.pressed_at = self.c
            return super().send(cmd, wait)
    for name, patch in (("chữ của nút", (490, 720, 530, 740)), ("bên trong khung, xa chữ nút", (395, 715, 440, 770)), ("ngay ngoài khung, gần nút", (470, 788, 550, 802)), ("khung (rộng hơn)", None)):
        n = Swap()
        n.patch, n.wide = patch, patch is None
        r = run(n)
        ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and n.pressed_at == 4, "khác ở: %s → chưa nhấn, đọc lại từ đầu rồi mới nhấn" % name, (r, n.sent, n.pressed_at))

    print("== Sau phím cách đóng được hộp: khung nhảy sang nút AssistiveTouch ==")

    class Jump(KeyNav):
        rest, lag, due = ["assist", "cancel"], 0, None       # khung sau khi hộp đóng / số lần chụp còn thấy hộp

        def shut(self):
            self.due = self.shots + self.lag

        def screenshot(self):
            if self.due is not None and self.open and self.shots >= self.due:
                self.open, self.order, self.at = False, self.rest, 0
            return super().screenshot()
    for name, st in (("một trường hợp", STEP), ("nhiều trường hợp", two)):
        n = Jump()
        r = run(n, st)
        ok(r[0] and n.keys() == [TAB] * 4 + [SPACE, TAB] and n.focus() == "cancel" and not n.notes, "thêm ctrl tab cho khung rời nút đó rồi bước đạt (%s)" % name, (r, n.sent, n.notes))
    n = Jump(behind={"https://konami.net/login": (375, 60)})
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE, TAB], "…chữ nhận ra hộp còn ở thanh địa chỉ: cũng vậy", (r, n.sent))
    n = Jump()
    n.rest = ["assist"]
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] + [TAB] * 3 and "còn đỗ ở nút AssistiveTouch" in r[1] and any("đã đóng — khung chọn còn đỗ" in m for m in n.notes),
       "…khung không chịu rời → tối đa 3 ctrl tab, bước vẫn đạt, lời báo + nhật ký nói rõ", (r, n.sent, n.notes))
    for lag in (1, 2, 3):                                    # hộp đóng chậm: thấy đóng ở lần nhìn đứng yên / nhìn lại trước khi bấm / lần nhìn đầu của lượt phím kế
        n = Jump()
        n.lag = lag
        r = run(n)
        ok(r[0] and n.keys() == [TAB] * 4 + [SPACE, TAB] and n.focus() == "cancel", "…hộp đóng chậm %d lần nhìn: cũng vậy, chỉ làm một lần" % lag, (r, n.sent))
    n = Jump()
    n.rest = ["cancel"]
    r = run(n)
    plain = KeyNav()
    run(plain)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and n.shots == plain.shots, "khung không ở nút AssistiveTouch → không thêm lệnh, không thêm ảnh", (r, n.sent, n.shots, plain.shots))

    class Next(Jump):                                        # hộp thoại KHÁC hiện ngay sau hộp vừa đóng; `goes` = nó tự đóng trong lúc đang đưa khung rời nút AssistiveTouch
        goes = True

        def send(self, cmd, wait=0.5):
            closed = not self.open
            r = super().send(cmd, wait)
            if cmd == "key esc" or (cmd == TAB and closed and self.goes):
                self.behind = {"E-mail address": (300, 300)}
            return r
    esc = {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 8}, {"text": "Hop thoai khac", "key": "esc"}]}
    for goes, want in ((True, []), (False, ["key esc"])):
        n = Next(behind={"Hop thoai khac": (375, 580)})
        n.goes = goes
        r = run(n, esc)
        ok(r[0] and n.keys() == [TAB] * 4 + [SPACE, TAB] + want, "đưa khung rời đi xong phải NHÌN LẠI: hộp kế %s" % ("đã tự đóng → không nhấn phím của nó vào màn khác" if goes else "còn đó → mới xử lý"), (r, n.sent))

    class Back(Jump):                                        # hộp hiện lại ở ảnh thứ hai sau khi khung rời nút AssistiveTouch
        mark = None

        def screenshot(self):
            if self.mark is not None and self.shots + 1 == self.mark:
                self.open, self.due, self.order, self.at, self.rest, self.mark = True, None, SEEN, -1, ["cancel"], None
            return super().screenshot()

        def send(self, cmd, wait=0.5):
            if cmd == TAB and not self.open:
                self.mark = self.shots + 3               # +1 = ảnh xem khung đã rời đi chưa
            return super().send(cmd, wait)
    n = Back()
    r = run(n)
    ok(r[0] and not n.open and n.keys() == [TAB] * 4 + [SPACE, TAB] + [TAB] * 4 + [SPACE], "…ảnh cũ không tính là một lần thấy hộp đã đóng: vẫn đủ hai ảnh mới rồi mới kết luận", (r, n.sent, n.open))

    print("== Đếm phím cách: chỉ các lần LIỀN NHAU mà hộp không đóng ==")

    class Again(KeyNav):                                     # hộp hiện lại sau 2 lần nhìn thấy đã đóng; `lives` = số phím cách bị bỏ qua của từng lần hiện
        def __init__(self, lives, **kw):
            super().__init__(dead=lives[0], **kw)
            self.lives, self.gone = list(lives[1:]), 0

        def screenshot(self):
            if not self.open and self.lives:
                self.gone += 1
                if self.gone > 2:
                    self.open, self.at, self.gone, self.dead = True, -1, 0, self.lives.pop(0)
            return super().screenshot()
    n = Again([0, 0, 0])
    r = run(n, two)
    ok(r[0] and n.keys() == ([TAB] * 4 + [SPACE]) * 3 and n.clicks == 1 and "quay về" not in r[1], "hộp đóng rồi hiện lại 3 lần: lần nào cũng được dùng phím", (r, n.sent))
    n = Again([1, 1, 1])
    r = run(n, two)
    ok(r[0] and n.keys().count(SPACE) == 6 and n.clicks == 1 and "quay về" not in r[1], "…mỗi lần hiện tốn 2 phím cách: vẫn vậy", (r, n.sent))
    n = Again([0, 0, 99])
    r = run(n, two)
    ok(not r[0] and n.keys().count(SPACE) == 4 and n.clicks == 4 and back in r[1], "…lần thứ ba treo thật → dừng ở 2 phím cách rồi con trỏ, tổng vẫn 8 lượt", (r, n.sent))
    n = KeyNav(say={SPACE: [""] * 20})
    r = run(n, {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 8}]})
    ok(not r[0] and n.keys().count(SPACE) == 2 and n.clicks == 6 and back in r[1] and "nhấn phím cách vào nút «Continue» 2 lần" in r[1], "phím cách không rõ đã chạy chưa cũng tính vào trần 2", (r, n.sent))

    class Blink(KeyNav):                                     # sau mỗi phím cách: lần nhìn thứ `nth` thấy hộp đã đóng, lần sau nữa nó hiện lại
        nth = 0

        def send(self, cmd, wait=0.5):
            if cmd == SPACE:
                self.off = (self.shots + self.nth,)
            return super().send(cmd, wait)
    for nth, name in ((1, "lần nhìn chính"), (2, "lần nhìn xem nút đứng yên chưa"), (3, "lần nhìn lại trước khi bấm"), (4, "lần nhìn đầu của lượt phím")):
        n = Blink(dead=3)
        n.nth = nth
        r = run(n)
        ok(r[0] and n.keys().count(SPACE) == 4 and n.clicks == 1, "thấy hộp đã đóng chỉ ở %s rồi nó hiện lại → cũng đếm lại từ 0" % name, (r, n.sent))

    print("== Một lần nhìn của lượt phím thấy hộp đã đóng mà nó còn đó ==")
    n, kept = KeyNav(off=(7,)), []
    n.trace, n._keep_miss = ["một dòng nhật ký"], lambda *a: kept.append(a)
    r = run(n, dict(STEP, repeat=2))
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and n.clicks == 1, "không tính là một lượt bấm: `repeat` 2 vẫn còn lượt cho phím cách", (r, n.sent))
    ok(len(kept) == 1, "…bằng chứng của cú bấm con trỏ không đóng được hộp chỉ lưu một lần", kept)
    n = KeyNav(off=range(7, 5000, 4))
    r = _raised(lambda: run(n))
    ok(isinstance(r, tuple) and not r[0] and "lúc thấy lúc không" in r[1] and n.shots < 40, "…lặp mãi như vậy → chốt dừng «lúc thấy lúc không», không nhìn mãi", (r, n.shots))

    print("== Cờ tắt / giai đoạn mua: không khác trước ==")
    base = None
    for flag in (False, None, "on", 1):                      # (chỉ True mới là bật)
        n = KeyNav(flag=flag)
        if flag is None:
            del n.key_dialogs
        r = run(n)
        got = (r, n.sent, n.shots, n.reads)
        base = base or got
        ok(got == base and n.keys() == [] and n.clicks == 8 and n.sent == ["home"] + ["click", "home"] * 8, "cờ %r → đúng chuỗi lệnh cũ, không phím nào" % (flag,), (r, n.sent))
    ok((base[2], base[3]) == (34, 17), "…và đúng số lần chụp / đọc chữ của bản trước thay đổi (đo trên bản 8bf0712 với cùng máy giả)", base[2:])

    class Parked(KeyNav):                                    # khung chọn đã nằm SẴN ở nút AssistiveTouch (`has` = False: không có khung); hộp tự đóng ở lần chụp thứ `gone`
        def __init__(self, has, gone=None, **kw):
            super().__init__(order=["assist"] if has else None, **kw)
            self.at, self.gone = 0, gone

        def screenshot(self):
            if self.shots + 1 == self.gone:
                self.open = False
            return super().screenshot()
    one = {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 8}, {"text": "Hop thoai khac", "tap": "Dong"}]}

    def same(flag, st, **kw):
        """Chuỗi lệnh / ảnh / kết quả khi có sẵn khung ở nút AssistiveTouch và khi không có khung nào; None nếu giống hệt và không có lệnh phím nào."""
        got = []
        for has in (True, False):
            n = Parked(has, flag=flag, **kw)
            r = run(n, st)
            got.append((r, n.sent, n.shots, n.reads, n.keys(), n.notes))
        return None if got[0] == got[1] and not got[0][4] else (kw, got)
    bad = [b for st in (STEP, one, dict(STEP, repeat=2)) for kw in [{"eats": e} for e in (1, 2, 3, None)] + [{"gone": g} for g in range(1, 16)] for b in [same(False, st, **kw)] if b]
    ok(not bad, "máy TẮT cờ, trên màn có sẵn khung ở nút AssistiveTouch: hộp đóng sau cú con trỏ thứ 1–3 / không đóng / tự đóng ở lần nhìn bất kỳ → không ctrl tab, không phím cách, "
       "giống hệt khi không có khung", bad[:2])
    bad = [b for st in (STEP, one) for kw in [{"eats": 1}] + [{"gone": g} for g in range(1, 8)] for b in [same(True, st, **kw)] if b]
    ok(not bad, "máy BẬT cờ mà bước chưa nhấn phím nào (hộp đóng ngay sau cú con trỏ đầu / trước khi lượt phím gửi gì) → cũng vậy", bad[:2])
    for how in ("buying", "careful"):
        for st in (STEP, dict(STEP, repeat=2), {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 9}]}):
            got = []
            for flag in (True, False):
                n = KeyNav(flag=flag)
                n.buying = how == "buying"
                with stepexec.careful_ocr(n) if how == "careful" else contextlib.nullcontext():
                    r = run(n, st)
                got.append((r, n.sent, n.shots, n.reads))
            ok(got[0] == got[1] and not any(c.startswith(("key", "combo")) for c in got[0][1]), "giai đoạn MUA (%s) bật cờ: y hệt máy không bật cờ, không lệnh phím nào" % how, got)

    print("== Không dùng được bằng phím → con trỏ ==")
    n = KeyNav(order=None, eats=4)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 6 and n.clicks == 4 and "bấm bằng phím không dùng được (6 lần ctrl tab)" in r[1] and len(n.notes) == 1,
       "không bao giờ thấy khung → đúng 6 ctrl tab rồi bấm con trỏ; các lần bấm lại sau không thử phím nữa", (r, n.sent, n.notes))
    ok(n.sent[-6:] == ["click", "home"] * 3, "…chuỗi sau đó chỉ còn con trỏ", n.sent)
    n = KeyNav(order=["cancel", "assist"], eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 7 and n.focus() == "cancel" and not n.wrong and n.clicks == 2,
       "khung không tới nút, đỗ ở nút AssistiveTouch → thêm ctrl tab tới khi rời nút đó, không phím cách, rồi bấm con trỏ", (r, n.sent, n.focus()))
    n = KeyNav(order=["assist"], eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 9 and n.clicks == 2 and "còn đỗ ở nút AssistiveTouch" in r[1], "khung cứ ở nút AssistiveTouch → thêm tối đa 3 ctrl tab rồi thôi, lời báo nói rõ", (r, n.sent))
    n = KeyNav(order=["cancel"], eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 6, "khung đỗ ở nút khác (không phải AssistiveTouch) → không ctrl tab thêm", (r, n.sent))
    n = KeyNav(say={TAB: ["", ""]}, eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] and n.clicks == 2, "ctrl tab không rõ đã chạy chưa → không nhấn phím cách, bấm con trỏ", (r, n.sent))
    n = KeyNav(order=["cancel", "assist", "cancel"], say={TAB: ["OK " + TAB, ""]}, late=True, eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 3 and n.focus() == "cancel" and not n.wrong,
       "…mà thật ra đã chạy, khung nhảy đúng vào nút AssistiveTouch → nhìn lại, ctrl tab tiếp cho rời nút đó", (r, n.sent, n.focus()))
    n = KeyNav(say={TAB: ["ERR not-connected"] * 3}, eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 3 and n.clicks == 2, "Bluetooth từ chối ctrl tab → bấm con trỏ", (r, n.sent))
    n = KeyNav(order=["assist"], say={TAB: ["ERR not-connected"] * 3}, eats=2)
    n.at = 0
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 3 and n.clicks == 2 and "còn đỗ ở nút AssistiveTouch" in r[1], "…lúc khung đang ở nút AssistiveTouch → không gửi thêm ctrl tab nào, lời báo nói khung còn ở đó", (r, n.sent))
    n = KeyNav(order=["assist"], say={TAB: ["OK " + TAB] * 6 + ["ERR not-connected"] * 3}, eats=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 9 and n.tabs == 6 and "(6 lần ctrl tab)" in r[1], "…từ chối giữa lúc đang đưa khung rời nút đó → thôi, không gửi tiếp", (r, n.sent))

    print("== Hộp đóng giữa lượt phím / board im lúc nhấn phím cách ==")
    for k in (1, 2, 4):
        n = KeyNav(shut_tab=k)
        r = run(n)
        ok(r[0] and n.keys() == [TAB] * k and n.clicks == 1 and not n.wrong and "đã %d lần ctrl tab, chưa nhấn phím cách" % k in r[1], "hộp tự đóng sau ctrl tab thứ %d → không nhấn gì thêm, bước xong" % k, (r, n.sent, n.wrong))
    n = KeyNav(order=["cancel", "assist", "assist", "cancel"], shut_tab=2)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 and n.focus() == "cancel" and n.clicks == 1 and not n.wrong and "đỗ" not in r[1] and "đã đóng" not in "".join(n.notes),
       "hộp tự đóng mà khung đang ở nút AssistiveTouch → không phím cách, thêm ctrl tab tới khi khung rời nút đó, bước đạt", (r, n.sent, n.focus(), n.notes))
    n = KeyNav(order=["assist"], shut_tab=1)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 and n.clicks == 1 and "còn đỗ ở nút AssistiveTouch" in r[1] and any("còn đỗ" in m for m in n.notes),
       "…khung không chịu rời → thêm tối đa 3 ctrl tab, bước vẫn đạt, lời báo + nhật ký nói rõ", (r, n.sent, n.notes))

    class Early(KeyNav):                                     # hộp đóng đúng lúc lượt phím nhìn lần đầu; khung vốn đã ở nút AssistiveTouch từ trước
        def screenshot(self):
            if self.shots == 6:
                self.open = False
            return super().screenshot()
    n = Early(order=["assist"])
    n.at = 0
    asked, real_on = [], stepexec.key_dialogs_on
    stepexec.key_dialogs_on = lambda nav: (asked.append(n.shots), real_on(nav))[1]
    try:
        r = run(n)
    finally:
        stepexec.key_dialogs_on = real_on
    ok(asked == [6] and r[0] and n.keys() == [] and n.clicks == 1 and not n.notes,
       "hộp đóng khi lượt phím CHƯA gửi ctrl tab nào → không lệnh phím nào, dù khung đang ở nút AssistiveTouch", (r, n.sent, asked))
    n = KeyNav(shut_tab=2, behind={"https://konami.net/login": (375, 60), "E-mail address": (300, 300)})
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 2 and n.clicks == 1, "hộp đóng, chữ nhận ra hộp còn ở CHỖ KHÁC (thanh địa chỉ), không có nút → coi như đã đóng, không ctrl tab vào trang", (r, n.sent))
    case = {"type": "tap_if", "timeout": 5, "cases": [{"text": "konami.net", "tap": "Continue", "repeat": 8}]}
    n = KeyNav(say={SPACE: [""]})
    r = run(n)
    ok(r[0] and r[2] is True and n.keys() == [TAB] * 4 + [SPACE] * 2 and n.sent[-3:] == ["home", "status", SPACE] and not n.wrong,
       "phím cách không rõ đã chạy chưa, `repeat` khai ở bước → nhìn lại: hộp còn đó, board trả lời → nhấn lần hai (đơn thật 2027-01-01)", (r, n.sent))
    n = KeyNav(say={SPACE: [""]}, late=True)
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and not n.wrong, "…thật ra đã chạy, hộp đã đóng → xong, không nhấn lần hai", (r, n.sent))
    n = KeyNav(say={SPACE: [""]}, late=True)
    r = run(n, case)
    ok(r[0] and n.keys() == [TAB] * 4 + [SPACE] and not n.wrong, "…`repeat` khai ở trường hợp: nhìn lại, hộp đã đóng → xong, không gửi lại", (r, n.sent))
    n = KeyNav(say={SPACE: [""]})
    shots = []
    send = n.send
    n.send = lambda c, wait=0.5: (shots.append((n.shots, n.open, n.focus())) if c == SPACE else None, send(c, wait))[1]
    r = run(n, case)
    ok(r[0] and len(shots) == 2 and shots[1][0] - shots[0][0] >= 3 and all(s[1:] == (True, "continue") for s in shots),
       "…hộp còn: chỉ nhấn lần hai sau khi nhìn lại thấy đủ hộp + nút + khung", (r, shots))
    n = KeyNav(say={SPACE: ["ERR not-connected"] * 5}, eats=2)
    r = run(n)
    ok(r[0] and n.keys().count(SPACE) == 1 and n.clicks == 2, "Bluetooth từ chối phím cách → không gửi lại (màn đã cũ), lượt này bấm con trỏ", (r, n.sent))

    class Slip(KeyNav):                                      # hộp đóng đúng lúc đang đọc chữ của ảnh có khung trên nút
        def read_text(self, img=None, **kw):
            if self.focus() == "continue":
                self.open = False
            return super().read_text(img, **kw)
    n = Slip()
    r = run(n)
    ok(r[0] and n.keys() == [TAB] * 4 and not n.wrong, "hộp đóng trong lúc đọc chữ (ảnh ngay trước khi nhấn không còn khung) → không nhấn", (r, n.sent, n.wrong))
    n = KeyNav()
    try:
        run(n, STEP, lambda: n.tabs >= 2)
        stopped = False
    except stepexec.Aborted:
        stopped = True
    ok(stopped and n.keys() == [TAB] * 2, "bấm Dừng giữa lượt phím → dừng ngay", n.sent)


# ====================== giai đoạn mua: chỉ hộp Apple báo đã mua xong ======================
PAID = {"You're all set.": (375, 560), "Your purchase was successful.": (375, 610), "OK": (375, 743)}
CONFIRM = {"Confirmation": (375, 560), "Cancel": (237, 743), "Buy": (512, 743)}
REQUIRE = {"Require password for additional purchases on this device?": (375, 560), "Always Require": (375, 743), "Require After 15 Minutes": (375, 830)}
GAME_OK = {"Purchase Successful": (375, 540), "OK": (375, 743)}      # hộp của game: nút «OK» ở ĐÚNG chỗ nút của hộp Apple
BUY = {"type": "tap_if", "timeout": 40, "optional": True, "until": "Purchase Successful",
       "cases": [{"text": "Require password for", "tap": "Always Require"}, {"text": "Confirmation", "tap": "Buy"}, {"text": "You're all set", "tap": "OK"}]}
BUY7 = dict(BUY, cases=BUY["cases"][:2] + [dict(BUY["cases"][2], repeat=7, repeat_gap=20)])      # hộp mua xong được bấm lại nhiều lần
OKS = ["group", "group", "ok", "assist"]


class BuyNav(KeyNav):
    """Máy ở giai đoạn mua. `rest` = khung sau khi hộp đóng bằng phím; `swap` = chữ của hộp KHÁC hiện thay chỗ (vẽ khác ở vùng tiêu đề, nút y nguyên) từ lần chụp
    thứ 2 có khung ở nút; `gone` = lúc đó hộp đóng hẳn; `slow` = số lần chụp đầu sau khi hộp đóng mà trang phía sau chưa hiện chữ; `back` = lần chụp thứ mấy sau
    khi hộp đóng thì khung tự quay về nút đầu của `rest`; `hide` = số lần chụp đầu sau khi hộp đóng mà khung chưa hiện."""
    press, rest, swap, gone, c, slow, back, after, hide = "ok", None, None, False, 0, 0, 0, 0, 0

    def focus(self):
        return None if not self.open and self.after <= self.hide else super().focus()

    def __init__(self, words=PAID, order=OKS, behind=GAME_OK, **kw):
        super().__init__(words=words, order=order, behind=behind, **kw)

    def shut(self):
        self.open = False
        if self.rest:
            self.order, self.at = self.rest, 0

    def screenshot(self):
        self.c += self.focus() == self.press
        if self.c >= 2 and self.gone:
            self.open = False
        if self.c >= 2 and self.swap:
            self.words = self.swap
        page = self.behind
        if not self.open:
            self.after += 1
            self.behind = {} if self.after <= self.slow else page
            if self.after == self.back:
                self.at = 0
        img = super().screenshot()
        self.behind = page
        if self.c >= 2 and self.swap:
            img[545:575, 320:430] = 0
        return img


def buy_run(n, st, how):
    n.buying = how == "buying"
    with stepexec.careful_ocr(n) if how == "careful" else contextlib.nullcontext():
        return run(n, st)


def buy_tests():
    for how in ("buying", "careful"):
        print("== Giai đoạn MUA (%s), hộp Apple báo đã mua xong ==" % how)
        go = lambda n, st=BUY: buy_run(n, st, how)

        def same(st, **kw):
            """Máy bật cờ y hệt máy tắt cờ (kết quả, chuỗi lệnh, số ảnh, số lần đọc chữ, nhật ký) và không có lệnh phím nào — với khung nằm sẵn ở `at`."""
            got = []
            for flag in (True, False):
                n = BuyNav(flag=flag, **{k: v for k, v in kw.items() if k != "at"})
                n.at = kw.get("at", -1)
                r = go(n, st)
                got.append((r, n.sent, n.shots, n.reads, n.notes, n.keys()))
            return got[0] == got[1] and not got[0][5], got
        for st in (BUY, BUY7):
            n = BuyNav()
            r = go(n, st)
            ok(r[0] and n.clicks == 1 and n.keys() == [TAB] * 3 + [SPACE] and not n.wrong and not n.open and n.sent.index("click") < n.sent.index(TAB)
               and "nhấn phím cách vào nút «OK» (3 lần ctrl tab)" in r[1], "a) cú con trỏ đầu không ăn → ctrl tab tới «OK», MỘT phím cách, hộp đóng, bước đạt, lời báo ghi rõ", (r, n.sent, n.wrong))
        n = BuyNav(eats=1)
        r = go(n)
        ok(r[0] and n.keys() == [] and n.clicks == 1, "…con trỏ ăn ngay → không lệnh phím nào", (r, n.sent))
        bad = []
        for words, name in ((CONFIRM, "Confirmation"), (REQUIRE, "Require password for")):
            for st in (BUY, dict(BUY, cases=[dict(c, repeat=9) for c in BUY["cases"]])):
                for order, at in ((["continue", "ok"], 0), (["ok", "continue"], 0), (["assist"], 0)):
                    for more in ({}, {"eats": 1}, {"eats": 2}, {"say": {"click": ["OK click", ""]}}, {"say": {"click": [""]}, "late": True}, {"say": {"click": ["ERR not-connected"] * 3}}):
                        good, got = same(st, words=words, order=order, at=at, **more)
                        if not good:
                            bad.append((name, order, more, got))
        ok(not bad, "b) «Confirmation» → «Buy», «Require password for» → «Always Require», khung nằm sẵn / chuyển tới được nút → KHÔNG lệnh phím nào, y hệt máy tắt cờ", bad[:1])
        bad = [got for st, words in (({"type": "tap_if", "timeout": 5, "text": "Purchase Successful", "tap": "OK", "repeat": 9}, GAME_OK),
                                     ({"type": "tap_if", "timeout": 5, "text": "You're all set", "at": [375, 743], "repeat": 9}, PAID),
                                     ({"type": "tap_if", "timeout": 5, "text": "You're all set", "at": [375, 743], "tap": "OK", "repeat": 9}, PAID),
                                     ({"type": "tap_if", "timeout": 5, "text": "You're all set|Confirmation", "tap": "OK", "repeat": 9}, PAID),
                                     ({"type": "tap_if", "timeout": 5, "text": "You're all set", "tap": "OK|Buy", "repeat": 9}, PAID))
               for good, got in [same(st, words=words, behind={"x": (9, 9)})] if not good]
        ok(not bad, "…hộp «mua thành công» của GAME / bấm theo toạ độ / chữ nhận ra hộp lẫn chữ của hộp khác / nút «OK|Buy» → cũng không lệnh phím nào", bad[:1])
        paid = lambda label: {"You're all set.": (375, 560), label: (375, 743)}
        bad = [got for label in ("Buy", "Buy Now", "Purchase", "Confirm", "Confirm Purchase", "Subscribe", "Pay", "PAY", "Double Click to Pay", "Get", "Xác nhận", "Thanh toán", "Tiếp tục mua", "Đăng ký",
                                 "Mua", "Continue", "OK, Buy", "Đồng ý")
               for good, got in [same({"type": "tap_if", "timeout": 5, "text": "You're all set", "tap": label, "repeat": 9}, words=paid(label), behind={"x": (9, 9)})] if not good]
        ok(not bad, "…nút của hộp mua xong mang chữ khác nhóm đóng hộp (Buy, Confirm, Subscribe, Pay, Get, Xác nhận, Đăng ký, Mua…) → không lệnh phím nào, y hệt máy tắt cờ", bad[:1])
        bad = []
        for label in ("OK", "0K", "Close", "Done", "DONE", "Đóng", "Xong"):
            n = BuyNav(words=paid(label), behind={"x": (9, 9)})
            r = go(n, {"type": "tap_if", "timeout": 5, "text": "You're all set", "tap": label, "repeat": 9})
            if not r[0] or n.keys() != [TAB] * 3 + [SPACE]:
                bad.append((label, r, n.sent))
        ok(not bad, "…nút đóng hộp (OK / Close / Done / Đóng / Xong) → được nhấn bằng phím", bad[:1])
        both = dict(PAID, **{"Confirmation": (375, 300), "Buy": (512, 400)})
        good, got = same(dict(BUY, cases=BUY["cases"][::-1]), words=both)
        ok([c for c in got[0][1] if c.startswith(("key", "combo"))] == [], "…hộp mua xong mà trên màn CÒN thấy «Confirmation» + «Buy» → không lệnh phím nào", got)
        for other in ({"key": "return"}, {"at": [512, 400]}, {"key": "return", "tap": "Buy"}, {"at": [512, 400], "tap": "Buy"}):      # (có `tap` mà màn không đọc ra chữ nút)
            n = BuyNav(words=dict(PAID, Confirmation=(375, 300)), eats=2)
            r = go(n, dict(BUY, cases=[BUY["cases"][2], dict({"text": "Confirmation"}, **other)]))
            ok(TAB not in n.keys() and SPACE not in n.keys() and n.clicks >= 2, "…hộp khác khai bằng %s cũng vậy" % " + ".join(other), (r, n.sent))
        n = BuyNav(words={"You're all": (375, 550), "set.": (375, 575), "OK": (375, 743)}, eats=2)
        r = go(n)
        ok(r[0] and SPACE not in n.keys() and n.clicks == 2, "chữ của hộp bị đọc thành hai dòng, không biết hộp nằm từ đâu → không phím cách, quay về con trỏ", (r, n.sent))
        for order, tabs in ((["group"], 6), (["cancel"], 6), (["assist"], 6)):
            n = BuyNav(order=order, eats=2)
            r = go(n)
            ok(r[0] and n.keys() == [TAB] * tabs and n.clicks == 2, "c) khung chỉ tới được %s → không phím cách, quay về con trỏ" % order, (r, n.sent))
        for st in (BUY, BUY7):
            n, m = BuyNav(say={SPACE: [""]}), BuyNav(flag=False, say={"click": ["OK click", ""]})
            r, q = go(n, st), go(m, st)
            ok(not r[0] and n.keys() == [TAB] * 3 + [SPACE] and n.sent[-1] == SPACE and n.clicks == 1 and (r[0], r[2]) == (q[0], q[2]) and r[1].startswith(stepexec.UNSURE) and "phím cách" in r[1]
               and ("không bấm lại" in r[1]) == ("không bấm lại" in q[1]), "d) phím cách không rõ đã chạy chưa → không gửi thêm gì, bước hỏng đúng nhánh của cú bấm không rõ", (r, q, n.sent))
        n = BuyNav(say={SPACE: [""]}, late=True)
        n.rest = ["assist"]
        r = go(n, BUY7)
        ok(r[0] and n.sent[-1] == SPACE and "còn đỗ ở nút AssistiveTouch" in r[1], "…thật ra đã chạy, hộp đóng → bước đạt; khung ở nút AssistiveTouch cũng không gửi thêm ctrl tab, chỉ cảnh báo", (r, n.sent))
        n = BuyNav(say={TAB: [""]}, eats=2)
        r = go(n)
        ok(r[0] and n.keys() == [TAB] and n.clicks == 2, "…ctrl tab không rõ → thôi dùng phím, quay về con trỏ", (r, n.sent))
        n = BuyNav(say={TAB: [""]}, late=True, order=["assist", "group", "ok"], eats=2)
        r = go(n)
        ok(r[0] and n.keys() == [TAB] and n.clicks == 2 and any("còn đỗ ở nút AssistiveTouch" in x for x in n.notes),
           "…ctrl tab không rõ mà thật ra đã chạy, khung tới nút AssistiveTouch → cũng không gửi thêm ctrl tab nào, chỉ cảnh báo", (r, n.sent, n.notes))
        n = BuyNav(say={TAB: [""]}, late=True, order=["assist", "group"], shut_tab=1)
        r = go(n)
        ok(r[0] and n.keys() == [TAB] and not n.open, "…ctrl tab không rõ, hộp vừa tự đóng, màn game đã hiện chữ `until` → vẫn không gửi thêm ctrl tab nào", (r, n.sent))
        for st, most in ((BUY, 2), (BUY7, 7), (dict(BUY, repeat=99), 10)):
            n, m = BuyNav(dead=99), BuyNav(flag=False)
            r, q = go(n, st), go(m, st)
            press = n.keys().count(SPACE)
            ok(not r[0] and not q[0] and press == min(2, most - 1) and n.clicks + press == m.clicks == most and ("quay về con trỏ" in r[1]) == (most > 3) and not any(c in (TAB, SPACE) for c in n.sent[n.sent.index(SPACE) + 3:]),
               "e) hai phím cách không đóng → các lượt sau là con trỏ, tổng đúng bằng trần cũ (%d)" % most, (r, q, n.sent))
        for kw, name in (({"gone": True}, "hộp vừa đóng"), ({"swap": GAME_OK}, "hộp của game thay chỗ, nút «OK» y chỗ cũ"), ({"swap": dict(CONFIRM, OK=(375, 743))}, "hộp «Confirmation» thay chỗ")):
            n = BuyNav()
            for k, v in kw.items():
                setattr(n, k, v)
            r = go(n)
            ok(SPACE not in n.keys() and n.keys() == [TAB] * 3, "f) %s đúng lúc sắp nhấn → không phím cách, không ctrl tab thêm" % name, (r, n.sent))
        n = BuyNav(say={"click": ["ERR not-connected"] * 3})
        r = go(n, BUY7)
        ok(r[0] and n.sent.count("click") == 4 and n.sent.index(TAB) > n.sent.index("click") + 3 and n.clicks == 1, "cú con trỏ đầu bị từ chối (chưa bấm thật) → cú kế vẫn là con trỏ, chưa dùng phím", (r, n.sent))
        n = BuyNav()
        n.rest = ["assist", "group"]
        r = go(n)
        ok(r[0] and n.keys() == [TAB] * 3 + [SPACE, TAB], "phím cách đóng được hộp, khung nhảy sang nút AssistiveTouch → ctrl tab cho khung rời đi", (r, n.sent))
        n = BuyNav(behind=CONFIRM)
        n.rest = ["assist", "group"]
        r = go(n)
        ok(n.keys() == [TAB] * 3 + [SPACE], "…mà ngay sau đó hiện «Confirmation» + «Buy» → không ctrl tab nào", (r, n.sent))
        # W1: khung sang nút AssistiveTouch sau phím cách — chỉ gửi ctrl tab khi nhận ra đúng màn mong đợi (chữ `until`, không chữ của trường hợp nào)
        sheet = {"App Store": (375, 400), "In-App Purchase": (375, 520), "$0.99": (375, 560), "One-time charge": (375, 600), "Purchase": (375, 743)}
        sign = {"Sign In with Apple ID": (375, 560), "Password": (375, 640), "Sign In": (512, 743)}
        miss = {k: v for k, v in CONFIRM.items() if k != "Buy"}
        plain = {k: v for k, v in BUY.items() if k != "until"}
        for behind, st, name in ((miss, BUY, "«Confirmation» đọc hụt chữ «Buy»"), (sheet, BUY, "bảng mua App Store"), (sign, BUY, "hộp «Sign In»"),
                                 (dict(miss, **{"Purchase Successful": (375, 200)}), BUY, "«Confirmation» (hụt «Buy») đè lên chữ `until`"),
                                 (GAME_OK, plain, "đúng màn của game mà bước không khai `until`")):
            n = BuyNav(behind=behind)
            n.rest = ["assist", "group"]
            r = go(n, st)
            ok(n.keys() == [TAB] * 3 + [SPACE] and any("còn đỗ ở nút AssistiveTouch, bước gõ chữ sau có thể mất chữ" in x for x in n.notes), "…màn kế là %s → không ctrl tab nào, có cảnh báo" % name, (r, n.sent, n.notes))
        n = BuyNav()
        n.rest = ["assist"]
        r = go(n)
        ok(r[0] and n.keys() == [TAB] * 3 + [SPACE] + [TAB] * stepexec.KEY_PARK_STEPS and "còn đỗ ở nút AssistiveTouch" in r[1], "…màn kế có chữ `until` mà khung không rời được → tối đa KEY_PARK_STEPS ctrl tab, cảnh báo", (r, n.sent))
        n = BuyNav()
        n.rest, real_send = ["assist"], n.send

        def later(cmd, wait=0.5):                            # bảng mua hiện ra ngay sau ctrl tab đầu tiên
            if cmd == TAB and not n.open:
                n.behind = sheet
            return real_send(cmd, wait)
        n.send = later
        r = go(n)
        ok(n.keys() == [TAB] * 3 + [SPACE, TAB], "…đang đưa khung rời đi thì bảng mua hiện ra → dừng ngay, không ctrl tab thứ hai", (r, n.sent))
        # W-b: chữ `until` tới trễ → vòng nhìn chính xét tiếp, đúng một đợt cho mỗi lần hộp đóng
        done4 = [TAB] * 3 + [SPACE]
        for slow in (1, 2, 5):
            for rest, tabs in ((["assist", "group"], 1), (["assist", "assist", "group"], 2), (["assist"], stepexec.KEY_PARK_STEPS)):
                n = BuyNav()
                n.slow, n.rest = slow, rest
                r = go(n)
                ok(r[0] and n.keys() == done4 + [TAB] * tabs and ("còn đỗ" in r[1]) == (rest == ["assist"]), "chữ `until` hiện trễ %d lần nhìn → vẫn đưa khung rời đi (%d ctrl tab), không phím cách" % (slow, tabs), (r, n.sent))
        for hide in (1, 2, 3):                               # W-d: ảnh đầu sau lúc hộp đóng CHƯA có khung, vài lần nhìn sau nó mới hiện ở nút AssistiveTouch
            for rest, tabs in ((["assist", "group"], 1), (["assist"], stepexec.KEY_PARK_STEPS)):
                n = BuyNav()
                n.hide, n.slow, n.rest = hide, hide, rest
                r = go(n)
                ok(r[0] and n.keys() == done4 + [TAB] * tabs and ("còn đỗ" in r[1]) == any("còn đỗ" in x for x in n.notes) == (tabs > 1),
                   "khung hiện trễ %d lần nhìn cùng chữ `until` → vẫn đưa khung rời đi (%d ctrl tab); rời được thì không cảnh báo gì" % (hide, tabs), (r, n.sent, n.notes))
            n = BuyNav(behind={})
            n.hide, n.rest = hide, ["assist", "group"]
            r = go(n)
            ok(r[0] and r[2] and n.keys() == done4 and r[1].count("còn đỗ ở nút AssistiveTouch, bước gõ chữ sau có thể mất chữ") == 1 and sum("còn đỗ" in x for x in n.notes) == 1,
               "…khung hiện trễ %d lần nhìn mà không có chữ `until` → không ctrl tab nào, cảnh báo đúng một lần" % hide, (r, n.sent, n.notes))
            n = BuyNav()
            n.hide, n.slow, n.rest = hide, hide + 2, ["assist", "group"]
            r = go(n)
            ok(r[0] and n.keys() == done4 + [TAB] and "còn đỗ" not in r[1] and "đã đưa khung chọn rời" in n.notes[-1], "…rồi chữ `until` hiện, khung được đưa đi → lời báo của bước không còn cảnh báo", (r, n.sent, n.notes))
        n = BuyNav(behind=CONFIRM)
        n.hide, n.rest = 1, ["assist", "group"]
        r = go(n)
        ok(n.keys() == done4 and sum("còn đỗ" in x for x in n.notes) == 1, "…khung hiện trễ trên hộp «Confirmation» → không lệnh phím nào, cảnh báo đúng một lần", (r, n.sent, n.notes))
        n = BuyNav()
        n.slow, n.rest, real_send = 2, ["assist"], n.send

        def later(cmd, wait=0.5):                            # bảng mua hiện ngay sau ctrl tab đầu của đợt xét lại
            if cmd == TAB and not n.open:
                n.behind = sheet
            return real_send(cmd, wait)
        n.send = later
        r = go(n)
        ok(n.keys() == done4 + [TAB], "đợt xét lại: bảng mua App Store hiện sau ctrl tab đầu → không ctrl tab thứ hai (xét bằng chữ của ảnh MỚI)", (r, n.sent))
        n = BuyNav(behind={})
        n.rest = ["assist", "group"]
        r = go(n)
        ok(r[0] and n.keys() == done4 and "còn đỗ ở nút AssistiveTouch" in r[1], "chữ `until` không bao giờ hiện → không ctrl tab nào, lời báo có cảnh báo", (r, n.sent))
        n = BuyNav(behind=dict(GAME_OK, Confirmation=(375, 300)))
        n.slow, n.rest = 2, ["assist", "group"]
        r = go(n)
        ok(n.keys() == done4, "chữ `until` hiện trễ cùng lúc với «Confirmation» → không ctrl tab nào", (r, n.sent))
        for slow in (0, 2):
            n = BuyNav()
            n.slow, n.back, n.rest = slow, slow + 3, ["assist", "group"]
            r = go(n)
            ok(r[0] and n.at == 0 and n.keys() == done4 + [TAB], "đã đưa khung đi một đợt mà khung quay lại nút đó → không đợt thứ hai (chữ trễ %d)" % slow, (r, n.at, n.after, n.sent))
        n = BuyNav(say={SPACE: [""]}, late=True)
        n.slow, n.rest = 2, ["assist", "group"]
        r = go(n, BUY7)
        ok(r[0] and n.sent[-1] == SPACE, "phím cách không rõ đã chạy chưa, chữ `until` hiện trễ → vẫn không gửi thêm gì", (r, n.sent))
        n = BuyNav(behind=CONFIRM)
        n.rest, real_send = ["assist", "group"], n.send

        def second(cmd, wait=0.5):                           # cú bấm vào hộp KẾ («Confirmation») đóng được nó nhưng board im lặng: không rõ đã chạy chưa
            r = real_send(cmd, wait)
            if cmd == "click" and not n.open:
                n.behind, r = GAME_OK, ""
            return r
        n.send = second
        r = go(n, dict(BUY, cases=[dict(c, repeat=3) for c in BUY["cases"]]))
        ok(n.behind == GAME_OK and n.clicks == 2 and n.keys() == done4, "cú bấm hộp kế không rõ đã chạy chưa, rồi chữ `until` hiện → không gửi ctrl tab nào nữa", (r, n.sent))
        n = BuyNav(behind={}, eats=2)
        n.rest, real_shot = ["assist"], n.screenshot

        def reopen():                                        # hộp đóng bằng phím (chữ `until` chưa hiện) rồi HIỆN LẠI, khung nằm lì ở nút AssistiveTouch → con trỏ đóng nó
            if n.after == 3 and not n.open and n.clicks == 1:
                n.open, n.behind = True, GAME_OK
            return real_shot()
        n.screenshot = reopen
        r = go(n, BUY7)
        ok(r[0] and n.clicks == 2 and not n.open and n.keys().count(SPACE) == 1 and TAB not in n.sent[len(n.sent) - n.sent[::-1].index("click"):],
           "hộp hiện lại rồi được CON TRỎ đóng → lần hẹn của lượt phím trước đã hết hiệu lực, không ctrl tab nào sau cú bấm", (r, n.sent))
        n = BuyNav(words=dict(PAID, **{"Purchase Successful": (375, 200)}), order=["assist"], eats=2)
        r = go(n)
        ok(r[0] and n.keys() == [TAB] * 6 and n.clicks == 2, "lượt phím bỏ cuộc, khung ở nút AssistiveTouch, hộp mua xong CÒN trên màn cùng chữ `until` → không ctrl tab thêm", (r, n.sent))
        n = BuyNav(order=["group", "assist"], shut_tab=2)
        r = go(n)
        ok(r[0] and n.keys() == [TAB] * 2 and "còn đỗ ở nút AssistiveTouch" in r[1], "hộp tự đóng khi chưa có phím cách nào → không ctrl tab thêm, chỉ cảnh báo", (r, n.sent))


def combo_tests():
    print("== Chặn tổ hợp ctrl + alt + cmd ==")
    import itertools
    bad = []
    for mods in itertools.permutations(("ctrl", "alt", "gui")):
        for cmd in ("gui", "cmd"):
            for last in ("p", "r", "s"):
                keys = " ".join(cmd if m == "gui" else m for m in mods) + " " + last
                for form in (keys, keys.upper().replace(" ", "+"), "shift " + keys):
                    n = KeyNav()
                    try:
                        run(n, {"type": "combo", "keys": form})
                        bad.append(("lọt", form))
                    except stepexec.ConfigError as e:
                        if n.sent or "Full Keyboard Access" not in str(e):
                            bad.append((form, n.sent, str(e)))
                    m = KeyNav(flag=False)
                    if not run(m, {"type": "combo", "keys": form})[0] or len(m.sent) != 1:
                        bad.append(("máy thường", form, m.sent))
    ok(not bad, "máy bật cờ: mọi thứ tự, gui / cmd, thêm shift, viết hoa → lỗi cấu hình, không gửi gì; máy thường gửi như cũ", bad[:4])
    n = KeyNav()
    ok(all(run(n, {"type": "combo", "keys": k})[0] for k in ("gui h", "ctrl tab", "ctrl alt p", "cmd ctrl q", "gui alt d")) and len(n.sent) == 5, "tổ hợp thiếu một trong ba phím → gửi như thường", n.sent)


def flag_tests():
    print("== Cờ trong devices.json, công cụ bật / tắt, danh sách máy ==")
    import cli, control, fleet, store
    from mcpserver import McpServer
    tmp = tempfile.mkdtemp(prefix="keydlg-")
    saved = store.DATA_DIR
    store.DATA_DIR = tmp
    A, B = "iPhoneFarm-01", "iPhoneFarm-02"
    try:
        store.save_devices([{"name": A, "udid": "UD-A", "label": A}, {"name": B, "udid": "UD-B", "label": "Máy B", "pointer_ring": "green"}])
        rows = lambda: {d["name"]: d for d in json.load(open(os.path.join(tmp, "devices.json"), encoding="utf-8"))}
        import gui
        made = []

        class FakeNav:
            def __init__(self, port, udid):
                self.port, self.e, self.h = port, types.SimpleNamespace(udid=udid, use_ring=lambda c: None), types.SimpleNamespace(port=port, send=lambda *a, **k: "OK")
                made.append(self)

            def close(self):
                pass
        real_nav, gui.Nav = gui.Nav, FakeNav
        mgr = gui.Manager()
        mgr.board_map = {A: "COM-A", B: "COM-B"}
        busy = set()
        runner = types.SimpleNamespace(is_running=lambda n: n in busy, status=lambda: {}, workers={}, hold_reason=lambda n: "đơn thử đang chờ kiểm tra" if n in held else None)
        held = set()
        real_mgr, gui.MGR, real_ios, gui.ios.list_connected = gui.MGR, mgr, gui.ios.list_connected, lambda: []      # danh sách máy THẬT của app; không hỏi USB
        c = control.Control(control.AppHost(mgr, runner, gui.Api()))
        try:
            n = mgr.session(A)
            ok(n.key_dialogs is False and mgr.session(B).key_dialogs is False, "máy chưa có cờ → phiên `key_dialogs = False`")
            before = open(os.path.join(tmp, "devices.json"), "rb").read()
            count = len(made)
            r = c.key_dialogs(A, "on")
            ok(rows()[A]["key_dialogs"] is True and n.key_dialogs is True and mgr.session(B).key_dialogs is False and "key_dialogs" not in rows()[B],
               "bật → devices.json có khoá, phiên ĐANG MỞ của đúng máy đó có hiệu lực ngay, máy khác không đổi", rows())
            ok("Full Keyboard Access" in r.content[0]["text"] and r.data == {"device": A, "key_dialogs": True}, "câu trả lời nhắc chỉ bật khi iPhone đã bật Full Keyboard Access", r.content)
            mgr.sessions.clear()
            ok(len(made) == count and mgr.session(A).key_dialogs is True, "bật cờ không mở phiên nào; phiên mở SAU đó đọc cờ → True")
            t = c.list_devices().content[0]["text"].splitlines()
            ok("bấm hộp thoại bằng phím" in t[0] and "bấm hộp thoại bằng phím" not in t[1], "danh sách máy ghi dấu cho đúng máy", t)
            ok({d["name"]: d["key_dialogs"] for d in gui.Api().list_devices()} == {A: True, B: False}, "…danh sách máy của giao diện app có cờ", gui.Api().list_devices())
            hands, got = threading.Event(), threading.Event()
            other = threading.Thread(target=lambda: (c._lock(A).acquire(), got.set(), hands.wait(20), c._lock(A).release()) and None, daemon=True)
            other.start()
            got.wait(20)
            c.LOCK_WAIT = 0.05
            why = _err(lambda: c.key_dialogs(A, "off"))
            hands.set()
            other.join(20)
            del c.LOCK_WAIT
            ok("đang thực hiện một lệnh khác" in why and rows()[A]["key_dialogs"] is True and n.key_dialogs is True and not c.host.active(),
               "máy đang làm một lệnh điều khiển khác → chờ rồi từ chối, cờ giữ nguyên, nhả máy", why)
            ok([d["name"] for d in store.get_devices_strict()] == [A, B], "bộ đọc chặt đọc được tệp có khoá mới")
            busy.add(A)
            why = _err(lambda: c.key_dialogs(A, "off"))
            busy.clear()
            held.add(A)
            why2 = _err(lambda: c.key_dialogs(A, "off"))
            held.clear()
            ok("đang chạy" in why and "CHỜ NGƯỜI KIỂM TRA" in why2 and rows()[A]["key_dialogs"] is True, "máy đang chạy / đang giữ đơn → từ chối, cờ giữ nguyên", (why, why2))
            r = c.key_dialogs(A, "off")
            ok(open(os.path.join(tmp, "devices.json"), "rb").read() == before and mgr.session(A).key_dialogs is False, "tắt → tệp trở lại y nguyên như trước khi bật, phiên đang mở về False")
            ok(_err(lambda: c.key_dialogs(A, "bật")) and _err(lambda: c.key_dialogs("khong-co", "on")), "giá trị lạ / máy lạ → từ chối")
            ok(not c.host.active(), "lệnh nào xong cũng nhả máy")
            server = McpServer(control.build_tools(c), instructions="")
            res = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "key_dialogs", "arguments": {"device": A, "state": "on"}}})["result"]
            res2 = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "key_dialogs", "arguments": {"state": "on"}}})["result"]
            ok(not res.get("isError") and res2.get("isError") and rows()[A]["key_dialogs"] is True, "gọi qua MCP được; không nêu máy → từ chối (không tự chọn máy)", (res, res2))
            tool = next(t for t in control.build_tools(c) if t.name == "key_dialogs")
            ns = cli.build_parser([tool]).parse_args(["keydialogs", A, "off"])
            ok(tool.cli == "keydialogs" and cli.collect(tool, ns, devices=[A, B]) == {"device": A, "state": "off"}, "dòng lệnh: farm keydialogs <máy> on|off")
        finally:
            gui.Nav, gui.MGR = real_nav, real_mgr
        # máy chạy riêng (app chưa mở)
        import nav as navmod
        real, navmod.Nav = navmod.Nav, FakeNav
        host = control.StandaloneHost()
        host.boards, host._reaper = {A: "COM-A", B: "COM-B"}, object()
        try:
            c2 = control.Control(host)
            a, b = host.session(A), host.session(B)
            c2.key_dialogs(B, "on")
            c2.key_dialogs(A, "off")
            ok((a.key_dialogs, b.key_dialogs) == (False, True) and rows()[B] == {"name": B, "udid": "UD-B", "label": "Máy B", "pointer_ring": "green", "key_dialogs": True},
               "app chưa mở: phiên đọc cờ lúc mở (máy A đang bật → tắt), lệnh đổi cờ cập nhật phiên đang mở, không đụng khoá khác", (a.key_dialogs, b.key_dialogs, rows()))
            host.done(B)
            host.sessions.clear()
            ok(host.session(B).key_dialogs is True and host.session(A).key_dialogs is False, "…phiên mở lại đọc đúng cờ")
            t = {ln.split("—")[0]: ln for ln in c2.list_devices().content[0]["text"].splitlines()}
            ok(sum("bấm hộp thoại bằng phím" in ln for ln in t.values()) == 1 and any(B in ln and "bấm hộp thoại bằng phím" in ln for ln in t.values()), "…danh sách máy cũng ghi dấu cho đúng máy", t)
        finally:
            navmod.Nav, gui.ios.list_connected = real, real_ios
        olds = (fleet.discover, fleet.Nav, fleet.DEVICES)
        fleet.discover, fleet.Nav, fleet.DEVICES = lambda: {A: "COM-A", B: "COM-B"}, FakeNav, [{"name": A, "udid": "UD-A"}, {"name": B, "udid": "UD-B", "key_dialogs": True}]
        try:
            ok([n.key_dialogs for _, n in fleet.build_navs()] == [False, True], "fleet.build_navs cũng đặt cờ")
        finally:
            fleet.discover, fleet.Nav, fleet.DEVICES = olds
        # đổi iPhone / đổi tên / dòng trơ
        store.upsert_device(B, "UD-B", "Nhãn mới")
        ok(store.device_flag(B, "key_dialogs") is True, "đổi nhãn (cùng iPhone) giữ cờ")
        store.rename_device(B, "iPhoneFarm-09")
        ok(store.device_flag("iPhoneFarm-09", "key_dialogs") is True, "đổi tên board (cùng iPhone) giữ cờ")
        store.upsert_device("iPhoneFarm-09", "UD-C")
        ok(store.device_flag("iPhoneFarm-09", "key_dialogs") is None and store.device_flag("iPhoneFarm-09", "pointer_ring") is None, "gán iPhone KHÁC cho board → xoá cả hai cờ")
        ok(store.bare_device({"name": "x", "udid": None, "label": "x", "key_dialogs": True}) and not store.bare_device({"name": "x", "udid": "U", "key_dialogs": True})
           and not store.bare_device({"name": "x", "udid": None, "la": 1}), "bare_device: cờ của iPhone không làm một dòng trơ thành có dữ liệu; các nghĩa khác giữ nguyên")
        store.save_devices([{"name": A, "udid": None, "label": A}])
        ok("chưa gán iPhone" in _err(lambda: c.key_dialogs(A, "on")) and "key_dialogs" not in rows()[A], "máy chưa gán iPhone → không bật được")
    finally:
        store.DATA_DIR = saved
        shutil.rmtree(tmp, ignore_errors=True)


def _err(fn) -> str:
    """Lời báo của ToolError mà `fn` ném ra; "" nếu không ném."""
    from mcpserver import ToolError
    try:
        fn()
        return ""
    except ToolError as e:
        return str(e)


def main():
    ring_tests()
    step_tests()
    buy_tests()
    combo_tests()
    flag_tests()
    print("\n%d đạt, %d hỏng" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
