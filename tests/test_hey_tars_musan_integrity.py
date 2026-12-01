"""Regression tests for MUSAN dataset manifest integrity.

The suite intentionally separates two validation modes:

* metadata-only: validates manifest, checksums, CSV, licensing, and split metadata.
  This mode does not require audio files and is the mode used by ordinary CI.
* full-dataset: validates metadata plus every referenced WAV file's existence,
  format, duration, silence, and SHA-256 hash. It fails explicitly when required
  files are missing.
"""

import csv
import hashlib
import importlib.util
import json
import struct
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "training" / "hey_tars" / "datasets" / "metadata" / "musan_noise_manifest.json"
SHA256_FILE = ROOT / "training" / "hey_tars" / "datasets" / "metadata" / "musan_noise_manifest.sha256"
METADATA_CSV = ROOT / "training" / "hey_tars" / "datasets" / "metadata" / "musan_noise_metadata.csv"

SPEC = importlib.util.spec_from_file_location(
    "musan_integrity", ROOT / "training" / "hey_tars" / "validate_musan_integrity.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)


def sha256_file(path: Path) -> str:
    return MODULE.sha256_file(path)


def write_wav(path: Path, *, sample_rate: int = 16000, frames: int = 8000, amplitude: int = 1000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        payload = struct.pack("<" + "h" * frames, *([amplitude] * frames))
        handle.writeframes(payload)


def make_manifest_entry(path: str, sha256: str, split: str = "train") -> dict:
    return {
        "id": hashlib.sha256(path.encode()).hexdigest()[:16],
        "path": path,
        "label": "negative",
        "split": split,
        "source_id": path,
        "speaker_id": None,
        "duration_seconds": 0.5,
        "num_samples": 8000,
        "sample_rate": 16000,
        "channels": 1,
        "sample_width_bytes": 2,
        "sha256": sha256,
        "license": "CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)",
        "source_url": "https://huggingface.co/datasets/FluidInference/musan",
        "acquisition_method": "download_huggingface",
        "notes": "FluidInference MUSAN noise; category=free-sound; original=noise-free-sound-0000.wav",
    }


class TestMusanMetadataInvariants(unittest.TestCase):
    def test_metadata_mode_passes_for_current_manifest(self):
        errors = MODULE.manifest_metadata_errors(
            MODULE.load_manifest(MANIFEST),
            sha256_path=SHA256_FILE,
            csv_path=METADATA_CSV,
        )
        self.assertEqual(errors, [], "\n".join(errors))

    def test_exact_entry_count(self):
        manifest = MODULE.load_manifest(MANIFEST)
        self.assertEqual(manifest["entry_count"], 763)
        self.assertEqual(len(manifest["entries"]), 763)

    def test_exact_split_counts(self):
        from collections import Counter

        manifest = MODULE.load_manifest(MANIFEST)
        self.assertEqual(Counter(e["split"] for e in manifest["entries"]), {
            "train": 536,
            "validation": 116,
            "test": 111,
        })

    def test_category_counts(self):
        from collections import Counter

        manifest = MODULE.load_manifest(MANIFEST)
        categories = Counter(MODULE.category_from_notes(e.get("notes", "")) for e in manifest["entries"])
        self.assertEqual(categories, {"free-sound": 717, "sound-bible": 46})

    def test_checksum_path_pairing(self):
        manifest = MODULE.load_manifest(MANIFEST)
        hash_to_path = {}
        with SHA256_FILE.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    digest, path = line.split()[:2]
                    hash_to_path[digest] = path
        for entry in manifest["entries"]:
            self.assertEqual(hash_to_path[entry["sha256"]], entry["path"])

    def test_source_id_split_isolation(self):
        manifest = MODULE.load_manifest(MANIFEST)
        seen = {}
        for entry in manifest["entries"]:
            seen.setdefault(entry["source_id"], set()).add(entry["split"])
        self.assertTrue(all(len(splits) == 1 for splits in seen.values()))


class TestMusanMetadataFailures(unittest.TestCase):
    def _temp_paths(self):
        tmp = Path(tempfile.mkdtemp())
        return tmp

    def test_duplicate_path_is_detected(self):
        tmp = self._temp_paths()
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 2,
            "entries": [entry, dict(entry)],
        }
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n{digest}  a.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)
            writer.writerow(entry)
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("duplicate manifest paths" in e for e in errors))

    def test_source_leakage_is_detected(self):
        tmp = self._temp_paths()
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry_train = make_manifest_entry("a.wav", digest, split="train")
        entry_test = make_manifest_entry("a.wav", digest, split="test")
        # Distinct paths but same source_id to simulate leakage.
        entry_test["path"] = "b.wav"
        entry_test["id"] = hashlib.sha256(b"b.wav").hexdigest()[:16]
        entry_test["source_id"] = "a.wav"
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 2,
            "entries": [entry_train, entry_test],
        }
        (tmp / "musan_noise_manifest.sha256").write_text(
            f"{digest}  a.wav\n{digest}  b.wav\n", encoding="utf-8"
        )
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry_train.keys()))
            writer.writeheader()
            writer.writerow(entry_train)
            writer.writerow(entry_test)
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("appears in multiple splits" in e for e in errors))

    def test_missing_license_is_detected(self):
        tmp = self._temp_paths()
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        entry["license"] = ""
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 1,
            "entries": [entry],
        }
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("missing license metadata" in e for e in errors))

    def test_checksum_path_mismatch_is_detected(self):
        tmp = self._temp_paths()
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 1,
            "entries": [entry],
        }
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  wrong.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("checksum path mismatch" in e for e in errors))


class TestMusanFullDatasetMode(unittest.TestCase):
    def test_full_mode_passes_with_valid_fixture(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 1,
            "entries": [entry],
        }
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)

        # Full mode should pass for a valid fixture even though counts differ from
        # the real 763-entry invariants; bypass invariant count by monkeypatching.
        original_expected = MODULE.EXPECTED_ENTRY_COUNT
        original_splits = MODULE.EXPECTED_SPLIT_COUNTS
        original_categories = MODULE.EXPECTED_CATEGORY_COUNTS
        try:
            MODULE.EXPECTED_ENTRY_COUNT = 1
            MODULE.EXPECTED_SPLIT_COUNTS = {"train": 1, "validation": 0, "test": 0}
            MODULE.EXPECTED_CATEGORY_COUNTS = {"free-sound": 1}
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 0.5
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            MODULE.EXPECTED_ENTRY_COUNT = original_expected
            MODULE.EXPECTED_SPLIT_COUNTS = original_splits
            MODULE.EXPECTED_CATEGORY_COUNTS = original_categories
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 18263.995007
        self.assertEqual(errors, [], "\n".join(errors))

    def test_full_mode_fails_when_file_missing(self):
        tmp = Path(tempfile.mkdtemp())
        entry = make_manifest_entry("missing.wav", "0" * 64)
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 1,
            "entries": [entry],
        }
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'0' * 64}  missing.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)

        original_expected = MODULE.EXPECTED_ENTRY_COUNT
        original_splits = MODULE.EXPECTED_SPLIT_COUNTS
        original_categories = MODULE.EXPECTED_CATEGORY_COUNTS
        try:
            MODULE.EXPECTED_ENTRY_COUNT = 1
            MODULE.EXPECTED_SPLIT_COUNTS = {"train": 1, "validation": 0, "test": 0}
            MODULE.EXPECTED_CATEGORY_COUNTS = {"free-sound": 1}
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 0.5
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            MODULE.EXPECTED_ENTRY_COUNT = original_expected
            MODULE.EXPECTED_SPLIT_COUNTS = original_splits
            MODULE.EXPECTED_CATEGORY_COUNTS = original_categories
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 18263.995007
        self.assertTrue(any("missing audio file" in e for e in errors))

    def test_full_mode_detects_hash_mismatch(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav, amplitude=1000)
        entry = make_manifest_entry("a.wav", "f" * 64)
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 1,
            "entries": [entry],
        }
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'f' * 64}  a.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)

        original_expected = MODULE.EXPECTED_ENTRY_COUNT
        original_splits = MODULE.EXPECTED_SPLIT_COUNTS
        original_categories = MODULE.EXPECTED_CATEGORY_COUNTS
        try:
            MODULE.EXPECTED_ENTRY_COUNT = 1
            MODULE.EXPECTED_SPLIT_COUNTS = {"train": 1, "validation": 0, "test": 0}
            MODULE.EXPECTED_CATEGORY_COUNTS = {"free-sound": 1}
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 0.5
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            MODULE.EXPECTED_ENTRY_COUNT = original_expected
            MODULE.EXPECTED_SPLIT_COUNTS = original_splits
            MODULE.EXPECTED_CATEGORY_COUNTS = original_categories
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 18263.995007
        self.assertTrue(any("SHA-256 mismatch" in e for e in errors))

    def test_full_mode_detects_bad_wav(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "bad.wav"
        wav.write_bytes(b"not a wav")
        digest = sha256_file(wav)
        entry = make_manifest_entry("bad.wav", digest)
        manifest = {
            "dataset_name": "musan_noise_negatives",
            "version": "1.0.0",
            "baseline_commit": "d59184a",
            "root_dir": ".",
            "entry_count": 1,
            "entries": [entry],
        }
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  bad.wav\n", encoding="utf-8")
        with (tmp / "musan_noise_metadata.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(entry.keys()))
            writer.writeheader()
            writer.writerow(entry)

        original_expected = MODULE.EXPECTED_ENTRY_COUNT
        original_splits = MODULE.EXPECTED_SPLIT_COUNTS
        original_categories = MODULE.EXPECTED_CATEGORY_COUNTS
        try:
            MODULE.EXPECTED_ENTRY_COUNT = 1
            MODULE.EXPECTED_SPLIT_COUNTS = {"train": 1, "validation": 0, "test": 0}
            MODULE.EXPECTED_CATEGORY_COUNTS = {"free-sound": 1}
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 0.5
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            MODULE.EXPECTED_ENTRY_COUNT = original_expected
            MODULE.EXPECTED_SPLIT_COUNTS = original_splits
            MODULE.EXPECTED_CATEGORY_COUNTS = original_categories
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 18263.995007
        self.assertTrue(any("invalid WAV file" in e for e in errors) or any("missing audio file" in e for e in errors))

    def test_cli_reports_metadata_mode(self):
        import subprocess
        import sys

        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "training" / "hey_tars" / "validate_musan_integrity.py"),
                "--manifest",
                str(MANIFEST),
                "--mode",
                "metadata",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("metadata-only", result.stdout)

    def test_cli_reports_full_mode_failure(self):
        import subprocess
        import sys

        result = subprocess.run(
            [
                sys.executable,
                str(ROOT / "training" / "hey_tars" / "validate_musan_integrity.py"),
                "--manifest",
                str(MANIFEST),
                "--mode",
                "full",
            ],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("full-dataset", result.stdout)
        self.assertIn("missing audio file", result.stdout)


if __name__ == "__main__":
    unittest.main()
