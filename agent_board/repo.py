"""이 컴퓨터의 git 저장소 — 읽기는 git 을 실행하지 않고 파일로만 한다(보드·엔진·흐름 화면이 함께 쓴다). 못 읽으면 None.
git 을 실행하는 것은 둘뿐이다: 닫힌 건의 빈 브랜치를 지울 때(:func:`drop_empty`)와 커밋 하나의 파일을 다른 폴더에 풀 때(:func:`unpack`).

읽는 것은 둘이다: 지금 checkout 한 브랜치와 커밋(:func:`head`), 어떤 브랜치가 있는가와 그 커밋(:func:`commit_of`).
커밋이 하나도 없는 저장소와 ref 를 `reftable` 형식으로 두는 저장소는 읽지 못한다."""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

HASH = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")  # SHA-1, SHA-256
HEADS = "refs/heads/"
GIT_S = 30  # git 명령 하나의 시간 상한
UNPACK_S = 120  # 커밋을 푸는 명령의 상한 — 저장소가 크면 오래 걸린다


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
    for record in _run(folder, "worktree", "list", "--porcelain").split("\n\n"):
        path, *rest = record.splitlines() or [""]
        path = path.removeprefix("worktree ")
        if ours.intersection(rest) and not Path(path).exists():
            _run(folder, "worktree", "remove", path)
    empty = [b for b in branches if commit_of(folder, b) == start]
    if empty:
        _run(folder, "branch", "-D", *empty)


def unpack(folder: Path, commit: str, out: Path) -> None:
    """``commit`` 의 파일을 빈 폴더 ``out`` 에 푼다. 못 하면 ``OSError`` 와 까닭.

    임시 인덱스를 써서 저장소에는 아무것도 적지 않는다 — worktree 는 저장소에 기록을 남기고, `git archive` 는 `export-ignore` 인
    파일을 빠뜨린다."""
    with tempfile.TemporaryDirectory() as tmp:
        index = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
        for step in (("read-tree", commit), ("checkout-index", "-a")):
            _run(folder, f"--work-tree={out}", *step, seconds=UNPACK_S, env=index)


def _run(
    folder: Path, *args: str, seconds: int = 0, env: dict[str, str] | None = None
) -> str:
    """git 명령 하나 → 그 출력. `.git` 을 못 박는다 — git 이 스스로 찾으면 위쪽 폴더의 저장소를 고칠 수 있다.
    ``seconds`` 는 시간 상한, 없으면 :data:`GIT_S`."""
    seconds = seconds or GIT_S
    try:
        out = subprocess.run(
            ["git", f"--git-dir={folder / '.git'}", *args],
            cwd=folder,
            env={**os.environ, **(env or {})},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise OSError(f"git did not finish in {seconds} seconds") from None
    if out.returncode:
        raise OSError(" ".join(out.stderr.split()))
    return out.stdout
