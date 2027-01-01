"""새 일을 이 컴퓨터의 폴더에서 시작하기 — 실 브라우저. 보드가 흐름 인스턴스를 실제로 띄운다. 흐름은 멈춰 있어 방은 만들지
않는다. 적는 폴더는 시험이 만든 것뿐이다."""

from __future__ import annotations

import pytest
from test_flow_files import NOTHING, flow  # noqa: F401

PLAIN = "A folder. The flow works in its own copy of its files, kept in git; this folder is not changed."
BAD = "input.bad"  # 빨간 테두리


@pytest.fixture
def project(tmp_path):
    folder = (tmp_path / "cart").resolve()
    folder.mkdir()
    (folder / "a.txt").write_text("one")
    return folder


def _open(browser, url):
    page = browser.new_context().new_page()
    page.goto(url, wait_until="load")
    return page


def _line(page, text: str, *, bad: bool = False) -> None:
    """칸 아래의 글 — ``bad`` 면 빨갛다."""
    page.wait_for_function(
        "([t, c]) => { const e = document.getElementById('from-line');"
        " return e.textContent === t && e.className === c; }",
        arg=[text, "err" if bad else "mute"],
    )


def _choose(page, folder) -> None:
    page.fill("#from-path", str(folder))


def _add(page):
    return page.locator("button", has_text="Add task")


def _topics(board) -> list[str]:
    return [p.topic for p in board.store.list_posts()]


def test_a_task_starts_from_a_copy_of_the_folder(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    _line(page, NOTHING)
    assert page.locator("#from-branch").is_hidden()
    _choose(page, f"{project}x")
    _line(page, f"There is no folder at {project}x.", bad=True)
    assert page.locator(BAD).count() == 1 and _add(page).is_enabled()
    _choose(page, project)
    _line(page, PLAIN)
    assert page.locator(BAD).count() == 0
    assert page.locator("#from-branch").is_hidden()
    _add(page).click()
    _line(page, "Write the task first.", bad=True)
    assert page.locator(BAD).count() == 0  # 폴더의 잘못이 아니다
    page.fill("textarea[name=task]", "# Fix the total")
    _add(page).click()
    page.click("text=#1 Fix the total")
    page.wait_for_selector(f"text=the flow's copy of {project}")
    assert _topics(board) == []


def test_a_refused_task_keeps_what_was_written(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    held = []
    page.route("**/f/t/task", lambda route: held.append(route))
    page.fill("textarea[name=task]", "# Fix the total")
    _choose(page, f"{project}x")
    with page.expect_request("**/f/t/task"):
        _add(page).click()
    _line(page, "Copying the folder…")
    assert _add(page).is_disabled()
    held[0].continue_()
    _line(page, f"There is no folder at {project}x.", bad=True)
    assert page.input_value("textarea[name=task]") == "# Fix the total"
    assert _add(page).is_enabled()
    _choose(page, project)
    _line(page, PLAIN)
    with page.expect_request("**/f/t/task"):
        _add(page).click()
    held[1].abort()
    page.wait_for_selector("#from-line.err")
    assert _add(page).is_enabled()
    page.goto(flow, wait_until="load")
    assert page.locator("text=Fix the total").count() == 0


def test_the_line_is_about_what_is_chosen_now(board, browser, flow, project):  # noqa: F811
    """먼저 물은 것의 답이 늦게 와도 지금의 줄을 바꾸지 않는다."""
    other = project.with_name("slow")
    page = _open(browser, flow)
    held = []
    page.route("**/api/folder?path=*slow", lambda route: held.append(route))
    _choose(page, other)
    with page.expect_request("**/api/folder?path=*slow"):
        pass
    _choose(page, project)
    _line(page, PLAIN)
    held[0].continue_()
    page.wait_for_timeout(500)
    _line(page, PLAIN)
    _choose(page, "")
    _line(page, NOTHING)
    assert _add(page).is_enabled()
