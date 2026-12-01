import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "training" / "hey_tars"
sys.path.insert(0, str(SCRIPTS))

from validate_personalized_activation_dataset import validate_personalized_manifest


def _write_wav(path, frequency=440.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    samples = (np.sin(np.linspace(0, frequency / 25, 8000)) * 1000).astype("<i2")
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(samples.tobytes())


def _sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class PersonalizedActivationDatasetTests(unittest.TestCase):
    def _manifest(self, root, duplicate_session=False):
        entries = []
        for index, (split, speaker_id, role, target) in enumerate((
            ("train", "s001", "target", True),
            ("validation", "s001", "target", True),
            ("test", "s001", "target", True),
            ("train", "s002", "non_target_same_phrase", False),
            ("validation", "s002", "non_target_same_phrase", False),
            ("test", "s003", "non_target_same_phrase", False),
        )):
            rel = f"{split}/{speaker_id}_{role}.wav"
            wav_path = root / rel
            _write_wav(wav_path, 340.0 + index * 35.0)
            session_id = "shared" if duplicate_session and split in {"train", "test"} else f"session-{split}-{speaker_id}"
            entries.append({
                "id": rel, "path": rel, "label": "positive", "split": split,
                "source_id": session_id, "speaker_id": speaker_id,
                "duration_seconds": 0.5, "sha256": _sha256(wav_path),
                "license": "consent-on-file", "speaker_role": role,
                "target_speaker": target, "phrase_variant": "Hey TARS", "session_id": session_id,
            })
        manifest_path = root / "manifest.json"
        manifest_path.write_text(json.dumps({
            "dataset_name": "personalized_hey_tars", "version": "0.1.0",
            "baseline_commit": "test", "root_dir": ".", "entries": entries,
        }), encoding="utf-8")
        return manifest_path

    def test_complete_contract_passes(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            self.assertEqual(validate_personalized_manifest(self._manifest(Path(temp_dir)), "s001"), [])

    def test_cross_split_session_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            errors = validate_personalized_manifest(self._manifest(Path(temp_dir), duplicate_session=True), "s001")
            self.assertTrue(any("session_id 'shared' appears in multiple splits" in error for error in errors))

    def test_missing_non_target_identity_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = self._manifest(Path(temp_dir))
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            payload["entries"][3]["speaker_id"] = ""
            manifest.write_text(json.dumps(payload), encoding="utf-8")
            self.assertIn("entry 3: missing speaker_id", validate_personalized_manifest(manifest, "s001"))

    def test_empty_collection_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "empty.json"
            manifest.write_text('{"entries": []}', encoding="utf-8")
            self.assertEqual(validate_personalized_manifest(manifest, "s001"), ["entries must be a non-empty list"])

    def test_non_target_must_remain_positive_phrase_example(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = self._manifest(Path(temp_dir))
            payload = json.loads(manifest.read_text(encoding="utf-8"))
            payload["entries"][3]["label"] = "negative"
            manifest.write_text(json.dumps(payload), encoding="utf-8")
            errors = validate_personalized_manifest(manifest, "s001")
            self.assertTrue(any("must retain label 'positive'" in error for error in errors))

    def test_preparation_preserves_personalized_provenance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            wav_path = root / "positive" / "clip.wav"
            _write_wav(wav_path)
            metadata = root / "metadata.csv"
            metadata.write_text(
                "path,label,split,source_id,speaker_id,recording_type,target_speaker,speaker_role,phrase_variant,session_id\n"
                "positive/clip.wav,positive,train,session-a,s001,consented_human_recording,true,target,Hey TARS,session-a\n",
                encoding="utf-8",
            )
            output = root / "manifest.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "prepare_hey_tars_dataset.py"), "--input-dir", str(root),
                 "--metadata-csv", str(metadata), "--output", str(output)],
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            entry = json.loads(output.read_text(encoding="utf-8"))["entries"][0]
            self.assertEqual(entry["speaker_role"], "target")
            self.assertEqual(entry["target_speaker"], "true")
            self.assertEqual(entry["session_id"], "session-a")


if __name__ == "__main__":
    unittest.main()
