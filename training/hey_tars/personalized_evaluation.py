#!/usr/bin/env python3
"""Collect real score pairs, calibrate validation, and assess separate tests.

All outputs are personal offline experimental evidence. Nothing here enables
runtime activation, establishes background false activations/hour, or replaces
the production evidence gate. Reports should stay in an ignored local directory.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import json
from pathlib import Path
import time

import numpy as np

if __package__:
    from .offline_personalized_verification import enroll_s001, load_collection, select_inputs, unit_vector
    from .offline_speaker_encoder import OfflineSpeakerEncoder, model_lock
    from .offline_phrase_scorer import OfflinePhraseScorer, phrase_lock
    from .validate_hey_tars_dataset import sha256_file
else:
    from offline_personalized_verification import enroll_s001, load_collection, select_inputs, unit_vector
    from offline_speaker_encoder import OfflineSpeakerEncoder, model_lock
    from offline_phrase_scorer import OfflinePhraseScorer, phrase_lock
    from validate_hey_tars_dataset import sha256_file

SPEAKERS = {"s001", "s002", "s003"}
EVIDENCE_FIELDS = ("sha256", "source_id", "session_id", "speaker_id", "split")


def identity(entry):
    return {field: entry[field] for field in EVIDENCE_FIELDS}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def write_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, indent=2, allow_nan=False) + "\n"
    with path.open("x", encoding="utf-8") as handle:
        handle.write(text)


def collect_scores(training, evaluation, phrase_scorer, encoder, models, split="validation"):
    started_at = datetime.now(timezone.utc).isoformat()
    enrollment, heldout = select_inputs(training, evaluation, split)
    centroid = enroll_s001(enrollment, encoder)
    rows = []
    for entry in heldout:
        started = time.perf_counter()
        phrase = float(phrase_scorer(entry["audio_path"]))
        embedding = unit_vector(encoder(entry["audio_path"]))
        if not np.isfinite(phrase) or not 0 <= phrase <= 1 or embedding.shape != centroid.shape:
            raise ValueError("Invalid phrase score or mismatched speaker embedding.")
        rows.append({**identity(entry), "phrase_score": phrase,
                     "speaker_score": float(np.clip(np.dot(centroid, embedding), -1, 1)),
                     "processing_seconds": time.perf_counter() - started})
    for entry in enrollment + heldout:
        if sha256_file(entry["audio_path"]) != entry["sha256"]:
            raise ValueError("Audio changed during score collection.")
    completed_at = datetime.now(timezone.utc).isoformat()
    return {"report_type": "personalized_clip_scores_v1", "split": split,
            "started_at_utc": started_at, "completed_at_utc": completed_at,
            "created_at_utc": completed_at, "models": models,
            "enrollment": [identity(e) for e in enrollment],
            "training_evidence": [identity(e) for e in training], "scores": rows,
            "missing_household_speakers": sorted(SPEAKERS - {r["speaker_id"] for r in rows}),
            "phrase_model_inference_performed": True, "speaker_model_inference_performed": True,
            "threshold_selection_performed": False, "two_stage_evaluation_performed": False,
            "background_false_activations_per_hour": None, "runtime_enable_allowed": False,
            "activation_readiness_established": False}


def validate_scores(report, split):
    if report.get("report_type") != "personalized_clip_scores_v1" or report.get("split") != split:
        raise ValueError(f"Expected an independent {split} score report.")
    if report.get("phrase_model_inference_performed") is not True or report.get("speaker_model_inference_performed") is not True:
        raise ValueError("Both actual model score collections must be declared.")
    rows = report.get("scores", [])
    if not rows or not report.get("models") or not report.get("enrollment") or not report.get("training_evidence"):
        raise ValueError("Incomplete score/model/enrollment evidence.")
    for row in rows:
        if row.get("split") != split or any(not isinstance(row.get(k), str) or not row[k] for k in EVIDENCE_FIELDS):
            raise ValueError("Missing or mismatched score provenance.")
        for key, low, high in (("phrase_score", 0, 1), ("speaker_score", -1, 1)):
            value = row.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not np.isfinite(value) or not low <= value <= high:
                raise ValueError(f"Invalid {key}.")
    if len({row["sha256"] for row in rows}) != len(rows):
        raise ValueError("Duplicate scored audio.")
    for field in ("sha256", "source_id", "session_id"):
        if {r[field] for r in rows} & {r[field] for r in report["training_evidence"]}:
            raise ValueError(f"Training/evaluation leakage by {field}.")
    if any(e["split"] != "train" or e["speaker_id"] != "s001" for e in report["enrollment"]):
        raise ValueError("Enrollment must be s001 train only.")
    return rows


def coverage(rows, minimum):
    counts = Counter(row["speaker_id"] for row in rows)
    return {speaker: {"available": counts[speaker], "required": minimum}
            for speaker in sorted(SPEAKERS) if counts[speaker] < minimum}


def metrics(rows, phrase_threshold, speaker_threshold):
    result = {}
    for speaker in sorted({r["speaker_id"] for r in rows}):
        selected = [r for r in rows if r["speaker_id"] == speaker]
        passed = [r for r in selected if r["phrase_score"] >= phrase_threshold]
        activated = sum(r["speaker_score"] >= speaker_threshold for r in passed)
        result[speaker] = {"clips": len(selected), "phrase_passed": len(passed),
                           "phrase_recall": len(passed) / len(selected), "activated": activated,
                           "activation_rate": activated / len(selected),
                           "speaker_checks_required": len(passed)}
    return result


def calibrate(report, *, minimum=20, phrase_grid=(.1, .25, .5, .75, .9),
              speaker_grid=(.25, .3, .35, .4, .45, .5, .55, .6, .65, .7, .75, .8, .85, .9, .95)):
    rows = validate_scores(report, "validation")
    if minimum < 1:
        raise ValueError("Minimum count must be positive.")
    result = {"report_type": "personalized_validation_calibration_v1", "split": "validation",
              "activation_readiness_established": False, "runtime_enable_allowed": False,
              "production_evidence": False, "minimum_clips_per_speaker": minimum,
              "targets": {"min_phrase_recall_each_household_speaker": .95,
                          "min_target_activation_rate": .95, "max_non_target_activations": 0},
              "grid": {"phrase": list(phrase_grid), "speaker": list(speaker_grid)}}
    missing = coverage(rows, minimum)
    if missing:
        return {**result, "status": "needs_validation_recordings", "missing_coverage": missing,
                "threshold_selection_performed": False}
    for values, low in ((phrase_grid, 0), (speaker_grid, -1)):
        if not values or any(not np.isfinite(v) or not low <= v <= 1 for v in values):
            raise ValueError("Invalid threshold search grid.")
    candidates = []
    for phrase in phrase_grid:
        for speaker in speaker_grid:
            measured = metrics(rows, phrase, speaker)
            rejected_target = measured["s001"]["activation_rate"] < .95
            nontarget_activations = sum(v["activated"] for k, v in measured.items() if k != "s001")
            if (not rejected_target and not nontarget_activations
                    and all(measured[s]["phrase_recall"] >= .95 for s in SPEAKERS)):
                candidates.append((phrase, speaker, measured))
    if not candidates:
        return {**result, "status": "no_candidate_meets_validation_targets", "threshold_selection_performed": True}
    phrase, speaker, measured = max(candidates, key=lambda c: (c[2]["s001"]["activation_rate"], c[1], -c[0]))
    return {**result, "status": "frozen_for_independent_test_only", "threshold_selection_performed": True,
            "phrase_threshold": phrase, "speaker_threshold": speaker, "validation_metrics": measured,
            "models": report["models"], "enrollment_fingerprint": fingerprint(report["enrollment"]),
            "training_fingerprint": fingerprint(report["training_evidence"]),
            "calibration_score_fingerprint": fingerprint(report),
            "reserved_evidence": report["training_evidence"] + [identity(row) for row in rows]}


def evaluate_test(report, frozen):
    rows = validate_scores(report, "test")
    if frozen.get("status") != "frozen_for_independent_test_only":
        raise ValueError("A completed validation calibration is required.")
    if (report["models"] != frozen["models"] or fingerprint(report["enrollment"]) != frozen["enrollment_fingerprint"]
            or fingerprint(report["training_evidence"]) != frozen["training_fingerprint"]):
        raise ValueError("Model or enrollment/training identity changed after calibration.")
    if coverage(rows, frozen["minimum_clips_per_speaker"]):
        raise ValueError("Separate household test coverage is incomplete.")
    for field in ("sha256", "source_id", "session_id"):
        if {r[field] for r in rows} & {r[field] for r in frozen["reserved_evidence"]}:
            raise ValueError(f"Calibration/test leakage by {field}.")
    phrase, speaker = frozen["phrase_threshold"], frozen["speaker_threshold"]
    if not np.isfinite(phrase) or not 0 <= phrase <= 1 or not np.isfinite(speaker) or not -1 <= speaker <= 1:
        raise ValueError("Invalid frozen thresholds.")
    return {"report_type": "personalized_independent_test_v1", "split": "test",
            "threshold_selection_performed": False, "two_stage_evaluation_performed": True,
            "phrase_threshold": phrase, "speaker_threshold": speaker,
            "per_speaker": metrics(rows, phrase, speaker), "frozen_config_fingerprint": fingerprint(frozen),
            "background_false_activations_per_hour": None, "runtime_enable_allowed": False,
            "activation_readiness_established": False,
            "limitations": "Clip-level household results only; no background-hour or real-microphone acceptance evidence."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    score = commands.add_parser("score", help="Collect phrase and speaker scores without choosing thresholds.")
    score.add_argument("--training-manifest", required=True)
    score.add_argument("--evaluation-manifest", required=True, action="append")
    score.add_argument("--split", choices=["validation", "test"], default="validation")
    score.add_argument("--phrase-model", required=True)
    score.add_argument("--speaker-model-dir", required=True)
    calibration = commands.add_parser("calibrate", help="Requires at least 20 validation clips for each household speaker.")
    calibration.add_argument("--scores", required=True, type=Path)
    test = commands.add_parser("test", help="Apply frozen validation thresholds to independent test scores.")
    test.add_argument("--scores", required=True, type=Path)
    test.add_argument("--frozen-config", required=True, type=Path)
    for command in (score, calibration, test):
        command.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output exists; previous evidence must be preserved.")
    if args.command == "score":
        manifest_paths = [args.training_manifest] + args.evaluation_manifest
        manifest_hashes = {path: sha256_file(path) for path in manifest_paths}
        training = load_collection(args.training_manifest)
        evaluation = [row for path in args.evaluation_manifest for row in load_collection(path)]
        select_inputs(training, evaluation, args.split)
        import torch
        torch.set_num_threads(2)
        encoder = OfflineSpeakerEncoder(args.speaker_model_dir)
        scorer = OfflinePhraseScorer(args.phrase_model)
        result = collect_scores(training, evaluation, scorer, encoder,
                                {"phrase": phrase_lock(), "speaker": model_lock()}, args.split)
        if any(sha256_file(path) != manifest_hashes[path] for path in manifest_paths):
            raise ValueError("Input manifest changed while scoring; no report was written.")
        result["input_manifests"] = [{"sha256": manifest_hashes[path], "path": str(Path(path).resolve())}
                                     for path in manifest_paths]
        result["scoring_source_sha256"] = sha256_file(__file__)
        result["runtime_versions"] = {name: importlib.metadata.version(name) for name in ("torch", "speechbrain", "openwakeword", "onnxruntime", "numpy")}
    else:
        report = json.loads(args.scores.read_text(encoding="utf-8"))
        result = calibrate(report) if args.command == "calibrate" else evaluate_test(report, json.loads(args.frozen_config.read_text(encoding="utf-8")))
    write_new(args.output, result)
    print(json.dumps({k: v for k, v in result.items() if k not in {"scores", "reserved_evidence", "models", "training_evidence", "enrollment"}}, indent=2))
    print(f"Private local report: {args.output}")


if __name__ == "__main__":
    main()
