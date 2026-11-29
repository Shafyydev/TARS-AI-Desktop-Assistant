"""
Bounded Closed-Loop Visual Desktop Reasoning and Verification for TARS.

Provides quantitative screenshot diffing, strict action safety gating, bounded
recovery against unexpected dialogs/focus loss, and the ``visual_verify`` tool.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageChops

from core.vision import (
    STRUCTURED_SCREEN_PROMPT,
    detect_vision_capability,
    parse_visual_scene,
    prepare_image_payload,
)
from tools.verification import is_task_cancelled

logger = logging.getLogger("TARS.VisualAgent")

SAFE_VISUAL_ACTIONS = frozenset({
    "click_coordinate",
    "double_click",
    "right_click",
    "move_mouse",
    "type_text",
    "press_keys",
    "scroll_screen",
    "focus_window",
    "maximize_active_window",
    "minimize_active_window",
    "snap_window",
    "click_ui_element",
    "type_into_ui_element",
    "wait",
})

UNEXPECTED_MODAL_KEYWORDS = (
    "save changes",
    "do you want to save",
    "overwrite",
    "replace existing",
    "permanently delete",
    "delete file",
    "uninstall",
    "user account control",
    "do you want to allow this app",
    "security warning",
    "administrator permission",
    "enter password",
    "sign in",
    "verify your identity",
    "one-time password",
    "otp",
    "captcha",
)

VISUAL_ACTION_PLANNER_PROMPT = (
    "You are TARS Visual Desktop Controller. Inspect the screenshot carefully and decide the safest, "
    "minimal next action toward the goal. Never recommend clicking dangerous/destructive actions like "
    "Delete, Uninstall, Format, Purchase, Send Payment, or UAC Allow without user confirmation — return "
    'action_type "confirm_with_user" and unexpected_screen=true instead.\n\n'
    "Return ONLY valid JSON matching:\n"
    "{\n"
    '  "screen_summary": "concise summary of visible screen state",\n'
    '  "active_window": "active window title",\n'
    '  "visible_windows": ["window1"],\n'
    '  "application_state": "ready|loading|modal_confirmation|error|completed|unknown",\n'
    '  "recognized_controls": [{"label": "text", "kind": "button|input|menu|window", "location": "area"}],\n'
    '  "dialogs_or_errors": ["any warning, confirmation dialog, or error banner"],\n'
    '  "unexpected_screen": false,\n'
    '  "goal_achieved": false,\n'
    '  "recommended_next_action": {\n'
    '    "action_type": "goal_achieved|confirm_with_user|click_coordinate|double_click|right_click|type_text|press_keys|focus_window|click_ui_element|type_into_ui_element|scroll_screen|wait|none",\n'
    '    "args": {},\n'
    '    "target": "human label of control or window",\n'
    '    "reason": "short explanation"\n'
    "  },\n"
    '  "confidence": "high|medium|low"\n'
    "}"
)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def compute_image_diff_ratio(
    before_path: str | Path,
    after_path: str | Path,
    *,
    thumb_size: Tuple[int, int] = (64, 64),
    diff_threshold: int = 12,
) -> Dict[str, Any]:
    """
    Computes deterministic pixel change metrics between two screenshots.

    Uses 64x64 normalized grayscale thumbnails for speed (<5 ms) plus SHA-256 byte
    identity checks, rejecting missing or corrupted files without raising.
    """
    p_before = Path(str(before_path))
    p_after = Path(str(after_path))
    for label, p in (("before_screenshot", p_before), ("after_screenshot", p_after)):
        if not p.exists() or not p.is_file():
            return {
                "success": False,
                "screen_changed": False,
                "changed_pixel_ratio": 0.0,
                "mean_abs_diff": 0.0,
                "error": f"{label} not found: {p}",
            }
        if p.stat().st_size == 0:
            return {
                "success": False,
                "screen_changed": False,
                "changed_pixel_ratio": 0.0,
                "mean_abs_diff": 0.0,
                "error": f"{label} is empty (0 bytes): {p}",
            }

    try:
        sha_before = _file_sha256(p_before)
        sha_after = _file_sha256(p_after)
        if sha_before == sha_after:
            return {
                "success": True,
                "identical_bytes": True,
                "before_sha256": sha_before,
                "after_sha256": sha_after,
                "changed_pixel_ratio": 0.0,
                "mean_abs_diff": 0.0,
                "screen_changed": False,
            }

        with Image.open(p_before) as img_a, Image.open(p_after) as img_b:
            gray_a = img_a.convert("L").resize(thumb_size, Image.Resampling.BILINEAR)
            gray_b = img_b.convert("L").resize(thumb_size, Image.Resampling.BILINEAR)
            diff_img = ImageChops.difference(gray_a, gray_b)
            # PIL get_flattened_data preferred in newer versions, fallback to getdata for Pillow 10.x
            pixels = list(
                diff_img.get_flattened_data()
                if hasattr(diff_img, "get_flattened_data")
                else diff_img.getdata()
            )
    except Exception as exc:
        return {
            "success": False,
            "screen_changed": False,
            "changed_pixel_ratio": 0.0,
            "mean_abs_diff": 0.0,
            "error": f"Image diff failed: {str(exc)[:140]}",
        }

    total = len(pixels) or 1
    changed_count = sum(1 for px in pixels if px > diff_threshold)
    ratio = round(changed_count / total, 4)
    mean_diff = round(sum(pixels) / total, 3)
    screen_changed = bool(ratio >= 0.004 or mean_diff >= 1.5)
    return {
        "success": True,
        "identical_bytes": False,
        "before_sha256": sha_before,
        "after_sha256": sha_after,
        "changed_pixel_ratio": ratio,
        "mean_abs_diff": mean_diff,
        "screen_changed": screen_changed,
    }


def _contains_sensitive_modal_signal(scene: Dict[str, Any]) -> Optional[str]:
    """Returns matching sensitive dialog phrase if confirmation is required."""
    texts: List[str] = []
    for item in scene.get("dialogs_or_errors") or []:
        if item:
            texts.append(str(item))
    summary = str(scene.get("screen_summary") or "")
    if summary and scene.get("application_state") in {"modal_confirmation", "error", "auth_prompt"}:
        texts.append(summary)
    rec = scene.get("recommended_next_action") or {}
    if isinstance(rec, dict) and rec.get("reason"):
        texts.append(str(rec["reason"]))

    combined = " ".join(texts).lower()
    for kw in UNEXPECTED_MODAL_KEYWORDS:
        if kw in combined:
            return kw
    if scene.get("unexpected_screen"):
        return str((scene.get("dialogs_or_errors") or ["Unexpected dialog or screen change"])[0])
    return None


def _normalize_action(rec: Any) -> Tuple[str, Dict[str, Any]]:
    """Normalizes structured recommended_next_action dicts into (action_type, args)."""
    if not isinstance(rec, dict):
        return "none", {}
    action_type = str(rec.get("action_type") or "none").strip().lower()
    raw_args = rec.get("args") if isinstance(rec.get("args"), dict) else {}
    args = dict(raw_args)

    # Support shorthand keys directly on recommended_next_action
    if action_type in {"click_coordinate", "double_click", "right_click", "move_mouse"}:
        for k in ("x", "y"):
            if k not in args and k in rec:
                args[k] = rec[k]
    elif action_type == "type_text":
        if "text" not in args and "text" in rec:
            args["text"] = rec["text"]
    elif action_type == "press_keys":
        if "keys" not in args and "keys" in rec:
            args["keys"] = rec["keys"]
    elif action_type == "scroll_screen":
        if "clicks" not in args and "clicks" in rec:
            args["clicks"] = rec["clicks"]
    elif action_type == "focus_window":
        if "title" not in args:
            args["title"] = rec.get("title") or rec.get("target") or ""
    elif action_type == "click_ui_element":
        if "name" not in args:
            args["name"] = rec.get("name") or rec.get("target") or ""
    elif action_type == "type_into_ui_element":
        if "name" not in args:
            args["name"] = rec.get("name") or rec.get("target") or ""
        if "text" not in args and "text" in rec:
            args["text"] = rec["text"]
    return action_type, args


def _resolve_active_vision_provider(explicit_provider: Optional[str] = None) -> Optional[str]:
    """
    Determines which configured vision provider is permitted without incurring silent paid charges.
    """
    from core.llm_provider import _load_llm_settings

    cfg = _load_llm_settings()
    configured_provider = str(cfg.get("provider") or "").strip().lower()
    configured_model = str(cfg.get("model") or "").strip()
    env_provider = (os.getenv("AI_PROVIDER") or "").strip().lower()
    active = (explicit_provider or env_provider or configured_provider or "groq").strip().lower()

    if active == "bedrock":
        allow = (
            explicit_provider == "bedrock"
            or env_provider == "bedrock"
            or configured_provider == "bedrock"
            or os.getenv("TARS_ALLOW_BEDROCK_VISION") == "1"
        )
        return "bedrock" if allow else None

    if active in {"gemini", "openrouter"}:
        return active

    cap = detect_vision_capability(active, configured_model or None)
    if cap.get("supports_vision"):
        return active
    return None


def _analyze_with_vision_provider(
    provider: str,
    image_path: str,
    prompt: str,
    *,
    max_tokens: int = 750,
    timeout: float = 35.0,
) -> Dict[str, Any]:
    """Dispatches single-image multimodal analysis across Bedrock, OpenAI-compatible VL, Gemini, or OpenRouter."""
    if provider == "gemini":
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if not api_key or api_key == "your_gemini_api_key_here":
            return {"success": False, "error_type": "provider_unavailable", "error": "GEMINI_API_KEY not configured."}
        prepared, prep_err = prepare_image_payload(image_path)
        if prepared is None:
            return {"success": False, "error_type": "invalid_image", "error": prep_err or "Invalid image file."}
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            cfg = None
            try:
                cfg = types.GenerateContentConfig(http_options=types.HttpOptions(timeout=int(timeout * 1000)))
            except Exception:
                pass
            for m in (
                os.getenv("GEMINI_VISION_MODEL"),
                "gemini-2.5-flash",
                "gemini-2.5-flash-lite",
                "gemini-3-flash-preview",
            ):
                if not m or not detect_vision_capability("gemini", m)["supports_vision"]:
                    continue
                t0 = time.perf_counter()
                try:
                    resp = client.models.generate_content(
                        model=m,
                        contents=[types.Part.from_bytes(data=prepared.data, mime_type=prepared.mime_type), prompt],
                        config=cfg,
                    )
                    if resp and getattr(resp, "text", None):
                        return {
                            "success": True,
                            "provider": f"gemini:{m}",
                            "analysis": resp.text.strip(),
                            "usage": {},
                            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        }
                except Exception:
                    continue
            return {"success": False, "error_type": "vision_failed", "error": "All Gemini vision candidates failed."}
        except Exception as exc:
            return {"success": False, "error_type": "vision_failed", "error": f"gemini: {str(exc)[:100]}"}

    if provider == "openrouter":
        or_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
        if not or_key or or_key == "your_openrouter_api_key_here":
            return {"success": False, "error_type": "provider_unavailable", "error": "OPENROUTER_API_KEY not configured."}
        model = os.getenv("OPENROUTER_MODEL") or "google/gemini-2.5-flash"
        cap = detect_vision_capability("openrouter", model)
        if not cap.get("supports_vision"):
            return {"success": False, "error_type": "vision_unsupported", "error": cap.get("reason") or "Model not multimodal."}
        prepared, prep_err = prepare_image_payload(image_path)
        if prepared is None:
            return {"success": False, "error_type": "invalid_image", "error": prep_err or "Invalid image file."}
        t0 = time.perf_counter()
        try:
            from openai import OpenAI

            client = OpenAI(
                base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
                api_key=or_key,
            )
            resp = client.chat.completions.create(
                model=model,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": prepared.to_data_uri()}},
                    ],
                }],
                max_tokens=max_tokens,
                timeout=timeout,
            )
            if resp.choices and resp.choices[0].message.content:
                return {
                    "success": True,
                    "provider": f"openrouter:{model}",
                    "analysis": resp.choices[0].message.content.strip(),
                    "usage": {},
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                }
            return {"success": False, "error_type": "empty_response", "error": "OpenRouter returned empty vision output."}
        except Exception as exc:
            return {"success": False, "error_type": "vision_failed", "error": f"openrouter: {str(exc)[:100]}"}

    from core.llm_provider import LLMProvider

    llm = LLMProvider(provider=provider)
    cap = llm.capabilities()
    if not cap.get("supports_vision"):
        return {
            "success": False,
            "error_type": "vision_unsupported",
            "error": cap.get("reason") or f"Provider '{provider}' cannot inspect screenshots.",
        }
    if not llm.available():
        return {
            "success": False,
            "error_type": "provider_unavailable",
            "error": llm.unavailable_reason() or f"Provider '{provider}' unavailable.",
        }
    out = llm.analyze_image(prompt=prompt, image_path=image_path, max_tokens=max_tokens, timeout=timeout)
    if not out.get("success"):
        return {
            "success": False,
            "error_type": out.get("error_type") or "vision_failed",
            "error": out.get("error") or out.get("response") or "Vision analysis failed.",
            "latency_ms": out.get("latency_ms"),
            "provider": provider,
        }
    return {
        "success": True,
        "analysis": str(out.get("analysis") or ""),
        "usage": dict(out.get("usage") or {}),
        "estimated_cost_usd": out.get("estimated_cost_usd"),
        "latency_ms": out.get("latency_ms"),
        "provider": str(out.get("provider") or provider),
    }


class VisualDesktopController:
    """
    Executes bounded closed-loop visual automation:
    Screenshot -> Scene analysis -> Safety-gated desktop action -> Settle -> New screenshot -> Verification.
    """

    def __init__(
        self,
        *,
        agent: Optional[Any] = None,
        vision_provider: Optional[str] = None,
        max_attempts: int = 3,
        settle_seconds: float = 0.25,
        action_executor: Optional[Callable[[str, Dict[str, Any]], Dict[str, Any]]] = None,
        scene_analyzer: Optional[Callable[[str, str], Dict[str, Any]]] = None,
        screenshot_fn: Optional[Callable[[Optional[str]], Dict[str, Any]]] = None,
        active_window_fn: Optional[Callable[[], Dict[str, Any]]] = None,
    ):
        self.agent = agent
        self.vision_provider = vision_provider
        self.max_attempts = max(1, min(int(max_attempts), 6))
        self.settle_seconds = max(0.0, min(float(settle_seconds), 2.0))
        self._custom_action_executor = action_executor
        self._custom_scene_analyzer = scene_analyzer
        self._custom_screenshot_fn = screenshot_fn
        self._custom_active_window_fn = active_window_fn

    def _capture_screenshot(self, label: str) -> Dict[str, Any]:
        if self._custom_screenshot_fn is not None:
            return self._custom_screenshot_fn(label)
        from tools.gui_tools import take_screenshot

        return take_screenshot(f"visual_loop_{label}_{int(time.time() * 1000)}.png")

    def _get_active_window_title(self) -> str:
        if self._custom_active_window_fn is not None:
            res = self._custom_active_window_fn()
        else:
            from tools.ui_automation import get_active_window

            res = get_active_window()
        if isinstance(res, dict) and res.get("success") and res.get("title"):
            return str(res["title"])
        return "Desktop"

    def _analyze_scene(self, image_path: str, prompt: str) -> Dict[str, Any]:
        if self._custom_scene_analyzer is not None:
            out = self._custom_scene_analyzer(image_path, prompt)
            if isinstance(out, dict):
                if "visual_scene" in out and isinstance(out["visual_scene"], dict):
                    scene = dict(out["visual_scene"])
                elif "analysis" in out and isinstance(out["analysis"], str):
                    scene = parse_visual_scene(out["analysis"])
                elif "screen_summary" in out or "recommended_next_action" in out:
                    scene = dict(out)
                else:
                    scene = parse_visual_scene(json.dumps(out))
                return {
                    "success": bool(out.get("success", True)),
                    "scene": scene,
                    "usage": dict(out.get("usage") or {}),
                    "estimated_cost_usd": out.get("estimated_cost_usd"),
                    "latency_ms": out.get("latency_ms"),
                    "provider": out.get("provider") or "custom",
                    "error": out.get("error"),
                }
            return {"success": False, "error": "Invalid scene analyzer response."}

        provider = _resolve_active_vision_provider(self.vision_provider)
        if not provider:
            return {
                "success": False,
                "error_type": "vision_unavailable",
                "error": (
                    "No multimodal vision provider is active for autonomous screen control. "
                    "Switch AI_PROVIDER to a vision-capable model (e.g. bedrock or gemini) or pass vision_provider."
                ),
            }

        out = _analyze_with_vision_provider(provider, image_path, prompt, max_tokens=750, timeout=35.0)
        if not out.get("success"):
            return out
        scene = parse_visual_scene(str(out.get("analysis") or ""))
        return {
            "success": True,
            "scene": scene,
            "usage": dict(out.get("usage") or {}),
            "estimated_cost_usd": out.get("estimated_cost_usd"),
            "latency_ms": out.get("latency_ms"),
            "provider": out.get("provider") or provider,
        }

    def _execute_safe_action(self, action_type: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if action_type == "confirm_with_user":
            return {
                "success": False,
                "requires_confirmation": True,
                "error": "Visual planner requested explicit user confirmation before proceeding.",
            }
        if action_type not in SAFE_VISUAL_ACTIONS:
            return {
                "success": False,
                "requires_confirmation": True,
                "error": (
                    f"Action '{action_type}' is outside the safe visual desktop allowlist and "
                    "requires explicit user confirmation."
                ),
            }

        if self._custom_action_executor is not None:
            return dict(self._custom_action_executor(action_type, args) or {})

        if action_type == "wait":
            secs = min(max(float(args.get("seconds", 0.5)), 0.05), 3.0)
            time.sleep(secs)
            return {"success": True, "waited_seconds": secs}

        if self.agent is not None and hasattr(self.agent, "execute_tool"):
            res = self.agent.execute_tool(action_type, args)
            return res if isinstance(res, dict) else {"success": True, "result": res}

        from tools import gui_tools, interaction_tools, os_tools, ui_automation

        dispatch = {
            "click_coordinate": gui_tools.click_coordinate,
            "double_click": gui_tools.double_click,
            "right_click": gui_tools.right_click,
            "move_mouse": gui_tools.move_mouse,
            "type_text": gui_tools.type_text,
            "press_keys": gui_tools.press_keys,
            "scroll_screen": gui_tools.scroll_screen,
            "focus_window": gui_tools.focus_window,
            "maximize_active_window": gui_tools.maximize_active_window,
            "minimize_active_window": gui_tools.minimize_active_window,
            "snap_window": os_tools.snap_window,
            "click_ui_element": ui_automation.click_ui_element,
            "type_into_ui_element": ui_automation.type_into_ui_element,
        }
        fn = dispatch.get(action_type)
        if fn is None:
            # Defensive fallback for future allowlisted interaction helpers
            fn = getattr(interaction_tools, action_type, None)
        if fn is None:
            return {"success": False, "error": f"No handler registered for '{action_type}'."}
        res = fn(**args)
        return res if isinstance(res, dict) else {"success": True, "result": res}

    @staticmethod
    def _accumulate_metrics(
        metrics: Dict[str, Any],
        step_out: Dict[str, Any],
    ) -> None:
        usage = step_out.get("usage") or {}
        for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "total_tokens"):
            metrics["total_usage"][k] = metrics["total_usage"].get(k, 0) + int(usage.get(k) or 0)
        if step_out.get("estimated_cost_usd") is not None:
            metrics["total_cost_usd"] = round(metrics["total_cost_usd"] + float(step_out["estimated_cost_usd"]), 6)
        if step_out.get("latency_ms") is not None:
            metrics["total_latency_ms"] = round(metrics["total_latency_ms"] + float(step_out["latency_ms"]), 1)
        metrics["vision_calls"] += 1

    def run(self, goal: str, *, initial_screenshot: Optional[str] = None) -> Dict[str, Any]:
        """
        Executes a bounded closed-loop visual workflow until goal achieved,
        unexpected confirmation required, or max_attempts reached.
        """
        clean_goal = (goal or "").strip()
        if not clean_goal:
            return {"success": False, "status": "invalid_goal", "error": "Visual goal cannot be empty."}

        metrics: Dict[str, Any] = {
            "total_usage": {
                "input_tokens": 0,
                "output_tokens": 0,
                "cache_read_tokens": 0,
                "cache_write_tokens": 0,
                "total_tokens": 0,
            },
            "total_cost_usd": 0.0,
            "total_latency_ms": 0.0,
            "vision_calls": 0,
        }
        history: List[Dict[str, Any]] = []
        tried_signatures: set[Tuple[str, str]] = set()
        current_shot = initial_screenshot

        for attempt in range(1, self.max_attempts + 1):
            if is_task_cancelled():
                return {
                    "success": False,
                    "status": "cancelled",
                    "goal": clean_goal,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            if not current_shot:
                shot_res = self._capture_screenshot(f"before_{attempt}")
                if not shot_res.get("success") or not shot_res.get("filepath"):
                    return {
                        "success": False,
                        "status": "screenshot_failed",
                        "goal": clean_goal,
                        "error": shot_res.get("error") or "Failed to capture desktop screenshot.",
                        "attempts": len(history),
                        "history": history,
                        **metrics,
                    }
                current_shot = str(shot_res["filepath"])

            before_window = self._get_active_window_title()
            prior_summary = [
                {
                    "attempt": h["attempt"],
                    "action": h["action_type"],
                    "args": h["action_args"],
                    "action_ok": h["action_result"].get("success"),
                    "screen_changed": h["diff"].get("screen_changed"),
                }
                for h in history
            ]
            plan_prompt = (
                f"{VISUAL_ACTION_PLANNER_PROMPT}\n\n"
                f"Goal: {clean_goal}\n"
                f"Active window metadata: {before_window}\n"
                f"Attempt: {attempt}/{self.max_attempts}\n"
                f"Previous attempts (do NOT repeat an identical failed attempt): {json.dumps(prior_summary)}"
            )
            plan_res = self._analyze_scene(current_shot, plan_prompt)
            if not plan_res.get("success"):
                return {
                    "success": False,
                    "status": plan_res.get("error_type") or "vision_failed",
                    "goal": clean_goal,
                    "error": plan_res.get("error") or "Scene analysis failed.",
                    "before_screenshot": current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }
            self._accumulate_metrics(metrics, plan_res)
            scene = plan_res.get("scene") or {}

            modal_reason = _contains_sensitive_modal_signal(scene)
            if modal_reason:
                return {
                    "success": False,
                    "status": "halted_unexpected_screen",
                    "requires_confirmation": True,
                    "goal": clean_goal,
                    "reason": f"Unexpected dialog or confirmation screen detected: {modal_reason}",
                    "scene": scene,
                    "screenshot": current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            action_type, action_args = _normalize_action(scene.get("recommended_next_action"))
            if scene.get("goal_achieved") is True or action_type == "goal_achieved":
                return {
                    "success": True,
                    "status": "completed",
                    "goal": clean_goal,
                    "screen_summary": scene.get("screen_summary") or "Visual goal confirmed achieved.",
                    "scene": scene,
                    "screenshot": current_shot,
                    "active_window": before_window,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            if action_type == "confirm_with_user":
                return {
                    "success": False,
                    "status": "awaiting_confirmation",
                    "requires_confirmation": True,
                    "goal": clean_goal,
                    "reason": (scene.get("recommended_next_action") or {}).get("reason")
                    or "Visual controller paused for user confirmation.",
                    "scene": scene,
                    "screenshot": current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            if action_type in {"none", ""}:
                return {
                    "success": False,
                    "status": "no_safe_action",
                    "goal": clean_goal,
                    "error": "No safe visual action identified to advance goal.",
                    "scene": scene,
                    "screenshot": current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            sig = (action_type, json.dumps(action_args, sort_keys=True))
            if sig in tried_signatures:
                return {
                    "success": False,
                    "status": "stuck_repeated_action",
                    "goal": clean_goal,
                    "error": f"Aborted duplicate action '{action_type}' with identical args to avoid blind retry.",
                    "scene": scene,
                    "screenshot": current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }
            tried_signatures.add(sig)

            action_res = self._execute_safe_action(action_type, action_args)
            if action_res.get("requires_confirmation"):
                return {
                    "success": False,
                    "status": "awaiting_confirmation",
                    "requires_confirmation": True,
                    "goal": clean_goal,
                    "reason": action_res.get("error") or f"Action '{action_type}' requires confirmation.",
                    "action_type": action_type,
                    "action_args": action_args,
                    "screenshot": current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            if self.settle_seconds > 0:
                time.sleep(self.settle_seconds)

            after_shot_res = self._capture_screenshot(f"after_{attempt}")
            after_shot = str(after_shot_res.get("filepath") or "") if after_shot_res.get("success") else ""
            after_window = self._get_active_window_title()
            diff = (
                compute_image_diff_ratio(current_shot, after_shot)
                if after_shot
                else {"success": False, "screen_changed": False, "error": after_shot_res.get("error")}
            )

            verify_prompt = (
                f"{VISUAL_ACTION_PLANNER_PROMPT}\n\n"
                f"Post-action verification for goal: {clean_goal}\n"
                f"Executed action: {action_type}({json.dumps(action_args)})\n"
                f"Action API result: {json.dumps({'success': action_res.get('success'), 'error': action_res.get('error')})}\n"
                f"Screen pixels changed: {diff.get('screen_changed')} (ratio={diff.get('changed_pixel_ratio')})\n"
                f"Active window changed: '{before_window}' -> '{after_window}'\n"
                "Determine whether the goal is NOW achieved. If the action failed or had no visual effect, "
                "set goal_achieved=false and suggest a DIFFERENT recovery action."
            )
            post_scene: Dict[str, Any] = {}
            if after_shot:
                verify_res = self._analyze_scene(after_shot, verify_prompt)
                if verify_res.get("success"):
                    self._accumulate_metrics(metrics, verify_res)
                    post_scene = verify_res.get("scene") or {}

            history.append({
                "attempt": attempt,
                "before_screenshot": current_shot,
                "after_screenshot": after_shot or None,
                "before_window": before_window,
                "after_window": after_window,
                "action_type": action_type,
                "action_args": action_args,
                "action_result": action_res,
                "diff": diff,
                "post_scene": post_scene,
            })

            post_modal = _contains_sensitive_modal_signal(post_scene) if post_scene else None
            if post_modal:
                return {
                    "success": False,
                    "status": "halted_unexpected_screen",
                    "requires_confirmation": True,
                    "goal": clean_goal,
                    "reason": f"Action triggered unexpected dialog or confirmation: {post_modal}",
                    "scene": post_scene,
                    "screenshot": after_shot or current_shot,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            if post_scene.get("goal_achieved") is True:
                return {
                    "success": True,
                    "status": "completed",
                    "goal": clean_goal,
                    "screen_summary": post_scene.get("screen_summary") or "Post-action visual check passed.",
                    "scene": post_scene,
                    "screenshot": after_shot or current_shot,
                    "before_screenshot": current_shot,
                    "after_screenshot": after_shot or None,
                    "active_window": after_window,
                    "diff": diff,
                    "attempts": len(history),
                    "history": history,
                    **metrics,
                }

            current_shot = after_shot or None

        return {
            "success": False,
            "status": "max_attempts_reached",
            "goal": clean_goal,
            "error": f"Visual goal '{clean_goal}' was not confirmed within {self.max_attempts} attempt(s).",
            "last_screenshot": current_shot,
            "attempts": len(history),
            "history": history,
            **metrics,
        }


def visual_verify(
    goal: str,
    before_screenshot: Optional[str] = None,
    after_screenshot: Optional[str] = None,
    expected_window: Optional[str] = None,
    vision_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Verifies a desktop outcome visually and quantitatively after an action.

    Compares before/after screenshots with deterministic pixel-diff metrics, checks
    foreground window focus against ``expected_window``, and runs structured multimodal
    verification when a vision-capable provider is active or explicitly requested.
    Never silently charges Bedrock under default Groq/NVIDIA configuration.
    """
    from tools.gui_tools import take_screenshot
    from tools.ui_automation import get_active_window

    clean_goal = (goal or "").strip() or "Verify current screen state."
    shot_path = after_screenshot
    if not shot_path:
        shot = take_screenshot()
        if not isinstance(shot, dict) or not shot.get("success") or not shot.get("filepath"):
            return {
                "success": False,
                "verified": False,
                "goal": clean_goal,
                "error": (shot or {}).get("error") or "Failed to capture post-action screenshot.",
            }
        shot_path = str(shot["filepath"])

    prepared, prep_err = prepare_image_payload(shot_path)
    if prepared is None:
        return {
            "success": False,
            "verified": False,
            "goal": clean_goal,
            "screenshot_path": shot_path,
            "error": prep_err or "Invalid verification screenshot.",
        }

    act = get_active_window()
    active_win = (act.get("title") if isinstance(act, dict) and act.get("success") else None) or "Desktop"
    window_matched: Optional[bool] = None
    if expected_window:
        window_matched = expected_window.strip().lower() in active_win.lower()

    diff: Optional[Dict[str, Any]] = None
    if before_screenshot:
        diff = compute_image_diff_ratio(before_screenshot, shot_path)

    provider = _resolve_active_vision_provider(vision_provider)
    vision_used = False
    vision_used_provider: Optional[str] = None
    visual_scene: Optional[Dict[str, Any]] = None
    usage: Dict[str, Any] = {}
    cost_usd: Optional[float] = None
    latency_ms: Optional[float] = None
    vision_error: Optional[str] = None
    verified = False

    if provider:
        try:
            v_prompt = (
                f"{STRUCTURED_SCREEN_PROMPT}\n\n"
                f"Verification goal: {clean_goal}\n"
                f"Expected window: {expected_window or 'any'}\n"
                f"Observed active window: {active_win}\n"
                'Include "goal_achieved": true/false and explain clearly.'
            )
            out = _analyze_with_vision_provider(provider, shot_path, v_prompt, max_tokens=600, timeout=30.0)
            if out.get("success") and out.get("analysis"):
                visual_scene = parse_visual_scene(str(out["analysis"]))
                vision_used = True
                vision_used_provider = str(out.get("provider") or provider)
                usage = dict(out.get("usage") or {})
                cost_usd = out.get("estimated_cost_usd")
                latency_ms = out.get("latency_ms")
                raw_lower = str(out["analysis"]).lower()
                goal_flag = visual_scene.get("goal_achieved")
                if isinstance(goal_flag, bool):
                    verified = goal_flag
                else:
                    verified = ('"goal_achieved": true' in raw_lower) or (
                        not visual_scene.get("unexpected_screen")
                        and bool(window_matched is not False)
                    )
            else:
                vision_error = out.get("error")
        except Exception as exc:
            vision_error = str(exc)[:120]

    if not vision_used:
        # Honest deterministic offline check — never claim full visual semantics without vision
        if expected_window and diff is not None and diff.get("success"):
            verified = bool(window_matched and diff.get("screen_changed"))
        elif expected_window:
            verified = bool(window_matched)
        elif diff is not None and diff.get("success"):
            verified = bool(diff.get("screen_changed"))
        else:
            verified = False

    res: Dict[str, Any] = {
        "success": True,
        "verified": bool(verified),
        "verification_mode": "multimodal_vision" if vision_used else "deterministic_offline",
        "goal": clean_goal,
        "screenshot_path": shot_path,
        "active_window": active_win,
        "window_matched": window_matched,
        "vision_used": vision_used,
        "vision_provider": vision_used_provider,
        "image": prepared.metadata_dict(),
    }
    if diff is not None:
        res["diff"] = diff
    if visual_scene is not None:
        res["visual_scene"] = visual_scene
    if usage:
        res["usage"] = usage
    if cost_usd is not None:
        res["estimated_cost_usd"] = cost_usd
    if latency_ms is not None:
        res["latency_ms"] = latency_ms
    if vision_error:
        res["vision_error"] = vision_error
    return res


def run_visual_task(
    goal: str,
    max_attempts: int = 3,
    vision_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Runs a bounded closed-loop visual desktop task end-to-end:
    Screenshot -> Visual analysis -> Safe action -> Fresh screenshot -> Pixel + visual verify.
    """
    ctrl = VisualDesktopController(
        vision_provider=vision_provider,
        max_attempts=max_attempts,
        settle_seconds=0.35,
    )
    return ctrl.run(goal)
