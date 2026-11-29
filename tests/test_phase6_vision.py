"""Unit and mocked integration tests for Phase 6 multimodal vision, preprocessing, and closed-loop verification."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
from PIL import Image, ImageDraw

from core.llm_backends import (
    BEDROCK_DEFAULT_MODEL,
    BedrockClaudeBackend,
    to_bedrock_image_block,
)
from core.llm_provider import LLMProvider
from core.vision import (
    _clear_image_cache,
    detect_vision_capability,
    parse_visual_scene,
    prepare_image_payload,
)


def _create_test_png(path: Path, size=(1920, 1200), bg=(28, 30, 34), accent=(0, 140, 240), label_box=(100, 100, 500, 240)) -> Path:
    img = Image.new("RGB", size, color=bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle(label_box, fill=accent, outline=(255, 255, 255), width=3)
    draw.rectangle((label_box[0] + 40, label_box[3] + 40, label_box[0] + 220, label_box[3] + 100), fill=(46, 160, 67))
    img.save(path, format="PNG")
    return path


class TestPhase6VisionStage1(unittest.TestCase):
    """Covers image preprocessing, capability detection, Converse image blocks, and error handling."""

    def setUp(self):
        _clear_image_cache()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        _clear_image_cache()
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    def test_01_capability_detection_explicit_matrix(self):
        b_opus = detect_vision_capability("bedrock", BEDROCK_DEFAULT_MODEL)
        self.assertTrue(b_opus["supports_vision"])
        self.assertTrue(b_opus["supports_tool_result_images"])
        self.assertEqual(b_opus["transport"], "bedrock_converse_image_block")

        b_sonnet = detect_vision_capability("bedrock", "global.anthropic.claude-sonnet-4-5-20250929-v1:0")
        self.assertTrue(b_sonnet["supports_vision"])

        b_titan = detect_vision_capability("bedrock", "amazon.titan-text-express-v1")
        self.assertFalse(b_titan["supports_vision"])

        g_oss = detect_vision_capability("groq", "openai/gpt-oss-20b")
        self.assertFalse(g_oss["supports_vision"])
        self.assertIn("text-only", g_oss["reason"].lower())

        nv_light = detect_vision_capability("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b")
        self.assertFalse(nv_light["supports_vision"])

        nv_vl = detect_vision_capability("nvidia", "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.assertTrue(nv_vl["supports_vision"])

        nv_embed = detect_vision_capability("nvidia", "nvidia/llama-3.2-nemoretriever-1b-vlm-embed-v1")
        self.assertFalse(nv_embed["supports_vision"])

        gem_flash = detect_vision_capability("gemini", "gemini-2.5-flash")
        self.assertTrue(gem_flash["supports_vision"])

    def test_02_image_preprocessing_resizes_caches_and_rejects_invalid_files(self):
        big_png = _create_test_png(self.tmp / "desktop.png", size=(1920, 1200))
        prep1, err1 = prepare_image_payload(big_png, max_edge=1280)
        self.assertIsNone(err1)
        self.assertIsNotNone(prep1)
        assert prep1 is not None
        self.assertEqual((prep1.orig_width, prep1.orig_height), (1920, 1200))
        self.assertEqual((prep1.width, prep1.height), (1280, 800))
        self.assertIn(prep1.fmt, ("png", "jpeg"))
        self.assertLessEqual(prep1.compressed_bytes, 400_000)

        # Identical file hits cache cleanly
        prep2, err2 = prepare_image_payload(big_png, max_edge=1280)
        self.assertIsNone(err2)
        self.assertIs(prep1, prep2)

        # Empty 0-byte png and non-image YAML file fail safely
        empty_png = self.tmp / "empty.png"
        empty_png.write_bytes(b"")
        p_empty, e_empty = prepare_image_payload(empty_png)
        self.assertIsNone(p_empty)
        self.assertIn("empty", (e_empty or "").lower())

        yaml_file = self.tmp / "fake.yaml"
        yaml_file.write_text("llm:\n  provider: groq\n", encoding="utf-8")
        p_yaml, e_yaml = prepare_image_payload(yaml_file)
        self.assertIsNone(p_yaml)
        self.assertIn("invalid", (e_yaml or "").lower())

    def test_03_bedrock_converse_analyze_image_and_error_handling(self):
        png = _create_test_png(self.tmp / "screen.png", size=(1280, 800))
        blk, prep, err = to_bedrock_image_block(png)
        self.assertIsNone(err)
        self.assertIsNotNone(blk)
        self.assertEqual(blk["image"]["format"], prep.fmt)
        self.assertIsInstance(blk["image"]["source"]["bytes"], (bytes, bytearray))

        mock_client = MagicMock()
        mock_client.converse.return_value = {
            "output": {"message": {"role": "assistant", "content": [{"text": "Dialog with Save button visible."}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": 450, "outputTokens": 25},
        }
        backend = BedrockClaudeBackend(boto3_client=mock_client, region="ap-south-1")
        res = backend.analyze_image("What button is green?", png)
        self.assertTrue(res["success"])
        self.assertIn("Save", res["analysis"])
        self.assertEqual(res["usage"]["input_tokens"], 450)
        self.assertGreater(res["estimated_cost_usd"], 0.0)
        call_msgs = mock_client.converse.call_args.kwargs["messages"]
        self.assertEqual(call_msgs[0]["role"], "user")
        self.assertIn("image", call_msgs[0]["content"][0])
        self.assertEqual(call_msgs[0]["content"][1]["text"], "What button is green?")

        # Throttling triggers honest failure + cooldown without silent model switch
        mock_err_client = MagicMock()
        mock_err_client.converse.side_effect = ClientError(
            {"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}},
            "Converse",
        )
        b_err = BedrockClaudeBackend(boto3_client=mock_err_client, region="ap-south-1")
        fail = b_err.analyze_image("Inspect", png)
        self.assertFalse(fail["success"])
        self.assertEqual(fail["error_type"], "rate_limit")
        self.assertFalse(b_err.available())

    def test_04_bedrock_tool_loop_attaches_tool_screenshots_and_deduplicates(self):
        shot1 = _create_test_png(self.tmp / "s1.png", size=(1024, 640), accent=(200, 40, 40))
        shot1_dup = _create_test_png(self.tmp / "s1_dup.png", size=(1024, 640), accent=(200, 40, 40))
        shot2 = _create_test_png(self.tmp / "s2.png", size=(1024, 640), accent=(40, 200, 80))

        def take_screenshot() -> Dict[str, Any]:
            """Capture screen."""
            return {}

        mock_client = MagicMock()
        mock_client.converse.side_effect = [
            {
                "output": {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t1", "name": "take_screenshot", "input": {}}}]}},
                "stopReason": "tool_use",
                "usage": {"inputTokens": 200, "outputTokens": 20},
            },
            {
                "output": {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t2", "name": "take_screenshot", "input": {}}}]}},
                "stopReason": "tool_use",
                "usage": {"inputTokens": 300, "outputTokens": 20},
            },
            {
                "output": {"message": {"role": "assistant", "content": [{"toolUse": {"toolUseId": "t3", "name": "take_screenshot", "input": {}}}]}},
                "stopReason": "tool_use",
                "usage": {"inputTokens": 320, "outputTokens": 20},
            },
            {
                "output": {"message": {"role": "assistant", "content": [{"text": "Saw initial screen and updated green state."}]}},
                "stopReason": "end_turn",
                "usage": {"inputTokens": 380, "outputTokens": 25},
            },
        ]

        shots = [shot1, shot1_dup, shot2]
        def fake_exec(name, args):
            return {"success": True, "filepath": str(shots.pop(0))}

        backend = BedrockClaudeBackend(boto3_client=mock_client)
        res = backend.run_tool_loop("Watch screen changes", "You are TARS.", [take_screenshot], fake_exec, max_iterations=6)
        self.assertTrue(res["success"])
        # Turn 2: shot1 image attached inside toolResult
        tr1 = mock_client.converse.call_args_list[1].kwargs["messages"][2]["content"][0]["toolResult"]["content"]
        self.assertTrue(any("image" in blk for blk in tr1))
        self.assertTrue(tr1[0]["json"].get("vision_image_attached"))
        # Turn 3: identical pixel content deduplicated -> no redundant image block
        tr2 = mock_client.converse.call_args_list[2].kwargs["messages"][4]["content"][0]["toolResult"]["content"]
        self.assertFalse(any("image" in blk for blk in tr2))
        self.assertTrue(tr2[0]["json"].get("vision_image_unchanged_deduped"))
        # Turn 4: modified shot2 re-attaches new image block
        tr3 = mock_client.converse.call_args_list[3].kwargs["messages"][6]["content"][0]["toolResult"]["content"]
        self.assertTrue(any("image" in blk for blk in tr3))

    def test_05_text_only_providers_refuse_images_honestly(self):
        png = _create_test_png(self.tmp / "s.png", size=(640, 480))
        groq_llm = LLMProvider(provider="groq", model="openai/gpt-oss-20b")
        groq_llm.client = MagicMock()
        self.assertFalse(groq_llm.supports_vision())

        img_res = groq_llm.analyze_image("Describe", png)
        self.assertFalse(img_res["success"])
        self.assertEqual(img_res["error_type"], "vision_unsupported")
        groq_llm.client.chat.completions.create.assert_not_called()

        loop_res = groq_llm.run_tool_agent_loop("Check screen", "Sys", [], lambda n, a: {}, image_paths=[str(png)])
        self.assertFalse(loop_res["success"])
        self.assertEqual(loop_res["error_type"], "vision_unsupported")
        groq_llm.client.chat.completions.create.assert_not_called()

    def test_06_parse_visual_scene_structured_and_fallback(self):
        fenced = """```json
        {
          "screen_summary": "Save dialog visible over Notepad.",
          "active_window": "Notepad",
          "visible_windows": ["Untitled - Notepad"],
          "application_state": "save_prompt",
          "recognized_controls": [{"label": "Save", "kind": "button", "location": "bottom"}],
          "dialogs_or_errors": ["Do you want to save changes?"],
          "unexpected_screen": true,
          "recommended_next_action": {"action_type": "confirm_with_user", "target": "Save", "reason": "Dialog needs choice"},
          "confidence": "high"
        }
        ```"""
        parsed = parse_visual_scene(fenced)
        self.assertTrue(parsed["structured"])
        self.assertEqual(parsed["active_window"], "Notepad")
        self.assertTrue(parsed["unexpected_screen"])
        self.assertEqual(parsed["recommended_next_action"]["action_type"], "confirm_with_user")

        plain = parse_visual_scene("I see a desktop wallpaper.")
        self.assertFalse(plain["structured"])
        self.assertEqual(plain["screen_summary"], "I see a desktop wallpaper.")


class TestPhase6VisionStage2(unittest.TestCase):
    """Covers inspect_screen/describe_screen routing, no silent Bedrock, and multimodal orchestrator loops."""

    def setUp(self):
        _clear_image_cache()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        _clear_image_cache()
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    def test_07_inspect_screen_groq_default_skips_silent_bedrock_and_uses_uia(self):
        from tools.gui_tools import inspect_screen

        shot = _create_test_png(self.tmp / "desktop.png", size=(1280, 720))

        def _fake_llm_provider(provider=None, model=None, **kwargs):
            if str(provider).lower() == "bedrock":
                raise AssertionError("inspect_screen must NEVER silently instantiate Bedrock under Groq default!")
            probe = MagicMock()
            probe.capabilities.return_value = detect_vision_capability(provider or "groq", model or "openai/gpt-oss-20b")
            return probe

        with patch.dict(
            os.environ,
            {
                "AI_PROVIDER": "groq",
                "GEMINI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
                "TARS_ALLOW_BEDROCK_VISION": "",
            },
            clear=False,
        ), patch("tools.gui_tools.take_screenshot", return_value={"success": True, "filepath": str(shot)}), patch(
            "tools.gui_tools.get_screen_dimensions", return_value={"width": 1280, "height": 720}
        ), patch("tools.gui_tools.get_mouse_position", return_value={"x": 100, "y": 200}), patch(
            "tools.ui_automation.get_active_window", return_value={"success": True, "title": "Untitled - Notepad"}
        ), patch(
            "tools.ui_automation.get_ui_elements",
            return_value={"success": True, "elements": [{"name": "File"}, {"name": "Edit"}, {"name": "Text Editor"}]},
        ), patch("core.llm_provider.LLMProvider", side_effect=_fake_llm_provider):
            res = inspect_screen("What is open right now?")

        self.assertTrue(res["success"])
        self.assertFalse(res["vision_used"])
        self.assertIsNone(res["vision_provider"])
        self.assertIn("Visible controls: File, Edit, Text Editor.", res["description"])
        self.assertTrue(res["capabilities_checked"])
        self.assertFalse(res["capabilities_checked"][0]["supports_vision"])

    def test_08_describe_screen_bedrock_routes_natively_with_structured_scene(self):
        from tools.gui_tools import describe_screen

        shot = _create_test_png(self.tmp / "dialog.png", size=(1600, 900))
        structured_json = json.dumps(
            {
                "screen_summary": "Notepad Save confirmation dialog is focused.",
                "active_window": "Notepad",
                "visible_windows": ["Untitled - Notepad", "Notepad Save Dialog"],
                "application_state": "modal_confirmation",
                "recognized_controls": [
                    {"label": "Save", "kind": "button", "location": "bottom_center"},
                    {"label": "Don't Save", "kind": "button", "location": "bottom_center"},
                ],
                "dialogs_or_errors": ["Do you want to save changes to Untitled?"],
                "unexpected_screen": True,
                "recommended_next_action": {
                    "action_type": "confirm_with_user",
                    "target": "Save",
                    "reason": "Confirmation prompt requires user choice.",
                },
                "confidence": "high",
            }
        )

        probe = MagicMock()
        probe.capabilities.return_value = detect_vision_capability("bedrock", BEDROCK_DEFAULT_MODEL)
        probe.available.return_value = True
        probe.analyze_image.return_value = {
            "success": True,
            "provider": "bedrock",
            "analysis": structured_json,
            "usage": {"input_tokens": 350, "output_tokens": 90, "total_tokens": 440},
            "estimated_cost_usd": 0.004,
            "latency_ms": 120.5,
        }

        with patch.dict(os.environ, {"AI_PROVIDER": "bedrock"}, clear=False), patch(
            "tools.gui_tools.take_screenshot", return_value={"success": True, "filepath": str(shot)}
        ), patch("tools.gui_tools.get_screen_dimensions", return_value={"width": 1600, "height": 900}), patch(
            "tools.gui_tools.get_mouse_position", return_value={"x": 400, "y": 300}
        ), patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Notepad"}), patch(
            "core.llm_provider.LLMProvider", return_value=probe
        ):
            res = describe_screen("Check if a save dialog appeared", structured=True, vision_provider="bedrock")

        self.assertTrue(res["success"])
        self.assertTrue(res["vision_used"])
        self.assertEqual(res["vision_provider"], "bedrock")
        self.assertEqual(res["description"], "Notepad Save confirmation dialog is focused.")
        self.assertTrue(res["visual_scene"]["structured"])
        self.assertEqual(res["visual_scene"]["application_state"], "modal_confirmation")
        self.assertTrue(res["visual_scene"]["unexpected_screen"])
        self.assertEqual(res["usage"]["input_tokens"], 350)
        self.assertEqual(res["estimated_cost_usd"], 0.004)
        self.assertEqual(res["image"]["width"], 1280)
        probe.analyze_image.assert_called_once()

    def test_09_multimodal_orchestrator_skips_nested_vision_and_text_fallbacks(self):
        from core.orchestrator import TaskOrchestrator
        from core.vision import is_in_multimodal_tool_loop
        from tools.gui_tools import inspect_screen

        shot = _create_test_png(self.tmp / "loop_shot.png", size=(1024, 768))

        fake_agent = MagicMock()
        fake_agent.system_prompt = "You are TARS."
        fake_agent.whatsapp_state = None
        fake_agent.tool_registry = {"inspect_screen": inspect_screen}
        fake_agent.memory = MagicMock()
        fake_agent.memory.get_recent_messages.return_value = []
        fake_agent.memory.get_all_preferences.return_value = {}

        primary_llm = MagicMock()
        primary_llm.provider = "bedrock"
        primary_llm.available.return_value = True
        primary_llm.supports_vision.return_value = True

        observed_inside_loop: Dict[str, Any] = {}

        def _fake_loop(**kwargs):
            observed_inside_loop["loop_active"] = is_in_multimodal_tool_loop()
            observed_inside_loop["image_paths"] = kwargs.get("image_paths")
            with patch(
                "tools.gui_tools.take_screenshot", return_value={"success": True, "filepath": str(shot)}
            ), patch("tools.gui_tools.get_screen_dimensions", return_value={"width": 1024, "height": 768}), patch(
                "tools.gui_tools.get_mouse_position", return_value={"x": 10, "y": 20}
            ), patch(
                "tools.ui_automation.get_active_window", return_value={"success": True, "title": "Calculator"}
            ), patch(
                "tools.ui_automation.get_ui_elements", return_value={"success": True, "elements": [{"name": "Equals"}]}
            ):
                observed_inside_loop["tool_res"] = inspect_screen()
            return {"success": True, "response": "Calculator is visible.", "steps": [{"tool": "inspect_screen"}]}

        primary_llm.run_tool_agent_loop.side_effect = _fake_loop

        with patch("core.orchestrator.LLMProvider", return_value=primary_llm):
            orch = TaskOrchestrator(fake_agent)
            orch.llm = primary_llm
        self.assertFalse(is_in_multimodal_tool_loop())
        out = orch.run_orchestrated_task("Look at the Calculator screen", image_paths=[str(shot)])
        self.assertFalse(is_in_multimodal_tool_loop())

        self.assertTrue(out["success"])
        self.assertTrue(observed_inside_loop["loop_active"])
        self.assertEqual(observed_inside_loop["image_paths"], [str(shot)])
        self.assertEqual(observed_inside_loop["tool_res"]["vision_mode"], "attached_to_active_llm")
        self.assertFalse(observed_inside_loop["tool_res"]["vision_used"])

        # Now verify fallback skips text-only providers when image_paths is provided
        failing_primary = MagicMock()
        failing_primary.provider = "bedrock"
        failing_primary.available.return_value = True
        failing_primary.supports_vision.return_value = True
        failing_primary.run_tool_agent_loop.return_value = {
            "success": False,
            "response": "Bedrock rate limit",
            "error": "rate_limit",
            "steps": [],
        }
        failing_primary.unavailable_reason.return_value = "rate_limit"

        text_only_fb = MagicMock()
        text_only_fb.provider = "nvidia"
        text_only_fb.available.return_value = True
        text_only_fb.supports_vision.return_value = False

        with patch("core.orchestrator.LLMProvider", return_value=failing_primary):
            orch2 = TaskOrchestrator(fake_agent)
            orch2.llm = failing_primary
        with patch.object(orch2, "_get_fallback_providers", return_value=[text_only_fb]):
            fail_out = orch2.run_orchestrated_task("Inspect this image", image_paths=[str(shot)])

        self.assertFalse(fail_out["success"])
        text_only_fb.run_tool_agent_loop.assert_not_called()

    def test_10_invalid_image_preserves_offline_uia_fallback_and_no_omniroute_refs(self):
        import tools.gui_tools as gui_tools
        import core.llm_provider as llm_provider

        zero_png = self.tmp / "empty.png"
        zero_png.write_bytes(b"")

        self.assertFalse(hasattr(gui_tools, "_try_omniroute_vision"))
        self.assertFalse(hasattr(llm_provider, "get_omniroute_api_key"))

        with patch.dict(
            os.environ,
            {
                "AI_PROVIDER": "bedrock",
                "GEMINI_API_KEY": "",
                "OPENROUTER_API_KEY": "",
                "TARS_ALLOW_BEDROCK_VISION": "1",
            },
            clear=False,
        ), patch("tools.gui_tools.take_screenshot", return_value={"success": True, "filepath": str(zero_png)}), patch(
            "tools.gui_tools.get_screen_dimensions", return_value={"width": 1920, "height": 1080}
        ), patch("tools.gui_tools.get_mouse_position", return_value={"x": 0, "y": 0}), patch(
            "tools.ui_automation.get_active_window", return_value={"success": True, "title": "Desktop"}
        ), patch(
            "tools.ui_automation.get_ui_elements", return_value={"success": True, "elements": [{"name": "Taskbar"}]}
        ), patch("core.llm_provider.LLMProvider") as mock_llm_cls:
            res = gui_tools.inspect_screen()

        self.assertTrue(res["success"])
        self.assertFalse(res["vision_used"])
        self.assertNotIn("image", res)
        self.assertTrue(res.get("vision_errors"))
        self.assertIn("empty", res["vision_errors"][0].lower())
        self.assertIn("Visible controls: Taskbar.", res["description"])
        mock_llm_cls.assert_not_called()


class TestPhase6VisionStage3(unittest.TestCase):
    """Covers closed-loop visual desktop controller, diff verification, safety gates, and recovery."""

    def setUp(self):
        _clear_image_cache()
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)

    def tearDown(self):
        _clear_image_cache()
        try:
            self._tmpdir.cleanup()
        except Exception:
            pass

    def test_11_compute_image_diff_ratio_detects_change_and_rejects_bad_files(self):
        from core.visual_agent import compute_image_diff_ratio

        shot_a = _create_test_png(self.tmp / "before.png", size=(800, 600), label_box=(50, 50, 200, 120))
        shot_a_copy = self.tmp / "before_copy.png"
        shot_a_copy.write_bytes(shot_a.read_bytes())

        same = compute_image_diff_ratio(shot_a, shot_a_copy)
        self.assertTrue(same["success"])
        self.assertTrue(same["identical_bytes"])
        self.assertFalse(same["screen_changed"])
        self.assertEqual(same["changed_pixel_ratio"], 0.0)

        shot_b = _create_test_png(
            self.tmp / "after.png",
            size=(800, 600),
            bg=(245, 245, 248),
            accent=(220, 60, 60),
            label_box=(150, 150, 680, 480),
        )
        changed = compute_image_diff_ratio(shot_a, shot_b)
        self.assertTrue(changed["success"])
        self.assertFalse(changed["identical_bytes"])
        self.assertTrue(changed["screen_changed"])
        self.assertGreater(changed["changed_pixel_ratio"], 0.1)
        self.assertGreater(changed["mean_abs_diff"], 10.0)

        missing = compute_image_diff_ratio(shot_a, self.tmp / "missing.png")
        self.assertFalse(missing["success"])
        self.assertFalse(missing["screen_changed"])

        empty = self.tmp / "zero.png"
        empty.write_bytes(b"")
        zero_res = compute_image_diff_ratio(shot_a, empty)
        self.assertFalse(zero_res["success"])
        self.assertFalse(zero_res["screen_changed"])

    def test_12_visual_controller_closed_loop_focus_recovery_and_verification(self):
        from core.visual_agent import VisualDesktopController

        s1 = _create_test_png(self.tmp / "s1.png", size=(800, 600), label_box=(20, 20, 120, 80))
        s2 = _create_test_png(self.tmp / "s2.png", size=(800, 600), label_box=(20, 20, 120, 80))
        s3 = _create_test_png(self.tmp / "s3.png", size=(800, 600), bg=(240, 244, 248), label_box=(100, 100, 700, 500))

        shots = iter([s1, s2, s3])
        windows = iter(["Desktop", "Desktop", "Desktop", "Untitled - Notepad"])
        analyzer_responses = iter([
            # Attempt 1 plan: click window area
            {
                "analysis": json.dumps({
                    "screen_summary": "Desktop visible; Notepad minimized.",
                    "active_window": "Desktop",
                    "dialogs_or_errors": [],
                    "unexpected_screen": False,
                    "goal_achieved": False,
                    "recommended_next_action": {"action_type": "click_coordinate", "args": {"x": 200, "y": 200}},
                }),
                "usage": {"input_tokens": 300, "output_tokens": 40, "total_tokens": 340},
                "estimated_cost_usd": 0.002,
                "latency_ms": 90.0,
            },
            # Attempt 1 verify: click missed, focus not changed -> suggest focus_window recovery
            {
                "analysis": json.dumps({
                    "screen_summary": "Still Desktop; click did not focus Notepad.",
                    "active_window": "Desktop",
                    "dialogs_or_errors": [],
                    "unexpected_screen": False,
                    "goal_achieved": False,
                    "recommended_next_action": {"action_type": "focus_window", "args": {"title": "Notepad"}},
                }),
                "usage": {"input_tokens": 300, "output_tokens": 40, "total_tokens": 340},
                "estimated_cost_usd": 0.002,
                "latency_ms": 95.0,
            },
            # Attempt 2 plan: switch to distinct recovery focus_window
            {
                "analysis": json.dumps({
                    "screen_summary": "Desktop active; focusing Notepad explicitly.",
                    "active_window": "Desktop",
                    "dialogs_or_errors": [],
                    "unexpected_screen": False,
                    "goal_achieved": False,
                    "recommended_next_action": {"action_type": "focus_window", "args": {"title": "Notepad"}},
                }),
                "usage": {"input_tokens": 300, "output_tokens": 40, "total_tokens": 340},
                "estimated_cost_usd": 0.002,
                "latency_ms": 88.0,
            },
            # Attempt 2 verify: Notepad is active and screen changed -> goal_achieved!
            {
                "analysis": json.dumps({
                    "screen_summary": "Untitled - Notepad is focused in foreground.",
                    "active_window": "Untitled - Notepad",
                    "dialogs_or_errors": [],
                    "unexpected_screen": False,
                    "goal_achieved": True,
                    "recommended_next_action": {"action_type": "goal_achieved", "args": {}},
                }),
                "usage": {"input_tokens": 310, "output_tokens": 45, "total_tokens": 355},
                "estimated_cost_usd": 0.0021,
                "latency_ms": 92.0,
            },
        ])
        executed = []

        def _exec(action_type, args):
            executed.append((action_type, args))
            return {"success": True, "action": action_type}

        controller = VisualDesktopController(
            max_attempts=3,
            settle_seconds=0.0,
            screenshot_fn=lambda _lbl: {"success": True, "filepath": str(next(shots))},
            active_window_fn=lambda: {"success": True, "title": next(windows)},
            scene_analyzer=lambda _img, _prompt: next(analyzer_responses),
            action_executor=_exec,
        )
        res = controller.run("Focus Notepad window")

        self.assertTrue(res["success"])
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["attempts"], 2)
        self.assertEqual(res["vision_calls"], 4)
        self.assertEqual(executed, [("click_coordinate", {"x": 200, "y": 200}), ("focus_window", {"title": "Notepad"})])
        self.assertTrue(res["diff"]["screen_changed"])
        self.assertAlmostEqual(res["total_cost_usd"], 0.0081, places=5)
        self.assertEqual(res["total_usage"]["input_tokens"], 1210)

    def test_13_visual_controller_halts_on_unexpected_dialog_unsafe_action_and_loops(self):
        from core.visual_agent import VisualDesktopController

        s1 = _create_test_png(self.tmp / "modal.png", size=(640, 480))
        executed = []

        # Case A: unexpected Save confirmation dialog halts without acting
        ctrl_modal = VisualDesktopController(
            max_attempts=3,
            settle_seconds=0.0,
            screenshot_fn=lambda _lbl: {"success": True, "filepath": str(s1)},
            active_window_fn=lambda: {"success": True, "title": "Notepad"},
            scene_analyzer=lambda _img, _prompt: {
                "analysis": json.dumps({
                    "screen_summary": "Save confirmation modal appeared.",
                    "dialogs_or_errors": ["Do you want to save changes to Untitled?"],
                    "unexpected_screen": True,
                    "goal_achieved": False,
                    "recommended_next_action": {"action_type": "click_coordinate", "args": {"x": 300, "y": 300}},
                })
            },
            action_executor=lambda a, b: executed.append((a, b)) or {"success": True},
        )
        res_modal = ctrl_modal.run("Close editor")
        self.assertFalse(res_modal["success"])
        self.assertEqual(res_modal["status"], "halted_unexpected_screen")
        self.assertTrue(res_modal["requires_confirmation"])
        self.assertEqual(executed, [])

        # Case B: unsafe tool recommendation outside SAFE_VISUAL_ACTIONS is blocked
        ctrl_unsafe = VisualDesktopController(
            max_attempts=3,
            settle_seconds=0.0,
            screenshot_fn=lambda _lbl: {"success": True, "filepath": str(s1)},
            active_window_fn=lambda: {"success": True, "title": "Explorer"},
            scene_analyzer=lambda _img, _prompt: {
                "analysis": json.dumps({
                    "screen_summary": "Folder open.",
                    "dialogs_or_errors": [],
                    "unexpected_screen": False,
                    "goal_achieved": False,
                    "recommended_next_action": {"action_type": "delete_file_or_folder", "args": {"path": "C:/temp"}},
                })
            },
            action_executor=lambda a, b: executed.append((a, b)) or {"success": True},
        )
        res_unsafe = ctrl_unsafe.run("Clean folder")
        self.assertFalse(res_unsafe["success"])
        self.assertEqual(res_unsafe["status"], "awaiting_confirmation")
        self.assertTrue(res_unsafe["requires_confirmation"])
        self.assertEqual(executed, [])

        # Case C: identical click recommended twice aborts blind retry
        ctrl_loop = VisualDesktopController(
            max_attempts=3,
            settle_seconds=0.0,
            screenshot_fn=lambda _lbl: {"success": True, "filepath": str(s1)},
            active_window_fn=lambda: {"success": True, "title": "Notepad"},
            scene_analyzer=lambda _img, _prompt: {
                "analysis": json.dumps({
                    "screen_summary": "Same screen.",
                    "dialogs_or_errors": [],
                    "unexpected_screen": False,
                    "goal_achieved": False,
                    "recommended_next_action": {"action_type": "click_coordinate", "args": {"x": 50, "y": 50}},
                })
            },
            action_executor=lambda a, b: executed.append((a, b)) or {"success": True},
        )
        res_loop = ctrl_loop.run("Open menu")
        self.assertFalse(res_loop["success"])
        self.assertEqual(res_loop["status"], "stuck_repeated_action")
        self.assertEqual(len(executed), 1)

    def test_14_visual_verify_offline_diff_and_explicit_bedrock_multimodal(self):
        from core.visual_agent import visual_verify

        before = _create_test_png(self.tmp / "before_v.png", size=(800, 600), label_box=(40, 40, 140, 100))
        after = _create_test_png(
            self.tmp / "after_v.png",
            size=(800, 600),
            bg=(240, 240, 245),
            accent=(0, 120, 215),
            label_box=(120, 120, 640, 460),
        )

        # Offline Groq default must not silently call Bedrock
        with patch.dict(os.environ, {"AI_PROVIDER": "groq", "TARS_ALLOW_BEDROCK_VISION": ""}, clear=False), patch(
            "tools.ui_automation.get_active_window", return_value={"success": True, "title": "Untitled - Notepad"}
        ), patch("core.llm_provider.LLMProvider") as mock_llm_cls:
            offline = visual_verify(
                "Confirm Notepad opened",
                before_screenshot=str(before),
                after_screenshot=str(after),
                expected_window="Notepad",
            )
        self.assertTrue(offline["success"])
        self.assertTrue(offline["verified"])
        self.assertEqual(offline["verification_mode"], "deterministic_offline")
        self.assertFalse(offline["vision_used"])
        self.assertTrue(offline["window_matched"])
        self.assertTrue(offline["diff"]["screen_changed"])
        mock_llm_cls.assert_not_called()

        # Explicit Bedrock multimodal verification
        probe = MagicMock()
        probe.capabilities.return_value = detect_vision_capability("bedrock", BEDROCK_DEFAULT_MODEL)
        probe.available.return_value = True
        probe.analyze_image.return_value = {
            "success": True,
            "provider": "bedrock",
            "analysis": json.dumps({
                "screen_summary": "Notepad opened with blank document.",
                "active_window": "Untitled - Notepad",
                "dialogs_or_errors": [],
                "unexpected_screen": False,
                "goal_achieved": True,
                "confidence": "high",
            }),
            "usage": {"input_tokens": 280, "output_tokens": 55, "total_tokens": 335},
            "estimated_cost_usd": 0.0028,
            "latency_ms": 110.2,
        }
        with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "Untitled - Notepad"}), patch(
            "core.llm_provider.LLMProvider", return_value=probe
        ):
            online = visual_verify(
                "Confirm Notepad opened",
                before_screenshot=str(before),
                after_screenshot=str(after),
                expected_window="Notepad",
                vision_provider="bedrock",
            )
        self.assertTrue(online["success"])
        self.assertTrue(online["verified"])
        self.assertEqual(online["verification_mode"], "multimodal_vision")
        self.assertTrue(online["vision_used"])
        self.assertEqual(online["vision_provider"], "bedrock")
        self.assertTrue(online["visual_scene"]["goal_achieved"])
        self.assertEqual(online["estimated_cost_usd"], 0.0028)

    def test_15_run_visual_task_wired_and_gemini_adapter_dispatches_natively(self):
        from core.brain import TARSAgent
        from core.visual_agent import _analyze_with_vision_provider, run_visual_task

        with patch("core.brain.TARSAgent._init_llm_client"):
            agent = TARSAgent()
        self.assertIn("run_visual_task", agent.tool_registry)
        self.assertIn("run_visual_task", agent.orchestrator.MODEL_TOOL_NAMES)
        self.assertIn("run_visual_task", agent.orchestrator.INPUT_SCREEN_TOOL_NAMES)

        shot = _create_test_png(self.tmp / "gem.png", size=(800, 600))
        fake_resp = MagicMock(text='{"screen_summary": "Calculator active", "goal_achieved": true}')
        fake_client = MagicMock()
        fake_client.models.generate_content.return_value = fake_resp

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test_gem_key"}, clear=False), patch(
            "google.genai.Client", return_value=fake_client
        ):
            out = _analyze_with_vision_provider("gemini", str(shot), "Inspect screen")
        self.assertTrue(out["success"])
        self.assertTrue(out["provider"].startswith("gemini:"))
        self.assertIn("Calculator active", out["analysis"])

        with patch("core.visual_agent.VisualDesktopController.run", return_value={"success": True, "status": "completed"}) as mock_run:
            vr = run_visual_task("Click Save", max_attempts=2, vision_provider="bedrock")
        self.assertTrue(vr["success"])
        mock_run.assert_called_once_with("Click Save")


if __name__ == "__main__":
    unittest.main()
