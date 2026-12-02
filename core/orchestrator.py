"""Central task orchestrator, multi-step planner, and closed-loop execution engine for TARS."""
import inspect
import os
import re
import time
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable

from core.task_state import TaskState, TaskStep
from core.provider_router import ProviderRouter
from core.cost_guard import CostGuard
from core.planner import (
    PLANNER_SYSTEM_PROMPT,
    assess_request_ambiguity,
    build_planning_prompt,
    build_replan_prompt,
    parse_task_plan,
)
from core.llm_provider import LLMProvider
from core.personality import build_runtime_context
from tools.verification import is_task_cancelled, reset_cancellation


class TaskOrchestrator:
    """
    Orchestrates complex multi-step Windows, browser, and filesystem tasks.
    Maintains task state, contextual memory for follow-up commands,
    bounded error recovery, and verification loops.
    """

    # Verbs that turn a request into an action instead of a question.  Used to
    # refuse reporting success when the model answered without running a tool.
    ACTION_VERBS = frozenset({
        "open", "close", "maximize", "maximise", "minimize", "minimise", "launch",
        "start", "stop", "kill", "terminate", "search", "type", "click", "press",
        "send", "create", "delete", "remove", "run", "shutdown", "restart", "reboot",
        "lock", "focus", "switch", "scroll", "set", "change", "play", "pause",
        "mute", "fullscreen", "snap", "minimize", "expand", "empty", "install",
        "uninstall", "write", "read", "move", "copy", "rename", "format", "sleep",
    })

    @classmethod
    def _is_question(cls, request: str) -> bool:
        """True when the request is a question about prior actions/state, not a new action."""
        text = (request or "").strip().lower()
        if text.endswith("?"):
            return True
        return any(
            marker in text
            for marker in (
                "what ", "which ", "how ", "did you", "did i", "have you",
                "tell me", "show me", "remind me", "what did", "what was",
            )
        )

    @classmethod
    def _is_action_request(cls, request: str) -> bool:
        """True when the request starts with a verb that must actually do something."""
        text = (request or "").strip().lower()
        prefix_re = re.compile(
            r"^(?:please|can\s+you|could\s+you|would\s+you|hey\s+tars|tars|"
            r"ok|okay|now|yes|yeah|sure|just|go\s+ahead(?:\s+and)?)\s+"
        )
        for _ in range(4):
            updated = prefix_re.sub("", text, count=1).strip()
            if updated == text:
                break
            text = updated
        first = text.split()[0] if text else ""
        return first in cls.ACTION_VERBS

    # Per-request budget.  A Gemini flash call that has not answered in 15s is a
    # dead request (504 DEADLINE_EXCEEDED) rather than slow thinking, so a long
    # budget only adds dead air before the failover kicks in.
    LLM_TIMEOUTS = {"bedrock": 45.0, "nvidia": 10.0, "groq": 10.0}

    @classmethod
    def _llm_timeout(cls, provider: Optional[str]) -> float:
        prov = (provider or "").lower()
        if prov == "bedrock":
            try:
                from core.llm_provider import _load_llm_settings
                bcfg = _load_llm_settings().get("bedrock") or {}
                if isinstance(bcfg, dict) and bcfg.get("timeout_seconds"):
                    return float(bcfg["timeout_seconds"])
            except Exception:
                pass
        return cls.LLM_TIMEOUTS.get(prov, 20.0)

    def _honest_llm_result(self, llm_result: Dict[str, Any], request: str) -> Dict[str, Any]:
        """
        Rewrites a model reply that ran no tools.

        A question can be answered without tools, but an action request (or a reply
        falsely claiming completion) with zero executed steps means nothing happened,
        so the result must not claim success.
        """
        if self._is_question(request):
            return llm_result
        if not llm_result.get("no_tool_calls"):
            return llm_result
        if llm_result.get("steps"):
            return llm_result

        text = (llm_result.get("response") or "").strip()
        lower = text.lower()
        # Strip benign trailing sign-off questions ("Anything else?", "Need anything else?")
        # so a hallucinated completion like "Message sent to Reshmaa. Anything else?"
        # is never misclassified as a clarification question.
        core_lower = re.sub(
            r"(?:\s*(?:anything else|need anything else|what else|shall i do anything else)\??)+$",
            "",
            lower,
        ).strip()
        is_question_or_prompt = core_lower.endswith("?") or any(
            marker in core_lower
            for marker in ("would you like", "should i", "do you want", "please confirm", "say yes")
        )
        claims_done = not is_question_or_prompt and any(
            re.search(rf"\b{word}\b", lower)
            for word in (
                "done", "opened", "closed", "sent", "created", "deleted", "completed",
                "maximized", "minimized", "launched", "typed", "pressed", "terminated",
                "shutting down", "searching", "opening", "closing",
            )
        )
        # Narrating an action in the present tense is the same lie as claiming it
        # finished: "Searching for 'ttf' on YouTube now..." with zero tool calls.
        claims_progress = not is_question_or_prompt and any(
            re.search(rf"\b{re.escape(word)}\b", lower)
            for word in (
                "searching", "opening", "launching", "clicking", "typing", "playing",
                "sending", "closing", "maximizing", "minimizing", "creating", "deleting",
                "i'll", "i will", "let me", "one moment", "working on it",
            )
        )
        if not self._is_action_request(request) and not claims_done and not claims_progress:
            return llm_result

        llm_result["success"] = False
        llm_result.pop("no_tool_calls", None)
        silent = (not text) or claims_done or claims_progress
        llm_result["response"] = (
            "I didn't run anything for that request."
            if silent
            else f"I didn't run anything for that request. {text}"
        )
        return llm_result

    def __init__(self, agent: Any):
        self.agent = agent
        self.llm = LLMProvider()
        self._default_llm = self.llm
        self.provider_router = ProviderRouter()
        self.last_provider_route: Dict[str, Any] = {}
        self._fallback_providers: Dict[str, LLMProvider] = {}
        self.cost_guard = CostGuard(limit_usd=0.0)
        try:
            from core.config_loader import get_llm_settings as _gls
            _routing = (_gls().get("routing") or {})
            self.cost_guard = CostGuard(limit_usd=float(_routing.get("max_budget_usd", 0.0) or 0.0))
        except Exception:
            pass
        self._cost_reservation_id: Optional[str] = None
        self._last_llm_result: Optional[Dict[str, Any]] = None
        self.current_task: Optional[TaskState] = None
        self.task_history: List[TaskState] = []
        self.context: Dict[str, Any] = {
            "last_directory": None,
            "last_files": [],
            "last_active_app": None,
            "last_browser_url": None,
        }
        self.restore_context()

    def restore_context(self) -> Dict[str, Any]:
        """Restores persisted working context from ``MemoryStore`` when available."""
        from core.memory import MemoryStore

        mem = getattr(self.agent, "memory", None)
        if not isinstance(mem, MemoryStore):
            return self.context
        try:
            saved = mem.get_working_context("orchestrator")
            if isinstance(saved, dict):
                for key in ("last_directory", "last_files", "last_active_app", "last_browser_url"):
                    if key in saved:
                        self.context[key] = saved[key]
        except Exception:
            pass
        return self.context

    def persist_context(self) -> None:
        """Persists working context to ``MemoryStore`` cleanly."""
        from core.memory import MemoryStore

        mem = getattr(self.agent, "memory", None)
        if isinstance(mem, MemoryStore):
            try:
                mem.set_working_context("orchestrator", self.context)
            except Exception:
                pass

    # Compact tool set for small local models (Ollama e.g. qwen3:4b) so context stays tight.
    OLLAMA_TOOL_NAMES = frozenset({
        "run_powershell",
        "launch_application", "open_folder", "lock_workstation", "get_system_telemetry",
        "set_system_volume", "media_control", "get_running_windows", "read_clipboard",
        "list_directory", "search_files", "read_file", "create_file_or_folder",
        "delete_file_or_folder",
        "inspect_screen", "click_coordinate", "type_text", "press_keys", "scroll_screen",
        "switch_window",
        "browser_navigate", "browser_click_first_result", "browser_extract_text", "smart_search",
        "close_site_tab",
        "smart_click", "smart_type",
        "open_whatsapp", "search_contacts", "get_active_chat", "open_whatsapp_chat",
        "get_latest_message", "send_whatsapp_message",
        "set_reminder", "list_active_reminders", "cancel_active_reminder",
        "list_unread_emails", "search_emails", "read_email", "send_email", "list_upcoming_events",
        "create_calendar_event",
        "remember_fact", "verify_action", "cancel_current_task",
    })

    WHATSAPP_MODEL_TOOLS = frozenset({
        "open_whatsapp", "get_whatsapp_state", "get_active_chat",
        "get_unread_chats", "search_contacts", "resolve_contact",
        "open_whatsapp_chat", "get_chat_messages", "get_latest_message",
        "get_contact_information", "search_messages", "view_status", "search_media",
        "send_whatsapp_message", "reply_to_message",
    })

    WHATSAPP_ALL_TOOLS = WHATSAPP_MODEL_TOOLS | frozenset({"open_chat", "send_message"})

    # Full model-facing tool set for cloud/frontier models while still omitting duplicate aliases.
    MODEL_TOOL_NAMES = frozenset({
        # Shell (confirmation-gated)
        "run_powershell",
        # System, power & hardware
        "launch_application", "open_folder", "lock_workstation", "get_system_telemetry",
        "get_top_processes", "set_system_volume", "set_screen_brightness", "media_control",
        "get_running_windows", "snap_window", "manage_virtual_desktop", "open_windows_setting",
        "read_clipboard", "write_clipboard", "get_network_info", "kill_process",
        "empty_recycle_bin", "system_power",
        # Files & archives
        "list_drives", "navigate_to_path", "list_directory", "search_files", "read_file",
        "get_file_metadata", "create_file_or_folder", "write_or_append_file",
        "copy_or_move_item", "zip_or_unzip", "delete_file_or_folder",
        # Screen, vision & input
        "take_screenshot", "inspect_screen", "describe_screen", "visual_verify", "run_visual_task", "click_coordinate",
        "double_click", "right_click", "drag_mouse", "type_text", "press_keys",
        "scroll_screen", "switch_window", "focus_window", "check_application_health", "close_active_window",
        "maximize_active_window", "minimize_active_window",
        # Web, Playwright & free knowledge
        "open_url", "smart_search", "fetch_webpage_summary", "get_free_knowledge", "get_weather",
        "browser_navigate", "browser_click_first_result",
        "browser_find_elements", "browser_click_element", "browser_extract_text",
        "browser_type", "browser_scroll", "browser_history_nav", "browser_get_tabs",
        "browser_switch_tab",
        "close_site_tab",
        # Desktop UI automation & WhatsApp
        "get_active_window", "get_active_window_context", "list_running_applications",
        "get_ui_elements", "click_ui_element", "type_into_ui_element", "wait_for_condition",
        "smart_click", "smart_type",
        # WhatsApp Desktop stateful agent suite
        "open_whatsapp", "get_whatsapp_state", "get_active_chat",
        "get_unread_chats", "search_contacts", "resolve_contact",
        "open_whatsapp_chat", "get_chat_messages", "get_latest_message",
        "get_contact_information", "search_messages", "view_status", "search_media",
        "send_whatsapp_message", "reply_to_message",
        # Reminders & scheduling
        "set_reminder", "list_active_reminders", "cancel_active_reminder",
        # Google Workspace
        "list_unread_emails", "search_emails", "read_email", "send_email", "list_upcoming_events",
        "create_calendar_event",
        # Memory & verification
        "remember_fact", "forget_fact", "search_memory", "verify_action", "cancel_current_task",
    })

    @staticmethod
    def _resolve_canonical_tool(name: str) -> Optional[Callable]:
        """Looks up the canonical implementation for a registry key across TARS tool modules."""
        import tools as tools_pkg
        from core import memory as memory_mod
        from core import scheduler as scheduler_mod
        import tools.google_workspace_tools as google_ws

        for mod in (tools_pkg, memory_mod, scheduler_mod, google_ws):
            candidate = getattr(mod, name, None)
            if callable(candidate):
                return candidate
        return None

    @staticmethod
    def _has_generic_or_invalid_signature(fn: Callable) -> bool:
        """True if ``fn`` is a mock, uninspectable, or *args/**kwargs wrapper without explicit params."""
        try:
            sig = inspect.signature(fn)
        except (ValueError, TypeError):
            return True
        explicit = [
            p for p in sig.parameters.values()
            if p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
        ]
        has_varargs = any(
            p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            for p in sig.parameters.values()
        )
        return has_varargs and not explicit

    @staticmethod
    def _schema_proxy(
        name: str,
        signature_source: Callable,
        doc_source: Optional[Callable] = None,
    ) -> Callable:
        """Creates a metadata-accurate schema callable bound to canonical registry key ``name``."""
        doc = (inspect.getdoc(signature_source) or "").strip()
        if not doc and doc_source is not None:
            doc = (inspect.getdoc(doc_source) or "").strip()
        if not doc:
            doc = f"Run {name}."

        def _declared_tool(*args, **kwargs):
            return signature_source(*args, **kwargs)

        _declared_tool.__name__ = name
        _declared_tool.__qualname__ = name
        _declared_tool._canonical_tool_name = name
        _declared_tool.__doc__ = doc
        try:
            _declared_tool.__signature__ = inspect.signature(signature_source)
        except (ValueError, TypeError):
            pass
        try:
            _declared_tool.__annotations__ = dict(getattr(signature_source, "__annotations__", {}) or {})
        except Exception:
            pass
        return _declared_tool

    CORE_TOOL_NAMES = frozenset({
        "run_powershell",
        "launch_application", "open_folder", "get_system_telemetry",
        "get_top_processes", "get_running_windows", "get_network_info",
        "list_drives", "navigate_to_path", "list_directory", "search_files", "read_file",
        "get_file_metadata", "create_file_or_folder", "write_or_append_file",
        "copy_or_move_item", "zip_or_unzip", "delete_file_or_folder",
        "get_free_knowledge", "get_weather",
        "remember_fact", "forget_fact", "search_memory", "verify_action", "cancel_current_task",
    })

    BROWSER_TOOL_NAMES = frozenset({
        "open_url", "close_site_tab", "smart_search", "fetch_webpage_summary",
        "browser_navigate", "browser_click_first_result",
        "browser_find_elements", "browser_click_element", "browser_extract_text",
        "browser_type", "browser_scroll", "browser_history_nav", "browser_get_tabs",
        "browser_switch_tab",
    })

    GOOGLE_WS_TOOL_NAMES = frozenset({
        "list_unread_emails", "search_emails", "read_email", "send_email",
        "list_upcoming_events", "create_calendar_event",
    })

    REMINDER_TOOL_NAMES = frozenset({
        "set_reminder", "list_active_reminders", "cancel_active_reminder",
    })

    WINDOW_APP_TOOL_NAMES = frozenset({
        "list_running_applications", "get_active_window", "get_active_window_context",
        "focus_window", "check_application_health", "switch_window", "close_active_window",
        "maximize_active_window", "minimize_active_window", "snap_window",
        "kill_process", "wait_for_condition",
    })

    INPUT_SCREEN_TOOL_NAMES = frozenset({
        "take_screenshot", "inspect_screen", "describe_screen", "visual_verify", "run_visual_task",
        "click_coordinate", "double_click", "right_click", "drag_mouse",
        "type_text", "press_keys", "scroll_screen",
        "get_ui_elements", "click_ui_element", "type_into_ui_element",
        "smart_click", "smart_type",
    })

    SYSTEM_CTRL_TOOL_NAMES = frozenset({
        "lock_workstation", "set_system_volume", "set_screen_brightness", "media_control",
        "manage_virtual_desktop", "open_windows_setting",
        "read_clipboard", "write_clipboard", "empty_recycle_bin", "system_power",
    })

    _WHATSAPP_TRIGGERS = (
        "whatsapp", "message", "msg", "messg", "chat", "contact", "reply", "unread",
        "send ", "ping", "view status", "whatsapp status",
    )
    _BROWSER_TRIGGERS = (
        "http://", "https://", "localhost", "127.0.0.1", ".com", ".org", ".net", ".io",
        "browser", "brave", "chrome", "edge", "web", "website", "site", "page", "url",
        "link", "tab", "youtube", "google", "search", "selector", "dom",
        "extract", "article", "scrape", "navigate",
        "github", "gitlab", "pull request",
        "video", "first result",
    )
    _GOOGLE_TRIGGERS = (
        "email", "mail", "gmail", "inbox", "unread", "calendar", "event", "meeting", "schedule", "agenda", "appointment",
    )
    _REMINDER_TRIGGERS = ("remind", "reminder", "timer", "alarm", "alert")
    _WINDOW_TRIGGERS = (
        "window", "windows", "running app", "visible running", "applications", "focus",
        "switch", "close", "minimize", "maximize", "snap", "tile", "kill", "process", "wait",
    )
    _INPUT_SCREEN_TRIGGERS = (
        "screen", "screenshot", "capture", "describe screen", "inspect screen",
        "click coordinate", "double click", "right click", "drag", "mouse", "cursor",
        "press key", "hotkey", "keyboard", "ui element", "notepad", "type into",
        "visible", "popup", "dialog", "modal", "button", "error", "look at", "visual",
    )
    _SYSTEM_CTRL_TRIGGERS = (
        "clipboard", "copy", "paste", "volume", "mute", "bright", "play", "pause",
        "music", "spotify", "setting", "shutdown", "restart", "reboot", "sleep",
        "lock", "recycle", "virtual desktop",
    )

    def _select_tool_names(
        self,
        base_pool: frozenset,
        request: Optional[str] = None,
        wa_state: Any = None,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> frozenset:
        """Selects core + intent-matched domain tools to shrink prompt token bloat cleanly."""
        scope_request, workspace = getattr(self, "_workspace_request", (None, {}))
        if request and request == scope_request:
            from core.app_routing import scoped_whatsapp_follow_up
            if scoped_whatsapp_follow_up(request.strip().lower(), workspace):
                return base_pool & (self.WHATSAPP_MODEL_TOOLS | {"cancel_current_task"})
        if not request or os.getenv("TARS_DISABLE_TOOL_FILTERING") == "1":
            return base_pool

        parts = [str(request)]
        for item in (history or [])[-2:]:
            if isinstance(item, dict) and isinstance(item.get("content"), str):
                parts.append(item["content"][:200])
        ctx_text = " ".join(parts).lower()

        chosen = set(self.CORE_TOOL_NAMES)
        has_browser = bool(workspace.get("kind") == "browser" or self.context.get("last_browser_url") or self.context.get("last_browser_requested_url")
                           or any(kw in ctx_text for kw in self._BROWSER_TRIGGERS))
        from core.app_routing import permits_whatsapp_contact_action
        if permits_whatsapp_contact_action(str(request), workspace, wa_state):
            chosen.update(self.WHATSAPP_MODEL_TOOLS)
        if has_browser:
            chosen.update(self.BROWSER_TOOL_NAMES)
            chosen.update({"get_ui_elements", "click_ui_element", "type_into_ui_element",
                           "smart_click", "smart_type", "get_active_window_context",
                           "focus_window", "press_keys", "scroll_screen", "describe_screen"})
        if any(kw in ctx_text for kw in self._GOOGLE_TRIGGERS):
            chosen.update(self.GOOGLE_WS_TOOL_NAMES)
        if any(kw in ctx_text for kw in self._REMINDER_TRIGGERS):
            chosen.update(self.REMINDER_TOOL_NAMES)
        if any(kw in ctx_text for kw in self._WINDOW_TRIGGERS):
            chosen.update(self.WINDOW_APP_TOOL_NAMES)
        if any(kw in ctx_text for kw in self._INPUT_SCREEN_TRIGGERS) or (
            not has_browser and any(w in ctx_text for w in ("click", "type", "scroll"))
        ):
            chosen.update(self.INPUT_SCREEN_TOOL_NAMES)
        if any(kw in ctx_text for kw in self._SYSTEM_CTRL_TRIGGERS):
            chosen.update(self.SYSTEM_CTRL_TOOL_NAMES)

        return frozenset(name for name in chosen if name in base_pool)

    def _tools_for_provider(
        self,
        provider_name: Optional[str] = None,
        request: Optional[str] = None,
        wa_state: Any = None,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Callable]:
        """Returns the curated tool declarations exposed to the configured LLM."""
        active_provider = provider_name or getattr(self.llm, "provider", "")
        base_pool = (
            self.OLLAMA_TOOL_NAMES
            if str(active_provider or "").strip().lower() == "ollama"
            else self.MODEL_TOOL_NAMES
        )
        selected = self._select_tool_names(base_pool, request=request, wa_state=wa_state, history=history)
        declarations: List[Callable] = []
        for name in sorted(selected):
            if name not in self.agent.tool_registry:
                continue
            fn = self.agent.tool_registry[name]
            canonical = self._resolve_canonical_tool(name)

            # Fallback to canonical signature/description when a registered tool
            # is a mock (missing __name__) or generic *args/**kwargs wrapper.
            missing_name = not hasattr(fn, "__name__")
            generic_wrapper = self._has_generic_or_invalid_signature(fn)
            if (missing_name or generic_wrapper) and callable(canonical):
                sig_source = canonical
            elif missing_name:
                continue
            else:
                sig_source = fn

            fn_name = getattr(sig_source, "__name__", None)
            has_doc = bool((inspect.getdoc(sig_source) or "").strip())
            if fn_name == name and (has_doc or canonical is None):
                declarations.append(sig_source)
            else:
                declarations.append(self._schema_proxy(name, sig_source, doc_source=canonical))
        return declarations

    def _llm_tool_executor(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """
        Normalizes tool results for the model.

        Several tools return a list or a bare string (get_running_windows,
        list_running_applications, get_free_knowledge).  The fast path expects
        those native types, so the wrapping happens here instead of inside
        TARSAgent.execute_tool.
        """
        # A greeting or common word is not a real contact.  A capable model may
        # still try to "send hello ..." to a contact literally named "hello";
        # refuse and ask for a real name instead of firing a message into the void.
        scope_request, workspace = getattr(self, "_workspace_request", (None, {}))
        if scope_request:
            from core.app_routing import scoped_whatsapp_follow_up, permits_whatsapp_contact_action
            whatsapp_launch = (name in {"launch_application", "open_application"}
                               and str((args or {}).get("app_name", "")).strip().lower() in {"whatsapp", "whatsapp desktop"})
            if ((whatsapp_launch or name in {"open_whatsapp", "search_contacts", "resolve_contact", "open_whatsapp_chat", "open_chat"})
                    and not permits_whatsapp_contact_action(scope_request, workspace, getattr(self.agent, "whatsapp_state", None))):
                return {"success": False, "error": "The request did not clearly ask to search for or open a WhatsApp contact. Ask the user to clarify."}
            if (scoped_whatsapp_follow_up(scope_request.strip().lower(), workspace)
                    and name not in (self.WHATSAPP_ALL_TOOLS | {"cancel_current_task"})):
                return {"success": False, "error": "This request is scoped to WhatsApp Desktop."}
        args = dict(args or {})
        wa_state = getattr(self.agent, "whatsapp_state", None)
        if name in {"send_whatsapp_message", "send_message", "reply_to_message"}:
            blocked = getattr(self, "_whatsapp_send_failure", None)
            if blocked:
                return {**blocked, "success": False,
                        "error": "Recipient verification failed this turn. Stop trying send aliases and report the verification error: " + str(blocked.get("error", ""))}
            raw_contact = str(args.get("contact_name") or args.get("contact") or "").strip()
            ref_res: Dict[str, Any] = {}
            if wa_state is not None and raw_contact:
                ref_res = wa_state.resolve_contact_reference(raw_contact)
                if ref_res.get("ambiguous"):
                    return {
                        "success": False,
                        "ambiguous": True,
                        "candidates": ref_res.get("candidates", []),
                        "error": ref_res.get("clarification_question") or ref_res.get("error"),
                        "whatsapp_state": wa_state.snapshot(),
                    }
            contact_low = raw_contact.lower()
            is_contextual = bool(ref_res.get("resolved") and ref_res.get("contact"))
            if name == "send_whatsapp_message" and not is_contextual:
                if contact_low in self.agent.WHATSAPP_SEND_STOPWORDS or contact_low in self.agent.WHATSAPP_CONTACT_PLACEHOLDERS:
                    return {
                        "success": False,
                        "error": f"'{raw_contact}' is not a valid contact name. Ask the user who to message.",
                    }
            dup_target = (
                (ref_res.get("contact") if is_contextual else raw_contact)
                or (wa_state.active_chat if wa_state is not None else "")
                or ""
            )
            msg_text = str(args.get("message") or "").strip()
            active_req = getattr(self, "_active_user_request", "") or ""
            explicit_resend = bool(
                re.search(r"\b(?:resend|send\s+again|retry\s+send|try\s+again)\b", active_req, re.IGNORECASE)
            )
            if (
                wa_state is not None
                and dup_target
                and msg_text
                and not explicit_resend
                and wa_state.has_recent_uncertain_send(dup_target, msg_text)
            ):
                return {
                    "success": False,
                    "verified": False,
                    "verification": "BLOCKED_DUPLICATE",
                    "contact": dup_target,
                    "error": (
                        f"Previous send of this message to '{dup_target}' had unconfirmed delivery. "
                        "Refusing automatic duplicate resend; tell the user to verify WhatsApp manually."
                    ),
                    "whatsapp_state": wa_state.snapshot(),
                }
        # Reject hallucinated/unknown tool names (and search/browser tools that are
        # not exposed to the model) so it answers from its own knowledge instead.
        allowed = self.MODEL_TOOL_NAMES | self.OLLAMA_TOOL_NAMES | self.WHATSAPP_ALL_TOOLS
        if name not in allowed:
            return {"success": False, "error": f"Tool '{name}' is not available. Answer from your own knowledge."}
        result = self.agent.execute_tool(name, args)
        if (name in {"send_whatsapp_message", "send_message", "reply_to_message"}
                and isinstance(result, dict) and result.get("success") is False
                and str(result.get("verification", "")).upper() in {"MISMATCH", "UNKNOWN"}):
            self._whatsapp_send_failure = dict(result)
        # Sync agent & memory state with WhatsApp interaction outcome
        if isinstance(result, dict) and result.get("success") and name in {
            "send_whatsapp_message", "send_message", "reply_to_message",
            "open_whatsapp_chat", "open_chat",
        }:
            contact_val = result.get("contact") or args.get("contact_name") or args.get("contact")
            if contact_val:
                self.agent.last_whatsapp_contact = contact_val
            if name in {"send_whatsapp_message", "send_message", "reply_to_message"}:
                try:
                    if hasattr(self.agent, "memory") and self.agent.memory is not None:
                        self.agent.memory.set_user_preference(
                            "last_whatsapp_message",
                            {
                                "contact": contact_val,
                                "message": args.get("message"),
                                "verification": result.get("verification"),
                            },
                        )
                except Exception:
                    pass
        if isinstance(result, dict):
            if wa_state is not None and name in self.WHATSAPP_ALL_TOOLS:
                result.setdefault("whatsapp_state", wa_state.snapshot())
            return result
        return {"success": result is not None, "result": result}

    def cancel(self) -> None:
        """Signals cancellation of the active task."""
        if self.current_task:
            self.current_task.cancelled = True
        from tools.verification import request_task_cancellation
        request_task_cancellation()

    def resolve_follow_up(self, request: str) -> Optional[Dict[str, Any]]:
        """
        Resolves contextual follow-up requests referring to recent task state.
        Examples:
        - "Open the first file"
        - "Read that file" / "Read the first python file"
        - "Go back"
        - "Tell me what you found"
        """
        clean = request.strip().lower()

        # Follow-up: "read the first file" or "read that file"
        if re.search(r"\bread\s+(?:the\s+)?(?:first|that|1st)\s+file\b|\bread\s+it\b", clean):
            last_files = self.context.get("last_files", [])
            last_dir = self.context.get("last_directory")
            if last_files and last_dir:
                first_file = last_files[0]
                filename = first_file["name"] if isinstance(first_file, dict) else str(first_file)
                full_path = str(Path(last_dir) / filename)
                res = self.agent.execute_tool("read_file", {"path": full_path})
                if res.get("success"):
                    snippet = res["content"][:240].strip()
                    resp = f"Reading '{filename}': {snippet}"
                    return {
                        "success": True,
                        "response": resp,
                        "steps": [{"tool": "read_file", "args": {"path": full_path}, "result": res}]
                    }
                return {
                    "success": False,
                    "response": f"Could not read '{filename}': {res.get('error', 'Unknown error')}.",
                    "steps": [{"tool": "read_file", "args": {"path": full_path}, "result": res}]
                }

        # Follow-up: "read the first python file"
        if re.search(r"\bread\s+(?:the\s+)?(?:first|that|1st)\s+python\s+file\b", clean):
            last_files = self.context.get("last_files", [])
            last_dir = self.context.get("last_directory")
            if last_files and last_dir:
                py_file = next(
                    (f["name"] if isinstance(f, dict) else f for f in last_files if (f.get("name", "") if isinstance(f, dict) else str(f)).endswith(".py")),
                    None
                )
                if py_file:
                    full_path = str(Path(last_dir) / py_file)
                    res = self.agent.execute_tool("read_file", {"path": full_path})
                    if res.get("success"):
                        snippet = res["content"][:240].strip()
                        return {
                            "success": True,
                            "response": f"Contents of '{py_file}': {snippet}",
                            "steps": [{"tool": "read_file", "args": {"path": full_path}, "result": res}]
                        }

        # Follow-up: "open the first file"
        if re.search(r"\bopen\s+(?:the\s+)?(?:first|that|1st)\s+file\b", clean):
            last_files = self.context.get("last_files", [])
            last_dir = self.context.get("last_directory")
            if last_files and last_dir:
                first_file = last_files[0]
                filename = first_file["name"] if isinstance(first_file, dict) else str(first_file)
                full_path = str(Path(last_dir) / filename)
                res = self.agent.execute_tool("launch_application", {"app_name": full_path})
                return {
                    "success": True,
                    "response": f"Opened '{filename}'.",
                    "steps": [{"tool": "launch_application", "args": {"app_name": full_path}, "result": res}]
                }

        # Follow-up: "what did you find" / "tell me what you found" / "summarize"
        if re.search(r"\b(?:what\s+did\s+you\s+find|tell\s+me\s+what\s+you\s+found|what\s+was\s+in\s+there)\b", clean):
            last_dir = self.context.get("last_directory")
            last_files = self.context.get("last_files", [])
            if last_dir:
                names = [f["name"] if isinstance(f, dict) else str(f) for f in last_files[:10]]
                return {
                    "success": True,
                    "response": f"In {last_dir}, I found {len(last_files)} file(s): {', '.join(names) if names else 'none'}.",
                    "steps": []
                }

        # Follow-up: "read that webpage" / "extract page text" after browser navigation
        if re.search(r"\b(?:read\s+(?:this|that)\s+page|extract\s+(?:page\s+)?text|what\s+does\s+the\s+page\s+say)\b", clean):
            if self.context.get("last_browser_url"):
                res = self.agent.execute_tool("browser_extract_text", {})
                if res.get("success"):
                    snippet = (res.get("text") or "")[:400].strip()
                    return {
                        "success": True,
                        "response": f"Page '{res.get('title', 'Page')}': {snippet}",
                        "steps": [{"tool": "browser_extract_text", "args": {}, "result": res}],
                    }

        return None

    def execute_compound_filesystem_task(self, request: str, on_status: Optional[Callable[[str], None]] = None) -> Optional[Dict[str, Any]]:
        """
        Executes multi-step filesystem navigation, drive checks, and folder listing.
        Handles the master requirement:
        'Open D drive, go to the CWD folder, and tell me what files are inside.'
        """
        clean = request.strip().lower()

        # Match pattern: open/go to <drive/path> and (go to/open) <folder> and (tell me/list) files
        fs_compound = re.search(
            r"(?:open|navigate\s+to|go\s+to)\s+(?:the\s+)?([a-zA-Z])(?:\s*(?:drive|disk)|:)?.*?(?:go\s+to|open|navigate\s+to)\s+(?:the\s+)?([a-zA-Z0-9_\-\.]+)(?:\s+(?:folder|directory|dir))?(?:(?:,\s*|\s+)?and\s+(?:tell\s+me|list|show|what).*?)?$",
            clean,
            re.IGNORECASE
        )
        if not fs_compound:
            # Alternate match: "open <target> and tell me what files are inside"
            fs_alt = re.search(
                r"(?:open|navigate\s+to|go\s+to)\s+(?:the\s+)?([a-zA-Z0-9_\\\-:\.\s]+?)(?:\s+folder|\s+directory|\s+dir)?\s+and\s+(?:tell\s+me\s+what\s+files\s+are\s+inside|list\s+the\s+files|show\s+files)",
                clean
            )
            if fs_alt:
                target_str = fs_alt.group(1).strip()
                drive_letter = target_str[0].upper() if (len(target_str) >= 2 and target_str[1] == ":") else None
                subfolder = target_str[2:].strip("\\/ ") if drive_letter else target_str
            else:
                return None
        else:
            drive_letter = fs_compound.group(1).upper()
            subfolder = fs_compound.group(2).strip()

        steps_log = []

        if on_status:
            on_status(f"Resolving drive {drive_letter}: and target folder '{subfolder}'...")

        # Step 1: Verify drive exists
        drive_path = Path(f"{drive_letter}:\\")
        if not drive_path.exists():
            from tools.filesystem_tools import list_drives
            drives_info = list_drives()
            available = [d["drive"] for d in drives_info.get("drives", [])]
            return {
                "success": False,
                "response": f"Drive {drive_letter}: does not exist. Available drives on this PC: {', '.join(available)}.",
                "steps": [{"step": 1, "description": "Verify drive", "result": {"exists": False}}]
            }

        # Step 2: Resolve subfolder on the drive
        target_dir = drive_path / subfolder
        # Check if subfolder was literally "cwd" (current working directory)
        if subfolder.lower() in ["cwd", "current directory", "working directory"]:
            # Check if CWD is located on this drive
            cwd_path = Path.cwd()
            if cwd_path.drive.upper() == f"{drive_letter}:":
                target_dir = cwd_path

        step1_res = self.agent.execute_tool("navigate_to_path", {"target_path": str(target_dir), "open_in_explorer": True})
        steps_log.append({"tool": "navigate_to_path", "args": {"target_path": str(target_dir)}, "result": step1_res})

        # Step 3: Handle missing directory
        if not target_dir.exists():
            # Inspect root of drive to offer real existing directories
            available_folders = []
            try:
                available_folders = [item.name for item in drive_path.iterdir() if item.is_dir()][:8]
            except Exception:
                pass

            resp = (
                f"Folder '{subfolder}' does not exist on {drive_letter}:\\. "
                f"Available folders on {drive_letter}: drive are: {', '.join(available_folders) if available_folders else 'None'}."
            )
            return {
                "success": False,
                "response": resp,
                "steps": steps_log
            }

        # Step 4: List directory contents (separating files from folders)
        if on_status:
            on_status(f"Inspecting directory contents of {target_dir}...")

        list_res = self.agent.execute_tool("list_directory", {"location": str(target_dir)})
        steps_log.append({"tool": "list_directory", "args": {"location": str(target_dir)}, "result": list_res})

        # Update task context for follow-up questions
        self.context["last_directory"] = str(target_dir)
        self.context["last_files"] = list_res.get("files", [])

        # Step 5: Format spoken output
        file_count = list_res.get("files_count", 0)
        dir_count = list_res.get("subdirectories_count", 0)
        summary = list_res.get("summary", "")

        spoken_reply = (
            f"Opened {target_dir.name} on {drive_letter} drive in File Explorer. "
            f"Contains {dir_count} folder(s) and {file_count} file(s). {summary}"
        )

        return {
            "success": True,
            "response": spoken_reply,
            "steps": steps_log
        }

    def execute_compound_browser_task(self, request: str, on_status: Optional[Callable[[str], None]] = None) -> Optional[Dict[str, Any]]:
        """
        Executes multi-step browser automation.
        Handles the master requirement:
        'Open Brave, search YouTube, and click the first relevant result.'
        """
        clean = request.strip().lower()

        # Match pattern: open (brave|browser|chrome), search <query>, and click the first (relevant) result
        browser_match = re.search(
            r"(?:open|launch)\s+(?:brave|chrome|browser).*?(?:search|look\s+up)\s+(?:for\s+)?([a-zA-Z0-9_\-\s]+?)\s+and\s+(?:click|open)\s+(?:the\s+)?(?:first|top|1st)\s+(?:relevant\s+)?result",
            clean
        )
        if not browser_match:
            # Check if query is simpler: "search youtube and click the first result"
            search_click = re.search(
                r"search\s+(?:for\s+)?([a-zA-Z0-9_\-\s]+?)\s+and\s+(?:click|open)\s+(?:the\s+)?(?:first|top|1st)\s+(?:relevant\s+)?result",
                clean
            )
            if search_click:
                query = search_click.group(1).strip()
            else:
                return None
        else:
            query = browser_match.group(1).strip()

        steps_log = []

        if on_status:
            on_status(f"Launching Brave and searching for '{query}'...")

        # Step 1: Browser search via Playwright
        engine = "youtube" if "youtube" in query.lower() and query.lower() != "youtube" else "google"
        search_res = self.agent.execute_tool("browser_search", {"query": query, "engine": engine})
        steps_log.append({"tool": "browser_search", "args": {"query": query, "engine": engine}, "result": search_res})

        if not search_res.get("success"):
            # Seamless fallback to desktop browser smart interaction
            launch_res = self.agent.execute_tool("launch_application", {"app_name": "brave"})
            steps_log.append({"tool": "launch_application", "args": {"app_name": "brave"}, "result": launch_res})
            if not (isinstance(launch_res, dict) and launch_res.get("success")):
                return {
                    "success": False,
                    "response": (launch_res.get("error") if isinstance(launch_res, dict) else None) or "Could not launch Brave.",
                    "steps": steps_log,
                }
            time.sleep(0.15)
            s_res = self.agent.execute_tool("smart_search", {"query": query, "engine": engine})
            time.sleep(0.15)
            c_res = self.agent.execute_tool("smart_click", {"target": "first result"})
            steps_log.extend([
                {"tool": "smart_search", "args": {"query": query, "engine": engine}, "result": s_res},
                {"tool": "smart_click", "args": {"target": "first result"}, "result": c_res}
            ])
            fallback_ok = (
                isinstance(s_res, dict) and bool(s_res.get("success"))
                and isinstance(c_res, dict) and bool(c_res.get("success"))
            )
            return {
                "success": fallback_ok,
                "response": (
                    f"Opened Brave, searched for '{query}' on {engine.title()}, and activated the first result."
                    if fallback_ok
                    else (
                        (c_res.get("error") if isinstance(c_res, dict) else None)
                        or (s_res.get("error") if isinstance(s_res, dict) else None)
                        or f"Searched '{query}' in Brave, but could not complete the browser workflow."
                    )
                ),
                "steps": steps_log
            }

        # Step 2: Click the first organic search result
        if on_status:
            on_status(f"Inspecting search results and selecting first organic link...")

        click_res = self.agent.execute_tool("browser_click_first_result", {"intent_filter": query})
        steps_log.append({"tool": "browser_click_first_result", "args": {"intent_filter": query}, "result": click_res})

        if click_res.get("success"):
            dest_title = click_res.get("destination_title") or click_res.get("clicked_title") or query
            dest_url = click_res.get("url", "")
            self.context["last_browser_url"] = dest_url
            spoken_reply = f"Searched '{query}' in Brave and opened the first result: '{dest_title}'."
            return {
                "success": True,
                "response": spoken_reply,
                "steps": steps_log
            }
        else:
            # Fallback to desktop smart click
            c_res = self.agent.execute_tool("smart_click", {"target": "first result"})
            steps_log.append({"tool": "smart_click", "args": {"target": "first result"}, "result": c_res})
            fb_ok = isinstance(c_res, dict) and bool(c_res.get("success"))
            return {
                "success": fb_ok,
                "response": (
                    f"Searched for '{query}' in Brave and activated the top result."
                    if fb_ok
                    else (c_res.get("error") if isinstance(c_res, dict) else None) or f"Could not activate top result for '{query}'."
                ),
                "steps": steps_log
            }

    def _get_fallback_providers(self) -> List[LLMProvider]:
        """
        Returns secondary configured & reachable LLMProvider instances in priority
        order so TARS fails over seamlessly if the primary provider is down,
        rate-limited, or returning an upstream gateway notice.
        """
        if not isinstance(self.llm, LLMProvider) or os.getenv("TARS_DISABLE_PROVIDER_FAILOVER") == "1":
            return []
        try:
            from core.config_loader import get_llm_settings as _gls
            _routing = (_gls().get("routing") or {})
            if isinstance(_routing, dict) and str(_routing.get("fallback_policy") or "configured").strip().lower() == "none":
                return []
        except Exception:
            pass

        from core.llm_provider import _load_llm_settings
        settings_llm = _load_llm_settings()
        cfg_fallbacks = settings_llm.get("fallback_providers")
        cfg_models = settings_llm.get("fallback_models")
        if isinstance(cfg_fallbacks, list) and cfg_fallbacks:
            order = tuple(str(p).strip().lower() for p in cfg_fallbacks if p)
        else:
            # Automatic fallback never escalates to Bedrock Opus unless explicitly enabled
            order = ("groq", "nvidia")

        allow_bedrock_fallback = os.getenv("TARS_ALLOW_BEDROCK_FALLBACK") == "1"
        candidates: List[LLMProvider] = []
        for idx, prov_name in enumerate(order):
            if prov_name == self.llm.provider:
                continue
            if prov_name == "bedrock" and not allow_bedrock_fallback and not (
                isinstance(cfg_fallbacks, list) and "bedrock" in [str(x).lower() for x in cfg_fallbacks]
            ):
                continue
            fb_model: Optional[str] = None
            if isinstance(cfg_models, list) and idx < len(cfg_models):
                raw_m = str(cfg_models[idx] or "").strip()
                if raw_m:
                    fb_model = raw_m
            inst = self._fallback_providers.get(prov_name)
            if inst is None or (fb_model and getattr(inst, "model", None) != fb_model):
                inst = LLMProvider(provider=prov_name, model=fb_model) if fb_model else LLMProvider(provider=prov_name)
                self._fallback_providers[prov_name] = inst
            if inst.available():
                candidates.append(inst)
        return candidates

    def _finalize_task(
        self,
        task_state: TaskState,
        result: Dict[str, Any],
        *,
        plan_source: str = "direct",
    ) -> Dict[str, Any]:
        """Synchronizes executed step traces into ``TaskState`` and records history."""
        task_state.plan_source = plan_source
        task_state.context = dict(self.context)
        raw_steps = result.get("steps") or []
        if not task_state.steps and isinstance(raw_steps, list):
            for idx, entry in enumerate(raw_steps):
                if not isinstance(entry, dict):
                    continue
                t_name = str(entry.get("tool") or entry.get("description") or f"step_{idx + 1}")
                t_args = entry.get("args") if isinstance(entry.get("args"), dict) else {}
                t_res = entry.get("result")
                step_ok = not (isinstance(t_res, dict) and t_res.get("success") is False)
                step = TaskStep(
                    index=idx,
                    description=str(entry.get("description") or f"Execute {t_name}"),
                    tool=t_name,
                    args=dict(t_args),
                    status="done" if step_ok else "failed",
                    result=t_res,
                    error=(t_res.get("error") if isinstance(t_res, dict) and not step_ok else None),
                    attempts=1,
                )
                task_state.steps.append(step)
                if step_ok:
                    task_state.completed.append(idx)
                else:
                    task_state.failed.append(idx)
        task_state.current_index = len(task_state.steps)
        task_state.cancelled = bool(result.get("cancelled", False))
        task_state.clarification_needed = bool(result.get("needs_clarification", task_state.clarification_needed))
        task_state.finish(str(result.get("response") or ""), success=bool(result.get("success", False)))
        self.current_task = task_state
        self.task_history.append(task_state)
        if len(self.task_history) > 50:
            self.task_history = self.task_history[-50:]

        from core.memory import MemoryStore

        mem = getattr(self.agent, "memory", None)
        if isinstance(mem, MemoryStore):
            try:
                mem.set_working_context("orchestrator", self.context)
                mem.record_task_snapshot(task_state.to_dict())
                term_status = (
                    "cancelled"
                    if task_state.cancelled
                    else "awaiting_confirmation"
                    if result.get("requires_confirmation")
                    else "completed"
                    if result.get("success")
                    else "failed"
                )
                mem.finish_task_checkpoint(task_state.task_id, task_state.to_dict(), status=term_status)
            except Exception:
                pass
        return result

    def _save_live_checkpoint(self, task_state: TaskState, status: str = "in_progress") -> None:
        from core.memory import MemoryStore

        mem = getattr(self.agent, "memory", None)
        if isinstance(mem, MemoryStore):
            try:
                task_state.context = dict(self.context)
                mem.set_working_context("orchestrator", self.context)
                mem.save_task_checkpoint(task_state.task_id, task_state.to_dict(), status=status)
            except Exception:
                pass

    def get_interrupted_tasks(self, limit: int = 10) -> List[Dict[str, Any]]:
        """Lists interrupted or in-progress checkpointed tasks persisted in MemoryStore."""
        from core.memory import MemoryStore

        mem = getattr(self.agent, "memory", None)
        if not isinstance(mem, MemoryStore):
            return []
        try:
            return mem.get_interrupted_tasks(limit=limit)
        except Exception:
            return []

    def _execute_plan_state(
        self,
        task_state: TaskState,
        *,
        on_status: Optional[Callable[[str], None]] = None,
        verify_each_step: bool = True,
        replan_on_failure: bool = True,
        max_steps: int = 8,
    ) -> Dict[str, Any]:
        """Executes remaining planned steps with per-step checkpoints and bounded adaptive recovery."""
        import json as _json

        self.current_task = task_state
        if task_state.context:
            for k in ("last_directory", "last_files", "last_active_app", "last_browser_url"):
                if k in task_state.context and task_state.context[k] is not None:
                    self.context[k] = task_state.context[k]

        executed_steps: List[Dict[str, Any]] = [
            {
                "description": s.description,
                "tool": s.tool,
                "args": s.args,
                "result": s.result,
                "resumed_completed": True,
            }
            for s in task_state.steps
            if s.status == "done"
        ]
        tried_sigs: set[tuple[str, str]] = {
            (str(s.tool or ""), _json.dumps(s.args or {}, sort_keys=True))
            for s in task_state.steps
            if s.status in {"done", "failed"}
        }
        sig_counts: Dict[tuple[str, str], int] = {s: 1 for s in tried_sigs}
        last_summary = ""
        replans_used = 0
        wa_state = getattr(self.agent, "whatsapp_state", None)
        idx = max(0, int(task_state.current_index or 0))

        while idx < len(task_state.steps):
            step = task_state.steps[idx]
            if step.status == "done":
                idx += 1
                task_state.current_index = max(task_state.current_index, idx)
                continue

            if is_task_cancelled():
                task_state.cancelled = True
                return self._finalize_task(
                    task_state,
                    {"success": False, "cancelled": True, "response": "Task cancelled.", "steps": executed_steps},
                    plan_source=task_state.plan_source or "structured_plan",
                )

            sig = (str(step.tool or ""), _json.dumps(step.args or {}, sort_keys=True))
            if (sig in tried_sigs and step.attempts > 0) or sig_counts.get(sig, 0) >= 2:
                err_dup = f"Aborted repeated identical action '{step.tool}' to avoid infinite loop."
                task_state.mark_failed(idx, err_dup)
                return self._finalize_task(
                    task_state,
                    {
                        "success": False,
                        "response": f"Stopped at step {idx + 1} ({step.description}): {err_dup}",
                        "steps": executed_steps,
                        "task_state": task_state.to_dict(),
                    },
                    plan_source=task_state.plan_source or "structured_plan",
                )
            tried_sigs.add(sig)
            sig_counts[sig] = sig_counts.get(sig, 0) + 1

            step.status = "running"
            step.attempts += 1
            self._save_live_checkpoint(task_state, status="in_progress")
            if on_status:
                on_status(f"Plan step {idx + 1}/{len(task_state.steps)}: {step.description}")

            res = self._llm_tool_executor(step.tool or "", step.args)
            executed_steps.append({
                "description": step.description,
                "tool": step.tool,
                "args": step.args,
                "result": res,
            })

            if isinstance(res, dict) and res.get("requires_confirmation"):
                task_state.mark_failed(idx, str(res.get("error") or "Confirmation required"))
                return self._finalize_task(
                    task_state,
                    {
                        "success": False,
                        "requires_confirmation": True,
                        "response": res.get("error") or f"Action '{step.tool}' requires user confirmation.",
                        "steps": executed_steps,
                        "task_state": task_state.to_dict(),
                    },
                    plan_source=task_state.plan_source or "structured_plan",
                )

            step_ok = not (isinstance(res, dict) and res.get("success") is False)
            ver_res: Optional[Dict[str, Any]] = None
            if step_ok and verify_each_step and step.verify_check:
                ver_res = self._llm_tool_executor("verify_action", {"check": step.verify_check})
                if isinstance(ver_res, dict) and ver_res.get("verified") is False:
                    step_ok = False

            if not step_ok:
                raw_shell_err = ""
                if isinstance(res, dict):
                    raw_shell_err = (res.get("stderr") or res.get("stdout") or "").strip()[:800]
                err_txt = (
                    (ver_res.get("message") if isinstance(ver_res, dict) else None)
                    or (res.get("error") if isinstance(res, dict) else None)
                    or raw_shell_err
                    or f"Step '{step.description}' failed."
                )
                task_state.mark_failed(idx, str(err_txt))
                self._save_live_checkpoint(task_state, status="in_progress")

                # Bounded adaptive recovery: ask LLM once for alternative recovery steps
                if replan_on_failure and replans_used == 0 and self.llm.available():
                    replans_used += 1
                    history = self.agent.memory.get_recent_messages(limit=8) if hasattr(self.agent, "memory") else None
                    tools_list = self._tools_for_provider(request=task_state.request, wa_state=wa_state, history=history)
                    allowed_names = {
                        getattr(fn, "_canonical_tool_name", None) or getattr(fn, "__name__", "")
                        for fn in tools_list
                    }
                    replan_prompt = build_replan_prompt(
                        task_state.request,
                        [{"description": s.get("description"), "tool": s.get("tool"), "ok": True} for s in executed_steps[:-1]],
                        {"index": idx + 1, "description": step.description, "tool": step.tool, "args": step.args, "error": str(err_txt)},
                        tools_list,
                        context=self.context,
                    )
                    replan_raw = self.llm.run_tool_agent_loop(
                        prompt=replan_prompt,
                        system_instruction=PLANNER_SYSTEM_PROMPT,
                        tools_list=[],
                        tool_executor=self._llm_tool_executor,
                        max_iterations=1,
                        timeout=self._llm_timeout(self.llm.provider),
                    )
                    adapted = (
                        parse_task_plan(str(replan_raw.get("response") or ""), task_state.request, allowed_tools=allowed_names, max_steps=max_steps)
                        if replan_raw and replan_raw.get("success") is not False
                        else {"structured": False, "steps": []}
                    )
                    if adapted.get("structured") and adapted.get("steps"):
                        tail_steps = []
                        base_idx = idx + 1
                        for off, spec in enumerate(adapted["steps"][: max(1, max_steps - len(task_state.steps[: idx + 1]))]):
                            cand_sig = (str(spec.get("tool") or ""), _json.dumps(spec.get("args") or {}, sort_keys=True))
                            # Skip already-tried action if it is first (no intervening state change) or hit repeat cap
                            if (cand_sig in tried_sigs and not tail_steps) or sig_counts.get(cand_sig, 0) >= 2:
                                continue
                            tail_steps.append(
                                TaskStep(
                                    index=base_idx + len(tail_steps),
                                    description=str(spec.get("description") or f"Recovery {off + 1}"),
                                    tool=str(spec.get("tool") or "").strip() or None,
                                    args=dict(spec.get("args") or {}),
                                    verify_check=spec.get("verify_check"),
                                )
                            )
                        if tail_steps:
                            task_state.steps = task_state.steps[: idx + 1] + tail_steps
                            task_state.plan_source = "adapted_plan"
                            idx += 1
                            task_state.current_index = idx
                            self._save_live_checkpoint(task_state, status="in_progress")
                            continue

                return self._finalize_task(
                    task_state,
                    {
                        "success": False,
                        "response": f"Stopped at step {idx + 1} ({step.description}): {err_txt}",
                        "steps": executed_steps,
                        "task_state": task_state.to_dict(),
                    },
                    plan_source=task_state.plan_source or "structured_plan",
                )

            task_state.mark_done(idx, res, verification=ver_res)
            idx += 1
            task_state.current_index = idx
            self._save_live_checkpoint(task_state, status="in_progress")
            if isinstance(res, dict):
                last_summary = str(res.get("message") or res.get("summary") or last_summary)

        done_msg = last_summary or f"Completed {len(task_state.steps)} planned steps for '{task_state.objective}'."
        return self._finalize_task(
            task_state,
            {
                "success": True,
                "response": done_msg,
                "steps": executed_steps,
                "task_state": task_state.to_dict(),
                "adapted": task_state.plan_source == "adapted_plan",
            },
            plan_source=task_state.plan_source or "structured_plan",
        )

    def resume_interrupted_task(
        self,
        task_id: Optional[str] = None,
        on_status: Optional[Callable[[str], None]] = None,
        *,
        verify_each_step: bool = True,
        replan_on_failure: bool = True,
    ) -> Dict[str, Any]:
        """Resumes the specified or most recent interrupted checkpointed task from SQLite."""
        from core.memory import MemoryStore

        reset_cancellation()
        mem = getattr(self.agent, "memory", None)
        if not isinstance(mem, MemoryStore):
            return {"success": False, "error": "Persistent MemoryStore unavailable for task resume.", "steps": []}

        row = mem.get_task_checkpoint(task_id) if task_id else None
        if row is None and task_id is None:
            interrupted = mem.get_interrupted_tasks(limit=1)
            row = interrupted[0] if interrupted else None
        if not row or not isinstance(row.get("state"), dict):
            return {"success": False, "error": "No interrupted checkpointed task found to resume.", "steps": []}

        restored = TaskState.from_dict(row["state"])
        restored.plan_source = restored.plan_source or "resumed_plan"
        res = self._execute_plan_state(
            restored,
            on_status=on_status,
            verify_each_step=verify_each_step,
            replan_on_failure=replan_on_failure,
        )
        res["resumed_from_task_id"] = restored.task_id
        return res

    def plan_and_execute_task(
        self,
        request: str,
        on_status: Optional[Callable[[str], None]] = None,
        *,
        verify_each_step: bool = True,
        max_steps: int = 8,
        replan_on_failure: bool = True,
    ) -> Dict[str, Any]:
        """
        Explicit structured TaskPlan decomposition -> checkpointed step execution ->
        per-step verification -> bounded adaptive re-planning recovery.
        """
        reset_cancellation()
        from core.app_routing import current_workspace
        self._workspace_request = (request, current_workspace())
        self._whatsapp_send_failure = None
        task_state = TaskState(request=request, objective=request, plan_source="llm_plan")
        self.current_task = task_state
        wa_state = getattr(self.agent, "whatsapp_state", None)

        amb = assess_request_ambiguity(request, self.context, wa_state)
        if amb:
            task_state.clarification_needed = True
            task_state.clarification_question = amb["question"]
            return self._finalize_task(
                task_state,
                {
                    "success": False,
                    "needs_clarification": True,
                    "clarification_reason": amb["reason"],
                    "response": amb["question"],
                    "steps": [],
                },
                plan_source="clarification_gate",
            )

        if not self.llm.available():
            return self.run_orchestrated_task(request, on_status=on_status)

        history = self.agent.memory.get_recent_messages(limit=10) if hasattr(self.agent, "memory") else None
        user_prefs = self.agent.memory.get_all_preferences() if hasattr(self.agent, "memory") else None
        tools_list = self._tools_for_provider(request=request, wa_state=wa_state, history=history)
        allowed_names = {
            getattr(fn, "_canonical_tool_name", None) or getattr(fn, "__name__", "")
            for fn in tools_list
        }
        plan_prompt = build_planning_prompt(request, tools_list, self.context)
        if on_status:
            on_status(f"Creating structured execution plan ({self.llm.provider})...")

        raw_plan = self.llm.run_tool_agent_loop(
            prompt=plan_prompt,
            system_instruction=PLANNER_SYSTEM_PROMPT,
            tools_list=[],
            tool_executor=self._llm_tool_executor,
            history=history,
            user_preferences=user_prefs,
            on_status=on_status,
            max_iterations=1,
            timeout=self._llm_timeout(self.llm.provider),
        )
        if not raw_plan or raw_plan.get("success") is False:
            return self.run_orchestrated_task(request, on_status=on_status)

        plan = parse_task_plan(
            str(raw_plan.get("response") or ""),
            request,
            allowed_tools=allowed_names,
            max_steps=max_steps,
        )
        if plan["needs_clarification"] and plan["clarification_question"]:
            task_state.clarification_needed = True
            task_state.clarification_question = plan["clarification_question"]
            return self._finalize_task(
                task_state,
                {
                    "success": False,
                    "needs_clarification": True,
                    "response": plan["clarification_question"],
                    "steps": [],
                },
                plan_source="llm_clarification",
            )

        if not plan["structured"] or not plan["steps"]:
            # Model didn't emit executable JSON plan; fall back to standard ReAct loop cleanly
            return self.run_orchestrated_task(request, on_status=on_status)

        task_state = TaskState.from_plan(
            request=request,
            objective=plan["objective"],
            steps_spec=plan["steps"],
            plan_source="structured_plan",
            context=self.context,
        )
        self._save_live_checkpoint(task_state, status="in_progress")
        return self._execute_plan_state(
            task_state,
            on_status=on_status,
            verify_each_step=verify_each_step,
            replan_on_failure=replan_on_failure,
            max_steps=max_steps,
        )

    def run_orchestrated_task(
        self,
        request: str,
        on_status: Optional[Callable[[str], None]] = None,
        *,
        image_paths: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Main orchestration entry point.
        Checks cancellation, resolves follow-ups, executes deterministic compound flows,
        detects genuine ambiguity before guessing, tracks structured ``TaskState``,
        or delegates to the multi-turn LLM agent loop with automatic provider failover.
        """
        from core.vision import multimodal_loop_context

        reset_cancellation()
        from core.app_routing import current_workspace, scoped_whatsapp_follow_up
        workspace = current_workspace()
        self._workspace_request = (request, workspace)
        whatsapp_follow_up = scoped_whatsapp_follow_up(request.strip().lower(), workspace)
        self._active_user_request = request
        self._whatsapp_send_failure = None
        task_state = TaskState(request=request, objective=request)
        self.current_task = task_state
        wa_state = getattr(self.agent, "whatsapp_state", None)
        if wa_state is not None:
            try:
                wa_state.record_user_instruction(request)
            except Exception:
                pass

        # 1. Check contextual follow-up
        bare_browser_reference = workspace.get("kind") == "browser" and bool(
            re.fullmatch(r"read\s+(?:it|that)[.!?]?", request.strip(), re.IGNORECASE)
        )
        follow_up_res = None if whatsapp_follow_up or bare_browser_reference else self.resolve_follow_up(request)
        if follow_up_res:
            return self._finalize_task(task_state, follow_up_res, plan_source="follow_up")

        # 2. Check compound filesystem task pattern
        fs_res = None if whatsapp_follow_up else self.execute_compound_filesystem_task(request, on_status=on_status)
        if fs_res:
            return self._finalize_task(task_state, fs_res, plan_source="compound_filesystem")

        # 3. Check compound browser task pattern
        browser_res = None if whatsapp_follow_up else self.execute_compound_browser_task(request, on_status=on_status)
        if browser_res:
            return self._finalize_task(task_state, browser_res, plan_source="compound_browser")

        # 3b. Ambiguity & prerequisite gate (clarify instead of guessing blindly)
        amb = assess_request_ambiguity(request, self.context, wa_state)
        if amb:
            task_state.clarification_needed = True
            task_state.clarification_question = amb["question"]
            return self._finalize_task(
                task_state,
                {
                    "success": False,
                    "needs_clarification": True,
                    "clarification_reason": amb["reason"],
                    "response": amb["question"],
                    "steps": [],
                },
                plan_source="clarification_gate",
            )

        history = self.agent.memory.get_recent_messages(limit=10) if hasattr(self.agent, "memory") else None
        user_prefs = self.agent.memory.get_all_preferences() if hasattr(self.agent, "memory") else None
        tools_list = self._tools_for_provider(request=request, wa_state=wa_state, history=history)
        system_instruction = f"{self.agent.system_prompt}\n\n{build_runtime_context()}"
        if workspace.get("process"):
            label = ("WhatsApp Desktop" if workspace["kind"] == "whatsapp"
                     else workspace.get("site") or workspace["process"])
            system_instruction += (f"\nForeground workspace: {label}. Resolve app-relative actions against this workspace. "
                                   "Change apps or websites only when the user names a different destination.")
        if wa_state is not None:
            try:
                wa_ctx = wa_state.to_prompt_context()
                if wa_ctx:
                    system_instruction = f"{system_instruction}\n\n{wa_ctx}"
            except Exception:
                pass

        # 3c. Controlled provider routing (opt-in; no silent switching)
        route = self.provider_router.select(
            request,
            image_paths=image_paths,
            history=history,
            context_size=len(system_instruction or ""),
            current_llm=self.llm,
        )
        # Preserve injected/mocked primary LLMs used by tests and runtime state.
        if route.provider == getattr(self.llm, "provider", None):
            route.llm = self.llm
            route.available = bool(getattr(self.llm, "available", lambda: False)())
        self.last_provider_route = route.to_dict()
        if route.llm is None:
            return self._finalize_task(
                task_state,
                {
                    "success": False,
                    "response": f"Provider routing failed: {route.reason}.",
                    "steps": [],
                    "provider_route": route.to_dict(),
                },
                plan_source="provider_routing",
            )
        previous_llm = self.llm
        self.llm = route.llm
        logger = __import__("logging").getLogger("TARS.Orchestrator")
        logger.info("Provider route selected: %s (%s)", route.provider, route.reason)

        # Pre-dispatch cost hard-cap (reserve budget before any provider call).
        try:
            from core.config_loader import get_llm_settings as _gls
            _llm_cfg = _gls()
            _routing_cfg = _llm_cfg.get("routing") if isinstance(_llm_cfg.get("routing"), dict) else {}
            _bedrock_cfg = _llm_cfg.get("bedrock") if isinstance(_llm_cfg.get("bedrock"), dict) else {}
            _max_tokens = int(_llm_cfg.get("max_output_tokens", 2048) or 2048)
            _per_task_cap = float(_routing_cfg.get("max_cost_per_task_usd", 0.0) or 0.0)
            _estimated = self.cost_guard.estimate_cost(
                provider=str(route.provider or ""),
                model=str(getattr(self.llm, "model", "") or ""),
                prompt=request,
                max_output_tokens=_max_tokens,
                input_price_per_1m=float(_bedrock_cfg.get("cost_per_1m_input_usd", 0.0) or 0.0),
                output_price_per_1m=float(_bedrock_cfg.get("cost_per_1m_output_usd", 0.0) or 0.0),
            )
            if route.provider == "bedrock" and _per_task_cap > 0 and _estimated > _per_task_cap:
                return self._finalize_task(
                    task_state,
                    {
                        "success": False,
                        "response": "Cost limit exceeded before dispatch.",
                        "steps": [],
                        "provider_route": route.to_dict(),
                        "estimated_cost_usd": _estimated,
                    },
                    plan_source="cost_guard",
                )
            _ok, _rid = self.cost_guard.reserve(_estimated)
            if not _ok:
                return self._finalize_task(
                    task_state,
                    {
                        "success": False,
                        "response": "Operational budget exhausted; request not dispatched.",
                        "steps": [],
                        "provider_route": route.to_dict(),
                    },
                    plan_source="cost_guard",
                )
            self._cost_reservation_id = _rid
        except Exception:
            self._cost_reservation_id = None
        self._last_llm_result = None

        try:
            # 4. Multi-turn LLM ReAct Tool-Calling Agent Loop with seamless provider failover

            primary_error_result: Optional[Dict[str, Any]] = None
            fb_result = None
            if self.llm.available():
                if on_status:
                    on_status(f"Formulating autonomous execution plan ({self.llm.provider})...")

                primary_supports_vision = bool(
                    callable(getattr(self.llm, "supports_vision", None)) and self.llm.supports_vision()
                )
                loop_kwargs: Dict[str, Any] = {
                    "prompt": request,
                    "system_instruction": system_instruction,
                    "tools_list": tools_list,
                    "tool_executor": self._llm_tool_executor,
                    "history": history,
                    "user_preferences": user_prefs,
                    "on_status": on_status,
                    "max_iterations": 10,
                    "timeout": self._llm_timeout(self.llm.provider),
                }
                if image_paths is not None:
                    loop_kwargs["image_paths"] = image_paths

            with multimodal_loop_context(primary_supports_vision):
                llm_result = self.llm.run_tool_agent_loop(**loop_kwargs)
            self._last_llm_result = llm_result

            if llm_result:
                # Return directly if succeeded, cancelled, or already executed tool side effects
                if llm_result.get("success") or llm_result.get("cancelled") or llm_result.get("steps"):
                    return self._finalize_task(
                        task_state,
                        self._honest_llm_result(llm_result, request),
                        plan_source=f"llm:{self.llm.provider}",
                    )
                primary_error_result = llm_result

            # Fail over across secondary configured providers only when zero tool side effects occurred
            for fallback in self._get_fallback_providers():
                if self.cost_guard.limit_usd > 0 and (self.cost_guard.spent() + self.cost_guard.reserved()) >= self.cost_guard.limit_usd:
                    break
                fb_supports_vision = bool(
                    callable(getattr(fallback, "supports_vision", None)) and fallback.supports_vision()
                )
                if image_paths and not fb_supports_vision:
                    continue
                if on_status:
                    on_status(f"Primary LLM unavailable; failing over to {fallback.provider}...")
                fb_tools = self._tools_for_provider(
                    provider_name=fallback.provider,
                    request=request,
                    wa_state=wa_state,
                    history=history,
                )

                fb_kwargs: Dict[str, Any] = {
                    "prompt": request,
                    "system_instruction": system_instruction,
                    "tools_list": fb_tools,
                    "tool_executor": self._llm_tool_executor,
                    "history": history,
                    "user_preferences": user_prefs,
                    "on_status": on_status,
                    "max_iterations": 10,
                    "timeout": self._llm_timeout(fallback.provider),
                }
                if image_paths is not None:
                    fb_kwargs["image_paths"] = image_paths

                with multimodal_loop_context(fb_supports_vision):
                    fb_result = fallback.run_tool_agent_loop(**fb_kwargs)
            if fb_result and (fb_result.get("success") or fb_result.get("cancelled") or fb_result.get("steps")):
                self._last_llm_result = fb_result
                return self._finalize_task(
                        task_state,
                        self._honest_llm_result(fb_result, request),
                        plan_source=f"fallback:{fallback.provider}",
                    )

                if primary_error_result:
                    return self._finalize_task(
                        task_state,
                        self._honest_llm_result(primary_error_result, request),
                        plan_source=f"llm_error:{self.llm.provider}",
                    )

        finally:
            self.llm = previous_llm
            rid = getattr(self, "_cost_reservation_id", None)
            if rid:
                try:
                    result = getattr(self, "_last_llm_result", None)
                    actual = 0.0
                    if isinstance(result, dict):
                        usage = result.get("usage") or {}
                        in_tok = int(usage.get("input_tokens", 0) or 0)
                        out_tok = int(usage.get("output_tokens", 0) or 0)
                        from core.config_loader import get_llm_settings as _gls
                        _cfg = _gls()
                        _b = _cfg.get("bedrock") if isinstance(_cfg.get("bedrock"), dict) else {}
                        actual = (
                            in_tok * float(_b.get("cost_per_1m_input_usd", 0.0) or 0.0)
                            + out_tok * float(_b.get("cost_per_1m_output_usd", 0.0) or 0.0)
                        ) / 1_000_000.0
                    self.cost_guard.reconcile(rid, actual)
                except Exception:
                    self.cost_guard.release(rid)
                self._cost_reservation_id = None

        # 5. Fallback: report why the model is offline, or ask for a clearer command
        reason = self.llm.unavailable_reason()
        if reason:
            fallback_msg = f"My language model is offline: {reason}."
        else:
            fallback_msg = f"Standing by. I received '{request}'. Specify an action or application."
        return self._finalize_task(
            task_state,
            {
                "success": False,
                "response": fallback_msg,
                "steps": [],
            },
            plan_source="offline_fallback",
        )
