"""Offline session/lifecycle tests; no microphone or runtime activation."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import numpy as np

from core.personalized_activation import PersonalizedActivationSession
from core.personalized_wake_stream import CHUNK, PreparedWakeEngine, PyAudioWakeSource, TrialDetector, wait_for_wake


class Source:
    def __init__(self, *, failure=False, close_failure=False):
        self.closed = False
        self.failure = failure
        self.close_failure = close_failure
        self.reads = 0

    def read_frame(self):
        self.reads += 1
        if self.failure:
            raise OSError('input unavailable')
        return np.zeros(CHUNK, dtype=np.int16)

    def check_health(self):
        if self.closed:
            raise OSError('closed')

    def close(self):
        self.closed = True
        if self.close_failure:
            raise OSError('close failed')


class Detector:
    def __init__(self, result):
        self.result = result

    def process(self, frame):
        return self.result


class StreamSessionTests(unittest.TestCase):
    def test_verified_match_opens_session_and_manual_fallback_still_works(self):
        session = PersonalizedActivationSession(lambda _: {'activate': False})
        source = Source()
        self.assertTrue(session.request_stream_activation(source, Detector(True), is_muted=lambda: False, timeout=1))
        self.assertTrue(source.closed)
        self.assertTrue(session.allows_conversation_turn())
        session.end_conversation()
        self.assertFalse(session.allows_conversation_turn())
        session.activate_manually()
        self.assertTrue(session.allows_conversation_turn())

    def test_mute_errors_and_close_failure_never_activate(self):
        for source, muted in ((Source(), lambda: True), (Source(failure=True), lambda: False),
                              (Source(close_failure=True), lambda: False)):
            session = PersonalizedActivationSession(lambda _: {'activate': False})
            self.assertFalse(session.request_stream_activation(source, Detector(True), is_muted=muted, timeout=1))
            self.assertTrue(source.closed)
            self.assertFalse(session.allows_conversation_turn())

    def test_mute_after_scoring_prevents_match(self):
        calls = iter((False, False, True))
        source = Source()
        self.assertEqual(wait_for_wake(source, Detector(True), is_muted=lambda: next(calls), timeout=1), 'muted')
        self.assertTrue(source.closed)

    def test_overflow_during_scoring_cannot_activate(self):
        source = Source()
        class InterruptedDetector:
            def process(self, _):
                source.closed = True
                return True
        self.assertEqual(wait_for_wake(source, InterruptedDetector(), is_muted=lambda: False, timeout=1), 'unavailable')
        self.assertTrue(source.closed)

    def test_timeout_and_invalid_settings_close_source(self):
        times = iter((0, 0, 2))
        source = Source()
        self.assertEqual(wait_for_wake(source, Detector(None), is_muted=lambda: False, timeout=1, clock=lambda: next(times)), 'timeout')
        self.assertTrue(source.closed)
        source = Source()
        self.assertEqual(wait_for_wake(source, Detector(True), is_muted=lambda: False, timeout=float('nan')), 'unavailable')
        self.assertTrue(source.closed)
        with self.assertRaises(ValueError):
            TrialDetector(lambda _: .1, lambda _: .7, phrase_threshold=float('nan'))

    def test_active_session_remains_muted_without_reading(self):
        session = PersonalizedActivationSession(lambda _: {'activate': False})
        session.activate_manually()
        source = Source()
        self.assertFalse(session.request_stream_activation(source, Detector(True), is_muted=lambda: True, timeout=1))
        self.assertEqual(source.reads, 0)
        self.assertTrue(source.closed)

    def test_audio_callback_checks_complete_frames_and_releases_resources(self):
        class FakeStream:
            def __init__(self):
                self.stopped = self.closed = False
            def stop_stream(self):
                self.stopped = True
            def close(self):
                self.closed = True
        class FakePA:
            def __init__(self):
                self.stream = FakeStream()
                self.terminated = False
            def open(self, **kwargs):
                self.settings = kwargs
                return self.stream
            def get_device_info_by_index(self, index):
                return {'name': 'fixture microphone'}
            def terminate(self):
                self.terminated = True
        pa = FakePA()
        fake = SimpleNamespace(PyAudio=lambda: pa, paInt16=8, paContinue=0, paAbort=2)
        with patch.dict('sys.modules', {'pyaudio': fake}):
            source = PyAudioWakeSource(mic_index=0)
            self.assertEqual(pa.settings['input_device_index'], 0)
            callback = pa.settings['stream_callback']
            self.assertEqual(callback(b'\0' * (2 * CHUNK), CHUNK, None, 0)[1], fake.paContinue)
            self.assertEqual(len(source.read_frame()), CHUNK)
            self.assertEqual(callback(b'bad', CHUNK, None, 0)[1], fake.paAbort)
            with self.assertRaises(RuntimeError):
                source.check_health()
            with self.assertRaises(RuntimeError):
                source.close()
            self.assertTrue(pa.stream.stopped and pa.stream.closed and pa.terminated)

    def test_prepared_engine_releases_mic_before_returning_match(self):
        class Phrase:
            name = 'wake'
            def __init__(self):
                self.model = self
                self.calls = 0
            def _reset(self):
                self.calls = 0
            def predict(self, _):
                self.calls += 1
                return {'wake': .2 if self.calls > 38 else 0.}
        source = Source()
        created = []
        def factory(*, mic_index):
            created.append(mic_index)
            return source
        engine = PreparedWakeEngine(Phrase(), object(), (np.array([1., 0]), np.array([1., 0])),
                                    lambda audio, encoder, path: np.array([1., 0]),
                                    phrase_threshold=.1, speaker_threshold=.55, source_factory=factory)
        self.assertEqual(engine.wait(is_muted=lambda: False, timeout=1, mic_index=0), 'matched')
        self.assertTrue(source.closed)
        self.assertEqual(created, [0])
        self.assertEqual(engine.wait(is_muted=lambda: True, timeout=1), 'muted')
        self.assertEqual(created, [0])

    def test_unapproved_microphone_is_closed_before_any_audio_is_scored(self):
        class Phrase:
            def _reset(self):
                pass
        source = Source()
        source.device_name = 'other microphone'
        engine = PreparedWakeEngine(Phrase(), object(), (np.array([1., 0]), np.array([1., 0])),
                                    lambda *_: np.array([1., 0]), phrase_threshold=.1, speaker_threshold=.55,
                                    expected_device='reviewed microphone', source_factory=lambda **_: source)
        self.assertEqual(engine.wait(is_muted=lambda: False, timeout=1), 'unavailable')
        self.assertTrue(source.closed)
        self.assertEqual(source.reads, 0)


if __name__ == '__main__':
    unittest.main()
