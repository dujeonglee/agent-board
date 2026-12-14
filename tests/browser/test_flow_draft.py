"""흐름의 초안 화면 (v1.58.0) — 실 브라우저.

초안 화면(`/flows/new`)이 시안의 newflow 처럼 그리고, 고친 것을 통째로 저장하는지(저장된 파일 = 화면),
그림과 검사 줄이 저장의 답으로 바뀌는지, 보드 목록의 `+ New flow`·초안 줄(Open·Discard)을 본다.
서버·모델은 BoardStack 의 것(`home · m` 하나)."""

from __future__ import annotations

import json
import sys
import time


def _saved(board) -> dict:
    return json.loads((board.cfg.flows_root / ".draft" / "flow.json").read_text())


def _wait(cond, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if cond():
                return True
        except (OSError, ValueError):
            pass
        time.sleep(0.05)
    return False


def _open(board, browser):
    page = browser.new_context().new_page()
    page.goto(board.url + "flows/new", wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    return page


def test_a_new_draft_starts_with_a_model_step_and_your_step(board, browser):
    page = _open(board, browser)
    assert _wait(lambda: len(_saved(board)["steps"]) == 2)
    assert _saved(board) == {
        "name": "",
        "rules": "",
        "writer": {"endpoint": "home", "model": "m", "thinking": "off"},
        "steps": [
            {
                "name": "",
                "by": "model",
                "endpoint": "home",
                "model": "m",
                "thinking": "off",
                "prompt": "",
                "to": [],
            },
            {"name": "decide", "by": "human", "to": []},
        ],
    }
    assert (
        page.locator(".step").nth(1).locator(".chip.you").inner_text()
        == "You · always last"
    )
    assert page.locator("#check").inner_text() == "Name the flow."
    # 프롬프트를 쓰는 모델 — Name 옆, 기본은 보드의 기본 서버·기본 모델
    assert page.locator("select[data-writer] option").all_inner_texts() == ["home · m"]
    page.check("input[data-writer-think]")
    assert _wait(lambda: _saved(board)["writer"]["thinking"] == "on")
    assert page.locator("#create").is_disabled()
    assert page.locator(".step").first.locator("select option").all_inner_texts() == [
        "home · m"
    ]


def test_typing_saves_the_whole_draft_and_the_check_follows(board, browser):
    page = _open(board, browser)
    page.fill("input[data-f='name']", "write-up")
    page.fill("input[data-s='0'][data-k='name']", "draft")
    page.fill("textarea[data-s='0'][data-k='prompt']", "Write a one-page draft.")
    assert _wait(
        lambda: page.locator("#check").inner_text().startswith("Ready to create.")
    ), page.locator("#check").inner_text()
    assert not page.locator("#create").is_disabled()
    saved = _saved(board)
    assert (saved["name"], saved["steps"][0]["name"], saved["steps"][0]["prompt"]) == (
        "write-up",
        "draft",
        "Write a one-page draft.",
    )
    assert page.locator("#pic rect").count() == 2


def test_add_move_and_remove_steps_keep_the_picture_and_the_file_in_step(
    board, browser
):
    page = _open(board, browser)
    page.fill("input[data-f='name']", "write-up")
    page.fill("input[data-s='0'][data-k='name']", "research")
    page.fill("textarea[data-s='0'][data-k='prompt']", "Collect facts.")
    page.click("button[data-act='add']")
    page.fill("input[data-s='1'][data-k='name']", "critique")
    page.locator("input[data-s='1'][data-k='name']").dispatch_event("change")
    page.fill("textarea[data-s='1'][data-k='prompt']", "Check it.")
    page.locator("input[data-s='1'][data-k='name']").blur()
    # critique 는 research 로 되돌리거나 decide 로 보낸다
    page.check("input[data-to='1'][value='research']")
    page.check("input[data-to='1'][value='decide']")
    assert _wait(lambda: _saved(board)["steps"][1]["to"] == ["research", "decide"])
    assert page.locator("#pic rect").count() == 3
    assert _wait(
        lambda: page.locator("#pic path[stroke-dasharray]").count() == 1
    )  # 뒤로 하나
    # 새 단계는 위 단계의 서버·모델·사고를 물려받는다
    page.check("input[data-think='1']")
    page.click("button[data-act='add']")
    assert _wait(lambda: len(_saved(board)["steps"]) == 4)
    assert _saved(board)["steps"][2]["thinking"] == "on"
    # 옮기기: 2 번째(critique)를 위로 → research 를 첫 자리에서 밀어낸다
    page.click("button[data-mv='1'][data-d='-1']")
    assert _wait(
        lambda: (
            [s["name"] for s in _saved(board)["steps"]][:2] == ["critique", "research"]
        )
    )
    # 지우기: research 를 지우면 critique 의 갈 곳에서도 빠진다
    page.click("button[data-rm='1']")
    assert _wait(lambda: _saved(board)["steps"][0]["to"] == ["decide"])
    assert page.locator("#pic rect").count() == len(_saved(board)["steps"])


def test_a_step_done_by_you_has_no_model_and_the_first_step_cannot_be_you(
    board, browser
):
    page = _open(board, browser)
    page.click("button[data-act='add']")
    assert page.locator("button[data-who='0'][data-v='human']").is_disabled()
    page.click("button[data-who='1'][data-v='human']")
    assert _wait(lambda: _saved(board)["steps"][1]["by"] == "human")
    assert set(_saved(board)["steps"][1]) == {"name", "by", "to"}
    assert page.locator(".step").nth(1).locator("select").count() == 0


def test_the_board_row_opens_and_discards_the_draft(board, browser):
    page = browser.new_context().new_page()
    page.goto(board.url, wait_until="load")
    assert page.locator(".flow.draft").count() == 0
    _open(board, browser)  # 초안이 생긴다
    assert _wait(lambda: _saved(board))
    page.reload(wait_until="load")
    page.wait_for_selector(".flow.draft", timeout=8000)
    row = page.locator(".flow.draft")
    assert row.locator(".flow-name").inner_text() == "(unnamed flow)"
    assert row.locator(".flow-sub").inner_text() == "Name the flow."
    assert page.locator("#new-flow").inner_text() == "+ New flow"
    row.locator(".flow-discard").click()
    assert _wait(lambda: page.locator(".flow.draft").count() == 0)
    assert not (board.cfg.flows_root / ".draft").exists()


def test_write_the_prompt_fills_the_box_and_undo_takes_it_back(
    board, browser, tmp_path
):
    cli = tmp_path / "fake-agent-cli"  # 질의를 받아 정한 답을 --result-file 에 쓴다
    cli.write_text(
        f"#!{sys.executable}\nimport sys, time\nargs = sys.argv[1:]\ntime.sleep(0.5)\n"
        "open(args[args.index('--result-file') + 1], 'w').write('You draft the page.')\n"
    )
    cli.chmod(0o755)
    board.cfg.agent_cli_bin = str(cli)
    page = _open(board, browser)
    gen = page.locator("button[data-gen='0']")
    assert gen.is_disabled()  # 칸이 비면 꺼짐
    page.fill("textarea[data-s='0'][data-k='prompt']", "draft a page")
    assert not gen.is_disabled()
    gen.click()
    page.wait_for_selector("button:has-text('Writing…')", timeout=3000)
    assert _wait(
        lambda: (
            page.input_value("textarea[data-s='0'][data-k='prompt']")
            == "You draft the page."
        )
    )
    assert _wait(lambda: _saved(board)["steps"][0]["prompt"] == "You draft the page.")
    page.click("button[data-undo='0']")
    assert page.input_value("textarea[data-s='0'][data-k='prompt']") == "draft a page"
    assert page.locator("button[data-undo='0']").count() == 0  # 한 번
    assert _wait(lambda: _saved(board)["steps"][0]["prompt"] == "draft a page")


def test_a_failed_write_keeps_the_text_and_says_why(board, browser, tmp_path):
    cli = tmp_path / "fake-agent-cli"
    cli.write_text(
        f"#!{sys.executable}\nimport sys\nprint('boom', file=sys.stderr)\nsys.exit(1)\n"
    )
    cli.chmod(0o755)
    board.cfg.agent_cli_bin = str(cli)
    page = _open(board, browser)
    page.fill("textarea[data-s='0'][data-k='prompt']", "draft a page")
    page.click("button[data-gen='0']")
    page.wait_for_selector(".step .err", timeout=8000)
    assert page.locator(".step .err").inner_text() == (
        "The model gave no prompt (agent-cli exit 1): boom"
    )
    assert page.input_value("textarea[data-s='0'][data-k='prompt']") == "draft a page"
    assert page.locator("button[data-undo='0']").count() == 0


def test_create_makes_the_flow_and_opens_its_screen(board, browser):
    page = _open(board, browser)
    page.fill("input[data-f='name']", "write-up")
    page.fill("input[data-s='0'][data-k='name']", "draft")
    page.fill("textarea[data-s='0'][data-k='prompt']", "Write a one-page draft.")
    assert _wait(lambda: not page.locator("#create").is_disabled())
    page.click("#create")
    # 흐름 화면 자체는 인스턴스가 그린다(BoardStack 은 흐름에 줄 보드 주소가 없어 띄우지 않는다) — 길까지만 본다
    page.wait_for_url("**/f/write-up/", timeout=8000)
    made = board.cfg.flows_root / "write-up" / "flow.json"
    assert (
        json.loads(made.read_text())["steps"][0]["prompt"] == "Write a one-page draft."
    )
    assert not (board.cfg.flows_root / ".draft").exists()
