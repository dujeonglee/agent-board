"""엔진의 `flow goal`(v1.80.0) — 목표의 모델이 쓴 일을 새 건으로 넣는다."""

from __future__ import annotations

from test_flow_files import bench  # noqa: F401
from test_flow_repo import _branch, project, section  # noqa: F401
from test_repo import commit, git


def goal(bench, *start: str, why: str = "It moves on.", ok: bool = True):  # noqa: F811
    file = bench.note(bench.tmp / "h", "# Next\n\nDo it.")
    run = bench.ok if ok else bench.refused
    return run("goal", why, *start, file, step="human")


def test_a_goal_task_is_a_task_with_its_reason(bench) -> None:  # noqa: F811
    assert goal(bench) == "1\n"
    case = bench.view_case(1)
    assert (case["title"], case["goal"]) == ("Next", "It moves on.")
    assert "files" not in case and "repo" not in case
    assert "It moves on." not in bench.ok("show", step="build", case=1)


def test_a_persons_task_has_no_reason(bench) -> None:  # noqa: F811
    bench.new()
    assert "goal" not in bench.view_case(1)


def test_one_goal_task_at_a_time(bench) -> None:  # noqa: F811
    bench.new()
    said = "flow: case #1 is open; the goal's next task waits for it\n"
    assert goal(bench, ok=False) == said
    bench.human(1, "drop", note="no")
    assert goal(bench) == "2\n"


def test_only_the_instance_adds_one(bench) -> None:  # noqa: F811
    file = bench.note(bench.tmp / "h", "x")
    said = bench.refused("goal", "why", file, step="build", case=1)
    assert "only the flow's instance" in said
    assert "usage: flow goal WHY" in goal(bench, "/x", "/y", ok=False)


def test_a_goal_task_records_the_folder_and_its_copy(bench, project) -> None:  # noqa: F811
    head = git(project, "rev-parse", "HEAD")
    goal(bench, "/my/project", str(project), "main", head)
    here = bench.view_case(1)["repo"]
    assert (here["folder"], here["path"]) == ("/my/project", str(project))
    last = bench.view()["last_folder"]
    assert last == {"path": "/my/project", "shared": False}


def test_rooms_start_at_the_given_commit(bench, project) -> None:  # noqa: F811
    first = git(project, "rev-parse", "HEAD")
    commit(project, "later")
    goal(bench, "/my/project", str(project), "flow/t-9-build-A", first)
    shared = bench.view_case(1)["repo"]
    assert (shared["branch"], shared["start"]) == ("flow/t-9-build-A", first)
    assert f"-b flow/t-1-read-A {first}\n" in section(bench, "read/A", 1)


def test_a_taken_branch_name_adds_nothing(bench, project) -> None:  # noqa: F811
    _branch(project, "1-read-A")
    head = git(project, "rev-parse", "HEAD")
    said = goal(bench, "/my/project", str(project), "main", head, ok=False)
    assert "already has the branch flow/t-1-read-A" in said
    assert bench.view()["open"] == 0
