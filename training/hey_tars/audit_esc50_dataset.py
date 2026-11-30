#!/usr/bin/env python3
"""Audit the ESC-50 environmental negative dataset."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from pathlib import Path

VALID_SPLITS = {"train", "validation", "test"}


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def category_from_notes(notes):
    if not notes:
        return "unknown"
    for part in notes.split(";"):
        part = part.strip()
        if part.startswith("category="):
            return part.split("=", 1)[1].strip()
    return "unknown"


def main():
    parser = argparse.ArgumentParser(description="Audit the ESC-50 negative dataset.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    root_dir = Path(manifest.get("root_dir", "."))
    audio_root = (manifest_path.parent / root_dir).resolve()
    entries = manifest.get("entries", [])
    errors = []
    if not entries:
        errors.append("manifest has no entries")

    hash_to_splits = defaultdict(set)
    source_to_splits = defaultdict(set)
    split_stats = {split: {"clips": 0, "duration_seconds": 0.0} for split in VALID_SPLITS}
    category_stats = defaultdict(lambda: {split: {"clips": 0, "duration_seconds": 0.0} for split in VALID_SPLITS})

    for index, entry in enumerate(entries):
        prefix = f"entry {index}"
        for field in ("id", "path", "label", "split", "source_id", "duration_seconds", "sha256"):
            if field not in entry:
                errors.append(f"{prefix}: missing {field}")
        if entry.get("label") != "negative":
            errors.append(f"{prefix}: ESC-50 is negative-only, got {entry.get('label')!r}")
        if entry.get("split") not in VALID_SPLITS:
            errors.append(f"{prefix}: invalid split {entry.get('split')!r}")

        audio_path = (audio_root / Path(entry.get("path", ""))).resolve()
        try:
            audio_path.relative_to(audio_root)
        except ValueError:
            errors.append(f"{prefix}: path escapes manifest directory")
            continue
        if not audio_path.is_file():
            errors.append(f"{prefix}: missing audio file")
            continue

        actual_hash = sha256_file(audio_path)
        if actual_hash != entry.get("sha256"):
            errors.append(f"{prefix}: SHA-256 mismatch")

        split = entry.get("split")
        category = category_from_notes(entry.get("notes"))
        if split in VALID_SPLITS:
            split_stats[split]["clips"] += 1
            split_stats[split]["duration_seconds"] += float(entry.get("duration_seconds", 0.0))
            category_stats[category][split]["clips"] += 1
            category_stats[category][split]["duration_seconds"] += float(entry.get("duration_seconds", 0.0))

        hash_to_splits[entry.get("sha256")].add(split)
        source_to_splits[entry.get("source_id")].add(split)

    for audio_hash, splits in hash_to_splits.items():
        if len(splits) > 1:
            errors.append(f"audio hash {audio_hash} appears in splits {sorted(splits)}")
    for source_id, splits in source_to_splits.items():
        if len(splits) > 1:
            errors.append(f"source_id {source_id!r} appears in splits {sorted(splits)}")

    total_clips = sum(item["clips"] for item in split_stats.values())
    total_duration = sum(item["duration_seconds"] for item in split_stats.values())

    report = {
        "manifest": str(manifest_path),
        "baseline_commit": manifest.get("baseline_commit"),
        "dataset_name": manifest.get("dataset_name"),
        "version": manifest.get("version"),
        "license": "CC BY-NC 3.0",
        "total_clips": total_clips,
        "total_duration_seconds": total_duration,
        "total_duration_hours": total_duration / 3600.0,
        "split_stats": split_stats,
        "category_count": len(category_stats),
        "category_stats": {name: category_stats[name] for name in sorted(category_stats)},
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
        "# ESC-50 Dataset Audit",
        "",
        f"Manifest: `{manifest_path}`",
        f"Baseline commit: `{manifest.get('baseline_commit')}`",
        f"License: CC BY-NC 3.0",
        "",
        "## Split Statistics",
        "",
        "| Split | Clips | Duration (s) |",
        "| --- | ---: | ---: |",
    ]
    for split in ("train", "validation", "test"):
        lines.append(f"| {split} | {split_stats[split]['clips']} | {split_stats[split]['duration_seconds']:.1f} |")
    lines.extend([
        f"| total | {total_clips} | {total_duration:.1f} |",
        "",
        "## Category Statistics",
        "",
        "| Category | Train clips | Validation clips | Test clips | Total duration (s) |",
        "| --- | ---: | ---: | ---: | ---: |",
    ])
    for category in sorted(category_stats):
        stats = category_stats[category]
        total = sum(item["clips"] for item in stats.values()) * 5.0
        lines.append(
            f"| {category} | {stats['train']['clips']} | {stats['validation']['clips']} | "
            f"{stats['test']['clips']} | {total:.1f} |"
        )
    lines.extend([
        "",
        "## Integrity",
        "",
        f"- Audio files checked: {total_clips}",
        f"- Duplicate hashes across splits: {sum(1 for s in hash_to_splits.values() if len(s) > 1)}",
        f"- Source IDs across splits: {sum(1 for s in source_to_splits.values() if len(s) > 1)}",
        f"- Validation result: {'passed' if not errors else 'failed'}",
    ])
    if errors:
        lines.extend(["", "## Errors", ""])
        for error in errors:
            lines.append(f"- {error}")
    with open(output_markdown, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(f"Audit complete. Errors: {len(errors)}")
    if errors:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
