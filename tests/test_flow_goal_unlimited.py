"""목표의 `tasks` 가 0 일 때 (v1.86.0)."""

from __future__ import annotations

import pytest
from test_flow_engine import FLOW

from agent_board.flow.definition import problem

GOAL = {"text": "Every page is true.", "endpoint": "local", "model": "m"}
SAID = "The goal's tasks per Start is a whole number from 1."


@pytest.mark.parametrize("tasks", [0, -1, False, "", None, 1.5])
def test_what_is_refused(tasks) -> None:
    assert problem({**FLOW, "goal": {**GOAL, "tasks": tasks}}) == SAID
