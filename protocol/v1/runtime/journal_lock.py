"""Shared journal locks that also work on read-only bind mounts."""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
import shutil
import tempfile
from typing import Iterator


if os.name == "nt":
    import ctypes
    from ctypes import wintypes
    import msvcrt

    class _Overlapped(ctypes.Structure):
        _fields_ = [("internal", ctypes.c_size_t), ("internal_high", ctypes.c_size_t),
                    ("offset", wintypes.DWORD), ("offset_high", wintypes.DWORD), ("event", wintypes.HANDLE)]

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.LockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                  wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(_Overlapped))
    _kernel.UnlockFileEx.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.DWORD, ctypes.POINTER(_Overlapped))

    @contextmanager
    def _file_lock(fd, exclusive):
        handle = msvcrt.get_osfhandle(fd)
        region = _Overlapped()
        if not _kernel.LockFileEx(handle, 2 if exclusive else 0, 0, 1, 0, ctypes.byref(region)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield
        finally:
            if not _kernel.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(region)):
                raise ctypes.WinError(ctypes.get_last_error())
else:
    import fcntl

    @contextmanager
    def _file_lock(fd, exclusive):
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def journal_lock(root: Path, lock_path: Path, *, exclusive: bool,
                 read_only: bool = False) -> Iterator[None]:
    if read_only:
        if exclusive:
            raise PermissionError("Read-only journal cannot be changed")
        # Use the writer's existing inode: a separate tmpfs lock would not
        # synchronize with writers. Never create a lock on a read-only store.
        if os.name == "nt" and lock_path.is_symlink():
            raise PermissionError("Read-only journal lock must be a regular file")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    else:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        flags = os.O_RDWR | os.O_CREAT
    fd = os.open(lock_path, flags, 0o600)
    with os.fdopen(fd, "r" if read_only else "r+") as handle:
        with _file_lock(handle.fileno(), exclusive):
            yield


def replace_with_appended_row(path: Path, encoded: bytes) -> None:
    """Publish a complete replacement while the caller holds the journal lock."""
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".journal-", delete=False) as output:
            temporary = Path(output.name)
            if path.exists():
                with path.open("rb") as original:
                    shutil.copyfileobj(original, output)
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
