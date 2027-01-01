"""ledger — 흐름의 장부(SQLite). 건(case)과 그 사건(event)을 담는다.

- `cases`: 건 하나에 한 줄. `state` 는 지금 상태(단계 이름, 닫히면 `"closed"`), `title`·`body` 는 사람이 넣은 일.
- `events`: 덧붙이기만 한다 — 고치거나 지우지 않는다. 사건 하나 = 명령 하나(`"<상태> send|accept|drop|note"`),
  누가(`by`: 단계 이름, 모델이 여럿인 단계의 참가자면 `<단계>/<참가자>`, 또는 `human`), 어디서 어디로, 글. 건의 상태는
  사건을 적을 때만 바뀐다. 여럿인 단계는 참가자마다 `"<상태> part"`(투표면 `"<상태> vote <누구에게>"` 도), 끝나면 `"<상태> send"` 하나다.
- `files`: 글의 작업 폴더에서 시작한 건에만 한 줄 — 고른 글의 id(`source`)와, Accept 뒤 보통 글이 된 방의 id(`result`:
  NULL 이면 없다, `''` 이면 바꿀 방이 아직 남았다). 지금의 폴더는 적지 않는다 — 사건에서 계산한다(`rounds.files_at`).
- `repos`: 저장소를 함께 쓰는 건에만 한 줄 — 저장소의 경로, 넣을 때의 브랜치(없었으면 `''`)와 커밋(`start`). 방의 브랜치 이름은
  적지 않는다 — 사건에서 계산한다(`rounds.branch`). 한 건은 `files` 와 `repos` 가운데 많아야 하나에 있다.
- `goals`: 목표의 모델이 만든 건에만 한 줄 — 왜 이 일인가(`why`). 사건으로 적지 않는다 — 사건은 단계의 방문을 세는 데 쓰인다.

여러 프로세스(방의 `flow`, 인스턴스, 사람)가 같은 파일을 쓴다. 쓰기는 한 트랜잭션(`at`)에서 "지금 상태가 기대한
것인지" 를 보고 사건(`add`)과 상태를 함께 적는다.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from agent_board._sqlite import sqlite3  # stdlib sqlite3, or pysqlite3 fallback
from agent_board.flow.definition import CLOSED, HUMAN

LEDGER_FILE = Path("state") / "ledger.db"  # 흐름의 폴더에서
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
  n INTEGER PRIMARY KEY AUTOINCREMENT,
  state TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  case_n INTEGER NOT NULL REFERENCES cases(n),
  at TEXT NOT NULL,
  by TEXT NOT NULL,
  name TEXT NOT NULL,
  from_state TEXT NOT NULL,
  to_state TEXT NOT NULL,
  note TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
  case_n INTEGER PRIMARY KEY REFERENCES cases(n),
  source TEXT NOT NULL,
  result TEXT
);
CREATE TABLE IF NOT EXISTS repos (
  case_n INTEGER PRIMARY KEY REFERENCES cases(n),
  path TEXT NOT NULL,
  branch TEXT NOT NULL,
  start TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS folders (
  case_n INTEGER PRIMARY KEY REFERENCES cases(n),
  path TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS goals (
  case_n INTEGER PRIMARY KEY REFERENCES cases(n),
  why TEXT NOT NULL
);
"""


PICKED = "Picked: "  # 사람이 고른 `send` 사건의 글의 첫머리 — 뒤에 참가자의 이름


def kind(event: dict) -> str:
    """사건의 종류 — `send`·`accept`·`drop`·`note`·`part`·`vote`."""
    return event["name"].split(" ")[1]


def picked(event: dict) -> str | None:
    """방문을 끝낸 사건이 사람의 `pick` 이면 고른 참가자 — 첫 줄은 엔진이 적은 것이다."""
    if event["by"] != HUMAN or kind(event) != "send":
        return None
    return event["note"].splitlines()[0].removeprefix(PICKED).rstrip(".")


class Moved(Exception):
    """적으려던 사이에 다른 프로세스가 건의 상태를 바꿨다."""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class Ledger:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    @classmethod
    @contextmanager
    def reading(cls, flow_dir: Path) -> Iterator[Ledger]:
        """흐름 ``flow_dir`` 의 장부를 잠깐 열어 읽는다 — 오래 도는 인스턴스의 것(엔진은 명령마다 새 프로세스다)."""
        ledger = cls(flow_dir / LEDGER_FILE)
        try:
            yield ledger
        finally:
            ledger.db.close()

    @contextmanager
    def writing(self) -> Iterator[None]:
        """쓰기 한 트랜잭션 — 안에서 무엇이든 올라오면 아무것도 적지 않는다."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def new_case(self, state: str, title: str, body: str, source: str = "") -> int:
        """새 건 — :meth:`writing` 안에서만. ``source`` 는 고른 글의 id."""
        n = self.db.execute(
            "INSERT INTO cases (state, title, body, created_at) VALUES (?, ?, ?, ?)",
            (state, title, body, _now()),
        ).lastrowid
        if source:
            self.db.execute(
                "INSERT INTO files (case_n, source) VALUES (?, ?)", (n, source)
            )
        return n

    def share(self, n: int, path: str, branch: str, start: str) -> None:
        """새 건이 함께 쓸 저장소 — :meth:`new_case` 와 같은 트랜잭션에서."""
        self.db.execute(
            "INSERT INTO repos (case_n, path, branch, start) VALUES (?, ?, ?, ?)",
            (n, path, branch, start),
        )

    def copied_from(self, n: int, path: str) -> None:
        """새 건이 시작한 글이나 저장소가 사람이 적은 폴더 ``path`` 의 사본이다 — :meth:`new_case` 와 같은 트랜잭션에서."""
        self.db.execute("INSERT INTO folders (case_n, path) VALUES (?, ?)", (n, path))

    def folder(self, n: int) -> str | None:
        """폴더의 사본에서 시작한 건이면 그 폴더."""
        row = self.db.execute("SELECT path FROM folders WHERE case_n = ?", (n,))
        return next((r[0] for r in row), None)

    def by_goal(self, n: int, why: str) -> None:
        """새 건을 목표의 모델이 만들었다 — :meth:`new_case` 와 같은 트랜잭션에서."""
        self.db.execute("INSERT INTO goals (case_n, why) VALUES (?, ?)", (n, why))

    def goal_why(self, n: int) -> str | None:
        """목표의 모델이 만든 건이면 그 까닭."""
        row = self.db.execute("SELECT why FROM goals WHERE case_n = ?", (n,))
        return next((r[0] for r in row), None)

    def goal_cases(self) -> set[int]:
        """목표의 모델이 만든 건들."""
        return {r[0] for r in self.db.execute("SELECT case_n FROM goals")}

    def goal_accepted(self) -> list[int]:
        """목표의 모델이 만들고 Accept 로 닫힌 건들 — 가장 최근에 닫힌 것부터."""
        rows = self.db.execute(
            "SELECT e.case_n FROM events e JOIN goals g ON g.case_n = e.case_n "
            "WHERE e.name = e.from_state || ' accept' ORDER BY e.id DESC"
        )
        return [r[0] for r in rows]

    def last_folder(self) -> dict | None:
        """가장 최근에 만든 건이 폴더에서 시작했으면 ``{path, shared}`` — ``shared`` 는 복사하지 않고 함께 쓰는가."""
        row = self.db.execute(
            "SELECT COALESCE(folders.path, repos.path) AS path, folders.path IS NULL AS shared "
            "FROM cases LEFT JOIN repos ON repos.case_n = n LEFT JOIN folders ON folders.case_n = n "
            "ORDER BY n DESC LIMIT 1"
        ).fetchone()
        if row is None or row["path"] is None:
            return None
        return {"path": row["path"], "shared": bool(row["shared"])}

    def repo(self, n: int) -> dict | None:
        """저장소를 함께 쓰는 건이면 ``{path, branch, start}``."""
        row = self.db.execute(
            "SELECT path, branch, start FROM repos WHERE case_n = ?", (n,)
        ).fetchone()
        return dict(row) if row else None

    def files(self, n: int) -> dict | None:
        """글에서 시작한 건이면 ``{source, result}``."""
        row = self.db.execute(
            "SELECT source, result FROM files WHERE case_n = ?", (n,)
        ).fetchone()
        return dict(row) if row else None

    def set_result(self, n: int, result: str | None) -> None:
        self.db.execute("UPDATE files SET result = ? WHERE case_n = ?", (result, n))

    def unkept(self) -> list[int]:
        """Accept 했고 그 방을 아직 보통 글로 바꾸지 않은 건들."""
        rows = self.db.execute("SELECT case_n FROM files WHERE result = '' ORDER BY 1")
        return [r[0] for r in rows]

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

    def events(self, n: int) -> list[dict]:
        rows = self.db.execute(
            "SELECT * FROM events WHERE case_n = ? ORDER BY id", (n,)
        )
        return [dict(r) for r in rows]

    def all_events(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM events ORDER BY id")]

    def last_by(self, who: str) -> int:
        """``who`` 의 마지막 사건의 번호 — 없으면 0."""
        sql = "SELECT COALESCE(MAX(id), 0) FROM events WHERE by = ?"
        return self.db.execute(sql, (who,)).fetchone()[0]

    def last_closing(self) -> int:
        """건을 닫은(Accept·Drop) 마지막 사건의 번호 — 없으면 0."""
        sql = "SELECT COALESCE(MAX(id), 0) FROM events WHERE to_state = ?"
        return self.db.execute(sql, (CLOSED,)).fetchone()[0]

    def shared_closed(self, after: int, upto: int) -> list[int]:
        """``after`` 뒤, ``upto`` 까지의 사건이 닫은, 저장소를 함께 쓰는 건들."""
        sql = (
            "SELECT events.case_n FROM events JOIN repos ON repos.case_n = events.case_n "
            "WHERE to_state = ? AND id > ? AND id <= ? ORDER BY id"
        )
        return [r[0] for r in self.db.execute(sql, (CLOSED, after, upto))]

    def closed_at(self, event_id: int) -> sqlite3.Row:
        """그 사건이 닫은 건."""
        sql = "SELECT c.* FROM cases c JOIN events e ON e.case_n = c.n WHERE e.id = ?"
        return self.db.execute(sql, (event_id,)).fetchone()

    @contextmanager
    def at(self, n: int, state: str) -> Iterator[None]:
        """건이 ``state`` 에 있는 동안의 :meth:`writing` — 안에서 :meth:`add`. 건이 거기 없으면 `Moved`."""
        with self.writing():
            case = self.case(n)
            if case is None or case["state"] != state:
                raise Moved(case["state"] if case else "missing")
            yield

    def add(
        self, n: int, by: str, name: str, from_state: str, to_state: str, note: str
    ) -> None:
        """사건 하나를 적고 건을 ``to_state`` 로 옮긴다 — :meth:`at` 안에서만."""
        self.db.execute(
            "INSERT INTO events (case_n, at, by, name, from_state, to_state, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (n, _now(), by, name, from_state, to_state, note),
        )
        self.db.execute("UPDATE cases SET state = ? WHERE n = ?", (to_state, n))
