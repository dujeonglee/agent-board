"""옆 실행 — 보드가 모델에게 한 번 묻는 길: `agent-cli run` 을 새 임시 폴더에서 한 번 돌리고 그 답의 글을 돌려준다.

보드(`drafts`)와 흐름 인스턴스(`flow.audit`)가 함께 쓴다. 폴더와 프로세스는 :func:`run` 을 부른 스레드 하나가 처음부터 끝까지
갖고, 다른 스레드는 ``stop`` 만 켠다. 폴더는 격리가 아니다 — 모델이 폴더 밖을 읽는 것과 셸로 하는 일은 막지 않는다."""

from __future__ import annotations

import subprocess
import tempfile
import threading
import time
from collections.abc import Mapping
from pathlib import Path

from agent_board import osdep

END_S = 10  # 끝내라고 한 런이 스스로 정리하기를 기다리는 상한
LOOK_S = 0.1  # 런이 끝났는지, 멈추라고 했는지 보는 간격


class NoAnswer(Exception):
    """답이 없다 — 글은 부르는 쪽의 문장에 이어 붙일 까닭(마침표 없음)."""


def run(
    cli: str,
    who: dict,
    query: str,
    *,
    turns: int,
    seconds: float,
    stop: threading.Event,
    files: Mapping[str, str],
    writes: str | None,
) -> str:
    """``who``(``endpoint``·``model``·``thinking``)에게 ``query`` 를 묻는다 → 답의 글. 못 하면 :class:`NoAnswer`.

    ``files`` 는 모델이 읽을 것(이름 → 글). ``writes`` 는 모델이 답을 쓸 파일의 이름이고, None 이면 런의 끝내는 답이 답이다.
    ``stop`` 이 켜지면 런을 끝낸다. 돌아왔을 때 프로세스도 폴더도 남아 있지 않다."""
    try:
        place = Path(tempfile.mkdtemp(prefix="agent-board-run-"))
    except OSError as e:
        raise NoAnswer(f"agent-cli could not start: {e}") from None
    # 모델의 폴더 — 런의 출력과 끝내는 답은 그 밖(`place`)에 둔다
    work, log = place / "work", place / "run.log"
    answer = work / writes if writes else place / "answer.md"
    cmd = [
        *(cli, "run", "--endpoint", str(who["endpoint"]), "--model", str(who["model"])),
        *("--thinking", "on" if who.get("thinking") == "on" else "off"),
        *("--max-turns", str(turns), "--no-record-turns"),
        *([] if writes else ["--result-file", str(answer)]),
        # 보드의 환경(`AGENT_CLI_AUTO_APPROVE`)이 켜 두었어도 끈다
        *("--no-auto-approve", query),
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
            why = "it was stopped"
        elif time.monotonic() > until:
            why = f"it did not finish in {seconds} seconds"
        else:
            continue
        osdep.terminate(child.pid)
        try:
            child.wait(timeout=END_S)
        except subprocess.TimeoutExpired:
            osdep.kill(child.pid)
            child.wait()
        raise NoAnswer(why)
