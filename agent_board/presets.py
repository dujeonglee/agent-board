"""흐름 프리셋 (v1.60.0, 실험 기능) — 프리셋은 초안의 시작값이다. 고르면 초안에 복사되고, 그 뒤로 프리셋과 흐름은
아무 관계가 없다.

- 모양: ``flow.json`` 과 같되 ``name``·``auditor``·``at_once``·``wiki``·``tidy``·``goal`` 이 없고 모델 단계의 ``models`` 줄마다 ``endpoint``·``model`` 이 없다. ``description``·
  ``audit``(감사의 보고 글)·단계의 ``why``·``does`` 는 프리셋에만 있는 열쇠(초안으로 옮기지 않는다). **파일 이름(확장자 뺀 것)이 프리셋의 이름**이고 흐름 이름의 시작값이다.
- ``description`` 은 무엇을 하는가와 언제 쓰는가(딸려 오는 것은 네 줄: 용도, ``Use when:``, ``Not for:``, ``Needs:``), ``does`` 는 그 단계가 하는 일 한 줄이다.
  흐름을 쓰는 모델이 둘을 읽는다(``writer.flow_query``) — ``description`` 은 고르는 화면에도 보인다.
- 폴더 둘: 딸려 오는 것 ``agent_board/flow/presets/*.json``, 사용자의 것 ``<flows_root>/.presets/*.json``. 같은 이름이면
  사용자의 것만 보인다.
- 판정: ``definition.preset_problem`` — 흐름의 판정 그대로.
- 흐름을 프리셋으로 저장(``save_flow``)은 ``definition.as_preset`` 을 쓴다(있으면 덮어쓴다). 내 프리셋
  지우기(``discard``)는 파일을 ``flows/.trash/`` 로 옮긴다(흐름의 Delete 와 같은 규칙). 딸려 온 것은 지우지 못한다.
"""

from __future__ import annotations

import json
from pathlib import Path

from agent_board import osdep
from agent_board.config import Config
from agent_board.flow.definition import (
    FLOW_FILE,
    as_preset,
    preset_problem,
)
from agent_board.flow_env import PRESETS_DIR
from agent_board.flows import trash_place

BUILTIN = (
    Path(__file__).resolve().parent / "flow" / "presets"
)  # 보드에 딸려 오는 프리셋
SUFFIX = ".json"


class PresetProblem(Exception):
    """프리셋으로 할 수 없는 일 — 글은 화면에 보일 한 문장."""


def yours(config: Config) -> Path:
    return config.flows_root / PRESETS_DIR


def _files(config: Config) -> dict[str, tuple[Path, bool]]:
    """이름 → (파일, 내 것인가). 같은 이름이면 사용자의 것이 딸려 온 것을 가린다."""
    found: dict[str, tuple[Path, bool]] = {}
    for folder, mine in ((BUILTIN, False), (yours(config), True)):
        if folder.is_dir():
            for f in sorted(folder.glob(f"*{SUFFIX}")):
                found[f.stem] = (f, mine)
    return found


def _row(name: str, path: Path, mine: bool) -> dict:
    """목록의 한 줄 — 이름, 내 것인가, 설명, 감사의 보고 글과 단계마다의 까닭, 단계 이름들, 문제
    문장(없으면 None), 고를 수 있으면 정의."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    why = preset_problem(name, raw)
    raw = raw if isinstance(raw, dict) else {}
    listed = raw.get("steps")
    steps = (
        [s for s in listed if isinstance(s, dict)] if isinstance(listed, list) else []
    )
    definition = None
    if why is None:
        definition = {"rules": str(raw.get("rules") or ""), "steps": raw["steps"]}
    return {
        "name": name,
        "yours": mine,
        "description": str(raw.get("description") or ""),
        "audit": str(raw.get("audit") or ""),
        "why": {str(s.get("name") or ""): str(s["why"]) for s in steps if s.get("why")},
        "steps": [str(s.get("name") or "") for s in steps],
        "problem": why,
        "flow": definition,
    }


def listing(config: Config) -> list[dict]:
    """고르는 화면의 목록 — 이름 순."""
    return [
        _row(name, path, mine) for name, (path, mine) in sorted(_files(config).items())
    ]


def save_flow(config: Config, name: str) -> Path:
    """흐름 ``name`` 을 내 프리셋 ``<name>.json`` 으로 — ``definition.as_preset``. 있으면 덮어쓴다."""
    flow = json.loads(
        (config.flows_root / name / FLOW_FILE).read_text(encoding="utf-8")
    )
    folder = yours(config)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}{SUFFIX}"
    target.write_text(
        json.dumps(as_preset(flow), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return target


def discard(config: Config, name: str) -> Path:
    """내 프리셋 ``name`` 을 ``flows/.trash/`` 로 → 옮긴 자리. 딸려 온 것·없는 것은 `PresetProblem`."""
    found = _files(config).get(name)
    if found is None:
        raise PresetProblem(f"There is no preset named {name}.")
    path, mine = found
    if not mine:
        raise PresetProblem(f"{name} comes with the board and cannot be deleted.")
    dest = Path(f"{trash_place(config.flows_root, name)}{SUFFIX}")
    osdep.replace(path, dest)
    return dest
