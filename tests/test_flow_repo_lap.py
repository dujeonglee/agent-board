"""저장소를 함께 쓰는 건의 배차 바퀴(v1.75.0) — 복사 없이 방을 만들고, 앞으로 다시 들어오면 새 방, 닫히면 모두 지운다.

보드는 진짜다(`test_flow_files_lap.LiveBoard`). 방만 가짜라 모델을 부르지 않고, 방이 만들 브랜치는 시험이 만든다."""

from __future__ import annotations

import copy
import html
import re
import shutil

import pytest
from fastapi.testclient import TestClient
from test_app import BOARD_URL
from test_flow_files import FLOW
from test_flow_files_lap import _close, _lab, _modify, lab, screen  # noqa: F401
from test_flow_repo import (  # noqa: F401
    Room,
    _branch,
    part,
    project,
    section,
    share,
    vote,
)
from test_repo import commit, git

from agent_board.flow import serve


@pytest.fixture
def n(lab, project) -> int:  # noqa: F811
    """새 건 하나 — 방들이 만들 브랜치가 모두 있다."""
    n = share(lab, project)
    for step in ("read-A", "read-B", "design-A", "design-B", "build-A", "build-A-2"):
        _branch(project, f"{n}-{step}")
    return n


def ids(lab, step: str = "") -> list[str]:  # noqa: F811
    posts = lab.board.of_the_flow()
    return [p.post_id for p in posts if step in ("", p.flow["step"])]


def test_rooms_start_with_nothing_but_their_text(lab, n, project) -> None:  # noqa: F811
    lab.woken("read/A", "read/B")
    for post in lab.board.of_the_flow():
        ws = lab.board.ws(post.post_id)
        assert {p.name for p in ws.iterdir()} == {".agent-cli", "STEP.md", "tmp"}
        who = f"read/{post.flow['entrant']}"
        assert section(lab, who, n) in (ws / "STEP.md").read_text()
        assert post.flow["since"] == 0


def test_back_is_the_same_room_and_forward_is_a_new_one(lab, n) -> None:  # noqa: F811
    lab.read(n)
    lab.design(n)
    designs = ids(lab, "design")
    lab.build(n, "design")
    (old,) = ids(lab, "build")
    lab.woken("design/A", "design/B")
    assert ids(lab, "design") == designs
    vote(lab, n, "AA")
    lab.woken("build/A")
    (new,) = ids(lab, "build")
    assert new != old and not lab.board.ws(old).exists()
    text = (lab.board.ws(new) / "STEP.md").read_text()
    assert "-b flow/t-1-build-A-2 flow/t-1-design-A\n" in text


@pytest.mark.parametrize("how", ["accept", "drop"])
def test_a_closed_task_leaves_no_room_and_no_post(lab, n, project, how) -> None:  # noqa: F811
    later = commit(project, "later")
    for name in git(project, "branch", "--list", "flow/*").split():
        git(project, "branch", "-f", name, later)  # 방마다 커밋이 있다
    lab.read(n)
    lab.design(n)
    lab.build(n, "you")
    lab.human(n, how, **({"note": "no"} if how == "drop" else {}))
    assert lab.lap() == "Nothing to do — add a task"
    assert ids(lab) == [] and lab.board.plain() == {}
    assert "flow/t-1-build-A" in git(project, "branch")


def test_a_modified_flow_does_not_move_where_a_room_started(lab, n) -> None:  # noqa: F811
    """건이 되돌아온 방의 `STEP.md` 를 Modify 가 다시 써도 갈라진 곳은 그대로다."""
    lab.read(n)
    lab.design(n)
    lab.build(n, "design")
    lab.woken("design/A", "design/B")
    room = lab.board.ws(ids(lab, "design")[0]) / "STEP.md"
    was = room.read_text()
    (lab.dir / "state" / "started").unlink()
    flow = {**serve.board(lab.board.url, "GET", "/api/flows/t")["flow"], "rules": "X."}
    c = TestClient(lab.board.app, base_url=BOARD_URL)
    r = c.post("/f/t/modify", json=flow, headers={"Origin": BOARD_URL})
    assert r.status_code == 200, r.text
    assert room.read_text() == f"{was}\n## Rules for every step\n\nX.\n"


def step_md(lab, who: str) -> str:  # noqa: F811
    return (lab.board.ws(lab.room(who)) / "STEP.md").read_text()


def test_rounds_of_a_vote_wake_the_same_rooms(lab, n) -> None:  # noqa: F811
    lab.read(n)
    lab.design(n, "AB")
    before = ids(lab)
    lab.woken("design/A", "design/B")
    assert ids(lab) == before


def test_a_task_that_moves_during_the_lap_is_taken_by_the_next(
    lab,  # noqa: F811
    n,
    monkeypatch,
) -> None:
    """바퀴가 `view` 를 읽은 뒤에 건이 다음 단계로 갔다 — 옛 지금의 브랜치로 방을 만들지 않는다."""
    lab.read(n)
    lab.woken("design/A", "design/B")
    real = serve.command

    def vote_first(name, *args, **kw):
        if args == ("todo",):
            monkeypatch.setattr(serve, "command", real)
            vote(lab, n, "BB")
        return real(name, *args, **kw)

    monkeypatch.setattr(serve, "command", vote_first)
    lab.lap()
    assert lab.state(n) == "build" and ids(lab, "build") == []
    lab.woken("build/A")
    assert "-b flow/t-1-build-A flow/t-1-design-B\n" in step_md(lab, "build/A")


def test_the_branch_now_stays_when_its_model_is_removed(lab, n) -> None:  # noqa: F811
    lab.read(n)
    lab.design(n)  # B 의 결과가 간다
    flow = copy.deepcopy(FLOW)
    design = flow["steps"][1]
    design["models"] = design["models"][:1]
    del design["ends"], design["rounds"]
    _modify(lab, flow)
    lab.inst.switch(True)
    lab.woken("build/A")
    assert "-b flow/t-1-build-A flow/t-1-design-B\n" in step_md(lab, "build/A")


def test_a_step_entered_again_after_a_merge(
    tmp_path,
    monkeypatch,
    lab,  # noqa: F811
    project,  # noqa: F811
) -> None:
    """build 가 보낸 뒤 머지를 거쳐 다시 build 로 — 새 방은 옛 방의 브랜치에서 갈라진다."""
    flow = copy.deepcopy(FLOW)
    del flow["steps"][1]
    flow["steps"][1]["to"] = ["read", "you"]
    flow["steps"][2]["to"] = ["read"]
    here = tmp_path / "other"
    here.mkdir()
    two = _lab(here, monkeypatch, flow)
    try:
        n = share(two, project)
        for step in ("read-A", "read-B", "build-A", "build-A-2"):
            _branch(project, f"{n}-{step}")
        two.read(n)
        two.build(n)
        (old,) = ids(two, "build")
        two.human(n, "send", "read", note="again")
        two.read(n)
        two.woken("build/A")
        assert ids(two, "build")[0] == old and len(ids(two, "build")) == 2
        assert "-b flow/t-1-build-A-2 flow/t-1-build-A\n" in step_md(two, "build/A")
        part(two, "build/A", n, "you")
        two.lap()
        assert len(ids(two, "build")) == 1
    finally:
        two.board.close()


# ── 새 일의 폼 ──


def test_the_form_starts_a_task_that_shares_the_repository(
    lab,  # noqa: F811
    project,  # noqa: F811
    screen,  # noqa: F811
) -> None:
    form = {
        "task": "# Fix it",
        "from": "folder",
        "how": "share",
        "path": f" {project} ",
    }
    assert screen("/task", form)[0] == 303
    assert lab.view_case(1)["repo"]["path"] == str(project.resolve())
    assert lab.board.plain() == {}  # 복사한 글이 없다
    git(project, "branch", "flow/t-2-read-A")
    for path, said in (
        (f"{project}x", f"There is no folder at {project}x."),
        (lab.board.config.data_dir, "That folder overlaps the board&#x27;s own data"),
        (project / "sub", "That folder is not a git repository."),
        (project, "already has the branch flow/t-2-read-A, so this task cannot make"),
    ):
        (project / "sub").mkdir(exist_ok=True)
        code, page = screen("/task", {**form, "path": str(path)})
        assert code == 409 and said in page, page
    assert screen("/task", {**form, "task": " "})[0] == 409
    assert lab.view()["open"] == 1
    source = lab.board.post({"a": "1"})  # 글을 골랐으면 `how` 는 뜻이 없다
    assert screen("/task", {**form, "from": source})[0] == 303
    assert "files" in lab.view_case(2)


def test_a_task_is_not_added_without_the_board(lab, project) -> None:  # noqa: F811
    lab.inst.board = "http://127.0.0.1:9"
    said = lab.inst.share_task("# Fix", str(project))
    assert said == "The board is not reachable to look at that folder."


# ── 건 화면 ──


def shown(screen, n: int) -> tuple[list[str], list[str]]:  # noqa: F811
    """건 화면의 저장소 줄들과, 명령 묶음들."""
    code, page = screen(f"/case/{n}")
    assert code == 200
    head = html.unescape(page.partition("<h2>Task</h2>")[0].partition("</h1>")[2])
    lines = re.findall(r"<div>(.*?)</div>", head, re.DOTALL)
    return lines, re.findall(r"<pre>(.*?)</pre>", head, re.DOTALL)


CLEAR = "# clear the rest — after the board has removed this task's rooms (the flow must be running)"


def test_the_task_screen_says_where_the_commits_are(lab, n, project, screen) -> None:  # noqa: F811
    start = git(project, "rev-parse", "HEAD")[:7]
    first = f"Repository: {project} · started from main ({start}) · nothing is copied"
    reads = [f"read/{e} — branch flow/t-1-read-{e}" for e in "AB"]
    assert shown(screen, n) == ([first, *reads], [])
    lab.read(n)
    lab.design(n)
    lines, commands = shown(screen, n)
    assert lines == [
        first,
        *reads,
        "design/A — branch flow/t-1-design-A",
        "design/B — branch flow/t-1-design-B · branch now",
        "build — branch flow/t-1-build-A",
    ]
    assert commands == []
    assert "changed files" not in screen(f"/case/{n}")[1]
    plain = lab.new()
    assert shown(screen, plain) == ([], [])


@pytest.mark.parametrize("how", ["accept", "drop"])
def test_what_to_do_with_the_branches_of_a_closed_task(
    lab,  # noqa: F811
    n,
    project,  # noqa: F811
    screen,  # noqa: F811
    how,
) -> None:
    git(project, "branch", "-D", "flow/t-1-build-A-2")  # 이 길에서는 만들지 않는다
    later = commit(project, "later")
    for name in git(project, "branch", "--list", "flow/*").split():
        git(project, "branch", "-f", name, later)  # 방마다 커밋이 있다
    lab.read(n)
    lab.design(n)
    lab.build(n, "you")
    lab.human(n, how, **({"note": "no"} if how == "drop" else {}))
    lab.lap()
    lines, commands = shown(screen, n)
    assert not any("branch now" in x for x in lines)
    result = f"Result: branch flow/t-1-build-A in {project}"
    names = [f"flow/t-1-{s}-{e}" for s in ("read", "design") for e in "AB"]
    at = f"git -C '{project}'"
    merge = []
    if how == "accept":
        assert lines[-1] == result
        merge = [
            f"# take the result into the branch you are on\n{at} merge flow/t-1-build-A"
        ]
    else:
        assert result not in lines
        names.append("flow/t-1-build-A")
    clear = f"{CLEAR}\n{at} worktree prune\n{at} branch -D {' '.join(names)}"
    assert commands == [*merge, clear]


def test_the_clearing_commands_clear(lab, project, tmp_path) -> None:  # noqa: F811
    """진짜 worktree 가 있던 저장소에서 화면의 명령을 차례로 — 결과의 브랜치만 남는다."""
    n = share(lab, project)
    rooms = [Room(lab, tmp_path / f"r{e}", f"read/{e}", n) for e in "AB"]
    lab.human(n, "drop", note="no")
    view = lab.view_case(n)
    said = serve.repo_commands(str(project), view["repo"]["branches"], None)
    commands = html.unescape(re.findall(r"<pre>(.*?)</pre>", said, re.DOTALL)[0])
    for room in rooms:
        shutil.rmtree(room.folder)
    for command in commands.splitlines()[1:]:
        rooms[0].folder = tmp_path
        rooms[0].run(command)
    assert git(project, "branch").split() == ["*", "main"]


def test_a_result_that_no_step_passed_on() -> None:
    """머지 단계뿐인 흐름 — 넘긴 브랜치가 없으면 결과도 합치는 명령도 없다."""
    shared = {"path": "/r", "branch": "", "start": "a" * 40, "at": None, "now": None}
    shared["branches"] = [{"who": "read/A", "branch": "flow/t-1-read-A"}]
    case = {"repo": shared, "closed": True, "events": [{"name": "you accept"}]}
    said = html.unescape(serve.repo_lines(case))
    assert "Result" not in said and "merge" not in said
    first = "Repository: /r · started from commit aaaaaaa · nothing is copied · it is not there now"
    assert first in said and "branch -D flow/t-1-read-A" in said
