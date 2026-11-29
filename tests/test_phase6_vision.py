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


if __name__ == "__main__":
    unittest.main()
