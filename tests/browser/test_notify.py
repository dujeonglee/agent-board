"""보드의 알림 (v1.64.0) — 탭 제목의 숫자와 브라우저 알림.

``Notification`` 은 페이지 초기 스크립트가 넣은 대역이다 — 실제 OS 알림도 권한 창도 띄우지 않는다. 숨김은
``visibilityState`` 를 덮어쓰고 ``visibilitychange`` 를 내어 흉내 낸다(test_tab_release 와 같다).
"""

from __future__ import annotations

import json

import pytest

HIDE = """(hidden) => {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => (hidden ? "hidden" : "visible"),
  });
  document.dispatchEvent(new Event("visibilitychange"));
}"""
FAKE_NOTIFICATION = """
  window.shown = [];
  window.Notification = class {
    constructor(title, options) { window.shown.push({ title, ...options }); }
    static requestPermission() {
      Notification.permission = "granted";
      return Promise.resolve("granted");
    }
  };
  Notification.permission = "default";
"""


@pytest.fixture
def page(browser):
    ctx = browser.new_context()
    ctx.add_init_script(FAKE_NOTIFICATION)
    yield ctx.new_page()
    ctx.close()


def _set(board, post_id, **status) -> None:
    """그 방의 ``status.json`` 을 바꾼다 — 스캐너가 mtime 으로 알아챈다."""
    sid = board.store.get(post_id).session_id
    sdir = board.cfg.workspace_for(post_id) / ".agent-cli" / "sessions" / sid
    sidecar = {"busy": False, "awaiting_input": False, "viewers": 0, **status}
    (sdir / "status.json").write_text(json.dumps(sidecar))


def _open(board, page) -> None:
    """목록이 그려지고 스트림이 붙은 뒤에 돌아온다."""
    with page.expect_response("**/api/events"):
        page.goto(board.url, wait_until="load")
    page.wait_for_selector(".post")


def test_the_title_stays_the_same_and_nothing_is_shown(board, page):
    pid = board.seed_post(topic="room")
    _open(board, page)
    page.evaluate(HIDE, True)
    _set(board, pid, awaiting_input=True)
    page.wait_for_selector("text=Needs your reply")
    assert page.title() == "agent-board"
    assert page.evaluate("shown") == []
