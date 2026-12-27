"""wiki(v1.77.0) 앞의 고정 시험 — 흐름의 정의·프리셋·Modify·노브가 `wiki` 를 모르던 때의 값에서 시작해, 바뀐 줄만 뒤집는다."""

from __future__ import annotations

import copy

import pytest
from test_flow_engine import FLOW
from test_flow_modify import (  # noqa: F401
    ORIGIN,
    _on_disk,
    bench,
    board,
)

from agent_board import knobs_spec
from agent_board.flow.definition import as_preset, problem

WIKI = {"wiki": "shop", "tidy": False}
ROW = {"name": "wiki", "flag": "--wiki", "kind": "text", "pattern": "[a-z]+"}


def test_a_bad_wiki_name_is_refused() -> None:
    said = "The wiki name uses lowercase letters, digits and hyphens."
    for name in ("No Good", "", None, 3):
        assert problem({**FLOW, "wiki": name}) == said
    said = "The flow's tidy is true or false."
    assert problem({**FLOW, "wiki": "shop", "tidy": "no"}) == said
    assert problem({**FLOW, **WIKI}) is None


def test_a_preset_does_not_keep_the_wiki() -> None:
    assert as_preset({**copy.deepcopy(FLOW), **WIKI}).keys() == {"rules", "steps"}


def test_modify_takes_the_wiki_and_takes_it_away(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    for new in ({**FLOW, **WIKI}, FLOW):
        r = c.post("/f/t/modify", json=new, headers=ORIGIN)
        assert r.status_code == 200 and _on_disk(bench) == new


def test_a_text_knob_fits_its_pattern() -> None:
    assert knobs_spec.validate([ROW], {"wiki": " shop "}) == {"wiki": "shop"}
    assert knobs_spec.validate([ROW], {"wiki": ""}) == {}
    with pytest.raises(ValueError, match=r"wiki: 'No Good' does not match \[a-z\]\+"):
        knobs_spec.validate([ROW], {"wiki": "No Good"})


def test_there_is_a_wiki_screen(board) -> None:  # noqa: F811
    _cfg, _store, c = board
    assert "<div id='wiki'></div>" in c.get("/wiki").text
    assert c.get("/api/wikis").json() == []
