"""단계의 `tools_off` — 그 단계의 방에서 꺼 두는 도구 (v1.76.0)."""

# ruff: noqa: F811 — 빌려 쓰는 픽스처의 이름
from __future__ import annotations

import copy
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

from agent_board import knobs_spec
from agent_board.flow.definition import NEW_STEP_OFF, problem
from agent_board.flow.serve import Instance

ROW = {
    "name": "tools_off",
    "label": "Tools",
    "help": "",
    "flag": "--tools-off",
    "short": "",
    "env": "AGENT_CLI_TOOLS_OFF",
    "kind": "list",
    "choices": ["shell", "edit_file", "write_file", "ask", "agent"],
    "default": "",
    "ui": {},
}


def _off(**steps) -> dict:
    """FLOW 에서 단계 이름 → `tools_off` 를 적은 정의."""
    flow = copy.deepcopy(FLOW)
    for s in flow["steps"]:
        if s["name"] in steps:
            s["tools_off"] = steps[s["name"]]
    return flow


@pytest.fixture
def rooms(bench) -> Iterator[RoomBoard]:
    made = RoomBoard(bench.tmp / "ws")
    yield made
    made.close()


@pytest.fixture
def table(monkeypatch) -> tuple[dict, ...]:
    """끌 수 있는 도구를 아는 agent-cli 의 표."""
    spec = (*knobs_spec.load(""), ROW)
    monkeypatch.setattr(knobs_spec, "load", lambda _bin: spec)
    return spec


# ── 정의 ──


@pytest.mark.parametrize("off", ["ask", ["ask", 1], None, {"ask": True}])
def test_tools_off_is_a_list_of_names(off) -> None:
    said = "Step 2 (review): tools_off is a list of tool names."
    assert problem(_off(review=off)) == said


def test_shell_cannot_be_switched_off() -> None:
    assert problem(_off(write=["ask", "shell"])) == (
        "Step 1 (write): shell cannot be switched off. "
        "The room sends the task on with it."
    )


@pytest.mark.parametrize("off", [[], ["ask"], ["mcp__db__query", "edit_file"]])
def test_a_step_may_switch_tools_off(off) -> None:
    assert problem(_off(write=off)) is None


def test_the_old_key_ask_is_not_read(bench, rooms) -> None:
    assert problem({**FLOW, "ask": "yes"}) is None
    knobs = _made(bench, rooms, {**FLOW, "ask": False})
    assert knobs[0]["tools_off"] == "" and "ask" not in knobs[0]


# ── 방 만들기 ──


def _made(bench, rooms, flow: dict) -> list[dict]:
    """건 하나로 한 바퀴 — 만들어진 방의 노브들."""
    bench.write_flow(flow)
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    bench.new()
    Instance("t", rooms.url, "").lap()
    return [post["knobs"] for post in rooms.created]


def test_a_new_room_gets_its_steps_tools_off(bench, rooms) -> None:
    knobs = _made(bench, rooms, _off(write=["ask", "agent"], review=["edit_file"]))
    assert [k["tools_off"] for k in knobs] == ["ask,agent"]


def test_the_next_steps_room_gets_its_own(bench, rooms) -> None:
    _made(bench, rooms, _off(write=["ask", "agent"], review=["edit_file"]))
    bench.send("write", 1)
    Instance("t", rooms.url, "").lap()
    assert [p["knobs"]["tools_off"] for p in rooms.created] == [
        "ask,agent",
        "edit_file",
    ]


def test_every_model_of_a_step_gets_the_same(bench, rooms) -> None:
    flow = _off(write=["ask"])
    step = flow["steps"][0]
    other = {**step["models"][0], "endpoint": "far"}
    step.update(models=[*step["models"], other], ends="merge")
    knobs = _made(bench, rooms, flow)
    assert [k["tools_off"] for k in knobs] == ["ask", "ask"]


# ── 고치기 ──


@pytest.mark.parametrize(
    ("stored", "off", "down"),
    [
        ({}, [], False),
        ({"tools_off": ""}, [], False),
        ({}, ["ask"], True),
        ({"tools_off": "ask"}, [], True),
        ({"tools_off": "ask,agent"}, ["agent", "ask"], False),
        ({"tools_off": "ask,agent"}, ["ask"], True),
        # v1.72.0 의 방 — 저장된 `ask` 는 읽지 않는다
        ({"ask": False}, [], False),
        ({"ask": False}, ["ask"], True),
    ],
)
def test_modify_restarts_the_rooms_whose_tools_differ(
    board,
    bench,
    stops,
    table,
    stored,
    off,
    down,
) -> None:
    _cfg, store, c = board
    room = _room(
        store, _cfg, flow="t", step="write", case=1, knobs={"model": "m", **stored}
    )
    new = {**_off(write=off), "rules": "Be kind."}
    said = c.post("/api/flows/t/preview", json=new).json()
    assert said == {"problem": None, "restart": ["#1 write"] if down else []}
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert r.json() == {"url": f"/f/t/?saved={int(down)}"}
    assert _on_disk(bench) == new
    assert stops == ([(room, "m")] if down else [])
    after = {"thinking": "off", "tools_off": ",".join(off), "wiki": ""} if down else {}
    assert store.get(room).knobs == {"model": "m", **stored, **after}


def test_modify_touches_only_the_rooms_of_that_step(
    board,
    bench,
    stops,
    table,
) -> None:
    cfg, store, c = board
    at = {"flow": "t", "case": 1}
    _room(store, cfg, step="write", knobs={"model": "m"}, **at)
    rv = _room(store, cfg, step="review", knobs={"model": "m2", "thinking": "on"}, **at)
    c.post("/f/t/modify", json=_off(review=["edit_file"]), headers=ORIGIN)
    assert stops == [(rv, "m2")]


def test_modify_refuses_a_tool_the_rooms_do_not_know(
    board,
    bench,
    table,
) -> None:
    """저장되면 그 방은 뜨지 못한다."""
    _cfg, _store, c = board
    r = c.post("/f/t/modify", json=_off(review=["aks"]), headers=ORIGIN)
    said = "Step 2 (review): tools_off: unknown tool 'aks'"
    assert (r.status_code, r.json()["detail"]) == (409, said)
    assert _on_disk(bench) == FLOW


# ── 보통 글이 될 때 ──


def test_a_released_room_has_every_tool(board) -> None:
    _cfg, store, c = board
    flow = {"name": "t", "step": "write", "entrant": "A", "case": 1}
    knobs = {"tools_off": "ask,edit_file"}
    post = store.create_post(topic="t #1 write", knobs=knobs, flow=flow)
    url = f"/api/posts/{post.post_id}/release"
    assert c.post(url, json={"topic": "Mine"}).status_code == 200
    # 지우지 않고 "" 로 적는다 — 없으면 보드의 환경 변수가 정한다
    assert store.get(post.post_id).knobs["tools_off"] == ""


# ── 프리셋 ──


def test_a_preset_keeps_each_steps_tools_off(board, bench) -> None:
    _cfg, _store, c = board
    bench.write_flow(_off(review=["ask", "edit_file"]))
    c.post("/f/t/save-preset", headers=ORIGIN)
    file = bench.dir.parent / ".presets" / "t.json"
    saved = json.loads(file.read_text(encoding="utf-8"))["steps"]
    rows = {p["name"]: p["flow"]["steps"] for p in c.get("/api/presets").json()}
    for steps in (saved, rows["t"]):
        assert [s.get("tools_off") for s in steps] == [
            None,
            ["ask", "edit_file"],
            None,
            None,
        ]
    assert [s.get("tools_off") for s in rows["sw-improve"]] == [
        *[[*NEW_STEP_OFF]] * 3,
        None,
    ]


# ── 노브 표의 목록 ──


@pytest.mark.parametrize(
    ("given", "kept"),
    [("", ""), (" ask , agent ,", "ask,agent"), ("mcp__db__query", "mcp__db__query")],
)
def test_a_list_knob_keeps_names_and_an_empty_list(table, given, kept) -> None:
    """빈 목록은 "하나도 없음" 이다 — 버리면 보드의 환경 변수가 방에 들어온다."""
    knobs = knobs_spec.validate(table, {"tools_off": given})
    assert knobs == {"tools_off": kept}
    assert knobs_spec.spawn_args(table, knobs) == ["--tools-off", kept]


def test_a_list_knob_refuses_a_name_not_in_the_table(table) -> None:
    with pytest.raises(ValueError, match="tools_off: unknown tool 'aks'"):
        knobs_spec.validate(table, {"tools_off": "ask,aks"})
    assert knobs_spec.validate(table, {"tools_off": None}) == {}
