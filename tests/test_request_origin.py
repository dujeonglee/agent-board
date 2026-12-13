"""요청 출처 — 다른 사이트가 브라우저에게 시킬 수 있는 요청(다른 `Origin`, DNS rebinding 의 다른 `Host`)을
보드와 보드의 방 프록시(`/s/…`)가 어떻게 받는가. 흐름 화면 쪽은 tests/test_flow_serve.py.

보드는 앱 그대로(`create_app`)에 진짜 프록시(`BoardProxyRouter`)를 끼우고, 방 자리에는 받은 헤더를 그대로
돌려주는 작은 서버를 진짜 루프백 포트에 띄운다."""

from __future__ import annotations

import asyncio
import contextlib
import socket

import httpx
import pytest
import pytest_asyncio
import uvicorn
from fastapi import FastAPI, Request
from test_app import FakeKeepalive, FakeOrch, _registry

from agent_board.app import create_app
from agent_board.config import Config
from agent_board.request_origin import allowed_hosts, refusal
from agent_board.router import BoardProxyRouter
from agent_board.store import Store

EVIL = "https://evil.example"


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _room() -> FastAPI:
    """방 자리 — 받은 `Origin`·`Host` 와 본문을 그대로 돌려준다."""
    room = FastAPI()

    @room.get("/api/health")
    async def health():
        return {"busy": False}

    @room.post("/api/input")
    async def input_(request: Request):
        return {
            "accepted": True,
            "origin": request.headers.get("origin"),
            "host": request.headers.get("host"),
            "body": (await request.body()).decode(),
        }

    return room


@pytest_asyncio.fixture
async def room_port():
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(_room(), host="127.0.0.1", port=port, log_level="warning")
    )
    task = asyncio.create_task(server.serve())
    async with httpx.AsyncClient() as c:
        for _ in range(100):
            try:
                if (
                    await c.get(f"http://127.0.0.1:{port}/api/health")
                ).status_code == 200:
                    break
            except httpx.HTTPError:
                await asyncio.sleep(0.02)
    yield port
    server.should_exit = True
    try:
        await asyncio.wait_for(task, timeout=5)
    except asyncio.TimeoutError:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def _board(tmp_path, room_port: int | None = None, **config) -> tuple:
    cfg = Config(
        data_dir=tmp_path / "data",
        workspaces_root=tmp_path / "ws",
        models_json=_registry(tmp_path),
        agent_cli_config_json=tmp_path / "config.json",
        **config,
    )
    store = Store(cfg.db_path)
    router = BoardProxyRouter()
    if room_port is not None:
        router.ensure_route("p1", room_port)
    app = create_app(
        cfg,
        store=store,
        router=router,
        orchestrator=FakeOrch(),
        keepalive=FakeKeepalive(),
    )
    return app, store


def _client(app, host: str = "127.0.0.1:51966") -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=f"http://{host}"
    )


MACHINE = socket.gethostname().lower()


# ── 다른 사이트가 시킬 수 있는 요청은 403 ────────────────────────────────


@pytest.mark.asyncio
async def test_open_from_another_site_is_refused(tmp_path):
    app, store = _board(tmp_path)
    post = store.create_post(topic="t", knobs={"model": "m"}, endpoint="home")
    async with _client(app) as c:
        r = await c.post(f"/api/posts/{post.post_id}/open", headers={"Origin": EVIL})
    assert r.status_code == 403
    assert r.json()["detail"] == (
        "Origin 'https://evil.example' does not match the host '127.0.0.1:51966' of this request."
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["text/plain", "application/x-www-form-urlencoded"])
async def test_room_input_from_another_site_is_refused_before_the_room(
    tmp_path, room_port, kind
):
    app, _ = _board(tmp_path, room_port)
    async with _client(app) as c:
        r = await c.post(
            "/s/p1/api/input",
            content='{"kind":"chat","content":"hi"}',
            headers={"Origin": EVIL, "Content-Type": kind},
        )
    assert r.status_code == 403 and "accepted" not in r.json()


@pytest.mark.asyncio
async def test_origin_null_is_refused(tmp_path):
    app, store = _board(tmp_path)
    post = store.create_post(topic="t", knobs={"model": "m"}, endpoint="home")
    async with _client(app) as c:
        r = await c.post(f"/api/posts/{post.post_id}/open", headers={"Origin": "null"})
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_a_spoofed_host_is_refused_on_reads_too(tmp_path):
    app, _ = _board(tmp_path)
    async with _client(app, "evil.example:51966") as c:
        r = await c.get("/api/posts")
    assert r.status_code == 403
    assert r.json()["detail"] == (
        "Host name 'evil.example' is not allowed; "
        "set AGENT_BOARD_ALLOWED_HOSTS=evil.example to accept it."
    )


@pytest.mark.asyncio
async def test_a_spoofed_host_cannot_post_to_a_room(tmp_path, room_port):
    app, _ = _board(tmp_path, room_port)
    async with _client(app, "evil.example:51966") as c:
        r = await c.post("/s/p1/api/input", json={"kind": "chat", "content": "hi"})
    assert r.status_code == 403 and "accepted" not in r.json()


# ── 정상 사용은 그대로 ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_same_origin_and_no_origin_writes_are_accepted(tmp_path):
    app, store = _board(tmp_path)
    post = store.create_post(topic="t", knobs={"model": "m"}, endpoint="home")
    async with _client(app) as c:
        same = await c.post(
            f"/api/posts/{post.post_id}/open",
            headers={"Origin": "http://127.0.0.1:51966"},
        )
        bare = await c.post(f"/api/posts/{post.post_id}/open")  # curl·흐름 배차
    assert (same.status_code, bare.status_code) == (200, 200)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "host",
    [
        "192.168.1.5:51966",
        "[::1]:51966",
        "localhost:51966",
        f"{MACHINE}:51966",
        f"{MACHINE}.local:51966",
        "Board.Example:443",
    ],
)
async def test_these_host_names_are_accepted(tmp_path, host):
    app, _ = _board(tmp_path, allowed_hosts=("board.example",))
    async with _client(app, host) as c:
        assert (await c.get("/api/posts")).status_code == 200
        assert (await c.get("/")).status_code == 200  # 보드의 화면
        assert (await c.get("/static/app.js")).status_code == 200


@pytest.mark.asyncio
async def test_the_proxy_does_not_forward_origin_or_host(tmp_path, room_port):
    app, _ = _board(tmp_path, room_port)
    async with _client(app, "192.168.1.5:51966") as c:
        r = await c.post(
            "/s/p1/api/input",
            json={"kind": "chat", "content": "hi"},
            headers={"Origin": "http://192.168.1.5:51966"},
        )
    assert r.status_code == 200 and r.json()["accepted"] is True
    assert r.json()["origin"] is None
    assert r.json()["host"] == f"127.0.0.1:{room_port}"


@pytest.mark.asyncio
async def test_reads_through_the_proxy_are_not_checked_for_origin(tmp_path, room_port):
    """GET(방 화면·SSE 중계)에는 주소 이름 규칙만 — Origin 은 보지 않는다."""
    app, _ = _board(tmp_path, room_port)
    async with _client(app) as c:
        r = await c.get("/s/p1/api/health", headers={"Origin": EVIL})
    assert r.status_code == 200


# ── caddy 게이트웨이 — 방은 브라우저의 Host·Origin 을 그대로 본다 ────────


@pytest.mark.parametrize(
    ("host", "origin", "names"),
    [
        ("board.example.com", "https://board.example.com", ("board.example.com",)),
        ("192.168.0.44:8443", "https://192.168.0.44:8443", ()),
        ("localhost:8443", "https://localhost:8443", ()),
    ],
)
def test_the_caddy_paths_pass_the_rule(host, origin, names):
    """기본 포트(443)는 브라우저가 Host 에도 Origin 에도 적지 않는다 — 둘이 같은 글자로 온다."""
    allowed = allowed_hosts(names)
    assert refusal("POST", host, origin, allowed) is None
    assert refusal("GET", host, None, allowed) is None


def test_the_domain_without_the_setting_is_refused():
    assert refusal("GET", "board.example.com", None, allowed_hosts(())) == (
        "Host name 'board.example.com' is not allowed; "
        "set AGENT_BOARD_ALLOWED_HOSTS=board.example.com to accept it."
    )
