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
import subprocess
import sys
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


def make_manifest_entry(path: str, sha256: str, split: str = "train", **overrides) -> dict:
    entry = {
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
    entry.update(overrides)
    return entry


def make_manifest(entries, **overrides):
    manifest = {
        "dataset_name": "musan_noise_negatives",
        "version": "1.0.0",
        "baseline_commit": "d59184a",
        "root_dir": ".",
        "entry_count": len(entries),
        "entries": entries,
    }
    manifest.update(overrides)
    return manifest


def write_csv(path: Path, entries):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(entries[0].keys()))
        writer.writeheader()
        writer.writerows(entries)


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

    def test_unique_nonempty_ids(self):
        manifest = MODULE.load_manifest(MANIFEST)
        ids = [e["id"] for e in manifest["entries"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(isinstance(i, str) and i.strip() for i in ids))


class TestMusanMetadataFailures(unittest.TestCase):
    def _make_fixture(self, entries, **manifest_overrides):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        for entry in entries:
            if entry.get("sha256") in (None, "0" * 64):
                entry["sha256"] = digest
            if "path" not in entry:
                entry["path"] = "a.wav"
        manifest = make_manifest(entries, **manifest_overrides)
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(
            "".join(f"{e['sha256']}  {e['path']}\n" for e in entries), encoding="utf-8"
        )
        write_csv(tmp / "musan_noise_metadata.csv", entries)
        return tmp, manifest

    def test_duplicate_path_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = make_manifest([entry, dict(entry)], entry_count=2)
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry, dict(entry)])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("duplicate manifest paths" in e for e in errors))

    def test_duplicate_hash_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        e1 = make_manifest_entry("a.wav", digest)
        e2 = make_manifest_entry("b.wav", digest)
        manifest = make_manifest([e1, e2], entry_count=2)
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n{digest}  b.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [e1, e2])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("duplicate manifest hashes" in e for e in errors))

    def test_duplicate_id_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        e1 = make_manifest_entry("a.wav", digest, id="same")
        e2 = make_manifest_entry("b.wav", digest, id="same")
        manifest = make_manifest([e1, e2], entry_count=2)
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n{digest}  b.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [e1, e2])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("duplicate entry ids" in e for e in errors))

    def test_empty_id_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, id="   ")
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("empty id" in e or "id must be" in e for e in errors))

    def test_source_leakage_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry_train = make_manifest_entry("a.wav", digest, split="train", source_id="shared")
        entry_test = make_manifest_entry("b.wav", digest, split="test", source_id="shared")
        manifest = make_manifest([entry_train, entry_test], entry_count=2)
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n{digest}  b.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry_train, entry_test])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("appears in multiple splits" in e for e in errors))

    def test_missing_license_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, license="")
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("missing license metadata" in e for e in errors))

    def test_checksum_path_mismatch_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  wrong.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("checksum path mismatch" in e for e in errors))

    def test_invalid_hash_format_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        entry = make_manifest_entry("a.wav", "not-a-hash")
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'0' * 64}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("sha256 must be 64 lowercase hex" in e for e in errors))

    def test_invalid_label_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, label="positive")
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("invalid label" in e for e in errors))

    def test_invalid_split_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, split="train")
        entry["split"] = "holdout"
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("invalid split" in e for e in errors))

    def test_missing_top_level_field_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = make_manifest([entry])
        del manifest["version"]
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("missing top-level field: version" in e for e in errors))

    def test_entry_count_mismatch_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = make_manifest([entry], entry_count=2)
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("entry_count 2 does not match" in e for e in errors))

    def test_wrong_source_url_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, source_url="https://example.com")
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("unexpected source_url" in e for e in errors))

    def test_wrong_acquisition_method_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, acquisition_method="manual")
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("unexpected acquisition_method" in e for e in errors))

    def test_csv_manifest_mismatch_is_detected(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest)
        manifest = make_manifest([entry])
        bad_entry = dict(entry)
        bad_entry["license"] = "different"
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [bad_entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("CSV/manifest mismatch" in e for e in errors))

    def test_path_traversal_is_detected_in_metadata_mode(self):
        tmp = Path(tempfile.mkdtemp())
        entry = make_manifest_entry("../escape.wav", "0" * 64)
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'0' * 64}  ../escape.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("unsafe or non-relative path" in e for e in errors))

    def test_absolute_path_is_detected_in_metadata_mode(self):
        tmp = Path(tempfile.mkdtemp())
        entry = make_manifest_entry("C:/absolute.wav", "0" * 64)
        manifest = make_manifest([entry])
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'0' * 64}  C:/absolute.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        errors = MODULE.manifest_metadata_errors(
            manifest,
            sha256_path=tmp / "musan_noise_manifest.sha256",
            csv_path=tmp / "musan_noise_metadata.csv",
        )
        self.assertTrue(any("unsafe or non-relative path" in e for e in errors))

    def test_incorrect_split_counts_are_detected(self):
        original = MODULE.EXPECTED_SPLIT_COUNTS
        try:
            MODULE.EXPECTED_SPLIT_COUNTS = {"train": 2, "validation": 0, "test": 0}
            tmp = Path(tempfile.mkdtemp())
            wav = tmp / "a.wav"
            write_wav(wav)
            digest = sha256_file(wav)
            entry = make_manifest_entry("a.wav", digest, split="train")
            manifest = make_manifest([entry])
            (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
            write_csv(tmp / "musan_noise_metadata.csv", [entry])
            errors = MODULE.manifest_metadata_errors(
                manifest,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
            self.assertTrue(any("split counts" in e for e in errors))
        finally:
            MODULE.EXPECTED_SPLIT_COUNTS = original

    def test_incorrect_category_counts_are_detected(self):
        original = MODULE.EXPECTED_CATEGORY_COUNTS
        try:
            MODULE.EXPECTED_CATEGORY_COUNTS = {"free-sound": 2, "sound-bible": 0}
            tmp = Path(tempfile.mkdtemp())
            wav = tmp / "a.wav"
            write_wav(wav)
            digest = sha256_file(wav)
            entry = make_manifest_entry("a.wav", digest)
            manifest = make_manifest([entry])
            (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
            write_csv(tmp / "musan_noise_metadata.csv", [entry])
            errors = MODULE.manifest_metadata_errors(
                manifest,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
            self.assertTrue(any("category counts" in e for e in errors))
        finally:
            MODULE.EXPECTED_CATEGORY_COUNTS = original

    def test_total_duration_mismatch_is_detected(self):
        original = MODULE.EXPECTED_TOTAL_DURATION_SECONDS
        try:
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 999.0
            tmp = Path(tempfile.mkdtemp())
            wav = tmp / "a.wav"
            write_wav(wav)
            digest = sha256_file(wav)
            entry = make_manifest_entry("a.wav", digest)
            manifest = make_manifest([entry])
            (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
            write_csv(tmp / "musan_noise_metadata.csv", [entry])
            errors = MODULE.manifest_metadata_errors(
                manifest,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
            self.assertTrue(any("total duration" in e for e in errors))
        finally:
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = original

    def test_missing_top_level_fields_are_detected(self):
        for field in ("dataset_name", "version", "baseline_commit", "entries", "root_dir", "entry_count"):
            tmp = Path(tempfile.mkdtemp())
            wav = tmp / "a.wav"
            write_wav(wav)
            digest = sha256_file(wav)
            entry = make_manifest_entry("a.wav", digest)
            manifest = make_manifest([entry])
            del manifest[field]
            (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
            write_csv(tmp / "musan_noise_metadata.csv", [entry])
            errors = MODULE.manifest_metadata_errors(
                manifest,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
            self.assertTrue(any(f"missing top-level field: {field}" in e for e in errors))


class TestMusanFullDatasetMode(unittest.TestCase):
    def _fixture(self, *, frames=8000, amplitude=1000, sample_rate=16000, manifest_overrides=None, entry_overrides=None):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "a.wav"
        write_wav(wav, sample_rate=sample_rate, frames=frames, amplitude=amplitude)
        digest = sha256_file(wav)
        entry = make_manifest_entry("a.wav", digest, **(entry_overrides or {}))
        manifest = make_manifest([entry], **(manifest_overrides or {}))
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])
        return tmp, manifest, manifest_path

    def _patch_expected(self):
        return {
            "EXPECTED_ENTRY_COUNT": (MODULE.EXPECTED_ENTRY_COUNT, 1),
            "EXPECTED_SPLIT_COUNTS": (MODULE.EXPECTED_SPLIT_COUNTS, {"train": 1, "validation": 0, "test": 0}),
            "EXPECTED_CATEGORY_COUNTS": (MODULE.EXPECTED_CATEGORY_COUNTS, {"free-sound": 1}),
            "EXPECTED_TOTAL_DURATION_SECONDS": (MODULE.EXPECTED_TOTAL_DURATION_SECONDS, 0.5),
        }

    def test_full_mode_passes_with_valid_fixture(self):
        tmp, manifest, manifest_path = self._fixture()
        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertEqual(errors, [], "\n".join(errors))

    def test_full_mode_fails_when_file_missing(self):
        tmp = Path(tempfile.mkdtemp())
        entry = make_manifest_entry("missing.wav", "0" * 64)
        manifest = make_manifest([entry])
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'0' * 64}  missing.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])

        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertTrue(any("missing audio file" in e for e in errors))

    def test_full_mode_detects_hash_mismatch(self):
        tmp, manifest, manifest_path = self._fixture()
        manifest["entries"][0]["sha256"] = "f" * 64
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        # Force checksum file to wrong hash as well.
        (tmp / "musan_noise_manifest.sha256").write_text(f"{'f' * 64}  a.wav\n", encoding="utf-8")
        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertTrue(any("SHA-256 mismatch" in e for e in errors))

    def test_full_mode_detects_bad_wav(self):
        tmp = Path(tempfile.mkdtemp())
        wav = tmp / "bad.wav"
        wav.write_bytes(b"not a wav")
        digest = sha256_file(wav)
        entry = make_manifest_entry("bad.wav", digest)
        manifest = make_manifest([entry])
        manifest_path = tmp / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  bad.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])

        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertTrue(any("invalid WAV file" in e for e in errors))

    def test_full_mode_detects_silent_wav(self):
        tmp, manifest, manifest_path = self._fixture(amplitude=0)
        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertTrue(any("silent or too quiet" in e for e in errors))

    def test_full_mode_detects_short_wav(self):
        tmp, manifest, manifest_path = self._fixture(frames=1000)
        # Update manifest num_samples/duration to mismatched values to trigger multiple errors.
        entry = manifest["entries"][0]
        entry["num_samples"] = 1000
        entry["duration_seconds"] = 1000 / 16000
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        # Rewrite checksum unchanged.
        digest = sha256_file(tmp / "a.wav")
        (tmp / "musan_noise_manifest.sha256").write_text(f"{digest}  a.wav\n", encoding="utf-8")
        write_csv(tmp / "musan_noise_metadata.csv", [entry])

        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        # Duration expected 0.5 would mismatch; adjust patched total duration to actual.
        MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 1000 / 16000
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
            MODULE.EXPECTED_TOTAL_DURATION_SECONDS = 18263.995007
        self.assertTrue(any("shorter than 0.25s" in e for e in errors) or any("duration mismatch" in e for e in errors))

    def test_full_mode_detects_wav_metadata_mismatch(self):
        tmp, manifest, manifest_path = self._fixture(sample_rate=8000)
        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertTrue(any("sample rate mismatch" in e for e in errors))

    def test_full_mode_detects_duration_mismatch(self):
        tmp, manifest, manifest_path = self._fixture(entry_overrides={"duration_seconds": 0.25})
        saved = self._patch_expected()
        for attr, (old, new) in saved.items():
            setattr(MODULE, attr, new)
        try:
            errors = MODULE.full_dataset_errors(
                manifest,
                manifest_path=manifest_path,
                sha256_path=tmp / "musan_noise_manifest.sha256",
                csv_path=tmp / "musan_noise_metadata.csv",
            )
        finally:
            for attr, (old, new) in saved.items():
                setattr(MODULE, attr, old)
        self.assertTrue(any("duration mismatch" in e for e in errors))

    def test_cli_reports_metadata_mode(self):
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
        self.assertIn("Audio-file integrity was NOT checked", result.stdout)

    def test_cli_reports_full_mode_failure(self):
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
