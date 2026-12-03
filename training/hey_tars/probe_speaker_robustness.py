#!/usr/bin/env python3
"""Compare fixed speaker enrollment recipes on validation audio only.

This is an offline diagnostic, not an activation policy or production gate.
Reports contain private voice-derived scores and must remain outside Git.
"""
import argparse
import hashlib
import tempfile
import wave
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

from offline_personalized_verification import load_collection, select_inputs, unit_vector
from offline_speaker_encoder import OfflineSpeakerEncoder, model_lock, read_pcm16
from personalized_evaluation import write_new
from validate_hey_tars_dataset import sha256_file

VARIANTS = ("clean", "lowpass_2khz", "white_noise_6db_snr")
SPEAKERS = ("s001", "s002", "s003")


def variants(samples, seed):
    signal = np.asarray(samples, dtype=np.float64)
    if signal.ndim != 1 or not signal.size or not np.isfinite(signal).all():
        raise ValueError("Expected finite, nonempty mono audio.")
    rms = float(np.sqrt(np.mean(signal ** 2)))
    noise = np.random.default_rng(seed).normal(0, rms / (10 ** (6 / 20)), size=signal.size)
    return {"clean": signal, "lowpass_2khz": sosfilt(butter(4, 2000, fs=16000, output="sos"), signal),
            "white_noise_6db_snr": signal + noise}


def experiment(training, evaluation, encoder, threshold=.55):
    source_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if not np.isfinite(threshold) or not -1 <= threshold <= 1:
        raise ValueError("Speaker threshold must be finite and between -1 and 1.")
    if not training or any(e.get("split") != "train" for e in training):
        raise ValueError("All training inputs must be training clips.")
    if not evaluation or any(e.get("split") != "validation" for e in evaluation):
        raise ValueError("Only validation clips may be used; test clips are forbidden.")
    enrollment, heldout = select_inputs(training, evaluation, "validation")
    if not set(SPEAKERS).issubset({e["speaker_id"] for e in heldout}):
        raise ValueError("Validation must include all three household speakers.")
    for entry in enrollment + heldout:
        if sha256_file(entry["audio_path"]) != entry["sha256"]:
            raise ValueError("Source audio does not match its manifest.")
    with tempfile.TemporaryDirectory(prefix="tars_speaker_probe_") as folder:
        path = Path(folder) / "sample.wav"

        def embed(signal):
            pcm = np.rint(np.clip(signal, -.999, .999) * 32768).astype("<i2")
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(16000)
                output.writeframes(pcm.tobytes())
            return unit_vector(encoder(path))

        clean_vectors, augmented_vectors = [], []
        for index, entry in enumerate(enrollment):
            transformed = variants(read_pcm16(entry["audio_path"]), 20271203 + index)
            embeds = {name: embed(value) for name, value in transformed.items()}
            clean_vectors.append(embeds["clean"])
            augmented_vectors.extend(embeds.values())
        clean_centroid = unit_vector(np.mean(clean_vectors, axis=0))
        augmented_centroid = unit_vector(np.mean(augmented_vectors, axis=0))
        rows = []
        for index, entry in enumerate(heldout):
            transformed = variants(read_pcm16(entry["audio_path"]), 20261203 + index)
            for name, value in transformed.items():
                embedding = embed(value)
                rows.append({"speaker_id": entry["speaker_id"], "sha256": entry["sha256"], "variant": name,
                             "clean_score": float(np.clip(np.dot(clean_centroid, embedding), -1, 1)),
                             "augmented_score": float(np.clip(np.dot(augmented_centroid, embedding), -1, 1))})
            if (index + 1) % 20 == 0:
                print(f"Checked {index + 1}/{len(heldout)} validation clips", flush=True)
    for entry in enrollment + heldout:
        if sha256_file(entry["audio_path"]) != entry["sha256"]:
            raise ValueError("Source audio changed during the experiment.")
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != source_hash:
        raise ValueError("Experiment source changed while scoring; no report was written.")
    summary = {}
    for variant in VARIANTS:
        summary[variant] = {}
        for speaker in SPEAKERS:
            selected = [r for r in rows if r["variant"] == variant and r["speaker_id"] == speaker]
            summary[variant][speaker] = {"clips": len(selected),
                "clean_enrollment_passes": sum(r["clean_score"] >= threshold for r in selected),
                "augmented_enrollment_passes": sum(r["augmented_score"] >= threshold for r in selected)}
    return {"report_type": "speaker_robustness_validation_only", "speaker_threshold": threshold,
            "speaker_model": model_lock(), "training_seed": 20271203, "validation_seed": 20261203,
            "enrollment_recipe": "mean unit embeddings of clean, 2kHz low-pass and 6dB white-noise training clips",
            "source_sha256": source_hash,
            "enrollment_evidence": [{key: e[key] for key in ("sha256", "source_id", "session_id", "speaker_id")}
                                    for e in enrollment],
            "validation_evidence": [{key: e[key] for key in ("sha256", "source_id", "session_id", "speaker_id")}
                                    for e in heldout],
            "test_clips_consumed": False, "synthetic_distortions": True, "threshold_tuning_performed": False,
            "runtime_enable_allowed": False, "activation_readiness_established": False,
            "summary": summary, "scores": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-manifest", required=True)
    parser.add_argument("--validation-manifest", action="append", required=True)
    parser.add_argument("--speaker-model-dir", required=True)
    parser.add_argument("--threshold", type=float, default=.55)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists; choose a new private report path.")
    training = load_collection(args.training_manifest)
    evaluation = sum((load_collection(path) for path in args.validation_manifest), [])
    if any(e.get("split") != "validation" for e in evaluation):
        parser.error("Only validation clips may be used; test clips are forbidden.")
    import json
    import torch
    torch.set_num_threads(2)
    result = experiment(training, evaluation, OfflineSpeakerEncoder(args.speaker_model_dir), args.threshold)
    write_new(args.output, result)
    print(json.dumps(result["summary"], indent=2))
    print(f"Private local report: {args.output}")


if __name__ == "__main__":
    main()
