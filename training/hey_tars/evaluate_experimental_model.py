#!/usr/bin/env python3
"""Evaluate an experimental Hey TARS ONNX model cleanly with buffer-isolated continuous streams."""

from __future__ import annotations

import argparse
import json
import math
import sys
import wave
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from openwakeword.model import Model

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from acquire_piper_voices import APPROVED_VOICES
from feature_windowing import SAMPLE_RATE


def read_wav(path: Path) -> Tuple[np.ndarray, float]:
    with wave.open(str(path), "rb") as handle:
        if handle.getframerate() != SAMPLE_RATE or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV")
        frames = handle.getnframes()
        data = handle.readframes(frames)
        sample_rate = handle.getframerate()
    return np.frombuffer(data, dtype=np.int16), frames / float(sample_rate)


def score_summary(values: Sequence[float]) -> Dict[str, Any]:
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


def event_activations(scores: Sequence[float], threshold: float, cooldown_frames: int) -> int:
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


def voice_from_entry(entry: Dict[str, Any]) -> str:
    explicit = entry.get("voice") or entry.get("speaker_id")
    if explicit:
        return str(explicit).replace(".onnx", "")
    name = Path(str(entry.get("path", ""))).name
    for voice in sorted(APPROVED_VOICES.keys(), key=len, reverse=True):
        if voice in name:
            return voice
    return "unknown"


def evaluate_negative_stream(
    model: Model,
    model_name: str,
    wav_paths: Sequence[Path],
    *,
    gap_seconds: float = 2.5,
    padding_seconds: int = 1,
    chunk_samples: int = 1280,
) -> Dict[str, Any]:
    """Stream negative WAVs with >=2.5s isolation gaps while counting ONLY real audio frames & duration."""
    if gap_seconds < 2.0:
        raise ValueError(f"gap_seconds must be >= 2.0s to prevent openWakeWord buffer bleed (got {gap_seconds})")
    gap_samples = int(round(gap_seconds * SAMPLE_RATE))
    gap = np.zeros(gap_samples, dtype=np.int16)

    parts: List[np.ndarray] = []
    real_sample_spans: List[Tuple[int, int]] = []
    offset_samples = int(padding_seconds) * SAMPLE_RATE  # predict_clip prepends `padding` seconds of silence
    real_duration_seconds = 0.0

    for idx, wav_path in enumerate(wav_paths):
        audio, clip_duration = read_wav(wav_path)
        start = offset_samples
        end = offset_samples + int(audio.size)
        real_sample_spans.append((start, end))
        parts.append(audio)
        real_duration_seconds += clip_duration
        offset_samples = end
        if idx < len(wav_paths) - 1:
            parts.append(gap)
            offset_samples += gap_samples

    combined_audio = np.concatenate(parts) if parts else np.array([], dtype=np.int16)
    if combined_audio.size == 0:
        return {
            "entries": 0,
            "real_audio_duration_seconds": 0.0,
            "padded_stream_duration_seconds": 0.0,
            "real_frame_scores": [],
            "all_frame_scores": [],
        }

    predictions = model.predict_clip(combined_audio, padding=padding_seconds, chunk_size=chunk_samples)
    all_scores = [float(pred.get(model_name, 0.0)) for pred in predictions]

    # Map each 80ms frame end-sample back to whether it fell inside real audio vs injected gap/padding silence.
    real_mask = np.zeros(len(all_scores), dtype=bool)
    for start_s, end_s in real_sample_spans:
        first_f = max(0, start_s // chunk_samples)
        last_f = min(len(all_scores) - 1, max(0, (end_s - 1) // chunk_samples))
        if last_f >= first_f:
            real_mask[first_f : last_f + 1] = True

    real_scores = [score for score, is_real in zip(all_scores, real_mask) if is_real]
    return {
        "entries": len(wav_paths),
        "real_audio_duration_seconds": real_duration_seconds,
        "padded_stream_duration_seconds": len(all_scores) * (chunk_samples / float(SAMPLE_RATE)),
        "real_frame_scores": real_scores,
        "all_frame_scores": all_scores,
    }


def compute_threshold_metrics(
    positive_clip_scores: Sequence[float],
    negative_frame_scores: Sequence[float],
    real_negative_duration_seconds: float,
    thresholds: Sequence[float],
    cooldown_seconds: float = 1.0,
) -> Dict[str, Dict[str, Any]]:
    """Compute recall, event activations/hour strictly over real negative audio duration, and frame FPR."""
    cooldown_frames = max(1, int(math.ceil(cooldown_seconds / 0.08)))
    negative_hours = real_negative_duration_seconds / 3600.0
    neg_arr = np.asarray(negative_frame_scores, dtype=float)
    out: Dict[str, Dict[str, Any]] = {}
    for threshold in thresholds:
        positive_detected = sum(1 for s in positive_clip_scores if s >= threshold)
        recall = positive_detected / len(positive_clip_scores) if positive_clip_scores else 0.0
        negative_events = event_activations(negative_frame_scores, threshold, cooldown_frames)
        # Keep backward-compatible sample precision key clearly alongside true prevalence-free metrics
        sample_precision = (
            positive_detected / (positive_detected + negative_events)
            if (positive_detected + negative_events) > 0
            else 0.0
        )
        f1 = 2 * sample_precision * recall / (sample_precision + recall) if (sample_precision + recall) > 0 else 0.0
        out[str(threshold)] = {
            "positive_detected": positive_detected,
            "positive_recall": recall,
            "negative_events": negative_events,
            "negative_events_per_hour": negative_events / negative_hours if negative_hours > 0 else 0.0,
            "negative_frame_fpr": float(np.mean(neg_arr >= threshold)) if neg_arr.size else 0.0,
            "precision_event_level": sample_precision,
            "f1_event_level": f1,
        }
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate an experimental Hey TARS ONNX model.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--confusable-manifest", help="Optional held-out confusable negative manifest.")
    parser.add_argument("--split", default="test", choices=["test", "validation"])
    parser.add_argument("--thresholds", default="0.25,0.5,0.7")
    parser.add_argument("--cooldown-seconds", type=float, default=1.0)
    parser.add_argument("--gap-seconds", type=float, default=2.5)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()

    model_path = Path(args.model).resolve()
    model = Model(wakeword_models=[str(model_path)], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    positive_manifest_path = Path(args.positive_manifest).resolve()
    with open(positive_manifest_path, "r", encoding="utf-8") as handle:
        positive_manifest = json.load(handle)
    positive_root = (positive_manifest_path.parent / Path(str(positive_manifest.get("root_dir", ".")).replace("\\", "/"))).resolve()

    positive_entries = [
        entry
        for entry in positive_manifest.get("entries", [])
        if entry.get("label") == "positive"
        and entry.get("split") == args.split
        and Path(entry.get("path", "")).name.startswith("positive_piper_")
    ]
    if not positive_entries:
        raise SystemExit(f"No held-out positive entries found for split={args.split!r}.")

    positive_clip_scores: List[float] = []
    positive_frame_scores: List[float] = []
    voice_scores = defaultdict(list)
    variant_scores = defaultdict(list)

    for entry in positive_entries:
        rel = str(entry["path"]).replace("\\", "/")
        audio, _ = read_wav(positive_root / Path(rel))
        predictions = model.predict_clip(audio, padding=1)
        frame_scores = [float(pred.get(model_name, 0.0)) for pred in predictions]
        positive_frame_scores.extend(frame_scores)
        clip_score = float(np.max(frame_scores)) if frame_scores else 0.0
        positive_clip_scores.append(clip_score)
        voice_scores[voice_from_entry(entry)].append(clip_score)
        is_aug = "_aug_" in Path(rel).name or "piper_augmented/" in rel
        variant_scores["augmented" if is_aug else "clean"].append(clip_score)

    negative_results: Dict[str, Any] = {}
    combined_real_scores: List[float] = []
    combined_real_duration = 0.0
    combined_padded_duration = 0.0

    for negative_manifest_arg in args.negative_manifest:
        manifest_path = Path(negative_manifest_arg).resolve()
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        audio_root = (manifest_path.parent / Path(str(manifest.get("root_dir", ".")).replace("\\", "/"))).resolve()
        entries = [entry for entry in manifest.get("entries", []) if entry.get("label") == "negative" and entry.get("split") == args.split]
        if not entries:
            raise SystemExit(f"No held-out negative entries found for split={args.split!r} in {manifest_path}")
        wav_paths = [audio_root / Path(str(entry["path"]).replace("\\", "/")) for entry in entries]
        stream_res = evaluate_negative_stream(model, model_name, wav_paths, gap_seconds=args.gap_seconds)
        combined_real_scores.extend(stream_res["real_frame_scores"])
        combined_real_duration += stream_res["real_audio_duration_seconds"]
        combined_padded_duration += stream_res["padded_stream_duration_seconds"]
        negative_results[manifest_path.stem] = {
            "entries": stream_res["entries"],
            "duration_seconds": round(stream_res["real_audio_duration_seconds"], 6),
            "padded_stream_duration_seconds": round(stream_res["padded_stream_duration_seconds"], 6),
            "frame_score_summary": score_summary(stream_res["real_frame_scores"]),
        }

    thresholds = [float(v.strip()) for v in args.thresholds.split(",") if v.strip()]
    threshold_results = compute_threshold_metrics(
        positive_clip_scores,
        combined_real_scores,
        combined_real_duration,
        thresholds,
        cooldown_seconds=args.cooldown_seconds,
    )

    confusable_summary = None
    if args.confusable_manifest:
        cm_path = Path(args.confusable_manifest).resolve()
        cm = json.loads(cm_path.read_text(encoding="utf-8"))
        cm_root = (cm_path.parent / Path(str(cm.get("root_dir", ".")).replace("\\", "/"))).resolve()
        cm_entries = [e for e in cm.get("entries", []) if e.get("label") == "negative" and e.get("split") == args.split]
        if cm_entries:
            per_phrase = defaultdict(list)
            for entry in cm_entries:
                audio, _ = read_wav(cm_root / Path(str(entry["path"]).replace("\\", "/")))
                preds = model.predict_clip(audio, padding=1)
                cmax = max((float(p.get(model_name, 0.0)) for p in preds), default=0.0)
                phrase = str(entry.get("phrase") or entry.get("notes") or Path(entry["path"]).name)
                per_phrase[phrase].append(cmax)
            confusable_summary = {
                ph: {
                    "clips": len(vals),
                    "mean_max_score": float(np.mean(vals)),
                    "max_score": float(np.max(vals)),
                    "triggers_at_0_5": int(sum(1 for v in vals if v >= 0.5)),
                }
                for ph, vals in sorted(per_phrase.items())
            }

    result = {
        "model": str(model_path),
        "split": args.split,
        "positive_entries": len(positive_entries),
        "positive_clip_score_summary": score_summary(positive_clip_scores),
        "positive_frame_score_summary": score_summary(positive_frame_scores),
        "variant_score_summary": {k: score_summary(v) for k, v in sorted(variant_scores.items())},
        "voice_score_summary": {voice: score_summary(scores) for voice, scores in sorted(voice_scores.items())},
        "negative_results": negative_results,
        "combined_negative_duration_seconds": round(combined_real_duration, 6),
        "combined_negative_padded_duration_seconds": round(combined_padded_duration, 6),
        "combined_negative_frame_score_summary": score_summary(combined_real_scores),
        "thresholds": threshold_results,
        "confusable_phrase_summary": confusable_summary,
        "cooldown_seconds": args.cooldown_seconds,
        "gap_seconds": args.gap_seconds,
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
        f"Evaluated split: `{args.split}`",
        f"Held-out positive clips: {len(positive_entries)}",
        f"Combined negative real audio duration: {combined_real_duration:.2f} s (padded stream: {combined_padded_duration:.2f} s)",
        "",
        "## Overall Positive Scores",
        "",
        f"- Clip max mean: {result['positive_clip_score_summary']['mean']:.6f}",
        f"- Clip max median: {result['positive_clip_score_summary']['median']:.6f}",
        f"- Clip max min/max: {result['positive_clip_score_summary']['min']:.6f} / {result['positive_clip_score_summary']['max']:.6f}",
        "",
        "## Threshold Results",
        "",
        "| Threshold | Recall | Negative events | Events/real hour | Frame FPR | Sample precision |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for threshold in thresholds:
        m = threshold_results[str(threshold)]
        lines.append(
            f"| {threshold} | {m['positive_recall']:.4f} | {m['negative_events']} | "
            f"{m['negative_events_per_hour']:.2f} | {m['negative_frame_fpr']:.6f} | {m['precision_event_level']:.4f} |"
        )
    lines.extend(["", "## Voice Score Summary", "", "| Voice | Clips | Mean clip max | Max clip max |", "| --- | ---: | ---: | ---: |"])
    for voice, summary in result["voice_score_summary"].items():
        lines.append(f"| {voice} | {summary['count']} | {summary['mean']:.6f} | {summary['max']:.6f} |")
    lines.extend(["", "## Negative Corpus Summary", "", "| Corpus | Clips | Real duration (s) | Frame mean | Frame max |", "| --- | ---: | ---: | ---: | ---: |"])
    for name, summary in negative_results.items():
        frame = summary["frame_score_summary"]
        lines.append(f"| {name} | {summary['entries']} | {summary['duration_seconds']:.2f} | {frame['mean']:.6f} | {frame['max']:.6f} |")
    with open(output_markdown, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(f"Evaluated {len(positive_clip_scores)} positive clips and {len(combined_real_scores)} real negative frames.")


if __name__ == "__main__":
    main()
