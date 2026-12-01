# Hey TARS Dataset Layout

This directory defines the reproducible dataset structure for wake-word training and
evaluation. It does not contain audio. Large audio files are intentionally not committed.

## Splits

- `raw/positive/train`: positive training audio.
- `raw/positive/validation`: positive validation audio.
- `raw/positive/test`: independent held-out positive audio.
- `raw/negative/train`: negative training audio.
- `raw/negative/validation`: negative validation audio.
- `raw/negative/test`: independent held-out environmental negative audio.

## Rules

1. No audio file may appear in more than one split.
2. Splits must be separated by source, speaker, session, or recording condition where possible.
3. Held-out test audio must not be used for training, augmentation, threshold selection, or model selection.
4. Every evaluated file must be represented in a manifest with a SHA-256 hash and duration.
5. Synthetic audio may be used for smoke testing, but it must not be reported as real-world environmental audio.
# Production deployment gate

The checked-in Piper clips are useful for experiment development, but they are
synthetic and **cannot** establish production wake-word quality. Before a
custom ONNX model may be considered for runtime integration, generate an
independent held-out evaluation report and run the fail-closed gate:

```powershell
python training/hey_tars/assess_production_readiness.py `
  --positive-manifest <human-positive-manifest.json> `
  --negative-manifest training/hey_tars/datasets/metadata/librispeech_manifest.json `
  --evaluation <heldout-evaluation.json> `
  --microphone-evidence <real-microphone-calibration.json> `
  --output <readiness-report.json>
```

The gate requires: 100 separately held-out, licensed/consented real human
positive recordings from at least 10 speakers; at least three hours of held-out
negative audio; a single threshold with recall >= 0.95, event-level precision
>= 0.90, F1 >= 0.92, and <= 0.50 false activations/hour; and explicit passing
real-microphone calibration evidence. It exits non-zero and forbids runtime
integration whenever evidence is absent, synthetic, non-held-out, or below a
gate. A passing result is still a review input, not an automatic model switch.

