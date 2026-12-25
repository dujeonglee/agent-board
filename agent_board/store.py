"""SQLite post registry (DESIGN §2).

Stores ONLY persistent post metadata — never ephemeral state (port/token/status/
last_query), which is read live from the instance's ``web.json`` + session
files. ``post_id`` is the PK (workspace derives from it); ``session_id`` is
nullable and means something only inside that post's workspace — two posts may
hold the same one (agent-cli numbers sessions by the second, per workspace).

The sqlite3 calls are synchronous; the FastAPI layer wraps them in
``run_in_executor`` so they never block the event loop (no extra dependency).

연결 하나를 여러 스레드가 함께 쓰므로, 공개 메서드는 모두 락 하나(``_lock``) 안에서 실행-읽기-커밋을 끝낸다.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from agent_board._sqlite import sqlite3  # stdlib sqlite3, or pysqlite3 fallback
from agent_board.ids import new_post_id
from agent_board.models import Post

# Draws before giving up on finding a free post id (see create_post).
_ID_ALLOC_ATTEMPTS = 16

_POSTS_TABLE = """
CREATE TABLE IF NOT EXISTS {name} (
  post_id        TEXT PRIMARY KEY,
  topic          TEXT NOT NULL,
  session_id     TEXT,
  knobs          TEXT,
  endpoint       TEXT NOT NULL DEFAULT '',
  force_active   INTEGER NOT NULL DEFAULT 0,
  flow           TEXT,
  created_at     TEXT NOT NULL,
  last_opened_at TEXT
)
"""
_POSTS_INDEX = """
CREATE INDEX IF NOT EXISTS idx_posts_recent
  ON posts(last_opened_at DESC, created_at DESC)
"""

# additive migrations for DBs created before a column existed — old rows get the
# default (no behaviour change), so resuming an old DB never breaks. Keyed by
# table, then column → the ALTER that adds it.
_MIGRATIONS = {
    "posts": {
        "knobs": "ALTER TABLE posts ADD COLUMN knobs TEXT",
        "endpoint": "ALTER TABLE posts ADD COLUMN endpoint TEXT NOT NULL DEFAULT ''",
        "flow": "ALTER TABLE posts ADD COLUMN flow TEXT",
    },
}

_COLS = (
    "post_id, topic, session_id, knobs, endpoint, force_active, flow, created_at, "
    "last_opened_at"
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _knobs_from_db(text: str | None) -> dict:
    try:
        data = json.loads(text) if text else {}
    except json.JSONDecodeError:
        data = {}
    return data if isinstance(data, dict) else {}


def _row_to_post(row: sqlite3.Row) -> Post:
    return Post(
        post_id=row["post_id"],
        topic=row["topic"],
        session_id=row["session_id"],
        knobs=_knobs_from_db(row["knobs"]),
        endpoint=row["endpoint"] or "",
        force_active=bool(row["force_active"]),
        flow=json.loads(row["flow"]) if row["flow"] else None,
        created_at=row["created_at"],
        last_opened_at=row["last_opened_at"],
    )


class Store:
    def __init__(self, db_path: str | Path):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        with self._conn:  # 한 트랜잭션 — 도중에 실패하면 DB 는 옛 그대로다
            self._conn.execute("BEGIN")
            self._conn.execute(_POSTS_TABLE.format(name="posts"))
            self._migrate()
            self._conn.execute(_POSTS_INDEX)

    def _migrate(self) -> None:
        for table, cols_ddl in _MIGRATIONS.items():
            existing = {
                r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")
            }
            for col, ddl in cols_ddl.items():
                if col not in existing:
                    self._conn.execute(ddl)
            # v1.35 까지의 ``model_id`` 컬럼 → ``knobs["model"]`` (한 번, 멱등:
            # knobs 가 비어 있고 model_id 가 있는 행만). 옛 컬럼은 더 읽지 않는다.
            if table == "posts" and "model_id" in existing:
                rows = self._conn.execute(
                    "SELECT post_id, model_id FROM posts "
                    "WHERE knobs IS NULL AND model_id IS NOT NULL"
                ).fetchall()
                for r in rows:
                    self._conn.execute(
                        "UPDATE posts SET knobs = ? WHERE post_id = ?",
                        (json.dumps({"model": r["model_id"]}), r["post_id"]),
                    )
        # v1.62.0 까지의 DB 는 session_id 가 UNIQUE 다. SQLite 는 조건만 뗄 수 없어 표를
        # 지금 모양으로 새로 만들어 옮긴다 — 안 읽는 옛 열(directive·model_id)은 여기서 없어진다.
        if any(
            r["origin"] == "u" for r in self._conn.execute("PRAGMA index_list(posts)")
        ):
            self._conn.execute(_POSTS_TABLE.format(name="posts_new"))
            self._conn.execute(
                f"INSERT INTO posts_new ({_COLS}) SELECT {_COLS} FROM posts"
            )
            self._conn.execute("DROP TABLE posts")
            self._conn.execute("ALTER TABLE posts_new RENAME TO posts")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ── writes ──────────────────────────────────────────────
    def create_post(
        self,
        *,
        topic: str,
        knobs: dict | None = None,
        endpoint: str = "",
        flow: dict | None = None,
        dir_taken: Callable[[str], bool] | None = None,
    ) -> Post:
        """Allocate a post with a fresh short id (:mod:`agent_board.ids`).

        The id must be unique against TWO namespaces, because it is both the
        primary key and the workspace directory name: the ``posts`` table (the
        PK enforces it — a duplicate raises ``IntegrityError``) and the
        workspaces directory. ``dir_taken`` is how the caller supplies the
        second check (``lambda pid: config.workspace_for(pid).exists()``); the
        store must not import Config, and an orphaned directory left by a
        half-finished delete must never be handed to a new post.

        With a 6-character id a collision is ~1 in 10^9 per draw, so the retry
        loop realistically never runs twice — it exists so that a shortened
        ``ID_LENGTH``, or a board with a very large number of posts, degrades
        into a retry instead of a 500."""
        for _ in range(_ID_ALLOC_ATTEMPTS):
            post = Post(
                post_id=new_post_id(),
                topic=topic,
                knobs=dict(knobs or {}),
                endpoint=endpoint,
                flow=flow,
                created_at=_now(),
            )
            if dir_taken is not None and dir_taken(post.post_id):
                continue
            with self._lock:
                try:
                    self._conn.execute(
                        "INSERT INTO posts (post_id, topic, knobs, endpoint, force_active, "
                        "flow, created_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                        (
                            post.post_id,
                            post.topic,
                            json.dumps(post.knobs),
                            post.endpoint,
                            json.dumps(flow) if flow else None,
                            post.created_at,
                        ),
                    )
                except sqlite3.IntegrityError:
                    continue  # PK collision — draw again
                self._conn.commit()
            return post
        raise RuntimeError(
            f"could not allocate a free post id in {_ID_ALLOC_ATTEMPTS} attempts "
            "— raise agent_board.ids.ID_LENGTH"
        )

    def set_session_id(self, post_id: str, session_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE posts SET session_id = ? WHERE post_id = ?",
                (session_id, post_id),
            )
            self._conn.commit()

    def set_knobs(self, post_id: str, knobs: dict) -> None:
        """방이 보고한 노브 값을 기록한다 (거울, v1.36.0) — 다음 spawn 이 쓴다."""
        with self._lock:
            self._conn.execute(
                "UPDATE posts SET knobs = ? WHERE post_id = ?",
                (json.dumps(dict(knobs)), post_id),
            )
            self._conn.commit()

    def set_endpoint(self, post_id: str, endpoint: str) -> None:
        """서버 기록이 없던 글에 방이 보고한 서버 이름을 적는다 (거울, v1.48.0) — 다음 spawn 이 쓴다."""
        with self._lock:
            self._conn.execute(
                "UPDATE posts SET endpoint = ? WHERE post_id = ?", (endpoint, post_id)
            )
            self._conn.commit()

    def release(self, post_id: str, topic: str, knobs: dict) -> None:
        """흐름의 방을 보통 글로 — 소속을 떼고 제목과 노브를 바꾼다."""
        with self._lock:
            self._conn.execute(
                "UPDATE posts SET flow = NULL, topic = ?, knobs = ? WHERE post_id = ?",
                (topic, json.dumps(dict(knobs)), post_id),
            )
            self._conn.commit()

    def set_force_active(self, post_id: str, enabled: bool) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE posts SET force_active = ? WHERE post_id = ?",
                (1 if enabled else 0, post_id),
            )
            self._conn.commit()

    def touch_opened(self, post_id: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE posts SET last_opened_at = ? WHERE post_id = ?",
                (_now(), post_id),
            )
            self._conn.commit()

    def delete(self, post_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM posts WHERE post_id = ?", (post_id,))
            self._conn.commit()

    # ── reads ───────────────────────────────────────────────
    def get(self, post_id: str) -> Post | None:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {_COLS} FROM posts WHERE post_id = ?", (post_id,)
            ).fetchone()
        return _row_to_post(row) if row else None

    def list_posts(self) -> list[Post]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {_COLS} FROM posts ORDER BY last_opened_at DESC, created_at DESC"
            ).fetchall()
        return [_row_to_post(r) for r in rows]

    # ── v1.33 예약 테이블의 일회성 이전 ─────────────────────
    def drain_legacy_schedules(self) -> list[dict]:
        """v1.33 까지의 ``schedules`` 테이블 행을 전부 돌려주고 테이블을 지운다.

        v1.34.0 부터 예약은 agent-cli 세션의 것이다 — 보드는 저장하지 않는다.
        테이블이 없으면(새 DB, 또는 이미 옮김) 빈 목록.
        """
        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schedules'"
            ).fetchone()
            if not exists:
                return []
            cols = {
                r["name"] for r in self._conn.execute("PRAGMA table_info(schedules)")
            }
            rows = [dict(r) for r in self._conn.execute("SELECT * FROM schedules")]
            for r in rows:
                if "nickname" not in cols:  # 1.26.0 이전 DB
                    r["nickname"] = ""
            self._conn.execute("DROP TABLE schedules")
            self._conn.commit()
            return rows
