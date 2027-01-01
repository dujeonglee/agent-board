"""저장소를 함께 쓰는 건(v1.75.0) — 방마다 브랜치 하나와 worktree 하나. 이름과 시작점은 장부에서 계산하고, git 은 방이 실행한다.

흐름은 `test_flow_files.FLOW` — read(머지) → design(투표) → build(하나) → you(사람). 저장소는 진짜 git 이 만들고, 방이 할
`worktree add` 는 시험이 `STEP.md` 에 적힌 글자 그대로 실행한다."""

from __future__ import annotations

import copy
import random
import shlex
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
    want = {**here, "base": "main"}
    assert {k: v for k, v in seen["repo"].items() if k != "branches"} == want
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
    assert (
        refused(bench)
        == "usage: flow new [<post> | copy <post> <folder> | repo <folder>] FILE"
    )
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


# ── STEP.md ──

SECTION = """## The repository

This task works in the git repository at `{path}`.
Your branch is `{branch}`. Make your worktree once, from your room's folder:

    git -C '{repo}' worktree add "$PWD/work" -b {branch} {start}

Work only inside `work/` — read there too — and commit there. Do not switch branches, and do not touch another worktree \
or the repository's own folder. When you send, name your branch and your last commit.
"""
OTHERS = """
To judge another model's result, read its diff — do not check out its branch:

"""
ENDS = {
    "read/A": "- Your branch does not pass on: other than the shared folder, only what you send with `flow send` does.",
    "design/B": "- The step after this one starts from the branch of the result that is chosen.",
    "build/A": "- When you send the task forward, the step that gets it starts from your branch; a step you send it "
    "back to keeps its own.",
}
PASSES = "- Other than that, only what you send with `flow send` passes between steps."


def section(bench, who: str, n: int) -> str:  # noqa: F811
    text = bench.as_(who, n, "step-text")
    return text[text.index("## The repository") :].partition("\n## ")[0].rstrip() + "\n"


def expected(project: Path, name: str, start: str) -> str:
    return SECTION.format(
        path=project, repo=project.as_posix(), branch=f"flow/t-{name}", start=start
    )


def arrive(bench, project: Path, step: str) -> int:  # noqa: F811
    """새 건을 ``step`` 까지 데려간다 — design 의 결과는 B 의 것."""
    n = share(bench, project)
    for e in "AB":
        _branch(project, f"{n}-read-{e}")
        _branch(project, f"{n}-design-{e}")
    if step != "read":
        for e in "AB":
            part(bench, f"read/{e}", n)
    if step == "build":
        vote(bench, n, "BB")
        _branch(project, f"{n}-build-A")
    return n


def test_what_a_room_reads(bench, project) -> None:  # noqa: F811
    start = git(project, "rev-parse", "HEAD")
    n = arrive(bench, project, "read")
    assert section(bench, "read/A", n) == expected(project, "1-read-A", start)
    assert section(bench, "read/B", n) == expected(project, "1-read-B", start)
    for e in "AB":
        part(bench, f"read/{e}", n)
    for me, other in ("AB", "BA"):
        diff = f"    git -C work diff {start} flow/t-1-design-{other}\n"
        said = expected(project, f"1-design-{me}", start) + OTHERS + diff
        assert section(bench, f"design/{me}", n) == said
    vote(bench, n, "BB")
    said = expected(project, "1-build-A", "flow/t-1-design-B")
    assert section(bench, "build/A", n) == said
    # 되돌아온 방의 글은 그대로다 — 지금의 브랜치(build 의 것)가 아니라 그 방이 갈라진 곳
    _branch(project, "1-build-A")
    part(bench, "build/A", n, "design")
    said = expected(project, "1-design-A", start) + OTHERS
    assert section(bench, "design/A", n).startswith(said)
    vote(bench, n, "AA")
    said = expected(project, "1-build-A-2", "flow/t-1-design-A")
    assert section(bench, "build/A", n) == said


@pytest.mark.parametrize("who", list(ENDS))
def test_the_rest_of_the_text_is_that_of_an_empty_room(bench, project, who) -> None:  # noqa: F811
    n, plain = arrive(bench, project, who.partition("/")[0]), bench.new()
    text = bench.as_(who, n, "step-text")
    mine = section(bench, who, n)
    assert text.count(mine) == 1
    rest = text.replace(mine + "\n", "").replace("\n\n" + mine, "\n")
    empty = bench.as_(who, plain, "step-text")
    assert empty.count(PASSES) == 1 and "## The repository" not in empty
    assert rest == empty.replace(PASSES, ENDS[who])
    after = text[text.index(mine) + len(mine) :]
    assert after.startswith("\n## Other models do this step too") or not after
    before = text[: text.index(mine)]
    assert before.endswith(ENDS[who] + "\n\n")


def test_three_models_read_each_others_diffs(project, tmp_path) -> None:
    flow = copy.deepcopy(FLOW)
    del flow["steps"][0]
    flow["steps"][0]["models"] *= 2
    flow["steps"][0]["models"].pop()
    flow["steps"][1]["to"], flow["steps"][2]["to"] = [], []
    three = Rooms(tmp_path, flow)
    n = share(three, project)
    start = git(project, "rev-parse", "HEAD")
    diffs = [f"    git -C work diff {start} flow/t-1-design-{e}\n" for e in "AC"]
    assert section(three, "design/B", n).endswith(OTHERS + "".join(diffs))


# ── 브랜치 없이 보내기 ──


def test_a_room_sends_only_with_its_branch(bench, project) -> None:  # noqa: F811
    n = share(bench, project)
    said = part_refused(bench, "read/A", n)
    assert said == (
        f"flow: your branch flow/t-1-read-A is not in {project} yet; "
        "make your worktree first, as STEP.md says\n"
    )
    _branch(project, "1-read-B")
    part_refused(bench, "read/A", n)
    assert bench.events(n) == []
    _branch(project, "1-read-A")
    git(project, "pack-refs", "--all")
    part(bench, "read/A", n)
    plain = bench.new()
    part(bench, "read/A", plain)  # 저장소를 쓰지 않는 건


def test_a_new_room_of_a_step_needs_its_own_branch(bench, project) -> None:  # noqa: F811
    n = arrive(bench, project, "build")
    part(bench, "build/A", n, "design")
    vote(bench, n, "BB")
    assert "flow/t-1-build-A-2 is not in" in part_refused(bench, "build/A", n, "you")


def part_refused(bench, who: str, n: int, *to: str) -> str:  # noqa: F811
    file = bench.note(bench.tmp / "r" / who, "x")
    return bench.as_(who, n, "send", *to, file, code=2)


# ── 적힌 명령을 그대로 ──


class Room:
    """방 하나 — `STEP.md` 에 적힌 명령을 글자 그대로 실행한다(셸이 하는 일은 낱말 나누기와 `$PWD` 뿐이다)."""

    def __init__(self, bench, folder: Path, who: str, n: int) -> None:  # noqa: F811
        self.folder = folder
        folder.mkdir()
        self.text = section(bench, who, n)
        (command,) = [x for x in self.lines() if "worktree add" in x]
        self.run(command)

    def lines(self) -> list[str]:
        return [x.strip() for x in self.text.splitlines() if x.startswith("    ")]

    def run(self, command: str) -> str:
        words = shlex.split(command.replace("$PWD", self.folder.as_posix()))
        assert words.pop(0) == "git"
        return git(self.folder, *words)

    def commit(self, name: str) -> None:
        commit(self.folder / "work", name)


def test_the_written_commands_work(bench, project, tmp_path) -> None:  # noqa: F811
    commit(project, "main.py", "v0")
    (project / "main.py").write_text("not committed")
    n = share(bench, project)
    rooms = {}

    def enter(*who: str) -> None:
        for w in who:
            folder = tmp_path / f"room{len(rooms)}"
            rooms[w] = Room(bench, folder, w, n)

    enter("read/A", "read/B")
    assert (rooms["read/A"].folder / "work" / "main.py").read_text() == "v0"
    for e in "AB":
        part(bench, f"read/{e}", n)
    enter("design/A", "design/B")
    for e in "AB":
        rooms[f"design/{e}"].commit(f"by-{e}")
    a = rooms["design/A"]
    diff = a.run(a.lines()[-1])  # B 의 결과를 checkout 없이 읽는다
    assert "by-B" in diff and "by-A" not in diff
    vote(bench, n, "BB")
    enter("build/A")
    work = rooms["build/A"].folder / "work"
    assert (work / "by-B").exists() and not (work / "by-A").exists()
    part(bench, "build/A", n, "design")
    rooms["design/B"].commit("fixed")  # 되돌아온 방은 있던 worktree 에서
    vote(bench, n, "BB")
    enter("build/A")
    assert (rooms["build/A"].folder / "work" / "fixed").exists()
    # 사람의 checkout 은 그대로다
    assert git(project, "status", "-sb").splitlines() == ["## main", " M main.py"]
