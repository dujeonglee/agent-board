"""git 저장소를 git 없이 읽기(`agent_board.repo`, v1.73.0) — 답은 진짜 git 이 만든 저장소에서 git 의 말과 견준다."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path, PureWindowsPath

import pytest

from agent_board import repo

# 사람의 git 설정을 읽지 않는다
ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    **{f"GIT_{who}_NAME": "t" for who in ("AUTHOR", "COMMITTER")},
    **{f"GIT_{who}_EMAIL": "t@example.com" for who in ("AUTHOR", "COMMITTER")},
}


def git(folder: Path, *args: str, ok: bool = True) -> str:
    out = subprocess.run(
        ["git", *args],
        cwd=folder,
        env=ENV,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert (out.returncode == 0) is ok, out.stderr
    return out.stdout.strip()


def commit(folder: Path, name: str, text: str = "x") -> str:
    (folder / name).write_text(text)
    git(folder, "add", name)
    git(folder, "commit", "-qm", name)
    return git(folder, "rev-parse", "HEAD")


def made(folder: Path, *how: str) -> Path:
    """브랜치 `main` 인 새 저장소 — 커밋은 없다."""
    folder.mkdir(parents=True)
    git(folder, "init", "-q", *how)
    git(folder, "symbolic-ref", "HEAD", "refs/heads/main")
    return folder


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return made(tmp_path / "cart")


def test_the_branch_and_the_commit(project: Path) -> None:
    assert repo.head(project) is None  # 커밋이 아직 없다
    first = commit(project, "a")
    assert repo.head(project) == ("main", first)
    git(project, "checkout", "-q", "-b", "feat/x")
    second = commit(project, "b")
    assert repo.head(project) == ("feat/x", second)
    assert repo.commit_of(project, "main") == first
    git(project, "checkout", "-q", "--detach", first)
    assert repo.head(project) == ("", first)


def test_packed_branches_and_a_commit_after_packing(project: Path) -> None:
    first = commit(project, "a")
    git(project, "tag", "-a", "-m", "x", "v1")  # 묶으면 `^` 로 시작하는 줄이 생긴다
    git(project, "branch", "main2")
    git(project, "pack-refs", "--all")
    assert not (project / ".git" / "refs" / "heads" / "main").exists()
    assert repo.head(project) == ("main", first)
    second = commit(project, "b")
    assert repo.head(project) == ("main", second)  # 낱개가 이긴다
    assert repo.commit_of(project, "main2") == first
    for name in ("nope", "ain", "main/x", "v1"):
        assert repo.commit_of(project, name) is None


@pytest.mark.parametrize(
    "text", ["", "ref: refs/heads/", "ref: refs/heads/.invalid", "ref: x", "abc", "\0"]
)
def test_a_head_that_cannot_be_read(project: Path, text: str) -> None:
    commit(project, "a")
    (project / ".git" / "HEAD").write_text(text)
    assert repo.head(project) is None


def test_no_repository(tmp_path: Path) -> None:
    assert repo.head(tmp_path) is None and repo.commit_of(tmp_path, "main") is None


def test_the_path_in_a_command() -> None:
    assert repo.git("/Users/you/cart") == "git -C /Users/you/cart"
    assert repo.git("/Users/you/my cart") == "git -C '/Users/you/my cart'"
    assert repo.git("/홈/cart") == "git -C '/홈/cart'"


def test_the_path_in_a_command_on_windows(monkeypatch) -> None:
    monkeypatch.setattr(repo, "Path", PureWindowsPath)
    assert repo.git(r"C:\Users\you\cart") == "git -C C:/Users/you/cart"
