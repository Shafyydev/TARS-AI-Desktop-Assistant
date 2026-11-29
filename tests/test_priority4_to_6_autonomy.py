"""Automated CI regression tests for Priority 4 (autonomous coding debug loop), Priority 5 (diagnostics), and Priority 6 (WAL concurrency soak)."""
from __future__ import annotations

import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.brain import TARSAgent
from core.memory import MemoryStore
from core.voice_listener import VoiceListener
from core.voice_speaker import VoiceSpeaker
from tools.browser_automation import get_browser_session_status


class TestPriority4To6Autonomy(unittest.TestCase):
    def test_01_autonomous_coding_debug_replan_reruns_verification_tests_in_temp_git_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            proj = tmp_path / "pkg"
            (proj / "tests").mkdir(parents=True, exist_ok=True)

            (proj / "pricing.py").write_text(
                "def subtotal(price: float, qty: int) -> float:\n"
                "    return float(int(price * qty))\n",
                encoding="utf-8",
            )
            (proj / "invoice.py").write_text(
                "from pricing import subtotal\n\n"
                "def total(price: float, qty: int, tax: float = 0.0) -> float:\n"
                "    return round(subtotal(price, qty), 2)\n",
                encoding="utf-8",
            )
            (proj / "tests" / "test_billing.py").write_text(
                "import unittest\n"
                "from invoice import total\n\n"
                "class TestBilling(unittest.TestCase):\n"
                "    def test_total(self):\n"
                "        self.assertAlmostEqual(total(2.5, 3, tax=10.0), 8.25, places=2)\n",
                encoding="utf-8",
            )

            subprocess.run(["git", "init"], cwd=str(proj), capture_output=True, check=True)
            subprocess.run(["git", "config", "user.email", "ci@example.com"], cwd=str(proj), capture_output=True, check=True)
            subprocess.run(["git", "config", "user.name", "CI"], cwd=str(proj), capture_output=True, check=True)
            subprocess.run(["git", "add", "."], cwd=str(proj), capture_output=True, check=True)
            subprocess.run(["git", "commit", "-m", "baseline"], cwd=str(proj), capture_output=True, check=True)

            mem = MemoryStore(db_path=str(tmp_path / "memory.db"))
            try:
                with patch("core.brain.MemoryStore", return_value=mem):
                    agent = TARSAgent()
                agent.confirmation_callback = lambda _t, _a: True

                test_cmd = f"Set-Location '{proj}'; & '{sys.executable}' -m unittest discover -s tests -v"
                initial_plan = json.dumps({
                    "objective": "Fix billing module failure",
                    "needs_clarification": False,
                    "steps": [
                        {"description": "Read pricing", "tool": "read_file", "args": {"path": str(proj / "pricing.py")}},
                        {
                            "description": "Fix pricing subtotal truncation",
                            "tool": "write_or_append_file",
                            "args": {
                                "path": str(proj / "pricing.py"),
                                "content": "def subtotal(price: float, qty: int) -> float:\n    return float(price * qty)\n",
                                "append": False,
                            },
                            "verify_check": f"path:{proj / 'pricing.py'}",
                        },
                        {"description": "Run tests", "tool": "run_powershell", "args": {"command": test_cmd}},
                    ],
                })
                replan = json.dumps({
                    "objective": "Apply tax fix and re-run same test command",
                    "needs_clarification": False,
                    "steps": [
                        {
                            "description": "Fix invoice tax",
                            "tool": "write_or_append_file",
                            "args": {
                                "path": str(proj / "invoice.py"),
                                "content": (
                                    "from pricing import subtotal\n\n"
                                    "def total(price: float, qty: int, tax: float = 0.0) -> float:\n"
                                    "    return round(subtotal(price, qty) * (1.0 + tax / 100.0), 2)\n"
                                ),
                                "append": False,
                            },
                            "verify_check": f"path:{proj / 'invoice.py'}",
                        },
                        {"description": "Re-run unit tests", "tool": "run_powershell", "args": {"command": test_cmd}},
                    ],
                })

                fake_llm = MagicMock()
                fake_llm.provider = "bedrock"
                fake_llm.model = "anthropic.claude-opus-4-5"
                fake_llm.available.return_value = True
                fake_llm.run_tool_agent_loop.side_effect = [
                    {"success": True, "response": initial_plan, "steps": [], "no_tool_calls": True},
                    {"success": True, "response": replan, "steps": [], "no_tool_calls": True},
                ]
                agent.orchestrator.llm = fake_llm

                result = agent.orchestrator.plan_and_execute_task(
                    f"Fix failing tests in {proj}",
                    verify_each_step=True,
                    replan_on_failure=True,
                )

                self.assertTrue(result["success"], result)
                self.assertTrue(result.get("adapted"))
                retest_steps = [s for s in result["steps"] if s.get("tool") == "run_powershell"]
                self.assertEqual(len(retest_steps), 2)
                self.assertFalse(retest_steps[0]["result"]["success"])
                self.assertEqual(retest_steps[0]["result"]["exit_code"], 1)
                self.assertTrue(retest_steps[1]["result"]["success"])
                self.assertEqual(retest_steps[1]["result"]["exit_code"], 0)
            finally:
                mem.close()

    def test_02_voice_and_browser_readiness_diagnostics_contracts(self):
        listener_hc = VoiceListener().health_check()
        for key in ("recognizer_ready", "microphone_ready", "stt_engine", "wake_word_engine", "porcupine_active"):
            self.assertIn(key, listener_hc)

        speaker_hc = VoiceSpeaker().health_check()
        for key in ("tts_engine", "voice_name", "fast_voice", "pygame_ready", "sapi_available"):
            self.assertIn(key, speaker_hc)

        browser_status = get_browser_session_status()
        for key in ("connected", "mode", "brave_executable", "open_tabs"):
            self.assertIn(key, browser_status)

    def test_03_concurrent_sqlite_wal_soak_and_integrity_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            mem = MemoryStore(db_path=str(Path(tmp) / "soak.db"))
            errors = []
            try:
                def worker(wid: int) -> None:
                    for i in range(25):
                        try:
                            tid = f"t-{wid}-{i}"
                            mem.add_message("user", f"msg-{wid}-{i}")
                            mem.set_user_preference(f"k-{wid}", {"v": i})
                            mem.save_task_checkpoint(tid, {"task_id": tid, "request": "r", "objective": "o", "steps": []}, status="in_progress")
                            mem.finish_task_checkpoint(tid, {"task_id": tid, "request": "r", "objective": "o", "steps": []}, status="completed")
                        except Exception as exc:
                            errors.append(str(exc))

                with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                    futs = [pool.submit(worker, w) for w in range(4)]
                    for f in futs:
                        f.result()

                self.assertEqual(errors, [])
                self.assertEqual(mem._conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
                self.assertEqual(mem.get_interrupted_tasks(), [])
                self.assertEqual(mem._conn.execute("SELECT COUNT(*) FROM conversation_history").fetchone()[0], 100)
            finally:
                mem.close()


if __name__ == "__main__":
    unittest.main()
