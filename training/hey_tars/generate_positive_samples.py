#!/usr/bin/env python3
"""Generate reproducible synthetic positive "Hey TARS" clips using local TTS.

This is a development and smoke-test data generator. It is not a claim that
synthetic speech alone is sufficient for production wake-word training.
"""

import argparse
import csv
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

VALID_SPLITS = {"train", "validation", "test", "auto"}


def deterministic_split(source_id):
    value = int(hashlib.sha256(source_id.encode("utf-8")).hexdigest()[:8], 16)
    if value % 100 < 70:
        return "train"
    if value % 100 < 85:
        return "validation"
    return "test"


def convert_to_wav(input_path, output_path):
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
        raise RuntimeError(f"ffmpeg failed for {output_path}: {result.stderr.strip()}")


def generate_with_pyttsx3(text, voice_id, rate, volume, output_path):
    import pyttsx3

    engine = pyttsx3.init()
    engine.setProperty("voice", voice_id)
    engine.setProperty("rate", rate)
    engine.setProperty("volume", volume)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as temp_file:
        temp_path = temp_file.name
    try:
        engine.save_to_file(text, temp_path)
        engine.runAndWait()
        engine.stop()
        if not os.path.exists(temp_path) or os.path.getsize(temp_path) == 0:
            raise RuntimeError("pyttsx3 did not produce audio")
        convert_to_wav(temp_path, output_path)
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic positive wake-word clips.")
    parser.add_argument("--output-dir", required=True, help="Output directory for generated WAV files.")
    parser.add_argument("--count", type=int, default=10, help="Number of clips to generate.")
    parser.add_argument("--phrase", default="hey tars", help="Wake phrase.")
    parser.add_argument("--backend", default="pyttsx3", choices=["pyttsx3"], help="TTS backend.")
    parser.add_argument("--split", default="auto", choices=sorted(VALID_SPLITS), help="Dataset split.")
    parser.add_argument("--rates", default="130,160,190", help="Comma-separated speech rates.")
    parser.add_argument("--volumes", default="0.8,0.9,1.0", help="Comma-separated volumes.")
    parser.add_argument("--metadata-csv", help="Optional metadata CSV path.")
    parser.add_argument("--license", default="UNVERIFIED: local system TTS voice; commercial use not established", help="License/provenance note.")
    parser.add_argument("--source-url", default="", help="Source URL or documentation reference.")
    args = parser.parse_args()

    if args.count <= 0:
        raise SystemExit("--count must be positive")

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    rates = [int(value.strip()) for value in args.rates.split(",") if value.strip()]
    volumes = [float(value.strip()) for value in args.volumes.split(",") if value.strip()]
    if not rates or not volumes:
        raise SystemExit("rates and volumes must not be empty")

    import pyttsx3

    engine = pyttsx3.init()
    voices = engine.getProperty("voices")
    engine.stop()
    if not voices:
        raise SystemExit("No TTS voices are available")

    metadata_path = Path(args.metadata_csv).resolve() if args.metadata_csv else output_dir / "positive_metadata.csv"
    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    for index in range(args.count):
        voice = voices[index % len(voices)]
        rate = rates[index % len(rates)]
        volume = volumes[index % len(volumes)]
        source_id = f"pyttsx3:{voice.id}:rate={rate}:volume={volume}"
        split = args.split if args.split != "auto" else deterministic_split(source_id)
        filename = f"positive_pyttsx3_{index:04d}.wav"
        output_path = output_dir / filename
        generate_with_pyttsx3(args.phrase, voice.id, rate, volume, output_path)
        rows.append(
            {
                "path": filename,
                "label": "positive",
                "split": split,
                "source_id": source_id,
                "speaker_id": voice.id,
                "phrase": args.phrase,
                "backend": "pyttsx3",
                "voice": getattr(voice, "name", voice.id),
                "rate": rate,
                "volume": volume,
                "license": args.license,
                "source_url": args.source_url,
                "acquisition_method": "synthetic_tts",
                "notes": "Synthetic TTS positive; engine=pyttsx3; local SAPI voice",
            }
        )
        print(f"generated {index + 1}/{args.count}: {filename} ({split})")

    with open(metadata_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote metadata: {metadata_path}")


if __name__ == "__main__":
    main()

