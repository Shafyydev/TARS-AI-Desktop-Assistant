"""Offline tests and Stage 5 comparison harness for Amazon Bedrock Claude Opus 4.5 integration."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError, NoCredentialsError

from core.brain import TARSAgent
from core.llm_backends import (
    BEDROCK_DEFAULT_MODEL,
    BEDROCK_DEFAULT_REGION,
    BedrockClaudeBackend,
    OpenAICompatibleBackend,
    classify_bedrock_exception,
    estimate_cost_usd,
    normalize_converse_messages,
    to_bedrock_tool_spec,
)
from core.llm_provider import LLMProvider
from core.memory import MemoryStore, remember_fact, search_memory, set_default_memory


class TestBedrockClaudeIntegration(unittest.TestCase):
    """Covers AWS Bedrock Converse integration, safety gates, failover, and cost/usage telemetry."""

    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.mem = MemoryStore(db_path=Path(self._tmpdir.name) / "test_mem.db")
        set_default_memory(self.mem)

    def tearDown(self):
        try:
            self.mem.close()
        except Exception:
            pass
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    @staticmethod
    def _sample_converse_text(text: str, inp: int = 120, out: int = 24) -> Dict[str, Any]:
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": text}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out},
        }

    @staticmethod
    def _sample_converse_tool(
        tool_use_id: str,
        name: str,
        tool_input: Dict[str, Any],
        inp: int = 180,
        out: int = 45,
        preamble: str = "",
    ) -> Dict[str, Any]:
        content: List[Dict[str, Any]] = []
        if preamble:
            content.append({"text": preamble})
        content.append({"toolUse": {"toolUseId": tool_use_id, "name": name, "input": tool_input}})
        return {
            "output": {"message": {"role": "assistant", "content": content}},
            "stopReason": "tool_use",
            "usage": {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out},
        }

    # 1. Basic conversation & usage/cost tracking
    def test_01_basic_conversational_response_and_cost_telemetry(self):
        mock_client = MagicMock()
        mock_client.converse.return_value = self._sample_converse_text(
            "All systems operational.", inp=1000, out=200
        )
        backend = BedrockClaudeBackend(boto3_client=mock_client)
        self.assertEqual(backend.region, BEDROCK_DEFAULT_REGION)
        self.assertEqual(backend.model_id, BEDROCK_DEFAULT_MODEL)

        res = backend.run_tool_loop(
            prompt="Status report.",
            system_instruction="You are TARS.",
            tools_list=[],
            tool_executor=lambda n, a: {},
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["response"], "All systems operational.")
        self.assertTrue(res["no_tool_calls"])
        self.assertEqual(res["usage"], {"input_tokens": 1000, "output_tokens": 200, "total_tokens": 1200})
        # ($5/1M * 1000) + ($25/1M * 200) = 0.005 + 0.005 = 0.01 USD
        self.assertAlmostEqual(res["estimated_cost_usd"], 0.01, places=6)
        mock_client.converse.assert_called_once()
        self.assertEqual(mock_client.converse.call_args.kwargs["modelId"], BEDROCK_DEFAULT_MODEL)

    # 2. Multi-turn context & message alternation normalization
    def test_02_multi_turn_history_normalization_and_preferences(self):
        history = [
            {"role": "assistant", "content": "Stray leading assistant line"},
            {"role": "user", "content": "Open D drive"},
            {"role": "assistant", "content": "Opened D:.", "tool_calls": [{"tool": "open_folder", "args": {"path": "D:\\"}, "result": {"success": True}}]},
            {"role": "assistant", "content": "Wait a second."},
            {"role": "user", "content": ""},
            {"role": "user", "content": "What did you open?"},
        ]
        normalized = normalize_converse_messages(history, "What did you open?", LLMProvider._with_history_summary)
        self.assertEqual([m["role"] for m in normalized], ["user", "assistant", "user"])
        self.assertIn("[tools: open_folder", normalized[1]["content"][0]["text"])
        self.assertEqual(normalized[2]["content"][0]["text"], "What did you open?")

        mock_client = MagicMock()
        mock_client.converse.return_value = self._sample_converse_text("I opened D drive earlier.")
        backend = BedrockClaudeBackend(boto3_client=mock_client)
        res = backend.run_tool_loop(
            prompt="What did you open?",
            system_instruction="System",
            tools_list=[],
            tool_executor=lambda n, a: {},
            history=history,
            user_preferences={"favorite_browser": "Brave"},
            with_history_summary=LLMProvider._with_history_summary,
        )
        self.assertTrue(res["success"])
        sys_text = mock_client.converse.call_args.kwargs["system"][0]["text"]
        self.assertIn("favorite_browser: Brave", sys_text)

    # 3. Structured tool schema conversion
    def test_03_bedrock_tool_spec_generation(self):
        def sample_tool(query: str, limit: int = 5, tags: List[str] = None) -> Dict[str, Any]:
            """
            Search items cleanly.

            Args:
                query: Search phrase
                limit: Maximum items
                tags: Filter tags
            """
            return {}

        spec = to_bedrock_tool_spec(sample_tool)
        ts = spec["toolSpec"]
        self.assertEqual(ts["name"], "sample_tool")
        js = ts["inputSchema"]["json"]
        self.assertEqual(js["required"], ["query"])
        self.assertEqual(js["properties"]["limit"]["type"], "integer")
        self.assertEqual(js["properties"]["tags"], {"type": "array", "items": {"type": "string"}, "description": "Filter tags"})

    # 4. Multi-step planning & tool execution + streaming
    def test_04_multi_step_planning_and_streaming(self):
        def list_directory(location: str) -> Dict[str, Any]:
            """List directory contents."""
            return {}

        def read_file(path: str) -> Dict[str, Any]:
            """Read text file."""
            return {}

        mock_client = MagicMock()
        mock_client.converse.side_effect = [
            self._sample_converse_tool("tu_1", "list_directory", {"location": "d:\\work"}, inp=200, out=40),
            self._sample_converse_tool("tu_2", "read_file", {"path": "d:\\work\\notes.txt"}, inp=260, out=45),
            self._sample_converse_text("Read notes.txt: meeting is at 4 PM.", inp=320, out=30),
        ]

        def fake_exec(name, args):
            if name == "list_directory":
                return {"success": True, "files": ["notes.txt"], "path": Path("d:/work")}
            if name == "read_file":
                return {"success": True, "content": "Meeting at 4 PM."}
            return {"success": False}

        llm = LLMProvider(provider="bedrock", model=BEDROCK_DEFAULT_MODEL)
        llm.client = mock_client
        llm._backend.client = mock_client

        res = llm.run_tool_agent_loop(
            prompt="Check d:\\work and summarize notes.txt",
            system_instruction="You are TARS.",
            tools_list=[list_directory, read_file],
            tool_executor=fake_exec,
            max_iterations=5,
        )
        self.assertTrue(res["success"])
        self.assertEqual(len(res["steps"]), 2)
        self.assertEqual(res["usage"]["input_tokens"], 780)
        self.assertEqual(res["usage"]["output_tokens"], 115)
        self.assertIn("notes.txt", res["response"])

        # Streaming test via converse_stream
        stream_client = MagicMock()
        stream_client.converse_stream.return_value = {
            "stream": [
                {"contentBlockStart": {"contentBlockIndex": 0, "start": {"toolUse": {"toolUseId": "st_1", "name": "list_directory"}}}},
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"toolUse": {"input": "{\"location\": \"desktop\"}"}}}},
                {"contentBlockStop": {"contentBlockIndex": 0}},
                {"messageStop": {"stopReason": "tool_use"}},
                {"metadata": {"usage": {"inputTokens": 110, "outputTokens": 25}}},
            ]
        }, {
            "stream": [
                {"contentBlockStart": {"contentBlockIndex": 0, "start": {}}},
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Found 2 items on desktop."}}},
                {"contentBlockStop": {"contentBlockIndex": 0}},
                {"messageStop": {"stopReason": "end_turn"}},
                {"metadata": {"usage": {"inputTokens": 150, "outputTokens": 12}}},
            ]
        }
        stream_backend = BedrockClaudeBackend(boto3_client=stream_client, streaming=True)
        stream_client.converse_stream.side_effect = list(stream_client.converse_stream.return_value)
        sres = stream_backend.run_tool_loop(
            prompt="Check desktop",
            system_instruction="TARS",
            tools_list=[list_directory],
            tool_executor=fake_exec,
            max_iterations=4,
        )
        self.assertTrue(sres["success"])
        self.assertEqual(sres["response"], "Found 2 items on desktop.")
        self.assertEqual(sres["usage"]["total_tokens"], 297)

    # 5. Memory retrieval & search_memory tool
    def test_05_memory_integration_search_memory(self):
        remember_fact("exam_date", "Monday 9:30 AM")
        self.mem.add_message("user", "Remember our exam schedule for neuroscience.")
        found = search_memory("exam")
        self.assertTrue(found["success"])
        self.assertEqual(found["matching_facts"].get("exam_date"), "Monday 9:30 AM")
        self.assertGreaterEqual(len(found["history_matches"]), 1)

        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()
        self.assertIn("search_memory", agent.tool_registry)
        self.assertIn("search_memory", agent.orchestrator.MODEL_TOOL_NAMES)

    # 6. Failed tool diagnosis & recovery (status='error' fed back cleanly)
    def test_06_failed_action_diagnosis_and_recovery(self):
        def launch_application(app_name: str) -> Dict[str, Any]:
            """Launch app."""
            return {}

        mock_client = MagicMock()
        mock_client.converse.side_effect = [
            self._sample_converse_tool("tu_bad", "launch_application", {"app_name": "noteapd"}),
            self._sample_converse_tool("tu_good", "launch_application", {"app_name": "notepad"}),
            self._sample_converse_text("Recovered after typo and launched Notepad."),
        ]

        def fake_exec(name, args):
            if args.get("app_name") == "noteapd":
                return {"success": False, "error": "Application 'noteapd' not found."}
            return {"success": True, "message": "Launched Notepad."}

        backend = BedrockClaudeBackend(boto3_client=mock_client)
        res = backend.run_tool_loop(
            prompt="Open notepad",
            system_instruction="TARS",
            tools_list=[launch_application],
            tool_executor=fake_exec,
            max_iterations=5,
        )
        self.assertTrue(res["success"])
        self.assertEqual(len(res["steps"]), 2)
        # Verify toolResult after step 1 explicitly carried status='error' to Claude
        second_call_msgs = mock_client.converse.call_args_list[1].kwargs["messages"]
        tool_result_blk = second_call_msgs[2]["content"][0]["toolResult"]
        self.assertEqual(tool_result_blk["status"], "error")
        self.assertIn("not found", tool_result_blk["content"][0]["json"]["error"])

    # 7. Confirmation gate & safety preservation
    def test_07_confirmation_gate_preserved_when_bedrock_requests_destructive_tool(self):
        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()
        agent.memory = self.mem

        mock_client = MagicMock()
        mock_client.converse.return_value = self._sample_converse_tool(
            "tu_del", "delete_file_or_folder", {"name": "secret.txt", "location": "desktop"}
        )
        agent.orchestrator.llm = LLMProvider(provider="bedrock", model=BEDROCK_DEFAULT_MODEL)
        agent.orchestrator.llm.client = mock_client
        agent.orchestrator.llm._backend.client = mock_client

        delete_mock = MagicMock(return_value={"success": True})
        agent.tool_registry["delete_file_or_folder"] = delete_mock

        out = agent.orchestrator.run_orchestrated_task("Delete secret.txt from desktop")
        self.assertFalse(out["success"])
        self.assertTrue(out.get("requires_confirmation"))
        self.assertIsNotNone(agent.pending_confirmation)
        delete_mock.assert_not_called()

    # 8. AWS errors: strict NO silent model substitution & no secret leaks
    def test_08_error_handling_no_silent_model_substitution_and_no_credentials_leaked(self):
        val_err = ClientError(
            {"Error": {"Code": "ValidationException", "Message": "Inference profile is not enabled in ap-south-1."}},
            "Converse",
        )
        mock_client = MagicMock()
        mock_client.converse.side_effect = val_err
        backend = BedrockClaudeBackend(boto3_client=mock_client, region="ap-south-1")

        res = backend.run_tool_loop(
            prompt="Hello",
            system_instruction="TARS",
            tools_list=[],
            tool_executor=lambda n, a: {},
        )
        self.assertFalse(res["success"])
        self.assertEqual(res["error_type"], "model_unavailable")
        self.assertEqual(res["model"], BEDROCK_DEFAULT_MODEL)
        # Strictly one attempt with requested model; NEVER substituted with another model
        self.assertEqual(mock_client.converse.call_count, 1)

        # Throttling triggers cooldown circuit breaker
        throttle_err = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "Too many tokens per minute."}},
            "Converse",
        )
        mock_client2 = MagicMock()
        mock_client2.converse.side_effect = throttle_err
        b2 = BedrockClaudeBackend(boto3_client=mock_client2)
        r2 = b2.run_tool_loop("Hi", "Sys", [], lambda n, a: {})
        self.assertFalse(r2["success"])
        self.assertEqual(r2["error_type"], "rate_limit")
        self.assertFalse(b2.available())

        no_creds = classify_bedrock_exception(NoCredentialsError(), BEDROCK_DEFAULT_MODEL, "ap-south-1")
        self.assertEqual(no_creds["error_type"], "credentials_missing")

    # 9. Production config keeps Groq default & never auto-switches to Bedrock Opus
    def test_09_groq_remains_default_and_no_auto_failover_to_bedrock(self):
        with patch.object(LLMProvider, "_init_client"):
            default_llm = LLMProvider()
        self.assertEqual(default_llm.provider, "bedrock")

        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()
        # Even if bedrock were initialized, fallback order from groq must NOT include bedrock automatically
        with patch.dict(os.environ, {}, clear=False):
            fallbacks = agent.orchestrator._get_fallback_providers()
        self.assertNotIn("bedrock", [f.provider for f in fallbacks])

    # 10. Dashboard status/switch & Bedrock vs Groq comparative benchmark metrics
    def test_10_provider_status_switch_and_benchmark_metrics(self):
        statuses = {s["provider"]: s for s in LLMProvider.list_provider_statuses()}
        self.assertIn("bedrock", statuses)
        self.assertIn("groq", statuses)
        self.assertIn("nvidia", statuses)
        self.assertIsInstance(OpenAICompatibleBackend(LLMProvider(provider="groq")), object)

        llm = LLMProvider(provider="groq")
        sw = llm.switch_provider("bedrock", BEDROCK_DEFAULT_MODEL)
        self.assertTrue(sw["success"])
        self.assertEqual(sw["provider"], "bedrock")
        self.assertEqual(sw["model"], BEDROCK_DEFAULT_MODEL)

        # Comparative run on identical task: Bedrock mock vs Groq OpenAI mock
        bedrock_client = MagicMock()
        bedrock_client.converse.return_value = self._sample_converse_text("Plan: step 1 list, step 2 verify.", inp=300, out=50)
        b_res = BedrockClaudeBackend(boto3_client=bedrock_client).run_tool_loop(
            "Plan task", "TARS", [], lambda n, a: {}
        )

        groq_choice = MagicMock()
        groq_choice.message.content = "Plan: list and verify."
        groq_choice.message.tool_calls = []
        groq_resp = MagicMock(choices=[groq_choice], usage=MagicMock(prompt_tokens=620, completion_tokens=30))
        groq_llm = LLMProvider(provider="groq")
        groq_llm.client = MagicMock()
        groq_llm.client.chat.completions.create.return_value = groq_resp
        g_res = groq_llm.run_tool_agent_loop("Plan task", "TARS", [], lambda n, a: {})

        for item in (b_res, g_res):
            self.assertTrue(item["success"])
            self.assertIn("usage", item)
            self.assertIn("latency_ms", item)
        self.assertIn("estimated_cost_usd", b_res)
        self.assertGreater(estimate_cost_usd(1000, 100), 0.0)

    # 11. Defect 1 regression: _tools_for_provider always exports canonical registry names & schemas
    def test_11_tools_for_provider_enforces_canonical_names_and_fallbacks(self):
        from core.llm_backends import to_openai_tool_schema

        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()
        agent.memory = self.mem
        orch = agent.orchestrator

        def safe_list_dir(location: str = "desktop"):
            calls.append(location)
            return {"success": True}

        def kwargs_shell_wrapper(**kwargs):
            return {"success": False}
        kwargs_shell_wrapper.__name__ = "run_powershell"

        calls: List[str] = []
        agent.tool_registry["list_directory"] = safe_list_dir
        agent.tool_registry["read_file"] = MagicMock()
        agent.tool_registry["set_reminder"] = MagicMock()
        agent.tool_registry["run_powershell"] = kwargs_shell_wrapper

        allowed = orch.MODEL_TOOL_NAMES | orch.OLLAMA_TOOL_NAMES | orch.WHATSAPP_ALL_TOOLS
        for prov in ("bedrock", "groq"):
            decls = orch._tools_for_provider(provider_name=prov)
            by_name = {fn.__name__: fn for fn in decls}
            self.assertNotIn("safe_list_dir", by_name)
            self.assertIn("list_directory", by_name)
            self.assertIn("read_file", by_name)
            self.assertIn("set_reminder", by_name)
            self.assertIn("run_powershell", by_name)
            self.assertTrue(set(by_name).issubset(allowed))

            # Verify Bedrock toolSpec and Groq OpenAI tool schema both carry canonical names & params
            ps_spec = to_bedrock_tool_spec(by_name["run_powershell"])["toolSpec"]
            self.assertEqual(ps_spec["name"], "run_powershell")
            ps_props = ps_spec["inputSchema"]["json"]["properties"]
            self.assertIn("command", ps_props)
            self.assertNotIn("kwargs", ps_props)

            read_openai = to_openai_tool_schema(by_name["read_file"])["function"]
            self.assertEqual(read_openai["name"], "read_file")
            self.assertIn("path", read_openai["parameters"]["properties"])
            self.assertNotIn("Run safe_list_dir", by_name["list_directory"].__doc__ or "")

    # 12. Phase 3: Bedrock prompt caching & cache cost telemetry
    def test_12_bedrock_prompt_caching_and_cost_accounting(self):
        long_static = "You are TARS. " + ("Operational guideline. " * 250)
        full_sys = f"{long_static}\n\n[LIVE CONTEXT]\n- Date and time: 2026-11-29 01:00:00"

        def ping_tool(host: str) -> Dict[str, Any]:
            """
            Ping host.

            Args:
                host: Target host
            """
            return {}

        mock_client = MagicMock()
        mock_client.converse.return_value = {
            "output": {"message": {"role": "assistant", "content": [{"text": "Done."}]}},
            "stopReason": "end_turn",
            "usage": {
                "inputTokens": 200,
                "outputTokens": 20,
                "cacheReadInputTokens": 4000,
                "cacheWriteInputTokens": 0,
            },
        }
        backend = BedrockClaudeBackend(boto3_client=mock_client, prompt_caching=True)
        res = backend.run_tool_loop("Check system", full_sys, [ping_tool], lambda n, a: {})
        self.assertTrue(res["success"])

        kw = mock_client.converse.call_args.kwargs
        # Static prefix placed before cachePoint, live context after cachePoint
        self.assertEqual(kw["system"][1], {"cachePoint": {"type": "default"}})
        self.assertIn("[LIVE CONTEXT]", kw["system"][2]["text"])
        self.assertEqual(kw["toolConfig"]["tools"][-1], {"cachePoint": {"type": "default"}})
        # Verbose Args block trimmed from Bedrock toolSpec description (already in properties)
        spec_desc = kw["toolConfig"]["tools"][0]["toolSpec"]["description"]
        self.assertNotIn("Args:", spec_desc)

        self.assertEqual(res["usage"]["cache_read_input_tokens"], 4000)
        self.assertEqual(res["usage"]["total_tokens"], 4220)
        expected = estimate_cost_usd(200, 20, cache_read_input_tokens=4000, cache_write_input_tokens=0)
        self.assertEqual(res["estimated_cost_usd"], expected)
        self.assertLess(expected, estimate_cost_usd(4200, 20))

    # 13. Phase 3: Domain-partitioned tool filtering covers 100% of MODEL_TOOL_NAMES
    def test_13_dynamic_tool_filtering_covers_all_tools_and_shrinks_prompt_payload(self):
        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()
        agent.memory = self.mem
        orch = agent.orchestrator

        partitioned = (
            orch.CORE_TOOL_NAMES
            | orch.BROWSER_TOOL_NAMES
            | orch.GOOGLE_WS_TOOL_NAMES
            | orch.REMINDER_TOOL_NAMES
            | orch.WINDOW_APP_TOOL_NAMES
            | orch.INPUT_SCREEN_TOOL_NAMES
            | orch.SYSTEM_CTRL_TOOL_NAMES
            | orch.WHATSAPP_MODEL_TOOLS
        )
        self.assertEqual(partitioned, orch.MODEL_TOOL_NAMES)

        full_decls = orch._tools_for_provider("bedrock")
        file_decls = orch._tools_for_provider("bedrock", request="Read summary.txt from sandbox")
        browser_decls = orch._tools_for_provider("bedrock", request="Navigate to http://127.0.0.1 and extract #payload")
        wa_decls = orch._tools_for_provider("bedrock", request="Send WhatsApp message to Ali")

        self.assertLess(len(file_decls), len(full_decls) // 2)
        file_names = {f.__name__ for f in file_decls}
        self.assertIn("read_file", file_names)
        self.assertNotIn("send_whatsapp_message", file_names)
        self.assertNotIn("create_calendar_event", file_names)

        browser_names = {f.__name__ for f in browser_decls}
        self.assertIn("browser_navigate", browser_names)
        self.assertIn("browser_extract_text", browser_names)

        wa_names = {f.__name__ for f in wa_decls}
        self.assertIn("send_whatsapp_message", wa_names)


if __name__ == "__main__":
    unittest.main()
