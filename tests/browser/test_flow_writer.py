"""써 주기(v1.81.0) — 실 브라우저. 목표와 모델 단계의 글을 `Prompt writer` 가 다시 쓴다: 새 흐름 화면과 Modify 화면."""

from __future__ import annotations

import json
import sys

import pytest
from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _wait
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

pytestmark = pytest.mark.usefixtures("side_spec")

GOAL, PROMPT = "textarea[data-goal='text']", "textarea[data-s='0'][data-k='prompt']"
BOXES = [(GOAL, "goal", "goal"), (PROMPT, "0", "prompt")]


@pytest.fixture
def asked(board, tmp_path):
    """가짜 agent-cli — 질의가 말한 파일에 답을 쓴다 → 받은 인자를 읽는 함수."""
    cli, seen = tmp_path / "fake-agent-cli", tmp_path / "args.json"
    cli.write_text(
        f"#!{sys.executable}\nimport json, sys, time\n"
        f"open({str(seen)!r}, 'w').write(json.dumps(sys.argv[1:]))\ntime.sleep(0.5)\n"
        "name = 'goal' if 'file `goal.md`' in sys.argv[-1] else 'prompt'\n"
        "open(name + '.md', 'w').write('The full ' + name + '.')\n"
    )
    cli.chmod(0o755)
    board.cfg.agent_cli_bin = str(cli)
    return lambda: json.loads(seen.read_text())


def _writes(page, box: str, target: str, what: str) -> None:
    """한 줄을 적고 누른다 → 다 쓴 글이 칸에 있다."""
    gen = page.locator(f"button[data-gen='{target}']")
    page.fill(box, "")
    assert gen.is_disabled()
    page.fill(box, "a line")
    assert gen.inner_text() == f"Write the {what} from this"
    gen.click()
    page.wait_for_selector("button:has-text('Writing…')", timeout=3000)
    assert _wait(lambda: page.input_value(box) == f"The full {what}.")


def test_the_goal_of_a_new_flow(board, browser, asked):
    page = _open_draft(board, browser)
    hint = (
        "Write the goal in a line or two; the prompt writer turns it into a full goal "
        "you can edit."
    )
    assert page.locator(f"text={hint}").count() == 1
    _writes(page, *BOXES[0])
    assert _wait(lambda: _saved(board)["goal"]["text"] == "The full goal.")
    page.click("button[data-undo='goal']")
    assert page.input_value(GOAL) == "a line"
    assert page.locator("button[data-undo='goal']").count() == 0
    assert _wait(lambda: _saved(board)["goal"]["text"] == "a line")


def test_a_goal_cleared_while_it_is_written_keeps_its_other_boxes(
    board, browser, asked
):
    page = _open_draft(board, browser)
    page.fill(GOAL, "a line")
    page.fill("input[data-goal='tasks']", "3")
    page.click("button[data-gen='goal']")
    page.wait_for_selector("button:has-text('Writing…')", timeout=3000)
    page.fill(GOAL, "")
    assert _wait(lambda: page.input_value(GOAL) == "The full goal.")
    assert _wait(lambda: _saved(board).get("goal", {}).get("tasks") == 3)


@pytest.mark.parametrize("box,target,what", BOXES)
def test_modify_writes_too(board, browser, asked, box, target, what):
    """쓰는 모델은 저장되지 않고, 쓴 글은 확인에 나온다."""
    _setup(board)
    page = _open_modify(board, browser)
    assert page.locator("button[data-gen]").count() == 2  # 사람 단계에는 없다
    page.check("input[data-writer-think]")
    _writes(page, box, target, what)
    args = asked()
    assert args[1:7] == ["--endpoint", "home", "--model", "m", "--thinking", "on"]
    page.click(f"button[data-undo='{target}']")
    assert page.input_value(box) == "a line"
    _writes(page, box, target, what)
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = "goal added (" if what == "goal" else "write: prompt edited"
    items = page.locator("#confirm > .decide > ul > li").all_inner_texts()
    assert len(items) == 1 and items[0].startswith(said)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) != FLOW)
    made = _flow(board)
    assert set(made) == {*FLOW, *(["goal"] if what == "goal" else [])}
    text = made["goal"]["text"] if what == "goal" else made["steps"][0]["prompt"]
    assert text == f"The full {what}."


def test_a_failed_goal_says_why(board, browser, asked):
    _setup(board)
    board.cfg.agent_cli_bin = "/nowhere/agent-cli"
    page = _open_modify(board, browser)
    page.fill(GOAL, "a line")
    page.click("button[data-gen='goal']")
    page.wait_for_selector(".btns .err:has-text('The model gave no goal: ')")
    assert page.input_value(GOAL) == "a line"
    assert page.locator("button[data-undo='goal']").count() == 0
