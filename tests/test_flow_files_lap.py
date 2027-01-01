"""배차 바퀴의 시험이 함께 쓰는 보드와 흐름.

보드는 진짜다(방 만들기와 지우기가 임시 폴더에서 실제로 돈다). 방만 가짜라 모델을 부르지 않는다. 바퀴는 이
프로세스에서 한 번씩 돌린다. 흐름은 `test_flow_files.FLOW` — read(머지) → design(투표) → build(하나) → you(사람)."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from fastapi.testclient import TestClient
from test_app import FakeKeepalive
from test_flow_files import FLOW, part, vote
from test_flow_merge import Rooms
from test_flow_modify import _servers
from test_flow_serve import Serve

from agent_board import instances, knobs_spec
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.flow import serve
from agent_board.store import Store


class LiveBoard:
    """보드의 앱을 loopback 에 띄운다. 방을 띄우면(open) 대화의 폴더와 상태 파일을 만들고 가짜 방 서버를 연다."""

    def __init__(self, tmp: Path) -> None:
        self.woken: list[str] = []  # 깨우는 말을 받은 글들
        self.config = Config(
            data_dir=tmp,
            workspaces_root=tmp / "ws",
            models_json=tmp / "models.json",
            agent_cli_config_json=tmp / "config.json",
        )
        self.store = Store(self.config.db_path)
        self.rooms: list[ThreadingHTTPServer] = []
        board = self

        class Orchestrator:
            async def open(self, post_id: str) -> str:
                board.up(post_id)
                return f"/s/{post_id}/"

        self.app = create_app(
            self.config,
            store=self.store,
            orchestrator=Orchestrator(),
            keepalive=FakeKeepalive(),
        )
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, host="127.0.0.1", port=0, log_level="error")
        )
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"

    def close(self) -> None:
        for room in self.rooms:
            room.shutdown()
            room.server_close()
        self.server.should_exit = True
        self.thread.join(timeout=5)

    # ── 방 ──
    def ws(self, post_id: str) -> Path:
        return self.config.workspace_for(post_id)

    def session(self, post_id: str) -> Path:
        return self.ws(post_id) / ".agent-cli" / "sessions" / "1"

    def status(self, post_id: str, **state) -> None:
        state = {"busy": False, "awaiting_input": False, "viewers": 0, **state}
        (self.session(post_id) / "status.json").write_text(json.dumps(state))

    def up(self, post_id: str) -> None:
        board = self

        class Room(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if self.path == "/api/input":
                    board.woken.append(post_id)
                data = b'{"busy": false}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = do_GET

            def log_message(self, *a) -> None:
                return

        room = ThreadingHTTPServer(("127.0.0.1", 0), Room)
        threading.Thread(target=room.serve_forever, daemon=True).start()
        self.rooms.append(room)
        self.session(post_id).mkdir(parents=True, exist_ok=True)
        web = {"pid": os.getpid(), "port": room.server_address[1], "token": "t"}
        self.status(post_id)
        (self.session(post_id) / "web.json").write_text(json.dumps(web))
        self.store.set_session_id(post_id, "1")

    @staticmethod
    def down(workspace: Path, session_id, *, wait_s: float = 0.0) -> bool:
        """`instances.stop_instance` 자리 — 방의 pid 는 이 프로세스라 진짜로 내리면 안 된다."""
        sessions = Path(workspace) / ".agent-cli" / "sessions"
        (sessions / str(session_id) / "web.json").unlink(missing_ok=True)
        return True

    # ── 글 ──
    def of_the_flow(self, who: str = "") -> list:
        """흐름의 방들(``who`` 는 `build/A`) — 오래된 것부터."""
        found = [p for p in self.store.list_posts() if p.flow]
        if who:
            found = [p for p in found if name_of(p) == who]
        return sorted(found, key=lambda p: p.created_at)

    def plain(self) -> dict[str, str]:
        """보통 글들 — id → 제목."""
        return {p.post_id: p.topic for p in self.store.list_posts() if not p.flow}


def name_of(post) -> str:
    return f"{post.flow['step']}/{post.flow['entrant']}"


class Lab(Rooms):
    """흐름 하나와 그 보드. 바퀴는 :meth:`lap` 으로 한 번씩."""

    board: LiveBoard
    inst: serve.Instance

    def lap(self) -> str:
        return self.inst.lap()

    def until(self, cond, what: str) -> None:
        end = time.time() + 20
        while not cond():
            assert time.time() < end, f"{what}: {self.lap()!r}"
            self.lap()
            time.sleep(0.02)

    def woken(self, *names: str) -> None:
        """그 방들이 깨어날 때까지 돈다(서버가 다른 방들끼리)."""
        seen = self.board.woken

        def all_woken() -> bool:
            posts = [self.board.store.get(p) for p in seen]
            return set(names) <= {name_of(p) for p in posts if p and p.flow}

        self.until(all_woken, f"{names} were not woken")
        seen.clear()

    def room(self, who: str) -> str:
        """그 참가자의 가장 새 방."""
        return self.board.of_the_flow(who)[-1].post_id

    # ── 단계 하나를 지난다 ──
    def read(self, n: int) -> None:
        self.woken("read/A", "read/B")
        for e in "AB":
            part(self, f"read/{e}", n)

    def design(self, n: int, votes: str = "BB") -> None:
        self.woken("design/A", "design/B")
        vote(self, n, votes)

    def build(self, n: int, to: str = "you") -> None:
        self.woken("build/A")
        part(self, "build/A", n, to)


@pytest.fixture
def lab(tmp_path: Path, monkeypatch) -> Lab:
    return _lab(tmp_path, monkeypatch, FLOW)


def _lab(tmp: Path, monkeypatch, flow: dict) -> Lab:
    lab = Lab(tmp, flow)
    for k, v in lab.env.items():
        monkeypatch.setenv(k, v)
    _servers(tmp)
    # 시험의 노브 표에 없는 둘 — 흐름의 방은 자동 승인을 켜고, 꺼 둘 도구를 정한다
    approve = {"name": "auto_approve", "flag": "--auto-approve", "kind": "bool"}
    tools = {"name": "tools_off", "flag": "--tools-off", "kind": "list", "choices": []}
    spec = (*knobs_spec.load(""), approve, tools)
    monkeypatch.setattr(knobs_spec, "load", lambda _bin: spec)
    lab.board = LiveBoard(tmp)
    monkeypatch.setattr(instances, "stop_instance", LiveBoard.down)
    (lab.dir / "state").mkdir()
    (lab.dir / "state" / "started").touch()
    lab.inst = serve.Instance("t", lab.board.url, "/f/t")
    return lab


@pytest.fixture(autouse=True)
def _close(lab: Lab):
    yield
    lab.board.close()


def test_the_old_room_is_not_what_the_screen_shows(lab: Lab) -> None:
    """같은 (건, 단계, 참가자)의 방이 둘인 동안, 화면이 보는 것은 지금 일하는 새 방이다."""
    case = {
        "n": 1,
        "title": "x",
        "repo": {
            "at": {"step": "build", "entrant": "A", "since": 3},
            "since": {"build": 8},
        },
    }
    view = {"steps": [{**FLOW["steps"][2], "cases": [case]}]}
    who = {"case": 1, "step": "build", "entrant": "A", "status": "running"}
    new = {**who, "post_id": "new", "since": 8, "awaiting_input": True}
    old = {**who, "post_id": "old", "since": 3, "awaiting_input": False}
    assert lab.inst.look([new, old], view)["waiting"] == {"1": "new"}


# ── 고치기 ──


def _modify(lab: Lab, flow: dict) -> None:
    (lab.dir / "state" / "started").unlink()
    c = TestClient(lab.board.app, base_url="http://localhost")
    r = c.post("/f/t/modify", json=flow, headers={"Origin": "http://localhost"})
    assert r.status_code == 200, r.text


# ── 화면 ──


@pytest.fixture
def screen(lab: Lab):
    """흐름 인스턴스의 HTTP — 바퀴는 시험이 돌린다."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), serve.handler_for(lab.inst))
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def call(path: str, form: dict | None = None) -> tuple[int, str]:
        return Serve.call(
            SimpleNamespace(host="127.0.0.1", port=server.server_address[1]),
            "GET" if form is None else "POST",
            path,
            form,
        )

    yield call
    server.shutdown()
    server.server_close()


def test_an_agent_cli_that_does_not_know_tools_off_is_said(
    lab: Lab, monkeypatch
) -> None:
    """agent-cli < 10.197.0, 또는 올린 뒤 보드를 다시 시작하지 않았다."""
    old = tuple(k for k in knobs_spec.load("") if k["name"] != "tools_off")
    monkeypatch.setattr(knobs_spec, "load", lambda _bin: old)
    lab.new()
    said = "Could not create the room for #1 read A: Bad knob value: unknown knob 'tools_off'"
    assert said in lab.inst.lap()
    assert lab.board.of_the_flow() == []
