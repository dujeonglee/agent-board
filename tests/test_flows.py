"""보드가 흐름을 비춘다 (v1.53.0) — 흐름의 목록(`GET /api/flows`), 인스턴스를 띄우고 잇고 되살리기,
흐름 화면으로 가는 길(`/f/<이름>/…`).

흐름은 시험 안의 흐름 폴더(`tests/test_flow_engine.py` 의 `Bench` — `<tmp>/flows/t/flow.json`)이고, 보드가 띄우는
인스턴스는 그 `Bench` 의 엔진 사본(패키지 전체)을 `PYTHONPATH` 로 부른다. 모델·네트워크는 쓰지 않는다.
보드가 띄운 인스턴스는 별도 세션이라 시험이 끝날 때 serve.json 의 pid 로 직접 거둔다."""

from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch, _registry
from test_flow_engine import Bench

from agent_board import instances, osdep
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.flows import Flows
from agent_board.store import Store

BOARD_URL = "http://localhost"


def _config(tmp_path) -> Config:
    return Config(
        data_dir=tmp_path,  # 흐름의 뿌리 = <tmp>/flows — Bench 이 만드는 곳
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


def _pid(bench: Bench) -> int | None:
    try:
        return json.loads((bench.dir / "serve.json").read_text(encoding="utf-8"))["pid"]
    except (OSError, ValueError):
        return None


def _kill(pid: int) -> None:
    try:
        osdep.terminate(pid)
    except ProcessLookupError:
        return
    deadline = time.monotonic() + 10
    while instances.pid_alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)


def _wait_pid(bench: Bench, other_than: int | None = None) -> int:
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        pid = _pid(bench)
        if pid and pid != other_than and instances.pid_alive(pid):
            return pid
        time.sleep(0.05)
    raise AssertionError("no flow instance came up")


@pytest.fixture
def bench(tmp_path, monkeypatch):
    bench = Bench(tmp_path)
    # 보드가 띄우는 인스턴스는 이 Bench 의 엔진 사본을 부른다
    for k, v in bench.env.items():
        monkeypatch.setenv(k, v)
    yield bench
    pid = _pid(bench)
    if pid:
        _kill(pid)  # 이 시험이 띄운 인스턴스


def test_the_folders_are_the_list(tmp_path, bench):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    (row,) = c.get("/api/flows").json()
    assert row["name"] == "t" and row["url"] == "/f/t/" and row["problem"] is None
    assert (row["running"], row["open"], row["need_you"]) == (False, 0, 0)
    assert row["steps"] == ["write", "review", "check", "you"]
    # 막 뜬 인스턴스는 첫 바퀴를 돌기 전일 수 있다
    assert row["sentence"] in ("Starting", "Stopped")
    _kill(_pid(bench))
    osdep.remove_tree(bench.dir)
    assert c.get("/api/flows").json() == []


def test_only_named_folders_with_a_flow_json_are_flows(tmp_path, bench):
    root = tmp_path / "flows"
    old = root / "old"  # v1.57.0 이하의 흐름 — 읽지 않는다(목록에 없고 지우지도 않는다)
    old.mkdir()
    (old / "lab.toml").write_text('flow = "code-improve"\n', encoding="utf-8")
    for hidden in (".draft", ".trash", "Big"):
        (root / hidden).mkdir()
        (root / hidden / "flow.json").write_text("{}", encoding="utf-8")
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    assert [f["name"] for f in c.get("/api/flows").json()] == ["t"]
    assert (old / "lab.toml").is_file()


def test_the_row_counts_open_tasks_and_human_turns(tmp_path, bench):
    n = bench.new()
    bench.send("write", n)
    bench.send("review", n, "check")
    bench.new()
    bench.human(bench.new(), "drop", note="no")
    (row,) = TestClient(_app(tmp_path), base_url=BOARD_URL).get("/api/flows").json()
    assert (row["open"], row["need_you"]) == (2, 1)


def test_a_broken_flow_json_says_why_on_the_row(tmp_path, bench):
    (bench.dir / "flow.json").write_text('{"name": "t", "steps": []}', encoding="utf-8")
    (row,) = TestClient(_app(tmp_path), base_url=BOARD_URL).get("/api/flows").json()
    assert "A flow has at least two steps." in row["problem"]


def test_boot_spawns_a_dead_instance_and_adopts_a_live_one(tmp_path, bench):
    with TestClient(_app(tmp_path), base_url=BOARD_URL):
        first = _wait_pid(bench)
    assert instances.pid_alive(first)  # 보드가 내려가도 산다
    with TestClient(_app(tmp_path), base_url=BOARD_URL) as c:
        c.get("/api/flows")
        assert _pid(bench) == first  # 살아 있는 것을 그대로 잇는다


def test_a_killed_instance_comes_back_on_a_request_and_on_the_list(tmp_path, bench):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL)
    assert c.get("/f/t/").status_code == 200
    first = _pid(bench)
    _kill(first)
    assert c.get("/f/t/").status_code == 200  # 길에서 되살린다
    second = _wait_pid(bench, other_than=first)
    _kill(second)
    assert c.get("/api/flows").json()[0]["problem"] is None  # 목록에서 되살린다
    assert _wait_pid(bench, other_than=second) != second


def test_one_spawn_for_concurrent_requests(tmp_path, bench):
    f = Flows(_config(tmp_path))

    async def both():
        try:
            return await asyncio.gather(f.ensure("t"), f.ensure("t"))
        finally:
            await f.aclose()

    a, b = asyncio.run(both())
    assert a == b
    assert (bench.dir / "serve.log").read_text(encoding=osdep.TEXT_ENCODING).count(
        "listening on"
    ) == 1


def test_the_flow_screens_work_under_f(tmp_path, bench):
    n = bench.new()
    bench.send("write", n)
    bench.send("review", n, "check")
    c = TestClient(_app(tmp_path), base_url=BOARD_URL, follow_redirects=False)
    assert c.get("/f/t").headers["location"] == "/f/t/"
    screen = c.get("/f/t/").text
    assert f"href='/f/t/case/{n}'" in screen and "action='/f/t/start'" in screen
    assert f"formaction='/f/t/case/{n}/send'" in c.get(f"/f/t/case/{n}").text
    same = {"Origin": BOARD_URL}  # 브라우저의 같은 출처 — 보드가 Origin 을 떼고 넘긴다
    r = c.post("/f/t/start", headers=same)
    assert (r.status_code, r.headers["location"]) == (303, "/f/t/")
    assert (bench.dir / "state" / "started").exists()
    r = c.post("/f/t/stop", headers=same)
    assert r.status_code == 303 and not (bench.dir / "state" / "started").exists()
    r = c.post(f"/f/t/case/{n}/send", data={"to": "you", "note": "ok"}, headers=same)
    assert (r.status_code, r.headers["location"]) == (303, "/f/t/")
    assert bench.state(n) == "you"
    r = c.post("/f/t/task", data={"task": "# Another"}, headers=same)
    assert r.status_code == 303 and bench.view()["open"] == 2
    assert (
        c.post("/f/t/start", headers={"Origin": "https://evil.example"}).status_code
        == 403
    )


def test_an_unknown_flow_is_404(tmp_path, bench):
    assert (
        TestClient(_app(tmp_path), base_url=BOARD_URL).get("/f/nope/").status_code
        == 404
    )


def test_f_goes_through_the_board_under_the_caddy_gateway_too(tmp_path, bench):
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


ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 폼 — 사람만 하는 요청에는 꼭 있어야 한다


def test_delete_flow_stops_ends_removes_its_rooms_and_moves_the_folder(tmp_path, bench):
    app = _app(tmp_path)
    c = TestClient(app, base_url=BOARD_URL)
    assert c.get("/f/t/").status_code == 200  # 인스턴스가 뜬다
    pid = _wait_pid(bench)
    bench.new()
    own = c.post(
        "/api/posts",
        json={
            "topic": "t #1 write",
            "knobs": {"model": "m"},
            "flow": {"name": "t", "step": "write", "entrant": "A", "case": 1},
        },
    ).json()["post_id"]
    other = c.post(
        "/api/posts", json={"topic": "plain", "knobs": {"model": "m"}}
    ).json()["post_id"]
    r = c.post(
        "/f/t/delete", data={"name": "wrong"}, headers=ORIGIN, follow_redirects=False
    )
    assert r.status_code == 303
    assert (
        r.headers["location"]
        == "/f/t/?delete=1&error=That%20is%20not%20the%20flow%27s%20name."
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
    assert not bench.dir.exists()
    (moved,) = (tmp_path / "flows" / ".trash").iterdir()
    assert moved.name.startswith("t-") and (moved / "flow.json").is_file()
    assert (moved / "state" / "ledger.db").is_file()  # 장부가 남아 되옮기면 돌아온다
    assert c.get("/api/flows").json() == []


def test_only_a_browser_starts_a_task_from_a_folder(tmp_path, bench):
    c = TestClient(_app(tmp_path), base_url=BOARD_URL, follow_redirects=False)
    form = {"task": "# A", "path": "/nope"}
    assert c.post("/f/t/task", data=form).status_code == 403
    twice = {"task": "# A", "path": ["/nope", ""]}  # 인스턴스는 첫 것을 읽는다
    assert c.post("/f/t/task", data=twice).status_code == 403
    r = c.post("/f/t/task", data=form, headers={"Origin": BOARD_URL})
    # 인스턴스까지 갔다 — 이 시험의 보드에는 닿지 못한다
    said = "The board is not reachable to look at that folder."
    assert (r.status_code, r.json()) == (409, {"detail": said})
    r = c.post("/f/t/task", data={"task": "# 한글 & more", "path": ""})
    assert r.status_code == 303
    assert bench.view_case(1)["title"] == "한글 & more"


# ── 포트 (v1.76.1) ──


@pytest.fixture
def taken(monkeypatch) -> Iterator[int]:
    """남이 듣고 있는 포트 — 고른 뒤 인스턴스가 잡기 전에 남이 먼저 잡은 것과 같다."""
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        monkeypatch.setattr(instances, "pick_free_port", lambda *_a, **_k: port)
        yield port


def test_a_port_someone_took_first_does_not_stop_the_instance(tmp_path, bench, taken):
    got = Flows(_config(tmp_path)).spawn("t")
    assert got["port"] != taken
    page = httpx.get(f"http://127.0.0.1:{got['port']}/api/state")
    assert page.json()["name"] == "t"


def test_the_address_a_dead_instance_left_is_not_used(tmp_path, bench, taken):
    """죽은 인스턴스가 지우지 못한 serve.json — 새 인스턴스가 덮어쓸 때까지 읽지 않는다."""
    gone = subprocess.Popen([sys.executable, "-c", ""])
    gone.wait()
    old = {"pid": gone.pid, "port": taken}
    (bench.dir / "serve.json").write_text(json.dumps(old), encoding="utf-8")
    got = asyncio.run(Flows(_config(tmp_path)).ensure("t"))
    assert got == json.loads((bench.dir / "serve.json").read_text(encoding="utf-8"))
    assert got["pid"] != gone.pid and got["port"] != taken
