#!/usr/bin/env python3
"""Generate reproducible synthetic positive "Hey TARS" clips using local TTS."""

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


def convert_to_wav(input_path, output_path, volume=1.0):
    command = [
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
        "-filter:a",
        f"volume={volume}",
        str(output_path),
    ]
    result = subprocess.run(
        command,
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
        convert_to_wav(temp_path, output_path, volume=1.0)
    finally:
        try:
            os.remove(temp_path)
        except OSError:
            pass


def generate_with_piper(text, model_path, length_scale, noise_scale, noise_w_scale, volume, output_path):
    temp_path = output_path.with_suffix(".raw.wav")
    command = [
        "python",
        "-m",
        "piper",
        "--model",
        str(model_path),
        "--output_file",
        str(temp_path),
        "--length-scale",
        str(length_scale),
        "--noise-scale",
        str(noise_scale),
        "--noise-w-scale",
        str(noise_w_scale),
    ]
    result = subprocess.run(
        command,
        input=text + "\n",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Piper failed for {output_path}: {result.stderr.strip()}")
    if not temp_path.exists() or temp_path.stat().st_size == 0:
        raise RuntimeError("Piper did not produce audio")
    convert_to_wav(temp_path, output_path, volume=volume)
    try:
        temp_path.unlink()
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic positive wake-word clips.")
    parser.add_argument("--output-dir", required=True, help="Output directory for generated WAV files.")
    parser.add_argument("--count", type=int, default=10, help="Number of clips to generate.")
    parser.add_argument("--phrase", default="hey tars", help="Wake phrase.")
    parser.add_argument("--phrases", default="", help="Comma-separated wake phrase variants. Overrides --phrase when provided.")
    parser.add_argument("--phrase-separator", default=",", help="Separator used by --phrases.")
    parser.add_argument("--backend", default="pyttsx3", choices=["pyttsx3", "piper"], help="TTS backend.")
    parser.add_argument("--split", default="auto", choices=sorted(VALID_SPLITS), help="Dataset split.")
    parser.add_argument("--rates", default="130,160,190", help="Comma-separated pyttsx3 speech rates.")
    parser.add_argument("--volumes", default="0.8,0.9,1.0", help="Comma-separated volumes.")
    parser.add_argument("--length-scales", default="0.85,1.0,1.15", help="Comma-separated Piper length scales.")
    parser.add_argument("--noise-scales", default="0.667", help="Comma-separated Piper noise scales.")
    parser.add_argument("--noise-w-scales", default="0.8", help="Comma-separated Piper noise-w scales.")
    parser.add_argument("--piper-model", help="Path to a Piper ONNX voice model.")
    parser.add_argument("--label", default="positive", choices=["positive", "negative"], help="Sample label.")
    parser.add_argument("--filename-prefix", default="", help="Optional filename prefix override.")
    parser.add_argument("--path-prefix", default="", help="Optional relative path prefix in metadata CSV.")
    parser.add_argument("--metadata-csv", help="Optional metadata CSV path.")
    parser.add_argument("--license", default="UNVERIFIED: local system TTS voice; commercial use not established", help="License/provenance note.")
    parser.add_argument("--source-url", default="", help="Source URL or documentation reference.")
    args = parser.parse_args()
    phrases = [p.strip() for p in args.phrases.split(args.phrase_separator) if p.strip()] if args.phrases else [args.phrase]

    if args.count <= 0:
        raise SystemExit("--count must be positive")

    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    rates = [int(value.strip()) for value in args.rates.split(",") if value.strip()]
    volumes = [float(value.strip()) for value in args.volumes.split(",") if value.strip()]
    length_scales = [float(value.strip()) for value in args.length_scales.split(",") if value.strip()]
    noise_scales = [float(value.strip()) for value in args.noise_scales.split(",") if value.strip()]
    noise_w_scales = [float(value.strip()) for value in args.noise_w_scales.split(",") if value.strip()]
    if not rates or not volumes or not length_scales or not noise_scales or not noise_w_scales:
        raise SystemExit("rates, volumes, length scales, noise scales, and noise-w scales must not be empty")

    voices = []
    if args.backend == "pyttsx3":
        import pyttsx3

        engine = pyttsx3.init()
        voices = engine.getProperty("voices")
        engine.stop()
        if not voices:
            raise SystemExit("No TTS voices are available")
    else:
        if not args.piper_model:
            raise SystemExit("--piper-model is required for the piper backend")
        model_path = Path(args.piper_model).resolve()
        if not model_path.is_file():
            raise SystemExit(f"Piper model not found: {model_path}")
        config_path = model_path.with_suffix(".onnx.json")
        if not config_path.is_file():
            raise SystemExit(f"Piper voice config not found: {config_path}")
        voices = [model_path]

    metadata_path = Path(args.metadata_csv).resolve() if args.metadata_csv else output_dir / "positive_metadata.csv"
    metadata_path.parent.mkdir(parents=True, exist_ok=True)

    rows = []
    failures = []
    for index in range(args.count):
        phrase = phrases[index % len(phrases)]
        try:
            if args.backend == "pyttsx3":
                voice = voices[index % len(voices)]
                rate = rates[index % len(rates)]
                volume = volumes[index % len(volumes)]
                source_id = f"pyttsx3:{voice.id}:rate={rate}:volume={volume}"
                speaker_id = voice.id
                voice_name = getattr(voice, "name", voice.id)
                backend_name = "pyttsx3"
                notes = "Synthetic TTS positive; engine=pyttsx3; local SAPI voice"
                length_scale = None
                noise_scale = None
                noise_w_scale = None
                output_path = output_dir / f"positive_pyttsx3_{index:04d}.wav"
                generate_with_pyttsx3(phrase, voice.id, rate, volume, output_path)
            else:
                voice = voices[0]
                step_p = len(phrases)
                length_scale = length_scales[(index // step_p) % len(length_scales)]
                step_l = step_p * len(length_scales)
                noise_scale = noise_scales[(index // step_l) % len(noise_scales)]
                step_n = step_l * len(noise_scales)
                noise_w_scale = noise_w_scales[(index // step_n) % len(noise_w_scales)]
                step_nw = step_n * len(noise_w_scales)
                volume = volumes[(index // step_nw) % len(volumes)]
                source_id = f"piper:{voice.name}:phrase={phrase}:length_scale={length_scale}:noise_scale={noise_scale}:noise_w_scale={noise_w_scale}:volume={volume}:clip={index}"
                speaker_id = voice.name
                voice_name = voice.name
                backend_name = "piper"
                notes = f"Synthetic TTS {args.label}; engine=piper; phrase={phrase}"
                rate = None
                voice_slug = voice.name.replace("/", "_").replace(" ", "_")
                prefix = args.filename_prefix or f"{args.label}_piper_"
                output_path = output_dir / f"{prefix}{voice_slug}_{index:04d}.wav"
                generate_with_piper(phrase, voice, length_scale, noise_scale, noise_w_scale, volume, output_path)

            split = args.split if args.split != "auto" else deterministic_split(source_id)
            rel_path = f"{args.path_prefix.rstrip('/')}/{output_path.name}" if args.path_prefix else output_path.name
            rows.append(
                {
                    "path": rel_path,
                    "label": args.label,
                    "split": split,
                    "source_id": source_id,
                    "speaker_id": speaker_id,
                    "phrase": phrase,
                    "backend": backend_name,
                    "voice": voice_name,
                    "rate": rate,
                    "volume": volume,
                    "length_scale": length_scale,
                    "noise_scale": noise_scale,
                    "noise_w_scale": noise_w_scale,
                    "license": args.license,
                    "source_url": args.source_url,
                    "acquisition_method": "synthetic_tts",
                    "notes": notes,
                }
            )
            print(f"generated {index + 1}/{args.count}: {output_path.name} ({split})")
        except Exception as exc:
            failures.append((index, str(exc)))
            print(f"failed {index + 1}/{args.count}: {exc}")

    if not rows:
        raise SystemExit("No positive clips were generated.")

    with open(metadata_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote metadata: {metadata_path}")
    if failures:
        print(f"Failures: {len(failures)}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()
