"""A correct file hash cannot make a truncated WAV valid dataset evidence."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training/hey_tars"))
from validate_hey_tars_dataset import validate_manifest


class TruncatedAudioTests(unittest.TestCase):
    def test_truncated_audio_is_rejected_even_with_a_matching_manifest_hash(self):
        for missing_bytes in (0, 1000, 1):
            truncate = bool(missing_bytes)
            with self.subTest(missing_bytes=missing_bytes), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                audio = root / "sample.wav"
                with wave.open(str(audio), "wb") as handle:
                    handle.setnchannels(1)
                    handle.setsampwidth(2)
                    handle.setframerate(16000)
                    handle.writeframes(np.full(16000, 100, dtype="<i2").tobytes())
                if truncate:
                    audio.write_bytes(audio.read_bytes()[:-missing_bytes])
                manifest = root / "manifest.json"
                manifest.write_text(json.dumps({"root_dir": ".", "dataset_name": "synthetic-unit-fixture",
                    "version": "0.1", "baseline_commit": "unit-fixture", "entries": [{
                        "id": "fixture", "path": "sample.wav", "label": "negative", "split": "validation",
                        "source_id": "fixture", "duration_seconds": 1., "license": "unit-fixture",
                        "sha256": hashlib.sha256(audio.read_bytes()).hexdigest()}]}), encoding="utf-8")
                before = audio.read_bytes()
                errors, _ = validate_manifest(manifest, min_test_positives=0, min_test_negatives=0, near_duplicate_check=True)
                self.assertEqual(any("truncated WAV" in error for error in errors), truncate)
                self.assertFalse(any("SHA-256 mismatch" in error for error in errors))
                self.assertEqual(audio.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
