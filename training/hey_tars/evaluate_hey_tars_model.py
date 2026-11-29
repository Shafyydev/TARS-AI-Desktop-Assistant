#!/usr/bin/env python3
"""Evaluate an exported Hey TARS ONNX model on a validated dataset manifest."""

import argparse
import json
import wave
from pathlib import Path

import numpy as np
from openwakeword.model import Model


def read_wav(path):
    with wave.open(str(path), "rb") as handle:
        if handle.getframerate() != 16000 or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV")
        frames = handle.getnframes()
        sample_rate = handle.getframerate()
        data = handle.readframes(frames)
    audio = np.frombuffer(data, dtype=np.int16)
    return audio, sample_rate, len(audio) / sample_rate


def score_summary(values):
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        return {"count": 0}
    return {
        "count": int(arr.size),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "p90": float(np.percentile(arr, 90)),
        "p95": float(np.percentile(arr, 95)),
        "p99": float(np.percentile(arr, 99)),
    }


def event_activations(scores, threshold, cooldown_frames):
    events = 0
    last_event = -cooldown_frames
    active = False
    for index, score in enumerate(scores):
        if score >= threshold:
            if not active and index - last_event >= cooldown_frames:
                events += 1
                last_event = index
                active = True
        else:
            active = False
    return events


def main():
    parser = argparse.ArgumentParser(description="Evaluate a Hey TARS ONNX model.")
    parser.add_argument("--model", required=True, help="Path to hey_tars.onnx.")
    parser.add_argument("--manifest", required=True, help="Dataset manifest JSON.")
    parser.add_argument("--thresholds", default="0.1,0.25,0.5", help="Comma-separated thresholds.")
    parser.add_argument("--cooldown-seconds", type=float, default=1.0, help="Event cooldown in seconds.")
    parser.add_argument("--output", help="Output JSON path.")
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    entries = manifest.get("entries", [])
    if not entries:
        raise SystemExit("Manifest contains no entries.")

    model = Model(wakeword_models=[str(Path(args.model).resolve())], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    positive_entries = [e for e in entries if e.get("label") == "positive"]
    negative_entries = [e for e in entries if e.get("label") == "negative"]
    if not positive_entries or not negative_entries:
        raise SystemExit("Manifest must contain both positive and negative entries.")

    positive_clip_scores = []
    positive_frame_scores = []
    for entry in positive_entries:
        audio, sample_rate, duration = read_wav(manifest_path.parent / entry["path"])
        predictions = model.predict_clip(audio, padding=1)
        frame_scores = [float(pred.get(model_name, 0.0)) for pred in predictions]
        positive_frame_scores.extend(frame_scores)
        positive_clip_scores.append(float(np.max(frame_scores)) if frame_scores else 0.0)

    negative_frame_scores = []
    negative_durations = []
    # Add a one-second silence gap between files so events are not merged across
    # unrelated recordings while still measuring a continuous stream.
    gap = np.zeros(16000, dtype=np.int16)
    combined = []
    for entry in negative_entries:
        audio, sample_rate, duration = read_wav(manifest_path.parent / entry["path"])
        combined.append(audio)
        combined.append(gap)
        negative_durations.append(duration)
    combined_audio = np.concatenate(combined) if combined else np.array([], dtype=np.int16)
    negative_predictions = model.predict_clip(combined_audio, padding=1)
    negative_frame_scores = [float(pred.get(model_name, 0.0)) for pred in negative_predictions]
    negative_duration_seconds = sum(negative_durations) + len(negative_entries)

    cooldown_frames = max(1, int(args.cooldown_seconds / 0.08))
    thresholds = [float(x.strip()) for x in args.thresholds.split(",") if x.strip()]

    threshold_results = {}
    for threshold in thresholds:
        positive_detected = sum(1 for score in positive_clip_scores if score >= threshold)
        recall = positive_detected / len(positive_clip_scores)
        background_events = event_activations(negative_frame_scores, threshold, cooldown_frames)
        background_hours = negative_duration_seconds / 3600.0
        precision = (
            positive_detected / (positive_detected + background_events)
            if (positive_detected + background_events) > 0
            else 0.0
        )
        f1 = (
            2 * precision * recall / (precision + recall)
            if (precision + recall) > 0
            else 0.0
        )
        threshold_results[str(threshold)] = {
            "positive_clips": len(positive_clip_scores),
            "positive_detected": positive_detected,
            "recall": recall,
            "negative_duration_seconds": negative_duration_seconds,
            "negative_frames": len(negative_frame_scores),
            "negative_frame_fpr": float(np.mean(np.asarray(negative_frame_scores) >= threshold)),
            "negative_events": background_events,
            "negative_events_per_hour": background_events / background_hours if background_hours > 0 else 0.0,
            "precision_event_level": precision,
            "f1_event_level": f1,
        }

    result = {
        "model": str(Path(args.model).resolve()),
        "manifest": str(manifest_path),
        "baseline_commit": manifest.get("baseline_commit"),
        "inference_framework": "onnx",
        "cooldown_seconds": args.cooldown_seconds,
        "positive_clip_score_summary": score_summary(positive_clip_scores),
        "positive_frame_score_summary": score_summary(positive_frame_scores),
        "negative_frame_score_summary": score_summary(negative_frame_scores),
        "thresholds": threshold_results,
    }

    output = json.dumps(result, indent=2)
    print(output)
    if args.output:
        output_path = Path(args.output).resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            handle.write(output + "\n")


if __name__ == "__main__":
    main()
