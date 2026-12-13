"""보드가 흐름을 비춘다 (v1.53.0) — 흐름의 목록(`GET /api/flows`), 인스턴스를 띄우고 잇고 되살리기,
흐름 화면으로 가는 길(`/f/<이름>/…`).

흐름은 시험 안의 흐름 폴더(`tests/test_flow_engine.py` 의 `Lab`)이고, 보드가 띄우는 인스턴스는 그 폴더의
엔진 사본(패키지 전체)을 `PYTHONPATH` 로 부른다. 모델·네트워크는 쓰지 않는다."""

from __future__ import annotations

from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch, _registry
from test_flow_engine import Lab

from agent_board.app import create_app
from agent_board.config import Config
from agent_board.store import Store

BOARD_URL = "http://localhost"


def _board(tmp_path):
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
    return TestClient(app, base_url=BOARD_URL)


def test_the_board_does_not_show_flows_today(tmp_path):
    Lab(tmp_path)  # tmp_path/flows/t
    c = _board(tmp_path)
    assert c.get("/api/flows").status_code == 404
    assert c.get("/f/t/").status_code == 404
