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
    header = None
    for path in files:
        with open(path, newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if header is None:
                header = reader.fieldnames
            rows.extend(reader)

    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} clean metadata rows to {output_path}")


if __name__ == "__main__":
    main()
