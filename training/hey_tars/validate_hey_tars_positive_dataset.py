#!/usr/bin/env python3
"""Validate a positive-only Hey TARS dataset manifest."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

VALIDATE = Path(__file__).resolve().parents[0] / "validate_hey_tars_dataset.py"


def main():
    parser = argparse.ArgumentParser(description="Validate a positive-only Hey TARS dataset manifest.")
    parser.add_argument("--manifest", required=True)
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)

    entries = manifest.get("entries", [])
    if not entries:
        raise SystemExit("Manifest contains no entries.")
    for index, entry in enumerate(entries):
        if entry.get("label") != "positive":
            raise SystemExit(f"entry {index}: expected label 'positive', got {entry.get('label')!r}")
        if not entry.get("source_id"):
            raise SystemExit(f"entry {index}: missing source_id")
        if not entry.get("speaker_id"):
            raise SystemExit(f"entry {index}: missing speaker_id")

    subprocess.run(
        [sys.executable, str(VALIDATE), "--manifest", str(manifest_path), "--min-test-positives", "0", "--min-test-negatives", "0", "--require-license"],
        check=True,
    )
    print("Positive dataset manifest validation passed.")


if __name__ == "__main__":
    main()

