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


def _title(page, title: str) -> None:
    page.wait_for_function("(t) => document.title === t", arg=title, timeout=8000)


def test_the_title_counts_the_rooms_that_need_a_reply(board, page):
    a, b = board.seed_post(topic="a"), board.seed_post(topic="b")
    _open(board, page)
    assert page.title() == "agent-board"
    _set(board, a, awaiting_input=True)
    _title(page, "(1) agent-board")
    _set(board, b, awaiting_input=True)
    _title(page, "(2) agent-board")
    _set(board, a)
    _title(page, "(1) agent-board")
    board.store.delete(b)  # 지워진 글은 세지 않는다
    _title(page, "agent-board")


def test_a_room_already_waiting_is_counted_but_not_announced(board, page):
    page.add_init_script(  # 처음부터 켜져 있고, 보고 있지 않은 탭
        "Notification.permission = 'granted';"
        "localStorage.setItem('agentboard_notify', '1');"
        "document.hasFocus = () => false;"
    )
    board.seed_post(topic="room", status={"awaiting_input": True})
    _open(board, page)
    assert page.locator("#notify-btn").get_attribute("aria-pressed") == "true"
    _title(page, "(1) agent-board")
    assert page.evaluate("shown") == []


FOCUS = "(focused) => { document.hasFocus = () => focused; }"
# 끝남을 정하는 5초를 2초로 줄인다 — 스캐너가 1초마다 도는 것보다는 길게
QUICK_FINISH = (
    "const st = window.setTimeout;"
    "window.setTimeout = (f, ms, ...a) => st(f, ms === 5000 ? 2000 : ms, ...a);"
)


def _bell_on(page) -> None:
    page.click("#notify-btn")
    page.wait_for_selector('#notify-btn[aria-pressed="true"]')


def _label(page, text: str) -> None:
    page.wait_for_selector(f".post .st:has-text('{text}')", timeout=8000)


def _shown(page, count: int) -> list[dict]:
    page.wait_for_function("(n) => shown.length === n", arg=count, timeout=8000)
    return page.evaluate("shown")


def test_a_hidden_tab_announces_a_room_that_needs_a_reply_once(board, page):
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _set(board, pid, awaiting_input=True)
    expected = {"title": "room", "body": "Needs your reply", "tag": f"{pid}:reply"}
    assert _shown(page, 1) == [expected]
    _set(
        board, pid, awaiting_input=True, viewers=1
    )  # 계속 기다리는 것은 새 사건이 아니다
    page.wait_for_selector(".viewers:has-text('1')", state="attached")
    assert page.evaluate("shown") == [expected]


def test_a_tab_in_view_with_focus_announces_nothing(board, page):
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(FOCUS, True)
    _set(board, pid, awaiting_input=True)
    _title(page, "(1) agent-board")
    assert page.evaluate("shown") == []
    _set(board, pid)
    _title(page, "agent-board")
    page.evaluate(FOCUS, False)  # 보이지만 다른 창을 보고 있다
    _set(board, pid, awaiting_input=True)
    assert _shown(page, 1)[0]["tag"] == f"{pid}:reply"


def test_nothing_is_announced_while_the_bell_is_off(board, page):
    pid = board.seed_post(topic="room")
    _open(board, page)
    bell = page.locator("#notify-btn")
    off = "Notify me when a room finishes or needs a reply"
    assert (bell.get_attribute("title"), bell.is_enabled()) == (off, True)
    _bell_on(page)
    assert bell.get_attribute("title") == "Notifications on — click to turn off"
    page.reload()  # 켠 것은 남는다 (대역의 권한은 새 문서에서 처음으로 돌아가 다시 준다)
    assert page.evaluate("localStorage.getItem('agentboard_notify')") == "1"
    _bell_on(page)
    page.click("#notify-btn")
    page.wait_for_selector('#notify-btn[aria-pressed="false"]')
    assert bell.get_attribute("title") == off
    page.evaluate(HIDE, True)
    _set(board, pid, awaiting_input=True)
    _title(page, "(1) agent-board")
    assert page.evaluate("shown") == []


def test_a_refused_permission_leaves_the_bell_off(board, page):
    page.add_init_script(
        "Notification.requestPermission = () => {"
        " Notification.permission = 'denied'; return Promise.resolve('denied'); };"
    )
    board.seed_post(topic="room")
    _open(board, page)
    page.click("#notify-btn")
    page.wait_for_selector(
        '#notify-btn[title="Notifications are blocked for this site in the browser"]'
    )
    assert page.locator("#notify-btn").get_attribute("aria-pressed") == "false"


def test_finished_is_announced_once_after_a_quiet_while(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room", status={"busy": True})
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _set(board, pid)
    _label(page, "Idle")
    _set(board, pid, busy=True)  # 조용한 틈이 짧다 — 끝난 것이 아니다
    _label(page, "Responding")
    page.wait_for_timeout(2500)
    assert page.evaluate("shown") == []

    agents = {"alive": 1, "working": 1, "list": []}
    _set(board, pid, agents=agents)  # main 은 쉬지만 에이전트가 일한다
    _label(page, "Agents working")
    page.wait_for_timeout(2500)
    assert page.evaluate("shown") == []

    _set(board, pid)
    finished = {"title": "room", "body": "Finished", "tag": f"{pid}:finished"}
    assert _shown(page, 1) == [finished]
    _set(board, pid, viewers=1)
    page.wait_for_timeout(3500)
    assert page.evaluate("shown") == [finished]


def test_a_room_that_waits_has_not_finished(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room", status={"busy": True})
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _set(board, pid, busy=True, waiting=True)  # main 이 제자리에서 기다린다
    _label(page, "Waiting")
    page.wait_for_timeout(2500)
    assert page.evaluate("shown") == []

    agents = {"alive": 1, "working": 0, "waiting": 1, "list": []}
    _set(board, pid, agents=agents)  # main 은 쉬고 에이전트가 제자리에서 기다린다
    _label(page, "Idle")
    page.wait_for_timeout(2500)
    assert page.evaluate("shown") == []

    _set(board, pid, auditing=True)  # 응답은 끝났고 감사가 돈다
    _label(page, "Checking result")
    page.wait_for_timeout(2500)
    assert page.evaluate("shown") == []

    _set(board, pid)
    assert _shown(page, 1)[0]["body"] == "Finished"


@pytest.mark.parametrize(
    "count, body",
    [
        (0, "Finished"),
        (1, "Finished · 1 job still running"),
        (2, "Finished · 2 jobs still running"),
    ],
)
def test_finished_with_background_jobs(board, page, count, body):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room", status={"busy": True})
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    jobs = [{"id": i + 1, "command": "sleep 600"} for i in range(count)]
    _set(board, pid, jobs={"count": count, "list": jobs})  # 작업은 끝남을 미루지 않는다
    assert _shown(page, 1)[0]["body"] == body


def test_a_browser_that_refuses_to_notify_keeps_the_board_working(board, page):
    page.add_init_script(  # Android Chrome — 권한은 주지만 만들 때 던진다
        "window.Notification = class {"
        " constructor() { throw new TypeError('Illegal constructor'); }"
        " static requestPermission() {"
        "  Notification.permission = 'granted'; return Promise.resolve('granted'); }"
        "};"
        "Notification.permission = 'default';"
    )
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _set(board, pid, awaiting_input=True)
    _title(page, "(1) agent-board")
    _label(page, "Needs your reply")
    bell = page.locator("#notify-btn")
    assert (bell.is_disabled(), bell.get_attribute("aria-pressed")) == (True, "false")
    assert bell.get_attribute("title").startswith("Browser notifications need HTTPS")
    _set(board, pid)  # 다음 변화도 그대로 그린다
    _title(page, "agent-board")
    _label(page, "Idle")


def test_a_room_that_goes_off_has_finished_too(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room", status={"busy": True})
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    sid = board.store.get(pid).session_id
    sdir = board.cfg.workspace_for(pid) / ".agent-cli" / "sessions" / sid
    (sdir / "web.json").unlink()
    _label(page, "Off")
    assert _shown(page, 1)[0]["body"] == "Finished"


def test_without_notifications_the_bell_is_disabled_and_the_title_works(board, page):
    page.add_init_script("delete window.Notification;")
    pid = board.seed_post(topic="room")
    _open(board, page)
    bell = page.locator("#notify-btn")
    assert bell.is_disabled()
    assert bell.get_attribute("title") == (
        "Browser notifications need HTTPS or localhost — "
        "the tab title still shows how many rooms need you"
    )
    _set(board, pid, awaiting_input=True)
    _title(page, "(1) agent-board")


def test_a_tab_that_let_its_stream_go_still_learns_by_fetching_the_list(board, page):
    page.add_init_script(  # 받아 오는 주기 15초를 0.5초로
        "const si = window.setInterval;"
        "window.setInterval = (f, ms, ...a) => si(f, ms === 15000 ? 500 : ms, ...a);"
    )
    lists = []
    page.on("request", lambda r: r.url.endswith("/api/posts") and lists.append(r.url))
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    page.wait_for_timeout(1200)
    before = len(lists)  # 스트림을 쥔 채 숨은 탭은 받아 오지 않는다
    page.wait_for_timeout(1200)
    assert len(lists) == before

    with page.expect_event(
        "requestfailed", lambda r: r.url.endswith("/api/events"), timeout=8000
    ):
        page.context.new_page().goto(board.url, wait_until="load")
    _set(board, pid, awaiting_input=True)
    _title(page, "(1) agent-board")
    assert _shown(page, 1)[0]["tag"] == f"{pid}:reply"

    with page.expect_response(
        "**/api/events"
    ):  # 다시 보이면 스트림이 붙고 받아 오기는 멈춘다
        page.evaluate(HIDE, False)
    page.wait_for_timeout(700)
    before = len(lists)
    page.wait_for_timeout(1500)
    assert len(lists) == before


# ── v1.64.1 — 종의 모양 · 짧은 런 · 보고 있는 탭의 토스트 ──


def _ask(board, post_id, text: str) -> None:
    """그 방의 기록에 사람의 요청 한 줄 — 런이 시작할 때 적히는 레코드. 행의 ``last_query_at`` 이 바뀐다."""
    sid = board.store.get(post_id).session_id
    sdir = board.cfg.workspace_for(post_id) / ".agent-cli" / "sessions" / sid
    record = {"role": "user", "kind": "query", "text": text, "ts": f"2026-12-25T{text}"}
    with (sdir / "history.jsonl").open("a") as f:
        f.write(json.dumps(record) + "\n")


def _asked(page, text: str) -> None:
    page.wait_for_selector(f".post-last:has-text('{text}')", timeout=8000)


def _toast(page) -> str:
    """지금 떠 있는 토스트의 글 — 없으면 빈 문자열."""
    return page.evaluate("document.querySelector('#toast.show')?.textContent || ''")


def test_the_bell_looks_different_when_it_is_on(board, page):
    board.seed_post(topic="room")
    _open(board, page)
    bell = page.locator("#notify-btn")
    background = "(el) => getComputedStyle(el).backgroundColor"
    clear = "rgba(0, 0, 0, 0)"
    page.mouse.move(0, 400)
    assert (bell.inner_text(), bell.evaluate(background)) == ("🔕", clear)
    page.add_init_script("Notification.permission = 'granted';")
    page.evaluate("localStorage.setItem('agentboard_notify', '1')")
    page.reload()  # 다시 열어도 켜진 모양이다
    page.wait_for_selector('#notify-btn[aria-pressed="true"]')
    assert bell.inner_text() == "🔔"
    assert bell.evaluate(background) != clear


def test_a_run_too_short_to_be_seen_working(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _ask(board, pid, "10:00")  # 보드가 본 것은 바뀐 요청 시각뿐 — 방은 이미 조용하다
    finished = {"title": "room", "body": "Finished", "tag": f"{pid}:finished"}
    assert _shown(page, 1) == [finished]
    _set(board, pid, viewers=1)  # 같은 요청의 행이 다시 와도 하나다
    page.wait_for_timeout(3500)
    assert page.evaluate("shown") == [finished]


def test_a_short_run_on_a_tab_that_let_its_stream_go(board, page):
    page.add_init_script(QUICK_FINISH)
    page.add_init_script(
        "const si = window.setInterval;"
        "window.setInterval = (f, ms, ...a) => si(f, ms === 15000 ? 500 : ms, ...a);"
    )
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    with page.expect_event(
        "requestfailed", lambda r: r.url.endswith("/api/events"), timeout=8000
    ):
        page.context.new_page().goto(board.url, wait_until="load")
    _ask(board, pid, "10:00")
    assert _shown(page, 1)[0]["body"] == "Finished"
    page.wait_for_timeout(3000)  # 목록을 거듭 받아 와도 하나다
    assert len(page.evaluate("shown")) == 1


def test_an_old_request_is_not_a_finished_run(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room")
    _ask(board, pid, "10:00")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _asked(page, "10:00")
    _set(board, pid, viewers=1)  # 다시 온 같은 행도 사건이 아니다
    page.wait_for_selector(".viewers:has-text('1')", state="attached")
    page.wait_for_timeout(3000)
    assert page.evaluate("shown") == []


def test_a_request_during_a_run_finishes_with_it(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room", status={"busy": True})
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _ask(board, pid, "10:00")  # 런 도중에 들어온 말
    _asked(page, "10:00")
    page.wait_for_timeout(3000)
    assert page.evaluate("shown") == []
    _set(board, pid)
    assert _shown(page, 1)[0]["body"] == "Finished"
    page.wait_for_timeout(3000)
    assert len(page.evaluate("shown")) == 1


def test_a_short_run_that_asks_finishes_after_the_reply(board, page):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room")
    _open(board, page)
    _bell_on(page)
    page.evaluate(HIDE, True)
    _set(board, pid, awaiting_input=True)
    _ask(board, pid, "10:00")
    _asked(page, "10:00")
    page.wait_for_timeout(3000)
    assert [n["body"] for n in page.evaluate("shown")] == ["Needs your reply"]
    _set(board, pid)
    assert [n["body"] for n in _shown(page, 2)] == ["Needs your reply", "Finished"]


@pytest.mark.parametrize("on", [True, False])
def test_a_tab_in_view_with_focus_shows_a_toast(board, page, on):
    page.add_init_script(QUICK_FINISH)
    pid = board.seed_post(topic="room", status={"busy": True})
    _open(board, page)
    if on:
        _bell_on(page)
    page.evaluate(FOCUS, True)
    _set(board, pid, awaiting_input=True)
    _title(page, "(1) agent-board")
    assert _toast(page) == ("Needs your reply: room" if on else "")
    jobs = [{"id": 1, "command": "sleep 600"}]
    _set(board, pid, jobs={"count": 1, "list": jobs})
    _title(page, "agent-board")
    page.wait_for_timeout(2500)
    assert _toast(page) == ("Finished · 1 job still running: room" if on else "")
    assert page.evaluate("shown") == []  # 토스트가 뜨면 브라우저 알림은 없다
