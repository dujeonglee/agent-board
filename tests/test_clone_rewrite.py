"""복제가 새 방의 ``.agent-cli`` 안 글에서 옛 작업 폴더 경로를 새 것으로 고쳐 쓴다 (`clone._rewrite_workspace_paths`).

POSIX 의 평범한 경로는 글 그대로든 JSON 안이든 같은 글자다 — 그 결과를 고정한다(Windows 4단계 v1.61.7, 지금 값 고정).
"""

from __future__ import annotations

import json
import os

from agent_board import clone


def _agent_dir(tmp_path):
    dst = tmp_path / "dst"
    (dst / ".agent-cli" / "sessions" / "2").mkdir(parents=True)
    return dst, dst / ".agent-cli" / "sessions" / "2"


def test_a_plain_path_is_rewritten_in_text_and_in_json(tmp_path):
    dst, here = _agent_dir(tmp_path)
    old, new = "/srv/ws/OLD", "/srv/ws/NEW"
    (here / "history.jsonl").write_text(
        json.dumps({"path": old + "/a.py"}) + "\n", encoding="utf-8", newline="\n"
    )
    (here / "notes.md").write_text(f"see {old}/b", encoding="utf-8", newline="\n")
    clone._rewrite_workspace_paths(dst, old, new)
    line = (here / "history.jsonl").read_text(encoding="utf-8")
    assert json.loads(line) == {"path": new + "/a.py"}
    assert (here / "notes.md").read_text(encoding="utf-8") == f"see {new}/b"


def test_rewrite_and_size_do_not_go_through_a_folder_link(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "beyond.txt").write_text("see /srv/ws/OLD/x", encoding="utf-8", newline="\n")
    dst, _ = _agent_dir(tmp_path)
    os.symlink(out, dst / ".agent-cli" / "linked", target_is_directory=True)
    clone._rewrite_workspace_paths(dst, "/srv/ws/OLD", "/srv/ws/NEW")
    assert (out / "beyond.txt").read_text(encoding="utf-8") == "see /srv/ws/OLD/x"
    assert clone._dir_size(dst) == 0  # 링크 너머의 바이트는 세지 않는다
