import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.memory import MemoryStore


class TestM5Remediation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "mem.db"

    def tearDown(self):
        import gc
        gc.collect()
        self._tmp.cleanup()

    def test_symlink_path_rejected(self):
        store = MemoryStore(db_path=self.db)
        link = self.tmp / "link.json"
        target = self.tmp / "target.json"
        target.write_text("{}")
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("symlinks not supported")
        with self.assertRaises(ValueError):
            store.export_backup(str(link), confirm=True)
        store.close()

    def test_absolute_path_outside_allowed_rejected(self):
        store = MemoryStore(db_path=self.db)
        outside = Path(tempfile.gettempdir()) / "escape.json"
        # traversal via ..
        with self.assertRaises(ValueError):
            store.export_backup(str(self.tmp / ".." / "escape.json"), confirm=True)
        store.close()

    def test_restore_symlink_rejected(self):
        store = MemoryStore(db_path=self.db)
        link = self.tmp / "link.json"
        target = self.tmp / "target.json"
        target.write_text("{}")
        try:
            link.symlink_to(target)
        except OSError:
            self.skipTest("symlinks not supported")
        with self.assertRaises(ValueError):
            store.restore_backup(str(link), confirm=True)
        store.close()

    def test_restore_incompatible_columns_rejected(self):
        store = MemoryStore(db_path=self.db)
        bad = self.tmp / "bad.json"
        with open(bad, "w") as f:
            json.dump({"schema_version": 3, "tables": {
                "conversation_history": {"columns": ["id", "timestamp", "role", "content", "tool_calls", "extra"], "rows": []},
                "user_memories": {"columns": ["key", "value", "updated_at"], "rows": []},
                "working_context": {"columns": ["scope", "payload", "updated_at"], "rows": []},
                "task_snapshots": {"columns": ["id", "timestamp", "request", "objective", "plan_source", "success", "steps_json", "context_json"], "rows": []},
                "active_task_checkpoints": {"columns": ["task_id", "updated_at", "request", "objective", "state_json", "status"], "rows": []},
            }}, f)
        # database should remain unchanged
        store.add_message("user", "keep")
        before = len(store.get_recent_messages(limit=5))
        try:
            store.restore_backup(str(bad), confirm=True)
        except ValueError:
            pass
        after = len(store.get_recent_messages(limit=5))
        store.close()
        self.assertEqual(before, after)

    def test_fs_failure_atomicity(self):
        store = MemoryStore(db_path=self.db)
        path = str(self.tmp / "b.json")
        store.export_backup(path, confirm=True)
        # monkeypatch os.replace to fail
        with patch("core.memory.os.replace", side_effect=OSError("disk full")):
            try:
                store.export_backup(path, confirm=True)
            except OSError:
                pass
        # original file intact
        self.assertTrue(Path(path).exists())
        # tmp file cleaned up
        self.assertFalse(Path(path + ".tmp").exists())
        store.close()

    def test_dedup_preserves_distinct_records(self):
        store = MemoryStore(db_path=self.db)
        # insert two messages with same content but different timestamps
        store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                            (1.0, "user", "same", "[]"))
        store._conn.execute("INSERT INTO conversation_history (timestamp, role, content, tool_calls) VALUES (?,?,?,?)",
                            (2.0, "user", "same", "[]"))
        store._conn.commit()
        res = store.search_history("same", limit=10)
        store.close()
        # both distinct records should appear (different timestamps)
        self.assertEqual(len(res), 2)


if __name__ == "__main__":
    unittest.main()
