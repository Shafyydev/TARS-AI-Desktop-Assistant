#!/usr/bin/env python3
"""Create reproducible augmented positive variants from clean positive clips."""

import argparse
import csv
import hashlib
import math
import os
import wave
from pathlib import Path

import numpy as np
from scipy import signal


def read_wav(path):
    with wave.open(str(path), "rb") as handle:
        if handle.getframerate() != 16000 or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV")
        frames = handle.readframes(handle.getnframes())
        sample_rate = handle.getframerate()
    return np.frombuffer(frames, dtype=np.int16).astype(np.float64), sample_rate


def write_wav(path, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(clipped.tobytes())


def lowpass(audio, cutoff_hz):
    nyquist = 8000.0
    normalized = min(0.99, cutoff_hz / nyquist)
    b, a = signal.butter(4, normalized, btype="low")
    return signal.filtfilt(b, a, audio)


def highpass(audio, cutoff_hz):
    nyquist = 8000.0
    normalized = min(0.99, cutoff_hz / nyquist)
    b, a = signal.butter(4, normalized, btype="high")
    return signal.filtfilt(b, a, audio)


def add_noise(audio, snr_db, rng):
    signal_power = np.mean(audio ** 2)
    if signal_power <= 0:
        return audio
    noise_power = signal_power / (10 ** (snr_db / 10.0))
    noise = rng.normal(0.0, math.sqrt(noise_power), size=audio.shape)
    return audio + noise


def reverb(audio, rng):
    length = min(len(audio), 4800)
    decay = np.exp(-np.arange(length) / 800.0)
    impulse = rng.normal(0.0, 0.02, length) * decay
    convolved = signal.fftconvolve(audio, impulse, mode="full")[: len(audio)]
    return 0.75 * audio + 0.25 * convolved


def silence_offset(audio, rng):
    """Prepend/append variable low-level room tone so speech onset shifts across the 2s window."""
    pre_samples = int(rng.integers(1600, 7200))   # 100ms - 450ms leading offset
    post_samples = int(rng.integers(800, 3200))   # 50ms - 200ms trailing offset
    pre = rng.normal(0.0, 18.0, size=pre_samples)
    post = rng.normal(0.0, 18.0, size=post_samples)
    shifted = np.concatenate([pre, audio, post])
    # Trim excess only from trailing pad if over 30000 samples (leave speech + jitter intact)
    if len(shifted) > 30400:
        shifted = shifted[:30400]
    return shifted


def time_scale(audio, rate):
    """Adjust speaking rate without changing sample rate."""
    if rate <= 0 or len(audio) < 32:
        return audio
    new_len = max(32, int(round(len(audio) / rate)))
    return signal.resample(audio, new_len)


def augment(audio, variant, rng):
    mode = variant % 8
    if mode == 0:
        gained = audio * 1.15
        return add_noise(gained, 20.0, rng), "gain+noise", "gain=+1.4dB, white noise SNR=20dB"
    if mode == 1:
        reverberated = reverb(audio, rng)
        return add_noise(reverberated, 25.0, rng), "reverb+noise", "exponential reverb, white noise SNR=25dB"
    if mode == 2:
        filtered = lowpass(audio, 3500.0)
        return filtered * 0.9, "lowpass+gain", "4th-order lowpass 3.5kHz, gain=-0.9dB"
    if mode == 3:
        filtered = highpass(audio, 250.0)
        return add_noise(filtered * 1.05, 22.0, rng), "highpass+noise", "4th-order highpass 250Hz, white noise SNR=22dB"
    if mode == 4:
        shifted = silence_offset(audio, rng)
        return add_noise(shifted, 24.0, rng), "silence_offset+ambient", "variable silence pre/post offset, room noise"
    if mode == 5:
        faster = time_scale(audio, 1.07)
        return add_noise(faster * 0.92, 23.0, rng), "tempo_fast+noise", "1.07x cadence, gain=-0.7dB, SNR=23dB"
    if mode == 6:
        slower = time_scale(audio, 0.92)
        return add_noise(reverb(slower, rng), 24.0, rng), "tempo_slow+reverb", "0.92x cadence, exponential reverb, SNR=24dB"
    mic = lowpass(highpass(audio, 280.0), 3600.0)
    return add_noise(silence_offset(mic, rng), 18.0, rng), "mic_bandpass+offset+noise", "280-3600Hz mic bandpass, offset, SNR=18dB"


def main():
    parser = argparse.ArgumentParser(description="Augment clean positive wake-word clips.")
    parser.add_argument("--input-dir", required=True, help="Directory containing clean WAV files.")
    parser.add_argument("--metadata-csv", required=True, help="Clean metadata CSV.")
    parser.add_argument("--output-dir", required=True, help="Output directory for augmented WAV files.")
    parser.add_argument("--variants", type=int, default=4, help="Number of augmented variants per clean clip.")
    parser.add_argument("--seed", type=int, default=20261130, help="Deterministic random seed.")
    parser.add_argument("--path-prefix", default="", help="Prefix for output paths in metadata.")
    args = parser.parse_args()

    if args.variants <= 0:
        raise SystemExit("--variants must be positive")

    input_dir = Path(args.input_dir).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    with open(args.metadata_csv, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        clean_rows = list(reader)
        fieldnames = reader.fieldnames or []
    if not clean_rows:
        raise SystemExit("Clean metadata contains no rows.")

    rng = np.random.default_rng(args.seed)
    rows = []
    for clean_row in clean_rows:
        clean_path = input_dir / clean_row["path"]
        audio, sample_rate = read_wav(clean_path)
        source_id = clean_row.get("source_id") or clean_row.get("path")
        for variant in range(args.variants):
            augmented, augmentation, parameters = augment(audio, variant, rng)
            clean_stem = Path(clean_row["path"]).stem
            filename = f"{clean_stem}_aug_{variant}.wav"
            output_path = output_dir / filename
            write_wav(output_path, augmented)
            relative_path = filename
            if args.path_prefix:
                relative_path = str(Path(args.path_prefix) / filename).replace("\\", "/")
            rows.append(
                {
                    "path": relative_path,
                    "label": "positive",
                    "split": clean_row["split"],
                    "source_id": source_id,
                    "speaker_id": clean_row.get("speaker_id", ""),
                    "phrase": clean_row.get("phrase", ""),
                    "backend": clean_row.get("backend", ""),
                    "voice": clean_row.get("voice", ""),
                    "rate": clean_row.get("rate", ""),
                    "volume": clean_row.get("volume", ""),
                    "variant_type": "augmented",
                    "source_clean_path": clean_row["path"],
                    "augmentation": augmentation,
                    "parameters": parameters,
                    "license": clean_row.get("license", ""),
                    "source_url": clean_row.get("source_url", ""),
                    "acquisition_method": "synthetic_augmentation",
                    "notes": f"Augmented from {clean_row['path']}; {parameters}",
                }
            )
            print(f"augmented {len(rows)}: {filename}")

    output_metadata = output_dir / "positive_augmented_metadata.csv"
    with open(output_metadata, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote augmented metadata: {output_metadata}")


if __name__ == "__main__":
    main()
