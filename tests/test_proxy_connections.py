"""방·흐름으로 넘기는 연결 (v1.61.9) — 보드는 방·흐름으로 가는 연결을 보관하지 않고, 본문은 들어온 요청에 있을
때만 넘긴다.

upstream 은 이 시험 안의 작은 HTTP/1.1 서버다(쉰 연결을 계속 받는다). 요청마다 상대 포트(=연결)·메서드·헤더·본문을
적는다. 방은 `BoardProxyRouter` 를 통해, 흐름 화면은 `Flows.client` 와 `router.proxy_to` 로 넘긴다(app 의 `/f/…`
길과 같은 짝). httpx 의 안쪽은 보지 않고 upstream 이 본 것만 본다.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi import FastAPI, Request

from agent_board.config import Config
from agent_board.flows import Flows
from agent_board.router import BoardProxyRouter, proxy_to


class Upstream:
    def __init__(self) -> None:
        self.seen: list[dict] = []
        seen = self.seen

        class Handler(BaseHTTPRequestHandler):
            protocol_version = (
                "HTTP/1.1"  # 쉰 연결을 닫지 않는다 — 보관된 연결이면 다시 쓰인다
            )

            def _body(self) -> bytes:
                if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
                    out = b""
                    while True:
                        size = int(self.rfile.readline().split(b";")[0], 16)
                        if size == 0:
                            self.rfile.readline()
                            return out
                        out += self.rfile.read(size)
                        self.rfile.readline()
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def _answer(self) -> None:
                seen.append(
                    {
                        "port": self.client_address[1],
                        "method": self.command,
                        "headers": {k.lower(): v for k, v in self.headers.items()},
                        "body": self._body(),
                    }
                )
                data = b"ok"
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = do_POST = _answer

            def log_message(self, fmt: str, *args) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def upstream():
    up = Upstream()
    yield up
    up.close()


def _room_app(router: BoardProxyRouter) -> FastAPI:
    app = FastAPI()
    router.mount(app)
    return app


def _flow_app(flows: Flows, port: int) -> FastAPI:
    app = FastAPI()

    @app.api_route("/f/t/{path:path}", methods=["GET", "POST"])
    async def _flow(path: str, request: Request):
        return await proxy_to(flows.client, request, port, path, body_stream=True)

    return app


async def _send_two(app: FastAPI, prefix: str) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        assert (await c.get(f"{prefix}/a")).text == "ok"
        assert (await c.post(f"{prefix}/b", content=b"hello")).text == "ok"


@pytest.mark.asyncio
async def test_room_requests_carry_a_body_only_when_given_and_use_a_new_connection_each(
    upstream,
):
    router = BoardProxyRouter()
    router.ensure_route("p1", upstream.port)
    try:
        await _send_two(_room_app(router), "/s/p1")
    finally:
        await router.aclose()
    get, post = upstream.seen
    assert get["method"] == "GET" and "transfer-encoding" not in get["headers"]
    assert post["method"] == "POST" and post["body"] == b"hello"
    assert get["port"] != post["port"]  # 응답이 끝나면 닫고 새로 잇는다


@pytest.mark.asyncio
async def test_flow_requests_carry_a_body_only_when_given_and_use_a_new_connection_each(
    upstream, tmp_path
):
    flows = Flows(Config(data_dir=tmp_path / "d", workspaces_root=tmp_path / "w"))
    try:
        await _send_two(_flow_app(flows, upstream.port), "/f/t")
    finally:
        await flows.aclose()
    get, post = upstream.seen
    assert get["method"] == "GET" and "transfer-encoding" not in get["headers"]
    assert post["method"] == "POST" and post["body"] == b"hello"
    assert get["port"] != post["port"]
