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

import hashlib
import json
import shutil
from pathlib import Path

import tomllib

TEMPLATES = Path(__file__).resolve().parent / "flows"
NEEDS_HUMAN = "needs-human"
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


def written(folder: Path, step: dict) -> bool:
    if step.get("written") != step_hash(step):
        return False
    flow = folder / "flow"
    if needs_role_text(step) and not (flow / "roles" / f"{step['role']}.md").is_file():
        return False
    if step.get("by") == "script" and not step.get("run"):
        return False  # 스크립트 판정은 스크립트가 있어야 한다
    return all((flow / s).is_file() for s in step_scripts(step))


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
        "settings": given.get("settings", ""),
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
