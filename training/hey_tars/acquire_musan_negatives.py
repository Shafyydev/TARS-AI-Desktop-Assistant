#!/usr/bin/env python3
"""Acquire and prepare MUSAN as a commercially permissible negative corpus."""

import argparse
import csv
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import wave
from pathlib import Path

LICENSE = "CC BY 4.0"
SOURCE_URL = "https://www.openslr.org/17/"
ARCHIVE_URL = "https://www.openslr.org/resources/17/musan.tar.gz"


def deterministic_split(source_id):
    value = int(hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:8], 16)
    if value % 100 < 70:
        return "train"
    if value % 100 < 85:
        return "validation"
    return "test"


def wav_properties(path):
    with wave.open(str(path), "rb") as handle:
        return handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getnframes()


def ensure_standard_wav(source_path, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        return
    try:
        sample_rate, channels, sample_width, frames = wav_properties(source_path)
        if sample_rate == 16000 and channels == 1 and sample_width == 2 and frames > 0:
            shutil.copy2(source_path, output_path)
            return
    except wave.Error:
        pass
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source_path),
            "-ar",
            "16000",
            "-ac",
            "1",
            "-sample_fmt",
            "s16",
            str(output_path),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg failed for {source_path}: {result.stderr.strip()}")


def main():
    parser = argparse.ArgumentParser(description="Acquire MUSAN negatives.")
    parser.add_argument("--output-dir", required=True, help="Output directory for WAV files.")
    parser.add_argument("--archive", help="Existing musan.tar.gz path.")
    parser.add_argument("--download", action="store_true", help="Download the archive if missing.")
    parser.add_argument("--archive-url", default=ARCHIVE_URL)
    parser.add_argument("--metadata-csv", help="Output metadata CSV path.")
    parser.add_argument("--manifest", help="Output manifest JSON path.")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    archive_path = Path(args.archive).resolve() if args.archive else output_dir / "musan.tar.gz"
    if not archive_path.exists():
        if not args.download:
            raise SystemExit(f"Archive not found: {archive_path}. Use --download or provide --archive.")
        print(f"Downloading {args.archive_url}")
        urllib.request.urlretrieve(args.archive_url, archive_path)

    extract_dir = output_dir / "extracted"
    extract_dir.mkdir(parents=True, exist_ok=True)
    musan_root = extract_dir / "musan"
    if not musan_root.is_dir():
        print("Extracting archive")
        with tarfile.open(archive_path, "r:gz") as handle:
            try:
                handle.extractall(extract_dir, filter="data")
            except TypeError:
                handle.extractall(extract_dir)

    wav_files = sorted(musan_root.rglob("*.wav"))
    if not wav_files:
        raise SystemExit(f"No WAV files found under {musan_root}")

    metadata_path = Path(args.metadata_csv).resolve() if args.metadata_csv else output_dir / "musan_metadata.csv"
    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    for source_path in wav_files:
        relative_source = source_path.relative_to(musan_root)
        parts = relative_source.parts
        category = parts[0] if parts else "unknown"
        source_id = str(relative_source).replace("\\", "/")
        split = deterministic_split(source_id)
        output_relative = Path(split) / relative_source
        output_path = output_dir / output_relative
        ensure_standard_wav(source_path, output_path)
        rows.append(
            {
                "path": str(output_relative).replace("\\", "/"),
                "label": "negative",
                "split": split,
                "source_id": source_id,
                "speaker_id": "",
                "license": "CC BY 4.0",
                "source_url": SOURCE_URL,
                "acquisition_method": "download_extract_validate",
                "notes": f"MUSAN category={category}; original={source_path.name}",
            }
        )

    # Remove extracted originals after copying/converting so prepare scans only
    # the standardized split directories.
    if extract_dir.exists():
        shutil.rmtree(extract_dir)

    with open(metadata_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Prepared {len(rows)} MUSAN files.")
    print(f"Metadata: {metadata_path}")

    if args.manifest:
        manifest_path = Path(args.manifest).resolve()
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[0] / "prepare_hey_tars_dataset.py"),
                "--input-dir",
                str(output_dir),
                "--metadata-csv",
                str(metadata_path),
                "--output",
                str(manifest_path),
                "--dataset-name",
                "musan_negatives",
                "--version",
                "1.0.0",
                "--baseline-commit",
                "d59184a",
            ],
            check=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(Path(__file__).resolve().parents[0] / "validate_hey_tars_dataset.py"),
                "--manifest",
                str(manifest_path),
                "--min-test-positives",
                "0",
            ],
            check=True,
        )
        print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
