"""Unit tests for TARS execution tools, voice components, and safety layer."""
import unittest
from unittest.mock import MagicMock, patch
from tools.safety import SafetyValidator
from tools.terminal_tools import run_powershell
from tools.os_tools import get_system_telemetry
from tools.gui_tools import get_screen_dimensions
from core.memory import MemoryStore
from core.voice_speaker import VoiceSpeaker
from core.voice_listener import VoiceListener
from core.brain import TARSAgent


class TestTARS(unittest.TestCase):

    def setUp(self):
        self.safety = SafetyValidator()
        self.memory = MemoryStore(":memory:")
        self.speaker = VoiceSpeaker()
        self.listener = VoiceListener()
        with patch("core.brain.MemoryStore", return_value=self.memory):
            self.agent = TARSAgent()
        self.agent.set_confirmation_callback(lambda tool, args: True)

    def test_safe_command(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("Get-Process")
        self.assertTrue(is_allowed)
        self.assertFalse(req_confirm)

    def test_blocked_destructive_command(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("rmdir /s /q c:\\windows")
        self.assertFalse(is_allowed)

    def test_confirmation_required_command(self):
        is_allowed, req_confirm, reason = self.safety.evaluate_command("git reset --hard HEAD~1")
        self.assertTrue(is_allowed)
        self.assertTrue(req_confirm)

    def test_powershell_execution(self):
        res = run_powershell("Write-Output 'TARS Online'")
        self.assertTrue(res["success"])
        self.assertIn("TARS Online", res["stdout"])

    def test_telemetry(self):
        telem = get_system_telemetry()
        self.assertIn("cpu_load_percent", telem)
        self.assertIn("ram_usage_percent", telem)
        self.assertGreaterEqual(telem["ram_usage_percent"], 0)

    def test_screen_dimensions(self):
        dims = get_screen_dimensions()
        self.assertIn("width", dims)
        self.assertIn("height", dims)
        self.assertGreater(dims["width"], 0)
        self.assertGreater(dims["height"], 0)

    def test_memory_store(self):
        self.memory.set_user_preference("humor", 85)
        val = self.memory.get_user_preference("humor")
        self.assertEqual(val, 85)

        self.memory.add_message("user", "Hello TARS")
        msgs = self.memory.get_recent_messages(limit=5)
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["content"], "Hello TARS")

    def test_voice_speaker_text_cleaning(self):
        raw = "Hello **world**! Check [docs](https://google.com) and `python main.py`"
        clean = self.speaker._clean_text_for_speech(raw)
        self.assertNotIn("**", clean)
        self.assertNotIn("`", clean)
        self.assertNotIn("https://", clean)
        self.assertIn("Hello world!", clean)

    def test_voice_listener_wake_word(self):
        is_act, cmd = self.listener.check_wake_word("TARS open chrome")
        self.assertTrue(is_act)
        self.assertEqual(cmd, "open chrome")

        is_act2, cmd2 = self.listener.check_wake_word("hey tars, minimize windows")
        self.assertTrue(is_act2)
    def test_normalize_voice_command(self):
        from core.voice_listener import normalize_voice_command
        self.assertEqual(normalize_voice_command("close this tap"), "close tab")
        self.assertEqual(normalize_voice_command("new tap"), "new tab")
        self.assertEqual(normalize_voice_command("clothes window"), "close window")
        self.assertEqual(normalize_voice_command("write click"), "right click")
        self.assertEqual(normalize_voice_command("ex"), "exit")

    def test_agent_fast_paths(self):
        # 1. Telemetry
        res = self.agent.run_agent_loop("system status")
        self.assertTrue(res["success"])
        self.assertTrue(len(res["steps"]) > 0)
        self.assertEqual(res["steps"][0]["tool"], "get_system_telemetry")

        # 2. Humor query
        res_humor = self.agent.run_agent_loop("what is your humor setting")
        self.assertTrue(res_humor["success"])
        self.assertIn("Humor", res_humor["response"])

        # 3. Switch window
        res_switch = self.agent.run_agent_loop("switch window")
        self.assertTrue(res_switch["success"])
        self.assertEqual(res_switch["steps"][0]["tool"], "switch_window")

    def test_narrowed_regexes_fall_through(self):
        # "help me write an email" should NOT match the canned help/capabilities fast path
        fast_help = self.agent._autonomous_local_execute("help me write an email")
        self.assertIsNone(fast_help)

        # "tell me a funny story" should not trigger canned joke
        fast_story = self.agent._autonomous_local_execute("tell me a story about interstellar travel")
        self.assertIsNone(fast_story)

        # Non-imperative click sentence should not trigger GUI click
        fast_click = self.agent._autonomous_local_execute("click on the link and read the paper and explain it to me")
        self.assertIsNone(fast_click)

        # Conversational tab sentence should not trigger press_keys ctrl+w
        fast_tab = self.agent._autonomous_local_execute("explain what a browser tab is and how it works")
        self.assertIsNone(fast_tab)

    def test_presence_instant_response(self):
        res = self.agent.run_agent_loop("where are you now")
        self.assertTrue(res["success"])
        self.assertIn("system memory", res["response"])

        res_who = self.agent.run_agent_loop("who are you")
        self.assertTrue(res_who["success"])
        self.assertIn("TARS", res_who["response"])

    def test_github_profile_navigation(self):
        # Routing is tested without launching or navigating a real user browser.
        launcher = MagicMock(return_value={"success": True, "message": "Opened GitHub profile."})
        self.agent.tool_registry["launch_application"] = launcher
        res = self.agent.run_agent_loop("go to my profile github")
        self.assertTrue(res["success"])
        self.assertEqual(res["steps"][0]["tool"], "launch_application")
        self.assertIn("Shafyydev", res["steps"][0]["args"]["app_name"])
        launcher.assert_called_once()

    def test_gui_controls_fast_paths(self):
        # Click
        res_click = self.agent.run_agent_loop("click")
        self.assertTrue(res_click["success"])
        self.assertEqual(res_click["steps"][0]["tool"], "click_coordinate")

        # Scroll
        res_scroll = self.agent.run_agent_loop("scroll down")
        self.assertTrue(res_scroll["success"])
        self.assertEqual(res_scroll["steps"][0]["tool"], "scroll_screen")

        # Enter key
        res_enter = self.agent.run_agent_loop("press enter")
        self.assertTrue(res_enter["success"])
        self.assertEqual(res_enter["steps"][0]["tool"], "press_keys")

        # New tab
        new_tab = MagicMock(return_value={"success": True, "message": "Opened a new tab."})
        with patch.dict(self.agent.tool_registry, {"smart_click": new_tab}):
            res_tab = self.agent.run_agent_loop("new tab")
        self.assertTrue(res_tab["success"])
        self.assertEqual(res_tab["steps"][0]["tool"], "smart_click")
        new_tab.assert_called_once_with(target="new tab")

        # Maximize
        res_max = self.agent.run_agent_loop("maximize window")
        self.assertTrue(res_max["success"])
        self.assertEqual(res_max["steps"][0]["tool"], "maximize_active_window")

    def test_windows_system_keys(self):
        res_start = self.agent.run_agent_loop("open start menu")
        self.assertTrue(res_start["success"])
        self.assertEqual(res_start["steps"][0]["tool"], "press_keys")

        res_taskmgr = self.agent.run_agent_loop("open task manager")
        self.assertTrue(res_taskmgr["success"])
        self.assertEqual(res_taskmgr["steps"][0]["tool"], "press_keys")

    def test_file_system_operations(self):
        res_create = self.agent.run_agent_loop("create folder test_unit_tars on desktop")
        self.assertTrue(res_create["success"])
        self.assertEqual(res_create["steps"][0]["tool"], "create_file_or_folder")

        res_list = self.agent.run_agent_loop("list files in desktop")
        self.assertTrue(res_list["success"])
        self.assertEqual(res_list["steps"][0]["tool"], "list_directory")

        res_del = self.agent.run_agent_loop("delete folder test_unit_tars on desktop")
        self.assertTrue(res_del["success"])
        self.assertEqual(res_del["steps"][0]["tool"], "delete_file_or_folder")

    def test_network_and_power(self):
        res_ip = self.agent.run_agent_loop("what is my ip")
        self.assertTrue(res_ip["success"])
        self.assertEqual(res_ip["steps"][0]["tool"], "get_network_info")

        res_abort = self.agent.run_agent_loop("cancel shutdown")
        self.assertTrue(res_abort["success"])
        self.assertEqual(res_abort["steps"][0]["tool"], "system_power")

    def test_resolve_system_target(self):
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        from tools.os_tools import resolve_system_target

        # Test Drive resolution independently of whether secondary drives exist
        c_path = resolve_system_target("c drive")
        self.assertIsNotNone(c_path)
        self.assertTrue(str(c_path).upper().startswith("C:"))

        if Path("D:\\").exists():
            d_path = resolve_system_target("d drive")
            self.assertIsNotNone(d_path)
            self.assertTrue(str(d_path).upper().startswith("D:"))

        # Test directory resolution using temporary folders instead of hardcoded D:\codehub
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            fake_cwd = tmp_root / "TARS"
            fake_codehub = tmp_root / "CodeHub"
            fake_projects = tmp_root / "Projects"
            fake_cwd.mkdir()
            fake_codehub.mkdir()
            fake_projects.mkdir()

            with patch("tools.os_tools.Path.cwd", return_value=fake_cwd):
                codehub_p = resolve_system_target("codehub")
                self.assertIsNotNone(codehub_p)
                self.assertIn("codehub", str(codehub_p).lower())
                self.assertEqual(codehub_p.resolve(), fake_codehub.resolve())

                codehub_folder_p = resolve_system_target("code hub folder")
                self.assertIsNotNone(codehub_folder_p)
                self.assertIn("codehub", str(codehub_folder_p).lower())
                self.assertEqual(codehub_folder_p.resolve(), fake_codehub.resolve())

                projects_p = resolve_system_target("projects folder")
                self.assertIsNotNone(projects_p)
                self.assertEqual(projects_p.resolve(), fake_projects.resolve())

    def test_drive_and_folder_navigation(self):
        from pathlib import Path
        import tempfile
        from unittest.mock import patch

        drive_letter = "d" if Path("D:\\").exists() else "c"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            fake_cwd = tmp_root / "TARS"
            fake_codehub = tmp_root / "CodeHub"
            fake_cwd.mkdir()
            fake_codehub.mkdir()

            with patch("tools.os_tools.Path.cwd", return_value=fake_cwd), \
                 patch("tools.os_tools.os.startfile") as mock_startfile:
                # Open drive (D: when available, else C:)
                res_d = self.agent.run_agent_loop(f"open {drive_letter} drive")
                self.assertTrue(res_d["success"])
                self.assertEqual(res_d["steps"][0]["tool"], "open_folder")
                self.assertIn(f"{drive_letter.upper()}:", res_d["steps"][0]["args"]["folder_path"].upper())

                # Go to drive
                res_god = self.agent.run_agent_loop(f"go to {drive_letter} drive")
                self.assertTrue(res_god["success"])
                self.assertEqual(res_god["steps"][0]["tool"], "open_folder")

                # Open code hub folder (resolved inside temporary workspace parent)
                res_ch = self.agent.run_agent_loop("open code hub folder")
                self.assertTrue(res_ch["success"])
                self.assertEqual(res_ch["steps"][0]["tool"], "open_folder")

                # Go to codehub
                res_gch = self.agent.run_agent_loop("go to codehub")
                self.assertTrue(res_gch["success"])
                self.assertEqual(res_gch["steps"][0]["tool"], "open_folder")

                self.assertEqual(mock_startfile.call_count, 4)

    def test_explorer_gui_hotkeys(self):
        # Go up one level
        res_up = self.agent.run_agent_loop("go up")
        self.assertTrue(res_up["success"])
        self.assertEqual(res_up["steps"][0]["tool"], "press_keys")
        self.assertEqual(res_up["steps"][0]["args"]["keys"], ["alt", "up"])

        # Create new folder
        res_nf = self.agent.run_agent_loop("new folder")
        self.assertTrue(res_nf["success"])
        self.assertEqual(res_nf["steps"][0]["tool"], "press_keys")
        self.assertEqual(res_nf["steps"][0]["args"]["keys"], ["ctrl", "shift", "n"])

        # Rename
        res_rn = self.agent.run_agent_loop("rename")
        self.assertTrue(res_rn["success"])
        self.assertEqual(res_rn["steps"][0]["tool"], "press_keys")
        self.assertEqual(res_rn["steps"][0]["args"]["keys"], ["f2"])

        # Dismiss popup / cancel dialog
        res_esc = self.agent.run_agent_loop("dismiss popup")
        self.assertTrue(res_esc["success"])
        self.assertEqual(res_esc["steps"][0]["tool"], "press_keys")
        self.assertEqual(res_esc["steps"][0]["args"]["keys"], ["escape"])

        # Focus address bar
        res_addr = self.agent.run_agent_loop("address bar")
        self.assertTrue(res_addr["success"])
        self.assertEqual(res_addr["steps"][0]["tool"], "press_keys")
        self.assertEqual(res_addr["steps"][0]["args"]["keys"], ["alt", "d"])

    def test_voice_interruption_and_silence(self):
        # 1. Silence & stop talking command
        res_stop = self.agent.run_agent_loop("stop talking")
        self.assertTrue(res_stop["success"])
        self.assertEqual(res_stop["response"], "Standing by.")

        res_quiet = self.agent.run_agent_loop("be quiet")
        self.assertTrue(res_quiet["success"])
        self.assertEqual(res_quiet["response"], "Standing by.")

        # 2. Presence & hear me query
        res_hear = self.agent.run_agent_loop("can you hear me")
        self.assertTrue(res_hear["success"])
        self.assertIn("Loud and clear", res_hear["response"])

        # 3. Speaker stop capability
        self.speaker.stop()
        self.assertFalse(self.speaker.is_speaking)

        # 4. Barge-in monitor creation
        monitor = self.listener.create_barge_in_monitor()
        if monitor:
            self.assertFalse(monitor.is_triggered())
            monitor.stop()

    def test_filesystem_tools_and_missing_directory(self):
        from tools.filesystem_tools import list_drives, navigate_to_path, list_directory, read_file
        # 1. List drives
        drives = list_drives()
        self.assertTrue(drives["success"])
        self.assertGreater(drives["count"], 0)

        # 2. Missing directory diagnostics (Requirement: Test D)
        missing_res = navigate_to_path(r"D:\non_existent_cwd_12345")
        self.assertFalse(missing_res["success"])
        self.assertIn("does not exist", missing_res["error"])
        self.assertIn("available_folders_in_parent", missing_res)

        # 3. Read valid file (README.md)
        readme_res = read_file("README.md")
        self.assertTrue(readme_res["success"])
        self.assertIn("TARS", readme_res["content"])

        # 4. Binary safety: cannot read binary formats
        fake_bin_res = read_file("fake_executable.exe")
        self.assertFalse(fake_bin_res["success"])

    def test_compound_filesystem_orchestration(self):
        # Master example: "open D drive, go to the CWD folder, and tell me what files are inside"
        res = self.agent.run_agent_loop("open D drive, go to the CWD folder, and tell me what files are inside")
        self.assertTrue(res["success"])
        self.assertIn("folder(s)", res["response"])
        self.assertIn("file(s)", res["response"])

        # Contextual follow-up: "tell me what you found"
        follow_up = self.agent.run_agent_loop("tell me what you found")
        self.assertTrue(follow_up["success"])
        self.assertIn("found", follow_up["response"])

    def test_cancellation_and_verification_tools(self):
        from tools.verification import verify_action, cancel_current_task, is_task_cancelled, reset_cancellation
        # 1. Verification of real path
        v_real = verify_action("path:D:\\")
        self.assertTrue(v_real["verified"])

        # 2. Verification of non-existent path
        v_fake = verify_action(r"path:D:\definitely_missing_path_xyz")
        self.assertFalse(v_fake["verified"])

        # 3. Cancellation token
        cancel_res = cancel_current_task()
        self.assertTrue(cancel_res["cancelled"])
        self.assertTrue(is_task_cancelled())
        reset_cancellation()
        self.assertFalse(is_task_cancelled())

    def test_approved_command_execution(self):
        from tools.terminal_tools import run_approved_command, get_command_output
        res = run_approved_command("Write-Output 'TARS_VERIFIED'")
        self.assertTrue(res["success"])
        self.assertIn("TARS_VERIFIED", res["stdout"])

        cached = get_command_output()
        self.assertTrue(cached["success"])
        self.assertIn("TARS_VERIFIED", cached["stdout"])

    def test_brave_browser_detection(self):
        from tools.browser_automation import find_brave_executable
        exe = find_brave_executable()
        # If Brave is installed on this PC, verify path exists
        if exe:
            import os
            self.assertTrue(os.path.exists(exe))
            self.assertIn("brave", exe.lower())


class TestConfirmationGate(unittest.TestCase):
    """Tests for Phase 1 Task 1: Central confirmation gate and safety normalization."""

    def setUp(self):
        self.safety = SafetyValidator()
        self.agent = TARSAgent()
        # Default unconfirmed agent

    def test_safety_whitespace_and_case_bypasses(self):
        # Two spaces bypass
        allowed, req, reason = self.safety.evaluate_command("format  c:")
        self.assertFalse(allowed)
        self.assertIn("blocked", reason.lower())

        # Multiple spaces and uppercase
        allowed2, req2, reason2 = self.safety.evaluate_command("  FORMAT   C:  ")
        self.assertFalse(allowed2)

        # Del with spaces on protected path
        allowed3, req3, reason3 = self.safety.evaluate_command("del /f /s   c:\\windows\\system32")
        self.assertFalse(allowed3)

    def test_destructive_tool_unconfirmed_blocks(self):
        # execute_tool on destructive tool without callback or confirmed flag
        res = self.agent.execute_tool("delete_file_or_folder", {"name": "test.txt", "location": "desktop"})
        self.assertFalse(res.get("success", False))
        self.assertTrue(res.get("requires_confirmation"))
        self.assertFalse(res.get("confirmed"))
        self.assertIn("CONFIRMATION REQUIRED", res.get("error", ""))
        self.assertIsNotNone(self.agent.pending_confirmation)

    def test_tool_arguments_cannot_forge_confirmation(self):
        """An LLM must not bypass the gate by adding an internal-looking field."""
        destructive = MagicMock(return_value={"success": True})
        self.agent.tool_registry["delete_file_or_folder"] = destructive

        res = self.agent.execute_tool(
            "delete_file_or_folder",
            {"name": "important", "location": "desktop", "_confirmed": True},
        )

        self.assertTrue(res["requires_confirmation"])
        destructive.assert_not_called()

    def test_only_yes_executes_pending_destructive_action(self):
        destructive = MagicMock(return_value={"success": True, "message": "Deleted."})
        self.agent.tool_registry["delete_file_or_folder"] = destructive

        self.agent.run_agent_loop("delete folder important on desktop")
        not_yes = self.agent.run_agent_loop("maybe later")

        self.assertFalse(not_yes["success"])
        destructive.assert_not_called()

        self.agent.run_agent_loop("delete folder important on desktop")
        yes = self.agent.run_agent_loop("yes")
        self.assertTrue(yes["success"])
        destructive.assert_called_once_with(name="important", location="desktop")

    def test_affirmative_phrase_with_extra_words_executes(self):
        """A real user says more than the bare word yes."""
        destructive = MagicMock(return_value={"success": True, "message": "Deleted."})
        self.agent.tool_registry["delete_file_or_folder"] = destructive

        self.agent.run_agent_loop("delete folder important on desktop")
        res = self.agent.run_agent_loop("yes go ahead and delete it")

        self.assertTrue(res["success"])
        destructive.assert_called_once_with(name="important", location="desktop")

    def test_destructive_tool_denied_by_callback(self):
        self.agent.set_confirmation_callback(lambda tool, args: False)
        res = self.agent.execute_tool("empty_recycle_bin", {})
        self.assertFalse(res.get("success", False))
        self.assertIn("DENIED", res.get("error", ""))

    def test_destructive_tool_approved_by_callback(self):
        self.agent.set_confirmation_callback(lambda tool, args: True)
        res = self.agent.execute_tool("run_approved_command", {"command": "Write-Output 'OK'"})
        self.assertTrue(res.get("success", True))

    def test_destructive_tool_cmd_requires_confirmation(self):
        from tools.terminal_tools import run_cmd
        res = run_cmd("shutdown /s /t 60")
        self.assertFalse(res["success"])
        self.assertTrue(res["requires_confirmation"])
        self.assertIn("CONFIRMATION REQUIRED", res["stderr"])

    def test_shell_validation_fails_closed_on_missing_empty_or_malformed_args(self):
        """Malformed, empty, or kwargs-wrapped shell payloads must never auto-approve or execute."""
        for shell_tool in ("run_powershell", "run_cmd", "run_approved_command"):
            mock_shell = MagicMock(return_value={"success": True})
            self.agent.tool_registry[shell_tool] = mock_shell

            bad_payloads = [
                {},
                {"command": ""},
                {"command": "   \t\n  "},
                {"command": None},
                {"command": 12345},
                {"command": ["Remove-Item", "old_backup.zip"]},
                {"kwargs": '{"command": "Remove-Item old_backup.zip -Force"}'},
                {"command": "Write-Output 'ok'", "kwargs": "unexpected"},
            ]
            for payload in bad_payloads:
                res = self.agent.execute_tool(shell_tool, payload)
                self.assertFalse(res.get("success", True), f"{shell_tool} accepted {payload!r}: {res}")
                self.assertIn("INVALID SHELL ARGUMENTS", res.get("error", ""))
                self.assertIsNone(self.agent.pending_confirmation)
                mock_shell.assert_not_called()

        # SafetyValidator itself also fails closed on empty / non-string commands
        for bad_cmd in ("", "   ", None, 42):
            allowed, req_confirm, _ = self.safety.evaluate_command(bad_cmd)  # type: ignore[arg-type]
            self.assertFalse(allowed)
            self.assertTrue(req_confirm)

        # Preserve existing confirmation workflow for valid sensitive shell commands
        sens_mock = MagicMock(return_value={"success": True, "stdout": "deleted"})
        self.agent.tool_registry["run_powershell"] = sens_mock
        gated = self.agent.execute_tool("run_powershell", {"command": "Remove-Item C:\\temp\\x -Recurse"})
        self.assertFalse(gated["success"])
        self.assertTrue(gated.get("requires_confirmation"))
        self.assertIsNotNone(self.agent.pending_confirmation)
        sens_mock.assert_not_called()

    def test_two_turn_conversational_confirmation(self):
        # 1. Create the target so the confirmed delete really succeeds; a missing
        #    target must now be reported as a failure instead of "Confirmed".
        from tools.os_tools import create_file_or_folder, get_real_folder
        from pathlib import Path
        import shutil

        target = Path(get_real_folder("desktop")) / "dummy_test"
        create_file_or_folder("folder", "dummy_test", "desktop")
        try:
            res1 = self.agent.run_agent_loop("delete folder dummy_test on desktop")
            self.assertIsNotNone(self.agent.pending_confirmation)

            # 2. User confirms with 'yes'
            res2 = self.agent.run_agent_loop("yes")
            self.assertIsNone(self.agent.pending_confirmation)
            self.assertIn("Confirmed", res2["response"])
        finally:
            shutil.rmtree(target, ignore_errors=True)

    def test_two_turn_conversational_cancellation(self):
        # 1. User requests destructive action
        self.agent.run_agent_loop("delete folder dummy_test on desktop")
        self.assertIsNotNone(self.agent.pending_confirmation)

        # 2. User cancels with 'no'
        res = self.agent.run_agent_loop("no")
        self.assertIsNone(self.agent.pending_confirmation)
        self.assertIn("cancelled", res["response"].lower())

    def test_remember_fact_tool_and_fast_path(self):
        from core.memory import remember_fact
        # Direct tool execution
        res = remember_fact("test_key", "test_val")
        self.assertTrue(res["success"])
        self.assertEqual(self.agent.memory.get_user_preference("test_key"), "test_val")

        # Conversational fast path
        res_loop = self.agent.run_agent_loop("remember that my editor is VSCode")
        self.assertTrue(res_loop["success"])
        self.assertEqual(self.agent.memory.get_user_preference("my editor"), "VSCode")
        self.assertIn("VSCode", res_loop["response"])

        all_prefs = self.agent.memory.get_all_preferences()
        self.assertIn("my editor", all_prefs)
        self.assertIn("test_key", all_prefs)

    def test_llm_provider_error_surfacing(self):
        from core.llm_provider import LLMProvider
        provider = LLMProvider(provider="groq")
        # Force client to None
        provider.client = None
        res = provider.run_tool_agent_loop(
            prompt="Hello",
            system_instruction="sys",
            tools_list=[],
            tool_executor=lambda name, args: None
        )
        self.assertIsNotNone(res)
        self.assertFalse(res["success"])
        self.assertTrue(res["response"].startswith("LLM unavailable:"))

    def test_ollama_thinking_is_not_returned_to_user(self):
        from core.llm_provider import LLMProvider
        content = "internal reasoning\n</think>\nFinal answer"
        self.assertEqual(LLMProvider._strip_ollama_thinking(content), "Final answer")

    def test_ollama_uses_compact_tool_schema(self):
        self.agent.orchestrator.llm.provider = "ollama"
        tools_list = self.agent.orchestrator._tools_for_provider()
        names = {tool.__name__ for tool in tools_list}
        self.assertIn("open_whatsapp_chat", names)
        self.assertIn("smart_click", names)
        self.assertLess(len(tools_list), len(self.agent.tool_registry))

    def test_settings_models_no_duplicates(self):
        from core.llm_provider import NVIDIA_DEFAULT_MODEL, GROQ_DEFAULT_MODEL
        # Verify the two remaining default models are distinct
        self.assertNotEqual(NVIDIA_DEFAULT_MODEL, GROQ_DEFAULT_MODEL)

        # Verify no duplicate in settings.yaml fallback
        import yaml
        from pathlib import Path
        cfg_path = Path(__file__).resolve().parent.parent / "config" / "settings.yaml"
        with open(cfg_path, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f)
        primary = cfg["llm"]["model"]
        fallbacks = cfg["llm"]["fallback_models"]
        self.assertNotIn(primary, fallbacks)


class TestDesktopAutomationFixes(unittest.TestCase):
    """Regression coverage for real-world desktop automation defects."""

    def test_uia_does_not_call_nonexistent_active_window_and_reads_element_info(self):
        from unittest.mock import patch
        import tools.ui_automation as uia

        class FakeElementInfo:
            control_type = "Button"
            automation_id = "CloseButton"

        class FakeUIAWrapper:
            element_info = FakeElementInfo()
            handle = 4242

            def is_visible(self):
                return True

            def window_text(self):
                return "Close Tab"

            def class_name(self):
                return "Button"

        class FakeWinSpec:
            def wait(self, *args, **kwargs):
                return self

            def wrapper_object(self):
                win_ei = type("WinEI", (), {"control_type": "Window", "automation_id": ""})()
                w = FakeUIAWrapper()
                w.element_info = win_ei
                w.window_text = lambda: "Untitled - Notepad [v2]"
                w.class_name = lambda: "Notepad"
                return w

            def descendants(self):
                return [FakeUIAWrapper()]

        class StrictDesktop:
            def __init__(self, backend=None):
                self.calls = []

            def window(self, **kwargs):
                self.calls.append(kwargs)
                return FakeWinSpec()

            def __getattr__(self, name):
                raise AssertionError(f"Unexpected pywinauto magic lookup Desktop.{name}")

        with patch("pywinauto.Desktop", StrictDesktop), patch("win32gui.GetForegroundWindow", return_value=4242):
            act = uia.get_active_window()
            self.assertTrue(act["success"])
            self.assertEqual(act["control_type"], "Window")

            elems = uia.get_ui_elements()
            self.assertTrue(elems["success"])
            self.assertEqual(elems["count"], 1)
            self.assertEqual(elems["elements"][0], {
                "name": "Close Tab",
                "type": "Button",
                "automation_id": "CloseButton",
            })

            # Regex special characters in window_title must be escaped safely
            elems_title = uia.get_ui_elements(window_title="Notepad [v2]")
            self.assertTrue(elems_title["success"])

        with patch("pywinauto.Desktop", StrictDesktop), patch("win32gui.GetForegroundWindow", return_value=0):
            no_fg = uia.get_ui_elements()
            self.assertFalse(no_fg["success"])
            self.assertNotIn("active_window", no_fg["error"])

    def test_verification_honesty_and_compound_failure_propagation(self):
        from unittest.mock import patch
        from tools.verification import verify_action
        import tools.gui_tools as gui

        with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Untitled - Notepad"}):
            self.assertTrue(verify_action("active_window:Notepad")["verified"])
            self.assertFalse(verify_action("active_window:Calculator")["verified"])

        with patch("tools.ui_automation.get_active_window", return_value={"success": False, "error": "none"}):
            self.assertFalse(verify_action("active_window:Notepad")["verified"])

        bad_prefix = verify_action("unknown_prefix_xyz:foo")
        self.assertFalse(bad_prefix["success"])
        self.assertFalse(bad_prefix["verified"])

        with patch("tools.gui_tools.pyautogui.screenshot", side_effect=OSError("screen grab failed")):
            shot = gui.take_screenshot("unit_fail_probe.png")
            self.assertFalse(shot["success"])
            self.assertIsNone(shot["filepath"])

        from core.brain import TARSAgent
        agent = TARSAgent()
        agent.set_confirmation_callback(lambda tool, args: True)
        with patch.object(agent, "execute_tool", return_value={"success": False, "error": "App missing"}) as mock_exec:
            comp = agent.run_agent_loop("open notepadxyz and type hello")
            self.assertFalse(comp["success"])
            # Must NOT blindly type into wrong window after launch fails
            mock_exec.assert_called_once_with("launch_application", {"app_name": "notepadxyz"})

    def test_spotify_fast_path_uses_title_or_process_and_aborts_on_failure(self):
        from unittest.mock import patch, call
        from core.brain import TARSAgent

        agent = TARSAgent()
        with patch("time.sleep"):
            with patch.object(agent, "execute_tool", return_value={"success": True}) as mock_exec:
                ok_res = agent._autonomous_local_execute("play starboy on spotify")
                self.assertTrue(ok_res["success"])
                mock_exec.assert_has_calls([
                    call("launch_application", {"app_name": "spotify"}),
                    call("focus_window", {"title_or_process": "spotify"}),
                    call("press_keys", {"keys": ["ctrl", "k"]}),
                    call("smart_type", {"text": "starboy", "press_enter": True}),
                ])

            # Ensure failing focus_window aborts before blind Ctrl+K typing
            def _fail_focus(tool_name, args):
                if tool_name == "focus_window":
                    return {"success": False, "error": "Window not found"}
                return {"success": True}

            with patch.object(agent, "execute_tool", side_effect=_fail_focus) as mock_abort:
                fail_res = agent._autonomous_local_execute("play starboy on spotify")
                self.assertFalse(fail_res["success"])
                called_tools = [c.args[0] for c in mock_abort.call_args_list]
                self.assertEqual(called_tools, ["launch_application", "focus_window"])

    def test_run_agent_loop_does_not_double_orchestrate_on_failure(self):
        from unittest.mock import patch
        from core.brain import TARSAgent

        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()

        # Case 1: Compound prompt fails with tool steps -> must run orchestrator once
        fail_with_steps = {"success": False, "response": "Folder missing", "steps": [{"tool": "navigate_to_path"}]}
        with patch.object(agent.orchestrator, "run_orchestrated_task", return_value=fail_with_steps) as mock_orch:
            r1 = agent.run_agent_loop("open D drive, go to missing_xyz folder, and tell me what files are inside")
            self.assertFalse(r1["success"])
            mock_orch.assert_called_once()

        # Case 2: Compound keyword prompt fails with no steps -> fallback fast-path checked, still orchestrated only once
        fail_no_steps = {"success": False, "response": "LLM offline", "steps": []}
        with patch.object(agent.orchestrator, "run_orchestrated_task", return_value=fail_no_steps) as mock_orch2:
            r2 = agent.run_agent_loop("check this workspace and tell me the summary")
            self.assertFalse(r2["success"])
            mock_orch2.assert_called_once()

    def test_launch_application_and_resolve_target_reject_substring_hijack(self):
        from tools.os_tools import launch_application, resolve_system_target

        # Unrelated unknown app identifier containing 'tars' must NOT open the repo folder
        self.assertIsNone(resolve_system_target("nonexistent_app_tars_999"))
        res = launch_application("nonexistent_app_tars_999")
        self.assertFalse(res["success"])
        self.assertIn("no matching process or window", res.get("error", "").lower())

    def test_move_mouse_and_click_verify_cursor_readback(self):
        from unittest.mock import patch
        import tools.gui_tools as gui

        with patch("tools.gui_tools.get_screen_dimensions", return_value={"width": 1920, "height": 1200}), \
             patch("tools.gui_tools.pyautogui.moveTo"), \
             patch("tools.gui_tools.pyautogui.moveRel"), \
             patch("tools.gui_tools.pyautogui.click") as mock_click:
            # Cursor stuck at (0,0) -> fail closed, do NOT click
            with patch("tools.gui_tools.pyautogui.position", return_value=(0, 0)):
                mv_fail = gui.move_mouse(420, 360)
                self.assertFalse(mv_fail["success"])
                self.assertIn("remain", mv_fail["error"].lower())

                rel_fail = gui.move_mouse_relative(50, 30)
                self.assertFalse(rel_fail["success"])

                clk_fail = gui.click_coordinate(420, 360)
                self.assertFalse(clk_fail["success"])
                mock_click.assert_not_called()

            # Cursor arrives cleanly -> succeed
            with patch("tools.gui_tools.pyautogui.position", side_effect=[(420, 360), (420, 360)]):
                mv_ok = gui.move_mouse(420, 360)
                self.assertTrue(mv_ok["success"])
                self.assertEqual((mv_ok["x"], mv_ok["y"]), (420, 360))

            with patch("tools.gui_tools.pyautogui.position", side_effect=[(100, 100), (150, 70), (150, 70)]):
                rel_ok = gui.move_mouse_relative(50, -30)
                self.assertTrue(rel_ok["success"])
                self.assertEqual((rel_ok["x"], rel_ok["y"]), (150, 70))

    def test_type_text_requires_interactive_foreground_window(self):
        from unittest.mock import patch
        import tools.gui_tools as gui

        with patch("tools.gui_tools.pyautogui.write") as mock_write:
            with patch("tools.ui_automation.get_active_window", return_value={"success": False, "error": "No foreground"}):
                no_win = gui.type_text("hello")
                self.assertFalse(no_win["success"])
                mock_write.assert_not_called()

            with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Program Manager", "class_name": "Progman"}):
                shell_win = gui.type_text("hello")
                self.assertFalse(shell_win["success"])
                self.assertIn("desktop shell", shell_win["error"].lower())
                mock_write.assert_not_called()

            empty_res = gui.type_text("")
            self.assertFalse(empty_res["success"])
            mock_write.assert_not_called()

            with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Untitled - Notepad", "class_name": "Notepad"}):
                ok_res = gui.type_text("hello")
                self.assertTrue(ok_res["success"])
                mock_write.assert_called_once_with("hello", interval=0.005)

    def test_smart_type_targetless_safeguards(self):
        from unittest.mock import patch
        import tools.interaction_tools as it

        with patch("tools.interaction_tools.copy_to_clipboard") as mock_copy, \
             patch("tools.interaction_tools.gui.press_keys") as mock_keys:
            # Blank whitespace fails closed
            self.assertFalse(it.smart_type("   ")["success"])
            mock_copy.assert_not_called()

            # Targetless typing without active interactive window fails closed
            with patch("tools.ui_automation.get_active_window", return_value={"success": False, "error": "none"}):
                no_fg = it.smart_type("hello")
                self.assertFalse(no_fg["success"])
                mock_copy.assert_not_called()
                mock_keys.assert_not_called()

            # Targetless typing onto desktop shell fails closed
            with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Program Manager", "class_name": "Progman"}):
                shell_fg = it.smart_type("hello")
                self.assertFalse(shell_fg["success"])
                mock_copy.assert_not_called()

            # Propagates exception if paste + fallback keystrokes both fail
            with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Untitled - Notepad", "class_name": "Notepad"}), \
                 patch("tools.interaction_tools.copy_to_clipboard", return_value=True), \
                 patch("tools.interaction_tools.gui.press_keys", return_value={"success": False, "error": "paste failed"}), \
                 patch("tools.interaction_tools.pyautogui.write", side_effect=RuntimeError("blocked")):
                paste_err = it.smart_type("hello")
                self.assertFalse(paste_err["success"])
                self.assertIn("blocked", paste_err["error"])

    def test_explorer_launch_requires_visible_cabinet_window(self):
        from unittest.mock import patch, MagicMock
        from tools.os_tools import _launch_target_present, launch_application

        fake_shell = MagicMock()
        fake_shell.info = {"name": "explorer.exe"}

        # Permanent shell process alone must NOT report Explorer window ready
        with patch("tools.os_tools.psutil.process_iter", return_value=[fake_shell]), \
             patch("tools.os_tools._visible_explorer_windows", return_value=set()):
            self.assertFalse(_launch_target_present("explorer"))

        # Without a CabinetWClass window appearing, launch_application("explorer") fails honestly
        with patch("tools.os_tools.subprocess.Popen"), \
             patch("tools.os_tools._visible_explorer_windows", return_value=set()):
            fail_exp = launch_application("explorer")
            self.assertFalse(fail_exp["success"])
            self.assertIn("CabinetWClass", fail_exp["error"])

        # When a new CabinetWClass HWND appears after launch, it succeeds
        with patch("tools.os_tools.subprocess.Popen"), \
             patch("tools.os_tools._visible_explorer_windows", side_effect=[set(), {4242}]):
            ok_exp = launch_application("explorer")
            self.assertTrue(ok_exp["success"])

    def test_launch_application_isolates_stdio_and_reaps_failed_start_proc(self):
        import subprocess
        from unittest.mock import patch, MagicMock
        from tools.os_tools import launch_application

        mock_proc = MagicMock()
        mock_proc.pid = 999999
        mock_proc.poll.return_value = None  # Simulate hung cmd /c start error dialog

        with patch("tools.os_tools.subprocess.Popen", return_value=mock_proc) as mock_popen, \
             patch("tools.os_tools._wait_for_launch", return_value=False), \
             patch("tools.os_tools.psutil.Process") as mock_psutil_proc:
            mock_psutil_proc.return_value.children.return_value = []
            res = launch_application("nonexistent_probe_xyz_42")
            self.assertFalse(res["success"])
            mock_popen.assert_called_once()
            kwargs = mock_popen.call_args.kwargs
            self.assertEqual(kwargs.get("stdin"), subprocess.DEVNULL)
            self.assertEqual(kwargs.get("stdout"), subprocess.DEVNULL)
            self.assertEqual(kwargs.get("stderr"), subprocess.DEVNULL)
            mock_proc.terminate.assert_called_once()
            mock_proc.wait.assert_called()

    def test_win32_snap_maximize_minimize_bypass_ignored_win_hotkeys(self):
        from unittest.mock import patch, MagicMock
        import tools.gui_tools as gui
        from tools.os_tools import snap_window

        with patch("tools.gui_tools.focus_window", return_value={"success": True, "hwnd": 777, "window": "Untitled - Notepad"}), \
             patch("tools.gui_tools.press_keys") as mock_pk, \
             patch("win32gui.GetWindowPlacement", return_value=(0, 3, (0, 0), (0, 0), (0, 0, 800, 600))), \
             patch("win32gui.IsIconic", return_value=True), \
             patch("win32gui.ShowWindow") as mock_show, \
             patch("win32gui.GetWindowText", return_value="Untitled - Notepad"), \
             patch("win32gui.SetWindowPos") as mock_pos, \
             patch("win32gui.GetWindowRect", return_value=(0, 0, 960, 1152)), \
             patch("win32api.MonitorFromWindow", return_value=1), \
             patch("win32api.GetMonitorInfo", return_value={"Work": (0, 0, 1920, 1152)}):
            snap_res = snap_window("left", "notepad")
            self.assertTrue(snap_res["success"])
            self.assertEqual(snap_res["rect"], [0, 0, 960, 1152])
            mock_pos.assert_called_once()
            mock_pk.assert_not_called()

            min_res = gui.minimize_active_window("notepad")
            self.assertTrue(min_res["success"])
            mock_show.assert_called()

            max_res = gui.maximize_active_window("notepad")
            self.assertTrue(max_res["success"])
            mock_pk.assert_not_called()

        # Verify minimize fails honestly if window stays un-minimized
        with patch("tools.gui_tools.focus_window", return_value={"success": True, "hwnd": 777, "window": "Sticky"}), \
             patch("win32gui.ShowWindow"), \
             patch("win32gui.IsIconic", return_value=False), \
             patch("win32gui.GetWindowText", return_value="Sticky"), \
             patch("time.sleep"):
            min_fail = gui.minimize_active_window("sticky")
            self.assertFalse(min_fail["success"])
            self.assertIn("did not minimize", min_fail["error"].lower())


if __name__ == "__main__":
    unittest.main()
