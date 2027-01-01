"""목표가 있는 흐름(v1.80.0) — 열린 일이 없으면 목표의 모델이 다음 일을 쓴다. 앞 일의 결과에서 시작한다.

바퀴를 이 프로세스에서 한 번씩 돌린다. `agent-cli` 는 `test_flow_audit` 의 가짜다: 받은 것을 적고, 시험이 정한 답을 쓰고, 시험이
`gate` 를 열 때까지 끝나지 않는다. 앞쪽은 폴더가 없는 목표(가짜 보드), 뒤쪽은 폴더가 있는 목표(진짜 보드와 진짜 git)."""

from __future__ import annotations

import copy
import html
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import SIDE_SPEC
from test_flow_audit import FAKE, Audited
from test_flow_engine import FLOW
from test_flow_files_lap import LiveBoard, _lab
from test_flow_repo import project  # noqa: F401
from test_flow_wiki import WITH
from test_repo import commit, git

from agent_board import repo
from agent_board.flow import serve
from agent_board.flow.goal import Stuck, judge, legible, listing

GOAL = {"text": "Every page is true.", "endpoint": "far", "model": "big"}
NEXT = {"task": "# Check ports.md\n\nRead it.", "why": "It is the oldest page."}
DONE = {"done": True, "why": "Task #1 checked\nevery page."}


def _flow(flow: dict = FLOW, **goal) -> dict:
    return {**copy.deepcopy(flow), "goal": {**GOAL, **goal}}


class Aimed(Audited):
    def goal_ends(self) -> None:
        """도는 물음이 답하고 끝난다."""
        (self.here / "gate").touch()
        self.inst.goal.thread.join(timeout=10)
        assert self.inst.goal.server == ""
        (self.here / "gate").unlink()

    def asked(self, answer: dict | str | None = None) -> dict:
        """한 바퀴 돌아 물음 하나가 답한다 → 그 런이 받은 것."""
        if answer is not None:
            self.says(answer)
        before = len(self.runs())
        self.lap()
        run = self.started(before + 1)
        self.goal_ends()
        return run

    def dropped(self) -> int:
        """목표가 만든 일을 사람이 버린다."""
        (n,) = [c["n"] for s in self.bench.view()["steps"] for c in s["cases"]]
        self.bench.human(n, "drop", note="Not needed.\nReally.")
        return n

    def line(self) -> str:
        return self.inst.state()["goal"]


@pytest.fixture
def make(tmp_path: Path, monkeypatch, side_spec) -> Iterator:
    made = []

    def start(flow: dict) -> Aimed:
        made.append(Aimed(tmp_path, monkeypatch, flow))
        made[-1].says(NEXT)
        return made[-1]

    yield start
    for lab in made:
        (lab.here / "gate").touch()
        lab.inst.end_jobs()
        lab.board.close()


# ── 언제 ──


def test_a_goal_alone_writes_the_first_task(make) -> None:
    lab = make(_flow())
    assert lab.line() == "Goal: 0 of 10 tasks made since Start."
    assert lab.lap() == "Goal: writing the next task…"
    assert lab.line() == "Goal: writing the next task…"
    lab.started(1)
    lab.goal_ends()
    case = lab.bench.view_case(1)
    assert (case["title"], case["goal"]) == ("Check ports.md", NEXT["why"])
    assert lab.lap() == "Woke #1 write"
    assert lab.line() == "Goal: 1 of 10 tasks made since Start."
    assert len(lab.runs()) == 1  # 열린 일이 있는 동안 묻지 않는다


def test_a_flow_without_a_goal_does_nothing(make) -> None:
    lab = make(copy.deepcopy(FLOW))
    lab.inst.switch(True)
    assert lab.lap() == "Nothing to do — add a task"
    assert lab.runs() == [] and "goal" not in lab.inst.state()
    assert not (lab.bench.dir / "state" / "goal.json").exists()


def test_a_stopped_flow_does_not_ask(make) -> None:
    lab = make(_flow())
    lab.inst.stop()
    assert lab.lap() == "Stopped" and lab.runs() == []


def test_it_stops_after_the_tasks_of_one_start(make) -> None:
    lab = make(_flow(tasks=2))
    for _ in range(2):
        lab.asked()
        lab.dropped()
    assert lab.lap() == "Stopped" and not lab.bench.view()["running"]
    assert lab.line() == "Goal: 2 tasks made. Press Start to go on."
    lab.inst.switch(True)
    assert lab.line() == "Goal: 0 of 2 tasks made since Start."
    lab.asked()
    assert lab.bench.view_case(3)["title"] == "Check ports.md"


def test_done_ends_it_until_the_next_start(make) -> None:
    lab = make(_flow())
    lab.asked(DONE)
    assert lab.lap() == "Stopped" and not lab.bench.view()["running"]
    assert lab.line() == "Goal reached: Task #1 checked every page."
    lab.inst = serve.Instance("t", lab.board.url, "/f/t")  # 인스턴스가 다시 떠도
    lab.lap()
    assert len(lab.runs()) == 1 and lab.bench.view()["done"] == []
    lab.inst.switch(True)
    lab.asked(NEXT)
    assert lab.bench.view()["open"] == 1


@pytest.mark.parametrize(
    "answer,why",
    [
        ("no json", "the answer is not a JSON object"),
        ({"task": "x", "why": " "}, 'the answer has no "why"'),
        ({"why": "x"}, 'the answer has to hold either "task" or "done"'),
        ({**NEXT, "done": True}, 'the answer has to hold either "task" or "done"'),
    ],
)
def test_a_wrong_answer_is_not_asked_again(make, answer, why) -> None:
    lab = make(_flow())
    lab.asked(answer)
    lab.lap()
    assert lab.line() == f"Goal: no next task — {why}. Press Start to ask again."
    assert not lab.bench.view()["running"]
    assert len(lab.runs()) == 1 and lab.bench.view()["open"] == 0


def test_a_text_that_cannot_be_written_is_a_wrong_answer(make) -> None:
    lab = make(_flow())
    lab.asked('{"task": "x", "why": "a\\u0000b"}')
    lab.lap()
    assert len(lab.runs()) == 1 and "no next task" in lab.line()


def test_no_answer_stops_it_too(make) -> None:
    lab = make(_flow())
    lab.says(None)
    lab.asked()
    assert "no next task — there is no answer (agent-cli exit 1" in lab.line()
    lab.lap()
    assert len(lab.runs()) == 1


def test_the_last_audit_ends_before_the_flow_stops(make) -> None:
    lab = make({**_flow(tasks=1), "auditor": {"endpoint": "far", "model": "big"}})
    lab.asked()
    lab.lap()
    lab.dropped()
    assert lab.lap() == "Auditing…"
    assert lab.lap() == "Auditing…"
    lab.started(2)
    lab.end()
    assert lab.lap() == "Stopped"


def test_a_persons_task_runs_before_the_flow_stops(make) -> None:
    lab = make(_flow())
    lab.asked(DONE)
    lab.bench.new("# Mine")
    assert lab.lap() == "Woke #1 write"
    lab.dropped()
    assert lab.lap() == "Stopped"


def test_a_task_added_during_the_last_lap_keeps_it_running(make, monkeypatch) -> None:
    lab = make(_flow())
    lab.asked(DONE)
    dispatch = lab.inst.dispatch

    def late(view: dict) -> list[str]:
        said = dispatch(view)
        lab.bench.new("# Mine")
        return said

    monkeypatch.setattr(lab.inst, "dispatch", late)
    assert lab.lap() == "Nothing to do — add a task"
    assert lab.bench.view()["running"]


def test_a_task_added_after_the_look_is_not_doubled(make, monkeypatch) -> None:
    """바퀴가 본 뒤에 일이 생겼다(목표의 앞 물음이 막 만든 것일 수도 있다) — 또 묻지 않는다."""
    lab = make(_flow())
    look = lab.inst.goal.look

    def late(view: dict) -> None:
        look(view)
        lab.bench.new("# Mine")

    monkeypatch.setattr(lab.inst.goal, "look", late)
    lab.lap()
    assert lab.inst.goal.server == "" and lab.runs() == []


def test_a_task_a_person_adds_meanwhile_goes_first(make) -> None:
    lab = make(_flow())
    lab.lap()
    lab.started(1)
    lab.bench.new("# Mine")
    lab.goal_ends()
    assert lab.line() == "Goal: 0 of 10 tasks made since Start."
    assert "goal" not in lab.bench.view_case(1)
    lab.lap()
    assert len(lab.runs()) == 1
    lab.dropped()
    assert "#1 Mine — dropped" in lab.asked()["files"]["tasks.md"]
    assert lab.bench.view_case(2)["goal"] == NEXT["why"]


def test_stop_in_the_middle_records_nothing(make) -> None:
    lab = make(_flow())
    lab.inst.switch(True)
    before = lab.inst.goal.marks()
    lab.lap()
    lab.started(1)
    lab.inst.stop()
    assert lab.lap() == "Stopped"
    assert lab.inst.goal.marks() == before
    assert lab.bench.view()["open"] == 0 and list(lab.temp.iterdir()) == []


def test_it_takes_one_place_on_its_server(make) -> None:
    lab = make({**_flow(), "auditor": {"endpoint": "far", "model": "big"}})
    lab.bench.new()
    lab.dropped()
    assert lab.lap().startswith("Auditing…")  # 감사가 그 서버에 있다
    lab.started(1)
    assert lab.inst.goal.server == ""
    lab.end()
    assert "Goal: writing the next task…" in lab.lap()


def test_it_waits_for_the_wiki_tidy(make, wiki_root) -> None:
    lab = make({**_flow(), "wiki": "shop"})
    (wiki_root / "shop").mkdir(parents=True)
    (wiki_root / "shop" / "wiki.json").write_text(json.dumps(WITH))
    lab.bench.new()
    lab.dropped()
    assert lab.lap() == "Tidying the wiki…"
    lab.started(1)
    assert lab.lap() == "Tidying the wiki…"
    (lab.here / "gate").touch()
    lab.inst.tidy.thread.join(timeout=10)
    (lab.here / "gate").unlink()
    run = lab.asked()
    assert run["args"][0] == "run" and str(wiki_root / "shop") in run["args"][-1]


def test_a_tidy_waits_for_a_running_question(make, wiki_root) -> None:
    """목표가 묻는 동안 사람이 일을 넣고 버렸다 — 같은 서버다."""
    lab = make({**_flow(endpoint="local"), "wiki": "shop"})
    (wiki_root / "shop").mkdir(parents=True)
    lab.lap()
    (wiki_root / "shop" / "wiki.json").write_text(json.dumps(WITH))
    lab.started(1)
    lab.bench.new()
    lab.dropped()
    lab.lap()
    assert lab.inst.goal.server == "local"
    assert lab.inst.tidy.server == ""


# ── 무엇을 읽는가 ──


def test_what_the_model_reads(make) -> None:
    lab = make(_flow())
    for _ in range(4):
        lab.bench.new("# Look\n\nAt it.")
        lab.dropped()
    run = lab.asked()
    *flags, query = run["args"]
    assert flags[:7] == [
        *("run", "--endpoint", "far", "--model", "big", "--thinking", "off"),
    ]
    assert "files.txt" not in query and "wiki" not in query and "$" not in query
    files = run["files"]
    assert sorted(files) == [
        *("cases/2.md", "cases/3.md", "cases/4.md"),
        *("goal.md", "summary.md", "tasks.md"),
    ]
    assert files["goal.md"] == GOAL["text"]
    assert files["tasks.md"].splitlines()[0] == "- #1 Look — dropped: Not needed."


def test_the_model_may_think(make) -> None:
    lab = make(_flow(thinking="on"))
    assert lab.asked()["args"][5:7] == ["--thinking", "on"]


def test_the_answer_is_the_first_object() -> None:
    said = json.dumps(NEXT)
    assert judge(f"Here:\n```json\n{said}\n```") == (NEXT["task"], NEXT["why"])
    assert judge(json.dumps(DONE)) == ("", "Task #1 checked every page.")
    with pytest.raises(Stuck, match="is not a text"):
        judge('{"task": 3, "why": "x"}')


# ── 화면 ──


def test_the_screens_say_who_wrote_the_task(make) -> None:
    lab = make(_flow())
    lab.asked({**NEXT, "why": "It is <old>."})
    state = lab.inst.state()
    page = serve.flow_page(state, "/f/t")
    assert "<p class='sentence mute'>Goal: 1 of 10 tasks made since Start.</p>" in page
    assert page.count("<span class='chip'>AI</span>") == 1
    shown = serve.case_page(lab.bench.view_case(1), "/f/t", "t", seen=state)
    assert "Written by AI. It is &lt;old&gt;." in shown
    lab.dropped()
    lab.bench.new()
    shown = serve.case_page(lab.bench.view_case(2), "/f/t", "t", seen=state)
    assert "Written by AI" not in shown
    page = serve.flow_page(lab.inst.state(), "/f/t")
    assert page.count("<span class='chip'>AI</span>") == 1  # 닫힌 건에만


def test_the_flow_screen_shows_the_goal(make) -> None:
    lab = make(_flow(text="Every page\nis <true>."))
    shown = "<span class='clip'>Every page\nis &lt;true&gt;.</span>"
    line = "<p class='sentence mute'>Goal: 0 of 10 tasks made since Start.</p>"
    page = serve.flow_page(lab.inst.state(), "/f/t")
    assert f"{line}<details class='goal'><summary>{shown}" in page
    lab.inst.sentence = lab.lap()
    page = serve.flow_page(lab.inst.state(), "/f/t")  # 다음 일을 쓰는 동안에도
    assert shown in page and page.count("Goal: writing the next task…") == 1
    lab.bench.write_flow(copy.deepcopy(FLOW))
    assert "class='goal'" not in serve.flow_page(lab.inst.state(), "/f/t")


# ── 폴더가 있는 목표 ──

LINE = {"endpoint": "local", "model": "m", "thinking": "off"}
STEP = {"by": "model", "models": [LINE], "prompt": "Do it.", "to": []}
MINE = {
    "name": "t",
    "steps": [{**STEP, "name": "write"}, {"name": "you", "by": "human"}],
}
MODELS = {"name": "t", "steps": [{**STEP, "name": "write"}, {**STEP, "name": "check"}]}


class Work:
    """진짜 보드 위의 흐름과, 답이 정해진 가짜 agent-cli."""

    def __init__(self, tmp: Path, monkeypatch, flow: dict) -> None:
        self.here = tmp / "cli"
        (self.here / "runs").mkdir(parents=True)
        exe = self.here / "agent-cli"
        table = json.dumps(SIDE_SPEC)
        exe.write_text(
            FAKE.format(python=sys.executable, here=str(self.here), table=table)
        )
        exe.chmod(0o755)
        (self.here / "gate").touch()
        (self.here / "answer").write_text(json.dumps(NEXT))
        temp = tmp / "temp"
        temp.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(temp))
        self.temp = temp
        self.lab = _lab(tmp, monkeypatch, flow)
        monkeypatch.setenv("AGENT_BOARD_CLI", str(exe))
        self.board: LiveBoard = self.lab.board

    def runs(self) -> list[dict]:
        found = sorted((self.here / "runs").glob("*.json"))
        return [json.loads(f.read_text()) for f in found]

    def task(self) -> dict:
        """목표의 다음 일이 생길 때까지 돈다 → 그 건."""
        self.lab.until(lambda: self.lab.view()["open"], "no task")
        (n,) = [c["n"] for s in self.lab.view()["steps"] for c in s["cases"]]
        return self.lab.view_case(n)

    def stuck(self) -> str:
        goal = self.lab.inst.goal
        self.lab.until(lambda: goal.marks()["problem"], "it is not stuck")
        return goal.marks()["problem"]


@pytest.fixture
def work(tmp_path: Path, monkeypatch) -> Iterator:
    made = []

    def start(flow: dict) -> Work:
        made.append(Work(tmp_path, monkeypatch, flow))
        return made[-1]

    yield start
    for one in made:
        one.lab.inst.end_jobs()
        one.board.close()


def _shared(folder: Path, flow: dict = MINE) -> dict:
    return _flow(flow, folder=str(folder))


def _works(folder: Path, branch: str, start: str, *names: str) -> str:
    """방이 할 일 — ``start`` 에서 브랜치를 갈라 worktree 에서 파일마다 커밋 하나 → 마지막 커밋."""
    with tempfile.TemporaryDirectory() as tmp:
        room = Path(tmp) / "work"
        git(folder, "worktree", "add", "-q", str(room), "-b", f"flow/t-{branch}", start)
        last = start
        for name in names:
            last = commit(room, name)
        git(folder, "worktree", "remove", str(room))
    return last


def test_the_first_task_starts_at_the_repository(work, project) -> None:  # noqa: F811
    head = git(project, "rev-parse", "HEAD")
    (project / "loose.txt").write_text("not committed")
    w = work(_shared(project))
    before = git(project, "worktree", "list")
    case = w.task()
    assert (case["repo"]["branch"], case["repo"]["start"]) == ("main", head)
    assert Path(case["repo"]["path"]).parent == w.lab.dir / "repos"
    assert git(project, "branch", "--list", "flow/*") == ""
    run = w.runs()[0]
    assert run["files"]["files.txt"] == "a.txt  1\n"
    assert str(w.temp) in run["args"][-1]
    assert git(project, "worktree", "list") == before
    assert list(w.temp.iterdir()) == []


@pytest.mark.parametrize("flow", [MINE, MODELS])
def test_the_next_task_starts_at_the_last_result(work, project, flow) -> None:  # noqa: F811
    w = work(_shared(project, flow))
    here = w.task()["repo"]
    copy_ = Path(here["path"])
    made = _works(copy_, "1-write-A", here["start"], "b.txt")
    w.lab.send("write", 1)
    if flow is MODELS:
        made = _works(copy_, "1-check-A", made, "c.txt")
        file = w.lab.note(w.lab.tmp / "h", "Could not finish.")
        w.lab.ok("accept", file, step="check", case=1)
        result = "flow/t-1-check-A"
    else:
        w.lab.human(1, "accept")
        result = "flow/t-1-write-A"
    commit(project, "mine.txt")  # 사람의 브랜치는 보지 않는다
    case = w.task()
    assert (case["repo"]["branch"], case["repo"]["start"]) == (result, made)
    files = w.runs()[-1]["files"]
    assert "b.txt" in files["files.txt"] and "mine.txt" not in files["files.txt"]
    closed = "accepted: Could not finish." if flow is MODELS else "accepted"
    assert files["tasks.md"] == f"- #1 Check ports.md — {closed}\n"


def test_a_dropped_or_empty_task_leaves_the_result_before_it(work, project) -> None:  # noqa: F811
    w = work(_shared(project))
    here = w.task()["repo"]
    copy_ = Path(here["path"])
    made = _works(copy_, "1-write-A", here["start"], "b.txt")
    w.lab.send("write", 1)
    w.lab.human(1, "accept")
    assert w.task()["repo"]["start"] == made
    _works(copy_, "2-write-A", made, "bad.txt")
    w.lab.send("write", 2)
    w.lab.human(2, "drop", note="Wrong.")
    assert w.task()["repo"]["start"] == made
    _works(copy_, "3-write-A", made)  # 커밋이 없다
    w.lab.send("write", 3)
    w.lab.human(3, "accept")
    case = w.task()
    assert case["n"] == 4
    assert (case["repo"]["branch"], case["repo"]["start"]) == ("flow/t-1-write-A", made)


def test_a_persons_task_is_not_a_result(work, project) -> None:  # noqa: F811
    w = work(_shared(project))
    (w.lab.dir / "state" / "started").unlink()
    head = git(project, "rev-parse", "HEAD")
    assert w.lab.inst.new_task("# Mine", str(project), "") is None
    _works(Path(w.lab.view_case(1)["repo"]["path"]), "1-write-A", head, "b.txt")
    w.lab.send("write", 1)
    w.lab.human(1, "accept")
    w.lab.inst.switch(True)
    assert w.task()["repo"]["start"] == head


def test_another_folder_starts_anew(work, project, tmp_path_factory) -> None:  # noqa: F811
    """목표의 폴더를 바꾸면 옛 폴더의 결과에서 시작하지 않는다 — 같은 이름의 브랜치가 거기 있어도."""
    w = work(_shared(project))
    here = w.task()["repo"]
    start = here["start"]
    _works(Path(here["path"]), "1-write-A", start, "b.txt")
    w.lab.send("write", 1)
    (w.lab.dir / "state" / "started").unlink()
    w.lab.human(1, "accept")
    other = tmp_path_factory.mktemp("copy") / "other"
    shutil.copytree(project, other)
    w.lab.write_flow(_shared(other))
    w.lab.inst.switch(True)
    assert w.task()["repo"]["start"] == start


def _shown(case: dict) -> tuple[list[str], list[str]]:
    """일 화면의 저장소 줄들과 사람이 할 명령들."""
    said = html.unescape(serve.repo_lines(case))
    lines = re.findall(r"<div>(.*?)</div>", said)
    return lines, re.findall(r"<pre>(.*?)</pre>", said, re.DOTALL)


@pytest.mark.parametrize("kind", ["project", "plain"])
def test_what_the_screens_say_of_the_folder(work, kind, request) -> None:
    """목표의 일 뒤의 새 일 칸의 시작값과, 일 화면의 줄과 명령 — 명령은 그대로 돌려 본다."""
    folder = request.getfixturevalue(kind).resolve()
    w = work(_shared(folder))
    case = w.task()
    copy_, start = case["repo"]["path"], case["repo"]["start"]
    first = f"Repository: {copy_} · the flow's copy of {folder} · started from main ({start[:7]})"
    assert _shown(case)[0][0] == first
    assert w.lab.view()["last_folder"] == {"path": str(folder), "branch": "main"}
    _works(Path(copy_), "1-write-A", start, "b.txt")
    w.lab.send("write", 1)
    assert _shown(w.lab.view_case(1))[1] == []
    w.lab.human(1, "accept")
    lines, (take,) = _shown(w.lab.view_case(1))
    assert lines[-1] == f"Result: branch flow/t-1-write-A in {copy_}"
    out = w.temp.parent / "out"
    out.mkdir()
    head, *commands = take.splitlines()
    if kind == "project":
        assert head == f"# take the result into main in {folder}"
        out = folder
    else:
        assert head == "# get the files of the result in a new folder named result"
    for command in commands:
        _program, *args = shlex.split(command)
        git(out, *args)
    there = folder if kind == "project" else out / "result"
    assert (there / "a.txt").exists() and (there / "b.txt").exists()
    assert kind == "project" or not (folder / "b.txt").exists()


def test_the_result_of_a_later_task_goes_to_the_persons_branch(work, project) -> None:  # noqa: F811
    """둘째 일은 앞 결과의 브랜치에서 갈라졌지만, 합칠 곳은 사람의 브랜치다."""
    w = work(_shared(project))
    _accepted(w, 1, w.task()["repo"], "b.txt")
    _accepted(w, 2, w.task()["repo"], "c.txt")
    _lines, (take,) = _shown(w.lab.view_case(2))
    for command in take.splitlines()[1:]:
        _program, *args = shlex.split(command)
        git(w.temp, *args)
    assert git(project, "branch", "--show-current") == "main"
    assert (project / "b.txt").exists() and (project / "c.txt").exists()


def test_a_folder_that_is_no_repository_becomes_one(work, tmp_path_factory) -> None:
    folder = tmp_path_factory.mktemp("plain").resolve()
    (folder / "a.txt").write_text("first")
    w = work(_shared(folder))
    here = w.task()["repo"]
    assert here["branch"] == "main" and here["folder"] == str(folder)
    assert git(Path(here["path"]), "show", f"{here['start']}:a.txt") == "first"
    assert w.runs()[0]["files"]["files.txt"] == "a.txt  5\n"
    assert [p.name for p in folder.iterdir()] == ["a.txt"]


def test_a_folder_that_is_gone_stops_it(work, tmp_path_factory) -> None:
    folder = tmp_path_factory.mktemp("plain") / "gone"
    w = work(_shared(folder))
    assert w.stuck() == f"There is no folder at {folder}"


@pytest.fixture
def plain(tmp_path_factory) -> Path:
    folder = tmp_path_factory.mktemp("out").resolve() / "notes"
    folder.mkdir()
    (folder / "a.txt").write_text("first")
    return folder


def _accepted(w: Work, n: int, here: dict, *names: str) -> str:
    """건 ``n`` 의 방이 커밋하고 사람이 받아들인다 → 그 커밋."""
    made = _works(Path(here["path"]), f"{n}-write-A", here["start"], *names)
    w.lab.send("write", n)
    w.lab.human(n, "accept")
    return made


def test_a_folder_is_copied_once_and_results_go_on(work, plain) -> None:
    """첫 일은 폴더의 사본에서, 그다음은 앞 일의 결과에서 — 그 브랜치를 지웠으면 그 앞의 것."""
    w = work(_shared(plain))
    first = w.task()["repo"]
    assert w.board.plain() == {}
    one = _accepted(w, 1, first, "b.txt")
    (plain / "late.txt").write_text("결과가 있으면 원본을 보지 않는다")
    case = w.task()
    assert case["n"] == 2 and case["repo"]["start"] == one
    assert w.runs()[1]["files"]["files.txt"] == "a.txt  5\nb.txt  1\n"
    assert w.lab.view()["last_folder"] == {"path": str(plain), "branch": "main"}
    two = _accepted(w, 2, case["repo"], "c.txt")
    assert w.task()["repo"]["start"] == two
    w.lab.human(3, "drop", note="No.")
    git(Path(first["path"]), "branch", "-D", "flow/t-2-write-A")
    assert w.task()["repo"]["start"] == one
    assert w.board.plain() == {}
    assert sorted(p.name for p in plain.iterdir()) == ["a.txt", "late.txt"]


@pytest.mark.parametrize("kind", ["project", "plain"])
def test_without_a_result_it_starts_at_the_folder_as_it_is_now(
    work, kind, request
) -> None:
    folder = request.getfixturevalue(kind)
    w = work(_shared(folder))
    first = w.task()["repo"]
    w.lab.human(1, "drop", note="No.")
    if kind == "project":
        commit(folder, "late.txt")
    else:
        (folder / "late.txt").write_text("x")
    again = w.task()["repo"]
    assert again["path"] == first["path"] and again["start"] != first["start"]
    assert "late.txt" in w.runs()[1]["files"]["files.txt"]


def test_another_branch_starts_anew_and_the_first_goes_on(work, project) -> None:  # noqa: F811
    """목표의 브랜치를 바꾸면 그 브랜치의 지금 모습에서, 되돌리면 그 브랜치의 마지막 결과에서 시작한다."""
    git(project, "branch", "develop")
    w = work(_shared(project))

    def aim(branch: str) -> None:
        (w.lab.dir / "state" / "started").unlink(missing_ok=True)
        w.lab.write_flow(_flow(MINE, folder=str(project), branch=branch))
        w.lab.inst.switch(True)

    def at() -> tuple[str, str, str]:
        here = w.task()["repo"]
        return here["base"], here["branch"], here["start"]

    one = _accepted(w, 1, w.task()["repo"], "b.txt")
    assert at() == ("main", "flow/t-1-write-A", one)
    two = _accepted(w, 2, w.lab.view_case(2)["repo"], "c.txt")
    aim("develop")
    there = git(project, "rev-parse", "develop")
    assert at() == ("develop", "develop", there)
    three = _accepted(w, 3, w.lab.view_case(3)["repo"], "d.txt")
    assert at() == ("develop", "flow/t-3-write-A", three)
    w.lab.human(4, "drop", note="No.")
    aim("main")
    assert at() == ("main", "flow/t-2-write-A", two)


@pytest.mark.skipif(os.name == "nt", reason="names are text there")
def test_every_file_of_the_work_is_listed(tmp_path) -> None:
    """맨 위의 `tmp/` 도 일의 파일이다. UTF-8 이 아닌 이름은 읽을 수 있게 적는다."""
    (tmp_path / "tmp").mkdir()
    (tmp_path / "tmp" / "a.txt").write_text("one")
    (tmp_path / "STEP.md").write_text("x")
    said = listing(tmp_path, threading.Event())
    assert said == "STEP.md  1\ntmp/a.txt  3\n"
    assert legible(b"\xc7\xd1".decode("utf-8", "surrogateescape")) == "??"


def test_a_branch_that_is_gone_stops_it(work, project) -> None:  # noqa: F811
    w = work(_flow(MINE, folder=str(project), branch="develop"))
    said = f"The branch develop is not in {project.resolve()} now. Choose another"
    assert w.stuck() == said


def test_another_folder_is_copied_anew(work, plain, tmp_path_factory) -> None:
    w = work(_shared(plain))
    here = w.task()["repo"]
    (w.lab.dir / "state" / "started").unlink()
    _accepted(w, 1, here, "b.txt")
    w.lab.lap()
    other = tmp_path_factory.mktemp("other").resolve()
    w.lab.write_flow(_shared(other))
    w.lab.inst.switch(True)
    there = w.task()["repo"]
    assert there["folder"] == str(other) and there["path"] != here["path"]
    assert len(list((w.lab.dir / "repos").iterdir())) == 2


def test_a_failed_copy_stops_it(work, plain, monkeypatch) -> None:
    def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(repo, "run", broken)
    w = work(_shared(plain))
    goal = w.lab.inst.goal
    w.lab.until(lambda: goal.marks()["problem"] and not goal.server, "not stuck")
    assert goal.marks()["problem"] == f"could not copy {plain}: disk full"
    assert list((w.lab.dir / "repos").iterdir()) == []
    assert w.board.plain() == {} and w.lab.view()["open"] == 0


@pytest.mark.parametrize("how", ["stop", "person"])
def test_a_copy_without_a_task(work, plain, monkeypatch, how) -> None:
    """복사하는 동안 Stop 했거나 사람이 일을 넣었다."""
    begun, go, real = threading.Event(), threading.Event(), repo.run

    def slow(*args, **how):
        if "update-index" in args:
            begun.set()
            assert go.wait(10)
        return real(*args, **how)

    monkeypatch.setattr(repo, "run", slow)
    w = work(_shared(plain))
    inst = w.lab.inst
    inst.switch(True)
    before = inst.goal.marks()
    w.lab.lap()
    assert begun.wait(10)
    assert inst.state()["goal"] == "Goal: copying the folder…"
    assert w.lab.lap() == "Goal: copying the folder…"
    if how == "stop":
        inst.goal.halt.set()
    else:
        w.lab.new("# Mine")
    go.set()
    inst.goal.thread.join(timeout=10)
    assert inst.goal.marks() == before
    assert w.lab.view()["open"] == (how == "person")
    assert len(list((w.lab.dir / "repos").iterdir())) == (how == "person")


def test_an_old_way_to_use_the_folder_is_not_read(work, project) -> None:  # noqa: F811
    w = work(_flow(MINE, folder=str(project), how="share"))
    assert Path(w.task()["repo"]["path"]).parent == w.lab.dir / "repos"


def test_more_rooms_at_once_all_start(work, plain) -> None:
    """모델 셋인 단계를 하나씩 돌리다 셋으로 늘렸다 — 방이 시작할 것은 사람이 지울 수 있는 글이 아니다."""
    step = {**STEP, "name": "write", "models": [LINE] * 3, "ends": "merge"}
    flow = {"name": "t", "steps": [step, {"name": "you", "by": "human"}]}
    w = work(_shared(plain, flow))
    w.task()
    w.lab.woken("write/A")
    assert w.board.plain() == {}
    w.lab.write_flow({**_shared(plain, flow), "at_once": {"local": 3}})
    for who in "BC":
        w.lab.woken(f"write/{who}")


def test_the_result_has_what_a_person_had_the_room_commit(work, plain) -> None:
    """Accept 전에 기다리는 방이 커밋을 더했다."""
    w = work(_shared(plain))
    here = w.task()["repo"]
    _works(Path(here["path"]), "1-write-A", here["start"], "b.txt")
    w.lab.send("write", 1)
    with tempfile.TemporaryDirectory() as tmp:
        room = Path(tmp) / "work"
        git(Path(here["path"]), "worktree", "add", "-q", str(room), "flow/t-1-write-A")
        last = commit(room, "more.txt")
        git(Path(here["path"]), "worktree", "remove", str(room))
    w.lab.human(1, "accept")
    assert w.task()["repo"]["start"] == last
