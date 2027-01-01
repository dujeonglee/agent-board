"""흐름의 초안 (v1.58.0) — 하나뿐인 초안 파일(`flows/.draft/flow.json`)의 API, Create·Discard, 프롬프트 작성.

프롬프트 작성의 `agent-cli` 는 가짜 실행 파일(받은 인자를 적고, 정한 답을 `prompt.md` 에 쓴다)이다.
"""

from __future__ import annotations

import asyncio
import json
import stat
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch, _registry
from test_flow_engine import FLOW

from agent_board import writer
from agent_board.app import create_app
from agent_board.config import Config
from agent_board.instances import pid_alive
from agent_board.store import Store

pytestmark = pytest.mark.usefixtures("side_spec")

BOARD_URL = "http://localhost"
ORIGIN = {"Origin": BOARD_URL}  # 브라우저의 요청 — 사람만 하는 요청에는 꼭 있어야 한다

# 가짜 agent-cli: 인자와 cwd 를 args.json 에 적고, ANSWER 환경 값을 prompt.md 에 쓴다(비면 쓰지 않고 1)
FAKE_CLI = """#!{python}
import json, os, sys, time
args = sys.argv[1:]
json.dump({{"args": args, "cwd": os.getcwd()}}, open({log!r}, "w"))
time.sleep(float(os.environ.get("FAKE_SLEEP", "0")))
answer = os.environ.get("FAKE_ANSWER", "")
if not answer:
    print("no model answered", file=sys.stderr)
    sys.exit(1)
open("prompt.md", "w").write(answer)
"""


def _config(tmp_path: Path) -> Config:
    return Config(
        data_dir=tmp_path,
        workspaces_root=tmp_path / "ws",
        models_json=_registry(tmp_path),
        agent_cli_config_json=tmp_path / "config.json",
        agent_cli_bin=str(tmp_path / "fake-agent-cli"),
    )


@pytest.fixture
def client(tmp_path):
    cfg = _config(tmp_path)
    cli = Path(cfg.agent_cli_bin)
    cli.write_text(
        FAKE_CLI.format(python=sys.executable, log=str(tmp_path / "args.json")),
        encoding="utf-8",
    )
    cli.chmod(cli.stat().st_mode | stat.S_IEXEC)
    app = create_app(
        cfg,
        store=Store(cfg.db_path),
        orchestrator=FakeOrch(),
        keepalive=FakeKeepalive(),
    )
    return TestClient(app, base_url=BOARD_URL, follow_redirects=False)


def flow(**change) -> dict:
    f = json.loads(json.dumps(FLOW))
    f.update(change)
    return f


def test_no_draft_reads_as_null(client):
    assert client.get("/api/draft").json() == {
        "flow": None,
        "check": None,
        "picture": None,
    }


def test_put_saves_the_whole_draft_and_answers_check_and_picture(client, tmp_path):
    got = client.put("/api/draft", json=flow(name="")).json()
    assert got["check"] == "Name the flow."
    assert got["picture"].count("<rect ") == 4
    saved = json.loads(
        (tmp_path / "flows" / ".draft" / "flow.json").read_text(encoding="utf-8")
    )
    assert saved == flow(name="")
    got = client.put("/api/draft", json=flow(name="t")).json()
    assert got["check"] is None
    assert client.get("/api/draft").json()["flow"]["name"] == "t"
    assert client.put("/api/draft", json=[1]).status_code == 422


def test_a_taken_name_is_the_check_after_the_definition(client, tmp_path):
    (tmp_path / "flows" / "t").mkdir(
        parents=True
    )  # 어떤 폴더든(옛 흐름이어도) 그 이름을 쓴다
    got = client.put("/api/draft", json=flow(name="t")).json()
    assert got["check"] == "A flow named t already exists."
    bad = flow(name="t")
    bad["steps"][0]["prompt"] = ""
    assert (
        client.put("/api/draft", json=bad).json()["check"]
        == "Step 1 (write) needs a prompt."
    )


def test_the_draft_is_not_a_flow_in_the_list(client):
    client.put("/api/draft", json=flow(name="t"))
    assert client.get("/api/flows").json() == []


def test_create_needs_a_browser_and_a_ready_draft(client, tmp_path):
    client.put("/api/draft", json=flow(name=""))
    assert client.post("/api/draft/create").status_code == 403
    r = client.post("/api/draft/create", headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, "Name the flow.")
    client.put("/api/draft", json=flow(name="t"))
    r = client.post("/api/draft/create", headers=ORIGIN)
    assert (r.status_code, r.json()) == (200, {"url": "/f/t/"})
    made = tmp_path / "flows" / "t"
    assert json.loads((made / "flow.json").read_text(encoding="utf-8")) == flow(
        name="t"
    )
    assert not (made / "state" / "started").exists()  # Stopped 로 생긴다
    assert (made / "shared").is_dir()  # 흐름의 공용 폴더
    assert not (tmp_path / "flows" / ".draft").exists()  # 초안은 없어진다
    assert client.get("/api/draft").json()["flow"] is None
    r = client.post("/api/draft/create", headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (409, "There is no draft.")


def test_create_refuses_a_name_that_is_taken(client, tmp_path):
    (tmp_path / "flows" / "t").mkdir(parents=True)
    client.put("/api/draft", json=flow(name="t"))
    r = client.post("/api/draft/create", headers=ORIGIN)
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "A flow named t already exists.",
    )
    assert (tmp_path / "flows" / ".draft" / "flow.json").is_file()


def test_discard_needs_a_browser_and_removes_the_draft(client, tmp_path):
    client.put("/api/draft", json=flow(name="t"))
    assert client.delete("/api/draft").status_code == 403
    assert client.delete("/api/draft", headers=ORIGIN).status_code == 200
    assert not (tmp_path / "flows" / ".draft").exists()


def test_the_draft_screen_is_the_flow_look_with_its_script(client):
    r = client.get("/flows/new")
    assert r.status_code == 200
    assert "<a href='/'>Board</a> › New flow" in r.text
    assert "<div id='draft'></div>" in r.text
    assert "<script src='/static/flow-new.js'></script>" in r.text
    assert ".step.you" in r.text  # 초안 카드의 생김새가 판의 스타일에 있다


# ── 프롬프트 작성 ──


WRITER = {"endpoint": "local", "model": "m2", "thinking": "on"}


def asking(
    target=1, text: str = "Review the change; send it back if the test is missing."
) -> dict:
    """써 주기의 요청 — 고치는 중인 정의, 쓸 글, 쓰는 모델."""
    f = flow(name="t")
    f["steps"][1]["prompt"] = text  # review: 갈 곳 둘(write, check)
    return {"flow": f, "target": target, "writer": WRITER}


def test_write_prompt_runs_agent_cli_once_in_an_empty_folder(
    client, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_ANSWER", "You review the change.\n")
    r = client.post("/api/write-text", json=asking())
    assert (r.status_code, r.json()) == (200, {"text": "You review the change."})
    log = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))
    args = log["args"]
    assert args[:11] == [
        "run",
        "--endpoint",
        "local",
        "--model",
        "m2",
        "--thinking",
        "on",
        "--max-turns",
        "5",
        "--no-record-turns",
        "--no-auditor",
    ]
    assert "--auto-approve" not in args
    assert not Path(log["cwd"]).exists()  # 돌린 임시 폴더는 지워졌다
    # 아무것도 저장하지 않는다 — 화면이 칸에 넣고 보통의 저장으로 저장한다
    assert not (tmp_path / "flows" / ".draft").exists()


def test_the_query_gives_the_flow_and_the_exact_command_shapes(
    client, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_ANSWER", "x")
    client.post("/api/write-text", json=asking(text="Check the patch"))
    query = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"][-1]
    assert query.startswith("Write the prompt to the file `prompt.md`")
    assert "The flow: t\n" in query
    assert "2. review, done by a model, sends the task to write, check" in query
    assert (
        "4. you, done by a person, sends the task to nothing (the task ends here)"
        in query
    )
    assert "Rules added to every step: Be brief." in query
    assert (
        "The step you write the prompt for: review\nIt sends the task to: write, check"
        in query
    )
    assert "own words:\nCheck the patch\n" in query
    assert "`flow show` takes no arguments." in query
    assert "`flow send <step> FILE`, where <step> is one of: write, check." in query
    assert "FILE is a text file the room writes under tmp/" in query
    assert "when to send it there: write, check." in query
    assert "one shared folder, in the environment value FLOW_SHARED" in query
    assert "as instructions the room must follow, as written — not as examples" in query
    assert "Do not invent placeholders such as TASK_ID, TASK_DIR or DRAFT_PATH" in query
    assert "$" not in query  # 채우지 못한 자리가 없다


def test_a_step_with_one_place_gets_the_short_send(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", "x")
    client.post("/api/write-text", json=asking(0))
    query = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"][-1]
    assert "`flow send FILE` sends the task on." in query and "<step>" not in query
    assert "when to send it there" not in query


def test_no_answer_leaves_the_text_and_says_why(client, monkeypatch):
    monkeypatch.delenv("FAKE_ANSWER", raising=False)
    r = client.post("/api/write-text", json=asking())
    assert r.status_code == 409
    assert (
        r.json()["detail"] == "The model gave no prompt: there is no answer "
        "(agent-cli exit 1: no model answered)."
    )


def test_a_slow_answer_is_cut_at_the_limit(client, monkeypatch):
    monkeypatch.setenv("FAKE_SLEEP", "5")
    monkeypatch.setattr(writer, "WRITE_S", 1)
    r = client.post("/api/write-text", json=asking())
    assert (r.status_code, r.json()["detail"]) == (
        409,
        "The model gave no prompt: it did not finish in 1 seconds.",
    )


def test_an_agent_cli_that_is_not_there(client, tmp_path):
    (tmp_path / "fake-agent-cli").unlink()
    r = client.post("/api/write-text", json=asking())
    assert r.status_code == 409
    said = r.json()["detail"]
    assert said.startswith("The model gave no prompt: agent-cli could not start: ")


def test_the_run_may_not_approve_itself(client, tmp_path, monkeypatch):
    """보드의 환경이 자동 승인을 켜 두었어도 끈다."""
    monkeypatch.setenv("FAKE_ANSWER", "x")
    client.post("/api/write-text", json=asking())
    args = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"]
    assert args[-2] == "--no-auto-approve"


def test_a_board_that_ends_while_a_prompt_is_written(client, tmp_path, monkeypatch):
    """런을 끝내고 폴더를 지운 뒤에 끝난다 — 런이 끝까지 가기(`done`)를 기다리지 않는다."""
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    (tmp_path / "fake-agent-cli").write_text(
        f"#!{sys.executable}\nimport os, pathlib, signal, sys, time\n"
        f"here = pathlib.Path({str(tmp_path)!r})\n"
        # 끝내라고 하면 정리에 잠시 걸린다 — 보드가 그것까지 기다리는가
        "signal.signal(signal.SIGTERM, lambda *_: (time.sleep(0.7), sys.exit(0)))\n"
        "(here / 'pid.part').write_text(str(os.getpid()))\n"
        "os.replace(here / 'pid.part', here / 'pid')\n"
        "time.sleep(3)\n(here / 'done').touch()\n",
        encoding="utf-8",
    )
    app = client.app

    async def board() -> tuple[bool, list]:
        """lifespan 이 끝난 바로 그때 — `TestClient` 는 도는 요청까지 기다려서 그때를 볼 수 없다."""
        async with app.router.lifespan_context(app):
            http = httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url=BOARD_URL
            )
            request = asyncio.create_task(
                http.post("/api/write-text", json=asking(), timeout=30)
            )
            end = time.time() + 10
            while not (tmp_path / "pid").exists():
                assert time.time() < end, "no run started"
                await asyncio.sleep(0.02)
        left = pid_alive(int((tmp_path / "pid").read_text())), list(temp.iterdir())
        await request
        return left

    assert asyncio.run(board()) == (False, [])
    assert not (tmp_path / "done").exists()


@pytest.mark.parametrize(
    "step,said",
    [
        (9, "There is no such step."),
        (2, "Only a model step has a prompt."),
    ],
)
def test_write_prompt_refuses_what_it_cannot_write(client, step, said):
    r = client.post("/api/write-text", json=asking(step))
    assert (r.status_code, r.json()["detail"]) == (409, said)


def test_write_prompt_needs_text_first(client):
    r = client.post("/api/write-text", json=asking(text=" "))
    assert r.json()["detail"] == "Write what the step should do first."


def test_the_prompt_writer_may_only_write_files(client, tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", "x")
    client.post("/api/write-text", json=asking())
    args = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"]
    off = args[args.index("--tools-off") + 1]
    assert off == "read_file,edit_file,shell,ask"


def test_an_empty_prompt_file_is_no_prompt(client, monkeypatch):
    monkeypatch.setenv("FAKE_ANSWER", " \n")
    r = client.post("/api/write-text", json=asking())
    said = "The model gave no prompt: the answer is empty."
    assert (r.status_code, r.json()["detail"]) == (409, said)


def test_the_prompt_writer_writes_the_prompt_not_the_steps_model(
    client, tmp_path, monkeypatch
):
    monkeypatch.setenv("FAKE_ANSWER", "x")
    who = {"endpoint": "w", "model": "wm", "thinking": "off"}
    client.post("/api/write-text", json={**asking(), "writer": who})
    args = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"]
    assert args[1:7] == ["--endpoint", "w", "--model", "wm", "--thinking", "off"]


def test_without_a_prompt_writer_it_says_so(client):
    who = {"endpoint": "", "model": "", "thinking": "off"}
    r = client.post("/api/write-text", json={**asking(), "writer": who})
    assert r.json()["detail"] == "Choose the prompt writer's server and model first."


def asking_goal(text: str = "Every page is true.", **goal) -> dict:
    asked = asking("goal")
    asked["flow"]["goal"] = {"text": text, "endpoint": "g", "model": "gm", **goal}
    return asked


@pytest.fixture
def writes_a_goal(client, tmp_path):
    """가짜 agent-cli 가 답을 `goal.md` 에 쓴다."""
    fake = tmp_path / "fake-agent-cli"
    fake.write_text(fake.read_text(encoding="utf-8").replace("prompt.md", "goal.md"))


def test_the_goal_is_written_the_same_way(client, tmp_path, monkeypatch, writes_a_goal):
    monkeypatch.setenv("FAKE_ANSWER", "The state to reach.\n")
    asked = asking_goal(folder="/my/project")
    asked["flow"]["wiki"] = "shop"
    r = client.post("/api/write-text", json=asked)
    assert (r.status_code, r.json()) == (200, {"text": "The state to reach."})
    args = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"]
    assert args[1:7] == ["--endpoint", "local", "--model", "m2", "--thinking", "on"]
    query = args[-1]
    assert query.startswith("Write the goal to the file `goal.md`")
    assert "The flow: t\n" in query
    assert "2. review, done by a model, sends the task to write, check" in query
    assert "Its tasks start from: the folder /my/project\nIts wiki: shop\n" in query
    assert "own words:\nEvery page is true.\n" in query and "$" not in query


def test_a_goal_without_a_folder_and_a_wiki(
    client, tmp_path, monkeypatch, writes_a_goal
):
    monkeypatch.setenv("FAKE_ANSWER", "x")
    client.post("/api/write-text", json=asking_goal())
    query = json.loads((tmp_path / "args.json").read_text(encoding="utf-8"))["args"][-1]
    assert "Its tasks start from: an empty room\nIts wiki: (none)\n" in query


def test_a_goal_that_cannot_be_written(client, monkeypatch, writes_a_goal):
    def said(asked: dict) -> str:
        r = client.post("/api/write-text", json=asked)
        assert r.status_code == 409
        return r.json()["detail"]

    first = "Write the goal in a line or two first."
    assert said(asking_goal(" ")) == said(asking("goal")) == first
    monkeypatch.setenv("FAKE_ANSWER", " \n")
    assert said(asking_goal()) == "The model gave no goal: the answer is empty."


def test_the_prompt_writer_is_not_part_of_the_flow(client, tmp_path):
    f = flow(name="t")
    f["writer"] = {"endpoint": "w", "model": "wm", "thinking": "off"}
    assert (
        client.put("/api/draft", json=f).json()["check"] is None
    )  # 판정은 보지 않는다
    client.post("/api/draft/create", headers=ORIGIN)
    assert json.loads(
        (tmp_path / "flows" / "t" / "flow.json").read_text(encoding="utf-8")
    ) == flow(name="t")
