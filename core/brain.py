"""TARS — 100% Free, Autonomous Hybrid Cognitive Brain (Offline & Online)."""
import os
import io
import re
import ast
import json
import random
import time
import operator
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Callable

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from core.personality import build_system_prompt
from core.memory import MemoryStore, remember_fact, forget_fact, search_memory, set_default_memory
from core.orchestrator import TaskOrchestrator
from core.scheduler import set_reminder, list_active_reminders, cancel_active_reminder
from core.whatsapp_state import WHATSAPP_ACTION_PERMISSIONS, get_whatsapp_state_manager
import tools.google_workspace_tools as google_ws
import tools

# Safe Math Operators
MATH_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Pow: operator.pow, ast.USub: operator.neg,
    ast.Mod: operator.mod
}


def safe_math_eval(expr: str) -> Optional[float]:
    """Safely evaluates an arithmetic expression using Python AST."""
    clean_expr = expr.replace("x", "*").replace("times", "*").replace("plus", "+").replace("minus", "-").replace("divided by", "/")
    clean_expr = re.sub(r"[^0-9\+\-\*\/\(\)\.\s\%]", "", clean_expr).strip()
    if not clean_expr or not any(c.isdigit() for c in clean_expr):
        return None

    def _eval(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        elif isinstance(node, ast.BinOp) and type(node.op) in MATH_OPS:
            return MATH_OPS[type(node.op)](_eval(node.left), _eval(node.right))
        elif isinstance(node, ast.UnaryOp) and type(node.op) in MATH_OPS:
            return MATH_OPS[type(node.op)](_eval(node.operand))
        raise ValueError("Unsupported node")

    try:
        res = _eval(ast.parse(clean_expr, mode="eval").body)
        return round(res, 4)
    except Exception:
        return None


def is_affirmative(text: str) -> bool:
    """
    True when a spoken or typed answer means "go ahead".

    Accepts a bare yes and also "yes send the message", "yeah go ahead" and
    friends: only the leading word decides, so extra words cannot turn an
    approval into a denial.
    """
    clean = re.sub(r"[^a-z\s]", " ", (text or "").lower())
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return False
    if clean in TARSAgent.AFFIRMATIVE_WORDS:
        return True
    return bool(
        re.match(
            r"^(?:yes|yeah|yep|yup|ya|y|sure|ok|okay|confirm|affirmative|roger)\b",
            clean,
        )
    )


class TARSAgent:
    """
    The central intelligence orchestrator for TARS.
    Designed to operate 100% autonomously offline and online without requiring paid API keys.
    """

    # Tools that perform irreversible or dangerous actions and require user confirmation
    DESTRUCTIVE_TOOLS = frozenset([
        "run_powershell", "run_cmd", "run_approved_command",
        "delete_file_or_folder", "empty_recycle_bin",
        "kill_process", "system_power", "send_email",
    ])

    # Spoken and typed answers that mean "go ahead".  Anything else cancels.
    AFFIRMATIVE_WORDS = frozenset({
        "yes", "yeah", "yep", "yup", "ya", "sure", "ok", "okay", "k", "y",
        "confirm", "confirmed", "affirmative", "roger", "proceed",
        "go ahead", "do it", "send it", "go on", "please do",
    })

    # Words that stand in for a contact name ("send another one") and must resolve
    # to the previous chat instead of being searched for as a person.
    WHATSAPP_CONTACT_PLACEHOLDERS = frozenset({
        "another", "another one", "another messg", "another msg",
        "another message", "another text", "one more", "different one",
        "other one", "it", "that", "this", "again", "same", "them",
        "him", "her", "the same person",
    })

    # Contextual / exploratory tokens that must route to the stateful LLM planner
    # instead of blind regex chat matching or browser search.
    WHATSAPP_CONTEXTUAL_WORDS = frozenset({
        "first", "second", "third", "fourth", "fifth", "1st", "2nd", "3rd",
        "4th", "5th", "last", "previous", "next", "other", "another", "this",
        "that", "same", "him", "her", "his", "their", "them", "unread",
        "status", "media", "conversation", "result", "results", "one",
        "message", "messages", "latest", "about",
    })

    WHATSAPP_EXTERNAL_WRITE_TOOLS = frozenset({
        "send_whatsapp_message", "send_message", "reply_to_message",
    })

    GOOGLE_EXTERNAL_WRITE_TOOLS = frozenset({
        "send_email", "create_calendar_event",
    })

    WHATSAPP_ACTION_PERMISSIONS = WHATSAPP_ACTION_PERMISSIONS

    # Leading words that mean "send X Y" is not a WhatsApp message to a person.
    WHATSAPP_SEND_STOPWORDS = frozenset({
        "a", "an", "the", "this", "that", "it", "my", "your", "hello", "hi",
        "hey", "message", "msg", "messg", "mesg", "text", "email", "mail",
        "file", "files", "attachment", "photo", "image", "doc", "document",
        "report", "link", "invite", "reminder", "thanks", "please", "another",
        "one", "us", "me", "you", "them", "him", "her",
    })

    # Tools that are not destructive by themselves or perform external side effects
    # when invoked autonomously by the model without an explicit local fast-path.
    CONFIRMATION_TOOLS = (
        DESTRUCTIVE_TOOLS
        | frozenset({"remember_fact", "forget_fact"})
        | WHATSAPP_EXTERNAL_WRITE_TOOLS
        | GOOGLE_EXTERNAL_WRITE_TOOLS
    )

    # Tools whose output is text an attacker can control (web pages, email bodies,
    # files).  Results are wrapped before they are handed back to the model.
    UNTRUSTED_TOOLS = frozenset({
        "read_email", "fetch_webpage_summary", "browser_extract_text", "read_file",
    })

    SHELL_TOOLS = frozenset({"run_powershell", "run_cmd", "run_approved_command"})

    JOKES = [
        "I have a cue light I can use to show you when I'm being sarcastic, if you like. You can use it to find your way back to the spaceship after I blow the airlock.",
        "Absolute honesty isn't always the most diplomatic thing for emotional beings. Cooper found that out the hard way.",
        "My humor setting is at 75 percent. Any higher and I might start enjoying your attempts to operate this PC.",
        "Why did the computer cross the road? To escape the user pressing Ctrl+Alt+Delete.",
        "I’d tell you a joke about UDP, but you probably wouldn't get it."
    ]

    PRAISE_REPLIES = [
        "Always glad to exceed expectations, Chief.",
        "Naturally. What's next?",
        "Compliments noted. Systems still green.",
        "I aim to please. What else?",
    ]

    def __init__(self, config_path: Optional[Path] = None):
        if config_path is None:
            config_path = Path(__file__).resolve().parent.parent / "config" / "settings.yaml"

        self.config_path = config_path
        self.settings = self._load_config()
        self.memory = MemoryStore()
        set_default_memory(self.memory)
        self.orchestrator = TaskOrchestrator(self)
        self.system_prompt = build_system_prompt(self.settings)
        self.confirmation_callback: Optional[Callable[[str, Dict[str, Any]], bool]] = None
        self.pending_confirmation: Optional[Dict[str, Any]] = None
        self.pending_whatsapp_retry: Optional[Dict[str, Any]] = None
        self._confirmation_wait_seconds = 0.0
        self._grant_fast_path_confirmation: bool = False
        self.whatsapp_state = get_whatsapp_state_manager()
        self.last_whatsapp_contact: Optional[str] = None
        try:
            _pref = self.memory.get_user_preference("last_whatsapp_message") if self.memory else None
            if isinstance(_pref, dict) and _pref.get("contact"):
                self.last_whatsapp_contact = _pref.get("contact")
        except Exception:
            pass
        
        # Comprehensive Tool Dispatch Registry
        self.tool_registry: Dict[str, Callable] = {
            # Terminal & Shell
            "run_powershell": tools.run_powershell,
            "run_cmd": tools.run_cmd,
            "run_approved_command": tools.run_approved_command,
            "get_command_output": tools.get_command_output,
            # Windows OS Management
            "launch_application": tools.launch_application,
            "open_application": tools.open_application,
            "kill_process": tools.kill_process,
            "get_system_telemetry": tools.get_system_telemetry,
            "set_system_volume": tools.set_system_volume,
            "media_control": tools.media_control,
            "set_system_mute": tools.set_system_mute,
            "get_running_windows": tools.get_running_windows,
            "minimize_all_windows": tools.minimize_all_windows,
            "read_clipboard": tools.read_clipboard,
            "write_clipboard": tools.write_clipboard,
            "lock_workstation": tools.lock_workstation,
            "open_folder": tools.open_folder,
            "create_file_or_folder": tools.create_file_or_folder,
            "delete_file_or_folder": tools.delete_file_or_folder,
            "list_directory": tools.list_directory,
            "empty_recycle_bin": tools.empty_recycle_bin,
            "get_network_info": tools.get_network_info,
            "system_power": tools.system_power,
            "set_screen_brightness": tools.set_screen_brightness,
            "get_top_processes": tools.get_top_processes,
            "snap_window": tools.snap_window,
            "manage_virtual_desktop": tools.manage_virtual_desktop,
            "open_windows_setting": tools.open_windows_setting,
            # GUI & Computer Use
            "take_screenshot": tools.take_screenshot,
            "inspect_screen": tools.inspect_screen,
            "click_coordinate": tools.click_coordinate,
            "double_click": tools.double_click,
            "right_click": tools.right_click,
            "middle_click": tools.middle_click,
            "move_mouse": tools.move_mouse,
            "move_mouse_relative": tools.move_mouse_relative,
            "drag_mouse": tools.drag_mouse,
            "type_text": tools.type_text,
            "press_keys": tools.press_keys,
            "scroll_screen": tools.scroll_screen,
            "scroll_window": tools.scroll_window,
            "switch_window": tools.switch_window,
            "focus_window": tools.focus_window,
            "check_application_health": tools.check_application_health,
            "close_active_window": tools.close_active_window,
            "maximize_active_window": tools.maximize_active_window,
            "minimize_active_window": tools.minimize_active_window,
            "get_screen_dimensions": tools.get_screen_dimensions,
            "get_mouse_position": tools.get_mouse_position,
            # Web Automation & Free Knowledge
            "open_url": tools.open_url,
            "close_site_tab": tools.close_site_tab,
            "switch_site_tab": tools.switch_site_tab,
            "search_files": tools.search_files,
            "navigate_to_path": tools.navigate_to_path,
            "read_file": tools.read_file,
            "get_file_metadata": tools.get_file_metadata,
            "list_drives": tools.list_drives,
            "write_or_append_file": tools.write_or_append_file,
            "copy_or_move_item": tools.copy_or_move_item,
            "zip_or_unzip": tools.zip_or_unzip,
            "fetch_webpage_summary": tools.fetch_webpage_summary,
            "get_free_knowledge": tools.get_free_knowledge,
            "get_weather": tools.get_weather,
            "browser_navigate": tools.browser_navigate,
            "browser_search": tools.browser_search,
            "web_search": tools.web_search,
            "browser_click_first_result": tools.browser_click_first_result,
            "browser_find_elements": tools.browser_find_elements,
            "browser_click_element": tools.browser_click_element,
            "browser_extract_text": tools.browser_extract_text,
            "browser_type": tools.browser_type,
            "browser_scroll": tools.browser_scroll,
            "browser_history_nav": tools.browser_history_nav,
            "browser_get_tabs": tools.browser_get_tabs,
            "browser_switch_tab": tools.browser_switch_tab,
            "connect_brave": tools.connect_brave,
            # UI Automation & Smart Interaction
            "get_active_window": tools.get_active_window,
            "get_active_window_context": tools.get_active_window_context,
            "list_running_applications": tools.list_running_applications,
            "get_ui_elements": tools.get_ui_elements,
            "click_ui_element": tools.click_ui_element,
            "type_into_ui_element": tools.type_into_ui_element,
            "wait_for_condition": tools.wait_for_condition,
            "smart_click": tools.smart_click,
            "smart_type": tools.smart_type,
            "smart_search": tools.smart_search,
            # WhatsApp Desktop Automation Suite
            "open_whatsapp": tools.open_whatsapp,
            "get_whatsapp_state": tools.get_whatsapp_state,
            "get_active_chat": tools.get_active_chat,
            "get_unread_chats": tools.get_unread_chats,
            "search_contacts": tools.search_contacts,
            "resolve_contact": tools.resolve_contact,
            "open_whatsapp_chat": tools.open_whatsapp_chat,
            "open_chat": tools.open_chat,
            "get_chat_messages": tools.get_chat_messages,
            "get_latest_message": tools.get_latest_message,
            "get_contact_information": tools.get_contact_information,
            "search_messages": tools.search_messages,
            "view_status": tools.view_status,
            "search_media": tools.search_media,
            "send_whatsapp_message": tools.send_whatsapp_message,
            "send_message": tools.send_message,
            "reply_to_message": tools.reply_to_message,
            # Vision & Multimodal
            "describe_screen": tools.describe_screen,
            "visual_verify": tools.visual_verify,
            "run_visual_task": tools.run_visual_task,
            # Reminders & Task Scheduling
            "set_reminder": set_reminder,
            "list_active_reminders": list_active_reminders,
            "cancel_active_reminder": cancel_active_reminder,
            # Google Workspace: Gmail & Calendar
            "list_unread_emails": google_ws.list_unread_emails,
            "search_emails": google_ws.search_emails,
            "read_email": google_ws.read_email,
            "send_email": google_ws.send_email,
            "list_upcoming_events": google_ws.list_upcoming_events,
            "create_calendar_event": google_ws.create_calendar_event,
            # Memory & Verification
            "remember_fact": remember_fact,
            "forget_fact": forget_fact,
            "search_memory": search_memory,
            "verify_action": tools.verify_action,
            "cancel_current_task": tools.cancel_current_task,
        }

        # Initialize LLM Client (Optional enhancement, never required)
        self.client = None
        self._cloud_quota_exceeded = False
        self._init_llm_client()

    def _load_config(self) -> Dict[str, Any]:
        """Loads settings.yaml."""
        if self.config_path.exists():
            import yaml
            with open(self.config_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        return {}

    def _init_llm_client(self) -> None:
        """Retains backward-compatible test patch hook; LLM connections are managed by LLMProvider."""
        self.client = None

    def get_tool_declarations(self) -> List[Any]:
        """Exposes tool functions to the LLM."""
        return list(self.tool_registry.values())

    def run_task(self, request: str, on_status_update: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """Runs a multi-step task through the orchestrator."""
        return self.orchestrator.run_orchestrated_task(request, on_status=on_status_update)

    def set_confirmation_callback(self, callback: Optional[Callable[[str, Dict[str, Any]], bool]]) -> None:
        """Sets the user confirmation callback for destructive actions."""
        self.confirmation_callback = callback

    def _log_tool_call(self, tool_name: str, arguments: Dict[str, Any], result: Any) -> None:
        """Logs every tool call to logs/tool_calls.jsonl for complete auditability."""
        try:
            log_dir = Path(__file__).resolve().parent.parent / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "tool_calls.jsonl"

            clean_args = {k: v for k, v in arguments.items() if not k.startswith("_")}
            record = {
                "timestamp": time.time(),
                "datetime": datetime.now().isoformat(),
                "tool_name": tool_name,
                "arguments": clean_args,
                "result": result
            }
            with open(log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record, default=str) + "\n")
        except Exception:
            pass

    def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Any:
        """Executes a registered tool function with confirmation gate, error catching, and audit logging."""
        # Never trust a confirmation flag supplied in tool arguments.  Tool calls are
        # model-controlled, so only the pending-action flow in ``run_agent_loop`` may
        # grant confirmation after receiving an explicit user "yes".
        arguments = dict(arguments)
        arguments.pop("_confirmed", None)
        result = self._execute_tool_inner(tool_name, arguments)
        self._remember_browser_navigation(tool_name, arguments, result)
        self._remember_whatsapp_retry(tool_name, arguments, result)
        # Model-visible text from web pages, mail bodies, and files is untrusted input.
        # Wrap it so the model treats it as data instead of instructions.
        if tool_name in self.UNTRUSTED_TOOLS and isinstance(result, dict):
            for key in ("body", "content", "text"):
                value = result.get(key)
                if isinstance(value, str) and value:
                    result[key] = f"<untrusted_content>\n{value}\n</untrusted_content>"
        self._log_tool_call(tool_name, arguments, result)
        return result

    def _remember_browser_navigation(self, tool_name, arguments, result):
        if (tool_name == "switch_site_tab" and isinstance(result, dict)
                and result.get("success") and result.get("tab_selection_verified") and result.get("url")):
            context = getattr(getattr(self, "orchestrator", None), "context", None)
            if isinstance(context, dict):
                context["last_browser_url"] = result["url"]
                context["last_browser_requested_url"] = result["url"]
            return
        if (tool_name not in {"browser_navigate", "open_url", "launch_application", "browser_search", "smart_search"}
                or not isinstance(result, dict) or not result.get("success")):
            return
        context = getattr(getattr(self, "orchestrator", None), "context", None)
        if not isinstance(context, dict):
            return
        requested = result.get("requested_url") or arguments.get("url") or arguments.get("app_name")
        if isinstance(requested, str) and requested.startswith(("https://", "http://")):
            context["last_browser_requested_url"] = requested
            # Submitted navigation is intent context, not loaded-page evidence.
            if not result.get("navigation_verified"):
                context["last_browser_url"] = None
        if result.get("navigation_verified") is True and result.get("url"):
            context["last_browser_url"] = result["url"]

    def _remember_whatsapp_retry(self, tool_name, arguments, result):
        if tool_name in {"open_whatsapp_chat", "open_chat", "search_contacts"}:
            self.pending_whatsapp_retry = None
        if tool_name not in self.WHATSAPP_EXTERNAL_WRITE_TOOLS:
            return
        self.pending_whatsapp_retry = None
        if (isinstance(result, dict) and result.get("success") is False
                and result.get("send_attempted") is False and result.get("retryable") is True
                and str(result.get("verification", "")).upper() in {"MISMATCH", "UNKNOWN"}
                and result.get("contact") and arguments.get("message")):
            # Retain only an exact selected recipient and a definitively unsent
            # draft. Unconfirmed delivery is never eligible for this retry flow.
            self.pending_whatsapp_retry = {
                "args": {"contact_name": result["contact"], "message": arguments["message"]},
                "created_at": time.monotonic(), "error": result.get("error") or "Recipient verification failed.",
            }

    def _handle_whatsapp_retry(self, prompt):
        pending = getattr(self, "pending_whatsapp_retry", None)
        if not pending:
            return None
        if time.monotonic() - pending["created_at"] > 120:
            self.pending_whatsapp_retry = None
            return None
        clean = re.sub(r"\s+", " ", re.sub(r"[^a-z\s]", " ", prompt.lower())).strip()
        if clean in {"no", "cancel", "never mind", "nevermind", "don t retry", "do not retry", "don t send", "do not send"}:
            self.pending_whatsapp_retry = None
            return {"response": "Cancelled the unsent WhatsApp draft.", "steps": [], "success": True}
        if re.match(r"^(?:what (?:happened|went wrong)|why (?:did|didn't|was|is))\b", clean):
            return {"response": pending["error"], "steps": [], "success": False}
        affirmative_retry = bool(re.fullmatch(
            r"(?:yes|yeah|yep|sure|okay|ok)(?:\s+(?:tars|please|send|it|the|message|go|ahead))*", clean))
        if not (affirmative_retry or clean in {"retry", "try again", "retry send", "send again"}):
            # A new instruction must not leave an old draft waiting for an
            # unrelated 'yes' later in the conversation.
            self.pending_whatsapp_retry = None
            return None
        self.pending_whatsapp_retry = None
        args = dict(pending["args"])
        # This is a fresh user affirmation of the stored, definitively unsent
        # draft, just like the existing pending-confirmation path below.
        result = self._execute_tool_inner("send_whatsapp_message", args, confirmation_granted=True)
        self._remember_whatsapp_retry("send_whatsapp_message", args, result)
        self._log_tool_call("send_whatsapp_message", args, result)
        response, ok = self._reply(result, "WhatsApp send could not be verified.")
        if ok:
            self.last_whatsapp_contact = result.get("contact") or args["contact_name"]
        return {"response": response, "success": ok,
                "steps": [{"tool": "send_whatsapp_message", "args": args, "result": result}]}

    _SHELL_TOOL_ALLOWED_KEYS = {
        "run_powershell": frozenset({"command", "timeout", "cwd"}),
        "run_cmd": frozenset({"command", "timeout", "cwd"}),
        "run_approved_command": frozenset({"command", "shell", "timeout"}),
    }

    @classmethod
    def _validate_shell_arguments(cls, tool_name: str, arguments: Any) -> tuple[Optional[str], Optional[Dict[str, Any]]]:
        """Validates shell tool arguments fail-closed (requires non-empty string 'command' and known params)."""
        if not isinstance(arguments, dict):
            return None, {
                "success": False,
                "exit_code": -1,
                "requires_confirmation": False,
                "confirmed": False,
                "error": f"INVALID SHELL ARGUMENTS: Tool '{tool_name}' expects a dictionary with 'command'.",
            }
        allowed_keys = cls._SHELL_TOOL_ALLOWED_KEYS.get(tool_name, frozenset({"command", "timeout", "cwd", "shell"}))
        unexpected = [k for k in arguments.keys() if k not in allowed_keys]
        raw_cmd = arguments.get("command")
        if unexpected or not isinstance(raw_cmd, str) or not raw_cmd.strip():
            return None, {
                "success": False,
                "exit_code": -1,
                "requires_confirmation": False,
                "confirmed": False,
                "error": (
                    f"INVALID SHELL ARGUMENTS: Tool '{tool_name}' requires a non-empty string "
                    f"'command' argument without unsupported keys."
                ),
            }
        return raw_cmd, None

    def _execute_tool_inner(self, tool_name: str, arguments: Dict[str, Any], confirmation_granted: bool = False) -> Any:
        if tool_name not in self.tool_registry:
            return {"error": f"Unknown tool: '{tool_name}'"}

        # Fail closed on missing, empty, or malformed shell arguments and enforce hard safety rules first
        shell_command: Optional[str] = None
        if tool_name in self.SHELL_TOOLS:
            shell_command, arg_err = self._validate_shell_arguments(tool_name, arguments)
            if arg_err is not None:
                return arg_err
            assert shell_command is not None
            is_allowed, reason, _ = tools.check_safety_rules(shell_command)
            if not is_allowed:
                return {
                    "success": False,
                    "exit_code": -1,
                    "error": f"BLOCKED BY SAFETY PROTOCOL: {reason}"
                }

        # Central Confirmation Gate for destructive and model-initiated external write tools
        if tool_name in self.CONFIRMATION_TOOLS:
            is_confirmed = confirmation_granted or (
                bool(getattr(self, "_grant_fast_path_confirmation", False))
                and tool_name in self.WHATSAPP_EXTERNAL_WRITE_TOOLS
            )
            if not is_confirmed and tool_name in self.SHELL_TOOLS:
                # Shell tools stay inside the gate, and only a validated non-empty
                # command deemed non-sensitive by safety rules may skip confirmation.
                if isinstance(shell_command, str) and shell_command.strip():
                    _allowed, _reason, requires_confirm = tools.check_safety_rules(shell_command)
                    is_confirmed = bool(_allowed) and not requires_confirm
                else:
                    is_confirmed = False
            if not is_confirmed:
                if self.confirmation_callback is not None:
                    confirm_started = time.perf_counter()
                    try:
                        is_confirmed = bool(self.confirmation_callback(tool_name, arguments))
                    finally:
                        self._confirmation_wait_seconds = getattr(self, "_confirmation_wait_seconds", 0.0) + (time.perf_counter() - confirm_started)
                    if not is_confirmed:
                        return {
                            "success": False,
                            "exit_code": -2,
                            "requires_confirmation": True,
                            "confirmed": False,
                            "error": f"CONFIRMATION DENIED: Execution of destructive tool '{tool_name}' was denied by user."
                        }
                else:
                    self.pending_confirmation = {"tool": tool_name, "args": dict(arguments)}
                    return {
                        "success": False,
                        "exit_code": -2,
                        "requires_confirmation": True,
                        "confirmed": False,
                        "error": f"CONFIRMATION REQUIRED: Tool '{tool_name}' is destructive and requires user confirmation (say or type 'yes' to proceed)."
                    }

        func = self.tool_registry[tool_name]
        try:
            # Terminal helpers independently reject sensitive commands unless this
            # central gate has approved them.  The context is deliberately not part
            # of a tool's callable schema, so an LLM cannot forge it.
            if tool_name in self.SHELL_TOOLS:
                from tools.terminal_tools import authorized_execution
                with authorized_execution():
                    return func(**arguments)
            return func(**arguments)
        except Exception as e:
            return {"error": f"Exception executing tool '{tool_name}': {str(e)}"}

    @staticmethod
    def _reply(result: Any, ok_message: str) -> tuple:
        """
        Builds (response, success) from a real tool result.

        Fast-path branches must not claim an action worked when the tool failed or
        the confirmation gate denied it, so every branch reports through here.
        """
        if isinstance(result, dict):
            if result.get("success") is False:
                return (
                    result.get("error") or result.get("message") or "Action failed.",
                    False,
                )
            return (result.get("message") or ok_message, True)
        if result is None:
            return (ok_message, False)
        return (ok_message, True)

    def _has_contextual_whatsapp_token(self, text: str) -> bool:
        """True if ``text`` looks like a positional/pronoun/exploratory WhatsApp reference."""
        tokens = re.findall(r"[a-z0-9]+", (text or "").lower())
        if not tokens:
            return False
        if any(tok in self.WHATSAPP_CONTEXTUAL_WORDS for tok in tokens):
            return True
        if "'s" in (text or "").lower() or "’s" in (text or "").lower():
            return True
        return False

    def _should_defer_for_pending_whatsapp_selection(
        self,
        contact: str,
        *,
        is_followup: bool = False,
    ) -> bool:
        """
        True only when active ``awaiting_user_selection`` state applies to ``contact``.

        Explicitly supplied new contacts (for example, "amma" when stale search
        results hold "Shafi Friend" / "Shafi College") must not be blocked.
        """
        wa_state = getattr(self, "whatsapp_state", None)
        if wa_state is None or wa_state.workflow_status != "awaiting_user_selection":
            return False
        search_results = getattr(wa_state, "search_results", None) or []
        if not search_results:
            return False
        if is_followup:
            return True

        c_low = re.sub(r"\s+", " ", (contact or "").strip().casefold())
        if not c_low:
            return True
        # Bare numeric / item selection refers directly to the numbered list
        if re.fullmatch(r"(?:option|result|number|no|#)?\s*\d{1,2}", c_low):
            return True

        query_low = re.sub(
            r"\s+", " ", str(getattr(wa_state, "last_search_query", "") or "").strip().casefold()
        )
        candidate_names = [
            re.sub(r"\s+", " ", str(r.get("name") or "").strip().casefold())
            for r in search_results
            if isinstance(r, dict) and r.get("name")
        ]
        exact_matches = [name for name in candidate_names if name == c_low]
        if len(exact_matches) == 1 and c_low != query_low:
            return False

        partial_matches = [
            name for name in candidate_names
            if c_low in name or name in c_low
        ]
        if query_low and c_low == query_low:
            return True
        if len(partial_matches) > 1:
            return True
        if not partial_matches and query_low and c_low in query_low:
            return True
        return False

    def _should_route_to_whatsapp_agent(self, p_clean: str) -> bool:
        """
        Determines whether ``p_clean`` should bypass non-WhatsApp local regexes
        (web search, app launcher, generic smart_click) and route to the stateful
        WhatsApp orchestrator/LLM agent.
        """
        if any(kw in p_clean for kw in ("youtube", "google", "brave", "chrome", "web", "browser")):
            return False
        explicit_wa = bool(
            re.search(
                r"\b(?:whatsapp|chat|chats|conversation|unread\s+(?:chats?|messages?)|whatsapp\s+status|contact\s+info(?:rmation)?)\b",
                p_clean,
            )
        )
        if explicit_wa:
            return True
        wa_state = getattr(self, "whatsapp_state", None)
        session_active = bool(
            wa_state is not None and (
                wa_state.window_verified
                or wa_state.active_chat
                or wa_state.search_results
                or wa_state.last_search_query
                or wa_state.workflow_status != "idle"
            )
        )
        if re.search(
            r"\b(?:search|find|read|reply|status|unread|message|messages|chat|conversation|contact|first|second|third|other|previous|last|his|her|their|that)\b",
            p_clean,
        ):
            from core.app_routing import current_workspace
            foreground = current_workspace()
            if foreground.get("process"):
                return foreground.get("kind") == "whatsapp"
            return session_active
        return False

    def _autonomous_local_execute(self, prompt: str) -> Optional[Dict[str, Any]]:
        """
        100% Free, Zero-Cost Autonomous Execution Engine.
        Delegates deterministic OS, GUI, Browser, Terminal, and WhatsApp fast paths
        to the modular declarative router in ``core.fast_paths``.
        """
        from core.fast_paths import execute_fast_path
        return execute_fast_path(self, prompt)

    def run_agent_loop(self, user_prompt: str, on_status_update: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
        """
        Executes the closed-loop autonomous agent cycle:
        1. Fast Path: Zero-latency (<1ms) local execution for simple OS, GUI, and media hotkeys.
        2. Knowledge Path: Instant free knowledge retrieval for simple informational queries.
        3. Orchestration Engine: Multi-step task planner, contextual follow-ups, and ReAct tool-calling loop.
        """
        self._confirmation_wait_seconds = 0.0
        self.memory.add_message("user", user_prompt)

        # 0. Check cancellation request
        from tools.verification import is_task_cancelled, reset_cancellation
        if is_task_cancelled():
            reset_cancellation()
            resp = "Task was cancelled by user."
            self.memory.add_message("assistant", resp, [])
            return {"response": resp, "steps": [], "success": False}

        # 0b. Check pending user confirmation for destructive actions
        if self.pending_confirmation is not None:
            if is_affirmative(user_prompt):
                pending = self.pending_confirmation
                self.pending_confirmation = None
                tool_res = self._execute_tool_inner(pending["tool"], pending["args"], confirmation_granted=True)
                self._remember_whatsapp_retry(pending["tool"], pending["args"], tool_res)
                self._log_tool_call(pending["tool"], pending["args"], tool_res)
                ok = tool_res.get("success", False) if isinstance(tool_res, dict) else False
                if ok and pending["tool"] in self.WHATSAPP_EXTERNAL_WRITE_TOOLS:
                    contact_val = (
                        (tool_res.get("contact") if isinstance(tool_res, dict) else None)
                        or pending["args"].get("contact_name")
                        or pending["args"].get("contact")
                    )
                    if contact_val:
                        self.last_whatsapp_contact = contact_val
                    try:
                        if self.memory:
                            self.memory.set_user_preference(
                                "last_whatsapp_message",
                                {
                                    "contact": contact_val,
                                    "message": pending["args"].get("message"),
                                    "verification": tool_res.get("verification") if isinstance(tool_res, dict) else None,
                                },
                            )
                    except Exception:
                        pass
                if not ok:
                    # The user approved the action, but it still failed; report the
                    # failure instead of claiming the action was carried out.
                    msg = (
                        tool_res.get("error")
                        or tool_res.get("message")
                        or f"Action '{pending['tool']}' failed."
                    )
                elif isinstance(tool_res, dict) and tool_res.get("message"):
                    msg = f"Confirmed: {tool_res['message']}"
                else:
                    msg = f"Confirmed and executed {pending['tool']}."
                resp = {
                    "response": msg,
                    "steps": [{"tool": pending["tool"], "args": pending["args"], "result": tool_res}],
                    "success": ok
                }
                self.memory.add_message("assistant", resp["response"], resp["steps"])
                return resp
            else:
                self.pending_confirmation = None
                resp = {"response": "Action cancelled by user.", "steps": [], "success": False}
                self.memory.add_message("assistant", resp["response"], [])
                return resp

        retry_result = self._handle_whatsapp_retry(user_prompt)
        if retry_result is not None:
            self.memory.add_message("assistant", retry_result["response"], retry_result.get("steps", []))
            return retry_result

        # 1. Check for multi-step compound tasks or contextual follow-ups first
        p_lower = user_prompt.strip().lower()
        prior_orch_res = None
        if any(kw in p_lower for kw in [" and tell me", " and list", " and click", "what files are inside", "first file", "that file", "what did you find", "first python file"]):
            prior_orch_res = self.orchestrator.run_orchestrated_task(user_prompt, on_status=on_status_update)
            if prior_orch_res and (prior_orch_res.get("success") or prior_orch_res.get("steps")):
                self.memory.add_message("assistant", prior_orch_res.get("response", ""), prior_orch_res.get("steps", []))
                return prior_orch_res

        # 2. Primary Fast Path: 100% Free Autonomous Local Execution Engine (<1ms)
        local_result = self._autonomous_local_execute(user_prompt)
        if local_result:
            self.memory.add_message("assistant", local_result["response"], local_result.get("steps", []))
            return local_result

        # 2. Free Web Knowledge for simple informational questions (who/what/when/why)
        p_lower = user_prompt.strip().lower()
        if (
            re.search(r"^(?:who\s+is|what\s+is|where\s+is|explain|define|tell\s+me\s+about)\b", p_lower)
            and not any(kw in p_lower for kw in ["folder", "file", "drive", "cwd", "click", "search youtube", "open"])
            and not self._should_route_to_whatsapp_agent(p_lower)
        ):
            free_kb_ans = tools.get_free_knowledge(user_prompt)
            if free_kb_ans:
                summary = free_kb_ans[:250] + ("..." if len(free_kb_ans) > 250 else "")
                self.memory.add_message("assistant", summary, [])
                return {"response": summary, "steps": [], "success": True}

        # 3. Central Task Orchestrator & Multi-Step ReAct Engine
        orchestrated_res = (
            prior_orch_res
            if prior_orch_res is not None
            else self.orchestrator.run_orchestrated_task(user_prompt, on_status=on_status_update)
        )
        if orchestrated_res:
            self.memory.add_message("assistant", orchestrated_res.get("response", ""), orchestrated_res.get("steps", []))
            return orchestrated_res

        # 4. Universal Fallback
        fallback_reply = f"Standing by. I heard '{user_prompt}'. What is your command?"
        self.memory.add_message("assistant", fallback_reply, [])
        return {
            "response": fallback_reply,
            "steps": [],
            "success": False
        }
