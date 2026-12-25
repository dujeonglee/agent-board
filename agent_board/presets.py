"""흐름 프리셋 (v1.60.0, 실험 기능) — 프리셋은 초안의 시작값이다. 고르면 초안에 복사되고, 그 뒤로 프리셋과 흐름은
아무 관계가 없다.

- 모양: ``flow.json`` 과 같되 ``name`` 이 없고 모델 단계의 ``models`` 줄마다 ``endpoint``·``model`` 이 없다. ``description`` 은 프리셋에만
  있는 열쇠(고르는 화면용, 초안으로 옮기지 않는다). **파일 이름(확장자 뺀 것)이 프리셋의 이름**이고 흐름 이름의 시작값이다.
- 폴더 둘: 딸려 오는 것 ``agent_board/flow/presets/*.json``, 사용자의 것 ``<flows_root>/.presets/*.json``. 같은 이름이면
  사용자의 것만 보인다.
- 판정: 이름을 파일 이름으로, 모델 줄마다 서버·모델을 자리 채움 값으로 넣은 뒤 ``definition.problem`` 그대로.
- 흐름을 프리셋으로 저장(``save_flow``)은 ``flow.json`` 에서 이름과 서버·모델을 뺀 것을 쓴다(있으면 덮어쓴다). 내 프리셋
  지우기(``discard``)는 파일을 ``flows/.trash/`` 로 옮긴다(흐름의 Delete 와 같은 규칙). 딸려 온 것은 지우지 못한다.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from agent_board import osdep
from agent_board.config import Config
from agent_board.flow.definition import FLOW_FILE, problem
from agent_board.flow_env import PRESETS_DIR
from agent_board.flows import trash_place

BUILTIN = (
    Path(__file__).resolve().parent / "flow" / "presets"
)  # 보드에 딸려 오는 프리셋
SUFFIX = ".json"
#: 판정 때 모델 줄에 채우는 서버·모델 — 프리셋에는 없다(컴퓨터마다 다르다). 고르면 초안이 보드 기본값으로 채운다
_FILLED = {"endpoint": "preset", "model": "preset"}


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
    """목록의 한 줄 — 이름, 내 것인가, 설명, 단계 이름들, 문제 문장(없으면 None), 고를 수 있으면 정의."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raw = None
    steps = raw.get("steps") if isinstance(raw, dict) else None
    names = (
        [str(s.get("name") or "") for s in steps if isinstance(s, dict)]
        if isinstance(steps, list)
        else []
    )
    why = problem(_as_flow(name, raw))
    definition = None
    if why is None:
        definition = {"rules": str(raw.get("rules") or ""), "steps": raw["steps"]}
    return {
        "name": name,
        "yours": mine,
        "description": str(raw.get("description") or "")
        if isinstance(raw, dict)
        else "",
        "steps": names,
        "problem": why,
        "flow": definition,
    }


def _as_flow(name: str, raw):
    """판정할 흐름 — 이름은 파일 이름, 모델 줄에는 자리 채움 서버·모델. 객체가 아니면 그대로(``problem`` 이 말한다)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("steps"), list):
        return raw
    steps = [_with_lines(s, lambda m: {**m, **_FILLED}) for s in raw["steps"]]
    return {**raw, "name": name, "steps": steps}


def _with_lines(step, change: Callable[[dict], dict]):
    """모델 단계의 `models` 줄마다 ``change`` 를 한 단계 — 그 모양이 아니면 그대로(``problem`` 이 말한다)."""
    models = step.get("models") if isinstance(step, dict) else None
    if not isinstance(models, list):
        return step
    lines = [change(m) if isinstance(m, dict) else m for m in models]
    return {**step, "models": lines}


def listing(config: Config) -> list[dict]:
    """고르는 화면의 목록 — 이름 순."""
    return [
        _row(name, path, mine) for name, (path, mine) in sorted(_files(config).items())
    ]


def save_flow(config: Config, name: str) -> Path:
    """흐름 ``name`` 을 내 프리셋 ``<name>.json`` 으로 — ``flow.json`` 에서 이름과 모델 줄의 서버·모델을 뺀다. 있으면 덮어쓴다."""
    flow = json.loads(
        (config.flows_root / name / FLOW_FILE).read_text(encoding="utf-8")
    )
    flow.pop("name", None)
    flow["steps"] = [
        _with_lines(s, lambda m: {k: v for k, v in m.items() if k not in _FILLED})
        for s in flow.get("steps", [])
    ]
    folder = yours(config)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{name}{SUFFIX}"
    target.write_text(
        json.dumps(flow, indent=2, ensure_ascii=False) + "\n",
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
