#!/usr/bin/env python3
import json
import subprocess
import sys
import uuid
import wave
from pathlib import Path

import numpy as np
import scipy.io.wavfile as wav
import yaml
from openwakeword.model import Model

sys.path.insert(0, "/opt/piper-sample-generator")
from generate_samples import generate_samples

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "smoke_config.yaml"
TRAIN_SCRIPT = Path("/opt/openwakeword/openwakeword/train.py")
TRAIN_WRAPPER = Path("/workspace/tars/training/hey_tars/run_train.py")


def run_stage(flag):
    if flag == "--train_model":
        cmd = [sys.executable, str(TRAIN_WRAPPER), "--training_config", str(CONFIG_PATH), flag]
    else:
        cmd = [sys.executable, str(TRAIN_SCRIPT), "--training_config", str(CONFIG_PATH), flag]
    print(f"\n=== Running {flag} ===", flush=True)
    subprocess.run(cmd, check=True)


def score_summary(values):
    arr = np.asarray(values, dtype=float)
    if arr.size == 0:
        return {}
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


def generate_split(output_dir, text, count, noise_scales):
    output_dir.mkdir(parents=True, exist_ok=True)
    existing = list(output_dir.glob("*.wav"))
    if len(existing) >= max(1, int(0.95 * count)):
        print(f"Skipping generation for {output_dir}: {len(existing)} clips already exist", flush=True)
        return
    generate_samples(
        text=text,
        max_samples=count - len(existing),
        batch_size=min(4, max(1, count)),
        noise_scales=noise_scales,
        noise_scale_ws=[0.98],
        length_scales=[0.75, 1.0, 1.25],
        output_dir=str(output_dir),
        auto_reduce_batch_size=True,
        file_names=[uuid.uuid4().hex + ".wav" for _ in range(count)],
    )


def make_background_noise(path, duration_seconds=60, sample_rate=16000):
    if path.exists():
        return
    rng = np.random.default_rng(12345)
    n = duration_seconds * sample_rate
    white = rng.normal(0.0, 0.03, n)
    brown = np.cumsum(rng.normal(0.0, 0.003, n))
    brown = brown / max(np.max(np.abs(brown)), 1e-9) * 0.05
    pink = np.cumsum(rng.normal(0.0, 0.01, n))
    pink = pink / max(np.max(np.abs(pink)), 1e-9) * 0.04
    audio = white + brown + pink
    audio = np.clip(audio, -0.95, 0.95)
    audio = (audio * 32767).astype(np.int16)
    wav.write(str(path), sample_rate, audio)


def main():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    output_dir = Path(config["output_dir"])
    model_name = config["model_name"]
    model_path = output_dir / f"{model_name}.onnx"

    n_samples = int(config["n_samples"])
    n_samples_val = int(config["n_samples_val"])
    negative_phrases = config.get("custom_negative_phrases") or ["hey jars", "hey stars"]

    model_output_dir = output_dir / model_name
    positive_train_dir = model_output_dir / "positive_train"
    positive_test_dir = model_output_dir / "positive_test"
    negative_train_dir = model_output_dir / "negative_train"
    negative_test_dir = model_output_dir / "negative_test"

    for directory in (HERE / "background", HERE / "rir", output_dir, model_output_dir,
                      positive_train_dir, positive_test_dir, negative_train_dir, negative_test_dir):
        directory.mkdir(parents=True, exist_ok=True)

    validation_path = Path(config["false_positive_validation_data_path"])
    validation_path.parent.mkdir(parents=True, exist_ok=True)
    if not validation_path.exists():
        np.save(validation_path, np.zeros((2000, 96), dtype=np.float32))

    print("\n=== Generating synthetic positive and negative clips ===", flush=True)
    generate_split(positive_train_dir, config["target_phrase"], n_samples, [0.98])
    generate_split(positive_test_dir, config["target_phrase"], n_samples_val, [1.0])
    generate_split(negative_train_dir, negative_phrases, n_samples, [0.98])
    generate_split(negative_test_dir, negative_phrases, n_samples_val, [1.0])

    background_noise_path = HERE / "background_noise_60s.wav"
    make_background_noise(background_noise_path, duration_seconds=60)

    run_stage("--augment_clips")
    run_stage("--train_model")

    if not model_path.exists():
        raise RuntimeError(f"ONNX export failed; model not found: {model_path}")

    model = Model(wakeword_models=[str(model_path)], inference_framework="onnx")
    loaded_model_name = list(model.models.keys())[0]
    print(f"Loaded exported model: {loaded_model_name}", flush=True)

    thresholds = [0.1, 0.25, 0.5]
    cooldown_frames = 13  # 1.04 seconds at 80 ms per frame

    positive_clip_scores = []
    positive_frame_scores = []
    for path in sorted(positive_test_dir.glob("*.wav")):
        frame_predictions = model.predict_clip(str(path), padding=1)
        frame_scores = [float(pred.get(loaded_model_name, 0.0)) for pred in frame_predictions]
        positive_frame_scores.extend(frame_scores)
        positive_clip_scores.append(float(np.max(frame_scores)) if frame_scores else 0.0)

    negative_phrase_frame_scores = []
    for path in sorted(negative_test_dir.glob("*.wav")):
        frame_predictions = model.predict_clip(str(path), padding=1)
        negative_phrase_frame_scores.extend(
            float(pred.get(loaded_model_name, 0.0)) for pred in frame_predictions
        )

    background_frame_predictions = model.predict_clip(str(background_noise_path), padding=1)
    background_frame_scores = [
        float(pred.get(loaded_model_name, 0.0)) for pred in background_frame_predictions
    ]
    background_duration_seconds = 60.0

    threshold_results = {}
    for threshold in thresholds:
        positive_detected = sum(1 for score in positive_clip_scores if score >= threshold)
        phrase_events = event_activations(negative_phrase_frame_scores, threshold, cooldown_frames)
        background_events = event_activations(background_frame_scores, threshold, cooldown_frames)
        phrase_duration_seconds = sum(
            wav.read(str(path))[1].shape[0] / wav.read(str(path))[0]
            for path in negative_test_dir.glob("*.wav")
        )
        precision = (
            positive_detected / (positive_detected + background_events + phrase_events)
            if (positive_detected + background_events + phrase_events) > 0
            else 0.0
        )
        recall = positive_detected / len(positive_clip_scores) if positive_clip_scores else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if (precision + recall) > 0
            else 0.0
        )
        threshold_results[str(threshold)] = {
            "positive_clips_detected": positive_detected,
            "positive_recall": recall,
            "negative_phrase_frames": len(negative_phrase_frame_scores),
            "negative_phrase_frame_fpr": float(
                np.mean(np.asarray(negative_phrase_frame_scores) >= threshold)
            ) if negative_phrase_frame_scores else 0.0,
            "negative_phrase_events": phrase_events,
            "negative_phrase_duration_seconds": phrase_duration_seconds,
            "negative_phrase_events_per_hour": (
                phrase_events / (phrase_duration_seconds / 3600.0)
                if phrase_duration_seconds > 0
                else 0.0
            ),
            "background_frames": len(background_frame_scores),
            "background_frame_fpr": float(
                np.mean(np.asarray(background_frame_scores) >= threshold)
            ) if background_frame_scores else 0.0,
            "background_events": background_events,
            "background_events_per_hour": (
                background_events / (background_duration_seconds / 3600.0)
            ),
            "precision_event_level": precision,
            "f1_event_level": f1,
        }

    metrics = {
        "model_path": str(model_path),
        "inference_framework": "onnx",
        "positive_clips": len(positive_clip_scores),
        "positive_clip_score_summary": score_summary(positive_clip_scores),
        "positive_frame_score_summary": score_summary(positive_frame_scores),
        "negative_phrase_frame_score_summary": score_summary(negative_phrase_frame_scores),
        "background_frame_score_summary": score_summary(background_frame_scores),
        "background_audio_path": str(background_noise_path),
        "background_audio_duration_seconds": background_duration_seconds,
        "thresholds": threshold_results,
    }

    metrics_path = HERE / "smoke_metrics.json"
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print("\n=== SMOKE TEST METRICS ===", flush=True)
    print(json.dumps(metrics, indent=2), flush=True)
    print(f"Metrics written to: {metrics_path}", flush=True)


if __name__ == "__main__":
    main()
