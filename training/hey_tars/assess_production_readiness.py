#!/usr/bin/env python3
"""Fail-closed deployment gate for a custom Hey TARS wake-word model.

This tool deliberately separates an experimental ONNX evaluation from a
deployment claim.  It consumes manifests plus an evaluation report produced by
``evaluate_experimental_model.py`` and produces an auditable PASS/FAIL record.
It never copies a model or changes runtime configuration.
"""

from __future__ import annotations

import argparse
import json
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


def is_real_human_positive(entry: Dict[str, Any]) -> bool:
    """Accept explicitly documented human recordings, reject synthetic/unknown data."""
    method = str(entry.get("acquisition_method", "")).lower()
    source = " ".join(str(entry.get(key, "")) for key in ("source_id", "voice", "backend", "path")).lower()
    recording_type = str(entry.get("recording_type", "")).lower()
    synthetic_markers = ("piper", "synthetic", "tts", "augmented", "generated")
    if any(marker in method or marker in source for marker in synthetic_markers):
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
) -> Dict[str, Any]:
    """Return a reproducible, fail-closed production-readiness decision."""
    gates = {**DEFAULT_GATES, **(gates or {})}
    failures: List[str] = []
    positive_test = heldout_entries(positive_manifest, "positive")
    real_positives = [entry for entry in positive_test if is_real_human_positive(entry)]
    speakers = {str(entry.get("speaker_id") or entry.get("source_id") or "") for entry in real_positives}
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

    accepted_threshold = None
    threshold_summaries: Dict[str, Dict[str, Any]] = {}
    for threshold, metrics in threshold_candidates(evaluation):
        duration_hours = float(metrics.get("negative_duration_seconds", 0.0)) / 3600.0
        recall = float(metrics.get("recall", metrics.get("positive_recall", 0.0)))
        precision = float(metrics.get("precision_event_level", 0.0))
        f1 = float(metrics.get("f1_event_level", 0.0))
        far = float(metrics.get("negative_events_per_hour", float("inf")))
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

    mic_status = (microphone_evidence or {}).get("status")
    if mic_status != "pass":
        failures.append("no passing real-microphone calibration evidence")

    return {
        "decision": "PASS" if not failures else "FAIL",
        "runtime_integration_permitted": not failures,
        "accepted_threshold": accepted_threshold,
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
        "note": "A PASS permits a review of runtime integration; it does not change the configured default model.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fail-closed Hey TARS production-readiness gate.")
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--evaluation", required=True, help="JSON from evaluate_experimental_model.py")
    parser.add_argument("--microphone-evidence", help="JSON evidence with status=pass from a real microphone calibration")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = assess(
        load_json(Path(args.positive_manifest)),
        [load_json(Path(path)) for path in args.negative_manifest],
        load_json(Path(args.evaluation)),
        load_json(Path(args.microphone_evidence)) if args.microphone_evidence else None,
    )
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["decision"] == "PASS" else 2)


if __name__ == "__main__":
    main()
