"""흐름의 목표(v1.80.0) — 실 브라우저. 새 흐름과 Modify 의 `Goal` 칸."""

from __future__ import annotations

import subprocess

from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _wait
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

TEXT, TASKS = "textarea[data-goal='text']", "input[data-goal='tasks']"
FOLDER, SAID = "input[data-goal='folder']", "#goal-folder"
GOAL = {"text": "Every page is true.", "endpoint": "home", "model": "m"}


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
    want = {**GOAL, "tasks": 3, "folder": str(folder), "how": "copy"}
    assert _wait(lambda: _saved(board)["goal"] == want)
    assert _wait(lambda: page.inner_text(SAID) == f"1 file in {folder}.")
    assert page.locator("#goal-how").is_hidden()  # git 저장소가 아니다
    page.fill(FOLDER, str(folder / "gone"))
    assert _wait(lambda: "There is no folder at" in page.inner_text(SAID))
    page.fill(FOLDER, "")
    assert _wait(lambda: _saved(board)["goal"] == {**GOAL, "tasks": 3})
    page.fill(TEXT, "")
    assert _wait(lambda: "goal" not in _saved(board))
    page.fill(TEXT, "Again.")  # 나머지 칸의 값에서 이어 간다
    assert _wait(lambda: _saved(board).get("goal", {}).get("tasks") == 3)


def test_a_repository_can_be_shared(board, browser, tmp_path):
    folder = (tmp_path / "project").resolve()
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    page = _open_draft(board, browser)
    page.fill(TEXT, GOAL["text"])
    page.fill(FOLDER, str(folder))
    page.wait_for_selector("#goal-how", state="visible", timeout=8000)
    page.check("input[data-goal-how][value='share']")
    assert _wait(lambda: _saved(board)["goal"]["how"] == "share")
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.locator("input[data-goal-how][value='share']").is_checked()
    assert page.input_value(FOLDER) == str(folder)


def test_modify_adds_and_removes_the_goal(board, browser):
    _setup(board)
    page = _open_modify(board, browser)
    page.fill(TEXT, GOAL["text"])
    page.fill(TASKS, "2")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = page.inner_text("#confirm")
    assert "goal added (home · m, 2 per Start, folder none)" in said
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
