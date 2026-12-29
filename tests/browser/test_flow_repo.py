"""저장소를 함께 쓰는 새 일(v1.75.0) — 실 브라우저. 보드가 흐름 인스턴스를 실제로 띄운다. 흐름은 멈춰 있어 방은 만들지 않는다."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_flow_files import flow  # noqa: F401
from test_flow_folder import _add, _choose, _line, _open, _ready, _topics
from test_repo import commit, git, made

COPY = "Copy it for every room"
SHARE = "Rooms share it — each on its own branch"
NO_COMMIT = (
    "The board could not find this repository's current commit, so rooms cannot share it. "
    "It may have no commits yet."
)


def _shared(start: str) -> str:
    return (
        "Nothing is copied. Each room adds its own worktree and its own branch, cut from "
        f"{start}. Files you have not committed are not there. Commits land in this repository on "
        "branches named flow/t-<task>-<step>-<model>. Your own checkout is not touched."
    )


@pytest.fixture
def project(tmp_path) -> Path:
    folder = made(tmp_path / "cart")
    commit(folder, "a.txt", "one")
    return folder


def _copy_line(page) -> None:
    page.wait_for_function(
        "() => document.getElementById('from-size').textContent.includes('into a new post named cart')"
    )


def test_a_task_shares_the_repository(board, browser, flow, project):  # noqa: F811
    start = git(project, "rev-parse", "HEAD")
    page = _open(browser, flow)
    how = page.locator("#from-how")
    assert how.is_hidden()
    _choose(page, project)
    _copy_line(page)  # 기본은 복사
    assert how.is_visible() and page.get_by_label(COPY).is_checked()
    page.get_by_label(SHARE).check()
    _line(page, _shared(f"main ({start[:7]})"))
    page.get_by_label(COPY).check()
    _copy_line(page)
    page.get_by_label(SHARE).check()
    _line(page, _shared(f"main ({start[:7]})"))
    _add(page).click()
    _line(page, "Write the task first.")
    page.fill("textarea[name=task]", "# Fix the total")
    _add(page).click()
    page.click("text=#1 Fix the total")
    page.wait_for_selector("text=Your decision")
    assert _topics(board) == []  # 복사한 글이 없다


def test_only_a_repository_can_be_shared(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    how = page.locator("#from-how")
    _choose(page, project)
    _copy_line(page)
    page.get_by_label(SHARE).check()
    plain = project.with_name("plain")
    plain.mkdir()
    (plain / "a.txt").write_text("one")
    page.fill("#from-path", str(plain))
    _line(page, _ready("plain"))
    assert how.is_hidden() and _add(page).is_enabled()
    git(project, "checkout", "-q", "--detach")
    page.fill("#from-path", str(project))
    start = git(project, "rev-parse", "HEAD")
    _line(page, _shared(f"commit {start[:7]}"))
    page.fill("#from-path", str(made(project.with_name("empty"))))
    _line(page, NO_COMMIT)
    assert page.locator("#from-size.err").count() == 1 and _add(page).is_disabled()
    page.get_by_label(COPY).check()  # 복사는 된다
    page.wait_for_function(
        "() => !document.querySelector('form button.primary').disabled"
    )
    page.select_option("select[name=from]", label="Nothing — rooms start empty")
    assert how.is_hidden() and _add(page).is_enabled()
    assert _topics(board) == []


def test_the_commands_can_be_selected(board, browser, flow, project):  # noqa: F811
    """건 화면은 5 초마다 다시 그려진다 — 명령을 고르는 동안에는 아니고, 놓으면 다시."""
    page = _open(browser, flow)
    _choose(page, project)
    _copy_line(page)
    page.get_by_label(SHARE).check()
    page.wait_for_function(
        "() => !document.querySelector('form button.primary').disabled"
    )
    page.fill("textarea[name=task]", "# Fix the total")
    _add(page).click()
    page.click("text=#1 Fix the total")
    page.fill("textarea[name=note]", "no")
    commit(project, "b.txt")
    git(project, "branch", "flow/t-1-build-A")  # 커밋이 있다
    page.click("text=Drop the task")
    page.click("text=#1 Fix the total")
    command = page.locator("pre", has_text="worktree prune")
    command.select_text()
    page.evaluate("window.same = true")
    page.wait_for_timeout(6500)
    assert page.evaluate("window.same") is True
    page.evaluate("getSelection().removeAllRanges()")
    page.wait_for_function("() => !window.same", timeout=10000)
