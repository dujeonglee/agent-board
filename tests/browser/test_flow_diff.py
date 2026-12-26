"""방이 바꾼 파일 보기(v1.68.0) — 실 브라우저. 보드가 흐름 인스턴스를 실제로 띄우고 `/f/<이름>/` 로 넘긴다. 흐름은 멈춰 있어
방은 시험이 심는다."""

from __future__ import annotations

import shutil

from test_flow_files import flow  # noqa: F401


def test_from_the_task_to_the_lines_of_one_file(board, browser, flow):  # noqa: F811
    source = board.seed_post("My project")
    ws = board.cfg.workspace_for(source)
    (ws / "src").mkdir()
    (ws / "src" / "a b.txt").write_text("one\ntwo\n")
    (ws / "same.txt").write_text("same")
    page = browser.new_context().new_page()
    page.goto(flow, wait_until="load")
    page.select_option("select[name=from]", label="My project")
    page.fill("textarea[name=task]", "# Fix it")
    page.click("text=Add task")
    where = {"name": "t", "step": "build", "entrant": "A", "case": 1, "since": 0}
    room = board.cfg.workspace_for(board.seed_post("t #1 build", flow=where))
    shutil.copytree(
        ws, room, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".agent-cli")
    )
    (room / "src" / "a b.txt").write_text("one\n<b>2</b>\n")
    page.click("text=#1 Fix it")
    page.click("text=changed files")
    assert page.inner_text("h1") == "build — 1 file changed"
    assert page.inner_text("table.changes").split() == [
        *("modified", "src/a", "b.txt", "+1", "−1")
    ]
    page.click("text=src/a b.txt")
    assert page.locator(".diff .del").all_inner_texts() == ["-two"]
    assert page.locator(".diff .add").all_inner_texts() == ["+<b>2</b>"]
    # 줄마다 한 줄이고, 더한 줄과 뺀 줄의 바탕이 다르다
    tops = page.eval_on_selector_all(
        ".diff span", "s => s.map(x => x.getBoundingClientRect().top)"
    )
    assert len(tops) == 4 and tops == sorted(set(tops))
    colors = page.eval_on_selector_all(
        ".diff .add, .diff .del",
        "s => s.map(x => getComputedStyle(x).backgroundColor)",
    )
    assert len(set(colors)) == 2
    page.click("text=All changed files of build")
    page.click("text=Task 1")
    assert page.inner_text("h1") == "Task 1"
