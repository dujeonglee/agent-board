"""흐름 만들기 (v1.56.0) — 실 브라우저: + New flow, 초안 줄, 초안 화면(그림·단계 다루기·되돌림·서술), 확인 화면.

초안의 일은 보드가 `python -m agent_board.flow draft …` 로 부른다(이 트리의 패키지 — 시험의 작업 폴더가 첫 자리).
원본은 시험 안의 로컬 git 저장소. 모델·네트워크는 쓰지 않는다."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

if sys.version_info < (3, 11):
    pytest.skip("the flow engine needs Python 3.11", allow_module_level=True)

GIT = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
SRC = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def this_tree(monkeypatch):
    """보드가 부르는 엔진(`python -m agent_board.flow …`)도 이 트리의 것 — 설치된 패키지가 아니라."""
    monkeypatch.setenv("PYTHONPATH", str(SRC))


def _seed(tmp_path) -> str:
    repo = tmp_path / "seed"
    repo.mkdir()
    env = {**os.environ, **GIT}
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q", "-b", "dev"], check=True, env=env)
    subprocess.run(
        [*git, "commit", "-q", "--allow-empty", "-m", "s"], check=True, env=env
    )
    return str(repo)


def _steps(board, room) -> list[dict]:
    path = board.cfg.workspace_for(room) / "draft" / "steps.json"
    return json.loads(path.read_text())["steps"]


def _new_flow(page, board) -> str:
    page.goto(board.url, wait_until="load")
    page.click("#new-flow")
    page.fill("#new-flow-name", "wifi")
    page.click("#new-flow")
    page.wait_for_selector(".flow.draft", timeout=15000)
    return page.locator(".flow.draft").get_attribute("data-draft")


def test_new_flow_draws_a_draft_row(board, browser):
    page = browser.new_context().new_page()
    room = _new_flow(page, board)
    row = page.locator(".flow.draft")
    assert row.locator(".flow-name").inner_text() == "wifi"
    assert (
        row.locator(".flow-kind").inner_text()
        == 'draft · from the room "New flow wifi"'
    )
    assert row.locator(".flow-chip").inner_text() == "Draft"
    assert row.locator("a", has_text="Open").get_attribute("href") == f"/draft/{room}/"
    assert row.locator("button", has_text="Create").is_disabled()
    assert (
        "set the git address and the base branch"
        in row.locator(".flow-sub").inner_text()
    )
    assert row.evaluate("r => getComputedStyle(r).borderLeftStyle") == "dashed"
    create = row.locator("button", has_text="Create")
    assert create.evaluate("b => getComputedStyle(b).opacity") == "0.45"  # 꺼진 버튼


def test_a_disabled_primary_button_is_not_blue(board, browser):
    page = browser.new_context().new_page()
    room = _new_flow(page, board)
    page.goto(f"{board.url}draft/{room}/", wait_until="load")
    page.click(
        "button:has-text('+ Add step after')"
    )  # 서술이 없는 단계 — Write 가 꺼진다
    page.wait_for_selector("h2:has-text('Step: step-8')")
    write = page.locator("button.primary:disabled")
    look = write.evaluate(
        "b => [getComputedStyle(b).opacity, getComputedStyle(b).backgroundColor,"
        " getComputedStyle(document.querySelector('.frame')).backgroundColor]"
    )
    assert (
        look[0] == "0.45" and look[1] == look[2]
    )  # 흐린 보통 버튼(판의 바탕색), 파랗지 않다


def test_the_draft_screen_edits_steps_returns_and_text(board, browser, tmp_path):
    page = browser.new_context().new_page()
    room = _new_flow(page, board)
    page.goto(f"{board.url}draft/{room}/", wait_until="load")
    # 흐름 설정에 원본을 적으면(칸을 바꾸면 곧바로 보낸다) Create 가 켜진다
    page.click("summary:has-text('Flow settings')")
    page.fill("input[name='seed']", _seed(tmp_path))
    page.press("input[name='seed']", "Tab")
    page.wait_for_load_state("load")
    page.fill("input[name='base']", "dev")
    page.press("input[name='base']", "Tab")
    page.wait_for_selector("p.sentence:has-text('Ready to create')", timeout=15000)
    assert (
        page.locator("form[action$='/create'] button.primary").inner_text() == "Create"
    )
    # 그림의 단계를 눌러 고르고, 뒤에 하나 더하고, 옮기고, 지운다 — 그림과 steps.json 이 같다
    page.click("g[data-step='1']")
    page.wait_for_selector("h2:has-text('Step: verify')")
    page.click("button:has-text('+ Add step after')")
    page.wait_for_selector("h2:has-text('Step: step-8')")
    names = [s["name"] for s in _steps(board, room)]
    assert names[:3] == ["report", "verify", "step-8"]
    labels = page.locator("svg text").all_text_contents()
    assert labels.count("worker · not written") == 1
    assert page.locator("button:has-text('Create')").is_disabled()  # 쓰이지 않은 단계
    page.click("button:has-text('Move →')")
    page.wait_for_function(
        "document.querySelector('h2').textContent.includes('step-8')"
    )
    assert [s["name"] for s in _steps(board, room)][3] == "step-8"
    page.click("button:has-text('Remove')")
    page.wait_for_selector("p.sentence:has-text('Ready to create')", timeout=15000)
    assert "step-8" not in [s["name"] for s in _steps(board, room)]
    # 되돌림을 고르면 점선 호가 하나 는다
    page.goto(f"{board.url}draft/{room}/?sel=3", wait_until="load")  # review
    arcs = page.locator("path[stroke-dasharray='4 3']").count()
    page.check("input[name='back'][value='report']")
    page.wait_for_function(
        f"document.querySelectorAll(\"path[stroke-dasharray='4 3']\").length === {arcs + 1}"
    )
    assert _steps(board, room)[3]["back"] == ["report", "patch"]
    # 서술을 고치면 Create 가 꺼진다
    page.fill("textarea[name='about']", "Read the patch and nothing else.")
    page.press("textarea[name='about']", "Tab")
    page.wait_for_selector(
        "p.sentence .err:has-text('no prompt or script yet')", timeout=15000
    )
    assert page.locator("button:has-text('Create')").is_disabled()


def test_the_confirm_screen_opens_what_the_room_wrote(board, browser, tmp_path):
    page = browser.new_context().new_page()
    room = _new_flow(page, board)
    folder = board.cfg.workspace_for(room) / "draft"
    script = folder / "flow" / "scripts" / "ci-steps"
    script.write_text(script.read_text() + "# written by the room\n")
    page.goto(f"{board.url}draft/{room}/create", wait_until="load")
    own = page.locator("details:has(summary:has-text('flow/scripts/ci-steps'))")
    tmpl = page.locator("details:has(summary:has-text('flow/scripts/gerrit-push'))")
    assert own.evaluate("d => d.open") and not tmpl.evaluate("d => d.open")
    assert own.locator(".chip").inner_text() == "written by the room"
    assert tmpl.locator(".chip").inner_text() == "template"
