#!/usr/bin/env python3
"""Evaluate an exported Hey TARS ONNX model on the ESC-50 held-out negative split."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import wave
from openwakeword.model import Model


def read_wav(path):
    with wave.open(str(path), "rb") as handle:
        if handle.getframerate() != 16000 or handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV")
        data = handle.readframes(handle.getnframes())
    return np.frombuffer(data, dtype=np.int16)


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


def main():
    parser = argparse.ArgumentParser(description="Evaluate Hey TARS ONNX on ESC-50 held-out negatives.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--split", default="test")
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    root_dir = Path(manifest.get("root_dir", "."))
    audio_root = (manifest_path.parent / root_dir).resolve()

    entries = [
        entry for entry in manifest.get("entries", [])
        if entry.get("label") == "negative" and entry.get("split") == args.split
    ]
    if not entries:
        raise SystemExit("No negative entries found for the requested split.")

    model = Model(wakeword_models=[str(Path(args.model).resolve())], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    clip_scores = []
    frame_scores = []
    category_stats = defaultdict(lambda: {"clips": 0, "frames": 0, "clip_max_scores": [], "frame_scores": []})
    errors = []

    for entry in entries:
        audio_path = (audio_root / entry["path"]).resolve()
        try:
            audio = read_wav(audio_path)
            model.prediction_buffer = {name: [] for name in model.models}
            predictions = model.predict_clip(audio, padding=1)
            scores = [float(pred.get(model_name, 0.0)) for pred in predictions]
            if not scores:
                raise ValueError("no prediction frames produced")
            clip_max = float(np.max(scores))
            category = "unknown"
            for part in (entry.get("notes") or "").split(";"):
                part = part.strip()
                if "category=" in part:
                    category = part.split("category=", 1)[1].strip()
            clip_scores.append(clip_max)
            frame_scores.extend(scores)
            stats = category_stats[category]
            stats["clips"] += 1
            stats["frames"] += len(scores)
            stats["clip_max_scores"].append(clip_max)
            stats["frame_scores"].extend(scores)
        except Exception as exc:  # Report compatibility failures without hiding them.
            errors.append({"path": entry.get("path"), "error": str(exc)})

    category_summary = {}
    for category in sorted(category_stats):
        stats = category_stats[category]
        category_summary[category] = {
            "clips": stats["clips"],
            "frames": stats["frames"],
            "clip_max_score": score_summary(stats["clip_max_scores"]),
            "frame_score": score_summary(stats["frame_scores"]),
            "duration_seconds": stats["clips"] * 5.0,
        }

    result = {
        "model": str(Path(args.model).resolve()),
        "manifest": str(manifest_path),
        "split": args.split,
        "inference_framework": "onnx",
        "clips_processed": len(clip_scores),
        "clips_failed": len(errors),
        "total_duration_seconds": len(clip_scores) * 5.0,
        "clip_max_score_summary": score_summary(clip_scores),
        "frame_score_summary": score_summary(frame_scores),
        "category_summary": category_summary,
        "errors": errors,
    }

    output_json = Path(args.output_json).resolve()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")

    output_markdown = Path(args.output_markdown).resolve()
    output_markdown.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# ESC-50 Held-Out Negative Evaluation",
        "",
        f"Model: `{result['model']}`",
        f"Manifest: `{manifest_path}`",
        f"Split: `{args.split}`",
        f"Clips processed: {result['clips_processed']}",
        f"Clips failed: {result['clips_failed']}",
        f"Total duration: {result['total_duration_seconds']:.1f} s",
        "",
        "## Overall Score Summary",
        "",
        "| Metric | Clip max | Frame |",
        "| --- | ---: | ---: |",
        f"| count | {result['clip_max_score_summary']['count']} | {result['frame_score_summary']['count']} |",
        f"| min | {result['clip_max_score_summary']['min']:.6f} | {result['frame_score_summary']['min']:.6f} |",
        f"| max | {result['clip_max_score_summary']['max']:.6f} | {result['frame_score_summary']['max']:.6f} |",
        f"| mean | {result['clip_max_score_summary']['mean']:.6f} | {result['frame_score_summary']['mean']:.6f} |",
        f"| p95 | {result['clip_max_score_summary']['p95']:.6f} | {result['frame_score_summary']['p95']:.6f} |",
        "",
        "## Highest Mean Clip-Max Scores by Category",
        "",
        "| Category | Clips | Mean clip max | Max clip max |",
        "| --- | ---: | ---: | ---: |",
    ]
    ranked = sorted(
        category_summary.items(),
        key=lambda item: item[1]["clip_max_score"].get("mean", 0.0),
        reverse=True,
    )
    for category, stats in ranked[:10]:
        lines.append(
            f"| {category} | {stats['clips']} | "
            f"{stats['clip_max_score']['mean']:.6f} | {stats['clip_max_score']['max']:.6f} |"
        )
    lines.extend([
        "",
        "## Notes",
        "",
        "This report measures score distributions only. It does not select or tune a",
        "threshold, and it does not claim a production false activation rate.",
    ])
    if errors:
        lines.extend(["", "## Errors", ""])
        for error in errors[:20]:
            lines.append(f"- `{error['path']}`: {error['error']}")
    with open(output_markdown, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(f"Processed {result['clips_processed']} clips; failed {result['clips_failed']}.")
    print(f"Report written to: {output_markdown}")


if __name__ == "__main__":
    main()
