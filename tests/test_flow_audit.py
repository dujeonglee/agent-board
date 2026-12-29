"""흐름 감사(v1.70.0) — 사람의 결정 뒤에 기록을 읽고 프리셋 `<흐름>-audit` 을 쓴다.

바퀴를 이 프로세스에서 한 번씩 돌린다(보드와 방은 `test_flow_serve.RoomBoard`). `agent-cli` 는 가짜 실행 파일이다: 받은
인자와 폴더에서 읽은 것을 적고, 시험이 정한 답을 `answer.json` 에 쓴다. 시험이 `gate` 를 열 때까지 끝나지 않는다."""

from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import SIDE_SPEC
from test_flow_engine import FLOW, Bench
from test_flow_rewake import Laps
from test_flow_serve import Serve

from agent_board.flow import audit, serve
from agent_board.instances import pid_alive

pytestmark = pytest.mark.usefixtures("side_spec")

FAKE = """#!{python}
import json, os, sys, time
from pathlib import Path
here = Path({here!r})
if sys.argv[1] == "knobs":  # 옆 실행이 묻는 표 — 런이 아니다
    print({table!r})
    sys.exit(0)
if sys.argv[1:3] == ["wiki", "commit"]:  # 건이 닫힐 때의 커밋 — 런이 아니다
    print("Nothing to commit in shop: no page changed.")
    sys.exit(0)
seen = {{str(p): p.read_text(encoding="utf-8") for p in sorted(Path(".").rglob("*")) if p.is_file()}}
runs = here / "runs"
n = len(list(runs.iterdir()))
(runs / f"{{n}}.part").write_text(json.dumps({{"args": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid(), "files": seen}}))
os.replace(runs / f"{{n}}.part", runs / f"{{n}}.json")
while not (here / "gate").exists():
    time.sleep(0.02)
answer = here / "answer"
if not answer.exists():
    print("no model answered")
    sys.exit(1)
Path("answer.json").write_text(answer.read_text(encoding="utf-8"), encoding="utf-8")
"""
AUDITOR = {"endpoint": "far", "model": "big", "thinking": "on"}
ANSWER = {
    "description": "Proposed by AI: shorter text.",
    "audit": "## What the records show\nToo long.",
    "rules": "Be brief.",
    "steps": [
        {
            "name": "write",
            "by": "model",
            "models": [{"thinking": "off"}],
            "prompt": "Write at most 3 lines.",
            "to": [],
            "why": "Too long in #1.",
        },
        {"name": "you", "by": "human", "to": ["write"]},
    ],
}


def _flow(**auditor) -> dict:
    return {**copy.deepcopy(FLOW), "auditor": {**AUDITOR, **auditor}}


class Audited(Laps):
    def __init__(self, tmp: Path, monkeypatch, flow: dict) -> None:
        bench = Bench(tmp, flow)
        self.here = tmp / "cli"
        (self.here / "runs").mkdir(parents=True)
        exe = self.here / "agent-cli"
        exe.write_text(
            FAKE.format(
                python=sys.executable, here=str(self.here), table=json.dumps(SIDE_SPEC)
            )
        )
        exe.chmod(0o755)
        bench.env["AGENT_BOARD_CLI"] = str(exe)
        # 감사의 임시 폴더가 남는지 보려고 이 시험의 자리로
        self.temp = tmp / "temp"
        self.temp.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(self.temp))
        bench.env["TMPDIR"] = str(self.temp)
        super().__init__(bench, monkeypatch)
        self.preset = bench.dir.parent / ".presets" / "t-audit.json"
        self.says(ANSWER)

    # ── 가짜 agent-cli ──
    def says(self, answer: dict | str | None) -> None:
        file = self.here / "answer"
        file.unlink(missing_ok=True)
        if answer is not None:
            file.write_text(answer if isinstance(answer, str) else json.dumps(answer))

    def runs(self) -> list[dict]:
        found = (self.here / "runs").glob("*.json")
        return [json.loads(f.read_text()) for f in sorted(found)]

    def started(self, count: int) -> dict:
        """``count`` 번째 런이 뜰 때까지 기다린다 → 그 런이 받은 것."""
        end = time.time() + 10
        while len(self.runs()) < count:
            assert time.time() < end, "no run started"
            time.sleep(0.02)
        assert len(self.runs()) == count
        return self.runs()[-1]

    def end(self) -> None:
        """도는 런이 답하고 끝난다."""
        (self.here / "gate").touch()
        self.inst.audit.thread.join(timeout=10)
        assert self.inst.audit.server == ""
        (self.here / "gate").unlink()

    # ── 흐름 ──
    def marks(self) -> dict:
        file = self.bench.dir / "state" / "audit.json"
        return json.loads(file.read_text())

    def decided(self) -> int:
        """새 일 하나가 write·review 를 지나 사람의 단계에 오고, 사람이 되돌린다."""
        n = self.bench.new()
        self.bench.send("write", n)
        self.bench.send("review", n, "check")
        self.bench.human(n, "send", "write", note="Too long.")
        return n


def _made(tmp_path: Path, monkeypatch, flow: dict) -> Iterator[Audited]:
    lab = Audited(tmp_path, monkeypatch, flow)
    yield lab
    (lab.here / "gate").touch()
    lab.inst.audit.stop()
    lab.board.close()


@pytest.fixture
def lab(tmp_path: Path, monkeypatch) -> Iterator[Audited]:
    """감사 모델은 흐름의 방들과 다른 서버에 있다."""
    yield from _made(tmp_path, monkeypatch, _flow())


@pytest.fixture
def shared(tmp_path: Path, monkeypatch) -> Iterator[Audited]:
    """감사 모델이 방들과 같은 서버에 있다."""
    yield from _made(tmp_path, monkeypatch, _flow(endpoint="local"))


@pytest.fixture
def plain(tmp_path: Path, monkeypatch) -> Iterator[Audited]:
    """감사 모델이 없다."""
    yield from _made(tmp_path, monkeypatch, copy.deepcopy(FLOW))


# ── 언제 ──


def test_only_a_persons_decision_starts_an_audit(lab: Audited) -> None:
    n = lab.bench.new()
    lab.bench.send("write", n)
    lab.bench.send("review", n, "check")
    lab.lap()
    assert lab.runs() == [] and "audit" not in lab.inst.state()
    lab.bench.human(n, "note", note="Looks long.")  # 의견도 사람의 결정이다
    assert lab.lap() == "Auditing… · Waiting for you: 1 task(s)"
    assert lab.inst.state()["audit"] == "Auditing…"
    lab.started(1)
    lab.end()
    lab.lap()
    assert len(lab.runs()) == 1  # 같은 기록으로 다시 하지 않는다


def test_decisions_made_during_an_audit_go_into_one_more(lab: Audited) -> None:
    lab.decided()
    lab.lap()
    lab.started(1)
    lab.decided()
    lab.decided()
    lab.lap()
    lab.end()
    lab.lap()
    assert [f for f in lab.started(2)["files"] if f.startswith("cases")] == [
        "cases/2.md",
        "cases/3.md",
    ]
    lab.end()
    lab.lap()
    assert len(lab.runs()) == 2


def test_an_instance_that_comes_back_goes_on_from_the_record(lab: Audited) -> None:
    lab.decided()
    lab.lap()
    lab.started(1)
    lab.end()
    lab.inst = serve.Instance("t", lab.board.url, "/f/t")
    lab.lap()
    assert len(lab.runs()) == 1
    assert lab.inst.state()["audit"].startswith("Audit: preset t-audit updated ")


def test_a_flow_without_an_auditor_does_nothing(plain: Audited) -> None:
    plain.decided()
    assert plain.lap() == "Woke #1 write"
    assert plain.runs() == [] and "audit" not in plain.inst.state()
    assert not (plain.bench.dir / "state" / "audit.json").exists()


# ── 무엇을 묻는가 ──


def test_the_run_gets_the_records_and_may_not_approve_itself(lab: Audited) -> None:
    lab.decided()
    lab.bench.new("# Untouched")
    lab.lap()
    run = lab.started(1)
    *flags, query = run["args"]
    assert flags == [
        *("run", "--endpoint", "far", "--model", "big", "--thinking", "on"),
        *("--max-turns", "30", "--no-record-turns", "--no-auditor"),
        *("--wiki", "", "--tools-off", "shell,ask", "--no-auto-approve"),
    ]
    assert "previous.json" not in query and "$" not in query
    files = run["files"]
    assert list(files) == ["cases/1.md", "flow.json", "summary.md"]
    assert json.loads(files["flow.json"]) == FLOW  # 감사 모델은 뺀다
    assert files["summary.md"].splitlines()[:4] == [
        "# Flow t: 1 task(s), 3 event(s)",
        "",
        "- step write (model): sent on 1 time(s): 1 to review",
        "- step review (model): sent on 1 time(s): 1 to check",
    ]
    assert "- #1: check send → write: Too long." in files["summary.md"]
    assert "human: check send (check → write)\n\nToo long." in files["cases/1.md"]


def test_the_next_audit_starts_from_the_last_preset(lab: Audited) -> None:
    lab.decided()
    lab.lap()
    lab.started(1)
    lab.end()
    lab.decided()
    lab.lap()
    run = lab.started(2)
    assert list(run["files"]) == [
        *("cases/2.md", "flow.json", "previous.json", "summary.md")
    ]
    assert json.loads(run["files"]["previous.json"]) == json.loads(
        lab.preset.read_text()
    )
    assert "2 task(s)" in run["files"]["summary.md"]  # 수는 전체다
    assert "Start from `previous.json`" in run["args"][-1]


def test_a_deleted_preset_comes_back_from_all_records_after_a_decision(
    lab: Audited,
) -> None:
    lab.decided()
    lab.lap()
    lab.started(1)
    lab.end()
    lab.preset.unlink()
    lab.lap()
    assert len(lab.runs()) == 1  # 지운 것이 곧바로 돌아오지 않는다
    lab.decided()
    lab.lap()
    files = lab.started(2)["files"]
    assert "previous.json" not in files
    assert {"cases/1.md", "cases/2.md"} <= set(files)


def test_a_new_flow_with_an_old_audit_preset_starts_from_its_own_records(
    lab: Audited,
) -> None:
    """같은 이름의 흐름을 지우고 다시 만들었다 — 프리셋은 남고 장부는 새것이다."""
    lab.preset.parent.mkdir()
    lab.preset.write_text(json.dumps(ANSWER))
    lab.decided()
    lab.lap()
    assert "previous.json" not in lab.started(1)["files"]


# ── 답 ──


def test_a_good_answer_becomes_the_preset(lab: Audited) -> None:
    answer = copy.deepcopy(ANSWER)
    answer.update(name="other", auditor=AUDITOR, description="Shorter text.")
    answer["steps"][0]["models"][0].update(endpoint="x", model="y")
    lab.says(f"Here it is:\n{json.dumps(answer)}\nChecked: {{a}}\nNot checked: b")
    before = (lab.bench.dir / "flow.json").read_text()
    lab.decided()
    lab.lap()
    lab.started(1)
    lab.end()
    want = {**ANSWER, "description": "Proposed by AI: Shorter text."}
    assert json.loads(lab.preset.read_text()) == want
    marks = lab.marks()
    assert (marks["tried"], marks["seen"], marks["problem"]) == (3, 3, None)
    at = marks["at"]
    said = f"Audit: preset t-audit updated {at[5:10]} {at[11:16]}."
    assert lab.inst.state()["audit"] == said
    assert (lab.bench.dir / "flow.json").read_text() == before
    assert list(lab.temp.iterdir()) == []


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ("I changed nothing.", "the answer is not a JSON object"),
        ('{"steps": ', "the answer is not a JSON object"),
        ({"rules": ""}, "The flow file is not a flow definition"),
        (
            {**ANSWER, "steps": ANSWER["steps"][:1]},
            "A flow has a model step and your step at least",
        ),
        (None, "there is no answer (agent-cli exit 1: no model answered)"),
    ],
)
def test_a_bad_answer_keeps_the_preset_and_its_records(
    lab: Audited, answer, said
) -> None:
    """프리셋은 그대로이고 같은 기록으로 다시 묻지 않는다. 그 건들은 다음 감사가 읽는다."""
    lab.decided()
    lab.lap()
    lab.started(1)
    lab.end()
    kept = lab.preset.read_text()
    lab.says(answer)
    lab.decided()
    lab.lap()
    lab.started(2)
    lab.end()
    assert lab.preset.read_text() == kept
    marks = lab.marks()
    assert (marks["tried"], marks["seen"], marks["problem"]) == (6, 3, said)
    line = f"The last audit gave no flow definition: {said}."
    assert lab.inst.state()["audit"] == line
    lab.lap()
    assert len(lab.runs()) == 2
    lab.decided()
    lab.lap()
    files = lab.started(3)["files"]
    assert {"cases/2.md", "cases/3.md", "previous.json"} <= set(files)
    assert "cases/1.md" not in files


def test_a_run_that_does_not_finish_is_ended(lab: Audited, monkeypatch) -> None:
    monkeypatch.setattr(audit, "AUDIT_S", 1)
    lab.decided()
    lab.lap()
    pid = lab.started(1)["pid"]
    lab.inst.audit.thread.join(timeout=10)
    assert not pid_alive(pid)
    assert lab.marks()["problem"] == "it did not finish in 1 seconds"
    assert list(lab.temp.iterdir()) == []


def test_an_agent_cli_that_is_not_there(lab: Audited, monkeypatch) -> None:
    monkeypatch.setenv("AGENT_BOARD_CLI", "/nowhere/agent-cli")
    lab.decided()
    assert lab.lap().startswith("Woke #1 write")  # 감사가 없으니 방이 간다
    lab.inst.audit.thread.join(timeout=10)
    assert lab.marks()["problem"].startswith("agent-cli could not start: ")
    assert list(lab.temp.iterdir()) == []


# ── 서버마다 하나 ──


def test_no_room_is_woken_on_the_auditors_server(shared: Audited) -> None:
    shared.decided()
    assert shared.lap() == "Auditing…"
    assert shared.board.created == []
    shared.started(1)
    assert shared.lap() == "Auditing…"
    shared.end()
    assert shared.lap() == "Woke #1 write"


def test_an_audit_waits_for_the_room_on_its_server(shared: Audited) -> None:
    n = shared.bench.new()
    assert shared.lap() == "Woke #1 write"
    shared.board.created[0]["status"] = "working"
    shared.bench.human(n, "note", note="Keep it short.")
    assert shared.lap() == "A room is working: #1 write"
    assert shared.runs() == []
    shared.board.created[0]["status"] = "running"
    assert shared.lap() == "Auditing…"
    shared.started(1)


def test_rooms_on_other_servers_go_on(lab: Audited) -> None:
    lab.decided()
    assert lab.lap() == "Woke #1 write · Auditing…"


def test_a_room_that_asks_holds_a_new_audit(lab: Audited) -> None:
    n = lab.bench.new()
    lab.lap()
    lab.board.created[0]["awaiting_input"] = True
    lab.bench.human(n, "note", note="Keep it short.")
    assert lab.lap() == "Waiting for your answer: #1 write"
    assert lab.runs() == []


# ── 끝내기 ──


def test_stop_ends_the_audit_and_start_does_it_again(lab: Audited) -> None:
    lab.decided()
    lab.lap()
    pid = lab.started(1)["pid"]
    lab.inst.switch(False)
    assert lab.lap() == "Stopped"
    assert not pid_alive(pid)
    assert not lab.preset.exists() and list(lab.temp.iterdir()) == []
    assert not (lab.bench.dir / "state" / "audit.json").exists()
    lab.inst.switch(True)
    lab.lap()
    lab.started(2)


def test_an_instance_that_ends_takes_its_audit_along(tmp_path, monkeypatch) -> None:
    lab = Audited(tmp_path, monkeypatch, _flow())
    lab.bench.board_url = lab.board.url
    lab.decided()
    instance = Serve(lab.bench)
    try:
        pid = lab.started(1)["pid"]
        assert pid != os.getpid() and pid_alive(pid)
    finally:
        instance.close()
        lab.board.close()
    assert not pid_alive(pid)
    assert list(lab.temp.iterdir()) == []
    assert not (lab.bench.dir / "serve.json").exists()


def test_an_instance_that_ends_while_an_audit_starts(lab: Audited, monkeypatch) -> None:
    """바퀴가 읽을 것을 만드는 사이에 메인 스레드가 인스턴스를 끝낸다."""
    lab.decided()
    held, go = threading.Event(), threading.Event()
    inputs = lab.inst.audit.inputs

    def slow(*args):
        held.set()
        assert go.wait(10)
        return inputs(*args)

    monkeypatch.setattr(lab.inst.audit, "inputs", slow)
    lap = threading.Thread(target=lab.lap)
    lap.start()
    assert held.wait(10)
    lab.inst.audit.close()
    go.set()
    lap.join(timeout=10)
    assert lab.inst.audit.thread is None  # 뜨지 않는다
    lab.lap()
    assert lab.inst.audit.thread is None and lab.runs() == []


def test_the_flow_screen_says_the_last_audit_once() -> None:
    """도는 감사는 바퀴의 문장이 이미 말한다."""
    state = {
        "name": "t",
        "running": True,
        "open": 0,
        "need_you": 0,
        "shared": "/x",
        "steps": [],
        "done": [],
        "waiting": {},
        "ended": {},
        "entrants": {},
    }
    said = "The last audit gave no flow definition: <b>x</b>."
    page = serve.flow_page({**state, "sentence": "Stopped", "audit": said}, "/f/t")
    assert "definition: &lt;b&gt;x&lt;/b&gt;.</p>" in page
    running = {**state, "sentence": "Auditing…", "audit": "Auditing…"}
    assert serve.flow_page(running, "/f/t").count("Auditing…") == 1


@pytest.mark.parametrize("wrote", [None, ["agent"], ["shell"], "all", 3])
def test_the_audit_preset_takes_the_tools_from_the_flow(
    tmp_path, monkeypatch, wrote
) -> None:
    """감사 모델이 무엇을 적든 — 꺼 두는 도구는 사람이 정한다. 흐름에 없는 이름의 단계(더했거나 이름을 바꿨다)와
    사람의 단계였던 것은 새 단계의 시작값이다."""
    flow = _flow()
    flow["steps"][0]["tools_off"] = ["ask", "edit_file"]
    said = copy.deepcopy(ANSWER)
    write = said["steps"][0]
    if wrote is not None:
        write["tools_off"] = wrote
    more = [{**write, "name": n} for n in ("review", "check", "added")]
    said["steps"][1:1] = more
    for lab in _made(tmp_path, monkeypatch, flow):
        lab.says(said)
        lab.decided()
        lab.lap()
        read = json.loads(lab.started(1)["files"]["flow.json"])
        assert read["steps"][0]["tools_off"] == ["ask", "edit_file"]
        lab.end()
        assert lab.marks()["problem"] is None
        steps = json.loads(lab.preset.read_text())["steps"]
        assert {s["name"]: s.get("tools_off") for s in steps} == {
            "write": ["ask", "edit_file"],
            "review": None,  # 흐름의 단계에 적힌 것이 없다 — 모두 켜짐
            "check": ["ask"],
            "added": ["ask"],
            "you": None,
        }
