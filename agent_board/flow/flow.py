"""flow — 흐름의 엔진. 방·사람·인스턴스가 장부와 말하는 유일한 길(`flow`)이다.

흐름은 그 폴더 `<뿌리>/<이름>/flow.json` 의 단계 목록이다(`definition`). 규칙 하나:
**단계는 일을 마치면 건을 자기 갈 곳 가운데 한 곳으로 보낸다. 곳이 하나면 그곳, 여럿이면 보내는 쪽이 적는다.**

- 건의 상태 = 단계 이름 또는 `closed`. 새 건은 첫 단계의 차례다.
- 명령: `new [<post>] FILE`(사람만, 새 건 — 글을 주면 방은 그 글의 작업 폴더의 복사본에서 시작한다. `new repo <folder> FILE` 이면
  방마다 그 git 저장소의 worktree 와 브랜치를 갖는다), `send [<step>] FILE`(그 단계의 차례인 쪽 — 모델 단계의 방 또는 사람 단계의 사람),
  `accept [FILE]`(마지막 단계의 차례인 쪽, 건을 닫는다 — 모델이면 글을 주고, 사람은 주지 않는다), `drop FILE`(사람만, 어느 상태에서든, 건을 닫는다),
  `note FILE`(사람만, 닫히지 않은 건에 의견 하나 — 건은 그 자리에 있다).
- `goal`(인스턴스만)은 목표의 모델이 쓴 일을 새 건으로 넣는다 — `new` 와 같은 건이고 장부에 까닭이 함께 남는다. 열린 건이 있으면
  거절한다. 저장소를 함께 쓰면 방들이 갈라질 브랜치와 커밋을 받는다.
- 사건 하나 = 명령 하나: `"<상태> send|accept|drop|note"`, 누가(단계 이름 또는 `human`), 어디서 어디로, 글.
- 모델이 여럿인 단계에서는 참가자의 `send` 가 `"<상태> part"` 를 적는다(누가 = `<단계>/<참가자>`). 머지(`ends: "merge"`)는
  모두 보내면 끝난다. 투표(`"vote"`)는 모두 보낸 뒤 `vote <참가자> FILE` 로 저마다 표(`"<상태> vote <참가자>"`)를 내고, 모든
  표가 하나에 갔으면 끝난다 — 아니면 다음 바퀴다(`rounds`). 끝나면 마지막 글과 같은 트랜잭션에서 `"<상태> send"` 를 적어 건을
  옮긴다. 이번에 낼 것이 다 모이기 전에는 서로의 것이 `show` 에 없다. 사람은 `pick <참가자>` 로 결과 하나를 골라 끝낼 수 있다.
- 의견과 참가자의 결과·표는 떠난 곳과 간 곳이 같다.
- 건은 `send`·`accept`·`drop` 으로만 움직인다. 방의 답을 읽어 처리하는 길은 없다.

흐름 이름·단계·참가자·건 번호는 환경 값(`FLOW_NAME`·`FLOW_STEP`·`FLOW_ENTRANT`·`FLOW_CASE`)에서만 읽는다 — 보드가 흐름의 방을 띄울 때
넣고, 사람을 대신하는 호출은 `FLOW_STEP=human`.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from string import Template

from agent_board import osdep, repo, wikis
from agent_board.flow.compare import against, capped, changes, find
from agent_board.flow.definition import (
    AT_ONCE,
    CLOSED,
    FLOW_FILE,
    HUMAN,
    MERGE,
    MODEL,
    VOTE,
    WIKI,
    closes,
    destinations,
    entrants,
    limit,
    party,
    problem,
)
from agent_board.flow.dispatch import Refused, instance
from agent_board.flow.ledger import LEDGER_FILE, PICKED, Ledger, Moved, kind, picked
from agent_board.flow.rounds import (
    BALLOT,
    NOTE,
    PART,
    Round,
    Turn,
    births,
    branch,
    files_at,
    moved,
    rounds,
    since,
    started_at,
    turn,
    visit,
    visits,
    voted_for,
)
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
SEVERAL = {  # 모델이 여럿인 단계의 방에만 더 붙는 글 — 끝내는 법마다
    MERGE: HERE / "several.md",
    VOTE: HERE / "vote.md",
}


# `common.md` 의 두 문장(방의 폴더가 무엇인가, 무엇이 다음 단계로 가나) — 글에서 시작한 건은 파일도 넘어가므로 다르다.
FOLDER = "This room's folder is yours alone, and it is removed when the task closes."
FOLDER_COPY = (
    "This room's folder holds a copy of the task's files, and it is yours alone. "
    "Work on the files here."
)
PASSES = "Other than that, only what you send with `flow send` passes between steps."
PASSES_COPY = {  # 단계의 끝내는 법(모델이 하나면 "", 건을 닫는 단계면 CLOSED) → 문장
    CLOSED: "When you close the task, this folder as you leave it is its result; "
    "a step you send it back to keeps its own folder.",
    "": "When you send the task forward, the step that gets it starts from a copy of this folder "
    "as you leave it; a step you send it back to keeps its own folder.",
    VOTE: "The step after this one starts from a copy of the folder of the result that is chosen.",
    MERGE: "Changes you make here stay here: other than the shared folder, "
    "only what you send with `flow send` passes on.",
}
# 흐름에 wiki 가 있을 때만 한 줄 더 — `$wiki` 는 그 폴더의 자리
WIKI_FOLDER = Template(
    "$wiki is the wiki's folder. It is not the flow's shared folder."
)
# 글에서 시작한 건의 방에만 한 줄 더 — 다른 모델의 것은 투표에서만 볼 때가 있다(머지는 모두 보내면 건이 떠난다)
DIFF = (
    "`flow diff` lists what this folder changes from the files the task started with."
)
DIFF_OTHERS = (
    "`flow diff <model>` lists another model's changes, once every model has sent."
)

# ── 저장소를 함께 쓰는 건의 방이 읽는 글 전부 — 바꾸면 실제 모델로 다시 잰다 ──
PASSES_REPO = {  # `PASSES_COPY` 의 자리
    CLOSED: "When you close the task, your branch is its result; "
    "a step you send it back to keeps its own.",
    "": "When you send the task forward, the step that gets it starts from your branch; "
    "a step you send it back to keeps its own.",
    VOTE: "The step after this one starts from the branch of the result that is chosen.",
    MERGE: "Your branch does not pass on: other than the shared folder, "
    "only what you send with `flow send` does.",
}
REPO = Template("""## The repository

This task works in the git repository at `$repo`.
Your branch is `$branch`. Make your worktree once, from your room's folder:

    $git worktree add "$$PWD/work" -b $branch $start

Work only inside `work/` — read there too — and commit there. Do not switch branches, and do not touch another worktree or the repository's own folder. When you send, name your branch and your last commit.""")
REPO_OTHERS = (  # 투표 단계에만 — 뒤에 다른 모델마다 명령 한 줄
    "To judge another model's result, read its diff — do not check out its branch:"
)
REPO_DIFF = Template("    git -C work diff $start $branch")
NO_BRANCH = Template(  # `flow send` 의 거절
    "your branch $branch is not in $repo yet; make your worktree first, as STEP.md says"
)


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
ORDER = list(INDEX)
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
LEDGER = Ledger(DIR / LEDGER_FILE)


# ── 차례와 명령 ─────────────────────────────────────────────────────────


def whose(state: str) -> str | None:
    """그 상태에서 움직일 쪽 — 모델 단계면 그 단계 이름(그 방), 사람 단계면 human, 닫혔으면 None."""
    if state not in STEP:
        return None
    return state if STEP[state]["by"] == MODEL else HUMAN


def goes(state: str) -> list[str]:
    return destinations(STEPS, INDEX[state])


def usage(state: str) -> str:
    """그 모델 단계를 끝내는 명령의 모양 — 곳이 여럿이면 곳을 적는다. 건을 닫는 단계면 닫는 명령이 앞이다."""
    send = "flow send <step> FILE" if len(goes(state)) > 1 else "flow send FILE"
    if not closes(STEPS, INDEX[state]):
        return send
    return f"{accept_usage(state)} or {send}" if goes(state) else accept_usage(state)


def accept_usage(state: str) -> str:
    """마지막 단계 ``state`` 가 건을 닫는 명령의 모양."""
    return "flow accept FILE" if closes(STEPS, INDEX[state]) else "flow accept"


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


@contextmanager
def writing(case: dict) -> Iterator[None]:
    """건이 지금 단계에 있는 동안의 쓰기 — 그 사이 다른 프로세스가 옮겼으면 아무것도 적지 않고 거절한다."""
    try:
        with LEDGER.at(case["n"], case["state"]):
            yield
    except Moved as e:
        die(f"case #{case['n']} became {e} meanwhile; nothing was recorded")


def record(case: dict, cmd: str, to: str, note: str) -> None:
    n, state = case["n"], case["state"]
    with writing(case):
        LEDGER.add(n, ACTOR, f"{state} {cmd}", state, to, note)
    print(f"case #{n}: {state} {cmd} — now {to}")


def refusal(case: dict, now: Turn, voting: bool) -> str | None:
    """참가자가 지금 결과(``voting`` 이면 표)를 낼 수 없는 까닭 — 낼 수 있으면 None."""
    state = case["state"]
    votes = STEP[state]["ends"] == VOTE
    if now.stuck:
        return f"{state} had {now.n} rounds without a unanimous vote; a person picks the result"
    if voting and not now.voting:
        waiting = ", ".join(now.todo)
        return f"voting opens when every model has sent (waiting for {waiting})"
    if now.voting and not voting:
        return (
            f"every model has sent for round {now.n}; vote with: flow vote <model> FILE"
        )
    if ENTRANT not in now.done:
        return None
    if voting:
        return f"this room has already voted in round {now.n}"
    if votes:
        return f"this room has already sent for round {now.n}"
    return f"this room has already sent for case #{case['n']} at {state}"


def concluded(step: dict, so_far: list[Round]) -> str | None:
    """마지막 바퀴가 단계를 끝냈으면 `send` 사건의 글 — 머지는 모두의 결과가, 투표는 몰표가 끝낸다."""
    last, total = so_far[-1], len(MODELS)
    if step["ends"] == MERGE:
        return f"Merged {total} parts." if len(last.parts) == total else None
    who = last.agreed()
    if who is None:
        return None
    won = f"Recommended: {who} — {total} of {total}, round {len(so_far)}."
    return f"{won}\n\n{last.parts[who]['note']}"


def record_share(case: dict, note: str, voted: str = "") -> None:
    """참가자 하나의 결과, 또는 ``voted`` 에게 낸 표. 그것으로 단계가 끝나면 같은 트랜잭션에서 건을 갈 곳으로 옮긴다 — 둘이
    함께 마지막 것을 내도 `send` 는 한 번이다."""
    n, state = case["n"], case["state"]
    step, (to,) = STEP[state], goes(state)
    what = f"{BALLOT} {voted}" if voted else PART
    with writing(case):
        why = refusal(case, turn(step, LEDGER.events(n)), bool(voted))
        if why:
            die(why)
        LEDGER.add(n, WHO, f"{state} {what}", state, state, note)
        events = LEDGER.events(n)
        said = concluded(step, rounds(visit(events)))
        if said:
            LEDGER.add(n, state, f"{state} send", state, to, said)
    if said:
        print(f"case #{n}: {state} send — now {to}")
    elif WHO in {e["by"] for e in turn(step, events).done.values()}:
        print(f"case #{n}: {state} {what} — waiting for the other models")
    elif voted:
        print(f"case #{n}: {state} {what} — the votes are split. Stop.")
    else:
        print(
            f"case #{n}: {state} {what} — every model has sent; votes are next. Stop."
        )


def cmd_new(args: list[str]) -> None:
    """A new task (human only): FILE's text is its body, its first line the title. Prints its number.
    With a post's id, the task's rooms start from copies of that post's folder; `copy` also records the
    folder that post was copied from. With a git repository's folder, each room works on its own branch of it."""
    if ACTOR != HUMAN:
        die("only a person starts a task (FLOW_STEP=human)")
    # 글의 id 에는 `o` 가 없다
    how = next((w for w in ("copy", "repo") if args[:1] == [w]), "")
    if len(args) not in {"copy": (4,), "repo": (3,), "": (1, 2)}[how]:
        die("usage: flow new [<post> | copy <post> <folder> | repo <folder>] FILE")
    *start, file = args[1:] if how else args
    post = "" if how == "repo" or not start else start[0]
    body = body_of(file)
    with LEDGER.writing():
        n = add_case(body, post)
        if how == "copy":
            LEDGER.copied_from(n, start[1])
        if how == "repo":
            now = repo.head(Path(start[0]))
            if now is None:
                die(
                    f"could not find the current commit of {start[0]}; it may have no commits yet"
                )
            share(n, start[0], *now)
    print(n)


def cmd_goal(args: list[str]) -> None:
    """The goal's next task (the flow's instance only): WHY is one sentence, FILE's text is the task. The rooms
    start from copies of the post, or from the given commit of the repository. Refused while a task is open."""
    if ACTOR != HUMAN:
        die("only the flow's instance adds the goal's task (FLOW_STEP=human)")
    how = next((w for w in ("copy", "repo") if args[1:2] == [w]), "")
    if len(args) != {"copy": 5, "repo": 6, "": 2}[how]:
        die(
            "usage: flow goal WHY [copy <post> <folder> | repo <folder> <branch> <commit>] FILE"
        )
    why, *start, file = args
    body = body_of(file)
    with LEDGER.writing():
        busy = LEDGER.cases()
        if busy:
            die(f"case #{busy[0]['n']} is open; the goal's next task waits for it")
        n = add_case(body, start[1] if how == "copy" else "")
        LEDGER.by_goal(n, why)
        if how == "copy":
            LEDGER.copied_from(n, start[2])
        if how == "repo":
            share(n, *start[1:])
    print(n)


def add_case(body: str, post: str) -> int:
    """새 건 — 글의 첫 줄이 제목, ``post`` 는 시작할 글의 id."""
    title = body.splitlines()[0].lstrip("#").strip()
    return LEDGER.new_case(STEPS[0]["name"], title, body, post)


def share(n: int, folder: str, start: str, commit: str) -> None:
    """새 건 ``n`` 의 방들이 저장소를 함께 쓴다 — 브랜치 ``start`` 의 ``commit`` 에서 갈라진다. 방이 만들 이름이 벌써 있으면 거절한다
    (지운 흐름의 이름을 다시 쓰면 건 번호가 1 부터다). `flow` 라는 브랜치가 있으면 git 은 `flow/…` 를 만들지 못한다."""
    names = [
        branch(NAME, n, s["name"], e)
        for s in STEPS
        if s["by"] == MODEL
        for e in entrants(s)
    ]
    for name in ("flow", *names):
        if repo.commit_of(Path(folder), name):
            die(
                f"{folder} already has the branch {name}, so this task cannot make its own. "
                "Rename or delete that branch first."
            )
    LEDGER.share(n, folder, start, commit)


def case_on_turn() -> dict:
    """지금의 건 — 이 방(또는 사람)의 차례가 아니면 거절한다."""
    case = case_now()
    state = case["state"]
    who = whose(state)
    if who is None:
        die(f"case #{case['n']} is closed")
    if ACTOR != who:
        at = "the person's turn" if who == HUMAN else f"the {state} room's turn"
        die(f"case #{case['n']} is at {state}, {at}; this is {ACTOR or 'nobody'}")
    return case


def branch_ready(case: dict) -> None:
    """저장소를 함께 쓰는 건의 방은 자기 브랜치가 있어야 건을 넘기거나 닫는다 — 없으면 다음 방이 갈라질 곳도, 결과도 없다."""
    shared = LEDGER.repo(case["n"]) if MODELS else None
    if shared:
        mine = my_branch(case["n"], ENTRANT or next(iter(MODELS)))
        if repo.commit_of(Path(shared["path"]), mine) is None:
            die(NO_BRANCH.substitute(branch=mine, repo=shared["path"]))


def cmd_send(args: list[str]) -> None:
    """Send this case on to one of the step's destinations, with what was done or why."""
    case = case_on_turn()
    state = case["state"]
    branch_ready(case)
    places = goes(state)
    if not places:
        die(f"{state} is the last step: close the task with {accept_usage(state)}")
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
        record_share(case, note)
    else:
        record(case, "send", to, note)


def cmd_vote(args: list[str]) -> None:
    """Vote for one model's result at a step that ends by vote, with the strengths, the weaknesses and why."""
    case = case_on_turn()
    votes_at(case["state"])
    if len(args) != 2:
        die("usage: flow vote <model> FILE")
    who, file = args
    one_of(case["state"], who)
    record_share(case, body_of(file), who)


def votes_at(state: str) -> None:
    if STEP[state].get("ends") != VOTE:
        die(f"{state} does not end by vote")


def one_of(state: str, who: str) -> None:
    names = entrants(STEP[state])
    if who not in names:
        die(f"{state} has {', '.join(names)}")


def cmd_pick(args: list[str]) -> None:
    """End a vote step with one model's latest result (human only) — the task goes on with it."""
    case = case_now()
    n, state = case["n"], case["state"]
    if ACTOR != HUMAN:
        die("only a person picks a result (FLOW_STEP=human)")
    if len(args) != 1:
        die("usage: flow pick <model>")
    if state == CLOSED:
        die(f"case #{n} is closed")
    votes_at(state)
    (who,), (to,) = args, goes(state)
    one_of(state, who)
    with writing(case):
        so_far = rounds(visit(LEDGER.events(n)))
        results = [r.parts[who]["note"] for r in so_far if who in r.parts]
        if not results:
            die(f"{who} has not sent a result yet")
        note = f"{PICKED}{who}.\n\n{results[-1]}"
        LEDGER.add(n, ACTOR, f"{state} send", state, to, note)
    print(f"case #{n}: {state} send — now {to}")


def cmd_accept(args: list[str]) -> None:
    """Accept the task at the last step — it closes. A model step gives FILE: what was done; a person gives nothing."""
    case = case_now()
    if case["state"] != LAST:
        die(
            f"case #{case['n']} is at {case['state']}; only the last step ({LAST}) accepts"
        )
    case_on_turn()
    n, state = case["n"], case["state"]
    if len(args) != (1 if MODELS else 0):
        die(f"usage: {accept_usage(state)}")
    branch_ready(case)
    note = body_of(args[0]) if args else "Accepted."
    with writing(case):
        LEDGER.add(n, ACTOR, f"{state} accept", state, CLOSED, note)
        # 지금의 폴더인 방이 있으면 결과로 남긴다 — 보통 글로 바꾸는 것은 인스턴스의 바퀴다(`flow result`)
        if LEDGER.files(n) and files_at(ORDER, LEDGER.events(n)):
            LEDGER.set_result(n, "")
    print(f"case #{n}: {state} accept — now {CLOSED}")


def cmd_result(args: list[str]) -> None:
    """The post an accepted task's files became (the flow's instance reports it); no POST: the room was gone."""
    case = case_now()
    if ACTOR != HUMAN:
        die("only the flow's instance reports a result (FLOW_STEP=human)")
    if len(args) > 1:
        die("usage: flow result [<post>]")
    if case["n"] not in LEDGER.unkept():
        die(f"case #{case['n']} has no result to report")
    LEDGER.set_result(case["n"], args[0] if args else None)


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


def files_of(n: int, events: list[dict]) -> dict | None:
    """글에서 시작한 건의 파일 — 고른 글, 지금의 폴더인 방(아직 고른 글이면 None), 결과인 글. 빈 방에서 시작했으면 None."""
    row = LEDGER.files(n)
    return row and {**row, "at": passed_on(events)}


def passed_on(events: list[dict]) -> dict | None:
    """지금의 폴더(저장소 건이면 지금의 브랜치)인 방."""
    at = files_at(ORDER, events)
    return at and dict(zip(("step", "entrant", "since"), at, strict=True))


def branch_of(n: int, events: list[dict], step: str, entrant: str, since: int) -> str:
    """그 방(``since`` 는 `rounds.since`)의 브랜치."""
    born = births(ORDER, step, events)
    # 뒤로 처음 온 단계의 방은 `since` 가 0 이다 — 첫 방
    return branch(NAME, n, step, entrant, born.index(since) + 1 if since in born else 1)


def repo_of(n: int, events: list[dict]) -> dict | None:
    """저장소를 함께 쓰는 건의 저장소 — 경로, 갈라진 브랜치와 커밋, 지금의 브랜치(``now``, 아직 시작한 커밋이면 None)와 그
    방(``at``). 그런 건이 아니면 None."""
    row = LEDGER.repo(n)
    at = passed_on(events)
    return row and {**row, "at": at, "now": at and branch_of(n, events, **at)}


def branches(n: int, events: list[dict]) -> list[dict]:
    """건이 지나온 단계들의 브랜치 전부 ``{who, branch}`` — 정의의 순서로, 한 단계 안에서는 방이 생긴 순서로."""
    return [
        {"who": party(s, e), "branch": branch(NAME, n, s["name"], e, nth)}
        for s in STEPS
        if s["by"] == MODEL
        for nth, _born in enumerate(births(ORDER, s["name"], events), 1)
        for e in entrants(s)
    ]


def noted(events: list[dict]) -> bool:
    """건이 지금 단계에 온 뒤에 의견이 하나라도 있는가."""
    return any(kind(e) == NOTE for e in visit(events))


def line_for(case: dict, events: list[dict]) -> str:
    """`next` 의 한 줄 — 어느 단계, 건, 처음인지, (투표면 몇째 바퀴인지,) 끝내는 명령."""
    state = case["state"]
    k = sum(1 for e in events if e["from_state"] == state and moved(e))
    when = "first time" if not k else f"back here after {k} earlier time(s)"
    head = f"STEP {state} — case #{case['n']} {case['title']}; {when}"
    now = turn(STEP[state], events)
    at = f"; round {now.n} of {limit(STEP[state])} — "
    if now.voting:
        return f"{head}{at}read every result with: flow show, then vote with: flow vote <model> FILE"
    if now.n > 1:
        return (
            f"{head}{at}read the votes with: flow show, fix what was pointed out "
            f"and send again with: {usage(state)}"
        )
    return f"{head}. Read it with: flow show. Finish with: {usage(state)}"


def cmd_next(_args) -> None:
    """What this room must do now for its case — one line, or NOTHING."""
    case = case_now()
    if whose(case["state"]) != ACTOR:
        print(
            f"NOTHING — case #{case['n']} is {case['state']}; it is not this room's turn. Stop."
        )
        return
    events = LEDGER.events(case["n"])
    now = turn(STEP[case["state"]], events)
    why = None
    if now.stuck:
        why = "waiting for a person to pick the result"
    elif ENTRANT in now.done:
        did = "voted" if now.voting else "sent"
        why = f"this room has {did}, waiting for the other models"
    if why:
        print(f"NOTHING — case #{case['n']} is {case['state']}; {why}. Stop.")
        return
    print(line_for(case, events))


def gathering(case: dict, events: list[dict]) -> Turn | None:
    """건의 단계가 지금 모으는 중인 것(결과, 또는 표) — 다 모이기 전에는 남의 것을 방에 보이지 않는다(한 줄기로 쏠리지
    않게). 숨길 것이 없으면 None: 사람이 묻거나, 모델 단계가 아니거나, 상한까지 갔다."""
    if ACTOR == HUMAN or whose(case["state"]) not in STEP:
        return None
    now = turn(STEP[case["state"]], events)
    return None if now.stuck else now


def cmd_show(_args) -> None:
    """The task and everything written so far (who, from where to where, what)."""
    case = case_now()
    events = LEDGER.events(case["n"])
    now = gathering(case, events)
    hidden = [e["id"] for e in now.done.values() if e["by"] != WHO] if now else []
    print(f"# case #{case['n']} {case['title']}\nnow at: {case['state']}\n")
    print(f"## The task\n{case['body']}")
    for e in events:
        if e["id"] in hidden:
            continue
        print(
            f"\n## {e['by']} — {e['name']} ({e['from_state']} → {e['to_state']}, {e['at']})\n{e['note']}"
        )


def folders(n: int) -> dict:
    """건의 폴더들 — 흐름 인스턴스에 묻는다(경로는 보드만 안다)."""
    try:
        return instance(NAME, f"/api/case/{n}/folders")
    except Refused as e:
        if str(e) == "HTTP 404":  # 까닭이 없는 404 — 이 요청을 모르는 옛 판이다
            die("the flow's instance is from an older version and cannot compare")
        die(f"the flow's instance answered: {e}")
    except (OSError, ValueError):
        die("the flow's instance is not answering; try again in a minute")


def cmd_diff(args: list[str]) -> None:
    """What a room's folder changes from the post the case started from: the changed files, or one file's diff."""
    if not MODELS:
        die("flow diff is for a model step's room (FLOW_STEP)")
    case = case_now()
    n = case["n"]
    if LEDGER.files(n) is None:
        die(f"case #{n} did not start from a post, so there is nothing to compare with")
    if case["state"] == CLOSED:
        die(f"case #{n} is closed")
    me = ENTRANT or next(iter(MODELS))
    if len(args) == 2:
        who, file = args
        one_of(ACTOR, who)
    else:  # 인자 하나는 참가자의 이름이거나 파일이다
        one = args[0] if args else me
        who, file = (one, "") if one in MODELS else (me, one)
    now = gathering(case, LEDGER.events(n))
    # 폴더는 결과의 것이다 — 표를 모으는 동안에는 결과가 다 모여 있다
    if who != me and now and case["state"] == ACTOR and not now.voting:
        waiting = ", ".join(now.todo)
        die(
            f"another model's changes are shown when every model has sent (waiting for {waiting})"
        )
    told = folders(n)
    source = told["source"]
    if source is None:
        die(
            f"the post case #{n} started from is gone, so there is nothing to compare with"
        )
    there = [
        r["workspace"]
        for r in told["rooms"]
        if (r["step"], r["entrant"]) == (ACTOR, who)
    ]
    if not there:
        die(f"{party(STEP[ACTOR], who)} has no room now")
    try:
        found = changes(Path(source["workspace"]), Path(there[0]))
    except OSError as e:
        die(f"cannot compare the folders: {e}")
    if file:
        change = find(found, file)
        if change is None:
            models = f"a model here ({', '.join(MODELS)}) or " if len(args) == 1 else ""
            die(f'"{file}" is not {models}a changed file; flow diff lists them')
        rows, left = capped(change.diff())
    else:
        print(against(source["title"]))
        shown, left = capped(found)
        rows = [f"{c.kind:<8}  {c.path}  {c.size()}" for c in shown]
    print("\n".join([*(rows or ["No files changed."]), *([left] if left else [])]))


def cmd_status(args) -> None:
    """Open cases; with `all`, closed ones too."""
    if args not in ([], ["all"]):
        die("usage: flow status [all]")
    for c in LEDGER.cases(closed=bool(args)):
        print(f"#{c['n']} {c['state']:<20} {c['title']}")


def cmd_todo(_args) -> None:
    """Open cases at a model step, oldest first: CASE STEP <what next says>.
    At a step with several models, one line for each that has something to send or vote on now: STEP is STEP/A, STEP/B…"""
    for c in LEDGER.cases():
        if whose(c["state"]) in STEP:
            step = STEP[c["state"]]
            events = LEDGER.events(c["n"])
            for e in turn(step, events).todo:
                print(f"{c['n']} {party(step, e)} {line_for(c, events)}")


def line() -> dict:
    """이 방의 모델 줄(`models` 의 하나)."""
    return MODELS[ENTRANT] if ENTRANT else next(iter(MODELS.values()))


def several_text(ends: str) -> str:
    text = Template(SEVERAL[ends].read_text(encoding="utf-8"))
    return text.substitute(entrant=ENTRANT).strip()


def my_branch(n: int, entrant: str) -> str:
    """이 방의 단계에서, 참가자 ``entrant`` 의 지금 방의 브랜치."""
    nth = len(births(ORDER, ACTOR, LEDGER.events(n)))
    return branch(NAME, n, ACTOR, entrant, nth)


def repo_text(shared: dict) -> str:
    """저장소를 함께 쓰는 건의 방이 읽는 절 — 이름과 시작점은 채워 넣은 글자다. 투표 단계면 다른 모델의 결과를 읽는 명령도."""
    events = LEDGER.events(CASE)
    came = started_at(ORDER, ACTOR, events)
    start = branch_of(CASE, events, *came) if came else shared["start"]
    me = ENTRANT or next(iter(MODELS))
    text = REPO.substitute(
        repo=shared["path"],
        git=repo.git(shared["path"]),
        branch=my_branch(CASE, me),
        start=start,
    )
    if STEP[ACTOR].get("ends") != VOTE:
        return text
    diffs = [
        REPO_DIFF.substitute(start=start, branch=my_branch(CASE, e))
        for e in MODELS
        if e != me
    ]
    return "\n".join([text, "", REPO_OTHERS, "", *diffs])


def cmd_step_text(_args) -> None:
    """이 방의 STEP.md — ① 단계의 프롬프트 ② 이 모델의 관점(있으면) ③ 명령 표(갈 곳마다 한 줄) ④ 공통 글(저장소를 함께 쓰면 그
    절, 여럿이면 한 문단 더) ⑤ 흐름의 rules."""
    if not MODELS:
        die("step-text is for a model step's room (FLOW_STEP)")
    several = len(MODELS) > 1
    ends = STEP[ACTOR].get("ends", "")
    copied = CASE is not None and LEDGER.files(CASE) is not None
    shared = None if CASE is None else LEDGER.repo(CASE)
    closing = closes(STEPS, INDEX[ACTOR])
    how = CLOSED if closing else ends
    folder, passes = FOLDER, PASSES_REPO[how] if shared else PASSES
    if copied:
        passes = PASSES_COPY[how]
        others = f" {DIFF_OTHERS}" if ends == VOTE else ""
        folder = f"{FOLDER_COPY}\n- {DIFF}{others}"
    if WIKI in FLOW:
        wiki = WIKI_FOLDER.substitute(wiki=wikis.root() / FLOW[WIKI])
        passes = f"{wiki}\n- {passes}"
    places = goes(ACTOR)
    head = "the task then goes to"
    if ends == VOTE:
        head = "what it is"
        rows = (
            "| `flow send FILE` | your result for this round |\n"
            "| `flow vote <model> FILE` | your vote for one result, after every model has sent; "
            f"when every vote is for the same one, it goes on to {places[0]} |"
        )
    elif len(places) == 1:
        when = ", when every model has sent" if several else ""
        rows = f"| `flow send FILE` | {places[0]}{when} |"
    else:
        rows = "\n".join(f"| `flow send {p} FILE` | {p} |" for p in places)
    if closing:
        rows = f"| `{accept_usage(ACTOR)}` | the task closes |\n{rows}".rstrip()
    angle = str(line().get("angle") or "").strip()
    parts = [
        STEP[ACTOR]["prompt"].strip(),
        *([f"## Your angle\n\n{angle}"] if angle else []),
        f"## Your commands\n\n| command | {head} |\n|---|---|\n{rows}",
        Template(COMMON.read_text(encoding="utf-8"))
        .substitute(shared=str(SHARED), folder=folder, passes=passes)
        .strip(),
        *([repo_text(shared)] if shared else []),
        *([several_text(ends)] if several else []),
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
    by_goal = LEDGER.goal_cases()

    def brief(c: dict) -> dict:
        ai = {"ai": True} if c["n"] in by_goal else {}  # 목표의 모델이 만든 건
        return {"n": c["n"], "title": c["title"], "state": c["state"], **ai}

    def open_brief(c: dict, step: dict) -> dict:
        # 의견 칩은 열린 건에만 — 닫힌 건(done)은 쌓이기만 하니 그 사건을 읽지 않는다
        events = LEDGER.events(c["n"])
        out = {**brief(c), "noted": noted(events)}
        # 단계마다 지금 맞는 방의 `since` — 그 밖의 방은 바퀴가 지운다
        fresh = {s: since(ORDER, s, events) for s in ORDER}
        files, shared = files_of(c["n"], events), repo_of(c["n"], events)
        if files:
            out["files"] = {**files, "since": fresh}
        if shared:
            out["repo"] = {**shared, "since": fresh}
        if len(step.get("models", [])) > 1:
            now = turn(step, events)
            # 지금 낼 것을 낸 참가자들, 남은 참가자에게 `next` 가 하는 말
            out["sent"] = [e for e in entrants(step) if e in now.done]
            out["next"] = line_for(c, events)
            if step["ends"] == VOTE:
                out.update(round=now.n, rounds=limit(step), voting=now.voting)
                out["pick"] = now.stuck  # 상한까지 몰표가 없다 — 사람이 고른다
        return out

    steps = [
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
    ]

    last = LEDGER.last_folder()
    view = {
        "name": NAME,
        **({"last_folder": last} if last else {}),  # 새 일 칸의 시작값
        "running": (DIR / "state" / "started").is_file(),
        "shared": str(SHARED),
        "steps": steps,
        "done": [brief(c) for c in cases if c["state"] == CLOSED],
        "open": len(open_),
        # 사람 단계의 건과, 사람이 결과를 골라야 하는 건
        "need_you": sum(
            s["by"] == HUMAN or c.get("pick", False) for s in steps for c in s["cases"]
        ),
    }
    if AT_ONCE in FLOW:
        view[AT_ONCE] = FLOW[AT_ONCE]
    unkept = LEDGER.unkept()
    if unkept:  # Accept 했고 그 방을 아직 보통 글로 바꾸지 않은 건
        view["accepted"] = [
            {**brief(c), "files": files_of(c["n"], LEDGER.events(c["n"]))}
            for c in cases
            if c["n"] in unkept
        ]
    print(json.dumps(view))


def votes_of(step: dict, state: str, events: list[dict]) -> dict | None:
    """투표 단계 ``step`` 의 바퀴들 — 건이 거기 있으면 이번 방문(``now``), 떠났으면 마지막 방문. 거기 온 적이 없으면 None."""
    stays = visits(events)
    here = [s for s in stays[:-1] if s[-1]["from_state"] == step["name"]]
    now = turn(step, events) if state == step["name"] else None
    if now is None and not here:
        return None
    stay = stays[-1] if now else here[-1]
    so_far = rounds(stay)
    voted = [r for r in so_far if r.votes]
    return {
        "step": step["name"],
        "results": sorted({who for r in so_far for who in r.parts}),
        "rounds": [{who: voted_for(e) for who, e in r.votes.items()} for r in so_far],
        # 마지막으로 표가 나온 바퀴 — 결과마다의 표의 수, 표의 글, 몰표를 받은 결과
        "tally": voted[-1].tally() if voted else {},
        "said": {w: e["note"] for w, e in voted[-1].votes.items()} if voted else {},
        "recommended": voted[-1].agreed() if voted else None,
        "picked": None if now else picked(stay[-1]),
        "now": now
        and {
            "round": now.n,
            "rounds": limit(step),
            "voting": now.voting,
            "stuck": now.stuck,
        },
    }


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
    why = LEDGER.goal_why(case["n"])
    if why is not None:  # 목표의 모델이 만든 건
        view["goal"] = why
    files = files_of(case["n"], events)
    if files:
        view["files"] = files
    shared = repo_of(case["n"], events)
    if shared:
        view["repo"] = {**shared, "branches": branches(case["n"], events)}
    ballots = [s for s in STEPS if s.get("ends") == VOTE]
    if ballots:
        found = [votes_of(s, state, events) for s in ballots]
        view["votes"] = [v for v in found if v]
    print(json.dumps(view))


READERS = {
    "next": (cmd_next, (0,), ""),
    "show": (cmd_show, (0,), ""),
    "diff": (cmd_diff, (0, 1, 2), "[<model>] [FILE]"),
    "status": (cmd_status, (0, 1), "[all]"),
    "todo": (cmd_todo, (0,), ""),
    "view": (cmd_view, (0,), ""),
    "view-case": (cmd_view_case, (0,), ""),
    "step-text": (cmd_step_text, (0,), ""),
    "room-settings": (cmd_room_settings, (0,), ""),
}
VERBS = {
    "new": cmd_new,
    "goal": cmd_goal,
    "send": cmd_send,
    "vote": cmd_vote,
    "pick": cmd_pick,
    "accept": cmd_accept,
    "drop": cmd_drop,
    "note": cmd_note,
    "result": cmd_result,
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
        "  flow new [<post> | copy <post> <folder> | repo <folder>] FILE | goal WHY [copy <post> <folder> | repo <folder> <branch> <commit>] FILE | send [<step>] FILE | vote <model> FILE | pick <model> | accept [FILE] | drop FILE | note FILE",
        file=sys.stderr,
    )
    print(
        f"  (the case comes from {CASE_ENV}, who you are from {STEP_ENV})",
        file=sys.stderr,
    )
    sys.exit(2)
