#!/usr/bin/env python3
"""Pre-training check: verify staged positive, validation, negative, and isolation invariants."""

import argparse
import json
import sys
from pathlib import Path

import numpy as np


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify staged clips, validation features, and split isolation.")
    parser.add_argument("--experiment-dir", required=True, help="Staged experiment directory.")
    parser.add_argument("--model-name", default="hey_tars_experimental", help="Model name.")
    parser.add_argument("--require-augmented", action="store_true", help="Fail if no augmented positives were staged.")
    parser.add_argument("--require-validation", action="store_true", help="Fail if strict validation staging was not used.")
    args = parser.parse_args()

    experiment_dir = Path(args.experiment_dir).resolve()
    model_dir = experiment_dir / args.model_name
    positive_train_dir = model_dir / "positive_train"
    positive_val_dir = model_dir / "positive_test"

    train_clips = sorted(positive_train_dir.glob("*.wav")) if positive_train_dir.is_dir() else []
    val_clips = sorted(positive_val_dir.glob("*.wav")) if positive_val_dir.is_dir() else []
    aug_clips = [c for c in train_clips if "_aug_" in c.name]

    total = len(train_clips) + len(val_clips)
    print(f"Total positive manifest entries staged: {total}")
    print(f"Successfully resolved positive clips: train={len(train_clips)} (augmented={len(aug_clips)}), val={len(val_clips)}")

    if train_clips:
        print("Sample resolved paths:")
        for clip in train_clips[:3]:
            print(f"  {clip}")

    missing = [str(d) for d in (positive_train_dir, positive_val_dir) if not d.is_dir()]
    if missing:
        print("Missing directories:", file=sys.stderr)
        for m in missing:
            print(f"  {m}", file=sys.stderr)

    if total == 0:
        print("ERROR: zero positive clips resolved; cannot train.", file=sys.stderr)
        raise SystemExit(1)

    if args.require_augmented and not aug_clips:
        print("ERROR: no augmented positive clips staged in positive_train.", file=sys.stderr)
        raise SystemExit(1)

    val_fp_path = experiment_dir / "false_positive_validation_features.npy"
    if val_fp_path.is_file():
        arr = np.load(val_fp_path, mmap_mode="r")
        if arr.ndim != 2 or arr.shape[0] <= 0 or not bool(np.any(arr != 0)):
            print(f"ERROR: validation features {val_fp_path} appear fake/all-zero or invalid shape {arr.shape}.", file=sys.stderr)
            raise SystemExit(1)

    report_path = experiment_dir / "staging_report.json"
    if report_path.is_file():
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("positive_test_staged", 0) != 0 or report.get("negative_test_staged", 0) != 0:
            print("ERROR: held-out test split entries leaked into staged experiment!", file=sys.stderr)
            raise SystemExit(1)
        if not report.get("isolation", {}).get("isolation_verified"):
            print("ERROR: split isolation check was not verified.", file=sys.stderr)
            raise SystemExit(1)
        if args.require_validation and report.get("validation_mode") != "strict_heldout_validation":
            print(f"ERROR: expected strict_heldout_validation, got {report.get('validation_mode')!r}", file=sys.stderr)
            raise SystemExit(1)

    print("Pre-training positive clip verification passed.")


if __name__ == "__main__":
    main()
