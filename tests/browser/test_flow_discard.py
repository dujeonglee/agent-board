"""새 흐름 화면의 Discard(v1.71.0) — 실 브라우저. 화면 안에서 묻고, 버린 초안은 되살아나지 않는다."""

from __future__ import annotations

from test_flow_draft import _open, _saved, _wait


def _discard(page) -> None:
    page.click("button[data-act='discard']")
    page.click("text=Discard the draft")


def _gone(board, page) -> None:
    """시작 화면이 섰고, 묶어 둔 저장이 있었어도 초안이 다시 생기지 않는다."""
    page.wait_for_selector("button[data-act='blank']", timeout=8000)
    page.wait_for_timeout(900)
    assert page.locator("button[data-act='blank']").count() == 1
    assert not (board.cfg.flows_root / ".draft").exists()


def test_discard_asks_first_and_shows_the_start_screen(board, browser):
    page = _open(board, browser)
    assert _wait(lambda: _saved(board))
    hint = "To start from a preset instead, discard this draft."
    assert page.locator(f"text={hint}").is_visible()
    page.fill("input[data-f='name']", "mine")
    page.click("button[data-act='discard']")
    said = "Discard this draft? What you typed here is removed."
    assert page.locator(f"text={said}").is_visible()
    assert page.locator("#create").is_hidden()
    page.click("text=Keep editing")
    assert page.locator(f"text={said}").count() == 0
    assert page.locator("#create").is_visible()
    assert page.input_value("input[data-f='name']") == "mine"
    assert _wait(lambda: _saved(board)["name"] == "mine")
    _discard(page)
    _gone(board, page)
    page.click("button[data-act='blank']")  # 새 초안은 앞의 것을 물려받지 않는다
    page.wait_for_selector("#draft .step", timeout=8000)
    assert page.input_value("input[data-f='name']") == ""


def test_what_was_typed_just_before_does_not_come_back(board, browser):
    page = _open(board, browser)
    assert _wait(lambda: _saved(board))
    # 0.4 초 묶기가 끝나기 전에 버린다
    page.evaluate(
        """() => {
          const name = document.querySelector("input[data-f='name']");
          name.value = "late";
          name.dispatchEvent(new Event("input", { bubbles: true }));
          document.querySelector("button[data-act='discard']").click();
          document.querySelector("button[data-act='discard-yes']").click();
        }"""
    )
    _gone(board, page)


def test_a_save_on_its_way_does_not_come_back(board, browser):
    page = _open(board, browser)
    assert _wait(lambda: _saved(board))
    held = []

    def hold(route):
        if route.request.method == "PUT":
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/draft", hold)
    page.fill("input[data-f='name']", "late")
    page.wait_for_timeout(700)
    assert len(held) == 1
    _discard(page)
    page.wait_for_timeout(300)
    held[0].continue_()
    _gone(board, page)


def test_a_prompt_being_written_does_not_come_back(board, browser):
    page = _open(board, browser)
    held = []
    page.route("**/api/draft/write-prompt", lambda route: held.append(route))
    page.fill("textarea[data-s='0'][data-k='prompt']", "write it")
    page.click("button[data-gen='0']")
    page.wait_for_selector("text=Writing…")
    assert _wait(lambda: page.wait_for_timeout(50) or held)
    _discard(page)
    page.wait_for_selector("button[data-act='blank']", timeout=8000)
    held[0].fulfill(json={"prompt": "A full prompt."})
    _gone(board, page)


def test_a_draft_that_is_not_discarded_stays_on_the_screen(board, browser):
    page = _open(board, browser)
    assert _wait(lambda: _saved(board))
    page.fill("input[data-f='name']", "mine")

    def refuse(route):
        if route.request.method == "DELETE":
            route.fulfill(status=403, json={"detail": "No."})
        else:
            route.continue_()

    page.route("**/api/draft", refuse)
    _discard(page)
    page.wait_for_selector("text=The draft was not discarded: No.")
    assert page.input_value("input[data-f='name']") == "mine"
    assert _saved(board)["name"] == "mine"
    with page.expect_response("**/api/draft"):
        page.fill("input[data-f='name']", "mine-2")
    assert _saved(board)["name"] == "mine-2"
