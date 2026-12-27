"""이 컴퓨터의 git 저장소 — git 을 실행하지 않고 파일로만 읽는다(보드·엔진·흐름 화면이 함께 쓴다). 못 읽으면 None.

읽는 것은 둘이다: 지금 checkout 한 브랜치와 커밋(:func:`head`), 어떤 브랜치가 있는가와 그 커밋(:func:`commit_of`).
커밋이 하나도 없는 저장소와 ref 를 `reftable` 형식으로 두는 저장소는 읽지 못한다."""

from __future__ import annotations

import re
import shlex
from pathlib import Path

HASH = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")  # SHA-1, SHA-256
HEADS = "refs/heads/"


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
