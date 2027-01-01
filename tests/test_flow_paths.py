"""흐름의 길(v1.83.0) — 어느 단계도 보내지 않는 단계, 마지막 단계로 가는 길이 없는 단계."""

from __future__ import annotations

import json

import pytest
from test_flow_engine import Bench
from test_flow_serve import RoomBoard, Serve, bench, fake_board  # noqa: F401

from agent_board.flow.definition import problem

LINE = {"endpoint": "local", "model": "m", "thinking": "off"}


def flow(*steps: tuple[str, list[str]]) -> dict:
    """(단계, 갈 곳) 의 차례 — 마지막 단계만 사람이 한다."""
    model = {"by": "model", "models": [LINE], "prompt": "Do it."}
    made = [{"name": name, **model, "to": to} for name, to in steps]
    made[-1] = {"name": steps[-1][0], "by": "human", "to": steps[-1][1]}
    return {"name": "t", "steps": made}


def around(*back: str) -> dict:
    """survey·plan·write 만 도는 흐름 — 마지막 단계는 ``back`` 으로 되돌린다."""
    return flow(
        ("survey", ["plan"]),
        ("plan", ["survey", "write"]),
        ("write", ["plan"]),
        ("verify", ["decide", "write", "plan", "survey"]),
        ("decide", list(back)),
    )


@pytest.mark.parametrize("bad", [around(), around("survey"), around("verify")])
def test_a_task_that_cannot_reach_the_last_step(bad) -> None:
    assert problem(bad) is None


def put(bench: Bench, bad: dict) -> None:  # noqa: F811
    (bench.dir / "flow.json").write_text(json.dumps(bad), encoding="utf-8")


def test_start_of_such_a_flow(bench: Bench, fake_board) -> None:  # noqa: F811
    put(bench, around())
    serve = Serve(bench)
    try:
        serve.wait_for("Stopped")
        serve.call("POST", "/start")
        serve.wait_for("Nothing to do — add a task")
        assert serve.state()["running"] is True
    finally:
        serve.close()
