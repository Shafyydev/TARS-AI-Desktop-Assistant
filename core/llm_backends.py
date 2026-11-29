"""Provider-independent LLM backend abstraction and Amazon Bedrock Claude (Converse API) adapter."""
from __future__ import annotations

import inspect
import json
import logging
import os
import re
import time
import typing
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from core.vision import (
    PreparedImage,
    detect_vision_capability,
    prepare_image_payload,
)

logger = logging.getLogger("TARS.LLM")

BEDROCK_DEFAULT_REGION = "ap-south-1"
# Documented global cross-region inference profile candidate for Claude Opus 4.5.
# Live availability & access in ap-south-1 must be verified via AWS Bedrock APIs.
BEDROCK_DEFAULT_MODEL = "global.anthropic.claude-opus-4-5-20251101-v1:0"
BEDROCK_OPUS_45_INPUT_COST_PER_1M = 5.00
BEDROCK_OPUS_45_OUTPUT_COST_PER_1M = 25.00


def json_schema_for(annotation: Any) -> Dict[str, Any]:
    """Maps a Python type annotation cleanly to JSON Schema (handles generics/Optionals)."""
    origin = typing.get_origin(annotation)
    if origin is typing.Union:
        args = [a for a in typing.get_args(annotation) if a is not type(None)]
        return json_schema_for(args[0]) if args else {"type": "string"}
    if origin in (list, set, tuple) or annotation in (list, set, tuple):
        args = typing.get_args(annotation)
        item = json_schema_for(args[0]) if args else {"type": "string"}
        return {"type": "array", "items": item}
    if origin is dict or annotation is dict:
        return {"type": "object"}
    mapping = {int: "integer", float: "number", bool: "boolean", str: "string"}
    return {"type": mapping.get(annotation, "string")}


def arg_descriptions(function: Callable) -> Dict[str, str]:
    """Extracts per-parameter descriptions from docstring Args blocks or inline ``name: desc`` lines."""
    doc = inspect.getdoc(function) or ""
    descriptions: Dict[str, str] = {}
    in_args = False
    for raw_line in doc.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("args:"):
            in_args = True
            continue
        if line.lower().startswith(("returns:", "raises:", "example", "note:")):
            in_args = False
            continue
        match = re.match(r"^(\*{0,2}\w+)\s*(?:\([^)]*\))?\s*:\s*(.+)$", line)
        if match and (in_args or line not in descriptions):
            arg_name = match.group(1).lstrip("*")
            if arg_name not in descriptions:
                descriptions[arg_name] = match.group(2).strip()
    return descriptions


def _function_schema_parts(function: Callable) -> Tuple[str, str, Dict[str, Any], List[str]]:
    """Extracts name, description, properties, and required parameter names from a Python tool."""
    signature = inspect.signature(function)
    descs = arg_descriptions(function)
    properties: Dict[str, Any] = {}
    required: List[str] = []
    for name, parameter in signature.parameters.items():
        if name.startswith("_") or parameter.kind in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            continue
        annotation = parameter.annotation
        if annotation is inspect.Parameter.empty:
            schema: Dict[str, Any] = {"type": "string"}
        else:
            schema = json_schema_for(annotation)
        if name in descs:
            schema = {**schema, "description": descs[name]}
        properties[name] = schema
        if parameter.default is inspect.Parameter.empty:
            required.append(name)
    fn_name = (
        getattr(function, "_canonical_tool_name", None)
        or getattr(function, "__name__", None)
        or getattr(function, "_mock_name", None)
        or "tool"
    )
    doc = (inspect.getdoc(function) or "").strip() or f"Run {fn_name}."
    return fn_name, doc, properties, required


def to_openai_tool_schema(function: Callable) -> Dict[str, Any]:
    """Converts a registered Python tool into an OpenAI-compatible function schema."""
    name, doc, properties, required = _function_schema_parts(function)
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": doc,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


def _compact_tool_description(doc: str, max_len: int = 240) -> str:
    """Strips redundant Args/Returns sections (already in JSON Schema) and compacts prose."""
    if not doc:
        return ""
    summary_lines: List[str] = []
    for raw in doc.splitlines():
        s = raw.strip()
        if not s:
            if summary_lines:
                break
            continue
        if s.lower().startswith(("args:", "arguments:", "parameters:", "returns:", "raises:", "example", "note:")):
            break
        summary_lines.append(s)
    compact = " ".join(summary_lines).strip()
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 3].rstrip() + "..."


def to_bedrock_tool_spec(function: Callable) -> Dict[str, Any]:
    """Converts a registered Python tool into an Amazon Bedrock Converse ``toolSpec`` entry."""
    name, doc, properties, required = _function_schema_parts(function)
    compact_doc = _compact_tool_description(doc) or f"Run {name}."
    input_schema: Dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        input_schema["required"] = required
    return {
        "toolSpec": {
            "name": name[:64],
            "description": compact_doc[:1024],
            "inputSchema": {"json": input_schema},
        }
    }


def normalize_json_value(value: Any) -> Any:
    """Converts arbitrary Python tool outputs into Bedrock-safe JSON primitives."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        out: Dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            if key in {"ctrl", "row_ctrl"}:
                continue
            out[key] = normalize_json_value(v)
        return out
    if isinstance(value, (list, tuple, set)):
        return [normalize_json_value(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return str(value)


def normalize_converse_messages(
    history: Optional[List[Dict[str, Any]]],
    prompt: str,
    with_history_summary: Optional[Callable[[str, Dict[str, Any]], str]] = None,
) -> List[Dict[str, Any]]:
    """
    Formats TARS SQLite history + current prompt for Amazon Bedrock Converse API.
    Ensures strictly non-empty alternating ``user`` / ``assistant`` turns starting with ``user``.
    """
    turns: List[Tuple[str, str]] = []
    for item in history or []:
        role = str(item.get("role", "user")).strip().lower()
        if role in {"assistant", "tars", "model"}:
            role = "assistant"
        elif role != "user":
            continue
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            continue
        text = content.strip()
        if with_history_summary is not None:
            text = with_history_summary(text, item)
        if not text:
            continue
        if turns and turns[-1][0] == role:
            turns[-1] = (role, f"{turns[-1][1]}\n{text}")
        else:
            turns.append((role, text))

    # Converse requires history to start with a user turn
    while turns and turns[0][0] != "user":
        turns.pop(0)

    clean_prompt = (prompt or "").strip() or "Proceed."
    if turns and turns[-1] == ("user", clean_prompt):
        turns.pop()
    if turns and turns[-1][0] == "user":
        turns[-1] = ("user", f"{turns[-1][1]}\n{clean_prompt}")
    else:
        turns.append(("user", clean_prompt))

    return [
        {"role": role, "content": [{"text": text}]}
        for role, text in turns
    ]


def estimate_cost_usd(
    input_tokens: int,
    output_tokens: int,
    input_per_1m_usd: float = BEDROCK_OPUS_45_INPUT_COST_PER_1M,
    output_per_1m_usd: float = BEDROCK_OPUS_45_OUTPUT_COST_PER_1M,
    *,
    cache_read_input_tokens: int = 0,
    cache_write_input_tokens: int = 0,
) -> float:
    """Computes an estimated USD cost from uncached, cached-read (0.10x), cached-write (1.25x), and output tokens."""
    in_rate = float(input_per_1m_usd)
    out_rate = float(output_per_1m_usd)
    cost = (
        (max(0, input_tokens) / 1_000_000.0) * in_rate
        + (max(0, cache_read_input_tokens) / 1_000_000.0) * (in_rate * 0.10)
        + (max(0, cache_write_input_tokens) / 1_000_000.0) * (in_rate * 1.25)
        + (max(0, output_tokens) / 1_000_000.0) * out_rate
    )
    return round(cost, 6)


def classify_bedrock_exception(exc: Exception, model_id: str, region: str) -> Dict[str, Any]:
    """Classifies boto3/botocore exceptions into actionable, secret-free error metadata."""
    err_str = str(exc)
    code = exc.__class__.__name__
    msg = err_str
    resp = getattr(exc, "response", None)
    if isinstance(resp, dict):
        err_info = resp.get("Error") or {}
        if err_info.get("Code"):
            code = str(err_info["Code"])
        if err_info.get("Message"):
            msg = str(err_info["Message"])

    low = f"{code} {msg}".lower()
    if "nocredentials" in low or "partialcredentials" in low:
        return {
            "error_type": "credentials_missing",
            "short_reason": "AWS credentials not configured",
            "rate_limited": False,
            "details": "Configure an AWS CLI profile (`aws configure`) or standard AWS credential chain for Amazon Bedrock.",
        }
    if "profilenotfound" in low:
        return {
            "error_type": "profile_not_found",
            "short_reason": f"AWS CLI profile not found ({msg[:60]})",
            "rate_limited": False,
            "details": msg,
        }
    if code in {"ThrottlingException", "TooManyRequestsException", "ServiceQuotaExceededException"} or "throttl" in low or "too many tokens" in low:
        return {
            "error_type": "rate_limit",
            "short_reason": "Bedrock rate limit / throttling reached",
            "rate_limited": True,
            "details": msg,
        }
    if code in {"AccessDeniedException", "UnrecognizedClientException", "ExpiredTokenException"} or "accessdenied" in low or "not authorized" in low:
        return {
            "error_type": "access_denied",
            "short_reason": f"Bedrock access denied in {region} for model '{model_id}'",
            "rate_limited": False,
            "details": msg,
        }
    if code in {"ValidationException", "ResourceNotFoundException"} or "model identifier is invalid" in low or "inference profile" in low or "not found" in low:
        return {
            "error_type": "model_unavailable",
            "short_reason": f"Bedrock model or profile '{model_id}' is unavailable in {region}",
            "rate_limited": False,
            "details": msg,
        }
    if code in {"ModelTimeoutException", "ReadTimeoutError", "ConnectTimeoutError"} or "timed out" in low:
        return {
            "error_type": "timeout",
            "short_reason": f"Bedrock request timed out in {region}",
            "rate_limited": False,
            "details": msg,
        }
    if "endpointconnectionerror" in low or "could not connect" in low:
        return {
            "error_type": "network_error",
            "short_reason": f"Cannot reach Bedrock endpoint in {region}",
            "rate_limited": False,
            "details": msg,
        }
    return {
        "error_type": code,
        "short_reason": msg.splitlines()[0][:90] or code,
        "rate_limited": False,
        "details": msg,
    }


def _has_local_aws_credential_source(profile_name: Optional[str] = None) -> bool:
    """
    Fast (<5ms) local check for AWS credential sources so unconfigured desktops
    do not stall 2s timing out on EC2 instance metadata (169.254.169.254).
    """
    if os.getenv("TARS_ALLOW_EC2_IMDS") == "1":
        return True
    if os.getenv("AWS_ACCESS_KEY_ID") and os.getenv("AWS_SECRET_ACCESS_KEY"):
        return True
    if os.getenv("AWS_WEB_IDENTITY_TOKEN_FILE") or os.getenv("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI") or os.getenv("AWS_CONTAINER_CREDENTIALS_FULL_URI"):
        return True
    aws_dir = Path.home() / ".aws"
    if (aws_dir / "credentials").exists() or (aws_dir / "config").exists():
        return True
    if os.getenv("AWS_SHARED_CREDENTIALS_FILE") and Path(os.environ["AWS_SHARED_CREDENTIALS_FILE"]).exists():
        return True
    if os.getenv("AWS_CONFIG_FILE") and Path(os.environ["AWS_CONFIG_FILE"]).exists():
        return True
    if profile_name:
        return (aws_dir / "credentials").exists() or (aws_dir / "config").exists()
    return False


def to_bedrock_image_block(
    image_path: str | Path,
    *,
    max_edge: int = 1280,
    max_bytes: int = 400_000,
    use_cache: bool = True,
) -> Tuple[Optional[Dict[str, Any]], Optional[PreparedImage], Optional[str]]:
    """Builds a Bedrock Converse ``image`` content block from a screenshot file."""
    prepared, err = prepare_image_payload(
        image_path,
        max_edge=max_edge,
        max_bytes=max_bytes,
        use_cache=use_cache,
    )
    if prepared is None:
        return None, None, err
    block = {
        "image": {
            "format": prepared.fmt,
            "source": {"bytes": prepared.data},
        }
    }
    return block, prepared, None


class BaseLLMBackend(ABC):
    """Consistent backend interface decoupling orchestration/safety from API protocols."""

    provider_name: str = ""

    def vision_capabilities(self) -> Dict[str, Any]:
        """Returns explicit multimodal image capability metadata for this backend/model."""
        model = getattr(self, "model_id", None) or getattr(self, "model", "")
        return detect_vision_capability(self.provider_name, model)

    def supports_vision(self) -> bool:
        """True only when this backend + model is verified to accept image inputs."""
        return bool(self.vision_capabilities().get("supports_vision", False))

    def analyze_image(
        self,
        prompt: str,
        image_path: str | Path,
        *,
        system_instruction: str = "",
        max_tokens: int = 700,
        timeout: float = 40.0,
    ) -> Dict[str, Any]:
        """Analyzes an image with this backend if vision-capable, else fails honestly."""
        caps = self.vision_capabilities()
        reason = caps.get("reason") or f"Provider '{self.provider_name}' does not support image inputs."
        return {
            "success": False,
            "error_type": "vision_unsupported",
            "provider": self.provider_name,
            "model": caps.get("model", ""),
            "error": reason,
            "response": reason,
        }

    @abstractmethod
    def available(self) -> bool:
        """Returns True if configured, initialized, and not paused by quota limits."""

    @abstractmethod
    def unavailable_reason(self) -> str:
        """Human-readable reason why backend is unavailable, or empty string if ready."""

    @abstractmethod
    def mark_quota_exhausted(self, duration_sec: float = 60.0) -> None:
        """Temporarily opens circuit breaker after throttling/quota errors."""

    @abstractmethod
    def run_tool_loop(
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
    ) -> Dict[str, Any]:
        """Executes a multi-turn tool-use reasoning loop and returns standardized TARS output."""


class BedrockClaudeBackend(BaseLLMBackend):
    """Amazon Bedrock Runtime (Converse API) backend for Anthropic Claude models."""

    provider_name = "bedrock"

    def __init__(
        self,
        *,
        model_id: Optional[str] = None,
        region: Optional[str] = None,
        profile_name: Optional[str] = None,
        temperature: float = 0.3,
        max_output_tokens: int = 2048,
        streaming: bool = False,
        max_retries: int = 2,
        input_cost_per_1m_usd: float = BEDROCK_OPUS_45_INPUT_COST_PER_1M,
        output_cost_per_1m_usd: float = BEDROCK_OPUS_45_OUTPUT_COST_PER_1M,
        prompt_caching: Optional[bool] = None,
        boto3_client: Any = None,
    ) -> None:
        self.model_id = (
            model_id
            or os.getenv("BEDROCK_MODEL_ID")
            or os.getenv("BEDROCK_CLAUDE_MODEL")
            or BEDROCK_DEFAULT_MODEL
        ).strip()
        self.region = (
            region
            or os.getenv("AWS_REGION")
            or os.getenv("AWS_DEFAULT_REGION")
            or BEDROCK_DEFAULT_REGION
        ).strip()
        self.profile_name = (profile_name if profile_name is not None else os.getenv("AWS_PROFILE", "")).strip() or None
        self.temperature = float(temperature)
        self.max_output_tokens = max(256, min(int(max_output_tokens), 4096))
        self.streaming = bool(streaming)
        self.max_retries = max(0, int(max_retries))
        self.input_cost_per_1m_usd = float(input_cost_per_1m_usd)
        self.output_cost_per_1m_usd = float(output_cost_per_1m_usd)
        if prompt_caching is None:
            self.prompt_caching = os.getenv("BEDROCK_PROMPT_CACHING", "1").strip().lower() not in {"0", "false", "no"}
        else:
            self.prompt_caching = bool(prompt_caching)

        self._quota_exhausted_until = 0.0
        self._init_error: str = ""
        self._session: Any = None
        self.client: Any = boto3_client
        if self.client is None:
            self._init_client()

    def _init_client(self) -> None:
        self._init_error = ""
        try:
            import boto3  # type: ignore
            from botocore.config import Config  # type: ignore
        except ImportError:
            self._init_error = "boto3/botocore is not installed in the TARS Python environment"
            self.client = None
            return

        if not _has_local_aws_credential_source(self.profile_name):
            self._init_error = (
                "AWS credentials not configured (no AWS CLI profile in ~/.aws or AWS_* environment variables)"
            )
            self.client = None
            return

        try:
            session_kwargs: Dict[str, Any] = {"region_name": self.region}
            if self.profile_name:
                session_kwargs["profile_name"] = self.profile_name
            session = boto3.session.Session(**session_kwargs)
            creds = session.get_credentials()
            if creds is None:
                self._init_error = (
                    f"No resolved AWS credentials found for profile={self.profile_name or 'default'} in region={self.region}"
                )
                self.client = None
                return
            self._session = session
            cfg = Config(
                region_name=self.region,
                connect_timeout=5.0,
                read_timeout=45.0,
                retries={"max_attempts": self.max_retries + 1, "mode": "standard"},
            )
            self.client = session.client("bedrock-runtime", config=cfg)
        except Exception as exc:
            info = classify_bedrock_exception(exc, self.model_id, self.region)
            self._init_error = info["short_reason"]
            self.client = None

    def available(self) -> bool:
        if not self.client:
            return False
        if time.time() < self._quota_exhausted_until:
            return False
        return True

    def unavailable_reason(self) -> str:
        if not self.client:
            return self._init_error or "Amazon Bedrock client could not be initialized"
        if time.time() < self._quota_exhausted_until:
            remaining = int(self._quota_exhausted_until - time.time())
            return f"paused after a rate limit for another {remaining}s"
        return ""

    def mark_quota_exhausted(self, duration_sec: float = 60.0) -> None:
        self._quota_exhausted_until = time.time() + duration_sec

    def verify_bedrock_access(self) -> Dict[str, Any]:
        """
        Verifies live AWS identity (STS) and actual Bedrock availability/access
        for ``self.model_id`` in ``self.region`` using read-only AWS APIs.
        Never substitutes another model automatically.
        """
        try:
            import boto3  # type: ignore
        except ImportError:
            return {
                "success": False,
                "authenticated": False,
                "region": self.region,
                "requested_model_id": self.model_id,
                "profile_found": False,
                "error": "boto3 is not installed.",
            }

        if self._session is None:
            self._init_client()
        if self._session is None:
            return {
                "success": False,
                "authenticated": False,
                "region": self.region,
                "requested_model_id": self.model_id,
                "profile_found": False,
                "error": self._init_error or "AWS credentials not configured.",
            }

        result: Dict[str, Any] = {
            "success": False,
            "authenticated": False,
            "region": self.region,
            "profile": self.profile_name or "default",
            "requested_model_id": self.model_id,
            "profile_found": False,
            "foundation_model_found": False,
            "available_anthropic_profiles": [],
        }
        try:
            sts = self._session.client("sts", region_name=self.region)
            ident = sts.get_caller_identity()
            acct = str(ident.get("Account") or "")
            masked_acct = f"...{acct[-4:]}" if len(acct) >= 4 else "verified"
            result["authenticated"] = True
            result["account_hint"] = masked_acct
        except Exception as exc:
            info = classify_bedrock_exception(exc, self.model_id, self.region)
            result["error"] = f"STS auth check failed: {info['short_reason']}"
            return result

        try:
            bedrock = self._session.client("bedrock", region_name=self.region)
            profiles: List[Dict[str, Any]] = []
            next_token = None
            for _ in range(5):
                kwargs: Dict[str, Any] = {"maxResults": 100}
                if next_token:
                    kwargs["nextToken"] = next_token
                resp = bedrock.list_inference_profiles(**kwargs)
                for p in resp.get("inferenceProfileSummaries") or []:
                    pid = str(p.get("inferenceProfileId") or "")
                    if "anthropic" in pid.lower() or "claude" in str(p.get("inferenceProfileName", "")).lower():
                        profiles.append({
                            "id": pid,
                            "name": p.get("inferenceProfileName"),
                            "status": p.get("status"),
                            "type": p.get("type"),
                        })
                next_token = resp.get("nextToken")
                if not next_token:
                    break
            result["available_anthropic_profiles"] = profiles
            result["profile_found"] = any(p["id"] == self.model_id for p in profiles)

            fm_resp = bedrock.list_foundation_models(byProvider="Anthropic")
            fm_ids = [m.get("modelId") for m in (fm_resp.get("modelSummaries") or []) if m.get("modelId")]
            result["anthropic_foundation_models"] = fm_ids
            base_id = re.sub(r"^(?:global|us|eu|apac)\.", "", self.model_id)
            result["foundation_model_found"] = base_id in fm_ids or self.model_id in fm_ids
            result["success"] = bool(result["profile_found"] or result["foundation_model_found"])
            if not result["success"]:
                result["error"] = (
                    f"Requested model/profile '{self.model_id}' was not listed in region '{self.region}'."
                )
            return result
        except Exception as exc:
            info = classify_bedrock_exception(exc, self.model_id, self.region)
            result["error"] = info["short_reason"]
            result["error_type"] = info["error_type"]
            return result

    def _call_converse_once(
        self,
        *,
        messages: List[Dict[str, Any]],
        system_blocks: List[Dict[str, Any]],
        tool_config: Optional[Dict[str, Any]],
        timeout: float,
        max_tokens: Optional[int] = None,
    ) -> Tuple[List[Dict[str, Any]], str, Dict[str, int]]:
        """Executes a single Bedrock Converse (or ConverseStream) turn and normalizes blocks."""
        out_tokens = self.max_output_tokens
        if max_tokens is not None:
            out_tokens = max(128, min(int(max_tokens), self.max_output_tokens))
        kwargs: Dict[str, Any] = {
            "modelId": self.model_id,
            "messages": messages,
            "system": system_blocks,
            "inferenceConfig": {
                "maxTokens": out_tokens,
                "temperature": self.temperature,
            },
        }
        if tool_config:
            kwargs["toolConfig"] = tool_config

        if self.streaming and hasattr(self.client, "converse_stream"):
            stream_resp = self.client.converse_stream(**kwargs)
            content_blocks: List[Dict[str, Any]] = []
            current_blocks: Dict[int, Dict[str, Any]] = {}
            stop_reason = "end_turn"
            usage = {"inputTokens": 0, "outputTokens": 0, "totalTokens": 0}
            for event in stream_resp.get("stream") or []:
                if "contentBlockStart" in event:
                    ev = event["contentBlockStart"]
                    idx = int(ev.get("contentBlockIndex", 0))
                    start = ev.get("start") or {}
                    if "toolUse" in start:
                        current_blocks[idx] = {
                            "type": "toolUse",
                            "toolUseId": start["toolUse"].get("toolUseId", f"call_{idx}"),
                            "name": start["toolUse"].get("name", ""),
                            "input_raw": "",
                        }
                    else:
                        current_blocks[idx] = {"type": "text", "text": ""}
                elif "contentBlockDelta" in event:
                    ev = event["contentBlockDelta"]
                    idx = int(ev.get("contentBlockIndex", 0))
                    delta = ev.get("delta") or {}
                    blk = current_blocks.setdefault(idx, {"type": "text", "text": ""})
                    if "text" in delta and blk["type"] == "text":
                        blk["text"] += delta["text"]
                    elif "toolUse" in delta and blk["type"] == "toolUse":
                        blk["input_raw"] += str(delta["toolUse"].get("input") or "")
                elif "contentBlockStop" in event:
                    idx = int(event["contentBlockStop"].get("contentBlockIndex", 0))
                    blk = current_blocks.pop(idx, None)
                    if blk:
                        if blk["type"] == "text" and blk["text"]:
                            content_blocks.append({"text": blk["text"]})
                        elif blk["type"] == "toolUse":
                            try:
                                parsed_in = json.loads(blk["input_raw"]) if blk["input_raw"] else {}
                            except Exception:
                                parsed_in = {}
                            content_blocks.append({
                                "toolUse": {
                                    "toolUseId": blk["toolUseId"],
                                    "name": blk["name"],
                                    "input": parsed_in if isinstance(parsed_in, dict) else {},
                                }
                            })
                elif "messageStop" in event:
                    stop_reason = str(event["messageStop"].get("stopReason") or stop_reason)
                elif "metadata" in event and isinstance(event["metadata"].get("usage"), dict):
                    usage = event["metadata"]["usage"]
            return content_blocks, stop_reason, usage

        resp = self.client.converse(**kwargs)
        output_msg = ((resp.get("output") or {}).get("message") or {})
        content_blocks = list(output_msg.get("content") or [])
        stop_reason = str(resp.get("stopReason") or "end_turn")
        usage = dict(resp.get("usage") or {})
        return content_blocks, stop_reason, usage

    def analyze_image(
        self,
        prompt: str,
        image_path: str | Path,
        *,
        system_instruction: str = "",
        max_tokens: int = 700,
        timeout: float = 40.0,
    ) -> Dict[str, Any]:
        """Runs a single-turn multimodal image inspection via Bedrock Converse."""
        caps = self.vision_capabilities()
        if not caps.get("supports_vision"):
            reason = caps.get("reason") or f"Model '{self.model_id}' does not support vision."
            return {
                "success": False,
                "error_type": "vision_unsupported",
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "error": reason,
                "response": reason,
            }
        if not self.available():
            reason = self.unavailable_reason()
            return {
                "success": False,
                "error_type": "backend_unavailable",
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "error": reason,
                "response": f"LLM unavailable: {reason}.",
            }

        img_blk, prepared, img_err = to_bedrock_image_block(image_path)
        if img_blk is None or prepared is None:
            return {
                "success": False,
                "error_type": "invalid_image",
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "error": img_err or "Invalid image file.",
                "response": img_err or "Invalid image file.",
            }

        clean_prompt = (prompt or "").strip() or "Describe what is visible on this screen."
        clean_sys = (system_instruction or "").strip() or (
            "You are TARS visual desktop inspector. Be accurate, factual, and report only what is clearly visible."
        )
        t_start = time.perf_counter()
        try:
            content_blocks, _stop_reason, usage = self._call_converse_once(
                messages=[{
                    "role": "user",
                    "content": [img_blk, {"text": clean_prompt}],
                }],
                system_blocks=[{"text": clean_sys}],
                tool_config=None,
                timeout=timeout,
                max_tokens=max_tokens,
            )
            text_parts = [
                b["text"]
                for b in content_blocks
                if isinstance(b, dict) and isinstance(b.get("text"), str) and b["text"].strip()
            ]
            answer = "\n".join(text_parts).strip()
            in_tok = int(usage.get("inputTokens") or 0)
            out_tok = int(usage.get("outputTokens") or 0)
            cr_tok = int(usage.get("cacheReadInputTokens") or 0)
            cw_tok = int(usage.get("cacheWriteInputTokens") or 0)
            usage_dict: Dict[str, Any] = {
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "total_tokens": in_tok + cr_tok + cw_tok + out_tok,
            }
            if cr_tok or cw_tok:
                usage_dict["cache_read_input_tokens"] = cr_tok
                usage_dict["cache_write_input_tokens"] = cw_tok
            cost = estimate_cost_usd(
                in_tok,
                out_tok,
                self.input_cost_per_1m_usd,
                self.output_cost_per_1m_usd,
                cache_read_input_tokens=cr_tok,
                cache_write_input_tokens=cw_tok,
            )
            latency_ms = round((time.perf_counter() - t_start) * 1000.0, 1)
            logger.info(
                "BedrockVision(%s) %dx%d %s in=%d out=%d cost=$%.6f latency=%.1fms",
                self.model_id,
                prepared.width,
                prepared.height,
                prepared.fmt,
                in_tok,
                out_tok,
                cost,
                latency_ms,
            )
            return {
                "success": bool(answer),
                "analysis": answer,
                "response": answer,
                "usage": usage_dict,
                "estimated_cost_usd": cost,
                "latency_ms": latency_ms,
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "image": prepared.metadata_dict(),
                **({} if answer else {"error": "Model returned an empty vision response.", "error_type": "empty_response"}),
            }
        except Exception as exc:
            info = classify_bedrock_exception(exc, self.model_id, self.region)
            if info["rate_limited"]:
                self.mark_quota_exhausted(60.0)
            return {
                "success": False,
                "error_type": info["error_type"],
                "error": info["details"],
                "response": f"Vision analysis unavailable: {info['short_reason']}.",
                "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "image": prepared.metadata_dict(),
            }

    def run_tool_loop(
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
        loop_guard_fn: Optional[Callable[[str, Dict[str, Any], Any, Dict[str, int]], Optional[Dict[str, Any]]]] = None,
        bare_send_stopwords: Optional[Any] = None,
        with_history_summary: Optional[Callable[[str, Dict[str, Any]], str]] = None,
        log_exception_fn: Optional[Callable[[str, Exception], None]] = None,
    ) -> Dict[str, Any]:
        if not self.available():
            reason = self.unavailable_reason()
            return {
                "success": False,
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "response": f"LLM unavailable: {reason}.",
                "error": reason,
                "steps": [],
            }

        if user_preferences:
            facts = "\n".join(f"- {key}: {value}" for key, value in user_preferences.items())
            system_instruction = f"{system_instruction}\n\n[USER PREFERENCES & STORED FACTS]\n{facts}"

        clean_sys = system_instruction.strip() or "You are TARS."
        tool_entries: List[Dict[str, Any]] = [to_bedrock_tool_spec(fn) for fn in tools_list] if tools_list else []
        est_prefix_chars = len(clean_sys) + (len(json.dumps(tool_entries)) if tool_entries else 0)
        use_cache_points = bool(self.prompt_caching and est_prefix_chars >= 4000)

        if "\n\n[LIVE CONTEXT]" in clean_sys and use_cache_points:
            static_part, dynamic_part = clean_sys.split("\n\n[LIVE CONTEXT]", 1)
            system_blocks: List[Dict[str, Any]] = [
                {"text": static_part.strip()},
                {"cachePoint": {"type": "default"}},
                {"text": "[LIVE CONTEXT]" + dynamic_part},
            ]
        else:
            system_blocks = [{"text": clean_sys}]
            if use_cache_points and not tool_entries:
                system_blocks.append({"cachePoint": {"type": "default"}})

        if tool_entries:
            if use_cache_points:
                tool_entries.append({"cachePoint": {"type": "default"}})
            tool_config: Optional[Dict[str, Any]] = {"tools": tool_entries}
        else:
            tool_config = None

        messages = normalize_converse_messages(history, prompt, with_history_summary=with_history_summary)
        seen_image_hashes: set[str] = set()
        vision_supported = self.supports_vision()
        if image_paths and not vision_supported:
            reason = self.vision_capabilities().get("reason") or f"Model '{self.model_id}' does not support image inputs."
            return {
                "success": False,
                "error_type": "vision_unsupported",
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
                "response": reason,
                "error": reason,
                "steps": [],
            }
        if image_paths and vision_supported and messages and messages[-1].get("role") == "user":
            img_blocks: List[Dict[str, Any]] = []
            for img_p in image_paths:
                img_blk, prep, _ = to_bedrock_image_block(img_p)
                if img_blk is not None and prep is not None and prep.source_sha256 not in seen_image_hashes:
                    seen_image_hashes.add(prep.source_sha256)
                    img_blocks.append(img_blk)
            if img_blocks:
                messages[-1]["content"] = img_blocks + list(messages[-1].get("content") or [])

        from tools.verification import is_task_cancelled

        steps: List[Dict[str, Any]] = []
        failed_calls: Dict[str, int] = {}
        tool_fails: Dict[str, int] = {}
        total_in = 0
        total_out = 0
        total_cache_read = 0
        total_cache_write = 0
        t_start = time.perf_counter()
        last_result: Any = None
        last_tool_uses: List[Dict[str, Any]] = []

        def _usage_meta() -> Dict[str, Any]:
            usage_dict: Dict[str, Any] = {
                "input_tokens": total_in,
                "output_tokens": total_out,
                "total_tokens": total_in + total_cache_read + total_cache_write + total_out,
            }
            if total_cache_read or total_cache_write:
                usage_dict["cache_read_input_tokens"] = total_cache_read
                usage_dict["cache_write_input_tokens"] = total_cache_write
            return {
                "usage": usage_dict,
                "estimated_cost_usd": estimate_cost_usd(
                    total_in,
                    total_out,
                    self.input_cost_per_1m_usd,
                    self.output_cost_per_1m_usd,
                    cache_read_input_tokens=total_cache_read,
                    cache_write_input_tokens=total_cache_write,
                ),
                "latency_ms": round((time.perf_counter() - t_start) * 1000.0, 1),
                "provider": self.provider_name,
                "model": self.model_id,
                "region": self.region,
            }

        try:
            for iteration in range(max_iterations):
                if is_task_cancelled():
                    return {
                        "success": False,
                        "cancelled": True,
                        "response": "Task cancelled.",
                        "steps": steps,
                        **_usage_meta(),
                    }
                if on_status and iteration > 0:
                    on_status(f"Reasoning next step (step {iteration + 1})...")

                content_blocks, stop_reason, usage = self._call_converse_once(
                    messages=messages,
                    system_blocks=system_blocks,
                    tool_config=tool_config,
                    timeout=timeout,
                )
                total_in += int(usage.get("inputTokens") or 0)
                total_out += int(usage.get("outputTokens") or 0)
                total_cache_read += int(usage.get("cacheReadInputTokens") or 0)
                total_cache_write += int(usage.get("cacheWriteInputTokens") or 0)

                assistant_content: List[Dict[str, Any]] = []
                text_parts: List[str] = []
                tool_uses: List[Dict[str, Any]] = []
                for blk in content_blocks:
                    if not isinstance(blk, dict):
                        continue
                    if "text" in blk and isinstance(blk["text"], str):
                        if blk["text"].strip():
                            text_parts.append(blk["text"])
                            assistant_content.append({"text": blk["text"]})
                    elif "toolUse" in blk and isinstance(blk["toolUse"], dict):
                        tu = blk["toolUse"]
                        assistant_content.append({"toolUse": tu})
                        tool_uses.append(tu)

                if not assistant_content:
                    assistant_content = [{"text": "Task completed."}]
                messages.append({"role": "assistant", "content": assistant_content})
                last_tool_uses = tool_uses

                if not tool_uses:
                    final_text = re.sub(r"\s*\[tools:[^\]]*\]", "", "\n".join(text_parts)).strip() or "Task completed."
                    meta = _usage_meta()
                    logger.info(
                        "Bedrock(%s) in=%d cache_r=%d cache_w=%d out=%d est_cost=$%.6f latency=%.1fms steps=%d",
                        self.model_id,
                        total_in,
                        total_cache_read,
                        total_cache_write,
                        total_out,
                        meta["estimated_cost_usd"],
                        meta["latency_ms"],
                        len(steps),
                    )
                    if steps:
                        any_ok = any(
                            (step.get("result") or {}).get("success") is not False
                            for step in steps
                            if isinstance(step.get("result"), dict)
                        )
                        return {"success": any_ok, "response": final_text, "steps": steps, **meta}
                    return {"success": True, "response": final_text, "steps": [], "no_tool_calls": True, **meta}

                tool_result_blocks: List[Dict[str, Any]] = []
                for idx_tu, tu in enumerate(tool_uses):
                    tc_id = str(tu.get("toolUseId") or f"call_{iteration}_{idx_tu}")
                    tool_name = str(tu.get("name") or "")
                    tool_args = tu.get("input") if isinstance(tu.get("input"), dict) else {}

                    if is_task_cancelled():
                        return {
                            "success": False,
                            "cancelled": True,
                            "response": "Task cancelled.",
                            "steps": steps,
                            **_usage_meta(),
                        }
                    if on_status:
                        on_status(f"Executing: {tool_name}")

                    # Guard ambiguous bare send phrases identical to OpenAI-compatible path
                    blocked_bare_send = False
                    if tool_name == "send_whatsapp_message" and bare_send_stopwords:
                        bare = re.match(
                            r"^\s*(?:please\s+|can\s+you\s+|could\s+you\s+)?send\s+"
                            r"([a-z][a-z0-9._'-]{1,30})\s+.+$",
                            prompt or "",
                            re.IGNORECASE,
                        )
                        if bare and bare.group(1).lower() in bare_send_stopwords:
                            blocked_bare_send = True
                            result: Any = {
                                "success": False,
                                "error": f"'{bare.group(1)}' is not a valid contact name. Ask the user who to message.",
                            }

                    if not blocked_bare_send:
                        result = tool_executor(tool_name, tool_args)

                    last_result = result
                    steps.append({"tool": tool_name, "args": tool_args, "result": result})

                    safe_json = normalize_json_value(result)
                    if not isinstance(safe_json, dict):
                        safe_json = {"result": safe_json}
                    is_err = isinstance(result, dict) and result.get("success") is False
                    tb_content: List[Dict[str, Any]] = [{"json": safe_json}]
                    if attach_tool_images and vision_supported and isinstance(result, dict) and not is_err:
                        shot_candidate = result.get("screenshot_path") or (
                            result.get("filepath")
                            if tool_name in {"take_screenshot", "inspect_screen", "describe_screen", "visual_verify"}
                            else None
                        )
                        if isinstance(shot_candidate, str) and shot_candidate.strip():
                            img_blk, prep, _ = to_bedrock_image_block(shot_candidate)
                            if img_blk is not None and prep is not None:
                                if prep.source_sha256 not in seen_image_hashes:
                                    seen_image_hashes.add(prep.source_sha256)
                                    safe_json = {
                                        **safe_json,
                                        "vision_image_attached": True,
                                        "image_dimensions": f"{prep.width}x{prep.height}",
                                        "image_sha256": prep.source_sha256[:12],
                                    }
                                    tb_content = [{"json": safe_json}, img_blk]
                                else:
                                    safe_json = {**safe_json, "vision_image_unchanged_deduped": True}
                                    tb_content = [{"json": safe_json}]
                    tool_result_blocks.append({
                        "toolResult": {
                            "toolUseId": tc_id,
                            "content": tb_content,
                            "status": "error" if is_err else "success",
                        }
                    })

                    if loop_guard_fn is not None:
                        stop = loop_guard_fn(tool_name, tool_args, result, tool_fails)
                        if stop:
                            stop["steps"] = steps
                            stop.update(_usage_meta())
                            return stop

                    call_key = json.dumps([tool_name, tool_args], sort_keys=True, default=str)
                    if is_err:
                        failed_calls[call_key] = failed_calls.get(call_key, 0) + 1
                        if failed_calls[call_key] >= 2:
                            return {
                                "success": False,
                                "response": f"Tool '{tool_name}' failed twice with the same arguments. Stopping.",
                                "error": result.get("error") or result.get("message"),
                                "steps": steps,
                                **_usage_meta(),
                            }
                    else:
                        failed_calls.pop(call_key, None)

                messages.append({"role": "user", "content": tool_result_blocks})

            if (
                len(last_tool_uses) == 1
                and isinstance(last_result, dict)
                and last_result.get("success")
                and last_result.get("message")
            ):
                return {
                    "success": True,
                    "response": last_result.get("message"),
                    "steps": steps,
                    "no_tool_calls": False,
                    **_usage_meta(),
                }

            messages.append({
                "role": "user",
                "content": [{"text": "Provide a concise summary of the actions taken and current status."}],
            })
            sum_blocks, _, sum_usage = self._call_converse_once(
                messages=messages,
                system_blocks=system_blocks,
                tool_config=None,
                timeout=timeout,
            )
            total_in += int(sum_usage.get("inputTokens") or 0)
            total_out += int(sum_usage.get("outputTokens") or 0)
            total_cache_read += int(sum_usage.get("cacheReadInputTokens") or 0)
            total_cache_write += int(sum_usage.get("cacheWriteInputTokens") or 0)
            sum_text = "\n".join(
                b["text"] for b in sum_blocks if isinstance(b, dict) and isinstance(b.get("text"), str)
            ).strip() or "Completed requested actions."
            return {
                "success": True,
                "response": sum_text,
                "steps": steps,
                **_usage_meta(),
            }

        except Exception as exc:
            if log_exception_fn is not None:
                log_exception_fn(f"Bedrock execution failed with model '{self.model_id}'", exc)
            else:
                logger.error("Bedrock execution failed with model '%s': %s", self.model_id, exc)
            info = classify_bedrock_exception(exc, self.model_id, self.region)
            if info["rate_limited"]:
                self.mark_quota_exhausted(60.0)
            return {
                "success": False,
                "response": f"LLM unavailable: {info['short_reason']}.",
                "error": info["details"],
                "error_type": info["error_type"],
                "steps": steps,
                **_usage_meta(),
            }


class OpenAICompatibleBackend(BaseLLMBackend):
    """Adapter wrapping existing OpenAI-compatible providers (Groq / NVIDIA) under BaseLLMBackend."""

    def __init__(self, llm_provider: Any) -> None:
        self._owner = llm_provider
        self.provider_name = str(getattr(llm_provider, "provider", "groq") or "groq")

    def vision_capabilities(self) -> Dict[str, Any]:
        model = str(getattr(self._owner, "model", "") or "")
        return detect_vision_capability(self.provider_name, model)

    def analyze_image(
        self,
        prompt: str,
        image_path: str | Path,
        *,
        system_instruction: str = "",
        max_tokens: int = 700,
        timeout: float = 30.0,
    ) -> Dict[str, Any]:
        return self._owner.analyze_image(
            prompt=prompt,
            image_path=image_path,
            system_instruction=system_instruction,
            max_tokens=max_tokens,
            timeout=timeout,
        )

    def available(self) -> bool:
        return bool(getattr(self._owner, "client", None)) and time.time() >= float(
            getattr(self._owner, "_quota_exhausted_until", 0.0)
        )

    def unavailable_reason(self) -> str:
        if not getattr(self._owner, "client", None):
            return f"{self.provider_name.upper()} API key is not configured"
        until = float(getattr(self._owner, "_quota_exhausted_until", 0.0))
        if time.time() < until:
            return f"paused after a rate limit for another {int(until - time.time())}s"
        return ""

    def mark_quota_exhausted(self, duration_sec: float = 60.0) -> None:
        self._owner._quota_exhausted_until = time.time() + duration_sec

    def run_tool_loop(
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
        return self._owner._run_openai_compatible_loop(
            prompt=prompt,
            system_instruction=system_instruction,
            tools_list=tools_list,
            tool_executor=tool_executor,
            history=history,
            user_preferences=user_preferences,
            on_status=on_status,
            max_iterations=max_iterations,
            timeout=timeout,
            provider_name=self.provider_name.upper(),
            image_paths=image_paths,
            attach_tool_images=attach_tool_images,
        )
