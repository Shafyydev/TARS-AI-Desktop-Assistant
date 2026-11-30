"""Unit tests verifying settings.yaml consumers, Bedrock tier pricing, and shell safety cleanup."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from core.config_loader import get_execution_settings, get_llm_settings, get_voice_settings


class TestConfigWiringAndTechDebt(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    def test_01_config_loader_reads_execution_voice_and_llm_blocks(self):
        cfg = self.tmp / "settings.yaml"
        cfg.write_text(
            "llm:\n"
            "  provider: groq\n"
            "  fallback_providers: [nvidia]\n"
            "  fallback_models: [meta/llama-3.3-70b-instruct]\n"
            "voice:\n"
            "  tts_engine: sapi\n"
            "execution:\n"
            "  powershell_timeout_seconds: 17\n"
            "  auto_focus_window: false\n"
            "  enable_browser_headless: true\n"
            "  safety_strict_mode: false\n",
            encoding="utf-8",
        )
        llm_cfg = get_llm_settings(cfg)
        exec_cfg = get_execution_settings(cfg)
        voice_cfg = get_voice_settings(cfg)

        self.assertEqual(llm_cfg["fallback_models"], ["meta/llama-3.3-70b-instruct"])
        self.assertEqual(exec_cfg["powershell_timeout_seconds"], 17)
        self.assertFalse(exec_cfg["auto_focus_window"])
        self.assertTrue(exec_cfg["enable_browser_headless"])
        self.assertFalse(exec_cfg["safety_strict_mode"])
        self.assertEqual(voice_cfg["tts_engine"], "sapi")

    def test_02_orchestrator_wires_fallback_models_from_settings(self):
        from core.llm_provider import LLMProvider as RealLLMProvider
        from core.orchestrator import TaskOrchestrator

        captured = []

        class _FakeLLM(RealLLMProvider):
            def __init__(self, provider=None, model=None):
                self.provider = provider or "groq"
                self.model = model
                if provider is not None:
                    captured.append((provider, model))

            def available(self):
                return True

        fake_agent = MagicMock()
        orch = TaskOrchestrator(fake_agent)
        orch.llm = _FakeLLM(provider=None, model=None)
        orch.llm.provider = "groq"

        with patch.dict(os.environ, {"TARS_DISABLE_PROVIDER_FAILOVER": "0"}, clear=False), patch(
            "core.config_loader.get_llm_settings",
            return_value={"routing": {"fallback_policy": "configured"}},
        ), patch(
            "core.llm_provider._load_llm_settings",
            return_value={
                "provider": "groq",
                "fallback_providers": ["nvidia"],
                "fallback_models": ["nvidia/nemotron-3.5-lightning-30b-a3b"],
            },
        ), patch("core.orchestrator.LLMProvider", new=_FakeLLM):
            cands = orch._get_fallback_providers()

        self.assertEqual(len(cands), 1)
        self.assertEqual(captured, [("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b")])

    def test_03_bedrock_tier_pricing_distinguishes_opus_sonnet_haiku(self):
        from core.llm_provider import LLMProvider

        cfg_opus = {
            "model_id": "global.anthropic.claude-opus-4-5-20251101-v1:0",
            "cost_per_1m_input_usd": 5.0,
            "cost_per_1m_output_usd": 25.0,
        }
        with patch(
            "core.llm_provider._load_llm_settings",
            return_value={"provider": "bedrock", "bedrock": cfg_opus},
        ):
            sonnet = LLMProvider(provider="bedrock", model="global.anthropic.claude-sonnet-4-5-20250929-v1:0")
            haiku = LLMProvider(provider="bedrock", model="global.anthropic.claude-haiku-4-5-20251001-v1:0")
            opus = LLMProvider(provider="bedrock", model="global.anthropic.claude-opus-4-5-20251101-v1:0")

        self.assertEqual(sonnet._backend.input_cost_per_1m_usd, 3.0)
        self.assertEqual(sonnet._backend.output_cost_per_1m_usd, 15.0)
        self.assertEqual(haiku._backend.input_cost_per_1m_usd, 1.0)
        self.assertEqual(haiku._backend.output_cost_per_1m_usd, 5.0)
        self.assertEqual(opus._backend.input_cost_per_1m_usd, 5.0)
        self.assertEqual(opus._backend.output_cost_per_1m_usd, 25.0)

    def test_04_terminal_tools_use_settings_timeout_and_shell_false_for_cmd(self):
        from tools import terminal_tools

        mock_proc = MagicMock(returncode=0, stdout="ok", stderr="")
        with patch(
            "core.config_loader.get_execution_settings",
            return_value={
                "powershell_timeout_seconds": 19,
                "auto_focus_window": True,
                "enable_browser_headless": False,
                "safety_strict_mode": True,
            },
        ), patch("tools.terminal_tools.subprocess.run", return_value=mock_proc) as mock_run:
            ps_res = terminal_tools.run_powershell("Write-Output 'hi'")
            cmd_res = terminal_tools.run_cmd("echo hi")

        self.assertTrue(ps_res["success"])
        self.assertTrue(cmd_res["success"])
        self.assertEqual(mock_run.call_args_list[0].kwargs["timeout"], 19)
        self.assertEqual(mock_run.call_args_list[1].args[0], ["cmd.exe", "/c", "echo hi"])
        self.assertFalse(mock_run.call_args_list[1].kwargs["shell"])
        self.assertEqual(mock_run.call_args_list[1].kwargs["timeout"], 19)

    def test_05_voice_speaker_reads_tts_engine_from_settings(self):
        from core.voice_speaker import VoiceSpeaker

        with patch.dict(os.environ, {"ELEVENLABS_API_KEY": "", "ELEVENLABS_API_KEYS": "", "ELEVENLABS_BASE_URL": "", "VOICESTUDIO_URL": ""}, clear=False), patch(
            "core.voice_speaker.VoiceSpeaker._init_pygame"
        ), patch(
            "core.config_loader.get_voice_settings",
            return_value={"tts_engine": "sapi"},
        ):
            os.environ.pop("TARS_NEURAL_VOICE", None)
            vs = VoiceSpeaker()
        self.assertEqual(vs.tts_engine, "sapi")
        self.assertTrue(vs.fast_voice)


if __name__ == "__main__":
    unittest.main()
