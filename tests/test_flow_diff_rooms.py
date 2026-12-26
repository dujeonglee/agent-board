"""`flow diff` 와 그 화면(v1.68.0) — 진짜 보드와 진짜 복사, 방만 가짜다(`test_flow_files_lap.Lab`).

바퀴는 시험이 돌리고, 흐름 인스턴스의 HTTP 는 떠 있다 — 방 안의 `flow` 는 `serve.json` 의 포트로 묻는다."""

from __future__ import annotations

import copy
import http.client
import json
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_flow_files import FLOW, part, start, vote
from test_flow_files_lap import PROJECT, Lab, _lab
from test_flow_serve import FakeBoard, Serve

from agent_board import clone
from agent_board.flow import serve


def _served(tmp: Path, monkeypatch, flow: dict) -> Iterator[Lab]:
    lab = _lab(tmp, monkeypatch, flow)
    server = ThreadingHTTPServer(("127.0.0.1", 0), serve.handler_for(lab.inst))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    (lab.dir / "serve.json").write_text(json.dumps({"pid": 0, "port": port}))
    lab.http = SimpleNamespace(host="127.0.0.1", port=port)
    yield lab
    server.shutdown()
    server.server_close()
    lab.board.close()


@pytest.fixture
def lab(tmp_path: Path, monkeypatch) -> Iterator[Lab]:
    yield from _served(tmp_path, monkeypatch, FLOW)


@pytest.fixture
def two_builds(tmp_path: Path, monkeypatch) -> Iterator[tuple[Lab, int, str]]:
    """read(머지) → build → you 에서 build 를 두 번째로 돈다 — 옛 build 방이 지금의 폴더로 남아 있다: (흐름, 건, 옛 방)."""
    flow = copy.deepcopy(FLOW)
    del flow["steps"][1]
    flow["steps"][1]["to"] = ["read", "you"]
    flow["steps"][2]["to"] = ["read"]
    for lab in _served(tmp_path, monkeypatch, flow):
        n = start(lab, lab.board.post(PROJECT))
        lab.read(n)
        lab.build(n, "read")
        old = lab.room("build/A")
        lab.read(n)
        lab.woken("build/A")
        assert lab.room("build/A") != old
        yield lab, n, old


def get(lab: Lab, path: str) -> tuple[int, str]:
    return Serve.call(lab.http, "GET", path)


def folders(lab: Lab, n: int) -> tuple[int, dict]:
    code, said = get(lab, f"/api/case/{n}/folders")
    return code, json.loads(said)


def test_the_instance_tells_where_the_folders_are(lab: Lab) -> None:
    source = lab.board.post(PROJECT)
    n = start(lab, source)
    mine = {"title": "My project", "workspace": str(lab.board.ws(source))}
    assert folders(lab, n) == (200, {"source": mine, "rooms": []})
    lab.read(n)
    lab.woken("design/A", "design/B")
    code, said = folders(lab, n)
    assert code == 200 and said["source"] == mine
    assert sorted((r["step"], r["entrant"], r["workspace"]) for r in said["rooms"]) == [
        (step, e, str(lab.board.ws(lab.room(f"{step}/{e}"))))
        for step in ("design", "read")
        for e in "AB"
    ]
    lab.board.store.delete(source)
    assert folders(lab, n)[1]["source"] is None


def test_only_the_rooms_in_use(two_builds) -> None:
    lab, n, _old = two_builds
    built = [r for r in folders(lab, n)[1]["rooms"] if r["step"] == "build"]
    assert [r["workspace"] for r in built] == [str(lab.board.ws(lab.room("build/A")))]


def test_only_open_tasks_from_a_post(lab: Lab) -> None:
    n, plain = start(lab, lab.board.post(PROJECT)), lab.new()
    for case, why in ((plain, "is closed or did not start from a post"), (99, "")):
        code, said = folders(lab, case)
        assert code == 404 and why in said["error"]
    lab.human(n, "drop", note="no")
    assert folders(lab, n)[0] == 404


def test_a_room_that_is_still_being_copied_is_not_there_yet(
    lab: Lab, monkeypatch
) -> None:
    go, real = threading.Event(), clone.clone_paths
    monkeypatch.setattr(
        clone, "clone_paths", lambda *a, **kw: go.wait(20) and real(*a, **kw)
    )
    n = start(lab, lab.board.post(PROJECT))
    lab.lap()
    assert lab.board.of_the_flow() and folders(lab, n)[1]["rooms"] == []
    go.set()
    lab.woken("read/A", "read/B")
    assert len(folders(lab, n)[1]["rooms"]) == 2


def test_the_board_is_not_reachable(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.inst.board = "http://127.0.0.1:9"
    assert folders(lab, n) == (404, {"error": "the board is not reachable"})


# ── flow diff ──

HEAD = 'Compared with the post "My project" as it is now.\n'


def test_a_room_sees_its_own_changes_and_one_file(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.woken("read/A", "read/B")
    assert lab.as_("read/A", n, "diff") == HEAD + "No files changed.\n"
    ws = lab.board.ws(lab.room("read/A"))
    (ws / "main.py").write_text("v1\n")
    (ws / "docs" / "a.md").unlink()
    (ws / "__pycache__").mkdir()
    (ws / "__pycache__" / "x").write_text("1")
    said = (
        "changed   __pycache__/  (1 file)\n"
        "deleted   docs/a.md  +0 −1\n"
        "modified  main.py  +1 −1\n"
    )
    assert lab.as_("read/A", n, "diff") == lab.as_("read/A", n, "diff", "A")
    assert lab.as_("read/A", n, "diff") == HEAD + said
    one = "@@ -1 +1 @@\n-v0\n\\ No newline at end of file\n+v1\n"
    assert lab.as_("read/A", n, "diff", "main.py") == one
    assert lab.as_("read/A", n, "diff", "A", "./main.py") == one


def test_the_changes_of_earlier_steps_are_in_it(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.design(n)
    lab.woken("build/A")
    for args in ((), ("A",)):
        said = lab.as_("build/A", n, "diff", *args)
        assert said == HEAD + "modified  main.py  +1 −1\n"
    assert lab.as_("read/A", n, "diff") == HEAD + "No files changed.\n"  # 이름이 같은 A
    # 모델이 하나인 단계는 참가자를 말하지 않아도 된다
    assert "+design B" in lab.ok("diff", "main.py", step="build", case=n)


def test_another_model_is_seen_while_voting_and_not_while_results_are_gathered(
    lab: Lab,
) -> None:
    n = start(lab, lab.board.post(PROJECT))
    said = lab.as_("read/A", n, "diff", "B", code=2)
    shut = "flow: another model's changes are shown when every model has sent "
    assert said == f"{shut}(waiting for A, B)\n"
    lab.read(n)
    lab.woken("design/A", "design/B")
    lab.write("design/B", "from B")
    assert lab.as_("design/A", n, "diff", "B", code=2) == f"{shut}(waiting for A, B)\n"
    part(lab, "design/A", n)
    for args in (("B",), ("B", "main.py")):
        said = lab.as_("design/A", n, "diff", *args, code=2)
        assert said == f"{shut}(waiting for B)\n"
    assert "main.py" in lab.as_("design/B", n, "diff")  # 자기 것은 언제나
    part(lab, "design/B", n)  # 모두 냈다 — 표의 때
    assert "+from B" in lab.as_("design/A", n, "diff", "B", "main.py")
    assert lab.as_("design/B", n, "diff", "A") == HEAD + "No files changed.\n"
    cast(lab, n, "AB")  # 갈렸다 — 고치는 바퀴
    assert lab.as_("design/A", n, "diff", "B", code=2) == f"{shut}(waiting for A, B)\n"
    vote(lab, n, "BA")  # 상한까지 갈렸다 — 모으지 않는다
    assert "+from B" in lab.as_("design/A", n, "diff", "B", "main.py")


def cast(lab: Lab, n: int, votes: str) -> None:
    for e, to in zip("AB", votes, strict=True):
        file = lab.note(lab.tmp / "v", "y")
        lab.as_(f"design/{e}", n, "vote", to, file)


def test_a_room_of_a_step_the_task_left_sees_the_others_there(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.read(n)
    lab.woken("design/A", "design/B")
    assert lab.as_("read/A", n, "diff", "B") == HEAD + "No files changed.\n"


def test_what_is_refused_says_why(lab: Lab) -> None:
    n, plain = start(lab, lab.board.post(PROJECT)), lab.new()

    def no(who: str, *args: str, case: int = n) -> str:
        return lab.as_(who, case, "diff", *args, code=2).removeprefix("flow: ")

    assert no("read/A") == "read/A has no room now\n"
    lab.woken("read/A", "read/B")
    assert no("read/A", case=plain) == (
        f"case #{plain} did not start from a post, so there is nothing to compare with\n"
    )
    assert no("read/A", "D", "main.py") == "read has A, B\n"
    assert no("read/A", "D") == (
        '"D" is not a model here (A, B) or a changed file; flow diff lists them\n'
    )
    for path in ("main.py", "../x", "/etc/hosts", ".agent-cli/talk"):
        said = f'"{path}" is not a changed file; flow diff lists them\n'
        assert no("read/A", "A", path) == said
    assert no("read/A", "A", "b", "c") == "usage: flow diff [<model>] [FILE]\n"
    assert "for a model step's room" in lab.refused("diff", step="human", case=n)
    lab.board.store.delete(lab.view_case(n)["files"]["source"])
    assert no("read/A") == (
        f"the post case #{n} started from is gone, so there is nothing to compare with\n"
    )
    lab.human(n, "drop", note="no")
    assert no("read/A") == f"case #{n} is closed\n"


def test_an_instance_that_does_not_answer_or_is_older(lab: Lab, monkeypatch) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.woken("read/A", "read/B")
    monkeypatch.setattr(lab.inst, "board", "http://127.0.0.1:9")
    said = lab.as_("read/A", n, "diff", code=2)
    assert said == "flow: the flow's instance answered: the board is not reachable\n"
    marker = lab.dir / "serve.json"
    quiet = "flow: the flow's instance is not answering; try again in a minute\n"
    for text in ('{"pid": 0, "port": 9}', "{"):
        marker.write_text(text)
        assert lab.as_("read/A", n, "diff", code=2) == quiet
    marker.unlink()
    assert lab.as_("read/A", n, "diff", code=2) == quiet
    old = FakeBoard()  # GET 에 200 을 주므로 404 만 흉내 낸다
    monkeypatch.setattr(old.server.RequestHandlerClass, "do_GET", not_found)
    marker.write_text(json.dumps({"pid": 0, "port": old.server.server_address[1]}))
    said = lab.as_("read/A", n, "diff", code=2)
    assert said == (
        "flow: the flow's instance is from an older version and cannot compare\n"
    )
    old.close()


def not_found(handler) -> None:
    """옛 인스턴스의 404 — 본문은 화면(HTML)이다."""
    page = b"<!doctype html>Not found"
    handler.send_response(404)
    handler.send_header("Content-Length", str(len(page)))
    handler.end_headers()
    handler.wfile.write(page)


def test_a_long_list_and_a_long_file_say_how_much_is_left(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    lab.woken("read/A", "read/B")
    ws = lab.board.ws(lab.room("read/A"))
    (ws / "long.txt").write_text("x\n" * 600)
    for i in range(505):
        (ws / f"f{i:03}").write_text("")
    said = lab.as_("read/A", n, "diff").splitlines()
    assert len(said) == 502 and said[-1] == "… 6 more lines"
    said = lab.as_("read/A", n, "diff", "long.txt").splitlines()
    assert len(said) == 501 and said[-1] == "… 101 more lines"


# ── 화면 ──


def rows_of(lab: Lab, n: int) -> str:
    page = get(lab, f"/case/{n}")[1]
    return page[page.index("<div>Started from") : page.index("<h2>Task</h2>")]


def test_the_task_screen_links_each_room_without_comparing(
    lab: Lab, monkeypatch
) -> None:
    monkeypatch.setattr(serve, "changes", lambda *_a: pytest.fail("it compared"))
    source = lab.board.post(PROJECT)
    n = start(lab, source)
    assert "changed files" not in rows_of(lab, n)
    lab.read(n)
    lab.design(n)
    lab.woken("build/A")

    def line(who: str, said: str, now: str = "") -> str:
        where = f"/f/t/case/{n}/diff/{lab.room(who)}"
        return f"<div>{said} — <a href='{where}'>changed files</a>{now}</div>"

    lines = [
        line("read/A", "read/A"),
        line("read/B", "read/B"),
        line("design/A", "design/A"),
        line("design/B", "design/B", " · files now"),
        line("build/A", "build"),
    ]
    assert "".join(lines) in rows_of(lab, n)
    lab.board.store.delete(source)
    seen = rows_of(lab, n)
    assert "<div>The starting post is gone — no comparison.</div>" in seen
    assert "changed files" not in seen
    code, said = get(lab, f"/case/{n}/diff/{lab.room('build/A')}")
    assert code == 404 and "The starting post is gone" in said
    lab.human(n, "drop", note="no")
    assert "comparison" not in rows_of(lab, n)
    assert "changed files" not in get(lab, f"/case/{lab.new()}")[1]


def test_the_old_room_that_still_holds_the_files_has_its_own_line(two_builds) -> None:
    lab, n, old = two_builds
    seen = rows_of(lab, n)
    now = f"diff/{old}'>changed files</a> · files now</div>"
    assert now in seen and seen.count(">changed files</a> · files now") == 1
    assert f"diff/{lab.room('build/A')}'>changed files</a></div>" in seen
    assert get(lab, f"/case/{n}/diff/{old}")[0] == 200


def test_the_list_and_one_file(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT, "A <b> project"))
    lab.woken("read/A", "read/B")
    room = lab.room("read/A")
    where = f"/case/{n}/diff/{room}"
    code, page = get(lab, where)
    assert code == 200 and "<h1>read/A — no files changed</h1>" in page
    assert "<script" not in page  # 다시 그리지 않는다
    ws = lab.board.ws(room)
    (ws / "main.py").write_text("<i>v1</i>\n")
    (ws / "a & 'b'?.txt").write_text("x\n")
    (ws / "blob").write_bytes(b"\xff")
    (ws / "node_modules").mkdir()
    (ws / "node_modules" / "x").write_text("1")
    page = get(lab, where)[1]
    assert "<h1>read/A — 3 files changed</h1>" in page
    assert "the post &quot;A &lt;b&gt; project&quot; as it is now." in page
    odd = "a%20%26%20%27b%27%3F.txt"
    for row in (
        f"<td class='mute'>added</td><td><a href='/f/t{where}?file={odd}'>",
        ">a &amp; &#x27;b&#x27;?.txt</a></td><td>+1 −0</td>",
        "<td class='mute'>changed</td><td>node_modules/</td><td>(1 file)</td>",
        f"<a href='/f/t{where}?file=main.py'>main.py</a></td><td>+1 −1</td>",
        "blob</a></td><td>binary</td>",
    ):
        assert row in page
    assert "<h1>a &amp; &#x27;b&#x27;?.txt</h1>" in get(lab, f"{where}?file={odd}")[1]
    page = get(lab, f"{where}?file=main.py")[1]
    assert "<span class='del'>-v0</span>" in page
    assert "<span class='add'>+&lt;i&gt;v1&lt;/i&gt;</span>" in page
    assert f"<a href='/f/t/case/{n}'>Task {n}</a> › read/A changes" in page
    assert "(binary)" in get(lab, f"{where}?file=blob")[1]


def test_only_this_tasks_rooms_and_only_changed_files_are_shown(lab: Lab) -> None:
    source = lab.board.post(PROJECT)
    n = start(lab, source)
    lab.woken("read/A", "read/B")
    room = lab.room("read/A")
    other = start(lab, source)
    (lab.board.ws(room) / "out").symlink_to("/etc")
    for path in (
        f"/case/{n}/diff/{source}",  # 흐름의 방이 아니다
        f"/case/{n}/diff/nope",
        f"/case/{other}/diff/{room}",  # 다른 건의 방이다
        f"/case/99/diff/{room}",
        f"/case/{n}/diff/{room}?file=../{source}/main.py",
        f"/case/{n}/diff/{room}?file=/etc/hosts",
        f"/case/{n}/diff/{room}?file=out/hosts",
        f"/case/{n}/diff/{room}?file=.agent-cli/talk",
        f"/case/{n}/diff/{room}?file=main.py",  # 그대로다
    ):
        code, page = get(lab, path)
        assert code == 404 and "<script" not in page, path
    assert "+link to /etc" in get(lab, f"/case/{n}/diff/{room}?file=out")[1]


def test_the_origin_rule_holds_for_the_new_paths(lab: Lab) -> None:
    n = start(lab, lab.board.post(PROJECT))
    for path in (f"/case/{n}/diff/x", f"/api/case/{n}/folders"):
        conn = http.client.HTTPConnection("127.0.0.1", lab.http.port, timeout=10)
        conn.request("GET", path, headers={"Host": "evil.example"})
        assert conn.getresponse().status == 403
        conn.close()
