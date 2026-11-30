#!/usr/bin/env python3
"""Mine eligible train-split hard negatives without leaking test or validation clips."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List


def mine_train_hard_negatives(
    fp_analysis: Dict[str, Any],
    manifest: Dict[str, Any],
) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Select eligible train-split hard negatives while strictly excluding validation and test splits."""
    trigger_rel_paths = set()
    triggering_speakers = set()

    for trigger in fp_analysis.get("top_triggers_overall", []):
        if trigger.get("relative_path"):
            trigger_rel_paths.add(str(trigger["relative_path"]).replace("\\", "/"))
        sid = str(trigger.get("source_id") or "")
        if sid.startswith("librispeech:"):
            triggering_speakers.add(sid.split(":", 1)[1])

    for info in fp_analysis.get("corpora", {}).values():
        for trigger in info.get("triggers", []):
            if trigger.get("relative_path"):
                trigger_rel_paths.add(str(trigger["relative_path"]).replace("\\", "/"))
            sid = str(trigger.get("source_id") or "")
            if sid.startswith("librispeech:"):
                triggering_speakers.add(sid.split(":", 1)[1])

    eligible_entries: List[Dict[str, Any]] = []
    seen_ids = set()
    excluded_validation = 0
    excluded_test = 0
    speaker_details: Dict[str, Dict[str, int]] = {}

    for entry in manifest.get("entries", []):
        rel_path = str(entry.get("path") or "").replace("\\", "/")
        sid = str(entry.get("source_id") or "")
        speaker = sid.split(":", 1)[1] if sid.startswith("librispeech:") else str(entry.get("speaker_id") or "")
        split = str(entry.get("split") or "")

        matched_clip = rel_path in trigger_rel_paths
        matched_speaker = bool(speaker and speaker in triggering_speakers)
        if not (matched_clip or matched_speaker):
            continue

        if split == "test":
            excluded_test += 1
            if speaker:
                speaker_details.setdefault(speaker, {"train": 0, "validation_excluded": 0, "test_excluded": 0})
                speaker_details[speaker]["test_excluded"] += 1
            continue
        if split == "validation":
            excluded_validation += 1
            if speaker:
                speaker_details.setdefault(speaker, {"train": 0, "validation_excluded": 0, "test_excluded": 0})
                speaker_details[speaker]["validation_excluded"] += 1
            continue
        if split != "train":
            continue

        key = entry.get("id") or rel_path
        if key in seen_ids:
            continue
        seen_ids.add(key)
        eligible_entries.append(entry)
        if speaker:
            speaker_details.setdefault(speaker, {"train": 0, "validation_excluded": 0, "test_excluded": 0})
            speaker_details[speaker]["train"] += 1

    audit = {
        "analysis_split": fp_analysis.get("split", "unknown"),
        "triggering_speakers": sorted(triggering_speakers),
        "trigger_relative_paths": len(trigger_rel_paths),
        "speaker_details": speaker_details,
        "total_eligible_clips": len(eligible_entries),
        "excluded_validation_clips": excluded_validation,
        "excluded_test_clips": excluded_test,
        "leakage_prevention": (
            "Only entries with split == 'train' are eligible. Both 'validation' and held-out 'test' splits are strictly excluded."
        ),
        "warning": (
            "No eligible train-split hard negatives matched; analysis likely ran on speaker-disjoint test/validation splits."
            if not eligible_entries
            else ""
        ),
    }
    return eligible_entries, audit


def main() -> None:
    parser = argparse.ArgumentParser(description="Mine train-only hard negatives from false-positive analysis.")
    parser.add_argument("--false-positive-analysis", required=True, help="Path to false_positive_analysis.json.")
    parser.add_argument("--librispeech-manifest", required=True, help="Path to librispeech_manifest.json.")
    parser.add_argument("--output", required=True, help="Output hard-negative manifest path.")
    parser.add_argument("--audit-output", required=True, help="Output audit JSON path.")
    args = parser.parse_args()

    fp_analysis = json.loads(Path(args.false_positive_analysis).read_text(encoding="utf-8"))
    manifest = json.loads(Path(args.librispeech_manifest).read_text(encoding="utf-8"))

    eligible_entries, audit = mine_train_hard_negatives(fp_analysis, manifest)
    hard_manifest = {
        "dataset_name": "librispeech_hard_negatives",
        "version": "1.1.0",
        "baseline_commit": manifest.get("baseline_commit", "3a23346"),
        "root_dir": manifest.get("root_dir", "."),
        "entries": eligible_entries,
    }
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(hard_manifest, indent=2) + "\n", encoding="utf-8")

    audit_path = Path(args.audit_output).resolve()
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps(audit, indent=2) + "\n", encoding="utf-8")

    print(f"Eligible hard-negative clips (train only): {len(eligible_entries)}")
    print(f"Excluded validation clips: {audit['excluded_validation_clips']}, excluded test clips: {audit['excluded_test_clips']}")
    if audit["warning"]:
        print(f"WARNING: {audit['warning']}")


if __name__ == "__main__":
    main()
