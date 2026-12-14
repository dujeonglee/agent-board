"""_flowlib — 이 템플릿의 스크립트들이 함께 쓰는 것(엔진의 것이 아니다).

스크립트는 `#!/usr/bin/env python3` 로 돌고, 자기 폴더가 `sys.path` 의 첫 자리라 `import _flowlib` 로 이것을 읽는다. 이름의 `_`·`.py`·실행 권한 없음이 단계의 스크립트가 아니라는 표시다.
엔진은 이 파일을 모른다 — 표가 가리키지 않는다. 표준 라이브러리만, 3.9 문법.

사실(표준 입력, JSON)에서 읽는 것: `repo`, `base_branch`, `settings`(lab.toml), `table`(flow.toml), 건의 `case`.
관점(`[assign.lens.*]`)과 구역(`areas`)은 건 번호로 정한다 — 건을 만들 때의 배정과 그 뒤의 검사가 같은 식을 쓴다.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def read_facts() -> dict:
    return json.load(sys.stdin)


def fail(why: str) -> None:
    """실패 — 표준 오류의 마지막 줄이 까닭이다."""
    print(why, file=sys.stderr)
    sys.exit(1)


def git(repo: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True, check=False
    )


def has_branch(facts: dict, branch: str) -> bool:
    return (
        git(
            facts["repo"], "rev-parse", "--verify", "-q", f"refs/heads/{branch}"
        ).returncode
        == 0
    )


def changed_in_repo(facts: dict, branch: str) -> list:
    """기준 브랜치에서 갈라진 뒤 ``branch`` 가 바꾼 파일들(흐름의 저장소에서)."""
    base = facts["base_branch"]
    return git(
        facts["repo"], "diff", "--name-only", f"{base}...refs/heads/{branch}"
    ).stdout.split()


def merges_cleanly(facts: dict, branch: str) -> bool:
    base = facts["base_branch"]
    tree = git(
        facts["repo"],
        "merge-tree",
        "--write-tree",
        "--name-only",
        base,
        f"refs/heads/{branch}",
    )
    return tree.returncode == 0


def lens_and_area(facts: dict, n: int) -> tuple:
    """건 n 의 (관점 이름, 구역) — 구역이 한 바퀴 돌 때마다 관점을 한 칸 민다.

    구역 수가 관점 수의 배수여도 모든 짝을 돈다."""
    lenses, areas = list(facts["table"]["assign"]["lens"]), facts["settings"]["areas"]
    k = n - 1
    return lenses[(k + k // len(areas)) % len(lenses)], areas[k % len(areas)]


def area_text(facts: dict, area: str) -> str:
    src = facts["settings"]["source"]
    if area == ".":
        return f"files directly in `{src}/` (not its sub-directories)"
    return f"`{src}/{area}/`"


def in_area(facts: dict, path: str, area: str) -> bool:
    parts = Path(path).parts
    if len(parts) < 2 or parts[0] != facts["settings"]["source"]:
        return False
    return len(parts) == 2 if area == "." else parts[1] == area


def broken_of(facts: dict) -> str:
    """표의 `broken`(망가뜨리기 브랜치)의 이 건 이름."""
    return facts["table"]["broken"].format(n=facts["case"])


def pick_last(text: str) -> str:
    """명령 출력의 대표 줄 — pytest 는 요약 줄 뒤에 경고를 더 찍으므로, 요약 줄이 있으면 그것."""
    lines = [x for x in text.strip().splitlines() if x.strip()]
    summary = [x for x in lines if re.search(r"\d+ (passed|failed|error)", x)]
    return ((summary or lines or [""])[-1])[:200]


# ── 스크립트 판정(`run`) — 엔진이 준비한 작업 복제본(`worktree`, 건의 브랜치 + 기준 브랜치)에서 돈다 ──
# 결과 표의 행을 표준 출력에 찍는다: | 이름 | pass·**FAIL**·not run | `마지막 줄` |


STEP_TIMEOUT_S = 2400  # CI 명령 하나의 시간 상한


def row(name: str, good: bool, last: str) -> str:
    result = "pass" if good else "not run" if last == "not run" else "**FAIL**"
    return f"| {name} | {result} | `{last}` |"


def test_env(facts: dict) -> dict:
    """CI 명령의 환경 — 엔진 소유의 작업 폴더 안 HOME, 복제본을 PYTHONPATH 로."""
    worktree = Path(facts["worktree"])
    home = worktree.parent / "home"
    home.mkdir(parents=True, exist_ok=True)
    return {**os.environ, "HOME": str(home), "PYTHONPATH": str(worktree)}


def command(facts: dict, words: list) -> list:
    return [w.replace("{python}", facts["settings"]["python"]) for w in words]


def run_logged(facts: dict, name: str, cmd: list, env: dict) -> tuple:
    """명령 하나를 작업 복제본에서 돌려 건의 로그에 덧붙인다 → (통과, 대표 줄)."""
    try:
        out = subprocess.run(
            cmd,
            cwd=facts["worktree"],
            env=env,
            capture_output=True,
            text=True,
            timeout=STEP_TIMEOUT_S,
            check=False,
        )
        text, ok = out.stdout + out.stderr, out.returncode == 0
    except subprocess.TimeoutExpired:
        text, ok = "timed out after 40 minutes", False
    with open(facts["log"], "a") as f:
        f.write(f"\n===== {name}: {' '.join(cmd)}\n{text}")
    return ok, pick_last(text)


def failing_tests(facts: dict) -> str:
    """실패했을 때 표 뒤에 붙이는 것 — 건의 로그에서 pytest 의 FAILED·ERROR 줄(15개까지)."""
    with open(facts["log"]) as f:
        fails = [x for x in f.read().splitlines() if re.match(r"^(FAILED|ERROR) ", x)]
    return "\nFailing tests:\n```\n" + "\n".join(fails[:15]) + "\n```" if fails else ""


def wt_git(facts: dict, *args: str) -> subprocess.CompletedProcess:
    return git(facts["worktree"], *args)


def changed_tests(facts: dict) -> list:
    ci, base = facts["settings"]["ci"], facts["base_branch"]
    changed = wt_git(
        facts,
        "diff",
        "--name-only",
        "--diff-filter=AM",
        f"origin/{base}...HEAD",
        "--",
        ci["test_dir"],
    ).stdout.split()
    return [
        t
        for t in changed
        if Path(t).name.startswith("test_")
        and t.endswith(facts["settings"]["ext"])
        and not t.startswith(tuple(ci["test_skip"]))
    ]


def tests_on_base(facts: dict, tests: list, label: str, patch: str = "") -> tuple:
    """``tests`` 를 기준 브랜치의 소스(``patch`` 가 있으면 그것을 얹은)에서 돌린다 → (통과, 대표 줄).

    패치가 얹히지 않으면 통과 자리에 None. 끝나면 복제본을 건의 상태로 되돌린다."""
    src, base = facts["settings"]["source"], facts["base_branch"]
    wt_git(facts, "checkout", "-q", f"origin/{base}", "--", src)
    try:
        if patch:
            applied = subprocess.run(
                ["git", "-C", facts["worktree"], "apply", "-"],
                input=patch,
                capture_output=True,
                text=True,
                check=False,
            )
            if applied.returncode != 0:
                return None, applied.stderr.strip()
        cmd = command(facts, facts["settings"]["ci"]["test_cmd"]) + tests
        return run_logged(facts, label, cmd, test_env(facts))
    finally:
        wt_git(facts, "reset", "-q", "--hard", "HEAD")
        wt_git(facts, "clean", "-qfd")


def judged(facts: dict, rows: list, why: str = "") -> None:
    """`judged` 는 스크립트의 끝이다 — 행을 찍고, 까닭(``why``)이 있으면 실패 블록을 붙여 실패로, 없으면 0 으로 끝난다.

    통과에서도 끝나므로 그 뒤의 줄은 돌지 않는다(통과 뒤에 실패 줄을 이어 쓰면 깨끗한 코드도 실패하던 잘못)."""
    for r in rows:
        print(r)
    if why:
        tail = failing_tests(facts)
        if tail:
            print(tail)
        fail(why)
    sys.exit(0)
