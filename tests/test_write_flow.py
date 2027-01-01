"""흐름 쓰기(v1.84.0) — 사람의 글로 모델이 흐름을 짜거나 프리셋을 고른다(`POST /api/write-flow`).

고정하는 것: 질의에 드는 프리셋의 모양, 답을 프리셋 모양으로 옮기는 법, 걸린 답을 한 번만 다시 묻는 것, 거절의 문장들, 아무것도 저장하지
않는 것, 화면이 요청을 끊으면 런이 끝나는 것. 모델은 가짜 agent-cli 다.
"""

from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from test_flow_draft import asking, client  # noqa: F401

from agent_board import writer
from agent_board.instances import pid_alive

pytestmark = pytest.mark.usefixtures("side_spec")

WHO = {"endpoint": "e", "model": "m", "thinking": "on"}


def step(name: str, *to: str, **more) -> dict:
    return {"name": name, "by": "model", "to": [*to], "does": f"Do {name}."} | more


YOU = {"name": "you", "by": "human", "to": ["write"]}
GOOD = {"rules": "Korean.", "steps": [step("write", "you", models=[{}]), YOU]}
LOST = {"steps": [step("write", "you"), step("check", "you"), YOU]}
LOST_SAYS = "No step sends the task to check."


@pytest.fixture
def answers(tmp_path: Path):
    """차례로 낼 답을 정한다 → 지금까지 물은 글을 주는 함수. None 은 답 파일을 쓰지 않는다."""

    def put(*given, sleep: float = 0):
        texts = [a if a is None or isinstance(a, str) else json.dumps(a) for a in given]
        (tmp_path / "answers.json").write_text(json.dumps(texts), encoding="utf-8")
        (tmp_path / "fake-agent-cli").write_text(
            f"#!{sys.executable}\nimport json, os, pathlib, sys, time\n"
            f"here = pathlib.Path({str(tmp_path)!r})\n"
            "n = len(list(here.glob('asked-*')))\n"
            "(here / f'asked-{n}').write_text(json.dumps(sys.argv[1:]))\n"
            "(here / 'pid.part').write_text(str(os.getpid()))\n"
            "os.replace(here / 'pid.part', here / 'pid')\n"
            f"time.sleep({sleep})\n"
            "answer = json.loads((here / 'answers.json').read_text())[n]\n"
            "if answer is not None:\n"
            "    open('flow.json', 'w').write(answer)\n",
            encoding="utf-8",
        )
        return lambda: [
            json.loads(f.read_text())[-1] for f in sorted(tmp_path.glob("asked-*"))
        ]

    return put


def ask(client, text: str = "Write a report.", who: dict = WHO):  # noqa: F811
    return client.post("/api/write-flow", json={"text": text, "writer": who})


# ── 질의 ──


def row(name: str, description: str, *steps: dict) -> dict:
    return {
        "name": name,
        "description": description,
        "flow": {"rules": "Hidden.", "steps": [*steps]},
    }


def test_the_query_shows_what_each_preset_is_for_and_how_it_is_built() -> None:
    line = {"thinking": "on", "angle": "wrong: not true now"}
    look = step("look", "you", models=[line, line], ends="merge", prompt="Secret.")
    plain = {k: v for k, v in step("a", models=[{}]).items() if k != "does"}
    got = writer.flow_query(
        "Costs $5, {text} and $text.",
        [
            row("one", "For one.\nUse when: it is.", look, YOU),
            row("two", "Two.", plain),
        ],
    )
    assert "in their own words:\nCosts $5, {text} and $text.\n" in got
    assert "- `one`: For one.\n  Use when: it is.\n- `two`: Two.\n" in got
    shape = (
        '`one`: {"steps": [{"name": "look", "by": "model", "to": ["you"], "does": "Do look.", '
        '"models": [{"angle": "wrong: not true now"}, {"angle": "wrong: not true now"}], "ends": "merge"}, '
        '{"name": "you", "by": "human", "to": ["write"]}]}\n'
    )
    assert shape in got
    assert "`two`: {" not in got  # `does` 가 없으면 구조는 보이지 않는다
    assert "Secret." not in got and "Hidden." not in got


def test_only_presets_that_say_something_and_can_start_are_offered(
    client,  # noqa: F811
    answers,
    tmp_path,
) -> None:
    mine = tmp_path / "flows" / ".presets"
    mine.mkdir(parents=True)
    steps = [{**step("write", "you", models=[{}]), "prompt": "Write."}, YOU]
    for name, said, listed in (
        ("good", "Reports.", steps),
        ("silent", "", steps),
        ("broken", "Broken.", steps[:1]),
    ):
        preset = {"description": said, "steps": listed}
        (mine / f"{name}.json").write_text(json.dumps(preset), encoding="utf-8")
    asked = answers(GOOD)
    assert ask(client).status_code == 200
    (query,) = asked()
    assert "- `good`: Reports.\n" in query and "- `sw-improve`: " in query
    assert "`silent`" not in query and "`broken`" not in query


# ── 답 ──


def test_an_answer_becomes_a_draft_without_servers_and_nothing_is_saved(
    client,  # noqa: F811
    answers,
    tmp_path,
) -> None:
    review = step("review", "you", models=[{"angle": "speed"}, {}], ends="merge", x=1)
    asked = answers({"rules": "Korean.", "steps": [review, {**YOU, "to": ["review"]}]})
    r = ask(client)
    assert (r.status_code, len(asked())) == (200, 1)
    assert r.json() == {
        "preset": None,
        "flow": {
            "rules": "Korean.",
            "steps": [
                {
                    "name": "review",
                    "by": "model",
                    "to": ["you"],
                    "models": [
                        {"thinking": "off", "angle": "speed"},
                        {"thinking": "off"},
                    ],
                    "ends": "merge",
                    "tools_off": ["ask"],
                    "prompt": "Do review.",
                },
                {"name": "you", "by": "human", "to": ["review"]},
            ],
        },
    }
    assert not (tmp_path / "flows").exists()


def test_rules_given_as_a_list_are_a_line_each(client, answers) -> None:  # noqa: F811
    answers({**GOOD, "rules": ["Do not change code.", "Write in Korean."]})
    rules = ask(client).json()["flow"]["rules"]
    assert rules == "Do not change code.\nWrite in Korean."


def test_does_given_as_a_list_is_a_line_each(client, answers) -> None:  # noqa: F811
    write = step("write", "you", does=["Read it.", "Write it."])
    answers({"steps": [write, YOU]})
    prompt = ask(client).json()["flow"]["steps"][0]["prompt"]
    assert prompt == "Read it.\nWrite it."


def test_a_chosen_preset_comes_as_it_is(client, answers) -> None:  # noqa: F811
    answers({"preset": "sw-improve"})
    rows = {p["name"]: p["flow"] for p in client.get("/api/presets").json()}
    assert ask(client).json() == {"preset": "sw-improve", "flow": rows["sw-improve"]}


@pytest.mark.parametrize(
    "first,why",
    [
        (LOST, LOST_SAYS),
        ("Sorry, {no", "The answer is not a JSON object."),
        ({"preset": "nope"}, "There is no preset named nope."),
    ],
)
def test_a_refused_answer_is_asked_once_more(client, answers, first, why) -> None:  # noqa: F811
    asked = answers(first, GOOD)
    assert ask(client).status_code == 200
    one, two = asked()
    was = first if isinstance(first, str) else json.dumps(first)
    assert two == (
        f"{one}\nYour last answer was refused: {why}\nIt was:\n{was}\n"
        "Write the whole object again with that put right."
    )


@pytest.mark.parametrize(
    "given,runs,said",
    [
        ([LOST, LOST], 2, LOST_SAYS),
        (["no", "no"], 2, "The answer is not a JSON object."),
        (["{}", "{}"], 2, "The flow file is not a flow definition."),
        (
            [LOST, {"steps": [1, {"by": "model", "models": 3}]}],
            2,
            "Step 1 is not a step.",
        ),
        (
            [LOST, {"steps": [step("write", "you", models="x"), YOU]}],
            2,
            "Step 1 (write) needs a server and a model.",
        ),
        ([None], 1, "there is no answer (agent-cli exit 0)."),
    ],
)
def test_what_cannot_be_a_flow_is_refused(client, answers, given, runs, said) -> None:  # noqa: F811
    asked = answers(*given)
    r = ask(client)
    assert (r.status_code, len(asked())) == (409, runs)
    assert r.json()["detail"] == f"The model gave no flow: {said}"


def test_the_words_and_the_model_come_first(client, answers) -> None:  # noqa: F811
    asked = answers(GOOD)
    for r, said in (
        (ask(client, " \n"), "Write what the flow should do first."),
        (ask(client, who={}), "Choose the server and model first."),
    ):
        assert (r.status_code, r.json()["detail"]) == (409, said)
    assert asked() == []


# ── 멈춤 ──


@pytest.fixture
def leave(client, answers, tmp_path):  # noqa: F811
    """요청을 보내고 런이 뜬 뒤에 끊는다 → 그 런의 pid. 진짜 서버에서 — `TestClient` 는 도중에 끊지 못한다."""
    server = uvicorn.Server(uvicorn.Config(client.app, port=0, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    end = time.time() + 20
    while not server.started:
        assert time.time() < end, "the board did not start"
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]

    def go(path: str, body: dict) -> int:
        answers(GOOD, sleep=60)
        with pytest.raises(httpx.ReadTimeout):
            httpx.post(f"http://127.0.0.1:{port}{path}", json=body, timeout=5)
        return int((tmp_path / "pid").read_text())

    yield go
    server.should_exit = True
    thread.join(20)


def ends(pid: int, seconds: float) -> bool:
    end = time.time() + seconds
    while pid_alive(pid):
        if time.time() > end:
            return False
        time.sleep(0.05)
    return True


@pytest.mark.parametrize(
    "path,body",
    [
        ("/api/write-flow", {"text": "x", "writer": WHO}),
        ("/api/write-text", asking()),
    ],
)
def test_the_run_ends_when_the_screen_leaves(leave, path, body) -> None:
    assert ends(leave(path, body), 20)
