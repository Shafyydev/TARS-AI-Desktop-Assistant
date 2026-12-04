"""An unavailable personalized wake configuration must not process voice commands."""
import io
import unittest
from unittest.mock import MagicMock, patch

import main


class WakeFallbackTests(unittest.TestCase):
    def test_noninteractive_review_failure_switches_to_typed_without_listening(self):
        agent = MagicMock()
        agent.settings = {'voice': {}}
        listener = MagicMock()
        speaker = MagicMock()
        speaker.fast_voice = True
        argv = ['main.py', '--no-dashboard', '--hey-tars-config', 'not-ready.json']
        with patch.object(main.sys, 'argv', argv), patch.object(main.sys, 'stdin', io.StringIO()), \
             patch.object(main, 'TARSAgent', return_value=agent), \
             patch.object(main, 'VoiceSpeaker', return_value=speaker), \
             patch.object(main, 'VoiceListener', return_value=listener), \
             patch.object(main, 'render_hud'), patch.object(main.Prompt, 'ask', return_value='exit'), \
             patch('core.scheduler.set_alert_callback'), patch('threading.Thread.start'):
            main.main()
        listener.calibrate.assert_not_called()
        listener.listen_once.assert_not_called()
        agent.run_agent_loop.assert_not_called()

    def test_reviewed_wake_input_failure_falls_back_without_direct_transcription(self):
        class InteractiveInput(io.StringIO):
            def isatty(self):
                return True
        agent = MagicMock()
        agent.settings = {'voice': {}}
        listener = MagicMock()
        speaker = MagicMock()
        speaker.fast_voice = True
        engine = MagicMock()
        engine.wait.return_value = 'unavailable'
        def reviewed(_, reviewer):
            self.assertTrue(reviewer({'evidence_summary': {}}))
            return engine
        argv = ['main.py', '--no-dashboard', '--hey-tars-config', 'reviewed.json']
        with patch.object(main.sys, 'argv', argv), patch.object(main.sys, 'stdin', InteractiveInput()), \
             patch.object(main, 'TARSAgent', return_value=agent), \
             patch.object(main, 'VoiceSpeaker', return_value=speaker), \
             patch.object(main, 'VoiceListener', return_value=listener), \
             patch.object(main, 'render_hud'), patch.object(main.Prompt, 'ask', side_effect=['y', 'exit']), \
             patch('core.scheduler.set_alert_callback'), patch('threading.Thread.start'), \
             patch('core.personalized_wake_setup.request_reviewed_engine', side_effect=reviewed):
            main.main()
        listener.listen_once.assert_not_called()
        agent.run_agent_loop.assert_not_called()

    def test_only_command_after_wake_reaches_agent_and_end_closes_session(self):
        class InteractiveInput(io.StringIO):
            def isatty(self):
                return True
        agent = MagicMock()
        agent.settings = {'voice': {}}
        agent._confirmation_wait_seconds = 0
        agent.run_agent_loop.return_value = {'response': 'Okay.', 'steps': []}
        listener = MagicMock()
        listener.listen_once.side_effect = [('open calculator', 'ok'), ('stop listening', 'ok')]
        speaker = MagicMock()
        speaker.fast_voice = True
        speaker.speak.return_value = False
        engine = MagicMock()
        engine.wait.side_effect = ['matched', 'unavailable']
        def reviewed(_, reviewer):
            self.assertTrue(reviewer({'evidence_summary': {}}))
            return engine
        argv = ['main.py', '--no-dashboard', '--hey-tars-config', 'reviewed.json']
        with patch.object(main.sys, 'argv', argv), patch.object(main.sys, 'stdin', InteractiveInput()), \
             patch.object(main, 'TARSAgent', return_value=agent), \
             patch.object(main, 'VoiceSpeaker', return_value=speaker), \
             patch.object(main, 'VoiceListener', return_value=listener), \
             patch.object(main, 'render_hud'), patch.object(main.Prompt, 'ask', side_effect=['y', 'exit']), \
             patch('core.scheduler.set_alert_callback'), patch('threading.Thread.start'), \
             patch.object(main.time, 'sleep'), \
             patch('core.personalized_wake_setup.request_reviewed_engine', side_effect=reviewed):
            main.main()
        self.assertEqual(engine.wait.call_count, 2)
        self.assertEqual(listener.listen_once.call_count, 2)
        self.assertEqual(agent.run_agent_loop.call_count, 1)
        self.assertEqual(agent.run_agent_loop.call_args.args[0], 'open calculator')


if __name__ == '__main__':
    unittest.main()
