"""흐름의 초안 — 보드 쪽 (v1.56.0, 실험 기능).

- **초안 = 흐름을 만드는 방의 작업 폴더 `ws/<방>/draft/`** (실제 흐름과 같은 모양). 보드는 초안을 저장하지 않는다 —
  `draft/steps.json` 이 있는 방이 초안이고, 목록의 초안 줄은 그 파일과 `draft/check.json` 에서 그린다.
- 초안을 다루는 일(템플릿에서 시작·검사·화면·편집·Create)은 엔진 패키지의 `agent_board.flow.draft` 가 한다.
  보드는 엔진 패키지를 import 하지 않으므로(3.10 에서도 돌아야 한다) 흐름 인스턴스와 같은 파이썬으로
  `python -m agent_board.flow draft <폴더> <동사>` 를 하위 프로세스로 부른다.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from agent_board.config import Config
from agent_board.flow_env import python_problem

TEMPLATES = (
    Path(__file__).resolve().parent / "flow" / "flows"
)  # 패키지의 흐름 템플릿(파일로만 본다)
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")  # 흐름 이름 — 흐름의 폴더 이름이 된다
DRAFT_TIMEOUT_S = 120  # 초안 동사 하나의 상한(검사의 원본 확인 60초를 품는다)


class DraftProblem(Exception):
    """초안을 다루지 못했다 — 글은 화면에 보이는 한 문장(영어)."""


def templates() -> list[str]:
    return sorted(d.name for d in TEMPLATES.iterdir() if (d / "flow.toml").is_file())


def folder_of(config: Config, post_id: str) -> Path:
    return config.workspace_for(post_id) / "draft"


def run(folder: Path, verb: str, given: dict | None = None) -> dict:
    """초안 동사 하나 → 그 JSON. 못 하면 :class:`DraftProblem`(엔진이 말한 문장)."""
    problem = python_problem(sys.version_info)
    if problem:
        raise DraftProblem(problem)
    try:
        out = subprocess.run(
            [sys.executable, "-m", "agent_board.flow", "draft", str(folder), verb],
            input=json.dumps(given) if given is not None else "",
            env=dict(os.environ),
            capture_output=True,
            text=True,
            timeout=DRAFT_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as e:
        raise DraftProblem(
            f"the draft {verb} took longer than {DRAFT_TIMEOUT_S} s"
        ) from e
    if out.returncode != 0:
        lines = [x.strip() for x in out.stderr.splitlines() if x.strip()]
        raise DraftProblem(lines[-1] if lines else f"the draft {verb} failed")
    return json.loads(out.stdout)


def rows(config: Config, posts) -> list[dict]:
    """목록의 초안 줄 — `draft/steps.json` 이 있는 방마다. 검사 결과는 `draft/check.json`(검사가 쓴 것)."""
    out = []
    for post in posts:
        folder = folder_of(config, post.post_id)
        try:
            draft = json.loads((folder / "steps.json").read_text())
        except (OSError, ValueError):
            continue
        try:
            checked = json.loads((folder / "check.json").read_text())
        except (OSError, ValueError):
            checked = {"ok": False, "said": "Not checked yet"}
        out.append(
            {
                "room": post.post_id,
                "room_title": post.topic,
                "name": draft["name"],
                "template": draft["template"],
                "ok": checked["ok"],
                "said": checked["said"],
                "url": f"/draft/{post.post_id}/",
                "create_url": f"/draft/{post.post_id}/create",
            }
        )
    return out
