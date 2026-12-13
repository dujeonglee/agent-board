"""보드 목록의 흐름 한 줄 (v1.53.0) — 실 브라우저.

흐름의 인스턴스 자리에는 `/api/state` 만 답하는 작은 서버를 두고, 흐름 폴더의 `serve.json` 이 그것과 이
프로세스의 pid 를 가리킨다 — 보드는 살아 있는 인스턴스로 잇는다(띄우지 않는다). 프런트의 그리기만 본다."""

from __future__ import annotations

import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STATE = {
    "lab": "t",
    "flow": "code-improve",
    "running": True,
    "sentence": "A room is working: #2 patcher",
    "needs_you": 1,
    "steps": [],
    "open": 2,
    "open_cases": 10,
    "closed": 3,
    "verbs": [],
}


def _fake_instance(board):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            data = json.dumps(STATE).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    folder = board.cfg.flows_root / "t"
    folder.mkdir(parents=True)
    (folder / "lab.toml").write_text('flow = "code-improve"\n')
    (folder / "serve.json").write_text(
        json.dumps({"pid": os.getpid(), "port": server.server_address[1]})
    )
    return server


def _wait(cond, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_the_flow_row_and_its_folded_rooms(board, browser):
    server = _fake_instance(board)
    try:
        board.seed_post(
            "t #2 patcher", flow={"name": "t", "role": "patcher", "case": 2}
        )
        board.seed_post("t #1 finder", flow={"name": "t", "role": "finder", "case": 1})
        board.seed_post("plain room")
        page = browser.new_context().new_page()
        page.goto(board.url, wait_until="load")
        page.wait_for_selector(".flow[data-flow='t']", timeout=8000)
        row = page.locator(".flow[data-flow='t']")
        top = row.locator(".flow-top").inner_text()
        assert "t" in top and "Running" in top and "Needs you: 1" in top
        assert "flow · code-improve" in top
        assert row.locator(".flow-sub").inner_text() == (
            "A room is working: #2 patcher · Open cases 2 of 10"
        )
        assert row.locator("a.flow-open").get_attribute("href") == "/f/t/"
        # 줄에는 Start·Stop·판정 버튼이 없다(아래 접힌 방 카드의 버튼은 방의 것)
        assert row.locator(".flow-top button, .flow-sub button").count() == 0
        # 흐름의 방은 일반 목록에서 빠지고, 줄 아래에 접혀 있다 — 건 번호·역할 순
        assert page.locator("#posts .post").count() == 1
        assert "plain room" in page.inner_text("#posts")
        assert row.locator("summary").inner_text() == "2 rooms of this flow"
        assert not row.locator(".flow-rooms").evaluate("d => d.open")
        row.locator("summary").click()
        topics = row.locator(".flow-room-list .post-topic").all_inner_texts()
        assert topics == ["t #1 finder", "t #2 patcher"]
    finally:
        server.shutdown()


def test_no_flow_section_without_flows(board, browser):
    board.seed_post("plain room")
    page = browser.new_context().new_page()
    page.goto(board.url, wait_until="load")
    page.wait_for_selector("#posts .post", timeout=8000)
    assert page.locator(".flow").count() == 0
    assert _wait(lambda: page.locator("#flows").is_hidden())
