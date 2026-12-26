"""흐름의 "바뀐 파일·차이 보기"(v1.68.0) — 일을 시작한 글의 폴더와 방의 폴더를 비교한다.

앞쪽은 `flow show` 가 무엇을 언제 숨기는가(지금 값 고정)이고, `flow diff` 가 그 판정을 함께 쓴다."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_flow_files import FLOW, part, start, vote
from test_flow_merge import Rooms


@pytest.fixture
def bench(tmp_path: Path) -> Rooms:
    return Rooms(tmp_path, FLOW)


def at_design(bench: Rooms, n: int) -> None:
    for e in "AB":
        part(bench, f"read/{e}", n)


def test_nothing_is_hidden_after_the_last_round(bench: Rooms) -> None:
    n = start(bench)
    at_design(bench, n)
    vote(bench, n, "AB")
    vote(bench, n, "BA")  # 상한(2 바퀴)까지 갈렸다 — 사람을 기다린다
    assert "a person picks the result" in bench.part("design/A", n, "x", code=2)
    seen = bench.as_("design/A", n, "show")
    assert seen == bench.ok("show", step="human", case=n)
    assert seen.count("## design/B — design vote A") == 1


def test_only_what_the_step_now_gathers_is_hidden(
    bench: Rooms,
) -> None:
    """건이 있는 단계의 것만 숨긴다 — 떠난 단계의 방은 그 단계의 것을 다 본다."""
    n = start(bench)
    at_design(bench, n)
    seen = bench.as_("read/A", n, "show")
    assert "## read/B — read part" in seen
    part(bench, "design/A", n)
    assert "## design/A" not in bench.as_("read/A", n, "show")
    assert "## design/A" in bench.as_("design/A", n, "show")
