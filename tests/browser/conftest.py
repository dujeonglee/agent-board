"""agent-board 실브라우저 테스트 픽스처 (v1.19.0).

탭과 스트림(여러 탭의 BroadcastChannel)·에이전트 상태 칩처럼 실 브라우저 + 실
board 서버 없이는 검증 못 하는 프런트 계약을 헤드리스 크롬으로 고정.
이번 주 스크래치(tab_guard_e2e·board_agents_e2e)의 승격.

옵트인: ``AGENT_BOARD_BROWSER_TESTS=1 pytest tests/browser/``. 그 외엔
루트 conftest 의 ``collect_ignore`` 로 수집조차 안 한다(cli 와 동일 —
per-item skip 은 pytest-asyncio 수집 단계 이벤트루프를 남긴다).
참고: 이 저장소는 아직 CI 가 없어 로컬/수동 실행 전용.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import threading
import time
from pathlib import Path

import pytest

from agent_board.app import SHUTDOWN_GRACE_S

pytestmark = pytest.mark.browser


class _FakeOrch:
    """열기/재시작을 실제 spawn 없이 흉내 — 프런트 시험은 열기 POST 뒤의
    화면만 보므로 spawn 기계를 격리한다 (test_app 의 FakeOrch 동형)."""

    async def open(self, post_id):
        return f"/s/{post_id}/"

    async def restart(self, post_id):
        return f"/s/{post_id}/?token=T"


class _FakeKeepalive:
    async def enable(self, post_id):
        pass

    async def disable(self, post_id):
        pass


@pytest.fixture(autouse=True)
def _this_tree(monkeypatch):
    """보드가 띄우는 엔진(`python -m agent_board.flow`)도 이 트리의 것이게 한다. 없으면 설치된 패키지가 돈다."""
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[2]))


@pytest.fixture(scope="session")
def browser():
    playwright_api = pytest.importorskip("playwright.sync_api")
    with playwright_api.sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


class BoardStack:
    """실 uvicorn 위의 board app(board-proxy 게이트웨이). 인스턴스 spawn
    은 하지 않고, 필요한 세션 사이드카(web.json/status.json)를 직접 심어
    live_state 를 원하는 상태로 만든다 — 프런트 렌더 계약만 검증."""

    def __init__(self, tmp_path):
        import uvicorn

        from agent_board.app import create_app
        from agent_board.config import Config
        from agent_board.store import Store

        # 서버 하나(home, 기본)와 그 서버의 모델 표 (v1.48.0 서버별 모양)
        reg = tmp_path / "models.json"
        reg.write_text(
            json.dumps(
                {"endpoints": {"home": {"models": {"m": {"dialect": "json_fc"}}}}}
            )
        )
        (tmp_path / "agent-cli-config.json").write_text(
            json.dumps(
                {
                    "endpoint": "home",
                    "endpoints": {
                        "home": {
                            "provider": "openai",
                            "base_url": "http://127.0.0.1:9/v1",
                        }
                    },
                }
            )
        )
        self.cfg = Config(
            data_dir=tmp_path / "data",
            workspaces_root=tmp_path / "ws",
            models_json=reg,
            # admin 페이지가 편집하는 파일 — 사용자의 ~/.agent-cli/config.json 이 아니라
            # 테스트 디렉터리의 것 (v1.47.0, admin 실브라우저 테스트).
            agent_cli_config_json=tmp_path / "agent-cli-config.json",
        )
        self.store = Store(self.cfg.db_path)
        app = create_app(
            self.cfg,
            store=self.store,
            orchestrator=_FakeOrch(),
            keepalive=_FakeKeepalive(),
        )
        self._uv = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=0,
                log_level="error",
                timeout_graceful_shutdown=SHUTDOWN_GRACE_S,
            )
        )
        self._thread = threading.Thread(target=self._uv.run, daemon=True)

    def start(self) -> str:
        self._thread.start()
        deadline = time.time() + 10
        while not self._uv.started:
            if time.time() > deadline:
                raise RuntimeError("board uvicorn did not start")
            time.sleep(0.02)
        sock: socket.socket = self._uv.servers[0].sockets[0]
        self.port = sock.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}/"
        return self.url

    def stop(self):
        self._uv.should_exit = True
        # 상한을 다 쓴 뒤에 lifespan 의 정리가 돈다 — 그보다 먼저 떠나면 정리가 인터프리터 종료 도중에 돌아 오류를 찍는다
        self._thread.join(timeout=SHUTDOWN_GRACE_S + 5)

    def seed_post(
        self,
        topic="t",
        *,
        agents=None,
        alive_pid=None,
        knobs=None,
        live_knobs=None,
        open_items=None,
        stuck=None,
        jobs=None,
        status=None,
        flow=None,
    ):
        """게시글 + 라이브 인스턴스 사이드카. ``agents``=status.json 의
        상주 에이전트 요약, ``alive_pid``=pid_alive 통과용(기본 이 프로세스),
        ``knobs``=저장 노브(모델 포함), ``live_knobs``=status.json 의 ``knobs``,
        ``open_items``=status.json 의 ``open_items`` (v1.44.0),
        ``stuck``=status.json 의 ``stuck`` (v1.45.0),
        ``jobs``=status.json 의 ``jobs`` (v1.46.0),
        ``status``=status.json 에 덮어쓸 그 밖의 키(``busy``·``waiting``·``awaiting_input`` 등 — v1.49.0),
        ``flow``=흐름의 방이면 그 소속 ``{name, step, case}``.
        반환: post_id."""
        post = self.store.create_post(
            topic=topic, knobs=knobs or {"model": "m"}, flow=flow
        )
        sid = str(int_from(post.post_id))
        self.store.set_session_id(post.post_id, sid)
        sdir = self.cfg.workspace_for(post.post_id) / ".agent-cli" / "sessions" / sid
        sdir.mkdir(parents=True)
        pid = alive_pid if alive_pid is not None else os.getpid()
        (sdir / "web.json").write_text(
            json.dumps(
                {
                    "session_id": sid,
                    "host": "127.0.0.1",
                    "port": 1,
                    "token": "t",
                    "pid": pid,
                }
            )
        )
        sidecar = {"busy": False, "awaiting_input": False, "viewers": 0}
        sidecar.update(status or {})
        if agents is not None:
            sidecar["agents"] = agents
        if live_knobs is not None:
            sidecar["knobs"] = live_knobs
        if open_items is not None:
            sidecar["open_items"] = open_items
        if stuck is not None:
            sidecar["stuck"] = stuck
        if jobs is not None:
            sidecar["jobs"] = jobs
        (sdir / "status.json").write_text(json.dumps(sidecar))
        return post.post_id


def int_from(s: str) -> int:
    """A deterministic integer from a post id, used only to mint a fake
    session id for the sidecar. Post ids are opaque strings (v1.30.0 dropped
    the uuid4 hex for a short base32-ish id), so this must NOT assume hex —
    ``int(s[:8], 16)`` used to, and raised ValueError on the new alphabet."""
    return int.from_bytes(hashlib.sha1(s.encode()).digest()[:4], "big")


@pytest.fixture
def board(tmp_path):
    s = BoardStack(tmp_path)
    s.start()
    yield s
    s.stop()
