"""흐름의 wiki (v1.77.0) — 닫힌 건의 메모를 사람의 결정과 함께 넘기고(`bundle`), 그 wiki 를 정리한다(`tidy`).

바퀴는 `test_flow_audit.Audited` 처럼 이 프로세스에서 한 번씩 돌린다. `agent-cli` 는 그 가짜에 `wiki tidy` 를 더한 것이다: `gate` 가
열릴 때까지 돌다가 `said` 의 글을 마지막 줄로 적는다."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from test_flow_audit import Audited
from test_flow_audit import _flow as with_auditor
from test_flow_engine import FLOW
from test_flow_modify import ORIGIN, bench, board  # noqa: F401
from test_flow_serve import Serve

from agent_board import instances
from agent_board.flow import bundle, serve
from agent_board.instances import pid_alive

pytestmark = pytest.mark.usefixtures("side_spec")

WITH = {"endpoint": "local", "model": "m", "thinking": "off"}
IDLE = "Nothing to do — add a task"
TIDY = """if sys.argv[1:2] == ["wiki"]:
    print("Tidying shop.", flush=True)
    said = here / "said"
    print(said.read_text() if said.exists() else "Tidied shop.")
    sys.exit(0)
answer = here / "answer"
"""


def _wiki(flow: dict, **more) -> dict:
    return {**copy.deepcopy(flow), "wiki": "shop", **more}


def _note(folder: Path, name: str) -> Path:
    """그 묶음에 메모 하나."""
    place = folder / "inbox" / name
    place.mkdir(parents=True, exist_ok=True)
    (place / "2026-12-27-a.md").write_text("The parser drops the last line.")
    return place


class Tidied(Audited):
    def __init__(self, tmp: Path, monkeypatch, flow: dict, folder: Path) -> None:
        super().__init__(tmp, monkeypatch, flow)
        exe = self.here / "agent-cli"
        text = exe.read_text()
        assert text.count('answer = here / "answer"\n') == 1
        exe.write_text(text.replace('answer = here / "answer"\n', TIDY))
        self.wiki = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.choose()

    def choose(self) -> None:
        (self.wiki / "wiki.json").write_text(json.dumps(WITH))

    def calls(self) -> list[str]:
        """돈 순서 — 정리인가 감사인가."""
        return ["tidy" if r["args"][0] == "wiki" else "audit" for r in self.runs()]

    def tidied(self) -> None:
        """도는 정리가 끝난다."""
        (self.here / "gate").touch()
        self.inst.tidy.thread.join(timeout=10)
        assert self.inst.tidy.server == ""
        (self.here / "gate").unlink()

    def record(self) -> dict | None:
        file = self.bench.dir / "state" / "tidy.json"
        return json.loads(file.read_text()) if file.exists() else None

    def dropped(self) -> int:
        n = self.bench.new()
        self.bench.human(n, "drop", note="Not needed.")
        return n


@pytest.fixture
def lab(tmp_path: Path, monkeypatch, wiki_root) -> Iterator[Callable[..., Tidied]]:
    made = []

    def start(flow: dict) -> Tidied:
        made.append(Tidied(tmp_path, monkeypatch, flow, wiki_root / "shop"))
        return made[-1]

    yield start
    for one in made:
        (one.here / "gate").touch()
        one.inst.end_jobs()
        one.board.close()


# ── 언제 정리하는가 ──


def test_only_a_closed_task_starts_a_tidy(lab) -> None:
    lab = lab(_wiki(FLOW))
    n = lab.decided()  # 되돌리기
    lab.bench.human(n, "note", note="Shorter.")
    lab.lap()
    assert lab.runs() == [] and "tidy" not in lab.inst.state()
    lab.bench.human(n, "drop", note="Not needed.")
    assert lab.lap() == "Tidying the wiki…"
    assert lab.inst.state()["tidy"] == "Tidying the wiki…"
    assert lab.started(1)["args"] == ["wiki", "tidy", "shop"]
    lab.tidied()
    assert re.fullmatch(
        r"\d\d-\d\d \d\d:\d\d · Tidied shop\.", lab.inst.state()["tidy"]
    )
    lab.lap()
    assert len(lab.runs()) == 1  # 같은 닫힘으로 다시 하지 않는다


def test_a_task_closed_during_a_tidy_starts_one_more(lab) -> None:
    lab = lab(_wiki(FLOW))
    lab.dropped()
    lab.lap()
    lab.started(1)
    lab.dropped()
    lab.dropped()
    lab.lap()
    assert len(lab.runs()) == 1
    lab.tidied()
    lab.lap()
    lab.started(2)
    lab.tidied()
    lab.lap()
    assert len(lab.runs()) == 2


def test_a_tidy_that_failed_is_said_and_not_repeated(lab) -> None:
    lab = lab(_wiki(FLOW))
    (lab.here / "said").write_text("Could not tidy shop: the server is down.")
    lab.dropped()
    lab.lap()
    lab.started(1)
    lab.tidied()
    said = lab.inst.state()["tidy"]
    assert said.endswith(" · Could not tidy shop: the server is down.")
    lab.lap()
    assert len(lab.runs()) == 1


def test_no_model_to_tidy_with_until_a_person_chooses(lab) -> None:
    lab = lab(_wiki(FLOW))
    (lab.wiki / "wiki.json").unlink()
    lab.dropped()
    assert lab.lap() == IDLE
    assert lab.inst.state()["tidy"] == (
        "Wiki shop has no model to tidy with. Choose one on the Wiki page."
    )
    lab.choose()
    assert lab.lap() == "Tidying the wiki…"  # 밀린 것은 고른 뒤에 한다
    lab.started(1)


@pytest.mark.parametrize("flow", [FLOW, _wiki(FLOW, tidy=False), _wiki(FLOW, wiki="new")])  # fmt: skip
def test_a_flow_that_does_not_tidy(lab, flow) -> None:
    """wiki 가 없거나, 껐거나, 아직 메모가 하나도 없어 폴더가 없다."""
    lab = lab(flow)
    lab.dropped()
    assert lab.lap() == IDLE
    assert "tidy" not in lab.inst.state() and lab.record() is None


# ── 차례 ──


def test_the_tidy_goes_before_the_audit_and_the_rooms(lab) -> None:
    lab = lab(_wiki({**with_auditor(endpoint="local")}))
    lab.dropped()
    n = lab.bench.new()
    assert lab.lap() == "Tidying the wiki…"
    lab.started(1)
    lab.tidied()
    assert lab.lap() == "Auditing…"
    lab.started(2)
    lab.end()
    assert lab.lap() == f"Woke #{n} write"
    assert lab.calls() == ["tidy", "audit"]


def test_the_tidy_takes_a_place_on_its_server(lab) -> None:
    flow = _wiki(FLOW)
    step = flow["steps"][0]
    step.update(models=step["models"] * 2, ends="merge", to=[])
    lab = lab(flow)
    lab.dropped()
    n = lab.bench.new()
    lab.lap()
    lab.started(1)
    said = lab.inst.state()["entrants"][str(n)]
    assert said == "A waiting for local · B waiting for local"


def test_two_places_hold_the_tidy_and_the_audit(lab) -> None:
    lab = lab(_wiki(with_auditor(endpoint="local"), at_once={"local": 2}))
    lab.dropped()
    lab.bench.new()
    assert lab.lap() == "Tidying the wiki… · Auditing…"
    lab.started(2)
    assert lab.board.created == []


# ── 멈춤 ──


@pytest.mark.parametrize("places,together", [(1, False), (2, True)])
def test_a_tidy_beside_a_running_audit(lab, places, together) -> None:
    """감사가 도는 중에 건이 닫혔다 — 같은 서버다."""
    lab = lab(_wiki(with_auditor(endpoint="local"), at_once={"local": places}))
    n = lab.decided()
    assert "Auditing…" in lab.lap()
    lab.started(1)
    lab.bench.human(n, "drop", note="Not needed.")
    lab.lap()
    assert lab.inst.audit.server == "local"
    assert bool(lab.inst.tidy.server) == together


def test_stop_ends_the_tidy_and_start_does_it_again(lab) -> None:
    lab = lab(_wiki(FLOW))
    lab.dropped()
    lab.lap()
    pid = lab.started(1)["pid"]
    lab.inst.switch(False)
    lab.lap()
    assert not pid_alive(pid) and lab.record() is None
    assert list(lab.temp.iterdir()) == []
    lab.inst.switch(True)
    assert lab.lap() == "Tidying the wiki…"
    lab.started(2)


def test_an_instance_that_ends_takes_the_tidy_along(tmp_path, monkeypatch) -> None:
    """프로세스로 뜬 인스턴스 — wiki 는 그 프로세스의 HOME 에서 읽는다."""
    folder = tmp_path / "home" / ".agent-cli" / "wikis" / "shop"
    made = Tidied(tmp_path, monkeypatch, _wiki(FLOW), folder)
    made.bench.env["HOME"] = made.bench.env["USERPROFILE"] = str(tmp_path / "home")
    made.bench.board_url = made.board.url
    made.dropped()
    s = Serve(made.bench)
    try:
        pid = made.started(1)["pid"]
    finally:
        s.close()
        made.board.close()
    assert not pid_alive(pid) and list(made.temp.iterdir()) == []


# ── 사람의 결정을 넘긴다 ──


def _decisions(place: Path) -> str:
    text = (place / "decisions.md").read_text(encoding="utf-8")
    return re.sub(r"## \d{4}-\d\d-\d\d \d\d:\d\d — ", "## AT — ", text)


def test_a_closed_task_hands_over_every_decision(lab) -> None:
    lab = lab(_wiki(FLOW, tidy=False))  # 자동 정리를 꺼도 넘긴다
    n = lab.decided()
    place = _note(lab.wiki, bundle.of_case(lab.bench.dir, n))
    lab.bench.human(n, "note", note="Keep the name.")
    lab.bench.send("write", n)
    lab.bench.send("review", n, "check")
    lab.lap()
    assert not (place / "decisions.md").exists()  # 아직 열려 있다
    lab.bench.human(n, "send", "you", note="Good now.")
    lab.bench.human(n, "accept")
    lab.lap()
    assert _decisions(place) == (
        "Fix the parser\n"
        "\n## AT — sent back from check to write\n\nToo long.\n"
        "\n## AT — added a note at write\n\nKeep the name.\n"
        "\n## AT — sent on from check to you\n\nGood now.\n"
        "\n## AT — accepted\n"
    )
    assert sorted(p.name for p in place.iterdir()) == [
        "2026-12-27-a.md",
        "decisions.md",
    ]


def test_a_dropped_task_says_why(lab) -> None:
    lab = lab(_wiki(FLOW))
    n = lab.dropped()
    place = _note(lab.wiki, bundle.of_case(lab.bench.dir, n))
    lab.lap()
    want = "Fix the parser\n\n## AT — dropped at write\n\nNot needed.\n"
    assert _decisions(place) == want


def test_a_pick_says_whose() -> None:
    steps = [{"name": "write", "by": "model"}, {"name": "you", "by": "human"}]
    event = {
        "by": "human",
        "at": "2026-12-27T10:00:00+09:00",
        "name": "write send",
        "from_state": "write",
        "to_state": "you",
        "note": "Picked: B.\n\nThe result of B.",
    }
    said = bundle.decisions("T", [event], steps)
    assert said == "T\n\n## 2026-12-27 10:00 — picked B at write\n"


def test_a_room_that_may_still_write_keeps_its_bundle_open(lab, monkeypatch) -> None:
    """바퀴가 상황을 읽은 뒤에 닫힌 건 — 방은 다음 바퀴에 지워지므로 그때 넘기고, 정리도 그때 시작한다."""
    lab = lab(_wiki(FLOW))
    n = lab.bench.new()
    lab.lap()  # 방이 생긴다
    place = _note(lab.wiki, bundle.of_case(lab.bench.dir, n))
    engine = lab.inst.engine

    def closed_just_after(*args, **kw):
        got = engine(*args, **kw)
        monkeypatch.setattr(lab.inst, "engine", engine)
        lab.bench.human(n, "drop", note="Not needed.")
        return got

    monkeypatch.setattr(lab.inst, "engine", closed_just_after)
    assert "Tidying" not in lab.lap()
    assert not (place / "decisions.md").exists()
    assert lab.lap() == "Tidying the wiki…"
    assert (place / "decisions.md").exists() and lab.board.created == []
    lab.started(1)


def test_the_decisions_come_after_the_rooms_are_gone(lab, monkeypatch) -> None:
    lab = lab(_wiki(FLOW))
    n = lab.bench.new()
    lab.lap()
    _note(lab.wiki, bundle.of_case(lab.bench.dir, n))
    lab.bench.human(n, "drop", note="Not needed.")
    seen, close = [], bundle.close

    def watched(folder, rooms_of):
        seen.append(len(lab.board.created))
        close(folder, rooms_of)

    monkeypatch.setattr(serve.bundle, "close", watched)
    lab.lap()
    assert seen == [0]


def test_a_flow_that_changed_its_wiki_closes_the_old_notes_too(lab) -> None:
    lab = lab(_wiki(FLOW, wiki="other"))
    n = lab.dropped()
    place = _note(lab.wiki, bundle.of_case(lab.bench.dir, n))
    others = _note(lab.wiki, "else-1-20261227-090000")
    lab.lap()
    assert (place / "decisions.md").exists()
    assert not (others / "decisions.md").exists()  # 다른 흐름의 것


def test_decisions_that_cannot_be_written_do_not_stop_the_flow(
    lab, monkeypatch
) -> None:
    lab = lab(_wiki(FLOW, tidy=False))
    place = _note(lab.wiki, bundle.of_case(lab.bench.dir, lab.dropped()))
    n = lab.bench.new()
    (place / "decisions.part").mkdir()
    said = lab.lap()
    assert said.startswith(
        f"Woke #{n} write · Could not write a closed task's decisions"
    )
    (place / "decisions.part").rmdir()
    lab.lap()
    assert (place / "decisions.md").exists()


# ── 방 ──


def test_a_room_of_the_flow_gets_the_wiki(lab) -> None:
    lab = lab(_wiki(FLOW))
    lab.bench.new()
    lab.lap()
    assert lab.board.created[0]["knobs"]["wiki"] == "shop"


def test_only_a_flow_room_with_a_wiki_gets_the_bundle(board, bench, monkeypatch) -> None:  # noqa: F811  # fmt: skip
    cfg, store, _c = board
    n = bench.new()
    seen = []

    class Popen:
        pid = 4321

        def __init__(self, cmd, **kw) -> None:
            seen.append((kw.get("env") or {}).get("AGENT_CLI_WIKI_BUNDLE"))

    monkeypatch.setattr(instances.subprocess, "Popen", Popen)
    monkeypatch.setattr(instances, "build_spawn_cmd", lambda *a, **k: ["agent-cli"])
    room = {"name": "t", "step": "write", "entrant": "A", "case": n}
    for flow, wiki in ((room, "shop"), (room, ""), (None, "shop")):
        post = store.create_post(
            topic="T", knobs={"model": "m", "wiki": wiki}, flow=flow
        )
        instances.spawn(cfg, post, port=50001, token="x")
    assert re.fullmatch(rf"t-{n}-\d{{8}}-\d{{6}}", seen[0]) and seen[1:] == [None, None]


# ── 흐름 지우기 ──


def test_deleting_a_flow_hands_over_closed_tasks_and_drops_open_ones(board, bench, wiki_root) -> None:  # noqa: F811  # fmt: skip
    _cfg, _store, c = board
    folder = wiki_root / "shop"
    closed, opened = bench.new(), bench.new()
    bench.human(closed, "drop", note="Not needed.")
    done = _note(folder, bundle.of_case(bench.dir, closed))
    left = _note(folder, bundle.of_case(bench.dir, opened))
    others = _note(folder, "else-1-20261227-090000")
    r = c.post(
        "/f/t/delete", data={"name": "t"}, headers=ORIGIN, follow_redirects=False
    )
    assert r.headers["location"] == "/" and not bench.dir.exists()
    assert (done / "decisions.md").exists()
    assert not left.exists() and others.exists()
