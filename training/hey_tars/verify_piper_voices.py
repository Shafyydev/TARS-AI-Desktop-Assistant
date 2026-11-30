#!/usr/bin/env python3
"""Preflight check: verify all required Piper voice files are present and non-empty."""

import argparse
import sys
from pathlib import Path

APPROVED_VOICES = [
    "en_US-joe-medium",
    "en_US-mike-medium",
    "en_US-sam-medium",
    "en_US-hifi_tts_92-medium",
    "en_US-kristin-medium",
    "en_US-kathleen-medium",
    "en_US-john-medium",
    "en_US-norman-medium",
    "en_US-ljspeech-medium",
    "en_GB-cori-high",
]


def main():
    parser = argparse.ArgumentParser(description="Verify Piper voice files are present.")
    parser.add_argument("--voice-dir", required=True, help="Directory containing Piper voice files.")
    parser.add_argument("--voices", default=",".join(APPROVED_VOICES), help="Comma-separated voice names.")
    args = parser.parse_args()

    voice_dir = Path(args.voice_dir).resolve()
    if not voice_dir.is_dir():
        print(f"ERROR: voice directory does not exist: {voice_dir}", file=sys.stderr)
        raise SystemExit(1)

    voices = [v.strip() for v in args.voices.split(",") if v.strip()]
    missing = []
    for voice in voices:
        model_path = voice_dir / f"{voice}.onnx"
        config_path = voice_dir / f"{voice}.onnx.json"
        if not model_path.is_file() or model_path.stat().st_size == 0:
            missing.append(f"{voice}: missing or empty {model_path.name}")
        if not config_path.is_file() or config_path.stat().st_size == 0:
            missing.append(f"{voice}: missing or empty {config_path.name}")

    if missing:
        print("ERROR: required Piper voice files are missing:", file=sys.stderr)
        for item in missing:
            print(f"  - {item}", file=sys.stderr)
        print(f"Voice directory: {voice_dir}", file=sys.stderr)
        raise SystemExit(1)

    print(f"Verified {len(voices)} Piper voices in {voice_dir}")


if __name__ == "__main__":
    main()
