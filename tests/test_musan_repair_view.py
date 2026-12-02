"""Synthetic source-repair contracts, never live network or dataset results."""
import copy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "training/hey_tars"))
import acquire_fluidinference_musan_noise as acquisition
import prepare_musan_repair_view as repairs
from validate_hey_tars_dataset import validate_manifest


class MusanRepairViewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = self.root / "original"
        self.original.mkdir()
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(np.full(16000, 100, dtype="<i2").tobytes())
        self.complete = buffer.getvalue()
        self.bad = self.original / "bad.wav"
        self.bad.write_bytes(self.complete[:-1000])
        self.manifest = self.original / "manifest.json"
        self.manifest.write_text(json.dumps({"root_dir": ".", "dataset_name": "synthetic-fixture", "version": "0.1",
            "baseline_commit": "unit-fixture", "entries": [{"id": "fixture", "path": "bad.wav", "label": "negative",
            "split": "validation", "source_id": "fixture", "duration_seconds": 1., "license": "synthetic-fixture",
            "sha256": hashlib.sha256(self.bad.read_bytes()).hexdigest()}]}), encoding="utf-8")
        self.lock = {"repository": "unit-fixture", "revision": "a" * 40, "files": {
            "bad.wav": {"size_bytes": len(self.complete), "sha256": hashlib.sha256(self.complete).hexdigest()}}}
        self.output = self.root / "repaired-view"

    def download(self, url, path, expected):
        self.assertIn("/resolve/" + "a" * 40 + "/bad.wav", url)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(self.complete)

    def test_verified_repair_view_preserves_original_audio_and_manifest(self):
        before_audio, before_manifest = self.bad.read_bytes(), self.manifest.read_bytes()
        with patch.object(repairs, "repair_lock", return_value=self.lock), patch.object(repairs, "download_artifact", side_effect=self.download):
            output = repairs.prepare_view(self.manifest, self.output, True)
        errors, _ = validate_manifest(output, min_test_positives=0, min_test_negatives=0)
        self.assertEqual(errors, [])
        self.assertEqual(self.bad.read_bytes(), before_audio)
        self.assertEqual(self.manifest.read_bytes(), before_manifest)
        self.assertEqual(json.loads(output.read_text())["entries"][0]["split"], "validation")

    def test_network_requires_explicit_download_option(self):
        with patch.object(repairs, "repair_lock", return_value=self.lock), patch.object(repairs, "download_artifact") as download:
            with self.assertRaisesRegex(ValueError, "download-repairs"):
                repairs.prepare_view(self.manifest, self.output)
        download.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_existing_output_and_changed_original_are_preserved(self):
        self.output.mkdir()
        with self.assertRaises(FileExistsError):
            repairs.prepare_view(self.manifest, self.output, True)
        self.bad.write_bytes(b"changed original")
        with patch.object(repairs, "repair_lock", return_value=self.lock):
            with self.assertRaisesRegex(ValueError, "Original data changed"):
                repairs.prepare_view(self.manifest, self.root / "new", True)
        self.assertEqual(self.bad.read_bytes(), b"changed original")

    def test_incorrect_download_never_produces_validated_manifest(self):
        def bad_download(url, path, expected):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"invalid")
        original = self.bad.read_bytes()
        with patch.object(repairs, "repair_lock", return_value=self.lock), patch.object(repairs, "download_artifact", side_effect=bad_download):
            with self.assertRaises(ValueError):
                repairs.prepare_view(self.manifest, self.output, True)
        self.assertFalse((self.output / "manifest.json").exists())
        self.assertEqual(self.bad.read_bytes(), original)

    def test_acquirer_rejects_truncated_existing_data_without_deleting_or_rewriting_it(self):
        metadata = self.original / "musan_noise_metadata.csv"
        metadata.write_text("preserve this metadata", encoding="utf-8")
        before = self.bad.read_bytes()
        self.assertEqual(acquisition.is_valid_wav(self.bad), (False, "truncated WAV data"))
        with patch.object(sys, "argv", ["acquire", "--output-dir", str(self.original)]), \
                patch.object(acquisition, "list_files", return_value=[{"path": "bad.wav"}]), \
                patch.object(acquisition, "download_file"):
            with self.assertRaisesRegex(SystemExit, "preserved"):
                acquisition.main()
        self.assertEqual(self.bad.read_bytes(), before)
        self.assertEqual(metadata.read_text(), "preserve this metadata")


if __name__ == "__main__":
    unittest.main()
