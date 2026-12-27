"""옆 실행(`side_run.run`) — `agent-cli run` 한 번. `agent-cli` 는 받은 것을 적는 가짜 실행 파일이다."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

from agent_board import side_run
from agent_board.instances import pid_alive

FAKE = """#!{python}
import json, os, signal, sys, time
from pathlib import Path
here = Path({here!r})
{first}
files = {{str(p): p.read_text(encoding="utf-8") for p in Path(".").rglob("*") if p.is_file()}}
got = {{"args": sys.argv[1:], "cwd": os.getcwd(), "pid": os.getpid(), "files": files,
       "group": os.getpgid(0), "stdin": sys.stdin.read()}}
(here / "got.part").write_text(json.dumps(got))
os.replace(here / "got.part", here / "got.json")
{then}
"""
WHO = {"endpoint": "far", "model": "big", "thinking": "on"}
SLEEP = "time.sleep(30)"
RESULT = "Path(sys.argv[sys.argv.index('--result-file') + 1]).write_text('done')"


class Bench:
    def __init__(self, tmp: Path) -> None:
        self.tmp, self.temp = tmp, tmp / "temp"
        self.temp.mkdir()
        self.stop = threading.Event()

    def cli(self, then: str, first: str = "") -> None:
        exe = self.tmp / "agent-cli"
        exe.write_text(
            FAKE.format(
                python=sys.executable, here=str(self.tmp), first=first, then=then
            )
        )
        exe.chmod(0o755)

    def run(self, **change) -> str:
        how = {"turns": 3, "seconds": 20, "stop": self.stop, "files": {}}
        cli = str(self.tmp / "agent-cli")
        return side_run.run(cli, WHO, "Q?", **{**how, "writes": None, **change})

    def fails(self, **change) -> str:
        with pytest.raises(side_run.NoAnswer) as e:
            self.run(**change)
        return str(e.value)

    def got(self) -> dict:
        end = time.time() + 10
        while not (self.tmp / "got.json").exists():
            assert time.time() < end, "no run started"
            time.sleep(0.02)
        return json.loads((self.tmp / "got.json").read_text())

    def nothing_left(self) -> bool:
        return not pid_alive(self.got()["pid"]) and list(self.temp.iterdir()) == []


@pytest.fixture
def bench(tmp_path: Path, monkeypatch) -> Bench:
    b = Bench(tmp_path)
    monkeypatch.setattr(tempfile, "tempdir", str(b.temp))
    return b


def test_the_final_answer_of_the_run(bench: Bench) -> None:
    bench.cli(RESULT)
    assert bench.run() == "done"
    got = bench.got()
    place = Path(got["cwd"]).parent
    assert got["args"] == [
        *("run", "--endpoint", "far", "--model", "big", "--thinking", "on"),
        *("--max-turns", "3", "--no-record-turns"),
        *("--result-file", got["args"][11], "--no-auto-approve", "Q?"),
    ]
    # 모델의 폴더는 비어 있다 — 끝내는 답도 런의 출력도 그 밖이다
    assert Path(got["args"][11]).resolve() == (place / "answer.md").resolve()
    assert got["files"] == {} and got["stdin"] == ""
    assert got["group"] == got["pid"] != os.getpgid(0)
    assert bench.nothing_left()


def test_an_answer_the_model_writes_itself(bench: Bench) -> None:
    bench.cli("Path('answer.json').write_text('{}')")
    files = {"flow.json": "{}\n", "cases/1.md": "하나\n"}
    assert bench.run(writes="answer.json", files=files) == "{}"
    got = bench.got()
    assert "--result-file" not in got["args"]
    assert got["args"][-2:] == ["--no-auto-approve", "Q?"]
    assert got["files"] == files
    assert bench.nothing_left()


def test_a_run_without_an_answer_says_its_last_line(bench: Bench) -> None:
    bench.cli("print('one'); print('two'); sys.exit(1)")
    assert bench.fails() == "there is no answer (agent-cli exit 1: two)"
    assert bench.nothing_left()
    bench.cli("")
    assert bench.fails() == "there is no answer (agent-cli exit 0)"


def test_an_agent_cli_that_is_not_there(bench: Bench) -> None:
    assert bench.fails().startswith("agent-cli could not start: ")
    assert list(bench.temp.iterdir()) == []


def test_no_place_for_the_folder(bench: Bench, monkeypatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(bench.tmp / "gone"))
    assert bench.fails().startswith("agent-cli could not start: ")


def test_a_run_over_its_time_is_ended(bench: Bench) -> None:
    """시간을 넘기면 답을 썼어도 버린다."""
    bench.cli(f"{RESULT}; {SLEEP}")
    assert bench.fails(seconds=2) == "it did not finish in 2 seconds"
    assert bench.nothing_left()


def test_a_run_may_tidy_up_before_it_ends(bench: Bench) -> None:
    bench.cli(
        SLEEP,
        "def bye(*_):\n    (here / 'tidied').touch(); sys.exit(0)\n"
        "signal.signal(signal.SIGTERM, bye)",
    )
    bench.fails(seconds=2)
    assert (bench.tmp / "tidied").exists()


def test_a_run_that_will_not_end_is_killed(bench: Bench, monkeypatch) -> None:
    monkeypatch.setattr(side_run, "END_S", 0.3)
    bench.cli(SLEEP, "signal.signal(signal.SIGTERM, signal.SIG_IGN)")
    started = time.time()
    assert bench.fails(seconds=2) == "it did not finish in 2 seconds"
    assert time.time() - started < 10
    assert bench.nothing_left()


def test_stop_ends_the_run(bench: Bench) -> None:
    bench.cli(SLEEP)
    said: list[str] = []
    asking = threading.Thread(target=lambda: said.append(bench.fails()))
    asking.start()
    bench.got()
    bench.stop.set()
    asking.join(timeout=10)
    assert said == ["it was stopped"]
    assert bench.nothing_left()


def test_a_stop_that_came_first_leaves_no_run(bench: Bench) -> None:
    bench.cli(SLEEP)
    bench.stop.set()
    assert bench.fails() == "it was stopped"
    assert list(bench.temp.iterdir()) == []
    time.sleep(0.5)
    got = bench.tmp / "got.json"  # 무엇을 적기도 전에 끝났을 수 있다
    assert not got.exists() or not pid_alive(json.loads(got.read_text())["pid"])


def test_the_auditor_of_the_environment(bench: Bench, monkeypatch) -> None:
    """보드의 환경이 켜 둔 감사자를 명령이 끄지 않는다."""
    monkeypatch.setenv("AGENT_CLI_AUDITOR", "1")
    bench.cli("Path('answer.json').write_text('{}')")
    bench.run(writes="answer.json")
    assert "--no-auditor" not in bench.got()["args"]


def test_an_agent_cli_that_lists_no_tools(bench: Bench) -> None:
    """도구의 표를 주지 않는 agent-cli 로도 런이 뜬다 — 도구가 모두 켜진 채로."""
    bench.cli("Path('answer.json').write_text('{}')")
    assert bench.run(writes="answer.json") == "{}"
    assert "--tools-off" not in bench.got()["args"]
