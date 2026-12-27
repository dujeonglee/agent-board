"""글을 고르지 않은 건의 고정 시험 — 일을 글에서 시작할 수 있게 되어도(v1.67.0) 그런 건은 그대로다.

값은 v1.66.0 의 것을 그대로 적은 것이다. 바퀴는 이 프로세스에서 한 번씩 돌린다(엔진은 `Bench` 의 사본)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_flow_engine import Bench
from test_flow_serve import RoomBoard

from agent_board.flow.serve import Instance


@pytest.fixture
def bench(tmp_path: Path, monkeypatch) -> Bench:
    bench = Bench(tmp_path)
    for k, v in bench.env.items():
        monkeypatch.setenv(k, v)
    (bench.dir / "state").mkdir()
    (bench.dir / "state" / "started").touch()
    return bench


@pytest.fixture
def board(bench: Bench):
    rb = RoomBoard(bench.tmp / "ws")
    yield rb
    rb.close()


def _calls(rb: RoomBoard) -> list[str]:
    """지난번에 물은 뒤의 요청들 — 목록 읽기는 뺀다."""
    got = [r for r in rb.requests if r != "GET /api/posts"]
    rb.requests.clear()
    return got


def test_an_empty_room_is_made_opened_and_woken_in_one_lap(
    bench: Bench, board: RoomBoard
) -> None:
    n = bench.new()
    assert Instance("t", board.url, "").lap() == "Woke #1 write"
    assert _calls(board) == [
        "POST /api/posts",
        "POST /api/posts/p1/open",
        "GET p1:/api/health",
        "POST p1:/api/input",
    ]
    assert board.bodies["/api/posts"] == {
        "topic": "t #1 write",
        "knobs": {
            "model": "m",
            "auto_approve": True,
            "thinking": "off",
            "tools_off": "",
        },
        "endpoint": "local",
        "flow": {"name": "t", "step": "write", "entrant": "A", "case": n},
    }


def test_a_step_entered_again_wakes_the_same_room_forward_and_back(
    bench: Bench, board: RoomBoard
) -> None:
    n = bench.new()
    inst = Instance("t", board.url, "")
    assert inst.lap() == "Woke #1 write"
    bench.send("write", n)
    assert inst.lap() == "Woke #1 review"
    bench.send("review", n, "write")
    _calls(board)
    assert inst.lap() == "Woke #1 write"
    bench.send("write", n)
    assert inst.lap() == "Woke #1 review"
    assert _calls(board) == ["POST p1:/api/input", "POST p2:/api/input"]


def test_a_closed_tasks_rooms_are_all_deleted(bench: Bench, board: RoomBoard) -> None:
    n = bench.new()
    inst = Instance("t", board.url, "")
    inst.lap()
    bench.send("write", n)
    inst.lap()
    bench.send("review", n, "check")
    bench.human(n, "send", "you", note="ok")
    bench.human(n, "accept")
    _calls(board)
    assert inst.lap() == "Nothing to do — add a task"
    assert _calls(board) == ["DELETE /api/posts/p1", "DELETE /api/posts/p2"]


def test_the_ledger_of_1_66_is_read_as_it_is(bench: Bench) -> None:
    """v1.66.0 의 표 둘만 있는 장부 — 그 건은 끝까지 가고, 화면의 값에 새 칸이 없다."""
    db = bench.db()
    db.executescript(
        """
CREATE TABLE cases (
  n INTEGER PRIMARY KEY AUTOINCREMENT, state TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, case_n INTEGER NOT NULL REFERENCES cases(n),
  at TEXT NOT NULL, by TEXT NOT NULL, name TEXT NOT NULL, from_state TEXT NOT NULL,
  to_state TEXT NOT NULL, note TEXT NOT NULL);
INSERT INTO cases VALUES (1, 'review', 'Old', '# Old', '2026-12-25T00:00:00+09:00');
INSERT INTO events VALUES (1, 1, '2026-12-25T00:00:01+09:00', 'write', 'write send',
  'write', 'review', 'done');
"""
    )
    db.close()
    (case,) = bench.view()["steps"][1]["cases"]
    assert set(case) == {"n", "title", "state", "noted"}
    bench.send("review", 1, "check")
    bench.human(1, "send", "you", note="ok")
    bench.human(1, "accept")
    assert bench.state(1) == "closed"
    assert "accepted" not in bench.view() and "files" not in bench.view_case(1)
