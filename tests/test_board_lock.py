"""보드 한 개 잠금(`acquire_singleton_lock`)이 모든 OS 에서 같게 동작한다 (Windows 4단계 — 지금 값 고정).

같은 데이터 폴더의 두 번째 보드는 거절되고, 거절당한 쪽은 잠긴 ``board.lock`` 에서 쥔 보드의 pid 를 읽는다
(``app.main`` 의 안내 문장). 쥔 쪽이 닫으면 다시 잡힌다. `tests/windows.txt` 에 올라 Windows 에서도 돈다.
"""

from __future__ import annotations

import os

from agent_board.app import acquire_singleton_lock


def test_second_board_is_refused_and_reads_the_holder_pid(tmp_path):
    fd = acquire_singleton_lock(tmp_path)
    try:
        assert acquire_singleton_lock(tmp_path) is None
        holder = (tmp_path / "board.lock").read_text(encoding="utf-8").strip()
        assert holder == str(os.getpid())
    finally:
        os.close(fd)


def test_closing_the_holder_releases_the_lock(tmp_path):
    os.close(acquire_singleton_lock(tmp_path))
    fd = acquire_singleton_lock(tmp_path)
    try:
        assert isinstance(fd, int)
    finally:
        os.close(fd)
