"""새 일 칸의 브라우저 시험이 쓰는 흐름 — 보드가 인스턴스를 실제로 띄우고 `/f/<이름>/` 로 넘긴다. 흐름은 멈춰 있어 방은 만들지 않는다."""

from __future__ import annotations

import json
import time

import pytest

from agent_board import osdep

FLOW = {
    "name": "t",
    "steps": [
        {
            "name": "build",
            "by": "model",
            "models": [{"endpoint": "home", "model": "m", "thinking": "off"}],
            "prompt": "Build it.",
            "to": [],
        },
        {"name": "you", "by": "human", "to": []},
    ],
}
NOTHING = (
    "Empty: rooms start with STEP.md only. Use this when the task is text, "
    "or when the steps fetch the files themselves."
)


@pytest.fixture
def flow(board):
    """흐름 `t` — 끝나면 보드가 띄운 그 인스턴스를 내린다."""
    board.cfg.self_url = board.url.rstrip("/")
    folder = board.cfg.flows_root / "t"
    folder.mkdir(parents=True)
    (folder / "flow.json").write_text(json.dumps(FLOW))
    yield f"{board.url}f/t/"
    marker = folder / "serve.json"
    if marker.is_file():
        osdep.terminate(json.loads(marker.read_text())["pid"])
        end = time.time() + 10
        while marker.is_file() and time.time() < end:
            time.sleep(0.05)
        assert not marker.is_file()
