"""Streaming diagnostic guardrails using only synthetic audio and fake models."""
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training" / "hey_tars"))
from probe_personalized_background import CHUNK, RATE, WINDOW, read_complete_pcm16, scan_audio, validate_negative_isolation


class PersonalizedBackgroundProbeTests(unittest.TestCase):
    def test_rejects_test_negatives_and_household_source_overlap(self):
        negative = {"split": "validation", "label": "negative", "sha256": "abc", "source_id": "source"}
        validate_negative_isolation([negative], [{"sha256": "other", "source_id": "other"}])
        with self.assertRaisesRegex(ValueError, "negative validation"):
            validate_negative_isolation([{**negative, "split": "test"}], [])
        with self.assertRaisesRegex(ValueError, "overlaps household"):
            validate_negative_isolation([negative], [{"sha256": "other", "source_id": "source"}])
        with self.assertRaisesRegex(ValueError, "duplicates"):
            validate_negative_isolation([negative, negative], [])

    def test_counts_crossings_with_cooldown_and_one_shared_speaker_check(self):
        events = {40, 41, 45, 60}
        frames = iter((.8, .8) if index in events else (0., 0.) for index in range(100))
        score = Mock(side_effect=[.8, .2])
        result = scan_audio(np.zeros(100 * CHUNK, dtype=np.int16), lambda _: next(frames), score)
        self.assertEqual(result["baseline"], {"phrase_events": 2, "two_stage_events": 1})
        self.assertEqual(result["candidate"], {"phrase_events": 2, "two_stage_events": 1})
        self.assertEqual(score.call_count, 2)
        self.assertTrue(all(len(call.args[0]) == WINDOW for call in score.call_args_list))
        self.assertAlmostEqual(result["eligible_seconds"], 5.)

    def test_early_crossing_and_padded_time_are_not_counted(self):
        frames = iter([(.9, .9)] * 36 + [(0., 0.)] + [(.9, 0.)])
        score = Mock(return_value=.9)
        result = scan_audio(np.zeros(WINDOW + 100, dtype=np.int16), lambda _: next(frames), score)
        self.assertEqual(result["baseline"]["phrase_events"], 1)
        self.assertEqual(result["candidate"]["phrase_events"], 0)
        self.assertAlmostEqual(result["audio_seconds"], (WINDOW + 100) / RATE)
        self.assertAlmostEqual(result["eligible_seconds"], 100 / RATE)

    def test_rejects_truncated_wav(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "source.wav"
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(RATE)
                output.writeframes(np.zeros(1000, dtype="<i2").tobytes())
            path.write_bytes(path.read_bytes()[:-3])
            with self.assertRaisesRegex(ValueError, "truncated"):
                read_complete_pcm16(path)

    def test_exact_warmup_length_has_no_eligible_event(self):
        frames = iter([(0., 0.)] * 37 + [(.9, .9)])
        score = Mock(return_value=.9)
        result = scan_audio(np.zeros(WINDOW, dtype=np.int16), lambda _: next(frames), score)
        self.assertEqual(result["eligible_seconds"], 0.)
        self.assertEqual(result["baseline"]["phrase_events"], 0)
        self.assertEqual(result["candidate"]["phrase_events"], 0)
        score.assert_not_called()

    def test_rejects_invalid_scores_before_any_speaker_check(self):
        speaker = Mock()
        with self.assertRaisesRegex(ValueError, "Invalid model score"):
            scan_audio(np.zeros(CHUNK, dtype=np.int16), lambda _: (float("nan"), .1), speaker)
        speaker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
