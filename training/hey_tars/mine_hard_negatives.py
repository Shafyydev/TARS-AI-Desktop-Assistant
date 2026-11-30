#!/usr/bin/env python3
"""Mine hard-negative (training/validation) clips from false-triggering speakers.

Prevents data leakage: only train/validation split entries are eligible.
Held-out test entries are never included.
"""

import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Mine hard negatives from triggering speakers.")
    parser.add_argument("--false-positive-analysis", required=True, help="Path to false_positive_analysis.json.")
    parser.add_argument("--librispeech-manifest", required=True, help="Path to librispeech_manifest.json.")
    parser.add_argument("--output", required=True, help="Output hard-negative manifest path.")
    parser.add_argument("--audit-output", required=True, help="Output speaker-overlap audit JSON path.")
    args = parser.parse_args()

    with open(args.false_positive_analysis, "r", encoding="utf-8") as handle:
        fp_analysis = json.load(handle)

    with open(args.librispeech_manifest, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    # Identify triggering speakers from the false-positive analysis.
    triggering_speakers = set()
    for trigger in fp_analysis.get("top_triggers_overall", []):
        source_id = trigger.get("source_id", "")
        if source_id.startswith("librispeech:"):
            speaker = source_id.split(":", 1)[1]
            triggering_speakers.add(speaker)

    # Also collect from corpus triggers.
    for corpus, info in fp_analysis.get("corpora", {}).items():
        for trigger in info.get("triggers", []):
            source_id = trigger.get("source_id", "")
            if source_id.startswith("librispeech:"):
                triggering_speakers.add(source_id.split(":", 1)[1])

    # Build hard-negative set: train/validation entries from triggering speakers only.
    eligible_entries = []
    audit = {
        "triggering_speakers": sorted(triggering_speakers),
        "speaker_details": {},
        "total_eligible_clips": 0,
        "excluded_test_clips": 0,
        "leakage_prevention": "Only entries with split in {train, validation} from triggering speakers are included. Test-split entries are excluded.",
    }

    for entry in manifest.get("entries", []):
        source_id = entry.get("source_id", "")
        if not source_id.startswith("librispeech:"):
            continue
        speaker = source_id.split(":", 1)[1]
        if speaker not in triggering_speakers:
            continue
        split = entry.get("split", "")
        if split not in {"train", "validation"}:
            if split == "test":
                audit["excluded_test_clips"] += 1
            continue
        eligible_entries.append(entry)
        audit["speaker_details"].setdefault(speaker, {"train": 0, "validation": 0, "test_excluded": 0})
        audit["speaker_details"][speaker][split if split in {"train", "validation"} else "train"] += 1

    # Count excluded test clips per speaker.
    for entry in manifest.get("entries", []):
        source_id = entry.get("source_id", "")
        if not source_id.startswith("librispeech:"):
            continue
        speaker = source_id.split(":", 1)[1]
        if speaker not in triggering_speakers:
            continue
        if entry.get("split") == "test":
            audit["speaker_details"].setdefault(speaker, {"train": 0, "validation": 0, "test_excluded": 0})
            audit["speaker_details"][speaker]["test_excluded"] += 1

    audit["total_eligible_clips"] = len(eligible_entries)

    # Write hard-negative manifest (subset of original manifest format).
    hard_manifest = {
        "dataset_name": "librispeech_hard_negatives",
        "version": "1.0.0",
        "baseline_commit": "0",
        "root_dir": manifest.get("root_dir", "."),
        "entries": eligible_entries,
    }
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as handle:
        json.dump(hard_manifest, handle, indent=2)
        handle.write("\n")

    audit_path = Path(args.audit_output).resolve()
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    with open(audit_path, "w", encoding="utf-8") as handle:
        json.dump(audit, handle, indent=2)
        handle.write("\n")

    print(f"Triggering speakers: {sorted(triggering_speakers)}")
    print(f"Eligible hard-negative clips (train/val only): {len(eligible_entries)}")
    print(f"Excluded test clips: {audit['excluded_test_clips']}")
    print(f"Hard-negative manifest: {output_path}")
    print(f"Speaker audit: {audit_path}")


if __name__ == "__main__":
    main()
