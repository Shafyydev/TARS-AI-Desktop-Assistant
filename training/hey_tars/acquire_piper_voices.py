#!/usr/bin/env python3
"""Acquire approved Piper TTS voice models and record their license metadata."""

import argparse
import hashlib
import json
import time
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

APPROVED_VOICES = {
    "en_US-joe-medium": {
        "license": "CC0",
        "source_url": "https://github.com/OHF-Voice/voice-datasets",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/joe/medium/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "rdh (CC0)",
    },
    "en_US-mike-medium": {
        "license": "CC0",
        "source_url": "https://github.com/OHF-Voice/voice-datasets",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/mike/medium/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "rdh (CC0)",
    },
    "en_US-sam-medium": {
        "license": "Apache-2.0",
        "source_url": "https://github.com/Sam-Accenture-Non-Binary-Voice/non-binary-voice-files",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/sam/medium/MODEL_CARD",
        "attribution": "Retain Apache 2.0 notice",
        "training_chain": "rdh (CC0)",
    },
    "en_US-hifi_tts_92-medium": {
        "license": "CC BY 4.0",
        "source_url": "https://www.openslr.org/109/",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/hifi_tts_92/medium/MODEL_CARD",
        "attribution": "Credit Hi-Fi Multi-Speaker English TTS Dataset and Cori Samuel",
        "training_chain": "trained from scratch on Hi-Fi TTS",
    },
    "en_US-kristin-medium": {
        "license": "Public domain",
        "source_url": "https://librivox.org",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/kristin/medium/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "trained from scratch on LibriVox recordings",
    },
    "en_US-kathleen-medium": {
        "license": "CC0 / CC BY 4.0 base (Hi-Fi TTS)",
        "source_url": "https://github.com/OHF-Voice/voice-datasets",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/kathleen/medium/MODEL_CARD",
        "attribution": "Credit Hi-Fi Multi-Speaker English TTS Dataset and Cori Samuel",
        "training_chain": "finetuned from en_US-hifi_tts_92-medium (CC BY 4.0) with CC0 dataset",
    },
    "en_US-john-medium": {
        "license": "Public domain",
        "source_url": "https://librivox.org",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/john/medium/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "finetuned from Kristin (Public domain LibriVox recordings)",
    },
    "en_US-norman-medium": {
        "license": "Public domain",
        "source_url": "https://librivox.org",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/norman/medium/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "trained from scratch on LibriVox recordings",
    },
    "en_US-ljspeech-medium": {
        "license": "Public domain",
        "source_url": "https://keithito.com/LJ-Speech-Dataset/",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_US/ljspeech/medium/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "trained from scratch on LJ Speech (Public domain)",
    },
    "en_GB-cori-high": {
        "license": "Public domain",
        "source_url": "https://librivox.org",
        "model_card_url": "https://huggingface.co/rhasspy/piper-voices/raw/main/en/en_GB/cori/high/MODEL_CARD",
        "attribution": "None required",
        "training_chain": "trained from scratch on LibriVox recordings (UK English)",
    },
}

REJECTED_VOICES = {
    "en_US-libritts_r-medium": "Fine-tuned from lessac; lessac training chain is not commercially permissible.",
    "en_US-lessac-medium": "Lessac corpus is research-only/non-commercial.",
    "en_US-hfc_female-medium": "CC BY-NC-SA.",
    "en_US-hfc_male-medium": "CC BY-NC-SA.",
}


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _valid_voice_files(output_dir, voice):
    model_path = output_dir / f"{voice}.onnx"
    config_path = output_dir / f"{voice}.onnx.json"
    return (
        model_path.is_file()
        and config_path.is_file()
        and model_path.stat().st_size > 0
        and config_path.stat().st_size > 0
    )


def _all_voices_present(output_dir, voices):
    return all(_valid_voice_files(output_dir, voice) for voice in voices)


def main():
    parser = argparse.ArgumentParser(description="Acquire approved Piper TTS voices.")
    parser.add_argument("--output-dir", help="Directory for voice models.")
    parser.add_argument("--voices", default="en_US-joe-medium,en_US-mike-medium", help="Comma-separated approved voice names.")
    parser.add_argument("--list", action="store_true", help="List approved and rejected voices.")
    parser.add_argument("--force", action="store_true", help="Re-download even if valid voice files already exist.")
    args = parser.parse_args()

    if args.list:
        print("APPROVED:")
        for voice, info in APPROVED_VOICES.items():
            print(f"  {voice}: {info['license']}")
        print("REJECTED:")
        for voice, reason in REJECTED_VOICES.items():
            print(f"  {voice}: {reason}")
        return

    if args.output_dir is None:
        raise SystemExit("--output-dir is required unless --list is used")
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    voices = [voice.strip() for voice in args.voices.split(",") if voice.strip()]
    unknown = [voice for voice in voices if voice not in APPROVED_VOICES]
    if unknown:
        raise SystemExit(f"Unknown or unapproved voices: {', '.join(unknown)}")

    if args.force or not _all_voices_present(output_dir, voices):
        subprocess.run(
            [sys.executable, "-m", "piper.download_voices", *voices, "--data-dir", str(output_dir)],
            check=True,
        )

        for voice in voices:
            nested_models = list(output_dir.rglob(f"{voice}.onnx"))
            if not nested_models:
                raise SystemExit(f"Voice model not found after download: {voice}")
            nested_model = nested_models[0]
            nested_config = nested_model.with_suffix(".onnx.json")
            if not nested_config.is_file():
                raise SystemExit(f"Voice config not found after download: {voice}")
            model_path = output_dir / f"{voice}.onnx"
            config_path = output_dir / f"{voice}.onnx.json"
            for source, destination in ((nested_model, model_path), (nested_config, config_path)):
                if source.resolve() != destination.resolve():
                    for attempt in range(10):
                        try:
                            shutil.copyfile(source, destination)
                            break
                        except PermissionError:
                            if attempt == 9:
                                raise
                            time.sleep(0.5)
                    shutil.copystat(source, destination)
    else:
        print("All requested Piper voices already present; skipping download.")

    acquired = []
    for voice in voices:
        model_path = output_dir / f"{voice}.onnx"
        config_path = output_dir / f"{voice}.onnx.json"
        if not model_path.is_file() or not config_path.is_file():
            raise SystemExit(f"Voice files missing: {voice}")
        if model_path.stat().st_size == 0 or config_path.stat().st_size == 0:
            raise SystemExit(f"Voice files are empty: {voice}")
        acquired.append(
            {
                "voice": voice,
                "model_path": str(model_path),
                "config_path": str(config_path),
                "sha256": sha256_file(model_path),
                "license": APPROVED_VOICES[voice]["license"],
                "source_url": APPROVED_VOICES[voice]["source_url"],
                "model_card_url": APPROVED_VOICES[voice]["model_card_url"],
                "attribution": APPROVED_VOICES[voice]["attribution"],
                "training_chain": APPROVED_VOICES[voice]["training_chain"],
                "acquired_at_utc": datetime.now(timezone.utc).isoformat(),
            }
        )

    manifest_path = output_dir / "piper_voice_acquisition.json"
    with open(manifest_path, "w", encoding="utf-8") as handle:
        json.dump({"approved_voices": acquired}, handle, indent=2)
        handle.write("\n")
    print(f"Acquired {len(acquired)} approved Piper voices.")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
