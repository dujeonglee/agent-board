"""audit — 흐름의 감사(v1.70.0). 사람의 결정이 생기면 감사 모델(정의의 `auditor`)이 기록을 읽고 고친 정의를 프리셋
`<흐름 이름>-audit` 으로 쓴다. 흐름 자신은 건드리지 않는다.

- 묻는 법은 옆 실행(`side_run.run`) 하나다: 읽을 것을 주고, 답은 모델이 폴더에 쓴 `answer.json` 이다.
- 어디까지 했는가는 `state/audit.json` 하나에 있다. `tried` 는 마지막 감사가 시작할 때의 마지막 사건 번호 — 그보다 새 사람의
  결정이 있으면 밀린 것이다. `seen` 은 프리셋에 반영된 데까지 — 다음 감사는 그 뒤에 사건이 있는 건을 읽는다. 통과하지 못한 감사는
  `tried` 만 올린다: 같은 기록으로 끝없이 다시 묻지 않고, 그 건들은 다음 감사가 읽는다. 도중에 끝낸 감사는 아무것도 적지 않는다.
- 언제 도는가(방 하나처럼 그 서버의 자리 하나를 쓴다)는 인스턴스의 바퀴(`serve.Instance.dispatch`)가 정한다.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from string import Template

from agent_board import json_file, side_run
from agent_board.flow.after import After
from agent_board.flow.definition import (
    AUDIT_SUFFIX,
    AUDITOR,
    FLOW_FILE,
    HUMAN,
    MODEL,
    NEW_STEP_OFF,
    TOOLS_OFF,
    as_preset,
    preset_problem,
)
from agent_board.flow.ledger import Ledger
from agent_board.flow.rounds import moved
from agent_board.flow_env import CLI_ENV, PRESETS_DIR

QUERY = Path(__file__).resolve().parent / "audit.md"
AUDIT_S = 600  # 감사 한 번의 시간 상한
AUDIT_TURNS = 30
BY_AI = "Proposed by AI"  # 감사가 쓴 프리셋의 설명은 이 말로 시작한다
AUDITING = "Auditing…"
PREVIOUS_FILE = "previous.json"
ANSWER = "answer.json"  # 모델이 답을 쓰는 파일 — 질의가 이 이름을 말한다

# 앞선 프리셋이 있을 때만 질의에 끼우는 두 줄
PREVIOUS = (
    "- `previous.json`: your last proposal. `cases/` holds only the tasks with events since then; "
    "`summary.md` counts everything.\n"
)
CARRY = (
    "- Start from `previous.json`, not from `flow.json`: the records come from `flow.json`, so they cannot show "
    'whether your last proposal works. Keep each earlier change and its "why" unless a new record speaks against it, '
    "and add what the new records show.\n"
)


def summary(flow: dict, events: list[dict]) -> str:
    """전체 기록의 수 — 건과 사건, 단계마다 나간 곳별, 사람의 결정들."""
    cases = {e["case_n"] for e in events}
    lines = [f"# Flow {flow['name']}: {len(cases)} task(s), {len(events)} event(s)", ""]
    for s in flow["steps"]:
        to = Counter(
            e["to_state"] for e in events if e["from_state"] == s["name"] and moved(e)
        )
        places = ", ".join(f"{n} to {where}" for where, n in to.items())
        lines.append(
            f"- step {s['name']} ({s['by']}): sent on {to.total()} time(s)"
            + (f": {places}" if places else "")
        )
    lines += ["", "## The person's decisions"]
    lines += [
        f"- #{e['case_n']}: {e['name']} → {e['to_state']}: {e['note'].strip()[:200]}"
        for e in events
        if e["by"] == HUMAN
    ]
    return "\n".join(lines) + "\n"


def case_text(case: dict, events: list[dict]) -> str:
    """건 하나 — 일의 글과 사건들의 전문, 시간 순서로."""
    out = [f"# Task #{case['n']}: {case['title']}", "", case["body"], ""]
    for e in events:
        head = f"## {e['at']} — {e['by']}: {e['name']} ({e['from_state']} → {e['to_state']})"
        out += [head, "", e["note"], ""]
    return "\n".join(out)


def query(previous: bool) -> str:
    return Template(QUERY.read_text(encoding="utf-8")).substitute(
        previous=PREVIOUS if previous else "", carry=CARRY if previous else ""
    )


def judge(name: str, text: str) -> tuple[dict, None] | tuple[None, str]:
    """답 → (쓸 프리셋, None) 또는 (None, 까닭). 첫 `{` 부터 JSON 객체 하나를 읽는다 — 뒤에 붙은 글은 답이 아니다."""
    try:
        raw, _end = json.JSONDecoder().raw_decode(text[text.index("{") :])
    except ValueError:
        return None, "the answer is not a JSON object"
    steps = raw.get("steps")
    for s in steps if isinstance(steps, list) else []:
        if isinstance(s, dict):
            # 사람이 정하는 것이다 — `finish` 가 흐름의 것을 넣는다
            s.pop(TOOLS_OFF, None)
    why = preset_problem(name, raw)
    if why:
        return None, why.removesuffix(".")
    said = str(raw.get("description") or "").strip()
    if not said.startswith(BY_AI):
        said = f"{BY_AI}: {said}" if said else f"{BY_AI}."
    return {
        "description": said,
        "audit": str(raw.get("audit") or ""),
        "rules": str(raw.get("rules") or ""),
        "steps": as_preset(raw)["steps"],
    }, None


class Audit(After):
    """흐름 하나의 감사 — 한 번에 하나. ``done`` 은 끝난 뒤에 부른다(바퀴를 깨운다)."""

    def __init__(self, name: str, folder: Path, done: Callable[[], object]) -> None:
        super().__init__(done)
        self.dir = folder
        self.name = name + AUDIT_SUFFIX
        self.preset = folder.parent / PRESETS_DIR / f"{self.name}.json"
        self.record = folder / "state" / "audit.json"

    def auditor(self) -> dict | None:
        """정의의 감사 모델 — 없으면 감사하지 않는다."""
        flow = json_file.read(self.dir / FLOW_FILE)
        return flow.get(AUDITOR) if flow else None

    def marks(self) -> dict:
        return json_file.read(self.record) or {
            "tried": 0,
            "seen": 0,
            "at": "",
            "problem": None,
        }

    def due(self) -> bool:
        """마지막 감사 뒤에 사람의 결정이 있는가."""
        with Ledger.reading(self.dir) as ledger:
            return ledger.last_by(HUMAN) > self.marks()["tried"]

    def line(self) -> str:
        """화면의 한 줄 — 도는 중인가, 마지막 감사가 어떻게 되었는가. 아직 한 적이 없으면 ""."""
        if self.server:
            return AUDITING
        marks = self.marks()
        if marks["problem"]:
            return f"The last audit gave no flow definition: {marks['problem']}."
        if not marks["at"]:
            return ""
        at = datetime.fromisoformat(marks["at"])
        return f"Audit: preset {self.name} updated {at:%m-%d %H:%M}."

    def wants(self) -> str:
        """할 일이 있으면 감사 모델의 서버, 없으면 ""."""
        auditor = self.auditor()
        return auditor["endpoint"] if auditor and self.due() else ""

    def start(self) -> None:
        auditor = self.auditor()
        files, upto = self.inputs()
        self.launch(auditor["endpoint"], auditor, files, upto)

    def inputs(self) -> tuple[dict[str, str], int]:
        """감사 모델이 읽을 것(이름 → 글)과 지금의 마지막 사건 번호."""
        flow = json_file.read(self.dir / FLOW_FILE)
        flow.pop(AUDITOR)
        seen = self.marks()["seen"]
        previous = json_file.read(self.preset) if seen else None
        if previous is None:
            seen = 0  # 이을 것이 없다 — 전체 기록에서 다시 시작한다
        with Ledger.reading(self.dir) as ledger:
            events = ledger.all_events()
            cases = ledger.cases(closed=True)
        files = {FLOW_FILE: json_file.dumps(flow), "summary.md": summary(flow, events)}
        if previous is not None:
            files[PREVIOUS_FILE] = json_file.dumps(previous)
        for case in cases:
            mine = [e for e in events if e["case_n"] == case["n"]]
            if mine and mine[-1]["id"] > seen:
                files[f"cases/{case['n']}.md"] = case_text(case, mine)
        return files, events[-1]["id"]

    def work(self, auditor: dict, files: dict[str, str], upto: int) -> None:
        """한 번 묻고 답을 옮긴다 — 자기 스레드에서."""
        try:
            text = side_run.run(
                os.environ[CLI_ENV],
                auditor,
                query(PREVIOUS_FILE in files),
                turns=AUDIT_TURNS,
                seconds=AUDIT_S,
                stop=self.halt,
                files=files,
                tools=("read_file", "write_file", "edit_file"),
                writes=ANSWER,
            )
        except side_run.NoAnswer as e:
            preset, why = None, str(e)
        else:
            preset, why = judge(self.name, text)
        if not self.halt.is_set():
            self.finish(upto, preset, why)

    def finish(self, upto: int, preset: dict | None, why: str | None) -> None:
        if preset is not None:
            # 꺼 두는 도구는 흐름의 같은 이름의 모델 단계에서 가져오고, 거기 없으면 새 단계로 본다
            flow = json_file.read(self.dir / FLOW_FILE)
            now = {
                s["name"]: s.get(TOOLS_OFF) for s in flow["steps"] if s["by"] == MODEL
            }
            for s in preset["steps"]:
                off = now.get(s["name"], [*NEW_STEP_OFF])
                if s["by"] == MODEL and off:
                    s[TOOLS_OFF] = off
            json_file.write(self.preset, preset)
        json_file.write(
            self.record,
            {
                "tried": upto,
                "seen": self.marks()["seen"] if preset is None else upto,
                "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "problem": why,
            },
        )
