"""ledger — 실험실의 자체 장부(SQLite). 건(case)과 그 사건(event)을 담는다.

- `cases`: 건 하나에 한 줄. `state` 는 지금 상태(닫히면 `"closed"`), `assignment` 는 건을 만들 때 흐름의
  `assign` 스크립트가 남긴 배정 글(없으면 빈 글).
- `events`: 덧붙이기만 한다 — 고치거나 지우지 않는다. 건의 상태는 사건을 적을 때만 바뀐다. 되돌림 사건은
  `back` 에 가려던 만들기 단계를 적는다(상한에 닿아 다른 곳으로 가도) — 되돌림 횟수와 needs-human 의 되돌릴 곳이
  이것만 읽는다. 다른 사건의 `back` 은 빈 글.

여러 프로세스(방의 `forge`, CI 실행기, 배차, 사람)가 같은 파일을 쓴다. 쓰기는 한 트랜잭션에서
"지금 상태가 기대한 것인지" 를 보고 사건과 상태를 함께 적는다.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from agent_board._sqlite import sqlite3  # stdlib sqlite3, or pysqlite3 fallback

CLOSED = "closed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  n INTEGER PRIMARY KEY AUTOINCREMENT,
  state TEXT NOT NULL,
  assignment TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_n INTEGER NOT NULL REFERENCES cases(n),
  at TEXT NOT NULL,
  role TEXT NOT NULL,
  name TEXT NOT NULL,
  from_state TEXT NOT NULL,
  to_state TEXT NOT NULL,
  note TEXT NOT NULL,
  back TEXT NOT NULL DEFAULT ''
);
"""


class Moved(Exception):
    """적으려던 사이에 다른 프로세스가 건의 상태를 바꿨다(또는 그 번호의 건이 이미 생겼다)."""


class OldLedger(Exception):
    """옛 모양의 장부(건의 `assignment` 나 사건의 `back` 이 없다) — 옮기는 코드는 두지 않는다. 문장이 까닭이다."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Ledger:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        have = {
            (table, r["name"])
            for table in ("cases", "events")
            for r in self.db.execute(f"PRAGMA table_info({table})")
        }
        missing = [
            f"{t}.{c}"
            for t, c in (("cases", "assignment"), ("events", "back"))
            if (t, c) not in have
        ]
        if (
            missing
        ):  # 한 검사가 옛 모양 둘(4a 의 배정 글, 4a-2 의 되돌림 갈 곳)을 함께 본다
            raise OldLedger(
                f"{path} was written by an older agent-board (it has no {' or '.join(missing)}); "
                "move it by hand (docs/FLOW.md) or start a new ledger"
            )

    def new_case(self, n: int, state: str, assignment: str) -> None:
        """건 ``n`` 을 만든다. 그 번호가 이미 있으면(다른 프로세스가 먼저 만들었다) `Moved`."""
        try:
            self.db.execute(
                "INSERT INTO cases (n, state, assignment, created_at) VALUES (?, ?, ?, ?)",
                (n, state, assignment, _now()),
            )
        except sqlite3.IntegrityError as e:
            raise Moved("taken") from e

    def case(self, n: int) -> dict | None:
        row = self.db.execute("SELECT * FROM cases WHERE n = ?", (n,)).fetchone()
        return dict(row) if row else None

    def cases(self, closed: bool = False) -> list[dict]:
        """건들, 오래된 것부터. ``closed`` 가 거짓이면 열린 것만."""
        sql = (
            "SELECT * FROM cases"
            + ("" if closed else " WHERE state != ?")
            + " ORDER BY n"
        )
        return [dict(r) for r in self.db.execute(sql, () if closed else (CLOSED,))]

    def case_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM cases").fetchone()[0]

    def events(self, n: int) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM events WHERE case_n = ? ORDER BY id", (n,)
        )
        return [dict(r) for r in rows]

    def record(
        self,
        n: int,
        role: str,
        name: str,
        from_state: str,
        to_state: str,
        note: str,
        text: tuple[str, str] | None = None,
        back: str = "",
    ) -> None:
        """사건 하나를 적고 건을 ``to_state`` 로 옮긴다. ``text`` 는 (제목, 본문) — 주면 건의 글을 바꾼다.

        건이 지금 ``from_state`` 가 아니면 아무것도 적지 않고 `Moved`."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.db.execute(
                "SELECT state FROM cases WHERE n = ?", (n,)
            ).fetchone()
            if row is None or row["state"] != from_state:
                raise Moved(row["state"] if row else "missing")
            self.db.execute(
                "INSERT INTO events (case_n, at, role, name, from_state, to_state, note, back)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (n, _now(), role, name, from_state, to_state, note, back),
            )
            self.db.execute("UPDATE cases SET state = ? WHERE n = ?", (to_state, n))
            if text is not None:
                self.db.execute(
                    "UPDATE cases SET title = ?, body = ? WHERE n = ?", (*text, n)
                )
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")
