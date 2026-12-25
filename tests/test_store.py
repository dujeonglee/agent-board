"""Post registry (SQLite) — CRUD + the invariants from DESIGN §2.

Persistent fields only (no port/token/status/last_query). post_id is the PK and
the workspace is derived from it (not stored). session_id is nullable, per workspace.
"""

from __future__ import annotations

import sqlite3
import threading
import time

import pytest

from agent_board.models import Post
from agent_board.store import Store


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "board.db")
    yield s
    s.close()


class TestPostIdAllocation:
    """``post_id`` is the PK AND the workspace directory name, so allocation has
    to be unique against both namespaces (v1.30.0 — short random ids)."""

    def test_ids_are_short_and_from_the_id_alphabet(self, store):
        from agent_board.ids import ALPHABET, ID_LENGTH

        for i in range(20):
            p = store.create_post(topic=f"t{i}")
            assert len(p.post_id) == ID_LENGTH
            assert set(p.post_id) <= set(ALPHABET)

    def test_ids_are_unique(self, store):
        ids = {store.create_post(topic="t").post_id for _ in range(100)}
        assert len(ids) == 100

    def test_skips_ids_whose_workspace_directory_already_exists(self, store):
        """An orphaned directory (half-finished delete) must never be handed to
        a new post — it would inherit someone else's files."""
        seen = []

        def dir_taken(pid):
            seen.append(pid)
            return len(seen) <= 3  # first three draws are "taken"

        p = store.create_post(topic="t", dir_taken=dir_taken)
        assert len(seen) == 4
        assert p.post_id == seen[-1]
        assert store.get(p.post_id) is not None

    def test_retries_on_a_primary_key_collision(self, store, monkeypatch):
        taken = store.create_post(topic="first").post_id
        seq = iter([taken, taken, "zzzzzz"])
        monkeypatch.setattr("agent_board.store.new_post_id", lambda: next(seq))
        p = store.create_post(topic="second")
        assert p.post_id == "zzzzzz"
        assert store.get(taken).topic == "first"  # untouched

    def test_gives_up_loudly_rather_than_looping(self, store, monkeypatch):
        monkeypatch.setattr("agent_board.store.new_post_id", lambda: "fixed1")
        store.create_post(topic="first")
        with pytest.raises(RuntimeError, match="ID_LENGTH"):
            store.create_post(topic="second")

    def test_no_partial_row_after_giving_up(self, store, monkeypatch):
        monkeypatch.setattr("agent_board.store.new_post_id", lambda: "fixed2")
        store.create_post(topic="first")
        with pytest.raises(RuntimeError):
            store.create_post(topic="second")
        assert [p.topic for p in store.list_posts()] == ["first"]


class TestStore:
    def test_create_returns_post_with_generated_id(self, store):
        p = store.create_post(topic="DOOM 만들기")
        assert isinstance(p, Post)
        assert p.post_id  # non-empty generated id
        assert p.topic == "DOOM 만들기"
        assert p.session_id is None
        assert p.force_active is False
        assert p.created_at  # stamped

    def test_get_round_trips(self, store):
        p = store.create_post(topic="t")
        got = store.get(p.post_id)
        assert got is not None
        assert got.post_id == p.post_id and got.topic == "t"

    def test_get_missing_returns_none(self, store):
        assert store.get("nope") is None

    def test_post_ids_are_unique(self, store):
        ids = {store.create_post(topic=f"t{i}").post_id for i in range(20)}
        assert len(ids) == 20

    def test_list_is_recent_first(self, store):
        a = store.create_post(topic="a")
        b = store.create_post(topic="b")
        store.touch_opened(b.post_id)  # b opened most recently
        ids = [p.post_id for p in store.list_posts()]
        assert ids[0] == b.post_id and a.post_id in ids

    def test_set_session_id(self, store):
        p = store.create_post(topic="t")
        store.set_session_id(p.post_id, "1782999")
        assert store.get(p.post_id).session_id == "1782999"

    def test_set_force_active(self, store):
        p = store.create_post(topic="t")
        assert store.get(p.post_id).force_active is False
        store.set_force_active(p.post_id, True)
        assert store.get(p.post_id).force_active is True
        store.set_force_active(p.post_id, False)
        assert store.get(p.post_id).force_active is False

    def test_delete(self, store):
        p = store.create_post(topic="t")
        store.delete(p.post_id)
        assert store.get(p.post_id) is None

    def test_force_active_posts(self, store):
        a = store.create_post(topic="a")
        store.create_post(topic="b")
        store.set_force_active(a.post_id, True)
        ids = [p.post_id for p in store.force_active_posts()]
        assert ids == [a.post_id]  # only the force-active one (restart recovery)

    def test_persists_across_reopen(self, tmp_path):
        path = tmp_path / "board.db"
        s1 = Store(path)
        pid = s1.create_post(topic="persisted").post_id
        s1.close()
        s2 = Store(path)
        assert s2.get(pid).topic == "persisted"
        s2.close()


class TestKnobs:
    """v1.36.0: 노브(모델 포함)는 JSON 한 칸 — 생성 때 받고, 방이 보고한 값으로 갱신."""

    def test_round_trip(self, store):
        p = store.create_post(
            topic="t", knobs={"model": "m", "thinking": "on", "stall": 600}
        )
        got = store.get(p.post_id)
        assert got.knobs == {"model": "m", "thinking": "on", "stall": 600}
        assert got.model == "m"

    def test_set_knobs_replaces_the_whole_map(self, store):
        p = store.create_post(topic="t", knobs={"model": "m", "thinking": "on"})
        store.set_knobs(p.post_id, {"model": "n", "auditor": True})
        assert store.get(p.post_id).knobs == {"model": "n", "auditor": True}
        assert store.get(p.post_id).model == "n"

    def test_no_knobs_is_empty_map_and_no_model(self, store):
        p = store.create_post(topic="t")
        assert store.get(p.post_id).knobs == {} and store.get(p.post_id).model is None

    def test_corrupt_knobs_column_reads_as_empty(self, store):
        p = store.create_post(topic="t", knobs={"model": "m"})
        store._conn.execute(
            "UPDATE posts SET knobs = 'not json' WHERE post_id = ?", (p.post_id,)
        )
        store._conn.commit()
        assert store.get(p.post_id).knobs == {}

    def test_v1_35_model_id_column_migrates_into_knobs(self, tmp_path):
        """v1.35 까지의 DB(model_id 컬럼)를 열면 그 모델이 knobs["model"] 이 된다 —
        옛 방이 모델 없는 방으로 보이지 않는다. 멱등: 다시 열어도 그대로."""
        import sqlite3

        db = tmp_path / "board.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            """
            CREATE TABLE posts (
              post_id TEXT PRIMARY KEY, topic TEXT NOT NULL, session_id TEXT UNIQUE,
              model_id TEXT, force_active INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL, last_opened_at TEXT);
            INSERT INTO posts (post_id, topic, model_id, force_active, created_at)
              VALUES ('aaaaaa', 'old', 'Qwen-old', 0, 'now');
            INSERT INTO posts (post_id, topic, model_id, force_active, created_at)
              VALUES ('bbbbbb', 'none', NULL, 0, 'now');
            """
        )
        conn.commit()
        conn.close()
        s = Store(db)
        assert s.get("aaaaaa").knobs == {"model": "Qwen-old"}
        assert s.get("bbbbbb").knobs == {}
        s.set_knobs("aaaaaa", {"model": "Qwen-new"})
        s.close()
        s = Store(db)  # 다시 열어도 새 값이 옛 model_id 로 되돌아가지 않는다
        assert s.get("aaaaaa").model == "Qwen-new"
        s.close()


class TestFlowColumn:
    def test_a_db_from_before_the_flow_column_reads_as_plain_posts(self, tmp_path):
        """v1.51.0 전의 DB(flow 컬럼 없음)는 그대로 열리고, 그 글들은 흐름의 방이 아니다."""
        db = tmp_path / "board.db"
        conn = sqlite3.connect(db)
        conn.executescript(
            """
            CREATE TABLE posts (
              post_id TEXT PRIMARY KEY, topic TEXT NOT NULL, session_id TEXT UNIQUE,
              knobs TEXT, endpoint TEXT NOT NULL DEFAULT '',
              force_active INTEGER NOT NULL DEFAULT 0,
              created_at TEXT NOT NULL, last_opened_at TEXT);
            INSERT INTO posts (post_id, topic, knobs, endpoint, created_at)
              VALUES ('aaaaaa', 'old', '{"model": "m"}', 'home', 'now');
            """
        )
        conn.commit()
        conn.close()
        s = Store(db)
        old = s.get("aaaaaa")
        assert (old.topic, old.knobs, old.endpoint, old.flow) == (
            "old",
            {"model": "m"},
            "home",
            None,
        )
        new = s.create_post(topic="t", flow={"name": "f", "step": "s", "case": 1})
        assert s.get(new.post_id).flow == {"name": "f", "step": "s", "case": 1}
        s.close()


def _old_db(path, *, posts: str) -> None:
    """v1.62.0 까지의 DB — 세션 번호가 유일하고, 안 읽는 열(directive·model_id)이 남아 있다."""
    conn = sqlite3.connect(path)
    conn.executescript(
        f"""
        CREATE TABLE posts (
          post_id TEXT PRIMARY KEY, topic TEXT NOT NULL, directive TEXT,
          session_id TEXT UNIQUE, force_active INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL, last_opened_at TEXT, model_id TEXT, knobs TEXT);
        CREATE INDEX idx_posts_recent
          ON posts(last_opened_at DESC, created_at DESC);
        INSERT INTO posts VALUES {posts};
        """
    )
    conn.close()


_OLD_POSTS = """
  ('aaaaaa', 'a', 'be kind', 'S1', 1, 't1', 't9', 'Qwen-old', NULL),
  ('bbbbbb', 'b', NULL, 'S2', 0, 't2', NULL, 'Qwen-old', '{"model": "Qwen-new"}'),
  ('cccccc', 'c', NULL, NULL, 0, 't3', NULL, NULL, NULL)
"""


def _shape(path) -> tuple[list[str], bool, bool]:
    """(posts 의 열, session_id 에 유일 조건이 있나, 최근순 인덱스가 있나)."""
    conn = sqlite3.connect(path)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(posts)")]
    indexes = conn.execute("PRAGMA index_list(posts)").fetchall()
    conn.close()
    return (
        cols,
        any(r[3] == "u" for r in indexes),
        any(r[1] == "idx_posts_recent" for r in indexes),
    )


class TestSessionIdPerPost:
    """세션 번호는 그 글의 작업 폴더 안에서만 뜻이 있다 — 유일 조건이 없고, 옛 DB 는 열 때 한 번 맞춘다."""

    def test_an_old_db_keeps_its_rows(self, tmp_path):
        db = tmp_path / "board.db"
        _old_db(db, posts=_OLD_POSTS)
        for _ in range(2):  # 두 번째로 열어도 같다
            s = Store(db)
            a, b, c = (s.get(i) for i in ("aaaaaa", "bbbbbb", "cccccc"))
            assert len(s.list_posts()) == 3
            s.close()
            assert (a.topic, a.session_id, a.force_active) == ("a", "S1", True)
            assert (a.created_at, a.last_opened_at) == ("t1", "t9")
            assert a.knobs == {"model": "Qwen-old"}
            assert (b.session_id, b.knobs) == ("S2", {"model": "Qwen-new"})
            assert (c.session_id, c.knobs, c.endpoint, c.flow) == (None, {}, "", None)

    def test_an_old_db_gets_the_new_shape(self, tmp_path):
        old, new = tmp_path / "old.db", tmp_path / "new.db"
        _old_db(old, posts=_OLD_POSTS)
        Store(new).close()
        for _ in range(2):
            s = Store(old)
            s.set_session_id("bbbbbb", "S1")  # aaaaaa 와 같은 번호
            s.close()
            assert _shape(old) == _shape(new)

    def test_a_new_db_has_no_unique_condition_and_is_not_rebuilt(self, tmp_path):
        db = tmp_path / "board.db"
        s = Store(db)
        seen = []
        s._conn.set_trace_callback(seen.append)
        s._migrate()
        s.close()
        _, unique, recent = _shape(db)
        assert recent and not unique
        assert not [q for q in seen if "posts_new" in q]

    def test_a_failure_midway_leaves_the_old_db(self, tmp_path, monkeypatch):
        db = tmp_path / "board.db"
        _old_db(db, posts=_OLD_POSTS)
        conn = sqlite3.connect(db)
        before = list(conn.iterdump())
        conn.close()
        # 마지막 문장이 실패한다 — 옛 표는 이미 지워지고 새 표가 그 이름을 받은 뒤다
        monkeypatch.setattr("agent_board.store._POSTS_INDEX", "not sql")
        with pytest.raises(sqlite3.OperationalError):
            Store(db)
        conn = sqlite3.connect(db)
        after = list(conn.iterdump())
        conn.close()
        assert after == before  # 열 더하기·model_id 옮기기까지 모두 되돌아간다


class TestStoreAcrossThreads:
    """이벤트 루프·실행기 스레드·복제 스레드가 ``Store`` 하나(연결 하나)를 함께 쓴다."""

    def test_reads_stay_whole_while_other_threads_use_the_store(self, store):
        ids = [store.create_post(topic=f"t{i}").post_id for i in range(20)]
        wrong = {"none": 0, "other": 0, "list": 0, "error": 0}
        end = time.monotonic() + 1.5

        def get(post_id):
            post = store.get(post_id)
            if post is None:
                wrong["none"] += 1
            elif post.post_id != post_id:
                wrong["other"] += 1

        def get_and_write(post_id):
            get(post_id)
            store.set_session_id(post_id, "S1")

        def list_all(_):
            if len(store.list_posts()) != len(ids):
                wrong["list"] += 1

        def repeat(call, post_id):
            while time.monotonic() < end:
                try:
                    call(post_id)
                except Exception:
                    wrong["error"] += 1

        threads = [
            threading.Thread(target=repeat, args=args)
            for args in ((get, ids[0]), (get_and_write, ids[1]), (list_all, None))
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert wrong == {"none": 0, "other": 0, "list": 0, "error": 0}

    def test_every_store_call_holds_the_lock(self, store):
        """연결에 손대는 순간마다(실행·읽기·커밋·닫기) 락이 잡혀 있다 — 모든 Python 버전에서 같은 결과."""
        store._conn.execute("CREATE TABLE schedules (post_id TEXT)")
        store._conn.execute("INSERT INTO schedules VALUES ('p')")
        store._conn.commit()
        unlocked, touched = [], set()

        class Watch:
            """연결과 그 커서의 대역 — 불릴 때마다 락을 본다."""

            def __init__(self, real):
                self._real = real

            def _see(self, name):
                touched.add(name)
                if not store._lock.locked():
                    unlocked.append(name)

            def __getattr__(self, name):
                def call(*args):
                    self._see(name)
                    result = getattr(self._real, name)(*args)
                    return Watch(result) if name == "execute" else result

                return call

            def __iter__(self):
                self._see("iter")
                return iter(self._real.fetchall())

        store._conn = Watch(store._conn)
        pid = store.create_post(topic="t").post_id
        store.set_session_id(pid, "S1")
        store.set_knobs(pid, {"model": "m"})
        store.set_endpoint(pid, "home")
        store.set_force_active(pid, True)
        store.touch_opened(pid)
        assert store.get(pid).session_id == "S1"
        assert len(store.list_posts()) == len(store.force_active_posts()) == 1
        assert len(store.drain_legacy_schedules()) == 1
        store.delete(pid)
        store.close()
        assert touched == {"execute", "fetchone", "fetchall", "iter", "commit", "close"}
        assert unlocked == []
