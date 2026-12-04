import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core import fast_paths
from tools import browser_automation as browser, browser_session as native, interaction_tools

SEARCH = 'https://www.google.com/search?q=11+labs'


def rectangle(top=0, left=0, right=900, bottom=800):
    return SimpleNamespace(top=top, left=left, right=right, bottom=bottom,
                           width=lambda: right-left, height=lambda: bottom-top)


def link(url, title, top, sponsored=False):
    item = MagicMock()
    item.element_info.name = title
    item.rectangle.return_value = rectangle(top, 10, 500, top+30)
    item.is_visible.return_value = True
    item.is_enabled.return_value = True
    item.iface_value.CurrentValue = url
    parent = MagicMock()
    parent.element_info = SimpleNamespace(name='Sponsored' if sponsored else '', automation_id='', control_type='Group')
    parent.parent.return_value.element_info = SimpleNamespace(name='', automation_id='', control_type='Document')
    item.parent.return_value = parent
    return item


class VisibleSearchResultTests(unittest.TestCase):
    def test_spoken_elevenlabs_opens_verified_site(self):
        agent = MagicMock()
        agent.orchestrator.context = {}
        agent.execute_tool.return_value = {'success': True, 'message': 'Opening ElevenLabs.'}
        agent._reply.side_effect = lambda result, fallback: (result.get('message', fallback), result['success'])
        for prompt in ('Go to 11 labs.', 'Open ElevenLabs', 'Go to eleven labs'):
            agent.execute_tool.reset_mock()
            result = fast_paths.execute_fast_path(agent, prompt)
            self.assertTrue(result['success'])
            expected = (('open_url', {'url': 'https://elevenlabs.io/', 'new_tab': True})
                        if prompt.startswith('Open') else ('switch_site_tab', {'site': 'https://elevenlabs.io/'}))
            agent.execute_tool.assert_called_once_with(*expected)

    def test_open_first_link_does_not_search_for_those_words(self):
        agent = MagicMock()
        agent.execute_tool.return_value = {'success': True, 'message': 'Opening the first search result.'}
        agent._reply.side_effect = lambda result, fallback: (result.get('message', fallback), result['success'])
        for prompt in ('Open the first link.', 'click the first result', 'open top search result'):
            agent.execute_tool.reset_mock()
            result = fast_paths.execute_fast_path(agent, prompt)
            self.assertTrue(result['success'])
            agent.execute_tool.assert_called_once_with('smart_click', {'target': 'first result'})

    def test_browser_smart_click_calls_first_result_selector(self):
        with patch.object(interaction_tools, 'get_active_window_context', return_value={'category': 'browser', 'title': 'Brave'}), \
             patch.object(browser, 'browser_click_first_result', return_value={'success': True}) as select:
            self.assertTrue(interaction_tools.smart_click('first result')['success'])
        select.assert_called_once_with()

    def test_native_fallback_opens_visible_result_in_site_tab(self):
        ad = link('https://ad.example/', 'Ad', 20, sponsored=True)
        result = link('https://elevenlabs.io/', 'ElevenLabs', 100)
        hidden = link('https://hidden.example/', 'Hidden', 40)
        hidden.is_visible.return_value = False
        doc = MagicMock()
        doc.rectangle.return_value = rectangle()
        doc.descendants.return_value = [result, hidden, ad]
        window = {'hwnd': 7}
        with patch.object(native, 'focus_browser', return_value=window), \
             patch.object(native, '_assert_foreground'), \
             patch.object(native, '_address', return_value=SEARCH), \
             patch.object(native, '_visible_document', return_value=doc), \
             patch.object(native, 'navigate', return_value={'success': True, 'navigation_verified': True}) as navigate:
            found = native.click_first_search_result()
        navigate.assert_called_once_with('https://elevenlabs.io/')
        self.assertTrue(found['success'])
        self.assertEqual(found['clicked_title'], 'ElevenLabs')

    def test_changed_tab_stops_before_navigation(self):
        doc = MagicMock()
        doc.rectangle.return_value = rectangle()
        doc.descendants.return_value = [link('https://example.com/', 'Result', 100)]
        with patch.object(native, 'focus_browser', return_value={'hwnd': 7}), \
             patch.object(native, '_assert_foreground'), \
             patch.object(native, '_address', side_effect=[SEARCH, 'https://other.example/']), \
             patch.object(native, '_visible_document', return_value=doc), \
             patch.object(native, 'navigate') as navigate:
            with self.assertRaises(RuntimeError):
                native.click_first_search_result()
        navigate.assert_not_called()

    def test_non_google_page_uses_visible_document_link(self):
        doc = MagicMock()
        doc.rectangle.return_value = rectangle()
        doc.descendants.return_value = [link('https://example.com/about', 'About', 100)]
        with patch.object(native, 'focus_browser', return_value={'hwnd': 7}), \
             patch.object(native, '_assert_foreground'), \
             patch.object(native, '_address', return_value='https://example.com/'), \
             patch.object(native, '_visible_document', return_value=doc), \
             patch.object(native, 'navigate', return_value={'success': True}) as navigate:
            self.assertTrue(native.click_first_search_result()['success'])
        navigate.assert_called_once_with('https://example.com/about')

    def test_native_fallback_rejects_dashboard_and_unknown_address(self):
        for address in ('http://localhost:8765/', None):
            with patch.object(native, 'focus_browser', return_value={'hwnd': 7}), \
                 patch.object(native, '_address', return_value=address), \
                 patch.object(native, 'navigate') as navigate:
                with self.assertRaises(RuntimeError):
                    native.click_first_search_result()
                navigate.assert_not_called()

    def test_disconnected_dom_uses_native_result_path(self):
        with patch.object(browser, '_ensure_browser', side_effect=browser.BrowserReuseRequired('no DOM')), \
             patch.object(native, 'click_first_search_result', return_value={'success': True}) as select:
            self.assertTrue(browser.browser_click_first_result()['success'])
        select.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
