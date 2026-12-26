"""저장소를 함께 쓰는 건(v1.73.0) — 방마다 브랜치 하나와 worktree 하나. 이름과 시작점은 장부에서 계산하고, git 은 방이 실행한다.

흐름은 `test_flow_files.FLOW` — read(머지) → design(투표) → build(하나) → you(사람). 저장소는 진짜 git 이 만들고, 방이 할
`worktree add` 는 시험이 `STEP.md` 에 적힌 글자 그대로 실행한다."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from test_flow_files import FLOW, ORDER, Log, bench, part, vote  # noqa: F401
from test_flow_merge import Rooms
from test_repo import commit, git, made

from agent_board.flow.rounds import births, branch, files_at, since, started_at


@pytest.fixture
def project(tmp_path_factory) -> Path:
    """커밋 하나가 있는 저장소 — 경로에 빈칸이 있다."""
    folder = made(tmp_path_factory.mktemp("out") / "my cart")
    commit(folder, "a.txt")
    return folder


def share(bench: Rooms, folder: Path, text: str = "# Fix it") -> int:  # noqa: F811
    file = bench.note(bench.tmp / "h", text)
    return int(bench.ok("new", "repo", str(folder), file, step="human"))


def refused(bench: Rooms, *args: str) -> str:  # noqa: F811
    file = bench.note(bench.tmp / "h", "# Fix it")
    said = bench.refused("new", "repo", *args, file, step="human")
    return said.removeprefix("flow: ").rstrip("\n")


# ── 이름과 시작점의 계산 ──


@pytest.mark.parametrize("seed", range(40))
def test_the_last_birth_is_the_room_there_is_now(seed: int) -> None:
    """`births` 와 `since` 는 어느 길에서나 같은 방을 말한다."""
    pick, log = random.Random(seed), Log()
    for _ in range(30):
        step = log.at
        if step == "read":
            log.merge()
        elif step == "design":
            if log.vote(pick.choice(["AA", "BB", "AB"])) is None:
                log.add("human", "send", "build", "Picked: A.\n\nx")
        else:
            to = pick.choice(FLOW["steps"][ORDER.index(step)]["to"])
            log.add("build" if step == "build" else "human", "send", to)
        for s in ORDER:
            born = births(ORDER, s, log.events)
            assert (born or [0])[-1] == since(ORDER, s, log.events)
            assert born == sorted(set(born))


def test_a_step_first_reached_backwards_has_one_room() -> None:
    """a 가 b 를 건너뛰어 c 로 보냈고 c 가 b 로 되돌렸다 — b 의 첫 방이고, 그 뒤 앞으로 들어오면 둘째다."""
    order = ["a", "b", "c", "you"]
    moves = [("a", "c"), ("c", "b"), ("b", "c"), ("c", "a"), ("a", "b")]
    events = [
        {"id": i, "by": f, "name": f"{f} send", "from_state": f, "to_state": t}
        for i, (f, t) in enumerate(moves, 1)
    ]
    assert births(order, "b", events[:2]) == [2] and since(order, "b", events[:2]) == 0
    assert started_at(order, "b", events[:2]) == ("c", "A", 1)
    assert births(order, "b", events) == [2, 5]
    assert started_at(order, "a", events[:4]) is None  # 첫 단계는 되돌아와도 첫 방


def test_a_returned_room_started_where_it_started() -> None:
    log = Log()
    log.merge()
    built = log.vote("BB")
    log.add("build", "send", "design")
    assert files_at(ORDER, log.events) == ("build", "A", built)
    assert started_at(ORDER, "design", log.events) is None  # 시작한 커밋
    assert started_at(ORDER, "build", log.events)[:2] == ("design", "B")


def test_the_name_of_a_branch() -> None:
    assert branch("sw-improve", 3, "change", "B") == "flow/sw-improve-3-change-B"
    assert branch("t", 3, "verify", "A", 2) == "flow/t-3-verify-A-2"


# ── 새 건 ──


def test_a_new_task_writes_the_repository_and_the_commit(bench, project) -> None:  # noqa: F811
    start = git(project, "rev-parse", "HEAD")
    n, plain = share(bench, project), bench.new()
    here = {"path": str(project), "branch": "main", "start": start}
    here |= {"at": None, "now": None}
    seen = bench.view_case(n)
    assert {k: v for k, v in seen["repo"].items() if k != "branches"} == here
    assert "files" not in seen and "repo" not in bench.view_case(plain)
    commit(project, "later.txt")  # 넣을 때의 커밋이다
    (case, other) = bench.view()["steps"][0]["cases"]
    assert case["repo"] == {**here, "since": dict.fromkeys(ORDER, 0)}
    assert "repo" not in other and "files" not in case


def test_a_task_from_a_commit_that_is_on_no_branch(bench, project) -> None:  # noqa: F811
    git(project, "checkout", "-q", "--detach")
    assert bench.view_case(share(bench, project))["repo"]["branch"] == ""


def test_a_new_task_that_cannot_share(bench, project, tmp_path) -> None:  # noqa: F811
    empty = made(tmp_path / "empty")
    for folder in (empty, tmp_path):
        said = (
            f"could not find the current commit of {folder}; it may have no commits yet"
        )
        assert refused(bench, str(folder)) == said
    assert refused(bench) == "usage: flow new [<post> | repo <folder>] FILE"
    taken = (
        "{} already has the branch {}, so this task cannot make its own. "
        "Rename or delete that branch first."
    )
    for name in ("flow/t-1-build-A", "flow/t-1-design-B"):
        git(project, "branch", name)
        assert refused(bench, str(project)) == taken.format(project, name)
        git(project, "pack-refs", "--all")
        assert refused(bench, str(project)) == taken.format(project, name)
        git(project, "branch", "-D", name)
    git(project, "branch", "flow")  # `flow/…` 를 만들 수 없다
    assert refused(bench, str(project)) == taken.format(project, "flow")
    git(project, "branch", "-D", "flow")
    for name in ("flow/t-2-build-A", "flow/t-1-1-build-A", "flow/t-1-you-A"):
        git(project, "branch", name)  # 다른 건, 다른 흐름(`t-1`)의 건 1, 사람 단계
    assert share(bench, project) == 1  # 거절된 것은 번호를 쓰지 않았다


# ── 건이 지나가는 동안의 브랜치 ──


def names(bench, n: int) -> list[str]:  # noqa: F811
    return [b["branch"].removeprefix("flow/t-") for b in _repo(bench, n)["branches"]]


def _repo(bench, n: int) -> dict:  # noqa: F811
    return bench.view_case(n)["repo"]


def test_the_branches_of_a_task_as_it_moves(bench, project) -> None:  # noqa: F811
    n = share(bench, project)
    assert names(bench, n) == ["1-read-A", "1-read-B"]
    for e in "AB":
        _branch(project, f"1-read-{e}")
        part(bench, f"read/{e}", n)
    assert _repo(bench, n)["now"] is None  # 머지는 글만 넘긴다
    for e in "AB":
        _branch(project, f"1-design-{e}")
    vote(bench, n, "BB")
    assert _repo(bench, n)["now"] == "flow/t-1-design-B"
    _branch(project, "1-build-A")
    part(bench, "build/A", n, "design")
    assert _repo(bench, n)["now"] == "flow/t-1-build-A"
    vote(bench, n, "AA")
    assert _repo(bench, n)["now"] == "flow/t-1-design-A"  # 되돌아온 방은 있던 브랜치
    _branch(project, "1-build-A-2")
    part(bench, "build/A", n, "you")
    assert _repo(bench, n)["now"] == "flow/t-1-build-A-2"
    once = ["1-read-A", "1-read-B", "1-design-A", "1-design-B"]
    assert names(bench, n) == [*once, "1-build-A", "1-build-A-2"]
    by_who = {b["who"] for b in _repo(bench, n)["branches"]}
    assert by_who == {"read/A", "read/B", "design/A", "design/B", "build"}
    bench.human(n, "accept")
    assert "accepted" not in bench.view()  # 보통 글이 되는 방은 없다
    assert _repo(bench, n)["now"] == "flow/t-1-build-A-2"


def test_a_pick_passes_the_picked_branch(bench, project) -> None:  # noqa: F811
    n = share(bench, project)
    for e in "AB":
        for step in ("read", "design"):
            _branch(project, f"1-{step}-{e}")
    for e in "AB":
        part(bench, f"read/{e}", n)
    vote(bench, n, "AB")
    vote(bench, n, "AB")
    bench.human(n, "pick", "A")
    assert _repo(bench, n)["now"] == "flow/t-1-design-A"


def _branch(project: Path, name: str) -> None:
    """방이 만드는 브랜치 — worktree 없이."""
    git(project, "branch", f"flow/t-{name}")


def test_there_is_no_post_to_compare_with(bench, project) -> None:  # noqa: F811
    n = share(bench, project)
    said = bench.as_("read/A", n, "diff", code=2)
    assert said == (
        f"flow: case #{n} did not start from a post, so there is nothing to compare with\n"
    )
