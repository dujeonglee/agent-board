"""흐름 고치기 (v1.61.0, 실험 기능) — 멈춘 흐름의 ``flow.json`` 을 그 자리에서 고친다.

규칙 하나: **흐름은 멈춰 있을 때만 고칠 수 있고, 저장은 그 흐름의 모든 방을 새 정의에 맞춘다.**

- 고칠 수 있는 것: 모델 단계의 ``models``(줄마다 서버·모델·사고·관점, 줄을 더하고 뺄 수 있다)·``ends``·``rounds``·``prompt`` 와 흐름의
  ``rules``·``auditor``·``at_once``·``wiki``·``tidy``·``goal``. 단계의 수·순서·``name``·``by``·``to`` 와 흐름의 ``name`` 은 받은 정의에서 지금 것과 다르면 거절한다(화면에 칸이 없어도 여기서 지킨다).
  저장하는 것은 지금의 정의에 고칠 수 있는 칸만 옮긴 것이다 — 그 밖의 열쇠는 그대로 남는다.
- 판정: 멈춰 있나(배차 스위치 ``state/started`` 가 없나 — 엔진의 ``view`` 가 보는 같은 파일) → 구조 → 정의의 판정
  (``definition.problem``) → 건이 있는 단계의 모델 수와 끝내는 법이 그대로인가 → 모델 단계마다 서버·모델이 실제로 있나(방을 만들 때의 판정 ``model_problem`` — 부르는 쪽이 넘긴다)
  → 목표의 폴더와 브랜치를 쓸 수 있나(``folders.goal_problem``).
- 맞추기(보드가 한다 — 글의 저장값과 방을 내리는 일이 보드의 것이다): 방마다 ``STEP.md`` 를 그 참가자의 지금 글
  (``flow step-text``)로 다시 쓰고, 글에 저장된 서버·모델·사고·꺼 둔 도구·wiki 가 새 정의의 값과 다르면(:func:`differs`) 방을 내린 뒤
  저장값을 바꾼다. 옛 정의와 새 정의를 견주지 않는다 — 무엇이 바뀌었나를 기억하지 않는다. 줄이 빠져 참가자가 없어진 방은
  Start 뒤의 바퀴가 닫힌 건의 방과 함께 지운다.

보드는 엔진 모듈(``agent_board.flow.flow`` — import 하는 순간 흐름을 읽는다)을 import 하지 않는다. 단계의 글과 건의 자리는
엔진을 하위 프로세스로 불러 받는다(흐름 인스턴스의 ``dispatch.command`` 와 같은 명령).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from agent_board import folders, knobs_spec, osdep
from agent_board.config import Config
from agent_board.flow.definition import (
    AUDITOR,
    FLOW_FILE,
    GOAL,
    HERE,
    MODEL,
    TOOLS_OFF,
    WIKI,
    limit,
    problem,
    tools_off,
)
from agent_board.flow_env import CASE_ENV, ENTRANT_ENV, FLOWS_ENV, NAME_ENV, STEP_ENV

# 모델 단계에서 고칠 수 있는 칸
EDITABLE = (
    "models",
    "ends",
    "rounds",
    TOOLS_OFF,
    "prompt",
)
RUNNING = "The flow is running. Stop it to save these changes."
FIXED = (
    "Only the models (server, model, thinking, angle), how several models end, the tools "
    "that are off, prompts, rules, the auditor, the rooms at once, the wiki and the goal can change here. "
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
                mine.pop(k, None)
                if k in theirs:
                    mine[k] = theirs[k]
    if "rules" in new or "rules" in out:
        out["rules"] = new.get("rules", "")
    for k in HERE:
        out.pop(k, None)
        if k in new:
            out[k] = new[k]
    return out


def _same_party_where_a_task_is(
    config: Config, name: str, current: dict, flow: dict
) -> None:
    """건이 있는 단계의 모델 수와 끝내는 법은 바꿀 수 없다 — 참가자의 이름은 자리 순서이고, 그 방문에 이미 낸 것은 그 이름과
    그 바퀴로 읽힌다(바꾸면 낸 것의 주인이나 때가 바뀌거나, 모두 낸 채로 건이 멈춘다)."""
    changed = []
    for n, (was, now) in enumerate(
        zip(current["steps"], flow["steps"], strict=True), 1
    ):
        if len(was.get("models", [])) != len(now.get("models", [])):
            changed.append((n, now["name"], "Add or remove models"))
        elif (was.get("ends"), limit(was)) != (now.get("ends"), limit(now)):
            changed.append((n, now["name"], "Change how it ends"))
    if not changed:
        return
    cases = {
        s["name"]: s["cases"]
        for s in json.loads(_engine(config, name, "view"))["steps"]
    }
    for n, step, what in changed:
        if cases[step]:
            raise ModifyProblem(
                f"Step {n} ({step}): task #{cases[step][0]['n']} is at this step. "
                f"{what} when it has moved on."
            )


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
    current = load(config, name)
    flow = merged(current, new)
    why = problem(flow)
    if why:
        raise ModifyProblem(why)
    _same_party_where_a_task_is(config, name, current, flow)
    for n, s in enumerate(flow["steps"], 1):
        if s["by"] == MODEL:
            for m in s["models"]:
                said = model_message(m["endpoint"], m["model"])
                if said:
                    raise ModifyProblem(f"Step {n} ({s['name']}): {said}")
            if tools_off(s):  # 없는 도구면 방이 뜨지 못한다 — 방을 만들 때와 같은 판정
                try:
                    knobs_spec.validate(
                        knobs_spec.load(config.agent_cli_bin), {TOOLS_OFF: tools_off(s)}
                    )
                except ValueError as e:
                    raise ModifyProblem(f"Step {n} ({s['name']}): {e}") from None
    if AUDITOR in flow:
        said = model_message(flow[AUDITOR]["endpoint"], flow[AUDITOR]["model"])
        if said:
            raise ModifyProblem(f"Auditor: {said}")
    if GOAL in flow:
        said = model_message(flow[GOAL]["endpoint"], flow[GOAL]["model"])
        if said:
            raise ModifyProblem(f"Goal: {said}")
        said = folders.goal_problem(config, flow)
        if said:
            raise ModifyProblem(said)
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


def settings(flow: dict, step: dict, line: dict) -> tuple[str, dict]:
    """방이 쓸 (서버, 노브들) — 방을 만들 때(``dispatch.make_room``)와 같은 값(사고가 비면 ``off``, wiki 가 없으면 ``""`` —
    뺀 wiki 가 방에 남지 않게 적는다)."""
    knobs = {
        "model": line["model"],
        "thinking": line.get("thinking") or "off",
        TOOLS_OFF: tools_off(step),
        WIKI: flow.get(WIKI, ""),
    }
    return line["endpoint"], knobs


def differs(endpoint: str, knobs: dict, flow: dict, step: dict, line: dict) -> bool:
    """글에 저장된 값이 그 방의 :func:`settings` 와 다른가 — 다르면 그 방은 내려가고 새 값으로 다시 뜬다.
    꺼 둔 도구는 순서를 보지 않는다(방의 칩으로 끄고 켠 순서일 수 있다)."""

    def parts(where: str, k: dict) -> tuple:
        off = k.get(TOOLS_OFF) or ""
        thinking, wiki = k.get("thinking") or "off", k.get(WIKI) or ""
        return where, k.get("model"), thinking, set(off.split(",")), wiki

    return parts(endpoint, knobs) != parts(*settings(flow, step, line))


def step_text(
    config: Config, name: str, step: str, entrant: str, case: int | None = None
) -> str:
    """그 건의, 참가자의 방이 읽는 ``STEP.md`` — 엔진의 ``flow step-text``. 못 하면 :class:`ModifyProblem`."""
    return _engine(config, name, "step-text", step=step, entrant=entrant, case=case)


def _engine(
    config: Config,
    name: str,
    command: str,
    step: str = "",
    entrant: str = "",
    case: int | None = None,
) -> str:
    """엔진의 읽기 명령 하나를 흐름의 폴더에서 부른다 → 그 출력. 거절하면 그 문장으로 :class:`ModifyProblem`."""
    out = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", command],
        env={
            **os.environ,
            FLOWS_ENV: str(config.flows_root),
            NAME_ENV: name,
            STEP_ENV: step,
            ENTRANT_ENV: entrant,
            CASE_ENV: "" if case is None else str(case),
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
