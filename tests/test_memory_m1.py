import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from core.memory import MemoryStore


class TestMemoryM1Transactions(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "mem.db"

    def tearDown(self):
        self._tmp.cleanup()

    def test_commit_persists(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "hello")
        store.close()
        store2 = MemoryStore(db_path=self.db)
        msgs = store2.get_recent_messages(limit=5)
        store2.close()
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "hello")

    def test_rollback_on_exception(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "before")
        try:
            with store._transaction():
                store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                                    (1.0, "user", "partial", "[]"))
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        msgs = store.get_recent_messages(limit=5)
        store.close()
        contents = [m["content"] for m in msgs]
        self.assertIn("before", contents)
        self.assertNotIn("partial", contents)

    def test_failed_write_preserves_existing(self):
        store = MemoryStore(db_path=self.db)
        store.set_user_preference("k", "v1")
        try:
            with store._transaction():
                store._conn.execute("INSERT INTO user_memories (key, value, updated_at) VALUES (?,?,?)",
                                    ("k2", "v2", 1.0))
                raise ValueError("fail")
        except ValueError:
            pass
        self.assertEqual(store.get_user_preference("k"), "v1")
        self.assertIsNone(store.get_user_preference("k2"))
        store.close()

    def test_concurrent_writes_no_loss(self):
        store = MemoryStore(db_path=self.db)
        errors = []

        def worker(i):
            try:
                for j in range(10):
                    store.add_message("user", f"t{i}-{j}")
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        store.close()
        store2 = MemoryStore(db_path=self.db)
        msgs = store2.get_recent_messages(limit=1000)
        store2.close()
        self.assertEqual(errors, [])
        self.assertEqual(len(msgs), 40)

    def test_reopen_after_failure(self):
        store = MemoryStore(db_path=self.db)
        try:
            with store._transaction():
                raise RuntimeError("x")
        except RuntimeError:
            pass
        # store should still be usable
        store.add_message("user", "after")
        msgs = store.get_recent_messages(limit=5)
        store.close()
        self.assertEqual(msgs[0]["content"], "after")

    def test_lock_contention_serializes(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "init")
        results = []

        def worker():
            store.add_message("user", "concurrent")
            results.append("ok")

        t1 = threading.Thread(target=worker)
        t2 = threading.Thread(target=worker)
        t1.start(); t2.start()
        t1.join(); t2.join()
        store.close()
        store2 = MemoryStore(db_path=self.db)
        msgs = store2.get_recent_messages(limit=100)
        store2.close()
        self.assertEqual(len(results), 2)
        self.assertEqual(len(msgs), 3)

    def test_integrity_check(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        cur = store._conn.execute("PRAGMA integrity_check;")
        self.assertEqual(cur.fetchone()[0], "ok")
        store.close()


if __name__ == "__main__":
    unittest.main()
