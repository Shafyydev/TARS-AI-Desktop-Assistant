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
# Fixed in advance; the remaining weight is divided equally between the two
# synthetic views. This is an exploratory comparison, not threshold selection.
CLEAN_WEIGHTS = {"0": 0., "0.25": .25, "one_third": 1 / 3,
                 "0.5": .5, "0.75": .75, "0.9": .9, "1": 1.}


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

        enrollment_vectors = {name: [] for name in VARIANTS}
        for index, entry in enumerate(enrollment):
            transformed = variants(read_pcm16(entry["audio_path"]), 20271203 + index)
            embeds = {name: embed(value) for name, value in transformed.items()}
            for name in VARIANTS:
                enrollment_vectors[name].append(embeds[name])
        averages = {name: np.mean(enrollment_vectors[name], axis=0) for name in VARIANTS}
        centroids = {name: unit_vector(weight * averages["clean"] + (1 - weight) * .5 *
                     (averages["lowpass_2khz"] + averages["white_noise_6db_snr"]))
                     for name, weight in CLEAN_WEIGHTS.items()}
        rows = []
        for index, entry in enumerate(heldout):
            transformed = variants(read_pcm16(entry["audio_path"]), 20261203 + index)
            for name, value in transformed.items():
                embedding = embed(value)
                weighted_scores = {key: float(np.clip(np.dot(centroid, embedding), -1, 1))
                                   for key, centroid in centroids.items()}
                rows.append({"speaker_id": entry["speaker_id"], "sha256": entry["sha256"], "variant": name,
                             "clean_score": weighted_scores["1"],
                             "augmented_score": weighted_scores["one_third"], "weighted_scores": weighted_scores})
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
                "augmented_enrollment_passes": sum(r["augmented_score"] >= threshold for r in selected),
                "weighted_enrollment_passes": {key: sum(r["weighted_scores"][key] >= threshold for r in selected)
                                               for key in CLEAN_WEIGHTS},
                "exploratory_clean_or_quarter_passes": sum(max(r["weighted_scores"]["1"],
                    r["weighted_scores"]["0.25"]) >= threshold for r in selected)}
    return {"report_type": "speaker_robustness_validation_only", "speaker_threshold": threshold,
            "speaker_model": model_lock(), "training_seed": 20271203, "validation_seed": 20261203,
            "enrollment_recipe": "mean unit embeddings of clean, 2kHz low-pass and 6dB white-noise training clips",
            "clean_weights_compared": CLEAN_WEIGHTS, "validation_recipe_comparison": True,
            "ensemble_note": "clean OR quarter-clean was chosen after observing validation; exploratory only",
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
