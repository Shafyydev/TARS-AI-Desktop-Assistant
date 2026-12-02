#!/usr/bin/env python3
"""Prepare a reproducible Hey TARS dataset manifest.

The script does not copy or fabricate audio. It validates existing WAV files and
writes a manifest containing paths, labels, splits, source IDs, durations, and
SHA-256 hashes.
"""

import argparse
import csv
import hashlib
import json
import os
import wave
from datetime import datetime, timezone
from pathlib import Path

VALID_LABELS = {"positive", "negative"}
VALID_SPLITS = {"train", "validation", "test"}
REQUIRED_SAMPLE_RATE = 16000
REQUIRED_CHANNELS = 1
REQUIRED_SAMPLE_WIDTH = 2
# These fields are optional for the general wake-phrase manifest. When present,
# they keep speaker-verification evidence separate from the binary phrase label.
OPTIONAL_PROVENANCE_FIELDS = (
    "recording_type",
    "target_speaker",
    "speaker_role",
    "phrase_variant",
    "session_id",
)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def wav_properties(path):
    with wave.open(str(path), "rb") as handle:
        return {
            "sample_rate": handle.getframerate(),
            "channels": handle.getnchannels(),
            "sample_width": handle.getsampwidth(),
            "frames": handle.getnframes(),
            "duration_seconds": handle.getnframes() / handle.getframerate(),
        }


def load_metadata(path):
    if path is None:
        return {}
    metadata = {}
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            key = row.get("path") or row.get("file") or row.get("filename")
            if key:
                metadata[key] = row
    return metadata


def infer_label(path):
    parts = [part.lower() for part in path.parts]
    if "positive" in parts:
        return "positive"
    if "negative" in parts:
        return "negative"
    return None


def deterministic_split(source_id):
    value = int(hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:8], 16)
    if value % 100 < 70:
        return "train"
    if value % 100 < 85:
        return "validation"
    return "test"


def metadata_value(metadata, path, root, key):
    candidates = (str(path), path.name, str(path.relative_to(root)).replace("\\", "/"))
    row = None
    for candidate in candidates:
        row = metadata.get(candidate)
        if row:
            break
    if not row:
        return None
    return (row.get(key) or "").strip() or None


def build_entry(path, root, metadata):
    props = wav_properties(path)
    if props["sample_rate"] != REQUIRED_SAMPLE_RATE:
        raise ValueError(f"{path}: expected {REQUIRED_SAMPLE_RATE} Hz, got {props['sample_rate']}")
    if props["channels"] != REQUIRED_CHANNELS:
        raise ValueError(f"{path}: expected mono audio, got {props['channels']} channels")
    if props["sample_width"] != REQUIRED_SAMPLE_WIDTH:
        raise ValueError(f"{path}: expected 16-bit PCM, got {props['sample_width'] * 8}-bit")
    if props["frames"] <= 0 or props["duration_seconds"] <= 0:
        raise ValueError(f"{path}: empty audio file")

    label = metadata_value(metadata, path, root, "label") or infer_label(path)
    if label not in VALID_LABELS:
        raise ValueError(f"{path}: unable to determine a valid label")

    source_id = metadata_value(metadata, path, root, "source_id") or path.parent.name
    split = metadata_value(metadata, path, root, "split") or deterministic_split(source_id)
    if split not in VALID_SPLITS:
        raise ValueError(f"{path}: invalid split {split!r}")

    entry = {
        "id": hashlib.sha256(str(path.relative_to(root)).encode("utf-8")).hexdigest()[:16],
        "path": str(path.relative_to(root)).replace("\\", "/"),
        "label": label,
        "split": split,
        "source_id": source_id,
        "speaker_id": metadata_value(metadata, path, root, "speaker_id"),
        "duration_seconds": round(props["duration_seconds"], 6),
        "num_samples": props["frames"],
        "sample_rate": props["sample_rate"],
        "channels": props["channels"],
        "sample_width_bytes": props["sample_width"],
        "sha256": sha256_file(path),
        "license": metadata_value(metadata, path, root, "license"),
        "source_url": metadata_value(metadata, path, root, "source_url"),
        "acquisition_method": metadata_value(metadata, path, root, "acquisition_method"),
        "notes": metadata_value(metadata, path, root, "notes"),
    }
    for field in OPTIONAL_PROVENANCE_FIELDS:
        value = metadata_value(metadata, path, root, field)
        if value is not None:
            entry[field] = value
    return entry


def main():
    parser = argparse.ArgumentParser(description="Prepare a Hey TARS dataset manifest.")
    parser.add_argument("--input-dir", required=True, help="Directory containing WAV files.")
    parser.add_argument(
        "--metadata-csv",
        help=(
            "Optional CSV with path,label,split,source_id,speaker_id,notes columns. "
            "Optional provenance columns recording_type,target_speaker,speaker_role,"
            "phrase_variant,session_id are preserved in the manifest."
        ),
    )
    parser.add_argument("--output", required=True, help="Output manifest JSON path.")
    parser.add_argument("--dataset-name", default="hey_tars", help="Dataset name.")
    parser.add_argument("--version", default="0.1.0", help="Dataset version.")
    parser.add_argument("--baseline-commit", default="348160a", help="Validated baseline commit.")
    args = parser.parse_args()

    input_dir = Path(args.input_dir).resolve()
    if not input_dir.is_dir():
        raise SystemExit(f"Input directory does not exist: {input_dir}")

    metadata = load_metadata(args.metadata_csv)
    wav_files = sorted(input_dir.rglob("*.wav"))
    if not wav_files:
        raise SystemExit(f"No WAV files found under {input_dir}")

    entries = []
    for path in wav_files:
        entries.append(build_entry(path, input_dir, metadata))

    hashes = {}
    for entry in entries:
        if entry["sha256"] in hashes:
            raise SystemExit(f"Duplicate audio hash: {entry['path']} duplicates {hashes[entry['sha256']]}")
        hashes[entry["sha256"]] = entry["path"]

    manifest = {
        "dataset_name": args.dataset_name,
        "version": args.version,
        "baseline_commit": args.baseline_commit,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "audio_requirements": {
            "format": "WAV",
            "encoding": "16-bit PCM",
            "sample_rate_hz": REQUIRED_SAMPLE_RATE,
            "channels": REQUIRED_CHANNELS,
        },
        "entry_count": len(entries),
        "entries": entries,
    }

    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    root_dir = os.path.relpath(input_dir, output_path.parent)
    manifest = {
        "root_dir": root_dir,
        **manifest,
    }
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2)
        handle.write("\n")

    checksum_path = output_path.with_suffix(".sha256")
    with open(checksum_path, "w", encoding="utf-8") as handle:
        for entry in entries:
            handle.write(f"{entry['sha256']}  {entry['path']}\n")

    print(f"Wrote manifest with {len(entries)} entries: {output_path}")
    print(f"Wrote checksums: {checksum_path}")


if __name__ == "__main__":
    main()
