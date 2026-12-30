"""wiki — agent-cli 가 `~/.agent-cli/wikis/<이름>/` 에 쌓는 것을 읽는다 (v1.77.0).

    index.md       목차 — 문서마다 한 줄 ``- `ports.md` — …``
    <주제>.md       문서
    log.md         정리의 기록 — 항목이 ``## `` 로 시작하고 끝에 덧붙는다
    wiki.json      정리에 쓸 모델 ``{endpoint, model, thinking}``
    inbox/*.md     다음 정리를 기다리는 메모
    inbox/<묶음>/   흐름의 건 하나의 메모 — ``decisions.md`` 가 생기면 다음 정리에 들어간다(`flow.bundle`)

보드가 쓰는 것은 ``wiki.json`` 과 ``decisions.md``, 그리고 흐름을 Start 할 때 만드는 빈 폴더(:func:`make`)뿐이다. 나머지는 agent-cli 가 쓰고, 정리도 그 명령이 한다
(`side_run.tidy`). 읽을 이름은 언제나 있는 것의 목록에서 찾는다 — 받은 글자로 경로를 만들지 않는다.
"""

from __future__ import annotations

import re
from pathlib import Path

from agent_board import json_file
from agent_board.flow_env import NAME

INDEX, LOG, SETTINGS = "index.md", "log.md", "wiki.json"
INBOX, DECISIONS = "inbox", "decisions.md"
LOG_SHOWN = 20  # 화면에 보이는 정리 기록의 수


def root() -> Path:
    return Path.home() / ".agent-cli" / "wikis"


def folders() -> dict[str, Path]:
    """있는 wiki — 이름(흐름의 이름과 같은 규칙) → 폴더, 이름 순."""
    try:
        found = sorted(p for p in root().iterdir() if p.is_dir())
    except OSError:
        return {}
    return {p.name: p for p in found if NAME.fullmatch(p.name)}


def make(name: str) -> None:
    """그 wiki 의 빈 폴더를 만든다. 이미 있으면 그대로 둔다. ``name`` 은 정의의 판정(`definition.problem`)을 지난 이름이다."""
    (root() / name).mkdir(parents=True, exist_ok=True)


def _markdown(place: Path, *but: str) -> list[Path]:
    return [
        p
        for p in sorted(place.glob("*.md"))
        if p.name not in but and not p.name.startswith(".")
    ]


def pages(folder: Path) -> dict[str, Path]:
    """문서 — 파일 이름 → 자리."""
    return {p.name: p for p in _markdown(folder, INDEX, LOG)}


def text(path: Path) -> str:
    """사람이 고칠 수 있는 글 — 없으면 "", 깨진 글자는 바꿔 읽는다."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def lines(folder: Path) -> dict[str, str]:
    """문서 → 목차의 한 줄. 목차에 없는 문서도 "" 로 있다."""
    index = dict(
        re.findall(r"^- `([^`]+)`[\s—:-]*(.*)$", text(folder / INDEX), re.MULTILINE)
    )
    return {name: index.get(name, "").strip() for name in pages(folder)}


def bundles(folder: Path) -> list[Path]:
    """`inbox/` 의 묶음들."""
    return [p for p in sorted((folder / INBOX).glob("*")) if p.is_dir()]


def notes(folder: Path) -> tuple[int, int]:
    """(다음 정리를 기다리는 메모, 열린 건이 쥔 메모)의 수."""
    waiting, held = len(_markdown(folder / INBOX)), 0
    for place in bundles(folder):
        n = len(_markdown(place, DECISIONS))
        if (place / DECISIONS).exists():
            waiting += n
        else:
            held += n
    return waiting, held


def log(folder: Path) -> tuple[list[str], bool]:
    """(정리 기록의 항목들, 새것부터 :data:`LOG_SHOWN` 개까지. 더 있는가)."""
    found = re.split(r"^(?=## )", text(folder / LOG), flags=re.MULTILINE)
    entries = [e.strip() for e in found if e.startswith("## ")][::-1]
    return entries[:LOG_SHOWN], len(entries) > LOG_SHOWN


def tidy_with(folder: Path) -> dict | None:
    """정리에 쓸 ``{endpoint, model, thinking}`` — 서버와 모델을 고르지 않았으면 None."""
    got = json_file.read(folder / SETTINGS)
    return got if got and got.get("endpoint") and got.get("model") else None


def set_tidy_with(folder: Path, endpoint: str, model: str, thinking: str) -> None:
    who = {"endpoint": endpoint, "model": model, "thinking": thinking}
    json_file.write(folder / SETTINGS, who)
