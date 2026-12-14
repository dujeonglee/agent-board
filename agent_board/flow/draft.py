"""draft — 흐름의 초안(흐름을 만드는 방의 작업 폴더 `ws/<방>/draft/`). 흐름이 없어도 돈다(엔진 모듈과 달리 import 할 때
흐름을 읽지 않는다). 입구: `python -m agent_board.flow draft <초안 폴더> <동사>`.

초안은 실제 흐름과 같은 모양의 폴더다. 파일마다 쓰는 손은 하나다:
- `steps.json` — 단계(순서·종류·역할·서술·되돌림·상한·스크립트 키)와 흐름 설정. **화면만** 이 모듈의 `edit` 로 쓴다
  (파일 잠금 하나, 4b-2 의 `forge draft-set` 도 같은 함수).
- `lab.toml`, `flow/flow.toml`, `house-rules.md` — 누구도 손으로 쓰지 않는다. `generate` 가 `steps.json` 에서 만들어
  낸다(같은 입력이면 같은 출력).
- `flow/roles/*.md`, `flow/scripts/*` — 방의 것(4b-2). 4b-1 에서는 `from_template` 이 템플릿에서 복사한 것.
- `check.json` — `check` 의 결과(엔진이 만들어 낸 폴더를 흐름으로 읽는가 + 원본에 기준 브랜치가 있는가).

steps.json 의 단계는 flow.toml 의 단계 키 그대로(`name`·`kind`·`by`·`role`·`back`·`over`·스크립트 키·`labels`·
`merge_back`)에 서술 `about` 과 `written`(그 단계를 마지막으로 썼을 때의 서술·종류·역할의 해시)을 더한 것이다.
판정의 `back` 은 언제나 목록, 만들기의 `over` 는 언제나 값이다(표에 없던 기본값도 적어 둔다 — 화면이 그대로 그린다).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib

from agent_board.flow_env import name_problem, seed_git_env

TEMPLATES = Path(__file__).resolve().parent / "flows"
NEEDS_HUMAN = "needs-human"
SEED_TIMEOUT_S = 60  # 원본에 기준 브랜치가 있는지 볼 때의 시간 상한
HOUSE_RULES = "## House rules\n"  # 흐름의 집안 규칙 — 초안은 머리줄만(엔진의 role-text 가 이 파일을 읽는다)


# ── 쓰였다 — 서술·종류·역할이 방이 마지막으로 쓴 때와 같고 필요한 파일이 있다 ─────────────


def step_hash(step: dict) -> str:
    """그 단계를 "쓴" 것의 표 — 서술·종류·누가·역할. 이것이 바뀌면 다시 써야 한다."""
    key = json.dumps([step.get(k, "") for k in ("about", "kind", "by", "role")])
    return hashlib.sha256(key.encode()).hexdigest()[:16]


def needs_role_text(step: dict) -> bool:
    return step["kind"] == "make" or step.get("by") == "model"


def step_scripts(step: dict) -> list[str]:
    """그 단계가 가리키는 스크립트 경로들(`run`·`do` 의 `{ script, back }` 항목 포함)."""
    out = []
    for key in ("assign", "check", "nothing", "run", "do"):
        for x in step.get(key, []):
            out.append(x["script"] if isinstance(x, dict) else x)
    return out


def unwritten(folder: Path, step: dict) -> str | None:
    """그 단계가 쓰이지 않았으면 빠진 것 한 문장(쓰였으면 None) — "쓰였다" 의 판정은 이것 하나다.
    검사의 "no prompt or script yet" 과 `forge draft-set` 의 거절이 여기서 나온다."""
    name = step["name"]
    if step.get("written") != step_hash(step):
        return f"The step {name} has not been written since its text, kind or role last changed"
    if needs_role_text(step) and name_problem("role", step.get("role")):
        # 규칙 밖의 역할로는 파일을 찾지 않는다(흐름 폴더 밖을 가리킬 수 있다)
        return name_problem("role", step.get("role"))
    flow = folder / "flow"
    if needs_role_text(step) and not (flow / "roles" / f"{step['role']}.md").is_file():
        return f"The step {name} needs its prompt first: write draft/flow/roles/{step['role']}.md"
    if step.get("by") == "script" and not step.get("run"):
        return f"The step {name} needs at least one script in run"
    for s in step_scripts(step):
        if not (flow / s).is_file():
            return f"The step {name} names {s}, which is not in draft/flow"
    return None


def written(folder: Path, step: dict) -> bool:
    return unwritten(folder, step) is None


# ── 템플릿에서 ──────────────────────────────────────────────────────────


def from_template(folder: Path, template: str, given: dict) -> None:
    """템플릿 하나로 초안을 시작한다 — 역할 글·스크립트를 `flow/` 로 복사하고 steps.json 을 쓰고 만들어 낸다.

    ``given``: `name`, `seed`, `base`, `open_cases`, `rooms`(`endpoint`·`model`·`thinking`, `roles`).
    템플릿의 단계는 쓰인 것으로 시작한다(서술은 템플릿 표의 `about`)."""
    source = TEMPLATES / template
    table = tomllib.loads((source / "flow.toml").read_text())
    if (folder / "steps.json").exists():
        raise DraftError(f"{folder} already has a draft")
    (folder / "flow").mkdir(parents=True, exist_ok=True)
    for sub in ("roles", "scripts"):
        shutil.copytree(source / sub, folder / "flow" / sub, dirs_exist_ok=True)
    steps = []
    for i, s in enumerate(table["step"]):
        step = dict(s)
        step.setdefault("about", "")
        if step["kind"] == "make":
            step.setdefault("over", NEEDS_HUMAN)
        else:
            makes = [t["name"] for t in table["step"][:i] if t["kind"] == "make"]
            back = step.get("back", makes[-1:])
            step["back"] = [back] if isinstance(back, str) else list(back)
        step["written"] = step_hash(step)
        steps.append(step)
    draft = {
        "name": given["name"],
        "template": template,
        "seed": given["seed"],
        "base": given["base"],
        "open_cases": given.get("open_cases", 10),
        "rooms": given["rooms"],
        # 스크립트가 읽는 설정 — 템플릿이 자기 스크립트가 읽는 키의 예(`settings.toml`)를 준다. 엔진은 모른다
        "settings": given.get("settings", (source / "settings.toml").read_text()),
        "table": {k: v for k, v in table.items() if k != "step"},
        "steps": steps,
    }
    write_steps(folder, draft)
    generate(folder)


class DraftError(Exception):
    """초안을 다루지 못한다 — 문장이 까닭이다(영어)."""


def read_steps(folder: Path) -> dict:
    return json.loads((folder / "steps.json").read_text())


def write_steps(folder: Path, draft: dict) -> None:
    tmp = folder / "steps.json.tmp"
    tmp.write_text(json.dumps(draft, indent=1, ensure_ascii=False) + "\n")
    tmp.replace(folder / "steps.json")


# ── 만들어 내기 — steps.json → lab.toml, flow/flow.toml, house-rules.md ────────────────


def generate(folder: Path) -> None:
    """steps.json 에서 흐름의 파일을 만들어 낸다. 같은 steps.json 이면 같은 파일이다."""
    draft = read_steps(folder)
    (folder / "lab.toml").write_text(lab_toml(draft))
    (folder / "flow" / "flow.toml").write_text(flow_toml(draft))
    (folder / "house-rules.md").write_text(HOUSE_RULES)


def lab_toml(draft: dict) -> str:
    """엔진이 읽는 키(`flow`·`seed`·`base`·`open_cases`·`[rooms]`)와, 스크립트가 읽는 설정(사람이 쓴 TOML 글 그대로)."""
    head = {k: draft[k] for k in ("seed", "base", "open_cases")}
    lines = [f"flow = {value(draft['template'])}"] + [
        f"{key(k)} = {value(v)}" for k, v in head.items()
    ]
    text = "\n".join(lines) + "\n"
    if draft["settings"].strip():
        text += "\n" + draft["settings"].strip() + "\n"
    rooms = dict(draft["rooms"])
    roles = rooms.pop("roles", {})
    text += "\n" + tables({"rooms": {**rooms, **roles}})
    return text


def flow_toml(draft: dict) -> str:
    steps = []
    for s in draft["steps"]:
        step = {k: v for k, v in s.items() if k != "written"}
        steps.append(step)
    return tables(draft["table"]) + "".join(
        "\n[[step]]\n" + "".join(f"{key(k)} = {value(v)}\n" for k, v in s.items())
        for s in steps
    )


def key(k: str) -> str:
    bare = k and all(c.isalnum() and c.isascii() or c in "-_" for c in k)
    return k if bare else json.dumps(k, ensure_ascii=False)


def value(v) -> str:
    """TOML 값 하나(인라인) — 글·참거짓·수·목록·인라인 표."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return "[" + ", ".join(value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{key(k)} = {value(x)}" for k, x in v.items()) + " }"
    raise DraftError(f"cannot write {v!r} as TOML")


def tables(data: dict, prefix: str = "") -> str:
    """키·값을 먼저, 표(dict)는 그 뒤에 `[이름]` 으로 — 중첩은 점으로 이은 이름."""
    plain = {k: v for k, v in data.items() if not isinstance(v, dict)}
    out = "".join(f"{key(k)} = {value(v)}\n" for k, v in plain.items())
    if prefix and (plain or not data):
        out = f"[{prefix}]\n" + out
    for k, v in data.items():
        if isinstance(v, dict):
            name = f"{prefix}.{key(k)}" if prefix else key(k)
            out += ("\n" if out else "") + tables(v, name)
    return out


# ── 검사 — 따로 된 검증기는 없다: 엔진이 만들어 낸 폴더를 흐름으로 읽는가 + 원본에 기준 브랜치가 있는가 ──


def check(folder: Path) -> dict:
    """초안이 흐름이 될 수 있는가 → `{ok, said}` 를 `check.json` 에도 남긴다(초안 줄과 화면이 읽는다).

    차례: 모든 단계가 쓰였는가 → 엔진이 읽는가(엔진이 말한 문장 그대로) → 원본에 기준 브랜치가 있는가."""
    draft = read_steps(folder)
    names = name_problem("flow name", draft["name"])
    for s in draft["steps"]:
        names = names or name_problem("step name", s.get("name"))
        if needs_role_text(s):
            names = names or name_problem("role", s.get("role"))
    missing = [s["name"] for s in draft["steps"] if not written(folder, s)]
    if names:  # 이름이 먼저 — 폴더·파일 이름이 된다
        said = names
    elif missing:
        n = len(missing)
        said = f"{n} step{'s have' if n > 1 else ' has'} no prompt or script yet: {', '.join(missing)}"
    else:
        said = engine_says(folder) or seed_says(draft["seed"], draft["base"])
    result = {"ok": said is None, "said": said or "Ready to create"}
    (folder / "check.json").write_text(json.dumps(result) + "\n")
    return result


def engine_says(folder: Path) -> str | None:
    """엔진이 그 폴더를 흐름으로 읽게 한다(`forge status`) — 못 읽으면 엔진의 문장."""
    env = {
        **os.environ,
        "AGENT_BOARD_FLOWS": str(folder.parent),
        "FORGE_FLOW": folder.name,
        "FORGE_ROLE": "",
        "FORGE_CASE": "",
    }
    out = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", "status"],
        cwd=folder,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if out.returncode == 0:
        return None
    lines = [x for x in out.stderr.splitlines() if x.strip()]
    return (
        lines[-1].removeprefix("forge: ")
        if lines
        else "the engine could not read the draft"
    )


def seed_says(seed: str, base: str) -> str | None:
    """원본에 기준 브랜치가 있는가(`git ls-remote`) — Create 의 clone 과 같은 환경(`seed_git_env`), 60초 상한."""
    if not seed or not base:
        return "set the git address and the base branch in Flow settings"
    try:
        out = subprocess.run(
            [
                "git",
                "ls-remote",
                "--",
                seed,
                f"refs/heads/{base}",
            ],  # "-" 로 시작하는 주소가 옵션이 되지 않게
            env=seed_git_env(),
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=SEED_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"the seed {seed} did not answer within {SEED_TIMEOUT_S} s"
    if out.returncode != 0:
        lines = [x.strip() for x in out.stderr.splitlines() if x.strip()]
        return f"could not reach the seed {seed}: {lines[0] if lines else 'no message'}"
    if not out.stdout.strip():
        return f"the seed {seed} has no branch {base}"
    return None


# ── 고치기 — steps.json 을 쓰는 단 하나의 길(화면, 4b-2 의 forge draft-set). 파일 잠금 하나 ──────────

# 화면의 "Who decides the result" — 단계의 종류·누가
MODES = {
    "make": {"kind": "make"},
    "judge-model": {"kind": "judge", "by": "model"},
    "judge-script": {"kind": "judge", "by": "script"},
    "judge-human": {"kind": "judge", "by": "human"},
}
STEP_KEYS = ("assign", "check", "nothing", "run", "do", "labels", "merge_back")


def mode_of(step: dict) -> str:
    return "make" if step["kind"] == "make" else f"judge-{step['by']}"


def edit(folder: Path, op: dict) -> dict:
    """한 번의 고침 → 고친 뒤 고른 단계 `{sel}`. 잠그고, 고치고, 쓰고, 만들어 내고, 검사한다."""
    with open(folder / "steps.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        draft = read_steps(folder)
        sel = apply(draft, op, folder)
        write_steps(folder, draft)
        generate(folder)
    check(folder)
    return {"sel": sel}


def apply(draft: dict, op: dict, folder: Path) -> int:
    """``op`` 하나를 초안에 — 단계 더하기·옮기기·지우기·고치기, 흐름 설정. 고른 단계의 자리를 돌려준다.

    순서·되돌림·상한·흐름 설정은 "쓰였다" 를 건드리지 않는다(해시는 서술·종류·누가·역할만)."""
    steps, what = draft["steps"], op["op"]
    sel = min(max(int(op.get("sel", 0)), 0), len(steps) - 1)
    if what == "add":
        names = {s["name"] for s in steps}
        n = len(steps) + 1
        while f"step-{n}" in names:
            n += 1
        new = {"name": f"step-{n}", "kind": "make", "role": "worker", "about": ""}
        new.update(over=NEEDS_HUMAN, written="")
        steps.insert(sel + 1, new)
        return sel + 1
    if what in ("left", "right"):
        j = sel + (-1 if what == "left" else 1)
        if not 0 <= j < len(steps):
            return sel
        steps[sel], steps[j] = steps[j], steps[sel]
        keep_backs_earlier(steps)
        return j
    if what == "remove":
        if len(steps) < 2:
            raise DraftError("A flow needs at least one step")
        steps.pop(sel)
        keep_backs_earlier(steps)
        return max(0, sel - 1)
    if what == "step":
        edit_step(steps, sel, op)
        return sel
    if what == "set-scripts":
        return set_scripts(folder, steps, op["step"], op["keys"])
    if what == "settings":
        for k in ("seed", "base", "settings"):
            if k in op:
                draft[k] = op[k].strip() if k != "settings" else op[k]
        rooms = draft["rooms"]
        for k in ("endpoint", "model", "thinking"):  # 방의 기본 — 서버·모델·사고
            if op.get(f"rooms_{k}"):
                rooms[k] = op[f"rooms_{k}"]
        for k, v in op.items():  # 역할별 모델 덮어쓰기 — 비우면 기본을 쓴다
            if k.startswith("role_model."):
                role = k.removeprefix("role_model.")
                if v:
                    rooms.setdefault("roles", {})[role] = {"model": v}
                else:
                    rooms.get("roles", {}).pop(role, None)
        if "open_cases" in op:
            if not str(op["open_cases"]).isdigit() or int(op["open_cases"]) < 1:
                raise DraftError("Open cases at most is a whole number from 1")
            draft["open_cases"] = int(op["open_cases"])
        return sel
    raise DraftError(f"unknown edit {what!r}")


# 방이 `forge draft-set` 으로 적는 키 — 단계 종류마다. 되돌림이 갈 수 있는 곳은 사람이 고르고, 실패의 까닭마다
# (스크립트 하나·기준 브랜치와의 병합) 그 가운데 어디로 갈지는 방이 적는다(`run`·`do` 항목의 `back`, `merge_back`).
ROOM_KEYS = {
    "make": ("check", "nothing"),
    "judge-model": (),
    "judge-script": ("run", "merge_back"),
    "judge-human": ("do",),
}


def room_keys(steps: list[dict], step: dict) -> tuple[str, ...]:
    """그 단계에서 방이 적을 수 있는 키 — 첫 단계(만들기)는 `assign` 도."""
    keys = ROOM_KEYS[mode_of(step)]
    return ("assign", *keys) if step is steps[0] else keys


def is_executable(folder: Path, script: str) -> bool:
    """초안의 `flow/` 안에 있는 실행 파일인가 — 밖을 가리키는 경로(`../`)는 아니다."""
    flow = (folder / "flow").resolve()
    path = (flow / script).resolve()
    return path.is_relative_to(flow) and path.is_file() and os.access(path, os.X_OK)


def set_scripts(folder: Path, steps: list[dict], name: str, keys: dict) -> int:
    """방이 쓴 단계를 적는다(`forge draft-set`) — 그 단계의 스크립트 키를 ``keys`` 그대로로 바꾸고(없는 키는 뺀다)
    "쓰였다" 를 지금의 서술·종류·역할로 적는다. 스크립트가 하나도 필요 없는 단계도 빈 ``keys`` 로 이것을 부른다.

    사람의 것(이름·순서·서술·종류·역할·되돌림의 갈 곳·상한·버튼 글자·흐름 설정)은 받지 않는다."""
    names = [s["name"] for s in steps]
    if name not in names:
        raise DraftError(
            f"There is no step named {name}; the steps are: {', '.join(names)}"
        )
    sel = names.index(name)
    step = steps[sel]
    allowed = room_keys(steps, step)
    if not isinstance(keys, dict):
        raise DraftError("The file must hold a JSON object of script keys, e.g. {}")
    for k, v in keys.items():
        if k not in allowed:
            which = ", ".join(allowed) or "none — write {}"
            raise DraftError(f"The step {name} does not take {k!r}; it takes: {which}")
        if k == "merge_back":
            if v not in step.get("back", []):
                raise DraftError(
                    f"merge_back must be one of the step's returns: {', '.join(step.get('back', []))}"
                )
            continue
        entries = v if isinstance(v, list) else None
        if entries is None:
            raise DraftError(f"{k} must be a list of script paths")
        for x in entries:
            script, back = (
                (x.get("script"), x.get("back")) if isinstance(x, dict) else (x, None)
            )
            if isinstance(x, dict) and (
                k not in ("run", "do") or set(x) - {"script", "back"}
            ):
                raise DraftError(
                    f"{k} entries are script paths"
                    + (" or { script, back }" if k in ("run", "do") else "")
                )
            if not isinstance(script, str) or not is_executable(folder, script):
                raise DraftError(
                    f"{k} names {script!r}, which is not an executable file under draft/flow"
                )
            if back is not None and back not in step.get("back", []):
                raise DraftError(
                    f"{script}: back must be one of the step's returns: {', '.join(step.get('back', []))}"
                )
    for k in allowed:
        step.pop(k, None)
    step.update(keys)
    step["written"] = step_hash(step)
    why = unwritten(
        folder, step
    )  # 적은 뒤에도 쓰이지 않았으면 아무것도 바꾸지 않고 빠진 것을 말한다
    if why:
        raise DraftError(why)
    return sel


def keep_backs_earlier(steps: list[dict]) -> None:
    """되돌림은 앞의 만들기로만 — 순서가 바뀌거나 단계가 빠진 뒤 앞에 없는 갈 곳을 지운다."""
    for i, s in enumerate(steps):
        if s["kind"] == "judge":
            makes = {t["name"] for t in steps[:i] if t["kind"] == "make"}
            s["back"] = [b for b in s["back"] if b in makes]
            if s.get("merge_back") not in makes:
                s.pop("merge_back", None)


def edit_step(steps: list[dict], sel: int, op: dict) -> None:
    step = steps[sel]
    name = op.get("name", step["name"]).strip() or step["name"]
    for what, value in (("step name", name), ("role", op.get("role", "").strip())):
        if value and name_problem(what, value):
            raise DraftError(name_problem(what, value))
    if name != step["name"]:
        if name in {s["name"] for s in steps}:
            raise DraftError(f"There is already a step named {name}")
        rename(steps, step["name"], name)
    if "about" in op:
        step["about"] = op["about"]
    if "mode" in op and op["mode"] != mode_of(step):
        if op["mode"] not in MODES:
            raise DraftError(f"unknown mode {op['mode']!r}")
        for k in ("kind", "by", "back", "over", *STEP_KEYS):
            step.pop(
                k, None
            )  # 종류가 바뀌면 그 종류의 키는 새로 — 스크립트는 다시 써야 한다
        step.update(MODES[op["mode"]])
        if step["kind"] == "make":
            step["over"] = NEEDS_HUMAN
        else:
            step["back"] = []
    if step["kind"] == "make" or step.get("by") == "model":
        role = op.get("role", step.get("role", "")).strip()
        step["role"] = role or step.get("role") or "worker"
    else:
        step.pop("role", None)
    if step["kind"] == "make" and op.get("over") in ("close", NEEDS_HUMAN):
        step["over"] = op["over"]
    if step["kind"] == "judge" and "back" in op:
        makes = [t["name"] for t in steps[:sel] if t["kind"] == "make"]
        step["back"] = [b for b in makes if b in op["back"]]  # 표의 차례로


def rename(steps: list[dict], old: str, new: str) -> None:
    """단계 이름을 바꾸고, 그 이름을 가리키던 되돌림(`back`·`merge_back`·`run`·`do` 항목)도 함께."""
    for s in steps:
        if s["name"] == old:
            s["name"] = new
        if "back" in s:
            s["back"] = [new if b == old else b for b in s["back"]]
        if s.get("merge_back") == old:
            s["merge_back"] = new
        for key in ("run", "do"):
            for x in s.get(key, []):
                if isinstance(x, dict) and x.get("back") == old:
                    x["back"] = new


def start(folder: Path, given: dict) -> dict:
    """새 초안 — 입력의 `{template, name, seed, base, rooms}` 로 템플릿에서 시작하고 검사한다."""
    if not (TEMPLATES / given["template"] / "flow.toml").is_file():
        raise DraftError(f"there is no flow template named {given['template']!r}")
    folder.mkdir(parents=True, exist_ok=True)
    from_template(folder, given["template"], given)
    return check(folder)
