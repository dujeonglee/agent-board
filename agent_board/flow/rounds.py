"""rounds — 장부의 사건을 읽는 규칙. 부수효과가 없다(엔진과 인스턴스의 화면이 함께 쓴다).

사건의 이름은 `"<상태> <종류>"` 다(단계 이름에는 빈칸이 없다). 표만 뒤에 누구에게 냈는지가 붙는다 — `"<상태> vote B"`.

모델이 여럿인 단계는 **바퀴**를 돈다: 모두가 결과(`part`)를 낸다 → 모두가 표(`vote`)를 낸다. 머지는 바퀴가 하나이고 표가
없는 것이다. 지금이 몇째 바퀴이고 무엇을 낼 때인지는 언제나 이번 방문의 사건에서 센다(:func:`turn`) — 따로 적어 두지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agent_board.flow.definition import HUMAN, VOTE, entrants, from_party, limit
from agent_board.flow.ledger import Ledger, kind, picked

NOTE, PART, BALLOT = "note", "part", "vote"  # 건을 움직이지 않는 사건의 종류


def voted_for(event: dict) -> str:
    """표 하나가 누구에게 갔는가 — 엔진이 사건의 이름 끝에 적은 참가자."""
    return event["name"].split(" ")[2]


def moved(event: dict) -> bool:
    """건을 움직인 사건인가 — 의견과 참가자의 결과·표는 떠난 곳과 간 곳이 같다."""
    return event["from_state"] != event["to_state"]


def visits(events: list[dict]) -> list[list[dict]]:
    """건이 단계마다 머문 동안의 사건들 — 떠나게 한 사건이 그 묶음의 끝이다. 마지막 묶음이 지금의 방문(비어 있을 수 있다)."""
    out: list[list[dict]] = [[]]
    for e in events:
        out[-1].append(e)
        if moved(e):
            out.append([])
    return out


def visit(events: list[dict]) -> list[dict]:
    """이번 방문의 사건 — 건을 지금 단계로 데려온 사건 뒤의 것(의견과 참가자의 결과·표)."""
    return visits(events)[-1]


@dataclass
class Round:
    """바퀴 하나 — 참가자의 이름 → 그가 낸 사건."""

    parts: dict[str, dict] = field(default_factory=dict)
    votes: dict[str, dict] = field(default_factory=dict)

    def tally(self) -> dict[str, int]:
        """결과마다 받은 표의 수."""
        got = [voted_for(e) for e in self.votes.values()]
        return {who: got.count(who) for who in self.parts}

    def agreed(self) -> str | None:
        """모든 표가 간 하나(몰표) — 아직 다 내지 않았거나 갈렸으면 None."""
        full = [who for who, n in self.tally().items() if n == len(self.parts)]
        return full[0] if full else None


def rounds(stay: list[dict]) -> list[Round]:
    """방문 하나의 바퀴들(하나 이상) — 표가 나온 뒤의 결과는 다음 바퀴의 것이다."""
    out = [Round()]
    for e in stay:
        if kind(e) == PART:
            if out[-1].votes:
                out.append(Round())
            out[-1].parts[from_party(e["by"])[1]] = e
        elif kind(e) == BALLOT:
            out[-1].votes[from_party(e["by"])[1]] = e
    return out


# ── 글의 작업 폴더에서 시작한 건 — "지금의 폴더" 하나를 갖고, 방은 그 복사본에서 시작한다 ──


def since(order: list[str], step: str, events: list[dict]) -> int:
    """건이 ``step`` 에 마지막으로 **앞으로** 들어온 사건의 id — 없으면 0(첫 단계의 시작, 뒤로만 온 단계).

    그 단계의 방이 어느 복사본인가다: 앞으로 들어오면 값이 바뀌고(새 방), 뒤로 오거나 한 방문의 바퀴 사이에서는 그대로다
    (있던 방). ``order`` 는 정의의 단계 이름들."""
    at = order.index(step)
    for e in reversed(events):
        if e["to_state"] == step and order.index(e["from_state"]) < at:
            return e["id"]
    return 0


def _sender(stay: list[dict]) -> str | None:
    """방문을 끝낸 `send` 나 `accept` 가 파일을 넘기는 참가자 — 머지와 사람 단계는 글만 넘긴다(None).

    정의를 보지 않고 사건만으로 가른다 — 흐름 고치기가 단계의 모델 수나 끝내는 법을 바꿔도 지난 방문의 뜻은 그대로다."""
    end = stay[-1]
    if kind(end) not in ("send", "accept"):
        return None
    if any(kind(e) == PART for e in stay):
        return picked(end) or rounds(stay)[-1].agreed()
    return None if end["by"] == HUMAN else from_party(end["by"])[1]


def files_at(order: list[str], events: list[dict]) -> tuple[str, str, int] | None:
    """지금의 폴더인 방 — (단계, 참가자, 그때의 :func:`since`). 아직 파일을 넘긴 단계가 없으면 None(고른 글)."""
    for stay in reversed(visits(events)[:-1]):
        who = _sender(stay)
        if who:
            end = stay[-1]
            before = [e for e in events if e["id"] < end["id"]]
            return end["from_state"], who, since(order, end["from_state"], before)
    return None


# ── 저장소를 함께 쓰는 건 — 방마다 브랜치 하나. 이름도 시작점도 적어 두지 않고 사건에서 계산한다 ──


def births(order: list[str], step: str, events: list[dict]) -> list[int]:
    """``step`` 의 방이 새로 생긴 때마다 그 사건의 id — 처음 왔을 때와, 앞으로 들어올 때마다. 첫 단계의 첫 방은 0.

    :func:`since` 와 같은 규칙이다: 마지막 것이 지금의 방이고, 뒤로 오면 늘지 않는다."""
    at = order.index(step)
    out = [] if at else [0]
    came = [e for e in events if moved(e) and e["to_state"] == step]
    for e in came:
        if not out or order.index(e["from_state"]) < at:
            out.append(e["id"])
    return out


def started_at(
    order: list[str], step: str, events: list[dict]
) -> tuple[str, str, int] | None:
    """``step`` 의 지금 방이 어느 방에서 갈라졌는가 — 그 방이 생긴 때의 :func:`files_at`. 뒤로 되돌아온 방에서는 지금의
    :func:`files_at` 과 다르다(그것은 뒤 단계의 방이다)."""
    born = births(order, step, events)[-1]
    return files_at(order, [e for e in events if e["id"] <= born])


def rooms_prefix(flow: str) -> str:
    """이 흐름의 방의 브랜치는 모두 이것으로 시작한다."""
    return f"flow/{flow}-"


def branch(flow: str, n: int, step: str, entrant: str, nth: int = 1) -> str:
    """방의 브랜치 — ``nth`` 는 그 단계의 몇째 방인가. 둘째부터 끝에 붙는다."""
    return f"{rooms_prefix(flow)}{n}-{step}-{entrant}" + (f"-{nth}" if nth > 1 else "")


def base(ledger: Ledger, flow: str, n: int) -> str:
    """건 ``n`` 이 처음 갈라져 나온, 사람의 폴더의 브랜치 — 앞 일의 결과에서 시작했으면 그 일이 시작한 곳을 따라 올라간다. 사람의
    폴더에서는 방의 이름을 가진 브랜치를 고를 수 없어(:func:`copies.look`) 둘이 섞이지 않는다."""
    branch = ledger.repo(n)["branch"]
    while found := re.match(rf"{re.escape(rooms_prefix(flow))}(\d+)-", branch):
        before = ledger.repo(int(found[1]))
        if before is None:
            break
        branch = before["branch"]
    return branch


@dataclass
class Turn:
    """모델 단계의 지금 — ``n`` 째 바퀴, 표를 낼 때인가, 이번에 낸 참가자 → 그 사건, 아직 낼 참가자, 상한까지 몰표가 없어
    사람을 기다리는가."""

    n: int
    voting: bool
    done: dict[str, dict]
    todo: list[str]
    stuck: bool


def turn(step: dict, events: list[dict]) -> Turn:
    """건이 모델 단계 ``step`` 에 있을 때 누가 무엇을 낼 차례인가 — 모델이 하나인 단계는 그 하나가 낼 차례다."""
    names = list(entrants(step))
    so_far = rounds(visit(events))
    n, now = len(so_far), so_far[-1]
    voting = step.get("ends") == VOTE and len(now.parts) == len(names)
    if voting and len(now.votes) == len(names):  # 몰표였으면 건이 떠났다 — 다음 바퀴
        n, now, voting = n + 1, Round(), False
    if n > limit(step):
        return Turn(n - 1, False, {}, [], True)
    done = now.votes if voting else now.parts
    return Turn(n, voting, done, [e for e in names if e not in done], False)
