"""새 일 칸의 시작값(v1.79.1) — 실 브라우저. 흐름은 멈춰 있어 방은 만들지 않는다."""

from __future__ import annotations

from test_flow_files import NOTHING, flow  # noqa: F401
from test_flow_folder import PLAIN, _add, _choose, _line, _open, _topics
from test_flow_repo import BRANCH, _options, _said, project  # noqa: F401
from test_repo import git

FILLED = "Filled in from the last task."


def _task(page, text: str) -> None:
    page.fill("textarea[name=task]", text)
    _add(page).click()
    page.wait_for_selector(f"text={text.removeprefix('# ')}")


def _first(page, folder, branch: str) -> None:
    _choose(page, folder)
    _line(page, _said("on main"))
    page.select_option(BRANCH, branch)
    _task(page, "# First")
    _line(page, FILLED)


def _redrawn(page) -> bool:
    """한 번 다시 그릴 만큼 기다린다."""
    page.evaluate("window.same = true")
    page.wait_for_timeout(6500)
    return not page.evaluate("window.same")


def test_the_next_task_starts_at_the_same_branch(board, browser, flow, project):  # noqa: F811
    git(project, "branch", "develop")
    page = _open(browser, flow)
    _first(page, project, "develop")
    assert page.input_value("#from-path") == str(project)
    assert page.locator(BRANCH).is_visible() and _options(page) == ["develop"]
    page.focus("textarea[name=task]")
    _line(page, _said("on develop"))
    assert _options(page) == ["develop", "main (checked out)"]
    _task(page, "# Second")
    page.click("text=#2 Second")
    page.wait_for_selector("text=started from develop")
    assert _topics(board) == []


def test_a_branch_that_is_gone_is_kept_and_said(board, browser, flow, project):  # noqa: F811
    git(project, "branch", "develop")
    page = _open(browser, flow)
    _first(page, project, "develop")
    git(project, "branch", "-D", "develop")
    page.focus("textarea[name=task]")
    gone = f"The branch develop is not in {project} now. Choose another."
    _line(page, gone, bad=True)
    assert _options(page) == ["develop (not there now)", "main (checked out)"]
    assert page.input_value(BRANCH) == "develop"


def test_the_next_task_copies_the_same_folder(board, browser, flow, tmp_path):  # noqa: F811
    folder = (tmp_path / "plain").resolve()
    folder.mkdir()
    page = _open(browser, flow)
    _choose(page, folder)
    _line(page, PLAIN)
    _task(page, "# First")
    _line(page, FILLED)
    assert page.input_value("#from-path") == str(folder)
    assert page.locator(BRANCH).is_hidden()
    page.focus("textarea[name=task]")
    _line(page, PLAIN)
    _task(page, "# Second")
    page.click("text=#2 Second")
    page.wait_for_selector(f"text=the flow's copy of {folder}")
    assert _topics(board) == []


def test_a_filled_form_is_redrawn_until_it_is_changed(board, browser, flow, project):  # noqa: F811
    git(project, "branch", "develop")
    page = _open(browser, flow)
    _first(page, project, "main")
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/api/folder" in r.url else 0)
    assert _redrawn(page)
    _line(page, FILLED)
    assert asked == []  # 손대기 전에는 폴더를 보지 않는다
    other = _open(browser, flow)  # 다른 탭에서 생긴 건의 값으로 다시 그린다
    _choose(other, "")
    _line(other, NOTHING)
    _task(other, "# Second")
    page.wait_for_selector("text=#2 Second", timeout=10000)
    _line(page, NOTHING)
    assert page.input_value("#from-path") == ""
    _first(page, project, "main")
    page.focus("textarea[name=task]")
    _line(page, _said("on main"))
    page.evaluate("document.activeElement.blur()")
    assert _redrawn(page)  # 보기만 했으면 다시 그린다
    page.focus("textarea[name=task]")
    _line(page, _said("on main"))
    page.select_option(BRANCH, "develop")
    page.evaluate("document.activeElement.blur()")
    assert not _redrawn(page)


def test_a_folder_that_was_typed_and_left_is_not_kept(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    _choose(page, project)
    _line(page, _said("on main"))
    _choose(page, "")
    _line(page, NOTHING)
    _task(page, "# First")
    _line(page, NOTHING)
    assert page.locator(BRANCH).is_hidden()
