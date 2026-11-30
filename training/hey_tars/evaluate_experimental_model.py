#!/usr/bin/env python3
"""Evaluate an experimental Hey TARS ONNX model on held-out positive and negative data."""

import argparse
import json
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np
from openwakeword.model import Model


def read_wav(path):
    with wave.open(str(path), "rb") as handle:
        if handle.getframerate() != 16000 or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV")
        data = handle.readframes(handle.getnframes())
        sample_rate = handle.getframerate()
        duration = handle.getnframes() / sample_rate
    return np.frombuffer(data, dtype=np.int16), duration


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


def voice_from_path(path):
    name = Path(path).name
    for voice in ("en_US-joe-medium", "en_US-mike-medium", "en_US-sam-medium", "en_US-hifi_tts_92-medium", "en_US-kristin-medium"):
        if voice in name:
            return voice
    return "unknown"


def main():
    parser = argparse.ArgumentParser(description="Evaluate an experimental Hey TARS ONNX model.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--thresholds", default="0.25,0.5")
    parser.add_argument("--cooldown-seconds", type=float, default=1.0)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()

    model_path = Path(args.model).resolve()
    model = Model(wakeword_models=[str(model_path)], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    positive_manifest_path = Path(args.positive_manifest).resolve()
    with open(positive_manifest_path, "r", encoding="utf-8") as handle:
        positive_manifest = json.load(handle)
    positive_root = (positive_manifest_path.parent / Path(positive_manifest.get("root_dir", "."))).resolve()

    positive_entries = [
        entry for entry in positive_manifest.get("entries", [])
        if entry.get("label") == "positive" and entry.get("split") == "test" and Path(entry.get("path", "")).name.startswith("positive_piper_")
    ]
    if not positive_entries:
        raise SystemExit("No held-out positive entries found.")

    positive_clip_scores = []
    positive_frame_scores = []
    voice_scores = defaultdict(list)
    for entry in positive_entries:
        audio, duration = read_wav(positive_root / Path(entry["path"]))
        predictions = model.predict_clip(audio, padding=1)
        frame_scores = [float(pred.get(model_name, 0.0)) for pred in predictions]
        positive_frame_scores.extend(frame_scores)
        clip_score = float(np.max(frame_scores)) if frame_scores else 0.0
        positive_clip_scores.append(clip_score)
        voice_scores[voice_from_path(entry["path"])].append(clip_score)

    negative_results = {}
    combined_negative_scores = []
    combined_negative_duration = 0.0
    for negative_manifest_arg in args.negative_manifest:
        manifest_path = Path(negative_manifest_arg).resolve()
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        audio_root = (manifest_path.parent / Path(manifest.get("root_dir", "."))).resolve()
        entries = [entry for entry in manifest.get("entries", []) if entry.get("label") == "negative" and entry.get("split") == "test"]
        combined_audio = []
        duration = 0.0
        for entry in entries:
            audio, clip_duration = read_wav(audio_root / Path(entry["path"]))
            combined_audio.append(audio)
            combined_audio.append(np.zeros(16000, dtype=np.int16))
            duration += clip_duration + 1.0
        if not combined_audio:
            raise SystemExit(f"No held-out negative entries found in {manifest_path}")
        audio = np.concatenate(combined_audio)
        predictions = model.predict_clip(audio, padding=1)
        frame_scores = [float(pred.get(model_name, 0.0)) for pred in predictions]
        combined_negative_scores.extend(frame_scores)
        combined_negative_duration += duration
        negative_results[manifest_path.stem] = {
            "entries": len(entries),
            "duration_seconds": duration,
            "frame_score_summary": score_summary(frame_scores),
        }

    thresholds = [float(value.strip()) for value in args.thresholds.split(",") if value.strip()]
    cooldown_frames = max(1, int(args.cooldown_seconds / 0.08))
    threshold_results = {}
    for threshold in thresholds:
        positive_detected = sum(1 for score in positive_clip_scores if score >= threshold)
        recall = positive_detected / len(positive_clip_scores)
        negative_events = event_activations(combined_negative_scores, threshold, cooldown_frames)
        negative_hours = combined_negative_duration / 3600.0
        precision = (
            positive_detected / (positive_detected + negative_events)
            if (positive_detected + negative_events) > 0
            else 0.0
        )
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
        threshold_results[str(threshold)] = {
            "positive_detected": positive_detected,
            "positive_recall": recall,
            "negative_events": negative_events,
            "negative_events_per_hour": negative_events / negative_hours if negative_hours > 0 else 0.0,
            "negative_frame_fpr": float(np.mean(np.asarray(combined_negative_scores) >= threshold)),
            "precision_event_level": precision,
            "f1_event_level": f1,
        }

    result = {
        "model": str(model_path),
        "positive_entries": len(positive_entries),
        "positive_clip_score_summary": score_summary(positive_clip_scores),
        "positive_frame_score_summary": score_summary(positive_frame_scores),
        "voice_score_summary": {
            voice: score_summary(scores) for voice, scores in sorted(voice_scores.items())
        },
        "negative_results": negative_results,
        "combined_negative_duration_seconds": combined_negative_duration,
        "combined_negative_frame_score_summary": score_summary(combined_negative_scores),
        "thresholds": threshold_results,
        "cooldown_seconds": args.cooldown_seconds,
    }

    output_json = Path(args.output_json).resolve()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")

    output_markdown = Path(args.output_markdown).resolve()
    output_markdown.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Experimental Model Evaluation",
        "",
        f"Model: `{model_path}`",
        f"Held-out positive clips: {len(positive_entries)}",
        f"Combined negative duration: {combined_negative_duration:.2f} s",
        "",
        "## Overall Positive Scores",
        "",
        f"- Clip max mean: {result['positive_clip_score_summary']['mean']:.6f}",
        f"- Clip max median: {result['positive_clip_score_summary']['median']:.6f}",
        f"- Clip max min/max: {result['positive_clip_score_summary']['min']:.6f} / {result['positive_clip_score_summary']['max']:.6f}",
        "",
        "## Threshold Results",
        "",
        "| Threshold | Recall | Negative events | Events/hour | Precision | F1 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for threshold in thresholds:
        metrics = threshold_results[str(threshold)]
        lines.append(
            f"| {threshold} | {metrics['positive_recall']:.4f} | {metrics['negative_events']} | "
            f"{metrics['negative_events_per_hour']:.2f} | {metrics['precision_event_level']:.4f} | {metrics['f1_event_level']:.4f} |"
        )
    lines.extend(["", "## Voice Score Summary", "", "| Voice | Clips | Mean clip max | Max clip max |", "| --- | ---: | ---: | ---: |"])
    for voice, summary in result["voice_score_summary"].items():
        lines.append(f"| {voice} | {summary['count']} | {summary['mean']:.6f} | {summary['max']:.6f} |")
    lines.extend(["", "## Negative Corpus Summary", "", "| Corpus | Clips | Duration (s) | Frame mean | Frame max |", "| --- | ---: | ---: | ---: | ---: |"])
    for name, summary in negative_results.items():
        frame = summary["frame_score_summary"]
        lines.append(f"| {name} | {summary['entries']} | {summary['duration_seconds']:.2f} | {frame['mean']:.6f} | {frame['max']:.6f} |")
    lines.extend([
        "",
        "## Notes",
        "",
        "Thresholds are fixed reporting values, not tuned against this held-out set.",
        "All positive evaluation clips are synthetic TTS. This is experimental evidence only.",
    ])
    with open(output_markdown, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(f"Evaluated {len(positive_clip_scores)} positive clips and {len(combined_negative_scores)} negative frames.")


if __name__ == "__main__":
    main()
