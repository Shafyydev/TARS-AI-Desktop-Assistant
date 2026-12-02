import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core import app_routing, fast_paths
from core.orchestrator import TaskOrchestrator


class WhatsAppIntentGuardTests(unittest.TestCase):
    def test_unrelated_speech_does_not_open_a_contact(self):
        agent = MagicMock()
        agent.whatsapp_state.search_results = []
        agent._should_route_to_whatsapp_agent.return_value = False
        agent._has_contextual_whatsapp_token.return_value = False
        agent._should_defer_for_pending_whatsapp_selection.return_value = False
        with patch('core.app_routing.current_workspace', return_value={'kind': 'whatsapp'}), \
                patch('tools.get_running_windows', return_value=['WhatsApp']):
            for phrase in ('Move to the Fortran.', 'Fortran', 'But if you hear this iPad, you can use the phone to use the phone.'):
                fast_paths.execute_fast_path(agent, phrase)
        self.assertFalse(any(call.args[0] in {'search_contacts', 'open_whatsapp_chat', 'open_whatsapp'}
                             for call in agent.execute_tool.call_args_list))

    def test_unrelated_turn_does_not_inherit_contact_access_from_history(self):
        orch = TaskOrchestrator.__new__(TaskOrchestrator)
        orch.context = {}
        orch.agent = MagicMock()
        state = SimpleNamespace(active_chat='Alice', last_search_query='Alice', search_results=[{'name': 'Alice'}])
        request = 'Move to the Fortran.'
        for workspace in ({'kind': 'whatsapp'}, {'kind': 'browser'}):
            orch._workspace_request = (request, workspace)
            names = orch._select_tool_names(orch.MODEL_TOOL_NAMES, request, state,
                                            [{'content': 'Search Alice on WhatsApp'}])
            self.assertNotIn('search_contacts', names)
            for tool in ('open_whatsapp', 'search_contacts', 'resolve_contact', 'open_whatsapp_chat', 'open_chat'):
                result = orch._llm_tool_executor(tool, {'query': 'Fortran'})
                self.assertFalse(result['success'])
            self.assertFalse(orch._llm_tool_executor('launch_application', {'app_name': 'WhatsApp'})['success'])
        orch.agent.execute_tool.assert_not_called()

    def test_explicit_requests_and_pending_selection_remain_available(self):
        state = SimpleNamespace(search_results=[{'name': 'Alice'}])
        whatsapp = {'kind': 'whatsapp'}
        for request in ('search Alice on WhatsApp', 'open chat with Alice', 'send a message to Alice'):
            self.assertTrue(app_routing.permits_whatsapp_contact_action(request, {'kind': 'browser'}, state))
        self.assertTrue(app_routing.permits_whatsapp_contact_action('search for Alice', whatsapp, state))
        self.assertTrue(app_routing.permits_whatsapp_contact_action('open the first one', whatsapp, state))
        self.assertFalse(app_routing.permits_whatsapp_contact_action('open the first one', {'kind': 'browser'}, state))
        self.assertFalse(app_routing.permits_whatsapp_contact_action('open the first one', whatsapp, None))
        with patch('core.app_routing.current_workspace', return_value=whatsapp):
            self.assertIsNone(app_routing.route('go to the fortran'))


if __name__ == '__main__':
    unittest.main()
