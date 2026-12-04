"""Safety and reproducibility checks; no real voices or model weights."""
import sys
import hashlib
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training" / "hey_tars"))
from probe_speaker_robustness import experiment, variants


class SpeakerRobustnessProbeTests(unittest.TestCase):
    def test_forbids_test_inputs_before_calling_encoder(self):
        encoder = Mock()
        with self.assertRaisesRegex(ValueError, "test clips are forbidden"):
            experiment([{"split": "train"}], [{"split": "validation"}, {"split": "test"}], encoder)
        encoder.assert_not_called()

    def test_augmentation_is_seeded_finite_and_does_not_modify_input(self):
        source = np.sin(np.linspace(0, 12, 16000)).astype(np.float32) * .25
        before = source.copy()
        first = variants(source, 12)
        second = variants(source, 12)
        np.testing.assert_array_equal(source, before)
        for name in first:
            self.assertTrue(np.isfinite(first[name]).all())
            np.testing.assert_array_equal(first[name], second[name])
        self.assertFalse(np.array_equal(first["clean"], first["white_noise_6db_snr"]))

    def test_invalid_audio_and_threshold_fail_closed(self):
        with self.assertRaises(ValueError):
            variants([float("nan")], 1)
        encoder = Mock()
        with self.assertRaisesRegex(ValueError, "threshold"):
            experiment([], [], encoder, threshold=float("nan"))
        encoder.assert_not_called()

    def test_validation_probe_preserves_inputs_and_never_enables_runtime(self):
        with tempfile.TemporaryDirectory() as folder:
            records = []
            for index, (speaker, split) in enumerate((("s001", "train"), ("s001", "validation"),
                                                       ("s002", "validation"), ("s003", "validation"))):
                path = Path(folder) / f"{index}.wav"
                samples = np.full(8000, 1000 + index, dtype="<i2")
                with wave.open(str(path), "wb") as output:
                    output.setnchannels(1)
                    output.setsampwidth(2)
                    output.setframerate(16000)
                    output.writeframes(samples.tobytes())
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                records.append({"split": split, "speaker_id": speaker,
                                "speaker_role": "target" if speaker == "s001" else "non_target_same_phrase",
                                "target_speaker": speaker == "s001", "sha256": digest,
                                "source_id": f"source{index}", "session_id": f"session{index}", "audio_path": path})
            result = experiment(records[:1], records[1:], Mock(return_value=[1., 0.]))
            self.assertFalse(result["runtime_enable_allowed"])
            self.assertFalse(result["test_clips_consumed"])
            self.assertTrue(result["validation_recipe_comparison"])
            self.assertEqual(len(result["scores"]), 9)
            for row in result["scores"]:
                self.assertEqual(row["clean_score"], row["weighted_scores"]["1"])
                self.assertEqual(row["augmented_score"], row["weighted_scores"]["one_third"])
            self.assertEqual(result["summary"]["clean"]["s001"]["exploratory_clean_or_quarter_passes"], 1)
            self.assertIn("chosen after observing validation", result["ensemble_note"])
            for record in records:
                self.assertEqual(hashlib.sha256(record["audio_path"].read_bytes()).hexdigest(), record["sha256"])


if __name__ == "__main__":
    unittest.main()
