"""Tests for Priority 2 (multi-step execution workflows & checkpoint resume) and Priority 3 (adaptive recovery, hung windows, browser crash recovery, dashboard APIs)."""
from __future__ import annotations

import json
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.brain import TARSAgent
from core.memory import MemoryStore
from core.task_state import TaskState
from tools import browser_automation as ba
from tools import gui_tools


def _make_isolated_agent(tmp_dir: str) -> TARSAgent:
    """Builds a real TARSAgent backed by an isolated TemporaryDirectory MemoryStore."""
    mem = MemoryStore(db_path=str(Path(tmp_dir) / "memory.db"))
    try:
        with patch("core.brain.MemoryStore", return_value=mem):
            agent = TARSAgent()
    except Exception:
        mem.close()
        raise
    return agent


class TestPriority2And3Recovery(unittest.TestCase):
    def test_01_end_to_end_multistep_workflow_creates_processes_verifies_real_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = _make_isolated_agent(tmp)
            agent.confirmation_callback = lambda _tool, _args: True
            try:
                raw_file = Path(tmp) / "raw_metrics.txt"
                report_file = Path(tmp) / "summary_report.txt"

                plan_json = json.dumps({
                    "objective": "Create input data, transform it with PowerShell, save report, and verify",
                    "needs_clarification": False,
                    "steps": [
                        {
                            "description": "Write raw metrics file",
                            "tool": "write_or_append_file",
                            "args": {
                                "path": str(raw_file),
                                "content": "alpha=10\nbeta=20\n",
                                "append": False,
                            },
                            "verify_check": f"path:{raw_file}",
                        },
                        {
                            "description": "Process metrics into summary report",
                            "tool": "run_powershell",
                            "args": {
                                "command": (
                                    f"$c = (Get-Content '{raw_file}').Count; "
                                    f"Set-Content -Path '{report_file}' -Value ('COUNT=' + $c) -Encoding UTF8"
                                )
                            },
                            "verify_check": f"path:{report_file}",
                        },
                        {
                            "description": "Read final verified report",
                            "tool": "read_file",
                            "args": {"path": str(report_file)},
                            "verify_check": f"path:{report_file}",
                        },
                    ],
                })

                fake_llm = MagicMock()
                fake_llm.provider = "bedrock"
                fake_llm.model = "anthropic.claude-opus-4-5"
                fake_llm.available.return_value = True
                fake_llm.run_tool_agent_loop.return_value = {
                    "success": True,
                    "response": plan_json,
                    "steps": [],
                    "no_tool_calls": True,
                }
                agent.orchestrator.llm = fake_llm

                result = agent.orchestrator.plan_and_execute_task(
                    f"Write metrics to {raw_file}, count lines, and verify {report_file}",
                    verify_each_step=True,
                )

                self.assertTrue(result["success"], result)
                self.assertTrue(raw_file.exists())
                self.assertTrue(report_file.exists())
                self.assertIn("COUNT=2", report_file.read_text(encoding="utf-8"))
                self.assertEqual(len(result["task_state"]["completed"]), 3)
                # Completed checkpoint must not linger as an interrupted task
                self.assertEqual(agent.orchestrator.get_interrupted_tasks(), [])
                cp = agent.memory.get_task_checkpoint(result["task_state"]["task_id"])
                self.assertIsNotNone(cp)
                self.assertEqual(cp["status"], "completed")
            finally:
                agent.memory.close()

    def test_02_adaptive_replan_recovers_from_failure_and_blocks_repeat_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = _make_isolated_agent(tmp)
            try:
                missing_file = Path(tmp) / "missing_source.txt"
                fallback_file = Path(tmp) / "recovered_output.txt"

                initial_plan = json.dumps({
                    "objective": "Read file with adaptive recovery",
                    "needs_clarification": False,
                    "steps": [
                        {
                            "description": "Attempt to read missing source",
                            "tool": "read_file",
                            "args": {"path": str(missing_file)},
                        }
                    ],
                })
                replan_json = json.dumps({
                    "objective": "Create fallback output cleanly",
                    "needs_clarification": False,
                    "steps": [
                        {
                            "description": "Create fallback file",
                            "tool": "write_or_append_file",
                            "args": {
                                "path": str(fallback_file),
                                "content": "recovered ok\n",
                                "append": False,
                            },
                            "verify_check": f"path:{fallback_file}",
                        },
                        {
                            "description": "Verify fallback file contents",
                            "tool": "read_file",
                            "args": {"path": str(fallback_file)},
                            "verify_check": f"path:{fallback_file}",
                        },
                    ],
                })

                fake_llm = MagicMock()
                fake_llm.provider = "bedrock"
                fake_llm.model = "anthropic.claude-opus-4-5"
                fake_llm.available.return_value = True
                fake_llm.run_tool_agent_loop.side_effect = [
                    {"success": True, "response": initial_plan, "steps": [], "no_tool_calls": True},
                    {"success": True, "response": replan_json, "steps": [], "no_tool_calls": True},
                ]
                agent.orchestrator.llm = fake_llm

                result = agent.orchestrator.plan_and_execute_task(
                    "Read missing file and save output",
                    verify_each_step=True,
                    replan_on_failure=True,
                )

                self.assertTrue(result["success"], result)
                self.assertTrue(result.get("adapted"))
                self.assertTrue(fallback_file.exists())
                self.assertIn("recovered ok", fallback_file.read_text(encoding="utf-8"))
                self.assertEqual(agent.orchestrator.get_interrupted_tasks(), [])

                # Duplicate signature guard must abort repeated identical step without looping
                dup_state = TaskState.from_plan(
                    request="Loop test",
                    objective="Guard duplicate execution",
                    steps_spec=[
                        {
                            "description": "Completed initial read",
                            "tool": "read_file",
                            "args": {"path": str(fallback_file)},
                        },
                        {
                            "description": "Repeat same read",
                            "tool": "read_file",
                            "args": {"path": str(fallback_file)},
                        },
                    ],
                )
                dup_state.mark_done(0, {"success": True})
                dup_state.steps[1].attempts = 1
                dup_state.current_index = 1
                dup_res = agent.orchestrator._execute_plan_state(dup_state, replan_on_failure=False)
                self.assertFalse(dup_res["success"])
                self.assertIn("repeated identical action", dup_res["response"].lower())
            finally:
                agent.memory.close()

    def test_03_crash_checkpoint_and_resume_across_agent_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            step1_file = Path(tmp) / "step1.txt"
            step2_file = Path(tmp) / "step2.txt"

            agent1 = _make_isolated_agent(tmp)
            try:
                state = TaskState.from_plan(
                    request="Two-stage build",
                    objective="Create step1 and step2 files reliably",
                    steps_spec=[
                        {
                            "description": "Create step 1 artifact",
                            "tool": "write_or_append_file",
                            "args": {"path": str(step1_file), "content": "one\n", "append": False},
                            "verify_check": f"path:{step1_file}",
                        },
                        {
                            "description": "Create step 2 artifact",
                            "tool": "write_or_append_file",
                            "args": {"path": str(step2_file), "content": "two\n", "append": False},
                            "verify_check": f"path:{step2_file}",
                        },
                    ],
                )
                # Execute step 0, persist checkpoint as if process died before step 1
                res0 = agent1.execute_tool(state.steps[0].tool, state.steps[0].args)
                self.assertTrue(res0["success"], res0)
                state.mark_done(0, res0)
                state.current_index = 1
                agent1.memory.save_task_checkpoint(state.task_id, state.to_dict(), status="in_progress")
                saved_id = state.task_id

                # Overwrite step1 externally with sentinel so we prove resume does NOT redo completed step 0
                step1_file.write_text("PRESERVED_FROM_BEFORE_CRASH\n", encoding="utf-8")
            finally:
                agent1.memory.close()

            # Simulate fresh process startup reading same SQLite database
            agent2 = _make_isolated_agent(tmp)
            try:
                interrupted = agent2.orchestrator.get_interrupted_tasks()
                self.assertEqual(len(interrupted), 1)
                self.assertEqual(interrupted[0]["task_id"], saved_id)

                resumed = agent2.orchestrator.resume_interrupted_task(task_id=saved_id, verify_each_step=True)
                self.assertTrue(resumed["success"], resumed)
                self.assertEqual(resumed["resumed_from_task_id"], saved_id)
                self.assertEqual(step1_file.read_text(encoding="utf-8"), "PRESERVED_FROM_BEFORE_CRASH\n")
                self.assertTrue(step2_file.exists())
                self.assertEqual(step2_file.read_text(encoding="utf-8"), "two\n")
                self.assertEqual(agent2.orchestrator.get_interrupted_tasks(), [])
            finally:
                agent2.memory.close()

    def test_04_hung_application_health_check_and_focus_refusal(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = _make_isolated_agent(tmp)
            try:
                self.assertIn("check_application_health", agent.tool_registry)
                self.assertIn("check_application_health", agent.orchestrator.MODEL_TOOL_NAMES)
                self.assertIn("check_application_health", agent.orchestrator.WINDOW_APP_TOOL_NAMES)
            finally:
                agent.memory.close()

        fake_win32 = MagicMock()
        fake_win32.GetWindowText.return_value = "Notepad - Unresponsive"
        fake_win32.GetWindowRect.return_value = (10, 10, 500, 400)

        with patch.object(gui_tools, "_find_window_handle", return_value=12345), \
             patch.object(gui_tools, "_is_hwnd_hung", return_value=True), \
             patch.dict("sys.modules", {"win32gui": fake_win32}):
            health = gui_tools.check_application_health("Notepad")
            self.assertTrue(health["success"])
            self.assertTrue(health["found"])
            self.assertTrue(health["hung"])
            self.assertFalse(health["responding"])

            focus = gui_tools.focus_window("Notepad")
            self.assertFalse(focus["success"])
            self.assertTrue(focus["hung"])
            fake_win32.SetForegroundWindow.assert_not_called()

        with patch.object(gui_tools, "_find_window_handle", return_value=12345), \
             patch.object(gui_tools, "_is_hwnd_hung", return_value=False), \
             patch.dict("sys.modules", {"win32gui": fake_win32}):
            healthy = gui_tools.check_application_health("Notepad")
            self.assertTrue(healthy["success"])
            self.assertFalse(healthy["hung"])
            self.assertTrue(healthy["responding"])

    def test_05_browser_crash_recovery_resets_and_retries_across_actions(self):
        class TargetClosedError(Exception):
            pass

        calls = {"nav": 0, "extract": 0, "search": 0}
        stale_page = MagicMock()
        stale_page.url = "https://example.com"
        fresh_page = MagicMock()
        fresh_page.url = "https://example.com"
        fresh_page.title.return_value = "Example Domain"
        fresh_page.inner_text.return_value = "Example body text"
        fresh_page.locator.return_value.count.return_value = 0

        def nav_goto(*args, **kwargs):
            calls["nav"] += 1
            if calls["nav"] == 1:
                raise TargetClosedError("Target page, context or browser has been closed")

        def extract_text(*args, **kwargs):
            calls["extract"] += 1
            if calls["extract"] == 1:
                raise RuntimeError("Browser has been closed")
            return "Recovered text"

        stale_page.goto.side_effect = nav_goto
        fresh_page.goto.side_effect = nav_goto
        stale_page.inner_text.side_effect = extract_text
        fresh_page.inner_text.side_effect = extract_text

        with patch.object(ba, "_ensure_browser", side_effect=[stale_page, fresh_page]) as ens, \
             patch.object(ba, "_reset_browser_state") as rst:
            nav_res = ba.browser_navigate("example.com")
        self.assertTrue(nav_res["success"], nav_res)
        self.assertEqual(calls["nav"], 2)
        self.assertEqual(rst.call_count, 1)
        self.assertEqual(ens.call_count, 2)

        with patch.object(ba, "_ensure_browser", side_effect=[stale_page, fresh_page]), \
             patch.object(ba, "_reset_browser_state") as rst2:
            ext_res = ba.browser_extract_text()
        self.assertTrue(ext_res["success"], ext_res)
        self.assertEqual(ext_res["text"], "Recovered text")
        self.assertEqual(rst2.call_count, 1)

        def search_goto(*args, **kwargs):
            calls["search"] += 1
            if calls["search"] == 1:
                raise TargetClosedError("Session closed")

        stale_page.goto.side_effect = search_goto
        fresh_page.goto.side_effect = search_goto
        stale_page.url = fresh_page.url = "https://www.google.com"
        with patch.object(ba, "_ensure_browser", side_effect=[stale_page, fresh_page]), \
             patch.object(ba, "_reset_browser_state") as rst3:
            srch_res = ba.browser_search("python unittest")
        self.assertTrue(srch_res["success"], srch_res)
        self.assertEqual(rst3.call_count, 1)

        # Non-recoverable error must NOT trigger browser reset/retry
        stale_page.url = "https://example.com"
        stale_page.goto.side_effect = ValueError("Malformed URL argument")
        with patch.object(ba, "_ensure_browser", return_value=stale_page), \
             patch.object(ba, "_reset_browser_state") as rst4:
            bad_res = ba.browser_navigate("example.com")
        self.assertFalse(bad_res["success"])
        self.assertEqual(rst4.call_count, 0)

    def test_06_dashboard_api_status_tasks_diagnostics(self):
        from fastapi.testclient import TestClient
        from dashboard import server as srv

        with tempfile.TemporaryDirectory() as tmp:
            agent = _make_isolated_agent(tmp)
            try:
                fake_llm = MagicMock()
                fake_llm.provider = "groq"
                fake_llm.model = "openai/gpt-oss-20b"
                fake_llm.available.return_value = True
                fake_llm.supports_vision.return_value = False
                agent.orchestrator.llm = fake_llm

                state = TaskState.from_plan(
                    request="Checkpoint check",
                    objective="Expose interrupted task to dashboard",
                    steps_spec=[{"description": "Step A", "tool": "read_file", "args": {"path": "x"}}],
                )
                agent.memory.save_task_checkpoint(state.task_id, state.to_dict(), status="in_progress")

                client = TestClient(srv.app)
                with patch.object(srv, "get_agent", return_value=agent), \
                     patch("tools.get_system_telemetry", return_value={"cpu_percent": 12.0}):
                    status_resp = client.get("/api/status")
                    tasks_resp = client.get("/api/tasks")
                    diag_resp = client.get("/api/diagnostics")

                self.assertEqual(status_resp.status_code, 200)
                status_data = status_resp.json()
                self.assertTrue(status_data["online"])
                self.assertEqual(status_data["llm"]["provider"], "groq")
                self.assertEqual(status_data["llm"]["model"], "openai/gpt-oss-20b")

                self.assertEqual(tasks_resp.status_code, 200)
                tasks_data = tasks_resp.json()
                self.assertTrue(tasks_data["success"])
                self.assertEqual(len(tasks_data["interrupted_tasks"]), 1)
                self.assertEqual(tasks_data["interrupted_tasks"][0]["task_id"], state.task_id)

                self.assertEqual(diag_resp.status_code, 200)
                diag_data = diag_resp.json()
                self.assertTrue(diag_data["success"])
                self.assertEqual(diag_data["memory_schema_version"], 3)
                self.assertEqual(diag_data["interrupted_tasks_count"], 1)
                self.assertIn("startup_config", diag_data)
                self.assertIn("browser", diag_data)
            finally:
                agent.memory.close()

    def test_07_voice_listener_init_suppresses_deprecation_warnings(self):
        from core.voice_listener import VoiceListener

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            listener = VoiceListener()
            dep_msgs = [
                str(w.message)
                for w in caught
                if issubclass(w.category, DeprecationWarning) and "distutils" in str(w.message).lower()
            ]
        self.assertEqual(dep_msgs, [])
        health = listener.health_check()
        self.assertIn("recognizer_ready", health)


if __name__ == "__main__":
    unittest.main()
