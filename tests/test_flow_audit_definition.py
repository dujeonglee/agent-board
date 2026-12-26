"""감사 모델(`auditor`)이 정의·프리셋·고치기에서 어떻게 다뤄지는가 (v1.70.0)."""

from __future__ import annotations

import json

import pytest
from test_flow_engine import FLOW
from test_flow_modify import (  # noqa: F401
    ORIGIN,
    _edited,
    _on_disk,
    bench,
    board,
)

from agent_board.flow.definition import problem

AUDITOR = {"endpoint": "local", "model": "m", "thinking": "on"}


@pytest.mark.parametrize("auditor", [{}, None, "m", {"endpoint": "local"}])
def test_an_auditor_needs_a_server_and_a_model(auditor) -> None:
    said = "The auditor needs a server and a model."
    assert problem({**FLOW, "auditor": auditor}) == said
    assert problem({**FLOW, "auditor": AUDITOR}) is None


def test_the_name_leaves_room_for_the_audit_preset() -> None:
    long = {**FLOW, "name": "a" * 35}
    assert problem(long) is None
    assert problem({**long, "auditor": AUDITOR}) == (
        "The flow name is too long for its audit preset. "
        "Use 34 characters or fewer, or remove the auditor."
    )
    assert problem({**FLOW, "name": "a" * 34, "auditor": AUDITOR}) is None


def test_save_as_preset_leaves_the_auditor_out(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow({**FLOW, "auditor": AUDITOR})
    c.post("/f/t/save-preset", headers=ORIGIN)
    saved = json.loads((bench.dir.parent / ".presets" / "t.json").read_text())
    assert "auditor" not in saved and saved["rules"] == FLOW["rules"]


def test_modify_sets_and_removes_the_auditor(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    new = {**_edited(), "auditor": AUDITOR}
    assert c.post("/f/t/modify", json=new, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == new
    gone = {**new, "auditor": {**AUDITOR, "endpoint": "nowhere"}}
    r = c.post("/f/t/modify", json=gone, headers=ORIGIN)
    assert r.status_code == 409 and r.json()["detail"].startswith("Auditor: ")
    assert _on_disk(bench) == new
    c.post("/f/t/modify", json=_edited(), headers=ORIGIN)
    assert _on_disk(bench) == FLOW


def test_the_draft_carries_the_auditor_into_the_flow(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    draft = {**FLOW, "name": "new", "auditor": AUDITOR}
    assert c.put("/api/draft", json=draft).json()["check"] is None
    assert c.post("/api/draft/create", headers=ORIGIN).status_code == 200
    made = bench.dir.parent / "new" / "flow.json"
    assert json.loads(made.read_text()) == draft


def test_the_list_brings_the_report_and_the_reasons(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow(FLOW)
    c.post("/f/t/save-preset", headers=ORIGIN)
    file = bench.dir.parent / ".presets" / "t.json"
    preset = json.loads(file.read_text())
    preset["audit"] = "## What the records show"
    preset["steps"][0]["why"] = "Too long in #1."
    file.write_text(json.dumps(preset))
    rows = {p["name"]: p for p in c.get("/api/presets").json()}
    assert (rows["t"]["audit"], rows["t"]["why"], rows["t"]["problem"]) == (
        "## What the records show",
        {"write": "Too long in #1."},
        None,
    )
    assert (rows["sw-improve"]["audit"], rows["sw-improve"]["why"]) == ("", {})


def test_the_rooms_text_does_not_know_the_auditor(bench) -> None:  # noqa: F811
    bench.new()
    before = bench.ok("step-text", step="write", case=1)
    bench.write_flow({**FLOW, "auditor": AUDITOR})
    assert bench.ok("step-text", step="write", case=1) == before
