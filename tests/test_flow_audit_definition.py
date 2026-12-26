"""감사 모델(`auditor`)이 정의·프리셋·고치기에서 어떻게 다뤄지는가 (v1.70.0)."""

from __future__ import annotations

import json

import pytest
from test_flow_engine import FLOW
from test_flow_modify import (  # noqa: F401
    ORIGIN,
    _edited,
    _on_disk,
    bench,
    board,
)

from agent_board.flow.definition import problem

AUDITOR = {"endpoint": "local", "model": "m", "thinking": "on"}


@pytest.mark.parametrize("auditor", [AUDITOR, {}, None, "m"])
def test_the_definition_does_not_look_at_the_auditor(auditor) -> None:
    assert problem({**FLOW, "auditor": auditor}) is None


def test_a_long_name_with_an_auditor() -> None:
    assert problem({**FLOW, "name": "a" * 40, "auditor": AUDITOR}) is None


def test_save_as_preset_with_an_auditor(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    bench.write_flow({**FLOW, "auditor": AUDITOR})
    c.post("/f/t/save-preset", headers=ORIGIN)
    saved = json.loads((bench.dir.parent / ".presets" / "t.json").read_text())
    assert saved["auditor"] == AUDITOR


def test_modify_with_an_auditor(board, bench) -> None:  # noqa: F811
    _cfg, _store, c = board
    r = c.post("/f/t/modify", json={**_edited(), "auditor": AUDITOR}, headers=ORIGIN)
    assert r.status_code == 200 and "auditor" not in _on_disk(bench)
