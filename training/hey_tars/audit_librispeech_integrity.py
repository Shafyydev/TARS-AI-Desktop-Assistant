#!/usr/bin/env python3
"""Audit LibriSpeech test-clean provenance and split integrity."""

import argparse
import hashlib
import json
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description="Audit LibriSpeech test-clean integrity.")
    parser.add_argument("--archive", required=True)
    parser.add_argument("--extracted-dir", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()

    archive_path = Path(args.archive).resolve()
    extracted_dir = Path(args.extracted_dir).resolve()
    manifest_path = Path(args.manifest).resolve()

    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    entries = manifest.get("entries", [])

    original_flacs = sorted((extracted_dir / "LibriSpeech" / "test-clean").rglob("*.flac"))
    original_trans = sorted((extracted_dir / "LibriSpeech" / "test-clean").rglob("*.trans.txt"))
    original_speakers = sorted({path.relative_to(extracted_dir / "LibriSpeech" / "test-clean").parts[0] for path in original_flacs})

    errors = []
    archive_hash = sha256_file(archive_path)
    if archive_hash.upper() != "39FDE525E59672DC6D1551919B1478F724438A95AA55F874B576BE21967E6C23":
        errors.append(f"archive SHA-256 mismatch: {archive_hash}")

    if len(entries) != len(original_flacs):
        errors.append(f"manifest has {len(entries)} entries but archive has {len(original_flacs)} FLAC files")
    if len(original_trans) == 0:
        errors.append("no transcription files found in extracted archive")

    root_dir = Path(manifest.get("root_dir", "."))
    audio_root = (manifest_path.parent / root_dir).resolve()
    split_by_speaker = defaultdict(set)
    hash_to_splits = defaultdict(set)
    source_to_splits = defaultdict(set)

    for index, entry in enumerate(entries):
        prefix = f"entry {index}"
        audio_path = (audio_root / Path(entry.get("path", ""))).resolve()
        if not audio_path.is_file():
            errors.append(f"{prefix}: missing audio file")
            continue
        try:
            with wave.open(str(audio_path), "rb") as handle:
                if handle.getframerate() != 16000:
                    errors.append(f"{prefix}: expected 16000 Hz")
                if handle.getnchannels() != 1:
                    errors.append(f"{prefix}: expected mono audio")
                if handle.getsampwidth() != 2:
                    errors.append(f"{prefix}: expected 16-bit PCM")
                duration = handle.getnframes() / handle.getframerate()
                if abs(duration - float(entry.get("duration_seconds", 0.0))) > 0.001:
                    errors.append(f"{prefix}: duration mismatch")
        except (OSError, wave.Error) as exc:
            errors.append(f"{prefix}: invalid WAV ({exc})")
            continue

        actual_hash = sha256_file(audio_path)
        if actual_hash != entry.get("sha256"):
            errors.append(f"{prefix}: SHA-256 mismatch")

        split_by_speaker[entry.get("speaker_id")].add(entry.get("split"))
        hash_to_splits[entry.get("sha256")].add(entry.get("split"))
        source_to_splits[entry.get("source_id")].add(entry.get("split"))

    for speaker, splits in split_by_speaker.items():
        if len(splits) > 1:
            errors.append(f"speaker {speaker!r} appears in splits {sorted(splits)}")
    for audio_hash, splits in hash_to_splits.items():
        if len(splits) > 1:
            errors.append(f"audio hash {audio_hash} appears in splits {sorted(splits)}")
    for source_id, splits in source_to_splits.items():
        if len(splits) > 1:
            errors.append(f"source_id {source_id!r} appears in splits {sorted(splits)}")

    manifest_speakers = sorted({entry.get("speaker_id") for entry in entries})
    if manifest_speakers != original_speakers:
        errors.append("manifest speaker set does not match original archive speaker set")

    report = {
        "archive": str(archive_path),
        "archive_sha256": archive_hash,
        "extracted_dir": str(extracted_dir),
        "original_flac_count": len(original_flacs),
        "original_transcript_count": len(original_trans),
        "original_speaker_count": len(original_speakers),
        "manifest_entries": len(entries),
        "manifest_speakers": len(manifest_speakers),
        "split_counts": {
            split: sum(1 for entry in entries if entry.get("split") == split)
            for split in ("train", "validation", "test")
        },
        "split_duration_seconds": {
            split: round(sum(entry.get("duration_seconds", 0.0) for entry in entries if entry.get("split") == split), 6)
            for split in ("train", "validation", "test")
        },
        "speakers_across_splits": sum(1 for splits in split_by_speaker.values() if len(splits) > 1),
        "duplicate_hashes_across_splits": sum(1 for splits in hash_to_splits.values() if len(splits) > 1),
        "source_ids_across_splits": sum(1 for splits in source_to_splits.values() if len(splits) > 1),
        "errors": errors,
        "validation_passed": not errors,
    }

    output_json = Path(args.output_json).resolve()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    output_markdown = Path(args.output_markdown).resolve()
    output_markdown.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# LibriSpeech Test-Clean Integrity Audit",
        "",
        f"Archive: `{archive_path}`",
        f"Archive SHA-256: `{archive_hash}`",
        f"Extracted directory: `{extracted_dir}`",
        "",
        "## Source Counts",
        "",
        f"- Original FLAC files: {len(original_flacs)}",
        f"- Original transcript files: {len(original_trans)}",
        f"- Original speakers: {len(original_speakers)}",
        f"- Manifest entries: {len(entries)}",
        f"- Manifest speakers: {len(manifest_speakers)}",
        "",
        "## Split Counts",
        "",
        "| Split | Clips | Duration (s) |",
        "| --- | ---: | ---: |",
    ]
    for split in ("train", "validation", "test"):
        lines.append(f"| {split} | {report['split_counts'][split]} | {report['split_duration_seconds'][split]:.2f} |")
    lines.extend([
        "",
        "## Integrity",
        "",
        f"- Speakers appearing in multiple splits: {report['speakers_across_splits']}",
        f"- Duplicate audio hashes across splits: {report['duplicate_hashes_across_splits']}",
        f"- Source IDs across splits: {report['source_ids_across_splits']}",
        f"- Validation result: {'passed' if not errors else 'failed'}",
    ])
    if errors:
        lines.extend(["", "## Errors", ""])
        for error in errors:
            lines.append(f"- {error}")
    with open(output_markdown, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(f"LibriSpeech audit complete. Errors: {len(errors)}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
