"""Configurable LLM provider adapter with structured multi-turn tool calling for TARS."""
import os
import re
import time
import logging
import inspect
import json
import traceback
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable

from core.llm_backends import (
    BEDROCK_DEFAULT_MODEL,
    BEDROCK_DEFAULT_REGION,
    BEDROCK_OPUS_45_INPUT_COST_PER_1M,
    BEDROCK_OPUS_45_OUTPUT_COST_PER_1M,
    BedrockClaudeBackend,
    OpenAICompatibleBackend,
    arg_descriptions as _backend_arg_descriptions,
    json_schema_for as _backend_json_schema_for,
    to_openai_tool_schema as _backend_openai_tool_schema,
)

NVIDIA_DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
NVIDIA_DEFAULT_URL = "https://integrate.api.nvidia.com/v1"
GROQ_DEFAULT_URL = "https://api.groq.com/openai/v1"
GROQ_DEFAULT_MODEL = "openai/gpt-oss-20b"

# Leading words that mean "send X Y" is not a real WhatsApp contact.  Mirrors
# TARSAgent.WHATSAPP_SEND_STOPWORDS so the LLM loop can reject a misheard
# bare-send before it fires a message at a non-existent contact.
_BARE_SEND_STOPWORDS = frozenset({
    "a", "an", "the", "this", "that", "it", "my", "your", "hello", "hi",
    "hey", "message", "msg", "messg", "mesg", "text", "email", "mail",
    "file", "files", "attachment", "photo", "image", "doc", "document",
    "report", "link", "invite", "reminder", "thanks", "please", "another",
    "one", "us", "me", "you", "them", "him", "her",
})


# Set up dedicated logger for LLM interactions
logger = logging.getLogger("TARS.LLM")
log_dir = Path(__file__).resolve().parent.parent / "logs"
log_dir.mkdir(parents=True, exist_ok=True)
log_file = log_dir / "tars.log"

if not logger.handlers:
    logger.setLevel(logging.INFO)
    try:
        fh = logging.FileHandler(str(log_file), encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logger.addHandler(fh)
    except Exception:
        pass
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("[TARS LLM] %(levelname)s: %(message)s"))
    logger.addHandler(sh)


def _strip_tool_markers(text: str) -> str:
    """Removes internal ``[tools: ...]`` history markers a model may echo back."""
    if not text:
        return text
    return re.sub(r"\s*\[tools:[^\]]*\]", "", text).strip()


def _loop_guard(
    tool_name: str,
    tool_args: Dict[str, Any],
    result: Any,
    tool_fails: Dict[str, int],
) -> Optional[Dict[str, Any]]:
    """
    Returns a stop-result when the model is spinning instead of making progress.

    Two triggers: a tool that needs user confirmation (the model cannot answer it,
    so further turns only add latency), and one tool that keeps failing.
    """
    if isinstance(result, dict) and result.get("requires_confirmation"):
        return {
            "success": False,
            "response": (
                result.get("error")
                or result.get("message")
                or f"Tool '{tool_name}' needs confirmation."
            ),
            "error": "confirmation required",
            "requires_confirmation": True,
            "tool": tool_name,
            "args": tool_args,
        }
    if isinstance(result, dict) and result.get("success") is False:
        tool_fails[tool_name] = tool_fails.get(tool_name, 0) + 1
        if tool_fails[tool_name] >= 3:
            return {
                "success": False,
                "response": f"Tool '{tool_name}' failed {tool_fails[tool_name]} times. Stopping.",
                "error": result.get("error") or result.get("message"),
            }
    else:
        tool_fails[tool_name] = 0
    return None


def _log_provider_exception(message: str, exc: Exception) -> None:
    """Shows a short console error while retaining the traceback in tars.log."""
    logger.error("%s: %s", message, exc)
    try:
        with open(log_file, "a", encoding="utf-8") as log_handle:
            log_handle.write(traceback.format_exc())
    except OSError:
        pass


# Hosted gateways and agent products sometimes answer HTTP 200 with a product or
# upgrade notice ("this version is no longer supported, download the latest
# build") instead of a completion. Speaking that as TARS's own answer is never
# useful, so the tool-calling loops treat it as a provider failure.
_GATEWAY_NOTICE_MARKERS = (
    "no longer supported",
    "please download and install the latest version",
    "to continue using the agent",
    "unlock our latest models",
    "unsupported client",
    "unsupported version",
)


SETTINGS_PATH = Path(__file__).resolve().parent.parent / "config" / "settings.yaml"


def _load_llm_settings() -> Dict[str, Any]:
    """
    Reads the ``llm`` block from config/settings.yaml.

    The file is authoritative for provider and model selection; a missing or
    unreadable file yields an empty mapping so environment defaults apply.
    """
    from core.config_loader import get_llm_settings

    return get_llm_settings(SETTINGS_PATH)


def _bedrock_pricing_for_model(model_id: str, bedrock_cfg: Dict[str, Any]) -> tuple[float, float]:
    """Returns per-1M USD (input, output) pricing for known Claude tiers on Bedrock."""
    cfg_model = str(bedrock_cfg.get("model_id") or "").strip()
    if cfg_model and model_id == cfg_model:
        return (
            float(bedrock_cfg.get("cost_per_1m_input_usd", BEDROCK_OPUS_45_INPUT_COST_PER_1M)),
            float(bedrock_cfg.get("cost_per_1m_output_usd", BEDROCK_OPUS_45_OUTPUT_COST_PER_1M)),
        )
    low = (model_id or "").lower()
    if "haiku" in low:
        return (1.00, 5.00)
    if "sonnet" in low:
        return (3.00, 15.00)
    return (
        float(bedrock_cfg.get("cost_per_1m_input_usd", BEDROCK_OPUS_45_INPUT_COST_PER_1M)),
        float(bedrock_cfg.get("cost_per_1m_output_usd", BEDROCK_OPUS_45_OUTPUT_COST_PER_1M)),
    )


def is_gateway_notice(text: str) -> bool:
    """True when a completion body is really an upstream product/upgrade notice."""
    if not text or len(text) > 600:
        return False
    lowered = text.casefold()
    hits = sum(1 for marker in _GATEWAY_NOTICE_MARKERS if marker in lowered)
    if hits == 0:
        return False
    # Require a corroborating signal so an ordinary answer that merely mentions
    # a version is not discarded.
    return hits >= 2 or "http" in lowered or "download" in lowered


class LLMProvider:
    """
    Unified AI provider adapter for TARS across Amazon Bedrock (Claude), Groq, and NVIDIA NIM.
    Supports structured tool calling, multi-step conversation planning,
    and automatic tool execution recovery.
    """

    def __init__(self, provider: Optional[str] = None, model: Optional[str] = None):
        # config/settings.yaml is authoritative for the provider and model.  The
        # environment only fills a gap, so a stale .env cannot silently swap the
        # configured provider for an unreachable one.
        settings_llm = _load_llm_settings()
        configured_provider = str(settings_llm.get("provider") or "").strip().lower()
        self.provider = (provider or configured_provider or os.getenv("AI_PROVIDER", "groq")).lower()
        settings_model = str(settings_llm.get("model") or "").strip() if self.provider == configured_provider else ""

        self._backend: Optional[BedrockClaudeBackend] = None
        self.region: str = BEDROCK_DEFAULT_REGION
        self.client = None
        self.nvidia_base_url = os.getenv("NVIDIA_BASE_URL", NVIDIA_DEFAULT_URL).rstrip("/")
        self.groq_base_url = os.getenv("GROQ_BASE_URL", GROQ_DEFAULT_URL).rstrip("/")
        self._quota_exhausted_until = 0.0
        # model name -> epoch seconds until which that model is skipped
        self._model_pause_until: Dict[str, float] = {}
        self._load_model_health()

        if self.provider == "bedrock":
            bedrock_cfg = settings_llm.get("bedrock") if isinstance(settings_llm.get("bedrock"), dict) else {}
            chosen_model = (
                model
                or str(bedrock_cfg.get("model_id") or "").strip()
                or settings_model
                or os.getenv("BEDROCK_MODEL_ID")
                or os.getenv("BEDROCK_CLAUDE_MODEL")
                or (os.getenv("AI_MODEL") if os.getenv("AI_PROVIDER", "").lower() == "bedrock" else None)
                or BEDROCK_DEFAULT_MODEL
            )
            in_cost_1m, out_cost_1m = _bedrock_pricing_for_model(chosen_model, bedrock_cfg)
            self._backend = BedrockClaudeBackend(
                model_id=chosen_model,
                region=str(bedrock_cfg.get("region") or "").strip() or None,
                profile_name=str(bedrock_cfg.get("profile") or "").strip() or None,
                temperature=float(settings_llm.get("temperature", 0.3)),
                max_output_tokens=int(settings_llm.get("max_output_tokens", 2048)),
                streaming=str(os.getenv("BEDROCK_STREAMING", bedrock_cfg.get("streaming", False))).lower() in {"1", "true", "yes"},
                max_retries=int(bedrock_cfg.get("max_retries", 2)),
                input_cost_per_1m_usd=in_cost_1m,
                output_cost_per_1m_usd=out_cost_1m,
            )
            self.model = self._backend.model_id
            self.region = self._backend.region
            self.client = self._backend.client
        else:
            if self.provider == "nvidia":
                default_model = NVIDIA_DEFAULT_MODEL
                model_env = os.getenv("NVIDIA_MODEL") or (
                    os.getenv("AI_MODEL") if os.getenv("AI_PROVIDER", "").lower() == "nvidia" else None
                )
            elif self.provider == "groq":
                default_model = GROQ_DEFAULT_MODEL
                model_env = os.getenv("GROQ_MODEL") or (
                    os.getenv("AI_MODEL") if os.getenv("AI_PROVIDER", "").lower() == "groq" else None
                )
            else:
                # Unknown provider -> default to groq
                self.provider = "groq"
                default_model = GROQ_DEFAULT_MODEL
                model_env = os.getenv("GROQ_MODEL")

            self.model = model or settings_model or model_env or default_model
            self._init_client()
            self._backend = OpenAICompatibleBackend(self)

    def _init_client(self) -> None:
        if self.provider == "bedrock":
            if self._backend is None:
                settings_llm = _load_llm_settings()
                bedrock_cfg = settings_llm.get("bedrock") if isinstance(settings_llm.get("bedrock"), dict) else {}
                self._backend = BedrockClaudeBackend(
                    model_id=self.model,
                    region=str(bedrock_cfg.get("region") or "").strip() or None,
                    profile_name=str(bedrock_cfg.get("profile") or "").strip() or None,
                    temperature=float(settings_llm.get("temperature", 0.3)),
                    max_output_tokens=int(settings_llm.get("max_output_tokens", 2048)),
                    streaming=str(os.getenv("BEDROCK_STREAMING", bedrock_cfg.get("streaming", False))).lower() in {"1", "true", "yes"},
                    max_retries=int(bedrock_cfg.get("max_retries", 2)),
                    input_cost_per_1m_usd=float(bedrock_cfg.get("cost_per_1m_input_usd", BEDROCK_OPUS_45_INPUT_COST_PER_1M)),
                    output_cost_per_1m_usd=float(bedrock_cfg.get("cost_per_1m_output_usd", BEDROCK_OPUS_45_OUTPUT_COST_PER_1M)),
                )
            else:
                self._backend._init_client()
            self.client = self._backend.client
        elif self.provider == "nvidia":
            key = os.getenv("NVIDIA_API_KEY")
            if key and key != "your_nvidia_api_key_here":
                try:
                    from openai import OpenAI
                    self.client = OpenAI(
                        base_url=self.nvidia_base_url,
                        api_key=key,
                        default_headers={
                            "HTTP-Referer": "https://github.com/Shafyydev/TARS",
                            "X-Title": "TARS AI Desktop Assistant",
                        }
                    )
                except Exception as e:
                    logger.error(f"Failed to initialize NVIDIA client: {e}")
                    self.client = None
            else:
                self.client = None
        elif self.provider == "groq":
            key = os.getenv("GROQ_API_KEY")
            if key and key != "your_groq_api_key_here":
                try:
                    from openai import OpenAI
                    self.client = OpenAI(
                        base_url=self.groq_base_url,
                        api_key=key,
                        default_headers={
                            "HTTP-Referer": "https://github.com/Shafyydev/TARS",
                            "X-Title": "TARS AI Desktop Assistant",
                        }
                    )
                except Exception as e:
                    logger.error(f"Failed to initialize Groq client: {e}")
                    self.client = None
            else:
                self.client = None

    def available(self) -> bool:
        """Returns True if the client is configured and not under an active rate limit pause."""
        if self._backend is not None and self.provider == "bedrock":
            if self.client is not None and self._backend.client is None:
                self._backend.client = self.client
            return self._backend.available()
        if not self.client:
            return False
        # Circuit breaker applies to every provider, including gateways whose
        # health endpoint stays up while the routed model keeps failing.
        if time.time() < self._quota_exhausted_until:
            return False
        return True

    def unavailable_reason(self) -> str:
        """
        Returns a specific explanation of why this provider cannot run, or an
        empty string when it is usable.

        ``available()`` only reports a boolean, which made every failure look
        identical from the outside.
        """
        if self._backend is not None and self.provider == "bedrock":
            return self._backend.unavailable_reason()
        if not self.client:
            if self.provider == "nvidia":
                return "NVIDIA_API_KEY is not configured"
            if self.provider == "groq":
                return "GROQ_API_KEY is not configured"
            if self.provider == "bedrock":
                return "Amazon Bedrock credentials are not configured"
            return f"client for provider '{self.provider}' could not be created"

        if time.time() < self._quota_exhausted_until:
            remaining = int(self._quota_exhausted_until - time.time())
            return f"paused after a rate limit for another {remaining}s"

        return ""

    def mark_quota_exhausted(self, duration_sec: float = 60.0) -> None:
        """Applies a temporary circuit breaker when API rate limits are reached."""
        self._quota_exhausted_until = time.time() + duration_sec
        if self._backend is not None and self.provider == "bedrock":
            self._backend.mark_quota_exhausted(duration_sec)

    def _models_in_pause(self, candidates: List[str]) -> List[str]:
        """Drops models that are inside their transient-failure pause."""
        now = time.time()
        return [m for m in candidates if now >= self._model_pause_until.get(m, 0.0)]

    def _pause_model(self, model_name: str, duration_sec: float = 120.0) -> None:
        """Pauses one model after a timeout or overload so later turns skip it."""
        if model_name:
            self._model_pause_until[model_name] = time.time() + duration_sec
            self._save_model_health()

    def _save_model_health(self) -> None:
        """Persists model pauses so a restart does not pay the timeout again."""
        try:
            path = Path(__file__).resolve().parent.parent / "logs" / "model_health.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            now = time.time()
            live = {m: until for m, until in self._model_pause_until.items() if until > now}
            path.write_text(json.dumps(live), encoding="utf-8")
        except Exception:
            pass

    def _load_model_health(self) -> None:
        """Restores model pauses written by an earlier run."""
        try:
            path = Path(__file__).resolve().parent.parent / "logs" / "model_health.json"
            if not path.exists():
                return
            data = json.loads(path.read_text(encoding="utf-8") or "{}")
            now = time.time()
            self._model_pause_until = {
                str(model): float(until)
                for model, until in data.items()
                if float(until) > now
            }
        except Exception:
            self._model_pause_until = {}

    def switch_provider(self, provider: str, model: Optional[str] = None) -> Dict[str, Any]:
        """Switches the active LLM provider and optional model at runtime."""
        prov = (provider or "").strip().lower()
        if prov not in {"bedrock", "nvidia", "groq"}:
            return {"success": False, "error": f"Unsupported provider '{provider}'. Only 'bedrock', 'groq', and 'nvidia' are available."}

        settings_llm = _load_llm_settings()
        bedrock_cfg = settings_llm.get("bedrock") if isinstance(settings_llm.get("bedrock"), dict) else {}
        defaults = {
            "bedrock": str(bedrock_cfg.get("model_id") or "").strip() or os.getenv("BEDROCK_MODEL_ID") or BEDROCK_DEFAULT_MODEL,
            "nvidia": os.getenv("NVIDIA_MODEL") or NVIDIA_DEFAULT_MODEL,
            "groq": os.getenv("GROQ_MODEL") or GROQ_DEFAULT_MODEL,
        }
        self.provider = prov
        self.model = (model or "").strip() or defaults[prov]
        self._quota_exhausted_until = 0.0
        self._backend = None
        self.client = None
        self._init_client()
        return {
            "success": True,
            "provider": self.provider,
            "model": self.model,
            "available": self.available(),
            "reason": self.unavailable_reason(),
        }

    def verify_bedrock_access(self) -> Dict[str, Any]:
        """Verifies live AWS authentication and requested Claude model access in Bedrock."""
        backend = self._backend if (self.provider == "bedrock" and self._backend is not None) else BedrockClaudeBackend(model_id=self.model)
        return backend.verify_bedrock_access()

    @classmethod
    def list_provider_statuses(cls) -> List[Dict[str, Any]]:
        """Probes all supported LLM backends and reports configuration and live availability."""
        statuses: List[Dict[str, Any]] = []
        for prov in ("bedrock", "groq", "nvidia"):
            probe = cls(provider=prov)
            avail = probe.available()
            statuses.append({
                "provider": prov,
                "model": probe.model,
                "available": avail,
                "supports_vision": probe.supports_vision(),
                "reason": "" if avail else probe.unavailable_reason(),
            })
        return statuses

    def capabilities(self) -> Dict[str, Any]:
        """Returns explicit multimodal and provider capabilities for the active backend/model."""
        from core.vision import detect_vision_capability

        if self._backend is not None and self.provider == "bedrock":
            return self._backend.vision_capabilities()
        return detect_vision_capability(self.provider, self.model)

    def supports_vision(self) -> bool:
        """True only when the active provider + model genuinely accepts image inputs."""
        return bool(self.capabilities().get("supports_vision", False))

    def analyze_image(
        self,
        prompt: str,
        image_path: str | Path,
        *,
        system_instruction: str = "",
        max_tokens: int = 700,
        timeout: float = 35.0,
    ) -> Dict[str, Any]:
        """
        Analyzes an image using the configured LLM provider when vision-capable.
        Fails explicitly on text-only models instead of fabricating multimodal understanding.
        """
        caps = self.capabilities()
        if not caps.get("supports_vision"):
            reason = caps.get("reason") or f"Provider '{self.provider}' model '{self.model}' does not support vision."
            return {
                "success": False,
                "error_type": "vision_unsupported",
                "provider": self.provider,
                "model": self.model,
                "error": reason,
                "response": reason,
            }

        if not self.available():
            reason = self.unavailable_reason() or "API key or credentials not configured"
            return {
                "success": False,
                "error_type": "provider_unavailable",
                "provider": self.provider,
                "model": self.model,
                "error": reason,
                "response": f"LLM unavailable: {reason}.",
            }

        if self.provider == "bedrock":
            if self._backend is None:
                self._init_client()
            if self.client is not None and self._backend is not None and self._backend.client is None:
                self._backend.client = self.client
            assert self._backend is not None
            return self._backend.analyze_image(
                prompt=prompt,
                image_path=image_path,
                system_instruction=system_instruction,
                max_tokens=max_tokens,
                timeout=timeout,
            )

        from core.vision import prepare_image_payload

        prepared, img_err = prepare_image_payload(image_path)
        if prepared is None:
            return {
                "success": False,
                "error_type": "invalid_image",
                "provider": self.provider,
                "model": self.model,
                "error": img_err or "Invalid image file.",
                "response": img_err or "Invalid image file.",
            }

        clean_sys = (system_instruction or "").strip() or (
            "You are TARS visual desktop inspector. Describe only what is factually visible."
        )
        t_start = time.perf_counter()
        try:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": clean_sys},
                    {
                        "role": "user",
                        "content": [
                            {"type": "image_url", "image_url": {"url": prepared.to_data_uri()}},
                            {"type": "text", "text": (prompt or "").strip() or "Describe this screen."},
                        ],
                    },
                ],
                max_tokens=max(128, min(int(max_tokens), 2048)),
                timeout=timeout,
            )
            if not resp.choices or not resp.choices[0].message.content:
                return {
                    "success": False,
                    "error_type": "empty_response",
                    "provider": self.provider,
                    "model": self.model,
                    "error": f"{self.provider} returned an empty vision response.",
                    "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
                    "image": prepared.metadata_dict(),
                }
            text = str(resp.choices[0].message.content).strip()
            usage_obj = getattr(resp, "usage", None)
            in_tok = int(getattr(usage_obj, "prompt_tokens", 0) or 0) if usage_obj is not None else 0
            out_tok = int(getattr(usage_obj, "completion_tokens", 0) or 0) if usage_obj is not None else 0
            return {
                "success": True,
                "analysis": text,
                "response": text,
                "usage": {
                    "input_tokens": in_tok,
                    "output_tokens": out_tok,
                    "total_tokens": in_tok + out_tok,
                },
                "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
                "provider": self.provider,
                "model": self.model,
                "image": prepared.metadata_dict(),
            }
        except Exception as exc:
            err_msg = str(exc)
            _log_provider_exception(f"{self.provider} vision execution failed with '{self.model}'", exc)
            if "429" in err_msg or "rate limit" in err_msg.lower():
                self.mark_quota_exhausted(60.0)
            return {
                "success": False,
                "error_type": "vision_request_failed",
                "provider": self.provider,
                "model": self.model,
                "error": err_msg,
                "response": f"Vision analysis unavailable: {err_msg.splitlines()[0][:90]}.",
                "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
                "image": prepared.metadata_dict(),
            }

    @staticmethod
    def _finalize_loop_reply(
        final_text: str,
        steps: List[Dict[str, Any]],
        model_name: str,
    ) -> Dict[str, Any]:
        """Formats the terminal reply of any ReAct tool loop consistently."""
        if steps:
            any_ok = any(
                (step.get("result") or {}).get("success") is not False
                for step in steps
                if isinstance(step.get("result"), dict)
            )
            return {
                "success": any_ok,
                "response": final_text,
                "steps": steps,
                "model": model_name,
            }
        # The model replied without running a single tool; the caller decides
        # whether that is an answer or an unfulfilled action.
        return {
            "success": True,
            "response": final_text,
            "steps": [],
            "model": model_name,
            "no_tool_calls": True,
        }

    def run_tool_agent_loop(
        self,
        prompt: str,
        system_instruction: str,
        tools_list: List[Callable],
        tool_executor: Callable[[str, Dict[str, Any]], Any],
        history: Optional[List[Dict[str, Any]]] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        max_iterations: int = 5,
        timeout: float = 25.0,
        *,
        image_paths: Optional[List[str]] = None,
        attach_tool_images: bool = True,
    ) -> Optional[Dict[str, Any]]:
        """
        Executes a closed-loop multi-step ReAct agent using native tool calling.
        Supports multimodal image inputs when the active provider/model allows them.
        """
        if not self.available():
            if self._backend is not None and self.provider == "bedrock":
                reason = self._backend.unavailable_reason()
            elif self.provider == "nvidia":
                reason = "NVIDIA_API_KEY not configured or rate limit pause in effect"
            elif self.provider == "groq":
                reason = "GROQ_API_KEY not configured or rate limit pause in effect"
            else:
                reason = self.unavailable_reason() or "API key not configured or rate limit pause in effect"
            logger.warning(f"LLM execution skipped: {reason}")
            return {
                "success": False,
                "response": f"LLM unavailable: {reason}.",
                "error": reason,
                "steps": []
            }

        if self.provider == "bedrock":
            return self._run_bedrock_tool_agent_loop(
                prompt, system_instruction, tools_list, tool_executor,
                history, user_preferences, on_status, max_iterations, timeout,
                image_paths=image_paths, attach_tool_images=attach_tool_images,
            )
        elif self.provider == "nvidia":
            return self._run_nvidia_tool_agent_loop(
                prompt, system_instruction, tools_list, tool_executor,
                history, user_preferences, on_status, max_iterations, timeout,
                image_paths=image_paths, attach_tool_images=attach_tool_images,
            )
        elif self.provider == "groq":
            return self._run_groq_tool_agent_loop(
                prompt, system_instruction, tools_list, tool_executor,
                history, user_preferences, on_status, max_iterations, timeout,
                image_paths=image_paths, attach_tool_images=attach_tool_images,
            )

        return {
            "success": False,
            "response": f"LLM unavailable: provider '{self.provider}' is not supported.",
            "error": f"Unsupported provider: {self.provider}",
            "steps": [],
        }

    def _run_bedrock_tool_agent_loop(
        self,
        prompt: str,
        system_instruction: str,
        tools_list: List[Callable],
        tool_executor: Callable[[str, Dict[str, Any]], Any],
        history: Optional[List[Dict[str, Any]]] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        max_iterations: int = 5,
        timeout: float = 40.0,
        *,
        image_paths: Optional[List[str]] = None,
        attach_tool_images: bool = True,
    ) -> Dict[str, Any]:
        """Runs multi-turn ReAct tool calling loop via Amazon Bedrock Converse API."""
        if self._backend is None:
            self._init_client()
        if self.client is not None and self._backend is not None and self._backend.client is None:
            self._backend.client = self.client
        assert self._backend is not None
        return self._backend.run_tool_loop(
            prompt=prompt,
            system_instruction=system_instruction,
            tools_list=tools_list,
            tool_executor=tool_executor,
            history=history,
            user_preferences=user_preferences,
            on_status=on_status,
            max_iterations=max_iterations,
            timeout=timeout,
            image_paths=image_paths,
            attach_tool_images=attach_tool_images,
            loop_guard_fn=_loop_guard,
            bare_send_stopwords=_BARE_SEND_STOPWORDS,
            with_history_summary=self._with_history_summary,
            log_exception_fn=_log_provider_exception,
        )

    @staticmethod
    def _json_schema_for(annotation: Any) -> Dict[str, Any]:
        """Maps a Python annotation to a JSON-schema fragment."""
        return _backend_json_schema_for(annotation)

    @staticmethod
    def _arg_descriptions(function: Callable) -> Dict[str, str]:
        """Extracts per-parameter descriptions from a tool's docstring Args block."""
        return _backend_arg_descriptions(function)

    @staticmethod
    def _openai_tool_schema(function: Callable) -> Dict[str, Any]:
        """Converts a registered Python tool into an OpenAI-compatible function schema."""
        return _backend_openai_tool_schema(function)
    @staticmethod
    def _strip_ollama_thinking(content: str) -> str:
        """Removes Qwen thinking text when a model emits it despite think=false."""
        if "</think>" in content:
            return content.rsplit("</think>", 1)[-1].strip()
        return content.strip()

    @staticmethod
    def _summarize_steps(steps: Any) -> str:
        """
        Compact one-line summary of executed tools.

        History rows keep the tool list separately from the message text, so the
        model previously could not see which tools it had already run.
        """
        if not isinstance(steps, list) or not steps:
            return ""
        parts: List[str] = []
        for step in steps[:6]:
            if not isinstance(step, dict):
                continue
            name = step.get("tool") or step.get("tool_name") or "tool"
            args = step.get("args") if isinstance(step.get("args"), dict) else {}
            arg_text = ", ".join(f"{k}={v}" for k, v in list(args.items())[:2])
            result = step.get("result")
            if isinstance(result, dict):
                if result.get("success") is False:
                    outcome = "failed"
                else:
                    outcome = str(result.get("message") or result.get("summary") or "ok")[:60]
            else:
                outcome = "ok"
            parts.append(f"{name}({arg_text}) -> {outcome}")
        return f"[tools: {'; '.join(parts)}]" if parts else ""

    @staticmethod
    def _with_history_summary(content: str, item: Dict[str, Any]) -> str:
        """Appends a compact tool summary to an assistant history entry."""
        if item.get("role") not in ("assistant", "tars", "model"):
            return content
        summary = LLMProvider._summarize_steps(item.get("tool_calls"))
        return f"{content}\n{summary}" if summary else content

    def _run_openai_compatible_loop(
        self,
        prompt: str,
        system_instruction: str,
        tools_list: List[Callable],
        tool_executor: Callable[[str, Dict[str, Any]], Any],
        history: Optional[List[Dict[str, Any]]] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        max_iterations: int = 5,
        timeout: float = 30.0,
        provider_name: str = "OpenRouter",
        *,
        image_paths: Optional[List[str]] = None,
        attach_tool_images: bool = True,
    ) -> Dict[str, Any]:
        """Runs multi-turn ReAct tool calling loop using OpenAI-compatible API (Groq/NVIDIA/OpenRouter)."""
        from core.vision import detect_vision_capability, prepare_image_payload

        vision_caps = detect_vision_capability(provider_name.lower(), self.model)
        vision_supported = bool(vision_caps.get("supports_vision"))
        if image_paths and not vision_supported:
            reason = vision_caps.get("reason") or f"Model '{self.model}' on {provider_name} does not support image inputs."
            return {
                "success": False,
                "error_type": "vision_unsupported",
                "provider": provider_name.lower(),
                "model": self.model,
                "response": reason,
                "error": reason,
                "steps": [],
            }

        if user_preferences:
            facts = "\n".join(f"- {key}: {value}" for key, value in user_preferences.items())
            system_instruction = f"{system_instruction}\n\n[USER PREFERENCES & STORED FACTS]\n{facts}"

        messages: List[Dict[str, Any]] = [{"role": "system", "content": system_instruction}]
        for item in history or []:
            role = item.get("role", "user")
            if role in {"assistant", "tars", "model"}:
                role = "assistant"
            if role not in {"user", "assistant"}:
                continue
            content = item.get("content")
            if isinstance(content, str) and content.strip():
                messages.append({
                    "role": role,
                    "content": self._with_history_summary(content.strip(), item),
                })

        if len(messages) > 1 and messages[-1].get("role") == "user" and messages[-1].get("content") == prompt:
            messages.pop()

        seen_image_hashes: set[str] = set()
        if image_paths and vision_supported:
            user_parts: List[Dict[str, Any]] = []
            for img_p in image_paths:
                prep, _ = prepare_image_payload(img_p)
                if prep is not None and prep.source_sha256 not in seen_image_hashes:
                    seen_image_hashes.add(prep.source_sha256)
                    user_parts.append({"type": "image_url", "image_url": {"url": prep.to_data_uri()}})
            user_parts.append({"type": "text", "text": prompt})
            messages.append({"role": "user", "content": user_parts if len(user_parts) > 1 else prompt})
        else:
            messages.append({"role": "user", "content": prompt})

        tool_schemas = [self._openai_tool_schema(function) for function in tools_list] if tools_list else []
        steps: List[Dict[str, Any]] = []
        from tools.verification import is_task_cancelled

        failed_calls: Dict[str, int] = {}
        tool_fails: Dict[str, int] = {}
        total_in = 0
        total_out = 0
        t_start = time.perf_counter()

        def _usage_meta() -> Dict[str, Any]:
            return {
                "usage": {
                    "input_tokens": total_in,
                    "output_tokens": total_out,
                    "total_tokens": total_in + total_out,
                },
                "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
                "provider": provider_name.lower(),
            }

        try:
            configured_max = int(_load_llm_settings().get("max_output_tokens") or 1024)
        except Exception:
            configured_max = 1024
        max_tokens = max(256, min(configured_max, 2048))

        try:
            for iteration in range(max_iterations):
                if is_task_cancelled():
                    logger.info("%s loop cancelled before iteration %s", provider_name, iteration + 1)
                    return {
                        "success": False,
                        "cancelled": True,
                        "response": "Task cancelled.",
                        "steps": steps,
                        **_usage_meta(),
                    }
                if on_status and iteration > 0:
                    on_status(f"Reasoning next step (step {iteration + 1})...")

                call_kwargs: Dict[str, Any] = {
                    "model": self.model,
                    "messages": messages,
                    "temperature": float(_load_llm_settings().get("temperature", 0.3)),
                    "max_tokens": max_tokens,
                    "timeout": timeout,
                }
                if tool_schemas:
                    call_kwargs["tools"] = tool_schemas

                try:
                    response = self.client.chat.completions.create(**call_kwargs)
                except Exception as call_exc:
                    if not steps and ("402" in str(call_exc) or "fewer max_tokens" in str(call_exc).lower()) and max_tokens > 512:
                        max_tokens = 512
                        call_kwargs["max_tokens"] = max_tokens
                        response = self.client.chat.completions.create(**call_kwargs)
                    else:
                        raise
                resp_usage = getattr(response, "usage", None)
                if resp_usage is not None:
                    total_in += int(getattr(resp_usage, "prompt_tokens", 0) or 0)
                    total_out += int(getattr(resp_usage, "completion_tokens", 0) or 0)
                if not response.choices:
                    raise RuntimeError(f"{provider_name} returned no completion choices")

                assistant_msg = response.choices[0].message
                tool_calls = assistant_msg.tool_calls or []

                # Format assistant message for history
                assistant_dict: Dict[str, Any] = {
                    "role": "assistant",
                    "content": assistant_msg.content or "",
                }
                if tool_calls:
                    assistant_dict["tool_calls"] = [
                        {
                            "id": getattr(tc, "id", None) or f"call_{idx}",
                            "type": "function",
                            "function": {
                                "name": tc.function.name,
                                "arguments": tc.function.arguments,
                            },
                        }
                        for idx, tc in enumerate(tool_calls)
                    ]
                messages.append(assistant_dict)

                if not tool_calls:
                    final_content = assistant_msg.content or ""
                    cleaned = _strip_tool_markers(self._strip_ollama_thinking(final_content)) or "Task completed."
                    if is_gateway_notice(cleaned):
                        logger.warning(
                            "%s returned an upstream notice instead of a completion for model '%s'",
                            provider_name, self.model,
                        )
                        self.mark_quota_exhausted(60.0)
                        return {
                            "success": False,
                            "response": (
                                f"LLM unavailable: {provider_name} returned an unsupported-client "
                                f"notice for model '{self.model}'. Choose a different model."
                            ),
                            "error": cleaned,
                            "steps": steps,
                        }
                    res_obj = self._finalize_loop_reply(cleaned, steps, self.model)
                    res_obj.update(_usage_meta())
                    return res_obj

                pending_tool_images: List[Dict[str, Any]] = []
                for tc_idx, tc in enumerate(tool_calls):
                    tc_id = getattr(tc, "id", None) or f"call_{tc_idx}"
                    tool_name = tc.function.name
                    raw_args = tc.function.arguments or "{}"
                    try:
                        tool_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    except Exception:
                        tool_args = {}

                    if is_task_cancelled():
                        return {
                            "success": False,
                            "cancelled": True,
                            "response": "Task cancelled.",
                            "steps": steps,
                        }

                    if on_status:
                        on_status(f"Executing: {tool_name}")

                    # An ambiguous bare "send <greeting> ..." (e.g. a misheard
                    # "send hello how are you") has no real contact.  A capable
                    # model may still fire send_whatsapp_message; refuse so the
                    # user is asked for a name instead of messaging the void.
                    if tool_name == "send_whatsapp_message":
                        import re as _re
                        bare = _re.match(
                            r"^\s*(?:please\s+|can\s+you\s+|could\s+you\s+)?send\s+"
                            r"([a-z][a-z0-9._'-]{1,30})\s+.+$",
                            prompt or "",
                            _re.IGNORECASE,
                        )
                        if bare and bare.group(1).lower() in _BARE_SEND_STOPWORDS:
                            result = {
                                "success": False,
                                "error": (
                                    f"'{bare.group(1)}' is not a valid contact name. "
                                    "Ask the user who to message."
                                ),
                            }
                            steps.append({"tool": tool_name, "args": tool_args, "result": result})
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc_id,
                                "name": tool_name,
                                "content": json.dumps(result, default=str),
                            })
                            continue

                    result = tool_executor(tool_name, tool_args)
                    steps.append({"tool": tool_name, "args": tool_args, "result": result})
                    if attach_tool_images and vision_supported and isinstance(result, dict) and result.get("success") is not False:
                        shot_cand = result.get("screenshot_path") or (
                            result.get("filepath")
                            if tool_name in {"take_screenshot", "inspect_screen", "describe_screen", "visual_verify"}
                            else None
                        )
                        if isinstance(shot_cand, str) and shot_cand.strip():
                            prep, _ = prepare_image_payload(shot_cand)
                            if prep is not None and prep.source_sha256 not in seen_image_hashes:
                                seen_image_hashes.add(prep.source_sha256)
                                pending_tool_images.append({
                                    "type": "image_url",
                                    "image_url": {"url": prep.to_data_uri()},
                                })
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": tool_name,
                        "content": json.dumps(result, default=str),
                    })

                    # A repeated identical call that keeps failing is a loop, not progress.
                    call_key = json.dumps([tool_name, tool_args], sort_keys=True, default=str)
                    stop = _loop_guard(tool_name, tool_args, result, tool_fails)
                    if stop:
                        stop["steps"] = steps
                        return stop
                    if isinstance(result, dict) and result.get("success") is False:
                        failed_calls[call_key] = failed_calls.get(call_key, 0) + 1
                        if failed_calls[call_key] >= 2:
                            return {
                                "success": False,
                                "response": f"Tool '{tool_name}' failed twice with the same arguments. Stopping.",
                                "error": result.get("error") or result.get("message"),
                                "steps": steps,
                            }
                    else:
                        failed_calls.pop(call_key, None)

                if pending_tool_images:
                    messages.append({
                        "role": "user",
                        "content": pending_tool_images + [{"type": "text", "text": "Latest desktop screenshot(s) attached for visual inspection."}],
                    })

            # Fast exit: if a single tool succeeded with a useful message, avoid
            # an extra LLM round-trip whose only job is to rephrase it.
            if (
                len(tool_calls) == 1
                and isinstance(result, dict)
                and result.get("success")
                and result.get("message")
            ):
                return {
                    "success": True,
                    "response": result.get("message"),
                    "steps": steps,
                    "no_tool_calls": False,
                    **_usage_meta(),
                }

            # Max iterations reached, ask for summary
            messages.append({
                "role": "user",
                "content": "Provide a concise summary of the actions taken and current status.",
            })
            summary_resp = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=float(_load_llm_settings().get("temperature", 0.3)),
                max_tokens=max_tokens,
                timeout=timeout,
            )
            sum_usage = getattr(summary_resp, "usage", None)
            if sum_usage is not None:
                total_in += int(getattr(sum_usage, "prompt_tokens", 0) or 0)
                total_out += int(getattr(sum_usage, "completion_tokens", 0) or 0)
            summary_text = summary_resp.choices[0].message.content or "Completed requested actions."
            cleaned_summary = self._strip_ollama_thinking(summary_text)
            if is_gateway_notice(cleaned_summary):
                logger.warning(
                    "%s returned an upstream notice instead of a summary for model '%s'",
                    provider_name, self.model,
                )
                self.mark_quota_exhausted(60.0)
                return {
                    "success": False,
                    "response": (
                        f"LLM unavailable: {provider_name} returned an unsupported-client "
                        f"notice for model '{self.model}'. Choose a different model."
                    ),
                    "error": cleaned_summary,
                    "steps": steps,
                    **_usage_meta(),
                }
            return {
                "success": True,
                "response": cleaned_summary,
                "steps": steps,
                "model": self.model,
                **_usage_meta(),
            }

        except Exception as exc:
            err_msg = str(exc)
            _log_provider_exception(f"{provider_name} execution failed with model '{self.model}'", exc)
            if "429" in err_msg or "rate limit" in err_msg.lower():
                self.mark_quota_exhausted(60.0)
                short_reason = "rate limit reached"
            elif "402" in err_msg or "more credits" in err_msg.lower():
                self.mark_quota_exhausted(60.0)
                short_reason = f"insufficient {provider_name} credits"
            elif "401" in err_msg or "auth" in err_msg.lower() or "api key" in err_msg.lower():
                short_reason = f"invalid {provider_name} API key"
            elif "404" in err_msg or "not found" in err_msg.lower():
                short_reason = f"model '{self.model}' not found"
            else:
                short_reason = err_msg.splitlines()[0][:80]

            return {
                "success": False,
                "response": f"LLM unavailable: {short_reason}.",
                "error": err_msg,
                "steps": steps,
                **_usage_meta(),
            }

    def _run_nvidia_tool_agent_loop(
        self,
        prompt: str,
        system_instruction: str,
        tools_list: List[Callable],
        tool_executor: Callable[[str, Dict[str, Any]], Any],
        history: Optional[List[Dict[str, Any]]] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        max_iterations: int = 5,
        timeout: float = 30.0,
        *,
        image_paths: Optional[List[str]] = None,
        attach_tool_images: bool = True,
    ) -> Dict[str, Any]:
        """Runs multi-turn ReAct tool calling loop using the NVIDIA NIM API."""
        return self._run_openai_compatible_loop(
            prompt, system_instruction, tools_list, tool_executor,
            history, user_preferences, on_status, max_iterations, timeout,
            provider_name="NVIDIA",
            image_paths=image_paths,
            attach_tool_images=attach_tool_images,
        )

    def _run_groq_tool_agent_loop(
        self,
        prompt: str,
        system_instruction: str,
        tools_list: List[Callable],
        tool_executor: Callable[[str, Dict[str, Any]], Any],
        history: Optional[List[Dict[str, Any]]] = None,
        user_preferences: Optional[Dict[str, Any]] = None,
        on_status: Optional[Callable[[str], None]] = None,
        max_iterations: int = 5,
        timeout: float = 30.0,
        *,
        image_paths: Optional[List[str]] = None,
        attach_tool_images: bool = True,
    ) -> Dict[str, Any]:
        """Runs multi-turn ReAct tool calling loop using the Groq API."""
        return self._run_openai_compatible_loop(
            prompt, system_instruction, tools_list, tool_executor,
            history, user_preferences, on_status, max_iterations, timeout,
            provider_name="Groq",
            image_paths=image_paths,
            attach_tool_images=attach_tool_images,
        )

