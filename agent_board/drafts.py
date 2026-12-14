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
import shutil
import subprocess
import sys
from pathlib import Path

from agent_board.config import Config
from agent_board.flow_env import (
    CASE_ENV,
    FLOW_ENV,
    FLOWS_ENV,
    ROLE_ENV,
    name_problem,
    python_problem,
    seed_git_env,
)

GUIDE = (
    Path(__file__).resolve().parent / "flow" / "maker.md"
)  # 만드는 방의 안내 글(패키지의 것)
TEMPLATES = (
    Path(__file__).resolve().parent / "flow" / "flows"
)  # 패키지의 흐름 템플릿(파일로만 본다)
DRAFT_TIMEOUT_S = 120  # 초안 동사 하나의 상한(검사의 원본 확인 60초를 품는다)
INIT_TIMEOUT_S = 600  # Create 의 `forge init`(원본 clone) 상한


class DraftProblem(Exception):
    """초안을 다루지 못했다 — 글은 화면에 보이는 한 문장(영어)."""


def templates() -> list[str]:
    return sorted(d.name for d in TEMPLATES.iterdir() if (d / "flow.toml").is_file())


def folder_of(config: Config, post_id: str) -> Path:
    return config.workspace_for(post_id) / "draft"


def write_guide(config: Config, post_id: str) -> None:
    """만드는 방의 작업 폴더에 `MAKER.md` — 보드의 파일이라 늘 덮어쓴다(초안을 시작할 때와 Write 요청마다).
    판이 바뀌면 다음 요청부터 새 글이다. 요청 글은 그것을 읽으라고만 한다(흐름의 방의 ROLE.md 와 같은 모양)."""
    (config.workspace_for(post_id) / "MAKER.md").write_text(GUIDE.read_text())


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


def taken(config: Config, name: str) -> str | None:
    """그 이름으로 흐름을 만들 수 없으면 그 문장 — 이름 규칙(`flow_env.name_problem`) 또는 같은 이름의 흐름.
    새 초안·초안 줄·Create 가 이 하나로 읽는다(방이 steps.json 의 이름을 바꿀 수 있으니 Create 도 다시 본다).

    같은 이름의 흐름이 있으면 초안 줄은 그리지 않는다(Create 한 뒤의 초안 — 파일은 지우지 않는다)."""
    problem = name_problem("flow name", name)
    if problem:
        return problem
    if (config.flows_root / name).exists():
        return f"There is already a flow named {name}"
    return None


def rows(config: Config, posts) -> list[dict]:
    """목록의 초안 줄 — `draft/steps.json` 이 있는 방마다, 같은 이름의 흐름이 없는 것만.
    검사 결과는 `draft/check.json`(검사가 쓴 것)."""
    out = []
    for post in posts:
        folder = folder_of(config, post.post_id)
        try:
            draft = json.loads((folder / "steps.json").read_text())
        except (OSError, ValueError):
            continue
        if not name_problem("flow name", draft["name"]) and taken(
            config, draft["name"]
        ):
            continue  # 같은 이름의 흐름이 있다 — 규칙 밖의 이름은 검사의 문장으로 줄에 보인다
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


def create(config: Config, folder: Path) -> str:
    """초안을 흐름으로 — 검사하고, `flows/<이름>/` 에 lab.toml·house-rules.md·flow/ 를 복사하고 `forge init`(clone).

    흐름은 Stopped 로 생긴다(`state/started` 없음). 같은 이름은 거절. init 이 못 하면 막 만든 그 폴더 하나를
    치우고 그 문장으로 :class:`DraftProblem`. 흐름의 이름을 돌려준다."""
    got = run(folder, "check")
    if not got["ok"]:
        raise DraftProblem(got["said"])
    name = json.loads((folder / "steps.json").read_text())["name"]
    why = taken(config, name)
    if why:
        raise DraftProblem(why)
    dest = config.flows_root / name
    dest.mkdir(parents=True)
    try:
        shutil.copy2(folder / "lab.toml", dest / "lab.toml")
        shutil.copy2(folder / "house-rules.md", dest / "house-rules.md")
        shutil.copytree(folder / "flow", dest / "flow")
        env = {  # clone 은 검사의 ls-remote 와 같은 환경으로(한쪽만 되는 일이 없게)
            **seed_git_env(),
            FLOWS_ENV: str(config.flows_root),
            FLOW_ENV: name,
            ROLE_ENV: "",
            CASE_ENV: "",
        }
        out = subprocess.run(
            [sys.executable, "-m", "agent_board.flow", "init"],
            cwd=dest,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=INIT_TIMEOUT_S,
            check=False,
        )
        if out.returncode != 0:
            lines = [x.strip() for x in out.stderr.splitlines() if x.strip()]
            raise DraftProblem(
                lines[-1].removeprefix("forge: ") if lines else "forge init failed"
            )
    except subprocess.TimeoutExpired:
        shutil.rmtree(dest)  # 막 만든 그 폴더 하나
        raise DraftProblem(f"forge init took longer than {INIT_TIMEOUT_S} s") from None
    except DraftProblem:
        shutil.rmtree(dest)
        raise
    except OSError as e:
        shutil.rmtree(dest)
        raise DraftProblem(f"Could not copy the draft: {e}") from None
    return name
