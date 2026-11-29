"""Controlled provider routing for TARS.

This module is intentionally conservative: Groq remains the default and Bedrock is
only selected when explicitly enabled by configuration. It never performs silent
provider switching.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from core.config_loader import get_llm_settings
from core.llm_provider import LLMProvider

logger = logging.getLogger("TARS.ProviderRouter")

_COMPLEX_KEYWORDS = {
    "analyze", "analysis", "compare", "comparison", "debug", "diagnose",
    "investigate", "plan", "planning", "reason", "reasoning", "refactor",
    "review", "strategy", "synthesize", "synthesis", "workflow",
    "multi-step", "complex", "evaluate", "assessment", "architecture",
}


class ProviderRoute:
    def __init__(
        self,
        provider: Optional[str],
        llm: Optional[LLMProvider],
        reason: str,
        complexity_score: int = 0,
        available: bool = False,
    ) -> None:
        self.provider = provider
        self.llm = llm
        self.reason = reason
        self.complexity_score = complexity_score
        self.available = available

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "reason": self.reason,
            "complexity_score": self.complexity_score,
            "available": self.available,
        }


class ProviderRouter:
    def __init__(self, settings: Optional[Dict[str, Any]] = None) -> None:
        self.settings = settings if isinstance(settings, dict) else get_llm_settings()
        llm_cfg = self.settings.get("llm") if isinstance(self.settings.get("llm"), dict) else {}
        if not isinstance(llm_cfg, dict):
            llm_cfg = {}
        self.llm_cfg = llm_cfg
        routing = llm_cfg.get("routing")
        self.routing = routing if isinstance(routing, dict) else {}
        self.default_provider = str(
            self.routing.get("default_provider")
            or llm_cfg.get("provider")
            or "groq"
        ).strip().lower()
        self.complex_provider = str(self.routing.get("complex_provider") or "bedrock").strip().lower()
        self.vision_provider = str(self.routing.get("vision_provider") or "bedrock").strip().lower()
        self.complex_routing_enabled = bool(self.routing.get("complex_task_routing", False))
        self.vision_routing_enabled = bool(self.routing.get("vision_routing", False))
        self.max_cost_per_task_usd = float(self.routing.get("max_cost_per_task_usd", 0.0) or 0.0)
        self.fallback_policy = str(self.routing.get("fallback_policy") or "none").strip().lower()
        self.complexity_threshold = int(self.routing.get("complexity_threshold", 60) or 60)

    def classify_complexity(
        self,
        request: str,
        *,
        image_paths: Optional[List[str]] = None,
        history: Optional[List[Any]] = None,
        context_size: int = 0,
    ) -> Tuple[int, List[str]]:
        text = (request or "").lower()
        score = 0
        reasons: List[str] = []

        if image_paths:
            score += 40
            reasons.append("multimodal_input")

        tokens = text.split()
        if len(tokens) >= 25:
            score += 15
            reasons.append("long_request")
        if len(text) >= 240:
            score += 15
            reasons.append("large_prompt")

        matched = sorted({kw for kw in _COMPLEX_KEYWORDS if kw in text})
        if matched:
            score += min(30, 10 * len(matched))
            reasons.append("complex_keywords:" + ",".join(matched[:5]))

        if history and len(history) >= 8:
            score += 10
            reasons.append("large_history")
        if context_size >= 4000:
            score += 10
            reasons.append("large_context")

        score = max(0, min(100, score))
        return score, reasons

    def _provider_available(self, provider: str) -> bool:
        try:
            return LLMProvider(provider=provider).available()
        except Exception:
            return False

    def select(
        self,
        request: str,
        *,
        image_paths: Optional[List[str]] = None,
        history: Optional[List[Any]] = None,
        context_size: int = 0,
        preferred_provider: Optional[str] = None,
        current_llm: Optional[LLMProvider] = None,
    ) -> ProviderRoute:
        complexity_score, reasons = self.classify_complexity(
            request, image_paths=image_paths, history=history, context_size=context_size
        )

        if preferred_provider:
            preferred = preferred_provider.strip().lower()
            if self._provider_available(preferred):
                llm = LLMProvider(provider=preferred)
                return ProviderRoute(preferred, llm, "explicit_provider_selected", complexity_score, True)
            return ProviderRoute(None, None, f"explicit_provider_unavailable:{preferred}", complexity_score, False)

        if image_paths:
            if self.vision_routing_enabled:
                if self.max_cost_per_task_usd <= 0:
                    return ProviderRoute(None, None, "cost_limit_exceeded", complexity_score, False)
                if self._provider_available(self.vision_provider):
                    llm = LLMProvider(provider=self.vision_provider)
                    return ProviderRoute(self.vision_provider, llm, "vision_routing_enabled", complexity_score, True)
                return ProviderRoute(None, None, "vision_provider_unavailable", complexity_score, False)
            # Vision routing disabled: use current/default provider.
            if current_llm is not None and getattr(current_llm, "provider", None):
                return ProviderRoute(
                    str(current_llm.provider).lower(),
                    current_llm,
                    "vision_routing_disabled_current",
                    complexity_score,
                    bool(getattr(current_llm, "available", lambda: False)()),
                )
            if self._provider_available(self.default_provider):
                llm = LLMProvider(provider=self.default_provider)
                return ProviderRoute(self.default_provider, llm, "vision_routing_disabled_default", complexity_score, True)
            return ProviderRoute(None, None, "default_provider_unavailable", complexity_score, False)

        if self.complex_routing_enabled and complexity_score >= self.complexity_threshold:
            if self.max_cost_per_task_usd <= 0:
                return ProviderRoute(None, None, "cost_limit_exceeded", complexity_score, False)
            if self._provider_available(self.complex_provider):
                llm = LLMProvider(provider=self.complex_provider)
                return ProviderRoute(self.complex_provider, llm, "complex_routing_enabled", complexity_score, True)
            # No silent fallback.
            return ProviderRoute(None, None, "complex_provider_unavailable", complexity_score, False)

        if current_llm is not None and getattr(current_llm, "provider", None):
            return ProviderRoute(
                str(current_llm.provider).lower(),
                current_llm,
                "current_primary_provider",
                complexity_score,
                bool(getattr(current_llm, "available", lambda: False)()),
            )

        if self._provider_available(self.default_provider):
            llm = LLMProvider(provider=self.default_provider)
            return ProviderRoute(self.default_provider, llm, "default_provider", complexity_score, True)
        return ProviderRoute(None, None, "default_provider_unavailable", complexity_score, False)
