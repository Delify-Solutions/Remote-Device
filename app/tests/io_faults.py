#!/usr/bin/env python3
"""
io_faults.py — tiêm LỖI ĐỌC / GHI TỆP DỮ LIỆU cho bài thử (không phải một bộ test). Chỉ dùng với thư mục dữ liệu TẠM.

  fail_read("groups.json", 1)      lần MỞ ĐỂ ĐỌC kế tiếp của tệp tên đó bị từ chối (PermissionError) — như phần mềm khác đang giữ tệp
  fail_read("groups.json")         mọi lần mở để đọc trong khối `with` đều bị từ chối
  fail_replace("groups.json", 19)  19 lần os.replace kế tiếp vào tệp đó bị từ chối (Windows: có bên đang mở tệp đích)
  hold_file(path)                  (chỉ Windows) MỘT TIẾN TRÌNH KHÁC mở tệp, không chia sẻ gì — đọc lẫn thay tệp đều bị hệ điều hành từ chối
Tên kèm đường dẫn → chỉ đúng tệp đó. `.left` = số lần từ chối còn lại (None = mãi, 0 = thôi), đổi được giữa chừng; `.hits` = số lần đã từ chối;
`thread`: chỉ từ chối ở luồng đó (None = mọi luồng).
"""
from __future__ import annotations
import builtins, os, subprocess, sys, threading

WINDOWS = os.name == "nt"


class _Fault:
    def __init__(self, name, times=None, thread=None):
        self.name, self.left, self.thread, self.hits = name, times, thread, 0
        self._lock = threading.Lock()

    def _deny(self, path) -> bool:
        if not isinstance(path, (str, os.PathLike)):
            return False
        path = os.fspath(path)
        if os.path.dirname(self.name):                  # tên kèm đường dẫn → đúng MỘT tệp; chỉ tên → mọi thư mục
            if os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(self.name)):
                return False
        elif os.path.basename(path) != self.name:
            return False
        if self.thread is not None and threading.get_ident() != self.thread:
            return False
        with self._lock:
            if self.left is not None:
                if self.left <= 0:
                    return False
                self.left -= 1
            self.hits += 1
            return True


class fail_read(_Fault):
    def __enter__(self):
        self._real = real = builtins.open

        def fake(file, mode="r", *a, **k):
            if not any(c in mode for c in "wax+") and self._deny(file):
                raise PermissionError(13, "tệp đang bị giữ (giả)", str(file))
            return real(file, mode, *a, **k)
        builtins.open = fake
        return self

    def __exit__(self, *exc):
        builtins.open = self._real
        return False


class fail_replace(_Fault):
    def __enter__(self):
        self._real = real = os.replace

        def fake(src, dst, *a, **k):
            if self._deny(dst):
                raise PermissionError(13, "tệp đích đang bị giữ (giả)", str(dst))
            return real(src, dst, *a, **k)
        os.replace = fake
        return self

    def __exit__(self, *exc):
        os.replace = self._real
        return False


_HOLDER = r"""
import ctypes, os, sys, threading, time
from ctypes import wintypes
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()      # bài thử xong / chết → tự thoát, nhả tệp
k = ctypes.WinDLL("kernel32", use_last_error=True)
k.CreateFileW.restype = wintypes.HANDLE
k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
path, on, off = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
def grab():
    for _ in range(4000):
        h = k.CreateFileW(path, 0x80000000, 0, None, 3, 0, None)
        if h not in (None, wintypes.HANDLE(-1).value):
            return h
        time.sleep(0.002)
    sys.exit(3)
h = grab()
print("giu", flush=True)
while True:
    if not on:
        time.sleep(3600)
    time.sleep(on)
    k.CloseHandle(h)
    time.sleep(off)
    h = grab()
"""


class hold_file:
    """Giữ `path` bằng một tiến trình KHÁC, không chia sẻ (CreateFileW dwShareMode=0). `on` / `off` (giây): giữ rồi nhả lặp lại; on=0 = giữ suốt."""

    def __init__(self, path, on=0.0, off=0.0):
        self.path, self.on, self.off, self.p = path, on, off, None

    def __enter__(self):
        if not WINDOWS:
            raise RuntimeError("hold_file chỉ có trên Windows")
        # (python.exe của .venv chỉ là vỏ mở python thật ở tiến trình con → không dùng kill: đóng stdin cho tiến trình thật tự thoát)
        self.p = subprocess.Popen([sys.executable, "-c", _HOLDER, self.path, str(self.on), str(self.off)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if self.p.stdout.readline().strip() != "giu":
            self.__exit__()
            raise RuntimeError("tiến trình giữ tệp không mở được tệp")
        return self

    def __exit__(self, *exc):
        if self.p is not None:
            self.p.stdin.close()
            self.p.wait(15)
            self.p.stdout.close()
        return False
