"""JSON 파일 하나를 통째로 읽고 쓴다 — 반쯤 쓴 파일이 읽히지 않게 옆에 쓰고 바꿔 넣는다. 모델이 답으로 쓴 객체도 여기서 읽는다."""

from __future__ import annotations

import json
from pathlib import Path

from agent_board import osdep


def dumps(value: dict) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def write(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(dumps(value), encoding="utf-8", newline="\n")
    osdep.replace(part, path)


def read(path: Path) -> dict | None:
    """없거나 JSON 객체가 아니면 None."""
    try:
        got = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def first_object(text: str) -> dict:
    """모델의 답에서 첫 `{` 부터 JSON 객체 하나 — 앞뒤에 붙은 글은 답이 아니다. 없으면 ValueError."""
    return json.JSONDecoder().raw_decode(text[text.index("{") :])[0]
