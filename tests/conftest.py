"""테스트 전역 설정."""

from __future__ import annotations

import os

# 실브라우저 스위트(tests/browser)는 옵트인 아니면 수집조차 안 한다 —
# per-item skip 만으로는 pytest-asyncio 가 수집 단계 이벤트루프를 남겨
# 이후 async 테스트를 깨뜨린다(agent-cli 에서 실측). 로컬/수동 실행 전용
# (이 저장소는 아직 CI 없음): AGENT_BOARD_BROWSER_TESTS=1 pytest tests/browser/
if os.environ.get("AGENT_BOARD_BROWSER_TESTS") != "1":
    collect_ignore = ["browser"]

import pytest

# agent-cli 의 노브 표 (`agent-cli knobs --json`, v1.36.0) 의 고정본 — 테스트는
# 바이너리를 부르지 않는다(속도·결정성). 실 바이너리와의 계약은
# tests/test_knobs_spec.py::TestRealBinary 하나가 잰다(설치돼 있을 때만).
FAKE_SPEC = (
    {
        "name": "model",
        "label": "Model",
        "help": "",
        "flag": "--model",
        "short": "-m",
        "env": "AGENT_CLI_MODEL",
        "kind": "text",
        "choices": None,
        "default": None,
        "ui": {"icon": "🤖", "unit": "", "choice_labels": {}},
    },
    {
        "name": "thinking",
        "label": "Thinking",
        "help": "Model thinking",
        "flag": "--thinking",
        "short": "",
        "env": "AGENT_CLI_THINKING",
        "kind": "choice",
        "choices": ["off", "on"],  # agent-cli 10.72.0: auto 없음, 묶음 아님
        "default": "off",
        "ui": {
            "icon": "🧠",
            "group": "",
            "unit": "",
            "choice_labels": {"off": "off (default)", "on": "on"},
        },
    },
    {
        "name": "max_agents",
        "label": "Agent cap",
        "help": "",
        "flag": "--max-agents",
        "short": "",
        "env": "AGENT_CLI_MAX_AGENTS",
        "kind": "number",
        "choices": None,
        "default": 10,
        "ui": {"icon": "👥", "unit": "", "choice_labels": {}},
    },
    {
        "name": "stall",
        "label": "Stream stall limit",
        "help": "",
        "flag": "--stall",
        "short": "",
        "env": "AGENT_CLI_STREAM_IDLE_TIMEOUT_S",
        "kind": "duration",
        "choices": None,
        "default": 600,
        "ui": {
            "icon": "",
            "group": "stall",
            "unit": "min · 0 = off",
            "choice_labels": {},
        },
    },
    {
        "name": "auditor",
        "label": "Session audit",
        "help": "",
        "flag": "--auditor",
        "short": "",
        "env": "AGENT_CLI_AUDITOR",
        "kind": "bool",
        "choices": None,
        "default": False,
        "ui": {"icon": "🔎", "unit": "", "choice_labels": {}},
    },
)


@pytest.fixture(autouse=True)
def fake_knob_spec(monkeypatch):
    from agent_board import knobs_spec

    monkeypatch.setattr(knobs_spec, "load", lambda agent_cli_bin: FAKE_SPEC)
    return FAKE_SPEC


@pytest.fixture(autouse=True)
def wiki_root(monkeypatch, tmp_path):
    """이 시험의 wiki 들 — 사용자의 `~/.agent-cli/wikis` 를 읽지도 쓰지도 않게 한다. 폴더는 만들지 않는다. 시험이 띄우는
    프로세스에는 닿지 않는다 — wiki 를 쓰는 흐름의 인스턴스를 띄우는 시험은 `HOME` 도 바꾼다."""
    from agent_board import wikis

    root = tmp_path / "home" / ".agent-cli" / "wikis"
    monkeypatch.setattr(wikis, "root", lambda: root)
    return root


@pytest.fixture(autouse=True)
def no_wiki_check(monkeypatch):
    """Wiki 화면의 점검이 이 컴퓨터의 `agent-cli` 를 부르지 않게 한다 — 점검을 보는 시험은 스스로 바꾼다."""
    from agent_board import side_run

    found = {"problems": [], "notes": []}
    monkeypatch.setattr(side_run, "check", lambda cli, name: found)


@pytest.fixture
def agent_cli_config(monkeypatch, tmp_path):
    """교차 저장소 계약용 — agent-cli 의 설정 모듈이 ``tmp_path`` 의 config.json·models.json 을
    보게 하고, "이 프로세스의 서버" 를 비운다(agent-cli 의 `use_endpoint` 는 프로세스에 한 번 —
    보드 수트의 재설정은 이 픽스처 한 곳)."""
    cfgmod = pytest.importorskip("agent_cli.config")
    monkeypatch.setattr(cfgmod, "_CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(cfgmod, "_GLOBAL_MODELS_PATH", tmp_path / "models.json")
    monkeypatch.setattr(cfgmod, "_current", cfgmod._UNSET)
    cfgmod.reload_registry()
    yield cfgmod
    cfgmod.reload_registry()


#: 옆 실행이 읽는 표 — `FAKE_SPEC` 에 wiki 와 끌 수 있는 도구 셋을 더한 것
SIDE_SPEC = (
    *FAKE_SPEC,
    {"name": "wiki", "flag": "--wiki", "kind": "text", "choices": None},
    {
        "name": "tools_off",
        "flag": "--tools-off",
        "kind": "list",
        "choices": ["read_file", "edit_file", "write_file", "shell", "ask"],
    },
)


@pytest.fixture
def side_spec(monkeypatch):
    from agent_board import knobs_spec

    monkeypatch.setattr(knobs_spec, "load", lambda agent_cli_bin: SIDE_SPEC)
