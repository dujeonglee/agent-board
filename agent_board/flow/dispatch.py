"""dispatch — 흐름 인스턴스(serve.py)가 보드와 엔진에 말하는 길.

- 보드: 방 목록(`GET /api/posts`), 방 만들기·준비(`new_room`), 깨우기·띄우기·지우기. 흐름의 방은 글에
  기록한 소속(`flow` = 이름·역할·건 번호)으로 찾는다 — 제목(`<이름> #<건> <역할>`)은 사람이 읽는 표시일 뿐이다.
- 엔진: `python -m agent_board.flow` 를 하위 프로세스로 부른다(엔진은 흐름·역할·건 번호를 환경 값에서 읽는다).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import tomllib

from agent_board.flow_env import CASE_ENV, FLOW_ENV, FLOWS_ENV, ROLE_ENV

WAKE = "Read ROLE.md and run one cycle."
READY_S = 30  # 새 방이 뜨기를 기다리는 상한


class RoomError(Exception):
    """방을 만들거나 준비하지 못했다 — 글은 그 까닭."""


def flow_dir(name: str) -> Path:
    return Path(os.environ[FLOWS_ENV]) / name


def lab_config(name: str) -> dict:
    return tomllib.loads((flow_dir(name) / "lab.toml").read_text())


def board(url: str, method: str, path: str, body: dict | None = None):
    """보드(`url`, 흐름의 `board`)에 한 번 묻는다. 닿지 않으면 OSError."""
    req = urllib.request.Request(
        url + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return json.loads(raw) if raw else None


def rooms(url: str, name: str) -> list[dict]:
    """이 흐름의 방 — 글의 `flow` 소속에서 `case`·`role` 을 꺼내 붙인다."""
    found = []
    for post in board(url, "GET", "/api/posts"):
        flow = post.get("flow")
        if flow and flow["name"] == name:
            found.append({**post, "case": flow["case"], "role": flow["role"]})
    return found


def forge_env(name: str, role: str = "", case: int | None = None) -> dict:
    case_text = "" if case is None else str(case)
    return {**os.environ, FLOW_ENV: name, ROLE_ENV: role, CASE_ENV: case_text}


def forge_cmd(*args: str) -> list[str]:
    return [sys.executable, "-m", "agent_board.flow", *args]


def forge(
    name: str,
    *args: str,
    role: str = "",
    case: int | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess:
    """엔진 명령 하나 — 기본은 흐름의 데이터 폴더에서."""
    return subprocess.run(
        forge_cmd(*args),
        env=forge_env(name, role, case),
        cwd=cwd or flow_dir(name),
        capture_output=True,
        text=True,
        check=False,
    )


def new_room(url: str, name: str, role: str, case: int) -> str:
    """흐름의 방 하나를 만들고 준비해 띄운다 → 글 id. 서버·모델·사고는 엔진이 `[rooms]` 에서 찾는다.

    준비: 방 폴더에 `ROLE.md`(`forge role-text`)와 `repo/`(`forge setup`), `tmp/`. 방은 준비될 때까지
    기다린다. 못 하면 `RoomError`."""
    settings = forge(name, "room-settings", role=role)
    if settings.returncode != 0:
        raise RoomError(settings.stderr.strip().removeprefix("forge: "))
    endpoint, model, thinking = settings.stdout.split()
    post = board(
        url,
        "POST",
        "/api/posts",
        {
            "topic": f"{name} #{case} {role}",
            "knobs": {"model": model, "auto_approve": True, "thinking": thinking},
            "endpoint": endpoint,
            "flow": {"name": name, "role": role, "case": case},
        },
    )
    post_id, ws = post["post_id"], Path(post["workspace"])
    (ws / "tmp").mkdir(parents=True, exist_ok=True)
    text = forge(name, "role-text", role=role, case=case, cwd=ws)
    setup = forge(name, "setup", role=role, case=case, cwd=ws)
    for step in (text, setup):
        if step.returncode != 0:
            raise RoomError(step.stderr.strip().removeprefix("forge: "))
    (ws / "ROLE.md").write_text(text.stdout)
    board(url, "POST", f"/api/posts/{post_id}/open")
    deadline = time.monotonic() + READY_S
    while time.monotonic() < deadline:
        try:
            if board(url, "GET", f"/s/{post_id}/api/health").get("busy") is False:
                return post_id
        except OSError:
            pass  # 아직 뜨는 중
        time.sleep(1)
    raise RoomError(f"the room {post_id} did not become ready in {READY_S}s")
