"""흐름 엔진의 입구와 보드의 경계.

보드는 흐름의 정의 판정(`agent_board.flow.definition`)과 화면의 생김새(`agent_board.flow.look`)(둘 다 부수효과
없음)만 import 한다. 엔진(`agent_board.flow.flow`)은 import 하는 순간 흐름을 읽으므로 보드는 불러오지 않는다."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# 하위 프로세스는 설치된 agent_board 가 아니라 시험하는 이 트리를 import 한다
TREE_ENV = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parent.parent)}


def test_the_entry_needs_the_flows_root(tmp_path) -> None:
    env = {k: v for k, v in TREE_ENV.items() if k != "AGENT_BOARD_FLOWS"}
    out = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", "status"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 2 and "AGENT_BOARD_FLOWS is not set" in out.stderr


def test_the_board_does_not_import_the_engine() -> None:
    probe = "import sys, agent_board.app; print(sorted(m for m in sys.modules if m.startswith('agent_board.flow.') or m == 'agent_board.flow'))"
    out = subprocess.run(
        [sys.executable, "-c", probe],
        env=TREE_ENV,
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.strip() == (
        "['agent_board.flow', 'agent_board.flow.bundle', 'agent_board.flow.definition', "
        "'agent_board.flow.ledger', 'agent_board.flow.look']"
    )
