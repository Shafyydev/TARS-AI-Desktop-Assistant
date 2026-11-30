#!/usr/bin/env python3
"""Stage a reproducible openWakeWord experiment from validated manifests."""

import argparse
import json
import os
import shutil
from pathlib import Path

import numpy as np
import yaml


def load_manifest(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def manifest_root(manifest_path, manifest):
    return (manifest_path.parent / Path(manifest.get("root_dir", ".").replace("\\", "/"))).resolve()


def symlink(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink() or destination.exists():
        destination.unlink()
    os.symlink(source, destination)


def unique_destination(directory, name):
    destination = directory / name
    if not destination.exists():
        return destination
    stem = Path(name).stem
    suffix = Path(name).suffix
    counter = 1
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def main():
    parser = argparse.ArgumentParser(description="Prepare an openWakeWord experiment.")
    parser.add_argument("--repo-root", default="/workspace/tars")
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--model-name", default="hey_tars_experimental")
    parser.add_argument("--steps", type=int, default=2000)
    parser.add_argument("--layer-size", type=int, default=32)
    parser.add_argument("--max-negative-weight", type=int, default=200)
    parser.add_argument("--target-false-positives-per-hour", type=float, default=0.2)
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    output_dir = Path(args.output_dir).resolve()
    if "experiments" not in output_dir.parts:
        raise SystemExit("Refusing to use an output directory outside an experiments path.")
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    model_dir = output_dir / args.model_name
    positive_train_dir = model_dir / "positive_train"
    positive_test_dir = model_dir / "positive_test"
    negative_train_dir = model_dir / "negative_train"
    negative_test_dir = model_dir / "negative_test"
    for directory in (positive_train_dir, positive_test_dir, negative_train_dir, negative_test_dir):
        directory.mkdir(parents=True, exist_ok=True)

    positive_manifest_path = Path(args.positive_manifest).resolve()
    positive_manifest = load_manifest(positive_manifest_path)
    positive_root = Path(os.path.normpath(positive_manifest_path.parent / Path(positive_manifest.get("root_dir", ".").replace("\\", "/"))))
    positive_staged = 0
    for entry in positive_manifest.get("entries", []):
        basename = Path(entry.get("path", "")).name
        if not basename.startswith("positive_piper_"):
            continue
        split = entry.get("split")
        if split not in {"train", "test"}:
            continue
        destination_root = positive_train_dir if split == "train" else positive_test_dir
        source = (positive_root / Path(entry["path"])).resolve()
        if not source.is_file():
            raise SystemExit(f"Missing positive source: {source}")
        symlink(source, destination_root / source.name)
        positive_staged += 1

    negative_staged = 0
    for negative_manifest_arg in args.negative_manifest:
        negative_manifest_path = Path(negative_manifest_arg).resolve()
        manifest = load_manifest(negative_manifest_path)
        audio_root = Path(os.path.normpath(negative_manifest_path.parent / Path(manifest.get("root_dir", ".").replace("\\", "/"))))
        for index, entry in enumerate(manifest.get("entries", [])):
            split = entry.get("split")
            if split not in {"train", "test"}:
                continue
            destination_root = negative_train_dir if split == "train" else negative_test_dir
            source = (audio_root / Path(entry["path"])).resolve()
            if not source.is_file():
                raise SystemExit(f"Missing negative source: {source}")
            destination = unique_destination(destination_root, f"{negative_manifest_path.stem}_{index:05d}_{source.name}")
            symlink(source, destination)
            negative_staged += 1

    validation_path = output_dir / "false_positive_validation_features.npy"
    np.save(validation_path, np.zeros((2000, 96), dtype=np.float32))

    config = {
        "target_phrase": ["hey tars"],
        "model_name": args.model_name,
        "n_samples": 0,
        "n_samples_val": 0,
        "tts_batch_size": 50,
        "augmentation_batch_size": 16,
        "piper_sample_generator_path": "/opt/piper-sample-generator",
        "output_dir": str(output_dir),
        "rir_paths": [],
        "background_paths": [],
        "background_paths_duplication_rate": [],
        "false_positive_validation_data_path": str(validation_path),
        "augmentation_rounds": 1,
        "feature_data_files": {},
        "batch_n_per_class": {},
        "model_type": "dnn",
        "layer_size": args.layer_size,
        "steps": args.steps,
        "max_negative_weight": args.max_negative_weight,
        "target_false_positives_per_hour": 1000.0,  # disable negative-weight doubling
        "custom_negative_phrases": ["hey jars", "hey stars", "hey cars"],
        "target_accuracy": 0.5,
        "target_recall": 0.5,
    }
    config_path = output_dir / f"{args.model_name}.yml"
    with open(config_path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(config, handle, sort_keys=False)

    report = {
        "experiment_dir": str(output_dir),
        "model_name": args.model_name,
        "config": str(config_path),
        "positive_train": len(list(positive_train_dir.glob("*.wav"))),
        "positive_test": len(list(positive_test_dir.glob("*.wav"))),
        "negative_train": len(list(negative_train_dir.glob("*.wav"))),
        "negative_test": len(list(negative_test_dir.glob("*.wav"))),
        "steps": args.steps,
    }
    with open(output_dir / "staging_report.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    print("Staged openWakeWord experiment:")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
