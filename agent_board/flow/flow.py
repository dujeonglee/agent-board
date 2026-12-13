"""flow — 흐름 표를 읽어 도는 엔진. 방·스크립트·사람이 장부와 말하는 유일한 길(`forge`)이다.

흐름 정의는 그 흐름의 폴더 `<뿌리>/<이름>/flow/flow.toml` 의 **단계의 한 줄**이다(`forge init` 이 이 패키지의
템플릿 `flows/<템플릿>/` 에서 한 번 복사하고, 그 뒤로는 흐름마다 고쳐 쓴다). 단계는 두 종류뿐이다:
만들기(`kind = "make"`, 한 역할이 무언가를 만들어 넘긴다)와 판정(`kind = "judge"`, 앞에서 만든 것을
받아들이거나 까닭과 함께 되돌린다 — `by` 가 model·script·human). 리포마다 다른 것(seed 저장소·소스
폴더·구역·CI 명령)은 흐름 데이터의 `<뿌리>/<이름>/lab.toml` 에 있다(뿌리는 `AGENT_BOARD_FLOWS`).

표에 적지 않고 엔진이 만들어 내는 것:
- 상태 = 단계 이름("그 단계의 차례"), 그리고 `needs-human`, `closed`. 첫 단계가 새 건의 상태다.
- 명령 = 단계 종류가 정하는 공통 이름: 만들기 `submit`·`nothing`·`escalate`, 판정 `accept`·`return`
  (사람은 `drop` 도). 사건 이름은 `"<상태> <명령>"`.
- 되돌림 = 판정의 `back`, 없으면 가장 가까운 앞의 만들기. 만들기 X 로의 되돌림(사람의 것은 빼고)이
  `returns` 번째면 X 의 `over`(`"close"` 또는 기본 `needs-human`)로 간다.

한 규칙: 건(case)의 상태는 장부(`ledger.py`)에만 있고, 사건을 적을 때만 바뀐다. 방은 건 하나에
속한다. 건 번호는 인자가 아니다.

흐름 이름·역할·건 번호는 환경 값(`FORGE_FLOW`·`FORGE_ROLE`·`FORGE_CASE`)에서만 읽는다 — 보드가 흐름의
방을 띄울 때 넣고, 사람은 명령줄에서 직접 준다.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib

from agent_board.flow.ledger import CLOSED, Ledger, Moved
from agent_board.flow_env import CASE_ENV, FLOW_ENV, FLOWS_ENV, ROLE_ENV

NEEDS_HUMAN = "needs-human"
HUMAN = "human"  # 사람 판정의 `by` 이자 사람의 역할 이름(FORGE_ROLE=human)
SCRIPT = "script"  # 스크립트 판정의 `by` 이자 그 사건에 남는 역할


def die(msg: str) -> None:
    print(f"forge: {msg}", file=sys.stderr)
    sys.exit(2)


if not os.environ.get(FLOWS_ENV):
    die(f"{FLOWS_ENV} is not set (the folder that holds the flows' data)")
FLOWS_ROOT = Path(os.environ[FLOWS_ENV])
LAB_NAME = os.environ.get(FLOW_ENV, "")
LAB_DIR = FLOWS_ROOT / LAB_NAME
if not LAB_NAME or not (LAB_DIR / "lab.toml").is_file():
    die(f"no flow named {LAB_NAME!r} ({FLOW_ENV}); flows are in {FLOWS_ROOT}")
LAB = tomllib.loads((LAB_DIR / "lab.toml").read_text())
if (
    "port" in LAB or "board" in LAB
):  # 흐름 인스턴스의 포트·보드 주소는 보드가 띄울 때 준다
    die(
        f"{LAB_DIR / 'lab.toml'}: `port` and `board` are given by the board now; "
        "remove them from lab.toml"
    )
if "base" not in LAB:  # 원본의 기준 브랜치 — 조용히 "main" 으로 가지 않는다
    die(
        f"{LAB_DIR / 'lab.toml'}: set `base` to the seed's branch this flow starts from "
        'and sends its changes to, e.g. base = "main"'
    )
BASE = LAB["base"]
# 이 흐름이 도는 정의(flow.toml, roles/, scripts/) — 흐름마다 고쳐 쓸 수 있게 흐름의 폴더에 있다.
# `forge init` 이 패키지의 템플릿(lab.toml 의 `flow`)에서 한 번만 복사한다. 엔진은 여기서만 읽는다.
FLOW_DIR = LAB_DIR / "flow"
TEMPLATE = Path(__file__).resolve().parent / "flows" / LAB["flow"]
if not (FLOW_DIR / "flow.toml").is_file():
    if sys.argv[1:2] != ["init"]:
        die(
            f"the flow {LAB_NAME!r} has no definition at {FLOW_DIR} yet; run: forge init"
        )
    if not (TEMPLATE / "flow.toml").is_file():
        die(f"there is no flow template named {LAB['flow']!r} (lab.toml `flow`)")
    shutil.copytree(TEMPLATE, FLOW_DIR)
FLOW = tomllib.loads((FLOW_DIR / "flow.toml").read_text())
STEPS = FLOW["step"]
STEP = {s["name"]: s for s in STEPS}
LIMITS = FLOW["limits"]
REPO = LAB_DIR / "repo.git"  # 실험실의 코드 저장소(bare). 방은 이것을 복제한다
SCRIPT_TIMEOUT_S = 300  # 흐름의 스크립트 하나의 시간 상한 — 넘으면 실패
SCRIPT_SAID_MAX = (
    4000  # `do` 스크립트의 표준 출력 중 받아들임 사건의 글에 붙이는 최대 글자 수
)
WORK = LAB_DIR / "work"  # 엔진 소유의 작업 복제본 — 스크립트 판정이 쓴다


def branch_of(n: int) -> str:
    return FLOW["branch"].format(n=n)


def body_of(path: str) -> str:
    text = Path(path).read_text().strip()
    if not text:
        die(f"{path} is empty")
    return text


def git_repo(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", str(REPO), *args], capture_output=True, text=True, check=False
    )


def changed_in_repo(branch: str) -> list[str]:
    """기준 브랜치에서 갈라진 뒤 ``branch`` 가 바꾼 파일들(실험실 저장소에서)."""
    return git_repo(
        "diff", "--name-only", f"{BASE}...refs/heads/{branch}"
    ).stdout.split()


def merges_cleanly(branch: str) -> subprocess.CompletedProcess:
    """``branch`` 를 기준 브랜치에 합친 트리 — 충돌이면 종료 코드가 0 이 아니다."""
    return git_repo(
        "merge-tree", "--write-tree", "--name-only", BASE, f"refs/heads/{branch}"
    )


# ── 배정 — 관점과 구역은 건을 만들 때 정해 건에 적는다 ──────────────────


def area_text(area: str) -> str:
    src = LAB["source"]
    if area == ".":
        return f"files directly in `{src}/` (not its sub-directories)"
    return f"`{src}/{area}/`"


def in_area(path: str, area: str) -> bool:
    parts = Path(path).parts
    if len(parts) < 2 or parts[0] != LAB["source"]:
        return False
    return len(parts) == 2 if area == "." else parts[1] == area


# ── 검사 — 만들기의 `check`(submit 때)·`nothing` 이 이름으로 부른다.
#    받지 않을 까닭을 돌려준다(없으면 None) ─────────────────────────────


def _check_files_in_area(ctx: dict) -> str | None:
    """ "없다" 에는 본 것을 적는다 — 적힌 파일이 구역 안에 실제로 있어야 받는다."""
    src, ext, want = LAB["source"], LAB["ext"], LIMITS["pass_files"]
    area = ctx["case"]["area"]
    read = {
        p
        for p in re.findall(rf"{re.escape(src)}/[\w./-]+{re.escape(ext)}", ctx["note"])
        if in_area(p, area) and (Path.cwd() / "repo" / p).is_file()
    }
    if len(read) >= want:
        return None
    return (
        f"saying there is nothing needs at least {want} existing files of this cycle's area "
        f"({area_text(area)}) as full paths like {src}/…/name{ext}, each with why it holds "
        f"nothing; the note names {len(read)}. Read the area, then submit or say nothing."
    )


def _check_branch_pushed(ctx: dict) -> str | None:
    branch = branch_of(ctx["n"])
    if git_repo("rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode == 0:
        return None
    return f"{branch} is not in the lab repository yet — push it first: git push -u origin {branch}"


def _check_tests_only(ctx: dict) -> str | None:
    """브랜치는 테스트만 더하거나 고친다 — 소스를 바꾸면 받지 않는다."""
    branch, test_dir = branch_of(ctx["n"]), LAB["ci"]["test_dir"]
    files = changed_in_repo(branch)
    if not files:
        return f"{branch} changes nothing"
    others = [f for f in files if not f.startswith(f"{test_dir}/")]
    if others:
        return (
            f"{branch} may change only files under {test_dir}/; "
            f"it also changes: {', '.join(others[:10])}"
        )
    return None


def _check_broken_pushed(ctx: dict) -> str | None:
    """망가뜨리기 브랜치(표의 `broken`): 있고, 소스만 바꾸고, 기준 브랜치에 얹힌다."""
    broken, src = FLOW["broken"].format(n=ctx["n"]), LAB["source"]
    if git_repo("rev-parse", "--verify", "-q", f"refs/heads/{broken}").returncode != 0:
        return (
            f"{broken} is not in the lab repository yet — "
            f"push the breaking change first: git push -u origin {broken}"
        )
    files = changed_in_repo(broken)
    if not files:
        return f"{broken} changes nothing — it must break the behaviour in {src}/"
    others = [f for f in files if not f.startswith(f"{src}/")]
    if others:
        return (
            f"{broken} may change only files under {src}/ (never tests); "
            f"it also changes: {', '.join(others[:10])}"
        )
    if merges_cleanly(broken).returncode != 0:
        return f"{broken} does not apply cleanly on {BASE} — rebase it onto {BASE} and push again"
    return None


CHECKS = {
    "files_in_area": _check_files_in_area,
    "branch_pushed": _check_branch_pushed,
    "tests_only": _check_tests_only,
    "broken_pushed": _check_broken_pushed,
}


# ── 스크립트 판정의 검사 — `run` 이 이름으로 부른다. 결과 줄 (이름, 통과, 마지막 줄) 들 ──


def _step(
    name: str, cmd: list[str], cwd: Path, env: dict, log: Path
) -> tuple[str, bool, str]:
    try:
        out = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=2400,
            check=False,
        )
        text, ok = out.stdout + out.stderr, out.returncode == 0
    except subprocess.TimeoutExpired:
        text, ok = "timed out after 40 minutes", False
    with log.open("a") as f:
        f.write(f"\n===== {name}: {' '.join(cmd)}\n{text}")
    lines = [x for x in text.strip().splitlines() if x.strip()]
    # pytest 는 요약 줄 뒤에 경고를 더 찍는다 — 요약 줄이 있으면 그것을 고른다
    summary = [x for x in lines if re.search(r"\d+ (passed|failed|error)", x)]
    return name, ok, ((summary or lines or [""])[-1])[:200]


def _cmd(words: list[str]) -> list[str]:
    return [w.replace("{python}", LAB["python"]) for w in words]


def _changed_tests(run: dict) -> list[str]:
    ci = LAB["ci"]
    changed = run["git"](
        "diff",
        "--name-only",
        "--diff-filter=AM",
        f"origin/{BASE}...HEAD",
        "--",
        ci["test_dir"],
    ).stdout.split()
    return [
        t
        for t in changed
        if Path(t).name.startswith("test_")
        and t.endswith(LAB["ext"])
        and not t.startswith(tuple(ci["test_skip"]))
    ]


def _tests_on_base(run: dict, tests: list[str], label: str, patch: str = "") -> tuple:
    """``tests`` 를 기준 브랜치의 소스(``patch`` 가 있으면 그것을 얹은)에서 돌린다 → (통과, 마지막 줄).

    패치가 얹히지 않으면 통과 자리에 None."""
    git, src = run["git"], LAB["source"]
    git("checkout", "-q", f"origin/{BASE}", "--", src)
    try:
        if patch:
            applied = subprocess.run(
                ["git", "-C", str(run["repo"]), "apply", "-"],
                input=patch,
                capture_output=True,
                text=True,
                check=False,
            )
            if applied.returncode != 0:
                return None, applied.stderr.strip()
        cmd = [*_cmd(LAB["ci"]["test_cmd"]), *tests]
        _n, passed, last = _step(label, cmd, run["repo"], run["env"], run["log"])
    finally:
        git("reset", "-q", "--hard", "HEAD")
        git("clean", "-qfd")
    return passed, last


def _run_ci_steps(run: dict) -> list[tuple[str, bool, str]]:
    """실험실의 CI 단계(`lab.toml` [ci]) — 첫 실패에서 멈추고, 뒤 단계는 돌리지 않았다고 남긴다."""
    changed = run["git"]("diff", "--name-only", f"origin/{BASE}...HEAD").stdout.split()
    steps = [
        s
        for s in LAB["ci"]["step"]
        if "when" not in s or any(c.startswith(tuple(s["when"])) for c in changed)
    ]
    results: list[tuple[str, bool, str]] = []
    for s in steps:
        extra = {k: os.path.expanduser(v) for k, v in s.get("env", {}).items()}
        env = {**run["env"], **extra}
        results.append(_step(s["name"], _cmd(s["cmd"]), run["repo"], env, run["log"]))
        if not results[-1][1]:
            break
    return results + [(s["name"], False, "not run") for s in steps[len(results) :]]


def _run_fails_without_fix(run: dict) -> list[tuple[str, bool, str]]:
    """버그 수정의 테스트는 수정 없이는 실패해야 한다 — 패치의 테스트를 기준 브랜치의 코드에 올려 돌린다.

    동작을 바꾸지 않는 관점(`keeps_behaviour`)은 뺀다. 모델에게 맡기면 형식만 지킨다."""
    if FLOW["assign"]["lens"][run["case"]["lens"]].get("keeps_behaviour"):
        return []
    name, src = "tests fail without the fix", LAB["source"]
    tests = _changed_tests(run)
    if not tests:
        why = f"the patch adds or changes no test — a bug fix needs one that fails on {BASE}"
        return [(name, False, why)]
    passed, last = _tests_on_base(run, tests, f"{name} (patch tests on {BASE}'s {src})")
    if passed:
        why = f"every test in {' '.join(tests)} passes on {BASE} — none shows the bug"
        return [(name, False, why)]
    return [(name, True, f"on {BASE}: {last}")]


def _run_fails_when_broken(run: dict) -> list[tuple[str, bool, str]]:
    """새 테스트는 기준 브랜치의 코드에서 통과하고, 망가뜨리기 브랜치(표의 `broken`)를 얹으면 실패해야 한다."""
    name, src = f"tests pass on {BASE} and fail when broken", LAB["source"]
    tests = _changed_tests(run)
    if not tests:
        return [(name, False, "the branch adds or changes no test")]
    passed, last = _tests_on_base(run, tests, f"{name} (new tests on {BASE}'s {src})")
    if not passed:
        return [(name, False, f"the new tests fail on {BASE}'s code: {last}")]
    broken = FLOW["broken"].format(n=run["case"]["n"])
    diff = run["git"](
        "diff", f"origin/{BASE}...origin/{broken}", "--", src, check=False
    )
    if diff.returncode != 0 or not diff.stdout:
        return [(name, False, f"the breaking change {broken} is missing")]
    passed, last = _tests_on_base(run, tests, f"{name} (with {broken})", diff.stdout)
    if passed is None:
        return [
            (
                name,
                False,
                f"the breaking change {broken} no longer applies on {BASE}: {last}",
            )
        ]
    if passed:
        why = f"every test in {' '.join(tests)} passes with {broken} — none guards it"
        return [(name, False, why)]
    return [(name, True, f"with {broken}: {last}")]


SCRIPT_CHECKS = {
    "ci_steps": _run_ci_steps,
    "fails_without_fix": _run_fails_without_fix,
    "fails_when_broken": _run_fails_when_broken,
}


# ── 표를 읽을 때 한 번 보는 것 ───────────────────────────────────────────


def is_script(script: str) -> bool:
    """흐름 폴더 기준의 경로가 실행할 수 있는 파일인가 — `start`·`do` 의 항목."""
    path = FLOW_DIR / script
    return path.is_file() and os.access(path, os.X_OK)


def _check_table() -> None:
    def bad(step: dict, what: str) -> None:
        die(f"{FLOW_DIR / 'flow.toml'}: step '{step.get('name', '?')}': {what}")

    seen: set[str] = set()
    for i, s in enumerate(STEPS):
        if s["name"] in seen or s["name"] in (NEEDS_HUMAN, CLOSED):
            bad(s, "the name is used twice or is reserved")
        seen.add(s["name"])
        if s.get("kind") not in ("make", "judge"):
            bad(s, f"kind must be make or judge, not {s.get('kind')!r}")
        if i == 0 and s["kind"] != "make":  # 그래서 모든 판정 앞에는 만들기가 있다
            bad(s, "the first step must be a make step")
        makes_before = [t["name"] for t in STEPS[:i] if t["kind"] == "make"]
        if s["kind"] == "judge":
            if s.get("by") not in ("model", SCRIPT, HUMAN):
                bad(s, f"by must be model, script or human, not {s.get('by')!r}")
            if "back" in s and s["back"] not in makes_before:
                bad(s, f"back = {s['back']!r} is not a make step before it")
        in_room = s["kind"] == "make" or s["by"] == "model"
        if in_room and not (FLOW_DIR / "roles" / f"{s.get('role')}.md").is_file():
            bad(s, f"the role text roles/{s.get('role')}.md does not exist")
        if s.get("over", NEEDS_HUMAN) not in ("close", NEEDS_HUMAN):
            bad(s, f"over must be close or needs-human, not {s['over']!r}")
        for key, names in (
            ("check", CHECKS),
            ("nothing", CHECKS),
            ("run", SCRIPT_CHECKS),
        ):
            for x in s.get(key, []):
                if x not in names:
                    bad(s, f"{key} names {x!r}, which the engine does not have")
        for x in s.get("do", []):  # 받아들일 때 도는 이 흐름의 스크립트
            if not is_script(x):
                bad(s, f"do names {x!r}, which is not an executable file in {FLOW_DIR}")
        # 판정의 버튼 글자(흐름을 정의하는 사람이 쓴다) — 그 판정의 명령에만
        if s["kind"] == "judge":
            commands = ["accept", "return"] + (["drop"] if s["by"] == HUMAN else [])
            for name, label in s.get("labels", {}).items():
                if name not in commands or not isinstance(label, str):
                    bad(
                        s, f"labels names {name!r}, which is not a command of this step"
                    )
    last = STEPS[-1]
    if last["kind"] != "judge" or last["by"] != HUMAN:
        bad(last, "the last step must be a human judge step")
    for script in FLOW.get("start", []):
        if not is_script(script):
            die(
                f"{FLOW_DIR / 'flow.toml'}: start names {script!r}, "
                f"which is not an executable file in {FLOW_DIR}"
            )


_check_table()
ROLES = {s["role"] for s in STEPS if "role" in s} | {HUMAN}


# 방이 도는 역할 — 만들기와 모델 판정
# 방이 도는 역할 — 만들기와 모델 판정의 역할
ROOMED = sorted({s["role"] for s in STEPS if s["kind"] == "make" or s["by"] == "model"})
ROOM_KEYS = ("endpoint", "model", "thinking")


def room_settings(role: str) -> dict:
    """그 역할의 방이 쓸 서버·모델·사고 — 역할의 값(`[rooms.<role>]`), 없으면 기본(`[rooms]`)."""
    rooms = LAB.get("rooms", {})
    return {k: rooms.get(role, {}).get(k, rooms.get(k)) for k in ROOM_KEYS}


def _check_rooms() -> None:
    """실험실의 방 설정을 읽을 때 한 번 본다: `[rooms.<이름>]` 이 이 흐름에서 방이 도는 역할인가,
    역할마다 서버·모델·사고가 다 정해지는가. 무엇을 올릴지는 lab.toml 을 쓰는 사람의 선택이다."""
    where, rooms = LAB_DIR / "lab.toml", LAB.get("rooms", {})
    for name, value in rooms.items():
        if isinstance(value, dict) and name not in ROOMED:
            die(
                f"{where}: [rooms.{name}] is not a role with rooms in the flow "
                f"{LAB['flow']}; those are: {', '.join(ROOMED)}"
            )
    for role in ROOMED:
        got = room_settings(role)
        missing = [k for k in ROOM_KEYS if not got[k]]
        if missing:
            die(
                f"{where}: the {role} rooms have no {', '.join(missing)} "
                f"(set it under [rooms] or [rooms.{role}])"
            )


_check_rooms()
ROLE = os.environ.get(ROLE_ENV, "")
if ROLE and ROLE not in ROLES:
    die(f"unknown role {ROLE!r}; expected one of {', '.join(sorted(ROLES))}")
_case = os.environ.get(CASE_ENV, "")
if _case and not _case.isdigit():
    die(f"the case number ({CASE_ENV}) is not a number: {_case!r}")
CASE = int(_case) if _case else None
LEDGER = Ledger(LAB_DIR / "state" / "ledger.db")


# ── 표에서 나오는 것: 차례·명령·되돌림 ─────────────────────────────────


def back_of(judge: dict) -> str:
    """판정의 되돌림 목적지 — `back`, 없으면 가장 가까운 앞의 만들기."""
    if "back" in judge:
        return judge["back"]
    before = STEPS[: STEPS.index(judge)]
    return next(s["name"] for s in reversed(before) if s["kind"] == "make")


def after(step: dict) -> str:
    i = STEPS.index(step)
    return STEPS[i + 1]["name"] if i + 1 < len(STEPS) else CLOSED


def whose(state: str) -> str | None:
    """그 상태에서 움직일 역할(사람은 HUMAN). 스크립트의 차례나 닫힌 건은 None."""
    if state == NEEDS_HUMAN:
        return HUMAN
    step = STEP.get(state)
    if step is None:
        return None
    if step["kind"] == "make" or step["by"] == "model":
        return step["role"]
    return HUMAN if step["by"] == HUMAN else None


def prior(events: list[dict], state: str) -> int:
    """건이 그 상태를 떠난 횟수 — 만들기면 앞서 낸 횟수, 판정이면 앞서 판정한 횟수."""
    return sum(1 for e in events if e["from_state"] == state)


def commands_now(state: str, events: list[dict]) -> list[str]:
    if state == NEEDS_HUMAN:
        return ["return", "drop"]
    step = STEP[state]
    if step["kind"] == "make":
        cmds = ["submit"] + (["nothing"] if "nothing" in step else [])
        return cmds + (["escalate"] if prior(events, state) else [])
    return ["accept", "return"] + (["drop"] if step["by"] == HUMAN else [])


def takes_file(state: str, cmd: str) -> bool:
    return not (cmd == "accept" and whose(state) == HUMAN)


def usage(state: str, cmd: str) -> str:
    return f"forge {cmd} FILE" if takes_file(state, cmd) else f"forge {cmd}"


def counted_returns(events: list[dict], make: str) -> int:
    """만들기 ``make`` 로의 되돌림 가운데 상한에 세는 것(사람의 것은 뺀다)."""
    names = {
        f"{j['name']} return"
        for j in STEPS
        if j["kind"] == "judge" and j["by"] != HUMAN and back_of(j) == make
    }
    return sum(1 for e in events if e["name"] in names)


def sent_to_human_by(events: list[dict]) -> str:
    """`needs-human` 에서 되돌릴 곳 — 그 건을 사람에게 보낸 만들기 단계."""
    last = next(e for e in reversed(events) if e["to_state"] == NEEDS_HUMAN)
    src = STEP[last["from_state"]]
    return src["name"] if src["kind"] == "make" else back_of(src)


def title_of(text: str) -> str:
    return text.splitlines()[0].lstrip("#").strip()


# ── 명령 실행 — 명령 하나가 사건 하나다 ──────────────────────────────────


def need_role() -> None:
    if not ROLE:
        die(
            f"this room has no role ({ROLE_ENV}); expected one of {', '.join(sorted(ROLES))}"
        )


def case_now() -> dict:
    if CASE is None:
        die(f"there is no case here ({CASE_ENV})")
    case = LEDGER.case(CASE)
    if case is None:
        die(f"there is no case #{CASE}")
    return case


def run_command(cmd: str, args: list[str]) -> None:
    case = case_now()
    n, state = case["n"], case["state"]
    events = LEDGER.events(n)
    who = whose(state)
    if who is None:
        die(
            f"case #{n} is closed"
            if state == CLOSED
            else f"case #{n} is at the {state} step, which a script judges"
        )
    if ROLE != who:
        turn = "the human's turn" if who == HUMAN else f"the {who} room's turn"
        die(
            f"case #{n} is at the {state} step, {turn}; this room is {ROLE or 'without a role'}"
        )
    allowed = commands_now(state, events)
    if cmd not in allowed:
        die(
            f"`forge {cmd}` is not a command of the {state} step now; "
            f"use one of: {', '.join(usage(state, c) for c in allowed)}"
        )
    if len(args) != (1 if takes_file(state, cmd) else 0):
        die(f"usage: {usage(state, cmd)}")
    act(case, events, cmd, body_of(args[0]) if args else "", ROLE)


def act(case: dict, events: list[dict], cmd: str, note: str, role: str) -> None:
    """건의 지금 상태에서 명령 하나: 검사하고, 하는 일을 하고, 사건 하나를 적는다."""
    n, state = case["n"], case["state"]
    step = STEP.get(state)  # needs-human 이면 None
    ctx = {"n": n, "case": case, "note": note}
    text, extra = None, ""
    if cmd == "submit":
        for name in step.get("check", []):
            why = CHECKS[name](ctx)
            if why:
                die(why)
        to = after(step)
        if step is STEPS[0]:  # 첫 만들기의 글이 건의 제목·본문이다
            text = (title_of(note), note)
    elif cmd == "nothing":
        if not prior(events, state):  # "찾아봤는데 없다" 는 주장일 때만 검사한다
            for name in step["nothing"]:
                why = CHECKS[name](ctx)
                if why:
                    die(why)
        to = CLOSED
    elif cmd == "escalate":
        to = NEEDS_HUMAN
    elif cmd == "accept":
        said = []  # 성공한 스크립트가 표준 출력에 남긴 말 — 받아들임 사건의 글에 붙는다(어디로 갔나)
        for script in step.get("do", []):
            why, out = run_script(script, case_facts(case, step, events))
            if why:  # 하지 못했다 — 받아들이지 않고 그 까닭으로 되돌린다
                act(case, events, "return", why, role)
                return
            said.append(out)
        note = "\n\n".join(x for x in (note, *said) if x)
        to = after(step)
    elif cmd == "return":
        to = sent_to_human_by(events) if step is None else back_of(step)
        if step is not None and step["by"] != HUMAN:
            count, most = counted_returns(events, to) + 1, LIMITS["returns"]
            extra = f" (return {count} of {most} to {to})"
            if count >= most:
                extra = f" — {to} was returned {count} times (the limit)"
                to = CLOSED if STEP[to].get("over") == "close" else NEEDS_HUMAN
    else:  # drop
        to = CLOSED
    name = f"{state} {cmd}"
    try:
        LEDGER.record(n, role, name, state, to, note, text)
    except Moved as e:
        die(f"case #{n} became {e} meanwhile; nothing was recorded")
    print(f"case #{n}: {name}{extra} — now {to}")


# ── 읽기 명령 ───────────────────────────────────────────────────────────


def line_for(case: dict, events: list[dict]) -> str:
    """`next` 가 말하는 한 줄 — 어느 단계, 건, 처음인지, 끝내는 명령."""
    state = case["state"]
    k = prior(events, state)
    when = (
        "first time"
        if not k
        else f"back here after {k} earlier time(s) — read why with: forge show"
    )
    cmds = ", ".join(usage(state, c) for c in commands_now(state, events))
    return (
        f"STEP {state} — case #{case['n']} {case['title'] or '(untitled)'}; {when}. "
        f"Finish with one of: {cmds}"
    )


def cmd_next(_args) -> None:
    """What this room must do now for its case — one line, or nothing."""
    need_role()
    case = case_now()
    if whose(case["state"]) != ROLE:
        print(
            f"NOTHING — case #{case['n']} is {case['state']}; it is not this room's turn. Stop."
        )
        return
    print(line_for(case, LEDGER.events(case["n"])))
    if STEP[case["state"]].get("assign"):
        assignment(case)


def assignment(case: dict) -> None:
    lens = FLOW["assign"]["lens"][case["lens"]]
    print(
        f"  this cycle's lens: {case['lens']}; this cycle's area: {area_text(case['area'])}"
    )
    print(f"  look for: {lens['look']}")
    print(f"  evidence it must carry: {lens['evidence']}")
    print("Already reported (open and closed) — do not report these again:")
    for c in LEDGER.cases(closed=True):
        if c["title"]:
            print(f"  #{c['n']} {c['title']} [{c['state']}]")


def cmd_todo(_args) -> None:
    """Open cases where a room has work, oldest first: CASE ROLE <what next says>."""
    for case in LEDGER.cases():
        who = whose(case["state"])
        if who and who != HUMAN:
            print(f"{case['n']} {who} {line_for(case, LEDGER.events(case['n']))}")


def cmd_start(_args) -> None:
    """A new case, if fewer than `open_cases` are open. Prints its number."""
    most, now = LAB["open_cases"], len(LEDGER.cases())
    if now >= most:
        print(f"{now} cases are open (limit {most}); a new case waits until one closes")
        sys.exit(1)
    for script in FLOW.get(
        "start", []
    ):  # 건을 만들기 전에 — 하나라도 실패하면 만들지 않는다
        why, _out = run_script(script, facts())
        if why:
            die(why)
    k, lenses, areas = LEDGER.case_count(), list(FLOW["assign"]["lens"]), LAB["areas"]
    # 구역이 한 바퀴 돌 때마다 관점을 한 칸 민다 — 구역 수가 관점 수의 배수여도 모든 짝을 돈다
    lens = lenses[(k + k // len(areas)) % len(lenses)]
    print(LEDGER.new_case(STEPS[0]["name"], lens, areas[k % len(areas)]))


def cmd_status(args) -> None:
    """Open cases; with `all`, closed ones too, with the event that closed them."""
    if args not in ([], ["all"]):
        die("usage: forge status [all]")
    for c in LEDGER.cases(closed=bool(args)):
        state = c["state"]
        if state == CLOSED:
            state = f"closed ({LEDGER.events(c['n'])[-1]['name']})"
        print(f"#{c['n']} {state:<28} {c['lens']:<12} {c['title'] or '-'}")


def cmd_show(_args) -> None:
    """Everything about this case: its text, the events with their notes, the returns so far."""
    case = case_now()
    n, events = case["n"], LEDGER.events(case["n"])
    targets = {back_of(j) for j in STEPS if j["kind"] == "judge" and j["by"] != HUMAN}
    returns = ", ".join(
        f"{s['name']} {counted_returns(events, s['name'])} of {LIMITS['returns']}"
        for s in STEPS
        if s["name"] in targets
    )
    print(f"# case #{n} {case['title'] or '(untitled)'}")
    print(
        f"state: {case['state']}  lens: {case['lens']}  area: {area_text(case['area'])}"
    )
    print(f"branch: {branch_of(n)}  returns so far: {returns or '-'}\n")
    print(f"## {STEPS[0]['name']}\n{case['body'] or '(none yet)'}")
    for e in events:
        note = "(the text above)" if e["note"] == case["body"] else e["note"]
        print(
            f"\n## {e['name']} — by {e['role']} at {e['at']} "
            f"({e['from_state']} → {e['to_state']})\n{note}".rstrip()
        )
    print(
        f"\nSee the change: git fetch origin && git diff origin/{BASE}...origin/{branch_of(n)}"
    )
    if "broken" in FLOW:
        broken = FLOW["broken"].format(n=n)
        print(f"See the breaking change: git diff origin/{BASE}...origin/{broken}")


def facts() -> dict:
    """흐름의 스크립트가 표준 입력으로 받는 사실 — 건이 없는 맥락(`start`)."""
    return {
        "flow": LAB_NAME,
        "template": LAB["flow"],
        "flow_dir": str(LAB_DIR),
        "repo": str(REPO),
        "seed": LAB["seed"],
        "base_branch": BASE,
    }


def case_facts(case: dict, step: dict, events: list[dict]) -> dict:
    """판정의 `do` 스크립트가 받는 사실 — `start` 의 것 + 건.

    ``description`` 은 그 판정이 되돌리는 만들기(`back`)에 마지막으로 낸 글 — 변경을 만든 쪽의 설명이다."""
    made = f"{back_of(step)} submit"
    notes = [e["note"] for e in events if e["name"] == made]
    return {
        **facts(),
        "case": case["n"],
        "title": case["title"],
        "case_branch": branch_of(case["n"]),
        "description": notes[-1] if notes else "",
    }


def run_script(script: str, given: dict) -> tuple[str | None, str]:
    """흐름 폴더의 스크립트 하나를 돌린다 → (실패의 이유, 표준 출력).

    실패면 이유는 표준 오류의 마지막 줄, 성공이면 None. 표준 출력은 앞뒤 공백을 떼고
    ``SCRIPT_SAID_MAX`` 자까지(넘으면 자르고 그렇게 적는다). 엔진은 스크립트가 무엇을 하는지 모른다 —
    사실을 넘기고 성공·실패와 남긴 말만 본다.

    `PATH` 맨 앞에 엔진의 파이썬이 있는 폴더를 둔다 — `#!/usr/bin/env python3` 가 엔진이 도는 그 인터프리터로
    잡힌다(PATH 의 다른 python3, 예 macOS 의 /usr/bin/python3 3.9 가 아니라). 환경의 나머지는 그대로다."""
    path = f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}"
    try:
        out = subprocess.run(
            [str(FLOW_DIR / script)],
            input=json.dumps(given),
            cwd=LAB_DIR,
            env={**os.environ, "PATH": path},
            capture_output=True,
            text=True,
            timeout=SCRIPT_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return f"{script} timed out after {SCRIPT_TIMEOUT_S} s", ""
    if out.returncode == 0:
        said = out.stdout.strip()
        if len(said) > SCRIPT_SAID_MAX:
            said = f"{said[:SCRIPT_SAID_MAX]}\n… (cut at {SCRIPT_SAID_MAX} characters)"
        return None, said
    lines = [x for x in out.stderr.splitlines() if x.strip()]
    why = (
        lines[-1].strip()
        if lines
        else f"{script} failed with exit code {out.returncode}"
    )
    return why, ""


def cmd_init(_args) -> None:
    """Create the lab repository (bare, from `seed`), the ledger and the flow's definition folder.

    Does nothing for what exists — an edited definition is never overwritten."""
    if not REPO.exists():
        subprocess.run(
            ["git", "clone", "-q", "--bare", "--single-branch", "--branch", BASE]
            + [LAB["seed"], str(REPO)],
            check=True,
        )
    print(
        f"lab repository: {REPO}\nledger: {LAB_DIR / 'state' / 'ledger.db'}\n"
        f"definition: {FLOW_DIR}"
    )


def event_kind(role: str) -> str:
    """사건을 남긴 쪽 — script, human, 그 밖(역할의 방)은 model."""
    return role if role in (SCRIPT, HUMAN) else "model"


def cmd_view(_args) -> None:
    """The lab at a glance as JSON — the flow instance draws its screen and /api/state from it."""
    cases = LEDGER.cases()

    def brief(c: dict) -> dict:
        events = LEDGER.events(c["n"])
        since = events[-1]["at"] if events else c["created_at"]
        return {"n": c["n"], "title": c["title"], "state": c["state"], "since": since}

    columns = [
        {
            "name": s["name"],
            "by": s.get("by", ""),
            "role": s.get("role", ""),
            "human": whose(s["name"]) == HUMAN,
        }
        for s in STEPS
    ] + [{"name": NEEDS_HUMAN, "by": HUMAN, "role": "", "human": True}]
    for col in columns:
        col["cases"] = [brief(c) for c in cases if c["state"] == col["name"]]
    view = {
        "lab": LAB_NAME,
        "flow": LAB["flow"],
        "running": (LAB_DIR / "state" / "started").is_file(),
        "needs_you": sum(1 for c in cases if whose(c["state"]) == HUMAN),
        "steps": columns,
        "open": len(cases),
        "open_cases": LAB["open_cases"],
        "closed": LEDGER.case_count() - len(cases),
        "verbs": VERBS,
    }
    print(json.dumps(view))


def cmd_view_case(_args) -> None:
    """One case as JSON: its text, the commands the human may give now, the events, the change."""
    case = case_now()
    n, state, events = case["n"], case["state"], LEDGER.events(case["n"])
    human = whose(state) == HUMAN
    branch = branch_of(n)
    labels = (
        STEP[state].get("labels", {}) if state in STEP else {}
    )  # 버튼 글자 — 표의 것, 없으면 명령 이름
    view = {
        **case,
        "area": area_text(case["area"]),
        "branch": branch,
        "base": BASE,
        "commands": [
            {"name": c, "file": takes_file(state, c), "label": labels.get(c, c.title())}
            for c in (commands_now(state, events) if human else [])
        ],
        "events": [{**e, "kind": event_kind(e["role"])} for e in events],
        "numstat": git_repo(
            "diff", "--numstat", f"{BASE}...refs/heads/{branch}"
        ).stdout,
        "diff": git_repo("diff", f"{BASE}...refs/heads/{branch}").stdout,
    }
    print(json.dumps(view))


def cmd_room_settings(_args) -> None:
    """This role's room settings for the board, on one line: ENDPOINT MODEL THINKING."""
    need_role()
    if ROLE not in ROOMED:
        die(f"the {ROLE} role has no rooms in this flow")
    got = room_settings(ROLE)
    print(" ".join(got[k] for k in ROOM_KEYS))


def cmd_setup(_args) -> None:
    """Clone the lab repository into ./repo with this room's role as the git identity."""
    need_role()
    if not REPO.exists():
        die(f"the lab repository {REPO} does not exist; run forge init")
    dest = Path.cwd() / "repo"
    if not dest.exists():
        subprocess.run(["git", "clone", "-q", str(REPO), str(dest)], check=True)
    for key, value in (
        ("user.name", ROLE),
        ("user.email", f"{ROLE}@localhost.invalid"),
    ):
        subprocess.run(["git", "-C", str(dest), "config", key, value], check=True)
    print(f"repository ready at {dest} as {ROLE}")


def cmd_role_text(_args) -> None:
    """이 방의 ROLE.md — 판단 기준(사람이 쓴 글) + 명령 표(단계에서 찍는다) + 집안 규칙."""
    need_role()
    fill = {"{source}": LAB["source"], "{ext}": LAB["ext"], "{base}": BASE}
    parts = [(FLOW_DIR / "roles" / f"{ROLE}.md").read_text().rstrip()]
    rows = []
    for s in STEPS:
        if s.get("role") != ROLE:
            continue
        if s["kind"] == "make":
            rows.append((s, "forge submit FILE", after(s)))
            if "nothing" in s:
                rows.append(
                    (s, "forge nothing FILE", f"{CLOSED} (nothing to {s['name']})")
                )
            rows.append(
                (s, "forge escalate FILE", f"{NEEDS_HUMAN} (only after a return)")
            )
        else:
            rows.append((s, "forge accept FILE", after(s)))
            rows.append(
                (s, "forge return FILE", f"{back_of(s)} (returned, with your reasons)")
            )
    table = "\n".join(f"| {s['name']} | `{cmd}` | {to} |" for s, cmd, to in rows)
    parts.append(
        "## Your commands\n\n"
        "| step | command | the case then goes to |\n|---|---|---|\n"
        f"{table}\n\n"
        "Reading: `forge next`, `forge show`. A `FILE` is a text file you wrote under `tmp/`."
    )
    parts.append((FLOW_DIR / "roles" / "COMMON.md").read_text().strip())
    parts.append((LAB_DIR / "house-rules.md").read_text().strip())
    text = "\n\n".join(parts) + "\n"
    for k, v in fill.items():
        text = text.replace(k, v)
    print(text, end="")


def cmd_ci_run(_args) -> None:
    """Run the oldest case waiting for a script step: its checks, on the branch merged with the base branch."""
    scripted = [s["name"] for s in STEPS if s["kind"] == "judge" and s["by"] == SCRIPT]
    pend = [c for c in LEDGER.cases() if c["state"] in scripted]
    if not pend:
        print("no case waits for a script step")
        return
    case = pend[0]
    n, branch, step = case["n"], branch_of(case["n"]), STEP[case["state"]]
    repo, home = WORK / "repo", WORK / "home"
    home.mkdir(parents=True, exist_ok=True)
    log = WORK / f"case-{n}.log"
    log.write_text("")

    def git(*a, check=True):
        return subprocess.run(
            ["git", "-C", str(repo), *a], capture_output=True, text=True, check=check
        )

    if not repo.exists():
        subprocess.run(["git", "clone", "-q", str(REPO), str(repo)], check=True)
        git("config", "user.name", SCRIPT)
        git("config", "user.email", f"{SCRIPT}@localhost.invalid")
    git("fetch", "-q", "--prune", "origin")
    git(
        "merge", "--abort", check=False
    )  # Stop 이 끊은 지난 판정의 병합이 남아 있을 수 있다
    git("checkout", "-q", "-f", "--detach", f"origin/{branch}")
    git("clean", "-qfdx")
    head = git("rev-parse", "--short", "HEAD").stdout.strip()
    results: list[tuple[str, bool, str]] = []
    merged = git("merge", "-q", "--no-edit", f"origin/{BASE}", check=False)
    if merged.returncode != 0:
        git("merge", "--abort", check=False)
        results.append(
            (f"merge with {BASE}", False, f"conflicts — rebase the branch onto {BASE}")
        )
    else:
        env = {**os.environ, "HOME": str(home), "PYTHONPATH": str(repo)}
        run = {"git": git, "repo": repo, "env": env, "log": log, "case": case}
        for name in step.get("run", []):
            results += SCRIPT_CHECKS[name](run)
            if not all(r[1] for r in results):
                break  # 첫 실패에서 멈춘다
    ok = all(r[1] for r in results)
    table = "\n".join(
        f"| {name} | {'pass' if good else 'not run' if last == 'not run' else '**FAIL**'} | `{last}` |"
        for name, good, last in results
    )
    text = (
        f"**{step['name']} result (script): {'PASS' if ok else 'FAIL'}** — "
        f"`{branch}` at `{head}`, merged with `{BASE}`\n\n"
        f"| check | result | last line |\n|---|---|---|\n{table}\n"
    )
    if not ok:
        fails = [
            x for x in log.read_text().splitlines() if re.match(r"^(FAILED|ERROR) ", x)
        ]
        if fails:
            text += "\nFailing tests:\n```\n" + "\n".join(fails[:15]) + "\n```\n"
        text += f"\nFull log on the lab machine: `{log}`\n"
    act(case, LEDGER.events(n), "accept" if ok else "return", text, SCRIPT)


READERS = {
    "next": (cmd_next, (0,), ""),
    "show": (cmd_show, (0,), ""),
    "setup": (cmd_setup, (0,), ""),
    "role-text": (cmd_role_text, (0,), ""),
    "init": (cmd_init, (0,), ""),
    "todo": (cmd_todo, (0,), ""),
    "start": (cmd_start, (0,), ""),
    "status": (cmd_status, (0, 1), "[all]"),
    "ci-run": (cmd_ci_run, (0,), ""),
    "room-settings": (cmd_room_settings, (0,), ""),
    "view": (cmd_view, (0,), ""),
    "view-case": (cmd_view_case, (0,), ""),
}
VERBS = ["submit", "nothing", "escalate", "accept", "return", "drop"]


def main() -> None:
    argv = sys.argv[1:]
    if argv and argv[0] in READERS:
        fn, counts, use = READERS[argv[0]]
        if len(argv) - 1 not in counts:
            die(f"usage: forge {argv[0]} {use}".rstrip())
        fn(argv[1:])
        return
    if argv and argv[0] in VERBS:
        run_command(argv[0], argv[1:])
        return
    print("usage:", file=sys.stderr)
    for name, (_f, _n, use) in READERS.items():
        print(f"  forge {name} {use}".rstrip(), file=sys.stderr)
    print("  forge submit|nothing|escalate|accept|return|drop [FILE]", file=sys.stderr)
    print(f"  (the case comes from {CASE_ENV})", file=sys.stderr)
    sys.exit(2)
