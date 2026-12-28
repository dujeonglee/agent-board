"""마지막 단계가 건을 닫는다 — 사람이든 모델이든(v1.79.0). 모델인 마지막 단계의 방은 `flow accept FILE` 로 닫는다."""

from __future__ import annotations

import pytest
from test_flow_engine import FLOW, Bench
from test_flow_files import Log


@pytest.fixture
def bench(tmp_path) -> Bench:
    return Bench(tmp_path)


def test_a_step_that_closes_passes_no_files() -> None:
    """건을 닫은 모델의 방은 파일을 넘긴 것으로 세지 않는다 — 결과는 그 앞에 보낸 방이다."""
    log = Log()
    log.merge("build")
    log.add("build", "send", "design")
    log.add("design", "accept", "closed")
    assert log.files()[0] == "build"


def test_step_md_does_not_name_the_wiki(bench: Bench) -> None:
    plain = bench.ok("step-text", step="write")
    bench.write_flow({**FLOW, "wiki": "shop"})
    assert bench.ok("step-text", step="write") == plain
