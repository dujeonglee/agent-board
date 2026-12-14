"""흐름 엔진(`agent_board.flow`) 시험 — 모델·보드·네트워크 없이 `python -m agent_board.flow`(방 안의
`forge`)를 하위 프로세스로 불러 표의 규칙을 하나씩 본다.

임시 폴더에 엔진 패키지(내장 흐름 정의 둘 포함)를 복사해 그것을 `PYTHONPATH` 로 부르고 — 표를 고치는
시험이 저장소의 정의를 건드리지 않게 — 작은 seed 저장소와 `true`/`false` 뿐인 CI 단계를 가진 흐름 `t` 를
`<뿌리>/t/` 에 만든다. 방은 `rooms/<건>-<역할>/` 폴더(그 안에 `forge setup` 의 `repo/`)다.
흐름·역할·건 번호는 언제나 환경 값으로 준다.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from itertools import pairwise
from pathlib import Path

import pytest

from agent_board.flow.ledger import Ledger, Moved

tomllib = pytest.importorskip("tomllib")  # 흐름 엔진은 Python 3.11+

SRC = Path(__file__).resolve().parent.parent
PACKAGE = SRC / "agent_board"

LAB_TOML = """
flow = {flow}
seed = {seed}
base = {base}
open_cases = 3
python = {python}
source = "pkg"
ext = ".py"
areas = [".", "sub"]

[rooms]
endpoint = "local"
model = "m1"
thinking = "on"

[ci]
test_dir = "tests"
test_skip = []
test_cmd = ["{{python}}", "-m", "pytest", "-q", "-p", "no:cacheprovider"]

[[ci.step]]
name = "check"
cmd = ["true"]

[[ci.step]]
name = "broken"
when = ["pkg/broken"]
cmd = ["false"]
"""

SEED = {
    "pkg/__init__.py": "",
    "pkg/a.py": "def add(a, b):\n    return a - b\n",
    "pkg/b.py": "B = 1\n",
    "pkg/c.py": "def double(x):\n    return 2 * x\n",
    "pkg/sub/__init__.py": "",
    "pkg/sub/x.py": "X = 1\n",
    "pkg/sub/y.py": "Y = 1\n",
    "pkg/sub/z.py": "Z = 1\n",
    "tests/test_base.py": "from pkg.b import B\n\n\ndef test_b():\n    assert B == 1\n",
}
FIX = {"pkg/a.py": "def add(a, b):\n    return a + b\n"}
TEST_ADD = "from pkg.a import add\n\n\ndef test_add():\n    assert {}\n"
TEST_FAILS_ON_MAIN = {"tests/test_add.py": TEST_ADD.format("add(2, 3) == 5")}
TEST_PASSES_ON_MAIN = {"tests/test_add.py": TEST_ADD.format("add(2, 0) == 2")}
# test-reinforce: double 을 망가뜨리는 변경과, 그것을 무는/못 무는/main 에서 실패하는 테스트
BREAK = {"pkg/c.py": "def double(x):\n    return 3 * x\n"}
TEST_DOUBLE = "from pkg.c import double\n\n\ndef test_double():\n    assert {}\n"
GUARDS = {"tests/test_double.py": TEST_DOUBLE.format("double(2) == 4")}
BITES_NOTHING = {"tests/test_double.py": TEST_DOUBLE.format("double(0) == 0")}
WRONG_ON_MAIN = {"tests/test_double.py": TEST_DOUBLE.format("double(2) == 5")}
ENGINE_FILES = (
    "__init__.py",
    "__main__.py",
    "flow.py",
    "ledger.py",
    "dispatch.py",
    "serve.py",
)

ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith(("FORGE_", "GIT_"))},
    "HOME": os.devnull,  # 사용자의 홈(~/.ssh, ~/.config/git)을 읽지 않는다 — Lab 은 자기 홈을 준다
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}
# 흐름이 도는 컴퓨터의 git 설정(Lab 의 홈) — gerrit-push 의 작성자·커미터가 된다
IDENTITY = "[user]\n\tname = Flow Tester\n\temail = tester@example.invalid\n"


def git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True, check=True
    )
    return out.stdout


class Lab:
    def __init__(
        self, tmp: Path, flow: str = "code-improve", base: str = "main"
    ) -> None:
        self.tmp, self.base = tmp, base
        # 패키지 전체를 복사한다 — 일부만 두면 빠진 모듈을 설치된(editable) 트리에서 찾아와, 시험하는 트리가
        # 아닌 것을 부른다(요청 출처 규칙 `request_origin` 으로 실제로 겪었다)
        pkg = tmp / "pkg" / "agent_board"
        shutil.copytree(PACKAGE, pkg, ignore=shutil.ignore_patterns("__pycache__"))
        root = tmp / "flows"
        home = tmp / "home"
        home.mkdir()
        self.gitconfig = home / ".gitconfig"
        self.gitconfig.write_text(IDENTITY)
        self.env = {
            **ENV,
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(self.gitconfig),
            "AGENT_BOARD_FLOWS": str(root),
            "PYTHONPATH": str(pkg.parent),
        }
        seed = tmp / "seed"
        self.write(seed, SEED)
        git(seed, "init", "-q", "-b", base)
        self.commit(seed, "seed")
        lab = root / "t"
        lab.mkdir(parents=True)
        (lab / "lab.toml").write_text(
            LAB_TOML.format(
                flow=json.dumps(flow),
                seed=json.dumps(str(seed)),
                base=json.dumps(base),
                python=json.dumps(sys.executable),
            )
        )
        (lab / "house-rules.md").write_text("## House rules\n\n- none\n")
        self.root, self.dir = root, lab
        self.pkg = pkg
        self.board_url = (
            "http://127.0.0.1:9"  # 흐름 인스턴스에 줄 보드 주소 — 닿지 않는 곳
        )
        self.table = (
            lab / "flow" / "flow.toml"
        )  # init 이 템플릿에서 복사한 이 흐름의 정의
        self.ok("init")

    # ── 부르기 ──
    def forge(
        self,
        *args: str,
        role: str = "",
        case: int | None = None,
        cwd: Path | None = None,
    ):
        env = {**self.env, "FORGE_FLOW": "t", "FORGE_ROLE": role}
        if case is not None:
            env["FORGE_CASE"] = str(case)
        return subprocess.run(
            [sys.executable, "-m", "agent_board.flow", *args],
            cwd=cwd or self.tmp,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def ok(self, *args: str, **kw) -> str:
        out = self.forge(*args, **kw)
        assert out.returncode == 0, out.stderr + out.stdout
        return out.stdout

    def refused(self, *args: str, **kw) -> str:
        out = self.forge(*args, **kw)
        assert out.returncode == 2, out.stdout
        return out.stderr

    def room(self, role: str, case: int) -> Path:
        d = self.tmp / "rooms" / f"{case}-{role}"
        if not d.exists():
            (d / "tmp").mkdir(parents=True)
            self.ok("setup", role=role, case=case, cwd=d)
        return d

    def act(
        self, role: str, case: int, *args: str, note: str | None = None, ok: bool = True
    ):
        """방 (역할, 건) 에서 명령 하나. ``note`` 를 주면 tmp/ 의 파일로 써서 끝에 붙인다.

        ``ok`` 가 거짓이면 거절되기를 기대하고 그 까닭(stderr)을 돌려준다."""
        d = self.room(role, case)
        if note is not None:
            (d / "tmp" / "note.md").write_text(note)
            args = (*args, "tmp/note.md")
        if ok:
            return self.ok(*args, role=role, case=case, cwd=d)
        return self.refused(*args, role=role, case=case, cwd=d)

    def human(self, case: int, *args: str, note: str | None = None) -> str:
        if note is not None:
            (self.tmp / "human.md").write_text(note)
            args = (*args, str(self.tmp / "human.md"))
        return self.ok(*args, role="human", case=case)

    def ci(self) -> str:
        return self.ok("ci-run")

    # ── 장부와 저장소 ──
    def db(self):
        con = sqlite3.connect(self.dir / "state" / "ledger.db")
        con.row_factory = sqlite3.Row
        return con

    def state(self, n: int) -> str:
        return (
            self.db().execute("SELECT state FROM cases WHERE n = ?", (n,)).fetchone()[0]
        )

    def events(self, n: int) -> list[dict]:
        rows = self.db().execute(
            "SELECT * FROM events WHERE case_n = ? ORDER BY id", (n,)
        )
        return [dict(r) for r in rows]

    def last(self, n: int) -> dict:
        return self.events(n)[-1]

    def main_log(self) -> str:
        return git(self.dir / "repo.git", "log", "--format=%s", self.base)

    def pushed(self) -> str | None:
        """원본의 refs/for/<base> 가 가리키는 커밋(없으면 None) — Gerrit 이 받는 자리."""
        out = subprocess.run(
            ["git", "rev-parse", "-q", "--verify", f"refs/for/{self.base}"],
            cwd=self.tmp / "seed",
            env=ENV,
            capture_output=True,
            text=True,
            check=False,
        )
        return out.stdout.strip() or None

    def edit_table(self, old: str, new: str) -> None:
        text = self.table.read_text()
        assert text.count(old) == 1, old
        self.table.write_text(text.replace(old, new))

    @staticmethod
    def write(d: Path, files: dict[str, str]) -> None:
        for name, text in files.items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_text(text)

    @staticmethod
    def commit(d: Path, msg: str) -> None:
        git(d, "add", "-A")
        git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", msg)

    def push(self, role: str, n: int, branch: str, files: dict[str, str]) -> None:
        """그 방이 ``branch`` 에 파일을 커밋해 올린다(처음이면 기준 브랜치에서 만든다)."""
        repo = self.room(role, n) / "repo"
        git(repo, "fetch", "-q", "origin")
        if branch in git(repo, "branch", "--list", branch):
            git(repo, "checkout", "-q", branch)
        else:
            git(repo, "checkout", "-q", "-b", branch, f"origin/{self.base}")
        self.write(repo, files)
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", f"case {n}")
        git(repo, "push", "-q", "-u", "origin", branch)

    # ── code-improve 의 걸음 ──
    def start(self) -> int:
        return int(self.ok("start"))

    def report(self, n: int) -> None:
        self.act("finder", n, "submit", note=f"# problem {n}\n\nreport of case {n}")

    def to_review(self, n: int, files: dict[str, str]) -> None:
        self.report(n)
        self.act("patcher", n, "accept", note="reproduced")
        self.push("patcher", n, f"fix/case-{n}", files)
        self.act("patcher", n, "submit", note="what changed")

    def to_approve(self, n: int) -> None:
        """review 에서 approve 까지."""
        self.act("reviewer", n, "accept", note="looks right")
        assert "— now summary" in self.ci()
        self.act("approver", n, "submit", note="summary")
        assert self.state(n) == "approve"

    def say_nothing(self, n: int) -> None:
        self.act(
            "finder", n, "nothing", note="pkg/a.py fine\npkg/b.py fine\npkg/c.py fine\n"
        )


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    return Lab(tmp_path)


@pytest.fixture
def tlab(tmp_path: Path) -> Lab:
    return Lab(tmp_path, "test-reinforce")


# ── code-improve ─────────────────────────────────────────────────────────


def test_one_case_end_to_end(lab: Lab) -> None:
    assert lab.start() == 1 and lab.state(1) == "report"
    said = lab.act("finder", 1, "next")
    assert said.startswith("STEP report — case #1 (untitled); first time.")
    assert "Finish with one of: forge submit FILE, forge nothing FILE" in said
    assert (
        "this cycle's lens: refactor; this cycle's area: files directly in `pkg/`"
        in said
    )
    lab.report(1)
    early = lab.events(1)
    assert lab.act("patcher", 1, "next").startswith(
        "STEP verify — case #1 problem 1; first time"
    )
    lab.act("patcher", 1, "accept", note="reproduced")
    lab.push("patcher", 1, "fix/case-1", {**FIX, **TEST_FAILS_ON_MAIN})
    lab.act("patcher", 1, "submit", note="what changed")
    assert lab.act("reviewer", 1, "next").startswith("STEP review — case #1")
    lab.to_approve(1)
    assert "approve accept — now closed" in lab.human(1, "accept")

    assert lab.state(1) == "closed"
    seed = lab.tmp / "seed"
    up = lab.pushed()
    assert up and "return a + b" in git(seed, "show", f"{up}:pkg/a.py")
    assert lab.main_log().splitlines()[0] == "seed"  # 흐름의 저장소에는 병합하지 않는다
    assert "closed (approve accept)" in lab.ok("status", "all")
    # 주소를 말하지 않는 원본 — "pushed …" 한 줄만(주소를 짐작하지 않는다)
    assert re.fullmatch(r"pushed I[0-9a-f]{40} to refs/for/main", lab.last(1)["note"])
    assert lab.ok("status") == ""

    ev = lab.events(1)
    assert [e["name"] for e in ev] == [
        "report submit",
        "verify accept",
        "patch submit",
        "review accept",
        "ci accept",
        "summary submit",
        "approve accept",
    ]
    assert [e["role"] for e in ev] == [
        "finder",
        "patcher",
        "patcher",
        "reviewer",
        "script",
        "approver",
        "human",
    ]
    assert ev[: len(early)] == early  # 앞선 사건은 그대로다 — 덧붙기만 한다
    assert [e["id"] for e in ev] == sorted(e["id"] for e in ev)
    for a, b in pairwise(ev):
        assert a["to_state"] == b["from_state"]
    # refactor 관점(keeps_behaviour)은 "수정 없이는 실패" 검사를 뺀다
    assert "tests fail without the fix" not in ev[4]["note"]


def test_nothing_needs_files_of_the_area(lab: Lab) -> None:
    lab.start()
    two = "pkg/a.py fine\npkg/b.py fine\npkg/sub/x.py fine\n"
    why = lab.act("finder", 1, "nothing", note=two, ok=False)
    assert "the note names 2" in why
    assert lab.events(1) == []
    lab.say_nothing(1)
    assert lab.state(1) == "closed"
    assert "closed (report nothing)" in lab.ok("status", "all")
    assert lab.events(1)[0]["note"].startswith("pkg/a.py fine")
    lab.start()
    said = lab.act("finder", 2, "next")
    assert "lens: security" in said and "`pkg/sub/`" in said


def test_nothing_after_a_return_closes_without_the_check(lab: Lab) -> None:
    lab.start()
    lab.report(1)
    lab.act("patcher", 1, "return", note="cannot reproduce")
    assert "back here after 1 earlier time(s)" in lab.act("finder", 1, "next")
    lab.act("finder", 1, "nothing", note="the patcher is right; withdrawn")
    assert lab.state(1) == "closed"


def test_one_report_per_case(lab: Lab) -> None:
    lab.start()
    lab.report(1)
    why = lab.act("finder", 1, "submit", note="# again", ok=False)
    assert (
        "case #1 is at the verify step, the patcher room's turn; this room is finder"
        in why
    )
    assert len(lab.events(1)) == 1


def test_role_command_and_case_are_checked(lab: Lab) -> None:
    lab.start()
    lab.start()
    lab.report(1)
    why = lab.act("reviewer", 1, "accept", note="x", ok=False)
    assert "the patcher room's turn; this room is reviewer" in why
    why = lab.act("patcher", 1, "submit", note="x", ok=False)
    assert "`forge submit` is not a command of the verify step now" in why
    assert "use one of: forge accept FILE, forge return FILE" in why
    # 건 번호는 인자가 아니다 — 방은 자기 건(FORGE_CASE)에만 닿는다
    assert "usage: forge show" in lab.refused("show", "2", role="patcher", case=1)
    assert "there is no case here" in lab.refused("accept", "x", role="patcher")
    assert len(lab.events(1)) == 1 and lab.events(2) == []


def test_escalate_only_after_a_return(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.act("reviewer", 1, "return", note="add a test")
    lab.push("patcher", 1, "fix/case-1", TEST_FAILS_ON_MAIN)
    lab.act("patcher", 1, "submit", note="test added")
    lab.start()
    lab.report(2)
    lab.act("patcher", 2, "accept", note="ok")
    why = lab.act("patcher", 2, "escalate", note="stuck", ok=False)
    assert "`forge escalate` is not a command of the patch step now" in why
    lab.act("reviewer", 1, "return", note="still wrong")
    lab.act("patcher", 1, "escalate", note="cannot")
    assert lab.state(1) == "needs-human"


def test_returns_limit_closes_the_report(lab: Lab) -> None:
    lab.start()
    lab.report(1)
    for i in (1, 2):
        said = lab.act("patcher", 1, "return", note=f"no {i}")
        assert f"(return {i} of 3 to report)" in said and lab.state(1) == "report"
        lab.act("finder", 1, "submit", note=f"# problem 1 v{i + 1}\n\nreport v{i + 1}")
    said = lab.act("patcher", 1, "return", note="no 3")
    assert "report was returned 3 times (the limit) — now closed" in said
    assert lab.state(1) == "closed"
    shown = lab.ok("show", case=1)
    assert "# case #1 problem 1 v3" in shown
    assert (
        "report v3" in shown and "report of case 1" in shown
    )  # 고친 글도 옛 글도 남는다


def test_returns_limit_sends_the_patch_to_the_human(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    said = lab.act("reviewer", 1, "return", note="add a test")
    assert "(return 1 of 3 to patch)" in said and lab.state(1) == "patch"
    lab.push("patcher", 1, "fix/case-1", {"pkg/broken.py": "x = 1\n"})
    lab.act("patcher", 1, "submit", note="again")
    lab.act("reviewer", 1, "accept", note="ok")
    assert "ci return (return 2 of 3 to patch) — now patch" in lab.ci()
    assert "| broken | **FAIL** |" in lab.last(1)["note"]
    lab.act("patcher", 1, "submit", note="again")
    said = lab.act("reviewer", 1, "return", note="still")
    assert "patch was returned 3 times (the limit) — now needs-human" in said
    assert "patch 3 of 3" in lab.ok("show", case=1)


def test_ci_wants_a_test_that_fails_without_the_fix(lab: Lab) -> None:
    lab.start()
    lab.say_nothing(1)
    n = lab.start()  # 두 번째 건 — 관점 security 는 버그 수정이다
    lab.to_review(n, FIX)
    lab.act("reviewer", n, "accept", note="ok")
    lab.ci()
    assert "adds or changes no test" in lab.last(n)["note"]
    lab.push("patcher", n, f"fix/case-{n}", TEST_PASSES_ON_MAIN)
    lab.act("patcher", n, "submit", note="test")
    lab.act("reviewer", n, "accept", note="ok")
    lab.ci()
    assert "passes on main — none shows the bug" in lab.last(n)["note"]
    lab.push("patcher", n, f"fix/case-{n}", TEST_FAILS_ON_MAIN)
    lab.act("patcher", n, "submit", note="test")
    lab.act("reviewer", n, "accept", note="ok")
    assert "— now summary" in lab.ci()
    assert "on main: " in lab.last(n)["note"]


def test_merge_local_merges_into_the_lab_base(lab: Lab) -> None:
    """`scripts/merge-local` 은 옮기기 전 엔진의 merge 와 같다 — 흐름의 저장소 기준 브랜치에 병합 커밋."""
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["scripts/merge-local"]')
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    assert "approve accept — now closed" in lab.human(1, "accept")
    assert lab.main_log().splitlines()[0] == "Merge case #1: problem 1"
    assert "return a + b" in git(lab.dir / "repo.git", "show", "main:pkg/a.py")
    assert lab.pushed() is None


def test_accept_that_does_not_merge_goes_back(lab: Lab) -> None:
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["scripts/merge-local"]')
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    other = lab.tmp / "other"
    git(lab.tmp, "clone", "-q", str(lab.dir / "repo.git"), str(other))
    lab.write(other, {"pkg/a.py": "def add(a, b):\n    return b + a\n"})
    lab.commit(other, "meanwhile on main")
    git(other, "push", "-q", "origin", "main")
    assert "approve return — now patch" in lab.human(1, "accept")
    last = lab.last(1)
    assert (last["name"], last["role"]) == ("approve return", "human")
    assert (
        "did not merge fix/case-1 into main" in last["note"]
        and "pkg/a.py" in last["note"]
    )
    assert "approve accept" not in [e["name"] for e in lab.events(1)]
    assert lab.main_log().splitlines()[0] == "meanwhile on main"


def test_human_return_goes_back_and_is_not_counted(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    for i in range(3):
        lab.to_approve(1)
        lab.human(1, "return", note=f"rename {i}")
        assert (
            lab.state(1) == "patch"
        )  # back = "patch", 세 번째에도 needs-human 이 아니다
        lab.act("patcher", 1, "submit", note="renamed")
    assert "patch 0 of 3" in lab.ok("show", case=1)


def test_human_return_and_drop_at_needs_human(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.act("reviewer", 1, "return", note="add a test")
    lab.act("patcher", 1, "escalate", note="cannot")
    assert lab.state(1) == "needs-human"
    assert "needs-human return — now patch" in lab.human(1, "return", note="try this")
    lab.act("patcher", 1, "escalate", note="still cannot")
    lab.human(1, "drop", note="not worth it")
    assert lab.state(1) == "closed"
    assert "closed (needs-human drop)" in lab.ok("status", "all")
    assert "Merge case" not in lab.main_log()


def test_human_drop_at_approve(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    lab.human(1, "drop", note="no")
    assert "closed (approve drop)" in lab.ok("status", "all")


def test_open_case_limit(lab: Lab) -> None:
    assert [lab.start() for _ in range(3)] == [1, 2, 3]
    out = lab.forge("start")
    assert out.returncode == 1
    assert "3 cases are open (limit 3)" in out.stdout
    lab.say_nothing(1)
    assert lab.start() == 4


def test_todo_oldest_first_and_next_sees_its_own_case(lab: Lab) -> None:
    lab.start()
    lab.start()
    lab.report(2)
    lab.start()  # 배정 글은 건을 만들 때 한 번 — 건 2 의 제목이 생긴 뒤에 만든다
    todo = [x.split(" ", 2) for x in lab.ok("todo").splitlines()]
    assert [(c, r) for c, r, _ in todo] == [
        ("1", "finder"),
        ("2", "patcher"),
        ("3", "finder"),
    ]
    assert todo[1][2].startswith("STEP verify — case #2 problem 2")
    assert lab.act("patcher", 1, "next").startswith("NOTHING — case #1 is report")
    assert lab.act("patcher", 2, "next").startswith("STEP verify — case #2")
    said = lab.act("finder", 3, "next")
    assert "lens: corner-case" in said and "#2 problem 2 [verify]" in said


def test_role_text_commands_come_from_the_steps(lab: Lab) -> None:
    text = lab.ok("role-text", role="patcher")
    rows = [x for x in text.splitlines() if x.startswith(("| verify", "| patch"))]
    assert rows == [
        "| verify | `forge accept FILE` | patch |",
        "| verify | `forge return FILE` | report (returned, with your reasons) |",
        "| patch | `forge submit FILE` | review |",
        "| patch | `forge escalate FILE` | needs-human (only after a return) |",
    ]
    assert "| report | `forge nothing FILE` | closed (nothing to report) |" in lab.ok(
        "role-text", role="finder"
    )


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ('name = "verify"', 'name = "report"', "step 'report': the name is used twice"),
        (
            'name = "report"\nkind = "make"',
            'name = "report"\nkind = "judge"\nby = "model"',
            "step 'report': the first step must be a make step",
        ),
        (
            'back = "patch"',
            'back = "review"',
            "back = 'review' is not a make step before it",
        ),
        (
            'by = "human"\nback',
            'by = "model"\nrole = "approver"\nback',
            "step 'approve': the last step must be a human judge step",
        ),
        (
            'check = ["scripts/branch-pushed"]',
            'check = ["scripts/branch-pushd"]',
            "step 'patch': check names 'scripts/branch-pushd', which is not an executable file",
        ),
        (
            'role = "reviewer"',
            'role = "critic"',
            "step 'review': the role text roles/critic.md does not exist",
        ),
    ],
)
def test_a_wrong_table_is_refused(lab: Lab, old: str, new: str, said: str) -> None:
    lab.edit_table(old, new)
    assert said in lab.refused("status")


def test_ledger_refuses_a_stale_from_state(tmp_path: Path) -> None:
    led = Ledger(tmp_path / "ledger.db")
    n = 1
    led.new_case(n, "a", "")
    led.record(n, "x", "first", "a", "b", "")
    with pytest.raises(Moved):
        led.record(n, "x", "stale", "a", "c", "written against an old state")
    assert led.case(n)["state"] == "b"
    assert [e["name"] for e in led.events(n)] == ["first"]


def test_every_lens_meets_every_area(lab: Lab) -> None:
    """구역 수가 관점 수의 배수여도(실험실의 모양) A*L 건이 모든 (관점, 구역) 짝을 한 번씩 돈다."""
    areas = [".", "sub", "a", "b", "c", "d", "e", "f", "g", "h"]
    toml = lab.dir / "lab.toml"
    toml.write_text(
        toml.read_text()
        .replace('areas = [".", "sub"]', f"areas = {json.dumps(areas)}")
        .replace("open_cases = 3", "open_cases = 1000")
    )
    lenses = list(tomllib.loads(lab.table.read_text())["assign"]["lens"])
    assert len(areas) % len(lenses) == 0
    for _ in range(len(areas) * len(lenses)):
        lab.start()
    firsts = [
        r["assignment"].splitlines()[0]
        for r in lab.db().execute("SELECT * FROM cases ORDER BY n")
    ]
    where = {a: "files directly in `pkg/` (not its sub-directories)" for a in ["."]}
    expected = [
        f"this cycle's lens: {k}; this cycle's area: {where.get(a, f'`pkg/{a}/`')}"
        for k in lenses
        for a in areas
    ]
    assert sorted(firsts) == sorted(expected)


def test_the_engine_names_no_flow_and_no_role() -> None:
    words = {"code-improve", "test-reinforce"}
    for table in (PACKAGE / "flow" / "flows").glob("*/flow.toml"):
        words |= {
            s["role"] for s in tomllib.loads(table.read_text())["step"] if "role" in s
        }
    for f in ENGINE_FILES:
        text = (PACKAGE / "flow" / f).read_text()
        found = [w for w in sorted(words) if re.search(rf"\b{re.escape(w)}\b", text)]
        assert found == [], f


# ── test-reinforce ───────────────────────────────────────────────────────


def tr_report(lab: Lab, n: int, files: dict[str, str] = BREAK) -> None:
    lab.push("finder", n, f"break/case-{n}", files)
    lab.act(
        "finder",
        n,
        "submit",
        note=f"# double unguarded\n\nbreak/case-{n} keeps tests green",
    )


def tr_test(lab: Lab, n: int, files: dict[str, str]) -> None:
    lab.push("writer", n, f"test/case-{n}", files)
    lab.act("writer", n, "submit", note="added a test")


def test_reinforce_end_to_end(tlab: Lab) -> None:
    lab = tlab
    assert lab.start() == 1
    said = lab.act("finder", 1, "next")
    assert said.startswith("STEP report — case #1") and "lens: untested" in said
    tr_report(lab, 1)
    assert lab.act("writer", 1, "next").startswith(
        "STEP test — case #1 double unguarded"
    )
    assert (
        "See the breaking change: git diff origin/main...origin/break/case-1"
        in lab.ok("show", case=1)
    )
    tr_test(lab, 1, GUARDS)
    assert "ci accept — now review" in lab.ci()
    assert "with break/case-1: " in lab.last(1)["note"]
    lab.act("reviewer", 1, "accept", note="guards it")
    lab.human(1, "accept")
    assert lab.state(1) == "closed"
    seed, up = lab.tmp / "seed", lab.pushed()
    assert "double(2) == 4" in git(seed, "show", f"{up}:tests/test_double.py")
    assert "2 * x" in git(
        seed, "show", f"{up}:pkg/c.py"
    )  # 망가뜨리기는 올라가지 않는다
    assert [e["name"] for e in lab.events(1)] == [
        "report submit",
        "test submit",
        "ci accept",
        "review accept",
        "approve accept",
    ]


def test_reinforce_ci_wants_a_test_that_passes_on_main_and_fails_when_broken(
    tlab: Lab,
) -> None:
    lab = tlab
    lab.start()
    tr_report(lab, 1)
    tr_test(lab, 1, WRONG_ON_MAIN)
    assert "ci return (return 1 of 3 to test) — now test" in lab.ci()
    assert "the new tests fail on main's code" in lab.last(1)["note"]
    tr_test(lab, 1, BITES_NOTHING)
    lab.ci()
    assert "passes with break/case-1 — none guards it" in lab.last(1)["note"]
    tr_test(lab, 1, GUARDS)
    assert "— now review" in lab.ci()


def test_reinforce_test_branch_may_not_touch_the_source(tlab: Lab) -> None:
    lab = tlab
    lab.start()
    tr_report(lab, 1)
    lab.push("writer", 1, "test/case-1", {**GUARDS, **FIX})
    why = lab.act("writer", 1, "submit", note="added", ok=False)
    assert (
        "test/case-1 may change only files under tests/; it also changes: pkg/a.py"
        in why
    )
    assert lab.state(1) == "test"


def test_reinforce_breaking_change_must_touch_only_the_source(tlab: Lab) -> None:
    lab = tlab
    lab.start()
    note = "# x\n\nreport"
    why = lab.act("finder", 1, "submit", note=note, ok=False)
    assert "break/case-1 is not in the lab repository yet" in why
    lab.push("finder", 1, "break/case-1", {**BREAK, **GUARDS})
    why = lab.act("finder", 1, "submit", note=note, ok=False)
    assert (
        "may change only files under pkg/ (never tests); it also changes: tests/" in why
    )
    assert lab.events(1) == []


def test_todo_leaves_out_the_human_turns(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    lab.start()
    lab.to_review(2, FIX)
    lab.act("reviewer", 2, "return", note="add a test")
    lab.act("patcher", 2, "escalate", note="cannot")
    assert (lab.state(1), lab.state(2)) == ("approve", "needs-human")
    lab.start()
    assert [x.split(" ", 2)[:2] for x in lab.ok("todo").splitlines()] == [
        ["3", "finder"]
    ]


def test_a_script_judge_stops_at_the_first_failing_check(lab: Lab) -> None:
    lab.start()
    lab.say_nothing(1)
    n = lab.start()  # security — fails_without_fix 가 돌 관점
    lab.to_review(n, {**FIX, **TEST_FAILS_ON_MAIN, "pkg/broken.py": "x = 1\n"})
    lab.act("reviewer", n, "accept", note="ok")
    assert "ci return" in lab.ci()
    note = lab.last(n)["note"]
    assert "| broken | **FAIL** |" in note
    assert "tests fail without the fix" not in note


# ── 방의 서버·모델·사고 (lab.toml [rooms]) ──────────────────────────────


def rooms_of(lab: Lab) -> dict[str, str]:
    roles = ("finder", "patcher", "reviewer", "approver")
    return {r: lab.ok("room-settings", role=r).strip() for r in roles}


def add_rooms(lab: Lab, sections: str) -> None:
    """lab.toml 끝에 [rooms.<역할>] 들을 붙인다."""
    toml = lab.dir / "lab.toml"
    toml.write_text(toml.read_text() + sections)


def test_rooms_default_applies_to_every_role(lab: Lab) -> None:
    assert set(rooms_of(lab).values()) == {"local m1 on"}
    assert "the human role has no rooms" in lab.refused("room-settings", role="human")


def test_rooms_override_changes_only_that_role_and_its_keys(lab: Lab) -> None:
    add_rooms(lab, '\n[rooms.reviewer]\nendpoint = "company"\nmodel = "m2"\n')
    assert rooms_of(lab) == {
        "finder": "local m1 on",
        "patcher": "local m1 on",
        "reviewer": "company m2 on",
        "approver": "local m1 on",
    }


def test_rooms_same_endpoint_different_models_is_accepted(lab: Lab) -> None:
    """무엇을 올릴지는 lab.toml 을 쓰는 사람의 선택이다 — 같은 서버에 모델이 달라도 받는다."""
    add_rooms(lab, '\n[rooms.reviewer]\nmodel = "m2"\n')
    assert lab.ok("status") == ""
    assert rooms_of(lab)["reviewer"] == "local m2 on"
    assert rooms_of(lab)["patcher"] == "local m1 on"


def test_rooms_section_for_a_role_without_rooms_is_refused(lab: Lab) -> None:
    add_rooms(lab, '\n[rooms.writer]\nmodel = "m1"\n')
    why = lab.refused("status")
    assert "[rooms.writer] is not a role with rooms in the flow code-improve" in why


def test_rooms_missing_value_is_refused(lab: Lab) -> None:
    toml = lab.dir / "lab.toml"
    toml.write_text(toml.read_text().replace('thinking = "on"\n', ""))
    assert "the approver rooms have no thinking" in lab.refused("status")


def test_marker_files_are_not_read(lab: Lab) -> None:
    """흐름·역할·건 번호는 환경 값에서만 온다 — 방 폴더의 옛 표식 파일은 읽지 않는다."""
    lab.start()
    d = lab.room("finder", 1)
    for name, value in (("lab", "t"), ("flow", "t"), ("role", "finder"), ("case", "1")):
        (d / f".forge-{name}").write_text(value)
    assert "this room has no role (FORGE_ROLE)" in lab.refused("next", cwd=d)
    assert "there is no case here (FORGE_CASE)" in lab.refused(
        "show", role="finder", cwd=d
    )
    no_flow = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", "status"],
        cwd=d,
        env=lab.env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert no_flow.returncode == 2 and "no flow named ''" in no_flow.stderr


# ── 흐름 폴더의 정의와 `start` 스크립트 ────────────────────────────────


def seed_commit(lab: Lab, files: dict[str, str], msg: str) -> None:
    lab.write(lab.tmp / "seed", files)
    lab.commit(lab.tmp / "seed", msg)


def lab_commit(lab: Lab, files: dict[str, str], msg: str) -> None:
    """실험실 저장소의 기준 브랜치에만 있는 커밋 하나."""
    other = lab.tmp / "lab-main"
    if not other.exists():
        git(lab.tmp, "clone", "-q", str(lab.dir / "repo.git"), str(other))
    git(other, "checkout", "-q", lab.base)
    git(other, "pull", "-q", "origin", lab.base)
    lab.write(other, files)
    lab.commit(other, msg)
    git(other, "push", "-q", "origin", lab.base)


def test_init_copies_the_template_once_and_the_engine_reads_the_copy(lab: Lab) -> None:
    template = PACKAGE / "flow" / "flows" / "code-improve"
    assert lab.table.read_text() == (template / "flow.toml").read_text()
    assert os.access(lab.dir / "flow" / "scripts" / "pull-merge", os.X_OK)
    lab.edit_table("returns = 3", "returns = 2")
    lab.ok("init")  # 고친 정의를 덮어쓰지 않는다
    assert "returns = 2" in lab.table.read_text()
    lab.start()
    lab.report(1)
    assert "(return 1 of 2 to report)" in lab.act("patcher", 1, "return", note="no")
    shutil.rmtree(lab.dir / "flow")
    assert "has no definition" in lab.refused("status")


def test_start_merges_the_seed(lab: Lab) -> None:
    seed_commit(lab, {"pkg/new.py": "N = 1\n"}, "upstream change")
    assert lab.start() == 1
    assert lab.main_log().splitlines()[0] == "upstream change"


def test_lab_only_commits_stay_with_merge(lab: Lab) -> None:
    lab_commit(lab, {"pkg/lab.py": "L = 1\n"}, "lab only")
    seed_commit(lab, {"pkg/new.py": "N = 1\n"}, "upstream change")
    lab.start()
    log = lab.main_log().splitlines()
    assert log[0] == "Merge the seed's main" and {"lab only", "upstream change"} <= set(
        log
    )


def test_lab_only_commits_go_with_reset(lab: Lab) -> None:
    lab.edit_table('start = ["scripts/pull-merge"]', 'start = ["scripts/pull-reset"]')
    lab_commit(lab, {"pkg/lab.py": "L = 1\n"}, "lab only")
    seed_commit(lab, {"pkg/new.py": "N = 1\n"}, "upstream change")
    lab.start()
    log = lab.main_log().splitlines()
    assert log[0] == "upstream change" and "lab only" not in log


def test_a_conflict_starts_no_case_and_says_why(lab: Lab) -> None:
    lab_commit(lab, {"pkg/b.py": "B = 3\n"}, "lab change")
    seed_commit(lab, {"pkg/b.py": "B = 2\n"}, "upstream change")
    why = lab.refused("start")
    assert "the seed's main does not merge cleanly into the lab's main: pkg/b.py" in why
    assert lab.db().execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0


def test_an_unreachable_seed_starts_no_case(lab: Lab) -> None:
    toml = lab.dir / "lab.toml"
    seed = json.dumps(str(lab.tmp / "seed"))
    toml.write_text(toml.read_text().replace(seed, json.dumps(str(lab.tmp / "gone"))))
    assert "could not fetch main from the seed" in lab.refused("start")
    assert lab.db().execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0


def test_without_start_nothing_is_pulled(lab: Lab) -> None:
    lab.edit_table('start = ["scripts/pull-merge"]\n', "")
    seed_commit(lab, {"pkg/new.py": "N = 1\n"}, "upstream change")
    assert lab.start() == 1
    assert "upstream change" not in lab.main_log()


def test_at_the_open_case_limit_no_script_runs(lab: Lab) -> None:
    for _ in range(3):
        lab.start()
    toml = lab.dir / "lab.toml"
    seed = json.dumps(str(lab.tmp / "seed"))
    toml.write_text(toml.read_text().replace(seed, json.dumps(str(lab.tmp / "gone"))))
    out = lab.forge("start")
    assert out.returncode == 1 and "3 cases are open (limit 3)" in out.stdout
    assert "could not fetch" not in out.stderr


def test_a_script_over_the_time_limit_fails(lab: Lab) -> None:
    engine = lab.pkg / "flow" / "flow.py"
    text = engine.read_text()
    assert text.count('    "start": 300,') == 1
    engine.write_text(text.replace('    "start": 300,', '    "start": 1,'))
    slow = lab.dir / "flow" / "scripts" / "slow"
    slow.write_text("#!/bin/sh\nsleep 10\n")
    slow.chmod(0o755)
    lab.edit_table('start = ["scripts/pull-merge"]', 'start = ["scripts/slow"]')
    assert "scripts/slow timed out after 1 s (the start limit)" in lab.refused("start")
    assert lab.db().execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0


def test_a_start_script_that_is_not_there_is_a_table_error(lab: Lab) -> None:
    lab.edit_table('start = ["scripts/pull-merge"]', 'start = ["scripts/nope"]')
    why = lab.refused("status")
    assert "start names 'scripts/nope', which is not an executable file" in why


def test_port_and_board_in_lab_toml_are_refused(lab: Lab) -> None:
    toml = lab.dir / "lab.toml"
    toml.write_text('port = 8791\nboard = "http://127.0.0.1:8790"\n' + toml.read_text())
    assert "`port` and `board` are given by the board now" in lab.refused("status")


def test_a_label_for_a_command_the_step_does_not_have_is_refused(lab: Lab) -> None:
    lab.edit_table('return = "Return to patcher"', 'submit = "Submit"')
    why = lab.refused("status")
    assert (
        "step 'approve': labels names 'submit', which is not a command of this step"
        in why
    )


# ── 기준 브랜치와 승인 때의 스크립트 (2d) ────────────────────────────────


def test_a_lab_without_base_is_refused(lab: Lab) -> None:
    toml = lab.dir / "lab.toml"
    toml.write_text(toml.read_text().replace('base = "main"\n', ""))
    assert "set `base` to the seed's branch this flow starts from" in lab.refused(
        "status"
    )


def test_a_base_other_than_main_is_used_everywhere(tmp_path: Path) -> None:
    """init·당기기·역할 글·검사·병합이 lab.toml 의 `base` 로 돈다 — main 은 원본에 없다."""
    lab = Lab(tmp_path, base="scsc-mx-dev")
    seed = lab.tmp / "seed"
    assert git(seed, "branch", "--list", "main") == ""
    seed_commit(lab, {"pkg/new.py": "N = 1\n"}, "upstream change")
    lab.start()
    assert lab.main_log().splitlines()[0] == "upstream change"
    lab.say_nothing(1)
    n = lab.start()  # 관점 security — "수정 없이는 실패" 검사가 돈다
    text = lab.ok("role-text", role="patcher", case=n)
    assert "origin/scsc-mx-dev" in text and "main" not in text
    lab.to_review(n, {**FIX, **TEST_FAILS_ON_MAIN})
    lab.act("reviewer", n, "accept", note="ok")
    assert "— now summary" in lab.ci()
    note = lab.last(n)["note"]
    assert "merged with `scsc-mx-dev`" in note and "on scsc-mx-dev: " in note
    assert "git diff origin/scsc-mx-dev...origin/fix/case-2" in lab.ok("show", case=n)
    view = json.loads(lab.ok("view-case", case=n))
    assert view["base"] == "scsc-mx-dev" and "pkg/a.py" in view["numstat"]
    lab.act("approver", n, "submit", note="summary")
    lab.human(n, "accept")
    assert lab.state(n) == "closed" and lab.pushed()  # refs/for/scsc-mx-dev


def test_a_do_script_that_is_not_there_is_a_table_error(lab: Lab) -> None:
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["merge"]')
    assert "do names 'merge', which is not an executable file" in lab.refused("status")


def test_do_scripts_get_the_case_facts_and_a_failure_returns_the_case(
    lab: Lab,
) -> None:
    """`do` 는 `start` 와 같은 실행 — 사실은 JSON 표준 입력, 실패의 까닭은 표준 오류의 마지막 줄."""
    seen = lab.tmp / "facts.json"
    script = lab.dir / "flow" / "scripts" / "record"
    script.write_text(
        f"#!/bin/sh\ncat > {seen}\necho first line >&2\necho push refused >&2\nexit 1\n"
    )
    script.chmod(0o755)
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["scripts/record"]')
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    assert "approve return — now patch" in lab.human(1, "accept")
    assert lab.last(1)["note"] == "push refused"
    got = json.loads(seen.read_text())
    # 모든 키의 스크립트가 같은 모양을 받는다: lab.toml(settings)·flow.toml(table)·건의 배정 글
    assert got.pop("settings") == tomllib.loads((lab.dir / "lab.toml").read_text())
    assert got.pop("table") == tomllib.loads(lab.table.read_text())
    assert got.pop("assignment").startswith("this cycle's lens: refactor;")
    assert got == {
        "flow": "t",
        "template": "code-improve",
        "flow_dir": str(lab.dir / "flow"),
        "repo": str(lab.dir / "repo.git"),
        "seed": str(lab.tmp / "seed"),
        "base_branch": "main",
        "case": 1,
        "title": "problem 1",
        "case_branch": "fix/case-1",
        "description": "what changed",
    }


# ── gerrit-push — 받아들인 건을 원본에 리뷰로 올린다(refs/for/<base>) ──────────


def seed_tip(lab: Lab) -> str:
    return git(lab.tmp / "seed", "rev-parse", f"refs/heads/{lab.base}").strip()


def accepted(lab: Lab, n: int) -> str:
    """건 n 을 approve 까지 데려가 사람이 받아들인다 — 엔진의 한 줄을 돌려준다."""
    lab.to_approve(n)
    return lab.human(n, "accept")


def test_gerrit_push_sends_one_commit_on_the_seeds_base(lab: Lab) -> None:
    lab.start()
    seed_commit(lab, {"pkg/new.py": "N = 1\n"}, "upstream meanwhile")
    lab.to_review(1, FIX)
    lab.push("patcher", 1, "fix/case-1", TEST_FAILS_ON_MAIN)  # 건의 브랜치에 커밋이 둘
    lab.act("reviewer", 1, "return", note="add a test")
    lab.act("patcher", 1, "submit", note="Fix add\n\nadd subtracted.")
    assert "approve accept — now closed" in accepted(lab, 1)
    seed, up = lab.tmp / "seed", lab.pushed()
    show = lambda fmt: git(seed, "show", "-s", f"--format={fmt}", up).strip()
    assert show("%P") == seed_tip(lab)  # 부모는 원본 기준 브랜치의 끝 하나
    changed = git(seed, "diff", "--name-only", f"{up}^", up).split()
    assert sorted(changed) == ["pkg/a.py", "tests/test_add.py"]
    assert show("%an <%ae>|%cn <%ce>") == (
        "Flow Tester <tester@example.invalid>|Flow Tester <tester@example.invalid>"
    )
    message = show("%B")
    assert message.startswith("problem 1\n\nFix add\n\nadd subtracted.\n\nChange-Id: I")
    assert re.fullmatch(r"Change-Id: I[0-9a-f]{40}", message.splitlines()[-1])
    assert git(seed, "branch", "--format=%(refname)").split() == ["refs/heads/main"]
    assert (
        lab.main_log().splitlines()[0] == "seed"
    )  # 흐름의 저장소 기준 브랜치는 그대로


def test_an_earlier_case_in_the_lab_base_does_not_go_along(lab: Lab) -> None:
    """흐름의 저장소에만 있는 커밋(예: merge-local 로 병합한 앞선 건)은 이 건과 함께 올라가지 않는다."""
    lab_commit(lab, {"pkg/b.py": "B = 2\n"}, "earlier case")
    lab.start()
    lab.to_review(1, FIX)  # 건의 브랜치는 앞선 건을 품은 기준 브랜치에서 갈라졌다
    accepted(lab, 1)
    seed, up = lab.tmp / "seed", lab.pushed()
    assert git(seed, "diff", "--name-only", f"{up}^", up).split() == ["pkg/a.py"]
    assert git(seed, "show", f"{up}:pkg/b.py") == "B = 1\n"


def test_the_change_id_is_fixed_per_case(lab: Lab) -> None:
    """같은 건을 다시 올리면 같은 Change-Id(새 patchset), 다른 건은 다른 Change-Id."""
    lab.start()
    lab.to_review(1, FIX)
    script = lab.dir / "flow" / "scripts" / "gerrit-push"
    facts = {
        "flow": "t",
        "repo": str(lab.dir / "repo.git"),
        "seed": str(lab.tmp / "seed"),
        "base_branch": "main",
        "title": "problem",
        "case_branch": "fix/case-1",
        "description": "",
    }

    def change_id(case: int) -> str:
        out = subprocess.run(
            [str(script)],
            input=json.dumps({**facts, "case": case}),
            env=lab.env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert out.returncode == 0, out.stderr
        up = lab.pushed()
        git(
            lab.tmp / "seed", "update-ref", "-d", "refs/for/main"
        )  # Gerrit 처럼 다음 push 를 받게
        return git(lab.tmp / "seed", "show", "-s", "--format=%B", up).split()[-1]

    first = change_id(1)
    assert re.fullmatch(r"I[0-9a-f]{40}", first)
    assert change_id(1) == first
    assert change_id(2) != first


def test_a_change_that_does_not_apply_on_the_seed_is_not_accepted(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    seed_commit(lab, {"pkg/a.py": "def add(a, b):\n    return b + a\n"}, "upstream")
    assert "approve return — now patch" in accepted(lab, 1)
    note = lab.last(1)["note"]
    assert note == "fix/case-1 does not apply cleanly on the seed's main: pkg/a.py"
    assert lab.pushed() is None and lab.state(1) == "patch"


def test_without_a_git_identity_nothing_is_pushed(lab: Lab) -> None:
    lab.gitconfig.write_text(
        "[core]\n\tautocrlf = false\n"
    )  # user.name·user.email 없음
    lab.start()
    lab.to_review(1, FIX)
    assert "approve return — now patch" in accepted(lab, 1)
    assert lab.last(1)["note"].startswith("git has no user.name or user.email")
    assert lab.pushed() is None and lab.state(1) == "patch"


def test_an_unreachable_seed_pushes_nothing(lab: Lab) -> None:
    lab.start()
    lab.to_review(1, FIX)
    toml = lab.dir / "lab.toml"
    seed = json.dumps(str(lab.tmp / "seed"))
    toml.write_text(toml.read_text().replace(seed, json.dumps(str(lab.tmp / "gone"))))
    assert "approve return — now patch" in accepted(lab, 1)
    note = lab.last(1)["note"]
    assert note.startswith("could not fetch main from the seed: fatal: ")
    assert "gone" in note and lab.state(1) == "patch"


def test_a_refused_push_says_what_the_server_said(lab: Lab) -> None:
    hook = lab.tmp / "seed" / ".git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'ERROR: missing Change-Id' >&2\nexit 1\n")
    hook.chmod(0o755)
    lab.start()
    lab.to_review(1, FIX)
    assert "approve return — now patch" in accepted(lab, 1)
    note = lab.last(1)["note"]
    assert note.startswith("the seed did not take the change: ! [remote rejected]")
    assert "refs/for/main (pre-receive hook declined)" in note
    assert lab.pushed() is None and lab.state(1) == "patch"


# ── 받아들임이 남기는 것·옛 git (2d 추가) ─────────────────────────────────


def fake_git(lab: Lab, version: str) -> None:
    """PATH 앞에 `git --version` 만 ``version`` 이라고 답하는 git 을 둔다(나머지는 진짜 git 이 한다)."""
    bin_dir = lab.tmp / f"old-git-{version}"
    bin_dir.mkdir()
    real = shutil.which("git", path=ENV["PATH"])
    (bin_dir / "git").write_text(
        '#!/bin/sh\nif [ "$1" = "--version" ]; then echo "git version '
        f'{version}"; exit 0; fi\nexec {real} "$@"\n'
    )
    (bin_dir / "git").chmod(0o755)
    lab.env["PATH"] = f"{bin_dir}{os.pathsep}{lab.env['PATH']}"


def test_what_do_scripts_print_goes_to_the_accept_note(lab: Lab) -> None:
    """성공한 `do` 스크립트의 표준 출력(앞뒤 공백을 뗀)이 받아들임 사건의 글에 붙는다 — 아무것도 안 찍으면 아무것도."""
    flow = lab.dir / "flow" / "scripts"
    (flow / "say").write_text("#!/bin/sh\necho\necho '  went somewhere  '\necho\n")
    (flow / "quiet").write_text("#!/bin/sh\nexit 0\n")
    for name in ("say", "quiet"):
        (flow / name).chmod(0o755)
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["scripts/quiet"]')
    for n in (1, 2):
        lab.start()
        lab.to_review(n, {**FIX, **TEST_FAILS_ON_MAIN})
    accepted(lab, 1)
    assert (lab.last(1)["name"], lab.last(1)["note"]) == ("approve accept", "")
    lab.edit_table('do = ["scripts/quiet"]', 'do = ["scripts/say", "scripts/quiet"]')
    accepted(lab, 2)
    assert lab.last(2)["note"] == "went somewhere"


def test_a_do_scripts_output_is_cut_at_the_bound(lab: Lab) -> None:
    script = lab.dir / "flow" / "scripts" / "loud"
    script.write_text("#!/bin/sh\nprintf 'x%.0s' $(seq 5000)\n")
    script.chmod(0o755)
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["scripts/loud"]')
    lab.start()
    lab.to_review(1, FIX)
    accepted(lab, 1)
    assert lab.last(1)["note"] == "x" * 4000 + "\n… (cut at 4000 characters)"


GERRIT_ANSWER = """#!/bin/sh
echo "" >&2
echo "New Changes:" >&2
echo "  http://gerrit.example.invalid/c/project/+/101 problem 1 [NEW]" >&2
exit 0
"""


def answering_seed(lab: Lab) -> None:
    """원본이 Gerrit 처럼 `remote:` 줄로 새 change 의 주소를 말한다(받는 hook 의 표준 오류)."""
    hook = lab.tmp / "seed" / ".git" / "hooks" / "pre-receive"
    hook.write_text(GERRIT_ANSWER)
    hook.chmod(0o755)


def test_gerrit_push_keeps_where_the_change_went(lab: Lab) -> None:
    answering_seed(lab)
    lab.start()
    lab.to_review(1, FIX)
    assert "approve accept — now closed" in accepted(lab, 1)
    lines = lab.last(1)["note"].splitlines()
    assert re.fullmatch(r"pushed I[0-9a-f]{40} to refs/for/main", lines[0])
    assert lines[1:] == ["http://gerrit.example.invalid/c/project/+/101"]


def test_pull_merge_says_when_git_is_too_old(lab: Lab) -> None:
    fake_git(lab, "2.37.1")
    assert "pull-merge needs git 2.38 or newer; this is git 2.37.1" in lab.refused(
        "start"
    )
    assert lab.db().execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0


def test_gerrit_push_says_when_git_is_too_old(lab: Lab) -> None:
    """최소는 스크립트마다 — 2.39 는 pull-merge(2.38) 에 넉넉하고 gerrit-push(2.40) 에 모자란다."""
    fake_git(lab, "2.39.5")
    lab.start()
    lab.to_review(1, FIX)
    assert "approve return — now patch" in accepted(lab, 1)
    assert lab.last(1)["note"] == (
        "gerrit-push needs git 2.40 or newer; this is git 2.39.5"
    )
    assert lab.pushed() is None


def test_merge_local_says_when_git_is_too_old(lab: Lab) -> None:
    lab.edit_table('start = ["scripts/pull-merge"]\n', "")
    lab.edit_table('do = ["scripts/gerrit-push"]', 'do = ["scripts/merge-local"]')
    fake_git(lab, "2.37.1")
    lab.start()
    lab.to_review(1, FIX)
    accepted(lab, 1)
    assert lab.last(1)["note"] == (
        "merge-local needs git 2.38 or newer; this is git 2.37.1"
    )


def test_flow_scripts_run_on_the_engines_python(lab: Lab) -> None:
    """`#!/usr/bin/env python3` 는 엔진의 인터프리터로 잡힌다 — PATH 앞에 다른 python3 가 있어도. 다른 언어의 스크립트는 그대로."""
    wrong = lab.tmp / "wrong-python"
    wrong.mkdir()
    (wrong / "python3").write_text("#!/bin/sh\necho wrong python >&2\nexit 1\n")
    (wrong / "python3").chmod(0o755)
    lab.env["PATH"] = f"{wrong}{os.pathsep}{lab.env['PATH']}"
    flow = lab.dir / "flow" / "scripts"
    (flow / "which").write_text(
        "#!/usr/bin/env python3\nimport sys\nprint(sys.prefix, sys.version_info[:2])\n"
    )
    (flow / "plain").write_text("#!/bin/sh\necho shell ran\n")
    for name in ("which", "plain"):
        (flow / name).chmod(0o755)
    lab.edit_table(
        'do = ["scripts/gerrit-push"]', 'do = ["scripts/which", "scripts/plain"]'
    )
    assert lab.start() == 1  # start 의 pull-merge 도 엔진의 파이썬으로
    lab.to_review(1, FIX)
    accepted(lab, 1)
    assert lab.last(1)["note"] == f"{sys.prefix} {sys.version_info[:2]}\n\nshell ran"


# ── 단계가 하는 일은 모두 스크립트 (4a) ───────────────────────────────────


def test_an_old_built_in_name_is_refused_saying_what_to_write(lab: Lab) -> None:
    lab.edit_table('check = ["scripts/branch-pushed"]', 'check = ["branch_pushed"]')
    assert (
        "check names 'branch_pushed', which is not an executable file in "
        f"{lab.dir / 'flow'}; steps are scripts since v1.55.0 — copy "
        'scripts/branch-pushed from the code-improve template and write "scripts/branch-pushed"'
    ) in lab.refused("status")


def test_assign_true_is_refused_saying_what_to_write(lab: Lab) -> None:
    lab.edit_table('assign = ["scripts/assign-lens-area"]', "assign = true")
    assert (
        'assign = true is not a list of script paths; write assign = ["scripts/<name>"]'
        in lab.refused("status")
    )


def test_assign_belongs_to_the_first_step(lab: Lab) -> None:
    lab.edit_table(
        'check = ["scripts/branch-pushed"]', 'assign = ["scripts/assign-lens-area"]'
    )
    assert "step 'patch': assign belongs to the first step" in lab.refused("status")


def test_the_assignment_is_written_once_when_the_case_starts(lab: Lab) -> None:
    """`assign` 의 출력이 건에 남고 `next` 가 그것을 말한다 — 다시 돌리지 않는다(뒤에 낸 제목은 없다)."""
    lab.start()
    lab.start()
    text = lab.db().execute("SELECT assignment FROM cases WHERE n = 2").fetchone()[0]
    assert text.startswith("this cycle's lens: security; this cycle's area: `pkg/sub/`")
    lab.report(1)  # 건 2 를 만든 뒤에 낸 제목
    said = lab.act("finder", 2, "next")
    assert text in said and "problem 1" not in said


def test_a_failing_assign_starts_no_case(lab: Lab) -> None:
    script = lab.dir / "flow" / "scripts" / "assign-lens-area"
    script.write_text("#!/bin/sh\necho no area left >&2\nexit 1\n")
    assert "no area left" in lab.refused("start")
    assert lab.db().execute("SELECT COUNT(*) FROM cases").fetchone()[0] == 0


def test_an_old_ledger_is_refused_with_a_sentence(lab: Lab) -> None:
    db = lab.dir / "state" / "ledger.db"
    db.unlink()
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE cases (n INTEGER PRIMARY KEY, state TEXT, lens TEXT, area TEXT)"
    )
    con.commit()
    con.close()
    said = lab.refused("status")
    assert "was written by an older agent-board (it has no cases.assignment)" in said
    assert "Traceback" not in said


def test_a_ledger_without_the_return_destination_is_refused(lab: Lab) -> None:
    """v1.55.0 의 장부(건에 assignment 는 있고 사건에 back 이 없다)도 같은 한 검사가 거절한다."""
    db = lab.dir / "state" / "ledger.db"
    con = sqlite3.connect(db)
    con.execute("ALTER TABLE events DROP COLUMN back")
    con.commit()
    con.close()
    said = lab.refused("status")
    assert "was written by an older agent-board (it has no events.back)" in said


def test_run_scripts_have_their_own_time_limit(lab: Lab) -> None:
    """상한은 키마다(한 곳의 표) — `run` 의 상한이 쓰이고, 행을 남기지 못한 실패는 엔진이 그 까닭을 한 행으로 쓴다."""
    engine = lab.pkg / "flow" / "flow.py"
    text = engine.read_text()
    assert text.count('    "run": 2400,') == 1
    engine.write_text(text.replace('    "run": 2400,', '    "run": 1,'))
    slow = lab.dir / "flow" / "scripts" / "slow"
    slow.write_text("#!/bin/sh\nsleep 10\n")
    slow.chmod(0o755)
    lab.edit_table(
        'run = ["scripts/ci-steps", "scripts/fails-without-fix"]',
        'run = ["scripts/slow", "scripts/ci-steps"]',
    )
    lab.start()
    lab.to_review(1, FIX)
    lab.act("reviewer", 1, "accept", note="ok")
    assert "ci return" in lab.ci()
    note = lab.last(1)["note"]
    assert (
        "| scripts/slow | **FAIL** | `scripts/slow timed out after 1 s (the run limit)` |"
        in note
    )
    assert "| check | pass" not in note  # 첫 실패에서 멈춘다


def test_an_unknown_placeholder_in_a_role_text_stays_as_written(lab: Lab) -> None:
    """역할 글의 `{키}` 는 lab.toml 의 최상위 문자열 값만 채운다 — 모르는 이름은 그대로 남는다(지금까지와 같다)."""
    role = lab.dir / "flow" / "roles" / "patcher.md"
    role.write_text(role.read_text() + "\nsee {nope} and {source} on {base}\n")
    text = lab.ok("role-text", role="patcher", case=1)
    assert "see {nope} and pkg on main" in text


# ── 되돌림이 갈 곳 여럿 (4a-2) ────────────────────────────────────────────


def test_a_list_of_one_back_is_the_same_as_one(lab: Lab) -> None:
    """갈 곳이 하나면 목록으로 적어도 지금과 글자까지 같다 — 명령·사용법·버튼·역할 글."""
    lab.start()
    lab.to_review(1, FIX)
    lab.to_approve(1)
    before = (
        lab.ok("view-case", role="human", case=1),
        lab.ok("role-text", role="reviewer", case=1),
    )
    lab.edit_table('back = "patch"', 'back = ["patch"]')
    after = (
        lab.ok("view-case", role="human", case=1),
        lab.ok("role-text", role="reviewer", case=1),
    )
    assert json.loads(after[0])["commands"] == json.loads(before[0])["commands"]
    assert after[1] == before[1]


def test_a_single_destination_return_names_no_step(lab: Lab) -> None:
    lab.start()
    lab.report(1)
    d = lab.room("patcher", 1)
    (d / "tmp" / "note.md").write_text("no")
    out = lab.forge("return", "report", "tmp/note.md", role="patcher", case=1, cwd=d)
    assert out.returncode == 2 and "usage: forge return FILE" in out.stderr


# 갈 곳이 여럿인 작은 표 — 템플릿의 역할 글을 빌려 쓴다. 스크립트는 흐름 폴더의 표식 파일로 실패한다.
# 스크립트·병합 실패가 가는 곳은 첫 곳(report)이 아닌 patch — 적힌 곳을 무시하고 첫 곳으로 가는 잘못을 잡게
SMALL = """
name = "small"
branch = "fix/case-{n}"

[limits]
returns = 2

[[step]]
name = "report"
kind = "make"
role = "finder"

[[step]]
name = "patch"
kind = "make"
role = "patcher"

[[step]]
name = "review"
kind = "judge"
by = "model"
role = "reviewer"
back = ["report", "patch"]

[[step]]
name = "ci"
kind = "judge"
by = "script"
back = ["report", "patch"]
merge_back = "patch"
run = [{ script = "scripts/judge", back = "patch" }]

[[step]]
name = "approve"
kind = "judge"
by = "human"
back = ["report", "patch"]
do = [{ script = "scripts/deliver", back = "patch" }]
"""
MARKED = """#!/bin/sh
cat > /dev/null
if [ -f "$(dirname "$0")/../NAME-fails" ]; then
  echo '| NAME | **FAIL** | `no` |'; echo 'NAME said no' >&2; exit 1
fi
echo '| NAME | pass | `ok` |'
"""


def small(lab: Lab, table: str = SMALL) -> None:
    lab.table.write_text(table)
    for name in ("judge", "deliver"):
        script = lab.dir / "flow" / "scripts" / name
        script.write_text(MARKED.replace("NAME", name))
        script.chmod(0o755)


def small_to_review(lab: Lab, n: int) -> None:
    lab.act("finder", n, "submit", note=f"# problem {n}\n\nreport")
    lab.push("patcher", n, f"fix/case-{n}", FIX)
    lab.act("patcher", n, "submit", note="patched")


def returns_of(lab: Lab, n: int) -> list[tuple[str, str, str]]:
    rows = lab.db().execute(
        "SELECT name, to_state, back FROM events WHERE case_n = ? ORDER BY id", (n,)
    )
    return [tuple(r) for r in rows if r["name"].endswith(" return")]


def test_with_several_destinations_a_model_names_the_step(lab: Lab) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    said = lab.act("reviewer", 1, "next")
    assert "Finish with one of: forge accept FILE, forge return <step> FILE" in said
    text = lab.ok("role-text", role="reviewer", case=1)
    for b in ("report", "patch"):
        assert (
            f"| review | `forge return {b} FILE` | {b} (returned, with your reasons) |"
            in text
        )
    why = lab.act("reviewer", 1, "return", note="no", ok=False)
    assert (
        "the review step returns to one of: report, patch — "
        "name it: forge return <step> FILE (it names none)"
    ) in why
    d = lab.room("reviewer", 1)
    out = lab.forge("return", "review", "tmp/note.md", role="reviewer", case=1, cwd=d)
    assert out.returncode == 2 and "('review' is not one of them)" in out.stderr
    assert "review return (return 1 of 2 to report) — now report" in lab.act(
        "reviewer", 1, "return", "report", note="start over"
    )
    assert returns_of(lab, 1) == [("review return", "report", "report")]


def test_returns_are_counted_per_destination_and_needs_human_sends_back_there(
    lab: Lab,
) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    lab.act("reviewer", 1, "return", "patch", note="fix it")
    lab.act("patcher", 1, "submit", note="fixed")
    lab.act("reviewer", 1, "return", "report", note="rethink")
    assert "returns so far: report 1 of 2, patch 1 of 2" in lab.ok("show", case=1)
    lab.act("finder", 1, "submit", note="# problem 1\n\nreport again")
    lab.act("patcher", 1, "submit", note="patched again")
    said = lab.act("reviewer", 1, "return", "report", note="again")
    assert "report was returned 2 times (the limit) — now needs-human" in said
    assert returns_of(lab, 1)[-1] == ("review return", "needs-human", "report")
    assert "needs-human return — now report" in lab.human(1, "return", note="go on")


def test_a_script_judge_returns_where_the_failing_entry_says(lab: Lab) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    lab.act("reviewer", 1, "accept", note="ok")
    (lab.dir / "flow" / "judge-fails").touch()
    assert "ci return (return 1 of 2 to patch) — now patch" in lab.ci()
    assert "| judge | **FAIL** | `no` |" in lab.last(1)["note"]


def test_a_branch_that_does_not_merge_goes_to_merge_back(lab: Lab) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    lab.act("reviewer", 1, "accept", note="ok")
    lab_commit(lab, {"pkg/a.py": "def add(a, b):\n    return b + a\n"}, "meanwhile")
    assert "ci return (return 1 of 2 to patch) — now patch" in lab.ci()
    assert "| merge with main | **FAIL** |" in lab.last(1)["note"]


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            'run = [{ script = "scripts/judge", back = "patch" }]',
            'run = ["scripts/judge"]',
            "step 'ci': run entry 'scripts/judge' needs back = one of report, patch",
        ),
        (
            'merge_back = "patch"\n',
            "",
            "step 'ci': merge_back = one of report, patch is needed",
        ),
        (
            'do = [{ script = "scripts/deliver", back = "patch" }]',
            'do = [{ script = "scripts/deliver", back = "summary" }]',
            "step 'approve': do entry 'scripts/deliver': back = 'summary' is not one of",
        ),
        (
            'do = [{ script = "scripts/deliver", back = "patch" }]',
            'do = []\nlabels = { return = "Back" }',
            "step 'approve': labels.return is for one destination",
        ),
    ],
)
def test_several_destinations_need_the_table_to_say_where(
    lab: Lab, old: str, new: str, said: str
) -> None:
    assert SMALL.count(old) == 1
    small(lab, SMALL.replace(old, new))
    assert said in lab.refused("status")


def test_the_human_gets_one_return_button_per_destination(lab: Lab) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    lab.act("reviewer", 1, "accept", note="ok")
    lab.ci()
    view = json.loads(lab.ok("view-case", role="human", case=1))
    assert [(c["name"], c.get("to"), c["label"]) for c in view["commands"]] == [
        ("accept", None, "Accept"),
        ("return", "report", "Return to report"),
        ("return", "patch", "Return to patch"),
        ("drop", None, "Drop"),
    ]
    assert "approve return — now patch" in lab.human(
        1, "return", "patch", note="rename"
    )
    assert returns_of(lab, 1)[-1] == ("approve return", "patch", "patch")


def test_a_failing_do_returns_where_its_entry_says(lab: Lab) -> None:
    small(lab)
    lab.start()
    small_to_review(lab, 1)
    lab.act("reviewer", 1, "accept", note="ok")
    lab.ci()
    (lab.dir / "flow" / "deliver-fails").touch()
    assert "approve return — now patch" in lab.human(1, "accept")
    assert lab.last(1)["note"] == "deliver said no"


def test_description_is_the_latest_text_of_any_destination(lab: Lab) -> None:
    small(lab)
    seen = lab.tmp / "facts.json"
    (lab.dir / "flow" / "scripts" / "deliver").write_text(f"#!/bin/sh\ncat > {seen}\n")
    lab.start()
    small_to_review(lab, 1)  # report 의 글 다음에 patch 의 글 "patched"
    lab.act("reviewer", 1, "accept", note="ok")
    lab.ci()
    lab.human(1, "accept")
    assert json.loads(seen.read_text())["description"] == "patched"


def test_init_reads_a_seed_only_as_an_address(lab: Lab) -> None:
    """`git clone … -- <seed> <repo.git>` — "-" 로 시작하는 seed 도 주소로만 읽는다(옵션이 되지 않는다)."""
    shutil.rmtree(lab.dir / "repo.git")
    toml = lab.dir / "lab.toml"
    seed = json.dumps(str(lab.tmp / "seed"))
    toml.write_text(toml.read_text().replace(seed, json.dumps("--upload-pack=true")))
    out = lab.forge("init")
    assert out.returncode != 0
    assert f"repository '{lab.dir / 'repo.git'}' does not exist" not in out.stderr
    assert "--upload-pack=true" in out.stderr  # 주소로 읽고 거절한다
