"""Browser/vision regressions. All desktop input and cloud calls are mocked."""
from contextlib import ExitStack
import itertools
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from tools import browser_automation as ba, browser_session as native, gui_tools as gui, ui_automation as uia
from tools.youtube_controls import choose_video, video_id
from core import fast_paths

SEARCH = "https://www.youtube.com/results?search_query=NASA"
WATCH = "https://www.youtube.com/watch?v=nfhDuOHMp0A"


def candidate(url=WATCH, x=300, y=300, **extra):
    return {"url": url, "title": "First video", "x": x, "y": y, "visible": True, "sponsored": False, **extra}


class VideoSelectionTests(unittest.TestCase):
    def test_video_url_must_be_a_real_youtube_watch_link(self):
        self.assertEqual(video_id(WATCH), "nfhDuOHMp0A")
        for url in ("https://youtube.com.evil/watch?v=abc", "https://youtube.com/@NASA", "https://youtube.com/shorts/abc", ""):
            self.assertIsNone(video_id(url))

    def test_visual_order_skips_channels_shorts_ads_and_hidden_links(self):
        later = candidate("https://youtube.com/watch?v=second", y=470)
        rows = [later, candidate("https://youtube.com/@NASA", y=100),
                candidate("https://youtube.com/watch?v=ad", y=150, sponsored=True),
                candidate("https://youtube.com/watch?v=hidden", y=200, visible=False),
                candidate("https://youtube.com/shorts/short", y=220), candidate()]
        self.assertEqual(choose_video(rows)["url"], WATCH)

    def test_current_video_is_not_selected_again_as_a_recommendation(self):
        other = candidate("https://youtube.com/watch?v=second", y=470)
        self.assertEqual(choose_video([candidate(), other], current_url=WATCH), other)


class NativeYoutubeTests(unittest.TestCase):
    def run_click(self, state, *, reuse=True):
        element = MagicMock()
        states = itertools.chain([SEARCH, SEARCH], itertools.repeat(WATCH))
        with ExitStack() as stack:
            stack.enter_context(patch.object(native, "focus_browser", return_value={"hwnd": 7}))
            stack.enter_context(patch.object(native, "_reuse_site_tab", return_value=reuse))
            stack.enter_context(patch.object(native, "_address", side_effect=lambda _: next(states)))
            stack.enter_context(patch.object(native, "_assert_foreground"))
            stack.enter_context(patch.object(native, "_video_links", return_value=[candidate(element=element)]))
            stack.enter_context(patch.object(native, "_value", return_value=WATCH))
            activate = stack.enter_context(patch.object(native, "_activate"))
            stack.enter_context(patch.object(native, "_player_state", return_value=state))
            stack.enter_context(patch.object(native.time, "sleep"))
            keys = stack.enter_context(patch("tools.gui_tools.press_keys"))
            if not reuse:
                with self.assertRaisesRegex(RuntimeError, "existing YouTube"):
                    native.click_first_video()
                activate.assert_not_called()
                keys.assert_not_called()
                return None
            result = native.click_first_video()
            keys.assert_not_called()
            activate.assert_called_once_with({"hwnd": 7}, element)
            return result

    def test_verified_native_link_and_playback_use_existing_window(self):
        result = self.run_click({"position": 3, "pause": True, "play": None, "audio": True})
        self.assertTrue(result["navigation_verified"])
        self.assertTrue(result["playback_verified"])
        self.assertEqual(result["hwnd"], 7)

    def test_opened_page_without_playback_evidence_is_not_reported_playing(self):
        result = self.run_click({"position": 0, "pause": True, "play": None, "audio": False})
        self.assertTrue(result["success"])
        self.assertFalse(result["playback_verified"])
        self.assertIn("not yet confirmed", result["message"])

    def test_absent_youtube_tab_cannot_navigate_over_dashboard(self):
        self.run_click({}, reuse=False)

    def test_seek_uses_range_value_interface_and_selected_tab_audio(self):
        player, slider, pause, tab = MagicMock(), MagicMock(), MagicMock(), MagicMock()
        slider.element_info.name = "Seek slider"
        slider.iface_range_value.CurrentValue = 3
        pause.element_info.name = "Pause (k)"
        tab.element_info.name = "Video - YouTube - Audio playing"
        tab.is_selected.return_value = True
        player.descendants.side_effect = lambda control_type: [slider] if control_type == "Slider" else [pause]
        window = MagicMock()
        window.child_window.return_value.wrapper_object.return_value = player
        with patch.object(native, "_uia_window", return_value=window), patch.object(native, "_browser_tabs", return_value=[tab]):
            state = native._player_state({"hwnd": 7})
        self.assertEqual(state["position"], 3)
        self.assertTrue(state["pause"] and state["audio"])

    def test_uia_link_value_falls_back_to_legacy_accessible_value(self):
        link = MagicMock()
        link.iface_value.CurrentValue = None
        link.legacy_properties.return_value = {"Value": WATCH}
        self.assertEqual(native._value(link), WATCH)


class DomYoutubeTests(unittest.TestCase):
    def page(self, playback):
        page, links, play = MagicMock(), MagicMock(), MagicMock()
        page.url = SEARCH
        links.evaluate_all.return_value = [candidate(index=2)]
        links.nth.return_value.get_attribute.return_value = WATCH
        page.locator.side_effect = lambda selector: links if selector.startswith("a[") else play
        page.evaluate.side_effect = playback
        play.count.return_value = 1
        play.first.is_visible.return_value = True
        return page, links, play

    def click(self, page):
        def selected(current, _link):
            current.url = WATCH
            return current
        with patch.object(ba, "_same_tab_click", side_effect=selected):
            return ba._youtube_first_video(page)

    def test_dom_playback_requires_time_advancing_and_resumes_paused_player(self):
        page, links, play = self.page([{"time": 0, "paused": True, "ready": 4, "ad": False},
                                       {"time": 1, "paused": False, "ready": 4, "ad": False}])
        result = self.click(page)
        self.assertTrue(result["playback_verified"])
        links.nth.assert_called_once_with(2)
        play.first.click.assert_called_once()

    def test_buffering_page_is_not_claimed_to_be_playing(self):
        page, _, _ = self.page(itertools.repeat({"time": 0, "paused": False, "ready": 1, "ad": False}))
        self.assertFalse(self.click(page)["playback_verified"])

    def test_ad_is_reported_separately(self):
        page, _, play = self.page([{"time": 1, "paused": False, "ready": 4, "ad": True}])
        result = self.click(page)
        self.assertTrue(result["ad_playing"])
        self.assertFalse(result["playback_verified"])
        play.first.click.assert_not_called()

    def test_home_channel_and_watch_pages_use_video_selection_too(self):
        for url in ("https://youtube.com", "https://youtube.com/@NASA", WATCH):
            page = MagicMock(url=url)
            with patch.object(ba, "_ensure_browser", return_value=page), \
                    patch.object(ba, "_youtube_first_video", return_value={"success": True}) as select:
                self.assertTrue(ba.browser_click_first_result()["success"])
            select.assert_called_once_with(page)

    def test_missing_dom_uses_native_selection_instead_of_launching_browser(self):
        with patch.object(ba, "_ensure_browser", side_effect=ba.BrowserReuseRequired("no DOM")), \
                patch.object(native, "click_first_video", return_value={"success": True}) as native_click:
            self.assertTrue(ba.browser_click_first_result("youtube_video")["success"])
        native_click.assert_called_once()

    def test_generic_result_failure_does_not_select_an_unrelated_youtube_tab(self):
        with patch.object(ba, "_ensure_browser", side_effect=ba.BrowserReuseRequired("no DOM")), \
                patch.object(native, "click_first_video") as native_click, \
                patch.object(native, "click_first_search_result", side_effect=RuntimeError("not a search page")):
            self.assertFalse(ba.browser_click_first_result()["success"])
        native_click.assert_not_called()


class ScreenFeedbackTests(unittest.TestCase):
    def test_capture_without_understanding_is_a_description_failure(self):
        with patch.object(gui, "inspect_screen", return_value={"success": True, "vision_used": False,
                  "reading_mode": "capture_only", "description": "Active window: browser"}):
            result = gui.describe_screen()
        self.assertFalse(result["success"])
        self.assertIn("could not read", result["error"])

    def test_accessibility_fallback_is_explicit_not_fake_vision(self):
        with patch.object(gui, "inspect_screen", return_value={"success": True, "vision_used": False,
                   "accessibility_used": True, "reading_mode": "accessibility_only",
                   "description": "Visual analysis unavailable. Visible controls: Play, Pause."}):
            result = gui.describe_screen()
        self.assertTrue(result["success"])
        self.assertFalse(result["vision_used"])
        self.assertEqual(result["reading_mode"], "accessibility_only")

    def test_screenshot_filenames_do_not_collide_in_the_same_clock_tick(self):
        with tempfile.TemporaryDirectory() as directory:
            module_file = str(Path(directory) / "tools/gui_tools.py")
            image = Image.new("RGB", (32, 32), "navy")
            with patch.object(gui, "__file__", module_file), patch.object(gui.time, "time_ns", return_value=123), \
                    patch.object(gui.pyautogui, "screenshot", return_value=image):
                first, second = gui.take_screenshot(), gui.take_screenshot()
            self.assertNotEqual(first["filepath"], second["filepath"])
            self.assertTrue(Path(first["filepath"]).exists() and Path(second["filepath"]).exists())

    def test_focus_change_prevents_wrong_window_image_analysis(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.png"
            Image.new("RGB", (64, 64), "navy").save(path)
            with patch.object(gui, "take_screenshot", return_value={"success": True, "filepath": str(path)}), \
                    patch.object(gui, "get_screen_dimensions", return_value={"width": 64, "height": 64}), \
                    patch.object(gui, "get_mouse_position", return_value={"x": 0, "y": 0}), \
                    patch("tools.ui_automation.get_active_window", side_effect=[{"success": True, "title": "A", "hwnd": 1}, {"success": True, "title": "B", "hwnd": 2}]), \
                    patch("tools.ui_automation.get_ui_elements", return_value={"success": True, "elements": []}), \
                    patch("core.llm_provider.LLMProvider") as provider:
                result = gui.inspect_screen()
            provider.assert_not_called()
            self.assertTrue(result["capture_context_changed"])
            self.assertIsNone(result["screenshot_path"])

    def test_hidden_controls_are_not_reported_as_visible(self):
        hidden, visible, window = MagicMock(), MagicMock(), MagicMock()
        hidden.is_visible.return_value = False
        visible.is_visible.return_value = True
        visible.window_text.return_value = "Visible video"
        visible.element_info.control_type = "Hyperlink"
        window.descendants.return_value = [hidden, visible]
        with patch.object(uia, "_resolve_uia_window", return_value=(window, None)):
            result = uia.get_ui_elements()
        self.assertEqual([e["name"] for e in result["elements"]], ["Visible video"])


class VideoRoutingTests(unittest.TestCase):
    def test_play_first_video_has_a_direct_verified_browser_route(self):
        agent = MagicMock()
        agent.execute_tool.return_value = {"success": False, "error": "No verified video"}
        agent._reply.side_effect = lambda result, text: (result.get("error") or text, result["success"])
        for text in ("play the first video", "open first video", "click on the first video", "play first video on youtube"):
            agent.execute_tool.reset_mock()
            with patch("core.app_routing.current_workspace", return_value={"kind": "browser", "site": "youtube.com"}):
                result = fast_paths._match_gui_input(agent, text)
            self.assertFalse(result["success"])
            agent.execute_tool.assert_called_once_with("browser_click_first_result", {"intent_filter": "youtube_video"})

    def test_video_followup_tool_filter_includes_browser_and_screen_controls(self):
        from core.orchestrator import TaskOrchestrator
        orchestrator = TaskOrchestrator.__new__(TaskOrchestrator)
        orchestrator.context = {"last_browser_requested_url": "https://youtube.com"}
        selected = orchestrator._select_tool_names(TaskOrchestrator.MODEL_TOOL_NAMES, "play the first one")
        self.assertTrue({"browser_click_first_result", "describe_screen", "get_ui_elements"} <= selected)


if __name__ == "__main__":
    unittest.main()
