"""Visible-browser continuity regressions. All browser/desktop I/O is mocked."""
import os
import unittest
from unittest.mock import MagicMock, call, patch

from tools import browser_automation as ba
from tools import browser_session as native
from tools import browser_tools, os_tools


def page(title, focused=False):
    value = MagicMock()
    value.is_closed.return_value = False
    value.title.return_value = title
    value.url = "https://github.com/" + title
    value.evaluate.side_effect = lambda script: focused if "hasFocus" in script else True
    return value


class BrowserContinuityTests(unittest.TestCase):
    def setUp(self):
        self.handles = patch.multiple(ba, _browser=None, _context=None, _page=None,
                                      _playwright=None, _browser_mode="disconnected", _active_profile_dir=None)
        self.handles.start()
        self.policy = patch.dict(os.environ, {"TARS_ALLOW_SEPARATE_BROWSER": "0"})
        self.policy.start()

    def tearDown(self):
        self.handles.stop()
        self.policy.stop()

    def test_no_cdp_does_not_start_another_browser(self):
        with patch.object(ba.socket, "create_connection", side_effect=OSError("no port")), \
             patch("playwright.sync_api.sync_playwright") as playwright:
            with self.assertRaises(ba.BrowserReuseRequired):
                ba._ensure_browser()
        playwright.assert_not_called()

    def test_legacy_profile_configuration_does_not_enable_silent_launch(self):
        with patch.dict(os.environ, {"TARS_PERSISTENT_BROWSER": "1", "TARS_BROWSER_PROFILE_DIR": "unused-profile"}), \
             patch.object(ba.socket, "create_connection", side_effect=OSError("no port")), \
             patch("playwright.sync_api.sync_playwright") as factory:
            with self.assertRaises(ba.BrowserReuseRequired):
                ba._ensure_browser()
        factory.assert_not_called()

    def test_cdp_selects_focused_tab_not_first_tab_and_creates_nothing(self):
        old, current = page("old"), page("profile", focused=True)
        context = MagicMock(pages=[old, current])
        browser = MagicMock(contexts=[context])
        pw = MagicMock()
        pw.chromium.connect_over_cdp.return_value = browser
        with patch.object(ba.socket, "create_connection"), patch.object(ba, "_focus_visible_browser"), \
             patch("playwright.sync_api.sync_playwright") as factory:
            factory.return_value.start.return_value = pw
            selected = ba._ensure_browser()
        self.assertIs(selected, current)
        browser.new_context.assert_not_called()
        context.new_page.assert_not_called()
        pw.chromium.launch.assert_not_called()
        pw.chromium.launch_persistent_context.assert_not_called()

    def test_existing_cdp_session_tracks_user_tab_switch(self):
        old, current = page("old"), page("pulls", focused=True)
        context = MagicMock(pages=[old, current])
        ba._browser, ba._context, ba._page, ba._browser_mode = MagicMock(contexts=[context]), context, old, "cdp"
        with patch.object(ba, "_focus_visible_browser"):
            self.assertIs(ba._ensure_browser(), current)

    def test_cdp_in_another_window_is_rejected_without_closing_it(self):
        context = MagicMock(pages=[page("wrong-window", focused=False)])
        browser = MagicMock(contexts=[context])
        pw = MagicMock()
        pw.chromium.connect_over_cdp.return_value = browser
        with patch.object(ba.socket, "create_connection"), patch.object(ba, "_focus_visible_browser"), \
             patch("playwright.sync_api.sync_playwright") as factory:
            factory.return_value.start.return_value = pw
            with self.assertRaises(ba.BrowserReuseRequired):
                ba._ensure_browser()
        browser.close.assert_not_called()
        context.close.assert_not_called()
        browser.new_context.assert_not_called()
        context.new_page.assert_not_called()
        pw.chromium.launch.assert_not_called()

    def test_closing_attached_session_detaches_only(self):
        browser, context, pw = MagicMock(), MagicMock(), MagicMock()
        ba._browser, ba._context, ba._playwright, ba._browser_mode = browser, context, pw, "cdp"
        self.assertTrue(ba.browser_close()["success"])
        browser.close.assert_not_called()
        context.close.assert_not_called()
        pw.stop.assert_called_once()

    def test_missing_context_does_not_create_a_context_or_tab(self):
        with self.assertRaises(ba.BrowserReuseRequired):
            ba._select_existing_page([], require_focus=True)

    def test_native_navigation_fallback_and_reading_share_visible_browser(self):
        with patch.object(ba, "_ensure_browser", side_effect=ba.BrowserReuseRequired("no DOM")), \
             patch.object(native, "navigate", return_value={"success": True, "method": "existing_browser:current_tab"}) as navigate, \
             patch.object(native, "read_page", return_value={"success": True, "text": "Pull requests"}) as read:
            self.assertTrue(ba.browser_navigate("github.com/Shafyydev")["success"])
            self.assertTrue(ba.browser_navigate("https://github.com/pulls")["success"])
            self.assertEqual(ba.browser_extract_text()["text"], "Pull requests")
        self.assertEqual(navigate.call_args_list, [call("https://github.com/Shafyydev"), call("https://github.com/pulls")])
        read.assert_called_once_with(None)

    def test_blank_target_link_is_followed_in_current_tab(self):
        current = page("profile", focused=True)
        locator = MagicMock()
        locator.get_attribute.side_effect = lambda name: {"target": "_blank", "href": "/pulls"}.get(name)
        ba._same_tab_click(current, locator)
        current.goto.assert_called_once_with("https://github.com/pulls", timeout=30000, wait_until="domcontentloaded")
        locator.click.assert_not_called()

    def test_url_and_github_profile_launchers_share_browser_route(self):
        with patch.object(ba, "browser_navigate", return_value={"success": True}) as navigate:
            self.assertTrue(browser_tools.open_url("github.com/Shafyydev")["success"])
        navigate.assert_called_once_with("https://github.com/Shafyydev")
        with patch.object(browser_tools, "open_url", return_value={"success": True}) as opened, \
             patch.object(os_tools, "_spawn_launch_process") as launch:
            self.assertTrue(os_tools.launch_application("my github profile")["success"])
            self.assertTrue(os_tools.launch_application("https://github.com/Shafyydev/CaseSensitive")["success"])
        self.assertEqual(opened.call_args_list, [call("https://github.com/Shafyydev"), call("https://github.com/Shafyydev/CaseSensitive")])
        launch.assert_not_called()

    def test_github_workflow_exposes_same_window_accessibility_fallback(self):
        from core.orchestrator import TaskOrchestrator
        orchestrator = TaskOrchestrator.__new__(TaskOrchestrator)
        orchestrator.context = {}
        pool = TaskOrchestrator.MODEL_TOOL_NAMES
        selected = orchestrator._select_tool_names(pool, request="Check my GitHub pull requests")
        self.assertTrue({"browser_navigate", "browser_extract_text", "get_ui_elements", "click_ui_element"} <= selected)

    def test_generic_open_browser_focuses_existing_window(self):
        with patch.object(native, "focus_browser", return_value={"hwnd": 7}), \
             patch.object(os_tools, "_spawn_launch_process") as launch:
            result = os_tools.launch_application("browser")
        self.assertTrue(result["success"])
        self.assertEqual(result["hwnd"], 7)
        launch.assert_not_called()


class NativeBrowserContinuityTests(unittest.TestCase):
    def test_foreground_then_remembered_window_is_preferred(self):
        first = dict(hwnd=1, title="A - Brave", process="brave.exe", foreground=False)
        second = dict(hwnd=2, title="B - Chrome", process="chrome.exe", foreground=True)
        with patch.object(native, "_last_hwnd", 1):
            self.assertEqual(native.choose_browser([first, second])["hwnd"], 2)
            second["foreground"] = False
            self.assertEqual(native.choose_browser([second, first])["hwnd"], 1)
        with self.assertRaises(RuntimeError):
            native.choose_browser([])

    def test_profile_then_pulls_uses_same_window_without_new_tab_key(self):
        window = dict(hwnd=1, title="GitHub - Brave", process="brave.exe", foreground=True)
        with patch.object(native, "focus_browser", return_value=window), patch.object(native, "_assert_foreground"), \
             patch("tools.gui_tools.press_keys", return_value={"success": True}) as keys, \
             patch("tools.interaction_tools.copy_to_clipboard", return_value=True), \
             patch.object(native, "_address", return_value="https://github.com/Shafyydev"), \
             patch.object(native, "_browser_tabs", return_value=[]), patch.object(native.time, "sleep"):
            first = native.navigate("https://github.com/Shafyydev")
            second = native.navigate("https://github.com/pulls")
        self.assertEqual((first["hwnd"], second["hwnd"]), (1, 1))
        self.assertNotIn(call(["ctrl", "t"]), keys.call_args_list)
        self.assertEqual(keys.call_args_list, [call(["ctrl", "l"]), call(["ctrl", "v"]), call(["enter"])] * 2)
        self.assertFalse(second["navigation_verified"])

    def test_explicit_new_tab_is_still_supported(self):
        with patch.object(native, "focus_browser", return_value={"hwnd": 1}), patch.object(native, "_assert_foreground"), \
             patch.object(native, "_confirm_new_tab"), \
             patch("tools.gui_tools.press_keys", return_value={"success": True}) as keys, \
             patch("tools.interaction_tools.copy_to_clipboard", return_value=True), \
             patch.object(native, "_address", return_value=None), \
             patch.object(native, "_browser_tabs", return_value=[]), patch.object(native.time, "sleep"):
            native.navigate("https://github.com/pulls", new_tab=True)
        self.assertEqual(keys.call_args_list[0], call(["ctrl", "t"]))

    def test_focus_failure_never_types_into_another_app(self):
        with patch.object(native, "focus_browser", return_value={"hwnd": 1}), \
             patch.object(native, "_assert_foreground", side_effect=RuntimeError("not foreground")), \
             patch("tools.gui_tools.press_keys") as keys:
            with self.assertRaisesRegex(RuntimeError, "foreground"):
                native.navigate("https://github.com/pulls")
        keys.assert_not_called()

    def test_native_text_read_uses_visible_document_and_skips_edit_fields(self):
        document, hidden = MagicMock(), MagicMock()
        document.is_visible.return_value = True
        document.rectangle.return_value.width.return_value = 800
        document.rectangle.return_value.height.return_value = 600
        hidden.is_visible.return_value = False
        text, password = MagicMock(), MagicMock()
        text.element_info.control_type, text.element_info.name = "Text", "Your pull requests"
        password.element_info.control_type, password.element_info.name = "Edit", "private input"
        document.descendants.return_value = [text, password]
        window = MagicMock()
        window.descendants.return_value = [hidden, document]
        with patch.object(native, "focus_browser", return_value={"hwnd": 1, "title": "GitHub - Brave"}), \
             patch.object(native, "_uia_window", return_value=window), patch.object(native, "_address", return_value="https://github.com/pulls"):
            result = native.read_page()
        self.assertEqual(result["text"], "Your pull requests")
        hidden.descendants.assert_not_called()

    def test_url_verification_ignores_website_email_address_inputs(self):
        email, address = MagicMock(), MagicMock()
        email.element_info.name, email.element_info.automation_id = "Email address", "email"
        address.element_info.name, address.element_info.automation_id = "Address and search bar", "omnibox"
        address.parent.return_value.element_info.control_type = "Window"
        address.get_value.return_value = "https://github.com/pulls"
        window = MagicMock()
        window.descendants.return_value = [email, address]
        with patch.object(native, "_uia_window", return_value=window):
            self.assertEqual(native._address({"hwnd": 1}), "https://github.com/pulls")
        email.get_value.assert_not_called()


if __name__ == "__main__":
    unittest.main()
