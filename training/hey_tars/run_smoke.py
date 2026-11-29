#!/usr/bin/env python3
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import yaml
from openwakeword.model import Model
import scipy.io.wavfile as wav

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "smoke_config.yaml"
TRAIN_SCRIPT = Path("/opt/openwakeword/openwakeword/train.py")


def run_stage(flag):
    cmd = [sys.executable, str(TRAIN_SCRIPT), "--training_config", str(CONFIG_PATH), flag]
    print(f"\n=== Running {flag} ===", flush=True)
    subprocess.run(cmd, check=True)


def read_wav_as_int16(path):
    sr, audio = wav.read(str(path))
    if audio.dtype != np.int16:
        audio = (audio * 32767).astype(np.int16)
    if audio.ndim > 1:
        audio = audio[:, 0]
    if len(audio) < 1280:
        audio = np.pad(audio, (0, 1280 - len(audio)))
    else:
        audio = audio[:1280]
    return audio


def main():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    output_dir = Path(config["output_dir"])
    model_name = config["model_name"]
    model_path = output_dir / f"{model_name}.onnx"

    for directory in (HERE / "background", HERE / "rir", output_dir):
        directory.mkdir(parents=True, exist_ok=True)

    validation_path = Path(config["false_positive_validation_data_path"])
    validation_path.parent.mkdir(parents=True, exist_ok=True)
    if not validation_path.exists():
        np.save(validation_path, np.zeros((2000, 96), dtype=np.float32))

    run_stage("--generate_clips")
    run_stage("--augment_clips")
    run_stage("--train_model")

    if not model_path.exists():
        raise RuntimeError(f"ONNX export failed; model not found: {model_path}")

    model = Model(wakeword_models=[str(model_path)])
    loaded_model_name = list(model.models.keys())[0]
    print(f"Loaded exported model: {loaded_model_name}", flush=True)

    positive_files = sorted((output_dir / model_name / "positive_test").glob("*.wav"))[:20]
    negative_files = sorted((output_dir / model_name / "negative_test").glob("*.wav"))[:20]

    positive_scores = []
    for path in positive_files:
        prediction = model.predict(read_wav_as_int16(path))
        score = prediction.get(loaded_model_name, 0.0)
        if isinstance(score, (list, tuple, np.ndarray)):
            score = float(np.asarray(score).reshape(-1)[-1])
        positive_scores.append(float(score))

    negative_frames = 0
    negative_hits = 0
    for path in negative_files:
        sr, audio = wav.read(str(path))
        if audio.dtype != np.int16:
            audio = (audio * 32767).astype(np.int16)
        if audio.ndim > 1:
            audio = audio[:, 0]
        for i in range(0, max(0, len(audio) - 1280), 1280):
            frame = audio[i:i + 1280]
            if len(frame) < 1280:
                frame = np.pad(frame, (0, 1280 - len(frame)))
            prediction = model.predict(frame.astype(np.int16))
            score = prediction.get(loaded_model_name, 0.0)
            if isinstance(score, (list, tuple, np.ndarray)):
                score = float(np.asarray(score).reshape(-1)[-1])
            negative_frames += 1
            if float(score) >= 0.5:
                negative_hits += 1

    recall = (sum(1 for score in positive_scores if score >= 0.5) / len(positive_scores)) if positive_scores else 0.0
    fp_rate = (negative_hits / negative_frames) if negative_frames else 0.0
    estimated_fp_per_hour = fp_rate * (3600 * 16000 / 1280)

    metrics = {
        "model_path": str(model_path),
        "positive_samples": len(positive_scores),
        "negative_frames": negative_frames,
        "positive_mean_score": float(np.mean(positive_scores)) if positive_scores else 0.0,
        "recall_at_0.5": recall,
        "false_positive_rate_at_0.5": fp_rate,
        "estimated_false_positives_per_hour": estimated_fp_per_hour,
    }

    metrics_path = HERE / "smoke_metrics.json"
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)

    print("\n=== SMOKE TEST METRICS ===", flush=True)
    print(json.dumps(metrics, indent=2), flush=True)
    print(f"Metrics written to: {metrics_path}", flush=True)


if __name__ == "__main__":
    main()
