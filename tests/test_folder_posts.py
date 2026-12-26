"""이 컴퓨터의 폴더에서 글 만들기(v1.71.0) — 폴더의 판정과 크기(`GET /api/folder`), 복사(`POST /api/posts` 의 `clone_folder`)."""

from __future__ import annotations

from test_app import BOARD_URL, _client

ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 요청 — 사람만 하는 쓰기에는 꼭 있어야 한다


def test_the_board_does_not_know_folders(tmp_path) -> None:
    cfg, _store, c = _client(tmp_path)
    (tmp_path / "project").mkdir()
    (tmp_path / "project" / "a.txt").write_text("a")
    folder = str(tmp_path / "project")
    assert c.get("/api/folder", params={"path": folder}).status_code == 404
    body = {"topic": "project", "knobs": {"model": "m"}, "clone_folder": folder}
    r = c.post("/api/posts", json=body, headers=ORIGIN)
    assert r.status_code == 200
    assert list(cfg.workspace_for(r.json()["post_id"]).iterdir()) == []
