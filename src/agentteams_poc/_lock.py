"""跨进程文件锁（Windows msvcrt / POSIX fcntl）+ 进程内互斥。

用于证据链 append 与 seq 读写，保证多 Worker/多进程并发下不损坏文件。
"""
from __future__ import annotations

import contextlib
import os
import threading
from pathlib import Path

_thread_locks: dict[str, threading.Lock] = {}
_thread_locks_guard = threading.Lock()


def _thread_lock(key: str) -> threading.Lock:
    with _thread_locks_guard:
        return _thread_locks.setdefault(key, threading.Lock())


@contextlib.contextmanager
def file_lock(path: Path):
    """对 path（或其同名 .lock 侧车）加跨进程排他锁。

    先取进程内互斥（同一进程内不重复加 OS 锁），再取跨进程文件锁；
    退出时按相反顺序释放。
    """
    p = Path(path)
    lock_path = Path(str(p) + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock(str(lock_path)):
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
        try:
            if os.name == "nt":
                import msvcrt
                if os.fstat(fd).st_size == 0:
                    os.write(fd, b"\0")  # 至少 1 字节才能加锁
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
