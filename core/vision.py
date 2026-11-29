"""Multimodal vision preprocessing, capability detection, and structured scene parsing for TARS."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import threading
from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple


_MULTIMODAL_LOOP_ACTIVE: ContextVar[bool] = ContextVar("tars_multimodal_loop_active", default=False)


def is_in_multimodal_tool_loop() -> bool:
    """True when the orchestrating LLM natively receives toolResult image blocks."""
    return bool(_MULTIMODAL_LOOP_ACTIVE.get())


@contextmanager
def multimodal_loop_context(active: bool = True) -> Iterator[None]:
    """Marks whether the active agent loop already inspects tool screenshots natively."""
    token = _MULTIMODAL_LOOP_ACTIVE.set(bool(active))
    try:
        yield
    finally:
        _MULTIMODAL_LOOP_ACTIVE.reset(token)


_IMAGE_CACHE_LOCK = threading.Lock()
_IMAGE_CACHE: "OrderedDict[Tuple[str, int, int], PreparedImage]" = OrderedDict()
_IMAGE_CACHE_LIMIT = 16

_BEDROCK_VISION_PREFIXES = (
    "claude-opus-4-6",
    "claude-sonnet-4-6",
    "claude-opus-4-5",
    "claude-sonnet-4-5",
    "claude-haiku-4-5",
    "claude-opus-4-7",
    "claude-opus-4-8",
    "claude-opus-4",
    "claude-sonnet-4",
    "claude-haiku-4",
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-haiku-5",
    "claude-3-7-sonnet",
    "claude-3-5-sonnet",
    "claude-3-opus",
    "claude-3-sonnet",
    "claude-3-haiku",
    "amazon.nova-pro",
    "amazon.nova-lite",
    "amazon.nova-premier",
)

_GROQ_VISION_MARKERS = (
    "llama-4-scout",
    "llama-4-maverick",
    "llama-3.2-11b-vision",
    "llama-3.2-90b-vision",
    "vision",
)

_NVIDIA_VISION_MARKERS = (
    "-vl",
    "vlm",
    "nemotron-3.5-super-vl",
    "cosmos-reason",
    "neva",
    "phi-3-vision",
    "phi-3.5-vision",
    "vision",
)

_GEMINI_VISION_MARKERS = (
    "gemini-2.5-",
    "gemini-3-",
    "gemini-3.",
    "gemini-2.0-",
    "gemini-1.5-",
    "gemini-flash-latest",
    "gemini-pro-latest",
    "gemini-flash-lite-latest",
)

_OPENROUTER_VISION_MARKERS = (
    "gemini",
    "claude-3",
    "claude-4",
    "claude-opus-4",
    "claude-sonnet-4",
    "claude-haiku-4",
    "gpt-4o",
    "gpt-4.1",
    "gpt-4-turbo",
    "gpt-5",
    "pixtral",
    "qwen2-vl",
    "qwen2.5-vl",
    "qwen3-vl",
    "llama-3.2-11b-vision",
    "llama-3.2-90b-vision",
    "llama-4",
    "vision",
)


@dataclass(frozen=True)
class PreparedImage:
    """Validated, resized, and size-bounded screenshot ready for multimodal LLM APIs."""

    source_path: str
    fmt: str  # "png" | "jpeg"
    mime_type: str  # "image/png" | "image/jpeg"
    data: bytes
    width: int
    height: int
    orig_width: int
    orig_height: int
    orig_bytes: int
    source_sha256: str
    payload_sha256: str

    @property
    def compressed_bytes(self) -> int:
        return len(self.data)

    def to_base64(self) -> str:
        return base64.b64encode(self.data).decode("ascii")

    def to_data_uri(self) -> str:
        return f"data:{self.mime_type};base64,{self.to_base64()}"

    def metadata_dict(self) -> Dict[str, Any]:
        return {
            "source_path": self.source_path,
            "format": self.fmt,
            "mime_type": self.mime_type,
            "width": self.width,
            "height": self.height,
            "orig_width": self.orig_width,
            "orig_height": self.orig_height,
            "orig_bytes": self.orig_bytes,
            "compressed_bytes": len(self.data),
            "source_sha256": self.source_sha256,
            "payload_sha256": self.payload_sha256,
        }


def detect_vision_capability(provider: str, model: Optional[str] = None) -> Dict[str, Any]:
    """
    Determines explicitly whether ``(provider, model)`` genuinely supports multimodal image inputs.
    Never assumes a model supports vision without an explicit known capability match.
    """
    prov = (provider or "").strip().lower()
    mod = (model or "").strip().lower()

    if not prov:
        return {
            "provider": prov,
            "model": model or "",
            "supports_vision": False,
            "supports_tool_result_images": False,
            "transport": None,
            "image_formats": (),
            "reason": "No LLM provider specified.",
        }

    if prov == "bedrock":
        normalized = re.sub(r"^(?:global|us|eu|apac|in)\.(?:anthropic\.)?", "", mod)
        normalized = normalized.removeprefix("anthropic.")
        supported = any(marker in mod or normalized.startswith(marker) for marker in _BEDROCK_VISION_PREFIXES)
        return {
            "provider": "bedrock",
            "model": model or "",
            "supports_vision": supported,
            "supports_tool_result_images": supported,
            "transport": "bedrock_converse_image_block" if supported else None,
            "image_formats": ("png", "jpeg", "gif", "webp") if supported else (),
            "reason": (
                ""
                if supported
                else f"Bedrock model '{model}' is not in the verified multimodal vision registry."
            ),
        }

    if prov == "gemini":
        if "-tts" in mod or "embedding" in mod or "imagen" in mod:
            supported = False
        elif not mod:
            supported = True
        else:
            supported = any(marker in mod for marker in _GEMINI_VISION_MARKERS)
        return {
            "provider": "gemini",
            "model": model or "",
            "supports_vision": supported,
            "supports_tool_result_images": False,
            "transport": "google_genai_part" if supported else None,
            "image_formats": ("png", "jpeg", "webp") if supported else (),
            "reason": "" if supported else f"Gemini model '{model}' does not accept general vision input.",
        }

    if prov == "groq":
        supported = bool(mod) and any(marker in mod for marker in _GROQ_VISION_MARKERS)
        return {
            "provider": "groq",
            "model": model or "",
            "supports_vision": supported,
            "supports_tool_result_images": False,
            "transport": "openai_image_url" if supported else None,
            "image_formats": ("png", "jpeg") if supported else (),
            "reason": (
                ""
                if supported
                else f"Groq model '{model or 'default'}' is text-only and does not support image inputs."
            ),
        }

    if prov == "nvidia":
        if "embed" in mod:
            supported = False
        else:
            supported = bool(mod) and any(marker in mod for marker in _NVIDIA_VISION_MARKERS)
        return {
            "provider": "nvidia",
            "model": model or "",
            "supports_vision": supported,
            "supports_tool_result_images": False,
            "transport": "openai_image_url" if supported else None,
            "image_formats": ("png", "jpeg") if supported else (),
            "reason": (
                ""
                if supported
                else f"NVIDIA model '{model or 'default'}' is text-only and does not support image inputs."
            ),
        }

    if prov == "openrouter":
        supported = bool(mod) and any(marker in mod for marker in _OPENROUTER_VISION_MARKERS)
        return {
            "provider": "openrouter",
            "model": model or "",
            "supports_vision": supported,
            "supports_tool_result_images": False,
            "transport": "openai_image_url" if supported else None,
            "image_formats": ("png", "jpeg") if supported else (),
            "reason": (
                ""
                if supported
                else f"OpenRouter model '{model or 'unknown'}' has no verified vision support."
            ),
        }

    return {
        "provider": prov,
        "model": model or "",
        "supports_vision": False,
        "supports_tool_result_images": False,
        "transport": None,
        "image_formats": (),
        "reason": f"Provider '{provider}' does not have verified vision capability metadata.",
    }


def _clear_image_cache() -> None:
    with _IMAGE_CACHE_LOCK:
        _IMAGE_CACHE.clear()


def prepare_image_payload(
    image_path: str | Path,
    *,
    max_edge: int = 1280,
    max_bytes: int = 400_000,
    use_cache: bool = True,
) -> Tuple[Optional[PreparedImage], Optional[str]]:
    """
    Validates an image file on disk, downscales oversized dimensions, and compresses
    to compact PNG/JPEG bytes within ``max_bytes`` to keep multimodal tokens low.

    Returns ``(PreparedImage, None)`` on success or ``(None, error_reason)`` when
    missing, empty, corrupt, or non-image (such as mock/text file paths in tests).
    """
    if not image_path:
        return None, "No image path provided."
    try:
        path = Path(image_path)
    except Exception as exc:
        return None, f"Invalid image path: {exc}"

    if not path.exists() or not path.is_file():
        return None, f"Screenshot file not found: '{path}'."

    try:
        raw = path.read_bytes()
    except Exception as exc:
        return None, f"Could not read image '{path}': {exc}"

    if not raw:
        return None, f"Screenshot file '{path}' is empty (0 bytes)."

    src_sha = hashlib.sha256(raw).hexdigest()
    cache_key = (src_sha, int(max_edge), int(max_bytes))
    if use_cache:
        with _IMAGE_CACHE_LOCK:
            cached = _IMAGE_CACHE.get(cache_key)
            if cached is not None:
                _IMAGE_CACHE.move_to_end(cache_key)
                return cached, None

    try:
        from PIL import Image
    except ImportError:
        return None, "Pillow is not installed; cannot preprocess screenshots."

    try:
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            orig_w, orig_h = img.size
            if orig_w <= 0 or orig_h <= 0:
                return None, "Image has zero width or height."

            work = img
            longest = max(orig_w, orig_h)
            if max_edge > 0 and longest > max_edge:
                scale = float(max_edge) / float(longest)
                new_w = max(1, int(round(orig_w * scale)))
                new_h = max(1, int(round(orig_h * scale)))
                resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
                work = work.resize((new_w, new_h), resample=resample)
            cur_w, cur_h = work.size

            # Keep sharp UI text in PNG when already compact; switch to JPEG if larger.
            png_buf = io.BytesIO()
            work_rgb = work.convert("RGB") if work.mode not in ("RGB", "RGBA", "L") else work
            work_rgb.save(png_buf, format="PNG", optimize=True)
            png_bytes = png_buf.getvalue()

            if len(png_bytes) <= min(220_000, max_bytes):
                chosen_bytes = png_bytes
                chosen_fmt = "png"
                chosen_mime = "image/png"
            else:
                rgb = work.convert("RGB") if work.mode != "RGB" else work
                chosen_bytes = b""
                for quality in (84, 72, 60, 48):
                    j_buf = io.BytesIO()
                    rgb.save(j_buf, format="JPEG", quality=quality, optimize=True)
                    chosen_bytes = j_buf.getvalue()
                    if len(chosen_bytes) <= max_bytes:
                        break
                # If resized PNG somehow still beat JPEG cleanly and stays under max_bytes, keep sharper PNG
                if len(png_bytes) <= max_bytes and len(png_bytes) <= len(chosen_bytes):
                    chosen_bytes = png_bytes
                    chosen_fmt = "png"
                    chosen_mime = "image/png"
                else:
                    chosen_fmt = "jpeg"
                    chosen_mime = "image/jpeg"

        prepared = PreparedImage(
            source_path=str(path),
            fmt=chosen_fmt,
            mime_type=chosen_mime,
            data=chosen_bytes,
            width=cur_w,
            height=cur_h,
            orig_width=orig_w,
            orig_height=orig_h,
            orig_bytes=len(raw),
            source_sha256=src_sha,
            payload_sha256=hashlib.sha256(chosen_bytes).hexdigest(),
        )
        if use_cache:
            with _IMAGE_CACHE_LOCK:
                _IMAGE_CACHE[cache_key] = prepared
                while len(_IMAGE_CACHE) > _IMAGE_CACHE_LIMIT:
                    _IMAGE_CACHE.popitem(last=False)
        return prepared, None
    except Exception as exc:
        return None, f"Invalid or unreadable image file '{path.name}': {exc}"


STRUCTURED_SCREEN_PROMPT = """Analyze the Windows desktop screenshot carefully and respond ONLY with a valid JSON object matching this exact schema:
{
  "screen_summary": "1-2 concise factual sentences describing what is visible.",
  "active_window": "Title/name of the focused foreground application or 'Unknown'",
  "visible_windows": ["List of clearly visible window titles or app names"],
  "application_state": "Current UI screen/mode/state (e.g. 'editor ready', 'login form', 'error modal', 'loading')",
  "recognized_controls": [
    {"label": "Control label or text", "kind": "button|input|menu|tab|dialog|link|text", "location": "brief visual placement"}
  ],
  "dialogs_or_errors": ["Any visible confirmation prompt, warning banner, or error dialog (empty list if none)"],
  "unexpected_screen": false,
  "recommended_next_action": {
    "action_type": "none|click|type|hotkey|focus_window|wait|confirm_with_user",
    "target": "Control or window target if applicable",
    "reason": "Why this step makes progress toward the goal"
  },
  "confidence": "high|medium|low"
}"""


def parse_visual_scene(raw_text: str) -> Dict[str, Any]:
    """Parses structured JSON visual reasoning output with a safe prose fallback."""
    clean = (raw_text or "").strip()
    parsed: Optional[Dict[str, Any]] = None
    if clean:
        candidates = [clean]
        fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", clean, re.IGNORECASE)
        if fenced:
            candidates.insert(0, fenced.group(1))
        brace_match = re.search(r"(\{[\s\S]*\})", clean)
        if brace_match and brace_match.group(1) not in candidates:
            candidates.append(brace_match.group(1))
        for cand in candidates:
            try:
                obj = json.loads(cand)
                if isinstance(obj, dict):
                    parsed = obj
                    break
            except Exception:
                continue

    if parsed is None:
        return {
            "structured": False,
            "screen_summary": clean or "No visual summary returned.",
            "active_window": "",
            "visible_windows": [],
            "application_state": "unknown",
            "recognized_controls": [],
            "dialogs_or_errors": [],
            "unexpected_screen": False,
            "recommended_next_action": {"action_type": "none", "target": "", "reason": ""},
            "confidence": "low",
        }

    out = {
        "structured": True,
        "screen_summary": str(parsed.get("screen_summary") or clean or "Screen analyzed.").strip(),
        "active_window": str(parsed.get("active_window") or "").strip(),
        "visible_windows": list(parsed.get("visible_windows") or []) if isinstance(parsed.get("visible_windows"), list) else [],
        "application_state": str(parsed.get("application_state") or "unknown").strip(),
        "recognized_controls": list(parsed.get("recognized_controls") or []) if isinstance(parsed.get("recognized_controls"), list) else [],
        "dialogs_or_errors": list(parsed.get("dialogs_or_errors") or []) if isinstance(parsed.get("dialogs_or_errors"), list) else [],
        "unexpected_screen": bool(parsed.get("unexpected_screen", False)),
        "recommended_next_action": (
            parsed.get("recommended_next_action")
            if isinstance(parsed.get("recommended_next_action"), dict)
            else {"action_type": "none", "target": "", "reason": ""}
        ),
        "confidence": str(parsed.get("confidence") or "medium").strip().lower(),
    }
    if isinstance(parsed.get("goal_achieved"), bool):
        out["goal_achieved"] = parsed["goal_achieved"]
    return out
