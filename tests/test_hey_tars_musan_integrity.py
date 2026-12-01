"""Regression tests for MUSAN dataset manifest integrity."""

import json
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "training" / "hey_tars" / "datasets" / "metadata" / "musan_noise_manifest.json"
SHA256_FILE = ROOT / "training" / "hey_tars" / "datasets" / "metadata" / "musan_noise_manifest.sha256"
METADATA_CSV = ROOT / "training" / "hey_tars" / "datasets" / "metadata" / "musan_noise_metadata.csv"


class TestMusanManifestIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(MANIFEST, encoding="utf-8") as handle:
            cls.manifest = json.load(handle)
        cls.entries = cls.manifest["entries"]

    def test_manifest_entry_count_matches_declared(self):
        self.assertEqual(self.manifest["entry_count"], len(self.entries))

    def test_manifest_has_required_top_level_fields(self):
        for field in ("dataset_name", "version", "baseline_commit", "entries", "root_dir"):
            self.assertIn(field, self.manifest)

    def test_all_entries_have_required_fields(self):
        required = ("id", "path", "label", "split", "source_id", "duration_seconds", "sha256")
        for i, entry in enumerate(self.entries):
            for field in required:
                self.assertIn(field, entry, f"entry {i} missing {field}")

    def test_all_paths_are_unique(self):
        paths = [e["path"] for e in self.entries]
        self.assertEqual(len(paths), len(set(paths)))

    def test_all_hashes_are_unique(self):
        hashes = [e["sha256"] for e in self.entries]
        self.assertEqual(len(hashes), len(set(hashes)))

    def test_all_entries_are_negative_label(self):
        for e in self.entries:
            self.assertEqual(e["label"], "negative")

    def test_all_splits_are_valid(self):
        for e in self.entries:
            self.assertIn(e["split"], {"train", "validation", "test"})

    def test_no_empty_durations(self):
        for e in self.entries:
            self.assertGreater(e["duration_seconds"], 0)

    def test_no_short_durations(self):
        for e in self.entries:
            self.assertGreaterEqual(e["duration_seconds"], 0.25)

    def test_sha256_hashes_are_64_hex_chars(self):
        for e in self.entries:
            h = e["sha256"]
            self.assertEqual(len(h), 64)
            self.assertTrue(all(c in "0123456789abcdef" for c in h))

    def test_sha256_file_matches_manifest(self):
        with open(SHA256_FILE) as f:
            file_hashes = set(line.split()[0] for line in f if line.strip())
        manifest_hashes = set(e["sha256"] for e in self.entries)
        self.assertEqual(file_hashes, manifest_hashes)

    def test_metadata_csv_row_count_matches(self):
        import csv
        with open(METADATA_CSV, encoding="utf-8") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
        self.assertEqual(len(rows), len(self.entries))

    def test_split_counts_are_reasonable(self):
        from collections import Counter
        splits = Counter(e["split"] for e in self.entries)
        self.assertGreater(splits["train"], 0)
        self.assertGreater(splits["validation"], 0)
        self.assertGreater(splits["test"], 0)
        self.assertEqual(sum(splits.values()), len(self.entries))

    def test_source_url_is_consistent(self):
        urls = set(e["source_url"] for e in self.entries)
        self.assertEqual(len(urls), 1)
        self.assertIn("musan", list(urls)[0].lower())

    def test_acquisition_method_is_consistent(self):
        methods = set(e["acquisition_method"] for e in self.entries)
        self.assertEqual(len(methods), 1)

    def test_total_duration_matches_documented(self):
        total = sum(e["duration_seconds"] for e in self.entries)
        # Documented: 18264.0 seconds (5.073 hours)
        self.assertAlmostEqual(total, 18264.0, places=0)

    def test_test_set_duration_is_below_gate_requirement(self):
        # This test documents the gap: MUSAN test set is only 0.64h
        # Production gate requires 3.0h. This is a known limitation.
        test_duration = sum(e["duration_seconds"] for e in self.entries if e["split"] == "test")
        self.assertLess(test_duration / 3600, 3.0)


if __name__ == "__main__":
    unittest.main()
