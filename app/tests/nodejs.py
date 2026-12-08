"""
Chạy mã JS của test bằng node — thay cho `node -e <mã>`: trên Windows một dòng lệnh dài quá ~32K ký tự thì không chạy được
(WinError 206 / «The command line is too long»), mà mã giao diện nạp vào test dài hơn thế. Ghi mã ra tệp tạm rồi chạy tệp đó;
`process.argv` được sửa lại cho giống hệt khi chạy bằng -e (tham số đầu tiên ở argv[1]).
"""
import os, subprocess, tempfile


def run(cmd, **kw):
    """Như subprocess.run(cmd, …) — `cmd` dạng [node, "-e", mã, tham số…]."""
    if len(cmd) >= 3 and cmd[1] == "-e":
        fd, path = tempfile.mkstemp(suffix=".js", prefix="uitest-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write("process.argv.splice(1, 1);\n" + cmd[2])
            return subprocess.run([cmd[0], path] + list(cmd[3:]), **kw)
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
    return subprocess.run(cmd, **kw)
