"""흐름의 초안 (4b-1) — steps.json 과 그것에서 만들어 내는 lab.toml·flow.toml, 쓰였다, 검사."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib")  # 초안 모듈은 엔진 패키지 — 3.11+

from agent_board.flow import draft

ROOMS = {"endpoint": "local", "model": "m1", "thinking": "on", "roles": {}}


def given(**more) -> dict:
    return {"name": "wifi", "seed": "/seed", "base": "dev", "rooms": ROOMS, **more}


def started(tmp_path: Path, template: str = "code-improve") -> Path:
    folder = tmp_path / "ws" / "p1" / "draft"
    folder.mkdir(parents=True)
    draft.from_template(folder, template, given())
    return folder


def meaning(table: dict) -> dict:
    """엔진이 읽는 뜻 — 판정의 back 은 목록(없으면 가장 가까운 앞의 만들기), 만들기의 over 는 값(없으면 needs-human)."""
    steps = []
    for i, s in enumerate(table["step"]):
        s = dict(s)
        if s["kind"] == "make":
            s.setdefault("over", "needs-human")
        else:
            makes = [t["name"] for t in table["step"][:i] if t["kind"] == "make"]
            back = s.get("back", makes[-1:])
            s["back"] = [back] if isinstance(back, str) else back
        steps.append(s)
    return {**table, "step": steps}


@pytest.mark.parametrize("template", ["code-improve", "test-reinforce"])
def test_a_template_made_again_from_steps_json_means_the_same(tmp_path, template):
    folder = started(tmp_path, template)
    made = tomllib.loads((folder / "flow" / "flow.toml").read_text())
    original = tomllib.loads((draft.TEMPLATES / template / "flow.toml").read_text())
    assert meaning(made) == meaning(original)
    for sub in ("roles", "scripts"):
        names = {p.name for p in (draft.TEMPLATES / template / sub).iterdir()}
        assert {p.name for p in (folder / "flow" / sub).iterdir()} == names


def test_lab_toml_has_the_engine_keys_rooms_and_the_scripts_settings(tmp_path):
    folder = tmp_path / "d"
    folder.mkdir()
    rooms = {**ROOMS, "roles": {"reviewer": {"model": "m2"}}}
    settings = 'source = "pkg"\n\n[ci]\ntest_dir = "tests"'
    draft.from_template(folder, "code-improve", given(rooms=rooms, settings=settings))
    lab = tomllib.loads((folder / "lab.toml").read_text())
    assert lab == {
        "flow": "code-improve",
        "seed": "/seed",
        "base": "dev",
        "open_cases": 10,
        "source": "pkg",
        "ci": {"test_dir": "tests"},
        "rooms": {
            "endpoint": "local",
            "model": "m1",
            "thinking": "on",
            "reviewer": {"model": "m2"},
        },
    }
    assert (folder / "house-rules.md").read_text() == "## House rules\n"


def test_generating_twice_gives_the_same_files(tmp_path):
    folder = started(tmp_path)
    first = [(folder / f).read_text() for f in ("lab.toml", "flow/flow.toml")]
    draft.generate(folder)
    assert [(folder / f).read_text() for f in ("lab.toml", "flow/flow.toml")] == first


def test_template_steps_start_written_and_a_new_text_unwrites(tmp_path):
    folder = started(tmp_path)
    steps = draft.read_steps(folder)["steps"]
    assert all(draft.written(folder, s) for s in steps)
    assert steps[0]["about"].startswith("Read this cycle's area")  # 템플릿 표의 about
    changed = {**steps[0], "about": "something else"}
    assert not draft.written(folder, changed)


def test_steps_json_is_the_only_source_of_the_text(tmp_path):
    folder = started(tmp_path)
    d = draft.read_steps(folder)
    d["steps"][0]["about"] = "new text"
    draft.write_steps(folder, d)
    draft.generate(folder)
    made = tomllib.loads((folder / "flow" / "flow.toml").read_text())
    assert made["step"][0]["about"] == "new text"
    assert (
        json.loads((folder / "steps.json").read_text())["steps"][0]["about"]
        == "new text"
    )


# ── 검사 ────────────────────────────────────────────────────────────────

SRC = Path(__file__).resolve().parent.parent
GIT_ENV = {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "HOME": os.devnull,
}


@pytest.fixture
def seed(tmp_path, monkeypatch) -> Path:
    """기준 브랜치 dev 가 있는 원본, 엔진은 이 트리의 것(PYTHONPATH)."""
    monkeypatch.setenv("PYTHONPATH", str(SRC))
    for k, v in GIT_ENV.items():
        monkeypatch.setenv(k, v)
    repo = tmp_path / "seed"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "init", "-q", "-b", "dev"], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "seed"], check=True)
    return repo


def checked(tmp_path: Path, seed: Path, base: str = "dev") -> tuple[Path, dict]:
    folder = tmp_path / "ws" / "p1" / "draft"
    folder.mkdir(parents=True)
    draft.from_template(folder, "code-improve", given(seed=str(seed), base=base))
    return folder, draft.check(folder)


def test_a_template_draft_is_ready_to_create(tmp_path, seed):
    folder, got = checked(tmp_path, seed)
    assert got == {"ok": True, "said": "Ready to create"}
    assert json.loads((folder / "check.json").read_text()) == got


def test_a_seed_without_the_base_branch_is_said(tmp_path, seed):
    _folder, got = checked(tmp_path, seed, base="main")
    assert got == {"ok": False, "said": f"the seed {seed} has no branch main"}


def test_an_unreachable_seed_is_said(tmp_path, seed):
    _folder, got = checked(tmp_path, tmp_path / "gone")
    assert not got["ok"] and got["said"].startswith(
        f"could not reach the seed {tmp_path / 'gone'}: "
    )


def test_what_the_engine_refuses_is_said_in_its_words(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    (
        folder / "flow" / "scripts" / "pull-merge"
    ).unlink()  # 표 머리의 start — 단계가 아니라 "쓰였다" 와 무관
    got = draft.check(folder)
    assert not got["ok"]
    assert (
        "start names 'scripts/pull-merge', which is not an executable file"
        in got["said"]
    )


def test_an_unwritten_step_is_said_first(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    d = draft.read_steps(folder)
    d["steps"][3]["about"] = "a new text"
    draft.write_steps(folder, d)
    assert draft.check(folder) == {
        "ok": False,
        "said": "1 step has no prompt or script yet: review",
    }


def test_the_board_calls_check_through_the_flow_entry(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    out = subprocess.run(
        [sys.executable, "-m", "agent_board.flow", "draft", str(folder), "check"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout) == {"ok": True, "said": "Ready to create"}


# ── 고치기 — steps.json 을 쓰는 단 하나의 길 ────────────────────────────


def names(folder: Path) -> list[str]:
    return [s["name"] for s in draft.read_steps(folder)["steps"]]


def all_written(folder: Path) -> bool:
    return all(draft.written(folder, s) for s in draft.read_steps(folder)["steps"])


def test_order_returns_limits_and_settings_do_not_unwrite(tmp_path, seed):
    """D2: 순서·되돌림의 갈 곳·상한에서 할 일·흐름 설정을 고쳐도 "쓰였다" 는 그대로."""
    folder, _ = checked(tmp_path, seed)
    draft.edit(folder, {"op": "right", "sel": 1})  # verify ↔ patch
    draft.edit(folder, {"op": "left", "sel": 2})
    assert names(folder)[:3] == ["report", "verify", "patch"]
    draft.edit(
        folder, {"op": "step", "sel": 3, "has_back": "1", "back": ["report", "patch"]}
    )
    draft.edit(folder, {"op": "step", "sel": 0, "over": "needs-human"})
    draft.edit(
        folder,
        {"op": "settings", "sel": 0, "open_cases": "4", "settings": 'source = "x"'},
    )
    assert all_written(folder)
    d = draft.read_steps(folder)
    assert d["steps"][3]["back"] == ["report", "patch"] and d["open_cases"] == 4
    assert d["steps"][0]["over"] == "needs-human"


@pytest.mark.parametrize(
    "op",
    [
        {"about": "a different job"},
        {"role": "critic"},
        {"mode": "judge-model"},
    ],
)
def test_text_role_or_mode_unwrites_the_step(tmp_path, seed, op):
    folder, _ = checked(tmp_path, seed)
    draft.edit(folder, {"op": "step", "sel": 2, **op})  # patch
    step = draft.read_steps(folder)["steps"][2]
    assert not draft.written(folder, step)
    assert draft.check(folder)["said"].startswith(
        "1 step has no prompt or script yet: patch"
    )


def test_an_added_step_is_not_written_and_removing_it_restores(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    assert draft.edit(folder, {"op": "add", "sel": 1}) == {"sel": 2}
    assert names(folder)[2] == "step-8"
    assert not draft.check(folder)["ok"]
    draft.edit(folder, {"op": "remove", "sel": 2})
    assert names(folder)[2] == "patch" and draft.check(folder)["ok"]


def test_moving_or_removing_drops_returns_that_no_longer_point_back(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    draft.edit(
        folder, {"op": "remove", "sel": 2}
    )  # patch — review·ci·approve 가 가리키던 곳
    steps = draft.read_steps(folder)["steps"]
    assert all("patch" not in s.get("back", []) for s in steps)


def test_renaming_a_step_renames_the_returns_to_it(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    draft.edit(folder, {"op": "step", "sel": 2, "name": "fix"})
    steps = draft.read_steps(folder)["steps"]
    assert steps[2]["name"] == "fix" and steps[3]["back"] == ["fix"]
    assert all_written(folder)  # 이름은 쓰였다를 건드리지 않는다(시안)
    with pytest.raises(draft.DraftError, match="There is already a step named review"):
        draft.edit(folder, {"op": "step", "sel": 2, "name": "review"})


# ── 방이 쓸 수 있는 값 — 초안 폴더는 방의 작업 폴더 안이다 ─────────────────


def test_a_flow_name_outside_the_rule_is_said_first(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    d = draft.read_steps(folder)
    d["name"] = "../evil"  # 방이 steps.json 을 직접 쓴다
    draft.write_steps(folder, d)
    got = draft.check(folder)
    assert not got["ok"] and got["said"].startswith(
        "The flow name '../evil' is not allowed"
    )


@pytest.mark.parametrize(("field", "value"), [("role", "../../x"), ("name", "a/b")])
def test_a_role_or_step_name_outside_the_rule_is_refused(tmp_path, seed, field, value):
    folder, _ = checked(tmp_path, seed)
    with pytest.raises(draft.DraftError, match="is not allowed"):
        draft.edit(folder, {"op": "step", "sel": 2, field: value})


def test_a_role_written_outside_the_rule_is_said_and_its_file_not_read(tmp_path, seed):
    """방이 steps.json 에 직접 쓴 역할 — 검사가 말하고, "쓰였다" 는 그 이름으로 파일을 찾지 않는다."""
    folder, _ = checked(tmp_path, seed)
    outside = folder.parent / "x.md"
    outside.write_text("outside the flow folder")
    d = draft.read_steps(folder)
    d["steps"][2]["role"] = "../../x"
    d["steps"][2]["written"] = draft.step_hash(d["steps"][2])
    draft.write_steps(folder, d)
    assert not draft.written(folder, d["steps"][2])
    assert draft.check(folder)["said"].startswith("The role '../../x' is not allowed")


def test_a_seed_that_looks_like_an_option_is_only_an_address(tmp_path, seed):
    """`git ls-remote -- <seed>` — "-" 로 시작하는 주소가 옵션(`--upload-pack=<명령>`)이 되지 않는다."""
    marker = tmp_path / "ran"
    said = draft.seed_says(f"--upload-pack=touch {marker}", "dev")
    assert said.startswith("could not reach the seed --upload-pack=")
    assert not marker.exists()


# ── 템플릿의 스크립트가 읽는 설정 ──────────────────────────────────────


@pytest.mark.parametrize("template", ["code-improve", "test-reinforce"])
def test_a_template_draft_starts_with_the_settings_its_scripts_read(tmp_path, template):
    """템플릿의 settings.toml 이 시작값 — 그것으로 만든 사실로 첫 건의 assign 이 돈다(빈 설정이면 KeyError 였다)."""
    folder = started(tmp_path, template)
    d = draft.read_steps(folder)
    assert d["settings"] == (draft.TEMPLATES / template / "settings.toml").read_text()
    facts = {
        "flow": "wifi",
        "flow_dir": str(folder / "flow"),
        "repo": str(folder / "repo.git"),
        "seed": "/seed",
        "base_branch": "dev",
        "settings": tomllib.loads((folder / "lab.toml").read_text()),
        "table": tomllib.loads((folder / "flow" / "flow.toml").read_text()),
        "case": 1,
        "cases": [],
    }
    out = subprocess.run(
        [str(folder / "flow" / "scripts" / "assign-lens-area")],
        input=json.dumps(facts),
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith("  this cycle's lens: ")
    for key in ("source", "ext", "python", "areas"):
        assert key in facts["settings"]
    assert set(facts["settings"]["ci"]) == {"test_dir", "test_skip", "test_cmd", "step"}


# ── 만드는 방 (4b-2) ────────────────────────────────────────────────────


def test_there_is_no_draft_set_today(tmp_path, seed):
    folder, _ = checked(tmp_path, seed)
    (tmp_path / "s.json").write_text("{}")
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "agent_board.flow",
            "draft-set",
            "review",
            str(tmp_path / "s.json"),
        ],
        env={**os.environ, "FORGE_DRAFT": str(folder)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 2 and "recorded" not in out.stdout
