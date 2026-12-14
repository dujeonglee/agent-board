"""Instance helpers — spawn command, free port, web.json discovery, liveness.

The pieces that don't need a real agent-cli process are unit-tested here:
- ``build_spawn_cmd`` (pure)
- ``pick_free_port`` (real socket)
- ``pid_alive`` (own pid vs a dead one)
- ``read_web_json`` / ``discover_session_id_by_pid`` (fixture web.json files)

``spawn`` / ``await_ready`` (which start agent-cli) are exercised in higher-level
integration once agent-cli is on PATH; their command/discovery logic is covered
by the units above.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from agent_board import instances
from agent_board.config import Config
from agent_board.models import Post


def _cfg(tmp_path) -> Config:
    return Config(data_dir=tmp_path / "data", workspaces_root=tmp_path / "ws")


def _write_web_json(workspace: Path, session_id: str, **fields):
    d = workspace / ".agent-cli" / "sessions" / session_id
    d.mkdir(parents=True, exist_ok=True)
    info = {
        "session_id": session_id,
        "host": "127.0.0.1",
        "port": 50001,
        "token": "tok",
        "pid": 111,
    }
    info.update(fields)
    (d / "web.json").write_text(json.dumps(info))
    return d / "web.json"


class TestBuildSpawnCmd:
    def test_new_session_has_no_resume(self, tmp_path):
        cfg = _cfg(tmp_path)
        post = Post(post_id="p1", topic="t")
        cmd = instances.build_spawn_cmd(cfg, post, port=50010, token="abc")
        assert "--resume" not in cmd
        # required orchestration flags
        for flag in (
            "web",
            "--host",
            "127.0.0.1",
            "--port",
            "50010",
            "--token",
            "abc",
            "--no-browser",
            "--trust-local",
            "--idle-timeout",
            "--base-path",
            "/s/p1",
        ):
            assert flag in cmd, flag
        assert cmd[0] == cfg.agent_cli_bin

    def test_resume_when_session_known(self, tmp_path):
        cfg = _cfg(tmp_path)
        post = Post(post_id="p1", topic="t", session_id="S9")
        cmd = instances.build_spawn_cmd(cfg, post, port=50010, token="abc")
        assert "--resume" in cmd
        assert cmd[cmd.index("--resume") + 1] == "S9"

    def test_idle_timeout_value(self, tmp_path):
        cfg = _cfg(tmp_path)
        cfg.idle_timeout = 42
        cmd = instances.build_spawn_cmd(cfg, Post("p1", "t"), port=1, token="x")
        assert cmd[cmd.index("--idle-timeout") + 1] == "42"

    def test_model_flag_when_set(self, tmp_path):
        post = Post(post_id="p1", topic="t", knobs={"model": "Qwen3.6-27B"})
        cmd = instances.build_spawn_cmd(_cfg(tmp_path), post, port=1, token="x")
        assert cmd[cmd.index("--model") + 1] == "Qwen3.6-27B"

    def test_no_model_flag_when_unset(self, tmp_path):
        cmd = instances.build_spawn_cmd(
            _cfg(tmp_path), Post("p1", "t"), port=1, token="x"
        )
        assert "--model" not in cmd  # provider default

    def test_every_stored_knob_becomes_its_flag(self, tmp_path):
        """v1.36.0: 저장된 노브 전부가 표의 플래그로 — 방에서 바꾼 값이 재시작에 남는다."""
        post = Post(
            post_id="p1",
            topic="t",
            knobs={
                "model": "m",
                "thinking": "on",
                "max_agents": 3,
                "stall": 300,
                "auditor": True,
            },
        )
        cmd = instances.build_spawn_cmd(_cfg(tmp_path), post, port=1, token="x")
        tail = cmd[cmd.index("--model") :]
        assert tail == [
            "--model",
            "m",
            "--thinking",
            "on",
            "--max-agents",
            "3",
            "--stall",
            "300",
            "--auditor",
        ]

    def test_false_bool_knob_is_the_no_flag(self, tmp_path):
        post = Post(post_id="p1", topic="t", knobs={"model": "m", "auditor": False})
        cmd = instances.build_spawn_cmd(_cfg(tmp_path), post, port=1, token="x")
        assert "--no-auditor" in cmd and "--auditor" not in cmd


class TestCliVersion:
    """board 가 spawn 하는 agent-cli 바이너리 버전 파싱 (헤더 표시용).
    기억은 bin 경로 키라 테스트마다 유니크 경로로 충돌 회피."""

    def test_parses_version(self, tmp_path):
        fake = tmp_path / "fake-cli"
        fake.write_text("#!/bin/sh\necho 'agent-cli 9.9.9'\n")
        fake.chmod(0o755)
        assert instances.cli_version(str(fake)) == "9.9.9"

    def test_none_for_missing_binary(self):
        assert instances.cli_version("no-such-binary-agentboard-xyz") is None

    def test_none_when_unrecognized_output(self, tmp_path):
        fake = tmp_path / "fake-cli-nover"
        fake.write_text("#!/bin/sh\necho 'hello world'\n")
        fake.chmod(0o755)
        assert instances.cli_version(str(fake)) is None

    def test_failed_read_then_fixed_binary(self, tmp_path):
        # 보드가 떠 있는 동안 agent-cli 를 고친 경우 — 실패는 기억하지 않아 재시작 없이 읽힌다
        fake = tmp_path / "late-cli"
        assert instances.cli_version(str(fake)) is None
        fake.write_text("#!/bin/sh\necho 'agent-cli 9.9.9'\n")
        fake.chmod(0o755)
        assert instances.cli_version(str(fake)) == "9.9.9"
        # 읽힌 버전은 기억한다 — 바이너리가 사라져도 그대로
        fake.unlink()
        assert instances.cli_version(str(fake)) == "9.9.9"


class TestPickFreePort:
    def test_returns_bindable_port_in_range(self):
        import socket

        port = instances.pick_free_port(50000, 60000)
        assert 50000 <= port <= 60000
        # actually bindable
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        s.close()

    def test_exclude_skips_reserved_ports(self):
        """스캔 경로·OS 경로 모두 예약 포트를 건너뛴다 — 좁은 범위로 스캔을 강제."""
        first = instances.pick_free_port(50000, 50003)
        second = instances.pick_free_port(50000, 50003, exclude=frozenset({first}))
        assert second != first and 50000 <= second <= 50003


class TestPidAlive:
    def test_own_pid_alive(self):
        assert instances.pid_alive(os.getpid()) is True

    def test_unused_pid_dead(self):
        assert instances.pid_alive(2_000_000_000) is False


class TestWebJsonDiscovery:
    def test_read_web_json(self, tmp_path):
        ws = tmp_path / "ws"
        _write_web_json(ws, "S1", port=50005, pid=222)
        info = instances.read_web_json(ws, "S1")
        assert info["session_id"] == "S1" and info["port"] == 50005

    def test_read_web_json_missing(self, tmp_path):
        assert instances.read_web_json(tmp_path / "ws", "nope") is None

    def test_discover_session_id_by_pid(self, tmp_path):
        ws = tmp_path / "ws"
        _write_web_json(ws, "OLD", pid=999)  # stale session, different pid
        _write_web_json(ws, "NEW", pid=12345)  # the one we just spawned
        assert instances.discover_session_id_by_pid(ws, 12345) == "NEW"

    def test_discover_returns_none_when_no_pid_match(self, tmp_path):
        ws = tmp_path / "ws"
        _write_web_json(ws, "OLD", pid=999)
        assert instances.discover_session_id_by_pid(ws, 12345) is None


class TestSpawnNonInteractive:
    def test_spawn_detaches_stdin(self, tmp_path, monkeypatch):
        # stdin=DEVNULL so agent-cli never blocks on a "Resume? [y/N]" prompt
        # (would otherwise hang the instance → await_ready timeout → /open 500).
        import subprocess

        captured = {}

        class _FakePopen:
            def __init__(self, cmd, **kw):
                captured.update(kw)
                self.pid = 4321

        monkeypatch.setattr(instances.subprocess, "Popen", _FakePopen)
        cfg = _cfg(tmp_path)
        instances.spawn(cfg, Post("p1", "t"), port=50001, token="x")
        assert captured["stdin"] is subprocess.DEVNULL
        assert captured["start_new_session"] is True
        # stdout → a log file (NOT the board console), stderr merged into it
        assert captured["stdout"] not in (None, subprocess.DEVNULL)
        assert captured["stderr"] is subprocess.STDOUT
        assert (cfg.workspace_for("p1") / ".agent-cli" / "instance.log").exists()


class TestProxyBypass:
    def test_health_info_ignores_http_proxy(self, monkeypatch):
        # A corporate HTTP_PROXY must NOT intercept loopback health checks
        # (it "Access Denied"s 127.0.0.1 → await_ready timeout → /open 500).
        import http.server
        import socket
        import threading

        class _H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/api/health":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"status":"ok","busy":false}')
                else:
                    self.send_response(404)
                    self.end_headers()

            def log_message(self, *a):
                pass

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        srv = http.server.HTTPServer(("127.0.0.1", port), _H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            # point the proxy at a dead address — if health_info honoured it,
            # the request would fail; trust_env=False must bypass it.
            monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
            monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
            info = instances.health_info(port)
            assert info == {"status": "ok", "busy": False}
        finally:
            srv.shutdown()


class TestPidAliveZombie:
    """★caddy e2e 실측 (2026-07-18): 인스턴스가 크래시/외부 kill 로 죽으면
    부모(board)가 wait 하지 않아 좀비로 잔존 — os.kill(pid,0) 은 좀비도
    "살아있음"이라 death edge 가 영영 안 떠 caddy 라우트가 죽은 upstream
    을 가리킨 채 502 고착(board-proxy 는 lazy revive 라 무증상). 좀비는
    죽은 것으로 판정하고, 우리가 부모면 reap 까지 한다."""

    def test_zombie_child_is_dead(self):
        import subprocess
        import time

        proc = subprocess.Popen(["true"])  # 즉시 종료 → wait 전까지 좀비
        deadline = time.time() + 3
        while time.time() < deadline:
            if instances.pid_alive(proc.pid) is False:
                break
            time.sleep(0.05)
        assert instances.pid_alive(proc.pid) is False
        proc.wait(timeout=1)  # 이미 reap 됐어도 안전 (예외 없이 통과해야)

    def test_live_process_still_alive(self):
        import os

        assert instances.pid_alive(os.getpid()) is True


class TestPidAlivePsBranches:
    """pid_alive 의 ps 방어 브랜치 2개 (v1.18.1 — 감사 발견 무테스트):
    ps 실패=보수적 生(뒤집히면 느린 호스트에서 가짜 death edge → 라우트
    처닝), 빈 출력=死(뒤집히면 kill 직후 TOCTOU 창에서 caddy 502 고착
    — v1.18.0 이 고친 바로 그 버그)."""

    def test_ps_timeout_is_conservatively_alive(self, monkeypatch):
        import os
        import subprocess as sp

        def boom(*a, **k):
            raise sp.TimeoutExpired("ps", 1.0)

        monkeypatch.setattr(instances.subprocess, "run", boom)
        assert instances.pid_alive(os.getpid()) is True

    def test_empty_ps_output_is_dead(self, monkeypatch):
        import os
        from types import SimpleNamespace

        monkeypatch.setattr(
            instances.subprocess,
            "run",
            lambda *a, **k: SimpleNamespace(stdout="\n"),
        )
        assert instances.pid_alive(os.getpid()) is False


class TestLastLogLines:
    """v1.33.0: 준비 실패 사유 = instance.log 의 꼬리 (agent-cli 부트
    fail-fast 는 한두 줄을 찍고 Exit 2 한다)."""

    def test_tail_of_non_empty_lines(self, tmp_path):
        ws = tmp_path / "ws"
        (ws / ".agent-cli").mkdir(parents=True)
        (ws / ".agent-cli" / "instance.log").write_text(
            "old run line\n\nstarting\n\n"
            "No dialect for model 'm'. Set \"dialect\" on its entry.\n\n"
        )
        assert instances.last_log_lines(ws) == (
            "old run line | starting | "
            "No dialect for model 'm'. Set \"dialect\" on its entry."
        )
        assert instances.last_log_lines(ws, n=1) == (
            "No dialect for model 'm'. Set \"dialect\" on its entry."
        )

    def test_missing_log_is_empty(self, tmp_path):
        assert instances.last_log_lines(tmp_path / "nowhere") == ""

    def test_real_backend_uses_the_workspace_log(self, tmp_path):
        from agent_board.orchestrator import RealBackend

        cfg = _cfg(tmp_path)
        post = Post(post_id="p1", topic="t", session_id=None, knobs={"model": "m"})
        ws = cfg.workspace_for(post.post_id)
        (ws / ".agent-cli").mkdir(parents=True)
        (ws / ".agent-cli" / "instance.log").write_text("boom\n")
        assert RealBackend(cfg, router=None).boot_failure_hint(post) == "boom"


class TestSpawnTitle:
    """v1.40.0: 글의 topic 을 ``--title`` 로 (agent-cli ≥ 10.71.0). 구버전·버전 미상
    agent-cli 엔 넘기지 않는다 — 모르는 옵션은 부트에서 거절돼 방이 안 뜬다."""

    def test_topic_passed_when_cli_is_new_enough(self, tmp_path, monkeypatch):
        monkeypatch.setattr(instances, "cli_version", lambda _b: "10.71.0")
        cmd = instances.build_spawn_cmd(
            _cfg(tmp_path), Post("p1", " GLM — bench rerun "), port=1, token="x"
        )
        i = cmd.index("--title")
        assert cmd[i + 1] == "GLM — bench rerun"
        # 노브 플래그보다 앞, --base-path 뒤 — 고정 오케스트레이션 인자 묶음 끝
        assert cmd.index("--base-path") < i

    @pytest.mark.parametrize("ver", ["10.70.1", None, "garbage"])
    def test_not_passed_to_older_or_unknown_cli(self, tmp_path, monkeypatch, ver):
        monkeypatch.setattr(instances, "cli_version", lambda _b: ver)
        cmd = instances.build_spawn_cmd(
            _cfg(tmp_path), Post("p1", "t"), port=1, token="x"
        )
        assert "--title" not in cmd

    def test_blank_topic_is_not_passed(self, tmp_path, monkeypatch):
        monkeypatch.setattr(instances, "cli_version", lambda _b: "10.71.0")
        cmd = instances.build_spawn_cmd(
            _cfg(tmp_path), Post("p1", "  "), port=1, token="x"
        )
        assert "--title" not in cmd


class TestSpawnAllowedHosts:
    """`AGENT_BOARD_ALLOWED_HOSTS` 와 방의 `--allowed-host`."""

    @staticmethod
    def _cmd(tmp_path):
        cfg = Config(
            data_dir=tmp_path / "data",
            workspaces_root=tmp_path / "ws",
            allowed_hosts=("board.example.com", "other.example"),
        )
        return instances.build_spawn_cmd(cfg, Post("p1", "t"), port=1, token="x")

    def test_every_allowed_name_goes_to_the_room(self, tmp_path, monkeypatch):
        monkeypatch.setattr(instances, "cli_version", lambda _b: "10.189.0")
        cmd = self._cmd(tmp_path)
        flags = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--allowed-host"]
        assert flags == ["board.example.com", "other.example"]

    @pytest.mark.parametrize("ver", ["10.188.0", None, "garbage"])
    def test_not_passed_to_older_or_unknown_cli(self, tmp_path, monkeypatch, ver):
        monkeypatch.setattr(instances, "cli_version", lambda _b: ver)
        assert "--allowed-host" not in self._cmd(tmp_path)

    def test_an_empty_list_passes_no_flag(self, tmp_path, monkeypatch):
        monkeypatch.setattr(instances, "cli_version", lambda _b: "10.189.0")
        cmd = instances.build_spawn_cmd(
            _cfg(tmp_path), Post("p1", "t"), port=1, token="x"
        )
        assert "--allowed-host" not in cmd


class TestSpawnEnvironment:
    """흐름의 방은 보드가 띄울 때 환경에 흐름 이름·역할·건 번호와 `forge` 폴더를 받는다."""

    @staticmethod
    def _spawn_env(tmp_path, monkeypatch, post: Post):
        captured = {}

        class _FakePopen:
            def __init__(self, cmd, **kw):
                captured.update(kw)
                self.pid = 4321

        monkeypatch.setattr(instances.subprocess, "Popen", _FakePopen)
        # 명령줄은 이 시험의 관심이 아니다 — agent-cli 를 부르지 않게 고정한다
        monkeypatch.setattr(instances, "build_spawn_cmd", lambda *a, **k: ["agent-cli"])
        instances.spawn(_cfg(tmp_path), post, port=50001, token="x")
        return captured.get("env")

    def test_a_plain_room_inherits_the_board_environment(self, tmp_path, monkeypatch):
        assert self._spawn_env(tmp_path, monkeypatch, Post("p1", "t")) is None

    def test_a_draft_room_gets_its_draft_and_the_same_forge(
        self, tmp_path, monkeypatch
    ):
        """흐름을 만드는 방 — 작업 폴더에 draft/steps.json 이 있으면 초안 폴더와, 흐름의 방과 같은 `forge`."""
        cfg = _cfg(tmp_path)
        draft = cfg.workspace_for("p1") / "draft"
        draft.mkdir(parents=True)
        (draft / "steps.json").write_text("{}")
        env = self._spawn_env(tmp_path, monkeypatch, Post("p1", "t"))
        assert env["FORGE_DRAFT"] == str(draft)
        assert env["PATH"].split(os.pathsep)[0] == str(cfg.flow_bin)
        assert "FORGE_FLOW" not in env and (cfg.flow_bin / "forge").is_file()

    def test_a_flow_room_gets_its_flow_role_case_and_forge(self, tmp_path, monkeypatch):
        flow = {"name": "agent-cli", "role": "reviewer", "case": 3}
        env = self._spawn_env(tmp_path, monkeypatch, Post("p1", "t", flow=flow))
        cfg = _cfg(tmp_path)
        assert env["FORGE_FLOW"] == "agent-cli"
        assert env["FORGE_ROLE"] == "reviewer"
        assert env["FORGE_CASE"] == "3"
        assert env["AGENT_BOARD_FLOWS"] == str(cfg.flows_root)
        assert env["PATH"].split(os.pathsep)[0] == str(cfg.flow_bin)
        assert sorted(p.name for p in cfg.flow_bin.iterdir()) == ["forge"]
        forge = cfg.flow_bin / "forge"
        assert os.access(forge, os.X_OK)
        assert f'"{sys.executable}" -m agent_board.flow "$@"' in forge.read_text()
