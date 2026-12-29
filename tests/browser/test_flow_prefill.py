"""새 일 칸의 시작값(v1.79.1) — 실 브라우저. 흐름은 멈춰 있어 방은 만들지 않는다."""

from __future__ import annotations

from test_flow_files import NOTHING, flow  # noqa: F401
from test_flow_folder import FOLDER, _add, _choose, _line, _open, _topics
from test_flow_repo import SHARE, _copy_line, _shared, project  # noqa: F401
from test_repo import git

FILLED = "Filled in from the last task."
BLANK = "Nothing — rooms start empty"


def _task(page, text: str) -> None:
    """글을 적고, 고른 것의 답이 온 뒤에 넣는다."""
    page.fill("textarea[name=task]", text)
    page.wait_for_function(
        "() => !document.querySelector('form button.primary').disabled"
    )
    _add(page).click()
    page.wait_for_selector(f"text={text.removeprefix('# ')}")


def _first(page, folder, how: str) -> None:
    _choose(page, folder)
    _copy_line(page)
    page.get_by_label(how).check()
    _task(page, "# First")
    _line(page, FILLED)


def _redrawn(page) -> bool:
    """한 번 다시 그릴 만큼 기다린다."""
    page.evaluate("window.same = true")
    page.wait_for_timeout(6500)
    return not page.evaluate("window.same")


def test_the_next_task_shares_the_same_repository(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    _first(page, project, SHARE)
    assert page.input_value("#from-path") == str(project.resolve())
    assert page.get_by_label(SHARE).is_checked()
    page.focus("textarea[name=task]")
    _line(page, _shared(f"main ({git(project, 'rev-parse', 'HEAD')[:7]})"))
    _task(page, "# Second")
    page.click("text=#2 Second")
    page.wait_for_selector("text=Repository:")
    assert _topics(board) == []


def test_the_next_task_copies_the_same_folder(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    _first(page, project, "Copy it for every room")
    assert page.input_value("#from-path") == str(project)
    assert page.locator("#from-how").is_hidden()
    page.focus("textarea[name=task]")
    _copy_line(page)
    assert page.locator("#from-how").is_visible()
    _task(page, "# Second")
    page.click("text=#2 Second")
    page.wait_for_selector("text=Started from: cart")
    assert _topics(board) == ["cart", "cart"]


def test_a_filled_form_is_redrawn_until_it_is_changed(board, browser, flow, project):  # noqa: F811
    page = _open(browser, flow)
    _first(page, project, SHARE)
    asked = []
    page.on("request", lambda r: asked.append(r.url) if "/api/folder" in r.url else 0)
    assert _redrawn(page)
    _line(page, FILLED)
    assert asked == []  # 손대기 전에는 파일을 세지 않는다
    other = _open(browser, flow)  # 다른 탭에서 생긴 건의 값으로 다시 그린다
    other.select_option("select[name=from]", label=BLANK)
    _line(other, NOTHING)
    _task(other, "# Second")
    page.wait_for_selector("text=#2 Second", timeout=10000)
    _line(page, NOTHING)
    assert page.input_value("select[name=from]") == ""
    _first(page, project, SHARE)
    page.select_option("select[name=from]", label=BLANK)
    page.evaluate("document.activeElement.blur()")
    assert not _redrawn(page)
    page.select_option("select[name=from]", label=FOLDER)
    page.fill("#from-path", "/nowhere")
    page.evaluate("document.activeElement.blur()")
    assert not _redrawn(page)


def test_a_folder_that_was_typed_and_left_is_not_kept(board, browser, flow, project):  # noqa: F811
    post = board.store.create_post(topic="Mine", knobs={"model": "m"}, endpoint="home")
    board.cfg.workspace_for(post.post_id).mkdir(parents=True)
    page = _open(browser, flow)
    _choose(page, project)
    _copy_line(page)
    page.select_option("select[name=from]", label="Mine")
    _task(page, "# First")
    _line(page, NOTHING)
    assert page.locator("#from-path").is_hidden()
