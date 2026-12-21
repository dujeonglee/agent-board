"""흐름 엔진(`python -m agent_board.flow`, 방 안의 `flow`) 시험 — 모델·네트워크 없이.

`Bench` 는 시험 안의 흐름 하나(`<tmp>/flows/t/flow.json`)와 엔진 사본(패키지 전체)이다. 방은 `<tmp>/rooms/<건>-<단계>/`
폴더 하나(`tmp/` 에 글을 쓴다), 사람은 `FLOW_STEP=human`. 다른 시험(인스턴스·보드)도 이 `Bench` 를 쓴다.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from agent_board import osdep
from agent_board._sqlite import sqlite3

SRC = Path(__file__).resolve().parent.parent
PACKAGE = SRC / "agent_board"

# 시험의 흐름: write(모델) → review(모델, write 로 되돌리거나 check 로) → check(사람, 가운데) → you(사람, 마지막)
FLOW = {
    "name": "t",
    "rules": "Be brief.",
    "steps": [
        {
            "name": "write",
            "by": "model",
            "endpoint": "local",
            "model": "m",
            "thinking": "off",
            "prompt": "Write the change.",
            "to": [],
        },
        {
            "name": "review",
            "by": "model",
            "endpoint": "local",
            "model": "m2",
            "thinking": "on",
            "prompt": "Review the change.",
            "to": ["write", "check"],
        },
        {"name": "check", "by": "human", "to": ["you", "write"]},
        {"name": "you", "by": "human", "to": []},
    ],
}

ENV = {k: v for k, v in os.environ.items() if not k.startswith("FLOW_")}


class Bench:
    def __init__(self, tmp: Path, flow: dict | None = None) -> None:
        self.tmp = tmp
        # 패키지 전체를 복사한다 — 일부만 두면 빠진 모듈을 설치된(editable) 트리에서 찾아와, 시험하는 트리가
        # 아닌 것을 부른다(요청 출처 규칙 `request_origin` 으로 실제로 겪었다)
        pkg = tmp / "pkg" / "agent_board"
        shutil.copytree(PACKAGE, pkg, ignore=shutil.ignore_patterns("__pycache__"))
        root = tmp / "flows"
        self.env = {
            **ENV,
            "AGENT_BOARD_FLOWS": str(root),
            "PYTHONPATH": str(pkg.parent),
        }
        self.dir = root / "t"
        self.dir.mkdir(parents=True)
        self.write_flow(flow or FLOW)
        self.board_url = (
            "http://127.0.0.1:9"  # 흐름 인스턴스에 줄 보드 주소 — 닿지 않는 곳
        )

    def write_flow(self, flow: dict) -> None:
        (self.dir / "flow.json").write_text(json.dumps(flow), encoding="utf-8")

    # ── 부르기 ──
    def run(
        self,
        *args: str,
        step: str = "",
        case: int | None = None,
        cwd: Path | None = None,
    ):
        env = {**self.env, "FLOW_NAME": "t", "FLOW_STEP": step}
        if case is not None:
            env["FLOW_CASE"] = str(case)
        return subprocess.run(
            [sys.executable, "-m", "agent_board.flow", *args],
            cwd=cwd or self.tmp,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            encoding=osdep.TEXT_ENCODING,
        )

    def ok(self, *args: str, **kw) -> str:
        out = self.run(*args, **kw)
        assert out.returncode == 0, out.stderr + out.stdout
        return out.stdout

    def refused(self, *args: str, **kw) -> str:
        out = self.run(*args, **kw)
        assert out.returncode == 2, out.stdout
        return out.stderr

    def note(self, where: Path, text: str) -> str:
        (where / "tmp").mkdir(parents=True, exist_ok=True)
        (where / "tmp" / "note.md").write_text(text, encoding="utf-8")
        return str(where / "tmp" / "note.md")

    def new(self, text: str = "# Fix the parser\n\nIt drops the last line.") -> int:
        return int(self.ok("new", self.note(self.tmp / "human", text), step="human"))

    def send(self, step: str, case: int, *to: str, note: str = "done", ok: bool = True):
        """방 (단계, 건) 의 `flow send [<to>] tmp/note.md`. ``ok`` 가 거짓이면 거절의 까닭(stderr)."""
        room = self.tmp / "rooms" / f"{case}-{step}"
        args = ("send", *to, self.note(room, note))
        if ok:
            return self.ok(*args, step=step, case=case, cwd=room)
        return self.refused(*args, step=step, case=case, cwd=room)

    def human(self, case: int, *args: str, note: str | None = None, ok: bool = True):
        if note is not None:
            args = (*args, self.note(self.tmp / "human", note))
        if ok:
            return self.ok(*args, step="human", case=case)
        return self.refused(*args, step="human", case=case)

    # ── 장부 ──
    def db(self):
        db = sqlite3.connect(self.dir / "state" / "ledger.db")
        db.row_factory = sqlite3.Row
        return db

    def state(self, n: int) -> str:
        return (
            self.db().execute("SELECT state FROM cases WHERE n = ?", (n,)).fetchone()[0]
        )

    def events(self, n: int) -> list[dict]:
        rows = self.db().execute(
            "SELECT * FROM events WHERE case_n = ? ORDER BY id", (n,)
        )
        return [dict(r) for r in rows]

    def view(self) -> dict:
        return json.loads(self.ok("view"))

    def view_case(self, n: int) -> dict:
        return json.loads(self.ok("view-case", case=n))


@pytest.fixture
def bench(tmp_path: Path) -> Bench:
    return Bench(tmp_path)


# ── 한 건이 끝까지 ──


def test_one_case_end_to_end(bench: Bench) -> None:
    n = bench.new()
    assert bench.state(n) == "write"
    bench.send("write", n, note="wrote it")
    assert bench.state(n) == "review"
    bench.send("review", n, "check", note="looks right")
    assert bench.state(n) == "check"
    bench.human(n, "send", "you", note="fine by me")
    assert bench.state(n) == "you"
    bench.human(n, "accept")
    assert bench.state(n) == "closed"
    got = [
        (e["by"], e["name"], e["from_state"], e["to_state"]) for e in bench.events(n)
    ]
    assert got == [
        ("write", "write send", "write", "review"),
        ("review", "review send", "review", "check"),
        ("human", "check send", "check", "you"),
        ("human", "you accept", "you", "closed"),
    ]
    assert [e["note"] for e in bench.events(n)] == [
        "wrote it",
        "looks right",
        "fine by me",
        "Accepted.",
    ]


def test_new_takes_the_title_from_the_first_line(bench: Bench) -> None:
    n = bench.new("## Speed up the index\nmore words")
    case = bench.view_case(n)
    assert (case["title"], case["body"]) == (
        "Speed up the index",
        "## Speed up the index\nmore words",
    )


def test_a_step_back_goes_back_and_next_says_how_many_times(bench: Bench) -> None:
    n = bench.new()
    assert "first time" in bench.ok("next", step="write", case=n)
    bench.send("write", n)
    bench.send("review", n, "write", note="the test is missing")
    assert bench.state(n) == "write"
    line = bench.ok("next", step="write", case=n)
    assert "back here after 1 earlier time(s)" in line
    assert line.strip().endswith("Finish with: flow send FILE")
    bench.send("write", n)
    review = bench.ok("next", step="review", case=n)
    assert review.strip().endswith("Finish with: flow send <step> FILE")


# ── 누가 무엇을 ──


def test_only_the_step_whose_turn_it_is_sends(bench: Bench) -> None:
    n = bench.new()
    said = bench.send("review", n, "check", ok=False)
    assert "is at write, the write room's turn; this is review" in said
    assert "the write room's turn; this is human" in bench.human(
        n, "send", note="x", ok=False
    )
    bench.send("write", n)
    bench.send("review", n, "check")
    assert "the person's turn; this is write" in bench.send("write", n, ok=False)
    assert bench.state(n) == "check"  # 거절은 아무것도 적지 않는다
    assert len(bench.events(n)) == 2


def test_several_destinations_must_be_named_and_be_one_of_them(bench: Bench) -> None:
    n = bench.new()
    bench.send("write", n)
    said = bench.send("review", n, ok=False)
    assert "review sends to one of: write, check" in said and "it names none" in said
    said = bench.send("review", n, "you", ok=False)
    assert "'you' is not one of them" in said
    bench.send("review", n, "check")
    assert bench.state(n) == "check"


def test_one_destination_may_be_named_too(bench: Bench) -> None:
    n = bench.new()
    bench.send("write", n, "review")
    assert bench.state(n) == "review"


def test_the_last_step_does_not_send(bench: Bench) -> None:
    n = bench.new()
    bench.send("write", n)
    bench.send("review", n, "check")
    bench.human(n, "send", "you", note="ok")
    said = bench.human(n, "send", note="x", ok=False)
    assert "you is the last step: accept the task or drop it" in said


def test_new_accept_and_drop_are_for_a_person(bench: Bench) -> None:
    note = bench.note(bench.tmp / "room", "x")
    assert "only a person starts a task" in bench.refused("new", note, step="write")
    n = bench.new()
    assert "only a person drops a task" in bench.refused(
        "drop", note, step="write", case=n
    )
    assert "only a person accepts a task" in bench.refused(
        "accept", step="write", case=n
    )


def test_accept_only_at_the_last_step(bench: Bench) -> None:
    n = bench.new()
    bench.send("write", n)
    bench.send("review", n, "check")
    said = bench.human(n, "accept", ok=False)
    assert "is at check; only the last step (you) accepts" in said


def test_drop_closes_from_any_state_with_the_reason(bench: Bench) -> None:
    n = bench.new()
    bench.human(n, "drop", note="not needed")
    assert bench.state(n) == "closed"
    (e,) = bench.events(n)
    assert (e["name"], e["note"], e["by"]) == ("write drop", "not needed", "human")
    assert "is closed" in bench.human(n, "drop", note="again", ok=False)
    assert "usage: flow drop FILE" in bench.human(n, "drop", ok=False)


def test_a_closed_case_does_not_move(bench: Bench) -> None:
    n = bench.new()
    bench.human(n, "drop", note="no")
    assert f"case #{n} is closed" in bench.send("write", n, ok=False)


def test_an_empty_or_missing_file_is_refused(bench: Bench) -> None:
    n = bench.new()
    assert "is empty" in bench.send("write", n, note="  \n", ok=False)
    room = bench.tmp / "rooms" / f"{n}-write"
    assert "cannot read" in bench.refused(
        "send", "tmp/none.md", step="write", case=n, cwd=room
    )
    assert bench.state(n) == "write"


def test_an_unknown_step_or_no_case_is_refused(bench: Bench) -> None:
    assert "unknown step 'nope'" in bench.refused("status", step="nope")
    assert "there is no case here" in bench.refused("show", step="write")
    assert "there is no case #9" in bench.refused("show", step="write", case=9)


def test_a_bad_flow_file_says_what_is_wrong(bench: Bench) -> None:
    flow = json.loads(json.dumps(FLOW))
    flow["steps"][0]["prompt"] = ""
    bench.write_flow(flow)
    assert "Step 1 (write) needs a prompt." in bench.refused("status")
    (bench.dir / "flow.json").write_text("{", encoding="utf-8")
    assert "is not JSON" in bench.refused("status")


# ── 읽기 ──


def test_next_says_nothing_when_it_is_not_the_rooms_turn(bench: Bench) -> None:
    n = bench.new()
    assert bench.ok("next", step="review", case=n).startswith("NOTHING")
    bench.send("write", n)
    line = bench.ok("next", step="review", case=n)
    assert line.startswith(f"STEP review — case #{n} Fix the parser; first time.")


def test_show_prints_the_task_and_what_was_written(bench: Bench) -> None:
    n = bench.new()
    bench.send("write", n, note="patched parse()")
    shown = bench.ok("show", step="review", case=n)
    assert "## The task\n# Fix the parser" in shown
    assert "## write — write send (write → review," in shown
    assert "patched parse()" in shown


def test_todo_lists_cases_at_a_model_step_oldest_first(bench: Bench) -> None:
    a, b, c = bench.new(), bench.new(), bench.new()
    bench.send("write", a)
    bench.send("review", a, "check")  # 사람의 차례 — todo 에 없다
    bench.send("write", c)
    rows = [line.split(" ", 2)[:2] for line in bench.ok("todo").splitlines()]
    assert rows == [[str(b), "write"], [str(c), "review"]]


def test_status_lists_open_cases_and_all_with_closed(bench: Bench) -> None:
    a, b = bench.new(), bench.new("Second")
    bench.human(a, "drop", note="no")
    assert [r.split()[0] for r in bench.ok("status").splitlines()] == [f"#{b}"]
    assert len(bench.ok("status", "all").splitlines()) == 2


def test_step_text_is_prompt_commands_common_and_rules(bench: Bench) -> None:
    text = bench.ok("step-text", step="review")
    assert text.startswith("Review the change.\n\n## Your commands")
    assert "| `flow send write FILE` | write |" in text
    assert "| `flow send check FILE` | check |" in text
    assert "## How a cycle goes" in text
    # 공용 폴더: 절대 경로와 환경 값 이름, 건이 닫혀도 남는다는 것
    assert (
        f"- {bench.dir / 'shared'} is the flow's shared folder (also in `$FLOW_SHARED`)."
        in text
    )
    assert "it stays when a task closes" in text
    assert text.rstrip().endswith("## Rules for every step\n\nBe brief.")
    one = bench.ok("step-text", step="write")
    assert "| `flow send FILE` | review |" in one and "flow send review" not in one
    assert "a model step" in bench.refused("step-text", step="check")


def test_room_settings_are_the_steps_server_model_and_thinking(bench: Bench) -> None:
    assert bench.ok("room-settings", step="review").strip() == "local m2 on"
    assert bench.ok("room-settings", step="write").strip() == "local m off"


def test_view_has_steps_with_their_cases_and_the_done_column(bench: Bench) -> None:
    a, b, c = bench.new(), bench.new(), bench.new()
    bench.send("write", a)
    bench.send("review", a, "check")
    bench.human(b, "drop", note="no")
    v = bench.view()
    assert (v["name"], v["running"], v["open"], v["need_you"]) == ("t", False, 2, 1)
    assert v["shared"] == str(bench.dir / "shared")
    assert [(s["name"], s["to"]) for s in v["steps"]] == [
        ("write", ["review"]),
        ("review", ["write", "check"]),
        ("check", ["you", "write"]),
        ("you", []),
    ]
    assert [x["n"] for x in v["steps"][0]["cases"]] == [c]
    assert [x["n"] for x in v["steps"][2]["cases"]] == [a]
    assert [x["n"] for x in v["done"]] == [b]


def test_view_case_says_what_the_person_may_do(bench: Bench) -> None:
    n = bench.new()
    v = bench.view_case(n)
    assert (v["human"], v["sends"], v["accept"], v["closed"]) == (
        False,
        [],
        False,
        False,
    )
    bench.send("write", n)
    bench.send("review", n, "check")
    v = bench.view_case(n)
    assert (v["human"], v["sends"], v["accept"]) == (True, ["you", "write"], False)
    bench.human(n, "send", "you", note="ok")
    v = bench.view_case(n)
    assert (v["human"], v["sends"], v["accept"]) == (True, [], True)
    bench.human(n, "accept")
    assert bench.view_case(n)["closed"] is True


# ── 의견(note) — 건은 그 자리에 있다 ──


def test_a_person_adds_a_note_and_the_case_stays(bench: Bench) -> None:
    n = bench.new()
    bench.human(n, "note", note="Reviewed by AI. Looks fine.")
    assert bench.state(n) == "write"
    (e,) = bench.events(n)
    assert (e["by"], e["name"], e["from_state"], e["to_state"], e["note"]) == (
        "human",
        "write note",
        "write",
        "write",
        "Reviewed by AI. Looks fine.",
    )


def test_note_is_for_a_person_on_an_open_case_with_text(bench: Bench) -> None:
    n = bench.new()
    note = bench.note(bench.tmp / "room", "x")
    said = bench.refused("note", note, step="write", case=n)
    assert "only a person adds a note (FLOW_STEP=human)" in said
    assert "usage: flow note FILE" in bench.human(n, "note", ok=False)
    assert "is empty" in bench.human(n, "note", note="  ", ok=False)
    bench.human(n, "drop", note="no")
    assert f"case #{n} is closed" in bench.human(n, "note", note="late", ok=False)


def test_notes_do_not_count_as_coming_back(bench: Bench) -> None:
    n = bench.new()
    bench.human(n, "note", note="one")
    bench.human(n, "note", note="two")
    assert "first time" in bench.run("next", step="write", case=n).stdout


def test_noted_until_the_case_moves(bench: Bench) -> None:
    n = bench.new()
    assert bench.view_case(n)["noted"] is False
    bench.human(n, "note", note="careful with the parser")
    assert bench.view_case(n)["noted"] is True
    assert bench.view()["steps"][0]["cases"][0]["noted"] is True
    bench.send("write", n)
    assert bench.view_case(n)["noted"] is False
    assert bench.view()["steps"][1]["cases"][0]["noted"] is False


def test_only_open_cases_carry_noted(bench: Bench) -> None:
    """의견 칩은 열린 건에만 — done 의 건에는 ``noted`` 가 없다(닫힌 건의 사건을 읽지 않는다)."""
    a, b = bench.new(), bench.new()
    bench.human(a, "note", note="first")
    bench.human(a, "drop", note="no")
    v = bench.view()
    (done,) = v["done"]
    assert done["n"] == a and "noted" not in done
    assert v["steps"][0]["cases"] == [
        {"n": b, "title": "Fix the parser", "state": "write", "noted": False}
    ]
