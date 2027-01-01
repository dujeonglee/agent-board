"""writer — 사람이 적은 글로 모델이 다 쓴 글을 쓴다.

- 써 주기(:func:`write`, `POST /api/write-text`): 한두 줄로 적은 글을 다 쓴 글로 바꾼다. 모델 단계의 프롬프트와 흐름의 목표, 새 흐름 화면과
  Modify 화면이 이 길 하나를 쓴다. 고치는 중인 정의를 통째로 받는다.
- 흐름 쓰기(:func:`write_flow`, `POST /api/write-flow`): 흐름이 할 일을 적은 글로 단계들을 짜거나, 맞는 프리셋을 고른다 — 초안의 시작값이다.

아무것도 저장하지 않는다 — 화면이 칸이나 초안에 넣고 보통의 저장으로 저장한다. 묻는 법은 옆 실행
(:func:`agent_board.side_run.run`) 하나다: 읽을 것은 주지 않고, 모델이 쓴 파일 하나가 답이다.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from string import Template

from agent_board import json_file, presets, side_run
from agent_board.config import Config
from agent_board.flow.definition import (
    GOAL,
    HUMAN,
    MODEL,
    NEW_STEP_OFF,
    TOOLS_OFF,
    WIKI,
    closes,
    destinations,
    preset_problem,
)

HERE = Path(__file__).resolve().parent / "flow"
STEP_QUERY, GOAL_QUERY = HERE / "write_prompt.md", HERE / "write_goal.md"
FLOW_QUERY = HERE / "write_flow.md"
WRITE_S = 300  # 한 번의 시간 상한
# 파일을 쓰는 턴과 끝내는 턴 — 산문만 쓴 턴은 런을 끝내지 않아 여유를 둔다
WRITE_TURNS = 5
# 흐름의 첫 답이 판정에 걸렸을 때 같은 질의 끝에 붙이는 글
AGAIN = (
    "\nYour last answer was refused: {why}\nIt was:\n{answer}\n"
    "Write the whole object again with that put right."
)


class WriterProblem(Exception):
    """써 줄 수 없다 — 글은 화면에 보일 한 문장."""


def _steps(steps: list[dict]) -> str:
    """단계마다 한 줄 — 이름, 누가, 갈 곳."""

    def line(n: int, s: dict) -> str:
        who = "a person" if s.get("by") == HUMAN else "a model"
        to = ", ".join(destinations(steps, n)) or "nothing (the task ends here)"
        if closes(steps, n):
            to = f"{to}, or closes it" if s.get("to") else "nothing: it closes the task"
        return f"{n + 1}. {s.get('name') or '(unnamed)'}, done by {who}, sends the task to {to}"

    return "\n".join(line(n, s) for n, s in enumerate(steps))


def step_query(flow: dict, i: int) -> str:
    """단계 i 의 프롬프트를 쓰게 하는 질의 — 패키지의 글(`write_prompt.md`)을 이 흐름으로 채운다."""
    steps = flow["steps"]
    step = steps[i]
    places = destinations(steps, i)
    goes_to = ", ".join(places) or "nothing"
    if closes(steps, i):
        send = "`flow accept FILE` closes the task."
        criteria = ""
        goes_to = "nothing: it closes the task"
        if places:
            back = "flow send <step> FILE" if len(places) > 1 else "flow send FILE"
            goes_to = f"{', '.join(places)}, or closes it"
            send += f" `{back}` sends it back to: {', '.join(places)}."
            criteria = (
                "- when to close the task, and when to send it back to: "
                f"{', '.join(places)}."
            )
    elif len(places) > 1:
        send = f"`flow send <step> FILE`, where <step> is one of: {', '.join(places)}."
        criteria = (
            "- for each place it can send the task to, when to send it there: "
            + ", ".join(places)
            + "."
        )
    else:
        send = "`flow send FILE` sends the task on."
        criteria = ""
    return Template(STEP_QUERY.read_text(encoding="utf-8")).substitute(
        flow=flow.get("name") or "(unnamed)",
        steps=_steps(steps),
        rules=str(flow.get("rules") or "").strip() or "(none)",
        step=step.get("name") or f"step {i + 1}",
        places=goes_to,
        text=str(step.get("prompt") or "").strip(),
        send=send,
        criteria=criteria,
    )


def goal_query(flow: dict) -> str:
    """목표를 쓰게 하는 질의 — 패키지의 글(`write_goal.md`)을 이 흐름으로 채운다."""
    goal = flow[GOAL]
    folder = goal.get("folder")
    return Template(GOAL_QUERY.read_text(encoding="utf-8")).substitute(
        flow=flow.get("name") or "(unnamed)",
        steps=_steps(flow["steps"]),
        start=f"the folder {folder}" if folder else "an empty room",
        wiki=flow.get(WIKI) or "(none)",
        text=goal["text"].strip(),
    )


def _ask(
    config: Config, who: dict, query: str, what: str, writes: str, stop: threading.Event
) -> str:
    """모델 ``who`` 에게 한 번 묻는다 → 파일 ``writes`` 에 쓴 답. 없으면 :class:`WriterProblem`."""
    try:
        return side_run.run(
            config.agent_cli_bin,
            who,
            query,
            turns=WRITE_TURNS,
            seconds=WRITE_S,
            stop=stop,
            files={},
            tools=("write_file",),
            writes=writes,
        )
    except side_run.NoAnswer as e:
        raise WriterProblem(f"The model gave no {what}: {e}.") from None


def write(
    config: Config, flow: dict, target: int | str, who: dict, stop: threading.Event
) -> str:
    """``target``(모델 단계의 번호, 또는 `goal`)의 글을 모델 ``who`` 가 다시 쓴다 → 그 글. 못 하면 :class:`WriterProblem`.

    ``stop`` 이 켜지면 그만둔다."""
    if target == GOAL:
        what, now = "goal", (flow.get(GOAL) or {}).get("text")
        first = "Write the goal in a line or two first."
    else:
        steps = flow.get("steps")
        if not isinstance(steps, list) or not 0 <= target < len(steps):
            raise WriterProblem("There is no such step.")
        step = steps[target]
        if not isinstance(step, dict) or step.get("by") == HUMAN:
            raise WriterProblem("Only a model step has a prompt.")
        what, now = "prompt", step.get("prompt")
        first = "Write what the step should do first."
    if not str(now or "").strip():
        raise WriterProblem(first)
    if not who.get("endpoint") or not who.get("model"):
        raise WriterProblem("Choose the prompt writer's server and model first.")
    query = goal_query(flow) if target == GOAL else step_query(flow, target)
    text = _ask(config, who, query, what, f"{what}.md", stop).strip()
    if not text:
        raise WriterProblem(f"The model gave no {what}: the answer is empty.")
    return text


def _shape(step: dict) -> dict:
    """프리셋의 단계 하나를 답의 모양으로 — 질의가 보이는 예."""
    out = {"name": step["name"], "by": step["by"], "to": step.get("to", [])}
    if step["by"] == MODEL:
        out["does"] = step["does"]
        out["models"] = [
            {k: v for k, v in m.items() if k == "angle"} for m in step["models"]
        ]
        if "ends" in step:
            out["ends"] = step["ends"]
    return out


def flow_query(text: str, offered: list[dict]) -> str:
    """흐름을 쓰게 하는 질의 — 패키지의 글(`write_flow.md`)을 사람의 글과 고를 수 있는 프리셋(``offered``, `presets.listing` 의 줄)으로
    채운다. 단계마다 ``does`` 가 있는 프리셋은 구조도 보인다: 답이 따를 모양의 예다."""
    listed, built = [], []
    for p in offered:
        said = p["description"].replace("\n", "\n  ")
        listed.append(f"- `{p['name']}`: {said}")
        steps = p["flow"]["steps"]
        if all(s.get("does") for s in steps if s["by"] == MODEL):
            shape = json.dumps(
                {"steps": [_shape(s) for s in steps]}, ensure_ascii=False
            )
            built.append(f"`{p['name']}`: {shape}")
    return Template(FLOW_QUERY.read_text(encoding="utf-8")).substitute(
        text=text, listed="\n".join(listed), built="\n".join(built)
    )


def _text(said) -> str:
    """답의 글 하나 — 모델이 목록으로 썼으면 항목마다 한 줄."""
    if isinstance(said, list):
        return "\n".join(str(x) for x in said)
    return str(said or "")


def _step(step):
    """답의 단계 하나를 프리셋의 모양으로 — 그 모양이 아니면 그대로(판정이 말한다)."""
    if not isinstance(step, dict):
        return step
    out = {"name": step.get("name"), "by": step.get("by"), "to": step.get("to") or []}
    if out["by"] == MODEL:
        lines = step.get("models") or [{}]
        out["models"] = [
            {
                "thinking": "off",
                **({"angle": str(m["angle"])} if m.get("angle") else {}),
            }
            if isinstance(m, dict)
            else m
            for m in (lines if isinstance(lines, list) else [lines])
        ]
        if step.get("ends"):
            out["ends"] = step["ends"]
        out[TOOLS_OFF] = [*NEW_STEP_OFF]
        out["prompt"] = _text(step.get("does"))
    return out


def _judge(answer: str, offered: list[dict]) -> tuple[dict | None, str]:
    """답 → (:func:`write_flow` 가 돌려줄 것, "") 또는 (None, 까닭)."""
    try:
        raw = json_file.first_object(answer)
    except ValueError:
        return None, "The answer is not a JSON object."
    steps = raw.get("steps")
    if "preset" in raw and steps is None:
        for p in offered:
            if p["name"] == raw["preset"]:
                return {"preset": p["name"], "flow": p["flow"]}, ""
        return None, f"There is no preset named {raw['preset']}."
    flow = {
        "rules": _text(raw.get("rules")),
        "steps": [_step(s) for s in steps] if isinstance(steps, list) else steps,
    }
    why = preset_problem("new", flow)
    return (None, why) if why else ({"preset": None, "flow": flow}, "")


def write_flow(config: Config, text: str, who: dict, stop: threading.Event) -> dict:
    """사람의 글 ``text`` 로 모델 ``who`` 가 흐름을 짠다 → ``{"preset": 고른 프리셋의 이름 또는 None, "flow": 프리셋 모양의 정의}``.
    답이 판정에 걸리면 까닭을 붙여 한 번 다시 묻는다. 못 하면 :class:`WriterProblem`. ``stop`` 이 켜지면 그만둔다."""
    if not text.strip():
        raise WriterProblem("Write what the flow should do first.")
    if not who.get("endpoint") or not who.get("model"):
        raise WriterProblem("Choose the server and model first.")
    offered = [p for p in presets.listing(config) if p["description"] and p["flow"]]
    query = flow_query(text.strip(), offered)
    answer = _ask(config, who, query, "flow", "flow.json", stop)
    got, why = _judge(answer, offered)
    if got is None:
        query += AGAIN.format(why=why, answer=answer)
        answer = _ask(config, who, query, "flow", "flow.json", stop)
        got, why = _judge(answer, offered)
    if got is None:
        raise WriterProblem(f"The model gave no flow: {why}")
    return got
