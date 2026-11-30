#!/usr/bin/env python3
"""Acquire and prepare LibriSpeech test-clean as a commercial-permissible negative corpus."""

import argparse
import csv
import hashlib
import os
import subprocess
import sys
import tarfile
import urllib.request
from pathlib import Path

LICENSE = "CC BY 4.0"
SOURCE_URL = "https://www.openslr.org/12/"
ARCHIVE_URL = "https://www.openslr.org/resources/12/test-clean.tar.gz"


def deterministic_split(source_id):
    value = int(hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:8], 16)
    if value % 100 < 70:
        return "train"
    if value % 100 < 85:
        return "validation"
    return "test"


def convert_flac_to_wav(input_path, output_path):
    if output_path.exists():
        return
    output_path.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(input_path),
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
        raise RuntimeError(f"ffmpeg failed for {input_path}: {result.stderr.strip()}")


def main():
    parser = argparse.ArgumentParser(description="Acquire LibriSpeech test-clean negatives.")
    parser.add_argument("--output-dir", required=True, help="Output directory for WAV files.")
    parser.add_argument("--archive", help="Existing test-clean.tar.gz path.")
    parser.add_argument("--download", action="store_true", help="Download the archive if missing.")
    parser.add_argument("--archive-url", default=ARCHIVE_URL)
    parser.add_argument("--metadata-csv", help="Output metadata CSV path.")
    parser.add_argument("--manifest", help="Output manifest JSON path.")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    archive_path = Path(args.archive).resolve() if args.archive else output_dir / "test-clean.tar.gz"
    if not archive_path.exists():
        if not args.download:
            raise SystemExit(f"Archive not found: {archive_path}. Use --download or provide --archive.")
        print(f"Downloading {args.archive_url}")
        urllib.request.urlretrieve(args.archive_url, archive_path)

    extract_dir = output_dir / "extracted"
    extract_dir.mkdir(parents=True, exist_ok=True)
    if not (extract_dir / "LibriSpeech" / "test-clean").exists():
        print("Extracting archive")
        with tarfile.open(archive_path, "r:gz") as handle:
            handle.extractall(extract_dir)

    source_root = extract_dir / "LibriSpeech" / "test-clean"
    if not source_root.is_dir():
        raise SystemExit(f"Expected extracted directory not found: {source_root}")

    flac_files = sorted(source_root.rglob("*.flac"))
    if not flac_files:
        raise SystemExit("No FLAC files found in extracted archive.")

    metadata_path = Path(args.metadata_csv).resolve() if args.metadata_csv else output_dir / "librispeech_metadata.csv"
    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    converted = 0
    for flac_path in flac_files:
        parts = flac_path.relative_to(source_root).parts
        speaker_id = parts[0] if parts else "unknown"
        chapter_id = parts[1] if len(parts) > 1 else "unknown"
        source_id = f"librispeech:{speaker_id}"
        split = deterministic_split(source_id)
        relative_wav = Path(split) / f"{speaker_id}_{chapter_id}_{flac_path.stem}.wav"
        wav_path = output_dir / relative_wav
        convert_flac_to_wav(flac_path, wav_path)
        converted += 1
        rows.append(
            {
                "path": str(relative_wav).replace("\\", "/"),
                "label": "negative",
                "split": split,
                "source_id": source_id,
                "speaker_id": speaker_id,
                "license": LICENSE,
                "source_url": SOURCE_URL,
                "acquisition_method": "download_convert",
                "notes": f"LibriSpeech test-clean; chapter={chapter_id}; original={flac_path.name}",
            }
        )

    with open(metadata_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Converted {converted} FLAC files.")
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
                "librispeech_test_clean_negatives",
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
