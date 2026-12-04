#!/usr/bin/env python3
"""Record one validation-selected wake threshold before an independent test."""
import argparse
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path

from assess_production_readiness import file_sha256, fingerprint, load_json


def validate_frozen(config, validation, model_sha256, threshold):
    evidence = validation.get("evidence") if isinstance(validation.get("evidence"), dict) else {}
    thresholds = validation.get("thresholds") if isinstance(validation.get("thresholds"), dict) else {}
    if (not isinstance(model_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", model_sha256)
            or validation.get("split") != "validation" or evidence.get("schema") != "tars_real_human_evaluation_v1"
            or evidence.get("audio_hashes_verified") is not True or evidence.get("complete_pcm_verified") is not True
            or evidence.get("model_sha256") != model_sha256 or threshold not in thresholds):
        raise ValueError("Threshold requires a matching, verified real-human validation report.")
    if (config.get("schema") != "tars_frozen_wake_threshold_v1" or config.get("runtime_enable_allowed") is not False
            or config.get("model_sha256") != model_sha256
            or config.get("validation_report_fingerprint") != fingerprint(validation) or config.get("threshold") != threshold):
        raise ValueError("Frozen threshold does not match the model and validation report.")
    try:
        value = float(threshold)
        frozen = datetime.fromisoformat(str(config["frozen_at_utc"]).replace("Z", "+00:00"))
        completed = datetime.fromisoformat(str(validation["completed_at_utc"]).replace("Z", "+00:00"))
        if (not math.isfinite(value) or not 0 <= value <= 1 or frozen.tzinfo is None or completed.tzinfo is None
                or completed > frozen or frozen > datetime.now(timezone.utc)):
            raise ValueError("Invalid frozen threshold or time.")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Invalid frozen threshold or time.") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation-report", required=True, type=Path)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--threshold", required=True, type=float)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output; earlier evidence is never overwritten.")
    validation_hash = file_sha256(args.validation_report)
    validation = load_json(args.validation_report)
    model_hash = file_sha256(args.model)
    threshold = str(args.threshold)
    config = {"schema": "tars_frozen_wake_threshold_v1", "threshold": threshold,
              "model_sha256": model_hash, "validation_report_fingerprint": fingerprint(validation),
              "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
              "runtime_enable_allowed": False}
    validate_frozen(config, validation, model_hash, threshold)
    if file_sha256(args.validation_report) != validation_hash or file_sha256(args.model) != model_hash:
        raise ValueError("Model or validation report changed while freezing the threshold.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(config, handle, indent=2)
        handle.write("\n")
    print(f"Frozen threshold selection saved to {args.output}; runtime was not changed.")


if __name__ == "__main__":
    main()
