"""Synthetic session fixtures; these are not real recording collection results."""
import csv
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training/hey_tars"))
from prepare_household_session import prepare_session
from prepare_hey_tars_dataset import build_entry
from record_household_session import save_clip
from offline_personalized_verification import load_collection


class PrepareHouseholdSessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.session = self.root / "s002_session002"
        self.train = self.root / "train"
        self.train.mkdir()
        path = self.train / "train.wav"
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(np.full(48000, 100, dtype="<i2").tobytes())
        fields = dict(label="positive", split="train", source_id="s001_session001", session_id="s001_session001",
                      speaker_id="s001", speaker_role="target", target_speaker="true", phrase_variant="Hey TARS",
                      recording_type="human_recording", license="synthetic-unit-fixture-only")
        entry = build_entry(path, self.train, {path.name: fields})
        self.manifest = self.train / "manifest.json"
        self.manifest.write_text(json.dumps({"root_dir": ".", "dataset_name": "synthetic-fixture", "version": "0.1",
                                             "baseline_commit": "unit-fixture", "entries": [entry]}), encoding="utf-8")

    def save(self, count=20, split="validation", session="session002"):
        self.session = self.root / f"s002_{session}"
        rng = np.random.default_rng(20261202)
        for i in range(1, count + 1):
            pcm = rng.integers(-1000, 1000, 48000, dtype=np.int16).astype("<i2").tobytes()
            save_clip(self.session, "s002", session, i, pcm, "synthetic test fixture", "mock device", split=split)

    def snapshots(self):
        return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in self.session.iterdir() if path.suffix in {".wav", ".csv"}}

    def test_completed_session_validates_and_preserves_all_audio_and_csv(self):
        self.save()
        before = self.snapshots()
        output = prepare_session(self.session, self.manifest, "unit-fixture")
        entries = load_collection(output)
        self.assertEqual(len(entries), 20)
        self.assertEqual({e["split"] for e in entries}, {"validation"})
        self.assertEqual({e["speaker_role"] for e in entries}, {"non_target_same_phrase"})
        self.assertEqual(before, self.snapshots())
        self.assertTrue(output.with_suffix(".sha256").is_file())

    def test_incomplete_session_cannot_be_finalized(self):
        self.save(count=19)
        with self.assertRaisesRegex(ValueError, "20-clip"):
            prepare_session(self.session, self.manifest, "unit-fixture")
        self.assertFalse((self.session / "manifest.ready.json").exists())

    def test_final_test_session_requires_explicit_test_preparation(self):
        self.save(split="test", session="session003")
        with self.assertRaisesRegex(ValueError, "provenance"):
            prepare_session(self.session, self.manifest, "unit-fixture")
        output = prepare_session(self.session, self.manifest, "unit-fixture", split="test")
        self.assertEqual({e["split"] for e in load_collection(output)}, {"test"})

    def test_reserved_validation_audio_cannot_be_reused_for_test(self):
        self.save()
        validation = prepare_session(self.session, self.manifest, "unit-fixture")
        self.save(split="test", session="session003")  # Deliberately duplicated synthetic buffers.
        with self.assertRaisesRegex(ValueError, "leakage"):
            prepare_session(self.session, self.manifest, "unit-fixture", split="test", reserved_manifests=[validation])
        self.assertFalse((self.session / "manifest.ready.json").exists())

    def test_extra_unregistered_audio_is_rejected(self):
        self.save()
        (self.session / "extra.wav").write_bytes(next(self.session.glob("*.wav")).read_bytes())
        with self.assertRaisesRegex(ValueError, "match exactly"):
            prepare_session(self.session, self.manifest, "unit-fixture")

    def test_train_audio_cannot_be_relabelled_as_new_validation(self):
        self.save()
        next(self.session.glob("*.wav")).write_bytes((self.train / "train.wav").read_bytes())
        with self.assertRaisesRegex(ValueError, "leakage"):
            prepare_session(self.session, self.manifest, "unit-fixture")
        self.assertFalse(list(self.session.glob("*.json")))

    def test_existing_output_cannot_be_replaced(self):
        self.save()
        path = self.session / "manifest.ready.json"
        path.write_text("preserve existing evidence", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            prepare_session(self.session, self.manifest, "unit-fixture")
        self.assertEqual(path.read_text(), "preserve existing evidence")

    def test_output_cannot_escape_session(self):
        with self.assertRaises(ValueError):
            prepare_session(self.session, self.manifest, "unit-fixture", "../elsewhere.json")

    def test_inconsistent_split_is_rejected_before_writing_manifest(self):
        self.save()
        path = self.session / "metadata.csv"
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            fields = reader.fieldnames
            rows = list(reader)
        rows[0]["split"] = "test"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        with self.assertRaisesRegex(ValueError, "provenance"):
            prepare_session(self.session, self.manifest, "unit-fixture")


if __name__ == "__main__":
    unittest.main()
