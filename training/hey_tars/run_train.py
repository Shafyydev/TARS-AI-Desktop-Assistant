#!/usr/bin/env python3
"""Deterministic wrapper for openWakeWord training that eliminates data bugs and worker duplication."""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from feature_windowing import DEFAULT_SEED, ShuffledMmapBatchGenerator, set_deterministic_seed

TRAIN_PATH = "/opt/openwakeword/openwakeword/train.py"


def patch_openwakeword_train_source(source: str, seed: int = DEFAULT_SEED) -> str:
    """Apply verified Rank-1 training fixes to upstream openwakeword/train.py source."""
    # 1. Strip optional ONNX -> TFLite conversion block (unsupported in TensorFlow-free Docker image)
    filtered = []
    skip = False
    for line in source.splitlines(keepends=True):
        if "Convert the model from onnx to tflite format" in line:
            skip = True
            continue
        if skip and ".tflite" in line and line.strip().endswith("))"):
            skip = False
            continue
        if skip:
            continue
        filtered.append(line)
    patched = "".join(filtered)

    # 2. Keep stable negative weighting (constant 1) instead of extreme ramp collapse
    weight_target = "weights = np.linspace(1, max_negative_weight, int(steps)).tolist()"
    if weight_target not in patched:
        raise RuntimeError(f"Expected weight schedule line missing in {TRAIN_PATH}")
    patched = patched.replace(weight_target, "weights = [1]")

    # 3. Replace hardcoded 11.3 validation hours with real duration recorded in config
    val_hrs_target = "val_set_hrs = 11.3"
    if val_hrs_target not in patched:
        raise RuntimeError(f"Expected '{val_hrs_target}' missing in {TRAIN_PATH}")
    patched = patched.replace(
        val_hrs_target,
        'val_set_hrs = max(float(getattr(self, "_tars_val_set_hrs", 11.3)), 1e-4)',
    )

    # 4. Fix openWakeWord n_total bug so augmentation_rounds > 1 are actually written to mmap
    round_replacements = [
        (
            "compute_features_from_generator(positive_clips_train_generator, n_total=len(os.listdir(positive_train_output_dir)),",
            "compute_features_from_generator(positive_clips_train_generator, n_total=len(positive_clips_train),",
        ),
        (
            "compute_features_from_generator(negative_clips_train_generator, n_total=len(os.listdir(negative_train_output_dir)),",
            "compute_features_from_generator(negative_clips_train_generator, n_total=len(negative_clips_train),",
        ),
        (
            "compute_features_from_generator(positive_clips_test_generator, n_total=len(os.listdir(positive_test_output_dir)),",
            "compute_features_from_generator(positive_clips_test_generator, n_total=len(positive_clips_test),",
        ),
        (
            "compute_features_from_generator(negative_clips_test_generator, n_total=len(os.listdir(negative_test_output_dir)),",
            "compute_features_from_generator(negative_clips_test_generator, n_total=len(negative_clips_test),",
        ),
    ]
    for old_s, new_s in round_replacements:
        if old_s not in patched:
            raise RuntimeError(f"Expected feature generation line missing: {old_s}")
        patched = patched.replace(old_s, new_s, 1)

    # 5. Bind real val_set_hrs + deterministic batch generator + single-worker DataLoader (no worker duplication)
    model_init_target = 'oww = Model(n_classes=1, input_shape=input_shape, model_type=config["model_type"],'
    if model_init_target not in patched:
        raise RuntimeError("Expected Model(...) initialization line missing")
    patched = patched.replace(
        model_init_target,
        "set_deterministic_seed(int(config.get('seed', "
        + str(int(seed))
        + ")))\n        "
        + model_init_target,
        1,
    )

    batch_target = """        batch_generator = mmap_batch_generator(
            config["feature_data_files"],
            n_per_class=config["batch_n_per_class"],
            data_transform_funcs=data_transforms,
            label_transform_funcs=label_transforms
        )"""
    if batch_target not in patched:
        raise RuntimeError("Expected mmap_batch_generator instantiation block missing")
    patched = patched.replace(
        batch_target,
        """        oww._tars_val_set_hrs = float(config.get("val_set_hrs", 11.3))
        batch_generator = ShuffledMmapBatchGenerator(
            config["feature_data_files"],
            n_per_class=config["batch_n_per_class"],
            data_transform_funcs=data_transforms,
            label_transform_funcs=label_transforms,
            seed=int(config.get("seed", """
        + str(int(seed))
        + """)),
        )""",
        1,
    )

    loader_target = """        X_train = torch.utils.data.DataLoader(IterDataset(batch_generator),
                                              batch_size=None, num_workers=n_cpus, prefetch_factor=16)"""
    if loader_target not in patched:
        raise RuntimeError("Expected DataLoader(..., num_workers=n_cpus, prefetch_factor=16) block missing")
    patched = patched.replace(
        loader_target,
        "        X_train = torch.utils.data.DataLoader(IterDataset(batch_generator), batch_size=None, num_workers=0)",
        1,
    )

    # 6. Log sample coverage after training finishes
    export_target = 'oww.export_model(model=best_model, model_name=config["model_name"], output_dir=config["output_dir"])'
    if export_target not in patched:
        raise RuntimeError("Expected oww.export_model line missing")
    patched = patched.replace(
        export_target,
        export_target
        + '\n        logging.info("TARS sample coverage report: %s", batch_generator.coverage_report())',
        1,
    )
    return patched


def main() -> None:
    openwakeword_root = os.environ.get("OPENWAKEWORD_REPO_DIR", "/opt/openwakeword")
    if openwakeword_root not in sys.path:
        sys.path.insert(0, openwakeword_root)
    train_path = os.path.join(openwakeword_root, "openwakeword", "train.py")

    set_deterministic_seed(DEFAULT_SEED)
    with open(train_path, "r", encoding="utf-8") as handle:
        source = handle.read()

    patched = patch_openwakeword_train_source(source, seed=DEFAULT_SEED)
    namespace = {
        "__name__": "__main__",
        "__file__": train_path,
        "ShuffledMmapBatchGenerator": ShuffledMmapBatchGenerator,
        "set_deterministic_seed": set_deterministic_seed,
    }
    exec(compile(patched, train_path, "exec"), namespace)


if __name__ == "__main__":
    main()
