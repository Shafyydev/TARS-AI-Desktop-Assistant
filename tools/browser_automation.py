"""Playwright-based browser automation for TARS with native Brave and Chrome support."""
import os
import atexit
import socket
import urllib.parse
from pathlib import Path
from typing import Dict, Any, List, Optional
from tools.browser_tab_policy import site_key, is_dashboard_url, navigation_message
from tools.youtube_controls import video_id, choose_video

_browser = None
_context = None
_page = None
_playwright = None
_browser_mode = "disconnected"
_active_profile_dir: Optional[str] = None


class BrowserReuseRequired(RuntimeError):
    """DOM connection unavailable: use native control of the visible browser."""


def _separate_browser_allowed():
    return os.getenv("TARS_ALLOW_SEPARATE_BROWSER", "0").strip().lower() in {"1", "true", "yes"}


def _select_existing_page(contexts, preferred=None, require_focus=False):
    candidates, visible = [], []
    for context in contexts:
        for page in context.pages:
            if page.is_closed():
                continue
            candidates.append((context, page))
            try:
                if page.evaluate("document.hasFocus() && document.visibilityState === 'visible'") is True:
                    return context, page
                if page.evaluate("document.visibilityState === 'visible'") is True:
                    visible.append((context, page))
            except Exception:
                continue
    if require_focus:
        raise BrowserReuseRequired("The connected browser is not the visible foreground browser. Use native control of the current browser instead.")
    if preferred is not None:
        for context, page in candidates:
            if page is preferred:
                return context, page
    if len(visible) == 1:
        return visible[0]
    if len(candidates) == 1:
        return candidates[0]
    raise BrowserReuseRequired("Cannot identify the current browser tab safely. Use the existing visible browser via desktop tools; no new tab or browser was created.")


def _focus_visible_browser():
    from tools.browser_session import focus_browser
    try:
        return focus_browser()
    except Exception as exc:
        raise BrowserReuseRequired(str(exc)) from exc


def _same_tab_click(page, locator):
    href = locator.get_attribute("href")
    destination = urllib.parse.urljoin(page.url, href or "")
    if href and site_key(destination) and (site_key(destination) != site_key(page.url)
                                         or locator.get_attribute("target") == "_blank"):
        return _navigate_site(page, destination)
    if locator.get_attribute("target") == "_blank":
        if not href or not site_key(destination):
            raise RuntimeError("This link requires a separate window; no new tab was opened.")
    locator.click()
    return page


def _window_id(page):
    session = page.context.new_cdp_session(page)
    try:
        return session.send("Browser.getWindowForTarget")["windowId"]
    finally:
        session.detach()


def _navigate_site(current, url):
    """Reuse a site's tab in this window, preserving dashboard and other sites."""
    global _page, _context
    if is_dashboard_url(url):
        raise RuntimeError("The dashboard is protected. Use its dedicated tab directly.")
    key = site_key(url)
    if not key:
        raise ValueError("Only HTTP/HTTPS website navigation is supported.")
    target = current
    if site_key(current.url) != key or is_dashboard_url(current.url):
        try:
            window_id = _window_id(current)
        except Exception as exc:
            if _is_recoverable_browser_error(exc):
                raise
            raise BrowserReuseRequired("Cannot identify this browser window; use native site tabs.") from exc
        target = None
        context = current.context
        for candidate in context.pages:
            if candidate.is_closed() or is_dashboard_url(candidate.url) or site_key(candidate.url) != key:
                continue
            try:
                if _window_id(candidate) == window_id:
                    target = candidate
                    break
            except Exception:
                continue
        if target is None:
            current.bring_to_front()
            target = context.new_page()
            try:
                same_window = _window_id(target) == window_id
            except Exception:
                same_window = False
            if not same_window:
                target.close()  # Only the newly created blank tab belongs to this action.
                current.bring_to_front()
                raise RuntimeError("The new site tab's browser window could not be verified. Navigation stopped.")
    target.bring_to_front()
    # Recheck after tab selection in case the user navigated during the operation.
    if is_dashboard_url(target.url):
        raise RuntimeError("Dashboard tab protected; navigation stopped.")
    target.goto(url, timeout=30000, wait_until="domcontentloaded")
    _page, _context = target, target.context
    return target

# Known Windows Brave browser installation paths
BRAVE_CANDIDATE_PATHS = [
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
]


def find_brave_executable() -> Optional[str]:
    """Finds the local Brave browser executable on Windows if installed."""
    env_path = os.getenv("BRAVE_PATH") or os.getenv("TARS_BROWSER_EXE")
    if env_path and os.path.exists(env_path):
        return env_path

    for candidate in BRAVE_CANDIDATE_PATHS:
        if os.path.exists(candidate):
            return candidate
    return None


def _reset_browser_state() -> None:
    """Safely clears stale Playwright browser/context/page handles without raising."""
    global _browser, _context, _page, _playwright, _browser_mode, _active_profile_dir
    try:
        if _browser_mode != "cdp" and _browser:
            _browser.close()
        elif _browser_mode != "cdp" and _context:
            _context.close()
    except Exception:
        pass
    try:
        if _playwright:
            _playwright.stop()
    except Exception:
        pass
    _browser = _context = _page = _playwright = None
    _browser_mode = "disconnected"
    _active_profile_dir = None


def _is_recoverable_browser_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        marker in msg
        for marker in (
            "target closed",
            "target page, context or browser has been closed",
            "browser has been closed",
            "context or browser has been closed",
            "session closed",
            "disconnected",
            "connection closed",
        )
    )


def _run_with_browser_recovery(action_fn, *, allow_dashboard=False):
    """Runs ``action_fn(page)`` and recovers once if the browser target crashed or closed."""
    page = _ensure_browser()
    if not allow_dashboard and is_dashboard_url(page.url):
        raise RuntimeError("The dashboard is protected. Open a website before using browser work tools.")
    try:
        return action_fn(page)
    except Exception as exc:
        if not _is_recoverable_browser_error(exc):
            raise
        _reset_browser_state()
        fresh_page = _ensure_browser()
        if not allow_dashboard and is_dashboard_url(fresh_page.url):
            raise RuntimeError("The dashboard is protected. Open a website before using browser work tools.")
        return action_fn(fresh_page)


def _ensure_browser(prefer_brave: bool = True) -> Any:
    """
    Initializes or retrieves the active Playwright browser page instance.
    Probes existing page liveness and resets stale handles cleanly before reconnecting.
    """
    global _browser, _context, _page, _playwright, _browser_mode, _active_profile_dir

    if _page is not None and _browser_mode in {"ephemeral", "persistent_profile"} and not _separate_browser_allowed():
        _reset_browser_state()
    if _page is not None:
        try:
            if not _page.is_closed():
                _page.evaluate("1")
                if _browser_mode == "cdp":
                    _focus_visible_browser()
                    _context, _page = _select_existing_page(_browser.contexts, _page, require_focus=True)
                return _page
        except Exception:
            pass
        _reset_browser_state()

    # 1. Attach to an already-open Chrome/Brave debug session if port 9222 is listening
    cdp_port = int(os.getenv("TARS_BROWSER_CDP_PORT", "9222"))
    try:
        with socket.create_connection(("127.0.0.1", cdp_port), timeout=0.15):
            from playwright.sync_api import sync_playwright
            if _playwright is None:
                _playwright = sync_playwright().start()
            _browser = _playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{cdp_port}")
            contexts = _browser.contexts
            _browser_mode = "cdp"
            _focus_visible_browser()
            _context, _page = _select_existing_page(contexts, require_focus=True)
            _active_profile_dir = None
            return _page
    except Exception:
        _reset_browser_state()

    if not _separate_browser_allowed():
        raise BrowserReuseRequired("The open browser has no usable DOM connection. Reuse its current tab with native desktop tools; do not open a separate browser or profile.")
    from playwright.sync_api import sync_playwright
    if _playwright is None:
        _playwright = sync_playwright().start()

    brave_exe = find_brave_executable() if prefer_brave else None
    env_headless = os.getenv("TARS_BROWSER_HEADLESS")
    if env_headless is not None and env_headless.strip() != "":
        headless = env_headless.strip().lower() in ("1", "true", "yes")
    else:
        try:
            from core.config_loader import get_execution_settings

            headless = bool(get_execution_settings().get("enable_browser_headless", False))
        except Exception:
            headless = False

    # 2. Persistent dedicated TARS browser profile if enabled via TARS_BROWSER_PROFILE_DIR or TARS_PERSISTENT_BROWSER=1
    explicit_profile = (os.getenv("TARS_BROWSER_PROFILE_DIR") or "").strip()
    persistent_flag = (os.getenv("TARS_PERSISTENT_BROWSER") or "").strip().lower() in {"1", "true", "yes"}
    profile_dir: Optional[Path] = None
    if explicit_profile:
        profile_dir = Path(os.path.expandvars(os.path.expanduser(explicit_profile)))
    elif persistent_flag:
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        profile_dir = Path(local_app) / "TARS" / "BraveProfile"

    if profile_dir is not None:
        profile_dir.mkdir(parents=True, exist_ok=True)
        persist_kwargs: Dict[str, Any] = {
            "user_data_dir": str(profile_dir),
            "headless": headless,
            "viewport": None,
            "no_viewport": True,
            "args": ["--start-maximized", "--no-default-browser-check"],
        }
        if brave_exe and os.path.exists(brave_exe):
            persist_kwargs["executable_path"] = brave_exe
        try:
            _context = _playwright.chromium.launch_persistent_context(**persist_kwargs)
            _browser = None
            pages = _context.pages
            _page = pages[0] if pages else _context.new_page()
            _browser_mode = "persistent_profile"
            _active_profile_dir = str(profile_dir)
            return _page
        except Exception:
            _context = None

    if brave_exe and os.path.exists(brave_exe):
        try:
            _browser = _playwright.chromium.launch(
                executable_path=brave_exe,
                headless=headless,
                args=["--start-maximized", "--no-default-browser-check"]
            )
        except Exception:
            _browser = None

    if _browser is None:
        try:
            _browser = _playwright.chromium.launch(channel="chrome", headless=headless, args=["--start-maximized"])
        except Exception:
            _browser = _playwright.chromium.launch(headless=headless, args=["--start-maximized"])

    _context = _browser.new_context(viewport=None, no_viewport=True)
    _page = _context.new_page()
    _browser_mode = "ephemeral"
    _active_profile_dir = None
    return _page


def browser_navigate(url: str) -> Dict[str, Any]:
    """
    Navigates to a specified URL in the browser and waits for the page to load.
    """
    try:
        clean_url = url.strip()
        if not clean_url.startswith("http://") and not clean_url.startswith("https://"):
            clean_url = "https://" + clean_url

        def _nav(page):
            page = _navigate_site(page, clean_url)
            return {
                "success": True,
                "url": page.url,
                "requested_url": clean_url,
                "navigation_verified": True,
                "title": page.title(),
                "message": navigation_message(clean_url)
            }

        return _run_with_browser_recovery(_nav, allow_dashboard=True)
    except BrowserReuseRequired:
        try:
            from tools.browser_session import navigate
            return navigate(clean_url)
        except Exception as exc:
            return {"success": False, "error": str(exc), "requires_native_ui": True}
    except Exception as e:
        return {"success": False, "error": f"Failed to navigate to {url}: {str(e)}"}


def browser_search(query: str, engine: str = "google") -> Dict[str, Any]:
    """
    Navigates to a search engine (Google, YouTube, or DuckDuckGo) and searches for the query.
    """
    try:
        clean_q = query.strip()
        encoded = urllib.parse.quote_plus(clean_q)

        eng = engine.strip().lower()
        if eng == "youtube":
            target_url = f"https://www.youtube.com/results?search_query={encoded}"
        elif eng in ["duckduckgo", "ddg"]:
            target_url = f"https://duckduckgo.com/?q={encoded}"
        else:
            target_url = f"https://www.google.com/search?q={encoded}"

        def _search(page):
            page = _navigate_site(page, target_url)
            page.wait_for_timeout(1000)
            return {
                "success": True,
                "query": clean_q,
                "engine": eng,
                "url": page.url,
                "requested_url": target_url,
                "navigation_verified": True,
                "title": page.title()
            }

        return _run_with_browser_recovery(_search, allow_dashboard=True)
    except BrowserReuseRequired:
        try:
            from tools.browser_session import navigate
            return {**navigate(target_url), "query": clean_q, "engine": eng}
        except Exception as exc:
            return {"success": False, "error": str(exc), "requires_native_ui": True}
    except Exception as e:
        return {"success": False, "error": f"Browser search failed: {str(e)}"}


def _existing_youtube_page(current):
    if site_key(current.url) == "youtube.com":
        return current
    try:
        window = _window_id(current)
        for page in current.context.pages:
            if not page.is_closed() and site_key(page.url) == "youtube.com" and _window_id(page) == window:
                page.bring_to_front()
                return page
    except Exception as exc:
        raise BrowserReuseRequired("Use the existing YouTube tab through native accessibility.") from exc
    raise BrowserReuseRequired("No connected YouTube tab in this window; try native selection.")


def _youtube_first_video(page):
    # Read actual visible geometry and hrefs in one DOM snapshot, on any
    # YouTube layout (home, search, channel or watch recommendations).
    links = page.locator('a[href*="/watch?"]')
    candidates = links.evaluate_all("""elements => elements.map((el, index) => {
        const r = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        const ad = el.closest('ytd-ad-slot-renderer,ytd-promoted-video-renderer,ytd-in-feed-ad-layout-renderer,ytd-promoted-sparkles-web-renderer');
        return {index, url: el.href, title: el.title || el.getAttribute('aria-label') || el.innerText || '',
            x:r.x, y:r.y, sponsored:!!ad, visible:r.width>0 && r.height>0 && r.bottom>0 && r.right>0
            && r.top<innerHeight && r.left<innerWidth && style.visibility!=='hidden' && style.display!=='none'};
    })""")
    selected = choose_video(candidates, current_url=page.url)
    if selected is None:
        return {"success": False, "error": "No visible regular YouTube video was found. Let the page load or scroll to the video list."}
    link = links.nth(selected["index"])
    if video_id(urllib.parse.urljoin(page.url, link.get_attribute("href") or "")) != video_id(selected["url"]):
        return {"success": False, "error": "The video list changed before the click. Please retry."}
    page = _same_tab_click(page, link)
    page.wait_for_load_state("domcontentloaded", timeout=15000)
    if video_id(page.url) != video_id(selected["url"]):
        return {"success": False, "error": "The requested video destination could not be verified; playback is unconfirmed."}
    first_time, attempted_play, verified, ad = None, False, False, False
    for _ in range(10):
        if video_id(page.url) != video_id(selected["url"]):
            return {"success": False, "error": "The YouTube page changed while checking playback."}
        state = page.evaluate("""() => { const v=document.querySelector('video.html5-main-video');
            return v ? {time:v.currentTime, paused:v.paused, ready:v.readyState,
                ad:!!document.querySelector('#movie_player.ad-showing')} : null; }""")
        if state:
            ad = state["ad"]
            if ad:
                break
            if first_time is None:
                first_time = state["time"]
            if not state["paused"] and state["ready"] >= 2 and state["time"] > first_time:
                verified = True
                break
            play = page.locator("#movie_player .ytp-play-button")
            if state["paused"] and not attempted_play and play.count() and play.first.is_visible():
                play.first.click()
                attempted_play = True
        page.wait_for_timeout(350)
    message = ("Playing the first YouTube video." if verified else
               "Opened the first video; YouTube is showing an ad before playback." if ad else
               "Opened the first YouTube video; playback is not yet confirmed.")
    return {"success": True, "url": page.url, "clicked_title": selected["title"],
            "navigation_verified": True, "playback_verified": verified, "ad_playing": ad,
            "method": "existing_browser:youtube_dom", "message": message}


def browser_click_first_result(intent_filter: Optional[str] = None) -> Dict[str, Any]:
    """
    Clicks the first organic search result or visible regular YouTube video.
    Filters out sponsored/ad results and verifies the resulting page.
    """
    try:
        def _click_first(page):
            if intent_filter == "youtube_video":
                page = _existing_youtube_page(page)
            if is_dashboard_url(page.url):
                raise RuntimeError("The dashboard is protected. Select a website tab first.")
            current_url = page.url.lower()

            # 1. YouTube Search Results Page
            if site_key(page.url) == "youtube.com":
                return _youtube_first_video(page)

            # 2. Google Search Results Page
            if "google.com" in current_url:
                try:
                    page.wait_for_selector("#search, #rso", timeout=7000)
                except Exception:
                    pass

                if intent_filter and "youtube" in intent_filter.lower():
                    yt_links = page.locator("a[href*='youtube.com']")
                    if yt_links.count() > 0:
                        first_yt = yt_links.first
                        title = first_yt.inner_text() or "YouTube Link"
                        page = _same_tab_click(page, first_yt)
                        page.wait_for_load_state("domcontentloaded", timeout=15000)
                        return {
                            "success": True,
                            "clicked": title.strip(),
                            "url": page.url,
                            "title": page.title(),
                            "message": f"Clicked YouTube search result -> {page.title()}."
                        }

                organic_headings = page.locator("#rso a:has(h3)")
                count = organic_headings.count()
                if count > 0:
                    first_result = organic_headings.first
                    title = first_result.inner_text()
                    page = _same_tab_click(page, first_result)
                    page.wait_for_load_state("domcontentloaded", timeout=15000)
                    return {
                        "success": True,
                        "clicked_title": title.strip(),
                        "url": page.url,
                        "destination_title": page.title(),
                        "message": f"Clicked first organic result '{title}' -> {page.title()}."
                    }

            links = page.locator("main a, article a, #content a")
            if links.count() > 0:
                link = links.first
                title = link.inner_text()
                page = _same_tab_click(page, link)
                page.wait_for_load_state("domcontentloaded", timeout=10000)
                return {
                    "success": True,
                    "clicked_title": title.strip(),
                    "url": page.url,
                    "destination_title": page.title()
                }

            return {"success": False, "error": "No relevant search result links found on page."}

        return _run_with_browser_recovery(_click_first, allow_dashboard=True)

    except BrowserReuseRequired:
        if intent_filter != "youtube_video":
            try:
                from tools.browser_session import click_first_search_result
                return click_first_search_result()
            except Exception as exc:
                return {"success": False, "error": str(exc), "requires_native_ui": True}
        try:
            from tools.browser_session import click_first_video
            return click_first_video()
        except Exception as exc:
            return {"success": False, "error": str(exc), "requires_native_ui": True}

    except Exception as e:
        return {"success": False, "error": f"Failed to click search result: {str(e)}"}


def browser_find_elements(selector: str, limit: int = 20) -> Dict[str, Any]:
    """
    Finds DOM elements matching a CSS or XPath selector and returns their text and hrefs.
    """
    try:
        def _find(page):
            loc = page.locator(selector)
            count = min(loc.count(), limit)
            elems = []
            for i in range(count):
                try:
                    el = loc.nth(i)
                    elems.append({
                        "index": i,
                        "text": el.inner_text(timeout=1000).strip(),
                        "href": el.get_attribute("href")
                    })
                except Exception:
                    elems.append({"index": i, "text": "", "href": None})
            return {"success": True, "count": count, "elements": elems}

        return _run_with_browser_recovery(_find)
    except Exception as e:
        return {"success": False, "error": str(e)}


def browser_click_element(selector: str, index: int = 0) -> Dict[str, Any]:
    """
    Clicks a DOM element matching the selector at the specified index.
    """
    try:
        def _click_el(page):
            loc = page.locator(selector).nth(index)
            page = _same_tab_click(page, loc)
            page.wait_for_load_state("domcontentloaded", timeout=15000)
            return {"success": True, "url": page.url, "title": page.title()}

        return _run_with_browser_recovery(_click_el)
    except Exception as e:
        return {"success": False, "error": str(e)}


def browser_extract_text(selector: Optional[str] = None) -> Dict[str, Any]:
    """
    Extracts readable visible text from the browser's current page.
    """
    try:
        def _extract(page):
            if selector:
                text = page.locator(selector).inner_text(timeout=5000)
            else:
                text = page.inner_text("body")
            return {
                "success": True,
                "text": text[:2000],
                "url": page.url,
                "title": page.title()
            }

        return _run_with_browser_recovery(_extract)
    except BrowserReuseRequired:
        try:
            from tools.browser_session import read_page
            return read_page(selector)
        except Exception as exc:
            return {"success": False, "error": str(exc), "requires_native_ui": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


def connect_brave(port: int = 9222) -> Dict[str, Any]:
    """
    Attaches to an existing running Brave instance launched with --remote-debugging-port=9222.
    """
    global _browser, _context, _page, _playwright, _browser_mode, _active_profile_dir
    try:
        from playwright.sync_api import sync_playwright
        if _playwright is None:
            _playwright = sync_playwright().start()
        _browser = _playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
        contexts = _browser.contexts
        _browser_mode = "cdp"
        _focus_visible_browser()
        _context, _page = _select_existing_page(contexts, _page, require_focus=True)
        _active_profile_dir = None
        return {"success": True, "url": _page.url, "title": _page.title()}
    except Exception as e:
        _reset_browser_state()
        return {"success": False, "error": f"Failed to connect to Brave on port {port}: {str(e)}"}


def browser_close() -> Dict[str, Any]:
    """
    Closes the automated browser session and cleans up resources.
    """
    global _browser, _context, _page, _playwright, _browser_mode, _active_profile_dir
    try:
        _reset_browser_state()
        return {"success": True, "message": "Browser session closed."}
    except Exception as e:
        return {"success": False, "error": str(e)}


def get_browser_session_status() -> Dict[str, Any]:
    """Reports browser automation readiness, Brave binary discovery, and active session mode."""
    tabs_open = 0
    if _context is not None:
        try:
            tabs_open = len([p for p in _context.pages if not p.is_closed()])
        except Exception:
            tabs_open = 0
    return {
        "connected": bool(_page is not None and not _page.is_closed()),
        "mode": _browser_mode,
        "profile_dir": _active_profile_dir,
        "brave_executable": find_brave_executable(),
        "open_tabs": tabs_open,
        "session_policy": "reuse_visible",
        "separate_browser_allowed": _separate_browser_allowed(),
    }


def browser_type(selector: str, text: str, press_enter: bool = False, index: int = 0) -> Dict[str, Any]:
    """
    Types text into a web form input or textarea matched by CSS/XPath selector.

    Args:
        selector: CSS or XPath selector matching the input field.
        text: Text string to fill into the element.
        press_enter: Optionally press Enter after typing to submit forms.
        index: Zero-based match index if multiple elements match.
    """
    try:
        def _type(page):
            loc = page.locator(selector).nth(index)
            loc.click(timeout=5000)
            loc.fill(text, timeout=5000)
            if press_enter:
                loc.press("Enter")
                page.wait_for_load_state("domcontentloaded", timeout=10000)
            return {
                "success": True,
                "selector": selector,
                "url": page.url,
                "message": f"Typed into '{selector}'."
            }

        return _run_with_browser_recovery(_type)
    except Exception as e:
        return {"success": False, "error": f"Failed to type into '{selector}': {e}"}


def browser_scroll(direction: str = "down", amount: int = 600) -> Dict[str, Any]:
    """
    Scrolls the active automated browser page vertically.

    Args:
        direction: 'down' or 'up'.
        amount: Pixel delta to scroll.
    """
    try:
        def _scroll(page):
            delta = -abs(amount) if direction.strip().lower() == "up" else abs(amount)
            page.mouse.wheel(0, delta)
            return {"success": True, "message": f"Scrolled browser {direction} by {abs(delta)}px."}

        return _run_with_browser_recovery(_scroll)
    except Exception as e:
        return {"success": False, "error": f"Browser scroll failed: {e}"}


def browser_history_nav(action: str = "back") -> Dict[str, Any]:
    """
    Navigates browser page history: 'back', 'forward', or 'reload'.
    """
    try:
        def _hist(page):
            act = (action or "back").strip().lower()
            if act == "forward":
                page.go_forward(timeout=15000, wait_until="domcontentloaded")
            elif act in {"reload", "refresh"}:
                page.reload(timeout=15000, wait_until="domcontentloaded")
            else:
                page.go_back(timeout=15000, wait_until="domcontentloaded")
            return {"success": True, "url": page.url, "title": page.title(), "message": f"Browser navigated: {act}."}

        return _run_with_browser_recovery(_hist)
    except Exception as e:
        return {"success": False, "error": f"Browser navigation '{action}' failed: {e}"}


def browser_get_tabs() -> Dict[str, Any]:
    """Lists all open tabs in the automated browser context with index, title, and URL."""
    try:
        def _get_tabs(_page_unused):
            pages = _context.pages if _context else []
            tabs = []
            for idx, p in enumerate(pages):
                if not p.is_closed():
                    tabs.append({"index": idx, "title": p.title(), "url": p.url, "active": p == _page})
            return {"success": True, "count": len(tabs), "tabs": tabs}

        return _run_with_browser_recovery(_get_tabs, allow_dashboard=True)
    except Exception as e:
        return {"success": False, "error": str(e)}


def browser_switch_tab(index: int = 0) -> Dict[str, Any]:
    """Switches focus to an open browser tab by zero-based index."""
    global _page
    try:
        def _switch(_page_unused):
            global _page
            pages = [p for p in (_context.pages if _context else []) if not p.is_closed()]
            if not (0 <= index < len(pages)):
                return {"success": False, "error": f"Tab index {index} out of range (0-{max(0, len(pages) - 1)})."}
            _page = pages[index]
            _page.bring_to_front()
            return {"success": True, "index": index, "title": _page.title(), "url": _page.url}

        return _run_with_browser_recovery(_switch, allow_dashboard=True)
    except Exception as e:
        return {"success": False, "error": str(e)}


# Cleanup on exit
atexit.register(browser_close)


def web_search(query: str, max_results: int = 5) -> Dict[str, Any]:
    """
    Searches and reads results in the search website's dedicated tab.
    Does not silently launch a separate automation browser.
    """
    try:
        clean_q = (query or "").strip()
        if not clean_q:
            return {"success": False, "error": "Empty query."}
        import urllib.parse
        encoded = urllib.parse.quote_plus(clean_q)
        url = f"https://www.google.com/search?q={encoded}&num=8&hl=en"

        def _web_search(page):
            page = _navigate_site(page, url)
            page.wait_for_timeout(1500)
            try:
                text = page.inner_text("body")
            except Exception:
                text = ""
            try:
                title = page.title()
            except Exception:
                title = ""
            text = (text or "")[:2000]
            if not text.strip():
                return {"success": False, "error": "No text extracted from search results."}
            return {
                "success": True,
                "query": clean_q,
                "url": page.url,
                "requested_url": url,
                "navigation_verified": True,
                "title": title,
                "text": text,
                "message": f"Searched for '{clean_q}'; extracted page text for synthesis.",
            }

        return _run_with_browser_recovery(_web_search, allow_dashboard=True)
    except BrowserReuseRequired:
        try:
            from tools.browser_session import navigate, read_page
            navigation = navigate(url)
            if not navigation.get("navigation_verified"):
                return {"success": False, "navigation_submitted": True,
                        "error": "Search navigation was requested in its website tab; use browser_extract_text once the page has loaded."}
            return {**read_page(), "query": clean_q}
        except Exception as exc:
            return {"success": False, "error": str(exc), "requires_native_ui": True}
    except Exception as exc:
        return {"success": False, "error": f"Web search failed: {exc}"}


def browser_wait_for_selector(selector, timeout=10):
    """Waits for a CSS/XPath selector to appear in the active page."""
    global _page
    if _page is None or _page.is_closed():
        return {"success": False, "error": "No active browser page."}
    try:
        _page.wait_for_selector(selector, timeout=max(1, int(timeout)) * 1000)
        return {"success": True, "message": "Selector ready: " + str(selector)}
    except Exception as e:
        return {"success": False, "error": str(e)}


def reset_browser_session():
    """Closes and fully resets the browser session state."""
    res = browser_close()
    global _browser, _context, _page, _playwright, _browser_mode, _active_profile_dir
    _browser = _context = _page = _playwright = None
    _browser_mode = "disconnected"
    _active_profile_dir = None
    return res
