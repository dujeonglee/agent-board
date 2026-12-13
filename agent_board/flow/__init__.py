"""agent_board.flow — 흐름 엔진(실험 기능, Python 3.11+). 아직 보드 화면에 나오지 않고 명령으로 띄운다.

- `python -m agent_board.flow <명령…>` 이 엔진 명령(방 안에서는 `forge`), `python -m agent_board.flow serve <이름>`
  이 흐름 인스턴스(배차·스크립트 판정·화면).
- 흐름 하나의 데이터는 `<보드 데이터 폴더>/flows/<이름>/` — `lab.toml`, `house-rules.md`, `flow/`(이 흐름이 도는
  정의: `flow.toml`, `roles/*.md`, `scripts/`), `state/`, `repo.git`, `work/`.
- 이 패키지의 `flows/<템플릿>/` 은 템플릿이다 — `forge init` 이 `lab.toml` 의 `flow` 가 가리키는 것을 `flow/` 로
  한 번 복사하고, 이미 있으면 덮어쓰지 않는다.
- 방의 환경 이름은 `agent_board.flow_env` (보드와 함께 쓴다).

엔진은 `tomllib`(3.11+)를 쓴다. 이 파일은 그것을 import 하지 않는다 — 입구(`__main__`)가 먼저 버전을 본다.
보드의 모듈은 이 패키지를 import 하지 않는다.
"""

from __future__ import annotations

MIN_PYTHON = (3, 11)


def python_problem(version: tuple[int, ...]) -> str | None:
    """이 파이썬으로 흐름 엔진을 돌릴 수 없으면 그 까닭 한 문장(없으면 None)."""
    if tuple(version[:2]) >= MIN_PYTHON:
        return None
    have = ".".join(str(v) for v in version[:2])
    return f"Flows need Python 3.11 or newer; this is Python {have}."
