#!/usr/bin/env python3
"""Offline two-stage evaluation primitives and a model-free input audit.

Encoder and phrase scorer are supplied by a future reviewed model adapter.
Importing or running this module never loads a model or opens a microphone.
"""

import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

if __package__:
    from .validate_personalized_activation_dataset import parse_bool, validate_personalized_manifest
else:
    from validate_personalized_activation_dataset import parse_bool, validate_personalized_manifest


def load_collection(manifest_path):
    path = Path(manifest_path).resolve()
    errors = validate_personalized_manifest(path, "s001", require_complete_splits=False)
    if errors:
        raise ValueError("Invalid collection: " + "; ".join(errors))
    manifest = json.loads(path.read_text(encoding="utf-8"))
    root = (path.parent / manifest.get("root_dir", ".")).resolve()
    records = []
    for entry in manifest["entries"]:
        for field in ("source_id", "session_id", "sha256", "speaker_id"):
            if not entry.get(field):
                raise ValueError(f"Missing {field} for {entry.get('path')}")
        records.append({**entry, "audio_path": root / entry["path"]})
    return records


def select_inputs(training, evaluation, split="validation"):
    if split not in {"validation", "test"}:
        raise ValueError("Evaluation must use validation or test, never train.")
    enrolled = [e for e in training if e["split"] == "train" and e["speaker_id"] == "s001"
                and e["speaker_role"] == "target" and parse_bool(e["target_speaker"]) is True]
    heldout = [e for e in evaluation if e["split"] == split]
    if not enrolled or not heldout:
        raise ValueError("Need s001 train enrollment and matching held-out evaluation clips.")
    # Compare all training records, including non-target data, against the held-out
    # evidence. Relabeling a training clip must not make it eligible for evaluation.
    for field in ("sha256", "source_id", "session_id"):
        overlap = {e[field] for e in training} & {e[field] for e in heldout}
        if overlap:
            raise ValueError(f"Training/evaluation leakage by {field}: {sorted(overlap)}")
    for field in ("sha256", "audio_path"):
        if len({str(e[field]) for e in heldout}) != len(heldout):
            raise ValueError(f"Duplicate evaluation records by {field}")
    return enrolled, heldout


def audit_inputs(training, evaluation, split="validation"):
    enrollment, heldout = select_inputs(training, evaluation, split)
    counts = Counter(e["speaker_id"] for e in heldout)
    missing = sorted({"s001", "s002", "s003"} - set(counts))
    return {
        "report_type": "input_audit_only",
        "split": split,
        "enrollment_speaker": "s001",
        "enrollment_train_clips": len(enrollment),
        "heldout_clips_by_speaker": dict(sorted(counts.items())),
        "missing_household_speakers": missing,
        "household_evaluation_coverage_complete": not missing,
        "model_inference_performed": False,
        "activation_readiness_established": False,
    }


def unit_vector(value):
    vector = np.asarray(value, dtype=np.float64)
    if vector.ndim != 1 or vector.size == 0 or not np.isfinite(vector).all():
        raise ValueError("Encoder must return a finite, nonempty one-dimensional embedding.")
    length = float(np.linalg.norm(vector))
    if not np.isfinite(length) or length <= 0:
        raise ValueError("Embedding has zero or invalid length.")
    return vector / length


def enroll_s001(records, encoder):
    if not records or any(e["split"] != "train" or e["speaker_id"] != "s001"
                          or e["speaker_role"] != "target"
                          or parse_bool(e["target_speaker"]) is not True for e in records):
        raise ValueError("Enrollment must contain only s001 target training clips.")
    vectors = [unit_vector(encoder(e["audio_path"])) for e in records]
    if len({v.size for v in vectors}) != 1:
        raise ValueError("Inconsistent encoder embedding dimensions.")
    return unit_vector(np.mean(vectors, axis=0))


def two_stage_decision(path, centroid, phrase_scorer, encoder, phrase_threshold, speaker_threshold):
    if not np.isfinite(phrase_threshold) or not 0 <= phrase_threshold <= 1:
        raise ValueError("Phrase threshold must be finite and between zero and one.")
    if not np.isfinite(speaker_threshold) or not -1 <= speaker_threshold <= 1:
        raise ValueError("Speaker cosine threshold must be finite and between minus one and one.")
    phrase_score = float(phrase_scorer(path))
    if not np.isfinite(phrase_score) or not 0 <= phrase_score <= 1:
        raise ValueError("Invalid phrase score.")
    if phrase_score < phrase_threshold:
        return {"phrase_score": phrase_score, "speaker_score": None, "activate": False}
    reference = unit_vector(centroid)
    embedding = unit_vector(encoder(path))
    if reference.shape != embedding.shape:
        raise ValueError("Reference and encoder embedding dimensions differ.")
    similarity = float(np.clip(np.dot(reference, embedding), -1, 1))
    return {"phrase_score": phrase_score, "speaker_score": similarity,
            "activate": similarity >= speaker_threshold}


def main():
    parser = argparse.ArgumentParser(description="Audit offline personalized-verification input separation. No model inference.")
    parser.add_argument("--training-manifest", required=True)
    parser.add_argument("--evaluation-manifest", required=True)
    parser.add_argument("--split", choices=["validation", "test"], default="validation")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = audit_inputs(load_collection(args.training_manifest), load_collection(args.evaluation_manifest), args.split)
    output = json.dumps(report, indent=2) + "\n"
    print(output, end="")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Preserve existing reports. Use a new filename to take a new snapshot.
        with args.output.open("x", encoding="utf-8") as handle:
            handle.write(output)


if __name__ == "__main__":
    main()
