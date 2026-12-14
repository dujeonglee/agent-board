"""흐름의 방의 환경 (v1.51.0, 실험 기능) — 보드와 흐름 엔진(`agent_board.flow`)이 함께 쓰는 이름.

보드는 흐름의 방(글에 `flow` 소속이 있는 방)을 띄울 때 환경에 흐름 이름·단계·건 번호, 흐름 데이터의 뿌리,
`forge` 폴더를 넣는다. 엔진은 같은 이름에서 읽는다.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

FLOWS_ENV = (
    "AGENT_BOARD_FLOWS"  # 흐름 데이터의 뿌리(절대 경로) — 보드는 `<data_dir>/flows`
)
FLOW_ENV = "FORGE_FLOW"  # 흐름의 이름 — `<뿌리>/<이름>/`
STEP_ENV = "FORGE_STEP"  # 방이 일하는 단계의 이름, 사람을 대신하는 호출은 `human`
CASE_ENV = "FORGE_CASE"

# 흐름·단계의 이름 — 흐름의 이름은 폴더 이름이 된다(`flows/<흐름>/`). 보드와 엔진이 이 하나로 본다
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def write_forge(bin_dir: Path) -> Path:
    """`forge` 실행 파일 하나만 든 폴더 — 보드를 돌리는 파이썬으로 `-m agent_board.flow` 를 그대로 부른다."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    forge = bin_dir / "forge"
    text = f'#!/bin/sh\nexec "{sys.executable}" -m agent_board.flow "$@"\n'
    if not forge.is_file() or forge.read_text() != text:
        forge.write_text(text)
    forge.chmod(0o755)
    return bin_dir


def room_env(flows_root: Path, bin_dir: Path, flow: dict) -> dict:
    """흐름의 방이 뜰 때의 환경 — 보드의 환경에 흐름 이름·단계·건 번호, 데이터의 뿌리, `forge` 폴더(PATH 맨 앞)를 더한다."""
    return {
        **os.environ,
        FLOWS_ENV: str(flows_root),
        FLOW_ENV: flow["name"],
        STEP_ENV: flow["step"],
        CASE_ENV: str(flow["case"]),
        "PATH": f"{write_forge(bin_dir)}{os.pathsep}{os.environ.get('PATH', '')}",
    }
