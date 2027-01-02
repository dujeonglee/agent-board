"""흐름의 목표(v1.80.0) — 실 브라우저. 새 흐름과 Modify 의 `Goal` 칸."""

from __future__ import annotations

import json

from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _wait
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify
from test_repo import commit, git, made

from agent_board.flow import look, serve

TEXT, TASKS = "textarea[data-goal='text']", "input[data-goal='tasks']"
FOLDER_SAID = "A folder. The flow works in its own copy of its files, kept in git; this folder is not changed."
BRANCH = "select[data-goal='branch']"
FOLDER, SAID = "input[data-goal='folder']", "#goal-folder"
HOME = {"endpoint": "home", "model": "m", "thinking": "off"}
GOAL = {"text": "Every page is true.", **HOME}


def test_the_draft_saves_a_goal_only_when_there_is_a_text(board, browser, tmp_path):
    folder = (tmp_path / "project").resolve()
    folder.mkdir()
    (folder / "a.txt").write_text("a")
    page = _open_draft(board, browser)
    assert page.locator(TASKS).is_disabled()
    assert page.input_value(TASKS) == "10"
    assert "goal" not in _saved(board)
    page.fill(TEXT, GOAL["text"])
    assert _wait(lambda: _saved(board).get("goal") == GOAL)
    page.fill(TASKS, "3")
    page.fill(FOLDER, str(folder))
    want = {**GOAL, "tasks": 3, "folder": str(folder)}
    assert _wait(lambda: _saved(board)["goal"] == want)
    assert _wait(lambda: page.inner_text(SAID) == FOLDER_SAID)
    page.fill(FOLDER, str(folder / "gone"))
    assert _wait(lambda: "There is no folder at" in page.inner_text(SAID))
    page.fill(FOLDER, "")
    assert _wait(lambda: _saved(board)["goal"] == {**GOAL, "tasks": 3})
    page.check("input[data-goal-think]")
    assert _wait(lambda: _saved(board)["goal"]["thinking"] == "on")
    page.fill(TEXT, "")
    assert _wait(lambda: "goal" not in _saved(board))
    assert page.locator("input[data-goal-think]").is_disabled()
    page.fill(TEXT, "Again.")  # 나머지 칸의 값에서 이어 간다
    assert _wait(lambda: _saved(board).get("goal", {}).get("tasks") == 3)


def _said(branch: str) -> str:
    return (
        f"A git repository. The flow works in its own copy of what is committed on {branch}; "
        "this folder is not changed."
    )


def test_a_repository_says_its_branch(board, browser, tmp_path):
    folder = made((tmp_path / "project").resolve())
    page = _open_draft(board, browser)
    page.fill(TEXT, GOAL["text"])
    page.fill(FOLDER, str(folder))
    none = "The board could not find that repository's current commit. It may have no commits yet."
    assert _wait(lambda: page.inner_text(SAID) == none)
    assert page.locator(f"{SAID}.err").count() == 1
    assert page.locator(f"{FOLDER}.bad").count() == 1
    assert page.locator(BRANCH).is_hidden()
    commit(folder, "a.txt")
    git(folder, "branch", "develop")
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.input_value(FOLDER) == str(folder)
    assert _wait(lambda: page.inner_text(SAID) == _said("main"))
    assert page.locator(f"{FOLDER}.bad, {SAID}.err").count() == 0
    want = {**GOAL, "folder": str(folder)}  # 보이는 것이 적히는 것이다
    assert _wait(lambda: _saved(board)["goal"] == {**want, "branch": "main"})
    page.select_option(BRANCH, "develop")
    assert _wait(lambda: page.inner_text(SAID) == _said("develop"))
    assert _wait(lambda: _saved(board)["goal"] == {**want, "branch": "develop"})
    git(folder, "branch", "-D", "develop")
    page.reload(wait_until="load")
    gone = f"The branch develop is not in {folder} now. Choose another."
    assert _wait(lambda: page.inner_text(SAID) == gone)
    assert page.locator(f"{BRANCH} option").all_inner_texts() == [
        "develop (not there now)",
        "main (checked out)",
    ]
    assert _saved(board)["goal"]["branch"] == "develop"
    page.fill(FOLDER, str(folder) + "x")  # 앞 폴더의 브랜치를 남기지 않는다
    assert _wait(lambda: _saved(board)["goal"] == {**want, "folder": f"{folder}x"})
    git(folder, "checkout", "-q", "--detach")
    page.fill(FOLDER, str(folder))
    assert _wait(lambda: "committed at" in page.inner_text(SAID))
    assert _wait(lambda: _saved(board)["goal"] == want)


def test_modify_says_the_branch_of_the_goal(board, browser, tmp_path):
    folder = made((tmp_path / "project").resolve())
    commit(folder, "a.txt")
    git(folder, "branch", "develop")
    here = {**GOAL, "folder": str(folder), "branch": "main"}
    _setup(board)
    flow = board.cfg.flows_root / "t" / "flow.json"
    flow.write_text(json.dumps({**FLOW, "goal": here}))
    page = _open_modify(board, browser)
    assert _wait(lambda: page.inner_text(SAID) == _said("main"))
    page.select_option(BRANCH, "develop")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = f"goal starts from {folder} (main) → {folder} (develop)"
    assert said in page.inner_text("#confirm")
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board)["goal"] == {**here, "branch": "develop"})


def test_a_folder_that_cannot_be_used_is_not_saved(board, browser, tmp_path):
    folder = made((tmp_path / "project").resolve())
    commit(folder, "a.txt")
    gone = f"The branch develop is not in {folder} now. Choose another."
    _setup(board)
    flow = board.cfg.flows_root / "t" / "flow.json"
    had = {**FLOW, "goal": {**GOAL, "folder": str(folder), "branch": "develop"}}
    flow.write_text(json.dumps(had))
    page = _open_modify(board, browser)
    assert _wait(lambda: page.inner_text(SAID) == gone)
    page.fill(TEXT, "Every page is short.")
    page.click("button[data-act='review']")
    assert _wait(lambda: page.inner_text("#err") == gone)
    assert _flow(board) == had
    page.select_option(BRANCH, "main")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)


def test_a_folder_that_is_no_repository_any_more_has_no_branch(
    board, browser, tmp_path
):
    folder = (tmp_path / "project").resolve()
    folder.mkdir()
    _setup(board)
    flow = board.cfg.flows_root / "t" / "flow.json"
    goal = {**GOAL, "folder": str(folder)}
    flow.write_text(json.dumps({**FLOW, "goal": {**goal, "branch": "main"}}))
    page = _open_modify(board, browser)
    assert _wait(lambda: page.inner_text(SAID) == FOLDER_SAID)
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board)["goal"] == goal)


ADDED = "goal added (home · m (thinking off), 2 per Start, starts from an empty room)"


def test_modify_adds_and_removes_the_goal(board, browser):
    _setup(board)
    page = _open_modify(board, browser)
    page.fill(TEXT, GOAL["text"])
    page.fill(TASKS, "2")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = page.inner_text("#confirm")
    assert ADDED in said
    assert "No room needs to restart." in said
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == {**FLOW, "goal": {**GOAL, "tasks": 2}})
    page = _open_modify(board, browser)
    page.fill(TEXT, "")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    assert "goal removed" in page.inner_text("#confirm")
    page.click("button[data-act='save']")
    assert _wait(lambda: "goal" not in _flow(board))


def test_the_goal_text_folds(browser):
    """흐름 화면의 목표 글 — 세 줄까지, 누르면 전부."""
    lines = "\n".join(f"line {n}" for n in range(8))
    page = browser.new_page()
    page.set_content(look.page("t", "t", serve.goal_text({"goal_text": lines}), ""))
    tall = lambda: page.evaluate("document.querySelector('.clip').offsetHeight")
    folded = tall()
    assert page.inner_text(".more") == "Show all"
    page.click(".goal summary")
    assert page.inner_text(".more") == "Show less"
    assert tall() > 2 * folded
    page.click(".goal summary")
    assert tall() == folded
    page.close()


def test_zero_tasks_is_saved_and_an_emptied_number_refused(board, browser):
    _setup(board)
    page = _open_modify(board, browser)
    page.fill(TEXT, GOAL["text"])
    page.fill(TASKS, "")
    page.click("button[data-act='review']")
    said = "The goal's tasks per Start is a whole number from 0."
    assert _wait(lambda: said in page.inner_text("body"))
    assert page.locator("button[data-act='save']").count() == 0
    page.fill(TASKS, "0")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == {**FLOW, "goal": {**GOAL, "tasks": 0}})
    page = _open_modify(board, browser)
    assert page.input_value(TASKS) == "0"
