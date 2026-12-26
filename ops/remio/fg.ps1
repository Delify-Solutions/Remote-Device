# Đưa cửa sổ Remio (máy phụ) lên trước để orca gửi được chuột / phím.
# KHÔNG tổng hợp phím nào: bản trước bấm một phím Alt giả (keybd_event) để Windows cho đổi cửa sổ. Phím giả rơi vào app đang ở trước trên máy này;
# cùng mẹo đó dùng lúc cửa sổ Remio ĐANG ở trước thì Remio chuyển phím sang máy phụ — một phím Alt lẻ tới cửa sổ app iPhone Farm (tiêu điểm trong
# WebView2) đưa nó vào «chế độ menu» vô hình: giao diện đứng, luồng dồn lại (xem HANDOFF 2026-12-26). Nay mượn hàng đợi nhập của luồng đang giữ
# cửa sổ ở trước (AttachThreadInput) rồi SetForegroundWindow — không phím, không chuột.
Add-Type @"
using System; using System.Runtime.InteropServices;
public class Fg5 {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint a, uint b, bool attach);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  public static bool To(IntPtr h) {
    IntPtr fg = GetForegroundWindow();
    if (fg == h) return true;
    uint pid; uint me = GetCurrentThreadId();
    uint tf = fg == IntPtr.Zero ? 0 : GetWindowThreadProcessId(fg, out pid);
    bool att = tf != 0 && tf != me && AttachThreadInput(me, tf, true);
    try { BringWindowToTop(h); SetForegroundWindow(h); }
    finally { if (att) AttachThreadInput(me, tf, false); }
    System.Threading.Thread.Sleep(400);
    return GetForegroundWindow() == h;
  }
}
"@
$p = Get-Process RemioClientWindow -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p) { "khong thay Remio"; exit 2 }
$h = $p.MainWindowHandle
if ([Fg5]::GetForegroundWindow() -ne $h) {
  if ([Fg5]::IsIconic($h)) { [void][Fg5]::ShowWindow($h, 9); Start-Sleep -Milliseconds 300 }
  [void][Fg5]::To($h)
}
"fg=" + ([Fg5]::GetForegroundWindow() -eq $h)
