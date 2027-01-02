"""옆 실행 — 보드가 `agent-cli` 를 새 임시 폴더에서 한 번 돌리는 길. :func:`run` 은 모델에게 한 번 묻고 그 답의 글을,
:func:`tidy` 와 :func:`commit` 은 wiki 를 정리하고 커밋하고 그 결과의 한 줄을, :func:`check` 는 wiki 에서 고칠 것을 돌려준다.

보드(`writer`, Wiki 화면)와 흐름 인스턴스(`flow.audit`·`flow.tidy`·`flow.goal`)가 함께 쓴다. 폴더와 프로세스는 부른 스레드 하나가 처음부터 끝까지
갖고, 다른 스레드는 ``stop`` 만 켠다. 폴더는 격리가 아니다 — 켜 둔 파일 도구가
폴더 밖에 닿는 것은 막지 않는다."""

from __future__ import annotations

import json
import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from agent_board import knobs_spec, osdep

END_S = 10  # 끝내라고 한 런이 스스로 정리하기를 기다리는 상한
TIDY_S = 1800  # wiki 정리 한 번의 시간 상한 — 메모 하나에 런이 하나씩 돈다
COMMIT_S = 30  # wiki 커밋 한 번의 시간 상한 — 모델을 부르지 않는다
CHECK_S = 10  # wiki 점검 한 번의 시간 상한 — 화면이 기다린다
LOOK_S = 0.1  # 런이 끝났는지, 멈추라고 했는지 보는 간격


class NoAnswer(Exception):
    """답이 없다 — 글은 부르는 쪽의 문장에 이어 붙일 까닭(마침표 없음)."""


class TooLong(NoAnswer):
    """시간 상한을 넘겨 끝냈다."""


def run(
    cli: str,
    who: dict,
    query: str,
    *,
    turns: int,
    seconds: float,
    stop: threading.Event,
    files: Mapping[str, str],
    tools: tuple[str, ...],
    writes: str,
) -> str:
    """``who``(``endpoint``·``model``·``thinking``)에게 ``query`` 를 묻는다 → 답의 글. 못 하면 :class:`NoAnswer`.

    ``files`` 는 모델이 읽을 것(이름 → 글), ``tools`` 는 켜 둘 도구(나머지는 모두 끈다), ``writes`` 는 모델이 답을 쓸 파일의 이름이다.
    ``stop`` 이 켜지면 런을 끝낸다. 돌아왔을 때 프로세스도 폴더도 남아 있지 않다."""
    listed = knobs_spec.by_name(knobs_spec.load(cli)).get("tools_off")
    if listed is None:
        raise NoAnswer(
            "agent-cli did not list its tools (it must be installed, 10.198.1 or newer)"
        )
    off = ",".join(name for name in listed["choices"] if name not in tools)
    try:
        place = Path(tempfile.mkdtemp(prefix="agent-board-run-"))
    except OSError as e:
        raise NoAnswer(f"agent-cli could not start: {e}") from None
    # 모델의 폴더 — 런의 출력은 그 밖(`place`)에 둔다
    work, log = place / "work", place / "run.log"
    answer = work / writes
    cmd = [
        *(cli, "run", "--endpoint", str(who["endpoint"]), "--model", str(who["model"])),
        *("--thinking", "on" if who.get("thinking") == "on" else "off"),
        *("--max-turns", str(turns), "--no-record-turns"),
        # 보드의 환경(`AGENT_CLI_AUDITOR`·`_WIKI`·`_TOOLS_OFF`·`_AUTO_APPROVE`)이 무엇이든 이대로다
        *("--no-auditor", "--wiki", "", "--tools-off", off, "--no-auto-approve", query),
    ]
    try:
        try:
            work.mkdir()
            for name, text in files.items():
                (work / name).parent.mkdir(exist_ok=True)
                (work / name).write_text(text, encoding="utf-8", newline="\n")
        except OSError as e:
            raise NoAnswer(f"agent-cli could not start: {e}") from None
        code, tail = _child(cmd, work, log, seconds, stop)
        if answer.is_file():
            return answer.read_text(encoding="utf-8", errors="replace")
        tail = f": {tail}" if tail else ""
        raise NoAnswer(f"there is no answer (agent-cli exit {code}{tail})")
    finally:
        osdep.remove_tree(place)


def tidy(cli: str, name: str, stop: threading.Event) -> str:
    """wiki ``name`` 을 정리한다(`agent-cli wiki tidy`) → 사람에게 보일 한 문장. 명령이 스스로 끝났으면 그 마지막 줄 그대로다 — 됐는지
    못 했는지 풀어 읽지 않는다(일부만 된 정리도 그 줄이 말한다)."""
    try:
        code, said = _alone([cli, "wiki", "tidy", name], TIDY_S, stop)
    except TooLong:
        return (
            f"The tidy of {name} was stopped after {TIDY_S // 60} minutes. Notes it had "
            "finished are in the pages; the rest wait for the next tidy."
        )
    except NoAnswer as e:
        return f"Could not tidy {name}: {e}."
    return said or f"Could not tidy {name}: agent-cli said nothing (exit {code})."


def commit(cli: str, name: str, message: str) -> str:
    """있는 wiki ``name`` 의 바뀐 문서를 커밋한다(`agent-cli wiki commit`) → 사람에게 보일 한 문장. 정리처럼 명령의 마지막 줄
    그대로다. 종료 코드 2 만 읽는다: wiki 가 있으니, 이 명령을 모르는 옛 agent-cli 다."""
    cmd = [cli, "wiki", "commit", name, "--message", message]
    try:
        code, said = _alone(cmd, COMMIT_S, threading.Event())
    except NoAnswer as e:
        return f"Could not commit {name}: {e}."
    if code == 2:
        return f"Could not commit {name}: agent-cli 10.199.0 or newer is needed."
    return said or f"Could not commit {name}: agent-cli said nothing (exit {code})."


def check(cli: str, name: str) -> dict:
    """있는 wiki ``name`` 을 점검한다(`agent-cli wiki check`) → ``{"problems": [문장], "notes": [문장]}``, 명령이 준 그대로. 못 했으면 그
    한 문장이 고칠 것이다. 종료 코드 2 는 :func:`commit` 처럼 이 명령을 모르는 옛 agent-cli 다."""
    try:
        cmd = [cli, "wiki", "check", name, "--json"]
        code, said = _alone(cmd, CHECK_S, threading.Event())
        if code != 2:
            return json.loads(said)
        why = "agent-cli 10.200.0 or newer is needed"
    except NoAnswer as e:
        why = str(e)
    except ValueError:  # 명령이 죽었다 — 그 마지막 줄
        why = f"agent-cli said {said or 'nothing'} (exit {code})"
    return {"problems": [f"Could not check {name}: {why}."], "notes": []}


def _alone(cmd: list[str], seconds: float, stop: threading.Event) -> tuple[int, str]:
    """새 임시 폴더에서 돌린다 → (종료 코드, 출력의 마지막 줄)."""
    try:
        place = Path(tempfile.mkdtemp(prefix="agent-board-run-"))
        try:
            return _child(cmd, place, place / "run.log", seconds, stop)
        finally:
            osdep.remove_tree(place)
    except OSError as e:
        raise NoAnswer(f"agent-cli could not start: {e}") from None


def _child(
    cmd: list[str], work: Path, log: Path, seconds: float, stop: threading.Event
) -> tuple[int, str]:
    """``work`` 에서 돌려 끝까지 기다린다 → (종료 코드, 출력의 마지막 줄)."""
    try:
        with log.open("wb") as out:
            child = subprocess.Popen(
                cmd,
                cwd=work,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                **osdep.group_popen_kwargs(),
            )
    except OSError as e:
        raise NoAnswer(f"agent-cli could not start: {e}") from None
    _wait(child, seconds, stop)
    said = log.read_text(encoding=osdep.TEXT_ENCODING, errors="replace")
    lines = said.strip().splitlines()
    return child.returncode, lines[-1].strip() if lines else ""


def _wait(child: subprocess.Popen, seconds: float, stop: threading.Event) -> None:
    """런이 스스로 끝나기를 기다린다. 멈추라고 하거나 시간을 넘기면 끝내고 :class:`NoAnswer`."""
    until = time.monotonic() + seconds
    while child.poll() is None:
        if stop.wait(LOOK_S):
            why = NoAnswer("it was stopped")
        elif time.monotonic() > until:
            why = TooLong(f"it did not finish in {seconds} seconds")
        else:
            continue
        osdep.terminate(child.pid)
        try:
            child.wait(timeout=END_S)
        except subprocess.TimeoutExpired:
            osdep.kill(child.pid)
            child.wait()
        raise why
