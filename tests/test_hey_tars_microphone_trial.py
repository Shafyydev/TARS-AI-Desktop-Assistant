import sys
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'training' / 'hey_tars'))
from try_hey_tars_microphone import CHUNK, TrialDetector, save_summary


class TrialTests(unittest.TestCase):
    def test_requires_warmup_and_matches_speaker_on_phrase_crossing(self):
        value = [0.0]
        observed = []
        def speaker(window):
            observed.append(window.copy())
            return .8
        detector = TrialDetector(lambda _: value[0], speaker)
        frame = np.zeros(CHUNK, dtype=np.int16)
        for _ in range(38):
            self.assertIsNone(detector.process(frame))
        self.assertTrue(detector.ready)
        value[0] = .2
        self.assertTrue(detector.process(frame))
        self.assertEqual(len(observed[0]), 48000)
        self.assertIsNone(detector.process(frame))
        value[0] = 0
        detector.process(frame)
        value[0] = .2
        detector.speaker = lambda _: .2
        self.assertFalse(detector.process(frame))

    def test_bad_frames_and_invalid_scores_fail_closed(self):
        detector = TrialDetector(lambda _: float('nan'), lambda _: .9)
        with self.assertRaises(ValueError):
            detector.process(np.zeros(CHUNK, dtype=np.int16))
        with self.assertRaises(ValueError):
            detector.process(np.zeros(3, dtype=np.int16))

    def test_summary_contains_counts_only_and_never_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'summary.json'
            save_summary(path, {'matches': 8, 'voice_rejections': 1, 'interrupted': False,
                                'audio': 'must not be saved'})
            result = json.loads(path.read_text())
            self.assertEqual(result['matches'], 8)
            self.assertEqual(result['voice_rejections'], 1)
            self.assertNotIn('audio', result)
            with self.assertRaises(FileExistsError):
                save_summary(path, {'matches': 0, 'voice_rejections': 0, 'interrupted': False})
            self.assertEqual(json.loads(path.read_text()), result)


if __name__ == '__main__':
    unittest.main()
