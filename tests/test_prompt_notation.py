"""보드가 모델에게 주는 글의 표기 규칙 — agent-cli 의 같은 이름 시험에서 보드에 뜻이 있는 둘.

- 대문자 강조(``NOT``, ``ONE``)는 쓰지 않는다 — 강조는 문장 구조로.
- 호출 모양(``read_file(path=…)``)은 쓰지 않는다 — 문장으로. 도구 이름을 가리지 않는다: 목록을 두면 agent-cli 의 도구가 늘 때 낡는다.

보는 것: `flow/*.md`, 딸려 오는 프리셋의 프롬프트와 `rules`(둘 다 폴더에서 읽어 파일이 늘면 저절로 본다), 코드가 채운 초안·감사의
질의, 방을 깨우는 문장.

보지 않는 것:
- `flow.py` 가 `STEP.md` 에 끼우는 글(폴더·저장소·명령 표의 문장) — 환경 값 없이는 import 되지 않는다.
- 방의 `flow` 명령이 찍는 말.
- 감사와 wiki 정리가 읽는 기록 파일(`summary.md`·`cases/`·`decisions.md`) — 거의 사람과 방이 쓴 글이다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

import agent_board.flow
from agent_board import writer
from agent_board.flow import audit
from agent_board.flow.dispatch import WAKE, WAKE_AGAIN

HERE = Path(agent_board.flow.__file__).parent
#: 보낼 곳이 첫 단계는 하나, 둘째는 여럿
FLOW = {
    "name": "t",
    "rules": "",
    "steps": [
        {"name": "write", "by": "model", "prompt": "Write.", "to": []},
        {"name": "review", "by": "model", "prompt": "Review.", "to": ["write", "you"]},
        {"name": "you", "by": "human", "to": []},
    ],
}

CAPS = re.compile(r"(?<![`\w/.\-$#])([A-Z][A-Z]{2,})(?![`\w#]|\.\w)")
CODE = re.compile(r"`[^`\n]*`")
CALL = re.compile(r"\b[a-z_]+\(\s*[\"']?[a-z_]+[\"']?\s*[=:]")
ALLOWED = {
    *("JSON", "URL"),
    "FILE",  # 강조가 아니라 `flow send FILE` 의 인자 자리 이름
}
#: 지금 어긋나는 곳 — (글, 낱말). 글에서 없어지면 시험이 실패하니 여기서도 지운다
KNOWN = {
    ("common.md", "NOTHING"),  # `flow next` 가 찍는 말을 옮긴 것
}


def _texts() -> Iterator[tuple[str, str]]:
    for path in sorted(HERE.glob("*.md")):
        yield path.name, path.read_text(encoding="utf-8")
    for path in sorted((HERE / "presets").glob("*.json")):
        preset = json.loads(path.read_text(encoding="utf-8"))
        yield f"{path.name} rules", preset["rules"]
        for step in preset["steps"]:
            if "prompt" in step:
                yield f"{path.name} {step['name']}", step["prompt"]
    yield "draft query, one place", writer.step_query(FLOW, 0)
    yield "draft query, several places", writer.step_query(FLOW, 1)
    goal = {"text": "Every page is true.", "folder": "/my/project"}
    yield "goal query", writer.goal_query({**FLOW, "goal": goal})
    yield "audit query, first", audit.query(False)
    yield "audit query, again", audit.query(True)
    yield "wake", WAKE
    yield "wake again", WAKE_AGAIN


TEXTS = dict(_texts())


def test_the_folders_are_read() -> None:
    """경로가 바뀌어 아무것도 보지 않으면서 통과하지 않게."""
    assert {"audit.md", "common.md", "write_prompt.md"} <= TEXTS.keys()
    assert any(name.startswith("sw-improve.json ") for name in TEXTS)


def test_no_caps_emphasis() -> None:
    found = {
        (name, word)
        for name, text in TEXTS.items()
        for word in CAPS.findall(CODE.sub("", text))
        if word not in ALLOWED
    }
    assert found == KNOWN


@pytest.mark.parametrize("name", TEXTS)
def test_no_call_shapes(name: str) -> None:
    assert CALL.findall(TEXTS[name]) == []
