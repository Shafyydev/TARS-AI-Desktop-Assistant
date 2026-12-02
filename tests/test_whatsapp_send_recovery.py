"""Regressions for the reported self-chat verification and spoken follow-up failures.

All send tools, GUI input, and desktop discovery are mocked. No messages are sent.
"""
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from core.brain import TARSAgent
from core.memory import MemoryStore, set_default_memory
from core.whatsapp_state import reset_whatsapp_state_manager
import tools.whatsapp_desktop as wd
from test_whatsapp_agent import _make_whatsapp_window, _make_ctrl

SELF = "Shafyy 🤍 (You)"


class HeaderRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.state = reset_whatsapp_state_manager()

    def tearDown(self):
        reset_whatsapp_state_manager()

    def test_embedded_button_only_header_verifies_selected_self_chat(self):
        window = _make_whatsapp_window(header_name=SELF)
        button = _make_ctrl(name="Contact info " + SELF, control_type="Button")
        window.descendants.side_effect = lambda control_type=None: [button] if control_type == "Button" else []
        with patch.object(wd, "_is_live_os_window", return_value=False):
            self.assertEqual(wd.verify_whatsapp_chat_header(window, SELF), wd.VERIFIED)
            self.assertEqual(wd.verify_whatsapp_chat_header(window, "Shafyy Scholarship"), wd.MISMATCH)

    def test_contact_search_fuzziness_cannot_verify_a_recipient(self):
        window = _make_whatsapp_window(header_name="Shafyy Scholarship")
        self.assertIsNotNone(wd.contact_match_tier("Shafyy", "Shafyy Scholarship"))
        self.assertEqual(wd.verify_whatsapp_chat_header(window, "Shafyy"), wd.MISMATCH)
        self.assertEqual(wd.verify_whatsapp_chat_header(object(), "Shafyy"), wd.UNKNOWN)
        emoji_sibling = _make_whatsapp_window(header_name="Shafyy 🔥 (You)")
        self.assertEqual(wd.verify_whatsapp_chat_header(emoji_sibling, SELF), wd.MISMATCH)

    def test_explicit_current_contact_does_not_repeat_search(self):
        window = _make_whatsapp_window(header_name=SELF)
        ctx = dict(success=True, window=window, dom_root=window, is_real_win=True, cw_hwnd=None)
        with patch.object(wd, "_ensure_whatsapp_desktop_active", return_value=ctx), patch.object(wd, "_populate_search_box") as search:
            result = wd.open_whatsapp_chat(SELF)
        self.assertTrue(result["already_open"])
        self.assertEqual(result["contact"], SELF)
        search.assert_not_called()

    def test_mismatch_invalidates_stale_verified_state_without_sending(self):
        self.state.record_verified_chat(SELF)
        window = _make_whatsapp_window(header_name="Shafyy Scholarship")
        with patch("tools.interaction_tools.open_whatsapp_chat", return_value={"success": True, "contact": SELF}), \
             patch.object(wd, "whatsapp_desktop_windows", return_value=[window]), \
             patch.object(wd, "_call_gui_press_keys") as keys:
            result = wd.send_whatsapp_message("Shafyy", "Hi, hello, how are you?")
        self.assertEqual(result["verification"], wd.MISMATCH)
        self.assertIs(result["send_attempted"], False)
        self.assertTrue(result["retryable"])
        self.assertEqual(result["contact"], SELF)
        self.assertFalse(self.state.snapshot()["verified_state"]["active_chat_verified"])
        keys.assert_not_called()

    def test_switching_chat_during_composition_never_presses_enter(self):
        composer = _make_ctrl(name="Type a message", control_type="Edit", auto_value="hi")
        window = _make_whatsapp_window(header_name=SELF, composer=composer)
        with patch("tools.interaction_tools.open_whatsapp_chat", return_value={"success": True, "contact": SELF}), \
             patch.object(wd, "whatsapp_desktop_windows", return_value=[window]), \
             patch.object(wd, "_call_verify_header", side_effect=[wd.VERIFIED, wd.MISMATCH]), \
             patch.object(wd, "_find_chrome_widget_hwnd", return_value=None), \
             patch.object(wd.time, "sleep"), patch.object(wd, "_call_gui_press_keys") as keys:
            result = wd.send_whatsapp_message(SELF, "hi")
        self.assertEqual(result["verification"], wd.MISMATCH)
        self.assertFalse(result["send_attempted"])
        keys.assert_not_called()

    def test_selected_self_chat_can_dispatch_one_send_when_header_and_text_match(self):
        composer = _make_ctrl(name="Type a message", control_type="Edit", auto_value="hi")
        composer.get_value.side_effect = ["hi", "", "", "", ""]
        window = _make_whatsapp_window(header_name=SELF, composer=composer)
        with patch("tools.interaction_tools.open_whatsapp_chat", return_value={"success": True, "contact": SELF}), \
             patch.object(wd, "whatsapp_desktop_windows", return_value=[window]), \
             patch.object(wd, "_find_chrome_widget_hwnd", return_value=None), \
             patch.object(wd.time, "sleep"), patch.object(wd, "_call_gui_press_keys") as keys:
            result = wd.send_whatsapp_message(SELF, "hi")
        self.assertTrue(result["success"])
        keys.assert_called_once_with(["enter"])
        self.assertEqual(result["verification"], "UNCONFIRMED")

    def test_ambiguity_keeps_selection_pending_after_tool_failure(self):
        self.state.record_search("Shafyy", [{"name": SELF}, {"name": "Shafyy Scholarship"}])
        self.state.record_action_outcome("open_whatsapp_chat", success=False, verified=False, error="Which one?")
        self.assertEqual(self.state.workflow_status, "awaiting_user_selection")


class SpokenRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.memory = MemoryStore(db_path=Path(self.temp.name) / "test.db")
        reset_whatsapp_state_manager()
        with patch("core.brain.MemoryStore", return_value=self.memory), patch.object(TARSAgent, "_init_llm_client"):
            self.agent = TARSAgent()
        self.agent.orchestrator.llm = Mock()
        self.agent.last_whatsapp_contact = None
        self.agent.confirmation_callback = Mock(return_value=True)
        self.failed = dict(success=False, verified=False, contact=SELF, verification=wd.MISMATCH,
                           send_attempted=False, retryable=True, error="Recipient mismatch. No message was sent. Say retry.")

    def tearDown(self):
        reset_whatsapp_state_manager()
        self.memory.close()
        set_default_memory(None)
        self.temp.cleanup()

    def test_yes_after_explanation_retries_exact_unsent_draft_once(self):
        send = Mock(side_effect=[dict(self.failed), {"success": True, "verification": "VERIFIED", "contact": SELF, "message": "Sent."}])
        self.agent.tool_registry["send_whatsapp_message"] = send
        self.agent.execute_tool("send_whatsapp_message", {"contact_name": "Shafyy", "message": "Hi, hello, how are you?"})
        explanation = self.agent.run_agent_loop("What happened to us?")
        self.assertIn("Recipient mismatch", explanation["response"])
        self.assertEqual(send.call_count, 1)
        result = self.agent.run_agent_loop("Yes.")
        self.assertTrue(result["success"])
        self.assertEqual(send.call_count, 2)
        self.assertEqual(send.call_args.kwargs, {"contact_name": SELF, "message": "Hi, hello, how are you?"})
        self.agent.confirmation_callback.assert_called_once()
        self.agent.orchestrator.llm.run_tool_agent_loop.assert_not_called()

    def test_yes_without_retry_does_not_search_for_contact_yes(self):
        open_chat = Mock()
        self.agent.tool_registry["open_whatsapp_chat"] = open_chat
        with patch("tools.get_running_windows", return_value=["WhatsApp"]):
            result = self.agent.run_agent_loop("Yes.")
        self.assertFalse(result["success"])
        self.assertIn("no pending action", result["response"])
        open_chat.assert_not_called()

    def test_expired_or_cancelled_draft_cannot_send(self):
        send = Mock(return_value=dict(self.failed))
        self.agent.tool_registry["send_whatsapp_message"] = send
        self.agent.execute_tool("send_whatsapp_message", {"contact_name": SELF, "message": "hi"})
        self.agent.pending_whatsapp_retry["created_at"] = time.monotonic() - 121
        self.agent.run_agent_loop("yes")
        self.assertEqual(send.call_count, 1)
        self.agent.execute_tool("send_whatsapp_message", {"contact_name": SELF, "message": "hi"})
        self.agent.run_agent_loop("cancel")
        self.agent.run_agent_loop("yes")
        self.assertEqual(send.call_count, 2)

    def test_unconfirmed_delivery_is_never_saved_as_retryable_draft(self):
        send = Mock(return_value={"success": True, "verified": False, "verification": "UNCONFIRMED", "contact": SELF})
        self.agent.tool_registry["send_whatsapp_message"] = send
        self.agent.execute_tool("send_whatsapp_message", {"contact_name": SELF, "message": "hi"})
        self.agent.run_agent_loop("yes")
        self.assertIsNone(self.agent.pending_whatsapp_retry)
        send.assert_called_once()

    def test_qualified_yes_is_not_approval_and_new_instruction_clears_old_draft(self):
        send = Mock(return_value=dict(self.failed))
        self.agent.tool_registry["send_whatsapp_message"] = send
        for request in ("yes but don't send", "open another app"):
            self.agent.execute_tool("send_whatsapp_message", {"contact_name": SELF, "message": "hi"})
            before = send.call_count
            self.assertIsNone(self.agent._handle_whatsapp_retry(request))
            self.assertIsNone(self.agent.pending_whatsapp_retry)
            self.assertEqual(send.call_count, before)

    def test_first_one_uses_stored_selection_without_blind_enter(self):
        state = self.agent.whatsapp_state
        state.record_search("Shafyy", [{"name": SELF}, {"name": "Shafyy Scholarship"}])
        opened = Mock(return_value={"success": True, "verified": True, "contact": SELF, "message": "Opened self chat."})
        self.agent.tool_registry["open_whatsapp_chat"] = opened
        with patch("tools.press_keys") as keys, \
                patch("core.app_routing.current_workspace", return_value={"kind": "whatsapp"}):
            result = self.agent.run_agent_loop("Open the first one.")
        self.assertTrue(result["success"])
        opened.assert_called_once_with(contact_name="first one")
        keys.assert_not_called()
        self.agent.orchestrator.llm.run_tool_agent_loop.assert_not_called()

    def test_model_cannot_retry_a_failed_send_with_reply_alias(self):
        send, reply = Mock(return_value=dict(self.failed)), Mock()
        self.agent.tool_registry["send_whatsapp_message"] = send
        self.agent.tool_registry["reply_to_message"] = reply
        self.agent.orchestrator._llm_tool_executor("send_whatsapp_message", {"contact_name": SELF, "message": "hi"})
        result = self.agent.orchestrator._llm_tool_executor("reply_to_message", {"contact": SELF, "message": "hi"})
        self.assertFalse(result["success"])
        self.assertIn("Stop trying send aliases", result["error"])
        reply.assert_not_called()
        self.agent.confirmation_callback.assert_called_once()

    def test_confirmation_wait_is_measured_and_reset_on_the_next_turn(self):
        self.agent.tool_registry["send_whatsapp_message"] = Mock(return_value=dict(self.failed))
        with patch("core.brain.time.perf_counter", side_effect=[10., 12.5]):
            self.agent.execute_tool("send_whatsapp_message", {"contact_name": SELF, "message": "hi"})
        self.assertAlmostEqual(self.agent._confirmation_wait_seconds, 2.5)
        self.agent.run_agent_loop("yes")
        self.assertEqual(self.agent._confirmation_wait_seconds, 0.)


if __name__ == "__main__":
    unittest.main()
