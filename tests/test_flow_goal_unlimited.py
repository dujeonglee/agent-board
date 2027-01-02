"""목표의 `tasks` 가 0 일 때 (v1.86.0)."""

from __future__ import annotations

import pytest
from test_flow_engine import FLOW
from test_flow_goal import DONE, _flow, make  # noqa: F401

from agent_board.flow.definition import problem

GOAL = {"text": "Every page is true.", "endpoint": "local", "model": "m"}
SAID = "The goal's tasks per Start is a whole number from 0."


@pytest.mark.parametrize("tasks", [-1, False, "", None, 1.5])
def test_what_is_refused(tasks) -> None:
    assert problem({**FLOW, "goal": {**GOAL, "tasks": tasks}}) == SAID


def test_zero_has_no_limit(make) -> None:  # noqa: F811
    assert problem({**FLOW, "goal": {**GOAL, "tasks": 0}}) is None
    lab = make(_flow(tasks=0))
    assert lab.line() == "Goal: 0 tasks made since Start."
    lab.asked()
    lab.dropped()
    assert lab.line() == "Goal: 1 task made since Start."
    for _ in range(11):  # 기본값 10 을 넘긴다
        lab.asked()
        lab.dropped()
    assert lab.line() == "Goal: 12 tasks made since Start."
    lab.asked(DONE)
    assert lab.lap() == "Stopped"
    assert lab.line() == "Goal reached: Task #1 checked every page."
