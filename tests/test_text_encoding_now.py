"""다른 프로그램의 출력·남이 쓴 글을 읽는 자리의 인코딩 — 지금 값 고정 (Windows 4단계 인코딩 묶음).

agent-cli·흐름 엔진(자식 프로세스)의 출력과 흐름 인스턴스의 로그는 인코딩을 정하지 않고 읽는다(로캘의 인코딩).
POSIX 에서는 그 값이 바뀌지 않아야 한다 — 넘어가는 ``encoding`` 이 ``None`` 이다(`osdep.TEXT_ENCODING` 으로 옮긴 뒤에도
POSIX 는 ``None``). 프로그램은 띄우지 않고 ``subprocess.run``·``Path.read_text`` 에 넘어간 인자만 본다.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
from types import SimpleNamespace

import pytest

from agent_board import flow_modify, flows, instances, knobs_spec
from agent_board.flow import dispatch

#: autouse 픽스처(conftest)가 ``knobs_spec.load`` 를 가짜로 바꾸기 전, import 때의 원본
_REAL_LOAD = knobs_spec.load

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX 의 값을 본다")


@pytest.fixture
def runs(monkeypatch) -> list[dict]:
    """``subprocess.run`` 에 넘어간 키워드들 — 답은 성공(빈 출력)."""
    seen: list[dict] = []

    def run(argv, **kw):
        seen.append(kw)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    return seen


def _unspecified(kws: list[dict]) -> bool:
    return bool(kws) and all(
        kw.get("text") is True and kw.get("encoding") is None for kw in kws
    )


def test_agent_cli_version_is_read_without_an_encoding(runs):
    instances.cli_version("/nowhere/agent-cli-for-encoding-test")
    assert len(runs) == 1 and _unspecified(runs)


def test_agent_cli_knobs_are_read_without_an_encoding(runs):
    _REAL_LOAD("/nowhere/agent-cli-for-encoding-test")
    assert len(runs) == 1 and _unspecified(runs)


def test_engine_output_is_read_without_an_encoding(tmp_path, monkeypatch, runs):
    monkeypatch.setenv(dispatch.FLOWS_ENV, str(tmp_path))
    dispatch.command("t", "view")
    assert len(runs) == 1 and _unspecified(runs)


def test_step_text_is_read_without_an_encoding(tmp_path, runs):
    flow_modify.step_text(SimpleNamespace(flows_root=tmp_path), "t", "write", "A")
    assert len(runs) == 1 and _unspecified(runs)


def test_the_instance_log_is_read_without_an_encoding(tmp_path, monkeypatch):
    seen: list[dict] = []
    real = pathlib.Path.read_text

    def read_text(self, *args, **kw):
        seen.append(kw)
        return real(self, *args, **kw)

    monkeypatch.setattr(pathlib.Path, "read_text", read_text)
    log = tmp_path / "serve.log"
    log.write_bytes(b"one\ntwo\n")
    assert flows._last_line(log) == "two"
    assert len(seen) == 1 and seen[0].get("encoding") is None
    assert seen[0].get("errors") == "replace"
