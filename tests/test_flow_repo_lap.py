"""저장소를 함께 쓰는 건의 배차 바퀴(v1.75.0) — 복사 없이 방을 만들고, 앞으로 다시 들어오면 새 방, 닫히면 모두 지운다.

보드는 진짜다(`test_flow_files_lap.LiveBoard`). 방만 가짜라 모델을 부르지 않고, 방이 만들 브랜치는 시험이 만든다."""

from __future__ import annotations

import copy
import html
import json
import re
import shlex
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_app import BOARD_URL
from test_flow_files import FLOW
from test_flow_files_lap import _close, _lab, _modify, lab, screen  # noqa: F401
from test_flow_repo import (  # noqa: F401
    _branch,
    part,
    project,
    section,
    share,
    vote,
)
from test_repo import commit, git, made

from agent_board import osdep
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
        assert old not in ids(two, "build") and len(ids(two, "build")) == 1
        assert "-b flow/t-1-build-A-2 flow/t-1-build-A\n" in step_md(two, "build/A")
        part(two, "build/A", n, "you")
        two.lap()
        assert len(ids(two, "build")) == 1
    finally:
        two.board.close()


# ── 새 일의 폼 ──


@pytest.fixture
def form(project) -> dict:  # noqa: F811
    return {"task": "# Fix it", "path": f" {project} "}


def refused(screen, form: dict) -> str:  # noqa: F811
    """거절은 폼이 그 자리에 보인다 — 보드의 거절과 같은 모양."""
    code, said = screen("/task", form)
    assert code == 409
    return json.loads(said)["detail"]


def test_the_form_starts_a_task_from_the_flows_copy(
    lab,  # noqa: F811
    project,  # noqa: F811
    screen,  # noqa: F811
    form,
) -> None:
    start = git(project, "rev-parse", "HEAD")
    before = git(project, "for-each-ref")
    assert screen("/task", form)[0] == 303
    shared = lab.view_case(1)["repo"]
    copy = Path(shared["path"])
    assert copy.parent.parent == lab.dir and git(copy, "rev-parse", "main") == start
    assert shared["folder"] == str(project.resolve())
    assert (shared["branch"], shared["start"]) == ("main", start)
    assert lab.board.plain() == {}  # 복사한 글이 없다
    lab.woken("read/A", "read/B")
    assert str(copy) in step_md(lab, "read/A")
    assert git(project, "for-each-ref") == before


def test_the_form_starts_a_task_from_another_branch(
    lab,  # noqa: F811
    project,  # noqa: F811
    screen,  # noqa: F811
    form,
) -> None:
    git(project, "branch", "dev")
    later = commit(project, "later")
    assert screen("/task", {**form, "branch": "dev"})[0] == 303
    assert screen("/task", {**form, "branch": "main"})[0] == 303
    one, two = (lab.view_case(n)["repo"] for n in (1, 2))
    assert (one["branch"], two["branch"], two["start"]) == ("dev", "main", later)
    assert one["path"] == two["path"] and one["start"] != later


def test_a_folder_that_is_not_a_repository(lab, project, screen, form) -> None:  # noqa: F811
    plain = project.with_name("plain")
    plain.mkdir()
    (plain / "a.txt").write_text("one")
    assert screen("/task", {**form, "path": str(plain)})[0] == 303
    shared = lab.view_case(1)["repo"]
    assert shared["folder"] == str(plain.resolve())
    assert git(Path(shared["path"]), "show", f"{shared['start']}:a.txt") == "one"
    assert [p.name for p in plain.iterdir()] == ["a.txt"]


def test_a_task_that_is_refused_is_not_added(lab, project, screen, form) -> None:  # noqa: F811
    taken = "The branch flow/t-3-build-A is a name this flow's rooms need. Choose another branch."
    git(project, "branch", "flow/t-3-build-A")
    for more, said in (
        ({"path": f"{project}x"}, f"There is no folder at {project}x."),
        ({"path": str(lab.board.config.data_dir)}, "overlaps the board's own data"),
        ({"path": str(made(project.with_name("new")))}, "current commit. It may have"),
        ({"branch": "flow/t-3-build-A"}, taken),
        ({"branch": "gone"}, f"The branch gone is not in {project.resolve()} now."),
        ({"task": " "}, "Write the task first."),
    ):
        assert said in refused(screen, {**form, **more})
    assert lab.view()["open"] == 0 and not (lab.dir / "repos").exists()


def test_a_copy_that_fails_adds_no_task(lab, project, screen, form) -> None:  # noqa: F811
    osdep.remove_tree(project / ".git" / "objects")
    said = refused(screen, form)
    assert said.startswith(f"Could not copy {project.resolve()}: ")
    assert lab.view()["open"] == 0


def test_closing_the_instance_ends_the_copy(lab, project) -> None:  # noqa: F811
    lab.inst.closing.set()
    said = lab.inst.new_task("# Fix", str(project), "")
    assert said.startswith("Could not copy") and lab.view()["open"] == 0
    assert list((lab.dir / "repos").iterdir()) == []


def test_a_task_is_not_added_without_the_board(lab, project) -> None:  # noqa: F811
    lab.inst.board = "http://127.0.0.1:9"
    said = lab.inst.new_task("# Fix", str(project), "")
    assert said == "The board is not reachable to look at that folder."


# ── 건 화면 ──


def shown(screen, n: int) -> tuple[list[str], list[str]]:  # noqa: F811
    """건 화면의 저장소 줄들과, 명령 묶음들."""
    code, page = screen(f"/case/{n}")
    assert code == 200
    head = html.unescape(page.partition("<h2>Task</h2>")[0].partition("</h1>")[2])
    lines = re.findall(r"<div>(.*?)</div>", head, re.DOTALL)
    return lines, re.findall(r"<pre>(.*?)</pre>", head, re.DOTALL)


def test_the_task_screen_says_where_the_commits_are(lab, n, project, screen) -> None:  # noqa: F811
    start = git(project, "rev-parse", "HEAD")[:7]
    first = (
        f"Repository: {project} · the flow's copy of {project} · "
        f"started from main ({start})"
    )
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
    at = f"git -C '{project}'"
    if how == "drop":
        assert result not in lines and commands == []
        return
    assert lines[-1] == result
    want = (
        f"# take the result into main in {project}",
        f"{at} switch main",
        f"{at} fetch '{project}' flow/t-1-build-A",
        f"{at} merge FETCH_HEAD",
    )
    assert commands == ["\n".join(want)]


@pytest.mark.parametrize("branch", ["dev", "it's$x", ""])
def test_the_commands_bring_the_result(
    lab,  # noqa: F811
    project,  # noqa: F811
    screen,  # noqa: F811
    form,
    tmp_path,
    branch,
) -> None:
    """화면의 명령을 그대로 돌린다 — 일이 시작한 브랜치에 합쳐지고, 커밋에서 시작했으면 지금 있는 브랜치에."""
    if branch:
        git(project, "branch", branch)
    else:
        git(project, "checkout", "-q", "--detach")
    assert screen("/task", {**form, "branch": branch})[0] == 303
    copy = Path(lab.view_case(1)["repo"]["path"])
    for room in ("read-A", "read-B", "design-A", "design-B"):
        git(copy, "branch", f"flow/t-1-{room}")
    git(copy, "checkout", "-q", "-b", "flow/t-1-build-A", "HEAD")
    commit(copy, "made.txt", "made")
    lab.read(1)
    lab.design(1)
    lab.build(1, "you")
    lab.human(1, "accept")
    _lines, commands = shown(screen, 1)
    head = f"# take the result into {branch or 'the branch you are on'} in {project.resolve()}"
    assert commands[0].splitlines()[0] == head
    for command in commands[0].splitlines()[1:]:
        _program, *args = shlex.split(command)
        git(tmp_path, *args)
    assert (project / "made.txt").read_text() == "made"
    assert git(project, "branch", "--show-current") == branch


def test_a_result_that_no_step_passed_on() -> None:
    """머지 단계뿐인 흐름 — 넘긴 브랜치가 없으면 결과도 합치는 명령도 없다."""
    shared = {"folder": "/f", "path": "/r", "branch": "", "base": ""}
    shared |= {"start": "a" * 40, "at": None, "now": None}
    shared["branches"] = [{"who": "read/A", "branch": "flow/t-1-read-A"}]
    case = {"repo": shared, "closed": True, "events": [{"name": "you accept"}]}
    said = html.unescape(serve.repo_lines(case))
    assert "Result" not in said and "merge" not in said
    first = "Repository: /r · the flow's copy of /f · started from commit aaaaaaa · it is not there now"
    assert first in said and "<pre>" not in said
