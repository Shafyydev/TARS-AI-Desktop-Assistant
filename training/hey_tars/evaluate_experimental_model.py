#!/usr/bin/env python3
"""Evaluate an experimental Hey TARS ONNX model cleanly with buffer-isolated continuous streams."""

from __future__ import annotations

import argparse
import json
import math
import sys
import wave
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from openwakeword.model import Model

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from acquire_piper_voices import APPROVED_VOICES
from assess_production_readiness import (expected_manifest_evidence, file_sha256, fingerprint,
                                         is_real_human_positive, split_isolation_failures)
from freeze_wake_threshold import validate_frozen
from feature_windowing import SAMPLE_RATE


def read_wav(path: Path) -> Tuple[np.ndarray, float]:
    with wave.open(str(path), "rb") as handle:
        if (handle.getframerate() != SAMPLE_RATE or handle.getnchannels() != 1
                or handle.getsampwidth() != 2 or handle.getcomptype() != "NONE"):
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV")
        frames = handle.getnframes()
        if frames <= 0:
            raise ValueError(f"{path}: empty PCM audio")
        data = handle.readframes(frames)
        sample_rate = handle.getframerate()
    if len(data) != frames * 2:
        raise ValueError(f"{path}: truncated PCM audio")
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


def checked_scores(predictions: Sequence[Dict[str, Any]], model_name: str) -> List[float]:
    """Never turn a missing or non-finite model result into a negative score."""
    scores = []
    for prediction in predictions:
        if not isinstance(prediction, dict) or model_name not in prediction:
            raise ValueError("Prediction is missing the evaluated model score.")
        score = float(prediction[model_name])
        if not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("Prediction has an invalid model score.")
        scores.append(score)
    if not scores:
        raise ValueError("Model produced no predictions.")
    return scores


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


def select_positive_entries(manifest: Dict[str, Any], split: str, kind: str) -> List[Dict[str, Any]]:
    entries = [e for e in manifest.get("entries", []) if e.get("label") == "positive" and e.get("split") == split]
    if kind == "human":
        return [e for e in entries if is_real_human_positive(e)]
    if kind == "synthetic":
        return [e for e in entries if Path(str(e.get("path", ""))).name.startswith("positive_piper_")]
    raise ValueError("Unknown positive recording kind.")


def verify_evaluated_audio(entry: Dict[str, Any], root: Path, *, require_speaker: bool = False) -> Path:
    """Check provenance and complete actual PCM before and after human evaluation."""
    root = root.resolve()
    path = (root / Path(str(entry.get("path", "")).replace("\\", "/"))).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError("Audio path escapes the declared root.") from exc
    if (not str(entry.get("source_id") or "").strip() or not isinstance(entry.get("license"), str) or not entry["license"].strip()
            or (require_speaker and not str(entry.get("speaker_id") or "").strip())):
        raise ValueError("Audio requires source, license and, for human positives, speaker metadata.")
    if not path.is_file() or file_sha256(path) != entry.get("sha256"):
        raise ValueError("Audio is missing or its SHA-256 does not match the manifest.")
    audio, duration = read_wav(path)
    try:
        declared = float(entry["duration_seconds"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Audio duration metadata is missing or invalid.") from exc
    if (not np.isfinite(declared) or declared <= 0 or not np.any(audio)
            or not math.isclose(duration, declared, rel_tol=1e-6, abs_tol=.001)):
        raise ValueError("Audio duration is mismatched or the recording is silent.")
    return path


def preflight_human_partitions(positive_manifest: Dict[str, Any], negative_manifests: List[Dict[str, Any]]) -> None:
    """Reject known evidence leakage before a human validation or test is scored."""
    failures = split_isolation_failures(positive_manifest, negative_manifests)
    if failures:
        raise ValueError("Dataset split isolation failed: " + "; ".join(failures))
    for split in ("validation", "test"):
        positives = select_positive_entries(positive_manifest, split, "human")
        negatives = [e for manifest in negative_manifests for e in manifest.get("entries", [])
                     if e.get("label") == "negative" and e.get("split") == split]
        entries = positives + negatives
        hashes = [e.get("sha256") for e in entries]
        if len(set(hashes)) != len(hashes):
            failures.append(f"duplicate or cross-label audio in {split}")
        if {e.get("source_id") for e in positives} & {e.get("source_id") for e in negatives}:
            failures.append(f"positive/negative source overlap in {split}")
        if any(not isinstance(e.get("license"), str) or not e["license"].strip() for e in entries):
            failures.append(f"missing consent/license metadata in {split}")
    if failures:
        raise ValueError("Dataset split isolation failed: " + "; ".join(failures))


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
            "real_score_streams": [],
        }

    predictions = model.predict_clip(combined_audio, padding=padding_seconds, chunk_size=chunk_samples)
    all_scores = checked_scores(predictions, model_name)

    # Map each 80ms frame end-sample back to whether it fell inside real audio vs injected gap/padding silence.
    real_mask = np.zeros(len(all_scores), dtype=bool)
    real_score_streams = []
    for start_s, end_s in real_sample_spans:
        first_f = max(0, start_s // chunk_samples)
        last_f = min(len(all_scores) - 1, max(0, (end_s - 1) // chunk_samples))
        if last_f >= first_f:
            real_mask[first_f : last_f + 1] = True
            real_score_streams.append(all_scores[first_f : last_f + 1])

    real_scores = [score for score, is_real in zip(all_scores, real_mask) if is_real]
    if len(real_score_streams) != len(wav_paths) or any(not stream for stream in real_score_streams):
        raise ValueError("A negative source has no scored real-audio frames.")
    return {
        "entries": len(wav_paths),
        "real_audio_duration_seconds": real_duration_seconds,
        "padded_stream_duration_seconds": len(all_scores) * (chunk_samples / float(SAMPLE_RATE)),
        "real_frame_scores": real_scores,
        "all_frame_scores": all_scores,
        "real_score_streams": real_score_streams,
    }


def compute_threshold_metrics(
    positive_clip_scores: Sequence[float],
    negative_frame_scores: Sequence[float],
    real_negative_duration_seconds: float,
    thresholds: Sequence[float],
    cooldown_seconds: float = 1.0,
    negative_streams: Optional[Sequence[Sequence[float]]] = None,
) -> Dict[str, Dict[str, Any]]:
    """Compute recall, event activations/hour strictly over real negative audio duration, and frame FPR."""
    pos_arr = np.asarray(positive_clip_scores, dtype=float)
    neg_arr = np.asarray(negative_frame_scores, dtype=float)
    if (pos_arr.ndim != 1 or neg_arr.ndim != 1 or not pos_arr.size or not neg_arr.size
            or not np.isfinite(pos_arr).all() or not np.isfinite(neg_arr).all()
            or np.any((pos_arr < 0) | (pos_arr > 1)) or np.any((neg_arr < 0) | (neg_arr > 1))
            or not math.isfinite(real_negative_duration_seconds) or real_negative_duration_seconds <= 0
            or not math.isfinite(cooldown_seconds) or cooldown_seconds <= 0
            or len(thresholds) == 0 or any(not math.isfinite(t) or not 0 <= t <= 1 for t in thresholds)):
        raise ValueError("Metrics require finite scores, real negative duration and valid thresholds.")
    if negative_streams is not None:
        flattened = [score for stream in negative_streams for score in stream]
        if any(len(stream) == 0 for stream in negative_streams) or len(flattened) != len(neg_arr) or not np.array_equal(flattened, neg_arr):
            raise ValueError("Negative source streams must account for every scored real-audio frame.")
    cooldown_frames = max(1, int(math.ceil(cooldown_seconds / 0.08)))
    negative_hours = real_negative_duration_seconds / 3600.0
    out: Dict[str, Dict[str, Any]] = {}
    for threshold in thresholds:
        positive_detected = sum(1 for s in positive_clip_scores if s >= threshold)
        recall = positive_detected / len(positive_clip_scores) if positive_clip_scores else 0.0
        negative_events = (sum(event_activations(stream, threshold, cooldown_frames) for stream in negative_streams)
                           if negative_streams is not None else event_activations(negative_frame_scores, threshold, cooldown_frames))
        # Keep backward-compatible sample precision key clearly alongside true prevalence-free metrics
        sample_precision = (
            positive_detected / (positive_detected + negative_events)
            if (positive_detected + negative_events) > 0
            else 0.0
        )
        f1 = 2 * sample_precision * recall / (sample_precision + recall) if (sample_precision + recall) > 0 else 0.0
        out[str(threshold)] = {
            "negative_duration_seconds": real_negative_duration_seconds,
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
    parser.add_argument("--positive-kind", choices=["synthetic", "human"], default="synthetic",
                        help="Human mode verifies real-recording provenance and binds audio to the report.")
    parser.add_argument("--frozen-config", help="Required for human test: threshold frozen before test scoring.")
    parser.add_argument("--validation-report", help="Required for human test: validation report used to freeze threshold.")
    parser.add_argument("--thresholds", default="0.25,0.5,0.7")
    parser.add_argument("--cooldown-seconds", type=float, default=1.0)
    parser.add_argument("--gap-seconds", type=float, default=2.5)
    parser.add_argument("--output-json", required=True)
    parser.add_argument("--output-markdown", required=True)
    args = parser.parse_args()
    started_at = datetime.now(timezone.utc)
    thresholds = [float(v.strip()) for v in args.thresholds.split(",") if v.strip()]
    if not thresholds or any(not math.isfinite(v) or not 0 <= v <= 1 for v in thresholds):
        raise ValueError("Thresholds must be finite values from 0 to 1.")
    if args.positive_kind == "human" and (Path(args.output_json).exists() or Path(args.output_markdown).exists()):
        raise ValueError("Human evaluation outputs already exist; choose new private paths.")
    if args.positive_kind == "human" and Path(args.output_json).resolve() == Path(args.output_markdown).resolve():
        raise ValueError("Human evaluation outputs must be separate files.")
    if args.positive_kind == "human" and args.confusable_manifest:
        raise ValueError("Include confusable audio as a negative manifest so its evidence is bound to the evaluation.")

    model_path = Path(args.model).resolve()
    model_hash = file_sha256(model_path)
    frozen = None
    validation_hashes = None
    if args.positive_kind == "human" and args.split == "test":
        if len(thresholds) != 1 or not args.frozen_config or not args.validation_report:
            raise ValueError("A human test requires one threshold frozen from a separate validation report.")
        frozen_path, validation_path = Path(args.frozen_config), Path(args.validation_report)
        validation_hashes = (file_sha256(frozen_path), file_sha256(validation_path))
        frozen = json.loads(frozen_path.read_text(encoding="utf-8"))
        validation_report = json.loads(validation_path.read_text(encoding="utf-8"))
        validate_frozen(frozen, validation_report, model_hash, str(thresholds[0]))
        frozen_at = datetime.fromisoformat(frozen["frozen_at_utc"].replace("Z", "+00:00"))
        if frozen_at > started_at:
            raise ValueError("The threshold must be frozen before test scoring starts.")
    positive_manifest_path = Path(args.positive_manifest).resolve()
    manifest_paths = [positive_manifest_path] + [Path(path).resolve() for path in args.negative_manifest]
    manifest_hashes = {str(path): file_sha256(path) for path in manifest_paths}
    with open(positive_manifest_path, "r", encoding="utf-8") as handle:
        positive_manifest = json.load(handle)
    positive_root = (positive_manifest_path.parent / Path(str(positive_manifest.get("root_dir", ".")).replace("\\", "/"))).resolve()

    positive_entries = select_positive_entries(positive_manifest, args.split, args.positive_kind)
    if not positive_entries:
        raise SystemExit(f"No held-out positive entries found for split={args.split!r}.")

    negative_sets = []
    for path in manifest_paths[1:]:
        with path.open("r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        root = (path.parent / Path(str(manifest.get("root_dir", ".")).replace("\\", "/"))).resolve()
        entries = [e for e in manifest.get("entries", []) if e.get("label") == "negative" and e.get("split") == args.split]
        if not entries:
            raise SystemExit(f"No held-out negative entries found for split={args.split!r} in {path}")
        negative_sets.append((path, manifest, root, entries))
    negative_manifests = [item[1] for item in negative_sets]
    evaluated_negatives = [entry for _, _, _, entries in negative_sets for entry in entries]
    verified_files: List[Tuple[Path, str]] = []
    if args.positive_kind == "human":
        preflight_human_partitions(positive_manifest, negative_manifests)
        if args.split == "test":
            expected_validation = expected_manifest_evidence(positive_manifest, negative_manifests, "validation")
            observed_validation = validation_report.get("evidence", {})
            if (not expected_validation["positive_audio_sha256"] or not expected_validation["negative_audio_sha256"]
                    or not isinstance(observed_validation, dict) or any(observed_validation.get(key) != value
                    for key, value in expected_validation.items())):
                raise ValueError("Validation report does not match the supplied manifests; no test audio was scored.")
        all_hashes = [e.get("sha256") for e in positive_entries + evaluated_negatives]
        if len(set(all_hashes)) != len(all_hashes):
            raise ValueError("Evaluated audio contains duplicate or overlapping recordings.")
        verified_files.extend((verify_evaluated_audio(e, positive_root, require_speaker=True), e["sha256"])
                              for e in positive_entries)
        for _, _, root, entries in negative_sets:
            verified_files.extend((verify_evaluated_audio(e, root), e["sha256"]) for e in entries)
    model = Model(wakeword_models=[str(model_path)], inference_framework="onnx")
    model_name = list(model.models.keys())[0]

    positive_clip_scores: List[float] = []
    positive_frame_scores: List[float] = []
    voice_scores = defaultdict(list)
    variant_scores = defaultdict(list)
    for entry in positive_entries:
        rel = str(entry["path"]).replace("\\", "/")
        audio, _ = read_wav(positive_root / Path(rel))
        predictions = model.predict_clip(audio, padding=1)
        frame_scores = checked_scores(predictions, model_name)
        positive_frame_scores.extend(frame_scores)
        clip_score = float(np.max(frame_scores)) if frame_scores else 0.0
        positive_clip_scores.append(clip_score)
        voice_scores[voice_from_entry(entry)].append(clip_score)
        is_aug = "_aug_" in Path(rel).name or "piper_augmented/" in rel
        variant_scores["augmented" if is_aug else "clean"].append(clip_score)

    negative_results: Dict[str, Any] = {}
    combined_real_scores: List[float] = []
    separate_negative_streams: List[List[float]] = []
    combined_real_duration = 0.0
    combined_padded_duration = 0.0
    for manifest_path, manifest, audio_root, entries in negative_sets:
        wav_paths = [audio_root / Path(str(entry["path"]).replace("\\", "/")) for entry in entries]
        stream_res = evaluate_negative_stream(model, model_name, wav_paths, gap_seconds=args.gap_seconds)
        combined_real_scores.extend(stream_res["real_frame_scores"])
        separate_negative_streams.extend(stream_res["real_score_streams"])
        combined_real_duration += stream_res["real_audio_duration_seconds"]
        combined_padded_duration += stream_res["padded_stream_duration_seconds"]
        negative_results[manifest_path.stem] = {
            "entries": stream_res["entries"],
            "duration_seconds": round(stream_res["real_audio_duration_seconds"], 6),
            "padded_stream_duration_seconds": round(stream_res["padded_stream_duration_seconds"], 6),
            "frame_score_summary": score_summary(stream_res["real_frame_scores"]),
        }

    if args.positive_kind == "human":
        if file_sha256(model_path) != model_hash or any(file_sha256(path) != expected for path, expected in verified_files):
            raise ValueError("The model or evaluated audio changed during scoring.")
        if any(file_sha256(Path(path)) != digest for path, digest in manifest_hashes.items()):
            raise ValueError("A dataset manifest changed during scoring.")
        if validation_hashes and validation_hashes != (file_sha256(Path(args.frozen_config)), file_sha256(Path(args.validation_report))):
            raise ValueError("Frozen threshold or validation report changed during test scoring.")
    threshold_results = compute_threshold_metrics(
        positive_clip_scores,
        combined_real_scores,
        combined_real_duration,
        thresholds,
        cooldown_seconds=args.cooldown_seconds,
        negative_streams=separate_negative_streams,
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
                cmax = max(checked_scores(preds, model_name))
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
        "started_at_utc": started_at.isoformat(),
        "completed_at_utc": datetime.now(timezone.utc).isoformat(),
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
    if args.positive_kind == "human":
        result["evidence"] = {
            "schema": "tars_real_human_evaluation_v1", "model_sha256": model_hash,
            **expected_manifest_evidence(positive_manifest, negative_manifests, args.split),
            "audio_hashes_verified": True, "complete_pcm_verified": True,
            "frozen_config_fingerprint": fingerprint(frozen) if frozen is not None else None,
        }

    output_json = Path(args.output_json).resolve()
    output_json.parent.mkdir(parents=True, exist_ok=True)
    with open(output_json, "x" if args.positive_kind == "human" else "w", encoding="utf-8") as handle:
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
    with open(output_markdown, "x" if args.positive_kind == "human" else "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(f"Evaluated {len(positive_clip_scores)} positive clips and {len(combined_real_scores)} real negative frames.")


if __name__ == "__main__":
    main()
