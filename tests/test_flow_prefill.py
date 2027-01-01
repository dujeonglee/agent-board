"""새 일 칸의 시작값 — 가장 최근 건이 폴더에서 시작했으면 그 폴더와 브랜치."""

from __future__ import annotations

import html

from test_flow_files_lap import _close, lab, screen  # noqa: F401
from test_flow_repo import project  # noqa: F401
from test_repo import git

EMPTY = ("", "")


def filled(screen) -> tuple[str, str]:  # noqa: F811
    """그려진 폼 — (경로 칸, 브랜치 칸). 브랜치 칸은 적힌 브랜치가 있을 때만 보인다."""
    code, page = screen("/")
    assert code == 200
    path = page[page.index("<input type='text' id='from-path'") :].partition(">")[0]
    label, _, pick = page.partition("Branch <select id='from-branch' name='branch'")
    shown = label.endswith("<label>")
    assert shown or label.endswith("<label hidden>")
    assert pick.startswith("><option>" if shown else " disabled><option>")
    branch = pick.partition("<option>")[2].partition("</option>")[0] if shown else ""
    value = path.partition("value='")[2].removesuffix("'")
    assert "'" not in value
    return html.unescape(value), html.unescape(branch)


def add(screen, folder="", branch: str = "") -> None:  # noqa: F811
    form = {"task": "# Fix it", "path": str(folder), "branch": branch}
    assert screen("/task", form) == (303, "")


def test_a_repository_is_filled_in(lab, project, screen) -> None:  # noqa: F811
    assert filled(screen) == EMPTY and "last_folder" not in lab.view()
    git(project, "branch", "dev")
    add(screen, f"{project}/", "dev")
    folder = str(project.resolve())
    assert lab.view()["last_folder"] == {"path": folder, "branch": "dev"}
    assert filled(screen) == (folder, "dev")


def test_a_copied_folder_is_filled_in(lab, project, screen) -> None:  # noqa: F811
    """git 저장소가 아닌 폴더 — 브랜치 칸은 보이지 않는다."""
    folder = project.resolve().with_name("o'brien & co")
    folder.mkdir()
    (folder / "a.txt").write_text("one")
    add(screen, f" {folder} ")
    assert lab.view()["last_folder"]["path"] == str(folder)
    assert filled(screen) == (str(folder), "")


def test_only_the_newest_task_counts(lab, project, screen) -> None:  # noqa: F811
    add(screen, project)
    add(screen)
    assert filled(screen) == EMPTY


def test_a_closed_task_counts(lab, project, screen) -> None:  # noqa: F811
    add(screen, project)
    lab.human(1, "drop", note="no")
    assert filled(screen) == (str(project.resolve()), "main")
