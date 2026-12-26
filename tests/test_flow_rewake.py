"""깨운 방이 낼 것을 내지 않고 끝났을 때의 배차 바퀴(명세 7-4) — 모델 없이.

바퀴를 이 프로세스에서 한 번씩 돌린다(보드와 방은 `test_flow_serve.RoomBoard`). 유예를 0 으로 두어, 깨운 방은 다음 바퀴에
벌써 끝난 방이다. 유예와 겹치는 것(경합)은 `test_flow_serve` 가 진짜 시각으로 본다."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from test_flow_engine import Bench
from test_flow_merge import _wakes
from test_flow_serve import RoomBoard
from test_flow_vote import FLOW as VOTING
from test_flow_vote import Voting

from agent_board.flow import serve

FIRST = "Read STEP.md and run one cycle."
AGAIN = (
    "The last cycle ended without sending. If work is left, finish it; "
    "then run `flow next` and end the cycle as it says."
)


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


def test_a_room_that_did_not_vote_is_woken_once_more(voting: Laps) -> None:
    """표든 결과든 같은 규칙. 다시 깨우기 전의 방은 사람에게 보이지 않는다."""
    n = voting.bench.new()
    voting.bench.round(n, "A")
    assert voting.lap() == "Woke #1 design B; Woke #1 design C"
    assert voting.told("p1") == FIRST
    s = voting.inst.state()
    assert (s["need_you"], s["ended"]) == (0, {})
    assert s["entrants"]["1"].endswith("A voted · B waiting · C waiting")
    assert voting.lap() == "Woke #1 design B again; Woke #1 design C again"
    assert voting.told("p1") == voting.told("p2") == AGAIN
    for _ in range(2):
        assert voting.lap() == "Ended without sending: #1 design B"
    s = voting.inst.state()
    assert (s["need_you"], s["ended"]) == (1, {"1": "p1"})
    assert len(_wakes(voting.board)) == 4


def test_the_next_job_has_its_own_second_chance(one: Laps) -> None:
    n = one.bench.new()
    for _ in range(2):  # 되돌아온 write 는 할 일의 말이 같아도 새 일이다
        assert one.lap() == "Woke #1 write"
        assert one.told("p1") == FIRST
        assert one.lap() == "Woke #1 write again"
        assert one.told("p1") == AGAIN
        one.bench.send("write", n)
        assert one.lap() == "Woke #1 review"
        one.bench.send("review", n, "write")


def test_a_room_that_went_down_is_opened_and_then_woken(one: Laps) -> None:
    """띄운 것은 세지 않는다 — 말을 넣은 것만 센다."""
    one.bench.new()
    assert one.lap() == "Woke #1 write"
    for _ in range(2):
        one.board.created[0]["status"] = "idle"
        assert one.lap() == "Opening the room for #1 write"
    assert one.lap() == "Woke #1 write again"
    one.board.created[0]["status"] = "idle"
    assert one.lap() == "Ended without sending: #1 write"


def test_a_wake_that_did_not_reach_the_room_is_not_counted(one: Laps) -> None:
    one.bench.new()
    assert one.lap() == "Woke #1 write"
    one.board.refuse = {"POST p1:/api/input": (409, {"detail": "busy"})}
    assert one.lap() == "Could not wake #1 write: busy"
    one.board.refuse = {}
    assert one.lap() == "Woke #1 write again"


def test_a_new_room_in_place_of_a_deleted_one_gets_the_first_words(one: Laps) -> None:
    """새 방에는 앞의 런이 없다 — "The last cycle ended…" 는 거짓이 된다."""
    one.bench.new()
    assert one.lap() == "Woke #1 write"
    one.board.created[0]["flow"] = None  # 흐름의 방이 아니다
    assert one.lap() == "Woke #1 write"
    assert one.told("p2") == FIRST
    assert one.lap() == "Woke #1 write again"


def test_the_second_wake_goes_before_an_older_task(one: Laps) -> None:
    """시작한 건이 먼저다 — 건 1 이 되돌아왔어도 건 2 를 다시 깨운 뒤에 간다."""
    old = one.bench.new()
    one.bench.send("write", old)
    one.bench.send("review", old, "check")
    one.bench.new("# Second")
    assert one.lap() == "Woke #2 write · Waiting for you: 1 task(s)"
    one.bench.human(old, "send", "write", note="again")
    assert one.lap() == "Woke #2 write again"
    assert one.lap() == "Woke #1 write · Ended without sending: #2 write"
