"""Training-input guards with synthetic fixtures; no model accuracy claims."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training/hey_tars"))
from probe_personal_phrase_training import check_isolation, complete_pcm16, select_negatives


class PersonalPhraseProbeTests(unittest.TestCase):
    def fixture(self, root, name, speaker, split="train", truncated=False):
        path = root / (name + ".wav")
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(np.full(8000, 100, dtype="<i2").tobytes())
        if truncated:
            path.write_bytes(path.read_bytes()[:-1000])
        return {"path": path.name, "label": "negative", "split": split, "speaker_id": speaker,
                "source_id": speaker + "_" + split, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "license": "synthetic-unit-fixture-only"}

    def manifest(self, root, entries):
        path = root / "manifest.json"
        path.write_text(json.dumps({"root_dir": ".", "entries": entries}), encoding="utf-8")
        return path

    def test_header_length_is_not_accepted_as_actual_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            complete = self.fixture(root, "complete", "s1")
            incomplete = self.fixture(root, "incomplete", "s2", truncated=True)
            self.assertTrue(complete_pcm16(root / complete["path"]))
            self.assertFalse(complete_pcm16(root / incomplete["path"]))

    def test_incomplete_audio_is_explicitly_excluded_without_modifying_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bad = self.fixture(root, "bad", "0", truncated=True)
            entries = [bad, self.fixture(root, "a", "1"), self.fixture(root, "b", "2")]
            before = (root / bad["path"]).read_bytes()
            excluded = []
            selected = select_negatives(self.manifest(root, entries), "train", 2, excluded=excluded)
            self.assertEqual(len(selected), 2)
            self.assertEqual(len(excluded), 1)
            self.assertEqual(excluded[0]["sha256"], bad["sha256"])
            self.assertEqual((root / bad["path"]).read_bytes(), before)

    def test_selection_never_uses_validation_or_test_as_training(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entries = [self.fixture(root, "train", "1"), self.fixture(root, "validation", "2", "validation"),
                       self.fixture(root, "test", "3", "test")]
            manifest = self.manifest(root, entries)
            selected = select_negatives(manifest, "train", 1)
            self.assertEqual([e["split"] for e in selected], ["train"])
            with self.assertRaises(ValueError):
                select_negatives(manifest, "test", 1)

    def test_manifest_hash_mismatch_stops_experiment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            entry = self.fixture(root, "train", "1")
            path = self.manifest(root, [entry])
            (root / entry["path"]).write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                select_negatives(path, "train", 1)

    def test_every_evidence_key_rejects_train_validation_leakage(self):
        train = {"sha256": "train", "source_id": "train", "session_id": "train", "split": "train"}
        for key in ("sha256", "source_id", "session_id"):
            validation = {"sha256": "val", "source_id": "val", "session_id": "val", "split": "validation"}
            validation[key] = train[key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "leakage"):
                check_isolation([train], [validation])


if __name__ == "__main__":
    unittest.main()
