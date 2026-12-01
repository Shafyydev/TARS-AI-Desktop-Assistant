#!/usr/bin/env python3
"""Validate MUSAN noise manifest integrity in metadata-only or full-dataset mode.

Metadata-only mode validates manifest structure, checksum pairing, CSV consistency,
category counts, split isolation, licensing metadata, and documented invariants.
It does not require audio files and therefore cannot be used to claim that the
underlying dataset is present or valid.

Full-dataset mode performs every metadata check plus WAV format, duration, silence,
and SHA-256 checks for every referenced audio file. It fails explicitly when any
required file is missing.

Silence threshold rationale: audio is 16-bit PCM. An RMS below 1.0 is below the
least-significant-bit energy and represents digital silence or unusable audio.
The threshold is configurable through ``--max-silence-rms``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import wave
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

EXPECTED_ENTRY_COUNT = 763
EXPECTED_SPLIT_COUNTS = {"train": 536, "validation": 116, "test": 111}
EXPECTED_CATEGORY_COUNTS = {"free-sound": 717, "sound-bible": 46}
EXPECTED_TOTAL_DURATION_SECONDS = 18263.995007
EXPECTED_SOURCE_URL = "https://huggingface.co/datasets/FluidInference/musan"
EXPECTED_ACQUISITION_METHOD = "download_huggingface"
EXPECTED_DATASET_NAME = "musan_noise_negatives"
EXPECTED_VERSION = "1.0.0"
EXPECTED_BASELINE_COMMIT = "d59184a"
TOTAL_DURATION_TOLERANCE_SECONDS = 0.001
WAV_DURATION_TOLERANCE_SECONDS = 0.001
REQUIRED_AUDIO_SAMPLE_RATE = 16000
REQUIRED_AUDIO_CHANNELS = 1
REQUIRED_AUDIO_SAMPLE_WIDTH = 2

VALID_LABELS = {"negative"}
VALID_SPLITS = {"train", "validation", "test"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def category_from_notes(notes: str) -> str:
    for part in str(notes or "").split(";"):
        part = part.strip()
        if part.startswith("category="):
            return part.split("=", 1)[1].strip()
    return "unknown"


def is_safe_relative_path(path: Any) -> bool:
    """Return True only for non-empty, relative, traversal-free paths."""
    if not isinstance(path, str) or not path.strip():
        return False
    if "\\" in path or path.startswith("/") or path.startswith("\\"):
        return False
    candidate = Path(path)
    if candidate.is_absolute():
        return False
    if any(part in {"", ".", ".."} for part in candidate.parts):
        return False
    # Reject Windows drive letters and other absolute forms.
    if candidate.drive:
        return False
    return True


def _require_top_level_fields(manifest: dict, errors: list[str]) -> None:
    for field in ("dataset_name", "version", "baseline_commit", "entries", "root_dir", "entry_count"):
        if field not in manifest:
            errors.append(f"missing top-level field: {field}")

    if "dataset_name" in manifest and manifest.get("dataset_name") != EXPECTED_DATASET_NAME:
        errors.append(
            f"invalid dataset_name: {manifest.get('dataset_name')!r} "
            f"(expected {EXPECTED_DATASET_NAME!r})"
        )
    if "version" in manifest and manifest.get("version") != EXPECTED_VERSION:
        errors.append(
            f"invalid version: {manifest.get('version')!r} (expected {EXPECTED_VERSION!r})"
        )
    if "baseline_commit" in manifest and manifest.get("baseline_commit") != EXPECTED_BASELINE_COMMIT:
        errors.append(
            f"invalid baseline_commit: {manifest.get('baseline_commit')!r} "
            f"(expected {EXPECTED_BASELINE_COMMIT!r})"
        )


def manifest_metadata_errors(
    manifest: dict,
    *,
    sha256_path: Path,
    csv_path: Path,
) -> list[str]:
    errors: list[str] = []

    _require_top_level_fields(manifest, errors)

    entries = manifest.get("entries")
    if not isinstance(entries, list) or not entries:
        errors.append("entries must be a non-empty list")
        return errors

    if manifest.get("entry_count") != len(entries):
        errors.append(
            f"entry_count {manifest.get('entry_count')} does not match entries length {len(entries)}"
        )
    if len(entries) != EXPECTED_ENTRY_COUNT:
        errors.append(f"expected {EXPECTED_ENTRY_COUNT} entries, found {len(entries)}")

    ids = [str(entry.get("id", "")) for entry in entries]
    for index, entry_id in enumerate(ids):
        if not entry_id.strip():
            errors.append(f"entry {index}: empty id")
    if len(ids) != len(set(ids)):
        errors.append("duplicate entry ids found")

    paths = [str(entry.get("path", "")) for entry in entries]
    hashes = [str(entry.get("sha256", "")) for entry in entries]
    if len(paths) != len(set(paths)):
        errors.append("duplicate manifest paths found")
    if len(hashes) != len(set(hashes)):
        errors.append("duplicate manifest hashes found")

    for index, path in enumerate(paths):
        if not is_safe_relative_path(path):
            errors.append(f"entry {index}: unsafe or non-relative path {path!r}")

    split_counts = {split: 0 for split in VALID_SPLITS}
    category_counts: dict[str, int] = {}
    total_duration = 0.0
    seen_source_splits: dict[str, set[str]] = {}

    for index, entry in enumerate(entries):
        prefix = f"entry {index}"
        for field in (
            "id",
            "path",
            "label",
            "split",
            "source_id",
            "duration_seconds",
            "sha256",
            "license",
            "sample_rate",
            "channels",
            "sample_width_bytes",
            "num_samples",
            "speaker_id",
        ):
            if field not in entry:
                errors.append(f"{prefix}: missing field {field}")

        entry_id = entry.get("id")
        if not isinstance(entry_id, str) or not entry_id.strip():
            errors.append(f"{prefix}: id must be a non-empty string")

        label = entry.get("label")
        split = entry.get("split")
        if label not in VALID_LABELS:
            errors.append(f"{prefix}: invalid label {label!r}")
        if split not in VALID_SPLITS:
            errors.append(f"{prefix}: invalid split {split!r}")
        else:
            split_counts[split] += 1

        path = entry.get("path")
        if not is_safe_relative_path(path):
            errors.append(f"{prefix}: unsafe or non-relative path {path!r}")

        duration = entry.get("duration_seconds")
        if not isinstance(duration, (int, float)) or isinstance(duration, bool) or duration <= 0:
            errors.append(f"{prefix}: duration must be a positive number")
        elif duration < 0.25:
            errors.append(f"{prefix}: duration {duration:.3f}s is shorter than 0.25s")
        else:
            total_duration += float(duration)

        if split == "test":
            pass

        sha256 = entry.get("sha256")
        if (
            not isinstance(sha256, str)
            or len(sha256) != 64
            or any(character not in "0123456789abcdef" for character in sha256)
        ):
            errors.append(f"{prefix}: sha256 must be 64 lowercase hex characters")

        if not str(entry.get("license") or "").strip():
            errors.append(f"{prefix}: missing license metadata")

        source_url = entry.get("source_url")
        if source_url != EXPECTED_SOURCE_URL:
            errors.append(f"{prefix}: unexpected source_url {source_url!r}")

        acquisition_method = entry.get("acquisition_method")
        if acquisition_method != EXPECTED_ACQUISITION_METHOD:
            errors.append(
                f"{prefix}: unexpected acquisition_method {acquisition_method!r}"
            )

        sample_rate = entry.get("sample_rate")
        if sample_rate != REQUIRED_AUDIO_SAMPLE_RATE:
            errors.append(
                f"{prefix}: sample_rate must be {REQUIRED_AUDIO_SAMPLE_RATE}, got {sample_rate!r}"
            )

        channels = entry.get("channels")
        if channels != REQUIRED_AUDIO_CHANNELS:
            errors.append(
                f"{prefix}: channels must be {REQUIRED_AUDIO_CHANNELS}, got {channels!r}"
            )

        sample_width = entry.get("sample_width_bytes")
        if sample_width != REQUIRED_AUDIO_SAMPLE_WIDTH:
            errors.append(
                f"{prefix}: sample_width_bytes must be {REQUIRED_AUDIO_SAMPLE_WIDTH}, got {sample_width!r}"
            )

        num_samples = entry.get("num_samples")
        if not isinstance(num_samples, int) or isinstance(num_samples, bool) or num_samples <= 0:
            errors.append(f"{prefix}: num_samples must be a positive integer")

        # speaker_id is required as a field; its value may be null for noise clips.
        if "speaker_id" not in entry:
            errors.append(f"{prefix}: missing field speaker_id")

        source_id = str(entry.get("source_id", ""))
        seen_source_splits.setdefault(source_id, set()).add(str(split))

        category = category_from_notes(str(entry.get("notes", "")))
        category_counts[category] = category_counts.get(category, 0) + 1

    if split_counts != EXPECTED_SPLIT_COUNTS:
        errors.append(f"split counts {split_counts} do not match expected {EXPECTED_SPLIT_COUNTS}")

    if category_counts != EXPECTED_CATEGORY_COUNTS:
        errors.append(
            f"category counts {category_counts} do not match expected {EXPECTED_CATEGORY_COUNTS}"
        )

    if abs(total_duration - EXPECTED_TOTAL_DURATION_SECONDS) > TOTAL_DURATION_TOLERANCE_SECONDS:
        errors.append(
            f"total duration {total_duration:.3f}s does not match documented "
            f"{EXPECTED_TOTAL_DURATION_SECONDS:.3f}s"
        )

    for source_id, splits in seen_source_splits.items():
        if len(splits) > 1:
            errors.append(f"source_id {source_id!r} appears in multiple splits: {sorted(splits)}")

    # Checksum pairing.
    if not sha256_path.is_file():
        errors.append(f"missing checksum file: {sha256_path}")
    else:
        file_hashes: dict[str, str] = {}
        line_count = 0
        with sha256_path.open(encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line:
                    continue
                line_count += 1
                parts = line.split()
                if len(parts) < 2:
                    errors.append(f"malformed checksum line: {raw_line.rstrip()}")
                    continue
                file_hashes[parts[0]] = parts[1]
        if line_count != len(entries):
            errors.append(f"checksum file has {line_count} lines, expected {len(entries)}")
        manifest_hash_map = {
            str(entry.get("sha256")): str(entry.get("path")) for entry in entries
        }
        if set(file_hashes) != set(manifest_hash_map):
            errors.append("checksum file hash set does not match manifest hash set")
        for digest, path in manifest_hash_map.items():
            if digest in file_hashes and file_hashes[digest] != path:
                errors.append(
                    f"checksum path mismatch for {digest}: file has {file_hashes[digest]!r}, "
                    f"manifest has {path!r}"
                )

    # CSV consistency.
    if not csv_path.is_file():
        errors.append(f"missing metadata CSV: {csv_path}")
    else:
        with csv_path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            rows = list(reader)
        if len(rows) != len(entries):
            errors.append(f"CSV has {len(rows)} rows, expected {len(entries)}")
        manifest_by_path = {str(entry.get("path")): entry for entry in entries}
        csv_paths = [row.get("path") for row in rows]
        if len(csv_paths) != len(set(csv_paths)):
            errors.append("duplicate paths in metadata CSV")
        for row in rows:
            path = row.get("path")
            entry = manifest_by_path.get(str(path))
            if entry is None:
                errors.append(f"CSV row references unknown manifest path: {path!r}")
                continue
            for field in (
                "label",
                "split",
                "source_id",
                "license",
                "source_url",
                "acquisition_method",
                "speaker_id",
            ):
                row_value = "" if row.get(field) is None else row.get(field)
                entry_value = "" if entry.get(field) is None else entry.get(field)
                if row_value != entry_value:
                    errors.append(
                        f"CSV/manifest mismatch for {path}: {field} differs "
                        f"({row.get(field)!r} vs {entry.get(field)!r})"
                    )
            if row.get("notes") != entry.get("notes"):
                errors.append(f"CSV/manifest notes mismatch for {path}")

    return errors


def full_dataset_errors(
    manifest: dict,
    *,
    manifest_path: Path,
    sha256_path: Path,
    csv_path: Path,
    max_silence_rms: float = 1.0,
) -> list[str]:
    errors = manifest_metadata_errors(manifest, sha256_path=sha256_path, csv_path=csv_path)

    root_dir = Path(manifest.get("root_dir", "."))
    audio_root = (manifest_path.parent / root_dir).resolve()

    for index, entry in enumerate(manifest.get("entries", [])):
        prefix = f"entry {index}"
        raw_path = entry.get("path")
        if not is_safe_relative_path(raw_path):
            errors.append(f"{prefix}: unsafe or non-relative path {raw_path!r}")
            continue

        audio_path = audio_root / str(raw_path)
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
                actual_sample_rate = handle.getframerate()
                actual_channels = handle.getnchannels()
                actual_sample_width = handle.getsampwidth()
                actual_frames = handle.getnframes()

                if actual_sample_rate != entry.get("sample_rate"):
                    errors.append(
                        f"{prefix}: sample rate mismatch: manifest {entry.get('sample_rate')}, "
                        f"actual {actual_sample_rate}"
                    )
                if actual_channels != entry.get("channels"):
                    errors.append(
                        f"{prefix}: channel count mismatch: manifest {entry.get('channels')}, "
                        f"actual {actual_channels}"
                    )
                if actual_sample_width != entry.get("sample_width_bytes"):
                    errors.append(
                        f"{prefix}: sample width mismatch: manifest {entry.get('sample_width_bytes')}, "
                        f"actual {actual_sample_width}"
                    )
                if actual_frames != entry.get("num_samples"):
                    errors.append(
                        f"{prefix}: frame count mismatch: manifest {entry.get('num_samples')}, "
                        f"actual {actual_frames}"
                    )

                if actual_frames <= 0:
                    errors.append(f"{prefix}: empty audio file")
                    continue

                actual_duration = actual_frames / actual_sample_rate
                if actual_duration < 0.25:
                    errors.append(
                        f"{prefix}: duration {actual_duration:.3f}s is shorter than 0.25s"
                    )
                if abs(actual_duration - float(entry.get("duration_seconds", 0.0))) > WAV_DURATION_TOLERANCE_SECONDS:
                    errors.append(
                        f"{prefix}: duration mismatch: manifest {entry.get('duration_seconds')}, "
                        f"actual {actual_duration:.6f}"
                    )

                samples = np.frombuffer(handle.readframes(actual_frames), dtype=np.int16)
                if samples.size:
                    rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
                    if rms < max_silence_rms:
                        errors.append(
                            f"{prefix}: audio is silent or too quiet (RMS {rms:.3f})"
                        )
        except (OSError, wave.Error) as exc:
            errors.append(f"{prefix}: invalid WAV file ({exc})")
            continue

        actual_hash = sha256_file(audio_path)
        if actual_hash != entry.get("sha256"):
            errors.append(f"{prefix}: SHA-256 mismatch")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate MUSAN noise manifest integrity.")
    parser.add_argument("--manifest", required=True, help="Manifest JSON path.")
    parser.add_argument(
        "--mode", choices=("metadata", "full"), default="metadata", help="Validation mode."
    )
    parser.add_argument("--sha256-file", help="Checksum file path (defaults to manifest sidecar).")
    parser.add_argument("--metadata-csv", help="Metadata CSV path (defaults to manifest sibling).")
    parser.add_argument(
        "--max-silence-rms",
        type=float,
        default=1.0,
        help="RMS threshold below which 16-bit PCM audio is considered silent.",
    )
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    manifest = load_manifest(manifest_path)
    sha256_path = (
        Path(args.sha256_file).resolve()
        if args.sha256_file
        else manifest_path.with_suffix(".sha256")
    )
    csv_path = (
        Path(args.metadata_csv).resolve()
        if args.metadata_csv
        else manifest_path.parent / "musan_noise_metadata.csv"
    )

    print(
        "MUSAN integrity validation mode: "
        + ("metadata-only" if args.mode == "metadata" else "full-dataset")
    )
    print("Audio-file integrity was NOT checked by this step." if args.mode == "metadata" else "Audio-file integrity WILL be checked by this step.")

    if args.mode == "metadata":
        errors = manifest_metadata_errors(manifest, sha256_path=sha256_path, csv_path=csv_path)
    else:
        errors = full_dataset_errors(
            manifest,
            manifest_path=manifest_path,
            sha256_path=sha256_path,
            csv_path=csv_path,
            max_silence_rms=args.max_silence_rms,
        )

    if errors:
        print("Validation errors:")
        for error in errors:
            print(f"  - {error}")
        return 1

    print("MUSAN integrity validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
