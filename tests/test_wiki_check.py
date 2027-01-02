"""Wiki 화면의 점검 (v1.87.0) — `agent-cli wiki check` 의 답을 그대로 싣는다. `agent-cli` 는 가짜다."""

from __future__ import annotations

import pytest
from test_flow_modify import bench, board  # noqa: F401
from test_side_run import SLEEP
from test_side_run import bench as side  # noqa: F401

from agent_board import side_run
from agent_board.side_run import check  # 픽스처 `no_wiki_check` 가 바꾸기 전의 것

FOUND = {"problems": ["a.md is empty."], "notes": ["No other page links to b.md."]}


@pytest.mark.parametrize("code", [0, 1])
def test_what_the_command_found(side, code) -> None:  # noqa: F811
    side.cli(f"print('a warning'); print(json.dumps({FOUND})); sys.exit({code})")
    assert check(str(side.tmp / "agent-cli"), "shop") == FOUND
    assert side.got()["args"] == ["wiki", "check", "shop", "--json"]
    assert side.nothing_left()


@pytest.mark.parametrize(
    "then,why",
    [
        ("print('No such command'); sys.exit(2)", "agent-cli 10.200.0 or newer is needed"),
        ("print('OSError: no'); sys.exit(1)", "agent-cli said OSError: no (exit 1)"),
        ("sys.exit(3)", "agent-cli said nothing (exit 3)"),
        (SLEEP, "it did not finish in 2 seconds"),
    ],
)  # fmt: skip
def test_why_it_could_not_check(side, monkeypatch, then, why) -> None:  # noqa: F811
    monkeypatch.setattr(side_run, "CHECK_S", 2)
    side.cli(then)
    got = check(str(side.tmp / "agent-cli"), "shop")
    assert got == {"problems": [f"Could not check shop: {why}."], "notes": []}
    assert side.nothing_left()


def test_without_agent_cli(side) -> None:  # noqa: F811
    (said,) = check("/nowhere/agent-cli", "shop")["problems"]
    assert said.startswith("Could not check shop: agent-cli could not start: ")


def test_the_screen_gets_it(board, wiki_root, monkeypatch) -> None:  # noqa: F811
    cfg, _store, c = board
    (wiki_root / "shop").mkdir(parents=True)
    asked = []
    monkeypatch.setattr(side_run, "check", lambda *a: asked.append(a) or FOUND)
    assert c.get("/api/wikis/shop").json()["check"] == FOUND
    assert asked == [(cfg.agent_cli_bin, "shop")]
