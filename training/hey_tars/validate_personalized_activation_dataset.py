#!/usr/bin/env python3
"""Validate a dataset contract for offline two-stage personalized activation.

This checks provenance and split isolation only; it does not train or evaluate
a model and is not activation-readiness evidence.
"""

import argparse
import json
from pathlib import Path

if __package__:
    from .validate_hey_tars_dataset import validate_manifest
else:
    from validate_hey_tars_dataset import validate_manifest


TRUE_VALUES = {"true", "1", "yes"}
FALSE_VALUES = {"false", "0", "no"}
VALID_ROLES = {"target", "non_target_same_phrase"}
VALID_SPLITS = {"train", "validation", "test"}


def parse_bool(value):
    if isinstance(value, bool):
        return value
    normalized = str(value or "").strip().lower()
    if normalized in TRUE_VALUES:
        return True
    if normalized in FALSE_VALUES:
        return False
    return None


def validate_personalized_manifest(manifest_path, target_speaker, require_complete_splits=True):
    path = Path(manifest_path).resolve()
    manifest = json.loads(path.read_text(encoding="utf-8"))
    entries = manifest.get("entries", [])
    if not isinstance(entries, list) or not entries:
        return ["entries must be a non-empty list"]
    errors, _ = validate_manifest(
        path, min_test_positives=0, min_test_negatives=0,
        require_license=True,
    )
    errors = list(errors)
    role_splits = {role: set() for role in VALID_ROLES}
    session_splits = {}

    for index, entry in enumerate(entries):
        prefix = f"entry {index}"
        if entry.get("label") != "positive":
            errors.append(f"{prefix}: personalized wake-phrase entries must retain label 'positive'")
            continue
        role = str(entry.get("speaker_role") or "").strip()
        if role not in VALID_ROLES:
            errors.append(f"{prefix}: invalid speaker_role {role!r}")
            continue
        target_flag = parse_bool(entry.get("target_speaker"))
        if target_flag is None:
            errors.append(f"{prefix}: target_speaker must be true or false")
        if not str(entry.get("phrase_variant") or "").strip():
            errors.append(f"{prefix}: missing phrase_variant")
        session_id = str(entry.get("session_id") or "").strip()
        if not session_id:
            errors.append(f"{prefix}: missing session_id")
        else:
            session_splits.setdefault(session_id, set()).add(entry.get("split"))

        speaker_id = str(entry.get("speaker_id") or "").strip()
        if not speaker_id:
            errors.append(f"{prefix}: missing speaker_id")
        if role == "target":
            if speaker_id != target_speaker or target_flag is not True:
                errors.append(f"{prefix}: target role must be {target_speaker!r} with target_speaker=true")
        elif speaker_id == target_speaker or target_flag is not False:
            errors.append(f"{prefix}: non-target same-phrase role must not be {target_speaker!r} and must set target_speaker=false")
        role_splits[role].add(entry.get("split"))

    for session_id, splits in session_splits.items():
        if len(splits) > 1:
            errors.append(f"session_id {session_id!r} appears in multiple splits: {sorted(splits)}")
    if require_complete_splits:
        for role, splits in role_splits.items():
            missing = VALID_SPLITS - splits
            if missing:
                errors.append(f"{role}: missing required split coverage: {sorted(missing)}")
    return errors


def main():
    parser = argparse.ArgumentParser(description="Validate personalized Hey TARS activation dataset provenance.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--target-speaker", required=True, help="Pseudonymous target speaker ID, for example s001.")
    parser.add_argument("--allow-incomplete-splits", action="store_true", help="Permit an in-progress collection.")
    args = parser.parse_args()
    errors = validate_personalized_manifest(args.manifest, args.target_speaker, not args.allow_incomplete_splits)
    if errors:
        print("Personalized activation dataset validation errors:")
        for error in errors:
            print(f"  - {error}")
        raise SystemExit(1)
    print("Personalized activation dataset validation passed (provenance only; not activation readiness).")


if __name__ == "__main__":
    main()
