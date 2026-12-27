"""
menuguard.py — cửa sổ app KHÔNG BAO GIỜ vào «chế độ menu» của Windows vì phím Alt (chỉ Windows).

Một phím Alt lẻ (cả F10, Alt+Space) lúc tiêu điểm nằm trong WebView2: tiến trình WebView2 gửi WM_SYSCOMMAND / SC_KEYMENU sang cửa sổ chủ, hàm mặc
định của Windows chạy vòng menu — vô hình vì cửa sổ không có thanh menu. Trong vòng đó `ExecuteScriptAsync` không hoàn tất: trang không nhận được câu
trả lời nào của Python, mỗi lệnh trang gọi giữ một luồng của pywebview (máy thật 2026-12-26: giao diện đứng 108 phút, ~1.000 luồng, 730 MB).

Cách chặn: một lớp con của `System.Windows.Forms.NativeWindow` gắn vào handle của cửa sổ chủ, nuốt đúng SC_KEYMENU, mọi thông điệp khác chuyển nguyên
vẹn. Phải ở mức hàm cửa sổ: thông điệp này được GỬI thẳng (SendMessage từ tiến trình khác), không đi qua hàng đợi nên bộ lọc thông điệp của WinForms
không thấy. Đổi lại: mất Alt+Space (chủ dự án đã đồng ý); Alt+F4, các nút trên thanh tiêu đề, bấm chuột vào biểu tượng cửa sổ, kéo / đổi cỡ vẫn như cũ.

Lớp con đó dựng lúc chạy bằng System.Reflection.Emit (mã trung gian của .NET, có sẵn trong Windows) chứ KHÔNG viết bằng Python, vì hàm cửa sổ viết bằng
Python cần GIL ở MỌI thông điệp: luồng khác đọc `form.Text` (pythonnet GIỮ GIL khi đọc / ghi thuộc tính, chỉ nhả khi gọi phương thức) → Windows gửi thông
điệp sang luồng giao diện → luồng giao diện chờ GIL → cả tiến trình đứng cứng, dừng cả nhận đơn (tái hiện được mọi lần, Python 3.10 và 3.12).

LUẬT (bài kiểm tĩnh trong tests/test_menuguard.py giữ): ngoài tệp này KHÔNG tệp nào của app đụng `window.native`, lớp cửa sổ của pywebview hay API cửa sổ
.NET; từ luồng khác chỉ dùng các hàm pywebview đi qua `Invoke`: evaluate_js, load_url (get_current_url chỉ đọc một biến Python). Hàm cửa sổ ở đây không cần
GIL nữa nhưng pywebview vẫn chạy hàm Python trên luồng giao diện (mỗi evaluate_js, mỗi lệnh trang gọi, đổi cỡ, di chuyển, đóng cửa sổ, nhịp 0,5 giây): luồng
khác đọc / ghi thuộc tính của cửa sổ đúng lúc đó — hoặc gọi `window.on_top = …` của pywebview — thì vẫn đứng cứng như trên, có tệp này hay không (đã thử trên
cửa sổ thật 2026-12-27, bản app chưa có tệp này cũng đứng).
"""
from __future__ import annotations
import ctypes, sys

WM_SYSCOMMAND, WM_GETTEXTLENGTH, SC_KEYMENU, GWLP_WNDPROC = 0x0112, 0x000E, 0xF100, -4
_KEEP = []          # giữ các bộ chặn tới khi tắt app: .NET dọn mất đối tượng là cửa sổ hết được chặn
_TYPE = None        # lớp .NET, dựng một lần cho cả tiến trình


def _guard_type():
    """Lớp .NET tương đương:
        class KeyMenuGuard : NativeWindow { protected override void WndProc(ref Message m) {
            if (m.Msg == WM_SYSCOMMAND && ((long)m.WParam & 0xFFF0) == SC_KEYMENU) return;      // Result vẫn là 0
            base.WndProc(ref m); } }
    4 bit thấp của wParam là phần riêng của Windows, phải che đi trước khi so."""
    global _TYPE
    if _TYPE is None:
        import clr
        clr.AddReference("System.Windows.Forms")
        from System import Array, Int32, Int64, Type
        from System.Reflection import AssemblyName, BindingFlags, MethodAttributes, TypeAttributes
        from System.Reflection.Emit import AssemblyBuilder, AssemblyBuilderAccess, OpCodes
        from System.Windows.Forms import Message, NativeWindow
        parent, message = clr.GetClrType(NativeWindow), clr.GetClrType(Message)
        module = AssemblyBuilder.DefineDynamicAssembly(AssemblyName("ipf_menuguard"), AssemblyBuilderAccess.Run).DefineDynamicModule("ipf_menuguard")
        cls = module.DefineType("KeyMenuGuard", TypeAttributes.Public, parent)
        il = cls.DefineMethod("WndProc", MethodAttributes.Family | MethodAttributes.Virtual | MethodAttributes.HideBySig, None,
                              Array[Type]([message.MakeByRefType()])).GetILGenerator()
        forward = il.DefineLabel()
        il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Call, message.GetMethod("get_Msg"))
        il.Emit(OpCodes.Ldc_I4, Int32(WM_SYSCOMMAND)); il.Emit(OpCodes.Bne_Un, forward)
        il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Call, message.GetMethod("get_WParam")); il.Emit(OpCodes.Conv_I8)
        il.Emit(OpCodes.Ldc_I8, Int64(0xFFF0)); il.Emit(OpCodes.And); il.Emit(OpCodes.Ldc_I8, Int64(SC_KEYMENU)); il.Emit(OpCodes.Bne_Un, forward)
        il.Emit(OpCodes.Ret)
        il.MarkLabel(forward)
        il.Emit(OpCodes.Ldarg_0); il.Emit(OpCodes.Ldarg_1); il.Emit(OpCodes.Call, parent.GetMethod("WndProc", BindingFlags.Instance | BindingFlags.NonPublic))
        il.Emit(OpCodes.Ret)
        _TYPE = cls.CreateType()
    return _TYPE


def _new_guard():
    from System import Activator
    return Activator.CreateInstance(_guard_type())


def _window_proc(handle):
    """Địa chỉ hàm cửa sổ hiện hành của `handle` (0 = handle hỏng)."""
    user32 = ctypes.WinDLL("user32")            # bản riêng: khai kiểu ở đây không đụng `windll.user32` mà pywebview dùng chung
    user32.GetWindowLongPtrW.argtypes, user32.GetWindowLongPtrW.restype = (ctypes.c_void_p, ctypes.c_int), ctypes.c_void_p
    return user32.GetWindowLongPtrW(handle.ToInt64(), GWLP_WNDPROC) or 0


def _text_length(handle):
    """Độ dài tiêu đề, hỏi bằng một thông điệp đi qua hàm cửa sổ (chỉ đọc). Gọi trên chính luồng của cửa sổ: Windows gọi thẳng hàm đó, không xếp hàng, không chờ ai."""
    user32 = ctypes.WinDLL("user32")
    user32.SendMessageW.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t)
    user32.SendMessageW.restype = ctypes.c_ssize_t
    return user32.SendMessageW(handle.ToInt64(), WM_GETTEXTLENGTH, 0, 0)


def _hook(guard, handle):
    """Gắn bộ chặn vào `handle`; đang gắn đúng handle đó thì thôi. Không gắn được → ném lỗi. Gọi trên luồng giao diện.
    Gắn xong hỏi thử độ dài tiêu đề: khác lúc trước khi gắn = bộ chặn làm mất thông điệp → rời ra (cửa sổ không có tiêu đề thì phép thử này không nói lên gì).
    Handle bị huỷ thì NativeWindow tự trả lại hàm cũ và tự rời ra."""
    if guard.Handle == handle:
        return
    guard.ReleaseHandle()                       # còn gắn ở handle trước thì rời ra (chưa gắn gì thì không làm gì)
    before = _window_proc(handle)
    if not before:
        raise OSError("handle cửa sổ không dùng được")
    title = _text_length(handle)
    guard.AssignHandle(handle)
    if _window_proc(handle) == before:          # .NET không kiểm kết quả của Windows: hàm cửa sổ còn nguyên là chưa gắn được
        guard.ReleaseHandle()
        raise OSError("Windows không cho thay hàm cửa sổ")
    if _text_length(handle) != title:           # bộ chặn nuốt cả thông điệp khác (cửa sổ sẽ không vẽ, không đóng được): thà không chặn Alt
        guard.ReleaseHandle()
        raise OSError("bộ chặn làm mất thông điệp khác của cửa sổ")


def install(window, on_error, platform=sys.platform):
    """Gọi giữa `webview.create_window` và `webview.start`. Không bao giờ ném: hỏng thì gọi `on_error(lỗi)`, app vẫn mở bình thường.
    `before_show` chạy ngay trên luồng giao diện, lúc cửa sổ đã có handle mà chưa hiện; WinForms tạo lại handle thì gắn lại."""
    if platform != "win32" or window is None:
        return

    def failed(e):
        try:
            on_error(e)
        except Exception:                       # gọi từ trong sự kiện của WinForms: lỗi lọt ra là sập cửa sổ
            pass

    def attach():
        try:
            form, guard = window.native, _new_guard()
            _KEEP.append(guard)

            def hook(*_):
                try:
                    _hook(guard, form.Handle)
                except Exception as e:
                    failed(e)
            hook()
            form.HandleCreated += hook
        except Exception as e:
            failed(e)
    try:
        window.events.before_show += attach
    except Exception as e:
        failed(e)
