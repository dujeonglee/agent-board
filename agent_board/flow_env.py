"""흐름의 방의 환경 (v1.51.0, 실험 기능) — 보드와 흐름 엔진(`agent_board.flow`)이 함께 쓰는 이름.

보드는 흐름의 방(글에 `flow` 소속이 있는 방)을 띄울 때 환경에 흐름 이름·역할·건 번호, 흐름 데이터의 뿌리,
`forge` 폴더를 넣는다. 엔진은 같은 이름에서 읽는다. 보드는 엔진 패키지를 import 하지 않는다 — 엔진은
Python 3.11+ 를 쓰고 보드는 3.10 에서도 돈다.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

MIN_PYTHON = (3, 11)  # 흐름 엔진은 tomllib 를 쓴다
FLOWS_ENV = (
    "AGENT_BOARD_FLOWS"  # 흐름 데이터의 뿌리(절대 경로) — 보드는 `<data_dir>/flows`
)
FLOW_ENV = "FORGE_FLOW"  # 흐름의 이름 — `<뿌리>/<이름>/`
ROLE_ENV = "FORGE_ROLE"
CASE_ENV = "FORGE_CASE"
DRAFT_ENV = (
    "FORGE_DRAFT"  # 흐름을 만드는 방의 초안 폴더 — `forge draft-set` 이 고친다(v1.57.0)
)


def python_problem(version: tuple[int, ...]) -> str | None:
    """이 파이썬으로 흐름 엔진을 돌릴 수 없으면 그 까닭 한 문장(없으면 None)."""
    if tuple(version[:2]) >= MIN_PYTHON:
        return None
    have = ".".join(str(v) for v in version[:2])
    return f"Flows need Python 3.11 or newer; this is Python {have}."


# 흐름·단계·역할의 이름 — 폴더와 파일 이름이 된다(`flows/<흐름>/`, `flow/roles/<역할>.md`). 초안은 방의 작업 폴더
# 안이라 방이 steps.json 을 직접 쓸 수 있다 — 보드와 초안 모듈이 이 하나로 본다
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")


def name_problem(what: str, name) -> str | None:
    """이름 규칙에 맞지 않으면 그 문장(없으면 None) — ``what`` 은 "flow name"·"step name"·"role"."""
    if isinstance(name, str) and NAME.fullmatch(name):
        return None
    return (
        f"The {what} {name!r} is not allowed: use lowercase letters, digits and dashes "
        "(up to 40, starting with a letter or digit)"
    )


def seed_git_env() -> dict:
    """원본(seed)에 닿는 git 의 환경 — 초안 검사의 `ls-remote` 와 Create 의 clone 이 같은 것을 쓴다.

    입력을 기다리지 않는다(비밀번호를 묻는 대신 실패). ssh 는 건드리지 않는다 — 사용자의 `core.sshCommand`·
    `~/.ssh/config` 를 그대로 쓴다(환경 변수로 덮으면 그 설정보다 앞서 버린다)."""
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0"}


def write_forge(bin_dir: Path) -> Path:
    """`forge` 실행 파일 하나만 든 폴더 — 보드를 돌리는 파이썬으로 `-m agent_board.flow` 를 그대로 부른다."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    forge = bin_dir / "forge"
    text = f'#!/bin/sh\nexec "{sys.executable}" -m agent_board.flow "$@"\n'
    if not forge.is_file() or forge.read_text() != text:
        forge.write_text(text)
    forge.chmod(0o755)
    return bin_dir


def forge_path(bin_dir: Path) -> str:
    """`forge` 폴더를 맨 앞에 둔 PATH — 흐름의 방과 흐름을 만드는 방이 같은 `forge` 를 받는다."""
    return f"{write_forge(bin_dir)}{os.pathsep}{os.environ.get('PATH', '')}"


def room_env(flows_root: Path, bin_dir: Path, flow: dict) -> dict:
    """흐름의 방이 뜰 때의 환경 — 보드의 환경에 흐름 이름·역할·건 번호, 데이터의 뿌리, `forge` 폴더를 더한다."""
    return {
        **os.environ,
        FLOWS_ENV: str(flows_root),
        FLOW_ENV: flow["name"],
        ROLE_ENV: flow["role"],
        CASE_ENV: str(flow["case"]),
        "PATH": forge_path(bin_dir),
    }


def draft_env(bin_dir: Path, draft: Path) -> dict:
    """흐름을 만드는 방이 뜰 때의 환경 — 보드의 환경에 초안 폴더(`forge draft-set` 이 고친다)와 `forge` 폴더를 더한다."""
    return {**os.environ, DRAFT_ENV: str(draft), "PATH": forge_path(bin_dir)}
