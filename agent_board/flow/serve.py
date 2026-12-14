"""serve — 흐름 인스턴스. 흐름 하나 = 프로세스 하나:
`python -m agent_board.flow serve <이름> --port N --board URL --base-path /f/<이름>` — 보드가 띄운다.

한 프로세스가 둘을 함께 돈다.
- 배차 바퀴(1분마다, Start·새 일·사람의 결정 때는 곧바로): 닫힌 건의 방을 지우고, 방이 일하는 중이면 기다리고,
  아니면 모델 단계의 차례인 가장 오래된 건(`flow todo` 의 첫 줄)의 방을 (없으면 만들어) 깨운다. 한 번에 방
  하나가 일한다. 바퀴마다 무엇을 했고 왜 멈춰 있는지 한 문장을 남긴다(메모리 안).
- HTTP(`--port`, 127.0.0.1): 흐름 화면 `/`, 건 화면 `/case/<n>`, `GET /api/state`, 새 일 `POST /task`,
  사람의 결정 `POST /case/<n>/send|accept|drop`, `POST /start`·`/stop`. 상태를 바꾸는 것은 POST 뿐이다.
  보드가 `/f/<이름>/…` 를 이리로 넘긴다(앞을 떼고) — 화면의 링크·폼 주소는 `--base-path` 를 단다.
- 뜨면 흐름 폴더에 `serve.json` `{pid, port}` 을 쓰고, 정상 종료(SIGTERM 포함) 때 지운다. 바퀴마다 자기
  `flow.json` 을 보고, 없으면(지워졌거나 .trash 로 옮겨졌다) 스스로 끝난다.

`state/started` 가 "배차를 도는가" 의 스위치다. 없으면(Stopped) 방을 깨우지 않는다 — 화면과 사람의 명령은 된다.
Stop 은 지금 하는 일도 멈춘다: 일하는 방의 턴을 멈춘다(방 화면의 ■ 와 같은 `POST /s/<id>/api/stop`).

화면의 값은 모두 엔진의 `flow view`·`flow view-case`(JSON)에서 오고, 사람의 명령은 `flow` 를 그대로 부른다
(`FLOW_STEP=human`) — 이 파일에는 판정 규칙이 없다. 그림은 `definition.picture` 하나(초안 화면과 같은 것).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
import tempfile
import threading
import time
import urllib.parse
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent_board.flow.definition import FLOW_FILE, HUMAN, picture
from agent_board.flow.dispatch import (
    WAKE,
    RoomError,
    board,
    command,
    flow_dir,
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
    def __init__(self, name: str, board_url: str, base: str) -> None:
        self.name, self.dir = name, flow_dir(name)
        self.board = board_url
        # 화면의 링크·폼 주소 앞에 붙는다("" 이면 `/` 기준)
        self.base = base.rstrip("/")
        self.sentence = "Starting"
        self.stop_note = ""  # Stop 이 지금 하던 일을 멈추지 못한 것 — 다음 Start 까지 한 문장에 남는다
        self.wake = threading.Event()
        # 요청 출처 규칙 — 보드와 같은 판정, 같은 설정(`AGENT_BOARD_ALLOWED_HOSTS`)
        self.allowed = allowed_hosts(
            names_from_env(os.environ.get(ALLOWED_HOSTS_ENV, ""))
        )

    # ── 엔진 ──
    def engine(self, *args: str, case: int | None = None) -> dict:
        out = command(self.name, *args, case=case)
        if out.returncode != 0:
            raise EngineError(out.stderr.strip().removeprefix("flow: "))
        return json.loads(out.stdout)

    def asking(self) -> dict[int, str]:
        """답을 기다리는 방(보드의 `awaiting_input`) — 건 번호 → 그 방의 글 id. 보드에 닿지 못하면 비어 있다."""
        try:
            here = rooms(self.board, self.name)
        except OSError:
            return {}
        return {r["case"]: r["post_id"] for r in here if r.get("awaiting_input")}

    def state(self) -> dict:
        """화면과 `/api/state` 가 함께 쓰는 값 — 엔진의 view 에 배차의 한 문장과, 답을 기다리는 방을 더한다.

        답을 기다리는 방의 건은 `need_you` 에 센다(모델 단계의 건이라 사람 단계의 건과 겹치지 않는다).
        ``waiting`` 은 건 번호(문자열) → 그 방의 글 id."""
        view = self.engine("view")
        open_cases = {c["n"] for col in view["steps"] for c in col["cases"]}
        waiting = {n: p for n, p in self.asking().items() if n in open_cases}
        return {
            **view,
            "need_you": view["need_you"] + len(waiting),
            "waiting": {str(n): p for n, p in waiting.items()},
            "sentence": self.sentence,
        }

    def human(self, *args: str, note: str = "", case: int | None = None) -> str | None:
        """사람의 명령 하나 — `FLOW_STEP=human flow <args…> [FILE]`. 글이 있으면 FILE 로 넘긴다. 거절이면 그 문장."""
        with tempfile.TemporaryDirectory() as tmp:
            extra = []
            if note.strip():
                (Path(tmp) / "note.md").write_text(note)
                extra.append(str(Path(tmp) / "note.md"))
            out = command(self.name, *args, *extra, step=HUMAN, case=case)
        self.wake.set()  # 건이 움직였다 — 바퀴가 곧바로 본다
        return (
            None if out.returncode == 0 else out.stderr.strip().removeprefix("flow: ")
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
            return len(rooms(self.board, self.name))
        except OSError:
            return None

    def stop_rooms(self, case: int | None = None) -> list[str]:
        """일하는 방의 턴을 멈춘다(방 화면의 ■ 와 같은 요청) — ``case`` 를 주면 그 건의 방만. 못 한 것의 문장들."""
        failed = []
        try:
            working = [
                r
                for r in rooms(self.board, self.name)
                if r["status"] == "working" and case in (None, r["case"])
            ]
        except OSError:
            return ["the board was not reachable to stop the rooms"]
        for r in working:
            try:
                board(
                    self.board, "POST", f"/s/{r['post_id']}/api/stop", {"scope": "main"}
                )
            except OSError as e:
                failed.append(f"could not stop the room #{r['case']} {r['step']}: {e}")
        return failed

    def stop(self) -> None:
        """배차를 끄고 지금 하던 일도 멈춘다 — 일하는 방의 턴을 멈춘다. 방·장부는 남는다."""
        self.switch(False)
        self.stop_note = "; ".join(self.stop_rooms())

    # ── 배차 바퀴 ──
    def lap(self) -> str:
        view = self.engine("view")
        if not view["running"]:
            return f"Stopped — {self.stop_note}" if self.stop_note else "Stopped"
        open_cases = {c["n"] for col in view["steps"] for c in col["cases"]}
        here = rooms(self.board, self.name)
        for r in here:
            if r["case"] not in open_cases:
                board(self.board, "DELETE", f"/api/posts/{r['post_id']}")
        here = [r for r in here if r["case"] in open_cases]
        # 답을 기다리는 방은 깨우지 않고, 그동안 다른 건도 진행하지 않는다 — 그 방의 status 가 무엇이든
        asking = [r for r in here if r.get("awaiting_input")]
        if asking:
            return f"Waiting for your answer: #{asking[0]['case']} {asking[0]['step']}"
        working = [r for r in here if r["status"] == "working"]
        if working:
            return f"A room is working: #{working[0]['case']} {working[0]['step']}"
        todo = command(self.name, "todo").stdout.splitlines()
        if not todo:
            if view["need_you"]:
                return f"Waiting for you: {view['need_you']} task(s)"
            return "Nothing to do — add a task"
        case, step, _line = todo[0].split(" ", 2)
        room = next(
            (r for r in here if str(r["case"]) == case and r["step"] == step), None
        )
        if room is None:
            try:
                post_id = new_room(self.board, self.name, step, int(case))
            except RoomError as e:
                return f"Could not create the room for #{case} {step}: {e}"
        elif room["status"] != "running":  # 내려가 있다 — 띄우고 다음 바퀴에 깨운다
            board(self.board, "POST", f"/api/posts/{room['post_id']}/open")
            return f"Opening the room for #{case} {step}"
        else:
            post_id = room["post_id"]
        board(
            self.board,
            "POST",
            f"/s/{post_id}/api/input",
            {"kind": "chat", "content": WAKE},
        )
        return f"Woke #{case} {step}"

    def loop(self) -> None:
        while True:
            if not (self.dir / FLOW_FILE).is_file():
                # 흐름이 지워졌다(Delete flow 가 .trash 로 옮겼거나 손으로 지웠다) — 인스턴스도 끝난다.
                # SIGTERM 과 같은 길(main 의 finally 가 serve.json 을 치운다)
                print(
                    f"{time.strftime('%m-%d %H:%M:%S')} {FLOW_FILE} is gone; ending",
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

# 승인된 시안(flow-prompt-only-prototype.html)의 생김새 — 흐린 바탕 위의 판(frame), 줄(bar), 칩(run·stop·you),
# 단계 열(사람 차례의 열은 노랗게), 결정 칸, 글 묶음(note). 밝은·어두운 테마 둘 다.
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
.btns { display:flex; flex-wrap:wrap; gap:8px; align-items:center; }
input[type=text] { font:inherit; color:var(--fg); background:var(--panel); border:1px solid var(--line);
  border-radius:6px; padding:3px 6px; }
.err { color:var(--bad); font-size:13px; }
.note { border-left:3px solid var(--line); padding:2px 0 2px 10px; margin:8px 0; }
.note b { font-size:13px; }
details { border-top:1px solid var(--line); padding:5px 0; }
details summary { cursor:pointer; font-size:13px; }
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


def crumbs(name: str, base: str, case: int | None = None) -> str:
    """`Board › <흐름> › Task <n>` — Board 는 보드의 목록(base path 밖의 `/`)."""
    out = f"<a href='/'>Board</a> › <a href='{base}/'>{escape(name)}</a>"
    if case is not None:
        out += f" › Task {case}"
    return out


def first(text: str, n: int) -> str:
    line = text.splitlines()[0] if text else ""
    return line[:n] + "…" if len(line) > n else line


def waiting_link(post_id: str | None) -> str:
    """답을 기다리는 방으로 가는 링크 — 흐름 화면의 건 옆과 건 화면. 방은 보드의 `/s/<글 id>/`."""
    if not post_id:
        return ""
    return (
        f" <a class='chip you' href='/s/{escape(post_id)}/'>waiting for your answer</a>"
    )


def flow_page(s: dict, base: str, asking: bool = False, error: str = "") -> str:
    """흐름 화면(시안의 flowscreen) — 머리줄, 새 일, 단계마다 열과 done 열, 단계와 프롬프트(읽기만), Delete flow.

    ``asking`` 이면 Delete 의 확인 칸(이름을 적는다) — 쓰는 동안 다시 그리지 않는다."""
    run = "Running" if s["running"] else "Stopped"
    switch = "stop" if s["running"] else "start"
    counts = f"{s['open']} open" + (
        f" · {s['need_you']} need you" if s["need_you"] else ""
    )
    head = (
        f"<div class='bar'><h1>{escape(s['name'])}</h1>"
        f"<span class='chip {'run' if s['running'] else 'stop'}'>{run}</span>"
        f"<form method='post' action='{base}/{switch}'><button>{switch.title()}</button></form>"
        f"<span class='spacer'></span><span class='mute'>{counts}</span></div>"
        # 바퀴의 한 문장 — 멈춰 있으면 칩과 같은 말이라 감춘다(멈춤 메모가 붙은 문장은 보인다)
        + (
            ""
            if s["sentence"] == "Stopped"
            else f"<p class='sentence mute'>{escape(s['sentence'])}</p>"
        )
    )
    stopped = (
        ""
        if s["running"]
        else "<span class='mute' style='font-size:13px'>The flow is stopped. Tasks wait until you press Start.</span>"
    )
    task = (
        f"<section><h2>New task</h2><form method='post' action='{base}/task'>"
        "<textarea name='task' placeholder='What should this flow do? The first step gets this text.'></textarea>"
        "<div class='btns' style='margin-top:6px'><button class='primary'>Add task</button>"
        f"{stopped}</div></form></section>"
    )

    def items(cases: list[dict]) -> str:
        return (
            "".join(
                f"<li><a href='{base}/case/{c['n']}'>#{c['n']} {escape(first(c['title'], 34))}</a>"
                + waiting_link(s["waiting"].get(str(c["n"])))
                + "</li>"
                for c in cases
            )
            or "<li class='mute'>—</li>"
        )

    cols = ""
    for st in s["steps"]:
        you = st["by"] == HUMAN
        mark = " <span class='chip you'>you</span>" if you else ""
        cols += (
            f"<div class='col{' you' if you else ''}'><h2>{escape(st['name'])}{mark}</h2>"
            f"<ul>{items(st['cases'])}</ul></div>"
        )
    cols += f"<div class='col'><h2>done</h2><ul>{items(s['done'])}</ul></div>"
    notes = "".join(
        f"<div class='note'><b>{i}. {escape(st['name'])}</b> <span class='mute'>"
        f"{'you' if st['by'] == HUMAN else escape(st['endpoint'] + ' · ' + st['model'])} · sends to "
        f"{escape(', '.join(st['to']) or 'the end')}</span>"
        + (f"<pre>{escape(st['prompt'])}</pre>" if st["prompt"] else "")
        + "</div>"
        for i, st in enumerate(s["steps"], 1)
    )
    steps = (
        "<section><details><summary>Steps and prompts</summary>"
        f"{picture(s['steps'])}{notes}"
        "<p class='mute' style='font-size:13px;margin:4px 0 0'>To change the steps, make a new flow.</p>"
        "</details></section>"
    )
    # Delete flow — 보드가 받는다(`POST /f/<이름>/delete`, 사람만): 멈추고·인스턴스를 끝내고·그 흐름의 방을 지우고·
    # 폴더를 flows/.trash/ 로. 시안처럼 화면 안에서 이름을 다시 적어 확인한다(브라우저 대화상자 없음)
    delete = (
        "<div class='decide'><span>Deleting stops the flow, removes its rooms and moves its folder to "
        "flows/.trash/. Type the flow's name to confirm.</span>"
        f"<form class='btns' method='post' action='{base}/delete'>"
        f"<input type='text' name='name' style='flex:1 1 160px' placeholder='{escape(s['name'])}'>"
        f"<button>Delete</button><button formmethod='get' formaction='{base}/'>Cancel</button></form>"
        f"<span class='err'>{escape(error)}</span></div>"
        if asking
        else f"<form method='get' action='{base}/'><input type='hidden' name='delete' value='1'>"
        "<button>Delete flow…</button></form>"
    )
    body = (
        head
        + task
        + f"<div class='cols'>{cols}</div>"
        + steps
        + f"<section style='border-top:1px solid var(--line);padding-top:10px'>{delete}</section>"
    )
    return page(s["name"], crumbs(s["name"], base), body, "" if asking else REFRESH)


def case_page(
    c: dict,
    base: str,
    name: str,
    error: str = "",
    reason: str = "",
    waiting: str | None = None,
) -> str:
    """건 화면(시안의 casescreen) — 일(본문), 사람의 결정(차례일 때), 지금까지 쓴 것(새것이 위).

    `Drop the task` 는 닫히지 않은 건이면 언제나 있다 — `flow drop` 은 어느 상태에서든 된다."""
    n, state = c["n"], c["state"]
    chip = "done" if c["closed"] else state
    head = (
        f"<div class='bar'><h1>Task {n}</h1><span class='chip{' you' if c['human'] else ''}'>"
        f"{escape(chip)}</span>{'' if c['closed'] else waiting_link(waiting)}</div>"
        f"<section><h2>Task</h2><pre>{escape(c['body'])}</pre></section>"
    )
    if c["closed"]:
        decision = "<section><p class='mute'>This task is done.</p></section>"
    else:
        buttons = ""
        if c["accept"]:
            buttons += f"<button class='primary' formaction='{base}/case/{n}/accept'>Accept</button>"
        buttons += "".join(
            f"<button formaction='{base}/case/{n}/send' name='to' value='{escape(to)}'>Send to {escape(to)}</button>"
            for to in c["sends"]
        )
        buttons += f"<button formaction='{base}/case/{n}/drop'>Drop the task</button>"
        why = (
            "Reason (needed for every button but Accept)"
            if c["human"]
            else "Reason (needed to drop the task)"
        )
        turn = (
            ""
            if c["human"]
            else f"<p class='mute' style='margin:0'>Not your turn — this task is at <b>{escape(state)}</b>.</p>"
        )
        decision = (
            f"<section><h2>Your decision</h2>{turn}<form class='decide' method='post'>"
            f"<textarea name='note' placeholder='{why}'>{escape(reason)}</textarea>"
            f"<div class='btns'>{buttons}</div><span class='err'>{escape(error)}</span></form></section>"
        )
    written = (
        "".join(
            f"<div class='note'><b>{escape(e['from_state'])}</b> <span class='mute'>→ {escape(e['to_state'])}</span>"
            f"<pre>{escape(e['note'])}</pre></div>"
            for e in reversed(c["events"])
        )
        or "<p class='mute'>Nothing yet.</p>"
    )
    body = head + decision + f"<section><h2>Written so far</h2>{written}</section>"
    return page(f"Task {n}", crumbs(name, base, n), body)


def message_page(title: str, text: str, name: str, base: str) -> str:
    return page(
        title,
        crumbs(name, base),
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
                self.send(403, message_page("Refused", why, inst.name, inst.base))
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
                    waiting = inst.asking().get(view["n"])
                    self.send(
                        200, case_page(view, inst.base, inst.name, waiting=waiting)
                    )
                else:
                    self.send(
                        404, message_page("Not found", path, inst.name, inst.base)
                    )
            except EngineError as e:
                if path == "/api/state":  # 보드가 읽어 목록의 줄에 그 문장을 보인다
                    self.send(500, json.dumps({"error": str(e)}), "application/json")
                else:
                    page_ = message_page("Engine", str(e), inst.name, inst.base)
                    self.send(404 if m else 500, page_)

        def do_POST(self) -> None:
            if self.refused():
                return
            path = urllib.parse.urlsplit(self.path).path
            size = int(self.headers.get("Content-Length") or 0)
            form = urllib.parse.parse_qs(self.rfile.read(size).decode())
            m = re.fullmatch(r"/case/(\d+)/(send|accept|drop)", path)
            if path == "/start":
                inst.switch(True)
                self.see_other(f"{inst.base}/")
            elif path == "/stop":
                inst.stop()
                self.see_other(f"{inst.base}/")
            elif path == "/task":  # 새 일 — 첫 단계의 차례가 된다(`flow new`)
                refused = inst.human("new", note=form.get("task", [""])[0])
                if refused is None:
                    self.see_other(f"{inst.base}/")
                else:
                    self.send(
                        409, message_page("Not added", refused, inst.name, inst.base)
                    )
            elif m:
                n, verb = int(m.group(1)), m.group(2)
                note = form.get("note", [""])[0]
                to = form.get("to", [""])[0]
                args = [verb, *([to] if verb == "send" and to else [])]
                # Accept 는 글을 받지 않고, 그 밖의 버튼은 사유가 글이 된다(화면의 칸 하나를 함께 쓴다)
                if verb == "accept":
                    refused = inst.human(*args, case=n)
                elif not note.strip():
                    refused = "Write a reason first."
                else:
                    refused = inst.human(*args, note=note, case=n)
                if refused is None:
                    if (
                        verb == "drop"
                    ):  # 닫힌 건의 방이 일하고 있으면 멈춘다(Stop 과 같은 요청)
                        inst.stop_rooms(n)
                    self.see_other(f"{inst.base}/")
                    return
                # 거절 — 건 화면을 그 문장과 쓰던 사유를 그대로 둔 채 다시 그린다
                try:
                    view = inst.engine("view-case", case=n)
                    waiting = inst.asking().get(n)
                    body = case_page(view, inst.base, inst.name, refused, note, waiting)
                except EngineError:
                    body = message_page("Not done", refused, inst.name, inst.base)
                self.send(409, body)
            else:
                self.send(404, message_page("Not found", path, inst.name, inst.base))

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
        print(f"{inst.name}: listening on http://127.0.0.1:{port}", flush=True)
        threading.Thread(target=inst.loop, daemon=True).start()
        server.serve_forever()
    finally:
        marker.unlink(missing_ok=True)
