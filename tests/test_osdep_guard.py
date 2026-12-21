"""글자 입출력 가드 — 인코딩과 줄바꿈을 적는다 (Windows 4단계 인코딩 묶음 — agent-cli ``tests/test_osdep_guard.py`` 의
같은 검사를 그대로 옮긴 것).

``agent_board/osdep`` 밖에서 (1) 글자로 읽고 쓰는 곳은 ``encoding`` 을 적는다 — 보드가 쓰고 읽는 파일·agent-cli 가 쓴
파일·딸려 온 글은 ``"utf-8"``, 다른 프로그램의 출력과 남이 쓴 글은 ``osdep.TEXT_ENCODING``. (2) 글자 모드로 쓰는 곳은
``newline="\\n"`` 을 적는다 — Windows 에서도 LF(POSIX 는 결과가 같다). 읽기의 줄 끝 바꾸기(universal newlines)는
그대로 둔다. AST 로만 본다.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent / "agent_board"
OSDEP = PKG / "osdep"

_MODE = re.compile(r"[rwxabt+]+")  # 파일 모드의 글자
_OPEN_KWS = frozenset(
    {"mode", "buffering", "encoding", "errors", "newline"}
)  # Path.open 의 인자


def _mode_str(node) -> str | None:
    """파일 모드로 읽히는 문자열 상수(``"r"``·``"wb"``…) — 아니면 None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value if _MODE.fullmatch(node.value) else None
    return None


def _file_open(node: ast.Call) -> str | None:
    """파일 열기면 그 모드(없으면 ``"r"``), 아니면 None. 파일 열기로 보는 것: 내장 ``open(…)``, ``os.fdopen(fd, mode)``,
    그리고 ``X.open(…)`` 가운데 첫 위치 인자가 파일 모드 문자열이거나 위치 인자 없이 ``Path.open`` 의 키워드만 주는 것.
    그 밖의 ``.open(x)`` 는 다른 메서드다. ``open(os.devnull, …)`` 는 글자를 담지 않아 None."""
    kws = {k.arg: k.value for k in node.keywords}
    fn = node.func
    name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
    mode: str | None = None
    if isinstance(fn, ast.Name) and name == "open":
        first = node.args[0] if node.args else None
        if (
            isinstance(first, ast.Attribute)
            and isinstance(first.value, ast.Name)
            and (first.value.id, first.attr) == ("os", "devnull")
        ):
            return None
        mode = _mode_str(node.args[1]) if len(node.args) > 1 else None
    elif isinstance(fn, ast.Attribute) and name == "fdopen":
        mode = _mode_str(node.args[1]) if len(node.args) > 1 else None
    elif (
        isinstance(fn, ast.Attribute)
        and name == "open"
        and not (isinstance(fn.value, ast.Name) and fn.value.id == "os")
    ):
        if node.args and _mode_str(node.args[0]) is not None:
            mode = _mode_str(node.args[0])
        elif not (not node.args and set(kws) <= _OPEN_KWS):
            return None
    else:
        return None
    if "mode" in kws:
        mode = _mode_str(kws["mode"])
    return mode or "r"


def _newline_violations(path: Path) -> list[str]:
    """줄바꿈 — 글자 모드로 쓰는 곳은 모두 ``newline="\\n"``(OS 와 무관 — `osdep` 을 거치지 않는다). ``X.write_text(…)``, 그리고
    쓰기·덧붙이기·만들기 모드(``w``·``a``·``x``·``+``)의 글자 모드 파일 열기(:func:`_file_open`)에 ``newline`` 이 없으면."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if any(k.arg == "newline" for k in node.keywords):
            continue
        fn = node.func
        if isinstance(fn, ast.Attribute) and fn.attr == "write_text":
            found.append((node.lineno, "write_text() without newline"))
            continue
        mode = _file_open(node)
        if mode is not None and "b" not in mode and set(mode) & set("wax+"):
            found.append(
                (node.lineno, f"{ast.unparse(fn)}() writes text without newline")
            )
    return [f"{line}: {what}" for line, what in sorted(found)]


def _encoding_violations(path: Path) -> list[str]:
    """인코딩 — 글자 입출력은 인코딩을 적는다(우리가 쓴 파일은 ``"utf-8"``, 그 밖은 ``osdep.TEXT_ENCODING``).

    - ``X.read_text(…)``·``X.write_text(…)``: ``encoding`` 이 없으면(키워드로도 자리로도).
    - 파일 열기: 내장 ``open(…)``, ``os.fdopen(fd, mode)``, 그리고 ``X.open(…)`` 가운데 첫 위치 인자가 파일 모드 문자열이거나,
      위치 인자 없이 ``Path.open`` 의 키워드(``mode``·``buffering``·``encoding``·``errors``·``newline``)만 주는 것(없어도 된다). 그 밖의 ``.open(x)`` 는 다른 메서드다(``actor.open``·``kind.open``·
      ``session.open``·``self._book.open``·``Image.open``·``webbrowser.open``·``os.open``). 모드에 ``b`` 가 없으면 글자 —
      ``encoding`` 이 있어야 한다. ``open(os.devnull, …)`` 는 글자를 담지 않아 넘긴다.
    - ``subprocess.<함수>(…)`` 가 ``text=``·``universal_newlines=`` 를 참으로 주면 ``encoding`` 이 있어야 한다(다른 함수의
      ``text=`` 인자는 글이지 모드가 아니다)."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kws = {k.arg: k.value for k in node.keywords}
        has_enc = "encoding" in kws
        fn = node.func
        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", None)
        if isinstance(fn, ast.Attribute) and name in ("read_text", "write_text"):
            slot = 0 if name == "read_text" else 1  # 자리로 준 encoding
            if not has_enc and len(node.args) <= slot:
                found.append((node.lineno, f"{name}() without encoding"))
            continue
        mode = _file_open(node)
        if mode is not None:
            if "b" not in mode and not has_enc:
                found.append(
                    (node.lineno, f"{ast.unparse(fn)}() in text mode without encoding")
                )
            continue
        text = kws.get("text", kws.get("universal_newlines"))
        if (
            isinstance(fn, ast.Attribute)
            and isinstance(fn.value, ast.Name)
            and fn.value.id == "subprocess"
            and text is not None
            and not (isinstance(text, ast.Constant) and not text.value)
            and not has_enc
        ):
            found.append((node.lineno, "text= without encoding"))
    return [f"{line}: {what}" for line, what in sorted(found)]


def test_text_io_names_its_encoding_and_newline():
    bad = []
    for path in sorted(PKG.rglob("*.py")):
        if OSDEP in path.parents:
            continue
        bad += [
            f"{path.relative_to(PKG.parent)}:{v}"
            for v in _encoding_violations(path) + _newline_violations(path)
        ]
    assert not bad, (
        '글자 입출력은 encoding 을, 글자 쓰기는 newline="\\n" 을 적는다:\n'
        + "\n".join(bad)
    )


def test_the_guard_sees_each_text_io_shape(tmp_path):
    """인코딩 — 모양마다 하나씩, 그리고 지나가는 것(인코딩을 적은 것·이진·다른 open 메서드·os.devnull)."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "import os, subprocess\n"
        "from pathlib import Path\n"
        "p = Path('x')\n"
        "p.read_text()\n"  # 4
        "p.read_text(errors='replace')\n"  # 5
        "p.write_text('a')\n"  # 6
        "open('f')\n"  # 7
        "open('f', 'w')\n"  # 8
        "p.open('a')\n"  # 9
        "p.open()\n"  # 10
        "os.fdopen(3, 'w')\n"  # 11
        "subprocess.run(['x'], text=True)\n"  # 12
        "subprocess.run(['x'], universal_newlines=True)\n"  # 13
        "p.read_text(encoding='utf-8')\n"
        "p.read_text('utf-8')\n"
        "p.write_text('a', encoding=None)\n"
        "open('f', 'rb')\n"
        "p.open('wb')\n"
        "p.open(mode='rb')\n"
        "os.fdopen(3, 'wb')\n"
        "open(os.devnull, 'w')\n"
        "open('f', 'w', encoding='utf-8')\n"
        "subprocess.run(['x'], text=True, encoding=None)\n"
        "subprocess.run(['x'], text=False)\n"
        "subprocess.run(['x'], capture_output=True)\n"
        "actor.open(got)\n"
        "deliver('main', text='report')\n"
        "session.open('http://x', budget=1)\n"
        "os.open('f', os.O_RDONLY)\n"
        "p.open(encoding='utf-8')\n"
        "p.open(errors='replace')\n",
        encoding="utf-8",
    )
    assert (
        _encoding_violations(sample)
        == [
            "4: read_text() without encoding",
            "5: read_text() without encoding",
            "6: write_text() without encoding",
            "7: open() in text mode without encoding",
            "8: open() in text mode without encoding",
            "9: p.open() in text mode without encoding",
            "10: p.open() in text mode without encoding",
            "11: os.fdopen() in text mode without encoding",
            "12: text= without encoding",
            "13: text= without encoding",
            "31: p.open() in text mode without encoding",  # 위치 인자 없는 Path.open 의 errors= 만
        ]
    )


def test_the_guard_sees_each_text_write_shape(tmp_path):
    """줄바꿈 — 글자 모드로 쓰는 모양마다 하나씩, 그리고 지나가는 것(newline 을 적은 것·읽기·이진·os.devnull·다른 open)."""
    sample = tmp_path / "sample.py"
    sample.write_text(
        "import os\n"
        "from pathlib import Path\n"
        "p = Path('x')\n"
        "p.write_text('a', encoding='utf-8')\n"  # 4
        "open('f', 'w', encoding='utf-8')\n"  # 5
        "open('f', 'a', encoding='utf-8')\n"  # 6
        "p.open('x', encoding='utf-8')\n"  # 7
        "os.fdopen(3, 'w', encoding='utf-8')\n"  # 8
        "open('f', 'r+', encoding='utf-8')\n"  # 9
        "p.open(mode='w', encoding='utf-8')\n"  # 10
        "p.write_text('a', encoding='utf-8', newline='\\n')\n"
        "open('f', 'w', encoding='utf-8', newline='\\n')\n"
        "open('f', encoding='utf-8')\n"
        "p.open(encoding='utf-8')\n"
        "open('f', 'wb')\n"
        "os.fdopen(3, 'ab')\n"
        "open(os.devnull, 'w')\n"
        "actor.open(got)\n",
        encoding="utf-8",
    )
    assert _newline_violations(sample) == [
        "4: write_text() without newline",
        "5: open() writes text without newline",
        "6: open() writes text without newline",
        "7: p.open() writes text without newline",
        "8: os.fdopen() writes text without newline",
        "9: open() writes text without newline",
        "10: p.open() writes text without newline",
    ]
