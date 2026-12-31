"""목표가 있는 흐름(v1.80.0) — 열린 일이 없으면 목표의 모델이 다음 일을 쓴다. 앞 일의 결과에서 시작한다.

바퀴를 이 프로세스에서 한 번씩 돌린다. `agent-cli` 는 `test_flow_audit` 의 가짜다: 받은 것을 적고, 시험이 정한 답을 쓰고, 시험이
`gate` 를 열 때까지 끝나지 않는다. 앞쪽은 폴더가 없는 목표(가짜 보드), 뒤쪽은 폴더가 있는 목표(진짜 보드와 진짜 git)."""

from __future__ import annotations

import copy
import json
import shutil
import sys
import tempfile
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

from agent_board.flow import serve
from agent_board.flow.goal import Stuck, judge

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
    assert lab.lap() == "Nothing to do — add a task"
    assert lab.line() == "Goal: 2 tasks made. Press Stop, then Start to go on."
    lab.inst.stop()
    assert lab.line() == "Goal: 2 tasks made. Press Start to go on."
    lab.inst.switch(True)
    assert lab.line() == "Goal: 0 of 2 tasks made since Start."
    lab.asked()
    assert lab.bench.view_case(3)["title"] == "Check ports.md"


def test_done_ends_it_until_the_next_start(make) -> None:
    lab = make(_flow())
    lab.asked(DONE)
    assert lab.lap() == "Nothing to do — add a task"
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
    said = f"Goal: no next task — {why}. Press Stop, then Start to ask again."
    assert lab.line() == said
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
    shown = serve.case_page(lab.bench.view_case(1), "/f/t", "t", seen=state)
    assert "Written by AI. It is &lt;old&gt;." in shown
    lab.dropped()
    lab.bench.new()
    shown = serve.case_page(lab.bench.view_case(2), "/f/t", "t", seen=state)
    assert "Written by AI" not in shown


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
    return _flow(flow, folder=str(folder), how="share")


def _works(folder: Path, branch: str, start: str, *names: str) -> str:
    """방이 할 일 — ``start`` 에서 브랜치를 갈라 파일마다 커밋 하나. 저장소의 checkout 은 main 그대로다 → 마지막 커밋."""
    git(folder, "checkout", "-q", "-b", f"flow/t-{branch}", start)
    last = start
    for name in names:
        last = commit(folder, name)
    git(folder, "checkout", "-q", "main")
    return last


def test_the_first_task_starts_at_the_repository(work, project) -> None:  # noqa: F811
    head = git(project, "rev-parse", "HEAD")
    (project / "loose.txt").write_text("not committed")
    w = work(_shared(project))
    before = git(project, "worktree", "list")
    case = w.task()
    assert (case["repo"]["branch"], case["repo"]["start"]) == ("main", head)
    run = w.runs()[0]
    assert run["files"]["files.txt"] == "a.txt  1\n"
    assert str(w.temp) in run["args"][-1]
    assert git(project, "worktree", "list") == before
    assert list(w.temp.iterdir()) == []


@pytest.mark.parametrize("flow", [MINE, MODELS])
def test_the_next_task_starts_at_the_last_result(work, project, flow) -> None:  # noqa: F811
    w = work(_shared(project, flow))
    start = w.task()["repo"]["start"]
    made = _works(project, "1-write-A", start, "b.txt")
    w.lab.send("write", 1)
    if flow is MODELS:
        made = _works(project, "1-check-A", made, "c.txt")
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
    start = w.task()["repo"]["start"]
    made = _works(project, "1-write-A", start, "b.txt")
    w.lab.send("write", 1)
    w.lab.human(1, "accept")
    assert w.task()["repo"]["start"] == made
    _works(project, "2-write-A", made, "bad.txt")
    w.lab.send("write", 2)
    w.lab.human(2, "drop", note="Wrong.")
    assert w.task()["repo"]["start"] == made
    _works(project, "3-write-A", made)  # 커밋이 없다
    w.lab.send("write", 3)
    w.lab.human(3, "accept")
    case = w.task()
    assert case["n"] == 4
    assert (case["repo"]["branch"], case["repo"]["start"]) == ("flow/t-1-write-A", made)


def test_a_persons_task_is_not_a_result(work, project) -> None:  # noqa: F811
    w = work(_shared(project))
    (w.lab.dir / "state" / "started").unlink()
    head = git(project, "rev-parse", "HEAD")
    file = w.lab.note(w.lab.tmp / "h", "# Mine")
    w.lab.ok("new", "repo", str(project.resolve()), file, step="human")
    _works(project, "1-write-A", head, "b.txt")
    w.lab.send("write", 1)
    w.lab.human(1, "accept")
    w.lab.inst.switch(True)
    assert w.task()["repo"]["start"] == head


def test_another_folder_starts_anew(work, project, tmp_path_factory) -> None:  # noqa: F811
    """목표의 폴더를 바꾸면 옛 폴더의 결과에서 시작하지 않는다 — 같은 이름의 브랜치가 거기 있어도."""
    w = work(_shared(project))
    start = w.task()["repo"]["start"]
    _works(project, "1-write-A", start, "b.txt")
    w.lab.send("write", 1)
    (w.lab.dir / "state" / "started").unlink()
    w.lab.human(1, "accept")
    other = tmp_path_factory.mktemp("copy") / "other"
    shutil.copytree(project, other)
    w.lab.write_flow(_shared(other))
    w.lab.inst.switch(True)
    assert w.task()["repo"]["start"] == start


def test_a_folder_that_is_no_repository_stops_it(work, tmp_path_factory) -> None:
    folder = tmp_path_factory.mktemp("plain")
    w = work(_shared(folder))
    assert w.stuck() == "that folder is not a git repository"
    assert w.runs() == []


def test_a_folder_that_is_gone_stops_it(work, tmp_path_factory) -> None:
    folder = tmp_path_factory.mktemp("plain") / "gone"
    w = work(_shared(folder))
    assert w.stuck() == f"There is no folder at {folder}"


def test_a_copied_result_is_the_next_start(work, tmp_path_factory) -> None:
    """앞 일의 결과 글에서 시작한다 — 지운 글이면 그 앞의 것."""
    folder = tmp_path_factory.mktemp("plain").resolve()
    w = work(_flow(MINE, folder=str(folder), how="copy"))
    (w.lab.dir / "state" / "started").unlink()

    def accepted(n: int, text: str) -> str:
        post = w.board.post({"a.txt": text})
        file = w.lab.note(w.lab.tmp / "h", "# Next")
        w.lab.ok("goal", "why", "copy", post, str(folder), file, step="human")
        (w.lab.dir / "state" / "started").touch()
        w.lab.woken("write/A")
        w.lab.send("write", n)
        kept = w.lab.room("write/A")
        w.lab.human(n, "accept")
        (w.lab.dir / "state" / "started").unlink()
        w.lab.lap()
        return kept

    first = accepted(1, "one")
    second = accepted(2, "two")
    w.lab.inst.switch(True)
    case = w.task()
    assert case["files"]["source"] == second
    assert w.runs()[-1]["files"]["files.txt"] == "a.txt  3\n"
    assert str(w.board.ws(second)) in w.runs()[-1]["args"][-1]
    assert w.lab.view()["last_folder"] == {"path": str(folder), "shared": False}
    w.lab.human(3, "drop", note="No.")
    w.board.store.delete(second)
    assert w.task()["files"]["source"] == first
