"""보드가 흐름을 비춘다 (v1.53.0) — 흐름의 목록(`GET /api/flows`), 인스턴스를 띄우고 잇고 되살리기,
흐름 화면으로 가는 길(`/f/<이름>/…`).

흐름은 시험 안의 흐름 폴더(`tests/test_flow_engine.py` 의 `Lab` — `<tmp>/flows/t`)이고, 보드가 띄우는
인스턴스는 그 `Lab` 의 엔진 사본(패키지 전체)을 `PYTHONPATH` 로 부른다. 모델·네트워크는 쓰지 않는다.
보드가 띄운 인스턴스는 별도 세션이라 시험이 끝날 때 serve.json 의 pid 로 직접 거둔다."""

from __future__ import annotations

import asyncio
import html
import json
import os
import shutil
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch, _registry
from test_flow_engine import FIX, Lab

from agent_board import drafts as drafts_mod
from agent_board import flows as flows_mod
from agent_board import instances
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.flows import Flows
from agent_board.store import Store

BOARD_URL = "http://localhost"


def _config(tmp_path) -> Config:
    return Config(
        data_dir=tmp_path,  # 흐름의 뿌리 = <tmp>/flows — Lab 이 만드는 곳
        workspaces_root=tmp_path / "ws",
        models_json=_registry(tmp_path),
        agent_cli_config_json=tmp_path / "config.json",
        self_url="http://127.0.0.1:9",  # 흐름에 줄 보드 주소 — 시험의 흐름은 배차를 켜지 않는다
    )


def _app(tmp_path):
    cfg = _config(tmp_path)
    return create_app(
        cfg,
        store=Store(cfg.db_path),
        orchestrator=FakeOrch(),
        keepalive=FakeKeepalive(),
    )


def _pid(lab: Lab) -> int | None:
    try:
        return json.loads((lab.dir / "serve.json").read_text())["pid"]
    except (OSError, ValueError):
        return None


def _kill(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 10
    while instances.pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)


def _wait_pid(lab: Lab, other_than: int | None = None) -> int:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        pid = _pid(lab)
        if pid and pid != other_than and instances.pid_alive(pid):
            return pid
        time.sleep(0.05)
    raise AssertionError("no flow instance came up")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    lab = Lab(tmp_path)
    # 보드가 띄우는 인스턴스는 이 Lab 의 엔진 사본을 부른다
    for k, v in lab.env.items():
        monkeypatch.setenv(k, v)
    yield lab
    pid = _pid(lab)
    if pid:
        _kill(pid)  # 이 시험이 띄운 인스턴스


def test_the_folders_are_the_list(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    (row,) = c.get("/api/flows").json()
    assert row["name"] == "t" and row["url"] == "/f/t/" and row["problem"] is None
    assert (row["flow"], row["running"], row["open"]) == ("code-improve", False, 0)
    assert row["sentence"] == "Stopped"
    _kill(_pid(lab))
    shutil.rmtree(lab.dir)
    assert c.get("/api/flows").json() == []


def test_the_row_counts_open_cases_and_human_turns(tmp_path, lab):
    lab.start()
    lab.to_review(1, FIX)
    lab.act("reviewer", 1, "accept", note="ok")
    lab.ci()
    lab.act("approver", 1, "submit", note="summary")
    lab.start()
    (row,) = TestClient(_app(tmp_path), base_url=BOARD_URL).get("/api/flows").json()
    assert (row["open"], row["needs_you"], row["open_cases"]) == (2, 1, 3)


def test_boot_spawns_a_dead_instance_and_adopts_a_live_one(tmp_path, lab):
    with TestClient(_app(tmp_path), base_url=BOARD_URL):
        first = _wait_pid(lab)
    assert instances.pid_alive(first)  # 보드가 내려가도 산다
    with TestClient(_app(tmp_path), base_url=BOARD_URL) as c:
        c.get("/api/flows")
        assert _pid(lab) == first  # 살아 있는 것을 그대로 잇는다


def test_a_killed_instance_comes_back_on_a_request_and_on_the_list(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    assert c.get("/f/t/").status_code == 200
    first = _pid(lab)
    _kill(first)
    assert c.get("/f/t/").status_code == 200  # 길에서 되살린다
    second = _wait_pid(lab, other_than=first)
    _kill(second)
    assert c.get("/api/flows").json()[0]["problem"] is None  # 목록에서 되살린다
    assert _wait_pid(lab, other_than=second) != second


def test_one_spawn_for_concurrent_requests(tmp_path, lab):
    f = Flows(_config(tmp_path))

    async def both():
        try:
            return await asyncio.gather(f.ensure("t"), f.ensure("t"))
        finally:
            await f.aclose()

    a, b = asyncio.run(both())
    assert a == b
    assert (lab.dir / "serve.log").read_text().count("listening on") == 1


def test_the_flow_screens_work_under_f(tmp_path, lab):
    lab.start()
    lab.to_review(1, FIX)
    lab.act("reviewer", 1, "accept", note="ok")
    lab.ci()
    lab.act("approver", 1, "submit", note="summary")
    c = TestClient(_app(tmp_path), base_url=BOARD_URL, follow_redirects=False)
    assert c.get("/f/t").headers["location"] == "/f/t/"
    html = c.get("/f/t/").text
    assert "href='/f/t/case/1'" in html and "action='/f/t/start'" in html
    assert "formaction='/f/t/case/1/accept'" in c.get("/f/t/case/1").text
    same = {"Origin": BOARD_URL}  # 브라우저의 같은 출처 — 보드가 Origin 을 떼고 넘긴다
    r = c.post("/f/t/start", headers=same)
    assert (r.status_code, r.headers["location"]) == (303, "/f/t/")
    assert (lab.dir / "state" / "started").exists()
    r = c.post("/f/t/stop", headers=same)
    assert r.status_code == 303 and not (lab.dir / "state" / "started").exists()
    r = c.post("/f/t/case/1/accept", headers=same)
    assert (r.status_code, r.headers["location"]) == (303, "/f/t/case/1")
    assert lab.state(1) == "closed"
    assert (
        c.post("/f/t/start", headers={"Origin": "https://evil.example"}).status_code
        == 403
    )


def test_port_and_board_in_lab_toml_show_on_the_row(tmp_path, lab):
    toml = lab.dir / "lab.toml"
    toml.write_text("port = 8791\n" + toml.read_text())
    (row,) = TestClient(_app(tmp_path), base_url=BOARD_URL).get("/api/flows").json()
    assert "`port` and `board` are given by the board now" in row["problem"]


def test_python_310_starts_no_instance_and_says_why(tmp_path, lab, monkeypatch):
    monkeypatch.setattr(flows_mod, "PYTHON", (3, 10, 14))
    (row,) = TestClient(_app(tmp_path), base_url=BOARD_URL).get("/api/flows").json()
    assert row["problem"] == "Flows need Python 3.11 or newer; this is Python 3.10."
    assert _pid(lab) is None


def test_an_unknown_flow_is_404(tmp_path, lab):
    assert (
        TestClient(_app(tmp_path), base_url=BOARD_URL).get("/f/nope/").status_code
        == 404
    )


def test_f_goes_through_the_board_under_the_caddy_gateway_too(tmp_path, lab):
    cfg = _config(tmp_path)
    cfg.gateway = (
        "caddy"  # 방의 /s/ 는 Caddy 가 방으로 바로 넘기지만, /f/ 는 보드가 넘긴다
    )
    app = create_app(
        cfg,
        store=Store(cfg.db_path),
        orchestrator=FakeOrch(),
        keepalive=FakeKeepalive(),
    )
    assert (
        "action='/f/t/start'" in TestClient(app, base_url=BOARD_URL).get("/f/t/").text
    )


# ── 흐름 만들기 (4b-1) ───────────────────────────────────────────────────


def new_draft(c: TestClient, **more):
    body = {"name": "wifi", "template": "code-improve", "knobs": {"model": "m"}, **more}
    return c.post("/api/drafts", json=body)


def test_new_flow_makes_a_room_with_a_draft_from_the_template(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    assert c.get("/draft/p1/").status_code == 404  # 화면은 다음 커밋
    r = new_draft(c, topic="")
    assert r.status_code == 200, r.text
    row = r.json()
    room = row["room"]
    assert row == {
        "room": room,
        "room_title": "New flow wifi",
        "name": "wifi",
        "template": "code-improve",
        "ok": False,
        "said": "set the git address and the base branch in Flow settings",
        "url": f"/draft/{room}/",
        "create_url": f"/draft/{room}/create",
    }
    folder = tmp_path / "ws" / room / "draft"
    assert (folder / "steps.json").is_file() and (
        folder / "flow" / "flow.toml"
    ).is_file()
    lab_toml = (folder / "lab.toml").read_text()
    assert 'model = "m"' in lab_toml and 'endpoint = "home"' in lab_toml
    got = c.get("/api/drafts").json()
    assert got["templates"] == ["code-improve", "test-reinforce"]
    assert got["drafts"] == [row]
    assert room in [p["post_id"] for p in c.get("/api/posts").json()]  # 보통의 방


@pytest.mark.parametrize(
    ("more", "code", "said"),
    [
        ({"name": "Bad Name"}, 400, "lowercase letters, digits and dashes"),
        ({"name": "t"}, 409, "There is already a flow named t"),
        ({"template": "nope"}, 400, "There is no flow template named nope"),
    ],
)
def test_new_flow_refuses_a_bad_name_or_template(tmp_path, lab, more, code, said):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    r = new_draft(c, **more)
    assert r.status_code == code and said in r.text
    assert c.get("/api/posts").json() == []  # 방을 만들지 않는다


def ready_draft(c: TestClient, lab: Lab) -> str:
    """원본(시험의 seed, main)을 흐름 설정에 적어 Create 할 수 있는 초안 — 방 번호."""
    room = new_draft(c).json()["room"]
    r = c.post(
        f"/draft/{room}/edit",
        data={
            "op": "settings",
            "sel": "0",
            "seed": str(lab.tmp / "seed"),
            "base": "main",
        },
        follow_redirects=False,
    )
    assert (
        r.status_code == 303
        and r.headers["location"] == f"/draft/{room}/?sel=0&open=settings"
    )
    return room


def test_the_draft_screen_draws_the_steps_and_follows_the_mockup(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    html = c.get(f"/draft/{room}/").text
    assert "<h1>wifi</h1><span class='chip stop'>Draft</span>" in html
    assert "<button disabled>Create</button>" in html
    assert "set the git address and the base branch in Flow settings" in html
    for name in ("report", "verify", "patch", "review", "ci", "summary", "approve"):
        assert f">{name}</text>" in html
    assert (
        html.count("stroke-dasharray='4 3'") == 4
    )  # verify·review·ci·approve 의 되돌림
    assert "solid: next step · dashed: return" in html
    assert "<h2>Step: report</h2>" in html and "Write prompt and script" not in html
    assert (
        "<button class='primary'>Write again</button>" in html
    )  # 템플릿의 단계 — 쓰였다, 서술이 있다
    assert c.get("/draft/nope/").status_code == 404


def test_settings_make_it_ready_and_a_new_text_turns_create_off(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    html = c.get(f"/draft/{room}/?sel=0&open=settings").text
    assert "<p class='sentence'>Ready to create</p>" in html
    assert (
        f"<form method='get' action='/draft/{room}/create'><button class='primary'>Create</button>"
        in html
    )
    assert c.get("/api/drafts").json()["drafts"][0]["ok"] is True
    c.post(f"/draft/{room}/edit", data={"op": "step", "sel": "1", "about": "changed"})
    html = c.get(f"/draft/{room}/?sel=1").text
    assert "<button disabled>Create</button>" in html
    assert "1 step has no prompt or script yet: verify" in html
    assert "verify · not written" not in html and "patcher · not written" in html


def test_a_refused_edit_says_why_on_the_screen(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    r = c.post(f"/draft/{room}/edit", data={"op": "step", "sel": "2", "name": "review"})
    assert r.status_code == 409 and "There is already a step named review" in r.text


def test_returns_checked_on_the_screen_become_the_tables_back(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    c.post(
        f"/draft/{room}/edit",
        data={"op": "step", "sel": "3", "has_back": "1", "back": ["report", "patch"]},
    )
    table = (tmp_path / "ws" / room / "draft" / "flow" / "flow.toml").read_text()
    assert 'back = ["report", "patch"]' in table
    c.post(f"/draft/{room}/edit", data={"op": "step", "sel": "3", "has_back": "1"})
    steps = json.loads((tmp_path / "ws" / room / "draft" / "steps.json").read_text())[
        "steps"
    ]
    assert steps[3]["back"] == []


def test_rooms_are_chosen_from_the_boards_servers_and_models(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    html = c.get(f"/draft/{room}/").text
    assert (
        "<select name='rooms_endpoint'" in html
        and "<option value='home' selected>home</option>" in html
    )
    assert "<td class='mute'>Rooms · reviewer</td>" in html
    assert "<option value='' selected>(same as above)</option>" in html
    c.post(
        f"/draft/{room}/edit",
        data={"op": "settings", "sel": "0", "role_model.reviewer": "m"},
    )
    lab_toml = (tmp_path / "ws" / room / "draft" / "lab.toml").read_text()
    assert '[rooms.reviewer]\nmodel = "m"' in lab_toml
    c.post(
        f"/draft/{room}/edit",
        data={"op": "settings", "sel": "0", "role_model.reviewer": ""},
    )
    assert (
        "[rooms.reviewer]"
        not in (tmp_path / "ws" / room / "draft" / "lab.toml").read_text()
    )


ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 폼 — 사람만 하는 요청에는 꼭 있어야 한다


def test_the_confirm_screen_lists_what_will_be_installed(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    script = tmp_path / "ws" / room / "draft" / "flow" / "scripts" / "ci-steps"
    script.write_text(script.read_text() + "# changed by the room\n")
    html = c.get(f"/draft/{room}/create").text
    assert "<h1>Create the flow wifi?</h1>" in html
    assert "<td class='mute'>On Accept</td><td>scripts/gerrit-push</td>" in html
    assert "<td class='mute'>Rooms</td><td>home · m</td>" in html
    assert "<td class='mute'>Starts as</td><td>Stopped</td>" in html
    assert (
        "<details><summary>flow/scripts/gerrit-push <span class='chip script'>template</span>"
        in html
    )
    assert (
        "<details open><summary>flow/scripts/ci-steps <span class='chip you'>written by the room</span>"
        in html
    )
    assert "# changed by the room" in html


def test_create_makes_a_stopped_flow_and_refuses_the_same_name(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    r = c.post(f"/draft/{room}/create", headers=ORIGIN, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    flow = tmp_path / "flows" / "wifi"
    assert {p.name for p in flow.iterdir()} >= {
        "lab.toml",
        "house-rules.md",
        "flow",
        "repo.git",
    }
    assert not (flow / "state" / "started").exists()  # Stopped
    rows = {f["name"]: f for f in c.get("/api/flows").json()}
    assert rows["wifi"]["running"] is False and rows["wifi"]["problem"] is None
    r = c.post(f"/draft/{room}/create", headers=ORIGIN)
    assert r.status_code == 409 and "There is already a flow named wifi" in r.text
    _kill(json.loads((flow / "serve.json").read_text())["pid"])  # 목록이 띄운 인스턴스


def test_create_needs_a_browser_form(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    r = c.post(f"/draft/{room}/create")  # Origin 이 없다 — curl·스크립트
    assert (
        r.status_code == 403
        and "a request from the board's page in a browser" in r.text
    )
    r = c.post(f"/draft/{room}/create", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    assert not (tmp_path / "flows" / "wifi").exists()


def test_create_refuses_a_draft_that_is_not_ready(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    r = c.post(f"/draft/{room}/create", headers=ORIGIN)
    assert r.status_code == 409 and "set the git address and the base branch" in r.text
    assert not (tmp_path / "flows" / "wifi").exists()


def test_a_failed_init_leaves_no_flow_folder(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    real = drafts_mod.run

    def checked_then_gone(folder, verb, given=None):
        out = real(folder, verb, given)
        if verb == "check":  # 검사 뒤에 원본이 사라진다 — clone 이 실패한다
            shutil.rmtree(lab.tmp / "seed")
        return out

    drafts_mod.run = checked_then_gone
    try:
        r = c.post(f"/draft/{room}/create", headers=ORIGIN)
    finally:
        drafts_mod.run = real
    assert r.status_code == 409
    assert not (tmp_path / "flows" / "wifi").exists()


def test_delete_flow_stops_ends_removes_its_rooms_and_moves_the_folder(tmp_path, lab):
    app = _app(tmp_path)
    c = TestClient(app, base_url=BOARD_URL)
    assert c.get("/f/t/").status_code == 200  # 인스턴스가 뜬다
    pid = _wait_pid(lab)
    own = c.post(
        "/api/posts",
        json={
            "topic": "t #1 finder",
            "knobs": {"model": "m"},
            "flow": {"name": "t", "role": "finder", "case": 1},
        },
    ).json()["post_id"]
    other = c.post(
        "/api/posts", json={"topic": "plain", "knobs": {"model": "m"}}
    ).json()["post_id"]
    r = c.post(
        "/f/t/delete", data={"name": "wrong"}, headers=ORIGIN, follow_redirects=False
    )
    assert (
        r.status_code == 303
        and r.headers["location"] == "/f/t/?delete=1&error=Type%20t%20to%20delete%20it"
    )
    assert (
        c.post("/f/t/delete", data={"name": "t"}).status_code == 403
    )  # 브라우저의 폼만
    r = c.post(
        "/f/t/delete", data={"name": "t"}, headers=ORIGIN, follow_redirects=False
    )
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert not instances.pid_alive(pid)
    left = [p["post_id"] for p in c.get("/api/posts").json()]
    assert own not in left and other in left  # 그 흐름의 방만(글의 flow.name)
    assert not lab.dir.exists()
    (moved,) = (tmp_path / "flows" / ".trash").iterdir()
    assert moved.name.startswith("t-") and (moved / "lab.toml").is_file()
    assert (moved / "state" / "ledger.db").is_file()  # 장부가 남아 되옮기면 돌아온다
    assert c.get("/api/flows").json() == []


def test_after_create_the_draft_row_is_gone_but_its_screen_says_why(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    c.post(f"/draft/{room}/create", headers=ORIGIN)
    assert c.get("/api/drafts").json()["drafts"] == []  # 같은 이름의 흐름이 있다
    assert (tmp_path / "ws" / room / "draft" / "steps.json").is_file()  # 파일은 그대로
    html = c.get(f"/draft/{room}/").text
    assert "<button disabled>Create</button>" in html
    assert "There is already a flow named wifi" in html
    assert new_draft(c).status_code == 409  # 새 초안도 같은 함수로 거절
    assert not (
        tmp_path / "flows" / "wifi" / "serve.json"
    ).exists()  # 이 시험은 인스턴스를 띄우지 않는다


def test_create_reads_the_name_rule_again(tmp_path, lab):
    """방이 steps.json 의 이름을 검사 뒤에 바꿔도 Create 는 흐름 폴더 밖에 만들지 않는다(같은 함수가 다시 본다)."""
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = ready_draft(c, lab)
    real = drafts_mod.run
    steps = tmp_path / "ws" / room / "draft" / "steps.json"

    def renamed_after_check(folder, verb, given=None):
        out = real(folder, verb, given)
        if verb == "check":
            d = json.loads(steps.read_text())
            d["name"] = "../evil"
            steps.write_text(json.dumps(d))
        return out

    drafts_mod.run = renamed_after_check
    try:
        r = c.post(f"/draft/{room}/create", headers=ORIGIN)
    finally:
        drafts_mod.run = real
    assert (
        r.status_code == 409
        and "The flow name '../evil' is not allowed" in html.unescape(r.text)
    )
    assert not (tmp_path / "evil").exists()


class FakeRoom:
    """만드는 방의 자리 — `POST /api/input` 을 받아 적는다. web.json 이 이 서버와 이 프로세스의 pid 를 가리킨다."""

    def __init__(self, tmp_path, room: str):
        self.got: list[dict] = []
        me = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # /api/health — 살아 있는 방
                body = b'{"status": "ok", "busy": false}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                me.got.append({"path": self.path, **json.loads(body)})
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                return

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        sid = "1700000000"
        Store(_config(tmp_path).db_path).set_session_id(
            room, sid
        )  # 보드와 같은 장부 파일
        web = tmp_path / "ws" / room / ".agent-cli" / "sessions" / sid / "web.json"
        web.parent.mkdir(parents=True)
        port = self.server.server_address[1]
        web.write_text(
            json.dumps(
                {
                    "session_id": sid,
                    "host": "127.0.0.1",
                    "port": port,
                    "token": "t",
                    "pid": os.getpid(),
                }
            )
        )

    def close(self):
        self.server.shutdown()


def test_write_sends_one_plain_request_to_the_room(tmp_path, lab):
    app = _app(tmp_path)
    c = TestClient(app, base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    (tmp_path / "ws" / room / "MAKER.md").write_text("old")
    fake = FakeRoom(tmp_path, room)
    try:
        r = c.post(
            f"/draft/{room}/write",
            data={"sel": "3"},
            headers=ORIGIN,
            follow_redirects=False,
        )
        assert r.status_code == 303
        assert r.headers["location"] == f"/draft/{room}/?sel=3&sent=1"
        ((sent),) = fake.got
        assert sent["path"] == "/api/input" and sent["kind"] == "chat"
        text = sent["content"]
        assert text.startswith(
            'Write the prompt and scripts for the step "review" of the flow draft in ./draft.'
        )
        assert (
            "Who decides the result: A model judges" in text
            and "Room (role): reviewer" in text
        )
        assert "A return may go to: patch" in text
        assert (
            "- draft/flow/roles/reviewer.md — what to read and when to accept or return."
            in text
        )
        assert "forge draft-set review FILE" in text
        guide = (tmp_path / "ws" / room / "MAKER.md").read_text()
        assert guide.startswith("# MAKER.md")  # 요청마다 다시 쓴다
        screen = c.get(f"/draft/{room}/?sel=3&sent=1").text
        assert (
            "Sent to the room — it records the step with forge draft-set when done."
            in screen
        )
        assert "Reload this page to see it." in screen
        assert (
            c.post(f"/draft/{room}/write", data={"sel": "3"}).status_code == 403
        )  # 사람만
    finally:
        fake.close()


def test_write_is_off_for_a_step_without_text(tmp_path, lab):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c).json()["room"]
    c.post(f"/draft/{room}/edit", data={"op": "add", "sel": "0"})
    screen = c.get(f"/draft/{room}/?sel=1").text
    assert "<button class='primary' disabled>Write prompt and script</button>" in screen
    assert "Write what this step does first — the room writes from that text." in screen
    r = c.post(f"/draft/{room}/write", data={"sel": "1"}, headers=ORIGIN)
    assert r.status_code == 409  # 보낼 것이 없다 — 방에 닿기 전에 그 문장으로 거절
    assert (
        "<p class='err' style='margin:4px 0 0'>Write what this step does first"
        in html.unescape(r.text)
    )


def test_the_flow_making_room_approves_on_its_own(tmp_path, lab):
    """만드는 방은 흐름의 방처럼 자동 승인 — 폼이 끄라고 보내도 앞선다(방이 쓴 것은 확인 화면이 사람의 문)."""
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    room = new_draft(c, knobs={"model": "m", "auto_approve": False}).json()["room"]
    post = next(p for p in c.get("/api/posts").json() if p["post_id"] == room)
    assert post["knobs"]["auto_approve"] is True


# ── 프롬프트 흐름 (v1.58.0) ──────────────────────────────────────────────


def test_a_flow_json_folder_is_not_a_flow_today(tmp_path, lab):
    folder = tmp_path / "flows" / "support"
    folder.mkdir(parents=True)
    (folder / "flow.json").write_text('{"name": "support", "steps": []}')
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    assert [f["name"] for f in c.get("/api/flows").json()] == [
        "t"
    ]  # lab.toml 의 흐름만
