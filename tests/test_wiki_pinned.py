"""wiki(v1.77.0) 앞의 고정 시험 — 흐름의 정의·프리셋·Modify·노브가 `wiki` 를 모르던 때의 값에서 시작해, 바뀐 줄만 뒤집는다."""

from __future__ import annotations

import copy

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


def test_a_bad_wiki_name_is_not_looked_at() -> None:
    assert problem({**FLOW, "wiki": "No Good"}) is None
    assert problem({**FLOW, "tidy": "no"}) is None


def test_a_preset_keeps_the_wiki() -> None:
    assert as_preset({**copy.deepcopy(FLOW), **WIKI}).keys() == {
        "rules",
        "steps",
        *WIKI,
    }


def test_modify_does_not_take_the_wiki(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    r = c.post("/f/t/modify", json={**FLOW, **WIKI}, headers=ORIGIN)
    assert r.status_code == 200 and _on_disk(bench) == FLOW


def test_a_text_knob_takes_anything() -> None:
    assert knobs_spec.validate([ROW], {"wiki": "No Good"}) == {"wiki": "No Good"}


def test_there_is_no_wiki_screen(board) -> None:  # noqa: F811
    _cfg, _store, c = board
    assert [c.get(u).status_code for u in ("/wiki", "/api/wikis")] == [404, 404]
