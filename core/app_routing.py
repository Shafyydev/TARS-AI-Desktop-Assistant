"""Interpret app-relative commands against the current foreground workspace."""
import re
from urllib.parse import urlsplit

from tools import interaction_tools
from tools.browser_tab_policy import is_new_tab_url, site_key, site_label
from tools.os_tools import COMMON_APPS


_SEARCH = re.compile(r"(?:search|find)(?:\s+(?:for\s+)?(.+))?$")
_NAVIGATE = re.compile(r"(go to|navigate to|visit|take me to|open)(?:\s+the)?\s+(.+)$")
_LOCAL = re.compile(r"\b(?:local|folder|directory|drive|disk|file explorer)\b|^[a-z]:|^\\\\")
_FOLLOW_UP = re.compile(r"^(?:search|find|read|reply)\b")
_OTHER_DESTINATION = re.compile(
    r"\b(?:on|in|using|to|open|launch|switch to)\s+(?:the\s+)?"
    r"(?:browser|brave|chrome|edge|firefox|youtube|google|web|gmail|file explorer|terminal)\b"
)
_SITE_ALIASES = {"aws": "https://aws.amazon.com/", "amazon web services": "https://aws.amazon.com/",
                 "google drive": "https://drive.google.com/", "elevenlabs": "https://elevenlabs.io/",
                 "eleven labs": "https://elevenlabs.io/", "11 labs": "https://elevenlabs.io/"}


def current_workspace():
    return interaction_tools.get_active_workspace()


def answer_site_question(text):
    """Answer a simple current-site question using browser state alone."""
    match = re.fullmatch(r"(?:so\s+)?(?:is\s+(?:this|it)|it's|it is|(?:am i|are we)\s+(?:on|in))\s+(.+)", text)
    if not match:
        return None
    target = match.group(1).removesuffix(" website").removesuffix(" site")
    expected = _SITE_ALIASES.get(target) or interaction_tools.SITE_HOMEPAGES.get(target)
    if not expected and re.fullmatch(r"(?:www\.)?[a-z0-9.-]+\.[a-z]{2,}", target):
        expected = target
    if not expected:
        return None
    workspace = current_workspace()
    current = workspace.get("url") if workspace.get("kind") == "browser" else None
    if is_new_tab_url(current):
        return "You're on a new tab."
    if site_key(current) == site_key(expected) and current:
        return f"Yes, you're on {site_label(expected)}."
    if site_label(current):
        return f"You're on {site_label(current)}."
    return "I couldn't verify the current website."


def scoped_whatsapp_follow_up(text, workspace):
    """Limit ambiguous chat actions to WhatsApp when it owns the foreground."""
    return (workspace.get("kind") == "whatsapp" and bool(_FOLLOW_UP.search(text))
            and not _LOCAL.search(text) and not _OTHER_DESTINATION.search(text)
            and not re.search(r"\b(?:email|website|https?://|screen|settings)\b", text)
            and not (text.startswith("open ") and text[5:] in COMMON_APPS))


def permits_whatsapp_contact_action(text, workspace, state=None):
    """Require present-turn contact intent; old chat state alone is not intent."""
    text = text.strip().lower()
    action = re.search(r"\b(?:open|show|go|search|find|select|click|read|send|message|text|reply|check|list|view|launch|start)\b", text)
    if action and re.search(r"\b(?:whatsapp|chat|chats|conversation|contact|contacts)\b", text):
        return True
    if re.match(r"^(?:please\s+)?(?:send|message|text|reply|msg)\b", text):
        return True
    if workspace.get("kind") != "whatsapp":
        return False
    if re.match(r"^(?:please\s+)?(?:search|find)\b", text):
        return True
    return bool(getattr(state, "search_results", None) and re.fullmatch(
        r"(?:open\s+|select\s+)?(?:the\s+)?(?:first|second|third|last|other)(?:\s+(?:one|result))?[.!?]*", text))


def route(text):
    """Return a tool call for an in-app command, or defer to explicit command routes."""
    search = _SEARCH.fullmatch(text)
    if search:
        query = search.group(1) or ""
        if explicit := re.fullmatch(r"(?:google|web)\s+(?:for\s+)?(.+)|(.+?)\s+(?:on|in)\s+(?:google|the web)", query):
            return "smart_search", {"query": explicit.group(1) or explicit.group(2), "engine": "google"}, "Searching Google."
        if (re.search(r"\b(?:on|in)\s+(?:youtube|whatsapp|google|the web|a new tab|new tab)\b", query)
                or re.match(r"(?:youtube|google|web|whatsapp)(?:\s|$)", query)
                or re.search(r"^(?:files|folders)\b|\bin file explorer\b", query)
                or re.search(r"\b(?:and|then)\s+(?:click|open|tell|list|search)\b", query)):
            return None
        scope = current_workspace()
        if scope["kind"] == "whatsapp" and query:
            return "search_contacts", {"query": query}, "Searched WhatsApp."
        if scope["kind"] in {"whatsapp", "browser", "explorer"} or text.startswith("search"):
            args = {"query": query, "engine": "active"}
            if scope.get("hwnd"):
                args["expected_hwnd"] = scope["hwnd"]
            if scope.get("url"):
                args["expected_url"] = scope["url"]
            return "smart_search", args, "Search box ready."
        return None

    nav = _NAVIGATE.fullmatch(text)
    if not nav:
        return None
    _, target = nav.groups()
    if (target in COMMON_APPS or target.endswith((" tab", " window", " chat", " conversation", " settings", " app"))
            or re.search(r"\b(?:and|then)\s+(?:click|open|go|search|tell|list|play)\b", target)):
        return None
    if target.startswith(("http://", "https://")) or re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}(?:[/?#]\S*)?", target):
        try:
            url = urlsplit(target if "://" in target else f"https://{target}")
        except ValueError:
            return None
        if url.hostname and not url.username and not re.search(r"\s", target):
            return "browser_navigate", {"url": target}, "Opening the website."
        return None
    if _LOCAL.search(target) and target not in {"drive", "google drive"}:
        return None
    # Preserve existing repository and browser-relative pull request routing.
    if re.search(r"\b(?:github|repo|repository|rappo|reppo|pull requests?|prs)\b", target):
        return None
    named = target.removesuffix(" website").removesuffix(" site")
    destination = _SITE_ALIASES.get(named) or interaction_tools.SITE_HOMEPAGES.get(named)
    if destination and named != "whatsapp":
        return "browser_navigate", {"url": destination}, f"Opening {named}."
    if target in {"back", "forward", "home", "top", "bottom", "start menu"}:
        return None
    scope = current_workspace()
    if scope["kind"] == "browser":
        return "browser_search", {"query": target, "engine": "google"}, f"Searching for {target}."
    return None
