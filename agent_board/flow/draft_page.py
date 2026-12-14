"""draft_page — 흐름의 초안 화면(`/draft/<방>/`)과 Create 확인 화면. 승인된 시안(flow-ui-prototype.html)의 `draftView()`·
`diagram()`·`confirmView()` 생김새를 서버에서 그린다(흐름 화면과 같은 판·스타일, `serve.page`).

초안의 입구(`python -m agent_board.flow draft <폴더> <동사>`, :func:`main`)도 여기 있다 — 화면이 초안 모듈을 쓰므로
초안 모듈이 화면을 부르면 순환이 된다. 보드가 `draft <폴더> page` 로 화면을 받는다. 화면의 고침은 `POST <base>/edit` 로 가고(보드가
`draft … edit` 로 넘긴다), 칸을 바꾸면 그 폼을 곧바로 보낸다(시안처럼 바꾸면 바로 다시 그린다 — Save 버튼은 없다).
"""

from __future__ import annotations

import json
import os
import sys
from html import escape
from pathlib import Path

from agent_board.flow.draft import (
    MODES,
    TEMPLATES,
    DraftError,
    check,
    edit,
    mode_of,
    needs_role_text,
    read_steps,
    start,
    step_scripts,
    written,
)
from agent_board.flow.serve import page
from agent_board.flow_env import DRAFT_ENV

MODE_TEXT = {
    "make": "A model makes something",
    "judge-model": "A model judges",
    "judge-script": "A script judges",
    "judge-human": "You judge",
}
INPUT = (
    "width:100%;font:inherit;padding:4px 6px;border:1px solid var(--line);"
    "border-radius:6px;background:var(--panel);color:var(--fg)"
)
SELECT = "font:inherit;padding:3px 6px"
# 칸을 바꾸면 그 폼을 곧바로 보낸다 — 시안의 change 처리와 같은 결과(바뀐 값으로 다시 그린 화면)
AUTO_SUBMIT = """<script>
document.querySelectorAll('form[data-auto]').forEach(function (f) {
  f.addEventListener('change', function () { f.submit(); });
});
</script>"""


def rooms_text(rooms: dict) -> str:
    """`omlx · Qwen4-35B (reviewer: Qwen3.6-35B)` — 기본 서버·모델과 역할별 덮어쓰기."""
    out = f"{rooms['endpoint']} · {rooms['model']}"
    roles = rooms.get("roles", {})
    if roles:
        over = ", ".join(
            f"{r}: {v.get('model', rooms['model'])}" for r, v in roles.items()
        )
        out += f" ({over})"
    return out


def origin(folder: Path, template: str, rel: str) -> str:
    """흐름 폴더의 파일 하나가 템플릿의 것과 글자까지 같은가 — `template`, 아니면 `written by the room`."""
    mine, theirs = folder / "flow" / rel, TEMPLATES / template / rel
    same = theirs.is_file() and mine.read_bytes() == theirs.read_bytes()
    return "template" if same else "written by the room"


def checked(folder: Path) -> dict:
    """검사가 남긴 것(`check.json`) — 아직 없으면 검사 전."""
    try:
        return json.loads((folder / "check.json").read_text())
    except (OSError, ValueError):
        return {"ok": False, "said": "Not checked yet"}


def diagram(steps: list[dict], sel: int, folder: Path) -> str:
    """단계를 왼쪽에서 오른쪽으로, 되돌림은 위의 점선 호 — 시안의 `diagram()` 그대로(그림은 steps.json 에서 자동)."""
    w, g, top, h, n = 118, 34, 74, 44, len(steps)
    width = n * (w + g) + g

    def x(i: int) -> int:
        return g + i * (w + g)

    out = (
        f"<svg viewBox='0 0 {width} 150' width='{width}' height='150' role='img' "
        "aria-label='Steps left to right; arcs above are returns to earlier steps' "
        "style='color:var(--fg);display:block'>"
        "<defs><marker id='ah' viewBox='0 0 8 8' refX='7' refY='4' markerWidth='7' markerHeight='7' "
        "orient='auto'><path d='M0 0L8 4L0 8z' fill='currentColor'/></marker>"
        "<marker id='ahb' viewBox='0 0 8 8' refX='7' refY='4' markerWidth='7' markerHeight='7' "
        "orient='auto'><path d='M0 0L8 4L0 8z' fill='var(--bad)'/></marker></defs>"
    )
    names = [s["name"] for s in steps]
    for i, s in enumerate(steps):
        if i < n - 1:
            out += (
                f"<line x1='{x(i) + w}' y1='{top + h // 2}' x2='{x(i + 1) - 2}' y2='{top + h // 2}' "
                "stroke='currentColor' stroke-width='1.3' marker-end='url(#ah)'/>"
            )
        for b in s.get("back", []):
            j = names.index(b) if b in names else -1
            if j < 0 or j >= i:
                continue
            x1, x2, lift = (
                x(i) + w // 2 - 10,
                x(j) + w // 2 + 10,
                min(64, 22 + (i - j) * 14),
            )
            out += (
                f"<path d='M{x1} {top} C{x1} {top - lift} {x2} {top - lift} {x2} {top - 3}' "
                "fill='none' stroke='var(--bad)' stroke-width='1.2' stroke-dasharray='4 3' "
                "marker-end='url(#ahb)'/>"
            )
    for i, s in enumerate(steps):
        on, mode = i == sel, mode_of(s)
        fill = "var(--you)" if mode == "judge-human" else "var(--card)"
        who = (
            "script"
            if mode == "judge-script"
            else "you"
            if mode == "judge-human"
            else s["role"]
        )
        mark = "" if written(folder, s) else " · not written"
        out += (
            f"<a href='?sel={i}'><g data-step='{i}' style='cursor:pointer'>"
            f"<rect x='{x(i)}' y='{top}' width='{w}' height='{h}' rx='7' fill='{fill}' "
            f"stroke='{'var(--accent)' if on else 'var(--line)'}' stroke-width='{2.5 if on else 1}'/>"
            f"<text x='{x(i) + w // 2}' y='{top + 19}' text-anchor='middle' font-size='13' "
            f"font-weight='600' fill='currentColor'>{escape(s['name'])}</text>"
            f"<text x='{x(i) + w // 2}' y='{top + 35}' text-anchor='middle' font-size='11' "
            f"fill='var(--mute)'>{escape(who)}{mark}</text></g></a>"
        )
    out += (
        f"<text x='{g}' y='142' font-size='11' fill='var(--mute)'>"
        "solid: next step · dashed: return</text></svg>"
    )
    return (
        "<div style='overflow-x:auto;border:1px solid var(--line);border-radius:8px;"
        f"margin-top:10px'>{out}</div>"
    )


def draft_view(folder: Path, given: dict) -> dict:
    """초안 화면 — 줄(이름·Draft·Create), 검사의 한 문장, 그림, 단계 다루기, 흐름 설정, 고른 단계의 패널.

    ``given``: `base`(이 화면의 길, 예 `/draft/<방>`), `sel`(고른 단계), `error`(거절된 고침의 문장), `open`."""
    d, base = read_steps(folder), given["base"]
    steps = d["steps"]
    sel = min(max(int(given.get("sel", 0)), 0), len(steps) - 1)
    s, got = steps[sel], checked(folder)
    if given.get("taken"):  # 그 이름의 흐름이 이미 있다(보드가 본다) — 검사보다 앞선다
        got = {"ok": False, "said": given["taken"]}
    act = f"{base}/edit"
    create = (
        f"<form method='get' action='{base}/create'><button class='primary'>Create</button></form>"
        if got["ok"]
        else "<button disabled>Create</button>"
    )
    said = (
        "Ready to create"
        if got["ok"]
        else f"<span class='err'>{escape(got['said'])}</span>"
    )
    body = (
        f"<div class='bar'><h1>{escape(d['name'])}</h1><span class='chip stop'>Draft</span>"
        f"<span class='spacer'></span>{create}</div><p class='sentence'>{said}</p>"
    )
    if given.get("error"):
        body += f"<p class='err' style='margin:4px 0 0'>{escape(given['error'])}</p>"
    body += diagram(steps, sel, folder)
    off = {"left": sel == 0, "right": sel == len(steps) - 1, "remove": len(steps) < 2}
    body += (
        f"<form method='post' action='{act}' class='btns' style='display:flex;flex-wrap:wrap;gap:8px;"
        f"margin-top:8px'><input type='hidden' name='sel' value='{sel}'>"
        "<button name='op' value='add'>+ Add step after</button>"
        f"<button name='op' value='left'{' disabled' if off['left'] else ''}>← Move</button>"
        f"<button name='op' value='right'{' disabled' if off['right'] else ''}>Move →</button>"
        f"<button name='op' value='remove'{' disabled' if off['remove'] else ''}>Remove</button></form>"
    )
    servers = given.get("servers", {})
    body += settings_panel(d, act, sel, given.get("open") == "settings", servers)
    body += step_panel(folder, d, s, sel, act, f"{base}/write", bool(given.get("sent")))
    return {
        "html": page(
            f"draft {d['name']}", crumbs(f"draft {d['name']}"), body, AUTO_SUBMIT
        )
    }


def crumbs(here: str) -> str:
    return f"<a href='/'>agent-board</a> <span class='mute'>›</span> <span>{escape(here)}</span>"


def settings_panel(
    d: dict, act: str, sel: int, opened: bool, given_servers: dict
) -> str:
    """흐름 설정 — 받을 주소, 기준 브랜치, 방, 열린 건 상한, 스크립트가 읽는 설정(TOML 글)."""

    def row(label: str, field: str) -> str:
        return f"<tr><td class='mute'>{label}</td><td>{field}</td></tr>"

    def text(name: str, val) -> str:
        return f"<input name='{name}' value='{escape(str(val))}' style='{INPUT}'>"

    return (
        f"<details style='margin-top:10px'{' open' if opened else ''}><summary>Flow settings</summary>"
        f"<form method='post' action='{act}' data-auto>"
        f"<input type='hidden' name='op' value='settings'><input type='hidden' name='sel' value='{sel}'>"
        "<table style='margin-top:6px'>"
        + row("Takes from (git address)", text("seed", d["seed"]))
        + row("Base branch", text("base", d["base"]))
        + rooms_rows(d, given_servers)
        + row("Open cases at most", text("open_cases", d["open_cases"]))
        + "</table><p class='mute' style='margin:8px 0 2px'>Settings the scripts read</p>"
        f"<textarea name='settings'>{escape(d['settings'])}</textarea></form></details>"
    )


def options(choices: list[str], current: str, blank: str = "") -> str:
    """select 의 선택지 — 지금 값이 목록에 없어도 보인다(설정이 바뀌었을 수 있다)."""
    seen = (
        ([""] if blank else [])
        + choices
        + ([current] if current and current not in choices else [])
    )
    return "".join(
        f"<option value='{escape(c)}'{' selected' if c == current else ''}>{escape(c or blank)}</option>"
        for c in seen
    )


def rooms_rows(d: dict, servers: dict) -> str:
    """방의 서버·모델·사고(기본)와 역할별 모델 덮어쓰기 — 보드가 준 서버·모델 목록(`servers`)에서 고른다."""
    rooms = d["rooms"]
    models = servers.get(rooms["endpoint"], [])
    default = (
        f"<select name='rooms_endpoint' style='{SELECT}'>{options(sorted(servers), rooms['endpoint'])}</select> "
        f"<select name='rooms_model' style='{SELECT}'>{options(models, rooms['model'])}</select> "
        f"<select name='rooms_thinking' style='{SELECT}'>{options(['on', 'off'], rooms['thinking'])}</select>"
    )
    out = f"<tr><td class='mute'>Rooms</td><td>{default}</td></tr>"
    roles = sorted({s["role"] for s in d["steps"] if needs_role_text(s)})
    for role in roles:
        mine = rooms.get("roles", {}).get(role, {}).get("model", "")
        out += (
            f"<tr><td class='mute'>Rooms · {escape(role)}</td><td><select name='role_model.{escape(role)}' "
            f"style='{SELECT}'>{options(models, mine, blank='(same as above)')}</select></td></tr>"
        )
    return out


def step_panel(
    folder: Path, d: dict, s: dict, sel: int, act: str, write: str, sent: bool
) -> str:
    """고른 단계 — 이름, 역할(모델 단계), 서술, 결과를 누가 정하는지, 되돌림의 갈 곳(판정)·상한에서 할 일(만들기)."""
    mode, steps = mode_of(s), d["steps"]
    left = (
        f"<form method='post' action='{act}' data-auto>"
        f"<input type='hidden' name='op' value='step'><input type='hidden' name='sel' value='{sel}'>"
        "<p class='mute' style='margin:0 0 2px'>Name</p>"
        f"<input name='name' value='{escape(s['name'])}' style='{INPUT}'>"
    )
    if mode in ("make", "judge-model"):
        left += (
            "<p class='mute' style='margin:8px 0 2px'>Room (role) — steps with the same role share one "
            f"room per case</p><input name='role' value='{escape(s['role'])}' style='{INPUT}'>"
        )
    left += (
        "<p class='mute' style='margin:8px 0 2px'>What this step does</p>"
        f"<textarea name='about'>{escape(s['about'])}</textarea>"
        "<p class='mute' style='margin:8px 0 2px'>Who decides the result</p>"
        f"<select name='mode' style='{SELECT}'>"
        + "".join(
            f"<option value='{k}'{' selected' if k == mode else ''}>{MODE_TEXT[k]}</option>"
            for k in MODES
        )
        + "</select>"
    )
    if s["kind"] == "judge":
        earlier = [t["name"] for t in steps[:sel] if t["kind"] == "make"]
        boxes = "".join(
            f"<label style='margin-right:12px'><input type='checkbox' name='back' value='{escape(b)}'"
            f"{' checked' if b in s['back'] else ''}> {escape(b)}</label>"
            for b in earlier
        )
        how = (
            "With more than one, each script names where its failure returns to."
            if mode == "judge-script"
            else "With more than one, whoever returns the case names the step."
        )
        left += (
            "<input type='hidden' name='has_back' value='1'>"
            "<p class='mute' style='margin:8px 0 2px'>A return may go to</p>"
            + (boxes or "<span class='mute'>no earlier step makes anything</span>")
            + f"<p class='mute' style='margin:4px 0 0;font-size:12px'>{how}</p>"
        )
    else:
        limit = d["table"].get("limits", {}).get("returns", 3)
        left += (
            f"<p class='mute' style='margin:8px 0 2px'>When it has been returned {limit} times</p>"
            f"<select name='over' style='{SELECT}'>"
            f"<option value='close'{' selected' if s['over'] == 'close' else ''}>Close the case</option>"
            f"<option value='needs-human'{' selected' if s['over'] != 'close' else ''}>Send it to you</option>"
            "</select>"
        )
    done = written(folder, s)
    # 만드는 방에게 보내는 보통의 요청 하나(사람만). 서술이 없으면 보낼 것이 없다 — 꺼 두고 까닭 한 문장.
    # 보낸 뒤의 문장은 그 응답의 쓰임새뿐(`?sent=1`) — 보냈다는 상태는 저장하지 않는다
    label = "Write again" if done else "Write prompt and script"
    if not s["about"].strip():
        note, button = (
            "Write what this step does first — the room writes from that text.",
            (f"<button class='primary' disabled>{label}</button>"),
        )
    else:
        note = (
            "Sent to the room — it records the step with forge draft-set when done. "
            "Reload this page to see it."
            if sent
            else "the flow-making room writes them from the text above"
        )
        button = (
            f"<form method='post' action='{write}' style='display:inline'>"
            f"<input type='hidden' name='sel' value='{sel}'><button class='primary'>{label}</button></form>"
        )
    left += (
        f"</form><div class='btns' style='margin-top:10px'>{button} <span class='mute' "
        f"style='font-size:12px'>{note}</span></div>"
    )
    right = ""
    if done:
        if needs_role_text(s):
            role = folder / "flow" / "roles" / f"{s['role']}.md"
            right += (
                f"<p class='mute' style='margin:0'>Prompt — flow/roles/{escape(s['role'])}.md</p>"
                f"<pre>{escape(role.read_text())}</pre>"
            )
        scripts = step_scripts(s)
        right += "<p class='mute' style='margin:6px 0 0'>Scripts</p>" + (
            "".join(script_details(folder, d["template"], f) for f in scripts)
            or "<p class='mute' style='margin:0'>None for this step.</p>"
        )
    else:
        right = (
            "<p class='mute' style='margin:0'>Nothing written for this step yet.</p>"
        )
    return (
        f"<section><h2>Step: {escape(s['name'])}</h2><div class='two'><div>{left}</div>"
        f"<div>{right}</div></div></section>"
    )


def script_details(folder: Path, template: str, rel: str, opened: bool = False) -> str:
    tag = origin(folder, template, rel)
    cls = " you" if tag != "template" else " script"
    return (
        f"<details{' open' if opened else ''}><summary>flow/{escape(rel)} "
        f"<span class='chip{cls}'>{tag}</span></summary>"
        f"<pre>{escape((folder / 'flow' / rel).read_text())}</pre></details>"
    )


def confirm_view(folder: Path, given: dict) -> dict:
    """Create 확인 화면 — 받을 주소, 기준 브랜치, 받아들일 때 도는 스크립트, 방, Stopped 로 생김, 그리고 파일.

    스크립트는 사람의 권한으로 돈다 — 방이 쓴 것(템플릿과 글자까지 같지 않은 것)은 펼쳐 둔다."""
    d, base = read_steps(folder), given["base"]
    human = d["steps"][-1]
    on_accept = ", ".join(step_scripts({"do": human.get("do", [])})) or "nothing"
    body = (
        f"<div class='bar'><h1>Create the flow {escape(d['name'])}?</h1></div>"
        "<section><table>"
        f"<tr><td class='mute'>Takes from</td><td>{escape(d['seed'])}</td></tr>"
        f"<tr><td class='mute'>Base branch</td><td>{escape(d['base'])}</td></tr>"
        f"<tr><td class='mute'>On Accept</td><td>{escape(on_accept)}</td></tr>"
        f"<tr><td class='mute'>Rooms</td><td>{escape(rooms_text(d['rooms']))}</td></tr>"
        "<tr><td class='mute'>Starts as</td><td>Stopped</td></tr></table></section>"
        "<section><h2>Files</h2><p class='mute' style='margin:0 0 4px'>Scripts run with your rights, "
        "outside any room. Read the ones the room wrote.</p>"
    )
    files = [
        ("lab.toml", "settings", folder / "lab.toml"),
        ("flow/flow.toml", "table", folder / "flow" / "flow.toml"),
    ]
    files += [
        (f"flow/roles/{f.name}", "role text", f)
        for f in sorted((folder / "flow" / "roles").glob("*.md"))
    ]
    for f in sorted((folder / "flow" / "scripts").iterdir()):
        if f.is_file():
            files.append(
                (
                    f"flow/scripts/{f.name}",
                    origin(folder, d["template"], f"scripts/{f.name}"),
                    f,
                )
            )
    for rel, tag, path in files:
        own = tag == "written by the room"
        cls = " you" if own else " script" if tag == "template" else ""
        body += (
            f"<details{' open' if own else ''}><summary>{escape(rel)} <span class='chip{cls}'>{tag}</span>"
            f"</summary><pre>{escape(path.read_text())}</pre></details>"
        )
    error = (
        f"<span class='err'>{escape(given['error'])}</span>"
        if given.get("error")
        else ""
    )
    body += (
        "</section><section><div class='decide'><form class='btns' method='post' "
        f"action='{base}/create'><button class='primary'>Create flow</button>"
        f"<button formmethod='get' formaction='/'>Cancel</button>{error}</form></div></section>"
    )
    return {
        "html": page(f"create {d['name']}", crumbs(f"create {d['name']}"), body, "")
    }


def request_text(folder: Path, given: dict) -> dict:
    """`Write prompt and script` 이 만드는 방에 보내는 보통의 요청 글 — 고른 단계(`sel`)의 서술·종류·역할·되돌림과
    그 종류가 요구하는 것. 서술이 빈 단계는 보낼 것이 없다."""
    d = read_steps(folder)
    steps = d["steps"]
    s = steps[min(max(int(given.get("sel", 0)), 0), len(steps) - 1)]
    if not s["about"].strip():
        raise DraftError(
            "Write what this step does first — the room writes from that text."
        )
    mode, name = mode_of(s), s["name"]
    lines = [
        f'Write the prompt and scripts for the step "{name}" of the flow draft in ./draft.',
        "Read MAKER.md first: it says what the draft folder holds, which files you may write,",
        "how a script is called, and how to record your work.",
        "",
        f"Step: {name}",
        f"What it does: {s['about'].strip()}",
        f"Who decides the result: {MODE_TEXT[mode]}",
    ]
    if mode in ("make", "judge-model"):
        lines.append(f"Room (role): {s['role']}")
    if s["kind"] == "judge":
        lines.append(f"A return may go to: {', '.join(s['back']) or 'nowhere'}")
    else:
        limit = d["table"].get("limits", {}).get("returns", 3)
        over = "close the case" if s["over"] == "close" else "send it to the person"
        lines.append(f"When it has been returned {limit} times: {over}")
    need = {
        "make": f"- draft/flow/roles/{s.get('role')}.md — how the room does this step and what it submits;\n"
        "  and, if a submission must pass a check first, scripts for `check`.",
        "judge-model": f"- draft/flow/roles/{s.get('role')}.md — what to read and when to accept or return.",
        "judge-script": "- executable scripts in draft/flow/scripts/ for `run`\n"
        "  (with more than one return destination, each entry names its `back`, and set `merge_back`).",
        "judge-human": "- scripts for `do` only if accepting must do something.",
    }[mode]
    lines += [
        "",
        "This step needs:",
        need,
        "",
        f"When the files are written, record them with: forge draft-set {name} FILE",
        "(FILE is a JSON file with this step's script keys — see MAKER.md). That marks the step",
        "written on the draft screen. Ask the person here if something is unclear.",
    ]
    return {"text": "\n".join(lines) + "\n", "step": name}


def draft_set(args: list[str]) -> None:
    """`forge draft-set <step> FILE` — 만드는 방이 단계를 쓴 뒤 그 단계의 스크립트 키(FILE, JSON)를 적고 "썼다" 를
    남기는 단 하나의 길. 초안 폴더는 보드가 방에 준 `FORGE_DRAFT`. 화면의 고침과 같은 함수(draft.edit, 잠금 하나)."""
    if len(args) != 2:
        sys.exit(
            "usage: forge draft-set STEP FILE   (FILE: JSON with the step's script keys, {} if none)"
        )
    folder = os.environ.get(DRAFT_ENV, "")
    if not folder or not (Path(folder) / "steps.json").is_file():
        print(f"forge: this room has no flow draft ({DRAFT_ENV})", file=sys.stderr)
        sys.exit(2)
    try:
        keys = json.loads(Path(args[1]).read_text())
    except (OSError, ValueError) as e:
        print(f"forge: {args[1]} is not a JSON file: {e}", file=sys.stderr)
        sys.exit(2)
    try:
        edit(Path(folder), {"op": "set-scripts", "step": args[0], "keys": keys})
    except DraftError as e:
        print(f"forge: {e}", file=sys.stderr)
        sys.exit(2)
    said = checked(Path(folder))["said"]
    print(f"step {args[0]} recorded as written; the draft check says: {said}")


def main(args: list[str]) -> None:
    """`python -m agent_board.flow draft <초안 폴더> <동사>` — 보드가 부른다(보드는 엔진 패키지를 import 하지 않는다).

    입력이 있는 동사는 표준 입력에서 JSON 을 읽는다. 결과는 표준 출력의 JSON, 못 하면 종료 코드 2 와 한 문장."""
    if len(args) != 2 or args[1] not in VERBS:
        sys.exit(
            f"usage: python -m agent_board.flow draft FOLDER {{{'|'.join(VERBS)}}}"
        )
    folder, verb = Path(args[0]), VERBS[args[1]]
    try:
        out = (
            verb(folder, json.load(sys.stdin))
            if args[1] in TAKES_INPUT
            else verb(folder)
        )
    except DraftError as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
    print(json.dumps(out))


VERBS = {
    "check": check,
    "start": start,
    "edit": edit,
    "page": draft_view,
    "request": request_text,
    "confirm": confirm_view,
}
TAKES_INPUT = {"start", "edit", "page", "confirm", "request"}
