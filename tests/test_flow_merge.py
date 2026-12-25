"""모델이 여럿인 단계(v1.65.0) — 저마다 자기 방에서 같은 일을 하고, 모두 보내면 그 글이 전부 다음 단계로 간다.

엔진(사건·숨김·`next`·`STEP.md`)은 `test_flow_engine.Bench`, 배차 바퀴는 `test_flow_serve` 의 가짜 보드로 본다."""

from __future__ import annotations

import copy
import subprocess
import sys
import time
from pathlib import Path

import pytest
from test_flow_engine import Bench
from test_flow_serve import RoomBoard, Serve

from agent_board.flow.definition import picture, problem

# analyze(모델 셋, A·B 는 같은 서버) → fix(모델 하나, analyze 로 되돌리거나 you 로) → you(사람)
FLOW = {
    "name": "t",
    "steps": [
        {
            "name": "analyze",
            "by": "model",
            "models": [
                {
                    "endpoint": "omlx",
                    "model": "small",
                    "thinking": "off",
                    "angle": "Where the bug is",
                },
                {
                    "endpoint": "omlx",
                    "model": "big",
                    "thinking": "on",
                    "angle": "What else could break",
                },
                {"endpoint": "far", "model": "other", "thinking": "off"},
            ],
            "ends": "merge",
            "prompt": "Read the code.",
            "to": [],
        },
        {
            "name": "fix",
            "by": "model",
            "models": [{"endpoint": "omlx", "model": "small", "thinking": "off"}],
            "prompt": "Fix it.",
            "to": ["analyze", "you"],
        },
        {"name": "you", "by": "human", "to": ["analyze"]},
    ],
}


class Rooms(Bench):
    """참가자의 방에서 부르는 엔진 — `FLOW_ENTRANT` 를 넣는다."""

    def as_(self, who: str, n: int, *args: str, code: int = 0) -> str:
        """``who`` 는 `analyze/A` 처럼 — 거절(code 2)이면 까닭."""
        step, _, entrant = who.partition("/")
        out = self.start(step, entrant, n, *args).communicate()
        proc = self.last
        assert proc.returncode == code, out
        return out[1] if code else out[0]

    def start(self, step: str, entrant: str, n: int, *args: str) -> subprocess.Popen:
        env = {
            **self.env,
            "FLOW_NAME": "t",
            "FLOW_STEP": step,
            "FLOW_ENTRANT": entrant,
            "FLOW_CASE": str(n),
        }
        self.last = subprocess.Popen(
            [sys.executable, "-m", "agent_board.flow", *args],
            cwd=self.tmp,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        return self.last

    def part(self, who: str, n: int, text: str, code: int = 0) -> str:
        room = self.tmp / "rooms" / f"{n}-{who.replace('/', '-')}"
        return self.as_(who, n, "send", self.note(room, text), code=code)


@pytest.fixture
def bench(tmp_path: Path) -> Rooms:
    return Rooms(tmp_path, FLOW)


def flow_with(i: int, **change) -> dict:
    """FLOW 의 사본에서 단계 i(0 부터)의 칸을 바꾼 것 — None 이면 그 칸을 뺀다."""
    f = copy.deepcopy(FLOW)
    for k, v in change.items():
        if v is None:
            f["steps"][i].pop(k)
        else:
            f["steps"][i][k] = v
    return f


# ── 정의 ──

LINE = {"endpoint": "e", "model": "m"}


@pytest.mark.parametrize(
    ("flow", "said"),
    [
        (FLOW, None),
        (flow_with(0, to=["fix"]), None),
        (flow_with(0, models=None), "Step 1 (analyze) needs at least one model."),
        (flow_with(0, models=[]), "Step 1 (analyze) needs at least one model."),
        (
            flow_with(0, models=[LINE, {"endpoint": "e"}]),
            "Step 1 (analyze) needs a server and a model for B.",
        ),
        (
            flow_with(0, models=[LINE] * 27),
            "Step 1 (analyze) has more than 26 models.",
        ),
        (
            flow_with(0, ends=None),
            "Step 1 (analyze) has several models, so its ends is merge or vote.",
        ),
        (
            flow_with(0, ends="pick"),
            "Step 1 (analyze) has several models, so its ends is merge or vote.",
        ),
        (
            flow_with(0, to=["fix", "you"]),
            "Step 1 (analyze) merges what its models send, so it sends to one step.",
        ),
        (
            flow_with(1, ends="merge"),
            "Step 2 (fix) has one model, so it has no ends.",
        ),
    ],
)
def test_the_definition_of_several_models(flow, said) -> None:
    assert problem(flow) == said


def test_a_flow_written_before_1_65_is_not_a_definition() -> None:
    old = flow_with(1, models=None, endpoint="omlx", model="small", thinking="off")
    assert problem(old) == "Step 2 (fix) needs at least one model."


def test_the_picture_says_how_many_and_how_it_ends() -> None:
    drawn = picture(FLOW["steps"])
    assert drawn.count("3 models · merge</text>") == 1
    assert drawn.count(" models · ") == 1


# ── 방이 받는 것 ──


def test_each_room_gets_its_own_model_and_angle(bench: Rooms) -> None:
    assert bench.as_("analyze/A", 1, "room-settings") == "omlx small off\n"
    assert bench.as_("analyze/B", 1, "room-settings") == "omlx big on\n"
    a = bench.as_("analyze/A", 1, "step-text")
    assert a.startswith(
        "Read the code.\n\n## Your angle\n\nWhere the bug is\n\n## Your commands\n"
    )
    assert "| `flow send FILE` | fix, when every model has sent |" in a
    assert "## Other models do this step too" in a
    assert "What else could break" not in a
    c = bench.as_("analyze/C", 1, "step-text")  # 관점이 없는 줄
    assert "## Your angle" not in c and "## Other models do this step too" in c
    fix = bench.as_("fix/A", 1, "step-text")
    assert "Other models" not in fix and fix == bench.ok("step-text", step="fix")


def test_a_room_that_is_not_one_of_the_models_is_refused(bench: Rooms) -> None:
    n = bench.new()
    for entrant in ("", "D"):
        said = bench.as_(f"analyze/{entrant}", n, "next", code=2)
        assert f"unknown model {entrant!r} (FLOW_ENTRANT); analyze has A, B, C" in said


# ── 사건·숨김·차례 ──


def test_the_task_goes_on_when_every_model_has_sent(bench: Rooms) -> None:
    n = bench.new()
    assert "Finish with: flow send FILE" in bench.as_("analyze/B", n, "next")
    assert bench.part("analyze/B", n, "callers") == (
        "case #1: analyze part — waiting for the other models\n"
    )
    assert bench.as_("analyze/B", n, "next") == (
        "NOTHING — case #1 is analyze; this room has sent, waiting for the other "
        "models. Stop.\n"
    )
    assert bench.as_("analyze/A", n, "next").startswith("STEP analyze — case #1")
    assert bench.part("analyze/B", n, "again", code=2) == (
        "flow: this room has already sent for case #1 at analyze\n"
    )
    rows = bench.ok("todo").splitlines()
    assert [r.split(" ", 2)[1] for r in rows] == ["analyze/A", "analyze/C"]
    bench.part("analyze/A", n, "the loop")
    assert bench.state(n) == "analyze"
    assert bench.view()["steps"][0]["cases"][0]["sent"] == ["A", "B"]
    assert bench.part("analyze/C", n, "no tests") == (
        "case #1: analyze send — now fix\n"
    )
    assert [
        (e["by"], e["name"], e["from_state"], e["to_state"], e["note"])
        for e in bench.events(n)
    ] == [
        ("analyze/B", "analyze part", "analyze", "analyze", "callers"),
        ("analyze/A", "analyze part", "analyze", "analyze", "the loop"),
        ("analyze/C", "analyze part", "analyze", "analyze", "no tests"),
        ("analyze", "analyze send", "analyze", "fix", "Merged 3 parts."),
    ]


def test_the_others_text_is_hidden_until_all_have_sent(bench: Rooms) -> None:
    n = bench.new()
    bench.human(n, "note", note="mind the tests")
    bench.part("analyze/A", n, "the loop")
    assert "the loop" in bench.as_("analyze/A", n, "show")  # 자기 글
    for who in ("analyze/B", "fix/A"):
        seen = bench.as_(who, n, "show")
        assert "the loop" not in seen and "analyze part" not in seen
        assert "mind the tests" in seen  # 사람의 의견은 모두 본다
    assert "the loop" in bench.ok("show", step="human", case=n)
    bench.part("analyze/B", n, "callers")
    bench.part("analyze/C", n, "no tests")
    for who in ("analyze/B", "fix/A"):
        seen = bench.as_(who, n, "show")
        assert "the loop" in seen and "callers" in seen and "no tests" in seen


def test_a_part_is_not_a_note_and_keeps_the_note_mark(bench: Rooms) -> None:
    n = bench.new()
    bench.part("analyze/A", n, "the loop")
    assert bench.view_case(n)["noted"] is False
    bench.human(n, "note", note="mind the tests")
    bench.part("analyze/B", n, "callers")
    assert bench.view_case(n)["noted"] is True  # 이번 방문에 의견이 있다


def test_every_model_sends_again_when_the_task_comes_back(bench: Rooms) -> None:
    n = bench.new()
    for e in "ABC":
        bench.part(f"analyze/{e}", n, f"first {e}")
    bench.as_("fix/A", n, "send", "analyze", bench.note(bench.tmp / "f", "look again"))
    said = bench.as_("analyze/A", n, "next")
    assert "back here after 1 earlier time(s)" in said  # 참가자의 글은 세지 않는다
    seen = bench.as_("analyze/A", n, "show")
    assert "first B" in seen and "look again" in seen  # 지난 방문의 글은 보인다
    bench.part("analyze/B", n, "second B")
    assert "second B" not in bench.as_("analyze/A", n, "show")
    assert bench.state(n) == "analyze"
    bench.part("analyze/A", n, "second A")
    bench.part("analyze/C", n, "second C")
    assert bench.state(n) == "fix"


def test_two_last_texts_at_once_move_the_task_once(bench: Rooms) -> None:
    """마지막 두 글을 두 프로세스가 함께 보내도 `send` 는 한 번이다."""
    n = bench.new()
    bench.part("analyze/A", n, "one")
    files = {e: bench.note(bench.tmp / "rooms" / e, f"from {e}") for e in "BC"}
    procs = [bench.start("analyze", e, n, "send", f) for e, f in files.items()]
    outs = [p.communicate() for p in procs]
    assert [p.returncode for p in procs] == [0, 0], outs
    names = [e["name"] for e in bench.events(n)]
    assert names == ["analyze part"] * 3 + ["analyze send"]
    assert bench.state(n) == "fix"


def test_dropping_midway_closes_the_task(bench: Rooms) -> None:
    n = bench.new()
    bench.part("analyze/A", n, "one")
    bench.human(n, "drop", note="no")
    assert "closed" in bench.part("analyze/B", n, "two", code=2)


# ── 배차 바퀴 ──


@pytest.fixture
def board(bench: Rooms):
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    (bench.dir / "state").mkdir()
    (bench.dir / "state" / "started").touch()
    yield rb
    rb.close()


def _wakes(rb: RoomBoard) -> list[str]:
    """깨운 차례대로 방의 이름(제목에서 흐름 이름을 뗀 것)."""
    title = {p["post_id"]: p["topic"].removeprefix("t ") for p in rb.created}
    return [
        title[r.split()[1].split(":")[0]]
        for r in rb.requests
        if r.startswith("POST ") and r.endswith(":/api/input")
    ]


def test_models_on_different_servers_run_together_and_take_turns_on_one(
    bench: Rooms, board: RoomBoard
) -> None:
    n = bench.new()
    second = bench.new("# Second")
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 2, "two wakes", 25)
        assert _wakes(board) == ["#1 analyze A", "#1 analyze C"]
        post_a, post_c = board.created
        assert post_a["flow"] == {
            "name": "t",
            "step": "analyze",
            "entrant": "A",
            "case": n,
        }
        assert (post_a["knobs"]["model"], post_c["endpoint"]) == ("small", "far")
        md = (Path(post_a["workspace"]) / "STEP.md").read_text(encoding="utf-8")
        assert "Where the bug is" in md
        post_a["status"] = post_c["status"] = "working"
        time.sleep(0.5)
        s = serve.state()
        assert s["entrants"] == {
            "1": "A working · B waiting for omlx · C working",
            "2": "A waiting · B waiting · C waiting",
        }
        page = serve.get("/")
        assert "A working · B waiting for omlx · C working</div>" in page
        assert "3 models · merge · sends to fix" in page
        assert " — What else could break</div>" in page
        # C 가 보내고 끝났다 — omlx 는 아직 A 의 것이라 아무도 깨우지 않고, 건 2 도 시작하지 않는다
        bench.part("analyze/C", n, "no tests")
        post_c["status"] = "running"
        serve.wait_for("A room is working: #1 analyze A")
        time.sleep(6)
        assert len(_wakes(board)) == 2
        # A 가 보내면 B 의 차례다
        bench.part("analyze/A", n, "the loop")
        post_a["status"] = "running"
        serve.wait_until(lambda: len(_wakes(board)) == 3, "the third wake")
        assert _wakes(board)[-1] == "#1 analyze B"
        assert serve.state()["entrants"]["1"] == "A sent · B working · C sent"
        case = serve.get(f"/case/{n}")
        assert "A sent · B working · C sent</div>" in case
        assert "<b>analyze/A</b> <span class='mute'>Where the bug is</span>" in case
        assert "<pre>the loop</pre>" in case  # 사람은 다 모이기 전에도 본다
        # 모두 보냈다 — fix 로 가거나(오래된 건) 건 2 가 시작한다
        bench.part("analyze/B", n, "callers")
        serve.wait_until(lambda: len(_wakes(board)) == 4, "the fourth wake")
        assert _wakes(board)[-1] == "#1 fix"
        assert second and "entrants" in serve.state()
    finally:
        serve.close()


def test_a_model_that_ends_without_sending_does_not_stop_the_others(
    bench: Rooms, board: RoomBoard
) -> None:
    """가짜 방은 깨우면 곧 끝난 것처럼 보인다 — A·C 가 보내지 않고 끝나도 B 는 자기 차례에 깨어나고, 건은 머문다."""
    n = bench.new()
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 3, "three wakes", 40)
        assert _wakes(board) == ["#1 analyze A", "#1 analyze C", "#1 analyze B"]
        serve.wait_for("Ended without sending: #1 analyze A", 25)
        s = serve.state()
        assert s["entrants"]["1"] == (
            "A ended without sending · B ended without sending · "
            "C ended without sending"
        )
        assert s["need_you"] == 1 and s["ended"] == {"1": "p1"}
        assert bench.state(n) == "analyze" and len(_wakes(board)) == 3
        # B 의 방이 사람에게 물으면 새로 깨우지 않는다
        board.created[2]["awaiting_input"] = True
        serve.wait_for("Waiting for your answer: #1 analyze B")
        assert "B waiting for your answer" in serve.state()["entrants"]["1"]
    finally:
        serve.close()


def test_a_step_that_has_begun_ends_before_an_older_task_starts(
    bench: Rooms, board: RoomBoard
) -> None:
    """건 1 이 되돌아왔어도, 이미 시작한 건 2 의 단계가 먼저 끝난다."""
    old, new = bench.new(), bench.new("# Second")
    bench.part("analyze/A", new, "one")
    bench.part("analyze/C", new, "three")
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 1, "a wake", 20)
        assert _wakes(board) == [f"#{new} analyze B"]
        assert bench.state(old) == "analyze"
    finally:
        serve.close()


def test_a_room_whose_model_is_gone_is_removed(bench: Rooms, board: RoomBoard) -> None:
    """고치기로 모델 줄이 빠졌으면 그 참가자의 방은 닫힌 건의 방처럼 지워진다."""
    n = bench.new()
    board.created.append(
        {
            "post_id": "p9",
            "topic": "t #1 analyze D",
            "flow": {"name": "t", "step": "analyze", "entrant": "D", "case": n},
            "status": "idle",
            "port": None,
        }
    )
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: "DELETE /api/posts/p9" in board.requests, "the delete")
    finally:
        serve.close()
