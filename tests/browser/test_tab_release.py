"""보드 탭과 스트림 (v1.62.0) — 다른 탭이 열릴 때 숨어 있는 탭은 스트림을 놓는다.

브라우저는 HTTP/1.1 에서 한 주소에 6개까지만 연결한다. board-proxy 에서는 보드와 모든 방이 한 주소라, 탭마다 잡는
스트림의 합이 6이면 그 주소의 요청이 모두 멈춘다. 숨김은 ``visibilityState`` 를 덮어쓰고 ``visibilitychange`` 를 내어
흉내 낸다(실제 탭 전환은 헤드리스에서 재지 못한다).
"""

from __future__ import annotations

import pytest

HIDE = """(hidden) => {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => (hidden ? "hidden" : "visible"),
  });
  document.dispatchEvent(new Event("visibilitychange"));
}"""
POSTS = """async () => {
  const c = new AbortController();
  const id = setTimeout(() => c.abort(), 4000);
  try { const r = await fetch("/api/posts", {signal: c.signal}); clearTimeout(id); return r.status; }
  catch (e) { return "stalled"; }
}"""
ANNOUNCE = """() => {
  const ch = new BroadcastChannel("agentcli_tab_presence");
  ch.postMessage({type: "open"});
}"""


@pytest.fixture
def page(browser):
    ctx = browser.new_context()
    yield ctx.new_page()
    ctx.close()


def _streams(page) -> dict:
    """이 페이지의 ``/api/events`` — ``made`` 는 지금까지 연 수, ``open`` 은 지금 잡고 있는 수."""
    n = {"made": 0, "open": 0}

    def on(event: str, made: int, held: int) -> None:
        def count(request) -> None:
            if request.url.endswith("/api/events"):
                n["made"] += made
                n["open"] += held

        page.on(event, count)

    on("request", 1, 1)
    on("requestfailed", 0, -1)
    on("requestfinished", 0, -1)
    return n


def _until(page, cond, timeout_ms: int = 8000) -> bool:
    """``cond()`` 이 참이 될 때까지 — 기다리는 동안 Playwright 를 돌려 요청 알림이 닿게 한다."""
    for _ in range(timeout_ms // 50):
        if cond():
            return True
        page.wait_for_timeout(50)
    return bool(cond())


def test_one_board_tab_hidden_and_shown_keeps_its_stream(board, page):
    n = _streams(page)
    page.goto(board.url, wait_until="load")
    assert _until(page, lambda: n["open"] == 1)
    page.evaluate(HIDE, True)
    page.wait_for_timeout(300)
    page.evaluate(HIDE, False)
    page.wait_for_timeout(700)
    assert n == {"made": 1, "open": 1}


def test_a_hidden_board_tab_when_another_tab_opens_now(board, page):
    n = _streams(page)
    page.goto(board.url, wait_until="load")
    assert _until(page, lambda: n["open"] == 1)
    other = page.context.new_page()
    other.goto(board.url, wait_until="load")
    page.evaluate(HIDE, True)
    other.evaluate(ANNOUNCE)
    page.wait_for_timeout(700)
    assert n == {"made": 1, "open": 1}  # 숨어 있어도 계속 잡는다


def test_the_sixth_board_tab_stalls_now(board, page):
    tabs = [page]
    page.goto(board.url, wait_until="load")
    for _ in range(5):
        tabs[-1].evaluate(HIDE, True)
        t = page.context.new_page()
        t.goto(board.url, wait_until="domcontentloaded", timeout=6000)
        t.wait_for_timeout(300)
        tabs.append(t)
    assert tabs[-1].evaluate(POSTS) == "stalled"
