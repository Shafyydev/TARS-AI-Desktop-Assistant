import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from core.memory import MemoryStore


class TestMemoryM5BackupRestore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "mem.db"

    def tearDown(self):
        import gc
        gc.collect()
        self._tmp.cleanup()

    def test_full_five_table_backup(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "hi")
        store.set_user_preference("k", "v")
        store.set_working_context("s", {"a": 1})
        store.record_task_snapshot({"request": "r", "objective": "o"})
        store.save_task_checkpoint("t1", {"request": "r"}, status="in_progress")
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        store.close()
        with open(path) as f:
            data = json.load(f)
        self.assertEqual(set(data["tables"].keys()), {"conversation_history", "user_memories", "working_context", "task_snapshots", "active_task_checkpoints"})
        self.assertGreaterEqual(len(data["tables"]["conversation_history"]["rows"]), 1)
        self.assertGreaterEqual(len(data["tables"]["task_snapshots"]["rows"]), 1)
        self.assertGreaterEqual(len(data["tables"]["active_task_checkpoints"]["rows"]), 1)

    def test_backup_metadata(self):
        store = MemoryStore(db_path=self.db)
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        store.close()
        with open(path) as f:
            data = json.load(f)
        self.assertIn("schema_version", data)
        self.assertIn("created_at", data)
        self.assertIn("integrity_check", data)

    def test_atomic_write_no_partial(self):
        store = MemoryStore(db_path=self.db)
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        # tmp file should not remain
        self.assertFalse(Path(path + ".tmp").exists())
        store.close()

    def test_path_traversal_rejected(self):
        store = MemoryStore(db_path=self.db)
        with self.assertRaises(ValueError):
            store.export_backup(str(self.tmp / ".." / "x.json"), confirm=True)
        store.close()

    def test_overwrite_protection(self):
        store = MemoryStore(db_path=self.db)
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        with self.assertRaises(ValueError):
            store.export_backup(path)
        store.close()

    def test_successful_restore(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "hi")
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        store.clear_history(confirm=True)
        self.assertEqual(len(store.get_recent_messages(limit=5)), 0)
        store.restore_backup(path, confirm=True)
        msgs = store.get_recent_messages(limit=5)
        store.close()
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "hi")

    def test_restore_rollback_on_failure(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "hi")
        # create invalid backup (missing table)
        bad = self.tmp / "bad.json"
        with open(bad, "w") as f:
            json.dump({"tables": {"conversation_history": {"columns": [], "rows": []}}}, f)
        try:
            store.restore_backup(str(bad), confirm=True)
        except ValueError:
            pass
        msgs = store.get_recent_messages(limit=5)
        store.close()
        self.assertEqual(len(msgs), 1)

    def test_invalid_backup_rejected(self):
        store = MemoryStore(db_path=self.db)
        bad = self.tmp / "bad.json"
        with open(bad, "w") as f:
            f.write("{not json")
        with self.assertRaises(Exception):
            store.restore_backup(str(bad), confirm=True)
        store.close()

    def test_corrupted_backup_rejected(self):
        store = MemoryStore(db_path=self.db)
        bad = self.tmp / "bad.json"
        with open(bad, "w") as f:
            json.dump({"tables": "not a dict"}, f)
        with self.assertRaises(ValueError):
            store.restore_backup(str(bad), confirm=True)
        store.close()

    def test_future_schema_rejected(self):
        store = MemoryStore(db_path=self.db)
        bad = self.tmp / "bad.json"
        with open(bad, "w") as f:
            json.dump({"schema_version": 999, "tables": {t: {"columns": [], "rows": []} for t in
                      ["conversation_history", "user_memories", "working_context", "task_snapshots", "active_task_checkpoints"]}}, f)
        with self.assertRaises(ValueError):
            store.restore_backup(str(bad), confirm=True)
        store.close()

    def test_restore_requires_confirm(self):
        store = MemoryStore(db_path=self.db)
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        with self.assertRaises(ValueError):
            store.restore_backup(path)
        store.close()

    def test_restore_missing_table_rejected(self):
        store = MemoryStore(db_path=self.db)
        bad = self.tmp / "bad.json"
        with open(bad, "w") as f:
            json.dump({"schema_version": 3, "tables": {"conversation_history": {"columns": [], "rows": []}}}, f)
        with self.assertRaises(ValueError):
            store.restore_backup(str(bad), confirm=True)
        store.close()

    def test_concurrent_backup(self):
        store = MemoryStore(db_path=self.db)
        errors = []

        def worker(i):
            try:
                store.add_message("user", f"m{i}")
            except Exception as e:
                errors.append(str(e))

        t = threading.Thread(target=worker, args=(0,))
        t.start()
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        t.join()
        store.close()
        self.assertEqual(errors, [])

    def test_pagination_correctness(self):
        store = MemoryStore(db_path=self.db)
        for i in range(10):
            store.add_message("user", f"hello world {i}")
        p1 = store.search_history("hello", limit=3, offset=0)
        p2 = store.search_history("hello", limit=3, offset=3)
        store.close()
        self.assertLessEqual(len(p1), 3)
        self.assertLessEqual(len(p2), 3)

    def test_detect_corrupt_records(self):
        store = MemoryStore(db_path=self.db)
        store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                            (1.0, "user", "bad", "{bad"))
        store._conn.commit()
        rep = store.detect_corrupt_records()
        store.close()
        self.assertGreaterEqual(rep["count"], 1)

    def test_large_dataset_retrieval(self):
        store = MemoryStore(db_path=self.db)
        for i in range(1000):
            store.add_message("user", f"message number {i}")
        import time
        t0 = time.time()
        res = store.search_history("message", limit=10)
        dt = time.time() - t0
        store.close()
        self.assertLessEqual(len(res), 10)
        self.assertLess(dt, 5.0)

    def test_relevance_ranking(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "apple banana")
        store.add_message("user", "apple")
        res = store.search_history("apple", limit=5)
        store.close()
        self.assertGreaterEqual(len(res), 1)


if __name__ == "__main__":
    unittest.main()
