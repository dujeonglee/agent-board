"""글로 시작하기(v1.84.0) — 시작 화면에 흐름이 할 일을 적으면 모델이 초안을 쓴다. 보드의 답(`POST /api/write-flow`)은 여기서 정한다."""

from __future__ import annotations

import pytest
from test_flow_draft import _saved, _start_screen, _wait

WROTE = {
    "preset": None,
    "flow": {
        "rules": "Write in Korean.",
        "steps": [
            {
                "name": "look",
                "by": "model",
                "to": ["you"],
                "models": [{"thinking": "off", "angle": "speed"}, {"thinking": "off"}],
                "ends": "merge",
                "tools_off": ["ask"],
                "prompt": "Look at it.",
            },
            {"name": "you", "by": "human", "to": ["look"]},
        ],
    },
}
WORDS = "textarea[data-words]"
WRITE = "button[data-act='write-flow']"


@pytest.fixture
def page(board, browser):
    return _start_screen(board, browser)


def answer(page, **response) -> list:
    """보드의 답을 정한다 → 화면이 보낸 것들."""
    sent = []

    def give(route):
        sent.append(route.request.post_data_json)
        route.fulfill(**response)

    page.route("**/api/write-flow", give)
    return sent


def writing(page) -> list:
    """글을 적고 눌러 쓰는 중으로 둔다 → 붙들고 있는 요청."""
    held = []
    page.route("**/api/write-flow", lambda route: held.append(route))
    page.fill(WORDS, "Look at it.")
    page.click(WRITE)
    page.wait_for_selector("text=Writing the flow…")
    assert _wait(lambda: page.wait_for_timeout(50) or held)
    return held


def test_the_start_screen_asks_what_the_flow_should_do_first(page) -> None:
    assert page.locator("h2").all_inner_texts() == [
        "Describe the flow",
        "Or start from",
    ]
    assert page.get_attribute(WORDS, "placeholder") == (
        "What should the flow do? For example: research a topic with three models and keep the best result, "
        "write it up, check it, and I accept at the end."
    )
    text = page.inner_text("#draft")
    assert "Written by" in text and "Write the flow" in text
    assert (
        "A model writes a draft: the steps, who does each and where each sends the task. "
        "You check it and change it before you create the flow."
    ) in text


def test_what_the_model_wrote_becomes_the_draft(board, page) -> None:
    sent = answer(page, json=WROTE)
    page.fill(WORDS, "Look at it from two sides.")
    page.check("[data-writer-think]")
    page.click(WRITE)
    page.wait_for_selector("#draft .step", timeout=8000)
    who = {"endpoint": "home", "model": "m", "thinking": "on"}
    assert sent == [{"text": "Look at it from two sides.", "writer": who}]
    assert (
        "Written from your words by m. Check the steps and where each sends the task. Each step holds one or two "
        'lines: write its prompt with "Write the prompt from this", or write it yourself.'
    ) in page.inner_text("#draft")
    assert _wait(lambda: _saved(board)["writer"] == who)
    saved = _saved(board)
    look, you = saved["steps"]
    here = {"endpoint": "home", "model": "m", "thinking": "off"}
    assert look == {
        **WROTE["flow"]["steps"][0],
        "models": [{**here, "angle": "speed"}, here],
    }
    assert you == WROTE["flow"]["steps"][1]
    assert (saved["name"], saved["rules"]) == ("", "Write in Korean.")
    assert _wait(lambda: page.inner_text("#check") == "Name the flow.")


def test_a_preset_that_does_it_starts_the_draft(board, page) -> None:
    answer(page, json={**WROTE, "preset": "two-sides"})
    page.fill(WORDS, "Look at it.")
    page.click(WRITE)
    page.wait_for_selector("#draft .step", timeout=8000)
    assert (
        "The preset two-sides does this. The draft starts from it: its prompts are already tested."
    ) in page.inner_text("#draft")
    assert page.input_value("input[data-f='name']") == "two-sides"


def test_stop_ends_the_request_and_keeps_the_words(board, page) -> None:
    gone = []
    page.on("requestfailed", lambda r: gone.append(r.url))
    writing(page)
    assert page.locator(WRITE).count() == 0
    page.click("button[data-act='stop-flow']")
    page.wait_for_selector(WRITE)
    assert _wait(lambda: page.wait_for_timeout(50) or gone)
    assert gone == [board.url + "api/write-flow"]
    assert page.input_value(WORDS) == "Look at it."
    assert page.locator(".err").all_inner_texts() == ["", ""]


def test_a_refusal_is_said_and_the_words_stay(page) -> None:
    said = "The model gave no flow: No step sends the task to check."
    answer(page, status=409, json={"detail": said})
    page.fill(WORDS, "Look at it.")
    page.click(WRITE)
    page.wait_for_selector(f".err:text-is('{said}')", timeout=8000)
    assert page.input_value(WORDS) == "Look at it."


def test_without_words_the_board_says_so(page) -> None:
    page.click(WRITE)  # 보드의 답 그대로
    page.wait_for_selector("text=Write what the flow should do first.", timeout=8000)


def test_starting_from_something_else_leaves_the_writing(board, page) -> None:
    gone = []
    page.on("requestfailed", lambda r: gone.append(r.url))
    writing(page)
    page.click("button[data-act='blank']")
    page.wait_for_selector("#draft .step", timeout=8000)
    assert _wait(lambda: page.wait_for_timeout(50) or gone)
    assert gone == [board.url + "api/write-flow"]
    assert "Written from your words" not in page.inner_text("#draft")
    assert _wait(lambda: len(_saved(board)["steps"]) == 2)
    assert _saved(board)["steps"][0]["name"] == ""
