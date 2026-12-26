"""저장소를 함께 쓰는 건의 배차 바퀴(v1.73.0) — 복사 없이 방을 만들고, 앞으로 다시 들어오면 새 방, 닫히면 모두 지운다.

보드는 진짜다(`test_flow_files_lap.LiveBoard`). 방만 가짜라 모델을 부르지 않고, 방이 만들 브랜치는 시험이 만든다."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from test_app import BOARD_URL
from test_flow_files_lap import _close, lab, screen  # noqa: F401
from test_flow_repo import _branch, project, section, share, vote  # noqa: F401
from test_repo import git

from agent_board.flow import serve


@pytest.fixture
def n(lab, project) -> int:  # noqa: F811
    """새 건 하나 — 방들이 만들 브랜치가 모두 있다."""
    n = share(lab, project)
    for step in ("read-A", "read-B", "design-A", "design-B", "build-A", "build-A-2"):
        _branch(project, f"{n}-{step}")
    return n


def ids(lab, step: str = "") -> list[str]:  # noqa: F811
    posts = lab.board.of_the_flow()
    return [p.post_id for p in posts if step in ("", p.flow["step"])]


def test_rooms_start_with_nothing_but_their_text(lab, n, project) -> None:  # noqa: F811
    lab.woken("read/A", "read/B")
    for post in lab.board.of_the_flow():
        ws = lab.board.ws(post.post_id)
        assert {p.name for p in ws.iterdir()} == {".agent-cli", "STEP.md", "tmp"}
        who = f"read/{post.flow['entrant']}"
        assert section(lab, who, n) in (ws / "STEP.md").read_text()
        assert post.flow["since"] == 0


def test_back_is_the_same_room_and_forward_is_a_new_one(lab, n) -> None:  # noqa: F811
    lab.read(n)
    lab.design(n)
    designs = ids(lab, "design")
    lab.build(n, "design")
    (old,) = ids(lab, "build")
    lab.woken("design/A", "design/B")
    assert ids(lab, "design") == designs
    vote(lab, n, "AA")
    lab.woken("build/A")
    (new,) = ids(lab, "build")
    assert new != old and not lab.board.ws(old).exists()
    text = (lab.board.ws(new) / "STEP.md").read_text()
    assert "-b flow/t-1-build-A-2 flow/t-1-design-A\n" in text


@pytest.mark.parametrize("how", ["accept", "drop"])
def test_a_closed_task_leaves_no_room_and_no_post(lab, n, project, how) -> None:  # noqa: F811
    lab.read(n)
    lab.design(n)
    lab.build(n, "you")
    lab.human(n, how, **({"note": "no"} if how == "drop" else {}))
    assert lab.lap() == "Nothing to do — add a task"
    assert ids(lab) == [] and lab.board.plain() == {}
    assert "flow/t-1-build-A" in git(project, "branch")


def test_a_modified_flow_does_not_move_where_a_room_started(lab, n) -> None:  # noqa: F811
    """건이 되돌아온 방의 `STEP.md` 를 Modify 가 다시 써도 갈라진 곳은 그대로다."""
    lab.read(n)
    lab.design(n)
    lab.build(n, "design")
    lab.woken("design/A", "design/B")
    room = lab.board.ws(ids(lab, "design")[0]) / "STEP.md"
    was = room.read_text()
    (lab.dir / "state" / "started").unlink()
    flow = {**serve.board(lab.board.url, "GET", "/api/flows/t")["flow"], "rules": "X."}
    c = TestClient(lab.board.app, base_url=BOARD_URL)
    r = c.post("/f/t/modify", json=flow, headers={"Origin": BOARD_URL})
    assert r.status_code == 200, r.text
    assert room.read_text() == f"{was}\n## Rules for every step\n\nX.\n"
