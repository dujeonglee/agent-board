"""이 컴퓨터의 폴더의 판정(`GET /api/folder`, v1.71.0) — 흐름의 일과 목표가 시작할 폴더."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from test_app import _client
from test_repo import made

from agent_board import osdep

GIT = "That folder is a git worktree or submodule. Choose the repository's own folder."


@pytest.fixture
def board(tmp_path):
    return _client(tmp_path)


@pytest.fixture
def project(tmp_path) -> Path:
    """보통 저장소 하나 — 대화 폴더와 링크가 있다."""
    folder = tmp_path / "project"
    for name in ("a.txt", "src/b.txt", ".git/HEAD", ".agent-cli/talk"):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(name)
    (folder / "link").symlink_to("a.txt")
    return folder


def _said(c, path: str) -> str:
    """그 폴더의 거절."""
    got = c.get("/api/folder", params={"path": path})
    assert got.status_code == 409, got.text
    return got.json()["detail"]


# ── 판정 ──


@pytest.mark.parametrize("path", ["", "  ", "project", "./project", "~nobody-here/x"])
def test_a_path_that_is_not_full(board, path) -> None:
    assert _said(board[2], path) == "Type the folder's full path."


def test_a_folder_that_is_not_there(board, project) -> None:
    for path in (project / "nope", project / "a.txt"):  # 파일도 폴더가 아니다
        assert _said(board[2], str(path)) == f"There is no folder at {path}."


def test_the_boards_own_data_inside_or_around(board, tmp_path) -> None:
    cfg, _store, c = board
    cfg.workspaces_root.mkdir()
    cfg.flows_root.mkdir()
    data, ws = cfg.data_dir, cfg.workspaces_root
    (tmp_path / "way-in").symlink_to(ws)
    for path, mine in (
        (data, data),
        (cfg.flows_root, data),
        (ws, ws),
        (tmp_path / "way-in", ws),
        (tmp_path, data),
    ):
        said = f"That folder overlaps the board's own data at {mine}. Choose another."
        assert _said(c, str(path)) == said


def test_the_same_folder_in_another_case(board) -> None:
    cfg, _store, c = board
    other = cfg.data_dir.with_name("DATA")
    if not other.is_dir():
        pytest.skip("this file system tells the two names apart")
    assert "overlaps the board's own data" in _said(c, str(other))


def test_a_folder_whose_git_is_a_file(board, project) -> None:
    (project / ".git" / "HEAD").unlink()
    (project / ".git").rmdir()
    (project / ".git").write_text("gitdir: /elsewhere/.git/worktrees/project\n")
    assert _said(board[2], str(project)) == GIT


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0, reason="needs file modes"
)
def test_a_folder_that_cannot_be_read(board, project) -> None:
    project.chmod(0)
    try:
        said = _said(board[2], str(project))
    finally:
        project.chmod(0o755)
    assert said == "Could not read the folder: Permission denied."


# ── 저장소 ──


def test_a_repository_says_its_branch_and_commit(board, project) -> None:
    git = project / ".git"
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "heads" / "main").write_text("a" * 40 + "\n")
    ask = {"path": str(project)}
    got = board[2].get("/api/folder", params=ask).json()
    want = {"branch": "main", "commit": "a" * 40, "branches": ["main"]}
    assert got["repo"] == want
    osdep.remove_tree(git)
    assert board[2].get("/api/folder", params=ask).json()["repo"] is None


def test_the_home_folder_is_spelled_out(board, project, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(project.parent))
    monkeypatch.setenv("USERPROFILE", str(project.parent))
    osdep.remove_tree(project / ".git")
    got = board[2].get("/api/folder", params={"path": " ~/project "})
    assert got.json() == {"path": str(project.resolve()), "repo": None}


def test_a_repository_without_a_commit(board, tmp_path) -> None:
    folder = made(tmp_path / "new")
    got = board[2].get("/api/folder", params={"path": str(folder)})
    said = "The board could not find that repository's current commit. It may have no commits yet."
    assert (got.status_code, got.json()) == (409, {"detail": said})
