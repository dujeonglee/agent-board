"""흐름의 방이 물을 수 있는가(v1.72.0) — 실 브라우저. 새 흐름과 Modify 의 체크박스."""

from __future__ import annotations

import json

from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _start_screen, _wait, _yours
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

ASK = "input[data-ask]"


def test_the_draft_has_ask_only_when_it_is_checked(board, browser):
    page = _open_draft(board, browser)
    assert not page.locator(ASK).is_checked()
    assert page.locator("label", has=page.locator(ASK)).inner_text() == (
        "Rooms may ask you questions"
    )
    said = "Off: a room cannot ask you; it picks a reasonable default, goes on, and says what it assumed."
    assert said in page.inner_text("#draft")
    assert "ask" not in _saved(board)
    page.check(ASK)
    assert _wait(lambda: _saved(board).get("ask") is True)
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.locator(ASK).is_checked()
    page.uncheck(ASK)
    assert _wait(lambda: "ask" not in _saved(board))


def test_a_preset_brings_its_ask(board, browser):
    steps = [
        {"name": "write", "by": "model", "models": [{}], "prompt": "Write.", "to": []},
        {"name": "you", "by": "human", "to": []},
    ]
    _yours(board, "asks", json.dumps({"ask": True, "steps": steps}))
    page = _start_screen(board, browser)
    page.locator(".preset", has_text="asks").locator("button").first.click()
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.locator(ASK).is_checked()
    assert _wait(lambda: _saved(board).get("ask") is True)


def test_modify_turns_ask_on_and_off(board, browser):
    _setup(board)
    page = _open_modify(board, browser)
    assert not page.locator(ASK).is_checked()
    page.check(ASK)
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = page.inner_text("#confirm")
    assert "rooms may ask you off → on" in said and "#1 write" in said
    page.uncheck(ASK)  # 확인이 낡았다
    assert page.inner_text("#confirm") == ""
    page.check(ASK)
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == {**FLOW, "ask": True})
    page = _open_modify(board, browser)
    page.uncheck(ASK)
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    assert "rooms may ask you on → off" in page.inner_text("#confirm")
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == FLOW)
