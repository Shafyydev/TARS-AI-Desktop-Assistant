#!/usr/bin/env python3
"""Offline validation-only streaming diagnostic; not production or mic evidence."""
import argparse
import hashlib
import math
import tempfile
import wave
from pathlib import Path

import numpy as np

from offline_personalized_verification import load_collection, select_inputs, unit_vector
from offline_phrase_scorer import OfflinePhraseScorer, phrase_lock
from offline_speaker_encoder import OfflineSpeakerEncoder, model_lock, read_pcm16
from personalized_evaluation import write_new
from probe_personal_phrase_training import select_negatives
from probe_speaker_robustness import variants
from validate_hey_tars_dataset import sha256_file

RATE = 16000
CHUNK = 1280
WINDOW = 3 * RATE
COOLDOWN = RATE  # One second between counted phrase events, per source and model.


def validate_negative_isolation(negatives, household):
    if not negatives or any(e.get("split") != "validation" or e.get("label") != "negative" for e in negatives):
        raise ValueError("Only negative validation audio is permitted.")
    hashes = [e.get("sha256") for e in negatives]
    sources = [e.get("source_id") for e in negatives]
    if not all(hashes) or not all(sources) or len(set(hashes)) != len(hashes):
        raise ValueError("Negative audio is missing provenance or contains duplicates.")
    if set(hashes) & {e.get("sha256") for e in household} or set(sources) & {e.get("source_id") for e in household}:
        raise ValueError("Negative audio overlaps household evidence.")


def scan_audio(audio, predict, speaker_score, *, thresholds=(.1, .5), speaker_threshold=.55):
    """Count threshold crossings after three seconds of real, isolated source audio."""
    audio = np.asarray(audio)
    if audio.ndim != 1 or audio.dtype != np.int16 or not audio.size:
        raise ValueError("Expected a nonempty mono PCM16 stream.")
    if len(thresholds) != 2 or any(not math.isfinite(t) or not 0 <= t <= 1 for t in thresholds):
        raise ValueError("Invalid phrase thresholds.")
    if not math.isfinite(speaker_threshold) or not -1 <= speaker_threshold <= 1:
        raise ValueError("Invalid speaker threshold.")
    counts = [{"phrase_events": 0, "two_stage_events": 0} for _ in thresholds]
    active, last_event = [False, False], [-COOLDOWN, -COOLDOWN]
    for start in range(0, len(audio), CHUNK):
        end = min(start + CHUNK, len(audio))
        chunk = audio[start:end]
        if len(chunk) < CHUNK:
            chunk = np.pad(chunk, (0, CHUNK - len(chunk)))
        scores = predict(chunk)
        if len(scores) != 2 or any(not math.isfinite(s) or not 0 <= s <= 1 for s in scores):
            raise ValueError("Invalid model score.")
        triggers = []
        for index, (score, threshold) in enumerate(zip(scores, thresholds)):
            above = score >= threshold
            if above and not active[index] and end > WINDOW and end - last_event[index] >= COOLDOWN:
                triggers.append(index)
                counts[index]["phrase_events"] += 1
                last_event[index] = end
            active[index] = above
        if triggers:
            speaker = float(speaker_score(audio[end - WINDOW:end]))
            if not math.isfinite(speaker) or not -1 <= speaker <= 1:
                raise ValueError("Invalid speaker score.")
            if speaker >= speaker_threshold:
                for index in triggers:
                    counts[index]["two_stage_events"] += 1
    return {"audio_seconds": len(audio) / RATE, "eligible_seconds": max(0, len(audio) - WINDOW) / RATE,
            "baseline": counts[0], "candidate": counts[1]}


def read_complete_pcm16(path):
    with wave.open(str(path), "rb") as source:
        if (source.getframerate(), source.getnchannels(), source.getsampwidth(), source.getcomptype()) != (RATE, 1, 2, "NONE"):
            raise ValueError("Expected uncompressed mono 16 kHz PCM16 WAV.")
        count = source.getnframes()
        data = source.readframes(count)
    if len(data) != 2 * count:
        raise ValueError("WAV data is truncated.")
    return np.frombuffer(data, dtype="<i2")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training-manifest", required=True)
    parser.add_argument("--validation-manifest", action="append", required=True)
    parser.add_argument("--negative-validation-manifest", action="append", required=True)
    parser.add_argument("--limit-per-manifest", type=int, default=100)
    parser.add_argument("--phrase-model", required=True)
    parser.add_argument("--candidate-head", required=True, type=Path)
    parser.add_argument("--candidate-sha256", required=True)
    parser.add_argument("--speaker-model-dir", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.limit_per_manifest < 1:
        parser.error("Choose a new private output and a positive limit.")
    source_hash = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    dependency_names = ("probe_speaker_robustness.py", "probe_personal_phrase_training.py",
                        "offline_personalized_verification.py", "offline_phrase_scorer.py", "offline_speaker_encoder.py")
    dependencies = {name: sha256_file(Path(__file__).with_name(name)) for name in dependency_names}
    manifest_paths = [Path(args.training_manifest), *(Path(p) for p in args.validation_manifest),
                      *(Path(p) for p in args.negative_validation_manifest)]
    manifests = {str(path.resolve()): sha256_file(path) for path in manifest_paths}
    head_hash = sha256_file(args.candidate_head)
    if head_hash != args.candidate_sha256.lower():
        parser.error("Experimental candidate head hash does not match.")
    with np.load(args.candidate_head, allow_pickle=False) as values:
        weights = {key: values[key].copy() for key in ("mean", "scale", "0.weight", "0.bias", "2.weight", "2.bias")}
    expected = {"mean": (1536,), "scale": (1536,), "0.weight": (32, 1536), "0.bias": (32,),
                "2.weight": (1, 32), "2.bias": (1,)}
    if any(weights[k].shape != shape or not np.isfinite(weights[k]).all() for k, shape in expected.items()) or np.any(weights["scale"] <= 0):
        parser.error("Experimental candidate head has invalid data.")
    training = load_collection(args.training_manifest)
    validation = sum((load_collection(path) for path in args.validation_manifest), [])
    if any(e.get("split") != "train" for e in training) or any(e.get("split") != "validation" for e in validation):
        parser.error("Only training enrollment and validation clips are permitted.")
    enrollment, _ = select_inputs(training, validation, "validation")
    negatives = [entry for path in args.negative_validation_manifest
                 for entry in select_negatives(path, "validation", limit=args.limit_per_manifest)]
    validate_negative_isolation(negatives, training + validation)
    import torch
    torch.set_num_threads(2)
    encoder = OfflineSpeakerEncoder(args.speaker_model_dir)
    scorer = OfflinePhraseScorer(args.phrase_model)
    with tempfile.TemporaryDirectory(prefix="tars_background_probe_") as folder:
        temp = Path(folder) / "sample.wav"

        def embed(pcm):
            with wave.open(str(temp), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(RATE)
                output.writeframes(np.asarray(pcm, dtype="<i2").tobytes())
            return unit_vector(encoder(temp))

        groups = {name: [] for name in ("clean", "lowpass_2khz", "white_noise_6db_snr")}
        for index, entry in enumerate(enrollment):
            if sha256_file(entry["audio_path"]) != entry["sha256"]:
                raise ValueError("Enrollment audio changed.")
            for name, signal in variants(read_pcm16(entry["audio_path"]), 20271203 + index).items():
                groups[name].append(embed(np.rint(np.clip(signal, -.999, .999) * 32768).astype("<i2")))
        means = {name: np.mean(values, axis=0) for name, values in groups.items()}
        clean = unit_vector(means["clean"])
        quarter = unit_vector(.25 * means["clean"] + .375 * (means["lowpass_2khz"] + means["white_noise_6db_snr"]))

        def speaker_score(pcm):
            vector = embed(pcm)
            return float(np.clip(max(np.dot(clean, vector), np.dot(quarter, vector)), -1, 1))

        rows = []
        for index, entry in enumerate(negatives):
            if sha256_file(entry["audio_path"]) != entry["sha256"]:
                raise ValueError("Negative source changed before scoring.")
            audio = read_complete_pcm16(entry["audio_path"])
            scorer._reset()
            frame_index = [0]

            def predict(chunk):
                prediction = scorer.model.predict(chunk)
                baseline = float(prediction[scorer.name])
                experimental = 0.
                if frame_index[0] >= 5:
                    x = scorer.model.preprocessor.get_features(16)
                    if x.shape != (1, 16, 96) or not np.isfinite(x).all():
                        raise ValueError("Unexpected phrase feature shape or values.")
                    x = (x.reshape(1, -1) - weights["mean"]) / weights["scale"]
                    z = np.maximum(x @ weights["0.weight"].T + weights["0.bias"], 0) @ weights["2.weight"].T + weights["2.bias"]
                    experimental = float(1 / (1 + np.exp(-np.clip(float(z[0, 0]), -80, 80))))
                frame_index[0] += 1
                return baseline, experimental

            try:
                result = scan_audio(audio, predict, speaker_score)
            finally:
                scorer._reset()
            if sha256_file(entry["audio_path"]) != entry["sha256"]:
                raise ValueError("Negative source changed during scoring.")
            rows.append({"sha256": entry["sha256"], "source_id": entry["source_id"], **result})
            if (index + 1) % 10 == 0:
                print(f"Streamed {index + 1}/{len(negatives)} validation recordings", flush=True)
    for entry in enrollment:
        if sha256_file(entry["audio_path"]) != entry["sha256"]:
            raise ValueError("Enrollment audio changed during scoring.")
    if sha256_file(args.candidate_head) != head_hash or hashlib.sha256(Path(__file__).read_bytes()).hexdigest() != source_hash:
        raise ValueError("Model or source changed during scoring.")
    if any(sha256_file(Path(__file__).with_name(name)) != digest for name, digest in dependencies.items()):
        raise ValueError("A diagnostic dependency changed during scoring.")
    if any(sha256_file(path) != digest for path, digest in manifests.items()):
        raise ValueError("A manifest changed during scoring.")
    eligible = sum(row["eligible_seconds"] for row in rows)
    if eligible <= 0:
        raise ValueError("No eligible real audio after per-file warm-up.")
    summary = {name: {key: sum(row[name][key] for row in rows) for key in ("phrase_events", "two_stage_events")}
               for name in ("baseline", "candidate")}
    report = {"report_type": "personalized_background_validation_exploration", "split": "validation",
              "source_sha256": source_hash, "candidate_sha256": head_hash, "phrase_model": phrase_lock(),
              "dependency_source_sha256": dependencies, "manifest_sha256": manifests,
              "runtime_versions": {"numpy": np.__version__, "torch": torch.__version__},
              "speaker_model": model_lock(), "thresholds": {"baseline": .1, "candidate": .5, "speaker": .55},
              "speaker_rule": "validation-selected maximum of clean and quarter-clean centroids",
              "source_count": len(rows), "audio_seconds": sum(row["audio_seconds"] for row in rows),
              "eligible_seconds": eligible, "per_source_warmup_seconds": 3, "cooldown_seconds": 1,
              "event_definition": "per-model rising crossings with one-second cooldown; speaker checks use preceding three real seconds",
              "source_boundaries": "model and event state reset per WAV; no artificial gap time included",
              "partial_terminal_frame": "zero padded for inference; duration and speaker windows use real samples only",
              "summary": summary, "sources": rows, "validation_selected": True, "test_clips_consumed": False,
              "independent_evidence": False, "production_false_activations_per_hour": None,
              "runtime_enable_allowed": False, "activation_readiness_established": False}
    write_new(args.output, report)
    import json
    print(json.dumps({"audio_seconds": report["audio_seconds"], "eligible_seconds": eligible, "summary": summary}, indent=2))
    print(f"Private local report: {args.output}")


if __name__ == "__main__":
    main()
