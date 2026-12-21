"""표준 입출력의 인코딩과 글자 입출력의 인코딩 값 (Windows 4단계 인코딩 묶음 — agent-cli 의 같은 이름 시험과 같은 모양).

세 진입점(``agent-board`` = `app.main`, ``python -m agent_board.flow``, ``scripts/migrate_short_post_ids.py``)이 무엇을 찍기 전에 `osdep.utf8_stdio()` 를
부른다. Windows 는 stdin·stdout·stderr 를 ``reconfigure(encoding="utf-8")`` 하고(그 메서드가 있는 것만), POSIX 는
아무것도 하지 않는다. Windows 의 `TEXT_ENCODING` 은 ``"utf-8"``, POSIX 는 None. 테스트는 OS 를 물어 그 OS 의 값을 본다.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from agent_board import osdep

PKG = Path(__file__).resolve().parent.parent / "agent_board"


class _Stream:
    def __init__(self):
        self.calls: list[dict] = []

    def reconfigure(self, **kw):
        self.calls.append(kw)


def _streams(monkeypatch):
    got = {name: _Stream() for name in ("stdin", "stdout", "stderr")}
    for name, s in got.items():
        monkeypatch.setattr(sys, name, s)
    return got


def _first_call(body: list[ast.stmt]) -> str:
    """문장들 가운데 처음으로 부르는 것(import·docstring 은 건너뛴다) — ``osdep.utf8_stdio`` 처럼."""
    for node in body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            return ast.unparse(node.value.func)
        if isinstance(node, (ast.Import, ast.ImportFrom)) or (
            isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        ):
            continue
        return ast.unparse(node).splitlines()[0]
    return ""


def test_the_board_entry_point_calls_utf8_stdio_first():
    tree = ast.parse((PKG / "app.py").read_text(encoding="utf-8"))
    (main,) = [
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"
    ]
    assert _first_call(main.body) == "osdep.utf8_stdio"


def test_the_migration_script_calls_utf8_stdio_first():
    script = PKG.parent / "scripts" / "migrate_short_post_ids.py"
    tree = ast.parse(script.read_text(encoding="utf-8"))
    (main,) = [
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"
    ]
    assert _first_call(main.body) == "osdep.utf8_stdio"


def test_the_flow_entry_point_calls_utf8_stdio_first():
    tree = ast.parse((PKG / "flow" / "__main__.py").read_text(encoding="utf-8"))
    assert _first_call(tree.body) == "osdep.utf8_stdio"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 의 값")
def test_posix_leaves_the_streams_alone_and_names_no_encoding(monkeypatch):
    got = _streams(monkeypatch)
    osdep.utf8_stdio()
    assert all(s.calls == [] for s in got.values())
    assert osdep.TEXT_ENCODING is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 의 값")
def test_windows_reconfigures_the_streams_that_can(monkeypatch):
    got = _streams(monkeypatch)
    monkeypatch.setattr(sys, "stderr", object())  # reconfigure 가 없는 것은 건너뛴다
    osdep.utf8_stdio()
    assert got["stdin"].calls == [{"encoding": "utf-8"}]
    assert got["stdout"].calls == [{"encoding": "utf-8"}]
    assert osdep.TEXT_ENCODING == "utf-8"
