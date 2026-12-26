"""audit — 흐름의 감사(v1.70.0). 사람의 결정이 생기면 감사 모델(정의의 `auditor`)이 기록을 읽고 고친 정의를 프리셋
`<흐름 이름>-audit` 으로 쓴다. 흐름 자신은 건드리지 않는다.

- 묻는 법은 프롬프트 자동 작성(`drafts.write_prompt`)과 같다: 빈 임시 폴더에 읽을 것을 써 주고 `agent-cli run` 한 번,
  끝나면 폴더를 지운다. 답은 그 폴더의 `answer.json`. 자동 승인은 끈다 — 그 폴더 밖에 쓰려는 것은 물을 사람이 없어 거절된다.
- 어디까지 했는가는 `state/audit.json` 하나에 있다. `tried` 는 마지막 감사가 시작할 때의 마지막 사건 번호 — 그보다 새 사람의
  결정이 있으면 밀린 것이다. `seen` 은 프리셋에 반영된 데까지 — 다음 감사는 그 뒤에 사건이 있는 건을 읽는다. 통과하지 못한 감사는
  `tried` 만 올린다: 같은 기록으로 끝없이 다시 묻지 않고, 그 건들은 다음 감사가 읽는다. 도중에 끝낸 감사는 아무것도 적지 않는다.
- 언제 도는가(방 하나처럼 그 서버의 자리 하나를 쓴다)는 인스턴스의 바퀴(`serve.Instance.dispatch`)가 정한다.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from string import Template

from agent_board import osdep
from agent_board.flow.definition import (
    ASK,
    AUDIT_SUFFIX,
    AUDITOR,
    FLOW_FILE,
    HUMAN,
    as_preset,
    may_ask,
    preset_problem,
)
from agent_board.flow.ledger import Ledger
from agent_board.flow.rounds import moved
from agent_board.flow_env import CLI_ENV, PRESETS_DIR

QUERY = Path(__file__).resolve().parent / "audit.md"
AUDIT_S = 600  # 감사 한 번의 시간 상한
AUDIT_TURNS = 30
END_S = 10  # 끝내라고 한 런이 스스로 정리하기를 기다리는 상한
BY_AI = "Proposed by AI"  # 감사가 쓴 프리셋의 설명은 이 말로 시작한다
AUDITING = "Auditing…"
LOG = "run.log"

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


def _write(path: Path, value: dict) -> None:
    """통째로 쓴다 — 반쯤 쓴 파일이 읽히지 않게 옆에 쓰고 바꿔 넣는다(초안의 저장과 같은 방식)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(
        json.dumps(value, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    osdep.replace(part, path)


def _read(path: Path) -> dict | None:
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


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


class Audit:
    """흐름 하나의 감사 — 한 번에 하나. ``done`` 은 끝난 뒤에 부른다(바퀴를 깨운다)."""

    def __init__(self, name: str, folder: Path, done: Callable[[], object]) -> None:
        self.dir, self.done = folder, done
        self.name = name + AUDIT_SUFFIX
        self.preset = folder.parent / PRESETS_DIR / f"{self.name}.json"
        self.record = folder / "state" / "audit.json"
        self.server = ""  # 도는 동안 감사 모델의 서버 — 바퀴가 자리 하나로 센다
        self.child: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.stopped = False

    def auditor(self) -> dict | None:
        """정의의 감사 모델 — 없으면 감사하지 않는다."""
        flow = _read(self.dir / FLOW_FILE)
        return flow.get(AUDITOR) if flow else None

    def marks(self) -> dict:
        return _read(self.record) or {"tried": 0, "seen": 0, "at": "", "problem": None}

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

    def start(self, auditor: dict) -> None:
        place = Path(tempfile.mkdtemp(prefix="agent-board-audit-"))
        work = place / "work"  # 모델의 폴더 — 런의 출력은 그 밖(`place`)에 둔다
        work.mkdir()
        upto, previous = self.inputs(work)
        cmd = [
            os.environ[CLI_ENV],
            "run",
            "--endpoint",
            str(auditor["endpoint"]),
            "--model",
            str(auditor["model"]),
            "--thinking",
            "on" if auditor.get("thinking") == "on" else "off",
            "--max-turns",
            str(AUDIT_TURNS),
            "--no-record-turns",
            # 보드의 환경(`AGENT_CLI_AUTO_APPROVE`)이 켜 두었어도 끈다
            "--no-auto-approve",
            query(previous),
        ]
        try:
            with (place / LOG).open("wb") as log:
                self.child = subprocess.Popen(
                    cmd,
                    cwd=work,
                    stdin=subprocess.DEVNULL,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    **osdep.group_popen_kwargs(),
                )
        except OSError as e:
            osdep.remove_tree(place)
            self.finish(upto, None, f"agent-cli could not start: {e}")
            return
        self.stopped = False
        self.server = auditor["endpoint"]
        self.thread = threading.Thread(
            target=self.wait, args=(self.child, place, upto), daemon=True
        )
        self.thread.start()

    def inputs(self, work: Path) -> tuple[int, bool]:
        """읽을 것을 ``work`` 에 쓴다 → (지금의 마지막 사건 번호, 앞선 프리셋을 주었는가)."""
        flow = _read(self.dir / FLOW_FILE)
        flow.pop(AUDITOR)
        seen = self.marks()["seen"]
        previous = _read(self.preset) if seen else None
        if previous is None:
            seen = 0  # 이을 것이 없다 — 전체 기록에서 다시 시작한다
        with Ledger.reading(self.dir) as ledger:
            events = ledger.all_events()
            cases = ledger.cases(closed=True)
        _write(work / FLOW_FILE, flow)
        if previous is not None:
            _write(work / "previous.json", previous)
        (work / "summary.md").write_text(
            summary(flow, events), encoding="utf-8", newline="\n"
        )
        (work / "cases").mkdir()
        for case in cases:
            mine = [e for e in events if e["case_n"] == case["n"]]
            if mine and mine[-1]["id"] > seen:
                (work / "cases" / f"{case['n']}.md").write_text(
                    case_text(case, mine), encoding="utf-8", newline="\n"
                )
        return events[-1]["id"], previous is not None

    def wait(self, child: subprocess.Popen, place: Path, upto: int) -> None:
        """런이 끝나기를 기다려 답을 옮긴다 — 자기 스레드에서."""
        try:
            try:
                code = child.wait(timeout=AUDIT_S)
            except subprocess.TimeoutExpired:
                self.end(child)
                preset, why = None, f"it did not finish in {AUDIT_S} seconds"
            else:
                preset, why = self.answer(place, code)
            if not self.stopped:
                self.finish(upto, preset, why)
        finally:
            osdep.remove_tree(place)
            self.server = ""
            self.done()

    def answer(self, place: Path, code: int) -> tuple[dict | None, str | None]:
        file = place / "work" / "answer.json"
        if file.is_file():
            text = file.read_text(encoding="utf-8", errors="replace")
            return judge(self.name, text)
        log = (place / LOG).read_text(encoding=osdep.TEXT_ENCODING, errors="replace")
        said = log.strip().splitlines()
        tail = f": {said[-1].strip()}" if said else ""
        return None, f"there is no answer (agent-cli exit {code}{tail})"

    def finish(self, upto: int, preset: dict | None, why: str | None) -> None:
        if preset is not None:
            # 사람이 정한 값이다 — 모델의 답이 아니라 흐름에서 가져온다
            if may_ask(_read(self.dir / FLOW_FILE)):
                preset[ASK] = True
            _write(self.preset, preset)
        _write(
            self.record,
            {
                "tried": upto,
                "seen": self.marks()["seen"] if preset is None else upto,
                "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "problem": why,
            },
        )

    @staticmethod
    def end(child: subprocess.Popen) -> None:
        """이 인스턴스가 띄운 런 하나를 끝낸다."""
        if child.poll() is not None:
            return
        osdep.terminate(child.pid)
        try:
            child.wait(timeout=END_S)
        except subprocess.TimeoutExpired:
            osdep.kill(child.pid)
            child.wait()

    def stop(self) -> None:
        """도는 감사를 끝낸다 — 아무것도 적지 않는다(Start 뒤에 다시 한다). 임시 폴더까지 지운 뒤에 돌아온다."""
        if self.server:
            self.stopped = True
            self.end(self.child)
            self.thread.join()
