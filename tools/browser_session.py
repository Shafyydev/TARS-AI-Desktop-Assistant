"""Reuse visible desktop browsers without launching an automation profile.

Native navigation is a fallback when the user's browser has no CDP endpoint.
All keystrokes require the chosen browser HWND to be foreground-verified.
"""
import time
import urllib.parse
import math
from tools.browser_tab_policy import site_key, site_label, is_dashboard_url, is_new_tab_url, navigation_message
from tools.youtube_controls import video_id, choose_video

BROWSER_PROCESSES = {"brave.exe", "chrome.exe", "msedge.exe", "firefox.exe", "vivaldi.exe", "opera.exe"}
_last_hwnd = None
_site_tabs = {}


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


def _in_browser_chrome(element):
    try:
        parent = element.parent()
        for _ in range(20):
            kind = parent.element_info.control_type
            if kind == "Document":
                return False
            if kind == "Window":
                return True
            parent = parent.parent()
    except Exception:
        pass
    return False


def _address(window):
    try:
        for edit in _uia_window(window).descendants(control_type="Edit"):
            name = str(edit.element_info.name or "").casefold()
            aid = str(edit.element_info.automation_id or "").casefold()
            if _in_browser_chrome(edit) and ("address and search" in name or "search or enter address" in name
                    or ("search with" in name and "address" in name)
                    or aid in {"addressandsearchbar", "urlbar-input", "omnibox"}):
                value = edit.get_value()
                if isinstance(value, str) and value.strip():
                    return value.strip()
    except Exception:
        pass
    return None


def _browser_tabs(window):
    """Browser chrome tabs only; exclude tab roles exposed by web documents."""
    result = []
    try:
        for tab in _uia_window(window).descendants(control_type="TabItem"):
            if _in_browser_chrome(tab):
                result.append(tab)
    except Exception:
        pass
    return result


def active_page_url(hwnd):
    """Read the current browser address without changing focus or tabs."""
    if not hwnd:
        return None
    window = {"hwnd": hwnd}
    try:
        _assert_foreground(window)
        url = _address(window)
        if not url:
            # Chromium can leave the address bar empty on its own new-tab page.
            document_url = _value(_visible_document(window))
            if is_new_tab_url(document_url):
                url = document_url
        _assert_foreground(window)
        return url
    except Exception:
        return None


def _tab_id(tab):
    return tuple(tab.element_info.runtime_id)


def _select_tab(window, tab):
    _assert_foreground(window)
    tab.select()
    time.sleep(0.08)
    _assert_foreground(window)
    if not tab.is_selected():
        raise RuntimeError("Could not verify the requested browser tab selection.")


def _confirm_new_tab(window, previous_ids):
    for _ in range(8):
        time.sleep(0.1)
        _assert_foreground(window)
        tabs = _browser_tabs(window)
        if (previous_ids and not is_dashboard_url(_address(window))
                and any(tab.is_selected() and _tab_id(tab) not in previous_ids for tab in tabs)):
            return
        # Some browsers expose the address but not tab controls. Only a known
        # blank/new-tab page can stand in for a newly selected tab in that case.
        if not tabs and is_new_tab_url(_address(window)):
            return
    raise RuntimeError("Could not verify a separate website tab. The dashboard was not navigated; open a website tab manually and retry.")


def _reuse_site_tab(window, url):
    key = site_key(url)
    current = _address(window)
    if key == site_key(current) and not is_dashboard_url(current):
        return True
    tabs = _browser_tabs(window)
    original = next((tab for tab in tabs if tab.is_selected()), None)
    saved = _site_tabs.get((window["hwnd"], key))
    tabs.sort(key=lambda tab: _tab_id(tab) != saved)
    found = False
    try:
        # Inspect actual address values, never infer site identity from a tab title.
        for tab in tabs[:40]:
            try:
                _select_tab(window, tab)
                observed = _address(window)
                if site_key(observed) == key and not is_dashboard_url(observed):
                    _site_tabs[(window["hwnd"], key)] = _tab_id(tab)
                    found = True
                    return True
            except Exception:
                continue
    finally:
        if not found and original is not None:
            _select_tab(window, original)
    return False


def switch_site_tab(site):
    """Select a URL-verified existing site tab without navigating or creating one."""
    key = site_key(site)
    if not key or is_dashboard_url(site):
        raise ValueError("A website address is required to select its tab.")
    window = focus_browser()
    if site_key(_address(window)) != key:
        tabs = _browser_tabs(window)
        if sum(bool(tab.is_selected()) for tab in tabs) != 1:
            raise RuntimeError("The current browser tab could not be verified. No site tab was selected.")
    if not _reuse_site_tab(window, site):
        raise RuntimeError(f"No open {site_label(site) or key} tab was found. Say open {site_label(site) or key} to create one.")
    _assert_foreground(window)
    observed = _address(window)
    if site_key(observed) != key or is_dashboard_url(observed):
        raise RuntimeError("The selected tab could not be verified. No navigation was sent.")
    return {"success": True, "url": observed, "tab_selection_verified": True,
            "message": f"Switched to {site_label(site) or key}."}


def open_new_tab():
    """Open and verify a tab in the existing browser without navigating any tab."""
    from tools import gui_tools
    window = focus_browser()
    previous_ids = {_tab_id(tab) for tab in _browser_tabs(window)}
    _assert_foreground(window)
    result = gui_tools.press_keys(["ctrl", "t"])
    if not result.get("success"):
        raise RuntimeError(result.get("error") or "Could not open a new browser tab.")
    _confirm_new_tab(window, previous_ids)
    return {"success": True, "hwnd": window["hwnd"], "tab_opened_verified": True,
            "method": "existing_browser:new_tab", "message": "Opened a new tab."}


def close_site_tab(site):
    """Close one URL-verified website tab, never the browser's last tab."""
    from tools import gui_tools

    key = site_key(site)
    if not key or is_dashboard_url(site):
        raise ValueError("A website address is required to close its tab.")
    window = focus_browser()
    tabs = _browser_tabs(window)
    if not tabs:
        raise RuntimeError("Browser tabs could not be verified. No tab was closed.")
    original = next((tab for tab in tabs if tab.is_selected()), None)
    original_id = _tab_id(original) if original else None
    target = None
    closed = False
    try:
        ordered = ([original] if original else []) + [tab for tab in tabs if tab is not original]
        for tab in ordered:
            _select_tab(window, tab)
            observed = _address(window)
            if site_key(observed) == key and not is_dashboard_url(observed):
                target = tab
                break
        if target is None:
            raise RuntimeError(f"No verified {key} tab was found. No tab was closed.")
        target_id = _tab_id(target)
        if len(tabs) == 1:
            # Ctrl+W on the last tab closes the browser window. Give it a blank
            # tab first, then return to the URL-verified target.
            previous_ids = {_tab_id(tab) for tab in tabs}
            _assert_foreground(window)
            opened = gui_tools.press_keys(["ctrl", "t"])
            if not opened.get("success"):
                raise RuntimeError(opened.get("error") or "Could not keep the browser open.")
            _confirm_new_tab(window, previous_ids)
            target = next((tab for tab in _browser_tabs(window) if _tab_id(tab) == target_id), None)
            if target is None:
                raise RuntimeError("The website tab changed before closing. No tab was closed.")
            _select_tab(window, target)
        current_tabs = _browser_tabs(window)
        if (len(current_tabs) < 2 or not target.is_selected()
                or not any(_tab_id(tab) == target_id for tab in current_tabs)):
            raise RuntimeError("The browser tabs changed before closing. No tab was closed.")
        current_url = _address(window)
        if site_key(current_url) != key or is_dashboard_url(current_url):
            raise RuntimeError("The selected tab changed before closing. No tab was closed.")
        _assert_foreground(window)
        result = gui_tools.press_keys(["ctrl", "w"])
        if not result.get("success"):
            raise RuntimeError(result.get("error") or "Could not close the website tab.")
        for _ in range(8):
            time.sleep(0.1)
            _assert_foreground(window)
            remaining = _browser_tabs(window)
            if remaining and all(_tab_id(tab) != target_id for tab in remaining):
                closed = True
                break
        if not closed:
            raise RuntimeError("Could not verify the website tab closed.")
        if _site_tabs.get((window["hwnd"], key)) == target_id:
            _site_tabs.pop((window["hwnd"], key), None)
        if original_id is not None and original_id != target_id:
            previous = next((tab for tab in _browser_tabs(window) if _tab_id(tab) == original_id), None)
            if previous is not None and not previous.is_selected():
                _select_tab(window, previous)
        return {"success": True, "hwnd": window["hwnd"], "site": key,
                "tab_closed_verified": True, "message": f"Closed {site_label(site)} tab."}
    finally:
        if not closed and original_id is not None:
            try:
                current = next((tab for tab in _browser_tabs(window) if _tab_id(tab) == original_id), None)
                if current is not None and not current.is_selected():
                    _select_tab(window, current)
            except Exception:
                pass


def navigate(url, new_tab=False):
    from tools import gui_tools
    from tools.interaction_tools import copy_to_clipboard
    clean = url.strip()
    parsed = urllib.parse.urlsplit(clean)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Only HTTP/HTTPS browser navigation is supported.")
    if is_dashboard_url(clean):
        raise RuntimeError("The dashboard is protected. Use its dedicated tab directly.")
    window = focus_browser()

    def keys(values):
        _assert_foreground(window)
        result = gui_tools.press_keys(values)
        if not result.get("success"):
            raise RuntimeError(result.get("error") or "Browser keyboard input failed.")

    created = new_tab or not _reuse_site_tab(window, clean)
    if created:
        previous_ids = {_tab_id(tab) for tab in _browser_tabs(window)}
        keys(["ctrl", "t"])
        _confirm_new_tab(window, previous_ids)
        if is_dashboard_url(_address(window)):
            raise RuntimeError("The dashboard is still selected. Navigation stopped.")
    elif is_dashboard_url(_address(window)) or site_key(_address(window)) != site_key(clean):
        raise RuntimeError("The selected site tab changed. Navigation stopped to protect other tabs.")
    keys(["ctrl", "l"])
    if not copy_to_clipboard(clean):
        raise RuntimeError("Could not prepare the URL for the current browser tab.")
    keys(["ctrl", "v"])
    keys(["enter"])
    observed = None
    for _ in range(8):
        time.sleep(0.15)
        _assert_foreground(window)
        observed = _address(window)
        if observed and observed.rstrip("/") == clean.rstrip("/"):
            break
    verified = bool(observed and observed.rstrip("/") == clean.rstrip("/"))
    if site_key(observed) == site_key(clean) and not is_dashboard_url(observed):
        for tab in _browser_tabs(window):
            if tab.is_selected():
                _site_tabs[(window["hwnd"], site_key(clean))] = _tab_id(tab)
    return {"success": True, "url": observed, "requested_url": clean,
            "navigation_verified": verified,
            "method": "existing_browser:new_site_tab" if created else "existing_browser:site_tab",
            "hwnd": window["hwnd"],
            "message": navigation_message(clean)}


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


def _value(element):
    try:
        value = element.iface_value.CurrentValue
        if isinstance(value, str) and value:
            return value
    except Exception:
        pass
    try:
        value = element.legacy_properties().get("Value")
        return value if isinstance(value, str) else None
    except Exception:
        return None


def _visible_document(window):
    documents = []
    for doc in _uia_window(window).descendants(control_type="Document"):
        try:
            rect = doc.rectangle()
            if doc.is_visible() and rect.width() > 0 and rect.height() > 0:
                documents.append((rect.width() * rect.height(), doc))
        except Exception:
            continue
    if not documents:
        raise RuntimeError("YouTube has not exposed its page yet. Let it finish loading and retry.")
    return max(documents, key=lambda e: e[0])[1]


def _video_links(window):
    document = _visible_document(window)
    viewport = document.rectangle()
    candidates = []
    for link in document.descendants(control_type="Hyperlink")[:250]:
        try:
            url = _value(link)
            if not video_id(url) or not link.is_visible() or not link.is_enabled():
                continue
            rect = link.rectangle()
            visible = (rect.width() > 0 and rect.height() > 0 and rect.right > viewport.left
                       and rect.left < viewport.right and rect.bottom > viewport.top and rect.top < viewport.bottom)
            sponsored = False
            parent = link.parent()
            for _ in range(4):
                if parent.element_info.control_type in {"Document", "Window"}:
                    break
                name = str(parent.element_info.name or "").strip().lower()
                aid = str(parent.element_info.automation_id or "").lower()
                if name in {"ad", "advertisement", "sponsored"} or "ad-slot" in aid or "promoted" in aid:
                    sponsored = True
                    break
                parent = parent.parent()
            candidates.append({"url": url, "title": str(link.element_info.name or "").strip(),
                               "x": rect.left, "y": rect.top, "visible": visible,
                               "sponsored": sponsored, "element": link})
        except Exception:
            continue
    return candidates


def click_first_search_result():
    """Open the first visible accessible page link in the appropriate site tab."""
    window = focus_browser()
    before = _address(window)
    base_url = before if before and "://" in before else "https://" + (before or "")
    parsed = urllib.parse.urlsplit(base_url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or not site_key(before) or is_dashboard_url(before)):
        raise RuntimeError("The selected website could not be verified. No link was opened.")
    google_results = site_key(before) == "google.com" and parsed.path == "/search"
    document = _visible_document(window)
    viewport = document.rectangle()
    candidates = []
    for link in document.descendants(control_type="Hyperlink")[:400]:
        try:
            raw = _value(link)
            if not raw or not link.is_visible() or not link.is_enabled():
                continue
            destination = urllib.parse.urljoin(base_url, raw)
            parts = urllib.parse.urlsplit(destination)
            if site_key(destination) == "google.com" and parts.path == "/url":
                destination = (urllib.parse.parse_qs(parts.query).get("q") or
                               urllib.parse.parse_qs(parts.query).get("url") or [""])[0]
                parts = urllib.parse.urlsplit(destination)
            if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username
                    or (google_results and site_key(destination) == "google.com") or is_dashboard_url(destination)):
                continue
            rect = link.rectangle()
            if not (rect.width() > 0 and rect.height() > 0 and rect.right > viewport.left
                    and rect.left < viewport.right and rect.bottom > viewport.top and rect.top < viewport.bottom):
                continue
            title = str(link.element_info.name or "").strip()
            if not title:
                continue
            parent = link
            sponsored = False
            for _ in range(5):
                name = str(parent.element_info.name or "").strip().lower()
                aid = str(parent.element_info.automation_id or "").lower()
                if name in {"ad", "advertisement", "sponsored"} or "ad-slot" in aid or "promoted" in aid:
                    sponsored = True
                    break
                parent = parent.parent()
                if parent.element_info.control_type in {"Document", "Window"}:
                    break
            if not sponsored:
                candidates.append((rect.top, rect.left, destination, raw, title, link))
        except Exception:
            continue
    if not candidates:
        raise RuntimeError("I couldn't identify a visible link. Let the page load and try again.")
    _, _, destination, raw, title, link = min(candidates, key=lambda item: (item[0], item[1]))
    _assert_foreground(window)
    if _address(window) != before or _value(link) != raw or not link.is_visible():
        raise RuntimeError("The page or link changed before selection. No link was opened.")
    result = navigate(destination)
    if result.get("success"):
        result.update(clicked_title=title, method="existing_browser:accessible_first_link",
                      message="Opening the first link.")
    return result


def _youtube_search_button(field):
    """Find the Search button next to the autocomplete input, within the page."""
    parent = field.parent()
    for _ in range(5):
        if parent.element_info.control_type in {"Document", "Window"}:
            break
        buttons = [button for button in parent.descendants(control_type="Button")
                   if str(button.element_info.name or "").strip().casefold() == "search"
                   and button.is_visible() and button.is_enabled()]
        if len(buttons) == 1:
            return buttons[0]
        if buttons:
            break
        parent = parent.parent()
    raise RuntimeError("I couldn't identify YouTube's Search button.")


def _submit_youtube_search(window, field, query, ensure_page):
    # Send the text to the accessible control itself, independent of keyboard focus.
    _youtube_search_button(field)
    ensure_page()
    field.iface_value.SetValue(query)
    for _ in range(4):
        if _value(field) == query:
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("YouTube's search box didn't accept the query.")
    button = _youtube_search_button(field)
    ensure_page()
    _activate(window, button)
    for _ in range(10):
        url = active_page_url(window["hwnd"])
        if site_key(url) != "youtube.com":
            break
        parts = urllib.parse.urlsplit(url if "://" in url else "https://" + url)
        if parts.path == "/results" and urllib.parse.parse_qs(parts.query).get("search_query") == [query]:
            return {"success": True, "url": url, "query": query, "navigation_verified": True,
                    "message": f"Searched YouTube for {query}."}
        time.sleep(0.12)
    return {"success": True, "query": query, "navigation_verified": False,
            "message": f"Searching YouTube for {query}."}


def search_page(hwnd, url, query=None):
    """Focus the web page's own search field and optionally submit a query."""
    from tools.gui_tools import press_keys
    from tools.interaction_tools import copy_to_clipboard

    window = {"hwnd": hwnd}
    site = site_key(url)

    def ensure_page():
        if not site or is_dashboard_url(url) or active_page_url(hwnd) != url:
            raise RuntimeError("The active page changed. Try the search again.")

    ensure_page()
    document = _visible_document(window)
    fields = []
    for control_type in (("Edit", "ComboBox") if site == "youtube.com" else ("Edit",)):
        for field in document.descendants(control_type=control_type):
            try:
                name = str(field.element_info.name or "").strip().casefold()
                is_search = (name in {"search", "search box", "search query", "search youtube", "google search"}
                             or name.startswith(("search this ", "search in ")))
                if not is_search or not field.is_visible() or not field.is_enabled():
                    continue
                # YouTube's autocomplete input is a ComboBox. Exclude selection-only dropdowns.
                if control_type == "ComboBox" and (name not in {"search", "search youtube"}
                                                    or field.iface_value.CurrentIsReadOnly):
                    continue
                fields.append((control_type, field))
            except Exception:
                continue
    if len(fields) != 1:
        raise RuntimeError(f"I couldn't identify one search box on {site}.")
    control_type, field = fields[0]
    ensure_page()
    _assert_foreground(window)
    if control_type == "ComboBox" and query:
        return _submit_youtube_search(window, field, query, ensure_page)
    try:
        field.set_focus()
    except Exception:
        pass
    if not field.has_keyboard_focus():
        ensure_page()
        _assert_foreground(window)
        field.click_input()

    def ensure_focus():
        ensure_page()
        if not field.has_keyboard_focus():
            raise RuntimeError(f"I couldn't focus the search box on {site}.")

    ensure_focus()
    if not query:
        return {"success": True, "url": url, "message": "Search box ready."}
    if not copy_to_clipboard(query):
        raise RuntimeError("I couldn't prepare the search text.")
    for keys in (["ctrl", "a"], ["ctrl", "v"], ["enter"]):
        ensure_focus()
        if not press_keys(keys).get("success"):
            raise RuntimeError(f"I couldn't submit the search on {site}.")
    return {"success": True, "url": url, "query": query, "message": f"Searching for {query}."}


def _activate(window, element):
    _assert_foreground(window)
    try:
        invoke = element.iface_invoke
    except Exception:
        invoke = None
    if invoke is not None:
        invoke.Invoke()
    else:
        element.click_input()


def _player_state(window):
    result = {"position": None, "pause": False, "play": None, "audio": False}
    try:
        player = _uia_window(window).child_window(auto_id="movie_player", control_type="Group").wrapper_object()
        for slider in player.descendants(control_type="Slider"):
            if str(slider.element_info.name).casefold() == "seek slider":
                try:
                    position = float(slider.iface_range_value.CurrentValue)
                    if math.isfinite(position):
                        result["position"] = position
                except Exception:
                    continue
        for button in player.descendants(control_type="Button"):
            name = str(button.element_info.name or "").casefold()
            if name == "pause (k)":
                result["pause"] = True
            elif name == "play (k)":
                result["play"] = button
        result["audio"] = any(tab.is_selected() and "audio playing" in str(tab.element_info.name).lower()
                              for tab in _browser_tabs(window))
    except Exception:
        pass
    return result


def click_first_video():
    """Use verified native YouTube links when the visible browser has no DOM connection."""
    window = focus_browser()
    if not _reuse_site_tab(window, "https://www.youtube.com"):
        raise RuntimeError("No existing YouTube tab could be verified. Open YouTube and retry.")
    before = _address(window)
    if site_key(before) != "youtube.com" or is_dashboard_url(before):
        raise RuntimeError("The YouTube tab changed before selection. No video was clicked.")
    selected = choose_video(_video_links(window), current_url=before)
    if not selected:
        raise RuntimeError("No visible regular YouTube video was found. Let the page load or scroll to the video list.")
    if video_id(_value(selected["element"])) != video_id(selected["url"]):
        raise RuntimeError("The video link changed before clicking. Please retry.")
    if _address(window) != before:
        raise RuntimeError("The browser page changed before selection. No video was clicked.")
    _activate(window, selected["element"])
    for _ in range(12):
        time.sleep(.2)
        _assert_foreground(window)
        observed = _address(window)
        if video_id(observed) == video_id(selected["url"]):
            break
    else:
        raise RuntimeError("A video was clicked, but its destination could not be verified. Playback is unconfirmed.")
    first_position, attempted_play, verified = None, False, False
    for _ in range(12):
        _assert_foreground(window)
        if video_id(_address(window)) != video_id(selected["url"]):
            raise RuntimeError("The YouTube page changed while checking playback.")
        player = _player_state(window)
        position = player["position"]
        if first_position is None and position is not None:
            first_position = position
        advancing = position is not None and first_position is not None and position > first_position
        if player["pause"] and (player["audio"] or advancing):
            verified = True
            break
        if player["play"] is not None and not attempted_play:
            _activate(window, player["play"])
            attempted_play = True
        time.sleep(.3)
    return {"success": True, "url": observed, "clicked_title": selected["title"],
            "navigation_verified": True, "playback_verified": verified, "hwnd": window["hwnd"],
            "method": "existing_browser:youtube_accessibility",
            "message": "Playing the first YouTube video." if verified else
                       "Opened the first YouTube video; playback is not yet confirmed."}
