"""dispatch — 흐름 인스턴스(serve.py)가 보드·방·엔진에 말하는 길.

- 보드(`board`): 보드의 일만 — 방 목록(`GET /api/posts`), 방 만들기(`make_room`)·띄우기(`prepare_room`)·지우기. 흐름의 방은 글에
  기록한 소속(`flow` = 이름·단계·참가자·건 번호)으로 찾는다 — 제목(`<이름> #<건> <단계>`, 모델이 여럿인 단계는 끝에
  참가자)은 사람이 읽는 표시일 뿐이다.
- 방(`room`): 방의 loopback 포트(글의 `port`)로 직접 — 준비 확인(health)·깨우기(input)·멈춤(stop). 방은
  `--trust-local` 이라 loopback 요청에 토큰이 없다. 게이트웨이(board-proxy·caddy)는 브라우저의 길이라 거치지 않는다
  — 두 게이트웨이에서 같은 코드다.
- 흐름 인스턴스(`instance`): 방 안의 `flow` 가 묻는 길 — 그 포트는 흐름 폴더의 `serve.json` 에 있다.
- 엔진: `python -m agent_board.flow` 를 하위 프로세스로 부른다(엔진은 흐름·단계·참가자·건 번호를 환경 값에서 읽는다).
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

from agent_board import osdep
from agent_board.flow.definition import FLOW_FILE, TOOLS_OFF, WIKI, tools_off
from agent_board.flow_env import (
    CASE_ENV,
    ENTRANT_ENV,
    FLOWS_ENV,
    NAME_ENV,
    SHARED_DIR,
    STEP_ENV,
)

WAKE = "Read STEP.md and run one cycle."
# 낼 것을 내지 않고 끝난 방을 한 번 더 깨우는 말
WAKE_AGAIN = (
    "The last cycle ended without sending. If work is left, finish it; "
    "then run `flow next` and end the cycle as it says."
)
READY_S = 30  # 새 방이 뜨기를 기다리는 상한


class Refused(OSError):
    """보드나 방·흐름 인스턴스가 답했지만 거절했다(4xx·5xx) — 글은 상대가 말한 까닭(`detail` 의 글, 사유 dict 면 그
    `message`, 인스턴스는 `error`), 없으면 `HTTP <코드>`. 누가 거절했는지는 바퀴의 문장 앞부분이 말한다.

    urllib 의 HTTPError 처럼 OSError 라 "말하지 못했다" 를 받는 곳은 그대로 받는다. 바퀴의 문장만 이것을
    먼저 잡아 "닿지 않는다" 와 가른다."""


class RoomError(Exception):
    """방을 만들거나 준비하지 못했다 — 글은 그 까닭."""


def flow_dir(name: str) -> Path:
    return Path(os.environ[FLOWS_ENV]) / name


def board(url: str, method: str, path: str, body: dict | None = None):
    """보드(`url`, 흐름의 `board`)에 한 번 묻는다. 거절하면 `Refused`, 닿지 않으면 OSError."""
    return _ask(url, method, path, body)


def room(port: int, method: str, path: str, body: dict | None = None):
    """방(그 loopback 포트)에 한 번 묻는다. 거절하면 `Refused`, 닿지 않으면 OSError."""
    return _ask(f"http://127.0.0.1:{port}", method, path, body)


def instance(name: str, path: str):
    """흐름 인스턴스에 한 번 묻는다(GET). 거절하면 `Refused`, 떠 있지 않거나 닿지 않으면 OSError."""
    marker = json.loads((flow_dir(name) / "serve.json").read_text(encoding="utf-8"))
    return _ask(f"http://127.0.0.1:{marker['port']}", "GET", path, None)


def _ask(base: str, method: str, path: str, body: dict | None):
    """HTTP JSON 한 번 — 답의 JSON(없으면 None)."""
    req = urllib.request.Request(
        base + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read() or b"null")
            detail = said["error"] if "error" in said else said["detail"]
        except (ValueError, TypeError, KeyError):
            detail = None
        if isinstance(
            detail, dict
        ):  # 사유 dict — 보드가 함께 준 사람의 문장(app.refusal_detail)
            detail = detail.get("message")
        raise Refused(str(detail) if detail else f"HTTP {e.code}") from None
    return json.loads(raw) if raw else None


def rooms(url: str, name: str) -> list[dict]:
    """이 흐름의 방."""
    return rooms_among(board(url, "GET", "/api/posts"), name)


def rooms_among(posts: list[dict], name: str) -> list[dict]:
    """보드의 글들 가운데 이 흐름의 방 — 글의 `flow` 소속에서 `case`·`step`·`entrant` 를 꺼내 붙인다."""
    found = []
    for post in posts:
        flow = post.get("flow")
        if flow and flow["name"] == name:
            who = {k: flow.get(k) for k in ("case", "step", "entrant", "since")}
            found.append({**post, **who})
    return found


def command(
    name: str,
    *args: str,
    step: str = "",
    entrant: str = "",
    case: int | None = None,
) -> subprocess.CompletedProcess:
    """엔진 명령 하나(`python -m agent_board.flow <args>`) — 흐름의 폴더에서, 흐름·단계·참가자·건 번호는 환경 값으로."""
    env = {
        **os.environ,
        NAME_ENV: name,
        STEP_ENV: step,
        ENTRANT_ENV: entrant,
        CASE_ENV: "" if case is None else str(case),
    }
    return subprocess.run(
        [sys.executable, "-m", "agent_board.flow", *args],
        env=env,
        cwd=flow_dir(name),
        capture_output=True,
        text=True,
        encoding=osdep.TEXT_ENCODING,
        check=False,
    )


def make_room(
    url: str,
    name: str,
    step: str,
    entrant: str,
    case: int,
    title: str,
    source: str = "",
    since: int | None = None,
) -> dict:
    """흐름의 방 하나를 만든다 → 그 글. 서버·모델·사고는 그 참가자의 값(`flow room-settings`), 꺼 두는 도구는 단계의 값,
    wiki 는 흐름의 값(있을 때만).

    ``source`` 는 지금의 폴더인 글 — 있으면 그 파일을(대화만 빼고) 복사하는 작업이 보드에서 돌고, 끝나기 전에는 띄울 수
    없다. 없으면 빈 폴더다. ``since`` 는 앞으로 들어올 때마다 새 방인 건(글에서 시작했거나 저장소를 함께 쓴다)에만."""
    settings = command(name, "room-settings", step=step, entrant=entrant)
    if settings.returncode != 0:
        raise RoomError(settings.stderr.strip().removeprefix("flow: "))
    endpoint, model, thinking = settings.stdout.split()
    defined = json.loads((flow_dir(name) / FLOW_FILE).read_text(encoding="utf-8"))
    knobs = {
        "model": model,
        "auto_approve": True,
        "thinking": thinking,
        TOOLS_OFF: tools_off(next(s for s in defined["steps"] if s["name"] == step)),
    }
    if WIKI in defined:
        knobs[WIKI] = defined[WIKI]
    flow = {"name": name, "step": step, "entrant": entrant, "case": case}
    if since is not None:
        flow["since"] = since
    copied = {}
    if source:
        copied = {"clone_from": source, "clone_files": True}
    return board(
        url,
        "POST",
        "/api/posts",
        {
            "topic": f"{name} {title}",
            "knobs": knobs,
            "endpoint": endpoint,
            "flow": flow,
            **copied,
        },
    )


def prepare_room(
    url: str, name: str, post: dict, step: str, entrant: str, case: int
) -> int:
    """만든 방을 준비해 띄운다 → 그 방의 포트.

    준비: 방 폴더에 `STEP.md`(`flow step-text`)와 `tmp/`, 흐름의 공용 폴더(없으면). 띄운 뒤 글 목록에 그 글의 `port` 가
    생기고 그 방의 health 가 busy false 일 때까지 기다린다. 못 하면 `RoomError`."""
    post_id, ws = post["post_id"], Path(post["workspace"])
    (ws / "tmp").mkdir(parents=True, exist_ok=True)
    (flow_dir(name) / SHARED_DIR).mkdir(
        exist_ok=True
    )  # 흐름의 공용 폴더 — 흐름이 생길 때 만들지만, 없으면 여기서
    text = command(name, "step-text", step=step, entrant=entrant, case=case)
    if text.returncode != 0:
        raise RoomError(text.stderr.strip().removeprefix("flow: "))
    (ws / "STEP.md").unlink(missing_ok=True)  # 복사해 온 것이 링크면 그 너머에 쓴다
    (ws / "STEP.md").write_text(text.stdout, encoding="utf-8", newline="\n")
    board(url, "POST", f"/api/posts/{post_id}/open")
    deadline = time.monotonic() + READY_S
    while time.monotonic() < deadline:
        try:
            port = next(
                (
                    p.get("port")
                    for p in board(url, "GET", "/api/posts")
                    if p["post_id"] == post_id
                ),
                None,
            )
            if port and room(port, "GET", "/api/health").get("busy") is False:
                return port
        except OSError:
            pass  # 아직 뜨는 중
        time.sleep(1)
    raise RoomError(f"the room {post_id} did not become ready in {READY_S}s")
