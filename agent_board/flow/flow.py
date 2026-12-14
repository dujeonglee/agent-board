"""flow — 흐름 표를 읽어 도는 엔진. 방·스크립트·사람이 장부와 말하는 유일한 길(`forge`)이다.

흐름 정의는 그 흐름의 폴더 `<뿌리>/<이름>/flow/flow.toml` 의 **단계의 한 줄**이다(`forge init` 이 이 패키지의
템플릿 `flows/<템플릿>/` 에서 한 번 복사하고, 그 뒤로는 흐름마다 고쳐 쓴다). 단계는 두 종류뿐이다:
만들기(`kind = "make"`, 한 역할이 무언가를 만들어 넘긴다)와 판정(`kind = "judge"`, 앞에서 만든 것을
받아들이거나 까닭과 함께 되돌린다 — `by` 가 model·script·human). 리포마다 다른 것(seed 저장소·소스
폴더·구역·CI 명령)은 흐름 데이터의 `<뿌리>/<이름>/lab.toml` 에 있다(뿌리는 `AGENT_BOARD_FLOWS`).

표에 적지 않고 엔진이 만들어 내는 것:
- 상태 = 단계 이름("그 단계의 차례"), 그리고 `needs-human`, `closed`. 첫 단계가 새 건의 상태다.
- 명령 = 단계 종류가 정하는 공통 이름: 만들기 `submit`·`nothing`·`escalate`, 판정 `accept`·`return`
  (사람은 `drop` 도). 사건 이름은 `"<상태> <명령>"`.
- 되돌림 = 판정의 `back`, 없으면 가장 가까운 앞의 만들기. 만들기 X 로의 되돌림(사람의 것은 빼고)이
  `returns` 번째면 X 의 `over`(`"close"` 또는 기본 `needs-human`)로 간다.

한 규칙: 건(case)의 상태는 장부(`ledger.py`)에만 있고, 사건을 적을 때만 바뀐다. 방은 건 하나에
속한다. 건 번호는 인자가 아니다.

흐름 이름·역할·건 번호는 환경 값(`FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE`)에서만 읽는다 — 보드가 흐름의
방을 띄울 때 넣고, 사람은 명령줄에서 직접 준다.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib

from agent_board.flow.ledger import CLOSED, Ledger, Moved, OldLedger
from agent_board.flow_env import CASE_ENV, FLOW_ENV, FLOWS_ENV, ROLE_ENV

NEEDS_HUMAN = "needs-human"
HUMAN = "human"  # 사람 판정의 `by` 이자 사람의 역할 이름(FORGE_ROLE=human)
SCRIPT = "script"  # 스크립트 판정의 `by` 이자 그 사건에 남는 역할


def die(msg: str) -> None:
    print(f"forge: {msg}", file=sys.stderr)
    sys.exit(2)


if not os.environ.get(FLOWS_ENV):
    die(f"{FLOWS_ENV} is not set (the folder that holds the flows' data)")
FLOWS_ROOT = Path(os.environ[FLOWS_ENV])
LAB_NAME = os.environ.get(FLOW_ENV, "")
LAB_DIR = FLOWS_ROOT / LAB_NAME
if not LAB_NAME or not (LAB_DIR / "lab.toml").is_file():
    die(f"no flow named {LAB_NAME!r} ({FLOW_ENV}); flows are in {FLOWS_ROOT}")
LAB = tomllib.loads((LAB_DIR / "lab.toml").read_text())
if (
    "port" in LAB or "board" in LAB
):  # 흐름 인스턴스의 포트·보드 주소는 보드가 띄울 때 준다
    die(
        f"{LAB_DIR / 'lab.toml'}: `port` and `board` are given by the board now; "
        "remove them from lab.toml"
    )
if "base" not in LAB:  # 원본의 기준 브랜치 — 조용히 "main" 으로 가지 않는다
    die(
        f"{LAB_DIR / 'lab.toml'}: set `base` to the seed's branch this flow starts from "
        'and sends its changes to, e.g. base = "main"'
    )
BASE = LAB["base"]
# 이 흐름이 도는 정의(flow.toml, roles/, scripts/) — 흐름마다 고쳐 쓸 수 있게 흐름의 폴더에 있다.
# `forge init` 이 패키지의 템플릿(lab.toml 의 `flow`)에서 한 번만 복사한다. 엔진은 여기서만 읽는다.
FLOW_DIR = LAB_DIR / "flow"
TEMPLATE = Path(__file__).resolve().parent / "flows" / LAB["flow"]
if not (FLOW_DIR / "flow.toml").is_file():
    if sys.argv[1:2] != ["init"]:
        die(
            f"the flow {LAB_NAME!r} has no definition at {FLOW_DIR} yet; run: forge init"
        )
    if not (TEMPLATE / "flow.toml").is_file():
        die(f"there is no flow template named {LAB['flow']!r} (lab.toml `flow`)")
    shutil.copytree(TEMPLATE, FLOW_DIR)
FLOW = tomllib.loads((FLOW_DIR / "flow.toml").read_text())
STEPS = FLOW["step"]
STEP = {s["name"]: s for s in STEPS}
LIMITS = FLOW["limits"]
REPO = LAB_DIR / "repo.git"  # 실험실의 코드 저장소(bare). 방은 이것을 복제한다
SCRIPT_SAID_MAX = (
    4000  # 스크립트의 표준 출력 중 엔진이 남기는(사건의 글·배정 글) 최대 글자 수
)
WORK = LAB_DIR / "work"  # 엔진 소유의 작업 복제본 — 스크립트 판정이 쓴다


def branch_of(n: int) -> str:
    return FLOW["branch"].format(n=n)


def body_of(path: str) -> str:
    text = Path(path).read_text().strip()
    if not text:
        die(f"{path} is empty")
    return text


def git_repo(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(REPO), *args], capture_output=True, text=True, check=False
    )


# ── 표를 읽을 때 한 번 보는 것 ───────────────────────────────────────────


def backs(judge: dict) -> list[str]:
    """판정의 되돌림이 갈 수 있는 곳 — `back`(앞의 만들기 하나 또는 그 목록), 없으면 가장 가까운 앞의 만들기 하나.

    여럿이면 되돌리는 쪽이 언제나 갈 곳을 적는다(고르는 기본값은 없다)."""
    if "back" in judge:
        back = judge["back"]
        return [back] if isinstance(back, str) else list(back)
    before = STEPS[: STEPS.index(judge)]
    return [next(s["name"] for s in reversed(before) if s["kind"] == "make")]


def entry(x) -> tuple[str, str | None]:
    """`run`·`do` 의 항목 → (스크립트, 실패하면 갈 곳). 항목은 경로 또는 `{ script = "…", back = "…" }`."""
    return (x["script"], x.get("back")) if isinstance(x, dict) else (x, None)


# 일을 가리키는 표의 키와 그 스크립트 하나의 시간 상한(초) — 모두 흐름 폴더 기준 스크립트 경로의 목록이고
# 계약은 run_script 하나다. `start` 는 표 머리, 나머지는 단계의 키. `run`(CI) 만 길다.
SCRIPT_TIMEOUT_S = {
    "start": 300,
    "assign": 300,
    "check": 300,
    "nothing": 300,
    "run": 2400,
    "do": 300,
}
STEP_SCRIPTS = [k for k in SCRIPT_TIMEOUT_S if k != "start"]


def is_script(script: str) -> bool:
    """흐름 폴더 기준의 경로가 실행할 수 있는 파일인가 — 일을 가리키는 키의 항목."""
    path = FLOW_DIR / script
    return path.is_file() and os.access(path, os.X_OK)


def script_problem(key: str, value) -> str | None:
    """일을 가리키는 키의 값이 스크립트 경로의 목록이 아니면 그 문장. `run`·`do` 의 항목은
    `{ script, back }` 이어도 된다(갈 곳은 _check_table 이 본다).

    엔진 안의 이름(v1.55.0 앞)이면 템플릿에 같은 일을 하는 스크립트가 있을 때 그것을 쓰라고 덧붙인다."""

    def shaped(x) -> bool:
        if isinstance(x, str):
            return True
        return (
            key in ("run", "do")
            and isinstance(x, dict)
            and isinstance(x.get("script"), str)
            and set(x) <= {"script", "back"}
        )

    if not isinstance(value, list) or not all(shaped(x) for x in value):
        return (
            f"{key} = {json.dumps(value)} is not a list of script paths; "
            f'write {key} = ["scripts/<name>"] naming executable files in {FLOW_DIR}'
        )
    for x in (entry(y)[0] for y in value):
        if not is_script(x):
            hint, same = "", f"scripts/{x.replace('_', '-')}"
            if "/" not in x and (TEMPLATE / same).is_file():
                hint = (
                    f"; steps are scripts since v1.55.0 — copy {same} from the "
                    f'{LAB["flow"]} template and write "{same}"'
                )
            return f"{key} names {x!r}, which is not an executable file in {FLOW_DIR}{hint}"
    return None


def _check_destinations(s: dict, bad) -> None:
    """갈 곳이 여럿인 판정: 되돌리는 쪽이 갈 곳을 적을 수 있어야 한다 — 스크립트의 실패(`run`·`do` 항목의 `back`),
    엔진의 병합 실패(`merge_back`). 적힌 곳은 `back` 안의 하나. 사람 버튼의 `labels.return` 은 갈 곳이 하나일 때만."""
    dests = backs(s)
    for key in ("run", "do"):
        for script, back in (entry(x) for x in s.get(key, [])):
            if back is None and len(dests) > 1:
                bad(s, f"{key} entry {script!r} needs back = one of {', '.join(dests)}")
            if back is not None and back not in dests:
                bad(
                    s,
                    f"{key} entry {script!r}: back = {back!r} is not one of {', '.join(dests)}",
                )
    if "merge_back" in s:
        if s["by"] != SCRIPT or s["merge_back"] not in dests:
            bad(
                s,
                f"merge_back = {s['merge_back']!r} must be one of {', '.join(dests)} on a script judge",
            )
    elif s["by"] == SCRIPT and len(dests) > 1:
        bad(
            s,
            f"merge_back = one of {', '.join(dests)} is needed: where a branch that does not merge goes",
        )
    if "return" in s.get("labels", {}) and len(dests) > 1:
        bad(
            s,
            "labels.return is for one destination; with several the buttons say Return to <step>",
        )


def _check_table() -> None:
    def bad(step: dict, what: str) -> None:
        die(f"{FLOW_DIR / 'flow.toml'}: step '{step.get('name', '?')}': {what}")

    seen: set[str] = set()
    for i, s in enumerate(STEPS):
        if s["name"] in seen or s["name"] in (NEEDS_HUMAN, CLOSED):
            bad(s, "the name is used twice or is reserved")
        seen.add(s["name"])
        if s.get("kind") not in ("make", "judge"):
            bad(s, f"kind must be make or judge, not {s.get('kind')!r}")
        if i == 0 and s["kind"] != "make":  # 그래서 모든 판정 앞에는 만들기가 있다
            bad(s, "the first step must be a make step")
        makes_before = [t["name"] for t in STEPS[:i] if t["kind"] == "make"]
        if s["kind"] == "judge":
            if s.get("by") not in ("model", SCRIPT, HUMAN):
                bad(s, f"by must be model, script or human, not {s.get('by')!r}")
            back = s.get("back", makes_before[-1:])
            if not (isinstance(back, str) or isinstance(back, list) and back):
                bad(s, f"back = {back!r} is not a make step or a list of them")
            for b in [back] if isinstance(back, str) else back:
                if b not in makes_before:
                    bad(s, f"back = {b!r} is not a make step before it")
        in_room = s["kind"] == "make" or s["by"] == "model"
        if in_room and not (FLOW_DIR / "roles" / f"{s.get('role')}.md").is_file():
            bad(s, f"the role text roles/{s.get('role')}.md does not exist")
        if s.get("over", NEEDS_HUMAN) not in ("close", NEEDS_HUMAN):
            bad(s, f"over must be close or needs-human, not {s['over']!r}")
        for key in STEP_SCRIPTS:
            if key in s:
                why = script_problem(key, s[key])
                if why:
                    bad(s, why)
        if "assign" in s and i != 0:  # 배정은 건을 만들 때 — 첫 단계의 것만 돈다
            bad(s, "assign belongs to the first step")
        if s["kind"] == "judge":
            _check_destinations(s, bad)
        # 판정의 버튼 글자(흐름을 정의하는 사람이 쓴다) — 그 판정의 명령에만
        if s["kind"] == "judge":
            commands = ["accept", "return"] + (["drop"] if s["by"] == HUMAN else [])
            for name, label in s.get("labels", {}).items():
                if name not in commands or not isinstance(label, str):
                    bad(
                        s, f"labels names {name!r}, which is not a command of this step"
                    )
    last = STEPS[-1]
    if last["kind"] != "judge" or last["by"] != HUMAN:
        bad(last, "the last step must be a human judge step")
    why = script_problem("start", FLOW.get("start", []))
    if why:
        die(f"{FLOW_DIR / 'flow.toml'}: {why}")


_check_table()
ROLES = {s["role"] for s in STEPS if "role" in s} | {HUMAN}


# 방이 도는 역할 — 만들기와 모델 판정
# 방이 도는 역할 — 만들기와 모델 판정의 역할
ROOMED = sorted({s["role"] for s in STEPS if s["kind"] == "make" or s["by"] == "model"})
ROOM_KEYS = ("endpoint", "model", "thinking")


def room_settings(role: str) -> dict:
    """그 역할의 방이 쓸 서버·모델·사고 — 역할의 값(`[rooms.<role>]`), 없으면 기본(`[rooms]`)."""
    rooms = LAB.get("rooms", {})
    return {k: rooms.get(role, {}).get(k, rooms.get(k)) for k in ROOM_KEYS}


def _check_rooms() -> None:
    """실험실의 방 설정을 읽을 때 한 번 본다: `[rooms.<이름>]` 이 이 흐름에서 방이 도는 역할인가,
    역할마다 서버·모델·사고가 다 정해지는가. 무엇을 올릴지는 lab.toml 을 쓰는 사람의 선택이다."""
    where, rooms = LAB_DIR / "lab.toml", LAB.get("rooms", {})
    for name, value in rooms.items():
        if isinstance(value, dict) and name not in ROOMED:
            die(
                f"{where}: [rooms.{name}] is not a role with rooms in the flow "
                f"{LAB['flow']}; those are: {', '.join(ROOMED)}"
            )
    for role in ROOMED:
        got = room_settings(role)
        missing = [k for k in ROOM_KEYS if not got[k]]
        if missing:
            die(
                f"{where}: the {role} rooms have no {', '.join(missing)} "
                f"(set it under [rooms] or [rooms.{role}])"
            )


_check_rooms()
ROLE = os.environ.get(ROLE_ENV, "")
if ROLE and ROLE not in ROLES:
    die(f"unknown role {ROLE!r}; expected one of {', '.join(sorted(ROLES))}")
_case = os.environ.get(CASE_ENV, "")
if _case and not _case.isdigit():
    die(f"the case number ({CASE_ENV}) is not a number: {_case!r}")
CASE = int(_case) if _case else None
try:
    LEDGER = Ledger(LAB_DIR / "state" / "ledger.db")
except OldLedger as e:
    die(str(e))


# ── 표에서 나오는 것: 차례·명령·되돌림 ─────────────────────────────────


def after(step: dict) -> str:
    i = STEPS.index(step)
    return STEPS[i + 1]["name"] if i + 1 < len(STEPS) else CLOSED


def whose(state: str) -> str | None:
    """그 상태에서 움직일 역할(사람은 HUMAN). 스크립트의 차례나 닫힌 건은 None."""
    if state == NEEDS_HUMAN:
        return HUMAN
    step = STEP.get(state)
    if step is None:
        return None
    if step["kind"] == "make" or step["by"] == "model":
        return step["role"]
    return HUMAN if step["by"] == HUMAN else None


def prior(events: list[dict], state: str) -> int:
    """건이 그 상태를 떠난 횟수 — 만들기면 앞서 낸 횟수, 판정이면 앞서 판정한 횟수."""
    return sum(1 for e in events if e["from_state"] == state)


def commands_now(state: str, events: list[dict]) -> list[str]:
    if state == NEEDS_HUMAN:
        return ["return", "drop"]
    step = STEP[state]
    if step["kind"] == "make":
        cmds = ["submit"] + (["nothing"] if "nothing" in step else [])
        return cmds + (["escalate"] if prior(events, state) else [])
    return ["accept", "return"] + (["drop"] if step["by"] == HUMAN else [])


def takes_file(state: str, cmd: str) -> bool:
    return not (cmd == "accept" and whose(state) == HUMAN)


def several(state: str) -> bool:
    """그 판정의 되돌림이 갈 곳을 적어야 하는가(갈 곳이 여럿)."""
    step = STEP.get(state)
    return step is not None and step["kind"] == "judge" and len(backs(step)) > 1


def usage(state: str, cmd: str) -> str:
    if cmd == "return" and several(state):
        return "forge return <step> FILE"
    return f"forge {cmd} FILE" if takes_file(state, cmd) else f"forge {cmd}"


def counted_returns(events: list[dict], make: str) -> int:
    """만들기 ``make`` 로의 되돌림 가운데 상한에 세는 것 — 사람이 아닌 판정의 되돌림 중 갈 곳이 ``make`` 인 것.

    갈 곳은 사건의 `back` 에 적혀 있다(상한에 닿아 needs-human·closed 로 간 되돌림도)."""
    judges = {j["name"] for j in STEPS if j["kind"] == "judge" and j["by"] != HUMAN}
    return sum(1 for e in events if e["back"] == make and e["from_state"] in judges)


def sent_to_human_by(events: list[dict]) -> str:
    """`needs-human` 에서 되돌릴 곳 — 사람에게 보낸 사건이 가려던 곳(`back`), 만들기의 escalate 면 그 만들기."""
    last = next(e for e in reversed(events) if e["to_state"] == NEEDS_HUMAN)
    return last["back"] or last["from_state"]


def title_of(text: str) -> str:
    return text.splitlines()[0].lstrip("#").strip()


# ── 명령 실행 — 명령 하나가 사건 하나다 ──────────────────────────────────


def need_role() -> None:
    if not ROLE:
        die(
            f"this room has no role ({ROLE_ENV}); expected one of {', '.join(sorted(ROLES))}"
        )


def case_now() -> dict:
    if CASE is None:
        die(f"there is no case here ({CASE_ENV})")
    case = LEDGER.case(CASE)
    if case is None:
        die(f"there is no case #{CASE}")
    return case


def run_command(cmd: str, args: list[str]) -> None:
    case = case_now()
    n, state = case["n"], case["state"]
    events = LEDGER.events(n)
    who = whose(state)
    if who is None:
        die(
            f"case #{n} is closed"
            if state == CLOSED
            else f"case #{n} is at the {state} step, which a script judges"
        )
    if ROLE != who:
        turn = "the human's turn" if who == HUMAN else f"the {who} room's turn"
        die(
            f"case #{n} is at the {state} step, {turn}; this room is {ROLE or 'without a role'}"
        )
    allowed = commands_now(state, events)
    if cmd not in allowed:
        die(
            f"`forge {cmd}` is not a command of the {state} step now; "
            f"use one of: {', '.join(usage(state, c) for c in allowed)}"
        )
    dest = None
    if cmd == "return" and several(state):  # 갈 곳이 여럿 — 되돌리는 쪽이 적는다
        dests = backs(STEP[state])
        if len(args) < 2 or args[0] not in dests:
            said = (
                f"{args[0]!r} is not one of them" if len(args) > 1 else "it names none"
            )
            die(
                f"the {state} step returns to one of: {', '.join(dests)} — "
                f"name it: forge return <step> FILE ({said})"
            )
        dest, args = args[0], args[1:]
    if len(args) != (1 if takes_file(state, cmd) else 0):
        die(f"usage: {usage(state, cmd)}")
    act(case, events, cmd, body_of(args[0]) if args else "", ROLE, dest)


def act(
    case: dict,
    events: list[dict],
    cmd: str,
    note: str,
    role: str,
    dest: str | None = None,
) -> None:
    """건의 지금 상태에서 명령 하나: 검사하고, 하는 일을 하고, 사건 하나를 적는다.

    ``dest`` 는 되돌림이 갈 곳 — 판정의 갈 곳이 여럿이면 되돌리는 쪽이 준다(하나면 그것)."""
    n, state = case["n"], case["state"]
    step = STEP.get(state)  # needs-human 이면 None
    text, extra, back = None, "", ""
    room = {
        "note": note,
        "workspace": os.getcwd(),
    }  # check·nothing 이 보는 방의 글과 작업 폴더
    if cmd == "submit":
        for script in step.get("check", []):
            why, _out = run_script("check", script, case_facts(case, **room))
            if why:
                die(why)
        to = after(step)
        if step is STEPS[0]:  # 첫 만들기의 글이 건의 제목·본문이다
            text = (title_of(note), note)
    elif cmd == "nothing":
        if not prior(events, state):  # "찾아봤는데 없다" 는 주장일 때만 검사한다
            for script in step["nothing"]:
                why, _out = run_script("nothing", script, case_facts(case, **room))
                if why:
                    die(why)
        to = CLOSED
    elif cmd == "escalate":
        to = NEEDS_HUMAN
    elif cmd == "accept":
        said = []  # 성공한 스크립트가 표준 출력에 남긴 말 — 받아들임 사건의 글에 붙는다(어디로 갔나)
        for script, fail_back in (entry(x) for x in step.get("do", [])):
            why, out = run_script(
                "do", script, case_facts(case, description=description(step, events))
            )
            if (
                why
            ):  # 하지 못했다 — 받아들이지 않고 그 까닭으로 되돌린다(항목의 갈 곳으로)
                act(case, events, "return", why, role, fail_back)
                return
            said.append(out)
        note = "\n\n".join(x for x in (note, *said) if x)
        to = after(step)
    elif cmd == "return":
        to = sent_to_human_by(events) if step is None else dest or backs(step)[0]
        back = to  # 사건에 갈 곳을 적는다 — 상한이 needs-human·closed 로 돌려도
        if step is not None and step["by"] != HUMAN:
            count, most = counted_returns(events, to) + 1, LIMITS["returns"]
            extra = f" (return {count} of {most} to {to})"
            if count >= most:
                extra = f" — {to} was returned {count} times (the limit)"
                to = CLOSED if STEP[to].get("over") == "close" else NEEDS_HUMAN
    else:  # drop
        to = CLOSED
    name = f"{state} {cmd}"
    try:
        LEDGER.record(n, role, name, state, to, note, text, back)
    except Moved as e:
        die(f"case #{n} became {e} meanwhile; nothing was recorded")
    print(f"case #{n}: {name}{extra} — now {to}")


# ── 읽기 명령 ───────────────────────────────────────────────────────────


def line_for(case: dict, events: list[dict]) -> str:
    """`next` 가 말하는 한 줄 — 어느 단계, 건, 처음인지, 끝내는 명령."""
    state = case["state"]
    k = prior(events, state)
    when = (
        "first time"
        if not k
        else f"back here after {k} earlier time(s) — read why with: forge show"
    )
    cmds = ", ".join(usage(state, c) for c in commands_now(state, events))
    return (
        f"STEP {state} — case #{case['n']} {case['title'] or '(untitled)'}; {when}. "
        f"Finish with one of: {cmds}"
    )


def cmd_next(_args) -> None:
    """What this room must do now for its case — one line, or nothing."""
    need_role()
    case = case_now()
    if whose(case["state"]) != ROLE:
        print(
            f"NOTHING — case #{case['n']} is {case['state']}; it is not this room's turn. Stop."
        )
        return
    print(line_for(case, LEDGER.events(case["n"])))
    if "assign" in STEP[case["state"]] and case["assignment"]:
        print(case["assignment"])  # 건을 만들 때 `assign` 이 남긴 글


def cmd_todo(_args) -> None:
    """Open cases where a room has work, oldest first: CASE ROLE <what next says>."""
    for case in LEDGER.cases():
        who = whose(case["state"])
        if who and who != HUMAN:
            print(f"{case['n']} {who} {line_for(case, LEDGER.events(case['n']))}")


def cmd_start(_args) -> None:
    """A new case, if fewer than `open_cases` are open. Prints its number."""
    most, now = LAB["open_cases"], len(LEDGER.cases())
    if now >= most:
        print(f"{now} cases are open (limit {most}); a new case waits until one closes")
        sys.exit(1)
    for script in FLOW.get(
        "start", []
    ):  # 건을 만들기 전에 — 하나라도 실패하면 만들지 않는다
        why, _out = run_script("start", script, facts())
        if why:
            die(why)
    # 배정 — 새 건의 번호와 지금까지의 건을 받아 배정 글을 쓴다. 실패하면 건을 만들지 않는다
    n = LEDGER.case_count() + 1
    cases = [
        {"n": c["n"], "title": c["title"], "state": c["state"]}
        for c in LEDGER.cases(closed=True)
    ]
    said = []
    for script in STEPS[0].get("assign", []):
        why, out = run_script("assign", script, {**facts(), "case": n, "cases": cases})
        if why:
            die(why)
        said.append(out)
    assignment = "\n\n".join(x for x in said if x)
    try:
        LEDGER.new_case(n, STEPS[0]["name"], assignment)
    except Moved:
        die(f"case #{n} was started by another process meanwhile; start again")
    print(n)


def cmd_status(args) -> None:
    """Open cases; with `all`, closed ones too, with the event that closed them."""
    if args not in ([], ["all"]):
        die("usage: forge status [all]")
    for c in LEDGER.cases(closed=bool(args)):
        state = c["state"]
        if state == CLOSED:
            state = f"closed ({LEDGER.events(c['n'])[-1]['name']})"
        print(
            f"#{c['n']} {state:<28} {first_line(c['assignment']):<12} {c['title'] or '-'}"
        )


def cmd_show(_args) -> None:
    """Everything about this case: its text, the events with their notes, the returns so far."""
    case = case_now()
    n, events = case["n"], LEDGER.events(case["n"])
    targets = {
        b for j in STEPS if j["kind"] == "judge" and j["by"] != HUMAN for b in backs(j)
    }
    returns = ", ".join(
        f"{s['name']} {counted_returns(events, s['name'])} of {LIMITS['returns']}"
        for s in STEPS
        if s["name"] in targets
    )
    print(f"# case #{n} {case['title'] or '(untitled)'}")
    print(f"state: {case['state']}")
    if case["assignment"]:
        print(case["assignment"])
    print(f"branch: {branch_of(n)}  returns so far: {returns or '-'}\n")
    print(f"## {STEPS[0]['name']}\n{case['body'] or '(none yet)'}")
    for e in events:
        note = "(the text above)" if e["note"] == case["body"] else e["note"]
        print(
            f"\n## {e['name']} — by {e['role']} at {e['at']} "
            f"({e['from_state']} → {e['to_state']})\n{note}".rstrip()
        )
    print(
        f"\nSee the change: git fetch origin && git diff origin/{BASE}...origin/{branch_of(n)}"
    )


def first_line(text: str) -> str:
    return text.strip().splitlines()[0].strip() if text.strip() else "-"


def facts() -> dict:
    """흐름의 스크립트가 표준 입력으로 받는 사실 — 건이 없는 맥락(`start`). 모든 키의 스크립트가 이것을 받는다.

    `settings` 는 lab.toml, `table` 은 flow.toml 전체 — 스크립트는 자기 키를 여기서 읽는다(엔진은 모른다)."""
    return {
        "flow": LAB_NAME,
        "template": LAB["flow"],
        "flow_dir": str(FLOW_DIR),
        "repo": str(REPO),
        "seed": LAB["seed"],
        "base_branch": BASE,
        "settings": LAB,
        "table": FLOW,
    }


def case_facts(case: dict, **more: str) -> dict:
    """건이 있는 맥락의 사실 — `facts()` + 건(번호·제목·브랜치·배정 글) + 그 키의 것(``more``)."""
    return {
        **facts(),
        "case": case["n"],
        "title": case["title"],
        "case_branch": branch_of(case["n"]),
        "assignment": case["assignment"],
        **more,
    }


def description(judge: dict, events: list[dict]) -> str:
    """그 판정의 갈 곳(`back`) 가운데 어느 만들기에든 가장 최근에 낸 글 — 변경을 만든 쪽의 설명(`do` 의 사실)."""
    made = {f"{b} submit" for b in backs(judge)}
    notes = [e["note"] for e in events if e["name"] in made]
    return notes[-1] if notes else ""


def run_script(key: str, script: str, given: dict) -> tuple[str | None, str]:
    """흐름 폴더의 스크립트 하나를 그 키(``key``)의 시간 상한으로 돌린다 → (실패의 이유, 표준 출력).

    실패면 이유는 표준 오류의 마지막 줄, 성공이면 None. 표준 출력은 앞뒤 공백을 떼고
    ``SCRIPT_SAID_MAX`` 자까지(넘으면 자르고 그렇게 적는다). 엔진은 스크립트가 무엇을 하는지 모른다 —
    사실을 넘기고 성공·실패와 남긴 말만 본다.

    `PATH` 맨 앞에 엔진의 파이썬이 있는 폴더를 둔다 — `#!/usr/bin/env python3` 가 엔진이 도는 그 인터프리터로
    잡힌다(PATH 의 다른 python3, 예 macOS 의 /usr/bin/python3 3.9 가 아니라). 환경의 나머지는 그대로다."""
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}"
    try:
        out = subprocess.run(
            [str(FLOW_DIR / script)],
            input=json.dumps(given),
            cwd=LAB_DIR,
            env={**os.environ, "PATH": path},
            capture_output=True,
            text=True,
            timeout=SCRIPT_TIMEOUT_S[key],
            check=False,
        )
    except subprocess.TimeoutExpired:
        return (
            f"{script} timed out after {SCRIPT_TIMEOUT_S[key]} s (the {key} limit)",
            "",
        )
    said = out.stdout.strip()
    if len(said) > SCRIPT_SAID_MAX:
        said = f"{said[:SCRIPT_SAID_MAX]}\n… (cut at {SCRIPT_SAID_MAX} characters)"
    if out.returncode == 0:
        return None, said
    lines = [x for x in out.stderr.splitlines() if x.strip()]
    why = (
        lines[-1].strip()
        if lines
        else f"{script} failed with exit code {out.returncode}"
    )
    return why, said


def cmd_init(_args) -> None:
    """Create the lab repository (bare, from `seed`), the ledger and the flow's definition folder.

    Does nothing for what exists — an edited definition is never overwritten."""
    if not REPO.exists():
        subprocess.run(
            ["git", "clone", "-q", "--bare", "--single-branch", "--branch", BASE]
            + ["--", LAB["seed"], str(REPO)],  # "-" 로 시작하는 주소가 옵션이 되지 않게
            check=True,
        )
    print(
        f"lab repository: {REPO}\nledger: {LAB_DIR / 'state' / 'ledger.db'}\n"
        f"definition: {FLOW_DIR}"
    )


def event_kind(role: str) -> str:
    """사건을 남긴 쪽 — script, human, 그 밖(역할의 방)은 model."""
    return role if role in (SCRIPT, HUMAN) else "model"


def cmd_view(_args) -> None:
    """The lab at a glance as JSON — the flow instance draws its screen and /api/state from it."""
    cases = LEDGER.cases()

    def brief(c: dict) -> dict:
        events = LEDGER.events(c["n"])
        since = events[-1]["at"] if events else c["created_at"]
        return {"n": c["n"], "title": c["title"], "state": c["state"], "since": since}

    columns = [
        {
            "name": s["name"],
            "by": s.get("by", ""),
            "role": s.get("role", ""),
            "human": whose(s["name"]) == HUMAN,
        }
        for s in STEPS
    ] + [{"name": NEEDS_HUMAN, "by": HUMAN, "role": "", "human": True}]
    for col in columns:
        col["cases"] = [brief(c) for c in cases if c["state"] == col["name"]]
    view = {
        "lab": LAB_NAME,
        "flow": LAB["flow"],
        "running": (LAB_DIR / "state" / "started").is_file(),
        "needs_you": sum(1 for c in cases if whose(c["state"]) == HUMAN),
        "steps": columns,
        "open": len(cases),
        "open_cases": LAB["open_cases"],
        "closed": LEDGER.case_count() - len(cases),
        "verbs": VERBS,
    }
    print(json.dumps(view))


def cmd_view_case(_args) -> None:
    """One case as JSON: its text, the commands the human may give now, the events, the change."""
    case = case_now()
    n, state, events = case["n"], case["state"], LEDGER.events(case["n"])
    human = whose(state) == HUMAN
    branch = branch_of(n)
    labels = (
        STEP[state].get("labels", {}) if state in STEP else {}
    )  # 버튼 글자 — 표의 것, 없으면 명령 이름
    view = {
        **case,
        "branch": branch,
        "base": BASE,
        "commands": decisions(state, events, labels) if human else [],
        "events": [{**e, "kind": event_kind(e["role"])} for e in events],
        "numstat": git_repo(
            "diff", "--numstat", f"{BASE}...refs/heads/{branch}"
        ).stdout,
        "diff": git_repo("diff", f"{BASE}...refs/heads/{branch}").stdout,
    }
    print(json.dumps(view))


def decisions(state: str, events: list[dict], labels: dict) -> list[dict]:
    """사람이 지금 줄 수 있는 명령(버튼) — 갈 곳이 여럿인 되돌림은 갈 곳마다 하나(`to`, `Return to <step>`)."""
    out = []
    for c in commands_now(state, events):
        if c == "return" and several(state):
            out += [
                {"name": c, "to": b, "file": True, "label": f"Return to {b}"}
                for b in backs(STEP[state])
            ]
        else:
            out.append(
                {
                    "name": c,
                    "file": takes_file(state, c),
                    "label": labels.get(c, c.title()),
                }
            )
    return out


def cmd_room_settings(_args) -> None:
    """This role's room settings for the board, on one line: ENDPOINT MODEL THINKING."""
    need_role()
    if ROLE not in ROOMED:
        die(f"the {ROLE} role has no rooms in this flow")
    got = room_settings(ROLE)
    print(" ".join(got[k] for k in ROOM_KEYS))


def cmd_setup(_args) -> None:
    """Clone the lab repository into ./repo with this room's role as the git identity."""
    need_role()
    if not REPO.exists():
        die(f"the lab repository {REPO} does not exist; run forge init")
    dest = Path.cwd() / "repo"
    if not dest.exists():
        subprocess.run(["git", "clone", "-q", str(REPO), str(dest)], check=True)
    for key, value in (
        ("user.name", ROLE),
        ("user.email", f"{ROLE}@localhost.invalid"),
    ):
        subprocess.run(["git", "-C", str(dest), "config", key, value], check=True)
    print(f"repository ready at {dest} as {ROLE}")


def cmd_role_text(_args) -> None:
    """이 방의 ROLE.md — 판단 기준(사람이 쓴 글) + 명령 표(단계에서 찍는다) + 집안 규칙."""
    need_role()
    # lab.toml 의 최상위 문자열 값은 모두 `{키}` 로 채운다(`{base}`, 템플릿의 `{source}`·`{ext}` 등)
    fill = {f"{{{k}}}": v for k, v in LAB.items() if isinstance(v, str)}
    parts = [(FLOW_DIR / "roles" / f"{ROLE}.md").read_text().rstrip()]
    rows = []
    for s in STEPS:
        if s.get("role") != ROLE:
            continue
        if s["kind"] == "make":
            rows.append((s, "forge submit FILE", after(s)))
            if "nothing" in s:
                rows.append(
                    (s, "forge nothing FILE", f"{CLOSED} (nothing to {s['name']})")
                )
            rows.append(
                (s, "forge escalate FILE", f"{NEEDS_HUMAN} (only after a return)")
            )
        else:
            rows.append((s, "forge accept FILE", after(s)))
            for b in backs(s):
                cmd = (
                    f"forge return {b} FILE"
                    if len(backs(s)) > 1
                    else "forge return FILE"
                )
                rows.append((s, cmd, f"{b} (returned, with your reasons)"))
    table = "\n".join(f"| {s['name']} | `{cmd}` | {to} |" for s, cmd, to in rows)
    parts.append(
        "## Your commands\n\n"
        "| step | command | the case then goes to |\n|---|---|---|\n"
        f"{table}\n\n"
        "Reading: `forge next`, `forge show`. A `FILE` is a text file you wrote under `tmp/`."
    )
    parts.append((FLOW_DIR / "roles" / "COMMON.md").read_text().strip())
    parts.append((LAB_DIR / "house-rules.md").read_text().strip())
    text = "\n\n".join(parts) + "\n"
    for k, v in fill.items():
        text = text.replace(k, v)
    print(text, end="")


def cmd_ci_run(_args) -> None:
    """Run the oldest case waiting for a script step: its checks, on the branch merged with the base branch."""
    scripted = [s["name"] for s in STEPS if s["kind"] == "judge" and s["by"] == SCRIPT]
    pend = [c for c in LEDGER.cases() if c["state"] in scripted]
    if not pend:
        print("no case waits for a script step")
        return
    case = pend[0]
    n, branch, step = case["n"], branch_of(case["n"]), STEP[case["state"]]
    repo = WORK / "repo"
    WORK.mkdir(parents=True, exist_ok=True)
    log = WORK / f"case-{n}.log"
    log.write_text("")

    def git(*a, check=True):
        return subprocess.run(
            ["git", "-C", str(repo), *a], capture_output=True, text=True, check=check
        )

    if not repo.exists():
        subprocess.run(["git", "clone", "-q", str(REPO), str(repo)], check=True)
        git("config", "user.name", SCRIPT)
        git("config", "user.email", f"{SCRIPT}@localhost.invalid")
    git("fetch", "-q", "--prune", "origin")
    git(
        "merge", "--abort", check=False
    )  # Stop 이 끊은 지난 판정의 병합이 남아 있을 수 있다
    git("checkout", "-q", "-f", "--detach", f"origin/{branch}")
    git("clean", "-qfdx")
    head = git("rev-parse", "--short", "HEAD").stdout.strip()
    rows: list[str] = []  # 결과 표의 행 — `run` 스크립트가 표준 출력에 찍은 것
    ok, dest = True, None  # dest: 실패하면 갈 곳(갈 곳이 여럿일 때 표가 정한다)
    merged = git("merge", "-q", "--no-edit", f"origin/{BASE}", check=False)
    if merged.returncode != 0:
        git("merge", "--abort", check=False)
        why = f"conflicts — rebase the branch onto {BASE}"
        rows.append(f"| merge with {BASE} | **FAIL** | `{why}` |")
        ok, dest = False, step.get("merge_back")
    else:
        given = case_facts(case, worktree=str(repo), log=str(log))
        for script, dest in (entry(x) for x in step.get("run", [])):
            why, out = run_script("run", script, given)
            if (
                why and not out
            ):  # 행을 남기지 못하고 실패했다(시간 초과 등) — 그 까닭을 행으로
                out = f"| {script} | **FAIL** | `{why}` |"
            if out:
                rows.append(out)
            if why:
                ok = False
                break  # 첫 실패에서 멈춘다
    text = (
        f"**{step['name']} result (script): {'PASS' if ok else 'FAIL'}** — "
        f"`{branch}` at `{head}`, merged with `{BASE}`\n\n"
        "| check | result | last line |\n|---|---|---|\n" + "\n".join(rows) + "\n"
    )
    if not ok:
        text += f"\nFull log on the lab machine: `{log}`\n"
    act(case, LEDGER.events(n), "accept" if ok else "return", text, SCRIPT, dest)


READERS = {
    "next": (cmd_next, (0,), ""),
    "show": (cmd_show, (0,), ""),
    "setup": (cmd_setup, (0,), ""),
    "role-text": (cmd_role_text, (0,), ""),
    "init": (cmd_init, (0,), ""),
    "todo": (cmd_todo, (0,), ""),
    "start": (cmd_start, (0,), ""),
    "status": (cmd_status, (0, 1), "[all]"),
    "ci-run": (cmd_ci_run, (0,), ""),
    "room-settings": (cmd_room_settings, (0,), ""),
    "view": (cmd_view, (0,), ""),
    "view-case": (cmd_view_case, (0,), ""),
}
VERBS = ["submit", "nothing", "escalate", "accept", "return", "drop"]


def main() -> None:
    argv = sys.argv[1:]
    if argv and argv[0] in READERS:
        fn, counts, use = READERS[argv[0]]
        if len(argv) - 1 not in counts:
            die(f"usage: forge {argv[0]} {use}".rstrip())
        fn(argv[1:])
        return
    if argv and argv[0] in VERBS:
        run_command(argv[0], argv[1:])
        return
    print("usage:", file=sys.stderr)
    for name, (_f, _n, use) in READERS.items():
        print(f"  forge {name} {use}".rstrip(), file=sys.stderr)
    print("  forge submit|nothing|escalate|accept|return|drop [FILE]", file=sys.stderr)
    print(f"  (the case comes from {CASE_ENV})", file=sys.stderr)
    sys.exit(2)
