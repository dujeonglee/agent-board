"""흐름이 가리키는 wiki 의 폴더(v1.79.2) — 흐름을 Start 하면 빈 폴더가 생긴다."""

from __future__ import annotations

import pytest
from test_flow_engine import FLOW, Bench
from test_flow_rewake import Laps
from test_flow_serve import Serve

pytestmark = pytest.mark.usefixtures("side_spec")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    laps = Laps(Bench(tmp_path, {**FLOW, "wiki": "shop"}), monkeypatch)
    laps.inst.switch(False)
    yield laps
    laps.board.close()


def test_start_makes_no_folder(lab, wiki_root) -> None:
    lab.inst.switch(True)
    assert not wiki_root.exists()


def test_a_wiki_changed_while_stopped(tmp_path) -> None:
    """Modify 는 인스턴스를 다시 띄우지 않는다 — 떠 있는 프로세스가 다음 Start 에 새 이름을 본다."""
    bench = Bench(tmp_path, FLOW)
    bench.env["HOME"] = bench.env["USERPROFILE"] = str(tmp_path / "home")
    s = Serve(bench)
    try:
        bench.write_flow({**FLOW, "wiki": "shop"})
        assert s.call("POST", "/start")[0] == 303
        assert not (tmp_path / "home" / ".agent-cli").exists()
    finally:
        s.close()
