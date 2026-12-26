"""서버마다 동시에 일하는 방의 수(v1.75.0) — 실 브라우저. 새 흐름과 Modify 의 `Rooms at once`."""

from __future__ import annotations

import json

import pytest
from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _wait
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

ROWS = "input[data-at-once]"
HOME, FAR = "input[data-at-once='home']", "input[data-at-once='far']"


@pytest.fixture
def two_servers(board):
    """서버 둘 — `home · m` 과 `far · big`."""
    config = json.loads(board.cfg.agent_cli_config_json.read_text())
    config["endpoints"]["far"] = config["endpoints"]["home"]
    board.cfg.agent_cli_config_json.write_text(json.dumps(config))
    models = json.loads(board.cfg.models_json.read_text())
    models["endpoints"]["far"] = {"models": {"big": {"dialect": "json_fc"}}}
    board.cfg.models_json.write_text(json.dumps(models))
    return board


def _servers(page) -> list[str]:
    return [row.get_attribute("data-at-once") for row in page.locator(ROWS).all()]


def _review(page) -> str:
    page.click("button[data-act='review']")
    page.wait_for_selector("button[data-act='save']", timeout=8000)
    return page.inner_text("#confirm")


def test_the_draft_has_a_row_for_every_server_it_uses(two_servers, browser):
    page = _open_draft(two_servers, browser)
    assert _servers(page) == ["home"] and page.input_value(HOME) == "1"
    assert _wait(lambda: "at_once" not in _saved(two_servers))
    page.select_option("select[data-auditor]", label="far · big")
    assert _servers(page) == ["home", "far"]
    page.select_option("select[data-auditor]", label="home · m")
    assert _servers(page) == ["home"]
    page.click("button[data-model-add]")
    page.select_option("select[data-pick][data-line='1']", label="far · big")
    assert _servers(page) == ["home", "far"]


def test_the_draft_keeps_only_numbers_that_are_not_one(two_servers, browser):
    page = _open_draft(two_servers, browser)
    page.select_option("select[data-auditor]", label="far · big")
    page.fill(HOME, "2")
    page.fill(FAR, "3")
    assert _wait(lambda: _saved(two_servers).get("at_once") == {"home": 2, "far": 3})
    page.fill(HOME, "1")
    assert _wait(lambda: _saved(two_servers).get("at_once") == {"far": 3})
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert (page.input_value(HOME), page.input_value(FAR)) == ("1", "3")
    page.fill(FAR, "1")
    assert _wait(lambda: "at_once" not in _saved(two_servers))


def test_a_number_below_one_is_said_in_the_check(board, browser):
    page = _open_draft(board, browser)
    page.fill("input[data-f='name']", "new")
    page.fill("textarea[data-k='prompt']", "Write.")
    page.fill("input[data-s='0'][data-k='name']", "write")
    page.fill(HOME, "0")
    said = "The flow's at_once is a whole number from 1 for each server."
    assert _wait(lambda: page.inner_text("#check") == said)
    assert page.locator("#create").is_disabled()


def test_modify_changes_the_number(two_servers, browser):
    board = two_servers
    _setup(board)
    page = _open_modify(board, browser)
    assert _servers(page) == ["home"]
    page.fill(HOME, "2")
    said = _review(page)
    assert "rooms at once on home 1 → 2" in said
    assert "No room needs to restart." in said
    page.fill(HOME, "3")  # 확인이 낡았다
    assert page.inner_text("#confirm") == ""
    assert "rooms at once on home 1 → 3" in _review(page)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == {**FLOW, "at_once": {"home": 3}})
    page = _open_modify(board, browser)
    assert page.input_value(HOME) == "3"
    page.select_option("select[data-pick]", label="far · big")
    assert _servers(page) == ["far"]  # 고른 서버의 줄로 바뀐다
    page.select_option("select[data-pick]", label="home · m")
    page.fill(HOME, "1")
    assert "rooms at once on home 3 → 1" in _review(page)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == FLOW)
