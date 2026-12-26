"""새 일을 이 컴퓨터의 폴더에서 시작하기(v1.71.0) — 실 브라우저. 보드가 흐름 인스턴스를 실제로 띄운다. 흐름은 멈춰 있어 방은
만들지 않는다. 고르는 폴더는 시험이 만든 것뿐이다."""

from __future__ import annotations

import threading

import pytest
from test_flow_files import NOTHING, flow  # noqa: F401

from agent_board import clone

FOLDER = "A folder on this computer…"


@pytest.fixture
def project(tmp_path):
    folder = tmp_path / "cart"
    folder.mkdir()
    (folder / "a.txt").write_text("one")
    return folder


def _open(browser, url):
    page = browser.new_context().new_page()
    page.goto(url, wait_until="load")
    return page


def _line(page, text: str) -> None:
    page.wait_for_function(
        "t => document.getElementById('from-size').textContent === t", arg=text
    )


def _choose(page, folder) -> None:
    page.select_option("select[name=from]", label=FOLDER)
    page.fill("#from-path", str(folder))


def _add(page):
    return page.locator("button", has_text="Add task")


def _ready(name: str) -> str:
    return (
        f"1 file, 3 B. The board copies this folder into a new post named {name}, "
        "and the task starts from it. The folder itself is not changed."
    )


def _topics(board) -> list[str]:
    return [p.topic for p in board.store.list_posts()]


def test_a_task_starts_once_its_folder_is_copied(
    board,
    browser,
    flow,  # noqa: F811
    project,
    monkeypatch,
):
    gate = threading.Event()
    real = clone.clone_paths

    def slow(*args, **kwargs):
        gate.wait(20)
        return real(*args, **kwargs)

    monkeypatch.setattr(clone, "clone_paths", slow)
    page = _open(browser, flow)
    path = page.locator("#from-path")
    assert path.is_hidden() and _add(page).is_enabled()
    page.select_option("select[name=from]", label=FOLDER)
    _line(page, "Type the folder's full path.")
    assert path.is_visible() and _add(page).is_disabled()
    path.fill(str(project) + "x")
    _line(page, f"There is no folder at {project}x.")
    assert page.locator("#from-size.err").count() == 1 and _add(page).is_disabled()
    path.fill(str(project))
    _line(page, _ready("cart"))
    _add(page).click()
    _line(page, "Write the task first.")
    assert _topics(board) == []
    page.fill("textarea[name=task]", "# Fix the total")
    _add(page).click()
    _line(page, "Copying files… 0%")
    page.wait_for_timeout(1500)
    assert _topics(board) == ["cart"]
    assert _add(page).is_disabled() and page.locator("text=#1 Fix").count() == 0
    gate.set()
    page.click("text=#1 Fix the total")  # 다 복사된 뒤에 일이 생겼다
    page.wait_for_selector("text=Started from: cart")
    (post,) = board.store.list_posts()
    assert (post.endpoint, post.model, post.flow) == ("home", "m", None)
    copied = board.cfg.workspace_for(post.post_id) / "a.txt"
    assert copied.read_text() == "one"
    page = _open(browser, flow)  # 그 글은 남아 다음 일이 고를 수 있다
    options = page.locator("select[name=from] option").all_inner_texts()
    assert options[1:] == ["cart", FOLDER]


def test_a_copy_that_fails_adds_no_task(board, browser, flow, project, monkeypatch):  # noqa: F811
    def broken(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(clone, "clone_paths", broken)
    page = _open(browser, flow)
    page.fill("textarea[name=task]", "# Fix the total")
    _choose(page, project)
    _line(page, _ready("cart"))
    _add(page).click()
    _line(page, "Could not copy the folder: disk full. No task was added.")
    assert page.input_value("textarea[name=task]") == "# Fix the total"
    assert _add(page).is_enabled() and _topics(board) == []
    page.goto(flow, wait_until="load")
    assert page.locator("text=Fix the total").count() == 0


def test_the_line_is_about_what_is_chosen_now(board, browser, flow, project):  # noqa: F811
    """먼저 물은 것의 답이 늦게 와도 지금의 줄과 단추를 바꾸지 않는다."""
    other = project.with_name("slow")
    other.mkdir()
    page = _open(browser, flow)
    held = []
    page.route("**/api/folder?path=*slow", lambda route: held.append(route))
    _choose(page, other)
    with page.expect_request("**/api/folder?path=*slow"):
        pass
    page.fill("#from-path", str(project))
    _line(page, _ready("cart"))
    held[0].continue_()
    page.wait_for_timeout(500)
    _line(page, _ready("cart"))
    page.select_option("select[name=from]", label="Nothing — rooms start empty")
    _line(page, NOTHING)
    assert page.locator("#from-path").is_hidden() and _add(page).is_enabled()
