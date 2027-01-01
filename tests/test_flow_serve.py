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
from test_flow_engine import Bench

from agent_board import osdep
from agent_board.flow.serve import LAP_SECONDS, WAKE_GRACE_SECONDS

BASE = "/f/t"  # 보드가 흐름 t 를 넘기는 길 — 화면의 링크·폼 주소가 단다


class Serve:
    def __init__(self, bench: Bench) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "agent_board.flow", "serve", "t"]
            + ["--port", "0", "--board", bench.board_url, "--base-path", BASE],
            cwd=bench.tmp,
            env=bench.env,
            stdout=subprocess.PIPE,
            **osdep.group_popen_kwargs(),
            text=True,
            encoding=osdep.TEXT_ENCODING,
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

    def wait_until(self, cond, what: str, seconds: float = 15) -> None:
        """문장은 곧 바뀐다(깨운 뒤 유예·바퀴) — 일어난 일(가짜 보드가 받은 요청 등)로 기다린다."""
        end = time.time() + seconds
        while time.time() < end:
            if cond():
                return
            time.sleep(0.1)
        raise AssertionError(
            f"{what} did not happen; sentence {self.state()['sentence']!r}"
        )

    def close(self) -> None:
        if self.proc.poll() is None:
            osdep.terminate(self.proc.pid)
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
    """방을 만들어 주는 가짜 보드 — 만든 글은 목록에 `flow` 소속과 함께 나온다. 띄우면(open) 그 글의 가짜 방이
    loopback 포트에 뜨고, 글 목록에 `status` "running" 과 그 `port` 가 실린다(보드가 web.json 에서 읽는 것처럼).

    보드와 방이 받은 요청은 `requests` 한 줄에 — 보드는 `"<메서드> <길>"`, 방은 `"<메서드> <글>:<길>"`. 본문은
    `bodies` 에(메서드 없이). `refuse` 는 그 요청 줄 → (코드, 본문)으로 거절을 흉내 낸다.
    보드는 `/s/…` 를 프록시하지 않는다(caddy 게이트웨이의 보드처럼) — 흐름 인스턴스는 방에 직접 말해야 한다."""

    def __init__(self, workspaces: Path) -> None:
        self.requests: list[str] = []
        self.created: list[dict] = []
        self.bodies: dict[str, object] = {}
        self.refuse: dict[str, tuple[int, dict]] = {}
        self.rooms: list[ThreadingHTTPServer] = []
        board_ = self

        class Handler(BaseHTTPRequestHandler):
            def answer(self, key: str, body) -> None:
                code, said = board_.refuse.get(key, (200, body))
                data = json.dumps(said).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                board_.requests.append(f"GET {self.path}")
                if self.path == "/api/posts":
                    self.answer(f"GET {self.path}", board_.created)
                else:  # 보드의 /s/… 는 방으로 넘기지 않는다
                    self.answer(f"GET {self.path}", None)

            def do_POST(self) -> None:
                board_.requests.append(f"POST {self.path}")
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size) or b"null")
                board_.bodies[self.path] = body
                key = f"POST {self.path}"
                if key in board_.refuse:  # 거절하면 아무것도 하지 않는다
                    self.answer(key, None)
                elif self.path == "/api/posts":
                    post_id = f"p{len(board_.created) + 1}"
                    ws = workspaces / post_id
                    ws.mkdir(parents=True)
                    post = {
                        **body,
                        "post_id": post_id,
                        "workspace": str(ws),
                        "status": "idle",
                        "port": None,
                    }
                    board_.created.append(post)
                    self.answer(key, post)
                elif self.path.endswith("/open"):
                    post_id = self.path.split("/")[3]
                    post = next(p for p in board_.created if p["post_id"] == post_id)
                    board_.live(post)
                    self.answer(key, {})
                else:
                    self.answer(key, {})

            def do_DELETE(self) -> None:  # 글 지우기 — 목록에서도 뺀다
                board_.requests.append(f"DELETE {self.path}")
                post_id = self.path.rsplit("/", 1)[1]
                board_.created[:] = [
                    p for p in board_.created if p["post_id"] != post_id
                ]
                self.answer(f"DELETE {self.path}", {})

            def log_message(self, fmt: str, *args) -> None:
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def live(self, post: dict, status: str = "running") -> dict:
        """그 글의 가짜 방을 띄운다 — health 는 busy false, input·stop 은 받기만. 글에 status 와 port 를 싣는다."""
        board_, post_id = self, post["post_id"]

        class Room(BaseHTTPRequestHandler):
            def answer(self, body) -> None:
                key = f"{self.command} {post_id}:{self.path}"
                code, said = board_.refuse.get(key, (200, body))
                data = json.dumps(said).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                board_.requests.append(f"GET {post_id}:{self.path}")
                self.answer({"busy": False})

            def do_POST(self) -> None:
                board_.requests.append(f"POST {post_id}:{self.path}")
                size = int(self.headers.get("Content-Length") or 0)
                board_.bodies[f"{post_id}:{self.path}"] = json.loads(
                    self.rfile.read(size) or b"null"
                )
                self.answer({"accepted": True})

            def log_message(self, fmt: str, *args) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Room)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.rooms.append(server)
        post.update(status=status, port=server.server_address[1])
        return post

    def close(self) -> None:
        for server in [self.server, *self.rooms]:
            server.shutdown()
            server.server_close()


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


@pytest.fixture
def fake_board(bench: Bench):
    fb = FakeBoard()
    bench.board_url = fb.url
    yield fb
    fb.close()


@pytest.fixture
def serve(bench: Bench):
    s = Serve(bench)
    yield s
    s.close()


def to_check(bench: Bench, text: str = "# Fix the parser") -> int:
    """새 건을 사람 단계 check 까지 — write·review 방이 보낸 것처럼."""
    n = bench.new(text)
    bench.send("write", n, note="wrote it")
    bench.send("review", n, "check", note="looks right")
    return n


# ── 흐름 화면 ──


def test_the_flow_screen_follows_the_mockup(bench: Bench, serve: Serve) -> None:
    a, b = to_check(bench), bench.new("# Second")
    bench.human(bench.new("# Third"), "drop", note="no")
    screen = serve.get("/")
    head = screen[
        screen.index("<div class='bar'>") : screen.index(
            "</div>", screen.index("<div class='bar'>")
        )
    ]
    assert "<h1>t</h1>" in head and "<span class='chip stop'>Stopped</span>" in head
    assert "action='/f/t/start'><button>Start</button>" in head
    assert "2 open · 1 need you" in head
    assert "<form method='post' action='/f/t/task'>" in screen
    assert "The flow is stopped. Tasks wait until you press Start." in screen
    cols = screen[screen.index("<div class='cols'>") :]
    order = [
        "<h2>write</h2>",
        "<h2>review</h2>",
        "<h2>check <span class='chip you'>you</span></h2>",
        "<h2>you <span class='chip you'>you</span></h2>",
        "<h2>done</h2>",
    ]
    places = [cols.index(x) for x in order]
    assert places == sorted(places)
    assert f"href='/f/t/case/{a}'>#{a} Fix the parser</a>" in cols
    assert f"href='/f/t/case/{b}'>#{b} Second</a>" in cols
    assert "<div class='col you'><h2>check" in cols
    assert "<summary>Steps and prompts</summary>" in screen and "<svg" in screen
    assert (
        "<b>2. review</b> <span class='mute'>local · m2 · sends to write, check</span>"
        in screen
    )
    assert "<b>4. you</b> <span class='mute'>you · sends to the end</span>" in screen
    assert "<pre>Review the change.</pre>" in screen
    assert (
        "<form method='get' action='/f/t/modify'><button>Modify</button></form>"
        in screen
    )
    assert f"Shared folder: {bench.dir / 'shared'}</p>" in screen


def test_stopped_hides_the_sentence_unless_it_carries_a_note(
    bench: Bench, serve: Serve
) -> None:
    serve.wait_for("Stopped")
    assert "class='sentence" not in serve.get("/")
    serve.call("POST", "/stop")  # 보드(127.0.0.1:9)에 닿지 못해 멈춤 메모가 붙는다
    serve.wait_for("Stopped — the board was not reachable to stop the rooms")
    assert (
        "<p class='sentence mute'>Stopped — the board was not reachable to stop the rooms</p>"
        in serve.get("/")
    )


def test_running_says_so_and_offers_stop(bench: Bench, serve: Serve) -> None:
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    screen = serve.get("/")
    assert "<span class='chip run'>Running</span>" in screen
    assert "action='/f/t/stop'><button>Stop</button>" in screen
    assert "Tasks wait until you press Start." not in screen


def test_api_state_is_the_engines_view_and_the_sentence(
    bench: Bench, serve: Serve
) -> None:
    to_check(bench)
    s = serve.state()
    assert (s["name"], s["open"], s["need_you"], s["running"]) == ("t", 1, 1, False)
    assert [x["name"] for x in s["steps"]] == ["write", "review", "check", "you"]
    assert s["sentence"] in ("Starting", "Stopped")


def test_add_task_makes_a_case_at_the_first_step_even_when_stopped(
    bench: Bench, serve: Serve
) -> None:
    code, _ = serve.call("POST", "/task", {"task": "# Speed it up\nthe index is slow"})
    assert code == 303
    v = bench.view_case(1)
    assert (v["state"], v["title"], v["body"]) == (
        "write",
        "Speed it up",
        "# Speed it up\nthe index is slow",
    )
    code, text = serve.call("POST", "/task", {"task": "  "})
    assert (code, json.loads(text)) == (409, {"detail": "Write the task first."})
    assert len(bench.view()["steps"][0]["cases"]) == 1


def test_the_text_of_tasks_and_notes_is_escaped(bench: Bench, serve: Serve) -> None:
    n = bench.new("<script>x</script>")
    bench.send("write", n, note="<b>bold</b>")
    assert "<script>x" not in serve.get("/")
    case = serve.get(f"/case/{n}")
    assert (
        "&lt;script&gt;x&lt;/script&gt;" in case and "&lt;b&gt;bold&lt;/b&gt;" in case
    )


def test_get_changes_nothing(bench: Bench, serve: Serve) -> None:
    n = to_check(bench)
    before = bench.events(n)
    for path in ("/", f"/case/{n}", "/api/state", f"/case/{n}/drop", "/task"):
        serve.call("GET", path)
    assert bench.events(n) == before and bench.state(n) == "check"


# ── 건 화면 ──


def test_the_case_screen_at_a_human_step_sends_to_each_place(
    bench: Bench, serve: Serve
) -> None:
    n = to_check(bench)
    screen = serve.get(f"/case/{n}")
    assert f"<h1>Task {n}</h1><span class='chip you'>check</span>" in screen
    assert "<h2>Task</h2><pre># Fix the parser</pre>" in screen
    form = screen[screen.index("<form class='decide'") : screen.index("</form>")]
    assert form.count("<textarea name='note'") == 1
    assert "Reason (needed for every button but Accept)" in form
    assert (
        f"<button formaction='/f/t/case/{n}/send' name='to' value='you'>Send to you</button>"
        in form
    )
    assert (
        f"<button formaction='/f/t/case/{n}/send' name='to' value='write'>Send to write</button>"
        in form
    )
    assert f"<button formaction='/f/t/case/{n}/drop'>Drop the task</button>" in form
    assert "/accept'" not in form  # Accept 는 마지막 단계에만
    written = screen[screen.index("<h2>Written so far</h2>") :]
    assert written.index("looks right") < written.index("wrote it")  # 새것이 위


def test_the_last_step_offers_accept_and_drop(bench: Bench, serve: Serve) -> None:
    n = to_check(bench)
    bench.human(n, "send", "you", note="ok")
    form = serve.get(f"/case/{n}")
    assert (
        f"<button class='primary' formaction='/f/t/case/{n}/accept'>Accept</button>"
        in form
    )
    assert "Send to" not in form and "/drop'>Drop the task" in form


def test_at_a_model_step_only_note_and_drop_are_offered(
    bench: Bench, serve: Serve
) -> None:
    n = bench.new()
    screen = serve.get(f"/case/{n}")
    assert "Not your turn — this task is at <b>write</b>." in screen
    assert "Reason (needed for every button)" in screen
    assert "Send to" not in screen and "/accept'" not in screen
    assert f"formaction='/f/t/case/{n}/note'>Add a note" in screen
    assert f"formaction='/f/t/case/{n}/drop'>Drop the task" in screen


def test_a_closed_case_says_done(bench: Bench, serve: Serve) -> None:
    n = bench.new()
    bench.human(n, "drop", note="no")
    screen = serve.get(f"/case/{n}")
    assert "<span class='chip'>done</span>" in screen and "This task is done." in screen
    assert "<form class='decide'" not in screen


def test_decisions_go_through_flow_as_the_person(bench: Bench, serve: Serve) -> None:
    n = to_check(bench)
    code, _ = serve.call("POST", f"/case/{n}/send", {"to": "you", "note": "ok"})
    assert code == 303 and bench.state(n) == "you"
    # Accept 는 글을 받지 않는다 — 칸에 적혀 있어도 넘기지 않고 받아들여진다
    code, _ = serve.call("POST", f"/case/{n}/accept", {"note": "typed anyway"})
    assert code == 303 and bench.state(n) == "closed"
    assert bench.events(n)[-1]["note"] == "Accepted."
    assert [e["by"] for e in bench.events(n)][-2:] == ["human", "human"]


def test_a_refused_decision_keeps_the_reason_and_says_why(
    bench: Bench, serve: Serve
) -> None:
    n = to_check(bench)
    code, screen = serve.call("POST", f"/case/{n}/send", {"to": "you", "note": " "})
    assert code == 409 and "<span class='err'>Write a reason first.</span>" in screen
    code, screen = serve.call("POST", f"/case/{n}/accept")
    assert code == 409 and "only the last step (you) accepts" in screen
    code, screen = serve.call(
        "POST", f"/case/{n}/send", {"to": "nope", "note": "kept text"}
    )
    assert code == 409 and "&#x27;nope&#x27; is not one of them" in screen
    assert ">kept text</textarea>" in screen
    assert bench.state(n) == "check"


def test_drop_from_a_model_step_closes_the_case(bench: Bench, serve: Serve) -> None:
    n = bench.new()
    code, _ = serve.call("POST", f"/case/{n}/drop", {"note": "not needed"})
    assert code == 303 and bench.state(n) == "closed"
    assert bench.events(n)[-1]["note"] == "not needed"


def test_an_unknown_case_or_command_is_404(bench: Bench, serve: Serve) -> None:
    assert serve.call("GET", "/case/9")[0] == 404
    n = bench.new()
    assert serve.call("POST", f"/case/{n}/return", {"note": "x"})[0] == 404


# ── 배차 바퀴 ──


def test_stopped_wakes_no_room(
    bench: Bench, fake_board: FakeBoard, serve: Serve
) -> None:
    bench.new()
    serve.wait_for("Stopped")
    # 화면·/api/state 는 답을 기다리는 방을 보려고 방 목록을 읽는다 — 그 밖의 요청(깨우기·만들기)은 없다
    assert set(fake_board.requests) <= {"GET /api/posts"}


def test_start_and_stop_switch_the_dispatch(
    bench: Bench, fake_board: FakeBoard, serve: Serve
) -> None:
    serve.wait_for("Stopped")
    assert serve.call("POST", "/start")[0] == 303
    assert (bench.dir / "state" / "started").exists() and serve.state()[
        "running"
    ] is True
    serve.wait_for("Nothing to do — add a task")
    assert "GET /api/posts" in fake_board.requests  # 켜면 곧바로 한 바퀴 돈다
    assert serve.call("POST", "/stop")[0] == 303
    assert not (bench.dir / "state" / "started").exists()
    serve.wait_for("Stopped")


def test_with_only_human_turns_the_lap_waits_for_you(
    bench: Bench, fake_board: FakeBoard, serve: Serve
) -> None:
    to_check(bench)
    serve.call("POST", "/start")
    serve.wait_for("Waiting for you: 1 task(s)")


def test_a_new_room_gets_the_steps_settings_and_step_md(bench: Bench) -> None:
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    n = bench.new()
    bench.send("write", n)  # review 의 차례 — 서버·모델·사고가 write 와 다르다
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_until(lambda: "POST p1:/api/input" in rb.requests, "the wake")
    finally:
        serve.close()
        rb.close()
    (post,) = rb.created
    assert post["flow"] == {"name": "t", "step": "review", "entrant": "A", "case": n}
    assert post["topic"] == f"t #{n} review"
    assert post["knobs"] == {
        "model": "m2",
        "auto_approve": True,
        "thinking": "on",
        "tools_off": "",
    }
    assert post["endpoint"] == "local"
    ws = Path(post["workspace"])
    assert (ws / "STEP.md").read_text(encoding="utf-8") == bench.ok(
        "step-text", step="review"
    )
    assert sorted(p.name for p in ws.iterdir()) == ["STEP.md", "tmp"]  # repo/ 없음
    assert (
        bench.dir / "shared"
    ).is_dir()  # 흐름의 공용 폴더 — 없으면 방을 준비할 때 만든다
    assert f"POST /api/posts/{post['post_id']}/open" in rb.requests
    assert rb.bodies[f"{post['post_id']}:/api/input"] == {
        "kind": "chat",
        "content": "Read STEP.md and run one cycle.",
    }


def test_the_oldest_case_at_a_model_step_goes_first(bench: Bench) -> None:
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    to_check(bench)  # 사람의 차례 — 건너뛴다
    second, third = bench.new(), bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_until(lambda: "POST p1:/api/input" in rb.requests, "the wake")
    finally:
        serve.close()
        rb.close()
    assert rb.created[0]["flow"]["case"] == second  # 가장 오래된 건이 먼저
    assert third


# ── Stop · Drop 이 일하는 방을 멈춘다 ──


class WorkingBoard(RoomBoard):
    """방 하나가 일하는 중인 가짜 보드 — 건 1 의 write 방."""

    def __init__(self, workspaces: Path) -> None:
        super().__init__(workspaces)
        self.created.append(
            self.live(
                {
                    "post_id": "p9",
                    "topic": "t #1 write",
                    "flow": {"name": "t", "step": "write", "entrant": "A", "case": 1},
                },
                "working",
            )
        )


def test_stop_stops_the_working_room_and_start_wakes_it_again(bench: Bench) -> None:
    wb = WorkingBoard(bench.tmp / "ws")
    bench.board_url = wb.url
    bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_for("A room is working: #1 write")
        assert serve.call("POST", "/stop")[0] == 303  # 멈춤 요청은 응답 전에 끝난다
        assert wb.bodies["p9:/api/stop"] == {
            "scope": "main"
        }  # 방 화면의 ■ 와 같은 요청
        serve.wait_for("Stopped")
        wb.created[-1]["status"] = "running"  # 턴이 멈춘 방
        serve.call("POST", "/start")
        serve.wait_until(  # 같은 방을 다시 깨워 잇는다
            lambda: "POST p9:/api/input" in wb.requests, "the wake"
        )
        assert "POST p9:/api/input" in wb.requests
    finally:
        serve.close()
        wb.close()
    assert bench.state(1) == "write"  # 장부는 그 단계에 그대로


def test_drop_stops_the_cases_working_room_and_the_lap_deletes_it(bench: Bench) -> None:
    wb = WorkingBoard(bench.tmp / "ws")
    bench.board_url = wb.url
    bench.new()
    serve = Serve(bench)
    try:
        code, _ = serve.call("POST", "/case/1/drop", {"note": "wrong idea"})
        assert code == 303 and bench.state(1) == "closed"
        assert wb.bodies["p9:/api/stop"] == {"scope": "main"}
        serve.call("POST", "/start")
        end = time.time() + 15
        while "DELETE /api/posts/p9" not in wb.requests and time.time() < end:
            time.sleep(0.1)
    finally:
        serve.close()
        wb.close()
    assert "DELETE /api/posts/p9" in wb.requests  # 닫힌 건의 방은 다음 바퀴가 지운다


def test_a_room_stop_that_fails_is_said(bench: Bench, serve: Serve) -> None:
    serve.call("POST", "/stop")  # 보드(127.0.0.1:9)에 닿지 못한다
    serve.wait_for("Stopped — the board was not reachable to stop the rooms")


# ── 인스턴스 ──


def test_the_instance_writes_serve_json_and_removes_it_on_sigterm(bench: Bench) -> None:
    serve = Serve(bench)
    marker = bench.dir / "serve.json"
    info = json.loads(marker.read_text(encoding="utf-8"))
    assert osdep.spawned(serve.proc.pid, info["pid"]) and info["port"] == serve.port
    serve.close()  # SIGTERM
    assert not marker.exists()


def test_an_instance_ends_when_its_flow_json_is_gone(
    bench: Bench, serve: Serve
) -> None:
    (bench.dir / "flow.json").unlink()
    try:
        serve.call("POST", "/start")  # 바퀴를 깨운다 — 다음 바퀴가 본다
    except OSError:
        pass  # 바퀴가 먼저 보고 서버를 멈췄다 — 끊긴 답도 같은 결과
    serve.proc.wait(timeout=15)
    assert not (bench.dir / "serve.json").exists()


def test_the_breadcrumbs_lead_to_the_board_and_the_flow(
    bench: Bench, serve: Serve
) -> None:
    n = bench.new()
    assert "<a href='/'>Board</a> › <a href='/f/t/'>t</a></div>" in serve.get("/")
    assert (
        f"<a href='/'>Board</a> › <a href='/f/t/'>t</a> › Task {n}</div>"
        in serve.get(f"/case/{n}")
    )


def test_the_flow_screen_asks_for_the_name_before_deleting(
    bench: Bench, serve: Serve
) -> None:
    screen = serve.get("/")
    assert (
        "<input type='hidden' name='delete' value='1'><button>Delete flow…</button>"
        in screen
    )
    asking = serve.get("/?delete=1&error=That+is+not+the+flow%27s+name.")
    assert "Type the flow's name to confirm." in asking
    assert "<form class='btns' method='post' action='/f/t/delete'>" in asking
    assert "name='name' style='flex:1 1 160px' placeholder='t'>" in asking
    assert "<span class='err'>That is not the flow&#x27;s name.</span>" in asking
    assert "location.reload" not in asking  # 이름을 쓰는 동안 다시 그리지 않는다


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
    bench = Bench(tmp_path)
    serve = Serve(bench)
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
    bench = Bench(tmp_path)
    serve = Serve(bench)
    started = bench.dir / "state" / "started"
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


# ── 답을 기다리는 방 (명세 7-2) ──


class AskingBoard(RoomBoard):
    """건 1 의 write 방이 사람에게 물어 답을 기다린다 — 런은 끝나 status 는 running, awaiting_input 은 참."""

    def __init__(self, workspaces: Path) -> None:
        super().__init__(workspaces)
        self.created.append(
            {
                **self.live(
                    {
                        "post_id": "p7",
                        "topic": "t #1 write",
                        "flow": {
                            "name": "t",
                            "step": "write",
                            "entrant": "A",
                            "case": 1,
                        },
                    }
                ),
                "awaiting_input": True,
            }
        )


@pytest.mark.parametrize("status", ["running", "working"])
def test_a_room_waiting_for_an_answer_is_not_woken_and_holds_the_flow(
    bench: Bench, status: str
) -> None:
    """질문 중인 방은 status 가 무엇으로 보고되든(런을 끝냈으면 running, 제자리 대기면 working) 깨우지 않고,
    그동안 다른 건(여기서는 방이 없는 건 2)도 진행하지 않는다."""
    ab = AskingBoard(bench.tmp / "ws")
    ab.created[-1]["status"] = status
    bench.board_url = ab.url
    bench.new()
    bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_for("Waiting for your answer: #1 write")
        s = serve.state()
        assert s["need_you"] == 1 and s["waiting"] == {"1": "p7"}
    finally:
        serve.close()
        ab.close()
    assert not [
        r for r in ab.requests if r.startswith("POST")
    ]  # 깨우지도, 새 방을 만들지도 않는다


def test_the_screens_link_to_the_room_waiting_for_an_answer(bench: Bench) -> None:
    ab = AskingBoard(bench.tmp / "ws")
    bench.board_url = ab.url
    bench.new()
    serve = Serve(bench)
    try:
        link = "<a class='chip you' href='/s/p7/'>waiting for your answer</a>"
        screen = serve.get("/")
        assert f"#1 Fix the parser</a> {link}</li>" in screen
        assert "1 open · 1 need you" in screen
        case = serve.get("/case/1")
        assert f"<span class='chip'>write</span> {link}</div>" in case
        assert "Send to" not in case and "/accept'" not in case  # 사람 단계가 아니다
        assert "formaction='/f/t/case/1/drop'>Drop the task" in case
    finally:
        serve.close()
        ab.close()


def test_a_task_added_behind_the_instance_is_seen_by_the_next_lap_within_seconds(
    bench: Bench, fake_board: FakeBoard, serve: Serve
) -> None:
    """바퀴 간격 5 초 — 인스턴스를 거치지 않고(깨우지 않고) 생긴 일도 곧 본다(방을 만들려다 가짜 보드에 거절된다)."""
    serve.call("POST", "/start")
    serve.wait_for("Nothing to do — add a task")
    bench.new()  # 엔진을 직접 — 인스턴스의 바퀴를 깨우지 않는다
    end = time.time() + 8
    while (
        serve.state()["sentence"] == "Nothing to do — add a task" and time.time() < end
    ):
        time.sleep(0.2)
    assert serve.state()["sentence"] != "Nothing to do — add a task"
    assert "POST /api/posts" in fake_board.requests


def test_a_board_refusal_says_what_was_refused(
    bench: Bench, fake_board: FakeBoard, serve: Serve
) -> None:
    """가짜 보드는 POST 를 404 로 거절한다 — 방을 만들다 거절되면 그 까닭을 말한다(닿지 않는다가 아니다)."""
    bench.new()
    serve.call("POST", "/start")
    serve.wait_for("Could not create the room for #1 write: HTTP 404")


def test_the_boards_detail_is_the_reason(bench: Bench) -> None:
    rb = RoomBoard(bench.tmp / "ws")
    rb.refuse = {"POST /api/posts": (400, {"detail": "The model m has no dialect."})}
    bench.board_url = rb.url
    bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_for(
            "Could not create the room for #1 write: The model m has no dialect."
        )
    finally:
        serve.close()
        rb.close()


def test_a_room_that_ended_without_sending_is_woken_once_more(bench: Bench) -> None:
    """명세 7-4 — 가짜 보드의 방은 깨우면 곧 일을 마친 것처럼 보인다(running), 건은 그 단계에 그대로.

    ① Start 직후 바퀴가 곧바로 다시 돌아도(재현한 경합) 유예 안이라 같은 방을 또 깨우지 않는다 ② 유예 뒤에는
    한 번 더 깨우고, 그래도 "보내지 않고 끝났다" — 이제 깨우지 않고 need you 에 세고 링크, 다른 건은 진행 ③ 사람이 말을
    걸어 working 이면 일하는 방이다 ④ 답을 기다리면 7-2 가 먼저 ⑤ Stop → Start 는 다시 깨운다."""
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_for(
            "A room is working: #1 write", 4
        )  # 유예 안 — 깨운 방은 일하는 중
        assert rb.requests.count("POST p1:/api/input") == 1
        again = "POST p1:/api/input"
        serve.wait_until(lambda: rb.requests.count(again) == 2, "the second wake", 20)
        assert rb.bodies["p1:/api/input"]["content"] == (
            "The last cycle ended without sending. If work is left, finish it; "
            "then run `flow next` and end the cycle as it says."
        )
        s = serve.state()  # 사람에게는 아직 보이지 않는다
        assert (s["need_you"], s["ended"]) == (0, {})
        serve.wait_for("Ended without sending: #1 write", 20)
        s = serve.state()
        assert (s["need_you"], s["ended"], s["waiting"]) == (1, {"1": "p1"}, {})
        link = "<a class='chip you' href='/s/p1/'>ended without sending</a>"
        assert f"#1 Fix the parser</a> {link}</li>" in serve.get("/")
        assert f"<span class='chip'>write</span> {link}</div>" in serve.get("/case/1")
        # 다른 건은 계속 간다
        bench.new("# Second")
        serve.call("POST", "/task", {"task": "# Third"})  # 바퀴를 곧바로 깨운다
        serve.wait_for(  # 바퀴 한 바퀴(LAP_SECONDS)를 기다려야 지난다 — 느린 러너에서 6초는 빠듯했다
            "A room is working: #2 write · Ended without sending: #1 write", 15
        )
        assert rb.requests.count("POST p2:/api/input") == 1
        assert rb.requests.count("POST p1:/api/input") == 2
        # 사람이 그 방에 말을 걸었다 — working 이면 일하는 방이다(한 번에 방 하나)
        rb.created[0]["status"] = "working"
        time.sleep(WAKE_GRACE_SECONDS + LAP_SECONDS + 1)  # 건 2 의 유예가 지난다
        assert serve.state()["sentence"] == "A room is working: #1 write"
        assert rb.requests.count("POST p2:/api/input") == 1 and len(rb.created) == 2
        rb.created[0]["status"] = "running"
        rb.created[0]["awaiting_input"] = True  # 답을 기다리면 7-2 가 먼저
        serve.wait_for("Waiting for your answer: #1 write", 8)
        s = serve.state()
        assert s["waiting"] == {"1": "p1"} and "1" not in s["ended"]
        rb.created[0]["awaiting_input"] = False
        # Stop → Start 는 다시 깨우는 길이다
        serve.call("POST", "/stop")
        serve.call("POST", "/start")
        end = time.time() + 15
        while rb.requests.count("POST p1:/api/input") < 3 and time.time() < end:
            time.sleep(0.2)
        assert rb.requests.count("POST p1:/api/input") == 3
    finally:
        serve.close()
        rb.close()


def test_a_refusal_with_a_reason_says_the_boards_sentence(bench: Bench) -> None:
    """보드의 사유 dict 는 사람의 문장(message)을 함께 준다 — 흐름은 보드 화면과 같은 그 문장을 보인다."""
    rb = RoomBoard(bench.tmp / "ws")
    said = "Model 'm' has no dialect binding on server 'local' — set it in ⚙ admin"
    detail = {
        "reason": "dialect_unbound",
        "model": "m",
        "endpoint": "local",
        "message": said,
    }
    rb.refuse = {"POST /api/posts": (400, {"detail": detail})}
    bench.board_url = rb.url
    bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_for(f"Could not create the room for #1 write: {said}")
    finally:
        serve.close()
        rb.close()


def test_the_instance_talks_to_rooms_directly_never_through_the_boards_s(
    bench: Bench,
) -> None:
    """게이트웨이와 무관하게 — 새 방 → 깨우기 → send → 다음 단계의 새 방 → Stop 이 일하는 방을 멈춘다. 보드에는
    보드의 일(글 목록·만들기·띄우기)만 묻고, 방에는 그 포트로 직접 말한다. 보드의 `/s/…` 는 한 번도 부르지 않는다
    (caddy 게이트웨이의 보드에는 그 프록시가 없다)."""
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    n = bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_until(
            lambda: "POST p1:/api/input" in rb.requests, "the wake of write"
        )
        assert "GET p1:/api/health" in rb.requests  # 준비 확인도 방에 직접
        bench.send("write", n)  # 방이 보낸 것처럼
        serve.wait_until(
            lambda: "POST p2:/api/input" in rb.requests, "the wake of review"
        )
        rb.created[1]["status"] = "working"
        serve.call("POST", "/stop")
        assert rb.bodies["p2:/api/stop"] == {"scope": "main"}
    finally:
        serve.close()
        rb.close()
    assert not [r for r in rb.requests if " /s/" in r]


def test_a_room_that_refuses_or_does_not_answer_says_so(bench: Bench) -> None:
    """깨우기를 방이 거절하면 방이 말한 까닭, 방에 닿지 못하면 "the room did not answer" — "Board is not reachable" 이 아니다."""
    rb = RoomBoard(bench.tmp / "ws")
    rb.refuse = {"POST p1:/api/input": (400, {"detail": "unknown kind 'x'"})}
    bench.board_url = rb.url
    bench.new()
    serve = Serve(bench)
    try:
        serve.call("POST", "/start")
        serve.wait_for("Could not wake #1 write: unknown kind 'x'")
        rb.rooms[0].shutdown()  # 방이 그 사이 내려갔다(글 목록은 아직 running·port)
        rb.rooms[0].server_close()
        serve.call("POST", "/task", {"task": "# poke"})  # 바퀴를 곧바로 깨운다
        serve.wait_for("Could not wake #1 write: the room did not answer")
    finally:
        serve.close()
        rb.close()


# ── 바깥의 검토자: /api/case/… (JSON) ──


def call_json(serve: Serve, method: str, path: str, body, kind="application/json"):
    """JSON 요청 하나 → ``(코드, 답 JSON 또는 글)``."""
    conn = http.client.HTTPConnection(serve.host, serve.port, timeout=30)
    data = body if isinstance(body, str) else json.dumps(body)
    conn.request(method, path, body=data, headers={"Content-Type": kind})
    r = conn.getresponse()
    text = r.read().decode()
    conn.close()
    try:
        return r.status, json.loads(text)
    except ValueError:
        return r.status, text


def test_the_case_api_reads_the_engines_view(bench: Bench, serve: Serve) -> None:
    n = to_check(bench)
    code, view = call_json(serve, "GET", f"/api/case/{n}", "")
    assert code == 200 and view == bench.view_case(n)
    assert call_json(serve, "GET", "/api/case/9", "") == (
        404,
        {"error": "there is no case #9"},
    )


def test_send_and_note_through_the_api(bench: Bench, serve: Serve) -> None:
    n = to_check(bench)
    path = f"/api/case/{n}"
    assert call_json(serve, "POST", f"{path}/note", {"note": "Reviewed by AI. ok"}) == (
        200,
        {"state": "check"},
    )
    assert bench.view_case(n)["noted"] is True
    assert serve.state()["steps"][2]["cases"][0]["noted"] is True
    assert call_json(
        serve, "POST", f"{path}/send", {"to": "write", "note": "redo"}
    ) == (
        200,
        {"state": "write"},
    )
    assert bench.events(n)[-1]["note"] == "redo"


def test_the_api_refuses_with_the_screens_sentences(bench: Bench, serve: Serve) -> None:
    n = to_check(bench)
    path = f"/api/case/{n}"
    assert call_json(serve, "POST", f"{path}/note", {"note": " "}) == (
        409,
        {"error": "Write a reason first."},
    )
    code, said = call_json(serve, "POST", f"{path}/send", {"to": "nope", "note": "x"})
    assert code == 409 and "'nope' is not one of them" in said["error"]
    assert call_json(serve, "POST", f"{path}/send", "to=you", kind="text/plain") == (
        415,
        {"error": "Send JSON (Content-Type: application/json)."},
    )
    for bad in ("{", "[1]"):
        assert call_json(serve, "POST", f"{path}/send", bad) == (
            400,
            {"error": "The body is not a JSON object."},
        )
    assert (
        call_json(serve, "POST", f"{path}/accept", {})[0] == 404
    )  # 승인·버림은 사람의 버튼으로만
    assert call_json(serve, "POST", f"{path}/drop", {"note": "x"})[0] == 404
    assert bench.state(n) == "check" and len(bench.events(n)) == 2


def test_add_a_note_on_the_screen(bench: Bench, serve: Serve) -> None:
    n = bench.new()  # 모델 단계 — 사람 차례가 아니어도 의견은 된다
    screen = serve.get(f"/case/{n}")
    assert "Reason (needed for every button)" in screen
    assert screen.index("/note'>Add a note</button>") < screen.index("Drop the task")
    code, text = serve.call("POST", f"/case/{n}/note", {"note": " "})
    assert code == 409 and "<span class='err'>Write a reason first.</span>" in text
    conn = http.client.HTTPConnection(serve.host, serve.port, timeout=30)
    conn.request(
        "POST",
        f"/case/{n}/note",
        body="note=Reviewed+by+AI.",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    r = conn.getresponse()
    assert (r.status, r.getheader("Location")) == (
        303,
        f"/f/t/case/{n}",
    )  # 그 건 화면으로
    conn.close()
    screen = serve.get(f"/case/{n}")
    assert "<b>note</b> <span class='mute'>at write</span>" in screen
    assert (
        f"<h1>Task {n}</h1><span class='chip'>write</span> <span class='chip'>note</span>"
        in screen
    )
    assert f"#{n} Fix the parser</a> <span class='chip'>note</span></li>" in serve.get(
        "/"
    )


def test_add_a_note_at_a_human_step_sits_after_the_sends(
    bench: Bench, serve: Serve
) -> None:
    n = to_check(bench)
    screen = serve.get(f"/case/{n}")
    assert (
        screen.index("Send to write</button>")
        < screen.index("Add a note</button>")
        < screen.index("Drop the task</button>")
    )


def test_the_flow_screen_offers_save_as_preset(bench: Bench, serve: Serve) -> None:
    """흐름 화면의 Steps and prompts 안 — 보드로 가는 폼. 같은 이름의 내 프리셋이 있으면 Replace."""
    form = (
        "<form method='post' action='/f/t/save-preset' style='margin:8px 0 0'><button>"
    )
    assert form + "Save as preset</button></form>" in serve.get("/")
    mine = bench.dir.parent / ".presets"
    mine.mkdir()
    (mine / "t.json").write_text("{}", encoding="utf-8")
    assert form + "Replace preset t</button></form>" in serve.get("/")
