"""Kiểm dữ liệu phát hành; chỉ thay cấu hình sau khi môi trường đã cài thành công."""
import argparse
import json
import os
from pathlib import Path
import tempfile
from contextlib import contextmanager


def validate(root):
    groups = json.loads((root / 'defaults/groups.json').read_text(encoding='utf-8-sig'))
    [group] = groups
    [script] = group['scripts']
    order = script['orders']
    phases = ('login', 'otp', 'nav', 'purchase', 'after', 'finish')
    for obj in (group, script):
        if not isinstance(obj.get('id'), str) or not obj['id'].strip():
            raise ValueError('Thiếu mã nhóm hoặc kịch bản')
    for steps in order['steps'].values():
        if not isinstance(steps, list) or any(not isinstance(st, dict) or not isinstance(st.get('type'), str) or not st['type'] for st in steps):
            raise ValueError('Sai dạng bước')
    if (not group.get('id') or not script.get('id') or group.get('devices') or script['mode'] != 'orders'
            or order['pool'] != 'goi-in-game-ios' or set(order['steps']) != set(phases)
            or [len(order['steps'][k]) for k in phases] != [20, 4, 10, 7, 1, 2]):
        raise ValueError('Sai cấu hình kịch bản mặc định')


@contextmanager
def exclusive(root):
    if root.is_symlink() or getattr(root, 'is_junction', lambda: False)():
        raise ValueError('Thư mục ứng dụng là liên kết')
    with (root.parent / '.install.lock').open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def apply(root, check=False):
    with exclusive(root):
        reset(root, check)


def reset(root, check):
    if check and not (root / 'data').exists():
        return
    if root.name != 'app' or not (root / 'gui.py').is_file() or not (root.parent / 'VERSION').is_file():
        raise RuntimeError('Không phải thư mục bản cài')
    if not check:
        validate(root)
    data = root / 'data'
    if not data.exists():
        return
    if data.is_symlink() or getattr(data, 'is_junction', lambda: False)():
        raise ValueError('Không đặt lại thư mục liên kết')
    if (data / 'presence.lock').exists():
        with (data / 'presence.lock').open('r+b') as lock:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    # Dấu «chưa rõ máy có giữ đơn khách không» / sổ đơn hỏng đã cất = còn việc đối soát; đặt lại là xoá cả dấu lẫn bằng chứng.
    left = sorted(p.name for p in data.iterdir() if p.name == 'api_unsure.json' or p.name.startswith('api_state.json.corrupt-'))
    if left:
        raise RuntimeError('Còn đơn chưa đối soát (%s): mở app xác nhận «Đã kiểm tra xong» từng máy, chuyển sổ hỏng đã cất ra khỏi app/data rồi mới đặt lại cấu hình'
                           % ', '.join(left))
    state = data / 'api_state.json'
    if state.exists():
        jobs = json.loads(state.read_text(encoding='utf-8-sig'))
        # (`human` / web_wait.settled: web đã chốt đơn nhưng máy còn phải dừng chờ người — game có thể còn ở tài khoản khách)
        if any(j.get('phase') != 'finished' or not j.get('delivered') or j.get('human') or (j.get('web_wait') or {}).get('settled') or
               (j.get('outcome') or {}).get('result') == 'review' for j in jobs.values()):
            raise RuntimeError('Kiểm tra sổ đơn trước khi đặt lại cấu hình')
    if check:
        return
    # Chỉ dọn data của ứng dụng, không thay đổi ghép đôi của Apple hoặc driver.
    import shutil
    tmp = Path(tempfile.mkdtemp(dir=root, prefix='.reset-'))
    os.replace(data, tmp / 'old')
    # Đã bàn giao thư mục mới; tệp cũ bị khoá không được làm hỏng lần cài.
    try:
        shutil.rmtree(tmp)
    except OSError:
        print('Chưa dọn hết dữ liệu cũ trong', tmp.name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument('--validate', action='store_true')
    actions.add_argument('--apply', action='store_true')
    actions.add_argument('--check')
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    if args.check:
        apply(Path(args.check), check=True)
    elif args.apply:
        apply(root)
    else:
        validate(root)
