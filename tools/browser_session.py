"""Reuse visible desktop browsers without launching an automation profile.

Native navigation is a fallback when the user's browser has no CDP endpoint.
All keystrokes require the chosen browser HWND to be foreground-verified.
"""
import time
import urllib.parse

BROWSER_PROCESSES = {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "vivaldi.exe", "opera.exe"}
_last_hwnd = None


def visible_browsers():
    import psutil
    import win32gui
    import win32process
    windows = []
    foreground = win32gui.GetForegroundWindow()

    def collect(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or not win32gui.GetWindowText(hwnd):
            return
        if win32gui.GetClassName(hwnd) not in {"Chrome_WidgetWin_1", "MozillaWindowClass"}:
            return
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            process = psutil.Process(pid).name().lower()
            if process in BROWSER_PROCESSES:
                windows.append({"hwnd": hwnd, "title": win32gui.GetWindowText(hwnd),
                                "process": process, "foreground": hwnd == foreground})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    win32gui.EnumWindows(collect, None)
    return windows


def choose_browser(windows):
    if not windows:
        raise RuntimeError("No visible browser is open. Open Brave and retry; no separate automation browser was launched.")
    return (next((w for w in windows if w["foreground"]), None)
            or next((w for w in windows if w["hwnd"] == _last_hwnd), None)
            or next((w for w in windows if w["process"] == "brave.exe"), None)
            or windows[0])


def _assert_foreground(window):
    import psutil
    import win32gui
    import win32process
    hwnd = win32gui.GetForegroundWindow()
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    if hwnd != window["hwnd"] or psutil.Process(pid).name().lower() not in BROWSER_PROCESSES:
        raise RuntimeError("Browser focus was not verified. No further input was sent.")


def focus_browser():
    global _last_hwnd
    from tools import gui_tools
    window = choose_browser(visible_browsers())
    if not window["foreground"]:
        result = gui_tools.focus_window(window["title"])
        if not result.get("success"):
            raise RuntimeError(result.get("error") or "Could not focus the existing browser.")
    _assert_foreground(window)
    _last_hwnd = window["hwnd"]
    return window


def _uia_window(window):
    from pywinauto import Desktop
    return Desktop(backend="uia").window(handle=window["hwnd"])


def _address(window):
    try:
        for edit in _uia_window(window).descendants(control_type="Edit"):
            name = str(edit.element_info.name or "").casefold()
            aid = str(edit.element_info.automation_id or "").casefold()
            if ("address and search" in name or "search or enter address" in name
                    or ("search with" in name and "address" in name)
                    or aid in {"addressandsearchbar", "urlbar-input", "omnibox"}):
                value = edit.get_value()
                if isinstance(value, str) and value.strip():
                    return value.strip()
    except Exception:
        pass
    return None


def navigate(url, new_tab=False):
    from tools import gui_tools
    from tools.interaction_tools import copy_to_clipboard
    clean = url.strip()
    parsed = urllib.parse.urlsplit(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only HTTP/HTTPS browser navigation is supported.")
    window = focus_browser()

    def keys(values):
        _assert_foreground(window)
        result = gui_tools.press_keys(values)
        if not result.get("success"):
            raise RuntimeError(result.get("error") or "Browser keyboard input failed.")

    if new_tab:
        keys(["ctrl", "t"])
    keys(["ctrl", "l"])
    if not copy_to_clipboard(clean):
        raise RuntimeError("Could not prepare the URL for the current browser tab.")
    keys(["ctrl", "v"])
    keys(["enter"])
    time.sleep(0.15)
    observed = _address(window)
    return {"success": True, "url": observed, "requested_url": clean,
            "navigation_verified": bool(observed and observed.rstrip("/") == clean.rstrip("/")),
            "method": "existing_browser:new_tab" if new_tab else "existing_browser:current_tab",
            "hwnd": window["hwnd"],
            "message": "Requested navigation in the existing browser's " + ("new tab." if new_tab else "current tab.")}


def read_page(selector=None):
    if selector not in (None, "body"):
        raise RuntimeError("CSS selectors need a connected browser. Use get_ui_elements/click_ui_element on the existing visible browser; do not launch another browser.")
    window = focus_browser()
    docs = []
    for doc in _uia_window(window).descendants(control_type="Document"):
        try:
            rect = doc.rectangle()
            if doc.is_visible() and rect.width() > 0 and rect.height() > 0:
                docs.append((rect.width() * rect.height(), doc))
        except Exception:
            continue
    if not docs:
        raise RuntimeError("The current page does not expose readable accessibility content. Use the visible desktop tools; no new browser was opened.")
    document = max(docs, key=lambda item: item[0])[1]
    lines, seen = [], set()
    for element in document.descendants()[:800]:
        try:
            if element.element_info.control_type not in {"Text", "Hyperlink"} or not element.is_visible():
                continue
            text = str(element.element_info.name or "").strip()
            if text and text not in seen:
                seen.add(text)
                lines.append(text)
        except Exception:
            continue
    text = "\n".join(lines)[:2000]
    if not text:
        raise RuntimeError("No readable text was exposed by the current browser page.")
    return {"success": True, "text": text, "url": _address(window), "title": window["title"],
            "hwnd": window["hwnd"], "method": "existing_browser:accessibility"}
