import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from core.memory import MemoryStore


class TestMemoryM4DataIntegrity(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Path(self._tmp.name) / "mem.db"

    def tearDown(self):
        import gc
        gc.collect()
        self._tmp.cleanup()

    def test_malformed_tool_calls_no_crash(self):
        store = MemoryStore(db_path=self.db)
        # inject malformed row
        store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                            (1.0, "user", "hi", "{bad json"))
        store._conn.commit()
        msgs = store.get_recent_messages(limit=5)
        store.close()
        self.assertEqual(msgs[0]["tool_calls"], [])

    def test_malformed_task_snapshot_no_crash(self):
        store = MemoryStore(db_path=self.db)
        store._conn.execute("INSERT INTO task_snapshots (timestamp, request, objective, plan_source, success, steps_json, context_json) VALUES (?,?,?,?,?,?,?)",
                            (1.0, "r", "o", "p", 1, "{bad", "{bad"))
        store._conn.commit()
        snaps = store.get_recent_task_snapshots(limit=5)
        store.close()
        self.assertEqual(snaps[0]["steps"], [])
        self.assertEqual(snaps[0]["context"], {})

    def test_add_message_empty_role_raises(self):
        store = MemoryStore(db_path=self.db)
        with self.assertRaises(ValueError):
            store.add_message("", "hi")
        store.close()

    def test_add_message_invalid_role_raises(self):
        store = MemoryStore(db_path=self.db)
        with self.assertRaises(ValueError):
            store.add_message("bogus", "hi")
        store.close()

    def test_add_message_none_content_raises(self):
        store = MemoryStore(db_path=self.db)
        with self.assertRaises(ValueError):
            store.add_message("user", None)
        store.close()

    def test_set_preference_empty_key_raises(self):
        store = MemoryStore(db_path=self.db)
        with self.assertRaises(ValueError):
            store.set_user_preference("", "v")
        store.close()

    def test_set_preference_none_value_raises(self):
        store = MemoryStore(db_path=self.db)
        with self.assertRaises(ValueError):
            store.set_user_preference("k", None)
        store.close()

    def test_integrity_report_ok(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        rep = store.integrity_report()
        store.close()
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["foreign_key_violations"], 0)

    def test_indexes_exist(self):
        store = MemoryStore(db_path=self.db)
        idx = {r[0] for r in store._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
        store.close()
        self.assertIn("idx_conv_ts", idx)
        self.assertIn("idx_task_ts", idx)
        self.assertIn("idx_ckpt_updated", idx)

    def test_search_history_pagination(self):
        store = MemoryStore(db_path=self.db)
        for i in range(5):
            store.add_message("user", f"hello world {i}")
        page1 = store.search_history("hello", limit=2, offset=0)
        page2 = store.search_history("hello", limit=2, offset=2)
        store.close()
        self.assertLessEqual(len(page1), 2)
        self.assertLessEqual(len(page2), 2)

    def test_clear_history_requires_confirm(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        with self.assertRaises(ValueError):
            store.clear_history()
        store.close()

    def test_clear_history_with_confirm(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        store.clear_history(confirm=True)
        msgs = store.get_recent_messages(limit=5)
        store.close()
        self.assertEqual(len(msgs), 0)

    def test_export_backup(self):
        store = MemoryStore(db_path=self.db)
        store.add_message("user", "x")
        store.set_user_preference("k", "v")
        path = str(self.db) + ".backup.json"
        store.export_backup(path)
        store.close()
        import json as j
        with open(path, encoding="utf-8") as f:
            data = j.load(f)
        self.assertEqual(len(data["tables"]["conversation_history"]["rows"]), 1)
        self.assertEqual(len(data["tables"]["user_memories"]["rows"]), 1)

    def test_foreign_keys_enabled(self):
        store = MemoryStore(db_path=self.db)
        fk = store._conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        store.close()
        self.assertEqual(fk, 1)

    def test_corrupted_record_skipped(self):
        store = MemoryStore(db_path=self.db)
        store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                            (1.0, "user", "good", "[]"))
        store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                            (2.0, "user", "bad", "{bad"))
        store._conn.commit()
        msgs = store.get_recent_messages(limit=5)
        store.close()
        # both rows returned; tool_calls for bad row is []
        self.assertEqual(len(msgs), 2)

    def test_delete_preference(self):
        store = MemoryStore(db_path=self.db)
        store.set_user_preference("k", "v")
        self.assertTrue(store.delete_user_preference("k"))
        self.assertFalse(store.delete_user_preference("k"))
        store.close()


if __name__ == "__main__":
    unittest.main()
