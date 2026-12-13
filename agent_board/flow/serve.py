"""serve — 흐름 인스턴스. 흐름 하나 = 프로세스 하나:
`python -m agent_board.flow serve <이름> --port N --board URL --base-path /f/<이름>` — 보드가 띄운다.

한 프로세스가 셋을 함께 돈다.
- 배차 바퀴(1분마다, Start 때는 곧바로): 닫힌 건의 방을 지우고, 방이 일하는 중이면 기다리고, 아니면
  `forge todo` 의 첫 줄(가장 오래된 건)의 방을 (없으면 만들어) 깨운다. 할 일도 도는 스크립트도 없을 때만
  `forge start` 로 새 건을 시작한다. 바퀴마다 무엇을 했고 왜 멈춰 있는지 한 문장을 남긴다(메모리 안).
- 스크립트 판정: 스크립트 단계를 기다리는 건이 있으면 `forge ci-run` 을 하위 프로세스로 돌린다.
- HTTP(`--port`, 127.0.0.1): 흐름 화면 `/`, 건 화면 `/case/<n>`, `GET /api/state`,
  사람의 명령 `POST /case/<n>/<command>`, `POST /start`·`POST /stop`. 상태를 바꾸는 것은 POST 뿐이다.
  보드가 `/f/<이름>/…` 를 이리로 넘긴다(앞을 떼고) — 화면의 링크·폼 주소는 `--base-path` 를 단다.
- 뜨면 흐름 폴더에 `serve.json` `{pid, port}` 을 쓰고, 정상 종료(SIGTERM 포함) 때 지운다 — 보드가 이것으로
  살아 있는 인스턴스를 잇는다.

`state/started` 가 "배차를 도는가" 의 스위치다. 없으면(Stopped) 방을 깨우지도, 새 건을 시작하지도,
스크립트를 돌리지도 않는다 — 화면과 사람의 명령은 된다. Stop 은 지금 하는 일도 멈춘다: 일하는 방의 턴을
멈추고(방 화면의 ■ 와 같은 `POST /s/<id>/api/stop`), 도는 스크립트 판정을 끝낸다(판정 사건은 적히지 않는다).

화면의 값은 모두 엔진의 `forge view`·`forge view-case`(JSON)에서 오고, 사람의 명령은 `forge` 의 사람
명령을 그대로 부른다 — 이 파일에는 판정 규칙이 없다.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent_board.flow.dispatch import (
    WAKE,
    RoomError,
    board,
    flow_dir,
    forge,
    forge_cmd,
    forge_env,
    new_room,
    rooms,
)
from agent_board.request_origin import (
    ALLOWED_HOSTS_ENV,
    allowed_hosts,
    names_from_env,
    refusal,
)

LAP_SECONDS = 60
REFRESH_SECONDS = 5


class EngineError(Exception):
    """엔진이 거절했거나 실패했다 — 글은 엔진의 문장."""


class Instance:
    def __init__(self, lab: str, board_url: str, base: str) -> None:
        self.lab, self.dir = lab, flow_dir(lab)
        self.board = board_url
        self.base = base.rstrip(
            "/"
        )  # 화면의 링크·폼 주소 앞에 붙는다("" 이면 `/` 기준)
        self.sentence = "Starting"
        self.stop_note = ""  # Stop 이 지금 하던 일을 멈추지 못한 것 — 다음 Start 까지 한 문장에 남는다
        self.script: subprocess.Popen | None = None
        self.script_what = ""
        self.wake = threading.Event()
        # 요청 출처 규칙 — 보드와 같은 판정, 같은 설정(`AGENT_BOARD_ALLOWED_HOSTS`)
        self.allowed = allowed_hosts(
            names_from_env(os.environ.get(ALLOWED_HOSTS_ENV, ""))
        )

    # ── 엔진 ──
    def engine(self, *args: str, case: int | None = None) -> dict:
        out = forge(self.lab, *args, case=case)
        if out.returncode != 0:
            raise EngineError(out.stderr.strip().removeprefix("forge: "))
        return json.loads(out.stdout)

    def state(self) -> dict:
        """화면과 `/api/state` 가 함께 쓰는 값 — 엔진의 view 에 배차의 한 문장을 더한다."""
        return {**self.engine("view"), "sentence": self.sentence}

    def human(self, n: int, command: str, note: str) -> str | None:
        """사람의 명령 하나 — `FORGE_ROLE=human forge <command> [FILE]` 그대로. 거절이면 그 문장.

        화면의 사유 칸은 버튼들이 함께 쓴다 — 엔진이 글을 받지 않는다고 말하는 명령에는 넘기지 않는다."""
        try:
            takes = {
                x["name"]: x["file"]
                for x in self.engine("view-case", case=n)["commands"]
            }
        except EngineError as e:
            return str(e)
        if not takes.get(command, True):
            note = ""
        with tempfile.TemporaryDirectory() as tmp:
            args = [command]
            if note.strip():
                (Path(tmp) / "reason.md").write_text(note)
                args.append(str(Path(tmp) / "reason.md"))
            out = forge(self.lab, *args, role="human", case=n)
        return (
            None if out.returncode == 0 else out.stderr.strip().removeprefix("forge: ")
        )

    def switch(self, on: bool) -> None:
        started = self.dir / "state" / "started"
        if on:
            started.parent.mkdir(parents=True, exist_ok=True)
            started.touch()
            self.stop_note = ""
        else:
            started.unlink(missing_ok=True)
        self.wake.set()

    def end_script(self) -> None:
        """도는 스크립트 판정을 끝낸다 — ci-run 과 그 아래(시험 등)를 함께. 판정 사건은 적히지 않는다."""
        if self.script is not None and self.script.poll() is None:
            try:
                os.killpg(self.script.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass  # 그 사이 끝났다
            self.script.wait()
        self.script = None

    def stop(self) -> None:
        """배차를 끄고 지금 하던 일도 멈춘다 — 도는 스크립트 판정을 끝내고(판정은 적히지 않는다), 일하는 방의
        턴을 멈춘다(방 화면의 ■ 와 같은 요청). 방·장부·저장소는 남는다. 멈추지 못한 것은 한 문장에 남긴다."""
        self.switch(False)
        self.end_script()
        failed = []
        try:
            working = [
                r for r in rooms(self.board, self.lab) if r["status"] == "working"
            ]
        except OSError:
            failed.append("the board was not reachable to stop the rooms")
            working = []
        for r in working:
            try:
                board(
                    self.board, "POST", f"/s/{r['post_id']}/api/stop", {"scope": "main"}
                )
            except OSError as e:
                failed.append(f"could not stop the room #{r['case']} {r['role']}: {e}")
        self.stop_note = "; ".join(failed)

    # ── 배차 바퀴 ──
    def run_script(self, view: dict) -> str:
        """스크립트 단계를 기다리는 가장 오래된 건이 있으면 `forge ci-run` 을 띄운다. 도는 중이면 그 문장."""
        if self.script is not None and self.script.poll() is None:
            return self.script_what
        self.script = None
        waiting = [
            c for col in view["steps"] if col["by"] == "script" for c in col["cases"]
        ]
        if not waiting:
            return ""
        oldest = min(waiting, key=lambda c: c["n"])
        with (self.dir / "script.log").open("a") as log:
            self.script = subprocess.Popen(
                forge_cmd("ci-run"),
                env=forge_env(self.lab),
                cwd=self.dir,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # Stop 이 그 아래 프로세스까지 끝낼 수 있게
            )
        self.script_what = f"Script step is running: #{oldest['n']} {oldest['state']}"
        return self.script_what

    def lap(self) -> str:
        view = self.engine("view")
        if not view["running"]:
            return f"Stopped — {self.stop_note}" if self.stop_note else "Stopped"
        script = self.run_script(view)
        open_cases = {c["n"] for col in view["steps"] for c in col["cases"]}
        try:
            here = rooms(self.board, self.lab)
        except OSError:
            return "Board is not reachable"
        for r in here:
            if r["case"] not in open_cases:
                board(self.board, "DELETE", f"/api/posts/{r['post_id']}")
        here = [r for r in here if r["case"] in open_cases]
        working = [r for r in here if r["status"] == "working"]
        if working:
            return f"A room is working: #{working[0]['case']} {working[0]['role']}"
        todo = forge(self.lab, "todo").stdout.splitlines()
        if not todo:
            if script:
                return script
            started = forge(self.lab, "start")
            if started.returncode != 0:  # 엔진이 말한 까닭 그대로 — 그 마지막 줄
                said = (started.stderr or started.stdout).strip().splitlines()
                return (
                    said[-1].removeprefix("forge: ") if said else "forge start failed"
                )
            todo = forge(self.lab, "todo").stdout.splitlines()
        case, role, _line = todo[0].split(" ", 2)
        room = next(
            (r for r in here if str(r["case"]) == case and r["role"] == role), None
        )
        if room is None:
            try:
                post_id = new_room(self.board, self.lab, role, int(case))
            except RoomError as e:
                return f"Could not create the room for #{case} {role}: {e}"
        elif room["status"] != "running":  # 내려가 있다 — 띄우고 다음 바퀴에 깨운다
            board(self.board, "POST", f"/api/posts/{room['post_id']}/open")
            return f"Opening the room for #{case} {role}"
        else:
            post_id = room["post_id"]
        board(
            self.board,
            "POST",
            f"/s/{post_id}/api/input",
            {"kind": "chat", "content": WAKE},
        )
        return f"Woke #{case} {role}"

    def loop(self) -> None:
        while True:
            try:
                said = self.lap()
            except OSError:
                said = "Board is not reachable"
            except EngineError as e:
                said = f"Engine error: {e}"
            if said != self.sentence:
                print(f"{time.strftime('%m-%d %H:%M:%S')} {said}", flush=True)
            self.sentence = said
            self.wake.wait(LAP_SECONDS)
            self.wake.clear()


# ── 화면 ────────────────────────────────────────────────────────────────

STYLE = """
:root { --bg:#fff; --fg:#1d1d1f; --muted:#6e6e73; --line:#d2d2d7; --card:#f5f5f7;
  --accent:#0a66c2; --you:#fff4ce; --you-line:#c99a00; --add:#1a7f37; --del:#cf222e; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#161618; --fg:#f5f5f7; --muted:#a1a1a6; --line:#3a3a3c; --card:#232326;
    --accent:#4ea1ff; --you:#3a3000; --you-line:#e0b400; --add:#3fb950; --del:#f85149; } }
* { box-sizing: border-box; }
body { margin:0 auto; max-width:1100px; padding:12px; font:14px/1.45 system-ui, sans-serif;
  background:var(--bg); color:var(--fg); }
a { color:var(--accent); }
header { display:flex; flex-wrap:wrap; gap:8px 14px; align-items:center; }
header h1 { font-size:18px; margin:0; }
.muted { color:var(--muted); }
.cols { display:flex; flex-wrap:wrap; gap:10px; margin:12px 0; }
.col { flex:1 1 150px; min-width:0; background:var(--card); border:1px solid var(--line);
  border-radius:8px; padding:8px; }
.col.you { background:var(--you); border-color:var(--you-line); }
.col h2 { font-size:13px; margin:0 0 6px; }
.col ul { list-style:none; margin:0; padding:0; }
.col li { margin:4px 0; overflow-wrap:anywhere; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; background:var(--card);
  border:1px solid var(--line); border-radius:6px; padding:8px; margin:6px 0; }
.tag { font-size:12px; border:1px solid var(--line); border-radius:10px; padding:0 6px; }
.add { color:var(--add); } .del { color:var(--del); }
.buttons { display:flex; flex-wrap:wrap; gap:8px; margin-top:6px; }
textarea { width:100%; min-height:70px; background:var(--bg); color:var(--fg);
  border:1px solid var(--line); border-radius:6px; }
button { font:inherit; padding:3px 10px; }
button.primary { background:var(--accent); color:var(--bg); border:1px solid var(--accent);
  border-radius:6px; }
.two { display:flex; flex-wrap:wrap; gap:0 18px; }
.two > div { flex:1 1 320px; min-width:0; }
section { margin:14px 0; }
section h2 { font-size:15px; margin:0 0 6px; }
table { border-collapse:collapse; } td { padding:0 8px 0 0; overflow-wrap:anywhere; }
"""

# 몇 초마다 다시 그린다 — 사유를 쓰는 중이거나 열어 본 글이 있으면 건너뛴다
REFRESH = """<script>
setInterval(function () {
  var typing = Array.prototype.some.call(document.querySelectorAll('textarea'), function (t) {
    return t.value || t === document.activeElement; });
  if (!typing && !document.querySelector('details[open]')) location.reload();
}, REFRESH_MS);
</script>""".replace("REFRESH_MS", str(REFRESH_SECONDS * 1000))


def page(title: str, body: str) -> str:
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{STYLE}</style></head>"
        f"<body>{body}{REFRESH}</body></html>"
    )


def age(since: str) -> str:
    secs = max(
        0,
        int(
            (
                datetime.now().astimezone() - datetime.fromisoformat(since)
            ).total_seconds()
        ),
    )
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            return f"{secs // size}{unit}"
    return f"{secs}s"


def flow_page(s: dict, base: str) -> str:
    run = "Running" if s["running"] else "Stopped"
    switch = "stop" if s["running"] else "start"
    head = (
        f"<header><h1>{escape(s['lab'])}</h1><span class='muted'>{escape(s['flow'])}</span>"
        f"<strong>{run}</strong><span>Needs you: {s['needs_you']}</span>"
        f"<form method='post' action='{base}/{switch}'><button>{switch.title()}</button></form>"
        "</header>"
        f"<p>{escape(s['sentence'])}</p>"
    )
    cols = []
    for col in s["steps"]:
        items = "".join(
            f"<li><a href='{base}/case/{c['n']}'>#{c['n']} {escape(c['title'] or '(untitled)')}</a>"
            f" <span class='muted'>{age(c['since'])}</span></li>"
            for c in col["cases"]
        )
        you = (
            " you" if col["human"] and col["cases"] else ""
        )  # 사람이 할 일이 있을 때만 눈에 띄게
        mark = " · you" if col["human"] else ""
        cols.append(
            f"<div class='col{you}'><h2>{escape(col['name'])}{mark}</h2><ul>{items}</ul></div>"
        )
    foot = f"<p class='muted'>Open cases {s['open']} of {s['open_cases']} · Closed {s['closed']}</p>"
    return page(
        f"{s['lab']} — {s['flow']}",
        head + f"<div class='cols'>{''.join(cols)}</div>" + foot,
    )


def note_block(e: dict) -> str:
    label = f"model · {e['role']}" if e["kind"] == "model" else e["kind"]
    return (
        f"<p><span class='tag'>{escape(label)}</span> {escape(e['name'])}"
        f" <span class='muted'>{escape(e['at'])}</span></p><pre>{escape(e['note'])}</pre>"
    )


def case_page(c: dict, base: str) -> str:
    n = c["n"]
    head = (
        f"<p><a href='{base}/'>← flow</a></p><h1>#{n} {escape(c['title'] or '(untitled)')}</h1>"
        f"<p>step: <strong>{escape(c['state'])}</strong> · lens: {escape(c['lens'])}"
        f" · area: {escape(c['area'])}</p>"
    )
    # 결정: 사유 칸 하나를 버튼들이 함께 쓴다. 무엇을 거절할지는 엔진이 정한다(글이 필요한데 비었으면 409)
    needs = [cmd["name"].title() for cmd in c["commands"] if cmd["file"]]
    reason = (
        f"<textarea name='note' placeholder='Reason (needed for {' and '.join(needs)})'>"
        "</textarea>"
        if needs
        else ""
    )
    buttons = "".join(
        f"<button formaction='{base}/case/{n}/{escape(cmd['name'])}'"
        f"{' class=primary' if cmd['name'] == 'accept' else ''}>"
        f"{escape(cmd['name'].title())}</button>"
        for cmd in c["commands"]
    )
    you = (
        "<section><h2>Your decision</h2><form class='decide' method='post'>"
        f"{reason}<div class='buttons'>{buttons}</div></form></section>"
        if buttons
        else ""
    )
    script = "".join(note_block(e) for e in c["events"] if e["kind"] == "script")
    model = "".join(note_block(e) for e in c["events"] if e["kind"] == "model")
    rows = []
    for line in c["numstat"].splitlines():
        added, removed, name = line.split("\t", 2)
        rows.append(
            f"<tr><td class='add'>+{escape(added)}</td><td class='del'>−{escape(removed)}</td>"
            f"<td>{escape(name)}</td></tr>"
        )
    changes = (
        f"<p class='muted'>{escape(c['branch'])} against main</p>"
        f"<table>{''.join(rows)}</table><pre>{escape(c['diff'])}</pre>"
        if rows
        else f"<p class='muted'>No change on {escape(c['branch'])} yet.</p>"
    )
    history = "".join(
        f"<details><summary>{escape(e['name'])} — {escape(e['role'])} · {escape(e['at'])}"
        f" ({escape(e['from_state'])} → {escape(e['to_state'])})</summary>"
        f"<pre>{escape(e['note'])}</pre></details>"
        for e in c["events"]
    )
    nothing = "<p class=muted>Nothing yet.</p>"
    left = (
        f"<section><h2>Checked by script</h2>{script or nothing}</section>"
        f"<section><h2>Changes</h2>{changes}</section>"
    )
    right = f"<section><h2>Written by models</h2>{model or nothing}</section>"
    body = (
        head
        + you
        + f"<div class='two'><div>{left}</div><div>{right}</div></div>"
        + f"<section><h2>History</h2>{history}</section>"
    )
    return page(f"#{n} {c['title']}", body)


def message_page(title: str, text: str, back: str) -> str:
    return page(
        title,
        f"<h1>{escape(title)}</h1><pre>{escape(text)}</pre><p><a href='{back}'>Back</a></p>",
    )


# ── HTTP ────────────────────────────────────────────────────────────────


def handler_for(inst: Instance) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def send(
            self, code: int, body: str, kind: str = "text/html; charset=utf-8"
        ) -> None:
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def see_other(self, where: str) -> None:
            self.send_response(303)
            self.send_header("Location", where)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def refused(self) -> bool:
            """요청 출처 규칙(:mod:`agent_board.request_origin`) — 어긋나면 403 을 보내고 True."""
            why = refusal(
                self.command,
                self.headers.get("Host"),
                self.headers.get("Origin"),
                inst.allowed,
            )
            if why is not None:
                self.send(403, message_page("Refused", why, f"{inst.base}/"))
            return why is not None

        def do_GET(self) -> None:
            if self.refused():
                return
            path = urllib.parse.urlsplit(self.path).path
            m = re.fullmatch(r"/case/(\d+)", path)
            home = f"{inst.base}/"
            try:
                if path == "/":
                    self.send(200, flow_page(inst.state(), inst.base))
                elif path == "/api/state":
                    self.send(200, json.dumps(inst.state()), "application/json")
                elif m:
                    view = inst.engine("view-case", case=int(m.group(1)))
                    self.send(200, case_page(view, inst.base))
                else:
                    self.send(404, message_page("Not found", path, home))
            except EngineError as e:
                if path == "/api/state":  # 보드가 읽어 목록의 줄에 그 문장을 보인다
                    self.send(500, json.dumps({"error": str(e)}), "application/json")
                else:
                    self.send(404 if m else 500, message_page("Engine", str(e), home))

        def do_POST(self) -> None:
            if self.refused():
                return
            path = urllib.parse.urlsplit(self.path).path
            size = int(self.headers.get("Content-Length") or 0)
            form = urllib.parse.parse_qs(self.rfile.read(size).decode())
            m = re.fullmatch(r"/case/(\d+)/([a-z-]+)", path)
            if path == "/start":
                inst.switch(True)
                self.see_other(f"{inst.base}/")
            elif path == "/stop":
                inst.stop()
                self.see_other(f"{inst.base}/")
            elif m and m.group(2) in inst.engine("view")["verbs"]:
                n, command = int(m.group(1)), m.group(2)
                refused = inst.human(n, command, form.get("note", [""])[0])
                case_url = f"{inst.base}/case/{n}"
                if refused is None:
                    self.see_other(case_url)
                else:
                    self.send(409, message_page("Not done", refused, case_url))
            else:
                self.send(404, message_page("Not found", path, f"{inst.base}/"))

        def log_message(self, fmt: str, *args) -> None:  # 요청마다 찍지 않는다
            return

    return Handler


def main(args: list[str]) -> None:
    parser = argparse.ArgumentParser(prog="python -m agent_board.flow serve")
    parser.add_argument("name")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--board", required=True, help="the board's address")
    parser.add_argument("--base-path", default="", help="e.g. /f/<name>")
    opts = parser.parse_args(args)
    inst = Instance(opts.name, opts.board, opts.base_path)
    server = ThreadingHTTPServer(("127.0.0.1", opts.port), handler_for(inst))
    port = server.server_address[1]
    marker = inst.dir / "serve.json"
    # SIGTERM 도 정상 종료로 — serve.json 을 지우고 끝난다. 쓰기 전에 잡아 두고, 쓴 뒤의 모든 것을 try 안에
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        marker.write_text(json.dumps({"pid": os.getpid(), "port": port}))
        print(f"{inst.lab}: listening on http://127.0.0.1:{port}", flush=True)
        threading.Thread(target=inst.loop, daemon=True).start()
        server.serve_forever()
    finally:
        inst.end_script()  # 인스턴스가 끝나면 그 판정도 — 홀로 남은 판정이 장부에 적지 않게
        marker.unlink(missing_ok=True)
