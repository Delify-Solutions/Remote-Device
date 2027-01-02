#!/usr/bin/env python3
"""
Kiểm phần CHẶN CHẾ ĐỘ MENU của cửa sổ app (app/menuguard.py). Không mở cửa sổ nào nhìn thấy được, không phát phím.

Vì sao có: một phím Alt lẻ lúc tiêu điểm nằm trong WebView2 làm cửa sổ chủ nhận WM_SYSCOMMAND / SC_KEYMENU → Windows vào vòng menu vô hình → trang
không còn nhận câu trả lời nào của Python (máy thật đứng 108 phút, 2026-12-26). Bốn lớp kiểm:
  a. GẮN: gắn lúc cửa sổ sắp hiện, gắn lại khi WinForms tạo lại handle, hỏng (kể cả nuốt nhầm thông điệp khác) thì rời ra + báo mà không ném ra ngoài
     (ném là app không mở được / sập cửa sổ);
  b. LUẬT: không tệp nào khác của app đụng cửa sổ .NET (đọc thuộc tính của nó từ luồng khác là đứng cứng cả tiến trình);
  c. CỬA SỔ THẬT của Windows (ẩn, do chính bài này tạo): đúng SC_KEYMENU bị nuốt, mọi thông điệp khác tới hàm cũ nguyên vẹn, đủ 64 bit;
  d. KHÔNG CẦN GIL: luồng khác đọc / ghi thuộc tính của cửa sổ thì tiến trình không đứng (hàm cửa sổ viết bằng Python: đứng mọi lần).
c và d chỉ trên Windows có pythonnet (đi kèm pywebview).

    ./.venv/bin/python app/tests/test_menuguard.py
"""
from __future__ import annotations
import ast, gc, glob, importlib.util, os, re, subprocess, sys, types

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, APP)
import menuguard as mg     # noqa: E402

PASS = FAIL = 0
SYSCOMMAND, NCDESTROY = 0x0112, 0x0082


def ok(cond, name, ctx=None):
    global PASS, FAIL
    if cond:
        PASS += 1; print("  ✓", name)
    else:
        FAIL += 1; print("  ✗", name, "→", ctx if ctx is not None else "")


class Hook:
    """Sự kiện kiểu .NET / pywebview: `x += hàm`."""
    def __init__(self):
        self.fns = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self

    def fire(self, *a):
        for fn in list(self.fns):
            fn(*a)


class Form:
    """Cửa sổ WinForms giả: Handle + sự kiện HandleCreated."""
    def __init__(self, handle):
        self.Handle, self.HandleCreated = handle, Hook()

    def recreate(self, handle):
        self.Handle = handle
        self.HandleCreated.fire(self, None)


def window(form):
    return types.SimpleNamespace(native=form, events=types.SimpleNamespace(before_show=Hook()))


def calm(fn, *a):
    """Gọi fn; → lỗi bị ném ra ngoài, hoặc None."""
    try:
        fn(*a)
    except Exception as e:
        return e
    return None


def attach_tests():
    print("== a. Gắn vào cửa sổ ==")
    real, errs, seen = (mg._new_guard, mg._window_proc, mg._text_length), [], []
    titles = {}                                             # cửa sổ → độ dài tiêu đề nó trả lời lúc chưa bị nuốt thông điệp
    mg._text_length = lambda h: 0 if Fake.swallow and procs.get(h) == "chặn" else titles.get(h, 12)
    procs = {}                                            # cửa sổ → hàm cửa sổ hiện hành (Windows giả)

    class Fake:
        """NativeWindow giả, cùng luật với bản thật: đang gắn ở handle khác mà gắn tiếp thì ném lỗi."""
        Handle, refuse, silent, swallow = 0, None, False, False

        def AssignHandle(self, h):
            if self.refuse:
                raise OSError(self.refuse)
            if self.Handle:
                raise RuntimeError("đang gắn handle khác")
            self.Handle = h
            seen.append(h)
            if not self.silent:
                procs[h] = "chặn"

        def ReleaseHandle(self):
            procs.pop(self.Handle, None)
            self.Handle = 0
    made = []                                               # mọi bộ chặn đã dựng (không dựa vào mg._KEEP)
    mg._new_guard, mg._window_proc = lambda: made.append(Fake()) or made[-1], lambda h: procs.setdefault(h, "gốc") if h > 0 else 0
    try:
        form = Form(101)
        w = window(form)
        mg.install(w, errs.append, platform="win32")
        ok(seen == [] and len(w.events.before_show.fns) == 1, "lúc gọi install chưa có cửa sổ thật → chỉ hẹn, chưa gắn", seen)
        w.events.before_show.fire()
        ok(seen == [101] and not errs, "cửa sổ sắp hiện → gắn đúng handle", (seen, errs))
        ok(len(made) == 1 and [x is made[0] for x in mg._KEEP] == [True], "bộ chặn được giữ lại tới khi tắt app (menuguard._KEEP)", (len(made), len(mg._KEEP)))
        form.recreate(202); form.recreate(303)
        ok(seen == [101, 202, 303] and not errs, "WinForms tạo lại handle → gắn lại, lần nào cũng vậy", (seen, errs))
        form.HandleCreated.fire(form, None)
        ok(seen == [101, 202, 303] and not errs, "sự kiện bắn thêm cho cùng một handle → không gắn lần hai", (seen, errs))
        Fake.refuse = "từ chối"
        raised = calm(form.recreate, 404)
        ok(raised is None and len(errs) == 1 and "từ chối" in str(errs[0]), "gắn lại hỏng → BÁO, không ném vào WinForms (ném là sập cửa sổ)", (raised, errs))
        errs.clear(); w = window(Form(1)); mg.install(w, errs.append, platform="win32")
        ok(calm(w.events.before_show.fire) is None and len(errs) == 1, "gắn lần đầu hỏng → BÁO, cửa sổ vẫn mở tiếp", errs)
        Fake.refuse = None

        # chính hàm báo cũng ném lỗi (ổ đầy, nhật ký hỏng…): vẫn không được lọt vào sự kiện của WinForms / pywebview
        said = []

        def broken(e):
            said.append(str(e))
            raise ValueError("hàm báo hỏng")
        form = Form(7); w = window(form); mg.install(w, broken, platform="win32"); w.events.before_show.fire()
        Fake.refuse = "từ chối"
        ok(calm(form.recreate, 8) is None and said == ["từ chối"], "hàm báo cũng ném lỗi trong HandleCreated → không lọt ra ngoài", said)
        w = window(Form(9)); mg.install(w, broken, platform="win32"); a = calm(w.events.before_show.fire)
        Fake.refuse = None
        w = window(None); mg.install(w, broken, platform="win32"); b = calm(w.events.before_show.fire)
        c = calm(lambda: mg.install("không phải cửa sổ", broken, platform="win32"))
        ok(a is b is c is None and said[1] == "từ chối" and "NoneType" in said[2] and "'str'" in said[-1], "…và ở mọi chỗ báo khác (gắn lần đầu, không đọc được cửa sổ, install)", (a, b, c, said))

        errs.clear(); Fake.silent = True; form = Form(11); w = window(form); mg.install(w, errs.append, platform="win32"); w.events.before_show.fire()
        ok(len(errs) == 1 and made[-1].Handle == 0, "Windows lặng lẽ không thay hàm cửa sổ (.NET không kiểm) → BÁO, không coi như đã gắn", errs)
        Fake.silent = False; errs.clear(); form.HandleCreated.fire(form, None)
        ok(not errs and made[-1].Handle == 11, "…lần sau cùng handle vẫn thử gắn lại được", errs)
        errs.clear(); Fake.swallow = True; form = Form(21); w = window(form); mg.install(w, errs.append, platform="win32"); w.events.before_show.fire()
        ok(len(errs) == 1 and "thông điệp khác" in str(errs[0]) and made[-1].Handle == 0 and 21 not in procs, "bộ chặn nuốt cả thông điệp khác → rời ra + BÁO (cửa sổ còn dùng được)", (errs, procs))
        errs.clear(); titles[22] = 0; w = window(Form(22)); mg.install(w, errs.append, platform="win32"); w.events.before_show.fire()
        ok(not errs and made[-1].Handle == 22, "…cửa sổ không có tiêu đề thì không phán được → vẫn gắn, không báo oan", errs)
        Fake.swallow = False
        errs.clear(); w = window(Form(-1)); mg.install(w, errs.append, platform="win32"); w.events.before_show.fire()
        ok(len(errs) == 1 and -1 not in seen, "handle hỏng → BÁO, không gắn", (errs, seen))
        errs.clear(); form = Form(1); form.HandleCreated = None; w = window(form); mg.install(w, errs.append, platform="win32"); w.events.before_show.fire()
        ok(len(errs) == 1, "không nghe được «tạo lại handle» → cũng BÁO", errs)
        errs.clear(); mg.install("không phải cửa sổ", errs.append, platform="win32")
        ok(len(errs) == 1, "đối tượng cửa sổ lạ (pywebview đổi bản) → BÁO, không ném", errs)
        errs.clear(); seen.clear()
        w = window(Form(5)); mg.install(w, errs.append, platform="darwin"); mg.install(None, errs.append, platform="win32")
        ok(w.events.before_show.fns == [] and not errs and not seen, "macOS / không có cửa sổ → không làm gì, không báo gì", (w.events.before_show.fns, errs))

        def boom():
            raise RuntimeError("không dựng được lớp .NET")
        mg._new_guard = boom; w = window(Form(6)); mg.install(w, errs.append, platform="win32")
        ok(calm(w.events.before_show.fire) is None and len(errs) == 1 and "không dựng được" in str(errs[0]), "không dựng được lớp .NET → BÁO, app vẫn mở", errs)
    finally:
        mg._new_guard, mg._window_proc, mg._text_length = real
        mg._KEEP.clear()
    src = open(os.path.join(APP, "gui.py"), encoding="utf-8").read()
    main = src[src.index("\ndef main("):]
    a, b, c = (main.find(x) for x in ("WINDOW = webview.create_window(", "menuguard.install(WINDOW, ", "webview.start()"))
    ok(0 < a < b < c, "gui.main: gắn sau khi tạo cửa sổ, trước khi chạy cửa sổ", (a, b, c))


# Hàm của cửa sổ pywebview đã xét: chỉ đi qua Control.Invoke (phương thức: pythonnet nhả GIL) hoặc chỉ đọc biến Python. Thêm hàm khác thì phải đọc
# webview/platforms/winforms.py trước: hàm nào đọc / ghi thuộc tính của cửa sổ ngoài Invoke (on_top, …) là KHÔNG được gọi từ luồng khác.
WINDOW_OK = {"evaluate_js", "load_url", "get_current_url"}
WINDOW_TO = {"UI.push", "UI.close", "menuguard.install"}            # chỉ ba hàm này được NHẬN cửa sổ
NET_ROOTS = {"clr", "System", "pythonnet", "Microsoft"}
NET_NAMES = {"native", "BrowserView", "guilib", "InvokeRequired", "BeginInvoke"}
# thuộc tính của cửa sổ (pywebview hoặc WinForms) mà GÁN từ luồng khác là đứng cứng; cấm trên MỌI đối tượng vì bí danh của cửa sổ tên gì cũng được.
# Riêng `self.title` / `self.state` thì được: đó là thuộc tính lớp của chính app (mcpserver.Tool), app không có lớp nào kế thừa cửa sổ
WINDOW_SET = {"on_top", "title", "state", "Text", "TopMost", "Opacity", "Visible", "Enabled", "WindowState", "Size", "ClientSize", "Location", "Icon", "FormBorderStyle"}
# hàm của cửa sổ pywebview có tên riêng (move / resize / show… trùng tên hàm của tay điều khiển, cv2 — những tên đó do luật «cửa sổ chỉ đưa cho WINDOW_TO» giữ)
WINDOW_CALL = {"set_title", "set_window_size", "toggle_fullscreen", "create_file_dialog", "create_confirmation_dialog", "load_html", "load_css", "clear_cookies"}
USER32 = re.compile(r"(user32(\.dll)?|(Send|Post)(Notify|Thread)?Message(Timeout|Callback)?[AW]?|(Get|Set)WindowText(Length)?[AW]?|InternalGetWindowText|FindWindow(Ex)?[AW]?|"
                    r"(Get|Set)(Window|Class)Long(Ptr)?[AW]?|(Set|Move|Show|Destroy|Close|Update|Enable)Window(Pos|Async)?|(Set|Get)ForegroundWindow|"
                    r"Enum(Child|Thread)?Windows|SetWindowsHookEx[AW]?|CallWindowProc[AW]?|SendInput|keybd_event|mouse_event)", re.I)


def dotted(n):
    return n.id if isinstance(n, ast.Name) else "%s.%s" % (dotted(n.value), n.attr) if isinstance(n, ast.Attribute) else "?"


def net_uses(src):
    """Các chỗ trong một tệp đụng tới cửa sổ .NET / lớp cửa sổ của pywebview / API cửa sổ của Windows → [(dòng, chữ)].
    `WINDOW` và `webview` xét theo danh sách ĐƯỢC PHÉP (dùng khác đi là phạm luật, kể cả chỉ đặt cho nó một tên khác), phần còn lại theo danh sách cấm."""
    tree, out = ast.parse(src), []
    up = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    add = lambda n, what: out.append((n.lineno, what))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name.split(".")[0] in NET_ROOTS or a.name.startswith("webview.") or (a.name == "webview" and a.asname not in (None, "webview")):
                    add(n, "import %s as %s" % (a.name, a.asname))
        elif isinstance(n, ast.ImportFrom):
            root = (n.module or "").split(".")[0]
            for a in n.names:
                if root in NET_ROOTS or root == "webview" or a.name in ("WINDOW", "webview"):
                    add(n, "from %s import %s" % (n.module, a.name))
        elif isinstance(n, ast.Call):
            name, args = dotted(n.func).split(".")[-1], [a.value for a in n.args if isinstance(a, ast.Constant)]
            if name in ("__import__", "import_module"):
                if not args or str(args[0]).split(".")[0] in NET_ROOTS | {"webview"}:
                    add(n, "%s(%s)" % (name, args))         # tên tính lúc chạy thì không xét được → cũng không cho
            elif name in ("setattr", "delattr", "__setattr__", "__delattr__") and set(map(str, args)) & (WINDOW_SET | WINDOW_CALL):
                add(n, "%s(%s)" % (name, args))
        if isinstance(n, ast.Attribute):
            own = n.attr in ("title", "state") and dotted(n.value) == "self"
            if n.attr in NET_NAMES or n.attr in WINDOW_CALL or USER32.fullmatch(n.attr) or (n.attr in WINDOW_SET and not isinstance(n.ctx, ast.Load) and not own):
                add(n, "." + n.attr)
            # cửa sổ đi tiếp qua tham số (UiPusher nhận nó dưới tên `window`, giữ ở `self._window`): cũng chỉ được gọi các hàm đã xét
            elif dotted(n.value).split(".")[-1] in ("window", "_window") and n.attr not in WINDOW_OK:
                add(n, "%s.%s" % (dotted(n.value), n.attr))
            elif n.attr == "create_window" and not (isinstance(up[n], ast.Call) and isinstance(up[up[n]], ast.Assign) and [dotted(t) for t in up[up[n]].targets] == ["WINDOW"]):
                add(n, "create_window mà không gán cho WINDOW")
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            if n.value in NET_NAMES | WINDOW_CALL | {"on_top", "WINDOW", "windll"} or n.value.startswith(("webview.", "System.")) or USER32.fullmatch(n.value):
                add(n, repr(n.value))
        if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load):
            name, p = n.id if isinstance(n, ast.Name) else n.attr, up[n]
            if name == "WINDOW":
                if not (isinstance(p, ast.Attribute) and p.attr in WINDOW_OK or isinstance(p, ast.Call) and n in p.args and dotted(p.func) in WINDOW_TO
                        or isinstance(p, ast.Compare) and all(isinstance(o, (ast.Is, ast.IsNot)) for o in p.ops)):
                    add(n, "WINDOW ngoài các cách dùng đã xét")
            elif name == "webview" and not (isinstance(p, ast.Attribute) and p.attr in ("create_window", "start")):
                add(n, "webview ngoài create_window / start")
    return sorted(out)


# NGOẠI LỆ DUY NHẤT của luật: gui._deepen_ui_queue nới hàng chờ kết nối của máy chủ tệp mà pywebview dựng (webview/http.py — ổ cắm HTTP thuần Python, không
# có cửa sổ nào ở đó). Ghim theo tệp + hàm + đúng câu nhập + đúng cách dùng; muốn thêm chỗ nào nữa thì phải xét lại ở đây, không có «được phép webview.http» chung.
HTTP_PIN = ("gui.py", "_deepen_ui_queue", "from webview import http")


def http_pin(name, src):
    """Dòng của ngoại lệ trong tệp `name`, hoặc None khi tệp không được hưởng. Chỉ được hưởng khi cả tệp có ĐÚNG MỘT câu nhập từ webview.*, câu đó đúng là
    `from webview import http [as tên]`, nằm thẳng trong hàm cấp ngoài HTTP_PIN[1] (không phải hàm con của nó: hàm con chạy ở luồng khác, lúc khác), và tên đó chỉ
    được dùng trong chính hàm ấy dưới dạng `tên.make_server`."""
    tree = ast.parse(src)
    up = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}

    def home(n):                                        # hàm cấp ngoài chứa THẲNG `n` (None: ngoài mọi hàm / trong hàm con / trong lớp)
        while n in up and not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            n = up[n]
        return n if isinstance(n, ast.FunctionDef) and isinstance(up[n], ast.Module) else None
    froms = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "webview"]
    if name != HTTP_PIN[0] or len(froms) != 1 or froms[0].module != "webview" or froms[0].level or [a.name for a in froms[0].names] != ["http"]:
        return None
    fn, alias = home(up[froms[0]]), froms[0].names[0].asname or "http"
    if fn is None or fn.name != HTTP_PIN[1]:
        return None
    uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == alias]
    return froms[0].lineno if all(home(u) is fn and isinstance(up[u], ast.Attribute) and up[u].attr == "make_server" for u in uses) else None


def broken(name, src):
    """net_uses trừ đúng ngoại lệ đã ghim."""
    line, out = http_pin(name, src), net_uses(src)
    if line is not None:
        out.remove((line, HTTP_PIN[2]))
    return out


def rule_tests():
    print("== b. Luật: không tệp nào khác đụng cửa sổ .NET ==")
    files = sorted(glob.glob(os.path.join(APP, "*.py")))
    bad = {os.path.basename(f): broken(os.path.basename(f), open(f, encoding="utf-8").read()) for f in files if os.path.basename(f) != "menuguard.py"}
    ok(len(bad) > 30 and not any(bad.values()), "app/*.py (trừ menuguard.py): không `.native`, không API cửa sổ .NET, cửa sổ chỉ gọi %s; không tệp nào nhập gì từ bên trong pywebview — "
       "trừ đúng một chỗ: `%s` trong %s:%s" % (sorted(WINDOW_OK), HTTP_PIN[2], *HTTP_PIN[:2]), {k: v for k, v in bad.items() if v})
    ok(net_uses(open(os.path.join(APP, "menuguard.py"), encoding="utf-8").read()), "(bộ dò có thấy chính menuguard.py)")
    gui_src = open(os.path.join(APP, "gui.py"), encoding="utf-8").read()
    ok(http_pin("gui.py", gui_src) is not None and [w for _, w in net_uses(gui_src)] == [HTTP_PIN[2]], "ngoại lệ đang được dùng đúng một lần, bộ dò gốc vẫn thấy nó (hết dùng thì gỡ ngoại lệ)", net_uses(gui_src))
    # bản mẫu được phép, rồi các kiểu GẦN GIỐNG: mỗi kiểu phải còn bị bắt
    pin = "def _deepen_ui_queue():\n    try:\n        from webview import http as web_http\n        web_http.make_server = f(web_http.make_server)\n    except Exception:\n        pass\n"
    imp = "from webview import http as web_http"
    near = {"nhập thêm windows": ("gui.py", pin.replace(imp, "from webview import http, windows")), "from webview.http": ("gui.py", pin.replace(imp, "from webview.http import BottleServer")),
            "nhập thứ khác dưới tên đó": ("gui.py", pin.replace(imp, "from webview import windows as web_http")), "import webview.http": ("gui.py", pin.replace(imp, "import webview.http")),
            "import webview.http cạnh câu được phép": ("gui.py", pin + "import webview.http\n"), "ở tệp khác": ("fleet.py", pin), "ngoài hàm": ("gui.py", imp + "\n"),
            "ở hàm khác": ("gui.py", pin.replace("_deepen_ui_queue", "main")), "trong hàm con": ("gui.py", "def _deepen_ui_queue():\n    def g():\n        %s\n" % imp),
            "trong hàm trùng tên của một lớp": ("gui.py", "class A:\n    def _deepen_ui_queue(self):\n        %s\n" % imp), "hai lần trong hàm": ("gui.py", pin.replace("    except", "        from webview import http\n    except")),
            "lần hai ở hàm khác": ("gui.py", pin + "def g():\n    from webview import http\n"), "dùng thứ khác của http": ("gui.py", pin.replace("    except", "        web_http.global_server\n    except")),
            "đưa mô-đun đi chỗ khác": ("gui.py", pin.replace("    except", "        f(web_http)\n    except")), "kèm thứ bị cấm khác": ("gui.py", pin + "WINDOW.on_top = True\n")}
    ok(broken("gui.py", pin) == [] and not [k for k, v in near.items() if not broken(*v)], "…ghim chặt: %d kiểu gần giống (tệp khác, hàm khác, hai lần, webview.http…) vẫn bị bắt" % len(near),
       (broken("gui.py", pin), [k for k, v in near.items() if not broken(*v)]))
    samples = ["t = WINDOW.native.Text", "f = win.native", "getattr(w, 'native')", "import clr", "from System.Windows.Forms import Form", "from webview.platforms import winforms",
               "import webview.platforms.winforms as W", "WINDOW.on_top = True", "WINDOW.set_title('x')", "webview.windows[0].title = 'x'", "webview.guilib.set_on_top(1, True)"]
    ok(not [s for s in samples if not net_uses(s)], "bộ dò bắt được mọi cách viết phạm luật đã biết", [s for s in samples if not net_uses(s)])
    # đặt tên khác, đi vòng qua setattr / nạp mô-đun lúc chạy, gọi thẳng user32. Mỗi đoạn một luật: đoạn nhiều dòng thì từng dòng phạm luật phải tự lộ
    dodges = {"w = WINDOW": 1, "w = WINDOW; w.on_top = True": 2, "import gui; gui.WINDOW.on_top = True": 2, "import gui; w = gui.WINDOW": 1, "from gui import WINDOW as w": 1,
              "getattr(gui, 'WINDOW').hide()": 1, "[w for w in (WINDOW,)]": 1, "f(WINDOW)": 1, "f(w=WINDOW)": 1, "UI.push(w=WINDOW)": 1, "gui.WINDOW.hide()": 1,
              "w.on_top = True": 1, "w.title = 'x'": 1, "w.state = 1": 1, "setattr(w, 'title', 'x')": 1, "window.hide()": 1, "self._window.resize(1, 2)": 1, "self._window.title = 'x'": 1,
              "import webview; x = webview.create_window('a')": 1, "import webview; f(webview.create_window('a'))": 1, "import webview; WINDOW = x = webview.create_window('a')": 1, "w.Text += 'x'": 1, "a, w.TopMost = 1, 2": 1, "del w.on_top": 1,
              "setattr(WINDOW, name, 1)": 1, "setattr(w, 'on_top', True)": 1, "setattr(w, 'TopMost', True)": 1, "object.__setattr__(w, 'Text', 'x')": 1, "w.toggle_fullscreen()": 1,
              "getattr(w, 'set_title')('x')": 1, "import webview as wv": 1, "wv = webview": 1, "getattr(webview, 'windows')": 1, "from webview import windows": 1,
              "__import__('clr')": 1, "importlib.import_module('webview.platforms.winforms')": 1, "import_module('System')": 1, "importlib.import_module(name)": 1,
              "ctypes.windll.user32": 1, "ctypes.WinDLL('user32')": 1, "ctypes.WinDLL('USER32.dll')": 1, "user32.SendMessageW(h, 12, 0, 0)": 1, "u.SetWindowTextW(h, 'x')": 1,
              "u.PostMessageW(h, 1, 0, 0)": 1, "u.SetWindowPos(h, 0, 0, 0, 0, 0, 0)": 1, "u.SetWindowLongPtrW(h, -4, p)": 1, "getattr(u, 'GetWindowTextLengthW')(h)": 1}
    few = {s: net_uses(s) for s, n in dodges.items() if len(net_uses(s)) < n}
    ok(not few, "…và mọi cách lách: bí danh, setattr, nạp mô-đun lúc chạy, user32 dạng thuộc tính", few)
    fine = "import webview\nWINDOW = webview.create_window('a', 'b')\nwebview.start()\nWINDOW.evaluate_js('1')\nWINDOW.load_url(WINDOW.get_current_url())\nx = native\n" \
           "if WINDOW is not None:\n    UI.push(WINDOW, js)\nUI.close(WINDOW)\nmenuguard.install(WINDOW, f)\nh.move(1, 2)\ncv2.resize(img, None)\nsetattr(nav, k, v)\nsetattr(h, 'move', f)\n" \
           "importlib.util.find_spec('webview')\nm = ('webview', 'pywebview')\nk = ctypes.WinDLL('kernel32', use_last_error=True)\nt = s.title()\nt = group.title\nself.name, self.title = 1, 2\nwindow.evaluate_js(js)\nself._window = None\nSystem = 1\nself.state()\n"
    ok(net_uses(fine) == [], "…mà không bắt nhầm cách app đang dùng", net_uses(fine))


def window_tests():
    print("== c. Cửa sổ thật của Windows (ẩn) ==")
    import ctypes
    from ctypes import wintypes
    import clr                                              # noqa: F401
    import System
    from System import Int64, IntPtr
    u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    u.DefWindowProcW.argtypes, u.DefWindowProcW.restype = PROC._argtypes_, ctypes.c_ssize_t
    u.SendMessageW.argtypes, u.SendMessageW.restype = PROC._argtypes_, ctypes.c_ssize_t
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD] + [ctypes.c_int] * 4 + [wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    u.CreateWindowExW.restype = wintypes.HWND
    u.DestroyWindow.argtypes = [wintypes.HWND]
    u.GetWindowLongPtrW.argtypes, u.GetWindowLongPtrW.restype = [wintypes.HWND, ctypes.c_int], ctypes.c_void_p
    u.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
    k.GetModuleHandleW.restype, k.GetModuleHandleW.argtypes = wintypes.HMODULE, [wintypes.LPCWSTR]

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", PROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE),
                    ("hIcon", wintypes.HICON), ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]
    got, big = [], 0x123456789ABCDEF

    def base(h, m, w, l):                       # hàm cửa sổ gốc của bài thử: ghi lại; WM_SYSCOMMAND không đưa tiếp cho Windows (không thật sự đóng / phóng to gì)
        got.append((m, w, l))
        return {SYSCOMMAND: 77, 0x8002: big, 0x8003: -big}[m] if m in (SYSCOMMAND, 0x8002, 0x8003) else u.DefWindowProcW(h, m, w, l)
    proc = PROC(base)
    cls = WNDCLASS(lpfnWndProc=proc, hInstance=k.GetModuleHandleW(None), lpszClassName="ipf-menuguard-test")
    u.RegisterClassW(ctypes.byref(cls))
    make = lambda: u.CreateWindowExW(0, "ipf-menuguard-test", "uistall-test", 0x00CF0000, 0, 0, 200, 100, None, None, cls.hInstance, None)      # không WS_VISIBLE
    ptr = lambda h: IntPtr(Int64(h))
    where = lambda h: u.GetWindowLongPtrW(h, -4)

    def pump():
        msg = wintypes.MSG()
        while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            u.DispatchMessageW(ctypes.byref(msg))
    h = make()
    ok(bool(h), "(tạo được cửa sổ ẩn)", ctypes.get_last_error())
    form, errs, shared = Form(ptr(h)), [], ctypes.windll.user32.GetWindowLongPtrW.argtypes
    origin = where(h)
    ok(mg._window_proc(ptr(h)) == origin, "địa chỉ hàm cửa sổ đọc được đủ 64 bit", (mg._window_proc(ptr(h)), origin))
    w, made, real = window(form), [], mg._new_guard
    mg._new_guard = lambda: made.append(real()) or made[-1]
    mg.install(w, errs.append)
    w.events.before_show.fire()
    guard, first = made[-1], where(h)
    ok(not errs and first != origin and guard.Handle == form.Handle, "gắn được vào cửa sổ thật", (errs, first == origin))
    form.HandleCreated.fire(form, None)
    ok(not errs and where(h) == first, "gắn hai lần vào cùng một handle → không tự gọi lồng chính mình", errs)
    ok(ctypes.windll.user32.GetWindowLongPtrW.argtypes is shared, "không khai kiểu lên `ctypes.windll.user32` (pywebview dùng chung bản đó)", ctypes.windll.user32.GetWindowLongPtrW.argtypes)
    got.clear()
    r = [u.SendMessageW(h, SYSCOMMAND, wp, lp) for wp in range(0xF100, 0xF110) for lp in (0, 0x20, ord("f"))]
    ok(r == [0] * 48 and got == [], "Alt lẻ (lParam 0), Alt+Space, Alt+chữ, với mọi giá trị của 4 bit thấp → trả 0, không tới hàm cũ", (set(r), got[:5]))
    r = [u.SendMessageW(h, SYSCOMMAND, wp, 0) for wp in range(0, 0x10000)]
    eaten = [wp for wp, x in enumerate(r) if x != 77]
    ok(eaten == list(range(0xF100, 0xF110)) and len(got) == 0x10000 - 16, "quét cả 65.536 lệnh: đúng 16 giá trị đó bị nuốt", (eaten[:20], len(got)))
    # bộ chặn chỉ xét 16 bit thấp của wParam (bỏ 4 bit cuối), bit cao có gì cũng coi là cùng một lệnh: thà nuốt cả dạng lạ của SC_KEYMENU còn hơn để lọt vào vòng menu
    got.clear()
    high = [0x0001F100, 0xFFFFF100, 0x10000F100, 0x7FFFFFFF0000F10F, 0xFFFFFFFFFFFFF100]
    r = [u.SendMessageW(h, SYSCOMMAND, wp, 0) for wp in high] + [u.SendMessageW(h, SYSCOMMAND, wp - 0xA0, 0) for wp in high]
    ok(r == [0] * 5 + [77] * 5 and got == [(SYSCOMMAND, wp - 0xA0, 0) for wp in high], "wParam có bit cao khác 0: SC_KEYMENU vẫn bị nuốt, SC_CLOSE vẫn tới hàm cũ đủ từng bit", (r, [hex(g[1]) for g in got]))
    got.clear()
    sent = {"SC_SIZE": 0xF000, "SC_MOVE bằng chuột": 0xF012, "SC_MINIMIZE": 0xF020, "SC_MAXIMIZE": 0xF030, "SC_CLOSE": 0xF060, "SC_MOUSEMENU": 0xF090, "SC_RESTORE": 0xF120, "SC_TASKLIST": 0xF130}
    r = [u.SendMessageW(h, SYSCOMMAND, wp, 0x00050007) for wp in sent.values()]
    ok(r == [77] * len(sent) and got == [(SYSCOMMAND, wp, 0x00050007) for wp in sent.values()], "đóng / thu nhỏ / phóng to / kéo / menu bằng chuột… → tới hàm cũ, giá trị trả về giữ nguyên", (r, got))
    got.clear()
    r = [u.SendMessageW(h, m, 0xF100, 0) for m in (0x0100, 0x0101, 0x0104, 0x0105, 0x0106, 0x8001)]
    ok([g[0] for g in got] == [0x0100, 0x0101, 0x0104, 0x0105, 0x0106, 0x8001] and {g[1] for g in got} == {0xF100}, "thông điệp khác mang wParam 0xF100 (kể cả phím Alt lên / xuống) → không nuốt", got)
    # tham số và kết quả 64 bit: hàm cũ trả giá trị dài hơn 32 bit nên cắt ở bất cứ chỗ nào cũng lộ
    got.clear()
    r = [u.SendMessageW(h, 0x8002, big, -big), u.SendMessageW(h, 0x8003, 0xFFFFFFFF00000001, big)]
    ok(got == [(0x8002, big, -big), (0x8003, 0xFFFFFFFF00000001, big)], "wParam / lParam 64 bit (kể cả âm, kể cả bit cao nhất) → tới hàm cũ đủ từng bit", [(hex(a), hex(b), hex(c)) for a, b, c in got])
    ok(r == [big, -big], "giá trị trả về 64 bit / âm → về người gửi đủ từng bit", [hex(x) for x in r])

    old, new = h, make()
    form.recreate(ptr(new))
    ok(not errs and where(old) == origin and where(new) != origin and guard.Handle == ptr(new), "handle mới: gắn lại; handle cũ còn sống thì được trả lại đúng hàm cũ", (errs, where(old) == origin))
    got.clear()
    ok(u.SendMessageW(new, SYSCOMMAND, 0xF100, 0) == 0 and got == [], "handle mới cũng nuốt SC_KEYMENU", got)
    u.DestroyWindow(old); got.clear(); u.DestroyWindow(new)
    ok(got and got[-1][0] == NCDESTROY and guard.Handle == IntPtr.Zero, "huỷ cửa sổ: hàm cũ nhận đủ tới WM_NCDESTROY, bộ chặn tự rời ra", (got[-3:], str(guard.Handle)))
    h = make(); form.recreate(ptr(h)); got.clear()          # đúng thứ tự của WinForms: huỷ handle cũ xong mới có handle mới
    ok(not errs and u.SendMessageW(h, SYSCOMMAND, 0xF100, 0) == 0 and u.SendMessageW(h, SYSCOMMAND, 0xF060, 0) == 77 and got == [(SYSCOMMAND, 0xF060, 0)],
       "handle cũ đã huỷ rồi mới có handle mới → vẫn gắn lại được", (errs, got))
    u.DestroyWindow(h)
    errs.clear(); w = window(Form(ptr(0x7FFFFFF1))); mg.install(w, errs.append); w.events.before_show.fire()
    ok(len(errs) == 1 and isinstance(errs[0], OSError) and made[-1].Handle == IntPtr.Zero, "handle không hợp lệ → BÁO, không coi như đã gắn", errs)

    # bộ chặn hỏng kiểu nuốt HẾT: dựng đúng lớp đó (thân hàm chỉ có «return»), app phải tự phát hiện, rời ra và báo
    from System import Activator, Array, Type
    from System.Reflection import AssemblyName, MethodAttributes, TypeAttributes
    from System.Reflection.Emit import AssemblyBuilder, AssemblyBuilderAccess, OpCodes
    from System.Windows.Forms import Message, NativeWindow
    mute = AssemblyBuilder.DefineDynamicAssembly(AssemblyName("ipf_mute"), AssemblyBuilderAccess.Run).DefineDynamicModule("ipf_mute").DefineType("Mute", TypeAttributes.Public, clr.GetClrType(NativeWindow))
    mute.DefineMethod("WndProc", MethodAttributes.Family | MethodAttributes.Virtual | MethodAttributes.HideBySig, None,
                      Array[Type]([clr.GetClrType(Message).MakeByRefType()])).GetILGenerator().Emit(OpCodes.Ret)
    kind = mute.CreateType()
    mg._new_guard = lambda: made.append(Activator.CreateInstance(kind)) or made[-1]
    h = make(); errs.clear(); w = window(Form(ptr(h))); mg.install(w, errs.append); w.events.before_show.fire()
    got.clear(); r = u.SendMessageW(h, 0x8002, 5, 6)
    ok(len(errs) == 1 and "thông điệp khác" in str(errs[0]) and made[-1].Handle == IntPtr.Zero and where(h) == origin and r == big and got == [(0x8002, 5, 6)],
       "bộ chặn nuốt hết thông điệp → tự rời ra, BÁO, cửa sổ lại nhận đủ", (errs, r, got))
    u.DestroyWindow(h)
    mg._new_guard = real; made.clear(); guard = w = None

    # chỉ mg._KEEP giữ bộ chặn (không nghe được HandleCreated nên không có hàm nào khác giữ nó): .NET dọn rác xong vẫn phải còn chặn
    h = make(); form = Form(ptr(h)); form.HandleCreated = None; w = window(form); errs.clear(); mg.install(w, errs.append); w.events.before_show.fire()
    first = where(h)
    for _ in range(3):
        gc.collect(); System.GC.Collect(); System.GC.WaitForPendingFinalizers(); pump()
    got.clear(); r = u.SendMessageW(h, SYSCOMMAND, 0xF100, 0)
    ok(first != origin and where(h) == first and r == 0 and got == [], "Python và .NET dọn rác → bộ chặn vẫn còn, vẫn nuốt", (where(h) == origin, r, got))
    u.DestroyWindow(h)


# Chạy ở tiến trình riêng: bản hỏng thì đứng cứng cả tiến trình. faulthandler không cần GIL nên vẫn thoát được (mã 1, in chỗ đang kẹt).
NOGIL = """
import faulthandler, os, sys, threading, types
faulthandler.dump_traceback_later(25, exit=True)
sys.path.insert(0, sys.argv[1])
import clr
clr.AddReference("System.Windows.Forms")
from System.Windows.Forms import Application, Form, NativeWindow
from System.Threading import ApartmentState, Thread, ThreadStart
import menuguard as m
form, errs, up, before = None, [], threading.Event(), []
class E:
    def __iadd__(self, f): before.append(f); return self
def ui():
    global form
    form = Form(); form.Text = "uistall-test"; form.Handle
    m.install(types.SimpleNamespace(native=form, events=types.SimpleNamespace(before_show=E())), errs.append)
    before[0](); up.set(); Application.Run()
t = Thread(ThreadStart(ui)); t.SetApartmentState(ApartmentState.STA); t.IsBackground = True; t.Start(); up.wait(20)
n = []
def off():                       # luồng KHÁC luồng giao diện: mỗi lần đọc / ghi Text là một thông điệp gửi sang luồng giao diện trong lúc giữ GIL
    for i in range(100):
        n.append(form.Text); form.Text = "uistall-test %d" % i
x = threading.Thread(target=off, daemon=True); x.start(); x.join(20)
print(len(n), n[-1:], errs, m._KEEP[0].Handle == form.Handle); sys.stdout.flush()
if len(sys.argv) > 2: sys.exit(0)            # tắt bình thường lúc cửa sổ còn gắn chặn
os._exit(0)
"""


def nogil_tests():
    print("== d. Hàm cửa sổ không cần GIL ==")
    for extra, name in (([], "luồng khác đọc + ghi thuộc tính của cửa sổ 200 lần → tiến trình không đứng"), (["tat"], "tiến trình tắt lúc cửa sổ còn gắn chặn → thoát sạch, mã 0")):
        try:
            p = subprocess.run([sys.executable, "-c", NOGIL, APP] + extra, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            out = (p.returncode, p.stdout.strip(), p.stderr[-500:])
        except subprocess.TimeoutExpired:
            out = "không thoát"
        ok(out[:2] == (0, "100 ['uistall-test 98'] [] True"), name, out)


def main():
    attach_tests()
    rule_tests()
    if sys.platform == "win32" and importlib.util.find_spec("clr"):
        window_tests()
        nogil_tests()
    else:
        print("  (BỎ QUA phần cửa sổ thật: không phải Windows, hoặc máy không có pythonnet)")
    print("\n%s" % ("✅ TẤT CẢ %d kiểm tra đều đạt." % PASS if not FAIL else "❌ %d lỗi / %d kiểm tra." % (FAIL, PASS + FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
