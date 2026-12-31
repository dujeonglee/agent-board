"""목표(`goal`)가 정의·프리셋·고치기에서 어떻게 다뤄지는가 (v1.80.0)."""

from __future__ import annotations

import json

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


def test_the_definition_does_not_know_a_goal() -> None:
    assert problem({**FLOW, "goal": {}}) is None


def test_save_as_preset_keeps_a_goal(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow({**FLOW, "goal": GOAL})
    c.post("/f/t/save-preset", headers=ORIGIN)
    saved = json.loads((bench.dir.parent / ".presets" / "t.json").read_text())
    assert saved["goal"] == GOAL


def test_modify_does_not_set_a_goal(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    new = {**_edited(), "goal": GOAL}
    assert c.post("/f/t/modify", json=new, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == _edited()
