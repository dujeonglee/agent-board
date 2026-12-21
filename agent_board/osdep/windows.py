"""Windows 구현 — 글자 입출력의 인코딩(`TEXT_ENCODING`)·표준 입출력(`utf8_stdio`), 파일 잠금(`try_lock`), 시작 안내(`console_note`), 프로세스(`pid_alive`·`group_popen_kwargs`·`terminate`·`kill`·`on_terminate`·`spawned`), 폴더 지우기·바꿔 넣기·듣는
소켓(`remove_tree`·`replace`·`prepare_listener`), 링크(`is_link`·`read_link`·`copy_link`·`copy_tree`).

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
import shutil
import signal
import socket
import stat
import subprocess
import sys
import time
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


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = (
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    )


_CreateToolhelp32Snapshot = _kernel32.CreateToolhelp32Snapshot
_CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
_CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_Process32FirstW = _kernel32.Process32FirstW
_Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
_Process32FirstW.restype = wintypes.BOOL
_Process32NextW = _kernel32.Process32NextW
_Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
_Process32NextW.restype = wintypes.BOOL
_GetProcessTimes = _kernel32.GetProcessTimes
_GetProcessTimes.argtypes = (wintypes.HANDLE,) + (
    ctypes.POINTER(wintypes.FILETIME),
) * 4
_GetProcessTimes.restype = wintypes.BOOL
_TH32CS_SNAPPROCESS = 0x2
_INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value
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

    Ctrl+Break 는 그룹 번호(= 그룹 우두머리의 pid)로 간다. ``pid`` 는 자식이 스스로 적은 진짜 pid 라 venv 런처를 거쳐
    떴으면 우두머리가 아니다 — 그 pid 에 보내면 대상이 아니라 보낸 쪽(같은 콘솔의 이 프로세스)이 받는다(VM 실측, v1.61.2
    의 결함). 그래서 `_leader` 로 우두머리를 찾아 그쪽으로 보낸다 — 런처가 받으면 진짜 프로세스의 처리기가 돈다."""
    if not pid_alive(pid):
        raise ProcessLookupError(pid)
    try:
        os.kill(_leader(pid), signal.CTRL_BREAK_EVENT)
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


def on_terminate(handler):
    """`terminate`(Ctrl+Break)를 받았을 때 돌 처리기를 건다 — 이전 처리기를 돌려준다. 처리기는 메인 스레드가
    바이트코드로 돌아올 때 돈다."""
    return signal.signal(signal.SIGBREAK, handler)


def spawned(popen_pid: int, pid: int) -> bool:
    """``pid``(자식이 스스로 적은 자기 pid — web.json·serve.json)가 우리가 띄운 ``popen_pid`` 의 것인가 — ``pid`` 의
    그룹 우두머리가 ``popen_pid`` 면. venv 의 ``python.exe``·``agent-cli.exe`` 는 런처라 진짜 프로세스를 자식으로
    띄우므로 둘이 다르다(VM 실측). 런처가 없으면 우두머리가 ``pid`` 자신이다."""
    return _leader(pid) == popen_pid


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


def _parents() -> dict[int, int]:
    """지금 도는 프로세스마다 pid → 부모 pid (``CreateToolhelp32Snapshot``)."""
    snap = _CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if snap == _INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _PROCESSENTRY32W(dwSize=ctypes.sizeof(_PROCESSENTRY32W))
        out: dict[int, int] = {}
        ok = _Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            out[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = _Process32NextW(snap, ctypes.byref(entry))
        return out
    finally:
        _CloseHandle(snap)


def _born(pid: int) -> int | None:
    """프로세스가 만들어진 시각(FILETIME 의 정수) — 열 수 없으면 None."""
    handle = _OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if not _GetProcessTimes(handle, *(ctypes.byref(t) for t in times)):
            return None
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        _CloseHandle(handle)


def _leader(pid: int) -> int:
    """``pid`` 의 그룹 우두머리 — 부모를 거슬러 오른다. 부모가 없거나(표에 없다 — 띄운 쪽이 끝났다), 이 프로세스
    자신이거나, 자식보다 늦게 만들어졌으면(pid 재사용) 멈춘다. 거기까지 올라간 pid 가 우두머리다 — venv 런처가
    띄운 진짜 프로세스면 런처, 런처가 없으면 ``pid`` 자신(VM 실측: 직접 띄운 경우와 띄운 쪽이 끝난 뒤 둘 다)."""
    parents = _parents()
    me = os.getpid()
    while True:
        parent = parents.get(pid, 0)
        if not parent or parent == me or parent not in parents:
            return pid
        born_parent, born_child = _born(parent), _born(pid)
        if born_parent is None or born_child is None or born_parent > born_child:
            return pid
        pid = parent


#: 지우기·바꿔 넣기를 다시 해 보는 횟수와 간격(초). Windows 는 다른 프로세스가 연 파일·작업 폴더(cwd)를 지우거나
#: 덮지 못한다(``PermissionError`` — WinError 5·32). 방·흐름 인스턴스를 멈춘 직후에는 venv 런처(``agent-cli.exe``·
#: ``python.exe``)가 진짜 프로세스보다 조금 늦게 끝나며 작업 폴더를 cwd 로 쥐고 있다 — 그 찰나가 지나가기를 기다린다.
_REPLACE_TRIES = 20
_REPLACE_WAIT = 0.02
_REMOVE_TRIES = 20
_REMOVE_WAIT = 0.1


def _long_path(path: str | os.PathLike) -> str:
    """``\\\\?\\`` 접두가 붙은 절대 경로 — 이름을 장치·끝의 점으로 풀지 않고 그대로, 260자를 넘어도 연다. UNC 는
    ``\\\\?\\UNC\\``. ``os.path.abspath`` 는 쓰지 않는다(Win32 의 풀이가 ``…\\NUL`` 을 장치로 바꾼다 — agent-cli VM 실측).
    agent-cli ``osdep/windows.py`` 의 ``_long_path`` 와 같다."""
    full = os.fspath(path)
    if full.startswith("\\\\?\\"):
        return full
    if not os.path.isabs(full):
        full = os.path.join(os.getcwd(), full)
    full = os.path.normpath(full)
    if full.startswith("\\\\"):
        return "\\\\?\\UNC\\" + full[2:]
    return "\\\\?\\" + full


def remove_tree(path: str | os.PathLike) -> None:
    """폴더를 통째로 — 지울 수 있는 만큼 지우고 오류는 삼킨다(못 지운 것은 남는다 — POSIX 와 같은 약속). 그 전에 두
    가지를 더 한다: 읽기 전용 파일(Git for Windows 의 ``.git/objects``)은 Windows 에서 지울 수 없어 ``PermissionError``
    면 남은 트리의 읽기 전용 표시를 지우고, 다른 프로세스가 쥔 파일·폴더면 짧게 기다렸다 다시 한다(`_REMOVE_TRIES`).
    경로는 ``\\\\?\\`` 접두로 연다(agent-cli 의 ``remove_tree`` 와 같은 방식 — 그쪽은 오류를 올린다)."""
    target = _long_path(path)
    for _ in range(_REMOVE_TRIES):
        try:
            shutil.rmtree(target)
            return
        except FileNotFoundError:
            return
        except PermissionError:
            for root, dirs, files in os.walk(target):
                for name in dirs + files:
                    try:  # 그 사이에 사라졌거나 못 바꾸면 그 하나는 넘어간다 — 오류를 삼키는 약속 안
                        os.chmod(os.path.join(root, name), stat.S_IREAD | stat.S_IWRITE)
                    except OSError:
                        pass
            time.sleep(_REMOVE_WAIT)
        except OSError:
            break
    shutil.rmtree(target, ignore_errors=True)


def replace(src: str | os.PathLike, dst: str | os.PathLike) -> None:
    """``src`` 를 ``dst`` 로 바꿔 넣는다(옮긴다) — ``PermissionError`` 면 짧게 기다렸다 다시, 끝까지 안 되면 그 예외를
    그대로. 다른 예외는 다시 하지 않는다(agent-cli 의 ``replace`` 와 같다). ``os.replace`` 는 ``dst`` 가 있는 파일이면
    덮는다 — Windows 의 ``os.rename`` 은 거절한다. 부르는 자리의 ``dst`` 는 덮을 파일이거나 아직 없는 이름이다."""
    for _ in range(_REPLACE_TRIES - 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(_REPLACE_WAIT)
    os.replace(src, dst)


def prepare_listener(sock: socket.socket) -> None:
    """바인드해 볼 소켓의 옵션 — ``SO_EXCLUSIVEADDRUSE``. Windows 의 ``SO_REUSEADDR`` 는 다른 프로세스가 듣는 포트에도
    바인드를 허락해, 빈 포트를 고르는 시험 바인드가 쓰는 중인 포트를 "비었다" 고 했다(agent-cli 실측). agent-cli 의
    ``prepare_listener`` 와 같다."""
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)


#: 링크로 치는 재분석 지점 — 심볼릭 링크(파일·폴더)와 정션(마운트 지점). OneDrive 자리표시자·중복 제거 같은 다른
#: 재분석 지점은 링크가 아니다(그 자리에 파일이 있다). agent-cli 의 ``_LINK_TAGS`` 와 같다.
_LINK_TAGS = frozenset(
    {0xA000000C, 0xA0000003}
)  # IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT
#: 링크를 만들 권한이 없다(개발자 모드도 관리자도 아닐 때)
_ERROR_PRIVILEGE_NOT_HELD = 1314


def is_link(path: str | os.PathLike) -> bool:
    """``path`` 자신이 다른 자리를 가리키는 링크인가 — 심볼릭 링크(파일·폴더)와 정션. 재분석 지점의 꼬리표로 가린다
    (``Path.is_symlink`` 는 정션에 거짓, ``Path.is_junction`` 은 3.12 부터). 가리키는 곳은 보지 않는다 — agent-cli 의
    ``is_link`` 와 같다."""
    try:
        st = os.lstat(_long_path(path))
    except OSError:
        return False
    return st.st_reparse_tag in _LINK_TAGS


def read_link(path: str | os.PathLike) -> str:
    """링크가 가리키는 곳의 글자 — ``os.readlink`` 가 절대 대상에 붙이는 ``\\\\?\\`` 접두(UNC 는 ``\\\\?\\UNC\\``)를
    떼어 만들 때 적은 글자로 돌려준다(VM 실측: 파일·폴더·끊긴 링크·정션 모두 붙고, 상대 대상은 그대로다)."""
    target = os.readlink(_long_path(path))
    if target.startswith("\\\\?\\UNC\\"):
        return "\\\\" + target[8:]
    if target.startswith("\\\\?\\"):
        return target[4:]
    return target


def copy_link(src: str | os.PathLike, dst: str | os.PathLike) -> None:
    """링크 ``src`` 를 ``dst`` 에 같은 대상 글자(`read_link`)로 다시 만든다 — 내용은 복사하지 않는다. 폴더를 가리키는
    링크는 폴더 링크로(``target_is_directory`` 없이 만들면 파일 링크가 되어 열리지 않는다 — VM 실측), 정션도 폴더 링크로
    만든다(규칙 하나: 링크는 심볼릭 링크로). 링크를 만들 권한이 없으면(WinError 1314) 그 링크의 이름을 담은 한 문장으로
    ``PermissionError`` 를 올린다 — 복제 작업이 그 문장으로 실패한다."""
    st = os.lstat(_long_path(src))
    folder = bool(st.st_file_attributes & stat.FILE_ATTRIBUTE_DIRECTORY)
    try:
        os.symlink(read_link(src), dst, target_is_directory=folder)
    except OSError as e:
        if e.winerror == _ERROR_PRIVILEGE_NOT_HELD:
            raise PermissionError(
                f"Could not copy the link {os.fspath(src)}: creating links on Windows "
                "needs Developer Mode or administrator rights."
            ) from e
        raise


def copy_tree(
    src: str | os.PathLike, dst: str | os.PathLike, *, ignore, copy_function
) -> None:
    """폴더를 통째로 복사한다 — 안의 링크(정션 포함)는 `copy_link` 로 다시 만들고 따라가지 않는다, 있는 폴더에 합친다.
    ``shutil.copytree(symlinks=True)`` 는 링크를 ``os.symlink(os.readlink(…))`` 로 만들어 Windows 에서 접두가 붙고 폴더
    링크가 파일 링크가 되며, 정션은 링크로 보지 않고 따라 들어가 내용을 복사한다 — 그래서 링크는 ``ignore`` 로 빼 두었다가
    복사가 끝난 뒤 `copy_link` 로 만든다."""
    links: list[str] = []

    def skip(folder: str, names: list[str]) -> set[str]:
        out = set(ignore(folder, names)) if ignore is not None else set()
        for name in names:
            path = os.path.join(folder, name)
            if name not in out and is_link(path):
                out.add(name)
                links.append(path)
        return out

    shutil.copytree(
        src,
        dst,
        symlinks=True,
        dirs_exist_ok=True,
        ignore=skip,
        copy_function=copy_function,
    )
    for link in links:
        copy_link(link, os.path.join(dst, os.path.relpath(link, src)))
