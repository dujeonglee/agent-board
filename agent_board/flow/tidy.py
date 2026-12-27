"""tidy — 흐름의 wiki 정리(v1.77.0). 사람이 건을 닫으면(Accept·Drop) 정의의 `wiki` 를 한 번 정리한다.

- 하는 법은 `side_run.tidy`(`agent-cli wiki tidy`) 하나다 — 보드의 Tidy now 와 같다. 모델은 그 wiki 의 `wiki.json` 이 정하고, 아무도
  고르지 않았으면 돌지 않는다.
- 어디까지 했는가는 `state/tidy.json` 하나에 있다. `tried` 는 마지막 정리가 시작할 때의 마지막 닫은 사건 번호 — 그보다 새것이 있으면
  밀린 것이다. 됐든 못 했든 올린다: 못 넣은 메모는 wiki 에 남아 다음에 건이 닫힐 때나 Tidy now 가 다시 한다.
- 정의의 `tidy` 가 `false` 면 돌지 않는다. 그래도 닫힌 건의 메모는 다음 정리로 넘어간다(`bundle.close`).
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from agent_board import json_file, side_run, wikis
from agent_board.flow.after import After
from agent_board.flow.definition import FLOW_FILE, TIDY, WIKI
from agent_board.flow.ledger import Ledger
from agent_board.flow_env import CLI_ENV

TIDYING = "Tidying the wiki…"


class Tidy(After):
    """흐름 하나의 wiki 정리."""

    def __init__(self, folder: Path, done: Callable[[], object]) -> None:
        super().__init__(done)
        self.dir = folder
        self.record = folder / "state" / "tidy.json"
        self.closing = 0  # 이번 바퀴가 아는 마지막 닫은 사건의 번호(:meth:`look`)

    def wiki(self) -> Path | None:
        """정리할 wiki 의 폴더 — 흐름에 wiki 가 없거나, 정리를 껐거나, 아직 메모가 하나도 없었으면(폴더가 없다) None."""
        flow = json_file.read(self.dir / FLOW_FILE)
        if not flow or not flow.get(TIDY, True):
            return None
        return wikis.folders().get(flow.get(WIKI))

    def look(self) -> None:
        """바퀴의 맨 앞에서 부른다. 그 뒤에 닫힌 건은 이번 바퀴가 아직 열린 것으로 보고 메모를 넘기지 않으므로, 세지 않는다."""
        with Ledger.reading(self.dir) as ledger:
            self.closing = ledger.last_closing()

    def wants(self) -> str:
        """마지막 정리 뒤에 닫힌 건이 있으면 정리 모델의 서버, 없으면 ""."""
        folder = self.wiki()
        who = wikis.tidy_with(folder) if folder else None
        tried = (json_file.read(self.record) or {"tried": 0})["tried"]
        return who["endpoint"] if who and self.closing > tried else ""

    def start(self) -> None:
        self.launch(self.wants(), self.wiki().name, self.closing)

    def work(self, name: str, upto: int) -> None:
        said = side_run.tidy(os.environ[CLI_ENV], name, self.halt)
        if not self.halt.is_set():
            at = datetime.now().astimezone().isoformat(timespec="seconds")
            json_file.write(self.record, {"tried": upto, "at": at, "said": said})

    def line(self) -> str:
        """화면의 한 줄 — 도는 중인가, 정리 모델이 없는가, 마지막 정리가 어떻게 되었는가. 할 말이 없으면 ""."""
        folder = self.wiki()
        if self.server:
            return TIDYING
        if folder is None:
            return ""
        if wikis.tidy_with(folder) is None:
            return (
                f"Wiki {folder.name} has no model to tidy with. "
                "Choose one on the Wiki page."
            )
        last = json_file.read(self.record)
        if last is None:
            return ""
        return f"{datetime.fromisoformat(last['at']):%m-%d %H:%M} · {last['said']}"
