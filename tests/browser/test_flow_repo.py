"""git 저장소에서 시작하는 새 일 — 실 브라우저. 보드가 흐름 인스턴스를 실제로 띄운다. 흐름은 멈춰 있어 방은 만들지 않는다."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_flow_files import NOTHING, flow  # noqa: F401
from test_flow_folder import BAD, PLAIN, _add, _choose, _line, _open, _topics
from test_repo import commit, git, made

NO_COMMIT = "The board could not find that repository's current commit. It may have no commits yet."
BRANCH = "#from-branch"


def _said(start: str) -> str:
    return (
        f"A git repository. The flow works in its own copy of what is committed {start}; "
        "this folder is not changed."
    )


@pytest.fixture
def project(tmp_path) -> Path:
    folder = made((tmp_path / "cart").resolve())
    commit(folder, "a.txt", "one")
    return folder


def _options(page) -> list[str]:
    return page.locator(f"{BRANCH} option").all_inner_texts()


def test_a_task_starts_from_the_chosen_branch(board, browser, flow, project):  # noqa: F811
    git(project, "branch", "develop")
    there = git(project, "rev-parse", "--short=7", "HEAD")
    commit(project, "b.txt")
    page = _open(browser, flow)
    _choose(page, project)
    _line(page, _said("on main"))
    assert _options(page) == ["develop", "main (checked out)"]
    assert page.input_value(BRANCH) == "main"
    page.select_option(BRANCH, "develop")
    _line(page, _said("on develop"))
    _add(page).click()
    _line(page, "Write the task first.", bad=True)
    page.fill("textarea[name=task]", "# Fix the total")
    _add(page).click()
    page.click("text=#1 Fix the total")
    page.wait_for_selector(f"text=started from develop ({there})")
    assert _topics(board) == []


def test_what_the_branch_box_shows(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    _choose(page, project)
    _line(page, _said("on main"))
    plain = project.with_name("plain")
    plain.mkdir()
    _choose(page, plain)
    _line(page, PLAIN)
    assert page.locator(BRANCH).is_hidden()
    git(project, "checkout", "-q", "--detach")
    _choose(page, project)
    start = git(project, "rev-parse", "HEAD")[:7]
    _line(page, _said(f"at {start}"))
    assert _options(page) == [f"{start} (checked out)", "main"]
    assert page.input_value(BRANCH) == ""
    page.select_option(BRANCH, "main")
    _line(page, _said("on main"))
    _choose(page, made(project.with_name("empty")))
    _line(page, NO_COMMIT, bad=True)
    assert page.locator(BAD).count() == 1 and _add(page).is_enabled()
    assert page.locator(BRANCH).is_hidden()
    _choose(page, "")
    _line(page, NOTHING)


def test_a_branch_the_flow_cannot_use(board, browser, flow, project):  # noqa: F811
    name = "flow/t-3-build-A"
    git(project, "branch", name)
    page = _open(browser, flow)
    page.fill("textarea[name=task]", "# Fix the total")
    _choose(page, project)
    _line(page, _said("on main"))
    page.select_option(BRANCH, name)
    _add(page).click()
    said = f"The branch {name} is a name this flow's rooms need. Choose another branch."
    _line(page, said, bad=True)
    page.select_option(BRANCH, "main")
    _line(page, _said("on main"))
    _add(page).click()
    page.click("text=#1 Fix the total")


def test_the_commands_can_be_selected(board, browser, flow, project):  # noqa: F811
    """건 화면은 5 초마다 다시 그려진다 — 글을 고르는 동안에는 아니고, 놓으면 다시."""
    page = _open(browser, flow)
    _choose(page, project)
    _line(page, _said("on main"))
    page.fill("textarea[name=task]", "# Fix the total")
    _add(page).click()
    page.click("text=#1 Fix the total")
    page.locator("div", has_text="Repository:").last.select_text()
    page.evaluate("window.same = true")
    page.wait_for_timeout(6500)
    assert page.evaluate("window.same") is True
    page.evaluate("getSelection().removeAllRanges()")
    page.wait_for_function("() => !window.same", timeout=10000)
