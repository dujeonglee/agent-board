"""보드가 시작할 때의 콘솔 안내 `osdep.console_note` (Windows 4단계 묶음 1).

POSIX 는 None 이라 시작 배너가 지금과 글자 그대로 같다. Windows 의 문장은 사용자 표면이라 영어다 — `windows.py` 를
import 하지 않고 AST 로 함수가 돌려주는 글자를 읽는다(주석·설명은 한글이라 파일 전체를 볼 수 없다).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from agent_board import osdep

WINDOWS = (
    Path(__file__).resolve().parent.parent / "agent_board" / "osdep" / "windows.py"
)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX 의 값을 본다")
def test_posix_prints_nothing():
    assert osdep.console_note() is None


def test_the_windows_note_is_one_english_sentence():
    tree = ast.parse(WINDOWS.read_text(encoding="utf-8"))
    (func,) = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "console_note"
    ]
    (ret,) = [n for n in ast.walk(func) if isinstance(n, ast.Return)]
    text = ast.literal_eval(ret.value)
    assert text and text.isascii()
