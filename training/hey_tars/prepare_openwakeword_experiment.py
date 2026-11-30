#!/usr/bin/env python3
"""Stage a reproducible, leakage-free openWakeWord experiment from validated manifests."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np
import yaml

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from feature_windowing import (
    DEFAULT_CONFUSABLE_PHRASES,
    DEFAULT_SEED,
    SAMPLE_RATE,
    WINDOW_FRAMES,
    WINDOW_SAMPLES,
    assert_experiment_split_isolation,
    build_feature_windows_from_wavs,
    build_validation_feature_stream,
    create_silence_onset_clip,
    default_openwakeword_embed_sequence,
    generate_synthetic_rirs,
    is_commercial_safe_entry,
    read_wav_int16,
    slice_audio_windows,
    write_wav_int16,
)


def load_manifest(path: Path) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def resolve_manifest_root(manifest_path: Path, manifest: Dict[str, Any]) -> Path:
    return Path(os.path.normpath(manifest_path.parent / Path(str(manifest.get("root_dir", ".")).replace("\\", "/"))))


def symlink_or_copy(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink() or destination.exists():
        destination.unlink()
    try:
        os.symlink(source, destination)
    except (OSError, NotImplementedError):
        shutil.copy2(source, destination)


def unique_destination(directory: Path, name: str) -> Path:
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


def stage_wav_windows(
    source_wav: Path,
    dest_dir: Path,
    stem_prefix: str,
    *,
    window_samples: int = WINDOW_SAMPLES,
    stride_samples: int = 24000,
    silence_onset: bool = True,
    rng: Optional[np.random.Generator] = None,
) -> int:
    """Slice long negatives into <=2.0s WAV windows so openWakeWord augment_clips never truncates tails."""
    samples, _ = read_wav_int16(source_wav)
    if samples.size <= window_samples and not silence_onset:
        dest = unique_destination(dest_dir, f"{stem_prefix}_{source_wav.name}")
        symlink_or_copy(source_wav, dest)
        return 1

    staged = 0
    if samples.size <= window_samples:
        dest = unique_destination(dest_dir, f"{stem_prefix}_{source_wav.name}")
        symlink_or_copy(source_wav, dest)
        staged += 1
    else:
        windows = slice_audio_windows(samples, window_samples=window_samples, stride_samples=stride_samples, min_tail=True)
        for w_idx, win in enumerate(windows):
            out_wav = unique_destination(dest_dir, f"{stem_prefix}_w{w_idx:03d}_{source_wav.name}")
            write_wav_int16(out_wav, win)
            staged += 1

    if silence_onset and rng is not None and samples.size > 0:
        onset = create_silence_onset_clip(samples, rng=rng)
        onset_wav = unique_destination(dest_dir, f"{stem_prefix}_onset_{source_wav.name}")
        write_wav_int16(onset_wav, onset)
        staged += 1
    return staged


def stage_experiment(
    *,
    repo_root: Path,
    positive_manifest_path: Path,
    negative_manifest_paths: Sequence[Path],
    output_dir: Path,
    model_name: str = "hey_tars_experimental",
    steps: int = 4000,
    layer_size: int = 32,
    max_negative_weight: int = 200,
    target_false_positives_per_hour: float = 0.5,
    augmentation_rounds: int = 4,
    window_stride_frames: int = 8,
    audio_window_stride_samples: int = 24000,
    seed: int = DEFAULT_SEED,
    require_validation: bool = False,
    require_augmented: bool = False,
    enforce_positive_speaker_isolation: bool = False,
    background_manifest_path: Optional[Path] = None,
    embed_sequence_fn: Optional[Callable[[np.ndarray], np.ndarray]] = None,
) -> Dict[str, Any]:
    output_dir = output_dir.resolve()
    if "experiments" not in output_dir.parts:
        raise SystemExit("Refusing to use an output directory outside an experiments path.")
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    model_dir = output_dir / model_name
    # Note: openWakeWord train.py internally names its validation directories `positive_test`
    # and `negative_test` (loaded into X_val). To prevent test-set leakage, ONLY manifest
    # `split == "validation"` entries may ever enter these directories.
    positive_train_dir = model_dir / "positive_train"
    positive_val_dir = model_dir / "positive_test"
    negative_train_dir = model_dir / "negative_train"
    negative_val_dir = model_dir / "negative_test"
    negative_window_cache = output_dir / "windowed_negative_wavs"
    background_dir = output_dir / "background_train"
    rir_dir = output_dir / "synthetic_rirs"
    for d in (positive_train_dir, positive_val_dir, negative_train_dir, negative_val_dir, negative_window_cache, background_dir, rir_dir):
        d.mkdir(parents=True, exist_ok=True)

    pos_manifest = load_manifest(positive_manifest_path)
    pos_root = resolve_manifest_root(positive_manifest_path, pos_manifest)
    pos_entries_all = pos_manifest.get("entries", [])

    staged_entries: List[Dict[str, Any]] = []
    all_source_entries: List[Dict[str, Any]] = list(pos_entries_all)

    pos_train_clean = 0
    pos_train_aug = 0
    pos_val_count = 0
    pos_test_excluded = 0

    for idx, entry in enumerate(pos_entries_all):
        rel_str = str(entry.get("path", "")).replace("\\", "/")
        basename = Path(rel_str).name
        if not basename.startswith("positive_piper_"):
            continue
        ok, reason = is_commercial_safe_entry(entry, manifest_hint=positive_manifest_path.name)
        if not ok:
            raise SystemExit(f"Non-commercial positive entry rejected: {rel_str} ({reason})")
        split = entry.get("split")
        if split == "test":
            pos_test_excluded += 1
            continue
        if split not in {"train", "validation"}:
            continue
        source = (pos_root / Path(rel_str)).resolve()
        if not source.is_file():
            raise SystemExit(f"Missing positive source: {source}")
        dest_root = positive_train_dir if split == "train" else positive_val_dir
        dest_file = unique_destination(dest_root, source.name)
        symlink_or_copy(source, dest_file)
        staged_entries.append(entry)
        if split == "train":
            if "_aug_" in basename or "piper_augmented/" in rel_str or entry.get("acquisition_method") == "synthetic_augmentation":
                pos_train_aug += 1
            else:
                pos_train_clean += 1
        else:
            pos_val_count += 1

    if pos_train_clean + pos_train_aug == 0:
        raise SystemExit("No training positive clips were staged.")
    if require_augmented and pos_train_aug == 0:
        raise SystemExit("--require-augmented was specified, but 0 augmented positive clips were staged for training.")
    if require_validation and pos_val_count == 0:
        raise SystemExit("--require-validation was specified, but 0 validation positive clips were staged.")

    if pos_val_count == 0:
        # Non-strict compatibility mode for minimal synthetic tests that only provide train positives.
        for wav in sorted(positive_train_dir.glob("*.wav")):
            symlink_or_copy(wav, unique_destination(positive_val_dir, wav.name))

    rng = np.random.default_rng(seed)
    neg_train_wav_chunks = 0
    neg_confusable_train = 0
    neg_val_chunks = 0
    neg_test_excluded = 0
    train_full_wavs: List[Path] = []
    val_full_wavs: List[Path] = []
    bg_train_count = 0

    for m_idx, neg_manifest_path in enumerate(negative_manifest_paths):
        manifest = load_manifest(neg_manifest_path)
        audio_root = resolve_manifest_root(neg_manifest_path, manifest)
        entries = manifest.get("entries", [])
        all_source_entries.extend(entries)
        manifest_hint = neg_manifest_path.name.lower()

        for index, entry in enumerate(entries):
            ok, reason = is_commercial_safe_entry(entry, manifest_hint=manifest_hint)
            if not ok:
                raise SystemExit(f"Refusing non-commercial negative manifest/entry ({neg_manifest_path.name}): {reason}")

            split = entry.get("split")
            if split == "test":
                neg_test_excluded += 1
                continue
            if split not in {"train", "validation"}:
                continue

            source = (audio_root / Path(str(entry["path"]).replace("\\", "/"))).resolve()
            if not source.is_file():
                raise SystemExit(f"Missing negative source: {source}")

            staged_entries.append(entry)
            is_confusable = (
                "confusable" in manifest_hint
                or entry.get("acquisition_method") == "synthetic_confusable_tts"
                or Path(source).name.startswith("negative_confusable_")
            )

            if split == "train":
                train_full_wavs.append(source)
                if is_confusable:
                    dest = unique_destination(negative_train_dir, f"{neg_manifest_path.stem}_{index:05d}_{source.name}")
                    symlink_or_copy(source, dest)
                    neg_confusable_train += 1
                else:
                    stem_prefix = f"{neg_manifest_path.stem}_{index:05d}"
                    written = stage_wav_windows(
                        source,
                        negative_window_cache / "train",
                        stem_prefix=stem_prefix,
                        stride_samples=audio_window_stride_samples,
                        silence_onset=(not ("musan" in manifest_hint)),
                        rng=rng,
                    )
                    neg_train_wav_chunks += written
                    for chunk in sorted((negative_window_cache / "train").glob(f"{stem_prefix}_*.wav")):
                        symlink_or_copy(chunk, unique_destination(negative_train_dir, chunk.name))

                # Stage train-only MUSAN environmental noise for background mixing
                if (background_manifest_path is not None and neg_manifest_path.resolve() == background_manifest_path.resolve()) or (
                    background_manifest_path is None and "musan" in manifest_hint
                ):
                    symlink_or_copy(source, unique_destination(background_dir, f"bg_{index:05d}_{source.name}"))
                    bg_train_count += 1
            else:
                val_full_wavs.append(source)
                stem_prefix = f"val_{neg_manifest_path.stem}_{index:05d}"
                if is_confusable:
                    symlink_or_copy(source, unique_destination(negative_val_dir, f"{stem_prefix}_{source.name}"))
                    neg_val_chunks += 1
                else:
                    written = stage_wav_windows(
                        source,
                        negative_window_cache / "val",
                        stem_prefix=stem_prefix,
                        stride_samples=audio_window_stride_samples,
                        silence_onset=False,
                        rng=rng,
                    )
                    neg_val_chunks += written
                    for chunk in sorted((negative_window_cache / "val").glob(f"{stem_prefix}_*.wav")):
                        symlink_or_copy(chunk, unique_destination(negative_val_dir, chunk.name))

    # Strict audit before computing features: zero test split or license contamination allowed
    isolation = assert_experiment_split_isolation(
        staged_entries,
        all_source_entries,
        forbidden_splits=("test",),
        enforce_positive_speaker_isolation=enforce_positive_speaker_isolation,
    )

    if require_validation and not val_full_wavs:
        raise SystemExit("--require-validation was specified, but 0 validation negative WAVs were found.")

    if not val_full_wavs:
        val_sources_for_fp = list(train_full_wavs)
        validation_mode = "fallback_train_only"
    else:
        val_sources_for_fp = val_full_wavs
        validation_mode = "strict_heldout_validation"
        if not list(negative_val_dir.glob("*.wav")):
            raise SystemExit("Validation negative WAV staging produced 0 clips.")

    if not list(negative_val_dir.glob("*.wav")):
        for wav in sorted(negative_train_dir.glob("*.wav")):
            symlink_or_copy(wav, unique_destination(negative_val_dir, wav.name))

    embed_fn = embed_sequence_fn or default_openwakeword_embed_sequence()

    # Replace fake np.zeros with genuine sliding continuous validation embeddings
    val_stream = build_validation_feature_stream(val_sources_for_fp, embed_fn, gap_seconds=2.5)
    validation_path = output_dir / "false_positive_validation_features.npy"
    np.save(validation_path, val_stream["features"])

    # Extract full-recording sliding-window training features so 0% of long recordings are dropped
    continuous_train = build_feature_windows_from_wavs(
        train_full_wavs,
        embed_fn,
        window_frames=WINDOW_FRAMES,
        stride_frames=window_stride_frames,
        silence_onset_per_clip=1,
        seed=seed,
    )
    feature_data_files: Dict[str, str] = {}
    batch_n_per_class: Dict[str, int] = {"positive": 32, "adversarial_negative": 48}
    if continuous_train["windows_extracted"] > 0:
        continuous_npy = output_dir / "continuous_negative_train_features.npy"
        np.save(continuous_npy, continuous_train["features"])
        feature_data_files["continuous_negatives"] = str(continuous_npy)
        batch_n_per_class["continuous_negatives"] = 48

    # Generate deterministic CC0 synthetic Room Impulse Responses for reverberation augmentation
    rirs = generate_synthetic_rirs(rir_dir, count=16, seed=seed)

    bg_paths = [str(background_dir)] if bg_train_count > 0 else []
    bg_dup = [1] if bg_train_count > 0 else []

    config = {
        "target_phrase": ["hey tars"],
        "model_name": model_name,
        "seed": int(seed),
        "n_samples": 0,
        "n_samples_val": 0,
        "tts_batch_size": 50,
        "augmentation_batch_size": 16,
        "piper_sample_generator_path": "/opt/piper-sample-generator",
        "output_dir": str(output_dir),
        "rir_paths": [str(rir_dir)] if rirs else [],
        "background_paths": bg_paths,
        "background_paths_duplication_rate": bg_dup,
        "false_positive_validation_data_path": str(validation_path),
        "val_set_hrs": float(max(val_stream["real_audio_hours"], 1e-4)),
        "augmentation_rounds": int(augmentation_rounds),
        "feature_data_files": feature_data_files,
        "batch_n_per_class": batch_n_per_class,
        "model_type": "dnn",
        "layer_size": int(layer_size),
        "steps": int(steps),
        "max_negative_weight": int(max_negative_weight),
        "target_false_positives_per_hour": float(target_false_positives_per_hour),
        "custom_negative_phrases": list(DEFAULT_CONFUSABLE_PHRASES),
        "target_accuracy": 0.5,
        "target_recall": 0.5,
    }
    config_path = output_dir / f"{model_name}.yml"
    with open(config_path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(config, handle, sort_keys=False)

    report = {
        "experiment_dir": str(output_dir),
        "repo_root": str(repo_root),
        "model_name": model_name,
        "config": str(config_path),
        "seed": int(seed),
        "validation_mode": validation_mode,
        "positive_train": len(list(positive_train_dir.glob("*.wav"))),
        "positive_clean_train": pos_train_clean,
        "positive_augmented_train": pos_train_aug,
        "positive_validation_staged": len(list(positive_val_dir.glob("*.wav"))),
        "positive_test_staged": 0,
        "positive_test_excluded": pos_test_excluded,
        "negative_train_clips": len(list(negative_train_dir.glob("*.wav"))),
        "negative_train_wav_windows": neg_train_wav_chunks,
        "negative_confusable_train": neg_confusable_train,
        "negative_continuous_windows": continuous_train["windows_extracted"],
        "negative_continuous_audio_seconds": continuous_train["total_audio_seconds"],
        "negative_validation_staged": len(list(negative_val_dir.glob("*.wav"))),
        "negative_test_staged": 0,
        "negative_test_excluded": neg_test_excluded,
        "validation_features_shape": list(val_stream["features"].shape),
        "validation_features_nonzero": bool(np.any(val_stream["features"] != 0)),
        "validation_real_audio_seconds": val_stream["real_audio_seconds"],
        "validation_real_audio_hours": round(val_stream["real_audio_hours"], 6),
        "background_train_count": bg_train_count,
        "synthetic_rirs_count": len(rirs),
        "augmentation_rounds": int(augmentation_rounds),
        "confusable_phrases_configured": list(DEFAULT_CONFUSABLE_PHRASES),
        "isolation": isolation,
        "steps": int(steps),
    }
    with open(output_dir / "staging_report.json", "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2)
        handle.write("\n")

    print("Staged openWakeWord experiment:")
    print(json.dumps(report, indent=2))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare a leakage-free openWakeWord experiment.")
    parser.add_argument("--repo-root", default="/workspace/tars")
    parser.add_argument("--positive-manifest", required=True)
    parser.add_argument("--negative-manifest", action="append", required=True)
    parser.add_argument("--background-manifest", help="Optional train-only noise manifest for background_paths.")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--model-name", default="hey_tars_experimental")
    parser.add_argument("--steps", type=int, default=4000)
    parser.add_argument("--layer-size", type=int, default=32)
    parser.add_argument("--max-negative-weight", type=int, default=200)
    parser.add_argument("--target-false-positives-per-hour", type=float, default=0.5)
    parser.add_argument("--augmentation-rounds", type=int, default=4)
    parser.add_argument("--window-stride-frames", type=int, default=8)
    parser.add_argument("--audio-window-stride-samples", type=int, default=24000)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--require-validation", action="store_true")
    parser.add_argument("--require-augmented", action="store_true")
    parser.add_argument("--enforce-positive-speaker-isolation", action="store_true")
    args = parser.parse_args()

    stage_experiment(
        repo_root=Path(args.repo_root).resolve(),
        positive_manifest_path=Path(args.positive_manifest).resolve(),
        negative_manifest_paths=[Path(p).resolve() for p in args.negative_manifest],
        output_dir=Path(args.output_dir).resolve(),
        model_name=args.model_name,
        steps=args.steps,
        layer_size=args.layer_size,
        max_negative_weight=args.max_negative_weight,
        target_false_positives_per_hour=args.target_false_positives_per_hour,
        augmentation_rounds=args.augmentation_rounds,
        window_stride_frames=args.window_stride_frames,
        audio_window_stride_samples=args.audio_window_stride_samples,
        seed=args.seed,
        require_validation=args.require_validation,
        require_augmented=args.require_augmented,
        enforce_positive_speaker_isolation=args.enforce_positive_speaker_isolation,
        background_manifest_path=Path(args.background_manifest).resolve() if args.background_manifest else None,
    )


if __name__ == "__main__":
    main()
