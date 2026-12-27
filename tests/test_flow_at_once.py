"""흐름 정의의 `at_once` — 한 서버에서 이 흐름의 방을 동시에 몇 개까지 깨우는가(v1.74.0). 적지 않은 서버는 1."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from test_flow_audit import Audited, _flow
from test_flow_engine import FLOW
from test_flow_merge import FLOW as MERGING
from test_flow_merge import Rooms
from test_flow_modify import (  # noqa: F401
    ORIGIN,
    _on_disk,
    _room,
    bench,
    board,
)
from test_flow_rewake import Laps
from test_flow_vote import FLOW as VOTING
from test_flow_vote import Voting

from agent_board.flow.definition import problem


def _with(flow: dict, at_once: dict | None) -> dict:
    flow = copy.deepcopy(flow)
    return flow if at_once is None else {**flow, "at_once": at_once}


@pytest.fixture
def laps(tmp_path: Path, monkeypatch) -> Iterator[Callable[..., Laps]]:
    """정의 하나로 흐름을 시작한다 — 투표면 `Voting`, 아니면 `Rooms`."""
    made = []

    def start(flow: dict) -> Laps:
        kind = Voting if flow["steps"][0].get("ends") == "vote" else Rooms
        made.append(Laps(kind(tmp_path, flow), monkeypatch))
        return made[-1]

    yield start
    for lab in made:
        lab.board.close()


@pytest.fixture
def audited(tmp_path: Path, monkeypatch, side_spec) -> Iterator[Callable[..., Audited]]:
    """감사 모델이 방들과 같은 서버(`local`)에 있는 흐름."""
    made = []

    def start(at_once: dict | None, lines: int = 1) -> Audited:
        flow = _with(_flow(endpoint="local"), at_once)
        if lines > 1:
            step = flow["steps"][0]
            step.update(models=step["models"] * lines, ends="merge", to=[])
        made.append(Audited(tmp_path, monkeypatch, flow))
        return made[-1]

    yield start
    for lab in made:
        (lab.here / "gate").touch()
        lab.inst.audit.stop()
        lab.board.close()


def _status(lab: Laps, *working: str) -> None:
    """방들의 status — ``working`` 의 참가자만 일하는 중."""
    for post in lab.board.created:
        on = post["flow"]["entrant"] in working
        post["status"] = "working" if on else "running"


def _woke(step: str, who: str) -> str:
    return "; ".join(f"Woke #1 {step} {e}" for e in who)


def _said(lab: Laps) -> str:
    return lab.inst.state()["entrants"]["1"]


# ── 정의 ──


@pytest.mark.parametrize("n", [0, -1, True, "2", 1.5, None])
def test_the_number_is_whole_and_from_one(n) -> None:
    said = "The flow's at_once is a whole number from 1 for each server."
    assert problem(_with(FLOW, {"far": 2, "local": n})) == said
    assert problem({**FLOW, "at_once": n}) == said


@pytest.mark.parametrize("at_once", [None, {}, {"local": 1}, {"local": 2, "gone": 9}])
def test_a_flow_may_leave_it_out(at_once) -> None:
    """쓰지 않는 서버의 이름은 거절하지 않는다."""
    assert problem(_with(FLOW, at_once)) is None


# ── 배차 ──


@pytest.mark.parametrize("at_once", [None, {}, {"omlx": 1}, {"far": 2}])
def test_two_models_on_one_server_take_turns(laps, at_once) -> None:
    """적지 않았거나, 1 이거나, 다른 서버의 수를 올렸다."""
    lab = laps(_with(MERGING, at_once))
    lab.bench.new()
    lab.bench.new("# Second")
    assert lab.lap() == _woke("analyze", "AC")
    _status(lab, "A", "C")
    assert _said(lab) == "A working · B waiting for omlx · C working"
    assert lab.lap() == "A room is working: #1 analyze A"


def test_two_at_once_work_together_on_one_task(laps) -> None:
    """건은 여전히 하나씩이다 — 자리가 남아도 둘째 건은 시작하지 않는다."""
    lab = laps(_with(MERGING, {"omlx": 5}))
    lab.bench.new()
    lab.bench.new("# Second")
    assert lab.lap() == _woke("analyze", "ABC")
    _status(lab, "A", "B", "C")
    assert _said(lab) == "A working · B working · C working"
    assert lab.lap() == "A room is working: #1 analyze A"


def test_a_third_model_waits_until_a_place_is_free(laps) -> None:
    flow = _with(MERGING, {"omlx": 2})
    flow["steps"][0]["models"][2]["endpoint"] = "omlx"
    lab = laps(flow)
    n = lab.bench.new()
    assert lab.lap() == _woke("analyze", "AB")
    _status(lab, "A", "B")
    assert _said(lab) == "A working · B working · C waiting for omlx"
    assert lab.lap() == "A room is working: #1 analyze A"
    lab.bench.part("analyze/B", n, "callers")
    _status(lab, "A")
    assert _said(lab) == "A working · B sent · C waiting"
    assert lab.lap() == "Woke #1 analyze C"


def test_votes_open_only_when_every_result_is_in(laps) -> None:
    lab = laps(_with(VOTING, {"omlx": 2}))
    n = lab.bench.new()
    assert lab.lap() == _woke("design", "ABC")
    lab.bench.round(n, texts="AB")
    _status(lab, "C")
    assert lab.lap() == "A room is working: #1 design C"
    lab.bench.round(n, texts="C")
    _status(lab)
    assert lab.lap() == _woke("design", "ABC")
    assert _said(lab).startswith("round 1 of 2 · voting · ")


def test_a_room_that_asks_holds_the_others(laps) -> None:
    flow = _with(MERGING, {"omlx": 2})
    flow["steps"][0]["models"][2]["endpoint"] = "omlx"
    lab = laps(flow)
    n = lab.bench.new()
    lab.lap()
    lab.bench.part("analyze/B", n, "callers")
    lab.board.created[0]["awaiting_input"] = True
    assert lab.lap() == "Waiting for your answer: #1 analyze A"
    assert len(lab.board.created) == 2


@pytest.mark.parametrize("at_once", [None, {"local": 1}])
def test_an_audit_has_its_server_alone(audited, at_once) -> None:
    lab = audited(at_once)
    lab.decided()
    assert lab.lap() == "Auditing…"
    lab.started(1)


def test_an_audit_takes_one_place(audited) -> None:
    lab = audited({"local": 2}, lines=2)
    n = lab.bench.new()
    lab.bench.human(n, "note", note="Keep it short.")
    assert lab.lap() == "Woke #1 write A · Auditing…"
    _status(lab, "A")
    assert _said(lab) == "A working · B waiting for local"
    lab.started(1)
    lab.end()
    assert _said(lab) == "A working · B waiting"
    assert lab.lap() == "Woke #1 write B"


def test_an_audit_waits_when_rooms_take_every_place(audited) -> None:
    lab = audited({"local": 2}, lines=2)
    n = lab.bench.new()
    lab.lap()
    _status(lab, "A", "B")
    lab.bench.human(n, "note", note="Keep it short.")
    assert lab.lap() == "A room is working: #1 write A"
    assert lab.runs() == []


def test_an_audit_starts_beside_a_working_room(audited) -> None:
    lab = audited({"local": 2})
    n = lab.bench.new()
    lab.lap()
    _status(lab, "A")
    lab.bench.human(n, "note", note="Keep it short.")
    assert lab.lap() == "A room is working: #1 write · Auditing…"
    lab.started(1)


# ── 프리셋·고치기 ──


def _saved_preset(bench) -> dict:  # noqa: F811
    file = bench.dir.parent / ".presets" / "t.json"
    return json.loads(file.read_text(encoding="utf-8"))


def test_save_as_preset_leaves_it_out(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow(_with(FLOW, {"local": 2}))
    c.post("/f/t/save-preset", headers=ORIGIN)
    saved = _saved_preset(bench)
    assert "at_once" not in saved and saved["rules"] == FLOW["rules"]


def test_modify_sets_and_removes_it_without_a_restart(board, bench) -> None:  # noqa: F811
    cfg, store, c = board
    room = _room(store, cfg, flow="t", step="write", case=1, knobs={"model": "m"})
    before = store.get(room).knobs
    new = {**FLOW, "at_once": {"local": 2}}
    said = c.post("/api/flows/t/preview", json=new).json()
    assert said == {"problem": None, "restart": []}
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert r.json() == {"url": "/f/t/?saved=0"}
    assert _on_disk(bench) == new and store.get(room).knobs == before
    r = c.post("/f/t/modify", json={**FLOW, "at_once": {"local": 0}}, headers=ORIGIN)
    assert r.status_code == 409 and _on_disk(bench) == new
    c.post("/f/t/modify", json=FLOW, headers=ORIGIN)
    assert _on_disk(bench) == FLOW


def test_the_draft_carries_it_into_the_flow(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    draft = {**FLOW, "name": "new", "at_once": {"local": 2}}
    assert c.put("/api/draft", json=draft).json()["check"] is None
    assert c.post("/api/draft/create", headers=ORIGIN).status_code == 200
    made = bench.dir.parent / "new" / "flow.json"
    assert json.loads(made.read_text()) == draft
