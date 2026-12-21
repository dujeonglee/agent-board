"""Windows 구현 — 글자 입출력의 인코딩(`TEXT_ENCODING`)·표준 입출력(`utf8_stdio`), 파일 잠금(`try_lock`), 시작 안내(`console_note`), 프로세스(`pid_alive`·`group_popen_kwargs`·`terminate`·`kill`·`on_terminate`).

끝내라는 요청은 Ctrl+Break 다(``CTRL_BREAK_EVENT`` → 받는 쪽의 ``SIGBREAK`` 처리기). 방·흐름 인스턴스는 새 콘솔
프로세스 그룹으로 띄우고 보드의 콘솔에 붙여 둔다 — ``DETACHED_PROCESS``·``CREATE_NO_WINDOW`` 로 띄우면 Ctrl+Break 가
닿지 않는다(VM 실측: ``os.kill`` 은 예외 없이 돌아오지만 자식은 계속 돈다). agent-cli 는 ``SIGBREAK`` 를 정상 종료로 받는다.

이름은 `posix` 와 같고 함수의 인자 모양도 같다(`tests/test_osdep_parity.py` 가 지킨다). POSIX 전용 모듈(``fcntl``
등)은 import 하지 않는다. 잠금은 agent-cli 의 ``agent_cli/osdep/windows.py`` 의 ``try_lock`` 과 같은 방식이다.
"""

from __future__ import annotations

import ctypes
import msvcrt
import os
import signal
import subprocess
import sys
from ctypes import wintypes

#: 글자 입출력의 인코딩 — 다른 프로그램(agent-cli·흐름 엔진)의 출력과 남이 쓴 글. 두 프로그램 모두 진입점에서
#: `utf8_stdio` 를 불러 UTF-8 로 내므로 UTF-8 로 읽는다(로캘 cp949 로 읽으면 깨진다). agent-cli 의 값과 같다.
TEXT_ENCODING = "utf-8"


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
_OpenProcess = _kernel32.OpenProcess
_OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_OpenProcess.restype = wintypes.HANDLE
_GetExitCodeProcess = _kernel32.GetExitCodeProcess
_GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_GetExitCodeProcess.restype = wintypes.BOOL
_TerminateProcess = _kernel32.TerminateProcess
_TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
_TerminateProcess.restype = wintypes.BOOL
_CloseHandle = _kernel32.CloseHandle
_CloseHandle.argtypes = (wintypes.HANDLE,)
_CloseHandle.restype = wintypes.BOOL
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


_PROCESS_TERMINATE = 0x0001
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_STILL_ACTIVE = 259
_ERROR_ACCESS_DENIED = 5
_ERROR_INVALID_PARAMETER = 87


def pid_alive(pid: int) -> bool:
    """``pid`` 의 프로세스가 돌고 있는가. 종료 코드가 ``STILL_ACTIVE`` 면 돈다 — 끝난 프로세스도 누가 핸들을 쥐고
    있으면 열리고 종료 코드가 나온다(그때는 죽음). 없는 pid 는 열리지 않는다(87). 접근 거부(5)는 "있다" — POSIX 의
    ``PermissionError`` 와 같은 뜻. ``os.kill(pid, 0)`` 은 끝난 pid 에도 예외 없이 돌아와 쓸 수 없다(VM 실측)."""
    handle = _OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        if err == _ERROR_ACCESS_DENIED:
            return True
        if err == _ERROR_INVALID_PARAMETER:
            return False
        raise ctypes.WinError(err)
    try:
        code = wintypes.DWORD()
        if not _GetExitCodeProcess(handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value == _STILL_ACTIVE
    finally:
        _CloseHandle(handle)


def group_popen_kwargs() -> dict:
    """방·흐름 인스턴스를 자기 프로세스 묶음으로 띄우는 ``Popen`` 인자 — 새 콘솔 프로세스 그룹. 새 그룹은 콘솔의
    Ctrl+C 를 받지 않는다(POSIX 의 새 세션과 같은 성질). `terminate` 의 Ctrl+Break 는 그룹 번호(= 첫 프로세스의 pid)로 간다."""
    return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}


def terminate(pid: int) -> None:
    """끝내라는 요청(Ctrl+Break) — 받는 쪽의 `on_terminate` 처리기가 돈다. `group_popen_kwargs` 로 띄운 프로세스에
    보낸다. 없거나 끝난 pid 면 ``ProcessLookupError`` (POSIX 와 같은 예외 — 먼저 `pid_alive` 로 보고, 그 사이에 사라진
    pid 에 ``os.kill`` 이 올리는 ``OSError``(winerror 87)도 바꿔 올린다).

    새 그룹으로 띄우지 않은 pid 에 보내면 대상이 아니라 보낸 쪽(같은 콘솔의 이 프로세스)이 Ctrl+Break 를 받는다(VM 실측)."""
    if not pid_alive(pid):
        raise ProcessLookupError(pid)
    try:
        os.kill(pid, signal.CTRL_BREAK_EVENT)
    except OSError as e:
        if e.winerror == _ERROR_INVALID_PARAMETER:
            raise ProcessLookupError(pid) from e
        raise


def kill(pid: int) -> None:
    """강제로 끝낸다(``TerminateProcess``, 종료 코드 1 — ``Popen.kill`` 과 같다). 처리기는 돌지 않는다. 없거나 끝난 pid
    면 ``ProcessLookupError`` (`terminate` 와 같은 규칙 — 그 사이에 사라진 pid(87)도)."""
    if not pid_alive(pid):
        raise ProcessLookupError(pid)
    handle = _OpenProcess(_PROCESS_TERMINATE, False, pid)
    if not handle:
        err = ctypes.get_last_error()
        if err == _ERROR_INVALID_PARAMETER:  # 그 사이에 사라졌다
            raise ProcessLookupError(pid)
        raise ctypes.WinError(err)
    try:
        if not _TerminateProcess(handle, 1):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        _CloseHandle(handle)


def on_terminate(handler) -> None:
    """`terminate`(Ctrl+Break)를 받았을 때 돌 처리기를 건다. 처리기는 메인 스레드가 바이트코드로 돌아올 때 돈다."""
    signal.signal(signal.SIGBREAK, handler)


def console_note() -> str | None:
    """보드가 시작할 때 콘솔에 덧붙일 안내(사용자 표면 — 영어). 방·흐름 인스턴스가 보드의 콘솔에 붙어 있다는 것, POSIX
    와 달라지는 동작이라 알린다. VM 실측: 콘솔 창을 닫으면 보드와 방이 몇 초 안에 함께 끝나고 방의 정리(``SIGBREAK``
    처리기)는 돌지 않는다. 문장은 여기 한 곳에만 둔다."""
    return (
        "Rooms and flows run attached to this console window. Closing the window "
        "ends them at once, skipping their shutdown; stop them from the board first."
    )


def utf8_stdio() -> None:
    """표준 입출력을 UTF-8 로 — 파일·파이프로 이어진 stdin·stdout·stderr 는 로캘(cp949 등)이라 "—"·한글이
    ``UnicodeEncodeError`` 를 낸다(흐름 엔진의 ``print`` 가 rc 1 로 끝났다 — VM 실측). ``reconfigure`` 가 있는 것만
    (테스트의 캡처 객체에는 없다), ``errors`` 는 그대로. agent-cli 의 ``utf8_stdio`` 와 같다."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")
