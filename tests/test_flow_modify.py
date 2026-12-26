"""흐름 고치기 (v1.61.0) — 멈춘 흐름의 flow.json 을 그 자리에서 고친다.

규칙 하나: 흐름은 멈춰 있을 때만 고칠 수 있고, 저장은 그 흐름의 모든 방을 새 정의에 맞춘다 — 방마다 STEP.md 를
다시 쓰고, 저장된 서버·모델·사고가 그 단계의 값과 다르면 방을 내린 뒤 저장값을 바꾼다. 방은 지우지 않는다.

흐름은 `test_flow_engine.Bench` 의 것(`<tmp>/flows/t`), 단계의 글은 Bench 의 엔진 사본을 `PYTHONPATH` 로 부른다.
방은 띄우지 않는다 — 내리기(`instances.stop_instance`)는 갈아 끼워 부른 순서와 그때의 저장값을 적는다."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch
from test_flow_engine import FLOW, Bench

from agent_board import instances
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.flow.serve import flow_page, saved_sentence
from agent_board.flow_modify import FIXED, RUNNING
from agent_board.store import Store

BOARD_URL = "http://localhost"
ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 요청 — 사람만 하는 쓰기에는 꼭 있어야 한다
STATIC = Path(__file__).resolve().parent.parent / "agent_board" / "static"


def _servers(tmp_path: Path) -> None:
    """서버 둘 — local(m·m2·big)과 far(big). 기본은 local."""
    bound = {"dialect": "json_fc"}
    (tmp_path / "models.json").write_text(
        json.dumps(
            {
                "endpoints": {
                    "local": {"models": {"m": bound, "m2": bound, "big": bound}},
                    "far": {"models": {"big": bound}},
                }
            }
        ),
        encoding="utf-8",
    )
    url = {"provider": "openai", "base_url": "http://127.0.0.1:1/v1"}
    (tmp_path / "config.json").write_text(
        json.dumps({"endpoint": "local", "endpoints": {"local": url, "far": url}}),
        encoding="utf-8",
    )


@pytest.fixture
def bench(tmp_path, monkeypatch):
    bench = Bench(tmp_path)
    for (
        k,
        v,
    ) in (
        bench.env.items()
    ):  # 보드가 부르는 엔진(`flow step-text`)은 이 Bench 의 사본이다
        monkeypatch.setenv(k, v)
    _servers(tmp_path)
    return bench


@pytest.fixture
def board(tmp_path, bench):
    cfg = Config(
        data_dir=tmp_path,
        workspaces_root=tmp_path / "ws",
        models_json=tmp_path / "models.json",
        agent_cli_config_json=tmp_path / "config.json",
    )
    store = Store(cfg.db_path)
    app = create_app(
        cfg, store=store, orchestrator=FakeOrch(), keepalive=FakeKeepalive()
    )
    return cfg, store, TestClient(app, base_url=BOARD_URL)


@pytest.fixture
def stops(monkeypatch, board):
    """내리기를 갈아 끼운다 — (글 id, 그때 저장된 모델) 을 차례로 적는다."""
    _cfg, store, _c = board
    seen: list[tuple[str, str]] = []

    def stop_instance(workspace, session_id, *, wait_s=0.0):
        post_id = Path(workspace).name
        seen.append((post_id, store.get(post_id).knobs.get("model")))
        return True

    monkeypatch.setattr(instances, "stop_instance", stop_instance)
    return seen


def _edited(**step_changes) -> dict:
    """FLOW 에서 단계 이름 → 고칠 칸으로 바꾼 정의. 서버·모델·사고는 그 단계의 하나뿐인 모델 줄의 칸이다."""
    flow = copy.deepcopy(FLOW)
    for s in flow["steps"]:
        for k, v in step_changes.get(s["name"], {}).items():
            line = k in ("endpoint", "model", "thinking")
            (s["models"][0] if line else s)[k] = v
    return flow


def _on_disk(bench: Bench) -> dict:
    return json.loads((bench.dir / "flow.json").read_text(encoding="utf-8"))


def _room(
    store, cfg, *, flow, step, case, knobs, endpoint="local", step_md="old", entrant="A"
):
    post = store.create_post(
        topic=f"{flow} #{case} {step}",
        knobs={"ask": False, **knobs},
        endpoint=endpoint,
        flow={"name": flow, "step": step, "entrant": entrant, "case": case},
    )
    ws = cfg.workspace_for(post.post_id)
    ws.mkdir(parents=True)
    (ws / "STEP.md").write_text(step_md, encoding="utf-8")
    return post.post_id


# ── 저장 ──


def test_a_stopped_flow_saves_the_editable_fields(board, bench):
    _cfg, _store, c = board
    new = _edited(write={"model": "big", "thinking": "on", "prompt": "Write it again."})
    new["rules"] = "Be kind."
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert r.status_code == 200 and r.json() == {"url": "/f/t/?saved=0"}
    assert _on_disk(bench) == new


def test_only_the_editable_fields_are_taken(board, bench):
    """받은 정의의 다른 열쇠는 옮기지 않는다 — 저장하는 것은 지금의 정의에 고칠 칸만 옮긴 것이다."""
    _cfg, _store, c = board
    new = _edited(write={"prompt": "Changed.", "extra": "x"})
    new["writer"] = {"endpoint": "local", "model": "m"}
    assert c.post("/f/t/modify", json=new, headers=ORIGIN).status_code == 200
    want = copy.deepcopy(FLOW)
    want["steps"][0]["prompt"] = "Changed."
    assert _on_disk(bench) == want


def test_a_running_flow_is_refused_and_nothing_is_written(board, bench, stops):
    cfg, store, c = board
    before = (bench.dir / "flow.json").read_bytes()
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    post = _room(store, cfg, flow="t", step="write", case=1, knobs={"model": "m"})
    r = c.post("/f/t/modify", json=_edited(write={"model": "big"}), headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, RUNNING)
    assert (bench.dir / "flow.json").read_bytes() == before
    assert stops == [] and store.get(post).knobs == {"model": "m", "ask": False}
    assert (cfg.workspace_for(post) / "STEP.md").read_text(encoding="utf-8") == "old"


def _renamed():
    f = copy.deepcopy(FLOW)
    f["steps"][0]["name"] = "draft"
    f["steps"][1]["to"] = ["draft", "check"]
    return f


def _sent_elsewhere():
    f = copy.deepcopy(FLOW)
    f["steps"][1]["to"] = ["check"]
    return f


def _added():
    f = copy.deepcopy(FLOW)
    f["steps"].insert(2, {**FLOW["steps"][1], "name": "again", "to": []})
    return f


def _who():
    f = copy.deepcopy(FLOW)
    f["steps"][2] = {**FLOW["steps"][1], "name": "check", "to": ["you", "write"]}
    return f


@pytest.mark.parametrize(
    "new",
    [
        pytest.param(_renamed(), id="step-name"),
        pytest.param(_sent_elsewhere(), id="sends-to"),
        pytest.param(_added(), id="added-step"),
        pytest.param(_who(), id="done-by"),
        pytest.param({**FLOW, "name": "u"}, id="flow-name"),
        pytest.param({"steps": "no"}, id="not-a-flow"),
    ],
)
def test_the_structure_cannot_change(board, bench, new):
    _cfg, _store, c = board
    before = (bench.dir / "flow.json").read_bytes()
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, FIXED)
    assert (bench.dir / "flow.json").read_bytes() == before


@pytest.mark.parametrize(
    ("change", "said"),
    [
        pytest.param(
            {"endpoint": "gone"},
            "Step 1 (write): Server 'gone' is not in the settings",
            id="no-server",
        ),
        pytest.param(
            {"model": "nope"},
            "Step 1 (write): Model 'nope' has no dialect binding on server 'local'",
            id="no-model",
        ),
        pytest.param(
            {"prompt": "  "}, "Step 1 (write) needs a prompt.", id="definition"
        ),
    ],
)
def test_a_server_or_model_that_is_not_there_is_refused(board, bench, change, said):
    _cfg, _store, c = board
    before = (bench.dir / "flow.json").read_bytes()
    r = c.post("/f/t/modify", json=_edited(write=change), headers=ORIGIN)
    assert r.status_code == 409 and r.json()["detail"].startswith(said)
    assert (bench.dir / "flow.json").read_bytes() == before


def test_writes_need_a_browser_and_a_flow(board, bench):
    _cfg, _store, c = board
    before = (bench.dir / "flow.json").read_bytes()
    assert c.post("/f/t/modify", json=_edited()).status_code == 403
    assert (bench.dir / "flow.json").read_bytes() == before
    assert c.post("/f/nope/modify", json=_edited(), headers=ORIGIN).status_code == 404
    assert c.get("/f/nope/modify").status_code == 404


def test_the_draft_is_not_touched(board, bench, tmp_path):
    _cfg, _store, c = board
    draft = tmp_path / "flows" / ".draft" / "flow.json"
    draft.parent.mkdir(parents=True)
    draft.write_text('{"name": "half", "steps": []}', encoding="utf-8")
    before = draft.read_bytes()
    c.post("/f/t/modify", json=_edited(write={"prompt": "New."}), headers=ORIGIN)
    assert draft.read_bytes() == before


# ── 맞추기 ──


def test_every_room_of_the_flow_gets_the_new_step_text(board, bench, stops):
    cfg, store, c = board
    w = _room(store, cfg, flow="t", step="write", case=1, knobs={"model": "m"})
    rv = _room(
        store,
        cfg,
        flow="t",
        step="review",
        case=1,
        knobs={"model": "m2", "thinking": "on"},
    )
    new = _edited(write={"prompt": "Write it again."})
    new["rules"] = "Be kind."
    assert c.post("/f/t/modify", json=new, headers=ORIGIN).status_code == 200
    bench.write_flow(
        new
    )  # Bench 의 엔진도 같은 파일을 읽는다 — 같은 글이 나오는지 견준다
    for post, step in ((w, "write"), (rv, "review")):
        text = (cfg.workspace_for(post) / "STEP.md").read_text(encoding="utf-8")
        assert text == bench.ok("step-text", step=step)
        assert "## Rules for every step\n\nBe kind." in text
    assert "Write it again." in (cfg.workspace_for(w) / "STEP.md").read_text(
        encoding="utf-8"
    )
    assert stops == []  # 서버·모델·사고가 같다 — 방을 내리지 않는다


def test_only_rooms_whose_settings_differ_go_down_and_keep_their_other_knobs(
    board, bench, stops
):
    cfg, store, c = board
    w = _room(
        store,
        cfg,
        flow="t",
        step="write",
        case=1,
        knobs={"model": "m", "thinking": "off", "max_agents": 3},
    )
    w2 = _room(store, cfg, flow="t", step="write", case=2, knobs={"model": "m"})
    rv = _room(
        store,
        cfg,
        flow="t",
        step="review",
        case=1,
        knobs={"model": "m2", "thinking": "on"},
    )
    new = _edited(write={"endpoint": "far", "model": "big", "thinking": "on"})
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert r.json() == {"url": "/f/t/?saved=2"}
    # 내린 뒤에 바꾼다 — 내릴 때의 저장값은 아직 옛 모델
    assert stops == [(w, "m"), (w2, "m")]
    assert store.get(w).knobs == {
        "model": "big",
        "thinking": "on",
        "max_agents": 3,
        "ask": False,
    }
    assert store.get(w).endpoint == "far"
    assert store.get(w2).knobs == {"model": "big", "thinking": "on", "ask": False}
    assert store.get(rv).knobs == {
        "model": "m2",
        "thinking": "on",
        "ask": False,
    }  # 같은 값 — 그대로
    assert store.get(rv).endpoint == "local"


def test_other_flows_rooms_and_plain_posts_are_not_touched(board, bench, stops):
    cfg, store, c = board
    other = _room(store, cfg, flow="u", step="write", case=1, knobs={"model": "m"})
    plain = store.create_post(topic="plain", knobs={"model": "m"}, endpoint="local")
    new = _edited(write={"model": "big"})
    assert c.post("/f/t/modify", json=new, headers=ORIGIN).json() == {
        "url": "/f/t/?saved=0"
    }
    assert stops == []
    assert (cfg.workspace_for(other) / "STEP.md").read_text(encoding="utf-8") == "old"
    assert store.get(other).knobs == {"model": "m", "ask": False}
    assert store.get(plain.post_id).knobs == {"model": "m"}


def test_a_room_whose_folder_is_gone_still_gets_its_settings(board, bench, stops):
    cfg, store, c = board
    w = _room(store, cfg, flow="t", step="write", case=1, knobs={"model": "m"})
    (cfg.workspace_for(w) / "STEP.md").unlink()
    cfg.workspace_for(w).rmdir()
    c.post("/f/t/modify", json=_edited(write={"model": "big"}), headers=ORIGIN)
    assert store.get(w).knobs["model"] == "big" and not cfg.workspace_for(w).exists()


# ── 확인과 화면의 값 ──


def test_preview_names_the_rooms_that_will_restart_and_writes_nothing(
    board, bench, stops
):
    cfg, store, c = board
    _room(store, cfg, flow="t", step="write", case=2, knobs={"model": "m"})
    _room(
        store,
        cfg,
        flow="t",
        step="review",
        case=1,
        knobs={"model": "m2", "thinking": "on"},
    )
    _room(store, cfg, flow="t", step="write", case=1, knobs={"model": "m"})
    before = (bench.dir / "flow.json").read_bytes()
    got = c.post("/api/flows/t/preview", json=_edited(write={"model": "big"})).json()
    assert got == {"problem": None, "restart": ["#1 write", "#2 write"]}
    assert (bench.dir / "flow.json").read_bytes() == before and stops == []
    bad = c.post("/api/flows/t/preview", json=_renamed()).json()
    assert bad == {"problem": FIXED, "restart": []}
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    assert c.post("/api/flows/t/preview", json=_edited()).json()["problem"] == RUNNING


def test_the_definition_and_the_switch_are_read_for_the_screen(board, bench):
    _cfg, _store, c = board
    assert c.get("/api/flows/t").json() == {"flow": FLOW, "running": False}
    (bench.dir / "state").mkdir(exist_ok=True)
    (bench.dir / "state" / "started").touch()
    assert c.get("/api/flows/t").json()["running"] is True


def test_the_modify_screen_is_drawn_by_the_board(board, bench):
    _cfg, _store, c = board
    r = c.get("/f/t/modify")
    assert r.status_code == 200
    assert "<div id='modify' data-flow='t'></div>" in r.text
    assert (
        "<script src='/static/flow-pick.js'></script><script src='/static/flow-modify.js'></script>"
        in r.text
    )
    assert "<a href='/f/t/'>t</a> › Modify" in r.text


def test_the_modify_screen_has_no_structure_controls():
    """단계를 더하거나 빼거나 옮기거나 이름·누가·갈 곳을 고치는 칸이 없다(새 흐름 화면에는 있는 것들)."""
    js = (STATIC / "flow-modify.js").read_text(encoding="utf-8")
    for control in (
        "data-mv",
        "data-rm",
        "data-who",
        "data-to",
        'data-act="add"',
        'type="text"',
    ):
        assert control not in js, control


# ── 흐름 화면의 Modify ──


def _state(running: bool) -> dict:
    return {
        "name": "t",
        "running": running,
        "sentence": "Stopped" if not running else "A room is working: #1 write",
        "open": 0,
        "need_you": 0,
        "steps": [],
        "done": [],
        "waiting": {},
        "ended": {},
        "shared": "/x/shared",
    }


def test_modify_is_only_pressable_when_the_flow_is_stopped():
    stopped = flow_page(_state(False), "/f/t")
    assert (
        "<form method='get' action='/f/t/modify'><button>Modify</button></form>"
        in stopped
    )
    assert "Stop the flow to modify it." not in stopped
    running = flow_page(_state(True), "/f/t")
    assert (
        "<button disabled>Modify</button><span class='mute' style='font-size:13px'>"
        "Stop the flow to modify it.</span>" in running
    )
    assert "action='/f/t/modify'" not in running


def test_after_saving_the_stopped_screen_says_how_many_rooms_restart():
    assert (
        "<p class='sentence'>Saved. 1 room will restart with the new settings. "
        in flow_page(_state(False), "/f/t", saved=1)
    )
    assert saved_sentence(0) == "Saved. Press Start to go on."
    assert saved_sentence(3) == (
        "Saved. 3 rooms will restart with the new settings. Press Start to go on."
    )
    assert "Saved." not in flow_page(_state(True), "/f/t", saved=1)  # 이미 다시 돈다


def test_a_room_taken_down_loses_its_route_and_the_others_keep_theirs(
    tmp_path, bench, monkeypatch
):
    """내린 방의 길(`/s/<id>`)을 지운다 — 방 지우기·다시 띄우기와 같은 짝. 값이 같은 방의 길은 그대로."""

    class SpyRouter:
        def __init__(self):
            self.removed: list[str] = []

        def mount(self, app):
            pass

        def ensure_route(self, post_id, port):
            pass

        def remove_route(self, post_id):
            self.removed.append(post_id)

    monkeypatch.setattr(instances, "stop_instance", lambda *a, **kw: True)
    cfg = Config(
        data_dir=tmp_path,
        workspaces_root=tmp_path / "ws",
        models_json=tmp_path / "models.json",
        agent_cli_config_json=tmp_path / "config.json",
    )
    store = Store(cfg.db_path)
    spy = SpyRouter()
    c = TestClient(
        create_app(
            cfg,
            store=store,
            router=spy,
            orchestrator=FakeOrch(),
            keepalive=FakeKeepalive(),
        ),
        base_url=BOARD_URL,
    )
    w = _room(store, cfg, flow="t", step="write", case=1, knobs={"model": "m"})
    rv = _room(
        store,
        cfg,
        flow="t",
        step="review",
        case=1,
        knobs={"model": "m2", "thinking": "on"},
    )
    r = c.post("/f/t/modify", json=_edited(write={"model": "big"}), headers=ORIGIN)
    assert r.json() == {"url": "/f/t/?saved=1"}
    assert spy.removed == [w] and rv not in spy.removed


# ── 모델이 여럿인 단계 (v1.65.0) ──


def _several(*lines: dict) -> dict:
    """write 가 여러 모델의 단계인 정의 — 줄마다 (local · m · off) 에 ``lines`` 의 칸을 얹는다."""
    flow = copy.deepcopy(FLOW)
    base = {"endpoint": "local", "model": "m", "thinking": "off"}
    flow["steps"][0]["models"] = [{**base, **line} for line in lines]
    flow["steps"][0]["ends"] = "merge"
    return flow


def test_models_can_be_added_and_removed(board, bench):
    _cfg, _store, c = board
    three = _several({"angle": "bugs"}, {"model": "m2"}, {"model": "big"})
    assert c.post("/f/t/modify", json=three, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == three
    assert c.post("/f/t/modify", json=FLOW, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == FLOW  # `ends` 도 빠진다


def test_every_model_line_is_checked(board, bench):
    _cfg, _store, c = board
    r = c.post("/f/t/modify", json=_several({}, {"model": "nope"}), headers=ORIGIN)
    assert r.status_code == 409
    assert r.json()["detail"].startswith("Step 1 (write): Model 'nope' has no dialect")


def test_the_number_of_models_stays_while_a_task_is_at_the_step(board, bench):
    """이름이 자리 순서라 — 그 단계에 건이 있는 동안은 줄을 더하거나 빼지 않는다. 다른 칸과 다른 단계는 고칠 수 있다."""
    _cfg, _store, c = board
    n = bench.new()
    said = (
        f"Step 1 (write): task #{n} is at this step. "
        "Add or remove models when it has moved on."
    )
    two = _several({}, {"model": "m2"})
    r = c.post("/f/t/modify", json=two, headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, said)
    assert c.post("/api/flows/t/preview", json=two).json()["problem"] == said
    assert _on_disk(bench) == FLOW
    changed = _edited(write={"model": "big"})
    assert c.post("/f/t/modify", json=changed, headers=ORIGIN).status_code == 200
    bench.send("write", n)
    assert c.post("/f/t/modify", json=two, headers=ORIGIN).status_code == 200


def test_each_room_follows_its_own_model_line(board, bench, stops):
    cfg, store, c = board
    bench.write_flow(_several({"angle": "bugs"}, {"model": "m2", "angle": "callers"}))
    a = _room(
        store, cfg, flow="t", step="write", case=1, knobs={"model": "m"}, entrant="A"
    )
    b = _room(
        store, cfg, flow="t", step="write", case=1, knobs={"model": "m2"}, entrant="B"
    )
    gone = _room(
        store, cfg, flow="t", step="write", case=1, knobs={"model": "big"}, entrant="C"
    )  # 정의에 없는 참가자
    new = _several({"angle": "bugs"}, {"model": "big", "angle": "tests"})
    assert c.post("/api/flows/t/preview", json=new).json()["restart"] == ["#1 write B"]
    r = c.post("/f/t/modify", json=new, headers=ORIGIN)
    assert r.json() == {"url": "/f/t/?saved=1"}
    assert stops == [(b, "m2")]
    assert store.get(a).knobs == {"model": "m", "ask": False}
    assert store.get(b).knobs["model"] == "big"

    def md(post: str) -> str:
        return (cfg.workspace_for(post) / "STEP.md").read_text(encoding="utf-8")

    assert "## Your angle\n\nbugs\n" in md(a)
    assert "## Your angle\n\ntests\n" in md(b)
    assert md(gone) == "old"  # 건드리지 않는다 — Start 뒤의 바퀴가 지운다


# ── 끝내는 법 (v1.66.0) ──


def test_how_a_step_ends_stays_while_a_task_is_there(board, bench):
    """모델의 수와 같다 — 이미 낸 결과와 표는 그 끝내는 법으로 읽힌다. `rounds` 를 안 적은 것과 10 은 같은 값이다."""
    _cfg, _store, c = board
    merge = _several({}, {"model": "m2"})
    vote = copy.deepcopy(merge)
    vote["steps"][0].update(ends="vote", rounds=4)
    bench.write_flow(merge)
    n = bench.new()
    said = (
        f"Step 1 (write): task #{n} is at this step. "
        "Change how it ends when it has moved on."
    )
    r = c.post("/f/t/modify", json=vote, headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, said)
    assert _on_disk(bench) == merge
    bench.human(n, "drop", note="no")
    assert c.post("/f/t/modify", json=vote, headers=ORIGIN).status_code == 200
    assert _on_disk(bench) == vote
    bench.new()
    fewer = copy.deepcopy(vote)
    fewer["steps"][0]["rounds"] = 3
    r = c.post("/f/t/modify", json=fewer, headers=ORIGIN)
    assert r.json()["detail"].endswith("Change how it ends when it has moved on.")
    bad = copy.deepcopy(vote)
    bad["steps"][0]["rounds"] = 0
    r = c.post("/f/t/modify", json=bad, headers=ORIGIN)
    assert r.json()["detail"] == "Step 1 (write) needs rounds from 1 to 10."
    del vote["steps"][0]["rounds"]
    bench.write_flow(vote)
    ten = copy.deepcopy(vote)
    ten["steps"][0]["rounds"] = 10
    assert c.post("/f/t/modify", json=ten, headers=ORIGIN).status_code == 200
