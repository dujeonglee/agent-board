"""dispatch — 흐름 인스턴스(serve.py)가 보드와 엔진에 말하는 길.

- 보드: 방 목록(`GET /api/posts`), 방 만들기·준비(`new_room`), 깨우기·띄우기·지우기. 흐름의 방은 글에
  기록한 소속(`flow` = 이름·단계·건 번호)으로 찾는다 — 제목(`<이름> #<건> <단계>`)은 사람이 읽는 표시일 뿐이다.
- 엔진: `python -m agent_board.flow` 를 하위 프로세스로 부른다(엔진은 흐름·단계·건 번호를 환경 값에서 읽는다).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from agent_board.flow_env import CASE_ENV, FLOWS_ENV, NAME_ENV, SHARED_DIR, STEP_ENV

WAKE = "Read STEP.md and run one cycle."
READY_S = 30  # 새 방이 뜨기를 기다리는 상한


class BoardRefused(OSError):
    """보드가 답했지만 거절했다(4xx·5xx) — 글은 보드가 말한 까닭(`detail` 의 글, 사유 dict 면 그 `message`), 없으면
    `HTTP <코드>`.

    urllib 의 HTTPError 처럼 OSError 라 "보드와 말하지 못했다" 를 받는 곳은 그대로 받는다. 바퀴의 문장만 이것을
    먼저 잡아 "닿지 않는다" 와 가른다."""


class RoomError(Exception):
    """방을 만들거나 준비하지 못했다 — 글은 그 까닭."""


def flow_dir(name: str) -> Path:
    return Path(os.environ[FLOWS_ENV]) / name


def board(url: str, method: str, path: str, body: dict | None = None):
    """보드(`url`, 흐름의 `board`)에 한 번 묻는다. 거절하면 `BoardRefused`, 닿지 않으면 OSError."""
    req = urllib.request.Request(
        url + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read() or b"null")["detail"]
        except (ValueError, TypeError, KeyError):
            detail = None
        if isinstance(
            detail, dict
        ):  # 사유 dict — 보드가 함께 준 사람의 문장(app.refusal_detail)
            detail = detail.get("message")
        raise BoardRefused(str(detail) if detail else f"HTTP {e.code}") from None
    return json.loads(raw) if raw else None


def rooms(url: str, name: str) -> list[dict]:
    """이 흐름의 방 — 글의 `flow` 소속에서 `case`·`step` 을 꺼내 붙인다."""
    found = []
    for post in board(url, "GET", "/api/posts"):
        flow = post.get("flow")
        if flow and flow["name"] == name:
            found.append({**post, "case": flow["case"], "step": flow["step"]})
    return found


def command(
    name: str,
    *args: str,
    step: str = "",
    case: int | None = None,
) -> subprocess.CompletedProcess:
    """엔진 명령 하나(`python -m agent_board.flow <args>`) — 흐름의 폴더에서, 흐름·단계·건 번호는 환경 값으로."""
    env = {
        **os.environ,
        NAME_ENV: name,
        STEP_ENV: step,
        CASE_ENV: "" if case is None else str(case),
    }
    return subprocess.run(
        [sys.executable, "-m", "agent_board.flow", *args],
        env=env,
        cwd=flow_dir(name),
        capture_output=True,
        text=True,
        check=False,
    )


def new_room(url: str, name: str, step: str, case: int) -> str:
    """흐름의 방 하나를 만들고 준비해 띄운다 → 글 id. 서버·모델·사고는 그 단계의 값(`flow room-settings`).

    준비: 방 폴더에 `STEP.md`(`flow step-text`)와 `tmp/`, 흐름의 공용 폴더(없으면). 방은 준비될 때까지 기다린다. 못 하면 `RoomError`."""
    settings = command(name, "room-settings", step=step)
    if settings.returncode != 0:
        raise RoomError(settings.stderr.strip().removeprefix("flow: "))
    endpoint, model, thinking = settings.stdout.split()
    post = board(
        url,
        "POST",
        "/api/posts",
        {
            "topic": f"{name} #{case} {step}",
            "knobs": {"model": model, "auto_approve": True, "thinking": thinking},
            "endpoint": endpoint,
            "flow": {"name": name, "step": step, "case": case},
        },
    )
    post_id, ws = post["post_id"], Path(post["workspace"])
    (ws / "tmp").mkdir(parents=True, exist_ok=True)
    (flow_dir(name) / SHARED_DIR).mkdir(
        exist_ok=True
    )  # 흐름의 공용 폴더 — 흐름이 생길 때 만들지만, 없으면 여기서
    text = command(name, "step-text", step=step)
    if text.returncode != 0:
        raise RoomError(text.stderr.strip().removeprefix("flow: "))
    (ws / "STEP.md").write_text(text.stdout)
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
