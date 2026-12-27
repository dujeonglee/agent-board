"""흐름 고치기 화면 (v1.61.0) — 실 브라우저.

멈춘 흐름의 `/f/<이름>/modify` 가 단계마다 서버·모델·사고·프롬프트와 rules 를 보이고(구조 칸 없음), Review changes 가
바뀌는 것과 다시 뜰 방을 보이고, Save 가 정의와 방의 저장값을 바꾸고 흐름 화면으로 돌아가는지, 도는 흐름이면 저장이
한 문장으로 거절되고 적던 것이 칸에 남는지 본다. 서버·모델은 BoardStack 의 것(`home · m` 하나). 방은 띄우지 않는다
(세션이 없는 글 — 내리기는 할 일이 없다)."""

from __future__ import annotations

import json
import time

FLOW = {
    "name": "t",
    "rules": "Be brief.",
    "steps": [
        {
            "name": "write",
            "by": "model",
            "models": [{"endpoint": "home", "model": "m", "thinking": "off"}],
            "prompt": "Write the change.",
            "to": [],
        },
        {"name": "you", "by": "human", "to": []},
    ],
}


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


def _flow(board) -> dict:
    return json.loads((board.cfg.flows_root / "t" / "flow.json").read_text())


def _setup(board):
    folder = board.cfg.flows_root / "t"
    folder.mkdir(parents=True)
    (folder / "flow.json").write_text(json.dumps(FLOW))
    post = board.store.create_post(
        topic="t #1 write",
        knobs={"model": "m", "thinking": "off"},
        endpoint="home",
        flow={"name": "t", "step": "write", "entrant": "A", "case": 1},
    )
    board.cfg.workspace_for(post.post_id).mkdir(parents=True)
    return post.post_id


def _open(board, browser):
    page = browser.new_context().new_page()
    page.goto(board.url + "f/t/modify", wait_until="load")
    page.wait_for_selector("#modify .step", timeout=8000)
    return page


def test_review_and_save_change_the_flow_and_the_room(board, browser):
    post = _setup(board)
    page = _open(board, browser)
    steps = page.locator("#modify .step")
    assert steps.count() == 2
    assert page.locator("#modify .step input[type=text]").count() == 0  # 이름 칸이 없다
    assert steps.first.locator("select option").all_inner_texts() == ["home · m"]
    assert steps.nth(1).inner_text().endswith("Nothing to change.")
    page.fill("textarea[data-k='prompt']", "Write it again.")
    page.check("input[data-think='0']")
    page.click("button[data-act='review']")
    page.wait_for_selector("#confirm .decide", timeout=8000)
    confirm = page.locator("#confirm").inner_text()
    assert "write: thinking off → on, prompt edited" in confirm
    assert (
        "1 room will restart with the new settings and keep its conversation:"
        in confirm
    )
    assert "#1 write" in confirm and "The other rooms are not touched." in confirm
    assert _flow(board) == FLOW  # 확인은 쓰지 않는다
    # 흐름 화면은 흐름 인스턴스가 그린다 — 여기서는 띄우지 않고 그 주소로 갔는지만 본다
    page.route(
        lambda url: "/f/t/?saved=" in url,
        lambda route: route.fulfill(body="the flow screen"),
    )
    page.click("button[data-act='save']")
    page.wait_for_url(lambda url: url.endswith("/f/t/?saved=1"), timeout=8000)
    saved = _flow(board)
    assert saved["steps"][0]["models"][0]["thinking"] == "on"
    assert saved["steps"][0]["prompt"] == "Write it again."
    assert board.store.get(post).knobs == {
        "model": "m",
        "thinking": "on",
        "tools_off": "",
        "wiki": "",
    }
    step_md = (board.cfg.workspace_for(post) / "STEP.md").read_text()
    assert step_md.startswith("Write it again.")


def test_a_running_flow_refuses_and_keeps_the_edits(board, browser):
    _setup(board)
    (board.cfg.flows_root / "t" / "state").mkdir()
    (board.cfg.flows_root / "t" / "state" / "started").touch()
    page = _open(board, browser)
    assert page.locator("#err").inner_text() == (
        "The flow is running. Stop it to save these changes."
    )
    page.fill("textarea[data-k='prompt']", "Mine.")
    page.click("button[data-act='review']")
    assert _wait(
        lambda: (
            page.locator("#err").inner_text()
            == "The flow is running. Stop it to save these changes."
        )
    )
    assert page.locator("#confirm").inner_text() == ""
    assert page.input_value("textarea[data-k='prompt']") == "Mine."
    assert _flow(board) == FLOW


def test_nothing_changed_says_so(board, browser):
    _setup(board)
    page = _open(board, browser)
    page.click("button[data-act='review']")
    assert _wait(lambda: page.locator("#err").inner_text() == "Nothing has changed.")


def test_add_a_model_and_remove_it_again(board, browser):
    _setup(board)
    page = _open(board, browser)
    page.fill("textarea[data-k='prompt']", "Write it again.")
    page.click("button[data-model-add]")
    page.fill("input[data-angle][data-line='1']", "Which tests are missing")
    assert page.input_value("textarea[data-k='prompt']") == "Write it again."
    page.click("button[data-act='review']")
    page.wait_for_selector("#confirm .decide", timeout=8000)
    confirm = page.locator("#confirm").inner_text()
    assert "write: model B added (home · m), prompt edited" in confirm
    assert "No room needs to restart." in confirm
    page.route(
        lambda url: "/f/t/?saved=" in url,
        lambda route: route.fulfill(body="the flow screen"),
    )
    page.click("button[data-act='save']")
    page.wait_for_url(lambda url: url.endswith("/f/t/?saved=0"), timeout=8000)
    line = {"endpoint": "home", "model": "m", "thinking": "off"}
    first = _flow(board)["steps"][0]
    assert first["models"] == [line, {**line, "angle": "Which tests are missing"}]
    assert first["ends"] == "merge"
    page = _open(board, browser)
    page.click("button[data-model-del][data-line='1']")
    page.click("button[data-act='review']")
    page.wait_for_selector("#confirm .decide", timeout=8000)
    assert "write: model B removed" in page.locator("#confirm").inner_text()


def test_change_how_a_step_ends(board, browser):
    _setup(board)
    line = {"endpoint": "home", "model": "m", "thinking": "off"}
    flow = json.loads(json.dumps(FLOW))
    angled = {**line, "angle": "What could break"}
    flow["steps"][0].update(models=[line, angled], ends="merge")
    (board.cfg.flows_root / "t" / "flow.json").write_text(json.dumps(flow))
    page = _open(board, browser)
    page.fill("textarea[data-k='prompt']", "Write it again.")
    page.check("input[data-ends][value='vote']")
    assert page.input_value("textarea[data-k='prompt']") == "Write it again."
    page.fill("input[data-rounds]", "4")
    page.click("button[data-act='review']")
    page.wait_for_selector("#confirm .decide", timeout=8000)
    confirm = page.locator("#confirm").inner_text()
    said = "write: B angle edited, ends by merge → vote, prompt edited"
    assert said in confirm
    assert page.locator("[data-angle]").count() == 0
    page.fill("input[data-rounds]", "3")  # 확인이 낡았다
    assert page.locator("#confirm").inner_text() == ""
    page.click("button[data-act='review']")
    page.wait_for_selector("#confirm .decide", timeout=8000)
    page.route(
        lambda url: "/f/t/?saved=" in url,
        lambda route: route.fulfill(body="the flow screen"),
    )
    page.click("button[data-act='save']")
    page.wait_for_url(lambda url: url.endswith("/f/t/?saved=0"), timeout=8000)
    first = _flow(board)["steps"][0]
    assert (first["ends"], first["rounds"]) == ("vote", 3)
    assert first["models"] == [line, line]
    page = _open(board, browser)
    page.fill("input[data-rounds]", "2")
    page.click("button[data-act='review']")
    page.wait_for_selector("#confirm .decide", timeout=8000)
    assert "write: rounds 3 → 2" in page.locator("#confirm").inner_text()
