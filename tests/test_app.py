"""Board HTTP API + UI wiring (DESIGN §3/§10).

create_app builds the real Store but accepts injected orchestrator/keepalive so
the create/list/delete/force-active endpoints are tested without spawning real
agent-cli instances.
"""

from __future__ import annotations

import asyncio
import json
import os
import re

import pytest
from fastapi.testclient import TestClient

from agent_board import osdep, sessions
from agent_board.app import (
    acquire_singleton_lock,
    create_app,
    enforce_bind_policy,
    gateway_banner,
)
from agent_board.config import Config
from agent_board.store import Store

# 방언 바인딩이 있는 모델만 방을 만들 수 있다 (v1.33.0) — 픽스처 레지스트리.
BOUND_MODELS = {
    "m": {"dialect": "json_fc"},
    "Qwen-X": {"dialect": "json_fc"},
    "Qwen3.6": {"dialect": "xml_fc"},
    "unbound": {"context_window": 1000},
}


# 시험 클라이언트가 보드에 붙는 주소 — 기본 `testserver` 는 이름이라 요청 출처 규칙(v1.52.0)이 거절한다.
# 사람이 쓰는 주소(localhost)로 부른다; 규칙 자체는 tests/test_request_origin.py 가 본다.
BOARD_URL = "http://localhost"


def _registry(tmp_path, models=None, server="home"):
    """서버 ``server`` 의 모델 표(v1.48.0 서버별 모양)와, 없으면 그 서버 하나가 기본인 config.json."""
    import json

    reg = tmp_path / "models.json"
    reg.write_text(
        json.dumps(
            {
                "endpoints": {
                    server: {"models": BOUND_MODELS if models is None else models}
                }
            }
        )
    )
    cfg = tmp_path / "config.json"
    if not cfg.exists():
        cfg.write_text(
            json.dumps(
                {
                    "endpoint": server,
                    "endpoints": {
                        server: {
                            "provider": "openai",
                            "base_url": "http://127.0.0.1:1/v1",
                        }
                    },
                }
            )
        )
    return reg


class TestEnforceBindPolicy:
    """AUDIT B-1: board-proxy has no auth, so a non-loopback bind exposes the
    control plane unauthenticated. main() must refuse it unless opted in."""

    @pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
    def test_loopback_allowed(self, host):
        enforce_bind_policy(host, "board-proxy")  # no raise

    @pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::"])
    def test_board_proxy_non_loopback_refused(self, host):
        with pytest.raises(SystemExit) as ei:
            enforce_bind_policy(host, "board-proxy")
        assert ei.value.code == 1

    @pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10"])
    def test_opt_in_allows_non_loopback(self, host):
        enforce_bind_policy(host, "board-proxy", allow_unauth_lan=True)  # no raise

    def test_caddy_non_loopback_not_refused_here(self):
        # caddy embeds per-route auth; its non-loopback bind is a separate
        # (warning-only) footgun handled in main(), not a hard refusal.
        enforce_bind_policy("0.0.0.0", "caddy")  # no raise


class FakeOrch:
    def __init__(self):
        self.opened = []
        self.restarted = []

    async def open(self, post_id):
        self.opened.append(post_id)
        return f"/s/{post_id}/"

    async def restart(self, post_id):
        self.restarted.append(post_id)
        return f"/s/{post_id}/?token=T"


class FakeKeepalive:
    def __init__(self):
        self.enabled = []
        self.disabled = []

    async def enable(self, post_id):
        self.enabled.append(post_id)

    async def disable(self, post_id):
        self.disabled.append(post_id)


def _wait_clone(c, post_id, timeout=5.0):
    """복제는 백그라운드 작업이다 (v1.42.0) — 끝날 때까지 ``GET …/clone`` 을 폴링해
    마지막 스냅샷을 돌려준다(작업이 이미 버려졌으면 None)."""
    import time as _t

    end = _t.time() + timeout
    while True:
        r = c.get(f"/api/posts/{post_id}/clone")
        if r.status_code == 404:
            return None
        snap = r.json()
        if snap["state"] != "running":
            return snap
        if _t.time() > end:
            raise AssertionError(f"clone still running: {snap}")
        _t.sleep(0.02)


def _client(tmp_path, *, orch=None, keepalive=None):
    cfg = Config(
        data_dir=tmp_path / "data",
        workspaces_root=tmp_path / "ws",
        models_json=_registry(tmp_path),
        agent_cli_config_json=tmp_path / "config.json",
    )
    store = Store(cfg.db_path)
    app = create_app(
        cfg,
        store=store,
        orchestrator=orch or FakeOrch(),
        keepalive=keepalive or FakeKeepalive(),
    )
    return cfg, store, TestClient(app, base_url=BOARD_URL)


class TestPostsApi:
    def test_index_served(self, tmp_path):
        _, _, c = _client(tmp_path)
        r = c.get("/")
        assert r.status_code == 200 and "agent-board" in r.text.lower()

    def test_list_empty(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert c.get("/api/posts").json() == []

    def test_list_builds_its_rows_off_the_event_loop(self, tmp_path, monkeypatch):
        _, store, c = _client(tmp_path)
        store.create_post(topic="t")
        on_loop = []

        def last_query_record(ws, sid):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                on_loop.append(False)
            else:
                on_loop.append(True)

        monkeypatch.setattr(sessions, "last_query_record", last_query_record)
        assert len(c.get("/api/posts").json()) == 1
        assert on_loop == [False]

    def test_create_makes_workspace_and_lists(self, tmp_path):
        cfg, _, c = _client(tmp_path)
        r = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "DOOM 만들기"})
        assert r.status_code == 200
        pid = r.json()["post_id"]
        assert cfg.workspace_for(pid).is_dir()  # workspace created
        posts = c.get("/api/posts").json()
        assert len(posts) == 1
        assert posts[0]["topic"] == "DOOM 만들기"
        assert posts[0]["status"] == "idle"  # never opened
        assert posts[0]["last_query"] is None
        assert posts[0]["created_at"]  # creation date present
        assert posts[0]["last_query_at"] is None  # no query yet
        assert posts[0]["awaiting_input"] is False  # not waiting on input

    def test_created_id_is_short_and_workspace_derived_from_it(self, tmp_path):
        """v1.30.0: the id is short + random, and the workspace is still a pure
        function of it (nothing new stored)."""
        from agent_board.ids import ALPHABET, ID_LENGTH

        cfg, _, c = _client(tmp_path)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        assert len(pid) == ID_LENGTH
        assert set(pid) <= set(ALPHABET)
        assert cfg.workspace_for(pid) == cfg.workspaces_root / pid
        assert cfg.workspace_for(pid).is_dir()

    def test_create_never_reuses_an_orphaned_workspace_directory(self, tmp_path):
        """A directory left behind by a half-finished delete must not be handed
        to a new post — it would inherit someone else's files."""
        cfg, _, c = _client(tmp_path)
        import agent_board.store as store_mod
        from agent_board.ids import new_post_id

        orphan = new_post_id()
        (cfg.workspaces_root / orphan).mkdir(parents=True)
        (cfg.workspaces_root / orphan / "secret.txt").write_text("old post files")

        real = new_post_id()
        seq = iter([orphan, real])
        orig = store_mod.new_post_id
        store_mod.new_post_id = lambda: next(seq, orig())
        try:
            pid = c.post(
                "/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}
            ).json()["post_id"]
        finally:
            store_mod.new_post_id = orig
        assert pid == real
        assert (cfg.workspaces_root / orphan / "secret.txt").read_text() == (
            "old post files"
        )

    def test_post_id_is_listed_so_the_ui_can_show_it(self, tmp_path):
        """Short random ids say nothing about which post they belong to, so the
        dashboard has to surface the id to make disk ↔ card mapping possible."""
        _, _, c = _client(tmp_path)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        assert c.get("/api/posts").json()[0]["post_id"] == pid

    def test_create_ignores_directive_and_writes_no_file(self, tmp_path):
        # The board no longer writes DIRECTIVE.md — a stray ``directive`` key is
        # ignored (extra field) and nothing is written to the workspace.
        cfg, _, c = _client(tmp_path)
        r = c.post(
            "/api/posts",
            json={"knobs": {"model": "m"}, "topic": "t", "directive": "항상 한국어로"},
        )
        assert r.status_code == 200
        pid = r.json()["post_id"]
        assert not (cfg.workspace_for(pid) / ".agent-cli" / "DIRECTIVE.md").exists()

    def test_create_requires_topic(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert c.post("/api/posts", json={}).status_code == 422

    def test_delete_removes_post_and_workspace(self, tmp_path):
        cfg, _, c = _client(tmp_path)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        ws = cfg.workspace_for(pid)
        assert ws.is_dir()
        assert c.delete(f"/api/posts/{pid}").status_code == 200
        assert not ws.exists()  # workspace dir removed (board-owned)
        assert c.get("/api/posts").json() == []

    def test_delete_missing_404(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert c.delete("/api/posts/nope").status_code == 404

    def test_delete_deregisters_route(self, tmp_path):
        # else a deleted post leaves a dangling /s/<id> gateway route (found in
        # real-Caddy e2e: remove_route was never wired into delete).
        class SpyRouter:
            def __init__(self):
                self.removed = []

            def mount(self, app):
                pass

            def ensure_route(self, post_id, port):
                pass

            def remove_route(self, post_id):
                self.removed.append(post_id)

        cfg = Config(
            data_dir=tmp_path / "d",
            workspaces_root=tmp_path / "w",
            models_json=_registry(tmp_path),
            agent_cli_config_json=tmp_path / "config.json",
        )
        store = Store(cfg.db_path)
        spy = SpyRouter()
        app = create_app(
            cfg,
            store=store,
            router=spy,
            orchestrator=FakeOrch(),
            keepalive=FakeKeepalive(),
        )
        client = TestClient(app, base_url=BOARD_URL)
        pid = client.post(
            "/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}
        ).json()["post_id"]
        client.delete(f"/api/posts/{pid}")
        assert spy.removed == [pid]

    def test_open_calls_orchestrator(self, tmp_path):
        orch = FakeOrch()
        _cfg, _, c = _client(tmp_path, orch=orch)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        r = c.post(f"/api/posts/{pid}/open")
        assert r.status_code == 200
        assert r.json()["url"] == f"/s/{pid}/"
        assert orch.opened == [pid]

    def test_open_missing_404(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert c.post("/api/posts/nope/open").status_code == 404

    def test_restart_calls_orchestrator(self, tmp_path):
        orch = FakeOrch()
        _cfg, _, c = _client(tmp_path, orch=orch)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        r = c.post(f"/api/posts/{pid}/restart")
        assert r.status_code == 200
        assert r.json()["url"] == f"/s/{pid}/?token=T"
        assert orch.restarted == [pid]

    def test_restart_missing_404(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert c.post("/api/posts/nope/restart").status_code == 404

    def test_force_active_on_off(self, tmp_path):
        ka = FakeKeepalive()
        _cfg, store, c = _client(tmp_path, keepalive=ka)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]

        c.post(f"/api/posts/{pid}/force_active", json={"enabled": True})
        assert store.get(pid).force_active is True
        assert ka.enabled == [pid]

        c.post(f"/api/posts/{pid}/force_active", json={"enabled": False})
        assert store.get(pid).force_active is False
        assert ka.disabled == [pid]


class TestGatewaySelection:
    def _proxy_paths(self, tmp_path, gateway):
        cfg = Config(
            data_dir=tmp_path / "d", workspaces_root=tmp_path / "w", gateway=gateway
        )
        store = Store(cfg.db_path)
        app = create_app(
            cfg, store=store, orchestrator=FakeOrch(), keepalive=FakeKeepalive()
        )
        # the /s/<id> reverse-proxy catch-all (NOT the /api/posts/{post_id} API)
        return [
            p for r in app.routes if (p := getattr(r, "path", "")).startswith("/s/")
        ]

    def test_caddy_gateway_mounts_revive_fallback(self, tmp_path):
        # Caddy proxies live /s/<id> itself, but the board mounts a GET/HEAD
        # revive handler for the fall-through (route dropped on death → reopen).
        # Behaviour (302/503) is covered in test_caddy_router.TestCaddyRevive.
        assert self._proxy_paths(tmp_path, "caddy")  # non-empty (revive routes)

    def test_board_proxy_gateway_mounts_catchall(self, tmp_path):
        assert self._proxy_paths(tmp_path, "board-proxy")  # non-empty


class TestModelSelection:
    def test_api_models_lists_registry(self, tmp_path):

        reg = _registry(tmp_path, {"Qwen-X": {"provider": "omlx"}})
        cfg = Config(
            data_dir=tmp_path / "d",
            workspaces_root=tmp_path / "w",
            models_json=reg,
            agent_cli_config_json=tmp_path / "config.json",
        )
        store = Store(cfg.db_path)
        c = TestClient(
            create_app(
                cfg, store=store, orchestrator=FakeOrch(), keepalive=FakeKeepalive()
            ),
            base_url=BOARD_URL,
        )
        out = c.get("/api/models").json()
        assert out == [
            {
                "id": "Qwen-X",
                "provider": "omlx",
                "context_window": None,
                "dialect": None,
            }
        ]

    def test_create_with_model_persists(self, tmp_path):
        _cfg, store, c = _client(tmp_path)
        pid = c.post(
            "/api/posts", json={"topic": "t", "knobs": {"model": "Qwen-X"}}
        ).json()["post_id"]
        assert store.get(pid).model == "Qwen-X"
        row = c.get("/api/posts").json()[0]
        assert row["model"] == "Qwen-X" and row["knobs"] == {"model": "Qwen-X"}

    def test_create_without_model_is_400(self, tmp_path):
        # v1.33.0: "(기본)" 없음 — 모델은 필수 (v1.36.0: knobs 안의 model)
        _, store, c = _client(tmp_path)
        r = c.post("/api/posts", json={"topic": "t"})
        assert r.status_code == 400 and r.json()["detail"] == {
            "reason": "model_required",
            "message": "This room has no model — pick one",
        }
        assert store.list_posts() == []


class TestKnobs:
    """v1.36.0 (agent-cli ≥ 10.45.0/10.46.0 짝): 노브는 생성 폼 한 번 + 방의 거울."""

    def test_spec_endpoint_serves_the_table(self, tmp_path):
        _, _, c = _client(tmp_path)
        d = c.get("/api/knobs/spec").json()
        assert d["full"] is True
        assert [k["name"] for k in d["knobs"]] == [
            "model",
            "thinking",
            "max_agents",
            "stall",
            "auditor",
        ]

    def test_spec_endpoint_on_old_agent_cli_is_model_only(self, tmp_path, monkeypatch):
        from agent_board import knobs_spec

        monkeypatch.setattr(knobs_spec, "load", lambda b: tuple(knobs_spec._MODEL_ONLY))
        _, _, c = _client(tmp_path)
        d = c.get("/api/knobs/spec").json()
        assert d["full"] is False and [k["name"] for k in d["knobs"]] == ["model"]

    def test_create_stores_validated_knobs(self, tmp_path):
        _, store, c = _client(tmp_path)
        r = c.post(
            "/api/posts",
            json={
                "topic": "t",
                "knobs": {
                    "model": "m",
                    "thinking": "ON",
                    "max_agents": "3",
                    "stall": "10m",
                    "auditor": "on",
                    "": "",
                },
            },
        )
        assert r.status_code == 400  # "" 는 표에 없는 이름
        r = c.post(
            "/api/posts",
            json={
                "topic": "t",
                "knobs": {
                    "model": "m",
                    "thinking": "ON",
                    "max_agents": "3",
                    "stall": "10m",
                    "auditor": "on",
                },
            },
        )
        assert r.status_code == 200, r.json()
        pid = r.json()["post_id"]
        assert store.get(pid).knobs == {
            "model": "m",
            "thinking": "on",
            "max_agents": 3,
            "stall": "10m",
            "auditor": True,
        }

    def test_bad_knob_value_is_400_with_the_reason(self, tmp_path):
        _, store, c = _client(tmp_path)
        for knobs in (
            {"model": "m", "thinking": "sometimes"},
            {"model": "m", "max_agents": "many"},
            {"model": "m", "nope": 1},
        ):
            r = c.post("/api/posts", json={"topic": "t", "knobs": knobs})
            assert r.status_code == 400, knobs
            assert r.json()["detail"]["reason"] == "bad_knob"
        assert store.list_posts() == []

    def test_empty_values_mean_default(self, tmp_path):
        _, store, c = _client(tmp_path)
        pid = c.post(
            "/api/posts",
            json={"topic": "t", "knobs": {"model": "m", "thinking": "", "stall": None}},
        ).json()["post_id"]
        assert store.get(pid).knobs == {"model": "m"}

    def test_model_change_api_is_gone(self, tmp_path):
        """보드는 떠 있는 방에 쓰지 않는다 — 모델은 방 안의 🤖 칩에서 바꾼다."""
        _, _, c = _client(tmp_path)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        assert c.post(
            f"/api/posts/{pid}/model", json={"model_id": "Qwen-X"}
        ).status_code in (404, 405)
        assert "model_changeable" not in c.get("/api/posts").json()[0]

    def test_live_knobs_are_mirrored_into_the_store(self, tmp_path, monkeypatch):
        """방이 보고한 값(status.json knobs)이 저장값과 다르면 기록한다 — 방에서
        🤖 로 바꾼 모델이 다음 spawn 에 남는다. 보드가 방에 쓰는 길은 없다."""
        import json

        from agent_board import sessions

        cfg, store, c = _client(tmp_path)
        pid = c.post(
            "/api/posts", json={"knobs": {"model": "m", "thinking": "on"}, "topic": "t"}
        ).json()["post_id"]
        store.set_session_id(pid, "S1")
        sdir = cfg.workspace_for(pid) / ".agent-cli" / "sessions" / "S1"
        sdir.mkdir(parents=True)
        (sdir / "web.json").write_text(
            json.dumps({"session_id": "S1", "port": 1, "token": "t", "pid": 4242})
        )
        monkeypatch.setattr(sessions.instances, "pid_alive", lambda pid: True)
        live = {"model": "Qwen-X", "thinking": "on", "stall": 300, "auditor": False}
        (sdir / "status.json").write_text(
            json.dumps(
                {"busy": False, "awaiting_input": False, "viewers": 1, "knobs": live}
            )
        )
        row = c.get("/api/posts").json()[0]
        assert row["knobs"] == live and row["model"] == "Qwen-X"
        assert store.get(pid).knobs == live  # 기록됐다 → 다음 spawn 이 쓴다
        # 같은 값이면 쓰지 않는다 (불필요한 커밋 없음)
        calls = []
        monkeypatch.setattr(store, "set_knobs", lambda *a: calls.append(a))
        c.get("/api/posts")
        assert calls == []

    def test_old_instance_without_knobs_keeps_the_stored_values(
        self, tmp_path, monkeypatch
    ):
        import json

        from agent_board import sessions

        cfg, store, c = _client(tmp_path)
        pid = c.post(
            "/api/posts", json={"knobs": {"model": "m", "thinking": "on"}, "topic": "t"}
        ).json()["post_id"]
        store.set_session_id(pid, "S1")
        sdir = cfg.workspace_for(pid) / ".agent-cli" / "sessions" / "S1"
        sdir.mkdir(parents=True)
        (sdir / "web.json").write_text(
            json.dumps({"session_id": "S1", "port": 1, "token": "t", "pid": 4242})
        )
        monkeypatch.setattr(sessions.instances, "pid_alive", lambda pid: True)
        (sdir / "status.json").write_text(
            json.dumps({"busy": False, "awaiting_input": False, "viewers": 0})
        )
        assert c.get("/api/posts").json()[0]["knobs"] == {
            "model": "m",
            "thinking": "on",
        }
        assert store.get(pid).knobs == {"model": "m", "thinking": "on"}

    def test_clone_takes_the_knobs_it_is_given(self, tmp_path):
        _, store, c = _client(tmp_path)
        src = c.post(
            "/api/posts",
            json={"knobs": {"model": "m", "thinking": "on"}, "topic": "src"},
        ).json()["post_id"]
        r = c.post(
            "/api/posts",
            json={
                "topic": "c",
                "knobs": {"model": "Qwen-X", "thinking": "on", "auditor": True},
                "clone_from": src,
            },
        )
        assert r.status_code == 200
        assert store.get(r.json()["post_id"]).knobs == {
            "model": "Qwen-X",
            "thinking": "on",
            "auditor": True,
        }


class TestUiWired:
    def test_static_and_js_wired(self, tmp_path):
        _, _, c = _client(tmp_path)
        html = c.get("/").text
        js = c.get("/static/app.js").text
        # post list container + new-post form + the actions
        assert 'id="posts"' in html
        assert 'id="new-topic"' in html
        assert "api/posts" in js  # list/create
        assert "/open" in js and "force_active" in js
        assert "confirm(" in js  # delete is destructive
        # 3-state status indicator (working/running/idle)
        assert "working" in js and "응답 중" in js
        css = c.get("/static/style.css").text
        assert "dot.busy" in css
        assert "@media" in css  # responsive (mobile) layout
        # v1.43.1: 게시글 컨테이너에 폭 상한이 없다 — 상한(880px)이 있으면 .post-side 가
        # 자기 폭을 다 가져가 넓은 창에서도 제목·시각 열이 눌린다.
        posts_rule = re.search(r"#posts \{[^}]*\}", css).group(0)
        assert "max-width" not in posts_rule
        assert 'name="viewport"' in html
        # per-post model selection at creation + knob form from the spec (v1.36.0)
        assert (
            'id="new-model"' in html
            and 'id="new-knobs"' in html
            and 'id="new-adv"' in html
        )
        assert "/api/models" in js and "/api/knobs/spec" in js
        assert "knobs:" in js and "model_id" not in js  # 모델도 knobs 안에
        # 보드는 떠 있는 방에 쓰지 않는다 — 모델 드롭다운·변경 호출 없음
        assert "model-sel" not in js and "/model" not in js.replace("/api/models", "")
        assert "knob-panel" in js and "model-chip" in js
        assert "knob-form" in css and ".knob-panel" in css and ".model-sel" not in css
        # created / last-query dates on the card
        assert "post-meta" in js and "created_at" in js and "last_query_at" in js
        # "needs your answer" indicator for pending ask/confirm
        assert "awaiting_input" in js and "Needs your reply" in js
        # 📋 열린 항목 칩 (v1.44.0)
        assert "badge oi" in js and "open_items" in js
        # 🔁 제자리 배지 (v1.45.0)
        assert "badge stuck" in js and "p.stuck" in js
        # 🧵 작업 칩 (v1.46.0)
        assert "badge jobs" in js and "p.jobs" in js
        # open in new tab by default + "현재 페이지에서 열기" toggle
        assert 'id="same-tab"' in html and "Open in this page" in html
        assert "window.open" in js
        assert "build a library" in html  # topic placeholder
        assert "글 하나 = agent-cli 세션" not in html  # hint removed


class TestPostView:
    def test_post_view_exposes_viewers(self, tmp_path):
        _, _, c = _client(tmp_path)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        p = c.get("/api/posts").json()[0]
        assert p["post_id"] == pid
        assert p["viewers"] == 0 and p["status"] == "idle"


class TestEventsStream:
    def test_events_route_registered_as_stream(self, tmp_path):
        # The SSE stream is infinite, so we don't consume it via TestClient
        # (that blocks) — the push/scan behaviour is covered in test_live_events.
        # Here we only assert the route exists and is wired to the app.
        from agent_board.app import create_app

        cfg = Config(
            data_dir=tmp_path / "data",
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
        paths = {r.path for r in app.routes}
        assert "/api/events" in paths

    def test_html_wires_sse_not_polling(self, tmp_path):
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        assert 'new EventSource("/api/events")' in js
        assert js.count("setInterval(load") == 1  # 스트림을 놓은 숨은 탭만 (v1.64.0)

    def test_lifespan_closes_router(self, tmp_path):
        # board shutdown must release the router's httpx client (aclose) — else
        # a persistent client leaks on every board restart.
        closed = []

        class SpyRouter:
            def mount(self, app):
                pass

            def ensure_route(self, post_id, port):
                pass

            def remove_route(self, post_id):
                pass

            async def aclose(self):
                closed.append(True)

        cfg = Config(
            data_dir=tmp_path / "d",
            workspaces_root=tmp_path / "w",
            models_json=_registry(tmp_path),
            agent_cli_config_json=tmp_path / "config.json",
        )
        app = create_app(
            cfg,
            store=Store(cfg.db_path),
            router=SpyRouter(),
            orchestrator=FakeOrch(),
            keepalive=FakeKeepalive(),
        )
        with TestClient(
            app, base_url=BOARD_URL
        ):  # enter + exit lifespan (startup/shutdown)
            pass
        assert closed == [True]


class TestGatewayBanner:
    def test_board_proxy_default(self, tmp_path):
        cfg = Config(
            data_dir=tmp_path / "d",
            workspaces_root=tmp_path / "w",
            models_json=_registry(tmp_path),
            agent_cli_config_json=tmp_path / "config.json",
        )
        assert "board-proxy" in gateway_banner(cfg)
        assert "caddy" not in gateway_banner(cfg).lower()

    def test_caddy_shows_admin(self, tmp_path):
        cfg = Config(
            data_dir=tmp_path / "d",
            workspaces_root=tmp_path / "w",
            gateway="caddy",
            caddy_admin="http://127.0.0.1:2019",
        )
        b = gateway_banner(cfg)
        assert b.startswith("caddy") and "127.0.0.1:2019" in b


class TestClonePost:
    """대화방 clone (v1.20.0) — 트리 엔드포인트 + POST /api/posts 확장."""

    def _seed_source(self, cfg, store, *, with_session=True):
        import json as _json

        post = store.create_post(topic="source")
        ws = cfg.workspace_for(post.post_id)
        ws.mkdir(parents=True)
        (ws / "main.py").write_text("print('hi')")
        if with_session:
            sdir = ws / ".agent-cli" / "sessions" / "1111111111"
            sdir.mkdir(parents=True)
            (sdir / "session.jsonl").write_text(
                _json.dumps(
                    {
                        "_meta": {
                            "session_id": "1111111111",
                            "workspace": str(ws),
                            "updated_at": "x",
                            "response_format": "json_fc",
                        }
                    }
                )
                + "\n"
            )
            (sdir / "history.jsonl").write_text('{"role":"user"}\n')
            (sdir / "web.json").write_text('{"pid":999}')
        return post

    def test_tree_lists_source_workspace(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        src = self._seed_source(cfg, store)
        tree = c.get(f"/api/posts/{src.post_id}/tree").json()
        names = [e["name"] for e in tree]
        assert "main.py" in names and ".agent-cli" in names
        # 하위 레벨
        sub = c.get(
            f"/api/posts/{src.post_id}/tree", params={"path": ".agent-cli/sessions"}
        ).json()
        assert [e["name"] for e in sub] == ["1111111111"]

    def test_tree_unknown_post_404(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert c.get("/api/posts/nope/tree").status_code == 404

    def test_clone_files_only_fresh_session(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        src = self._seed_source(cfg, store)
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "cloned",
                "clone_from": src.post_id,
                "clone_paths": ["main.py"],
            },
        )
        assert r.status_code == 200
        new_id = r.json()["post_id"]
        assert _wait_clone(c, new_id)["state"] == "done"
        new_ws = cfg.workspace_for(new_id)
        assert (new_ws / "main.py").read_text() == "print('hi')"
        # 세션 안 가져옴 → session_id 없음(fresh)
        assert store.get(new_id).session_id is None

    def test_clone_with_session_resumes(self, tmp_path, monkeypatch):
        import json as _json

        from agent_board import app as app_mod

        cfg, store, c = _client(tmp_path)
        src = self._seed_source(cfg, store)
        monkeypatch.setattr(app_mod, "_new_session_id", lambda: "2222222222")
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "cloned",
                "clone_from": src.post_id,
                "clone_paths": [".agent-cli"],
            },
        )
        assert r.status_code == 200
        new_id = r.json()["post_id"]
        assert _wait_clone(c, new_id)["state"] == "done"
        # 세션 remap → set_session_id 로 --resume 배선
        assert store.get(new_id).session_id == "2222222222"
        newdir = cfg.workspace_for(new_id) / ".agent-cli" / "sessions" / "2222222222"
        assert newdir.is_dir()
        assert not (newdir / "web.json").exists()  # 사이드카 제외
        header = _json.loads((newdir / "session.jsonl").read_text().splitlines()[0])
        assert header["_meta"]["session_id"] == "2222222222"
        assert header["_meta"]["workspace"] == str(cfg.workspace_for(new_id).resolve())

    def test_clone_that_cannot_record_its_session_fails_and_rolls_back(
        self, tmp_path, monkeypatch
    ):
        """복사한 세션의 번호를 적지 못하면(DB 오류) 다른 복제 실패와 같다 — 롤백하고 사유를 남긴다."""
        cfg, store, c = _client(tmp_path)
        src = self._seed_source(cfg, store)
        monkeypatch.setattr(
            store,
            "set_session_id",
            lambda *a, **k: (_ for _ in ()).throw(RuntimeError("database is locked")),
        )
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "cloned",
                "clone_from": src.post_id,
                "clone_paths": [".agent-cli"],
            },
        )
        assert r.status_code == 200
        new_id = r.json()["post_id"]
        snap = _wait_clone(c, new_id)
        assert (snap["state"], snap["error"]) == ("failed", "database is locked")
        assert store.get(new_id) is None
        assert not cfg.workspace_for(new_id).exists()

    def test_clone_paths_without_source_400(self, tmp_path):
        _, _, c = _client(tmp_path)
        r = c.post(
            "/api/posts",
            json={"knobs": {"model": "m"}, "topic": "x", "clone_paths": ["a"]},
        )
        assert r.status_code == 400

    def test_clone_unknown_source_404(self, tmp_path):
        _, _, c = _client(tmp_path)
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "x",
                "clone_from": "nope",
                "clone_paths": ["a"],
            },
        )
        assert r.status_code == 404

    def test_clone_traversal_rejected_and_rolled_back(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        src = self._seed_source(cfg, store)
        (tmp_path / "secret").write_text("s")
        before = len(store.list_posts())
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "x",
                "clone_from": src.post_id,
                "clone_paths": ["../../secret"],
            },
        )
        # v1.42.0: 복제는 백그라운드 작업 — POST 는 받아 두고, 작업이 traversal 을
        # 실패로 남기며 방·워크스페이스를 롤백한다(종전엔 POST 가 400).
        assert r.status_code == 200
        new_id = r.json()["post_id"]
        snap = _wait_clone(c, new_id)
        assert snap["state"] == "failed" and "unsafe path" in snap["error"]
        # 방 롤백 (orphan 없음)
        assert len(store.list_posts()) == before
        assert not cfg.workspace_for(new_id).exists()

    def test_plain_create_still_works(self, tmp_path):
        _, store, c = _client(tmp_path)
        r = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "plain"})
        assert r.status_code == 200 and store.get(r.json()["post_id"]) is not None

    def test_frontend_clone_modal_wired(self, tmp_path):
        """v1.21.0: 각 글 카드 복제 버튼 → 모달. 팝업 한 창에 전부."""
        _, _, c = _client(tmp_path)
        html = c.get("/").text
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert 'id="clone-dlg"' in html and 'id="clone-tree"' in html
        assert 'id="clone-topic"' in html and 'id="clone-model"' in html
        assert "openCloneDialog" in js and "showModal" in js
        assert "clone_from" in js and "clone_paths" in js
        assert "cloneSelection" in js  # 조상-dedupe 선택 수집
        assert "closeCloneDialog" in js  # 취소/닫기 = 중단
        assert "구버전" in js  # 404=구버전 서버 안내
        assert "dialog#clone-dlg" in css and "::backdrop" in css
        # 카드에 복제 버튼 배선
        assert '"clone btn-ghost"' in js and ".clone" in js

    def test_admin_no_removed_structured_strict_fields(self, tmp_path):
        """v1.14.0 에서 제거된 structured/strict capability 필드가 admin
        에 재유입되지 않게 (v6/v7 dead 필드). v1.21.1 감사 #5."""
        _, _, c = _client(tmp_path)
        html = c.get("/static/admin.html").text
        js = c.get("/static/admin.js").text
        assert "ef-structured" not in js and "ef-strict" not in js
        assert "supports_structured_output" not in js
        assert "structured" not in html  # <th>structured</th> 컬럼도 제거됨


class TestAgentsInPostView:
    """v1.17.0: 상주 에이전트 요약(status.json `agents`, agent-cli
    ≥7.10.0)을 행에 노출 — 🤖 W/N 칩 + main 유휴·에이전트 작업 중이면
    "에이전트 작업 중" 상태(동일 원형 dot, 색만 구분)."""

    def test_post_view_passes_agents_through(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {
                "status": "running",
                "awaiting_input": False,
                "viewers": 0,
                "agents": {
                    "alive": 2,
                    "working": 1,
                    "list": [
                        {
                            "key": "agt-1",
                            "profile": "coder",
                            "name": "ui",
                            "state": "working",
                        },
                        {
                            "key": "agt-2",
                            "profile": "reviewer",
                            "name": "",
                            "state": "idle",
                        },
                    ],
                },
            },
        )
        posts = c.get("/api/posts").json()
        assert posts[0]["agents"]["alive"] == 2
        assert posts[0]["agents"]["working"] == 1

    def test_post_view_agents_absent_when_not_provided(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {"status": "idle", "awaiting_input": False, "viewers": 0},
        )
        posts = c.get("/api/posts").json()
        assert posts[0].get("agents") is None

    def test_frontend_agents_chip_wired(self, tmp_path):
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert "agents-chip" in js
        assert "agents-busy" in js  # main 유휴 + 에이전트 작업 중 상태
        assert "에이전트 작업" in js
        assert ".dot.agents-busy" in css
        assert "--agent-work" in css


class TestDeathEdgeRouteWiring:
    """★배선 합동 검증 (v1.18.1 감사): app 이 LiveEvents 에 on_death=
    router.remove_route 를 실제로 넘기는지 — 양쪽 반쪽 유닛(TestOnDeath
    는 mock 콜백, delete 테스트는 별개 경로)만으로는 이 한 줄 배선이
    빠져도 전부 green 이라 caddy 502-고착이 재발할 수 있다."""

    def test_death_edge_calls_router_remove_route(self, tmp_path, monkeypatch):
        import json as _json

        from agent_board import instances
        from agent_board.router import Router

        class SpyRouter(Router):
            def __init__(self):
                self.removed = []

            def ensure_route(self, post_id, port):
                pass

            def remove_route(self, post_id):
                self.removed.append(post_id)

            def set_reopen(self, reopen):
                pass

            def mount(self, app):
                pass

            async def aclose(self):
                pass

        cfg = Config(
            data_dir=tmp_path / "data",
            workspaces_root=tmp_path / "ws",
            models_json=_registry(tmp_path),
            agent_cli_config_json=tmp_path / "config.json",
        )
        store = Store(cfg.db_path)
        spy = SpyRouter()
        app = create_app(
            cfg,
            store=store,
            router=spy,
            orchestrator=FakeOrch(),
            keepalive=FakeKeepalive(),
        )
        live = app.state.live_events

        post = store.create_post(topic="t")
        store.set_session_id(post.post_id, "S1")
        sdir = cfg.workspace_for(post.post_id) / ".agent-cli" / "sessions" / "S1"
        sdir.mkdir(parents=True)
        (sdir / "web.json").write_text(
            _json.dumps({"session_id": "S1", "pid": 4242, "port": 9000})
        )

        alive = {"v": True}
        monkeypatch.setattr(instances, "pid_alive", lambda pid: alive["v"])
        live._prime()
        alive["v"] = False  # 인스턴스 사망
        live._scan()
        assert spy.removed == [post.post_id]


class TestVersionApi:
    """헤더 버전 표시 — board 자신 + board 가 spawn 하는 agent-cli 바이너리."""

    def test_reports_board_version_and_cli_key(self, tmp_path):
        import agent_board

        _, _, c = _client(tmp_path)
        r = c.get("/api/version")
        assert r.status_code == 200
        d = r.json()
        assert d["board"] == agent_board.__version__
        # cli 는 바이너리 유무에 따라 str/None — 환경 비의존 계약만 검증
        assert "cli" in d and (d["cli"] is None or isinstance(d["cli"], str))

    def test_frontend_wires_version(self, tmp_path):
        _, _, c = _client(tmp_path)
        assert 'id="version"' in c.get("/").text
        assert "/api/version" in c.get("/static/app.js").text


class TestOpenAndTabs:
    """방 열기와 같은 주소의 탭들 — 다른 탭이 열리면 숨어 있던 보드 탭은 스트림을 놓고(v1.62.0), 이 글의 방 탭이
    이미 있으면 그 탭을 다시 쓴다. 동작은 실브라우저 시험(tests/browser/test_tab_release.py · test_dashboard.py)이 본다."""

    def test_a_hidden_tab_lets_go_and_nothing_counts_tabs(self, tmp_path):
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        assert "agentcli_tab_presence" in js  # agent-cli 의 방 페이지와 같은 채널
        assert 'tabs.postMessage({ type: "open" })' in js
        assert '"agentcli-" + post_id' in js
        # 세기·한도·게이트웨이 분기는 없다
        for word in ("MAX_HELD_TABS", "Connection limit", "held", "gateway"):
            assert word not in js, word
        assert c.get("/api/gateway").status_code == 404

    def test_the_wait_for_room_tabs_is_short(self, tmp_path):
        """방 탭의 답을 기다리는 시간은 window.open 앞의 지연이라 작게 둔다 — 유휴 탭은 ~5ms 에 답한다."""
        import re

        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        m = re.search(r"PONG_WAIT_MS\s*=\s*(\d+)", js)
        assert m and int(m.group(1)) <= 150
        assert "}, PONG_WAIT_MS);" in js  # 상수가 실제로 쓰인다

    def test_open_navigates_new_tab_directly_not_blank(self, tmp_path):
        """새 탭을 빈 창(window.open(""))으로 먼저 열고 나중에 navigate
        하면 그 about:blank→실URL 전환이 재열기를 ~1초 굼뜨게 한다
        (v1.22.3 실측 — 직접 URL·현재 탭 열기는 빠른데 빈-창→navigate 만
        느림). 게이트·POST 를 먼저 끝내고 완성된 URL 로 바로 window.open
        해야 한다(await 뒤에도 transient activation 으로 팝업 허용). 빈-창
        패턴 재발 방지."""
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        # 빈 창 먼저 열기 금지 — 이 패턴이 재열기 굼뜸의 주범
        assert 'window.open("", ' not in js
        # 완성된 URL 로 직접 열어야 한다. 타깃은 v1.29.0 부터 presence 판정:
        # 살아있는 룸 탭이 있으면 named 재사용, 없으면 _blank(새 탭) —
        # window.name 이 딴 주소로 옮긴 탭에도 남아 사용자 탭을 빼앗던 문제
        # 수리(계약은 tests/browser/test_dashboard.py::TestTabTargeting).
        assert 'window.open(url, reusing ? winName : "_blank")' in js
        assert 'const winName = "agentcli-" + post_id;' in js
        assert "win.name = winName" in js  # 새 탭도 다음 재사용 대상이 되게


class TestSingletonLock:
    def test_first_acquires_second_refused(self, tmp_path):
        data = tmp_path / "data"
        fd = acquire_singleton_lock(data)
        try:
            assert isinstance(fd, int)
            # a second board on the same data_dir is refused (None)
            assert acquire_singleton_lock(data) is None
        finally:
            os.close(fd)

    def test_pidfile_records_holder(self, tmp_path):
        data = tmp_path / "data"
        fd = acquire_singleton_lock(data)
        try:
            assert (data / "board.lock").read_text().strip() == str(os.getpid())
        finally:
            os.close(fd)

    def test_release_allows_reacquire(self, tmp_path):
        # closing the fd drops the flock → a fresh board can take it (e.g. the
        # previous process exited; the kernel released the lock on its behalf)
        data = tmp_path / "data"
        fd = acquire_singleton_lock(data)
        os.close(fd)
        fd2 = acquire_singleton_lock(data)
        try:
            assert isinstance(fd2, int)
        finally:
            os.close(fd2)

    def test_separate_data_dirs_dont_conflict(self, tmp_path):
        # the guard is per-data_dir — two boards on DIFFERENT dirs both start
        fd_a = acquire_singleton_lock(tmp_path / "a")
        fd_b = acquire_singleton_lock(tmp_path / "b")
        try:
            assert isinstance(fd_a, int) and isinstance(fd_b, int)
        finally:
            os.close(fd_a)
            os.close(fd_b)


class TestAuditingStatus:
    """v1.35.0: 🔎 세션 감사 런 진행 중 — status.json/health 의 additive `auditing`
    이 post 로 나오고(구버전은 None), 카드가 "결과 확인 중" 을 그린다."""

    def test_live_state_passes_auditing_through(self, tmp_path, monkeypatch):
        from agent_board import instances, sessions

        monkeypatch.setattr(
            instances, "read_web_json", lambda ws, sid: {"pid": 1, "port": 9}
        )
        monkeypatch.setattr(instances, "pid_alive", lambda pid: True)
        monkeypatch.setattr(
            instances,
            "read_status_json",
            lambda ws, sid: {
                "busy": False,
                "awaiting_input": False,
                "viewers": 0,
                "auditing": True,
            },
        )
        assert sessions.live_state(tmp_path, "s")["auditing"] is True
        monkeypatch.setattr(
            instances,
            "read_status_json",
            lambda ws, sid: {"busy": False, "awaiting_input": False, "viewers": 0},
        )
        assert "auditing" not in sessions.live_state(tmp_path, "s")  # 구버전 인스턴스

    def test_card_wiring(self):
        from pathlib import Path

        import agent_board

        static = Path(agent_board.__file__).parent / "static"
        js = (static / "app.js").read_text(encoding="utf-8")
        css = (static / "style.css").read_text(encoding="utf-8")
        assert 'label: "Checking result"' in js and "p.auditing" in js
        # 우선순위: 응답 필요 > 응답 중 > 결과 확인 중 > 에이전트 작업 중
        assert (
            js.index('"❗ Needs your reply"')
            < js.index("? AUDITING")
            < js.index("? AGENTS_BUSY")
        )
        assert ".dot.auditing" in css and "--audit:" in css


class TestGrammarBadge:
    """v1.31.0: 📐 문법 제약 세션 — status.json/health 의 additive `grammar` 가
    post 로 나오고(구버전은 None), 카드가 켜진 것만 배지로 그린다."""

    def test_live_state_passes_grammar_through(self, tmp_path, monkeypatch):
        from agent_board import instances, sessions

        monkeypatch.setattr(
            instances, "read_web_json", lambda ws, sid: {"pid": 1, "port": 9}
        )
        monkeypatch.setattr(instances, "pid_alive", lambda pid: True)
        monkeypatch.setattr(
            instances,
            "read_status_json",
            lambda ws, sid: {
                "busy": False,
                "awaiting_input": False,
                "viewers": 0,
                "grammar": True,
            },
        )
        assert sessions.live_state(tmp_path, "s")["grammar"] is True
        monkeypatch.setattr(
            instances,
            "read_status_json",
            lambda ws, sid: {"busy": False, "awaiting_input": False, "viewers": 0},
        )
        assert "grammar" not in sessions.live_state(tmp_path, "s")  # 구버전 인스턴스

    def test_post_and_card_wiring(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {
                "status": "running",
                "awaiting_input": False,
                "viewers": 0,
                "grammar": True,
            },
        )
        (p,) = c.get("/api/posts").json()
        assert p["grammar"] is True
        js = c.get("/static/app.js").text
        assert "grammar-chip" in js and "p.grammar" in js


class TestOpenItemsChip:
    """v1.44.0: 📋 열린 항목 칩 — status.json 의 additive `open_items` 가 post 로
    그대로 나오고(구버전·다운은 None), 카드가 `📋 N` 칩을 그린다."""

    def test_post_carries_open_items(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        oi = {
            "count": 3,
            "ids": ["u-2", "n-1", "r-1"],
            "oldest_turns": 7,
            "budget_left": 0,
        }
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {
                "status": "running",
                "awaiting_input": False,
                "viewers": 0,
                "open_items": oi,
            },
        )
        (p,) = c.get("/api/posts").json()
        assert p["open_items"] == oi

    def test_post_without_open_items_is_null(self, tmp_path):
        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")  # 방 없음 → _IDLE
        (p,) = c.get("/api/posts").json()
        assert p["open_items"] is None

    def test_card_wiring(self, tmp_path):
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert "badge oi" in js and "p.open_items" in js
        assert "oi-warn" in js and "budget_left === 0" in js
        assert 'join(" · ")' in js
        # 상태 배지 다음·모델 칩 앞
        card_src = js[js.index("function card(p)") :]
        assert card_src.index("${st.label}") < card_src.index("openItemsChip(p)")
        assert card_src.index("openItemsChip(p)") < card_src.index('class="model-chip"')
        assert ".badge.oi {" in css and ".badge.oi-warn" in css and "var(--warn)" in css


class TestStuckBadge:
    """v1.45.0: 🔁 제자리 배지 — status.json 의 additive `stuck` 이 post 로
    그대로 나오고(구버전·다운은 None), 카드가 `🔁 N turns` 배지를 그린다."""

    def test_post_carries_stuck(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        st = {"turns": 4, "since_turn": 31, "asking": True}
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {
                "status": "running",
                "awaiting_input": True,
                "viewers": 0,
                "stuck": st,
            },
        )
        (p,) = c.get("/api/posts").json()
        assert p["stuck"] == st

    def test_post_without_stuck_is_null(self, tmp_path):
        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")  # 방 없음 → _IDLE
        (p,) = c.get("/api/posts").json()
        assert p["stuck"] is None

    def test_card_wiring(self, tmp_path):
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert "badge stuck" in js and "p.stuck" in js and "stuck-ask" in js
        assert "No new results for ${s.turns} turns" in js
        assert "waiting for your answer in the room" in js
        assert "🔁 ${s.turns} turns" in js
        # 상태 라벨 다음·📋 칩 앞
        card_src = js[js.index("function card(p)") :]
        assert card_src.index("${st.label}") < card_src.index("stuckBadge(p)")
        assert card_src.index("stuckBadge(p)") < card_src.index("openItemsChip(p)")
        assert ".badge.stuck {" in css and ".badge.stuck-ask" in css
        stuck_css = css[css.index(".badge.stuck {") :]
        assert "var(--fail)" in stuck_css[: stuck_css.index("}")]
        assert "var(--warn)" in css[css.index(".badge.stuck-ask") :][:80]


class TestJobsChip:
    """v1.46.0: 🧵 작업 칩 — status.json 의 additive `jobs` 가 post 로 그대로
    나오고(구버전·다운은 None), 카드가 `🧵 N` 칩을 그린다. 멈춤 버튼은 없다(거울)."""

    def test_post_carries_jobs(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        jb = {
            "count": 1,
            "list": [
                {
                    "id": 1,
                    "pid": 9,
                    "owner": "main",
                    "command": "sleep 600",
                    "started_at": 1794285259.5,
                }
            ],
        }
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {
                "status": "running",
                "awaiting_input": False,
                "viewers": 0,
                "jobs": jb,
            },
        )
        (p,) = c.get("/api/posts").json()
        assert p["jobs"] == jb

    def test_post_without_jobs_is_null(self, tmp_path):
        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        (p,) = c.get("/api/posts").json()
        assert p["jobs"] is None

    def test_card_wiring(self, tmp_path):
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert "badge jobs" in js and "p.jobs" in js and "🧵 ${jb.count}" in js
        assert "stop them from the 🧵 chips in the room" in js
        assert "started ${at}" in js  # 경과가 아니라 시작 시각 — 툴팁이 낡지 않는다
        card_src = js[js.index("function card(p)") :]
        assert card_src.index("openItemsChip(p)") < card_src.index("jobsChip(p)")
        assert card_src.index("jobsChip(p)") < card_src.index('class="viewers"')
        assert ".badge.jobs {" in css
        # 보드는 거울 — 멈추는 API 가 없다
        assert "jobs/stop" not in js


class TestMainWaiting:
    """v1.49.0: main 의 제자리 대기(agent-cli ≥10.165.0 `waiting`)가 post 로 나온다(구버전은 None)."""

    def test_post_carries_waiting(self, tmp_path, monkeypatch):
        from agent_board import sessions

        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        monkeypatch.setattr(
            sessions,
            "live_state",
            lambda ws, sid: {
                "status": "working",
                "awaiting_input": False,
                "viewers": 0,
                "waiting": True,
            },
        )
        (p,) = c.get("/api/posts").json()
        assert p["waiting"] is True

    def test_post_without_waiting_is_null(self, tmp_path):
        _cfg, store, c = _client(tmp_path)
        store.create_post(topic="t")
        (p,) = c.get("/api/posts").json()
        assert p["waiting"] is None

    def test_card_wiring(self, tmp_path):
        """우선순위 표 하나: 응답 필요 > 응답 중 > 결과 확인 중 > 에이전트 작업 중 > 제자리 대기 > 상태."""
        _, _, c = _client(tmp_path)
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert 'label: "Waiting"' in js and "p.waiting" in js
        assert (
            js.index('"❗ Needs your reply"')
            < js.index("? STATUS.working")
            < js.index("? AUDITING")
            < js.index("? AGENTS_BUSY")
            < js.index("? WAITING")
        )
        assert ".dot.waiting { background: var(--accent); }" in css


class TestCloneJob:
    """v1.42.0: 복제는 백그라운드 작업 — POST 는 바로 `cloning` 을 싣고 돌아오고,
    진행은 ``GET /api/posts/{id}/clone`` 이 읽는다."""

    @staticmethod
    def _slow_clone(monkeypatch):
        """``clone_paths`` 를 사건(Event)이 풀릴 때까지 붙잡는다 — running 을 잡는다."""
        import threading

        from agent_board import clone as clone_mod

        gate = threading.Event()
        real = clone_mod.clone_paths

        def slow(*a, **k):
            gate.wait(5)
            return real(*a, **k)

        monkeypatch.setattr(clone_mod, "clone_paths", slow)
        return gate

    def _clone(self, c, src_id):
        return c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "cloned",
                "clone_from": src_id,
                "clone_paths": ["main.py"],
            },
        )

    def test_post_returns_at_once_with_cloning(self, tmp_path, monkeypatch):
        cfg, store, c = _client(tmp_path)
        src = TestClonePost()._seed_source(cfg, store)
        gate = self._slow_clone(monkeypatch)
        r = self._clone(c, src.post_id)
        assert r.status_code == 200
        body = r.json()
        assert body["cloning"]["state"] == "running"
        new_id = body["post_id"]
        snap = c.get(f"/api/posts/{new_id}/clone").json()
        assert snap["state"] == "running" and snap["error"] is None
        # 목록 행에도 같은 표시 — 페이지를 새로 열어도 카드가 Cloning… 을 그린다
        row = next(p for p in c.get("/api/posts").json() if p["post_id"] == new_id)
        assert row["cloning"]["state"] == "running"
        gate.set()
        done = _wait_clone(c, new_id)
        assert done["state"] == "done"
        assert done["files_done"] == done["files_total"] == 1
        assert done["bytes_done"] == done["bytes_total"] == len("print('hi')")
        assert (cfg.workspace_for(new_id) / "main.py").read_text() == "print('hi')"
        row = next(p for p in c.get("/api/posts").json() if p["post_id"] == new_id)
        assert row["cloning"] is None

    def test_open_and_restart_are_409_while_cloning(self, tmp_path, monkeypatch):
        cfg, store, c = _client(tmp_path)
        src = TestClonePost()._seed_source(cfg, store)
        gate = self._slow_clone(monkeypatch)
        new_id = self._clone(c, src.post_id).json()["post_id"]
        for action in ("open", "restart"):
            r = c.post(f"/api/posts/{new_id}/{action}")
            assert r.status_code == 409 and r.json()["detail"] == {"reason": "cloning"}
        gate.set()
        _wait_clone(c, new_id)
        assert c.post(f"/api/posts/{new_id}/open").status_code == 200

    def test_finished_job_is_kept_ten_minutes_then_dropped(self, tmp_path):
        from agent_board.clone_jobs import KEEP_S

        cfg, store, c = _client(tmp_path)
        src = TestClonePost()._seed_source(cfg, store)
        jobs = c.app.state.clone_jobs
        now = [1000.0]
        jobs.clock = lambda: now[0]
        new_id = self._clone(c, src.post_id).json()["post_id"]
        assert _wait_clone(c, new_id)["state"] == "done"
        now[0] += KEEP_S - 1
        assert c.get(f"/api/posts/{new_id}/clone").status_code == 200
        now[0] += 2
        assert c.get(f"/api/posts/{new_id}/clone").status_code == 404
        assert KEEP_S == 600

    def test_no_job_is_404_and_plain_create_has_no_cloning(self, tmp_path):
        _, _, c = _client(tmp_path)
        r = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "plain"})
        assert r.status_code == 200 and r.json()["cloning"] is None
        assert c.get(f"/api/posts/{r.json()['post_id']}/clone").status_code == 404

    def test_delete_while_cloning_leaves_no_orphan(self, tmp_path, monkeypatch):
        """복제 중 DELETE — 작업이 실패로 끝나고 지워진 행 삭제는 무해, 워크스페이스는
        다시 생기지 않는다."""
        cfg, store, c = _client(tmp_path)
        src = TestClonePost()._seed_source(cfg, store)
        gate = self._slow_clone(monkeypatch)
        new_id = self._clone(c, src.post_id).json()["post_id"]
        assert c.delete(f"/api/posts/{new_id}").status_code == 200
        gate.set()
        snap = _wait_clone(c, new_id)
        assert snap["state"] == "failed"
        assert store.get(new_id) is None
        assert not cfg.workspace_for(new_id).exists()


class TestCloneSymlinks:
    """v1.43.0 (B-11): 엔드포인트 경로로도 링크는 링크로 — 트리는 🔗 항목을 준다."""

    def test_clone_job_keeps_an_outside_link_as_a_link(self, tmp_path):
        import os

        cfg, store, c = _client(tmp_path)
        src = TestClonePost()._seed_source(cfg, store)
        ws = cfg.workspace_for(src.post_id)
        out = tmp_path / "outside"
        out.mkdir()
        (out / "big.txt").write_text("not mine")
        (ws / "proj").mkdir()
        (ws / "proj" / "a.py").write_text("a")
        os.symlink(out, ws / "proj" / "ext")
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "links",
                "clone_from": src.post_id,
                "clone_paths": ["proj"],
            },
        )
        new_id = r.json()["post_id"]
        snap = _wait_clone(c, new_id)
        assert snap["state"] == "done"
        assert snap["files_done"] == snap["files_total"] == 1  # 링크는 세지 않는다
        link = cfg.workspace_for(new_id) / "proj" / "ext"
        assert link.is_symlink() and osdep.read_link(link) == str(out)

    def test_tree_endpoint_returns_link_entries(self, tmp_path):
        import os

        cfg, store, c = _client(tmp_path)
        src = TestClonePost()._seed_source(cfg, store)
        ws = cfg.workspace_for(src.post_id)
        os.symlink("/etc", ws / "etc_link")
        tree = c.get(f"/api/posts/{src.post_id}/tree").json()
        link = next(e for e in tree if e["name"] == "etc_link")
        assert link == {
            "name": "etc_link",
            "rel": "etc_link",
            "type": "link",
            "size": 0,
            "target": "/etc",
        }
        # 밖을 가리키는 링크를 펼치는 일은 종전처럼 400
        assert (
            c.get(
                f"/api/posts/{src.post_id}/tree", params={"path": "etc_link"}
            ).status_code
            == 400
        )


class TestCloneUsesSourceSessionId:
    def test_clone_remaps_the_source_posts_session_not_the_first_dir(self, tmp_path):
        """v1.33.1: 원본 워크스페이스에 세션 dir 이 둘(터미널에서 따로 돌린 것 등)
        이어도 복제는 보드가 저장한 원본 글의 session_id 를 이어받는다."""
        import json as _json

        cfg, store, c = _client(tmp_path)
        src = c.post(
            "/api/posts", json={"knobs": {"model": "m"}, "topic": "src"}
        ).json()["post_id"]
        store.set_session_id(src, "2000000000")
        ws = cfg.workspace_for(src)
        for sid, marker in (("1000000000", "stray"), ("2000000000", "mine")):
            d = ws / ".agent-cli" / "sessions" / sid
            d.mkdir(parents=True)
            (d / "session.jsonl").write_text(
                _json.dumps({"_meta": {"session_id": sid, "workspace": str(ws)}}) + "\n"
            )
            (d / "history.jsonl").write_text(
                _json.dumps({"role": "user", "content": marker}) + "\n"
            )
        r = c.post(
            "/api/posts",
            json={
                "knobs": {"model": "m"},
                "topic": "clone",
                "clone_from": src,
                "clone_paths": [".agent-cli"],
            },
        )
        assert r.status_code == 200
        new_id = r.json()["post_id"]
        assert _wait_clone(c, new_id)["state"] == "done"
        assert _wait_clone(c, new_id)["state"] == "done"
        new_sid = store.get(new_id).session_id
        assert new_sid is not None
        hist = (
            cfg.workspace_for(new_id)
            / ".agent-cli"
            / "sessions"
            / new_sid
            / "history.jsonl"
        ).read_text()
        assert "mine" in hist and "stray" not in hist


class TestModelGate:
    """v1.33.0 (agent-cli v10.3.0 짝): 방언 바인딩 없는 모델은 agent-cli 가
    부트에서 거부한다 — 보드가 먼저 같은 판정으로 막고 사유를 돌려준다.
    생성·변경은 400, 열기·재실행은 409, 부트 실패는 502(사유 포함)."""

    def test_create_with_unbound_model_is_400(self, tmp_path):
        _, store, c = _client(tmp_path)
        r = c.post("/api/posts", json={"topic": "t", "knobs": {"model": "unbound"}})
        assert r.status_code == 400
        assert r.json()["detail"] == {
            "reason": "dialect_unbound",
            "model": "unbound",
            "endpoint": "home",
            "message": "Model 'unbound' has no dialect binding on server 'home' — set it in ⚙ admin",
        }
        assert store.list_posts() == []

    def test_create_with_unknown_model_is_400(self, tmp_path):
        _, _, c = _client(tmp_path)
        r = c.post("/api/posts", json={"topic": "t", "knobs": {"model": "nope"}})
        assert r.status_code == 400
        assert r.json()["detail"]["reason"] == "dialect_unbound"

    def test_clone_with_unbound_model_is_400_and_leaves_no_post(self, tmp_path):
        _, store, c = _client(tmp_path)
        src = c.post(
            "/api/posts", json={"knobs": {"model": "m"}, "topic": "src"}
        ).json()["post_id"]
        r = c.post(
            "/api/posts",
            json={"topic": "c", "knobs": {"model": "unbound"}, "clone_from": src},
        )
        assert r.status_code == 400
        assert [p.post_id for p in store.list_posts()] == [src]

    def test_open_without_model_is_409(self, tmp_path):
        # v1.33.0 전 "(기본)" 방 — 조용히 바꾸지 않고 고르게 한다
        orch = FakeOrch()
        _, store, c = _client(tmp_path, orch=orch)
        post = store.create_post(topic="old")
        r = c.post(f"/api/posts/{post.post_id}/open")
        assert r.status_code == 409
        assert r.json()["detail"] == {
            "reason": "model_required",
            "message": "This room has no model — pick one",
        }
        assert orch.opened == []

    def test_open_and_restart_with_unbound_model_are_409(self, tmp_path):
        orch = FakeOrch()
        _, store, c = _client(tmp_path, orch=orch)
        post = store.create_post(topic="t", knobs={"model": "unbound"})
        for action in ("open", "restart"):
            r = c.post(f"/api/posts/{post.post_id}/{action}")
            assert r.status_code == 409, action
            assert r.json()["detail"] == {
                "reason": "dialect_unbound",
                "model": "unbound",
                "endpoint": "home",
                "message": "Model 'unbound' has no dialect binding on server 'home' — set it in ⚙ admin",
            }
        assert orch.opened == [] and orch.restarted == []

    def test_binding_removed_after_creation_blocks_open(self, tmp_path):
        # 드롭다운은 걸러도, 고른 뒤 어드민에서 바인딩이 빠진 방은 게이트가 잡는다
        orch = FakeOrch()
        _, _, c = _client(tmp_path, orch=orch)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        assert c.post(f"/api/posts/{pid}/open").status_code == 200
        _registry(tmp_path, {"m": {"context_window": 1}})  # 바인딩 제거
        r = c.post(f"/api/posts/{pid}/open")
        assert r.status_code == 409
        assert r.json()["detail"]["reason"] == "dialect_unbound"
        assert c.get("/api/posts").json()[0]["model_bound"] is False

    def test_open_with_bound_model_passes(self, tmp_path):
        orch = FakeOrch()
        _, _, c = _client(tmp_path, orch=orch)
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        assert c.post(f"/api/posts/{pid}/open").status_code == 200
        assert c.post(f"/api/posts/{pid}/restart").status_code == 200
        assert orch.opened == [pid] and orch.restarted == [pid]

    def test_post_view_model_bound(self, tmp_path):
        _, store, c = _client(tmp_path)
        c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "bound"})
        store.create_post(topic="none")
        store.create_post(topic="unbound", knobs={"model": "unbound"})
        by_topic = {p["topic"]: p["model_bound"] for p in c.get("/api/posts").json()}
        assert by_topic == {"bound": True, "none": False, "unbound": False}

    def test_boot_failure_reason_is_surfaced_as_502(self, tmp_path):
        class DeadOrch(FakeOrch):
            async def open(self, post_id):
                raise RuntimeError(
                    "instance for x did not become ready: No dialect for model 'm'"
                )

            async def restart(self, post_id):
                raise RuntimeError("instance for x did not become ready: boom")

        _, _, c = _client(tmp_path, orch=DeadOrch())
        pid = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}).json()[
            "post_id"
        ]
        r = c.post(f"/api/posts/{pid}/open")
        assert r.status_code == 502
        assert "No dialect for model 'm'" in r.json()["detail"]
        r = c.post(f"/api/posts/{pid}/restart")
        assert r.status_code == 502 and "boom" in r.json()["detail"]

    def test_static_wiring(self, tmp_path):
        _, _, c = _client(tmp_path)
        html = c.get("/").text
        js = c.get("/static/app.js").text
        css = c.get("/static/style.css").text
        assert "기본 모델" not in html  # "(기본)" 선택지 제거
        assert '<option value="">(기본)</option>' not in js
        assert "m.dialect" in js  # 방 쪽 선택지 = 바인딩 있는 모델만
        assert "model_bound" in js and "model-warn" in js  # 카드 경고 + 열기 비활성
        assert (
            "/admin#server=" in js and "&model=" in js
        )  # ⚙ 설정 딥링크 (서버별, v1.48.0)
        assert "detail.message" in js  # 서버 사유의 문장(보드가 만든다) → 토스트
        assert ".model-warn" in css


FLOW_REF = {"name": "agent-cli", "step": "review", "entrant": "A", "case": 3}


class TestFlowField:
    """흐름의 방은 글에 소속(`flow` = 이름·단계·건 번호)을 기록한다."""

    def test_create_stores_and_returns_the_flow(self, tmp_path):
        _, store, c = _client(tmp_path)
        body = {"knobs": {"model": "m"}, "topic": "t", "flow": FLOW_REF}
        r = c.post("/api/posts", json=body)
        assert r.status_code == 200
        assert r.json()["flow"] == FLOW_REF
        assert c.get("/api/posts").json()[0]["flow"] == FLOW_REF
        assert store.get(r.json()["post_id"]).flow == FLOW_REF

    def test_a_plain_post_has_no_flow(self, tmp_path):
        _, _, c = _client(tmp_path)
        r = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"})
        assert "flow" not in r.json()
        assert "flow" not in c.get("/api/posts").json()[0]

    def test_a_flow_without_a_case_number_is_refused(self, tmp_path):
        _, _, c = _client(tmp_path)
        flow = {**FLOW_REF, "case": "three"}
        body = {"knobs": {"model": "m"}, "topic": "t", "flow": flow}
        assert c.post("/api/posts", json=body).status_code == 422


class TestWorkspaceField:
    def test_every_post_says_its_workspace(self, tmp_path):
        """글의 JSON 은 작업 폴더의 절대 경로를 싣는다(v1.51.0) — 흐름 인스턴스가 새 방을 거기서 준비한다."""
        cfg, _, c = _client(tmp_path)
        r = c.post("/api/posts", json={"knobs": {"model": "m"}, "topic": "t"})
        ws = str(cfg.workspace_for(r.json()["post_id"]))
        assert r.json()["workspace"] == ws
        assert c.get("/api/posts").json()[0]["workspace"] == ws


class TestPortField:
    """글의 방이 떠 있으면 그 포트 — 흐름 인스턴스가 방의 loopback 포트로 직접 말한다(게이트웨이와 무관하게)."""

    @staticmethod
    def _live(cfg, store, post_id: str, port: int) -> None:
        """떠 있는 방의 사이드카(web.json·status.json) — 살아 있는 pid 는 이 프로세스."""
        sid = "s-" + post_id
        store.set_session_id(post_id, sid)
        sdir = cfg.workspace_for(post_id) / ".agent-cli" / "sessions" / sid
        sdir.mkdir(parents=True)
        web = {
            "session_id": sid,
            "host": "127.0.0.1",
            "port": port,
            "token": "t",
            "pid": os.getpid(),
        }
        (sdir / "web.json").write_text(json.dumps(web))
        (sdir / "status.json").write_text(
            json.dumps({"busy": False, "awaiting_input": False})
        )

    def test_a_post_says_its_port_while_it_is_up(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        post_id = c.post(
            "/api/posts", json={"knobs": {"model": "m"}, "topic": "t"}
        ).json()["post_id"]
        assert c.get("/api/posts").json()[0]["port"] is None  # 내려가 있다
        self._live(cfg, store, post_id, 50123)
        (row,) = c.get("/api/posts").json()
        assert (row["status"], row["port"]) == ("running", 50123)


BUILD_ROOM = {"name": "t", "step": "build", "entrant": "A", "case": 3}


class TestWorkingFolder:
    """v1.67.0: 흐름이 쓰는 셋 — 대화만 뺀 복제, 그 수와 크기, 흐름의 방을 보통 글로."""

    @staticmethod
    def _source(cfg, store):
        post = store.create_post(topic="source")
        ws = cfg.workspace_for(post.post_id)
        (ws / "src").mkdir(parents=True)
        (ws / "src" / "main.py").write_text("print('hi')")
        (ws / ".env").write_text("A=1")
        talk = ws / ".agent-cli" / "sessions" / "1"
        talk.mkdir(parents=True)
        (talk / "history.jsonl").write_text("{}\n")
        return post.post_id

    @staticmethod
    def _names(ws):
        return sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*"))

    def _clone(self, c, **body):
        body = {"topic": "x", "knobs": {"model": "m"}, **body}
        return c.post("/api/posts", json=body)

    def test_clone_files_copies_everything_but_the_conversation(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        src = self._source(cfg, store)
        assert c.get(f"/api/posts/{src}/files").json() == {"files": 2, "bytes": 14}
        flow = {**BUILD_ROOM, "since": 7}
        r = self._clone(c, clone_from=src, clone_files=True, flow=flow)
        assert r.status_code == 200 and r.json()["flow"] == flow
        new = r.json()["post_id"]
        snap = _wait_clone(c, new)
        assert (snap["state"], snap["files_total"], snap["bytes_total"]) == (
            "done",
            2,
            14,
        )
        assert self._names(cfg.workspace_for(new)) == [".env", "src", "src/main.py"]
        assert store.get(new).session_id is None

    def test_an_empty_folder_is_copied_too_and_a_missing_one_fails(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        src = store.create_post(topic="empty").post_id
        cfg.workspace_for(src).mkdir(parents=True)
        new = self._clone(c, clone_from=src, clone_files=True).json()["post_id"]
        assert _wait_clone(c, new)["state"] == "done"
        cfg.workspace_for(src).rmdir()
        assert c.get(f"/api/posts/{src}/files").status_code == 404
        new = self._clone(c, clone_from=src, clone_files=True).json()["post_id"]
        assert _wait_clone(c, new)["state"] == "failed"
        assert store.get(new) is None

    def test_clone_files_needs_a_source_and_no_paths(self, tmp_path):
        cfg, store, c = _client(tmp_path)
        src = self._source(cfg, store)
        assert self._clone(c, clone_files=True).status_code == 400
        both = {"clone_from": src, "clone_files": True, "clone_paths": ["src"]}
        assert self._clone(c, **both).status_code == 400
        assert c.get("/api/posts/nope/files").status_code == 404

    def test_a_room_without_since_keeps_its_four_keys(self, tmp_path):
        _cfg, _store, c = _client(tmp_path)
        assert self._clone(c, flow=BUILD_ROOM).json()["flow"] == BUILD_ROOM

    def test_release_makes_a_room_of_a_flow_an_ordinary_post(
        self, tmp_path, monkeypatch
    ):
        cfg, store, c = _client(tmp_path)
        knobs = {"model": "m", "auto_approve": True}
        room = store.create_post(topic="t #3 build", knobs=knobs, flow=BUILD_ROOM)
        store.set_session_id(room.post_id, "1")
        ws = cfg.workspace_for(room.post_id)
        (ws / ".agent-cli").mkdir(parents=True)
        (ws / "tmp").mkdir()
        for name in ("STEP.md", "main.py", "tmp/n.md", ".agent-cli/x"):
            (ws / name).write_text("x")
        stopped = []

        def stop_instance(workspace, session_id, *, wait_s=0.0):
            stopped.append((session_id, store.get(room.post_id).flow))

        monkeypatch.setattr("agent_board.instances.stop_instance", stop_instance)
        url = f"/api/posts/{room.post_id}/release"
        r = c.post(url, json={"topic": "Fix it"})
        assert r.status_code == 200 and "flow" not in r.json()
        post = store.get(room.post_id)
        assert (post.topic, post.flow, post.session_id) == ("Fix it", None, "1")
        assert post.knobs == {"model": "m", "auto_approve": False, "tools_off": ""}
        assert stopped == [("1", BUILD_ROOM)]  # 방을 내린 뒤에 소속을 뗀다
        assert self._names(ws) == [
            ".agent-cli",
            ".agent-cli/x",
            "main.py",
            "tmp",
            "tmp/n.md",
        ]
        assert c.post(url, json={"topic": "x"}).status_code == 409
        r = c.post("/api/posts/nope/release", json={"topic": "x"})
        assert r.status_code == 404
