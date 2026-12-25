"""Admin 페이지 — agent-cli config.json / models.json 편집 (도메인 + HTTP).

프로브(requests)·capability 탐지(agent_cli)는 전부 monkeypatch — 네트워크/
LLM 없이 분류·마스킹·보존 계약을 고정한다.
"""

from __future__ import annotations

import json
import typing

import pytest
import requests
from fastapi.testclient import TestClient

from agent_board import admin
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.store import Store

# 시험 클라이언트가 보드에 붙는 주소 — 기본 `testserver` 는 이름이라 요청 출처 규칙(v1.52.0)이 거절한다.
# 사람이 쓰는 주소(localhost)로 부른다; 규칙 자체는 tests/test_request_origin.py 가 본다.
BOARD_URL = "http://localhost"


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _cfg_file(tmp_path, **over):
    """서버 ``home`` 하나가 기본인 config.json (v1.48.0 모양) — ``over`` 는 그 서버의 필드."""
    p = tmp_path / "config.json"
    data = {
        "provider": "openai",
        "base_url": "http://127.0.0.1:8000/v1",
        "api_key": "sk-secret",
        "default_model": "m1",
        "custom_knob": 42,  # 폼 밖 키 — 보존 계약 검증용
    }
    data.update(over)
    _write_json(p, {"endpoint": "home", "endpoints": {"home": data}, "top_knob": 1})
    return p


def _models_file(tmp_path, models=None):
    """서버 ``home`` 칸의 models.json (v1.48.0 모양) — 최상위 키 보존 검증용 ``top_keep``."""
    p = tmp_path / "models.json"
    _write_json(
        p,
        {
            "endpoints": {
                "home": {
                    "models": models
                    if models is not None
                    else {
                        "m1": {"context_window": 1000},
                        "gone": {"context_window": 2000},
                    }
                }
            },
            "top_keep": {"keep": True},
        },
    )
    if not (tmp_path / "config.json").exists():
        _cfg_file(tmp_path)
    return p


def _saved(path):
    """저장된 파일의 ``home`` 서버 — config.json 이면 그 서버 dict, models.json 이면
    ``{"models": 그 서버 칸, 최상위 키…}``."""
    data = json.loads(path.read_text())
    if path.name == "config.json":
        return data["endpoints"]["home"]
    top = {k: v for k, v in data.items() if k != "endpoints"}
    return {"models": data["endpoints"]["home"]["models"], **top}


def _view(path):
    """``home`` 서버의 폼 뷰 (``get_servers`` 의 한 행)."""
    return next(
        row for row in admin.get_servers(path)["servers"] if row["name"] == "home"
    )


def _update(fields, path):
    return admin.update_server("home", fields, path)


def _save_entry(model_id, entry, models_path):
    if not models_path.with_name("config.json").exists():
        _cfg_file(models_path.parent)
    return admin.save_model_entry(
        "home", model_id, entry, models_path, models_path.with_name("config.json")
    )


class _Resp:
    """`requests.get` 대역의 응답 — 프로브가 쓰는 두 메서드만."""

    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self._data


def _fake_served(monkeypatch, ids):
    """requests.get 을 OpenAI /models 응답으로 대체."""

    def fake_get(url, headers=None, timeout=None):
        return _Resp({"data": [{"id": i} for i in ids]})

    monkeypatch.setattr(admin.requests, "get", fake_get)


# ── config.json 도메인 ────────────────────────────────────────────


class TestAdminConfig:
    def test_get_masks_api_key(self, tmp_path):
        p = _cfg_file(tmp_path)
        c = _view(p)
        assert c["api_key"] == "***"
        assert c["base_url"] == "http://127.0.0.1:8000/v1"
        assert c["default"] is True

    def test_get_missing_file_is_no_servers(self, tmp_path):
        v = admin.get_servers(tmp_path / "none.json")
        assert v["servers"] == [] and v["default"] is None and v["legacy"] is False

    def test_put_mask_sentinel_keeps_existing_key(self, tmp_path):
        p = _cfg_file(tmp_path)
        _update({"api_key": "***", "base_url": "http://new:1/v1"}, p)
        saved = _saved(p)
        assert saved["api_key"] == "sk-secret"  # 유지
        assert saved["base_url"] == "http://new:1/v1"

    def test_put_empty_key_keeps_existing_key(self, tmp_path):
        p = _cfg_file(tmp_path)
        _update({"api_key": ""}, p)
        assert _saved(p)["api_key"] == "sk-secret"

    def test_put_new_key_replaces(self, tmp_path):
        p = _cfg_file(tmp_path)
        _update({"api_key": "sk-new"}, p)
        assert _saved(p)["api_key"] == "sk-new"

    def test_put_preserves_unknown_keys(self, tmp_path):
        p = _cfg_file(tmp_path)
        _update({"default_model": "m2"}, p)
        saved = _saved(p)
        assert saved["custom_knob"] == 42
        assert saved["default_model"] == "m2"

    def test_put_on_a_missing_server_is_not_found(self, tmp_path):
        p = tmp_path / "sub" / "config.json"
        with pytest.raises(admin.AdminNotFound):
            _update({"provider": "openai", "base_url": "http://x/v1"}, p)
        assert not p.exists()

    def test_put_rejects_non_string(self, tmp_path):
        p = _cfg_file(tmp_path)
        with pytest.raises(admin.AdminError):
            _update({"base_url": 123}, p)


# ── 서빙 프로브 + 분류 ────────────────────────────────────────────


class TestModelStatus:
    def test_served_missing_new_classification(self, tmp_path, monkeypatch):
        cfg = _cfg_file(tmp_path)
        models = _models_file(tmp_path)  # registry: m1, gone
        _fake_served(monkeypatch, ["m1", "fresh"])  # server: m1, fresh
        view = admin.list_models_with_status("home", models, cfg)
        by_id = {r["id"]: r["status"] for r in view["models"]}
        assert by_id == {"m1": "served", "gone": "missing"}
        assert view["new"] == ["fresh"]
        assert view["probe_error"] == ""

    def test_probe_failure_degrades_to_unknown(self, tmp_path, monkeypatch):
        cfg = _cfg_file(tmp_path)
        models = _models_file(tmp_path)

        def boom(url, headers=None, timeout=None):
            raise requests.ConnectionError("refused")

        monkeypatch.setattr(admin.requests, "get", boom)
        view = admin.list_models_with_status("home", models, cfg)
        assert view["probe_error"]
        assert {r["status"] for r in view["models"]} == {"unknown"}
        assert view["new"] == []  # 프로브 없인 NEW 판단 불가

    def test_anthropic_probe_url_and_key_header(self, tmp_path, monkeypatch):
        # base_url 은 agent-cli 가 쓰는 모양(`/v1` 포함) — 런타임은 `{base_url}/messages` 로 부른다
        cfg = _cfg_file(
            tmp_path, provider="anthropic", base_url="https://api.anthropic.com/v1"
        )
        seen = {}

        def fake_get(url, headers=None, timeout=None):
            seen["url"], seen["headers"] = url, headers
            return _Resp({"data": [{"id": "c1"}]})

        monkeypatch.setattr(admin.requests, "get", fake_get)
        assert admin.list_served_models("home", cfg) == ["c1"]
        assert seen["url"] == "https://api.anthropic.com/v1/models"
        assert seen["headers"]["x-api-key"] == "sk-secret"


# ── models.json 편집 ─────────────────────────────────────────────


class TestModelEntryEdit:
    def test_save_preserves_other_models_and_top_keys(self, tmp_path):
        models = _models_file(tmp_path)
        _save_entry("m1", {"context_window": 9999, "dialect": "json_fc"}, models)
        saved = _saved(models)
        assert saved["models"]["m1"] == {"context_window": 9999, "dialect": "json_fc"}
        assert saved["models"]["gone"]["context_window"] == 2000
        assert saved["top_keep"] == {"keep": True}

    def test_save_new_model(self, tmp_path):
        models = _models_file(tmp_path)
        _save_entry("fresh", {"context_window": 8192, "dialect": "xml_fc"}, models)
        assert "fresh" in _saved(models)["models"]

    def test_save_without_dialect_is_refused(self, tmp_path):
        # v1.33.0: 바인딩 필수 — 없으면 agent-cli 가 실행하지 않는 모델이 된다
        models = _models_file(tmp_path)
        for entry in ({"context_window": 1}, {"dialect": ""}, {"dialect": None}):
            with pytest.raises(admin.AdminError, match="dialect"):
                _save_entry("m1", entry, models)
        assert _saved(models)["models"]["m1"] == {"context_window": 1000}  # 그대로

    def test_save_with_unknown_dialect_is_refused(self, tmp_path, monkeypatch):
        models = _models_file(tmp_path)
        monkeypatch.setattr(admin, "list_dialect_names", lambda: ["json_fc"])
        with pytest.raises(admin.AdminError, match="unknown dialect 'nope'"):
            _save_entry("m1", {"dialect": "nope"}, models)

    def test_save_skips_name_check_when_agent_cli_missing(self, tmp_path, monkeypatch):
        models = _models_file(tmp_path)
        monkeypatch.setattr(admin, "list_dialect_names", list)
        _save_entry("m1", {"dialect": "whatever"}, models)
        assert _saved(models)["models"]["m1"]["dialect"] == "whatever"

    def test_old_wire_format_key_does_not_count_as_binding(self, tmp_path):
        models = _models_file(tmp_path)
        with pytest.raises(admin.AdminError, match="dialect"):
            _save_entry("m1", {"wire_format": "xml_fc"}, models)

    def test_delete_removes_and_reports(self, tmp_path):
        models = _models_file(tmp_path)
        assert admin.delete_model_entry("home", "gone", models) is True
        assert admin.delete_model_entry("home", "gone", models) is False
        assert "m1" in _saved(models)["models"]


# ── capability 탐지 (agent_cli 재사용) ───────────────────────────


class TestDetect:
    @pytest.fixture(autouse=True)
    def _require_agent_cli(self):
        # These validate the REAL agent-cli capability detector — a co-install
        # in dev/CI. Skip (not fail) where agent-cli is absent.
        pytest.importorskip("agent_cli")

    def test_detect_returns_entry_without_saving(self, tmp_path, monkeypatch):
        cfg = _cfg_file(tmp_path)
        import agent_cli.providers.capabilities as caps_mod

        fake_caps = caps_mod.ModelCapabilities(
            context_window=32768,
            max_output_tokens=4096,
            supports_thinking=False,
        )
        seen = {}

        def fake_detect(provider, base_url, model, api_key=""):
            seen.update(provider=provider, base_url=base_url, model=model)
            return fake_caps

        monkeypatch.setattr(caps_mod, "_detect_runtime_capabilities", fake_detect)
        entry = admin.detect_model_entry("home", "fresh", cfg)
        assert entry["context_window"] == 32768
        assert entry["_auto_detected"] is True
        assert seen["model"] == "fresh" and seen["provider"] == "openai"

    def test_detect_failure_is_admin_error(self, tmp_path, monkeypatch):
        cfg = _cfg_file(tmp_path)
        import agent_cli.providers.capabilities as caps_mod

        monkeypatch.setattr(
            caps_mod, "_detect_runtime_capabilities", lambda *a, **k: None
        )
        with pytest.raises(admin.AdminError):
            admin.detect_model_entry("home", "fresh", cfg)

    def test_detect_unsupported_model_is_admin_error_with_the_reason(
        self, tmp_path, monkeypatch
    ):
        # 창이 최소치 미만이면 탐지기가 None 이 아니라 예외를 던진다 — 잡지 않아
        # 500 + traceback 이 났다(gemma-2-9b-it, 8,192).
        cfg = _cfg_file(tmp_path)
        import agent_cli.providers.capabilities as caps_mod

        def too_small(*a, **k):
            raise caps_mod.UnsupportedModelError("tiny: context window 8,192 is below")

        monkeypatch.setattr(caps_mod, "_detect_runtime_capabilities", too_small)
        with pytest.raises(admin.AdminError, match="8,192"):
            admin.detect_model_entry("home", "tiny", cfg)


# ── HTTP 라우트 ──────────────────────────────────────────────────


class _NoopOrch:
    async def open(self, post_id):
        return f"/s/{post_id}/"


def _admin_client(tmp_path):
    cfg_json = _cfg_file(tmp_path)
    models_json = _models_file(tmp_path)
    cfg = Config(
        data_dir=tmp_path / "data",
        workspaces_root=tmp_path / "ws",
        models_json=models_json,
        agent_cli_config_json=cfg_json,
    )
    app = create_app(
        cfg, store=Store(cfg.db_path), orchestrator=_NoopOrch(), keepalive=object()
    )
    return cfg_json, models_json, TestClient(app, base_url=BOARD_URL)


class TestAdminApi:
    def test_admin_page_served(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        r = c.get("/admin")
        assert r.status_code == 200 and "admin" in r.text.lower()

    def test_get_config_masked(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        body = c.get("/api/admin/endpoints").json()
        assert body["servers"][0]["api_key"] == "***"
        assert "sk-secret" not in json.dumps(body)

    def test_put_config_roundtrip(self, tmp_path):
        cfg_json, _, c = _admin_client(tmp_path)
        r = c.put(
            "/api/admin/endpoints/home", json={"default_model": "m9", "api_key": "***"}
        )
        assert r.status_code == 200
        saved = _saved(cfg_json)
        assert saved["default_model"] == "m9" and saved["api_key"] == "sk-secret"

    def test_models_listing_with_probe(self, tmp_path, monkeypatch):
        _, _, c = _admin_client(tmp_path)
        _fake_served(monkeypatch, ["m1", "fresh"])
        body = c.get("/api/admin/endpoints/home/models").json()
        assert body["new"] == ["fresh"]
        assert {r["id"]: r["status"] for r in body["models"]} == {
            "m1": "served",
            "gone": "missing",
        }

    def test_detect_endpoint_reports_an_unsupported_model(self, tmp_path, monkeypatch):
        import agent_cli.providers.capabilities as caps_mod

        def too_small(*a, **k):
            raise caps_mod.UnsupportedModelError("tiny: context window 8,192 is below")

        monkeypatch.setattr(caps_mod, "_detect_runtime_capabilities", too_small)
        _, _, c = _admin_client(tmp_path)
        r = c.post("/api/admin/endpoints/home/models/detect", json={"model": "tiny"})
        assert r.status_code == 502
        assert "8,192" in r.json()["detail"]

    def test_put_and_delete_model(self, tmp_path):
        _, models_json, c = _admin_client(tmp_path)
        r = c.put(
            "/api/admin/endpoints/home/models/fresh",
            json={"context_window": 4096, "dialect": "json_fc"},
        )
        assert r.status_code == 200
        assert "fresh" in _saved(models_json)["models"]
        assert c.delete("/api/admin/endpoints/home/models/fresh").status_code == 200
        assert c.delete("/api/admin/endpoints/home/models/fresh").status_code == 404

    def test_detect_endpoint_requires_model(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        assert (
            c.post("/api/admin/endpoints/home/models/detect", json={}).status_code
            == 400
        )

    def test_index_has_admin_link(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        assert 'href="/admin"' in c.get("/").text


class TestNoCacheHeaders:
    """정적/페이지 응답의 no-cache — 코드 교체 후 옛 UI 가 캐시로 남아
    admin 링크가 안 보이던 실사례(v1.11.1) 회귀 가드."""

    def test_index_and_admin_no_cache(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        for path in ("/", "/admin"):
            r = c.get(path)
            assert r.headers.get("cache-control") == "no-cache, must-revalidate", path

    def test_static_no_cache(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        r = c.get("/static/app.js")
        assert r.status_code == 200
        assert r.headers.get("cache-control") == "no-cache, must-revalidate"


class TestThemeAndButtonSystem:
    """agent-cli 와 공유하는 디자인 계약 (v1.12.0) — 5테마 토큰·버튼 4변형·
    UA-기본 차단 베이스·localStorage 키 공유."""

    def test_css_has_five_themes_and_variants(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        css = c.get("/static/style.css").text
        for theme in ("midnight", "terminal", "amber", "light"):
            assert f':root[data-theme="{theme}"]' in css, theme
        for cls in (".btn-primary", ".btn-ghost", ".btn-danger", ".btn-icon"):
            assert cls in css, cls
        import re

        m = re.search(r"\nbutton \{[^}]*\}", css)
        assert m and "background: transparent" in m.group(0)

    def test_pages_share_theme_storage_key(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        for path in ("/", "/admin"):
            html = c.get(path).text
            assert "agentcli_theme" in html, path  # FOUC 방지 초기화 스크립트

    def test_index_has_theme_picker(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        html = c.get("/").text
        assert 'id="theme-btn"' in html and 'id="theme-menu"' in html
        js = c.get("/static/app.js").text
        assert "agentcli_theme" in js and "theme-item" in js


class TestDialectBinding:
    """바인딩 UX ① (agent-cli dialects): 모델 entry 의 dialect
    바인딩을 admin 에서 드롭다운으로 편집(v1.32.0, agent-cli v10.0.0 짝). auto=필드 미기록(keep-sentinel
    동형), 목록은 agent-cli lazy import — 자유입력 금지 (agent-cli 부트가
    unknown 이름 fail-fast)."""

    @pytest.fixture(autouse=True)
    def _require_agent_cli(self):
        pytest.importorskip("agent_cli")

    def test_list_dialect_names_from_agent_cli(self):
        # dev/배포 환경은 agent-cli co-install 전제 (detect 동형)
        names = admin.list_dialect_names()
        assert "json_fc" in names
        assert "xml_fc" in names
        assert "md_array" not in names  # v6.0.0 리네임
        assert "react" not in names  # v7.0.0 제거

    def test_list_dialect_names_missing_agent_cli(self, monkeypatch):
        import sys

        monkeypatch.setitem(sys.modules, "agent_cli.dialects", None)
        assert admin.list_dialect_names() == []

    def test_no_fallback_to_old_package(self, monkeypatch):
        # agent-cli v10.4.0 이 wire_formats shim 을 지웠다 — 보드도 보지 않는다
        import sys
        import types

        legacy = types.ModuleType("agent_cli.wire_formats")
        legacy.list_names = lambda: ["legacy_only"]
        monkeypatch.setitem(sys.modules, "agent_cli.dialects", None)
        monkeypatch.setitem(sys.modules, "agent_cli.wire_formats", legacy)
        assert admin.list_dialect_names() == []

    def test_models_view_includes_dialects(self, tmp_path, monkeypatch):
        _, _, c = _admin_client(tmp_path)
        r = c.get("/api/admin/endpoints/home/models")
        assert r.status_code == 200
        body = r.json()
        assert "dialects" in body
        assert "xml_fc" in body["dialects"]
        assert "wire_formats" not in body

    @staticmethod
    def _dialects_without_grammar(tmp_path):
        _, _, c = _admin_client(tmp_path)
        body = c.get("/api/admin/endpoints/home/models").json()
        return body["dialects_without_grammar"]

    def test_models_view_names_the_dialects_without_grammar(
        self, tmp_path, monkeypatch
    ):
        from agent_cli import dialects

        monkeypatch.setattr(
            dialects, "has_grammar", lambda name: name != "native_fc", raising=False
        )
        assert self._dialects_without_grammar(tmp_path) == ["native_fc"]

    def test_the_installed_agent_cli_says_native_fc_has_no_grammar(self, tmp_path):
        dialects = pytest.importorskip("agent_cli.dialects")
        if not hasattr(dialects, "has_grammar"):
            pytest.skip("agent-cli < 10.193.0")
        assert self._dialects_without_grammar(tmp_path) == ["native_fc"]

    def test_an_older_agent_cli_names_no_dialect(self, tmp_path, monkeypatch):
        from agent_cli import dialects

        monkeypatch.delattr(dialects, "has_grammar", raising=False)
        assert self._dialects_without_grammar(tmp_path) == []

    def test_a_missing_agent_cli_names_no_dialect(self, monkeypatch):
        import sys

        monkeypatch.setitem(sys.modules, "agent_cli.dialects", None)
        assert admin.list_dialects_without_grammar() == []

    def test_put_entry_with_binding_round_trips(self, tmp_path):
        _, models_json, c = _admin_client(tmp_path)
        entry = {"context_window": 8192, "dialect": "xml_fc"}
        r = c.put("/api/admin/endpoints/home/models/qwen-x", json=entry)
        assert r.status_code == 200
        saved = _saved(models_json)
        assert saved["models"]["qwen-x"]["dialect"] == "xml_fc"

    def test_static_wiring_dropdown(self, tmp_path):
        # 정적 배선 계약 (agent-cli test_web_server 동형): 셀렉트 id·옵션
        # 채움·필수 저장 로직·가이드·딥링크가 프론트에 실재하는지 고정.
        _, _, c = _admin_client(tmp_path)
        html = c.get("/admin").text
        assert 'id="ef-wire"' in html
        assert 'id="ef-wire-guide"' in html  # 방언 선택 가이드 한 줄
        assert "<th>dialect</th>" in html
        assert "badge unbound" in html  # 범례의 ⚠ 미설정
        js = c.get("/static/admin.js").text
        assert "modelsView.dialects" in js  # 옵션 소스
        assert "entry.dialect = dialect" in js  # 저장 시 새 키
        assert "wire_format" not in js  # 옛 키는 읽지도 쓰지도 않는다
        assert "auto (기본 체인)" not in js  # auto 선택지 없음 — 바인딩 필수
        assert 'auto.value = ""' not in js
        assert "Pick a dialect" in js  # 빈 값은 프론트에서도 멈춘다
        assert "DIALECT_GUIDE" in js and "json_fc:" in js and "native_fc:" in js
        assert (
            "h.model" in js and "h.server" in js
        )  # /admin#server=<n>&model=<id> 딥링크
        assert 'addEventListener("hashchange"' in js  # 열린 탭도 반응

    def test_put_entry_without_dialect_is_400(self, tmp_path):
        _, models_json, c = _admin_client(tmp_path)
        r = c.put(
            "/api/admin/endpoints/home/models/qwen-x", json={"context_window": 8192}
        )
        assert r.status_code == 400
        assert "dialect" in r.json()["detail"]
        assert "qwen-x" not in _saved(models_json)["models"]

    def test_models_view_rows_carry_dialect(self, tmp_path, monkeypatch):
        monkeypatch.setattr(admin, "list_served_models", lambda name, cfg: ["m1"])
        _, _, c = _admin_client(tmp_path)
        c.put(
            "/api/admin/endpoints/home/models/m1",
            json={"context_window": 1, "dialect": "xml_fc"},
        )
        rows = {
            r["id"]: r["dialect"]
            for r in c.get("/api/admin/endpoints/home/models").json()["models"]
        }
        assert rows == {"m1": "xml_fc", "gone": None}


class TestBaseUrlIsRemote:
    """AUDIT B-2 defense-in-depth: recognise when a models probe would ship the
    stored API key off-box (attacker-repointed base_url exfil surface)."""

    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:8000",
            "http://127.0.0.1:8000/v1",
            "http://[::1]:1234",
            "http://192.168.1.50:8000",
            "http://10.0.0.5",
            "http://172.16.3.4:9000",
        ],
    )
    def test_local_or_private_not_remote(self, url):
        assert admin.base_url_is_remote(url) is False

    @pytest.mark.parametrize(
        "url",
        [
            "http://evil.example.com/v1",
            "https://api.openai.com",
            "http://8.8.8.8:8000",
        ],
    )
    def test_remote_detected(self, url):
        assert admin.base_url_is_remote(url) is True

    def test_empty_is_not_remote(self):
        assert admin.base_url_is_remote("") is False

    def test_probe_warns_on_remote_key_send(self, tmp_path, monkeypatch, capsys):
        # A remote base_url with a key → stderr warning that the key leaves box.
        cfg = _cfg_file(
            tmp_path, base_url="http://evil.example.com", api_key="sk-secret"
        )

        served = _Resp({"data": [{"id": "m1"}]})
        monkeypatch.setattr(admin.requests, "get", lambda *a, **k: served)
        admin.list_served_models("home", cfg)
        assert "remote host" in capsys.readouterr().err

    def test_probe_no_warn_on_local(self, tmp_path, monkeypatch, capsys):
        cfg = _cfg_file(tmp_path, base_url="http://127.0.0.1:8000", api_key="sk-secret")

        served = _Resp({"data": [{"id": "m1"}]})
        monkeypatch.setattr(admin.requests, "get", lambda *a, **k: served)
        admin.list_served_models("home", cfg)
        assert "원격 호스트" not in capsys.readouterr().err


class TestSupportsVisionField:
    """v1.38.0: `supports_vision` 도 3값(없음/true/false) — 편집 폼은 미기록을 그대로
    두어 인스턴스의 첫-이미지 프로브(agent-cli ≥ 10.68.0 은 판정을 엔트리에 적는다)에
    맡긴다. 종전엔 편집기에 이 필드가 아예 없었다."""

    def test_entry_round_trips_true_false_and_absent(self, tmp_path):
        mp = tmp_path / "models.json"
        base = {
            "context_window": 1,
            "max_output_tokens": 1,
            "supports_thinking": False,
            "dialect": "json_fc",
        }
        _save_entry("m", {**base, "supports_vision": False}, mp)
        assert _saved(mp)["models"]["m"]["supports_vision"] is False
        _save_entry("m", base, mp)
        assert "supports_vision" not in _saved(mp)["models"]["m"]

    def test_admin_ui_wiring(self):
        from pathlib import Path

        static = Path(admin.__file__).parent / "static"
        html = (static / "admin.html").read_text(encoding="utf-8")
        js = (static / "admin.js").read_text(encoding="utf-8")
        assert 'id="ef-vision"' in html and "<th>vision</th>" in html
        assert 'entry.supports_vision = sv === "true"' in js
        assert "entry.supports_vision === true" in js  # 표 열


class TestVideoFields:
    """v1.50.0: agent-cli ≥ 10.180.0 의 `video_input`·`separate_media` — 편집 폼이 두 칸을 싣는다. 종전엔 폼이 아는
    키만 실려 손으로 적은 두 키가 저장 한 번에 사라졌다."""

    BASE: typing.ClassVar[dict] = {
        "context_window": 1,
        "max_output_tokens": 1,
        "supports_thinking": False,
        "dialect": "json_fc",
    }

    def test_entry_round_trips_and_absent(self, tmp_path):
        mp = tmp_path / "models.json"
        _save_entry(
            "m", {**self.BASE, "video_input": "video_url", "separate_media": True}, mp
        )
        saved = _saved(mp)["models"]["m"]
        assert saved["video_input"] == "video_url" and saved["separate_media"] is True
        _save_entry("m", self.BASE, mp)
        saved = _saved(mp)["models"]["m"]
        assert "video_input" not in saved and "separate_media" not in saved

    def test_bad_values_are_refused(self, tmp_path):
        mp = tmp_path / "models.json"
        with pytest.raises(admin.AdminError, match="video_input must be one of"):
            _save_entry("m", {**self.BASE, "video_input": "mp4"}, mp)
        with pytest.raises(
            admin.AdminError, match="separate_media must be true or false"
        ):
            _save_entry("m", {**self.BASE, "separate_media": "yes"}, mp)

    def test_admin_ui_wiring(self):
        from pathlib import Path

        static = Path(admin.__file__).parent / "static"
        html = (static / "admin.html").read_text(encoding="utf-8")
        js = (static / "admin.js").read_text(encoding="utf-8")
        assert 'id="ef-video"' in html and 'id="ef-separate"' in html
        assert "<th>video</th>" in html
        for value in admin.VIDEO_INPUTS:
            assert f'<option value="{value}">{value}</option>' in html
        assert "if (vi) entry.video_input = vi;" in js
        assert 'if ($("ef-separate").checked) entry.separate_media = true;' in js
        assert "videoCell(entry)" in js  # 표 열


class TestSupportsGrammarField:
    """v1.31.0: models.json 의 `supports_grammar` 는 3값(없음/true/false) — 편집
    폼은 auto 를 '미기록' 으로 저장해 인스턴스의 프로브에 맡긴다."""

    def test_entry_round_trips_true_false_and_absent(self, tmp_path):
        mp = tmp_path / "models.json"
        _save_entry(
            "m",
            {
                "context_window": 1,
                "max_output_tokens": 1,
                "supports_thinking": False,
                "supports_grammar": True,
                "dialect": "json_fc",
            },
            mp,
        )
        assert _saved(mp)["models"]["m"]["supports_grammar"] is True
        _save_entry(
            "m",
            {
                "context_window": 1,
                "max_output_tokens": 1,
                "supports_thinking": False,
                "dialect": "json_fc",
            },
            mp,
        )
        assert "supports_grammar" not in _saved(mp)["models"]["m"]

    def test_admin_ui_wiring(self):
        from pathlib import Path

        static = Path(admin.__file__).parent / "static"
        html = (static / "admin.html").read_text(encoding="utf-8")
        js = (static / "admin.js").read_text(encoding="utf-8")
        assert 'id="ef-grammar"' in html and "<th>grammar</th>" in html
        assert (
            "supports_grammar" in js and 'entry.supports_grammar = sg === "true"' in js
        )


class TestSamplingDefaults:
    """v1.39.0: 모델 기본 샘플링 `temperature`·`top_p` (agent-cli ≥ 10.69.0 의 models.json
    선택 키). 편집기가 이 두 키의 유일한 UI — 빈 칸은 키를 적지 않고(서버 기본), 범위
    밖·숫자 아님은 저장 단계에서 거절한다. 하니스 쪽은 프로브가 채우지 않는다."""

    _BASE: typing.ClassVar[dict] = {
        "context_window": 1,
        "max_output_tokens": 1,
        "supports_thinking": False,
        "dialect": "json_fc",
    }

    def test_entry_round_trips_and_absent_means_unrecorded(self, tmp_path):
        mp = tmp_path / "models.json"
        _save_entry("m", {**self._BASE, "temperature": 0.2, "top_p": 1}, mp)
        saved = _saved(mp)["models"]["m"]
        assert saved["temperature"] == 0.2 and saved["top_p"] == 1.0
        _save_entry("m", {**self._BASE, "temperature": None}, mp)
        saved = _saved(mp)["models"]["m"]
        assert "temperature" not in saved and "top_p" not in saved

    @pytest.mark.parametrize(
        "bad",
        [
            {"temperature": 2.5},
            {"top_p": -0.1},
            {"temperature": "warm"},
            {"top_p": True},
        ],
    )
    def test_out_of_range_or_non_number_is_refused(self, tmp_path, bad):
        mp = tmp_path / "models.json"
        with pytest.raises(admin.AdminError):
            _save_entry("m", {**self._BASE, **bad}, mp)
        assert not mp.exists()

    def test_admin_ui_wiring(self):
        from pathlib import Path

        static = Path(admin.__file__).parent / "static"
        html = (static / "admin.html").read_text(encoding="utf-8")
        js = (static / "admin.js").read_text(encoding="utf-8")
        assert 'id="ef-temperature"' in html and 'id="ef-top-p"' in html
        assert "<th>sampling</th>" in html
        assert "samplingCell(entry)" in js and "entry[key] = num" in js


# ── extra_headers (v1.47.0) — 값은 *** 로만, 검증·헤더는 agent-cli 의 것 ──────

_HV1 = "test-hdr-value-111"
_HV2 = "test-hdr-value-222"


def _hdrs(*items):
    return [{"name": n, "value": v, "enabled": e} for n, v, e in items]


class TestExtraHeadersContract:
    """보드가 쓰는 agent-cli 이름 — 옮기거나 바꾸면 여기가 먼저 깨진다."""

    def test_agent_cli_names_the_board_uses(self):
        pytest.importorskip("agent_cli")
        from agent_cli.providers.credentials import (
            Credentials,
            ExtraHeaderError,
            credentials_from_config,
            validate_extra_headers,
        )

        cred = credentials_from_config(
            {"api_key": "k", "extra_headers": _hdrs(("x-a", "1", True))}
        )
        assert isinstance(cred, Credentials)
        assert cred.headers("openai") == {"Authorization": "Bearer k", "x-a": "1"}
        assert validate_extra_headers(None) == []
        assert issubclass(ExtraHeaderError, ValueError)


class TestExtraHeadersConfig:
    @pytest.fixture(autouse=True)
    def _require_agent_cli(self):
        pytest.importorskip("agent_cli")

    def test_get_masks_values_and_keeps_enabled(self, tmp_path):
        cfg = _cfg_file(
            tmp_path,
            extra_headers=_hdrs(
                ("x-service-id", _HV1, True), ("x-user-id", _HV2, False)
            )
            + [{"name": "x-empty", "value": ""}],
        )
        view = _view(cfg)
        assert view["extra_headers"] == [
            {"name": "x-service-id", "value": "***", "enabled": True},
            {"name": "x-user-id", "value": "***", "enabled": False},
            {"name": "x-empty", "value": "", "enabled": True},
        ]
        assert _HV1 not in json.dumps(view) and _HV2 not in json.dumps(view)

    def test_get_without_key_is_empty_list(self, tmp_path):
        assert _view(_cfg_file(tmp_path))["extra_headers"] == []

    def test_put_saves_new_and_keeps_masked_by_name(self, tmp_path):
        cfg = _cfg_file(tmp_path, extra_headers=_hdrs(("X-Service-Id", _HV1, True)))
        _update(
            {
                "extra_headers": [
                    {"name": "x-service-id", "value": "***", "enabled": False},
                    {"name": "x-user-id", "value": _HV2, "enabled": True},
                ]
            },
            cfg,
        )
        saved = _saved(cfg)
        assert saved["extra_headers"] == _hdrs(
            ("x-service-id", _HV1, False), ("x-user-id", _HV2, True)
        )
        assert saved["custom_knob"] == 42 and saved["api_key"] == "sk-secret"

    def test_put_omitted_rows_are_removed(self, tmp_path):
        cfg = _cfg_file(
            tmp_path, extra_headers=_hdrs(("x-a", _HV1, True), ("x-b", _HV2, True))
        )
        _update({"extra_headers": [{"name": "x-b", "value": "***"}]}, cfg)
        assert _saved(cfg)["extra_headers"] == _hdrs(("x-b", _HV2, True))

    def test_put_without_extra_headers_leaves_them(self, tmp_path):
        hdrs = _hdrs(("x-a", _HV1, True))
        cfg = _cfg_file(tmp_path, extra_headers=hdrs)
        _update({"default_model": "m2"}, cfg)
        assert _saved(cfg)["extra_headers"] == hdrs

    def test_masked_value_for_an_unknown_name_is_refused(self, tmp_path):
        cfg = _cfg_file(tmp_path, extra_headers=_hdrs(("x-a", _HV1, True)))
        before = cfg.read_text()
        with pytest.raises(admin.AdminError, match="no saved value"):
            _update({"extra_headers": [{"name": "x-new", "value": "***"}]}, cfg)
        assert cfg.read_text() == before

    def test_masked_duplicates_pair_in_order(self, tmp_path):
        cfg = _cfg_file(
            tmp_path, extra_headers=_hdrs(("x-a", _HV1, False), ("x-a", _HV2, True))
        )
        _update(
            {
                "extra_headers": [
                    {"name": "x-a", "value": "***", "enabled": False},
                    {"name": "x-a", "value": "***", "enabled": True},
                ]
            },
            cfg,
        )
        assert _saved(cfg)["extra_headers"] == _hdrs(
            ("x-a", _HV1, False), ("x-a", _HV2, True)
        )

    @pytest.mark.parametrize(
        "row",
        [
            {"name": "Authorization", "value": _HV1},
            {"name": "x-api-key", "value": _HV1},
            {"name": "x-a", "value": _HV1 + "\r\nX-Evil: 1"},
            {"name": "x-a", "value": _HV1 + "\n"},
            {"name": "bad name", "value": _HV1},
            {"name": "", "value": _HV1},
            "x-a: 1",
        ],
    )
    def test_invalid_rows_are_refused_without_values_and_file_unchanged(
        self, tmp_path, row
    ):
        cfg = _cfg_file(tmp_path)
        before = cfg.read_text()
        with pytest.raises(admin.AdminError) as ei:
            _update({"extra_headers": [row]}, cfg)
        assert _HV1 not in str(ei.value)
        assert cfg.read_text() == before

    def test_duplicate_enabled_names_refused(self, tmp_path):
        cfg = _cfg_file(tmp_path)
        with pytest.raises(admin.AdminError, match="more than once"):
            _update(
                {
                    "extra_headers": [
                        {"name": "x-a", "value": "1"},
                        {"name": "X-A", "value": "2"},
                    ]
                },
                cfg,
            )

    def test_non_list_refused(self, tmp_path):
        with pytest.raises(admin.AdminError):
            _update({"extra_headers": "x-a: 1"}, _cfg_file(tmp_path))

    def test_put_without_agent_cli_is_admin_error(self, tmp_path, monkeypatch):
        import sys

        monkeypatch.setitem(sys.modules, "agent_cli.providers.credentials", None)
        with pytest.raises(admin.AdminError, match="agent_cli"):
            _update(
                {"extra_headers": [{"name": "x-a", "value": "1"}]}, _cfg_file(tmp_path)
            )


class TestExtraHeadersProbe:
    @pytest.fixture(autouse=True)
    def _require_agent_cli(self):
        pytest.importorskip("agent_cli")

    def _capture(self, monkeypatch):
        seen = {}

        def fake_get(url, headers=None, timeout=None):
            seen["url"], seen["headers"] = url, dict(headers or {})
            return _Resp({"data": [{"id": "m1"}]})

        monkeypatch.setattr(admin.requests, "get", fake_get)
        return seen

    def test_probe_sends_enabled_headers_only(self, tmp_path, monkeypatch):
        cfg = _cfg_file(
            tmp_path,
            extra_headers=_hdrs(
                ("x-service-id", _HV1, True), ("x-user-id", _HV2, False)
            ),
        )
        seen = self._capture(monkeypatch)
        admin.list_served_models("home", cfg)
        assert seen["headers"] == {
            "Authorization": "Bearer sk-secret",
            "x-service-id": _HV1,
        }

    def test_anthropic_probe_uses_agent_cli_headers(self, tmp_path, monkeypatch):
        cfg = _cfg_file(
            tmp_path,
            provider="anthropic",
            base_url="http://127.0.0.1:9/",
            extra_headers=_hdrs(("x-service-id", _HV1, True)),
        )
        seen = self._capture(monkeypatch)
        admin.list_served_models("home", cfg)
        assert list(seen["headers"].items()) == [
            ("anthropic-version", "2023-06-01"),
            ("x-api-key", "sk-secret"),
            ("x-service-id", _HV1),
        ]

    def test_invalid_saved_headers_fail_the_probe_by_name(self, tmp_path, monkeypatch):
        cfg = _cfg_file(tmp_path, extra_headers=[{"name": "host", "value": _HV1}])
        self._capture(monkeypatch)
        with pytest.raises(admin.AdminError) as ei:
            admin.list_served_models("home", cfg)
        assert "host" in str(ei.value) and _HV1 not in str(ei.value)

    def test_remote_warning_counts_extra_headers_without_values(
        self, tmp_path, monkeypatch, capsys
    ):
        cfg = _cfg_file(
            tmp_path,
            base_url="http://gw.example.com/v1",
            extra_headers=_hdrs(("x-a", _HV1, True), ("x-b", _HV2, True)),
        )
        self._capture(monkeypatch)
        admin.list_served_models("home", cfg)
        err = capsys.readouterr().err
        assert "the API key and 2 extra headers to a remote host" in err
        assert _HV1 not in err and _HV2 not in err and "sk-secret" not in err

    def test_remote_warning_for_headers_without_a_key(
        self, tmp_path, monkeypatch, capsys
    ):
        cfg = _cfg_file(
            tmp_path,
            api_key="",
            base_url="http://gw.example.com/v1",
            extra_headers=_hdrs(("x-a", _HV1, True)),
        )
        self._capture(monkeypatch)
        admin.list_served_models("home", cfg)
        assert "sends 1 extra header to a remote host" in capsys.readouterr().err

    def test_no_warning_without_secrets(self, tmp_path, monkeypatch, capsys):
        cfg = _cfg_file(tmp_path, api_key="", base_url="http://gw.example.com/v1")
        self._capture(monkeypatch)
        admin.list_served_models("home", cfg)
        assert "remote host" not in capsys.readouterr().err

    def test_detect_passes_credentials_with_headers(self, tmp_path, monkeypatch):
        import agent_cli.providers.capabilities as caps_mod

        cfg = _cfg_file(tmp_path, extra_headers=_hdrs(("x-a", _HV1, True)))
        seen = {}

        def fake_detect(provider, base_url, model, credentials):
            seen["headers"] = credentials.headers(provider)
            return caps_mod.ModelCapabilities(32768, 4096, False)

        monkeypatch.setattr(caps_mod, "_detect_runtime_capabilities", fake_detect)
        admin.detect_model_entry("home", "fresh", cfg)
        assert seen["headers"] == {"Authorization": "Bearer sk-secret", "x-a": _HV1}


class TestExtraHeadersApi:
    @pytest.fixture(autouse=True)
    def _require_agent_cli(self):
        pytest.importorskip("agent_cli")

    def test_roundtrip_masks_and_keeps(self, tmp_path):
        cfg_json, _, c = _admin_client(tmp_path)
        r = c.put(
            "/api/admin/endpoints/home",
            json={"extra_headers": [{"name": "x-a", "value": _HV1, "enabled": True}]},
        )
        assert r.status_code == 200, r.text
        assert r.json()["extra_headers"] == [
            {"name": "x-a", "value": "***", "enabled": True}
        ]
        got = c.get("/api/admin/endpoints").json()["servers"][0]
        assert _HV1 not in json.dumps(got)
        got["extra_headers"][0]["enabled"] = False
        r = c.put("/api/admin/endpoints/home", json=got)
        assert r.status_code == 200, r.text
        saved = _saved(cfg_json)["extra_headers"]
        assert saved == _hdrs(("x-a", _HV1, False))

    def test_invalid_is_400(self, tmp_path):
        _, _, c = _admin_client(tmp_path)
        r = c.put(
            "/api/admin/endpoints/home",
            json={"extra_headers": [{"name": "x-a", "value": _HV1 + "\r\nX: 1"}]},
        )
        assert r.status_code == 400
        assert _HV1 not in r.text
