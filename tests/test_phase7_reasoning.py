"""Unit tests for Phase 7 autonomous reasoning, structured planning, TaskState lifecycle, and ambiguity handling."""
from __future__ import annotations

import json
import unittest
from unittest.mock import MagicMock, patch

from core.orchestrator import TaskOrchestrator
from core.planner import assess_request_ambiguity, parse_task_plan
from core.task_state import TaskState


class TestPhase7ReasoningAndPlanning(unittest.TestCase):
    def test_01_ambiguity_gate_clarifies_missing_targets_without_blocking_concrete_requests(self):
        # Empty context: ambiguous pronouns must ask for clarification
        amb_del = assess_request_ambiguity("delete that file", context={})
        self.assertIsNotNone(amb_del)
        self.assertTrue(amb_del["needs_clarification"])

        amb_read = assess_request_ambiguity("read the first file", context={})
        self.assertIsNotNone(amb_read)
        self.assertEqual(amb_read["reason"], "missing_file_context")

        amb_msg = assess_request_ambiguity("send it", context={}, wa_state=None)
        self.assertIsNotNone(amb_msg)
        self.assertEqual(amb_msg["reason"], "missing_recipient_or_body")

        # When directory context exists, follow-up is NOT flagged ambiguous
        ok_read = assess_request_ambiguity(
            "read the first file",
            context={"last_directory": "D:\\codehub", "last_files": ["notes.txt"]},
        )
        self.assertIsNone(ok_read)

        # Concrete instructions bypass ambiguity gate cleanly
        self.assertIsNone(assess_request_ambiguity("create folder reports on desktop", context={}))
        self.assertIsNone(assess_request_ambiguity("check CPU and RAM usage", context={}))

    def test_02_parse_task_plan_filters_unknown_tools_and_preserves_verify_checks(self):
        raw = """```json
        {
          "objective": "Create notes folder and verify",
          "needs_clarification": false,
          "steps": [
            {
              "description": "Create folder notes",
              "tool": "create_file_or_folder",
              "args": {"item_type": "folder", "name": "notes", "location": "desktop"},
              "verify_check": "path:notes"
            },
            {
              "description": "Bogus hallucinated tool",
              "tool": "hack_mainframe",
              "args": {}
            }
          ]
        }
        ```"""
        plan = parse_task_plan(raw, "Create notes", allowed_tools={"create_file_or_folder", "verify_action"})
        self.assertTrue(plan["structured"])
        self.assertEqual(plan["objective"], "Create notes folder and verify")
        self.assertEqual(len(plan["steps"]), 1)
        self.assertEqual(plan["steps"][0]["tool"], "create_file_or_folder")
        self.assertEqual(plan["steps"][0]["verify_check"], "path:notes")
        self.assertEqual(plan["rejected_tools"], ["hack_mainframe"])

    def test_03_task_state_from_plan_and_run_orchestrated_task_populates_history(self):
        ts = TaskState.from_plan(
            request="Check status",
            objective="Inspect system status",
            steps_spec=[{"description": "Telemetry", "tool": "get_system_telemetry", "args": {}, "verify_check": None}],
            plan_source="structured_plan",
        )
        self.assertEqual(len(ts.steps), 1)
        self.assertEqual(ts.steps[0].tool, "get_system_telemetry")
        self.assertEqual(ts.to_dict()["plan_source"], "structured_plan")

        fake_agent = MagicMock()
        fake_agent.system_prompt = "You are TARS."
        fake_agent.whatsapp_state = None
        fake_agent.tool_registry = {"get_system_telemetry": lambda: {"cpu": 10}}
        fake_agent.execute_tool.return_value = {"success": True, "cpu": 10}
        fake_agent.memory = MagicMock()
        fake_agent.memory.get_recent_messages.return_value = []
        fake_agent.memory.get_all_preferences.return_value = {}

        fake_llm = MagicMock()
        fake_llm.provider = "bedrock"
        fake_llm.available.return_value = True
        fake_llm.supports_vision.return_value = True
        fake_llm.run_tool_agent_loop.return_value = {
            "success": True,
            "response": "CPU is at 10%.",
            "steps": [{"tool": "get_system_telemetry", "args": {}, "result": {"success": True, "cpu": 10}}],
        }

        with patch("core.orchestrator.LLMProvider", return_value=fake_llm):
            orch = TaskOrchestrator(fake_agent)
            orch.llm = fake_llm

        # Ambiguous command halts cleanly before LLM call and records TaskState
        amb_out = orch.run_orchestrated_task("delete that file")
        self.assertFalse(amb_out["success"])
        self.assertTrue(amb_out["needs_clarification"])
        fake_llm.run_tool_agent_loop.assert_not_called()
        self.assertIsNotNone(orch.current_task)
        self.assertTrue(orch.current_task.clarification_needed)

        # Concrete command populates current_task + task_history cleanly
        ok_out = orch.run_orchestrated_task("Check CPU load right now")
        self.assertTrue(ok_out["success"])
        self.assertEqual(len(orch.task_history), 2)
        self.assertEqual(orch.current_task.steps[0].status, "done")
        self.assertEqual(orch.current_task.plan_source, "llm:bedrock")
        self.assertTrue(orch.current_task.verified)

    def test_04_plan_and_execute_task_runs_steps_verifies_and_respects_confirmation(self):
        fake_agent = MagicMock()
        fake_agent.system_prompt = "You are TARS."
        fake_agent.whatsapp_state = None
        fake_agent.memory = MagicMock()
        fake_agent.memory.get_recent_messages.return_value = []
        fake_agent.memory.get_all_preferences.return_value = {}

        executed = []

        def _exec_tool(name, args):
            executed.append((name, dict(args)))
            if name == "verify_action":
                return {"success": True, "verified": True, "message": "Verified."}
            if name == "delete_file_or_folder":
                return {"success": False, "requires_confirmation": True, "error": "Confirmation required."}
            return {"success": True, "message": f"{name} ok"}

        fake_agent.execute_tool.side_effect = _exec_tool
        fake_agent.tool_registry = {
            "navigate_to_path": lambda target_path="", open_in_explorer=True: {},
            "list_directory": lambda location="": {},
            "delete_file_or_folder": lambda name="", location="": {},
            "verify_action": lambda check="", expected="": {},
        }

        fake_llm = MagicMock()
        fake_llm.provider = "bedrock"
        fake_llm.available.return_value = True
        fake_llm.run_tool_agent_loop.return_value = {
            "success": True,
            "response": json.dumps({
                "objective": "Open desktop and verify path",
                "needs_clarification": False,
                "steps": [
                    {
                        "description": "Navigate desktop",
                        "tool": "navigate_to_path",
                        "args": {"target_path": "desktop"},
                        "verify_check": "path:desktop",
                    },
                    {
                        "description": "List desktop files",
                        "tool": "list_directory",
                        "args": {"location": "desktop"},
                        "verify_check": "",
                    },
                ],
            }),
            "steps": [],
            "no_tool_calls": True,
        }

        with patch("core.orchestrator.LLMProvider", return_value=fake_llm):
            orch = TaskOrchestrator(fake_agent)
            orch.llm = fake_llm

        res = orch.plan_and_execute_task("Open desktop and list files", verify_each_step=True)
        self.assertTrue(res["success"])
        self.assertEqual([c[0] for c in executed], ["navigate_to_path", "verify_action", "list_directory"])
        self.assertEqual(len(res["task_state"]["completed"]), 2)

        # Confirmation-gated plan step halts cleanly without running subsequent steps
        executed.clear()
        fake_llm.run_tool_agent_loop.return_value = {
            "success": True,
            "response": json.dumps({
                "objective": "Delete old file then list",
                "needs_clarification": False,
                "steps": [
                    {"description": "Delete temp", "tool": "delete_file_or_folder", "args": {"name": "a.txt", "location": "desktop"}},
                    {"description": "List desktop", "tool": "list_directory", "args": {"location": "desktop"}},
                ],
            }),
            "steps": [],
            "no_tool_calls": True,
        }
        conf_res = orch.plan_and_execute_task("Delete a.txt on desktop then list desktop")
        self.assertFalse(conf_res["success"])
        self.assertTrue(conf_res["requires_confirmation"])
        self.assertEqual([c[0] for c in executed], ["delete_file_or_folder"])


if __name__ == "__main__":
    unittest.main()
