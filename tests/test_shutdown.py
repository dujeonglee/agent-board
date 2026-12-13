"""보드 프로세스의 종료 — SIGTERM 을 받은 보드가 열린 연결(브라우저 탭의 `/api/events`) 때문에
끝나지 않으면, 옛 프로세스가 data_dir 잠금을 쥔 채 남아 새 보드가 "already running" 으로 거절된다.

진짜 보드를 하위 프로세스로 띄운다(임시 AGENT_BOARD_HOME·빈 포트). 시간은 리눅스 CI 를 생각해 넉넉히
잡고, 띄운 PID 는 언제나 finally 에서 거둔다."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from agent_board.app import SHUTDOWN_GRACE_S

pytestmark = pytest.mark.skipif(os.name != "posix", reason="SIGTERM to a child process")

BOOT_S = 30  # 보드가 답할 때까지 기다리는 상한
MARGIN_S = 10  # 상한 뒤 프로세스가 실제로 끝나기까지의 여유(느린 CI)


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _start_board(home: Path) -> tuple[subprocess.Popen, int]:
    port = _free_port()
    env = {
        **os.environ,
        # 설치된 agent_board 가 아니라 시험하는 이 트리를 띄운다
        "PYTHONPATH": str(Path(__file__).resolve().parent.parent),
        "AGENT_BOARD_HOME": str(home),
        "AGENT_BOARD_PORT": str(port),
        "AGENT_BOARD_HOST": "127.0.0.1",
    }
    log = (home / "board.out").open("w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "agent_board.app"],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    log.close()
    deadline = time.monotonic() + BOOT_S
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.fail(f"board exited at boot:\n{(home / 'board.out').read_text()}")
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/api/version", timeout=2
            ):
                return proc, port
        except OSError:
            time.sleep(0.2)
    proc.kill()
    proc.wait(timeout=10)
    pytest.fail(
        f"board did not answer within {BOOT_S}s:\n{(home / 'board.out').read_text()}"
    )


def _hold_events(port: int) -> socket.socket:
    """`/api/events` 를 열어 두는 클라이언트 — 스트림의 첫 줄을 받을 때까지 기다린다."""
    sock = socket.create_connection(("127.0.0.1", port), timeout=10)
    sock.sendall(b"GET /api/events HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
    got = b""
    while b": connected" not in got:
        chunk = sock.recv(4096)
        if not chunk:
            raise AssertionError(f"stream closed before it started: {got!r}")
        got += chunk
    return sock


def _reap(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=10)


def test_sigterm_exits_within_the_grace_despite_an_open_event_stream(
    tmp_path: Path,
) -> None:
    proc, port = _start_board(tmp_path)
    sock = None
    try:
        sock = _hold_events(port)
        sent = time.monotonic()
        proc.send_signal(signal.SIGTERM)
        proc.wait(
            timeout=SHUTDOWN_GRACE_S + MARGIN_S
        )  # 클라이언트가 붙어 있어도 끝난다
        assert time.monotonic() - sent < SHUTDOWN_GRACE_S + MARGIN_S
    finally:
        if sock is not None:
            sock.close()
        _reap(proc)


def test_sigterm_without_clients_exits_promptly(tmp_path: Path) -> None:
    proc, _port = _start_board(tmp_path)
    try:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=MARGIN_S)
    finally:
        _reap(proc)
