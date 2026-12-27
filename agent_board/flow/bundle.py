"""bundle — 건 하나의 wiki 메모의 묶음. 흐름의 방은 메모를 wiki 의 `inbox/<묶음>/` 에 남기고, 그 안에 `decisions.md` 가 생긴 뒤에야
정리에 들어간다: 메모는 사람이 그 건을 닫은 뒤, 사람이 한 결정과 함께 읽힌다.

- 이름은 `<흐름>-<건>-<건이 만들어진 때>`(`sw-improve-3-20261227-091500`) — 장부에서 계산한다. 흐름을 지우고 같은 이름으로 다시
  만들어 건 번호가 1 부터 시작해도 겹치지 않는다. 보드가 방을 띄울 때 환경에 넣는다(`instances.spawn`).
- `decisions.md` 는 **그 건의 방을 지운 뒤에** 쓴다 — 먼저 쓰면 끝나 가던 방이 늦게 남긴 메모가 닫히지 않는 폴더를 새로 만든다. 부르는
  곳은 둘이다: 인스턴스의 바퀴(`serve.Instance.dispatch`)와 보드의 흐름 지우기.
- 따로 기억하는 것이 없다. "닫힌 건의 묶음인데 `decisions.md` 가 없다" 가 할 일이고, 도중에 죽어도 다음 바퀴가 다시 한다. Modify 로
  wiki 를 바꾼 흐름의 옛 메모도 닫히게 모든 wiki 를 본다.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from agent_board import json_file, osdep, wikis
from agent_board.flow.definition import CLOSED, FLOW_FILE, HUMAN, MODEL
from agent_board.flow.ledger import Ledger, kind, picked


def _name(flow: str, case: dict) -> str:
    at = datetime.fromisoformat(case["created_at"])
    return f"{flow}-{case['n']}-{at:%Y%m%d-%H%M%S}"


def of_case(flow_dir: Path, n: int) -> str:
    """건 ``n`` 의 묶음의 이름."""
    with Ledger.reading(flow_dir) as ledger:
        return _name(flow_dir.name, ledger.case(n))


def close(flow_dir: Path, rooms_of: set[int]) -> None:
    """닫힌 건의 묶음에 `decisions.md` 를 쓴다. ``rooms_of`` 는 방이 아직 있을 수 있는 건 — 다음에 한다."""
    for place, case, events in _undecided(flow_dir):
        if case["state"] == CLOSED and case["n"] not in rooms_of:
            flow = json_file.read(flow_dir / FLOW_FILE)
            part = place / "decisions.part"
            text = decisions(case["title"], events, flow["steps"])
            part.write_text(text, encoding="utf-8", newline="\n")
            osdep.replace(part, place / wikis.DECISIONS)


def drop_open(flow_dir: Path) -> None:
    """아직 열린 건의 묶음을 지운다 — 흐름을 지울 때."""
    for place, case, _events in _undecided(flow_dir):
        if case["state"] != CLOSED:
            osdep.remove_tree(place)


def _undecided(flow_dir: Path) -> list[tuple[Path, dict, list[dict]]]:
    """이 흐름의 건의 묶음 가운데 `decisions.md` 가 없는 것 — (자리, 건, 그 건의 사건들)."""
    places = [
        place
        for folder in wikis.folders().values()
        for place in wikis.bundles(folder)
        if not (place / wikis.DECISIONS).exists()
    ]
    if not places:
        return []
    with Ledger.reading(flow_dir) as ledger:
        cases = {_name(flow_dir.name, c): c for c in ledger.cases(closed=True)}
        return [
            (place, cases[place.name], ledger.events(cases[place.name]["n"]))
            for place in places
            if place.name in cases
        ]


def decisions(title: str, events: list[dict], steps: list[dict]) -> str:
    """그 건에서 사람이 한 일 전부, 때의 순서로 — 정리하는 모델이 메모 앞에서 읽는다. 모델은 단계의
    순서를 모르므로 되돌린 것인지 보낸 것인지 글로 말한다."""
    out = [title]
    for e in events:
        if e["by"] == HUMAN:
            at = datetime.fromisoformat(e["at"])
            head, reason = _decision(e, steps)
            out += ["", f"## {at:%Y-%m-%d %H:%M} — {head}"]
            out += ["", reason] if reason else []
    return "\n".join(out) + "\n"


def _decision(event: dict, steps: list[dict]) -> tuple[str, str]:
    """(무엇을 했나, 까닭) — Accept 와 Pick 에는 사람이 쓴 까닭이 없다."""
    order = [s["name"] for s in steps]
    here, to, what = event["from_state"], event["to_state"], kind(event)
    note = event["note"].strip()
    if what == "accept":
        return "accepted", ""
    if what == "drop":
        return f"dropped at {here}", note
    if what == "note":
        return f"added a note at {here}", note
    if (
        steps[order.index(here)]["by"] == MODEL
    ):  # 모델 단계에서 보내는 것은 고르기뿐이다
        return f"picked {picked(event)} at {here}", ""
    back = order.index(to) < order.index(here)
    return f"sent {'back' if back else 'on'} from {here} to {to}", note
