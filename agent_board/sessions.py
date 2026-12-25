"""Derived views over an agent-cli session's on-disk files (DESIGN §7).

agent-cli is not modified, so the board reads its session files directly — this
is the INTEGRATION CONTRACT (couples to agent-cli's on-disk format; bump
carefully across agent-cli versions):

- ``last_query_record`` ← ``history.jsonl`` last ``{role:user, kind:query}`` record.
- ``live_state``  ← ``web.json`` presence + pid alive + ``status.json`` sidecar
                    (agent-cli >= 4.27.0), falling back to ``/api/health``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from agent_board import instances


def _session_dir(workspace: Path, session_id: str) -> Path:
    return Path(workspace) / ".agent-cli" / "sessions" / session_id


# 기록을 끝에서부터 읽는 단위 (last_query_record).
_BLOCK = 64 * 1024


def _lines_from_end(f: BinaryIO) -> Iterator[bytes]:
    """파일의 줄을 마지막 줄부터 — 받는 쪽이 멈추면 그 앞은 읽지 않는다."""
    pos = f.seek(0, os.SEEK_END)
    pieces: list[bytes] = []  # 블록 경계를 넘는 줄의 조각, 뒤 조각부터
    while pos > 0:
        size = min(_BLOCK, pos)
        pos -= size
        f.seek(pos)
        first, *rest = f.read(size).split(b"\n")
        if rest:
            pieces.append(rest.pop())
            yield b"".join(reversed(pieces))
            yield from reversed(rest)
            pieces = []
        pieces.append(first)
    yield b"".join(reversed(pieces))


def last_query_record(workspace: Path, session_id: str | None) -> dict | None:
    """The most recent user query as ``{"text", "ts"}`` (ISO timestamp), or None.

    Reads history.jsonl backwards in blocks and stops at the last query, so what
    lies before it is never read. One read serves both text and timestamp."""
    if not session_id:
        return None
    path = _session_dir(workspace, session_id) / "history.jsonl"
    try:
        with path.open("rb") as f:
            for raw in _lines_from_end(f):
                # 줄마다 디코드한다 — 블록 경계에서 잘린 글자는 줄로 이어 붙은 뒤다
                for line in reversed(raw.decode("utf-8", "replace").splitlines()):
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if rec.get("role") == "user" and rec.get("kind") == "query":
                        return {
                            "text": rec.get("text") or rec.get("content"),
                            "ts": rec.get("ts"),
                        }
    except OSError:
        return None
    return None


def last_query(workspace: Path, session_id: str | None) -> str | None:
    """The most recent user query text for this session, or None."""
    rec = last_query_record(workspace, session_id)
    return rec["text"] if rec else None


_IDLE = {"status": "idle", "awaiting_input": False, "viewers": 0, "port": None}


def live_state(workspace: Path, session_id: str | None) -> dict:
    """``{"status", "awaiting_input", "viewers", "port"}`` — read from the instance's
    ``status.json`` sidecar (a local file), falling back to ``GET /api/health``:

    - status: ``working`` (main's run is in flight — model, tools, or waiting in place; see ``waiting``)
      / ``running`` (up, idle) / ``idle`` (down),
    - awaiting_input: an ask/confirm prompt is waiting for a reply,
    - viewers: live browser subscribers on the instance (0 when down),
    - port: the instance's loopback port from ``web.json`` (None when down) — flow
      instances talk to the room on it directly (v1.58.1),
    - auditing (v1.35.0, additive): a session-audit run is in flight,
    - knobs (v1.36.0, additive): the session's current knob values.
    - open_items (v1.44.0, additive): the ledger summary
      ``{count, ids, oldest_turns, budget_left}`` (agent-cli >= 10.119.0).
    - stuck (v1.45.0, additive): the main run has gone ``turns`` turns with no
      new result ``{turns, since_turn, asking}`` (agent-cli >= 10.120.0).
    - jobs (v1.46.0, additive): running background jobs
      ``{count, list: [{id, pid, owner, command, started_at}]}`` (agent-cli >= 10.121.0).
    - waiting (v1.49.0, additive): main is waiting in place on an accepted ``wait``
      (``busy`` is true too) — agent-cli >= 10.165.0. Present only when true.

    agent-cli >= 4.27.0 writes ``status.json`` on every change, so the common
    path is a file read (no HTTP). Older instances have no file → fall back to
    ``/api/health`` (same ``{busy, awaiting_input, viewers}`` shape). Missing
    fields degrade gracefully."""
    if not session_id:
        return dict(_IDLE)
    info = instances.read_web_json(workspace, session_id)
    if not info:
        return dict(_IDLE)
    pid, port = info.get("pid"), info.get("port")
    if not (pid and instances.pid_alive(pid) and port):
        return dict(_IDLE)
    # v1.48.0: 방의 서버 이름 (agent-cli ≥10.144.0 web.json `endpoint` — title 옆의 정체 정보).
    # 서버 기록이 없던 옛 글이 처음 뜬 뒤 보드가 배운다. 구버전은 미기록 → 키 생략.
    endpoint = info.get("endpoint")
    # Prefer the local status.json sidecar; fall back to an HTTP health poll for
    # pre-4.27.0 instances that don't write it.
    live = instances.read_status_json(workspace, session_id)
    if live is None:
        live = instances.health_info(port)
    if live is None:
        return dict(_IDLE)
    out = {
        "status": "working" if live.get("busy") else "running",
        "awaiting_input": bool(live.get("awaiting_input")),
        "viewers": int(live.get("viewers") or 0),
        # 방의 loopback 포트(web.json) — 흐름 인스턴스가 방에 직접 말한다. 떠 있을 때만(내려가면 None)
        "port": port,
    }
    if isinstance(endpoint, str) and endpoint:
        out["endpoint"] = endpoint
    # v1.17.0: 상주 에이전트 요약 (agent-cli ≥7.10.0 additive 필드 —
    # 구버전 인스턴스는 미기록 → 키 생략, 프런트가 칩 숨김).
    if isinstance(live.get("agents"), dict):
        out["agents"] = live["agents"]
    # v1.31.0: 📐 문법 제약이 실리는 세션 (agent-cli ≥9.24.0 additive 필드 —
    # status.json 과 /api/health 둘 다 같은 키). 구버전은 미기록 → 키 생략.
    if isinstance(live.get("grammar"), bool):
        out["grammar"] = live["grammar"]
    # v1.35.0: 🔎 세션 감사 런 진행 중 (agent-cli ≥10.42.0 additive 필드 —
    # status.json 과 /api/health 둘 다 같은 키). 구버전은 미기록 → 키 생략.
    if isinstance(live.get("auditing"), bool):
        out["auditing"] = live["auditing"]
    # v1.36.0: 세션 노브의 현재 값 (agent-cli ≥10.46.0 additive 필드 `knobs`) —
    # 보드가 거울처럼 기록해 다음 spawn 에 돌려준다. 구버전은 미기록 → 키 생략.
    if isinstance(live.get("knobs"), dict):
        out["knobs"] = live["knobs"]
    # v1.44.0: 📋 열린 항목 장부 요약 (agent-cli ≥10.119.0 additive 필드
    # `open_items` = {count, ids, oldest_turns, budget_left}). 카드 칩의 소스 —
    # 모양이 맞을 때만(count 는 int, ids 는 문자열 목록) 그대로 옮기고, 나머지
    # 키는 있으면 손대지 않는다. 구버전·깨진 값은 키 생략 → 칩 없음.
    oi = live.get("open_items")
    if _open_items_ok(oi):
        out["open_items"] = oi
    # v1.45.0: 🔁 제자리 (agent-cli ≥10.120.0 additive 필드 `stuck` =
    # {turns, since_turn, asking}) — main 런이 새 결과 없이 turns 턴째. 카드
    # 배지의 소스. open_items 와 같은 꼴: 모양이 맞을 때만(turns 는 int) 그대로
    # 옮기고, 구버전·깨진 값은 키 생략 → 배지 없음.
    st = live.get("stuck")
    if _stuck_ok(st):
        out["stuck"] = st
    # v1.46.0: 🧵 돌고 있는 백그라운드 작업 (agent-cli ≥10.121.0 additive 필드
    # `jobs` = {count, list: [{id, pid, owner, command, started_at}]}) — "뷰어 0 인데
    # 안 꺼지는 방" 의 이유. 카드 칩의 소스. 같은 꼴: 모양이 맞을 때만(count int,
    # list 는 dict 목록) 그대로 옮기고, 구버전·깨진 값은 키 생략 → 칩 없음.
    jb = live.get("jobs")
    if _jobs_ok(jb):
        out["jobs"] = jb
    # v1.49.0: main 이 제자리에서 기다리는 중 (agent-cli ≥10.165.0 additive 필드 `waiting` — 참일 때만 실린다).
    # 카드의 "Waiting" 과 "모델 일을 하는 중" 판정의 소스. 구버전·참이 아닌 값은 키 생략 → 종전 판정.
    if live.get("waiting") is True:
        out["waiting"] = True
    return out


def _open_items_ok(oi) -> bool:
    """``open_items`` 의 최소 모양 검사 — dict, ``count`` 는 int(bool 아님),
    ``ids`` 는 문자열 목록."""
    if not isinstance(oi, dict):
        return False
    count, ids = oi.get("count"), oi.get("ids")
    if not isinstance(count, int) or isinstance(count, bool):
        return False
    return isinstance(ids, list) and all(isinstance(i, str) for i in ids)


def _stuck_ok(st) -> bool:
    """``stuck`` 의 최소 모양 검사 — dict, ``turns`` 는 int(bool 아님)."""
    if not isinstance(st, dict):
        return False
    turns = st.get("turns")
    return isinstance(turns, int) and not isinstance(turns, bool)


def _jobs_ok(jb) -> bool:
    """``jobs`` 의 최소 모양 검사 — dict, ``count`` 는 int(bool 아님), ``list`` 는
    dict 목록."""
    if not isinstance(jb, dict):
        return False
    count, items = jb.get("count"), jb.get("list")
    if not isinstance(count, int) or isinstance(count, bool):
        return False
    return isinstance(items, list) and all(isinstance(j, dict) for j in items)


def status(workspace: Path, session_id: str | None) -> str:
    """The 3-state status string (see :func:`live_state`)."""
    return live_state(workspace, session_id)["status"]
