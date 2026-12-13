"""요청 출처 규칙 (v1.52.0) — 보드 앱 전체(방 프록시 `/s/…` 포함)와 흐름 화면이 함께 쓰는 판정 하나.

다른 사이트가 브라우저에게 시킬 수 있는 요청을 막는다. agent-cli 방 서버의 규칙(`agent_cli/web/server.py`
`_origin_refusal`)과 같은 둘이다.

1. **주소 이름**: `Host` 의 호스트 부분이 IP 주소 리터럴이거나, `localhost`·이 컴퓨터의 이름(과 그 `.local` 꼴)·
   `AGENT_BOARD_ALLOWED_HOSTS`(쉼표로 나눔)에 적은 이름이어야 한다. 모든 메서드·모든 경로. DNS rebinding 은
   공격자의 도메인 이름을 반드시 거친다 — IP 리터럴로는 그럴 수 없다.
2. **출처**: 상태를 바꾸는 메서드(GET·HEAD·OPTIONS 밖)에 `Origin` 이 붙어 있으면 그 `host:port` 가 `Host` 와
   같아야 한다. `Origin: null` 은 다르다. `Origin` 이 없는 요청(curl·스크립트·흐름 배차)은 받는다.

보드의 모듈과 흐름 엔진이 함께 import 한다 — 표준 라이브러리만 쓴다(엔진은 3.11+, 보드는 3.10).
"""

from __future__ import annotations

import ipaddress
import socket

ALLOWED_HOSTS_ENV = "AGENT_BOARD_ALLOWED_HOSTS"
#: 상태를 바꾸지 않는 메서드 — 출처 규칙(``Origin``)을 보지 않는다.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def names_from_env(value: str) -> tuple[str, ...]:
    """`AGENT_BOARD_ALLOWED_HOSTS` 의 값 — 쉼표로 나눈 이름들(빈 칸은 버린다)."""
    return tuple(n.strip() for n in value.split(",") if n.strip())


def allowed_hosts(names: tuple[str, ...]) -> frozenset[str]:
    """IP 리터럴 밖에서 받는 이름 — `localhost`, 이 컴퓨터의 이름과 그 `.local` 꼴, 설정의 이름. 소문자."""
    machine = socket.gethostname().lower()
    return frozenset(
        {"localhost", machine, f"{machine}.local"} | {n.lower() for n in names}
    )


def host_name(host: str) -> str:
    """`Host` 값의 호스트 부분 — 포트를 떼고 IPv6 의 대괄호를 벗긴다."""
    if host.startswith("["):
        return host[1:].partition("]")[0]
    return host.rpartition(":")[0] if ":" in host else host


def refusal(
    method: str, host: str | None, origin: str | None, allowed: frozenset[str]
) -> str | None:
    """요청 출처 규칙 둘 — 어긋나면 거절 문장(영어 한 문장), 맞으면 None."""
    host = (host or "").lower()
    name = host_name(host)
    try:
        ipaddress.ip_address(name)
    except ValueError:
        if name not in allowed:
            return (
                f"Host name '{name}' is not allowed; set "
                f"{ALLOWED_HOSTS_ENV}={name} to accept it."
            )
    if method in SAFE_METHODS or origin is None:
        return None
    if origin.lower().partition("://")[2] != host:
        return f"Origin '{origin}' does not match the host '{host}' of this request."
    return None
