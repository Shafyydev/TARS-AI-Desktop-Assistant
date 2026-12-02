#!/usr/bin/env python3
"""Measure held-out validation speaker similarities, never activation readiness.

Does not select thresholds, use test clips, run a phrase model, or change runtime.
Local reports may contain private voice-derived scores; keep them out of Git.
"""
import argparse
from datetime import datetime, timezone
import importlib.metadata
import json
from pathlib import Path
import time

import numpy as np

from offline_personalized_verification import audit_inputs, enroll_s001, load_collection, select_inputs, unit_vector
from offline_speaker_encoder import model_lock, prepare_checkpoint, OfflineSpeakerEncoder
from validate_hey_tars_dataset import sha256_file


def diagnose(training, evaluation, encoder):
    audit = audit_inputs(training, evaluation, "validation")
    enrollment, heldout = select_inputs(training, evaluation, "validation")
    started = time.perf_counter()
    centroid = enroll_s001(enrollment, encoder)
    enrollment_seconds = time.perf_counter() - started
    scores = []
    for entry in heldout:
        started = time.perf_counter()
        embedding = unit_vector(encoder(entry["audio_path"]))
        if embedding.shape != centroid.shape:
            raise ValueError("Enrollment and validation embedding dimensions differ.")
        scores.append({"speaker_id": entry["speaker_id"], "clip_sha256": entry["sha256"],
                       "cosine_similarity": float(np.clip(np.dot(centroid, embedding), -1, 1)),
                       "encoder_seconds": time.perf_counter() - started})
    # Inputs were validated before inference. Refuse a report if a file changed
    # while the model was running; never silently score altered audio.
    for entry in enrollment + heldout:
        if sha256_file(entry["audio_path"]) != entry["sha256"]:
            raise ValueError("Input audio changed during speaker diagnosis.")
    summary = {}
    for speaker in sorted({row["speaker_id"] for row in scores}):
        values = [row["cosine_similarity"] for row in scores if row["speaker_id"] == speaker]
        summary[speaker] = {"clips": len(values), "minimum": min(values),
                            "median": float(np.median(values)), "maximum": max(values)}
    return {**audit, "report_type": "speaker_validation_diagnostic_only",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "model_inference_performed": True, "speaker_model_inference_performed": True,
            "phrase_model_inference_performed": False, "two_stage_evaluation_performed": False,
            "threshold_selection_performed": False, "activation_readiness_established": False,
            "enrollment_seconds": enrollment_seconds, "speaker_score_summary": summary,
            "validation_scores": scores,
            "limitations": ["No activation/false-accept rates: no calibrated threshold or phrase-model inference.",
                            "Validation is not held-out test evidence or a production gate.",
                            "Missing household validation must be collected before rejection calibration."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-manifest", required=True)
    parser.add_argument("--evaluation-manifest", required=True, action="append", help="Repeat for independent validation session manifests.")
    parser.add_argument("--model-dir", type=Path, default=Path(__file__).parent / "output/personalized/speaker_model" / model_lock()["revision"])
    parser.add_argument("--download-model", action="store_true", help="Explicitly download only pinned public model weights. No audio is uploaded.")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--output", required=True, type=Path, help="Use an ignored output/personalized path. Existing reports are never overwritten.")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists; choose a new filename to preserve previous evidence.")
    if not 1 <= args.threads <= 8:
        parser.error("--threads must be between 1 and 8.")
    training = load_collection(args.training_manifest)
    evaluation = [entry for manifest in args.evaluation_manifest for entry in load_collection(manifest)]
    audit_inputs(training, evaluation, "validation")  # Fail before downloading/loading for invalid inputs.
    prepare_checkpoint(args.model_dir, allow_download=args.download_model)
    import torch
    torch.set_num_threads(args.threads)
    encoder = OfflineSpeakerEncoder(args.model_dir)
    report = diagnose(training, evaluation, encoder)
    report["model"] = model_lock()
    report["runtime_versions"] = {name: importlib.metadata.version(name) for name in ("torch", "torchaudio", "speechbrain", "numpy")}
    report["cpu_threads"] = args.threads
    report["input_manifests"] = [{"path": str(Path(path).resolve()), "sha256": sha256_file(path)}
                                  for path in [args.training_manifest] + args.evaluation_manifest]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, allow_nan=False)
        handle.write("\n")
    print(json.dumps({key: value for key, value in report.items() if key not in {"validation_scores", "model", "input_manifests"}}, indent=2))
    print(f"Local diagnostic report: {args.output}")


if __name__ == "__main__":
    main()
