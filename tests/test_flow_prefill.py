"""새 일 칸의 시작값(v1.79.1) — 가장 최근 건이 폴더에서 시작했으면 그 폴더와 쓰는 법."""

from __future__ import annotations

from test_flow_files_lap import _close, lab, screen  # noqa: F401
from test_flow_repo import project  # noqa: F401


def filled(screen) -> tuple[bool, bool, str]:  # noqa: F811
    """그려진 폼 — (폴더를 골랐는가, 함께 쓰기인가, 경로 칸)."""
    code, page = screen("/")
    assert code == 200
    path = page[page.index("<input type='text' id='from-path'") :].partition(">")[0]
    return (
        "<option value='folder' selected>" in page,
        "value='share' checked>" in page,
        path.partition("min-width:0'")[2].strip(),
    )


EMPTY = (False, False, "hidden")


def add(screen, **form) -> None:  # noqa: F811
    assert screen("/task", {"task": "# Fix it", **form})[0] == 303


def test_the_form_starts_empty_after_a_shared_repository(lab, project, screen) -> None:  # noqa: F811
    assert filled(screen) == EMPTY
    add(screen, **{"from": "folder", "how": "share", "path": str(project)})
    assert filled(screen) == EMPTY
