"""새 일을 글에서 시작하기(v1.67.0) — 실 브라우저. 보드가 흐름 인스턴스를 실제로 띄우고 `/f/<이름>/` 로 넘긴다. 흐름은 멈춰
있어 방은 만들지 않는다."""

from __future__ import annotations

import json
import time

import pytest

from agent_board import osdep

FLOW = {
    "name": "t",
    "steps": [
        {
            "name": "build",
            "by": "model",
            "models": [{"endpoint": "home", "model": "m", "thinking": "off"}],
            "prompt": "Build it.",
            "to": [],
        },
        {"name": "you", "by": "human", "to": []},
    ],
}
NOTHING = (
    "Rooms start with STEP.md only. Use this when the task is text, "
    "or when the steps fetch the files themselves."
)


@pytest.fixture
def flow(board):
    """흐름 `t` — 끝나면 보드가 띄운 그 인스턴스를 내린다."""
    board.cfg.self_url = board.url.rstrip("/")
    folder = board.cfg.flows_root / "t"
    folder.mkdir(parents=True)
    (folder / "flow.json").write_text(json.dumps(FLOW))
    yield f"{board.url}f/t/"
    marker = folder / "serve.json"
    if marker.is_file():
        osdep.terminate(json.loads(marker.read_text())["pid"])
        end = time.time() + 10
        while marker.is_file() and time.time() < end:
            time.sleep(0.05)
        assert not marker.is_file()


def test_choosing_a_post_says_how_much_is_copied(board, browser, flow):
    post = board.seed_post("My project")
    ws = board.cfg.workspace_for(post)
    (ws / "src").mkdir()
    (ws / "src" / "big.bin").write_bytes(b"\0" * (3 * 1024 * 1024))
    (ws / "a.txt").write_text("a")
    page = browser.new_context().new_page()
    page.goto(flow, wait_until="load")
    choice, line = page.locator("select[name=from]"), page.locator("#from-size")
    assert choice.locator("option").all_inner_texts() == [
        "Nothing — rooms start empty",
        "My project",
        "A folder on this computer…",
    ]
    assert line.inner_text() == NOTHING
    choice.select_option(label="My project")
    said = "2 files, 3.0 MB. Each step's room starts from a copy. The post itself is not changed."
    page.wait_for_function(
        "t => document.getElementById('from-size').textContent === t", arg=said
    )
    # 고른 동안에는 5 초마다의 다시 그리기를 건너뛴다 — 고른 것이 사라지지 않는다
    page.evaluate("window.same = true")
    page.wait_for_timeout(6000)
    assert page.evaluate("window.same") is True
    choice.select_option(label="Nothing — rooms start empty")
    assert line.inner_text() == NOTHING
    choice.select_option(label="My project")
    page.fill("textarea[name=task]", "# Fix it")
    page.click("text=Add task")
    page.click("text=#1 Fix it")
    page.wait_for_selector("text=Started from: My project")
