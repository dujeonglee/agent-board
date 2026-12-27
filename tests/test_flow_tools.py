"""단계의 `tools_off` — 그 단계의 방에서 꺼 두는 도구 (v1.76.0)."""

from __future__ import annotations

import copy
from collections.abc import Iterator

import pytest
from test_flow_engine import FLOW
from test_flow_modify import bench  # noqa: F401
from test_flow_serve import RoomBoard

from agent_board.flow.serve import Instance


def _off(**steps) -> dict:
    """FLOW 에서 단계 이름 → `tools_off` 를 적은 정의."""
    flow = copy.deepcopy(FLOW)
    for s in flow["steps"]:
        if s["name"] in steps:
            s["tools_off"] = steps[s["name"]]
    return flow


@pytest.fixture
def rooms(bench) -> Iterator[RoomBoard]:  # noqa: F811
    made = RoomBoard(bench.tmp / "ws")
    yield made
    made.close()


def _made(bench, rooms, flow: dict) -> list[dict]:  # noqa: F811
    """건 하나로 한 바퀴 — 만들어진 방의 노브들."""
    bench.write_flow(flow)
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    bench.new()
    Instance("t", rooms.url, "").lap()
    return [post["knobs"] for post in rooms.created]


def test_a_new_room_gets_its_steps_tools_off(bench, rooms) -> None:  # noqa: F811
    knobs = _made(bench, rooms, _off(write=["ask", "agent"]))
    assert [k.get("tools_off") for k in knobs] == [None]
    assert [k["ask"] for k in knobs] == [False]
