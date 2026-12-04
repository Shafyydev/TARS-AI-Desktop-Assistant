"""Fixed offline speaker candidate; not a runtime activation or readiness check.

This recipe was selected after inspecting validation results. Fresh evaluation
is required before any conclusions about unseen recordings or deployment.
"""
import tempfile
import wave
from pathlib import Path

import numpy as np

from offline_personalized_verification import unit_vector
from offline_speaker_encoder import read_pcm16
from probe_speaker_robustness import variants
from validate_hey_tars_dataset import sha256_file
from validate_personalized_activation_dataset import parse_bool

TRAINING_SEED = 20271203


def _embed_samples(samples, encoder, path):
    signal = np.asarray(samples, dtype=np.float64)
    if signal.ndim != 1 or not signal.size or not np.isfinite(signal).all():
        raise ValueError("Expected finite mono audio.")
    pcm = np.rint(np.clip(signal, -.999, .999) * 32768).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(pcm.tobytes())
    return unit_vector(encoder(path))


def build_centroids(enrollment, encoder):
    """Build the fixed pair from ordered, verified target-speaker train clips."""
    if not enrollment:
        raise ValueError("Target enrollment cannot be empty.")
    for entry in enrollment:
        if (entry.get("split") != "train" or entry.get("speaker_id") != "s001"
                or entry.get("speaker_role") != "target" or parse_bool(entry.get("target_speaker")) is not True):
            raise ValueError("Enrollment must contain target-speaker training clips only.")
        if sha256_file(entry["audio_path"]) != entry.get("sha256"):
            raise ValueError("Enrollment audio hash mismatch.")
    if len({e["sha256"] for e in enrollment}) != len(enrollment):
        raise ValueError("Duplicate enrollment audio.")
    vectors = {name: [] for name in ("clean", "lowpass_2khz", "white_noise_6db_snr")}
    with tempfile.TemporaryDirectory(prefix="tars_candidate_") as folder:
        path = Path(folder) / "sample.wav"
        for index, entry in enumerate(enrollment):
            signals = variants(read_pcm16(entry["audio_path"]), TRAINING_SEED + index)
            for name in vectors:
                vectors[name].append(_embed_samples(signals[name], encoder, path))
    for entry in enrollment:
        if sha256_file(entry["audio_path"]) != entry["sha256"]:
            raise ValueError("Enrollment audio changed during inference.")
    means = {name: np.mean(values, axis=0) for name, values in vectors.items()}
    clean = unit_vector(means["clean"])
    quarter = unit_vector(.25 * means["clean"] + .375 * (means["lowpass_2khz"] + means["white_noise_6db_snr"]))
    return clean, quarter


def score_candidate(audio_path, expected_sha256, centroids, encoder):
    """Score one recorded clip; no activation, microphone, or threshold decision."""
    if sha256_file(audio_path) != expected_sha256:
        raise ValueError("Evaluation audio hash mismatch.")
    if len(centroids) != 2:
        raise ValueError("Expected exactly two enrollment centroids.")
    clean, quarter = (unit_vector(value) for value in centroids)
    with tempfile.TemporaryDirectory(prefix="tars_candidate_") as folder:
        vector = _embed_samples(read_pcm16(audio_path), encoder, Path(folder) / "sample.wav")
    if sha256_file(audio_path) != expected_sha256:
        raise ValueError("Evaluation audio changed during inference.")
    if vector.shape != clean.shape or vector.shape != quarter.shape:
        raise ValueError("Speaker embedding dimensions do not match enrollment.")
    return float(np.clip(max(np.dot(clean, vector), np.dot(quarter, vector)), -1, 1))
