#!/usr/bin/env python3
"""Audit the combined positive and negative datasets for experimental training."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path


def load_manifest(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def main():
    parser = argparse.ArgumentParser(description="Audit experimental training datasets.")
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()

    positive_path = Path(args.positive_manifest).resolve()
    positive = load_manifest(positive_path)
    positive_entries = positive.get("entries", [])

    errors = []
    positive_sources = defaultdict(set)
    positive_variants = Counter()
    positive_licenses = Counter()

    if not positive_entries:
        errors.append("positive manifest has no entries")
    for index, entry in enumerate(positive_entries):
        prefix = f"positive entry {index}"
        if entry.get("label") != "positive":
            errors.append(f"{prefix}: expected label 'positive'")
        if not entry.get("source_id"):
            errors.append(f"{prefix}: missing source_id")
        if not entry.get("license"):
            errors.append(f"{prefix}: missing license")
        split = entry.get("split")
        if split not in {"train", "validation", "test"}:
            errors.append(f"{prefix}: invalid split {split!r}")
        positive_sources[entry.get("source_id")].add(split)
        path = entry.get("path", "")
        if path.startswith("piper_clean/"):
            positive_variants["clean"] += 1
        elif path.startswith("piper_augmented/"):
            positive_variants["augmented"] += 1
        else:
            positive_variants["other"] += 1
        positive_licenses[entry.get("license", "MISSING")] += 1

    for source_id, splits in positive_sources.items():
        if len(splits) > 1:
            errors.append(f"positive source {source_id!r} appears in splits {sorted(splits)}")

    negative_summary = {}
    for negative_path_arg in args.negative_manifest:
        negative_path = Path(negative_path_arg).resolve()
        manifest = load_manifest(negative_path)
        entries = manifest.get("entries", [])
        sources = defaultdict(set)
        licenses = Counter()
        split_counts = {split: 0 for split in ("train", "validation", "test")}
        duration = 0.0
        for index, entry in enumerate(entries):
            prefix = f"{negative_path.name} entry {index}"
            if entry.get("label") != "negative":
                errors.append(f"{prefix}: expected label 'negative'")
            if not entry.get("license"):
                errors.append(f"{prefix}: missing license")
            split = entry.get("split")
            if split not in split_counts:
                errors.append(f"{prefix}: invalid split {split!r}")
            else:
                split_counts[split] += 1
                duration += float(entry.get("duration_seconds", 0.0))
            sources[entry.get("source_id")].add(split)
            licenses[entry.get("license", "MISSING")] += 1
            audio_root = (negative_path.parent / Path(manifest.get("root_dir", "."))).resolve()
            audio_path = (audio_root / Path(entry.get("path", ""))).resolve()
            if not audio_path.is_file():
                errors.append(f"{prefix}: missing audio file {audio_path}")
            else:
                # Basic format check without loading full audio.
                import wave

                with wave.open(str(audio_path), "rb") as handle:
                    if handle.getframerate() != 16000 or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
                        errors.append(f"{prefix}: unexpected WAV format")
        for source_id, splits in sources.items():
            if len(splits) > 1:
                errors.append(f"{negative_path.name}: source {source_id!r} appears in splits {sorted(splits)}")
        negative_summary[negative_path.name] = {
            "entries": len(entries),
            "duration_seconds": round(duration, 6),
            "split_counts": split_counts,
            "licenses": dict(licenses),
        }

    report = {
        "positive_manifest": str(positive_path),
        "positive_entries": len(positive_entries),
        "positive_variants": dict(positive_variants),
        "positive_sources": len(positive_sources),
        "positive_sources_across_splits": sum(1 for splits in positive_sources.values() if len(splits) > 1),
        "positive_licenses": dict(positive_licenses),
        "negative_manifests": negative_summary,
        "errors": errors,
        "audit_passed": not errors,
    }

    output_json = Path(args.output_json).resolve()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    output_markdown = Path(args.output_markdown).resolve()
    output_markdown.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Experimental Training Dataset Audit",
        "",
        f"Positive manifest: `{positive_path}`",
        f"Positive entries: {len(positive_entries)}",
        f"Positive variants: {dict(positive_variants)}",
        f"Positive sources: {len(positive_sources)}",
        f"Positive sources across splits: {report['positive_sources_across_splits']}",
        "",
        "## Negative Manifests",
        "",
        "| Manifest | Entries | Duration (s) | Train | Validation | Test |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, summary in negative_summary.items():
        counts = summary["split_counts"]
        lines.append(
            f"| {name} | {summary['entries']} | {summary['duration_seconds']:.2f} | "
            f"{counts['train']} | {counts['validation']} | {counts['test']} |"
        )
    lines.extend(["", "## Licenses", "", "Positive:"])
    for name, count in sorted(positive_licenses.items()):
        lines.append(f"- {name}: {count}")
    for name, summary in negative_summary.items():
        lines.append(f"{name}:")
        for license_name, count in sorted(summary["licenses"].items()):
            lines.append(f"- {license_name}: {count}")
    lines.extend(["", "## Result", "", f"Validation result: {'passed' if not errors else 'failed'}"])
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
