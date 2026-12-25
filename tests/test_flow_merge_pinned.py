"""머지로 끝나는 단계의 고정 시험 — 투표로 끝나는 단계가 생겨도(v1.66.0) 머지는 그대로다.

값은 v1.65.0 의 출력을 그대로 적은 것이다. `test_flow_merge.py` 가 부분만 보는 것(`STEP.md` 전문, `todo` 의 줄, `view` 와
`view-case` 의 칸)을 글자까지 고정한다. 아래의 단언은 고치지 않는다."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_flow_merge import FLOW, Rooms
from test_flow_one_model import COMMON

STEP_MD = (
    """\
Read the code.

## Your angle

Where the bug is

## Your commands

| command | the task then goes to |
|---|---|
| `flow send FILE` | fix, when every model has sent |

"""
    + COMMON.split("\n## Rules for every step")[0]
    + """
## Other models do this step too

- Several models do this same step for this task, each from its own angle, each in its own room. The task goes on when
  every one has sent, and the next step reads all of it.
- What the others write is not shown to you until all have sent. Do not look for it or wait for it: do your part and send.
- Do not change or remove files that someone else put in the shared folder.
"""
)


@pytest.fixture
def bench(tmp_path: Path) -> Rooms:
    return Rooms(tmp_path, FLOW)


def test_the_whole_step_md_of_a_merging_room(bench: Rooms) -> None:
    said = STEP_MD.replace("<SHARED>", str(bench.dir / "shared"))
    assert bench.as_("analyze/A", 1, "step-text") == said


def test_todo_and_next_say_the_same_line(bench: Rooms) -> None:
    n = bench.new()
    line = (
        "STEP analyze — case #1 Fix the parser; first time. "
        "Read it with: flow show. Finish with: flow send FILE\n"
    )
    assert bench.as_("analyze/A", n, "next") == line
    bench.part("analyze/B", n, "callers")
    assert bench.ok("todo") == f"1 analyze/A {line}1 analyze/C {line}"
    assert bench.as_("analyze/C", n, "next") == line


def test_view_and_view_case_of_a_merging_step(bench: Rooms) -> None:
    n = bench.new()
    bench.part("analyze/B", n, "callers")
    view = bench.view()
    assert (view["open"], view["need_you"]) == (1, 0)
    (case,) = view["steps"][0]["cases"]
    seen = {k: case[k] for k in ("n", "title", "state", "noted", "sent")}
    assert seen == {
        "n": 1,
        "title": "Fix the parser",
        "state": "analyze",
        "noted": False,
        "sent": ["B"],
    }
    got = bench.view_case(n)
    assert set(got) == {
        *("n", "state", "title", "body", "created_at", "events"),
        *("noted", "human", "sends", "accept", "closed"),
    }
    assert (got["human"], got["sends"], got["accept"]) == (False, [], False)


def test_show_after_the_merge(bench: Rooms) -> None:
    n = bench.new()
    for e in "ABC":
        bench.part(f"analyze/{e}", n, f"from {e}")
    at = [e["at"] for e in bench.events(n)]
    said = f"""\
# case #1 Fix the parser
now at: fix

## The task
# Fix the parser

It drops the last line.

## analyze/A — analyze part (analyze → analyze, {at[0]})
from A

## analyze/B — analyze part (analyze → analyze, {at[1]})
from B

## analyze/C — analyze part (analyze → analyze, {at[2]})
from C

## analyze — analyze send (analyze → fix, {at[3]})
Merged 3 parts.
"""
    assert bench.as_("fix/A", n, "show") == said
    assert bench.as_("analyze/B", n, "show") == said
