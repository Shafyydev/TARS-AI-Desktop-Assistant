"""Unit & multi-thread concurrency tests for Phase 8 persistent memory & scheduler hardening."""
from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.memory import MemoryStore, search_memory, set_default_memory
from core.orchestrator import TaskOrchestrator
from core.scheduler import ReminderScheduler


class TestPhase8AdvancedMemory(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    def test_01_memory_store_wal_mode_and_multithread_stress(self):
        db = self.tmp / "mem_stress.db"
        store = MemoryStore(db_path=db)
        try:
            mode = store._conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(str(mode).lower(), "wal")

            errors = []

            def _worker(tid: int):
                try:
                    for i in range(25):
                        store.add_message("user", f"thread-{tid} task-{i} desktop status")
                        store.set_user_preference(f"pref_{tid}_{i % 5}", {"val": i, "thread": tid})
                        _ = store.get_recent_messages(limit=5)
                        _ = store.search_history("desktop status", limit=5)
                except Exception as exc:
                    errors.append(f"t{tid}: {exc!r}")

            threads = [threading.Thread(target=_worker, args=(idx,)) for idx in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=15.0)

            self.assertEqual(errors, [])
            recent = store.get_recent_messages(limit=250)
            self.assertEqual(len(recent), 200)
        finally:
            store.close()

    def test_02_scheduler_wal_and_concurrent_reminder_operations(self):
        rem_db = self.tmp / "rem_stress.db"
        sched = ReminderScheduler(db_path=rem_db)
        try:
            mode = sched.meta_conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(str(mode).lower(), "wal")

            errors = []
            created_ids = []
            id_lock = threading.Lock()

            def _rem_worker(tid: int):
                try:
                    for i in range(6):
                        res = sched.add_reminder(f"Meeting {tid}-{i}", delay_seconds=120 + i)
                        with id_lock:
                            created_ids.append(res["id"])
                        _ = sched.list_reminders()
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=_rem_worker, args=(i,)) for i in range(4)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=15.0)

            self.assertEqual(errors, [])
            self.assertEqual(len(created_ids), 24)
            listed = sched.list_reminders()
            self.assertEqual(len(listed), 24)
            removed = sched.cancel_all_reminders()
            self.assertEqual(removed, 24)
        finally:
            sched.shutdown()

    def test_03_working_context_and_task_snapshots_persist_across_restart(self):
        db = self.tmp / "persist.db"
        mem1 = MemoryStore(db_path=db)

        fake_agent1 = MagicMock()
        fake_agent1.system_prompt = "You are TARS."
        fake_agent1.whatsapp_state = None
        fake_agent1.memory = mem1
        fake_agent1.tool_registry = {"list_directory": lambda location="": {}}

        fake_llm = MagicMock()
        fake_llm.provider = "bedrock"
        fake_llm.available.return_value = True
        fake_llm.supports_vision.return_value = True
        fake_llm.run_tool_agent_loop.return_value = {
            "success": True,
            "response": "Listed workspace files.",
            "steps": [{"tool": "list_directory", "args": {"location": "D:/codehub"}, "result": {"success": True}}],
        }

        with patch("core.orchestrator.LLMProvider", return_value=fake_llm):
            orch1 = TaskOrchestrator(fake_agent1)
            orch1.llm = fake_llm
            orch1.context["last_directory"] = r"D:\codehub\TARS"
            orch1.context["last_files"] = ["main.py", "README.md"]
            orch1.context["last_browser_url"] = "https://github.com/Shafyydev"
            res = orch1.run_orchestrated_task("List files in workspace")
            self.assertTrue(res["success"])

        mem1.close()

        # Simulate complete process restart with fresh MemoryStore & TaskOrchestrator
        mem2 = MemoryStore(db_path=db)
        try:
            fake_agent2 = MagicMock()
            fake_agent2.memory = mem2
            with patch("core.orchestrator.LLMProvider", return_value=fake_llm):
                orch2 = TaskOrchestrator(fake_agent2)

            self.assertEqual(orch2.context["last_directory"], r"D:\codehub\TARS")
            self.assertEqual(orch2.context["last_files"], ["main.py", "README.md"])
            self.assertEqual(orch2.context["last_browser_url"], "https://github.com/Shafyydev")

            snaps = mem2.get_recent_task_snapshots(limit=5)
            self.assertEqual(len(snaps), 1)
            self.assertEqual(snaps[0]["request"], "List files in workspace")
            self.assertTrue(snaps[0]["success"])
            self.assertEqual(snaps[0]["plan_source"], "llm:bedrock")
        finally:
            mem2.close()

    def test_04_ranked_retrieval_handles_multi_token_and_non_contiguous_queries(self):
        db = self.tmp / "ranked.db"
        store = MemoryStore(db_path=db)
        prev = None
        try:
            from core import memory as mem_mod

            prev = mem_mod._default_memory_store
            set_default_memory(store)

            store.set_user_preference("deploy_target", "AWS Bedrock Claude Opus 4.5 in ap-south-1 Mumbai region")
            store.set_user_preference("editor", "VS Code Dark Modern")
            store.add_message("user", "Check quarterly budget spreadsheet in Documents tomorrow")
            store.add_message("assistant", "Prepared screenshot analysis pipeline for Notepad dialogs")

            # Multi-word non-contiguous query ("aws ap-south-1 opus") failed raw LIKE before; now scores & matches!
            res = search_memory("aws mumbai opus")
            self.assertTrue(res["success"])
            self.assertIn("deploy_target", res["matching_facts"])

            hist = search_memory("budget spreadsheet")
            self.assertGreaterEqual(len(hist["history_matches"]), 1)
            self.assertIn("quarterly budget", hist["history_matches"][0]["content"])
        finally:
            if prev is not None:
                set_default_memory(prev)
            store.close()


if __name__ == "__main__":
    unittest.main()
