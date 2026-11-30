#!/usr/bin/env python3
"""Generate licensed confusable and partial-phrase negative speech clips using approved Piper voices."""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from acquire_piper_voices import APPROVED_VOICES
from feature_windowing import DEFAULT_CONFUSABLE_PHRASES
from generate_positive_samples import deterministic_split, generate_with_piper


def build_confusable_phrase_list(extra_phrases: str = "") -> List[str]:
    """Return all required confusable and partial phrases plus any caller additions."""
    phrases = list(DEFAULT_CONFUSABLE_PHRASES)
    for raw in (extra_phrases or "").split("|"):
        cleaned = raw.strip()
        if cleaned and cleaned.lower() not in {p.lower() for p in phrases}:
            phrases.append(cleaned)
    return phrases


def resolve_voice_split_map(
    voices: List[str],
    train_voices: str = "",
    val_voices: str = "",
    test_voices: str = "",
) -> Dict[str, str]:
    """Map voice names cleanly to {train, validation, test} or 'auto' if unsplit."""
    mapping: Dict[str, str] = {}
    for split_name, raw in (("train", train_voices), ("validation", val_voices), ("test", test_voices)):
        for v in (raw or "").split(","):
            name = v.strip()
            if name:
                if name in mapping and mapping[name] != split_name:
                    raise ValueError(f"Voice '{name}' assigned to multiple splits ({mapping[name]} and {split_name}).")
                mapping[name] = split_name
    for v in voices:
        mapping.setdefault(v, "auto")
    return mapping


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate confusable negative speech clips with approved Piper voices.")
    parser.add_argument("--voice-dir", required=True, help="Directory containing approved Piper .onnx voices.")
    parser.add_argument("--output-dir", required=True, help="Directory to write generated WAVs.")
    parser.add_argument("--voices", default=",".join(sorted(APPROVED_VOICES)), help="Comma-separated approved Piper voices.")
    parser.add_argument("--train-voices", default="", help="Optional comma-separated voices pinned to train split.")
    parser.add_argument("--val-voices", default="", help="Optional comma-separated voices pinned to validation split.")
    parser.add_argument("--test-voices", default="", help="Optional comma-separated voices pinned to test split.")
    parser.add_argument("--clips-per-voice", type=int, default=40, help="Number of confusable clips to synthesize per voice.")
    parser.add_argument("--extra-phrases", default="", help="Optional pipe-separated additional confusable phrases.")
    parser.add_argument("--length-scales", default="0.85,1.0,1.15")
    parser.add_argument("--volumes", default="0.75,0.9,1.05")
    parser.add_argument("--metadata-csv", required=True, help="Output CSV path.")
    parser.add_argument("--manifest", help="Optional output manifest JSON path.")
    args = parser.parse_args()

    voice_dir = Path(args.voice_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    voices = [v.strip() for v in args.voices.split(",") if v.strip()]
    unapproved = [v for v in voices if v not in APPROVED_VOICES]
    if unapproved:
        raise SystemExit(f"Refusing unapproved or non-commercial Piper voice(s): {', '.join(unapproved)}")

    phrases = build_confusable_phrase_list(args.extra_phrases)
    length_scales = [float(x.strip()) for x in args.length_scales.split(",") if x.strip()]
    volumes = [float(x.strip()) for x in args.volumes.split(",") if x.strip()]
    split_map = resolve_voice_split_map(voices, args.train_voices, args.val_voices, args.test_voices)

    rows = []
    for voice_name in voices:
        model_path = voice_dir / f"{voice_name}.onnx"
        if not model_path.is_file():
            raise SystemExit(f"Approved Piper voice file missing: {model_path}")
        voice_info = APPROVED_VOICES[voice_name]
        forced_split = split_map[voice_name]
        voice_slug = voice_name.replace("/", "_").replace(" ", "_")

        for idx in range(args.clips_per_voice):
            phrase = phrases[idx % len(phrases)]
            step_p = len(phrases)
            length_scale = length_scales[(idx // step_p) % len(length_scales)]
            volume = volumes[(idx // (step_p * len(length_scales))) % len(volumes)]
            source_id = (
                f"confusable_piper:{voice_name}:phrase={phrase}:"
                f"length_scale={length_scale}:volume={volume}:clip={idx}"
            )
            split = forced_split if forced_split != "auto" else deterministic_split(source_id)
            out_wav = output_dir / split / f"negative_confusable_{voice_slug}_{idx:04d}.wav"
            out_wav.parent.mkdir(parents=True, exist_ok=True)
            generate_with_piper(
                text=phrase,
                model_path=model_path,
                length_scale=length_scale,
                noise_scale=0.667,
                noise_w_scale=0.8,
                volume=volume,
                output_path=out_wav,
            )
            rel_path = f"{split}/{out_wav.name}"
            rows.append(
                {
                    "path": rel_path,
                    "label": "negative",
                    "split": split,
                    "source_id": source_id,
                    "speaker_id": voice_name,
                    "phrase": phrase,
                    "backend": "piper",
                    "voice": voice_name,
                    "volume": volume,
                    "length_scale": length_scale,
                    "license": voice_info["license"],
                    "source_url": voice_info["source_url"],
                    "acquisition_method": "synthetic_confusable_tts",
                    "notes": f"Confusable negative phrase='{phrase}'; voice={voice_name}",
                }
            )

    metadata_path = Path(args.metadata_csv).resolve()
    metadata_path.parent.mkdir(parents=True, exist_ok=True)
    with open(metadata_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Generated {len(rows)} confusable negative clips covering {len(phrases)} phrases -> {metadata_path}")

    if args.manifest:
        manifest_path = Path(args.manifest).resolve()
        subprocess.run(
            [
                sys.executable,
                str(HERE / "prepare_hey_tars_dataset.py"),
                "--input-dir",
                str(output_dir),
                "--metadata-csv",
                str(metadata_path),
                "--output",
                str(manifest_path),
                "--dataset-name",
                "hey_tars_confusable_negatives",
                "--version",
                "1.0.0",
                "--baseline-commit",
                "3a23346",
            ],
            check=True,
        )
        subprocess.run(
            [
                sys.executable,
                str(HERE / "validate_hey_tars_dataset.py"),
                "--manifest",
                str(manifest_path),
                "--min-test-positives",
                "0",
                "--min-test-negatives",
                "0",
                "--require-license",
            ],
            check=True,
        )
        print(f"Confusable negative manifest: {manifest_path}")


if __name__ == "__main__":
    main()
