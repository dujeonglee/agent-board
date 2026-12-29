"""닫힌 건의 빈 브랜치 지우기(v1.79.1) — 진짜 저장소와 진짜 worktree 로 본다."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from test_flow_files import FLOW
from test_flow_files_lap import Lab, _close, _lab, screen  # noqa: F401
from test_flow_model_closes import FLOW as BY_MODEL
from test_flow_repo import Room, _branch, project, share  # noqa: F401
from test_flow_repo_lap import shown
from test_repo import commit, git

from agent_board import repo
from agent_board.flow.serve import repo_lines

IDLE = "Nothing to do — add a task"


@pytest.fixture
def lab(tmp_path: Path, monkeypatch, request) -> Lab:
    return _lab(tmp_path, monkeypatch, getattr(request, "param", FLOW))


def names(project: Path) -> list[str]:  # noqa: F811
    return git(project, "branch", "--format=%(refname:short)").split()


def rooms(lab: Lab, tmp: Path, n: int, *who: str) -> list[Room]:  # noqa: F811
    """``who`` 의 방들이 저마다 자기 worktree 를 만든다."""
    return [Room(lab, tmp / f"{n}-{w.replace('/', '-')}", w, n) for w in who]


def gone(*made: Room) -> None:
    """보드가 방을 지운 뒤다."""
    for one in made:
        shutil.rmtree(one.folder)


def drop(lab: Lab, n: int) -> str:  # noqa: F811
    lab.human(n, "drop", note="no")
    return lab.lap()


def said(lab: Lab) -> str:  # noqa: F811
    return lab.inst.state().get("branches", "").partition(" · ")[2]


def test_only_branches_without_commits_go(lab, project, tmp_path, screen) -> None:  # noqa: F811
    n = share(lab, project)
    a, b = rooms(lab, tmp_path, n, "read/A", "read/B")
    last = commit(b.folder / "work", "fix")
    _branch(project, "9-read-A")  # 이 건의 것이 아니다
    git(project, "branch", "mine")
    lab.lap()
    assert len(names(project)) == 5  # 열린 건의 것은 비어 있어도 그대로
    gone(a, b)
    assert drop(lab, n) == IDLE
    assert names(project) == ["flow/t-1-read-B", "flow/t-9-read-A", "main", "mine"]
    assert git(project, "rev-parse", "flow/t-1-read-B") == last
    assert git(project, "worktree", "list").count("\n") == 0  # 두 방의 기록이 다 없다
    assert said(lab) == ""
    lines, (clear,) = shown(screen, n)
    assert lines[1:] == [
        "read/A — branch flow/t-1-read-A · not there now",
        "read/B — branch flow/t-1-read-B",
    ]
    assert clear.endswith(" branch -D flow/t-1-read-B")


def test_a_worktree_on_a_disk_that_is_away_is_kept(lab, project, tmp_path) -> None:  # noqa: F811
    disk, away = tmp_path / "disk", tmp_path / "away"
    git(project, "worktree", "add", str(disk), "-b", "mine")
    disk.rename(away)
    n = share(lab, project)
    gone(*rooms(lab, tmp_path, n, "read/A"))
    drop(lab, n)
    assert names(project) == ["main", "mine"]
    away.rename(disk)
    assert git(disk, "status", "--porcelain") == ""


def test_a_branch_you_are_on_is_kept_and_said_once(lab, project) -> None:  # noqa: F811
    n = share(lab, project)
    git(project, "checkout", "-q", "-b", "flow/t-1-read-A")
    drop(lab, n)
    assert "flow/t-1-read-A" in names(project)
    line = said(lab)
    assert line.startswith(f"Could not remove the empty branches of #1 in {project}: ")
    assert "flow/t-1-read-A" in line
    git(project, "checkout", "-q", "main")
    lab.lap()
    assert "flow/t-1-read-A" in names(project) and said(lab) == line


def test_a_repository_that_is_gone(lab, project, screen) -> None:  # noqa: F811
    n = share(lab, project)
    project.rename(project.with_name("moved"))
    git(project.parent, "init", "-q")  # 위쪽 폴더의 저장소는 이 건의 것이 아니다
    assert drop(lab, n) == IDLE
    assert said(lab) == (
        f"Could not remove the empty branches of #1 in {project}: the repository is not there now"
    )
    assert "branch -D flow/t-1-read-A flow/t-1-read-B" in shown(screen, n)[1][0]


def test_tasks_closed_between_two_laps(lab, project, tmp_path) -> None:  # noqa: F811
    first, second = share(lab, project), share(lab, project)
    gone(*rooms(lab, tmp_path, first, "read/A"), *rooms(lab, tmp_path, second, "read/B"))  # fmt: skip
    lab.human(lab.new(), "drop", note="no")  # 저장소가 없는 건
    lab.human(first, "drop", note="no")
    drop(lab, second)
    assert names(project) == ["main"]


def test_tasks_closed_before_the_first_look(lab, project, tmp_path) -> None:  # noqa: F811
    """올리기 전에 닫힌 건도 첫 바퀴에 치운다."""
    n = share(lab, project)
    gone(*rooms(lab, tmp_path, n, "read/A"))
    drop(lab, n)
    _branch(project, "1-read-A")
    (lab.dir / "state" / "branches.json").unlink()
    lab.lap()
    assert names(project) == ["main"]


@pytest.mark.parametrize("lab", [BY_MODEL], indirect=True)
def test_a_model_that_closed_without_a_commit(lab, project) -> None:  # noqa: F811
    n = share(lab, project)
    for step, how in (("write", "send"), ("check", "accept")):
        _branch(project, f"{n}-{step}-A")
        lab.as_(f"{step}/A", n, how, lab.note(lab.tmp / "c", "It holds."))
    before = repo_lines(lab.view_case(n))
    lab.lap()
    assert names(project) == ["main"]
    for page in (before, repo_lines(lab.view_case(n))):
        assert "Result: no commits to merge" in page and "<pre>" not in page


def test_a_git_that_hangs(project, tmp_path, monkeypatch) -> None:  # noqa: F811
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\nexec sleep 20\n")
    fake.chmod(0o755)
    start = git(project, "rev-parse", "HEAD")
    monkeypatch.setenv("PATH", str(fake.parent), prepend=":")
    monkeypatch.setattr(repo, "GIT_S", 0.3)
    with pytest.raises(OSError, match=r"git did not finish in 0\.3 seconds"):
        repo.drop_empty(project, [], start)
