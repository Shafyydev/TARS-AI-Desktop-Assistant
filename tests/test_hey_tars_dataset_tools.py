import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
import unittest


ROOT = Path(__file__).resolve().parents[1]
PREPARE = ROOT / "training" / "hey_tars" / "prepare_hey_tars_dataset.py"
VALIDATE = ROOT / "training" / "hey_tars" / "validate_hey_tars_dataset.py"


def write_wav(path, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(samples.astype("<i2").tobytes())


class HeyTarsDatasetToolsTests(unittest.TestCase):
    def make_dataset(self, root):
        positive = root / "raw" / "positive" / "test" / "positive.wav"
        negative = root / "raw" / "negative" / "test" / "negative.wav"
        write_wav(positive, np.zeros(1600, dtype=np.int16))
        write_wav(negative, np.ones(1600, dtype=np.int16) * 100)
        return root

    def test_prepare_and_validate_manifest(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            dataset_root = Path(temp_dir) / "dataset"
            self.make_dataset(dataset_root)
            metadata_path = Path(temp_dir) / "metadata.csv"
            with open(metadata_path, "w", encoding="utf-8", newline="") as handle:
                handle.write("path,label,split,source_id\n")
                handle.write("raw/positive/test/positive.wav,positive,test,positive-source\n")
                handle.write("raw/negative/test/negative.wav,negative,test,negative-source\n")
            manifest_path = dataset_root / "manifest.json"

            subprocess.run(
                [
                    sys.executable,
                    str(PREPARE),
                    "--input-dir",
                    str(dataset_root),
                    "--metadata-csv",
                    str(metadata_path),
                    "--output",
                    str(manifest_path),
                ],
                check=True,
            )
            with open(manifest_path, "r", encoding="utf-8") as handle:
                manifest = json.load(handle)
            self.assertEqual(manifest["entry_count"], 2)
            self.assertEqual(len(manifest["entries"]), 2)

            subprocess.run(
                [sys.executable, str(VALIDATE), "--manifest", str(manifest_path)],
                check=True,
            )

    def test_validation_rejects_cross_split_duplicate_hash(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            dataset_root = Path(temp_dir) / "dataset"
            shared_samples = np.arange(1600, dtype=np.int16)
            positive = dataset_root / "raw" / "positive" / "test" / "shared.wav"
            negative = dataset_root / "raw" / "negative" / "train" / "shared.wav"
            write_wav(positive, shared_samples)
            write_wav(negative, shared_samples)

            import hashlib

            def sha256_file(path):
                digest = hashlib.sha256()
                with open(path, "rb") as handle:
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                return digest.hexdigest()

            shared_hash = sha256_file(positive)
            manifest = {
                "dataset_name": "hey_tars",
                "version": "0.1.0",
                "baseline_commit": "348160a",
                "root_dir": ".",
                "entries": [
                    {
                        "id": "positive",
                        "path": "raw/positive/test/shared.wav",
                        "label": "positive",
                        "split": "test",
                        "source_id": "source-a",
                        "duration_seconds": 0.1,
                        "sha256": shared_hash,
                    },
                    {
                        "id": "negative",
                        "path": "raw/negative/train/shared.wav",
                        "label": "negative",
                        "split": "train",
                        "source_id": "source-b",
                        "duration_seconds": 0.1,
                        "sha256": shared_hash,
                    },
                ],
            }
            manifest_path = dataset_root / "manifest.json"
            manifest_path.parent.mkdir(parents=True, exist_ok=True)
            with open(manifest_path, "w", encoding="utf-8") as handle:
                json.dump(manifest, handle)

            result = subprocess.run(
                [sys.executable, str(VALIDATE), "--manifest", str(manifest_path)],
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("duplicate audio hash", result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
