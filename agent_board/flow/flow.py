"""flow — 흐름의 엔진. 방·사람·인스턴스가 장부와 말하는 유일한 길(`flow`)이다.

흐름은 그 폴더 `<뿌리>/<이름>/flow.json` 의 단계 목록이다(`definition`). 규칙 하나:
**단계는 일을 마치면 건을 자기 갈 곳 가운데 한 곳으로 보낸다. 곳이 하나면 그곳, 여럿이면 보내는 쪽이 적는다.**

- 건의 상태 = 단계 이름 또는 `closed`. 새 건은 첫 단계의 차례다.
- 명령: `new FILE`(사람만, 새 건), `send [<step>] FILE`(그 단계의 차례인 쪽 — 모델 단계의 방 또는 사람 단계의 사람),
  `accept`(사람만, 마지막 단계에서, 건을 닫는다), `drop FILE`(사람만, 어느 상태에서든, 건을 닫는다),
  `note FILE`(사람만, 닫히지 않은 건에 의견 하나 — 건은 그 자리에 있다).
- 사건 하나 = 명령 하나: `"<상태> send|accept|drop|note"`, 누가(단계 이름 또는 `human`), 어디서 어디로, 글.
- 모델이 여럿인 단계(`ends: "merge"`)에서는 참가자의 `send` 가 `"<상태> part"` 를 적고(누가 = `<단계>/<참가자>`), 이번
  방문에 모두 보냈으면 같은 트랜잭션에서 `"<상태> send"` 를 적어 건을 옮긴다. 다 모이기 전에는 서로의 글이 `show` 에 없다.
- 의견과 참가자의 글은 떠난 곳과 간 곳이 같다.
- 건은 `send`·`accept`·`drop` 으로만 움직인다. 방의 답을 읽어 처리하는 길은 없다.

흐름 이름·단계·참가자·건 번호는 환경 값(`FLOW_NAME`·`FLOW_STEP`·`FLOW_ENTRANT`·`FLOW_CASE`)에서만 읽는다 — 보드가 흐름의 방을 띄울 때
넣고, 사람을 대신하는 호출은 `FLOW_STEP=human`.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from string import Template

from agent_board import osdep
from agent_board.flow.definition import (
    CLOSED,
    FLOW_FILE,
    HUMAN,
    MODEL,
    destinations,
    entrants,
    is_note,
    is_part,
    moved,
    party,
    problem,
    sent,
    visit,
)
from agent_board.flow.ledger import Ledger, Moved
from agent_board.flow_env import (
    CASE_ENV,
    ENTRANT_ENV,
    FLOWS_ENV,
    NAME_ENV,
    SHARED_DIR,
    STEP_ENV,
)

HERE = Path(__file__).resolve().parent
COMMON = HERE / "common.md"  # 모든 방의 STEP.md 에 붙는 공통 글
SEVERAL = HERE / "several.md"  # 모델이 여럿인 단계의 방에만 더 붙는 글


def die(msg: str) -> None:
    print(f"flow: {msg}", file=sys.stderr)
    sys.exit(2)


if not os.environ.get(FLOWS_ENV):
    die(f"{FLOWS_ENV} is not set (the folder that holds the flows)")
FLOWS_ROOT = Path(os.environ[FLOWS_ENV])
NAME = os.environ.get(NAME_ENV, "")
DIR = FLOWS_ROOT / NAME
if not NAME or not (DIR / FLOW_FILE).is_file():
    die(f"no flow named {NAME!r} ({NAME_ENV}); flows are in {FLOWS_ROOT}")
try:
    FLOW = json.loads((DIR / FLOW_FILE).read_text(encoding="utf-8"))
except ValueError as e:
    die(f"{DIR / FLOW_FILE} is not JSON: {e}")
_why = problem(FLOW)
if _why:
    die(f"{DIR / FLOW_FILE}: {_why}")
STEPS = FLOW["steps"]
STEP = {s["name"]: s for s in STEPS}
INDEX = {s["name"]: i for i, s in enumerate(STEPS)}
LAST = STEPS[-1]["name"]
SHARED = (
    DIR / SHARED_DIR
)  # 흐름의 공용 폴더 — 모든 단계·모든 건이 함께 쓰고, 건이 닫혀도 남는다(엔진은 읽지 않는다)

ACTOR = os.environ.get(STEP_ENV, "")  # 단계 이름(그 단계의 방) 또는 human
if ACTOR and ACTOR != HUMAN and ACTOR not in STEP:
    die(f"unknown step {ACTOR!r} ({STEP_ENV}); the steps are {', '.join(STEP)}")
# 모델 단계의 방이면 그 참가자(`A`·`B`…). 모델이 하나인 단계는 없어도 된다 — 그 하나다
ENTRANT = os.environ.get(ENTRANT_ENV, "")
MODELS = entrants(STEP[ACTOR]) if ACTOR in STEP and STEP[ACTOR]["by"] == MODEL else {}
if MODELS and ENTRANT not in MODELS and (ENTRANT or len(MODELS) > 1):
    die(f"unknown model {ENTRANT!r} ({ENTRANT_ENV}); {ACTOR} has {', '.join(MODELS)}")
WHO = party(STEP[ACTOR], ENTRANT) if MODELS else ACTOR  # 사건의 `by`
_case = os.environ.get(CASE_ENV, "")
if _case and not _case.isdigit():
    die(f"the case number ({CASE_ENV}) is not a number: {_case!r}")
CASE = int(_case) if _case else None
LEDGER = Ledger(DIR / "state" / "ledger.db")


# ── 차례와 명령 ─────────────────────────────────────────────────────────


def whose(state: str) -> str | None:
    """그 상태에서 움직일 쪽 — 모델 단계면 그 단계 이름(그 방), 사람 단계면 human, 닫혔으면 None."""
    if state not in STEP:
        return None
    return state if STEP[state]["by"] == MODEL else HUMAN


def goes(state: str) -> list[str]:
    return destinations(STEPS, INDEX[state])


def usage(state: str) -> str:
    """그 단계의 `send` 의 모양 — 곳이 여럿이면 곳을 적는다."""
    return "flow send <step> FILE" if len(goes(state)) > 1 else "flow send FILE"


def body_of(path: str) -> str:
    try:
        text = Path(path).read_text(encoding=osdep.TEXT_ENCODING).strip()
    except OSError as e:
        die(f"cannot read {path}: {e}")
    if not text:
        die(f"{path} is empty")
    return text


def case_now() -> dict:
    if CASE is None:
        die(f"there is no case here ({CASE_ENV})")
    case = LEDGER.case(CASE)
    if case is None:
        die(f"there is no case #{CASE}")
    return case


def record(case: dict, cmd: str, to: str, note: str) -> None:
    n, state = case["n"], case["state"]
    try:
        with LEDGER.at(n, state):
            LEDGER.add(n, ACTOR, f"{state} {cmd}", state, to, note)
    except Moved as e:
        die(f"case #{n} became {e} meanwhile; nothing was recorded")
    print(f"case #{n}: {state} {cmd} — now {to}")


def record_part(case: dict, to: str, note: str) -> None:
    """참가자 하나의 글 — 이번 방문에 모두 보냈으면 같은 트랜잭션에서 건을 ``to`` 로 옮긴다(둘이 함께 마지막 글을 보내도
    `send` 는 한 번이다)."""
    n, state = case["n"], case["state"]
    already = f"this room has already sent for case #{n} at {state}"
    try:
        with LEDGER.at(n, state):
            have = sent(LEDGER.events(n))
            if WHO in have:
                die(already)
            LEDGER.add(n, WHO, f"{state} part", state, state, note)
            last = len(have) + 1 == len(MODELS)
            if last:
                said = f"Merged {len(MODELS)} parts."
                LEDGER.add(n, state, f"{state} send", state, to, said)
    except Moved as e:
        die(f"case #{n} became {e} meanwhile; nothing was recorded")
    if last:
        print(f"case #{n}: {state} send — now {to}")
    else:
        print(f"case #{n}: {state} part — waiting for the other models")


def cmd_new(args: list[str]) -> None:
    """A new task (human only): FILE's text is its body, its first line the title. Prints its number."""
    if ACTOR != HUMAN:
        die("only a person starts a task (FLOW_STEP=human)")
    if len(args) != 1:
        die("usage: flow new FILE")
    body = body_of(args[0])
    title = body.splitlines()[0].lstrip("#").strip()
    print(LEDGER.new_case(STEPS[0]["name"], title, body))


def cmd_send(args: list[str]) -> None:
    """Send this case on to one of the step's destinations, with what was done or why."""
    case = case_now()
    state = case["state"]
    who = whose(state)
    if who is None:
        die(f"case #{case['n']} is closed")
    if ACTOR != who:
        turn = "the person's turn" if who == HUMAN else f"the {state} room's turn"
        die(f"case #{case['n']} is at {state}, {turn}; this is {ACTOR or 'nobody'}")
    places = goes(state)
    if not places:
        die(f"{state} is the last step: accept the task or drop it")
    if len(args) == 2:
        to, file = args
    elif len(args) == 1 and len(places) == 1:
        to, file = places[0], args[0]
    else:
        to, file = None, None
    if to not in places:
        said = f"{to!r} is not one of them" if to else "it names none"
        die(
            f"{state} sends to one of: {', '.join(places)} — name it: flow send <step> FILE ({said})"
        )
    note = body_of(file)
    if len(MODELS) > 1:
        record_part(case, to, note)
    else:
        record(case, "send", to, note)


def cmd_accept(args: list[str]) -> None:
    """Accept the task at the last step (human only) — it closes."""
    case = case_now()
    if ACTOR != HUMAN:
        die("only a person accepts a task (FLOW_STEP=human)")
    if args:
        die("usage: flow accept")
    if case["state"] != LAST:
        die(
            f"case #{case['n']} is at {case['state']}; only the last step ({LAST}) accepts"
        )
    record(case, "accept", CLOSED, "Accepted.")


def cmd_drop(args: list[str]) -> None:
    """Drop the task wherever it is (human only) — it closes, with the reason."""
    case = case_now()
    if ACTOR != HUMAN:
        die("only a person drops a task (FLOW_STEP=human)")
    if len(args) != 1:
        die("usage: flow drop FILE")
    if case["state"] == CLOSED:
        die(f"case #{case['n']} is closed")
    record(case, "drop", CLOSED, body_of(args[0]))


def cmd_note(args: list[str]) -> None:
    """Add a note to the task where it is (human only) — it does not move."""
    case = case_now()
    if ACTOR != HUMAN:
        die("only a person adds a note (FLOW_STEP=human)")
    if len(args) != 1:
        die("usage: flow note FILE")
    if case["state"] == CLOSED:
        die(f"case #{case['n']} is closed")
    record(case, "note", case["state"], body_of(args[0]))


# ── 읽기 ───────────────────────────────────────────────────────────────


def noted(events: list[dict]) -> bool:
    """건이 지금 단계에 온 뒤에 의견이 하나라도 있는가."""
    return any(is_note(e) for e in visit(events))


def line_for(case: dict, events: list[dict]) -> str:
    """`next` 의 한 줄 — 어느 단계, 건, 처음인지, 끝내는 명령."""
    state = case["state"]
    k = sum(1 for e in events if e["from_state"] == state and moved(e))
    when = "first time" if not k else f"back here after {k} earlier time(s)"
    return (
        f"STEP {state} — case #{case['n']} {case['title']}; {when}. "
        f"Read it with: flow show. Finish with: {usage(state)}"
    )


def cmd_next(_args) -> None:
    """What this room must do now for its case — one line, or NOTHING."""
    case = case_now()
    if whose(case["state"]) != ACTOR:
        print(
            f"NOTHING — case #{case['n']} is {case['state']}; it is not this room's turn. Stop."
        )
        return
    events = LEDGER.events(case["n"])
    if WHO in sent(events):
        print(
            f"NOTHING — case #{case['n']} is {case['state']}; this room has sent, "
            "waiting for the other models. Stop."
        )
        return
    print(line_for(case, events))


def cmd_show(_args) -> None:
    """The task and everything written so far (who, from where to where, what)."""
    case = case_now()
    events = LEDGER.events(case["n"])
    # 다 모이기 전에는 다른 참가자의 글을 방에 보이지 않는다(사람은 본다) — 한 줄기로 쏠리지 않게
    hidden = (
        []
        if ACTOR == HUMAN
        else [e["id"] for e in visit(events) if is_part(e) and e["by"] != WHO]
    )
    print(f"# case #{case['n']} {case['title']}\nnow at: {case['state']}\n")
    print(f"## The task\n{case['body']}")
    for e in events:
        if e["id"] in hidden:
            continue
        print(
            f"\n## {e['by']} — {e['name']} ({e['from_state']} → {e['to_state']}, {e['at']})\n{e['note']}"
        )


def cmd_status(args) -> None:
    """Open cases; with `all`, closed ones too."""
    if args not in ([], ["all"]):
        die("usage: flow status [all]")
    for c in LEDGER.cases(closed=bool(args)):
        print(f"#{c['n']} {c['state']:<20} {c['title']}")


def cmd_todo(_args) -> None:
    """Open cases at a model step, oldest first: CASE STEP <what next says>.
    At a step with several models, one line for each that has not sent: STEP is STEP/A, STEP/B…"""
    for c in LEDGER.cases():
        if whose(c["state"]) in STEP:
            step = STEP[c["state"]]
            events = LEDGER.events(c["n"])
            for name in (party(step, e) for e in entrants(step)):
                if name not in sent(events):
                    print(f"{c['n']} {name} {line_for(c, events)}")


def line() -> dict:
    """이 방의 모델 줄(`models` 의 하나)."""
    return MODELS[ENTRANT] if ENTRANT else next(iter(MODELS.values()))


def cmd_step_text(_args) -> None:
    """이 방의 STEP.md — ① 단계의 프롬프트 ② 이 모델의 관점(있으면) ③ 명령 표(갈 곳마다 한 줄) ④ 공통 글(여럿이면 한 문단
    더) ⑤ 흐름의 rules."""
    if not MODELS:
        die("step-text is for a model step's room (FLOW_STEP)")
    several = len(MODELS) > 1
    places = goes(ACTOR)
    if len(places) == 1:
        when = ", when every model has sent" if several else ""
        rows = f"| `flow send FILE` | {places[0]}{when} |"
    else:
        rows = "\n".join(f"| `flow send {p} FILE` | {p} |" for p in places)
    angle = str(line().get("angle") or "").strip()
    parts = [
        STEP[ACTOR]["prompt"].strip(),
        *([f"## Your angle\n\n{angle}"] if angle else []),
        "## Your commands\n\n| command | the task then goes to |\n|---|---|\n" + rows,
        Template(COMMON.read_text(encoding="utf-8"))
        .substitute(shared=str(SHARED))
        .strip(),
        *([SEVERAL.read_text(encoding="utf-8").strip()] if several else []),
    ]
    if str(FLOW.get("rules", "")).strip():
        parts.append("## Rules for every step\n\n" + FLOW["rules"].strip())
    print("\n\n".join(parts) + "\n", end="")


def cmd_room_settings(_args) -> None:
    """This room's settings for the board, on one line: ENDPOINT MODEL THINKING."""
    if not MODELS:
        die("room-settings is for a model step (FLOW_STEP)")
    s = line()
    print(f"{s['endpoint']} {s['model']} {s.get('thinking') or 'off'}")


def cmd_view(_args) -> None:
    """The flow at a glance as JSON — the instance draws its screen and /api/state from it."""
    cases = LEDGER.cases(closed=True)
    open_ = [c for c in cases if c["state"] != CLOSED]

    def brief(c: dict) -> dict:
        return {"n": c["n"], "title": c["title"], "state": c["state"]}

    def open_brief(c: dict, step: dict) -> dict:
        # 의견 칩은 열린 건에만 — 닫힌 건(done)은 쌓이기만 하니 그 사건을 읽지 않는다
        events = LEDGER.events(c["n"])
        out = {**brief(c), "noted": noted(events)}
        if len(step.get("models", [])) > 1:  # 이번 방문에 보낸 참가자들
            out["sent"] = [e for e in entrants(step) if party(step, e) in sent(events)]
        return out

    view = {
        "name": NAME,
        "running": (DIR / "state" / "started").is_file(),
        "shared": str(SHARED),
        "steps": [
            {
                "name": s["name"],
                "by": s["by"],
                "models": s.get("models", []),
                "ends": s.get("ends", ""),
                "prompt": s.get("prompt", ""),
                "to": goes(s["name"]),
                "cases": [open_brief(c, s) for c in open_ if c["state"] == s["name"]],
            }
            for s in STEPS
        ],
        "done": [brief(c) for c in cases if c["state"] == CLOSED],
        "open": len(open_),
        "need_you": sum(1 for c in open_ if whose(c["state"]) == HUMAN),
    }
    print(json.dumps(view))


def cmd_view_case(_args) -> None:
    """One case as JSON: the task, what was written, and what the person may do now."""
    case = case_now()
    state = case["state"]
    human = whose(state) == HUMAN
    events = LEDGER.events(case["n"])
    view = {
        **case,
        "events": events,
        "noted": noted(events),
        "human": human,  # 사람의 차례인가 — 갈 곳마다 Send 버튼, 마지막이면 Accept
        "sends": goes(state) if human else [],
        "accept": human and state == LAST,
        "closed": state == CLOSED,
    }
    print(json.dumps(view))


READERS = {
    "next": (cmd_next, (0,), ""),
    "show": (cmd_show, (0,), ""),
    "status": (cmd_status, (0, 1), "[all]"),
    "todo": (cmd_todo, (0,), ""),
    "view": (cmd_view, (0,), ""),
    "view-case": (cmd_view_case, (0,), ""),
    "step-text": (cmd_step_text, (0,), ""),
    "room-settings": (cmd_room_settings, (0,), ""),
}
VERBS = {
    "new": cmd_new,
    "send": cmd_send,
    "accept": cmd_accept,
    "drop": cmd_drop,
    "note": cmd_note,
}


def main() -> None:
    argv = sys.argv[1:]
    if argv and argv[0] in READERS:
        fn, counts, use = READERS[argv[0]]
        if len(argv) - 1 not in counts:
            die(f"usage: flow {argv[0]} {use}".rstrip())
        fn(argv[1:])
        return
    if argv and argv[0] in VERBS:
        VERBS[argv[0]](argv[1:])
        return
    print("usage:", file=sys.stderr)
    for name, (_f, _n, use) in READERS.items():
        print(f"  flow {name} {use}".rstrip(), file=sys.stderr)
    print(
        "  flow new FILE | send [<step>] FILE | accept | drop FILE | note FILE",
        file=sys.stderr,
    )
    print(
        f"  (the case comes from {CASE_ENV}, who you are from {STEP_ENV})",
        file=sys.stderr,
    )
    sys.exit(2)
