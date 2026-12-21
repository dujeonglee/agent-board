"""자식이 스스로 적은 pid 로 멈추기·판정하기 (Windows 4단계 v1.61.4) — 두 OS 에서 같은 시험이 돈다.

방(web.json)과 흐름 인스턴스(serve.json)는 자기 pid 를 적고, 보드는 그 pid 로 멈추고 "내가 띄운 것인가" 를 본다.
Windows 의 venv ``python.exe``·``agent-cli.exe`` 는 런처라 진짜 프로세스를 자식으로 띄운다 — ``Popen.pid``(런처, 그룹
우두머리)와 적힌 pid 가 다르다. 묶음 1 의 시험은 ``Popen.pid`` 로만 보내서 이것을 못 봤다. 여기서는 ``sys.executable``
(venv 면 런처)로 띄운 자식이 적은 pid 로 보내고, 보낸 쪽에도 처리기를 걸어 보낸 쪽이 받지 않았는지 본다.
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
ENV = {**os.environ, "PYTHONPATH": str(ROOT)}

# 처리기를 걸고 자기 pid 를 적는다. 끝내라는 요청을 받으면 ended 를 쓰고 0 으로 끝난다
CHILD = """
import os, sys, time
from pathlib import Path
from agent_board import osdep
here = Path(sys.argv[1])
def ended(*_):
    (here / "ended").write_text("yes", encoding="utf-8")
    sys.exit(0)
osdep.on_terminate(ended)
(here / "pid.part").write_text(str(os.getpid()), encoding="utf-8")
(here / "pid.part").replace(here / "pid")
for _ in range(600):
    time.sleep(0.1)
sys.exit(3)
"""

# "옛 보드" — 방을 띄우고 곧 끝난다(보드가 다시 뜬 뒤 남은 방을 멈추는 경우)
MIDDLE = """
import subprocess, sys
from agent_board import osdep
subprocess.Popen([sys.executable, "-c", sys.argv[1], sys.argv[2]], stdin=subprocess.DEVNULL, **osdep.group_popen_kwargs())
"""


def _written_pid(here: Path) -> int:
    deadline = time.monotonic() + 20
    while not (here / "pid").exists():
        assert time.monotonic() < deadline, "the child did not write its pid"
        time.sleep(0.05)
    return int((here / "pid").read_text(encoding="utf-8"))


def _gone(pid: int) -> bool:
    deadline = time.monotonic() + 10
    while osdep.pid_alive(pid):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


@pytest.fixture
def sender():
    """보낸 쪽(이 시험 프로세스)의 처리기 — 끝내라는 요청이 잘못 오면 적는다."""
    got: list[str] = []
    before = osdep.on_terminate(lambda *_: got.append("sender got it"))
    yield got
    osdep.on_terminate(before)


@pytest.fixture
def child(tmp_path):
    proc = subprocess.Popen(
        [sys.executable, "-c", CHILD, str(tmp_path)],
        env=ENV,
        stdin=subprocess.DEVNULL,
        **osdep.group_popen_kwargs(),
    )
    real = _written_pid(tmp_path)
    yield proc, real
    if osdep.pid_alive(real):
        osdep.kill(real)
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=10)


def test_spawned_knows_the_pid_the_child_wrote(child):
    proc, real = child
    assert osdep.spawned(proc.pid, real)
    assert not osdep.spawned(os.getpid(), real)


def test_terminate_by_the_written_pid_runs_the_handler_not_the_senders(
    tmp_path, sender, child
):
    proc, real = child
    osdep.terminate(real)
    assert proc.wait(timeout=10) == 0
    assert (tmp_path / "ended").read_text(encoding="utf-8") == "yes"
    time.sleep(0.5)  # 잘못 갔다면 보낸 쪽의 처리기가 돌 틈
    assert sender == []


def test_kill_by_the_written_pid_ends_the_whole_chain(tmp_path, child):
    proc, real = child
    osdep.kill(real)
    proc.wait(timeout=10)  # 띄운 것(Windows venv 면 런처)도 끝난다
    assert _gone(real)
    assert not (tmp_path / "ended").exists()


def test_terminate_reaches_a_child_whose_spawner_has_ended(tmp_path, sender):
    subprocess.run(
        [sys.executable, "-c", MIDDLE, CHILD, str(tmp_path)],
        env=ENV,
        stdin=subprocess.DEVNULL,
        check=True,
        timeout=30,
    )
    real = _written_pid(tmp_path)
    try:
        osdep.terminate(real)
        assert _gone(real)
        assert (tmp_path / "ended").read_text(encoding="utf-8") == "yes"
        time.sleep(0.5)
        assert sender == []
    finally:
        if osdep.pid_alive(real):
            osdep.kill(real)
