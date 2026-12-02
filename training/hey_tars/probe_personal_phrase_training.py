#!/usr/bin/env python3
"""Bounded local phrase-head experiment; never exports/enables a runtime model.

Learn only from train clips. Validation is scored once after a fixed recipe,
at 0.5, without threshold tuning or early stopping. No test clips are loaded.
The NPZ candidate is a diagnostic head, not a compatible openWakeWord release.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import random
import wave

import numpy as np

from offline_personalized_verification import load_collection, select_inputs
from offline_phrase_scorer import OfflinePhraseScorer, phrase_lock
from personalized_evaluation import fingerprint, identity, write_new
from validate_hey_tars_dataset import sha256_file

SEED = 20261202


def complete_pcm16(path):
    with wave.open(str(path), "rb") as handle:
        if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth(), handle.getcomptype()) != (16000, 1, 2, "NONE"):
            return False
        expected = handle.getnframes() * 2
        received = 0
        while True:
            data = handle.readframes(16384)
            if not data:
                break
            received += len(data)
        return received == expected and expected >= 8000


def select_negatives(manifest_path, split, limit=24, excluded=None):
    if split not in {"train", "validation"}:
        raise ValueError("The experiment never consumes test clips.")
    path = Path(manifest_path).resolve()
    data = json.loads(path.read_text(encoding="utf-8"))
    root = (path.parent / data["root_dir"]).resolve()
    groups = defaultdict(list)
    for entry in data["entries"]:
        if entry.get("split") != split or entry.get("label") != "negative":
            continue
        if not entry.get("license") or not entry.get("source_id"):
            raise ValueError("Negative provenance is incomplete.")
        audio = (root / entry["path"]).resolve()
        audio.relative_to(root)
        groups[entry.get("speaker_id") or entry["source_id"]].append({**entry, "audio_path": audio})
    for values in groups.values():
        values.sort(key=lambda e: e["sha256"])
    ordered = [groups[key] for key in sorted(groups)]
    selected = []
    while len(selected) < limit and any(ordered):
        for group in ordered:
            if group and len(selected) < limit:
                entry = group.pop(0)
                if sha256_file(entry["audio_path"]) != entry["sha256"]:
                    raise ValueError("Negative manifest hash mismatch; source data must be reviewed.")
                if not complete_pcm16(entry["audio_path"]):
                    if excluded is not None:
                        excluded.append({"manifest": str(path), "path": entry["path"], "sha256": entry["sha256"],
                                         "reason": "incomplete, short or unsupported PCM audio", "split": split})
                    continue
                selected.append(entry)
    if len(selected) != limit:
        raise ValueError("Insufficient negative clips for the fixed experiment recipe.")
    return selected


def check_isolation(training, validation):
    for field in ("sha256", "source_id", "session_id"):
        left = {e[field] for e in training if e.get(field)}
        right = {e[field] for e in validation if e.get(field)}
        if left & right:
            raise ValueError(f"Train/validation leakage by {field}.")
    if any(e["split"] != "train" for e in training) or any(e["split"] != "validation" for e in validation):
        raise ValueError("Only explicit train and validation splits are allowed.")
    if len({e["sha256"] for e in training + validation}) != len(training) + len(validation):
        raise ValueError("Duplicate audio in the experiment.")


def features(scorer, entry):
    path = entry["audio_path"]
    if sha256_file(path) != entry["sha256"]:
        raise ValueError("Audio hash differs from its manifest.")
    with wave.open(str(path), "rb") as handle:
        if (handle.getframerate(), handle.getnchannels(), handle.getsampwidth()) != (16000, 1, 2):
            raise ValueError("Expected 16 kHz mono PCM16.")
        count = handle.getnframes()
        # Negatives are explicitly prefix segments, never claimed as full hours.
        if entry["label"] == "negative":
            count = min(count, 48000)
        if not 4000 <= count <= 160000:
            raise ValueError("Unsupported positive length or too-short negative input.")
        pcm = np.frombuffer(handle.readframes(count), dtype="<i2")
    if len(pcm) != count:
        raise ValueError("Incomplete audio input.")
    padded = np.pad(pcm, (16000, 16000))
    rows = []
    baseline = []
    scorer._reset()
    try:
        for index, start in enumerate(range(0, len(padded), 1280)):
            chunk = padded[start:start + 1280]
            chunk = np.pad(chunk, (0, 1280 - len(chunk)))
            prediction = scorer.model.predict(chunk)
            baseline.append(float(prediction[scorer.name]))
            if index >= 5:  # Match the library's five-frame initialization suppression.
                value = scorer.model.preprocessor.get_features(16)
                if value.shape != (1, 16, 96) or not np.isfinite(value).all():
                    raise ValueError("Unexpected phrase feature shape/value.")
                rows.append(value[0].reshape(-1).copy())
    finally:
        scorer._reset()
    if sha256_file(path) != entry["sha256"]:
        raise ValueError("Audio changed during extraction.")
    return np.stack(rows).astype(np.float32), max(baseline), fingerprint(pcm.tolist())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--positive-train", required=True)
    parser.add_argument("--positive-validation", required=True)
    parser.add_argument("--negative-manifest", required=True, action="append")
    parser.add_argument("--phrase-model", required=True)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    if args.output_dir.exists():
        parser.error("Choose a new output directory; prior experiments are preserved.")
    positive_train = load_collection(args.positive_train)
    positive_validation = load_collection(args.positive_validation)
    select_inputs(positive_train, positive_validation, "validation")
    if any(e["split"] != "train" for e in positive_train):
        raise ValueError("Positive training collection contains a non-train clip.")
    if any(e["split"] != "validation" for e in positive_validation):
        raise ValueError("Positive validation collection contains a different split.")
    excluded = []
    training = positive_train + [e for p in args.negative_manifest for e in select_negatives(p, "train", excluded=excluded)]
    validation = positive_validation + [e for p in args.negative_manifest for e in select_negatives(p, "validation", excluded=excluded)]
    check_isolation(training, validation)
    import torch
    torch.set_num_threads(2)
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    random.seed(SEED)
    scorer = OfflinePhraseScorer(args.phrase_model)
    all_features, baseline_scores, segment_hashes = [], [], []
    for i, entry in enumerate(training + validation):
        values, baseline, segment_hash = features(scorer, entry)
        all_features.append(values)
        baseline_scores.append(baseline)
        segment_hashes.append(segment_hash)
        if (i + 1) % 10 == 0:
            print(f"Extracted {i + 1}/{len(training) + len(validation)} clips", flush=True)
    if len(set(segment_hashes)) != len(segment_hashes):
        raise ValueError("Duplicate used audio segments detected.")
    joined = np.concatenate(all_features[:len(training)])
    mean, scale = joined.mean(0), np.maximum(joined.std(0), 1e-4)
    max_frames = max(len(v) for v in all_features)
    values = np.zeros((len(all_features), max_frames, 1536), dtype=np.float32)
    mask = np.zeros((len(all_features), max_frames), dtype=bool)
    for i, value in enumerate(all_features):
        values[i, :len(value)] = (value - mean) / scale
        mask[i, :len(value)] = True
    x, valid = torch.from_numpy(values), torch.from_numpy(mask)
    labels = torch.tensor([float(e["label"] == "positive") for e in training + validation])
    head = torch.nn.Sequential(torch.nn.Linear(1536, 32), torch.nn.ReLU(), torch.nn.Linear(32, 1))
    optimizer = torch.optim.AdamW(head.parameters(), lr=.001, weight_decay=.0001)
    positives = sum(e["label"] == "positive" for e in training)
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor((len(training) - positives) / positives))
    def logits(begin, end):
        frame_logits = head(x[begin:end]).squeeze(-1)
        return frame_logits.masked_fill(~valid[begin:end], -1e9).max(1).values
    head.train()
    for step in range(60):
        optimizer.zero_grad()
        loss = loss_fn(logits(0, len(training)), labels[:len(training)])
        loss.backward()
        optimizer.step()
        if (step + 1) % 10 == 0:
            print(f"Fixed training step {step + 1}/60 loss={float(loss.detach()):.5f}", flush=True)
    head.eval()
    with torch.inference_mode():
        predicted = torch.sigmoid(logits(0, len(all_features))).numpy()
    def summary(scores, entries):
        positive = [float(score) for score, e in zip(scores, entries) if e["label"] == "positive"]
        negative = [float(score) for score, e in zip(scores, entries) if e["label"] == "negative"]
        return {"threshold": .5, "positive_clips": len(positive), "positive_detected": sum(s >= .5 for s in positive),
                "negative_prefix_clips": len(negative), "negative_prefix_activations": sum(s >= .5 for s in negative),
                "background_events_per_hour": None}
    boundary = len(training)
    report = {"report_type": "fixed_local_phrase_probe_v1", "seed": SEED,
              "recipe": "fixed 60-step MIL-max 1536-32-1 head; training-only feature normalization; fixed threshold .5",
              "threshold_selection_performed": False, "validation_early_stopping": False,
              "models": {"feature_source": phrase_lock()},
              "train_counts": dict(Counter(e["label"] for e in training)),
              "baseline_validation": summary(baseline_scores[boundary:], validation),
              "candidate_validation": summary(predicted[boundary:], validation),
              "training_evidence": [{"sha256": e["sha256"], "source_id": e["source_id"], "label": e["label"], "split": e["split"]} for e in training],
              "validation_evidence": [{"sha256": e["sha256"], "source_id": e["source_id"], "label": e["label"], "split": e["split"]} for e in validation],
              "runtime_enable_allowed": False, "activation_readiness_established": False,
              "excluded_invalid_audio": excluded,
              "limitations": "Target-only positive validation, 3-second negative prefixes, no family rejection/independent-test/microphone evidence. Diagnostic NPZ head is not an exported runtime model."}
    args.output_dir.mkdir(parents=True)
    np.savez(args.output_dir / "candidate_head.npz", mean=mean, scale=scale,
             **{name: value.detach().numpy() for name, value in head.state_dict().items()})
    write_new(args.output_dir / "report.json", report)
    print(json.dumps({k: v for k, v in report.items() if k not in {"training_evidence", "validation_evidence", "models"}}, indent=2))


if __name__ == "__main__":
    main()
