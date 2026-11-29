# Hey TARS Dataset Methodology

Baseline commit: `348160a`

This milestone establishes a reproducible dataset and evaluation foundation. It does
not modify TARS application code, does not start production training, and does not
claim real-world validation.

## Current Status

- Technical smoke test: passed.
- Corrected full-utterance ONNX evaluation: passed.
- Model quality: not accepted for TARS integration.
- Independent environmental audio: not yet available in this repository.

## Dataset Directory Structure

```text
training/hey_tars/datasets/
  raw/positive/train
  raw/positive/validation
  raw/positive/test
  raw/negative/train
  raw/negative/validation
  raw/negative/test
  metadata/
  processed/
```

All audio must be 16-bit, 16 kHz, mono WAV. Each evaluated file must have a
manifest entry containing its path, label, split, source ID, duration, and
SHA-256 hash.

## Split Rules

1. Training, validation, and held-out test sets must be disjoint by audio hash.
2. Splits should also be disjoint by source ID, speaker, session, or recording
   condition whenever metadata allows.
3. Held-out test audio must not be used for training, augmentation, threshold
   selection, or model selection.
4. Thresholds and cooldowns must be selected using training/validation data only.
5. The held-out test set is used only for final reporting.

## Candidate Public Datasets

Licenses and availability must be verified before use. This list is an inventory,
not a claim that the datasets have been downloaded or validated in this
environment.

| Dataset | Potential Use | License / Access Notes |
| --- | --- | --- |
| MUSAN | Speech, music, noise negatives | Commonly CC BY 4.0; verify current terms |
| LibriSpeech | Ordinary speech negatives | Commonly CC BY 4.0; verify current terms |
| Common Voice | Diverse speech negatives | Verify current dataset license and terms |
| UrbanSound8K | Urban environmental negatives | Verify current license before redistribution |
| ESC-50 | Environmental sound negatives | CC BY-NC 3.0; non-commercial terms may apply |
| AudioSet | Large-scale environmental negatives | Verify access and license terms |
| WHAM! | Noise negatives | Verify current license and access requirements |
| DEMAND | Recorded environmental noise | Verify current license and access requirements |
| FMA | Music negatives | License varies by subset; verify before use |

## Prohibited Substitutions

Synthetic noise, generated speech, or augmented clips may be used for smoke tests,
but they must not be reported as independent real-world environmental audio.

## Event-Level False Activation Measurement

Use the exported ONNX model through `openwakeword.Model(..., inference_framework="onnx")`.

For each negative audio stream:
1. Run streaming inference with `predict()` in 1280-sample chunks, or equivalently `predict_clip()`.
2. Mark a frame positive when its score is greater than or equal to the threshold.
3. Start an event when the score transitions from below threshold to at/above threshold.
4. After an event, ignore further threshold crossings for the configured cooldown.
5. Merge events separated by less than the cooldown.
6. Report distinct events per hour as `events / audio_duration_hours`.

Recommended initial cooldown: 1.0 second (13 frames at 80 ms per frame).

## Required Metrics

- Positive clips evaluated.
- Positive clip score distribution: min, max, mean, median, p90, p95, p99.
- Negative frame score distribution: min, max, mean, median, p90, p95, p99.
- Recall at each documented threshold.
- Precision, recall, and F1 at each documented threshold.
- Negative frame false positive rate.
- Distinct false activations per hour.
- Total negative audio duration in seconds and hours.
- Threshold, debounce, cooldown, and event-merging rules.

## Minimum Evaluation Requirements

- Use audio not used for training, augmentation, or threshold selection.
- Report total negative duration explicitly.
- Do not extrapolate from very short audio and present it as a production false activation rate.
- Document dataset sources, licenses, download procedures, and limitations.
- Report statistical limitations, including dataset size and class imbalance.

## Scripts

- `training/hey_tars/prepare_hey_tars_dataset.py`: validates WAV properties and writes a manifest with SHA-256 hashes.
- `training/hey_tars/validate_hey_tars_dataset.py`: validates manifest integrity and split independence.
- `training/hey_tars/evaluate_hey_tars_model.py`: runs ONNX streaming evaluation and writes metrics JSON.

## Current Limitations

No independent environmental audio has been evaluated. The repository currently
contains methodology, directory structure, and evaluation tooling only.
