"""흐름의 거울 (v1.53.0, 실험 기능) — 보드는 방을 비추듯 흐름을 비춘다.

- **흐름의 목록 = 폴더**: 이름 규칙에 맞는 ``<data_dir>/flows/<이름>/`` 에 ``flow.json`` 이 있으면 흐름이다(v1.58.0) —
  그래서 ``.draft``·``.trash`` 는 저절로 빠진다. 보드는 흐름을 저장하지 않는다.
- **인스턴스**: 흐름마다 ``python -m agent_board.flow serve <이름> --port N --board URL --base-path /f/<이름>``.
  방처럼 별도 세션의 프로세스라 보드가 내려가도 계속 돈다. 인스턴스가 흐름 폴더에 쓰는 ``serve.json``
  ``{pid, port}`` 이 방의 ``web.json`` 자리다 — 보드가 다시 뜨면 살아 있는 것을 그대로 잇는다.
  포트는 방과 같은 함수(:func:`instances.pick_free_port`)로, 살아 있음은 같은 함수(:func:`instances.pid_alive`)로
  본다. 죽은 인스턴스는 보드가 뜰 때, ``/f/<이름>/…`` 요청이 올 때, 목록을 그릴 때 다시 띄운다 — 한 흐름에
  둘이 동시에 뜨지 않게 흐름마다 잠금 하나.
- **목록의 한 줄**(``GET /api/flows``): 인스턴스의 ``/api/state`` 를 읽어 만든다(저장하지 않는다).

보드는 엔진 모듈(``agent_board.flow.flow`` — import 하는 순간 흐름을 읽는다)을 import 하지 않는다. 흐름의 정의
판정은 부수효과 없는 :mod:`agent_board.flow.definition` 을 함께 쓴다.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

from agent_board import instances, osdep
from agent_board.config import Config
from agent_board.flow.definition import FLOW_FILE
from agent_board.flow_env import CLI_ENV, FLOWS_ENV, NAME
from agent_board.router import proxy_client

READY_S = 20.0  # 띄운 인스턴스가 serve.json 을 쓰고 답하기까지 기다리는 상한


def _last_line(log: Path) -> str:
    try:
        lines = [
            x.strip()
            for x in log.read_text(
                encoding=osdep.TEXT_ENCODING, errors="replace"
            ).splitlines()
            if x.strip()
        ]
    except OSError:
        lines = []
    return lines[-1] if lines else "see serve.log"


def trash_place(flows_root: Path, name: str) -> Path:
    """지운 것이 갈 자리 ``<flows_root>/.trash/<이름>-<날짜시각>`` — 흐름의 폴더와 내 프리셋 파일이 같은 규칙으로 간다."""
    trash = flows_root / ".trash"
    trash.mkdir(exist_ok=True)
    return trash / f"{name}-{datetime.now().astimezone():%Y%m%d-%H%M%S}"


class FlowProblem(Exception):
    """인스턴스를 띄우거나 잇지 못했다 — 글은 목록의 줄에 보이는 한 문장."""


class Flows:
    def __init__(self, config: Config):
        self.config = config
        self._locks: dict[str, asyncio.Lock] = {}
        # 방의 프록시와 같은 클라이언트 — 흐름 화면에는 스트림이 없지만 길은 같다(router.proxy_to)
        self.client = proxy_client()

    # ── 폴더 ──
    def names(self) -> list[str]:
        root = self.config.flows_root
        if not root.is_dir():
            return []
        return sorted(
            d.name
            for d in root.iterdir()
            if NAME.fullmatch(d.name) and (d / FLOW_FILE).is_file()
        )

    def folder(self, name: str) -> Path:
        return self.config.flows_root / name

    # ── 인스턴스 ──
    def running(self, name: str) -> dict | None:
        """살아 있는 인스턴스의 ``{pid, port}`` — serve.json 의 pid 가 살아 있으면. 아니면 None."""
        try:
            info = json.loads(
                (self.folder(name) / "serve.json").read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            return None
        pid, port = info.get("pid"), info.get("port")
        if not (pid and port and instances.pid_alive(pid)):
            return None
        return {"pid": pid, "port": port}

    def spawn(self, name: str) -> dict:
        """인스턴스를 띄우고 serve.json 을 쓸 때까지 기다린다 → ``{pid, port}``. 못 하면 :class:`FlowProblem`."""
        if not self.config.self_url:
            raise FlowProblem(
                "The board does not know its own address to give the flow."
            )
        folder = self.folder(name)
        port = instances.pick_free_port(self.config.port_min, self.config.port_max)
        cmd = [sys.executable, "-m", "agent_board.flow", "serve", name]
        cmd += ["--port", str(port), "--board", self.config.self_url]
        cmd += ["--base-path", f"/f/{name}"]
        with (folder / "serve.log").open("a", encoding="utf-8", newline="\n") as log:
            proc = subprocess.Popen(
                cmd,
                cwd=folder,
                env={
                    **os.environ,
                    FLOWS_ENV: str(self.config.flows_root),
                    CLI_ENV: self.config.agent_cli_bin,
                },
                # 방처럼 자기 세션 — 보드가 내려가도(Ctrl+C 포함) 계속 돈다
                **osdep.group_popen_kwargs(),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        deadline = time.monotonic() + READY_S
        while time.monotonic() < deadline:
            got = self.running(name)
            if got and osdep.spawned(proc.pid, got["pid"]):
                return got
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        if proc.poll() is None:
            proc.terminate()
        raise FlowProblem(
            f"The flow instance did not start: {_last_line(folder / 'serve.log')}"
        )

    async def ensure(self, name: str) -> dict:
        """살아 있는 인스턴스를 잇거나, 없으면 띄운다 → ``{pid, port}``. 흐름마다 한 번에 하나만 띄운다."""
        async with self._locks.setdefault(name, asyncio.Lock()):
            got = self.running(name)
            if got is not None:
                return got
            return await asyncio.get_running_loop().run_in_executor(
                None, self.spawn, name
            )

    async def ensure_all(self) -> None:
        """보드가 뜰 때 — 흐름마다 잇거나 띄운다. 못 한 것은 목록의 줄이 말한다."""
        for name in self.names():
            try:
                await self.ensure(name)
            except FlowProblem:
                continue

    # ── 목록의 한 줄 ──
    async def row(self, name: str) -> dict:
        row = {"name": name, "url": f"/f/{name}/"}
        try:
            got = await self.ensure(name)
        except FlowProblem as e:
            return {**row, "problem": str(e)}
        try:
            r = await self.client.get(f"http://127.0.0.1:{got['port']}/api/state")
        except httpx.HTTPError:
            return {**row, "problem": "The flow instance is not answering."}
        try:
            state = r.json()
        except ValueError:
            state = {}
        if r.status_code != 200:
            why = state.get("error") or f"HTTP {r.status_code}"
            return {**row, "problem": f"The flow instance answered: {why}"}
        return {
            **row,
            "problem": None,
            "running": state["running"],
            "sentence": state["sentence"],
            "open": state["open"],
            "need_you": state["need_you"],
            "steps": [s["name"] for s in state["steps"]],
        }

    async def rows(self) -> list[dict]:
        return [await self.row(name) for name in self.names()]

    # ── 지우기 (v1.56.0) — Stop → 인스턴스 종료 → (방은 부르는 쪽이 지운다) → 폴더를 .trash 로 ──
    async def end(self, name: str) -> None:
        """흐름을 멈추고(일하던 방의 턴까지 — 흐름 화면의 Stop 과 같은 요청) 인스턴스를 끝낸다."""
        got = self.running(name)
        if got is None:
            return
        try:
            await self.client.post(f"http://127.0.0.1:{got['port']}/stop")
        except httpx.HTTPError:
            pass  # 답하지 않아도 아래에서 끝낸다
        try:
            osdep.terminate(got["pid"])
        except ProcessLookupError:
            return
        deadline = time.monotonic() + READY_S
        while instances.pid_alive(got["pid"]) and time.monotonic() < deadline:
            await asyncio.sleep(0.1)

    def to_trash(self, name: str) -> Path:
        """흐름의 폴더를 ``flows/.trash/<이름>-<날짜시각>/`` 로 옮긴다 — 장부·공용 폴더가 그 안에 남아 되옮기면 돌아온다."""
        dest = trash_place(self.config.flows_root, name)
        osdep.replace(self.folder(name), dest)
        return dest

    async def aclose(self) -> None:
        await self.client.aclose()
