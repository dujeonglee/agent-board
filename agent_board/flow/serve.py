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
        # 화면의 링크·폼 주소 앞에 붙는다("" 이면 `/` 기준)
        self.base = base.rstrip("/")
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

    def human(self, n: int, command: str, note: str, to: str = "") -> str | None:
        """사람의 명령 하나 — `FORGE_ROLE=human forge <command> [<to>] [FILE]` 그대로. 거절이면 그 문장.

        ``to`` 는 갈 곳이 여럿인 되돌림의 갈 곳(버튼마다 하나).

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
            args = [command, *([to] if to else [])]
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

    def room_count(self) -> int | None:
        """이 흐름의 방(글의 `flow.name`)의 수 — 보드에 닿지 못하면 None."""
        try:
            return len(rooms(self.board, self.lab))
        except OSError:
            return None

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
            if not (self.dir / "lab.toml").is_file():
                # 흐름이 지워졌다(Delete flow 가 .trash 로 옮겼거나 손으로 지웠다) — 인스턴스도 끝난다.
                # SIGTERM 과 같은 길(main 의 finally 가 판정을 끝내고 serve.json 을 치운다)
                print(
                    f"{time.strftime('%m-%d %H:%M:%S')} lab.toml is gone; ending",
                    flush=True,
                )
                os.kill(os.getpid(), signal.SIGTERM)
                return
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

# 승인된 시안(flow-ui-prototype.html)의 생김새 — 흐린 바탕 위의 판(frame), 줄(bar), 칩(run·stop·you·script),
# 단계 열(사람 차례의 열은 노랗게), 결정 칸, 두 열, 접힌 기록. 밝은·어두운 테마 둘 다.
STYLE = """
:root { --bg:#f6f6f4; --panel:#ffffff; --fg:#1d1f23; --mute:#666c75; --line:#d8d8d2; --card:#efefeb;
  --accent:#0b62c4; --you:#fff3c9; --you-line:#c79a00; --ok:#1f7a3d; --bad:#c62828; --code:#f0efea; }
@media (prefers-color-scheme: dark) {
  :root { --bg:#151618; --panel:#1e2023; --fg:#ecebe7; --mute:#9da3ac; --line:#383b40; --card:#26282c;
    --accent:#62a8ff; --you:#3b3100; --you-line:#e0b400; --ok:#58c27d; --bad:#ff6b63; --code:#25272b;
    color-scheme:dark; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
  font:14px/1.5 -apple-system, "Apple SD Gothic Neo", "Noto Sans KR", system-ui, sans-serif;
  padding-inline:16px; padding-block:16px 48px; }
main { max-width:1040px; margin:0 auto; display:flex; flex-direction:column; gap:14px; }
button { font:inherit; color:inherit; background:var(--panel); border:1px solid var(--line);
  border-radius:6px; padding:3px 10px; cursor:pointer; }
button:hover { border-color:var(--accent); }
button.primary { background:var(--accent); border-color:var(--accent); color:#fff; }
button:disabled, button.primary:disabled { background:var(--panel); border-color:var(--line); color:var(--fg);
  opacity:.45; cursor:default; }
a { color:var(--accent); text-decoration:none; }
a:hover { text-decoration:underline; }
.mute { color:var(--mute); }
.crumbs { display:flex; flex-wrap:wrap; gap:6px; align-items:center; font-size:13px; }
.frame { background:var(--panel); border:1px solid var(--line); border-radius:10px; padding:14px; min-width:0; }
.bar { display:flex; flex-wrap:wrap; gap:8px 12px; align-items:center; }
.bar h1 { font-size:18px; margin:0; overflow-wrap:anywhere; }
.bar form { margin:0; }
.chip { font-size:12px; border:1px solid var(--line); border-radius:10px; padding:0 7px; white-space:nowrap; }
.chip.run { color:var(--ok); border-color:var(--ok); }
.chip.stop { color:var(--mute); }
.chip.you { background:var(--you); border-color:var(--you-line); }
.chip.script { border-color:var(--ok); color:var(--ok); }
.sentence { margin:8px 0 0; }
.spacer { flex:1 1 auto; }
.cols { display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }
.col { flex:1 1 130px; min-width:0; background:var(--card); border:1px solid var(--line); border-radius:8px; padding:8px; }
.col.you { background:var(--you); border-color:var(--you-line); }
.col h2 { font-size:12px; margin:0 0 6px; display:flex; gap:6px; align-items:center; flex-wrap:wrap; }
.col ul { list-style:none; margin:0; padding:0; display:flex; flex-direction:column; gap:6px; }
.col li { font-size:13px; overflow-wrap:anywhere; }
section { margin-top:16px; }
section > h2 { font-size:14px; margin:0 0 6px; }
pre { margin:6px 0; background:var(--code); border:1px solid var(--line); border-radius:6px; padding:8px;
  white-space:pre-wrap; overflow-wrap:anywhere; font:12.5px/1.5 ui-monospace, Menlo, monospace; }
.decide { display:flex; flex-direction:column; gap:8px; background:var(--you); border:1px solid var(--you-line);
  border-radius:8px; padding:10px; margin:0; }
.decide .btns { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
textarea { width:100%; min-height:58px; font:inherit; color:var(--fg); background:var(--panel);
  border:1px solid var(--line); border-radius:6px; padding:6px; }
.err { color:var(--bad); font-size:13px; }
.add { color:var(--ok); } .del { color:var(--bad); }
details { border-top:1px solid var(--line); padding:5px 0; }
details summary { cursor:pointer; font-size:13px; }
table { border-collapse:collapse; font-size:13px; } td { padding:1px 10px 1px 0; overflow-wrap:anywhere; }
.two { display:flex; flex-wrap:wrap; gap:16px; }
.two > div { flex:1 1 320px; min-width:0; }
"""

# 몇 초마다 다시 그린다 — 사유를 쓰는 중이거나 열어 본 기록이 있으면 건너뛴다
REFRESH = """<script>
setInterval(function () {
  var typing = Array.prototype.some.call(document.querySelectorAll('textarea'), function (t) {
    return t.value || t === document.activeElement; });
  if (!typing && !document.querySelector('details[open]')) location.reload();
}, REFRESH_MS);
</script>""".replace("REFRESH_MS", str(REFRESH_SECONDS * 1000))


def page(title: str, crumbs: str, body: str, script: str = REFRESH) -> str:
    """시안의 판 하나 — 흐름 화면은 몇 초마다 다시 그린다(``REFRESH``), 흐름의 초안 화면은 자기 것을 준다."""
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{escape(title)}</title><style>{STYLE}</style></head>"
        f"<body><main><div class='crumbs'>{crumbs}</div>"
        f"<div class='frame'>{body}</div></main>{script}</body></html>"
    )


def crumbs(lab: str, base: str, case: int | None = None) -> str:
    """`agent-board › <흐름> flow › #<n>` — agent-board 는 보드의 목록(base path 밖의 `/`)."""
    out = (
        "<a href='/'>agent-board</a> <span class='mute'>›</span> "
        f"<a href='{base}/'>{escape(lab)} flow</a>"
    )
    if case is not None:
        out += f" <span class='mute'>›</span> <span>#{case}</span>"
    return out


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


def column_head(col: dict) -> str:
    """단계 열의 머리 — 사람의 단계는 `you` 칩, 스크립트는 `script` 칩, 그 밖은 역할(흐리게)."""
    if col["human"]:
        mark = "<span class='chip'>you</span>"
    elif col["by"] == "script":
        mark = "<span class='chip script'>script</span>"
    else:
        mark = f"<span class='mute'>{escape(col['role'])}</span>"
    return f"<h2>{escape(col['name'])} {mark}</h2>"


def flow_page(s: dict, base: str, asking: bool = False, error: str = "") -> str:
    """흐름 화면. ``asking`` 이면 맨 아래에 Delete flow 의 확인 칸(이름을 적는다) — 쓰는 동안 다시 그리지 않는다."""
    run = "Running" if s["running"] else "Stopped"
    switch = "stop" if s["running"] else "start"
    you = " you" if s["needs_you"] else ""
    head = (
        f"<div class='bar'><h1>{escape(s['lab'])}</h1><span class='mute'>{escape(s['flow'])}</span>"
        f"<span class='chip {'run' if s['running'] else 'stop'}'>{run}</span>"
        f"<span class='chip{you}'>Needs you: {s['needs_you']}</span><span class='spacer'></span>"
        f"<form method='post' action='{base}/{switch}'><button>{switch.title()}</button></form>"
        f"</div><p class='sentence'>{escape(s['sentence'])}</p>"
    )
    cols = []
    for col in s["steps"]:
        items = "".join(
            f"<li><a href='{base}/case/{c['n']}'>#{c['n']} {escape(c['title'] or '(untitled)')}</a>"
            f" <span class='mute'>{age(c['since'])}</span></li>"
            for c in col["cases"]
        )
        # 사람이 할 일이 있을 때만 그 열을 노랗게
        lit = " you" if col["human"] and col["cases"] else ""
        cols.append(f"<div class='col{lit}'>{column_head(col)}<ul>{items}</ul></div>")
    foot = (
        f"<p class='mute' style='margin:10px 0 0'>Open cases {s['open']} of "
        f"{s['open_cases']} · Closed {s['closed']}</p>"
    )
    # Delete flow — 보드가 받는다(`POST /f/<이름>/delete`, 사람만): 멈추고·인스턴스를 끝내고·그 흐름의 방을 지우고·
    # 폴더를 flows/.trash/ 로. 시안처럼 화면 안에서 이름을 다시 적어 확인한다(브라우저 대화상자 없음)
    rooms_n = s.get("rooms")
    its = f"its {rooms_n} rooms" if rooms_n is not None else "its rooms"
    delete = (
        "<div class='decide'><span>Deleting stops the flow, removes "
        f"{its} and moves its folder (ledger and repository) to flows/.trash/. Type the flow's name "
        f"to confirm.</span><form class='btns' method='post' action='{base}/delete'>"
        f"<input name='name' placeholder='{escape(s['lab'])}' style='font:inherit;padding:3px 6px;"
        "border:1px solid var(--line);border-radius:6px;background:var(--panel);color:var(--fg)'>"
        f"<button>Delete flow</button><button formmethod='get' formaction='{base}/'>Cancel</button>"
        f"<span class='err'>{escape(error)}</span></form></div>"
        if asking
        else f"<a class='mute' href='{base}/?delete=1'>Delete flow…</a>"
    )
    foot += f"<section style='border-top:1px solid var(--line);padding-top:10px'>{delete}</section>"
    return page(
        f"{s['lab']} — {s['flow']}",
        crumbs(s["lab"], base),
        head + f"<div class='cols'>{''.join(cols)}</div>" + foot,
        "" if asking else REFRESH,
    )


def note_block(e: dict) -> str:
    chip = (
        "<span class='chip script'>script</span>"
        if e["kind"] == "script"
        else f"<span class='chip'>model · {escape(e['role'])}</span>"
    )
    return (
        f"<p style='margin:8px 0 0'>{chip} {escape(e['name'])}"
        f" <span class='mute'>{age(e['at'])} ago</span></p><pre>{escape(e['note'])}</pre>"
    )


def case_page(c: dict, base: str, lab: str, error: str = "", reason: str = "") -> str:
    n = c["n"]
    # 배정 글의 첫 줄(관점·구역이 있던 자리) — 전문은 `forge show` 에 있다
    first = c["assignment"].strip().splitlines()[0] if c["assignment"].strip() else ""
    head = (
        f"<div class='bar'><h1>#{n} {escape(c['title'] or '(untitled)')}</h1></div>"
        f"<p class='mute' style='margin:4px 0 0'>step: <b style='color:var(--fg)'>"
        f"{escape(c['state'])}</b>{' · ' + escape(first) if first else ''}</p>"
    )
    if c["commands"]:
        # 결정: 사유 칸 하나를 버튼들이 함께 쓴다. 무엇을 거절할지는 엔진이 정한다(글이 필요한데 비었으면 409)
        needs = list(
            dict.fromkeys(cmd["name"].title() for cmd in c["commands"] if cmd["file"])
        )
        textarea = (
            f"<textarea name='note' placeholder='Reason (needed for {' and '.join(needs)})'>"
            f"{escape(reason)}</textarea>"
            if needs
            else ""
        )
        buttons = "".join(
            f"<button formaction='{base}/case/{n}/{escape(cmd['name'])}'"
            + (f" name='to' value='{escape(cmd['to'])}'" if "to" in cmd else "")
            + f"{' class=primary' if cmd['name'] == 'accept' else ''}>"
            f"{escape(cmd['label'])}</button>"
            for cmd in c["commands"]
        )
        decision = (
            "<section><h2>Your decision</h2><form class='decide' method='post'>"
            f"{textarea}<div class='btns'>{buttons}"
            f"<span class='err'>{escape(error)}</span></div></form></section>"
        )
    elif c["state"] == "closed":
        decision = "<section><p class='mute'>This case is closed.</p></section>"
    else:
        decision = (
            "<section><p class='mute'>Not your turn — this case is at "
            f"<b>{escape(c['state'])}</b>.</p></section>"
        )
    if (
        error and not c["commands"]
    ):  # 결정 칸이 없는 상태에서 거절된 명령 — 그 문장을 따로 보인다
        decision += f"<p class='err'>{escape(error)}</p>"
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
        f"<p class='mute' style='margin:0'>{escape(c['branch'])} against {escape(c['base'])}</p>"
        f"<table>{''.join(rows)}</table><pre>{escape(c['diff'])}</pre>"
        if rows
        else f"<p class='mute'>No change on {escape(c['branch'])} yet.</p>"
    )
    nothing = "<p class='mute'>Nothing yet.</p>"
    history = "".join(
        f"<details><summary>{escape(e['name'])} — {escape(e['role'])} <span class='mute'>"
        f"({escape(e['from_state'])} → {escape(e['to_state'])}, {age(e['at'])} ago)</span>"
        f"</summary><pre>{escape(e['note'])}</pre></details>"
        for e in c["events"]
    )
    left = (
        f"<section><h2>Checked by script</h2>{script or nothing}</section>"
        f"<section><h2>Changes</h2>{changes}</section>"
    )
    right = f"<section><h2>Written by models</h2>{model or nothing}</section>"
    body = (
        head
        + decision
        + f"<div class='two'><div>{left}</div><div>{right}</div></div>"
        + f"<section><h2>History</h2>{history or nothing}</section>"
    )
    return page(f"#{n} {c['title']}", crumbs(lab, base, n), body)


def message_page(title: str, text: str, lab: str, base: str) -> str:
    return page(
        title,
        crumbs(lab, base),
        f"<div class='bar'><h1>{escape(title)}</h1></div><pre>{escape(text)}</pre>",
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
                self.send(403, message_page("Refused", why, inst.lab, inst.base))
            return why is not None

        def do_GET(self) -> None:
            if self.refused():
                return
            parts = urllib.parse.urlsplit(self.path)
            path, query = parts.path, urllib.parse.parse_qs(parts.query)
            m = re.fullmatch(r"/case/(\d+)", path)
            try:
                if path == "/":
                    asking = "delete" in query
                    state = (
                        {**inst.state(), "rooms": inst.room_count()}
                        if asking
                        else inst.state()
                    )
                    error = query.get("error", [""])[0]
                    self.send(200, flow_page(state, inst.base, asking, error))
                elif path == "/api/state":
                    self.send(200, json.dumps(inst.state()), "application/json")
                elif m:
                    view = inst.engine("view-case", case=int(m.group(1)))
                    self.send(200, case_page(view, inst.base, inst.lab))
                else:
                    self.send(404, message_page("Not found", path, inst.lab, inst.base))
            except EngineError as e:
                if path == "/api/state":  # 보드가 읽어 목록의 줄에 그 문장을 보인다
                    self.send(500, json.dumps({"error": str(e)}), "application/json")
                else:
                    page_ = message_page("Engine", str(e), inst.lab, inst.base)
                    self.send(404 if m else 500, page_)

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
                note = form.get("note", [""])[0]
                refused = inst.human(n, command, note, form.get("to", [""])[0])
                if refused is None:
                    self.see_other(f"{inst.base}/case/{n}")
                    return
                # 거절 — 건 화면을 그 문장과 쓰던 사유를 그대로 둔 채 다시 그린다(시안의 결정 칸 오류 줄)
                try:
                    view = inst.engine("view-case", case=n)
                    body = case_page(view, inst.base, inst.lab, refused, note)
                except EngineError:
                    body = message_page("Not done", refused, inst.lab, inst.base)
                self.send(409, body)
            else:
                self.send(404, message_page("Not found", path, inst.lab, inst.base))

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
