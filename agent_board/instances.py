"""agent-cli instance lifecycle helpers (DESIGN §5/§6).

The board spawns agent-cli web instances bound to loopback, on a board-chosen
port, and discovers the session_id from the instance's web.json by matching the
spawned process's pid. Liveness = pid alive + /api/health 200.
"""

from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import time
from pathlib import Path

import httpx

from agent_board import knobs_spec
from agent_board.config import Config
from agent_board.flow_env import draft_env, room_env
from agent_board.models import Post

#: 읽은 버전 — bin 경로 → x.y.z. **읽힌 것만** 적는다: 실패는 다음 호출이 다시 읽는다.
_versions: dict[str, str] = {}


def cli_version(agent_cli_bin: str) -> str | None:
    """``<agent_cli_bin> --version`` 의 x.y.z — board 가 방을 spawn 하는
    agent-cli 바이너리 버전. 바이너리 부재/실패/미인식이면 None. 읽힌 버전은
    (bin 경로당) 프로세스 생애 동안 기억한다. 실패는 기억하지 않는다 — 보드가 떠 있는
    동안 agent-cli 를 설치·고치면 재시작 없이 다음 호출에서 읽힌다.
    ``--version`` 은 stdout/stderr 어디로든 나올 수 있어 둘 다 스캔."""
    hit = _versions.get(agent_cli_bin)
    if hit:
        return hit
    try:
        out = subprocess.run(
            [agent_cli_bin, "--version"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"(\d+\.\d+\.\d+)", (out.stdout or "") + (out.stderr or ""))
    if not m:
        return None
    _versions[agent_cli_bin] = m.group(1)
    return m.group(1)


#: 서버별 설정(config.json ``endpoints``·``--endpoint``)을 아는 agent-cli (v1.48.0 짝).
ENDPOINTS_CLI = (10, 144, 0)
#: 요청 출처 규칙과 ``--allowed-host`` 를 아는 agent-cli (v1.52.0 짝).
ALLOWED_HOSTS_CLI = (10, 189, 0)


def cli_at_least(config: Config, version: tuple[int, int, int]) -> bool:
    """spawn 하는 agent-cli 가 ``version`` 이상인가. 버전을 못 읽으면 False — 모르는 옵션은
    typer 가 부트에서 거절해 방이 아예 안 뜬다(넘기지 않는 쪽이 안전)."""
    v = cli_version(config.agent_cli_bin)
    if not v:
        return False
    try:
        return tuple(int(x) for x in v.split(".")[:3]) >= version
    except ValueError:
        return False


def _supports_title(config: Config) -> bool:
    """agent-cli 가 ``--title`` 을 아는가 (≥ 10.71.0)."""
    return cli_at_least(config, (10, 71, 0))


def build_spawn_cmd(config: Config, post: Post, *, port: int, token: str) -> list[str]:
    """The ``agent-cli web ...`` argv for this post. ``--resume`` only when the
    session already exists (first open creates a new session)."""
    cmd = [
        config.agent_cli_bin,
        "web",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--token",
        token,
        "--no-browser",
        "--trust-local",
        "--idle-timeout",
        str(config.idle_timeout),
        "--base-path",
        f"/s/{post.post_id}",
    ]
    # 방 제목 (v1.40.0, agent-cli ≥ 10.71.0 `--title`): 글의 topic — 헤더·브라우저 탭·
    # 배너에 보인다. 제목의 주인은 글이고 spawn 마다 넘기므로 고친 제목은 다음
    # 재시작에 들어온다(떠 있는 방엔 쓰지 않는 거울 규칙). 구버전 agent-cli 는 모르는
    # 옵션에 부트 실패하므로 10.71.0 미만이면 넘기지 않는다.
    if post.topic.strip() and _supports_title(config):
        cmd += ["--title", post.topic.strip()]
    # 노브(모델 포함) → 표(`agent-cli knobs --json`)의 플래그 (v1.36.0). agent-cli
    # 가 모델의 정의(provider/url/key)를 자기 레지스트리에서 푼다 — 보드는 값만.
    cmd += knobs_spec.spawn_args(knobs_spec.load(config.agent_cli_bin), post.knobs)
    # 서버 (v1.48.0, agent-cli ≥ 10.144.0 `--endpoint`): 글에 기록된 이름을 spawn 마다 넘긴다 —
    # 방이 기억하는 것은 이름뿐이고 주소·키는 agent-cli 가 config.json 에서 푼다. 기록이 없는
    # 옛 글은 넘기지 않는다(agent-cli 가 세션 기록 → 기본 서버를 쓰고, 보드가 web.json 에서 배운다).
    if post.endpoint and cli_at_least(config, ENDPOINTS_CLI):
        cmd += ["--endpoint", post.endpoint]
    # 허용 이름 (v1.52.0, agent-cli ≥ 10.189.0 `--allowed-host`): 보드와 같은 목록을 방에도 — caddy 게이트웨이는
    # 방의 라우트를 방으로 바로 넘겨 방이 브라우저의 이름(`Host`)을 그대로 본다. 빈 목록이면 넘기지 않는다.
    if config.allowed_hosts and cli_at_least(config, ALLOWED_HOSTS_CLI):
        for name in config.allowed_hosts:
            cmd += ["--allowed-host", name]
    if post.session_id:
        cmd += ["--resume", post.session_id]
    return cmd


def pick_free_port(
    low: int, high: int, *, exclude: frozenset[int] = frozenset()
) -> int:
    """An OS-assigned free port. The range is advisory — we let the OS pick a
    free ephemeral port and just sanity-check it falls in range, retrying.

    ``exclude`` (v1.31.0): ports the caller has handed out but whose instance
    has not bound yet. A bind probe only says "free *now*"; ``agent-cli web``
    takes seconds to reach its bind, and two opens inside that window got the
    same port (the second died with EADDRINUSE). The orchestrator keeps the
    in-flight set and passes it here."""
    for _ in range(50):
        s = socket.socket()
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        finally:
            s.close()
        if low <= port <= high and port not in exclude:
            return port
    # fall back to an explicit scan if the ephemeral range sits outside [low,high]
    for port in range(low, high + 1):
        if port in exclude:
            continue
        s = socket.socket()
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", port))
            return port
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError(f"no free port in [{low}, {high}]")


def pid_alive(pid: int) -> bool:
    """Whether a process with ``pid`` is actually running.

    signal-0 프로브 + **좀비 판정** (v1.18.0): 인스턴스가 크래시/외부
    kill 로 죽으면 부모(board)가 wait 하지 않아 좀비로 잔존하는데,
    ``os.kill(pid, 0)`` 은 좀비도 성공한다 — 그러면 death edge 가 영영
    안 떠 caddy 모드의 죽은 라우트가 502 로 고착된다(board-proxy 는
    lazy revive 라 무증상). 좀비면 죽은 것으로 판정하고, 우리 자식이면
    reap 까지 해 프로세스 테이블에서 치운다."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # exists, owned by someone else
    try:
        out = subprocess.run(
            ["ps", "-p", str(pid), "-o", "stat="],
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        ).stdout.strip()
    except Exception:
        return True  # ps 실패 — 보수적으로 살아있다고 본다
    if out.startswith("Z"):
        try:
            os.waitpid(pid, os.WNOHANG)  # 우리 자식이면 reap (아니면 ECHILD)
        except (ChildProcessError, OSError):
            pass
        return False
    return bool(out)  # 빈 출력 = ps 가 못 찾음 (경계: kill 직후)


def stop_instance(
    workspace: Path, session_id: str | None, *, wait_s: float = 0.0
) -> bool:
    """Terminate a post's running instance (SIGTERM by pid from web.json).
    Returns True if a live instance was signalled. Called BEFORE removing the
    workspace so the instance isn't orphaned with a deleted cwd.

    ``wait_s`` > 0 — SIGTERM 후 프로세스가 **실제로 사라질 때까지** 유한
    대기(폴링), 타임아웃이면 SIGKILL 후 짧게 재대기 (v1.24.0). 삭제 경로의
    좀비-워크스페이스 레이스 봉합: signal-만-보내고-반환하던 종전 동작은
    rmtree 뒤에 죽어가는 인스턴스의 마지막 status 발행이 지워진 경로를
    재생성해, DB 행 없는 고아 디렉토리(내용물=status.json 하나)를 남겼다."""
    if not session_id:
        return False
    info = read_web_json(workspace, session_id)
    if not info:
        return False
    pid = info.get("pid")
    if not (pid and pid_alive(pid)):
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False
    if wait_s > 0 and not _wait_pid_gone(pid, wait_s):
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            return True
        _wait_pid_gone(pid, 2.0)
    return True


def _wait_pid_gone(pid: int, timeout_s: float, step_s: float = 0.1) -> bool:
    """``pid`` 가 사라질 때까지 폴링 — True=소멸, False=타임아웃.
    pid_alive 가 좀비를 죽음으로 판정+reap 하므로 여기서 따로 wait 안 한다."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(step_s)
    return not pid_alive(pid)


def _session_dir(workspace: Path, session_id: str) -> Path:
    return Path(workspace) / ".agent-cli" / "sessions" / session_id


def read_web_json(workspace: Path, session_id: str) -> dict | None:
    """The instance file for a known session, or None if absent/corrupt."""
    p = _session_dir(workspace, session_id) / "web.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def read_status_json(workspace: Path, session_id: str) -> dict | None:
    """The instance's live status sidecar (``{busy, awaiting_input, viewers}``),
    or None if absent/corrupt. agent-cli >= 4.27.0 writes it on every
    viewer/busy/awaiting change, so the board reads a local file instead of
    polling ``GET /api/health`` (older instances have no file → caller falls
    back to health)."""
    p = _session_dir(workspace, session_id) / "status.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None


def discover_session_id_by_pid(workspace: Path, pid: int) -> str | None:
    """After a fresh spawn (new session), find the session_id by matching the
    web.json whose ``pid`` equals the spawned child pid — robust against stale
    web.json files from earlier sessions in the same workspace."""
    base = Path(workspace) / ".agent-cli" / "sessions"
    if not base.is_dir():
        return None
    for wj in base.glob("*/web.json"):
        try:
            info = json.loads(wj.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if info.get("pid") == pid:
            return info.get("session_id")
    return None


def health_info(port: int, *, timeout: float = 1.0) -> dict | None:
    """The instance's /api/health body (``{status, busy}``), or None if it
    doesn't answer 200 on loopback."""
    try:
        # trust_env=False: never route this loopback call through a corporate
        # HTTP proxy (HTTP_PROXY env) — the proxy returns "Access Denied" for
        # 127.0.0.1, which made health checks fail → await_ready timeout → 500.
        r = httpx.get(
            f"http://127.0.0.1:{port}/api/health", timeout=timeout, trust_env=False
        )
        if r.status_code != 200:
            return None
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


def health(port: int, *, timeout: float = 1.0) -> bool:
    """Whether the instance answers /api/health 200 on loopback."""
    return health_info(port, timeout=timeout) is not None


def alive(info: dict) -> bool:
    """An instance is alive iff its pid is running AND it answers health."""
    pid = info.get("pid")
    port = info.get("port")
    return bool(pid and pid_alive(pid) and port and health(port))


def spawn(config: Config, post: Post, *, port: int, token: str) -> subprocess.Popen:
    """Start the agent-cli web instance for this post (cwd = its workspace)."""
    workspace = config.workspace_for(post.post_id)
    workspace.mkdir(parents=True, exist_ok=True)
    cmd = build_spawn_cmd(config, post, port=port, token=token)
    # start_new_session: the instance runs in its own session/process group, so
    # it is independent of the board — it self-reaps on idle (--idle-timeout),
    # survives a board restart (re-attached via web.json), and a board Ctrl+C
    # does not abruptly SIGINT it. Explicit teardown goes through stop_instance.
    #
    # stdin=DEVNULL: spawn NON-interactively. Otherwise the child inherits the
    # board's terminal stdin, agent-cli sees a TTY, and (when a prior session
    # exists in the workspace) it BLOCKS on a "Resume it? [y/N]" prompt — the
    # server never starts, web.json is never written, await_ready times out and
    # /open returns 500. A null stdin makes agent-cli start fresh deterministically.
    #
    # stdout/stderr → a per-workspace log file instead of the board console: the
    # instance's startup banner (UI/Token/Session) would otherwise clutter the
    # board's terminal. Kept on disk so it's still there to debug.
    log_path = workspace / ".agent-cli" / "instance.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    # 흐름의 방(v1.51.0)은 흐름 이름·역할·건 번호와 `forge` 폴더를, 흐름을 만드는 방(작업 폴더에 `draft/steps.json`,
    # v1.57.0)은 초안 폴더와 `forge` 폴더를 환경으로 받는다 — 일반 방은 보드의 환경 그대로.
    env = None
    draft = workspace / "draft"
    if post.flow:
        env = room_env(config.flows_root, config.flow_bin, post.flow)
    elif (draft / "steps.json").is_file():
        env = draft_env(config.flow_bin, draft)
    logf = log_path.open("a", encoding="utf-8")
    try:
        return subprocess.Popen(
            cmd,
            cwd=str(workspace),
            env=env,
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=logf,
            stderr=subprocess.STDOUT,
        )
    finally:
        logf.close()  # the child has its own dup of the fd; the parent's isn't needed


def last_log_lines(workspace: Path, n: int = 3) -> str:
    """``instance.log`` 의 마지막 ``n`` 개 비어 있지 않은 줄 (없으면 "").

    준비 대기가 실패했을 때 사유를 사용자에게 올리기 위한 것 — agent-cli 의
    부트 fail-fast(방언 미설정, unknown 모델 등)는 한두 줄을 찍고 Exit 2 한다.
    로그는 재실행마다 이어 쓰므로 꼬리가 곧 마지막 실행이다."""
    log_path = workspace / ".agent-cli" / "instance.log"
    try:
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    tail = [ln.strip() for ln in lines if ln.strip()][-n:]
    return " | ".join(tail)


def await_ready(
    workspace: Path, pid: int, port: int, *, timeout: float = 20.0
) -> str | None:
    """Poll until the instance is ready, returning its session_id (discovered
    by pid). None on timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        sid = discover_session_id_by_pid(workspace, pid)
        if sid and health(port):
            return sid
        time.sleep(0.25)
    return None
