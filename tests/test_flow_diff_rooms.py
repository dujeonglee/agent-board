"""`flow diff` 와 그 화면(v1.68.0) — 진짜 보드와 진짜 복사, 방만 가짜다(`test_flow_files_lap.Lab`).

바퀴는 시험이 돌리고, 흐름 인스턴스의 HTTP 는 떠 있다 — 방 안의 `flow` 는 `serve.json` 의 포트로 묻는다."""

from __future__ import annotations

import copy
import json
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_flow_files import FLOW, start
from test_flow_files_lap import PROJECT, Lab, _lab
from test_flow_serve import Serve

from agent_board import clone
from agent_board.flow import serve


def _served(tmp: Path, monkeypatch, flow: dict) -> Iterator[Lab]:
    lab = _lab(tmp, monkeypatch, flow)
    server = ThreadingHTTPServer(("127.0.0.1", 0), serve.handler_for(lab.inst))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    (lab.dir / "serve.json").write_text(json.dumps({"pid": 0, "port": port}))
    lab.http = SimpleNamespace(host="127.0.0.1", port=port)
    yield lab
    server.shutdown()
    server.server_close()
    lab.board.close()


@pytest.fixture
def lab(tmp_path: Path, monkeypatch) -> Iterator[Lab]:
    yield from _served(tmp_path, monkeypatch, FLOW)


@pytest.fixture
def two_builds(tmp_path: Path, monkeypatch) -> Iterator[tuple[Lab, int, str]]:
    """read(머지) → build → you 에서 build 를 두 번째로 돈다 — 옛 build 방이 지금의 폴더로 남아 있다: (흐름, 건, 옛 방)."""
    flow = copy.deepcopy(FLOW)
    del flow["steps"][1]
    flow["steps"][1]["to"] = ["read", "you"]
    flow["steps"][2]["to"] = ["read"]
    for lab in _served(tmp_path, monkeypatch, flow):
        n = start(lab, lab.board.post(PROJECT))
        lab.read(n)
        lab.build(n, "read")
        old = lab.room("build/A")
        lab.read(n)
        lab.woken("build/A")
        assert lab.room("build/A") != old
        yield lab, n, old


def get(lab: Lab, path: str) -> tuple[int, str]:
    return Serve.call(lab.http, "GET", path)


def folders(lab: Lab, n: int) -> tuple[int, dict]:
    code, said = get(lab, f"/api/case/{n}/folders")
    return code, json.loads(said)


def test_the_instance_tells_where_the_folders_are(lab: Lab) -> None:
    source = lab.board.post(PROJECT)
    n = start(lab, source)
    mine = {"title": "My project", "workspace": str(lab.board.ws(source))}
    assert folders(lab, n) == (200, {"source": mine, "rooms": []})
    lab.read(n)
    lab.woken("design/A", "design/B")
    code, said = folders(lab, n)
    assert code == 200 and said["source"] == mine
    assert sorted((r["step"], r["entrant"], r["workspace"]) for r in said["rooms"]) == [
        (step, e, str(lab.board.ws(lab.room(f"{step}/{e}"))))
        for step in ("design", "read")
        for e in "AB"
    ]
    lab.board.store.delete(source)
    assert folders(lab, n)[1]["source"] is None


def test_only_the_rooms_in_use(two_builds) -> None:
    lab, n, _old = two_builds
    built = [r for r in folders(lab, n)[1]["rooms"] if r["step"] == "build"]
    assert [r["workspace"] for r in built] == [str(lab.board.ws(lab.room("build/A")))]


def test_only_open_tasks_from_a_post(lab: Lab) -> None:
    n, plain = start(lab, lab.board.post(PROJECT)), lab.new()
    for case, why in ((plain, "is closed or did not start from a post"), (99, "")):
        code, said = folders(lab, case)
        assert code == 404 and why in said["error"]
    lab.human(n, "drop", note="no")
    assert folders(lab, n)[0] == 404


def test_a_room_that_is_still_being_copied_is_not_there_yet(
    lab: Lab, monkeypatch
) -> None:
    go, real = threading.Event(), clone.clone_paths
    monkeypatch.setattr(
        clone, "clone_paths", lambda *a, **kw: go.wait(20) and real(*a, **kw)
    )
    n = start(lab, lab.board.post(PROJECT))
    lab.lap()
    assert lab.board.of_the_flow() and folders(lab, n)[1]["rooms"] == []
    go.set()
    lab.woken("read/A", "read/B")
    assert len(folders(lab, n)[1]["rooms"]) == 2


def test_the_board_is_not_reachable(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.inst.board = "http://127.0.0.1:9"
    assert folders(lab, n) == (404, {"error": "the board is not reachable"})
