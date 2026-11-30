import json
import os
import tempfile
import unittest
from pathlib import Path

from core.memory import MemoryStore


class TestAllowedRootContainment(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.db = self.tmp / "mem.db"

    def tearDown(self):
        import gc
        gc.collect()
        self._tmp.cleanup()

    def test_outside_root_rejected(self):
        store = MemoryStore(db_path=self.db)
        outside = Path(tempfile.gettempdir()) / "outside.json"
        with self.assertRaises(ValueError):
            store.export_backup(str(outside), confirm=True, allowed_root=str(self.tmp))
        store.close()

    def test_inside_root_accepted(self):
        store = MemoryStore(db_path=self.db)
        inside = self.tmp / "inside.json"
        store.export_backup(str(inside), confirm=True, allowed_root=str(self.tmp))
        self.assertTrue(inside.exists())
        store.close()

    def test_restore_outside_root_rejected(self):
        store = MemoryStore(db_path=self.db)
        outside = Path(tempfile.gettempdir()) / "outside.json"
        with self.assertRaises(ValueError):
            store.restore_backup(str(outside), confirm=True, allowed_root=str(self.tmp))
        store.close()

    def test_intermediate_symlink_escape(self):
        store = MemoryStore(db_path=self.db)
        target_dir = Path(tempfile.gettempdir())
        link_dir = self.tmp / "linkdir"
        try:
            link_dir.symlink_to(target_dir, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks not supported")
        bad_path = link_dir / "escape.json"
        with self.assertRaises(ValueError):
            store.export_backup(str(bad_path), confirm=True, allowed_root=str(self.tmp))
        store.close()


if __name__ == "__main__":
    unittest.main()
