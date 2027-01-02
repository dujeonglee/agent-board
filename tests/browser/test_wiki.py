"""wiki (v1.77.0) — 실 브라우저. `/wiki` 화면, 새 흐름과 Modify 의 `Wiki`, 새 글 폼의 `Wiki` 칸.

wiki 는 이 시험의 임시 폴더에 있고(`conftest.wiki_root`), 정리 명령은 가짜 함수로 바꾼다."""

from __future__ import annotations

import json
import threading

import pytest
from test_flow_draft import _open as _open_draft
from test_flow_draft import _saved, _wait
from test_flow_modify import FLOW, _flow, _setup
from test_flow_modify import _open as _open_modify

from agent_board import knobs_spec, side_run

ROW = {
    "name": "wiki",
    "label": "Wiki",
    "help": "",
    "flag": "--wiki",
    "kind": "text",
    "pattern": "[a-z0-9][a-z0-9-]{0,63}",
    "default": "",
    "ui": {"icon": "📚"},
}
NAME = "[data-wiki]"
TIDY = "input[data-tidy]"
KNOB = "#new-knobs [data-knob=wiki]"


@pytest.fixture
def shop(wiki_root):
    folder = wiki_root / "shop"
    (folder / "inbox").mkdir(parents=True)
    (folder / "index.md").write_text("- `ports.md` — read before you start one.\n")
    (folder / "ports.md").write_text(
        "# Ports\n<img src=x onerror=\"document.title='bad'\">"
    )
    (folder / "inbox" / "2026-12-27-a.md").write_text("A note.")
    return folder


@pytest.fixture
def table(monkeypatch) -> None:
    spec = (*knobs_spec.load(""), ROW)
    monkeypatch.setattr(knobs_spec, "load", lambda _bin: spec)


def _wiki_page(board, browser, name=""):
    page = browser.new_context().new_page()
    page.goto(board.url + "wiki" + name, wait_until="load")
    page.wait_for_selector("#wiki > *", timeout=8000)
    return page


# ── 화면 ──


def test_the_board_links_to_the_wiki_page(board, browser):
    page = browser.new_context().new_page()
    page.goto(board.url, wait_until="load")
    page.click("#wiki-link")
    page.wait_for_selector("#wiki > p", timeout=8000)
    assert "No wiki yet." in page.inner_text("#wiki")


def test_the_page_shows_a_wiki_and_opens_its_pages(board, browser, shop):
    (shop.parent / "other").mkdir()
    page = _wiki_page(board, browser, "#shop")
    said = page.inner_text("#wiki")
    assert "1 page · 1 note waiting · not used by any flow or post" in said
    assert "Not tidied yet." in said and "read before you start one." in said
    page.click("[data-page='ports.md'] > summary")
    assert _wait(lambda: "Ports" == page.inner_text("[data-page='ports.md'] .md h1"))
    assert "<img src=x" in page.inner_text("[data-page='ports.md'] .md")  # 글 그대로
    assert page.title() != "bad"
    page.click("nav a[href='#other']")
    assert _wait(lambda: page.inner_text("#wiki h1") == "other")
    assert "No pages yet." in page.inner_text("#wiki")


def test_a_person_chooses_a_model_and_tidies(board, browser, shop, monkeypatch):
    go, asked = threading.Event(), []

    def tidy(_cli, name, _stop):
        asked.append(name)
        go.wait(20)
        (shop / "log.md").write_text("## 2026-12-27 10:00 · home · m\nAdded ports.\n")
        (shop / "ports.md").write_text("# New ports")
        return "Tidied shop: 1 note in."

    monkeypatch.setattr(side_run, "tidy", tidy)
    page = _wiki_page(board, browser)
    page.click("[data-page='ports.md'] > summary")
    page.click("button[data-act='tidy']")
    assert _wait(
        lambda: page.inner_text("#err") == "Choose a model to tidy with first."
    )
    assert page.locator("input[data-think]").is_disabled()
    page.select_option("select[data-with]", label="home · m")
    want = {"endpoint": "home", "model": "m", "thinking": "off"}
    assert _wait(lambda: json.loads((shop / "wiki.json").read_text()) == want)
    assert _wait(lambda: page.locator("input[data-think]").is_enabled())
    page.check("input[data-think]")
    want["thinking"] = "on"
    assert _wait(lambda: json.loads((shop / "wiki.json").read_text()) == want)
    page.click("button[data-act='tidy']")
    button = page.locator("button[data-act='tidy']")
    assert _wait(lambda: button.inner_text() == "Tidying…" and button.is_disabled())
    go.set()
    # 다시 읽어 스스로 바뀐다 — 결과 한 줄, 기록, 펼쳐 둔 문서
    page.wait_for_selector("#said", timeout=8000)
    assert page.inner_text("#said") == "Tidied shop: 1 note in."
    assert button.inner_text() == "Tidy now" and asked == ["shop"]
    assert "Added ports." in page.inner_text(".entry")
    assert page.inner_text("[data-page='ports.md'] .md h1") == "New ports"


# ── 흐름 ──


def test_the_draft_saves_a_wiki_only_when_one_is_named(board, browser, shop):
    page = _open_draft(board, browser)
    assert page.locator("#wikis option").get_attribute("value") == "shop"
    assert page.locator(TIDY).is_disabled() and not page.locator(TIDY).is_checked()
    assert "wiki" not in _saved(board)
    page.fill(NAME, "shop")
    assert _wait(lambda: _saved(board).get("wiki") == "shop")
    assert page.locator(TIDY).is_checked() and "tidy" not in _saved(board)
    page.uncheck(TIDY)
    assert _wait(lambda: _saved(board).get("tidy") is False)
    page.reload(wait_until="load")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.input_value(NAME) == "shop" and not page.locator(TIDY).is_checked()
    page.fill(NAME, "")
    assert _wait(lambda: not {"wiki", "tidy"} & _saved(board).keys())
    assert page.locator(TIDY).is_disabled()


def test_modify_adds_changes_and_removes_the_wiki(board, browser):
    post = _setup(board)

    def review(page) -> str:
        page.click("button[data-act='review']")  # 적던 칸에서 곧바로 누른다
        page.wait_for_selector("button[data-act='save']", timeout=8000)
        return page.inner_text("#confirm")

    page = _open_modify(board, browser)
    page.fill(NAME, "shop")
    said = review(page)
    assert "wiki none → shop" in said and "tidy" not in said
    assert "1 room will restart" in said
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == {**FLOW, "wiki": "shop"})
    assert _wait(lambda: board.store.get(post).knobs.get("wiki") == "shop")
    page = _open_modify(board, browser)
    page.uncheck(TIDY)
    said = review(page)
    assert "tidy when a task closes on → off" in said
    assert "No room needs to restart." in said
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == {**FLOW, "wiki": "shop", "tidy": False})
    page = _open_modify(board, browser)
    page.fill(NAME, "")
    assert "wiki shop → none" in review(page)
    page.click("button[data-act='save']")
    assert _wait(lambda: _flow(board) == FLOW)
    assert _wait(lambda: board.store.get(post).knobs.get("wiki") == "")


# ── 새 글 ──


def test_a_new_post_starts_with_the_wiki_chosen_last(table, board, browser, shop):
    page = browser.new_context().new_page()

    def fresh() -> None:
        page.goto(board.url, wait_until="load")
        page.wait_for_selector(KNOB, state="attached", timeout=8000)
        page.click("#new-adv")

    def make(topic: str) -> dict:
        page.fill("#new-topic", topic)
        page.click("#new-create")
        assert _wait(lambda: topic in [p.topic for p in board.store.list_posts()])
        assert _wait(lambda: page.input_value("#new-topic") == "")
        return next(p for p in board.store.list_posts() if p.topic == topic).knobs

    fresh()
    assert page.input_value(KNOB) == ""
    assert page.locator(KNOB).get_attribute("list") == "wiki-names"
    assert page.locator("#wiki-names option").get_attribute("value") == "shop"
    page.fill(KNOB, "shop")
    assert make("one")["wiki"] == "shop"
    assert _wait(lambda: page.input_value(KNOB) == "shop")
    fresh()
    assert page.input_value(KNOB) == "shop"
    assert make("two")["wiki"] == "shop"
    page.fill(KNOB, "")  # 지우면 지운 채로 만들고, 다음에도 비어 있다
    assert "wiki" not in make("three")
    fresh()
    assert page.input_value(KNOB) == ""
