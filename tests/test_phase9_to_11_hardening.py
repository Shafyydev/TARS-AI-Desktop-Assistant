"""Unit tests for Phase 9-11 voice resilience, external write confirmation, persistent browser mode, and ops diagnostics."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


class TestPhase9To11Hardening(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    def test_01_voice_listener_and_speaker_health_checks_and_reinit(self):
        from core.voice_listener import VoiceListener
        from core.voice_speaker import VoiceSpeaker

        with patch("core.voice_listener.VoiceListener._init_audio"), \
             patch.dict(os.environ, {"PICOVOICE_ACCESS_KEY": ""}, clear=False), \
             patch("openwakeword.model.Model", side_effect=RuntimeError("offline test")):
            ln = VoiceListener()
            ln._recognizer = None
            ln._microphone = None

        bad = ln.health_check()
        self.assertFalse(bad["recognizer_ready"])
        self.assertFalse(bad["microphone_ready"])
        self.assertEqual(bad["wake_word_engine"], "unavailable")

        def _fake_init():
            ln._recognizer = object()
            ln._microphone = object()

        with patch.object(ln, "_init_audio", side_effect=_fake_init):
            ok_reinit = ln.reinit_microphone()
        self.assertTrue(ok_reinit)
        self.assertTrue(ln.health_check()["microphone_ready"])

        with patch("core.voice_speaker.VoiceSpeaker._init_pygame"):
            sp = VoiceSpeaker()
        sp_h = sp.health_check()
        self.assertIn("jenny", sp_h["voice_name"].lower())
        self.assertFalse(sp_h["is_speaking"])

    def test_02_calendar_and_email_writes_require_confirmation_in_agent(self):
        from core.brain import TARSAgent

        agent = TARSAgent()
        self.assertIn("create_calendar_event", agent.CONFIRMATION_TOOLS)
        self.assertIn("send_email", agent.CONFIRMATION_TOOLS)
        self.assertIn("send_whatsapp_message", agent.CONFIRMATION_TOOLS)

        # Model-initiated calendar mutation must halt for confirmation rather than executing
        with patch("tools.google_workspace_tools.create_calendar_event") as mock_cal:
            out = agent.execute_tool("create_calendar_event", {"summary": "Sync", "start_time": "2026-12-01T10:00:00Z"})
        self.assertFalse(out["success"])
        self.assertTrue(out["requires_confirmation"])
        self.assertIsNotNone(agent.pending_confirmation)
        mock_cal.assert_not_called()

    def test_03_browser_persistent_profile_mode_and_clean_close(self):
        import tools.browser_automation as ba

        fake_page = MagicMock()
        fake_page.is_closed.return_value = False
        fake_ctx = MagicMock()
        fake_ctx.pages = [fake_page]
        fake_pw = MagicMock()
        fake_pw.chromium.launch_persistent_context.return_value = fake_ctx

        prof_dir = self.tmp / "BraveProfile"
        ba.browser_close()
        with patch.dict(os.environ, {"TARS_BROWSER_PROFILE_DIR": str(prof_dir), "TARS_ALLOW_SEPARATE_BROWSER": "1"}, clear=False), patch(
            "tools.browser_automation.socket.create_connection", side_effect=OSError("no cdp"), create=True
        ) if hasattr(ba, "socket") else patch("socket.create_connection", side_effect=OSError("no cdp")), patch(
            "playwright.sync_api.sync_playwright"
        ) as mock_sync_pw, patch(
            "tools.browser_automation.find_brave_executable", return_value=None
        ):
            mock_sync_pw.return_value.start.return_value = fake_pw
            page = ba._ensure_browser()
            status = ba.get_browser_session_status()
            closed = ba.browser_close()
            after_status = ba.get_browser_session_status()

        self.assertIs(page, fake_page)
        self.assertTrue(status["connected"])
        self.assertEqual(status["mode"], "persistent_profile")
        self.assertEqual(status["profile_dir"], str(prof_dir))
        fake_ctx.close.assert_called_once()
        self.assertTrue(closed["success"])
        self.assertEqual(after_status["mode"], "disconnected")
        self.assertFalse(after_status["connected"])

    def test_04_startup_config_validator_catches_invalid_provider_and_passes_valid_repo(self):
        from core.config_loader import validate_startup_config

        ok_res = validate_startup_config()
        self.assertTrue(ok_res["valid"])
        self.assertEqual(ok_res["summary"]["provider"], "bedrock")

        bad_cfg = self.tmp / "bad.yaml"
        bad_cfg.write_text("llm:\n  provider: unknown_llm\n  model: ''\n", encoding="utf-8")
        bad_rules = self.tmp / "missing_rules.json"
        bad_res = validate_startup_config(config_path=bad_cfg, safety_rules_path=bad_rules)
        self.assertFalse(bad_res["valid"])
        self.assertGreaterEqual(len(bad_res["errors"]), 2)

    def test_05_voice_listener_headless_mic_dedup_and_reinit_recovery(self):
        import io
        from contextlib import redirect_stdout
        from core.voice_listener import VoiceListener

        with patch.dict("core.voice_listener._MIC_UNAVAILABLE_STATE", {"reason": None, "warned": False}), \
             patch("core.wake_word.WakeWordDetector._init_engine"):
            buf = io.StringIO()
            with patch("speech_recognition.Microphone", side_effect=OSError("No Default Input Device Available")) as mock_mic, \
                 redirect_stdout(buf):
                ln1 = VoiceListener()
                ln2 = VoiceListener()
                ln3 = VoiceListener()

            self.assertFalse(ln1.health_check()["microphone_ready"])
            self.assertFalse(ln2.health_check()["microphone_ready"])
            self.assertFalse(ln3.health_check()["microphone_ready"])
            # Only the first init probes hardware and prints the warning; subsequent inits avoid repeat retry/warning loops
            self.assertEqual(mock_mic.call_count, 1)
            warnings_out = [line for line in buf.getvalue().splitlines() if "Microphone init failed" in line]
            self.assertEqual(len(warnings_out), 1)

            # Real desktop recovery: reinit_microphone() bypasses the unavailable cache and re-probes hardware
            fake_mic = MagicMock()
            with patch("speech_recognition.Microphone", return_value=fake_mic) as mock_mic_recover:
                ok = ln3.reinit_microphone()
            self.assertTrue(ok)
            mock_mic_recover.assert_called_once_with(device_index=None)
            self.assertTrue(ln3.health_check()["microphone_ready"])

    def test_06_voice_speaker_synthesizes_cleanly_inside_running_event_loop(self):
        import asyncio
        from unittest.mock import AsyncMock
        from core.voice_speaker import VoiceSpeaker

        with patch("core.voice_speaker.VoiceSpeaker._init_pygame"), patch.dict(
            os.environ,
            {"ELEVENLABS_API_KEY": "", "ELEVENLABS_API_KEYS": "", "ELEVENLABS_BASE_URL": "", "VOICESTUDIO_URL": ""},
            clear=False,
        ):
            sp = VoiceSpeaker(fast_voice=False)

            async def _invoke_from_running_loop():
                out_file = self.tmp / "speech.mp3"

                async def _fake_edge(text, out_path):
                    Path(out_path).write_bytes(b"ID3" + b"\x02" * 64)
                    return True

                with patch.object(sp, "_synthesize_edge_tts", new=AsyncMock(side_effect=_fake_edge)) as mock_edge:
                    ok = sp._synthesize_to_file("Systems online.", str(out_file))
                    self.assertTrue(ok)
                    self.assertEqual(mock_edge.await_count, 1)

            asyncio.run(_invoke_from_running_loop())


if __name__ == "__main__":
    unittest.main()
