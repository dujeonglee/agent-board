"""osdep 의 프로세스 이름들이 실제 프로세스에 하는 일 (Windows 4단계 묶음 1) — 두 OS 에서 같은 시험이 돈다.

`group_popen_kwargs` 로 띄운 자식에 `terminate` 를 보내면 자식이 `on_terminate` 로 건 처리기가 돌고(표식 파일, 종료
코드 0), `kill` 은 처리기 없이 끝낸다. `pid_alive` 는 끝난 자식(부모가 핸들을 쥔 채 — POSIX 는 거둔 뒤)과 없는 pid
에 False, 끝난 pid 에 `terminate`·`kill` 은 ``ProcessLookupError``. `tests/windows.txt` 에 올라 Windows 에서도 돈다.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from agent_board import osdep

ROOT = Path(__file__).resolve().parent.parent
NEVER_USED_PID = 2_000_000_000

# 처리기를 건 뒤 armed 를 쓰고, 끝내라는 요청을 받으면 ended 를 쓰고 0 으로 끝난다. 기다림은 짧게 쪼갠다 —
# Windows 의 처리기는 메인 스레드가 바이트코드로 돌아올 때 돈다
CHILD = """
import sys, time
from pathlib import Path
from agent_board import osdep
here = Path(sys.argv[1])
def ended(*_):
    (here / "ended").write_text("yes", encoding="utf-8")
    sys.exit(0)
osdep.on_terminate(ended)
(here / "armed").write_text("yes", encoding="utf-8")
for _ in range(600):
    time.sleep(0.1)
sys.exit(3)
"""


def _child(tmp_path: Path) -> subprocess.Popen:
    proc = subprocess.Popen(
        [sys.executable, "-c", CHILD, str(tmp_path)],
        env={**os.environ, "PYTHONPATH": str(ROOT)},
        stdin=subprocess.DEVNULL,
        **osdep.group_popen_kwargs(),
    )
    deadline = time.monotonic() + 20
    while not (tmp_path / "armed").exists():
        assert proc.poll() is None, "the child ended before arming"
        assert time.monotonic() < deadline, "the child did not arm"
        time.sleep(0.05)
    return proc


@pytest.fixture
def child(tmp_path):
    proc = _child(tmp_path)
    yield proc
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=10)


def test_terminate_runs_the_handler_and_ends_with_0(tmp_path, child):
    assert osdep.pid_alive(child.pid)
    osdep.terminate(child.pid)
    assert child.wait(timeout=10) == 0
    assert (tmp_path / "ended").read_text(encoding="utf-8") == "yes"


def test_kill_ends_without_the_handler(tmp_path, child):
    osdep.kill(child.pid)
    assert child.wait(timeout=10) != 0
    assert not (tmp_path / "ended").exists()


def test_an_ended_child_is_not_alive_and_cannot_be_ended_again(child):
    osdep.kill(child.pid)
    child.wait(
        timeout=10
    )  # Windows 는 Popen 이 핸들을 아직 쥐고 있다 — 끝난 프로세스가 열린다
    assert osdep.pid_alive(child.pid) is False
    with pytest.raises(ProcessLookupError):
        osdep.terminate(child.pid)
    with pytest.raises(ProcessLookupError):
        osdep.kill(child.pid)


def test_a_missing_pid_is_not_alive_and_cannot_be_ended():
    assert osdep.pid_alive(NEVER_USED_PID) is False
    with pytest.raises(ProcessLookupError):
        osdep.terminate(NEVER_USED_PID)
    with pytest.raises(ProcessLookupError):
        osdep.kill(NEVER_USED_PID)


def test_this_process_is_alive():
    assert osdep.pid_alive(os.getpid()) is True
