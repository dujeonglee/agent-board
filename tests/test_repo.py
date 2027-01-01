"""git 저장소를 git 없이 읽기(`agent_board.repo`, v1.75.0) — 답은 진짜 git 이 만든 저장소에서 git 의 말과 견준다."""

from __future__ import annotations

import os
import subprocess
import threading
import time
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


def test_the_local_branches(project: Path) -> None:
    """묶은 것, 묶은 뒤 지운 것, `/` 가 든 것, 다른 worktree 에서 쓰는 것."""
    assert repo.branches(project) == []
    commit(project, "a")
    for name in ("develop", "feat/x/y", "old"):
        git(project, "branch", name)
    git(project, "tag", "-a", "-m", "x", "v1")
    git(project, "pack-refs", "--all")
    git(project, "branch", "loose")
    git(project, "branch", "-D", "old")
    git(project, "worktree", "add", "-q", str(project.parent / "wt"), "-b", "in-wt")
    heads = project / ".git" / "refs" / "heads"
    (heads / "main.lock").write_text("a" * 40)  # git 이 쓰는 중이다
    (heads / "empty").write_text("")
    want = ["develop", "feat/x/y", "in-wt", "loose", "main"]
    assert repo.branches(project) == want
    (heads / "empty").unlink()
    listed = git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    assert listed.split() == want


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


def test_a_commit_is_unpacked_without_a_trace(project: Path, tmp_path: Path) -> None:
    (project / "sub").mkdir()
    (project / "sub" / "b").write_text("two")
    (project / ".gitattributes").write_text("a export-ignore\n")
    git(project, "add", ".")
    first = commit(project, "a", "one")
    commit(project, "a", "later")
    (project / "a").write_text("not committed")

    def held() -> dict[str, bytes]:
        found = (project / ".git").rglob("*")
        return {str(p): p.read_bytes() for p in found if p.is_file()}

    before, out = held(), tmp_path / "out"
    out.mkdir()
    repo.unpack(project, first, out)
    assert (out / "a").read_text() == "one"
    assert (out / "sub" / "b").read_text() == "two"
    assert not (out / ".git").exists()
    assert held() == before
    assert (project / "a").read_text() == "not committed"
    with pytest.raises(OSError):
        repo.unpack(project, "0" * 40, out)


def test_a_running_git_can_be_stopped(project: Path) -> None:
    stop = threading.Event()
    threading.Timer(0.3, stop.set).start()
    begun = time.monotonic()
    with pytest.raises(OSError, match="git was stopped"):
        sleep = ["-c", "alias.rest=!sleep 20", "rest"]
        repo.run(project, *sleep, stop=stop)
    assert time.monotonic() - begun < 5


def test_a_long_input_and_a_long_output(project: Path) -> None:
    """파이프의 크기를 넘는 입력과 출력."""
    name = commit(project, "a")
    given = f"{name}\n".encode() * 20_000
    assert (
        repo.run(project, "cat-file", "--batch-check", given=given).count(name)
        == 20_000
    )
