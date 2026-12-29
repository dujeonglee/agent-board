"""새 일 칸의 시작값(v1.79.1) — 가장 최근 건이 폴더에서 시작했으면 그 폴더와 쓰는 법."""

from __future__ import annotations

import html
import sqlite3

import pytest
from test_flow_files_lap import PROJECT, _close, lab, screen  # noqa: F401
from test_flow_repo import project  # noqa: F401

EMPTY = (False, False, "hidden")


def filled(screen) -> tuple[bool, bool, str]:  # noqa: F811
    """그려진 폼 — (폴더를 골랐는가, 함께 쓰기인가, 경로 칸)."""
    code, page = screen("/")
    assert code == 200
    path = page[page.index("<input type='text' id='from-path'") :].partition(">")[0]
    shared = "value='share' checked>" in page
    assert ("value='copy' checked>" in page) is not shared
    assert ("<div id='from-how' data-flow='t' style='margin-top:6px'>" in page) == shared  # fmt: skip
    return (
        "<option value='folder' selected>" in page,
        shared,
        path.partition("min-width:0'")[2].strip(),
    )


def add(screen, **form) -> None:  # noqa: F811
    assert screen("/task", {"task": "# Fix it", **form})[0] == 303


def share(screen, project) -> None:  # noqa: F811
    add(screen, **{"from": "folder", "how": "share", "path": f"{project}/"})


def test_a_shared_repository_is_filled_in(lab, project, screen) -> None:  # noqa: F811
    assert filled(screen) == EMPTY and "last_folder" not in lab.view()
    share(screen, project)
    assert filled(screen) == (True, True, f"value='{project.resolve()}'")


def test_a_copied_folder_is_filled_in(lab, screen) -> None:  # noqa: F811
    """화면은 폴더를 글로 복사한 뒤 그 글과 적은 경로를 함께 보낸다."""
    folder = "/Users/o'brien/<my> project"
    form = {"from": lab.board.post(PROJECT), "how": "copy", "path": f" {folder} "}
    add(screen, **form)
    assert lab.view()["last_folder"] == {"path": folder, "shared": False}
    chosen, shared, path = filled(screen)
    assert (chosen, shared) == (True, False)
    assert path.count("'") == 2 and html.unescape(path) == f"value='{folder}'"


@pytest.mark.parametrize("source", ["", "post"])
def test_only_the_newest_task_counts(lab, project, screen, source) -> None:  # noqa: F811
    share(screen, project)
    add(screen, **{"from": source and lab.board.post(PROJECT)})
    assert filled(screen) == EMPTY


def test_a_closed_task_counts(lab, project, screen) -> None:  # noqa: F811
    share(screen, project)
    lab.human(1, "drop", note="no")
    assert filled(screen)[:2] == (True, True)


def test_a_ledger_from_before_has_no_copied_folders(lab, project, screen) -> None:  # noqa: F811
    share(screen, project)
    with sqlite3.connect(lab.dir / "state" / "ledger.db") as db:
        db.execute("DROP TABLE folders")
    assert filled(screen)[:2] == (True, True)


def test_a_copy_needs_its_post_and_its_folder(lab) -> None:  # noqa: F811
    note = lab.note(lab.tmp / "h", "# x")
    for args in ([], ["p"], ["p", "/a", "b"]):
        said = lab.refused("new", "copy", *args, note, step="human")
        assert said.startswith("flow: usage: flow new [<post> | copy <post> <folder> |")
    assert lab.view()["open"] == 0
