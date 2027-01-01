"""이 컴퓨터의 git 저장소 — 읽기는 git 을 실행하지 않고 파일로만 한다(보드·엔진·흐름 화면이 함께 쓴다). 못 읽으면 None.
git 을 실행하는 길은 :func:`call` 하나다: 닫힌 건의 빈 브랜치를 지울 때(:func:`drop_empty`), 커밋 하나의 파일을 다른 폴더에 풀 때(:func:`unpack`).

읽는 것은 셋이다: 지금 checkout 한 브랜치와 커밋(:func:`head`), 브랜치의 목록(:func:`branches`), 브랜치 하나의 커밋(:func:`commit_of`).
커밋이 하나도 없는 저장소와 ref 를 `reftable` 형식으로 두는 저장소는 읽지 못한다."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from agent_board import osdep

HASH = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")  # SHA-1, SHA-256
HEADS = "refs/heads/"
GIT_S = 30  # git 명령 하나의 시간 상한
UNPACK_S = 120  # 커밋을 푸는 명령의 상한 — 저장소가 크면 오래 걸린다
LOOK_S = 0.1  # 명령이 끝났는지, 멈추라고 했는지 보는 간격
END_S = 10  # 끝내라고 한 git 이 스스로 정리하기를 기다리는 상한


def _hash(text: str) -> str | None:
    text = text.strip()
    return text if HASH.fullmatch(text) else None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return ""


def commit_of(folder: Path, branch: str) -> str | None:
    """브랜치의 커밋, 없으면 None — 낱개 파일이 먼저다(`packed-refs` 는 묶은 뒤의 커밋을 모른다)."""
    git, ref = folder / ".git", HEADS + branch
    loose = _hash(_read(git / ref))
    if loose:
        return loose
    rows = (row.split(" ", 1) for row in _read(git / "packed-refs").splitlines())
    return next((_hash(row[0]) for row in rows if row[1:] == [ref]), None)


def branches(folder: Path) -> list[str]:
    """로컬 브랜치의 이름들, 이름순 — 커밋을 읽을 수 있는 것만."""
    git = folder / ".git"
    heads = git / "refs" / "heads"
    loose = {p.relative_to(heads).as_posix() for p in heads.rglob("*") if p.is_file()}
    rows = (row.split(" ", 1) for row in _read(git / "packed-refs").splitlines())
    packed = {r[1].removeprefix(HEADS) for r in rows if r[-1].startswith(HEADS)}
    names = (
        b for b in loose | packed if not b.endswith(".lock")
    )  # git 이 쓰는 중인 것
    return sorted(b for b in names if commit_of(folder, b))


def head(folder: Path) -> tuple[str, str] | None:
    """지금 checkout 한 (브랜치, 커밋) — 커밋을 바로 checkout 했으면 브랜치는 ""."""
    text = _read(folder / ".git" / "HEAD").strip()
    kind, _, branch = text.partition(HEADS)
    if kind != "ref: ":
        branch = ""
    commit = commit_of(folder, branch) if branch else _hash(text)
    return (branch, commit) if commit else None


def git(folder: str) -> str:
    """그 저장소에 하는 git 명령의 앞. 경로는 `/` 로 적는다 — Windows 의 방도 Git Bash 로 명령을 돌린다."""
    return f"git -C {shlex.quote(Path(folder).as_posix())}"


def drop_empty(folder: Path, branches: list[str], start: str) -> None:
    """``branches`` 가운데 커밋이 ``start`` 그대로인 것을 지운다. 못 하면 ``OSError`` 와 까닭.

    그 브랜치들의 worktree 가운데 폴더가 없어진 것의 기록을 먼저 지운다 — 남아 있으면 git 이 브랜치를 놓지 않는다. `git worktree
    prune` 은 쓰지 않는다: 잠시 빠진 디스크에 있는 사람의 worktree 까지 끊는다. 사람이 checkout 해 둔 브랜치는 git 이 거절한다."""
    if not (folder / ".git").is_dir():
        raise OSError("the repository is not there now")
    ours = {f"branch {HEADS}{b}" for b in branches}
    for record in run(folder, "worktree", "list", "--porcelain").split("\n\n"):
        path, *rest = record.splitlines() or [""]
        path = path.removeprefix("worktree ")
        if ours.intersection(rest) and not Path(path).exists():
            run(folder, "worktree", "remove", path)
    empty = [b for b in branches if commit_of(folder, b) == start]
    if empty:
        run(folder, "branch", "-D", *empty)


def unpack(
    folder: Path, commit: str, out: Path, stop: threading.Event | None = None
) -> None:
    """``commit`` 의 파일을 빈 폴더 ``out`` 에 푼다. 못 하면 ``OSError`` 와 까닭.

    임시 인덱스를 써서 저장소에는 아무것도 적지 않는다 — worktree 는 저장소에 기록을 남기고, `git archive` 는 `export-ignore` 인
    파일을 빠뜨린다."""
    with tempfile.TemporaryDirectory() as tmp:
        index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        for step in (("read-tree", commit), ("checkout-index", "-a")):
            tree = f"--work-tree={out}"
            run(folder, tree, *step, seconds=UNPACK_S, env=index, stop=stop)


def run(folder: Path, *args: str, **how) -> str:
    """저장소 ``folder`` 에 git 명령 하나(:func:`call`). `.git` 을 못 박는다 — git 이 스스로 찾으면 위쪽 폴더의 저장소를 고칠 수 있다."""
    return call(f"--git-dir={folder / '.git'}", *args, cwd=folder, **how)


def call(
    *args: str,
    cwd: Path,
    seconds: float = 0,
    env: dict[str, str] | None = None,
    given: bytes = b"",
    stop: threading.Event | None = None,
) -> str:
    """git 명령 하나 → 그 출력. 못 하면 ``OSError`` 와 까닭.

    ``seconds`` 는 시간 상한, 없으면 :data:`GIT_S`. ``given`` 은 표준 입력. ``stop`` 이 켜지면 명령을 끝내고, 켜져 있으면 시작하지 않는다."""
    seconds = seconds or GIT_S
    stop = stop or threading.Event()
    if stop.is_set():
        raise OSError("git was stopped")
    # 입력은 파일로 준다 — `communicate` 는 시간이 지나 다시 부르면 남은 입력을 넘기지 않는다
    with tempfile.TemporaryFile() as text:
        text.write(given)
        text.seek(0)
        with subprocess.Popen(
            ["git", *args],
            cwd=cwd,
            env={**os.environ, **(env or {})},
            stdin=text,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **osdep.group_popen_kwargs(),
        ) as child:
            out, err = _wait(child, seconds, stop)
    if child.returncode:
        raise OSError(" ".join(err.decode("utf-8", "replace").split()))
    return out.decode("utf-8", "replace")


def _wait(
    child: subprocess.Popen, seconds: float, stop: threading.Event
) -> tuple[bytes, bytes]:
    """끝까지 기다린다 → (출력, 오류 출력). 멈추라고 하거나 시간을 넘기면 끝내고 ``OSError``."""
    until = time.monotonic() + seconds
    while True:
        try:
            return child.communicate(timeout=LOOK_S)
        except subprocess.TimeoutExpired:
            pass
        if stop.is_set():
            why = "git was stopped"
        elif time.monotonic() > until:
            why = f"git did not finish in {seconds} seconds"
        else:
            continue
        osdep.terminate(child.pid)
        try:
            child.wait(timeout=END_S)
        except subprocess.TimeoutExpired:
            osdep.kill(child.pid)
        raise OSError(why)
