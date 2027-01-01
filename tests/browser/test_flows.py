"""보드 목록의 흐름 한 줄 (v1.53.0) — 실 브라우저.

흐름의 인스턴스 자리에는 작은 서버를 둔다(`/api/state` 에 답하고, `POST /start`·`/stop` 이 상태를 바꾼다).
흐름 폴더의 `serve.json` 이 그것과 이 프로세스의 pid 를 가리켜 보드는 살아 있는 인스턴스로 잇는다(띄우지
않는다). 프런트의 그리기와 줄의 Start·Stop 만 본다."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _state(running: bool) -> dict:
    return {
        "name": "t",
        "running": running,
        "sentence": "A room is working: #2 write" if running else "Stopped",
        "need_you": 1,
        "steps": [{"name": "write"}, {"name": "review"}, {"name": "you"}],
        "done": [],
        "open": 2,
    }


class FakeInstance:
    def __init__(self, board, *, port: int | None = None):
        self.running = True
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                data = json.dumps(_state(me.running)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                me.running = self.path == "/start"
                self.send_response(303)
                self.send_header("Location", "/f/t/")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                return

        self.server = None
        if port is None:  # 닿는 인스턴스
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
            port = self.server.server_address[1]
        folder = board.cfg.flows_root / "t"
        folder.mkdir(parents=True)
        (folder / "flow.json").write_text('{"name": "t", "steps": []}')
        (folder / "serve.json").write_text(
            json.dumps({"pid": os.getpid(), "port": port})
        )

    def close(self):
        if self.server:
            self.server.shutdown()


def _dead_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait(cond, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_the_flow_row_and_its_folded_rooms(board, browser):
    inst = FakeInstance(board)
    try:
        board.seed_post(
            "t #2 write", flow={"name": "t", "step": "write", "entrant": "A", "case": 2}
        )
        board.seed_post(
            "t #1 review",
            flow={"name": "t", "step": "review", "entrant": "A", "case": 1},
        )
        board.seed_post("plain room")
        page = browser.new_context().new_page()
        page.goto(board.url, wait_until="load")
        page.wait_for_selector(".flow[data-flow='t']", timeout=8000)
        row = page.locator(".flow[data-flow='t']")
        assert row.locator("a.flow-name").inner_text() == "t"
        assert row.locator("a.flow-name").get_attribute("href") == "/f/t/"
        assert row.locator(".flow-chip.you").inner_text() == "1 need you"
        assert row.locator(".flow-chip.run").inner_text() == "Running"
        assert row.locator("button.flow-switch").inner_text() == "Stop"
        assert row.locator(".flow-steps").inner_text() == "write → review → you"
        assert row.locator(".flow-sub").inner_text() == (
            "A room is working: #2 write · 2 open"
        )
        # 흐름의 방은 일반 목록에서 빠지고, 줄 아래에 접혀 있다 — 건 번호·단계 순
        assert page.locator("#posts .post").count() == 1
        assert "plain room" in page.inner_text("#posts")
        assert row.locator("summary").inner_text() == "2 rooms of this flow"
        assert not row.locator(".flow-rooms").evaluate("d => d.open")
        row.locator("summary").click()
        topics = row.locator(".flow-room-list .post-topic").all_inner_texts()
        assert topics == ["t #1 review", "t #2 write"]
    finally:
        inst.close()


def test_the_row_button_switches_the_flow(board, browser):
    inst = FakeInstance(board)
    try:
        page = browser.new_context().new_page()
        page.goto(board.url, wait_until="load")
        page.wait_for_selector(".flow[data-flow='t'] button.flow-switch", timeout=8000)
        row = page.locator(".flow[data-flow='t']")
        row.locator("button.flow-switch").click()
        assert _wait(lambda: row.locator(".flow-chip.stop").count() == 1)
        assert inst.running is False
        assert row.locator(".flow-chip.stop").inner_text() == "Stopped"
        assert row.locator("button.flow-switch").inner_text() == "Start"
        row.locator("button.flow-switch").click()
        assert _wait(lambda: row.locator(".flow-chip.run").count() == 1)
        assert inst.running is True
        assert row.locator(".flow-err").inner_text() == ""
    finally:
        inst.close()


def test_a_refused_switch_is_said_on_the_row(board, browser):
    FakeInstance(board, port=_dead_port())  # 살아 있다는 pid, 닿지 않는 포트
    page = browser.new_context().new_page()
    page.goto(board.url, wait_until="load")
    page.wait_for_selector(".flow[data-flow='t'] button.flow-switch", timeout=8000)
    row = page.locator(".flow[data-flow='t']")
    assert row.locator(".flow-chip.stop").inner_text() == "Not running"
    assert (
        row.locator(".flow-sub").inner_text() == "The flow instance is not answering."
    )
    row.locator("button.flow-switch").click()
    assert _wait(lambda: row.locator(".flow-err").inner_text() != "")
    assert row.locator(".flow-err").inner_text() == (
        "Not switched — the flow instance is not answering"
    )


def test_no_flow_section_without_flows(board, browser):
    board.seed_post("plain room")
    page = browser.new_context().new_page()
    page.goto(board.url, wait_until="load")
    page.wait_for_selector("#posts .post", timeout=8000)
    assert page.locator(".flow").count() == 0
    assert _wait(lambda: page.locator("#flows").is_hidden())


def test_a_stopped_row_hides_the_sentence_that_repeats_the_chip(board, browser):
    inst = FakeInstance(board)
    inst.running = False
    try:
        page = browser.new_context().new_page()
        page.goto(board.url, wait_until="load")
        page.wait_for_selector(".flow[data-flow='t'] .flow-chip.stop", timeout=8000)
        assert page.locator(".flow[data-flow='t'] .flow-sub").inner_text() == "2 open"
    finally:
        inst.close()


def test_a_flow_and_the_draft_open_in_this_tab(board, browser):
    inst = FakeInstance(board)
    try:
        ctx = browser.new_context()
        page = ctx.new_page()

        def opens(press: str, where: str) -> None:
            page.goto(board.url, wait_until="load")
            page.wait_for_selector(press, timeout=8000)
            assert not page.is_checked("#same-tab")  # 방만 고르는 체크박스다
            page.click(press)
            page.wait_for_url(board.url + where, timeout=8000)
            assert len(ctx.pages) == 1

        opens("a.flow-name", "f/t/")
        opens("#new-flow", "flows/new")
        draft = board.cfg.flows_root / ".draft" / "flow.json"
        draft.parent.mkdir(exist_ok=True)
        draft.write_text('{"name": "half", "steps": []}', encoding="utf-8")
        opens(".flow-open", "flows/new")
    finally:
        inst.close()
