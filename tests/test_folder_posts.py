"""이 컴퓨터의 폴더에서 글 만들기(v1.71.0) — 폴더의 판정과 크기(`GET /api/folder`), 복사(`POST /api/posts` 의 `clone_folder`)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from test_app import BOARD_URL, _client
from test_flow_engine import FLOW

from agent_board import clone, osdep

ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 요청 — 사람만 하는 쓰기에는 꼭 있어야 한다
GIT = (
    "That folder is a git worktree or submodule: its commits go to another repository, "
    "so a copy would not be separate. Choose the repository's own folder."
)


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
    """그 폴더의 거절 — 크기를 물을 때와 만들 때 같은 문장이고, 글은 생기지 않는다."""
    size = c.get("/api/folder", params={"path": path})
    made = _make(c, path)
    assert (size.status_code, made.status_code) == (409, 409), (size.text, made.text)
    assert size.json() == made.json()
    assert c.get("/api/posts").json() == []
    return size.json()["detail"]


def _make(c, path: str, headers=ORIGIN, **more):
    body = {"topic": "project", "knobs": {"model": "m"}, "clone_folder": path, **more}
    return c.post("/api/posts", json=body, headers=headers)


def _job(c, post_id: str) -> dict:
    """복사가 끝날 때까지 기다린다 → 그 작업."""
    end = time.time() + 10
    while (job := c.get(f"/api/posts/{post_id}/clone").json())["state"] == "running":
        assert time.time() < end
        time.sleep(0.02)
    return job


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


# ── 크기와 복사 ──


def test_the_copy_is_what_was_counted_and_the_folder_stays(board, project) -> None:
    cfg, store, c = board
    before = sorted(p.relative_to(project) for p in project.rglob("*"))
    size = c.get("/api/folder", params={"path": str(project)}).json()
    names = ("a.txt", "src/b.txt", ".git/HEAD")
    assert size == {
        "name": "project",
        "path": str(project.resolve()),
        "files": 3,
        "bytes": len("".join(names)),
        "repo": {"branch": "", "commit": None},  # `.git/HEAD` 가 git 의 것이 아니다
    }
    r = _make(c, str(project))
    assert r.status_code == 200
    post_id = r.json()["post_id"]
    job = _job(c, post_id)
    assert (job["state"], job["files_done"], job["bytes_done"]) == (
        *("done", size["files"]),
        size["bytes"],
    )
    ws = cfg.workspace_for(post_id)
    assert {n: (ws / n).read_text() for n in names} == {n: n for n in names}
    assert not (ws / ".agent-cli").exists()  # 그 폴더의 대화는 이 글의 것이 아니다
    assert os.readlink(ws / "link") == "a.txt"
    assert sorted(p.relative_to(project) for p in project.rglob("*")) == before
    post = store.get(post_id)
    assert (post.topic, post.flow, post.session_id) == ("project", None, None)


def test_a_repository_says_its_branch_and_commit(board, project) -> None:
    git = project / ".git"
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "heads" / "main").write_text("a" * 40 + "\n")
    ask = {"path": str(project)}
    got = board[2].get("/api/folder", params=ask).json()
    assert got["repo"] == {"branch": "main", "commit": "a" * 40}
    osdep.remove_tree(git)
    assert board[2].get("/api/folder", params=ask).json()["repo"] is None


def test_the_home_folder_is_spelled_out(board, project, monkeypatch) -> None:
    monkeypatch.setenv("HOME", str(project.parent))
    monkeypatch.setenv("USERPROFILE", str(project.parent))
    got = board[2].get("/api/folder", params={"path": " ~/project "})
    assert got.json()["name"] == "project"


def test_only_a_browser_makes_a_post_from_a_folder(board, project) -> None:
    _cfg, store, c = board
    assert _make(c, str(project), headers=None).status_code == 403
    source = store.create_post(topic="other").post_id
    r = _make(c, str(project), clone_from=source)
    assert r.status_code == 400
    assert [p.post_id for p in store.list_posts()] == [source]


def test_a_failed_copy_leaves_no_post(board, project, monkeypatch) -> None:
    cfg, store, c = board

    def broken(src, dst, *a, **k):
        (dst / "half").write_text("x")
        raise OSError("disk full")

    monkeypatch.setattr(clone, "clone_paths", broken)
    post_id = _make(c, str(project)).json()["post_id"]
    job = _job(c, post_id)
    assert (job["state"], job["error"]) == ("failed", "disk full")
    assert store.list_posts() == [] and not cfg.workspace_for(post_id).exists()


def _aims(cfg, name: str, folder: Path, how: str) -> None:
    """목표가 ``folder`` 를 ``how`` 로 쓰는 흐름."""
    goal = {"text": "x", "endpoint": "local", "model": "m"}
    goal |= {"folder": str(folder), "how": how}
    place = cfg.flows_root / name
    place.mkdir(parents=True)
    (place / "flow.json").write_text(json.dumps({**FLOW, "name": name, "goal": goal}))


def test_a_flow_copies_the_folder_of_its_goal(board, project, tmp_path) -> None:
    """흐름의 인스턴스는 브라우저가 아니다 — 사람이 목표에 적은, 복사하는 폴더만 된다."""
    cfg, _store, c = board
    (tmp_path / "way-in").symlink_to(project)  # 적은 글자가 아니라 같은 폴더인가
    (tmp_path / "shared").mkdir()
    (tmp_path / "other").mkdir()
    _aims(cfg, "gone", tmp_path / "gone", "copy")
    _aims(cfg, "one", tmp_path / "way-in", "copy")
    _aims(cfg, "two", tmp_path / "shared", "share")
    r = _make(c, str(project), headers=None)
    assert r.status_code == 200
    assert _job(c, r.json()["post_id"])["state"] == "done"
    for path in (tmp_path / "other", tmp_path / "shared", project / "src"):
        assert _make(c, str(path), headers=None).status_code == 403
    assert _make(c, str(tmp_path / "gone"), headers=None).status_code == 403
