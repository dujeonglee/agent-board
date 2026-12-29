"""글의 작업 폴더에서 시작하는 건(v1.67.0) — 건은 "지금의 폴더" 하나를 갖고, 방은 그 복사본에서 시작한다.

앞쪽은 계산(`rounds.since`·`files_at`)과 엔진, 뒤쪽은 배차 바퀴다. 바퀴는 진짜 보드(복제·지우기·보통 글로 바꾸기)와 임시 폴더로
돌리고, 방만 가짜다 — 모델은 부르지 않는다."""

from __future__ import annotations

import copy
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


# ── 지금의 폴더 ──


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


def test_the_old_room_can_be_the_folder_the_new_one_is_copied_from() -> None:
    """build 가 보낸 뒤 머지를 거쳐 다시 build 로 — 지울 옛 방이 곧 지금의 폴더다. 둘은 `since` 로 갈린다."""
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


def _belongs(room, log: Log) -> bool:
    """바퀴의 규칙 — 그 단계의 지금 방이거나, 지금의 폴더다(`serve.Instance._belongs`)."""
    step, _who, made = room
    return made == log.since(step) or room == log.files()


@pytest.mark.parametrize("seed", range(40))
def test_on_any_path_the_folder_now_is_a_room_that_exists(seed: int) -> None:
    """무작위로 보내고 되돌리고 고른다 — 바퀴가 지우고 만드는 대로 방의 집합을 따라가면, 지금의 폴더인 방은 언제나 있다."""
    pick = random.Random(seed)
    log, rooms = Log(), set()
    for _ in range(30):
        step = log.at
        names = {"read": "AB", "design": "AB", "build": "A"}.get(step, "")
        rooms = {r for r in rooms if _belongs(r, log)}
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


def to_you(bench: Rooms, n: int) -> None:
    for e in "AB":
        part(bench, f"read/{e}", n)
    vote(bench, n, "BB")
    part(bench, "build/A", n, "you")


def test_new_with_a_post_and_the_folder_as_the_task_moves(bench: Rooms) -> None:
    n, plain = start(bench), bench.new()
    entered = {"read": 0, "design": 0, "build": 0, "you": 0}
    (case, other) = bench.view()["steps"][0]["cases"]
    files = {"source": "p0", "result": None, "at": None}
    assert case["files"] == {**files, "since": entered}
    assert "files" not in other and "files" not in bench.view_case(plain)
    to_you(bench, n)
    ids = [e["id"] for e in bench.events(n) if e["from_state"] != e["to_state"]]
    (case,) = bench.view()["steps"][3]["cases"]
    at = {"step": "build", "entrant": "A", "since": ids[1]}
    entered = {"read": 0, "design": ids[0], "build": ids[1], "you": ids[2]}
    assert case["files"] == {**files, "at": at, "since": entered}
    assert bench.view_case(n)["files"] == {**files, "at": at}
    said = bench.refused("new", "a", "b", "c", step="human")
    assert (
        said
        == "flow: usage: flow new [<post> | copy <post> <folder> | repo <folder>] FILE\n"
    )


def test_accept_leaves_a_result_to_be_kept_until_it_is_reported(bench: Rooms) -> None:
    n, dropped, untouched = start(bench), start(bench), bench.new()
    for case in (n, dropped, untouched):
        to_you(bench, case)
    bench.human(dropped, "drop", note="no")
    bench.human(untouched, "accept")
    assert "accepted" not in bench.view()
    assert bench.human(n, "accept") == f"case #{n}: you accept — now closed\n"
    (case,) = bench.view()["accepted"]
    assert (case["n"], case["title"], case["files"]["at"]["step"]) == (
        n,
        "Fix it",
        "build",
    )
    assert "only the flow's instance" in bench.as_("build/A", n, "result", "p9", code=2)
    bench.human(n, "result", "p9")
    assert "accepted" not in bench.view()
    assert bench.view_case(n)["files"]["result"] == "p9"
    assert "no result" in bench.human(n, "result", "p8", ok=False)
    assert "no result" in bench.human(dropped, "result", "p8", ok=False)


def test_accept_with_no_step_that_passed_files_has_no_result(tmp_path: Path) -> None:
    flow = copy.deepcopy(FLOW)
    flow["steps"] = [flow["steps"][0], {"name": "you", "by": "human", "to": []}]
    bench = Rooms(tmp_path, flow)
    n = start(bench)
    for e in "AB":
        part(bench, f"read/{e}", n)
    bench.human(n, "accept")
    assert "accepted" not in bench.view()
    assert bench.view_case(n)["files"] == {"source": "p0", "result": None, "at": None}


# ── STEP.md ──

COPY = (
    "- This room's folder holds a copy of the task's files, and it is yours alone. "
    "Work on the files here.\n"
)
PASS = {
    "read/A": "- Changes you make here stay here: other than the shared folder, only what "
    "you send with `flow send` passes on.\n",
    "design/B": "- The step after this one starts from a copy of the folder of the result "
    "that is chosen.\n",
    "build/A": "- When you send the task forward, the step that gets it starts from a copy of "
    "this folder as you leave it; a step you send it back to keeps its own folder.\n",
}
DIFF = (
    "- `flow diff` lists what this folder changes from the files the task started with."
)
DIFFS = {
    "read/A": f"{DIFF}\n",
    "design/B": f"{DIFF} `flow diff <model>` lists another model's changes, once every "
    "model has sent.\n",
    "build/A": f"{DIFF}\n",
}
PLAIN = (
    "- This room's folder is yours alone, and it is removed when the task closes.\n",
    "- Other than that, only what you send with `flow send` passes between steps.\n",
)


@pytest.mark.parametrize("who", list(PASS))
def test_only_the_lines_about_files_differ(bench: Rooms, who: str) -> None:
    n, plain = start(bench), bench.new()
    said = bench.as_(who, plain, "step-text")
    assert said.count(PLAIN[0]) == said.count(PLAIN[1]) == 1
    assert "flow diff" not in said
    expected = said.replace(PLAIN[0], COPY + DIFFS[who]).replace(PLAIN[1], PASS[who])
    assert bench.as_(who, n, "step-text") == expected
