"""흐름 프리셋 (v1.60.0) — 프리셋은 초안의 시작값이다. 고르면 초안에 복사되고, 그 뒤로 프리셋과 흐름은 관계가 없다.

고정하는 것: 두 폴더(딸려 온 것·내 것) 읽기, 같은 이름이면 내 것, 깨진 파일의 문장(``definition.problem`` 그대로),
딸려 온 ``sw-improve`` 가 서버·모델만 채우면 판정을 통과, 흐름을 프리셋으로 저장(이름·서버·모델 빼기, 덮어쓰기),
내 프리셋 지우기(``.trash`` 로, 딸려 온 것은 거절), ``Origin`` 없는 쓰기 거절.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch, _registry
from test_flow_engine import FLOW

from agent_board import presets
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.flow.definition import problem
from agent_board.store import Store

BOARD_URL = "http://localhost"
ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 요청 — 사람만 하는 쓰기에는 꼭 있어야 한다


def _config(tmp_path: Path) -> Config:
    return Config(
        data_dir=tmp_path,
        workspaces_root=tmp_path / "ws",
        models_json=_registry(tmp_path),
        agent_cli_config_json=tmp_path / "config.json",
    )


def _client(tmp_path: Path) -> TestClient:
    cfg = _config(tmp_path)
    app = create_app(
        cfg,
        store=Store(cfg.db_path),
        orchestrator=FakeOrch(),
        keepalive=FakeKeepalive(),
    )
    return TestClient(app, base_url=BOARD_URL, follow_redirects=False)


def _mine(tmp_path: Path, name: str, body) -> Path:
    folder = tmp_path / "flows" / ".presets"
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / f"{name}.json"
    f.write_text(body if isinstance(body, str) else json.dumps(body))
    return f


def _preset_of(flow: dict) -> dict:
    """흐름에서 프리셋 모양 — 이름 없이, 모델 단계의 서버·모델 없이."""
    steps = [
        {**s, "models": [{"thinking": m["thinking"]} for m in s["models"]]}
        if s["by"] == "model"
        else s
        for s in flow["steps"]
    ]
    return {"rules": flow["rules"], "steps": steps}


def _by_name(tmp_path: Path) -> dict:
    return {p["name"]: p for p in _client(tmp_path).get("/api/presets").json()}


# ── 목록 ──


def test_the_board_brings_sw_improve_and_it_passes_with_a_server_and_model(tmp_path):
    rows = _by_name(tmp_path)
    p = rows["sw-improve"]
    assert (p["yours"], p["problem"]) == (False, None)
    assert p["steps"] == ["baseline", "change", "verify", "decide"]
    assert p["description"].startswith("Software improvement")
    # 판정은 definition.problem 그대로 — 이름·서버·모델만 채우면 흐름이다
    flow = {
        "name": "sw-improve",
        **p["flow"],
        "steps": [
            {**s, "models": [{**m, "endpoint": "e", "model": "m"} for m in s["models"]]}
            if s["by"] == "model"
            else s
            for s in p["flow"]["steps"]
        ],
    }
    assert problem(flow) is None
    assert "description" not in p["flow"]  # 고르는 화면에만 — 초안으로 옮기지 않는다


NO_WIKI = (
    "When STEP.md names no wiki, this flow has no wiki: say so in your report and do nothing else. "
    "Do not choose a folder yourself."
)


def test_wiki_builder_says_what_to_do_without_a_wiki(tmp_path):
    first = _by_name(tmp_path)["wiki-builder"]["flow"]["rules"].splitlines()[0]
    assert first == (
        "The wiki is the folder STEP.md names as the wiki under `Where files live`. "
        f"It is not the flow's shared folder. {NO_WIKI}"
    )


def test_both_folders_and_yours_wins_on_the_same_name(tmp_path):
    _mine(tmp_path, "release-notes", _preset_of(FLOW))
    _mine(tmp_path, "sw-improve", {**_preset_of(FLOW), "description": "mine"})
    rows = _by_name(tmp_path)
    assert list(rows) == ["release-notes", "sw-improve", "wiki-builder"]  # 이름 순
    assert rows["release-notes"]["yours"] is True
    assert rows["release-notes"]["steps"] == ["write", "review", "check", "you"]
    assert (rows["sw-improve"]["yours"], rows["sw-improve"]["description"]) == (
        True,
        "mine",
    )


@pytest.mark.parametrize(
    "name,body,said",
    [
        ("broken", "{", "The flow file is not a flow definition."),
        ("listy", "[1]", "The flow file is not a flow definition."),
        ("Bad_Name", None, "The flow name uses lowercase letters, digits and hyphens."),
        ("human-first", "human-first", "The first step is done by a model."),
    ],
)
def test_a_preset_that_cannot_be_a_flow_says_why(tmp_path, name, body, said):
    if body is None:
        body = _preset_of(FLOW)
    elif body == "human-first":
        bad = _preset_of(FLOW)
        bad["steps"][0] = {"name": "write", "by": "human", "to": []}
        body = bad
    _mine(tmp_path, name, body)
    p = _by_name(tmp_path)[name]
    assert (p["problem"], p["flow"]) == (said, None)


# ── 흐름을 프리셋으로 ──


def _flow_folder(tmp_path: Path, flow: dict) -> None:
    folder = tmp_path / "flows" / flow["name"]
    folder.mkdir(parents=True)
    (folder / "flow.json").write_text(json.dumps(flow))


def test_save_as_preset_drops_the_name_and_the_servers(tmp_path):
    flow = {**FLOW, "name": "t"}
    _flow_folder(tmp_path, flow)
    c = _client(tmp_path)
    r = c.post("/f/t/save-preset", headers=ORIGIN)
    assert (r.status_code, r.headers["location"]) == (303, "/f/t/")
    saved = json.loads((tmp_path / "flows" / ".presets" / "t.json").read_text())
    assert saved == _preset_of(flow)
    assert _by_name(tmp_path)["t"]["yours"] is True
    # 같은 이름이면 덮어쓴다
    (tmp_path / "flows" / "t" / "flow.json").write_text(
        json.dumps({**flow, "rules": "Be kind."})
    )
    c.post("/f/t/save-preset", headers=ORIGIN)
    again = json.loads((tmp_path / "flows" / ".presets" / "t.json").read_text())
    assert again["rules"] == "Be kind."


def test_writes_need_a_browser(tmp_path):
    _flow_folder(tmp_path, {**FLOW, "name": "t"})
    _mine(tmp_path, "mine", _preset_of(FLOW))
    c = _client(tmp_path)
    assert c.post("/f/t/save-preset").status_code == 403
    assert c.delete("/api/presets/mine").status_code == 403
    assert not (tmp_path / "flows" / ".presets" / "t.json").exists()
    assert c.post("/f/nope/save-preset", headers=ORIGIN).status_code == 404


# ── 내 프리셋 지우기 ──


def test_delete_moves_my_preset_to_the_trash(tmp_path):
    f = _mine(tmp_path, "release-notes", _preset_of(FLOW))
    r = _client(tmp_path).delete("/api/presets/release-notes", headers=ORIGIN)
    assert (r.status_code, r.json()) == (200, {"discarded": "release-notes"})
    assert not f.exists()
    (moved,) = (tmp_path / "flows" / ".trash").iterdir()
    assert moved.name.startswith("release-notes-") and moved.suffix == ".json"
    assert "release-notes" not in _by_name(tmp_path)


def test_deleting_mine_shows_the_boards_again(tmp_path):
    _mine(tmp_path, "sw-improve", _preset_of(FLOW))
    _client(tmp_path).delete("/api/presets/sw-improve", headers=ORIGIN)
    assert _by_name(tmp_path)["sw-improve"]["yours"] is False


def test_the_boards_preset_or_none_cannot_be_deleted(tmp_path):
    c = _client(tmp_path)
    r = c.delete("/api/presets/sw-improve", headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "sw-improve comes with the board and cannot be deleted.",
    )
    r = c.delete("/api/presets/nope", headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "There is no preset named nope.",
    )
    assert (presets.BUILTIN / "sw-improve.json").is_file()


def test_the_presets_folder_is_not_a_flow(tmp_path):
    _mine(tmp_path, "x", _preset_of(FLOW))
    assert _client(tmp_path).get("/api/flows").json() == []


def test_a_preset_keeps_the_model_lines_without_their_servers(tmp_path):
    """모델이 여럿인 단계 — 줄의 수·사고·관점과 끝내는 법은 남고, 서버·모델은 줄마다 빠진다."""
    flow = json.loads(json.dumps(FLOW))
    flow["steps"][0]["models"] = [
        {"endpoint": "local", "model": "m", "thinking": "off", "angle": "bugs"},
        {"endpoint": "far", "model": "m2", "thinking": "on"},
    ]
    flow["steps"][0]["ends"] = "merge"
    _flow_folder(tmp_path, flow)
    c = _client(tmp_path)
    assert c.post("/f/t/save-preset", headers=ORIGIN).status_code == 303
    row = _by_name(tmp_path)["t"]
    assert row["problem"] is None
    first = row["flow"]["steps"][0]
    assert first["models"] == [
        {"thinking": "off", "angle": "bugs"},
        {"thinking": "on"},
    ]
    assert first["ends"] == "merge"


def test_a_preset_written_before_1_65_says_why(tmp_path):
    old = _preset_of(FLOW)
    for s in old["steps"]:
        if s.pop("models", None):
            s["thinking"] = "off"
    _mine(tmp_path, "old", old)
    row = _by_name(tmp_path)["old"]
    assert (row["problem"], row["flow"]) == (
        "Step 1 (write) needs at least one model.",
        None,
    )


def test_a_preset_keeps_how_a_step_ends(tmp_path):
    flow = json.loads(json.dumps(FLOW))
    line = {"endpoint": "local", "model": "m", "thinking": "off"}
    flow["steps"][0].update(models=[line, line], ends="vote", rounds=4)
    _flow_folder(tmp_path, flow)
    c = _client(tmp_path)
    assert c.post("/f/t/save-preset", headers=ORIGIN).status_code == 303
    row = _by_name(tmp_path)["t"]
    assert row["problem"] is None
    first = row["flow"]["steps"][0]
    assert (first["ends"], first["rounds"]) == ("vote", 4)


# ── 명세 (v1.84.0) ──


def test_the_boards_presets_say_when_to_use_them_and_what_each_step_does(tmp_path):
    for p in _by_name(tmp_path).values():
        what, *rest = p["description"].splitlines()
        assert what and [line.split(":")[0] for line in rest] == [
            "Use when",
            "Not for",
            "Needs",
        ]
        for s in p["flow"]["steps"]:
            assert ("does" in s) == (s["by"] == "model")
