#!/usr/bin/env python3
"""Evaluate a Hey TARS ONNX model on a single dataset manifest without gap-duration distortion."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from openwakeword.model import Model

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from evaluate_experimental_model import compute_threshold_metrics, evaluate_negative_stream, read_wav, score_summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate a Hey TARS ONNX model.")
    parser.add_argument("--model", required=True, help="Path to hey_tars.onnx.")
    parser.add_argument("--manifest", required=True, help="Dataset manifest JSON.")
    parser.add_argument("--split", default="test", choices=["test", "validation", "all"], help="Split filter (default: test).")
    parser.add_argument("--thresholds", default="0.1,0.25,0.5", help="Comma-separated thresholds.")
    parser.add_argument("--cooldown-seconds", type=float, default=1.0, help="Event cooldown in seconds.")
    parser.add_argument("--gap-seconds", type=float, default=2.5, help="Inter-clip silence gap >= 2.0s.")
    parser.add_argument("--output", help="Output JSON path.")
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    audio_root = (manifest_path.parent / Path(str(manifest.get("root_dir", ".")).replace("\\", "/"))).resolve()
    entries = manifest.get("entries", [])
    if args.split != "all":
        entries = [e for e in entries if e.get("split") == args.split]
    if not entries:
        raise SystemExit("Manifest contains no matching entries.")

    model = Model(wakeword_models=[str(Path(args.model).resolve())], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    positive_entries = [e for e in entries if e.get("label") == "positive"]
    negative_entries = [e for e in entries if e.get("label") == "negative"]
    if not positive_entries or not negative_entries:
        raise SystemExit("Manifest must contain both positive and negative entries.")

    positive_clip_scores = []
    positive_frame_scores = []
    for entry in positive_entries:
        audio, _ = read_wav(audio_root / Path(str(entry["path"]).replace("\\", "/")))
        predictions = model.predict_clip(audio, padding=1)
        frame_scores = [float(pred.get(model_name, 0.0)) for pred in predictions]
        positive_frame_scores.extend(frame_scores)
        positive_clip_scores.append(float(np.max(frame_scores)) if frame_scores else 0.0)

    neg_paths = [audio_root / Path(str(e["path"]).replace("\\", "/")) for e in negative_entries]
    stream_res = evaluate_negative_stream(model, model_name, neg_paths, gap_seconds=args.gap_seconds)
    real_scores = stream_res["real_frame_scores"]
    real_duration = stream_res["real_audio_duration_seconds"]

    thresholds = [float(x.strip()) for x in args.thresholds.split(",") if x.strip()]
    threshold_results = compute_threshold_metrics(
        positive_clip_scores,
        real_scores,
        real_duration,
        thresholds,
        cooldown_seconds=args.cooldown_seconds,
    )
    for t_str, metrics in threshold_results.items():
        metrics["positive_clips"] = len(positive_clip_scores)
        metrics["recall"] = metrics["positive_recall"]
        metrics["negative_duration_seconds"] = round(real_duration, 6)
        metrics["negative_frames"] = len(real_scores)

    result = {
        "model": str(Path(args.model).resolve()),
        "manifest": str(manifest_path),
        "split": args.split,
        "baseline_commit": manifest.get("baseline_commit"),
        "inference_framework": "onnx",
        "cooldown_seconds": args.cooldown_seconds,
        "gap_seconds": args.gap_seconds,
        "positive_clip_score_summary": score_summary(positive_clip_scores),
        "positive_frame_score_summary": score_summary(positive_frame_scores),
        "negative_frame_score_summary": score_summary(real_scores),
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
