"""Foreground app changes and app-specific searches, with desktop input mocked."""
import unittest
from unittest.mock import MagicMock, patch

from core import fast_paths
from core.brain import TARSAgent
from core.orchestrator import TaskOrchestrator
from tools import browser_session, interaction_tools


YOUTUBE = "https://www.youtube.com/"
BROWSER = {"kind": "browser", "hwnd": 7, "site": "youtube.com", "url": YOUTUBE, "dashboard": False}
WHATSAPP = {"kind": "whatsapp", "hwnd": 8}


class WorkspaceRoutingTests(unittest.TestCase):
    def test_spoken_site_question_reads_actual_tab_without_model_or_screen(self):
        for scope, answer in (
            (BROWSER, "Yes, you're on YouTube."),
            ({"kind": "browser", "url": "brave://newtab/"}, "You're on a new tab."),
            ({"kind": "browser", "url": None}, "I couldn't verify the current website."),
        ):
            with self.subTest(scope=scope), patch.object(interaction_tools, "get_active_workspace", return_value=scope):
                agent = MagicMock()
                result = fast_paths.execute_fast_path(agent, "So it's YouTube?")
                self.assertEqual(result["response"], answer)
                agent.execute_tool.assert_not_called()

    def test_blank_omnibox_can_use_browser_new_tab_document_metadata(self):
        document = MagicMock()
        document.iface_value.CurrentValue = "brave://newtab/"
        with patch.object(browser_session, "_assert_foreground"), \
                patch.object(browser_session, "_address", return_value=None), \
                patch.object(browser_session, "_visible_document", return_value=document):
            self.assertEqual(browser_session.active_page_url(7), "brave://newtab/")

    def test_same_search_follows_current_workspace_across_app_switch(self):
        agent = MagicMock()
        agent.orchestrator.context = {}
        agent._reply.side_effect = TARSAgent._reply
        agent.execute_tool.return_value = {"success": True}
        with patch.object(interaction_tools, "get_active_workspace", side_effect=[WHATSAPP, BROWSER]):
            fast_paths.execute_fast_path(agent, "Search Shafyy")
            fast_paths.execute_fast_path(agent, "Search for Shafyy")
        agent.execute_tool.assert_any_call("search_contacts", {"query": "shafyy"})
        agent.execute_tool.assert_called_with("smart_search", {"query": "shafyy", "engine": "active",
                                                             "expected_hwnd": 7, "expected_url": YOUTUBE})

    def test_navigation_to_aws_never_resolves_a_folder(self):
        agent = MagicMock()
        agent.orchestrator.context = {}
        agent._reply.side_effect = TARSAgent._reply
        agent.execute_tool.return_value = {"success": True, "message": "Opening AWS."}
        with patch.object(interaction_tools, "get_active_workspace", return_value=BROWSER), \
                patch("tools.resolve_system_target") as folders:
            result = fast_paths.execute_fast_path(agent, "Go to AWS")
        folders.assert_not_called()
        agent.execute_tool.assert_called_once_with("switch_site_tab", {"site": "https://aws.amazon.com/"})
        self.assertEqual(result["response"], "Opening AWS.")

    def test_unmapped_open_command_in_browser_uses_web_navigation_intent(self):
        agent = MagicMock()
        agent.orchestrator.context = {}
        agent._reply.side_effect = TARSAgent._reply
        agent.execute_tool.return_value = {"success": True}
        with patch.object(interaction_tools, "get_active_workspace", return_value=BROWSER), \
                patch("tools.resolve_system_target") as folders:
            fast_paths.execute_fast_path(agent, "Open Kubernetes documentation")
        folders.assert_not_called()
        agent.execute_tool.assert_called_once_with("browser_search", {"query": "kubernetes documentation", "engine": "google"})

    def test_active_whatsapp_follow_up_cannot_use_model_filesystem_tools(self):
        orch = TaskOrchestrator.__new__(TaskOrchestrator)
        orch.agent = MagicMock()
        orch._workspace_request = ("Read the latest one", WHATSAPP)
        names = orch._select_tool_names(orch.MODEL_TOOL_NAMES, request="Read the latest one")
        self.assertIn("get_latest_message", names)
        self.assertNotIn("open_folder", names)
        self.assertFalse(orch._llm_tool_executor("open_folder", {"folder_path": "Downloads"})["success"])
        orch.agent.execute_tool.assert_not_called()

    def test_browser_tab_change_prevents_search(self):
        with patch.object(interaction_tools, "get_active_workspace", return_value={**BROWSER, "url": "https://example.com/"}), \
                patch.object(browser_session, "search_page") as search:
            result = interaction_tools.smart_search("NASA", engine="active", expected_hwnd=7, expected_url=YOUTUBE)
        self.assertFalse(result["success"])
        search.assert_not_called()

    def test_process_wins_over_misleading_window_title(self):
        with patch("tools.ui_automation.get_active_window", return_value={"success": True, "title": "YouTube - Brave", "hwnd": 7}), \
                patch.object(interaction_tools, "_foreground_process", return_value=(19, "notepad.exe")), \
                patch.object(browser_session, "active_page_url") as read_url:
            self.assertEqual(interaction_tools.get_active_workspace()["kind"], "editor")
        read_url.assert_not_called()


class PageSearchTests(unittest.TestCase):
    def test_youtube_combo_box_sets_query_and_submits_without_keyboard_input(self):
        document, field, button = MagicMock(), MagicMock(), MagicMock()
        field.element_info.name = button.element_info.name = "Search"
        field.iface_value.CurrentIsReadOnly = False
        field.iface_value.CurrentValue = "TTFSN"
        field.parent.return_value.element_info.control_type = "Group"
        field.parent.return_value.descendants.return_value = [button]
        document.descendants.side_effect = lambda control_type: [field] if control_type == "ComboBox" else []
        results_url = "youtube.com/results?search_query=TTFSN"
        page = {"url": YOUTUBE}

        def activate(window, control):
            self.assertIs(control, button)
            page["url"] = results_url

        with patch.object(browser_session, "active_page_url", side_effect=lambda hwnd: page["url"]), \
                patch.object(browser_session, "_assert_foreground"), \
                patch.object(browser_session, "_visible_document", return_value=document), \
                patch.object(browser_session, "_activate", side_effect=activate), \
                patch("tools.gui_tools.press_keys") as keys:
            self.assertTrue(browser_session.search_page(7, YOUTUBE, "TTFSN")["navigation_verified"])
        field.iface_value.SetValue.assert_called_once_with("TTFSN")
        keys.assert_not_called()

    def test_youtube_does_not_submit_when_combobox_value_is_unchanged(self):
        document, field, button = MagicMock(), MagicMock(), MagicMock()
        field.element_info.name = button.element_info.name = "Search"
        field.iface_value.CurrentIsReadOnly = False
        field.iface_value.CurrentValue = "old query"
        field.parent.return_value.element_info.control_type = "Group"
        field.parent.return_value.descendants.return_value = [button]
        document.descendants.side_effect = lambda control_type: [field] if control_type == "ComboBox" else []
        with patch.object(browser_session, "active_page_url", return_value=YOUTUBE), \
                patch.object(browser_session, "_assert_foreground"), \
                patch.object(browser_session, "_visible_document", return_value=document), \
                patch.object(browser_session, "_activate") as submit:
            with self.assertRaisesRegex(RuntimeError, "didn't accept the query"):
                browser_session.search_page(7, YOUTUBE, "TTFSN")
        submit.assert_not_called()

    def test_youtube_search_uses_page_edit_without_address_bar_shortcut(self):
        document, field = MagicMock(), MagicMock()
        field.element_info.name = "Search"
        document.descendants.return_value = [field]
        with patch.object(browser_session, "active_page_url", return_value=YOUTUBE), \
                patch.object(browser_session, "_assert_foreground"), \
                patch.object(browser_session, "_visible_document", return_value=document), \
                patch.object(interaction_tools, "copy_to_clipboard", return_value=True) as clipboard, \
                patch("tools.gui_tools.press_keys", return_value={"success": True}) as keys:
            self.assertTrue(browser_session.search_page(7, YOUTUBE, "NASA")["success"])
        field.set_focus.assert_called_once_with()
        clipboard.assert_called_once_with("NASA")
        self.assertEqual([call.args[0] for call in keys.call_args_list], [["ctrl", "a"], ["ctrl", "v"], ["enter"]])

    def test_failed_search_box_focus_never_types_or_submits(self):
        document, field = MagicMock(), MagicMock()
        field.element_info.name = "Search"
        field.has_keyboard_focus.return_value = False
        document.descendants.return_value = [field]
        with patch.object(browser_session, "active_page_url", return_value=YOUTUBE), \
                patch.object(browser_session, "_assert_foreground"), \
                patch.object(browser_session, "_visible_document", return_value=document), \
                patch("tools.gui_tools.press_keys") as keys:
            with self.assertRaisesRegex(RuntimeError, "couldn't focus"):
                browser_session.search_page(7, YOUTUBE, "NASA")
        keys.assert_not_called()
