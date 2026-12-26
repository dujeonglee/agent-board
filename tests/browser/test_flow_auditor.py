"""흐름의 감사 모델(v1.70.0) — 실 브라우저. 새 흐름과 Modify 에서 고르고, 시작 화면이 감사의 보고 글을 보인다."""

from __future__ import annotations

import json

from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _start_screen, _wait, _yours
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

HOME = {"endpoint": "home", "model": "m", "thinking": "off"}


def test_the_draft_saves_an_auditor_only_when_one_is_chosen(board, browser):
    page = _open_draft(board, browser)
    auditor, thinking = "select[data-auditor]", "input[data-auditor-think]"
    assert page.locator(f"{auditor} option").all_inner_texts() == [
        "No auditor",
        "home · m",
    ]
    assert page.locator(thinking).is_disabled()
    assert "auditor" not in _saved(board)
    page.select_option(auditor, label="home · m")
    assert _wait(lambda: _saved(board).get("auditor") == HOME)
    page.check(thinking)
    assert _wait(lambda: _saved(board)["auditor"]["thinking"] == "on")
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.locator(f"{auditor} option:checked").inner_text() == "home · m"
    assert page.locator(thinking).is_checked()
    page.select_option(auditor, label="No auditor")
    assert _wait(lambda: "auditor" not in _saved(board))


def test_modify_adds_and_removes_the_auditor(board, browser):
    _setup(board)
    page = _open_modify(board, browser)
    page.fill("textarea[data-f='rules']", "Be kind.")
    page.select_option("select[data-auditor]", label="home · m")
    page.check("input[data-auditor-think]")
    assert page.input_value("textarea[data-f='rules']") == "Be kind."
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = page.inner_text("#confirm")
    assert "auditor none → home · m (thinking on)" in said
    assert "No room needs to restart." in said
    page.click("button[data-act='save']")
    want = {**FLOW, "rules": "Be kind.", "auditor": {**HOME, "thinking": "on"}}
    assert _wait(lambda: _flow(board) == want)
    page = _open_modify(board, browser)
    page.select_option("select[data-auditor]", label="No auditor")
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    said = page.inner_text("#confirm")
    assert "auditor home · m (thinking on) → none" in said
    page.click("button[data-act='save']")
    assert _wait(lambda: "auditor" not in _flow(board))


def test_the_start_screen_shows_the_audit_report_as_text(board, browser):
    steps = [
        {
            "name": "write",
            "by": "model",
            "models": [{"thinking": "off"}],
            "prompt": "Write.",
            "to": [],
            "why": "<b>Too long</b> in #1.",
        },
        {"name": "you", "by": "human", "to": []},
    ]
    report = "## What the records show\n<img src=x onerror=\"document.title='bad'\">"
    preset = {"description": "Proposed by AI: shorter.", "audit": report, "rules": ""}
    _yours(board, "t-audit", json.dumps({**preset, "steps": steps}))
    page = _start_screen(board, browser)
    assert page.locator(".preset details").count() == 1  # 딸려 온 것에는 없다
    row = page.locator(".preset", has_text="t-audit")
    row.locator("summary").click()
    said = row.locator("details").inner_text()
    assert report in said and "Why the steps changed" in said
    assert "write: <b>Too long</b> in #1." in said
    assert row.locator("details img").count() == 0 and page.title() != "bad"
    row.locator("button[data-act='preset']").click()
    page.wait_for_selector("#draft .step", timeout=8000)
    assert _wait(lambda: _saved(board)["name"] == "t-audit")
    assert "why" not in _saved(board)["steps"][0]
