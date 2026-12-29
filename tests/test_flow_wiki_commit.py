"""건이 닫히면 보드가 흐름의 wiki 를 커밋한다(v1.79.0) — `agent-cli wiki commit`. 가짜 agent-cli 는 `test_flow_wiki` 의 것이고,
여기서는 커밋도 적는다."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest
from test_flow_engine import FLOW
from test_flow_model_closes import FLOW as BY_MODEL
from test_flow_wiki import Tidied, _note, _wiki

from agent_board import side_run
from agent_board.flow import bundle, serve

pytestmark = pytest.mark.usefixtures("side_spec")

COMMIT = """if sys.argv[1:3] == ["wiki", "commit"]:
    inbox = here.parent / "home" / ".agent-cli" / "wikis" / "shop" / "inbox"
    saw = {"args": sys.argv[3:], "decided": len(list(inbox.glob("*/decisions.md"))), "runs": len(list((here / "runs").iterdir()))}
    with (here / "commits").open("a") as f:
        f.write(json.dumps(saw) + chr(10))
    code, said = json.loads((here / "commit-says").read_text())
    print(said)
    sys.exit(code)
"""
OLD = "╭─ Error ─╮\n│ No such command 'commit'. │\n╰─────────╯"


class Committed(Tidied):
    def __init__(self, *args) -> None:
        super().__init__(*args)
        exe = self.here / "agent-cli"
        text, first = exe.read_text(), "if sys.argv[1] == "
        exe.write_text(text.replace(first, COMMIT + first, 1))
        self.answers(0, "Committed 1a2b3c4 in shop: `ports.md`.")

    def answers(self, code: int, said: str) -> None:
        (self.here / "commit-says").write_text(json.dumps([code, said]))

    def commits(self) -> list[dict]:
        file = self.here / "commits"
        lines = file.read_text().splitlines() if file.exists() else []
        return [json.loads(line) for line in lines]

    def messages(self) -> list[str]:
        assert all(c["args"][:2] == ["shop", "--message"] for c in self.commits())
        return [c["args"][2] for c in self.commits()]


@pytest.fixture
def lab(tmp_path: Path, monkeypatch, wiki_root):
    made = []

    def start(flow: dict) -> Committed:
        made.append(Committed(tmp_path, monkeypatch, flow, wiki_root / "shop"))
        return made[-1]

    yield start
    for one in made:
        (one.here / "gate").touch()
        one.inst.end_jobs()
        one.board.close()


@pytest.mark.parametrize("how", ["accept", "drop"])
def test_a_closed_task_commits_the_wiki_once(lab, how) -> None:
    lab = lab(_wiki(FLOW, tidy=False))
    n = lab.bench.new()
    lab.bench.send("write", n)
    lab.lap()
    assert lab.commits() == [] and "commit" not in lab.inst.state()
    if how == "accept":
        lab.bench.send("review", n, "check")
        lab.bench.human(n, "send", "you", note="Good.")
        lab.bench.human(n, "accept")
    else:
        lab.bench.human(n, "drop", note="Not needed.")
    lab.lap()
    lab.lap()
    assert lab.messages() == [f"t #{n}: Fix the parser"]
    said = lab.inst.state()["commit"]
    assert re.fullmatch(r"\d\d-\d\d \d\d:\d\d · Committed 1a2b3c4 in shop: `ports\.md`\.", said)  # fmt: skip
    assert said in serve.flow_page(lab.inst.state(), "")


def test_a_task_that_a_model_closed_is_committed_too(lab) -> None:
    lab = lab(_wiki(BY_MODEL))
    n = lab.bench.new()
    lab.bench.send("write", n)
    note = lab.bench.note(lab.bench.tmp / "c", "It holds.")
    lab.bench.ok("accept", note, step="check", case=n)
    lab.lap()
    assert lab.messages() == [f"t #{n}: Fix the parser"]


def test_the_commit_comes_before_the_notes_and_the_tidy(lab) -> None:
    lab = lab(_wiki(FLOW))
    n = lab.bench.new()
    _note(lab.wiki, bundle.of_case(lab.bench.dir, n))
    lab.bench.human(n, "drop", note="Not needed.")
    assert lab.lap() == "Tidying the wiki…"
    (seen,) = lab.commits()
    assert (seen["decided"], seen["runs"]) == (0, 0)
    assert list(lab.wiki.glob("inbox/*/decisions.md"))
    # 정리가 도는 동안 닫힌 건은 그 정리 뒤에
    m = lab.dropped()
    lab.started(1)
    lab.lap()
    assert len(lab.commits()) == 1
    lab.tidied()
    lab.lap()
    assert lab.messages() == [f"t #{n}: Fix the parser", f"t #{m}: Fix the parser"]


def test_tasks_closed_between_two_laps_are_one_commit(lab) -> None:
    lab = lab(_wiki(FLOW))
    lab.dropped()
    last = lab.dropped()
    lab.lap()
    assert lab.messages() == [f"t #{last}: Fix the parser"]


def test_no_tidy_model_and_a_busy_server_do_not_hold_it(lab) -> None:
    lab = lab(_wiki(FLOW))
    (lab.wiki / "wiki.json").unlink()
    lab.dropped()
    lab.bench.new()
    lab.lap()
    assert len(lab.commits()) == 1 and lab.runs() == []


def test_a_flow_without_a_wiki_commits_nothing(lab) -> None:
    lab = lab(FLOW)
    lab.dropped()
    lab.lap()
    assert lab.commits() == [] and "commit" not in lab.inst.state()


def test_a_wiki_nobody_wrote_yet_is_not_committed(lab) -> None:
    lab = lab(_wiki(FLOW))
    (lab.wiki / "wiki.json").unlink()
    lab.wiki.rmdir()
    lab.dropped()
    lab.lap()
    assert lab.commits() == []


@pytest.mark.parametrize(
    "code,said,line",
    [
        (1, "Could not commit shop: disk full", "Could not commit shop: disk full"),
        (2, OLD, "Could not commit shop: agent-cli 10.199.0 or newer is needed."),
        (1, "", "Could not commit shop: agent-cli said nothing (exit 1)."),
    ],
)
def test_a_commit_that_fails_says_so_and_the_flow_goes_on(
    lab, code, said, line
) -> None:
    lab = lab(_wiki(FLOW))
    lab.answers(code, said)
    lab.dropped()
    assert lab.lap() == "Tidying the wiki…"
    assert lab.inst.state()["commit"].endswith(f" · {line}")
    lab.lap()
    assert len(lab.commits()) == 1  # 다음에 건이 닫힐 때 그 문서까지 담는다


def test_an_instance_that_ended_commits_nothing(lab) -> None:
    lab = lab(_wiki(FLOW))
    lab.dropped()
    lab.inst.tidy.look()
    lab.inst.tidy.close()
    lab.inst.tidy.commit()
    assert lab.commits() == []


def test_a_commit_that_cannot_run(tmp_path, monkeypatch) -> None:
    said = side_run.commit(str(tmp_path / "none"), "shop", "t #1: x")
    assert said.startswith("Could not commit shop: agent-cli could not start: ")
    slow = tmp_path / "slow"
    slow.write_text(f"#!{sys.executable}\nimport time\ntime.sleep(30)\n")
    slow.chmod(0o755)
    monkeypatch.setattr(side_run, "COMMIT_S", 0.3)
    said = side_run.commit(str(slow), "shop", "t #1: x")
    assert said == "Could not commit shop: it did not finish in 0.3 seconds."
