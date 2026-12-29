"""tidy — 건이 닫히면(Accept·Drop, 사람이든 모델이든) 정의의 `wiki` 를 한 번 커밋하고(v1.79.0) 한 번 정리한다(v1.77.0).

- 하는 법은 `side_run.tidy`(`agent-cli wiki tidy`) 하나다 — 보드의 Tidy now 와 같다. 모델은 그 wiki 의 `wiki.json` 이 정하고, 아무도
  고르지 않았으면 돌지 않는다.
- 어디까지 했는가는 `state/tidy.json` 하나에 있다. `tried` 는 마지막 정리가 시작할 때의 마지막 닫은 사건 번호 — 그보다 새것이 있으면
  밀린 것이다. 됐든 못 했든 올린다: 못 넣은 메모는 wiki 에 남아 다음에 건이 닫힐 때나 Tidy now 가 다시 한다.
- 정의의 `tidy` 가 `false` 면 정리하지 않는다. 그래도 닫힌 건의 메모는 다음 정리로 넘어간다(`bundle.close`).
- 커밋(:meth:`Tidy.commit`)은 방이 wiki 에 쓴 문서를 담는다. 모델을 부르지 않아 정리 모델도, 정의의 `tidy` 도, 서버의 자리도 보지
  않고 바퀴 안에서 바로 한다. 어디까지 했는가는 `state/commit.json` 에 정리와 같은 모양으로 있다. 두 바퀴 사이에 여럿이 닫혔으면
  한 번에, 마지막에 닫힌 건의 이름으로 담는다.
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
        self.commits = folder / "state" / "commit.json"
        self.closing = 0  # 이번 바퀴가 아는 마지막 닫은 사건의 번호(:meth:`look`)

    def folder(self) -> Path | None:
        """흐름의 wiki 의 폴더 — 흐름에 wiki 가 없거나, 아직 아무것도 쓰지 않았으면(폴더가 없다) None."""
        flow = json_file.read(self.dir / FLOW_FILE) or {}
        return wikis.folders().get(flow.get(WIKI))

    def wiki(self) -> Path | None:
        """정리할 wiki 의 폴더 — :meth:`folder` 가 없거나, 정리를 껐으면 None."""
        flow = json_file.read(self.dir / FLOW_FILE) or {}
        return self.folder() if flow.get(TIDY, True) else None

    def look(self) -> None:
        """바퀴의 맨 앞에서 부른다. 그 뒤에 닫힌 건은 이번 바퀴가 아직 열린 것으로 보고 메모를 넘기지 않으므로, 세지 않는다."""
        with Ledger.reading(self.dir) as ledger:
            self.closing = ledger.last_closing()

    def commit(self) -> None:
        """마지막 커밋 뒤에 닫힌 건이 있으면 wiki 를 커밋한다. 그 건의 방을 지운 뒤, 정리가 시작하기 전에 부른다. 도는 정리가 있으면
        다음 바퀴에 — 정리는 wiki 를 혼자 쓴다."""
        folder = self.folder()
        tried = (json_file.read(self.commits) or {"tried": 0})["tried"]
        if folder is None or self.server or self.closing <= tried:
            return
        with Ledger.reading(self.dir) as ledger:
            case = ledger.closed_at(self.closing)
        message = f"{self.dir.name} #{case['n']}: {case['title']}"
        with self.lock:  # 인스턴스가 끝나면(`close`) 도는 커밋을 기다린다
            if not self.closed:
                said = side_run.commit(os.environ[CLI_ENV], folder.name, message)
                self._write(self.commits, self.closing, said)

    def committed(self) -> str:
        """화면의 한 줄 — 마지막 커밋이 어떻게 되었는가. wiki 가 없거나 커밋한 적이 없으면 ""."""
        return self._last(self.commits) if self.folder() else ""

    def _write(self, record: Path, upto: int, said: str) -> None:
        at = datetime.now().astimezone().isoformat(timespec="seconds")
        json_file.write(record, {"tried": upto, "at": at, "said": said})

    def _last(self, record: Path) -> str:
        last = json_file.read(record)
        if last is None:
            return ""
        return f"{datetime.fromisoformat(last['at']):%m-%d %H:%M} · {last['said']}"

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
            self._write(self.record, upto, said)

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
        return self._last(self.record)
