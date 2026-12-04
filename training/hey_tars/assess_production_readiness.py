#!/usr/bin/env python3
"""Fail-closed deployment gate for a custom Hey TARS wake-word model.

This tool deliberately separates an experimental ONNX evaluation from a
deployment claim.  It consumes manifests plus an evaluation report produced by
``evaluate_experimental_model.py`` and produces an auditable PASS/FAIL record.
It never copies a model or changes runtime configuration.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


DEFAULT_GATES = {
    "min_real_positive_test_clips": 100,
    "min_real_positive_test_speakers": 10,
    "min_heldout_negative_hours": 3.0,
    "min_recall": 0.95,
    "min_precision": 0.90,
    "min_f1": 0.92,
    "max_false_activations_per_hour": 0.50,
}


def load_json(path: Path) -> Dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def fingerprint(value: Any) -> str:
    """Stable content identity; this is an integrity check, not a signature."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_real_human_positive(entry: Dict[str, Any]) -> bool:
    """Accept explicitly documented human recordings, reject synthetic/unknown data."""
    method = str(entry.get("acquisition_method", "")).lower()
    source = " ".join(str(entry.get(key, "")) for key in ("source_id", "voice", "backend", "path")).lower()
    recording_type = str(entry.get("recording_type", "")).lower()
    synthetic_markers = ("piper", "synthetic", "tts", "augmented", "generated")
    if any(marker in method or marker in source or marker in recording_type for marker in synthetic_markers):
        return False
    return recording_type in {"human", "human_recording", "consented_human_recording"} or method in {
        "human_recording",
        "consented_human_recording",
    }


def heldout_entries(manifest: Dict[str, Any], label: str) -> List[Dict[str, Any]]:
    return [
        entry for entry in manifest.get("entries", [])
        if entry.get("label") == label and entry.get("split") == "test"
    ]


def split_isolation_failures(positive_manifest: Dict[str, Any], negative_manifests: List[Dict[str, Any]]) -> List[str]:
    """Check training, validation and test identities before scoring or approval."""
    positives = [e for e in positive_manifest.get("entries", []) if e.get("label") == "positive"]
    all_entries = positives + [e for m in negative_manifests for e in m.get("entries", []) if e.get("label") == "negative"]
    failures = []
    if any(e.get("split") not in {"train", "validation", "test"}
           or not isinstance(e.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", e["sha256"])
           or not isinstance(e.get("source_id"), str) or not e["source_id"].strip()
           or e["source_id"] != e["source_id"].strip() for e in all_entries):
        failures.append("all split records require valid audio hashes, source IDs, and split labels")
    if any(not isinstance(e.get("speaker_id"), str) or not e["speaker_id"].strip()
           or e["speaker_id"] != e["speaker_id"].strip()
           for e in positives if is_real_human_positive(e)):
        failures.append("all human positive splits require explicit speaker IDs")
    for left, right in (("train", "validation"), ("train", "test"), ("validation", "test")):
        for field in ("sha256", "source_id"):
            a = {e[field] for e in all_entries if e.get("split") == left and isinstance(e.get(field), str) and e[field]}
            b = {e[field] for e in all_entries if e.get("split") == right and isinstance(e.get(field), str) and e[field]}
            if a & b:
                failures.append(f"{left}/{right} leakage by {field}")
        a = {e["speaker_id"] for e in positives if e.get("split") == left and isinstance(e.get("speaker_id"), str) and e["speaker_id"]}
        b = {e["speaker_id"] for e in positives if e.get("split") == right and isinstance(e.get("speaker_id"), str) and e["speaker_id"]}
        if a & b:
            failures.append(f"positive {left}/{right} leakage by speaker_id")
    return failures


def expected_manifest_evidence(positive_manifest: Dict[str, Any], negative_manifests: List[Dict[str, Any]], split: str) -> Dict[str, Any]:
    positive = [e for e in positive_manifest.get("entries", []) if e.get("label") == "positive"
                and e.get("split") == split and is_real_human_positive(e)]
    negative = [e for m in negative_manifests for e in m.get("entries", [])
                if e.get("label") == "negative" and e.get("split") == split]
    return {"positive_manifest_fingerprint": fingerprint(positive_manifest),
            "negative_manifest_fingerprints": sorted(fingerprint(m) for m in negative_manifests),
            "positive_audio_sha256": sorted(str(e.get("sha256") or "") for e in positive),
            "negative_audio_sha256": sorted(str(e.get("sha256") or "") for e in negative),
            "positive_source_ids": sorted({str(e["source_id"]) for e in positive if e.get("source_id")}),
            "negative_source_ids": sorted({str(e["source_id"]) for e in negative if e.get("source_id")}),
            "positive_speaker_ids": sorted({str(e["speaker_id"]) for e in positive if e.get("speaker_id")})}


def threshold_candidates(evaluation: Dict[str, Any]) -> Iterable[Tuple[str, Dict[str, Any]]]:
    thresholds = evaluation.get("thresholds", {})
    if not isinstance(thresholds, dict):
        return []
    return ((str(key), value) for key, value in thresholds.items() if isinstance(value, dict))


def assess(
    positive_manifest: Dict[str, Any],
    negative_manifests: List[Dict[str, Any]],
    evaluation: Dict[str, Any],
    microphone_evidence: Dict[str, Any] | None = None,
    gates: Dict[str, float] | None = None,
    *,
    calibration: Dict[str, Any] | None = None,
    frozen_config: Dict[str, Any] | None = None,
    model_sha256: str | None = None,
) -> Dict[str, Any]:
    """Return a reproducible, fail-closed production-readiness decision."""
    overrides = gates or {}
    if not isinstance(overrides, dict) or any(key not in DEFAULT_GATES for key in overrides):
        raise ValueError("Unknown production gate override.")
    for key, value in overrides.items():
        if (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
                or (key.startswith("min_") and value < DEFAULT_GATES[key])
                or (key.startswith("max_") and value > DEFAULT_GATES[key])):
            raise ValueError(f"Production gate override cannot weaken {key}.")
    gates = {**DEFAULT_GATES, **overrides}
    failures: List[str] = []
    failures.extend(split_isolation_failures(positive_manifest, negative_manifests))
    positive_test = heldout_entries(positive_manifest, "positive")
    real_positives = [entry for entry in positive_test if is_real_human_positive(entry)]
    speakers = {str(entry.get("speaker_id") or "") for entry in real_positives}
    speakers.discard("")
    negative_test = [entry for manifest in negative_manifests for entry in heldout_entries(manifest, "negative")]

    if len(real_positives) < gates["min_real_positive_test_clips"]:
        failures.append(
            f"held-out real-human positives: {len(real_positives)} < {int(gates['min_real_positive_test_clips'])}"
        )
    if len(speakers) < gates["min_real_positive_test_speakers"]:
        failures.append(
            f"held-out real-human positive speakers: {len(speakers)} < {int(gates['min_real_positive_test_speakers'])}"
        )
    if not negative_test:
        failures.append("no held-out negative entries in supplied manifests")
    if evaluation.get("split") != "test":
        failures.append("evaluation report was not run on split=test")

    sha_pattern = re.compile(r"^[0-9a-f]{64}$")
    def valid_sha(value):
        return isinstance(value, str) and bool(sha_pattern.fullmatch(value))

    def sorted_strings(value):
        return sorted(value) if isinstance(value, list) and all(isinstance(v, str) for v in value) else None

    def field_values(entries, field):
        return sorted({str(e[field]) for e in entries if e.get(field)})

    def recorded_time(value):
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
        except (TypeError, ValueError):
            return None

    if any(not valid_sha(e.get("sha256")) or not str(e.get("speaker_id") or "").strip()
           or not str(e.get("source_id") or "").strip() or not isinstance(e.get("license"), str) or not e["license"].strip()
           for e in real_positives):
        failures.append("real-positive records require SHA-256, explicit speaker, source, and consent/license metadata")
    if len({e.get("sha256") for e in real_positives}) != len(real_positives):
        failures.append("duplicate real-positive audio hashes")
    non_test_positives = [e for e in positive_manifest.get("entries", [])
                          if e.get("label") == "positive" and e.get("split") in {"train", "validation"}]
    for field in ("sha256", "source_id", "speaker_id"):
        if {e.get(field) for e in real_positives if e.get(field)} & {e.get(field) for e in non_test_positives if e.get(field)}:
            failures.append(f"positive train/test leakage by {field}")

    negative_hashes = [e.get("sha256") for e in negative_test]
    if (any(not valid_sha(e.get("sha256")) or not str(e.get("source_id") or "").strip()
            or not isinstance(e.get("license"), str) or not e["license"].strip() for e in negative_test)
            or len(set(negative_hashes)) != len(negative_hashes)):
        failures.append("negative records need unique SHA-256, source, and license metadata")
    try:
        if any(isinstance(e.get("duration_seconds"), bool) for e in negative_test):
            raise ValueError("invalid duration")
        negative_durations = [float(e["duration_seconds"]) for e in negative_test]
        if any(not math.isfinite(v) or v <= 0 for v in negative_durations):
            raise ValueError("invalid duration")
    except (KeyError, TypeError, ValueError, OverflowError):
        negative_durations = []
        failures.append("held-out negative manifest durations are missing or invalid")
    all_negative_entries = [e for manifest in negative_manifests for e in manifest.get("entries", [])]
    negative_non_test = [e for e in all_negative_entries if e.get("label") == "negative" and e.get("split") in {"train", "validation"}]
    for field in ("sha256", "source_id"):
        if {e.get(field) for e in negative_test if e.get(field)} & {e.get(field) for e in negative_non_test if e.get(field)}:
            failures.append(f"negative train/test leakage by {field}")

    evidence = evaluation.get("evidence") if isinstance(evaluation.get("evidence"), dict) else {}
    if (evidence.get("schema") != "tars_real_human_evaluation_v1"
            or evidence.get("audio_hashes_verified") is not True
            or evidence.get("complete_pcm_verified") is not True):
        failures.append("real-human evaluation with verified audio provenance is required")
    if (not valid_sha(model_sha256) or evidence.get("model_sha256") != model_sha256):
        failures.append("evaluated model hash does not match the supplied model")
    try:
        if (evidence.get("positive_manifest_fingerprint") != fingerprint(positive_manifest)
                or sorted_strings(evidence.get("negative_manifest_fingerprints")) != sorted(fingerprint(m) for m in negative_manifests)):
            failures.append("evaluation manifest fingerprints do not match supplied manifests")
    except (TypeError, ValueError):
        failures.append("invalid evaluation manifest fingerprints")
    if (sorted_strings(evidence.get("positive_audio_sha256")) != sorted(str(e.get("sha256") or "") for e in real_positives)
            or sorted_strings(evidence.get("negative_audio_sha256")) != sorted(str(e.get("sha256") or "") for e in negative_test)):
        failures.append("evaluated audio hashes do not match held-out manifest entries")

    calibration = calibration if isinstance(calibration, dict) else {}
    cal_evidence = calibration.get("evidence") if isinstance(calibration.get("evidence"), dict) else {}
    if (calibration.get("split") != "validation" or cal_evidence.get("schema") != "tars_real_human_evaluation_v1"
            or cal_evidence.get("audio_hashes_verified") is not True or cal_evidence.get("complete_pcm_verified") is not True
            or cal_evidence.get("model_sha256") != model_sha256 or not valid_sha(model_sha256)):
        failures.append("model-matched real-human validation report is required to freeze the threshold")
    real_validation = [e for e in positive_manifest.get("entries", []) if e.get("label") == "positive"
                       and e.get("split") == "validation" and is_real_human_positive(e)]
    negative_validation = [e for e in all_negative_entries if e.get("label") == "negative" and e.get("split") == "validation"]
    if any(not isinstance(e.get("license"), str) or not e["license"].strip() for e in real_validation + negative_validation):
        failures.append("validation audio requires consent/license metadata")
    if (len({e.get("sha256") for e in real_validation}) != len(real_validation)
            or len({e.get("sha256") for e in negative_validation}) != len(negative_validation)):
        failures.append("duplicate validation audio hashes")
    for positive_rows, negative_rows, label in ((real_validation, negative_validation, "validation"),
                                                 (real_positives, negative_test, "test")):
        for field in ("sha256", "source_id"):
            if {e.get(field) for e in positive_rows if e.get(field)} & {e.get(field) for e in negative_rows if e.get(field)}:
                failures.append(f"positive/negative {label} overlap by {field}")
    try:
        if (cal_evidence.get("positive_manifest_fingerprint") != fingerprint(positive_manifest)
                or sorted_strings(cal_evidence.get("negative_manifest_fingerprints")) != sorted(fingerprint(m) for m in negative_manifests)
                or not real_validation or not negative_validation
                or sorted_strings(cal_evidence.get("positive_audio_sha256")) != sorted(str(e.get("sha256") or "") for e in real_validation)
                or sorted_strings(cal_evidence.get("negative_audio_sha256")) != sorted(str(e.get("sha256") or "") for e in negative_validation)
                or sorted_strings(cal_evidence.get("positive_source_ids")) != field_values(real_validation, "source_id")
                or sorted_strings(cal_evidence.get("positive_speaker_ids")) != field_values(real_validation, "speaker_id")
                or sorted_strings(cal_evidence.get("negative_source_ids")) != field_values(negative_validation, "source_id")
                or calibration.get("positive_entries") != len(real_validation)
                or evaluation.get("positive_entries") != len(real_positives)):
            failures.append("validation evidence does not match supplied manifests")
    except (TypeError, ValueError):
        failures.append("invalid validation manifest evidence")
    for field in ("positive_audio_sha256", "negative_audio_sha256", "positive_source_ids", "negative_source_ids", "positive_speaker_ids"):
        test_values = evidence.get(field, [])
        val_values = cal_evidence.get(field, [])
        if sorted_strings(test_values) is None or sorted_strings(val_values) is None or not test_values or not val_values:
            failures.append(f"missing validation/test isolation evidence: {field}")
        elif set(test_values) & set(val_values):
            failures.append(f"validation/test evidence overlaps by {field}")
    for suffix in ("audio_sha256", "source_ids"):
        test_parts = [evidence.get(f"{kind}_{suffix}") for kind in ("positive", "negative")]
        val_parts = [cal_evidence.get(f"{kind}_{suffix}") for kind in ("positive", "negative")]
        if all(sorted_strings(part) is not None for part in test_parts + val_parts):
            if set(test_parts[0] + test_parts[1]) & set(val_parts[0] + val_parts[1]):
                failures.append(f"validation/test cross-label overlap by {suffix}")
    if (sorted_strings(evidence.get("positive_source_ids")) != field_values(real_positives, "source_id")
            or sorted_strings(evidence.get("positive_speaker_ids")) != sorted(speakers)
            or sorted_strings(evidence.get("negative_source_ids")) != field_values(negative_test, "source_id")):
        failures.append("evaluation source or speaker identities do not match held-out manifests")

    accepted_threshold = None
    threshold_summaries: Dict[str, Dict[str, Any]] = {}
    candidates = list(threshold_candidates(evaluation))
    cal_thresholds = calibration.get("thresholds") if isinstance(calibration.get("thresholds"), dict) else {}
    if len(candidates) != 1 or candidates[0][0] not in cal_thresholds:
        failures.append("exactly one test threshold must be present in the separate validation report")
    if len(candidates) == 1 and candidates[0][0] in cal_thresholds:
        try:
            metrics = cal_thresholds[candidates[0][0]]
            if not isinstance(metrics, dict) or any(isinstance(e.get("duration_seconds"), bool) for e in negative_validation):
                raise ValueError("invalid validation evidence")
            durations = [float(e["duration_seconds"]) for e in negative_validation]
            duration = float(metrics["negative_duration_seconds"])
            detected, events = metrics["positive_detected"], metrics["negative_events"]
            if (not durations or any(not math.isfinite(v) or v <= 0 for v in durations)
                    or not math.isfinite(duration) or duration <= 0
                    or not math.isclose(duration, sum(durations), rel_tol=1e-6, abs_tol=max(.1, len(durations) * .001))
                    or isinstance(detected, bool) or not isinstance(detected, int) or not 0 <= detected <= len(real_validation)
                    or isinstance(events, bool) or not isinstance(events, int) or events < 0):
                raise ValueError("invalid validation counts or duration")
        except (KeyError, TypeError, ValueError, OverflowError):
            failures.append("validation counts or audio duration are invalid or unbound")
    frozen_config = frozen_config if isinstance(frozen_config, dict) else {}
    frozen_time = recorded_time(frozen_config.get("frozen_at_utc"))
    test_time = recorded_time(evaluation.get("started_at_utc"))
    test_completed = recorded_time(evaluation.get("completed_at_utc"))
    calibration_started = recorded_time(calibration.get("started_at_utc"))
    calibration_time = recorded_time(calibration.get("completed_at_utc"))
    try:
        if (frozen_config.get("schema") != "tars_frozen_wake_threshold_v1"
                or frozen_config.get("runtime_enable_allowed") is not False
                or frozen_config.get("model_sha256") != model_sha256
                or frozen_config.get("validation_report_fingerprint") != fingerprint(calibration)
                or evidence.get("frozen_config_fingerprint") != fingerprint(frozen_config)
                or len(candidates) != 1 or frozen_config.get("threshold") != candidates[0][0]
                or not frozen_time or not test_time or not test_completed or not calibration_started or not calibration_time
                or calibration_started > calibration_time or calibration_time > frozen_time
                or frozen_time > test_time or test_time > test_completed or test_completed > datetime.now(timezone.utc)):
            failures.append("test threshold was not bound to an earlier frozen validation selection")
    except (TypeError, ValueError):
        failures.append("invalid frozen threshold evidence")
    for threshold, metrics in candidates:
        try:
            threshold_value = float(threshold)
            duration = float(metrics["negative_duration_seconds"])
            detected, events = metrics["positive_detected"], metrics["negative_events"]
            if (not math.isfinite(threshold_value) or not 0 <= threshold_value <= 1
                    or not math.isfinite(duration) or duration <= 0
                    or isinstance(detected, bool) or not isinstance(detected, int) or not 0 <= detected <= len(real_positives)
                    or isinstance(events, bool) or not isinstance(events, int) or events < 0
                    or not negative_durations or not math.isclose(duration, sum(negative_durations), rel_tol=1e-6, abs_tol=max(.1, len(negative_durations) * .001))):
                raise ValueError("invalid or mismatched metrics")
        except (KeyError, TypeError, ValueError, OverflowError):
            failures.append(f"invalid or unbound counts/duration for threshold {threshold}")
            continue
        duration_hours = duration / 3600.0
        recall = detected / len(real_positives) if real_positives else 0.
        precision = detected / (detected + events) if detected + events else 0.
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.
        far = events / duration_hours
        threshold_summaries[threshold] = {
            "heldout_negative_hours": duration_hours,
            "recall": recall,
            "precision_event_level": precision,
            "f1_event_level": f1,
            "false_activations_per_hour": far,
        }
        if (
            duration_hours >= gates["min_heldout_negative_hours"]
            and recall >= gates["min_recall"]
            and precision >= gates["min_precision"]
            and f1 >= gates["min_f1"]
            and far <= gates["max_false_activations_per_hour"]
        ):
            accepted_threshold = threshold
            break
    if accepted_threshold is None:
        failures.append("no threshold meets held-out duration, recall, precision, F1, and FAR gates")

    microphone = microphone_evidence if isinstance(microphone_evidence, dict) else {}
    mic_status = microphone.get("status")
    mic_time = recorded_time(microphone.get("recorded_at"))
    if (mic_status != "pass" or microphone.get("model_sha256") != model_sha256
            or microphone.get("evidence_type") != "physical_microphone"
            or microphone.get("threshold") != frozen_config.get("threshold")
            or not mic_time or mic_time > datetime.now(timezone.utc)
            or not frozen_time or mic_time < frozen_time
            or not isinstance(microphone.get("device"), str) or not microphone["device"].strip()):
        failures.append("no passing real-microphone calibration evidence")

    return {
        "decision": "PASS" if not failures else "FAIL",
        "runtime_integration_permitted": not failures,
        "accepted_threshold": accepted_threshold if not failures else None,
        "gates": gates,
        "evidence": {
            "heldout_positive_entries": len(positive_test),
            "heldout_real_human_positive_entries": len(real_positives),
            "heldout_real_human_positive_speakers": len(speakers),
            "heldout_negative_entries": len(negative_test),
            "evaluation_split": evaluation.get("split"),
            "microphone_status": mic_status or "missing",
            "threshold_analysis": threshold_summaries,
        },
        "failures": failures,
        "note": "A PASS permits review only. Metadata and attestations are not independently authenticated, and no runtime setting is changed.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fail-closed Hey TARS production-readiness gate.")
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--evaluation", required=True, help="JSON from evaluate_experimental_model.py")
    parser.add_argument("--calibration", required=True, help="Separate real-human validation evaluation report")
    parser.add_argument("--frozen-config", required=True, help="Threshold selection frozen before the test")
    parser.add_argument("--model", required=True, help="Exact evaluated model file")
    parser.add_argument("--microphone-evidence", help="JSON evidence with status=pass from a real microphone calibration")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output)
    if output.exists():
        parser.error("Choose a new output; earlier evidence is never overwritten.")
    input_paths = [Path(args.positive_manifest), *(Path(p) for p in args.negative_manifest),
                   Path(args.evaluation), Path(args.calibration), Path(args.frozen_config), Path(args.model)]
    if args.microphone_evidence:
        input_paths.append(Path(args.microphone_evidence))
    original_hashes = [(path, file_sha256(path)) for path in input_paths]
    result = assess(
        load_json(Path(args.positive_manifest)),
        [load_json(Path(path)) for path in args.negative_manifest],
        load_json(Path(args.evaluation)),
        load_json(Path(args.microphone_evidence)) if args.microphone_evidence else None,
        calibration=load_json(Path(args.calibration)),
        frozen_config=load_json(Path(args.frozen_config)),
        model_sha256=file_sha256(Path(args.model)),
    )
    if any(file_sha256(path) != digest for path, digest in original_hashes):
        raise ValueError("An input changed while assessing readiness; no report was written.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["decision"] == "PASS" else 2)


if __name__ == "__main__":
    main()
