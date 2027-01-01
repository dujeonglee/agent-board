"""마지막 단계가 건을 닫는다 — 사람이든 모델이든(v1.79.0). 모델인 마지막 단계의 방은 `flow accept FILE` 로 닫는다."""

from __future__ import annotations

import copy

import pytest
from test_flow_engine import FLOW as BY_YOU
from test_flow_engine import Bench
from test_flow_files import FLOW as SEVERAL
from test_flow_files import Log, start
from test_flow_merge import Rooms
from test_flow_repo import _branch, project, share  # noqa: F401
from test_repo import commit

from agent_board import wikis, writer
from agent_board.flow import serve
from agent_board.flow.definition import closes, problem

STEP = {"by": "model", "models": [{"endpoint": "local", "model": "m"}]}
# write → check(모델, write 로 되돌리거나 닫는다)
FLOW = {
    "name": "t",
    "steps": [
        {**STEP, "name": "write", "prompt": "Write it.", "to": []},
        {**STEP, "name": "check", "prompt": "Check it.", "to": ["write"]},
    ],
}


def _flow(*back: str, **more) -> dict:
    """닫는 단계가 ``back`` 으로 되돌릴 수 있는 흐름."""
    flow = {**copy.deepcopy(FLOW), **more}
    flow["steps"][1]["to"] = list(back)
    return flow


@pytest.fixture
def bench(tmp_path) -> Rooms:
    return Rooms(tmp_path, FLOW)


def _close(bench: Bench, n: int, text: str = "It holds.", code: int = 0) -> str:
    return bench.as_("check/A", n, "accept", bench.note(bench.tmp / "c", text), code=code)  # fmt: skip


# ── 정의 ──


def test_who_closes() -> None:
    assert problem(FLOW) is None and problem(BY_YOU) is None  # 가운데 사람도 그대로
    assert [closes(FLOW["steps"], i) for i in (0, 1)] == [False, True]
    assert not closes(BY_YOU["steps"], len(BY_YOU["steps"]) - 1)


# ── 닫기 ──


def test_the_last_room_closes_the_task_with_its_text(bench: Rooms) -> None:
    n = bench.new()
    bench.send("write", n)
    assert _close(bench, n) == f"case #{n}: check accept — now closed\n"
    e = bench.events(n)[-1]
    assert (e["by"], e["name"], e["from_state"], e["to_state"], e["note"]) == (
        *("check", "check accept", "check", "closed"),
        "It holds.",
    )
    assert bench.view()["need_you"] == 0


def test_a_close_that_is_refused_writes_nothing(bench: Rooms) -> None:
    n = bench.new()
    note = bench.note(bench.tmp / "r", "x")
    said = bench.refused("accept", note, step="write", case=n)
    assert "is at write; only the last step (check) accepts" in said
    bench.send("write", n)
    said = bench.refused("accept", note, step="write", case=n)
    assert "the check room's turn; this is write" in said
    assert "usage: flow accept FILE" in bench.refused("accept", step="check", case=n)
    assert "is empty" in _close(bench, n, " \n", code=2)
    # 사람은 모델의 단계를 대신 닫지 못한다 — 버리는 것은 언제나 된다
    assert "the check room's turn; this is human" in bench.human(n, "accept", ok=False)
    assert bench.view_case(n)["accept"] is False
    assert bench.state(n) == "check" and len(bench.events(n)) == 1
    bench.human(n, "drop", note="no")
    assert bench.state(n) == "closed"


def test_the_last_room_may_send_it_back(bench: Rooms) -> None:
    n = bench.new()
    bench.send("write", n)
    line = bench.ok("next", step="check", case=n)
    assert line.endswith("Finish with: flow accept FILE or flow send FILE\n")
    bench.send("check", n)
    assert bench.state(n) == "write"


def test_a_last_room_with_nowhere_to_send(tmp_path) -> None:
    bench = Rooms(tmp_path, _flow())
    n = bench.new()
    bench.send("write", n)
    line = bench.ok("next", step="check", case=n)
    assert line.endswith("Finish with: flow accept FILE\n")
    said = bench.send("check", n, ok=False)
    assert said == (
        "flow: check is the last step: close the task with flow accept FILE\n"
    )


# ── 결과 ──


def test_a_step_that_closes_passes_its_files() -> None:
    log = Log()
    log.merge("build")
    log.add("build", "send", "design")
    log.add("design", "accept", "closed")
    assert log.files()[0] == "design"


def test_the_folder_of_the_room_that_closed_is_the_result(bench: Rooms) -> None:
    n = start(bench)
    bench.send("write", n)
    _close(bench, n)
    (case,) = bench.view()["accepted"]
    at = case["files"]["at"]
    assert (at["step"], at["entrant"]) == ("check", "A")


def test_the_branch_of_the_room_that_closed_is_the_result(bench, project) -> None:  # noqa: F811
    n = share(bench, project)
    _branch(project, f"{n}-write-A")
    bench.send("write", n)
    said = _close(bench, n, code=2)
    assert f"your branch flow/t-{n}-check-A is not in" in said
    assert bench.state(n) == "check"
    commit(project, "fix")
    _branch(project, f"{n}-check-A")
    _close(bench, n)
    lines = serve.repo_lines(bench.view_case(n))
    assert f"Result: branch flow/t-{n}-check-A in " in lines
    assert f" flow/t-{n}-check-A\n" in lines and "merge FETCH_HEAD" in lines


# ── 방이 읽는 글 ──


@pytest.mark.parametrize(
    "back,rows",
    [
        ((), ""),
        (("write",), "\n| `flow send FILE` | write |"),
    ],
)
def test_the_commands_of_the_last_room(tmp_path, back, rows) -> None:
    text = Rooms(tmp_path, _flow(*back)).ok("step-text", step="check")
    table = "|---|---|\n| `flow accept FILE` | the task closes |"
    assert f"{table}{rows}\n\n## How" in text


def test_what_the_last_room_leaves(bench: Rooms, project) -> None:  # noqa: F811
    def last(n: int) -> str:
        text = bench.as_("check/A", n, "step-text")
        section = text[text.index("## Where files live") :].split("\n\n")[1]
        return section.strip().splitlines()[-1]

    assert last(bench.new()) == (
        "- Other than that, only what you send with `flow send` passes between steps."
    )
    assert last(start(bench)) == (
        "- When you close the task, this folder as you leave it is its result; "
        "a step you send it back to keeps its own folder."
    )
    n = share(bench, project)
    _branch(project, f"{n}-write-A")
    bench.send("write", n)
    assert last(n) == (
        "- When you close the task, your branch is its result; "
        "a step you send it back to keeps its own."
    )


@pytest.mark.parametrize("flow", [FLOW, BY_YOU, SEVERAL])
def test_step_md_names_the_wiki_only_when_there_is_one(tmp_path, flow) -> None:
    bench = Rooms(tmp_path, flow)
    bench.env["HOME"] = bench.env["USERPROFILE"] = str(tmp_path / "home")
    who = f"{flow['steps'][0]['name']}/A"
    n = bench.new()
    plain = bench.as_(who, n, "step-text")
    bench.write_flow({**flow, "wiki": "shop"})
    folder = tmp_path / "home" / ".agent-cli" / "wikis" / "shop"
    said = f"- {folder} is the wiki's folder. It is not the flow's shared folder.\n"
    text = bench.as_(who, n, "step-text")
    assert text.count(said) == 1 and text.replace(said, "") == plain
    assert wikis.root().parts[-2:] == (".agent-cli", "wikis")


# ── 화면과 질의 ──


@pytest.mark.parametrize(
    "flow,said",
    [
        (_flow(), "closes the task"),
        (_flow("write"), "sends to write, or closes the task"),
        (BY_YOU, "sends to the end"),
    ],
)
def test_where_the_last_step_leads(tmp_path, flow, said) -> None:
    steps = Rooms(tmp_path, flow).view()["steps"]
    assert serve.leads_to(steps, len(steps) - 1) == said


def test_the_prompt_writer_is_told_that_the_step_closes() -> None:
    said = writer.step_query(_flow(), 1)
    assert "2. check, done by a model, sends the task to nothing: it closes the task" in said  # fmt: skip
    assert "- `flow accept FILE` closes the task. FILE is a text file" in said
    assert "send it back" not in said
    said = writer.step_query(_flow("write"), 1)
    assert "It sends the task to: write, or closes it\n" in said
    assert "`flow send FILE` sends it back to: write. FILE is" in said
    assert "- when to close the task, and when to send it back to: write.\n" in said
