"""투표로 끝나는 단계(v1.66.0) — 바퀴마다 모두가 결과를 내고, 모두가 표를 낸다. 모든 표가 간 결과 하나가 다음 단계로 간다.

엔진은 `test_flow_merge.Rooms`(참가자의 방에서 부르는 엔진), 배차 바퀴는 `test_flow_serve` 의 가짜 보드로 본다."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from test_flow_merge import FLOW as MERGING
from test_flow_merge import LINE, Rooms, _wakes
from test_flow_serve import RoomBoard, Serve

from agent_board.flow.definition import picture, problem

# design(모델 셋, A·B 는 같은 서버, 투표) → build(모델 하나) → you(사람, design 으로 되돌릴 수 있다)
FLOW = copy.deepcopy(MERGING)
FLOW["steps"][0].update(
    name="design", ends="vote", rounds=2, prompt="Design it.", to=[]
)
for line in FLOW["steps"][0]["models"]:
    line.pop("angle", None)  # 관점은 머지에만 있다
FLOW["steps"][1].update(name="build", prompt="Build it.", to=["design", "you"])
FLOW["steps"][2]["to"] = ["design"]


class Voting(Rooms):
    def round(self, n: int, votes: str = "", texts: str = "ABC") -> None:
        """한 바퀴 — 결과를 낼 참가자 ``texts``, 표는 A·B·C 가 차례로 ``votes`` 의 글자에게."""
        for e in texts:
            self.part(f"design/{e}", n, f"result of {e}")
        for e, to in zip("ABC", votes, strict=False):
            self.vote(e, n, to)

    def vote(self, who: str, n: int, to: str, text: str = "", code: int = 0) -> str:
        file = self.note(self.tmp / "votes" / who, text or f"{who} likes {to}")
        return self.as_(f"design/{who}", n, "vote", to, file, code=code)


@pytest.fixture
def bench(tmp_path: Path) -> Voting:
    return Voting(tmp_path, FLOW)


def flow_with(i: int, **change) -> dict:
    f = copy.deepcopy(FLOW)
    f["steps"][i].update(change)
    return f


# ── 정의 ──


@pytest.mark.parametrize(
    ("flow", "said"),
    [
        (FLOW, None),
        (flow_with(0, rounds=1), None),
        (flow_with(0, rounds=10), None),
        (flow_with(0, rounds=0), "Step 1 (design) needs rounds from 1 to 10."),
        (flow_with(0, rounds=11), "Step 1 (design) needs rounds from 1 to 10."),
        (flow_with(0, rounds="3"), "Step 1 (design) needs rounds from 1 to 10."),
        (flow_with(0, rounds=True), "Step 1 (design) needs rounds from 1 to 10."),
        (
            flow_with(0, ends="merge"),
            "Step 1 (design) does not end by vote, so it has no rounds.",
        ),
        (
            flow_with(1, rounds=2),
            "Step 2 (build) does not end by vote, so it has no rounds.",
        ),
        (
            flow_with(0, models=[LINE, {**LINE, "angle": "What could break"}]),
            "Step 1 (design) ends by vote, so its models take no angle.",
        ),
        (flow_with(0, models=[LINE, {**LINE, "angle": " "}]), None),
        (
            flow_with(0, to=["build", "you"]),
            "Step 1 (design) passes on one result, so it sends to one step.",
        ),
    ],
)
def test_the_definition_of_a_step_that_ends_by_vote(flow, said) -> None:
    assert problem(flow) == said


def test_rounds_are_ten_when_not_written(bench: Voting) -> None:
    flow = copy.deepcopy(FLOW)
    del flow["steps"][0]["rounds"]
    assert problem(flow) is None
    bench.write_flow(flow)
    bench.new()
    assert bench.view()["steps"][0]["cases"][0]["rounds"] == 10
    assert "3 models · vote</text>" in picture(flow["steps"])


# ── 방이 받는 것 ──


def test_the_room_is_told_who_it_is_and_the_two_commands(bench: Voting) -> None:
    b = bench.as_("design/B", 1, "step-text")
    assert (
        "| command | what it is |\n|---|---|\n"
        "| `flow send FILE` | your result for this round |\n"
        "| `flow vote <model> FILE` | your vote for one result, after every model has "
        "sent; when every vote is for the same one, it goes on to build |\n"
    ) in b
    assert "You are model B." in b and "angle" not in b
    assert "The task goes on when" not in b  # 머지의 글이 아니다


# ── 바퀴 ──


def test_every_vote_for_one_result_sends_it_on(bench: Voting) -> None:
    n = bench.new()
    first = "STEP design — case #1 Fix the parser; first time"
    assert bench.as_("design/A", n, "next") == (
        f"{first}. Read it with: flow show. Finish with: flow send FILE\n"
    )
    bench.part("design/A", n, "result of A")
    bench.part("design/B", n, "result of B")
    assert bench.part("design/C", n, "result of C") == (
        "case #1: design part — every model has sent; votes are next. Stop.\n"
    )
    assert bench.as_("design/A", n, "next") == (
        f"{first}; round 1 of 2 — read every result with: flow show, "
        "then vote with: flow vote <model> FILE\n"
    )
    assert bench.vote("A", n, "B", "B is small.") == (
        "case #1: design vote B — waiting for the other models\n"
    )
    assert bench.as_("design/A", n, "next") == (
        "NOTHING — case #1 is design; this room has voted, waiting for the other "
        "models. Stop.\n"
    )
    bench.vote("B", n, "B")  # 자기 결과에 내도 된다
    assert bench.vote("C", n, "B") == "case #1: design send — now build\n"
    assert [
        (e["by"], e["name"], e["from_state"], e["to_state"]) for e in bench.events(n)
    ][2:] == [
        ("design/C", "design part", "design", "design"),
        ("design/A", "design vote B", "design", "design"),
        ("design/B", "design vote B", "design", "design"),
        ("design/C", "design vote B", "design", "design"),
        ("design", "design send", "design", "build"),
    ]
    assert bench.events(n)[-1]["note"] == (
        "Recommended: B — 3 of 3, round 1.\n\nresult of B"
    )
    assert bench.as_("build/A", n, "show").endswith("round 1.\n\nresult of B\n")


def test_split_votes_open_the_next_round(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "AB")
    assert bench.vote("C", n, "B") == (
        "case #1: design vote B — the votes are split. Stop.\n"
    )
    assert bench.state(n) == "design"
    assert bench.as_("design/A", n, "next") == (
        "STEP design — case #1 Fix the parser; first time; round 2 of 2 — read the "
        "votes with: flow show, fix what was pointed out and send again with: "
        "flow send FILE\n"
    )
    for e in "ABC":
        bench.part(f"design/{e}", n, f"better {e}")
    for e in "ABC":
        bench.vote(e, n, "C")
    assert bench.state(n) == "build"
    assert bench.events(n)[-1]["note"] == (
        "Recommended: C — 3 of 3, round 2.\n\nbetter C"
    )


def test_a_command_out_of_turn_is_refused(bench: Voting) -> None:
    n = bench.new()
    bench.part("design/A", n, "result of A")
    assert bench.vote("A", n, "A", code=2) == (
        "flow: voting opens when every model has sent (waiting for B, C)\n"
    )
    assert bench.part("design/A", n, "again", code=2) == (
        "flow: this room has already sent for round 1\n"
    )
    bench.round(n, texts="BC")
    assert bench.part("design/A", n, "again", code=2) == (
        "flow: every model has sent for round 1; vote with: flow vote <model> FILE\n"
    )
    assert bench.vote("A", n, "D", code=2) == "flow: design has A, B, C\n"
    bench.vote("A", n, "A")
    assert bench.vote("A", n, "B", code=2) == (
        "flow: this room has already voted in round 1\n"
    )
    assert "empty" in bench.vote("B", n, "A", text=" \n", code=2)
    assert len(bench.events(n)) == 4


def test_only_a_step_that_ends_by_vote_takes_votes_and_picks(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "AAA")
    file = bench.note(bench.tmp / "x", "A")
    assert bench.as_("build/A", n, "vote", "A", file, code=2) == (
        "flow: build does not end by vote\n"
    )
    assert "the build room's turn" in bench.vote("A", n, "A", code=2)
    assert bench.human(n, "pick", "A", ok=False) == "flow: build does not end by vote\n"


def test_a_merging_step_takes_no_votes(tmp_path: Path) -> None:
    bench = Rooms(tmp_path, MERGING)
    n = bench.new()
    file = bench.note(bench.tmp / "x", "A")
    said = "flow: analyze does not end by vote\n"
    assert bench.as_("analyze/A", n, "vote", "A", file, code=2) == said


def test_results_and_votes_are_hidden_until_all_are_in(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, texts="AB")
    assert "result of A" not in bench.as_("design/B", n, "show")
    assert "result of B" in bench.as_("design/B", n, "show")
    bench.part("design/C", n, "result of C")
    assert "result of A" in bench.as_("design/B", n, "show")
    bench.vote("A", n, "B")
    for who in ("design/B", "build/A"):
        seen = bench.as_(who, n, "show")
        assert "A likes B" not in seen and "design vote" not in seen
        assert "result of A" in seen
    assert "A likes B" in bench.as_("design/A", n, "show")
    assert "A likes B" in bench.ok("show", step="human", case=n)
    bench.vote("B", n, "B")
    bench.vote("C", n, "C")
    bench.part("design/A", n, "better A")
    seen = bench.as_("design/B", n, "show")
    assert "A likes B" in seen and "C likes C" in seen  # 지난 바퀴의 표
    assert "better A" not in seen  # 이번 바퀴의 결과


def test_two_last_votes_at_once_move_the_task_once(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "C")
    files = {e: bench.note(bench.tmp / "votes" / e, f"from {e}") for e in "BC"}
    procs = [bench.start("design", e, n, "vote", "C", f) for e, f in files.items()]
    outs = [p.communicate() for p in procs]
    assert [p.returncode for p in procs] == [0, 0], outs
    names = [e["name"] for e in bench.events(n)]
    assert names == ["design part"] * 3 + ["design vote C"] * 3 + ["design send"]
    assert bench.state(n) == "build"


def test_a_task_that_comes_back_starts_over(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "ABC")
    bench.round(n, "AAA")
    bench.as_("build/A", n, "send", "design", bench.note(bench.tmp / "f", "no"))
    (case,) = bench.view()["steps"][0]["cases"]
    assert (case["round"], case["voting"], case["sent"]) == (1, False, [])
    said = bench.as_("design/A", n, "next")
    assert "back here after 1 earlier time(s). Read it with" in said
    assert bench.human(n, "pick", "A", ok=False) == (
        "flow: A has not sent a result yet\n"  # 지난 방문의 결과는 고르지 않는다
    )
    bench.round(n, "BBB")
    assert bench.events(n)[-1]["note"].startswith("Recommended: B — 3 of 3, round 1.")


# ── 상한과 사람의 pick ──


def test_the_last_round_without_agreement_waits_for_the_person(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "ABC")
    before = len(bench.events(n))
    bench.round(n, "ABB")
    assert len(bench.events(n)) == before + 6  # 엔진은 아무것도 적지 않는다
    assert (bench.state(n), bench.ok("todo")) == ("design", "")
    view = bench.view()
    (case,) = view["steps"][0]["cases"]
    assert (case["pick"], case["round"], case["rounds"]) == (True, 2, 2)
    assert view["need_you"] == 1
    assert bench.as_("design/A", n, "next") == (
        "NOTHING — case #1 is design; waiting for a person to pick the result. Stop.\n"
    )
    said = (
        "flow: design had 2 rounds without a unanimous vote; "
        "a person picks the result\n"
    )
    assert bench.part("design/A", n, "more", code=2) == said
    assert bench.vote("A", n, "A", code=2) == said
    seen = bench.view_case(n)
    assert seen["votes"] == [
        {
            "step": "design",
            "results": ["A", "B", "C"],
            "rounds": [
                {"A": "A", "B": "B", "C": "C"},
                {"A": "A", "B": "B", "C": "B"},
            ],
            "tally": {"A": 1, "B": 2, "C": 0},
            "said": {"A": "A likes A", "B": "B likes B", "C": "C likes B"},
            "recommended": None,
            "picked": None,
            "now": {"round": 2, "rounds": 2, "voting": False, "stuck": True},
        }
    ]
    assert bench.human(n, "pick", "C") == "case #1: design send — now build\n"
    last = bench.events(n)[-1]
    assert (last["by"], last["name"], last["to_state"], last["note"]) == (
        "human",
        "design send",
        "build",
        "Picked: C.\n\nresult of C",
    )
    (votes,) = bench.view_case(n)["votes"]
    assert (votes["now"], votes["picked"], votes["recommended"]) == (None, "C", None)


def test_the_person_may_pick_before_the_rounds_end(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "ABC")
    bench.part("design/B", n, "better B")
    assert bench.human(n, "pick", "D", ok=False) == "flow: design has A, B, C\n"
    file = bench.as_("design/A", n, "pick", "B", code=2)
    assert file == "flow: only a person picks a result (FLOW_STEP=human)\n"
    bench.human(n, "pick", "B")  # 가장 최근의 결과
    assert bench.events(n)[-1]["note"] == "Picked: B.\n\nbetter B"
    assert "the build room's turn" in bench.part("design/A", n, "late", code=2)


def test_the_votes_stay_on_the_case_after_it_has_gone_on(bench: Voting) -> None:
    n = bench.new()
    (votes,) = bench.view_case(n)["votes"]
    assert (votes["results"], votes["now"]["round"]) == ([], 1)
    bench.round(n, "CCC")
    bench.as_("build/A", n, "send", "you", bench.note(bench.tmp / "f", "ok"))
    (votes,) = bench.view_case(n)["votes"]
    assert (votes["recommended"], votes["tally"]) == ("C", {"A": 0, "B": 0, "C": 3})
    bench.human(n, "accept")
    assert bench.view_case(n)["votes"] == [votes]


# ── 배차 바퀴 ──


@pytest.fixture
def board(bench: Voting):
    rb = RoomBoard(bench.tmp / "ws")
    bench.board_url = rb.url
    (bench.dir / "state").mkdir()
    (bench.dir / "state" / "started").touch()
    yield rb
    rb.close()


def _busy(rb: RoomBoard, *working: str) -> None:
    """방들의 status — ``working`` 의 참가자만 일하는 중."""
    for post in rb.created:
        on = post["flow"]["entrant"] in working and post["flow"]["step"] == "design"
        post["status"] = "working" if on else "running"


def test_the_same_rooms_are_woken_for_results_votes_and_rounds(
    bench: Voting, board: RoomBoard
) -> None:
    """결과의 때와 표의 때, 다음 바퀴에 같은 방을 다시 깨운다 — 같은 서버(A·B)는 차례로. 시작한 건은 바퀴 사이에도 놓지
    않는다."""
    n, second = bench.new(), bench.new("# Second")
    serve = Serve(bench)

    def woken(count: int) -> list[str]:
        serve.wait_until(lambda: len(_wakes(board)) >= count, f"{count} wakes", 25)
        return [w.removeprefix("#1 design ") for w in _wakes(board)]

    def said() -> str:
        return serve.state()["entrants"]["1"]

    try:
        assert woken(2) == ["A", "C"]
        _busy(board, "A", "C")
        assert said() == ("round 1 of 2 · A working · B waiting for omlx · C working")
        bench.part("design/A", n, "result of A")
        _busy(board, "C")
        assert woken(3)[2:] == ["B"]
        _busy(board, "B", "C")
        bench.part("design/C", n, "result of C")
        _busy(board, "B")
        assert said() == "round 1 of 2 · A sent · B working · C sent"
        # 마지막 결과를 낸 B 에게 곧바로 다음 일이 생긴다 — 방이 아직 일하는 동안은 깨우지 않는다
        bench.part("design/B", n, "result of B")
        assert said() == (
            "round 1 of 2 · voting · A waiting for omlx · B working · C waiting"
        )
        assert woken(4)[3:] == ["C"]
        _busy(board)
        assert woken(5)[4:] == ["A"]
        bench.vote("A", n, "A")
        bench.vote("C", n, "C")
        assert said().startswith("round 1 of 2 · voting · A voted · B ")
        assert woken(6)[5:] == ["B"]
        assert serve.state()["ended"] == {}
        bench.vote("B", n, "B")
        # 표가 갈렸다 — 둘째 바퀴. 건 2 는 아직 시작하지 않는다
        assert sorted(woken(8)[6:]) == ["A", "C"]
        assert said().startswith("round 2 of 2 · A working · B ")
        assert len(board.created) == 3  # 방은 참가자마다 하나다
        for e in "ABC":
            bench.part(f"design/{e}", n, f"better {e}")
        for e in "ABC":
            bench.vote(e, n, e)
        chip = "Fix the parser</a> <span class='chip you'>waiting for your pick</span>"
        serve.wait_until(lambda: chip in serve.get("/"), "the stop")
        assert "1" not in serve.state()["entrants"]
        # 멈춘 건은 다른 건을 막지 않는다
        serve.wait_until(lambda: f"#{second} design A" in _wakes(board), "task 2", 25)
        s = serve.state()
        assert (s["need_you"], s["ended"], s["waiting"]) == (1, {}, {})
        # 도는 것과 사람을 기다리는 것을 함께 말한다
        serve.wait_for(
            f"A room is working: #{second} design A · Waiting for your pick: #1 design"
        )
    finally:
        serve.close()


def test_a_task_between_rounds_goes_before_an_older_one(
    bench: Voting, board: RoomBoard
) -> None:
    """건 2 가 결과를 모두 내 표의 때다(남은 할 일은 셋 다) — 아직 시작하지 않은 건 1 보다 먼저 이어 간다."""
    old, new = bench.new(), bench.new("# Second")
    bench.round(new)
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 2, "two wakes", 25)
        assert _wakes(board) == [f"#{new} design A", f"#{new} design C"]
        assert bench.state(old) == "design"
    finally:
        serve.close()


def test_a_room_that_ends_without_voting_is_not_woken_again(
    bench: Voting, board: RoomBoard
) -> None:
    n = bench.new()
    bench.round(n, "A")
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 2, "two wakes", 25)
        serve.wait_for("Ended without sending: #1 design B", 30)
        assert sorted(_wakes(board)) == ["#1 design B"] * 2 + ["#1 design C"] * 2
        assert serve.state()["need_you"] == 1
    finally:
        serve.close()


def test_the_person_picks_on_the_task_screen(bench: Voting, board: RoomBoard) -> None:
    n = bench.new()
    bench.round(n, "ABC")
    bench.round(n, "ABB")
    serve = Serve(bench)
    try:
        serve.wait_for("Waiting for your pick: #1 design")
        assert "1 open · 1 need you" in serve.get("/")
        page = serve.get(f"/case/{n}")
        assert (
            "No unanimous vote after 2 rounds — pick the result that goes on." in page
        )
        for who in "ABC":
            pick = f"formaction='/f/t/case/1/pick' name='to' value='{who}'>Pick {who}<"
            assert pick in page
        assert "Recommended" not in page
        assert "B</b> 2 of 3" in page and "A</b> 1 of 3" in page
        code, said = serve.call("POST", f"/case/{n}/pick", {"to": "D"})
        assert code == 409 and "design has A, B, C" in said
        assert serve.call("POST", f"/case/{n}/pick", {"to": "B"})[0] == 303
        assert bench.state(n) == "build"
        assert "Pick B" not in serve.get(f"/case/{n}")
    finally:
        serve.close()


def test_picking_stops_the_rooms_that_were_working(
    bench: Voting, board: RoomBoard
) -> None:
    n = bench.new()
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 2, "two wakes", 25)
        _busy(board, "C")
        bench.part("design/A", n, "result of A")
        assert serve.call("POST", f"/case/{n}/pick", {"to": "A"})[0] == 303
        assert "POST p2:/api/stop" in board.requests
        assert "POST p1:/api/stop" not in board.requests
    finally:
        serve.close()


def test_picking_leaves_the_next_steps_room_alone(
    bench: Voting, board: RoomBoard
) -> None:
    """건이 간 곳의 방은 멈추지 않는다 — 고르자마자 바퀴가 그 방을 깨웠을 수 있다."""
    n = bench.new()
    bench.part("design/A", n, "result of A")
    for post_id, step, entrant in (("p8", "design", "B"), ("p9", "build", "A")):
        flow = {"name": "t", "step": step, "entrant": entrant, "case": n}
        post = {"post_id": post_id, "topic": f"t #1 {step}", "flow": flow}
        board.created.append(board.live(post, "working"))
    serve = Serve(bench)
    try:
        assert serve.call("POST", f"/case/{n}/pick", {"to": "A"})[0] == 303
        assert "POST p8:/api/stop" in board.requests
        assert "POST p9:/api/stop" not in board.requests
    finally:
        serve.close()


def test_the_task_screen_shows_the_votes_and_the_recommendation(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "ABC")
    bench.round(n)
    for e in "ABC":
        bench.vote(e, n, "C", f"{e}: C is <small>.")
    bench.as_("build/A", n, "send", "you", bench.note(bench.tmp / "f", "built"))
    serve = Serve(bench)
    try:
        page = serve.get(f"/case/{n}")
        votes = page[page.index("<h2>Votes at design</h2>") :]
        votes = votes[: votes.index("</section>")]
        assert "C</b> 3 of 3 <span class='chip run'>Recommended</span>" in votes
        assert votes.count("Recommended") == 1 and "A</b> 0 of 3" in votes
        assert "<th>Round 1</th><th>Round 2</th>" in votes
        assert "<tr><th>B</th><td>B</td><td>C</td></tr>" in votes
        assert "A said:</b>" in votes and "A: C is &lt;small&gt;." in votes
        assert (
            "A likes A" not in votes
        )  # 근거는 마지막 바퀴의 표 — 앞의 것은 아래에 있다
        assert "A likes A" in page
        assert "<b>design/A</b> <span class='mute'>votes for C</span>" in page
        assert bench.view_case(n) == serve_case(serve, n)
    finally:
        serve.close()


def serve_case(serve: Serve, n: int) -> dict:
    return json.loads(serve.get(f"/api/case/{n}"))


# ── 화면의 문장 ──


def _outcome(serve: Serve, n: int) -> str:
    """건 화면 맨 위의 한 줄 — 일(Task)보다 앞에 있다."""
    page = serve.get(f"/case/{n}")
    top = page[: page.index("<h2>Task</h2>")]
    start = "<p class='sentence'>"
    return top[top.index(start) + len(start) : top.index("</p>")]


def test_the_task_screen_begins_with_how_the_vote_went(bench: Voting) -> None:
    n = bench.new()
    serve = Serve(bench)
    try:
        assert _outcome(serve, n) == "Round 1 of 2 — working."
        assert "Votes at" not in serve.get(f"/case/{n}")  # 아직 표로 그릴 것이 없다
        bench.round(n, "A")
        assert _outcome(serve, n) == "Round 1 of 2 — voting."
        bench.vote("B", n, "B")
        bench.vote("C", n, "A")
        assert _outcome(serve, n) == "Round 2 of 2 — revising."
        page = serve.get(f"/case/{n}")
        assert ">Round 1: split 2–1 → round 2</div>" in page
        bench.round(n, "ABC")
        assert (
            _outcome(serve, n) == "No agreement after 2 rounds — waiting for your pick."
        )
        page = serve.get(f"/case/{n}")
        assert ">Round 1: split 2–1 → round 2</div>" in page
        assert ">Round 2: split 1–1–1 → your pick</div>" in page
        bench.human(n, "pick", "B")
        said = "Vote ended without agreement after round 2 — you picked B."
        assert _outcome(serve, n) == said
        assert ">Round 2: split 1–1–1 → your pick</div>" in serve.get(f"/case/{n}")
        bench.as_("build/A", n, "send", "you", bench.note(bench.tmp / "f", "ok"))
        assert _outcome(serve, n) == f"{said} Waiting for you at you."
        # 되돌리면 새 방문이다
        bench.human(n, "send", "design", note="again")
        assert _outcome(serve, n) == "Round 1 of 2 — working."
        bench.part("design/A", n, "third")
        bench.human(n, "pick", "A")
        assert _outcome(serve, n) == "Vote was ended in round 1 — you picked A."
    finally:
        serve.close()


def test_a_unanimous_vote_is_said_at_the_top_and_under_the_table(bench: Voting) -> None:
    n = bench.new()
    bench.round(n, "ABA")
    bench.round(n, "AAA")
    dropped = bench.new("# Second")
    bench.round(dropped, "A")
    bench.human(dropped, "drop", note="no")
    serve = Serve(bench)
    try:
        said = "Vote finished in round 2 — Recommended: A (3 of 3)."
        assert _outcome(serve, n) == said
        assert ">Round 2: 3 of 3 for A</div>" in serve.get(f"/case/{n}")
        assert "class='sentence'" not in serve.get(f"/case/{dropped}")
    finally:
        serve.close()


def test_the_flow_says_what_waits_for_the_person_while_a_room_works(
    bench: Voting, board: RoomBoard
) -> None:
    done, _busy_one = bench.new(), bench.new("# Second")
    bench.round(done, "AAA")
    bench.as_("build/A", done, "send", "you", bench.note(bench.tmp / "f", "ok"))
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 2, "two wakes", 25)
        _busy(board, "A", "C")
        serve.wait_for(
            "A room is working: #2 design A · Waiting for you: 1 task(s)", 25
        )
        page = serve.get("/")
        assert (
            "Fix the parser</a> <span class='chip you'>waiting for you</span>" in page
        )
        assert page.count(">waiting for you</span>") == 1
    finally:
        serve.close()


def test_a_room_that_ended_is_said_while_another_works(
    bench: Voting, board: RoomBoard
) -> None:
    """A·C 가 내지 않고 끝나 B 가 깨어난 동안의 문장 — 끝난 방이 여럿이면 일하는 방처럼 첫 하나를 말한다."""
    done = bench.new()
    bench.round(done, "AAA")
    bench.as_("build/A", done, "send", "you", bench.note(bench.tmp / "f", "ok"))
    bench.new("# Second")
    serve = Serve(bench)
    try:
        serve.wait_until(lambda: len(_wakes(board)) == 5, "five wakes", 40)
        serve.wait_for(
            "A room is working: #2 design B · Ended without sending: #2 design A · "
            "Waiting for you: 1 task(s)",
            8,
        )
    finally:
        serve.close()
