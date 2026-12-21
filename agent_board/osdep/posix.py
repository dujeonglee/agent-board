"""POSIX 구현 — 옮겨 오기 전 자리의 문장 그대로다(동작이 같다)."""

from __future__ import annotations

import fcntl


def try_lock(fd: int) -> None:
    """비차단 배타 잠금. 다른 핸들이 쥐고 있으면 ``OSError`` 를 올린다. 핸들을 닫으면 풀린다."""
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
