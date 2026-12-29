"""record — 건이 닫힐 때마다 인스턴스가 한 번 하는 일(빈 브랜치 지우기, wiki 의 커밋과 정리)의 기록 하나, `state/<일>.json`.

`tried` 는 어디까지 했는가(마지막 닫은 사건의 번호)다. 됐든 못 했든 올린다 — 같은 닫힘으로 다시 하지 않는다."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from agent_board import json_file


class Record:
    def __init__(self, path: Path) -> None:
        self.path = path

    def tried(self) -> int:
        """아직 한 적이 없으면 0 — 장부의 처음부터 본다."""
        return (json_file.read(self.path) or {"tried": 0})["tried"]

    def write(self, upto: int, said: str) -> None:
        at = datetime.now().astimezone().isoformat(timespec="seconds")
        json_file.write(self.path, {"tried": upto, "at": at, "said": said})

    def line(self) -> str:
        """화면의 한 줄 — 한 적이 없거나 할 말이 없었으면 ""."""
        last = json_file.read(self.path)
        if last is None or not last["said"]:
            return ""
        return f"{datetime.fromisoformat(last['at']):%m-%d %H:%M} · {last['said']}"
