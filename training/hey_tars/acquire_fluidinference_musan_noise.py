#!/usr/bin/env python3
"""Acquire the FluidInference MUSAN noise subset as commercial-permissible negatives."""

import argparse
import csv
import hashlib
import json
import numpy as np
import os
import subprocess
import sys
import urllib.request
import wave
from pathlib import Path

LICENSE = "CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)"
SOURCE_URL = "https://huggingface.co/datasets/FluidInference/musan"
API_URL = "https://huggingface.co/api/datasets/FluidInference/musan/tree/main"


def deterministic_split(source_id):
    value = int(hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:8], 16)
    if value % 100 < 70:
        return "train"
    if value % 100 < 85:
        return "validation"
    return "test"


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_files(prefix=""):
    url = f"{API_URL}/{prefix}" if prefix else API_URL
    with urllib.request.urlopen(url) as response:
        entries = json.load(response)
    files = []
    for entry in entries:
        path = entry["path"]
        if entry["type"] == "directory":
            files.extend(list_files(path))
        elif entry["type"] == "file":
            files.append(entry)
    return files


def download_file(relative_path, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        return
    url = f"https://huggingface.co/datasets/FluidInference/musan/resolve/main/{relative_path}"
    urllib.request.urlretrieve(url, output_path)


def wav_properties(path):
    with wave.open(str(path), "rb") as handle:
        return handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getnframes()


def is_valid_wav(path, min_duration_seconds=0.25, max_silence_rms=1.0):
    try:
        sample_rate, channels, sample_width, frames = wav_properties(path)
    except (OSError, wave.Error):
        return False, "invalid WAV"
    if sample_rate != 16000 or channels != 1 or sample_width != 2 or frames <= 0:
        return False, "unexpected WAV format"
    duration = frames / sample_rate
    if duration < min_duration_seconds:
        return False, f"duration {duration:.3f}s is shorter than {min_duration_seconds:.3f}s"
    with wave.open(str(path), "rb") as handle:
        raw = handle.readframes(frames)
    if len(raw) != frames * channels * sample_width:
        return False, "truncated WAV data"
    samples = np.frombuffer(raw, dtype=np.int16)
    if samples.size:
        rms = float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))
        if rms < max_silence_rms:
            return False, f"audio is silent or too quiet (RMS {rms:.3f})"
    return True, "valid"


def main():
    parser = argparse.ArgumentParser(description="Acquire FluidInference MUSAN noise negatives.")
    parser.add_argument("--output-dir", required=True, help="Output directory for downloaded files.")
    parser.add_argument("--metadata-csv", help="Output metadata CSV path.")
    parser.add_argument("--manifest", help="Output manifest JSON path.")
    parser.add_argument("--prefix", default="noise", help="Dataset prefix to acquire.")
    args = parser.parse_args()

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    files = list_files(args.prefix)
    wav_files = [entry for entry in files if entry["path"].lower().endswith(".wav")]
    if not wav_files:
        raise SystemExit(f"No WAV files found under prefix {args.prefix!r}")

    metadata_path = Path(args.metadata_csv).resolve() if args.metadata_csv else output_dir / "musan_noise_metadata.csv"
    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    skipped = []
    for entry in wav_files:
        relative_path = entry["path"]
        output_path = output_dir / relative_path
        existed_before_download = output_path.exists()
        download_file(relative_path, output_path)
        valid, reason = is_valid_wav(output_path)
        if not valid:
            if existed_before_download:
                raise SystemExit(f"Existing invalid WAV preserved: {relative_path} ({reason}). Prepare a separate verified repair view; original metadata was not rewritten.")
            print(f"skipped {len(rows) + len(skipped) + 1}/{len(wav_files)}: {relative_path} ({reason})")
            skipped.append((relative_path, reason))
            try:
                output_path.unlink()
            except OSError:
                pass
            continue
        category = Path(relative_path).parts[1] if len(Path(relative_path).parts) > 1 else "noise"
        source_id = relative_path
        split = deterministic_split(source_id)
        rows.append(
            {
                "path": str(Path(relative_path)).replace("\\", "/"),
                "label": "negative",
                "split": split,
                "source_id": source_id,
                "speaker_id": "",
                "license": "CC BY 4.0 / public domain (dataset card states no commercial-use restrictions)",
                "source_url": SOURCE_URL,
                "acquisition_method": "download_huggingface",
                "notes": f"FluidInference MUSAN noise; category={category}; original={Path(relative_path).name}",
            }
        )
        print(f"downloaded {len(rows)}/{len(wav_files)}: {relative_path}")

    with open(metadata_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Prepared {len(rows)} MUSAN noise files; skipped {len(skipped)}.")
    if skipped:
        print("Skipped files:")
        for path, reason in skipped:
            print(f"  - {path}: {reason}")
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
                "musan_noise_negatives",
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
