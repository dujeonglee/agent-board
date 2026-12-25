"""admin 의 모델 화면과 문법 (v1.63.0) — 방언에 문법이 없으면 ``supports_grammar`` 는 쓰이지 않는다.

모델 목록 프로브는 닫힌 포트(127.0.0.1:9)로 가 실패한다 — 표는 등록된 것만 보인다.
"""

from __future__ import annotations

import json

import pytest

DIM = "() => getComputedStyle(document.querySelector('#ef-grammar')).opacity !== '1'"


@pytest.fixture(autouse=True)
def _dialects(monkeypatch):
    """문법이 없는 방언은 native_fc 하나 — 설치된 agent-cli 가 아직 말하지 못하는 버전이어도 같다."""
    dialects = pytest.importorskip("agent_cli.dialects")
    monkeypatch.setattr(
        dialects, "has_grammar", lambda name: name != "native_fc", raising=False
    )


def _open_admin(board, browser, models):
    board.cfg.models_json.write_text(
        json.dumps({"endpoints": {"home": {"models": models}}})
    )
    page = browser.new_page()
    page.goto(board.url + "admin")
    page.wait_for_selector("#models-body tr")
    return page


def _edit(page, model):
    page.locator("#models-body tr", has_text=model).locator(
        "button", has_text="✎"
    ).click()


def test_the_form_and_the_table_say_nothing_about_an_unused_grammar(board, browser):
    page = _open_admin(
        board, browser, {"m": {"dialect": "native_fc", "supports_grammar": True}}
    )
    try:
        assert page.locator("#models-body tr td").nth(5).inner_text() == "✓"
        _edit(page, "m")
        assert not page.evaluate(DIM)
        assert "Not used with" not in page.locator("#entry-dlg").inner_text()
    finally:
        page.close()
