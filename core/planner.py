"""
Structured Multi-Step Task Planner and Ambiguity Clarification Gate for TARS.

Provides:
- ``assess_request_ambiguity``: catches underspecified destructive/referential/messaging
  commands before guessing blindly or burning LLM tokens.
- ``build_planning_prompt`` & ``parse_task_plan``: structured JSON plan decomposition
  validating step tools against the allowed tool registry.
"""
from __future__ import annotations

import inspect
import json
import re
from typing import Any, Callable, Dict, Iterable, List, Optional

PLANNER_SYSTEM_PROMPT = (
    "You are TARS Structured Task Planner. Decompose the user's request into a minimal, "
    "deterministic sequence of verified tool steps. Never invent tool names. "
    "If the request is genuinely missing critical details (like recipient or file path), "
    'set "needs_clarification": true and provide a concise question instead of guessing.\n\n'
    "Return ONLY valid JSON matching:\n"
    "{\n"
    '  "objective": "concise goal statement",\n'
    '  "needs_clarification": false,\n'
    '  "clarification_question": "",\n'
    '  "steps": [\n'
    '    {"description": "what this step does", "tool": "exact_tool_name", "args": {}, "verify_check": ""}\n'
    "  ]\n"
    "}"
)


def assess_request_ambiguity(
    request: str,
    context: Optional[Dict[str, Any]] = None,
    wa_state: Any = None,
) -> Optional[Dict[str, Any]]:
    """
    Checks whether an incoming orchestrated request lacks a required concrete target.

    Returns ``{"needs_clarification": True, "question": ..., "reason": ...}`` only on
    unambiguously underspecified pronoun/bare commands without context, or ``None``.
    """
    clean = re.sub(r"[?!.,;]+$", "", (request or "").strip().lower())
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return {
            "needs_clarification": True,
            "question": "I didn't receive any instruction. What would you like me to do?",
            "reason": "empty_request",
        }

    ctx = context if isinstance(context, dict) else {}
    has_files_ctx = bool(ctx.get("last_directory") and ctx.get("last_files"))

    # 1. Underspecified destructive/file modification pronouns
    if re.fullmatch(
        r"(?:please\s+)?(?:delete|remove|erase|rename|move|copy)\s+(?:it|that|this|the\s+file|that\s+file|the\s+folder|that\s+folder)",
        clean,
    ):
        return {
            "needs_clarification": True,
            "question": "Which exact file or folder path should I modify?",
            "reason": "missing_target_path",
        }

    # 2. Referential file follow-up when no directory listing was cached yet
    if re.fullmatch(
        r"(?:please\s+)?(?:read|open|show|summarize)\s+(?:the\s+)?(?:first|1st|that|last)\s+(?:python\s+)?file(?:\s+please)?|"
        r"(?:please\s+)?(?:read|open)\s+it",
        clean,
    ) and not has_files_ctx:
        return {
            "needs_clarification": True,
            "question": "I don't have a recent folder or file list in context. Which file path should I open or read?",
            "reason": "missing_file_context",
        }

    # 3. Bare message/reply commands lacking both recipient and message text
    if re.fullmatch(
        r"(?:please\s+)?(?:send\s+(?:it|that|this|the\s+message|a\s+message)|message\s+(?:him|her|them)|text\s+(?:him|her|them)|reply(?:\s+to\s+(?:it|that|him|her|them))?)",
        clean,
    ):
        active_contact = ""
        if wa_state is not None:
            active_contact = str(getattr(wa_state, "active_contact", "") or getattr(wa_state, "last_contact", "") or "").strip()
        if not active_contact:
            return {
                "needs_clarification": True,
                "question": "Who should I message or reply to, and what would you like me to say?",
                "reason": "missing_recipient_or_body",
            }

    return None


def build_planning_prompt(
    request: str,
    tools_list: List[Callable],
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """Formats a compact tool manifest + live context for single-shot JSON planning."""
    tool_lines: List[str] = []
    for fn in tools_list:
        name = getattr(fn, "_canonical_tool_name", None) or getattr(fn, "__name__", "tool")
        try:
            sig = str(inspect.signature(fn))
        except Exception:
            sig = "(...)"
        doc = (inspect.getdoc(fn) or "").strip().splitlines()[0] if inspect.getdoc(fn) else ""
        tool_lines.append(f"- {name}{sig}: {doc[:100]}")

    ctx = context if isinstance(context, dict) else {}
    ctx_snapshot = {k: v for k, v in ctx.items() if k in {"last_directory", "last_active_app", "last_browser_url"} and v}
    return (
        f"User request: {request}\n"
        f"Recent context: {json.dumps(ctx_snapshot) if ctx_snapshot else '{}'}\n"
        f"Allowed tools:\n" + "\n".join(tool_lines[:45])
    )


def build_replan_prompt(
    request: str,
    completed_steps: List[Dict[str, Any]],
    failed_step: Dict[str, Any],
    tools_list: List[Callable],
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """Builds a targeted adaptive recovery planning prompt after a step failure."""
    base = build_planning_prompt(request, tools_list, context=context)
    return (
        f"{base}\n\n"
        f"Completed steps so far: {json.dumps(completed_steps, default=str)}\n"
        f"Failed step & error: {json.dumps(failed_step, default=str)}\n"
        "Generate ONLY the remaining recovery steps needed to finish the objective without repeating the exact failed action, "
        'or set "needs_clarification": true if recovery requires user input.'
    )


def parse_task_plan(
    raw_text: str,
    request: str,
    *,
    allowed_tools: Optional[Iterable[str]] = None,
    max_steps: int = 8,
) -> Dict[str, Any]:
    """Parses structured JSON plan output and validates step tools safely."""
    clean = (raw_text or "").strip()
    allowed = {str(t) for t in allowed_tools} if allowed_tools is not None else None
    parsed: Optional[Dict[str, Any]] = None

    if clean:
        candidates = [clean]
        fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", clean, re.IGNORECASE)
        if fenced:
            candidates.insert(0, fenced.group(1))
        braced = re.search(r"(\{[\s\S]*\})", clean)
        if braced and braced.group(1) not in candidates:
            candidates.append(braced.group(1))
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
            "objective": request,
            "needs_clarification": False,
            "clarification_question": "",
            "steps": [],
            "rejected_tools": [],
        }

    raw_steps = parsed.get("steps") if isinstance(parsed.get("steps"), list) else []
    valid_steps: List[Dict[str, Any]] = []
    rejected_tools: List[str] = []

    for item in raw_steps[: max(1, int(max_steps))]:
        if not isinstance(item, dict):
            continue
        tool_name = str(item.get("tool") or "").strip()
        if not tool_name:
            continue
        if allowed is not None and tool_name not in allowed:
            rejected_tools.append(tool_name)
            continue
        valid_steps.append({
            "description": str(item.get("description") or f"Execute {tool_name}").strip(),
            "tool": tool_name,
            "args": dict(item.get("args") or {}) if isinstance(item.get("args"), dict) else {},
            "verify_check": str(item.get("verify_check") or "").strip() or None,
        })

    return {
        "structured": True,
        "objective": str(parsed.get("objective") or request).strip(),
        "needs_clarification": bool(parsed.get("needs_clarification", False)),
        "clarification_question": str(parsed.get("clarification_question") or "").strip(),
        "steps": valid_steps,
        "rejected_tools": rejected_tools,
    }
