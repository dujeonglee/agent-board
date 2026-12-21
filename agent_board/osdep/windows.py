"""Windows 구현 — 파일 잠금(`try_lock`).

이름은 `posix` 와 같고 함수의 인자 모양도 같다(`tests/test_osdep_parity.py` 가 지킨다). POSIX 전용 모듈(``fcntl``
등)은 import 하지 않는다. 잠금은 agent-cli 의 ``agent_cli/osdep/windows.py`` 의 ``try_lock`` 과 같은 방식이다.
"""

from __future__ import annotations

import ctypes
import msvcrt
from ctypes import wintypes


class _OVERLAPPED(ctypes.Structure):
    # Internal·InternalHigh 는 ULONG_PTR(포인터 폭), Offset·OffsetHigh 는 Pointer 와 겹치는 공용체의 앞 8바이트
    _fields_ = (
        ("Internal", ctypes.c_size_t),
        ("InternalHigh", ctypes.c_size_t),
        ("Offset", wintypes.DWORD),
        ("OffsetHigh", wintypes.DWORD),
        ("hEvent", wintypes.HANDLE),
    )


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_LockFileEx = _kernel32.LockFileEx
_LockFileEx.argtypes = (
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.DWORD,
    ctypes.POINTER(_OVERLAPPED),
)
_LockFileEx.restype = wintypes.BOOL
_LOCKFILE_FAIL_IMMEDIATELY = 0x1
_LOCKFILE_EXCLUSIVE_LOCK = 0x2
#: 잠그는 1바이트의 자리 — 파일 내용 밖. Windows 의 잠금은 잠근 구간을 다른 핸들이 읽지 못하게 한다(POSIX 의 flock
#: 은 읽기를 막지 않는다). ``board.lock`` 의 앞부분에는 쥔 보드의 pid 가 있고 거절당한 쪽이 그것을 읽는다
#: (``app.main``) — 그래서 내용이 닿지 않는 1 GiB 자리를 잠근다(파일 끝 너머를 잠그는 것은 오류가 아니다).
_LOCK_OFFSET = 0x40000000


def try_lock(fd: int) -> None:
    """비차단 배타 잠금. 다른 핸들이 쥐고 있으면 ``OSError`` 를 올린다(POSIX 와 같은 종류 — 부르는 쪽은 ``OSError``
    를 잡는다). 핸들을 닫으면 풀린다."""
    ov = _OVERLAPPED(Offset=_LOCK_OFFSET & 0xFFFFFFFF, OffsetHigh=_LOCK_OFFSET >> 32)
    flags = _LOCKFILE_FAIL_IMMEDIATELY | _LOCKFILE_EXCLUSIVE_LOCK
    if not _LockFileEx(msvcrt.get_osfhandle(fd), flags, 0, 1, 0, ctypes.byref(ov)):
        raise ctypes.WinError(ctypes.get_last_error())
