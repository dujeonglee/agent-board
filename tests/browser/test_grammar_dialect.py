"""admin 의 모델 화면과 문법 (v1.63.0) — 방언에 문법이 없으면 ``supports_grammar`` 는 쓰이지 않는다.

모델 목록 프로브는 닫힌 포트(127.0.0.1:9)로 가 실패한다 — 표는 등록된 것만 보인다.
"""

from __future__ import annotations

import json

import pytest

NOTE = "Not used with native_fc — the server parses tool calls"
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


def test_a_dialect_without_grammar_dims_the_field_and_keeps_its_value(board, browser):
    page = _open_admin(
        board, browser, {"m": {"dialect": "json_fc", "supports_grammar": True}}
    )
    note = page.locator("#ef-grammar-note")
    cell = page.locator("#models-body tr td").nth(5)
    try:
        assert cell.inner_text() == "✓"
        _edit(page, "m")
        assert not page.evaluate(DIM) and note.is_hidden()

        page.select_option("#ef-wire", "native_fc")
        assert page.evaluate(DIM)
        assert note.inner_text() == NOTE
        assert page.locator("#ef-grammar").input_value() == "true"

        page.select_option("#ef-wire", "json_fc")  # 되돌리면 다시 쓰이는 값이다
        assert not page.evaluate(DIM) and note.is_hidden()

        page.select_option("#ef-wire", "native_fc")
        page.click("#entry-save")
        page.wait_for_function(
            "document.querySelectorAll('#models-body tr td')[5].textContent === '–'"
        )
        assert cell.get_attribute("title") == NOTE
        saved = json.loads(board.cfg.models_json.read_text())
        entry = saved["endpoints"]["home"]["models"]["m"]
        assert (entry["dialect"], entry["supports_grammar"]) == ("native_fc", True)

        _edit(page, "m")  # 열 때부터 흐리다
        assert page.evaluate(DIM) and note.inner_text() == NOTE
    finally:
        page.close()


def test_a_model_without_a_dialect_keeps_its_grammar_value(board, browser):
    """바인딩이 없는 모델은 아직 방언이 없다 — 문법이 있다고도 없다고도 하지 않는다."""
    page = _open_admin(board, browser, {"m": {"supports_grammar": True}})
    try:
        assert page.locator("#models-body tr td").nth(5).inner_text() == "✓"
        _edit(page, "m")
        assert not page.evaluate(DIM)
        assert page.locator("#ef-grammar-note").is_hidden()
    finally:
        page.close()
