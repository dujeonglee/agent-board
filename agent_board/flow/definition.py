"""definition — 흐름의 정의 `flow.json` 의 판정·갈 곳·그림. 부수효과가 없어 보드·엔진·인스턴스가 함께 import 한다.

흐름은 단계의 목록이다. 단계마다 `name`, `by`(`"model"` 또는 `"human"`), 갈 곳 `to`(다른 단계 이름의 목록), 모델 단계는
`prompt` 와 `models`. 흐름에는 `name` 과, 모든 단계의 지침 끝에 붙는 `rules`(없어도 된다).

`models` 는 그 단계를 하는 모델의 목록(하나 이상)이고 한 줄이 `endpoint`·`model`·`thinking`·`angle`(그 모델이 볼 관점,
없어도 된다 — 투표로 끝나는 단계에는 둘 수 없다: 저마다 다른 기준으로 보면 표가 모이지 않는다)이다. 줄 하나가 **참가자** 하나 — 이름은 자리 순서로 `A`·`B`·`C`… 다. 모델이 둘 이상이면 같은 일을 저마다 하고
`ends` 가 끝내는 법을 말한다(갈 곳은 하나): `"merge"` = 모두 보내면 그 글이 전부 다음 단계로 간다. `"vote"` = 모두 결과를
내고 모두 표를 내기를 되풀이해, 모든 표가 간 결과 하나가 다음 단계로 간다 — `rounds` 는 그 바퀴의 상한(1~10, 없으면 10).

흐름의 `auditor`(`endpoint`·`model`·`thinking`, 없어도 된다)는 사람의 결정 뒤에 기록을 읽는 감사 모델이다(`audit`).

모델 단계의 `tools_off`(도구 이름의 목록, 없으면 모두 켜짐)는 그 단계의 방에서 꺼 두는 도구다 — 방의 노브 `tools_off`
(:func:`tools_off`). `shell` 은 끌 수 없다: 방은 `flow send` 로 건을 보낸다. 이름이 있는 도구인지는 agent-cli 의 표를
아는 보드가 본다.

흐름의 `at_once`(서버 이름 → 1 이상의 정수, 없어도 된다)는 그 서버에서 이 흐름의 방을 동시에 몇 개까지 깨우는가다 — 적지
않은 서버는 1(:func:`at_once`). 쓰지 않는 서버의 이름은 아무 일도 하지 않는다.

흐름의 `wiki`(이름, 없어도 된다)는 모든 방이 읽고 메모를 남기는 wiki 다 — 방의 노브 `wiki`. `tidy` 가 `false` 가 아니면 건이
닫힐 때 그 wiki 를 정리한다(`tidy`).

흐름의 `goal`(없어도 된다)은 사람이 적은 목표다 — `text`, 다음 일을 쓰는 모델 `endpoint`·`model`·`thinking`, Start 한 번에 만들 일의 수
`tasks`(1 이상의 정수, 없으면 10), 첫 일이 시작할 폴더 `folder`(없으면 빈 방)와,
그것이 git 저장소면 그 브랜치 `branch`(없으면 그때 checkout 한 것).
열린 일이 없으면 그 모델이 다음 일을 만들고, 끝나면 흐름이 멈춘다(`flow.goal`).

프리셋(초안의 시작값)은 같은 모양에서 `name`·`auditor`·`at_once`·`wiki`·`tidy`·`goal` 과 모델 줄의 서버·모델을 뺀 것이다 — :func:`as_preset`,
:func:`preset_problem`. 보드(`presets`)와 감사가 함께 쓴다.

규칙 하나: 단계는 일을 마치면 건을 자기 갈 곳 가운데 한 곳으로 보낸다 — `to` 가 비면 바로 아래 단계 하나. 마지막 단계는
건을 닫는다: 사람이면 화면의 Accept, 모델이면 그 방의 `flow accept FILE`(:func:`closes`, 모델은 하나). 그 `to` 는 되돌릴 곳이고
비면 없다. 첫 단계 말고는 보내는 단계가 있어야 하고, 어느 단계에서나 마지막 단계로 가는 길이 있어야 한다(:func:`problem`).
"""

from __future__ import annotations

from collections.abc import Callable
from html import escape
from string import ascii_uppercase

from agent_board.flow_env import NAME

FLOW_FILE = "flow.json"  # 흐름의 폴더에 이 파일이 있으면 흐름이다
MODEL, HUMAN, CLOSED = "model", "human", "closed"  # 단계를 누가 하는가 / 닫힌 건의 상태
# 모델이 여럿인 단계를 끝내는 법(`ends`) — 보낸 것이 전부 다음으로 / 모든 표가 간 결과 하나가 다음으로
MERGE, VOTE = "merge", "vote"
ROUNDS = 10  # 투표 바퀴의 상한(`rounds`)의 가장 큰 값이자 기본값
AUDITOR = "auditor"  # 정의의 열쇠 — 감사 모델
TOOLS_OFF = "tools_off"  # 모델 단계의 열쇠이자 방의 노브 — 꺼 두는 도구
# 새 단계가 꺼 두고 시작하는 것(flow-new.js 의 새 단계와 같은 값)
NEW_STEP_OFF = ("ask",)
AT_ONCE = "at_once"  # 정의의 열쇠 — 서버 이름 → 이 흐름의 방이 거기서 동시에 몇 개까지
WIKI = "wiki"  # 정의의 열쇠이자 방의 노브 — 이 흐름의 모든 방이 읽고 메모를 남기는 wiki
TIDY = "tidy"  # 정의의 열쇠 — 건이 닫힐 때 그 wiki 를 정리하는가, 없으면 한다
GOAL = "goal"  # 정의의 열쇠 — 목표
GOAL_TASKS = 10  # Start 한 번에 목표가 만드는 일의 수의 기본값(0 이면 제한 없음)
AUDIT_SUFFIX = "-audit"  # 감사가 쓰는 프리셋의 이름 = 흐름의 이름 + 이것
#: 판정 때 모델 줄에 채우는 서버·모델 — 프리셋에는 없다(컴퓨터마다 다르다). 고르면 초안이 보드 기본값으로 채운다
_FILLED = {"endpoint": "preset", "model": "preset"}
#: 흐름의 열쇠 가운데 이 컴퓨터의 것 — 프리셋에 담지 않는다
HERE = (AUDITOR, AT_ONCE, WIKI, TIDY, GOAL)
RESERVED = (HUMAN, CLOSED)  # 단계 이름으로 쓸 수 없다 — 사람의 이름이자 닫힌 상태


def problem(flow) -> str | None:
    """정의가 맞지 않으면 빠진 것 한 문장(맞으면 None) — 읽을 수 없는 정의(:func:`broken`), 그다음 끝까지 가지 못하는 길.
    초안의 검사 줄·Create·Modify 의 저장·프리셋·배차 바퀴가 이 하나를 쓴다."""
    return broken(flow) or _paths_problem(flow["steps"])


def _paths_problem(steps: list[dict]) -> str | None:
    """어느 단계도 보내지 않는 단계나, 마지막 단계로 가는 길이 없는 단계가 있으면 그 한 문장."""
    goes = {s["name"]: destinations(steps, i) for i, s in enumerate(steps)}
    sent = {to for places in goes.values() for to in places}
    unsent = [name for name in list(goes)[1:] if name not in sent]
    if unsent:
        return f"No step sends the task to {', '.join(unsent)}."
    done = {steps[-1]["name"]}  # 마지막 단계로 가는 길이 있는 단계
    while more := {n for n in goes if n not in done and done.intersection(goes[n])}:
        done |= more
    stuck = [name for name in goes if name not in done]
    if stuck:
        return f"From {', '.join(stuck)} there is no way to the last step."
    return None


def broken(flow) -> str | None:
    """엔진이 읽을 수 없는 정의면 그 한 문장. 엔진은 명령마다 이것만 본다 — 길이 잘못된 흐름도 화면이 열리고 건을 버릴 수 있어야 한다."""
    if not isinstance(flow, dict) or not isinstance(flow.get("steps"), list):
        return "The flow file is not a flow definition."
    name = flow.get("name")
    if not name:
        return "Name the flow."
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return "The flow name uses lowercase letters, digits and hyphens."
    counts = flow.get(AT_ONCE, {})
    if not isinstance(counts, dict) or any(
        type(n) is not int or n < 1 for n in counts.values()
    ):
        return "The flow's at_once is a whole number from 1 for each server."
    if WIKI in flow and not (
        isinstance(flow[WIKI], str) and NAME.fullmatch(flow[WIKI])
    ):
        return "The wiki name uses lowercase letters, digits and hyphens."
    if not isinstance(flow.get(TIDY, True), bool):
        return "The flow's tidy is true or false."
    if GOAL in flow:
        why = _goal_problem(flow[GOAL])
        if why:
            return why
    if AUDITOR in flow:
        auditor = flow[AUDITOR]
        if not _has_model(auditor):
            return "The auditor needs a server and a model."
        if not NAME.fullmatch(name + AUDIT_SUFFIX):
            return (
                "The flow name is too long for its audit preset. "
                "Use 34 characters or fewer, or remove the auditor."
            )
    steps = flow["steps"]
    if len(steps) < 2:
        return "A flow has at least two steps."
    seen: set[str] = set()
    for i, s in enumerate(steps):
        n = i + 1
        if not isinstance(s, dict):
            return f"Step {n} is not a step."
        sname = s.get("name")
        if not sname:
            return f"Step {n} needs a name."
        if not isinstance(sname, str) or not NAME.fullmatch(sname):
            return f"Step {n}: the name uses lowercase letters, digits and hyphens."
        if sname in RESERVED:
            return f"Step {n}: {sname} is a reserved name."
        if sname in seen:
            return f"Two steps are named {sname}."
        seen.add(sname)
        if s.get("by") not in (MODEL, HUMAN):
            return f"Step {n} ({sname}) is done by a model or by you."
        if i == 0 and s["by"] != MODEL:
            return "The first step is done by a model."
        if s["by"] == MODEL:
            if not str(s.get("prompt", "")).strip():
                return f"Step {n} ({sname}) needs a prompt."
            why = _models_problem(s)
            if why:
                return f"Step {n} ({sname}) {why}"
            if closes(steps, i) and len(s["models"]) > 1:
                return f"Step {n} ({sname}) closes the task, so it has one model."
            off = s.get(TOOLS_OFF, [])
            if not isinstance(off, list) or not all(isinstance(t, str) for t in off):
                return f"Step {n} ({sname}): tools_off is a list of tool names."
            if "shell" in off:
                return (
                    f"Step {n} ({sname}): shell cannot be switched off. "
                    "The room sends the task on with it."
                )
    names = [s["name"] for s in steps]
    for n, s in enumerate(steps, 1):
        to = s.get("to", [])
        if not isinstance(to, list):
            return f"Step {n} ({s['name']}): sends-to is a list of steps."
        for t in to:
            if t == s["name"] or t not in names:
                return f"Step {n} ({s['name']}) sends to {t}, which is not another step of this flow."
    return None


def _has_model(line) -> bool:
    return isinstance(line, dict) and bool(line.get("endpoint") and line.get("model"))


def _goal_problem(goal) -> str | None:
    if not isinstance(goal, dict) or not str(goal.get("text") or "").strip():
        return "The goal needs a text."
    if not _has_model(goal):
        return "The goal needs a server and a model."
    if type(goal_tasks(goal)) is not int or goal_tasks(goal) < 0:
        return "The goal's tasks per Start is a whole number from 0."
    folder = goal.get("folder", "")
    if not isinstance(folder, str):
        return "The goal's folder is a path."
    if not isinstance(goal.get("branch", ""), str):
        return "The goal's branch is a name."
    return None


def _models_problem(step: dict) -> str | None:
    """모델 단계의 `models`·`ends` 가 맞지 않으면 "Step n (이름)" 뒤에 올 말(맞으면 None)."""
    models = step.get("models")
    if not isinstance(models, list) or not models:
        return "needs at least one model."
    if len(models) > len(ascii_uppercase):
        return f"has more than {len(ascii_uppercase)} models."
    several = len(models) > 1
    for name, m in zip(ascii_uppercase, models, strict=False):
        if not _has_model(m):
            return f"needs a server and a model{f' for {name}' if several else ''}."
    ends = step.get("ends")
    if several and ends not in (MERGE, VOTE):
        return f"has several models, so its ends is {MERGE} or {VOTE}."
    if not several and "ends" in step:
        return "has one model, so it has no ends."
    if "rounds" in step:
        if ends != VOTE:
            return "does not end by vote, so it has no rounds."
        if type(step["rounds"]) is not int or not 1 <= step["rounds"] <= ROUNDS:
            return f"needs rounds from 1 to {ROUNDS}."
    if ends == VOTE and any(str(m.get("angle") or "").strip() for m in models):
        return "ends by vote, so its models take no angle."
    if several and isinstance(step.get("to"), list) and len(step["to"]) > 1:
        does = (
            "merges what its models send" if ends == MERGE else "passes on one result"
        )
        return f"{does}, so it sends to one step."
    return None


def _with_lines(step, change: Callable[[dict], dict]):
    """모델 단계의 `models` 줄마다 ``change`` 를 한 단계 — 그 모양이 아니면 그대로(:func:`problem` 이 말한다)."""
    models = step.get("models") if isinstance(step, dict) else None
    if not isinstance(models, list):
        return step
    lines = [change(m) if isinstance(m, dict) else m for m in models]
    return {**step, "models": lines}


def as_preset(flow: dict) -> dict:
    """흐름의 정의를 프리셋으로 — 이름과 이 컴퓨터의 것(:data:`HERE`, 모델 줄의 서버·모델)을 뺀다."""
    out = {k: v for k, v in flow.items() if k not in ("name", *HERE)}
    out["steps"] = [
        _with_lines(s, lambda m: {k: v for k, v in m.items() if k not in _FILLED})
        for s in flow["steps"]
    ]
    return out


def preset_problem(name: str, raw) -> str | None:
    """프리셋 ``name`` 의 판정 — 이름을 넣고 모델 줄에 서버·모델을 자리 채움으로 넣은 뒤 :func:`problem`."""
    if not isinstance(raw, dict) or not isinstance(raw.get("steps"), list):
        return problem(raw)
    steps = [_with_lines(s, lambda m: {**m, **_FILLED}) for s in raw["steps"]]
    return problem({**raw, "name": name, "steps": steps})


def tools_off(step: dict) -> str:
    """이 단계의 방의 노브 `tools_off` — 꺼 둘 도구를 쉼표로 이은 글, 없으면 ""."""
    return ",".join(step.get(TOOLS_OFF, []))


def at_once(flow: dict, server: str) -> int:
    """``server`` 에서 이 흐름의 방(과 감사·정리·목표)이 동시에 몇 개까지 일하는가 — 적지 않았으면 하나."""
    return flow.get(AT_ONCE, {}).get(server, 1)


def goal_tasks(goal: dict) -> int:
    """Start 한 번에 목표가 만드는 일의 수, 0 이면 제한 없음 — 적지 않았으면 :data:`GOAL_TASKS`."""
    return goal.get("tasks", GOAL_TASKS)


def limit(step: dict) -> int:
    """투표로 끝나는 단계의 바퀴 상한 — 적지 않았으면 :data:`ROUNDS`."""
    return step.get("rounds", ROUNDS)


def entrants(step: dict) -> dict[str, dict]:
    """모델 단계의 참가자 — 이름(자리 순서 `A`·`B`…) → 그 줄. 모델이 하나여도 `A` 하나다."""
    return dict(zip(ascii_uppercase, step["models"], strict=False))


def party(step: dict, entrant: str) -> str:
    """엔진이 부르는 참가자의 이름 — 모델이 하나면 단계 이름, 여럿이면 `<단계>/<참가자>`(사건의 `by`, `flow todo`)."""
    return step["name"] if len(step["models"]) == 1 else f"{step['name']}/{entrant}"


def from_party(name: str) -> tuple[str, str]:
    """:func:`party` 의 거꾸로 — (단계, 참가자)."""
    step, _, entrant = name.partition("/")
    return step, entrant or ascii_uppercase[0]


def room_title(room: dict, step: dict) -> str:
    """방의 이름 — `#<건> <단계>`, 모델이 여럿인 단계면 끝에 참가자. ``room`` 은 글에 기록한 소속(`flow`)."""
    name = f"#{room['case']} {room['step']}"
    return name if len(step["models"]) == 1 else f"{name} {room['entrant']}"


def closes(steps: list[dict], i: int) -> bool:
    """단계 i 의 방이 건을 닫는가 — 마지막 단계이고 모델이 한다. 사람이 하는 마지막 단계는 화면의 Accept 가 닫는다."""
    return i == len(steps) - 1 and steps[i].get("by") == MODEL


def destinations(steps: list[dict], i: int) -> list[str]:
    """단계 i 의 갈 곳 — `to`, 비면 바로 아래 단계 하나, 마지막 단계면 없음."""
    to = steps[i].get("to") or []
    if to:
        return list(to)
    return [steps[i + 1]["name"]] if i + 1 < len(steps) else []


def picture(steps: list[dict]) -> str:
    """단계를 왼쪽부터 차례로, 갈 곳마다 화살표 — 다음 단계는 직선, 앞으로 건너뛰기는 위쪽 곡선, 뒤로는 아래쪽 점선.
    모델이 여럿인 단계는 이름 밑에 `3 models · merge`(또는 `vote`). 초안 화면과 흐름 화면이 같은 이 그림을 쓴다(시안의 `pic`)."""
    n = len(steps)
    width = n * 140 + 10
    names = [s.get("name", "") for s in steps]
    out = ""
    for i, _s in enumerate(steps):
        for to in destinations(steps, i):
            if to not in names:
                continue
            j = names.index(to)
            x1, x2 = 10 + i * 140, 10 + j * 140
            if j == i + 1:
                out += (
                    f'<line x1="{x1 + 110}" y1="87" x2="{x2 - 2}" y2="87" stroke="currentColor" '
                    'marker-end="url(#pa)"/>'
                )
            elif j > i:
                k = min(60, 22 + 14 * (j - i))
                out += (
                    f'<path d="M{x1 + 70} 70 C{x1 + 70} {70 - k} {x2 + 40} {70 - k} {x2 + 40} 68" '
                    'fill="none" stroke="var(--accent)" marker-end="url(#pf)"/>'
                )
            else:
                k = min(60, 22 + 14 * (i - j))
                out += (
                    f'<path d="M{x1 + 40} 104 C{x1 + 40} {104 + k} {x2 + 70} {104 + k} {x2 + 70} 106" '
                    'fill="none" stroke="var(--bad)" stroke-dasharray="4 3" marker-end="url(#pb)"/>'
                )
    for i, s in enumerate(steps):
        x, you = 10 + i * 140, s.get("by") == HUMAN
        label = s.get("name") or "?"
        label = label[:15] + "…" if len(label) > 15 else label
        several = isinstance(s.get("models"), list) and len(s["models"]) > 1
        out += (
            f'<rect x="{x}" y="70" width="110" height="34" rx="6" '
            f'fill="{"var(--you)" if you else "var(--card)"}" '
            f'stroke="{"var(--you-line)" if you else "var(--line)"}"/>'
            f'<text x="{x + 55}" y="{84 if several else 91}" text-anchor="middle" font-size="12" '
            f'fill="currentColor">{escape(label)}</text>'
        )
        if several:
            out += (
                f'<text x="{x + 55}" y="98" text-anchor="middle" font-size="10" fill="currentColor">'
                f"{len(s['models'])} models · {escape(str(s.get('ends', '')))}</text>"
            )

    def marker(mid: str, color: str) -> str:
        return (
            f'<marker id="{mid}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" '
            f'orient="auto"><path d="M0 0L8 4L0 8z" fill="{color}"/></marker>'
        )

    return (
        f'<div style="overflow-x:auto"><svg viewBox="0 0 {width} 174" '
        f'style="display:block;width:{width}px;max-width:none" role="img" '
        'aria-label="The steps in order, with an arrow for every place a step can send the task"><defs>'
        + marker("pa", "currentColor")
        + marker("pf", "var(--accent)")
        + marker("pb", "var(--bad)")
        + f"</defs>{out}</svg></div>"
        '<div class="mute" style="font-size:12px">Straight: on to the next step · blue, above: a jump '
        "forward · red dashed, below: a jump back</div>"
    )
