"""흐름 엔진의 입구와 보드의 경계 — 모든 파이썬(3.10 포함)에서 돈다.

엔진은 Python 3.11+ 의 `tomllib` 를 쓴다. 3.10 에서는 입구가 한 문장으로 끝나야 하고, 보드는 엔진 패키지를
import 하지 않아 3.10 에서도 그대로 돈다."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from agent_board.flow_env import python_problem

SENTENCE_310 = "Flows need Python 3.11 or newer; this is Python 3.10."
# 하위 프로세스는 설치된 agent_board 가 아니라 시험하는 이 트리를 import 한다
TREE_ENV = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}


def test_python_problem_by_version() -> None:
    assert python_problem((3, 10)) == SENTENCE_310
    assert python_problem((3, 10, 14, "final", 0)) == SENTENCE_310
    assert python_problem((3, 11)) is None
    assert python_problem((3, 12, 1)) is None


def test_the_entry_checks_the_version_first(tmp_path) -> None:
    env = {k: v for k, v in TREE_ENV.items() if k != "AGENT_BOARD_FLOWS"}
    out = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", "status"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    problem = python_problem(sys.version_info)
    if problem:  # 3.10: 한 문장, traceback 없음
        assert (out.returncode, out.stderr.strip()) == (1, problem)
    else:  # 3.11+: 엔진까지 들어가 흐름 데이터의 뿌리가 없다고 말한다
        assert out.returncode == 2 and "AGENT_BOARD_FLOWS is not set" in out.stderr


def test_the_board_does_not_import_the_flow_engine() -> None:
    probe = "import sys, agent_board.app; print(sorted(m for m in sys.modules if m.startswith('agent_board.flow.') or m == 'agent_board.flow'))"
    out = subprocess.run(
        [sys.executable, "-c", probe],
        env=TREE_ENV,
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == "[]"
