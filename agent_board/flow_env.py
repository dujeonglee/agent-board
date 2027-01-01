"""흐름의 방의 환경(실험 기능) — 보드와 흐름 엔진(`agent_board.flow`)이 함께 쓰는 이름.

보드는 흐름의 방(글에 `flow` 소속이 있는 방)을 띄울 때 환경에 흐름 이름·단계·참가자·건 번호(`FLOW_NAME`·
`FLOW_STEP`·`FLOW_ENTRANT`·`FLOW_CASE`), 흐름 데이터의 뿌리(`AGENT_BOARD_FLOWS`), 흐름의 공용 폴더(`FLOW_SHARED`), PATH 맨 앞에 `flow` 명령의
폴더를 넣는다. 엔진은 같은 이름에서 읽는다. 글에 wiki 가 있으면 그 건의 메모 묶음의 이름(`AGENT_CLI_WIKI_BUNDLE`)도 넣는다.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

FLOWS_ENV = (
    "AGENT_BOARD_FLOWS"  # 흐름 데이터의 뿌리(절대 경로) — 보드는 `<data_dir>/flows`
)
CLI_ENV = "AGENT_BOARD_CLI"  # 보드가 쓰는 agent-cli — 흐름의 감사가 부른다
NAME_ENV = "FLOW_NAME"  # 흐름의 이름 — `<뿌리>/<이름>/`
STEP_ENV = "FLOW_STEP"  # 방이 일하는 단계의 이름, 사람을 대신하는 호출은 `human`
ENTRANT_ENV = (
    "FLOW_ENTRANT"  # 그 단계의 몇째 모델인가 — `A`·`B`…(`definition.entrants`)
)
CASE_ENV = "FLOW_CASE"
SHARED_ENV = "FLOW_SHARED"  # 흐름의 공용 폴더(절대 경로) — `<뿌리>/<이름>/shared`
SHARED_DIR = "shared"
BUNDLE_ENV = "AGENT_CLI_WIKI_BUNDLE"  # 그 건의 wiki 메모가 모이는 묶음의 이름(`flow.bundle`) — agent-cli 가 읽는다
PRESETS_DIR = ".presets"  # 사용자의 흐름 프리셋 — `<뿌리>/.presets/<이름>.json` (보드가 쓰고 흐름 화면이 본다)

# 흐름·단계의 이름 — 흐름의 이름은 폴더 이름이 된다(`flows/<흐름>/`). 보드와 엔진이 이 하나로 본다
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def rooms_prefix(flow: str) -> str:
    """이 흐름의 방의 브랜치는 모두 이것으로 시작한다."""
    return f"flow/{flow}-"


def write_command(bin_dir: Path) -> Path:
    """`flow` 실행 파일 하나만 든 폴더 — 보드를 돌리는 파이썬으로 `-m agent_board.flow` 를 그대로 부른다."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe = bin_dir / "flow"
    text = f'#!/bin/sh\nexec "{sys.executable}" -m agent_board.flow "$@"\n'
    if not exe.is_file() or exe.read_text(encoding="utf-8") != text:
        exe.write_text(text, encoding="utf-8", newline="\n")
    exe.chmod(0o755)
    return bin_dir


def room_env(flows_root: Path, bin_dir: Path, flow: dict) -> dict:
    """흐름의 방이 뜰 때의 환경 — 보드의 환경에 흐름 이름·단계·참가자·건 번호, 데이터의 뿌리, 공용 폴더, `flow` 명령의 폴더
    (PATH 맨 앞)를 더한다."""
    return {
        **os.environ,
        FLOWS_ENV: str(flows_root),
        NAME_ENV: flow["name"],
        STEP_ENV: flow["step"],
        ENTRANT_ENV: flow["entrant"],
        CASE_ENV: str(flow["case"]),
        SHARED_ENV: str(flows_root / flow["name"] / SHARED_DIR),
        "PATH": f"{write_command(bin_dir)}{os.pathsep}{os.environ.get('PATH', '')}",
    }
