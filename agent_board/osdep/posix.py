"""POSIX 구현 — 옮겨 오기 전 자리의 문장 그대로다(동작이 같다)."""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import socket
import subprocess

#: 글자 입출력의 인코딩 — 다른 프로그램(agent-cli·흐름 엔진)의 출력과 남이 쓴 글을 읽고, 그것과 짝인 글을 쓸 때 넘긴다.
#: POSIX 는 None(정하지 않는다 = 로캘의 인코딩 — 옮겨 오기 전과 같다). agent-cli 의 ``osdep.TEXT_ENCODING`` 과 같은 값.
TEXT_ENCODING = None


def try_lock(fd: int) -> None:
    """비차단 배타 잠금. 다른 핸들이 쥐고 있으면 ``OSError`` 를 올린다. 핸들을 닫으면 풀린다."""
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def pid_alive(pid: int) -> bool:
    """Whether a process with ``pid`` is actually running.

    signal-0 프로브 + **좀비 판정** (v1.18.0): 인스턴스가 크래시/외부
    kill 로 죽으면 부모(board)가 wait 하지 않아 좀비로 잔존하는데,
    ``os.kill(pid, 0)`` 은 좀비도 성공한다 — 그러면 death edge 가 영영
    안 떠 caddy 모드의 죽은 라우트가 502 로 고착된다(board-proxy 는
    lazy revive 라 무증상). 좀비면 죽은 것으로 판정하고, 우리 자식이면
    reap 까지 해 프로세스 테이블에서 치운다. (옛 자리: ``instances.pid_alive``)"""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        ).stdout.strip()
    except Exception:
        return True  # ps 실패 — 보수적으로 살아있다고 본다
    if out.startswith("Z"):
        try:
            os.waitpid(pid, os.WNOHANG)  # 우리 자식이면 reap (아니면 ECHILD)
        except (ChildProcessError, OSError):
            pass
        return False
    return bool(out)  # 빈 출력 = ps 가 못 찾음 (경계: kill 직후)


def group_popen_kwargs() -> dict:
    """방·흐름 인스턴스를 자기 프로세스 묶음으로 띄우는 ``Popen`` 인자 — 보드의 Ctrl+C 가 닿지 않는다.
    (옛 자리: ``instances.spawn``·``flows.spawn`` 의 ``start_new_session=True``)"""
    return {"start_new_session": True}


def terminate(pid: int) -> None:
    """끝내라는 요청 — 받는 쪽의 `on_terminate` 처리기가 돈다. 없는 pid 면 ``ProcessLookupError``.
    (옛 자리: ``instances.stop_instance``·``flows.end`` 의 ``os.kill(pid, signal.SIGTERM)``)"""
    os.kill(pid, signal.SIGTERM)


def kill(pid: int) -> None:
    """강제로 끝낸다 — 처리기는 돌지 않는다. 없는 pid 면 ``ProcessLookupError``.
    (옛 자리: ``instances.stop_instance`` 의 ``os.kill(pid, signal.SIGKILL)``)"""
    os.kill(pid, signal.SIGKILL)


def on_terminate(handler):
    """`terminate` 를 받았을 때 돌 처리기를 건다 — 이전 처리기를 돌려준다. (옛 자리: ``flow/serve.py`` 의
    ``signal.signal(signal.SIGTERM, …)``)"""
    return signal.signal(signal.SIGTERM, handler)


def spawned(popen_pid: int, pid: int) -> bool:
    """``pid``(자식이 스스로 적은 자기 pid — web.json·serve.json)가 우리가 띄운 ``popen_pid`` 의 것인가.
    (옛 자리: ``flows.spawn``·``instances.discover_session_id_by_pid`` 의 ``==``)"""
    return popen_pid == pid


def console_note() -> str | None:
    """보드가 시작할 때 콘솔에 덧붙일 안내 — POSIX 는 없다(방·흐름 인스턴스는 자기 세션이라 콘솔과 무관하다)."""
    return None


def utf8_stdio() -> None:
    """표준 입출력을 UTF-8 로 — POSIX 는 아무것도 하지 않는다(로캘을 그대로 쓴다)."""


def remove_tree(path: str | os.PathLike) -> None:
    """폴더를 통째로 — 지울 수 있는 만큼 지우고 오류는 삼킨다(못 지운 것은 남는다). (옛 자리: ``app.py`` 의 글 지우기·복제
    되돌리기, ``drafts.py`` 의 초안 버리기·임시 폴더의 ``shutil.rmtree(…, ignore_errors=True)``)"""
    shutil.rmtree(path, ignore_errors=True)


def replace(src: str | os.PathLike, dst: str | os.PathLike) -> None:
    """``src`` 를 ``dst`` 로 바꿔 넣는다(옮긴다) — 한 번, 실패하면 그 예외를 그대로. POSIX 의 ``os.replace`` 와
    ``os.rename``(``Path.replace``·``Path.rename``)은 같은 ``rename(2)`` 다. (옛 자리: ``admin``·``session_schedules`` 의
    ``os.replace``, ``drafts``·``flow_modify`` 의 ``Path.replace``, ``flows``·``presets``·``clone`` 의 ``Path.rename``)"""
    os.replace(src, dst)


def prepare_listener(sock: socket.socket) -> None:
    """바인드해 볼 소켓의 옵션 — ``SO_REUSEADDR``: TIME_WAIT 에 남은 포트를 다시 잡는다(누가 듣고 있는 포트는 OS 가
    거절한다). (옛 자리: ``app.pick_board_port``·``instances.pick_free_port`` 의 ``setsockopt``)"""
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)


def is_link(path: str | os.PathLike) -> bool:
    """``path`` 자신이 다른 자리를 가리키는 링크인가(가리키는 곳은 보지 않는다 — 깨진 링크도 참). POSIX 는 심볼릭 링크.
    (옛 자리: ``clone.py`` 의 ``Path.is_symlink``) agent-cli 의 ``is_link`` 와 같다."""
    return os.path.islink(path)


def read_link(path: str | os.PathLike) -> str:
    """링크가 가리키는 곳의 글자 — 만들 때 적은 그대로. (옛 자리: ``clone.list_tree`` 의 ``os.readlink``)"""
    return os.readlink(path)


def copy_link(src: str | os.PathLike, dst: str | os.PathLike) -> None:
    """링크 ``src`` 를 ``dst`` 에 같은 대상 글자로 다시 만든다 — 내용은 복사하지 않는다. (옛 자리: ``clone._copy_link`` 의
    ``os.symlink(os.readlink(s), d)``)"""
    os.symlink(os.readlink(src), dst)


def copy_tree(
    src: str | os.PathLike, dst: str | os.PathLike, *, ignore, copy_function
) -> None:
    """폴더를 통째로 복사한다 — 안의 링크는 링크로 다시 만들고 따라가지 않는다, 있는 폴더에 합친다. (옛 자리:
    ``clone.clone_paths`` 의 ``shutil.copytree(symlinks=True, dirs_exist_ok=True)``)"""
    shutil.copytree(
        src,
        dst,
        symlinks=True,
        dirs_exist_ok=True,
        ignore=ignore,
        copy_function=copy_function,
    )
