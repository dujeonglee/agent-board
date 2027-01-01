"""writer — 사람이 한두 줄로 적은 글을 모델이 한 번 읽고 다 쓴 글로 바꾼다(써 주기). 모델 단계의 프롬프트와 흐름의 목표, 새 흐름 화면과
Modify 화면이 이 길 하나를 쓴다(`POST /api/write-text`).

고치는 중인 정의를 통째로 받고 아무것도 저장하지 않는다 — 화면이 칸에 넣고 보통의 저장으로 저장한다. 묻는 법은 옆 실행
(:func:`agent_board.side_run.run`) 하나다: 읽을 것은 주지 않고, 모델이 쓴 파일 하나가 답이다.
"""

from __future__ import annotations

import threading
from pathlib import Path
from string import Template

from agent_board import side_run
from agent_board.config import Config
from agent_board.flow.definition import GOAL, HUMAN, WIKI, closes, destinations

HERE = Path(__file__).resolve().parent / "flow"
STEP_QUERY, GOAL_QUERY = HERE / "write_prompt.md", HERE / "write_goal.md"
WRITE_S = 300  # 한 번의 시간 상한
# 파일을 쓰는 턴과 끝내는 턴 — 산문만 쓴 턴은 런을 끝내지 않아 여유를 둔다
WRITE_TURNS = 5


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


def write(
    config: Config, flow: dict, target: int | str, who: dict, stop: threading.Event
) -> str:
    """``target``(모델 단계의 번호, 또는 `goal`)의 글을 모델 ``who`` 가 다시 쓴다 → 그 글. 못 하면 :class:`WriterProblem`.

    ``stop`` 이 켜지면 그만둔다 — 보드가 끝날 때."""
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
    try:
        answer = side_run.run(
            config.agent_cli_bin,
            who,
            query,
            turns=WRITE_TURNS,
            seconds=WRITE_S,
            stop=stop,
            files={},
            tools=("write_file",),
            writes=f"{what}.md",
        )
    except side_run.NoAnswer as e:
        raise WriterProblem(f"The model gave no {what}: {e}.") from None
    text = answer.strip()
    if not text:
        raise WriterProblem(f"The model gave no {what}: the answer is empty.")
    return text
