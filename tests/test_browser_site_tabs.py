"""Dashboard isolation and site continuity; no real browser or desktop input."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch, call

from tools import browser_session as native, browser_automation as ba
from tools import browser_tab_policy as policy
from core import fast_paths

REPO = "https://github.com/Shafyydev/TARS-AI-Desktop-Assistant"
DASHBOARD = "http://127.0.0.1:8765"


class SitePolicyTests(unittest.TestCase):
    def test_webpage_cannot_impersonate_browser_address_bar(self):
        fake, real = MagicMock(), MagicMock()
        for item in (fake, real):
            item.element_info.name = "Address and search bar"
            item.element_info.automation_id = "omnibox"
        fake.parent.return_value.element_info.control_type = "Document"
        real.parent.return_value.element_info.control_type = "Window"
        real.get_value.return_value = REPO
        window = MagicMock()
        window.descendants.return_value = [fake, real]
        with patch.object(native, "_uia_window", return_value=window):
            self.assertEqual(native._address({"hwnd": 1}), REPO)
        fake.get_value.assert_not_called()

    def test_sites_and_dashboard_identity(self):
        self.assertEqual(policy.site_key("www.github.com/user"), "github.com")
        self.assertEqual(policy.site_key("https://youtu.be/123"), "youtube.com")
        self.assertIsNone(policy.site_key("about:blank"))
        self.assertIsNone(policy.site_key("not an address"))
        self.assertTrue(policy.is_dashboard_url(DASHBOARD + "/?view=main"))
        self.assertFalse(policy.is_dashboard_url("https://github.com/dashboard"))
        with patch.dict(policy.os.environ, {"TARS_DASHBOARD_URL": "http://localhost:9123"}):
            self.assertTrue(policy.is_dashboard_url("http://localhost:9123/settings"))


class NativeSiteTabsTests(unittest.TestCase):
    def setUp(self):
        self.urls = [DASHBOARD]
        self.active = 0
        self.clipboard = None
        self.tabs = []
        self.add_tab()
        self.window = {"hwnd": 7, "title": "TARS - Brave"}
        self.patches = [
            patch.object(native, "focus_browser", return_value=self.window),
            patch.object(native, "_assert_foreground"),
            patch.object(native, "_address", side_effect=lambda _: self.urls[self.active]),
            patch.object(native, "_browser_tabs", side_effect=lambda _: list(self.tabs)),
            patch.object(native, "_site_tabs", {}),
            patch.object(native.time, "sleep"),
            patch("tools.gui_tools.press_keys", side_effect=self.keys),
            patch("tools.interaction_tools.copy_to_clipboard", side_effect=self.copy),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(self.patches)])

    def add_tab(self):
        index = len(self.tabs)
        tab = MagicMock()
        tab.element_info.runtime_id = [index + 100]
        tab.is_selected.side_effect = lambda: self.active == index
        tab.select.side_effect = lambda: setattr(self, "active", index)
        self.tabs.append(tab)

    def copy(self, value):
        self.clipboard = value
        return True

    def keys(self, values):
        if values == ["ctrl", "t"]:
            self.urls.append("about:blank")
            self.add_tab()
            self.active = len(self.urls) - 1
        elif values == ["enter"]:
            self.urls[self.active] = self.clipboard
        return {"success": True}

    def test_dashboard_github_repo_youtube_then_github_reuses_site_tabs(self):
        native.navigate("https://github.com/Shafyydev")
        native.navigate(REPO)
        native.navigate("https://youtube.com")
        result = native.navigate(REPO + "/pulls")
        self.assertTrue(result["navigation_verified"])
        self.assertEqual(self.urls, [DASHBOARD, REPO + "/pulls", "https://youtube.com"])
        self.assertEqual(self.active, 1)
        self.assertEqual(result["hwnd"], 7)

    def test_reuses_existing_site_after_registry_reset(self):
        native.navigate(REPO)
        native._site_tabs.clear()
        self.active = 0
        native.navigate(REPO + "/pulls")
        self.assertEqual(len(self.urls), 2)
        self.assertEqual(self.urls[0], DASHBOARD)

    def test_open_creates_a_new_youtube_tab_and_go_to_switches_without_reload(self):
        native.navigate("https://youtube.com/watch?v=abc", new_tab=True)
        native.navigate(REPO)
        with patch("tools.gui_tools.press_keys") as keys:
            result = native.switch_site_tab("https://youtube.com")
        self.assertTrue(result["tab_selection_verified"])
        self.assertEqual(self.active, 1)
        self.assertEqual(self.urls, [DASHBOARD, "https://youtube.com/watch?v=abc", REPO])
        keys.assert_not_called()
        native.navigate("https://youtube.com", new_tab=True)
        self.assertEqual(self.urls, [DASHBOARD, "https://youtube.com/watch?v=abc", REPO, "https://youtube.com"])

    def test_go_to_missing_site_restores_original_without_navigation(self):
        native.navigate(REPO)
        before = list(self.urls)
        with patch("tools.gui_tools.press_keys") as keys:
            with self.assertRaisesRegex(RuntimeError, "No open YouTube tab"):
                native.switch_site_tab("https://youtube.com")
        self.assertEqual(self.active, 1)
        self.assertEqual(self.urls, before)
        keys.assert_not_called()

    def test_voice_open_and_go_to_have_distinct_tab_actions(self):
        agent = MagicMock()
        agent.execute_tool.return_value = {"success": True, "message": "Done."}
        agent._reply.side_effect = lambda result, fallback: (result.get("message") or fallback, result["success"])
        for command, expected_tool, expected_args in (
            ("Open YouTube", "open_url", {"url": "https://www.youtube.com", "new_tab": True}),
            ("Go to YouTube", "switch_site_tab", {"site": "https://www.youtube.com"}),
            ("Open GitHub", "open_url", {"url": "https://github.com", "new_tab": True}),
            ("Go to GitHub", "switch_site_tab", {"site": "https://github.com"}),
        ):
            agent.execute_tool.reset_mock()
            fast_paths.execute_fast_path(agent, command)
            agent.execute_tool.assert_called_once_with(expected_tool, expected_args)

    def test_verified_switch_updates_follow_up_context(self):
        from core.brain import TARSAgent
        agent = TARSAgent.__new__(TARSAgent)
        agent.orchestrator = SimpleNamespace(context={"last_browser_url": "https://youtube.com"})
        agent._remember_browser_navigation("switch_site_tab", {"site": "https://github.com"},
                                           {"success": True, "tab_selection_verified": True, "url": REPO})
        self.assertEqual(agent.orchestrator.context["last_browser_url"], REPO)
        self.assertEqual(agent.orchestrator.context["last_browser_requested_url"], REPO)

    def test_blank_new_tab_preserves_dashboard_and_website_tabs(self):
        native.navigate(REPO)
        self.active = 0
        result = native.open_new_tab()
        self.assertTrue(result["tab_opened_verified"])
        self.assertEqual(result["hwnd"], 7)
        self.assertEqual(self.urls, [DASHBOARD, REPO, "about:blank"])
        self.assertEqual(self.active, 2)
        self.assertEqual(result["message"], "Opened a new tab.")

    def test_blank_tab_shortcut_without_new_tab_is_not_success(self):
        with patch("tools.gui_tools.press_keys", return_value={"success": True}):
            with self.assertRaisesRegex(RuntimeError, "separate website tab"):
                native.open_new_tab()
        self.assertEqual(self.urls, [DASHBOARD])

    def test_moved_or_repurposed_tab_not_trusted_from_registry(self):
        native.navigate(REPO)
        self.urls[1] = "https://example.com"
        self.active = 0
        native.navigate(REPO)
        self.assertEqual(self.urls, [DASHBOARD, "https://example.com", REPO])

    def test_unknown_current_address_creates_site_tab(self):
        self.urls[0] = None
        native.navigate(REPO)
        self.assertEqual(self.urls, [None, REPO])

    def test_dashboard_destination_blocked_before_any_input(self):
        with patch("tools.gui_tools.press_keys") as keys:
            with self.assertRaisesRegex(RuntimeError, "protected"):
                native.navigate(DASHBOARD)
        keys.assert_not_called()

    def test_unobserved_destination_is_not_claimed_loaded(self):
        with patch.object(native, "_address", return_value=None):
            result = native.navigate(REPO)
        self.assertFalse(result["navigation_verified"])
        self.assertEqual(result["message"], "Opening GitHub.")

    def test_failed_new_tab_shortcut_cannot_overwrite_dashboard(self):
        with patch("tools.gui_tools.press_keys", return_value={"success": True}) as keys:
            with self.assertRaisesRegex(RuntimeError, "separate website tab"):
                native.navigate(REPO)
        self.assertNotIn(call(["ctrl", "l"]), keys.call_args_list)
        self.assertEqual(self.urls, [DASHBOARD])


class CloseSiteTabTests(unittest.TestCase):
    class Tab:
        def __init__(self, owner, number, url):
            self.owner = owner
            self.number = number
            self.url = url
            self.element_info = SimpleNamespace(runtime_id=[number])

        def is_selected(self):
            return self.owner.active == self.number

        def select(self):
            self.owner.active = self.number

    def setUp(self):
        self.tabs = []
        self.active = None
        self.next_number = 1
        self.keys_sent = []
        self.window = {"hwnd": 7, "title": "Brave"}
        self.patches = [
            patch.object(native, "focus_browser", return_value=self.window),
            patch.object(native, "_assert_foreground"),
            patch.object(native, "_address", side_effect=lambda _: next(t.url for t in self.tabs if t.is_selected())),
            patch.object(native, "_browser_tabs", side_effect=lambda _: list(self.tabs)),
            patch.object(native, "_site_tabs", {}),
            patch.object(native.time, "sleep"),
            patch("tools.gui_tools.press_keys", side_effect=self.press_keys),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(lambda: [item.stop() for item in reversed(self.patches)])

    def add(self, url):
        tab = self.Tab(self, self.next_number, url)
        self.next_number += 1
        self.tabs.append(tab)
        self.active = tab.number
        return tab

    def press_keys(self, keys):
        self.keys_sent.append(keys)
        if keys == ["ctrl", "t"]:
            self.add("about:blank")
        elif keys == ["ctrl", "w"]:
            self.tabs = [tab for tab in self.tabs if not tab.is_selected()]
            if self.tabs:
                self.active = self.tabs[0].number
        return {"success": True}

    def test_closes_selected_youtube_tab_and_preserves_other_sites(self):
        dashboard = self.add(DASHBOARD)
        github = self.add(REPO)
        self.add("https://www.youtube.com/watch?v=123")
        result = native.close_site_tab("https://www.youtube.com")
        self.assertEqual(result["message"], "Closed YouTube tab.")
        self.assertTrue(result["tab_closed_verified"])
        self.assertEqual([tab.url for tab in self.tabs], [DASHBOARD, REPO])
        self.assertEqual(self.keys_sent, [["ctrl", "w"]])
        self.assertIn(dashboard, self.tabs)
        self.assertIn(github, self.tabs)

    def test_closes_background_youtube_tab_then_restores_original(self):
        self.add(DASHBOARD)
        self.add("https://www.youtube.com")
        github = self.add(REPO)
        native.close_site_tab("https://youtube.com")
        self.assertEqual([tab.url for tab in self.tabs], [DASHBOARD, REPO])
        self.assertEqual(self.active, github.number)

    def test_last_youtube_tab_keeps_browser_open_with_blank_tab(self):
        self.add("https://www.youtube.com")
        result = native.close_site_tab("https://youtube.com")
        self.assertTrue(result["success"])
        self.assertEqual(self.keys_sent, [["ctrl", "t"], ["ctrl", "w"]])
        self.assertEqual([tab.url for tab in self.tabs], ["about:blank"])

    def test_missing_site_or_unverified_address_never_closes_window(self):
        self.add(DASHBOARD)
        self.add("https://example.com")
        with self.assertRaisesRegex(RuntimeError, "No verified youtube.com tab"):
            native.close_site_tab("https://youtube.com")
        self.assertEqual(self.keys_sent, [])
        with self.assertRaisesRegex(ValueError, "website address"):
            native.close_site_tab(DASHBOARD)
        self.assertEqual(self.keys_sent, [])

    def test_ineffective_close_shortcut_cannot_claim_success(self):
        self.add(DASHBOARD)
        self.add("https://youtube.com")
        with patch("tools.gui_tools.press_keys", return_value={"success": True}):
            with self.assertRaisesRegex(RuntimeError, "Could not verify the website tab closed"):
                native.close_site_tab("https://youtube.com")
        self.assertEqual([tab.url for tab in self.tabs], [DASHBOARD, "https://youtube.com"])

    def test_last_tab_cannot_close_when_blank_tab_did_not_open(self):
        self.add("https://youtube.com")
        with patch("tools.gui_tools.press_keys", return_value={"success": True}):
            with self.assertRaisesRegex(RuntimeError, "separate website tab"):
                native.close_site_tab("https://youtube.com")
        self.assertEqual([tab.url for tab in self.tabs], ["https://youtube.com"])

    def test_voice_and_direct_window_tool_use_site_tab_action(self):
        from tools import gui_tools

        agent = MagicMock()
        agent.execute_tool.return_value = {"success": True, "message": "Closed YouTube tab."}
        agent._reply.side_effect = lambda result, fallback: (result.get("message") or fallback, result["success"])
        for phrase in ("Close YouTube.", "Close YouTube tab", "Close the YouTube website"):
            with self.subTest(phrase=phrase):
                agent.execute_tool.reset_mock()
                result = fast_paths.execute_fast_path(agent, phrase)
                self.assertEqual(result["response"], "Closed YouTube tab.")
                agent.execute_tool.assert_called_once_with("close_site_tab", {"site": "https://www.youtube.com"})
        with patch("tools.browser_tools.close_site_tab", return_value={"success": True, "message": "Closed YouTube tab."}) as close, \
                patch.object(gui_tools, "focus_window") as focus, patch.object(gui_tools, "press_keys") as keys:
            self.assertTrue(gui_tools.close_active_window("YouTube")["success"])
        close.assert_called_once_with("https://www.youtube.com")
        focus.assert_not_called()
        keys.assert_not_called()

    def test_close_whatsapp_remains_an_app_command(self):
        agent = MagicMock()
        agent.execute_tool.return_value = {"success": True, "message": "Closed WhatsApp."}
        agent._reply.side_effect = lambda result, fallback: (result.get("message") or fallback, result["success"])
        fast_paths.execute_fast_path(agent, "Close WhatsApp")
        agent.execute_tool.assert_called_once_with("close_active_window", {"window_name": "whatsapp"})


class NewTabCommandTests(unittest.TestCase):
    def agent(self, result):
        from core.brain import TARSAgent
        agent = MagicMock()
        agent.orchestrator.context = {}
        agent.execute_tool.return_value = result
        agent._reply.side_effect = TARSAgent._reply
        return agent

    def test_spoken_new_tab_variants_never_launch_an_application(self):
        for phrase in ("Open New Tab", "open a new tab", "new tab", "open tab", "create a new tab",
                       "Please open a new tab.", "Open new tap"):
            with self.subTest(phrase=phrase):
                agent = self.agent({"success": True, "message": "Opened a new tab."})
                with patch("core.app_routing.current_workspace", return_value={"kind": "browser"}):
                    result = fast_paths.execute_fast_path(agent, phrase)
                self.assertTrue(result["success"])
                self.assertEqual(result["response"], "Opened a new tab.")
                agent.execute_tool.assert_called_once_with("smart_click", {"target": "new tab"})

    def test_unverified_new_tab_failure_reaches_voice_reply(self):
        agent = self.agent({"success": False, "error": "Could not verify the new tab."})
        result = fast_paths.execute_fast_path(agent, "open new tab")
        self.assertFalse(result["success"])
        self.assertEqual(result["response"], "Could not verify the new tab.")

    def test_smart_click_uses_browser_path_even_when_terminal_is_foreground(self):
        from tools import interaction_tools, browser_tools
        with patch.object(browser_tools, "open_new_tab", return_value={"success": True}) as new_tab, \
                patch.object(interaction_tools, "get_active_window_context") as context, \
                patch("tools.gui_tools.press_keys") as keys:
            self.assertTrue(interaction_tools.smart_click("new tab")["success"])
        new_tab.assert_called_once_with()
        context.assert_not_called()
        keys.assert_not_called()

    def test_launcher_new_tab_fallback_never_starts_a_process(self):
        from tools import os_tools, browser_tools
        with patch.object(browser_tools, "open_new_tab", return_value={"success": True}) as new_tab, \
                patch.object(os_tools, "_spawn_launch_process") as spawn:
            self.assertTrue(os_tools.launch_application("new tab")["success"])
        new_tab.assert_called_once_with()
        spawn.assert_not_called()

    def test_no_existing_browser_returns_failure_without_keys(self):
        from tools import browser_tools
        with patch.object(native, "focus_browser", side_effect=RuntimeError("No visible browser")), \
                patch("tools.gui_tools.press_keys") as keys:
            result = browser_tools.open_new_tab()
        self.assertFalse(result["success"])
        keys.assert_not_called()

    def test_wrong_foreground_prevents_new_tab_shortcut(self):
        from tools import browser_tools
        with patch.object(native, "focus_browser", return_value={"hwnd": 7}), \
                patch.object(native, "_browser_tabs", return_value=[]), \
                patch.object(native, "_assert_foreground", side_effect=RuntimeError("not foreground")), \
                patch("tools.gui_tools.press_keys") as keys:
            self.assertFalse(browser_tools.open_new_tab()["success"])
        keys.assert_not_called()


class ConnectedSiteTabsTests(unittest.TestCase):
    def setUp(self):
        self.context = MagicMock()
        self.dashboard = self.page(DASHBOARD)
        self.github = self.page(REPO)
        self.youtube = self.page("https://youtube.com")
        self.context.pages = [self.dashboard, self.github, self.youtube]
        self.handles = patch.multiple(ba, _page=None, _context=None)
        self.handles.start()
        self.addCleanup(self.handles.stop)

    def page(self, url):
        value = MagicMock()
        value.url, value.context = url, self.context
        value.is_closed.return_value = False
        value.goto.side_effect = lambda url, **_: setattr(value, "url", url)
        return value

    def test_dashboard_to_existing_github_then_repo_stays_in_site_tab(self):
        with patch.object(ba, "_window_id", return_value=10):
            selected = ba._navigate_site(self.dashboard, REPO + "/pulls")
        self.assertIs(selected, self.github)
        self.dashboard.goto.assert_not_called()
        self.youtube.goto.assert_not_called()
        self.context.new_page.assert_not_called()

    def test_new_site_tab_must_be_in_same_window(self):
        new = self.page("about:blank")
        self.context.new_page.return_value = new
        with patch.object(ba, "_window_id", return_value=10):
            self.assertIs(ba._navigate_site(self.dashboard, "https://example.com"), new)
        self.dashboard.goto.assert_not_called()
        self.context.new_page.assert_called_once()

    def test_wrong_window_new_blank_tab_closed_without_navigation(self):
        new = self.page("about:blank")
        self.context.new_page.return_value = new
        with patch.object(ba, "_window_id", side_effect=[10, 20]):
            with self.assertRaisesRegex(RuntimeError, "window"):
                ba._navigate_site(self.dashboard, "https://example.com")
        new.goto.assert_not_called()
        new.close.assert_called_once()
        self.dashboard.close.assert_not_called()

    def test_existing_site_in_other_window_not_reused(self):
        new = self.page("about:blank")
        self.context.new_page.return_value = new
        with patch.object(ba, "_window_id", side_effect=lambda p: 20 if p is self.github else 10):
            self.assertIs(ba._navigate_site(self.dashboard, REPO), new)
        self.github.goto.assert_not_called()

    def test_no_window_identity_uses_native_without_creating_page(self):
        with patch.object(ba, "_window_id", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(ba.BrowserReuseRequired):
                ba._navigate_site(self.dashboard, REPO)
        self.context.new_page.assert_not_called()
        self.dashboard.goto.assert_not_called()

    def test_dashboard_work_actions_blocked(self):
        action = MagicMock()
        with patch.object(ba, "_ensure_browser", return_value=self.dashboard):
            with self.assertRaisesRegex(RuntimeError, "protected"):
                ba._run_with_browser_recovery(action)
        action.assert_not_called()

    def test_cross_site_link_uses_destination_site_and_returns_that_page(self):
        link = MagicMock()
        link.get_attribute.side_effect = lambda key: {"href": "https://youtube.com/watch?v=123", "target": None}.get(key)
        with patch.object(ba, "_window_id", return_value=10):
            selected = ba._same_tab_click(self.github, link)
        self.assertIs(selected, self.youtube)
        self.github.goto.assert_not_called()
        link.click.assert_not_called()


class RepositoryRoutingTests(unittest.TestCase):
    def agent(self, last="https://github.com/Shafyydev"):
        agent = MagicMock()
        agent.orchestrator.context = {"last_browser_requested_url": last}
        agent.execute_tool.return_value = {"success": True, "message": "Requested GitHub navigation."}
        agent._reply.side_effect = lambda result, message: (message, result["success"])
        return agent

    def test_logged_repo_commands_win_before_any_folder_or_os_lookup(self):
        for phrase in ("Go to the TARS repository.", "Open the TARS, Rappo.", "Open my TARS repo on GitHub"):
            agent = self.agent()
            with patch.object(fast_paths.tools, "resolve_system_target") as folders:
                result = fast_paths.execute_fast_path(agent, phrase)
            self.assertTrue(result["success"])
            agent.execute_tool.assert_called_once_with("browser_navigate", {"url": REPO})
            folders.assert_not_called()

    def test_explicit_local_intent_not_intercepted_as_web(self):
        for phrase in ("open the local TARS repository", "open TARS folder", "open d:\\codehub\\tars"):
            self.assertIsNone(fast_paths._match_github_navigation(self.agent(), phrase))

    def test_repo_pull_requests_stay_under_same_repository(self):
        agent = self.agent(REPO)
        fast_paths.execute_fast_path(agent, "Open pull requests")
        agent.execute_tool.assert_called_once_with("browser_navigate", {"url": REPO + "/pulls"})

    def test_unknown_repository_deferred_without_fuzzy_folder_lookup(self):
        agent = self.agent()
        agent._should_route_to_whatsapp_agent.return_value = False
        with patch.object(fast_paths.tools, "resolve_system_target") as folders:
            result, stop = fast_paths._match_whatsapp_and_launch(agent, "open unknown repository")
        self.assertIsNone(result)
        self.assertTrue(stop)
        folders.assert_not_called()

    def test_requested_and_verified_urls_are_distinct(self):
        from core.brain import TARSAgent
        agent = TARSAgent.__new__(TARSAgent)
        agent.orchestrator = SimpleNamespace(context={"last_browser_url": "https://old.example"})
        agent._remember_browser_navigation("browser_navigate", {"url": REPO},
                                           {"success": True, "requested_url": REPO, "navigation_verified": False})
        self.assertEqual(agent.orchestrator.context["last_browser_requested_url"], REPO)
        self.assertIsNone(agent.orchestrator.context["last_browser_url"])
        agent._remember_browser_navigation("browser_navigate", {"url": REPO},
                                           {"success": True, "url": REPO, "navigation_verified": True})
        self.assertEqual(agent.orchestrator.context["last_browser_url"], REPO)


if __name__ == "__main__":
    unittest.main()
