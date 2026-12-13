"""흐름의 초안 (4b-1) — steps.json 과 그것에서 만들어 내는 lab.toml·flow.toml, 쓰였다, 검사."""

from __future__ import annotations

import json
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
