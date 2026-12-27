"""글의 작업 폴더에서 시작하는 건의 배차 바퀴(v1.67.0) — 복사해 만들고, 기다리고, 지우고, Accept 하면 보통 글로.

보드는 진짜다(복제·지우기·보통 글로 바꾸기가 임시 폴더에서 실제로 돈다). 방만 가짜라 모델을 부르지 않는다. 바퀴는 이
프로세스에서 한 번씩 돌린다. 흐름은 `test_flow_files.FLOW` — read(머지) → design(투표) → build(하나) → you(사람)."""

from __future__ import annotations

import copy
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
from test_flow_files import COPY, FLOW, part, start, vote
from test_flow_merge import Rooms
from test_flow_modify import _servers
from test_flow_serve import Serve

from agent_board import clone, instances, knobs_spec
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.flow import dispatch, serve
from agent_board.store import Store

PROJECT = {"main.py": "v0", "docs/a.md": "read me", ".env": "A=1"}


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
    def post(self, files: dict[str, str], topic: str = "My project") -> str:
        """보통 글 하나 — 파일과 대화가 있다."""
        post_id = self.store.create_post(topic=topic, endpoint="local").post_id
        for name, text in {**files, ".agent-cli/talk": "secret"}.items():
            path = self.ws(post_id) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return post_id

    def of_the_flow(self, who: str = "") -> list:
        """흐름의 방들(``who`` 는 `build/A`) — 오래된 것부터."""
        found = [p for p in self.store.list_posts() if p.flow]
        if who:
            found = [p for p in found if name_of(p) == who]
        return sorted(found, key=lambda p: p.created_at)

    def plain(self) -> dict[str, str]:
        """보통 글들 — id → 제목."""
        return {p.post_id: p.topic for p in self.store.list_posts() if not p.flow}

    def files(self, post_id: str) -> dict[str, str]:
        """그 글의 파일들 — 대화와 엔진이 놓은 것(`STEP.md`·`tmp/`)은 뺀다."""
        ws = self.ws(post_id)
        return {
            p.relative_to(ws).as_posix(): p.read_text()
            for p in ws.rglob("*")
            if p.is_file()
            and p.relative_to(ws).parts[0] not in (".agent-cli", "STEP.md", "tmp")
        }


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

    def write(self, who: str, text: str) -> None:
        (self.board.ws(self.room(who)) / "main.py").write_text(text)

    def main(self, post_id: str) -> str:
        return self.board.files(post_id)["main.py"]

    # ── 단계 하나를 지난다 ──
    def read(self, n: int) -> None:
        self.woken("read/A", "read/B")
        for e in "AB":
            part(self, f"read/{e}", n)

    def design(self, n: int, votes: str = "BB") -> None:
        self.woken("design/A", "design/B")
        for e in "AB":
            self.write(f"design/{e}", f"design {e}")
        vote(self, n, votes)

    def build(self, n: int, to: str = "you", text: str = "built") -> None:
        self.woken("build/A")
        self.write("build/A", text)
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


# ── 복사본에서 시작한다 ──


def test_a_task_goes_through_and_its_files_become_a_post(lab: Lab) -> None:
    source = lab.board.post(PROJECT)
    n = start(lab, source)
    lab.read(n)
    for post in lab.board.of_the_flow():
        assert lab.board.files(post.post_id) == PROJECT
        ws = lab.board.ws(post.post_id)
        assert not (ws / ".agent-cli" / "talk").exists()  # 대화는 복사하지 않는다
        assert COPY in (ws / "STEP.md").read_text()
    lab.write("read/A", "a note in a room")  # 머지의 방이 고친 것은 넘어가지 않는다
    lab.woken("design/A", "design/B")
    assert lab.main(lab.room("design/A")) == lab.main(lab.room("design/B")) == "v0"
    lab.write("design/A", "design A")
    lab.write("design/B", "design B")
    vote(lab, n, "BB")
    lab.woken("build/A")
    assert lab.main(lab.room("build/A")) == "design B"
    lab.write("build/A", "built")
    part(lab, "build/A", n, "you")
    kept = lab.room("build/A")
    lab.human(n, "accept")
    assert lab.lap() == "Nothing to do — add a task"
    assert lab.board.of_the_flow() == []
    assert lab.board.plain() == {source: "My project", kept: "Fix it"}
    assert lab.board.files(kept) == {**PROJECT, "main.py": "built"}
    assert not (lab.board.ws(kept) / "STEP.md").exists()
    assert lab.view_case(n)["files"]["result"] == kept
    assert lab.board.files(source) == PROJECT  # 원본은 그대로
    assert (lab.board.ws(source) / ".agent-cli" / "talk").read_text() == "secret"


def test_back_is_the_same_room_and_forward_is_a_new_copy(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.design(n)
    designs = [p.post_id for p in lab.board.of_the_flow() if p.flow["step"] == "design"]
    lab.build(n, "design")
    old = lab.room("build/A")
    lab.woken("design/A", "design/B")
    again = [p.post_id for p in lab.board.of_the_flow() if p.flow["step"] == "design"]
    assert again == designs  # 되돌아온 방은 있던 방 — 파일도 그대로
    assert lab.main(designs[0]) == "design A"
    lab.write("design/A", "better A")
    vote(lab, n, "AA")
    lab.woken("build/A")
    (new,) = lab.board.of_the_flow("build/A")
    assert new.post_id != old and lab.main(new.post_id) == "better A"
    assert not lab.board.ws(old).exists()


def test_rounds_of_a_vote_wake_the_same_rooms(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.design(n, "AB")
    before = [p.post_id for p in lab.board.of_the_flow()]
    lab.woken("design/A", "design/B")
    assert [p.post_id for p in lab.board.of_the_flow()] == before
    assert lab.main(lab.room("design/B")) == "design B"


def test_the_old_room_stays_until_the_folder_moves_on(tmp_path, monkeypatch, lab):
    """build 가 보낸 뒤 머지를 거쳐 다시 build 로 — 옛 방이 지금의 폴더라 새 방은 거기서 복사하고, 새 방이 보내면 지운다."""
    lab.board.close()
    flow = copy.deepcopy(FLOW)
    del flow["steps"][1]
    flow["steps"][1]["to"] = ["read", "you"]
    flow["steps"][2]["to"] = ["read"]
    here = tmp_path / "other"
    here.mkdir()
    two = _lab(here, monkeypatch, flow)
    try:
        n = start(two, two.board.post(PROJECT))
        two.read(n)
        two.build(n)
        old = two.room("build/A")
        two.human(n, "send", "read", note="again")
        two.read(n)
        two.woken("build/A")
        rooms = [p.post_id for p in two.board.of_the_flow("build/A")]
        assert rooms[0] == old and len(rooms) == 2
        assert two.main(rooms[1]) == "built"
        two.write("build/A", "built twice")
        assert two.main(old) == "built"
        part(two, "build/A", n, "you")
        two.lap()
        assert [p.post_id for p in two.board.of_the_flow("build/A")] == rooms[1:]
        two.human(n, "accept")
        two.lap()
        assert two.main(two.view_case(n)["files"]["result"]) == "built twice"
    finally:
        two.board.close()


# ── 기다리기와 실패 ──


@pytest.fixture
def gate(monkeypatch):
    """복사를 붙잡아 둔다 — 놓을 때까지 끝나지 않는다."""
    gate = threading.Event()
    real = clone.clone_paths

    def slow(*a, **kw):
        assert gate.wait(20)
        return real(*a, **kw)

    monkeypatch.setattr(clone, "clone_paths", slow)
    yield gate
    gate.set()


def test_a_room_being_copied_is_not_woken(lab: Lab, gate) -> None:
    start(lab, lab.board.post(PROJECT))
    said = "Copying files for #1 read A; Copying files for #1 read B"
    assert [lab.lap() for _ in range(3)] == [said] * 3
    assert lab.board.woken == [] and len(lab.board.of_the_flow()) == 2
    # 인스턴스가 다시 떠도 이어 기다린다
    lab.inst = serve.Instance("t", lab.board.url, "/f/t")
    assert lab.lap() == said
    gate.set()
    lab.woken("read/A", "read/B")
    assert len(lab.board.of_the_flow()) == 2


def test_a_copy_nobody_remembers_is_made_again(lab: Lab, gate) -> None:
    """보드가 도중에 다시 뜨면 작업을 잊는다 — 반쪽일 수 있는 방은 깨우지 않고 다시 만든다."""
    start(lab, lab.board.post(PROJECT))
    lab.lap()
    before = {p.post_id for p in lab.board.of_the_flow()}
    gate.set()
    jobs = lab.board.app.state.clone_jobs
    while any(map(jobs.running, before)):
        time.sleep(0.01)
    jobs._jobs.clear()
    lab.lap()
    assert not before & {p.post_id for p in lab.board.of_the_flow()}
    lab.woken("read/A", "read/B")


def test_a_failed_copy_is_said_and_not_tried_until_start(lab: Lab, monkeypatch) -> None:
    tries, real = [], clone.clone_paths

    def full(*a, **kw):
        tries.append(1)
        raise OSError("No space left on device")

    monkeypatch.setattr(clone, "clone_paths", full)
    start(lab, lab.board.post(PROJECT))
    failed = "Could not create the room for #1 read A: No space left on device"
    lab.until(lambda: lab.lap().startswith(failed), "the failure")
    lab.until(lambda: lab.lap().count("No space left") == 2, "both failures")
    for _ in range(3):
        lab.lap()
    assert len(tries) == 2 and lab.board.of_the_flow() == []
    monkeypatch.setattr(clone, "clone_paths", real)
    lab.inst.switch(True)
    lab.woken("read/A", "read/B")


def test_a_source_that_is_gone_is_refused_with_the_reason(lab: Lab) -> None:
    start(lab, "nope")
    said = "Could not create the room for #1 read A: clone source not found"
    assert lab.lap().startswith(said)


def test_a_folder_room_deleted_by_hand_is_said(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.design(n)
    lab.board.store.delete(lab.room("design/B"))
    assert lab.lap() == (
        "Could not create the room for #1 build: "
        "the room that held the task's files is gone"
    )


def test_nothing_is_copied_while_the_sending_room_still_works(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.design(n)
    lab.board.status(lab.room("design/B"), busy=True)
    assert lab.lap() == "A room is working: #1 design B"
    assert lab.board.of_the_flow("build/A") == []
    lab.write("design/B", "last words")
    lab.board.status(lab.room("design/B"))
    lab.woken("build/A")
    assert lab.main(lab.room("build/A")) == "last words"


def test_a_step_md_that_is_a_link_in_the_post_is_not_written_through(lab: Lab) -> None:
    source = lab.board.post(PROJECT)
    outside = lab.tmp / "outside.md"
    outside.write_text("mine")
    (lab.board.ws(source) / "STEP.md").symlink_to(outside)
    start(lab, source)
    lab.woken("read/A", "read/B")
    assert outside.read_text() == "mine"


def test_a_task_that_moves_during_the_lap_is_taken_by_the_next(
    lab: Lab, monkeypatch
) -> None:
    """바퀴가 `view` 를 읽은 뒤에 건이 다음 단계로 갔다 — 옛 지금의 폴더로 방을 만들지 않는다."""
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.woken("design/A", "design/B")
    lab.write("design/B", "design B")
    real = serve.command

    def vote_first(name, *args, **kw):
        if args == ("todo",):
            monkeypatch.setattr(serve, "command", real)
            vote(lab, n, "BB")
        return real(name, *args, **kw)

    monkeypatch.setattr(serve, "command", vote_first)
    lab.lap()
    assert lab.state(n) == "build" and lab.board.of_the_flow("build/A") == []
    lab.woken("build/A")
    assert lab.main(lab.room("build/A")) == "design B"


def test_the_old_room_is_not_what_the_screen_shows(lab: Lab) -> None:
    """같은 (건, 단계, 참가자)의 방이 둘인 동안, 화면이 보는 것은 지금 일하는 새 방이다."""
    case = {
        "n": 1,
        "title": "x",
        "files": {
            "at": {"step": "build", "entrant": "A", "since": 3},
            "since": {"build": 8},
        },
    }
    view = {"steps": [{**FLOW["steps"][2], "cases": [case]}]}
    who = {"case": 1, "step": "build", "entrant": "A", "status": "running"}
    new = {**who, "post_id": "new", "since": 8, "awaiting_input": True}
    old = {**who, "post_id": "old", "since": 3, "awaiting_input": False}
    assert lab.inst.look([new, old], view)["waiting"] == {"1": "new"}


# ── 닫기 ──


def _at_you(lab: Lab) -> tuple[int, str]:
    source = lab.board.post(PROJECT)
    n = start(lab, source)
    lab.read(n)
    lab.design(n)
    lab.build(n)
    lab.lap()
    return n, source


def test_drop_deletes_every_room_and_leaves_the_post(lab: Lab) -> None:
    n, source = _at_you(lab)
    lab.human(n, "drop", note="no")
    lab.lap()
    assert lab.board.of_the_flow() == []
    assert lab.board.plain() == {source: "My project"}
    assert lab.board.files(source) == PROJECT


def test_accept_keeps_the_result_even_when_the_flow_is_stopped(lab: Lab) -> None:
    n, _source = _at_you(lab)
    (lab.dir / "state" / "started").unlink()
    lab.human(n, "accept")
    assert lab.lap() == "Stopped"
    assert sorted(lab.board.plain().values()) == ["Fix it", "My project"]
    lab.inst.switch(True)
    lab.lap()
    assert lab.board.of_the_flow() == []


def test_a_room_that_cannot_be_kept_yet_is_not_deleted(lab: Lab, monkeypatch) -> None:
    n, _source = _at_you(lab)
    kept = lab.room("build/A")
    lab.human(n, "accept")
    real = lab.board.store.release

    def locked(*a):
        raise OSError("database is locked")

    monkeypatch.setattr(lab.board.store, "release", locked)
    with pytest.raises(serve.Refused):
        lab.lap()
    assert lab.board.store.get(kept).flow
    monkeypatch.setattr(lab.board.store, "release", real)
    lab.lap()
    assert lab.board.plain()[kept] == "Fix it"


def test_an_accept_in_the_middle_of_a_lap_loses_nothing(lab: Lab, monkeypatch) -> None:
    """바퀴가 `view` 를 읽은 뒤, 방 목록을 읽기 바로 앞에 Accept 가 온다 — 그 바퀴에서는 아직 열린 건이다."""
    n, _source = _at_you(lab)
    kept = lab.room("build/A")
    real = serve.rooms

    def accept_first(*a):
        monkeypatch.setattr(serve, "rooms", real)
        lab.human(n, "accept")
        return real(*a)

    monkeypatch.setattr(serve, "rooms", accept_first)
    lab.lap()
    assert lab.board.store.get(kept) is not None
    lab.lap()
    assert lab.board.plain()[kept] == "Fix it" and lab.board.of_the_flow() == []


def test_a_result_whose_room_was_deleted_by_hand_is_let_go(lab: Lab) -> None:
    n, source = _at_you(lab)
    lab.board.store.delete(lab.room("build/A"))
    lab.human(n, "accept")
    assert lab.lap() == "Nothing to do — add a task"
    assert lab.view_case(n)["files"]["result"] is None
    assert lab.board.plain() == {source: "My project"}


# ── 고치기 ──


def _modify(lab: Lab, flow: dict) -> None:
    (lab.dir / "state" / "started").unlink()
    c = TestClient(lab.board.app, base_url="http://localhost")
    r = c.post("/f/t/modify", json=flow, headers={"Origin": "http://localhost"})
    assert r.status_code == 200, r.text


def test_the_folder_now_stays_when_its_model_is_removed(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.design(n)  # B 의 결과가 간다
    flow = copy.deepcopy(FLOW)
    design = flow["steps"][1]
    design["models"] = design["models"][:1]
    del design["ends"], design["rounds"]
    _modify(lab, flow)
    lab.inst.switch(True)
    lab.woken("build/A")
    assert lab.main(lab.room("build/A")) == "design B"


def test_modify_writes_the_same_lines_about_files(lab: Lab) -> None:
    start(lab, lab.board.post(PROJECT))
    lab.woken("read/A", "read/B")
    before = (lab.board.ws(lab.room("read/A")) / "STEP.md").read_text()
    assert COPY in before
    _modify(lab, FLOW)
    assert (lab.board.ws(lab.room("read/A")) / "STEP.md").read_text() == before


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


def test_a_task_is_started_from_an_ordinary_post(lab: Lab, screen, gate) -> None:
    source = lab.board.post(PROJECT, "A <b> project")
    code, _ = screen("/task", {"task": "# Fix it", "from": source})
    assert code == 303
    assert lab.view_case(1)["files"]["source"] == source
    lab.lap()  # 흐름의 방 둘이 복사되는 중이다
    body = {"topic": "Clone", "knobs": {"model": "m"}, "endpoint": "local"}
    body |= {"clone_from": source, "clone_files": True}
    clone_id = dispatch.board(lab.board.url, "POST", "/api/posts", body)["post_id"]
    page = screen("/")[1]
    options = page[page.index("<select name='from'") : page.index("</select>")]
    assert options.endswith(
        "<option value=''>Nothing — rooms start empty</option>"
        f"<option value='{source}'>A &lt;b&gt; project</option>"
        "<option value='folder'>A folder on this computer…</option>"
    )
    for bad in ("nope", clone_id, lab.room("read/A")):
        code, said = screen("/task", {"task": "# Second", "from": bad})
        assert code == 409 and "That post is gone or is still being cloned." in said
    gate.set()  # 다 복사되면 복제한 글은 고를 수 있고, 흐름의 방은 여전히 아니다
    lab.woken("read/A", "read/B")
    page = screen("/")[1]
    options = page[page.index("<select name='from'") : page.index("</select>")]
    assert clone_id in options and lab.room("read/A") not in options
    assert screen("/task", {"task": "# x", "from": lab.room("read/A")})[0] == 409
    assert screen("/task", {"task": "# Plain", "from": ""})[0] == 303
    assert "files" not in lab.view_case(2)


def test_the_task_screen_says_where_the_files_are(lab: Lab, screen) -> None:
    source = lab.board.post(PROJECT)
    n = start(lab, source)

    def lines() -> str:
        page = screen(f"/case/{n}")[1]
        return page[page.index("<div>Started from") : page.index("<h2>Task</h2>")]

    assert lines().startswith("<div>Started from: My project</div><section>")
    lab.read(n)
    lab.design(n)
    room = lab.room("design/B")
    now = f"<div>Files now: <a href='/s/{room}/'>design/B</a></div>"
    assert now in lines()
    lab.build(n)
    kept = lab.room("build/A")
    assert f"<div>Files now: <a href='/s/{kept}/'>build</a></div>" in lines()
    lab.human(n, "accept")
    assert "Files now" not in lines() and "Result" not in lines()
    lab.lap()
    assert f"<div>Result: <a href='/s/{kept}/'>Fix it</a></div>" in lines()
    lab.board.store.delete(source)
    lab.board.store.delete(kept)
    assert lines().startswith("<div>Started from: a deleted post</div><section>")
    plain = lab.new()
    assert "Started from" not in screen(f"/case/{plain}")[1]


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
