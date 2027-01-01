"""목표의 폴더와 브랜치를 저장할 때 본다(v1.82.0) — Create 와 Modify 의 Save 가 새 일과 같은 판정으로 거절한다."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from test_flow_modify import FLOW, ORIGIN, _on_disk, bench, board  # noqa: F401
from test_repo import commit, git, made

MODEL = {"endpoint": "local", "model": "m", "thinking": "off"}


@pytest.fixture
def project(tmp_path_factory) -> Path:
    """저장소 하나(`main`, `flow/t-9-write-A`) — 보드의 자료 밖이다."""
    folder = made(tmp_path_factory.mktemp("home").resolve() / "project")
    commit(folder, "a.txt")
    git(folder, "branch", "flow/t-9-write-A")
    return folder


def with_goal(name: str, **start) -> dict:
    goal = {"text": "Every page is true.", **MODEL, **start}
    return {**copy.deepcopy(FLOW), "name": name, "goal": goal}


def create(c, flow: dict):
    """초안을 저장하고 Create → (검사의 한 문장, Create 의 답)."""
    check = c.put("/api/draft", json=flow).json()["check"]
    return check, c.post("/api/draft/create", headers=ORIGIN)


def save(c, flow: dict):
    return c.post("/f/t/modify", json=flow, headers=ORIGIN)


def starts(project: Path) -> list[dict]:
    """쓸 수 없는 폴더와 브랜치."""
    here = str(project)
    plain = project.with_name("plain")
    plain.mkdir()
    return [
        {"folder": here + "x"},
        {"folder": str(made(project.with_name("new")))},  # 커밋이 없다
        {"folder": here, "branch": "gone"},
        {"folder": str(plain), "branch": "main"},
    ]


def test_a_goal_whose_folder_cannot_be_used(board, bench, project) -> None:  # noqa: F811
    c = board[2]
    for i, start in enumerate(starts(project)):
        check, made_it = create(c, with_goal(f"f{i}", **start))
        assert check is None and made_it.status_code == 200
        got = save(c, with_goal("t", **start))
        assert got.status_code == 200, got.text


@pytest.mark.parametrize("branch", [None, "main"])
def test_a_goal_whose_folder_can_be_used(board, bench, project, branch) -> None:  # noqa: F811
    c = board[2]
    start = {"folder": str(project), **({"branch": branch} if branch else {})}
    check, made_it = create(c, with_goal("new", **start))
    assert check is None and made_it.status_code == 200
    got = save(c, with_goal("t", **start))
    assert got.status_code == 200, got.text
    assert _on_disk(bench)["goal"]["folder"] == str(project)


def test_a_goal_without_a_folder_is_not_looked_at(board, bench) -> None:  # noqa: F811
    c = board[2]
    for i, start in enumerate([{}, {"folder": ""}]):
        assert create(c, with_goal(f"f{i}", **start))[1].status_code == 200
        got = save(c, with_goal("t", **start))
        assert got.status_code == 200, got.text
