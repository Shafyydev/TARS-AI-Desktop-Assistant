import json
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
import unittest


ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "training" / "hey_tars" / "prepare_openwakeword_experiment.py"
VERIFY_STAGED = ROOT / "training" / "hey_tars" / "verify_staged_positive_clips.py"
VERIFY_PIPER = ROOT / "training" / "hey_tars" / "verify_piper_voices.py"


def write_wav(path, samples=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if samples is None:
        samples = np.sin(np.linspace(0, 10, 8000)) * 1000
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(samples.astype("<i2").tobytes())


class TrainingPipelineToolsTests(unittest.TestCase):
    def test_staging_selects_piper_positives(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            positive_dir = temp / "piper_clean"
            positive_dir.mkdir()
            write_wav(positive_dir / "positive_piper_voice_0000.wav")
            write_wav(positive_dir / "positive_pyttsx3_0000.wav", np.ones(8000, dtype=np.int16) * 500)

            metadata_path = temp / "metadata.csv"
            with open(metadata_path, "w", encoding="utf-8", newline="") as handle:
                handle.write("path,label,split,source_id\n")
                handle.write("positive_piper_voice_0000.wav,positive,train,piper-voice\n")
                handle.write("positive_pyttsx3_0000.wav,positive,train,pyttsx3-voice\n")

            manifest_path = temp / "positive_manifest.json"
            subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "training" / "hey_tars" / "prepare_hey_tars_dataset.py"),
                    "--input-dir",
                    str(positive_dir),
                    "--metadata-csv",
                    str(metadata_path),
                    "--output",
                    str(manifest_path),
                ],
                check=True,
                capture_output=True,
            )

            output_dir = temp / "experiments" / "exp"
            subprocess.run(
                [
                    sys.executable,
                    str(STAGE),
                    "--repo-root",
                    str(temp),
                    "--positive-manifest",
                    str(manifest_path),
                    "--negative-manifest",
                    str(self._make_negative_manifest(temp)),
                    "--output-dir",
                    str(output_dir),
                    "--model-name",
                    "m",
                    "--steps",
                    "10",
                ],
                check=True,
                capture_output=True,
            )

            train_clips = list((output_dir / "m" / "positive_train").glob("*.wav"))
            self.assertEqual(len(train_clips), 1)
            self.assertTrue(train_clips[0].name.startswith("positive_piper_"))

    def _make_negative_manifest(self, temp):
        neg_dir = temp / "negative"
        neg_dir.mkdir(exist_ok=True)
        write_wav(neg_dir / "neg.wav")
        manifest = {
            "dataset_name": "neg",
            "version": "1.0.0",
            "baseline_commit": "0",
            "root_dir": ".",
            "entries": [
                    {
                        "id": "n1",
                        "path": "negative/neg.wav",
                        "label": "negative",
                        "split": "train",
                        "source_id": "n",
                        "duration_seconds": 0.5,
                        "sha256": "0" * 64,
                    }
            ],
        }
        # fix sha256
        import hashlib

        def sha(p):
            d = hashlib.sha256()
            with open(p, "rb") as f:
                for c in iter(lambda: f.read(65536), b""):
                    d.update(c)
            return d.hexdigest()

        manifest["entries"][0]["sha256"] = sha(neg_dir / "neg.wav")
        manifest_path = temp / "negative_manifest.json"
        with open(manifest_path, "w") as f:
            json.dump(manifest, f)
        return str(manifest_path)

    def test_verify_staged_positive_clips_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            model_dir = temp / "exp" / "m"
            (model_dir / "positive_train").mkdir(parents=True)
            write_wav(model_dir / "positive_train" / "a.wav")
            result = subprocess.run(
                [
                    sys.executable,
                    str(VERIFY_STAGED),
                    "--experiment-dir",
                    str(temp / "exp"),
                    "--model-name",
                    "m",
                ],
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Pre-training positive clip verification passed.", result.stdout)

    def test_verify_staged_positive_clips_fails_when_empty(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            temp = Path(temp_dir)
            (temp / "exp" / "m" / "positive_train").mkdir(parents=True)
            (temp / "exp" / "m" / "positive_test").mkdir(parents=True)
            result = subprocess.run(
                [
                    sys.executable,
                    str(VERIFY_STAGED),
                    "--experiment-dir",
                    str(temp / "exp"),
                    "--model-name",
                    "m",
                ],
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("zero positive clips resolved", result.stderr + result.stdout)

    def test_verify_piper_voices_fails_when_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = subprocess.run(
                [
                    sys.executable,
                    str(VERIFY_PIPER),
                    "--voice-dir",
                    temp_dir,
                    "--voices",
                    "en_US-joe-medium",
                ],
                text=True,
                capture_output=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing", (result.stderr + result.stdout).lower())


if __name__ == "__main__":
    unittest.main()
