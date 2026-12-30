"""흐름이 가리키는 wiki 의 폴더(v1.79.2) — 흐름을 Start 하면 빈 폴더가 생긴다."""

from __future__ import annotations

import pytest
from test_flow_engine import FLOW, Bench
from test_flow_rewake import Laps
from test_flow_serve import Serve

from agent_board.flow.serve import flow_page

pytestmark = pytest.mark.usefixtures("side_spec")


@pytest.fixture
def lab(tmp_path, monkeypatch):
    laps = Laps(Bench(tmp_path, {**FLOW, "wiki": "shop"}), monkeypatch)
    laps.inst.switch(False)
    yield laps
    laps.board.close()


def test_start_makes_an_empty_folder(lab, wiki_root) -> None:
    lab.lap()
    assert not wiki_root.exists()  # 멈춰 있는 동안에는 만들지 않는다
    lab.inst.switch(True)
    assert [p.name for p in wiki_root.iterdir()] == ["shop"]
    assert list((wiki_root / "shop").iterdir()) == []
    assert "wiki" not in lab.inst.state()


def test_a_wiki_that_is_there_stays_as_it_is(lab, wiki_root) -> None:
    page = wiki_root / "shop" / "ports.md"
    page.parent.mkdir(parents=True)
    page.write_text("8080")
    lab.inst.switch(True)
    assert list(page.parent.iterdir()) == [page] and page.read_text() == "8080"


def test_a_flow_without_a_wiki_makes_nothing(lab, wiki_root) -> None:
    lab.bench.write_flow(FLOW)
    lab.inst.switch(True)
    assert not wiki_root.exists() and "wiki" not in lab.inst.state()


def test_a_folder_that_cannot_be_made_is_said_and_the_flow_goes_on(lab, wiki_root) -> None:  # fmt: skip
    wiki_root.mkdir(parents=True)
    (wiki_root / "shop").write_text("in the way")
    n = lab.bench.new()
    lab.inst.switch(True)
    assert lab.lap() == f"Woke #{n} write"
    state = lab.inst.state()
    assert state["wiki"].startswith("Could not make the wiki folder: ")
    assert str(wiki_root / "shop") in state["wiki"]
    assert "Could not make the wiki folder: " in flow_page(state, "/f/t")
    (wiki_root / "shop").unlink()
    lab.inst.switch(True)
    assert "wiki" not in lab.inst.state() and (wiki_root / "shop").is_dir()


def test_a_wiki_changed_while_stopped(tmp_path) -> None:
    """Modify 는 인스턴스를 다시 띄우지 않는다 — 떠 있는 프로세스가 다음 Start 에 새 이름을 본다."""
    bench = Bench(tmp_path, FLOW)
    bench.env["HOME"] = bench.env["USERPROFILE"] = str(tmp_path / "home")
    s = Serve(bench)
    try:
        bench.write_flow({**FLOW, "wiki": "shop"})
        assert s.call("POST", "/start")[0] == 303
        assert (tmp_path / "home" / ".agent-cli" / "wikis" / "shop").is_dir()
    finally:
        s.close()
