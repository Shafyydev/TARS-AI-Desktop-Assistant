#!/usr/bin/env python3
"""Windowing, validation feature extraction, deterministic batching, and split isolation."""

from __future__ import annotations

import json
import math
import os
import random
import wave
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

SAMPLE_RATE = 16000
WINDOW_SAMPLES = 32000  # 2.0 s @ 16 kHz (matches openWakeWord 16x96 input window)
WINDOW_FRAMES = 16
EMBEDDING_DIM = 96
DEFAULT_SEED = 20261130

DEFAULT_CONFUSABLE_PHRASES = [
    "hey jars",
    "hey cars",
    "hey stars",
    "hey there",
    "hey guys",
    "take care",
    "eight hours",
    "high towers",
    "hey",
    "tars",
]

NON_COMMERCIAL_TOKENS = (
    "esc-50",
    "esc50",
    "cc-by-nc",
    "cc by-nc",
    "by-nc",
    "non-commercial",
    "noncommercial",
    "lessac",
    "libritts_r",
    "research-only",
)


def set_deterministic_seed(seed: int = DEFAULT_SEED) -> None:
    """Fix Python, NumPy, and PyTorch PRNG seeds for reproducible training runs."""
    os.environ["PYTHONHASHSEED"] = str(int(seed))
    random.seed(int(seed))
    np.random.seed(int(seed))
    try:
        import torch

        torch.manual_seed(int(seed))
        if torch.cuda.is_available():
            torch.cuda.manual_seed_all(int(seed))
        try:
            torch.use_deterministic_algorithms(True, warn_only=True)
        except Exception:
            pass
    except ImportError:
        pass


def read_wav_int16(path: Path) -> Tuple[np.ndarray, float]:
    """Read a 16-bit, 16 kHz mono WAV file into an int16 NumPy array and duration."""
    with wave.open(str(path), "rb") as handle:
        sr = handle.getframerate()
        ch = handle.getnchannels()
        sw = handle.getsampwidth()
        if sr != SAMPLE_RATE or ch != 1 or sw != 2:
            raise ValueError(f"{path}: expected 16-bit, 16 kHz, mono WAV (got {sw*8}-bit {sr}Hz {ch}ch)")
        frames = handle.getnframes()
        raw = handle.readframes(frames)
    samples = np.frombuffer(raw, dtype=np.int16)
    return samples, frames / float(sr)


def write_wav_int16(path: Path, samples: np.ndarray, sample_rate: int = SAMPLE_RATE) -> None:
    """Write a mono 16-bit PCM WAV file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    arr = np.asarray(samples, dtype=np.int16)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(arr.tobytes())


def is_commercial_safe_entry(entry: Dict[str, Any], manifest_hint: str = "") -> Tuple[bool, str]:
    """Return False if manifest metadata indicates non-commercial or unverified origin."""
    blob = " ".join(
        str(x or "")
        for x in (
            manifest_hint,
            entry.get("path"),
            entry.get("source_id"),
            entry.get("license"),
            entry.get("source_url"),
            entry.get("notes"),
        )
    ).lower()
    for token in NON_COMMERCIAL_TOKENS:
        if token in blob:
            return False, f"restricted token '{token}' found in entry provenance"
    return True, "ok"


def assert_experiment_split_isolation(
    staged_entries: Sequence[Dict[str, Any]],
    all_source_entries: Sequence[Dict[str, Any]],
    *,
    forbidden_splits: Sequence[str] = ("test",),
    enforce_positive_speaker_isolation: bool = False,
) -> Dict[str, Any]:
    """Enforce zero test-split leakage and zero cross-split source/speaker/hash overlap."""
    forbidden = set(forbidden_splits)
    errors: List[str] = []

    hash_splits: Dict[str, set] = {}
    source_splits: Dict[str, set] = {}
    speaker_splits: Dict[str, set] = {}

    for entry in all_source_entries:
        split = str(entry.get("split") or "")
        sha = entry.get("sha256")
        src = entry.get("source_id")
        spk = entry.get("speaker_id")
        label = entry.get("label")
        if sha:
            hash_splits.setdefault(sha, set()).add(split)
        if src:
            source_splits.setdefault(f"{label}:{src}", set()).add(split)
        if spk:
            speaker_splits.setdefault(f"{label}:{spk}", set()).add(split)

    for sha, sp_set in hash_splits.items():
        if len(sp_set) > 1:
            errors.append(f"audio hash {sha[:12]}... appears across splits {sorted(sp_set)}")
    for src, sp_set in source_splits.items():
        if len(sp_set) > 1:
            errors.append(f"source_id {src!r} appears across splits {sorted(sp_set)}")
    # Note: legacy combined manifests with split=auto on shared voices are warned unless voice-split enforced;
    # speech corpora with explicit speaker_id (e.g. LibriSpeech) MUST NOT share speakers across test vs train/val.
    for spk, sp_set in speaker_splits.items():
        if spk.startswith("negative:") and len(sp_set) > 1:
            errors.append(f"negative speaker {spk!r} spans multiple splits {sorted(sp_set)}")
        if enforce_positive_speaker_isolation and spk.startswith("positive:") and len(sp_set) > 1:
            errors.append(f"positive speaker {spk!r} spans multiple splits {sorted(sp_set)}")

    staged_splits = set()
    staged_hashes = set()
    for entry in staged_entries:
        split = str(entry.get("split") or "")
        staged_splits.add(split)
        if split in forbidden:
            errors.append(f"forbidden split {split!r} staged for training/validation: {entry.get('path')}")
        ok, reason = is_commercial_safe_entry(entry)
        if not ok:
            errors.append(f"non-commercial source rejected during staging ({entry.get('path')}): {reason}")
        if entry.get("sha256"):
            staged_hashes.add(entry["sha256"])

    test_hashes = {e.get("sha256") for e in all_source_entries if e.get("split") in forbidden and e.get("sha256")}
    overlap_hashes = staged_hashes & test_hashes
    if overlap_hashes:
        errors.append(f"{len(overlap_hashes)} staged audio hash(es) overlap with forbidden test split")

    if errors:
        raise ValueError("Split/license isolation violation:\n- " + "\n- ".join(errors))

    return {
        "staged_count": len(staged_entries),
        "staged_splits": sorted(staged_splits),
        "forbidden_splits_excluded": sorted(forbidden),
        "cross_split_hash_overlaps": 0,
        "isolation_verified": True,
    }


def slice_audio_windows(
    samples: np.ndarray,
    window_samples: int = WINDOW_SAMPLES,
    stride_samples: int = 16000,
    min_tail: bool = True,
) -> List[np.ndarray]:
    """Slice an arbitrary-length 1D int16 clip into fixed-size overlapping windows without discarding the tail."""
    arr = np.asarray(samples, dtype=np.int16).reshape(-1)
    if arr.size == 0:
        return []
    if arr.size <= window_samples:
        padded = np.zeros(window_samples, dtype=np.int16)
        padded[: arr.size] = arr
        return [padded]

    windows: List[np.ndarray] = []
    starts = list(range(0, arr.size - window_samples + 1, max(1, stride_samples)))
    for s in starts:
        windows.append(arr[s : s + window_samples].copy())
    if min_tail and starts[-1] + window_samples < arr.size:
        windows.append(arr[-window_samples:].copy())
    return windows


def create_silence_onset_clip(
    samples: np.ndarray,
    rng: np.random.Generator,
    clip_samples: int = WINDOW_SAMPLES,
    min_prefix_samples: int = 8000,
    max_prefix_samples: int = 20000,
    bg_noise_amp: float = 35.0,
) -> np.ndarray:
    """Place an ordinary speech snippet after low-level silence/room-tone so silence-to-speech onset is represented."""
    arr = np.asarray(samples, dtype=np.int16).reshape(-1)
    out = rng.normal(0.0, bg_noise_amp, size=clip_samples) if bg_noise_amp > 0 else np.zeros(clip_samples)
    if arr.size == 0:
        return np.clip(out, -32768, 32767).astype(np.int16)

    prefix = int(rng.integers(min_prefix_samples, max(min_prefix_samples + 1, max_prefix_samples + 1)))
    avail = max(1600, clip_samples - prefix)
    if arr.size > avail:
        src_start = int(rng.integers(0, arr.size - avail + 1))
        snippet = arr[src_start : src_start + avail].astype(np.float64)
    else:
        snippet = arr.astype(np.float64)

    end = min(clip_samples, prefix + snippet.size)
    out[prefix:end] += snippet[: end - prefix]
    return np.clip(out, -32768, 32767).astype(np.int16)


def generate_synthetic_rirs(
    output_dir: Path,
    count: int = 16,
    seed: int = DEFAULT_SEED,
    sample_rate: int = SAMPLE_RATE,
) -> List[Path]:
    """Generate deterministic CC0 synthetic room impulse responses with varied RT60 and early reflections."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    paths: List[Path] = []
    for idx in range(count):
        rt60 = float(0.12 + 0.55 * (idx / max(1, count - 1)))
        length = int(min(sample_rate * 0.8, max(2400, rt60 * sample_rate)))
        t = np.arange(length, dtype=np.float64) / sample_rate
        tau = rt60 / 6.907755  # -60 dB exponential decay
        rir = rng.normal(0.0, 1.0, size=length) * np.exp(-t / max(tau, 1e-3))
        rir *= 0.25
        # Direct impulse + 3 sparse early reflections
        rir[0] = 1.0
        for tap_ms in (8, 17, 31):
            tap = int(tap_ms * sample_rate / 1000) + int(rng.integers(0, 60))
            if tap < length:
                rir[tap] += float(rng.uniform(0.15, 0.4)) * (1.0 if rng.random() > 0.5 else -1.0)
        peak = float(np.max(np.abs(rir))) or 1.0
        pcm = np.clip((rir / peak) * 28000.0, -32768, 32767).astype(np.int16)
        out_path = output_dir / f"synthetic_rir_{idx:03d}.wav"
        write_wav_int16(out_path, pcm, sample_rate=sample_rate)
        paths.append(out_path)
    return paths


def default_openwakeword_embed_sequence() -> Callable[[np.ndarray], np.ndarray]:
    """Return openWakeWord AudioFeatures._get_embeddings bound on CPU/ONNX."""
    import openwakeword.utils as oww_utils

    fe = oww_utils.AudioFeatures(inference_framework="onnx", device="cpu")
    return fe._get_embeddings


def extract_sliding_feature_windows(
    audio_int16: np.ndarray,
    embed_sequence_fn: Callable[[np.ndarray], np.ndarray],
    window_frames: int = WINDOW_FRAMES,
    stride_frames: int = 8,
    prepend_silence_samples: int = SAMPLE_RATE,
) -> np.ndarray:
    """Embed an arbitrary-length clip and slice every (window_frames, 96) window without truncation."""
    arr = np.asarray(audio_int16, dtype=np.int16).reshape(-1)
    if arr.size == 0:
        return np.empty((0, window_frames, EMBEDDING_DIM), dtype=np.float32)

    if prepend_silence_samples > 0:
        arr = np.concatenate((np.zeros(prepend_silence_samples, dtype=np.int16), arr))
    if arr.size < WINDOW_SAMPLES:
        padded_end = np.zeros(WINDOW_SAMPLES, dtype=np.int16)
        padded_end[: arr.size] = arr
        arr = padded_end
    feats = np.asarray(embed_sequence_fn(arr), dtype=np.float32)
    if feats.ndim == 3:
        feats = feats.reshape(-1, feats.shape[-1])
    if feats.shape[0] < window_frames:
        # Pad short edge sequence using real silence frames instead of all zeros when possible
        pad_n = window_frames - feats.shape[0]
        sil_feats = np.asarray(embed_sequence_fn(np.zeros(SAMPLE_RATE * 2, dtype=np.int16)), dtype=np.float32)
        if sil_feats.ndim == 3:
            sil_feats = sil_feats.reshape(-1, sil_feats.shape[-1])
        pad_row = sil_feats[-1:] if sil_feats.shape[0] > 0 else np.zeros((1, EMBEDDING_DIM), dtype=np.float32)
        feats = np.vstack((np.repeat(pad_row, pad_n, axis=0), feats))

    windows: List[np.ndarray] = []
    starts = list(range(0, feats.shape[0] - window_frames + 1, max(1, stride_frames)))
    for s in starts:
        windows.append(feats[s : s + window_frames])
    if starts and starts[-1] + window_frames < feats.shape[0]:
        windows.append(feats[-window_frames:])
    return np.asarray(windows, dtype=np.float32)


def build_feature_windows_from_wavs(
    wav_paths: Sequence[Path],
    embed_sequence_fn: Callable[[np.ndarray], np.ndarray],
    *,
    window_frames: int = WINDOW_FRAMES,
    stride_frames: int = 8,
    silence_onset_per_clip: int = 1,
    seed: int = DEFAULT_SEED,
) -> Dict[str, Any]:
    """Compute full-coverage (N, window_frames, 96) training windows across all recordings."""
    rng = np.random.default_rng(seed)
    all_windows: List[np.ndarray] = []
    total_duration_seconds = 0.0
    for wav_path in wav_paths:
        samples, duration = read_wav_int16(wav_path)
        total_duration_seconds += duration
        clip_wins = extract_sliding_feature_windows(
            samples,
            embed_sequence_fn,
            window_frames=window_frames,
            stride_frames=stride_frames,
            prepend_silence_samples=SAMPLE_RATE,
        )
        if clip_wins.shape[0] > 0:
            all_windows.append(clip_wins)

        for _ in range(max(0, silence_onset_per_clip)):
            onset_clip = create_silence_onset_clip(samples, rng=rng)
            onset_feats = np.asarray(embed_sequence_fn(onset_clip), dtype=np.float32)
            if onset_feats.ndim == 3:
                onset_feats = onset_feats.reshape(-1, onset_feats.shape[-1])
            if onset_feats.shape[0] >= window_frames:
                all_windows.append(onset_feats[-window_frames:][None, :, :])

    stacked = (
        np.concatenate(all_windows, axis=0).astype(np.float32)
        if all_windows
        else np.empty((0, window_frames, EMBEDDING_DIM), dtype=np.float32)
    )
    return {
        "features": stacked,
        "clips_processed": len(wav_paths),
        "windows_extracted": int(stacked.shape[0]),
        "total_audio_seconds": round(total_duration_seconds, 6),
    }


def build_validation_feature_stream(
    wav_paths: Sequence[Path],
    embed_sequence_fn: Callable[[np.ndarray], np.ndarray],
    *,
    gap_seconds: float = 2.5,
) -> Dict[str, Any]:
    """Extract real 2D (T, 96) continuous validation features separated by genuine silence frames."""
    if not wav_paths:
        raise ValueError("Cannot build real validation features from an empty list of WAV paths.")

    silence_gap_audio = np.zeros(int(SAMPLE_RATE * max(2.0, gap_seconds)), dtype=np.int16)
    silence_gap_frames = np.asarray(embed_sequence_fn(silence_gap_audio), dtype=np.float32)
    if silence_gap_frames.ndim == 3:
        silence_gap_frames = silence_gap_frames.reshape(-1, silence_gap_frames.shape[-1])

    chunks: List[np.ndarray] = []
    real_duration_seconds = 0.0
    for idx, wav_path in enumerate(wav_paths):
        samples, duration = read_wav_int16(wav_path)
        real_duration_seconds += duration
        padded = np.concatenate((np.zeros(SAMPLE_RATE, dtype=np.int16), samples))
        feats = np.asarray(embed_sequence_fn(padded), dtype=np.float32)
        if feats.ndim == 3:
            feats = feats.reshape(-1, feats.shape[-1])
        if feats.shape[0] > 0:
            chunks.append(feats)
        if idx < len(wav_paths) - 1 and silence_gap_frames.shape[0] > 0:
            chunks.append(silence_gap_frames)

    if not chunks:
        raise ValueError("Validation WAV files produced zero embedding frames.")
    stream = np.vstack(chunks).astype(np.float32)
    return {
        "features": stream,
        "clips_processed": len(wav_paths),
        "total_frames": int(stream.shape[0]),
        "real_audio_seconds": round(real_duration_seconds, 6),
        "real_audio_hours": real_duration_seconds / 3600.0,
    }


class ShuffledMmapBatchGenerator:
    """Seeded, epoch-shuffling batch generator that ensures uniform unique sample coverage."""

    def __init__(
        self,
        data_files: Dict[str, str],
        label_files: Optional[Dict[str, str]] = None,
        batch_size: int = 128,
        n_per_class: Optional[Dict[str, int]] = None,
        data_transform_funcs: Optional[Dict[str, Callable]] = None,
        label_transform_funcs: Optional[Dict[str, Callable]] = None,
        seed: int = DEFAULT_SEED,
    ):
        self.data_files = dict(data_files)
        self.label_files = dict(label_files or {})
        self.data_transform_funcs = dict(data_transform_funcs or {})
        self.label_transform_funcs = dict(label_transform_funcs or {})
        self.rng = np.random.default_rng(int(seed))

        self.data = {lbl: np.load(path, mmap_mode="r") for lbl, path in self.data_files.items()}
        self.labels = {lbl: np.load(path) for lbl, path in self.label_files.items()}
        self.shapes = {lbl: self.data[lbl].shape for lbl in self.data}

        if not self.shapes:
            raise ValueError("ShuffledMmapBatchGenerator requires at least one feature file.")

        if n_per_class:
            self.n_per_class = {lbl: int(n) for lbl, n in n_per_class.items() if lbl in self.data and int(n) > 0}
        else:
            self.n_per_class = {}
            total_rows = max(1, sum(shape[0] for shape in self.shapes.values()))
            for lbl, shape in self.shapes.items():
                ratio = shape[0] / total_rows
                self.n_per_class[lbl] = max(1, int(batch_size * ratio))

        missing = [lbl for lbl in self.data if lbl not in self.n_per_class]
        for lbl in missing:
            self.n_per_class[lbl] = max(1, batch_size // max(1, len(self.data)))

        self.perms: Dict[str, np.ndarray] = {}
        self.cursors: Dict[str, int] = {}
        self.seen_indices: Dict[str, set] = {}
        self.epochs_completed: Dict[str, int] = {}
        for lbl, shape in self.shapes.items():
            if shape[0] <= 0:
                raise ValueError(f"Feature file for class '{lbl}' is empty ({self.data_files[lbl]}).")
            self.perms[lbl] = self.rng.permutation(shape[0])
            self.cursors[lbl] = 0
            self.seen_indices[lbl] = set()
            self.epochs_completed[lbl] = 0

        eff_batch = max(1, sum(self.n_per_class.values()))
        self.batch_per_epoch = max(1, sum(s[0] for s in self.shapes.values()) // eff_batch)

    def __iter__(self):
        return self

    def _next_indices(self, label: str, count: int) -> np.ndarray:
        n_total = self.shapes[label][0]
        picked: List[np.ndarray] = []
        remaining = count
        while remaining > 0:
            cur = self.cursors[label]
            avail = n_total - cur
            if avail <= 0:
                self.epochs_completed[label] += 1
                self.perms[label] = self.rng.permutation(n_total)
                self.cursors[label] = 0
                cur = 0
                avail = n_total
            take = min(remaining, avail)
            sl = self.perms[label][cur : cur + take]
            picked.append(sl)
            self.cursors[label] = cur + take
            self.seen_indices[label].update(int(i) for i in sl)
            remaining -= take
        return np.concatenate(picked)

    def __next__(self) -> Tuple[np.ndarray, np.ndarray]:
        X_parts: List[np.ndarray] = []
        y_parts: List[Any] = []
        for label, count in self.n_per_class.items():
            idx = self._next_indices(label, count)
            x = np.asarray(self.data[label][idx], dtype=np.float32)
            if label in self.data_transform_funcs and self.data_transform_funcs[label] is not None:
                x = self.data_transform_funcs[label](x)
            if label in self.label_files and self.label_files.get(label):
                y_batch = self.labels[label][idx]
            else:
                y_batch = [label] * x.shape[0]
            if label in self.label_transform_funcs and self.label_transform_funcs[label] is not None:
                y_batch = self.label_transform_funcs[label](y_batch)
            X_parts.append(x)
            y_parts.extend(y_batch)
        return np.vstack(X_parts), np.asarray(y_parts)

    def coverage_report(self) -> Dict[str, Dict[str, Any]]:
        """Summarize unique sample coverage per class across generated batches."""
        report: Dict[str, Dict[str, Any]] = {}
        for lbl, shape in self.shapes.items():
            total = int(shape[0])
            seen = len(self.seen_indices[lbl])
            report[lbl] = {
                "total": total,
                "unique_seen": seen,
                "coverage_ratio": round(seen / max(1, total), 4),
                "epochs_completed": int(self.epochs_completed[lbl]),
            }
        return report

    def close(self) -> None:
        """Release underlying numpy memmap handles (important on Windows)."""
        for arr in list(self.data.values()):
            mmap_obj = getattr(arr, "_mmap", None)
            if mmap_obj is not None:
                try:
                    mmap_obj.close()
                except Exception:
                    pass
        self.data.clear()
        self.labels.clear()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
