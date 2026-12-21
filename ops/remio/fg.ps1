# Đưa cửa sổ Remio (máy phụ) lên trước để orca gửi được chuột / phím.
Add-Type @"
using System; using System.Runtime.InteropServices;
public class Fg2 {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
}
"@
$p = Get-Process RemioClientWindow -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p) { "khong thay Remio"; exit 2 }
$h = $p.MainWindowHandle
if ([Fg2]::GetForegroundWindow() -ne $h) {
  [Fg2]::keybd_event(0x12, 0, 0, [UIntPtr]::Zero); [Fg2]::keybd_event(0x12, 0, 2, [UIntPtr]::Zero)
  if ([Fg2]::IsIconic($h)) { [void][Fg2]::ShowWindow($h, 9) }
  [void][Fg2]::SetForegroundWindow($h); Start-Sleep -Milliseconds 400
}
"fg=" + ([Fg2]::GetForegroundWindow() -eq $h)
