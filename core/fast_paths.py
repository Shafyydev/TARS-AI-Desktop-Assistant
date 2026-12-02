"""
Data-driven fast-path command router for TARS (<1 ms offline dispatch).

Extracts deterministic OS, GUI, hotkey, media, memory, timer, filesystem,
and unambiguous WhatsApp shortcuts out of ``core/brain.py`` without altering
priority order, safety gates, or return payload contracts.
"""
from __future__ import annotations

import random
import re
import time
from urllib.parse import urlsplit
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import tools
from core import app_routing


def normalize_fast_path_prompt(prompt: str) -> str:
    """Strips conversational filler and punctuation while preserving imperative meaning."""
    p = (prompt or "").strip().lower()
    p = re.sub(r"[,]", " ", p)
    p = re.sub(r"\s+", " ", p).strip()
    p_clean = re.sub(
        r"^(?:can you|could you|please|would you|tars|hey tars|yo tars|ok tars|okay tars)\s+",
        "",
        p,
    ).strip("?!.,; ")
    p_clean = re.sub(r"\s+(?:tars|please)$", "", p_clean).strip("?!.,; ")

    for filler in (
        "ok now the task is", "okay now the task is", "now the task is", "the task is",
        "ok now", "okay now", "so now", "hey tars", "yo tars", "ok tars", "okay tars",
        "could you", "can you", "would you", "please",
    ):
        while p_clean.startswith(filler + " "):
            p_clean = p_clean[len(filler):].strip()
    return p_clean.strip("?!.,; ")


def exec_tool_step(
    agent: Any,
    tool_name: str,
    args: Dict[str, Any],
    fallback_ok_msg: str,
    *,
    extra_step_args: Optional[Dict[str, Any]] = None,
    use_res_message_first: bool = False,
) -> Dict[str, Any]:
    """Executes one tool via ``agent.execute_tool`` and builds a standard step response."""
    res = agent.execute_tool(tool_name, args)
    step_args = extra_step_args if extra_step_args is not None else args
    candidate = fallback_ok_msg
    if use_res_message_first and isinstance(res, dict):
        candidate = res.get("message") or fallback_ok_msg
    msg, ok = agent._reply(res, candidate)
    return {
        "response": msg,
        "steps": [{"tool": tool_name, "args": step_args, "result": res}],
        "success": ok,
    }


def _run_dispatch_table(
    agent: Any,
    p_clean: str,
    entries: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...],
) -> Optional[Dict[str, Any]]:
    for pat, tool_name, args, ok_msg in entries:
        if pat.search(p_clean):
            return exec_tool_step(agent, tool_name, dict(args), ok_msg)
    return None


def _strip_trailing_enter(text: str) -> Tuple[str, bool]:
    for sfx in (" and enter", " and hit enter", " and press enter"):
        if text.endswith(sfx):
            return text[: -len(sfx)].strip(), True
    return text, False


# Pre-compiled declarative dispatch tables (preserving exact original precedence)
_LEAD = r"^(?:(?:hey|hi|hello|yo|ok|okay|please|can\s+you|could\s+you|tars)\s+)*"
_TAIL = r"(?:\s+(?:now|right\s+now|please|tars))?[!?.]*$"

_SMALL_TALK_STATIC: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(rf"{_LEAD}(?:where\s+are\s+you(?:\s+located)?|where\s+do\s+you\s+live){_TAIL}"),
        "I am right here in your system memory, monitoring your hardware and ready for your command.",
    ),
    (
        re.compile(rf"{_LEAD}(?:who\s+are\s+you|what\s+is\s+your\s+name|who\s+made\s+you){_TAIL}"),
        "I am TARS, Tactical Autonomous Robotic System. Honesty 90%, humor 75%.",
    ),
    (
        re.compile(rf"{_LEAD}(?:stop\s+talking|be\s+quiet|shut\s+up|silence|shh|pause\s+talking|quiet|stop)(?:\s+tars)?[!?.]*$"),
        "Standing by.",
    ),
    (
        re.compile(rf"{_LEAD}(?:are\s+you\s+(?:there|listening|online)|(?:can\s+you\s+)?hear\s+me|ping)(?:\s+(?:now|tars))?[!?.]*$"),
        "Loud and clear. Standing by.",
    ),
    (
        re.compile(r"^(?:hello|hi|hey|what's up|how are you|good morning|good evening|good afternoon)$"),
        "TARS online. Ready for orders.",
    ),
    (
        re.compile(r"^(?:good\s+night|bye|goodbye|see\s+you|that's\s+all|nothing\s+else|no\s+thanks)[!.]*$"),
        "Standing by. Say the word when you need me.",
    ),
    (
        re.compile(r"^(?:what\s+can\s+you\s+do|what\s+are\s+your\s+(?:capabilities|features)|help|capabilities|features)$"),
        "I control your entire PC: mouse clicks, keyboard typing, browser navigation, volume, window management, terminal commands, and system hardware.",
    ),
)

_NEW_TAB_COMMAND = re.compile(r"^(?:(?:open|create)\s+(?:a\s+)?(?:new\s+)?|new\s+)(?:tab|tap)$")


_TAB_AND_MOUSE_TABLE: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...] = (
    # Browser tabs
    (re.compile(r"^(?:close|shut|exit)\s+(?:this\s+|the\s+)?(?:tab|tap)$"), "press_keys", {"keys": ["ctrl", "w"]}, "Closed tab."),
    (re.compile(r"^(?:next|switch|cycle)\s+(?:tab|tap)$"), "press_keys", {"keys": ["ctrl", "tab"]}, "Switched to next tab."),
    (re.compile(r"^(?:prev|previous|last|back)\s+(?:tab|tap)$"), "press_keys", {"keys": ["ctrl", "shift", "tab"]}, "Switched to previous tab."),
    (re.compile(r"^(?:reopen|restore|undo)\s+(?:tab|tap)$"), "press_keys", {"keys": ["ctrl", "shift", "t"]}, "Restored tab."),
    # Mouse click shortcuts
    (re.compile(r"^(?:double|2x)\s*click$"), "double_click", {}, "Double clicked."),
    (re.compile(r"^(?:right\s*click|context\s+menu)$"), "right_click", {}, "Right clicked."),
    (re.compile(r"^(?:middle\s*click|scroll\s+click)$"), "middle_click", {}, "Middle clicked."),
)

_SCROLL_TABLE: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...] = (
    (re.compile(r"^(?:scroll\s+(?:to\s+)?(?:bottom|end)|bottom\s+of\s+page)$"), "press_keys", {"keys": ["end"]}, "Jumped to page bottom."),
    (re.compile(r"^(?:scroll\s+(?:to\s+)?(?:top|home)|top\s+of\s+page)$"), "press_keys", {"keys": ["home"]}, "Jumped to page top."),
    (re.compile(r"^(?:scroll\s+down|page\s+down|down\s+a\s+bit|scroll\s+lower)$"), "scroll_screen", {"amount": -650}, "Scrolled down."),
    (re.compile(r"^(?:scroll\s+up|page\s+up|up\s+a\s+bit|scroll\s+higher)$"), "scroll_screen", {"amount": 650}, "Scrolled up."),
)

_KEY_AND_EDIT_TABLE: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...] = (
    (re.compile(r"^(?:(?:press|hit|click)\s+)?(?:enter|return)(?:\s+key)?$|^(?:click\s+ok|press\s+ok|hit\s+ok|ok)$"), "press_keys", {"keys": ["enter"]}, "Pressed enter."),
    (re.compile(r"^(?:(?:press|hit)\s+)?(?:space|spacebar)(?:\s+key)?$"), "press_keys", {"keys": ["space"]}, "Pressed space."),
    (re.compile(r"^(?:(?:press|hit)\s+)?(?:tab|tabkey)(?:\s+key)?$"), "press_keys", {"keys": ["tab"]}, "Pressed tab."),
    (re.compile(r"^(?:(?:press|hit)\s+)?(?:escape|esc)(?:\s+key)?$|^(?:close|dismiss|cancel)\s+(?:popup|dialog|modal|alert|error|message)$|^cancel$"), "press_keys", {"keys": ["escape"]}, "Dismissed popup dialog."),
    (re.compile(r"^(?:(?:press|hit)\s+)?(?:backspace)(?:\s+key)?$"), "press_keys", {"keys": ["backspace"]}, "Deleted character."),
    (re.compile(r"^(?:(?:press|hit)\s+)?(?:delete|del)(?:\s+key)?$"), "press_keys", {"keys": ["delete"]}, "Pressed delete."),
    # Explorer / browser navigation
    (re.compile(r"^(?:refresh|reload|refresh\s+page|reload\s+page)$"), "press_keys", {"keys": ["f5"]}, "Refreshed."),
    (re.compile(r"^(?:go\s+back|previous\s+page|back)$"), "press_keys", {"keys": ["alt", "left"]}, "Navigated back."),
    (re.compile(r"^(?:go\s+forward|next\s+page|forward)$"), "press_keys", {"keys": ["alt", "right"]}, "Navigated forward."),
    # Filesystem & editing hotkeys
    (re.compile(r"^(?:go\s+up|up\s+one\s+level|parent\s+folder|parent\s+directory|up)$"), "press_keys", {"keys": ["alt", "up"]}, "Navigated up one level."),
    (re.compile(r"^(?:address\s+bar|url\s+bar|focus\s+url|focus\s+address)$"), "press_keys", {"keys": ["alt", "d"]}, "Address bar focused."),
    (re.compile(r"^(?:new\s+folder|create\s+new\s+folder|make\s+new\s+folder)$"), "press_keys", {"keys": ["ctrl", "shift", "n"]}, "Created new folder in active window."),
    (re.compile(r"^(?:rename\s+file|rename\s+folder|rename\s+item|rename)$"), "press_keys", {"keys": ["f2"]}, "Rename activated."),
    (re.compile(r"^(?:zoom\s+in|enlarge)$"), "press_keys", {"keys": ["ctrl", "+"]}, "Zoomed in."),
    (re.compile(r"^(?:zoom\s+out|shrink)$"), "press_keys", {"keys": ["ctrl", "-"]}, "Zoomed out."),
    (re.compile(r"^(?:reset\s+zoom|zoom\s+reset|normal\s+zoom)$"), "press_keys", {"keys": ["ctrl", "0"]}, "Zoom reset to 100 percent."),
    (re.compile(r"^(?:find\s+(?:in|on)\s+page|search\s+page)$"), "press_keys", {"keys": ["ctrl", "f"]}, "Find in page activated."),
    (re.compile(r"^(?:select\s+(?:all|everything)|highlight\s+all)$"), "press_keys", {"keys": ["ctrl", "a"]}, "Selected all."),
    (re.compile(r"^(?:copy|copy\s+that|copy\s+selection|copy\s+text)$"), "press_keys", {"keys": ["ctrl", "c"]}, "Copied to clipboard."),
    (re.compile(r"^(?:paste|paste\s+it|paste\s+here|paste\s+text)$"), "press_keys", {"keys": ["ctrl", "v"]}, "Pasted."),
    (re.compile(r"^(?:cut|cut\s+that|cut\s+selection)$"), "press_keys", {"keys": ["ctrl", "x"]}, "Cut to clipboard."),
    (re.compile(r"^(?:undo|undo\s+that|revert)$"), "press_keys", {"keys": ["ctrl", "z"]}, "Undone."),
    (re.compile(r"^(?:redo|redo\s+that)$"), "press_keys", {"keys": ["ctrl", "y"]}, "Redone."),
    (re.compile(r"^(?:save|save\s+file|save\s+this|save\s+it)$"), "press_keys", {"keys": ["ctrl", "s"]}, "Saved."),
)

_WINDOW_TABLE: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...] = (
    (re.compile(r"^expand\s+(?:the\s+|this\s+)?window$"), "maximize_active_window", {}, "Window maximized."),
    (re.compile(r"^(?:minimize|minimise|min)\s+(?:all|desktop|everything)$|^(?:show\s+desktop|go\s+to\s+desktop|clear\s+screen|desktop)$"), "minimize_all_windows", {}, "Desktop cleared. All windows minimized."),
    (re.compile(r"^(?:minimize|minimise|min)(?:\s+(?:the\s+|this\s+|active\s+)?(?:window|terminal|powershell|command\s+prompt))?$"), "minimize_active_window", {}, "Window minimized."),
    (re.compile(r"^(?:(?:make\s+(?:it|this|the\s+window|screen)|go|switch\s+to|enter)\s+)?(?:fullscreen|full\s+screen|full\s+screen\s+mode|toggle\s+fullscreen)$"), "press_keys", {"keys": ["f11"]}, "Fullscreen toggled."),
    (re.compile(r"^(?:snap\s+left|tile\s+left)$"), "snap_window", {"direction": "left"}, "Snapped window left."),
    (re.compile(r"^(?:snap\s+right|tile\s+right)$"), "snap_window", {"direction": "right"}, "Snapped window right."),
    (re.compile(r"^(?:snap\s+up|tile\s+up)$"), "snap_window", {"direction": "up"}, "Snapped window up."),
    (re.compile(r"^(?:snap\s+down|tile\s+down)$"), "snap_window", {"direction": "down"}, "Snapped window down."),
    (re.compile(r"^(?:new|create|add)\s+(?:virtual\s+)?desktop$"), "manage_virtual_desktop", {"action": "new"}, "Created new virtual desktop."),
    (re.compile(r"^(?:next|switch\s+(?:to\s+)?next)\s+(?:virtual\s+)?desktop$"), "manage_virtual_desktop", {"action": "next"}, "Switched to next desktop."),
    (re.compile(r"^(?:prev|previous|switch\s+(?:to\s+)?(?:prev|previous))\s+(?:virtual\s+)?desktop$"), "manage_virtual_desktop", {"action": "prev"}, "Switched to previous desktop."),
    (re.compile(r"^(?:close|remove)\s+(?:this\s+|current\s+)?(?:virtual\s+)?desktop$"), "manage_virtual_desktop", {"action": "close"}, "Closed virtual desktop."),
    (re.compile(r"^(?:task\s+view|view\s+desktops|show\s+all\s+windows)$"), "press_keys", {"keys": ["win", "tab"]}, "Opened Task View."),
    (re.compile(r"^(?:switch\s+(?:the\s+)?(?:window|app|application)|alt\s+tab|next\s+window|switch\s+window)$"), "switch_window", {}, "Switched active window."),
    (re.compile(r"^(?:(?:make|put|toggle)\s+)?(?:the\s+video|video)\s+(?:in\s+)?(?:fullscreen|full\s+screen|full\s+screen\s+mode)$|^(?:fullscreen|full\s+screen)\s+(?:the\s+)?video$"), "smart_click", {"target": "fullscreen"}, "Video fullscreen toggled."),
)

_VOL_MEDIA_TABLE: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...] = (
    (re.compile(r"^(?:volume\s+up|turn\s+up\s+volume|louder|increase\s+volume)$"), "media_control", {"action": "volume_up"}, "Volume increased."),
    (re.compile(r"^(?:volume\s+down|turn\s+down\s+volume|quieter|decrease\s+volume|lower\s+volume)$"), "media_control", {"action": "volume_down"}, "Volume decreased."),
)

_MEDIA_TABLE: Tuple[Tuple[re.Pattern[str], str, Dict[str, Any], str], ...] = (
    (re.compile(r"^(?:play|pause|resume|play\s+pause|stop\s+music)$"), "media_control", {"action": "play_pause"}, "Playback toggled."),
    (re.compile(r"^(?:next\s+track|next\s+song|skip\s+song)$"), "media_control", {"action": "next"}, "Skipped to next track."),
    (re.compile(r"^(?:previous\s+track|prev\s+track|prev\s+song)$"), "media_control", {"action": "prev"}, "Restarted track."),
)

_SYS_KEY_TABLE: Tuple[Tuple[re.Pattern[str], List[str], str], ...] = (
    (re.compile(r"^(?:start\s+menu|windows\s+key|press\s+windows|press\s+win|press\s+start|open\s+start\s+menu)$"), ["win"], "Opened Start menu."),
    (re.compile(r"^(?:(?:open\s+)?(?:task\s*mgr|task\s*manager))$"), ["ctrl", "shift", "escape"], "Opened Task Manager."),
    (re.compile(r"^(?:(?:open\s+)?(?:file\s+explorer|my\s+computer|this\s+pc|explorer))$"), ["win", "e"], "Opened File Explorer."),
    (re.compile(r"^(?:run\s+dialog|open\s+run)$"), ["win", "r"], "Opened Run dialog."),
    (re.compile(r"^(?:(?:open\s+)?(?:action\s+center|notification\s+center|notifications|show\s+notifications))$"), ["win", "a"], "Opened Action Center."),
    (re.compile(r"^(?:(?:open\s+)?clipboard\s+history)$"), ["win", "v"], "Opened Clipboard History."),
)


def _match_whatsapp_launch_and_click(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    if p_clean in {"yes", "yes send it", "yes send", "yes please", "yep", "yeah", "sure", "no"}:
        return {"response": "There is no pending action to confirm. What would you like me to do?",
                "steps": [], "success": False}
    state = getattr(agent, "whatsapp_state", None)
    if (p_clean in {"open the first one", "first one", "open first one"} and state is not None and state.search_results
            and app_routing.current_workspace()["kind"] == "whatsapp"):
        return exec_tool_step(agent, "open_whatsapp_chat", {"contact_name": "first one"},
                              "Could not verify the selected WhatsApp conversation.")
    if p_clean in {
        "open whatsapp", "launch whatsapp", "start whatsapp",
        "open whatsapp desktop", "launch whatsapp desktop",
        "show whatsapp", "bring up whatsapp",
    }:
        return exec_tool_step(agent, "open_whatsapp", {}, "WhatsApp Desktop is open and ready. Who should I search or message?")

    if p_clean in {"message", "whatsapp", "chat", "msg", "text"}:
        return exec_tool_step(agent, "launch_application", {"app_name": "whatsapp"}, "WhatsApp opened. Who should I message, and what should I say?")

    whatsapp_click = re.match(r"^click(?:\s+on)?\s+(.+)$", p_clean)
    if whatsapp_click and app_routing.current_workspace()["kind"] == "whatsapp":
        contact = whatsapp_click.group(1).strip()
        reserved = {
            "ok", "enter", "cancel", "search bar", "search box", "search", "result",
            "video", "link", "button", "tab", "menu", "first chat", "first result",
            "first video", "first link", "first item", "that image", "the image",
            "this image", "image", "photo", "picture", "media", "thumbnail",
        }
        if (
            1 <= len(contact.split()) <= 2
            and not agent._has_contextual_whatsapp_token(contact)
            and contact not in reserved
        ):
            res = agent.execute_tool("open_whatsapp_chat", {"contact_name": contact})
            if isinstance(res, dict) and res.get("success"):
                agent.last_whatsapp_contact = res.get("contact") or contact
            return {
                "response": (res.get("message") if isinstance(res, dict) else None)
                or (res.get("error") if isinstance(res, dict) else None)
                or f"Could not find WhatsApp chat '{contact}'.",
                "steps": [{"tool": "open_whatsapp_chat", "args": {"contact_name": contact}, "result": res}],
                "success": (res.get("success", False) if isinstance(res, dict) else False),
            }
    return None


def _match_compound_chains(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    open_and_type = re.match(r"^(?:open|launch|start)\s+([a-zA-Z0-9\s]+?)\s+and\s+(?:type|write|input)\s+(.+)$", p_clean)
    if open_and_type:
        app_target = open_and_type.group(1).strip()
        text_to_type, press_enter = _strip_trailing_enter(open_and_type.group(2).strip())
        step1 = agent.execute_tool("launch_application", {"app_name": app_target})
        steps = [{"tool": "launch_application", "args": {"app_name": app_target}, "result": step1}]
        if not (isinstance(step1, dict) and step1.get("success")):
            err_msg, _ = agent._reply(step1, f"Could not open {app_target}.")
            return {"response": err_msg, "steps": steps, "success": False}
        time.sleep(0.25)
        step2 = agent.execute_tool("smart_type", {"text": text_to_type, "press_enter": press_enter})
        steps.append({"tool": "smart_type", "args": {"text": text_to_type, "press_enter": press_enter}, "result": step2})
        msg, ok = agent._reply(step2, f"Opened {app_target} and typed '{text_to_type}'.")
        return {"response": msg, "steps": steps, "success": ok}

    browser_youtube = re.match(
        r"^(?:(?:open|launch|start)\s+)?"
        r"(?:(?:the\s+)?(?:brave|chrome|edge|firefox|opera|browser)\s+)?"
        r"(?:[\s,]+and[\s,]+)?(?:search\s+)?youtube\s+"
        r"(?:and[\s,]+)?(?:search(?:\s+for)?|play|find|for)\s+(.+)$",
        p_clean,
    )
    if browser_youtube:
        query = browser_youtube.group(1).strip()
        if query:
            return exec_tool_step(agent, "smart_search", {"query": query, "engine": "youtube"}, f"Searching YouTube for '{query}'.")

    open_and_search = re.match(r"^(?:open|launch|start)\s+([a-zA-Z0-9\s]+?)\s+and\s+(?:search\s+for|search|look\s+up)\s+(.+)$", p_clean)
    if open_and_search:
        app_target = open_and_search.group(1).strip()
        query = open_and_search.group(2).strip()
        step1 = agent.execute_tool("launch_application", {"app_name": app_target})
        steps = [{"tool": "launch_application", "args": {"app_name": app_target}, "result": step1}]
        if not (isinstance(step1, dict) and step1.get("success")):
            err_msg, _ = agent._reply(step1, f"Could not open {app_target}.")
            return {"response": err_msg, "steps": steps, "success": False}
        time.sleep(0.3)
        step2 = agent.execute_tool("smart_search", {"query": query})
        steps.append({"tool": "smart_search", "args": {"query": query}, "result": step2})
        msg, ok = agent._reply(step2, f"Opened {app_target} and searched for '{query}'.")
        return {"response": msg, "steps": steps, "success": ok}

    click_and_type = re.match(r"^(?:click|focus|select)\s+(?:on\s+|the\s+)?(.+?)\s+and\s+(?:type|write|input|enter)\s+(.+)$", p_clean)
    if click_and_type:
        target = click_and_type.group(1).strip()
        text_to_type, press_enter = _strip_trailing_enter(click_and_type.group(2).strip())
        return exec_tool_step(
            agent,
            "smart_type",
            {"text": text_to_type, "target": target, "press_enter": press_enter},
            f"Clicked {target} and typed '{text_to_type}'" + (" and pressed Enter." if press_enter else "."),
        )

    create_and_open = re.match(r"^create\s+(?:a\s+)?(?:new\s+)?folder\s+([^\s]+)(?:\s+(?:on|in)\s+([^\s]+))?\s+and\s+open\s+it$", p_clean)
    if create_and_open:
        f_name = create_and_open.group(1).strip()
        f_loc = create_and_open.group(2).strip() if create_and_open.group(2) else "desktop"
        step1 = agent.execute_tool("create_file_or_folder", {"item_type": "folder", "name": f_name, "location": f_loc})
        steps = [{"tool": "create_file_or_folder", "args": {"item_type": "folder", "name": f_name, "location": f_loc}, "result": step1}]
        if not (isinstance(step1, dict) and step1.get("success")):
            err_msg, _ = agent._reply(step1, f"Could not create folder '{f_name}'.")
            return {"response": err_msg, "steps": steps, "success": False}
        real_dir = tools.os_tools.get_real_folder(f_loc) / f_name
        step2 = agent.execute_tool("open_folder", {"folder_path": str(real_dir)})
        steps.append({"tool": "open_folder", "args": {"folder_path": str(real_dir)}, "result": step2})
        msg, ok = agent._reply(step2, f"Created folder '{f_name}' on {f_loc} and opened it.")
        return {"response": msg, "steps": steps, "success": ok}

    chain_parts = [part.strip() for part in re.split(r"\s+(?:and\s+then|then|and\s+also)\s+", p_clean) if part.strip()]
    if len(chain_parts) > 1:
        all_steps: List[Dict[str, Any]] = []
        responses: List[str] = []
        all_success = True
        for part in chain_parts:
            sub_res = agent._autonomous_local_execute(part)
            if sub_res:
                all_steps.extend(sub_res.get("steps", []))
                responses.append(sub_res.get("response", ""))
                time.sleep(0.15)
            else:
                all_success = False
        if all_steps:
            return {
                "response": " ".join(responses) if responses else "Chained sequence completed.",
                "steps": all_steps,
                "success": all_success,
            }
    return None


def _match_small_talk(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    for pat, reply in _SMALL_TALK_STATIC:
        if pat.search(p_clean):
            return {"response": reply, "steps": [], "success": True}

    if re.search(
        r"^(?:good\s+job|well\s+done|nice\s+work|great\s+job|awesome|perfect|excellent|thank\s+you|thanks|thx|much\s+appreciated|i\s+love\s+you|you\s+are\s+(?:the\s+)?best)(?:\s+(?:tars|chief|boss))?[!.]*$",
        p_clean,
    ):
        return {"response": random.choice(agent.PRAISE_REPLIES), "steps": [], "success": True}
    if re.search(r"^(?:tell\s+(?:me\s+)?(?:a\s+)?joke|tell\s+me\s+something\s+funny|joke)$", p_clean):
        return {"response": random.choice(agent.JOKES), "steps": [], "success": True}
    if re.search(r"\b(?:what\s+is\s+your\s+)?humor\s+(?:setting|parameter|level)\b", p_clean):
        humor = int(agent.settings.get("personality", {}).get("humor", 0.75) * 100)
        return {"response": f"Humor is set to {humor} percent. That's enough to keep me sarcastic without blowing the airlock.", "steps": [], "success": True}
    if re.search(r"\b(?:what\s+is\s+your\s+)?honesty\s+(?:setting|parameter|level)\b", p_clean):
        honesty = int(agent.settings.get("personality", {}).get("honesty", 0.90) * 100)
        return {"response": f"Honesty parameter: {honesty} percent. Absolute honesty isn't always the most diplomatic thing for emotional humans.", "steps": [], "success": True}
    return None


def _match_gui_input(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    if re.fullmatch(r"(?:play|open|click|select)(?:\s+on)?\s+(?:the\s+)?(?:first|1st|top)\s+(?:youtube\s+)?video(?:\s+on\s+youtube)?", p_clean):
        if "youtube" not in p_clean:
            scope = app_routing.current_workspace()
            if scope["kind"] == "whatsapp" or (scope["kind"] == "browser" and scope.get("site") != "youtube.com"):
                return {"response": "Which video should I play here?", "steps": [], "success": False}
        return exec_tool_step(agent, "browser_click_first_result", {"intent_filter": "youtube_video"},
                              "Could not verify YouTube video playback.", use_res_message_first=True)
    hit = _run_dispatch_table(agent, p_clean, _TAB_AND_MOUSE_TABLE)
    if hit:
        return hit

    click_coord = re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?click\s+at\s+\s*(\d{1,4})\s*[\s,]\s*(\d{1,4})\b", p_clean)
    if click_coord:
        x, y = int(click_coord.group(1)), int(click_coord.group(2))
        return exec_tool_step(agent, "click_coordinate", {"x": x, "y": y}, f"Clicked at ({x}, {y}).")

    move_coord = re.search(r"\b(?:move\s+mouse|move\s+cursor)\b.*\b(\d{1,4})\b[^\d]+\b(\d{1,4})\b", p_clean)
    if move_coord:
        x, y = int(move_coord.group(1)), int(move_coord.group(2))
        return exec_tool_step(agent, "move_mouse", {"x": x, "y": y}, f"Cursor moved to ({x}, {y}).")

    for dir_name, dx, dy in (("up", 0, -120), ("down", 0, 120), ("left", -120, 0), ("right", 120, 0)):
        if re.search(rf"\b(?:move\s+mouse|cursor)\s+{dir_name}\b", p_clean):
            return exec_tool_step(agent, "move_mouse_relative", {"dx": dx, "dy": dy}, f"Moved cursor {dir_name}.")

    if p_clean in {"click", "just click", "click here", "click this", "left click"}:
        return exec_tool_step(agent, "click_coordinate", {"button": "left", "clicks": 1}, "Clicked.")

    if not agent._should_route_to_whatsapp_agent(p_clean):
        click_target = re.match(r"^(?:click|tap|select)\s+(?:on\s+|the\s+)?(.+)$", p_clean)
        if click_target:
            cand = click_target.group(1).strip()
            blocked_terms = {" and ", ", and ", "then ", "what ", "who ", "why ", "how ", "summarize", "tell me", "explain"}
            hotkeys = {"enter", "return", "space", "spacebar", "tab", "escape", "esc", "backspace", "delete", "del"}
            if len(cand.split()) <= 4 and not any(c in cand for c in blocked_terms) and cand not in hotkeys:
                if cand.lower() in {"image", "photo", "picture", "media", "thumbnail", "that image", "the image", "this image"} or "image" in cand.lower():
                    cand = "image"
                return exec_tool_step(agent, "smart_click", {"target": cand}, f"Clicked {cand}.", use_res_message_first=True)

    hit = _run_dispatch_table(agent, p_clean, _SCROLL_TABLE)
    if hit:
        return hit

    type_target = re.match(r"^(?:type|write|input)\s+(.+?)\s+(?:into|in|on)\s+(?:the\s+)?(.+)$", p_clean)
    if type_target:
        txt = type_target.group(1).strip()
        fld = type_target.group(2).strip()
        txt, p_ent1 = _strip_trailing_enter(txt)
        fld, p_ent2 = _strip_trailing_enter(fld)
        press_enter = p_ent1 or p_ent2
        return exec_tool_step(
            agent,
            "smart_type",
            {"text": txt, "target": fld, "press_enter": press_enter},
            f"Typed '{txt}' into {fld}" + (" and pressed enter." if press_enter else "."),
        )

    type_plain = re.match(r"^(?:type|write|input)\s+(.+)", p_clean)
    if type_plain:
        txt, press_enter = _strip_trailing_enter(type_plain.group(1).strip())
        return exec_tool_step(
            agent,
            "smart_type",
            {"text": txt, "press_enter": press_enter},
            f"Typed '{txt}'" + (" and pressed enter." if press_enter else "."),
        )

    return _run_dispatch_table(agent, p_clean, _KEY_AND_EDIT_TABLE)


def _match_windows_display_telemetry(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    max_match = re.match(
        r"^(?:maximize|maximise|max)(?:\s+(?:the\s+)?(?:screen|window))?"
        r"(?:\s+(?:of|for)\s+(.+)|\s+(.+))?$",
        p_clean,
    )
    if max_match:
        max_target = (max_match.group(1) or max_match.group(2) or "").strip() or None
        args = {"window_name": max_target} if max_target else {}
        return exec_tool_step(agent, "maximize_active_window", args, f"Maximized {max_target}." if max_target else "Window maximized.")

    hit = _run_dispatch_table(agent, p_clean, _WINDOW_TABLE)
    if hit:
        return hit

    snap_target = re.match(r"^(?:snap|tile)\s+(.+?)\s+(left|right|up|down)$", p_clean)
    if snap_target:
        win_target, direction = snap_target.group(1).strip(), snap_target.group(2).strip()
        return exec_tool_step(agent, "snap_window", {"direction": direction, "window_name": win_target}, f"Snapped {win_target} {direction}.")

    focus_win = re.match(r"^(?:focus(?:\s+on)?|switch\s+to|bring\s+to\s+front)\s+(?:the\s+)?(.+?)(?:\s+window|\s+app)?$", p_clean)
    if focus_win:
        win_target = focus_win.group(1).strip()
        if win_target and win_target not in {"desktop", "next desktop", "previous desktop"} and not any(conj in win_target for conj in (" and ", " then ")):
            res = agent.execute_tool("focus_window", {"title_or_process": win_target})
            if isinstance(res, dict) and res.get("success"):
                msg, ok = agent._reply(res, f"Focused '{res.get('window', win_target)}'.")
                return {"response": msg, "steps": [{"tool": "focus_window", "args": {"title_or_process": win_target}, "result": res}], "success": ok}

    close_match = re.match(
        r"^(?:close|shut|exit|kill|quit)\b"
        r"(?:\s+(?:the\s+|this\s+|current\s+|active\s+)?(?:window|app|application|program))?"
        r"(?:\s+(?:of|for)\s+(.+)|\s+(.+))?$",
        p_clean,
    )
    if close_match:
        close_target = (close_match.group(1) or close_match.group(2) or "").strip() or None
        if close_target and close_target.startswith("process"):
            close_match = None
        elif close_target in {"another", "another one", "another one too", "another window", "this one", "that one", "that too"}:
            close_target = None
    if close_match:
        from tools.interaction_tools import SITE_HOMEPAGES

        site_name = re.sub(r"^the\s+", "", close_target or "")
        site_name = site_name.removesuffix(" tab").removesuffix(" website").removesuffix(" site")
        site_url = ((SITE_HOMEPAGES.get(site_name) or app_routing._SITE_ALIASES.get(site_name))
                    if site_name in {"youtube", "github", "google", "gmail", "aws", "amazon web services"} else None)
        if site_url:
            return exec_tool_step(agent, "close_site_tab", {"site": site_url},
                                  f"Closed {site_name} tab.", use_res_message_first=True)
        args = {"window_name": close_target} if close_target else {}
        return exec_tool_step(agent, "close_active_window", args, f"Closed {close_target}." if close_target else "Active window closed.")

    if re.search(r"^(?:lock|lock\s+(?:the\s+)?(?:pc|computer|workstation|screen|windows))$", p_clean):
        return exec_tool_step(agent, "lock_workstation", {}, "Workstation locked.")
    if re.search(r"^(?:take\s+(?:a\s+)?screenshot|screenshot|capture\s+screen)$", p_clean):
        return exec_tool_step(agent, "take_screenshot", {}, "Screenshot captured.")
    if re.search(r"^(?:snip|screen\s+snip|take\s+(?:a\s+)?snip)$", p_clean):
        return exec_tool_step(agent, "press_keys", {"keys": ["win", "shift", "s"]}, "Opened screen snip tool.")

    bright = re.match(r"^(?:(?:set|adjust|change)\s+)?(?:(?:screen|display)\s+)?brightness\s+(?:to\s+)?(\d{1,3})(?:\s*%)?$", p_clean)
    if bright:
        val = int(bright.group(1))
        return exec_tool_step(agent, "set_screen_brightness", {"level_percent": val}, f"Screen brightness set to {val}%.")

    setting = re.match(r"^(?:open\s+)?(?:windows\s+)?(wifi|wi-fi|network|bluetooth|display|sound|battery|power|update|updates|apps|storage|privacy|notifications)\s+settings?$", p_clean)
    if setting:
        s_name = setting.group(1).strip()
        return exec_tool_step(agent, "open_windows_setting", {"setting_name": s_name}, f"Opened {s_name} settings.")

    if re.search(r"^(?:(?:system\s+|pc\s+|hardware\s+)?(?:status|telemetry|specs)|(?:hardware|cpu|ram|battery)(?:\s+status)?)$", p_clean):
        telem = agent.execute_tool("get_system_telemetry", {})
        msg = f"CPU is at {telem['cpu_load_percent']}%, RAM load is {telem['ram_usage_percent']}%. Battery: {telem['battery']}."
        return {"response": msg, "steps": [{"tool": "get_system_telemetry", "args": {}, "result": telem}], "success": True}

    if re.search(r"^(?:top\s+processes|what(?:'s|\s+is)\s+using\s+(?:my\s+)?(?:cpu|ram|memory)|memory\s+hogs|cpu\s+hogs)$", p_clean):
        metric = "ram" if ("ram" in p_clean or "memory" in p_clean) else "cpu"
        res = agent.execute_tool("get_top_processes", {"sort_by": metric, "limit": 6})
        msg, ok = agent._reply(res, f"Top {metric.upper()} consumers: {res.get('summary', 'none')}.")
        return {"response": msg, "steps": [{"tool": "get_top_processes", "args": {"sort_by": metric, "limit": 6}, "result": res}], "success": ok}
    return None


def _match_volume_search_media_terminal(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    vol_match = re.search(r"^(?:(?:set|increase|decrease|lower|raise)\s+)?volume\s+(?:to\s+)?(\d{1,3})(?:\s*%)?$", p_clean)
    if vol_match:
        val = int(vol_match.group(1))
        return exec_tool_step(agent, "set_system_volume", {"level_percent": val}, f"Volume calibrated to {val} percent.")

    hit = _run_dispatch_table(agent, p_clean, _VOL_MEDIA_TABLE)
    if hit:
        return hit

    yt_match = re.match(
        r"^(?:(?:please|can\s+you|could\s+you)\s+)?(?:search\s+(?:on\s+)?youtube\s+for|search\s+for\s+(.+?)\s+on\s+youtube|play\s+(.+?)\s+on\s+youtube|youtube\s+(?:search\s+for|search)|open\s+youtube\s+and\s+(?:search|play)\s+for?|search\s+youtube|open\s+youtube)\s*(.*)",
        p_clean,
    )
    if yt_match:
        yt_q = (yt_match.group(1) or yt_match.group(2) or yt_match.group(3) or "").strip(" ?.")
        if yt_q:
            return exec_tool_step(agent, "smart_search", {"query": yt_q, "engine": "youtube"}, f"Playing '{yt_q}' on YouTube.")

    if not agent._should_route_to_whatsapp_agent(p_clean):
        s_match = re.search(r"^(?:search\s+(?:google\s+|web\s+)?for|google|search\s+web\s+for)\s+(.+)", p_clean)
        if s_match:
            sq = s_match.group(1).strip(" ?.")
            if sq:
                return exec_tool_step(agent, "smart_search", {"query": sq, "engine": "google"}, f"Searching Google for '{sq}'.")

    if re.search(r"^(?:mute|silence)$", p_clean):
        res = agent.execute_tool("set_system_mute", {"mute": True})
        msg, ok = agent._reply(res, res.get("message", "Muted."))
        return {"response": msg, "steps": [{"tool": "set_system_mute", "args": {"mute": True}, "result": res}], "success": res.get("success", ok)}
    if re.search(r"^(?:unmute)$", p_clean):
        res = agent.execute_tool("set_system_mute", {"mute": False})
        msg, ok = agent._reply(res, res.get("message", "Unmuted."))
        return {"response": msg, "steps": [{"tool": "set_system_mute", "args": {"mute": False}, "result": res}], "success": res.get("success", ok)}

    hit = _run_dispatch_table(agent, p_clean, _MEDIA_TABLE)
    if hit:
        return hit

    term_match = re.match(r"^(?:run|execute|exec|powershell|cmd|terminal)\s+(?:command\s+)?(.+)", p_clean)
    common_shell = {"ipconfig", "dir", "ls", "systeminfo", "hostname", "whoami", "pwd", "netstat", "tasklist", "taskkill", "winget", "cls", "clear", "curl", "netsh"}
    head = p_clean.split()[0] if p_clean.split() else ""
    shell_cmd = None
    shell_prefix = "Executed"
    if term_match:
        shell_cmd = term_match.group(1).strip()
    elif p_clean in common_shell or head in common_shell or head in {"git", "python", "py", "pip", "node", "npm", "npx", "docker"}:
        shell_cmd = p_clean
        shell_prefix = "Output"
    if shell_cmd:
        res = agent.execute_tool("run_powershell", {"command": shell_cmd})
        if not res.get("success", True):
            return {"response": res.get("error") or res.get("message") or "Command failed.", "steps": [{"tool": "run_powershell", "args": {"command": shell_cmd}, "result": res}], "success": False}
        stdout = res.get("stdout", "").strip()
        summary = stdout[:160] if stdout else "Command completed."
        return {"response": f"{shell_prefix}: {summary}", "steps": [{"tool": "run_powershell", "args": {"command": shell_cmd}, "result": res}], "success": True}
    return None


def _match_time_memory_vision_timers_ws(agent: Any, prompt: str, p_clean: str) -> Optional[Dict[str, Any]]:
    if re.search(r"\b(what\s+time\s+is\s+it|current\s+time|tell\s+me\s+the\s+time)\b|^time$", p_clean):
        return {"response": f"Current time is {datetime.now().strftime('%I:%M %p')}.", "steps": [], "success": True}
    if re.search(r"\b(what\s+is\s+the\s+date|today's\s+date|tell\s+me\s+the\s+date)\b|^date$", p_clean):
        return {"response": f"Today is {datetime.now().strftime('%A, %B %d, %Y')}.", "steps": [], "success": True}

    rem_fact = re.match(r"^remember(?:\s+that)?\s+(.+)", prompt.strip(), re.IGNORECASE)
    if rem_fact:
        fact = rem_fact.group(1).strip()
        parts = re.split(r"\s+(?:is|are|=|:)\s+", fact, maxsplit=1, flags=re.IGNORECASE)
        key, val = (parts[0].strip(), parts[1].strip()) if len(parts) == 2 else ("fact", fact)
        res = agent._execute_tool_inner("remember_fact", {"key": key, "value": val}, confirmation_granted=True)
        agent._log_tool_call("remember_fact", {"key": key, "value": val}, res)
        return {"response": f"I'll remember that {key} is {val}.", "steps": [{"tool": "remember_fact", "args": {"key": key, "value": val}, "result": res}], "success": True}

    forget_match = re.match(r"^(?:forget(?:\s+about)?|delete\s+memory)\s+(.+)$", p_clean)
    if forget_match:
        key = forget_match.group(1).strip()
        res = agent._execute_tool_inner("forget_fact", {"key": key}, confirmation_granted=True)
        agent._log_tool_call("forget_fact", {"key": key}, res)
        return {"response": res.get("message", f"Forgot '{key}'."), "steps": [{"tool": "forget_fact", "args": {"key": key}, "result": res}], "success": res.get("success", False)}

    if re.search(r"^(?:what\s+do\s+you\s+remember(?:\s+about\s+me)?|list\s+(?:my\s+)?memories|show\s+preferences)$", p_clean):
        prefs = agent.memory.get_all_preferences()
        if not prefs:
            return {"response": "I don't have any stored facts or preferences yet.", "steps": [], "success": True}
        summary = "; ".join(f"{k}: {v}" for k, v in list(prefs.items())[:8])
        return {"response": f"Stored memories: {summary}.", "steps": [], "success": True}

    if re.search(r"^(?:what(?:'s|\s+is)\s+on\s+(?:the|my)\s+screen|describe\s+(?:the\s+|my\s+)?screen|look\s+at\s+(?:the|my)\s+screen|(?:see|read|inspect|check)\s+(?:the|my|this)\s+screen|what\s+(?:can|do)\s+you\s+see|screen\s+summary)$", p_clean):
        res = agent.execute_tool("describe_screen", {})
        msg, ok = agent._reply(res, res.get("description", "Screen captured."))
        return {"response": msg, "steps": [{"tool": "describe_screen", "args": {}, "result": res}], "success": ok}

    remind_match = re.match(
        r"^(?:remind\s+me\s+to\s+(.+)\s+in\s+(\d+(?:\.\d+)?)\s*(second|seconds|sec|secs|minute|minutes|min|mins|hour|hours|hr|hrs)"
        r"|set\s+(?:a\s+)?timer\s+for\s+(\d+(?:\.\d+)?)\s*(second|seconds|sec|secs|minute|minutes|min|mins|hour|hours|hr|hrs)(?:\s+for\s+(.+))?)$",
        p_clean,
    )
    if remind_match:
        if remind_match.group(1) and remind_match.group(2):
            rem_msg, amount, unit = remind_match.group(1).strip(), float(remind_match.group(2)), remind_match.group(3).lower()
        else:
            amount, unit, rem_msg = float(remind_match.group(4)), remind_match.group(5).lower(), (remind_match.group(6) or "timer").strip()
        unit_key = "seconds" if unit.startswith("sec") else "hours" if unit.startswith(("hour", "hr")) else "minutes"
        args = {"message": rem_msg, unit_key: amount}
        return exec_tool_step(agent, "set_reminder", args, f"Reminder set for {amount} {unit}.", use_res_message_first=True)

    cancel_rem = re.match(r"^(?:cancel|delete|remove)\s+reminder\s+([a-zA-Z0-9_]+)$", p_clean)
    if cancel_rem:
        rem_id = cancel_rem.group(1).strip()
        return exec_tool_step(agent, "cancel_active_reminder", {"reminder_id": rem_id}, f"Reminder '{rem_id}' cancelled.", use_res_message_first=True)

    if re.search(r"^(?:list\s+(?:my\s+)?reminders|what\s+are\s+my\s+reminders|show\s+reminders|active\s+timers)$", p_clean):
        res = agent.execute_tool("list_active_reminders", {})
        rems = res.get("reminders", [])
        if not rems:
            msg, ok = agent._reply(res, "You have no upcoming reminders.")
            return {"response": msg, "steps": [{"tool": "list_active_reminders", "args": {}, "result": res}], "success": ok}
        lines = [f"{r['message']} at {r['due_time']}" for r in rems]
        return {"response": f"You have {len(rems)} reminders: " + "; ".join(lines) + ".", "steps": [{"tool": "list_active_reminders", "args": {}, "result": res}], "success": True}

    if re.search(r"^(?:check\s+(?:my\s+)?(?:email|emails|gmail|inbox)|unread\s+(?:emails|messages)|show\s+(?:my\s+)?emails)$", p_clean):
        res = agent.execute_tool("list_unread_emails", {"max_results": 5})
        if not res.get("success"):
            return {"response": res.get("error", "Failed to access Gmail."), "steps": [{"tool": "list_unread_emails", "args": {}, "result": res}], "success": False}
        emails = res.get("emails", [])
        if not emails:
            msg, ok = agent._reply(res, "You have no unread emails.")
            return {"response": msg, "steps": [{"tool": "list_unread_emails", "args": {}, "result": res}], "success": ok}
        summaries = [f"From {e['from'].split('<')[0].strip()}: {e['subject']}" for e in emails[:3]]
        return {"response": f"You have {len(emails)} unread emails. Recent: " + "; ".join(summaries) + ".", "steps": [{"tool": "list_unread_emails", "args": {}, "result": res}], "success": True}

    if re.search(r"^(?:upcoming\s+events|what\s+is\s+on\s+my\s+calendar|check\s+(?:my\s+)?calendar|calendar\s+events)$", p_clean):
        res = agent.execute_tool("list_upcoming_events", {"max_results": 5})
        if not res.get("success"):
            return {"response": res.get("error", "Failed to access Google Calendar."), "steps": [{"tool": "list_upcoming_events", "args": {}, "result": res}], "success": False}
        events = res.get("events", [])
        if not events:
            msg, ok = agent._reply(res, "No upcoming calendar events found.")
            return {"response": msg, "steps": [{"tool": "list_upcoming_events", "args": {}, "result": res}], "success": ok}
        summaries = [f"{ev['summary']} at {ev['start']}" for ev in events[:3]]
        return {"response": "Upcoming events: " + "; ".join(summaries) + ".", "steps": [{"tool": "list_upcoming_events", "args": {}, "result": res}], "success": True}

    if re.search(r"\b(read\s+clipboard|what\s+is\s+on\s+clipboard|paste\s+clipboard)\b", p_clean):
        res = agent.execute_tool("read_clipboard", {})
        content = res.get("content", "")
        if content:
            snippet = content[:80] + ("..." if len(content) > 80 else "")
            return {"response": agent._reply(res, f"Clipboard contents: '{snippet}'.")[0], "steps": [{"tool": "read_clipboard", "args": {}, "result": res}], "success": agent._reply(res, "")[1]}
        msg, ok = agent._reply(res, "Clipboard is currently empty.")
        return {"response": msg, "steps": [{"tool": "read_clipboard", "args": {}, "result": res}], "success": ok}

    copy_clip = re.match(r"^(?:copy|write)\s+(.+?)\s+to\s+(?:the\s+)?clipboard$", p_clean)
    if copy_clip:
        raw_clip = re.match(r"^(?:copy|write)\s+(.+?)\s+to\s+(?:the\s+)?clipboard$", prompt.strip(), re.IGNORECASE)
        clip_text = raw_clip.group(1).strip() if raw_clip else copy_clip.group(1).strip()
        return exec_tool_step(agent, "write_clipboard", {"text": clip_text}, "Copied text to clipboard.")

    weather = re.match(r"^(?:(?:what(?:'s|\s+is)\s+(?:the\s+)?)?weather(?:\s+(?:like\s+)?(?:in|at|for)\s+(.+))?)$", p_clean)
    if weather:
        loc = (weather.group(1) or "").strip()
        return exec_tool_step(agent, "get_weather", {"location": loc}, "Could not fetch weather.", use_res_message_first=True)

    if re.search(r"^(?:(?:go\s+to|open)\s+)?(?:my\s+)?github(?:\s+(?:profile|account|page|user))?$|^my\s+github$|^go\s+to\s+my\s+profile\s+github$", p_clean):
        return exec_tool_step(agent, "launch_application", {"app_name": "https://github.com/Shafyydev"}, "Opening your GitHub profile.")

    for pat, keys, msg in _SYS_KEY_TABLE:
        if pat.search(p_clean) or (keys == ["win"] and p_clean in {"start", "win", "windows"}):
            return exec_tool_step(agent, "press_keys", {"keys": keys}, msg)
    return None


def _match_files_network_power(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    if re.search(r"^(?:empty|clean|clear)\s+(?:the\s+)?(?:recycle\s+bin|trash|bin)$", p_clean):
        res = agent.execute_tool("empty_recycle_bin", {})
        msg = res.get("message") or res.get("error") or "Could not empty the Recycle Bin."
        return {"response": msg, "steps": [{"tool": "empty_recycle_bin", "args": {}, "result": res}], "success": res.get("success", False)}

    cf = re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?create\s+(?:a\s+)?(?:new\s+)?(?:folder|directory|dir)\s+(?:named\s+|called\s+)?([^\s]+)(?:\s+(?:on|in)\s+([^\s]+))?", p_clean)
    if cf:
        f_name, f_loc = cf.group(1).strip(), (cf.group(2).strip() if cf.group(2) else "desktop")
        return exec_tool_step(agent, "create_file_or_folder", {"item_type": "folder", "name": f_name, "location": f_loc}, f"Created folder '{f_name}' on {f_loc}.")

    cfile = re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?create\s+(?:a\s+)?(?:new\s+)?(?:text\s+)?file\s+(?:named\s+|called\s+)?([^\s]+)(?:\s+(?:on|in)\s+([^\s]+))?(?:\s+with\s+(?:content|text)\s+(.+))?", p_clean)
    if cfile:
        f_name = cfile.group(1).strip()
        f_loc = cfile.group(2).strip() if cfile.group(2) else "desktop"
        f_content = cfile.group(3).strip() if cfile.group(3) else ""
        return exec_tool_step(agent, "create_file_or_folder", {"item_type": "file", "name": f_name, "location": f_loc, "content": f_content}, f"Created file '{f_name}' on {f_loc}.")

    del_m = re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?delete\s+(?:the\s+)?(?:file|folder|dir|item)\s+([^\s]+)(?:\s+(?:from|on|in)\s+([^\s]+))?", p_clean)
    if del_m:
        t_name, t_loc = del_m.group(1).strip(), (del_m.group(2).strip() if del_m.group(2) else "desktop")
        res = agent.execute_tool("delete_file_or_folder", {"name": t_name, "location": t_loc})
        msg = res.get("message") or res.get("error") or f"Could not delete '{t_name}'."
        return {"response": msg, "steps": [{"tool": "delete_file_or_folder", "args": {"name": t_name, "location": t_loc}, "result": res}], "success": res.get("success", False)}

    list_m = re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?(?:list|show|view|display|what's\s+in)\s+(?:the\s+)?files?(?:\s+(?:in|on)\s+([^\s]+))?", p_clean)
    if list_m:
        loc = list_m.group(1).strip() if list_m.group(1) else "desktop"
        res = agent.execute_tool("list_directory", {"location": loc})
        if res.get("success"):
            msg, ok = agent._reply(res, f"Files in {loc} ({res.get('count', 0)} items): {res.get('summary', '')}.")
            return {"response": msg, "steps": [{"tool": "list_directory", "args": {"location": loc}, "result": res}], "success": ok}
        return {"response": res.get("error", f"Could not list {loc}."), "steps": [{"tool": "list_directory", "args": {"location": loc}, "result": res}], "success": False}

    if re.match(
        r"^(?:(?:please|can\s+you|could\s+you)\s+)?(?:(?:what\s+is|what's|show|show\s+me|tell\s+me)\s+)?(?:my\s+)?ip\s+address\b"
        r"|^(?:(?:please|can\s+you|could\s+you)\s+)?(?:what\s+is|what's|show|show\s+me|tell\s+me)\s+(?:my\s+)?ip\b",
        p_clean,
    ):
        net = agent.execute_tool("get_network_info", {})
        return {"response": f"Device: {net.get('hostname')}, Local IP: {net.get('local_ip')}.", "steps": [{"tool": "get_network_info", "args": {}, "result": net}], "success": True}

    if re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?(?:what(?:'s|\s+is)|how\s+much|check|show|tell\s+me)\s+(?:my\s+)?(?:storage|disk\s+space|free\s+space|hard\s+drive|drive\s+space)\b|^(?:storage|disk\s+space|free\s+space|hard\s+drive|drive\s+space)\b", p_clean):
        telem = agent.execute_tool("get_system_telemetry", {})
        free_gb = telem.get("disk_free_gb") if isinstance(telem, dict) else None
        total_gb = telem.get("disk_total_gb") if isinstance(telem, dict) else None
        if free_gb is None or total_gb is None:
            return {"response": "Could not read drive telemetry.", "steps": [{"tool": "get_system_telemetry", "args": {}, "result": telem}], "success": False}
        return {"response": f"Primary drive has {free_gb} GB free out of {total_gb} GB.", "steps": [{"tool": "get_system_telemetry", "args": {}, "result": telem}], "success": True}

    if re.search(r"^(?:what\s+(?:app|window)\s+is\s+(?:open|active|focused)|current\s+window|active\s+window)$", p_clean):
        win = agent.execute_tool("get_active_window", {})
        title = win.get("title") or "Unknown"
        proc = win.get("process_name") or win.get("app_name") or ""
        label = f"{title} ({proc})" if proc else title
        return {"response": f"Current active window: {label}.", "steps": [{"tool": "get_active_window", "args": {}, "result": win}], "success": bool(win.get("success", True))}

    if re.search(r"\b(?:what\s+(?:is|apps\s+are)\s+running|running\s+(?:apps|windows|tasks)|active\s+windows|show\s+tasks)\b", p_clean):
        wins = agent.execute_tool("get_running_windows", {})
        summary = ", ".join(wins[:8]) if wins else "No top-level windows detected."
        return {"response": f"Active windows: {summary}.", "steps": [{"tool": "get_running_windows", "args": {}, "result": {"windows": wins}}], "success": True}

    power_rules = (
        (r"\b(restart|reboot)\s+(?:the\s+|my\s+)?(?:pc|computer|system|windows)\b", {"action": "restart", "delay_sec": 10}, "Could not schedule a reboot."),
        (r"\b(shut\s*down|power\s+off)\s+(?:the\s+|my\s+)?(?:pc|computer|system|windows)\b", {"action": "shutdown", "delay_sec": 15}, "Could not schedule shutdown."),
        (r"\b(sleep|suspend)\s+(?:the\s+|my\s+)?(?:pc|computer|system|windows)\b", {"action": "sleep"}, "Could not put the system to sleep."),
    )
    for pat, p_args, err_default in power_rules:
        if re.search(pat, p_clean):
            res = agent.execute_tool("system_power", p_args)
            msg = res.get("message") or res.get("error") or err_default
            return {"response": msg, "steps": [{"tool": "system_power", "args": p_args, "result": res}], "success": res.get("success", False)}

    if re.search(r"^(?:(?:please|can\s+you|could\s+you)\s+)?(?:cancel|abort|stop)\s+(?:the\s+)?(?:shutdown|restart|reboot)\b", p_clean):
        return exec_tool_step(agent, "system_power", {"action": "cancel"}, "Shutdown aborted.")
    return None


def _match_whatsapp_and_launch(agent: Any, p_clean: str) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Returns ``(result_or_none, handled_stop)`` where ``handled_stop=True`` forces ``return None``."""
    if p_clean in {"send", "send message", "send a message"}:
        return {"response": "Tell me the message to send. Use: send message to NAME saying TEXT.", "steps": [], "success": False}, True

    wa_send = re.match(
        r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
        r"(?:send\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|messg|mesg|text)\s+(?:to\s+)?|whatsapp\s+(?:to\s+)?|message\s+(?:to\s+)?|text\s+(?:to\s+)?)"
        r"(.+?)\s+(?:saying|telling(?:\s+(?:her|him|them))?|with(?:\s+(?:the\s+)?text)?)\s+(.+)$",
        p_clean,
    )
    wa_rev = None if wa_send else re.match(
        r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
        r"send\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|messg|mesg|text)\s+"
        r"(?:saying|telling(?:\s+(?:her|him|them))?|with(?:\s+(?:the\s+)?text)?)\s+(.+?)\s+to\s+(.+)$",
        p_clean,
    )
    wa_pfirst = None if (wa_send or wa_rev) else re.match(
        r"^(?:(?:please|can\s+you|could\s+you)\s+)?"
        r"(?:send\s+(?!(?:a|an|the|this|that|it|my)\b)(.+?)\s+(?:a\s+)?(?:whatsapp\s+)?(?:message|msg|messg|mesg|text)\s+(?:(?:saying|telling)\s+)?|send\s+(?:in|on)\s+whatsapp\s+to\s+(.+?)\s+(?:saying|telling)\s+|whatsapp\s+(.+?)\s+(?:saying|telling)\s+)(.+)$",
        p_clean,
    )
    wa_follow = None
    if not wa_send and not wa_rev and not wa_pfirst and agent.last_whatsapp_contact:
        wa_follow = re.match(
            r"^send\s+(?:(?:her|him|them)\s+)?(?:"
            r"another\s+(?:one\s+)?(?:saying\s+)?|"
            r"(?:another\s+)?(?:message|msg|messg|mesg)\s+(?:saying\s+)?|"
            r"(?:a\s+)?(?:message|msg|messg|mesg|text)\s+(?:saying|with(?:\s+(?:the\s+)?text)?)\s+"
            r")(.+)$",
            p_clean,
        )
    wa_bare = None
    if not (wa_send or wa_rev or wa_pfirst or wa_follow):
        cand = re.match(r"^(?:(?:please|can\s+you|could\s+you)\s+)?send\s+([a-z][a-z0-9._'-]{1,30})\s+(.+)$", p_clean)
        if cand and cand.group(1) not in agent.WHATSAPP_SEND_STOPWORDS:
            wa_bare = cand

    if wa_send or wa_rev or wa_pfirst or wa_follow or wa_bare:
        if wa_send:
            contact, message = wa_send.group(1).strip(), wa_send.group(2).strip()
        elif wa_rev:
            message, contact = wa_rev.group(1).strip(), wa_rev.group(2).strip()
        elif wa_pfirst:
            contact = (wa_pfirst.group(1) or wa_pfirst.group(2) or wa_pfirst.group(3) or "").strip()
            message = wa_pfirst.group(4).strip()
        elif wa_bare:
            contact, message = wa_bare.group(1).strip(), wa_bare.group(2).strip()
        else:
            contact, message = agent.last_whatsapp_contact, wa_follow.group(1).strip()

        contact = re.sub(r"^(?:the|my)\s+", "", contact).strip()
        if contact.lower() in agent.WHATSAPP_CONTACT_PLACEHOLDERS:
            if agent.last_whatsapp_contact:
                contact = agent.last_whatsapp_contact
            else:
                return {"response": "Who should I send that to? Say the contact name.", "steps": [], "success": False}, True
        message = re.sub(r"\s+(?:in|on)\s+whatsapp$", "", message, flags=re.IGNORECASE).strip()
        if agent._has_contextual_whatsapp_token(contact) and not wa_follow:
            return None, True
        if agent._should_defer_for_pending_whatsapp_selection(contact, is_followup=bool(wa_follow)):
            return None, True

        send_args = {"contact_name": contact, "message": message}
        if getattr(agent, "confirmation_callback", None) is not None:
            res = agent.execute_tool("send_whatsapp_message", send_args)
        else:
            agent._grant_fast_path_confirmation = True
            try:
                res = agent.execute_tool("send_whatsapp_message", send_args)
            finally:
                agent._grant_fast_path_confirmation = False
        if isinstance(res, dict) and res.get("success"):
            agent.last_whatsapp_contact = res.get("contact") or contact
        msg, ok = agent._reply(res, f"Sent WhatsApp message to {contact}.")
        return {"response": msg, "steps": [{"tool": "send_whatsapp_message", "args": send_args, "result": res}], "success": ok}, True

    wa_implicit = re.match(r"^(?:go\s+to|select)\s+(.+)$", p_clean)
    if wa_implicit and app_routing.current_workspace()["kind"] == "whatsapp":
        contact = wa_implicit.group(1).strip()
        tp = tools.resolve_system_target(contact)
        if (
            1 <= len(contact.split()) <= 4
            and not contact.endswith((" chat", " chats", " conversation"))
            and not agent._has_contextual_whatsapp_token(contact)
            and not bool(tp and tp.exists())
        ):
            res = agent.execute_tool("open_whatsapp_chat", {"contact_name": contact})
            if isinstance(res, dict) and res.get("success"):
                agent.last_whatsapp_contact = res.get("contact") or contact
            return {
                "response": (res.get("message") if isinstance(res, dict) else None)
                or (res.get("error") if isinstance(res, dict) else None)
                or f"Could not find WhatsApp chat '{contact}'.",
                "steps": [{"tool": "open_whatsapp_chat", "args": {"contact_name": contact}, "result": res}],
                "success": (res.get("success", False) if isinstance(res, dict) else False),
            }, True

    wa_search = re.match(r"^(?:search|find)\s+(?:for\s+)?(.+?)\s+(?:in|on)\s+whatsapp$", p_clean)
    if wa_search:
        query = wa_search.group(1).strip()
        if agent._has_contextual_whatsapp_token(query):
            return None, True
        res = agent.execute_tool("search_contacts", {"query": query})
        return {
            "response": (res.get("message") if isinstance(res, dict) else None)
            or (res.get("error") if isinstance(res, dict) else None)
            or f"Searched WhatsApp for '{query}'.",
            "steps": [{"tool": "search_contacts", "args": {"query": query}, "result": res}],
            "success": (res.get("success", False) if isinstance(res, dict) else False),
        }, True

    wa_chat = re.match(r"^(?:go\s+to|open|show|select)\s+(?:the\s+)?(.+?)\s+(?:whatsapp\s+)?chat$", p_clean)
    if wa_chat:
        contact = wa_chat.group(1).strip()
        if agent._has_contextual_whatsapp_token(contact):
            return None, True
        res = agent.execute_tool("open_whatsapp_chat", {"contact_name": contact})
        if isinstance(res, dict) and res.get("success"):
            agent.last_whatsapp_contact = res.get("contact") or contact
        return {
            "response": (res.get("message") if isinstance(res, dict) else None)
            or (res.get("error") if isinstance(res, dict) else None)
            or f"Could not open WhatsApp chat '{contact}'.",
            "steps": [{"tool": "open_whatsapp_chat", "args": {"contact_name": contact}, "result": res}],
            "success": (res.get("success", False) if isinstance(res, dict) else False),
        }, True

    drive_direct = re.search(
        r"^(?:(?:go\s+to|open|navigate\s+to|show\s+me)\s+)?(?:the\s+)?([a-zA-Z])\s+(?:drive|disk)$"
        r"|^(?:(?:go\s+to|open|navigate\s+to|show\s+me)\s+)?(?:the\s+)?(?:drive|disk)\s+([a-zA-Z])$"
        r"|^([a-zA-Z]):\\?$",
        p_clean,
    )
    if drive_direct:
        letter = (drive_direct.group(1) or drive_direct.group(2) or drive_direct.group(3)).upper()
        return exec_tool_step(agent, "open_folder", {"folder_path": f"{letter}:\\"}, f"Opened {letter} drive in File Explorer."), True

    wa_chat_with = re.match(r"^(?:open|show|go\s+to|select)\s+(?:the\s+)?(?:whatsapp\s+)?chat\s+with\s+(.+)$", p_clean)
    if wa_chat_with:
        contact = wa_chat_with.group(1).strip()
        if agent._has_contextual_whatsapp_token(contact):
            return None, True
        res = agent.execute_tool("open_whatsapp_chat", {"contact_name": contact})
        if isinstance(res, dict) and res.get("success"):
            agent.last_whatsapp_contact = res.get("contact") or contact
        return {
            "response": (res.get("message") if isinstance(res, dict) else None)
            or (res.get("error") if isinstance(res, dict) else None)
            or f"Could not open WhatsApp chat '{contact}'.",
            "steps": [{"tool": "open_whatsapp_chat", "args": {"contact_name": contact}, "result": res}],
            "success": (res.get("success", False) if isinstance(res, dict) else False),
        }, True

    if not agent._should_route_to_whatsapp_agent(p_clean):
        nav = re.match(r"^(?:go to|navigate to|visit|open up|open|launch|start|take me to|show me|bring up)\s+(?:the\s+)?(?:my\s+)?(.+)", p_clean)
        if nav:
            target = tools.clean_app_target(nav.group(1).strip())
            if (re.search(r"\b(?:repo|repository|rappo|reppo)\b", target)
                    and not re.search(r"\b(?:local|folder|directory|disk|drive|explorer)\b|[a-z]:\\", target)):
                # Unresolved web repositories must not use fuzzy folder aliases.
                return None, True
            if target in {"the", "a", "an"}:
                return {"response": "I did not catch which application or chat you want to open.", "steps": [], "success": False}, True
            if any(c in target for c in (" and ", ", and ", ", go to ", ", open ", "then ", "what files are inside", "tell me what", "click")):
                return None, True
            if len(target.split()) > 5 and not (target.startswith("http") or any(target.endswith(ext) for ext in (".com", ".org", ".net", ".io"))):
                return None, True
            resolved_p = None if target in app_routing.COMMON_APPS else tools.resolve_system_target(target)
            if resolved_p and resolved_p.exists():
                folder_name = resolved_p.name or str(resolved_p)
                return exec_tool_step(agent, "open_folder", {"folder_path": str(resolved_p)}, f"Opened {folder_name} in File Explorer."), True
            return exec_tool_step(agent, "launch_application", {"app_name": target}, f"Opening {target}."), True

    if not p_clean.startswith(("create ", "delete ")):
        if any(kw in p_clean for kw in ("folder", "directory", "drive")) or p_clean in {"codehub", "tars"}:
            resolved_p = tools.resolve_system_target(p_clean)
            if resolved_p and resolved_p.exists():
                folder_name = resolved_p.name or str(resolved_p)
                return exec_tool_step(agent, "open_folder", {"folder_path": str(resolved_p)}, f"Opened {folder_name} in File Explorer."), True

    kill_m = re.match(r"^(?:kill|terminate)\s+(?:the\s+)?(?:app\s+)?(.+)", p_clean)
    if kill_m:
        proc_target = kill_m.group(1).strip()
        return exec_tool_step(agent, "kill_process", {"process_name": proc_target}, f"Terminated {proc_target}."), True
    return None, False


def _match_math_wiki_spotify_tail(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    p_calc = p_clean.replace("times", "*").replace("divided by", "/").replace("plus", "+").replace("minus", "-").replace("x", "*")
    math_m = re.match(r"^(?:calculate|what is|compute)\s+([0-9\s\+\-\*\/\(\)\.\%]+)", p_calc)
    if math_m:
        from core.brain import safe_math_eval

        val = safe_math_eval(math_m.group(1))
        if val is not None:
            return {"response": f"The answer is {val}.", "steps": [], "success": True}

    if not agent._should_route_to_whatsapp_agent(p_clean):
        sm = re.search(r"^(?:search\s+for|search\s+web\s+for|search\s+youtube\s+for|search|google)\s+(.+)", p_clean)
        if sm:
            raw_query = sm.group(1).strip(" ?.")
            engine = "youtube" if "youtube" in p_clean else "google"
            return exec_tool_step(agent, "smart_search", {"query": raw_query, "engine": engine}, f"Searching for '{raw_query}'.", use_res_message_first=True)

    info_m = re.match(r"^(?:who is|what is|where is|define)\s+([a-zA-Z0-9\s\.\-_]{1,50})$", p_clean)
    if info_m:
        query = info_m.group(1).strip(" ?.")
        if len(query.split()) <= 4 and not any(w in query for w in ("best", "should", "how", "why", "my", "your")):
            answer = tools.get_free_knowledge(query)
            if answer:
                summary = answer[:250] + ("..." if len(answer) > 250 else "")
                return {"response": summary, "steps": [{"tool": "get_free_knowledge", "args": {"query": query}, "result": {"answer": summary}}], "success": True}

    sp = re.match(r"^(?:play|play me|put on)\s+(?:a\s+)?(?:song\s+(?:named|called)\s+)?(.+?)(?:\s+(?:on|in|from)\s+spotify)?$", p_clean)
    if sp and ("spotify" in p_clean or "song" in p_clean):
        song = sp.group(1).strip().strip('"\'').strip()
        if song and len(song.split()) <= 8:
            steps: List[Dict[str, Any]] = []
            res = agent.execute_tool("launch_application", {"app_name": "spotify"})
            steps.append({"tool": "launch_application", "args": {"app_name": "spotify"}, "result": res})
            if not (isinstance(res, dict) and res.get("success")):
                msg, _ = agent._reply(res, "Could not open Spotify.")
                return {"response": msg, "steps": steps, "success": False}
            time.sleep(2.5)
            res = agent.execute_tool("focus_window", {"title_or_process": "spotify"})
            steps.append({"tool": "focus_window", "args": {"title_or_process": "spotify"}, "result": res})
            if not (isinstance(res, dict) and res.get("success")):
                msg, _ = agent._reply(res, "Opened Spotify, but could not focus its window.")
                return {"response": msg, "steps": steps, "success": False}
            time.sleep(0.5)
            res = agent.execute_tool("press_keys", {"keys": ["ctrl", "k"]})
            steps.append({"tool": "press_keys", "args": {"keys": ["ctrl", "k"]}, "result": res})
            time.sleep(0.5)
            res = agent.execute_tool("smart_type", {"text": song, "press_enter": True})
            steps.append({"tool": "smart_type", "args": {"text": song, "press_enter": True}, "result": res})
            msg, ok = agent._reply(res, f"Searching Spotify for {song}.")
            return {"response": msg, "steps": steps, "success": ok}

    if re.search(r"^(?:click|tap|open|view)\s+(?:that|the|this)\s+(?:image|photo|picture|media)$", p_clean):
        return exec_tool_step(agent, "smart_click", {"target": "image"}, "Clicked the image.")

    if re.search(r"^(?:what|which)\s+(?:message|msg|text)\s+(?:did\s+you\s+send|was\s+sent|sent)(?:\s+.*)?$", p_clean) or p_clean in {
        "what message did you send", "what did you send", "what message sent"
    }:
        try:
            pref = agent.memory.get_user_preference("last_whatsapp_message") if getattr(agent, "memory", None) else None
        except Exception:
            pref = None
        if isinstance(pref, dict) and (pref.get("message") or pref.get("contact")):
            contact = pref.get("contact") or "the contact"
            message = pref.get("message") or "(unknown)"
            ver = pref.get("verification")
            extra = " (delivery unconfirmed)" if ver == "UNCONFIRMED" else " (delivery failed)" if ver == "FAILED" else ""
            return {"response": f"I sent '{message}' to {contact}{extra}.", "steps": [], "success": True}
        return {"response": "I don't have a record of a recently sent WhatsApp message.", "steps": [], "success": True}

    if (not agent._should_defer_for_pending_whatsapp_selection("first one", is_followup=True)
        and any("whatsapp" in str(t).lower() for t in tools.get_running_windows())) and p_clean in {
        "open the first one", "first one", "open first", "open first chat",
        "first chat", "open first result", "first result", "open first one chat",
    }:
        return exec_tool_step(agent, "open_whatsapp_chat", {"contact_name": "first one"},
                              "Could not verify the selected WhatsApp conversation.")

    if any("whatsapp" in str(t).lower() for t in tools.get_running_windows()):
        contact_cand = re.sub(r"\s+chat$", "", p_clean).strip()
        if (
            1 <= len(contact_cand.split()) <= 3
            and re.fullmatch(r"[a-z][a-z0-9._' -]{1,40}", contact_cand)
            and contact_cand not in agent.WHATSAPP_SEND_STOPWORDS
            and not agent._has_contextual_whatsapp_token(contact_cand)
            and not agent._should_defer_for_pending_whatsapp_selection(contact_cand)
            and not any(word in {
                "get", "list", "open", "close", "launch", "start", "stop", "send",
                "search", "find", "click", "press", "type", "read", "show", "go",
                "system", "telemetry", "application", "applications", "window",
                "file", "folder", "drive", "brave", "chrome", "notepad",
            } for word in contact_cand.split())
        ):
            res = agent.execute_tool("open_whatsapp_chat", {"contact_name": contact_cand})
            if isinstance(res, dict) and res.get("success"):
                agent.last_whatsapp_contact = res.get("contact") or contact_cand
            return {
                "response": (res.get("message") if isinstance(res, dict) else None)
                or (res.get("error") if isinstance(res, dict) else None)
                or f"Could not find WhatsApp chat '{contact_cand}'.",
                "steps": [{"tool": "open_whatsapp_chat", "args": {"contact_name": contact_cand}, "result": res}],
                "success": (res.get("success", False) if isinstance(res, dict) else False),
            }
    return None


def _match_github_navigation(agent: Any, p_clean: str) -> Optional[Dict[str, Any]]:
    """Resolve web repository intent before fuzzy local-folder aliases."""
    if re.search(r"\b(?:local|folder|directory|disk|drive|explorer)\b|[a-z]:\\", p_clean):
        return None
    command = re.fullmatch(
        r"(?:go to|navigate to|visit|open up|open|take me to|show me)\s+"
        r"(?:(?:the|my)\s+)?(.+?)(?:\s+(?:on|in)\s+github)?", p_clean)
    if not command:
        return None
    target = command.group(1)
    repo = "https://github.com/Shafyydev/TARS-AI-Desktop-Assistant"
    if re.fullmatch(r"(?:github\s+)?tars(?: ai desktop assistant)?\s+(?:repo|repository|rappo|reppo)", target):
        return exec_tool_step(agent, "browser_navigate", {"url": repo},
                              "Requested the TARS repository on GitHub.", use_res_message_first=True)
    context = getattr(getattr(agent, "orchestrator", None), "context", {})
    last = context.get("last_browser_requested_url") or context.get("last_browser_url") or ""
    parts = urlsplit(last)
    if parts.hostname not in {"github.com", "www.github.com"}:
        return None
    if target in {"repo", "repository", "tars repo", "tars repository"}:
        destination = repo
    elif target in {"pull requests", "pull request", "prs"}:
        segments = parts.path.strip("/").split("/")
        destination = (f"https://github.com/{segments[0]}/{segments[1]}/pulls"
                       if len(segments) >= 2 else "https://github.com/pulls")
    else:
        return None
    return exec_tool_step(agent, "browser_navigate", {"url": destination},
                          "Requested GitHub navigation.", use_res_message_first=True)


def execute_fast_path(agent: Any, prompt: str) -> Optional[Dict[str, Any]]:
    """Evaluates zero-cost local fast paths in deterministic priority order."""
    p_clean = normalize_fast_path_prompt(prompt)
    if _NEW_TAB_COMMAND.fullmatch(p_clean):
        return exec_tool_step(agent, "smart_click", {"target": "new tab"}, "Opened a new tab.")
    site_answer = app_routing.answer_site_question(p_clean)
    if site_answer is not None:
        return {"response": site_answer, "steps": [], "success": True}
    # Explicit GitHub follow-ups keep their existing repository context.
    hit = _match_github_navigation(agent, p_clean)
    if hit is not None:
        return hit
    # Keep original URL casing for direct web opens (paths can be case-sensitive).
    action = app_routing.route(p_clean)
    if action is not None:
        tool, args, response = action
        if tool == "browser_navigate" and args["url"] in p_clean:
            original_url = re.search(re.escape(args["url"]), prompt, flags=re.IGNORECASE)
            if original_url:
                args["url"] = original_url.group()
        result = exec_tool_step(agent, tool, args, response)
        if tool == "open_whatsapp_chat" and result["success"]:
            agent.last_whatsapp_contact = result["steps"][0]["result"].get("contact") or args["contact_name"]
        return result
    for fn in (
        lambda: _match_whatsapp_launch_and_click(agent, p_clean),
        lambda: _match_compound_chains(agent, p_clean),
        lambda: _match_small_talk(agent, p_clean),
        lambda: _match_gui_input(agent, p_clean),
        lambda: _match_windows_display_telemetry(agent, p_clean),
        lambda: _match_volume_search_media_terminal(agent, p_clean),
        lambda: _match_time_memory_vision_timers_ws(agent, prompt, p_clean),
        lambda: _match_files_network_power(agent, p_clean),
    ):
        hit = fn()
        if hit is not None:
            return hit

    wa_res, stop = _match_whatsapp_and_launch(agent, p_clean)
    if stop:
        return wa_res
    return _match_math_wiki_spotify_tail(agent, p_clean)
