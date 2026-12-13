"""Runtime configuration.

All paths/knobs the board needs. ``workspace_for(post_id)`` is the single source
of truth for a post's workspace directory — always
``<workspaces_root>/<post_id>``, derived (never user-supplied).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from agent_board.request_origin import ALLOWED_HOSTS_ENV, names_from_env


@dataclass
class Config:
    data_dir: Path  # board.db + runtime state live here
    workspaces_root: Path  # per-post workspaces: <root>/<post_id> (default <home>/ws)
    agent_cli_bin: str = "agent-cli"  # spawn binary
    idle_timeout: int = 300  # --idle-timeout passed to spawned instances
    gateway: str = "board-proxy"  # board-proxy (v1) | caddy
    caddy_admin: str = "http://127.0.0.1:2019"
    # "username:bcrypt-hash" (from `caddy hash-password`). When set with
    # gateway=caddy, the board embeds basic_auth into EACH dynamic /s/<id>
    # route so a proxied instance can never be reached unauthenticated.
    caddy_basic_auth: str = ""
    # agent-cli model registry the board reads to list selectable models.
    # (admin 페이지는 이 파일과 agent_cli_config_json 을 편집한다.)
    models_json: Path = Path.home() / ".agent-cli" / "models.json"
    agent_cli_config_json: Path = Path.home() / ".agent-cli" / "config.json"
    port_min: int = 50000
    port_max: int = 60000
    # 요청의 `Host` 로 받는 이름 — IP 리터럴·localhost·이 컴퓨터의 이름 밖에서 (v1.52.0, request_origin)
    allowed_hosts: tuple[str, ...] = ()
    # 보드 자신의 주소(루프백) — 흐름 인스턴스에 `--board` 로 준다 (v1.53.0). main 이 포트를 고른 뒤 채운다.
    self_url: str = ""

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir).resolve()
        self.workspaces_root = Path(self.workspaces_root).resolve()
        self.models_json = Path(self.models_json)
        self.agent_cli_config_json = Path(self.agent_cli_config_json)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "board.db"

    @property
    def log_file(self) -> Path:
        return self.data_dir / "board.log"

    @property
    def flows_root(self) -> Path:
        """흐름 하나의 데이터 ``<flows_root>/<이름>/`` (v1.51.0, 실험 기능) — 방이 ``ws/<id>/`` 인 것과 같은 규칙."""
        return self.data_dir / "flows"

    @property
    def flow_bin(self) -> Path:
        """흐름의 방이 ``PATH`` 앞에 받는 폴더 — ``forge`` 실행 파일 하나만 든다."""
        return self.data_dir / "flow-bin"

    def workspace_for(self, post_id: str) -> Path:
        """The (derived) workspace directory for a post. Always under
        ``workspaces_root`` — the board owns it, so creation/deletion is safe
        and there is no path-injection surface."""
        return self.workspaces_root / post_id

    @classmethod
    def from_env(cls) -> Config:
        base = Path(os.environ.get("AGENT_BOARD_HOME", "./data")).resolve()
        return cls(
            data_dir=Path(os.environ.get("AGENT_BOARD_DATA", base)),
            workspaces_root=Path(
                # "ws", not "workspaces": every file the agent touches carries
                # this prefix into its context (an action_input path is re-fed
                # each turn and accumulates in the compaction file list), so the
                # 8 characters are worth more than the spelling. Override with
                # AGENT_BOARD_WORKSPACES.
                os.environ.get("AGENT_BOARD_WORKSPACES", base / "ws")
            ),
            agent_cli_bin=os.environ.get("AGENT_BOARD_CLI", "agent-cli"),
            idle_timeout=int(os.environ.get("AGENT_BOARD_IDLE_TIMEOUT", "300")),
            gateway=os.environ.get("AGENT_BOARD_GATEWAY", "board-proxy"),
            caddy_admin=os.environ.get(
                "AGENT_BOARD_CADDY_ADMIN", "http://127.0.0.1:2019"
            ),
            caddy_basic_auth=os.environ.get("AGENT_BOARD_CADDY_BASIC_AUTH", ""),
            models_json=Path(
                os.environ.get(
                    "AGENT_BOARD_MODELS_JSON",
                    Path.home() / ".agent-cli" / "models.json",
                )
            ),
            agent_cli_config_json=Path(
                os.environ.get(
                    "AGENT_BOARD_AGENT_CLI_CONFIG",
                    Path.home() / ".agent-cli" / "config.json",
                )
            ),
            allowed_hosts=names_from_env(os.environ.get(ALLOWED_HOSTS_ENV, "")),
        )
