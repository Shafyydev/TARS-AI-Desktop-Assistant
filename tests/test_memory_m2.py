import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from core.memory import MemoryStore, UnsupportedSchemaVersion


def _make_db(path, version, tables):
    conn = sqlite3.connect(str(path))
    if "conversation_history" in tables:
        conn.execute("""CREATE TABLE conversation_history (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp REAL, role TEXT, content TEXT, tool_calls TEXT)""")
    if "user_memories" in tables:
        conn.execute("""CREATE TABLE user_memories (key TEXT PRIMARY KEY, value TEXT, updated_at REAL)""")
    if "working_context" in tables:
        conn.execute("""CREATE TABLE working_context (scope TEXT PRIMARY KEY, payload TEXT, updated_at REAL)""")
    if "task_snapshots" in tables:
        conn.execute("""CREATE TABLE task_snapshots (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp REAL, request TEXT, objective TEXT, plan_source TEXT, success INTEGER, steps_json TEXT, context_json TEXT)""")
    if "active_task_checkpoints" in tables:
        conn.execute("""CREATE TABLE active_task_checkpoints (task_id TEXT PRIMARY KEY, updated_at REAL, request TEXT, objective TEXT, state_json TEXT, status TEXT)""")
    conn.execute("CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT)")
    if version is not None:
        conn.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('schema_version', ?)", (str(version),))
    conn.commit()
    conn.close()


class TestMemoryM2Migration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        import gc; gc.collect(); self._tmp.cleanup()

    def test_fresh_init(self):
        db = self.tmp / "fresh.db"
        store = MemoryStore(db_path=db)
        v = store._read_schema_version()
        store.close()
        self.assertEqual(v, 3)

    def test_legacy_no_version(self):
        db = self.tmp / "legacy.db"
        _make_db(db, None, ["conversation_history", "user_memories"])
        store = MemoryStore(db_path=db)
        v = store._read_schema_version()
        store.close()
        self.assertEqual(v, 3)

    def test_v1_to_v2_and_v3(self):
        db = self.tmp / "v1.db"
        _make_db(db, 1, ["conversation_history", "user_memories"])
        store = MemoryStore(db_path=db)
        v = store._read_schema_version()
        # working_context and task_snapshots should exist
        tables = {r[0] for r in store._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        store.close()
        self.assertEqual(v, 3)
        self.assertIn("working_context", tables)
        self.assertIn("task_snapshots", tables)
        self.assertIn("active_task_checkpoints", tables)

    def test_v2_to_v3(self):
        db = self.tmp / "v2.db"
        _make_db(db, 2, ["conversation_history", "user_memories", "working_context", "task_snapshots"])
        store = MemoryStore(db_path=db)
        v = store._read_schema_version()
        tables = {r[0] for r in store._conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        store.close()
        self.assertEqual(v, 3)
        self.assertIn("active_task_checkpoints", tables)

    def test_repeated_init_idempotent(self):
        db = self.tmp / "rep.db"
        s1 = MemoryStore(db_path=db)
        s1.add_message("user", "hi")
        s1.close()
        s2 = MemoryStore(db_path=db)
        s3 = MemoryStore(db_path=db)
        self.assertEqual(s2._read_schema_version(), 3)
        self.assertEqual(s3._read_schema_version(), 3)
        s2.close(); s3.close()

    def test_rollback_on_injected_failure(self):
        db = self.tmp / "rb.db"
        _make_db(db, 2, ["conversation_history", "user_memories", "working_context", "task_snapshots"])
        # monkeypatch migrator to fail
        from core import memory as memmod
        orig = memmod._MIGRATIONS[2]
        def failing(conn):
            conn.execute("CREATE TABLE should_not_exist (x INTEGER)")
            raise RuntimeError("boom")
        memmod._MIGRATIONS[2] = failing
        try:
            with self.assertRaises(RuntimeError):
                MemoryStore(db_path=db)
        finally:
            memmod._MIGRATIONS[2] = orig
        # table should not exist (rollback)
        conn = __import__("sqlite3").connect(str(db))
        tabs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        conn.close()
        self.assertNotIn("should_not_exist", tabs)

    def test_interrupted_recovery(self):
        db = self.tmp / "int.db"
        _make_db(db, 2, ["conversation_history", "user_memories", "working_context", "task_snapshots"])
        # first attempt fails
        from core import memory as memmod
        orig = memmod._MIGRATIONS[2]
        def failing(conn):
            raise RuntimeError("interrupted")
        memmod._MIGRATIONS[2] = failing
        try:
            try:
                MemoryStore(db_path=db)
            except RuntimeError:
                pass
        finally:
            memmod._MIGRATIONS[2] = orig
        # recovery: reopen with correct migrator
        store = MemoryStore(db_path=db)
        self.assertEqual(store._read_schema_version(), 3)
        store.close()

    def test_unknown_future_version(self):
        db = self.tmp / "future.db"
        _make_db(db, 99, ["conversation_history", "user_memories", "schema_meta"])
        with self.assertRaises(UnsupportedSchemaVersion):
            MemoryStore(db_path=db)

    def test_concurrent_init(self):
        db = self.tmp / "conc.db"
        errors = []

        def worker():
            try:
                s = MemoryStore(db_path=db)
                s.close()
            except Exception as e:
                errors.append(str(e))

        threads = [__import__("threading").Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])

    def test_record_preservation_and_integrity(self):
        db = self.tmp / "pres.db"
        _make_db(db, 2, ["conversation_history", "user_memories", "working_context", "task_snapshots"])
        conn = __import__("sqlite3").connect(str(db))
        conn.execute("INSERT INTO user_memories (key, value, updated_at) VALUES (?,?,?)", ("k", '"v"', 1.0))
        conn.commit()
        conn.close()
        store = MemoryStore(db_path=db)
        self.assertEqual(store.get_user_preference("k"), "v")
        cur = store._conn.execute("PRAGMA integrity_check;")
        self.assertEqual(cur.fetchone()[0], "ok")
        store.close()


if __name__ == "__main__":
    unittest.main()
