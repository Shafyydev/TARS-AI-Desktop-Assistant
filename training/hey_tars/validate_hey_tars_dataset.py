#!/usr/bin/env python3
"""Validate a Hey TARS dataset manifest and its referenced audio files."""

import argparse
import json
import wave
from pathlib import Path

VALID_LABELS = {"positive", "negative"}
VALID_SPLITS = {"train", "validation", "test"}


def sha256_file(path):
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate_manifest(manifest_path, min_test_positives=1, min_test_negatives=1):
    path = Path(manifest_path).resolve()
    with open(path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    root_dir = Path(manifest.get("root_dir", "."))
    audio_root = (path.parent / root_dir).resolve()

    errors = []
    for field in ("dataset_name", "version", "baseline_commit", "entries"):
        if field not in manifest:
            errors.append(f"missing top-level field: {field}")

    entries = manifest.get("entries", [])
    if not isinstance(entries, list) or not entries:
        errors.append("entries must be a non-empty list")
        return errors

    seen_hashes = {}
    split_counts = {label: {split: 0 for split in VALID_SPLITS} for label in VALID_LABELS}
    for index, entry in enumerate(entries):
        prefix = f"entry {index}"
        for field in ("id", "path", "label", "split", "source_id", "duration_seconds", "sha256"):
            if field not in entry:
                errors.append(f"{prefix}: missing field {field}")

        label = entry.get("label")
        split = entry.get("split")
        if label not in VALID_LABELS:
            errors.append(f"{prefix}: invalid label {label!r}")
        if split not in VALID_SPLITS:
            errors.append(f"{prefix}: invalid split {split!r}")

        audio_path = audio_root / entry.get("path", "")
        try:
            audio_path.resolve().relative_to(audio_root)
        except ValueError:
            errors.append(f"{prefix}: path escapes dataset root")
            continue
        if not audio_path.is_file():
            errors.append(f"{prefix}: missing audio file {audio_path}")
            continue

        try:
            with wave.open(str(audio_path), "rb") as handle:
                if handle.getframerate() != 16000:
                    errors.append(f"{prefix}: expected 16000 Hz")
                if handle.getnchannels() != 1:
                    errors.append(f"{prefix}: expected mono audio")
                if handle.getsampwidth() != 2:
                    errors.append(f"{prefix}: expected 16-bit PCM")
                if handle.getnframes() <= 0:
                    errors.append(f"{prefix}: empty audio")
        except wave.Error as exc:
            errors.append(f"{prefix}: invalid WAV file ({exc})")
            continue

        actual_hash = sha256_file(audio_path)
        if actual_hash != entry.get("sha256"):
            errors.append(f"{prefix}: SHA-256 mismatch")

        if entry.get("sha256") in seen_hashes and seen_hashes[entry["sha256"]] != entry.get("path"):
            errors.append(f"{prefix}: duplicate audio hash across entries")
        seen_hashes[entry.get("sha256")] = entry.get("path")

        if label in VALID_LABELS and split in VALID_SPLITS:
            split_counts[label][split] += 1

    # Cross-split leakage check by hash and source.
    hash_to_splits = {}
    source_to_splits = {}
    for entry in entries:
        hash_to_splits.setdefault(entry.get("sha256"), set()).add(entry.get("split"))
        source_to_splits.setdefault(entry.get("source_id"), set()).add(entry.get("split"))
    for audio_hash, splits in hash_to_splits.items():
        if len(splits) > 1:
            errors.append(f"audio hash {audio_hash} appears in multiple splits: {sorted(splits)}")
    for source_id, splits in source_to_splits.items():
        if len(splits) > 1:
            errors.append(f"source_id {source_id!r} appears in multiple splits: {sorted(splits)}")

    if split_counts["positive"]["test"] < min_test_positives:
        errors.append(f"need at least {min_test_positives} held-out positive test files")
    if split_counts["negative"]["test"] < min_test_negatives:
        errors.append(f"need at least {min_test_negatives} held-out negative test files")

    return errors, split_counts


def main():
    parser = argparse.ArgumentParser(description="Validate a Hey TARS dataset manifest.")
    parser.add_argument("--manifest", required=True, help="Manifest JSON path.")
    parser.add_argument("--min-test-positives", type=int, default=1)
    parser.add_argument("--min-test-negatives", type=int, default=1)
    args = parser.parse_args()

    errors, split_counts = validate_manifest(
        args.manifest, args.min_test_positives, args.min_test_negatives
    )
    print("Split counts:")
    for label in sorted(split_counts):
        print(f"  {label}: {split_counts[label]}")

    if errors:
        print("Validation errors:")
        for error in errors:
            print(f"  - {error}")
        raise SystemExit(1)

    print("Dataset manifest validation passed.")


if __name__ == "__main__":
    main()
