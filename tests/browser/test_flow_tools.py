"""단계마다 꺼 두는 도구(v1.76.0) — 실 브라우저. 새 흐름과 Modify 의 `Tools off`, 카드의 칩."""

from __future__ import annotations

import json

import pytest
from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _start_screen, _wait, _yours
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

from agent_board import knobs_spec

ROW = {
    "name": "tools_off",
    "label": "Tools",
    "help": "",
    "flag": "--tools-off",
    "kind": "list",
    "choices": ["read_file", "edit_file", "write_file", "shell", "ask", "agent"],
    "choice_groups": {
        "Files": ["read_file", "edit_file", "write_file"],
        "Commands": ["shell"],
        "People and agents": ["ask", "agent"],
        "Always on": ["reply", "complete"],
    },
    "default": "",
    "ui": {"icon": "🧰"},
}
EDIT = "button[data-open-tools]"
STILL = "With shell on, this room can still change files by commands."


@pytest.fixture
def table(monkeypatch) -> None:
    spec = (*knobs_spec.load(""), ROW)
    monkeypatch.setattr(knobs_spec, "load", lambda _bin: spec)


def _box(name: str) -> str:
    return f"input[data-tool='{name}']"


def _off(board, i=0):
    return _saved(board)["steps"][i].get("tools_off")


def test_a_new_step_starts_with_ask_off(table, board, browser):
    page = _open_draft(board, browser)
    step = page.locator(".step").first
    assert "Tools off: ask" in step.inner_text()
    assert page.locator(EDIT).count() == 1  # 사람의 단계에는 없다
    assert page.locator("input[data-tool]").count() == 0  # 접혀 있다
    page.click(EDIT)
    titles = page.locator("[data-tools] b").all_inner_texts()
    assert titles == ["Files", "Commands", "People and agents"]
    assert page.locator("input[data-tool]").count() == 6
    assert not page.locator(_box("ask")).is_checked()
    assert "With ask off, a room does not ask you;" in step.inner_text()
    shell = page.locator(_box("shell"))
    assert shell.is_checked() and shell.is_disabled()
    assert "needed to send the task on" in step.inner_text()
    assert STILL not in step.inner_text()
    page.uncheck(_box("edit_file"))  # 펼친 채로 남는다
    assert _wait(lambda: _off(board) == ["ask", "edit_file"])
    assert STILL in step.inner_text()
    page.check(_box("ask"))
    page.check(_box("edit_file"))
    assert _wait(lambda: _off(board) is None)
    assert "Tools off: none" in step.inner_text()
    page.click(EDIT)
    assert page.locator("input[data-tool]").count() == 0


def test_added_and_turned_steps_start_with_ask_off_too(table, board, browser):
    page = _open_draft(board, browser)
    page.click(EDIT)
    page.uncheck(_box("agent"))
    page.click("button[data-act='add']")
    assert _wait(lambda: _off(board, 1) == ["ask"])  # 위 단계의 것을 물려받지 않는다
    assert _off(board) == ["ask", "agent"]
    page.click("button[data-who='1'][data-v='human']")
    assert _wait(lambda: _saved(board)["steps"][1]["by"] == "human")
    assert _off(board, 1) is None
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    page.click("button[data-who='1'][data-v='model']")
    assert _wait(lambda: _off(board, 1) == ["ask"])


def test_a_preset_brings_its_tools_off(table, board, browser):
    step = {"by": "model", "models": [{}], "prompt": "Write.", "to": []}
    steps = [
        {**step, "name": "a", "tools_off": ["edit_file", "mcp__db__query"]},
        {**step, "name": "b"},
        {"name": "you", "by": "human", "to": []},
    ]
    _yours(board, "mine", json.dumps({"steps": steps}))
    page = _start_screen(board, browser)
    page.locator(".preset", has_text="mine").locator("button").first.click()
    page.wait_for_selector("#draft .step", timeout=8000)
    assert _wait(lambda: _off(board) == ["edit_file", "mcp__db__query"])
    assert _off(board, 1) is None  # 적지 않은 단계는 모두 켜짐
    # 표가 모르는 이름도 보이고 켤 수 있다
    page.locator(EDIT).first.click()
    assert page.locator("[data-tools] b").last.inner_text() == "Other"
    page.click(_box("mcp__db__query"))  # 켜면 정의에도 칸에도 없다
    assert _wait(lambda: _off(board) == ["edit_file"])


def test_without_the_tool_list_the_step_says_why(board, browser):
    page = _open_draft(board, browser)
    assert page.locator(EDIT).is_disabled()
    text = page.locator(".step").first.inner_text()
    assert "Tools off: ask" in text
    assert "The tool list needs agent-cli 10.197.0 or newer." in text


def test_modify_shows_and_saves_the_tools(table, board, browser):
    _setup(board)
    page = _open_modify(board, browser)
    assert "Tools off: none" in page.locator(".step").first.inner_text()
    page.click(EDIT)
    page.uncheck(_box("write_file"))
    page.uncheck(_box("ask"))
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = page.inner_text("#confirm")
    assert "write: tools off none → ask, write_file" in said and "#1 write" in said
    page.check(_box("write_file"))  # 확인이 낡았다
    assert page.inner_text("#confirm") == ""
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    page.click("button[data-act='save']")
    want = json.loads(json.dumps(FLOW))
    want["steps"][0]["tools_off"] = ["ask"]
    assert _wait(lambda: _flow(board) == want)
    page = _open_modify(board, browser)
    page.click(EDIT)
    page.check(_box("ask"))
    page.uncheck(_box("ask"))
    page.click("button[data-act='review']")
    assert page.inner_text("#err") == "Nothing has changed."


def test_a_card_counts_the_tools_that_are_off(table, board, browser):
    knobs = {"model": "m", "tools_off": "ask,edit_file"}
    board.seed_post(topic="two off", knobs=knobs, live_knobs=knobs)
    board.seed_post(topic="all on", live_knobs={"model": "m", "tools_off": ""})
    page = browser.new_context().new_page()
    page.goto(board.url, wait_until="load")
    page.wait_for_selector(".knob-chip", timeout=8000)
    chips = page.locator(".knob-chip", has_text="🧰")
    assert chips.all_inner_texts() == ["🧰 2 off"]
    assert chips.first.get_attribute("title") == "Tools: ask, edit_file off"
    text = page.locator(".knob-panel").all_text_contents()
    assert sorted("none off" in t for t in text) == [False, True]
    assert sum("off: ask, edit_file" in t for t in text) == 1
