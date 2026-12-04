import unittest

from core.personalized_wake_conversation import PersonalizedWakeConversation


class Engine:
    def __init__(self, result='matched'):
        self.result, self.calls = result, 0
    def wait(self, **kwargs):
        self.calls += 1
        return self.result


class Listener:
    def __init__(self, result=('open calculator', 'ok')):
        self.result, self.reads, self.closes = result, 0, 0
    def close_stream(self):
        self.closes += 1
    def listen_once(self, **kwargs):
        self.reads += 1
        return self.result


class ConversationTests(unittest.TestCase):
    def turn(self, conversation, listener, muted=lambda: False):
        return conversation.next_turn(listener, is_muted=muted, stt_timeout=8, phrase_time_limit=10)

    def test_wake_opens_conversation_and_timeout_requires_a_new_wake(self):
        now = [0.]
        engine, listener = Engine(), Listener()
        conversation = PersonalizedWakeConversation(engine, clock=lambda: now[0])
        self.assertEqual(self.turn(conversation, listener), ('open calculator', 'command'))
        self.assertEqual(self.turn(conversation, listener), ('open calculator', 'command'))
        self.assertEqual(engine.calls, 1)
        now[0] = 31.
        self.assertEqual(self.turn(conversation, listener), ('open calculator', 'command'))
        self.assertEqual(engine.calls, 2)

    def test_failed_wake_never_reads_or_returns_command(self):
        for outcome in ('timeout', 'muted', 'unavailable', 'unexpected'):
            listener = Listener()
            conversation = PersonalizedWakeConversation(Engine(outcome))
            command, _ = self.turn(conversation, listener)
            self.assertIsNone(command)
            self.assertEqual(listener.reads, 0)

    def test_muting_during_capture_discards_command_and_closes_session(self):
        values = iter((False, False, False, True))
        engine, listener = Engine(), Listener()
        conversation = PersonalizedWakeConversation(engine)
        self.assertEqual(self.turn(conversation, listener, lambda: next(values)), (None, 'muted'))
        self.assertIsNone(conversation.last_activity)
        self.assertGreaterEqual(listener.closes, 2)

    def test_unrecognized_or_failed_speech_never_returns_a_command(self):
        conversation = PersonalizedWakeConversation(Engine())
        self.assertEqual(self.turn(conversation, Listener(('unsafe', 'unrecognized'))), (None, 'no_command'))
        self.assertEqual(self.turn(conversation, Listener(('unsafe', 'error: device'))), (None, 'unavailable'))
        self.assertIsNone(conversation.last_activity)

    def test_end_conversation_does_not_send_a_command(self):
        conversation = PersonalizedWakeConversation(Engine())
        self.assertEqual(self.turn(conversation, Listener(('stop listening', 'ok'))), (None, 'ended'))
        self.assertIsNone(conversation.last_activity)


if __name__ == '__main__':
    unittest.main()
