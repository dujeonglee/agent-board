"""모델이 하나인 단계만 있는 흐름의 고정 시험 — 한 단계가 여러 모델을 갖게 되어도(v1.65.0) 그런 흐름은 그대로다.

값은 v1.64.0 의 출력을 그대로 적은 것이다. 정의의 모양은 맨 위의 `served` 와 `DEFINED` 둘에만 있다 — 모양이 바뀌면
그 둘만 고치고, 아래의 단언은 고치지 않는다."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_flow_engine import Bench
from test_flow_serve import RoomBoard, Serve

from agent_board.flow.definition import picture

# ── 정의의 모양 ──


def served(endpoint: str, model: str, thinking: str) -> dict:
    """모델 단계의 서버·모델·사고 — 정의에 적는 모양."""
    return {"models": [{"endpoint": endpoint, "model": model, "thinking": thinking}]}


# `flow view` 의 단계에서 정의를 그대로 옮긴 칸 — 정의의 모양을 따라 바뀐다
DEFINED = {"models", "ends"}

FLOW = {
    "name": "t",
    "rules": "Be brief.",
    "steps": [
        {
            "name": "write",
            "by": "model",
            **served("local", "m", "off"),
            "prompt": "Write the change.",
            "to": [],
        },
        {
            "name": "review",
            "by": "model",
            **served("local", "m2", "on"),
            "prompt": "Review the change.",
            "to": ["write", "check"],
        },
        {"name": "check", "by": "human", "to": ["you", "write"]},
        {"name": "you", "by": "human", "to": []},
    ],
}

# ── 고정한 값 ──

COMMON = """\
## How a cycle goes

- `flow next` says whether it is your turn and how to finish. If it says NOTHING, stop.
- `flow show` prints the task and everything the earlier steps wrote — read it before you start. It takes no arguments.
- Write what you did (or why you send the task where you send it) in a text file under `tmp/`, then send it once:
  the command from the table above, with that file as FILE. Sending moves the task on; do it once per cycle.

## Where files live

- This room's folder is yours alone, and it is removed when the task closes.
- <SHARED> is the flow's shared folder (also in `$FLOW_SHARED`). Every step and every task of this flow uses it,
  and it stays when a task closes. Put there what another step, or a later task, should find; read what they left.
- Other than that, only what you send with `flow send` passes between steps.

## Rules for every step

Be brief.
"""

WRITE_MD = (
    """\
Write the change.

## Your commands

| command | the task then goes to |
|---|---|
| `flow send FILE` | review |

"""
    + COMMON
)

REVIEW_MD = (
    """\
Review the change.

## Your commands

| command | the task then goes to |
|---|---|
| `flow send write FILE` | write |
| `flow send check FILE` | check |

"""
    + COMMON
)

READ = "Read it with: flow show. Finish with:"


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path, FLOW)


def test_step_md_and_the_room_settings(bench: Bench) -> None:
    shared = str(bench.dir / "shared")
    assert bench.ok("step-text", step="write") == WRITE_MD.replace("<SHARED>", shared)
    assert bench.ok("step-text", step="review") == REVIEW_MD.replace("<SHARED>", shared)
    assert bench.ok("room-settings", step="write") == "local m off\n"
    assert bench.ok("room-settings", step="review") == "local m2 on\n"


def test_next_and_todo_through_one_case(bench: Bench) -> None:
    n = bench.new()

    def says(step: str) -> str:
        return bench.ok("next", step=step, case=n)

    first = f"STEP write — case #1 Fix the parser; first time. {READ} flow send FILE\n"
    assert says("write") == first
    assert bench.ok("todo") == f"1 write {first}"
    not_now = "NOTHING — case #1 is {}; it is not this room's turn. Stop.\n"
    assert says("review") == not_now.format("write")

    assert bench.send("write", n) == "case #1: write send — now review\n"
    assert says("write") == not_now.format("review")
    review = (
        f"STEP review — case #1 Fix the parser; first time. {READ} "
        "flow send <step> FILE\n"
    )
    assert says("review") == review
    assert bench.ok("todo") == f"1 review {review}"

    assert bench.send("review", n, "write") == "case #1: review send — now write\n"
    back = (
        "STEP write — case #1 Fix the parser; back here after 1 earlier time(s). "
        f"{READ} flow send FILE\n"
    )
    assert says("write") == back
    bench.human(n, "note", note="mind the tests")  # 의견은 횟수에 들지 않는다
    assert says("write") == back
    assert bench.ok("todo") == f"1 write {back}"
    assert bench.ok("status") == "#1 write                Fix the parser\n"

    bench.send("write", n)
    bench.send("review", n, "check")
    assert bench.ok("todo") == ""
    assert bench.send("write", n, ok=False) == (
        "flow: case #1 is at check, the person's turn; this is write\n"
    )


def one_lap(bench: Bench) -> int:
    """한 바퀴를 돌고 사람에게 온 건 — write → review → write(의견) → review → check."""
    n = bench.new()
    bench.send("write", n, note="wrote it")
    bench.send("review", n, "write", note="fix the name")
    bench.human(n, "note", note="mind the tests")
    bench.send("write", n, note="fixed")
    bench.send("review", n, "check", note="good")
    return n


def test_the_events_one_lap_writes(bench: Bench) -> None:
    n = one_lap(bench)
    got = [
        (e["by"], e["name"], e["from_state"], e["to_state"], e["note"])
        for e in bench.events(n)
    ]
    assert got == [
        ("write", "write send", "write", "review", "wrote it"),
        ("review", "review send", "review", "write", "fix the name"),
        ("human", "write note", "write", "write", "mind the tests"),
        ("write", "write send", "write", "review", "fixed"),
        ("review", "review send", "review", "check", "good"),
    ]


def test_show_prints_the_task_and_every_event(bench: Bench) -> None:
    n = one_lap(bench)
    at = [e["at"] for e in bench.events(n)]
    said = f"""\
# case #1 Fix the parser
now at: check

## The task
# Fix the parser

It drops the last line.

## write — write send (write → review, {at[0]})
wrote it

## review — review send (review → write, {at[1]})
fix the name

## human — write note (write → write, {at[2]})
mind the tests

## write — write send (write → review, {at[3]})
fixed

## review — review send (review → check, {at[4]})
good
"""
    assert bench.ok("show", step="write", case=n) == said
    assert bench.ok("show", step="review", case=n) == said
    assert bench.ok("show", step="human", case=n) == said


def test_view(bench: Bench) -> None:
    one_lap(bench)
    bench.human(bench.new("# Second"), "drop", note="no")
    bench.human(bench.new("# Third"), "note", note="soon")
    view = bench.view()
    steps = [
        {k: v for k, v in s.items() if k not in DEFINED} for s in view.pop("steps")
    ]
    assert view == {
        "name": "t",
        "running": False,
        "shared": str(bench.dir / "shared"),
        "done": [{"n": 2, "title": "Second", "state": "closed"}],
        "open": 2,
        "need_you": 1,
    }
    third = {"n": 3, "title": "Third", "state": "write", "noted": True}
    first = {"n": 1, "title": "Fix the parser", "state": "check", "noted": False}
    assert steps == [
        {
            "name": "write",
            "by": "model",
            "prompt": "Write the change.",
            "to": ["review"],
            "cases": [third],
        },
        {
            "name": "review",
            "by": "model",
            "prompt": "Review the change.",
            "to": ["write", "check"],
            "cases": [],
        },
        {
            "name": "check",
            "by": "human",
            "prompt": "",
            "to": ["you", "write"],
            "cases": [first],
        },
        {"name": "you", "by": "human", "prompt": "", "to": [], "cases": []},
    ]


def test_view_case(bench: Bench) -> None:
    n = bench.new()
    bench.send("write", n, note="wrote it")
    got = bench.view_case(n)
    (event,) = bench.events(n)
    at_review = {
        "n": 1,
        "state": "review",
        "title": "Fix the parser",
        "body": "# Fix the parser\n\nIt drops the last line.",
        "created_at": got["created_at"],
        "events": [event],
        "noted": False,
        "human": False,
        "sends": [],
        "accept": False,
        "closed": False,
    }
    assert got == at_review
    assert event == {
        "id": 1,
        "case_n": 1,
        "at": event["at"],
        "by": "write",
        "name": "write send",
        "from_state": "write",
        "to_state": "review",
        "note": "wrote it",
    }


def test_the_picture_has_only_the_names_in_the_boxes(bench: Bench) -> None:
    drawn = picture(FLOW["steps"])
    assert '<svg viewBox="0 0 570 174"' in drawn
    boxes = drawn[drawn.index("<rect") : drawn.index("</svg>")]
    box = (
        '<rect x="{x}" y="70" width="110" height="34" rx="6" fill="var(--{fill})" '
        'stroke="var(--{line})"/><text x="{mid}" y="91" text-anchor="middle" '
        'font-size="12" fill="currentColor">{name}</text>'
    )
    assert boxes == "".join(
        box.format(x=x, mid=x + 55, name=name, fill=fill, line=line)
        for x, name, fill, line in [
            (10, "write", "card", "line"),
            (150, "review", "card", "line"),
            (290, "check", "you", "you-line"),
            (430, "you", "you", "you-line"),
        ]
    )


# ── 배차 바퀴 ──


def test_the_laps_sentences_and_the_rooms(bench: Bench) -> None:
    """두 방이 차례로 깨어나고 사람에게 온다 — 바퀴의 문장(인스턴스의 로그), 방의 제목, 받은 말."""
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    n = bench.new()
    (bench.dir / "state" / "started").touch()
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: "POST p1:/api/input" in rb.requests, "the first wake")
        bench.send("write", n)
        serve.wait_until(lambda: "POST p2:/api/input" in rb.requests, "the second wake")
        bench.send("review", n, "check")
        serve.wait_for("Waiting for you: 1 task(s)")
    finally:
        serve.close()
        rb.close()
    # 유예 안의 바퀴가 끼면 "일하는 중" 이 한 번 더 찍힌다 — 때에 달린 줄이라 뺀다
    said = [line.split(" ", 2)[2].strip() for line in serve.proc.stdout]
    assert [s for s in said if not s.startswith("A room is working")] == [
        "Woke #1 write",
        "Woke #1 review",
        "Waiting for you: 1 task(s)",
    ]
    assert [p["topic"] for p in rb.created] == ["t #1 write", "t #1 review"]
    assert [p["knobs"]["model"] for p in rb.created] == ["m", "m2"]


def test_the_sentences_of_a_room_that_does_not_send(bench: Bench) -> None:
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    bench.new()
    (bench.dir / "state" / "started").touch()
    serve = Serve(bench)
    try:
        serve.wait_for("Ended without sending: #1 write", 40)
        ended = serve.state()
        rb.created[0]["awaiting_input"] = True
        serve.wait_for("Waiting for your answer: #1 write")
        waiting = serve.state()
    finally:
        serve.close()
        rb.close()
    said = [line.split(" ", 2)[2].strip() for line in serve.proc.stdout]
    assert said == [
        "Woke #1 write",
        "A room is working: #1 write",
        "Woke #1 write again",
        "A room is working: #1 write",
        "Ended without sending: #1 write",
        "Waiting for your answer: #1 write",
    ]
    assert (ended["need_you"], ended["ended"], ended["waiting"]) == (1, {"1": "p1"}, {})
    assert (waiting["need_you"], waiting["ended"]) == (1, {})
    assert waiting["waiting"] == {"1": "p1"}
