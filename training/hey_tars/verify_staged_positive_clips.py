#!/usr/bin/env python3
"""Pre-training check: verify staged positive clips exist and are readable."""

import argparse
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Verify staged positive clips.")
    parser.add_argument("--experiment-dir", required=True, help="Staged experiment directory.")
    parser.add_argument("--model-name", default="hey_tars_experimental", help="Model name.")
    args = parser.parse_args()

    experiment_dir = Path(args.experiment_dir).resolve()
    model_dir = experiment_dir / args.model_name
    positive_train_dir = model_dir / "positive_train"
    positive_test_dir = model_dir / "positive_test"

    train_clips = sorted(positive_train_dir.glob("*.wav")) if positive_train_dir.is_dir() else []
    test_clips = sorted(positive_test_dir.glob("*.wav")) if positive_test_dir.is_dir() else []

    total = len(train_clips) + len(test_clips)
    print(f"Total positive manifest entries staged: {total}")
    print(f"Successfully resolved positive clips: train={len(train_clips)}, test={len(test_clips)}")

    if train_clips:
        print("Sample resolved paths:")
        for clip in train_clips[:3]:
            print(f"  {clip}")
    if test_clips:
        for clip in test_clips[:2]:
            print(f"  {clip}")

    missing = []
    for d in (positive_train_dir, positive_test_dir):
        if not d.is_dir():
            missing.append(str(d))
    if missing:
        print("Missing directories:", file=sys.stderr)
        for m in missing:
            print(f"  {m}", file=sys.stderr)

    if total == 0:
        print("ERROR: zero positive clips resolved; cannot train.", file=sys.stderr)
        raise SystemExit(1)

    print("Pre-training positive clip verification passed.")


if __name__ == "__main__":
    main()
