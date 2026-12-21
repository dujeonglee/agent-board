"""흐름 고치기 (v1.61.0, 실험 기능) — 멈춘 흐름의 ``flow.json`` 을 그 자리에서 고친다.

규칙 하나: **흐름은 멈춰 있을 때만 고칠 수 있고, 저장은 그 흐름의 모든 방을 새 정의에 맞춘다.**

- 고칠 수 있는 것: 모델 단계의 ``endpoint``·``model``·``thinking``·``prompt`` 와 흐름의 ``rules``. 단계의 수·순서·
  ``name``·``by``·``to`` 와 흐름의 ``name`` 은 받은 정의에서 지금 것과 다르면 거절한다(화면에 칸이 없어도 여기서 지킨다).
  저장하는 것은 지금의 정의에 고칠 수 있는 칸만 옮긴 것이다 — 그 밖의 열쇠는 그대로 남는다.
- 판정: 멈춰 있나(배차 스위치 ``state/started`` 가 없나 — 엔진의 ``view`` 가 보는 같은 파일) → 구조 → 정의의 판정
  (``definition.problem``) → 모델 단계마다 서버·모델이 실제로 있나(방을 만들 때의 판정 ``model_problem`` — 부르는 쪽이 넘긴다).
- 맞추기(보드가 한다 — 글의 저장값과 방을 내리는 일이 보드의 것이다): 방마다 ``STEP.md`` 를 그 단계의 지금 글
  (``flow step-text``)로 다시 쓰고, 글에 저장된 서버·모델·사고가 그 단계의 값과 다르면(:func:`differs`) 방을 내린 뒤
  저장값을 바꾼다. 옛 정의와 새 정의를 견주지 않는다 — 무엇이 바뀌었나를 기억하지 않는다.

보드는 엔진 모듈(``agent_board.flow.flow`` — import 하는 순간 흐름을 읽는다)을 import 하지 않는다. 단계의 글은 엔진을
하위 프로세스로 불러 받는다(흐름 인스턴스의 ``dispatch.command`` 와 같은 명령).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from agent_board import osdep
from agent_board.config import Config
from agent_board.flow.definition import FLOW_FILE, MODEL, problem
from agent_board.flow_env import CASE_ENV, FLOWS_ENV, NAME_ENV, STEP_ENV

EDITABLE = ("endpoint", "model", "thinking", "prompt")  # 모델 단계에서 고칠 수 있는 칸
RUNNING = "The flow is running. Stop it to save these changes."
FIXED = (
    "Only the servers, models, thinking, prompts and rules can change here. "
    "To change the steps, make a new flow."
)


class ModifyProblem(Exception):
    """저장할 수 없다 — 글은 화면에 보일 한 문장."""


def path(config: Config, name: str) -> Path:
    return config.flows_root / name / FLOW_FILE


def load(config: Config, name: str) -> dict:
    return json.loads(path(config, name).read_text(encoding="utf-8"))


def started(config: Config, name: str) -> bool:
    """배차가 켜져 있나 — 엔진의 ``view`` 가 ``running`` 으로 내는 같은 파일(흐름 화면의 Start·Stop 이 만들고 지운다)."""
    return (config.flows_root / name / "state" / "started").is_file()


def _shape(flow) -> tuple | None:
    """고칠 수 없는 것 — 흐름의 이름과 단계마다 (이름, 누가, 갈 곳). 정의의 모양이 아니면 None."""
    if not isinstance(flow, dict) or not isinstance(flow.get("steps"), list):
        return None
    if not all(isinstance(s, dict) for s in flow["steps"]):
        return None
    return (
        flow.get("name"),
        tuple(
            (s.get("name"), s.get("by"), tuple(s.get("to") or []))
            for s in flow["steps"]
        ),
    )


def merged(current: dict, new) -> dict:
    """지금의 정의에 ``new`` 의 고칠 수 있는 칸만 옮긴 것. 구조가 다르면 :class:`ModifyProblem` (``FIXED``)."""
    if _shape(new) is None or _shape(new) != _shape(current):
        raise ModifyProblem(FIXED)
    out = json.loads(json.dumps(current))
    for mine, theirs in zip(out["steps"], new["steps"], strict=True):
        if mine.get("by") == MODEL:
            for k in EDITABLE:
                if k in theirs:
                    mine[k] = theirs[k]
    if "rules" in new or "rules" in out:
        out["rules"] = new.get("rules", "")
    return out


def check(
    config: Config,
    name: str,
    new,
    model_message: Callable[[str, str], str | None],
) -> dict:
    """저장할 정의(:func:`merged`) — 못 하면 그 한 문장으로 :class:`ModifyProblem`. ``model_message(endpoint, model)`` 은
    방을 만들 때의 판정의 문장(되면 None)."""
    if started(config, name):
        raise ModifyProblem(RUNNING)
    flow = merged(load(config, name), new)
    why = problem(flow)
    if why:
        raise ModifyProblem(why)
    for n, s in enumerate(flow["steps"], 1):
        if s["by"] == MODEL:
            said = model_message(s["endpoint"], s["model"])
            if said:
                raise ModifyProblem(f"Step {n} ({s['name']}): {said}")
    return flow


def save(config: Config, name: str, flow: dict) -> None:
    """통째로 쓴다 — 반쯤 쓴 파일이 읽히지 않게 옆에 쓰고 바꿔 넣는다(초안의 저장과 같은 방식)."""
    target = path(config, name)
    part = target.with_suffix(".part")
    part.write_text(
        json.dumps(flow, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    osdep.replace(part, target)


def settings(step: dict) -> tuple[str, str, str]:
    """방이 쓸 (서버, 모델, 사고) — 엔진의 ``room-settings`` 와 같은 값(사고가 비면 ``off``)."""
    return step["endpoint"], step["model"], step.get("thinking") or "off"


def differs(endpoint: str, knobs: dict, step: dict) -> bool:
    """글에 저장된 서버·모델·사고가 그 단계의 값과 다른가 — 다르면 그 방은 내려가고 새 값으로 다시 뜬다."""
    have = (endpoint, knobs.get("model"), knobs.get("thinking") or "off")
    return have != settings(step)


def step_text(config: Config, name: str, step: str) -> str:
    """단계의 방이 읽는 ``STEP.md`` — 엔진의 ``flow step-text`` 를 흐름의 폴더에서 부른다. 못 하면 :class:`ModifyProblem`."""
    out = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", "step-text"],
        env={
            **os.environ,
            FLOWS_ENV: str(config.flows_root),
            NAME_ENV: name,
            STEP_ENV: step,
            CASE_ENV: "",
        },
        cwd=config.flows_root / name,
        capture_output=True,
        text=True,
        encoding=osdep.TEXT_ENCODING,
        check=False,
    )
    if out.returncode != 0:
        raise ModifyProblem(out.stderr.strip().removeprefix("flow: "))
    return out.stdout
