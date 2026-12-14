"""흐름 인스턴스(`python -m agent_board.flow serve`) 시험 — 보드·모델·네트워크 없이. 서버는 포트 0 으로 하위 프로세스로 띄운다.

배차 바퀴가 닿는 보드는 이 시험 안의 가짜 보드(받은 요청을 적기만 한다)이거나, 닿지 않는 주소다.
"""

from __future__ import annotations

import http.client
import json
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from test_flow_engine import (
    FIX,
    TEST_FAILS_ON_MAIN,
    Lab,
    answering_seed,
    returns_of,
    small,
    small_to_review,
)

BASE = "/f/t"  # 보드가 흐름 t 를 넘기는 길 — 화면의 링크·폼 주소가 단다


class Serve:
    def __init__(self, lab: Lab) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "agent_board.flow", "serve", "t"]
            + ["--port", "0", "--board", lab.board_url, "--base-path", BASE],
            cwd=lab.tmp,
            env=lab.env,
            stdout=subprocess.PIPE,
            text=True,
        )
        line = self.proc.stdout.readline()
        assert "listening on" in line, line
        self.host, port = line.split("//")[-1].strip().split(":")
        self.port = int(port)

    def call(self, method: str, path: str, form: dict | None = None) -> tuple[int, str]:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        body = urllib.parse.urlencode(form or {})
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        conn.request(
            method, path, body=body if method == "POST" else None, headers=headers
        )
        r = conn.getresponse()
        text = r.read().decode()
        conn.close()
        return r.status, text

    def get(self, path: str) -> str:
        code, text = self.call("GET", path)
        assert code == 200, (code, text)
        return text

    def state(self) -> dict:
        return json.loads(self.get("/api/state"))

    def wait_for(self, sentence: str, seconds: float = 15) -> None:
        end = time.time() + seconds
        while time.time() < end:
            if self.state()["sentence"] == sentence:
                return
            time.sleep(0.1)
        raise AssertionError(
            f"sentence stayed {self.state()['sentence']!r}, not {sentence!r}"
        )

    def close(self) -> None:
        self.proc.terminate()
        self.proc.wait(timeout=10)


class FakeBoard:
    """요청을 적기만 하는 보드 — 방 목록은 언제나 비어 있다."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        seen = self.requests

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                seen.append(f"GET {self.path}")
                data = b"[]"
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self) -> None:
                seen.append(f"POST {self.path}")
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, fmt: str, *args) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()


class RoomBoard:
    """방을 만들어 주는 가짜 보드 — 만든 글은 목록에 `flow` 소속과 함께 나오고, 방은 곧바로 준비돼 있다."""

    def __init__(self, workspaces: Path) -> None:
        self.requests: list[str] = []
        self.created: list[dict] = []
        self.bodies: dict[str, object] = {}  # 경로 → 마지막으로 받은 본문
        seen, created, bodies = self.requests, self.created, self.bodies

        class Handler(BaseHTTPRequestHandler):
            def reply(self, body) -> None:
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                seen.append(f"GET {self.path}")
                if self.path == "/api/posts":
                    self.reply(created)
                else:  # /s/<id>/api/health
                    self.reply({"busy": False})

            def do_POST(self) -> None:
                seen.append(f"POST {self.path}")
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"null")
                bodies[self.path] = body
                if self.path == "/api/posts":
                    post_id = f"p{len(created) + 1}"
                    ws = workspaces / post_id
                    ws.mkdir(parents=True)
                    post = {
                        **body,
                        "post_id": post_id,
                        "workspace": str(ws),
                        "status": "running",
                    }
                    created.append(post)
                    self.reply(post)
                else:
                    self.reply({})

            def log_message(self, fmt: str, *args) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


@pytest.fixture
def fake_board(lab: Lab):
    fb = FakeBoard()
    lab.board_url = fb.url
    yield fb
    fb.close()


@pytest.fixture
def serve(lab: Lab):
    s = Serve(lab)
    yield s
    s.close()


def ledger_rows(lab: Lab) -> tuple[list, list]:
    db = lab.db()
    return (
        [tuple(r) for r in db.execute("SELECT * FROM cases ORDER BY n")],
        [tuple(r) for r in db.execute("SELECT * FROM events ORDER BY id")],
    )


def test_flow_screen_shows_open_cases_by_step(lab: Lab, serve: Serve) -> None:
    for _ in range(3):
        lab.start()
    lab.say_nothing(1)
    lab.report(3)
    html = serve.get("/")
    assert (
        html.index("<h2>report") < html.index("<h2>verify") < html.index("<h2>approve")
    )
    assert "#1 " not in html  # 닫힌 건은 없다
    assert (
        html.index("<h2>report")
        < html.index("#2 (untitled)")
        < html.index("<h2>verify")
    )
    assert (
        html.index("<h2>verify") < html.index("#3 problem 3") < html.index("<h2>patch")
    )
    assert "<h2>approve <span class='chip'>you</span></h2>" in html


def test_api_state_and_screen_agree(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.say_nothing(1)
    lab.start()
    lab.to_review(
        2, {**FIX, **TEST_FAILS_ON_MAIN}
    )  # security — 실패하는 테스트가 있어야 한다
    lab.to_approve(2)
    lab.start()
    s = serve.state()
    assert (s["needs_you"], s["open"], s["open_cases"], s["closed"]) == (1, 2, 3, 1)
    assert [c["n"] for col in s["steps"] for c in col["cases"]] == [3, 2]
    html = serve.get("/")
    assert "Needs you: 1" in html and "Open cases 2 of 3 · Closed 1" in html
    assert s["sentence"] in html


def test_case_buttons_follow_the_state(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.to_review(1, FIX)
    html = serve.get("/case/1")
    assert "Your decision" not in html and "formaction='/f/t/case/1/" not in html
    lab.to_approve(1)
    html = serve.get("/case/1")
    for cmd in ("accept", "return", "drop"):
        assert f"formaction='/f/t/case/1/{cmd}'" in html
    assert (
        "Checked by script" in html
        and "<span class='chip script'>script</span>" in html
    )
    assert "<span class='chip'>model · reviewer</span>" in html
    assert "+1" in html and "pkg/a.py" in html  # Changes


def test_accept_pushes_and_closes_like_forge(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    code, _ = serve.call("POST", "/case/1/accept")
    assert code == 303
    assert lab.state(1) == "closed" and lab.pushed()
    assert (lab.last(1)["name"], lab.last(1)["role"]) == ("approve accept", "human")


def test_the_case_screen_shows_where_the_change_went(lab: Lab, serve: Serve) -> None:
    answering_seed(lab)
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    assert serve.call("POST", "/case/1/accept")[0] == 303
    html = serve.get("/case/1")
    assert "http://gerrit.example.invalid/c/project/+/101" in html


def test_return_needs_a_reason(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    before = ledger_rows(lab)
    code, text = serve.call("POST", "/case/1/return", {"note": "  "})
    assert code == 409 and "usage: forge return FILE" in text
    assert ledger_rows(lab) == before
    code, _ = serve.call("POST", "/case/1/return", {"note": "rename it"})
    assert code == 303 and lab.state(1) == "patch"
    assert lab.last(1)["note"] == "rename it"


def test_a_command_the_state_does_not_allow_is_409(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.report(1)
    before = ledger_rows(lab)
    code, text = serve.call("POST", "/case/1/accept")
    assert code == 409
    assert "case #1 is at the verify step, the patcher room&#x27;s turn" in text
    assert ledger_rows(lab) == before
    assert (
        serve.call("POST", "/case/1/start")[0] == 404
    )  # 엔진의 읽기 명령은 길이 아니다
    assert ledger_rows(lab) == before


def test_text_written_by_models_is_escaped(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.act("finder", 1, "submit", note="# <script>alert(1)</script>\n\n<b>bold</b>")
    for path in ("/", "/case/1"):
        html = serve.get(path)
        assert "<script>alert(1)" not in html and "<b>bold" not in html
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_get_changes_nothing(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    before = ledger_rows(lab)
    started = lab.dir / "state" / "started"
    for path in ("/", "/case/1", "/api/state", "/case/1/accept", "/start"):
        serve.call("GET", path)
    assert ledger_rows(lab) == before and not started.exists()


def test_stopped_wakes_no_room_and_starts_no_case(
    lab: Lab, fake_board: FakeBoard, serve: Serve
) -> None:
    serve.wait_for("Stopped")
    assert fake_board.requests == []
    assert ledger_rows(lab) == ([], [])
    assert serve.state()["running"] is False


def test_start_and_stop_switch_the_dispatch(
    lab: Lab, fake_board: FakeBoard, serve: Serve
) -> None:
    serve.wait_for("Stopped")
    assert serve.call("POST", "/start")[0] == 303
    assert (lab.dir / "state" / "started").exists() and serve.state()["running"] is True
    end = time.time() + 15
    while "GET /api/posts" not in fake_board.requests and time.time() < end:
        time.sleep(0.1)
    assert "GET /api/posts" in fake_board.requests  # 켜면 곧바로 한 바퀴 돈다
    assert serve.call("POST", "/stop")[0] == 303
    assert (
        not (lab.dir / "state" / "started").exists()
        and serve.state()["running"] is False
    )


def test_human_column_is_highlighted_only_with_a_case(lab: Lab, serve: Serve) -> None:
    html = serve.get("/")
    assert "<div class='col you'>" not in html  # 빈 approve·needs-human 열
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    html = serve.get("/")
    assert "<div class='col you'><h2>approve <span class='chip'>you</span></h2>" in html
    assert "<div class='col'><h2>needs-human <span class='chip'>you</span></h2>" in html


def set_lab(lab: Lab, old: str, new: str) -> None:
    toml = lab.dir / "lab.toml"
    text = toml.read_text()
    assert text.count(old) == 1, old
    toml.write_text(text.replace(old, new))


def test_a_refused_start_says_the_engines_reason(
    lab: Lab, fake_board: FakeBoard, serve: Serve
) -> None:
    set_lab(lab, "open_cases = 3", "open_cases = 0")
    serve.call("POST", "/start")
    serve.wait_for("0 cases are open (limit 0); a new case waits until one closes")


def test_a_start_failing_for_another_reason_says_that_reason(
    lab: Lab, fake_board: FakeBoard, serve: Serve
) -> None:
    set_lab(lab, 'areas = [".", "sub"]', "areas = []")
    serve.call("POST", "/start")
    serve.wait_for("ZeroDivisionError: integer division or modulo by zero")


def test_a_new_room_is_created_with_its_flow_and_prepared(lab: Lab) -> None:
    """옛 `bin/new-room` 의 일: 글을 소속과 함께 만들고, 그 작업 폴더에 ROLE.md·repo/·tmp/ 를 준비하고, 깨운다."""
    rb = RoomBoard(lab.tmp / "ws")
    lab.board_url = rb.url
    serve = Serve(lab)
    try:
        serve.call("POST", "/start")
        serve.wait_for("Woke #1 finder")
    finally:
        serve.close()
        rb.close()
    (post,) = rb.created
    assert post["flow"] == {"name": "t", "role": "finder", "case": 1}
    assert post["topic"] == "t #1 finder"
    assert post["knobs"] == {"model": "m1", "auto_approve": True, "thinking": "on"}
    assert post["endpoint"] == "local"
    ws = Path(post["workspace"])
    assert "## Your commands" in (ws / "ROLE.md").read_text()
    assert (ws / "repo" / ".git").is_dir() and (ws / "tmp").is_dir()
    assert not list(ws.glob(".forge-*"))  # 표식 파일은 만들지 않는다
    assert f"POST /api/posts/{post['post_id']}/open" in rb.requests
    assert f"POST /s/{post['post_id']}/api/input" in rb.requests


def test_one_form_carries_the_reason_for_all_commands(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    html = serve.get("/case/1")
    assert html.count("<form class='decide'") == 1
    assert html.count("<textarea name='note'") == 1
    assert "placeholder='Reason (needed for Return and Drop)'" in html
    form = html[
        html.index("<form class='decide'") : html.index(
            "</form>", html.index("<form class='decide'")
        )
    ]
    for cmd in ("accept", "return", "drop"):
        assert f"formaction='/f/t/case/1/{cmd}'" in form
    assert (
        "<button formaction='/f/t/case/1/accept' class=primary>Accept and push to Gerrit</button>"
        in form
    )
    # 왼쪽 열: Checked by script·Changes, 오른쪽 열: Written by models, 그 아래 History
    order = [
        "<div class='two'><div>",
        "<h2>Checked by script</h2>",
        "<h2>Changes</h2>",
        "</div><div>",
        "<h2>Written by models</h2>",
        "<h2>History</h2>",
    ]
    places = [html.index(x) for x in order]
    assert places == sorted(places)
    # 같은 칸의 글을 보낸 accept — 글을 받지 않는 명령이라 엔진에 넘기지 않고, 받아들여진다
    code, _ = serve.call("POST", "/case/1/accept", {"note": "typed before deciding"})
    assert code == 303 and lab.state(1) == "closed"


# ── 요청 출처(흐름 화면) ──

EVIL = "https://evil.example"


def _flow_call(
    serve: Serve, method: str, path: str, headers: dict, body: str = ""
) -> int:
    conn = http.client.HTTPConnection(serve.host, serve.port, timeout=30)
    conn.putrequest(method, path, skip_host=True)
    for k, v in {"Content-Length": str(len(body)), **headers}.items():
        conn.putheader(k, v)
    conn.endheaders(body.encode() if body else None)
    status = conn.getresponse().status
    conn.close()
    return status


def test_the_flow_screen_refuses_a_spoofed_host(tmp_path):
    lab = Lab(tmp_path)
    serve = Serve(lab)
    try:
        assert (
            _flow_call(serve, "GET", "/api/state", {"Host": "evil.example:8791"}) == 403
        )
        assert (
            _flow_call(serve, "GET", "/api/state", {"Host": f"localhost:{serve.port}"})
            == 200
        )
    finally:
        serve.close()


def test_the_flow_screen_refuses_a_form_from_another_site(tmp_path):
    lab = Lab(tmp_path)
    serve = Serve(lab)
    started = lab.dir / "state" / "started"
    try:
        headers = {
            "Host": f"127.0.0.1:{serve.port}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        assert _flow_call(serve, "POST", "/start", {**headers, "Origin": EVIL}) == 403
        assert not started.exists()
        same = {**headers, "Origin": f"http://127.0.0.1:{serve.port}"}
        assert _flow_call(serve, "POST", "/start", same) == 303
        assert started.exists()
    finally:
        serve.close()


# ── Stop ──


class WorkingBoard(RoomBoard):
    """방 하나가 일하는 중인 가짜 보드 — 건 1 의 finder 방."""

    def __init__(self, workspaces: Path) -> None:
        super().__init__(workspaces)
        self.created.append(
            {
                "post_id": "p9",
                "topic": "t #1 finder",
                "flow": {"name": "t", "role": "finder", "case": 1},
                "status": "working",
            }
        )


def test_stop_stops_the_working_room_and_start_wakes_it_again(lab: Lab) -> None:
    wb = WorkingBoard(lab.tmp / "ws")
    lab.board_url = wb.url
    lab.start()
    serve = Serve(lab)
    try:
        serve.call("POST", "/start")
        serve.wait_for("A room is working: #1 finder")
        assert serve.call("POST", "/stop")[0] == 303  # 멈춤 요청은 응답 전에 끝난다
        assert "POST /s/p9/api/stop" in wb.requests  # 방 화면의 ■ 와 같은 요청
        assert wb.bodies["/s/p9/api/stop"] == {"scope": "main"}
        serve.wait_for("Stopped")
        wb.created[-1]["status"] = "running"  # 턴이 멈춘 방
        serve.call("POST", "/start")
        serve.wait_for("Woke #1 finder")  # 같은 방을 다시 깨워 잇는다
        assert "POST /s/p9/api/input" in wb.requests
    finally:
        serve.close()
        wb.close()
    assert lab.state(1) == "report"  # 장부는 그 단계에 그대로


def test_a_room_stop_that_fails_is_said(lab: Lab, serve: Serve) -> None:
    serve.call("POST", "/stop")  # 보드(127.0.0.1:9)에 닿지 못한다
    serve.wait_for("Stopped — the board was not reachable to stop the rooms")


def test_stop_ends_a_running_script_without_a_verdict(lab: Lab) -> None:
    finished = lab.tmp / "slow-step-finished"  # 끝까지 돌았다면 생긴다
    toml = lab.dir / "lab.toml"
    step = json.dumps(["sh", "-c", f"sleep 3; touch {finished}"])
    toml.write_text(
        toml.read_text()
        + f'\n[[ci.step]]\nname = "slow"\nwhen = ["pkg/slow"]\ncmd = {step}\n'
    )
    lab.start()
    lab.to_review(1, {**FIX, "pkg/slow.py": "S = 1\n"})
    lab.act("reviewer", 1, "accept", note="ok")
    assert lab.state(1) == "ci"
    rb = RoomBoard(lab.tmp / "ws")  # 닿는 보드, 방은 없다
    lab.board_url = rb.url
    serve = Serve(lab)
    try:
        serve.call("POST", "/start")
        serve.wait_for("Script step is running: #1 ci")
        serve.call("POST", "/stop")
        serve.wait_for("Stopped")
        time.sleep(5)  # 끊기지 않았다면 그 사이 단계가 끝나 판정이 적혔을 것이다
        assert not finished.exists()
        assert lab.state(1) == "ci"
        assert not [e for e in lab.events(1) if e["name"].startswith("ci ")]
        serve.call("POST", "/start")
        serve.wait_for(
            "Script step is running: #1 ci"
        )  # 끊긴 판정은 다음 바퀴에 다시 돈다
        serve.call("POST", "/stop")
    finally:
        serve.close()
        rb.close()
    assert not [e for e in lab.events(1) if e["name"].startswith("ci ")]


def test_the_instance_writes_serve_json_and_removes_it_on_sigterm(lab: Lab) -> None:
    serve = Serve(lab)
    marker = lab.dir / "serve.json"
    assert json.loads(marker.read_text()) == {"pid": serve.proc.pid, "port": serve.port}
    serve.close()  # SIGTERM
    assert not marker.exists()


def test_the_screens_carry_the_base_path(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.report(1)
    html = serve.get("/")
    assert "action='/f/t/stop'" not in html and "action='/f/t/start'" in html
    assert "href='/f/t/case/1'" in html
    assert "href='/f/t/'" in serve.get("/case/1")
    code, _ = serve.call("POST", "/start")
    assert code == 303


def test_the_breadcrumbs_lead_to_the_board_and_the_flow(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.report(1)
    html = serve.get("/")
    crumbs = html[
        html.index("<div class='crumbs'>") : html.index("<div class='frame'>")
    ]
    assert "<a href='/'>agent-board</a>" in crumbs  # base path 밖 — 보드의 목록
    assert "<a href='/f/t/'>t flow</a>" in crumbs
    case = serve.get("/case/1")
    crumbs = case[
        case.index("<div class='crumbs'>") : case.index("<div class='frame'>")
    ]
    assert "<a href='/f/t/'>t flow</a>" in crumbs and "<span>#1</span>" in crumbs


def test_the_case_screen_says_whose_turn_it_is(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.report(1)
    html = serve.get("/case/1")
    assert "Not your turn — this case is at <b>verify</b>." in html
    assert "Your decision" not in html
    lab.act("patcher", 1, "return", note="no")
    lab.act("finder", 1, "nothing", note="withdrawn")
    html = serve.get("/case/1")
    assert "This case is closed." in html and "Not your turn" not in html


def test_the_case_screen_shows_the_assignment_where_lens_and_area_were(
    lab: Lab, serve: Serve
) -> None:
    lab.start()
    html = serve.get("/case/1")
    # 첫 줄만 — 시안의 한 줄을 지킨다(이미 낸 제목 목록은 finder 의 것, 전문은 forge show)
    assert (
        "step: <b style='color:var(--fg)'>report</b> · this cycle's lens: refactor; "
        "this cycle's area: files directly in `pkg/` (not its sub-directories)</p>"
    ) in html.replace("&#x27;", "'")
    assert "look for:" not in html and "lens: refactor · area:" not in html


def test_several_destinations_give_one_return_button_each(
    lab: Lab, serve: Serve
) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    lab.act("reviewer", 1, "accept", note="ok")
    lab.ci()
    html = serve.get("/case/1")
    for b in ("report", "patch"):
        assert (
            f"<button formaction='/f/t/case/1/return' name='to' value='{b}'>Return to {b}</button>"
            in html
        )
    assert "placeholder='Reason (needed for Return and Drop)'" in html
    code, _ = serve.call("POST", "/case/1/return", {"note": "redo", "to": "report"})
    assert code == 303 and lab.state(1) == "report"
    assert returns_of(lab, 1)[-1] == ("approve return", "report", "report")


def test_the_flow_screen_header_and_columns_follow_the_mockup(
    lab: Lab, serve: Serve
) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    html = serve.get("/")
    assert "<span class='chip stop'>Stopped</span>" in html
    assert "<span class='chip you'>Needs you: 1</span>" in html
    assert "<h2>verify <span class='mute'>patcher</span></h2>" in html
    assert "<h2>ci <span class='chip script'>script</span></h2>" in html
    assert "Open cases 1 of 3 · Closed 0" in html
    case = serve.get("/case/1")
    assert "placeholder='Reason (needed for Return and Drop)'" in case
    assert "(summary → approve, " in case  # 접힌 기록의 (from → to, age)


def test_a_refused_decision_keeps_the_reason_and_says_why(
    lab: Lab, serve: Serve
) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    code, html = serve.call("POST", "/case/1/return", {"note": "   "})
    assert code == 409 and "<span class='err'>usage: forge return FILE</span>" in html


def test_decision_buttons_carry_the_tables_labels(lab: Lab, serve: Serve) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    html = serve.get("/case/1")
    assert "class=primary>Accept and push to Gerrit</button>" in html  # 표의 글자
    assert ">Return to patcher</button>" in html
    assert ">Drop</button>" in html  # 글자가 없는 명령은 이름 그대로
    assert (
        "placeholder='Reason (needed for Return and Drop)'" in html
    )  # 사유 칸은 명령 이름


def test_an_edited_flow_folders_label_wins(lab: Lab, serve: Serve) -> None:
    lab.edit_table('return = "Return to patcher"', 'return = "Send back <b>"')
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    assert ">Send back &lt;b&gt;</button>" in serve.get("/case/1")


# ── 흐름 지우기 (4b-1) ───────────────────────────────────────────────────


def test_the_flow_screen_asks_for_the_name_before_deleting(
    lab: Lab, serve: Serve
) -> None:
    html = serve.get("/")
    assert "<a class='mute' href='/f/t/?delete=1'>Delete flow…</a>" in html
    asking = serve.get("/?delete=1&error=Type+t+to+delete+it")
    assert "Type the flow's name to confirm." in asking
    assert "<form class='btns' method='post' action='/f/t/delete'>" in asking
    assert "<input name='name' placeholder='t'" in asking
    assert "<span class='err'>Type t to delete it</span>" in asking
    assert "location.reload" not in asking  # 이름을 쓰는 동안 다시 그리지 않는다


def test_an_instance_ends_when_its_lab_toml_is_gone(lab: Lab, serve: Serve) -> None:
    (lab.dir / "lab.toml").unlink()
    serve.call("POST", "/start")  # 바퀴를 깨운다 — 다음 바퀴가 본다
    serve.proc.wait(timeout=15)
    assert not (lab.dir / "serve.json").exists()


def test_a_disabled_button_looks_disabled_even_when_primary(
    lab: Lab, serve: Serve
) -> None:
    """꺼진 버튼은 시안의 꺼진 버튼처럼(흐린 보통 버튼) — `primary` 여도 파랗지 않다(초안 화면도 같은 판 스타일)."""
    style = "button:disabled, button.primary:disabled { background:var(--panel)"
    assert style in serve.get("/")
