import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
import unittest


ROOT = Path(__file__).resolve().parents[1]
GENERATE = ROOT / "training" / "hey_tars" / "generate_positive_samples.py"
PREPARE = ROOT / "training" / "hey_tars" / "prepare_hey_tars_dataset.py"
VALIDATE_POSITIVE = ROOT / "training" / "hey_tars" / "validate_hey_tars_positive_dataset.py"


def write_wav(path, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(samples.astype("<i2").tobytes())



def _pyttsx3_can_produce_audio():
    """Check whether pyttsx3 can generate non-empty audio (requires SAPI/audio device)."""
    try:
        import pyttsx3, tempfile, os
        engine = pyttsx3.init()
        voices = engine.getProperty("voices")
        if not voices:
            engine.stop()
            return False
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            path = f.name
        engine.save_to_file("test", path)
        engine.runAndWait()
        engine.stop()
        size = os.path.getsize(path) if os.path.exists(path) else 0
        os.remove(path)
        return size > 1000
    except Exception:
        return False

class HeyTarsPositiveDatasetTests(unittest.TestCase):
    @unittest.skipUnless(_pyttsx3_can_produce_audio(), "pyttsx3 requires an audio device (SAPI) unavailable in headless CI")
    def test_generate_one_positive_sample_and_validate(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir) / "positive"
            metadata_path = output_dir / "positive_metadata.csv"
            subprocess.run(
                [
                    sys.executable,
                    str(GENERATE),
                    "--output-dir",
                    str(output_dir),
                    "--count",
                    "1",
                    "--split",
                    "train",
                    "--metadata-csv",
                    str(metadata_path),
                ],
                check=True,
            )
            self.assertTrue((output_dir / "positive_pyttsx3_0000.wav").is_file())

            manifest_path = output_dir / "manifest.json"
            subprocess.run(
                [
                    sys.executable,
                    str(PREPARE),
                    "--input-dir",
                    str(output_dir),
                    "--metadata-csv",
                    str(metadata_path),
                    "--output",
                    str(manifest_path),
                ],
                check=True,
            )
            with open(manifest_path, "r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            self.assertEqual(manifest["entry_count"], 1)
            self.assertEqual(manifest["entries"][0]["label"], "positive")

            subprocess.run(
                [sys.executable, str(VALIDATE_POSITIVE), "--manifest", str(manifest_path)],
                check=True,
            )

    def test_positive_validation_rejects_missing_source(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            dataset_root = Path(temp_dir) / "dataset"
            wav_path = dataset_root / "raw" / "positive" / "train" / "positive.wav"
            write_wav(wav_path, np.zeros(1600, dtype=np.int16))
            manifest = {
                "dataset_name": "hey_tars",
                "version": "0.1.0",
                "baseline_commit": "348160a",
                "root_dir": ".",
                "entries": [
                    {
                        "id": "positive",
                        "path": "raw/positive/train/positive.wav",
                        "label": "positive",
                        "split": "train",
                        "source_id": "",
                        "speaker_id": "voice",
                        "duration_seconds": 0.1,
                        "sha256": "0" * 64,
                    }
                ],
            }
            manifest_path = dataset_root / "manifest.json"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            with open(manifest_path, "w", encoding="utf-8") as handle:
                json.dump(manifest, handle)
            result = subprocess.run(
                [sys.executable, str(VALIDATE_POSITIVE), "--manifest", str(manifest_path)],
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)


if __name__ == "__main__":
    unittest.main()
