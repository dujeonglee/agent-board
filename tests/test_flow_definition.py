"""흐름의 정의 판정·갈 곳·그림(`agent_board.flow.definition`) — 보드·엔진·인스턴스가 함께 쓰는 하나."""

from __future__ import annotations

import copy

import pytest
from test_flow_engine import FLOW

from agent_board.flow.definition import destinations, picture, problem


def flow_with(**change) -> dict:
    """FLOW 의 사본 — ``change`` 는 `s<단계 번호>_<열쇠>` 또는 흐름의 열쇠 → 값."""
    f = copy.deepcopy(FLOW)
    for key, value in change.items():
        if "_" in key:
            i, k = key.split("_", 1)
            f["steps"][int(i[1:]) - 1][k] = value
        else:
            f[key] = value
    return f


def test_the_test_flow_has_no_problem() -> None:
    assert problem(FLOW) is None


@pytest.mark.parametrize(
    "flow,said",
    [
        ([], "The flow file is not a flow definition."),
        ({"name": "t"}, "The flow file is not a flow definition."),
        (flow_with(name=""), "Name the flow."),
        (
            flow_with(name="Big"),
            "The flow name uses lowercase letters, digits and hyphens.",
        ),
        (
            {"name": "t", "steps": [FLOW["steps"][0]]},
            "A flow has a model step and your step at least.",
        ),
        (flow_with(s2_name=""), "Step 2 needs a name."),
        (
            flow_with(s2_name="Re view"),
            "Step 2: the name uses lowercase letters, digits and hyphens.",
        ),
        (flow_with(s2_name="human"), "Step 2: human is a reserved name."),
        (flow_with(s2_name="closed"), "Step 2: closed is a reserved name."),
        (flow_with(s2_name="write", s2_to=[]), "Two steps are named write."),
        (flow_with(s2_by="robot"), "Step 2 (review) is done by a model or by you."),
        (flow_with(s1_by="human"), "The first step is done by a model."),
        (
            flow_with(
                s4_by="model",
                s4_prompt="p",
                s4_models=[{"endpoint": "e", "model": "m"}] * 2,
                s4_ends="merge",
            ),
            "Step 4 (you) closes the task, so it has one model.",
        ),
        (flow_with(s2_prompt=" "), "Step 2 (review) needs a prompt."),
        (
            flow_with(s2_models=[{"endpoint": "local", "model": ""}]),
            "Step 2 (review) needs a server and a model.",
        ),
        (flow_with(s2_to="write"), "Step 2 (review): sends-to is a list of steps."),
        (
            flow_with(s2_to=["review"]),
            "Step 2 (review) sends to review, which is not another step of this flow.",
        ),
        (
            flow_with(s2_to=["nope"]),
            "Step 2 (review) sends to nope, which is not another step of this flow.",
        ),
    ],
)
def test_problem_says_the_first_thing_missing(flow, said) -> None:
    assert problem(flow) == said


def test_destinations_are_to_or_the_step_below_or_none() -> None:
    steps = FLOW["steps"]
    assert [destinations(steps, i) for i in range(4)] == [
        ["review"],
        ["write", "check"],
        ["you", "write"],
        [],
    ]


def test_the_picture_draws_straight_forward_and_back_arrows() -> None:
    svg = picture(FLOW["steps"])
    assert svg.count("<rect ") == 4
    assert (
        svg.count('marker-end="url(#pa)"') == 3
    )  # write→review, review→check, check→you
    assert svg.count('marker-end="url(#pb)"') == 2  # review→write, check→write
    assert 'marker-end="url(#pf)"' not in svg
    jump = flow_with(s1_to=["check"])
    assert picture(jump["steps"]).count('marker-end="url(#pf)"') == 1
    assert "&lt;b&gt;" in picture([{"name": "<b>", "by": "model"}])
