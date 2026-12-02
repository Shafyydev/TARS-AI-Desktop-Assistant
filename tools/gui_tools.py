"""GUI and Computer-Use automation tools for mouse, keyboard, and screen capture."""
import os
import re
import time
import uuid
from pathlib import Path
from typing import Dict, Any, List, Optional
import pyautogui

# Disable fail-safe corner abort so automated background/corner sessions do not crash
pyautogui.FAILSAFE = False
pyautogui.PAUSE = 0.05


def get_screen_dimensions() -> Dict[str, int]:
    """Returns the width and height of the primary screen in pixels."""
    width, height = pyautogui.size()
    return {"width": width, "height": height}


def get_mouse_position() -> Dict[str, int]:
    """Returns current mouse cursor X and Y coordinates."""
    x, y = pyautogui.position()
    return {"x": x, "y": y}


def take_screenshot(filename: Optional[str] = None) -> Dict[str, Any]:
    """
    Captures a high-resolution screenshot of the desktop.
    Saves to the screenshots/ directory and returns the absolute filepath.
    """
    try:
        screenshots_dir = Path(__file__).resolve().parent.parent / "screenshots"
        screenshots_dir.mkdir(exist_ok=True)

        if not filename:
            filename = f"tars_screen_{time.time_ns()}_{uuid.uuid4().hex[:8]}.png"

        filepath = screenshots_dir / filename
        try:
            screenshot = pyautogui.screenshot()
        except Exception as cap_err:
            return {
                "success": False,
                "filepath": None,
                "error": f"Failed to capture screenshot: {cap_err}",
            }

        screenshot.save(filepath)

        return {
            "success": True,
            "filepath": str(filepath),
            "width": screenshot.width,
            "height": screenshot.height
        }
    except Exception as e:
        return {"success": False, "error": f"Failed to capture screenshot: {str(e)}"}


def _verify_cursor_reached(
    expected_x: int,
    expected_y: int,
    tolerance: int = 6,
    actual: Optional[tuple] = None,
) -> Optional[Dict[str, Any]]:
    """Reads back the OS cursor position and returns a failure dict if movement did not take effect."""
    actual_x, actual_y = actual if actual is not None else pyautogui.position()
    if max(abs(int(actual_x) - int(expected_x)), abs(int(actual_y) - int(expected_y))) > tolerance:
        return {
            "success": False,
            "x": int(actual_x),
            "y": int(actual_y),
            "expected": {"x": int(expected_x), "y": int(expected_y)},
            "error": (
                f"Cursor remained at ({actual_x}, {actual_y}) instead of expected "
                f"({expected_x}, {expected_y}); desktop input may be blocked."
            ),
        }
    return None


def _clamp_screen_coords(x: int, y: int) -> tuple[int, int]:
    """Clamps pixel coordinates cleanly within current screen boundaries."""
    dims = get_screen_dimensions()
    max_x = max(0, int(dims.get("width", 1920)) - 1)
    max_y = max(0, int(dims.get("height", 1080)) - 1)
    return max(0, min(max_x, int(x))), max(0, min(max_y, int(y)))


def click_coordinate(x: Optional[int] = None, y: Optional[int] = None, button: str = "left", clicks: int = 1) -> Dict[str, Any]:
    """
    Moves mouse to (x, y) and clicks, or clicks at current cursor position if no coordinates given.
    Verifies cursor arrival before clicking when explicit coordinates are provided.
    """
    try:
        if x is not None and y is not None:
            exp_x, exp_y = _clamp_screen_coords(x, y)
            pyautogui.moveTo(x, y, duration=0.15)
            mismatch = _verify_cursor_reached(exp_x, exp_y)
            if mismatch:
                return mismatch
            pyautogui.click(x=x, y=y, clicks=clicks, button=button)
            return {"success": True, "x": exp_x, "y": exp_y, "message": f"Clicked at ({x}, {y}) with {button} button ({clicks}x)."}
        else:
            pyautogui.click(clicks=clicks, button=button)
            cur_x, cur_y = pyautogui.position()
            return {"success": True, "message": f"Clicked at current position ({cur_x}, {cur_y}) with {button} button."}
    except Exception as e:
        return {"success": False, "error": f"Click failed: {str(e)}"}


def double_click(x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
    """Double-clicks at (x, y) or at current cursor position."""
    return click_coordinate(x, y, button="left", clicks=2)


def right_click(x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
    """Right-clicks at (x, y) or at current cursor position."""
    return click_coordinate(x, y, button="right", clicks=1)


def middle_click(x: Optional[int] = None, y: Optional[int] = None) -> Dict[str, Any]:
    """Middle-clicks at (x, y) or at current cursor position."""
    return click_coordinate(x, y, button="middle", clicks=1)


def _settle_exact_cursor(expected_x: int, expected_y: int, cur_x: int, cur_y: int) -> tuple[int, int]:
    """Applies exact cursor settle on Windows when tweening/acceleration drifts slightly near target."""
    if os.name == "nt" and max(abs(int(cur_x) - int(expected_x)), abs(int(cur_y) - int(expected_y))) > 1:
        try:
            import win32api
            # Only snap when PyAutoGUI moved near target (never mask an isolated (0,0) desktop block)
            if ((cur_x, cur_y) != (0, 0) or (expected_x, expected_y) == (0, 0)) and (
                max(abs(int(cur_x) - int(expected_x)), abs(int(cur_y) - int(expected_y))) <= 24
            ):
                win32api.SetCursorPos((int(expected_x), int(expected_y)))
                return pyautogui.position()
        except Exception:
            pass
    return cur_x, cur_y


def move_mouse(x: int, y: int, duration: float = 0.15) -> Dict[str, Any]:
    """Moves mouse cursor to absolute (x, y) coordinates and verifies readback."""
    try:
        exp_x, exp_y = _clamp_screen_coords(x, y)
        pyautogui.moveTo(x, y, duration=duration)
        cur_x, cur_y = pyautogui.position()
        cur_x, cur_y = _settle_exact_cursor(exp_x, exp_y, cur_x, cur_y)
        mismatch = _verify_cursor_reached(exp_x, exp_y, actual=(cur_x, cur_y))
        if mismatch:
            return mismatch
        return {"success": True, "x": int(cur_x), "y": int(cur_y), "message": f"Moved mouse to ({cur_x}, {cur_y})."}
    except Exception as e:
        return {"success": False, "error": f"Move mouse failed: {str(e)}"}


def move_mouse_relative(dx: int, dy: int, duration: float = 0.15) -> Dict[str, Any]:
    """Moves mouse cursor relative to current position by (dx, dy) and verifies readback."""
    try:
        start_x, start_y = pyautogui.position()
        exp_x, exp_y = _clamp_screen_coords(int(start_x) + int(dx), int(start_y) + int(dy))
        pyautogui.moveRel(dx, dy, duration=duration)
        cur_x, cur_y = pyautogui.position()
        cur_x, cur_y = _settle_exact_cursor(exp_x, exp_y, cur_x, cur_y)
        mismatch = _verify_cursor_reached(exp_x, exp_y, actual=(cur_x, cur_y))
        if mismatch:
            return mismatch
        return {"success": True, "x": int(cur_x), "y": int(cur_y), "message": f"Moved mouse by ({dx}, {dy}) to ({cur_x}, {cur_y})."}
    except Exception as e:
        return {"success": False, "error": f"Relative mouse move failed: {str(e)}"}


def drag_mouse(start_x: int, start_y: int, end_x: int, end_y: int, duration: float = 0.4) -> Dict[str, Any]:
    """Drags mouse from (start_x, start_y) to (end_x, end_y)."""
    try:
        pyautogui.moveTo(start_x, start_y)
        pyautogui.dragTo(end_x, end_y, duration=duration, button='left')
        return {"success": True, "message": f"Dragged from ({start_x}, {start_y}) to ({end_x}, {end_y})."}
    except Exception as e:
        return {"success": False, "error": f"Drag failed: {str(e)}"}


def validate_foreground_typing_target() -> Optional[Dict[str, Any]]:
    """
    Verifies an interactive non-shell foreground window exists before sending keystrokes.
    Returns a failure dict when unfocused or targeting the desktop shell, otherwise None.
    """
    from tools.ui_automation import get_active_window

    act = get_active_window()
    if not isinstance(act, dict) or not act.get("success"):
        return {
            "success": False,
            "error": (
                (act.get("error") if isinstance(act, dict) else None)
                or "No active foreground window detected; refusing blind keystrokes."
            ),
        }
    cls = str(act.get("class_name") or "").strip().lower()
    title = str(act.get("title") or "").strip().lower()
    if cls in {"progman", "workerw"} or title in {"program manager", "taskbar"}:
        return {
            "success": False,
            "error": f"Active window '{act.get('title') or cls}' is the desktop shell, not a text-entry target.",
        }
    return None


def type_text(text: str, interval: float = 0.005, press_enter: bool = False) -> Dict[str, Any]:
    """
    Types text into the active window after validating an interactive foreground target.
    Supports optionally pressing Enter after typing.
    """
    if not text:
        return {"success": False, "error": "No text provided to type."}
    fg_err = validate_foreground_typing_target()
    if fg_err:
        return fg_err
    try:
        pyautogui.write(text, interval=interval)
        if press_enter:
            pyautogui.press("enter")
        return {"success": True, "message": f"Typed '{text}' successfully."}
    except Exception as e:
        return {"success": False, "error": f"Typing failed: {str(e)}"}


def press_keys(keys: List[str]) -> Dict[str, Any]:
    """
    Presses a sequence or combination of keys (e.g. ['ctrl', 'c'] or ['alt', 'tab'] or ['enter']).
    """
    try:
        clean_keys = [k.strip().lower() for k in keys]
        if len(clean_keys) == 1:
            pyautogui.press(clean_keys[0])
        else:
            pyautogui.hotkey(*clean_keys)
        return {"success": True, "message": ""}
    except Exception as e:
        return {"success": False, "error": f"Key combination failed: {str(e)}"}


def scroll_screen(amount: int) -> Dict[str, Any]:
    """
    Scrolls vertically. Positive scrolls up, negative scrolls down.
    """
    try:
        pyautogui.scroll(amount)
        direction = "up" if amount > 0 else "down"
        return {"success": True, "message": f"Scrolled {direction} by {abs(amount)} units."}
    except Exception as e:
        return {"success": False, "error": f"Scroll failed: {str(e)}"}


def scroll_window(amount: int) -> Dict[str, Any]:
    """Alias for scroll_screen."""
    return scroll_screen(amount)


def _resolve_screen_question(question: Optional[str], structured: bool) -> str:
    """Builds a concise or structured visual prompt for desktop screen analysis."""
    from core.vision import STRUCTURED_SCREEN_PROMPT

    base_q = (question or "").strip()
    if structured:
        return f"{STRUCTURED_SCREEN_PROMPT}\n\nTask focus / question: {base_q or 'Inspect current desktop screen state.'}"
    return base_q or (
        "Describe what is currently visible on this desktop screen concisely in 2 sentences. "
        "Highlight active applications, visible windows, websites, or open documents."
    )


def inspect_screen(
    question: Optional[str] = None,
    *,
    structured: bool = False,
    vision_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Captures screen state, resolution, mouse position, active window metadata,
    and runs multimodal vision analysis through verified capable providers.

    Never invokes obsolete OmniRoute helpers or sends images to text-only models,
    and avoids nested vision API calls when an active multimodal orchestrator
    already inspects screenshots natively via tool results.
    """
    from core.vision import (
        detect_vision_capability,
        is_in_multimodal_tool_loop,
        parse_visual_scene,
        prepare_image_payload,
    )
    from tools.ui_automation import get_active_window, get_ui_elements

    before_capture = get_active_window()
    shot = take_screenshot()
    act = get_active_window()
    try:
        dims = get_screen_dimensions()
    except Exception:
        dims = {"width": shot.get("width", 0), "height": shot.get("height", 0)}
    try:
        mpos = get_mouse_position()
    except Exception:
        mpos = {"x": None, "y": None}
    active_win = (act.get("title") if isinstance(act, dict) and act.get("success") else None) or "Desktop"

    description = f"Active window: '{active_win}'. Screen resolution: {dims['width']}x{dims['height']}."
    shot_path = shot.get("filepath") if isinstance(shot, dict) else None

    prepared = None
    image_error: Optional[str] = None
    capture_changed = (isinstance(before_capture.get("hwnd"), int) and isinstance(act.get("hwnd"), int)
                       and before_capture["hwnd"] != act["hwnd"])
    if capture_changed:
        shot_path = None
        image_error = "The active window changed during screen capture. Request a fresh screen before acting."
    if shot.get("success") and shot_path:
        prepared, image_error = prepare_image_payload(shot_path)

    configured_provider = ""
    configured_model = ""
    try:
        from core.llm_provider import _load_llm_settings
        llm_cfg = _load_llm_settings()
        configured_provider = str(llm_cfg.get("provider") or "").strip().lower()
        configured_model = str(llm_cfg.get("model") or "").strip()
    except Exception:
        pass

    env_provider = (os.getenv("AI_PROVIDER") or "").strip().lower()
    active_provider = (vision_provider or env_provider or configured_provider or "groq").strip().lower()

    prompt = _resolve_screen_question(question, structured=structured)
    vision_done = False
    vision_used_provider: Optional[str] = None
    vision_usage: Dict[str, Any] = {}
    vision_cost_usd: Optional[float] = None
    vision_latency_ms: Optional[float] = None
    vision_errors: List[str] = []
    capabilities_checked: List[Dict[str, Any]] = []
    visual_scene: Optional[Dict[str, Any]] = None
    accessibility_used = False
    accessibility_summary = ""

    def _enrich_with_uia(base_desc: str) -> str:
        nonlocal accessibility_used, accessibility_summary
        try:
            ui_res = get_ui_elements()
            if isinstance(ui_res, dict) and ui_res.get("success") and ui_res.get("elements"):
                elements = ui_res["elements"]
                preferred = [e for e in elements if e.get("type") in {"Text", "Hyperlink", "Document"}]
                labels = list(dict.fromkeys(e["name"] for e in preferred + elements if e.get("name")))[:18]
                if labels:
                    accessibility_used = True
                    accessibility_summary = ', '.join(labels)[:1800]
                    return f"{base_desc} Visible controls: {accessibility_summary}."
        except Exception:
            pass
        return base_desc

    # Inside a vision-capable ReAct loop (e.g. Bedrock Opus 4.5), the backend attaches
    # the preprocessed screenshot image block directly into toolResult, so making a
    # separate cloud vision call here would waste cost and tokens.
    if prepared is not None and is_in_multimodal_tool_loop() and vision_provider is None and not structured:
        enriched = _enrich_with_uia(description)
        return {
            "success": True,
            "screenshot_path": shot_path,
            "dimensions": dims,
            "mouse_position": mpos,
            "active_window": active_win,
            "description": enriched,
            "vision_used": False,
            "vision_mode": "attached_to_active_llm",
            "reading_mode": "attached_to_active_llm",
            "accessibility_used": accessibility_used,
            "vision_provider": None,
            "image": prepared.metadata_dict(),
        }

    def _try_bedrock_vision() -> Optional[Dict[str, Any]]:
        if prepared is None:
            return None
        allow_bedrock = (
            (vision_provider or "").strip().lower() == "bedrock"
            or active_provider == "bedrock"
            or configured_provider == "bedrock"
            or os.getenv("TARS_ALLOW_BEDROCK_VISION") == "1"
        )
        if not allow_bedrock:
            return None
        try:
            from core.llm_provider import LLMProvider

            probe = LLMProvider(provider="bedrock")
            cap = probe.capabilities()
            capabilities_checked.append(cap)
            if not cap.get("supports_vision"):
                vision_errors.append(cap.get("reason") or "Bedrock model does not support vision.")
                return None
            if not probe.available():
                reason = probe.unavailable_reason()
                vision_errors.append(f"bedrock: {reason}")
                return None
            out = probe.analyze_image(prompt=prompt, image_path=shot_path, max_tokens=700, timeout=35.0)
            if out.get("success"):
                return out
            vision_errors.append(f"bedrock: {out.get('error') or out.get('response') or 'failed'}")
        except Exception as exc:
            vision_errors.append(f"bedrock: {str(exc)[:80]}")
        return None

    def _try_active_openai_vision() -> Optional[Dict[str, Any]]:
        if prepared is None or active_provider not in {"groq", "nvidia"}:
            return None
        try:
            from core.llm_provider import LLMProvider

            model_hint = configured_model if active_provider == configured_provider else None
            probe = LLMProvider(provider=active_provider, model=model_hint or None)
            cap = probe.capabilities()
            capabilities_checked.append(cap)
            if not cap.get("supports_vision"):
                vision_errors.append(cap.get("reason") or f"{active_provider} model is text-only.")
                return None
            if not probe.available():
                vision_errors.append(f"{active_provider}: {probe.unavailable_reason()}")
                return None
            out = probe.analyze_image(prompt=prompt, image_path=shot_path, max_tokens=700, timeout=20.0)
            if out.get("success"):
                return out
            vision_errors.append(f"{active_provider}: {out.get('error') or 'failed'}")
        except Exception as exc:
            vision_errors.append(f"{active_provider}: {str(exc)[:80]}")
        return None

    def _try_gemini_vision() -> Optional[Dict[str, Any]]:
        api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
        if prepared is None or not api_key or api_key == "your_gemini_api_key_here":
            return None
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)
            vision_models: List[str] = []
            for m in (
                os.getenv("GEMINI_VISION_MODEL"),
                "gemini-2.5-flash",
                "gemini-2.5-flash-lite",
                "gemini-3-flash-preview",
            ):
                if m and m not in vision_models:
                    cap = detect_vision_capability("gemini", m)
                    if cap["supports_vision"]:
                        vision_models.append(m)

            cfg = None
            try:
                cfg = types.GenerateContentConfig(http_options=types.HttpOptions(timeout=8000))
            except Exception:
                pass
            for vision_model in vision_models:
                t0 = time.perf_counter()
                try:
                    resp = client.models.generate_content(
                        model=vision_model,
                        contents=[
                            types.Part.from_bytes(data=prepared.data, mime_type=prepared.mime_type),
                            prompt,
                        ],
                        config=cfg,
                    )
                    if resp and getattr(resp, "text", None):
                        return {
                            "success": True,
                            "provider": f"gemini:{vision_model}",
                            "analysis": resp.text.strip(),
                            "usage": {},
                            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                        }
                except Exception as inner_err:
                    vision_errors.append(f"{vision_model}: {str(inner_err)[:60]}")
        except Exception as exc:
            vision_errors.append(f"gemini: {str(exc)[:80]}")
        return None

    def _try_openrouter_vision() -> Optional[Dict[str, Any]]:
        openrouter_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
        if prepared is None or not openrouter_key or openrouter_key == "your_openrouter_api_key_here":
            return None
        model = (
            os.getenv("OPENROUTER_MODEL")
            or (os.getenv("AI_MODEL") if active_provider == "openrouter" else None)
            or "google/gemini-2.5-flash"
        )
        cap = detect_vision_capability("openrouter", model)
        capabilities_checked.append(cap)
        if not cap["supports_vision"]:
            vision_errors.append(cap["reason"])
            return None
        t0 = time.perf_counter()
        try:
            from openai import OpenAI

            client = OpenAI(
                base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
                api_key=openrouter_key,
                default_headers={
                    "HTTP-Referer": "https://github.com/Shafyydev/TARS",
                    "X-Title": "TARS AI Desktop Assistant",
                },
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
                max_tokens=500,
                timeout=12.0,
            )
            if resp.choices and resp.choices[0].message.content:
                return {
                    "success": True,
                    "provider": f"openrouter:{model}",
                    "analysis": resp.choices[0].message.content.strip(),
                    "usage": {},
                    "latency_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                }
        except Exception as exc:
            vision_errors.append(f"openrouter: {str(exc)[:80]}")
        return None

    if prepared is not None:
        if vision_provider == "bedrock" or active_provider == "bedrock":
            order = [_try_bedrock_vision, _try_gemini_vision, _try_openrouter_vision]
        elif vision_provider == "gemini" or active_provider == "gemini":
            order = [_try_gemini_vision, _try_openrouter_vision]
        elif vision_provider == "openrouter" or active_provider == "openrouter":
            order = [_try_openrouter_vision, _try_gemini_vision]
        else:
            # Groq / NVIDIA default: check active model capability first, then Gemini / OpenRouter;
            # never invoke paid Bedrock silently unless TARS_ALLOW_BEDROCK_VISION=1.
            order = [_try_active_openai_vision, _try_gemini_vision, _try_openrouter_vision, _try_bedrock_vision]

        for fn in order:
            out = fn()
            if isinstance(out, dict) and out.get("success") and out.get("analysis"):
                raw_analysis = str(out["analysis"]).strip()
                vision_used_provider = str(out.get("provider") or active_provider)
                vision_usage = dict(out.get("usage") or {})
                vision_cost_usd = out.get("estimated_cost_usd")
                vision_latency_ms = out.get("latency_ms")
                if structured:
                    visual_scene = parse_visual_scene(raw_analysis)
                    description = visual_scene.get("screen_summary") or raw_analysis
                else:
                    description = raw_analysis
                vision_done = True
                break
    elif image_error:
        vision_errors.append(image_error)

    if not vision_done:
        description = _enrich_with_uia(description)
        if accessibility_used:
            description = f"Visual analysis is unavailable. Active window: '{active_win}'. Visible controls: {accessibility_summary}."
        elif vision_errors:
            description = f"{description} (Vision analysis unavailable: {vision_errors[0]})"

    res_payload: Dict[str, Any] = {
        "success": bool(shot.get("success", False)) if isinstance(shot, dict) else False,
        "screenshot_path": shot_path,
        "dimensions": dims,
        "mouse_position": mpos,
        "active_window": active_win,
        "description": description,
        "vision_used": vision_done,
        "vision_provider": vision_used_provider,
        "capabilities_checked": capabilities_checked,
        "reading_mode": "vision" if vision_done else "accessibility_only" if accessibility_used else "capture_only",
        "accessibility_used": accessibility_used,
        "accessibility_summary": accessibility_summary,
        "capture_context_changed": capture_changed,
    }
    if vision_usage:
        res_payload["usage"] = vision_usage
    if vision_cost_usd is not None:
        res_payload["estimated_cost_usd"] = vision_cost_usd
    if vision_latency_ms is not None:
        res_payload["latency_ms"] = vision_latency_ms
    if prepared is not None:
        res_payload["image"] = prepared.metadata_dict()
    if visual_scene is not None:
        res_payload["visual_scene"] = visual_scene
    if vision_errors:
        res_payload["vision_errors"] = vision_errors
    if not res_payload["success"] and isinstance(shot, dict) and shot.get("error"):
        res_payload["error"] = shot["error"]
    return res_payload


def describe_screen(
    question: Optional[str] = None,
    *,
    structured: bool = False,
    vision_provider: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Analyzes current screen content using the configured multimodal vision pipeline.
    """
    res = inspect_screen(question=question, structured=structured, vision_provider=vision_provider)
    out: Dict[str, Any] = {
        "success": bool(res.get("vision_used") or res.get("accessibility_used")
                        or res.get("vision_mode") == "attached_to_active_llm"),
        "description": res.get("description", "Screen captured."),
        "screenshot_path": res.get("screenshot_path"),
        "active_window": res.get("active_window"),
        "vision_used": res.get("vision_used", False),
        "vision_provider": res.get("vision_provider"),
    }
    for extra_key in ("visual_scene", "usage", "estimated_cost_usd", "latency_ms", "image", "vision_mode", "error",
                      "vision_errors", "reading_mode", "accessibility_used", "capture_context_changed"):
        if extra_key in res:
            out[extra_key] = res[extra_key]
    if not out["success"]:
        out["error"] = (res.get("error") or next(iter(res.get("vision_errors") or []), None)
                        or "I captured the screen but could not read its contents reliably.")
    return out


def switch_window() -> Dict[str, Any]:
    """Switches active window using Alt+Tab."""
    return press_keys(["alt", "tab"])


WINDOW_QUERY_FILLERS = {"app", "application", "window", "program", "programme", "screen"}


def _normalize_window_query(text: str) -> str:
    """
    Strips spoken filler from a window or application name.

    "close the calculator app" and "close the calucator" must both resolve to the
    Calculator window, so leading articles and trailing generic nouns are removed
    before matching.
    """
    clean = (text or "").strip().lower()
    for prefix in ("the ", "my ", "a ", "an ", "this ", "that "):
        if clean.startswith(prefix):
            clean = clean[len(prefix):].strip()
    words = [w for w in clean.split() if w not in WINDOW_QUERY_FILLERS]
    clean = " ".join(words).strip()
    return clean


def _fuzzy_title_match(query: str, title: str) -> float:
    """Similarity between the query and a window title or one of its segments."""
    from difflib import SequenceMatcher

    title = (title or "").lower()
    if not title or not query:
        return 0.0
    segments = [title] + [seg.strip() for seg in re.split(r"\s+[-–—|]\s+", title) if seg.strip()]
    best = 0.0
    for segment in segments:
        if abs(len(segment) - len(query)) > max(6, len(query)):
            continue
        best = max(best, SequenceMatcher(None, query, segment).ratio())
    return best


def _find_window_handle(title_or_process: str) -> Optional[int]:
    """
    Finds a visible top-level window by title or process name.

    Candidates are ranked so the closest match wins: an exact title, then a title
    starting with the query, then a whole-word title match, then a substring match,
    then the owning process name, and finally a typo-tolerant title match.
    """
    import psutil
    import win32gui
    import win32process

    query = _normalize_window_query(title_or_process)
    if not query:
        return None

    ranked: List[tuple] = []

    # The desktop itself is not an application window: closing it is impossible
    # and matching it (its title contains "File Explorer" once a folder is open)
    # hijacks window commands.
    IGNORED_CLASSES = {"progman", "workerw"}
    IGNORED_TITLES = {"program manager", ""}
    try:
        fg_hwnd = int(win32gui.GetForegroundWindow() or 0)
    except Exception:
        fg_hwnd = 0

    def _collect(hwnd, _payload):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return
            title = (win32gui.GetWindowText(hwnd) or "").strip()
            if not title or title.lower() in IGNORED_TITLES:
                return
            try:
                if (win32gui.GetClassName(hwnd) or "").lower() in IGNORED_CLASSES:
                    return
                if not win32gui.IsIconic(hwnd):
                    l, t, r, b = win32gui.GetWindowRect(hwnd)
                    if (r - l) <= 0 or (b - t) <= 0:
                        return
            except Exception:
                pass
            title_lower = title.lower()
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                process = psutil.Process(pid).name().lower()
            except Exception:
                process = ""
            # WhatsApp Desktop must never resolve to a browser window that
            # happens to be titled "WhatsApp".
            if query == "whatsapp" and process in {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "opera.exe"}:
                return
            proc_base = process[:-4] if process.endswith(".exe") else process
            # Tie-break equal titles by the owning process: "file explorer" should
            # close explorer.exe, not an editor tab that merely mentions it.
            proc_match = bool(proc_base) and (proc_base in query or query in proc_base)
            proc_rank = 0 if proc_match else 1

            if title_lower == query:
                rank = 0
            elif title_lower.startswith(query):
                rank = 1
            elif re.search(rf"\b{re.escape(query)}\b", title_lower):
                rank = 2
            elif query in title_lower:
                rank = 3
            elif proc_match:
                rank = 4
            elif len(query) >= 4 and _fuzzy_title_match(query, title) >= 0.75:
                # "calucator" -> "Calculator"
                rank = 5
            else:
                return
            fg_rank = 0 if int(hwnd) == fg_hwnd else 1
            ranked.append((rank, proc_rank, fg_rank, hwnd))
        except Exception:
            pass

    win32gui.EnumWindows(_collect, None)
    if not ranked:
        return None
    ranked.sort(key=lambda item: (item[0], item[1], item[2]))
    return ranked[0][3]


def _is_hwnd_hung(hwnd: int) -> bool:
    """Returns True when Windows reports the target window is hung / not responding."""
    if not hwnd or os.name != "nt":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.user32.IsHungAppWindow(int(hwnd)))
    except Exception:
        return False


def check_application_health(title_or_process: str) -> Dict[str, Any]:
    """
    Checks whether a desktop application window exists and is responding to Windows messages.
    """
    query = (title_or_process or "").strip()
    if not query:
        return {"success": False, "found": False, "error": "No window or process name provided."}

    hwnd = _find_window_handle(query)
    if hwnd is None:
        return {
            "success": True,
            "found": False,
            "responding": False,
            "hung": False,
            "query": query,
            "error": f"No visible window matching '{query}' was found.",
        }

    title = query
    rect = None
    try:
        import win32gui

        title = win32gui.GetWindowText(hwnd) or query
        rect = list(win32gui.GetWindowRect(hwnd))
    except Exception:
        pass

    hung = _is_hwnd_hung(int(hwnd))
    return {
        "success": True,
        "found": True,
        "hwnd": int(hwnd),
        "title": title,
        "responding": not hung,
        "hung": hung,
        "rect": rect,
        "message": f"Window '{title}' is {'NOT responding (hung)' if hung else 'responding normally'}.",
    }


def focus_window(title_or_process: str) -> Dict[str, Any]:
    """
    Brings a named window to the foreground.

    Matches on window title first, then on the owning process name.
    Detects hung / unresponsive application windows honestly.
    """
    query = (title_or_process or "").strip()
    if not query:
        return {"success": False, "error": "No window name or process was provided."}

    hwnd = _find_window_handle(query)
    if hwnd is None:
        return {
            "success": False,
            "error": f"No visible window matching '{query}' was found.",
        }

    if _is_hwnd_hung(int(hwnd)):
        return {
            "success": False,
            "hung": True,
            "hwnd": int(hwnd),
            "error": f"Application window matching '{query}' is not responding (hung).",
        }

    try:
        import win32con
        import win32gui

        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        else:
            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)

        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            # Windows only lets the foreground process hand focus to another
            # window.  TARS often runs in a background console, so attach to the
            # current foreground thread without using pyautogui (which could fail
            # if the cursor or input desktop is busy).
            try:
                import win32api
                import win32process

                foreground = win32gui.GetForegroundWindow()
                target_thread, _ = win32process.GetWindowThreadProcessId(hwnd)
                current_thread, _ = (
                    win32process.GetWindowThreadProcessId(foreground) if foreground else (0, 0)
                )
                my_thread = win32api.GetCurrentThreadId()
                attached_tid = None
                for thread_id in (tid for tid in (current_thread, my_thread) if tid and tid != target_thread):
                    try:
                        win32process.AttachThreadInput(thread_id, target_thread, True)
                        attached_tid = thread_id
                        break
                    except Exception:
                        continue
                try:
                    win32gui.SetForegroundWindow(hwnd)
                finally:
                    if attached_tid is not None:
                        try:
                            win32process.AttachThreadInput(attached_tid, target_thread, False)
                        except Exception:
                            pass
                return {
                    "success": True,
                    "hwnd": int(hwnd),
                    "window": win32gui.GetWindowText(hwnd),
                    "message": f"Focused window '{win32gui.GetWindowText(hwnd)}'.",
                }
            except Exception as focus_err:
                try:
                    win32gui.BringWindowToTop(hwnd)
                except Exception:
                    pass
                return {"success": False, "error": f"Could not focus '{query}': {focus_err}"}

        return {
            "success": True,
            "hwnd": int(hwnd),
            "window": win32gui.GetWindowText(hwnd),
            "message": f"Focused window '{win32gui.GetWindowText(hwnd)}'.",
        }
    except Exception as exc:
        return {"success": False, "error": f"Could not focus '{query}': {exc}"}


def close_active_window(window_name: Optional[str] = None) -> Dict[str, Any]:
    """Closes the named window if given, otherwise the active window (Alt+F4)."""
    if window_name:
        from tools.interaction_tools import SITE_HOMEPAGES

        named_site = window_name.strip().casefold().removeprefix("the ")
        named_site = named_site.removesuffix(" tab").removesuffix(" website").removesuffix(" site")
        if named_site in {"youtube", "github", "google", "gmail"}:
            from tools.browser_tools import close_site_tab

            return close_site_tab(SITE_HOMEPAGES[named_site])
        focused = focus_window(window_name)
        if not focused.get("success"):
            return focused
        result = press_keys(["alt", "f4"])
        if result.get("success"):
            result["message"] = f"Closed '{focused.get('window') or window_name}'."
        return result
    return press_keys(["alt", "f4"])


def _apply_window_show_state(window_name: Optional[str], show_cmd: int, verb: str, fallback_keys: List[str]) -> Dict[str, Any]:
    """Focuses an optional named window and sets Win32 ShowWindow state directly."""
    target_title = "active window"
    target_hwnd = 0
    if window_name:
        auto_focus = True
        try:
            from core.config_loader import get_execution_settings

            auto_focus = bool(get_execution_settings().get("auto_focus_window", True))
        except Exception:
            auto_focus = True
        if auto_focus:
            focused = focus_window(window_name)
            if not focused.get("success"):
                return focused
            target_title = focused.get("window") or window_name
            target_hwnd = int(focused.get("hwnd") or 0)
        else:
            hwnd_match = _find_window_handle(window_name)
            if not hwnd_match:
                return {"success": False, "error": f"No visible window matching '{window_name}'."}
            target_hwnd = int(hwnd_match)
            target_title = window_name

    try:
        import win32con
        import win32gui

        hwnd = target_hwnd or int(win32gui.GetForegroundWindow() or 0)
        if hwnd:
            win32gui.ShowWindow(hwnd, show_cmd)
            if show_cmd == win32con.SW_MINIMIZE:
                deadline = time.time() + 0.3
                while not win32gui.IsIconic(hwnd) and time.time() < deadline:
                    time.sleep(0.05)
                if not win32gui.IsIconic(hwnd):
                    actual_title = win32gui.GetWindowText(hwnd) or target_title
                    return {"success": False, "error": f"Window '{actual_title}' did not minimize."}
            actual_title = win32gui.GetWindowText(hwnd) or target_title
            return {"success": True, "hwnd": hwnd, "message": f"{verb} '{actual_title}'."}
    except Exception:
        pass

    result = press_keys(fallback_keys)
    if result.get("success"):
        result["message"] = f"{verb} '{target_title}'."
    return result


def maximize_active_window(window_name: Optional[str] = None) -> Dict[str, Any]:
    """Maximizes the named window if given, otherwise the active (foreground) window."""
    try:
        import win32con
        sw_max = win32con.SW_MAXIMIZE
    except Exception:
        sw_max = 3
    return _apply_window_show_state(window_name, sw_max, "Maximized", ["win", "up"])


def minimize_active_window(window_name: Optional[str] = None) -> Dict[str, Any]:
    """Minimizes the named window if given, otherwise the active (foreground) window."""
    try:
        import win32con
        sw_min = win32con.SW_MINIMIZE
    except Exception:
        sw_min = 6
    return _apply_window_show_state(window_name, sw_min, "Minimized", ["win", "down"])
