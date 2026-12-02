"""Recorder persistence checks using artificial buffers in temporary directories."""
import csv
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training" / "hey_tars"))
from record_household_session import RATE, SECONDS, check_audio, save_clip


def tone(frequency=300):
    t = np.arange(RATE * SECONDS) / RATE
    return (1000 * np.sin(2 * np.pi * frequency * t)).astype("<i2").tobytes()


class HouseholdRecorderTests(unittest.TestCase):
    def test_explicit_final_test_split_is_preserved_and_cannot_mix_with_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "s002_session003"
            save_clip(folder, "s002", "session003", 1, tone(), "quiet", "test device", split="test")
            with (folder / "metadata.csv").open(newline="", encoding="utf-8") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual(row["split"], "test")
            with self.assertRaises(ValueError):
                save_clip(folder, "s002", "session003", 2, tone(400), "quiet", "test", split="validation")
            self.assertEqual(len(list(folder.glob("*.wav"))), 1)

    def test_saves_wav_and_explicit_non_target_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "s002_session002"
            saved = save_clip(folder, "s002", "session002", 1, tone(), "quiet room; 30 cm", "test device")
            with wave.open(str(saved)) as handle:
                self.assertEqual((handle.getframerate(), handle.getnchannels(), handle.getsampwidth()), (RATE, 1, 2))
                self.assertEqual(handle.getnframes(), RATE * SECONDS)
            with (folder / "metadata.csv").open(newline="", encoding="utf-8") as handle:
                row = next(csv.DictReader(handle))
            self.assertEqual(row["label"], "positive")
            self.assertEqual(row["split"], "validation")
            self.assertEqual(row["speaker_role"], "non_target_same_phrase")
            self.assertEqual(row["target_speaker"], "false")
            self.assertEqual(row["session_id"], "s002_session002")

    def test_duplicate_buffer_and_overwrite_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            saved = save_clip(folder, "s001", "session002", 1, tone(), "quiet; close", "test")
            original = saved.read_bytes()
            with self.assertRaises(FileExistsError):
                save_clip(folder, "s001", "session002", 1, tone(400), "quiet; close", "test")
            with self.assertRaises(ValueError):
                save_clip(folder, "s001", "session002", 2, tone(), "quiet; close", "test")
            self.assertEqual(saved.read_bytes(), original)
            self.assertEqual(len(list(folder.glob("*.wav"))), 1)

    def test_protects_existing_training_session_and_session_identity(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with self.assertRaises(ValueError):
                save_clip(folder, "s001", "session001", 1, tone(), "quiet", "test")
            save_clip(folder, "s001", "session002", 1, tone(), "quiet", "test")
            with self.assertRaises(ValueError):
                save_clip(folder, "s003", "session002", 2, tone(400), "quiet", "test")
            self.assertEqual(len(list(folder.glob("*.wav"))), 1)

    def test_rejects_incomplete_silent_and_clipped_captures(self):
        for pcm in (b"", bytes(RATE * SECONDS * 2), np.full(RATE * SECONDS, 32767, dtype="<i2").tobytes()):
            with self.subTest(size=len(pcm)), self.assertRaises(ValueError):
                check_audio(pcm)

    def test_append_preserves_prior_recordings_and_metadata(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            first = save_clip(folder, "s001", "session002", 1, tone(), "quiet; close", "test")
            before = first.read_bytes()
            save_clip(folder, "s001", "session002", 2, tone(450), "quiet; 1 m", "test")
            self.assertEqual(first.read_bytes(), before)
            with (folder / "metadata.csv").open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(row["target_speaker"] == "true" for row in rows))
            self.assertIn("1 m", rows[1]["notes"])


if __name__ == "__main__":
    unittest.main()
