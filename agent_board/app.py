"""FastAPI app — board API + static UI + the /s/<id>/* proxy (DESIGN §3/§10).

``create_app`` wires Store + Router + Orchestrator + KeepAliveManager. The
orchestrator/keepalive collaborators are injectable so the API is testable
without spawning agent-cli.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent_board import (
    __version__,
    admin,
    drafts,
    flow_modify,
    instances,
    json_file,
    knobs_spec,
    models_registry,
    osdep,
    presets,
    repo,
    session_schedules,
    sessions,
    side_run,
    wikis,
)
from agent_board import clone as clone_mod
from agent_board.clone_jobs import CloneJobs
from agent_board.config import Config
from agent_board.flow import bundle
from agent_board.flow.definition import (
    COPY,
    FLOW_FILE,
    GOAL,
    MODEL,
    TOOLS_OFF,
    WIKI,
    entrants,
    picture,
    room_title,
)
from agent_board.flow.look import page
from agent_board.flow_env import SHARE
from agent_board.flows import FlowProblem, Flows
from agent_board.keepalive import (
    KeepAliveManager,
    default_port_for,
    make_sse_connect,
)
from agent_board.live_events import LiveEvents
from agent_board.orchestrator import Orchestrator, RealBackend
from agent_board.request_origin import allowed_hosts, refusal
from agent_board.router import BoardProxyRouter, CaddyRouter, Router, proxy_to
from agent_board.store import Store

log = logging.getLogger("agent_board.app")


class _NoCacheStaticFiles(StaticFiles):
    """모든 정적 응답에 no-cache 스탬프 (agent-cli 동형 — 재기동만으로 UI 반영)."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


_STATIC = Path(__file__).parent / "static"

# default board port: 0xCAFE (51966). agent-cli web defaults to 0xC0DE (49374),
# so the two don't collide out of the box; both are below the instance port
# range (50000-60000) and clear of omlx-server's 8000.
DEFAULT_PORT = 0xCAFE

# 종료(SIGTERM·Ctrl-C) 때 열린 연결을 기다리는 상한(초). uvicorn 의 기본은 "무한" 이라, 브라우저 탭의
# /api/events 나 중계 중인 방 스트림이 열려 있는 한 보드가 끝나지 않고 — 리스너는 닫았는데 data_dir
# 잠금은 쥔 채 — 새 보드가 "already running" 으로 거절됐다. 그 스트림들은 끊기면 페이지가 스스로
# 다시 붙으므로 기다릴 까닭이 없다. 5초는 보통의 API 요청(밀리초)과 로컬 업로드가 끝나기에 넉넉하고,
# 재시작을 기다리는 사람에게는 짧다.
SHUTDOWN_GRACE_S = 5


def pick_board_port(host: str, preferred: int) -> int:
    """``preferred`` if bindable, else an OS-assigned free port — so a second
    board (or a leftover on the port) starts on a fresh port instead of dying
    with "address already in use". Mirrors agent-cli's web ``pick_port``."""
    import socket

    probe_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    for candidate in (preferred, 0):
        if candidate:  # a LIVE listener already answers → skip to fallback
            with socket.socket() as c:
                c.settimeout(0.2)
                if c.connect_ex((probe_host, candidate)) == 0:
                    continue
        with socket.socket() as s:
            osdep.prepare_listener(s)
            try:
                s.bind((host, candidate))
            except OSError:
                continue
            return s.getsockname()[1]
    return preferred  # let uvicorn surface the error


def _new_session_id() -> str:
    """clone 대상 새 세션 id — agent-cli create_session 과 동형
    (``str(int(time.time()))``). 모듈 함수라 테스트가 monkeypatch 가능."""
    import time

    return str(int(time.time()))


def gateway_banner(config: Config) -> str:
    """One-line description of the active routing data plane, for the startup
    log — so an operator can see AT A GLANCE whether the board itself is
    proxying (default) or Caddy is (and where its admin API is). The gateway
    was previously silent, which made it easy to assume Caddy while actually
    running the in-process proxy."""
    if config.gateway == "caddy":
        return f"caddy (admin {config.caddy_admin})"
    return "board-proxy (in-process reverse proxy — default)"


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def enforce_bind_policy(
    host: str, gateway: str, *, allow_unauth_lan: bool = False
) -> None:
    """Refuse an unsafe bind: ``board-proxy`` gateway has no auth of its own, so
    binding it to a non-loopback address exposes the whole control plane
    (spawn/kill/delete/admin) to the network unauthenticated (AUDIT B-1).

    Raises ``SystemExit(1)`` for ``board-proxy`` + non-loopback host unless the
    operator explicitly opts in (``AGENT_BOARD_ALLOW_UNAUTH_LAN=1``). ``caddy``
    is unaffected here — it embeds auth per route; its non-loopback bind is a
    separate footgun handled by a warning in ``main()``."""
    if gateway == "board-proxy" and host not in _LOOPBACK_HOSTS:
        if allow_unauth_lan:
            print(
                f"  ⚠️  board-proxy bound to {host} — an unauthenticated control plane is "
                "exposed to the network (allowed by AGENT_BOARD_ALLOW_UNAUTH_LAN=1).",
                file=sys.stderr,
            )
            return
        print(
            f"the board-proxy gateway has no authentication, so binding to {host} is "
            "refused (spawn/delete/admin would be exposed). Bind to AGENT_BOARD_HOST=127.0.0.1 "
            "or use gateway=caddy with auth. To accept the risk, allow it explicitly with "
            "AGENT_BOARD_ALLOW_UNAUTH_LAN=1.",
            file=sys.stderr,
        )
        raise SystemExit(1)


def acquire_singleton_lock(data_dir: Path) -> int | None:
    """Single-instance guard: hold an exclusive ``flock`` on
    ``<data_dir>/board.lock`` for the process lifetime. Returns the open fd on
    success (the caller MUST keep it — closing releases the lock), or ``None``
    if another board already holds it.

    Two boards on the same ``data_dir`` would race on the shared ``board.db``
    and, lacking cross-process spawn coordination (the per-post lock is a
    process-local ``asyncio.Lock``), could double-spawn the same post's instance
    into one workspace. The kernel drops the lock automatically when the holder
    dies, so a crash leaves no stale lock to clean up (unlike a bare pidfile)."""
    import os

    data_dir.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(data_dir / "board.lock"), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        osdep.try_lock(fd)
    except OSError:
        os.close(fd)
        return None
    os.ftruncate(fd, 0)
    os.write(fd, f"{os.getpid()}\n".encode())  # pidfile content: who holds it
    return fd


def build_log_config(log_file: str | Path) -> dict:
    """uvicorn logging config: access logs (the /api/posts polling) → a rotating
    file so the console stays clean; startup + errors still print to stderr."""
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "()": "uvicorn.logging.DefaultFormatter",
                "fmt": "%(levelprefix)s %(message)s",
            },
            "access": {
                "()": "uvicorn.logging.AccessFormatter",
                "fmt": '%(asctime)s %(client_addr)s - "%(request_line)s" %(status_code)s',
            },
        },
        "handlers": {
            "default": {
                "class": "logging.StreamHandler",
                "formatter": "default",
                "stream": "ext://sys.stderr",
            },
            "access_file": {
                "class": "logging.handlers.RotatingFileHandler",
                "formatter": "access",
                "filename": str(log_file),
                "maxBytes": 5_000_000,
                "backupCount": 3,
            },
        },
        "loggers": {
            "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
            "uvicorn.error": {
                "handlers": ["default"],
                "level": "INFO",
                "propagate": False,
            },
            "uvicorn.access": {
                "handlers": ["access_file"],
                "level": "INFO",
                "propagate": False,
            },
        },
    }


class FlowRef(BaseModel):
    """흐름의 방의 소속(실험 기능) — 흐름 이름·단계·참가자(그 단계의 몇째 모델인가, `A`·`B`…)·건 번호.

    ``since`` 는 글에서 시작했거나 저장소를 함께 쓰는 건의 방에만 있다 — 건이 그 단계에 마지막으로 앞으로 들어온 사건(`flow.rounds.since`)."""

    name: str
    step: str
    entrant: str
    case: int
    since: int | None = None


class NewPost(BaseModel):
    topic: str
    # v1.36.0: 세션 노브 ``{이름: 값}`` — ``model`` 은 필수("(기본)" 은 없다,
    # v1.33.0: agent-cli config.json 의 default_model 에 몰래 기대지 않는다 —
    # 바인딩 판정을 보드가 할 수 없게 되므로). 나머지는 표(`/api/knobs/spec`)로
    # 검증하고, 비우면 agent-cli 기본값. 생성 때 한 번 받고 그 뒤엔 방이 진실.
    knobs: dict = {}
    # 대화방 clone (v1.20.0): 원본 post + 그 워크스페이스에서 복사할
    # 상대경로들. clone_from 만 주고 paths 를 비우면 아무것도 안 옮김
    # (fresh). `.agent-cli/sessions/<sid>` 가 포함되면 대화까지 이어받음.
    clone_from: str | None = None
    clone_paths: list[str] = []
    # ``clone_from`` 의 작업 폴더에서 대화(`.agent-cli`)만 빼고 전부 (v1.67.0) — ``clone_paths`` 대신.
    clone_files: bool = False
    # 이 컴퓨터의 폴더에서 (v1.71.0) — 대화만 빼고 전부. 사람만(`Origin` 필수), 위의 셋과 함께 쓰지 않는다.
    clone_folder: str | None = None
    # 모델 서버 (v1.48.0) — config.json 의 서버 이름. 비우면 지금의 기본 서버를 글에 박는다
    # (방은 이름을 기억하므로, 나중에 기본을 바꿔도 이 방은 그대로). 복제는 원본의 서버를 보낸다.
    endpoint: str | None = None
    # 흐름의 방이면 그 소속 — 흐름 인스턴스가 방을 만들 때 준다. 일반 글은 없다.
    flow: FlowRef | None = None


class Release(BaseModel):
    topic: str  # 보통 글이 된 방의 제목


class WritePrompt(BaseModel):
    step: int  # 초안의 단계 번호(0 부터)


class TidyWith(BaseModel):
    """wiki 의 정리에 쓸 모델 — `wiki.json` 의 모양(사고는 글자다)."""

    endpoint: str
    model: str
    thinking: Literal["on", "off"]


class ForceActive(BaseModel):
    enabled: bool


def post_endpoint(config: Config, post) -> str | None:
    """글이 쓸 서버 이름 — 기록된 이름, 기록이 없으면(v1.48.0 전 글) 지금의 기본 서버.

    기록 없는 방이 뜨면 agent-cli 도 기본 서버를 쓰고 기록한다(그 뒤 보드가 web.json 에서 배운다)."""
    if post.endpoint:
        return post.endpoint
    return models_registry.server_names(config.agent_cli_config_json)[1]


def model_problem(
    config: Config, endpoint: str | None, model_id: str | None
) -> dict | None:
    """실행 가능한 서버·모델이면 None, 아니면 ``{"reason", ...}``.

    v1.33.0 (agent-cli v10.3.0 짝): agent-cli 는 방언 바인딩 없는 모델을
    부트에서 거부하므로, 보드가 먼저 같은 판정으로 생성·변경(400)과
    열기·재실행(409)을 막고 사유를 돌려준다. v1.48.0: 서버도 같은 게이트를 지난다 —
    agent-cli 는 없는 서버 이름에 종료 코드 2 로 멈추고(보드를 거치지 않는 예약·수동 실행도),
    보드는 띄우기 전에 막는다.
    - ``model_required``: 방에 모델이 없다 (v1.33.0 전 "(기본)" 방).
    - ``no_server``: 저장된 서버가 없다(또는 기본이 없다) — admin 에서 서버를 추가.
    - ``endpoint_missing``: 방의 서버 이름이 config.json 에 없다(지워짐).
    - ``dialect_unbound``: 모델이 그 서버의 표에 없거나 ``dialect`` 가 없다.

    사유마다 사람이 읽는 문장 ``message`` 가 함께 간다(:func:`refusal_detail`).
    """
    if not model_id:
        return refusal_detail("model_required")
    names, _default = models_registry.server_names(config.agent_cli_config_json)
    if not endpoint:
        return refusal_detail("no_server")
    if endpoint not in names:
        return refusal_detail("endpoint_missing", endpoint=endpoint)
    if models_registry.model_binding(config.models_json, endpoint, model_id) is None:
        return refusal_detail("dialect_unbound", model=model_id, endpoint=endpoint)
    return None


def refusal_detail(reason: str, **facts: str) -> dict:
    """거절의 detail ``{reason, …사실, message}`` — ``message`` 는 사람이 읽는 문장 하나. 보드 화면(app.js)과
    흐름의 문장(흐름 인스턴스가 보드의 거절을 그대로 보인다)이 이 문장을 함께 쓴다 — 문장의 출처는 여기 하나다."""
    messages = {
        "model_required": "This room has no model — pick one",
        "no_server": "No model server is set up — add one in ⚙ admin",
        "endpoint_missing": "Server '{endpoint}' is not in the settings — add a server with that name again "
        "in ⚙ admin, or 📋 clone the room to another server",
        "dialect_unbound": "Model '{model}' has no dialect binding on server '{endpoint}' — set it in ⚙ admin",
        "bad_knob": "Bad knob value: {error}",
    }
    return {"reason": reason, **facts, "message": messages[reason].format(**facts)}


def room_counts(config: Config, store: Store) -> dict[str, int]:
    """서버별 방 수 — admin 의 목록과 삭제 확인이 쓴다(기록 없는 글은 기본 서버로 센다)."""
    counts: dict[str, int] = {}
    for post in store.list_posts():
        name = post_endpoint(config, post)
        if name:
            counts[name] = counts.get(name, 0) + 1
    return counts


def _post_view(
    config: Config, store: Store, post, clones: CloneJobs | None = None
) -> dict:
    """A post + its derived (live) fields for the list.

    v1.36.0 거울: 떠 있는 방이 보고한 노브 값(``status.json.knobs``)이 저장값과
    다르면 여기서 기록한다 — 목록·라이브 스캔이 이 함수를 지나므로 방에서 🤖 로
    바꾼 모델이 다음 재시작에도 남는다. 보드는 떠 있는 방에 쓰지 않는다."""
    ws = config.workspace_for(post.post_id)
    lq = sessions.last_query_record(ws, post.session_id)
    state = sessions.live_state(ws, post.session_id)
    status = state["status"]
    live_knobs = state.get("knobs")
    if isinstance(live_knobs, dict) and live_knobs and live_knobs != post.knobs:
        store.set_knobs(post.post_id, live_knobs)
        post = store.get(post.post_id) or post
    # 서버 기록이 없던 글(v1.48.0 전)만 방이 보고한 이름을 배운다 — 기록된 글의 서버는
    # 보드도 방도 바꾸지 않는다(복제로만 옮긴다).
    live_endpoint = state.get("endpoint")
    if not post.endpoint and live_endpoint:
        store.set_endpoint(post.post_id, live_endpoint)
        post = store.get(post.post_id) or post
    endpoint = post_endpoint(config, post)
    problem = model_problem(config, endpoint, post.model)
    # human viewers = live subscribers minus the force-active keep-alive's own one
    viewers = max(0, state.get("viewers", 0) - (1 if post.force_active else 0))
    view = {
        "post_id": post.post_id,
        "topic": post.topic,
        # 작업 폴더의 절대 경로 (v1.51.0) — 흐름 인스턴스가 새 방을 여기서 준비한다(STEP.md, tmp/).
        "workspace": str(ws),
        # 저장된 노브(모델 포함) — 떠 있으면 방이 보고한 값과 같다(위 거울).
        "knobs": post.knobs,
        "model": post.model,
        # 모델 서버 (v1.48.0) — 기록된 이름(없으면 지금의 기본). 카드의 서버 칩.
        "endpoint": endpoint,
        # False 면 열기/재실행이 409 — 카드가 사유(problem)와 ⚙ 링크를 보여 준다.
        "model_bound": problem is None,
        "problem": problem,
        "force_active": post.force_active,
        "created_at": post.created_at,
        "last_query": lq["text"] if lq else None,
        "last_query_at": lq.get("ts") if lq else None,
        "status": status,
        # 방의 loopback 포트 — 떠 있으면 값, 아니면 None. 흐름 인스턴스가 방에 직접 말한다(게이트웨이와 무관하게)
        "port": state.get("port"),
        "awaiting_input": state["awaiting_input"],
        "viewers": viewers,
        # 상주 에이전트 요약 (없으면 None — 프런트가 칩/상태 숨김)
        "agents": state.get("agents"),
        # 📐 문법 제약 세션 (None = 구버전 인스턴스/다운 — 배지 숨김)
        "grammar": state.get("grammar"),
        # 🔎 세션 감사 런 진행 중 (v1.35.0; None = 구버전/다운) — 카드 상태
        # "결과 확인 중". 감사자는 팀원이 아니라 🤖 칩에 들지 않는다.
        "auditing": state.get("auditing"),
        # 📋 열린 항목 장부 요약 (v1.44.0; None = 구버전/다운/깨진 값) — 카드의
        # `📋 N` 칩. 보드는 수만 보이고 상세는 방의 📋 띠에서 본다.
        "open_items": state.get("open_items"),
        # 🔁 제자리 (v1.45.0; None = 구버전/다운/깨진 값/제자리 아님) — 카드의
        # `🔁 N turns` 배지. asking 이면 방이 Continue/Stop 을 묻는 중.
        "stuck": state.get("stuck"),
        # 🧵 돌고 있는 백그라운드 작업 (v1.46.0; None = 구버전/다운/깨진 값/작업 없음)
        # — 카드의 `🧵 N` 칩. 멈추는 곳은 방의 🧵 칩 ■ 다 — 보드는 방에 쓰지 않는다.
        "jobs": state.get("jobs"),
        # ⏸ main 이 제자리 대기 중 (v1.49.0; None = 구버전/다운/대기 아님) — 카드의 "Waiting", 그리고 "Responding" 은
        # 일하는 중이면서 기다리지 않을 때만.
        "waiting": state.get("waiting"),
        # ⏰ 예약 요약 — 카드 배지(개수)와 놓친 예약 표시용. 예약은 그 세션을
        # 연 agent-cli 프로세스의 것이고(v1.34.0) 보드는 세션 폴더의 파일을
        # 읽기만 한다. 목록·추가·답하기는 방 화면의 ⏰ 서랍에서 한다.
        "schedules": session_schedules.summary(ws, post.session_id),
        # 📋 복제 진행 (v1.42.0; 진행 중일 때만, 아니면 None) — 카드가 "Cloning… N%"
        # 와 작은 바를 그리고 Open·🔄·📋 를 숨긴다(open·restart 는 409 cloning).
        "cloning": clones.view(post.post_id) if clones is not None else None,
    }
    if post.flow:  # 흐름의 방만 (v1.51.0) — 일반 글에는 이 키가 없다
        view["flow"] = post.flow
    return view


async def restore_state(
    config: Config, store: Store, router, keepalive, revive=None
) -> None:
    """After a board restart the in-memory route map + keepalive tasks are gone,
    but detached instances may still be alive (start_new_session). Re-register a
    route for each live instance and restore force-active keepalives so an
    already-open browser keeps working without a manual re-open.

    ``revive(post_id)``: a post whose session owns enabled schedules but whose
    instance is down (machine reboot, crash) is started again — its schedules
    fire from inside that process, so a dead instance means silent schedules."""
    loop = asyncio.get_event_loop()
    posts = await loop.run_in_executor(None, store.list_posts)
    for post in posts:
        if post.session_id:
            ws = config.workspace_for(post.post_id)
            info = await loop.run_in_executor(
                None, instances.read_web_json, ws, post.session_id
            )
            if info and await loop.run_in_executor(None, instances.alive, info):
                router.ensure_route(post.post_id, info["port"])
            elif revive is not None and session_schedules.has_enabled(
                ws, post.session_id
            ):
                revive(post.post_id)
        if post.force_active:
            await keepalive.enable(post.post_id)


class ScheduleReviver:
    """켜진 예약이 있는 방의 인스턴스가 죽으면 다시 띄운다 (v1.34.0).

    예약은 그 세션을 연 agent-cli 프로세스 안에서 발화한다. 켜진 예약이 있으면
    그 프로세스는 스스로 꺼지지 않으므로, 죽었다면 크래시·재부팅·강제 종료다 —
    그대로 두면 예약이 조용히 멈춘다. 꺼져 있던 동안 지난 발화는 다시 뜬
    프로세스가 "놓친 예약" 으로 묻는다(자동 실행 없음).

    ``min_interval`` 은 기동하자마자 죽는 인스턴스를 스캔마다(1s) 되살리는
    루프를 막는다 — 방 하나당 그 간격에 한 번만 시도한다.
    """

    def __init__(
        self, config, store, open_fn, *, min_interval: float = 60.0, clock=None
    ):
        self._config = config
        self._store = store
        self._open = open_fn
        self._min_interval = min_interval
        self._clock = clock or time.monotonic
        self._last: dict[str, float] = {}
        self._tasks: set[asyncio.Task] = set()

    def due(self, post_id: str) -> bool:
        """Should this post be revived now? (pure decision — unit-tested)"""
        post = self._store.get(post_id)
        if post is None or not post.session_id:
            return False
        if not session_schedules.has_enabled(
            self._config.workspace_for(post_id), post.session_id
        ):
            return False
        now = self._clock()
        last = self._last.get(post_id)
        if last is not None and now - last < self._min_interval:
            return False
        self._last[post_id] = now
        return True

    def revive(self, post_id: str) -> None:
        """Start the instance in the background if :meth:`due`. Loop thread."""
        if not self.due(post_id):
            return
        task = asyncio.ensure_future(self._run(post_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run(self, post_id: str) -> None:
        try:
            await self._open(post_id)
        except Exception:
            log.exception("could not revive %s for its schedules", post_id)


class _OriginGate:
    """요청 출처 규칙(:mod:`agent_board.request_origin`) — 앱의 맨 앞에서 다른 무엇보다 먼저 본다.

    보드의 API·화면·방 프록시(`/s/…`) 모두. 어긋나면 403 과 영어 한 문장이고, 앱은 돌지 않는다."""

    def __init__(self, app, allowed: frozenset[str]):
        self.app = app
        self.allowed = allowed

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            why = refusal(
                scope["method"],
                headers.get(b"host", b"").decode("latin-1"),
                headers[b"origin"].decode("latin-1") if b"origin" in headers else None,
                self.allowed,
            )
            if why is not None:
                await JSONResponse({"detail": why}, status_code=403)(
                    scope, receive, send
                )
                return
        await self.app(scope, receive, send)


def create_app(
    config: Config,
    *,
    store: Store | None = None,
    router: Router | None = None,
    orchestrator=None,
    keepalive=None,
) -> FastAPI:
    store = store or Store(config.db_path)
    if router is None:
        # gateway=caddy → Caddy proxies /s/<id> (board out of the data path);
        # board-proxy (default) → the board reverse-proxies it in-process.
        if config.gateway == "caddy":
            router = CaddyRouter(config.caddy_admin, basic_auth=config.caddy_basic_auth)
        else:
            router = BoardProxyRouter()
    if orchestrator is None:
        orchestrator = Orchestrator(config, store, backend=RealBackend(config, router))
    if keepalive is None:
        keepalive = KeepAliveManager(
            connect=make_sse_connect(default_port_for(config, store))
        )
    # revive a self-reaped instance when its old /s/<id> URL is hit: board-proxy
    # catches the dead-port ConnectError; Caddy falls through to the board's
    # revive handler (its route was dropped on the death edge). Both reopen.
    if hasattr(router, "set_reopen"):
        router.set_reopen(orchestrator.open)

    # Live push: an mtime scanner broadcasts changed rows to EventSource clients
    # so the browser doesn't poll /api/posts (Phase 2). view_fn injected to keep
    # live_events out of the app layer. on_death → drop the dead instance's
    # gateway route so a stale /s/<id> hit revives (Caddy falls through to the
    # board revive handler; board-proxy re-revives on next access).
    reviver = ScheduleReviver(config, store, orchestrator.open)
    loop_ref: dict = {}

    def _on_death(post_id: str) -> None:
        # 스캐너의 executor 스레드에서 불린다 — 라우트 제거는 그대로, 되살리기는
        # 루프 스레드로 넘긴다.
        router.remove_route(post_id)
        loop = loop_ref.get("loop")
        if loop is not None:
            loop.call_soon_threadsafe(reviver.revive, post_id)

    # 📋 복제 작업 상태 (v1.42.0) — 프로세스 메모리, 라이브 스캔 행도 이것을 본다.
    clones = CloneJobs()
    live = LiveEvents(
        config,
        store,
        lambda p: _post_view(config, store, p, clones),
        on_death=_on_death,
    )

    @asynccontextmanager
    async def lifespan(_app):
        loop = asyncio.get_running_loop()
        loop_ref["loop"] = loop
        # v1.33 → v1.34: 보드 DB 의 예약을 세션 폴더로 한 번 옮긴다. 떠 있는
        # 인스턴스는 멈춘다(파일을 기동 때만 읽는다) — 아래 restore 가 다시 띄운다.
        await loop.run_in_executor(
            None,
            lambda: session_schedules.migrate_legacy(
                store,
                config,
                stop_instance=getattr(
                    getattr(orchestrator, "backend", None), "stop_instance", None
                ),
            ),
        )
        await restore_state(config, store, router, keepalive, reviver.revive)
        scanner = asyncio.create_task(live.run())
        # 흐름마다 인스턴스를 잇거나 띄운다 — 보드의 기동을 막지 않게 뒤에서 (v1.53.0)
        flows_up = asyncio.create_task(flows.ensure_all())
        try:
            yield
        finally:
            scanner.cancel()
            flows_up.cancel()
            # 쓰던 프롬프트와 돌던 정리를 그만두고, 그 런과 임시 폴더가 치워질 때까지 기다린다
            closing.set()
            await asyncio.to_thread(writers.shutdown)
            if hasattr(router, "aclose"):
                await router.aclose()  # release the router's httpx client
            await flows.aclose()  # 인스턴스는 남는다 — 방처럼 보드가 내려가도 돈다

    # 프롬프트 써 주기(`drafts.write_prompt`)와 wiki 정리(`side_run.tidy`)의 스레드들과, 보드가 끝난다는 표시
    writers, closing = ThreadPoolExecutor(), threading.Event()
    flows = Flows(config)
    app = FastAPI(title="agent-board", lifespan=lifespan)
    app.add_middleware(_OriginGate, allowed=allowed_hosts(config.allowed_hosts))
    # 테스트 표면 (v1.18.1): death-edge→라우트 제거 배선(on_death=
    # router.remove_route)을 합동 검증할 수 있게 노출 — 배선 누락은
    # 양쪽 반쪽 유닛만으로는 안 잡힌다.
    app.state.live_events = live
    app.state.schedule_reviver = reviver
    app.state.clone_jobs = clones  # 테스트가 만료 시계를 당긴다
    router.mount(app)  # /s/<post_id>/* reverse proxy

    # ── 흐름 (v1.53.0, 실험 기능) — 게이트웨이와 무관하게 보드가 `/f/<이름>/…` 를 인스턴스로 넘긴다.
    # 흐름 화면은 가볍고 스트림이 없다 — 길이 하나면 규칙도 하나다(방의 프록시와 같은 `proxy_to`).
    @app.get("/api/flows")
    async def list_flows():
        return await flows.rows()

    def _need_origin(request: Request) -> None:
        """사람만 하는 요청(초안의 Create·Discard, Delete flow, 폴더에서 글 만들기 — 목표가 복사하는 폴더는 빼고) — 브라우저의 요청이어야 한다(`Origin` 이 꼭 있다)."""
        why = refusal(
            request.method,
            request.headers.get("host"),
            request.headers.get("origin"),
            allowed_hosts(config.allowed_hosts),
            need_origin=True,
        )
        if why is not None:
            raise HTTPException(status_code=403, detail=why)

    # ── 흐름의 초안 (v1.58.0) — 하나, 파일 하나(`flows/.draft/flow.json`). 화면은 브라우저가 그리고 고칠 때마다
    # 통째로 저장한다; 검사의 한 문장과 그림은 저장의 답으로만 온다(판정은 `drafts.check`, 그림은 `definition.picture`).
    def _draft_view(flow: dict | None) -> dict:
        if flow is None:
            return {"flow": None, "check": None, "picture": None}
        steps = flow.get("steps")
        pic = (
            picture(steps)
            if isinstance(steps, list) and all(isinstance(s, dict) for s in steps)
            else ""
        )
        return {"flow": flow, "check": drafts.check(config, flow), "picture": pic}

    @app.get("/flows/new")
    async def draft_screen():
        """초안 화면 — 판(look.page) 안을 `flow-new.js` 가 그린다."""
        return HTMLResponse(
            page(
                "New flow",
                "<a href='/'>Board</a> › New flow",
                "<div id='draft'></div>",
                "<script src='/static/flow-pick.js'></script>"
                "<script src='/static/flow-new.js'></script>",
            ),
            headers={"Cache-Control": _NO_CACHE},
        )

    @app.get("/api/draft")
    async def draft_get():
        """``{flow, check, picture}`` — 초안이 없으면 셋 다 null(화면이 빈 것을 만들어 저장한다)."""
        return _draft_view(await asyncio.to_thread(drafts.load, config))

    @app.put("/api/draft")
    async def draft_put(flow: dict):
        """통째로 저장 → ``{check, picture}``."""
        await asyncio.to_thread(drafts.save, config, flow)
        view = _draft_view(flow)
        return {"check": view["check"], "picture": view["picture"]}

    @app.delete("/api/draft")
    async def draft_discard(request: Request):
        """Discard — 사람만(브라우저의 요청, `Origin` 이 꼭 있다)."""
        _need_origin(request)
        await asyncio.to_thread(drafts.discard, config)
        return {"discarded": True}

    @app.post("/api/draft/create")
    async def draft_create(request: Request):
        """Create flow — 사람만. 흐름은 Stopped 로 생긴다 → ``{url}``(그 흐름 화면). 못 하면 409 와 그 문장."""
        _need_origin(request)
        try:
            name = await asyncio.to_thread(drafts.create, config)
        except drafts.DraftProblem as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        return {"url": f"/f/{name}/"}

    @app.post("/api/draft/write-prompt")
    async def draft_write_prompt(body: WritePrompt):
        """모델 단계 하나의 글을 그 단계의 서버·모델로 프롬프트로 → ``{prompt}``. 못 하면 409 와 그 문장.
        초안 파일에는 쓰지 않는다 — 화면이 칸에 넣고(Undo 를 위해 앞 글을 쥔 채) 보통의 저장으로 저장한다."""
        try:
            text = await asyncio.get_running_loop().run_in_executor(
                writers, drafts.write_prompt, config, body.step, closing
            )
        except drafts.DraftProblem as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        return {"prompt": text}

    # ── 흐름 프리셋 (v1.60.0) — 초안의 시작값. 목록은 두 폴더(딸려 온 것·내 것)에서, 쓰기는 브라우저의 요청만 ──
    @app.get("/api/presets")
    async def list_presets():
        """고르는 화면의 목록 ``[{name, yours, description, steps, problem, flow}]`` — 이름 순."""
        return await asyncio.to_thread(presets.listing, config)

    @app.delete("/api/presets/{name}")
    async def preset_discard(name: str, request: Request):
        """내 프리셋 지우기 — 사람만(`Origin` 필수). 파일을 flows/.trash/ 로. 딸려 온 것·없는 것은 409 와 그 문장."""
        _need_origin(request)
        try:
            await asyncio.to_thread(presets.discard, config, name)
        except presets.PresetProblem as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        return {"discarded": name}

    @app.post("/f/{name}/save-preset")
    async def flow_save_preset(name: str, request: Request):
        """Save as preset — 흐름 화면의 폼(사람만, `Origin` 필수). 정의에서 이름·서버·모델을 뺀 것을
        flows/.presets/<이름>.json 으로(있으면 덮어쓴다) → 303 그 흐름 화면."""
        _need_origin(request)
        if name not in flows.names():
            raise HTTPException(status_code=404, detail="no such flow")
        await asyncio.to_thread(presets.save_flow, config, name)
        return RedirectResponse(f"/f/{name}/", status_code=303)

    @app.post("/f/{name}/delete")
    async def flow_delete(name: str, request: Request):
        """Delete flow — 사람만(브라우저의 폼, 흐름 화면에서 이름을 다시 적는다). 차례로: Stop(일하던 방까지)
        → 인스턴스 종료 → 그 흐름의 방(글의 `flow.name` 이 이 흐름인 것만)을 지움 → 폴더를 flows/.trash/ 로."""
        _need_origin(request)
        if name not in flows.names():
            raise HTTPException(status_code=404, detail="no such flow")
        typed = str((await request.form()).get("name", "")).strip()
        if typed != name:
            why = urllib.parse.quote("That is not the flow's name.")
            return RedirectResponse(f"/f/{name}/?delete=1&error={why}", status_code=303)
        await flows.end(name)
        for post in store.list_posts():
            if post.flow and post.flow.get("name") == name:
                await delete_post(post.post_id)
        # 방을 지운 뒤에 — 닫힌 건의 wiki 메모는 결정과 함께 다음 정리로 넘기고, 열린 건의 것은 버린다
        await asyncio.to_thread(bundle.close, flows.folder(name), rooms_of=set())
        await asyncio.to_thread(bundle.drop_open, flows.folder(name))
        await asyncio.to_thread(flows.to_trash, name)
        return RedirectResponse("/", status_code=303)

    # ── wiki (v1.77.0) — agent-cli 가 쌓는 폴더를 읽어 보이고, 정리는 그 명령을 돌린다(`wikis`, `side_run.tidy`).
    # 도는 정리와 마지막 한 줄은 이 보드가 돌린 것만, 메모리에만 있다 — 겹치는 정리는 agent-cli 의 잠금이 거절한다.
    tidying: set[str] = set()
    tidied: dict[str, str] = {}

    def _wiki(name: str) -> Path:
        folder = wikis.folders().get(name)
        if folder is None:
            raise HTTPException(status_code=404, detail="There is no such wiki.")
        return folder

    @app.get("/wiki")
    async def wiki_screen():
        """Wiki 화면 — 판(look.page) 안을 `wiki.js` 가 그린다. `#<이름>` 이 고른 wiki."""
        return HTMLResponse(
            page(
                "Wiki",
                "<a href='/'>Board</a> › Wiki",
                "<div id='wiki'></div>",
                "<script src='/static/flow-pick.js'></script>"
                "<script src='/static/wiki.js'></script>",
            ),
            headers={"Cache-Control": _NO_CACHE},
        )

    @app.get("/api/wikis")
    async def wiki_list():
        """``[{name, notes, tidying}]`` — 이름 순."""

        def look():
            return [
                {"name": n, "notes": wikis.notes(f)[0], "tidying": n in tidying}
                for n, f in wikis.folders().items()
            ]

        return await asyncio.to_thread(look)

    def _wiki_view(name: str) -> dict:
        folder = _wiki(name)
        waiting, held = wikis.notes(folder)
        entries, older = wikis.log(folder)
        using = [
            flow
            for flow in flows.names()
            if (json_file.read(flow_modify.path(config, flow)) or {}).get(WIKI) == name
        ]
        return {
            "name": name,
            "folder": str(folder),
            "pages": [{"file": f, "line": x} for f, x in wikis.lines(folder).items()],
            "notes": waiting,
            "held": held,
            "flows": using,
            "posts": [
                {"post_id": p.post_id, "topic": p.topic}
                for p in store.list_posts()
                if not p.flow and p.knobs.get(WIKI) == name
            ],
            "tidy_with": wikis.tidy_with(folder),
            "log": entries,
            "older": older,
            "tidying": name in tidying,
            "said": tidied.get(name),
        }

    @app.get("/api/wikis/{name}")
    async def wiki_one(name: str):
        return await asyncio.to_thread(_wiki_view, name)

    @app.get("/api/wikis/{name}/pages/{file}")
    async def wiki_page(name: str, file: str):
        found = wikis.pages(_wiki(name)).get(file)
        if found is None:
            raise HTTPException(status_code=404, detail="There is no such page.")
        return {"text": await asyncio.to_thread(wikis.text, found)}

    @app.put("/api/wikis/{name}/tidy-with")
    async def wiki_tidy_with(name: str, body: TidyWith, request: Request):
        """정리에 쓸 모델을 `wiki.json` 에 — 사람만(`Origin` 필수). 방을 만들 때와 같은 판정이고, 못 쓰는 모델이면 409."""
        _need_origin(request)
        folder = _wiki(name)
        why = _model_message(body.endpoint, body.model)
        if why:
            raise HTTPException(status_code=409, detail=why)
        await asyncio.to_thread(
            wikis.set_tidy_with, folder, body.endpoint, body.model, body.thinking
        )
        return {}

    def _tidy(name: str) -> None:
        try:
            tidied[name] = side_run.tidy(config.agent_cli_bin, name, closing)
        finally:
            tidying.discard(name)

    @app.post("/api/wikis/{name}/tidy", status_code=202)
    async def wiki_tidy(name: str, request: Request):
        """Tidy now — 사람만(`Origin` 필수). 뒤에서 돌리고 곧바로 돌아온다. 흐름의 `at_once` 의 차례를 기다리지 않는다."""
        _need_origin(request)
        if wikis.tidy_with(_wiki(name)) is None:
            raise HTTPException(409, "Choose a model to tidy with first.")
        if name in tidying:
            raise HTTPException(409, "This wiki is already being tidied.")
        tidying.add(name)
        tidied.pop(name, None)
        writers.submit(_tidy, name)
        return {}

    # ── 흐름 고치기 (v1.61.0) — 멈춘 흐름의 flow.json 을 그 자리에서. 화면은 보드가 그린다(서버·모델 목록과 저장이
    # 보드의 것이다). `/f/<이름>/…` 를 인스턴스로 넘기는 길보다 먼저 둔다.
    def _model_message(endpoint: str, model: str) -> str | None:
        why = model_problem(config, endpoint, model)
        return None if why is None else why["message"]

    def _flow_rooms(name: str, flow: dict) -> list[tuple]:
        """그 흐름의 방과 그 단계·모델 줄 — 글의 `flow.name` 이 이 흐름이고 정의에 있는 참가자의 것만, 건 번호·단계·참가자 순서대로."""
        lines = {
            (s["name"], e): (i, e, s, m)
            for i, s in enumerate(flow["steps"])
            if s["by"] == MODEL
            for e, m in entrants(s).items()
        }
        found = []
        for post in store.list_posts():
            if post.flow and post.flow.get("name") == name:
                at = lines.get((post.flow["step"], post.flow.get("entrant")))
                if at:
                    found.append((post.flow["case"], *at[:2], post, *at[2:]))
        return [x[3:] for x in sorted(found, key=lambda x: x[:3])]

    def _restart(name: str, flow: dict) -> list[tuple]:
        """새 정의에서 다시 뜰 방 — 저장된 서버·모델·사고·꺼 둔 도구·wiki 가 새 정의의 값과 다른 것."""
        return [
            (post, step, line)
            for post, step, line in _flow_rooms(name, flow)
            if flow_modify.differs(
                post_endpoint(config, post), post.knobs, flow, step, line
            )
        ]

    def _need_flow(name: str) -> None:
        if name not in flows.names():
            raise HTTPException(status_code=404, detail="no such flow")

    @app.get("/f/{name}/modify")
    async def flow_modify_screen(name: str):
        """고치기 화면 — 판(look.page) 안을 `flow-modify.js` 가 그린다(서버·모델 고르기는 초안 화면과 같은 `flow-pick.js`)."""
        _need_flow(name)
        return HTMLResponse(
            page(
                f"Modify {name}",
                f"<a href='/'>Board</a> › <a href='/f/{name}/'>{name}</a> › Modify",
                f"<div id='modify' data-flow='{name}'></div>",
                "<script src='/static/flow-pick.js'></script>"
                "<script src='/static/flow-modify.js'></script>",
            ),
            headers={"Cache-Control": _NO_CACHE},
        )

    @app.get("/api/flows/{name}")
    async def flow_definition(name: str):
        """``{flow, running}`` — 그 흐름의 정의(flow.json 그대로)와 배차가 켜져 있나."""
        _need_flow(name)
        flow = await asyncio.to_thread(flow_modify.load, config, name)
        return {"flow": flow, "running": flow_modify.started(config, name)}

    @app.post("/api/flows/{name}/preview")
    async def flow_modify_preview(name: str, flow: dict):
        """저장 전 확인 — 쓰지 않는다. ``{problem, restart}``: 저장의 판정과 같은 한 문장(되면 null), 다시 뜰 방
        ``["#<건> <단계>"]``(모델이 여럿인 단계는 끝에 참가자 — 저장과 같은 판정)."""
        _need_flow(name)
        try:
            fixed = await asyncio.to_thread(
                flow_modify.check, config, name, flow, _model_message
            )
        except flow_modify.ModifyProblem as e:
            return {"problem": str(e), "restart": []}
        steps = {s["name"]: s for s in fixed["steps"]}
        rooms = [p.flow for p, _step, _line in _restart(name, fixed)]
        return {
            "problem": None,
            "restart": [room_title(r, steps[r["step"]]) for r in rooms],
        }

    @app.post("/f/{name}/modify")
    async def flow_modify_save(name: str, flow: dict, request: Request):
        """Save — 사람만(브라우저의 요청, `Origin` 필수). 흐름이 멈춰 있을 때만 정의를 쓰고 그 흐름의 모든 방을 새 정의에
        맞춘다: 방마다 STEP.md 를 다시 쓰고, 저장된 서버·모델·사고·꺼 둔 도구·wiki 가 다르면 방을 내린 **뒤에** 저장값을 바꾼다(떠 있는
        방이 보고한 노브는 거울이 저장값에 덮어쓰므로 — 다시 띄우는 것은 엔진이 한다). 방은 지우지 않는다.
        → ``{url}``(멈춘 흐름 화면). 못 하면 409 와 그 문장 — 아무것도 쓰지 않는다."""
        _need_origin(request)
        _need_flow(name)
        try:
            fixed = await asyncio.to_thread(
                flow_modify.check, config, name, flow, _model_message
            )
        except flow_modify.ModifyProblem as e:
            raise HTTPException(status_code=409, detail=str(e)) from None
        await asyncio.to_thread(flow_modify.save, config, name, fixed)
        restarted = 0
        for post, step, line in _flow_rooms(name, fixed):
            ws = config.workspace_for(post.post_id)
            if ws.is_dir():
                who = [post.flow[k] for k in ("step", "entrant", "case")]
                text = await asyncio.to_thread(
                    flow_modify.step_text, config, name, *who
                )
                # 글에서 복사해 온 방의 것이 링크일 수 있다 — 그 너머에 쓰지 않는다
                (ws / "STEP.md").unlink(missing_ok=True)
                (ws / "STEP.md").write_text(text, encoding="utf-8", newline="\n")
            if flow_modify.differs(
                post_endpoint(config, post), post.knobs, fixed, step, line
            ):
                await asyncio.to_thread(
                    instances.stop_instance, ws, post.session_id, wait_s=8.0
                )
                router.remove_route(post.post_id)
                endpoint, knobs = flow_modify.settings(fixed, step, line)
                store.set_knobs(post.post_id, {**post.knobs, **knobs})
                store.set_endpoint(post.post_id, endpoint)
                restarted += 1
        return {"url": f"/f/{name}/?saved={restarted}"}

    @app.get("/f/{name}")
    async def flow_root(name: str):
        if name not in flows.names():
            raise HTTPException(status_code=404, detail="no such flow")
        return RedirectResponse(f"/f/{name}/")

    @app.post("/f/{name}/task")
    async def flow_task(name: str, request: Request):
        """새 일 — 인스턴스로 넘긴다. 적은 저장소에 방들이 커밋하는 일은 사람만 넣는다: `Origin` 은 넘길 때 떼므로 여기서 본다."""
        await request.body()  # 읽어 두면 넘길 때 다시 흐른다
        if (await request.form()).get("how") == SHARE:
            _need_origin(request)
        return await flow_proxy(name, "task", request)

    @app.api_route(
        "/f/{name}/{path:path}",
        methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD"],
    )
    async def flow_proxy(name: str, path: str, request: Request):
        if name not in flows.names():
            raise HTTPException(status_code=404, detail="no such flow")
        try:
            got = await flows.ensure(name)  # 죽었으면 여기서 되살린다
            return await proxy_to(
                flows.client, request, got["port"], path, body_stream=True
            )
        except FlowProblem as e:
            raise HTTPException(status_code=503, detail=str(e)) from None
        except httpx.TransportError:
            # serve.json 은 살아 있다는데 닿지 않는다 — 안전한 메서드만 한 번 더(본문은 다시 보낼 수 없다)
            if request.method not in ("GET", "HEAD"):
                raise HTTPException(
                    status_code=502, detail="the flow instance is not answering"
                ) from None
        try:
            got = await flows.ensure(name)
            return await proxy_to(
                flows.client, request, got["port"], path, body_stream=False
            )
        except (FlowProblem, httpx.TransportError) as e:
            raise HTTPException(
                status_code=502, detail=f"the flow instance is not answering: {e}"
            ) from None

    # no-cache — plain StaticFiles 는 Cache-Control 미설정이라 브라우저가
    # HTML/JS 를 휴리스틱 캐시 → 코드 교체 후에도 옛 UI 가 보임 (v1.11.0
    # admin 링크가 안 보이던 실사례; agent-cli _NoCacheStaticFiles 교훈).
    # no-store 가 아닌 no-cache 라 미변경 파일은 304 fast path 유지.
    _NO_CACHE = "no-cache, must-revalidate"

    @app.get("/")
    async def index():
        return FileResponse(
            _STATIC / "index.html", headers={"Cache-Control": _NO_CACHE}
        )

    if _STATIC.is_dir():
        app.mount("/static", _NoCacheStaticFiles(directory=_STATIC), name="static")

    @app.get("/api/models")
    async def list_models(endpoint: str | None = None):
        """서버 ``endpoint`` 의 모델 표 (admin-managed). 생략하면 기본 서버의 것."""
        name = endpoint or models_registry.server_names(config.agent_cli_config_json)[1]
        return models_registry.list_models(config.models_json, name)

    @app.get("/api/endpoints")
    async def list_endpoints():
        """새 글 폼의 Server 선택지 — 이름·호스트·기본 표시만. 주소의 경로·쿼리와 키·헤더는
        내주지 않는다(admin API 만 base_url 전체를 보인다)."""
        return await asyncio.get_event_loop().run_in_executor(
            None, models_registry.list_servers, config.agent_cli_config_json
        )

    @app.get("/api/knobs/spec")
    async def knobs_spec_view():
        """agent-cli 의 노브 표 (`agent-cli knobs --json`, v1.36.0) — 새 글 폼의
        ⚙ 고급 컨트롤과 카드 패널의 라벨·단위가 여기서 나온다. 구버전
        agent-cli(< 10.45.0)면 모델만 든 최소 표(``full: false``) → 폼 숨김."""
        spec = await asyncio.get_event_loop().run_in_executor(
            None, knobs_spec.load, config.agent_cli_bin
        )
        return {"full": knobs_spec.is_full(spec), "knobs": list(spec)}

    # ── Admin (⚙): agent-cli config.json / models.json 편집 ──────────
    # 도메인 로직은 admin.py (전송 계층 분리). 블로킹 I/O·프로브·탐지는
    # 전부 executor 오프로드 — SSE 이벤트루프 보호 (agent-cli C3 교훈).

    @app.get("/admin")
    async def admin_page():
        return FileResponse(
            _STATIC / "admin.html", headers={"Cache-Control": _NO_CACHE}
        )

    def _admin_call(fn, *args):
        loop = asyncio.get_event_loop()
        return loop.run_in_executor(None, fn, *args)

    def _admin_http(e: admin.AdminError) -> HTTPException:
        if isinstance(e, admin.AdminNotFound):
            return HTTPException(status_code=404, detail=str(e))
        if isinstance(e, admin.AdminConflict):
            return HTTPException(status_code=409, detail=e.detail)
        return HTTPException(status_code=400, detail=str(e))

    def _cli_gate() -> dict:
        """agent-cli 가 서버별 설정을 아는가 — admin 맨 위 안내 (v1.48.0, 버전 게이트)."""
        version = instances.cli_version(config.agent_cli_bin)
        return {
            "version": version,
            "supports_endpoints": instances.cli_at_least(
                config, instances.ENDPOINTS_CLI
            ),
            "required": ".".join(str(x) for x in instances.ENDPOINTS_CLI),
        }

    @app.get("/api/admin/endpoints")
    async def admin_list_servers():
        try:
            view = await _admin_call(
                lambda: admin.get_servers(
                    config.agent_cli_config_json,
                    config.models_json,
                    room_counts(config, store),
                )
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e
        view["cli"] = await _admin_call(_cli_gate)
        return view

    @app.post("/api/admin/endpoints")
    async def admin_create_server(body: dict):
        body = body or {}
        try:
            return await _admin_call(
                admin.create_server,
                body.get("name", ""),
                body,
                config.agent_cli_config_json,
                config.models_json,
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e

    @app.put("/api/admin/endpoints/{name}")
    async def admin_update_server(name: str, body: dict):
        try:
            return await _admin_call(
                admin.update_server, name, body, config.agent_cli_config_json
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e

    @app.post("/api/admin/endpoints/{name}/default")
    async def admin_default_server(name: str):
        try:
            await _admin_call(
                admin.set_default_server, name, config.agent_cli_config_json
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e
        return {"ok": True}

    @app.delete("/api/admin/endpoints/{name}")
    async def admin_delete_server(name: str, confirm: bool = False):
        rooms = room_counts(config, store).get(name, 0)
        try:
            await _admin_call(
                lambda: admin.delete_server(
                    name,
                    config.agent_cli_config_json,
                    config.models_json,
                    rooms=rooms,
                    confirm=confirm,
                )
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e
        return {"ok": True}

    @app.get("/api/admin/endpoints/{name}/models")
    async def admin_list_models(name: str):
        try:
            view = await _admin_call(
                admin.list_models_with_status,
                name,
                config.models_json,
                config.agent_cli_config_json,
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e
        # 방언(dialect) 바인딩 드롭다운 옵션 (예외 없음 — 미설치면 빈 목록)
        view["dialects"] = await _admin_call(admin.list_dialect_names)
        view["dialects_without_grammar"] = await _admin_call(
            admin.list_dialects_without_grammar
        )
        return view

    @app.post("/api/admin/endpoints/{name}/models/detect")
    async def admin_detect_model(name: str, body: dict):
        model_id = (body or {}).get("model", "")
        if not model_id:
            raise HTTPException(status_code=400, detail="the model field is required")
        try:
            entry = await _admin_call(
                admin.detect_model_entry, name, model_id, config.agent_cli_config_json
            )
        except admin.AdminNotFound as e:
            raise _admin_http(e) from e
        except admin.AdminError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return {"model": model_id, "entry": entry}

    @app.put("/api/admin/endpoints/{name}/models/{model_id}")
    async def admin_put_model(name: str, model_id: str, body: dict):
        try:
            await _admin_call(
                admin.save_model_entry,
                name,
                model_id,
                body,
                config.models_json,
                config.agent_cli_config_json,
            )
        except admin.AdminError as e:
            raise _admin_http(e) from e
        return {"ok": True}

    @app.delete("/api/admin/endpoints/{name}/models/{model_id}")
    async def admin_delete_model(name: str, model_id: str):
        removed = await _admin_call(
            admin.delete_model_entry, name, model_id, config.models_json
        )
        if not removed:
            raise HTTPException(status_code=404, detail="model not in the registry")
        return {"ok": True}

    @app.get("/api/posts")
    async def list_posts():
        def rows() -> list[dict]:
            return [_post_view(config, store, p, clones) for p in store.list_posts()]

        # 행마다 세션 파일을 읽는다 — 목록 읽기와 함께 이벤트 루프 밖에서
        return await asyncio.get_event_loop().run_in_executor(None, rows)

    @app.get("/api/version")
    async def version_info():
        """헤더에 표시할 버전 — board 자신 + board 가 방을 spawn 하는
        agent-cli 바이너리(config.agent_cli_bin). cli 는 부재/미인식이면
        None(프런트가 board 만 표시). 읽힌 버전은 기억돼 반복 호출이 싸다. 읽히지
        않는 동안에는 호출마다 다시 읽으므로(최대 5초) 이벤트 루프 밖에서 부른다."""
        cli = await asyncio.get_event_loop().run_in_executor(
            None, instances.cli_version, config.agent_cli_bin
        )
        return {"board": __version__, "cli": cli}

    @app.get("/api/events")
    async def events():
        """SSE stream of live row changes (``post_update`` / ``post_removed``).
        A ``ping`` every 15s (idle) is a real message event so the frontend's
        watchdog can detect a half-open connection and reconnect. The browser
        does a full ``load()`` on (re)connect, so nothing missed during a gap."""

        async def gen():
            q = live.subscribe()
            try:
                yield ": connected\n\n"
                while True:
                    try:
                        msg = await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        yield 'data: {"type": "ping"}\n\n'  # heartbeat
                        continue
                    yield f"data: {json.dumps(msg)}\n\n"
            finally:
                live.unsubscribe(q)

        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.get("/api/posts/{post_id}/tree")
    async def post_tree(post_id: str, path: str = ""):
        """원본 post 워크스페이스 한 레벨 목록 — clone 트리 피커용 (board
        가 fs 직접 읽음, 인스턴스 미기동이어도 동작). `.agent-cli` 포함."""
        if store.get(post_id) is None:
            raise HTTPException(status_code=404, detail="no such post")
        loop = asyncio.get_event_loop()
        try:
            return await loop.run_in_executor(
                None, clone_mod.list_tree, config.workspace_for(post_id), path
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    own = [config.data_dir, config.workspaces_root]  # 글로 복사할 수 없는 폴더들

    async def _folder(text: str) -> Path:
        """사람이 적은 폴더 — 못 쓰면 409 와 그 문장. 크기를 물을 때와 글을 만들 때 같은 판정이다."""
        try:
            return await asyncio.to_thread(clone_mod.folder_at, text, own)
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e)) from None

    def _goal_copies(text: str) -> bool:
        """어느 흐름의 목표가 복사해 쓰는 폴더인가 (v1.80.0) — 사람이 Create·Modify 로 적은 것이라, 그 흐름의 인스턴스가
        브라우저 없이 글로 만들 수 있다. 적힌 글자가 아니라 판정이 돌려준 경로로 견준다."""
        try:
            folder = clone_mod.folder_at(text, own)
        except ValueError:
            return False
        for name in flows.names():
            goal = (json_file.read(flows.folder(name) / FLOW_FILE) or {}).get(GOAL)
            if goal and goal.get("folder") and goal.get("how") == COPY:
                try:
                    if clone_mod.folder_at(goal["folder"], own) == folder:
                        return True
                except ValueError:
                    continue
        return False

    async def _counted(folder: Path) -> dict:
        """대화만 뺀 그 폴더의 ``{files, bytes}`` — 복사할 것과 같은 수."""

        def count() -> tuple[int, int]:
            return clone_mod.plan_paths(folder, clone_mod.work_paths(folder))

        files, size = await asyncio.to_thread(count)
        return {"files": files, "bytes": size}

    @app.get("/api/folder")
    async def folder_size(path: str):
        """이 컴퓨터의 폴더 (v1.71.0) → ``{name, path, files, bytes, repo}`` — 수는 ``clone_folder`` 가 복사할 것과 같다.
        ``repo`` 는 git 저장소면 지금의 ``{branch, commit}``(브랜치가 없으면 "", 커밋을 읽지 못하면 null), 아니면 null.
        못 쓰는 폴더면 409 와 그 문장."""
        folder = await _folder(path)
        shared = None
        if (folder / ".git").is_dir():
            branch, commit = repo.head(folder) or ("", None)
            shared = {"branch": branch, "commit": commit}
        return {
            "name": folder.name,
            "path": str(folder),
            **await _counted(folder),
            "repo": shared,
        }

    @app.post("/api/posts")
    async def create_post(body: NewPost, request: Request):
        # clone 원본 검증 (선택). paths 있는데 원본 없으면 거절.
        if body.clone_paths and not body.clone_from:
            raise HTTPException(
                status_code=400, detail="clone_paths without clone_from"
            )
        if body.clone_files and (body.clone_paths or not body.clone_from):
            raise HTTPException(
                status_code=400,
                detail="clone_files needs clone_from and takes no clone_paths",
            )
        if body.clone_from and store.get(body.clone_from) is None:
            raise HTTPException(status_code=404, detail="clone source not found")
        folder = None
        if body.clone_folder is not None:
            if body.clone_from:
                raise HTTPException(
                    status_code=400, detail="clone_folder takes no clone_from"
                )
            if not await asyncio.to_thread(_goal_copies, body.clone_folder):
                _need_origin(request)
            folder = await _folder(body.clone_folder)
        spec = await asyncio.get_event_loop().run_in_executor(
            None, knobs_spec.load, config.agent_cli_bin
        )
        try:
            knobs = knobs_spec.validate(spec, body.knobs)
        except ValueError as e:
            raise HTTPException(
                status_code=400, detail=refusal_detail("bad_knob", error=str(e))
            ) from e
        endpoint = (body.endpoint or "").strip() or models_registry.server_names(
            config.agent_cli_config_json
        )[1]
        problem = model_problem(config, endpoint, knobs.get("model"))
        if problem is not None:
            raise HTTPException(status_code=400, detail=problem)

        post = store.create_post(
            topic=body.topic,
            knobs=knobs,
            endpoint=endpoint,
            flow=body.flow.model_dump(exclude_none=True) if body.flow else None,
            # the id is also the workspace directory name — never reuse one
            # an orphaned directory (half-finished delete) already holds.
            dir_taken=lambda pid: config.workspace_for(pid).exists(),
        )
        ws = config.workspace_for(post.post_id)
        try:
            ws.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            store.delete(post.post_id)  # roll back the row (no orphan)
            raise HTTPException(status_code=500, detail=f"workspace: {e}") from e

        copy = None  # (복사할 폴더, 고른 경로들 — None 이면 대화만 빼고 전부, 그 글의 세션)
        if folder is not None:
            copy = (folder, None, None)
        elif body.clone_from and (body.clone_paths or body.clone_files):
            copy = (
                config.workspace_for(body.clone_from),
                None if body.clone_files else list(body.clone_paths),
                store.get(body.clone_from).session_id,
            )
        if copy:
            # 복제는 백그라운드 작업 (v1.42.0) — 행·mkdir·작업 시작까지만 하고 바로
            # 돌려준다. 진행은 `GET /api/posts/{id}/clone` (모달·카드가 폴링).
            clones.start(post.post_id)
            # 전용 데몬 스레드 — 이벤트 루프의 기본 실행기에 맡기면 루프가 닫힐 때
            # (요청마다 루프를 여는 테스트 클라이언트) 작업이 끝날 때까지 응답이 묶인다.
            src, paths, sid = copy
            threading.Thread(
                target=_run_clone,
                args=(post.post_id, src, ws, paths, sid),
                name=f"clone-{post.post_id}",
                daemon=True,
            ).start()

        return _post_view(config, store, post, clones)

    def _run_clone(post_id, src_ws, ws, paths, src_sid) -> None:
        """복제 작업 본체 (실행기 스레드). ``paths`` 가 None 이면 대화만 빼고 전부. 실패(traversal ValueError·OSError)는 작업
        안에서 롤백(ws rmtree + 행 삭제)하고 ``failed`` + 사유로 남긴다 — 종전엔
        POST 가 400 으로 돌려주던 것."""
        # 새 session_id = post 생성 시각 기반(agent-cli 규칙과 동형:
        # str(int(time))). clone 은 첫 open 전에 배정돼 --resume 된다.
        new_sid = _new_session_id()

        def rollback() -> None:
            wsr = ws.resolve()
            if config.workspaces_root in wsr.parents and wsr.is_dir():
                osdep.remove_tree(wsr)
            if store.get(post_id) is not None:
                store.delete(post_id)

        try:
            if paths is None:
                paths = clone_mod.work_paths(src_ws)
            files_total, bytes_total = clone_mod.plan_paths(src_ws, paths)
            clones.plan(post_id, files_total, bytes_total)
            sid = clone_mod.clone_paths(
                src_ws,
                ws,
                paths,
                new_session_id=new_sid,
                src_session_id=src_sid,
                progress=lambda f, b, cur: clones.progress(post_id, f, b, cur),
            )
            if sid is not None:
                # 세션까지 복제 → 첫 open 이 --resume <sid> 로 대화 이어받음.
                store.set_session_id(post_id, sid)
        except (
            Exception
        ) as e:  # ValueError(traversal)·OSError — 그 밖도 멈춘 채 두지 않는다
            rollback()
            clones.finish(post_id, error=str(e) or type(e).__name__)
            return
        if store.get(post_id) is None:
            # 복제 도중 지워진 글 — `mkdir(parents=True)` 가 지운 워크스페이스를 다시
            # 만들었을 수 있다. 고아 디렉토리를 남기지 않는다.
            rollback()
            clones.finish(post_id, error="the post was deleted while cloning")
            return
        clones.finish(post_id)

    @app.get("/api/posts/{post_id}/clone")
    async def clone_status(post_id: str):
        """복제 작업 스냅샷 (v1.42.0) — ``{state, bytes_done, bytes_total, files_done,
        files_total, current, error}``. 작업이 없거나(복제가 아닌 글·보관 10분이 지남·
        보드 재시작) 404."""
        snap = clones.get(post_id)
        if snap is None:
            raise HTTPException(status_code=404, detail="no clone job")
        return snap

    @app.get("/api/posts/{post_id}/files")
    async def post_files(post_id: str):
        """대화만 뺀 작업 폴더의 ``{files, bytes}`` (v1.67.0) — ``clone_files`` 가 복사할 것과 같은 수."""
        if store.get(post_id) is None:
            raise HTTPException(status_code=404, detail="no such post")
        try:
            return await _counted(config.workspace_for(post_id))
        except OSError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    @app.post("/api/posts/{post_id}/release")
    async def release_post(post_id: str, body: Release):
        """흐름의 방을 보통 글로 (v1.67.0) — Accept 한 건의 파일이 든 방을 흐름 인스턴스가 바꾼다.

        방을 내린 **뒤에** 소속을 뗀다: 떠 있는 방의 환경에는 `FLOW_*` 가 남아 있고, 방이 보고한 노브는 거울이 저장값에
        덮어쓴다. 도중에 실패하면 아직 흐름의 방이라 다시 부르면 된다. 엔진이 쓴 `STEP.md` 를 지우고 `auto_approve` 를
        끄고 도구를 모두 켠다. 파일과 대화는 그대로다."""
        post = store.get(post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="no such post")
        if not post.flow:
            raise HTTPException(status_code=409, detail="not a room of a flow")
        ws = config.workspace_for(post_id)
        await asyncio.to_thread(
            instances.stop_instance, ws, post.session_id, wait_s=8.0
        )
        router.remove_route(post_id)
        (ws / "STEP.md").unlink(missing_ok=True)
        knobs = {**store.get(post_id).knobs, "auto_approve": False, TOOLS_OFF: ""}
        store.release(post_id, body.topic, knobs)
        return _post_view(config, store, store.get(post_id), clones)

    @app.delete("/api/posts/{post_id}")
    async def delete_post(post_id: str):
        post = store.get(post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="no such post")
        await keepalive.disable(post_id)
        # deregister the gateway route (Caddy) / in-memory map (board-proxy) —
        # else a deleted post leaves a dangling /s/<id> route behind.
        router.remove_route(post_id)
        # kill the running instance BEFORE removing its workspace, else it is
        # orphaned with a deleted cwd (fails to save its session on exit).
        # ``wait_s``: 종료를 실제로 확인하고 나서 rmtree — signal-만-보내던
        # 종전엔 죽어가는 인스턴스의 마지막 status 발행이 지워진 경로를
        # 재생성해 고아 워크스페이스를 남겼다 (v1.24.0 레이스 봉합).
        await asyncio.to_thread(
            instances.stop_instance,
            config.workspace_for(post_id),
            post.session_id,
            wait_s=8.0,
        )
        ws = config.workspace_for(post_id).resolve()
        # safety: only ever remove a board-owned dir under the workspaces root
        if config.workspaces_root in ws.parents and ws.is_dir():
            osdep.remove_tree(ws)
        store.delete(post_id)
        return JSONResponse({"deleted": post_id})

    def _require_runnable(post_id: str):
        post = store.get(post_id)
        if post is None:
            raise HTTPException(status_code=404, detail="no such post")
        if clones.running(post_id):
            # 복사가 끝나기 전에 띄우면 반쪽 워크스페이스·세션을 연다 (v1.42.0)
            raise HTTPException(status_code=409, detail={"reason": "cloning"})
        problem = model_problem(config, post_endpoint(config, post), post.model)
        if problem is not None:
            raise HTTPException(status_code=409, detail=problem)

    @app.post("/api/posts/{post_id}/open")
    async def open_post(post_id: str):
        _require_runnable(post_id)
        try:
            url = await orchestrator.open(post_id)
        except KeyError as e:  # belt-and-suspenders (race: deleted mid-open)
            raise HTTPException(status_code=404, detail="no such post") from e
        except RuntimeError as e:
            # 인스턴스가 준비되지 않음 — 부트 실패 사유(instance.log 꼬리)를
            # 그대로 올린다 (v1.33.0; 종전엔 500 스택만 남아 사유가 로그에만 있었다)
            raise HTTPException(status_code=502, detail=str(e)) from e
        return JSONResponse({"url": url})

    @app.post("/api/posts/{post_id}/restart")
    async def restart_post(post_id: str):
        # Force-restart the instance (stop + respawn) so a freshly installed
        # agent-cli is picked up. Always allowed (no busy/viewer gate); the same
        # token is reused so open viewers reconnect without re-opening.
        _require_runnable(post_id)
        try:
            url = await orchestrator.restart(post_id)
        except KeyError as e:
            raise HTTPException(status_code=404, detail="no such post") from e
        except RuntimeError as e:
            raise HTTPException(status_code=502, detail=str(e)) from e
        return JSONResponse({"url": url})

    @app.post("/api/posts/{post_id}/force_active")
    async def set_force_active(post_id: str, body: ForceActive):
        if store.get(post_id) is None:
            raise HTTPException(status_code=404, detail="no such post")
        store.set_force_active(post_id, body.enabled)
        if body.enabled:
            await keepalive.enable(post_id)
        else:
            await keepalive.disable(post_id)
        return JSONResponse({"force_active": body.enabled})

    return app


def main() -> None:  # pragma: no cover
    osdep.utf8_stdio()  # 무엇을 찍기 전에(Windows — POSIX 는 아무것도 하지 않는다)
    import os

    import uvicorn

    config = Config.from_env()
    # Single-instance guard: refuse to start a second board on the same data_dir
    # (would race on board.db + double-spawn instances). Held for the process
    # lifetime — assigned so the fd isn't dropped.
    lock_fd = acquire_singleton_lock(config.data_dir)
    if lock_fd is None:
        try:
            holder = (
                (config.data_dir / "board.lock").read_text(encoding="utf-8").strip()
            )
        except OSError:
            holder = ""
        print(
            f"agent-board is already running on this data_dir: {config.data_dir}"
            + (f" (pid {holder})" if holder else ""),
            file=sys.stderr,
        )
        raise SystemExit(1)
    host = os.environ.get("AGENT_BOARD_HOST", "127.0.0.1")
    # board-proxy has NO auth of its own — binding it to a non-loopback address
    # exposes spawn/kill/delete/admin to the whole network unauthenticated
    # (AUDIT B-1). Refuse to start in that configuration unless the operator
    # explicitly opts in. Evaluated before port binding so we never open a
    # socket in the unsafe config.
    enforce_bind_policy(
        host,
        config.gateway,
        allow_unauth_lan=os.environ.get("AGENT_BOARD_ALLOW_UNAUTH_LAN") == "1",
    )
    # AGENT_BOARD_PORT set → bind it exactly (fail loudly on conflict). Omitted →
    # prefer 0xCAFE but dynamically fall back to a free port if it's taken.
    explicit = os.environ.get("AGENT_BOARD_PORT")
    port = int(explicit) if explicit else pick_board_port(host, DEFAULT_PORT)
    # 흐름 인스턴스가 보드에 닿는 주소 — 와일드카드 바인드면 루프백으로
    loopback = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    config.self_url = (
        f"http://{f'[{loopback}]' if ':' in loopback else loopback}:{port}"
    )
    config.data_dir.mkdir(parents=True, exist_ok=True)  # so the log file can open
    print(
        f"agent-board → http://localhost:{port}  (workspaces: {config.workspaces_root})"
    )
    print(f"  gateway    → {gateway_banner(config)}")
    print(f"  access log → {config.log_file}")
    note = osdep.console_note()
    if note:
        print(note)
    # caddy mode + non-loopback bind = footgun: Caddy is meant to front the
    # board, but 0.0.0.0/external also exposes the board's own port directly.
    # Hitting THAT bypasses Caddy — /s/<id> lands on the revive fall-through,
    # which redirects to the same origin and loops to a 503. Behind Caddy the
    # board should bind loopback (deploy/agent-board.service uses 127.0.0.1).
    if config.gateway == "caddy" and host not in ("127.0.0.1", "::1", "localhost"):
        print(
            f"  ⚠️  gateway=caddy but bound to {host} — connecting straight to the board port ({port}) "
            "bypasses Caddy and turns /s/<id> into a 503 loop. Point the browser at the Caddy "
            "address and bind the board to AGENT_BOARD_HOST=127.0.0.1.",
            file=sys.stderr,
        )
    uvicorn.run(
        create_app(config),
        host=host,
        port=port,
        log_config=build_log_config(config.log_file),
        timeout_graceful_shutdown=SHUTDOWN_GRACE_S,
    )


if __name__ == "__main__":  # python -m agent_board.app
    main()
