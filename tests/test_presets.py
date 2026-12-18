"""흐름 프리셋 (v1.60.0) — 프리셋은 초안의 시작값이다. 고르면 초안에 복사되고, 그 뒤로 프리셋과 흐름은 관계가 없다.

지금 값 고정: 프리셋은 아직 없다 — `GET /api/presets` 는 없는 길이다.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch, _registry

from agent_board.app import create_app
from agent_board.config import Config
from agent_board.store import Store

BOARD_URL = "http://localhost"


def _client(tmp_path: Path) -> TestClient:
    cfg = Config(
        data_dir=tmp_path,
        workspaces_root=tmp_path / "ws",
        models_json=_registry(tmp_path),
        agent_cli_config_json=tmp_path / "config.json",
    )
    app = create_app(
        cfg,
        store=Store(cfg.db_path),
        orchestrator=FakeOrch(),
        keepalive=FakeKeepalive(),
    )
    return TestClient(app, base_url=BOARD_URL, follow_redirects=False)


def test_there_are_no_presets_today(tmp_path):
    assert _client(tmp_path).get("/api/presets").status_code == 404
