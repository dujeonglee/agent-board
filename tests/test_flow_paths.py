"""흐름의 길(v1.83.0) — 어느 단계도 보내지 않는 단계, 마지막 단계로 가는 길이 없는 단계."""

from __future__ import annotations

import copy
import json

import pytest
from test_flow_engine import FLOW, Bench
from test_flow_modify import ORIGIN, bench, board  # noqa: F401
from test_flow_serve import Serve, WorkingBoard, fake_board  # noqa: F401

from agent_board.flow.definition import broken, problem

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


NOBODY = "No step sends the task to verify."


@pytest.mark.parametrize(
    "bad,said",
    [
        (around(), NOBODY),
        (around("survey"), NOBODY),
        (
            around("verify"),  # 마지막 단계의 되돌리기도 보내는 것이다
            "From survey, plan, write there is no way to the last step.",
        ),
        (
            flow(("a", ["d"]), ("b", []), ("c", ["d"]), ("d", [])),  # b 는 c 로 보낸다
            "No step sends the task to b.",
        ),
        (
            flow(("a", ["d"]), ("b", ["d"]), ("c", ["d"]), ("d", [])),
            "No step sends the task to b, c.",
        ),
        (flow(("a", []), ("b", []), ("c", [])), None),
        (flow(("a", ["c"]), ("b", []), ("c", ["b"])), None),
    ],
)
def test_every_step_is_sent_to_and_leads_to_the_last(bad, said) -> None:
    assert problem(bad) == said
    assert broken(bad) is None  # 엔진은 읽는다


def put(bench: Bench, bad: dict) -> None:  # noqa: F811
    (bench.dir / "flow.json").write_text(json.dumps(bad), encoding="utf-8")


def test_start_of_such_a_flow_is_refused(bench: Bench, fake_board) -> None:  # noqa: F811
    put(bench, around())
    n = bench.new()
    serve = Serve(bench)
    try:
        serve.wait_for("Stopped")
        serve.call("POST", "/start")
        serve.wait_for(f"Stopped — {NOBODY}")
        assert serve.state()["running"] is False
        assert f"Stopped — {NOBODY}" in serve.get("/")
        assert "Drop the task" in serve.get(f"/case/{n}")
        assert serve.call("POST", f"/case/{n}/drop", {"note": "no"})[0] == 303
        put(bench, flow(("survey", []), ("decide", [])))
        serve.call("POST", "/start")
        serve.wait_for("Nothing to do — add a task")
    finally:
        serve.close()


def test_such_a_flow_that_was_running_stops(bench: Bench) -> None:  # noqa: F811
    wb = WorkingBoard(bench.tmp / "ws")
    bench.board_url = wb.url
    bench.new()
    bad = copy.deepcopy(FLOW)
    bad["steps"][1]["to"] = ["write"]  # review 가 check 로 보내지 않는다
    put(bench, bad)
    started = bench.dir / "state" / "started"
    started.parent.mkdir(exist_ok=True)
    started.touch()
    serve = Serve(bench)
    try:
        serve.wait_for("Stopped — No step sends the task to check.")
        assert not started.exists()
        assert wb.bodies["p9:/api/stop"] == {"scope": "main"}
        assert "POST p9:/api/input" not in wb.requests
    finally:
        serve.close()
        wb.close()
    assert bench.state(1) == "write"


def test_it_cannot_be_created_or_saved(board, bench: Bench) -> None:  # noqa: F811
    c = board[2]
    new = {**around(), "name": "new"}
    assert c.put("/api/draft", json=new).json()["check"] == NOBODY
    made = c.post("/api/draft/create", headers=ORIGIN)
    assert (made.status_code, made.json()["detail"]) == (409, NOBODY)
    put(bench, around())
    seen = c.post("/api/flows/t/preview", json=around()).json()
    assert seen["problem"] == NOBODY
    saved = c.post("/f/t/modify", json=around(), headers=ORIGIN)
    assert (saved.status_code, saved.json()["detail"]) == (409, NOBODY)


def test_a_preset_like_it_cannot_be_chosen(board, bench: Bench) -> None:  # noqa: F811
    c = board[2]
    put(bench, around())
    c.post("/f/t/save-preset", headers=ORIGIN)
    rows = {p["name"]: p for p in c.get("/api/presets").json()}
    assert (rows["t"]["problem"], rows["t"]["flow"]) == (NOBODY, None)
    assert [p["problem"] for p in rows.values() if not p["yours"]] == [None, None]
