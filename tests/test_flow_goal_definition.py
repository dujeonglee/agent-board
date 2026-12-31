"""목표(`goal`)가 정의·프리셋·고치기에서 어떻게 다뤄지는가 (v1.80.0)."""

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

GOAL = {"text": "Every page is true.", "endpoint": "local", "model": "m"}


@pytest.mark.parametrize(
    "change,said",
    [
        ({}, None),
        ({"tasks": 1, "folder": "/x", "how": "share"}, None),
        ({"folder": "/x", "how": "copy"}, None),
        ({"folder": ""}, None),
        ({"text": " "}, "The goal needs a text."),
        ({"model": ""}, "The goal needs a server and a model."),
        ({"tasks": 0}, "The goal's tasks per Start is a whole number from 1."),
        ({"tasks": True}, "The goal's tasks per Start is a whole number from 1."),
        ({"folder": 3}, "The goal's folder is a path."),
        ({"folder": "/x"}, "The goal's folder is used by copy or share."),
    ],
)
def test_what_a_goal_needs(change, said) -> None:
    assert problem({**FLOW, "goal": {**GOAL, **change}}) == said


def test_a_goal_is_an_object() -> None:
    assert problem({**FLOW, "goal": "x"}) == "The goal needs a text."


def test_save_as_preset_leaves_the_goal_out(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow({**FLOW, "goal": GOAL})
    c.post("/f/t/save-preset", headers=ORIGIN)
    saved = json.loads((bench.dir.parent / ".presets" / "t.json").read_text())
    assert "goal" not in saved and saved["rules"] == FLOW["rules"]


def test_modify_sets_and_removes_the_goal(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    new = {**_edited(), "goal": GOAL}
    assert c.post("/f/t/modify", json=new, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == new
    gone = {**new, "goal": {**GOAL, "endpoint": "nowhere"}}
    r = c.post("/f/t/modify", json=gone, headers=ORIGIN)
    assert r.status_code == 409 and r.json()["detail"].startswith("Goal: ")
    assert _on_disk(bench) == new
    c.post("/f/t/modify", json=_edited(), headers=ORIGIN)
    assert _on_disk(bench) == FLOW


def test_the_draft_carries_the_goal_into_the_flow(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    draft = {**FLOW, "name": "new", "goal": GOAL}
    assert c.put("/api/draft", json=draft).json()["check"] is None
    assert c.post("/api/draft/create", headers=ORIGIN).status_code == 200
    made = json.loads((bench.dir.parent / "new" / "flow.json").read_text())
    assert made["goal"] == GOAL
