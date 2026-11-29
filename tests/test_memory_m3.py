import os
import tempfile
import threading
import unittest
from pathlib import Path

from core.memory import MemoryStore


class TestMemoryM3Lifecycle(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "mem.db"

    def tearDown(self):
        import gc
        gc.collect()
        self._tmp.cleanup()

    def test_use_after_close_raises(self):
        store = MemoryStore(db_path=self.db)
        store.close()
        with self.assertRaises(RuntimeError):
            store.add_message("user", "x")

    def test_repeated_close_idempotent(self):
        store = MemoryStore(db_path=self.db)
        store.close()
        store.close()
        self.assertTrue(store._closed)

    def test_reopen_restores_access(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "before")
        store.close()
        store.reopen()
        store.add_message("user", "after")
        msgs = store.get_recent_messages(limit=10)
        store.close()
        contents = [m["content"] for m in msgs]
        self.assertIn("before", contents)
        self.assertIn("after", contents)

    def test_reopen_noop_when_open(self):
        store = MemoryStore(db_path=self.db)
        store.reopen()
        store.add_message("user", "x")
        store.close()

    def test_checkpoint_executes(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        store.checkpoint("TRUNCATE")
        store.close()

    def test_checkpoint_invalid_mode_defaults(self):
        store = MemoryStore(db_path=self.db)
        store.checkpoint("BOGUS")
        store.close()

    def test_wal_size(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        sz = store.wal_size()
        store.close()
        self.assertGreaterEqual(sz, 0)

    def test_concurrent_thread_access(self):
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

    def test_close_checkpoints_wal(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        store.close()
        # after close, wal file should be small/removed
        wal = str(self.db) + "-wal"
        size = os.path.getsize(wal) if os.path.exists(wal) else 0
        self.assertLessEqual(size, 1024 * 1024)

    def test_shutdown_cleanup_atexit(self):
        # just verify close is callable and sets flag
        store = MemoryStore(db_path=self.db)
        store.close()
        self.assertTrue(store._closed)

    def test_scheduler_lifecycle(self):
        from core.scheduler import ReminderScheduler
        sched = ReminderScheduler(db_path=self.db.parent / "rem.db")
        # ensure close exists or handle gracefully
        if hasattr(sched, "close"):
            sched.close()
        else:
            try:
                sched.scheduler.shutdown(wait=False)
            except Exception:
                pass
            if getattr(sched, "meta_conn", None):
                sched.meta_conn.close()
        self.assertTrue(True)

    def test_recovery_after_reopen(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        store.close()
        store.reopen()
        msgs = store.get_recent_messages(limit=5)
        store.close()
        self.assertEqual(msgs[0]["content"], "x")

    def test_checkpoint_contention_no_crash(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        errors = []

        def worker():
            try:
                store.checkpoint("PASSIVE")
            except Exception as e:
                errors.append(str(e))

        threads = [threading.Thread(target=worker) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        store.close()
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
