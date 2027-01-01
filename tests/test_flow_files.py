"""건이 지나가는 동안 넘어가는 방의 계산(`rounds.since`·`files_at`) — 다음 방은 그 방의 브랜치에서 갈라진다."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from test_flow_merge import Rooms

from agent_board.flow.rounds import files_at, since

LINE = {"endpoint": "local", "model": "m", "thinking": "off"}
FAR = {**LINE, "endpoint": "far", "model": "big"}

# read(머지) → design(투표) → build(하나) → you(사람, 어디로든 되돌린다)
FLOW = {
    "name": "t",
    "steps": [
        {
            "name": "read",
            "by": "model",
            "models": [LINE, FAR],
            "ends": "merge",
            "prompt": "Read it.",
            "to": [],
        },
        {
            "name": "design",
            "by": "model",
            "models": [LINE, FAR],
            "ends": "vote",
            "rounds": 2,
            "prompt": "Design it.",
            "to": [],
        },
        {
            "name": "build",
            "by": "model",
            "models": [LINE],
            "prompt": "Build it.",
            "to": ["read", "design", "you"],
        },
        {"name": "you", "by": "human", "to": ["read", "design", "build"]},
    ],
}
ORDER = [s["name"] for s in FLOW["steps"]]


class Log:
    """사건을 손으로 적는 장부 — 엔진이 적는 모양 그대로."""

    def __init__(self) -> None:
        self.events: list[dict] = []
        self.at = ORDER[0]

    def add(self, by: str, what: str, to: str = "", note: str = "x") -> int:
        e = {
            "id": len(self.events) + 1,
            "by": by,
            "name": f"{self.at} {what}",
            "from_state": self.at,
            "to_state": to or self.at,
            "note": note,
        }
        self.events.append(e)
        self.at = e["to_state"]
        return e["id"]

    def merge(self, to: str = "design") -> int:
        for e in "AB":
            self.add(f"read/{e}", "part")
        return self.add("read", "send", to, "Merged 2 parts.")

    def vote(self, *rounds: str) -> int | None:
        """바퀴마다 두 표 — 마지막이 몰표면 build 로 간다."""
        for votes in rounds:
            for e in "AB":
                self.add(f"design/{e}", "part")
            for e, to in zip("AB", votes, strict=True):
                self.add(f"design/{e}", f"vote {to}")
        if len(set(rounds[-1])) == 1:
            return self.add("design", "send", "build", f"Recommended: {rounds[-1][0]}")
        return None

    def files(self):
        return files_at(ORDER, self.events)

    def since(self, step: str) -> int:
        return since(ORDER, step, self.events)


# ── 지금의 방 ──


def test_a_merge_and_a_person_pass_only_text() -> None:
    log = Log()
    assert log.files() is None and log.since("read") == 0
    log.merge()
    assert log.files() is None
    log.vote("BB")
    at = log.files()
    log.add("build", "send", "you")
    assert log.files() == ("build", "A", log.since("build")) != at
    log.add("human", "note")
    log.add("human", "send", "read", "Picked: B. — a person's own words")
    log.merge()
    assert log.files()[:2] == ("build", "A")


@pytest.mark.parametrize(("votes", "won"), [(["BB"], "B"), (["AB", "AA"], "A")])
def test_a_vote_passes_the_folder_of_the_result(votes, won) -> None:
    log = Log()
    entered = log.merge()
    log.vote(*votes)
    assert log.files() == ("design", won, entered)


def test_a_pick_passes_the_folder_of_the_picked_result() -> None:
    log = Log()
    entered = log.merge()
    log.vote("AB", "AB")
    assert log.files() is None
    log.add("human", "send", "build", "Picked: B.\n\nresult")
    assert log.files() == ("design", "B", entered)


def test_a_closed_task_keeps_its_folder() -> None:
    log = Log()
    log.merge()
    log.vote("BB")
    log.add("build", "send", "you")
    at = log.files()
    log.add("human", "accept", "closed")
    assert log.files() == at


def test_since_changes_only_when_the_step_is_entered_forward() -> None:
    log = Log()
    first = log.merge()
    built = log.vote("BB")
    assert (log.since("design"), log.since("build")) == (first, built)
    log.add("build", "send", "design")  # 뒤로 — 있던 방
    assert (log.since("design"), log.since("build")) == (first, built)
    again = log.vote("AB", "AA")  # 바퀴 사이에도 그대로, 앞으로 가면 새 방
    assert (log.since("design"), log.since("build")) == (first, again)
    assert log.files() == ("design", "A", first)


def test_the_old_room_can_be_the_one_the_new_one_starts_from() -> None:
    """build 가 보낸 뒤 머지를 거쳐 다시 build 로 — 지울 옛 방의 브랜치에서 새 방이 갈라진다. 둘은 `since` 로 갈린다."""
    flow = ["read", "build", "you"]
    merge = [
        ("read/A", "read part", "read", "read"),
        ("read/B", "read part", "read", "read"),
        ("read", "read send", "read", "build"),
    ]
    events = [
        *merge,
        ("build", "build send", "build", "you"),
        ("human", "you send", "you", "read"),
        *merge,
    ]
    keys = ("by", "name", "from_state", "to_state")
    events = [
        {"id": i, "note": "x", **dict(zip(keys, e, strict=True))}
        for i, e in enumerate(events, 1)
    ]
    assert files_at(flow, events) == ("build", "A", 3)
    assert since(flow, "build", events) == 8


@pytest.mark.parametrize("seed", range(40))
def test_on_any_path_what_passes_is_a_room_that_was_made(seed: int) -> None:
    """무작위로 보내고 되돌리고 고른다 — 넘어가는 방은 언제나 바퀴가 만든 적이 있는 방이다."""
    pick = random.Random(seed)
    log, rooms = Log(), set()
    for _ in range(30):
        step = log.at
        names = {"read": "AB", "design": "AB", "build": "A"}.get(step, "")
        files = log.files()
        assert files is None or files in rooms
        rooms |= {(step, e, log.since(step)) for e in names}
        was = {s: log.since(s) for s in ORDER}
        back = False
        if step == "read":
            log.merge()
        elif step == "design":
            if log.vote(pick.choice(["AA", "BB", "AB"])) is None:
                log.add("human", "send", "build", f"Picked: {pick.choice('AB')}.\n\nx")
        else:
            to = pick.choice(FLOW["steps"][ORDER.index(step)]["to"])
            back = ORDER.index(to) < ORDER.index(step)
            log.add("build" if step == "build" else "human", "send", to)
        for s in ORDER:
            entered = s == log.at and not back
            assert (log.since(s) != was[s]) is entered, (s, log.at)


# ── 엔진 ──


@pytest.fixture
def bench(tmp_path: Path) -> Rooms:
    return Rooms(tmp_path, FLOW)


def start(bench: Rooms, post: str = "p0", text: str = "# Fix it") -> int:
    return int(bench.ok("new", post, bench.note(bench.tmp / "h", text), step="human"))


def part(bench: Rooms, who: str, n: int, *to: str) -> str:
    return bench.as_(who, n, "send", *to, bench.note(bench.tmp / "r" / who, "x"))


def vote(bench: Rooms, n: int, votes: str) -> None:
    for e in "AB":
        part(bench, f"design/{e}", n)
    for e, to in zip("AB", votes, strict=True):
        file = bench.note(bench.tmp / "v", "y")
        bench.as_(f"design/{e}", n, "vote", to, file)
