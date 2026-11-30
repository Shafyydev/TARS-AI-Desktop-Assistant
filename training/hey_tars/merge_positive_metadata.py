#!/usr/bin/env python3
"""Merge per-voice Piper metadata CSV files into a single clean positive metadata CSV."""

import argparse
import csv
import glob
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Merge per-voice metadata CSV files.")
    parser.add_argument("--clean-dir", required=True, help="Directory containing metadata_*.csv files.")
    parser.add_argument("--augmented-metadata", help="Optional augmented metadata CSV to include.")
    parser.add_argument("--clean-prefix", default="", help="Optional prefix to prepend to clean paths (e.g. piper_clean).")
    parser.add_argument("--output", required=True, help="Output merged CSV path.")
    args = parser.parse_args()

    clean_dir = Path(args.clean_dir).resolve()
    files = sorted(glob.glob(str(clean_dir / "metadata_*.csv")))
    # Exclude already-merged output if it matches the glob.
    output_name = Path(args.output).name
    files = [f for f in files if Path(f).name != output_name]
    if not files:
        raise SystemExit(f"No metadata_*.csv files found in {clean_dir}")

    rows = []
    header = []
    for path in files:
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            for col in (reader.fieldnames or []):
                if col not in header:
                    header.append(col)
            for row in reader:
                if args.clean_prefix:
                    raw_path = str(row.get("path") or "")
                    prefix_clean = args.clean_prefix.rstrip("/")
                    if raw_path and not raw_path.startswith(f"{prefix_clean}/"):
                        row["path"] = f"{prefix_clean}/{raw_path}"
                rows.append(row)

    if args.augmented_metadata:
        aug_path = Path(args.augmented_metadata).resolve()
        if not aug_path.is_file():
            raise SystemExit(f"Augmented metadata CSV not found: {aug_path}")
        with open(aug_path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            for col in (reader.fieldnames or []):
                if col not in header:
                    header.append(col)
            rows.extend(reader)

    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} metadata rows to {output_path}")


if __name__ == "__main__":
    main()
