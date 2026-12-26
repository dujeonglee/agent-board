"""깨운 방이 낼 것을 내지 않고 끝났을 때의 배차 바퀴(명세 7-4) — 모델 없이.

바퀴를 이 프로세스에서 한 번씩 돌린다(보드와 방은 `test_flow_serve.RoomBoard`). 유예를 0 으로 두어, 깨운 방은 다음 바퀴에
벌써 끝난 방이다. 유예와 겹치는 것(경합)은 `test_flow_serve` 가 진짜 시각으로 본다."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from test_flow_engine import Bench
from test_flow_serve import RoomBoard
from test_flow_vote import FLOW as VOTING
from test_flow_vote import Voting

from agent_board.flow import serve


class Laps:
    """흐름 하나(시작됨)와 가짜 보드, 그 인스턴스."""

    def __init__(self, bench: Bench, monkeypatch) -> None:
        for k, v in bench.env.items():
            monkeypatch.setenv(k, v)
        monkeypatch.setattr(serve, "WAKE_GRACE_SECONDS", 0)
        (bench.dir / "state").mkdir()
        (bench.dir / "state" / "started").touch()
        self.bench = bench
        self.board = RoomBoard(bench.tmp / "ws")
        self.inst = serve.Instance("t", self.board.url, "/f/t")

    def lap(self) -> str:
        return self.inst.lap()

    def told(self, post_id: str) -> str:
        """그 방이 마지막으로 받은 말."""
        return self.board.bodies[f"{post_id}:/api/input"]["content"]


@pytest.fixture
def one(tmp_path: Path, monkeypatch) -> Iterator[Laps]:
    """단계마다 모델 하나 — write → review → check(사람)."""
    laps = Laps(Bench(tmp_path), monkeypatch)
    yield laps
    laps.board.close()


@pytest.fixture
def voting(tmp_path: Path, monkeypatch) -> Iterator[Laps]:
    laps = Laps(Voting(tmp_path, VOTING), monkeypatch)
    yield laps
    laps.board.close()


def test_a_room_that_did_not_vote(voting: Laps) -> None:
    n = voting.bench.new()
    voting.bench.round(n, "A")
    assert voting.lap() == "Woke #1 design B; Woke #1 design C"
    assert voting.lap() == "Ended without sending: #1 design B"


def test_a_room_that_went_down(one: Laps) -> None:
    one.bench.new()
    assert one.lap() == "Woke #1 write"
    one.board.created[0]["status"] = "idle"
    assert one.lap() == "Ended without sending: #1 write"


def test_a_room_that_was_deleted(one: Laps) -> None:
    one.bench.new()
    assert one.lap() == "Woke #1 write"
    one.board.created[0]["flow"] = None  # 흐름의 방이 아니다
    assert one.lap() == "Ended without sending: #1 write"


def test_an_older_task_comes_back(one: Laps) -> None:
    old = one.bench.new()
    one.bench.send("write", old)
    one.bench.send("review", old, "check")
    one.bench.new("# Second")
    assert one.lap() == "Woke #2 write · Waiting for you: 1 task(s)"
    one.bench.human(old, "send", "write", note="again")
    assert one.lap() == "Woke #1 write · Ended without sending: #2 write"
