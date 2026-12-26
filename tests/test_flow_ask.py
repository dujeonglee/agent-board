"""흐름 정의의 `ask` — 그 흐름의 모든 방의 노브 `ask` (v1.72.0)."""

from __future__ import annotations

import json
from collections.abc import Iterator

import pytest
from test_flow_engine import FLOW
from test_flow_modify import (  # noqa: F401
    ORIGIN,
    _on_disk,
    _room,
    bench,
    board,
    stops,
)
from test_flow_serve import RoomBoard

from agent_board.flow.definition import problem
from agent_board.flow.serve import Instance

ON = {**FLOW, "ask": True}
NOT_BOOL = "The flow's ask is true or false."


@pytest.fixture
def rooms(bench) -> Iterator[RoomBoard]:  # noqa: F811
    made = RoomBoard(bench.tmp / "ws")
    yield made
    made.close()


def _saved_preset(bench) -> dict:  # noqa: F811
    file = bench.dir.parent / ".presets" / "t.json"
    return json.loads(file.read_text(encoding="utf-8"))


# ── 정의 ──


@pytest.mark.parametrize("ask", ["yes", 1, 0, None])
def test_ask_is_true_or_false(ask) -> None:
    assert problem({**FLOW, "ask": ask}) == NOT_BOOL


@pytest.mark.parametrize("flow", [FLOW, {**FLOW, "ask": False}, ON])
def test_a_flow_may_leave_ask_out(flow) -> None:
    assert problem(flow) is None


def test_the_rooms_text_does_not_know_ask(bench) -> None:  # noqa: F811
    """물을 수 없을 때 어떻게 하라는 말은 agent-cli 가 한다."""
    bench.new()
    before = bench.ok("step-text", step="write", case=1)
    bench.write_flow(ON)
    assert bench.ok("step-text", step="write", case=1) == before


# ── 방 만들기 ──


@pytest.mark.parametrize(("flow", "ask"), [(FLOW, False), (ON, True)])
def test_a_new_room_gets_the_flows_ask(bench, rooms, flow, ask) -> None:  # noqa: F811
    bench.write_flow(flow)
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    bench.new()
    assert Instance("t", rooms.url, "").lap() == "Woke #1 write"
    assert [post["knobs"]["ask"] for post in rooms.created] == [ask]


# ── 고치기 ──


@pytest.mark.parametrize("ask", [False, True])
@pytest.mark.parametrize("stored", [{}, {"ask": True}, {"ask": False}])
def test_modify_restarts_the_rooms_whose_ask_differs(
    board,  # noqa: F811
    bench,  # noqa: F811
    stops,  # noqa: F811
    ask,
    stored,
) -> None:
    """`ask` 가 적히지 않은 방은 물을 수 있는 방이다 — agent-cli 의 기본값."""
    cfg, store, c = board
    knobs = {"model": "m", "max_agents": 3, **stored}
    room = _room(store, cfg, flow="t", step="write", case=1, knobs={})
    store.set_knobs(room, knobs)
    new = {**FLOW, "rules": "Be kind.", **({"ask": True} if ask else {})}
    down = stored.get("ask", True) != ask
    said = c.post("/api/flows/t/preview", json=new).json()
    assert said == {"problem": None, "restart": ["#1 write"] if down else []}
    assert store.get(room).knobs == knobs  # 확인은 쓰지 않는다
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert r.json() == {"url": f"/f/t/?saved={int(down)}"}
    assert _on_disk(bench) == new
    assert stops == ([(room, "m")] if down else [])
    after = {**knobs, "thinking": "off", "ask": ask} if down else knobs
    assert store.get(room).knobs == after


def test_modify_takes_ask_out_again(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow(ON)
    assert c.post("/f/t/modify", json=FLOW, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == FLOW
    r = c.post("/f/t/modify", json={**FLOW, "ask": "yes"}, headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, NOT_BOOL)
    assert _on_disk(bench) == FLOW


# ── 보통 글이 될 때 ──


def test_a_released_room_may_ask(board) -> None:  # noqa: F811
    _cfg, store, c = board
    flow = {"name": "t", "step": "write", "entrant": "A", "case": 1}
    post = store.create_post(topic="t #1 write", knobs={"ask": False}, flow=flow)
    url = f"/api/posts/{post.post_id}/release"
    assert c.post(url, json={"topic": "Mine"}).status_code == 200
    assert store.get(post.post_id).knobs["ask"] is True


# ── 프리셋 ──


def test_a_preset_keeps_ask(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow(ON)
    c.post("/f/t/save-preset", headers=ORIGIN)
    assert _saved_preset(bench)["ask"] is True
    rows = {p["name"]: p["flow"] for p in c.get("/api/presets").json()}
    assert rows["t"]["ask"] is True
    assert "ask" not in rows["sw-improve"]
