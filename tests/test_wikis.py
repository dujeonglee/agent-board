"""Wiki 화면의 API 와 Tidy now (v1.77.0) — agent-cli 가 쌓는 폴더를 읽고, 정리는 그 명령을 돌린다. `agent-cli` 는 가짜다."""

from __future__ import annotations

import dataclasses
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_app import FakeKeepalive, FakeOrch
from test_flow_modify import ORIGIN, bench, board  # noqa: F401
from test_side_run import SLEEP, Bench
from test_side_run import bench as side  # noqa: F401

from agent_board import side_run, wikis
from agent_board.app import create_app
from agent_board.instances import pid_alive

INDEX = """# Index
- `ports.md` — read before you start a board by hand.
- `gone.md` — a page that is not there.
"""
WITH = {"endpoint": "local", "model": "m", "thinking": "on"}


def _put(folder: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    return folder


@pytest.fixture
def shop(wiki_root) -> Path:
    return _put(
        wiki_root / "shop",
        {
            "index.md": INDEX,
            "ports.md": "# Ports\n포트.\n",
            "testing.md": "# Testing\n",
            ".half.md": "x",
            "log.md": "".join(f"## 2026-12-27 10:{n:02} · m\nn{n}\n" for n in range(3)),
            "inbox/2026-12-27-a.md": "one",
            "inbox/.part.md": "x",
            "inbox/t-1-20261227-090000/2026-12-27-b.md": "two",
            "inbox/t-1-20261227-090000/decisions.md": "T",
            "inbox/t-2-20261227-090000/2026-12-27-c.md": "three",
        },
    )


# ── 읽기 ──


def test_what_a_wiki_holds(board, bench, shop) -> None:  # noqa: F811
    _cfg, store, c = board
    bench.write_flow({**json.loads((bench.dir / "flow.json").read_text()), "wiki": "shop"})  # fmt: skip
    mine = store.create_post(topic="Mine", knobs={"model": "m", "wiki": "shop"})
    store.create_post(topic="Other", knobs={"model": "m", "wiki": "else"})
    room = {"name": "t", "step": "write", "entrant": "A", "case": 1}
    store.create_post(topic="Room", knobs={"model": "m", "wiki": "shop"}, flow=room)
    (shop.parent / "Not a wiki").mkdir()
    assert c.get("/api/wikis").json() == [
        {"name": "shop", "notes": 2, "tidying": False}
    ]
    assert c.get("/api/wikis/shop").json() == {
        "name": "shop",
        "folder": str(shop),
        "pages": [
            {"file": "ports.md", "line": "read before you start a board by hand."},
            {"file": "testing.md", "line": ""},  # 목차에서 빠진 문서도 보인다
        ],
        "notes": 2,
        "held": 1,
        "flows": ["t"],
        "posts": [{"post_id": mine.post_id, "topic": "Mine"}],
        "tidy_with": None,
        "check": {"problems": [], "notes": []},
        "log": [f"## 2026-12-27 10:0{n} · m\nn{n}" for n in (2, 1, 0)],
        "older": False,
        "tidying": False,
        "said": None,
    }


def test_a_page_is_read_as_it_is(board, shop) -> None:  # noqa: F811
    _cfg, _store, c = board
    assert c.get("/api/wikis/shop/pages/ports.md").json() == {
        "text": "# Ports\n포트.\n"
    }
    (shop / "ports.md").write_bytes(b"\xff ok")
    assert c.get("/api/wikis/shop/pages/ports.md").json() == {"text": "\ufffd ok"}


@pytest.mark.parametrize(
    "url",
    [
        "nope",
        "%2e%2e",
        "shop/pages/index.md",
        "shop/pages/wiki.json",
        "shop/pages/..%2fports.md",
        "shop/pages/.half.md",
    ],
)
def test_only_what_is_listed_can_be_asked_for(board, shop, url) -> None:  # noqa: F811
    _cfg, _store, c = board
    (shop / "wiki.json").write_text(json.dumps(WITH))
    assert c.get(f"/api/wikis/{url}").status_code == 404


def test_the_newest_entries_of_the_log(shop) -> None:
    _put(shop, {"log.md": "".join(f"## {n}\nsaid\n\n" for n in range(25))})
    entries, older = wikis.log(shop)
    assert (len(entries), entries[0], entries[-1], older) == (
        20,
        "## 24\nsaid",
        "## 5\nsaid",
        True,
    )


# ── 정리에 쓸 모델 ──


def test_the_model_to_tidy_with_is_written_for_agent_cli(board, shop) -> None:  # noqa: F811
    _cfg, _store, c = board
    url = "/api/wikis/shop/tidy-with"
    assert c.put(url, json=WITH).status_code == 403  # 사람만
    assert not (shop / "wiki.json").exists()
    assert c.put(url, json=WITH, headers=ORIGIN).status_code == 200
    assert json.loads((shop / "wiki.json").read_text()) == WITH
    assert c.get("/api/wikis/shop").json()["tidy_with"] == WITH
    r = c.put(url, json={**WITH, "model": "nope"}, headers=ORIGIN)
    assert r.status_code == 409 and "no dialect binding" in r.json()["detail"]
    r = c.put(url, json={**WITH, "thinking": True}, headers=ORIGIN)
    assert r.status_code == 422
    assert json.loads((shop / "wiki.json").read_text()) == WITH


# ── Tidy now ──


@pytest.fixture
def tidying(board, shop, side):  # noqa: F811
    """정리 모델을 고른 wiki 와, 받은 것을 적는 가짜 `agent-cli` 를 쓰는 보드."""
    cfg, store, _c = board
    (shop / "wiki.json").write_text(json.dumps(WITH))
    cfg = dataclasses.replace(cfg, agent_cli_bin=str(side.tmp / "agent-cli"))
    app = create_app(cfg, store=store, orchestrator=FakeOrch(), keepalive=FakeKeepalive())  # fmt: skip
    yield side, TestClient(app, base_url="http://localhost")
    (side.tmp / "go").touch()  # 실패한 시험의 정리도 끝난다


def _until_done(c: TestClient) -> str:
    end = time.time() + 15
    while c.get("/api/wikis/shop").json()["tidying"]:
        assert time.time() < end, "the tidy does not end"
        time.sleep(0.02)
    return c.get("/api/wikis/shop").json()["said"]


@pytest.mark.parametrize("code", [0, 1])
def test_the_last_line_is_shown_as_it_is(tidying, code) -> None:
    side, c = tidying  # noqa: F811
    side.cli(f"print('Tidying shop: 2 notes.'); print('The result.'); sys.exit({code})")
    assert c.post("/api/wikis/shop/tidy").status_code == 403  # 사람만
    assert c.post("/api/wikis/shop/tidy", headers=ORIGIN).status_code == 202
    assert _until_done(c) == "The result."
    assert side.got()["args"] == ["wiki", "tidy", "shop"]
    assert side.nothing_left()


def test_one_tidy_of_a_wiki_at_a_time(tidying) -> None:
    side, c = tidying  # noqa: F811
    side.cli("while not (here / 'go').exists(): time.sleep(0.02)\nprint('Done.')")
    c.post("/api/wikis/shop/tidy", headers=ORIGIN)
    r = c.post("/api/wikis/shop/tidy", headers=ORIGIN)
    said = "This wiki is already being tidied."
    assert (r.status_code, r.json()["detail"]) == (409, said)
    assert c.get("/api/wikis").json()[0]["tidying"] is True
    (side.tmp / "go").touch()
    assert _until_done(c) == "Done."
    c.post("/api/wikis/shop/tidy", headers=ORIGIN)
    assert _until_done(c) == "Done."


def test_no_tidy_before_a_model_is_chosen(tidying, shop) -> None:
    _side, c = tidying
    (shop / "wiki.json").unlink()
    r = c.post("/api/wikis/shop/tidy", headers=ORIGIN)
    said = "Choose a model to tidy with first."
    assert (r.status_code, r.json()["detail"]) == (409, said)


def test_a_board_that_ends_takes_the_tidy_along(tidying) -> None:
    side, c = tidying  # noqa: F811
    side.cli(SLEEP)
    with c:
        c.post("/api/wikis/shop/tidy", headers=ORIGIN)
        assert pid_alive(side.got()["pid"])
    assert side.nothing_left()


def test_what_a_tidy_says_when_it_does_not_end_by_itself(side: Bench, monkeypatch) -> None:  # noqa: F811  # fmt: skip
    cli = str(side.tmp / "agent-cli")
    said = side_run.tidy(cli, "shop", side.stop)
    assert said.startswith("Could not tidy shop: agent-cli could not start: ")
    side.cli("sys.exit(3)")
    said = side_run.tidy(cli, "shop", side.stop)
    assert said == "Could not tidy shop: agent-cli said nothing (exit 3)."
    side.cli(f"print('Note 1 of 2.', flush=True); {SLEEP}")
    monkeypatch.setattr(side_run, "TIDY_S", 2)
    assert side_run.tidy(cli, "shop", side.stop) == (
        "The tidy of shop was stopped after 0 minutes. Notes it had finished are in "
        "the pages; the rest wait for the next tidy."
    )
    assert side.nothing_left()


def test_an_agent_cli_that_does_not_know_wikis_makes_no_room(board) -> None:  # noqa: F811
    _cfg, _store, c = board  # `conftest.FAKE_SPEC` 에는 노브 `wiki` 가 없다
    r = c.post("/api/posts", json={"topic": "T", "knobs": {"model": "m", "wiki": "a"}})
    said = "Bad knob value: unknown knob 'wiki'"
    assert (r.status_code, r.json()["detail"]["message"]) == (400, said)
